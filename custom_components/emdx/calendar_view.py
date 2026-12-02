"""Calendar pages: read Home Assistant calendar events and draw a year or three-month page.

Used by the panel's built-in calendar page (set up in the panel's options) and by the
emdx.show_calendar action. Nothing here is specific to one person's calendar: titles are
cleaned up generically, and privacy comes from per-calendar and per-word settings.
"""
from __future__ import annotations

import datetime as dt
import logging
import re
from typing import Any

import voluptuous as vol

from homeassistant.const import ATTR_DEVICE_ID
from homeassistant.core import HomeAssistant, ServiceCall, ServiceResponse, SupportsResponse
from homeassistant.exceptions import HomeAssistantError, ServiceValidationError
from homeassistant.helpers import config_validation as cv
from homeassistant.util import dt as dt_util

from .calendar_render import CAL_COLORS, Band, CalendarData, Item, render, short_time
from .const import DEFAULT_PRIVATE_WORDS

_LOGGER = logging.getLogger(__name__)

VIEWS = ["year", "three_months"]
PRIVATE_WORD_LABEL = "Appt"

SHOW_CALENDAR_SCHEMA = vol.Schema(
    {
        vol.Required(ATTR_DEVICE_ID): vol.All(cv.ensure_list, [cv.string]),
        vol.Required("calendars"): cv.entity_ids,
        vol.Optional("private_calendars", default=[]): cv.entity_ids,
        vol.Optional("view", default="year"): vol.In(VIEWS),
        vol.Optional("start"): cv.date,
        vol.Optional("holiday_calendar"): cv.entity_id,
        vol.Optional("include_observances", default=False): cv.boolean,
        vol.Optional("private_words", default=DEFAULT_PRIVATE_WORDS): cv.string,
        vol.Optional("labels", default={}): vol.Schema({cv.string: vol.Any(None, cv.string)}),
        vol.Optional("multi_day_as_bands", default=True): cv.boolean,
        vol.Optional("show_times"): cv.boolean,
        vol.Optional("force", default=False): cv.boolean,
        vol.Optional("wait", default=30): vol.All(vol.Coerce(int), vol.Range(0, 900)),
    }
)

# ------------------------------------------------------------------ titles
_PREFIXES = re.compile(
    r"^(stay at|reservation at|reservation for|booking at|appointment at|appointment with|appt with|"
    r"appt at|meeting with|event:)\s+",
    re.IGNORECASE,
)
_FLIGHT_NO = re.compile(r"\s*\((?:[A-Z0-9]{2}\s?\d{1,4})\)\s*$")  # "(AS 2224)"
_SPACES = re.compile(r"\s+")


def clean_title(title: str) -> str:
    """Generic tidy-up that works for anyone's calendar."""
    t = _SPACES.sub(" ", title or "").strip()
    t = _FLIGHT_NO.sub("", t)
    t = _PREFIXES.sub("", t)
    t = t.strip(" -–—:·")
    return t[:1].upper() + t[1:] if t else ""


def parse_words(words: str | list[str] | None) -> list[str]:
    if not words:
        return []
    if isinstance(words, str):
        words = words.split(",")
    return [w.strip().lower() for w in words if w and w.strip()]


def _has_word(title: str, words: list[str]) -> bool:
    low = f" {title.lower()} "
    for w in words:
        # whole words only; "dr." also matches "Dr Smith"
        pattern = r"(?<![a-z])" + re.escape(w.rstrip(".")) + r"(?![a-z])"
        if re.search(pattern, low):
            return True
    return False


def _relabel(title: str, rules: dict[str, str | None]) -> str | None:
    """Optional explicit rules: first match wins, empty label hides."""
    low = title.lower()
    for match, label in rules.items():
        if match.lower() in low:
            return label or None
    return title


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


