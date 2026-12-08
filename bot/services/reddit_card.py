"""Local Reddit thread parody with bounded text and reusable vector icons."""
from __future__ import annotations

from collections.abc import Callable, Mapping, Sequence
from functools import lru_cache
from io import BytesIO
from pathlib import Path
from typing import cast

from PIL import Image, ImageDraw, ImageFont, ImageOps
from bot.services.card_renderer import font as _raw_font
from bot.services.card_renderer import lines as _raw_lines
from bot.utils.card_text import (
    CUSTOM_EMOJI_RE,
    draw_text,
    measure_text,
    normalize_card_text,
    strip_custom_emojis,
)

type _Font = ImageFont.FreeTypeFont | ImageFont.ImageFont

font = cast(Callable[[int], _Font], _raw_font)
lines = cast(Callable[[ImageDraw.ImageDraw, object, int, int], list[str]], _raw_lines)

BACKGROUND = "#0e1113"
INK = "#eef1f3"
MUTED = "#99adba"
PILL = "#222b30"
ORANGE = "#ff5918"


def subreddit_name(server: object) -> str:
    clean = strip_custom_emojis(normalize_card_text(server))
    name = "".join(c for c in clean if c.isalnum() or c == "_")[:60]
    return "r/Ask" + (name or "Server")


@lru_cache(maxsize=8)
def _bold(size: int) -> _Font:
    for path in ("C:/Windows/Fonts/arialbd.ttf", "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf"):
        if Path(path).exists():
            return ImageFont.truetype(path, size)
    return font(size)


def _portrait(
    image: Image.Image,
    draw: ImageDraw.ImageDraw,
    data: bytes,
    x: int,
    y: int,
    size: int,
    initials: str,
) -> None:
    draw.ellipse((x, y, x + size, y + size), fill=PILL)
    draw_text(draw, (x + size / 2, y + size / 2), initials, font(32), INK, anchor="mm")
    if not data or len(data) > 1024 * 1024:
        return
    try:
        with Image.open(BytesIO(data)) as source:
            if source.width * source.height > 4_000_000:
                return
            source.thumbnail((128, 128))
            art = ImageOps.fit(source.convert("RGB"), (size, size))
        mask = Image.new("L", (size * 3, size * 3))
        ImageDraw.Draw(mask).ellipse((0, 0, size * 3 - 1, size * 3 - 1), fill=255)
        image.paste(art, (x, y), mask.resize((size, size), Image.Resampling.LANCZOS))
    except (OSError, ValueError):
        pass


@lru_cache(maxsize=24)
def _icon(kind: str, color: str = INK, size: int = 38) -> Image.Image:
    # Draw once at 3x resolution for clean outlines without external assets.
    mask = Image.new("RGBA", (144, 144))
    d = ImageDraw.Draw(mask)
    def line(points: Sequence[tuple[float, float]], width: int = 3) -> None:
        d.line([(int(x * 3), int(y * 3)) for x, y in points], fill=color, width=width * 3, joint="curve")
    if kind in ("up", "down", "voted"):
        points = [(6, 23), (24, 4), (42, 23), (31, 23), (31, 44), (17, 44), (17, 23), (6, 23)]
        if kind == "down":
            points = [(x, 48-y) for x, y in points]
        if kind == "voted":
            d.polygon([(x*3, y*3) for x,y in points], fill=color)
        else:
            line(points)
    elif kind == "chat":
        d.ellipse((18, 12, 129, 123), outline=color, width=8)
        line([(13, 35), (7, 44), (24, 40)])
    elif kind == "share":
        line([(5, 40), (8, 24), (28, 13), (28, 4), (44, 20), (28, 35), (28, 26), (15, 29), (5, 40)])
    elif kind == "award":
        d.ellipse((24, 6, 117, 105), outline=color, width=8)
        line([(13, 30), (6, 44), (17, 40), (22, 47), (26, 34)])
        line([(32, 29), (42, 44), (31, 40), (27, 47), (23, 35)])
    elif kind == "dots":
        for x in (8, 24, 40):
            d.ellipse((x*3, 65, x*3+12, 77), fill=color)
    return mask.resize((size, size), Image.Resampling.LANCZOS)


def _stamp(
    image: Image.Image,
    kind: str,
    x: int,
    y: int,
    color: str = INK,
    size: int = 38,
) -> None:
    art = _icon(kind, color, size)
    image.paste(art, (x, y), art)


def _count(value: int) -> str:
    value = max(0, min(999999, int(value)))
    return f"{value / 1000:.1f}K" if value >= 1000 else str(value)


def _fit(draw: ImageDraw.ImageDraw, text: str, face: _Font, width: int) -> str:
    text = normalize_card_text(text)
    while text and measure_text(draw, text, face) > width:
        text = text[:-1]
    return text


_HEADLINE_EMOJI_SIZE = 46


