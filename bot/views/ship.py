"""Pair-bound movie controls and private quiz ballots."""

from __future__ import annotations

import asyncio
from io import BytesIO
from typing import Any

import discord

from bot.services.romcom import Cast, poster
from bot.utils.image_work import ImageBusy, image_work
from bot.views.random_pair import RandomPairView

QUESTIONS = (
    ("First stop?", "Arcade", "Bookshop", "Night market"),
    ("Pick a soundtrack", "Indie pop", "Jazz", "Dance"),
    ("How do we get there?", "On foot", "Last train", "Road trip"),
    ("One dessert to share?", "Cheesecake", "Gelato", "Churros"),
    ("Roll credits over...", "Sunrise", "Fireworks", "A blooper reel"),
)


class Ballot(discord.ui.Modal, title="Compatibility Test"):
    def __init__(self, parent_view: ShipView, cast: Cast) -> None:
        super().__init__(timeout=180)
        self.card = parent_view
        self.cast = cast
        self.answers: list[discord.ui.Select[Any]] = []
        for question, *options in QUESTIONS:
            field: discord.ui.Select[Any] = discord.ui.Select(
                options=[discord.SelectOption(label=o) for o in options]
            )
            self.answers.append(field)
            self.add_item(
                discord.ui.Label(
                    text=question,
                    component=field,
                    description="Only your total match is public."
                    if len(self.answers) == 1
                    else None,
                )
            )

    async def on_submit(self, interaction: discord.Interaction) -> None:
        if await self.card.interaction_check(interaction):
            if any(len(field.values) != 1 for field in self.answers):
                await interaction.response.send_message(
                    "Please reopen Compatibility Test and answer all five questions.",
                    ephemeral=True,
                )
                return
            await self.card.submit(
                interaction, self.cast, tuple(field.values[0] for field in self.answers)
            )


class ShipView(RandomPairView):
    def __init__(self, cog: Any, guild_id: int | None, cast: Cast | None) -> None:
        super().__init__(cog, guild_id, "ship")
        self.votes: dict[int, tuple[str, ...]] = {}
        self.cast = cast
        for action, button in (
            ("date", self.date),
            ("quiz", self.test),
            ("poster", self.print_poster),
        ):
            button.custom_id = f"meyaya:pair:{self.token}:{action}"
        self._previous: tuple[bool, bool, str | None] | None = None
        self.configure(cast)

    def prepare_pair(self, ctx: Any) -> None:
        self._previous = self.print_poster.disabled, self.test.disabled, self.test.label
        self.configure(ctx._movie_cast)

    def accept_pair(self, ctx: Any) -> None:
        self._previous = None
        self.cast = ctx._movie_cast
        self.votes.clear()

    def restore_pair(self) -> None:
        if self._previous is not None:
            self.print_poster.disabled, self.test.disabled, self.test.label = self._previous
            self._previous = None

    def configure(self, cast: Cast | None) -> None:
        self.date.disabled = self.print_poster.disabled = cast is None
        self.test.disabled = cast is None or not cast.playable
        self.test.label = "Compatibility Test"

    async def interaction_check(self, interaction: discord.Interaction) -> bool:
        if not await super().interaction_check(interaction):
            return False
        if self._lock.locked():
            await interaction.response.send_message(
                "The cast is changing. Try again in a moment.", ephemeral=True
            )
            return False
        return True

    @discord.ui.button(label="First Date", style=discord.ButtonStyle.primary)
    async def date(self, interaction: discord.Interaction, button: discord.ui.Button[Any]) -> None:
        cast = self.cast
        if cast is None:
            await interaction.response.send_message(
                "Open a fresh ship card for this date.", ephemeral=True
            )
            return
        scene = cast.movie.scene.format(
            a=discord.utils.escape_markdown(cast.first.display_name),
            b=discord.utils.escape_markdown(cast.second.display_name),
        )
        await interaction.response.send_message(
            f"## {cast.movie.title}  ·  Scene 01\n*{cast.movie.trope}*\n\n{scene}\n\n{cast.movie.ending}",
            allowed_mentions=discord.AllowedMentions.none(),
            ephemeral=True,
        )

    @discord.ui.button(label="Compatibility Test", style=discord.ButtonStyle.success)
    async def test(self, interaction: discord.Interaction, button: discord.ui.Button[Any]) -> None:
        cast = self.cast
        if (
            not cast
            or not cast.playable
            or interaction.user.id not in (cast.first.id, cast.second.id)
        ):
            await interaction.response.send_message(
                "Only the two featured members can answer.", ephemeral=True
            )
        elif interaction.user.id in self.votes:
            await interaction.response.send_message("Your answers are already in.", ephemeral=True)
        else:
            await interaction.response.send_modal(Ballot(self, cast))

    async def submit(
        self, interaction: discord.Interaction, cast: Cast, answers: tuple[str, ...]
    ) -> None:
        uid = interaction.user.id
        async with self._lock:
            if (
                self.cast is not cast
                or uid not in (cast.first.id, cast.second.id)
                or uid in self.votes
                or self.is_finished()
            ):
                await interaction.response.send_message(
                    "This ballot has closed or was already counted.", ephemeral=True
                )
                return
            if not self.votes:
                await interaction.response.send_message(
                    "Answers locked. Ask your co-star to tap Compatibility Test. Only the total match will be public.",
                    ephemeral=True,
                )
            else:
                other = next(iter(self.votes.values()))
                matches = sum(a == b for a, b in zip(answers, other, strict=True))
                await interaction.response.send_message(
                    f"## {cast.name}  ·  Director's cut\n**{matches}/5** date choices matched ({matches * 20}%).\n"
                    f"The original movie score was {cast.score}%. Your quiz measures shared choices.",
                    allowed_mentions=discord.AllowedMentions.none(),
                )
            self.votes[uid] = answers
            self.test.label = f"Compatibility Test ({len(self.votes)}/2)"
            self.test.disabled = len(self.votes) == 2
            if self.test.disabled:
                self.votes = {k: () for k in self.votes}
            await self.refresh(interaction)

    async def refresh(self, interaction: discord.Interaction) -> None:
        if interaction.message:
            try:
                await interaction.message.edit(view=self)
            except discord.HTTPException:
                pass

    @discord.ui.button(label="Generate Poster", style=discord.ButtonStyle.secondary)
    async def print_poster(
        self, interaction: discord.Interaction, button: discord.ui.Button[Any]
    ) -> None:
        cast = self.cast
        if cast is None or button.disabled:
            await interaction.response.send_message(
                "The poster is already in production or posted.", ephemeral=True
            )
            return
        async with self._lock:
            button.disabled = True
            try:
                await interaction.response.defer(thinking=True)
                avatars = await asyncio.gather(
                    *(
                        self.cog._get_avatar_bytes(m.display_avatar.replace(size=512, format="png"))
                        for m in (cast.first, cast.second)
                    )
                )
                data = await image_work(poster, cast, *avatars)
                if len(data) > interaction.filesize_limit:
                    raise ValueError("Poster too large")
                await interaction.followup.send(
                    file=discord.File(BytesIO(data), filename="romcom.jpg"),
                    allowed_mentions=discord.AllowedMentions.none(),
                )
            except (ImageBusy, discord.HTTPException, ValueError):
                button.disabled = False
                await interaction.followup.send(
                    "I couldn't print the poster. Try again shortly.", ephemeral=True
                )
                return
            await self.refresh(interaction)

    async def on_timeout(self) -> None:
        self.votes.clear()
        await super().on_timeout()

    def stop(self) -> None:
        self.votes.clear()
        super().stop()
