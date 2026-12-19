"""Ambient pixel animation for the 384 by 256 cottage stage."""

from functools import lru_cache
from math import cos, sin, tau
from PIL import Image, ImageDraw

FRAMES = 80
FRAME_MS = 70


def _breeze(scene: Image.Image, angle: float) -> None:
    # Move the free edges only, keeping the curtain ties and vine stems anchored.
    for left, top, right, bottom, phase in (
        (116, 52, 133, 80, 0.0),
        (251, 52, 268, 80, 0.4),
        (72, 49, 80, 87, 1.1),
        (286, 54, 294, 86, 2.3),
        (166, 72, 178, 94, 0.8),
    ):
        for y in range(top, bottom, 3):
            dx = round(
                2.3 * (y - top) / (bottom - top) * sin(2 * angle + phase + (y - top) * 0.035)
            )
            if dx:
                scene.paste(scene.crop((left, y, right, min(y + 3, bottom))), (left + dx, y))


_SKY = (138, 18, 244, 48)


@lru_cache(maxsize=1)
def _glass() -> Image.Image:
    """Visible sky in cottage.png, measured in 384 x 256 stage coordinates."""
    mask = Image.new("L", (384, 256))
    pen = ImageDraw.Draw(mask)
    for left, right in ((158, 172), (177, 189), (193, 206), (210, 224)):
        pen.rectangle((left, 19, right, 30), fill=255)
        pen.rectangle((left, 35, right, 46), fill=255)
    # The curtains taper towards the ties, and ivy covers one upper pane.
    pen.polygon([(146, 19), (154, 19), (154, 30), (143, 30)], fill=255)
    pen.polygon([(229, 19), (234, 19), (237, 30), (229, 30)], fill=255)
    pen.polygon([(141, 35), (154, 35), (154, 46), (139, 46), (139, 39)], fill=255)
    pen.polygon([(229, 35), (240, 35), (243, 41), (243, 46), (229, 46)], fill=255)
    pen.polygon([(177, 18), (183, 18), (180, 22)], fill=0)
    return mask.crop(_SKY)


def _window(scene: Image.Image, phase: float) -> None:
    sky = scene.crop(_SKY)
    pen = ImageDraw.Draw(sky, "RGBA")
    for shift, base in ((0.0, 9), (0.48, 26), (0.83, 12)):
        x = round((phase + shift) % 1 * (sky.width + 36)) - 34
        for dx, h in ((0, 1), (5, 3), (10, 5), (17, 3), (22, 2)):
            pen.rounded_rectangle(
                (x + dx, base - h, x + dx + 10, base), radius=2, fill=(255, 230, 195, 95)
            )
    if 0.08 < phase < 0.75:
        t = (phase - 0.08) / 0.67
        x = round(-5 + (sky.width + 10) * t)
        y = round(24 - 4 * sin(t * 3.14) + 2 * sin(t * 15))
        draw = ImageDraw.Draw(sky)
        w = round(2 + 1.5 * cos(phase * tau * 12))
        for side in (-1, 1):
            draw.polygon(
                [(x, y), (x + side * w, y - 4), (x + side * w, y), (x + side * 2, y + 2)],
                fill="#fff1aa",
            )
        draw.line((x, y - 1, x, y + 2), fill="#a45059")
    scene.paste(sky, _SKY, _glass())


def _hearth(scene: Image.Image, a: float) -> None:
    pen = ImageDraw.Draw(scene, "RGBA")
    for x, y, r in (
        (353, 81, 36),
        (44, 36, 8),
        (300, 29, 10),
        (371, 25, 9),
        (88, 50, 7),
        (133, 15, 10),
    ):
        pulse = sin(5 * a + x) + 0.55 * sin(11 * a + x)
        for k in (1.0, 0.65, 0.4):
            radius = round(k * r)
            pen.ellipse(
                (x - radius, y - radius, x + radius, y + radius),
                fill=(255, 169, 59, round(16 + 7 * pulse)),
            )
        if r < 12:
            pen.polygon(
                [(x - 1, y), (x + round(pulse), y - 4), (x + 1, y), (x, y + 1)], fill="#fffaac"
            )
    for j in range(5):
        x = 343 + j * 5
        y = 81
        h = round(8 + 3 * sin(7 * a + j * 3) + 2 * cos(13 * a + j) + (4 if j == 2 else 0))
        lean = round(sin(5 * a + j) * 2)
        for size, tint in ((h, "#ff9829"), (h - 2, "#ffe14c"), (h // 2, "#ffffba")):
            pen.polygon(
                [
                    (x - 3, y),
                    (x - 2, y - size // 2),
                    (x + lean, y - size),
                    (x + 2, y - size // 3),
                    (x + 3, y),
                ],
                fill=tint,
            )
    for j in range(7):
        t = (a / tau * 2 + j / 7) % 1
        x = round(342 + j * 3.5 + 2 * sin(10 * t + j))
        y = round(77 - 18 * t)
        pen.point((x, y), fill=(255, 246, 142, round(255 * (1 - t))))


def ambient(scene: Image.Image, tick: int) -> None:
    phase = tick / FRAMES
    a = phase * tau
    _breeze(scene, a)
    _window(scene, phase)
    _hearth(scene, a)
    pen = ImageDraw.Draw(scene, "RGBA")
    for j in range(22):
        x = round(50 + (j * 53) % 281 + 5 * sin(a + j))
        y = round(78 + (j * 23) % 94 + 7 * cos(a + j))
        opacity = round(100 + 99 * sin(2 * a + j * 1.7))
        pen.rectangle((x, y, x + 1, y + 1), fill=(255, 249, 170, opacity))
        if opacity > 182:
            pen.line((x - 1, y, x + 2, y), fill="#fffbb5")
            pen.line((x, y - 1, x, y + 2), fill="#fffbb5")
    # Yarn rolls along the bottom edge, clear of the three walking lanes.
    for start, run, y, r, body, thread in (
        (58, 88, 242, 7, "#db507e", "#ffb0ac"),
        (306, -57, 239, 5, "#468888", "#bce8bc"),
    ):
        travel = round(run * (1 - cos(a)) / 2)
        x = start + travel
        pen.ellipse((x - r - 2, y + r - 2, x + r + 2, y + r + 2), fill=(85, 39, 58, 80))
        pen.ellipse((x - r, y - r, x + r, y + r), fill=body, outline="#763851")
        for i in (-1, 0, 1):
            angle = travel / r + i * 0.4
            dx, dy = round((r - 1) * cos(angle)), round((r - 1) * sin(angle))
            pen.line((x - dx, y - dy, x + dx, y + dy), fill=thread)
