"""Entities for each calendar page: on its own device, linked under the panel."""
from __future__ import annotations

from homeassistant.components.button import ButtonEntity
from homeassistant.components.image import ImageEntity
from homeassistant.components.sensor import SensorDeviceClass, SensorEntity
from homeassistant.core import callback
from homeassistant.helpers.device_registry import DeviceInfo
from homeassistant.helpers.dispatcher import async_dispatcher_connect
from homeassistant.helpers.entity import Entity

from .calendar_page import CalendarPage
from .const import DOMAIN


class CalendarEntity(Entity):
    _attr_has_entity_name = True
    _attr_should_poll = False

    def __init__(self, page: CalendarPage, key: str) -> None:
        self.page = page
        sid = page.subentry.subentry_id
        self._attr_unique_id = f"{sid}_{key}"
        self._attr_translation_key = f"calendar_{key}"
        self._attr_device_info = DeviceInfo(
            identifiers={(DOMAIN, f"calendar_{sid}")},
            name=page.subentry.title,
            manufacturer="Unsung",
            model="Calendar page",
            via_device=(DOMAIN, page.coord.config_entry.unique_id or page.coord.config_entry.entry_id),
        )

    async def async_added_to_hass(self) -> None:
        self.async_on_remove(async_dispatcher_connect(self.hass, self.page.signal, self._changed))

    @callback
    def _changed(self) -> None:
        self.async_write_ha_state()


class CalendarUpdateButton(CalendarEntity, ButtonEntity):
    _attr_icon = "mdi:calendar-refresh"

    async def async_press(self) -> None:
        await self.page.async_update(force=True)


class CalendarSentSensor(CalendarEntity, SensorEntity):
    _attr_device_class = SensorDeviceClass.TIMESTAMP
    _attr_icon = "mdi:calendar-check"

    @property
    def native_value(self):
        return self.page.sent

    @property
    def extra_state_attributes(self):
        return {"last_drawn": self.page.drawn, "problem": self.page.error}


class CalendarPreview(CalendarEntity, ImageEntity):
    _attr_content_type = "image/png"

    def __init__(self, page: CalendarPage, key: str) -> None:
        CalendarEntity.__init__(self, page, key)
        ImageEntity.__init__(self, page.hass)

    @property
    def image_last_updated(self):
        return self.page.drawn

    async def async_image(self) -> bytes | None:
        return self.page.png


def add_calendar_entities(coord, async_add_entities, cls, key: str) -> None:
    """Add one entity of this kind per calendar page, each under its own subentry."""
    for sid, page in coord.calendar_pages.items():
        async_add_entities([cls(page, key)], config_subentry_id=sid)
