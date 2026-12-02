"""Image entities: the last picture sent, and the panel's own screen capture."""
from __future__ import annotations

from homeassistant.components.image import ImageEntity
from homeassistant.core import callback

from .entity import EMDXEntity


async def async_setup_entry(hass, entry, async_add_entities) -> None:
    coord = entry.runtime_data
    async_add_entities([SentImage(hass, coord), ScreenImage(hass, coord)])
    from .calendar_entities import CalendarPreview, add_calendar_entities

    add_calendar_entities(entry.runtime_data, async_add_entities, CalendarPreview, "preview")


class _Base(EMDXEntity, ImageEntity):
    def __init__(self, hass, coord, key: str) -> None:
        EMDXEntity.__init__(self, coord, key)
        ImageEntity.__init__(self, hass)
        self._stamp = None

    @callback
    def _handle_coordinator_update(self) -> None:
        stamp = self._current_stamp()
        if stamp != self._stamp:
            self._stamp = stamp
            self._attr_image_last_updated = stamp
        super()._handle_coordinator_update()


class SentImage(_Base):
    _attr_content_type = "image/png"

    def __init__(self, hass, coord) -> None:
        super().__init__(hass, coord, "sent_image")
        self._attr_image_last_updated = coord.last_image_at

    def _current_stamp(self):
        return self.coordinator.last_image_at

    async def async_image(self) -> bytes | None:
        return self.coordinator.last_image_png


class ScreenImage(_Base):
    """What the panel reports it is showing (press 'Refresh screen preview')."""

    def __init__(self, hass, coord) -> None:
        super().__init__(hass, coord, "screen")

    def _current_stamp(self):
        return self.coordinator.screen_at

    @property
    def content_type(self) -> str:
        return self.coordinator.screen_content_type

    async def async_image(self) -> bytes | None:
        return self.coordinator.screen_image
