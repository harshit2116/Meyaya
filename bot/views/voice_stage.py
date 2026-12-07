"""Interactive Components V2 Live Voice Stage control panel for /join."""

from __future__ import annotations

import asyncio
from contextlib import suppress
from datetime import UTC, datetime, timedelta
import logging
from typing import TYPE_CHECKING, Any

import discord

from bot.data.voices import VOICE_DESCRIPTIONS
from bot.utils.components_v2 import MeyayaView
from bot.utils.embeds import MeyayaColors, meyaya_embed
from bot.views.voice_picker import VoicePicker

if TYPE_CHECKING:
    from bot.cogs.voice_live import VoiceLiveCog
    from bot.services.voice_session import VoiceChatSession

logger = logging.getLogger(__name__)

MAX_SPEAK_CHARS = 500

_MOOD_META: dict[str, tuple[str, int]] = {
    "normal": ("🌸", MeyayaColors.PINK),
    "happy": ("😊", MeyayaColors.BLUSH),
    "sleepy": ("😴", MeyayaColors.LAVENDER),
    "annoyed": ("😤", MeyayaColors.CORAL),
    "chaotic": ("😈", 0xF06595),
    "jealous": ("💚", MeyayaColors.MINT),
}


def _format_duration(seconds: float) -> str:
    total = max(0, int(seconds))
    minutes, secs = divmod(total, 60)
    hours, minutes = divmod(minutes, 60)
    if hours:
        return f"{hours}h {minutes:02d}m {secs:02d}s"
    return f"{minutes:02d}:{secs:02d}"


def _session_bar(elapsed_seconds: float, limit_minutes: int, *, segments: int = 8) -> str:
    total_seconds = max(60, int(limit_minutes) * 60)
    ratio = max(0.0, min(1.0, elapsed_seconds / total_seconds))
    filled = round(ratio * segments)
    return "`" + "▰" * filled + "▱" * (segments - filled) + "`"


def _listener_count(session: Any) -> int:
    channel = getattr(getattr(session, "voice_client", None), "channel", None)
    members = getattr(channel, "members", None) or ()
    return sum(1 for member in members if not getattr(member, "bot", False))


def _channel_label(session: Any, fallback_name: str = "Voice channel") -> tuple[str, str]:
    channel = getattr(getattr(session, "voice_client", None), "channel", None)
    channel_id = getattr(channel, "id", None) or getattr(session, "_summary_channel_id", None)
    channel_name = getattr(channel, "name", None) or getattr(
        session, "_summary_channel_name", fallback_name
    )
    mention = f"<#{channel_id}>" if channel_id else f"**{channel_name}**"
    return mention, str(channel_name)


def build_voice_stage_embed(
    session: VoiceChatSession,
    *,
    bot_avatar_url: str | None = None,
    session_minutes: int = 10,
    now: datetime | None = None,
) -> discord.Embed:
    """Build the live V2 Voice Stage card with active persona/voice and session timer."""
    mood_key = str(getattr(session, "active_mood", "normal") or "normal").lower()
    mood_icon, accent = _MOOD_META.get(mood_key, ("🌸", MeyayaColors.PINK))
    mood_label = mood_key.title()
    energy = getattr(session, "active_energy", None)

    voice_name = str(getattr(session, "voice_name", "Leda") or "Leda")
    voice_desc = VOICE_DESCRIPTIONS.get(voice_name, "Studio")
    listening = bool(getattr(session, "listening_enabled", True))
    channel_mention, _ = _channel_label(session)
    listeners = _listener_count(session)
    listener_text = f"**{listeners}** listener{'s' if listeners != 1 else ''}"

    status_line = (
        "🟢 **Listening live** - speak anytime in VC"
        if listening
        else "🔇 **Mic paused** - use **Speak** or `/voice` for spoken replies"
    )

    started = getattr(session, "started_at", None) or (now or datetime.now(UTC))
    ends_at = started + timedelta(minutes=max(1, int(session_minutes)))
    elapsed = float(getattr(session, "elapsed_seconds", 0.0) or 0.0)
    bar = _session_bar(elapsed, session_minutes)

    embed = meyaya_embed(
        "Meyaya Voice Stage",
        f"{channel_mention} · {listener_text}\n{status_line}",
        color=accent,
        icon="🎙️",
    )

    energy_part = f" · Energy **{energy}%**" if isinstance(energy, int) else ""
    embed.add_field(
        name="Active Persona & Voice",
        value=(
            f"{mood_icon} **Meyaya** - Mood: **{mood_label}**{energy_part}\n"
            f"🎵 Studio Voice: **{voice_name}** *({voice_desc})*"
        ),
        inline=False,
    )

    embed.add_field(
        name="Live Session Timer",
        value=(
            f"Started <t:{int(started.timestamp())}:R> · Auto-ends <t:{int(ends_at.timestamp())}:R>\n"
            f"{bar} `{_format_duration(elapsed)} / {session_minutes:02d}:00`"
        ),
        inline=False,
    )

    embed.set_footer(
        text="Controls work for members in this VC · Switch Voice requires Manage Server"
    )
    if bot_avatar_url:
        embed.set_thumbnail(url=bot_avatar_url)
    return embed


