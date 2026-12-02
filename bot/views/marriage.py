"""Consent, celebration, vow modal, and confirmation UI for Meyaya marriages."""

from __future__ import annotations

import asyncio
from contextlib import suppress
from datetime import datetime, timedelta
import logging
from typing import TYPE_CHECKING, Any

import discord

from bot.app import MeyayaBot
from bot.services.marriage import (
    AlreadyMarriedError,
    MarriageMilestone,
    MarriageService,
    MarriageSummary,
    PendingProposalRegistry,
    StaleMarriageConfirmationError,
    format_registry_number,
    milestone_for_days,
)
from bot.utils.components_v2 import MeyayaView
from bot.utils.embeds import MeyayaColors, meyaya_embed

if TYPE_CHECKING:
    from bot.cogs.marriage import MarriageCog

logger = logging.getLogger(__name__)

MAX_VOW_LENGTH = 500
MAX_TOASTERS = 500
CERTIFICATE_FILENAME = "marriage-certificate.png"
PROPOSAL_FILENAME = "marriage-proposal.png"
VOW_FILENAME = "marriage-vow.png"


def _progress_bar(pct: int, *, segments: int = 8) -> str:
    clamped = max(0, min(100, int(pct)))
    filled = round(clamped * segments / 100)
    return "`" + "▰" * filled + "▱" * (segments - filled) + "`"


def _safe_inline(text: str, limit: int = 160) -> str:
    return discord.utils.escape_mentions(" ".join(str(text).split())[:limit]).strip()


def _format_toasters(names: list[str], total: int) -> str:
    if total <= 0:
        return ""
    shown = [f"**{discord.utils.escape_markdown(name[:32])}**" for name in names[:3]]
    extra = total - len(shown)
    if extra > 0:
        return f"🥂 Toasted by {', '.join(shown)}, and **{extra}** other{'s' if extra != 1 else ''}"
    if len(shown) == 1:
        return f"🥂 Toasted by {shown[0]}"
    if len(shown) == 2:
        return f"🥂 Toasted by {shown[0]} and {shown[1]}"
    return f"🥂 Toasted by {shown[0]}, {shown[1]}, and {shown[2]}"


def _is_blacklisted(bot: Any, interaction: discord.Interaction) -> bool:
    blacklist = getattr(bot, "chat_blacklist", None)
    return bool(blacklist and blacklist.is_command_blocked(interaction.guild_id, interaction.user.id))


def build_proposal_embed(
    proposer: discord.abc.User,
    target: discord.abc.User,
    *,
    note: str | None = None,
    has_image: bool = True,
) -> discord.Embed:
    """Build the celestial companion card for /marry proposals."""
    lines = [
        f"## {proposer.mention} + {target.mention}",
        f"**{discord.utils.escape_markdown(proposer.display_name[:60])}** is asking "
        f"**{discord.utils.escape_markdown(target.display_name[:60])}** to make it official in the Meyaya universe.",
    ]
    clean_note = _safe_inline(note, 160) if note else ""
    if clean_note:
        lines.append(f"\n> *{clean_note}*")
    lines.append(
        "\nOnly the recipient can **Accept**, **Accept with Vow**, or **Decline**. "
        "The proposer may **Withdraw** anytime before an answer."
    )
    embed = meyaya_embed("Royal Marriage Proposal", "\n".join(lines), icon="💍")
    if has_image:
        embed.set_image(url=f"attachment://{PROPOSAL_FILENAME}")
    else:
        embed.set_thumbnail(url=str(target.display_avatar.url))
    return embed


