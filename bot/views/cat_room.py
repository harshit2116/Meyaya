"""An owner-controlled visit to the cats in one server album."""

import asyncio
from contextlib import closing, suppress
from io import BytesIO
from time import monotonic
from typing import Any
import discord
from bot.services.cat_room import (
    RGB,
    SPOTS,
    START,
    STEPS,
    SETTLE_FRAMES,
    WALK_FRAMES,
    WALK_MS,
    outfit,
    render,
    step,
)
from bot.services.cottage_scenery import FRAMES, FRAME_MS
from bot.services.mooncats import CATS, COLOURS


class RoomButton(discord.ui.Button["CatRoom"]):
    def __init__(self, action: str, label: str, disabled: bool = False):
        super().__init__(
            label=label,
            custom_id=f"cottage:{action}",
            disabled=disabled,
            style=discord.ButtonStyle.primary if action == "pet" else discord.ButtonStyle.secondary,
        )
        self.action = action

    async def callback(self, interaction: discord.Interaction) -> None:
        if self.view:
            await self.view.act(interaction, self.action)


class Visit(discord.ui.Select["CatRoom"]):
    def __init__(self, room: "CatRoom"):
        super().__init__(
            custom_id="cottage:visit",
            placeholder="Visit a cat",
            options=[
                discord.SelectOption(
                    label=name,
                    description=f"{CATS[name]} · ×{room.owned[name]}",
                    default=i == room.focus,
                )
                for i, name in enumerate(room.names)
            ],
        )

    async def callback(self, interaction: discord.Interaction) -> None:
        if self.view:
            await self.view.act(interaction, self.values[0])


