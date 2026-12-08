"""Five compact, distinct local layouts; no model or network dependencies."""

from __future__ import annotations

from collections.abc import Callable
from functools import lru_cache
from io import BytesIO
import math
from pathlib import Path
from typing import Any, cast

from PIL import Image, ImageDraw, ImageFilter, ImageFont, ImageOps

from bot.services.celestial import CardResult, definitions
from bot.services.fantasy_guardian import COMMON_SPECIES
from bot.utils.card_text import draw_text, measure_text, normalize_card_text

type CardFont = ImageFont.FreeTypeFont | ImageFont.ImageFont
type Box = tuple[int, int, int, int]

ASSETS = Path(__file__).resolve().parents[1] / "assets" / "celestial"
SIZES = {
    "tarot": (1536, 1024),
    "fortune": (1400, 1120),
    "fate": (1421, 1107),
    "summon": (1000, 740),
    "guardian": (1000, 620),
}
GUARDIANS: dict[str, str] = {entry[0]: entry[1] for entry in COMMON_SPECIES}


@lru_cache(maxsize=24)
def font(size: int) -> CardFont:
    for path in ("C:/Windows/Fonts/arial.ttf", "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf"):
        if Path(path).exists():
            return ImageFont.truetype(path, size)
    return ImageFont.load_default(size=size)


def lines(draw: ImageDraw.ImageDraw, value: object, size: int, width: int) -> list[str]:
    # Binary-search each line's endpoint instead of shaping every growing
    # prefix. Preserve word boundaries and split long unbroken names safely.
    result: list[str] = []
    chosen_font = font(size)
    for paragraph in normalize_card_text(value).split("\n"):
        if not paragraph:
            result.append("")
        while paragraph:
            if measure_text(draw, paragraph, chosen_font) <= width:
                result.append(paragraph)
                break
            low, high = 1, len(paragraph)
            while low < high:
                middle = (low + high + 1) // 2
                if measure_text(draw, paragraph[:middle], chosen_font) <= width:
                    low = middle
                else:
                    high = middle - 1
            boundary = paragraph.rfind(" ", 0, low + 1)
            cut = boundary if boundary > 0 else low
            result.append(paragraph[:cut])
            paragraph = paragraph[cut + 1:] if boundary > 0 else paragraph[cut:]
    return result


