"""Image preparation for the EMDX panel (runs in an executor: Pillow is blocking)."""
from __future__ import annotations

import io

from PIL import Image, ImageEnhance, ImageFilter, ImageOps

from .const import PANEL_LONG, PANEL_SHORT

# The six Spectra 6 inks, as nominal RGB. The real inks are duller; the panel's own
# dithering ("panel" mode) usually looks best, this is here for crisp graphics.
SPECTRA6 = [
    (0, 0, 0),
    (255, 255, 255),
    (255, 255, 0),
    (255, 0, 0),
    (0, 0, 255),
    (0, 255, 0),
]


def prepare_image(
    data: bytes,
    *,
    portrait: bool,
    fit: str = "contain",
    rotate: int = 0,
    background: str = "white",
    brightness: float = 1.0,
    contrast: float = 1.0,
    saturation: float = 1.0,
    sharpen: float = 0.0,
    color_mode: str = "panel",
) -> bytes:
    """Return a PNG sized exactly for the panel."""
    img = Image.open(io.BytesIO(data))
    img = ImageOps.exif_transpose(img)
    img = img.convert("RGB")
    if rotate:
        img = img.rotate(-int(rotate), expand=True)  # clockwise degrees

    size = (PANEL_SHORT, PANEL_LONG) if portrait else (PANEL_LONG, PANEL_SHORT)
    if fit == "stretch":
        img = img.resize(size, Image.Resampling.LANCZOS)
    elif fit == "cover":
        img = ImageOps.fit(img, size, Image.Resampling.LANCZOS)
    else:  # contain
        img = ImageOps.pad(img, size, Image.Resampling.LANCZOS, color=background)

    if brightness != 1.0:
        img = ImageEnhance.Brightness(img).enhance(brightness)
    if contrast != 1.0:
        img = ImageEnhance.Contrast(img).enhance(contrast)
    if saturation != 1.0:
        img = ImageEnhance.Color(img).enhance(saturation)
    if sharpen > 0:
        img = img.filter(ImageFilter.UnsharpMask(radius=2, percent=int(sharpen * 100), threshold=2))

    if color_mode == "grayscale":
        img = ImageOps.grayscale(img).convert("RGB")
    elif color_mode == "six_color":
        pal = Image.new("P", (1, 1))
        flat = [c for rgb in SPECTRA6 for c in rgb]
        pal.putpalette(flat + flat[:3] * (256 - len(SPECTRA6)))
        img = img.quantize(palette=pal, dither=Image.Dither.FLOYDSTEINBERG).convert("RGB")

    out = io.BytesIO()
    img.save(out, format="PNG", optimize=True)
    return out.getvalue()


def thumbnail(data: bytes, max_side: int = 640) -> bytes:
    img = Image.open(io.BytesIO(data)).convert("RGB")
    img.thumbnail((max_side, max_side))
    out = io.BytesIO()
    img.save(out, format="JPEG", quality=85)
    return out.getvalue()
