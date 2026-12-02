"""The panel's built-in calendar page: redrawn on a schedule from the panel's options."""
from __future__ import annotations

import logging
from datetime import timedelta
from typing import Any

from homeassistant.core import CALLBACK_TYPE, HomeAssistant, callback
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers.event import async_call_later, async_track_time_interval
from homeassistant.helpers.start import async_at_started

from .calendar_view import async_render_page
from .const import (
    CONF_CAL_COLORS,
    CONF_CAL_ENABLED,
    CONF_HOLIDAY_COLOR,
    CONF_CAL_HOURS,
    CONF_CALENDARS,
    CONF_HOLIDAY_CALENDAR,
    CONF_PRIVATE_CALENDARS,
    CONF_VIEW,
    DEFAULT_CAL_HOURS,
)

_LOGGER = logging.getLogger(__name__)


def page_config(options: dict[str, Any]) -> dict[str, Any] | None:
    """Calendar page settings from the panel's options, or None if it's off."""
    if not options.get(CONF_CAL_ENABLED) or not options.get(CONF_CALENDARS):
        return None
    return {
        "calendars": list(options[CONF_CALENDARS]),
        "private_calendars": list(options.get(CONF_PRIVATE_CALENDARS) or []),
        "holiday_calendar": options.get(CONF_HOLIDAY_CALENDAR) or None,
        "view": options.get(CONF_VIEW, "year"),
        "colors": dict(options.get(CONF_CAL_COLORS) or {}),
        "holiday_color": options.get(CONF_HOLIDAY_COLOR) or "red_outline",
    }


class CalendarPage:
    def __init__(self, hass: HomeAssistant, coordinator, cfg: dict[str, Any], hours: float) -> None:
        self.hass = hass
        self.coordinator = coordinator
        self.cfg = cfg
        self.hours = hours
        self.last_error: str | None = None
        self._unsubs: list[CALLBACK_TYPE] = []

    @callback
    def async_start(self) -> None:
        self._unsubs.append(
            async_track_time_interval(self.hass, self._tick, timedelta(hours=self.hours), name="emdx calendar page")
        )

        @callback
        def _started(_hass: HomeAssistant) -> None:
            # Give calendar integrations a moment to load their events after startup.
            self._unsubs.append(async_call_later(self.hass, 60, self._tick))

        self._unsubs.append(async_at_started(self.hass, _started))

    @callback
    def async_stop(self) -> None:
        while self._unsubs:
            self._unsubs.pop()()

    async def _tick(self, _now=None) -> None:
        try:
            await self.async_update()
        except HomeAssistantError as err:
            _LOGGER.warning("Calendar page for %s not updated: %s", self.coordinator.config_entry.title, err)

    async def async_update(self, force: bool = False) -> dict[str, Any]:
        cfg = dict(self.cfg)
        try:
            png = await async_render_page(self.hass, cfg, portrait=bool(self.coordinator.data.portrait))
            result = await self.coordinator.async_push_png(png, force=force, wait=0)
        except HomeAssistantError as err:
            self.last_error = str(err)
            raise
        self.last_error = None
        return result
