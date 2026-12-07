"""Lightweight OpenAI-compatible ultimate fallback LLM provider (Groq, OpenRouter, etc.)."""

from __future__ import annotations

import logging
import time
from typing import Any
from urllib.parse import urlparse
from uuid import uuid4

import aiohttp

from bot.logging.telemetry import event
from bot.services.gemini import GeminiAvailability
from bot.services.llm import ChatMessage, LLMProvider

logger = logging.getLogger(__name__)


def _provider_label(base_url: str) -> str:
    host = (urlparse(base_url).hostname or "").casefold()
    if "groq.com" in host:
        return "groq"
    if "openrouter.ai" in host:
        return "openrouter"
    if "cloudflare.com" in host:
        return "cloudflare"
    return "openai_compat"


class OpenAICompatibleService(LLMProvider):
    """OpenAI /chat/completions provider used strictly as a last-resort fallback."""

    _supports_response_mime_type = True
    _supports_images = False

    def __init__(
        self,
        api_key: str,
        base_url: str,
        model: str,
        http_session: aiohttp.ClientSession,
        *,
        availability: GeminiAvailability | None = None,
    ) -> None:
        self._api_key = api_key.strip()
        self._base_url = base_url.strip().rstrip("/")
        self.model = model.strip()
        self.provider_name = _provider_label(self._base_url)
        self._http = http_session
        self.availability = availability or GeminiAvailability()

    @property
    def configured(self) -> bool:
        return bool(self._api_key and self._base_url and self.model)

    async def generate_text(
        self,
        system_instruction: str,
        user_message: str,
        history: list[ChatMessage] | None = None,
        *,
        max_output_tokens: int | None = None,
        timeout_seconds: float | None = None,
        response_mime_type: str | None = None,
    ) -> str | None:
        if not self.configured:
            return None
        now = time.monotonic()
        if self.availability.retry_at > now:
            return None

        messages: list[dict[str, str]] = []
        if system_instruction.strip():
            messages.append({"role": "system", "content": system_instruction})
        for turn in history or ():
            role = turn.get("role")
            content = turn.get("content", "")
            if role in ("user", "assistant") and content:
                messages.append({"role": role, "content": content})
        messages.append({"role": "user", "content": user_message})

        is_json = response_mime_type == "application/json"
        payload: dict[str, Any] = {
            "model": self.model,
            "messages": messages,
            "max_tokens": max_output_tokens or 1024,
            "temperature": 0.2 if is_json else 0.85,
        }
        if is_json:
            payload["response_format"] = {"type": "json_object"}

        request_id = uuid4().hex
        started = time.perf_counter()
        url = f"{self._base_url}/chat/completions"
        headers = {
            "Authorization": f"Bearer {self._api_key}",
            "Content-Type": "application/json",
        }
        timeout = aiohttp.ClientTimeout(total=timeout_seconds or 12.0)

        try:
            async with self._http.post(
                url,
                json=payload,
                headers=headers,
                timeout=timeout,
            ) as response:
                latency_ms = round((time.perf_counter() - started) * 1000, 2)
                status_code = response.status
                if status_code == 429:
                    retry_after = self._parse_retry_after(response.headers.get("Retry-After"), 60.0)
                    self.availability.retry_at = max(
                        self.availability.retry_at, time.monotonic() + retry_after
                    )
                    event(
                        "llm_attempt_failed",
                        request_id=request_id,
                        reason="http_429",
                        provider=self.provider_name,
                        model=self.model,
                    )
                    self._log_request(
                        request_id=request_id,
                        latency_ms=latency_ms,
                        status="rate_limited",
                        fallback_reason="http_429",
                    )
                    return None
                if status_code in (401, 403):
                    self.availability.retry_at = max(
                        self.availability.retry_at, time.monotonic() + 300.0
                    )
                    logger.warning(
                        "Fallback provider auth failed provider=%s model=%s status=%s",
                        self.provider_name,
                        self.model,
                        status_code,
                    )
                    self._log_request(
                        request_id=request_id,
                        latency_ms=latency_ms,
                        status="unavailable",
                        fallback_reason=f"http_{status_code}",
                    )
                    return None
                if status_code >= 400:
                    cooldown = 20.0 if status_code >= 500 else 120.0
                    self.availability.retry_at = max(
                        self.availability.retry_at, time.monotonic() + cooldown
                    )
                    event(
                        "llm_attempt_failed",
                        request_id=request_id,
                        reason=f"http_{status_code}",
                        provider=self.provider_name,
                        model=self.model,
                    )
                    self._log_request(
                        request_id=request_id,
                        latency_ms=latency_ms,
                        status="unavailable",
                        fallback_reason=f"http_{status_code}",
                    )
                    return None

                data = await response.json()
        except TimeoutError:
            latency_ms = round((time.perf_counter() - started) * 1000, 2)
            self.availability.retry_at = max(self.availability.retry_at, time.monotonic() + 30.0)
            self._log_request(
                request_id=request_id,
                latency_ms=latency_ms,
                status="timeout",
                fallback_reason="timeout",
            )
            return None
        except (aiohttp.ClientError, ValueError, TypeError):
            latency_ms = round((time.perf_counter() - started) * 1000, 2)
            self.availability.retry_at = max(self.availability.retry_at, time.monotonic() + 20.0)
            self._log_request(
                request_id=request_id,
                latency_ms=latency_ms,
                status="unavailable",
                fallback_reason="client_error",
            )
            return None

        text = self._extract_text(data)
        usage = data.get("usage") if isinstance(data, dict) else None
        in_tok = usage.get("prompt_tokens") if isinstance(usage, dict) else None
        out_tok = usage.get("completion_tokens") if isinstance(usage, dict) else None
        tot_tok = usage.get("total_tokens") if isinstance(usage, dict) else None
        returned_model = data.get("model") if isinstance(data, dict) else self.model

        if not text:
            self._log_request(
                request_id=request_id,
                latency_ms=latency_ms,
                status="empty",
                fallback_reason="empty_response",
            )
            return None

        self._log_request(
            request_id=request_id,
            latency_ms=latency_ms,
            status="success",
            input_tokens=in_tok if isinstance(in_tok, int) else None,
            output_tokens=out_tok if isinstance(out_tok, int) else None,
            total_tokens=tot_tok if isinstance(tot_tok, int) else None,
            returned_model=str(returned_model) if returned_model else self.model,
        )
        return text

    @staticmethod
    def _extract_text(data: Any) -> str | None:
        if not isinstance(data, dict):
            return None
        choices = data.get("choices")
        if not isinstance(choices, list) or not choices:
            return None
        first = choices[0]
        if not isinstance(first, dict):
            return None
        message = first.get("message")
        if not isinstance(message, dict):
            return None
        content = message.get("content")
        if isinstance(content, str) and content.strip():
            return content.strip()
        return None

    @staticmethod
    def _parse_retry_after(header_value: str | None, default: float) -> float:
        if not header_value:
            return default
        try:
            return max(5.0, min(300.0, float(header_value.strip())))
        except ValueError:
            return default

    def _log_request(
        self,
        *,
        request_id: str,
        latency_ms: float,
        status: str,
        input_tokens: int | None = None,
        output_tokens: int | None = None,
        total_tokens: int | None = None,
        returned_model: str | None = None,
        fallback_reason: str | None = None,
    ) -> None:
        event(
            "llm_request",
            operation="generate_text",
            provider=self.provider_name,
            model=self.model,
            latency_ms=latency_ms,
            status=status,
            request_id=request_id,
            input_tokens=input_tokens,
            output_tokens=output_tokens,
            total_tokens=total_tokens,
            returned_model=returned_model,
            failed_requests=0 if status == "success" else 1,
            rate_limited_attempts=1 if status == "rate_limited" else 0,
            fallback_reason=fallback_reason,
        )
