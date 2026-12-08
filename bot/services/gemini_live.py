"""Gemini Live API session wrapper for native audio streaming."""

from __future__ import annotations

import asyncio
import logging
import queue
import time
from collections.abc import Awaitable, Callable, Sequence
from typing import Any

from bot.logging.telemetry import event

logger = logging.getLogger(__name__)
SEND_TIMEOUT_SECONDS = 10

genai: Any = None
types: Any = None


def _load_sdk() -> None:
    """Keep the voice-only SDK out of the text bot's startup footprint."""
    global genai, types
    if genai is not None and types is not None:
        return
    try:
        from google import genai as sdk
        from google.genai import types as sdk_types
    except ImportError as exc:
        raise RuntimeError(
            "google-genai SDK is not installed. Install dependency `google-genai` to use voice chat."
        ) from exc
    genai, types = sdk, sdk_types


AudioCallback = Callable[[bytes], Awaitable[None]]
InterruptCallback = Callable[[], Awaitable[None]]
InputSentCallback = Callable[[int], Awaitable[None]]
ReconnectCallback = Callable[[], Awaitable[None]]
TranscriptionCallback = Callable[[str, str], None]
_QUEUE_EMPTY = object()


class GeminiLiveSession:
    """Persistent, self-healing Gemini Live audio connection."""

    def __init__(
        self,
        *,
        api_key: str,
        model: str,
        voice_name: str,
        system_instruction: str,
        on_output_audio: AudioCallback,
        on_interrupted: InterruptCallback,
        on_input_audio_sent: InputSentCallback,
        on_reconnected: ReconnectCallback,
        guild_id: int | None = None,
        channel_id: int | None = None,
        key_pool: Any = None,
        on_transcription: TranscriptionCallback | None = None,
        fallback_model: str | None = None,
        fallback_models: Sequence[str] = (),
    ) -> None:
        self.api_key = api_key
        self.key_pool: Any = key_pool
        self._key_index: int | None = None
        self.model = model
        ordered_fallbacks: list[str] = []
        for candidate in (*fallback_models, fallback_model or ""):
            cleaned = str(candidate).strip()
            if cleaned and cleaned != model and cleaned not in ordered_fallbacks:
                ordered_fallbacks.append(cleaned)
        self.fallback_models: tuple[str, ...] = tuple(ordered_fallbacks)
        self.fallback_model = self.fallback_models[0] if self.fallback_models else None
        self.guild_id = guild_id
        self.channel_id = channel_id
        self.voice_name = voice_name
        self.system_instruction = system_instruction
        self.on_output_audio = on_output_audio
        self.on_interrupted = on_interrupted
        self.on_input_audio_sent = on_input_audio_sent
        self.on_reconnected = on_reconnected
        self.on_transcription = on_transcription

        self._client: Any = None
        self._conn_cm: Any = None
        self._session: Any = None
        self._running = False
        self._loop: asyncio.AbstractEventLoop | None = None
        self._receiver_task: asyncio.Task[None] | None = None
        self._sender_task: asyncio.Task[None] | None = None

        # Discord invokes the sink on its audio thread. A standard Queue is the
        # thread-safe boundary; an Event wakes the async sender without creating
        # a thread-pool job for every 20 ms audio frame.
        # ``None`` is an ordered audio-stream-end marker.
        self._input_audio_q: queue.Queue[bytes | None] = queue.Queue(maxsize=256)
        self._input_available = asyncio.Event()
        self._connected = asyncio.Event()
        self._reconnect_lock = asyncio.Lock()
        self._send_lock = asyncio.Lock()

        self._input_chunk_count = 0
        self._received_output_audio = False
        self._output_chunk_count = 0

    def _config(self) -> dict[str, Any]:
        config: dict[str, Any] = {
            "response_modalities": ["AUDIO"],
            "system_instruction": {"parts": [{"text": self.system_instruction}]},
            "speech_config": {
                "voice_config": {"prebuilt_voice_config": {"voice_name": self.voice_name}}
            },
            "realtime_input_config": {
                "automatic_activity_detection": {
                    "disabled": False,
                    "prefix_padding_ms": 80,
                    "silence_duration_ms": 550,
                }
            },
        }
        if self.on_transcription is not None:
            config["input_audio_transcription"] = {}
            config["output_audio_transcription"] = {}
        return config

    def _metric(self, name: str, **fields: Any) -> None:
        event(
            name,
            feature="voice",
            provider="gemini",
            model=self.model,
            guild_id=self.guild_id,
            channel_id=self.channel_id,
            **fields,
        )

    async def start(self) -> None:
        if self._running:
            return
        if not self.api_key and not (self.key_pool and self.key_pool.slots):
            raise RuntimeError("GEMINI_API_KEY is not configured")
        if genai is None or types is None:
            await asyncio.to_thread(_load_sdk)

        self._loop = asyncio.get_running_loop()
        self._running = True
        try:
            await self._open_with_keys()
        except BaseException:
            self._running = False
            await self._close_client()
            self._loop = None
            raise

        self._receiver_task = asyncio.create_task(
            self._receiver_loop(), name="gemini-live-receiver"
        )
        self._sender_task = asyncio.create_task(self._sender_loop(), name="gemini-live-sender")

    def _release_key(self) -> None:
        if self._key_index is not None and self.key_pool is not None:
            self.key_pool.release(self._key_index)
            self._key_index = None

    async def _open_with_keys(self) -> None:
        if self.key_pool is None or len(self.key_pool.slots) <= 1:
            if self._client is None:
                key = self.key_pool.slots[0].value if self.key_pool and self.key_pool.slots else self.api_key
                self._client = genai.Client(api_key=key)
            await self._open_connection()
            return
        tried: set[int] = set()
        while len(tried) < len(self.key_pool.slots):
            index = self.key_pool.acquire([i for i in range(len(self.key_pool.slots)) if i not in tried])
            if index is None:
                raise RuntimeError('Gemini credentials are temporarily unavailable')
            self._key_index = index
            tried.add(index)
            try:
                self._client = genai.Client(api_key=self.key_pool.slots[index].value)
                await self._open_connection()
                self.key_pool.success(index)
                return
            except asyncio.CancelledError:
                await self._close_client()
                raise
            except Exception as error:
                code = (getattr(error, 'code', None) or getattr(error, 'status_code', None)
                        or getattr(getattr(error, 'response', None), 'status_code', None))
                if code in {401, 403}:
                    self.key_pool.block(index)
                await self._close_connection()
                await self._close_client()
                if len(tried) == len(self.key_pool.slots):
                    raise

    async def _open_connection(self) -> None:
        assert self._client is not None
        candidates = [self.model]
        for fallback in (*self.fallback_models, self.fallback_model or ""):
            if fallback and fallback not in candidates:
                candidates.append(fallback)
        last_exc: Exception | None = None
        for idx, candidate in enumerate(candidates):
            logger.info(
                "Opening Gemini Live session model=%s voice=%s",
                candidate,
                self.voice_name,
            )
            conn_cm = self._client.aio.live.connect(model=candidate, config=self._config())
            started = time.perf_counter()
            try:
                async with asyncio.timeout(20):
                    session = await conn_cm.__aenter__()
            except Exception as exc:
                last_exc = exc
                self._metric(
                    "voice_connect",
                    status="error",
                    fallback_reason=type(exc).__name__,
                    latency_ms=round((time.perf_counter() - started) * 1000, 2),
                )
                code = (
                    getattr(exc, "code", None)
                    or getattr(exc, "status_code", None)
                    or getattr(getattr(exc, "response", None), "status_code", None)
                )
                if code in {401, 403} or idx == len(candidates) - 1:
                    raise
                logger.warning(
                    "Primary Gemini Live model=%s failed (%s); falling back to %s",
                    candidate,
                    type(exc).__name__,
                    candidates[idx + 1],
                )
                continue
            self.model = candidate
            self._metric(
                "voice_connect",
                status="success",
                fallback_reason=None,
                latency_ms=round((time.perf_counter() - started) * 1000, 2),
            )
            self._conn_cm = conn_cm
            self._session = session
            self._connected.set()
            logger.info("[GEMINI] session connected; setup complete")
            return
        if last_exc is not None:
            raise last_exc

    async def _close_connection(self) -> None:
        self._connected.clear()
        conn_cm = self._conn_cm
        self._conn_cm = None
        self._session = None
        if conn_cm is not None:
            try:
                async with asyncio.timeout(5):
                    await conn_cm.__aexit__(None, None, None)
            except asyncio.CancelledError:
                raise
            except Exception:
                # A failed socket commonly raises again while its context exits.
                logger.debug("Error closing failed Gemini socket", exc_info=True)

    async def _close_client(self) -> None:
        client, self._client = self._client, None
        if client is None:
            self._release_key()
            return
        try:
            async with asyncio.timeout(5):
                await client.aio.aclose()
        except Exception:
            logger.debug("Error closing Gemini async client", exc_info=True)
        finally:
            try:
                await asyncio.to_thread(client.close)
            except Exception:
                logger.debug("Error closing Gemini sync client", exc_info=True)
            finally:
                self._release_key()

    async def stop(self) -> None:
        if not self._running:
            return
        self._running = False
        self._connected.set()
        self._input_available.set()

        for task in (self._sender_task, self._receiver_task):
            if task is not None:
                task.cancel()
        for task in (self._sender_task, self._receiver_task):
            if task is not None:
                try:
                    await task
                except asyncio.CancelledError:
                    pass
                except Exception:
                    logger.exception("Gemini task shutdown error")

        self._sender_task = None
        self._receiver_task = None
        try:
            await self._close_connection()
        finally:
            await self._close_client()
            self._loop = None
        logger.info("Gemini Live session closed")

    def _wake_sender(self) -> None:
        loop = self._loop
        if loop is not None and not loop.is_closed():
            loop.call_soon_threadsafe(self._input_available.set)

    def enqueue_audio_from_thread(self, pcm_16k_mono_s16le: bytes) -> None:
        """Accept one normalized PCM frame from Discord's receive thread."""

        if not self._running or not pcm_16k_mono_s16le:
            return
        try:
            self._input_audio_q.put_nowait(pcm_16k_mono_s16le)
        except queue.Full:
            # Prefer current speech over audio that is already several seconds old.
            try:
                self._input_audio_q.get_nowait()
            except queue.Empty:
                pass
            try:
                self._input_audio_q.put_nowait(pcm_16k_mono_s16le)
            except queue.Full:
                return
        self._wake_sender()

    async def signal_audio_end(self) -> None:
        """Queue an end marker after all previously queued PCM frames."""

        if not self._running:
            return
        try:
            self._input_audio_q.put_nowait(None)
        except queue.Full:
            try:
                self._input_audio_q.get_nowait()
                self._input_audio_q.put_nowait(None)
            except queue.Empty:
                return
        logger.info("[GEMINI] audio_stream_end queued after pending PCM")
        self._input_available.set()

    async def send_text(self, text: str) -> None:
        """Send a short realtime text prompt, used for voice output checks."""

        if not self._running:
            raise RuntimeError("Gemini Live session is not running")
        logger.info("Sending text to live voice session")
        await self._send_with_recovery(text=text)

    def _next_queued_input(self) -> bytes | None | object:
        try:
            return self._input_audio_q.get_nowait()
        except queue.Empty:
            return _QUEUE_EMPTY

    def clear_input_audio(self) -> None:
        while True:
            try:
                self._input_audio_q.get_nowait()
            except queue.Empty:
                return

    async def _sender_loop(self) -> None:
        while self._running:
            chunk = self._next_queued_input()
            if chunk is _QUEUE_EMPTY:
                # Clear then re-check to close the race with a producer setting
                # the event immediately before this coroutine clears it.
                self._input_available.clear()
                chunk = self._next_queued_input()
                if chunk is _QUEUE_EMPTY:
                    await self._input_available.wait()
                    continue

            try:
                if chunk is None:
                    logger.info(
                        "[GEMINI] sending audio_stream_end after %s input chunks",
                        self._input_chunk_count,
                    )
                    await self._send_with_recovery(audio_stream_end=True)
                    continue

                assert isinstance(chunk, bytes)
                self._input_chunk_count += 1
                if self._input_chunk_count == 1:
                    logger.info("[GEMINI] first input audio chunk sent bytes=%s", len(chunk))
                elif self._input_chunk_count % 500 == 0:
                    logger.debug(
                        "[GEMINI] input chunk #%s sent bytes=%s",
                        self._input_chunk_count,
                        len(chunk),
                    )
                await self._send_with_recovery(
                    audio=types.Blob(data=chunk, mime_type="audio/pcm;rate=16000")
                )
                await self.on_input_audio_sent(len(chunk))
            except asyncio.CancelledError:
                raise
            except Exception:
                if self._running:
                    logger.exception("Gemini audio sender stopped unexpectedly")
                return

    async def _wait_for_session(self) -> Any:
        while self._running:
            await self._connected.wait()
            if self._session is not None:
                return self._session
            self._connected.clear()
        raise asyncio.CancelledError

    async def _send_with_recovery(self, **payload: Any) -> None:
        logged_failure = False
        while self._running:
            session = await self._wait_for_session()
            try:
                async with self._send_lock:
                    # The receiver may have replaced the socket while we waited.
                    if session is not self._session:
                        continue
                    async with asyncio.timeout(SEND_TIMEOUT_SECONDS):
                        await session.send_realtime_input(**payload)
                return
            except asyncio.CancelledError:
                raise
            except Exception as exc:
                if not logged_failure:
                    logger.warning(
                        "[GEMINI] send failed (%s); reconnecting Live session",
                        type(exc).__name__,
                    )
                    logged_failure = True
                await self._reconnect(session, "send failure")
        raise asyncio.CancelledError

    async def _reconnect(self, failed_session: Any, reason: str) -> None:
        self._metric("voice_reconnect", fallback_reason=reason)
        async with self._reconnect_lock:
            if not self._running:
                return
            # Another task already recovered this exact failure.
            if self._session is not None and self._session is not failed_session:
                return

            logger.warning("[GEMINI] connection lost: %s", reason)
            self.clear_input_audio()
            await self._close_connection()
            if self.key_pool is not None and len(self.key_pool.slots) > 1:
                await self._close_client()

            max_attempts = 5
            attempt = 0
            while self._running and attempt < max_attempts:
                attempt += 1
                try:
                    await self._open_with_keys()
                    logger.info("[GEMINI] reconnected successfully on attempt %s", attempt)
                    await self.on_reconnected()
                    return
                except asyncio.CancelledError:
                    raise
                except Exception as exc:
                    # The reconnect callback may fail after a socket opened.
                    # Close that socket before replacing its client/key lease.
                    if self._session is not None:
                        await self._close_connection()
                        if self.key_pool is not None and len(self.key_pool.slots) > 1:
                            await self._close_client()
                    delay = min(2 ** min(attempt - 1, 4), 15)
                    logger.warning(
                        "[GEMINI] reconnect attempt %s/%s failed (%s); retrying in %ss",
                        attempt,
                        max_attempts,
                        type(exc).__name__,
                        delay,
                    )
                    if attempt < max_attempts:
                        await asyncio.sleep(delay)
            if self._running:
                logger.error("[GEMINI] reconnect exhausted after %s attempts; stopping session", max_attempts)
                self._running = False
                await self._close_connection()

    async def _receiver_loop(self) -> None:
        while self._running:
            session = await self._wait_for_session()
            try:
                received = False
                async for event in session.receive():
                    received = True
                    if not self._running or session is not self._session:
                        break
                    await self._process_event(event)
                # The Google SDK ends each ``receive()`` iterator when one model
                # turn completes. The underlying Live socket remains open, so
                # loop back and receive the next turn on the same session.
                if not received and self._running and session is self._session:
                    # A closed stream may end cleanly rather than raise. Avoid
                    # a tight loop that starves Discord playback and all chat.
                    await self._reconnect(session, "empty receive stream")
            except asyncio.CancelledError:
                raise
            except Exception as exc:
                if self._running:
                    logger.warning("[GEMINI] receiver disconnected (%s); reconnecting", type(exc).__name__)
                    await self._reconnect(session, "receive failure")

    async def _process_event(self, event: Any) -> None:
        try:
            usage = getattr(event, "usage_metadata", None)
            if usage is not None:
                self._metric(
                    "voice_usage",
                    input_tokens=getattr(usage, "prompt_token_count", None),
                    output_tokens=getattr(usage, "response_token_count", None),
                    total_tokens=getattr(usage, "total_token_count", None),
                )
            server = getattr(event, "server_content", None)
            if server is None:
                return

            if getattr(server, "interrupted", False):
                await self.on_interrupted()

            if self.on_transcription is not None:
                # Transcription-only events need not contain a model audio turn.
                # This callback only updates bounded RAM; no I/O on the audio path.
                try:
                    for role, field in (("user", "input_transcription"), ("assistant", "output_transcription")):
                        if role == 'assistant' and getattr(server, 'interrupted', False):
                            continue
                        text = getattr(getattr(server, field, None), "text", None)
                        if isinstance(text, str) and text:
                            self.on_transcription(role, text)
                    if getattr(server, "turn_complete", False):
                        self.on_transcription("boundary", "")
                except Exception as error:
                    logger.warning("Voice summary capture unavailable error=%s", type(error).__name__)

            model_turn = getattr(server, "model_turn", None)
            if model_turn is None:
                return

            parts = getattr(model_turn, "parts", []) or []
            for part in parts:
                inline = getattr(part, "inline_data", None)
                if inline is None or not getattr(inline, "data", None):
                    continue
                self._output_chunk_count += 1
                if not self._received_output_audio:
                    self._received_output_audio = True
                    logger.info("[GEMINI] first output audio chunk received")
                if self._output_chunk_count % 100 == 0:
                    logger.debug(
                        "[GEMINI] output audio chunk #%s received bytes=%s",
                        self._output_chunk_count,
                        len(inline.data),
                    )
                await self.on_output_audio(inline.data)
        except asyncio.CancelledError:
            raise
        except Exception:
            logger.exception("Error while processing Gemini Live event")