def build_voice_ended_embed(
    *,
    channel_name: str,
    voice_name: str,
    elapsed_seconds: float,
    reason: str = "Disconnected safely.",
    bot_avatar_url: str | None = None,
) -> discord.Embed:
    """Build the clean muted card once the live voice session ends (no recap)."""
    embed = meyaya_embed(
        "Voice Session Ended",
        (
            f"Left **{discord.utils.escape_markdown(channel_name[:80])}** - {reason}\n\n"
            f"-# Studio Voice: **{voice_name}** · Duration: **{_format_duration(elapsed_seconds)}**"
        ),
        tone="muted",
        icon="🌙",
    )
    if bot_avatar_url:
        embed.set_thumbnail(url=bot_avatar_url)
    return embed


class VoiceSpeakModal(discord.ui.Modal):
    """Modal for sending a text prompt that Meyaya speaks aloud in VC."""

    def __init__(self, cog: VoiceLiveCog, guild_id: int) -> None:
        super().__init__(title="Speak Through Meyaya in VC", timeout=180)
        self.cog = cog
        self.guild_id = guild_id
        self.prompt_input: discord.ui.TextInput[VoiceSpeakModal] = discord.ui.TextInput(
            label="What should Meyaya respond to?",
            style=discord.TextStyle.paragraph,
            placeholder="Type a message or question for Meyaya to reply to out loud...",
            required=True,
            min_length=1,
            max_length=MAX_SPEAK_CHARS,
        )
        self.add_item(self.prompt_input)

    async def on_submit(self, interaction: discord.Interaction) -> None:
        message = " ".join(str(self.prompt_input.value).split()).strip()
        if not message:
            await interaction.response.send_message("Enter a message first.", ephemeral=True)
            return
        blacklist = getattr(self.cog.bot, "chat_blacklist", None)
        if blacklist is not None and await blacklist.inspect(
            self.guild_id, interaction.user.id, message
        ):
            await interaction.response.defer(ephemeral=True)
            with suppress(discord.HTTPException):
                await interaction.delete_original_response()
            return
        session = self.cog.active_session(self.guild_id)
        if session is None:
            await interaction.response.send_message(
                "No active voice session right now. Use `/join` to start one.",
                ephemeral=True,
            )
            return
        user_channel = getattr(getattr(interaction.user, "voice", None), "channel", None)
        if user_channel is None or user_channel.id != session.connected_channel_id:
            await interaction.response.send_message(
                "Join Meyaya's voice channel to send her a spoken-reply request.",
                ephemeral=True,
            )
            return
        await interaction.response.defer(ephemeral=True)
        try:
            await asyncio.wait_for(session.reply_to_text(interaction.user.id, message), timeout=15)
        except (RuntimeError, TimeoutError):
            await interaction.followup.send(
                "The voice connection isn't ready yet. Try again shortly.",
                ephemeral=True,
            )
            return
        await interaction.followup.send("Sent - listen for Meyaya in voice chat.", ephemeral=True)


