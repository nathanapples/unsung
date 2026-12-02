"""emdx.show_calendar: draw Home Assistant calendar events as a year or three-month page."""
from __future__ import annotations

import datetime as dt
from typing import Any

import voluptuous as vol

from homeassistant.const import ATTR_DEVICE_ID
from homeassistant.core import HomeAssistant, ServiceCall, ServiceResponse
from homeassistant.exceptions import HomeAssistantError, ServiceValidationError
from homeassistant.helpers import config_validation as cv
from homeassistant.util import dt as dt_util

from .calendar_render import CAL_COLORS, Band, CalendarData, Item, render, short_time

VIEWS = ["year", "three_months"]

SHOW_CALENDAR_SCHEMA = vol.Schema(
    {
        vol.Required(ATTR_DEVICE_ID): vol.All(cv.ensure_list, [cv.string]),
        vol.Required("calendars"): cv.entity_ids,
        vol.Optional("view", default="year"): vol.In(VIEWS),
        vol.Optional("start"): cv.date,
        vol.Optional("holiday_calendar"): cv.entity_id,
        vol.Optional("include_observances", default=False): cv.boolean,
        vol.Optional("labels", default={}): vol.Schema({cv.string: vol.Any(None, cv.string)}),
        vol.Optional("multi_day_as_bands", default=True): cv.boolean,
        vol.Optional("show_times"): cv.boolean,
        vol.Optional("force", default=False): cv.boolean,
        vol.Optional("wait", default=30): vol.All(vol.Coerce(int), vol.Range(0, 900)),
    }
)


def _parse(value: str) -> dt.date | dt.datetime:
    if len(value) <= 10:
        return dt.date.fromisoformat(value)
    parsed = dt_util.parse_datetime(value)
    if parsed is None:
        raise ValueError(value)
    return dt_util.as_local(parsed)


def _relabel(title: str, rules: dict[str, str | None]) -> str | None:
    """First rule whose text appears in the title wins. An empty label hides the event."""
    low = title.lower()
    for match, label in rules.items():
        if match.lower() in low:
            return label or None
    return title.strip()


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


async def async_build_data(hass: HomeAssistant, call_data: dict[str, Any], today: dt.date) -> tuple[CalendarData, dt.date, int]:
    first, end, months = window(call_data["view"], call_data.get("start"), today)
    rules = call_data.get("labels") or {}
    data = CalendarData()

    holiday_cal = call_data.get("holiday_calendar")
    wanted = list(dict.fromkeys(call_data["calendars"] + ([holiday_cal] if holiday_cal else [])))
    events = await _get_events(hass, wanted, first, end)

    if holiday_cal:
        for ev in events.get(holiday_cal, []):
            desc = (ev.get("description") or "").lower()
            if not call_data.get("include_observances") and desc.startswith("observance"):
                continue
            start = _parse(ev["start"])
            day = start if not isinstance(start, dt.datetime) else start.date()
            data.holidays.setdefault(day, ev.get("summary") or "Holiday")

    seen: dict[dt.date, set[str]] = {}
    timed: list[tuple[dt.date, str, int, Item]] = []
    for index, entity_id in enumerate(call_data["calendars"]):
        if entity_id == holiday_cal:
            continue
        color = CAL_COLORS[index % len(CAL_COLORS)]
        for ev in events.get(entity_id, []):
            label = _relabel(ev.get("summary") or "", rules)
            if label is None:
                continue
            start, stop = _parse(ev["start"]), _parse(ev["end"])
            if not isinstance(start, dt.datetime):
                last = stop - dt.timedelta(days=1) if isinstance(stop, dt.date) else start
                if call_data.get("multi_day_as_bands", True) and last > start:
                    data.bands.append(Band(start, last, label))
                    continue
                day = start
                while day <= last:
                    timed.append((day, "", index, Item(label, color)))
                    day += dt.timedelta(days=1)
            else:
                timed.append((start.date(), start.strftime("%H:%M"), index, Item(label, color, short_time(start.time()))))
    # All calendars together: all-day items first, then by start time.
    for day, _when, _index, item in sorted(timed, key=lambda t: (t[0], t[1], t[2])):
        if not first <= day < end:
            continue
        if item.text.lower() in seen.setdefault(day, set()):
            continue
        seen[day].add(item.text.lower())
        data.items.setdefault(day, []).append(item)
    # Back-to-back or overlapping bands with the same label become one (two bookings, one trip).
    merged: list[Band] = []
    for band in sorted(data.bands, key=lambda b: (b.label.lower(), b.start)):
        prev = merged[-1] if merged else None
        if prev and prev.label.lower() == band.label.lower() and band.start <= prev.end + dt.timedelta(days=1):
            prev.end = max(prev.end, band.end)
        else:
            merged.append(Band(band.start, band.end, band.label))
    data.bands = sorted(merged, key=lambda b: (b.start, b.end))
    return data, first, months


def register(hass: HomeAssistant, coordinators_for) -> None:
    async def show_calendar(call: ServiceCall) -> ServiceResponse:
        if not hass.services.has_service("calendar", "get_events"):
            raise ServiceValidationError("No calendars are set up in Home Assistant")
        today = dt_util.now().date()
        data, first, months = await async_build_data(hass, call.data, today)
        show_times = call.data.get("show_times", call.data["view"] == "three_months")
        results = {}
        for coord in coordinators_for(hass, call.data[ATTR_DEVICE_ID]):
            portrait = bool(coord.data.portrait)
            try:
                png = await hass.async_add_executor_job(
                    lambda: render(data, first_month=first, months=months, today=today,
                                   portrait=portrait, show_times=show_times)
                )
            except OSError as err:
                raise HomeAssistantError(f"Drawing the calendar failed: {err}") from err
            # The same picture keeps the same id, so the panel skips an unneeded redraw.
            results[coord.config_entry.title] = await coord.async_push_png(
                png, force=call.data["force"], wait=call.data["wait"]
            )
        return {"panels": results} if call.return_response else None

    from homeassistant.core import SupportsResponse  # noqa: PLC0415

    hass.services.async_register(
        "emdx", "show_calendar", show_calendar, schema=SHOW_CALENDAR_SCHEMA,
        supports_response=SupportsResponse.OPTIONAL,
    )