def _decode_emoji(data: bytes, size: int = _HEADLINE_EMOJI_SIZE) -> Image.Image | None:
    if not data or len(data) > 512 * 1024:
        return None
    try:
        with Image.open(BytesIO(data)) as source:
            if source.width * source.height > 4_000_000:
                return None
            source.thumbnail((128, 128))
            return ImageOps.contain(source.convert("RGBA"), (size, size), Image.Resampling.LANCZOS)
    except (OSError, ValueError):
        return None


def _tokenize_headline(
    raw_post: str,
    emoji_images: Mapping[str, Image.Image],
) -> list[tuple[str, str]]:
    """Split a Reddit post into normalized words and renderable custom emoji IDs."""
    tokens: list[tuple[str, str]] = []
    pos = 0
    for match in CUSTOM_EMOJI_RE.finditer(raw_post):
        before = normalize_card_text(raw_post[pos : match.start()])
        for word in before.split():
            tokens.append(("text", word))
        eid = match.group(2)
        if eid in emoji_images:
            tokens.append(("emoji", eid))
        pos = match.end()
    tail = normalize_card_text(raw_post[pos:])
    for word in tail.split():
        tokens.append(("text", word))
    return tokens


def _wrap_headline_tokens(
    draw: ImageDraw.ImageDraw,
    tokens: Sequence[tuple[str, str]],
    face: _Font,
    emoji_images: Mapping[str, Image.Image],
    max_width: int,
) -> list[list[tuple[str, str]]]:
    """Wrap headline words and inline custom emoji images to ``max_width`` pixels."""
    if not tokens:
        return []
    space_w = max(8.0, measure_text(draw, " ", face))
    rows: list[list[tuple[str, str]]] = []
    current: list[tuple[str, str]] = []
    current_w = 0.0

    def _split_word(word: str) -> list[str]:
        parts: list[str] = []
        remaining = word
        while remaining:
            if measure_text(draw, remaining, face) <= max_width or len(remaining) <= 1:
                parts.append(remaining)
                break
            low, high = 1, len(remaining)
            while low < high:
                mid = (low + high + 1) // 2
                if measure_text(draw, remaining[:mid], face) <= max_width:
                    low = mid
                else:
                    high = mid - 1
            parts.append(remaining[:low])
            remaining = remaining[low:]
        return parts

    expanded: list[tuple[str, str]] = []
    for kind, val in tokens:
        if kind == "text" and measure_text(draw, val, face) > max_width:
            for part in _split_word(val):
                expanded.append(("text", part))
        else:
            expanded.append((kind, val))

    for kind, val in expanded:
        tok_w = float(emoji_images[val].width) if kind == "emoji" else measure_text(draw, val, face)
        gap = 0.0
        if current:
            prev_kind = current[-1][0]
            gap = 8.0 if (prev_kind == "emoji" and kind == "emoji") else space_w
        if current and current_w + gap + tok_w > max_width:
            rows.append(current)
            current = [(kind, val)]
            current_w = tok_w
        else:
            current.append((kind, val))
            current_w += gap + tok_w
    if current:
        rows.append(current)
    return rows


def _actions(image: Image.Image, draw: ImageDraw.ImageDraw, x: int, y: int, votes: int) -> None:
    _stamp(image, "voted", x, y, ORANGE)
    draw.text((x+61, y+3), _count(votes), font=font(30), fill=INK)
    _stamp(image, "down", x+163, y)
    for kind, text, dx in (("chat", "Reply", 263), ("award", "Award", 459), ("share", "Share", 664)):
        _stamp(image, kind, x+dx, y)
        draw.text((x+dx+55, y+5), text, font=font(28), fill=INK)
    _stamp(image, "dots", x+862, y, size=34)


