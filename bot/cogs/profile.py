"""Unified member profile command."""

from __future__ import annotations

import asyncio
from io import BytesIO
from typing import Any, cast

import discord
from discord import app_commands
from discord.ext import commands
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.exc import SQLAlchemyError

from bot.app import MeyayaBot
from bot.models.meyaya_state import MeyayaUserState
from bot.repositories.meyaya_state import MeyayaStateRepository
from bot.services.meyaya_system import MeyayaSystemService
from bot.services.nicknames import decks
from bot.services.profile_aesthetic import ProfileVisual
from bot.services.profile_header import ProfileHeaderRenderer
from bot.services.profilecheck_render import ProfileCheckRenderer
from bot.services.profiles import ProfileService, ProfileSummary
from contextlib import suppress
from bot.utils.command_usage import UsageError
from bot.utils.embeds import build_profile_embed
from bot.utils.profile_v2 import build_profile_card
from bot.utils.render_status import ensure_text_permissions
from bot.views.nickname import NicknameView


class ProfileReviewView(discord.ui.LayoutView):
    """One native card with cached artwork, live data, and lazy review."""

    def __init__(
        self,
        bot: MeyayaBot,
        target: discord.Member,
        summary: ProfileSummary,
        visual: ProfileVisual,
        review_renderer: ProfileCheckRenderer,
    ) -> None:
        super().__init__(timeout=180)
        self.bot = bot
        self.target = target
        self.review_renderer = review_renderer
        self.message: Any = None
        self._rendering = False
        # Retain only compact display data, not downloaded member image bytes.
        self.details = build_profile_embed(target, cast(Any, summary), visual)
        card = build_profile_card(target, summary, visual)
        review: discord.ui.Button[Any] = discord.ui.Button(
            label="Visual review", emoji="✨", style=discord.ButtonStyle.primary
        )
        review.callback = self.visual_review  # type: ignore[method-assign]
        details: discord.ui.Button[Any] = discord.ui.Button(
            label="More details", emoji="📋", style=discord.ButtonStyle.secondary
        )
        details.callback = self.more_details  # type: ignore[method-assign]
        self._buttons = (review, details)
        card.add_item(discord.ui.Separator(spacing=discord.SeparatorSpacing.small))
        card.add_item(discord.ui.ActionRow(review, details))
        self.add_item(card)

    async def interaction_check(self, interaction: discord.Interaction) -> bool:
        blacklist = getattr(self.bot, "chat_blacklist", None)
        if blacklist and blacklist.is_command_blocked(interaction.guild_id, interaction.user.id):
            await interaction.response.send_message(
                "Meyaya commands are restricted for you here.", ephemeral=True
            )
            return False
        if interaction.guild_id is not None and not getattr(
            self.bot, "feature_enabled", lambda *_: True
        )(interaction.guild_id, "Profile Studio"):
            await interaction.response.send_message(
                "Profile Studio is turned off in this server.", ephemeral=True
            )
            return False
        return True

    async def visual_review(self, interaction: discord.Interaction) -> None:
        if self._rendering:
            await interaction.response.send_message(
                "Still rendering that visual review - give it a second!", ephemeral=True
            )
            return
        self._rendering = True
        try:
            await interaction.response.defer(ephemeral=True, thinking=True)
            visual = await self.bot.build_profile_aesthetic_service().inspect(self.target)
            guild = getattr(interaction, "guild", None)
            upload_limit = getattr(guild, "filesize_limit", None)
            if isinstance(upload_limit, int) and upload_limit > 0:
                _, rendered, extension = await self.review_renderer.render(
                    visual, max_bytes=upload_limit
                )
            else:
                _, rendered, extension = await self.review_renderer.render(visual)
            await interaction.followup.send(
                file=discord.File(BytesIO(rendered), filename=f"meyaya-profile-check.{extension}"),
                ephemeral=True,
                allowed_mentions=discord.AllowedMentions.none(),
            )
        except Exception:
            with suppress(discord.HTTPException):
                await interaction.followup.send(
                    "Could not render the visual review right now. Try `/profilecheck` directly!",
                    ephemeral=True,
                )
        finally:
            self._rendering = False

    async def more_details(self, interaction: discord.Interaction) -> None:
        await interaction.response.send_message(
            embed=self.details, ephemeral=True, allowed_mentions=discord.AllowedMentions.none()
        )

    async def on_timeout(self) -> None:
        for button in self._buttons:
            button.disabled = True
        self.stop()
        if self.message is not None:
            with suppress(Exception):
                await self.message.edit(view=self)


