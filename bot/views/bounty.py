"""Interactive Components V2 view for One Piece-style Wanted Bounty Posters."""

from __future__ import annotations

import asyncio
from contextlib import suppress
from io import BytesIO
import logging
import time
from typing import Any

import discord

from bot.services.bounty_card import BountyRoll, render_bounty_poster, roll_bounty
from bot.utils.components_v2 import MeyayaView
from bot.utils.embeds import meyaya_embed
from bot.utils.image_work import image_work

logger = logging.getLogger(__name__)

BOUNTY_FILENAME = "bounty.png"
REROLL_COOLDOWN_SECONDS = 3.0


def build_bounty_embed(
    display_name: str,
    bounty: BountyRoll,
    *,
    custom_epithet: str | None = None,
) -> discord.Embed:
    """Build the compact V2 companion card paired with the rendered Wanted poster."""
    safe_name = discord.utils.escape_markdown(display_name[:60])
    epithet = (
        discord.utils.escape_markdown(" ".join(custom_epithet.split())[:28])
        if custom_epithet
        else bounty.epithet
    )
    poster_alias = (
        f"**{discord.utils.escape_markdown(bounty.pirate_name)}** · "
        if bounty.pirate_name
        else ""
    )
    embed = meyaya_embed(
        f"{safe_name}'s Bounty Poster",
        (
            f"{poster_alias}**{bounty.tier_title}** · *\"{epithet}\"*\n"
            f"Bounty: **฿ {bounty.formatted_berries}** · **{bounty.condition}**\n\n"
            f"-# {bounty.verdict}"
        ),
        color=bounty.accent_color,
        icon="🏴‍☠️",
    )
    embed.set_image(url=f"attachment://{BOUNTY_FILENAME}")
    return embed


class BountyView(MeyayaView):
    """Owner-locked re-roll button that re-renders the poster without re-downloading avatars."""

    def __init__(
        self,
        *,
        bot: Any,
        owner_id: int,
        display_name: str,
        avatar_bytes: bytes,
        custom_epithet: str | None = None,
        timeout: float = 180,
    ) -> None:
        super().__init__(timeout=timeout)
        self.bot = bot
        self.owner_id = owner_id
        self.display_name = display_name
        self.avatar_bytes = avatar_bytes
        self.custom_epithet = custom_epithet
        self.message: discord.Message | None = None
        self._lock = asyncio.Lock()
        self._last_reroll = 0.0

    def _disable(self) -> None:
        for child in self.children:
            if isinstance(child, (discord.ui.Button, discord.ui.Select)):
                child.disabled = True

    async def interaction_check(self, interaction: discord.Interaction) -> bool:
        blacklist = getattr(self.bot, "chat_blacklist", None)
        if blacklist is not None and blacklist.is_command_blocked(
            interaction.guild_id, interaction.user.id
        ):
            await interaction.response.send_message(
                "Meyaya commands are restricted for you here.",
                ephemeral=True,
            )
            return False
        if interaction.user.id != self.owner_id:
            await interaction.response.send_message(
                "Only the person who ran `/bounty` can re-roll this poster.",
                ephemeral=True,
            )
            return False
        return True

    @discord.ui.button(label="Re-roll Bounty", emoji="🏴‍☠️", style=discord.ButtonStyle.primary)
    async def reroll(
        self, interaction: discord.Interaction, _: discord.ui.Button[Any]
    ) -> None:
        now = time.monotonic()
        if now - self._last_reroll < REROLL_COOLDOWN_SECONDS:
            await interaction.response.send_message(
                "Give the Marine printing press a second before re-rolling!",
                ephemeral=True,
            )
            return
        if self._lock.locked():
            await interaction.response.send_message(
                "Printing a fresh bounty poster right now...",
                ephemeral=True,
            )
            return
        async with self._lock:
            self._last_reroll = time.monotonic()
            await interaction.response.defer()
            try:
                bounty = roll_bounty(self.display_name)
                png = await image_work(
                    render_bounty_poster,
                    self.avatar_bytes,
                    self.display_name,
                    bounty,
                    custom_epithet=self.custom_epithet,
                )
            except Exception:
                logger.exception("Failed to re-roll bounty poster")
                await interaction.followup.send(
                    "Could not print a fresh bounty poster right now. Try again shortly.",
                    ephemeral=True,
                )
                return

            embed = build_bounty_embed(
                self.display_name,
                bounty,
                custom_epithet=self.custom_epithet,
            )
            file = discord.File(BytesIO(png), filename=BOUNTY_FILENAME)
            msg = self.message or interaction.message
            if msg is not None:
                with suppress(discord.HTTPException):
                    await msg.edit(embed=embed, attachments=[file], view=self)

    async def on_timeout(self) -> None:
        self._disable()
        if self.message is not None:
            with suppress(discord.HTTPException):
                await self.message.edit(view=self)
