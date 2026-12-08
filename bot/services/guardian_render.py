"""Local illustrated fantasy creatures and a monster-battle arena."""

from __future__ import annotations

from collections.abc import Callable
from functools import lru_cache
from io import BytesIO
import math
from pathlib import Path
from random import Random
from typing import Protocol, cast

from PIL import Image, ImageDraw, ImageFilter, ImageFont, ImageOps
from bot.services.card_renderer import CardFont, font
from bot.services.fantasy_duel_renderer import fit as _raw_fit
from bot.services.fantasy_render import blend as _raw_blend
from bot.services.fantasy_render import rgb as _raw_rgb
from bot.services.fantasy_guardian import (
    ART_SPECIES,
    GUARDIAN_PERSONALITIES,
    Guardian,
    GuardianBattle,
)
from bot.utils.card_text import draw_text, measure_text, normalize_card_text


class _FitFn(Protocol):
    def __call__(
        self,
        draw: ImageDraw.ImageDraw,
        center: tuple[int, int],
        text: object,
        size: int,
        *,
        color: str = ...,
        width: int = ...,
    ) -> None: ...


fit = cast(_FitFn, _raw_fit)
rgb = cast(Callable[[str], tuple[int, int, int]], _raw_rgb)
blend = cast(
    Callable[[tuple[int, int, int], tuple[int, int, int], float], tuple[int, int, int]],
    _raw_blend,
)


@lru_cache(maxsize=len(ART_SPECIES))
def _illustration(species: str) -> Image.Image:
    if species not in ART_SPECIES:
        raise ValueError("Unknown guardian species")
    path = Path(__file__).resolve().parents[1] / "assets" / "guardians" / f"{species}.png"
    with Image.open(path) as source:
        art = source.convert("RGBA")
    bounds = art.getchannel("A").getbbox()
    if not bounds:
        raise ValueError("Empty guardian illustration")
    art = art.crop(bounds)
    art.thumbnail((512, 512), Image.Resampling.LANCZOS)
    return art


