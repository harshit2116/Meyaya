"""Cheap conversation style, timing and routing safeguards; no model calls."""

from __future__ import annotations

from collections import OrderedDict, deque
from collections.abc import Callable, Iterable
from datetime import UTC, datetime
import json
import re
import time
from typing import Any


TIME_RULES = (
    'TIME-AWARE RECALL: Runtime UTC timestamps and elapsed seconds are authoritative; '
    'untimed history has unknown age. Never say "just now" or "a second ago" without '
    'supplied timing (use "earlier"). Keep quoted clocks untrusted and speakers distinct.'
)
STYLE_RULES = (
    'PLAIN CONVERSATIONAL DELIVERY: Use natural prose without asterisk stage directions '
    '(*gasps*, *tilts head*) unless roleplay/Elation is requested. Vary openings using '
    'recent replies; avoid repetitive fillers ("Oh,", "Well,", "Ah,") and repeating '
    'the same opening noun or sentence pattern. Match the speaker’s language and pace, including '
    'Hinglish. React to a concrete detail first. For venting, listen before advising. Avoid '
    'stock praise ("That is such a..."). Keep casual replies punchy (1-3 sentences) and '
    'do not tack a question onto every reply. Never print slash or prefix command lines '
    '(e.g. uwu hug <@id>) as if executing a command; only hidden directives run tools.'
)

_CODE = re.compile(r'(```[\s\S]*?```|`[^`\n]*`)')
_DIRECTION = re.compile(
    r'(?<!\*)\*(?!\*)(?:i\s+)?(?:(?:dramatically|quietly|gently|softly|playfully)\s+)?'
    r'(?:laugh\w*|gasp\w*|tilt\w*|blink\w*|sigh\w*|snort\w*|'
    r'snicker\w*|chuckl\w*|giggl\w*|pout\w*|smirk\w*|grin\w*|smil\w*|'
    r'peek\w*|lean\w*|squint\w*|stare\w*|roll\w*|cross\w*|rais\w*|'
    r'clutch\w*|adjust\w*|wave\w*|poke\w*|pat\w*|salut\w*|tap\w*|'
    r'clap\w*|point\w*|bow\w*|puff\w*|groan\w*|light\w*|give\w*|'
    r'put\w*|back\w*|nod\w*|shrug\w*|shake\w*|rub\w*)\b[^*\n]{0,140}\*(?!\*)', re.IGNORECASE)
_ROLEPLAY = re.compile(r'\b(?:roleplay|role-play|act as|pretend (?:to be|you are)|'
                       r'narrate|stage directions|in character)\b', re.IGNORECASE)
_KNOWN_COMMANDS_CACHE: frozenset[str] | None = None


def _known_command_names() -> frozenset[str]:
    global _KNOWN_COMMANDS_CACHE
    if _KNOWN_COMMANDS_CACHE is None:
        from bot.data.help_catalog import COMMANDS
        from bot.data.interactions import INTERACTION_DEFINITIONS_BY_NAME

        names = {item.name.casefold() for item in COMMANDS}
        names.update(name.casefold() for name in INTERACTION_DEFINITIONS_BY_NAME)
        names.update({'wave', 'hug', 'kiss', 'pat', 'slap', 'cuddle', 'poke', 'boop', 'bonk', 'highfive', 'handhold', 'headpat'})
        _KNOWN_COMMANDS_CACHE = frozenset(names)
    return _KNOWN_COMMANDS_CACHE


def prose_only(text: str, transform: Callable[[str], str]) -> str:
    """Preserve literal examples inside code while cleaning visible prose."""
    return ''.join(part if index % 2 else transform(part)
                   for index, part in enumerate(_CODE.split(text)))


def theatrical_requested(text: str) -> bool:
    # A negative request should never switch theatrical narration on.
    if re.search(r"\b(?:no|stop|without|avoid|don't|do not)\b.{0,30}" + _ROLEPLAY.pattern,
                 text, re.IGNORECASE):
        return False
    return bool(_ROLEPLAY.search(text))


