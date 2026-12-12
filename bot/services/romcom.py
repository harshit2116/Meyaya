"""One consistent fictional movie for each ship roll."""

from dataclasses import dataclass
from hashlib import sha256
from random import Random
from typing import Any

from PIL import Image, ImageDraw, ImageOps, ImageFilter

from bot.services.studio_print import jpeg, line, portrait
from bot.utils.card_text import normalize_card_text


@dataclass(frozen=True)
class Movie:
    title: str
    trope: str
    tagline: str
    scene: str
    ending: str


MOVIES = (
    Movie(
        "Extra Credit",
        "Academic rivals",
        "One trophy. Two terrible losers.",
        "{a} challenges {b} to trivia night at a tiny café. They turn up in matching team shirts.",
        "The final question is about the day they met. Both get it wrong.",
    ),
    Movie(
        "Double Booked",
        "Forced proximity",
        "Two tickets. One very small booth.",
        "{a} and {b} book the same listening booth at a vinyl shop. Each gets to pick one song.",
        "Both reach for the same record, then spend an hour arguing about side B.",
    ),
    Movie(
        "Wrong Platform",
        "Strangers to something",
        "A missed train. An excellent detour.",
        "{a} follows {b} onto the wrong train. They get off at a seaside arcade with one coin left.",
        "A single claw machine win leaves them sharing custody of a stuffed shark.",
    ),
    Movie(
        "Plus One",
        "Fake dating",
        "A little too good at pretending.",
        "{a} brings {b} to a wedding as a pretend date. A cousin hands them the microphone.",
        "Their improvised story wins a standing ovation and an invite to brunch.",
    ),
    Movie(
        "Out of Focus",
        "Opposites attract",
        "A perfect picture of terrible timing.",
        "{a} tries to take a serious rooftop portrait of {b}. A flock of pigeons takes over the set.",
        "The only good photo is the one where neither can stop laughing.",
    ),
    Movie(
        "After the Rain",
        "Slow burn",
        "One umbrella. The long way home.",
        "{a} meets {b} at a flower market just as the rain hits. They shelter beneath a striped awning.",
        "The rain stops. Neither mentions it for another twenty minutes.",
    ),
    Movie(
        "Table for Two",
        "Friends to lovers",
        "Everyone knew except them.",
        "{a} and {b} visit their usual noodle bar. The chef has put candles on their table.",
        "The entire kitchen cheers when they finally order one dessert with two spoons.",
    ),
    Movie(
        "On Repeat",
        "Second chance",
        "Some songs deserve an encore.",
        "{a} spots {b} at an open mic and signs them up for their old karaoke duet.",
        "They forget every lyric except the line they used to sing at each other.",
    ),
)
SOLO = Movie(
    "Me Time",
    "Self-love",
    "A table for one. The whole world on hold.",
    "{a} takes a solo trip to a midnight cinema and orders the biggest popcorn on the menu.",
    "The best part? No sharing.",
)


