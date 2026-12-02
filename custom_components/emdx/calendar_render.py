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
# Text colours for calendars after the first (the panel's inks; black is the first calendar).
CAL_COLORS = [BLACK, BLUE, GREEN, RED]
_FONT_DIR = os.path.join(os.path.dirname(__file__), "fonts")
_WEEKDAYS = ["Sun", "Mon", "Tue", "Wed", "Thu", "Fri", "Sat"]


@dataclass
class Item:
    text: str
    color: tuple = BLACK
    time: str | None = None  # "6p", "5:30p" for timed events


@dataclass
class Band:
    start: dt.date
    end: dt.date  # inclusive
    label: str


@dataclass
class CalendarData:
    items: dict[dt.date, list[Item]] = field(default_factory=dict)
    bands: list[Band] = field(default_factory=list)
    holidays: dict[dt.date, str] = field(default_factory=dict)
    legend: list[tuple[str, tuple]] = field(default_factory=list)  # (calendar name, colour)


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


def _wrap(d: ImageDraw.ImageDraw, text: str, font, width: float, max_lines: int) -> list[str]:
    """Break text into at most max_lines lines; the last one gets an ellipsis if needed."""
    words, lines, cur = text.split(), [], ""
    for i, w in enumerate(words):
        trial = f"{cur} {w}".strip()
        if d.textlength(trial, font=font) <= width or not cur:
            cur = trial
            continue
        lines.append(cur)
        cur = w
        if len(lines) == max_lines - 1:
            cur = " ".join(words[i:])
            break
    if cur:
        lines.append(cur)
    lines = lines[:max_lines]
    lines = [ln if d.textlength(ln, font=font) <= width else _fit(d, ln, font, width) for ln in lines]
    return lines or [""]


def short_time(t: dt.time) -> str:
    h = t.hour % 12 or 12
    suffix = "a" if t.hour < 12 else "p"
    return f"{h}{suffix}" if t.minute == 0 else f"{h}:{t.minute:02d}{suffix}"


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
    M, gx, gy = 28, 28, 12 if months == 12 else 22
    bw = (W - 2 * M - (cols - 1) * gx) / cols
    bh = (H - 2 * M - (rows - 1) * gy) / rows
    s = min(bw / 7 / 97, 2.1)  # scale relative to the tuned year cell (~97 px wide)

    band_days: dict[dt.date, Band] = {}
    # Where bands overlap, the shorter (more specific) one wins: a trip inside a longer visit.
    for band in sorted(data.bands, key=lambda b: (b.end - b.start, b.start)):
        x = band.start
        while x <= band.end:
            band_days.setdefault(x, band)
            x += dt.timedelta(days=1)

    if data.legend:
        f_leg = _font("Bold", 17 * min(s, 1.5))
        lx = M + bw - 4
        for name, color in reversed(data.legend):
            w = d.textlength(name, font=f_leg)
            lx -= w
            d.text((lx, M - 2), name, font=f_leg, fill=color)
            lx -= 14 * min(s, 1.5) + 8
            r0 = 6 * min(s, 1.5)
            d.ellipse([lx, M + 6 * min(s, 1.5) - r0 + 4, lx + 2 * r0, M + 6 * min(s, 1.5) + r0 + 4], fill=color)
            lx -= 18

    y, m = first_month.year, first_month.month
    for i in range(months):
        r, c = divmod(i, cols)
        _month(d, M + c * (bw + gx), M + r * (bh + gy), bw, bh, y, m, data, band_days, today, s, show_times)
        m += 1
        if m > 12:
            y, m = y + 1, 1

    out = io.BytesIO()
    im.save(out, format="PNG", optimize=True)
    return out.getvalue()


