"""Interactive Components V2 view for One Piece-style Wanted Bounty Posters."""

from __future__ import annotations

import asyncio
from contextlib import suppress
from io import BytesIO
import logging
import time
from typing import Any

import discord

from bot.services.bounty_card import BountyRoll, render_bounty_media, roll_bounty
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
    """Build the clean V2 card showing only the Wanted Poster title and full poster."""
    _ = custom_epithet
    safe_name = discord.utils.escape_markdown(display_name[:60])
    embed = meyaya_embed(
        f"{safe_name}'s Wanted Poster",
        None,
        color=bounty.accent_color,
        icon=bounty.title_icon,
    )
    embed.set_image(url=f"attachment://{bounty.filename}")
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
            file: discord.File | None = None
            previous = (self._card_content, list(self._card_embeds), list(self._card_media))
            try:
                bounty = roll_bounty(self.display_name, user_id=self.owner_id)
                media_bytes, filename = await image_work(
                    render_bounty_media,
                    self.avatar_bytes,
                    self.display_name,
                    bounty,
                    custom_epithet=self.custom_epithet,
                )
                embed = build_bounty_embed(
                    self.display_name,
                    bounty,
                    custom_epithet=self.custom_epithet,
                )
                file = discord.File(BytesIO(media_bytes), filename=filename)
                self.message = await interaction.edit_original_response(
                    embed=embed,
                    attachments=[file],
                    view=self,
                    allowed_mentions=discord.AllowedMentions.none(),
                )
            except Exception:
                self.present(content=previous[0], embeds=previous[1], media=previous[2])
                logger.exception("Failed to re-roll bounty poster")
                with suppress(discord.HTTPException):
                    await interaction.followup.send(
                        "Could not print a fresh bounty poster right now. Try again shortly.",
                        ephemeral=True,
                    )
            finally:
                if file is not None:
                    file.close()

    async def on_timeout(self) -> None:
        self._disable()
        if self.message is not None:
            with suppress(discord.HTTPException):
                await self.message.edit(view=self)
