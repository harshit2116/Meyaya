"""Pixel sprites and floor layout for the Purradox cottage."""

from functools import lru_cache
from io import BytesIO
from math import sin, tau
from itertools import pairwise
from typing import cast
from PIL import Image, ImageColor, ImageDraw, ImageOps

from bot.services.cottage_scenery import FRAMES, FRAME_MS, ambient
from bot.services.mooncats import PHOTOS, PROFILES

Point = tuple[int, int]
RGB = tuple[int, int, int]
SPOTS = ((2, 1), (5, 0), (0, 0), (6, 2), (1, 2))
START = (3, 1)
STEPS = {"left": (-1, 0), "right": (1, 0), "up": (0, -1), "down": (0, 1)}
INK = "#352139"


def step(pos: Point, direction: str, count: int) -> Point | None:
    dx, dy = STEPS[direction]
    x, y = pos[0] + dx, pos[1] + dy
    if 0 <= x < 7 and 0 <= y < 3 and (x, y) not in SPOTS[:count]:
        return (x, y)
    return None


def outfit(data: bytes, uid: int) -> tuple[RGB, RGB]:
    """Use only the visible colours of the small Discord avatar."""
    colours: list[RGB] = []
    if data:
        try:
            with Image.open(BytesIO(data)) as im:
                thumb = im.convert("RGBA").resize((32, 32))
                pixels = cast(tuple[tuple[int, int, int, int], ...], thumb.get_flattened_data())
                values = [(r, g, b) for r, g, b, a in pixels if a >= 128]
                if values:
                    strip = Image.new("RGB", (len(values), 1))
                    strip.putdata(values)
                    palette = strip.quantize(6).convert("RGB")
                    colours = [
                        cast(RGB, c) for _, c in sorted(palette.getcolors() or [], reverse=True)
                    ]
        except (ValueError, OSError):
            pass
    if not colours:
        colours = [((uid * 59) % 200 + 40, (uid * 97) % 180 + 50, (uid * 31) % 180 + 50)]
    primary = max(colours[:4], key=lambda c: max(c) - min(c))
    return primary, min(colours, key=sum)


