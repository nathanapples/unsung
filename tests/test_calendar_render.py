"""Reading calendars and drawing the page."""
from __future__ import annotations

import datetime as dt
import io

import pytest
from PIL import Image

from homeassistant.core import HomeAssistant

from custom_components.emdx import calendar_view
from custom_components.emdx.calendar_render import YELLOW, CalendarData, Band, Item, render

from .conftest import EVENTS


def _cfg(raw: dict) -> dict:
    cfg = {k: v for k, v in raw.items() if k != "device_id"}
    if "start" in cfg:
        cfg["start"] = dt.date.fromisoformat(cfg["start"])
    return cfg

async def test_build_data_rules(hass: HomeAssistant, fake_calendars) -> None:
    await hass.config.async_set_time_zone("America/Denver")
    call = _cfg({
        "device_id": "x", "calendars": ["calendar.home", "calendar.kid"], "view": "three_months",
        "start": "2026-05-01", "holiday_calendar": "calendar.holidays",
        "labels": {"dr ": "Appt", "credit card": ""},
    })
    data, first, months = await calendar_view.async_build_data(hass, call, dt.date(2026, 5, 15))
    assert (first, months) == (dt.date(2026, 5, 1), 3)
    may4 = data.items[dt.date(2026, 5, 4)]
    assert [(i.text, i.time) for i in may4] == [("Soccer", "3p"), ("Kitchen Party", "6p")]  # time order
    assert may4[0].color != may4[1].color  # second calendar gets its own colour
    assert data.items[dt.date(2026, 5, 5)][0].text == "Appt"  # renamed
    assert dt.date(2026, 5, 6) not in data.items  # hidden
    assert data.items[dt.date(2026, 5, 7)][0].text == "Garden day"  # one all-day day stays text
    assert {b.label for b in data.bands} == {"Camping trip", "Jillian visit"}
    assert data.holidays == {dt.date(2026, 5, 25): "Memorial Day"}  # observance skipped
    req = fake_calendars[0]
    assert req["start_date_time"].startswith("2026-05-01T00:00:00")
    assert req["end_date_time"].startswith("2026-08-01T00:00:00")


def test_render_sizes_and_overlap() -> None:
    data = CalendarData(
        items={dt.date(2026, 5, 4): [Item("Kitchen Party", time="6p")]},
        bands=[Band(dt.date(2026, 5, 13), dt.date(2026, 5, 19), "Visit"),
               Band(dt.date(2026, 5, 14), dt.date(2026, 5, 17), "Camping")],
        holidays={dt.date(2026, 5, 25): "Memorial Day"},
    )
    for months, portrait, size in ((12, True, (1440, 2560)), (3, True, (1440, 2560)),
                                   (12, False, (2560, 1440)), (3, False, (2560, 1440))):
        png = render(data, first_month=dt.date(2026, 1 if months == 12 else 5, 1), months=months,
                     today=dt.date(2026, 5, 15), portrait=portrait, show_times=months == 3)
        assert Image.open(io.BytesIO(png)).size == size
    # Deterministic: same data, same picture (so the panel skips an unneeded redraw)
    a = render(data, first_month=dt.date(2026, 5, 1), months=3, today=dt.date(2026, 5, 15), portrait=True, show_times=True)
    b = render(data, first_month=dt.date(2026, 5, 1), months=3, today=dt.date(2026, 5, 15), portrait=True, show_times=True)
    assert a == b
    # Each font, size and letter spacing draws a different page; text is solid ink only.
    pages = {render(data, first_month=dt.date(2026, 5, 1), months=3, today=dt.date(2026, 5, 15), portrait=True,
                    show_times=True, font=f, text_size=z, letter_spacing=sp)
             for f, z, sp in (("ubuntu_bold", 17, 0), ("ubuntu", 17, 0), ("dejavu_bold", 17, 0),
                              ("ubuntu_bold", 15, 0), ("ubuntu_bold", 17, 1), ("ubuntu_bold", 17, -1))}
    assert a in pages and len(pages) == 6
    data.items[dt.date(2026, 5, 5)] = [Item("Meds", YELLOW)]
    a = render(data, first_month=dt.date(2026, 5, 1), months=3, today=dt.date(2026, 5, 15), portrait=True,
               show_times=True)
    white = render(data, first_month=dt.date(2026, 5, 1), months=3, today=dt.date(2026, 5, 15), portrait=True,
                   show_times=True, yellow_text="white")
    assert white != a


async def test_same_label_bands_merge(hass: HomeAssistant, fake_calendars) -> None:
    EVENTS["calendar.trips"] = [
        {"start": "2026-06-01", "end": "2026-06-04", "summary": "Stay at Madison"},
        {"start": "2026-06-03", "end": "2026-06-06", "summary": "Stay at Dove Tree"},
    ]
    call = _cfg({
        "device_id": "x", "calendars": ["calendar.trips"], "view": "three_months", "start": "2026-06-01",
        "labels": {"madison": "Camping", "dove tree": "Camping"},
    })
    data, _, _ = await calendar_view.async_build_data(hass, call, dt.date(2026, 6, 1))
    assert [(b.start, b.end, b.label) for b in data.bands] == [(dt.date(2026, 6, 1), dt.date(2026, 6, 5), "Camping")]