def label(
    draw: ImageDraw.ImageDraw,
    box: Box,
    value: object,
    size: int = 26,
    color: str = "#eee8dc",
    minimum: int = 16,
) -> None:
    x, y, w, h = box
    wrapped = lines(draw, value, size, w)
    while size > minimum and len(wrapped) * (size + 6) > h:
        size -= 1
        wrapped = lines(draw, value, size, w)
    count = max(1, h // (size + 6))
    if len(wrapped) > count:
        wrapped = wrapped[:count]
        wrapped[-1] = wrapped[-1][:-3] + "..."
    for line in wrapped:
        draw_text(draw, (x, y), line, font(size), color)
        y += size + 6


def load_art(path: Path) -> Image.Image | None:
    try:
        with Image.open(path) as art:
            return art.convert("RGBA")
    except (OSError, ValueError):
        return None


def paste(image: Image.Image, art: Image.Image, box: Box, cover: bool = False) -> None:
    x, y, w, h = box
    art = ImageOps.fit(art, (w, h)) if cover else ImageOps.contain(art, (w, h))
    image.paste(
        art,
        (x + (w - art.width) // 2, y + (h - art.height) // 2),
        art if art.mode == "RGBA" else None,
    )


def base(kind: str, color: str, accent: str) -> tuple[Image.Image, ImageDraw.ImageDraw]:
    # This layer has no user content. Never hand the cached image to a caller
    # that will draw on it. One entry is at most 1080*900*3 bytes (~2.8 MiB).
    image = _base_image(kind, color, accent).copy()
    return image, ImageDraw.Draw(image)


@lru_cache(maxsize=1)
def _base_image(kind: str, color: str, accent: str) -> Image.Image:
    image = Image.new("RGB", SIZES[kind], color)
    background = load_art(ASSETS / "backgrounds/violet.png") if kind != "fortune" else None
    if background is not None:
        background = ImageOps.fit(background.convert("RGB"), image.size)
        image = Image.blend(image, background, 0.16 if kind != "guardian" else 0.10)
    d = ImageDraw.Draw(image)
    w, h = image.size
    d.rounded_rectangle((14, 14, w - 15, h - 15), radius=22, outline=accent, width=2)
    return image


def header(
    image: Image.Image,
    draw: ImageDraw.ImageDraw,
    result: CardResult,
    name: str,
    accent: str,
    avatar: bytes,
) -> None:
    label(draw, (36, 30, 800, 30), result.kind.upper() + "  /  " + result.day, 19, accent)
    label(draw, (36, 68, 800, 42), name, 30)
    if avatar:
        try:
            if len(avatar) > 6 * 1024 * 1024:
                raise ValueError("Avatar is too large")
            with Image.open(BytesIO(avatar)) as source:
                if source.width * source.height > 4_000_000:
                    raise ValueError("Avatar dimensions are too large")
                source.thumbnail((1024, 1024))
                art = source.convert("RGBA")
            mask = Image.new("L", (58, 58))
            ImageDraw.Draw(mask).ellipse((0, 0, 57, 57), fill=255)
            art = ImageOps.fit(art, (58, 58))
            image.paste(art, (image.width - 100, 36), mask)
        except (OSError, ValueError):
            pass


def tile(
    draw: ImageDraw.ImageDraw,
    box: Box,
    title: str,
    value: object,
    accent: str,
    fill: str = "#222339",
    size: int = 26,
    text_color: str = "#eee8dc",
) -> None:
    x, y, w, h = box
    draw.rounded_rectangle((x, y, x + w, y + h), radius=12, fill=fill)
    label(draw, (x + 16, y + 12, w - 32, 25), title.upper(), 16, accent)
    label(draw, (x + 16, y + 43, w - 32, h - 51), value, size, text_color)


@lru_cache(maxsize=16)
def _named_font(paths: tuple[str, ...], size: int) -> CardFont:
    for path in paths:
        if Path(path).exists():
            return ImageFont.truetype(path, size)
    return font(size)


_BOLD_SANS = ("C:/Windows/Fonts/arialbd.ttf", "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf")
_PARTY = (str(ASSETS / "besties" / "Kalam-Bold.ttf"), *_BOLD_SANS)


def _fit_lines(
    draw: ImageDraw.ImageDraw, text: str, paths: tuple[str, ...], box: tuple[int, int],
    sizes: tuple[int, int], max_lines: int,
) -> tuple[CardFont, list[str], int]:
    """Largest font that fits ``text`` in ``box`` within ``max_lines`` lines."""

    width, height = box
    largest, smallest = sizes
    text = normalize_card_text(text)
    for size in range(largest, smallest - 1, -2):
        chosen = _named_font(paths, size)
        wrapped = _wrap(draw, text, chosen, width)
        line_height = int(size * 1.12)
        if len(wrapped) <= max_lines and len(wrapped) * line_height <= height:
            return chosen, wrapped, line_height
    chosen = _named_font(paths, smallest)
    wrapped = _wrap(draw, text, chosen, width)[:max_lines]
    if wrapped:
        last = wrapped[-1]
        while last and measure_text(draw, last + "...", chosen) > width:
            last = last[:-1]
        wrapped[-1] = last.rstrip() + "..."
    return chosen, wrapped, int(smallest * 1.12)


def _wrap(draw: ImageDraw.ImageDraw, text: str, chosen: CardFont, width: int) -> list[str]:
    result: list[str] = []
    line = ""
    for word in normalize_card_text(text).split():
        while measure_text(draw, word, chosen) > width and len(word) > 1:
            cut = len(word)
            while cut > 1 and measure_text(draw, word[:cut], chosen) > width:
                cut -= 1
            if line:
                result.append(line)
                line = ""
            result.append(word[:cut])
            word = word[cut:]
        candidate = f"{line} {word}".strip()
        if measure_text(draw, candidate, chosen) <= width:
            line = candidate
        else:
            result.append(line)
            line = word
    if line:
        result.append(line)
    return result


def _round_avatar(avatar: bytes, size: int) -> Image.Image | None:
    if not avatar or len(avatar) > 6 * 1024 * 1024:
        return None
    try:
        with Image.open(BytesIO(avatar)) as source:
            if source.width * source.height > 4_000_000:
                return None
            source.thumbnail((1024, 1024))
            art = ImageOps.fit(source.convert("RGBA"), (size, size), Image.Resampling.LANCZOS)
    except (OSError, ValueError):
        return None
    mask = Image.new("L", (size, size))
    ImageDraw.Draw(mask).ellipse((0, 0, size - 1, size - 1), fill=255)
    art.putalpha(mask)
    return art


def render_mostlikely(scenario: str, winner_name: str, avatar: bytes = b"", pool: str = "") -> bytes:
    """Party card: the pick's portrait beside "most likely to <scenario>"."""

    # Fold decorative Unicode letters (bold/script/small-caps name styles) into plain
    # letters the card fonts can draw.
    scenario = normalize_card_text(scenario)
    winner_name = normalize_card_text(winner_name)
    width, height = 1000, 440
    pink, cream, muted = "#f294bc", "#fbeef3", "#b9a6c4"
    image = Image.new("RGB", (width, height), "#170f1f")
    # Soft diagonal glow behind the portrait, then the frame.
    glow = Image.new("L", (width, height))
    ImageDraw.Draw(glow).ellipse((-120, -160, 520, 600), fill=90)
    glow = glow.filter(ImageFilter.GaussianBlur(60))
    image.paste(Image.new("RGB", (width, height), "#3a1a3f"), (0, 0), glow)
    draw = ImageDraw.Draw(image)
    draw.rounded_rectangle((12, 12, width - 13, height - 13), radius=28, outline=pink, width=3)

    # Portrait with a pink ring; an initial stands in when the avatar is unavailable.
    size, cx, cy = 280, 200, 206
    box = (cx - size // 2, cy - size // 2, cx + size // 2, cy + size // 2)
    draw.ellipse((box[0] - 12, box[1] - 12, box[2] + 12, box[3] + 12), fill="#2a1631")
    draw.ellipse((box[0] - 7, box[1] - 7, box[2] + 7, box[3] + 7), outline=pink, width=6)
    portrait = _round_avatar(avatar, size)
    if portrait is not None:
        image.paste(portrait, box[:2], portrait)
    else:
        draw.ellipse(box, fill="#2f2140")
        initial = (winner_name.strip()[:1] or "?").upper()
        draw_text(draw, (cx, cy), initial, _named_font(_BOLD_SANS, 120), pink, anchor="mm")
    pill = _named_font(_BOLD_SANS, 22)
    tag = "MEYAYA'S PICK"
    tag_w = int(draw.textlength(tag, font=pill)) + 44
    top = box[3] - 6
    draw.rounded_rectangle((cx - tag_w // 2, top, cx + tag_w // 2, top + 44), radius=22, fill=pink)
    draw.text((cx, top + 22), tag, font=pill, fill="#2a1631", anchor="mm")

    # Right column: kicker, scenario headline, then the winner.
    left, right = 390, width - 56
    column = right - left
    draw.text((left, 62), "MOST LIKELY TO", font=_named_font(_BOLD_SANS, 26), fill=pink)
    headline, wrapped, line_h = _fit_lines(draw, scenario, _PARTY, (column, 190), (66, 34), 3)
    y = 104
    for line in wrapped:
        draw_text(draw, (left, y), line, headline, cream)
        y += line_h
    divider = max(y + 18, 262)
    draw.line((left, divider, left + 120, divider), fill=pink, width=4)
    name_font, name_lines, _ = _fit_lines(draw, winner_name, _BOLD_SANS, (column, 52), (42, 24), 1)
    draw_text(draw, (left, divider + 22), name_lines[0] if name_lines else "", name_font, "#ffffff")
    if pool:
        draw_text(draw, (left, divider + 82), pool, _named_font(_BOLD_SANS, 22), muted)
    output = BytesIO()
    image.save(output, format="PNG", compress_level=1)
    return output.getvalue()


def tarot(image: Image.Image, d: ImageDraw.ImageDraw, r: CardResult) -> None:
    accent = "#dbbd7a"
    label(d, (36, 123, 990, 45), "THREE THREADS OF YOUR STORY", 32, accent)
    names = [c[0] for c in definitions()["tarot"]]
    for i, (position, title, meaning) in enumerate(r.panels):
        x = 36 + i * 338
        d.rounded_rectangle((x, 188, x + 320, 864), radius=16, fill="#e8dbc0")
        label(d, (x + 16, 201, 288, 32), position.upper(), 21, "#59442e")
        number = names.index(title.removesuffix(" (R)"))
        art = load_art(ASSETS / "tarot" / f"{number:02d}.jpg")
        if art is not None:
            if title.endswith(" (R)"):
                art = art.transpose(Image.Transpose.ROTATE_180)
            paste(image, art, (x + 18, 244, 284, 425))
        else:
            label(d, (x + 30, 385, 260, 100), "Artwork unavailable", 26, "#59442e")
        label(d, (x + 18, 687, 284, 65), title, 26, "#30273b")
        label(d, (x + 18, 765, 284, 83), meaning, 22, "#59442e")


def fortune(image: Image.Image, d: ImageDraw.ImageDraw, r: CardResult) -> None:
    f = dict(r.fields)
    ink, muted, gold = "#f6eee6", "#bdb0ce", "#e8c893"
    # A dark editorial reading: one hero, three compact tokens, two clear takeaways.
    d.rounded_rectangle((32, 124, 968, 444), radius=26, fill="#262039", outline="#51435e", width=2)
    label(d, (60, 151, 590, 24), "YOUR DAILY CHAPTER", 15, gold)
    label(d, (60, 196, 575, 106), r.title, 40, ink)
    label(d, (60, 324, 575, 92), f["Outlook"], 22, muted)
    luck = max(0, min(100, int(f["Luck"].split("/")[0])))
    d.ellipse((706, 173, 918, 385), fill="#191626", outline="#51435e", width=2)
    d.arc((715, 182, 909, 376), start=-90, end=-90 + max(1, luck * 3.6), fill=gold, width=7)
    d.text((812, 231), "TODAY'S LUCK", font=font(14), fill=muted, anchor="mm")
    d.text((812, 285), str(luck), font=font(64), fill=ink, anchor="mm")
    d.text((812, 338), "OUT OF 100", font=font(13), fill=gold, anchor="mm")
    for i, key in enumerate(("Lucky number", "Color", "Lucky theme")):
        x = 32 + i * 318
        tile(d, (x, 463, 300, 99), key, f[key], gold, fill="#292239", size=23, text_color=ink)
    for x, key in ((32, "Omen"), (510, "Advice")):
        tile(d, (x, 581, 458, 134), key, f[key], gold, fill="#211d30", size=23, text_color=ink)
    oracle = f.get("Question oracle")
    if oracle:
        tile(d, (32, 734, 936, 96), "Your question / the oracle answers", oracle, gold,
             fill="#30263c", size=23, text_color=ink)
    else:
        d.line((60, 756, 940, 756), fill="#51435e", width=1)
        label(d, (60, 777, 880, 28), "A little perspective for today. Your choices still write the story.", 20, muted)
    label(d, (60, 851, 880, 23), "MEYAYA  /  YOUR DAILY FORTUNE", 13, gold, minimum=13)


def fate(image: Image.Image, d: ImageDraw.ImageDraw, r: CardResult) -> None:
    f = dict(r.fields)
    accent = "#c5b1ff"
    gold = "#e3c77d"
    panel = "#292442"
    d.rounded_rectangle((28, 120, 972, 750), radius=24, fill="#18162f", outline=accent, width=2)
    d.ellipse((55, 151, 173, 269), outline=gold, width=2)
    d.ellipse((73, 169, 155, 251), outline="#76669c", width=2)
    d.polygon(((114, 181), (132, 210), (114, 239), (96, 210)), fill=gold)
    d.polygon(((114, 194), (123, 210), (114, 226), (105, 210)), fill="#18162f")
    label(d, (204, 145, 720, 55), r.title, 42, accent)
    label(d, (207, 205, 680, 28), "THE ARCHETYPE WALKING BESIDE YOU", 16, gold)
    tile(d, (54, 286, 892, 112), "What this fate means", f["Meaning"], gold, fill=panel, size=23)
    for i, (k, v) in enumerate((("Path", f["Path"]), ("Core strength", f["Strength"]))):
        x = 54 + i * 454
        tile(d, (x, 418, 438, 94), k, v, accent, fill="#30294c", size=26)
    tile(
        d,
        (54, 532, 892, 92),
        "The chapter ahead",
        f["Possible chapter"],
        accent,
        fill=panel,
        size=23,
    )
    tile(d, (54, 644, 550, 82), "Guidance", f["Guidance"], gold, fill="#30294c", size=19)
    tile(d, (620, 644, 326, 82), "Omen", f["Omen"], gold, fill="#30294c", size=18)


def summon(image: Image.Image, d: ImageDraw.ImageDraw, r: CardResult) -> None:
    f = dict(r.fields)
    accent = {"3 stars": "#98d7c5", "4 stars": "#c5a8fc", "5 stars": "#f0cc75"}[f["Rarity"]]
    character = definitions()["characters"][r.title]
    label(d, (36, 119, 930, 58), r.title, 40, accent)
    # A hero plate on the left, combat kit on the right.
    d.rounded_rectangle((30, 190, 410, 704), radius=18, fill="#101725", outline=accent, width=2)
    sheet = load_art(ASSETS / "portraits/lorestrome.jpg")
    if sheet:
        index = character["portrait_index"]
        col, row = index % 6, index // 6
        art = sheet.crop((col * 300, row * 300, (col + 1) * 300, (row + 1) * 300))
        paste(image, art, (42, 202, 356, 356), True)
    label(d, (50, 570, 340, 48), f["Hero"], 36, accent)
    stars = int(f["Rarity"][0])
    for i in range(stars):
        cx, cy = 63 + i * 32, 641
        points = [
            (
                cx + (12 if j % 2 == 0 else 5) * math.cos(-math.pi / 2 + j * math.pi / 5),
                cy + (12 if j % 2 == 0 else 5) * math.sin(-math.pi / 2 + j * math.pi / 5),
            )
            for j in range(10)
        ]
        d.polygon(points, fill=accent)
    label(d, (50, 665, 340, 27), f["Affinity"].upper() + " / ORIGINAL HERO", 17, accent)
    tile(d, (430, 190, 532, 80), "Class", f["Role"], accent)
    stats = f["Power / Guard / Spirit"].split(" / ")
    for i, (key, value) in enumerate(zip(("Power", "Guard", "Spirit"), stats, strict=False)):
        x = 430 + i * 181
        tile(d, (x, 284, 170, 97), key, value, accent, size=29)
        d.rounded_rectangle((x + 16, 366, x + 154, 370), radius=2, fill="#42465b")
        d.rounded_rectangle(
            (x + 16, 366, x + 16 + int(138 * int(value) / 100), 370), radius=2, fill=accent
        )
    tile(
        d, (430, 396, 532, 95), "Signature release", f["Signature"], accent, fill="#343047", size=25
    )
    tile(d, (430, 505, 532, 93), "Passive", f["Passive"], accent, size=23)
    tile(d, (430, 612, 532, 92), "Drawback", f["Shadow"], accent, size=23)


def guardian(image: Image.Image, d: ImageDraw.ImageDraw, r: CardResult) -> None:
    f = dict(r.fields)
    accent = "#94e1cd"
    label(d, (36, 124, 925, 58), r.title, 40, accent)
    icon = load_art(ASSETS.parent / "guardians" / (GUARDIANS.get(r.title, "hare") + ".png"))
    d.ellipse((55, 198, 365, 508), outline=accent, width=2)
    d.ellipse((75, 218, 345, 488), outline="#37655f", width=1)
    if icon:
        paste(image, icon, (102, 245, 216, 216))
    label(d, (48, 526, 335, 58), f["Type"], 24, accent)
    tile(d, (400, 199, 272, 90), "Affinity", f["Affinity"], accent, fill="#173c39")
    tile(d, (688, 199, 272, 90), "Bond", f["Bond"], accent, fill="#173c39")
    tile(d, (400, 305, 560, 120), "Blessing", f["Blessing"], accent, fill="#173c39")
    tile(d, (400, 441, 560, 120), "Weakness", f["Weakness"], accent, fill="#173c39")
    label(
        d,
        (400, 577, 550, 22),
        "Original anime companion illustration",
        14,
        "#8cb7ae",
        minimum=14,
    )


def render_card(result: CardResult, name: str, avatar: bytes = b"") -> bytes:
    if result.kind == "fate":
        from bot.services.fate_card import render_fate

        return render_fate(result, name, avatar)
    if result.kind == "tarot":
        from bot.services.tarot_card import render_tarot

        return cast(Callable[[CardResult, str, bytes], bytes], cast(Any, render_tarot))(
            result, name, avatar
        )
    if result.kind == "fortune":
        from bot.services.fortune_card import render_fortune

        return render_fortune(result, name, avatar)
    colors = {
        "tarot": ("#221a30", "#dbbd7a"),
        "fortune": ("#14121f", "#e8c893"),
        "fate": ("#1c1835", "#bdacfa"),
        "summon": ("#171f2c", "#d6b784"),
        "guardian": ("#102c2c", "#94e1cd"),
    }
    image, d = base(result.kind, *colors[result.kind])
    header(image, d, result, name, colors[result.kind][1], avatar)
    renderers: dict[str, Callable[[Image.Image, ImageDraw.ImageDraw, CardResult], None]] = {
        "tarot": tarot,
        "fortune": fortune,
        "fate": fate,
        "summon": summon,
        "guardian": guardian,
    }
    renderers[result.kind](image, d, result)
    output = BytesIO()
    image.save(output, format="PNG", compress_level=3)
    return output.getvalue()
