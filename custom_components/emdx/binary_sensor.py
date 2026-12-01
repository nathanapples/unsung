"""Binary sensors: awake (reachable over MDC) and charging."""
from __future__ import annotations

from homeassistant.components.binary_sensor import BinarySensorDeviceClass, BinarySensorEntity
from homeassistant.const import EntityCategory

from .entity import EMDXEntity


async def async_setup_entry(hass, entry, async_add_entities) -> None:
    coord = entry.runtime_data
    async_add_entities([AwakeSensor(coord), ChargingSensor(coord)])


class AwakeSensor(EMDXEntity, BinarySensorEntity):
    _attr_device_class = BinarySensorDeviceClass.CONNECTIVITY
    _attr_entity_category = EntityCategory.DIAGNOSTIC

    def __init__(self, coord) -> None:
        super().__init__(coord, "awake")

    @property
    def is_on(self):
        return self.coordinator.data.awake

    @property
    def extra_state_attributes(self):
        return {"last_seen": self.coordinator.data.last_seen}


class ChargingSensor(EMDXEntity, BinarySensorEntity):
    _attr_device_class = BinarySensorDeviceClass.BATTERY_CHARGING
    _attr_entity_category = EntityCategory.DIAGNOSTIC

    def __init__(self, coord) -> None:
        super().__init__(coord, "charging")

    @property
    def is_on(self):
        return self.coordinator.data.charging
