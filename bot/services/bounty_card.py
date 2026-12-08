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
GIF_POSTER_SIZE = (540, 756)
GIF_FRAME_COUNT = 16
GIF_FRAME_MS = 70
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

_RARE_TITLE_ICONS: dict[str, str] = {
    "pirate_king": "👑",
    "yonko": "⚡",
    "mascot": "🍭",
    "only_alive": "📛",
}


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
    rare_effect: str | None = None

    @property
    def formatted_berries(self) -> str:
        return f"{self.berries:,}-"

    @property
    def is_animated(self) -> bool:
        return self.rare_effect is not None

    @property
    def filename(self) -> str:
        return "bounty.gif" if self.is_animated else "bounty.png"

    @property
    def title_icon(self) -> str:
        if self.rare_effect is not None:
            return _RARE_TITLE_ICONS.get(self.rare_effect, "🏴‍☠️")
        return "🏴‍☠️"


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


# Every iconic One Piece character template lives in exactly one tier (zero generic fillers
# or multi-tier duplicates) so the entire roster surfaces fairly across rolls.
_TIER_NAME_TEMPLATES: dict[str, tuple[str, ...]] = {
    "Mascot · Emergency Food": (
        "TONY·TONY·{name}",
        "CHOPPER·{name}",
        "COTTON·CANDY·{name}",
        "GOD·USOPP·{name}",
        "BEPO·{name}",
    ),
    "East Blue Menace": (
        "CAPTAIN·{name}",
        "CAT·BURGLAR·{name}",
        "SOGEKING·{name}",
        "BUGGY·{name}",
        "ARLONG·{name}",
        "SMOKER·{name}",
        "KOBY·{name}",
        "ALVIDA·{name}",
    ),
    "Grand Line Supernova": (
        "RORONOA·{name}",
        "TRAFALGAR·D·{name}",
        "EUSTASS·{name}",
        "NICO·{name}",
        "VINSMOKE·{name}",
        "SOUL·KING·{name}",
        "CYBORG·{name}",
        "JINBE·{name}",
        "BARTHOLOMEW·{name}",
        "JEWELRY·{name}",
    ),
    "New World Commander": (
        "PORTGAS·D·{name}",
        "DONQUIXOTE·{name}",
        "DRACULE·{name}",
        "BOA·{name}",
        "CHARLOTTE·{name}",
        "SABO·{name}",
        "MARCO·{name}",
        "YAMATO·{name}",
        "KING·{name}",
        "KATAKURI·{name}",
    ),
    "Emperor of the Sea": (
        "MONKEY·D·{name}",
        "RED-HAIRED·{name}",
        "MARSHALL·D·{name}",
        "KAIDO·{name}",
        "SHANKS·{name}",
        "BIG·MOM·{name}",
        "BUGGY·D·{name}",
        "BLACKBEARD·{name}",
    ),
    "Pirate King Legend": (
        "GOL·D·{name}",
        "JOY·BOY·{name}",
        "ROCKS·D·{name}",
        "EDWARD·{name}",
        "SILVERS·{name}",
        "SUN·GOD·{name}",
    ),
}

