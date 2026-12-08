"""Vote links and on-demand claims through Top.gg's read-only API."""

from __future__ import annotations

import asyncio
import logging
from typing import Any

import discord
from discord.ext import commands
from sqlalchemy.exc import SQLAlchemyError

from bot.app import MeyayaBot
from bot.services.topgg_api import TopggUnavailable
from bot.services.topgg_poll import TopggPoller
from bot.services.topgg_votes import VOTE_CREDITS, PollLeaseLost, VerifiedVote
from bot.utils.components_v2 import MeyayaView, send_native_embed
from bot.utils.embeds import meyaya_embed

logger = logging.getLogger(__name__)
# Exact media for https://klipy.com/gifs/elysia-honkai-impact-6, resolved via Klipy.
VOTE_THANKS_GIF = (
    "https://static.klipy.com/ii/4e7bea9f7a3371424e6c16ebc93252fe/22/29/Kj67SNmz02hGqrR.gif"
)


def vote_thanks_embed(vote: VerifiedVote) -> discord.Embed:
    embed = meyaya_embed(
        "You voted for Meyaya!",
        "Thank you for voting for **Meyaya** on top.gg! ♡\n\n"
        f"You've received **{VOTE_CREDITS} personal bonus AI replies**. "
        "Mention me directly or use an AI text command after your server's shared "
        "chat allowance runs out to use them.",
        icon="🌸",
    )
    expiry = int(vote.expires_at.timestamp())
    embed.add_field(
        name="Your reward expires", value=f"<t:{expiry}:F> · <t:{expiry}:R>", inline=False
    )
    embed.set_image(url=VOTE_THANKS_GIF)
    embed.set_footer(text="Your support means a lot. ♡ • GIF via KLIPY")
    return embed


class VoteView(MeyayaView):
    def __init__(self, cog: VotingCog, owner_id: int) -> None:
        super().__init__(timeout=180)
        self.cog = cog
        self.owner_id = owner_id
        self.message: Any = None
        self._check_button: discord.ui.Button[Any] | None = None
        bot_id = cog.bot.user.id if cog.bot.user is not None else 0
        self.add_item(
            discord.ui.Button(
                label="Vote on top.gg",
                emoji="🌸",
                url=f"https://top.gg/bot/{bot_id}/vote",
            )
        )
        if cog.bot.settings.topgg_enabled:
            button: discord.ui.Button[Any] = discord.ui.Button(
                label="Check vote",
                style=discord.ButtonStyle.secondary,
            )
            button.callback = self.check_vote  # type: ignore[method-assign]
            self._check_button = button
            self.add_item(button)

    async def interaction_check(self, interaction: discord.Interaction) -> bool:
        if interaction.user.id != self.owner_id:
            await interaction.response.send_message(
                "Run /vote to check your own reward.", ephemeral=True
            )
            return False
        blacklist = getattr(self.cog.bot, "chat_blacklist", None)
        if blacklist and blacklist.is_command_blocked(interaction.guild_id, interaction.user.id):
            await interaction.response.send_message(
                "Meyaya commands are restricted for you here.", ephemeral=True
            )
            return False
        return True

    async def check_vote(self, interaction: discord.Interaction) -> None:
        await interaction.response.defer(ephemeral=True, thinking=True)
        embed = await self.cog.reward_embed(interaction.user.id, recipient=interaction.user)
        new_view = VoteView(self.cog, interaction.user.id)
        try:
            await interaction.edit_original_response(embed=embed, view=new_view)
            new_view.message = interaction.message
        except Exception:
            await interaction.followup.send(
                embed=embed,
                view=new_view,
                ephemeral=True,
            )

    async def on_timeout(self) -> None:
        if self._check_button is not None:
            self._check_button.disabled = True
        self.stop()
        if self.message is not None:
            try:
                await self.message.edit(view=self)
            except Exception:
                pass


