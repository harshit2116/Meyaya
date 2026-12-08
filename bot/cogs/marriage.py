"""Consent-first marriage proposals, celestial certificates, vow keepsakes, and divorce commands."""

from __future__ import annotations

import asyncio
from dataclasses import dataclass
from datetime import datetime
import io
import logging
import time
from typing import Any
from urllib.parse import urlparse
from weakref import WeakValueDictionary

import aiohttp
import discord
from discord import app_commands
from discord.ext import commands

from bot.app import MeyayaBot
from bot.services.marriage import MarriageSummary, PendingProposalError, PendingProposalRegistry
from bot.services.marriage_card import (
    render_marriage_certificate,
    render_proposal_card,
    render_vow_card,
)
from bot.services.ship_card import valid_avatar
from bot.utils.image_work import image_work
from bot.utils.member_names import MemberNames
from bot.utils.render_status import ensure_text_permissions
from bot.utils.typing import background_typing
from bot.views.marriage import (
    CERTIFICATE_FILENAME,
    MAX_VOW_LENGTH,
    PROPOSAL_FILENAME,
    VOW_FILENAME,
    DivorceConfirmationView,
    MarriageCertificateView,
    MarriageProposalView,
    VowModal,
    build_divorce_embed,
    build_marriage_certificate_embed,
    build_proposal_embed,
    build_single_status_embed,
    build_vow_embed,
)

logger = logging.getLogger(__name__)

AVATAR_FETCH_SIZE = 512
CACHE_TTL_SECONDS = 600
MAX_CACHE_ENTRIES = 24
MAX_CACHE_BYTES = 4 * 1024 * 1024
MAX_NOTE_LENGTH = 160
SAFE_DISCORD_CDN_HOSTS = frozenset({"cdn.discordapp.com", "media.discordapp.net"})


@dataclass(frozen=True, slots=True)
class _AvatarCacheEntry:
    data: bytes
    expires_at: float


