"""Retain direct chats, delivered automatic exchanges, and command history for seven days."""

from __future__ import annotations

import asyncio
from enum import Enum
import inspect
import json
import logging
import re
import time
from datetime import UTC, datetime, timedelta
from typing import Any
import discord
from sqlalchemy import delete, or_, select, update
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.exc import SQLAlchemyError
from bot.models.request_log import RequestLog
from bot.logging.telemetry import current_model_context
from bot.services.chat_outcome import delivery
from bot.models.voice_summary import VoiceSummary

logger = logging.getLogger(__name__)
RETENTION_DAYS = 7
MAX_CONTENT = 8000
MAX_COMMAND_ARGUMENTS = 600
_SENSITIVE_PARAM_TOKENS = ("token", "secret", "password", "passwd", "api_key", "apikey", "credential")
_WHITESPACE_RE = re.compile(r"\s+")


def slash_content(data: dict[str, Any]) -> str:
    """Keep explicit option values only, not resolved users, attachments or credentials."""

    def options(items: list[dict[str, Any]]) -> str:
        result = []
        for item in items:
            name = str(item.get("name", ""))
            if "options" in item:
                result.append(name + " " + options(item["options"]))
            elif "value" in item:
                result.append(name + ":" + json.dumps(item["value"], ensure_ascii=False))
            else:
                result.append(name)
        return " ".join(result)

    return ("/" + str(data.get("name", "command")) + " " + options(data.get("options", []))).strip()


def _is_sensitive_param(name: str) -> bool:
    lowered = name.casefold()
    return any(token in lowered for token in _SENSITIVE_PARAM_TOKENS)


def _collapse_text(value: str, limit: int = 240) -> str:
    cleaned = _WHITESPACE_RE.sub(" ", value).strip()
    if len(cleaned) <= limit:
        return cleaned
    return cleaned[: limit - 1].rstrip() + "…"


def _bound_arguments(parts: list[str]) -> str:
    joined = " · ".join(part for part in parts if part)
    if len(joined) <= MAX_COMMAND_ARGUMENTS:
        return joined
    return joined[: MAX_COMMAND_ARGUMENTS - 1].rstrip() + "…"


def _resolve_slash_option(item: dict[str, Any], resolved: dict[str, Any]) -> str:
    value = item.get("value")
    opt_type = item.get("type")
    key = str(value)
    if opt_type == 6:
        users = resolved.get("users")
        members = resolved.get("members")
        user = users.get(key) if isinstance(users, dict) else None
        member = members.get(key) if isinstance(members, dict) else None
        label = (
            (member.get("nick") if isinstance(member, dict) else None)
            or (user.get("global_name") if isinstance(user, dict) else None)
            or (user.get("username") if isinstance(user, dict) else None)
        )
        return f"@{_collapse_text(str(label), 64)}" if label else f"@{key}"
    if opt_type == 7:
        channels = resolved.get("channels")
        channel = channels.get(key) if isinstance(channels, dict) else None
        name = channel.get("name") if isinstance(channel, dict) else None
        return f"#{_collapse_text(str(name), 64)}" if name else f"#{key}"
    if opt_type == 8:
        roles = resolved.get("roles")
        role = roles.get(key) if isinstance(roles, dict) else None
        name = role.get("name") if isinstance(role, dict) else None
        return f"@{_collapse_text(str(name), 64)}" if name else f"@{key}"
    if opt_type == 9:
        users = resolved.get("users")
        if isinstance(users, dict) and key in users:
            return _resolve_slash_option({**item, "type": 6}, resolved)
        return _resolve_slash_option({**item, "type": 8}, resolved)
    if opt_type == 11:
        attachments = resolved.get("attachments")
        attachment = attachments.get(key) if isinstance(attachments, dict) else None
        filename = attachment.get("filename") if isinstance(attachment, dict) else None
        return f"[file: {_collapse_text(str(filename), 80)}]" if filename else "[file]"
    if isinstance(value, bool):
        return "true" if value else "false"
    return _collapse_text(str(value))


def slash_command_arguments(data: dict[str, Any] | None) -> str:
    """Format explicit slash command option values for dashboard command history."""
    if not isinstance(data, dict):
        return ""
    resolved = data.get("resolved")
    resolved_map = resolved if isinstance(resolved, dict) else {}
    parts: list[str] = []

    def walk(items: Any) -> None:
        if not isinstance(items, list):
            return
        for item in items:
            if not isinstance(item, dict):
                continue
            if "options" in item:
                walk(item.get("options"))
                continue
            if "value" not in item:
                continue
            name = _collapse_text(str(item.get("name", "")), 64)
            if not name:
                continue
            rendered = "[redacted]" if _is_sensitive_param(name) else _resolve_slash_option(item, resolved_map)
            if rendered:
                parts.append(f"{name}: {rendered}")

    walk(data.get("options"))
    return _bound_arguments(parts)


