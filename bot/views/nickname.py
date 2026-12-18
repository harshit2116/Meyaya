"""Components V2 controls for a member's Meyaya nickname."""

from __future__ import annotations

import asyncio
from collections.abc import Awaitable, Callable
from contextlib import suppress
from typing import Any

import discord
from sqlalchemy.exc import SQLAlchemyError
from bot.services.nicknames import STYLES, decks


class StylePicker(discord.ui.Select["NicknameView"]):
    def __init__(self) -> None:
        super().__init__(
            placeholder="Explore a style",
            options=[
                discord.SelectOption(label=label, description=description, value=style)
                for style, (label, description) in STYLES.items()
            ],
        )

    async def callback(self, interaction: discord.Interaction) -> None:
        if self.view:
            await self.view.preview(interaction, self.values[0])


class NamePicker(discord.ui.Select["NicknameView"]):
    def __init__(self) -> None:
        super().__init__(
            placeholder="Pick a style first",
            disabled=True,
            options=[discord.SelectOption(label="Pick a style first", value="none")],
        )

    async def callback(self, interaction: discord.Interaction) -> None:
        if self.view:
            await self.view._update(interaction, "pick:" + self.values[0])


class NicknameView(discord.ui.LayoutView):
    def __init__(
        self,
        bot: Any,
        guild_id: int,
        owner_id: int,
        nickname: str | None,
        mode: str,
        apply_action: Callable[[int, int, str, str], Awaitable[tuple[str | None, str, str]]],
        display_name: str = "",
    ) -> None:
        super().__init__(timeout=180)
        self.bot = bot
        self.guild_id = guild_id
        self.owner_id = owner_id
        self.apply_action = apply_action
        self.message: discord.Message | None = None
        self._lock = asyncio.Lock()
        self.options = decks(display_name, guild_id, owner_id)
        self.styles = StylePicker()
        self.names = NamePicker()
        self.current_style = ""
        self.status: discord.ui.TextDisplay[Any] = discord.ui.TextDisplay("Loading nickname…")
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
                style=discord.ButtonStyle.primary
                if action == "keep"
                else discord.ButtonStyle.secondary,
            )

            async def callback(interaction: discord.Interaction, action: str = action) -> None:
                await self._update(interaction, action)

            button.callback = callback  # type: ignore[method-assign]
            self.buttons[action] = button

        self.add_item(
            discord.ui.Container(
                discord.ui.TextDisplay("-# MEYAYA'S NICKNAMES\n## Your nickname"),
                self.status,
                discord.ui.Separator(spacing=discord.SeparatorSpacing.small),
                discord.ui.ActionRow(self.styles),
                discord.ui.ActionRow(self.names),
                discord.ui.ActionRow(*self.buttons.values()),
                accent_color=discord.Color(0xF48FB1),
            )
        )
        self._show(nickname, mode)

    def _show(self, nickname: str | None, mode: str, message: str = "") -> None:
        name = discord.utils.escape_markdown(nickname) if nickname else "None yet"
        preference = {"auto": "Automatic", "keep": "Kept", "off": "Paused"}[mode]
        self.status.content = f"### {name}\n**Preference** · {preference}"
        paused = mode == "off"
        self.styles.disabled = paused or not self.options
        self.names.disabled = self.styles.disabled or not self.current_style
        if not paused and self.options:
            self.status.content += "\n-# Browse freely. Choosing a name saves it in this server."
        elif not self.options:
            self.status.content += "\n-# Suggestions need a display name with letters."
        if message:
            self.status.content += "\n\n" + discord.utils.escape_markdown(message)
        self.buttons["keep"].disabled = not nickname or mode != "auto"
        self.buttons["reroll"].disabled = mode == "off"
        self.buttons["off"].disabled = mode == "off"
        self.buttons["on"].disabled = mode != "off"

    async def preview(self, interaction: discord.Interaction, style: str) -> None:
        async with self._lock:
            if self.styles.disabled or style not in self.options:
                await interaction.response.send_message(
                    "Reopen /nickname for fresh suggestions.", ephemeral=True
                )
                return
            self.current_style = style
            for option in self.styles.options:
                option.default = option.value == style
            self.names.options = [
                discord.SelectOption(label=n, value=n) for n in self.options[style][:25]
            ]
            self.names.placeholder = "Choose a nickname to keep"
            self.names.disabled = False
            await interaction.response.edit_message(
                view=self, allowed_mentions=discord.AllowedMentions.none()
            )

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
            self.styles.disabled = self.names.disabled = True
            for button in self.buttons.values():
                button.disabled = True
            if self.message is not None:
                with suppress(discord.HTTPException):
                    await self.message.edit(
                        view=self, allowed_mentions=discord.AllowedMentions.none()
                    )