async def test_titles_shown_as_named(hass: HomeAssistant, fake_calendars) -> None:
    EVENTS["calendar.raw"] = [
        {"start": "2026-07-01T18:00:00-06:00", "end": "2026-07-01T19:00:00-06:00", "summary": "Reservation at One Legged Magpie"},
        {"start": "2026-07-02T08:00:00-06:00", "end": "2026-07-02T09:00:00-06:00", "summary": "Dr Breetz"},
        {"start": "2026-07-03T08:00:00-06:00", "end": "2026-07-03T09:00:00-06:00", "summary": "Massage"},
        {"start": "2026-07-03T09:00:00-06:00", "end": "2026-07-03T10:00:00-06:00", "summary": "Massage appointment"},
    ]
    call = _cfg({
        "device_id": "x", "calendars": ["calendar.raw"], "view": "three_months", "start": "2026-07-01"})
    data, _, _ = await calendar_view.async_build_data(hass, call, dt.date(2026, 7, 1))
    assert data.items[dt.date(2026, 7, 1)][0].text == "Reservation at One Legged Magpie"
    assert data.items[dt.date(2026, 7, 2)][0].text == "Dr Breetz"
    assert [i.text for i in data.items[dt.date(2026, 7, 3)]] == ["Massage", "Massage appointment"]


async def test_private_calendar_and_legend(hass: HomeAssistant, fake_calendars) -> None:
    hass.states.async_set("calendar.home", "off", {"friendly_name": "Nathan"})
    hass.states.async_set("calendar.kid", "off", {"friendly_name": "Patience Personal"})
    call = _cfg({
        "device_id": "x", "calendars": ["calendar.home", "calendar.kid"], "private_calendars": ["calendar.kid"],
        "view": "three_months", "start": "2026-05-01",
    })
    data, _, _ = await calendar_view.async_build_data(hass, call, dt.date(2026, 5, 1))
    texts = [i.text for i in data.items[dt.date(2026, 5, 4)]]
    assert "Patience busy" in texts and "Soccer" not in texts
    assert data.items[dt.date(2026, 5, 5)][0].text == "Dr Smith"  # shown as named
    assert [e[0] for e in data.legend] == ["Nathan", "Patience Personal"]


async def test_calendar_colours(hass: HomeAssistant, fake_calendars) -> None:
    from custom_components.emdx.calendar_render import BLUE, GREEN, PURPLE

    hass.states.async_set("calendar.home", "off", {"friendly_name": "Nathan"})
    hass.states.async_set("calendar.kid", "off", {"friendly_name": "Sage"})
    call = _cfg({
        "device_id": "x", "calendars": ["calendar.home", "calendar.kid"], "view": "three_months",
        "start": "2026-05-01", "colors": {"calendar.kid": "purple", "calendar.home": "green_outline"},
        "holiday_calendar": "calendar.holidays", "holiday_color": "blue",
    })
    data, _, _ = await calendar_view.async_build_data(hass, call, dt.date(2026, 5, 1))
    assert data.legend == [("Nathan", GREEN, True), ("Sage", PURPLE, False)]
    assert (data.holiday_color, data.holiday_outline) == (BLUE, False)
    item = data.items[dt.date(2026, 5, 5)][0]
    assert item.color == GREEN and item.outline


def test_lanes_stack_overlapping_bands() -> None:
    from custom_components.emdx.calendar_render import _lanes

    week = [dt.date(2026, 12, 20) + dt.timedelta(days=i) for i in range(7)]
    bands = [Band(dt.date(2026, 12, 20), dt.date(2026, 12, 26), "Closed"),
             Band(dt.date(2026, 12, 18), dt.date(2026, 12, 21), "Away"),
             Band(dt.date(2026, 12, 24), dt.date(2026, 12, 25), "Trip")]
    lanes = {band.label: (lane, a, b) for lane, a, b, band in _lanes(week, 12, bands)}
    assert lanes["Closed"] == (0, 0, 6)
    assert lanes["Away"] == (1, 0, 1)
    assert lanes["Trip"] == (1, 4, 5)  # reuses the free lane


def test_shared_event_keeps_both_colours() -> None:
    from custom_components.emdx.calendar_render import RED, YELLOW
    from custom_components.emdx.calendar_view import _share

    kept, other = Item("Kitchen Party", RED), Item("Kitchen Party", YELLOW)
    _share(kept, other)
    _share(kept, other)  # once only
    assert kept.also == [(YELLOW, False)]
    # Drawing a shared bubble works for items and bands
    data = CalendarData(items={dt.date(2026, 5, 4): [kept]},
                        bands=[Band(dt.date(2026, 5, 6), dt.date(2026, 5, 8), "Trip", RED, also=[(YELLOW, False)])])
    assert render(data, first_month=dt.date(2026, 5, 1), months=3, today=dt.date(2026, 5, 1),
                  portrait=True, show_times=False)


