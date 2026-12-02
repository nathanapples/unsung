"""Draw a year or three-month calendar sized for the panel (blocking: run in an executor)."""
from __future__ import annotations

import calendar
import datetime as dt
import io
import os
from dataclasses import dataclass, field

from PIL import Image, ImageChops, ImageDraw, ImageFont

from .const import PANEL_LONG, PANEL_SHORT

BLACK, WHITE = (0, 0, 0), (255, 255, 255)
# Drawn in the panel's six inks exactly, with no smoothed edges: any in-between colour makes
# the panel dither it into speckles, which is what made lines and text look fuzzy.
RED, BLUE, GREEN = (255, 0, 0), (0, 0, 255), (0, 255, 0)
# A warmer, golden yellow than the panel's own (which looks harsh); the panel mixes it.
YELLOW = (245, 200, 0)
# Not inks: after drawing, these become a fine checkerboard of two inks.
PURPLE, ORANGE = (128, 0, 128), (255, 128, 0)
_MIXES = {PURPLE: (RED, BLUE), ORANGE: (RED, YELLOW)}
# What each ink actually looks like on the panel, for the preview in Home Assistant.
LOOKS = {BLACK: (25, 25, 30), WHITE: (238, 236, 228), RED: (190, 40, 35), BLUE: (30, 70, 150),
         YELLOW: (225, 185, 30), GREEN: (40, 120, 70)}
# Styles a calendar (or the holidays) can be drawn in: colour, and filled or outlined bubble.
COLORS = {"blue": BLUE, "green": GREEN, "red": RED, "yellow": YELLOW, "black": BLACK,
          "purple": PURPLE, "orange": ORANGE}
STYLES = list(COLORS) + [f"{c}_outline" for c in COLORS]
# Default style per calendar, in the order the calendars are picked.
DEFAULT_STYLES = ["blue", "green", "red", "yellow", "black", "purple", "orange"]
CAL_COLORS = [COLORS[c] for c in DEFAULT_STYLES]


def style(name: str | None, fallback: str = "blue") -> tuple[tuple, bool]:
    """'green_outline' -> (green, True)."""
    name = name if name in STYLES else fallback
    base, _, outline = name.partition("_")
    return COLORS[base], bool(outline)
_FONT_DIR = os.path.join(os.path.dirname(__file__), "fonts")
_WEEKDAYS = ["Sun", "Mon", "Tue", "Wed", "Thu", "Fri", "Sat"]


@dataclass
class Item:
    text: str
    color: tuple = BLUE
    time: str | None = None  # "6p", "5:30p" for timed events
    outline: bool = False
    also: list = field(default_factory=list)  # (colour, outline) of other calendars it's on


@dataclass
class Band:
    start: dt.date
    end: dt.date  # inclusive
    label: str
    color: tuple = GREEN
    outline: bool = False
    order: int = 0  # which calendar it came from
    also: list = field(default_factory=list)  # (colour, outline) of other calendars it's on


@dataclass
class CalendarData:
    items: dict[dt.date, list[Item]] = field(default_factory=dict)
    bands: list[Band] = field(default_factory=list)
    holidays: dict[dt.date, str] = field(default_factory=dict)
    legend: list[tuple] = field(default_factory=list)  # (calendar name, colour[, outline])
    holiday_color: tuple = RED
    holiday_outline: bool = True
    dots: dict[dt.date, list[tuple]] = field(default_factory=dict)  # coloured dots beside the number
    weather: dict[dt.date, tuple[str, float | None, float | None]] = field(default_factory=dict)


_font_cache: dict[tuple[str, int], ImageFont.FreeTypeFont] = {}


def _font(weight: str, size: float):
    key = (weight, max(8, round(size)))
    if key not in _font_cache:
        try:
            _font_cache[key] = ImageFont.truetype(os.path.join(_FONT_DIR, f"FiraSans-{weight}.ttf"), key[1])
        except OSError:
            _font_cache[key] = ImageFont.load_default(key[1])
    return _font_cache[key]


def _fit(d: ImageDraw.ImageDraw, text: str, font, width: float) -> str:
    if d.textlength(text, font=font) <= width:
        return text
    while text and d.textlength(text + "…", font=font) > width:
        text = text[:-1]
    return text.rstrip() + "…"


def short_time(t: dt.time) -> str:
    h = t.hour % 12 or 12
    suffix = "a" if t.hour < 12 else "p"
    return f"{h}{suffix}" if t.minute == 0 else f"{h}:{t.minute:02d}{suffix}"


def _ink(color: tuple) -> tuple:
    """Text colour on a filled pill."""
    return BLACK if color == YELLOW else WHITE