class VoiceStageView(MeyayaView):
    """Live Voice Stage quick controls (Pause/Resume Mic, Speak, Voice Check, Switch Voice, Leave)."""

    def __init__(
        self,
        cog: VoiceLiveCog,
        guild_id: int,
        session: VoiceChatSession,
        *,
        timeout: float | None = None,
    ) -> None:
        session_minutes = int(getattr(cog.bot.settings, "voice_session_minutes", 10) or 10)
        resolved_timeout = timeout if timeout is not None else max(660.0, session_minutes * 60 + 60)
        super().__init__(timeout=resolved_timeout)
        self.cog = cog
        self.guild_id = guild_id
        self.session = session
        self.session_minutes = session_minutes
        self.message: discord.Message | None = None
        self._ended = False
        self._action_lock = asyncio.Lock()
        _, self._last_channel_name = _channel_label(session)
        self._last_voice_name = str(getattr(session, "voice_name", "Leda") or "Leda")
        self._sync_mic_button()

    def _bot_avatar_url(self) -> str | None:
        user = getattr(self.cog.bot, "user", None)
        avatar = getattr(user, "display_avatar", None)
        return str(avatar.url) if avatar is not None else None

    def _sync_mic_button(self) -> None:
        listening = bool(getattr(self.session, "listening_enabled", True))
        if listening:
            self.toggle_mic.label = "Pause Mic"
            self.toggle_mic.emoji = "🔇"
            self.toggle_mic.style = discord.ButtonStyle.secondary
        else:
            self.toggle_mic.label = "Resume Mic"
            self.toggle_mic.emoji = "🎙️"
            self.toggle_mic.style = discord.ButtonStyle.success

    def _disable_all(self) -> None:
        for child in self.children:
            if isinstance(child, (discord.ui.Button, discord.ui.Select)):
                child.disabled = True

    def current_embed(self) -> discord.Embed:
        _, self._last_channel_name = _channel_label(self.session, self._last_channel_name)
        self._last_voice_name = str(
            getattr(self.session, "voice_name", self._last_voice_name) or self._last_voice_name
        )
        self._sync_mic_button()
        return build_voice_stage_embed(
            self.session,
            bot_avatar_url=self._bot_avatar_url(),
            session_minutes=self.session_minutes,
        )

    async def refresh_live(self, new_session: VoiceChatSession | None = None) -> None:
        """Update the live panel in place (e.g. after /listen or voice switch)."""
        if self._ended:
            return
        if new_session is not None:
            self.session = new_session
        if not self.session.is_active:
            await self.mark_ended()
            return
        embed = self.current_embed()
        if self.message is not None:
            with suppress(discord.HTTPException):
                await self.message.edit(embed=embed, view=self)

    async def mark_ended(self, *, reason: str = "Disconnected safely.") -> None:
        """Transition this panel to its muted ended state and disable all buttons."""
        if self._ended:
            return
        self._ended = True
        self._disable_all()
        self.stop()
        elapsed = float(getattr(self.session, "elapsed_seconds", 0.0) or 0.0)
        embed = build_voice_ended_embed(
            channel_name=self._last_channel_name,
            voice_name=self._last_voice_name,
            elapsed_seconds=elapsed,
            reason=reason,
            bot_avatar_url=self._bot_avatar_url(),
        )
        if self.message is not None:
            with suppress(discord.HTTPException):
                await self.message.edit(embed=embed, view=self)

    async def interaction_check(self, interaction: discord.Interaction) -> bool:
        blacklist = getattr(self.cog.bot, "chat_blacklist", None)
        if blacklist is not None and blacklist.is_blocked(interaction.guild_id, interaction.user.id):
            await interaction.response.defer(ephemeral=True)
            with suppress(discord.HTTPException):
                await interaction.delete_original_response()
            return False
        return True

    def _current_active_session(self) -> VoiceChatSession | None:
        active = self.cog.active_session(self.guild_id)
        if active is not None:
            self.session = active
        return active

    async def _require_session_control(
        self, interaction: discord.Interaction
    ) -> VoiceChatSession | None:
        session = self._current_active_session()
        if session is None:
            await self.mark_ended(reason="This voice session is no longer active.")
            await interaction.response.send_message(
                "This voice session has already ended. Run `/join` to start a new one.",
                ephemeral=True,
            )
            return None
        if not self.cog._can_control_session(interaction.user, session):
            await interaction.response.send_message(
                "Join Meyaya's current voice channel (or be a server manager) to use these controls.",
                ephemeral=True,
            )
            return None
        return session

    @discord.ui.button(label="Pause Mic", emoji="🔇", style=discord.ButtonStyle.secondary, row=0)
    async def toggle_mic(
        self, interaction: discord.Interaction, _: discord.ui.Button[Any]
    ) -> None:
        session = await self._require_session_control(interaction)
        if session is None:
            return
        async with self._action_lock:
            await session.set_listening(not session.listening_enabled)
            embed = self.current_embed()
        await interaction.response.edit_message(embed=embed, view=self)

    @discord.ui.button(label="Speak", emoji="💬", style=discord.ButtonStyle.primary, row=0)
    async def speak(
        self, interaction: discord.Interaction, _: discord.ui.Button[Any]
    ) -> None:
        session = self._current_active_session()
        if session is None:
            await self.mark_ended(reason="This voice session is no longer active.")
            await interaction.response.send_message(
                "This voice session has already ended. Run `/join` to start a new one.",
                ephemeral=True,
            )
            return
        user_channel = getattr(getattr(interaction.user, "voice", None), "channel", None)
        if user_channel is None or user_channel.id != session.connected_channel_id:
            await interaction.response.send_message(
                "Join Meyaya's voice channel to send her a spoken-reply request.",
                ephemeral=True,
            )
            return
        await interaction.response.send_modal(VoiceSpeakModal(self.cog, self.guild_id))

    @discord.ui.button(label="Voice Check", emoji="🔊", style=discord.ButtonStyle.secondary, row=0)
    async def voice_check(
        self, interaction: discord.Interaction, _: discord.ui.Button[Any]
    ) -> None:
        session = await self._require_session_control(interaction)
        if session is None:
            return
        await interaction.response.defer(ephemeral=True)
        try:
            await asyncio.wait_for(session.run_voice_check(), timeout=15)
        except Exception:
            logger.exception("Voice Stage voice check failed guild=%s", self.guild_id)
            await interaction.followup.send(
                "Voice check failed. Try again shortly.",
                ephemeral=True,
            )
            return
        await interaction.followup.send(
            "🔊 Voice check sent - listen for Meyaya in the channel.",
            ephemeral=True,
        )

    @discord.ui.button(label="Switch Voice", emoji="🎛️", style=discord.ButtonStyle.secondary, row=0)
    async def switch_voice(
        self, interaction: discord.Interaction, _: discord.ui.Button[Any]
    ) -> None:
        session = self._current_active_session()
        if session is None:
            await self.mark_ended(reason="This voice session is no longer active.")
            await interaction.response.send_message(
                "This voice session has already ended. Run `/join` to start a new one.",
                ephemeral=True,
            )
            return
        if not self.cog._is_manager(interaction.user):
            await interaction.response.send_message(
                "Only a server manager can switch Meyaya's studio voice.",
                ephemeral=True,
            )
            return

        async def _after_voice_change() -> None:
            replacement = self.cog.active_session(self.guild_id)
            if replacement is not None:
                await self.refresh_live(replacement)

        picker = VoicePicker(
            self.cog,
            interaction.user.id,
            self.guild_id,
            on_changed=_after_voice_change,
        )
        await interaction.response.send_message(
            f"Current voice: **{self.cog._voice_for_guild(self.guild_id)}**\n"
            "Choose from 30 studio voices below. Meyaya will reconnect in the same channel and keep your mic setting.",
            view=picker,
            ephemeral=True,
        )
        with suppress(discord.HTTPException):
            picker.message = await interaction.original_response()

    @discord.ui.button(label="Leave", emoji="🌙", style=discord.ButtonStyle.danger, row=0)
    async def leave(
        self, interaction: discord.Interaction, _: discord.ui.Button[Any]
    ) -> None:
        session = await self._require_session_control(interaction)
        if session is None:
            return
        await interaction.response.defer()
        async with self._action_lock:
            async with self.cog._lifecycle_lock(self.guild_id):
                current = self.cog._sessions.get(self.guild_id)
                if current is not None and current.is_active:
                    await current.close(reason=f"leave button clicked by user {interaction.user.id}")
                if self.cog._sessions.get(self.guild_id) is current:
                    self.cog._sessions.pop(self.guild_id, None)
                self.cog._empty_since.pop(self.guild_id, None)
                if self.cog._stage_views.get(self.guild_id) is self:
                    self.cog._stage_views.pop(self.guild_id, None)
            await self.mark_ended(reason=f"Disconnected by {interaction.user.display_name}.")

    async def on_timeout(self) -> None:
        if self._ended:
            return
        self._disable_all()
        if self.message is not None:
            with suppress(discord.HTTPException):
                await self.message.edit(view=self)
