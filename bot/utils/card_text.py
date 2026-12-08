"""Shared Unicode normalization and glyph-fallback drawing for Pillow cards."""

from __future__ import annotations

from functools import lru_cache
from pathlib import Path
import re
from typing import Any
import unicodedata

from PIL import ImageDraw, ImageFont

type CardFont = ImageFont.FreeTypeFont | ImageFont.ImageFont

CUSTOM_EMOJI_RE = re.compile(r"<a?:([A-Za-z0-9_]{1,32}):(\d{15,22})>")
_INVISIBLE_RE = re.compile(r"[\u200b-\u200f\u202a-\u202e\u2060\ufeff\ufe0e\ufe0f]")

# Small-caps Latin letters used heavily in Discord display names (not folded by NFKC).
_SMALL_CAPS_MAP = str.maketrans(
    {
        "ᴀ": "A",
        "ʙ": "B",
        "ᴄ": "C",
        "ᴅ": "D",
        "ᴇ": "E",
        "ꜰ": "F",
        "ɢ": "G",
        "ʜ": "H",
        "ɪ": "I",
        "ᴊ": "J",
        "ᴋ": "K",
        "ʟ": "L",
        "ᴍ": "M",
        "ɴ": "N",
        "ᴏ": "O",
        "ᴘ": "P",
        "ǫ": "Q",
        "ʀ": "R",
        "ꜱ": "S",
        "ᴛ": "T",
        "ᴜ": "U",
        "ᴠ": "V",
        "ᴡ": "W",
        "ʏ": "Y",
        "ᴢ": "Z",
    }
)

_SYMBOL_FONT_PATHS: tuple[str, ...] = (
    "C:/Windows/Fonts/seguisym.ttf",
    "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
    "/usr/share/fonts/truetype/noto/NotoSansSymbols2-Regular.ttf",
    "/usr/share/fonts/truetype/noto/NotoSansSymbols-Regular.ttf",
    "/usr/share/fonts/truetype/unifont/unifont.ttf",
)


def normalize_card_text(value: object) -> str:
    """Fold styled Unicode alphabets (math bold/italic, fullwidth, small caps) into clean text."""
    text = unicodedata.normalize("NFKC", str(value))
    text = text.translate(_SMALL_CAPS_MAP)
    return _INVISIBLE_RE.sub("", text)


def strip_custom_emojis(text: str, *, keep_name: bool = False) -> str:
    """Remove raw Discord custom emoji tags or replace them with readable :name: labels."""
    if keep_name:
        cleaned = CUSTOM_EMOJI_RE.sub(r":\1:", text)
    else:
        cleaned = CUSTOM_EMOJI_RE.sub("", text)
    return " ".join(cleaned.split())


@lru_cache(maxsize=32)
def _symbol_fallback_fonts(size: int) -> tuple[CardFont, ...]:
    """Load available symbol-capable TrueType fonts for decorative glyphs like ☆, ★, ♡, ✦."""
    clamped = max(8, int(size))
    loaded: list[CardFont] = []
    for path in _SYMBOL_FONT_PATHS:
        if Path(path).is_file():
            try:
                loaded.append(ImageFont.truetype(path, clamped))
            except OSError:
                continue
    return tuple(loaded)


def symbol_fallback_font(size: int) -> CardFont | None:
    """Return the preferred symbol-capable fallback font for ``size``."""
    fonts = _symbol_fallback_fonts(size)
    return fonts[0] if fonts else None


def _font_ascent(face: CardFont) -> int:
    getmetrics = getattr(face, "getmetrics", None)
    if callable(getmetrics):
        try:
            ascent, _ = getmetrics()
            return int(ascent)
        except (TypeError, ValueError):
            pass
    return _font_size(face)


def _font_identity(face: CardFont) -> str:
    path = getattr(face, "path", None)
    if isinstance(path, (str, Path)):
        return str(path)
    return f"mem:{id(face)}"


def _font_size(face: CardFont) -> int:
    size = getattr(face, "size", 24)
    return int(size) if isinstance(size, (int, float)) and size > 0 else 24