def _pill(d, box, text, font, color, *, outline=False, pad=0.0, also=()) -> None:
    """A rounded bubble. Events on several calendars end in a slanted band of each other
    calendar's colour, cut from the same bubble shape so the edges line up exactly."""
    x0, y0, x1, y1 = (round(v) for v in box)
    h = y1 - y0
    r = h // 3
    line = max(2, round(h / 12))
    if outline:
        d.rounded_rectangle((x0, y0, x1, y1), radius=r, fill=WHITE, outline=color, width=line)
        ink = color
    else:
        d.rounded_rectangle((x0, y0, x1, y1), radius=r, fill=color)
        ink = _ink(color)
    end = x1
    if also:
        tab = round(min(h * 1.5, (x1 - x0) / (len(also) + 2)))
        slant = round(h * 0.35)
        w, hh = x1 - x0 + 1, h + 1
        shape = Image.new("L", (w, hh), 0)
        ImageDraw.Draw(shape).rounded_rectangle((0, 0, w - 1, hh - 1), radius=r, fill=255)
        for i, (c, _o) in enumerate(also):
            left = w - 1 - (len(also) - i) * tab  # leftmost colour first
            cut = Image.new("L", (w, hh), 0)
            ImageDraw.Draw(cut).polygon([(left + slant, 0), (w, 0), (w, hh), (left, hh)], fill=255)
            mask = ImageChops.multiply(shape, cut)
            d._image.paste(c, (x0, y0, x0 + w, y0 + hh), mask)
        end = x1 - len(also) * tab
    if text:
        d.text((x0 + pad, (y0 + y1) / 2), _fit(d, text, font, end - x0 - pad - (0 if end < x1 else pad)),
               font=font, fill=ink, anchor="lm")


def render(
    data: CalendarData,
    *,
    first_month: dt.date,
    months: int,
    today: dt.date,
    portrait: bool,
    show_times: bool,
) -> bytes:
    W, H = (PANEL_SHORT, PANEL_LONG) if portrait else (PANEL_LONG, PANEL_SHORT)
    if months == 12:
        cols, rows = (2, 6) if portrait else (4, 3)
    else:
        cols, rows = (1, 3) if portrait else (3, 1)
    im = Image.new("RGB", (W, H), WHITE)
    d = _SolidDraw(im)

    M, gx, gy = 28, 28, 14 if months == 12 else 24
    bw = (W - 2 * M - (cols - 1) * gx) / cols
    s = min(bw / 7 / 97, 2.1)  # scale relative to the tuned year cell (~97 px wide)

    # Legend across the top: one pill per calendar, plus holidays.
    top = M
    legend = [(e[0], e[1], e[2] if len(e) > 2 else False) for e in data.legend]
    if data.holidays and legend:
        legend.append(("Holidays", data.holiday_color, data.holiday_outline))
    if legend:
        f_leg = _font("Medium", 20 * min(s, 1.3))
        lh = round(34 * min(s, 1.3))
        widths = [d.textlength(name, font=f_leg) + lh + 6 for name, _c, _o in legend]
        lx = (W - sum(widths) - 12 * (len(widths) - 1)) / 2
        for (name, color, outline), w in zip(legend, widths):
            if outline == "dot":  # a dot calendar: a dot and its name
                r = lh * 0.22
                d.ellipse([lx + lh * 0.3 - r, top + lh / 2 - r, lx + lh * 0.3 + r, top + lh / 2 + r], fill=color)
                d.text((lx + lh * 0.6, top + lh / 2), name, font=f_leg, fill=BLACK, anchor="lm")
            else:
                _pill(d, (lx, top, lx + w, top + lh), name, f_leg, color, outline=outline, pad=lh / 2)
            lx += w + 12
        top += lh + 18 * min(s, 1.3)
    ym = []
    y, m = first_month.year, first_month.month
    for _ in range(months):
        ym.append((y, m))
        y, m = (y + 1, 1) if m == 12 else (y, m + 1)
    # Busier rows of months get more of the page.
    avail = H - top - M - (rows - 1) * gy
    need = [max(_month(d, 0, 0, bw, 0, *ym[i], data, today, s, show_times, measure=True)
                for i in range(r * cols, min((r + 1) * cols, months))) for r in range(rows)]
    if sum(need) <= avail:
        row_h = [n + (avail - sum(need)) / rows for n in need]
    else:
        row_h = [n * avail / sum(need) for n in need]
    for i, (y, m) in enumerate(ym):
        r, c = divmod(i, cols)
        _month(d, M + c * (bw + gx), top + sum(row_h[:r]) + r * gy, bw, row_h[r], y, m, data, today, s, show_times)

    out = io.BytesIO()
    _mix(im).save(out, format="PNG", optimize=True)
    return out.getvalue()


