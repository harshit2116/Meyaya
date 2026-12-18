"""Photo catalogue and weighted rarities for Purradox."""

from io import BytesIO
from pathlib import Path
import json
from functools import lru_cache
import secrets

from PIL import Image, ImageOps

PHOTOS = Path(__file__).resolve().parents[1] / "assets/cats"
GUESTS: dict[str, dict[str, str]] = json.loads((PHOTOS / "memes.json").read_text(encoding="utf8"))


def _prefer_local_gifs() -> None:
    """Use Discord attachments when this host has a copy of a Tenor GIF."""
    for guest in GUESTS.values():
        if url := guest.get("image"):
            local = Path("tenor") / Path(url).name
            if local.suffix == ".gif" and (PHOTOS / local).is_file():
                guest["file"] = local.as_posix()
                del guest["image"]


_prefer_local_gifs()

# Integer weights per 1,000 spawns. Fame tiers are curated, not live view counts.
RARITIES = {
    "Neighbour": (
        320,
        0xFF99B5,
        ("Toast", "Miso", "Pepper", "Bean", "Chai", "Marmalade", "Domino", "Truffle"),
    ),
    "Wanderer": (170, 0x60DBCA, ("Pudding", "Sorbet", "Matcha", "Mocha", "Void")),
    "Moonbeam": (120, 0xFFE093, ("Pip", "Biscuit", "Peaches", "Snowdrop")),
    "Starlight": (100, 0xB393FF, ("Skipper", "Orchid", "1 IQ Orange", "Latte")),
    "Celestial": (40, 0xFFC660, ("Eclipse", "Nova")),
    "Cult Favourite": (
        100,
        0x8BDAFF,
        ("Sockington", "Tombili", "Lil Bub", "Yapapa Cat", "James", "War Cat"),
    ),
    "Viral": (
        80,
        0xFF6294,
        ("Big Floppa", "Maxwell", "Beluga", "Banana Cat", "Happy Happy Happy", "Huh? Cat"),
    ),
    "Iconic": (50, 0xEC72FC, ("Keyboard Cat", "Smudge", "CatJAM", "Chipi Chapa Cat", "Pop Cat")),
    "Legendary": (19, 0xFF9138, ("Grumpy Cat", "OIIA Cat")),
    "Mythic": (1, 0xEE254D, ("Larry",)),
}
TIERS = {tier: pool for tier, (_, _, pool) in RARITIES.items()}
ODDS = {tier: weight / 10 for tier, (weight, _, _) in RARITIES.items()}
COLOURS = {tier: colour for tier, (_, colour, _) in RARITIES.items()}
CATS = {cat: rarity for rarity, names in TIERS.items() for cat in names}
MEME_NOTES = {
    "1 IQ Orange": {
        "meaning": "The running joke is that all orange cats take turns sharing one brain cell.",
        "reference": "https://knowyourmeme.com/memes/orange-cat-behavior",
    },
    "Void": {
        "meaning": "Black cats get this nickname because sometimes all you can see are the eyes.",
        "reference": "https://pudgycat.io/why-black-cats-voids/",
    },
}
PROFILES = {
    "1 IQ Orange": ("ginger", "adult"),
    "Marmalade": ("ginger-white", "adult"),
    "Void": ("black", "adult"),
    "Domino": ("black-white", "adult"),
    "Truffle": ("tortoiseshell", "adult"),
    "Mocha": ("seal-point", "adult"),
    "Latte": ("siamese", "adult"),
    "Pip": ("tabby", "kitten"),
    "Biscuit": ("calico", "kitten"),
    "Peaches": ("ginger-white", "kitten"),
    "Snowdrop": ("cream", "kitten"),
    "Toast": ("ginger", "adult"),
    "Miso": ("tabby", "kitten"),
    "Pepper": ("grey", "adult"),
    "Bean": ("black", "kitten"),
    "Chai": ("tabby", "adult"),
    "Pudding": ("ginger", "kitten"),
    "Sorbet": ("calico", "adult"),
    "Matcha": ("tuxedo", "adult"),
    "Skipper": ("tuxedo", "kitten"),
    "Orchid": ("grey", "kitten"),
    "Eclipse": ("black", "adult"),
    "Nova": ("white", "adult"),
}


@lru_cache(maxsize=1)
def catalogue(folder: Path) -> dict[tuple[str, str, str], list[Path]]:
    index = folder / "photos.json"
    groups: dict[tuple[str, str, str], list[Path]] = {}
    if index.is_file():
        for key, record in json.loads(index.read_text(encoding="utf8")).items():
            path = folder / f"{key}.jpg"
            if path.parent == folder and record["license"] == "cc0" and path.is_file():
                groups.setdefault(
                    (record["coat"], record["age"], record.get("cat", "")), []
                ).append(path)
    return groups


def photo(cat: str, previous: Path | None = None) -> Path:
    if cat not in CATS:
        raise ValueError("Unknown cat")
    for ext in ("jpg", "jpeg", "png", "webp"):
        path = PHOTOS / f"{cat.lower()}.{ext}"
        if path.is_file():
            return path
    groups = catalogue(PHOTOS)
    matches = groups.get((*PROFILES[cat], cat)) or groups.get((*PROFILES[cat], ""), [])
    if matches:
        return secrets.choice([p for p in matches if p != previous] or matches)
    return PHOTOS / "placeholder.png"


