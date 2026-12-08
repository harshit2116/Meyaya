"""One Piece-inspired Wanted Bounty Poster generator with anime-ink avatar filter."""

from __future__ import annotations

from collections import OrderedDict, deque
from dataclasses import dataclass
from functools import lru_cache
from io import BytesIO
import math
from pathlib import Path
from random import Random
from secrets import SystemRandom
import threading
import unicodedata

from PIL import Image, ImageChops, ImageDraw, ImageEnhance, ImageFilter, ImageFont, ImageOps

from bot.services.aura_archive import _asset
from bot.services.card_renderer import CardFont, font

POSTER_SIZE = (900, 1260)
PHOTO_BOX = (82, 238, 818, 768)  # 736 x 530
PHOTO_SIZE = (PHOTO_BOX[2] - PHOTO_BOX[0], PHOTO_BOX[3] - PHOTO_BOX[1])

INK = "#392921"
INK_DARK = "#2c1e17"
MATTE_BG = "#4c3b33"
PARCHMENT_TOP = (228, 215, 194)
PARCHMENT_BOT = (212, 194, 167)

_RNG = SystemRandom()
_HISTORY_LOCK = threading.Lock()
_RECENT_TEMPLATES: OrderedDict[int, deque[str]] = OrderedDict()
_RECENT_TIERS: OrderedDict[int, str] = OrderedDict()
_MAX_TRACKED_USERS = 512
_RECENT_TEMPLATE_WINDOW = 8


@dataclass(frozen=True, slots=True)
class BountyRoll:
    """One randomized One Piece-style bounty roll."""

    berries: int
    tier_title: str
    condition: str
    epithet: str
    verdict: str
    accent_color: int
    pirate_name: str = ""

    @property
    def formatted_berries(self) -> str:
        return f"{self.berries:,}-"


# Authentic One Piece bounty tiers (weighted so Emperor / Pirate King / Mascot rare pulls
# feel exciting while still surfacing regularly across server sessions).
_BOUNTY_TIERS: tuple[tuple[int, str, tuple[int, ...], tuple[str, ...], str, int], ...] = (
    (
        6,
        "Mascot · Emergency Food",
        (50, 100, 100, 500, 1_000),
        ("Cotton Candy Lover", "Harmless Stowaway", "Server Mascot", "Pet of the Crew"),
        "The Marines genuinely thought you were the crew's pet.",
        0xF4A261,
    ),
    (
        19,
        "East Blue Menace",
        (
            3_000_000,
            5_000_000,
            8_000_000,
            12_000_000,
            15_000_000,
            20_000_000,
            24_000_000,
            30_000_000,
        ),
        ("East Blue Rookie", "Barrel Stowaway", "Tavern Troublemaker", "Rookie Menace"),
        "Making waves in the weakest sea - Marine HQ just noticed your name.",
        0xE9C46A,
    ),
    (
        27,
        "Grand Line Supernova",
        (
            55_000_000,
            79_000_000,
            100_000_000,
            120_000_000,
            165_000_000,
            200_000_000,
            250_000_000,
            300_000_000,
            320_000_000,
        ),
        ("Worst Generation", "Grand Line Wildcard", "Storm Chaser", "Sabaody Threat"),
        "Over 100 million Berries - officially flagged as a Supernova to watch.",
        0xE76F51,
    ),
    (
        26,
        "New World Commander",
        (
            400_000_000,
            500_000_000,
            600_000_000,
            700_000_000,
            860_000_000,
            930_000_000,
            1_057_000_000,
            1_111_000_000,
            1_320_000_000,
            1_390_000_000,
        ),
        ("Demon of the New World", "Warlord Candidate", "First Mate Menace", "Buster Call Target"),
        "Vice Admirals sweat whenever you enter the voice channel.",
        0xD62828,
    ),
    (
        14,
        "Emperor of the Sea",
        (
            2_247_600_000,
            3_000_000_000,
            3_189_000_000,
            3_590_000_000,
            3_996_000_000,
            4_048_900_000,
            4_388_000_000,
            4_611_100_000,
        ),
        ("Emperor of the Sea", "Sovereign of Chaos", "Fifth Emperor", "Ruler of the New World"),
        "The World Government tried to censor this poster and failed.",
        0xB5179E,
    ),
    (
        8,
        "Pirate King Legend",
        (5_046_000_000, 5_200_000_000, 5_564_800_000),
        ("King of the Pirates", "Myth of Laugh Tale", "Living Legend"),
        "A bounty written into history - even the Admirals are clocking out early.",
        0xFFB703,
    ),
)