def _format_prefix_value(value: Any) -> str:
    if isinstance(value, bool):
        return "true" if value else "false"
    if isinstance(value, Enum):
        return _collapse_text(str(value.value))
    if isinstance(value, (list, tuple)):
        formatted = [_format_prefix_value(item) for item in value if item is not None]
        return _collapse_text(", ".join(item for item in formatted if item))
    if isinstance(value, discord.Attachment) or (
        hasattr(value, "filename") and hasattr(value, "size") and not isinstance(value, (str, bytes))
    ):
        return f"[file: {_collapse_text(str(value.filename), 80)}]"
    if isinstance(value, (discord.Member, discord.User)):
        label = getattr(value, "display_name", None) or getattr(value, "name", str(value))
        return f"@{_collapse_text(str(label), 64)}"
    if isinstance(value, (discord.abc.GuildChannel, discord.Thread)):
        return f"#{_collapse_text(str(value.name), 64)}"
    if isinstance(value, discord.Role):
        return f"@{_collapse_text(str(value.name), 64)}"
    return _collapse_text(str(value))


def _prefix_message_tail(ctx: Any) -> str:
    message = getattr(ctx, "message", None)
    raw = getattr(message, "clean_content", None) or getattr(message, "content", None)
    if not isinstance(raw, str) or not raw.strip():
        return ""
    text = raw.strip()
    prefix = getattr(ctx, "prefix", None)
    if isinstance(prefix, str) and prefix and text.casefold().startswith(prefix.casefold()):
        text = text[len(prefix) :].lstrip()
    invoked_with = getattr(ctx, "invoked_with", None)
    if isinstance(invoked_with, str) and invoked_with and text.casefold().startswith(invoked_with.casefold()):
        text = text[len(invoked_with) :].lstrip()
    subcommand = getattr(ctx, "subcommand_passed", None)
    if isinstance(subcommand, str) and subcommand and text.casefold().startswith(subcommand.casefold()):
        text = text[len(subcommand) :].lstrip()
    return _collapse_text(text, MAX_COMMAND_ARGUMENTS) if text else ""


def prefix_command_arguments(ctx: Any) -> str:
    """Format bound prefix command parameters for dashboard command history."""
    command = getattr(ctx, "command", None)
    clean_params = getattr(command, "clean_params", None)
    if isinstance(clean_params, dict) and clean_params:
        raw_args = list(getattr(ctx, "args", ()) or ())
        cog = getattr(ctx, "cog", None)
        if raw_args and cog is not None and raw_args[0] is cog:
            raw_args = raw_args[1:]
        if raw_args and raw_args[0] is ctx:
            raw_args = raw_args[1:]
        kwargs = getattr(ctx, "kwargs", None)
        kw_map = kwargs if isinstance(kwargs, dict) else {}
        parts: list[str] = []
        pos_idx = 0
        for name, param in clean_params.items():
            has_value = False
            value: Any = None
            if param.kind == inspect.Parameter.VAR_POSITIONAL:
                if pos_idx < len(raw_args):
                    value = tuple(raw_args[pos_idx:])
                    pos_idx = len(raw_args)
                    has_value = bool(value)
            elif name in kw_map:
                value = kw_map[name]
                has_value = True
            elif pos_idx < len(raw_args):
                value = raw_args[pos_idx]
                pos_idx += 1
                has_value = True
            if not has_value or value is None:
                continue
            default = getattr(param, "default", inspect.Parameter.empty)
            if default is not inspect.Parameter.empty and value == default:
                continue
            rendered = "[redacted]" if _is_sensitive_param(name) else _format_prefix_value(value)
            if rendered:
                parts.append(f"{name}: {rendered}")
        if parts:
            return _bound_arguments(parts)
        return ""
    if getattr(ctx, "prefix", None) and getattr(ctx, "invoked_with", None):
        return _prefix_message_tail(ctx)
    return ""


