"""Draw a year or three-month calendar sized for the panel (blocking: run in an executor)."""
from __future__ import annotations

import calendar
import datetime as dt
import io
import os
from dataclasses import dataclass, field

from PIL import Image, ImageDraw, ImageFont

from .const import PANEL_LONG, PANEL_SHORT

BLACK, WHITE = (0, 0, 0), (255, 255, 255)
RED, BLUE, YELLOW, GREEN = (205, 30, 30), (0, 72, 170), (245, 200, 0), (0, 125, 60)
PURPLE, ORANGE = (110, 40, 150), (235, 110, 0)  # not inks: the panel mixes these from its inks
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
    """A rounded bubble. Events on several calendars get a slanted end in each other colour."""
    x0, y0, x1, y1 = box
    h = y1 - y0
    r = h / 3
    line = max(2, round(h / 12))
    if outline:
        d.rounded_rectangle(box, radius=r, fill=WHITE, outline=color, width=line)
        ink = color
    else:
        d.rounded_rectangle(box, radius=r, fill=color)
        ink = _ink(color)
    end = x1
    if also:
        tab = min(h * 1.5, (x1 - x0) / (len(also) + 2))
        for i, (c, _o) in enumerate(reversed(also)):
            right = x1 - i * tab
            left = right - tab
            # slanted left edge like a tag; the last one keeps the bubble's rounded end
            if i == 0:
                d.rounded_rectangle((left, y0, x1, y1), radius=r, fill=c)
                d.rectangle((left, y0, left + r, y1), fill=c)
            else:
                d.rectangle((left, y0, right, y1), fill=c)
            d.polygon([(left, y0), (left + h * 0.35, y0), (left, y1)], fill=color if not outline else WHITE)
            if outline:
                d.line([(left, y0 + line / 2), (left + h * 0.35, y0 + line / 2)], fill=color, width=line)
                d.line([(left, y1 - line / 2), (left + 1, y1 - line / 2)], fill=color, width=line)
        end = x1 - len(also) * tab
    if text:
        d.text((x0 + pad, (y0 + y1) / 2), _fit(d, text, font, end - x0 - 2 * pad + pad / 2), font=font,
               fill=ink, anchor="lm")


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
    d = ImageDraw.Draw(im)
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
        lh = 34 * min(s, 1.3)
        widths = [d.textlength(name, font=f_leg) + lh + 6 for name, _c, _o in legend]
        lx = (W - sum(widths) - 12 * (len(widths) - 1)) / 2
        for (name, color, outline), w in zip(legend, widths):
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
    im.save(out, format="PNG", optimize=True)
    return out.getvalue()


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
    lanes: list[int] = []  # last column used in each lane
    out = []
    for a, b, band in segs:
        for li, last in enumerate(lanes):
            if last < a:
                lanes[li] = b
                break
        else:
            lanes.append(b)
            li = len(lanes) - 1
        out.append((li, a, b, band))
    return out


def _month(d, x0, y0, bw, bh, year, month, data, today, s, show_times, measure=False) -> float | None:
    cw = bw / 7
    f_month, f_wd = _font("ExtraBold", (34 if s < 1.2 else 26) * s), _font("Bold", (17 if s < 1.2 else 11) * s)
    ev = max(11.0, min(cw * 0.086, 17.0))  # one line per event, small enough to fit most names
    f_num, f_ev = _font("Bold", (18 if s < 1.2 else 13) * s), _font("Medium", ev)
    ph = round(ev * 1.4)  # pill height
    row = ph + max(2, round(ev * 0.15))
    pad = max(3.0, ev * 0.35)
    title = calendar.month_name[month] + (f" {year}" if month == 1 or s > 1.2 else "")
    if not measure:
        d.text((x0 + 2, y0 - (6 if s < 1.2 else 4) * s), title, font=f_month, fill=BLUE)
        for i, wd in enumerate(_WEEKDAYS):
            d.text((x0 + i * cw + cw / 2, y0 + (43 if s < 1.2 else 34) * s), wd, font=f_wd, anchor="mm",
                   fill=RED if i in (0, 6) else BLACK)
    gtop = y0 + (54 if s < 1.2 else 41) * s
    numh = (22 if s < 1.2 else 16) * s + 4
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
    base = [numh + max(n, 1) * row + 6 for _s, _u, n in plans]
    if measure:
        return gtop - y0 + sum(base) + 2
    avail = y0 + bh - gtop
    if sum(base) <= avail:
        spare = (avail - sum(base)) / len(weeks)
        heights = [b + spare for b in base]
    else:
        floor = numh + row + 6
        flex = [max(b - floor, 0) for b in base]
        room = max(avail - floor * len(weeks), 0)
        k = room / sum(flex) if sum(flex) else 0
        heights = [floor + f * k for f in flex]

    line_w = max(1, round(s))
    cy = gtop
    for week, (segs, used, _need), rh in zip(weeks, plans, heights):
        d.line([x0, cy, x0 + bw, cy], fill=BLACK, width=max(2, round(1.5 * s)))
        for i in range(1, 7):
            d.line([x0 + i * cw, cy, x0 + i * cw, cy + rh], fill=BLACK, width=line_w)
        slots = max(int((rh - numh - 4) // row), 0)
        ry = cy + numh
        # Multi-day bands, one pill per run in this week, in their lane.
        for li, a, b, band in segs:
            if li >= slots:
                continue
            box = (x0 + a * cw + 3, ry + li * row, x0 + (b + 1) * cw - 3, ry + li * row + ph)
            _pill(d, box, band.label, f_ev, band.color, outline=band.outline, pad=pad, also=band.also)
        for di, day in enumerate(week):
            if day.month != month:
                continue
            cx = x0 + di * cw
            hol = day in data.holidays
            num_xy = (cx + cw / 2, cy + numh / 2 + 1)
            if day == today:
                r = numh * 0.46
                d.ellipse([num_xy[0] - r * 1.15, num_xy[1] - r, num_xy[0] + r * 1.15, num_xy[1] + r], fill=BLUE)
                d.text(num_xy, str(day.day), font=f_num, anchor="mm", fill=WHITE)
            else:
                d.text(num_xy, str(day.day), font=f_num, anchor="mm",
                       fill=RED if (di in (0, 6) or hol) else BLACK)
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
                _pill(d, (cx + 3, yy, cx + cw - 3, yy + ph), text, f_ev, color, outline=outline, pad=pad, also=also)
                yy += row
            more = total - len(show)
            if more and free > 0:
                d.text((cx + pad + 3, yy + ph / 2), f"+{more} more", font=_font("Bold", ev), fill=BLUE, anchor="lm")
            elif more:
                d.text((cx + cw - 4, cy + 3), f"+{more}", font=_font("Bold", ev), fill=BLUE, anchor="ra")
        cy += rh
    d.line([x0, cy, x0 + bw, cy], fill=BLACK, width=max(2, round(1.5 * s)))
    return None
