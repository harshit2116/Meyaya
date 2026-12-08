"""Components V2 controls for a member's Meyaya nickname."""

from __future__ import annotations

import asyncio
from collections.abc import Awaitable, Callable
from contextlib import suppress
from typing import Any

import discord
from sqlalchemy.exc import SQLAlchemyError


class NicknameView(discord.ui.LayoutView):
    def __init__(
        self,
        bot: Any,
        guild_id: int,
        owner_id: int,
        nickname: str | None,
        mode: str,
        apply_action: Callable[[int, int, str, str], Awaitable[tuple[str | None, str, str]]],
    ) -> None:
        super().__init__(timeout=180)
        self.bot = bot
        self.guild_id = guild_id
        self.owner_id = owner_id
        self.apply_action = apply_action
        self.message: discord.Message | None = None
        self._lock = asyncio.Lock()
        self.status = discord.ui.TextDisplay("Loading nickname…")
        self.buttons: dict[str, discord.ui.Button[Any]] = {}
        for label, action, emoji in (
            ("Keep", "keep", "💗"),
            ("Re-roll", "reroll", "🎲"),
            ("Pause", "off", "⏸️"),
            ("Enable", "on", "▶️"),
        ):
            button: discord.ui.Button[Any] = discord.ui.Button(
                label=label,
                emoji=emoji,
                style=discord.ButtonStyle.primary if action == "keep" else discord.ButtonStyle.secondary,
            )

            async def callback(interaction: discord.Interaction, action: str = action) -> None:
                await self._update(interaction, action)

            button.callback = callback
            self.buttons[action] = button

        self.add_item(discord.ui.Container(
            discord.ui.TextDisplay("-# MEYAYA'S NICKNAMES\n## Your nickname"),
            self.status,
            discord.ui.Separator(spacing=discord.SeparatorSpacing.small),
            discord.ui.ActionRow(*self.buttons.values()),
            accent_color=discord.Color(0xF48FB1),
        ))
        self._show(nickname, mode)

    def _show(self, nickname: str | None, mode: str, message: str = "") -> None:
        name = discord.utils.escape_markdown(nickname) if nickname else "None yet"
        preference = {"auto": "Automatic", "keep": "Kept", "off": "Paused"}[mode]
        self.status.content = f"### {name}\n**Preference** · {preference}"
        if message:
            self.status.content += "\n\n" + discord.utils.escape_markdown(message)
        self.buttons["keep"].disabled = not nickname or mode != "auto"
        self.buttons["reroll"].disabled = mode == "off"
        self.buttons["off"].disabled = mode == "off"
        self.buttons["on"].disabled = mode != "off"

    async def interaction_check(self, interaction: discord.Interaction) -> bool:
        if interaction.guild_id != self.guild_id or interaction.user.id != self.owner_id:
            await interaction.response.send_message(
                "Run `/nickname` to manage your own nickname.", ephemeral=True
            )
            return False
        if self.bot.chat_blacklist.is_command_blocked(self.guild_id, self.owner_id):
            await interaction.response.send_message(
                "Meyaya commands are restricted for you here.", ephemeral=True
            )
            return False
        return True

    async def _update(self, interaction: discord.Interaction, action: str) -> None:
        if self._lock.locked():
            await interaction.response.send_message(
                "Your nickname is being updated.", ephemeral=True
            )
            return
        async with self._lock:
            await interaction.response.defer()
            try:
                nickname, mode, message = await self.apply_action(
                    self.guild_id, self.owner_id, interaction.user.display_name, action
                )
            except SQLAlchemyError:
                await interaction.followup.send(
                    "I couldn't update your nickname. Try again in a moment.", ephemeral=True
                )
                return
            self._show(nickname, mode, message)
            await interaction.edit_original_response(
                view=self, allowed_mentions=discord.AllowedMentions.none()
            )

    async def on_timeout(self) -> None:
        async with self._lock:
            for button in self.buttons.values():
                button.disabled = True
            if self.message is not None:
                with suppress(discord.HTTPException):
                    await self.message.edit(view=self, allowed_mentions=discord.AllowedMentions.none())
