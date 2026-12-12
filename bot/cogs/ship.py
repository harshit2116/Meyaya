"""Fast randomized shipping with a clean reusable avatar card."""

from __future__ import annotations

import asyncio
from dataclasses import dataclass
import io
import logging
from secrets import SystemRandom
import time
from typing import TYPE_CHECKING, Any
from weakref import WeakValueDictionary

import aiohttp
import discord
from discord import app_commands
from discord.ext import commands

from bot.app import MeyayaBot
from bot.services.romcom import Cast
from bot.services.ship import ShipService
from bot.services.ship_letter import ship_breakdown
from bot.services.ship_card import render_ship_card, valid_avatar
from bot.utils.command_context import remember_command_result
from bot.utils.embeds import build_ship_embed
from bot.utils.image_work import image_work
from bot.utils.typing import background_typing

if TYPE_CHECKING:
    from bot.cogs.daily import DailyCog
    from bot.utils.components_v2 import MeyayaView

logger = logging.getLogger(__name__)


AVATAR_FETCH_SIZE = 512


FILENAME = "ship.png"
CACHE_TTL_SECONDS = 600
MAX_CACHE_ENTRIES = 16


@dataclass(frozen=True, slots=True)
class ByteCacheEntry:
    data: bytes
    expires_at: float


class RandomShipCommand(commands.HybridCommand[Any, ..., Any]):
    """Allow one-member and random prefix shortcuts while keeping both slash pickers."""

    async def _parse_arguments(self, ctx: commands.Context[Any]) -> None:
        index = ctx.view.index
        argument = ctx.view.read_rest().strip()
        ctx.view.index = index
        if argument.casefold() != "random":
            try:
                await super()._parse_arguments(ctx)
            except commands.MissingRequiredArgument as exc:
                if exc.param.name != "user_two":
                    raise
                if ctx.guild is None:
                    raise commands.NoPrivateMessage() from exc
                # The first mention is already resolved. Insert the sender before it.
                ctx.args.insert(-1, ctx.author)
            return
        async with background_typing(ctx.channel):
            first, second = await self.cog._random_ship_pair(ctx)
        ctx.view.read_rest()
        ctx.args = [self.cog, ctx, first, second]
        ctx.kwargs = {}