def build_marriage_certificate_embed(
    *,
    user_a_id: int,
    user_b_id: int,
    marriage_id: int,
    married_at: datetime,
    days_together: int,
    next_anniversary: datetime,
    days_until_anniversary: int,
    anniversary_progress_pct: int,
    just_married: bool = False,
    opening_vow: str | None = None,
    vow_author_id: int | None = None,
    toast_line: str = "",
    has_image: bool = True,
    fallback_thumbnail_url: str | None = None,
) -> discord.Embed:
    """Build the celestial companion card for wedding announcements and /marriage."""
    milestone: MarriageMilestone = milestone_for_days(days_together)
    serial = format_registry_number(marriage_id)
    accent_color = int(milestone.accent_hex.lstrip("#"), 16)

    title = "Meyaya Wedding Proclamation" if just_married else "Official Marriage Archive"
    icon = "💍" if just_married else "💞"

    desc_lines = [
        f"## <@{user_a_id}> + <@{user_b_id}>",
        f"-# Registry **{serial}** · Stage {milestone.roman} - **{milestone.title}**",
    ]
    if just_married:
        desc_lines.append("Sealed in rose-gold and starlight - officially married in the Meyaya universe.")
    else:
        desc_lines.append(f"*{milestone.tagline}*")

    clean_vow = _safe_inline(opening_vow, MAX_VOW_LENGTH) if opening_vow else ""
    if clean_vow:
        speaker = f"<@{vow_author_id}>'s opening vow:\n" if vow_author_id is not None else ""
        desc_lines.append(f"\n{speaker}> *{clean_vow}*")

    if toast_line:
        desc_lines.append(f"\n{toast_line}")

    embed = meyaya_embed(title, "\n".join(desc_lines), color=accent_color, icon=icon)
    day_word = "day" if days_together == 1 else "days"
    embed.add_field(
        name="Married On",
        value=f"<t:{int(married_at.timestamp())}:D>",
        inline=True,
    )
    embed.add_field(
        name="Together",
        value="Just married!" if just_married and days_together == 0 else f"**{days_together:,} {day_word}**",
        inline=True,
    )
    anniv_away = (
        "Today!"
        if days_until_anniversary <= 0
        else f"{days_until_anniversary:,} day{'s' if days_until_anniversary != 1 else ''} away"
    )
    next_stage = (
        f" · Next stage at **{milestone.next_days:,}d**"
        if milestone.next_days is not None
        else " · Highest stage reached"
    )
    embed.add_field(
        name="Anniversary Cycle",
        value=(
            f"<t:{int(next_anniversary.timestamp())}:D> ({anniv_away})\n"
            f"{_progress_bar(anniversary_progress_pct)} **{anniversary_progress_pct}%**{next_stage}"
        ),
        inline=False,
    )
    if has_image:
        embed.set_image(url=f"attachment://{CERTIFICATE_FILENAME}")
    elif fallback_thumbnail_url:
        embed.set_thumbnail(url=fallback_thumbnail_url)
    return embed


def build_vow_embed(
    *,
    author_id: int,
    partner_id: int,
    vow_text: str,
    summary: MarriageSummary,
    has_image: bool = True,
    fallback_thumbnail_url: str | None = None,
) -> discord.Embed:
    """Build the celestial companion card for /renewvows."""
    safe_vow = _safe_inline(vow_text, MAX_VOW_LENGTH)
    milestone = summary.milestone
    day_word = "day" if summary.days_together == 1 else "days"
    embed = meyaya_embed(
        "Vows Renewed",
        (
            f"<@{author_id}> sealed renewed vows to <@{partner_id}>.\n\n"
            f"> *{safe_vow}*\n\n"
            f"-# Registry **{summary.registry_number}** · Stage {milestone.roman} - **{milestone.title}** · "
            f"**{summary.days_together:,} {day_word}** together"
        ),
        tone="soft",
        icon="💌",
    )
    if has_image:
        embed.set_image(url=f"attachment://{VOW_FILENAME}")
    elif fallback_thumbnail_url:
        embed.set_thumbnail(url=fallback_thumbnail_url)
    return embed


def build_single_status_embed(target: discord.abc.User) -> discord.Embed:
    """Build a polished single-status card instead of bare plain text."""
    embed = meyaya_embed(
        f"{target.display_name}'s Marriage Archive",
        (
            f"{target.mention} is currently **unmarried** in the Meyaya universe.\n\n"
            "-# Ready for a royal ceremony? Use `/marry @member` to send a proposal."
        ),
        tone="muted",
        icon="🌙",
    )
    embed.set_thumbnail(url=str(target.display_avatar.url))
    return embed


