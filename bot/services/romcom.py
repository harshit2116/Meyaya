"""One consistent fictional movie for each ship roll."""

from dataclasses import dataclass
from hashlib import sha256
from typing import Any

from PIL import Image, ImageDraw, ImageOps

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


def poster(cast: Cast, left: bytes | None, right: bytes | None) -> bytes:
    page = Image.new("RGB", (1120, 1410), "#fff0d9")
    red, ink, paper = "#c52d42", "#203046", "#fff0d9"
    d = ImageDraw.Draw(page)
    line(
        d,
        560,
        70,
        "M E Y A Y A     P I C T U R E S     P R E S E N T S",
        25,
        red,
        1000,
        anchor="mm",
    )
    line(d, 560, 200, cast.movie.title, 145, red, 1020, "serif", "mm")
    line(d, 560, 320, cast.movie.tagline, 46, ink, 1010, "script", "mm")
    for x, y, angle, member, raw, tint in (
        (310, 727, 8, cast.first, left, "#fd9e8f"),
        (810, 739, -7, cast.second, right, "#9bbfd5"),
    ):
        photo = Image.new("RGB", (500, 603), "white")
        art = portrait(raw, member.display_name, 462, tint)
        toned = ImageOps.colorize(art.convert("L"), ink, tint)
        photo.paste(Image.blend(art, toned, 0.18), (19, 19))
        line(ImageDraw.Draw(photo), 250, 549, member.display_name, 56, ink, 465, "script", "mm")
        cut = photo.convert("RGBA").rotate(angle, resample=Image.Resampling.BICUBIC, expand=True)
        pos = (x - cut.width // 2, y - cut.height // 2)
        page.paste(
            "#dfbda7",
            (pos[0] + 6, pos[1] + 9, pos[0] + 6 + cut.width, pos[1] + 9 + cut.height),
            cut,
        )
        page.paste(cut, pos, cut)
    d.ellipse((471, 650, 649, 828), fill=red, outline=paper, width=6)
    line(d, 560, 739, f"{cast.score}%", 54, paper, 150, "script", "mm")
    line(d, 560, 1147, cast.name, 87, red, 1000, "script", "mm")
    line(d, 560, 1231, cast.movie.trope.upper(), 36, ink, 980, anchor="mm")
    d.line((55, 1292, 1065, 1292), fill=ink, width=2)
    line(
        d, 560, 1345, "A ROMANTIC COMEDY     /     ONLY IN YOUR SERVER", 27, ink, 1000, anchor="mm"
    )
    return jpeg(page)