async def test_dots_and_weather(hass: HomeAssistant, fake_calendars) -> None:
    from homeassistant.core import SupportsResponse

    from custom_components.emdx.calendar_render import BLUE, GREEN

    async def forecasts(call):
        return {"weather.home": {"forecast": [
            {"datetime": f"2026-05-{d:02d}T18:00:00+00:00", "condition": "rainy", "temperature": 60 + d, "templow": 40}
            for d in range(1, 12)]}}

    hass.services.async_register("weather", "get_forecasts", forecasts, supports_response=SupportsResponse.ONLY)
    cfg = {"calendars": ["calendar.home"], "view": "three_months", "start": dt.date(2026, 5, 1),
           "dot_calendars": ["calendar.home", "calendar.kid"], "dot_colors": {"calendar.home": "green", "calendar.kid": "blue"},
           "weather": "weather.home"}
    data, _, _ = await calendar_view.async_build_data(hass, cfg, dt.date(2026, 5, 3))
    assert data.dots[dt.date(2026, 5, 4)] == [GREEN, BLUE]
    assert data.dots[dt.date(2026, 5, 16)] == [GREEN]  # every day of a multi-day event
    assert sorted(data.weather) == [dt.date(2026, 5, 3) + dt.timedelta(days=i) for i in range(7)]
    assert data.weather[dt.date(2026, 5, 3)] == ("rainy", 63, 40)
    assert render(data, first_month=dt.date(2026, 5, 1), months=3, today=dt.date(2026, 5, 3),
                  portrait=True, show_times=False)


def test_page_fills_use_panel_inks() -> None:
    """Fills are exact inks; purple becomes a red/blue checkerboard."""
    import io

    from custom_components.emdx.calendar_render import BLACK, BLUE, GREEN, LOOKS, PURPLE, RED, WHITE, YELLOW

    data = CalendarData(items={dt.date(2026, 5, 4): [Item("Kitchen Party", RED, "6p")]},
                        bands=[Band(dt.date(2026, 5, 6), dt.date(2026, 5, 8), "Trip", PURPLE)],
                        dots={dt.date(2026, 5, 5): [GREEN]}, legend=[("A", RED), ("B", PURPLE), ("C", GREEN, "dot")])
    png = render(data, first_month=dt.date(2026, 5, 1), months=3, today=dt.date(2026, 5, 2),
                 portrait=True, show_times=True)
    img = Image.open(io.BytesIO(png)).convert("RGB")
    colors = {c for _n, c in img.getcolors(1 << 20)}
    assert {BLACK, WHITE, RED, BLUE, GREEN} <= colors and PURPLE not in colors  # purple became red + blue
    look = render(data, first_month=dt.date(2026, 5, 1), months=3, today=dt.date(2026, 5, 2),
                  portrait=True, show_times=True, preview=True)
    look_colors = {c for _n, c in Image.open(io.BytesIO(look)).convert("RGB").getcolors(1 << 20)}
    assert LOOKS[WHITE] in look_colors and WHITE not in look_colors and YELLOW not in {RED} and RED not in look_colors


async def test_todo_lists(hass: HomeAssistant, fake_calendars) -> None:
    from homeassistant.core import SupportsResponse

    calls = []

    async def get_items(call):
        calls.append(dict(call.data))
        return {
            "todo.my_tasks": {"items": [
                {"summary": "Make Pmnt to Student Loan", "status": "needs_action", "due": "2026-04-19"},
                {"summary": "Order cards", "status": "needs_action", "due": "2026-05-08"},
                {"summary": "Return library books", "status": "needs_action"}]},
            "todo.groceries": {"items": [{"summary": "Oat Milk", "status": "needs_action"}]},
        }

    hass.services.async_register("todo", "get_items", get_items, supports_response=SupportsResponse.ONLY)
    hass.states.async_set("todo.my_tasks", "3", {"friendly_name": "My tasks"})
    hass.states.async_set("todo.groceries", "1", {"friendly_name": "Groceries"})
    cfg = {"calendars": ["calendar.home"], "view": "three_months", "start": dt.date(2026, 5, 1),
           "todo_lists": ["todo.my_tasks", "todo.groceries"]}
    data, _, _ = await calendar_view.async_build_data(hass, cfg, dt.date(2026, 5, 3))
    assert calls[0]["status"] == ["needs_action"]
    assert data.tasks == [("My tasks", "Make Pmnt to Student Loan", "! 4/19"), ("My tasks", "Order cards", "5/8"),
                          ("My tasks", "Return library books", ""), ("Groceries", "Oat Milk", "")]
    # Overdue on today, dated on its day, first on the day
    assert data.items[dt.date(2026, 5, 3)][0].text == "Make Pmnt to Student Loan" and data.items[dt.date(2026, 5, 3)][0].task
    assert data.items[dt.date(2026, 5, 8)][0].task
    assert data.task_lists == ["My tasks", "Groceries"]
    assert render(data, first_month=dt.date(2026, 5, 1), months=3, today=dt.date(2026, 5, 3),
                  portrait=True, show_times=True)