# Only One Piece family names (e.g. MONKEY·D, GOL·D, RORONOA) or iconic titles/epithets
# (e.g. RED-HAIRED, KING·OF·BEASTS, HAWK-EYE) so every roll pairs cleanly with {name}.
_TIER_NAME_TEMPLATES: dict[str, tuple[str, ...]] = {
    "Mascot · Emergency Food": (
        "TONY·TONY·{name}",
        "COTTON·CANDY·{name}",
        "GOD·{name}",
        "SNIPER·KING·{name}",
    ),
    "East Blue Menace": (
        "CAPTAIN·{name}",
        "CAT·BURGLAR·{name}",
        "BLACK·LEG·{name}",
        "PIRATE·HUNTER·{name}",
        "WHITE·HUNTER·{name}",
        "IRON·MACE·{name}",
        "GENIUS·JESTER·{name}",
    ),
    "Grand Line Supernova": (
        "RORONOA·{name}",
        "TRAFALGAR·D·{name}",
        "EUSTASS·{name}",
        "NICO·{name}",
        "VINSMOKE·{name}",
        "SOUL·KING·{name}",
        "DEVIL·CHILD·{name}",
        "CYBORG·{name}",
        "JEWELRY·{name}",
        "BARTHOLOMEW·{name}",
    ),
    "New World Commander": (
        "PORTGAS·D·{name}",
        "FIRE·FIST·{name}",
        "DONQUIXOTE·{name}",
        "DRACULE·{name}",
        "HAWK-EYE·{name}",
        "BOA·{name}",
        "PIRATE·EMPRESS·{name}",
        "CHARLOTTE·{name}",
        "PHOENIX·{name}",
        "FLAME·EMPEROR·{name}",
        "WILDFIRE·{name}",
        "ONI·PRINCESS·{name}",
    ),
    "Emperor of the Sea": (
        "MONKEY·D·{name}",
        "STRAW·HAT·{name}",
        "RED-HAIRED·{name}",
        "MARSHALL·D·{name}",
        "KING·OF·BEASTS·{name}",
        "BUGGY·D·{name}",
        "HEAVENLY·DEMON·{name}",
        "DARK·KING·{name}",
    ),
    "Pirate King Legend": (
        "GOL·D·{name}",
        "ROCKS·D·{name}",
        "EDWARD·{name}",
        "SILVERS·{name}",
        "SUN·GOD·{name}",
        "JOY·BOY·{name}",
        "PIRATE·KING·{name}",
    ),
}


def extract_first_name(value: str, *, max_len: int = 12) -> str:
    """Keep only the clean first name so long names like 'Ayaya the great' become 'AYAYA'."""
    cleaned = "".join(
        ch for ch in str(value) if unicodedata.category(ch) not in {"So", "Mn", "Cf", "Cc"}
    )
    # Split on whitespace first; if it's one long underscore-joined handle, split on '_' too.
    words = [w.strip("·•|-_.,!?\"'()[]{}") for w in cleaned.split()]
    words = [w for w in words if w]
    if not words:
        return "PIRATE"
    first = words[0]
    if len(words) == 1 and "_" in first and len(first) > max_len:
        parts = [p for p in first.split("_") if p]
        if parts:
            first = parts[0]
    first = first[:max_len].strip()
    if not first:
        return "PIRATE"
    return first.upper() if all(ord(ch) < 0x3000 for ch in first) else first


def format_one_piece_name(
    display_name: str,
    tier_title: str,
    *,
    exclude_templates: set[str] | None = None,
) -> str:
    """Generate a One Piece character-style poster name from the user's first name."""
    first = extract_first_name(display_name)
    templates = _TIER_NAME_TEMPLATES.get(tier_title, ("MONKEY·D·{name}", "RORONOA·{name}"))
    # Avoid awkward duplicates like MONKEY·D·MONKEY or KING·KING.
    first_upper = first.casefold()
    base_candidates = [
        tpl for tpl in templates if tpl == "{name}" or tpl.split("·", 1)[0].casefold() != first_upper
    ] or list(templates)
    if exclude_templates:
        fresh = [tpl for tpl in base_candidates if tpl not in exclude_templates]
        candidates = fresh or base_candidates
    else:
        candidates = base_candidates
    chosen = _RNG.choice(candidates)
    return chosen.format(name=first)


