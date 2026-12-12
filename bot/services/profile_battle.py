"""Profile face-off. The web component's frame atlas is built once by export.mjs."""

from dataclasses import dataclass
from functools import lru_cache
from io import BytesIO
from pathlib import Path
from math import cos, sin, pi

from PIL import Image, ImageDraw, ImageOps, ImageStat

from bot.services.profile_aesthetic import ProfileVisual, calculate_category_scores
from bot.services.studio_print import line, portrait

ATLAS = Path(__file__).parents[1] / "assets/profile/battle/frames.png"
SHADOW = ("#ab4535", "#217177")
INK, PAPER = "#132337", "#fff5df"
TEAMS = ("#ff896b", "#67dedb")
ROWS = ("Readability", "Detail balance", "Contrast", "Color harmony")


@dataclass(frozen=True)
class Entry:
    name: str
    values: tuple[int, ...]

    @property
    def score(self) -> int:
        return round(sum(self.values) / len(self.values))


def judge(v: ProfileVisual) -> Entry:
    reviewed = calculate_category_scores(v)
    if reviewed.detail_kind == "unavailable":
        raise ValueError("I couldn't load both avatars. Try again in a moment.")
    gray = portrait(v.avatar, v.name, 96, INK).convert("L")
    contrast = min(100, round(ImageStat.Stat(gray).stddev[0] * 1.55))
    # No paid profile extras required. Use the avatar palette alone when necessary.
    harmony = reviewed.harmony_score if reviewed.comparison_available else v.harmony_score
    return Entry(v.name, (reviewed.avatar_score, reviewed.originality_score, contrast, harmony))


def _star(d: ImageDraw.ImageDraw, x: int, y: int, r: int, color: str) -> None:
    d.polygon(
        [
            (x, y - r),
            (x + 2, y - 2),
            (x + r, y),
            (x + 2, y + 2),
            (x, y + r),
            (x - 2, y + 2),
            (x - r, y),
            (x - 2, y - 2),
        ],
        fill=color,
    )


@lru_cache(maxsize=1)
def _arena() -> Image.Image:
    with Image.open(ATLAS.with_name("tournament.png")) as source:
        return ImageOps.fit(source.convert("RGB"), (800, 656), Image.Resampling.LANCZOS)


def _board(left: ProfileVisual, right: ProfileVisual) -> Image.Image:
    arena = _arena()
    board = arena.copy()
    # Frame the stands behind the portraits and the arena floor behind the score reveal.
    board.paste(arena.crop((0, 258, 800, 656)).resize((800, 223), Image.Resampling.LANCZOS), (0, 433))
    shade = ImageDraw.Draw(board, "RGBA")
    shade.rectangle((0, 0, 799, 36), fill=(19, 35, 55, 225))
    shade.rectangle((0, 211, 799, 431), fill=(19, 35, 55, 175))
    shade.rectangle((0, 398, 799, 431), fill=(19, 35, 55, 140))
    d = ImageDraw.Draw(board)
    line(d, 400, 18, "MEYAYA   /   PROFILE BATTLE", 20, PAPER, 500, anchor="mm")
    for side, v in enumerate((left, right)):
        color = TEAMS[side]

        def mirror(x: int, side: int = side) -> int:
            return x if not side else 799 - x

        for k in range(5):
            x = 165 + k * 16
            d.polygon(
                [(mirror(x), 10), (mirror(x + 9), 10), (mirror(x + 2), 26), (mirror(x - 7), 26)],
                fill=color,
            )
        d.line((mirror(12), 18, mirror(144), 18), fill=color, width=2)
        px = 94 if not side else 602
        d.rectangle((px - 5, 42, px + 108, 156), fill=INK, outline=color, width=3)
        board.paste(portrait(v.avatar, v.name, 104, INK), (px, 47))
        d.polygon(
            [(mirror(x), y) for x, y in ((42, 155), (274, 155), (253, 202), (21, 202))], fill=INK
        )
        d.line((mirror(24), 201, mirror(253), 201), fill=color, width=4)
        line(d, mirror(147), 178, v.name, 29, PAPER, 199, anchor="mm")
    d.polygon(
        [(430, 37), (383, 110), (408, 110), (354, 211), (430, 124), (407, 124), (456, 37)],
        fill="#ffdf72",
    )
    d.polygon(
        [
            (325, 88),
            (371, 96),
            (381, 65),
            (405, 94),
            (465, 72),
            (444, 117),
            (480, 143),
            (431, 149),
            (422, 178),
            (392, 154),
            (336, 177),
            (352, 137),
            (317, 121),
            (349, 114),
        ],
        fill=INK,
    )
    line(d, 398, 133, "VS", 68, "#ffdf72", 98, "script", "mm")
    for r, label in enumerate(ROWS):
        y = 239 + r * 43
        shade.rectangle((0, y - 19, 799, y + 19), fill=(15, 33, 53, 145))
        for i, x in enumerate((64, 514)):
            d.rounded_rectangle(
                (x, y - 10, x + 222, y + 10), 5, fill=INK, outline=SHADOW[i], width=2
            )
            for j in range(1, 10):
                d.line((x + j * 22, y - 7, x + j * 22, y + 7), fill="#343452", width=2)
            edge = 0 if not i else 794
            d.rectangle((edge, y - 19, edge + 5, y + 19), fill=TEAMS[i])
        d.polygon(
            [(294, y), (310, y - 18), (490, y - 18), (506, y), (490, y + 18), (310, y + 18)],
            fill="#355370",
        )
        line(d, 400, y, label, 20, PAPER, 177, anchor="mm")
    for y in (210, 397, 431):
        d.line((0, y, 400, y), fill=TEAMS[0], width=2)
        d.line((400, y, 800, y), fill=TEAMS[1], width=2)
    return board


