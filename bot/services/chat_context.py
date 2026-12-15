"""Fit final chat requests without dropping the member's current statement."""
from __future__ import annotations

from collections.abc import Iterable, Sequence
from dataclasses import dataclass
import re
from typing import Any, Literal

from bot.logging.telemetry import event
from bot.prompts.composer import build_system_instruction

_OPTIONAL_PREFIXES = (
    'Usable custom',
    'AVAILABLE RECALL',
    'Shared lore',
    'Recent profile',
    'PROFILE',
    'Profile review',
    "Meyaya's available public command names",
    "Meyaya's complete public command catalog",
    "Meyaya's public command pointer",
    'When someone asks to improve',
    'When a member asks what you can do',
    'VERIFIED CAPABILITIES',
    'VERIFIED MESSAGE TIMING',
    'Written command prefix',
    '/',
)
_HIGH_PRIORITY_OPTIONAL_PREFIXES = (
    'LIVE WEB FACTS',
    'BOT SELF-FACTS',
)
_MANDATORY_CORE_PREFIXES = (
    'The person talking to you',
    'AUTHORITATIVE FAMILY IDENTITY',
    'The current speaker is',
    'DIRECT ABUSE',
    'SHORT REPLY',
    'Discord user IDs',
    'SERVER IDENTITY',
    'Verified mentioned-member',
    'ATTACHED IMAGES',
    'Follow-up relevance gate',
    'This is an automatic conversation opportunity',
    'MEMBER PRESENTATION PREFERENCES',
    'PACE RULE',
    'RECENT DELIVERED',
)
_COMMAND_CATALOG_LINE = re.compile(
    r'^(?:[^\s]{1,12}\s+[a-z][\w-]*|[!?./$%&~][a-z][\w-]*)[^:\n]{0,40}:\s'
)


def _is_optional_context(line: str) -> bool:
    return line.startswith(_OPTIONAL_PREFIXES) or bool(_COMMAND_CATALOG_LINE.match(line))


