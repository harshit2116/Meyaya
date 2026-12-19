"""Purradox command cards."""

from __future__ import annotations

from contextlib import suppress
from typing import Any
import discord

from bot.services.mooncats import CATS, COLOURS, ODDS, TIERS


def panel(name: str, colour: int, art: bool) -> discord.ui.Container[Any]:
    card: discord.ui.Container[Any] = discord.ui.Container(accent_colour=colour)
    if art:
        card.add_item(
            discord.ui.MediaGallery(
                discord.MediaGalleryItem(
                    f"attachment://{name}.png", description=f"Purradox · {name.title()}"
                )
            )
        )
    else:
        card.add_item(discord.ui.TextDisplay(f"## Purradox · {name.title()}"))
    return card


def setup_card(channel: int, added: bool, art: bool) -> discord.ui.LayoutView:
    card = panel("setup", 0x54D9BC, art)
    heading = "Visits enabled" if added else "Already active"
    card.add_item(
        discord.ui.TextDisplay(
            f"## {heading}  ·  <#{channel}>\n"
            + ("The first cat is on its way." if added else "The current schedule is unchanged.")
        )
    )
    card.add_item(discord.ui.Separator())
    card.add_item(
        discord.ui.TextDisplay(
            "**How to catch**\nSend `cat` in the active channel when a visitor appears. The fastest reply wins.\n"
            "**Next visit**\nA new cat arrives 1 to 10 minutes after each catch."
        )
    )
    card.add_item(
        discord.ui.TextDisplay(
            "-# Move visits with `/cats stop`, then `/cats setup` in the new channel."
        )
    )
    return discord.ui.LayoutView(timeout=None).add_item(card)


def leaderboard(
    rows: list[tuple[int, int, int, int]], uid: int, art: bool
) -> discord.ui.LayoutView:
    card = panel("leaderboard", 0xFFAC53, art)
    if not rows:
        card.add_item(
            discord.ui.TextDisplay("## No catches yet\nCatch the first cat to take the lead.")
        )
    else:
        top: list[str] = []
        others: list[str] = []
        personal = "Catch a cat to join the rankings."
        for user, kinds, total, rank in rows:
            if user == uid:
                personal = f"Your rank  ·  **#{rank}**  ·  {kinds} unique  ·  {total} {'catch' if total == 1 else 'catches'}"
            if rank > 10:
                continue
            symbol = (
                ("\U0001f947", "\U0001f948", "\U0001f949")[rank - 1]
                if rank <= 3
                else f"`{rank:02}`"
            )
            line = f"{symbol}  <@{user}>  ·  **{kinds}** unique  ·  {total} {'catch' if total == 1 else 'catches'}"
            (top if rank <= 3 else others).append(line)
        card.add_item(discord.ui.TextDisplay("### Server collectors\n" + "\n".join(top)))
        if others:
            card.add_item(discord.ui.Separator())
            card.add_item(discord.ui.TextDisplay("\n".join(others)))
        card.add_item(discord.ui.Separator())
        card.add_item(
            discord.ui.TextDisplay(personal + "\n-# Ranked by unique cats, then total catches.")
        )
    return discord.ui.LayoutView(timeout=None).add_item(card)


class TierPicker(discord.ui.Select["Album"]):
    def __init__(self, owned: dict[str, int], tier: str | None) -> None:
        options = [discord.SelectOption(label="All tiers", value="all", default=tier is None)]
        for name, pool in TIERS.items():
            count = sum(n in owned for n in pool)
            options.append(
                discord.SelectOption(
                    label=f"{name}  ·  {count}/{len(pool)}", value=name, default=tier == name
                )
            )
        super().__init__(placeholder="Browse your collection", options=options)

    async def callback(self, interaction: discord.Interaction) -> None:
        if self.view:
            self.view.draw(None if self.values[0] == "all" else self.values[0])
            await interaction.response.edit_message(
                view=self.view, allowed_mentions=discord.AllowedMentions.none()
            )


class Album(discord.ui.LayoutView):
    def __init__(self, uid: int, name: str, owned: dict[str, int], art: bool) -> None:
        super().__init__(timeout=300)
        self.uid = uid
        self.owner = discord.utils.escape_markdown(name)
        self.owned = {cat: n for cat, n in owned.items() if cat in CATS and n > 0}
        self.art = art
        self.message: discord.Message | None = None
        self.draw(None)

    def draw(self, tier: str | None, interactive: bool = True) -> None:
        self.clear_items()
        card = panel("album", COLOURS[tier] if tier else 0xFF95B7, self.art)
        known = len(self.owned)
        total = sum(self.owned.values())
        complete = sum(all(n in self.owned for n in pool) for pool in TIERS.values())
        card.add_item(
            discord.ui.TextDisplay(
                f"## {self.owner}’s collection\n**{known}/{len(CATS)}** unique  ·  **{total}** {'catch' if total == 1 else 'catches'}  ·  **{complete}/{len(TIERS)}** tiers complete"
            )
        )
        card.add_item(discord.ui.Separator())
        if tier:
            pool = TIERS[tier]
            have = [f"**{n}** ×{self.owned[n]}" for n in pool if n in self.owned]
            missing = [n for n in pool if n not in self.owned]
            card.add_item(
                discord.ui.TextDisplay(
                    f"### {tier}  ·  {len(have)}/{len(pool)}\n"
                    + ("  ·  ".join(have) or "No catches in this tier yet.")
                )
            )
            card.add_item(
                discord.ui.TextDisplay(
                    ("**Missing**\n" + " · ".join(missing) if missing else "✦ Tier complete")
                    + f"\n-# {ODDS[tier]:g}% tier chance"
                )
            )
        else:
            lines = []
            for label, names in TIERS.items():
                found = sum(n in self.owned for n in names)
                bar = "▰" * found + "▱" * (len(names) - found)
                lines.append(
                    f"{'✓' if found == len(names) else '◇'}  **{label}**  ·  {found}/{len(names)}   {bar}"
                )
            card.add_item(discord.ui.TextDisplay("\n".join(lines)))
            if not known:
                card.add_item(
                    discord.ui.TextDisplay("Send `cat` when a visitor appears to start your album.")
                )
            elif complete == len(TIERS):
                card.add_item(discord.ui.TextDisplay("✦ Collection complete"))
        if interactive:
            card.add_item(discord.ui.TextDisplay("-# Visit your cats in the pixel cottage with `/cats room` or `uwu cats room`."))
            card.add_item(discord.ui.ActionRow(TierPicker(self.owned, tier)))
        self.add_item(card)

    async def interaction_check(self, interaction: discord.Interaction) -> bool:
        if interaction.user.id == self.uid:
            return True
        await interaction.response.send_message(
            "Open your own collection with `/cats album`.", ephemeral=True
        )
        return False

    async def on_timeout(self) -> None:
        self.draw(None, False)
        if self.message:
            with suppress(discord.HTTPException):
                await self.message.edit(view=self, allowed_mentions=discord.AllowedMentions.none())
