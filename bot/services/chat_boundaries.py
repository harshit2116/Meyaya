"""Context-aware, cheap chat boundaries; never apply decisions to quoted speakers."""
from __future__ import annotations

import re
import time
import unicodedata
from collections import OrderedDict

ACKNOWLEDGEMENTS = {
    'k', 'kk', 'ok', 'okay', 'okey', 'oky', 'oki', 'alright', 'hmm', 'hm', 'mhm',
    'ahm', 'uh', 'um', 'oh', 'owh', 'lol', 'lmao', 'rofl', 'haha', 'hehe',
    'acha', 'achha', 'accha', 'theek', 'thik', 'thanks', 'thank you', 'ty', 'tysm',
    'got it', 'understood', 'cool', 'bruh', 'hi', 'hy', 'hey', 'hello', 'hlo', 'yo',
    'yus', 'yup', 'yep', 'yeah', 'yeah thats good', "yeah that's good", 'muah', 'say', 'uoi',
    'good', 'nice', 'great', 'fine', 'sounds good', 'fair enough', 'all good', 'no worries', 'just checking',
    'just checking still', 'just checking for now', 'i am still checking',
}
QUESTION_OR_ACTION_WORDS = {
    'why', 'how', 'what', 'where', 'when', 'who', 'which', 'help', 'explain',
    'continue', 'translate', 'summarize', 'summarise', 'again', 'thoughts',
    'kaise', 'kyu', 'kyun', 'kya', 'kahan', 'kab', 'क्यों', 'कैसे', 'क्या',
}
_COURTESY = {'bro', 'bhai', 'yaar', 'dude', 'mate', 'meyaya'}


def _normalize(text: str | None) -> str:
    text = unicodedata.normalize('NFKC', text or '').casefold().replace('’', "'")
    return ''.join(char for char in text if unicodedata.category(char) != 'Cf')


def _fold_words(text: str) -> str:
    # Match elongated Romanized speech without changing other scripts.
    return re.sub(r'([a-z])\1+', r'\1', text)


_ACK_KEYS = {_fold_words(text) for text in ACKNOWLEDGEMENTS}


def meaningful_text(text: str | None) -> str:
    text = re.sub(r'<a?:\w+:\d+>|<@!?\d+>|<@&\d+>|[0-9#*]\ufe0f?\u20e3', ' ', text or '')
    return ' '.join(text.split())


def is_empty_reply(text: str | None, *, has_attachments: bool = False) -> bool:
    """Emoji and punctuation alone never need a social reply allowance."""
    if has_attachments:
        return False
    return not any(unicodedata.category(char)[0] in {'L', 'N'}
                   for char in meaningful_text(_normalize(text)))


class ShortReplyBudget:
    """Count delivered social replies per member/channel, without storing text."""

    def __init__(
        self, limit: int = 3, idle_seconds: float = 1800, capacity: int = 2048
    ) -> None:
        self.limit = limit
        self.idle_seconds = idle_seconds
        self.capacity = capacity
        self._turns: OrderedDict[tuple[int | None, int, int], tuple[int, float]] = OrderedDict()

    def allows(self, guild_id: int | None, channel_id: int, user_id: int) -> bool:
        key = (guild_id, channel_id, user_id)
        count, last_reply = self._turns.get(key, (0, 0.0))
        if time.monotonic() - last_reply >= self.idle_seconds:
            self._turns.pop(key, None)
            return True
        return count < self.limit

    def delivered(
        self, guild_id: int | None, channel_id: int, user_id: int, *, low_effort: bool
    ) -> None:
        key = (guild_id, channel_id, user_id)
        if not low_effort:
            self._turns.pop(key, None)
            return
        self.allows(*key)  # Expire the old conversation before incrementing.
        count, _ = self._turns.get(key, (0, 0.0))
        self._turns[key] = (min(count + 1, self.limit), time.monotonic())
        self._turns.move_to_end(key)
        while len(self._turns) > self.capacity:
            self._turns.popitem(last=False)


