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
