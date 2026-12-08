"""Celestial Velvet & Rose-Gold Archive renderer for Meyaya marriage cards."""

from __future__ import annotations

from datetime import datetime
from functools import lru_cache
from io import BytesIO
import math
from pathlib import Path
import unicodedata

from PIL import Image, ImageChops, ImageDraw, ImageFilter, ImageFont, ImageOps

from bot.services.aura_archive import _asset, _serif, _spark
from bot.services.card_renderer import CardFont, font
from bot.services.marriage import MarriageMilestone, format_registry_number, milestone_for_days
from bot.utils.card_text import draw_text, measure_text, normalize_card_text

ASSETS_DIR = Path(__file__).resolve().parents[1] / "assets" / "marriage"

CERT_SIZE = (1600, 920)
PROPOSAL_SIZE = (1600, 840)
VOW_SIZE = (1600, 860)

PORTRAIT_SIZE = 304
PINK = "#f196b6"
ROSE_GOLD = "#e9bca8"
BLUE = "#a4b9f6"
IVORY = "#fae7f2"
SOFT_MUTED = "#c2a5bc"
DEEP_VELVET = "#120f18"
PANEL_VELVET = "#1c1622"


def _clean_text(value: str, limit: int = 80) -> str:
    """Normalize styled Unicode letters, strip control characters, and collapse whitespace."""
    normalized = normalize_card_text(value)
    cleaned = "".join(
        ch for ch in normalized if unicodedata.category(ch) not in {"Mn", "Cf", "Cc"}
    )
    return " ".join(cleaned.split())[:limit].strip()


@lru_cache(maxsize=24)
def _serif_italic(size: int) -> CardFont:
    for path in (
        "C:/Windows/Fonts/georgiai.ttf",
        "/usr/share/fonts/truetype/dejavu/DejaVuSerif-Italic.ttf",
    ):
        if Path(path).is_file():
            return ImageFont.truetype(path, size)
    return _serif(size)


def _pick_font(text: str, size: int, *, serif: bool = False, italic: bool = False) -> CardFont:
    # Fall back to the broad-script UI font for CJK or non-Latin display names.
    if (serif or italic) and all(ord(ch) < 0x3000 for ch in text):
        return _serif_italic(size) if italic else _serif(size)
    return font(size)


def _fit_single_line(
    draw: ImageDraw.ImageDraw,
    text: str,
    max_width: int,
    size: int,
    *,
    minimum: int = 18,
    serif: bool = True,
    italic: bool = False,
) -> tuple[CardFont, str]:
    text = normalize_card_text(text)
    chosen = _pick_font(text, size, serif=serif, italic=italic)
    cur = size
    while cur > minimum and measure_text(draw, text, chosen) > max_width:
        cur -= 2
        chosen = _pick_font(text, cur, serif=serif, italic=italic)
    out = text
    while len(out) > 2 and measure_text(draw, out, chosen) > max_width:
        out = out[:-2].rstrip() + "..."
    return chosen, out


def _wrap_lines(
    draw: ImageDraw.ImageDraw,
    text: str,
    chosen: CardFont,
    max_width: int,
) -> list[str]:
    words = normalize_card_text(text).split()
    if not words:
        return []
    lines: list[str] = []
    current = ""
    for word in words:
        candidate = f"{current} {word}".strip() if current else word
        if current and measure_text(draw, candidate, chosen) > max_width:
            lines.append(current)
            current = word
        else:
            current = candidate
    if current:
        lines.append(current)
    # Break any single oversized token cleanly so it never overflows the box.
    safe_lines: list[str] = []
    for line in lines:
        if measure_text(draw, line, chosen) <= max_width:
            safe_lines.append(line)
            continue
        piece = ""
        for ch in line:
            if piece and measure_text(draw, piece + ch, chosen) > max_width:
                safe_lines.append(piece)
                piece = ch
            else:
                piece += ch
        if piece:
            safe_lines.append(piece)
    return safe_lines