class VotingCog(commands.Cog):
    def __init__(self, bot: MeyayaBot) -> None:
        self.bot = bot
        self._poll_task: asyncio.Task[None] | None = None
        self._notification_task: asyncio.Task[None] | None = None
        self._notification_wakeup = asyncio.Event()

    async def cog_load(self) -> None:
        if not self.bot.settings.topgg_enabled:
            return
        self._notification_task = asyncio.create_task(
            self._notification_loop(), name="topgg-vote-dms"
        )
        if self.bot.settings.topgg_auto_detect_enabled:
            self._poll_task = asyncio.create_task(self._poll_loop(), name="topgg-vote-poll")

    async def cog_unload(self) -> None:
        tasks = [task for task in (self._poll_task, self._notification_task) if task is not None]
        for task in tasks:
            task.cancel()
        await asyncio.gather(*tasks, return_exceptions=True)
        self._poll_task = self._notification_task = None

    async def _poll_loop(self) -> None:
        await self.bot.wait_until_ready()
        if self.bot.user is None:
            return
        poller = TopggPoller(
            self.bot.topgg_api, self.bot.votes, self.bot.user.id, self.bot.settings.topgg_project_id
        )
        interval = self.bot.settings.topgg_poll_interval_seconds
        failures = 0
        while True:
            try:
                count = await poller.poll_once()
                failures = 0
                if count:
                    self._notification_wakeup.set()
                    logger.info("Top.gg automatic vote rewards added count=%s", count)
            except (
                TopggUnavailable,
                SQLAlchemyError,
                TimeoutError,
                OSError,
                PollLeaseLost,
            ) as error:
                # No tokens, provider bodies, cursors or database parameters.
                failures = min(failures + 1, 4)
                logger.warning(
                    "Top.gg automatic vote check unavailable error=%s", type(error).__name__
                )
            delay = min(interval * 2**failures, max(interval, 900))
            await asyncio.sleep(max(delay, self.bot.topgg_api.retry_after_seconds))

    async def _notification_loop(self) -> None:
        await self.bot.wait_until_ready()
        while True:
            self._notification_wakeup.clear()
            delay = 60
            try:
                if await self._deliver_pending_notifications_once() == 10:
                    delay = 1
            except (SQLAlchemyError, TimeoutError, OSError) as error:
                logger.warning(
                    "Top.gg pending DM delivery unavailable error=%s", type(error).__name__
                )
            try:
                await asyncio.wait_for(self._notification_wakeup.wait(), timeout=delay)
            except TimeoutError:
                pass

    async def _deliver_pending_notifications_once(self) -> int:
        async with asyncio.timeout(5):
            pending = await self.bot.votes.pending_notifications(limit=10)
        for vote in pending:
            await self.send_vote_thanks(None, vote)
        return len(pending)

    async def send_vote_thanks(
        self, recipient: discord.abc.User | None, vote: VerifiedVote
    ) -> bool | None:
        if recipient is not None and recipient.id != vote.user_id:
            logger.warning("Vote thank-you recipient mismatch")
            return False
        try:
            async with asyncio.timeout(5):
                if not await self.bot.votes.claim_notification(vote.vote_id):
                    return None
            async with asyncio.timeout(8):
                if recipient is None:
                    recipient = self.bot.get_user(vote.user_id) or await self.bot.fetch_user(
                        vote.user_id
                    )
                await send_native_embed(recipient, vote_thanks_embed(vote))
            return True
        except (discord.HTTPException, OSError, TimeoutError, SQLAlchemyError) as error:
            # DM permissions and delivery are optional; never log exception bodies.
            logger.info("Vote thank-you DM unavailable error=%s", type(error).__name__)
            return False

    @staticmethod
    def _reply_meter(remaining: int, total: int = VOTE_CREDITS, slots: int = 10) -> str:
        clamped = max(0, min(remaining, total))
        filled = round((clamped / total) * slots) if total > 0 else 0
        return "▰" * filled + "▱" * (slots - filled)

    async def reward_embed(
        self, user_id: int, *, recipient: discord.abc.User | None = None
    ) -> discord.Embed:
        enabled = self.bot.settings.topgg_enabled
        auto_detect = getattr(self.bot.settings, "topgg_auto_detect_enabled", True)
        description = (
            f"Support Meyaya on top.gg to unlock **{VOTE_CREDITS} personal AI replies** "
            "for **12 hours**."
            if enabled
            else "Support Meyaya by voting on top.gg. Chat rewards are not active yet."
        )
        embed = meyaya_embed("Vote for Meyaya", description, icon="🌸")
        avatar = getattr(self.bot.user, "display_avatar", None)
        avatar_url = getattr(avatar, "url", None)
        if isinstance(avatar_url, str) and avatar_url:
            embed.set_thumbnail(url=avatar_url)
        if not enabled:
            return embed
        new_vote = None
        try:
            if self.bot.user is None:
                raise TopggUnavailable("Vote verification is starting up. Try again shortly.")
            async with asyncio.timeout(10):
                vote = await self.bot.topgg_api.check_vote(self.bot.user.id, user_id)
                if vote is not None:
                    inserted = await self.bot.votes.record(vote)
                    if inserted:
                        new_vote = vote
                    note = (
                        f"✦ Vote confirmed! **{VOTE_CREDITS} bonus replies added.**"
                        if inserted
                        else "✦ Vote active - reward already claimed."
                    )
                else:
                    note = (
                        "No active vote yet - votes sync automatically within a minute."
                        if auto_detect
                        else "No active vote yet - vote on top.gg, then press Check vote."
                    )
        except TopggUnavailable as error:
            note = str(error)
        except (SQLAlchemyError, TimeoutError):
            logger.warning("Top.gg reward verification could not finish")
            note = "Couldn't finish checking your vote right now. Try again shortly."
        # Only the request that committed the new receipt may send a DM. The
        # database's unique constraints prevent duplicate sends across rechecks,
        # concurrent commands, cog reloads and process restarts.
        if new_vote is not None and recipient is not None:
            sent = await self.send_vote_thanks(recipient, new_vote)
            if sent is False:
                note += "\nYour reward is saved, though your thank-you DM couldn't be delivered."
        embed.add_field(name="Vote status", value=note, inline=False)
        try:
            async with asyncio.timeout(5):
                status = await self.bot.votes.status(user_id)
            remaining = int(status["remaining"])
            meter = self._reply_meter(remaining)
            detail = f"`{meter}`  **{remaining} / {VOTE_CREDITS}** bonus replies remaining"
            expiry = status["expires_at"]
            if expiry is not None and expiry > discord.utils.utcnow():
                detail += f"\nExpires <t:{int(expiry.timestamp())}:R>"
            elif expiry is not None:
                detail += "\nPrevious reward expired - ready to vote again."
            embed.add_field(name="Personal balance", value=detail, inline=False)
        except (SQLAlchemyError, TimeoutError):
            logger.warning("Top.gg reward status unavailable")
            embed.add_field(
                name="Personal balance",
                value="Balance temporarily unavailable. Please check again shortly.",
                inline=False,
            )
        footer_lead = (
            "Auto-tracked on top.gg" if auto_detect else "Press Check vote after voting"
        )
        embed.set_footer(
            text=(
                f"{footer_lead} · Used across servers after shared chat runs out · "
                "Unused replies expire after 12h"
            )
        )
        return embed

    @commands.hybrid_command(  # type: ignore[arg-type]
        name="vote", description="Vote on top.gg and check your personal bonus AI replies."
    )
    @commands.cooldown(1, 5, commands.BucketType.user)
    async def vote(self, ctx: commands.Context[Any]) -> None:
        if ctx.interaction is not None:
            await ctx.defer(ephemeral=True)
        await ctx.send(
            embed=await self.reward_embed(ctx.author.id, recipient=ctx.author),
            view=VoteView(self, ctx.author.id),
            ephemeral=True,
        )


async def setup(bot: MeyayaBot) -> None:
    await bot.add_cog(VotingCog(bot))
