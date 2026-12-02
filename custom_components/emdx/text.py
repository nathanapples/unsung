"""The panel's own name (what the Samsung app calls it)."""
from __future__ import annotations

from homeassistant.components.text import TextEntity
from homeassistant.const import EntityCategory

from .entity import EMDXEntity


async def async_setup_entry(hass, entry, async_add_entities) -> None:
    async_add_entities([PanelName(entry.runtime_data)])


class PanelName(EMDXEntity, TextEntity):
    _attr_entity_category = EntityCategory.CONFIG
    _attr_native_max = 32

    def __init__(self, coord) -> None:
        super().__init__(coord, "panel_name")

    @property
    def native_value(self):
        return self.coordinator.data.name

    async def async_set_value(self, value: str) -> None:
        value = value.strip()
        await self.coordinator.async_apply("set_device_name", value, attr="name", value=value)
