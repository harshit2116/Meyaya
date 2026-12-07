"""Preserve server identity and permanent last-known snapshots after the bot leaves."""

from __future__ import annotations

from collections.abc import Mapping
from datetime import UTC, datetime
from typing import Any

from sqlalchemy import case, select
from sqlalchemy.dialects.postgresql import insert

from bot.models.guild_identity import GuildEvent, GuildIdentity

_SCALAR_SNAPSHOT_KEYS = (
    "owner_username",
    "description",
    "members",
    "members_approximate",
    "online_members",
    "created_at",
    "bot_joined_at",
    "locale",
    "vanity_code",
    "banner_url",
    "splash_url",
    "readable_channels",
    "monitored_channels",
    "can_timeout",
)

_LIST_SNAPSHOT_LIMITS: dict[str, int] = {
    "features": 64,
    "bot_permissions": 64,
    "channels": 500,
    "roles": 250,
    "member_preview": 50,
}


def extract_snapshot(info: Mapping[str, Any]) -> dict[str, Any]:
    """Extract a clean, bounded display-only snapshot from live or REST server info."""
    snap: dict[str, Any] = {}
    for key in _SCALAR_SNAPSHOT_KEYS:
        val = info.get(key)
        if val is not None:
            snap[key] = val
    for key, limit in _LIST_SNAPSHOT_LIMITS.items():
        raw = info.get(key)
        if not isinstance(raw, list):
            continue
        if key == "member_preview":
            items = [item for item in raw if isinstance(item, Mapping) and not item.get("bot")][:limit]
            if items:
                snap[key] = [dict(item) for item in items]
        elif raw:
            snap[key] = [dict(item) if isinstance(item, Mapping) else item for item in raw[:limit]]
    if snap:
        snap["snapshot_at"] = datetime.now(UTC).isoformat()
    return snap


def merge_snapshot(
    existing: Mapping[str, Any] | None,
    incoming: Mapping[str, Any],
) -> dict[str, Any]:
    """Merge new server details without erasing previously captured non-empty fields."""
    merged: dict[str, Any] = dict(existing) if isinstance(existing, Mapping) else {}
    for key, value in incoming.items():
        if value is None:
            continue
        if isinstance(value, list) and not value and merged.get(key):
            continue
        if isinstance(value, str) and not value.strip() and merged.get(key):
            continue
        # Preserve a larger saved member preview if a partial cache update has fewer humans.
        if (
            key == "member_preview"
            and isinstance(value, list)
            and isinstance(merged.get("member_preview"), list)
            and len(value) < len(merged["member_preview"])
        ):
            continue
        merged[key] = value
    return merged


async def remember_identity(
    factory: Any,
    info: Mapping[str, Any],
    *,
    membership: bool | None = None,
    joined_at: datetime | None = None,
) -> None:
    guild_id = int(info["id"])
    values: dict[str, Any] = {"guild_id": guild_id, "name": info["name"]}
    for key in ("owner_id", "owner_name", "icon_url"):
        if info.get(key) is not None:
            values[key] = int(info[key]) if key == "owner_id" else info[key]

    members_val = info.get("members")
    if isinstance(members_val, int) and members_val >= 0:
        values["member_count"] = members_val

    incoming_snapshot = extract_snapshot(info)

    async with factory() as session:
        if incoming_snapshot:
            existing_snapshot = await session.scalar(
                select(GuildIdentity.snapshot).where(GuildIdentity.guild_id == guild_id)
            )
            values["snapshot"] = merge_snapshot(existing_snapshot, incoming_snapshot)

        updates: dict[str, Any] = {k: v for k, v in values.items() if k != "guild_id"}
        if values.get("owner_id") and not values.get("owner_name"):
            updates["owner_name"] = case(
                (GuildIdentity.owner_id == values["owner_id"], GuildIdentity.owner_name),
                else_=None,
            )
        upsert = insert(GuildIdentity).values(**values).on_conflict_do_update(
            index_elements=[GuildIdentity.guild_id],
            set_=updates,
        )
        if membership is None:
            await session.execute(upsert)
        else:
            row = await session.scalar(
                select(GuildIdentity)
                .from_statement(upsert.returning(GuildIdentity))
                .execution_options(populate_existing=True)
            )
            if row is not None and row.is_current != membership:
                when = datetime.now(UTC)
                if membership:
                    row.joined_at = joined_at or when
                    kind = "joined" if joined_at or row.is_current is False else "first_observed"
                else:
                    row.left_at = when
                    kind = "left"
                row.is_current = membership
                session.add(
                    GuildEvent(
                        guild_id=row.guild_id,
                        event_type=kind,
                        occurred_at=(row.joined_at if membership else when),
                        details={
                            "name": row.name,
                            "owner_id": str(row.owner_id) if row.owner_id else None,
                            "owner_name": row.owner_name,
                            "icon_url": row.icon_url,
                            "members": row.member_count,
                        },
                    )
                )
        await session.commit()


async def saved_identities(factory: Any) -> dict[int, dict[str, Any]]:
    """Load lightweight guild identity summaries without fetching JSONB snapshots."""
    async with factory() as session:
        rows = (
            await session.execute(
                select(
                    GuildIdentity.guild_id,
                    GuildIdentity.name,
                    GuildIdentity.owner_id,
                    GuildIdentity.owner_name,
                    GuildIdentity.icon_url,
                    GuildIdentity.joined_at,
                    GuildIdentity.left_at,
                    GuildIdentity.last_activity_at,
                    GuildIdentity.member_count,
                )
            )
        ).all()
        return {
            row.guild_id: {
                "id": str(row.guild_id),
                "name": row.name,
                "owner_id": str(row.owner_id) if row.owner_id else None,
                "owner_name": row.owner_name,
                "icon_url": row.icon_url,
                "members": row.member_count,
                "joined_at": row.joined_at.isoformat() if row.joined_at else None,
                "left_at": row.left_at.isoformat() if row.left_at else None,
                "last_activity_at": row.last_activity_at.isoformat() if row.last_activity_at else None,
            }
            for row in rows
        }


async def saved_server_snapshot(factory: Any, guild_id: int) -> dict[str, Any] | None:
    """Load one guild's complete saved identity and permanent last-known snapshot."""
    async with factory() as session:
        row = await session.scalar(
            select(GuildIdentity).where(GuildIdentity.guild_id == guild_id)
        )
    if row is None or not isinstance(getattr(row, "guild_id", None), int):
        return None
    snapshot = dict(row.snapshot) if isinstance(row.snapshot, Mapping) else {}
    result: dict[str, Any] = {
        **snapshot,
        "id": str(row.guild_id),
        "name": row.name,
        "owner_id": str(row.owner_id) if row.owner_id else snapshot.get("owner_id"),
        "owner_name": row.owner_name or snapshot.get("owner_name"),
        "icon_url": row.icon_url or snapshot.get("icon_url"),
        "joined_at": row.joined_at.isoformat() if row.joined_at else None,
        "left_at": row.left_at.isoformat() if row.left_at else None,
        "last_activity_at": row.last_activity_at.isoformat() if row.last_activity_at else None,
    }
    if result.get("members") is None and row.member_count is not None:
        result["members"] = row.member_count
    if result.get("bot_joined_at") is None and row.joined_at is not None:
        result["bot_joined_at"] = row.joined_at.isoformat()
    result["member_preview_lazy"] = False
    return result