def _pick_template_for_user(display_name: str, tier_title: str, user_id: int | None) -> str:
    if user_id is None:
        return format_one_piece_name(display_name, tier_title)
    first = extract_first_name(display_name)
    templates = _TIER_NAME_TEMPLATES.get(tier_title, ("MONKEY·D·{name}", "RORONOA·{name}"))
    first_upper = first.casefold()
    base_candidates = [
        tpl for tpl in templates if tpl == "{name}" or tpl.split("·", 1)[0].casefold() != first_upper
    ] or list(templates)
    with _HISTORY_LOCK:
        recent = _RECENT_TEMPLATES.get(user_id)
        excluded = set(recent) if recent else set()
    fresh = [tpl for tpl in base_candidates if tpl not in excluded]
    chosen = _RNG.choice(fresh or base_candidates)
    with _HISTORY_LOCK:
        history = _RECENT_TEMPLATES.get(user_id)
        if history is None:
            history = deque(maxlen=_RECENT_TEMPLATE_WINDOW)
            _RECENT_TEMPLATES[user_id] = history
        else:
            _RECENT_TEMPLATES.move_to_end(user_id)
        history.append(chosen)
        while len(_RECENT_TEMPLATES) > _MAX_TRACKED_USERS:
            _RECENT_TEMPLATES.popitem(last=False)
    return chosen.format(name=first)


def roll_bounty(display_name: str = "", *, user_id: int | None = None) -> BountyRoll:
    """Generate a weighted One Piece-inspired bounty roll with per-user anti-repeat."""
    last_tier: str | None = None
    if user_id is not None:
        with _HISTORY_LOCK:
            last_tier = _RECENT_TIERS.get(user_id)
    weights: list[float] = [
        tier[0] * (0.35 if last_tier is not None and tier[1] == last_tier else 1.0)
        for tier in _BOUNTY_TIERS
    ]
    _, tier_title, amounts, epithets, verdict, accent = _RNG.choices(
        _BOUNTY_TIERS, weights=weights, k=1
    )[0]
    if user_id is not None:
        with _HISTORY_LOCK:
            _RECENT_TIERS[user_id] = tier_title
            _RECENT_TIERS.move_to_end(user_id)
            while len(_RECENT_TIERS) > _MAX_TRACKED_USERS:
                _RECENT_TIERS.popitem(last=False)
    berries = _RNG.choice(amounts)
    # Iconic occasional Sanji "ONLY ALIVE" gag (8% chance on non-mascot rolls).
    if berries <= 1_000:
        condition = "DEAD OR ALIVE" if _RNG.random() < 0.75 else "ONLY ALIVE"
    else:
        condition = "ONLY ALIVE" if _RNG.random() < 0.08 else "DEAD OR ALIVE"
    pirate_name = (
        _pick_template_for_user(display_name, tier_title, user_id) if display_name else ""
    )
    return BountyRoll(
        berries=berries,
        tier_title=tier_title,
        condition=condition,
        epithet=_RNG.choice(epithets),
        verdict=verdict,
        accent_color=accent,
        pirate_name=pirate_name,
    )


def _clean_poster_name(value: str, limit: int = 28) -> str:
    cleaned = "".join(
        ch for ch in str(value) if unicodedata.category(ch) not in {"So", "Mn", "Cf", "Cc"}
    )
    words = [w for w in cleaned.split() if w]
    if not words:
        return "PIRATE"
    joined = "·".join(words)[:limit].strip("·")
    return joined.upper() if all(ord(ch) < 0x3000 for ch in joined) else joined


@lru_cache(maxsize=32)
def _serif_bold(size: int) -> CardFont:
    for path in (
        "C:/Windows/Fonts/timesbd.ttf",
        "C:/Windows/Fonts/georgiab.ttf",
        "/usr/share/fonts/truetype/dejavu/DejaVuSerif-Bold.ttf",
        "/usr/share/fonts/truetype/liberation/LiberationSerif-Bold.ttf",
    ):
        if Path(path).is_file():
            return ImageFont.truetype(path, size)
    return font(size)


def _pick_poster_font(text: str, size: int) -> CardFont:
    if all(ord(ch) < 0x3000 for ch in text):
        return _serif_bold(size)
    return font(size)


