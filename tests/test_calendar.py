"""show_calendar: events from calendar entities -> rendered page -> panel."""
from __future__ import annotations

import datetime as dt
import io

import pytest
from PIL import Image

from homeassistant.core import HomeAssistant, SupportsResponse
from homeassistant.helpers import device_registry as dr

from custom_components.emdx import calendar_view
from custom_components.emdx.calendar_render import CalendarData, Band, Item, render
from custom_components.emdx.const import DOMAIN

from .fake_panel import FakePanel
from .test_emdx import _setup

EVENTS = {
    "calendar.home": [
        {"start": "2026-05-14", "end": "2026-05-18", "summary": "Camping trip"},
        {"start": "2026-05-13", "end": "2026-05-20", "summary": "Jillian visit"},
        {"start": "2026-05-04T18:00:00-06:00", "end": "2026-05-04T20:00:00-06:00", "summary": "Kitchen Party"},
        {"start": "2026-05-05T08:30:00-06:00", "end": "2026-05-05T09:00:00-06:00", "summary": "Dr Smith"},
        {"start": "2026-05-06T09:00:00-06:00", "end": "2026-05-06T09:30:00-06:00", "summary": "Pay credit card"},
        {"start": "2026-05-07", "end": "2026-05-08", "summary": "Garden day"},
    ],
    "calendar.kid": [{"start": "2026-05-04T15:00:00-06:00", "end": "2026-05-04T16:00:00-06:00", "summary": "Soccer"}],
    "calendar.holidays": [
        {"start": "2026-05-25", "end": "2026-05-26", "summary": "Memorial Day", "description": "Public holiday"},
        {"start": "2026-05-10", "end": "2026-05-11", "summary": "Mother's Day", "description": "Observance\nTo hide..."},
    ],
}


@pytest.fixture(autouse=True)
def auto_enable(enable_custom_integrations, mock_bluetooth):
    yield


@pytest.fixture
async def panel(socket_enabled):
    p = FakePanel()
    await p.start()
    yield p
    await p.stop()


@pytest.fixture
def fake_calendars(hass: HomeAssistant):
    calls = []

    async def get_events(call):
        calls.append(dict(call.data))
        return {eid: {"events": EVENTS.get(eid, [])} for eid in call.data["entity_id"]}

    hass.services.async_register("calendar", "get_events", get_events, supports_response=SupportsResponse.ONLY)
    return calls


