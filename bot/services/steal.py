"""Two avatar tracks for the 498 x 234 Bento clip."""

from io import BytesIO
from pathlib import Path

from PIL import Image, ImageDraw

from bot.services.studio_print import portrait

TEMPLATE = Path(__file__).resolve().parents[1] / "assets" / "steal" / "bento.gif"

# Center x, center y, diameter. The caller enters after the opening close-up.
TARGET = (
    *((158, 94, 172),) * 3, *((145, 78, 162),) * 8,
    (299, 140, 64), (299, 140, 64), (304, 152, 66), (305, 155, 67),
    (305, 168, 67), (304, 185, 68), (306, 198, 68), (305, 203, 67),
    (307, 208, 67), (307, 208, 67), (302, 203, 70), (314, 209, 73),
    (301, 207, 78), (292, 175, 94), (285, 170, 115),
    (193, 89, 27), (188, 89, 26), (199, 90, 25), (201, 88, 24),
)
THIEF = (
    *(None,) * 11,
    (351, 119, 67), (351, 119, 67), (369, 126, 71), (368, 128, 71),
    (370, 135, 72), (359, 151, 72), (347, 158, 72), (348, 164, 74),
    (347, 166, 74), (347, 157, 76), (350, 139, 78), (350, 134, 82),
    (351, 109, 96), (353, 63, 115), (357, 36, 136),
    (202, 65, 30), (204, 66, 29), (208, 64, 28), (207, 64, 27),
)


def _badge(data: bytes, name: str, color: str) -> Image.Image:
    badge = Image.new("RGBA", (256, 256))
    draw = ImageDraw.Draw(badge)
    draw.ellipse((0, 0, 255, 255), fill=color, outline="#1c152a", width=5)
    mask = Image.new("L", (232, 232))
    ImageDraw.Draw(mask).ellipse((0, 0, 231, 231), fill=255)
    badge.paste(portrait(data, name, 232, "#30283e"), (12, 12), mask)
    return badge


def render_steal(thief: str, thief_avatar: bytes, target: str, target_avatar: bytes) -> bytes:
    caller = _badge(thief_avatar, thief, "#79ebff")
    stolen = _badge(target_avatar, target, "#ff92b8")
    frames: list[Image.Image] = []
    delays: list[int] = []
    with Image.open(TEMPLATE) as source:
        if source.size != (498, 234) or getattr(source, "n_frames", 0) != len(TARGET):
            raise ValueError("Unexpected Bento GIF layout")
        for index, (a, b) in enumerate(zip(THIEF, TARGET, strict=True)):
            source.seek(index)
            page = source.convert("RGB")
            for badge, track in ((caller, a), (stolen, b)):
                if track is None:
                    continue
                x, y, size = track
                icon = badge.resize((size, size), Image.Resampling.LANCZOS)
                page.paste(icon, (x - size // 2, y - size // 2), icon)
            frames.append(page.quantize(256, method=Image.Quantize.FASTOCTREE))
            delays.append(source.info["duration"])
    output = BytesIO()
    frames[0].save(output, "GIF", save_all=True, append_images=frames[1:],
                   duration=delays, loop=0, disposal=1, optimize=False)
    return output.getvalue()
