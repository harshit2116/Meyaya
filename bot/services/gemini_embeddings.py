"""Semantic memory and server-lore recall powered by Gemini Embeddings."""

from __future__ import annotations

from array import array
import asyncio
from collections import OrderedDict
from collections.abc import Sequence
from hashlib import sha256
import logging
import math
import time
from typing import Any

import aiohttp
from redis.exceptions import RedisError

from bot.services.gemini_keys import GeminiKeyPool

logger = logging.getLogger(__name__)

GEMINI_EMBED_ENDPOINT = "https://generativelanguage.googleapis.com/v1beta/models/{model}:embedContent"
GEMINI_BATCH_EMBED_ENDPOINT = "https://generativelanguage.googleapis.com/v1beta/models/{model}:batchEmbedContents"
EMBEDDING_DIMENSIONS = 768
EMBEDDING_CACHE_TTL_SECONDS = 30 * 86_400
LOCAL_CACHE_MAX_ITEMS = 512
QUERY_MEMO_TTL_SECONDS = 15.0
QUERY_MEMO_MAX_ITEMS = 64
EMBED_TIMEOUT_SECONDS = 2.0
RERANK_TIMEOUT_SECONDS = 1.2
REDIS_OP_TIMEOUT_SECONDS = 0.5
KEY_COOLDOWN_SECONDS = 60.0
PREFERRED_RELATIONS = frozenset({"preferred_name", "chat_capitalization", "chat_style"})


def _normalize(values: Sequence[float]) -> tuple[float, ...]:
    norm = math.sqrt(math.fsum(v * v for v in values))
    if norm <= 0.0:
        return ()
    return tuple(v / norm for v in values)


def _cosine(a: Sequence[float], b: Sequence[float]) -> float:
    if not a or not b or len(a) != len(b):
        return 0.0
    return float(math.fsum(x * y for x, y in zip(a, b, strict=True)))


