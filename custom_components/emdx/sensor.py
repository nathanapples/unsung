"""Sensors: battery level, power source, last image delivered."""
from __future__ import annotations

from homeassistant.components.sensor import SensorDeviceClass, SensorEntity, SensorStateClass
from homeassistant.const import PERCENTAGE, EntityCategory

from .entity import EMDXEntity


async def async_setup_entry(hass, entry, async_add_entities) -> None:
    coord = entry.runtime_data
    async_add_entities([BatterySensor(coord), PowerSourceSensor(coord), LastImageSensor(coord)])
    from .calendar_entities import CalendarSentSensor, add_calendar_entities

    add_calendar_entities(entry.runtime_data, async_add_entities, CalendarSentSensor, "sent")


class BatterySensor(EMDXEntity, SensorEntity):
    _attr_device_class = SensorDeviceClass.BATTERY
    _attr_native_unit_of_measurement = PERCENTAGE
    _attr_state_class = SensorStateClass.MEASUREMENT

    def __init__(self, coord) -> None:
        super().__init__(coord, "battery")

    @property
    def native_value(self):
        return self.coordinator.data.battery


class PowerSourceSensor(EMDXEntity, SensorEntity):
    _attr_device_class = SensorDeviceClass.ENUM
    _attr_options = ["battery", "usb", "ac", "wireless"]
    _attr_entity_category = EntityCategory.DIAGNOSTIC

    def __init__(self, coord) -> None:
        super().__init__(coord, "power_source")

    @property
    def native_value(self):
        return self.coordinator.data.power_source


class LastImageSensor(EMDXEntity, SensorEntity):
    _attr_device_class = SensorDeviceClass.TIMESTAMP

    def __init__(self, coord) -> None:
        super().__init__(coord, "last_image")

    @property
    def native_value(self):
        cur = self.coordinator.current
        return cur.delivered_at if cur else None

    @property
    def extra_state_attributes(self):
        cur = self.coordinator.current
        return {"file_id": cur.file_id if cur else None, "sent_at": self.coordinator.last_image_at}