def build_divorce_embed(
    requester: discord.abc.User,
    summary: MarriageSummary,
    *,
    partner_name: str,
) -> discord.Embed:
    """Build a dignified divorce confirmation card showing what will be dissolved."""
    milestone = summary.milestone
    day_word = "day" if summary.days_together == 1 else "days"
    safe_partner = discord.utils.escape_markdown(partner_name[:60])
    embed = meyaya_embed(
        "Confirm Divorce",
        (
            f"This will dissolve the marriage between {requester.mention} and "
            f"<@{summary.partner_id}> (**{safe_partner}**).\n\n"
            f"-# Registry **{summary.registry_number}** · Married <t:{int(summary.married_at.timestamp())}:D> · "
            f"**{summary.days_together:,} {day_word}** together (Stage {milestone.roman} - {milestone.title})\n\n"
            "This cannot be undone without a brand-new proposal."
        ),
        tone="danger",
        icon="💔",
    )
    return embed


class VowModal(discord.ui.Modal):
    """Modal for writing a wedding vow or renewing vows right from Discord UI."""

    def __init__(
        self,
        *,
        bot: MeyayaBot,
        title: str = "Seal Your Vows",
        placeholder: str = "Write a heartfelt vow to your spouse...",
        proposal_view: MarriageProposalView | None = None,
        cog: MarriageCog | None = None,
    ) -> None:
        super().__init__(title=title, timeout=300)
        self.bot = bot
        self.proposal_view = proposal_view
        self.cog = cog
        self.vow_input: discord.ui.TextInput[VowModal] = discord.ui.TextInput(
            label="Your Vow",
            style=discord.TextStyle.paragraph,
            placeholder=placeholder,
            required=True,
            min_length=2,
            max_length=MAX_VOW_LENGTH,
        )
        self.add_item(self.vow_input)

    async def on_submit(self, interaction: discord.Interaction) -> None:
        clean_vow = " ".join(str(self.vow_input.value).split())[:MAX_VOW_LENGTH]
        if not clean_vow:
            await interaction.response.send_message("Write a vow first.", ephemeral=True)
            return

        if self.proposal_view is not None:
            await self.proposal_view._complete_acceptance(interaction, opening_vow=clean_vow)
            return

        await interaction.response.defer()
        async with self.bot.db_session() as session:
            summary = await self.bot.build_marriage_service(session).get_summary(interaction.user.id)
        if summary is None:
            await interaction.followup.send(
                "You need to be married before renewing your vows.",
                ephemeral=True,
            )
            return

        cog = self.cog or self.bot.get_cog("MarriageCog")
        vow_file: discord.File | None = None
        if cog is not None and hasattr(cog, "render_vow_file"):
            vow_file = await cog.render_vow_file(
                guild=interaction.guild,
                author=interaction.user,
                summary=summary,
                vow_text=clean_vow,
            )
        embed = build_vow_embed(
            author_id=interaction.user.id,
            partner_id=summary.partner_id,
            vow_text=clean_vow,
            summary=summary,
            has_image=vow_file is not None,
            fallback_thumbnail_url=str(interaction.user.display_avatar.url),
        )
        send_kwargs: dict[str, Any] = {
            "embed": embed,
            "allowed_mentions": discord.AllowedMentions.none(),
        }
        if vow_file is not None:
            send_kwargs["file"] = vow_file
        await interaction.followup.send(**send_kwargs)