class ShipCog(commands.Cog):
    """Ship two members with a new score on every invocation."""

    def __init__(self, bot: MeyayaBot) -> None:
        self.bot = bot
        self.service = ShipService()
        self._avatar_cache: dict[object, ByteCacheEntry] = {}
        self._card_cache: dict[object, ByteCacheEntry] = {}
        self._avatar_locks: WeakValueDictionary[str, asyncio.Lock] = WeakValueDictionary()
        self._random_picker: DailyCog | None = None
        self.pair_views: set[MeyayaView] = set()

    async def cog_unload(self) -> None:
        for view in tuple(self.pair_views):
            view.stop()

    async def _random_ship_pair(
        self, ctx: commands.Context[Any]
    ) -> tuple[discord.Member, discord.Member]:
        if ctx.guild is None:
            raise commands.NoPrivateMessage()
        picker: Any = self.bot.get_cog("DailyCog")
        if picker is None:
            from bot.cogs.daily import DailyCog

            if self._random_picker is None:
                self._random_picker = DailyCog(self.bot)
            picker = self._random_picker
        try:
            candidates = list(dict.fromkeys(await picker._candidate_ids(ctx.guild)))
            rng = SystemRandom()
            selected: list[discord.Member] = []
            # Cached IDs can include members who left. Recheck the selected
            # members, retrying a bounded number without rescanning the server.
            async with asyncio.timeout(15):
                for _ in range(min(6, len(candidates))):
                    uid = rng.choice(candidates)
                    candidates.remove(uid)
                    member = ctx.guild.get_member(uid)
                    if member is None:
                        try:
                            member = await ctx.guild.fetch_member(uid)
                        except discord.NotFound:
                            continue
                    if not member.bot:
                        selected.append(member)
                    if len(selected) == 2:
                        return (selected[0], selected[1])
        except (discord.HTTPException, discord.ClientException, TimeoutError) as error:
            raise commands.BadArgument("I couldn't load the server members. Please try again shortly.") from error
        raise commands.BadArgument("I need two different human members in this server to ship randomly.")

    @commands.command(  # type: ignore[arg-type]
        cls=RandomShipCommand,
        name="ship",
        description="Cast two members in a rom-com, print a poster or take a compatibility quiz.",
    )
    @app_commands.describe(user_one="First member", user_two="Second member")
    @commands.cooldown(1, 6, commands.BucketType.member)
    async def ship(
        self,
        ctx: commands.Context[Any],
        user_one: discord.Member,
        user_two: discord.Member,
    ) -> None:
        if ctx.interaction is not None:
            await ctx.defer()
            embed, file = await self._build_ship_response(user_one, user_two, ctx=ctx)
        else:
            async with background_typing(ctx.channel):
                embed, file = await self._build_ship_response(user_one, user_two, ctx=ctx)
        from bot.views.ship import ShipView

        view = ShipView(self, getattr(ctx.guild, "id", None), getattr(ctx, "_movie_cast", None))
        if file is not None:
            view.message = await ctx.send(
                embed=embed,
                file=file,
                view=view,
                allowed_mentions=discord.AllowedMentions.none(),
            )
        else:
            view.message = await ctx.send(
                embed=embed,
                view=view,
                allowed_mentions=discord.AllowedMentions.none(),
            )

    async def _build_ship_response(
        self,
        user_one: discord.Member,
        user_two: discord.Member,
        *,
        ctx: commands.Context[Any] | None = None,
    ) -> tuple[discord.Embed, discord.File | None]:
        result = self.service.ship(user_one.id, user_two.id)
        image_bytes: bytes | None = None
        try:
            image_bytes = await self._get_ship_card(
                user_one, user_two, result.percentage, result.label
            )
        except Exception:
            logger.exception(
                "Failed to render ship card users=%s,%s",
                user_one.id,
                user_two.id,
            )

        file = (
            discord.File(io.BytesIO(image_bytes), filename=FILENAME)
            if image_bytes is not None
            else None
        )
        embed = build_ship_embed(
            user_a=user_one,
            user_b=user_two,
            percentage=result.percentage,
            label=result.label,
            attachment_filename=FILENAME if file is not None else None,
        )
        cast = Cast.create(user_one, user_two, result.percentage)
        embed.title = f"{cast.name}  ·  {cast.movie.trope}"
        if file is None:
            stats = ship_breakdown(result.percentage)
            embed.add_field(name="Cast", value=f"{discord.utils.escape_markdown(user_one.display_name)} & {discord.utils.escape_markdown(user_two.display_name)}")
            embed.add_field(name="Breakdown", value=" / ".join(f"{k.title()} {v}" for k,v in stats.items()))
        if ctx is not None:
            context: Any = ctx
            context._movie_cast = cast

            remember_command_result(
                ctx, first_id=user_one.id, first_name=user_one.display_name,
                second_id=user_two.id, second_name=user_two.display_name,
                score=result.percentage, verdict=result.label,
                ship_name=cast.name, trope=cast.movie.trope, film=cast.movie.title,
                breakdown=ship_breakdown(result.percentage),
                method="Fresh random fun score; self-love scores 100. Breakdown bars are derived from that roll, not real romantic measurements.",
            )
        return embed, file

    async def _get_ship_card(
        self,
        user_one: discord.Member,
        user_two: discord.Member,
        percentage: int,
        label: str,
        *,
        theme: str = "ship",
    ) -> bytes:
        asset_one = user_one.display_avatar.replace(
            size=AVATAR_FETCH_SIZE,
            format="png",
        )
        asset_two = user_two.display_avatar.replace(
            size=AVATAR_FETCH_SIZE,
            format="png",
        )
        card_key = (
            theme,
            percentage,
            label,
            str(asset_one.url),
            str(asset_two.url),
            user_one.display_name,
            user_two.display_name,
        )
        cached = self._get_cached(self._card_cache, card_key)
        if cached is not None:
            return cached

        if asset_one.url == asset_two.url:
            avatar_one = await self._get_avatar_bytes(asset_one)
            avatar_two = avatar_one
        else:
            avatar_one, avatar_two = await asyncio.gather(
                self._get_avatar_bytes(asset_one),
                self._get_avatar_bytes(asset_two),
            )

        image_bytes = await image_work(
            render_ship_card,
            avatar_one,
            avatar_two,
            user_one.display_name,
            user_two.display_name,
            percentage,
            label,
            theme=theme,
        )
        if avatar_one and avatar_two:
            self._put_cached(self._card_cache, card_key, image_bytes)
        return image_bytes

    async def _get_avatar_bytes(self, asset: discord.Asset) -> bytes:
        key = str(asset.url)
        cached = self._get_cached(self._avatar_cache, key)
        if cached is not None:
            return cached
        lock = self._avatar_locks.setdefault(key, asyncio.Lock())
        async with lock:
            return await self._download_avatar(asset, key)

    async def _download_avatar(self, asset: discord.Asset, key: str) -> bytes:
        cached = self._get_cached(self._avatar_cache, key)
        if cached is not None:
            return cached
        try:
            # Reuse the application's CDN connection pool, independently of
            # Discord's API connector. Bound both time and downloaded bytes.
            async with asyncio.timeout(8):
                session = getattr(self.bot, "http_session", None)
                from urllib.parse import urlparse
                parsed = urlparse(key)
                safe_cdn = parsed.scheme == "https" and (parsed.hostname or "").lower() in {
                    "cdn.discordapp.com",
                    "media.discordapp.net",
                }
                if session is not None and not session.closed and safe_cdn:
                    async with session.get(key, allow_redirects=False) as response:
                        response.raise_for_status()
                        content_len = getattr(response, "content_length", None)
                        if isinstance(content_len, int) and content_len > 2 * 1024 * 1024:
                            raise ValueError("Avatar exceeds download limit")
                        buf = bytearray()
                        async for chunk in response.content.iter_chunked(65536):
                            buf.extend(chunk)
                            if len(buf) > 2 * 1024 * 1024:
                                raise ValueError("Avatar exceeds download limit")
                        data = bytes(buf)
                else:
                    data = await asset.read()
                    if len(data) > 2 * 1024 * 1024:
                        raise ValueError("Avatar exceeds download limit")
        except (TimeoutError, aiohttp.ClientError, discord.HTTPException, OSError, ValueError):
            logger.warning("ship_avatar_unavailable; rendering initials instead", exc_info=False)
            # Keep the heart card and the other member's photo. Never cache
            # missing artwork: the next command must retry the real avatar.
            return b""
        if not await image_work(valid_avatar, data):
            logger.warning("ship_avatar_invalid; rendering initials instead")
            return b""
        self._put_cached(self._avatar_cache, key, data)
        return data

    @staticmethod
    def _get_cached(
        cache: dict[object, ByteCacheEntry],
        key: object,
    ) -> bytes | None:
        entry = cache.get(key)
        if entry is None:
            return None
        if entry.expires_at <= time.monotonic():
            cache.pop(key, None)
            return None
        return entry.data

    @staticmethod
    def _put_cached(
        cache: dict[object, ByteCacheEntry],
        key: object,
        data: bytes,
    ) -> None:
        now = time.monotonic()
        if len(cache) >= MAX_CACHE_ENTRIES and key not in cache:
            expired_keys = [
                cache_key for cache_key, entry in cache.items() if entry.expires_at <= now
            ]
            for expired_key in expired_keys:
                cache.pop(expired_key, None)
            if len(cache) >= MAX_CACHE_ENTRIES:
                cache.pop(next(iter(cache)))
        cache[key] = ByteCacheEntry(data=data, expires_at=now + CACHE_TTL_SECONDS)
        while sum(len(entry.data) for entry in cache.values()) > 4 * 1024 * 1024:
            cache.pop(next(iter(cache)))

    _render_card = staticmethod(render_ship_card)


async def setup(bot: MeyayaBot) -> None:
    await bot.add_cog(ShipCog(bot))