def _render_stretched_text(
    text: str,
    size: int,
    color: str,
    *,
    scale_x: float = 1.0,
    tracking: int = 0,
    max_width: int | None = None,
) -> Image.Image:
    """Render bold serif text with optional letter-spacing and horizontal condensation."""
    chosen = _pick_poster_font(text, size)
    probe = ImageDraw.Draw(Image.new("RGBA", (16, 16)))

    if tracking > 0 and len(text) > 1:
        advances = [max(1, round(probe.textlength(ch, font=chosen))) for ch in text]
        raw_w = sum(advances) + tracking * (len(text) - 1) + 24
        raw_h = round(size * 1.45) + 20
        canvas = Image.new("RGBA", (raw_w, raw_h), (0, 0, 0, 0))
        draw = ImageDraw.Draw(canvas)
        cx = 12
        for ch, adv in zip(text, advances, strict=True):
            draw.text((cx, 8), ch, font=chosen, fill=color)
            cx += adv + tracking
    else:
        bbox = probe.textbbox((0, 0), text, font=chosen)
        raw_w = max(8, round(bbox[2] - bbox[0]) + 24)
        raw_h = max(8, round(bbox[3] - bbox[1]) + 24)
        canvas = Image.new("RGBA", (raw_w, raw_h), (0, 0, 0, 0))
        ImageDraw.Draw(canvas).text((12 - bbox[0], 12 - bbox[1]), text, font=chosen, fill=color)

    trim = canvas.getbbox()
    if trim is not None:
        canvas = canvas.crop(trim)

    target_w = max(1, round(canvas.width * scale_x))
    target_h = canvas.height
    if max_width is not None and target_w > max_width:
        # Condense horizontally first down to a floor, then scale uniformly if still too wide.
        min_w = max(1, round(canvas.width * min(scale_x, 0.48)))
        if max_width >= min_w:
            target_w = max_width
        else:
            ratio = max_width / min_w
            target_w = max_width
            target_h = max(1, round(target_h * ratio))

    if (target_w, target_h) != canvas.size:
        canvas = canvas.resize((target_w, target_h), Image.Resampling.LANCZOS)
    return canvas


