"""A short elemental reveal using one shared palette and a still final frame."""

from dataclasses import replace
from hashlib import sha256
from io import BytesIO
from math import cos, sin, tau

from PIL import Image, ImageDraw, ImageFilter, ImageOps

from bot.services.aura_archive import _spark, render_archive
from bot.services.profile_aesthetic import ProfileVisual, profile_affinity, profile_class
from bot.services.profile_cards import aura_details

ELEMENTS = {
    "Ember": ("#ff814b", "Cinder", "ignites a trail of sparks"),
    "Solar": ("#ffda69", "Dawn", "casts a shield of sunlight"),
    "Bloom": ("#ff94cb", "Petal", "restores allies with petals"),
    "Moonlight": ("#c6daff", "Lunar", "cloaks allies in mist"),
    "Verdant": ("#86ef99", "Briar", "summons a wall of thorns"),
    "Tidal": ("#62deff", "Reef", "calls a healing tide"),
    "Astral": ("#c294ff", "Nova", "bends starlight into a blade"),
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
    _, prefix, action = ELEMENTS[primary]
    finish = FINISHES[list(ELEMENTS).index(secondary)]
    return primary, secondary, f"{prefix} {finish} · {action}"


def particles(d: ImageDraw.ImageDraw, element: str, t: float, count: int) -> None:
    color = ELEMENTS[element][0]
    for i in range(count):
        a = tau * (i / count + t * 0.33)
        r = 179 + 23 * sin(5 * a + 7 * t + i)
        x, y = 221 + r * cos(a), 271 + r * sin(a)
        s = 3 + 3 * (1 + sin(i * 4 + 13 * t))
        if element == "Ember":
            y = 410 - ((i * 71 + t * 350) % 300)
            x = 221 + (1 if i % 2 else -1) * (178 + 20 * sin(a * 3))
            d.polygon([(x - s / 2, y), (x + 3, y + 2), (x + 4, y - s * 2)], fill=color)
        elif element == "Tidal":
            d.ellipse((x - s, y - s, x + s, y + s), outline=color, width=2)
        elif element == "Verdant":
            d.polygon([(x - s, y + s), (x - 3, y - 4), (x + s, y - s), (x + 3, y + 4)], fill=color)
        elif element == "Bloom":
            d.ellipse((x - s, y - s * 0.55, x + s, y + s * 0.55), fill=color)
            d.ellipse((x - 2, y - 2, x + 2, y + 2), fill="#fff1cf")
        elif element == "Moonlight":
            d.arc((x - s, y - s, x + s, y + s), 30, 225, fill=color, width=3)
        elif element == "Solar":
            d.line((x, y, x + s * 1.6 * cos(a), y + s * 1.6 * sin(a)), fill=color, width=3)
        else:
            _spark(d, x, y, s, color)


def reveal(v: ProfileVisual, limit: int, *, still: bool = False) -> tuple[bytes, str]:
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
    base = base.resize((900, 600), Image.Resampling.LANCZOS)
    tint = ELEMENTS[primary][0]
    ring = (55, 105, 387, 437)
    glow = Image.new("L", base.size)
    ImageDraw.Draw(glow).ellipse(ring, outline=225, width=13)
    glow = glow.filter(ImageFilter.GaussianBlur(9))
    dark = ImageOps.colorize(base.convert("L"), "#0e0816", "#523452")

    def frame(i: int) -> Image.Image:
        t = i / 32
        img = base.copy()
        if 0 < i < 4:
            img = Image.blend(base, dark, i/4)
        elif 4 <= i < 14:
            mask = Image.new("L", base.size)
            r = 65 + 95 * (i-4)
            ImageDraw.Draw(mask).ellipse((221 - r, 271 - r, 221 + r, 271 + r), fill=255)
            img = Image.composite(base, dark, mask.filter(ImageFilter.GaussianBlur(28)))
        img.paste(tint, (0, 0, *base.size), glow.point(lambda p: p * (0.74 + 0.25 * sin(12 * t))))
        d = ImageDraw.Draw(img)
        for offset in (0, 180):
            angle = t * 360 + offset - 90
            d.arc(ring, angle, angle + 118, fill=tint, width=4)
            rad = angle * tau / 360
            _spark(d, 221 + 166 * cos(rad), 271 + 166 * sin(rad), 12, "#fff4d9")
        particles(d, primary, t, 23)
        particles(d, secondary, -t, 11)
        return img

    final = frame(32)
    out = BytesIO()
    if not still:
        palette = final.quantize(240)
        frames = [frame(i).quantize(palette=palette, dither=Image.Dither.NONE) for i in range(32)]
        frames.append(final.quantize(palette=palette, dither=Image.Dither.NONE))
        frames[0].save(
            out,
            "GIF",
            save_all=True,
            append_images=frames[1:],
            duration=[280] + [80] * 31 + [3400],
            loop=0,
            optimize=False,
            disposal=1,
        )
        if out.tell() <= limit:
            return out.getvalue(), "gif"
    for size in (900, 600, 360):
        out = BytesIO()
        final.resize((size, size * 2 // 3), Image.Resampling.LANCZOS).save(out, "PNG")
        if out.tell() <= limit:
            return out.getvalue(), "png"
    raise ValueError("Aura exceeds upload limit")