class GeminiEmbeddingService:
    """Bounded, Redis-cached semantic reranker for permanent memories and server lore."""

    def __init__(
        self,
        api_keys: tuple[str, ...],
        models: Sequence[str],
        http_session: aiohttp.ClientSession,
        *,
        redis: Any = None,
        key_pool: GeminiKeyPool | None = None,
    ) -> None:
        self.api_keys = tuple(dict.fromkeys(k.strip() for k in api_keys if k.strip()))
        self.models = tuple(
            dict.fromkeys(m.removeprefix("models/").strip() for m in models if m and m.strip())
        )
        self.http_session = http_session
        self.redis = redis
        self.key_pool = key_pool or GeminiKeyPool(self.api_keys)
        self._cache: OrderedDict[tuple[str, str], tuple[float, ...]] = OrderedDict()
        self._query_memo: OrderedDict[str, tuple[float, str, tuple[float, ...]]] = OrderedDict()
        self._blocked_until: dict[tuple[str, int], float] = {}

    @property
    def enabled(self) -> bool:
        return bool(self.api_keys and self.models)

    @staticmethod
    def _digest(text: str) -> str:
        return sha256(text.encode("utf-8")).hexdigest()[:24]

    @staticmethod
    def _redis_key(model: str, digest: str) -> str:
        return f"meyaya:emb:v2:{model}:{digest}"

    def _put_local(self, model: str, digest: str, vector: tuple[float, ...]) -> None:
        cache_key = (model, digest)
        self._cache[cache_key] = vector
        self._cache.move_to_end(cache_key)
        while len(self._cache) > LOCAL_CACHE_MAX_ITEMS:
            self._cache.popitem(last=False)

    @staticmethod
    def _decode_cached(raw: Any) -> tuple[float, ...] | None:
        if not raw:
            return None
        try:
            raw_bytes = bytes.fromhex(raw) if isinstance(raw, str) else bytes(raw)
            arr = array("f")
            arr.frombytes(raw_bytes)
            vector = tuple(arr)
            return vector if vector else None
        except (ValueError, TypeError):
            return None

    async def _get_cached_batch(
        self, model: str, texts: Sequence[str]
    ) -> dict[str, tuple[float, ...]]:
        found: dict[str, tuple[float, ...]] = {}
        redis_misses: list[tuple[str, str]] = []
        for text in texts:
            digest = self._digest(text)
            cached = self._cache.get((model, digest))
            if cached is not None:
                self._cache.move_to_end((model, digest))
                found[text] = cached
            else:
                redis_misses.append((text, digest))
        if not redis_misses or self.redis is None:
            return found
        keys = [self._redis_key(model, digest) for _, digest in redis_misses]
        try:
            async with asyncio.timeout(REDIS_OP_TIMEOUT_SECONDS):
                if hasattr(self.redis, "mget"):
                    rows = await self.redis.mget(keys)
                else:
                    rows = [await self.redis.get(k) for k in keys]
        except (RedisError, TimeoutError):
            return found
        for (text, digest), raw in zip(redis_misses, rows or (), strict=False):
            vec = self._decode_cached(raw)
            if vec is not None:
                self._put_local(model, digest, vec)
                found[text] = vec
        return found

    async def _store_cached_batch(
        self, model: str, items: Sequence[tuple[str, tuple[float, ...]]]
    ) -> None:
        if not items:
            return
        encoded: list[tuple[str, str]] = []
        for text, vector in items:
            digest = self._digest(text)
            self._put_local(model, digest, vector)
            encoded.append((self._redis_key(model, digest), array("f", vector).tobytes().hex()))
        if self.redis is None:
            return
        try:
            async with asyncio.timeout(REDIS_OP_TIMEOUT_SECONDS):
                if hasattr(self.redis, "pipeline"):
                    async with self.redis.pipeline(transaction=False) as pipe:
                        for key, raw_hex in encoded:
                            pipe.set(key, raw_hex, ex=EMBEDDING_CACHE_TTL_SECONDS)
                        await pipe.execute()
                else:
                    for key, raw_hex in encoded:
                        await self.redis.set(key, raw_hex, ex=EMBEDDING_CACHE_TTL_SECONDS)
        except (RedisError, TimeoutError):
            return

    async def _embed_with_model(
        self,
        text: str,
        *,
        use_cache: bool = True,
        timeout_seconds: float = EMBED_TIMEOUT_SECONDS,
        preferred_model: str | None = None,
    ) -> tuple[str, tuple[float, ...]] | None:
        clean = " ".join(text.split()).strip()[:1000]
        if not self.enabled or not clean:
            return None
        ordered_models = (
            (preferred_model, *(m for m in self.models if m != preferred_model))
            if preferred_model and preferred_model in self.models
            else self.models
        )
        if use_cache:
            for model in ordered_models:
                cached = (await self._get_cached_batch(model, (clean,))).get(clean)
                if cached is not None:
                    return model, cached

        for model in ordered_models:
            payload = {
                "model": f"models/{model}",
                "content": {"parts": [{"text": clean}]},
                "outputDimensionality": EMBEDDING_DIMENSIONS,
            }
            url = GEMINI_EMBED_ENDPOINT.format(model=model)
            tried: set[int] = set()
            now = time.monotonic()
            while len(tried) < len(self.key_pool.slots):
                eligible = [
                    i
                    for i in range(len(self.key_pool.slots))
                    if i not in tried and self._blocked_until.get((model, i), 0.0) <= now
                ]
                index = self.key_pool.acquire(eligible)
                if index is None:
                    break
                tried.add(index)
                key = self.key_pool.slots[index].value
                try:
                    async with asyncio.timeout(timeout_seconds):
                        async with self.http_session.post(
                            url,
                            json=payload,
                            headers={
                                "Content-Type": "application/json",
                                "x-goog-api-key": key,
                            },
                            timeout=aiohttp.ClientTimeout(total=timeout_seconds),
                        ) as response:
                            if response.status in {401, 403}:
                                self.key_pool.block(index)
                                continue
                            if response.status == 429:
                                self._blocked_until[(model, index)] = (
                                    time.monotonic() + KEY_COOLDOWN_SECONDS
                                )
                                continue
                            if response.status != 200:
                                if response.status in {500, 502, 503, 504}:
                                    continue
                                break
                            data = await response.json()
                            self.key_pool.success(index)
                except (aiohttp.ClientError, TimeoutError, ValueError):
                    continue
                finally:
                    self.key_pool.release(index)

                values = (
                    data.get("embedding", {}).get("values") if isinstance(data, dict) else None
                )
                if isinstance(values, list) and values:
                    vector = _normalize([float(v) for v in values])
                    if vector:
                        if use_cache:
                            await self._store_cached_batch(model, ((clean, vector),))
                        return model, vector
        return None

    async def _embed_query_memoized(
        self, query: str, *, timeout_seconds: float = 1.0
    ) -> tuple[str, tuple[float, ...]] | None:
        clean = " ".join(query.split()).strip()[:1000]
        if not clean:
            return None
        now = time.monotonic()
        memo = self._query_memo.get(clean)
        if memo is not None and now - memo[0] < QUERY_MEMO_TTL_SECONDS:
            self._query_memo.move_to_end(clean)
            return memo[1], memo[2]
        result = await self._embed_with_model(
            clean, use_cache=False, timeout_seconds=timeout_seconds
        )
        if result is not None:
            model, vector = result
            self._query_memo[clean] = (now, model, vector)
            self._query_memo.move_to_end(clean)
            while len(self._query_memo) > QUERY_MEMO_MAX_ITEMS:
                self._query_memo.popitem(last=False)
        return result

    async def _embed_batch_for_model(
        self,
        model: str,
        texts: Sequence[str],
        *,
        timeout_seconds: float = 1.0,
    ) -> list[tuple[float, ...] | None]:
        cleaned = [" ".join(t.split()).strip()[:1000] for t in texts]
        unique = list(dict.fromkeys(t for t in cleaned if t))
        if not unique:
            return [None] * len(texts)
        found = await self._get_cached_batch(model, unique)
        misses = [t for t in unique if t not in found]
        if misses:
            batch_ok = False
            if len(misses) > 1:
                url = GEMINI_BATCH_EMBED_ENDPOINT.format(model=model)
                payload = {
                    "requests": [
                        {
                            "model": f"models/{model}",
                            "content": {"parts": [{"text": text}]},
                            "outputDimensionality": EMBEDDING_DIMENSIONS,
                        }
                        for text in misses[:64]
                    ]
                }
                tried: set[int] = set()
                now = time.monotonic()
                while len(tried) < len(self.key_pool.slots):
                    eligible = [
                        i
                        for i in range(len(self.key_pool.slots))
                        if i not in tried and self._blocked_until.get((model, i), 0.0) <= now
                    ]
                    index = self.key_pool.acquire(eligible)
                    if index is None:
                        break
                    tried.add(index)
                    key = self.key_pool.slots[index].value
                    try:
                        async with asyncio.timeout(timeout_seconds):
                            async with self.http_session.post(
                                url,
                                json=payload,
                                headers={
                                    "Content-Type": "application/json",
                                    "x-goog-api-key": key,
                                },
                                timeout=aiohttp.ClientTimeout(total=timeout_seconds),
                            ) as response:
                                if response.status in {401, 403}:
                                    self.key_pool.block(index)
                                    continue
                                if response.status == 429:
                                    self._blocked_until[(model, index)] = (
                                        time.monotonic() + KEY_COOLDOWN_SECONDS
                                    )
                                    continue
                                if response.status != 200:
                                    if response.status in {500, 502, 503, 504}:
                                        continue
                                    break
                                data = await response.json()
                                self.key_pool.success(index)
                    except (aiohttp.ClientError, TimeoutError, ValueError, KeyError):
                        break
                    finally:
                        self.key_pool.release(index)

                    embeddings = data.get("embeddings") if isinstance(data, dict) else None
                    if isinstance(embeddings, list) and len(embeddings) == len(misses[:64]):
                        to_store: list[tuple[str, tuple[float, ...]]] = []
                        for text, entry in zip(misses[:64], embeddings, strict=True):
                            vals = entry.get("values") if isinstance(entry, dict) else None
                            if isinstance(vals, list) and vals:
                                vec = _normalize([float(v) for v in vals])
                                if vec:
                                    found[text] = vec
                                    to_store.append((text, vec))
                        await self._store_cached_batch(model, to_store)
                        batch_ok = True
                        break
            if not batch_ok:
                sem = asyncio.Semaphore(4)

                async def _single(item_text: str) -> tuple[str, tuple[float, ...] | None]:
                    async with sem:
                        res = await self._embed_with_model(
                            item_text,
                            use_cache=False,
                            timeout_seconds=timeout_seconds,
                            preferred_model=model,
                        )
                        if res is not None and res[0] == model:
                            return item_text, res[1]
                        return item_text, None

                results = await asyncio.gather(*(_single(t) for t in misses), return_exceptions=True)
                to_store = []
                for item in results:
                    if isinstance(item, tuple) and item[1] is not None:
                        found[item[0]] = item[1]
                        to_store.append((item[0], item[1]))
                await self._store_cached_batch(model, to_store)
        return [found.get(text) for text in cleaned]

    async def embed_text(
        self,
        text: str,
        *,
        use_cache: bool = True,
        timeout_seconds: float = EMBED_TIMEOUT_SECONDS,
    ) -> tuple[float, ...] | None:
        """Return a unit-normalized embedding vector or None if unavailable."""

        result = await self._embed_with_model(
            text, use_cache=use_cache, timeout_seconds=timeout_seconds
        )
        return result[1] if result is not None else None

    async def rerank_memories(
        self,
        query: str,
        records: Sequence[Any],
        *,
        limit: int = 24,
    ) -> list[Any]:
        """Semantically rank permanent memories while keeping preferred profile keys first."""

        items = list(records)
        if not self.enabled or not query.strip() or len(items) <= 4:
            return items[:limit]

        preferred = [r for r in items if getattr(r, "relation", None) in PREFERRED_RELATIONS]
        candidates = [r for r in items if getattr(r, "relation", None) not in PREFERRED_RELATIONS]
        if len(candidates) <= 2:
            return (preferred + candidates)[:limit]

        try:
            async with asyncio.timeout(RERANK_TIMEOUT_SECONDS):
                query_res = await self._embed_query_memoized(query, timeout_seconds=0.8)
                if query_res is None:
                    return items[:limit]
                active_model, query_vec = query_res
                texts = [
                    f"{getattr(r, 'category', '')} {getattr(r, 'relation', '')}: {getattr(r, 'value', '')}"
                    for r in candidates
                ]
                vectors = await self._embed_batch_for_model(
                    active_model, texts, timeout_seconds=0.9
                )
        except TimeoutError:
            return items[:limit]

        scored: list[tuple[float, int, Any]] = []
        total = max(1, len(candidates))
        for idx, (record, vec) in enumerate(zip(candidates, vectors, strict=True)):
            sim = _cosine(query_vec, vec) if isinstance(vec, tuple) else 0.0
            # Blend semantic similarity with a gentle recency/keyword prior.
            prior = (total - idx) / total * 0.15
            scored.append((sim + prior, -idx, record))
        scored.sort(key=lambda item: (item[0], item[1]), reverse=True)
        return (preferred + [item[2] for item in scored])[:limit]

    async def rerank_lore(
        self,
        query: str,
        records: Sequence[Any],
        *,
        limit: int = 12,
    ) -> list[Any]:
        """Semantically surface the most relevant guild lore for the current message."""

        items = list(records)
        if not self.enabled or not query.strip() or len(items) <= 4:
            return items[:limit]

        try:
            async with asyncio.timeout(RERANK_TIMEOUT_SECONDS):
                query_res = await self._embed_query_memoized(query, timeout_seconds=0.8)
                if query_res is None:
                    return items[:limit]
                active_model, query_vec = query_res
                texts = [str(getattr(r, "content", "")) for r in items]
                vectors = await self._embed_batch_for_model(
                    active_model, texts, timeout_seconds=0.9
                )
        except TimeoutError:
            return items[:limit]

        scored: list[tuple[float, int, Any]] = []
        total = max(1, len(items))
        for idx, (record, vec) in enumerate(zip(items, vectors, strict=True)):
            sim = _cosine(query_vec, vec) if isinstance(vec, tuple) else 0.0
            prior = (total - idx) / total * 0.15
            scored.append((sim + prior, -idx, record))
        scored.sort(key=lambda item: (item[0], item[1]), reverse=True)
        return [item[2] for item in scored][:limit]
