"""Purradox. A single open catch in each opted-in server."""

from __future__ import annotations

import asyncio
import logging
import secrets
import time
from io import BytesIO
from pathlib import Path
from contextlib import ExitStack, closing, suppress
from typing import Any, Literal, NamedTuple

import discord
from discord.ext import commands, tasks
from sqlalchemy import delete, func, select, update, or_
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.exc import SQLAlchemyError

from bot.app import MeyayaBot
from bot.models.cats import Cafe, Catch
from bot.views.cat_room import CatRoom, avatar_colours
from bot.views.purradox import Album, leaderboard, setup_card
from bot.services.mooncats import (
    CATS,
    COLOURS,
    GUESTS,
    ODDS,
    PHOTOS,
    PROFILES,
    framed_photo,
    photo,
    visitor,
)

log = logging.getLogger(__name__)
FEATURE = "Multiplayer Games"
Action = Literal["album", "room", "leaderboard", "status", "setup", "stop"]


class Slot(NamedTuple):
    channel: int
    due: int
    active: int | None = None
    cat: str | None = None


# Separate galleries remain available for external links and upload fallbacks.
# Each tier has a distinct reading order, accent and catch mark.
STYLES = {
    "Neighbour": ("♡", "banner name photo detail"),
    "Wanderer": ("➜", "banner photo name rule detail"),
    "Moonbeam": ("☾", "banner name detail photo"),
    "Starlight": ("✧", "banner detail rule photo name"),
    "Celestial": ("☀", "banner hero photo rule detail"),
    "Cult Favourite": ("◈", "banner photo rule name detail"),
    "Viral": ("»", "banner name rule photo detail"),
    "Iconic": ("✦", "banner hero photo detail"),
    "Legendary": ("♛", "banner photo hero rule detail"),
    "Mythic": ("◆", "banner rule hero photo rule detail"),
}


def banner_path(tier: str) -> Path:
    return PHOTOS / ("tier-" + tier.lower().replace(" ", "-") + ".png")


def arrival(cat: str, media: str, *, combined: bool = False) -> discord.ui.LayoutView:
    tier = CATS[cat]
    mark, layout = STYLES[tier]
    guest = GUESTS.get(cat, {})
    line = guest.get("line")
    title = line if cat == "Larry" and line else cat
    if line and line not in title:
        title += f"\n*{line}*"
    odds = "1 in 1,000" if cat == "Larry" else f"{ODDS[tier]:g}% tier chance"
    detail = "Meme cat" if guest else "  ·  ".join(part.title() for part in PROFILES[cat])
    footer = f"-# {mark}  {detail}    ·    {odds}"
    if "author" in guest:
        footer += (
            f"\n-# [{guest['author']}]({guest['source']}) · [{guest['license']}]({guest['url']})"
        )
    card: discord.ui.Container[Any] = discord.ui.Container(accent_colour=COLOURS[tier])
    if combined:
        layout = "photo hero rule detail" if "hero" in layout else "photo name rule detail"
    for part in layout.split():
        if part == "banner":
            item = discord.MediaGalleryItem(
                f"attachment://{banner_path(tier).name}", description=f"Purradox · {tier}"
            )
            card.add_item(discord.ui.MediaGallery(item))
        elif part == "photo":
            card.add_item(discord.ui.MediaGallery(discord.MediaGalleryItem(media, description=cat)))
        elif part == "rule":
            card.add_item(discord.ui.Separator())
        elif part == "detail":
            card.add_item(discord.ui.TextDisplay(footer))
        else:
            size = "#" if part == "hero" else "##"
            card.add_item(discord.ui.TextDisplay(f"{size} {title}"))
    view = discord.ui.LayoutView(timeout=None)
    view.add_item(card)
    return view


