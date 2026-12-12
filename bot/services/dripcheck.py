"""A fashion spread based on the actual color distribution of the artwork."""

from colorsys import rgb_to_hsv
from dataclasses import dataclass
from math import cos, pi, sin, sqrt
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


# Each issue changes the assignment and punchline, never the photo's score.
ISSUES = (
    (
        "The airport",
        "You packed six outfits for a layover.",
        "The suitcase is taking the next flight.",
    ),
    ("The group project", "You did none of the slides.", "Somehow you're on the cover."),
    ("The supermarket", "You went out for milk.", "Aisle four is now fashion week."),
    ("The wedding", "You came as a plus one.", "Why is the photographer following you?"),
    ("The final boss", "The health bar is optional.", "The entrance takes three cutscenes."),
    ("The café", "You ordered one iced coffee.", "They named the autumn menu after you."),
    ("The group chat", "You left everyone on read.", "Then came back with a whole rebrand."),
    ("The library", "The sign said quiet, please.", "Your outfit got a written warning."),
    ("The sleepover", "Everyone else wore pajamas.", "You brought a lighting crew."),
    ("The elevator", "It's a twelve second ride.", "You still managed two outfit changes."),
    ("The heist", "You were supposed to blend in.", "The security footage won best costume."),
    (
        "The reunion",
        "You said you'd keep it casual.",
        "The group photo now has a creative director.",
    ),
    ("The first date", "The reservation was for two.", "Your outfit needed its own table."),
    ("The interview", "They asked for a portfolio.", "You pointed at yourself. Fair enough."),
    ("The concert", "You bought the cheapest seat.", "The fan cams are all about you."),
    ("The museum", "You stood still for a minute.", "Someone put a little plaque next to you."),
)


def spread(v: ProfileVisual, issue: int = 0) -> tuple[bytes, dict[str, object]]:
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
    venue, setup, payoff = ISSUES[issue]
    ink, paper, pop = "#121117", "#fff9ee", look.accent
    page = Image.new("RGB", (1440, 1060), ink)
    d = ImageDraw.Draw(page)
    # Screen-printed dots, torn edge, and an oversized instant photo.
    d.polygon([(0, 0), (797, 0), (718, 1060), (0, 1060)], fill=pop)
    for y in range(0, 1060, 18):
        for x in range((y // 18 % 2) * 9, 755, 18):
            radius = max(1, 4 - y // 260)
            d.ellipse((x - radius, y - radius, x + radius, y + radius), fill=ink)
    for y in range(0, 1060, 12):
        x = 792 - y * 79 // 1060
        d.polygon([(x - 6, y), (x + ((y * 7) % 17), y + 6), (x - 7, y + 15)], fill=pop)
    deco = _asset(v.decoration)
    if deco:
        deco = ImageOps.contain(deco, art.size)
        art.paste(deco, ((790 - deco.width) // 2, (790 - deco.height) // 2), deco)
    photo = Image.new("RGB", (672, 796), paper)
    photo.paste(art.resize((636, 636), Image.Resampling.LANCZOS), (18, 18))
    line(ImageDraw.Draw(photo), 298, 728, v.name, 75, ink, 536, "script", "mm")
    cut = photo.convert("RGBA").rotate(5, expand=True, resample=Image.Resampling.BICUBIC)
    page.paste(ink, (32, 115, 32 + cut.width, 115 + cut.height), cut)
    page.paste(cut, (22, 102), cut)
    tape = Image.new("RGBA", (274, 63), (255, 247, 213, 217))
    line(ImageDraw.Draw(tape), 137, 34, "MEYAYA   /   STUDIO", 23, ink, 242, anchor="mm")
    tape = tape.rotate(-7, expand=True, resample=Image.Resampling.BICUBIC)
    page.paste(tape, (219, 77), tape)
    _spark(d, 692, 123, 59, ink)
    _spark(d, 692, 123, 42, paper)
    _spark(d, 644, 169, 18, paper)
    line(d, 855, 74, "THE FIT FILES", 30, pop, 375)
    line(d, 1376, 74, f"ISSUE   {issue + 1:02}", 26, paper, 192, anchor="rm")
    d.line((856, 112, 1376, 112), fill=paper, width=3)
    line(d, 845, 253, "DRIP", 232, paper, 535)
    label = Image.new("RGB", (365, 100), pop)
    line(ImageDraw.Draw(label), 182, 54, "CHECK!", 89, ink, 330, "script", "mm")
    tag = label.convert("RGBA").rotate(7, expand=True, resample=Image.Resampling.BICUBIC)
    page.paste(tag, (1008, 299), tag)
    line(d, 852, 468, look.title, 69, pop, 525, "serif")
    line(d, 855, 538, look.verdict, 32, paper, 520, "regular")
    d.line((856, 592, 1376, 592), fill="#615d66", width=2)
    line(d, 855, 644, "THE FIT", 23, pop, 190)
    for j, c in enumerate(v.palette[:5]):
        x = 1171 + j * 44
        d.ellipse((x, 626, x + 35, 661), fill=c, outline=paper, width=2)
    line(d, 855, 707, look.outfit, 37, paper, 524)
    # Die-cut score sticker sits across the corner of the photograph.
    for radius, fill in ((138, ink), (131, paper), (122, ink)):
        points = []
        for i in range(44):
            r = radius * (1 if i % 2 == 0 else 0.89)
            points.append((672 + r * cos(pi * i / 22), 708 + r * sin(pi * i / 22)))
        d.polygon(points, fill=fill)
    line(d, 672, 690, str(score), 110, pop, 175, anchor="mm")
    line(d, 672, 763, "OUT OF 100", 20, paper, 140, anchor="mm")
    d.rounded_rectangle((810, 791, 1390, 1000), radius=23, fill=paper)
    d.polygon([(829, 944), (777, 984), (835, 977)], fill=paper)
    line(d, 840, 836, venue.upper(), 28, ink, 515)
    line(d, 840, 900, setup, 34, ink, 520, "regular")
    line(d, 840, 951, payoff, 35, ink, 520, "script")
    return jpeg(page), dict(
        target_id=v.user_id,
        name=v.name,
        look=look.title,
        drip=score,
        verdict=look.verdict,
        assignment=venue,
        commentary=f"{setup} {payoff}",
        outfit=look.outfit,
        contrast=contrast,
        color_punch=punch,
        palette_focus=focus,
        method="Playful fashion score from artwork contrast, color intensity and palette concentration. No profile completeness points.",
    )