class _ToastViewBase(MeyayaView):
    """Shared deduplicated toast tracking for wedding and certificate views."""

    def __init__(
        self,
        bot: MeyayaBot,
        base_embed_kwargs: dict[str, Any],
        *,
        timeout: float = 180,
    ) -> None:
        super().__init__(timeout=timeout)
        self.bot = bot
        self._toast_lock = asyncio.Lock()
        self._toaster_ids: set[int] = set()
        self._toaster_names: list[str] = []
        self._base_embed_kwargs = dict(base_embed_kwargs)
        self.message: discord.Message | None = None

    def _disable(self) -> None:
        for item in self.children:
            if isinstance(item, (discord.ui.Button, discord.ui.Select)):
                item.disabled = True

    async def _handle_toast(
        self,
        interaction: discord.Interaction,
        button: discord.ui.Button[Any],
        *,
        base_label: str,
    ) -> None:
        if _is_blacklisted(self.bot, interaction):
            await interaction.response.send_message(
                "Meyaya commands are restricted for you here.",
                ephemeral=True,
            )
            return
        async with self._toast_lock:
            if interaction.user.id in self._toaster_ids:
                await interaction.response.send_message(
                    "You've already raised a glass to this couple! 🥂",
                    ephemeral=True,
                )
                return
            if len(self._toaster_ids) >= MAX_TOASTERS:
                await interaction.response.send_message(
                    "The toast ledger is overflowing with love already! 🥂",
                    ephemeral=True,
                )
                return
            self._toaster_ids.add(interaction.user.id)
            if len(self._toaster_names) < 3:
                self._toaster_names.append(interaction.user.display_name)
            total = len(self._toaster_ids)
            toast_line = _format_toasters(self._toaster_names, total)
            button.label = f"{base_label} ({total})"
            updated = build_marriage_certificate_embed(
                **self._base_embed_kwargs,
                toast_line=toast_line,
            )
        await interaction.response.edit_message(embed=updated, view=self)

    async def on_timeout(self) -> None:
        self._disable()
        if self.message is not None:
            with suppress(discord.HTTPException):
                await self.message.edit(view=self)


class WeddingToastView(_ToastViewBase):
    """Interactive toast bar on the Grand Wedding Announcement."""

    def __init__(
        self,
        bot: MeyayaBot,
        embed_kwargs: dict[str, Any],
        *,
        timeout: float = 600,
    ) -> None:
        super().__init__(bot, embed_kwargs, timeout=timeout)

    @discord.ui.button(label="Toast the Couple", emoji="🥂", style=discord.ButtonStyle.primary)
    async def toast(self, interaction: discord.Interaction, button: discord.ui.Button[Any]) -> None:
        await self._handle_toast(interaction, button, base_label="Toast the Couple")


class MarriageCertificateView(_ToastViewBase):
    """Interactive controls on /marriage certificates (Renew Vows + Send Toast)."""

    def __init__(
        self,
        bot: MeyayaBot,
        *,
        spouse_ids: tuple[int, int],
        embed_kwargs: dict[str, Any],
        cog: MarriageCog | None = None,
        timeout: float = 180,
    ) -> None:
        super().__init__(bot, embed_kwargs, timeout=timeout)
        self.spouse_ids = set(spouse_ids)
        self.cog = cog

    @discord.ui.button(label="Renew Vows", emoji="💌", style=discord.ButtonStyle.primary)
    async def renew_vows(
        self, interaction: discord.Interaction, _: discord.ui.Button[Any]
    ) -> None:
        if _is_blacklisted(self.bot, interaction):
            await interaction.response.send_message(
                "Meyaya commands are restricted for you here.",
                ephemeral=True,
            )
            return
        if interaction.user.id not in self.spouse_ids:
            await interaction.response.send_message(
                "Only the married couple can renew vows on this certificate.",
                ephemeral=True,
            )
            return
        await interaction.response.send_modal(
            VowModal(
                bot=self.bot,
                title="Renew Your Vows",
                placeholder="Write a fresh vow for your spouse...",
                cog=self.cog,
            )
        )

    @discord.ui.button(label="Send Toast", emoji="🥂", style=discord.ButtonStyle.secondary)
    async def toast(self, interaction: discord.Interaction, button: discord.ui.Button[Any]) -> None:
        await self._handle_toast(interaction, button, base_label="Send Toast")


