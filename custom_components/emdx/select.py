"""Selects: orientation, auto sleep, background colour, content source."""
from __future__ import annotations

from homeassistant.components.select import SelectEntity
from homeassistant.const import EntityCategory

from .const import SLEEP_OPTIONS
from .entity import EMDXEntity
from .mdc import BG_COLORS, CONTENT_PLAYERS


async def async_setup_entry(hass, entry, async_add_entities) -> None:
    coord = entry.runtime_data
    async_add_entities([OrientationSelect(coord), SleepSelect(coord), BackgroundSelect(coord), SourceSelect(coord)])


class OrientationSelect(EMDXEntity, SelectEntity):
    _attr_options = ["landscape", "portrait"]
    _attr_entity_category = EntityCategory.CONFIG

    def __init__(self, coord) -> None:
        super().__init__(coord, "orientation")

    @property
    def current_option(self):
        p = self.coordinator.data.portrait
        return None if p is None else ("portrait" if p else "landscape")

    async def async_select_option(self, option: str) -> None:
        portrait = option == "portrait"
        await self.coordinator.async_apply("set_portrait", portrait, attr="portrait", value=portrait)


class SleepSelect(EMDXEntity, SelectEntity):
    """How long the panel stays awake after waking or new content."""

    _attr_entity_category = EntityCategory.CONFIG

    def __init__(self, coord) -> None:
        super().__init__(coord, "auto_sleep")
        self._attr_options = list(SLEEP_OPTIONS)

    @property
    def current_option(self):
        minutes = self.coordinator.data.sleep_minutes
        for key, value in SLEEP_OPTIONS.items():
            if value == minutes:
                return key
        return None

    @property
    def extra_state_attributes(self):
        return {"minutes": self.coordinator.data.sleep_minutes}

    async def async_select_option(self, option: str) -> None:
        minutes = SLEEP_OPTIONS[option]
        await self.coordinator.async_apply("set_sleep_time", minutes, attr="sleep_minutes", value=minutes)


class BackgroundSelect(EMDXEntity, SelectEntity):
    _attr_options = list(BG_COLORS)
    _attr_entity_category = EntityCategory.CONFIG

    def __init__(self, coord) -> None:
        super().__init__(coord, "background_color")

    @property
    def current_option(self):
        return self.coordinator.data.background_color

    async def async_select_option(self, option: str) -> None:
        await self.coordinator.async_apply("set_background_color", option, attr="background_color", value=option)


class SourceSelect(EMDXEntity, SelectEntity):
    """Must be 'mobile' for images sent from Home Assistant to show."""

    _attr_options = list(CONTENT_PLAYERS.values())
    _attr_entity_category = EntityCategory.CONFIG

    def __init__(self, coord) -> None:
        super().__init__(coord, "content_source")

    @property
    def current_option(self):
        return self.coordinator.data.content_player

    async def async_select_option(self, option: str) -> None:
        await self.coordinator.async_apply("set_content_player", option, attr="content_player", value=option)