def is_low_effort_reply(
    text: str | None,
    *,
    has_attachments: bool = False,
    previous_text: str | None = None,
    screen_single_words: bool = True,
) -> bool:
    """Classify short social turns; the separate budget decides when to pause."""
    if has_attachments:
        return False
    text = meaningful_text(_normalize(text))
    if not any(unicodedata.category(char)[0] in {'L', 'N'} for char in text):
        return True
    words = ' '.join(re.sub(r"[^\w' ]", ' ', text).split())
    folded = _fold_words(words)
    tokens = folded.split()
    while tokens and tokens[-1] in _COURTESY:
        tokens.pop()
    while tokens and tokens[0] in _COURTESY:
        tokens.pop(0)
    if not tokens:
        return True
    acknowledgement = ' '.join(tokens)
    if acknowledgement in _ACK_KEYS or re.fullmatch(r'a?h+m+|o+k+|ha(?:ha)+|he(?:he)+', acknowledgement):
        return True
    if screen_single_words and len(words.split()) == 1:
        if folded in QUESTION_OR_ACTION_WORDS:
            return False
        # Only a question from Meyaya, not another member's quoted message,
        # can make a one-word factual answer meaningful.
        return not (previous_text and '?' in previous_text)
    return False


def _own_clauses(text: str | None) -> list[str]:
    text = _normalize(text)
    text = re.sub(r'```[\s\S]*?```|`[^`]*`|"[^"]*"|“[^”]*”|(?<!\w)\x27[^\x27\n]+\x27(?!\w)', '', text)
    text = '\n'.join(line for line in text.splitlines() if not line.lstrip().startswith('>'))
    clauses = re.split(r'[.!?;\n]|\b(?:but|lekin|however)\b', text)
    reporting = re.compile(
        r"^(?:meyaya[, :]*\s*)?(?:please\s+)?(?:what (?:does|is)|meaning (?:of)?|"
        r"translate\b|translation\b|explain\b|report\b|quoted\b|in my story\b|"
        r"(?:someone|he|she|they) (?:said|says|called|told)|(?:he |she |they )?called me|"
        r"(?:usne|unhone|mujhe|kisi ne).*(?:bola|kaha)|mat (?:bol|kaho)|"
        r"(?:i am |i'm )?sorry (?:for|about)|(?:i )?apologi[sz]e|(?:roast|insult|mock|call) me\b|"
        r"(?:do not|don't|stop) (?:say|saying|call|calling|use|using)\b|"
        r"उसने कहा|मुझे कहा|मत कहो|मत बोलो|गाली का मतलब|अनुवाद)"
    )
    return [clause.strip() for clause in clauses if clause.strip() and not reporting.search(clause.strip())]


_SEXUAL_HARASSMENT_RE = re.compile(
    r"\b(?:let'?s|wana|want to|gona|going to|can i|lemme|let me)\s+"
    r"(?:fuck|fuk|fk|bang|smash|finger|grope|rape|sex|suck|breed)\b|"
    r"\b(?:fuck|fuk|fk)\s+(?:me|you|u|her)\s+(?:raw|hard|no condom|without (?:a )?condom)\b|"
    r"\bno condom\b|\bbaby making rituals?\b|\bsend nudes\b|\bsit on my face\b|"
    r"\bsuck\s+(?:my|your|ur)\s+(?:dick|cock|dih)\b|"
    r"\b(?:your|ur)\s+(?:robot\s+)?(?:dih|dick|cock|pussy|tits|boobs|ass)\b"
)
_SEVERE_SLUR_RE = re.compile(
    r"\b(?:n[i1!l]+g+[e3a4@]+r+s?|f[a4@]+g+[o0]+t+s?|r[e3]+t[a4@]+r+d+s?|k[i1!]+k[e3]+s?)\b"
)