def _draw_wrapped(
    draw: ImageDraw.ImageDraw,
    box: tuple[int, int, int, int],
    text: str,
    start_size: int,
    color: str,
    *,
    minimum: int = 20,
    serif: bool = False,
    italic: bool = False,
    line_gap: int = 9,
    center_y: bool = False,
) -> int:
    """Draw word-wrapped text inside (x, y, width, height) and return bottom y."""
    x, y, width, height = box
    size = start_size
    while True:
        chosen = _pick_font(text, size, serif=serif, italic=italic)
        lines = _wrap_lines(draw, text, chosen, width)
        line_h = size + line_gap
        if size <= minimum or len(lines) * line_h <= height:
            break
        size -= 2

    line_h = size + line_gap
    max_lines = max(1, height // line_h)
    truncated = len(lines) > max_lines
    lines = lines[:max_lines]
    if truncated and lines:
        last = lines[-1]
        while len(last) > 2 and measure_text(draw, last + "...", chosen) > width:
            last = last[:-1].rstrip()
        lines[-1] = last + "..."

    total_h = len(lines) * line_h - line_gap
    top_y = y + max(0, (height - total_h) // 2) if center_y else y
    for idx, line in enumerate(lines):
        draw_text(draw, (x, top_y + idx * line_h), line, chosen, color)
    return top_y + max(0, total_h)


def _flower(draw: ImageDraw.ImageDraw, x: float, y: float, r: float, color: str) -> None:
    for i in range(5):
        angle = i * math.tau / 5
        cx = x + math.sin(angle) * r * 0.54
        cy = y + math.cos(angle) * r * 0.54
        draw.ellipse((cx - r * 0.33, cy - r * 0.33, cx + r * 0.33, cy + r * 0.33), fill=color)
    draw.ellipse((x - 3.5, y - 3.5, x + 3.5, y + 3.5), fill="#332237")


def _corner_filigree(
    draw: ImageDraw.ImageDraw,
    x0: int,
    y0: int,
    x1: int,
    y1: int,
    color: str = "#b08aa0",
) -> None:
    arm = 22
    # Top-left
    draw.line((x0, y0 + arm, x0, y0, x0 + arm, y0), fill=color, width=2)
    # Top-right
    draw.line((x1 - arm, y0, x1, y0, x1, y0 + arm), fill=color, width=2)
    # Bottom-left
    draw.line((x0, y1 - arm, x0, y1, x0 + arm, y1), fill=color, width=2)
    # Bottom-right
    draw.line((x1 - arm, y1, x1, y1, x1, y1 - arm), fill=color, width=2)


@lru_cache(maxsize=4)
def _emblem_rings(size: tuple[int, int]) -> Image.Image:
    path = ASSETS_DIR / "celestial-rings.png"
    with Image.open(path) as art:
        return ImageOps.contain(art.convert("RGBA"), size, Image.Resampling.LANCZOS)


@lru_cache(maxsize=4)
def _emblem_seal(size: int) -> Image.Image:
    path = ASSETS_DIR / "wax-seal.png"
    with Image.open(path) as art:
        return ImageOps.contain(art.convert("RGBA"), (size, size), Image.Resampling.LANCZOS)


@lru_cache(maxsize=4)
def _circle_mask(size: int) -> Image.Image:
    scale = 3
    mask = Image.new("L", (size * scale, size * scale), 0)
    ImageDraw.Draw(mask).ellipse((0, 0, size * scale - 1, size * scale - 1), fill=255)
    return mask.resize((size, size), Image.Resampling.LANCZOS)


@lru_cache(maxsize=1)
def _panel_mask() -> Image.Image:
    mask = Image.new("L", (470, 248), 0)
    ImageDraw.Draw(mask).rounded_rectangle((0, 0, 469, 247), radius=20, fill=165)
    fade = Image.new("L", (470, 1))
    fade.putdata([round(255 * min(1.0, max(0.0, (470 - x) / 110.0))) for x in range(470)])
    return ImageChops.multiply(mask, fade.resize(mask.size))


@lru_cache(maxsize=4)
def _soft_glow(diameter: int, color: tuple[int, int, int], peak_alpha: int) -> Image.Image:
    glow = Image.new("RGBA", (diameter, diameter), (0, 0, 0, 0))
    draw = ImageDraw.Draw(glow)
    center = diameter // 2
    steps = 18
    for i in range(steps, 0, -1):
        frac = i / steps
        rad = round(center * frac)
        alpha = round(peak_alpha * ((1.0 - frac) ** 1.8) / 2.2)
        if alpha <= 0:
            continue
        draw.ellipse(
            (center - rad, center - rad, center + rad, center + rad),
            fill=(color[0], color[1], color[2], alpha),
        )
    return glow.filter(ImageFilter.GaussianBlur(diameter * 0.08))


def _paste_with_shadow(base: Image.Image, fg: Image.Image, x: int, y: int) -> None:
    alpha = fg.getchannel("A")
    shadow = Image.new("RGBA", fg.size, (8, 5, 12, 0))
    shadow.putalpha(alpha.point(lambda v: round(v * 0.48)))
    shadow = shadow.filter(ImageFilter.GaussianBlur(8))
    base.alpha_composite(shadow, (x + 4, y + 7))
    base.alpha_composite(fg, (x, y))


def _make_base_canvas(size: tuple[int, int]) -> Image.Image:
    w, h = size
    strip = Image.new("RGB", (1, h))
    strip.putdata(
        [
            (
                round(25 - 8 * math.sin(y / h * math.pi)),
                round(19 - 6 * math.sin(y / h * math.pi)),
                round(31 - 8 * math.sin(y / h * math.pi)),
            )
            for y in range(h)
        ]
    )
    canvas = strip.resize(size).convert("RGBA")
    draw = ImageDraw.Draw(canvas)
    draw.rounded_rectangle(
        (26, 26, w - 26, h - 26),
        radius=28,
        fill=DEEP_VELVET,
        outline="#9d7b94",
        width=2,
    )
    draw.rounded_rectangle(
        (40, 40, w - 40, h - 40),
        radius=22,
        outline="#3b2b40",
        width=1,
    )
    _corner_filigree(draw, 48, 48, w - 48, h - 48, "#8a6882")
    # Soft celestial nebula wash in the center
    canvas.alpha_composite(_soft_glow(520, (241, 150, 182), 54), (w // 2 - 260, 60))
    canvas.alpha_composite(_soft_glow(420, (164, 185, 246), 40), (w // 2 - 80, 120))
    # Tiny distant starlight specks along upper vault
    star_points = (
        (160, 170, 5, "#6b5472"),
        (615, 158, 7, "#8e7091"),
        (985, 162, 6, "#7b89b8"),
        (1440, 174, 5, "#6a75a1"),
        (665, 452, 6, "#9e758d"),
        (935, 448, 6, "#8695c4"),
    )
    for sx, sy, sr, sc in star_points:
        _spark(draw, sx, sy, sr, sc)
    return canvas


def _draw_masthead(
    draw: ImageDraw.ImageDraw,
    w: int,
    title: str,
    subtitle: str,
    right_top: str,
    right_bottom: str,
    *,
    rule_start: int = 620,
    rule_end: int = 990,
) -> None:
    _flower(draw, 92, 92, 23, PINK)
    draw.text((138, 64), title, font=font(27), fill=IVORY)
    draw.text((139, 102), subtitle, font=font(15), fill=SOFT_MUTED)
    _spark(draw, rule_start - 16, 82, 8, "#8e6b84")
    draw.line((rule_start, 82, rule_end, 82), fill="#7f5e77", width=1)
    _spark(draw, rule_end + 16, 82, 8, "#7b8bb8")
    draw.text((w - 114, 67), right_top, font=font(16), anchor="ra", fill=BLUE)
    draw.text((w - 114, 97), right_bottom, font=font(14), anchor="ra", fill=ROSE_GOLD)
    _spark(draw, w - 84, 77, 10, PINK)


def _draw_portrait(
    canvas: Image.Image,
    avatar_bytes: bytes,
    name: str,
    cx: int,
    cy: int,
    size: int,
    ring_color: str,
    *,
    with_backdrop: bool = True,
    mirrored: bool = False,
) -> None:
    art = _asset(avatar_bytes) if avatar_bytes else None
    initial = (name[:1] or "?").upper()
    if art is None:
        art = Image.new("RGBA", (size, size), "#271e30")
        ImageDraw.Draw(art).text(
            (size // 2, size // 2),
            initial,
            font=_pick_font(initial, round(size * 0.36), serif=True),
            anchor="mm",
            fill=ring_color,
        )

    draw = ImageDraw.Draw(canvas)
    if with_backdrop:
        panel = ImageOps.fit(art, (470, 248), Image.Resampling.LANCZOS).filter(
            ImageFilter.GaussianBlur(5)
        )
        wash = Image.new("RGBA", panel.size, ring_color)
        panel = Image.blend(panel.convert("RGBA"), wash, 0.44)
        mask = ImageOps.mirror(_panel_mask()) if mirrored else _panel_mask()
        panel_x = 104 if not mirrored else canvas.width - 104 - 470
        panel_y = cy - 124
        side_x = 64 if not mirrored else canvas.width - 148
        tile_fill = "#2d2033" if not mirrored else "#232840"
        draw.rounded_rectangle((side_x, panel_y + 12, side_x + 84, panel_y + 114), radius=14, fill=tile_fill)
        draw.rounded_rectangle((side_x, panel_y + 168, side_x + 76, panel_y + 236), radius=13, fill=tile_fill)
        canvas.paste(panel, (panel_x, panel_y), mask)

    # Outer soft halo
    r_rgb = tuple(int(ring_color.lstrip("#")[i : i + 2], 16) for i in (0, 2, 4))
    halo_d = size + 90
    canvas.alpha_composite(
        _soft_glow(halo_d, (r_rgb[0], r_rgb[1], r_rgb[2]), 72),
        (cx - halo_d // 2, cy - halo_d // 2),
    )

    fitted = ImageOps.fit(art.convert("RGBA"), (size, size), Image.Resampling.LANCZOS)
    x0 = cx - size // 2
    y0 = cy - size // 2
    # Subtle drop shadow behind portrait
    shadow = Image.new("RGBA", (size + 24, size + 24), (0, 0, 0, 0))
    ImageDraw.Draw(shadow).ellipse((12, 12, size + 12, size + 12), fill=(6, 4, 10, 145))
    shadow = shadow.filter(ImageFilter.GaussianBlur(8))
    canvas.alpha_composite(shadow, (x0 - 12, y0 - 8))

    canvas.paste(fitted, (x0, y0), _circle_mask(size))

    # Crisp double concentric celestial ring
    draw = ImageDraw.Draw(canvas)
    draw.ellipse((x0 - 4, y0 - 4, x0 + size + 4, y0 + size + 4), outline=ring_color, width=4)
    draw.ellipse((x0 - 12, y0 - 12, x0 + size + 12, y0 + size + 12), outline="#57415c", width=1)
    # Orbiting starlight accents on the outer ring
    spark_x = cx - size // 2 - 14 if not mirrored else cx + size // 2 + 14
    _spark(draw, spark_x, cy - size // 3, 9, ring_color)


def _draw_constellation_arc(draw: ImageDraw.ImageDraw, left_x: int, right_x: int, cy: int) -> None:
    """Draw a delicate dotted starlight arc behind the central rings."""
    steps = 17
    for i in range(steps + 1):
        t = i / steps
        px = left_x + (right_x - left_x) * t
        py = cy - math.sin(t * math.pi) * 34
        r = 2.6 if i % 4 == 0 else 1.5
        col = ROSE_GOLD if i % 2 == 0 else BLUE
        draw.ellipse((px - r, py - r, px + r, py + r), fill=col)


def _draw_milestone_pill(
    draw: ImageDraw.ImageDraw,
    cx: int,
    cy: int,
    milestone: MarriageMilestone,
) -> None:
    label = f"STAGE {milestone.roman}  ·  {milestone.title.upper()}"
    pill_font = font(14)
    text_w = draw.textlength(label, font=pill_font)
    pad_x = 22
    half_w = round(text_w / 2) + pad_x
    draw.rounded_rectangle(
        (cx - half_w, cy - 17, cx + half_w, cy + 17),
        radius=17,
        fill="#231a2c",
        outline=milestone.accent_hex,
        width=1,
    )
    draw.text((cx, cy), label, font=pill_font, anchor="mm", fill=milestone.accent_hex)


def _format_date(value: datetime) -> str:
    return value.strftime("%b %d, %Y").replace(" 0", " ")


def _encode_png(image: Image.Image) -> bytes:
    buf = BytesIO()
    image.convert("RGB").save(buf, format="PNG", optimize=True)
    return buf.getvalue()


@lru_cache(maxsize=1)
def _certificate_base() -> Image.Image:
    canvas = _make_base_canvas(CERT_SIZE)
    draw = ImageDraw.Draw(canvas)
    draw.rounded_rectangle(
        (54, 594, 1546, 856),
        radius=24,
        fill=PANEL_VELVET,
        outline="#8e6f88",
        width=2,
    )
    draw.line((96, 634, 96, 818), fill=PINK, width=3)
    draw.line((908, 624, 908, 826), fill="#4f3b54", width=1)
    _spark(draw, 96, 616, 11, PINK)
    return canvas


def render_marriage_certificate(
    avatar_one: bytes,
    avatar_two: bytes,
    name_one: str,
    name_two: str,
    *,
    marriage_id: int,
    married_at: datetime,
    days_together: int,
    next_anniversary: datetime,
    days_until_anniversary: int,
    anniversary_progress_pct: int,
    headline_note: str | None = None,
    just_married: bool = False,
) -> bytes:
    """Render the 1600x920 Celestial Velvet & Rose-Gold Official Marriage Certificate."""
    canvas = _certificate_base().copy()
    draw = ImageDraw.Draw(canvas)

    clean_one = _clean_text(name_one, 36) or "Spouse One"
    clean_two = _clean_text(name_two, 36) or "Spouse Two"
    milestone = milestone_for_days(days_together)
    serial = format_registry_number(marriage_id)

    _draw_masthead(
        draw,
        CERT_SIZE[0],
        "MEYAYA / MARRIAGE ARCHIVE",
        "OFFICIAL CERTIFICATE OF CELESTIAL UNION",
        "M E Y A Y A",
        f"REGISTRY {serial}",
        rule_start=655,
        rule_end=1010,
    )

    _draw_constellation_arc(draw, 520, 1080, 326)
    _draw_portrait(canvas, avatar_one, clean_one, 355, 324, PORTRAIT_SIZE, PINK, mirrored=False)
    _draw_portrait(canvas, avatar_two, clean_two, 1245, 324, PORTRAIT_SIZE, BLUE, mirrored=True)

    # Central bespoke intertwined wedding rings emblem
    rings = _emblem_rings((330, 312))
    rx = CERT_SIZE[0] // 2 - rings.width // 2
    ry = 312 - rings.height // 2
    canvas.alpha_composite(rings, (rx, ry))

    draw = ImageDraw.Draw(canvas)
    # Spouse names beneath portraits
    f1, label1 = _fit_single_line(draw, clean_one, 410, 36, minimum=22, serif=True)
    f2, label2 = _fit_single_line(draw, clean_two, 410, 36, minimum=22, serif=True)
    draw_text(draw, (355, 514), label1, f1, "#fff3f8", anchor="mm")
    draw_text(draw, (1245, 514), label2, f2, "#fff3f8", anchor="mm")
    draw.line((255, 545, 455, 545), fill="#694c67", width=1)
    draw.line((1145, 545, 1345, 545), fill="#4a5882", width=1)
    _spark(draw, 355, 545, 6, PINK)
    _spark(draw, 1245, 545, 6, BLUE)

    # Center union banner & milestone badge
    banner_text = "OFFICIALLY MARRIED TODAY" if just_married else "UNITED IN THE MEYAYA UNIVERSE"
    draw.text((800, 488), banner_text, font=font(14), anchor="mm", fill=SOFT_MUTED)
    _draw_milestone_pill(draw, 800, 528, milestone)

    # Bottom ledger - left column
    eyebrow = "W E D D I N G   P R O C L A M A T I O N" if just_married else "C E R E M O N Y   R E C O R D"
    draw.text((124, 616), eyebrow, font=font(16), fill=PINK)
    note_text = _clean_text(headline_note, 130) if headline_note else ""
    quote = f'"{note_text}"' if note_text else milestone.tagline
    _draw_wrapped(
        draw,
        (124, 650, 750, 82),
        quote,
        24,
        IVORY,
        minimum=18,
        italic=True,
        line_gap=7,
    )

    draw.text((124, 754), "MARRIED ON", font=font(13), fill=SOFT_MUTED)
    draw.text((124, 777), _format_date(married_at), font=_serif(24), fill="#fff3f8")

    draw.text((460, 754), "NEXT ANNIVERSARY", font=font(13), fill=SOFT_MUTED)
    anniv_str = (
        "Today!"
        if days_until_anniversary <= 0
        else f"{_format_date(next_anniversary)}  ({days_until_anniversary}d)"
    )
    draw.text((460, 777), anniv_str, font=_serif(24), fill="#fff3f8")

    # Bottom ledger - right stats column
    if just_married or days_together == 0:
        draw.text((944, 622), "DAY 1", font=_serif_italic(78), fill=ROSE_GOLD)
        draw.text((946, 718), "JUST MARRIED  ·  BRAND NEW CHAPTER", font=font(13), fill=SOFT_MUTED)
    else:
        day_label = "DAY TOGETHER" if days_together == 1 else "DAYS TOGETHER"
        draw.text((944, 620), f"{days_together:,}", font=_serif_italic(82), fill=ROSE_GOLD)
        draw.text((946, 718), day_label, font=font(14), fill=SOFT_MUTED)

    # Anniversary cycle progress bar
    bar_x0, bar_y0, bar_x1, bar_y1 = 944, 764, 1296, 778
    draw.rounded_rectangle((bar_x0, bar_y0, bar_x1, bar_y1), radius=7, fill="#2e2336")
    pct = max(0, min(100, int(anniversary_progress_pct)))
    fill_w = max(14, round((bar_x1 - bar_x0) * (pct / 100))) if pct > 0 else 14
    draw.rounded_rectangle(
        (bar_x0, bar_y0, min(bar_x1, bar_x0 + fill_w), bar_y1),
        radius=7,
        fill=PINK if pct < 80 else ROSE_GOLD,
    )
    cycle_text = (
        f"ANNIVERSARY CYCLE  ·  {pct}%"
        if milestone.next_days is None
        else f"NEXT STAGE AT {milestone.next_days}D  ·  CYCLE {pct}%"
    )
    draw.text((944, 792), cycle_text, font=font(13), fill=SOFT_MUTED)

    # Embossed Royal Wax Seal in bottom-right corner
    seal = _emblem_seal(198)
    _paste_with_shadow(canvas, seal, 1330, 626)

    return _encode_png(canvas)


@lru_cache(maxsize=1)
def _proposal_base() -> Image.Image:
    canvas = _make_base_canvas(PROPOSAL_SIZE)
    draw = ImageDraw.Draw(canvas)
    draw.rounded_rectangle(
        (54, 568, 1546, 782),
        radius=24,
        fill=PANEL_VELVET,
        outline="#8e6f88",
        width=2,
    )
    draw.line((96, 606, 96, 744), fill=PINK, width=3)
    _spark(draw, 96, 590, 10, PINK)
    return canvas


def render_proposal_card(
    proposer_avatar: bytes,
    target_avatar: bytes,
    proposer_name: str,
    target_name: str,
    *,
    note: str | None = None,
) -> bytes:
    """Render the 1600x840 Royal Proposal Invitation Card."""
    canvas = _proposal_base().copy()
    draw = ImageDraw.Draw(canvas)

    clean_proposer = _clean_text(proposer_name, 36) or "Proposer"
    clean_target = _clean_text(target_name, 36) or "Recipient"

    _draw_masthead(
        draw,
        PROPOSAL_SIZE[0],
        "MEYAYA / ROYAL PROPOSAL",
        "A QUESTION WRITTEN IN STARLIGHT",
        "M E Y A Y A",
        "AWAITING ANSWER",
        rule_start=610,
        rule_end=1015,
    )

    _draw_constellation_arc(draw, 520, 1080, 316)
    _draw_portrait(canvas, proposer_avatar, clean_proposer, 355, 314, PORTRAIT_SIZE, PINK, mirrored=False)
    _draw_portrait(canvas, target_avatar, clean_target, 1245, 314, PORTRAIT_SIZE, BLUE, mirrored=True)

    rings = _emblem_rings((318, 300))
    canvas.alpha_composite(rings, (PROPOSAL_SIZE[0] // 2 - rings.width // 2, 304 - rings.height // 2))

    draw = ImageDraw.Draw(canvas)
    f1, label1 = _fit_single_line(draw, clean_proposer, 410, 35, minimum=22, serif=True)
    f2, label2 = _fit_single_line(draw, clean_target, 410, 35, minimum=22, serif=True)
    draw_text(draw, (355, 498), label1, f1, "#fff3f8", anchor="mm")
    draw_text(draw, (1245, 498), label2, f2, "#fff3f8", anchor="mm")
    draw.text((355, 530), "PROPOSING", font=font(12), anchor="mm", fill=PINK)
    draw.text((1245, 530), "ADDRESSED TO", font=font(12), anchor="mm", fill=BLUE)
    draw.text((800, 488), "WILL YOU MARRY ME?", font=_serif_italic(26), anchor="mm", fill=ROSE_GOLD)

    draw.text((124, 592), "M A R R I A G E   I N V I T A T I O N", font=font(15), fill=PINK)
    headline = f"{clean_proposer} is asking {clean_target} for their hand in marriage."
    _draw_wrapped(draw, (124, 624, 1185, 44), headline, 25, "#fff3f8", minimum=19, serif=True)

    clean_note = _clean_text(note, 160) if note else ""
    body = (
        f'"{clean_note}"'
        if clean_note
        else "Only the recipient may seal this promise with Accept, or answer with a wedding vow."
    )
    _draw_wrapped(draw, (124, 678, 1185, 76), body, 22, SOFT_MUTED if not clean_note else IVORY, minimum=17, italic=True)

    seal = _emblem_seal(154)
    _paste_with_shadow(canvas, seal, 1364, 598)

    return _encode_png(canvas)


@lru_cache(maxsize=1)
def _vow_base() -> Image.Image:
    canvas = _make_base_canvas(VOW_SIZE)
    draw = ImageDraw.Draw(canvas)
    draw.rounded_rectangle(
        (72, 344, 1528, 792),
        radius=26,
        fill=PANEL_VELVET,
        outline="#987690",
        width=2,
    )
    draw.rounded_rectangle(
        (86, 358, 1514, 778),
        radius=20,
        outline="#36273c",
        width=1,
    )
    draw.line((120, 396, 120, 728), fill=PINK, width=3)
    _spark(draw, 120, 380, 10, PINK)
    return canvas


def render_vow_card(
    author_avatar: bytes,
    partner_avatar: bytes,
    author_name: str,
    partner_name: str,
    vow_text: str,
    *,
    marriage_id: int,
    married_at: datetime,
    days_together: int,
    is_opening_vow: bool = False,
) -> bytes:
    """Render the 1600x860 Illuminated Celestial Vow Keepsake Card."""
    canvas = _vow_base().copy()
    draw = ImageDraw.Draw(canvas)

    clean_author = _clean_text(author_name, 34) or "Spouse"
    clean_partner = _clean_text(partner_name, 34) or "Partner"
    clean_vow = _clean_text(vow_text, 500) or "Always."
    milestone = milestone_for_days(days_together)
    serial = format_registry_number(marriage_id)

    title = "MEYAYA / WEDDING VOWS" if is_opening_vow else "MEYAYA / RENEWED VOWS"
    subtitle = "SEALED IN ROSE-GOLD & STARLIGHT"
    day_tag = "DAY 1 · JUST MARRIED" if days_together == 0 else f"DAY {days_together:,} · {serial}"
    _draw_masthead(
        draw,
        VOW_SIZE[0],
        title,
        subtitle,
        "M E Y A Y A",
        day_tag,
        rule_start=600,
        rule_end=1010,
    )

    # Upper balanced couple ribbon
    _draw_portrait(canvas, author_avatar, clean_author, 608, 232, 152, PINK, with_backdrop=False, mirrored=False)
    _draw_portrait(canvas, partner_avatar, clean_partner, 992, 232, 152, BLUE, with_backdrop=False, mirrored=True)
    rings = _emblem_rings((182, 172))
    canvas.alpha_composite(rings, (VOW_SIZE[0] // 2 - rings.width // 2, 232 - rings.height // 2))

    draw = ImageDraw.Draw(canvas)
    f_auth, lbl_auth = _fit_single_line(draw, clean_author, 390, 32, minimum=20, serif=True)
    f_part, lbl_part = _fit_single_line(draw, clean_partner, 390, 32, minimum=20, serif=True)
    draw_text(draw, (494, 218), lbl_auth, f_auth, "#fff3f8", anchor="rm")
    draw.text((494, 252), "SPOKEN BY", font=font(12), anchor="rm", fill=PINK)
    draw_text(draw, (1106, 218), lbl_part, f_part, "#fff3f8", anchor="lm")
    draw.text((1106, 252), "PROMISED TO", font=font(12), anchor="lm", fill=BLUE)

    # Subtle ornamental quote mark inside parchment
    draw.text((138, 360), "\u201c", font=_serif_italic(118), fill="#382740")

    # Main calligraphy serif vow body (leaves clean bottom-right corner for the wax seal)
    _draw_wrapped(
        draw,
        (154, 404, 1170, 278),
        f'"{clean_vow}"',
        36,
        IVORY,
        minimum=21,
        italic=True,
        line_gap=11,
        center_y=True,
    )

    # Signature & archive stamp line at bottom of parchment
    sig = (
        f"- {clean_author} to {clean_partner}  ·  "
        f"Stage {milestone.roman}: {milestone.title}  ·  "
        f"Married {_format_date(married_at)}"
    )
    sig_font, sig_line = _fit_single_line(draw, sig, 1150, 17, minimum=13, serif=False)
    draw_text(draw, (154, 728), sig_line, sig_font, ROSE_GOLD)

    seal = _emblem_seal(174)
    _paste_with_shadow(canvas, seal, 1326, 594)

    return _encode_png(canvas)