class CatRoom(discord.ui.LayoutView):
    def __init__(self, guild_id: int, uid: int, owned: dict[str, int], palette: tuple[RGB, RGB]):
        super().__init__(timeout=300)
        self.guild_id = guild_id
        self.uid = uid
        self.owned = owned
        self.palette = palette
        self.collection = tuple(n for n in reversed(CATS) if owned.get(n, 0) > 0)
        self.pages = max(1, (len(self.collection) + len(SPOTS) - 1) // len(SPOTS))
        self.page = self.focus = self.version = 0
        self.pos = START
        self.facing = "down"
        self.pet = False
        self.message: discord.Message | None = None
        self.lock = asyncio.Lock()
        self.pending = 0
        self.started = monotonic()
        self.phase = 0
        self.next_step = 0.0

    @property
    def names(self) -> tuple[str, ...]:
        start = self.page * len(SPOTS)
        return self.collection[start : start + len(SPOTS)]

    def move(self, action: str) -> None:
        self.pet = False
        if action in STEPS:
            target = step(self.pos, action, len(self.names))
            if target:
                self.pos = target
                self.facing = action
                if self.names:
                    x, y = target
                    self.focus = min(
                        range(len(self.names)),
                        key=lambda i: abs(SPOTS[i][0] - x) + abs(SPOTS[i][1] - y),
                    )
        elif action in ("prev", "next"):
            self.page = (self.page + (1 if action == "next" else -1)) % self.pages
            self.pos, self.focus, self.facing = START, 0, "down"
        elif self.names and (action == "pet" or action in self.names):
            if action != "pet":
                self.focus = self.names.index(action)
            x, y = SPOTS[self.focus]
            self.pos = (x + 1 if x < 3 else x - 1, y)
            self.facing = "left" if x < 3 else "right"
            self.pet = action == "pet"

    def clock(self) -> int:
        return (self.phase + round((monotonic() - self.started) * 1000 / FRAME_MS)) % FRAMES

    async def footage(self, phase: int, walking: bool) -> bytes:
        return await asyncio.to_thread(
            render,
            self.names,
            self.pos,
            self.palette,
            self.focus,
            self.pet,
            self.facing,
            phase,
            walking,
        )

    async def draw(self, walking: bool = False) -> discord.File:
        phase = self.clock() if self.version else 0
        data = await self.footage(phase, walking)
        self.phase = phase
        self.started = monotonic()
        self.version += 1
        filename = f"cottage-{self.version}.gif"
        self.clear_items()
        name = self.names[self.focus] if self.names else ""
        card: discord.ui.Container[Any] = discord.ui.Container(
            accent_colour=COLOURS[CATS[name]] if name else 0xFFAC85
        )
        card.add_item(
            discord.ui.TextDisplay(f"### Purradox  ·  Cat Cottage     {self.page + 1}/{self.pages}")
        )
        card.add_item(
            discord.ui.MediaGallery(
                discord.MediaGalleryItem(
                    f"attachment://{filename}",
                    description="Your pixel cottage. " + ", ".join(self.names),
                )
            )
        )
        if name:
            text = f"**{name}**  ·  {CATS[name]}  ·  ×{self.owned[name]}"
            if self.pet:
                text += f"\n{name} leans into your hand and purrs. ♡"
            else:
                text += "\n-# Walk with the arrows or pick a cat to visit."
        else:
            text = "Your cottage is ready. Send `cat` when a visitor appears to bring your first cat home."
        card.add_item(discord.ui.TextDisplay(text))
        if name:
            card.add_item(discord.ui.ActionRow(Visit(self)))

        def arrow(key: str, symbol: str) -> RoomButton:
            return RoomButton(key, symbol, step(self.pos, key, len(self.names)) is None)

        card.add_item(
            discord.ui.ActionRow(
                RoomButton("prev", "‹ Prev", self.pages == 1),
                arrow("up", "▲"),
                RoomButton("next", "Next ›", self.pages == 1),
            )
        )
        card.add_item(
            discord.ui.ActionRow(
                arrow("left", "◀"),
                arrow("down", "▼"),
                arrow("right", "▶"),
                RoomButton("pet", "♡ Pet", not name),
            )
        )
        self.add_item(card)
        return discord.File(BytesIO(data), filename=filename)

    async def interaction_check(self, interaction: discord.Interaction) -> bool:
        if interaction.user.id == self.uid and interaction.guild_id == self.guild_id:
            return True
        await interaction.response.send_message(
            "Open your own cottage with `/cats room`.", ephemeral=True
        )
        return False

    async def act(self, interaction: discord.Interaction, action: str) -> None:
        if self.is_finished() or self.pending >= 3:
            await interaction.response.defer()
            return
        self.pending += 1
        try:
            await interaction.response.defer()
            async with self.lock:
                if self.is_finished():
                    return
                if action in STEPS and not step(self.pos, action, len(self.names)):
                    return
                await asyncio.sleep(max(0, self.next_step - monotonic()))
                self.move(action)
                walking = action in STEPS
                with closing(await self.draw(walking)) as file:
                    await interaction.edit_original_response(
                        view=self,
                        attachments=[file],
                        allowed_mentions=discord.AllowedMentions.none(),
                    )
                version = self.version
                self.started = monotonic()
                self.next_step = self.started + WALK_FRAMES * WALK_MS / 1000 if walking else 0
        finally:
            self.pending -= 1
        if not walking:
            return
        # Only the last step in a burst needs a looping idle attachment.
        await asyncio.sleep(0.22)
        if self.version != version or self.is_finished():
            return
        phase = (self.phase + round((WALK_FRAMES + SETTLE_FRAMES) * WALK_MS / FRAME_MS)) % FRAMES
        data = await self.footage(phase, False)
        await asyncio.sleep(max(0, self.next_step + SETTLE_FRAMES * WALK_MS / 1000 - monotonic()))
        async with self.lock:
            if self.version != version or self.is_finished():
                return
            with closing(discord.File(BytesIO(data), filename=f"cottage-{version}.gif")) as idle:
                await interaction.edit_original_response(view=self, attachments=[idle])
            self.phase = phase
            self.started = monotonic()

    async def on_timeout(self) -> None:
        async with self.lock:
            for item in self.walk_children():
                if isinstance(item, (RoomButton, Visit)):
                    item.disabled = True
            if self.message:
                with suppress(discord.HTTPException):
                    await self.message.edit(view=self)


async def avatar_colours(member: discord.Member | discord.User) -> tuple[RGB, RGB]:
    data = b""
    with suppress(discord.HTTPException, TimeoutError, OSError):
        asset = member.display_avatar.replace(size=64, format="png")
        data = await asyncio.wait_for(asset.read(), timeout=4)
    return await asyncio.to_thread(outfit, data, member.id)