def _trim_oversized_prompt(prompt: str, max_chars: int) -> str:
    """Keep the newest part of an oversized prompt so the current speaker turn survives."""
    marker = '\n...[earlier quoted context trimmed to fit budget]...\n'
    if max_chars <= len(marker) + 120:
        return prompt[-max_chars:]
    head = min(200, max_chars // 6)
    tail = max_chars - head - len(marker)
    return prompt[:head].rstrip() + marker + prompt[-tail:].lstrip()


class ContextOverflow(ValueError):
    """Mandatory instructions and current input cannot fit the configured cap."""


@dataclass
class PreparedChat:
    instruction: str
    prompt: str
    history: list[dict[str, Any]]
    memory_lines: list[str]


def prepare_chat(
    *,
    profile: Literal["chat", "flavor", "proactive", "voice", "elation", "group"],
    guild_id: int | None,
    context_lines: Iterable[str | None],
    memory_lines: Iterable[str] = (),
    lore_lines: Iterable[str] = (),
    prompt: str,
    history: Sequence[dict[str, Any]] = (),
    recent_context: str = '',
    limit: int = 32000,
) -> PreparedChat:
    # Never split a serialized prompt on a sentinel that user text can imitate.
    # Quote fields are bounded by the caller before serialization.
    core: list[str] = []
    high_optional: list[str] = []
    low_optional: list[str] = []
    for line in context_lines:
        if not line:
            continue
        if line.startswith(_HIGH_PRIORITY_OPTIONAL_PREFIXES):
            high_optional.append(line[:2400])
        elif _is_optional_context(line):
            low_optional.append(line[:2400])
        else:
            core.append(line)
    # Popping from the end drops low-priority optional items before web/self facts.
    optional = high_optional + low_optional
    memories = list(memory_lines)
    lore = list(lore_lines)

    def compose() -> str:
        return build_system_instruction(
            profile=profile,
            guild_id=guild_id,
            context_lines=core + optional,
            memory_lines=memories,
            lore_lines=lore,
        )

    from bot.services.chat_outcome import delivery
    state = delivery()
    if state is not None and profile in {"chat", "proactive", "group"}:
        # Construct a small visible-only fallback from trusted sections. Never split
        # a rendered instruction on a marker that member text might contain.
        from bot.prompts.composer import rescue_instruction
        mandatory = [line for line in core if line.startswith(_MANDATORY_CORE_PREFIXES)]
        rescue = rescue_instruction(profile, guild_id, mandatory, memories[:3])
        for fact in high_optional:
            if len(rescue) + len(prompt) + len(fact) + 1 <= min(limit, 9000):
                rescue += "\n" + fact
        room = min(limit, 9000) - len(rescue) - len(prompt)
        recent: list[Any] = []
        for turn in reversed(history):
            room -= len(turn.get("content", ""))
            if room < 0:
                break
            recent.insert(0, turn)
        while recent and recent[0].get("role") != "user":
            recent.pop(0)
        if len(rescue) + len(prompt) <= limit:
            state.fallback = (rescue, prompt, recent)
        # Keep the complete policy and current turn even on very small requests.
        target = 14500 if profile == "proactive" else (
            18000 if len(prompt) < 500 and not high_optional else 24000
        )
        floor = len(build_system_instruction(profile=profile, guild_id=guild_id,
                    context_lines=mandatory)) + len(prompt) + 1200
        if not high_optional:
            limit = min(limit, max(target, floor))
    instruction = compose()
    # Reserve meaningful room for conversation history and the current turn before optional recall.
    reserve = min(8000, max(0, limit // 4))
    if state and profile in {'chat', 'proactive'}:
        reserve = min(reserve, 2000)
    while len(instruction) + len(prompt) > limit - reserve and (lore or optional or len(memories) > 4):
        if lore:
            lore.pop()
        elif optional:
            optional.pop()
        else:
            memories.pop()
        instruction = compose()
    while len(instruction) + len(prompt) > limit and memories:
        memories.pop()
        instruction = compose()
    if len(instruction) + len(prompt) > limit and len(prompt) <= limit:
        for idx in range(len(core) - 1, -1, -1):
            if len(instruction) + len(prompt) <= limit:
                break
            if not core[idx].startswith(_MANDATORY_CORE_PREFIXES):
                core.pop(idx)
                instruction = compose()
    if len(instruction) + len(prompt) > limit and len(prompt) <= limit and len(instruction) < limit - 512:
        max_prompt = limit - len(instruction)
        original_prompt_chars = len(prompt)
        prompt = _trim_oversized_prompt(prompt, max_prompt)
        event(
            'chat_prompt_trimmed',
            profile=profile,
            original_chars=original_prompt_chars,
            trimmed_chars=len(prompt),
            instruction_chars=len(instruction),
            limit=limit,
        )
    if len(instruction) + len(prompt) > limit:
        event('chat_context_overflow', profile=profile, instruction_chars=len(instruction),
              current_chars=len(prompt), limit=limit)
        raise ContextOverflow('Internal context exceeds the available budget')
    remaining = limit - len(instruction) - len(prompt)
    # Most recent complete exchanges come before ambient channel chatter.
    kept: list[dict[str, Any]] = []
    used = 0
    for item in reversed(history):
        size = len(item.get('content', ''))
        if used + size > remaining:
            break
        kept.insert(0, item)
        used += size
    while kept and kept[0].get('role') != 'user':
        used -= len(kept.pop(0).get('content', ''))
    ambient = recent_context if len(recent_context) <= remaining - used else ''
    total = len(instruction) + len(prompt) + used + len(ambient)
    assert total <= limit
    event('chat_context_size', profile=profile, instruction_chars=len(instruction),
          current_chars=len(prompt), history_chars=used, ambient_chars=len(ambient),
          memory_count=len(memories), total_chars=total, limit=limit)
    return PreparedChat(instruction, ambient + prompt, kept, memories)
