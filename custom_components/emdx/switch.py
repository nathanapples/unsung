"""Switches: network standby, sleep right after new content, button lock, USB lock."""
from __future__ import annotations

from homeassistant.components.switch import SwitchEntity
from homeassistant.const import EntityCategory

from .entity import EMDXEntity

SWITCHES = {
    # key: (state attr, setter)
    "network_standby": ("network_standby", "set_network_standby"),
    "sleep_after_content": ("immediate_sleep", "set_immediate_sleep"),
    "button_lock": ("button_lock", "set_button_lock"),
    "usb_lock": ("usb_lock", "set_usb_lock"),
}


async def async_setup_entry(hass, entry, async_add_entities) -> None:
    coord = entry.runtime_data
    async_add_entities(EMDXSwitch(coord, key) for key in SWITCHES)


class EMDXSwitch(EMDXEntity, SwitchEntity):
    _attr_entity_category = EntityCategory.CONFIG

    def __init__(self, coord, key: str) -> None:
        super().__init__(coord, key)
        self._state_attr, self._setter = SWITCHES[key]

    @property
    def is_on(self):
        return getattr(self.coordinator.data, self._state_attr)

    async def async_turn_on(self, **kwargs) -> None:
        await self.coordinator.async_apply(self._setter, True, attr=self._state_attr, value=True)

    async def async_turn_off(self, **kwargs) -> None:
        await self.coordinator.async_apply(self._setter, False, attr=self._state_attr, value=False)
