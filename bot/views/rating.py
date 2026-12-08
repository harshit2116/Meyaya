"""Meyaya's interactive critic card."""

from __future__ import annotations

import asyncio
from contextlib import suppress
from secrets import SystemRandom
from typing import Any

import discord

from bot.services.guild_features import command_feature
from bot.utils.embeds import score_bar

RNG = SystemRandom()
RATING_TIERS = (
    (95, "Certified GOAT", 0xF9C74F, (
        "Put this in the hall of fame. I brought the velvet rope.",
        "An instant classic. The competition can pack up.",
        "Print the score on a trophy. This one earned it.",
    )),
    (80, "Critic's pick", 0x57CC99, (
        "Easy recommendation. I would come back for seconds.",
        "This deserves a spot on the good shelf.",
        "That was better than I expected, and I expected plenty.",
    )),
    (60, "Worth a look", 0x8BC5D4, (
        "Pleasantly surprised. There is plenty to like here.",
        "A solid showing. The rough edges have some charm.",
        "Quite good. A little polish would take it a long way.",
    )),
    (40, "Mixed reviews", 0xB4A7C8, (
        "Some good ideas in here, and a few that missed rehearsal.",
        "I can see the appeal. I can also see why the room is divided.",
        "It has its moments. The highlights are doing a lot of work.",
    )),
    (20, "Needs work", 0xF9844A, (
        "There is a spark in there. Someone go find it.",
        "I see what it was going for. It got very lost on the way.",
        "Back to the workshop. Bring snacks and a better plan.",
    )),
    (0, "Critic's disaster", 0xF94144, (
        "The review board asked me to put the evidence away.",
        "The best part was when I stopped reviewing it.",
        "I would give it another chance if I could erase the first one.",
    )),
)


class RatingView(discord.ui.LayoutView):
    def __init__(self, bot: Any, owner_id: int, guild_id: int, subject: str) -> None:
        super().__init__(timeout=180)
        self.bot = bot
        self.owner_id = owner_id
        self.guild_id = guild_id
        self.message: discord.Message | None = None
        self._lock = asyncio.Lock()
        self.score = RNG.randrange(101)
        heading = discord.ui.TextDisplay(
            f"-# MEYAYA'S CRITIC DESK\n## {discord.utils.escape_markdown(subject)}"
        )
        self.result = discord.ui.TextDisplay("Rating…")
        self.button: discord.ui.Button[Any] = discord.ui.Button(
            label="Re-rate", emoji="🎲", style=discord.ButtonStyle.secondary
        )
        self.button.callback = self.rerate
        self.card = discord.ui.Container(
            heading, discord.ui.Separator(), self.result, discord.ui.ActionRow(self.button)
        )
        self.add_item(self.card)
        self._show_score(self.score)

    def _show_score(self, score: int) -> None:
        _, label, color, verdicts = next(tier for tier in RATING_TIERS if score >= tier[0])
        self.card.accent_color = discord.Color(color)
        self.result.content = f"## {score}/100 · {label}\n{score_bar(score)}\n\n{RNG.choice(verdicts)}"

    async def interaction_check(self, interaction: discord.Interaction) -> bool:
        if interaction.guild_id != self.guild_id or interaction.user.id != self.owner_id:
            await interaction.response.send_message(
                "Only the person who requested this rating can re-rate it.", ephemeral=True
            )
            return False
        blacklist = self.bot.chat_blacklist
        if blacklist.is_command_blocked(self.guild_id, self.owner_id):
            await interaction.response.send_message(
                "Meyaya commands are restricted for you here.", ephemeral=True
            )
            return False
        feature = command_feature("rate")
        if feature and not self.bot.feature_enabled(self.guild_id, feature):
            await interaction.response.send_message(
                f"{feature} is disabled in this server.", ephemeral=True
            )
            return False
        return True

    async def rerate(self, interaction: discord.Interaction) -> None:
        if self._lock.locked():
            await interaction.response.send_message("A new rating is on its way.", ephemeral=True)
            return
        async with self._lock:
            draw = RNG.randrange(100)
            score = draw if draw < self.score else draw + 1
            previous_text, previous_color = self.result.content, self.card.accent_color
            self._show_score(score)
            try:
                await interaction.response.edit_message(
                    view=self, allowed_mentions=discord.AllowedMentions.none()
                )
            except discord.HTTPException:
                self.result.content, self.card.accent_color = previous_text, previous_color
                raise
            self.score = score

    async def on_timeout(self) -> None:
        async with self._lock:
            self.button.disabled = True
            if self.message is not None:
                with suppress(discord.HTTPException):
                    await self.message.edit(view=self, allowed_mentions=discord.AllowedMentions.none())