@lru_cache(maxsize=64)
def _notdef_signature(font_path: str) -> bytes | None:
    if not font_path or font_path.startswith("mem:"):
        return None
    try:
        probe = ImageFont.truetype(font_path, 24)
        return bytes(probe.getmask("\uffff"))
    except OSError:
        return None


@lru_cache(maxsize=2048)
def _path_has_glyph(font_path: str, ch: str) -> bool:
    if ch.isspace():
        return True
    try:
        probe = ImageFont.truetype(font_path, 24)
        mask = probe.getmask(ch)
        if mask.getbbox() is None:
            return False
        notdef = _notdef_signature(font_path)
        if notdef is not None and bytes(mask) == notdef:
            return False
        return True
    except OSError:
        return True


def font_has_glyph(face: CardFont, ch: str) -> bool:
    """Return True if the font renders a real glyph for ``ch`` rather than a missing-glyph box."""
    if ch.isspace():
        return True
    ident = _font_identity(face)
    if ident.startswith("mem:"):
        return ord(ch) < 128
    return _path_has_glyph(ident, ch)


def split_font_runs(
    text: str,
    primary: CardFont,
    *,
    allow_fallback: bool = True,
) -> list[tuple[str, CardFont]]:
    """Split normalized text into contiguous font runs, falling back for symbols and dropping tofu."""
    cleaned = normalize_card_text(text)
    if not cleaned:
        return []
    fallbacks = _symbol_fallback_fonts(_font_size(primary)) if allow_fallback else ()
    runs: list[tuple[str, CardFont]] = []
    buf: list[str] = []
    active: CardFont | None = None

    for ch in cleaned:
        chosen: CardFont | None = None
        if font_has_glyph(primary, ch):
            chosen = primary
        else:
            for fb in fallbacks:
                if font_has_glyph(fb, ch):
                    chosen = fb
                    break
        if chosen is None:
            continue
        if active is not None and chosen is not active and buf:
            runs.append(("".join(buf), active))
            buf = []
        active = chosen
        buf.append(ch)

    if buf and active is not None:
        runs.append(("".join(buf), active))
    return runs


def measure_text(
    draw: ImageDraw.ImageDraw,
    text: str,
    primary: CardFont,
    *,
    allow_fallback: bool = True,
) -> float:
    """Measure rendered width across primary and symbol-fallback font runs."""
    return sum(
        float(draw.textlength(chunk, font=face))
        for chunk, face in split_font_runs(text, primary, allow_fallback=allow_fallback)
    )


def draw_text(
    draw: ImageDraw.ImageDraw,
    xy: tuple[float, float],
    text: str,
    primary: CardFont,
    fill: Any,
    *,
    anchor: str | None = None,
    allow_fallback: bool = True,
) -> None:
    """Draw text with automatic symbol-font fallback so ☆ and special names never render as squares."""
    runs = split_font_runs(text, primary, allow_fallback=allow_fallback)
    if not runs:
        return
    if len(runs) == 1:
        chunk, face = runs[0]
        if anchor is not None:
            draw.text(xy, chunk, font=face, fill=fill, anchor=anchor)
        else:
            draw.text(xy, chunk, font=face, fill=fill)
        return

    x, y = float(xy[0]), float(xy[1])
    total_w = sum(float(draw.textlength(chunk, font=face)) for chunk, face in runs)
    if anchor and anchor.startswith("m"):
        x -= total_w / 2.0
    elif anchor and anchor.startswith("r"):
        x -= total_w

    v_anchor = "l" + anchor[1] if anchor and len(anchor) == 2 else None
    align_baseline = v_anchor is None or v_anchor[1] in ("a", "t")
    primary_ascent = _font_ascent(primary)
    cursor = x
    for chunk, face in runs:
        y_draw = y + (primary_ascent - _font_ascent(face)) if (align_baseline and face is not primary) else y
        if v_anchor is not None:
            draw.text((cursor, y_draw), chunk, font=face, fill=fill, anchor=v_anchor)
        else:
            draw.text((cursor, y_draw), chunk, font=face, fill=fill)
        cursor += float(draw.textlength(chunk, font=face))