# Horizontal focal points for the illustrations in the 900px tier banners.
_ART_CENTER = {
    "neighbour": 700,
    "wanderer": 780,
    "moonbeam": 694,
    "starlight": 745,
    "celestial": 686,
    "cult-favourite": 713,
    "viral": 679,
    "iconic": 654,
    "legendary": 676,
    "mythic": 718,
}


def _crop_header(banner: Image.Image, tier: str, ratio: float) -> Image.Image:
    # Keep the lettering on the left and cut scenery between it and the subject.
    width = min(banner.width, max(660, round(900 * ratio / 1.62)))
    if width == banner.width:
        return banner
    label = 420 if tier == "cult-favourite" else 400
    overlap = 32
    art_width = width - label
    focus = _ART_CENTER.get(tier, 700)
    left = min(banner.width - art_width, max(label, focus - art_width // 2))
    header = banner.crop((0, 0, width, banner.height))
    art = banner.crop((left, 0, left + art_width, banner.height))
    fade = Image.new("L", (art_width, 1), 255)
    for x in range(overlap):
        fade.putpixel((x, 0), round(255 * x / overlap))
    header.paste(art, (label, 0), fade.resize(art.size))
    return header


def _header(banner: Path, width: int, height: int) -> Image.Image:
    with Image.open(banner) as source:
        header = _crop_header(
            source.convert("RGB"), banner.stem.removeprefix("tier-"), width / height
        )
    return header.resize(
        (width, max(1, round(header.height * width / header.width))), Image.Resampling.LANCZOS
    )


def _gif_blocks(data: bytearray, pos: int) -> int:
    """Skip length-prefixed GIF data blocks, including their zero terminator."""
    while pos < len(data):
        size = data[pos]
        pos += 1 + size
        if size == 0:
            return pos
    raise ValueError("Incomplete GIF block")


def _palette_size(flags: int) -> int:
    return 3 << ((flags & 7) + 1) if flags & 128 else 0


def _framed_gif(path: Path, source: Image.Image, banner: Path) -> bytes | None:
    """Extend the first frame and shift subsequent GIF rectangles below the header."""
    header = _header(banner, source.width, source.height)
    height = header.height + source.height
    if height > 65535 or source.convert("RGBA").getchannel("A").getextrema() != (255, 255):
        return None
    first = Image.new("RGB", (source.width, height))
    first.paste(header)
    first.paste(source.convert("RGB"), (0, header.height))
    encoded = BytesIO()
    first.quantize(colors=256).save(encoded, format="GIF", optimize=False, interlace=False)
    single = encoded.getvalue()
    # Move the new palette into the first image descriptor. Later frames still
    # reference the original global palette and keep their compressed pixels.
    start = 13 + _palette_size(single[10])
    if single[start] != 0x2C or single[start + 9] != 0:
        return None
    replacement = (
        single[start : start + 9]
        + bytes([single[10] & 0x87])
        + single[13:start]
        + single[start + 10 : -1]
    )
    data = bytearray(path.read_bytes())
    data[8:10] = height.to_bytes(2, "little")
    pos = 13 + _palette_size(data[10])
    first_start = first_end = 0
    while pos + 1 < len(data):
        if data[pos] == 0x21:  # Extension, including loop count and frame delay.
            if not first_start and data[pos + 1] == 0xF9 and pos + 7 < len(data):
                if (data[pos + 3] >> 2) & 7 > 1:
                    return None
                # The first frame is now opaque. Keep the header between frames.
                data[pos + 3] = (data[pos + 3] & 0xE2) | 0x04
            pos = _gif_blocks(data, pos + 2)
        elif data[pos] == 0x2C and pos + 10 < len(data):
            end = _gif_blocks(data, pos + 11 + _palette_size(data[pos + 9]))
            if not first_start:
                first_start, first_end = pos, end
            else:
                top = int.from_bytes(data[pos + 3 : pos + 5], "little")
                if top >= source.height:
                    return None
                data[pos + 3 : pos + 5] = (top + header.height).to_bytes(2, "little")
            pos = end
        else:
            break
    if not first_start or data[pos : pos + 1] != b";":
        return None
    data[first_start:first_end] = replacement
    return bytes(data) if len(data) < 10_000_000 else None


@lru_cache(maxsize=72)
def framed_photo(path: Path, banner: Path) -> bytes | None:
    """One gallery item gives both images the same width on every Discord client."""
    with Image.open(path) as source:
        if source.format == "GIF":
            return _framed_gif(path, source, banner)
        if getattr(source, "is_animated", False):
            return None
        cat = ImageOps.exif_transpose(source).convert("RGB")
    cat.thumbnail((900, 1600), Image.Resampling.LANCZOS)
    header = _header(banner, cat.width, cat.height)
    height = header.height
    canvas = Image.new("RGB", (cat.width, height + cat.height))
    canvas.paste(header)
    canvas.paste(cat, (0, height))
    output = BytesIO()
    canvas.save(output, format="JPEG", quality=94, subsampling=0)
    return output.getvalue()


def visitor(previous_guest: str | None = None) -> str:
    roll = secrets.randbelow(1000)
    for weight, _, pool in RARITIES.values():
        if roll < weight:
            if len(pool) > 1 and previous_guest in pool:
                pool = tuple(name for name in pool if name != previous_guest)
            return secrets.choice(pool)
        roll -= weight
    raise ValueError("Invalid rarity distribution")
