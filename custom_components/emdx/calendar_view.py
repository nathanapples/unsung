"""Read Home Assistant calendar events and draw a year or three-month page.

Event titles are shown exactly as named in the calendar; the only privacy setting is per
calendar (busy-only calendars show "<first name> busy").
"""
from __future__ import annotations

import datetime as dt
import logging
from typing import Any


from homeassistant.core import HomeAssistant
from homeassistant.exceptions import HomeAssistantError
from homeassistant.util import dt as dt_util

from .calendar_render import (
    BLACK,
    Band,
    DEFAULT_FONT,
    DEFAULT_STYLES,
    DEFAULT_TEXT_SIZE,
    CalendarData,
    Item,
    render,
    short_time,
    style,
)

_LOGGER = logging.getLogger(__name__)

VIEWS = ["three_months", "year"]


def _relabel(title: str, rules: dict[str, str | None]) -> str | None:
    """Optional explicit rules: first match wins, empty label hides."""
    low = title.lower()
    for match, label in rules.items():
        if match.lower() in low:
            return label or None
    return title


def _share(kept: Item | Band, other: Item | Band) -> None:
    """Add another calendar's colour to an event shown once."""
    look = (other.color, other.outline)
    if look != (kept.color, kept.outline) and look not in kept.also:
        kept.also.append(look)


def _parse(value: str) -> dt.date | dt.datetime:
    if len(value) <= 10:
        return dt.date.fromisoformat(value)
    parsed = dt_util.parse_datetime(value)
    if parsed is None:
        raise ValueError(value)
    return dt_util.as_local(parsed)


def window(view: str, start: dt.date | None, today: dt.date) -> tuple[dt.date, dt.date, int]:
    """First day shown, day after the last day shown, number of months."""
    if view == "year":
        year = start.year if start else today.year
        return dt.date(year, 1, 1), dt.date(year + 1, 1, 1), 12
    first = (start or today).replace(day=1)
    y, m = first.year, first.month + 3
    if m > 12:
        y, m = y + 1, m - 12
    return first, dt.date(y, m, 1), 3


def calendar_name(hass: HomeAssistant, entity_id: str) -> str:
    state = hass.states.get(entity_id)
    name = state.attributes.get("friendly_name") if state else None
    return (name or entity_id.split(".", 1)[1].replace("_", " ").title()).strip()


async def _get_events(hass: HomeAssistant, entity_ids: list[str], first: dt.date, end: dt.date) -> dict[str, list]:
    tz = dt_util.get_default_time_zone()
    resp = await hass.services.async_call(
        "calendar",
        "get_events",
        {
            "start_date_time": dt.datetime.combine(first, dt.time(), tz).isoformat(),
            "end_date_time": dt.datetime.combine(end, dt.time(), tz).isoformat(),
        },
        target={"entity_id": entity_ids},
        blocking=True,
        return_response=True,
    )
    return {eid: (resp or {}).get(eid, {}).get("events", []) for eid in entity_ids}


def _days(ev: dict) -> list[dt.date]:
    """Every day an event touches."""
    start, stop = _parse(ev["start"]), _parse(ev["end"])
    if isinstance(start, dt.datetime):
        first = start.date()
        last = stop.date() if isinstance(stop, dt.datetime) else first
        if isinstance(stop, dt.datetime) and stop.time() == dt.time(0, 0) and last > first:
            last -= dt.timedelta(days=1)
    else:
        first = start
        last = (stop - dt.timedelta(days=1)) if not isinstance(stop, dt.datetime) else start
    last = max(first, last)
    return [first + dt.timedelta(days=i) for i in range((last - first).days + 1)]


async def _get_weather(hass: HomeAssistant, entity_id: str, today: dt.date) -> dict:
    """The next 7 days' forecast: day -> (condition, high, low)."""
    try:
        resp = await hass.services.async_call(
            "weather", "get_forecasts", {"type": "daily"}, target={"entity_id": entity_id},
            blocking=True, return_response=True,
        )
    except HomeAssistantError as err:
        _LOGGER.warning("No weather forecast from %s: %s", entity_id, err)
        return {}
    out: dict[dt.date, tuple] = {}
    for f in (resp or {}).get(entity_id, {}).get("forecast", []):
        when = dt_util.parse_datetime(str(f.get("datetime", "")))
        if when is None:
            continue
        day = dt_util.as_local(when).date()
        if today <= day < today + dt.timedelta(days=7) and day not in out:
            out[day] = (f.get("condition") or "", f.get("temperature"), f.get("templow"))
    return out