def _weather(d, right: float, cy: float, h: float, left_limit: float, forecast) -> None:
    """A tiny icon and the high temperature, ending at `right`."""
    condition, high, _low = forecast
    f = _font("Bold", h * 0.42)
    temp = f"{round(high)}°" if isinstance(high, (int, float)) else ""
    tw = d.textlength(temp, font=f) if temp else 0
    size = h * 0.55
    x = right - tw - h * 0.08
    if temp and x > left_limit:
        d.text((right - h * 0.08, cy), temp, font=f, fill=BLACK, anchor="rm")
    else:
        x = right
    ix = x - size * 0.7
    if ix - size / 2 < left_limit:
        return
    _icon(d, ix, cy, size, condition)


def _icon(d, cx: float, cy: float, size: float, condition: str) -> None:
    r = size / 2
    lw = max(1, round(size / 9))

    def sun(x, y, rr):
        d.ellipse([x - rr, y - rr, x + rr, y + rr], fill=YELLOW, outline=BLACK, width=max(1, lw - 1))

    def cloud(x, y, rr, fill=WHITE):
        d.ellipse([x - rr, y - rr * 0.35, x + rr * 0.2, y + rr * 0.55], fill=fill, outline=BLACK, width=lw)
        d.ellipse([x - rr * 0.45, y - rr * 0.8, x + rr * 0.55, y + rr * 0.3], fill=fill, outline=BLACK, width=lw)
        d.ellipse([x - rr * 0.1, y - rr * 0.3, x + rr, y + rr * 0.55], fill=fill, outline=BLACK, width=lw)
        d.rectangle([x - rr * 0.55, y + rr * 0.05, x + rr * 0.55, y + rr * 0.5], fill=fill)
        d.line([x - rr * 0.6, y + rr * 0.55, x + rr * 0.6, y + rr * 0.55], fill=BLACK, width=lw)

    c = condition or ""
    if c in ("sunny", "clear-night", "exceptional"):
        sun(cx, cy, r * 0.75)
    elif c == "partlycloudy":
        sun(cx + r * 0.3, cy - r * 0.3, r * 0.5)
        cloud(cx - r * 0.1, cy + r * 0.15, r * 0.8)
    elif c in ("rainy", "pouring", "lightning-rainy"):
        cloud(cx, cy - r * 0.25, r * 0.85)
        for k in (-0.4, 0, 0.4):
            d.line([cx + r * k, cy + r * 0.45, cx + r * (k - 0.15), cy + r * 0.95], fill=BLUE, width=lw + 1)
    elif c in ("snowy", "snowy-rainy", "hail"):
        cloud(cx, cy - r * 0.25, r * 0.85)
        for k in (-0.45, 0, 0.45):
            d.ellipse([cx + r * k - lw, cy + r * 0.7 - lw, cx + r * k + lw, cy + r * 0.7 + lw], fill=BLUE)
    elif c == "lightning":
        cloud(cx, cy - r * 0.25, r * 0.85)
        d.polygon([(cx, cy + r * 0.3), (cx - r * 0.3, cy + r * 0.75), (cx, cy + r * 0.7), (cx - r * 0.15, cy + r)],
                  fill=YELLOW, outline=BLACK)
    elif c in ("fog", "windy", "windy-variant"):
        for k in (-0.45, 0, 0.45):
            d.line([cx - r, cy + r * k, cx + r * (0.6 if k else 1), cy + r * k], fill=BLACK, width=lw)
    else:  # cloudy and anything unknown
        cloud(cx, cy, r)


