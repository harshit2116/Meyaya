"""Print typography and artwork shared by the magazine and cinema cards."""

from functools import lru_cache
from io import BytesIO
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont, ImageOps

from bot.services.aura_archive import _asset, _serif
from bot.services.card_renderer import CardFont, font
from bot.utils.card_text import draw_text, measure_text, normalize_card_text


@lru_cache(maxsize=80)
def face(size: int, family: str) -> CardFont:
    if family == "script":
        return ImageFont.truetype(
            str(Path(__file__).parents[1] / "assets/celestial/besties/Kalam-Bold.ttf"), size
        )
    if family == "serif":
        return _serif(size)
    if family == "bold":
        for path in (
            "C:/Windows/Fonts/arialbd.ttf",
            "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",
        ):
            if Path(path).is_file():
                return ImageFont.truetype(path, size)
    return font(size)


def line(
    draw: ImageDraw.ImageDraw,
    x: int,
    y: int,
    value: str,
    size: int,
    color: str,
    width: int,
    family: str = "bold",
    anchor: str = "lm",
) -> None:
    text = " ".join(normalize_card_text(value).split())[:96]
    while size > 18 and measure_text(draw, text, face(size, family)) > width:
        size -= 3
    chosen = face(size, family)
    while len(text) > 1 and measure_text(draw, text, chosen) > width:
        text = text[:-2] + "…"
    draw_text(draw, (x, y), text, chosen, color, anchor=anchor)


def portrait(data: bytes | None, name: str, size: int, color: str) -> Image.Image:
    art = _asset(data)
    panel = Image.new("RGB", (size, size), color)
    if art:
        art = ImageOps.fit(art, panel.size, Image.Resampling.LANCZOS)
        panel.paste(art, mask=art.getchannel("A"))
    else:
        line(
            ImageDraw.Draw(panel),
            size // 2,
            size // 2,
            name[:1] or "?",
            size // 2,
            "white",
            size,
            anchor="mm",
        )
    return panel


def jpeg(image: Image.Image) -> bytes:
    out = BytesIO()
    image.convert("RGB").save(out, "JPEG", quality=93, subsampling=0)
    return out.getvalue()
