"""Views for interaction responses."""

from __future__ import annotations

from typing import Any

import discord
from bot.utils.components_v2 import MeyayaView

from bot.app import MeyayaBot
from bot.services.interactions import InteractionDefinition
from bot.utils.embeds import build_interaction_embed


class InteractionResponseView(MeyayaView):
    def __init__(
        self,
        *,
        bot: MeyayaBot,
        definition: InteractionDefinition,
        actor_id: int,
        target_id: int,
    ) -> None:
        super().__init__(timeout=120)
        self.bot = bot
        self.definition = definition
        self.actor_id = actor_id
        self.target_id = target_id
        self._used = False
        self.message: Any = None
        self._button: discord.ui.Button[Any] | None = None
        if definition.button_label:
            button: discord.ui.Button[Any] = discord.ui.Button(
                label=definition.button_label, style=discord.ButtonStyle.primary
            )

            async def back_callback(interaction: discord.Interaction) -> None:
                await self._send_back(interaction)

            button_obj: Any = button
            button_obj.callback = back_callback
            self._button = button
            self.add_item(button)

    async def interaction_check(self, interaction: discord.Interaction) -> bool:
        """Restrict back buttons to the originally targeted member."""

        if interaction.user.id != self.target_id:
            await interaction.response.send_message(
                f"Only <@{self.target_id}> can use this button.",
                ephemeral=True,
            )
            return False
        blacklist = getattr(self.bot, "chat_blacklist", None)
        if blacklist and blacklist.is_command_blocked(interaction.guild_id, interaction.user.id):
            await interaction.response.send_message(
                "Meyaya commands are restricted for you here.",
                ephemeral=True,
            )
            return False

        return True

    async def _send_back(self, interaction: discord.Interaction) -> None:
        """Trigger the same interaction in reverse."""

        if self._used:
            await interaction.response.send_message(
                "Already sent that back!", ephemeral=True
            )
            return
        self._used = True
        if self._button is not None:
            self._button.disabled = True
        self.stop()
        await interaction.response.defer()
        async with self.bot.db_session() as session:
            service = self.bot.build_interaction_service(session)
            result = await service.perform(
                interaction.user.id,
                self.actor_id,
                self.definition,
                guild_id=interaction.guild.id if interaction.guild else None,
                actor_name=interaction.user.display_name,
            )
        target_member = interaction.guild.get_member(self.actor_id) if interaction.guild else None
        embed = build_interaction_embed(
            title=result.title,
            description=result.message.format(
                actor=interaction.user.mention,
                target=target_member.mention if target_member else f"<@{self.actor_id}>",
            ),
            color=self.definition.color,
            gif_url=result.gif_url,
        )

        await interaction.followup.send(embed=embed)
        if interaction.message is not None:
            try:
                await interaction.message.edit(view=None)
            except Exception:
                pass

    async def on_timeout(self) -> None:
        if self._button is not None:
            self._button.disabled = True
        self.stop()
        if self.message is not None:
            try:
                await self.message.edit(view=self)
            except Exception:
                pass
