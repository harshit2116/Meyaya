"""Static elemental aura cards with upload-size fallback."""

from dataclasses import replace
from hashlib import sha256
from io import BytesIO

from PIL import Image

from bot.services.aura_archive import render_archive
from bot.services.profile_aesthetic import ProfileVisual, profile_affinity, profile_class
from bot.services.profile_cards import aura_details

ELEMENTS = {
    "Ember": ("Cinder", "ignites a trail of sparks"),
    "Solar": ("Dawn", "casts a shield of sunlight"),
    "Bloom": ("Petal", "restores allies with petals"),
    "Moonlight": ("Lunar", "cloaks allies in mist"),
    "Verdant": ("Briar", "summons a wall of thorns"),
    "Tidal": ("Reef", "calls a healing tide"),
    "Astral": ("Nova", "bends starlight into a blade"),
}
FINISHES = ("Rush", "Halo", "Waltz", "Veil", "Crown", "Surge", "Echo")


def powers(v: ProfileVisual) -> tuple[str, str, str]:
    primary = profile_affinity(v)
    choices = [k for k in ELEMENTS if k != primary]
    seed = sha256(f"{v.user_id}:{v.asset_fingerprint}".encode()).digest()
    secondary = choices[seed[0] % len(choices)]
    for swatch in v.palette[1:]:
        other = profile_affinity(replace(v, palette=(swatch,)))
        if other != primary:
            secondary = other
            break
    prefix, action = ELEMENTS[primary]
    finish = FINISHES[list(ELEMENTS).index(secondary)]
    return primary, secondary, f"{prefix} {finish} · {action}"


def reveal(v: ProfileVisual, limit: int) -> bytes:
    title, _, energy, _ = aura_details(v)
    primary, secondary, skill = powers(v)
    base = render_archive(
        v,
        title=title,
        energy=energy,
        traits=skill,
        affinity=primary,
        class_name=profile_class(v),
        secondary=secondary,
    ).convert("RGB")
    for width in (1500, 900, 600, 360):
        image = base if width == base.width else base.resize(
            (width, width * 2 // 3), Image.Resampling.LANCZOS
        )
        out = BytesIO()
        image.save(out, "PNG")
        if out.tell() <= limit:
            return out.getvalue()
    raise ValueError("Aura exceeds upload limit")