def _month(d, x0, y0, bw, bh, year, month, data, band_days, today, s, show_times) -> None:
    cw = bw / 7
    f_month, f_wd = _font("ExtraBold", 34 * s), _font("Bold", 17 * s)
    t = min(s, 1.5)  # event text grows less than the boxes, so more of each name fits
    f_num, f_ev, f_evb = _font("Bold", 20 * s), _font("Medium", 15 * t), _font("Bold", 15 * t)
    line = 16 * t + (s - t) * 3
    title = calendar.month_name[month] + (f" {year}" if month == 1 or s > 1.2 else "")
    d.text((x0 + 2, y0 - 6 * s), title, font=f_month, fill=BLUE)
    for i, wd in enumerate(_WEEKDAYS):
        d.text((x0 + i * cw + 4, y0 + 34 * s), wd, font=f_wd, fill=RED if i in (0, 6) else BLACK)
    gtop = y0 + 54 * s
    weeks = calendar.Calendar(firstweekday=6).monthdatescalendar(year, month)
    # Size each week by what it holds, so busy weeks get room and empty ones shrink.
    width = cw - 7 * s
    top = 23 * s + 4

    def day_lines(day) -> int:
        if day.month != month:
            return 0
        texts = ([data.holidays[day]] if day in data.holidays else []) + [
            (f"{it.time} " if show_times and it.time else "") + it.text for it in data.items.get(day, [])
        ]
        n = sum(len(_wrap(d, t, f_ev, width, 3)) for t in texts)
        return n + (1 if day in band_days else 0)

    needs = [max(day_lines(day) for day in week) for week in weeks]
    avail = y0 + bh - gtop
    base = [top + max(n, 1) * line + 4 for n in needs]
    if sum(base) <= avail:
        spare = (avail - sum(base)) / len(weeks)
        heights = [b + spare for b in base]
    else:
        floor = top + line + 4  # every week keeps at least one line
        flex = [max(b - floor, 0) for b in base]
        room = max(avail - floor * len(weeks), 0)
        scale = room / sum(flex) if sum(flex) else 0
        heights = [floor + f * scale for f in flex]
    starts = [gtop + sum(heights[:i]) for i in range(len(weeks))]
    for wi, week in enumerate(weeks):
        cy, rh = starts[wi], heights[wi]
        d.rectangle([x0, cy, x0 + bw, cy + max(2, 2 * s)], fill=BLACK)
        band_y = cy + 23 * s
        # multi-day bands: one pill per run of days in this week (and month)
        run: list[int] = []
        for di, day in enumerate([*week, None]):
            if day is not None and day.month == month and day in band_days and (
                not run or band_days[day] is band_days[week[run[0]]]
            ):
                run.append(di)
                continue
            if run:
                xa, xb = x0 + run[0] * cw + 2, x0 + (run[-1] + 1) * cw - 2
                d.rounded_rectangle([xa, band_y, xb, band_y + line + 2 * s], radius=8 * s, fill=GREEN)
                d.text((xa + 6 * s, band_y), _fit(d, band_days[week[run[0]]].label, f_evb, xb - xa - 10 * s),
                       font=f_evb, fill=WHITE)
                run = []
            if day is not None and day.month == month and day in band_days:
                run = [di]
        for di, day in enumerate(week):
            if day.month != month:
                continue
            cx = x0 + di * cw
            if day == today:
                d.rectangle([cx + 1, cy + 4, cx + cw - 1, cy + rh - 1], outline=YELLOW, width=max(4, round(5 * s)))
            hol = data.holidays.get(day)
            d.text((cx + 5 * s, cy + 2 * s), str(day.day), font=f_num,
                   fill=RED if (di in (0, 6) or hol) else BLACK)
            lines = ([(hol, RED)] if hol else []) + [
                ((f"{it.time} " if show_times and it.time else "") + it.text, it.color)
                for it in data.items.get(day, [])
            ]
            if not lines:
                continue
            numw = d.textlength(str(day.day), font=f_num) + 12 * s
            beside_w = cw - numw - 3
            below_y = band_y + (line + 3 * s if day in band_days else 0)
            below = []
            yy = below_y
            while yy + line <= cy + rh - 1:
                below.append(yy)
                yy += line
            # First item beside the day number if it fits there whole.
            if below and d.textlength(lines[0][0], font=f_ev) <= beside_w:
                d.text((cx + numw, cy + 5 * s), lines[0][0], font=f_ev, fill=lines[0][1])
                lines = lines[1:]
            elif not below:
                # No room under a band: one item beside the number, or a count.
                if len(lines) == 1 and d.textlength(lines[0][0], font=f_ev) <= beside_w:
                    d.text((cx + numw, cy + 5 * s), lines[0][0], font=f_ev, fill=lines[0][1])
                else:
                    d.text((cx + numw, cy + 5 * s), f"+{len(lines)}", font=f_evb, fill=BLUE)
                continue
            if not lines:
                continue
            width = cw - 7 * s
            slots = len(below)
            if len(lines) > slots:  # keep the last slot for "+N more"
                shown, extra = lines[: max(slots - 1, 0)], len(lines) - max(slots - 1, 0)
            else:
                shown, extra = lines, 0
            # Give spare lines to long names so they wrap instead of being cut off.
            free = slots - len(shown) - (1 if extra else 0)
            alloc = [1] * len(shown)
            needs = [len(_wrap(d, t, f_ev, width, 3)) for t, _c in shown]
            for i in range(len(shown)):
                while free > 0 and alloc[i] < needs[i]:
                    alloc[i] += 1
                    free -= 1
            row = 0
            for (text, color), n in zip(shown, alloc):
                for part in _wrap(d, text, f_ev, width, n):
                    d.text((cx + 4 * s, below[row]), part, font=f_ev, fill=color)
                    row += 1
            if extra:
                d.text((cx + 4 * s, below[row]), f"+{extra} more", font=f_evb, fill=BLUE)
    d.rectangle([x0, y0 + bh, x0 + bw, y0 + bh + max(2, 2 * s)], fill=BLACK)
