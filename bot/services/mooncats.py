"""Photo catalogue and weighted rarities for Purradox."""

from pathlib import Path
import json
from functools import lru_cache
import secrets

PHOTOS = Path(__file__).resolve().parents[1] / "assets/cats"
GUESTS: dict[str, dict[str, str]] = json.loads((PHOTOS / "memes.json").read_text(encoding="utf8"))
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


def visitor(previous_guest: str | None = None) -> str:
    roll = secrets.randbelow(1000)
    for weight, _, pool in RARITIES.values():
        if roll < weight:
            if len(pool) > 1 and previous_guest in pool:
                pool = tuple(name for name in pool if name != previous_guest)
            return secrets.choice(pool)
        roll -= weight
    raise ValueError("Invalid rarity distribution")