@lru_cache(maxsize=1)
def _berry_emblem() -> Image.Image:
    """Draw the iconic One Piece Berry/Belly symbol at 3x supersampling."""
    scale = 3
    w, h = 64 * scale, 84 * scale
    img = Image.new("RGBA", (w, h), (0, 0, 0, 0))
    draw = ImageDraw.Draw(img)

    # Stylized bold serif 'B' core
    b_font = _serif_bold(64 * scale)
    draw.text((w // 2, h // 2 + 2 * scale), "B", font=b_font, anchor="mm", fill=INK)

    # Twin vertical curved Berry bars piercing through the B
    bar_w = 4 * scale
    x_left = w // 2 - 6 * scale
    x_right = w // 2 + 5 * scale
    draw.line((x_left, 6 * scale, x_left, h - 6 * scale), fill=INK, width=bar_w)
    draw.line((x_right, 6 * scale, x_right, h - 6 * scale), fill=INK, width=bar_w)
    # Vintage top & bottom curl hooks
    draw.arc((x_left - 8 * scale, 4 * scale, x_right + 8 * scale, 22 * scale), 190, 350, fill=INK, width=3 * scale)
    draw.arc((x_left - 8 * scale, h - 22 * scale, x_right + 8 * scale, h - 4 * scale), 10, 170, fill=INK, width=3 * scale)

    trim = img.getbbox()
    if trim is not None:
        img = img.crop(trim)
    return img.resize((max(1, img.width // scale), max(1, img.height // scale)), Image.Resampling.LANCZOS)


@lru_cache(maxsize=1)
def _side_scroll() -> Image.Image:
    """Draw the ornate One Piece curly S-scroll bracket at 3x supersampling."""
    s = 3
    w, h = 64 * s, 360 * s
    img = Image.new("RGBA", (w, h), (0, 0, 0, 0))
    draw = ImageDraw.Draw(img)
    stroke = 6 * s

    # Top curl hook
    draw.arc((18 * s, 6 * s, 54 * s, 46 * s), 130, 360, fill=INK, width=stroke)
    draw.ellipse((42 * s, 20 * s, 54 * s, 32 * s), fill=INK)

    # Upper graceful wave curve descending to center scroll
    pts_top: list[tuple[float, float]] = []
    for i in range(41):
        t = i / 40.0
        x = 24 * s + math.sin(t * math.pi) * 14 * s
        y = 32 * s + t * 130 * s
        pts_top.append((x, y))
    draw.line(pts_top, fill=INK, width=stroke, joint="curve")

    # Center double-cusp flourish
    draw.arc((8 * s, 140 * s, 46 * s, 178 * s), 250, 110, fill=INK, width=stroke)
    draw.arc((8 * s, 178 * s, 46 * s, 216 * s), 250, 110, fill=INK, width=stroke)

    # Lower graceful wave descending to bottom spiral
    pts_bot: list[tuple[float, float]] = []
    for i in range(41):
        t = i / 40.0
        x = 24 * s + math.sin(t * math.pi) * 14 * s
        y = 198 * s + t * 130 * s
        pts_bot.append((x, y))
    draw.line(pts_bot, fill=INK, width=stroke, joint="curve")

    # Bottom curl hook
    draw.arc((18 * s, 312 * s, 54 * s, 352 * s), 0, 230, fill=INK, width=stroke)
    draw.ellipse((42 * s, 326 * s, 54 * s, 338 * s), fill=INK)

    return img.resize((w // s, h // s), Image.Resampling.LANCZOS)


@lru_cache(maxsize=1)
def _parchment_grain(size: tuple[int, int]) -> Image.Image:
    """Create deterministic vintage parchment grain + subtle aging speckles."""
    w, h = size
    rng = Random(15218633)
    # Build at half-res then upscale softly for natural paper fiber texture.
    gw, gh = w // 2, h // 2
    grain = Image.new("L", (gw, gh))
    grain.putdata([rng.randint(114, 142) for _ in range(gw * gh)])
    grain = grain.resize(size, Image.Resampling.BILINEAR)
    return grain


def _apply_one_piece_filter(avatar_bytes: bytes, fallback_name: str) -> Image.Image:
    """Transform a Discord avatar into a One Piece anime/manga wanted-poster photograph."""
    art = _asset(avatar_bytes) if avatar_bytes else None
    if art is None:
        # Fallback parchment silhouette portrait with bold serif initial.
        art = Image.new("RGBA", PHOTO_SIZE, "#c7b191")
        draw = ImageDraw.Draw(art)
        cx, cy = PHOTO_SIZE[0] // 2, PHOTO_SIZE[1] // 2
        draw.ellipse((cx - 120, cy - 120, cx + 120, cy + 120), fill="#b39a79", outline=INK, width=4)
        initial = (fallback_name[:1] or "?").upper()
        draw.text((cx, cy), initial, font=_pick_poster_font(initial, 170), anchor="mm", fill=INK)
        base = art.convert("RGB")
    else:
        # Center slightly high (0.36) so faces/heads stay framed cleanly in the landscape window.
        fitted = ImageOps.fit(
            art.convert("RGB"),
            PHOTO_SIZE,
            method=Image.Resampling.LANCZOS,
            centering=(0.5, 0.36),
        )
        # 1) Mild cel-shaded anime smoothing while keeping sharp eye/hair features.
        cel = fitted.filter(ImageFilter.MedianFilter(size=3))
        base = Image.blend(fitted, cel, 0.36)
        base = ImageEnhance.Contrast(base).enhance(1.16)
        base = ImageEnhance.Color(base).enhance(0.95)

        # 2) Warm One Piece poster palette grading (parchment cream whites, espresso shadows).
        r, g, b = base.split()
        r = r.point(lambda v: min(244, max(38, round(40 + v * 0.80))))
        g = g.point(lambda v: min(230, max(28, round(30 + v * 0.77))))
        b = b.point(lambda v: min(204, max(22, round(22 + v * 0.69))))
        graded = Image.merge("RGB", (r, g, b))
        warm_wash = Image.new("RGB", PHOTO_SIZE, (226, 206, 174))
        base = Image.blend(graded, warm_wash, 0.19)

        # 3) Hand-drawn Oda-style sepia manga ink outlines extracted from luminance edges.
        gray = fitted.convert("L").filter(ImageFilter.GaussianBlur(0.6))
        edges = gray.filter(ImageFilter.FIND_EDGES)
        # Map strong edges (>30) cleanly into alpha for espresso ink lines.
        edge_alpha = edges.point(lambda v: 0 if v < 30 else min(175, round((v - 30) * 1.45)))
        ink_layer = Image.new("RGBA", PHOTO_SIZE, (42, 27, 20, 0))
        ink_layer.putalpha(edge_alpha)
        base_rgba = base.convert("RGBA")
        base_rgba.alpha_composite(ink_layer)
        base = base_rgba.convert("RGB")

    # 4) Subtle vintage printed paper grain + warm corner vignette.
    grain_rgb = _parchment_grain(PHOTO_SIZE).convert("RGB")
    base = ImageChops.soft_light(base, grain_rgb)

    vignette = Image.new("L", PHOTO_SIZE, 255)
    vdraw = ImageDraw.Draw(vignette)
    for inset, val in ((0, 178), (12, 205), (26, 228), (44, 245)):
        vdraw.rectangle(
            (inset, inset, PHOTO_SIZE[0] - inset, PHOTO_SIZE[1] - inset),
            outline=val,
            width=14,
        )
    vignette = vignette.filter(ImageFilter.GaussianBlur(24))
    dark_edge = Image.new("RGB", PHOTO_SIZE, (62, 43, 33))
    return Image.composite(base, dark_edge, vignette)


@lru_cache(maxsize=1)
def _base_poster() -> Image.Image:
    """Build the cached full-bleed aged parchment poster with WANTED, scrolls, and MARINE."""
    w, h = POSTER_SIZE

    # Full-bleed aged parchment body (fills the entire Discord card edge-to-edge)
    strip = Image.new("RGB", (1, h))
    strip.putdata(
        [
            (
                round(PARCHMENT_TOP[0] + (PARCHMENT_BOT[0] - PARCHMENT_TOP[0]) * (y / max(1, h - 1))),
                round(PARCHMENT_TOP[1] + (PARCHMENT_BOT[1] - PARCHMENT_TOP[1]) * (y / max(1, h - 1))),
                round(PARCHMENT_TOP[2] + (PARCHMENT_BOT[2] - PARCHMENT_TOP[2]) * (y / max(1, h - 1))),
            )
            for y in range(h)
        ]
    )
    paper = strip.resize((w, h))
    paper = ImageChops.soft_light(paper, _parchment_grain((w, h)).convert("RGB"))

    # Subtle aged darkening around the parchment edges
    edge_mask = Image.new("L", (w, h), 255)
    edraw = ImageDraw.Draw(edge_mask)
    edraw.rectangle((0, 0, w - 1, h - 1), outline=196, width=26)
    edge_mask = edge_mask.filter(ImageFilter.GaussianBlur(18))
    aged_rim = Image.new("RGB", (w, h), (174, 152, 122))
    canvas = Image.composite(paper, aged_rim, edge_mask).convert("RGBA")

    draw = ImageDraw.Draw(canvas)
    # Crisp thin outer ink border + authentic hand-drawn parchment edge distress hash lines
    draw.rectangle((0, 0, w - 1, h - 1), outline=INK_DARK, width=4)
    rng = Random(777)
    for y in (72, 174, 398, 658, 725, 956, 1154):
        for offset in range(0, 22, 6):
            length = rng.randint(10, 22)
            draw.line((3, y + offset, 3 + length, y + offset), fill="#7b6554", width=1)
            length_r = rng.randint(10, 22)
            draw.line((w - 4 - length_r, y + offset, w - 4, y + offset), fill="#7b6554", width=1)
    for x in (110, 290, 540, 740):
        for offset in range(0, 18, 6):
            length = rng.randint(8, 18)
            draw.line((x + offset, 3, x + offset, 3 + length), fill="#7b6554", width=1)
            draw.line((x + offset, h - 4 - length, x + offset, h - 4), fill="#7b6554", width=1)

    # Giant classic WANTED header spanning full width
    wanted_img = _render_stretched_text("WANTED", 206, INK, scale_x=0.88, tracking=4, max_width=820)
    canvas.alpha_composite(wanted_img, ((w - wanted_img.width) // 2, 24))

    # Left & Right ornate vintage S-scrolls flanking DEAD OR ALIVE through Berries
    left_scroll = _side_scroll()
    right_scroll = ImageOps.mirror(left_scroll)
    canvas.alpha_composite(left_scroll, (16, 796))
    canvas.alpha_composite(right_scroll, (w - 16 - right_scroll.width, 796))

    # Bottom-left tiny legal fine print + bottom-right bold MARINE stamp
    fine_font = _serif_bold(15)
    fine_lines = (
        "KONO POSTER WA MEYAYA GRAND LINE REGISTRY",
        "ISSUED UNDER WORLD GOVERNMENT AUTHORITY",
        "CLAIM BOUNTY AT YOUR OWN RISK - NO REFUNDS",
    )
    for idx, line in enumerate(fine_lines):
        draw.text((86, 1162 + idx * 22), line, font=fine_font, fill="#4c392f")

    marine_img = _render_stretched_text("MARINE", 84, INK, scale_x=0.72, tracking=2, max_width=252)
    canvas.alpha_composite(marine_img, (818 - marine_img.width, 1156))

    return canvas


def _compose_bounty_poster(
    avatar_bytes: bytes,
    display_name: str,
    bounty: BountyRoll,
    *,
    custom_epithet: str | None = None,
) -> Image.Image:
    """Compose the full-resolution 900x1260 RGBA Wanted Bounty Poster."""
    poster = _base_poster().copy()

    poster_name = bounty.pirate_name or extract_first_name(display_name)
    clean_name = _clean_poster_name(poster_name, 26)
    # 1) Paste One Piece manga-filtered user avatar into the central window
    filtered = _apply_one_piece_filter(avatar_bytes, clean_name)
    poster.paste(filtered.convert("RGBA"), (PHOTO_BOX[0], PHOTO_BOX[1]))

    draw = ImageDraw.Draw(poster)
    draw.rectangle(PHOTO_BOX, outline=INK_DARK, width=5)
    draw.rectangle(
        (PHOTO_BOX[0] - 4, PHOTO_BOX[1] - 4, PHOTO_BOX[2] + 4, PHOTO_BOX[3] + 4),
        outline="#7a6352",
        width=1,
    )

    # 2) DEAD OR ALIVE (or rare ONLY ALIVE) banner
    cond_img = _render_stretched_text(
        bounty.condition,
        68,
        INK,
        scale_x=0.92,
        tracking=8,
        max_width=718,
    )
    poster.alpha_composite(cond_img, ((POSTER_SIZE[0] - cond_img.width) // 2, 792))

    # 3) Tall condensed bold pirate name (classic MONKEY·D·LUFFY look)
    name_img = _render_stretched_text(
        clean_name,
        136,
        INK,
        scale_x=0.62 if len(clean_name) >= 7 else 0.78,
        tracking=2,
        max_width=712,
    )
    name_y = 884 + max(0, (124 - name_img.height) // 2)
    poster.alpha_composite(name_img, ((POSTER_SIZE[0] - name_img.width) // 2, name_y))

    # 4) Iconic Berry emblem + formatted Berries lockup
    berry_icon = _berry_emblem()
    amount_img = _render_stretched_text(
        bounty.formatted_berries,
        66,
        INK,
        scale_x=0.96,
        tracking=5,
        max_width=624,
    )
    gap = 18
    total_w = berry_icon.width + gap + amount_img.width
    start_x = (POSTER_SIZE[0] - total_w) // 2
    row_center_y = 1078
    poster.alpha_composite(berry_icon, (start_x, row_center_y - berry_icon.height // 2))
    poster.alpha_composite(amount_img, (start_x + berry_icon.width + gap, row_center_y - amount_img.height // 2))

    # Optional subtle custom epithet stamp above the photo frame if requested
    if custom_epithet:
        safe_ep = _clean_poster_name(custom_epithet, 28).replace("·", " ")
        if safe_ep:
            ep_img = _render_stretched_text(
                f'"{safe_ep}"',
                22,
                "#5c4234",
                scale_x=0.92,
                tracking=3,
                max_width=660,
            )
            poster.alpha_composite(ep_img, ((POSTER_SIZE[0] - ep_img.width) // 2, 204))

    return poster


def render_bounty_poster(
    avatar_bytes: bytes,
    display_name: str,
    bounty: BountyRoll,
    *,
    custom_epithet: str | None = None,
) -> bytes:
    """Render a 900x1260 One Piece-style Wanted Bounty Poster PNG."""
    poster = _compose_bounty_poster(avatar_bytes, display_name, bounty, custom_epithet=custom_epithet)
    buf = BytesIO()
    poster.convert("RGB").save(buf, format="PNG", optimize=True)
    return buf.getvalue()