def _score(board: Image.Image, side: int, row: int, score: int) -> None:
    d = ImageDraw.Draw(board)
    y = 239 + 43 * row
    w = round(222 * score / 100)
    x = 286 - w if not side else 514
    if w:
        d.rounded_rectangle((x, y - 9, x + w, y + 9), min(4, w // 2), fill=TEAMS[side])
        d.line((x, y + 6, x + w, y + 6), fill=SHADOW[side], width=4)
        if w > 9:
            d.line((x + 4, y - 6, x + w - 4, y - 6), fill=PAPER, width=2)
    line(d, 34 if not side else 766, y, str(score), 23, TEAMS[side], 54, anchor="mm")


def _plate(page: Image.Image, side: int, cx: int, name: str, value: str, scale: float = 1) -> None:
    d = ImageDraw.Draw(page)
    color = TEAMS[side]
    for dy, fill in ((7, INK), (0, color)):
        d.polygon(
            [
                (cx - 134, 460 + dy),
                (cx + 161, 460 + dy),
                (cx + 134, 622 + dy),
                (cx - 161, 622 + dy),
            ],
            fill=fill,
            outline=INK,
            width=4,
        )
    d.polygon([(cx - 130, 466), (cx + 152, 466), (cx + 136, 570), (cx - 147, 570)], fill=INK)
    for n in range(3):
        x = cx - 143 + n * 10
        d.line((x, 612, x + 5, 585), fill=SHADOW[side], width=4)
    line(d, cx, 517, value, round(95 * scale), color, 239, anchor="mm")
    line(d, cx, 594, name, 27, INK, 216, anchor="mm")


def _verdict(board: Image.Image, players: tuple[Entry, Entry], frame: int) -> Image.Image:
    # Wind up, collide, recoil, then spring the crown onto the winning side.
    page = board.copy()
    d = ImageDraw.Draw(page)
    tied = players[0].score == players[1].score
    line(
        d,
        400,
        415,
        "MEYAYA'S VERDICT   /   DRAW" if tied and frame >= 10 else "MEYAYA'S VERDICT",
        19,
        PAPER,
        700,
        anchor="mm",
    )
    offset = (416, 335, 216, 74, -34, -12, 12, 8, -3, 0)[min(frame, 9)]
    if 4 <= frame <= 11:
        radius = 96 - (frame - 4) * 11
        for i in range(14):
            angle = i * pi / 7
            x = 400 + round((178 - radius) * cos(angle))
            y = 542 + round((178 - radius) * sin(angle) * 0.54)
            d.polygon(
                [
                    (x, y),
                    (x + round(radius * cos(angle)), y + round(radius * sin(angle) * 0.54)),
                    (x + round(radius * 0.12), y + round(radius * 0.08)),
                ],
                fill="#ffdf72",
            )
    for side, p in enumerate(players):
        cx = 202 - offset if not side else 598 + offset
        if frame < 4:
            for j in range(4):
                y = 480 + j * 36
                d.line((cx - 200, y, cx + 200, y), fill=TEAMS[side], width=4)
        total = round(p.score * min(1, frame / 10))
        _plate(
            page,
            side,
            cx,
            p.name,
            str(total),
            (1.15, 0.85, 1.05, 1)[min(3, max(0, frame - 10))] if frame >= 10 else 1,
        )
    if frame >= 5:
        d.polygon(
            [(400, 490), (445, 532), (400, 575), (355, 532)], fill=INK, outline="#ffdf72", width=3
        )
        line(d, 400, 536, "=" if tied and frame >= 10 else "VS", 34, PAPER, 70, "script", "mm")
    if frame >= 10:
        for side, p in enumerate(players):
            if p.score < players[1 - side].score:
                continue
            x = 202 + 396 * side
            y = (451, 455, 465, 455, 460)[min(4, frame - 10)]
            d.polygon(
                [
                    (x - 38, y - 14),
                    (x - 17, y - 1),
                    (x, y - 21),
                    (x + 17, y - 1),
                    (x + 38, y - 14),
                    (x + 30, y + 12),
                    (x - 30, y + 12),
                ],
                fill="#ffdf72",
                outline=INK,
                width=3,
            )
            for sign in (-1, 1):
                _star(d, x + sign * 70, 468, 14 if frame in (12, 13) else 7, PAPER)
    return page


def _victory(visual: ProfileVisual, side: int, score: int) -> Image.Image:
    page = _arena().copy()
    d = ImageDraw.Draw(page)
    gold = "#ffdf72"
    d.polygon([(146, 14), (654, 14), (629, 61), (171, 61)], fill=INK, outline=gold, width=2)
    line(d, 400, 36, "PROFILE BATTLE    /    VICTORY", 32, gold, 730, anchor="mm")
    art = portrait(visual.avatar, visual.name, 300, INK)
    for r, c in ((165, INK), (159, gold), (154, INK)):
        d.ellipse((400 - r, 277 - r, 400 + r, 277 + r), fill=c)
    mask = Image.new("L", art.size)
    ImageDraw.Draw(mask).ellipse((0, 0, 299, 299), fill=255)
    page.paste(art, (250, 127), mask)
    d.polygon(
        [(346, 89), (375, 112), (400, 76), (425, 112), (454, 89), (441, 138), (359, 138)],
        fill=gold,
        outline=INK,
        width=5,
    )
    for x in (198, 602):
        _star(d, x, 260, 28, gold)
        _star(d, x + 26, 222, 11, PAPER)
    d.polygon(
        [(58, 445), (763, 445), (742, 535), (37, 535)], fill=INK, outline=TEAMS[side], width=5
    )
    line(d, 400, 493, visual.name, 58, PAPER, 644, anchor="mm")
    d.rounded_rectangle((219, 554, 581, 637), 12, fill=INK, outline=gold, width=3)
    line(d, 400, 596, f"WINNER   {score}/100", 32, gold, 334, anchor="mm")
    return page


@dataclass(frozen=True)
class BattleResult:
    players: tuple[Entry, Entry]
    still: bytes
    gif: bytes | None = None
    duration_ms: int = 0


def render(left: ProfileVisual, right: ProfileVisual, limit: int) -> BattleResult:
    players = judge(left), judge(right)
    board = _board(left, right)
    with Image.open(ATLAS) as source:
        atlas = source.convert("RGB")
    # Reserve palette space for the VFX and both teams before quantizing.
    swatches = Image.new("RGB", (800, 1056))
    swatches.paste(board)
    swatches.paste(atlas.crop((0, 6000, 440, 6300)), (0, 656))
    swatches.paste(_verdict(board, players, 14).crop((400, 433, 800, 655)), (400, 656))
    palette = swatches.quantize(256)

    def compact(im: Image.Image) -> Image.Image:
        return im.quantize(palette=palette, dither=Image.Dither.NONE)

    frames = []
    delays = []

    def push(im: Image.Image, ms: int) -> None:
        frames.append(compact(im))
        delays.append(ms)

    first = board.copy()
    line(
        ImageDraw.Draw(first),
        400,
        415,
        "SIDE BY SIDE   /   FOUR ROUNDS",
        19,
        PAPER,
        740,
        anchor="mm",
    )
    d = ImageDraw.Draw(first)
    d.polygon(
        [(200, 478), (610, 478), (575, 596), (170, 596)], fill=INK, outline="#ffdf72", width=4
    )
    line(d, 400, 542, "Ready?", 92, PAPER, 385, "script", "mm")
    push(first, 320)
    steps = (0, 3, 6, 9, 13, 18, 20, 22, 26)
    effects = [
        atlas.crop((0, i * 300, 440, i * 300 + 300)).resize((314, 214), Image.Resampling.LANCZOS)
        for i in steps
    ]
    levels = (0, 0.21, 0.48, 0.74, 0.92, 0.99, 1, 1, 1)
    for row, label in enumerate(ROWS):
        for side, player in enumerate(players):
            score = player.values[row]
            for index, effect in enumerate(effects):
                if index == 6:
                    _score(board, side, row, score)
                page = board.copy()
                value = round(score * levels[index])
                if 0 < index < 6:
                    _score(page, side, row, value)
                d = ImageDraw.Draw(page)
                line(
                    d,
                    400,
                    415,
                    f"ROUND {row + 1}    /    {label.upper()}    /    REVEAL",
                    18,
                    PAPER,
                    730,
                    anchor="mm",
                )
                x = 600 - 400 * side
                d.polygon(
                    [(x - 172, 434), (x + 191, 434), (x + 170, 655), (x - 192, 655)],
                    fill=TEAMS[side],
                )
                d.polygon(
                    [(x - 165, 435), (x + 183, 435), (x + 163, 655), (x - 185, 655)], fill=PAPER
                )
                page.paste(effect, (x - 157, 437))
                _plate(
                    page,
                    side,
                    800 - x,
                    player.name,
                    str(value),
                    (1, 1, 1, 1, 1, 1, 1.17, 0.91, 1)[index],
                )
                push(page, 110 if index == 8 else 40)
    final = _verdict(board, players, 14)
    for frame in range(14):
        push(_verdict(board, players, frame), 40)
    if players[0].score != players[1].score:
        push(final, 800)
        side = int(players[1].score > players[0].score)
        final = _victory((left, right)[side], side, players[side].score)
    push(final, 500)
    still = BytesIO()
    final.save(still, "PNG")
    for size in (final.size, (600, 492), (400, 328)):
        if still.tell() <= limit:
            break
        still = BytesIO()
        reduced = final if size == final.size else final.resize(size, Image.Resampling.LANCZOS)
        reduced.quantize(64).save(still, "PNG", optimize=True)
    if still.tell() > limit:
        raise ValueError("The battle card exceeds this channel's upload limit.")
    for stride in (1, 2):
        out = BytesIO()
        frames[0].save(
            out,
            "GIF",
            save_all=True,
            append_images=frames[1:-1:stride] + [frames[-1]],
            duration=[delays[0]]
            + [
                sum(delays[i : min(i + stride, len(delays) - 1)])
                for i in range(1, len(delays) - 1, stride)
            ]
            + [delays[-1]],
            # No looping extension. The final result stays on screen.
            disposal=1,
            optimize=False,
        )
        if out.tell() <= limit:
            return BattleResult(players, still.getvalue(), out.getvalue(), sum(delays))
    return BattleResult(players, still.getvalue())
