"""Draw Unsung's icon and logo: a cartoon colour e-paper panel showing a scene in the six Spectra inks."""
import sys
from PIL import Image, ImageDraw, ImageFont, ImageFilter

INK = {"black": (28, 30, 34), "white": (247, 245, 238), "yellow": (240, 196, 25),
       "red": (200, 52, 44), "blue": (36, 92, 168), "green": (52, 132, 72)}


OUTLINE = (34, 38, 46)
BEZEL = (236, 236, 232)
EDGE = (196, 198, 200)


def icon(size: int) -> Image.Image:
    """Cartoon of a slim colour e-paper panel (portrait), bold outlines, tilted a little."""
    S = size * 4  # supersample
    u = S / 100
    W, H = int(62 * u), int(86 * u)          # panel canvas before rotation
    pad = int(6 * u)
    panel = Image.new("RGBA", (W + 2 * pad, H + 2 * pad), (0, 0, 0, 0))
    d = ImageDraw.Draw(panel)
    lw = max(2, int(2.6 * u))                 # cartoon outline width
    x0, y0, x1, y1 = pad, pad, pad + W, pad + H
    # side thickness (the slim body peeking out on the right/bottom)
    d.rounded_rectangle([x0 + 2.2 * u, y0 + 2.2 * u, x1 + 2.2 * u, y1 + 2.2 * u], radius=6 * u,
                        fill=EDGE, outline=OUTLINE, width=lw)
    # front bezel
    d.rounded_rectangle([x0, y0, x1, y1], radius=6 * u, fill=BEZEL, outline=OUTLINE, width=lw)
    # screen
    sx0, sy0, sx1, sy1 = x0 + 5 * u, y0 + 5 * u, x1 - 5 * u, y1 - 5 * u
    sw, sh = int(sx1 - sx0), int(sy1 - sy0)
    scr = Image.new("RGBA", (sw, sh), INK["white"] + (255,))
    sd = ImageDraw.Draw(scr)
    sd.rectangle([0, 0, sw, sh * 0.70], fill=INK["blue"])                                   # sky
    sd.ellipse([sw * 0.60, sh * 0.08, sw * 0.86, sh * 0.08 + sw * 0.26], fill=INK["yellow"],
               outline=OUTLINE, width=max(1, lw // 2))                                      # sun
    sd.ellipse([-sw * 0.45, sh * 0.48, sw * 0.80, sh * 1.30], fill=INK["green"],
               outline=OUTLINE, width=max(1, lw // 2))                                      # hill
    sd.ellipse([sw * 0.25, sh * 0.60, sw * 1.50, sh * 1.40], fill=(40, 108, 58),
               outline=OUTLINE, width=max(1, lw // 2))                                      # far hill
    hx, hy, hw = sw * 0.26, sh * 0.50, sw * 0.36                                            # house
    sd.rectangle([hx, hy, hx + hw, hy + hw * 0.72], fill=INK["white"], outline=OUTLINE, width=max(1, lw // 2))
    sd.polygon([(hx - hw * 0.14, hy + 1), (hx + hw / 2, hy - hw * 0.55), (hx + hw * 1.14, hy + 1)],
               fill=INK["red"], outline=OUTLINE, width=max(1, lw // 2))
    sd.rectangle([hx + hw * 0.40, hy + hw * 0.32, hx + hw * 0.62, hy + hw * 0.72], fill=INK["black"])
    m = Image.new("L", (sw, sh), 0)
    ImageDraw.Draw(m).rounded_rectangle([0, 0, sw - 1, sh - 1], radius=2 * u, fill=255)
    panel.paste(scr, (int(sx0), int(sy0)), m)
    d.rounded_rectangle([sx0, sy0, sx1, sy1], radius=2 * u, outline=OUTLINE, width=max(1, lw // 2))
    # cartoon glare on the glass
    gl = Image.new("RGBA", panel.size, (0, 0, 0, 0))
    gd = ImageDraw.Draw(gl)
    gd.polygon([(sx0 + 4 * u, sy0 + 3 * u), (sx0 + 13 * u, sy0 + 3 * u), (sx0 + 4 * u, sy0 + 20 * u)],
               fill=(255, 255, 255, 120))
    gd.polygon([(sx0 + 15 * u, sy0 + 3 * u), (sx0 + 18 * u, sy0 + 3 * u), (sx0 + 4 * u, sy0 + 28 * u),
                (sx0 + 4 * u, sy0 + 23 * u)], fill=(255, 255, 255, 90))
    panel.alpha_composite(gl)
    panel = panel.rotate(-7, resample=Image.Resampling.BICUBIC, expand=True)

    im = Image.new("RGBA", (S, S), (0, 0, 0, 0))
    # soft floor shadow
    sh_im = Image.new("RGBA", (S, S), (0, 0, 0, 0))
    ImageDraw.Draw(sh_im).ellipse([22 * u, 88 * u, 82 * u, 97 * u], fill=(0, 0, 0, 60))
    im.alpha_composite(sh_im.filter(ImageFilter.GaussianBlur(1.8 * u)))
    im.alpha_composite(panel, ((S - panel.width) // 2, (S - panel.height) // 2 - int(1.5 * u)))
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