class _SolidDraw(ImageDraw.ImageDraw):
    """Text in solid ink: drawn smooth at 4x size, shrunk, then cut at half coverage.

    The panel can't show the soft grey edges of normal text (it dithers them into specks),
    and plain 1-bit text looks blocky. This keeps the letters' true shapes in solid colour.
    """

    SCALE = 4

    def text(self, xy, text, fill=None, font=None, anchor=None, **kwargs):  # noqa: D102
        if not text:
            return
        big = _font_like(font, self.SCALE)
        left, top, right, bottom = ImageDraw.Draw(Image.new("L", (1, 1))).textbbox(
            (0, 0), text, font=big, anchor=anchor
        )
        w, h = right - left + 2 * self.SCALE, bottom - top + 2 * self.SCALE
        mask = Image.new("L", (w, h), 0)
        ImageDraw.Draw(mask).text((self.SCALE - left, self.SCALE - top), text, font=big, fill=255, anchor=anchor)
        small = mask.resize((max(1, w // self.SCALE), max(1, h // self.SCALE)), Image.Resampling.BOX)
        solid = small.point(lambda v: 255 if v >= 112 else 0)
        x = round(xy[0] + (left - self.SCALE) / self.SCALE)
        y = round(xy[1] + (top - self.SCALE) / self.SCALE)
        self._image.paste(fill, (x, y, x + solid.width, y + solid.height), solid)


def _font_like(font, scale: int):
    """The same font at `scale` times the size."""
    for (weight, size), f in list(_font_cache.items()):
        if f is font:
            return _font(weight, size * scale)
    return font


def _mix(im: Image.Image) -> Image.Image:
    """Turn the purple/orange placeholders into a fine checkerboard of two inks."""
    import numpy as np

    a = np.asarray(im).copy()
    yy, xx = np.indices(a.shape[:2])
    checker = (yy + xx) % 2 == 0
    for placeholder, (c1, c2) in _MIXES.items():
        mask = np.all(a == placeholder, axis=-1)
        if mask.any():
            a[mask & checker] = c1
            a[mask & ~checker] = c2
    return Image.fromarray(a)


def preview(png: bytes) -> bytes:
    """The page as it looks on the panel: its inks are duller than screen colours."""
    import numpy as np

    a = np.asarray(Image.open(io.BytesIO(png)).convert("RGB")).copy()
    out = a.copy()
    for ink, look in LOOKS.items():
        out[np.all(a == ink, axis=-1)] = look
    buf = io.BytesIO()
    Image.fromarray(out).save(buf, format="PNG", optimize=True)
    return buf.getvalue()


def _lanes(week: list[dt.date], month: int, bands: list[Band], first: list[Band] = ()) -> list[tuple[int, int, int, Band]]:
    """Multi-day bands in this week as (lane, first column, last column, band), stacked like
    a phone calendar: `first` (the holidays) on top, then longer and earlier bands."""
    segs = []
    for rank, group in enumerate((first, bands)):
        for band in group:
            cols = [i for i, day in enumerate(week) if day.month == month and band.start <= day <= band.end]
            if cols:
                segs.append((rank, cols[0], cols[-1], band))
    segs.sort(key=lambda t: (t[0], t[1], -(t[2] - t[1]), t[3].label))
    segs = [(a, b, band) for _r, a, b, band in segs]
    lanes: list[set[int]] = []  # columns taken in each lane
    out = []
    for a, b, band in segs:
        cols = set(range(a, b + 1))
        for li, taken in enumerate(lanes):
            if not taken & cols:
                taken |= cols
                break
        else:
            lanes.append(cols)
            li = len(lanes) - 1
        out.append((li, a, b, band))
    return out


def _month(d, x0, y0, bw, bh, year, month, data, today, s, show_times, measure=False) -> float | None:
    cw = bw / 7
    f_month, f_wd = _font("ExtraBold", (34 if s < 1.2 else 26) * s), _font("Bold", (17 if s < 1.2 else 11) * s)
    ev = max(11.0, min(cw * 0.086, 17.0))  # one line per event, small enough to fit most names
    ph = round(ev * 1.4)  # pill height
    row = ph + max(2, round(ev * 0.15))
    # Day numbers just taller than the bubble text, in a row the height of a bubble.
    f_num, f_ev = _font("Bold", ph * 1.05), _font("Medium", ev)
    pad = max(3.0, ev * 0.35)
    title = calendar.month_name[month] + (f" {year}" if month == 1 or s > 1.2 else "")
    if not measure:
        d.text((x0 + 2, y0 - (6 if s < 1.2 else 4) * s), title, font=f_month, fill=BLACK)
        for i, wd in enumerate(_WEEKDAYS):
            d.text((x0 + i * cw + cw / 2, y0 + (43 if s < 1.2 else 34) * s), wd, font=f_wd, anchor="mm",
                   fill=BLACK)
    gtop = y0 + (54 if s < 1.2 else 41) * s
    numh = row + max(2, round(ev * 0.2))
    weeks = calendar.Calendar(firstweekday=6).monthdatescalendar(year, month)

    def entries(day) -> list[tuple]:
        return [((f"{it.time} " if show_times and it.time else "") + it.text, it.color, it.outline, it.also)
                      for it in data.items.get(day, [])]

    holidays = [Band(day, day, name, data.holiday_color, data.holiday_outline)
                for day, name in sorted(data.holidays.items())]
    plans = []
    for week in weeks:
        segs = _lanes(week, month, data.bands, holidays)
        used = [0] * 7  # band lanes in use on each day
        for li, a, b, _band in segs:
            for c in range(a, b + 1):
                used[c] = max(used[c], li + 1)
        need = max((used[i] + len(entries(day)) for i, day in enumerate(week) if day.month == month), default=0)
        plans.append((segs, used, need))

    # Size each week by what it holds, so busy weeks get room and quiet ones shrink.
    base = [numh + n * row + 4 for _s, _u, n in plans]
    if measure:
        return gtop - y0 + sum(base) + 2
    avail = y0 + bh - gtop
    if sum(base) <= avail:
        spare = (avail - sum(base)) / len(weeks)
        heights = [b + spare for b in base]
    else:
        floor = numh + 4
        flex = [max(b - floor, 0) for b in base]
        room = max(avail - floor * len(weeks), 0)
        k = room / sum(flex) if sum(flex) else 0
        heights = [floor + f * k for f in flex]

    line_w = max(2, round(s))
    # Whole-pixel grid so every line is straight and the same thickness.
    xs = [round(x0 + i * cw) for i in range(8)]
    ys = [round(gtop + sum(heights[:i])) for i in range(len(weeks) + 1)]
    for y in ys:
        d.rectangle([xs[0], y, xs[7] + line_w - 1, y + line_w - 1], fill=BLACK)
    for x in xs:
        d.rectangle([x, ys[0], x + line_w - 1, ys[-1] + line_w - 1], fill=BLACK)
    for wi, (week, (segs, used, _need)) in enumerate(zip(weeks, plans)):
        cy, rh = ys[wi], ys[wi + 1] - ys[wi]
        slots = max(int((rh - numh - 2 + (row - ph)) // row), 0)
        ry = cy + line_w + numh
        # Multi-day bands, one pill per run in this week, in their lane.
        for li, a, b, band in segs:
            if li >= slots:
                continue
            box = (xs[a] + line_w + 2, ry + li * row, xs[b + 1] - 3, ry + li * row + ph)
            _pill(d, box, band.label, f_ev, band.color, outline=band.outline, pad=pad, also=band.also)
        for di, day in enumerate(week):
            if day.month != month:
                continue
            cx, cwi = xs[di] + line_w, xs[di + 1] - xs[di] - line_w
            num_xy = (round(cx + cwi / 2), round(cy + line_w + numh / 2))
            half = d.textlength(str(day.day), font=f_num) / 2 + numh * 0.18
            if day == today:
                r = ph / 2 + 1
                rx = max(r, half - numh * 0.1)
                d.rounded_rectangle([num_xy[0] - rx, num_xy[1] - r, num_xy[0] + rx, num_xy[1] + r], radius=r, fill=BLUE)
                d.text(num_xy, str(day.day), font=f_num, anchor="mm", fill=WHITE)
                half = rx + numh * 0.15
            else:
                d.text(num_xy, str(day.day), font=f_num, anchor="mm", fill=BLACK)
            # Dots for the dot calendars, right of the number.
            rdot = numh * 0.17
            for k, color in enumerate(data.dots.get(day, [])[:4]):
                dx = num_xy[0] + half + rdot + k * rdot * 2.6
                if dx + rdot < cx + cwi - 2:
                    d.ellipse([dx - rdot, num_xy[1] - rdot, dx + rdot, num_xy[1] + rdot], fill=color)
            # The next 7 days' weather, small, left of the number.
            if day in data.weather:
                _weather(d, num_xy[0] - half, num_xy[1], numh, cx + 3, data.weather[day])
            items = entries(day)
            # Events go under the lowest band lane in use on this day.
            hidden_bands = sum(1 for li, a, b, _ in segs if a <= di <= b and li >= slots)
            free = slots - min(used[di], slots)
            if not items and not hidden_bands:
                continue
            total = len(items) + hidden_bands
            show = items if total <= free else items[: max(free - 1, 0)]
            yy = ry + min(used[di], slots) * row
            for text, color, outline, also in show:
                _pill(d, (cx + 2, yy, cx + cwi - 3, yy + ph), text, f_ev, color, outline=outline, pad=pad, also=also)
                yy += row
            more = total - len(show)
            if more and free > 0:
                d.text((cx + pad + 3, yy + ph / 2), f"+{more} more", font=_font("Bold", ev), fill=BLUE, anchor="lm")
            elif more:
                d.text((cx + cwi - 4, cy + line_w + 2), f"+{more}", font=_font("Bold", ev), fill=BLUE, anchor="ra")
    return None
