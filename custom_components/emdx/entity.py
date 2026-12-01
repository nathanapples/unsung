"""Base entity."""
from __future__ import annotations

from homeassistant.const import CONF_HOST
from homeassistant.helpers.device_registry import CONNECTION_NETWORK_MAC, DeviceInfo
from homeassistant.helpers.update_coordinator import CoordinatorEntity

from .const import CONF_MAC, CONF_SERIAL, DOMAIN, MANUFACTURER
from .coordinator import EMDXCoordinator


class EMDXEntity(CoordinatorEntity[EMDXCoordinator]):
    _attr_has_entity_name = True

    def __init__(self, coordinator: EMDXCoordinator, key: str) -> None:
        super().__init__(coordinator)
        entry = coordinator.config_entry
        uid = entry.unique_id or entry.entry_id
        self._attr_unique_id = f"{uid}_{key}"
        self._attr_translation_key = key
        mac = entry.data.get(CONF_MAC)
        self._attr_device_info = DeviceInfo(
            identifiers={(DOMAIN, uid)},
            connections={(CONNECTION_NETWORK_MAC, mac.lower())} if mac else set(),
            manufacturer=MANUFACTURER,
            model="Color E-Paper EMDX",
            name=entry.title,
            serial_number=entry.data.get(CONF_SERIAL),
            sw_version=entry.data.get("sw_version"),
            configuration_url=None,
        )
        self._host = entry.data[CONF_HOST]

    @property
    def available(self) -> bool:
        # Keep last-known values visible while the panel sleeps.
        return True
