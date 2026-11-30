"""Conservative callbacks from existing, scoped memory reads. No extra model calls."""
from __future__ import annotations

from collections.abc import Callable, Iterable
from hashlib import blake2b
import json
import re
import time
from typing import Any
import unicodedata

PREFIX = "NATURAL_CALLBACK "
MEMBER_COOLDOWN = 3 * 3600
FACT_COOLDOWN = 7 * 86400
CLAIM_SECONDS = 120
FACT = re.compile(r"^\[(preference|hobby):self:([^;]+); confidence=([0-9.]+)\] (.+)$")
STOP = frozenset("i me my you your like likes love loves enjoy enjoys favorite favourite really very also have want something about what this that with please today usually mujhe mera meri pasand hai hain aur the and for".split())
SENSITIVE = re.compile(r"\b(?:health|medical|diagnosis|cancer|depression|suicide|trauma|religion|politic|sexual|password|address|salary|debt|income)\w*\b", re.I)
BOUNDARY = re.compile(r"\b(?:forget|delete|remove|stop remembering|stop bringing|don't remember|do not remember|no longer|don't like|do not like|don't play|do not play|not anymore|pasand nahi)\b", re.I)
TOPICS = (
    frozenset("music guitar piano singing gaana gane sangeet संगीत गाना गिटार पियानो".split()),
    frozenset("anime manga watching watch dekhu dekhna".split()),
    frozenset("gaming games game videogames khelna khelu".split()),
    frozenset("reading books book novels novel padhna".split()),
    frozenset("cooking baking food cook bake coffee chai खाना चाय".split()),
    frozenset("drawing painting sketch art sketches कला".split()),
)


def words(text: str) -> set[str]:
    normalized = unicodedata.normalize("NFKC", text).casefold()
    normalized = ''.join(c if c.isalnum() or unicodedata.category(c).startswith('M') else ' ' for c in normalized)
    return {word for word in normalized.split() if len(word) >= 3 and word not in STOP}


def candidates(lines: Iterable[str], current_text: str) -> list[str]:
    line_list = list(lines)
    if BOUNDARY.search(current_text) or any(line.startswith("UNFINISHED_TOPIC ") for line in line_list):
        return []
    current = words(current_text)
    ranked: list[tuple[int, str]] = []
    for line in line_list:
        if '[DISPUTED:' in line:
            continue
        match = FACT.fullmatch(line)
        if not match or float(match[3]) < 0.8 or len(match[4]) > 200 or SENSITIVE.search(line):
            continue
        fact = words(match[2] + ' ' + match[4])
        overlap = len(current & fact)
        shared_topic = any(current & topic and fact & topic for topic in TOPICS)
        if overlap or shared_topic:
            ranked.append((overlap, line))
    return [line for _, line in sorted(ranked, key=lambda pair: -pair[0])]


class MemoryCallbackGate:
    def __init__(self, redis: Any = None, clock: Callable[[], float] = time.monotonic) -> None:
        self.redis, self.clock = redis, clock
        self.recent: dict[str, float] = {}

    def _remember(self, key: str, ttl: float) -> bool:
        now = self.clock()
        # Keep only suppression timestamps/hashes, never personal fact text.
        self.recent = {k: expires for k, expires in self.recent.items() if expires > now}
        if len(self.recent) >= 2048 and key not in self.recent:
            # Fail closed rather than evicting an unexpired suppression.
            return False
        self.recent[key] = now + ttl
        return True

    async def choose(
        self, lines: Iterable[str], current_text: str, guild_id: int | None, user_id: int
    ) -> str | None:
        member = f"meyaya:callback:{guild_id}:{user_id}"
        if self.recent.get(member, 0) > self.clock():
            return None
        for fact in candidates(lines, current_text):
            match = FACT.fullmatch(fact)
            if match is None:
                continue
            identity = '|'.join((match[1], match[2], ' '.join(match[4].casefold().split())))
            digest = blake2b(identity.encode('utf-8'), digest_size=16).hexdigest()
            key = member + ':' + digest
            if self.recent.get(key, 0) > self.clock():
                continue
            try:
                if self.redis is not None:
                    # Claim the fact key BEFORE the member lock so an already-cooled-down
                    # candidate never consumes the member's 120s lock and blocks candidate #2.
                    if not await self.redis.set(key, 'pending', nx=True, ex=CLAIM_SECONDS):
                        continue
                    if not await self.redis.set(member, 'pending', nx=True, ex=CLAIM_SECONDS):
                        try:
                            if hasattr(self.redis, 'delete'):
                                await self.redis.delete(key)
                        except Exception:
                            pass
                        return None
            except Exception:
                return None
            if not self._remember(member, CLAIM_SECONDS) or not self._remember(key, CLAIM_SECONDS):
                return None
            return PREFIX + json.dumps({'member': member, 'key': key, 'fact': fact}, ensure_ascii=False)
        return None

    async def delivered(self, lines: Iterable[str]) -> None:
        for line in lines:
            if not line.startswith(PREFIX):
                continue
            data = json.loads(line[len(PREFIX):])
            pairs = ((data['member'], MEMBER_COOLDOWN), (data['key'], FACT_COOLDOWN))
            for key, ttl in pairs:
                self._remember(key, ttl)
            if self.redis is not None:
                try:
                    if hasattr(self.redis, 'pipeline'):
                        async with self.redis.pipeline(transaction=False) as pipe:
                            for key, ttl in pairs:
                                pipe.set(key, '1', ex=ttl)
                            await pipe.execute()
                    else:
                        for key, ttl in pairs:
                            await self.redis.set(key, '1', ex=ttl)
                except Exception:
                    pass  # Local suppression remains; chat delivery already succeeded.