class RequestLogService:
    def __init__(self, sessions: Any) -> None:
        self.sessions = sessions
        self._last_failure = float("-inf")
        self._pending: set[asyncio.Task[None]] = set()
        self._closing = False
        # Review logging must not occupy the whole three-connection DB pool.
        self._write_slot = asyncio.Semaphore(1)

    async def record(
        self,
        *,
        event_id: int,
        guild_id: int | None,
        channel_id: int | None,
        user_id: int,
        user_name: str,
        kind: str,
        content: str,
        message_id: int | None = None,
        turn_id: int | None = None,
        outgoing_id: int | None = None,
        response: str | None = None,
        outcome: str | None = None,
        latency_ms: int | float | None = None,
    ) -> None:
        if guild_id is None or channel_id is None:
            return
        bounded = (
            content
            if len(content) <= MAX_CONTENT
            else content[: MAX_CONTENT - 20] + "\n[content truncated]"
        )
        started = time.monotonic()
        visible_response = (response if response is None or len(response) <= MAX_CONTENT
                            else response[:MAX_CONTENT - 20] + '\n[content truncated]')
        try:
            async with asyncio.timeout(3):
                async with self.sessions() as session:
                    updated_existing = False
                    if not bounded and (response is not None or outcome is not None):
                        patch_values: dict[str, Any] = {}
                        if turn_id is not None:
                            patch_values["turn_id"] = turn_id
                        if outgoing_id is not None:
                            patch_values["outgoing_id"] = outgoing_id
                        if response is not None:
                            patch_values["response"] = visible_response
                        if outcome is not None:
                            patch_values["outcome"] = outcome
                            patch_values["latency_ms"] = latency_ms
                        res = await session.execute(
                            update(RequestLog)
                            .where(RequestLog.event_id == event_id)
                            .values(**patch_values)
                        )
                        updated_existing = bool(getattr(res, "rowcount", 0))
                    if not updated_existing:
                        statement = (insert(RequestLog)
                            .values(
                                event_id=event_id,
                                guild_id=guild_id,
                                channel_id=channel_id,
                                user_id=user_id,
                                user_name=user_name[:200],
                                kind=kind,
                                content=bounded,
                                message_id=message_id,
                                turn_id=turn_id,
                                outgoing_id=outgoing_id,
                                response=visible_response,
                                outcome=outcome,
                                latency_ms=latency_ms,
                            ))
                        updates: dict[str, Any] = {}
                        if turn_id is not None and outcome is not None:
                            updates["turn_id"] = statement.excluded.turn_id
                        if outgoing_id is not None:
                            updates["outgoing_id"] = statement.excluded.outgoing_id
                        if response is not None:
                            updates['response'] = statement.excluded.response
                        if outcome is not None:
                            updates.update(outcome=statement.excluded.outcome, latency_ms=statement.excluded.latency_ms)
                        statement = (statement.on_conflict_do_update(index_elements=[RequestLog.event_id], set_=updates)
                                     if updates else statement.on_conflict_do_nothing(index_elements=[RequestLog.event_id]))
                        await session.execute(statement)
                    await session.commit()
        except (SQLAlchemyError, TimeoutError):
            now = time.monotonic()
            if now - self._last_failure >= 60:
                logger.warning(
                    "Request review logging unavailable; some requests were not recorded"
                )
                self._last_failure = now
        finally:
            elapsed = (time.monotonic() - started) * 1000
            if elapsed >= 500:
                logger.info("request_log write_ms=%.0f", elapsed)

    async def record_message(
        self,
        message: Any,
        kind: str = "chat",
        *,
        response: str | None = None,
        outcome: str | None = None,
        latency_ms: int | float | None = None,
    ) -> None:
        if message.guild is None or message.author.bot:
            return
        if self._closing or kind not in {"chat", "auto_chat"}:
            return
        if response is not None and outcome is None:
            outcome = 'delivered'
        if kind == "auto_chat" and response is None:
            return
        if len(self._pending) >= 8:
            now = time.monotonic()
            if now - self._last_failure >= 60:
                logger.warning("Request review logging busy; skipping new entry")
                self._last_failure = now
            return
        # Only retain bounded scalar fields, never the entire Discord message.
        state = delivery()
        turn = current_model_context().get("turn_id")
        outgoing = state.message_id if state else None
        task = asyncio.create_task(self._queued_record(
            event_id=message.id,
            turn_id=int(turn) if turn and str(turn).isdigit() else message.id,
            outgoing_id=outgoing if isinstance(outgoing, int) else None,
            guild_id=message.guild.id,
            channel_id=message.channel.id,
            user_id=message.author.id,
            user_name=getattr(message.author, "display_name", str(message.author)),
            kind=kind,
            content=(message.content or "[No text supplied]")[:MAX_CONTENT],
            message_id=getattr(message, "_meyaya_source_message_id", message.id),
            response=response[:MAX_CONTENT] if response is not None else None,
            outcome=outcome,
            latency_ms=latency_ms,
        ), name="chat-request-log")
        self._pending.add(task)
        task.add_done_callback(self._record_done)

    async def record_outcome(
        self, message: Any, outcome: str, latency_ms: int | float | None
    ) -> None:
        await self.record_message(message, outcome=outcome, latency_ms=latency_ms)

    async def record_command(
        self,
        *,
        event_id: int,
        guild_id: int | None,
        channel_id: int | None,
        user: Any,
        command: str,
        invocation: str,
        arguments: str | None = None,
        message_id: int | None = None,
    ) -> None:
        if self._closing or guild_id is None or channel_id is None or len(self._pending) >= 8:
            return
        cmd = str(command).strip()[:100]
        args = (arguments or "").strip()[:MAX_COMMAND_ARGUMENTS]
        stored = f"{cmd}\n{args}" if args else cmd
        task = asyncio.create_task(self._queued_record(event_id=event_id, guild_id=guild_id,
            channel_id=channel_id, user_id=user.id, user_name=str(user)[:200], kind='command',
            content=stored, response=invocation, message_id=message_id), name='command-history-log')
        self._pending.add(task)
        task.add_done_callback(self._record_done)

    async def _queued_record(self, **fields: Any) -> None:
        async with self._write_slot:
            await self.record(**fields)

    def _record_done(self, task: asyncio.Task[None]) -> None:
        self._pending.discard(task)
        if not task.cancelled() and task.exception() is not None:
            logger.warning("Request review logging failed")

    async def close(self) -> None:
        self._closing = True
        if self._pending:
            _, pending = await asyncio.wait(tuple(self._pending), timeout=3)
            for task in pending:
                task.cancel()
            await asyncio.gather(*pending, return_exceptions=True)

    async def page(
        self, guild_id: int, before: int | None = None, *, kind: str = "all",
        query: str = "", mention: str = "",
    ) -> dict[str, Any]:
        kinds = {"failed": ("chat", "auto_chat"), "mention": ("chat",), "all": ("chat", "auto_chat"), "direct": ("chat",), "automatic": ("auto_chat",), "command": ("command",)}
        if kind not in kinds:
            raise ValueError("Invalid log kind")
        cutoff = datetime.now(UTC) - timedelta(days=RETENTION_DAYS)
        statement = select(RequestLog).where(
            RequestLog.guild_id == guild_id, RequestLog.created_at >= cutoff,
            RequestLog.kind.in_(kinds[kind]),
        )
        if kind == "failed":
            from bot.web.chat_report import FAILURES
            statement = statement.where(RequestLog.outcome.in_(FAILURES))
        if kind == "mention":
            if not mention.isdecimal():
                raise ValueError("Invalid mention")
            statement = statement.where(or_(RequestLog.content.contains(f"<@{mention}>"),
                                            RequestLog.content.contains(f"<@!{mention}>")))
        if query:
            statement = statement.where(or_(
                RequestLog.content.icontains(query, autoescape=True),
                RequestLog.response.icontains(query, autoescape=True),
                RequestLog.user_name.icontains(query, autoescape=True),
            ))
        if before is not None:
            statement = statement.where(RequestLog.event_id < before)
        async with self.sessions() as session:
            rows = (
                (await session.execute(statement.order_by(RequestLog.event_id.desc()).limit(51)))
                .scalars()
                .all()
            )
        items = []
        for row in rows[:50]:
            item: dict[str, Any] = {
                "id": str(row.event_id),
                "turn_id": str(row.turn_id) if getattr(row, "turn_id", None) else None,
                "outgoing_id": str(row.outgoing_id) if getattr(row, "outgoing_id", None) else None,
                "user_id": str(row.user_id),
                "user_name": row.user_name,
                "channel_id": str(row.channel_id),
                "kind": row.kind,
                "content": row.content,
                "response": row.response,
                "outcome": row.outcome,
                "latency_ms": row.latency_ms,
                "created_at": row.created_at.isoformat(),
                "url": f"https://discord.com/channels/{row.guild_id}/{row.channel_id}"
                + (f"/{row.message_id}" if row.message_id else ""),
            }
            if row.kind == "command":
                command_name, _, command_args = row.content.partition("\n")
                item["command"] = command_name
                item["arguments"] = command_args
            items.append(item)
        return {
            "items": items,
            "next_cursor": str(rows[49].event_id) if len(rows) > 50 else None,
            "retention_days": RETENTION_DAYS,
        }

    async def cleanup(self) -> None:
        from bot.models.daily import DailyResult
        from bot.models.topgg_vote import TopggVote

        now = datetime.now(UTC)
        async with self.sessions() as session:
            await session.execute(
                delete(RequestLog).where(
                    RequestLog.created_at < now - timedelta(days=RETENTION_DAYS)
                )
            )
            await session.execute(
                delete(VoiceSummary).where(
                    VoiceSummary.ended_at < now - timedelta(days=RETENTION_DAYS)
                )
            )
            await session.execute(
                delete(DailyResult).where(
                    DailyResult.day < (now - timedelta(days=RETENTION_DAYS)).date()
                )
            )
            await session.execute(
                delete(TopggVote).where(
                    TopggVote.expires_at < now - timedelta(days=30)
                )
            )
            await session.commit()

    async def maintenance(self) -> None:
        while True:
            try:
                async with asyncio.timeout(30):
                    await self.cleanup()
            except (SQLAlchemyError, TimeoutError):
                logger.warning("Request log retention cleanup unavailable; will retry in one hour")
            await asyncio.sleep(3600)