def render_reddit(
    server: object,
    username: object,
    post: object,
    comment: object = "",
    author_avatar: bytes = b"",
    meyaya_avatar: bytes = b"",
    votes: int = 3200,
    replies: int = 1900,
    *,
    op_comment: object = "",
    server_icon: bytes = b"",
    comment_votes: int = 1200,
    op_votes: int = 642,
    custom_emojis: Mapping[str, bytes] | None = None,
) -> bytes:
    username_text = strip_custom_emojis(normalize_card_text(username))[:50] or "member"
    raw_post = " ".join(str(post).split())[:300]
    comment_text = strip_custom_emojis(normalize_card_text(comment))[:400]
    op_comment_text = strip_custom_emojis(normalize_card_text(op_comment))[:400] if comment_text else ""
    emoji_images: dict[str, Image.Image] = {}
    if custom_emojis:
        for eid, raw in custom_emojis.items():
            decoded = _decode_emoji(raw, _HEADLINE_EMOJI_SIZE)
            if decoded is not None:
                emoji_images[str(eid)] = decoded
    measure = ImageDraw.Draw(Image.new("RGB", (1, 1)))
    headline_face = _bold(46)
    headline_tokens = _tokenize_headline(raw_post, emoji_images)
    post_token_rows = _wrap_headline_tokens(measure, headline_tokens, headline_face, emoji_images, 1180)
    comment_rows = lines(measure, comment_text, 38, 1040) if comment_text else []
    op_rows = lines(measure, op_comment_text, 38, 1000) if op_comment_text else []
    pills_y = 194 + max(1, len(post_token_rows)) * 57 + 43
    divider_y = pills_y + 118
    comment_y = divider_y + 92
    actions_y = comment_y + 76 + len(comment_rows)*51 + 34
    op_y = actions_y + 90
    op_actions_y = op_y + 76 + len(op_rows)*51 + 34
    height = (op_actions_y+104 if op_rows else actions_y+104 if comment_rows else divider_y+48)
    image = Image.new("RGB", (1300, height), BACKGROUND)
    draw = ImageDraw.Draw(image)
    draw.rounded_rectangle((20, 26, 1280, height-26), radius=20, outline="#344149", width=1)
    server_initial = (strip_custom_emojis(normalize_card_text(server)).strip()[:1] or "S").upper()
    _portrait(image, draw, server_icon, 56, 54, 108, server_initial)
    draw_text(draw, (193, 64), _fit(draw, subreddit_name(server), _bold(44), 970), _bold(44), INK)
    draw_text(draw, (200, 123), f"u/{username_text}  ·  just now", font(31), MUTED)
    _stamp(image, "dots", 1184, 65, MUTED, 40)
    # Render bold Reddit headline with inline custom Discord emojis and Unicode fallback.
    y = 194
    space_w = max(8.0, measure_text(draw, " ", headline_face))
    for token_row in post_token_rows:
        cursor = 58.0
        for idx, (kind, val) in enumerate(token_row):
            if idx > 0:
                prev_kind = token_row[idx - 1][0]
                cursor += 8.0 if (prev_kind == "emoji" and kind == "emoji") else space_w
            if kind == "emoji":
                art = emoji_images[val]
                ey = y + 3 + (_HEADLINE_EMOJI_SIZE - art.height) // 2
                image.paste(art, (round(cursor), ey), art)
                cursor += float(art.width)
            else:
                draw_text(draw, (cursor, y), val, headline_face, INK)
                cursor += measure_text(draw, val, headline_face)
        y += 57
    for left, right in ((58,329), (350,555), (576,784)):
        draw.rounded_rectangle((left,pills_y,right,pills_y+77), radius=39, fill=PILL)
    _stamp(image, "up", 89, pills_y+18)
    draw.text((148,pills_y+20), _count(votes), font=font(32), fill=INK)
    draw.line((239,pills_y+23,239,pills_y+55), fill="#64737d", width=2)
    _stamp(image,"down",266,pills_y+18)
    _stamp(image,"chat",381,pills_y+18)
    draw.text((442,pills_y+20),_count(replies) if comment_text else "0",font=font(32),fill=INK)
    _stamp(image,"share",609,pills_y+18)
    draw.text((668,pills_y+20),"Share",font=font(32),fill=INK)
    draw.line((58,divider_y,1241,divider_y),fill="#344149",width=2)
    if comment_text:
        draw.text((58,divider_y+25),"Top comment",font=font(34),fill=MUTED)
        draw.line((289,divider_y+42,300,divider_y+53,310,divider_y+42),fill=MUTED,width=3)
        _portrait(image,draw,meyaya_avatar,58,comment_y,94,"M")
        draw.text((178,comment_y+15),"u/Meyaya",font=_bold(34),fill=INK)
        badge_x = 178 + int(draw.textlength("u/Meyaya",font=_bold(34))) + 24
        draw.rounded_rectangle((badge_x,comment_y+17,badge_x+76,comment_y+55),radius=13,fill="#ff9fce")
        draw.text((badge_x+12,comment_y+20),"APP",font=_bold(26),fill=BACKGROUND)
        draw.text((badge_x+99,comment_y+20),"·  just now",font=font(29),fill=MUTED)
        for index,row in enumerate(comment_rows):
            draw_text(draw,(178,comment_y+76+index*51),row,font(38),INK)
        draw.line((104,comment_y+116,104,actions_y+76),fill="#50616b",width=2)
        _actions(image,draw,178,actions_y,comment_votes)
    if op_comment_text:
        _portrait(image,draw,author_avatar,98,op_y,90,"U")
        handle = _fit(draw,"u/"+username_text,_bold(34),650)
        draw_text(draw,(218,op_y+15),handle,_bold(34),INK)
        badge_x = 218 + int(measure_text(draw,handle,_bold(34))) + 20
        draw.text((badge_x,op_y+20),"OP",font=_bold(26),fill="#6da9ff")
        draw.text((badge_x+65,op_y+20),"·  just now",font=font(29),fill=MUTED)
        for index,row in enumerate(op_rows):
            draw_text(draw,(218,op_y+76+index*51),row,font(38),INK)
        draw.line((146,op_y+114,146,op_actions_y+52),fill="#50616b",width=2)
        _actions(image,draw,218,op_actions_y,op_votes)
    output = BytesIO()
    image.save(output,format="PNG",compress_level=1)
    return output.getvalue()