async def async_build_data(
    hass: HomeAssistant, cfg: dict[str, Any], today: dt.date
) -> tuple[CalendarData, dt.date, int]:
    first, end, months = window(cfg.get("view", "year"), cfg.get("start"), today)
    rules = cfg.get("labels") or {}
    words = parse_words(cfg.get("private_words", DEFAULT_PRIVATE_WORDS))
    private = set(cfg.get("private_calendars") or [])
    calendars = list(dict.fromkeys(cfg["calendars"]))
    holiday_cal = cfg.get("holiday_calendar")
    data = CalendarData()

    wanted = list(dict.fromkeys(calendars + ([holiday_cal] if holiday_cal else [])))
    events = await _get_events(hass, wanted, first, end)

    if holiday_cal:
        for ev in events.get(holiday_cal, []):
            desc = (ev.get("description") or "").lower()
            if not cfg.get("include_observances") and desc.startswith("observance"):
                continue
            start = _parse(ev["start"])
            day = start.date() if isinstance(start, dt.datetime) else start
            data.holidays.setdefault(day, clean_title(ev.get("summary") or "Holiday"))

    shown = [c for c in calendars if c != holiday_cal]
    seen: dict[dt.date, list[str]] = {}
    timed: list[tuple[dt.date, str, int, Item]] = []
    bands: list[Band] = []
    for index, entity_id in enumerate(shown):
        color = CAL_COLORS[index % len(CAL_COLORS)]
        name = calendar_name(hass, entity_id)
        if len(shown) > 1:
            data.legend.append((name, color))
        for ev in events.get(entity_id, []):
            title = ev.get("summary") or ""
            if entity_id in private:
                label: str | None = f"{name.split()[0]} busy"
            elif _has_word(title, words):
                label = PRIVATE_WORD_LABEL
            else:
                label = _relabel(clean_title(title), rules)
            if not label:
                continue
            start, stop = _parse(ev["start"]), _parse(ev["end"])
            if not isinstance(start, dt.datetime):
                last = stop - dt.timedelta(days=1) if not isinstance(stop, dt.datetime) else start
                if cfg.get("multi_day_as_bands", True) and last > start:
                    bands.append(Band(start, last, label))
                    continue
                day = start
                while day <= last:
                    timed.append((day, "", index, Item(label, color)))
                    day += dt.timedelta(days=1)
            else:
                timed.append((start.date(), start.strftime("%H:%M"), index,
                              Item(label, color, short_time(start.time()))))

    # All calendars together: all-day items first, then by start time; drop near-duplicates
    # (the same event added twice, or "Massage" next to "Massage appointment").
    for day, _when, _index, item in sorted(timed, key=lambda t: (t[0], t[1], t[2])):
        if not first <= day < end:
            continue
        low = item.text.lower()
        prior = seen.setdefault(day, [])
        if any(low == p or (len(p) > 3 and (p in low or low in p)) for p in prior):
            continue
        prior.append(low)
        data.items.setdefault(day, []).append(item)

    # Back-to-back or overlapping bands with the same label become one (two bookings, one trip).
    merged: list[Band] = []
    for band in sorted(bands, key=lambda b: (b.label.lower(), b.start)):
        prev = merged[-1] if merged else None
        if prev and prev.label.lower() == band.label.lower() and band.start <= prev.end + dt.timedelta(days=1):
            prev.end = max(prev.end, band.end)
        else:
            merged.append(Band(band.start, band.end, band.label))
    data.bands = sorted(merged, key=lambda b: (b.start, b.end))
    return data, first, months


async def async_render_page(hass: HomeAssistant, cfg: dict[str, Any], *, portrait: bool) -> bytes:
    today = dt_util.now().date()
    data, first, months = await async_build_data(hass, cfg, today)
    show_times = cfg.get("show_times")
    if show_times is None:
        show_times = cfg.get("view", "year") == "three_months"
    try:
        return await hass.async_add_executor_job(
            lambda: render(data, first_month=first, months=months, today=today,
                           portrait=portrait, show_times=show_times)
        )
    except OSError as err:
        raise HomeAssistantError(f"Drawing the calendar failed: {err}") from err


def register(hass: HomeAssistant, coordinators_for) -> None:
    async def show_calendar(call: ServiceCall) -> ServiceResponse:
        if not hass.services.has_service("calendar", "get_events"):
            raise ServiceValidationError("No calendars are set up in Home Assistant")
        results = {}
        for coord in coordinators_for(hass, call.data[ATTR_DEVICE_ID]):
            png = await async_render_page(hass, dict(call.data), portrait=bool(coord.data.portrait))
            # The same picture keeps the same id, so the panel skips an unneeded redraw.
            results[coord.config_entry.title] = await coord.async_push_png(
                png, force=call.data["force"], wait=call.data["wait"]
            )
        return {"panels": results} if call.return_response else None

    hass.services.async_register(
        "emdx", "show_calendar", show_calendar, schema=SHOW_CALENDAR_SCHEMA,
        supports_response=SupportsResponse.OPTIONAL,
    )