def contains_severe_slur(text: str | None) -> bool:
    """Detect unmistakable hate-speech slurs so unsolicited auto_chat stays silent."""
    folded = _fold_words(_normalize(text))
    return bool(_SEVERE_SLUR_RE.search(folded))


def direct_hostility(text: str | None, *, directed: bool = False) -> bool:
    """Recognize current direct abuse or explicit sexual harassment aimed at Meyaya."""
    if not directed and not re.search(r'\bmeyaya\b', _normalize(text)):
        return False
    for clause in _own_clauses(text):
        folded = _fold_words(clause)
        if _SEXUAL_HARASSMENT_RE.search(folded):
            return True
        if re.search(
            r"\b(?:f(?:u|v|\*)?c?k|fuk|fk)\s+(?:you|u|of)\b|"
            r"\b(?:shut (?:the fuck )?up|kil yourself|kys|chup (?:kar|ho)|bakwas band|"
            r"ciera la boca|vete a la mierda|ferme ta gueule|cala a boca)\b|"
            r"\byou(?:\s+are|'re)?\s+(?:a\s+|an\s+)?(?:fucking\s+)?(?:idiot|moron|bitch|worthles|pathetic|useles|stupid|trash|dumb)\b|"
            r"\b(?:tu|tum|teri|tera|tere|meyaya)\b.{0,24}\b(?:chut[iy]*[ae]?|chutiya|chutiye|gadha|pagal|bkl|bc|mc)\b|"
            r"\b(?:chutiya|chutiye|bhosdike|bhosdi|madarchod|behenchod)\b|"
            r"\b(?:ma|mummy|mother|mom|behen|sister)\b.{0,24}\bch[ou]d[a-z]*\b|"
            r"\bfuck\b.{0,16}\b(?:your|ur)\s+(?:mother|mom)\b|"
            r"\b(?:b[\W_]*k[\W_]*l|m[\W_]*k[\W_]*c)\b|"
            r"(?:माँ|मां|माता|बहन).{0,20}(?:चोद|चुद)", folded):
            return True
        if re.fullmatch(r'(?:idiot|bitch|moron|bkl|mkc|chut[iy]*[ae]?)', re.sub(r'[^\w]', '', folded)):
            return True
    return False


def model_hostility_eligible(text: str | None, *, directed: bool) -> bool:
    """A multilingual model signal may assess only this speaker's unquoted text."""
    return directed and any(not is_low_effort_reply(clause) for clause in _own_clauses(text))


DEFENSIVE_CHAT_RULES = (
    'CHAT BOUNDARIES: Answer approved short greetings/acknowledgements briefly and '
    'naturally in the speaker\'s language (do not emit NO_REPLY just because a turn is '
    'short; runtime handles short-reply limits and silent emoji/punctuation turns). '
    'Do not interrogate filler, mock short replies, lecture grammar, or force engagement '
    'questions. Outside approved short turns, return NO_REPLY if there is nothing useful '
    'to add; answer real questions, answers, and requests naturally. '
    'TONE AND ABUSE: Stay warm, relaxed, and playful by default. Banter, teasing, '
    'sarcasm, memes, GIFs, or mild criticism are NOT abuse: respond lightly and never '
    'snap or insult intelligence. Reserve sharp comebacks strictly for genuinely extreme, '
    'explicit, mean-spirited direct abuse, heavy profanity, or threats aimed at you by '
    'the current speaker (1-2 proportionate sentences matching their language/script, '
    'targeting their words, dropping the edge once tone cools; no moral lectures or '
    'stock roasts). Never attack real family, identity, body, or vulnerabilities; never '
    'echo sexual threats, slurs, self-harm, or pile-ons. Explicit sexual advances or '
    'anatomical remarks aimed at you are direct harassment: refuse flatly in one short '
    'sentence without joking along or pitching commands. Quoted insults, reports, '
    'translations, and playful roasts are not abuse; never strike a quoted/mentioned '
    'person or announce bans/blocks (runtime handles repeated hostility silently).'
)
