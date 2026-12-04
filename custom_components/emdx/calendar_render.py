"""Draw a year or three-month calendar sized for the panel (blocking: run in an executor)."""
from __future__ import annotations

import calendar
import contextvars
import datetime as dt
import io
import os
from dataclasses import dataclass, field

from PIL import Image, ImageChops, ImageDraw, ImageFont

from .const import PANEL_LONG, PANEL_SHORT

BLACK, WHITE = (0, 0, 0), (255, 255, 255)
# Lines and fills use the panel's inks exactly so they come out solid; text is drawn
# normally (smooth edges), which reads best on the panel.
RED, BLUE, GREEN = (255, 0, 0), (0, 0, 255), (0, 255, 0)
# A warmer, golden yellow than the panel's own (which looks harsh); the panel mixes it.
YELLOW = (255, 220, 0)
# Not inks: after drawing, these become a fine checkerboard of two inks.
PURPLE, ORANGE = (128, 0, 128), (255, 128, 0)
_MIXES = {PURPLE: (RED, BLUE), ORANGE: (RED, YELLOW)}
# The panel's six inks as it takes them, and how each one looks on a real panel (measured
# from a photo of an EM32DX in room light, scaled so its paper reads as warm white).
INKS = [BLACK, WHITE, (255, 255, 0), RED, BLUE, GREEN]
LOOKS = {BLACK: (40, 40, 42), WHITE: (234, 233, 226), (255, 255, 0): (240, 214, 120), RED: (125, 55, 62),
         BLUE: (52, 72, 132), GREEN: (58, 80, 78)}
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
    task: bool = False  # a to-do with this due date: drawn with a tick box


@dataclass
class Band:
    start: dt.date
    end: dt.date  # inclusive
    label: str
    color: tuple = GREEN
    outline: bool = False
    order: int = 0  # which calendar it came from
    also: list = field(default_factory=list)  # (colour, outline) of other calendars it's on
    task: bool = False  # a to-do with this due date: drawn with a tick box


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
    # Single-day events may sit on a multi-day bar on days where the bar shows no title.
    overlap: bool = False
    tasks: list[tuple[str, str]] = field(default_factory=list)  # (list name, item, due)
    task_lists: list[str] = field(default_factory=list)  # list names, in order, even if empty
    tasks_layout: str = "bottom"  # "bottom" strip, or "panel" in place of the last month


# Text is drawn solid (no grey edges), which these hinted fonts keep crisp on e-paper.
FONTS = {  # setting -> (event text, numbers and titles)
    "ubuntu_bold": ("Ubuntu-Bold", "Ubuntu-Bold"),
    "ubuntu": ("Ubuntu-Regular", "Ubuntu-Bold"),
    "dejavu_bold": ("DejaVuSans-Bold", "DejaVuSans-Bold"),
}
DEFAULT_FONT = "ubuntu_bold"
DEFAULT_TEXT_SIZE = 17  # event text in the three-month view, in pixels
DEFAULT_LETTER_SPACING = 0.0
# (font, text size, letter spacing) for the page being drawn. render() sets it.
_style: contextvars.ContextVar = contextvars.ContextVar(
    "emdx_style", default=(DEFAULT_FONT, DEFAULT_TEXT_SIZE, DEFAULT_LETTER_SPACING)
)
DEFAULT_YELLOW_TEXT = "black"
_yellow_text: contextvars.ContextVar = contextvars.ContextVar("emdx_yellow_text", default=DEFAULT_YELLOW_TEXT)
_font_cache: dict[tuple[str, int], ImageFont.FreeTypeFont] = {}


def _font(weight: str, size: float):
    family = FONTS.get(_style.get()[0], FONTS[DEFAULT_FONT])
    name = family[0] if weight in ("Medium", "Regular") else family[1]
    key = (name, max(8, round(size)))
    if key not in _font_cache:
        try:
            _font_cache[key] = ImageFont.truetype(os.path.join(_FONT_DIR, f"{name}.ttf"), key[1])
        except OSError:
            _font_cache[key] = ImageFont.load_default(key[1])
    return _font_cache[key]