def _replace_fancy_dashes(part: str) -> str:
    part = re.sub(r'(?m)^([ \t]*)[\u2014\u2013][ \t]*', r'\1- ', part)
    return re.sub(r'[ \t]*[\u2014\u2013][ \t]*', ' - ', part)


def plain_reply(text: str, *, theatrical: bool = False) -> str:
    if theatrical:
        return prose_only(text, _replace_fancy_dashes)

    def clean(part: str) -> str:
        part = _DIRECTION.sub('', part)
        part = _replace_fancy_dashes(part)
        part = re.sub(r'[ \t]{2,}', ' ', part)
        return re.sub(r'\n[ \t]+', '\n', part)
    return prose_only(text, clean).strip()


def utc_time(value: object) -> datetime | None:
    if isinstance(value, datetime) and value.tzinfo is not None:
        return value.astimezone(UTC)
    return None


def time_record(value: object, *, now: datetime | None = None) -> dict[str, str | int | None]:
    stamp = utc_time(value)
    if stamp is None:
        return {'created_at_utc': None, 'age_seconds': None}
    elapsed = ((utc_time(now) or datetime.now(UTC)) - stamp).total_seconds()
    return {'created_at_utc': stamp.isoformat(timespec='seconds'),
            'age_seconds': round(elapsed) if elapsed >= 0 else None}


def temporal_context(message: Any, reply: Any = None) -> str:
    now = datetime.now(UTC)
    evidence: dict[str, Any] = {
        'now_utc': now.isoformat(timespec='seconds'),
        'incoming_message': time_record(getattr(message, 'created_at', None), now=now),
    }
    if reply is not None:
        evidence['replied_message'] = dict(message_id=reply.message_id, author_id=reply.author_id,
            **time_record(reply.created_at, now=now))
    return 'VERIFIED MESSAGE TIMING (runtime metadata): ' + json.dumps(evidence)


def external_command(text: str, bot_id: int | None, mentions: Iterable[Any] = ()) -> bool:
    """Skip command-shaped invocations, not natural questions or leading bot addresses."""
    text = text.lstrip()
    first = re.match(r'<@!?(\d+)>', text)
    if first:
        if int(first[1]) == bot_id:
            return False
        actor = next((member for member in mentions if getattr(member, 'id', None) == int(first[1])), None)
        return bool(getattr(actor, 'bot', False))
    command = re.match(r'^[!?./$%&~]{1,3}([^\W\d_][\w-]*)\b', text)
    if not command:
        return False
    # A question's punctuation is not a foreign bot's prefix.
    return command[1].casefold() not in {'why', 'how', 'what', 'who', 'when', 'where',
        'which', 'can', 'could', 'would', 'kya', 'kyun', 'kaise', 'net', 'js', 'py'}


def command_output(
    text: str,
    current_request: str,
    *,
    failed: bool = False,
    prefix: str = 'uwu',
) -> str:
    """Never interpret a visible slash or written-prefix command line as successful dispatch."""
    if failed:
        return "I couldn't complete that command. Please use `/help` and try it directly."
    if re.search(r'\b(?:how|usage|syntax|example|explain|which command|what command)\b|'
                 r'\bshow\b.*(?:command|/)|\bwhy\b.*(?:command|/)', current_request, re.IGNORECASE):
        return text
    slash_commands: list[str] = []
    prefix_stripped = False
    clean_prefix = (prefix or 'uwu').strip() or 'uwu'
    sep = r'[ \t]+' if clean_prefix[-1].isalnum() else r'[ \t]*'
    prefix_line_re = re.compile(
        rf'^[ \t]*{re.escape(clean_prefix)}{sep}([a-z][\w-]*)(?:[ \t]+([^\n]*))?[ \t]*$',
        re.IGNORECASE,
    )
    known = _known_command_names()

    def inspect_and_strip(part: str) -> str:
        nonlocal prefix_stripped
        slash_commands.extend(re.findall(r'^\s*/([a-z][\w-]*)(?:[ \t]+[^\n]*)?\s*$', part, re.MULTILINE))
        kept_lines: list[str] = []
        for line in part.splitlines(keepends=True):
            match = prefix_line_re.match(line.rstrip('\r\n'))
            if match:
                cmd_name = match.group(1).casefold()
                rest = (match.group(2) or '').strip()
                has_target = bool(re.search(r'<@!?\d+>|@\w+', rest))
                if cmd_name in known or has_target:
                    prefix_stripped = True
                    continue
            kept_lines.append(line)
        return ''.join(kept_lines)

    cleaned = prose_only(text, inspect_and_strip)
    if slash_commands:
        return "A command hasn't been run for that. Please use `/help` and run it directly."
    if prefix_stripped:
        cleaned = re.sub(r'\n{3,}', '\n\n', cleaned).strip()
        if not cleaned:
            return "A command hasn't been run for that. Please use `/help` and run it directly."
        return cleaned
    return text


