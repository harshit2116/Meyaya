"""Owner-only usage aggregates. Keep message content and Discord identities out of reports."""
from __future__ import annotations

from collections import Counter, defaultdict
from datetime import UTC, datetime, timedelta
import json
from pathlib import Path
from typing import Any

from sqlalchemy import text

from bot.data.help_catalog import COMMANDS_BY_NAME
from bot.web.chat_report import FAILURES, percentile

DAILY = """
WITH days AS (
 SELECT cast(:today AS date) - i AS day FROM generate_series(0,89) AS i
), usage AS (
 SELECT day, sum(chats + bonus_chats)::bigint replies, sum(commands)::bigint commands
 FROM guild_usage WHERE day >= :start GROUP BY day
), voice AS (
 SELECT day, count(*) sessions, round(sum(seconds))::bigint seconds
 FROM guild_voice_usage WHERE day >= :start GROUP BY day
), events AS (
 SELECT (occurred_at AT TIME ZONE 'UTC')::date AS day,
 count(*) FILTER (WHERE event_type='joined') gained, count(*) FILTER (WHERE event_type='left') lost
 FROM guild_events WHERE occurred_at >= :midnight GROUP BY 1
)
SELECT day::text AS date, coalesce(replies,0) replies, coalesce(commands,0) commands,
 coalesce(sessions,0) sessions, coalesce(seconds,0) seconds,
 coalesce(gained,0) gained, coalesce(lost,0) lost
FROM days LEFT JOIN usage USING(day) LEFT JOIN voice USING(day) LEFT JOIN events USING(day)
ORDER BY day
"""
COMMANDS = """
SELECT c.key AS name,
 sum(c.value::bigint) FILTER (WHERE day >= CAST(:today AS date) - 6)::bigint AS week,
 sum(c.value::bigint) FILTER (WHERE day BETWEEN CAST(:today AS date) - 13 AND CAST(:today AS date) - 7)::bigint AS previous,
 sum(c.value::bigint) FILTER (WHERE day = CAST(:today AS date) - 1)::bigint AS yesterday,
 sum(c.value::bigint) FILTER (WHERE day >= CAST(:today AS date) - 29)::bigint AS month,
 sum(c.value::bigint)::bigint AS quarter
FROM guild_usage CROSS JOIN LATERAL jsonb_each_text(command_counts) c
WHERE day BETWEEN :start AND :today GROUP BY c.key
"""
# Collapse grouped messages before measuring a conversation. No raw chat fields leave SQL.
ACTIVITY = """
WITH recent AS (
 SELECT user_id, guild_id, channel_id, created_at, kind, coalesce(turn_id,event_id) AS turn,
 CASE WHEN kind='command' THEN split_part(content, chr(10), 1) END AS command
 FROM request_logs WHERE created_at >= :recent AND created_at <= :now AND kind IN ('command','chat')
), people AS (
 SELECT user_id, min(created_at) AS first_seen, max(created_at) AS last_seen FROM recent GROUP BY user_id
), turns AS (
 SELECT guild_id,channel_id,user_id,turn,min(created_at) AS at_time FROM recent
 WHERE kind='chat' GROUP BY 1,2,3,4
), gaps AS (
 SELECT at_time - lag(at_time) OVER (PARTITION BY guild_id,channel_id,user_id ORDER BY at_time) AS gap
 FROM turns
)
SELECT 'hour' AS kind, to_char(created_at AT TIME ZONE 'UTC','YYYY-MM-DD HH24') AS label,
 count(*) AS amount, count(distinct user_id) AS people FROM recent GROUP BY 2
UNION ALL SELECT 'command', command, count(*), count(distinct user_id) FROM recent WHERE kind='command' GROUP BY command
UNION ALL SELECT 'day', (created_at AT TIME ZONE 'UTC')::date::text, count(*), count(distinct user_id) FROM recent GROUP BY 2
UNION ALL SELECT 'audience','all',count(*),count(*) FILTER (WHERE last_seen >= :today_utc AND first_seen < :today_utc) FROM people
UNION ALL SELECT 'depth','all',count(*),count(*) FILTER (WHERE gap IS NULL OR gap > interval '30 minutes') FROM gaps
"""
ENGAGEMENT = """
SELECT guild_id::text AS id, count(*) FILTER (WHERE day >= CAST(:today AS date) - 6
 AND chats + bonus_chats + commands > 0) AS active,
 sum(chats + bonus_chats + commands) FILTER (WHERE day < CAST(:today AS date) - 6)::bigint AS previous
FROM guild_usage WHERE day BETWEEN CAST(:today AS date) - 13 AND :today GROUP BY guild_id
"""
STABILITY = """
SELECT count(*) AS sessions, count(*) FILTER (WHERE partial) AS partial,
 count(*) FILTER (WHERE coverage_reasons ? 'reconnect') AS reconnects,
 count(*) FILTER (WHERE status='interrupted' OR coverage_reasons ? 'interrupted_playback') AS interrupted
FROM voice_summaries WHERE ended_at >= :recent AND ended_at <= :now
"""