def caught(cat: str, uid: int, elapsed: float, count: int) -> discord.ui.LayoutView:
    tier = CATS[cat]
    label = "New in your album" if count == 1 else f"{count} in your album"
    view = discord.ui.LayoutView(timeout=None)
    view.add_item(
        discord.ui.Container(
            discord.ui.TextDisplay(
                f"-# {STYLES[tier][0]}  CAUGHT    ·    {tier.upper()}\n## {cat} chose you!\n<@{uid}>  ·  **{elapsed:,.3f}s**"
            ),
            discord.ui.Separator(),
            discord.ui.TextDisplay(f"-# {label}    ✧    /cats album"),
            accent_colour=COLOURS[tier],
        )
    )
    return view


class CatsCog(commands.Cog):
    def __init__(self, bot: MeyayaBot):
        self.bot = bot
        self.schedule: dict[int, Slot] = {}
        self.locks: dict[int, asyncio.Lock] = {}
        self.loaded = False
        self.last_guest: dict[int, str] = {}
        self.last_photo: dict[tuple[int, str], Path] = {}

    @commands.Cog.listener()
    async def on_ready(self) -> None:
        if not self.clock.is_running():
            self.clock.start()

    async def cog_unload(self) -> None:
        self.clock.cancel()

    async def restore(self) -> None:
        async with self.bot.db_session() as db:
            for row in await db.scalars(select(Cafe)):
                self.schedule.setdefault(
                    row.guild_id, Slot(row.channel_id, row.next_visit, row.active_id, row.species)
                )
        self.loaded = True

    @tasks.loop(seconds=2)
    async def clock(self) -> None:
        if not self.bot.is_ready():
            return
        if not self.loaded:
            try:
                await self.restore()
            except (SQLAlchemyError, OSError, TimeoutError):
                log.warning("Cat schedules unavailable. Check migration 0046_cats.")
                await asyncio.sleep(60)
                return
        for gid, slot in list(self.schedule.items()):
            if slot.active or slot.due > time.time() or not self.bot.feature_enabled(gid, FEATURE):
                continue
            async with self.locks.setdefault(gid, asyncio.Lock()):
                if self.schedule.get(gid) != slot:
                    continue
                try:
                    await self.spawn(gid, slot)
                except Exception:
                    log.exception("Could not deliver cat for guild %s", gid)
                    self.schedule[gid] = slot._replace(due=int(time.time()) + 120)

    async def spawn(self, gid: int, slot: Slot) -> None:
        channel = self.bot.get_channel(slot.channel)
        if (
            not isinstance(channel, (discord.TextChannel, discord.Thread))
            or channel.guild.id != gid
        ):
            self.schedule[gid] = slot._replace(due=int(time.time()) + 120)
            return
        now = int(time.time())
        # Reserve delivery without holding a database connection during the upload.
        async with self.bot.db_session() as db:
            claim = await db.scalar(
                update(Cafe)
                .where(
                    Cafe.guild_id == gid,
                    Cafe.channel_id == slot.channel,
                    Cafe.active_id.is_(None),
                    Cafe.next_visit <= now,
                )
                .values(next_visit=now + 90)
                .returning(Cafe.guild_id)
            )
            await db.commit()
        if not claim:
            self.schedule[gid] = slot._replace(due=now + 90)
            return
        cat = visitor(self.last_guest.get(gid))
        guest = GUESTS.get(cat, {})
        try:
            with ExitStack() as stack:
                banner = banner_path(CATS[cat])
                files: list[discord.File] = []
                combined = False
                if "image" in guest:
                    media = guest["image"]
                else:
                    path = (
                        PHOTOS / guest["file"]
                        if guest
                        else await asyncio.to_thread(photo, cat, self.last_photo.get((gid, cat)))
                    )
                    try:
                        framed = await asyncio.to_thread(framed_photo, path, banner)
                    except (OSError, ValueError):
                        log.warning("Using original Purradox photo for %s", cat)
                        framed = None
                    if framed is None:
                        upload = discord.File(path, description=cat)
                    else:
                        combined = True
                        stream = stack.enter_context(BytesIO(framed))
                        ext = "gif" if framed.startswith(b"GIF") else "jpg"
                        upload = discord.File(stream, filename=f"purradox.{ext}", description=cat)
                    media = f"attachment://{upload.filename}"
                    files.append(stack.enter_context(closing(upload)))
                if not combined:
                    files.insert(0, stack.enter_context(closing(discord.File(banner))))
                post = await channel.send(view=arrival(cat, media, combined=combined), files=files)
        except (discord.Forbidden, discord.NotFound):
            await self.disable(gid)
            return
        try:
            async with self.bot.db_session() as db:
                saved = await db.scalar(
                    update(Cafe)
                    .where(
                        Cafe.guild_id == gid,
                        Cafe.channel_id == slot.channel,
                        Cafe.active_id.is_(None),
                        Cafe.next_visit == now + 90,
                    )
                    .values(active_id=post.id, species=cat, next_visit=0)
                    .returning(Cafe.guild_id)
                )
                await db.commit()
        except Exception:
            with suppress(discord.HTTPException):
                await post.delete()
            raise
        if saved:
            if guest:
                self.last_guest[gid] = cat
            else:
                self.last_photo[gid, cat] = path
            self.schedule[gid] = Slot(slot.channel, 0, post.id, cat)
        else:
            await post.delete()

    def is_game_channel(self, message: discord.Message) -> bool:
        if not message.guild:
            return False
        gid = message.guild.id
        slot = self.schedule.get(gid)
        return bool(
            slot and slot.channel == message.channel.id and self.bot.feature_enabled(gid, FEATURE)
        )

    async def catch(self, message: discord.Message) -> bool:
        if (
            not message.guild
            or message.author.bot
            or message.webhook_id
            or message.content.strip().casefold() != "cat"
            or not self.is_game_channel(message)
        ):
            return False
        gid = message.guild.id
        uid = message.author.id
        async with self.locks.setdefault(gid, asyncio.Lock()):
            slot = self.schedule.get(gid)
            if (
                not slot
                or slot.channel != message.channel.id
                or not slot.active
                or not slot.cat
                or message.id <= slot.active
            ):
                return True
            cat = slot.cat
            due = int(time.time()) + 60 + secrets.randbelow(541)
            async with self.bot.db_session() as db:
                claimed = await db.scalar(
                    update(Cafe)
                    .where(
                        Cafe.guild_id == gid,
                        Cafe.channel_id == slot.channel,
                        Cafe.active_id == slot.active,
                    )
                    .values(active_id=None, species=None, next_visit=due)
                    .returning(Cafe.guild_id)
                )
                if not claimed:
                    return True
                db.add(Catch(message_id=slot.active, guild_id=gid, user_id=uid, species=cat))
                await db.flush()
                count = await db.scalar(
                    select(func.count())
                    .select_from(Catch)
                    .where(Catch.guild_id == gid, Catch.user_id == uid, Catch.species == cat)
                )
                await db.commit()
            self.schedule[gid] = Slot(slot.channel, due)
        elapsed = (message.created_at - discord.utils.snowflake_time(slot.active)).total_seconds()
        await message.channel.send(
            view=caught(cat, uid, elapsed, count or 1),
            allowed_mentions=discord.AllowedMentions.none(),
        )
        return True

    async def disable(self, gid: int) -> None:
        async with self.bot.db_session() as db:
            await db.execute(delete(Cafe).where(Cafe.guild_id == gid))
            await db.commit()
        self.schedule.pop(gid, None)

    async def send_panel(
        self, ctx: commands.Context[Any], name: str, view: discord.ui.LayoutView
    ) -> discord.Message:
        if ctx.bot_permissions.attach_files:
            with closing(discord.File(PHOTOS / f"{name}.png")) as banner:
                return await ctx.send(
                    view=view, file=banner, allowed_mentions=discord.AllowedMentions.none()
                )
        return await ctx.send(view=view, allowed_mentions=discord.AllowedMentions.none())

    @commands.hybrid_command(  # type: ignore[arg-type]
        name="cats", description="Type cat to catch visiting cats and fill your Purradox album."
    )
    @commands.guild_only()
    async def cats(self, ctx: commands.Context[Any], action: Action = "album") -> None:
        if not ctx.guild:
            return
        gid = ctx.guild.id
        if action in ("setup", "stop"):
            if not ctx.permissions.manage_guild:
                await ctx.send("You need Manage Server to change automatic visits.", ephemeral=True)
                return
            if action == "setup" and (
                not isinstance(ctx.channel, (discord.TextChannel, discord.Thread))
                or not (ctx.bot_permissions.attach_files and ctx.bot_permissions.embed_links)
            ):
                await ctx.send("Choose a text channel where I can attach photos and embed links.")
                return
            await ctx.defer()
            async with self.locks.setdefault(gid, asyncio.Lock()):
                if action == "stop":
                    await self.disable(gid)
                    await ctx.send("Visits stopped. Your albums are safe.")
                    return
                async with self.bot.db_session() as db:
                    added = await db.scalar(
                        insert(Cafe)
                        .values(guild_id=gid, channel_id=ctx.channel.id, next_visit=0)
                        .on_conflict_do_nothing()
                        .returning(Cafe.guild_id)
                    )
                    existing = await db.get(Cafe, gid) if not added else None
                    current = existing.channel_id if existing else ctx.channel.id
                    await db.commit()
                if added:
                    self.schedule[gid] = Slot(ctx.channel.id, 0)
            await self.send_panel(
                ctx, "setup", setup_card(current, bool(added), ctx.bot_permissions.attach_files)
            )
            return
        if action == "status":
            slot = self.schedule.get(gid)
            status = "Closed · Managers can enable Purradox with `/cats setup`."
            if slot:
                status = f"<#{slot.channel}> · " + (
                    f"**{slot.cat}** is waiting!"
                    if slot.active
                    else "Waiting for the next visitor."
                )
            await ctx.send(
                f"**✦ Purradox**\n{status}\nAnother cat arrives 1 to 10 minutes after each catch."
            )
            return
        if action == "room" and not ctx.bot_permissions.attach_files:
            await ctx.send("I need Attach Files to show your cat cottage.", ephemeral=True)
            return
        await ctx.defer()
        uid = ctx.author.id
        art = ctx.bot_permissions.attach_files
        async with self.bot.db_session() as db:
            if action == "leaderboard":
                unique = func.count(Catch.species.distinct())
                total = func.count()
                ranked = (
                    select(
                        Catch.user_id,
                        unique.label("kinds"),
                        total.label("total"),
                        func.row_number()
                        .over(order_by=(unique.desc(), total.desc(), Catch.user_id))
                        .label("position"),
                    )
                    .where(Catch.guild_id == gid)
                    .group_by(Catch.user_id)
                    .subquery()
                )
                rows = await db.execute(
                    select(ranked)
                    .where(or_(ranked.c.position <= 10, ranked.c.user_id == uid))
                    .order_by(ranked.c.position)
                )
                board = [(user, kinds, n, rank) for user, kinds, n, rank in rows]
            else:
                counts = await db.execute(
                    select(Catch.species, func.count())
                    .where(Catch.guild_id == gid, Catch.user_id == uid)
                    .group_by(Catch.species)
                )
                owned = {name: n for name, n in counts}
        if action == "leaderboard":
            await self.send_panel(ctx, "leaderboard", leaderboard(board, uid, art))
        elif action == "room":
            room = CatRoom(gid, uid, owned, await avatar_colours(ctx.author))
            with closing(await room.draw()) as file:
                room.message = await ctx.send(
                    view=room, file=file, allowed_mentions=discord.AllowedMentions.none()
                )
        else:
            album = Album(uid, ctx.author.display_name, owned, art)
            album.message = await self.send_panel(ctx, "album", album)


async def setup(bot: MeyayaBot) -> None:
    await bot.add_cog(CatsCog(bot))