class MarriageCog(commands.Cog):
    """Manage Meyaya marriages with explicit consent, celestial cards, and safe confirmation."""

    def __init__(self, bot: MeyayaBot) -> None:
        self.bot = bot
        self.member_names = MemberNames(bot)
        self.pending = PendingProposalRegistry()
        self._avatar_cache: dict[str, _AvatarCacheEntry] = {}
        self._avatar_locks: WeakValueDictionary[str, asyncio.Lock] = WeakValueDictionary()

    @commands.hybrid_command(  # type: ignore[arg-type]
        name="marry",
        description="Send a celestial marriage proposal with an optional personal note.",
    )
    @app_commands.describe(
        user="Member you want to propose to",
        note="Optional romantic note shown on your proposal card (up to 160 characters)",
    )
    @commands.cooldown(1, 30, commands.BucketType.member)
    async def marry(
        self,
        ctx: commands.Context[Any],
        user: discord.Member,
        *,
        note: str | None = None,
    ) -> None:
        if not await ensure_text_permissions(ctx, "send a marriage proposal card", require_attach=True):
            return
        if ctx.interaction is not None:
            await ctx.defer()
            content, embed, view, file = await self._build_proposal(ctx.author, user, note=note)
        else:
            async with background_typing(ctx.channel):
                content, embed, view, file = await self._build_proposal(ctx.author, user, note=note)
        send_kwargs: dict[str, Any] = {
            "content": content,
            "embed": embed or discord.utils.MISSING,
            "view": view or discord.utils.MISSING,
            "allowed_mentions": discord.AllowedMentions(users=True),
        }
        if file is not None:
            send_kwargs["file"] = file
        message = await ctx.send(**send_kwargs)
        if view is not None:
            view.message = message

    @commands.hybrid_command(  # type: ignore[arg-type]
        name="marriage",
        description="View a member's official Meyaya marriage certificate and milestones.",
    )
    @app_commands.describe(member="Member to inspect; defaults to you")
    async def marriage(
        self,
        ctx: commands.Context[Any],
        member: discord.Member | None = None,
    ) -> None:
        if not await ensure_text_permissions(ctx, "display a marriage certificate", require_attach=True):
            return
        target = member or ctx.author
        if ctx.interaction is not None:
            await ctx.defer()
            async with self.bot.db_session() as session:
                summary = await self.bot.build_marriage_service(session).get_summary(target.id)
        else:
            async with background_typing(ctx.channel):
                async with self.bot.db_session() as session:
                    summary = await self.bot.build_marriage_service(session).get_summary(target.id)

        if summary is None:
            await ctx.send(
                embed=build_single_status_embed(target),
                allowed_mentions=discord.AllowedMentions.none(),
            )
            return

        cert_file = await self._render_certificate_for_summary(ctx.guild, target, summary)
        embed_kwargs: dict[str, Any] = {
            "user_a_id": target.id,
            "user_b_id": summary.partner_id,
            "marriage_id": summary.marriage_id,
            "married_at": summary.married_at,
            "days_together": summary.days_together,
            "next_anniversary": summary.next_anniversary,
            "days_until_anniversary": summary.days_until_anniversary,
            "anniversary_progress_pct": summary.anniversary_progress_pct,
            "just_married": False,
            "has_image": cert_file is not None,
            "fallback_thumbnail_url": str(target.display_avatar.url),
        }
        embed = build_marriage_certificate_embed(**embed_kwargs)
        view = MarriageCertificateView(
            self.bot,
            spouse_ids=(target.id, summary.partner_id),
            embed_kwargs=embed_kwargs,
            cog=self,
        )
        send_kwargs: dict[str, Any] = {
            "embed": embed,
            "view": view,
            "allowed_mentions": discord.AllowedMentions.none(),
        }
        if cert_file is not None:
            send_kwargs["file"] = cert_file
        view.message = await ctx.send(**send_kwargs)

    @commands.hybrid_command(  # type: ignore[arg-type]
        name="renewvows",
        description="Seal a new keepsake vow card to your current spouse.",
    )
    @app_commands.describe(vow="Your vow, up to 500 characters (leave blank to open the vow writer)")
    async def renewvows(
        self,
        ctx: commands.Context[Any],
        *,
        vow: str | None = None,
    ) -> None:
        clean_vow = " ".join(vow.split())[:MAX_VOW_LENGTH] if vow else ""
        if not clean_vow:
            if ctx.interaction is not None:
                await ctx.interaction.response.send_modal(
                    VowModal(
                        bot=self.bot,
                        title="Renew Your Vows",
                        placeholder="Write a heartfelt vow to your spouse...",
                        cog=self,
                    )
                )
                return
            await ctx.send(
                "Write a vow after the command, or run `/renewvows` with no text to open the vow writer."
            )
            return

        if not await ensure_text_permissions(ctx, "send your vow keepsake card", require_attach=True):
            return
        if ctx.interaction is not None:
            await ctx.defer()
            async with self.bot.db_session() as session:
                summary = await self.bot.build_marriage_service(session).get_summary(ctx.author.id)
        else:
            async with background_typing(ctx.channel):
                async with self.bot.db_session() as session:
                    summary = await self.bot.build_marriage_service(session).get_summary(ctx.author.id)

        if summary is None:
            await ctx.send("You need to be married before renewing your vows.")
            return

        vow_file = await self.render_vow_file(
            guild=ctx.guild,
            author=ctx.author,
            summary=summary,
            vow_text=clean_vow,
        )
        embed = build_vow_embed(
            author_id=ctx.author.id,
            partner_id=summary.partner_id,
            vow_text=clean_vow,
            summary=summary,
            has_image=vow_file is not None,
            fallback_thumbnail_url=str(ctx.author.display_avatar.url),
        )
        send_kwargs: dict[str, Any] = {
            "embed": embed,
            "allowed_mentions": discord.AllowedMentions.none(),
        }
        if vow_file is not None:
            send_kwargs["file"] = vow_file
        await ctx.send(**send_kwargs)

    @commands.hybrid_command(  # type: ignore[arg-type]
        name="divorce",
        description="Request a confirmed divorce from your current spouse.",
    )
    async def divorce(self, ctx: commands.Context[Any]) -> None:
        if ctx.interaction is not None:
            await ctx.defer()
        async with self.bot.db_session() as session:
            summary = await self.bot.build_marriage_service(session).get_summary(ctx.author.id)
        if summary is None:
            await ctx.send("You are not married to anyone right now.")
            return

        partner = await self.member_names.resolve(ctx.guild, summary.partner_id, historical=True)
        partner_name = partner.display_name if partner is not None else "Unavailable member"
        embed = build_divorce_embed(ctx.author, summary, partner_name=partner_name)
        view = DivorceConfirmationView(
            self.bot,
            ctx.author.id,
            summary.partner_id,
            summary.marriage_id,
        )
        view.message = await ctx.send(
            embed=embed,
            view=view,
            allowed_mentions=discord.AllowedMentions.none(),
        )

    async def _build_proposal(
        self,
        proposer: discord.abc.User,
        target: discord.abc.User,
        *,
        note: str | None = None,
    ) -> tuple[str | None, discord.Embed | None, MarriageProposalView | None, discord.File | None]:
        """Build the same proposal flow for commands and validated natural actions."""

        if proposer.id == target.id:
            return "You cannot propose to yourself.", None, None, None
        if target.bot:
            return "Bots are not eligible for Meyaya marriage.", None, None, None

        try:
            await self.pending.reserve(proposer.id, target.id)
        except PendingProposalError as exc:
            return str(exc), None, None, None

        async with self.bot.db_session() as session:
            service = self.bot.build_marriage_service(session)
            occupied = await service.married_user_ids(proposer.id, target.id)
            if proposer.id in occupied:
                await self.pending.release(proposer.id, target.id)
                return "You are already married. Use `/marriage` to view it.", None, None, None
            if target.id in occupied:
                await self.pending.release(proposer.id, target.id)
                return f"{target.display_name} is already married.", None, None, None

        clean_note = " ".join(note.split())[:MAX_NOTE_LENGTH] if note else None
        proposal_file = await self._render_proposal_file(proposer, target, note=clean_note)
        embed = build_proposal_embed(
            proposer,
            target,
            note=clean_note,
            has_image=proposal_file is not None,
        )
        view = MarriageProposalView(
            self.bot,
            proposer.id,
            target.id,
            self.pending,
            proposer_name=proposer.display_name,
            target_name=target.display_name,
            note=clean_note,
            cog=self,
        )
        return target.mention, embed, view, proposal_file

    async def _render_proposal_file(
        self,
        proposer: discord.abc.User,
        target: discord.abc.User,
        *,
        note: str | None = None,
    ) -> discord.File | None:
        try:
            avatar_one, avatar_two = await self._fetch_pair_avatars(
                proposer.display_avatar.with_size(AVATAR_FETCH_SIZE),
                target.display_avatar.with_size(AVATAR_FETCH_SIZE),
            )
            image_bytes = await image_work(
                render_proposal_card,
                avatar_one,
                avatar_two,
                proposer.display_name,
                target.display_name,
                note=note,
            )
            return discord.File(io.BytesIO(image_bytes), filename=PROPOSAL_FILENAME)
        except Exception:
            logger.exception("Failed to render marriage proposal card")
            return None

    async def render_wedding_certificate_file(
        self,
        *,
        guild: discord.Guild | None,
        proposer_id: int,
        target_id: int,
        proposer_name: str | None,
        target_name: str | None,
        marriage_id: int,
        married_at: datetime,
        next_anniversary: datetime,
        days_until_anniversary: int,
        headline_note: str | None = None,
    ) -> discord.File | None:
        try:
            name_one, asset_one = await self._resolve_identity(guild, proposer_id, proposer_name)
            name_two, asset_two = await self._resolve_identity(guild, target_id, target_name)
            avatar_one, avatar_two = await self._fetch_pair_avatars(asset_one, asset_two)
            image_bytes = await image_work(
                render_marriage_certificate,
                avatar_one,
                avatar_two,
                name_one,
                name_two,
                marriage_id=marriage_id,
                married_at=married_at,
                days_together=0,
                next_anniversary=next_anniversary,
                days_until_anniversary=days_until_anniversary,
                anniversary_progress_pct=0,
                headline_note=headline_note,
                just_married=True,
            )
            return discord.File(io.BytesIO(image_bytes), filename=CERTIFICATE_FILENAME)
        except Exception:
            logger.exception("Failed to render wedding certificate card marriage_id=%s", marriage_id)
            return None

    async def _render_certificate_for_summary(
        self,
        guild: discord.Guild | None,
        target: discord.abc.User,
        summary: MarriageSummary,
    ) -> discord.File | None:
        try:
            partner_name, partner_asset = await self._resolve_identity(
                guild, summary.partner_id, None
            )
            avatar_one, avatar_two = await self._fetch_pair_avatars(
                target.display_avatar.with_size(AVATAR_FETCH_SIZE),
                partner_asset,
            )
            image_bytes = await image_work(
                render_marriage_certificate,
                avatar_one,
                avatar_two,
                target.display_name,
                partner_name,
                marriage_id=summary.marriage_id,
                married_at=summary.married_at,
                days_together=summary.days_together,
                next_anniversary=summary.next_anniversary,
                days_until_anniversary=summary.days_until_anniversary,
                anniversary_progress_pct=summary.anniversary_progress_pct,
                just_married=False,
            )
            return discord.File(io.BytesIO(image_bytes), filename=CERTIFICATE_FILENAME)
        except Exception:
            logger.exception("Failed to render marriage certificate marriage_id=%s", summary.marriage_id)
            return None

    async def render_vow_file(
        self,
        *,
        guild: discord.Guild | None,
        author: discord.abc.User,
        summary: MarriageSummary,
        vow_text: str,
    ) -> discord.File | None:
        try:
            partner_name, partner_asset = await self._resolve_identity(
                guild, summary.partner_id, None
            )
            avatar_one, avatar_two = await self._fetch_pair_avatars(
                author.display_avatar.with_size(AVATAR_FETCH_SIZE),
                partner_asset,
            )
            image_bytes = await image_work(
                render_vow_card,
                avatar_one,
                avatar_two,
                author.display_name,
                partner_name,
                vow_text,
                marriage_id=summary.marriage_id,
                married_at=summary.married_at,
                days_together=summary.days_together,
                is_opening_vow=summary.days_together == 0,
            )
            return discord.File(io.BytesIO(image_bytes), filename=VOW_FILENAME)
        except Exception:
            logger.exception("Failed to render vow keepsake card marriage_id=%s", summary.marriage_id)
            return None

    async def _resolve_identity(
        self,
        guild: discord.Guild | None,
        user_id: int,
        fallback_name: str | None,
    ) -> tuple[str, discord.Asset | None]:
        member = guild.get_member(user_id) if guild is not None else None
        if member is not None:
            return member.display_name, member.display_avatar.with_size(AVATAR_FETCH_SIZE)
        user = self.bot.get_user(user_id)
        if user is not None:
            return user.display_name, user.display_avatar.with_size(AVATAR_FETCH_SIZE)
        resolved = await self.member_names.resolve(guild, user_id, historical=True)
        name = (
            resolved.display_name
            if resolved is not None
            else (fallback_name or "Unavailable member")
        )
        return name, None

    async def _fetch_pair_avatars(
        self,
        asset_one: discord.Asset | None,
        asset_two: discord.Asset | None,
    ) -> tuple[bytes, bytes]:
        if asset_one is None and asset_two is None:
            return b"", b""
        if asset_one is not None and asset_two is not None and asset_one.url == asset_two.url:
            one = await self._get_avatar_bytes(asset_one)
            return one, one
        first_task = self._get_avatar_bytes(asset_one) if asset_one is not None else self._empty_bytes()
        second_task = self._get_avatar_bytes(asset_two) if asset_two is not None else self._empty_bytes()
        first, second = await asyncio.gather(first_task, second_task)
        return first, second

    @staticmethod
    async def _empty_bytes() -> bytes:
        return b""

    async def _get_avatar_bytes(self, asset: discord.Asset) -> bytes:
        key = str(asset.url)
        cached = self._get_cached(key)
        if cached is not None:
            return cached
        lock = self._avatar_locks.setdefault(key, asyncio.Lock())
        async with lock:
            return await self._download_avatar(asset, key)

    async def _download_avatar(self, asset: discord.Asset, key: str) -> bytes:
        cached = self._get_cached(key)
        if cached is not None:
            return cached
        try:
            async with asyncio.timeout(8):
                session = getattr(self.bot, "http_session", None)
                parsed = urlparse(key)
                safe_cdn = parsed.scheme == "https" and (parsed.hostname or "").lower() in SAFE_DISCORD_CDN_HOSTS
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
            logger.warning("marriage_avatar_unavailable; rendering initials instead", exc_info=False)
            return b""
        if not await image_work(valid_avatar, data):
            logger.warning("marriage_avatar_invalid; rendering initials instead")
            return b""
        self._put_cached(key, data)
        return data

    def _get_cached(self, key: str) -> bytes | None:
        entry = self._avatar_cache.get(key)
        if entry is None:
            return None
        if entry.expires_at <= time.monotonic():
            self._avatar_cache.pop(key, None)
            return None
        return entry.data

    def _put_cached(self, key: str, data: bytes) -> None:
        now = time.monotonic()
        if len(self._avatar_cache) >= MAX_CACHE_ENTRIES and key not in self._avatar_cache:
            expired = [k for k, entry in self._avatar_cache.items() if entry.expires_at <= now]
            for k in expired:
                self._avatar_cache.pop(k, None)
            if len(self._avatar_cache) >= MAX_CACHE_ENTRIES:
                self._avatar_cache.pop(next(iter(self._avatar_cache)))
        self._avatar_cache[key] = _AvatarCacheEntry(data=data, expires_at=now + CACHE_TTL_SECONDS)
        while sum(len(entry.data) for entry in self._avatar_cache.values()) > MAX_CACHE_BYTES:
            self._avatar_cache.pop(next(iter(self._avatar_cache)))


async def setup(bot: MeyayaBot) -> None:
    await bot.add_cog(MarriageCog(bot))
