import pytest

from homeassistant.core import HomeAssistant, SupportsResponse

pytest_plugins = ["pytest_homeassistant_custom_component"]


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


@pytest.fixture
def fake_calendars(hass: HomeAssistant):
    calls = []

    async def get_events(call):
        calls.append(dict(call.data))
        return {eid: {"events": EVENTS.get(eid, [])} for eid in call.data["entity_id"]}

    hass.services.async_register("calendar", "get_events", get_events, supports_response=SupportsResponse.ONLY)
    return calls


