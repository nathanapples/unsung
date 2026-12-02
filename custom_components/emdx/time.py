"""Daily screen refresh: when the panel does its daily full redraw."""
from __future__ import annotations

import datetime as dt

from homeassistant.components.time import TimeEntity
from homeassistant.const import EntityCategory

from .entity import EMDXEntity


async def async_setup_entry(hass, entry, async_add_entities) -> None:
    async_add_entities([DailyRefreshTime(entry.runtime_data)])


class DailyRefreshTime(EMDXEntity, TimeEntity):
    _attr_entity_category = EntityCategory.CONFIG

    def __init__(self, coord) -> None:
        super().__init__(coord, "daily_refresh")

    @property
    def native_value(self):
        value = self.coordinator.data.daily_refresh
        if not value or not (0 <= value[0] < 24 and 0 <= value[1] < 60):
            return None
        return dt.time(value[0], value[1])

    async def async_set_value(self, value: dt.time) -> None:
        await self.coordinator.async_apply(
            "set_daily_refresh", value.hour, value.minute, attr="daily_refresh", value=(value.hour, value.minute)
        )