@dataclass(frozen=True)
class Cast:
    first: Any
    second: Any
    score: int
    name: str
    movie: Movie

    @classmethod
    def create(cls, first: Any, second: Any, score: int) -> "Cast":
        def clean(member: Any) -> str:
            return (
                "".join(c for c in normalize_card_text(member.display_name) if c.isalnum())[:20]
                or "Star"
            )

        a, b = clean(first), clean(second)
        if first.id == second.id:
            return cls(first, second, score, a, SOLO)
        seed = sha256(f"{first.id}:{second.id}:{score}".encode()).digest()[0]
        pool = MOVIES[:3] if score < 35 else MOVIES[2:6] if score < 70 else MOVIES[4:]
        return cls(
            first,
            second,
            score,
            a[: (len(a) + 1) // 2] + b[len(b) // 2 :].lower(),
            pool[seed % len(pool)],
        )

    @property
    def playable(self) -> bool:
        return self.first.id != self.second.id and not (self.first.bot or self.second.bot)


# Shadow, horizon and marquee colors for each screenplay.
PALETTES = {
    "Extra Credit": ("#21152e", "#dc6956", "#ffce77"),
    "Double Booked": ("#191039", "#af4585", "#ffb1b4"),
    "Wrong Platform": ("#081f38", "#448caa", "#ffcb88"),
    "Plus One": ("#340f23", "#d35c6e", "#ffcd9f"),
    "Out of Focus": ("#180d31", "#914476", "#ffacc1"),
    "After the Rain": ("#081b38", "#407b99", "#99ece5"),
    "Table for Two": ("#35141d", "#d26746", "#ffda8b"),
    "On Repeat": ("#160d32", "#6147ab", "#ffade4"),
    "Me Time": ("#121433", "#935887", "#ffd999"),
}
CREAM = "#fff6e5"


def _skyline(page: Image.Image, cast: Cast, ink: str, dusk: str, neon: str) -> None:
    """Draw a seeded city silhouette with miniature lit windows and a reflected glow."""
    rng = Random(cast.movie.title)
    d = ImageDraw.Draw(page, "RGBA")
    for layer, base, color in ((0, 1160, dusk + "54"), (1, 1200, ink + "ca"), (2, 1220, ink)):
        x = -10
        while x < 1120:
            w = rng.randint(24, 72)
            h = rng.randint(36, 106) + round(abs(x - 560) * 0.16)
            y = base - h
            d.rectangle((x, y, x + w, 1225), fill=color)
            if rng.random() < 0.32:
                d.rectangle((x + w // 3, y - 12, x + w * 2 // 3, y), fill=color)
                d.line((x + w // 2, y - 35, x + w // 2, y), fill=color, width=2)
            if layer:
                for xx in range(x + 6, x + w - 5, 10):
                    for yy in range(y + 9, 1210, 12):
                        if rng.random() < 0.25:
                            d.rectangle(
                                (xx, yy, xx + 3, yy + 5), fill=neon + rng.choice(("60", "90", "ca"))
                            )
            x += w
    for _ in range(230):
        x = rng.randrange(1120)
        y = rng.randrange(1224, 1264)
        d.line((x, y, x + rng.randrange(3, 38), y), fill=neon + "42", width=1)
    for _ in range(95):
        x, y = rng.randrange(1120), rng.randrange(575, 1065)
        r = rng.choice((1, 1, 2, 3))
        d.ellipse((x - r, y - r, x + r, y + r), fill=CREAM + rng.choice(("55", "aa", "ee")))
    for x, y in [(92, 822), (1023, 738), (827, 1012), (215, 690), (791, 591)]:
        d.polygon(
            [
                (x, y - 19),
                (x + 3, y - 3),
                (x + 13, y),
                (x + 3, y + 3),
                (x, y + 19),
                (x - 3, y + 3),
                (x - 13, y),
                (x - 3, y - 3),
            ],
            fill=CREAM,
        )


def poster(cast: Cast, left: bytes | None, right: bytes | None) -> bytes:
    movie = cast.movie
    solo = cast.first.id == cast.second.id
    ink, dusk, neon = PALETTES[movie.title]
    page = Image.new("RGB", (1120, 1410), ink)
    # Extend both portraits into the title with a soft cinematic color wash.
    if solo:
        scene = portrait(left, cast.first.display_name, 704, dusk)
        backdrop = scene.resize((1120, 1120)).filter(ImageFilter.GaussianBlur(35))
        page.paste(backdrop, (0, -115))
        edge = Image.new("L", (704, 1))
        edge.putdata([min(255, x * 3, (703 - x) * 3) for x in range(704)])
        page.paste(scene, (208, 86), edge.resize(scene.size))
    else:
        for first, member, raw in ((True, cast.first, left), (False, cast.second, right)):
            art = portrait(raw, member.display_name, 704, dusk)
            toned = ImageOps.colorize(art.convert("L"), ink, neon if first else "#bbd9ff")
            art = Image.blend(art, toned, 0.15)
            x = -70 if first else 486
            if first:
                page.paste(art, (x, 86))
            else:
                mask = Image.new("L", art.size)
                ImageDraw.Draw(mask).polygon([(142, 0), (704, 0), (704, 704), (9, 704)], fill=255)
                page.paste(art, (x, 86), mask)
    wash = Image.new("L", (1, 1410))
    wash.putdata(
        [round(255 * max(0, min(1, (205 - y) / 120), min(1, (y - 460) / 254))) for y in range(1410)]
    )
    page.paste(ink, (0, 0, 1120, 1410), wash.resize(page.size))
    light = Image.new("L", (560, 705))
    ImageDraw.Draw(light).ellipse((-90, 520, 650, 730), fill=230)
    light = light.filter(ImageFilter.GaussianBlur(54)).resize(page.size)
    page.paste(dusk, (0, 0, 1120, 1410), light)
    _skyline(page, cast, ink, dusk, neon)
    d = ImageDraw.Draw(page)
    if not solo:
        d.line((620, 138, 530, 615), fill=CREAM, width=4)
    line(d, 560, 37, "MEYAYA PICTURES   /   PRESENTS", 22, neon, 950, anchor="mm")
    if solo:
        line(d, 560, 94, cast.first.display_name, 49, CREAM, 985, "serif", "mm")
    else:
        line(d, 295, 93, cast.first.display_name, 43, CREAM, 486, "serif", "mm")
        line(d, 825, 93, cast.second.display_name, 43, CREAM, 486, "serif", "mm")
        line(d, 560, 96, "&", 42, neon, 55, "script", "mm")
    # Set the final word in a contrasting brush script.
    lead, last = movie.title.rsplit(" ", 1)
    line(d, 560, 666, movie.tagline, 38, CREAM, 1000, "regular", "mm")
    line(d, 560, 791, lead, 144, CREAM, 978, "serif", "mm")
    script = Image.new("RGBA", (1040, 320))
    line(ImageDraw.Draw(script), 520, 165, last, 188, neon, 950, "script", "mm")
    script = script.rotate(5, Image.Resampling.BICUBIC)
    page.paste(script, (40, 792), script)
    d.rounded_rectangle((318, 1060, 802, 1118), radius=29, fill=ink, outline=neon, width=2)
    line(d, 560, 1088, movie.trope.upper(), 27, CREAM, 441, anchor="mm")
    # The cinema ticket carries the pair name and original roll.
    d.rounded_rectangle((44, 1270, 1076, 1370), radius=13, fill=CREAM)
    for y in range(1275, 1368, 12):
        d.line((784, y, 784, y + 6), fill=ink, width=2)
    for x in (44, 1076):
        d.ellipse((x - 15, 1305, x + 15, 1335), fill=ink)
    line(d, 85, 1321, "ADMIT ONE" if solo else "ADMIT TWO", 23, ink, 160)
    d.line((265, 1292, 265, 1348), fill=ink, width=2)
    line(d, 524, 1321, cast.name, 56, ink, 470, "script", "mm")
    line(d, 926, 1320, f"{cast.score}% MATCH", 33, ink, 242, anchor="mm")
    return jpeg(page)
