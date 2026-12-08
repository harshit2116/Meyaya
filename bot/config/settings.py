"""Application settings loaded from environment variables."""

from __future__ import annotations

from functools import lru_cache
from typing import Annotated

from pydantic import AliasChoices, Field, field_validator, model_validator
from pydantic_settings import BaseSettings, NoDecode, SettingsConfigDict

from bot.data.voices import canonical_voice_name


class Settings(BaseSettings):
    """Strongly typed runtime settings for the bot."""

    model_config = SettingsConfigDict(env_file=".env", env_file_encoding="utf-8", extra="ignore")

    discord_token: str = Field(alias="DISCORD_TOKEN")
    discord_message_cache_size: int = Field(default=100, ge=1, le=1000, alias="DISCORD_MESSAGE_CACHE_SIZE")
    discord_chunk_on_startup: bool = Field(default=True, alias="DISCORD_CHUNK_ON_STARTUP")
    presence_stream_url: str = Field(default="", alias="PRESENCE_STREAM_URL")
    database_url: str = Field(alias="DATABASE_URL")
    redis_url: str = Field(alias="REDIS_URL")
    redis_required: bool = Field(default=False, alias="REDIS_REQUIRED")
    redis_tls_verify: bool = Field(default=True, alias="REDIS_TLS_VERIFY")
    quota_exempt_guild_id: int = Field(default=1479860234183905443, alias="QUOTA_EXEMPT_GUILD_ID")
    topgg_enabled: bool = Field(default=False, alias="TOPGG_ENABLED")
    topgg_auto_detect_enabled: bool = Field(default=True, alias="TOPGG_AUTO_DETECT_ENABLED")
    topgg_poll_interval_seconds: int = Field(default=60, ge=60, le=3600, alias="TOPGG_POLL_INTERVAL_SECONDS")
    topgg_api_token: str = Field(default="", alias="TOPGG_API_TOKEN", repr=False)
    topgg_project_id: str = Field(default="891928922138710016", pattern=r"^[1-9][0-9]{0,18}$", alias="TOPGG_PROJECT_ID")

    @model_validator(mode="after")
    def validate_topgg(self) -> Settings:
        if self.topgg_enabled and not self.topgg_api_token.strip():
            raise ValueError("TOPGG_ENABLED requires a Top.gg v1 API token with read access")
        return self

    dashboard_enabled: bool = Field(default=False, alias="DASHBOARD_ENABLED")
    dashboard_host: str = Field(default="127.0.0.1", alias="DASHBOARD_HOST")
    dashboard_port: int = Field(default=8080, ge=1, le=65535, alias="DASHBOARD_PORT")
    dashboard_public_url: str = Field(default="", alias="DASHBOARD_PUBLIC_URL")
    dashboard_trusted_proxies: str = Field(default="", alias="DASHBOARD_TRUSTED_PROXIES")
    dashboard_token: str = Field(default="", alias="DASHBOARD_TOKEN")
    dashboard_api_token: str = Field(default="", alias="DASHBOARD_API_TOKEN")
    dashboard_edit_token: str = Field(default="", alias="DASHBOARD_EDIT_TOKEN")
    dashboard_remote_edit_token: str = Field(default="", alias="DASHBOARD_REMOTE_EDIT_TOKEN")
    dashboard_remote_url: str = Field(default="", alias="DASHBOARD_REMOTE_URL")
    dashboard_ssh_host: str = Field(default="", alias="DASHBOARD_SSH_HOST")
    dashboard_ssh_key: str = Field(default="", alias="DASHBOARD_SSH_KEY")
    dashboard_ssm_instance: str = Field(default="", alias="DASHBOARD_SSM_INSTANCE")
    dashboard_aws_profile: str = Field(default="", alias="DASHBOARD_AWS_PROFILE")
    dashboard_aws_region: str = Field(default="ap-southeast-2", alias="DASHBOARD_AWS_REGION")
    dashboard_ssm_plugin: str = Field(default="", alias="DASHBOARD_SSM_PLUGIN")
    klipy_api_key: str = Field(default="", alias="KLIPY_API_KEY")
    klipy_rating: str = Field(default="g", alias="KLIPY_RATING")
    gemini_api_key: str = Field(default="", alias="GEMINI_API_KEY", repr=False)
    gemini_api_key_2: str = Field(default="", alias="GEMINI_API_KEY_2", repr=False,
        validation_alias=AliasChoices("GEMINI_API_KEY_2", "GEMINI_API_KEY2", "GEMINI_SECONDARY_API_KEY"))
    gemini_secondary_quota_namespace: str = Field(default="", max_length=80,
        alias="GEMINI_SECONDARY_QUOTA_NAMESPACE")

    @property
    def gemini_keys(self) -> tuple[str, ...]:
        return tuple(dict.fromkeys(key.strip() for key in
                     (self.gemini_api_key, self.gemini_api_key_2) if key.strip()))
    llm_provider: str = Field(default="gemini", alias="LLM_PROVIDER")
    ai_enabled: bool = Field(default=True, alias="AI_ENABLED")
    ai_max_concurrent: int = Field(default=2, ge=1, le=10, alias="AI_MAX_CONCURRENT")
    ai_queue_size: int = Field(default=4, ge=0, le=20, alias="AI_QUEUE_SIZE")
    ai_queue_wait_seconds: float = Field(default=6, ge=0, le=15, alias="AI_QUEUE_WAIT_SECONDS")
    gemini_quota_namespace: str = Field(default="meyaya", min_length=1, max_length=80, alias="GEMINI_QUOTA_NAMESPACE")
    gemini_pacing_wait_seconds: float = Field(default=6, ge=0, le=15, alias="GEMINI_PACING_WAIT_SECONDS")
    # Conservative project-specific defaults from the owner's observed limits.
    # Override with the actual limits shown in AI Studio, especially on paid tiers.
    gemini_model_limits: dict[str, dict[str, int]] = Field(default_factory=lambda: {
        "gemini-3.5-flash-lite": {"rpm": 15, "rpd": 500},
        "gemini-3.1-flash-lite": {"rpm": 15, "rpd": 500},
        "gemini-3.8-flash": {"rpm": 5, "rpd": 20},
        "gemini-3.6-flash": {"rpm": 5, "rpd": 20},
        "gemini-4-hydrogen": {"rpm": 5, "rpd": 20},
        "gemini-3-flash-preview": {"rpm": 5, "rpd": 20},
        "gemini-3.5-flash": {"rpm": 5, "rpd": 20},
        "gemini-2.5-flash": {"rpm": 5, "rpd": 20},
        "gemini-2.5-flash-lite": {"rpm": 10, "rpd": 20},
        "gemma-4-26b-a4b-it": {"rpm": 30, "rpd": 14400},
        "gemma-4-31b-it": {"rpm": 30, "rpd": 14400},
        "gemini-decision-1": {"rpm": 200, "rpd": 10000},
        "gemini-embedding-2": {"rpm": 100, "rpd": 1000},
        "gemini-embedding-001": {"rpm": 100, "rpd": 1000},
        "gemini-3.8-flash-tts": {"rpm": 3, "rpd": 10},
        "gemini-3.8-flash-lite-tts": {"rpm": 3, "rpd": 10},
        "gemini-3.1-flash-tts-preview": {"rpm": 3, "rpd": 10},
        "gemini-2.5-flash-preview-tts": {"rpm": 3, "rpd": 10},
    }, alias="GEMINI_MODEL_LIMITS")
    ai_user_cooldown_seconds: int = Field(default=5, ge=0, le=300, alias="AI_USER_COOLDOWN_SECONDS")
    chat_batch_delay_seconds: float = Field(default=0.75, ge=0, le=2, alias="CHAT_BATCH_DELAY_SECONDS")
    chat_batch_max_wait_seconds: float = Field(default=2, ge=0, le=5, alias="CHAT_BATCH_MAX_WAIT_SECONDS")
    ai_max_input_chars: int = Field(default=32000, ge=1000, le=100000, alias="AI_MAX_INPUT_CHARS")
    ai_max_output_tokens: int = Field(default=2048, ge=100, le=8192, alias="AI_MAX_OUTPUT_TOKENS")
    voice_max_sessions: int = Field(default=1, ge=1, le=5, alias="VOICE_MAX_SESSIONS")
    voice_session_minutes: int = Field(default=10, ge=1, le=60, alias="VOICE_SESSION_MINUTES")
    voice_summaries_enabled: bool = Field(default=True, alias="VOICE_SUMMARIES_ENABLED")
    gemini_fallback_model: str = Field(default="gemini-3.1-flash-lite", alias="GEMINI_FALLBACK_MODEL")
    fallback_llm_api_key: str = Field(default="", alias="FALLBACK_LLM_API_KEY")
    fallback_llm_base_url: str = Field(
        default="https://api.groq.com/openai/v1", alias="FALLBACK_LLM_BASE_URL"
    )
    fallback_llm_model: str = Field(
        default="qwen/qwen3.8-27b", alias="FALLBACK_LLM_MODEL"
    )
    fallback_llm_fallback_models: Annotated[list[str], NoDecode] = Field(
        default_factory=lambda: ["openai/gpt-oss-20b"],
        alias="FALLBACK_LLM_FALLBACK_MODELS",
    )
    gemini_model: str = Field(default="gemini-3.5-flash-lite", alias="GEMINI_MODEL")
    gemini_fast_model: str = Field(default="gemini-3.1-flash-lite", alias="GEMINI_FAST_MODEL")
    gemini_light_model: str = Field(default="gemma-4-31b-it", alias="GEMINI_LIGHT_MODEL")
    gemini_light_fallback_models: Annotated[list[str], NoDecode] = Field(
        default_factory=lambda: ["gemma-4-26b-a4b-it"],
        alias="GEMINI_LIGHT_FALLBACK_MODELS",
    )
    gemini_reasoning_model: str = Field(default="gemini-4-hydrogen", alias="GEMINI_REASONING_MODEL")
    gemini_reasoning_fallback_models: Annotated[list[str], NoDecode] = Field(
        default_factory=lambda: [
            "gemini-3.8-flash",
            "gemini-3.6-flash",
            "gemini-3-flash-preview",
            "gemini-3.5-flash-lite",
            "gemini-3.1-flash-lite",
        ],
        alias="GEMINI_REASONING_FALLBACK_MODELS",
    )
    gemini_grounded_model: str = Field(
        default="gemini-2.5-flash-lite", alias="GEMINI_GROUNDED_MODEL"
    )
    gemini_grounded_fallback_models: Annotated[list[str], NoDecode] = Field(
        default_factory=lambda: [
            "gemini-3.8-flash",
            "gemini-3.6-flash",
            "gemini-4-hydrogen",
        ],
        alias="GEMINI_GROUNDED_FALLBACK_MODELS",
    )
    gemini_live_model: str = Field(
        default="gemini-4-live", alias="GEMINI_LIVE_MODEL"
    )
    gemini_live_fallback_model: str = Field(
        default="gemini-3.8-live", alias="GEMINI_LIVE_FALLBACK_MODEL"
    )
    gemini_live_fallback_models: Annotated[list[str], NoDecode] = Field(
        default_factory=lambda: [
            "gemini-3.8-live",
            "gemini-2.5-flash-native-audio-latest",
        ],
        alias="GEMINI_LIVE_FALLBACK_MODELS",
    )
    gemini_embedding_model: str = Field(
        default="gemini-embedding-2", alias="GEMINI_EMBEDDING_MODEL"
    )
    gemini_embedding_fallback_model: str = Field(
        default="gemini-embedding-001", alias="GEMINI_EMBEDDING_FALLBACK_MODEL"
    )
    gemini_decision_model: str = Field(
        default="gemini-decision-1", alias="GEMINI_DECISION_MODEL"
    )
    gemini_tts_model: str = Field(
        default="gemini-3.8-flash-tts", alias="GEMINI_TTS_MODEL"
    )
    gemini_tts_fallback_models: Annotated[list[str], NoDecode] = Field(
        default_factory=lambda: [
            "gemini-3.8-flash-lite-tts",
            "gemini-3.1-flash-tts-preview",
            "gemini-2.5-flash-preview-tts",
        ],
        alias="GEMINI_TTS_FALLBACK_MODELS",
    )
    gemini_voice: str = Field(default="Leda", alias="GEMINI_VOICE")
    ffmpeg_executable: str = Field(default="ffmpeg", alias="FFMPEG_EXECUTABLE")
    disco_audio_path: str = Field(
        default="bot/assets/disco/track.m4a", alias="DISCO_AUDIO_PATH"
    )
    solosamba_video_path: str = Field(
        default="bot/assets/solosamba/base.mp4", alias="SOLOSAMBA_VIDEO_PATH"
    )
    jungkook_roleplay_avatar_url: str = Field(default="", alias="JUNGKOOK_ROLEPLAY_AVATAR_URL")
    alya_roleplay_avatar_url: str = Field(default="", alias="ALYA_ROLEPLAY_AVATAR_URL")
    gemini_live_system_instruction: str = Field(
        default=(
            "You are Meyaya in a Discord voice chat. Speak naturally and keep replies concise. "
            "Avoid markdown, avoid reading URLs unless asked, avoid filler, and never narrate internal reasoning. "
            "Be playful and friendly, with lively humor that varies naturally."
        ),
        alias="GEMINI_LIVE_SYSTEM_INSTRUCTION",
    )
    log_level: str = Field(default="INFO", alias="LOG_LEVEL")
    guild_id: int | None = Field(default=None, alias="GUILD_ID")
    court_channel_id: int | None = Field(default=None, alias="COURT_CHANNEL_ID")
    monitor_channel_ids: list[int] = Field(default_factory=list, alias="MONITOR_CHANNEL_IDS")

    @field_validator("guild_id", "court_channel_id", mode="before")
    @classmethod
    def parse_blank_guild_id(cls, value: object) -> int | None:
        """Treat an empty GUILD_ID as unset."""

        if value in {None, ""}:
            return None
        if isinstance(value, (int, str)):
            return int(value)
        raise ValueError("GUILD_ID and COURT_CHANNEL_ID must be integers")

    @field_validator("gemini_model_limits")
    @classmethod
    def validate_model_limits(cls, value: dict[str, dict[str, int]]) -> dict[str, dict[str, int]]:
        if len(value) > 30:
            raise ValueError("GEMINI_MODEL_LIMITS supports at most 30 models")
        for model, limits in value.items():
            if not model or len(model) > 120 or set(limits) != {"rpm", "rpd"}:
                raise ValueError("Each model needs rpm and rpd limits")
            if not 1 <= limits['rpm'] <= 10000 or not 0 <= limits['rpd'] <= 10000000:
                raise ValueError("rpm must be positive; rpd=0 disables the local daily cap")
        return value

    @field_validator(
        "gemini_light_fallback_models",
        "gemini_reasoning_fallback_models",
        "gemini_grounded_fallback_models",
        "gemini_live_fallback_models",
        "gemini_tts_fallback_models",
        "fallback_llm_fallback_models",
        mode="before",
    )
    @classmethod
    def parse_model_list(cls, value: object) -> list[str]:
        """Allow comma-separated or JSON lists of model names in .env files."""

        if value is None:
            return []
        if isinstance(value, str):
            stripped = value.strip()
            if not stripped:
                return []
            if stripped.startswith("["):
                import json

                parsed = json.loads(stripped)
                if isinstance(parsed, list):
                    return [str(item).strip() for item in parsed if str(item).strip()]
            return [part.strip() for part in stripped.split(",") if part.strip()]
        if isinstance(value, list):
            return [str(item).strip() for item in value if str(item).strip()]
        raise ValueError("Model fallback list must be a list or comma-separated string")

    @field_validator("monitor_channel_ids", mode="before")
    @classmethod
    def parse_monitor_channel_ids(cls, value: object) -> list[int]:
        """Allow comma-separated MONITOR_CHANNEL_IDS in .env files."""

        if value is None:
            return []
        if isinstance(value, str) and value.strip() == "":
            return []
        if isinstance(value, list):
            return [int(v) for v in value]
        if isinstance(value, str):
            return [int(part.strip()) for part in value.split(",") if part.strip()]
        raise ValueError("MONITOR_CHANNEL_IDS must be a list or comma-separated string")

    @field_validator("gemini_voice")
    @classmethod
    def validate_gemini_voice(cls, value: str) -> str:
        """Reject unsupported voice names before opening a Live session."""

        canonical = canonical_voice_name(value)
        if canonical is None:
            raise ValueError("GEMINI_VOICE must be a supported Gemini prebuilt voice")
        return canonical


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    """Return a cached settings object."""

    return Settings()  # type: ignore[call-arg]