_TIER_RARE_EFFECTS: dict[str, str] = {
    "Pirate King Legend": "pirate_king",
    "Emperor of the Sea": "yonko",
    "Mascot · Emergency Food": "mascot",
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
    rare_effect = _TIER_RARE_EFFECTS.get(tier_title)
    if rare_effect is None and condition == "ONLY ALIVE":
        rare_effect = "only_alive"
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
        rare_effect=rare_effect,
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


def _draw_lightning_bolt(
    draw: ImageDraw.ImageDraw,
    start: tuple[float, float],
    end: tuple[float, float],
    rng: Random,
    *,
    outer_color: tuple[int, int, int, int],
    core_color: tuple[int, int, int, int],
    outer_width: int = 7,
    core_width: int = 3,
    jitter: float = 24.0,
    segments: int = 6,
) -> None:
    pts: list[tuple[float, float]] = [start]
    dx = end[0] - start[0]
    dy = end[1] - start[1]
    length = math.hypot(dx, dy) or 1.0
    nx, ny = -dy / length, dx / length
    for step in range(1, segments):
        t = step / segments
        envelope = math.sin(t * math.pi)
        offset = rng.uniform(-jitter, jitter) * envelope
        pts.append((start[0] + dx * t + nx * offset, start[1] + dy * t + ny * offset))
    pts.append(end)
    draw.line(pts, fill=outer_color, width=outer_width, joint="curve")
    draw.line(pts, fill=core_color, width=core_width, joint="curve")


def _draw_sparkle(
    draw: ImageDraw.ImageDraw,
    cx: float,
    cy: float,
    radius: float,
    color: tuple[int, int, int, int],
) -> None:
    if radius < 1.5:
        return
    r_inner = max(1.0, radius * 0.24)
    poly = [
        (cx, cy - radius),
        (cx + r_inner, cy - r_inner),
        (cx + radius, cy),
        (cx + r_inner, cy + r_inner),
        (cx, cy + radius),
        (cx - r_inner, cy + r_inner),
        (cx - radius, cy),
        (cx - r_inner, cy - r_inner),
    ]
    draw.polygon(poly, fill=color)


@lru_cache(maxsize=1)
def _only_alive_stamp_image() -> Image.Image:
    stamp = Image.new("RGBA", (340, 128), (0, 0, 0, 0))
    draw = ImageDraw.Draw(stamp)
    crimson = (184, 24, 34, 236)
    draw.rounded_rectangle((10, 10, 329, 117), radius=10, outline=crimson, width=6)
    draw.rounded_rectangle((20, 20, 319, 107), radius=6, outline=(184, 24, 34, 175), width=2)
    text_img = _render_stretched_text("ONLY ALIVE", 42, "#b81822", scale_x=0.86, tracking=4, max_width=260)
    stamp.alpha_composite(text_img, ((340 - text_img.width) // 2, (128 - text_img.height) // 2 - 2))
    return stamp.rotate(14, resample=Image.Resampling.BICUBIC, expand=True)


def _apply_rare_base_trim(base: Image.Image, effect: str) -> Image.Image:
    w, h = base.size
    styled = base.copy()
    if effect == "pirate_king":
        # Subtle royal gold border trim & inner photo gold pinstripe
        trim = Image.new("RGBA", (w, h), (0, 0, 0, 0))
        td = ImageDraw.Draw(trim)
        td.rectangle((6, 6, w - 7, h - 7), outline=(245, 198, 72, 220), width=5)
        td.rectangle((14, 14, w - 15, h - 15), outline=(255, 228, 130, 150), width=2)
        px0, py0, px1, py1 = (int(c * w / POSTER_SIZE[0]) for c in PHOTO_BOX)
        td.rectangle((px0 - 4, py0 - 4, px1 + 4, py1 + 4), outline=(248, 205, 86, 210), width=3)
        styled = Image.alpha_composite(styled, trim)
    elif effect == "yonko":
        # Subtle dark-crimson Conqueror's Haki border edge
        trim = Image.new("RGBA", (w, h), (0, 0, 0, 0))
        td = ImageDraw.Draw(trim)
        td.rectangle((4, 4, w - 5, h - 5), outline=(145, 18, 34, 190), width=5)
        px0, py0, px1, py1 = (int(c * w / POSTER_SIZE[0]) for c in PHOTO_BOX)
        td.rectangle((px0 - 4, py0 - 4, px1 + 4, py1 + 4), outline=(176, 24, 42, 185), width=3)
        styled = Image.alpha_composite(styled, trim)
    return styled


def _render_rare_bounty_gif(poster: Image.Image, effect: str) -> bytes:
    """Render a crisp 540x756 animated GIF for rare One Piece bounty pulls."""
    w, h = GIF_POSTER_SIZE
    base = _apply_rare_base_trim(poster.resize((w, h), Image.Resampling.LANCZOS), effect)
    scale = w / POSTER_SIZE[0]
    px0, py0, px1, py1 = (int(c * scale) for c in PHOTO_BOX)
    rng = Random(42 + sum(ord(ch) for ch in effect))

    # Pre-seeded particles for seamless looping across GIF_FRAME_COUNT frames
    embers = [
        (rng.uniform(28, w - 28), rng.uniform(0, h), rng.uniform(2.2, 5.0), rng.uniform(0.6, 1.4))
        for _ in range(18)
    ]
    petals = [
        (rng.uniform(0, w), rng.uniform(0, h), rng.uniform(6.0, 11.5), rng.uniform(0, math.tau))
        for _ in range(16)
    ]
    sparkles = [
        (rng.uniform(36, w - 36), rng.uniform(44, h - 72), rng.uniform(7.0, 15.0), rng.uniform(0, math.tau))
        for _ in range(14)
    ]
    stamp_base = _only_alive_stamp_image() if effect == "only_alive" else None

    frames: list[Image.Image] = []
    for idx in range(GIF_FRAME_COUNT):
        phase = idx / GIF_FRAME_COUNT
        frame = base.copy()
        overlay = Image.new("RGBA", (w, h), (0, 0, 0, 0))
        od = ImageDraw.Draw(overlay)

        if effect == "pirate_king":
            # 1) Soft blurred molten-gold holographic light sweep gliding across the poster
            sweep_layer = Image.new("RGBA", (w, h), (0, 0, 0, 0))
            sw_draw = ImageDraw.Draw(sweep_layer)
            sweep_center = -h * 0.45 + phase * (w + h * 1.45)
            band_half = 84
            sw_draw.polygon(
                [
                    (sweep_center - band_half, 0),
                    (sweep_center + band_half, 0),
                    (sweep_center + band_half - h * 0.55, h),
                    (sweep_center - band_half - h * 0.55, h),
                ],
                fill=(255, 224, 118, 66),
            )
            sw_draw.polygon(
                [
                    (sweep_center - 24, 0),
                    (sweep_center + 24, 0),
                    (sweep_center + 24 - h * 0.55, h),
                    (sweep_center - 24 - h * 0.55, h),
                ],
                fill=(255, 250, 214, 92),
            )
            # Soft glowing gold halo behind the bounty number row (no boxy edges)
            glow_a = int(38 + 34 * (0.5 + 0.5 * math.sin(phase * math.tau)))
            sw_draw.ellipse(
                (int(w * 0.08), int(h * 0.80), int(w * 0.92), int(h * 0.91)),
                fill=(255, 206, 68, glow_a),
            )
            frame = Image.alpha_composite(frame, sweep_layer.filter(ImageFilter.GaussianBlur(radius=10)))

            # 2) Golden Conqueror's Haki lightning crackling around portrait corners
            bolt_rng = Random(1000 + idx * 17)
            anchors = (
                ((px0, py0 + 26), (px0 - 40, py0 - 42)),
                ((px1, py0 + 26), (px1 + 40, py0 - 38)),
                ((px0 + 14, py1 - 10), (px0 - 38, py1 + 56)),
                ((px1 - 14, py1 - 10), (px1 + 40, py1 + 52)),
            )
            for b_idx, (p0, p1) in enumerate(anchors):
                if (idx + b_idx) % 2 == 0:
                    _draw_lightning_bolt(
                        od,
                        p0,
                        p1,
                        bolt_rng,
                        outer_color=(255, 192, 36, 230),
                        core_color=(255, 252, 228, 250),
                        outer_width=7,
                        core_width=3,
                        jitter=18.0,
                        segments=5,
                    )

            # 3) Twinkling gold starlight sparkles
            for sx, sy, sr, offset in sparkles:
                pulse = max(0.0, math.sin(phase * math.tau + offset))
                if pulse > 0.15:
                    _draw_sparkle(od, sx, sy, sr * pulse, (255, 236, 148, int(245 * pulse)))
            frame = Image.alpha_composite(frame, overlay)

        elif effect == "yonko":
            # 1) Iconic One Piece black-and-crimson Conqueror's Haki lightning with soft red glow
            bolt_rng = Random(2000 + idx * 23)
            haki_glow = Image.new("RGBA", (w, h), (0, 0, 0, 0))
            hg = ImageDraw.Draw(haki_glow)
            arcs = (
                ((px0, py0 + 30), (px0 - 44, py0 - 48)),
                ((px1, py0 + 28), (px1 + 44, py0 - 44)),
                ((px0 + 18, py1), (px0 - 40, py1 + 82)),
                ((px1 - 18, py1), (px1 + 42, py1 + 76)),
                ((int(w * 0.18), int(h * 0.85)), (int(w * 0.04), int(h * 0.93))),
                ((int(w * 0.82), int(h * 0.85)), (int(w * 0.96), int(h * 0.93))),
            )
            for a_idx, (p0, p1) in enumerate(arcs):
                if (idx + a_idx) % 2 == 0:
                    sub_seed = bolt_rng.randint(1, 999999)
                    _draw_lightning_bolt(
                        hg,
                        p0,
                        p1,
                        Random(sub_seed),
                        outer_color=(235, 20, 48, 210),
                        core_color=(235, 20, 48, 210),
                        outer_width=13,
                        core_width=7,
                        jitter=20.0,
                        segments=6,
                    )
                    _draw_lightning_bolt(
                        od,
                        p0,
                        p1,
                        Random(sub_seed),
                        outer_color=(225, 24, 46, 235),
                        core_color=(16, 4, 8, 250),
                        outer_width=8,
                        core_width=3,
                        jitter=20.0,
                        segments=6,
                    )
            frame = Image.alpha_composite(frame, haki_glow.filter(ImageFilter.GaussianBlur(radius=4)))

            # 2) Rising glowing crimson embers (seamless vertical loop)
            for ex, ey, er, speed in embers:
                cy = (ey - phase * h * speed) % h
                cx = ex + math.sin(phase * math.tau + ey * 0.03) * 12
                od.ellipse((cx - er * 2.1, cy - er * 2.1, cx + er * 2.1, cy + er * 2.1), fill=(225, 36, 54, 72))
                od.ellipse((cx - er, cy - er, cx + er, cy + er), fill=(255, 136, 98, 235))

            # 3) Subtle crimson aura pulse around the portrait frame
            pulse_a = int(85 + 100 * (0.5 + 0.5 * math.sin(phase * math.tau)))
            od.rectangle((px0 - 3, py0 - 3, px1 + 3, py1 + 3), outline=(228, 30, 56, pulse_a), width=4)
            frame = Image.alpha_composite(frame, overlay)

        elif effect == "only_alive" and stamp_base is not None:
            # Stamp slams down on frames 3-4 with 2-frame camera shake, then settles crisply
            cx, cy = int(w * 0.68), int(h * 0.53)
            if idx >= 3:
                if idx == 3:
                    st_scale = 1.48
                    alpha_mul = 0.72
                    shake = (0, 0)
                elif idx == 4:
                    st_scale = 1.06
                    alpha_mul = 1.0
                    shake = (-5, 4)
                elif idx == 5:
                    st_scale = 0.98
                    alpha_mul = 1.0
                    shake = (4, -3)
                else:
                    st_scale = 1.0
                    alpha_mul = 1.0
                    shake = (0, 0)

                if shake != (0, 0):
                    shifted = Image.new("RGBA", (w, h), (76, 59, 51, 255))
                    shifted.paste(frame, shake)
                    frame = shifted

                # Impact dust burst ring on slam frames
                if idx in (4, 5):
                    r_ring = 95 if idx == 4 else 128
                    ring_a = 135 if idx == 4 else 65
                    od.ellipse((cx - r_ring, cy - r_ring // 2, cx + r_ring, cy + r_ring // 2), outline=(186, 26, 36, ring_a), width=4)
                    frame = Image.alpha_composite(frame, overlay)

                sw = max(1, int(stamp_base.width * st_scale * 0.78))
                sh = max(1, int(stamp_base.height * st_scale * 0.78))
                stamp_sized = stamp_base.resize((sw, sh), Image.Resampling.LANCZOS)
                if alpha_mul < 1.0:
                    r_c, g_c, b_c, a_c = stamp_sized.split()
                    a_c = a_c.point(lambda p, mul=alpha_mul: int(p * mul))
                    stamp_sized = Image.merge("RGBA", (r_c, g_c, b_c, a_c))
                frame.alpha_composite(stamp_sized, (cx - sw // 2, cy - sh // 2))

        elif effect == "mascot":
            # Playful drifting pastel sakura petals & cute twinkling sparkles (Chopper gag!)
            for px, py, pr, offset in petals:
                cy = (py + phase * h) % h
                cx = (px + phase * w * 0.35 + math.sin(phase * math.tau + offset) * 16) % w
                od.ellipse((cx - pr, cy - pr * 0.58, cx + pr, cy + pr * 0.58), fill=(255, 178, 206, 215))
                od.ellipse((cx - pr * 0.45, cy - pr * 0.28, cx + pr * 0.45, cy + pr * 0.28), fill=(255, 228, 240, 225))
            for sx, sy, sr, offset in sparkles[:10]:
                pulse = max(0.0, math.sin(phase * math.tau + offset))
                if pulse > 0.2:
                    _draw_sparkle(od, sx, sy, sr * 0.85 * pulse, (255, 216, 232, int(230 * pulse)))
            frame = Image.alpha_composite(frame, overlay)

        # Quantize via fast octree for snappy EC2 latency + rich poster colors
        frames.append(frame.convert("RGB").quantize(colors=256, method=Image.Quantize.FASTOCTREE, dither=Image.Dither.FLOYDSTEINBERG))

    buf = BytesIO()
    frames[0].save(
        buf,
        format="GIF",
        save_all=True,
        append_images=frames[1:],
        duration=GIF_FRAME_MS,
        loop=0,
        optimize=True,
    )
    return buf.getvalue()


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


def render_bounty_media(
    avatar_bytes: bytes,
    display_name: str,
    bounty: BountyRoll,
    *,
    custom_epithet: str | None = None,
) -> tuple[bytes, str]:
    """Render either a crisp PNG poster or an animated GIF for rare pulls."""
    poster = _compose_bounty_poster(avatar_bytes, display_name, bounty, custom_epithet=custom_epithet)
    if bounty.rare_effect is not None:
        return _render_rare_bounty_gif(poster, bounty.rare_effect), "bounty.gif"
    buf = BytesIO()
    poster.convert("RGB").save(buf, format="PNG", optimize=True)
    return buf.getvalue(), "bounty.png"