async def _get_tasks(hass: HomeAssistant, entity_ids: list[str]) -> dict[str, list]:
    """Open items from to-do lists (Google Tasks, Local to-do, Shopping list, ...)."""
    try:
        resp = await hass.services.async_call(
            "todo", "get_items", {"status": ["needs_action"]}, target={"entity_id": entity_ids},
            blocking=True, return_response=True,
        )
    except HomeAssistantError as err:
        _LOGGER.warning("Could not read to-do lists: %s", err)
        return {}
    return {eid: (resp or {}).get(eid, {}).get("items", []) for eid in entity_ids}


def _due(item: dict) -> dt.date | None:
    due = item.get("due")
    if not due:
        return None
    when = dt_util.parse_datetime(str(due))
    if when is not None:
        return dt_util.as_local(when).date()
    try:
        return dt.date.fromisoformat(str(due)[:10])
    except ValueError:
        return None


async def async_build_data(
    hass: HomeAssistant, cfg: dict[str, Any], today: dt.date
) -> tuple[CalendarData, dt.date, int]:
    first, end, months = window(cfg.get("view", "year"), cfg.get("start"), today)
    rules = cfg.get("labels") or {}
    private = set(cfg.get("private_calendars") or [])
    calendars = list(dict.fromkeys(cfg["calendars"]))
    holiday_cal = cfg.get("holiday_calendar")
    data = CalendarData()
    data.holiday_color, data.holiday_outline = style(cfg.get("holiday_color"), "red_outline")
    colors = cfg.get("colors") or {}

    dot_cals = list(dict.fromkeys(cfg.get("dot_calendars") or []))
    dot_colors = cfg.get("dot_colors") or {}
    wanted = list(dict.fromkeys(calendars + dot_cals + ([holiday_cal] if holiday_cal else [])))
    events = await _get_events(hass, wanted, first, end)

    # Calendars that add a dot beside the day number.
    for index, entity_id in enumerate(dot_cals):
        color, _ = style(dot_colors.get(entity_id), DEFAULT_STYLES[index % len(DEFAULT_STYLES)])
        for ev in events.get(entity_id, []):
            for day in _days(ev):
                if color not in data.dots.setdefault(day, []):
                    data.dots[day].append(color)
        data.legend.append((calendar_name(hass, entity_id), color, "dot"))
    # To-do lists: every open item in the box at the bottom; dated ones also on their day
    # (overdue ones on today, so they don't disappear).
    task_items: list[tuple[dt.date, Item]] = []
    todo_lists = list(dict.fromkeys(cfg.get("todo_lists") or []))[:2]  # up to two lists
    if todo_lists:
        lists = await _get_tasks(hass, todo_lists)
        for entity_id in todo_lists:
            name = calendar_name(hass, entity_id)  # the list's own name, e.g. "My tasks"
            data.task_lists.append(name)
            for it in lists.get(entity_id, []):
                text = (it.get("summary") or "").strip()
                if not text:
                    continue
                due = _due(it)
                label = ""
                if due is not None:
                    label = f"{due.month}/{due.day}"
                    if due < today:
                        label = f"! {label}"
                    day = today if due < today else due
                    if first <= day < end:
                        task_items.append((day, Item(text, BLACK, task=True)))
                data.tasks.append((name, text, label))
    if cfg.get("weather"):
        data.weather = await _get_weather(hass, cfg["weather"], today)

    if holiday_cal:
        for ev in events.get(holiday_cal, []):
            desc = (ev.get("description") or "").lower()
            if not cfg.get("include_observances") and desc.startswith("observance"):
                continue
            start = _parse(ev["start"])
            day = start.date() if isinstance(start, dt.datetime) else start
            data.holidays.setdefault(day, (ev.get("summary") or "Holiday").strip())

    shown = [c for c in calendars if c != holiday_cal]
    timed: list[tuple[dt.date, str, int, Item]] = []
    bands: list[Band] = []
    for index, entity_id in enumerate(shown):
        color, outline = style(colors.get(entity_id), DEFAULT_STYLES[index % len(DEFAULT_STYLES)])
        name = calendar_name(hass, entity_id)
        data.legend.append((name, color, outline))
        for ev in events.get(entity_id, []):
            title = ev.get("summary") or ""
            if entity_id in private:
                label: str | None = f"{name.split()[0]} busy"
            else:
                label = _relabel(title.strip(), rules)
            if not label:
                continue
            start, stop = _parse(ev["start"]), _parse(ev["end"])
            if not isinstance(start, dt.datetime):
                last = stop - dt.timedelta(days=1) if not isinstance(stop, dt.datetime) else start
                if cfg.get("multi_day_as_bands", True) and last > start:
                    bands.append(Band(start, last, label, color, outline, index))
                    continue
                day = start
                while day <= last:
                    timed.append((day, "", index, Item(label, color, outline=outline)))
                    day += dt.timedelta(days=1)
            else:
                # A timed event that runs into later days (a weekend away) is a band too.
                last = stop.date() if isinstance(stop, dt.datetime) else start.date()
                if isinstance(stop, dt.datetime) and stop.time() == dt.time(0, 0):
                    last -= dt.timedelta(days=1)
                if cfg.get("multi_day_as_bands", True) and last > start.date():
                    bands.append(Band(start.date(), last, label, color, outline, index))
                    continue
                timed.append((start.date(), start.strftime("%H:%M"), index,
                              Item(label, color, short_time(start.time()), outline)))

    # All calendars together: all-day items first, then by start time. An event with exactly
    # the same name twice on one day is shown once, in the colours of every calendar it's on.
    shown_items: dict[tuple[dt.date, str], Item] = {}
    for day, _when, _index, item in sorted(timed, key=lambda t: (t[0], t[1], t[2])):
        if not first <= day < end:
            continue
        key = (day, item.text.lower())
        if key in shown_items:
            _share(shown_items[key], item)
            continue
        shown_items[key] = item
        data.items.setdefault(day, []).append(item)

    # Tasks come first on their day.
    for day, item in reversed(task_items):
        data.items.setdefault(day, []).insert(0, item)

    # Back-to-back or overlapping bands with the same label become one (two bookings, one trip).
    merged: list[Band] = []
    for band in sorted(bands, key=lambda b: (b.label.lower(), b.order, b.start)):
        prev = merged[-1] if merged else None
        if (prev and prev.label.lower() == band.label.lower() and prev.order == band.order
                and band.start <= prev.end + dt.timedelta(days=1)):
            prev.end = max(prev.end, band.end)
        else:
            merged.append(Band(band.start, band.end, band.label, band.color, band.outline, band.order))
    # The same trip on two people's calendars is drawn once, in both calendars' colours.
    unique: dict[tuple, Band] = {}
    for band in sorted(merged, key=lambda b: b.order):
        key = (band.label.lower(), band.start, band.end)
        if key in unique:
            _share(unique[key], band)
        else:
            unique[key] = band
    data.bands = sorted(unique.values(), key=lambda b: (b.start, b.end))
    # Legend: the event calendars first, then day-colour and dot calendars; only when it helps.
    extra, data.legend = data.legend[: len(dot_cals)], data.legend[len(dot_cals):]
    data.legend += extra
    if len(data.legend) < 2:
        data.legend = []
    return data, first, months


async def async_render_page(
    hass: HomeAssistant, cfg: dict[str, Any], *, portrait: bool, with_preview: bool = False
) -> bytes | tuple[bytes, bytes]:
    """The page for the panel (and, with_preview, the same page in the panel's real colours)."""
    today = dt_util.now().date()
    data, first, months = await async_build_data(hass, cfg, today)
    show_times = bool(cfg.get("show_times", True))  # "6p Kitchen Party"

    def _draw(preview: bool) -> bytes:
        return render(data, first_month=first, months=months, today=today,
                      portrait=portrait, show_times=show_times, preview=preview,
                      font=cfg.get("font") or DEFAULT_FONT,
                      text_size=int(cfg.get("text_size") or DEFAULT_TEXT_SIZE),
                      letter_spacing=float(cfg.get("letter_spacing") or 0),
                      yellow_text=cfg.get("yellow_text") or "black")

    try:
        png = await hass.async_add_executor_job(_draw, False)
        if not with_preview:
            return png
        return png, await hass.async_add_executor_job(_draw, True)
    except OSError as err:
        raise HomeAssistantError(f"Drawing the calendar failed: {err}") from err