class MarriageProposalView(MeyayaView):
    """Allow only the intended recipient to answer, and the proposer to withdraw."""

    def __init__(
        self,
        bot: MeyayaBot,
        proposer_id: int,
        target_id: int,
        pending: PendingProposalRegistry,
        *,
        proposer_name: str | None = None,
        target_name: str | None = None,
        note: str | None = None,
        cog: MarriageCog | None = None,
    ) -> None:
        super().__init__(timeout=180)
        self.bot = bot
        self.proposer_id = proposer_id
        self.target_id = target_id
        self.pending = pending
        self.proposer_name = proposer_name
        self.target_name = target_name
        self.note = note
        self.cog = cog
        self.message: discord.Message | None = None
        self._resolution_lock = asyncio.Lock()
        self._resolved = False

    async def interaction_check(self, interaction: discord.Interaction) -> bool:
        if _is_blacklisted(self.bot, interaction):
            await interaction.response.send_message(
                "Meyaya commands are restricted for you here.",
                ephemeral=True,
            )
            return False
        if interaction.user.id in (self.target_id, self.proposer_id):
            return True
        await interaction.response.send_message(
            "This proposal is not addressed to you.",
            ephemeral=True,
        )
        return False

    async def _release(self) -> None:
        await self.pending.release(self.proposer_id, self.target_id)

    def _disable(self) -> None:
        for item in self.children:
            if isinstance(item, (discord.ui.Button, discord.ui.Select)):
                item.disabled = True

    async def _claim_resolution(self) -> bool:
        async with self._resolution_lock:
            if self._resolved:
                return False
            self._resolved = True
            return True

    async def _complete_acceptance(
        self,
        interaction: discord.Interaction,
        *,
        opening_vow: str | None = None,
    ) -> None:
        if interaction.user.id != self.target_id:
            await interaction.response.send_message(
                "Only the person receiving the proposal can accept it.",
                ephemeral=True,
            )
            return
        if not await self._claim_resolution():
            await interaction.response.send_message(
                "This proposal was already answered.", ephemeral=True
            )
            return
        self._disable()
        await interaction.response.defer()
        try:
            async with self.bot.db_session() as session:
                result = await self.bot.build_marriage_service(session).marry(
                    self.proposer_id,
                    self.target_id,
                )
        except (AlreadyMarriedError, ValueError):
            await self._release()
            self.stop()
            embed = meyaya_embed(
                "Proposal Unavailable",
                "One of you is already married, so this proposal can no longer continue.",
                tone="muted",
                icon="💭",
            )
            msg = self.message or interaction.message
            if msg is not None:
                with suppress(discord.HTTPException):
                    await msg.edit(embed=embed, content=None, attachments=[], view=self)
            return
        except Exception:
            await self._release()
            raise

        await self._release()
        self.stop()
        accepted = meyaya_embed(
            "Proposal Accepted",
            (
                f"<@{self.target_id}> accepted <@{self.proposer_id}>'s proposal. "
                "Meyaya has sealed the certificate below."
            ),
            tone="soft",
            icon="💗",
        )
        msg = self.message or interaction.message
        if msg is not None:
            with suppress(discord.HTTPException):
                await msg.edit(embed=accepted, content=None, attachments=[], view=self)

        # Build the Grand Marriage Certificate + Announcement (first anniversary is next year)
        next_anniversary = MarriageService._next_anniversary(
            result.married_at,
            result.married_at + timedelta(days=1),
        )
        days_until = max(1, (next_anniversary.date() - result.married_at.date()).days)

        cog = self.cog or self.bot.get_cog("MarriageCog")
        cert_file: discord.File | None = None
        if cog is not None and hasattr(cog, "render_wedding_certificate_file"):
            cert_file = await cog.render_wedding_certificate_file(
                guild=interaction.guild,
                proposer_id=self.proposer_id,
                target_id=self.target_id,
                proposer_name=self.proposer_name,
                target_name=self.target_name,
                marriage_id=result.marriage_id,
                married_at=result.married_at,
                next_anniversary=next_anniversary,
                days_until_anniversary=days_until,
                headline_note=opening_vow or self.note,
            )

        target_member = interaction.guild.get_member(self.target_id) if interaction.guild else None
        embed_kwargs: dict[str, Any] = {
            "user_a_id": self.proposer_id,
            "user_b_id": self.target_id,
            "marriage_id": result.marriage_id,
            "married_at": result.married_at,
            "days_together": 0,
            "next_anniversary": next_anniversary,
            "days_until_anniversary": days_until,
            "anniversary_progress_pct": 0,
            "just_married": True,
            "opening_vow": opening_vow,
            "vow_author_id": self.target_id if opening_vow else None,
            "has_image": cert_file is not None,
            "fallback_thumbnail_url": str(target_member.display_avatar.url)
            if target_member is not None
            else None,
        }
        wedding = build_marriage_certificate_embed(**embed_kwargs)
        toast_view = WeddingToastView(self.bot, embed_kwargs)
        send_kwargs: dict[str, Any] = {
            "embed": wedding,
            "view": toast_view,
            "allowed_mentions": discord.AllowedMentions(users=True),
        }
        if cert_file is not None:
            send_kwargs["file"] = cert_file
        sent = await interaction.followup.send(**send_kwargs)
        toast_view.message = sent

    @discord.ui.button(label="Accept", emoji="💍", style=discord.ButtonStyle.success)
    async def accept(self, interaction: discord.Interaction, _: discord.ui.Button[Any]) -> None:
        await self._complete_acceptance(interaction)

    @discord.ui.button(label="Accept with Vow", emoji="💌", style=discord.ButtonStyle.primary)
    async def accept_with_vow(
        self, interaction: discord.Interaction, _: discord.ui.Button[Any]
    ) -> None:
        if interaction.user.id != self.target_id:
            await interaction.response.send_message(
                "Only the person receiving the proposal can accept it.",
                ephemeral=True,
            )
            return
        if self._resolved:
            await interaction.response.send_message(
                "This proposal was already answered.",
                ephemeral=True,
            )
            return
        await interaction.response.send_modal(
            VowModal(
                bot=self.bot,
                title="Accept & Seal Opening Vow",
                placeholder="Write the first vow of your marriage...",
                proposal_view=self,
                cog=self.cog,
            )
        )

    @discord.ui.button(label="Decline", emoji="💔", style=discord.ButtonStyle.danger)
    async def decline(self, interaction: discord.Interaction, _: discord.ui.Button[Any]) -> None:
        if interaction.user.id != self.target_id:
            await interaction.response.send_message(
                "Only the person receiving the proposal can decline it. Use **Withdraw** to cancel yours.",
                ephemeral=True,
            )
            return
        if not await self._claim_resolution():
            await interaction.response.send_message(
                "This proposal was already answered.", ephemeral=True
            )
            return
        self._disable()
        await self._release()
        self.stop()
        embed = meyaya_embed(
            "Proposal Declined",
            f"<@{self.target_id}> gently declined <@{self.proposer_id}>'s proposal.",
            tone="muted",
            icon="💔",
        )
        await interaction.response.edit_message(
            embed=embed, content=None, attachments=[], view=self
        )

    @discord.ui.button(label="Withdraw", style=discord.ButtonStyle.secondary)
    async def withdraw(self, interaction: discord.Interaction, _: discord.ui.Button[Any]) -> None:
        if interaction.user.id != self.proposer_id:
            await interaction.response.send_message(
                "Only the person who sent this proposal can withdraw it.",
                ephemeral=True,
            )
            return
        if not await self._claim_resolution():
            await interaction.response.send_message(
                "This proposal was already answered.", ephemeral=True
            )
            return
        self._disable()
        await self._release()
        self.stop()
        embed = meyaya_embed(
            "Proposal Withdrawn",
            f"<@{self.proposer_id}> withdrew the proposal to <@{self.target_id}>.",
            tone="muted",
            icon="🌙",
        )
        await interaction.response.edit_message(
            embed=embed, content=None, attachments=[], view=self
        )

    async def on_timeout(self) -> None:
        if not await self._claim_resolution():
            return
        self._disable()
        await self._release()
        if self.message is not None:
            with suppress(discord.HTTPException):
                embed = meyaya_embed(
                    "Proposal Expired",
                    f"The proposal from <@{self.proposer_id}> to <@{self.target_id}> went unanswered and gently faded.",
                    tone="muted",
                    icon="⌛",
                )
                await self.message.edit(embed=embed, content=None, attachments=[], view=self)


