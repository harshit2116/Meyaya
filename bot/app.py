"""Bot factory and lifecycle management."""

from __future__ import annotations

import asyncio
from collections.abc import AsyncIterator, Iterable
from contextlib import asynccontextmanager, suppress
import logging
import time
from typing import Any, cast

import aiohttp
import discord
from discord.ext import commands
from redis.asyncio import Redis
from redis.exceptions import RedisError
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker
from sqlalchemy.exc import SQLAlchemyError

from bot.cache.redis import build_redis_client
from bot.config.settings import Settings, get_settings
from bot.database.session import build_async_engine, build_session_factory
from bot.logging.setup import configure_logging
from bot.services.chat_memory import ChatMemoryService
from bot.services.gemini_decisions import GeminiDecisionService
from bot.services.gemini_embeddings import GeminiEmbeddingService
from bot.services.gemini_tts import GeminiTTSService
from bot.services.llm import LLMProvider
from bot.services.llm_factory import create_llm_provider
from bot.services.interactions import InteractionService
from bot.services.klipy import KlipyService
from bot.services.marriage import MarriageService
from bot.repositories.guild_settings import GuildSettingsRepository
from bot.utils.embeds import meyaya_embed
from bot.utils.components_v2 import install_components_v2
from bot.utils.image_work import ImageBusy
from bot.utils.command_parameters import normalize_member_parameters
from bot.utils.command_aliases import ALIAS_COMMANDS, install_command_aliases
from bot.utils.command_usage import problem_line, usage_embed
from bot.services.usage import ChatLimitReached, UsageService, is_silence
from bot.services.request_log import (
    RequestLogService,
    prefix_command_arguments,
    slash_command_arguments,
)
from bot.utils.command_context import TimedContext
from bot.utils.loading import install_command_loading
from bot.utils.application_emojis import load_application_emojis
from bot.utils.command_timing import install_command_timing, timing_stage
from bot.services.profile_aesthetic import ProfileAestheticService
from bot.services.chat_blacklist import ChatBlacklistService
from bot.services.ai_guard import AIGuard
from bot.logging.health import health
from bot.services.guild_features import FeatureDisabled, command_feature
from bot.services.topgg_votes import TopggVoteService
from bot.services.first_use import FirstUsePending, FirstUseService
from bot.data.help_catalog import COMMANDS_BY_NAME
from bot.services.voice_summary import VoiceSummaryService

logger = logging.getLogger(__name__)

HTTP_TIMEOUT = aiohttp.ClientTimeout(total=30, connect=10)
HTTP_CONNECTION_LIMIT = 20
HTTP_CONNECTIONS_PER_HOST = 5


DEFAULT_COMMAND_PREFIX = "uwu"


def resolve_command_prefix(bot: commands.Bot, message: discord.Message) -> list[str]:
    """Accept mention commands, reserving generated shortcuts for written prefixes."""

    prefixes = list(commands.when_mentioned(bot, message))
    content = message.content or ""
    # Words such as "im", "my" and "at" are conversation after a mention.
    # Use the same prefix decision for command processing and the chat listener.
    for prefix in tuple(prefixes):
        if content.startswith(prefix):
            words = content[len(prefix):].split(maxsplit=1)
            if words and words[0].casefold() in ALIAS_COMMANDS:
                prefixes.remove(prefix)
    guild = message.guild
    guild_id = guild.id if guild is not None else None
    getter = getattr(bot, "prefix_for_guild", None)
    candidate = getter(guild_id) if getter is not None else DEFAULT_COMMAND_PREFIX
    length = len(candidate)
    if content[:length].casefold() != candidate.casefold() or len(content) <= length:
        return prefixes
    if content[length].isspace():
        # Return the user's exact casing and one whitespace character so
        # discord.py can match it literally before parsing the command.
        prefixes.append(content[: length + 1])
    elif not candidate[-1].isalnum():
        # Symbol prefixes retain the familiar compact form, such as !help.
        prefixes.append(content[:length])
    return prefixes