_ink_cache: dict[tuple[int, str], tuple[int, int]] = {}


def _ink_edges(font, ch: str) -> tuple[int, int]:
    """Left and right edge of a letter's solid ink, from where it is drawn. (font.getbbox
    reports the letter's full advance, not its ink, so the letter is drawn to find out.)"""
    key = (id(font), ch)
    if key not in _ink_cache:
        size = int(font.size * 3)
        im = Image.new("1", (size, size), 0)
        dr = ImageDraw.Draw(im)
        dr.fontmode = "1"
        dr.text((size // 3, size // 3), ch, fill=1, font=font, anchor="ls")
        box = im.getbbox()
        _ink_cache[key] = (box[0] - size // 3, box[2] - size // 3) if box else (0, 0)
    return _ink_cache[key]


def _ev(cell_w: float) -> float:
    """Event text size for a day cell this wide: the chosen size in the three-month view,
    scaled down to fit the narrower year view."""
    size = _style.get()[1]
    k = size / DEFAULT_TEXT_SIZE
    return max(11.0 * k, min(cell_w * 0.086 * k, float(size)))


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
    if color == YELLOW:
        return WHITE if _yellow_text.get() == "white" else BLACK
    return WHITE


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
            d._image.paste(d.look(c), (x0, y0, x0 + w, y0 + hh), mask)
        end = x1 - len(also) * tab
    if text:
        d.text((x0 + pad, (y0 + y1) / 2), _fit(d, text, font, end - x0 - pad - (0 if end < x1 else pad)),
               font=font, fill=ink, anchor="lm")


def _pill_text(d, box, end, text, font, color, outline, pad) -> None:
    x0, y0, _x1, y1 = (round(v) for v in box)
    ink = color if outline else _ink(color)
    d.text((x0 + pad, (y0 + y1) / 2), _fit(d, text, font, end - x0 - 2 * pad), font=font, fill=ink, anchor="lm")


def render(
    data: CalendarData,
    *,
    first_month: dt.date,
    months: int,
    today: dt.date,
    portrait: bool,
    show_times: bool,
    preview: bool = False,
    font: str = DEFAULT_FONT,
    text_size: int = DEFAULT_TEXT_SIZE,
    letter_spacing: float = DEFAULT_LETTER_SPACING,
    yellow_text: str = DEFAULT_YELLOW_TEXT,
) -> bytes:
    token = _style.set((font, int(text_size), float(letter_spacing)))
    ytoken = _yellow_text.set(yellow_text)
    try:
        return _render(data, first_month=first_month, months=months, today=today,
                       portrait=portrait, show_times=show_times, preview=preview)
    finally:
        _yellow_text.reset(ytoken)
        _style.reset(token)


def _render(data, *, first_month, months, today, portrait, show_times, preview) -> bytes:
    """The page for the panel, or (preview=True) the same page drawn in the colours the inks
    really have on the panel, for the Preview in Home Assistant."""
    W, H = (PANEL_SHORT, PANEL_LONG) if portrait else (PANEL_LONG, PANEL_SHORT)
    if months == 12:
        cols, rows = (2, 6) if portrait else (4, 3)
    else:
        cols, rows = (1, 3) if portrait else (3, 1)
    looks = LOOKS if preview else {}
    im = Image.new("RGB", (W, H), looks.get(WHITE, WHITE))
    d = _LookDraw(im, looks)

    # The panel's own white frame is the border, so the page runs almost to the edge.
    M, MT, gx, gy = 12, 28, 28, 14 if months == 12 else 24  # sides and bottom, top
    bw = (W - 2 * M - (cols - 1) * gx) / cols
    s = min(bw / 7 / 97, 2.1)  # scale relative to the tuned year cell (~97 px wide)

    # Legend across the top: one pill per calendar, plus holidays.
    top = MT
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
    bottom = H - M
    if data.tasks and data.tasks_layout == "panel" and months > 1:
        # The task list takes the last month's place.
        ym, months = ym[:-1], months - 1
        rows = max(1, rows - 1) if cols == 1 else rows
        panel_h = (H - top - M) / (rows + 1) * 0.8
        bottom -= panel_h + gy
        _tasks(d, M, bottom + gy, W - 2 * M, panel_h, data.tasks, s, big=True)
    elif data.tasks or data.task_lists:
        strip_h = _tasks(d, 0, 0, W - 2 * M, 0, data.tasks, s, measure=True, names=data.task_lists)
        bottom -= strip_h + gy
        _tasks(d, M, bottom + gy, W - 2 * M, strip_h, data.tasks, s, names=data.task_lists)
    # Busier rows of months get more of the page.
    avail = bottom - top - (rows - 1) * gy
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
    _mix(im, looks).save(out, format="PNG", optimize=True)
    return out.getvalue()


def _task_pill(d, box, text, font, color, outline, pad) -> None:
    """A dated to-do on its day: an outlined bubble with a tick box in front."""
    x0, y0, x1, y1 = (round(v) for v in box)
    h = y1 - y0
    _pill(d, box, "", font, color, outline=True, pad=pad)
    b = round(h * 0.55)
    bx, by = x0 + round(pad * 0.8), y0 + (h - b) // 2
    d.rectangle([bx, by, bx + b, by + b], outline=color, width=max(2, h // 12))
    tx = bx + b + round(pad * 0.6)
    d.text((tx, (y0 + y1) / 2), _fit(d, text, font, x1 - tx - pad), font=font, fill=color, anchor="lm")


def _tasks(d, x0, y0, w, h, tasks, s, measure=False, big=False, names=()):
    """A to-do box: each list in its own column, heading on top, items down the column."""
    ev = _ev(w / 7)  # same size as the calendar's event text
    f_head, f_item, f_due = _font("Bold", ev * 1.15), _font("Medium", ev), _font("Bold", ev)
    line = round(ev * 1.55)
    groups: dict[str, list[tuple[str, str]]] = {n: [] for n in names}
    for t in tasks:
        groups.setdefault(t[0], []).append((t[1], t[2] if len(t) > 2 else ""))
    # Each list: up to six items down a column, then the next of three columns. The box is
    # only as tall as the longest list needs, so it shrinks when there's little to do.
    per_list = 3
    longest = max((len(v) for v in groups.values()), default=0)
    down = max(1, min(6, longest))
    need = (1 + down) * line + 20
    if measure:
        return need
    lw = max(2, round(s))
    d.rectangle([round(x0), round(y0), round(x0 + w), round(y0 + max(h, need))], outline=BLACK, width=lw)
    colw = (w - 24) / max(len(groups), 2)
    box = round(line * 0.5)
    for c, (name, items) in enumerate(groups.items()):
        cx = x0 + 14 + c * colw
        if c:  # a line between lists
            d.rectangle([round(cx - 12), round(y0 + 10), round(cx - 12) + lw - 1, round(y0 + max(h, need) - 10)], fill=BLACK)
        d.text((cx, y0 + 10 + line / 2), name, font=f_head, fill=BLACK, anchor="lm")
        rows_n = down
        items = items[: per_list * down]
        if not items:
            d.text((cx, y0 + 10 + line * 1.5), "All done", font=f_item, fill=BLACK, anchor="lm")
        # Columns only as needed, so a short list gets the full width (no cut-off names).
        sub = (colw - 12) / max(1, min(per_list, -(-len(items) // down)))
        for i, (item, due) in enumerate(items):
            sc, r = divmod(i, rows_n)
            ix = cx + sc * sub
            by = y0 + 10 + (r + 1) * line + line / 2
            d.rectangle([round(ix), round(by - box / 2), round(ix + box), round(by + box / 2)], outline=BLACK, width=lw)
            dw = d.textlength(due, font=f_due) + 8 if due else 0
            d.text((ix + box + 8, by), _fit(d, item, f_item, sub - box - 22 - dw), font=f_item, fill=BLACK, anchor="lm")
            if due:
                d.text((ix + sub - 12, by), due, font=f_due, fill=BLACK, anchor="rm")
    return need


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


class _LookDraw(ImageDraw.ImageDraw):
    """Draws solid text (with the chosen letter spacing) and, for the preview, swaps each ink
    for how it really looks on the panel."""

    def __init__(self, im: Image.Image, looks: dict) -> None:
        super().__init__(im)
        self.looks = looks
        self.fontmode = "1"  # solid text

    def look(self, c):
        return self.looks.get(c, c) if isinstance(c, tuple) else c

    def _swap(self, kwargs: dict) -> dict:
        for key in ("fill", "outline"):
            if key in kwargs:
                kwargs[key] = self.look(kwargs[key])
        return kwargs

    def _letters(self, text, font) -> tuple[list[int], float]:
        """Where each letter goes (whole pixels from the start) with the chosen letter spacing,
        and the total width. Tightening never brings two letters closer than one pixel of white,
        so only the letters with room to spare move in; spaces between words stay full. Half steps add up: -0.5 takes a pixel
        out of every other gap."""
        sp = _style.get()[2]
        xs: list[int] = []
        extra = 0.0
        prev_right = None
        for i, ch in enumerate(text):
            base = ImageDraw.ImageDraw.textlength(self, text[:i], font)
            # Word gaps stay as they are, so words don't run together.
            pos = base + extra + (sp if i and not ch.isspace() and not text[i - 1].isspace() else 0)
            left, right = _ink_edges(font, ch)
            if sp < 0 and prev_right is not None and not ch.isspace():
                # Leave at least one white pixel after the previous letter (but never push
                # a letter further right than it would sit with no spacing at all).
                pos = max(pos, min(base + extra, prev_right + 1 - left))
            extra = pos - base
            x = round(pos)
            xs.append(x)
            prev_right = None if ch.isspace() else x + right
        return xs, ImageDraw.ImageDraw.textlength(self, text, font) + extra

    def textlength(self, text, font=None, *args, **kwargs):
        if not _style.get()[2] or len(text) < 2:
            return super().textlength(text, font, *args, **kwargs)
        return self._letters(text, font)[1]

    def text(self, xy, text, fill=None, font=None, anchor=None, *args, **kwargs):
        if not _style.get()[2] or len(text) < 2:
            return super().text(xy, text, self.look(fill), font, anchor, *args, **kwargs)
        anchor = anchor or "la"
        xs, width = self._letters(text, font)
        x0 = round(xy[0] - {"l": 0, "m": 0.5, "r": 1}[anchor[0]] * width)
        for ch, x in zip(text, xs):
            super().text((x0 + x, xy[1]), ch, self.look(fill), font, "l" + anchor[1], **kwargs)
        return None

    def rectangle(self, xy, fill=None, outline=None, width=1):
        return super().rectangle(xy, self.look(fill), self.look(outline), width)

    def rounded_rectangle(self, xy, radius=0, fill=None, outline=None, width=1, **kwargs):
        return super().rounded_rectangle(xy, radius, self.look(fill), self.look(outline), width, **kwargs)

    def ellipse(self, xy, fill=None, outline=None, width=1):
        return super().ellipse(xy, self.look(fill), self.look(outline), width)

    def line(self, xy, fill=None, width=0, joint=None):
        return super().line(xy, self.look(fill), width, joint)

    def polygon(self, xy, fill=None, outline=None, width=1):
        return super().polygon(xy, self.look(fill), self.look(outline), width)


def _mix(im: Image.Image, looks: dict | None = None) -> Image.Image:
    """Turn the purple/orange placeholders into a fine checkerboard of two inks."""
    import numpy as np

    a = np.asarray(im).copy()
    yy, xx = np.indices(a.shape[:2])
    checker = (yy + xx) % 2 == 0
    for placeholder, (c1, c2) in _MIXES.items():
        mask = np.all(a == placeholder, axis=-1)
        if mask.any():
            a[mask & checker] = (looks or {}).get(c1, c1)
            a[mask & ~checker] = (looks or {}).get(c2, c2)
    return Image.fromarray(a)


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
    ev = _ev(cw)  # one line per event, small enough to fit most names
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
        return [((f"{it.time} " if show_times and it.time else "") + it.text, it.color, it.outline,
                 (it.also, it.task)) for it in data.items.get(day, [])]

    holidays = [Band(day, day, name, data.holiday_color, data.holiday_outline)
                for day, name in sorted(data.holidays.items())]
    plans = []
    for week in weeks:
        segs = _lanes(week, month, data.bands, holidays)
        used = [0] * 7  # band lanes in use on each day
        for li, a, b, _band in segs:
            for c in range(a, b + 1):
                used[c] = max(used[c], li + 1)
        # Which lane each day's events go in.
        place: list[list[int]] = []
        for i, day in enumerate(week):
            n = len(entries(day)) if day.month == month else 0
            if data.overlap:
                blocked = {li for li, a, b, _ in segs if a == i}  # the bar's title is here
                lanes, k = [], 0
                while len(lanes) < n:
                    if k not in blocked:
                        lanes.append(k)
                    k += 1
            else:
                lanes = list(range(used[i], used[i] + n))
            place.append(lanes)
        need = max((max([used[i]] + [k + 1 for k in place[i]]) for i, day in enumerate(week)
                    if day.month == month), default=0)
        plans.append((segs, used, need, place))

    # Size each week by what it holds, so busy weeks get room and quiet ones shrink.
    base = [numh + p[2] * row + 4 for p in plans]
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
    for wi, (week, (segs, used, _need, place)) in enumerate(zip(weeks, plans)):
        cy, rh = ys[wi], ys[wi + 1] - ys[wi]
        slots = max(int((rh - numh - 2 + (row - ph)) // row), 0)
        ry = cy + line_w + numh
        # Multi-day bands, one pill per run in this week, in their lane.
        for li, a, b, band in segs:
            if li >= slots:
                continue
            box = (xs[a] + line_w + 2, ry + li * row, xs[b + 1] - 3, ry + li * row + ph)
            # The title may only run over days where nothing sits on the bar.
            covered = [c for c in range(a + 1, b + 1) if li in place[c][: max(slots, 0)]]
            title_end = xs[min(covered)] - 3 if covered else box[2]
            _pill(d, box, "", f_ev, band.color, outline=band.outline, pad=pad, also=band.also)
            if band.label:
                _pill_text(d, box, title_end, band.label, f_ev, band.color, band.outline, pad)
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
            hidden_bands = sum(1 for li, a, b, _ in segs if a <= di <= b and li >= slots)
            if not items and not hidden_bands:
                continue
            lanes = place[di]
            fits = [k for k in lanes if k < slots]
            total = len(items) + hidden_bands
            if len(fits) < len(items) or hidden_bands:
                fits = fits[: max(len(fits) - 1, 0)]  # keep the last row for "+N more"
            show = items[: len(fits)]
            on_bar = {li for li, a, b, _ in segs if a < di <= b}
            for (text, color, outline, also), k in zip(show, fits):
                y = ry + k * row
                if k in on_bar:  # sits on a bar: a white edge keeps it apart
                    d.rounded_rectangle((cx, y - 2, cx + cwi - 1, y + ph + 2), radius=ph // 3, fill=WHITE)
                also, task = also
                box = (cx + 2, y, cx + cwi - 3, y + ph)
                if task:
                    _task_pill(d, box, text, f_ev, color, outline, pad)
                else:
                    _pill(d, box, text, f_ev, color, outline=outline, pad=pad, also=also)
            more = total - len(show)
            yy = ry + (max(fits) + 1 if fits else min(used[di], slots)) * row
            free = slots - (max(fits) + 1 if fits else min(used[di], slots))
            if more and free > 0:
                d.text((cx + pad + 3, yy + ph / 2), f"+{more} more", font=_font("Bold", ev), fill=BLUE, anchor="lm")
            elif more:
                d.text((cx + cwi - 4, cy + line_w + 2), f"+{more}", font=_font("Bold", ev), fill=BLUE, anchor="ra")
    return None