async def test_build_data_rules(hass: HomeAssistant, fake_calendars) -> None:
    await hass.config.async_set_time_zone("America/Denver")
    call = calendar_view.SHOW_CALENDAR_SCHEMA({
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


async def test_show_calendar_end_to_end(hass: HomeAssistant, panel: FakePanel, fake_calendars) -> None:
    await _setup(hass)
    device = dr.async_get(hass).async_get_device(identifiers={(DOMAIN, "SERIAL0001")})
    resp = await hass.services.async_call(DOMAIN, "show_calendar", {
        "device_id": device.id, "calendars": ["calendar.home"], "view": "year", "start": "2026-01-01",
        "holiday_calendar": "calendar.holidays", "wait": 0,
    }, blocking=True, return_response=True)
    assert len(panel.download_urls) == 1
    # Same call again: identical page, identical id, so the panel is not made to redraw for nothing
    await hass.services.async_call(DOMAIN, "show_calendar", {
        "device_id": device.id, "calendars": ["calendar.home"], "view": "year", "start": "2026-01-01",
        "holiday_calendar": "calendar.holidays", "wait": 0,
    }, blocking=True)
    ids = [u.rsplit("/", 1)[1] for u in panel.download_urls]
    assert ids[0] == ids[1]
    assert list(resp["panels"].values())[0]["manifest_url"] == panel.download_urls[0]


async def test_same_label_bands_merge(hass: HomeAssistant, fake_calendars) -> None:
    EVENTS["calendar.trips"] = [
        {"start": "2026-06-01", "end": "2026-06-04", "summary": "Stay at Madison"},
        {"start": "2026-06-03", "end": "2026-06-06", "summary": "Stay at Dove Tree"},
    ]
    call = calendar_view.SHOW_CALENDAR_SCHEMA({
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
    call = calendar_view.SHOW_CALENDAR_SCHEMA({
        "device_id": "x", "calendars": ["calendar.raw"], "view": "three_months", "start": "2026-07-01"})
    data, _, _ = await calendar_view.async_build_data(hass, call, dt.date(2026, 7, 1))
    assert data.items[dt.date(2026, 7, 1)][0].text == "Reservation at One Legged Magpie"
    assert data.items[dt.date(2026, 7, 2)][0].text == "Dr Breetz"
    assert [i.text for i in data.items[dt.date(2026, 7, 3)]] == ["Massage", "Massage appointment"]


async def test_private_calendar_and_legend(hass: HomeAssistant, fake_calendars) -> None:
    hass.states.async_set("calendar.home", "off", {"friendly_name": "Nathan"})
    hass.states.async_set("calendar.kid", "off", {"friendly_name": "Patience Personal"})
    call = calendar_view.SHOW_CALENDAR_SCHEMA({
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
    call = calendar_view.SHOW_CALENDAR_SCHEMA({
        "device_id": "x", "calendars": ["calendar.home", "calendar.kid"], "view": "three_months",
        "start": "2026-05-01", "colors": {"calendar.kid": "purple", "calendar.home": "green_outline"},
        "holiday_calendar": "calendar.holidays", "holiday_color": "blue",
    })
    data, _, _ = await calendar_view.async_build_data(hass, call, dt.date(2026, 5, 1))
    assert data.legend == [("Nathan", GREEN, True), ("Sage", PURPLE, False)]
    assert (data.holiday_color, data.holiday_outline) == (BLUE, False)
    item = data.items[dt.date(2026, 5, 5)][0]
    assert item.color == GREEN and item.outline


async def test_calendar_page_options_schedule_and_button(
    hass: HomeAssistant, panel: FakePanel, fake_calendars, freezer
) -> None:
    from pytest_homeassistant_custom_component.common import async_fire_time_changed

    entry = await _setup(hass)
    # Panel options -> Calendar page
    result = await hass.config_entries.options.async_init(entry.entry_id)
    assert result["type"] == "menu" and set(result["menu_options"]) == {"calendar", "panel"}
    result = await hass.config_entries.options.async_configure(result["flow_id"], {"next_step_id": "calendar"})
    assert result["step_id"] == "calendar"
    bad = await hass.config_entries.options.async_configure(result["flow_id"], {"calendar_enabled": True, "calendars": [],
        "view": "year", "calendar_hours": 6})
    assert bad["errors"] == {"calendars": "no_calendars"}
    result = await hass.config_entries.options.async_configure(bad["flow_id"], {
        "calendar_enabled": True, "calendars": ["calendar.home"], "holiday_calendar": "calendar.holidays",
        "view": "three_months", "calendar_hours": 6,
    })
    assert result["step_id"] == "calendar_colors"
    result = await hass.config_entries.options.async_configure(result["flow_id"], {
        "Home": "purple", "holiday_color": "blue",
    })
    assert result["type"] == "create_entry"
    await hass.async_block_till_done()
    entry = hass.config_entries.async_get_entry(entry.entry_id)
    assert entry.options["base_url"] == "http://127.0.0.1:8123"  # panel options kept
    assert entry.options["calendar_colors"] == {"calendar.home": "purple"}
    assert entry.options["holiday_color"] == "blue"
    coord = entry.runtime_data
    assert coord.calendar_page is not None and coord.calendar_page.hours == 6

    # Button: update now
    buttons = [s.entity_id for s in hass.states.async_all("button") if s.entity_id.endswith("_update_calendar")]
    assert buttons
    await hass.services.async_call("button", "press", {"entity_id": buttons[0]}, blocking=True)
    assert len(panel.download_urls) == 1
    assert fake_calendars[-1]["entity_id"] == ["calendar.home", "calendar.holidays"]

    # Schedule: a first run shortly after setup, then every 6 hours by itself
    calls_before = len(fake_calendars)
    freezer.tick(dt.timedelta(seconds=61))
    async_fire_time_changed(hass)
    await hass.async_block_till_done()
    assert len(fake_calendars) == calls_before + 1
    freezer.tick(dt.timedelta(hours=6))
    async_fire_time_changed(hass)
    await hass.async_block_till_done()
    assert len(fake_calendars) == calls_before + 2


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