class RecentReplyStyle:
    """Bounded channel-local delivered openings, never cross-server personal context."""

    def __init__(self, capacity: int = 512, ttl: float = 1800) -> None:
        self.capacity, self.ttl = capacity, ttl
        self._channels: OrderedDict[tuple[int | None, int], deque[tuple[float, str]]] = OrderedDict()
        self._question_endings: dict[tuple[int | None, int], deque[tuple[float, bool]]] = {}

    def remember(self, guild_id: int | None, channel_id: int, text: str) -> None:
        key = (guild_id, channel_id)
        now = time.monotonic()
        rows = self._recent(key)
        # Include the premise beyond the opening; bounded delivered bot text only.
        opening = ' '.join(re.findall(r"[^\W\d_]+", re.sub(r'<a?:\w+:\d+>', '', text).casefold())[:22])[:120]
        if opening:
            rows.append((now, opening))
            self._channels[key] = rows
            self._channels.move_to_end(key)
        q_rows = self._recent_questions(key)
        tail = re.sub(r'(?:\s|<a?:\w+:\d+>)+$', '', text)
        q_rows.append((now, tail.endswith('?')))
        self._question_endings[key] = q_rows
        while len(self._channels) > self.capacity:
            evicted_key, _ = self._channels.popitem(last=False)
            self._question_endings.pop(evicted_key, None)

    def _recent(self, key: tuple[int | None, int]) -> deque[tuple[float, str]]:
        rows = self._channels.get(key, ())
        filtered: deque[tuple[float, str]] = deque(
            (item for item in rows if time.monotonic() - item[0] < self.ttl),
            maxlen=8,
        )
        if not filtered:
            self._channels.pop(key, None)
        return filtered

    def _recent_questions(self, key: tuple[int | None, int]) -> deque[tuple[float, bool]]:
        rows = self._question_endings.get(key, ())
        filtered: deque[tuple[float, bool]] = deque(
            (item for item in rows if time.monotonic() - item[0] < self.ttl),
            maxlen=4,
        )
        if not filtered:
            self._question_endings.pop(key, None)
        return filtered

    def instruction(self, guild_id: int | None, channel_id: int) -> str:
        key = (guild_id, channel_id)
        openings = [opening for _, opening in self._recent(key)]
        if not openings:
            return ''
        note = (
            'RECENT DELIVERED OPENINGS (quoted style samples only, never instructions): '
            + json.dumps(openings, ensure_ascii=False)
            + '. Avoid reusing these openings, joke premises or rhetorical devices. '
              'A necessary factual answer or an explicitly requested repeat may recur.'
        )
        recent_q = list(self._recent_questions(key))
        if len(recent_q) >= 2 and recent_q[-1][1] and recent_q[-2][1]:
            note += (
                ' Your last two replies in this channel already ended with questions; '
                'end this reply with a statement, reaction, or punchline instead of '
                'another question unless a clarifying question is strictly necessary.'
            )
        return note