class MeyayaBot(commands.Bot):
    """Discord bot configured for slash-command interaction."""

    def __init__(self, settings: Settings) -> None:
        install_components_v2()
        intents = discord.Intents.default()
        intents.members = True
        intents.message_content = True
        super().__init__(
            command_prefix=resolve_command_prefix,
            case_insensitive=True,
            intents=intents,
            help_command=None,
            max_messages=settings.discord_message_cache_size,
            chunk_guilds_at_startup=settings.discord_chunk_on_startup,
        )
        self.settings = settings
        self.meyaya_application_emojis: tuple[Any, ...] = ()
        self.started_at = time.monotonic()
        self._guild_prefixes: dict[int, str] = {}
        self._guild_autoresponders: dict[int, bool] = {}
        self._guild_disabled_features: dict[int, frozenset[str]] = {}
        self.add_check(self._feature_command_check)
        self.add_check(self._first_use_command_check)
        self._guild_chat_channels: dict[int, int | None] | None = None
        self.engine = build_async_engine(settings.database_url)
        self.session_factory: async_sessionmaker[AsyncSession] = build_session_factory(self.engine)
        self.usage = UsageService(self.session_factory, settings.quota_exempt_guild_id,
                                  vote_rewards_enabled=settings.topgg_enabled)
        self.votes = TopggVoteService(self.session_factory)
        self.first_use = FirstUseService(self.session_factory)
        self.voice_summaries = VoiceSummaryService(self.session_factory)
        self.topgg_api: Any = None
        self.request_log = RequestLogService(self.session_factory)
        self.chat_blacklist = ChatBlacklistService(self.session_factory)
        self.ai_guard = AIGuard(self.session_factory, settings)
        self._request_log_maintenance: asyncio.Task[None] | None = None
        self._dashboard_settings_refresh: asyncio.Task[None] | None = None
        self.dashboard: Any = None
        self.redis: Redis | None = None
        self.http_session: aiohttp.ClientSession | None = None
        self._klipy_service: KlipyService | None = None
        self._chat_memory_service: ChatMemoryService | None = None
        self._llm_provider: LLMProvider | None = None
        self._decision_service: GeminiDecisionService | None = None
        self._embedding_service: GeminiEmbeddingService | None = None
        self._tts_service: GeminiTTSService | None = None
        self._profile_aesthetic_service: ProfileAestheticService | None = None
        tree_obj: Any = self.tree
        tree_obj.on_error = self.on_app_command_error
        tree_obj.interaction_check = self._blacklist_interaction_check

    async def _blacklist_interaction_check(self, interaction: discord.Interaction) -> bool:
        if getattr(self.chat_blacklist, 'is_command_blocked', self.chat_blacklist.is_blocked)(interaction.guild_id, interaction.user.id):
            await interaction.response.defer(ephemeral=True)
            await interaction.delete_original_response()
            return False
        feature = command_feature(getattr(getattr(interaction, 'command', None), 'qualified_name', None))
        if feature and not self.feature_enabled(interaction.guild_id, feature):
            await interaction.response.send_message(str(FeatureDisabled(feature)), ephemeral=True)
            return False
        wrapped_command = getattr(getattr(interaction, "command", None), "wrapped", None)
        if wrapped_command is not None:
            # Pause slash commands before HybridAppCommand.prepare acquires or
            # releases command concurrency. The saved context keeps its options.
            context = await self.get_context(interaction)
            context.command = wrapped_command
            try:
                await self._first_use_command_check(context)
            except FirstUsePending:
                return False
        return True

    def feature_enabled(self, guild_id: int | None, feature: str) -> bool:
        return feature not in getattr(self, '_guild_disabled_features', {}).get(guild_id, ())

    def cache_guild_features(self, guild_id: int, disabled: Iterable[str]) -> None:
        self._guild_disabled_features[guild_id] = frozenset(disabled)

    async def _feature_command_check(self, ctx: commands.Context[Any]) -> bool:
        feature = command_feature(getattr(ctx.command, 'qualified_name', None))
        if feature and not self.feature_enabled(getattr(ctx.guild, 'id', None), feature):
            raise FeatureDisabled(feature)
        return True

    async def _first_use_command_check(self, ctx: commands.Context[Any]) -> bool:
        command = ctx.command
        entry = COMMANDS_BY_NAME.get(command.qualified_name.split(" ", 1)[0]) if command else None
        # Help and an explicitly requested tour stay directly accessible.
        # Administrative commands must never wait behind an introduction.
        if (ctx.guild is None or command is None or ctx.author.bot
                or command.qualified_name in {"guide", "help"}
                or (entry is not None and entry.category == "Server Admin")
                or type(getattr(command, "cog", None)).__name__ in {"AdminCog", "ModerationCog"}):
            return True
        chat: Any = self.get_cog("ChatCog")
        if chat is not None and await chat._maybe_show_first_use(ctx, command_context=ctx):
            raise FirstUsePending()
        return True

    @asynccontextmanager
    async def db_session(self) -> AsyncIterator[AsyncSession]:
        """Provide a managed async database session to commands and services."""

        with timing_stage('database_ms'):
            async with self.session_factory() as session:
                yield session

    async def setup_hook(self) -> None:
        """Load cogs and synchronize application commands."""

        try:
            await self.voice_summaries.recover()
        except (SQLAlchemyError, TimeoutError):
            logger.warning('Prior voice recap status recovery unavailable')
        await self.chat_blacklist.load()
        if self.settings.dashboard_enabled:
            from bot.web.dashboard import Dashboard

            self.dashboard = cast(Any, Dashboard)(self)
            await self.dashboard.start()
        self.redis = build_redis_client(
            self.settings.redis_url, verify_tls=self.settings.redis_tls_verify
        )
        try:
            await self.redis.ping()
            logger.info("Redis connected")
        except RedisError:
            logger.warning(
                "Redis unavailable. Continuing without short-term cache for this process."
            )
            if self.settings.redis_required:
                raise RuntimeError(
                    "Redis is required for this deployment but is unavailable"
                ) from None
            await self.redis.aclose()
            self.redis = None
        connector = aiohttp.TCPConnector(
            limit=HTTP_CONNECTION_LIMIT,
            limit_per_host=HTTP_CONNECTIONS_PER_HOST,
            ttl_dns_cache=300,
            enable_cleanup_closed=True,
        )
        self.http_session = aiohttp.ClientSession(
            connector=connector,
            timeout=HTTP_TIMEOUT,
        )
        if self.settings.topgg_enabled:
            from bot.services.topgg_api import TopggAPI

            self.topgg_api = TopggAPI(self.http_session, self.settings.topgg_api_token,
                                      self.settings.topgg_project_id)
        # These services are stateless wrappers around shared clients. Reuse
        # them instead of allocating a new wrapper for every command/message.
        self._klipy_service = KlipyService(
            self.settings.klipy_api_key,
            self.settings.klipy_rating,
            self.http_session,
            self.redis,
        )
        self._chat_memory_service = ChatMemoryService(self.redis)
        self._llm_provider = create_llm_provider(self.settings, self.http_session, self.ai_guard, redis=self.redis)
        shared_key_pool = getattr(self._llm_provider, "key_pool", None)
        self._decision_service = GeminiDecisionService(
            self.settings.gemini_keys,
            self.settings.gemini_decision_model,
            self.http_session,
            key_pool=shared_key_pool,
        )
        self._embedding_service = GeminiEmbeddingService(
            self.settings.gemini_keys,
            (
                self.settings.gemini_embedding_model,
                self.settings.gemini_embedding_fallback_model,
            ),
            self.http_session,
            redis=self.redis,
            key_pool=shared_key_pool,
        )
        self._tts_service = GeminiTTSService(
            self.settings.gemini_keys,
            (
                self.settings.gemini_tts_model,
                *self.settings.gemini_tts_fallback_models,
            ),
            self.http_session,
            default_voice=self.settings.gemini_voice,
            key_pool=shared_key_pool,
            model_rpd_limits={
                model: int(limits["rpd"])
                for model, limits in self.settings.gemini_model_limits.items()
                if limits.get("rpd", 0) > 0
            },
        )
        self._profile_aesthetic_service = ProfileAestheticService(self)
        await self._load_guild_prefixes()
        self._dashboard_settings_refresh = asyncio.create_task(self._refresh_dashboard_settings())
        self._request_log_maintenance = asyncio.create_task(
            self.request_log.maintenance(), name="request-log-retention"
        )
        await self.load_extension("bot.cogs.interactions")
        await self.load_extension("bot.cogs.daily")
        await self.load_extension("bot.cogs.cats")
        await self.load_extension("bot.cogs.profile")
        await self.load_extension("bot.cogs.profile_studio")
        await self.load_extension("bot.cogs.ship")
        await self.load_extension("bot.cogs.fun")
        await self.load_extension("bot.cogs.extras")
        await self.load_extension("bot.cogs.voting")
        await self.load_extension("bot.cogs.member_fun")
        await self.load_extension("bot.cogs.celestial")
        await self.load_extension("bot.cogs.fantasy")
        await self.load_extension("bot.cogs.character_catalog")
        await self.load_extension("bot.cogs.solo_games")
        await self.load_extension("bot.cogs.social_games")
        await self.load_extension("bot.cogs.marriage")
        await self.load_extension("bot.cogs.court")
        await self.load_extension("bot.cogs.fact_check")
        await self.load_extension("bot.cogs.memory")
        await self.load_extension("bot.cogs.elation")
        await self.load_extension("bot.cogs.chat")
        # Optional monitor cog (watches configured channels)
        await self.load_extension("bot.cogs.monitor")
        await self.load_extension("bot.cogs.voice_live")
        await self.load_extension("bot.cogs.admin")
        await self.load_extension("bot.cogs.moderation")
        await self.load_extension("bot.cogs.presence")
        await load_application_emojis(self)
        install_command_aliases(self)
        install_command_loading(self)
        install_command_timing(self)
        normalize_member_parameters(self)
        synced = await self.tree.sync()
        logger.info("Synced %s global slash commands", len(synced))
        if self.settings.guild_id and self.application_id is not None:
            # Global commands already appear in every guild; explicitly clear
            # any guild-scoped copies via HTTP PUT [] so duplicates vanish.
            guild = discord.Object(id=self.settings.guild_id)
            self.tree.clear_commands(guild=guild)
            await self.http.bulk_upsert_guild_commands(
                self.application_id, self.settings.guild_id, []
            )
            logger.info(
                "Cleared duplicate guild slash commands for guild=%s",
                self.settings.guild_id,
            )

    async def close(self) -> None:
        """Close external resources before shutting down the bot."""

        try:
            try:
                await self.request_log.close()
            except Exception:
                logger.exception("Failed to close request logging cleanly")
        finally:
            try:
                for name in ("_dashboard_settings_refresh", "_request_log_maintenance"):
                    task = getattr(self, name)
                    if task is not None:
                        task.cancel()
                        try:
                            with suppress(asyncio.CancelledError):
                                await task
                        except Exception:
                            logger.exception("Background maintenance failed during shutdown")
                        finally:
                            setattr(self, name, None)
                if self.dashboard is not None:
                    try:
                        await self.dashboard.close()
                    except Exception:
                        logger.exception("Failed to close dashboard cleanly")
                    finally:
                        self.dashboard = None
                for name in ("ModerationCog", "VoiceLiveCog"):
                    cog = self.get_cog(name)
                    if cog is not None:
                        try:
                            await cog.cog_unload()
                        except Exception:
                            logger.exception("Failed to unload %s cleanly", name)
            finally:
                try:
                    # Bot.close unloads remaining cogs before shared clients close.
                    # Failed or cancelled optional cleanup must not skip this step.
                    await super().close()
                finally:
                    try:
                        summaries = getattr(self, "voice_summaries", None)
                        if summaries is not None:
                            await summaries.close()
                    finally:
                        try:
                            if self.http_session is not None and not self.http_session.closed:
                                await self.http_session.close()
                        finally:
                            try:
                                if self.redis is not None:
                                    await self.redis.aclose()
                            finally:
                                await self.engine.dispose()

    async def on_command_error(self, ctx: commands.Context[Any], error: commands.CommandError) -> None:
        """Return friendly written-command errors and log only unexpected failures."""

        if isinstance(error, commands.CommandNotFound):
            return
        original: BaseException = error
        while isinstance(
            original,
            (
                commands.HybridCommandError,
                commands.CommandInvokeError,
                discord.app_commands.CommandInvokeError,
            ),
        ):
            original = original.original
        if isinstance(original, FirstUsePending):
            return
        if isinstance(original, commands.UserInputError):
            # discord.py starts the cooldown before parsing arguments, so a
            # wrong or missing argument would otherwise cost the member a wait.
            if ctx.command is not None:
                ctx.command.reset_cooldown(ctx)
            try:
                await ctx.send(
                    embed=usage_embed(ctx, problem_line(original)),
                    ephemeral=ctx.interaction is not None,
                    allowed_mentions=discord.AllowedMentions.none(),
                )
            except discord.HTTPException:
                pass
            return
        if isinstance(original, ImageBusy):
            message = str(original)
        elif isinstance(original, commands.CommandOnCooldown):
            message = f"That command needs a tiny break. Try again in {original.retry_after:.1f}s."
        elif isinstance(original, commands.MissingPermissions):
            perms = ", ".join(p.replace("_", " ").title() for p in original.missing_permissions)
            message = (
                f"You need **{perms}** permission to use that command."
                if perms
                else "You do not have the server permissions needed for that command."
            )
        elif isinstance(original, commands.BotMissingPermissions):
            perms = ", ".join(p.replace("_", " ").title() for p in original.missing_permissions)
            message = (
                f"I am missing **{perms}** permission to do that here."
                if perms
                else "I am missing a Discord permission needed to do that here."
            )
        elif isinstance(original, commands.NoPrivateMessage):
            message = "This command can only be used inside a server."
        elif isinstance(original, FeatureDisabled):
            message = str(original)
        elif isinstance(original, commands.CheckFailure):
            message = "You cannot use that command here."
        elif isinstance(original, discord.Forbidden):
            message = "I don't have the Discord permissions needed to finish that here."
        elif type(original) is commands.CommandError and str(original):
            message = str(original)
        elif isinstance(original, SQLAlchemyError):
            error_id = health.capture(original, command=getattr(ctx.command, 'qualified_name', 'unknown'),
                                      guild_id=getattr(ctx.guild, 'id', None), invocation='slash' if ctx.interaction else 'prefix')
            message = f"The database is temporarily unavailable. Please try again shortly.\nError ID: `{error_id}`"
        else:
            error_id = health.capture(original, command=getattr(ctx.command, 'qualified_name', 'unknown'),
                                      guild_id=getattr(ctx.guild, 'id', None),
                                      channel_id=getattr(ctx.channel, 'id', None),
                                      invocation='slash' if ctx.interaction else 'prefix')
            message = f"🌸 Something broke on my side.\nError ID: `{error_id}`"
        try:
            await ctx.send(
                embed=meyaya_embed("Tiny Hiccup", message, tone="danger", icon="💭"),
                ephemeral=ctx.interaction is not None,
            )
        except discord.HTTPException:
            pass

    async def on_app_command_error(
        self,
        interaction: discord.Interaction,
        error: discord.app_commands.AppCommandError,
    ) -> None:
        """Return the same friendly error language for slash commands."""

        original = getattr(error, "original", error)
        if isinstance(original, FirstUsePending):
            return
        if isinstance(original, ImageBusy):
            message = str(original)
        elif isinstance(original, discord.app_commands.CommandOnCooldown):
            message = f"That command needs a tiny break. Try again in {original.retry_after:.1f}s."
        elif isinstance(original, discord.app_commands.MissingPermissions):
            perms = ", ".join(p.replace("_", " ").title() for p in original.missing_permissions)
            message = (
                f"You need **{perms}** permission to use that command."
                if perms
                else "You do not have the server permissions needed for that command."
            )
        elif isinstance(original, discord.app_commands.BotMissingPermissions):
            perms = ", ".join(p.replace("_", " ").title() for p in original.missing_permissions)
            message = (
                f"I am missing **{perms}** permission to do that here."
                if perms
                else "I am missing a Discord permission needed to do that here."
            )
        elif isinstance(original, discord.app_commands.NoPrivateMessage):
            message = "This command can only be used inside a server."
        elif isinstance(
            original,
            (discord.app_commands.TransformerError, discord.app_commands.CommandSignatureMismatch),
        ):
            message = "I could not understand those options. Open `/help` and try once more."
        elif isinstance(original, discord.app_commands.CheckFailure):
            message = "You cannot use that command here."
        elif isinstance(original, discord.Forbidden):
            message = "I don't have the Discord permissions needed to finish that here."
        elif isinstance(original, SQLAlchemyError):
            error_id = health.capture(original, command=getattr(interaction.command, 'qualified_name', 'unknown'),
                                      guild_id=interaction.guild_id, channel_id=interaction.channel_id, invocation='slash')
            message = f"The database is temporarily unavailable. Please try again shortly.\nError ID: `{error_id}`"
        else:
            error_id = health.capture(original, command=getattr(interaction.command, 'qualified_name', 'unknown'),
                                      guild_id=interaction.guild_id, channel_id=interaction.channel_id, invocation='slash')
            message = f"🌸 Something broke on my side.\nError ID: `{error_id}`"
        embed = meyaya_embed("Tiny Hiccup", message, tone="danger", icon="💭")
        try:
            if interaction.response.is_done():
                await interaction.followup.send(embed=embed, ephemeral=True)
            else:
                await interaction.response.send_message(embed=embed, ephemeral=True)
        except discord.HTTPException:
            pass

    def build_klipy_service(self) -> KlipyService | None:
        """Return the shared Klipy service once runtime clients are ready."""

        return self._klipy_service

    def build_chat_memory_service(self) -> ChatMemoryService | None:
        """Return the shared short-term chat memory service."""

        return self._chat_memory_service

    def build_llm_provider(self) -> LLMProvider | None:
        """Return the configured LLM provider once the HTTP client is ready."""

        return self._llm_provider

    def build_decision_service(self) -> GeminiDecisionService | None:
        """Return the shared Gemini Decisions API classifier."""

        return self._decision_service

    def build_embedding_service(self) -> GeminiEmbeddingService | None:
        """Return the shared Gemini Embeddings semantic reranker."""

        return self._embedding_service

    def build_tts_service(self) -> GeminiTTSService | None:
        """Return the shared Gemini one-shot TTS synthesizer."""

        return self._tts_service

    def build_profile_aesthetic_service(self) -> ProfileAestheticService:
        """Return the shared public-profile analyzer and its short-lived asset cache."""

        if self._profile_aesthetic_service is None:
            self._profile_aesthetic_service = ProfileAestheticService(self)
        return self._profile_aesthetic_service

    async def generate_chat(
        self,
        guild_id: int | None,
        *args: Any,
        quota_user_id: int | None = None,
        **kwargs: Any,
    ) -> Any:
        """Reserve before generation and refund failures or silence responses."""
        if guild_id is None:
            raise ChatLimitReached("Meyaya chat commands are only available inside a server.")
        reserve_started = time.monotonic()
        with timing_stage('database_ms'), timing_stage('quota_ms'):
            # Connection establishment, allowance lookup, reservation and commit
            # all share this budget; cold connections need room for each step.
            async with asyncio.timeout(15):
                if quota_user_id is None:
                    day = await self.usage.reserve(guild_id)
                else:
                    day = await self.usage.reserve(guild_id, user_id=quota_user_id)
        reserve_ms = (time.monotonic() - reserve_started) * 1000
        if reserve_ms >= 250:
            logger.info("chat_quota reserve_ms=%.0f", reserve_ms)
        charged = False
        try:
            provider = self._llm_provider
            if provider is None:
                return None
            result = await provider.generate(*args, **kwargs)
            charged = (
                result is not None and bool(result.text.strip()) and not is_silence(result.text)
            )
            if charged and day is not None:
                from bot.services.chat_outcome import delivery
                state = delivery()
                if state is not None:
                    state.pending = (self.usage, guild_id, day)
            return result
        finally:
            if day is not None and not charged:
                try:
                    async with asyncio.timeout(8):
                        await self.usage.refund(guild_id, day)
                except (SQLAlchemyError, TimeoutError):
                    logger.warning('Chat allowance refund unavailable; review usage counters')

    async def get_context(
        self, origin: Any, /, *, cls: type[Any] = TimedContext
    ) -> Any:
        return await super().get_context(origin, cls=cls)

    async def on_command_completion(self, ctx: commands.Context[Any]) -> None:
        # Numeric timings only: never log arguments or message contents.
        elapsed = (discord.utils.utcnow() - ctx.message.created_at).total_seconds()
        command_name = ctx.command.qualified_name if ctx.command is not None else "unknown"
        if elapsed >= 2:
            logger.info("slow_command command=%s message_to_completion_ms=%.0f", command_name, elapsed * 1000)
        # Hybrid commands also emit app-command completion; count them only there.
        if ctx.guild is not None and ctx.interaction is None:
            await self._count_command(ctx.guild.id, command_name)
            await self.request_log.record_command(event_id=ctx.message.id, guild_id=ctx.guild.id,
                channel_id=ctx.channel.id, user=ctx.author, command=command_name,
                invocation='prefix', arguments=prefix_command_arguments(ctx),
                message_id=ctx.message.id)

    async def on_command(self, ctx: commands.Context[Any]) -> None:
        # Review logs are AI-chat only; command counts are recorded on completion.
        return

    async def on_message(self, message: discord.Message) -> None:
        if getattr(self.chat_blacklist, 'is_command_blocked', self.chat_blacklist.is_blocked)(
            message.guild.id if message.guild else None, message.author.id
        ):
            return
        moderation: Any = self.get_cog("ModerationCog")
        checked_at = time.monotonic()
        if moderation and await moderation.should_block(message):
            return
        delay = time.monotonic() - checked_at
        if delay >= 1:
            logger.info("slow_message_gate moderation_ms=%.0f", delay * 1000)
        if message.guild and not message.author.bot and not message.webhook_id and message.content.strip().casefold() == "cat":
            cafe: Any = self.get_cog("CatsCog")
            if cafe and await cafe.catch(message):
                return
        await self.process_commands(message)

    async def on_interaction(self, interaction: discord.Interaction) -> None:
        from bot.utils.game_interactions import reply_to_expired_game

        await reply_to_expired_game(self, interaction)

    async def on_app_command_completion(
        self, interaction: discord.Interaction, command: Any
    ) -> None:
        if interaction.guild_id is not None:
            await self._count_command(interaction.guild_id, command.qualified_name)
            await self.request_log.record_command(event_id=interaction.id, guild_id=interaction.guild_id,
                channel_id=interaction.channel_id, user=interaction.user, command=command.qualified_name,
                invocation='slash', arguments=slash_command_arguments(getattr(interaction, "data", None)))

    async def _count_command(self, guild_id: int, command_name: str) -> None:
        try:
            async with asyncio.timeout(3):
                await self.usage.command_completed(guild_id, command_name)
        except (SQLAlchemyError, TimeoutError):
            logger.warning("Could not record command usage")

    def build_interaction_service(self, session: AsyncSession) -> InteractionService:
        """Create an interaction service bound to the current runtime resources."""

        return InteractionService(
            session,
            self.build_klipy_service(),
            meyaya_user_id=self.user.id if self.user is not None else None,
        )

    def build_marriage_service(self, session: AsyncSession) -> MarriageService:
        """Create a marriage service bound to the current database session."""

        return MarriageService(session)

    def prefix_for_guild(self, guild_id: int | None) -> str:
        """Return one server's cached prefix, using uwu for DMs and new servers."""

        if guild_id is None:
            return DEFAULT_COMMAND_PREFIX
        return self._guild_prefixes.get(guild_id, DEFAULT_COMMAND_PREFIX)

    def cache_guild_prefix(self, guild_id: int, prefix: str) -> None:
        """Update the synchronous command-router cache after a committed change."""

        self._guild_prefixes[guild_id] = prefix

    def autoresponder_enabled(self, guild_id: int) -> bool:
        return self._guild_autoresponders.get(guild_id, False)

    def chat_allowed(self, guild_id: int, channel_id: int) -> bool:
        if not self.feature_enabled(guild_id, 'AI Chat'):
            return False
        # If configuration could not load, don't accidentally bypass restrictions.
        if self._guild_chat_channels is None:
            return False
        bound = self._guild_chat_channels.get(guild_id)
        return bound is None or bound == channel_id

    def cache_autoresponder(self, guild_id: int, enabled: bool) -> None:
        self._guild_autoresponders[guild_id] = enabled

    async def _load_guild_prefixes(self) -> None:
        """Warm the prefix cache without preventing startup during a DB outage."""

        try:
            async with self.db_session() as session:
                channels, prefixes, responders, features = await GuildSettingsRepository(
                    session
                ).list_runtime_settings()
            self._guild_chat_channels = channels
            self._guild_prefixes = prefixes
            self._guild_autoresponders = responders
            self._guild_disabled_features = features
        except SQLAlchemyError:
            logger.warning("Could not reload server settings; keeping last known configuration")

    async def _refresh_dashboard_settings(self) -> None:
        from bot.utils.host_metrics import HostMetrics
        metrics = HostMetrics()
        metrics.record(0)
        while True:
            expected = time.monotonic() + 60
            await asyncio.sleep(60)
            metrics.record(max(0, time.monotonic() - expected))
            try:
                await self._load_guild_prefixes()
                await self.chat_blacklist.load()
            except SQLAlchemyError:
                logger.warning("Could not refresh owner dashboard settings; retrying next minute")

    async def _remember_guild_identity(
        self,
        guild: discord.Guild,
        *,
        membership: bool = True,
        fetch_members_if_sparse: bool = False,
    ) -> None:
        from bot.services.guild_identity import remember_identity
        from bot.web.server_info import cached_member_preview, cached_server_info

        owner: discord.Member | discord.User | None = guild.owner or (
            self.get_user(guild.owner_id) if guild.owner_id is not None else None
        )
        if owner is None and guild.owner_id:
            try:
                owner = await self.fetch_user(guild.owner_id)
            except discord.HTTPException:
                pass

        info = cached_server_info(guild)
        if owner is not None:
            info["owner_name"] = info.get("owner_name") or owner.display_name
            info["owner_username"] = info.get("owner_username") or owner.name

        members_list: list[Any] = list(guild.members)
        human_count = sum(not m.bot for m in members_list)
        if (
            fetch_members_if_sparse
            and membership
            and human_count < 50
            and (guild.member_count or 0) > len(members_list)
        ):
            try:
                async with asyncio.timeout(3):
                    members_list = [member async for member in guild.fetch_members(limit=100)]
            except (discord.HTTPException, discord.ClientException, TimeoutError):
                pass
        info["member_preview"] = cached_member_preview(members_list)

        permissions = guild.me.guild_permissions if guild.me else None
        monitor: Any = self.get_cog("MonitorCog")
        info["readable_channels"] = len(
            [
                channel
                for channel in guild.text_channels
                if guild.me and channel.permissions_for(guild.me).view_channel
            ]
        )
        info["monitored_channels"] = monitor.monitored_channel_count(guild) if monitor else 0
        info["can_timeout"] = bool(permissions and permissions.moderate_members)

        try:
            await remember_identity(
                self.db_session,
                info,
                membership=membership,
                joined_at=guild.me.joined_at if guild.me else None,
            )
        except SQLAlchemyError:
            logger.warning("Could not save server identity for guild=%s", guild.id)

    async def on_guild_update(self, before: discord.Guild, after: discord.Guild) -> None:
        await self._remember_guild_identity(after)

    async def on_ready(self) -> None:
        """Log the connected bot account."""

        print(f"Logged in as {self.user} ({self.user.id if self.user else 'unknown'})")
        from bot.services.bot_profile_style import apply_all_guild_name_styles

        for guild in self.guilds:
            await self._remember_guild_identity(guild)
        await cast(Any, apply_all_guild_name_styles)(self)

    async def on_guild_available(self, guild: discord.Guild) -> None:
        await self._remember_guild_identity(guild)
        if self.is_ready():
            from bot.services.bot_profile_style import apply_guild_name_style

            await cast(Any, apply_guild_name_style)(self, guild)

    async def on_guild_join(self, guild: discord.Guild) -> None:
        await self._remember_guild_identity(guild, fetch_members_if_sparse=True)
        if self.is_ready():
            from bot.services.bot_profile_style import apply_guild_name_style

            await cast(Any, apply_guild_name_style)(self, guild)

    async def on_guild_remove(self, guild: discord.Guild) -> None:
        await self._remember_guild_identity(guild, membership=False)
        getattr(self, "_guild_name_style_attempted", set()).discard(guild.id)


def create_bot() -> MeyayaBot:
    """Create a configured bot instance."""

    configure_logging()
    return MeyayaBot(get_settings())