def telemetry(now: datetime, directory: Path = Path("logs")) -> dict[str, Any]:
    start = now - timedelta(days=7)
    yesterday = now.date() - timedelta(days=1)
    models: dict[str, Counter[str]] = defaultdict(Counter)
    latency: dict[str, list[int]] = defaultdict(list)
    timings: dict[str, Counter[str]] = defaultdict(Counter)
    tokens: Counter[str] = Counter()
    failures: Counter[str] = Counter()
    totals: Counter[str] = Counter()
    fallback: set[tuple[str, str, str]] = set()
    first = None
    for suffix in (".3", ".2", ".1", ""):
        try:
            stream = (directory / ("telemetry.jsonl" + suffix)).open(encoding="utf8", errors="replace")
        except OSError:
            continue
        with stream:
            for line in stream:
                try:
                    row = json.loads(line)
                    stamp = datetime.fromisoformat(row["timestamp"]).astimezone(UTC)
                    if not start <= stamp <= now:
                        continue
                    event = row["event"]
                    first = min(stamp, first or stamp)
                    feature = str(row.get("feature") or "other")
                    key = (str(row.get("guild_id")), feature, str(row.get("turn_id")))
                    if event == "llm_request":
                        name = str(row.get("model") or "Unknown")
                        models[name]["attempts"] += 1
                        models[name]["success"] += int(row.get("status") == "success")
                        used = int(row.get("total_tokens") or 0)
                        tokens[feature] += used
                        models[name]["tokens"] += used
                        if row.get("latency_ms") is not None:
                            latency[name].append(int(row["latency_ms"]))
                    elif event == "command_timing":
                        cmd = timings[str(row["command"])]
                        cmd["attempts"] += 1
                        cmd["errors"] += int(row["status"] == "error")
                        cmd["ms"] += int(row["total_ms"])
                    elif event == "chat_context_size" and feature == "chat":
                        totals["contexts"] += 1
                        totals["recall"] += int(bool(row.get("memory_count")))
                    elif event == "llm_route_fallback" and row.get("turn_id"):
                        fallback.add(key)
                    elif event == "chat_turn":
                        failed = row.get("outcome") in FAILURES
                        delivered = row.get("outcome") == "delivered"
                        totals["direct"] += int(failed or delivered)
                        totals["fallback"] += int((failed or delivered) and key in fallback)
                        if failed:
                            failures[row["outcome"]] += 1
                        if stamp.date() == yesterday:
                            totals["yesterday_delivered"] += int(delivered)
                            totals["yesterday_failed"] += int(failed)
                            totals["yesterday_recovered"] += int(delivered and key in fallback)
                except (KeyError, TypeError, ValueError, OverflowError):
                    continue
    return dict(first=first.isoformat() if first else None, tokens=dict(tokens), totals=dict(totals),
                failures=dict(failures), timings=dict(timings),
                models=[dict(name=name, p50=percentile(latency[name], .5), p95=percentile(latency[name], .95),
                             **counts) for name, counts in models.items()])


async def analytics(bot: Any, runtime: dict[str, Any], now: datetime) -> dict[str, Any]:
    today = now.replace(hour=0, minute=0, second=0, microsecond=0)
    start = today - timedelta(days=89)
    params = dict(today=today.date(), start=start.date(), midnight=start, today_utc=today,
                  recent=now - timedelta(days=7), now=now)
    async with bot.db_session() as session:
        async def query(sql: str) -> list[dict[str, Any]]:
            result = await session.execute(text(sql), params)
            return [dict(row) for row in result.mappings()]

        daily = await query(DAILY)
        commands = {row["name"]: row for row in await query(COMMANDS)}
        activity = await query(ACTIVITY)
        voice = (await query(STABILITY))[0]
        engagement = {r["id"]: r for r in await query(ENGAGEMENT)}
    hours = [[0] * 24 for _ in range(7)]
    audience: dict[str, int] = {}
    days: dict[str, int] = {}
    users: dict[str, int] = {}
    for row in activity:
        label, amount, people = row["label"], row["amount"], row["people"]
        if row["kind"] == "hour":
            stamp = datetime.strptime(label, "%Y-%m-%d %H")
            hours[stamp.weekday()][stamp.hour] += amount
        elif row["kind"] == "day":
            days[label] = people
        elif row["kind"] == "command":
            users[label] = people
        elif row["kind"] == "audience":
            audience.update(weekly=amount, returning=people)
        elif row["kind"] == "depth":
            audience.update(turns=amount, conversations=people)
    for day in daily[-7:]:
        day["users"] = days.get(day["date"], 0)
    timings = runtime.get("timings", {})
    names = set(commands) | set(timings) | set(users)
    for name in COMMANDS_BY_NAME:
        if not any(cmd.split(" ")[0] == name for cmd in names):
            names.add(name)
    return dict(generated=now.isoformat(), engagement=engagement, daily=daily, hours=hours, voice=voice,
                audience=audience, runtime={k:v for k,v in runtime.items() if k != 'timings'}, commands=[
                    dict(**commands.get(name, {"name": name}), users=users.get(name, 0),
                         **timings.get(name, {})) for name in sorted(names)])
