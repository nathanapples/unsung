"""Buttons: wake, sleep now, resend last image, refresh screen preview."""
from __future__ import annotations

from homeassistant.components.button import ButtonEntity
from homeassistant.const import EntityCategory

from .entity import EMDXEntity

BUTTONS = {
    "wake": ("async_refresh_now", None),
    "sleep": ("async_sleep_now", None),
    "resend": ("async_resend", None),
    "refresh_screen": ("async_request_screen", EntityCategory.DIAGNOSTIC),
    "update_calendar": ("async_update_calendar", None),
}


async def async_setup_entry(hass, entry, async_add_entities) -> None:
    coord = entry.runtime_data
    keys = [k for k in BUTTONS if k != "update_calendar" or coord.calendar_page is not None]
    async_add_entities(EMDXButton(coord, key) for key in keys)


class EMDXButton(EMDXEntity, ButtonEntity):
    def __init__(self, coord, key: str) -> None:
        super().__init__(coord, key)
        self._method, self._attr_entity_category = BUTTONS[key]

    async def async_press(self) -> None:
        await getattr(self.coordinator, self._method)()