class DivorceConfirmationView(MeyayaView):
    """Require explicit confirmation before deleting a marriage."""

    def __init__(
        self,
        bot: MeyayaBot,
        requester_id: int,
        partner_id: int,
        marriage_id: int,
    ) -> None:
        super().__init__(timeout=120)
        self.bot = bot
        self.requester_id = requester_id
        self.partner_id = partner_id
        self.marriage_id = marriage_id
        self.message: discord.Message | None = None
        self._resolution_lock = asyncio.Lock()
        self._resolved = False

    async def interaction_check(self, interaction: discord.Interaction) -> bool:
        if _is_blacklisted(self.bot, interaction):
            await interaction.response.send_message(
                "Meyaya commands are restricted for you here.",
                ephemeral=True,
            )
            return False
        if interaction.user.id == self.requester_id:
            return True
        await interaction.response.send_message(
            "Only the member who requested this divorce can confirm it.",
            ephemeral=True,
        )
        return False

    def _disable(self) -> None:
        for item in self.children:
            if isinstance(item, (discord.ui.Button, discord.ui.Select)):
                item.disabled = True

    async def _claim_resolution(self) -> bool:
        async with self._resolution_lock:
            if self._resolved:
                return False
            self._resolved = True
            return True

    @discord.ui.button(label="Confirm Divorce", emoji="💔", style=discord.ButtonStyle.danger)
    async def confirm(self, interaction: discord.Interaction, _: discord.ui.Button[Any]) -> None:
        if not await self._claim_resolution():
            await interaction.response.send_message(
                "This divorce request was already answered.", ephemeral=True
            )
            return
        self._disable()
        await interaction.response.defer()
        try:
            async with self.bot.db_session() as session:
                await self.bot.build_marriage_service(session).divorce(
                    self.requester_id,
                    marriage_id=self.marriage_id,
                    partner_id=self.partner_id,
                )
        except StaleMarriageConfirmationError:
            title = "Divorce Not Changed"
            tone = "warning"
            description = (
                "This confirmation is outdated, so no marriage was changed. "
                "Run `/divorce` again if you still want to continue."
            )
        else:
            title = "Divorce Finalized"
            tone = "muted"
            description = (
                f"<@{self.requester_id}> and <@{self.partner_id}> are no longer married in the Meyaya universe."
            )
        self.stop()
        embed = meyaya_embed(
            title,
            description,
            tone=tone,
            icon="💔",
        )
        if interaction.message is not None:
            await interaction.message.edit(embed=embed, view=self)

    @discord.ui.button(label="Stay Married", emoji="💞", style=discord.ButtonStyle.secondary)
    async def cancel(self, interaction: discord.Interaction, _: discord.ui.Button[Any]) -> None:
        if not await self._claim_resolution():
            await interaction.response.send_message(
                "This divorce request was already answered.", ephemeral=True
            )
            return
        self._disable()
        self.stop()
        embed = meyaya_embed(
            "Divorce Cancelled",
            "The marriage remains intact under Meyaya's sky.",
            tone="success",
            icon="💞",
        )
        await interaction.response.edit_message(embed=embed, view=self)

    async def on_timeout(self) -> None:
        if not await self._claim_resolution():
            return
        self._disable()
        if self.message is not None:
            with suppress(discord.HTTPException):
                embed = meyaya_embed(
                    "Divorce Request Expired",
                    "No confirmation was received in time - the marriage remains intact.",
                    tone="muted",
                    color=MeyayaColors.MUTED,
                    icon="⌛",
                )
                await self.message.edit(embed=embed, view=self)
