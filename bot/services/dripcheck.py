"""A fashion spread based on the actual color distribution of the artwork."""

from colorsys import rgb_to_hsv
from dataclasses import dataclass
from math import sqrt
from typing import cast

from PIL import Image, ImageDraw, ImageOps, ImageStat

from bot.services.aura_archive import _asset, _spark
from bot.services.profile_aesthetic import ProfileVisual
from bot.services.studio_print import jpeg, line, portrait


@dataclass(frozen=True)
class Look:
    title: str
    verdict: str
    outfit: str
    accent: str


LOOKS = {
    "noir": Look(
        "Midnight Tailoring",
        "The dress code is classified.",
        "Black satin / silver cuffs",
        "#daff54",
    ),
    "ice": Look(
        "Soft Focus", "Quiet luxury, loud entrance.", "Ivory knit / pearl details", "#a6eaff"
    ),
    "pop": Look(
        "Hyper Pop", "The spotlight needs sunglasses.", "Patent jacket / tinted lenses", "#ff85cf"
    ),
    "rose": Look(
        "Velvet Crush", "Looks sweet. Owns the runway.", "Rose velvet / chrome boots", "#ff95ba"
    ),
    "warm": Look("Heat Wave", "Front row at golden hour.", "Amber shades / suede coat", "#ff9968"),
    "cool": Look(
        "After Hours",
        "Last train home, first on the bill.",
        "Cobalt denim / steel chains",
        "#92caff",
    ),
    "earth": Look(
        "Wild Form", "Even the concrete is blooming.", "Olive cargos / canvas high-tops", "#b5f487"
    ),
}


def spread(v: ProfileVisual) -> tuple[bytes, dict[str, object]]:
    art = portrait(v.avatar, v.name, 790, "#444047")
    banner = _asset(v.banner)
    sample = art.resize((64, 64))
    if banner:
        sample.paste(ImageOps.fit(banner.convert("RGB"), (64, 20)), (0, 44))
    lum = ImageStat.Stat(sample.convert("L"))
    contrast = min(100, round(lum.stddev[0] * 1.4))
    colors = cast(
        list[tuple[int, tuple[int, int, int]]], sample.quantize(12).convert("RGB").getcolors(12)
    )
    hues = [(n, *rgb_to_hsv(r / 255, g / 255, b / 255)) for n, (r, g, b) in colors]
    chroma = sum(n * s * val for n, _, s, val in hues) / 4096
    hue = max(hues, key=lambda t: t[0] * t[2] * t[3])[1] * 360
    if chroma < 0.095:
        key = "noir" if lum.mean[0] < 135 else "ice"
    elif chroma > 0.47:
        key = "pop"
    elif hue < 42 or hue >= 356:
        key = "warm"
    elif hue < 165:
        key = "earth"
    elif hue < 265:
        key = "cool"
    else:
        key = "rose"
    look = LOOKS[key]
    # Reward both a tightly edited palette and expressive use of color.
    punch = min(100, round(135 * sqrt(chroma)))
    focus = round(100 * sum(n * n for n, _ in sample.quantize(8).getcolors() or []) / 4096**2)
    score = min(100, round(48 + 0.29 * contrast + 0.26 * max(punch, focus)))
    ink, paper, pop = "#111113", "#fff9ef", look.accent
    page = Image.new("RGB", (1440, 1060), ink)
    d = ImageDraw.Draw(page)
    line(d, 44, 48, "MEYAYA    /    THE STYLE ISSUE", 26, paper, 640)
    line(d, 1395, 48, "PROFILE STUDIO     +     VOL. 01", 25, pop, 625, anchor="rm")
    d.line((44, 82, 1396, 82), fill=paper, width=3)
    page.paste(art, (44, 113))
    deco = _asset(v.decoration)
    if deco:
        deco = ImageOps.contain(deco, (790, 790))
        page.paste(deco, (439 - deco.width // 2, 508 - deco.height // 2), deco)
    d.rectangle((859, 113, 1396, 903), fill=paper)
    line(d, 885, 218, "DRIP", 201, ink, 484)
    line(d, 894, 322, "C H E C K    /    0 1", 28, ink, 453)
    _spark(d, 1333, 325, 39, ink)
    d.line((892, 376, 1362, 376), fill=ink, width=4)
    line(d, 892, 437, look.title, 60, ink, 470, "serif")
    line(d, 892, 501, look.verdict, 29, ink, 470, "regular")
    d.rectangle((859, 552, 1396, 751), fill=pop)
    line(d, 888, 654, str(score), 174, ink, 305)
    line(d, 1365, 693, "/ 100", 48, ink, 150, anchor="rm")
    line(d, 892, 805, "WEAR IT WITH", 23, ink, 440)
    line(d, 892, 854, look.outfit, 31, ink, 473, "regular")
    label = Image.new("RGB", (326, 78), pop)
    line(ImageDraw.Draw(label), 163, 40, "COVER  STAR", 34, ink, 293, anchor="mm")
    tag = label.convert("RGBA").rotate(7, expand=True, resample=Image.Resampling.BICUBIC)
    page.paste(tag, (21, 784), tag)
    line(d, 44, 979, v.name, 84, paper, 794)
    for i, c in enumerate(v.palette[:5]):
        d.rectangle((861 + i * 62, 951, 917 + i * 62, 1011), fill=c, outline=paper)
    x = 1209
    for bit in f"{v.user_id % 65536:016b}":
        w = 7 if bit == "1" else 2
        d.rectangle((x, 951, x + w, 1011), fill=paper)
        x += w + 6
    return jpeg(page), dict(
        target_id=v.user_id,
        name=v.name,
        look=look.title,
        drip=score,
        verdict=look.verdict,
        outfit=look.outfit,
        contrast=contrast,
        color_punch=punch,
        palette_focus=focus,
        method="Playful fashion score from artwork contrast, color intensity and palette concentration. No profile completeness points.",
    )