class ProfileCog(commands.Cog):
    """Display Discord, social, marriage, and Meyaya relationship data."""

    def __init__(self, bot: MeyayaBot) -> None:
        self.bot = bot
        self._header_renderer = ProfileHeaderRenderer()
        self._review_renderer = ProfileCheckRenderer()

    @commands.hybrid_command(  # type: ignore[arg-type]
        name="nickname", description="View, refresh, keep, or turn off your Meyaya nickname."
    )
    @commands.guild_only()
    @commands.cooldown(1, 15, commands.BucketType.member)
    @app_commands.choices(
        action=[
            app_commands.Choice(name=name.title(), value=name)
            for name in ("status", "refresh", "keep", "reroll", "reject", "on")
        ]
    )
    async def nickname(self, ctx: commands.Context[Any], action: str = "status") -> None:
        if ctx.guild is None:
            return
        action = action.lower().strip()
        if action == "refresh":
            action = "reroll"
        if action not in {"status", "keep", "reroll", "reject", "off", "on"}:
            raise UsageError("That isn't a nickname option.")
        await ctx.defer(ephemeral=True)
        if action == "status":
            async with self.bot.db_session() as session:
                state = await MeyayaStateRepository(session).get_user(ctx.guild.id, ctx.author.id)
                nickname, mode = (state.nickname, state.nickname_mode) if state else (None, "auto")
            view = NicknameView(
                self.bot,
                ctx.guild.id,
                ctx.author.id,
                nickname,
                mode,
                self._update_nickname,
                ctx.author.display_name,
            )
            view.message = await ctx.send(
                view=view, ephemeral=True, allowed_mentions=discord.AllowedMentions.none()
            )
            return
        _, _, message = await self._update_nickname(
            ctx.guild.id, ctx.author.id, ctx.author.display_name, action
        )
        await ctx.send(
            discord.utils.escape_markdown(message),
            ephemeral=True,
            allowed_mentions=discord.AllowedMentions.none(),
        )

    async def _update_nickname(
        self, guild_id: int, user_id: int, display_name: str, action: str
    ) -> tuple[str | None, str, str]:
        async with self.bot.db_session() as session:
            await session.execute(
                insert(MeyayaUserState)
                .values(guild_id=guild_id, user_id=user_id)
                .on_conflict_do_nothing()
            )
            state = await MeyayaStateRepository(session).get_user(
                guild_id, user_id, for_update=True
            )
            if state is None:
                raise SQLAlchemyError("Could not load the member's nickname state")
            if action in {"reject", "off"}:
                state.nickname = None
                state.nickname_mode = "off"
                message = "Nickname removed. You can enable nicknames again whenever you like."
            elif action == "keep":
                if state.nickname:
                    state.nickname_mode = "keep"
                    message = f"I’ll keep calling you {state.nickname}."
                else:
                    message = "You don't have a nickname to keep. Try a re-roll first."
            elif action.startswith("pick:"):
                choice = action.removeprefix("pick:")
                if state.nickname_mode == "off":
                    message = "Enable nicknames before choosing one."
                elif any(
                    choice in pool for pool in decks(display_name, guild_id, user_id).values()
                ):
                    state.nickname = choice
                    state.nickname_mode = "keep"
                    message = "Saved for this server."
                else:
                    message = "Your name changed. Open /nickname for fresh suggestions."
            elif action == "reroll" and state.nickname_mode == "off":
                message = "Enable nicknames before re-rolling."
            elif action == "reroll":
                previous, old_mode, revision = (
                    state.nickname,
                    state.nickname_mode,
                    state.nickname_revision,
                )
                state.nickname = None
                state.nickname_mode = "auto"
                if previous:
                    state.nickname_revision += 1
                MeyayaSystemService._assign_nickname_if_ready(
                    state, display_name, force=True, previous=previous
                )
                if state.nickname:
                    message = f"Your new nickname is {state.nickname}."
                else:
                    state.nickname, state.nickname_mode, state.nickname_revision = (
                        previous,
                        old_mode,
                        revision,
                    )
                    message = "I need a display name with letters to suggest a nickname."
            else:
                state.nickname_mode = "auto"
                message = "Nicknames are enabled. Let one develop naturally or re-roll now."
            result = state.nickname, state.nickname_mode, message
            await session.commit()
        return result

    @commands.hybrid_command(  # type: ignore[arg-type]
        name="profile",
        description="See a member's profile, relationships, activity, and Meyaya bond.",
    )
    @commands.guild_only()
    @app_commands.describe(member="Member to inspect; defaults to you")
    async def profile(
        self,
        ctx: commands.Context[Any],
        member: discord.Member | None = None,
    ) -> None:
        if ctx.guild is None:
            await ctx.send("This command only works inside a server.", ephemeral=True)
            return
        if not await ensure_text_permissions(ctx, "send the profile card"):
            return
        if ctx.interaction is not None:
            await ctx.defer()

        target = member or ctx.author
        if not isinstance(target, discord.Member):
            await ctx.send("I could not resolve that member.")
            return
        visual_task = asyncio.create_task(
            self.bot.build_profile_aesthetic_service().inspect(target)
        )
        try:
            async with self.bot.db_session() as session:
                summary = await ProfileService(session).build(target.id, ctx.guild.id)
            visual = await visual_task
        except BaseException:
            visual_task.cancel()
            await asyncio.gather(visual_task, return_exceptions=True)
            raise
        header = await self._header_renderer.render(visual, summary.titles)
        view = ProfileReviewView(self.bot, target, summary, visual, self._review_renderer)
        view.message = await ctx.send(
            file=discord.File(BytesIO(header), filename="meyaya-profile.png"),
            view=view,
            allowed_mentions=discord.AllowedMentions.none(),
        )


async def setup(bot: MeyayaBot) -> None:
    await bot.add_cog(ProfileCog(bot))
