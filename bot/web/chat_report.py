"""Aggregate bounded local telemetry. Never return message text or member IDs."""
from __future__ import annotations

from collections import Counter, defaultdict
from datetime import UTC, datetime, timedelta
import json
from math import ceil
from pathlib import Path
from typing import Any

FAILURES = frozenset({
    "provider_unavailable", "provider_deadline", "context_overflow", "delivery_failed", "partial_delivery",
    "quota_unavailable", "invalid_response", "directive_only", "empty_response", "internal_error",
})
EVENTS = {"llm_request", "llm_route_fallback", "chat_turn", "auto_turn", "chat_refund",
          "memory_change", "chat_context_size", "redis_timing", "routes_cooling_down",
          "llm_primary_deadline", "fallback_oversize", "search_deadline", "chat_delivery_error"}


def percentile(values: list[int], fraction: float) -> int | None:
    return sorted(values)[ceil(len(values) * fraction) - 1] if values else None


def chat_report(days: int, guild_id: int | None, *, directory: Path = Path("logs"),
                now: datetime | None = None) -> dict[str, Any]:
    now = now or datetime.now(UTC)
    start = now.replace(hour=0, minute=0, second=0, microsecond=0) if days == 1 else now - timedelta(days=days)
    first: datetime | None = None
    counters: dict[str, Counter[str]] = defaultdict(Counter)
    timings: dict[str, list[int]] = defaultdict(list)
    trace: dict[tuple[str, str, str], dict[str, Any]] = {}
    users: Counter[tuple[str, str]] = Counter()
    servers: set[str] = set()
    failures: list[dict[str, Any]] = []
    automatic_since = None
    first_delivery = last_delivery = None
    skipped = 0
    for suffix in (".3", ".2", ".1", ""):
        try:
            stream = (directory / ("telemetry.jsonl" + suffix)).open(encoding="utf8", errors="replace")
        except FileNotFoundError:
            continue
        except OSError:
            skipped += 1
            continue
        with stream:
            for raw in stream:
                try:
                    row = json.loads(raw)
                    stamp = datetime.fromisoformat(row["timestamp"])
                    if stamp.tzinfo is None or stamp > now:
                        continue
                except (ValueError, TypeError, KeyError):
                    skipped += 1
                    continue
                name = row.get("event")
                guild = str(row.get("guild_id") or "")
                if guild_id is not None and guild != str(guild_id):
                    continue
                if name == "chat_turn" and (first is None or stamp < first):
                    first = stamp
                if stamp < start or name not in EVENTS:
                    continue
                feature = row.get("feature")
                automatic = feature == "proactive" or name == "auto_turn"
                if feature not in {"chat", "proactive"} and name not in {"memory_change", "chat_turn", "auto_turn"}:
                    continue
                kind = "automatic" if automatic else "direct"
                turn = str(row.get("turn_id") or "")
                info = trace.setdefault((guild, kind, turn), {"attempts": 0, "fallbacks": 0}) if turn else {}
                ms = row.get("latency_ms")
                outcome = str(row.get("outcome", "unknown"))
                if name == "llm_request":
                    counters[kind + "_attempts"][str(row.get("status"))] += 1
                    if info:
                        info["attempts"] += 1
                        info["model"] = row.get("model")
                        reason = row.get("fallback_reason")
                        if reason:
                            info["reason"] = reason
                    if isinstance(row.get("total_tokens"), int):
                        counters["tokens"][kind] += row["total_tokens"]
                elif name == "llm_route_fallback" and info:
                    info["fallbacks"] += 1
                elif name == "chat_delivery_error" and info:
                    info["reason"] = "Discord " + str(row.get("code"))
                elif name in {"llm_primary_deadline", "routes_cooling_down", "fallback_oversize", "search_deadline"}:
                    counters["diagnostics"][name] += 1
                    if info:
                        info["reason"] = name
                elif name in {"memory_change", "chat_refund"}:
                    counters[name][outcome] += 1
                elif name == "chat_context_size":
                    counters["recall"]["with_facts" if row.get("memory_count") else "without_facts"] += 1
                elif name == "redis_timing" and isinstance(ms, (int, float)):
                    timings[str(row.get("operation"))].append(int(ms))
                elif name in {"chat_turn", "auto_turn"}:
                    if automatic and automatic_since is None:
                        automatic_since = stamp.isoformat()
                    counters[kind][outcome] += 1
                    if outcome == "delivered":
                        if not automatic:
                            first_delivery = first_delivery or stamp.isoformat()
                            last_delivery = stamp.isoformat()
                            size = row.get("batch_size")
                            if isinstance(size, int) and size > 1:
                                counters["grouped"]["replies"] += 1
                                counters["grouped"]["inputs"] += size
                        if isinstance(ms, (float, int)):
                            timings[kind].append(int(ms))
                        if info.get("fallbacks"):
                            counters["fallback_deliveries"][kind] += 1
                        if row.get("recovered"):
                            counters["recoveries"][kind] += 1
                        if guild:
                            servers.add(guild)
                        if guild and row.get("user_id") and not automatic:
                            users[(guild, str(row["user_id"]))] += 1
                    if outcome in FAILURES:
                        failures.append({"at": stamp.isoformat(), "kind": kind, "outcome": outcome,
                                         "latency_ms": ms, **info})
    direct = counters["direct"]
    failed = sum(direct[k] for k in FAILURES)
    resolved = direct["delivered"] + failed
    return {
        "days": days, "start": start.isoformat(), "first_turn": first.isoformat() if first else None,
        "partial": first is None or first > start or bool(skipped), "skipped": skipped,
        "first_delivery": first_delivery, "last_delivery": last_delivery,
        "automatic_since": automatic_since, "counters": dict(counters), "failed": failed,
        "reliability": round(100 * direct["delivered"] / resolved, 2) if resolved else None,
        "members": len(users), "repeat_members": sum(n > 1 for n in users.values()),
        "servers": len(servers), "slow": sum(ms > 10000 for ms in timings["direct"]),
        "latency": {k: {"p50": percentile(v, .50), "p95": percentile(v, .95)} for k, v in timings.items()},
        "failures": failures[-30:][::-1],
    }
