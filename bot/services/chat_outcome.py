"""Per-turn terminal metadata, with no retained conversation text."""
from __future__ import annotations

from collections.abc import AsyncIterator, Iterator
from contextlib import contextmanager, asynccontextmanager
from contextvars import ContextVar
from dataclasses import dataclass
from typing import Any
import asyncio
import time

from sqlalchemy.exc import SQLAlchemyError
from bot.logging.telemetry import event

_turn: ContextVar[dict[str, str] | None] = ContextVar('chat_turn_outcome', default=None)


@contextmanager
def track_turn(turn_id: object) -> Iterator[dict[str, str]]:
    result = {'turn_id': str(turn_id), 'outcome': 'not_delivered'}
    token = _turn.set(result)
    try:
        yield result
    finally:
        _turn.reset(token)


def outcome(value: str) -> None:
    result = _turn.get()
    if result is not None:
        if value == 'provider_unavailable' and result['outcome'] in MODEL_FAILURES:
            return
        result['outcome'] = value


MODEL_FAILURES = {"provider_deadline", "empty_response", "directive_only", "invalid_response",
                  "safety_refusal", "provider_unavailable", "guard_limited"}


@dataclass
class Delivery:
    deadline: float
    pending: tuple[Any, int, Any] | None = None
    message_id: int | None = None
    recovered: bool = False
    blocked: bool = False
    visible_only: bool = False
    accepted: bool = False
    fallback: tuple[str, str, list[Any]] | None = None


_delivery: ContextVar[Delivery | None] = ContextVar("delivery", default=None)


def delivery() -> Delivery | None:
    return _delivery.get()


def accepted(message: Any = None, *, recovered: bool = False) -> None:
    state = delivery()
    if state is not None:
        state.accepted = True
        state.recovered |= recovered
        if state.message_id is None:
            state.message_id = getattr(message, "id", None)


@asynccontextmanager
async def delivery_scope(seconds: float) -> AsyncIterator[Delivery]:
    state = Delivery(time.monotonic() + seconds)
    token = _delivery.set(state)
    try:
        yield state
    finally:
        _delivery.reset(token)
        if state.pending and not state.accepted:
            usage, guild_id, reservation = state.pending
            try:
                async with asyncio.timeout(8):
                    await usage.refund(guild_id, reservation)
                event("chat_refund", outcome="refunded")
            except (SQLAlchemyError, TimeoutError):
                event("chat_refund", outcome="failed")
