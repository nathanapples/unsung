"""Draw Unsung's icon and logo: a portrait e-paper panel with a white border showing a scene in the six Spectra inks."""
import sys
from PIL import Image, ImageDraw, ImageFont, ImageFilter

INK = {"black": (28, 30, 34), "white": (247, 245, 238), "yellow": (240, 196, 25),
       "red": (200, 52, 44), "blue": (36, 92, 168), "green": (52, 132, 72)}


FRAME = (250, 250, 248)        # white border
FRAME_EDGE = (206, 208, 212)   # thin edge so the white frame reads on light backgrounds
STAND = (214, 216, 220)


def icon(size: int) -> Image.Image:
    """Flat e-paper panel in portrait with a white border, showing a scene in the six inks."""
    S = size * 4  # supersample
    im = Image.new("RGBA", (S, S), (0, 0, 0, 0))
    d = ImageDraw.Draw(im)
    u = S / 100
    fx0, fy0, fx1, fy1 = 19 * u, 3 * u, 81 * u, 89 * u
    # soft shadow
    sh = Image.new("RGBA", (S, S), (0, 0, 0, 0))
    ImageDraw.Draw(sh).rounded_rectangle([fx0 + 2 * u, fy0 + 4 * u, fx1 + 2 * u, fy1 + 4 * u], radius=8 * u,
                                         fill=(0, 0, 0, 80))
    im.alpha_composite(sh.filter(ImageFilter.GaussianBlur(2.2 * u)))
    # stand
    d.rounded_rectangle([41 * u, 88 * u, 59 * u, 94 * u], radius=2 * u, fill=STAND, outline=FRAME_EDGE,
                        width=max(1, int(0.6 * u)))
    # white frame (portrait panel)
    d.rounded_rectangle([fx0, fy0, fx1, fy1], radius=8 * u, fill=FRAME, outline=FRAME_EDGE,
                        width=max(1, int(0.8 * u)))
    # paper
    x0, y0, x1, y1 = fx0 + 6 * u, fy0 + 6 * u, fx1 - 6 * u, fy1 - 6 * u
    paper = Image.new("RGBA", (int(x1 - x0), int(y1 - y0)), INK["white"] + (255,))
    pd = ImageDraw.Draw(paper)
    w, h = paper.size
    pd.rectangle([0, 0, w, h * 0.66], fill=INK["blue"])                                    # sky
    pd.ellipse([w * 0.58, h * 0.08, w * 0.86, h * 0.08 + w * 0.28], fill=INK["yellow"])   # sun
    pd.ellipse([-w * 0.45, h * 0.52, w * 0.80, h * 1.30], fill=INK["green"])              # hill
    pd.ellipse([w * 0.25, h * 0.62, w * 1.50, h * 1.40], fill=(40, 108, 58))              # far hill
    hx, hy, hw = w * 0.26, h * 0.52, w * 0.36                                             # house
    pd.polygon([(hx - hw * 0.12, hy), (hx + hw / 2, hy - hw * 0.55), (hx + hw * 1.12, hy)], fill=INK["red"])
    pd.rectangle([hx, hy, hx + hw, hy + hw * 0.75], fill=INK["white"])
    pd.rectangle([hx + hw * 0.40, hy + hw * 0.32, hx + hw * 0.62, hy + hw * 0.75], fill=INK["black"])
    mask = Image.new("L", paper.size, 0)
    ImageDraw.Draw(mask).rounded_rectangle([0, 0, w - 1, h - 1], radius=2.5 * u, fill=255)
    im.paste(paper, (int(x0), int(y0)), mask)
    return im.resize((size, size), Image.Resampling.LANCZOS)


def logo(height: int, dark: bool) -> Image.Image:
    ic = icon(height)
    font = None
    for path in ("/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",
                 "/usr/share/fonts/truetype/liberation/LiberationSans-Bold.ttf"):
        try:
            font = ImageFont.truetype(path, int(height * 0.48))
            break
        except OSError:
            continue
    text = "Unsung"
    tmp = ImageDraw.Draw(Image.new("RGBA", (1, 1)))
    l, t, r, b = tmp.textbbox((0, 0), text, font=font)
    W = height + int(height * 0.12) + (r - l)
    im = Image.new("RGBA", (W, height), (0, 0, 0, 0))
    im.alpha_composite(ic, (0, 0))
    color = (240, 240, 240, 255) if dark else (40, 44, 52, 255)
    ImageDraw.Draw(im).text((height + int(height*0.12) - l, (height - (b - t))//2 - t), text, font=font, fill=color)
    return im


if __name__ == "__main__":
    out = sys.argv[1]
    icon(256).save(f"{out}/icon.png", optimize=True)
    icon(512).save(f"{out}/icon@2x.png", optimize=True)
    logo(128, False).save(f"{out}/logo.png", optimize=True)
    logo(256, False).save(f"{out}/logo@2x.png", optimize=True)
    logo(128, True).save(f"{out}/dark_logo.png", optimize=True)
    logo(256, True).save(f"{out}/dark_logo@2x.png", optimize=True)