def creature(guardian: Guardian, size: int = 280, *, back: bool = False) -> Image.Image:
    # The arena mirrors the local portrait to face the other creature.
    # Copy before resizing: cached masters are never mutated.
    try:
        art = _illustration(guardian.species).copy()
    except (OSError, ValueError):
        return _fallback_creature(guardian, size, back=back)
    if back:
        art = ImageOps.mirror(art)
    art.thumbnail((size - 12, size - 12), Image.Resampling.LANCZOS)
    alignment = getattr(guardian, "alignment", "")
    if alignment in {"meyaya", "veyra"} and guardian.rarity != "Sovereign":
        # Local material tint; preserve the illustrated anatomy and alpha edges.
        alpha = art.getchannel("A")
        tinted = ImageOps.colorize(
            ImageOps.grayscale(art),
            "#321d35" if alignment == "meyaya" else "#10060f",
            "#ffe3e9" if alignment == "meyaya" else "#eb4266",
        ).convert("RGBA")
        art = Image.blend(art, tinted, 0.45 if alignment == "meyaya" else 0.78)
        art.putalpha(alpha)
    image = Image.new("RGBA", (size, size))
    if alignment:
        hi = size * 2
        ring_layer = Image.new("RGBA", (hi, hi), (0, 0, 0, 0))
        rdraw = ImageDraw.Draw(ring_layer)
        colour = "#f7d9aa" if alignment == "meyaya" else "#d93b63"
        rdraw.ellipse((16, 16, hi - 17, hi - 17), outline=colour, width=4)
        if alignment == "meyaya":
            rdraw.ellipse((hi // 3, 18, hi * 2 // 3, 54), outline=colour, width=5)
        else:
            rdraw.polygon(
                ((hi // 2, 12), (hi - 16, hi * 3 // 4), (16, hi * 3 // 4)),
                outline=colour,
                width=4,
            )
        image.alpha_composite(ring_layer.resize((size, size), Image.Resampling.LANCZOS))
    image.alpha_composite(art, ((size - art.width) // 2, (size - art.height) // 2))
    return image


def _fallback_creature(guardian: Guardian, size: int = 280, *, back: bool = False) -> Image.Image:
    image = Image.new("RGBA", (360, 360))
    d = ImageDraw.Draw(image)
    c = rgb(guardian.color)
    light, dark = blend(c, (255, 248, 235), 0.5), blend(c, (25, 20, 43), 0.5)
    # Authored silhouettes per species; rendered at 360 then antialiased.
    if guardian.species in {"wolf", "ferret", "fenrir"}:
        d.polygon(((110, 205), (20, 210), (25, 130), (100, 160)), fill=dark)
        d.ellipse((105, 165, 282, 309), fill=c, outline=dark, width=5)
        d.polygon(
            ((118, 150), (130, 34), (187, 100), (243, 34), (267, 154)),
            fill=c,
            outline=dark,
            width=5,
        )
        d.ellipse((112, 99, 282, 232), fill=c, outline=dark, width=5)
        d.polygon(((120, 170), (196, 210), (274, 170), (227, 230), (164, 230)), fill=light)
    elif guardian.species in {"bat", "seraph", "origin_sovereign", "erasure_sovereign"}:
        d.polygon(((125, 175), (34, 72), (26, 228), (120, 245)), fill=dark)
        d.polygon(((248, 175), (328, 72), (335, 228), (248, 245)), fill=dark)
        d.ellipse((114, 154, 269, 321), fill=c, outline=dark, width=5)
        d.ellipse((133, 185, 250, 298), fill=light)
        d.polygon(((127, 133), (121, 45), (165, 94), (240, 86), (285, 45), (275, 150)), fill=dark)
        d.ellipse((116, 87, 279, 211), fill=c, outline=dark, width=5)
    elif guardian.species == "tanuki":
        d.ellipse((57, 140, 161, 290), fill=dark)
        d.ellipse((223, 140, 327, 290), fill=dark)
        d.ellipse((102, 110, 280, 312), fill=c, outline=dark, width=5)
        d.polygon(((109, 136), (101, 60), (162, 112), (239, 110), (286, 60), (277, 146)), fill=c)
        for x in (149, 232):
            d.ellipse((x - 42, 112, x + 42, 197), fill=light)
        d.polygon(((179, 178), (198, 178), (188, 201)), fill="#dfb76b")
    elif guardian.species in {"hare", "cat", "kirin"}:
        d.ellipse((102, 170, 280, 315), fill=c, outline=dark, width=5)
        if guardian.species == "hare":
            for x in (155, 225):
                d.ellipse((x - 22, 20, x + 22, 170), fill=c, outline=dark, width=4)
                d.ellipse((x - 11, 38, x + 11, 146), fill=light)
        elif guardian.species == "cat":
            d.arc((224, 164, 340, 310), 250, 490, fill=dark, width=20)
            for x in (130, 235):
                d.polygon(((x - 20, 145), (x, 70), (x + 45, 140)), fill=c, outline=dark)
        else:
            for x, direction in ((145, -1), (235, 1)):
                d.line((x, 135, x + direction * 15, 45), fill=light, width=8)
                d.line((x + direction * 10, 90, x + direction * 38, 62), fill=light, width=6)
        d.ellipse((110, 110, 274, 240), fill=c, outline=dark, width=5)
        d.ellipse((151, 192, 232, 247), fill=light)
        if guardian.species == "kirin":
            d.ellipse((161, 258, 220, 302), fill=light, outline=dark, width=3)
    elif guardian.species == "axolotl":
        d.arc((172, 172, 329, 332), 270, 490, fill=c, width=36)
        d.ellipse((111, 165, 260, 312), fill=c, outline=dark, width=5)
        for x, direction in ((111, -1), (260, 1)):
            for y in (124, 153, 182):
                d.line((x, 165, x + direction * 55, y), fill=light, width=12)
        d.ellipse((104, 108, 271, 226), fill=c, outline=dark, width=5)
        for x in (114, 237):
            d.ellipse((x - 14, 267, x + 14, 316), fill=light)
    elif guardian.species in {"serpent", "leviathan"}:
        d.arc((65, 160, 296, 325), 0, 300, fill=c, width=38)
        d.arc((110, 90, 240, 235), 150, 360, fill=c, width=32)
        d.ellipse((105, 55, 225, 135), fill=c, outline=dark, width=4)
        d.polygon(((205, 110), (285, 150), (240, 183)), fill=light)
    elif guardian.species == "crane":
        d.ellipse((130, 163, 277, 245), fill=c, outline=dark, width=4)
        d.line((151, 191, 128, 89), fill=c, width=23)
        d.ellipse((108, 65, 153, 105), fill=light)
        d.polygon(((110, 82), (58, 98), (109, 100)), fill=dark)
        d.polygon(((178, 185), (288, 65), (315, 171), (250, 213)), fill=light)
        for x in (177, 222):
            d.line((x, 235, x - 14, 322), fill=dark, width=6)
    else:
        raise ValueError("Unknown guardian species")
    if not back:
        for x in ((127,) if guardian.species == "crane" else (150, 235)):
            d.ellipse((x - 7, 147, x + 7, 169), fill="#221f35")
            d.ellipse((x - 3, 149, x + 1, 154), fill="white")
    else:
        image = ImageOps.mirror(image)
    return image.resize((size, size), Image.Resampling.LANCZOS)


def png(image: Image.Image) -> bytes:
    out = BytesIO()
    image.save(out, "PNG")
    data = out.getvalue()
    if len(data) > 4 * 1024 * 1024:
        raise ValueError("Guardian image exceeds budget")
    return data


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


def _rgba(color: tuple[int, int, int], alpha: int) -> tuple[int, int, int, int]:
    return (color[0], color[1], color[2], max(0, min(255, alpha)))


def _spark(
    draw: ImageDraw.ImageDraw,
    cx: float,
    cy: float,
    r: float,
    fill: tuple[int, int, int, int] | str,
) -> None:
    pts: list[tuple[float, float]] = []
    for i in range(8):
        angle = i * math.pi / 4.0
        rad = r if i % 2 == 0 else r * 0.24
        pts.append((cx + math.sin(angle) * rad, cy + math.cos(angle) * rad))
    draw.polygon(pts, fill=fill)


def _fit_line(
    draw: ImageDraw.ImageDraw,
    text: str,
    max_width: float,
    start_size: int,
    *,
    minimum: int = 20,
    font_factory: Callable[[int], CardFont] = _serif,
) -> tuple[CardFont, str]:
    clean = " ".join(normalize_card_text(text).split()).strip()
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


def _wrap_lines(
    draw: ImageDraw.ImageDraw,
    text: str,
    chosen: CardFont,
    max_width: float,
) -> list[str]:
    words = normalize_card_text(text).split()
    if not words:
        return []
    rows: list[str] = []
    current = ""
    for word in words:
        candidate = f"{current} {word}".strip() if current else word
        if current and measure_text(draw, candidate, chosen) > max_width:
            rows.append(current)
            current = word
        else:
            current = candidate
    if current:
        rows.append(current)
    return rows


def _draw_wrapped(
    draw: ImageDraw.ImageDraw,
    box: tuple[int, int, int, int],
    text: str,
    start_size: int,
    fill: str | tuple[int, int, int, int],
    *,
    minimum: int = 22,
    line_gap: int = 10,
    font_factory: Callable[[int], CardFont] = font,
    max_lines: int | None = None,
) -> int:
    x, y, width, height = box
    size = start_size
    while True:
        chosen = font_factory(size)
        rows = _wrap_lines(draw, text, chosen, float(width))
        step = size + line_gap
        fits_lines = max_lines is None or len(rows) <= max_lines
        if size <= minimum or (fits_lines and len(rows) * step - line_gap <= height):
            break
        size -= 2
    step = size + line_gap
    cap = max(1, height // step)
    if max_lines is not None:
        cap = min(cap, max_lines)
    truncated = len(rows) > cap
    rows = rows[:cap]
    if truncated and rows:
        last = rows[-1]
        while len(last) > 2 and measure_text(draw, last + "...", chosen) > width:
            last = last[:-1].rstrip()
        rows[-1] = last + "..."
    for idx, row in enumerate(rows):
        draw_text(draw, (x, y + idx * step), row, chosen, fill)
    return y + len(rows) * step


def _guardian_artwork_only(g: Guardian, max_dim: int) -> Image.Image:
    """Return high-res tinted companion artwork without the legacy 1x ring baked in."""
    try:
        art = _illustration(g.species).copy()
    except (OSError, ValueError):
        return _fallback_creature(g, max_dim)
    art.thumbnail((max_dim, max_dim), Image.Resampling.LANCZOS)
    alignment = getattr(g, "alignment", "")
    if alignment in {"meyaya", "veyra"} and g.rarity != "Sovereign":
        alpha = art.getchannel("A")
        tinted = ImageOps.colorize(
            ImageOps.grayscale(art),
            "#321d35" if alignment == "meyaya" else "#10060f",
            "#ffe3e9" if alignment == "meyaya" else "#eb4266",
        ).convert("RGBA")
        art = Image.blend(art, tinted, 0.36 if alignment == "meyaya" else 0.72)
        art.putalpha(alpha)
    return art


def _draw_sanctuary_emblem(
    canvas: Image.Image,
    cx: int,
    cy: int,
    radius: int,
    accent_rgb: tuple[int, int, int],
    gold_rgb: tuple[int, int, int],
    alignment: str,
) -> None:
    """Draw a smooth celestial/arcane sanctuary ring and ambient bloom behind the companion."""
    w, h = canvas.size
    sw, sh = w // 4, h // 4
    scx, scy, srad = cx / 4.0, cy / 4.0, radius / 4.0
    glow = Image.new("RGBA", (sw, sh), (0, 0, 0, 0))
    gd = ImageDraw.Draw(glow)
    gd.ellipse(
        (scx - srad * 1.15, scy - srad * 1.15, scx + srad * 1.15, scy + srad * 1.15),
        fill=_rgba(accent_rgb, 68),
    )
    gd.ellipse(
        (scx - srad * 0.72, scy - srad * 0.72, scx + srad * 0.72, scy + srad * 0.72),
        fill=_rgba(gold_rgb, 52),
    )
    canvas.alpha_composite(glow.filter(ImageFilter.GaussianBlur(18)).resize((w, h), Image.Resampling.BILINEAR))

    ring_col = _rgba(gold_rgb if alignment == "meyaya" else accent_rgb, 215)
    soft_ring = _rgba(accent_rgb, 95)
    draw = ImageDraw.Draw(canvas)
    # Outer celestial ring + subtle inner orbit
    draw.ellipse((cx - radius, cy - radius, cx + radius, cy + radius), outline=ring_col, width=3)
    inner_r = radius - 22
    draw.ellipse((cx - inner_r, cy - inner_r, cx + inner_r, cy + inner_r), outline=soft_ring, width=2)

    # Orbiting micro-dots around outer circle
    for deg in range(0, 360, 30):
        rad = math.radians(deg)
        px = cx + math.cos(rad) * (radius + 12)
        py = cy + math.sin(rad) * (radius + 12)
        if deg % 90 == 0:
            _spark(draw, px, py, 9, _rgba(gold_rgb, 210))
        else:
            draw.ellipse((px - 2.5, py - 2.5, px + 2.5, py + 2.5), fill=_rgba(accent_rgb, 140))

    if alignment == "meyaya":
        # Graceful golden double-halo crown above the companion
        hy = cy - radius + 4
        draw.ellipse((cx - 108, hy - 22, cx + 108, hy + 22), outline=_rgba(gold_rgb, 235), width=4)
        draw.ellipse((cx - 88, hy - 14, cx + 88, hy + 14), outline=_rgba((255, 244, 224), 140), width=2)
    elif alignment == "veyra":
        # Sharp inverted arcane seal for Erasure companions
        tri = (
            (cx, cy - radius - 14),
            (cx + int(radius * 0.92), cy + int(radius * 0.56)),
            (cx - int(radius * 0.92), cy + int(radius * 0.56)),
        )
        draw.polygon(tri, outline=_rgba(accent_rgb, 205), width=3)

    # Soft ground contact shadow beneath paws
    shadow = Image.new("RGBA", (sw, sh), (0, 0, 0, 0))
    sd = ImageDraw.Draw(shadow)
    ssy = scy + srad * 0.78
    sd.ellipse((scx - 48, ssy - 5.5, scx + 48, ssy + 7.0), fill=(8, 6, 16, 155))
    canvas.alpha_composite(shadow.filter(ImageFilter.GaussianBlur(5)).resize((w, h), Image.Resampling.BILINEAR))


def guardian_card(g: Guardian, owner: str, *, preview: bool = False) -> bytes:
    """Render a 2x-supersampled 1000x660 Celestial Archive card for a soul-bound guardian."""
    w, h = 2000, 1320
    alignment = getattr(g, "alignment", "")
    accent_rgb = rgb(g.color)
    if alignment == "meyaya":
        bg_top = blend((20, 14, 30), accent_rgb, 0.14)
        bg_bot = blend((13, 10, 22), accent_rgb, 0.08)
        gold_rgb = (244, 214, 164)
        panel_fill = (25, 19, 36, 228)
        badge_text = "ORIGIN OATH"
    elif alignment == "veyra":
        bg_top = blend((22, 10, 18), accent_rgb, 0.16)
        bg_bot = (12, 7, 13)
        gold_rgb = (242, 178, 192)
        panel_fill = (28, 14, 23, 232)
        badge_text = "RUIN PACT"
    else:
        bg_top = blend((16, 15, 30), accent_rgb, 0.16)
        bg_bot = blend((11, 11, 22), accent_rgb, 0.08)
        gold_rgb = blend(accent_rgb, (248, 228, 188), 0.55)
        panel_fill = (22, 20, 38, 228)
        badge_text = "SOUL-BOUND"

    if g.rarity == "Sovereign":
        badge_text = f"SOVEREIGN · {alignment.upper()}"
    elif g.summon_chance:
        badge_text = f"{g.rarity.upper()} · {g.summon_chance.upper()}"
    elif preview:
        badge_text = "COMPANION PREVIEW"

    accent_hi = blend(accent_rgb, (255, 240, 246), 0.28)
    accent_hex = f"#{accent_hi[0]:02x}{accent_hi[1]:02x}{accent_hi[2]:02x}"
    gold_hex = f"#{gold_rgb[0]:02x}{gold_rgb[1]:02x}{gold_rgb[2]:02x}"
    ivory = "#f9f1f5"
    soft_text = "#dfd6e8"
    muted = "#a99cb8"

    # 1. Velvet vertical gradient background
    strip = Image.new("RGB", (1, h))
    strip.putdata(
        [blend(bg_top, bg_bot, y / max(1, h - 1)) for y in range(h)]
    )
    canvas = strip.resize((w, h), Image.Resampling.BILINEAR).convert("RGBA")

    # Ambient top-right celestial wash (blurred at 1/4 scale for fast rendering)
    wash = Image.new("RGBA", (w // 4, h // 4), (0, 0, 0, 0))
    wd = ImageDraw.Draw(wash)
    wd.ellipse((310, -45, 530, 155), fill=_rgba(accent_rgb, 42))
    wd.ellipse((355, 185, 540, 355), fill=_rgba(gold_rgb, 24))
    canvas.alpha_composite(wash.filter(ImageFilter.GaussianBlur(24)).resize((w, h), Image.Resampling.BILINEAR))

    draw = ImageDraw.Draw(canvas)

    # Subtle deterministic starfield dust (kept clear of the hero title text zone)
    star_rng = Random(f"guardian-stars:{g.species}:{alignment}")
    for _ in range(42):
        sx = star_rng.randint(64, w - 64)
        sy = star_rng.randint(170, h - 96)
        if 820 <= sx <= 1940 and 170 <= sy <= 345:
            continue
        sr = star_rng.choice((1.5, 2.0, 2.5, 3.5))
        sa = star_rng.randint(35, 110)
        if sr >= 3.5:
            _spark(draw, sx, sy, 6, _rgba(gold_rgb, sa))
        else:
            draw.ellipse((sx - sr, sy - sr, sx + sr, sy + sr), fill=_rgba((255, 246, 250), sa))

    # 2. Double-fillet archive frame + corner filigree brackets
    draw.rounded_rectangle((32, 32, w - 32, h - 32), radius=42, outline=_rgba(accent_hi, 175), width=3)
    draw.rounded_rectangle((46, 46, w - 46, h - 46), radius=32, outline=_rgba(gold_rgb, 65), width=2)
    for cx_c, cy_c, dx, dy in (
        (66, 66, 1, 1),
        (w - 66, 66, -1, 1),
        (66, h - 66, 1, -1),
        (w - 66, h - 66, -1, -1),
    ):
        draw.line((cx_c, cy_c + dy * 28, cx_c, cy_c, cx_c + dx * 28, cy_c), fill=_rgba(gold_rgb, 175), width=3)

    # 3. Masthead bar
    _spark(draw, 102, 108, 12, gold_hex)
    eyebrow = (
        "M E Y A Y A   /   C O M P A N I O N   P R E V I E W"
        if preview
        else "M E Y A Y A   /   S O U L - B O U N D   G U A R D I A N"
    )
    draw_text(draw, (130, 108), eyebrow, _sans_bold(24), gold_hex, anchor="lm")

    # Right rarity / alignment pill
    pill_font = _sans_bold(22)
    pill_label = f"✦  {badge_text}"
    pill_w = round(measure_text(draw, pill_label, pill_font)) + 52
    px1 = w - 84
    px0 = px1 - pill_w
    draw.rounded_rectangle(
        (px0, 82, px1, 134),
        radius=26,
        fill=_rgba(blend(accent_rgb, (20, 16, 30), 0.78), 235),
        outline=_rgba(gold_rgb if g.summon_chance or g.rarity == "Sovereign" else accent_hi, 200),
        width=2,
    )
    draw_text(draw, ((px0 + px1) / 2, 108), pill_label, pill_font, gold_hex, anchor="mm")
    draw.line((82, 158, w - 82, 158), fill=_rgba(accent_hi, 60), width=2)

    # 4. Left Sanctuary Showcase Card (x=82..804, y=188..1190)
    sx0, sy0, sx1, sy1 = 82, 188, 804, 1190
    s_cx = (sx0 + sx1) // 2
    draw.rounded_rectangle(
        (sx0, sy0, sx1, sy1),
        radius=34,
        fill=panel_fill,
        outline=_rgba(accent_hi, 95),
        width=2,
    )

    # Owner header inside sanctuary
    draw_text(draw, (s_cx, 224), "S O U L   B O N D E D   T O", _sans_bold(18), muted, anchor="mm")
    owner_font, owner_label = _fit_line(draw, owner, 640, 44, minimum=26, font_factory=_serif)
    draw_text(draw, (s_cx, 270), owner_label, owner_font, ivory, anchor="mm")

    # Sanctuary glow + smooth antialiased halo/seal + companion artwork
    stage_cy = 672
    _draw_sanctuary_emblem(canvas, s_cx, stage_cy, 290, accent_rgb, gold_rgb, alignment)
    art = _guardian_artwork_only(g, 560)
    canvas.alpha_composite(art, (s_cx - art.width // 2, stage_cy - art.height // 2))
    draw = ImageDraw.Draw(canvas)

    # Bottom role plate inside sanctuary
    draw.line((sx0 + 64, 1024, sx1 - 64, 1024), fill=_rgba(accent_hi, 75), width=2)
    _spark(draw, s_cx, 1024, 9, gold_hex)
    role_font, role_label = _fit_line(draw, g.role, 640, 31, minimum=21, font_factory=_serif)
    draw_text(draw, (s_cx, 1074), role_label, role_font, accent_hex, anchor="mm")
    sub_meta = f"{g.affinity_name}  ·  {g.owner_class}"
    sub_font, sub_label = _fit_line(draw, sub_meta, 640, 24, minimum=18, font_factory=font)
    draw_text(draw, (s_cx, 1130), sub_label, sub_font, muted, anchor="mm")

    # 5. Right Editorial Dossier (x=852..1918, y=188..1190)
    rx0, rx1 = 852, 1918
    rw = rx1 - rx0

    # Guardian Hero Name + Subtitle
    name_font, name_label = _fit_line(draw, g.name, rw, 78, minimum=42, font_factory=_serif)
    draw_text(draw, (rx0, 192), name_label, name_font, ivory)
    subtitle_font, subtitle_label = _fit_line(
        draw,
        f"{g.affinity_name} Affinity   ·   Bound to {g.owner_class}",
        rw,
        29,
        minimum=21,
        font_factory=font,
    )
    draw_text(draw, (rx0 + 2, 292), subtitle_label, subtitle_font, accent_hex)

    # Vitals (HP / MP) + Soul Bond Progress Meter (y=350..500)
    vitals_y0, vitals_y1 = 354, 502
    left_v_w = 508
    draw.rounded_rectangle(
        (rx0, vitals_y0, rx0 + left_v_w, vitals_y1),
        radius=26,
        fill=panel_fill,
        outline=_rgba(accent_hi, 72),
        width=2,
    )
    # Divider inside HP/MP tile
    mid_v = rx0 + left_v_w // 2
    draw.line((mid_v, vitals_y0 + 28, mid_v, vitals_y1 - 28), fill=_rgba(accent_hi, 55), width=2)
    draw_text(draw, (rx0 + 36, vitals_y0 + 26), "VITALITY · HP", _sans_bold(18), muted)
    hp_font, hp_str = _fit_line(draw, f"{g.max_hp:,}", 196, 52, minimum=30, font_factory=_serif)
    draw_text(draw, (rx0 + 36, vitals_y0 + 66), hp_str, hp_font, "#f7a4c2")
    draw_text(draw, (mid_v + 34, vitals_y0 + 26), "SPIRIT · MP", _sans_bold(18), muted)
    mp_font, mp_str = _fit_line(draw, f"{g.max_mp:,}", 196, 52, minimum=30, font_factory=_serif)
    draw_text(draw, (mid_v + 34, vitals_y0 + 66), mp_str, mp_font, "#9fc5ff")

    # Soul Bond Card with smooth progress bar
    bond_x0 = rx0 + left_v_w + 26
    draw.rounded_rectangle(
        (bond_x0, vitals_y0, rx1, vitals_y1),
        radius=26,
        fill=panel_fill,
        outline=_rgba(gold_rgb, 85),
        width=2,
    )
    draw_text(draw, (bond_x0 + 34, vitals_y0 + 26), "SOUL BOND", _sans_bold(18), muted)
    draw_text(draw, (rx1 - 34, vitals_y0 + 24), f"{g.bond} / 100", _sans_bold(32), gold_hex, anchor="ra")
    bar_x0, bar_x1 = bond_x0 + 34, rx1 - 34
    bar_y0, bar_y1 = vitals_y0 + 92, vitals_y0 + 114
    draw.rounded_rectangle((bar_x0, bar_y0, bar_x1, bar_y1), radius=11, fill=(44, 35, 58, 255))
    bond_pct = max(0.0, min(1.0, g.bond / 100.0))
    fill_w = max(24, round((bar_x1 - bar_x0) * bond_pct)) if bond_pct > 0 else 0
    if fill_w:
        draw.rounded_rectangle(
            (bar_x0, bar_y0, min(bar_x1, bar_x0 + fill_w), bar_y1),
            radius=11,
            fill=accent_hex if bond_pct < 0.85 else gold_hex,
        )

    # Combat Stats Trio (ATK / DEF / SPD) (y=524..646)
    stat_y0, stat_y1 = 524, 648
    stat_gap = 24
    stat_w = (rw - stat_gap * 2) // 3
    for idx, (label_txt, val, tint) in enumerate(
        (
            ("ATTACK", g.attack, "#f5a0b8"),
            ("DEFENSE", g.defense, "#9fc4f8"),
            ("SPEED", g.speed, gold_hex),
        )
    ):
        tx0 = rx0 + idx * (stat_w + stat_gap)
        tx1 = tx0 + stat_w
        draw.rounded_rectangle(
            (tx0, stat_y0, tx1, stat_y1),
            radius=24,
            fill=panel_fill,
            outline=_rgba(accent_hi, 65),
            width=2,
        )
        # Subtle colored top indicator bar neatly inset below top border
        draw.rounded_rectangle((tx0 + 30, stat_y0 + 12, tx0 + 92, stat_y0 + 18), radius=3, fill=tint)
        draw_text(draw, (tx0 + 30, stat_y0 + 28), label_txt, _sans_bold(17), muted)
        val_font, val_str = _fit_line(draw, f"{val:,}", stat_w - 60, 44, minimum=26, font_factory=_sans_bold)
        draw_text(draw, (tx0 + 30, stat_y0 + 58), val_str, val_font, ivory)

    # Blessing & Trade-off Grimoire Panel (y=672..942)
    by0, by1 = 672, 944
    draw.rounded_rectangle(
        (rx0, by0, rx1, by1),
        radius=28,
        fill=panel_fill,
        outline=_rgba(accent_hi, 88),
        width=2,
    )
    # Left luminous accent spine
    draw.rounded_rectangle((rx0 + 22, by0 + 28, rx0 + 30, by1 - 28), radius=4, fill=gold_hex)
    blessing_font, blessing_title = _fit_line(
        draw, f"✦  {g.blessing}", rw - 92, 36, minimum=24, font_factory=_serif
    )
    draw_text(draw, (rx0 + 54, by0 + 26), blessing_title, blessing_font, accent_hex)
    _draw_wrapped(
        draw,
        (rx0 + 54, by0 + 84, rw - 92, 108),
        g.blessing_text,
        28,
        soft_text,
        minimum=21,
        line_gap=10,
        font_factory=font,
        max_lines=3,
    )
    # Clean trade-off strip at bottom of blessing panel
    draw.line((rx0 + 54, by1 - 74, rx1 - 38, by1 - 74), fill=_rgba(accent_hi, 48), width=2)
    trade_font, trade_label = _fit_line(
        draw, f"Trade-off: {g.weakness}", rw - 92, 24, minimum=18, font_factory=font
    )
    draw_text(draw, (rx0 + 54, by1 - 54), trade_label, trade_font, "#d9b3c4")

    # Lore & Voice Quote Card (y=968..1190)
    qy0, qy1 = 968, 1190
    draw.rounded_rectangle(
        (rx0, qy0, rx1, qy1),
        radius=28,
        fill=(20, 15, 30, 215),
        outline=_rgba(gold_rgb, 65),
        width=2,
    )
    # Subtle oversized ornamental quote mark (blended softly into panel tone)
    quote_tint = blend((20, 15, 30), gold_rgb, 0.28)
    quote_tint_hex = f"#{quote_tint[0]:02x}{quote_tint[1]:02x}{quote_tint[2]:02x}"
    draw_text(draw, (rx0 + 24, qy0 + 8), "\u201c", _serif_italic(118), quote_tint_hex)
    lore_line, voice_quote = GUARDIAN_PERSONALITIES[g.species]
    lore_end_y = _draw_wrapped(
        draw,
        (rx0 + 96, qy0 + 34, rw - 132, 82),
        lore_line,
        26,
        soft_text,
        minimum=20,
        line_gap=8,
        font_factory=font,
        max_lines=2,
    )
    _draw_wrapped(
        draw,
        (rx0 + 96, max(qy0 + 114, lore_end_y + 12), rw - 132, 82),
        f'"{voice_quote}"',
        30,
        gold_hex,
        minimum=22,
        line_gap=8,
        font_factory=_serif_italic,
        max_lines=2,
    )

    # 6. Footer Caption
    footer_text = (
        "PREVIEW ONLY   ·   YOUR BOUND COMPANION IS UNCHANGED"
        if preview
        else (
            f"EXCLUSIVE SOVEREIGN   ·   BOUND TO {alignment.upper()} ALONE"
            if g.rarity == "Sovereign"
            else "ONE AWAKENING   ·   ONE COMPANION   ·   A LITTLE COURAGE BESIDE YOUR SOUL"
        )
    )
    draw_text(draw, (w / 2, h - 78), footer_text, _sans_bold(19), muted, anchor="mm")

    final = canvas.convert("RGB").resize((1000, 660), Image.Resampling.LANCZOS)
    return png(final)


def battle_card(battle: GuardianBattle) -> bytes:
    image = Image.new("RGB", (1000, 660))
    d = ImageDraw.Draw(image)
    for y in range(660):
        d.line((0, y, 1000, y), fill=blend((40, 51, 79), (131, 165, 144), min(1, y / 480)))
    fit(d, (500, 35), f"MEYAYA / GUARDIAN ARENA · MOVE {battle.moves}", 22, width=900)
    for i, (f, position) in enumerate(zip(battle.fighters, ((95, 250), (620, 75)), strict=False)):
        x, y = position
        d.ellipse((x - 5, y + 240, x + 290, y + 280), fill="#607c76", outline="#a5c4a5", width=3)
        art = creature(f.guardian, 285, back=i == 0)
        if battle.finished and battle.winner_id not in (None, f.guardian.owner_id):
            alpha = art.getchannel("A")
            art = ImageOps.grayscale(art).convert("RGBA")
            art.putalpha(alpha)
        image.paste(art, position, art)
        bx, by = (560, 373) if i == 0 else (35, 84)
        d.rounded_rectangle(
            (bx, by, bx + 400, by + 130),
            radius=18,
            fill="#1c2335",
            outline=f.guardian.color,
            width=2,
        )
        fit(
            d, (bx + 200, by + 27), f"{f.guardian.name} · {f.guardian.affinity_name}", 23, width=370
        )
        fit(
            d,
            (bx + 200, by + 59),
            f"{f.owner_name} · HP {f.hp}/{f.guardian.max_hp} · MP {f.mp}/{f.guardian.max_mp}",
            18,
            width=370,
        )
        d.rounded_rectangle((bx + 20, by + 83, bx + 380, by + 96), radius=6, fill="#343c4c")
        width = int(360 * f.hp / f.guardian.max_hp)
        if width:
            d.rectangle((bx + 20, by + 83, bx + 20 + width, by + 96), fill=f.guardian.color)
        status = (
            "DRAW"
            if battle.finished and battle.winner_id is None
            else (
                ("WON" if battle.winner_id == f.guardian.owner_id else "LOST")
                if battle.finished
                else "WARD READY" if f.guarded else "YOUR TURN" if battle.actor is f else "WAITING"
            )
        )
        fit(d, (bx + 200, by + 113), status, 17, color=f.guardian.color, width=365)
    d.rounded_rectangle((24, 533, 976, 641), radius=18, fill="#182134", outline="#dde5e7", width=2)
    for index, event in enumerate(reversed(battle.history)):
        fit(d, (500, 550 + index * 24), event, 18, width=915)
    fit(
        d,
        (500, 626),
        (
            "Battle complete · fantasy identities unchanged"
            if battle.finished
            else f"{battle.actor.owner_name}, choose your guardian's move below."
        ),
        16,
        width=900,
    )
    return png(image)