def shade(c: RGB, light: int) -> RGB:
    base = 255 if light > 0 else 0
    r, g, b = [(v * (100 - abs(light)) + base * abs(light)) // 100 for v in c]
    return r, g, b


def stamp(rows: str, colours: dict[str, str | RGB], scale: int = 2) -> Image.Image:
    lines = rows.split()
    im = Image.new("RGBA", (max(map(len, lines)), len(lines)))
    pen = ImageDraw.Draw(im)
    for y, row in enumerate(lines):
        for x, key in enumerate(row):
            if key != ".":
                pen.point((x, y), fill=colours[key])
    return im.resize((im.width * scale, im.height * scale), Image.Resampling.NEAREST)


_FRONT = """
.......##..........
.....##hH#####.....
....#hHLHHHhhh#....
...#hHHHHhhhhhh#...
..#hHHhhhhhHhhhh#..
..#hhhhhhsHHhhgh#..
.#hhhhhssshhhhwhh#.
.#hhhssssssshhhhh#.
.#hhssssssssssshh#.
.#hhssssssssssshh#.
.#hhppssssssspphh#.
..#hhssssmsssshh#..
..#hhh#sssss#hhh#..
...#h#waaaaaw#h#...
....#cawwwwwac#....
...#accccgcccca#...
...#cd#ccwcc#dc#...
...#dd#ccwcc#dd#...
...#ss#ddddd#ss#...
....##vvvvvvv##....
......#bv#vb#......
......#bb#bb#......
.....#bbb#bbb#.....
.....####.####.....
"""
_SIDE = """
......##...........
.....#Hh######.....
...##HLHHHHhhh#....
..#hHHHHhhhhhhh#...
..#hHHhhhhhhHhhh#..
.#hhhhghhhhhshhh#..
.#hhhgwhhhhssshhh#.
.#hhhhghhhsssssh#..
.#hhhhhhsssssssh#..
.#hhhhhhspssssss#..
..#hhhhhhssppsss#..
..#hhhhhhhssssm#...
..#hhh#wh#ssss#....
...#hh#awwwww#.....
....##daacccc#.....
....#ddacc#cc#.....
....#bdacc#cc#.....
....#bbddd#cc#.....
....#bb#ss#dd#.....
.....##vvvvvv#.....
......#vv#vv#......
......#bb#bb#......
......#bbb#bbb#....
......####.####....
"""
_BACK = """
........##.........
.....###Hh####.....
....#hHHHLHHhh#....
...#hHHHHHHHHhh#...
..#hHHhhhhhhhHhh#..
..#HHhhhhhhhhhHh#..
.#hhhhhhhhhhhhhhh#.
.#hhhhhhhhhhhhhhh#.
.#hhhHHhhhhhhHhhh#.
.#hhhhhhhhhhhhhhh#.
.#hhhhhhhhhHhhhhh#.
..#hhhhhhhhhhhhh#..
..#hhhhh###hhhhh#..
...#hh#wwwww#hh#...
....##c#####c##....
...#ac#bbbbb#ca#...
...#cc#bbgbb#cc#...
...#dd#ddddd#dd#...
...#ss#bbbbb#ss#...
....##vvvvvvv##....
......#bv#vb#......
......#bb#bb#......
......#bb#bb#......
......###.###......
"""


@lru_cache(maxsize=192)
def player(palette: tuple[RGB, RGB], facing: str, blink: bool, smile: bool = False) -> Image.Image:
    cloth, hair = palette
    rows = _BACK if facing == "up" else _FRONT if facing == "down" else _SIDE
    sprite = stamp(
        rows,
        {
            "#": INK,
            "h": shade(hair, -20),
            "H": shade(hair, 18),
            "L": shade(hair, 46),
            "a": shade(cloth, 37),
            "c": cloth,
            "d": shade(cloth, -30),
            "v": "#534468",
            "s": "#ffdbad",
            "p": "#fa9186",
            "w": "#fff4ce",
            "e": "#231831",
            "m": "#c56362",
            "b": "#915347",
            "g": "#ffcd51",
        },
    )
    draw = ImageDraw.Draw(sprite)
    # Different silhouettes for cool, warm and neutral avatar palettes.
    r, g, b = cloth
    if b > r + 25:
        draw.polygon(
            [(7, 10), (2, 10), (0, 18), (2, 31), (5, 28), (8, 15)],
            fill=shade(hair, -16),
            outline=INK,
        )
        draw.rectangle((4, 9, 8, 12), fill=cloth)
    elif r > g + 25:
        draw.ellipse((4, 0, 15, 10), fill=shade(hair, -15), outline=INK, width=2)
        draw.line((6, 8, 13, 6), fill=shade(cloth, 30), width=2)
    if facing != "up":
        for x in (12, 22) if facing == "down" else (26,):
            if blink or smile:
                draw.rectangle((x, 16, x + 1, 19), fill="#ffdbad")
                draw.line([(x - 1, 19), (x, 18 if smile else 19), (x + 2, 19)], fill=INK)
            else:
                draw.rectangle((x, 16, x + 1, 19), fill=INK)
                draw.point((x, 16), fill="#fffdf1")
        if smile:
            x = 18 if facing == "down" else 28
            draw.line([(x - 1, 22), (x, 23), (x + 2, 22)], fill="#a84e5a")
    return ImageOps.mirror(sprite) if facing == "left" else sprite


# Pause between two short strokes. Offsets are mirrored with the whole pose.
STROKE = ((0, 0), (1, 0), (2, 1), (2, 2), (1, 3), (0, 3), (-1, 2), (-1, 1), (0, 0), (0, 0))


@lru_cache(maxsize=96)
def kneel(palette: tuple[RGB, RGB], facing: str, height: int, phase: int) -> Image.Image:
    cloth, hair = palette
    colours: dict[str, str | RGB] = {
        "#": INK,
        "h": shade(hair, -25),
        "H": shade(hair, 18),
        "c": cloth,
        "a": shade(cloth, 18),
        "d": shade(cloth, -26),
        "w": "#fff4ce",
        "s": "#ffdbad",
        "p": "#ff9584",
        "g": "#ffcf40",
        "b": "#a55549",
        "v": "#504363",
    }
    body = stamp(
        """
.....######....
...##hhhhhh##..
..#hhHHHHhhhh#.
..#hHHhhhhhHhh#
.#hhhhghhhshhh#
.#hhhgwhhssshh#
.#hhhhghsssssh#
.#hhhhhsss##ss#
..#hhhhspsssss#
..#hhhhhsspps#.
...#hh#wwsss#..
..#hh#aaa###...
...##dccc#.....
....#dccc##....
...#ddcccvv#...
.##vvvvvvvv#...
#bb#vvv####....
.######........
""",
        colours,
    )
    sleeve = stamp(
        """
....#####.
..##wssss#
.#aawsss#.
#accd###..
#cdd#.....
.###......
""",
        colours,
    )
    dx, dy = STROKE[phase]
    pose = Image.new("RGBA", (60, 38))
    pose.paste(body, (15, 2))
    # Anchor the cuff at ear height and keep the elbow against the sweater.
    wrist = pose.height - min(height, 30) + dy + 6
    pen = ImageDraw.Draw(pose)
    pen.rounded_rectangle(
        (29, 21, 43 + dx, max(29, wrist + 7)), radius=3, fill=cloth, outline=INK, width=2
    )
    pose.paste(sleeve, (37 + dx, wrist), sleeve)
    if cloth[2] > cloth[0] + 25:
        pen.polygon(
            [(22, 9), (15, 8), (11, 17), (13, 27), (19, 20)], fill=shade(hair, -16), outline=INK
        )
        pen.rectangle((17, 8, 20, 11), fill=cloth)
    elif cloth[0] > cloth[1] + 25:
        pen.ellipse((17, 0, 26, 9), fill=shade(hair, -15), outline=INK, width=2)
        pen.line((19, 8, 25, 6), fill=shade(cloth, 30), width=2)
    return ImageOps.mirror(pose) if facing == "left" else pose


COATS = {
    "ginger": "#ef923d",
    "ginger-white": "#f7a44c",
    "grey": "#9893a5",
    "tabby": "#b17b65",
    "cream": "#ffdfa7",
    "calico": "#fff2d5",
    "white": "#fff8ed",
    "seal-point": "#e6ba94",
    "siamese": "#f5d3ad",
    "black": "#494258",
    "black-white": "#494258",
    "tuxedo": "#514960",
    "tortoiseshell": "#794a45",
}
GUEST_COATS = {
    "Sockington": "grey",
    "Tombili": "tabby",
    "Lil Bub": "tabby",
    "Yapapa Cat": "white",
    "James": "white",
    "War Cat": "grey",
    "Big Floppa": "tabby",
    "Maxwell": "tuxedo",
    "Beluga": "white",
    "Banana Cat": "cream",
    "Happy Happy Happy": "tabby",
    "Huh? Cat": "cream",
    "Keyboard Cat": "ginger",
    "Smudge": "white",
    "CatJAM": "white",
    "Chipi Chapa Cat": "grey",
    "Pop Cat": "white",
    "Grumpy Cat": "seal-point",
    "OIIA Cat": "grey",
    "Larry": "ginger-white",
}


@lru_cache(maxsize=512)
def kitten(name: str, happy: bool, tail: int, stride: int) -> Image.Image:
    coat, age = PROFILES.get(name, (GUEST_COATS.get(name, "cream"), "adult"))
    fur = COATS[coat]
    point = coat in ("siamese", "seal-point")
    dark = coat in ("black", "black-white", "tuxedo")
    patch = "#975244" if point else "#de7137" if coat in ("calico", "tortoiseshell") else fur
    eyes = "#ffdf72" if dark else INK
    bib = "#fff6df" if coat in ("black-white", "tuxedo", "ginger-white", "calico", "white") else fur
    pet = stamp(
        """
..##.......##....
..#f#.....#f#....
..#pp#####pf#....
..#pffststff#....
.#ppfffffffff#...
.#fffeffffeff#...
.#fffeffffeff#...
.#frfffnfffrf#...
..#ffbbbbbff#.##.
...#fffffff#.#f#.
...#fbbbbbff##f#.
...#fbbbbbffff#..
...#bb#bb#bb##...
....########.....
""",
        {
            "#": INK,
            "f": fur,
            "p": patch,
            "b": bib,
            "e": eyes,
            "n": "#b35056",
            "r": "#ff9889",
            "s": "#a95f35" if coat in ("ginger", "ginger-white", "tabby") else fur,
            "t": fur,
        },
    )
    pen = ImageDraw.Draw(pet)
    # Redraw the free end of the tail around its fixed base.
    pen.rectangle((26, 14, 33, 19), fill=(0, 0, 0, 0))
    pen.rectangle((28, 20, 33, 21), fill=(0, 0, 0, 0))
    curve = [(27, 22), (30, 20), (30 + tail, 16), (29 + tail * 2, 14 + abs(tail))]
    pen.line(curve, fill=INK, width=5, joint="curve")
    pen.line(curve, fill=fur, width=2, joint="curve")
    if stride:
        pen.rectangle((6, 22, 25, 27), fill=(0, 0, 0, 0))
        for x, offset in ((9, stride), (19, -stride)):
            pen.rectangle((x + offset, 21, x + offset + 5, 27), fill=bib, outline=INK)
        pen.rectangle((9, 20, 22, 22), fill=fur)
    if happy:
        for x in (10, 20):
            pen.rectangle((x, 10, x + 1, 13), fill=fur)
            pen.line([(x - 2, 12), (x, 10), (x + 2, 12)], fill=eyes, width=2)
    if name == "Larry":
        pen.polygon(
            [(8, 7), (6, 0), (12, 4), (15, 0), (18, 4), (23, 0), (21, 7)],
            fill="#ffcf40",
            outline="#994035",
        )
    if name == "Banana Cat":
        pen.line([(3, 12), (6, 22), (15, 25), (26, 21), (28, 9)], fill="#ffde40", width=5)
    if name in GUEST_COATS:
        pen.rectangle((10, 17, 19, 18), fill="#e55769")
        pen.rectangle((14, 18, 16, 20), fill="#ffdb69")
    # Ear lining, catchlights and coat-specific markings.
    pen.line((6, 4, 8, 6), fill="#f99c8e", width=2)
    pen.line((23, 4, 21, 6), fill="#f99c8e", width=2)
    if coat in ("calico", "tortoiseshell"):
        pen.polygon([(17, 6), (23, 7), (25, 10), (22, 14), (17, 11)], fill="#604050")
        pen.rectangle((20, 18, 24, 21), fill=patch)
    if point:
        pen.polygon(
            [(7, 9), (13, 8), (16, 10), (22, 8), (24, 14), (15, 17), (8, 14)], fill="#815449"
        )
        eyes = "#89e7fc"
    if coat in ("tabby", "ginger", "ginger-white", "grey"):
        for k in (8, 10):
            pen.line((4, k, 7, k + 1), fill="#965850" if coat != "grey" else "#655675")
        for k in (12, 16, 20):
            pen.line(
                (k, 6, k, 8 if k == 16 else 7), fill="#935342" if coat != "grey" else "#635d78"
            )
    for x in (10, 20):
        if happy:
            pen.line([(x - 2, 12), (x, 10), (x + 2, 12)], fill=eyes, width=2)
        else:
            pen.rectangle((x - 1, 10, x + 1, 13), fill=eyes)
            pen.point((x, 10), fill="#ffffff")
    pen.line([(13, 15), (15, 16), (17, 15)], fill="#9b5355")
    if age == "kitten":
        pet = pet.resize((30, 24), Image.Resampling.NEAREST)
    else:
        stocky = name in {"Tombili", "Big Floppa", "OIIA Cat", "Smudge", "Marmalade", "Grumpy Cat"}
        pet = pet.resize((41 if stocky else 37, 29 if stocky else 31), Image.Resampling.NEAREST)
    return pet


@lru_cache(maxsize=1)
def cottage() -> Image.Image:
    with Image.open(PHOTOS / "cottage.png") as source:
        return source.convert("RGB").resize((384, 256), Image.Resampling.LANCZOS)


# Disjoint horizontal patrols. Cats return home before the loop repeats.
ROUTES = ((1, 4), (4, 6), (0, 2), (4, 6), (0, 2))


def patrol(index: int, pos: Point, tick: int) -> tuple[int, int]:
    col, row = SPOTS[index]
    low, high = ROUTES[index]
    if row == pos[1]:
        if pos[0] > col:
            high = min(high, pos[0] - 1)
        else:
            low = max(low, pos[0] + 1)
    goal = high if high - col > col - low else low
    phase = (tick + index * 18) % FRAMES / 2
    distance = (goal - col) * 44
    if phase < 6 or not distance:
        return 0, 0
    if phase < 19:
        return round(distance * (phase - 6) / 13), 1 if distance > 0 else -1
    if phase < 27:
        return distance, 0
    return round(distance * (40 - phase) / 13), -1 if distance > 0 else 1


@lru_cache(maxsize=1)
def background() -> Image.Image:
    return cottage().quantize(194)


def tower(tick: int, home: Point) -> tuple[int, int, int]:
    """Follow the shelves from floor to cubby roof to top bed, then back."""
    route = (
        (0, *home),
        (8, 42, 121),
        (16, 49, 76),
        (24, 23, 63),
        (32, 33, 46),
        (40, 33, 46),
        (48, 23, 63),
        (56, 49, 76),
        (66, 41, 120),
        (76, *home),
        (80, *home),
    )
    for (begin, x, y), (end, u, v) in pairwise(route):
        if tick <= end:
            t = (tick - begin) / (end - begin)
            arc = round(4 * t * (1 - t) * (9 if y != v else 0))
            return round(x + (u - x) * t), round(y + (v - y) * t), arc
    return *home, 0


@lru_cache(maxsize=FRAMES)
def _stage(tick: int) -> Image.Image:
    scene = cottage().copy()
    ambient(scene, tick)
    return scene


WALK_FRAMES = 10
WALK_MS = 50
SETTLE_FRAMES = 6


def _walk_pose(hero: Image.Image, facing: str, frame: int) -> tuple[Image.Image, int, int]:
    """Travel one tile, with two alternating footfalls and a planted landing."""
    dx, dy = STEPS[facing]
    progress = frame / WALK_FRAMES
    remaining = 1 - progress * progress * (3 - 2 * progress)
    x = -round(dx * 44 * remaining)
    y = -round(dy * 40 * remaining)
    swing = sin(tau * progress)
    lift = round(3 * abs(swing))
    if lift:
        hero = hero.copy()
        legs = hero.crop((0, 40, hero.width, 48))
        hero.paste((0, 0, 0, 0), (0, 40, hero.width, 48))
        for side in (-1, 1):
            foot = legs.crop((0, 0, 19, 8) if side < 0 else (19, 0, 38, 8))
            offset = round(dx * side * swing * 3)
            top = 40 - (lift if side * swing > 0 else 0)
            hero.paste(foot, ((0 if side < 0 else 19) + offset, top), foot)
    return hero, x, y - lift // 2


def _frame(
    names: tuple[str, ...],
    pos: Point,
    palette: tuple[RGB, RGB],
    focus: int,
    pet: bool,
    facing: str,
    tick: int,
    walk: int | None = None,
) -> Image.Image:
    scene = _stage(tick).copy()
    draw = ImageDraw.Draw(scene, "RGBA")
    wave = sin(tau * tick / 40)
    x, y = 60 + 44 * pos[0], 143 + 40 * pos[1]
    if pet:
        height = kitten(names[focus], True, 0, 0).height
        hero = kneel(palette, facing, height, (tick // 2) % len(STROKE))
        x += -10 if facing == "left" else 10
        y -= 4
    else:
        hero = player(palette, facing, tick in (15, 16, 59), tick in range(35, 43))
        if wave > 0:
            hero = hero.copy()
            hero.paste(hero.crop((0, 0, hero.width, 38)), (0, 1))
    if walk is not None:
        hero, offset_x, offset_y = _walk_pose(hero, facing, walk)
        x += offset_x
        y += offset_y
    actors = [(x, y, hero, False, 0)]
    for i, name in enumerate(names):
        chosen = focus == i
        happy = pet and chosen
        col, row = SPOTS[i]
        phase = (tick + 7 * i) % FRAMES
        dx, direction = (0, 0) if happy else patrol(i, pos, tick)
        tail = round(sin(tau * phase / 16))
        stride = (1, 0, -1, 0)[(phase // 2) % 4] if direction else 0
        sprite = kitten(name, happy or phase in (12, 13), tail, stride)
        if direction > 0 or (not direction and col < pos[0]):
            sprite = ImageOps.mirror(sprite)
        if happy:
            dx = 7 if pos[0] > col else -7
        lift = 0 if happy else 2 * abs(stride)
        actor = (60 + 44 * col + dx, 143 + 40 * row + (8 if happy else 0), sprite, chosen, lift)
        # The third spot is next to the tower. On small pages the first
        # cat can cross the floor when the player is clear of its path.
        climb = i == 2 or (i == 0 and len(names) < 3 and pos[0] >= 3)
        if climb and not happy:
            tx, ty, arc = tower(tick, (60 + 44 * col, 143 + 40 * row))
            face = kitten(
                name, 32 <= tick <= 40, tail, 0 if 32 <= tick <= 40 else (1 if tick % 6 < 3 else -1)
            )
            actor = (tx, ty, ImageOps.mirror(face) if 40 < tick < 76 else face, chosen, arc)
        if happy:
            actors.insert(0, actor)
        else:
            actors.append(actor)
    for x, y, sprite, chosen, lift in sorted(
        actors, key=lambda a: a[1] - (12 if pet and a[3] else 0)
    ):
        radius = 15 - lift // 2
        if lift > 2 and y < 120:
            radius = 0
        if radius:
            draw.ellipse((x - radius - 3, y - 4, x + radius + 3, y + 4), fill=(68, 31, 59, 40))
            draw.ellipse((x - radius, y - 3, x + radius, y + 2), fill=(65, 23, 39, 84))
        if x > 240 or y <= 145:
            # A soft rim from the hearth and window, masked to the sprite.
            sprite = sprite.copy()
            tint = ImageDraw.Draw(sprite)
            edge = range(sprite.width - 1, -1, -1) if x < 192 or x > 260 else range(sprite.width)
            for sy in range(2, sprite.height - 2):
                for sx in edge:
                    if cast(tuple[int, int, int, int], sprite.getpixel((sx, sy)))[3]:
                        tint.point((sx, sy), fill="#995546" if x < 275 else "#cc7550")
                        break
        scene.paste(sprite, (x - sprite.width // 2, y - sprite.height - lift), sprite)
        if chosen:
            mark = stamp(
                ".##.##. ####### ####### .#####. ..###.. ...#..."
                if pet
                else "####### .#####. ..###.. ...#...",
                {"#": "#ff3b6b" if pet else "#fff4ab"},
            )
            mx = x - mark.width // 2
            if pet:
                mx += -7 if facing == "left" else 7
            my = y - sprite.height - mark.height - (9 if pet else 4) - lift - round(2 * wave)
            my = max(2, my)
            for ox, oy in ((0, -1), (0, 1), (1, 0), (-1, 0)):
                scene.paste(
                    INK, (mx + ox, my + oy, mx + ox + mark.width, my + oy + mark.height), mark
                )
            scene.paste(mark, (mx, my), mark)
    return scene


@lru_cache(maxsize=12)
def render(
    names: tuple[str, ...],
    pos: Point,
    palette: tuple[RGB, RGB],
    focus: int,
    pet: bool,
    facing: str,
    phase: int = 0,
    walking: bool = False,
) -> bytes:
    # Share a single palette across frames so the wood and rug never flicker.
    colours = background().copy()
    accents = [*palette, shade(palette[1], -25), shade(palette[1], 18), shade(palette[0], 18)]
    accents.extend(
        cast(RGB, ImageColor.getrgb(c))
        for c in [
            *COATS.values(),
            INK,
            "#ff3b6b",
            "#fff4ab",
            "#ffdbad",
            "#fff4ce",
            "#231831",
            "#ffdf72",
        ]
    )
    colours.putpalette((colours.getpalette() or [])[: 194 * 3] + [v for c in accents for v in c])
    frames = []
    for index in range(WALK_FRAMES + SETTLE_FRAMES if walking else FRAMES):
        elapsed = round(index * WALK_MS / FRAME_MS) if walking else index
        tick = (phase + elapsed) % FRAMES
        frame = _frame(
            names,
            pos,
            palette,
            focus,
            pet,
            facing,
            tick,
            index if walking and index < WALK_FRAMES else None,
        )
        indexed = frame.quantize(palette=colours, dither=Image.Dither.NONE)
        frames.append(indexed.resize((768, 512), Image.Resampling.NEAREST))
    output = BytesIO()
    frames[0].save(
        output,
        "GIF",
        save_all=True,
        append_images=frames[1:],
        duration=WALK_MS if walking else FRAME_MS,
        **({} if walking else {"loop": 0}),
        disposal=1,
        optimize=True,
    )
    return output.getvalue()
