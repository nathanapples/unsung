"""The Samsung app's picture adjustments (used in the Custom picture mode)."""
from __future__ import annotations

from homeassistant.components.number import NumberEntity, NumberMode
from homeassistant.const import EntityCategory

from .entity import EMDXEntity
from .mdc import PICTURE_RANGES


async def async_setup_entry(hass, entry, async_add_entities) -> None:
    coord = entry.runtime_data
    async_add_entities(PictureNumber(coord, key) for key in PICTURE_RANGES)


class PictureNumber(EMDXEntity, NumberEntity):
    _attr_entity_category = EntityCategory.CONFIG
    _attr_mode = NumberMode.SLIDER
    _attr_native_step = 1

    def __init__(self, coord, key: str) -> None:
        super().__init__(coord, key)
        self._key = key
        self._attr_native_min_value, self._attr_native_max_value = PICTURE_RANGES[key]

    @property
    def native_value(self):
        return getattr(self.coordinator.data, self._key)

    async def async_set_native_value(self, value: float) -> None:
        v = int(round(value))
        await self.coordinator.async_apply(f"set_{self._key}", v, attr=self._key, value=v)
