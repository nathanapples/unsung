"""Buttons: wake, sleep now, resend last image, redraw screen, refresh screen preview."""
from __future__ import annotations

from homeassistant.components.button import ButtonEntity
from homeassistant.const import EntityCategory

from .entity import EMDXEntity

BUTTONS = {
    "wake": ("async_refresh_now", None),
    "sleep": ("async_sleep_now", None),
    "resend": ("async_resend", None),
    "redraw": ("async_redraw_screen", None),
    "refresh_screen": ("async_request_screen", EntityCategory.DIAGNOSTIC),
}


async def async_setup_entry(hass, entry, async_add_entities) -> None:
    coord = entry.runtime_data
    async_add_entities(EMDXButton(coord, key) for key in BUTTONS)
    from .calendar_entities import CalendarUpdateButton, add_calendar_entities

    add_calendar_entities(entry.runtime_data, async_add_entities, CalendarUpdateButton, "update")


class EMDXButton(EMDXEntity, ButtonEntity):
    def __init__(self, coord, key: str) -> None:
        super().__init__(coord, key)
        self._method, self._attr_entity_category = BUTTONS[key]

    async def async_press(self) -> None:
        await getattr(self.coordinator, self._method)()
