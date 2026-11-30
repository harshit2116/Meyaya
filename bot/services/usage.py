"""Atomic daily allowances shared by chat, roleplay and automatic replies."""

from __future__ import annotations

from datetime import UTC, date, datetime, timedelta
from dataclasses import dataclass
import re
import time
from typing import Any
from sqlalchemy import select, update, func, case, cast, Integer, true
from sqlalchemy.dialects.postgresql import insert, array
from bot.models.usage import GuildUsage
from bot.models.guild_settings import GuildSettings
from bot.models.guild_identity import GuildIdentity
from bot.services.topgg_votes import TopggVoteService


class ChatLimitReached(Exception):
    pass


@dataclass(frozen=True)
class UsageReservation:
    day: date
    generation: int
    vote_id: str | None = None


def is_silence(text: str) -> bool:
    return re.sub(r"[^a-z_]", "", text.casefold()) == "no_reply"


class UsageService:
    def __init__(
        self,
        session_factory: Any,
        exempt_guild_id: int | None,
        *,
        vote_rewards_enabled: bool = False,
    ) -> None:
        self.sessions = session_factory
        self.exempt_guild_id = exempt_guild_id
        self.vote_rewards_enabled = vote_rewards_enabled
        self._last_activity_touch: dict[int, float] = {}

    async def _touch_activity(self, session: Any, guild_id: int) -> None:
        """Throttle guild_identities.last_activity_at updates to at most once/60s per guild."""
        now_mono = time.monotonic()
        if now_mono - self._last_activity_touch.get(guild_id, float("-inf")) < 60.0:
            return
        if len(self._last_activity_touch) >= 2048 and guild_id not in self._last_activity_touch:
            self._last_activity_touch.pop(next(iter(self._last_activity_touch)))
        self._last_activity_touch[guild_id] = now_mono
        await session.execute(
            update(GuildIdentity)
            .where(GuildIdentity.guild_id == guild_id)
            .values(last_activity_at=datetime.now(UTC))
        )

    async def reserve(self, guild_id: int, *, user_id: int | None = None) -> UsageReservation:
        now = datetime.now(UTC)
        day = now.date()
        async with self.sessions() as session:
            limit = await session.scalar(
                select(GuildSettings.daily_chat_limit).where(GuildSettings.guild_id == guild_id)
            )
            limit = 40 if limit is None else limit
            unlimited = guild_id == self.exempt_guild_id
            if limit == 0 and not unlimited:
                raise ChatLimitReached("Meyaya chat is disabled in this server.")
            base_insert = insert(GuildUsage).values(guild_id=guild_id, day=day, chats=1)
            upsert = base_insert.on_conflict_do_update(
                index_elements=[GuildUsage.guild_id, GuildUsage.day],
                set_={"chats": GuildUsage.chats + 1},
                where=true() if unlimited else GuildUsage.chats < limit,
            ).returning(GuildUsage.reset_generation)
            count = await session.scalar(upsert)
            vote_id = None
            if count is None and self.vote_rewards_enabled and user_id is not None:
                vote_id = await TopggVoteService.reserve(session, user_id, now)
                if vote_id is not None:
                    count = await session.scalar(update(GuildUsage).where(
                        GuildUsage.guild_id == guild_id, GuildUsage.day == day,
                    ).values(bonus_chats=GuildUsage.bonus_chats + 1)
                      .returning(GuildUsage.reset_generation))
            if count is None:
                vote_hint = " Use /vote to earn 20 personal bonus replies for 12 hours." if self.vote_rewards_enabled else ""
                raise ChatLimitReached(
                    f"This server has used its {limit} daily Meyaya messages. The allowance resets at midnight UTC.{vote_hint}"
                )
            await self._touch_activity(session, guild_id)
            await session.commit()
        return UsageReservation(day, count, vote_id)

    async def refund(self, guild_id: int, day: date | UsageReservation) -> None:
        reservation = day if isinstance(day, UsageReservation) else None
        actual_day = reservation.day if reservation else day
        async with self.sessions() as session:
            conditions = [GuildUsage.guild_id == guild_id, GuildUsage.day == actual_day]
            if reservation is not None and reservation.vote_id is not None:
                # Match reserve's guild-then-vote lock order to avoid deadlocks.
                await session.execute(update(GuildUsage).where(*conditions)
                    .values(bonus_chats=func.greatest(0, GuildUsage.bonus_chats - 1)))
                await TopggVoteService.refund(session, reservation.vote_id)
            else:
                if reservation is not None:
                    conditions.append(GuildUsage.reset_generation == reservation.generation)
                await session.execute(
                    update(GuildUsage)
                    .where(*conditions)
                    .values(chats=func.greatest(0, GuildUsage.chats - 1))
                )
            await self._touch_activity(session, guild_id)
            await session.commit()

    @staticmethod
    async def reset_today(session: Any, guild_id: int) -> dict[str, Any]:
        """Reset only this UTC day's chat quota, retaining all other records."""
        day = datetime.now(UTC).date()
        previous = await session.scalar(select(GuildUsage.chats).where(
            GuildUsage.guild_id == guild_id, GuildUsage.day == day).with_for_update())
        statement = insert(GuildUsage).values(guild_id=guild_id, day=day, chats=0, reset_generation=1)
        await session.execute(statement.on_conflict_do_update(
            index_elements=[GuildUsage.guild_id, GuildUsage.day],
            set_={'chats': 0, 'reset_generation': GuildUsage.reset_generation + 1}))
        return {'day': day.isoformat(), 'previous_chats': previous or 0, 'chats': 0}

    async def command_completed(self, guild_id: int, command_name: str | None = None) -> None:
        name = str(command_name)[:100] if command_name else None
        async with self.sessions() as session:
            values: dict[str, Any] = dict(guild_id=guild_id, day=datetime.now(UTC).date(), commands=1)
            changes: dict[str, Any] = {"commands": GuildUsage.commands + 1}
            if name:
                values['command_counts'] = {name: 1}
                changes['command_counts'] = func.jsonb_set(
                    GuildUsage.command_counts, array([name]),
                    func.to_jsonb(func.coalesce(cast(GuildUsage.command_counts[name].astext, Integer), 0) + 1), True)
            statement = insert(GuildUsage).values(**values)
            await session.execute(
                statement.on_conflict_do_update(
                    index_elements=[GuildUsage.guild_id, GuildUsage.day],
                    set_=changes,
                )
            )
            await self._touch_activity(session, guild_id)
            await session.commit()

    async def command_report(self, guild_id: int) -> dict[str, Any]:
        today = datetime.now(UTC).date()
        # Expand only this guild's compact daily maps; aggregate inside Postgres.
        daily = select(GuildUsage.day, GuildUsage.command_counts).where(
            GuildUsage.guild_id == guild_id).subquery('daily')
        entries = func.jsonb_each_text(daily.c.command_counts).table_valued('key', 'value').lateral()
        count = cast(entries.c.value, Integer)
        statement = select(entries.c.key.label('command'),
            func.sum(case((daily.c.day == today, count), else_=0)).label('today'),
            func.sum(case((daily.c.day >= today - timedelta(days=6), count), else_=0)).label('week'),
            func.sum(count).label('total')).select_from(daily.join(entries, true())).group_by(entries.c.key)
        async with self.sessions() as session:
            rows = (await session.execute(statement)).mappings().all()
            total = await session.scalar(select(func.coalesce(func.sum(GuildUsage.commands), 0)).where(
                GuildUsage.guild_id == guild_id))
        items = sorted((dict(row) for row in rows), key=lambda row: (-row['total'], row['command']))
        tracked = sum(row['total'] for row in items)
        return {'items': items, 'tracked_total': tracked, 'total': total,
                'unclassified_total': max(0, total - tracked), 'day': today.isoformat(),
                'scope': 'Successful command completions. Named counts start with this update; daily reset is midnight UTC.'}

    async def report(self) -> tuple[dict[int, dict[str, Any]], dict[int, int]]:
        today = datetime.now(UTC).date()
        async with self.sessions() as session:
            rows = (
                (
                    await session.execute(
                        select(
                            GuildUsage.guild_id,
                            func.sum(
                                case((GuildUsage.day == today, GuildUsage.chats), else_=0)
                            ).label("today_chats"),
                            func.sum(
                                case((GuildUsage.day == today, GuildUsage.bonus_chats), else_=0)
                            ).label("today_bonus_chats"),
                            func.sum(
                                case((GuildUsage.day == today, GuildUsage.commands), else_=0)
                            ).label("today_commands"),
                            func.sum(GuildUsage.chats + GuildUsage.bonus_chats).label("week_chats"),
                            func.sum(GuildUsage.commands).label("week_commands"),
                        )
                        .where(GuildUsage.day >= today - timedelta(days=6))
                        .group_by(GuildUsage.guild_id)
                    )
                )
                .mappings()
                .all()
            )
            settings = (
                await session.execute(
                    select(GuildSettings.guild_id, GuildSettings.daily_chat_limit)
                )
            ).all()
        result = {
            row["guild_id"]: {key: value for key, value in row.items() if key != "guild_id"}
            for row in rows
        }
        return result, {row.guild_id: row.daily_chat_limit for row in settings}
