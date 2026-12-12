"""Meyaya's Soul Interface: portrait crest, affinity glyphs and a local ritual."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import replace
from functools import lru_cache
from io import BytesIO
import math
from pathlib import Path
from random import Random
from typing import Any, cast

from PIL import Image, ImageDraw, ImageFilter, ImageFont, ImageOps

from bot.data.fantasy import AFFINITIES, CLASSES, RARITIES, RARITY_COLORS, Affinity
from bot.data.fantasy_alignment import patron_for
from bot.data.fantasy_dungeon import ROMAN
from bot.services.card_renderer import CardFont, font
from bot.utils.card_text import draw_text, measure_text, normalize_card_text

type RGB = tuple[int, int, int]
type Color = str | RGB | tuple[int, int, int, int]

CARD_SIZE = (900, 1000)
MAX_CARD_BYTES = 4 * 1024 * 1024


def theme_for(profile: Any) -> Affinity:
    core = AFFINITIES.get(profile.affinity_id, AFFINITIES["arcane"])
    patron = patron_for(profile)
    return replace(core, color=patron.color, dark=patron.dark, lore=patron.lore) if patron else core


def rgb(color: str) -> RGB:
    raw = bytes.fromhex(color.lstrip("#"))
    return (raw[0], raw[1], raw[2])


def blend(a: RGB, b: RGB, amount: float) -> RGB:
    return (
        round(a[0] + (b[0] - a[0]) * amount),
        round(a[1] + (b[1] - a[1]) * amount),
        round(a[2] + (b[2] - a[2]) * amount),
    )


def flower(draw: ImageDraw.ImageDraw, x: float, y: float, radius: float, color: Color) -> None:
    for angle in range(0, 360, 72):
        theta = math.radians(angle)
        cx, cy = x + math.sin(theta) * radius * 0.65, y + math.cos(theta) * radius * 0.65
        r = radius * 0.48
        draw.ellipse((cx - r, cy - r, cx + r, cy + r), outline=color, width=2)
    draw.ellipse((x - 3, y - 3, x + 3, y + 3), fill=color)


def glyph(
    draw: ImageDraw.ImageDraw,
    center: tuple[float, float],
    radius: float,
    kind: str,
    color: Color,
    width: int = 3,
) -> None:
    x, y = center
    if kind in {"star", "sun", "rune"}:
        count = 8 if kind == "sun" else 4 if kind == "star" else 6
        points: list[tuple[float, float]] = []
        for i in range(count * 2):
            angle = -math.pi / 2 + i * math.pi / count
            r = radius if i % 2 == 0 else radius * 0.35
            points.append((x + math.cos(angle) * r, y + math.sin(angle) * r))
        draw.polygon(points, outline=color, width=width)
        if kind == "rune":
            draw.ellipse(
                (x - radius * 0.6, y - radius * 0.6, x + radius * 0.6, y + radius * 0.6),
                outline=color,
                width=width,
            )
    elif kind == "moon":
        draw.arc((x - radius, y - radius, x + radius, y + radius), 45, 315, fill=color, width=width)
        draw.arc(
            (x - radius * 0.35, y - radius, x + radius * 1.35, y + radius),
            100,
            260,
            fill=color,
            width=width,
        )
    elif kind == "bolt":
        draw.line(
            (
                (x + radius * 0.5, y - radius),
                (x - radius * 0.6, y + radius * 0.1),
                (x + radius * 0.2, y + radius * 0.1),
                (x - radius * 0.4, y + radius),
            ),
            fill=color,
            width=width,
        )
    elif kind in {"crystal", "rift"}:
        draw.polygon(
            ((x, y - radius), (x + radius * 0.7, y), (x, y + radius), (x - radius * 0.7, y)),
            outline=color,
            width=width,
        )
        draw.line((x, y - radius, x, y + radius), fill=color, width=width)
        if kind == "rift":
            draw.arc(
                (x - radius * 1.2, y - radius * 0.5, x + radius * 1.2, y + radius * 0.5),
                190,
                350,
                fill=color,
                width=width,
            )
    elif kind == "wave":
        points = [
            (x - radius + i * radius / 12, y + math.sin(i / 24 * math.pi * 2) * radius * 0.25)
            for i in range(25)
        ]
        draw.line(points, fill=color, width=width)
        draw.line([(a, b + radius * 0.4) for a, b in points], fill=color, width=width)
    elif kind == "leaf":
        draw.ellipse(
            (x - radius * 0.5, y - radius, x + radius * 0.5, y + radius), outline=color, width=width
        )
        draw.line((x, y - radius, x, y + radius), fill=color, width=width)
    elif kind == "flame":
        draw.line(
            (
                (x, y - radius),
                (x - radius * 0.8, y + radius * 0.35),
                (x, y + radius),
                (x + radius * 0.8, y + radius * 0.35),
                (x, y - radius),
            ),
            fill=color,
            width=width,
        )
        draw.line(
            ((x, y), (x - radius * 0.2, y + radius * 0.5), (x, y + radius * 0.8)),
            fill=color,
            width=width,
        )
    elif kind in {"blade", "arrow"}:
        draw.polygon(
            (
                (x, y - radius),
                (x + radius * 0.25, y + radius * 0.2),
                (x, y + radius * 0.4),
                (x - radius * 0.25, y + radius * 0.2),
            ),
            outline=color,
            width=width,
        )
        draw.line(
            (x - radius * 0.6, y + radius * 0.4, x + radius * 0.6, y + radius * 0.4),
            fill=color,
            width=width,
        )
        draw.line((x, y + radius * 0.4, x, y + radius), fill=color, width=width)
    else:
        draw.polygon(
            (
                (x - radius * 0.7, y - radius),
                (x + radius * 0.7, y - radius),
                (x + radius * 0.6, y + radius * 0.3),
                (x, y + radius),
                (x - radius * 0.6, y + radius * 0.3),
            ),
            outline=color,
            width=width,
        )


def portrait(data: bytes, name: object, size: int = 260) -> Image.Image:
    art = Image.new("RGB", (size, size), "#241d34")
    if data and len(data) <= 6 * 1024 * 1024:
        try:
            with Image.open(BytesIO(data)) as source:
                if source.width * source.height <= 4_000_000:
                    rgba = ImageOps.fit(
                        source.convert("RGBA"), art.size, method=Image.Resampling.LANCZOS
                    )
                    art.paste(rgba, (0, 0), rgba)
                    return art
        except (OSError, ValueError):
            pass
    initial = (normalize_card_text(name).strip()[:1] or "?").upper()
    draw_text(
        ImageDraw.Draw(art),
        (size / 2, size / 2),
        initial,
        _serif(size // 3),
        "#f1dbef",
        anchor="mm",
    )
    return art


@lru_cache(maxsize=24)
def _serif(size: int) -> CardFont:
    for path in (
        "C:/Windows/Fonts/georgia.ttf",
        "/usr/share/fonts/truetype/dejavu/DejaVuSerif.ttf",
    ):
        if Path(path).is_file():
            return ImageFont.truetype(path, size)
    return font(size)


@lru_cache(maxsize=24)
def _serif_italic(size: int) -> CardFont:
    for path in (
        "C:/Windows/Fonts/georgiai.ttf",
        "/usr/share/fonts/truetype/dejavu/DejaVuSerif-Italic.ttf",
    ):
        if Path(path).is_file():
            return ImageFont.truetype(path, size)
    return _serif(size)


@lru_cache(maxsize=24)
def _sans_bold(size: int) -> CardFont:
    for path in (
        "C:/Windows/Fonts/arialbd.ttf",
        "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",
    ):
        if Path(path).is_file():
            return ImageFont.truetype(path, size)
    return font(size)


def _rgba(color: RGB, alpha: int) -> tuple[int, int, int, int]:
    return (color[0], color[1], color[2], max(0, min(255, alpha)))


def _hex(color: RGB) -> str:
    return f"#{color[0]:02x}{color[1]:02x}{color[2]:02x}"


def _spark(draw: ImageDraw.ImageDraw, cx: float, cy: float, r: float, fill: Color) -> None:
    pts: list[tuple[float, float]] = []
    for i in range(8):
        angle = i * math.pi / 4.0
        rad = r if i % 2 == 0 else r * 0.24
        pts.append((cx + math.sin(angle) * rad, cy + math.cos(angle) * rad))
    draw.polygon(pts, fill=fill)


def _fit_line(
    draw: ImageDraw.ImageDraw,
    text: object,
    max_width: float,
    start_size: int,
    *,
    minimum: int = 20,
    font_factory: Callable[[int], CardFont] = _serif,
) -> tuple[CardFont, str]:
    clean = " ".join(normalize_card_text(text).split()).strip()[:160]
    size = start_size
    chosen = font_factory(size)
    while size > minimum and measure_text(draw, clean, chosen) > max_width:
        size -= 2
        chosen = font_factory(size)
    if measure_text(draw, clean, chosen) <= max_width:
        return chosen, clean
    out = clean
    while len(out) > 1 and measure_text(draw, out + "...", chosen) > max_width:
        out = out[:-1]
    return chosen, out.rstrip() + "..."


def centered(
    draw: ImageDraw.ImageDraw,
    y: float,
    text: object,
    size: int,
    color: Color,
    width: float = 760,
) -> None:
    chosen, value = _fit_line(draw, text, width, size, minimum=14, font_factory=font)
    draw_text(draw, (450, y), value, chosen, color, anchor="mt")


@lru_cache(maxsize=32)
def _soul_gradient(dark: RGB, accent: RGB) -> bytes:
    # Cache just a 3 KB column per theme, not a multi-megabyte user card.
    return bytes(channel for y in range(CARD_SIZE[1])
                 for channel in blend(dark, accent, max(0, 1 - abs(y - 345) / 700) * 0.17))


def _soul_background(dark: RGB, accent: RGB) -> Image.Image:
    strip = Image.frombytes("RGB", (1, CARD_SIZE[1]), _soul_gradient(dark, accent))
    return strip.resize(CARD_SIZE, Image.Resampling.NEAREST)


def render_soul_card(profile: Any, name: object, avatar: bytes = b"") -> bytes:
    if getattr(profile, "is_meyaya_boss", False):
        from bot.services.meyaya_boss_renderer import render_boss_profile

        return cast(Callable[[Any, bytes], bytes], cast(Any, render_boss_profile))(profile, avatar)
    theme = theme_for(profile)
    patron = patron_for(profile)
    alignment = getattr(profile, "alignment", "") if patron else ""
    dark, accent = rgb(theme.dark), rgb(theme.color)

    w, h = CARD_SIZE[0] * 2, CARD_SIZE[1] * 2  # 1800 x 2000 (2x supersampled)
    if alignment == "meyaya":
        bg_top = blend((22, 15, 32), accent, 0.16)
        bg_bot = blend((13, 10, 22), accent, 0.08)
        gold_rgb = (244, 214, 164)
        panel_fill = (24, 18, 36, 226)
        badge_text = "ORIGIN OATH"
    elif alignment == "veyra":
        bg_top = blend((24, 10, 18), accent, 0.18)
        bg_bot = (12, 7, 13)
        gold_rgb = (242, 178, 192)
        panel_fill = (28, 14, 23, 232)
        badge_text = "RUIN PACT"
    else:
        bg_top = blend(dark, accent, 0.14)
        bg_bot = blend(dark, (9, 9, 18), 0.35)
        gold_rgb = blend(accent, (248, 228, 188), 0.52)
        panel_fill = _rgba(blend(dark, (18, 16, 30), 0.45), 226)
        badge_text = f"SOUL LV. {profile.level:02d}"

    accent_hi = blend(accent, (255, 240, 246), 0.28)
    accent_hex = _hex(accent_hi)
    gold_hex = _hex(gold_rgb)
    ivory = "#faf2f6"
    soft_text = "#e0d7ea"
    muted = "#a99cb8"

    rarity_index = RARITIES.index(profile.weapon_rarity) if profile.weapon_rarity in RARITIES else 0
    rarity_hex = RARITY_COLORS[rarity_index]
    rarity_rgb = rgb(rarity_hex)

    # 1. Deep velvet gradient + 1/4-scale celestial nebula bloom
    grad_bytes = bytes(
        c for y in range(h) for c in blend(bg_top, bg_bot, y / max(1, h - 1))
    )
    canvas = (
        Image.frombytes("RGB", (1, h), grad_bytes)
        .resize((w, h), Image.Resampling.NEAREST)
        .convert("RGBA")
    )

    sw, sh = w // 4, h // 4
    nebula = Image.new("RGBA", (sw, sh), (0, 0, 0, 0))
    nd = ImageDraw.Draw(nebula)
    # Main portrait sanctuary halo glow (centered on portrait at y=610 -> sh y=152)
    nd.ellipse((225 - 115, 152 - 115, 225 + 115, 152 + 115), fill=_rgba(accent, 78))
    nd.ellipse((225 - 70, 152 - 70, 225 + 70, 152 + 70), fill=_rgba(gold_rgb, 48))
    # Subtle ambient corner washes
    nd.ellipse((-40, -30, 150, 130), fill=_rgba(accent, 34))
    nd.ellipse((300, 340, 500, 530), fill=_rgba(gold_rgb, 26))
    canvas.alpha_composite(
        nebula.filter(ImageFilter.GaussianBlur(20)).resize((w, h), Image.Resampling.BILINEAR)
    )

    draw = ImageDraw.Draw(canvas)

    # Deterministic starfield dust restricted to the upper celestial sanctuary (never over panels/text)
    star_rng = Random(f"soul-stars:{profile.user_id}:{profile.affinity_id}:{alignment}")
    for _ in range(36):
        sx = star_rng.randint(84, w - 84)
        sy = star_rng.randint(184, 1086)
        if (240 <= sx <= 1560 and 180 <= sy <= 316) or (240 <= sx <= 1560 and 926 <= sy <= 1090):
            continue
        if math.hypot(sx - w / 2, sy - 610) < 336:
            continue
        sr = star_rng.choice((1.5, 2.0, 2.5, 3.5))
        sa = star_rng.randint(42, 128)
        if sr >= 3.5:
            _spark(draw, sx, sy, 6.5, _rgba(gold_rgb, sa))
        else:
            draw.ellipse((sx - sr, sy - sr, sx + sr, sy + sr), fill=_rgba((255, 246, 250), sa))

    # 2. Double-fillet Celestial Archive frame + corner brackets
    draw.rounded_rectangle((36, 36, w - 36, h - 36), radius=46, outline=_rgba(accent_hi, 175), width=3)
    draw.rounded_rectangle((54, 54, w - 54, h - 54), radius=34, outline=_rgba(gold_rgb, 68), width=2)
    for cx_c, cy_c, dx, dy in (
        (76, 76, 1, 1),
        (w - 76, 76, -1, 1),
        (76, h - 76, 1, -1),
        (w - 76, h - 76, -1, -1),
    ):
        draw.line((cx_c, cy_c + dy * 30, cx_c, cy_c, cx_c + dx * 30, cy_c), fill=_rgba(gold_rgb, 180), width=3)

    # 3. Top Masthead Bar
    _spark(draw, 118, 120, 12, gold_hex)
    eyebrow = f"{patron.name.upper() if patron else 'MEYAYA'}   /   S O U L   I N T E R F A C E"
    draw_text(draw, (148, 120), eyebrow, _sans_bold(24), gold_hex, anchor="lm")

    pill_font = _sans_bold(22)
    pill_label = f"✦  {badge_text}"
    pill_w = round(measure_text(draw, pill_label, pill_font)) + 52
    px1 = w - 102
    px0 = px1 - pill_w
    draw.rounded_rectangle(
        (px0, 94, px1, 146),
        radius=26,
        fill=_rgba(blend(accent, (20, 16, 30), 0.78), 235),
        outline=_rgba(gold_rgb if patron else accent_hi, 200),
        width=2,
    )
    draw_text(draw, ((px0 + px1) / 2, 120), pill_label, pill_font, gold_hex, anchor="mm")
    draw.line((102, 170, w - 102, 170), fill=_rgba(accent_hi, 60), width=2)

    # 4. Member Identity Header
    name_font, name_label = _fit_line(draw, name, 1480, 72, minimum=38, font_factory=_serif)
    draw_text(draw, (w / 2, 214), name_label, name_font, ivory, anchor="mm")
    title_font, title_label = _fit_line(
        draw, profile.fantasy_title, 1460, 33, minimum=22, font_factory=_serif_italic
    )
    draw_text(draw, (w / 2, 268), title_label, title_font, accent_hex, anchor="mm")

    # 5. Hero Portrait Sanctuary Crest (cx=900, cy=610; outer top=312 -> crisp 44px gap below title)
    pcx, pcy = w // 2, 610
    draw.ellipse((pcx - 298, pcy - 298, pcx + 298, pcy + 298), outline=_rgba(gold_rgb, 78), width=2)
    draw.ellipse((pcx - 266, pcy - 266, pcx + 266, pcy + 266), outline=_rgba(accent_hi, 220), width=4)
    draw.ellipse((pcx - 246, pcy - 246, pcx + 246, pcy + 246), outline=_rgba(rarity_rgb, 230), width=4)

    for deg in range(0, 360, 30):
        rad = math.radians(deg)
        tx = pcx + math.cos(rad) * 298
        ty = pcy + math.sin(rad) * 298
        if deg % 90 == 0:
            _spark(draw, tx, ty, 11, gold_hex)
        else:
            draw.ellipse((tx - 3, ty - 3, tx + 3, ty + 3), fill=_rgba(accent_hi, 165))

    # Crisp 468x468 circular portrait
    p_diam = 468
    art = portrait(avatar, name, size=p_diam).convert("RGBA")
    pmask = Image.new("L", (p_diam, p_diam), 0)
    ImageDraw.Draw(pmask).ellipse((0, 0, p_diam - 1, p_diam - 1), fill=255)
    canvas.paste(art, (pcx - p_diam // 2, pcy - p_diam // 2), pmask)
    draw = ImageDraw.Draw(canvas)

    # Floating Class Crest Medallion anchored cleanly at bottom of ring
    mcx, mcy, mr = pcx, pcy + 248, 54
    draw.ellipse((mcx - mr, mcy - mr, mcx + mr, mcy + mr), fill=_rgba(bg_bot, 250), outline=gold_hex, width=4)
    draw.ellipse((mcx - mr + 9, mcy - mr + 9, mcx + mr - 9, mcy + mr - 9), outline=_rgba(accent_hi, 120), width=2)
    class_id = str(getattr(profile, "class_id", "mage") or "mage")
    glyph(draw, (mcx, mcy), 31, CLASSES.get(class_id, CLASSES["mage"]).emblem, accent_hex, 4)

    # 6. Class & Affinity Centerpiece
    cls_font, cls_label = _fit_line(draw, profile.class_name, 1480, 80, minimum=44, font_factory=_serif)
    draw_text(draw, (w / 2, 978), cls_label, cls_font, ivory, anchor="mm")
    cls_w = measure_text(draw, cls_label, cls_font)
    wing_pad = 36
    wing_len = max(48, min(190, int((1540 - cls_w) / 2) - wing_pad))
    if wing_len >= 48:
        left_x1 = w / 2 - cls_w / 2 - wing_pad
        right_x0 = w / 2 + cls_w / 2 + wing_pad
        draw.line((left_x1 - wing_len, 978, left_x1, 978), fill=_rgba(gold_rgb, 110), width=2)
        draw.line((right_x0, 978, right_x0 + wing_len, 978), fill=_rgba(gold_rgb, 110), width=2)

    sub_font, sub_label = _fit_line(
        draw, getattr(profile, "subclass_name", ""), 760, 32, minimum=22, font_factory=_serif_italic
    )
    aff_text = f"{str(getattr(profile, 'affinity_name', theme.name)).upper()} AFFINITY"
    aff_font = _sans_bold(24)
    sub_w = measure_text(draw, sub_label, sub_font)
    aff_w = measure_text(draw, aff_text, aff_font)
    meta_gap = 46
    motif_w = 42
    total_meta = sub_w + meta_gap + motif_w + aff_w
    mx = (w - total_meta) / 2
    draw_text(draw, (mx, 1054), sub_label, sub_font, soft_text, anchor="lm")
    draw_text(draw, (mx + sub_w + meta_gap / 2, 1054), "·", _sans_bold(28), muted, anchor="mm")
    glyph(draw, (mx + sub_w + meta_gap + 16, 1054), 17, theme.motif, accent_hex, 3)
    draw_text(draw, (mx + sub_w + meta_gap + motif_w, 1054), aff_text, aff_font, accent_hex, anchor="lm")

    # 7. Vitals & Progression Glass Panel (x=104..1696, y=1118..1346)
    vx0, vx1 = 104, w - 104
    vw = vx1 - vx0
    vy0, vy1 = 1118, 1346
    draw.rounded_rectangle(
        (vx0, vy0, vx1, vy1),
        radius=30,
        fill=panel_fill,
        outline=_rgba(accent_hi, 85),
        width=2,
    )
    bar_x0, bar_x1 = vx0 + 240, vx1 - 246
    bar_w = bar_x1 - bar_x0
    hp_cur = int(getattr(profile, "hp", 0) or 0)
    hp_max = int(getattr(profile, "max_hp", max(1, hp_cur)) or 1)
    mp_cur = int(getattr(profile, "mp", 0) or 0)
    mp_max = int(getattr(profile, "max_mp", max(1, mp_cur)) or 1)
    for row_y, label_txt, current, total, bar_col, val_col in (
        (vy0 + 48, "VITALITY · HP", hp_cur, hp_max, accent_hex, accent_hex),
        (vy0 + 114, "SPIRIT · MP", mp_cur, mp_max, "#a8c6ff", "#a8c6ff"),
    ):
        draw_text(draw, (vx0 + 36, row_y), label_txt, _sans_bold(20), muted, anchor="lm")
        draw.rounded_rectangle((bar_x0, row_y - 11, bar_x1, row_y + 11), radius=11, fill=(42, 34, 58, 255))
        pct = max(0.0, min(1.0, current / max(1, total)))
        fill_px = max(24, round(bar_w * pct)) if pct > 0 else 0
        if fill_px:
            draw.rounded_rectangle(
                (bar_x0, row_y - 11, min(bar_x1, bar_x0 + fill_px), row_y + 11),
                radius=11,
                fill=bar_col,
            )
        draw_text(draw, (vx1 - 36, row_y), f"{current:,} / {total:,}", _sans_bold(26), val_col, anchor="rm")

    # Progression footer ribbon inside vitals card
    draw.line((vx0 + 36, vy1 - 68, vx1 - 36, vy1 - 68), fill=_rgba(accent_hi, 48), width=2)
    xp_val = int(getattr(profile, "xp", 0) or 0)
    prog_parts = [f"SOUL LV. {profile.level:02d}", f"{xp_val:,} XP"]
    w_lvl = int(getattr(profile, "weapon_level", 0) or 0)
    prog_parts.append(f"WEAPON +{w_lvl}")
    hi_floor = int(getattr(profile, "highest_floor", 0) or 0)
    if hi_floor > 0:
        floor_tag = ROMAN[hi_floor] if hi_floor < len(ROMAN) else str(hi_floor)
        prog_parts.append(f"FLOOR {floor_tag}")
    rebirths = int(getattr(profile, "rebirth_count", 0) or 0)
    if rebirths > 0:
        prog_parts.append(f"REBIRTHS {rebirths}")
    prog_font, prog_label = _fit_line(
        draw, "   ·   ".join(prog_parts), vw - 72, 22, minimum=16, font_factory=_sans_bold
    )
    draw_text(draw, (w / 2, vy1 - 34), prog_label, prog_font, gold_hex, anchor="mm")

    # 8. Five Core Potential Stat Tiles (STR / DEX / INT / VIT / LCK) (y=1374..1504)
    sy0, sy1 = 1374, 1504
    stat_gap = 22
    stat_w = (vw - stat_gap * 4) // 5
    stat_specs = (
        ("STR", getattr(profile, "strength", 0), "#f59fb8"),
        ("DEX", getattr(profile, "dexterity", 0), "#f4d6a4"),
        ("INT", getattr(profile, "intelligence", 0), "#9fc4f8"),
        ("VIT", getattr(profile, "vitality", 0), "#9ee0c2"),
        ("LCK", getattr(profile, "luck", 0), "#d2b4ff"),
    )
    for idx, (st_lbl, st_val, st_tint) in enumerate(stat_specs):
        tx0 = vx0 + idx * (stat_w + stat_gap)
        tx1 = tx0 + stat_w
        draw.rounded_rectangle(
            (tx0, sy0, tx1, sy1),
            radius=24,
            fill=panel_fill,
            outline=_rgba(accent_hi, 65),
            width=2,
        )
        draw.rounded_rectangle((tx0 + 28, sy0 + 12, tx0 + 84, sy0 + 18), radius=3, fill=st_tint)
        draw_text(draw, (tx0 + 28, sy0 + 30), st_lbl, _sans_bold(18), muted)
        val_font, val_str = _fit_line(draw, f"{st_val:,}", stat_w - 56, 44, minimum=26, font_factory=_sans_bold)
        draw_text(draw, (tx0 + 28, sy0 + 62), val_str, val_font, ivory)

    # 9. Bound Weapon & Passive Grimoire Strip (y=1532..1744)
    wy0, wy1 = 1532, 1744
    draw.rounded_rectangle(
        (vx0, wy0, vx1, wy1),
        radius=28,
        fill=panel_fill,
        outline=_rgba(rarity_rgb, 115),
        width=2,
    )
    draw.rounded_rectangle((vx0 + 22, wy0 + 28, vx0 + 30, wy1 - 28), radius=4, fill=rarity_hex)
    tier_pips = " ".join("◆" for _ in range(rarity_index + 1))
    w_rarity = str(getattr(profile, "weapon_rarity", "Common") or "Common")
    w_type = str(getattr(profile, "weapon_type", "Relic") or "Relic")
    w_eyebrow = f"BOUND WEAPON   ·   {w_rarity.upper()} {w_type.upper()}"
    if w_lvl > 0:
        w_eyebrow += f" +{w_lvl}"
    draw_text(draw, (vx0 + 54, wy0 + 30), w_eyebrow, _sans_bold(19), rarity_hex)
    draw_text(draw, (vx1 - 36, wy0 + 30), tier_pips, _sans_bold(20), rarity_hex, anchor="ra")

    w_name_font, w_name_label = _fit_line(
        draw, getattr(profile, "weapon_name", "Unbound Weapon"), vw - 110, 44, minimum=26, font_factory=_serif
    )
    draw_text(draw, (vx0 + 54, wy0 + 68), w_name_label, w_name_font, ivory)

    draw.line((vx0 + 54, wy1 - 74, vx1 - 36, wy1 - 74), fill=_rgba(accent_hi, 48), width=2)
    w_trait = str(getattr(profile, "weapon_trait", "") or "").strip()
    p_name = str(getattr(profile, "passive_name", "") or "").strip()
    trait_parts = [part for part in (w_trait, f"Passive: {p_name}" if p_name else "") if part]
    trait_line = f"✦  {'   ·   '.join(trait_parts)}" if trait_parts else "✦  Soulbound Relic"
    tr_font, tr_label = _fit_line(draw, trait_line, vw - 96, 24, minimum=17, font_factory=font)
    draw_text(draw, (vx0 + 54, wy1 - 46), tr_label, tr_font, soft_text, anchor="lm")

    # 10. Clean Editorial Footer (generous margin above bottom frame!)
    draw.line((180, 1796, w / 2 - 42, 1796), fill=_rgba(gold_rgb, 80), width=2)
    _spark(draw, w / 2, 1796, 10, gold_hex)
    draw.line((w / 2 + 42, 1796, w - 180, 1796), fill=_rgba(gold_rgb, 80), width=2)

    footer_primary = (
        f"{patron.name.upper()}   ·   {patron.oath.upper()}   ·   {patron.resonance.upper()}"
        if patron
        else str(theme.lore)
    )
    fp_font, fp_label = _fit_line(draw, footer_primary, vw - 80, 23, minimum=16, font_factory=_sans_bold)
    draw_text(draw, (w / 2, 1848), fp_label, fp_font, accent_hex, anchor="mm")
    draw_text(
        draw,
        (w / 2, 1898),
        "ONE AWAKENING   ·   PERMANENT SOUL ARCHIVE   ·   MEYAYA",
        _sans_bold(18),
        muted,
        anchor="mm",
    )

    final = canvas.convert("RGB").resize(CARD_SIZE, Image.Resampling.LANCZOS)
    output = BytesIO()
    final.save(output, "PNG", compress_level=3)
    data = output.getvalue()
    if len(data) > MAX_CARD_BYTES:
        raise ValueError("Soul card exceeds upload budget")
    return data


def render_ritual(profile: Any) -> bytes:
    """A quiet illustrated affinity reveal with a matching ambient environment."""
    from bot.services.affinity_animation import render_affinity_ritual

    return render_affinity_ritual(profile)
