"""Short-term per-channel conversation memory backed by Redis."""

from __future__ import annotations

import json
import logging
import time
from datetime import UTC, datetime

from redis.asyncio import Redis
from redis.exceptions import RedisError

from bot.services.llm import ChatMessage
from bot.logging.telemetry import event
from bot.services.conversation_quality import utc_time, time_record

logger = logging.getLogger(__name__)

HISTORY_TTL_SECONDS = 86400  # recent exchanges survive an overnight conversation break
MAX_TURNS = 32  # bounded per member/channel, never shared between speakers


class ChatMemoryService:
    def __init__(self, redis: Redis | None) -> None:
        self.redis = redis
        self._last_warning = float("-inf")

    def _warn_unavailable(self) -> None:
        now = time.monotonic()
        if now - self._last_warning >= 60:
            logger.warning("Redis unavailable; short-term chat history is temporarily unavailable")
            self._last_warning = now

    @staticmethod
    def _key(channel_id: int, user_id: int) -> str:
        # Direct conversations are isolated by both channel and member. This
        # prevents one person's Meyaya conversation from leaking into another's.
        # v5 stores each message as one Redis list item. This makes appends
        # atomic and avoids a read/modify/write race between overlapping turns.
        return f"chat_history:v5:{channel_id}:{user_id}"

    async def get_history(self, channel_id: int, user_id: int) -> list[ChatMessage]:
        """Return neutral turns, including older Gemini-shaped Redis entries."""

        if self.redis is None:
            return []

        try:
            started = time.monotonic()
            raw_items = await self.redis.lrange(
                self._key(channel_id, user_id), 0, MAX_TURNS * 2 - 1
            )
        except RedisError:
            self._warn_unavailable()
            return []
        finally:
            event('redis_timing', operation='history_read', latency_ms=round((time.monotonic() - started)*1000))

        history: list[ChatMessage] = []
        for raw in raw_items:
            try:
                item = json.loads(raw)
            except (json.JSONDecodeError, TypeError):
                continue
            if not isinstance(item, dict):
                continue
            role = item.get("role")
            if role not in {"user", "assistant", "model"}:
                continue
            content = item.get("content")
            if not isinstance(content, str):
                parts = item.get("parts")
                if not isinstance(parts, list):
                    continue
                content = "".join(
                    part["text"]
                    for part in parts
                    if isinstance(part, dict) and isinstance(part.get("text"), str)
                )
            if content:
                raw_stamp = item.get('created_at_utc')
                try:
                    stamp = utc_time(datetime.fromisoformat(raw_stamp)) if isinstance(raw_stamp, str) else None
                except ValueError:
                    stamp = None
                if stamp:
                    timing = json.dumps(time_record(stamp))
                    content = 'HISTORY MESSAGE TIMING (runtime metadata): ' + timing + '\n' + content
                history.append(
                    {
                        "role": "user" if role == "user" else "assistant",
                        "content": content,
                    }
                )
        return history

    async def append_turn(
        self,
        channel_id: int,
        user_id: int,
        user_text: str,
        model_text: str,
        *,
        speaker_label: str | None = None,
        user_created_at: datetime | None = None,
    ) -> None:
        """Append a completed exchange and trim/expire the history. No-ops on Redis failure."""

        history_text = f"[{speaker_label}] {user_text}" if speaker_label else user_text
        user_stamp = utc_time(user_created_at)
        entries = (
            {"role": "user", "content": history_text,
             'created_at_utc': user_stamp.isoformat() if user_stamp is not None else None},
            {"role": "assistant", "content": model_text,
             'created_at_utc': datetime.now(UTC).isoformat()},
        )
        key = self._key(channel_id, user_id)

        if self.redis is None:
            return

        try:
            started = time.monotonic()
            async with self.redis.pipeline(transaction=False) as pipe:
                pipe.rpush(key, *(json.dumps(entry) for entry in entries))
                pipe.ltrim(key, -(MAX_TURNS * 2), -1)
                pipe.expire(key, HISTORY_TTL_SECONDS)
                await pipe.execute()
        except RedisError:
            self._warn_unavailable()
        finally:
            event('redis_timing', operation='history_write', latency_ms=round((time.monotonic() - started)*1000))
