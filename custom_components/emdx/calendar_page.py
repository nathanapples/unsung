"""A calendar page (one per "Add calendar"): drawn from its settings, sent on a schedule."""
from __future__ import annotations

import hashlib
import logging
from datetime import datetime, timedelta
from typing import TYPE_CHECKING

from homeassistant.config_entries import ConfigSubentry
from homeassistant.core import CALLBACK_TYPE, HomeAssistant, callback
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers.dispatcher import async_dispatcher_send
from homeassistant.helpers.event import async_call_later, async_track_time_interval
from homeassistant.helpers.start import async_at_started
from homeassistant.util import dt as dt_util

from .calendar_view import async_render_page
from .calendar_render import (
    DEFAULT_FONT,
    DEFAULT_LETTER_SPACING,
    DEFAULT_TEXT_SIZE,
    DEFAULT_YELLOW_TEXT,
)
from .const import (
    CONF_FONT,
    CONF_LETTER_SPACING,
    CONF_YELLOW_TEXT,
    CONF_TEXT_SIZE,
    CONF_CALENDARS,
    CONF_COLORS,
    CONF_DOT_CALENDARS,
    CONF_DOT_COLORS,
    CONF_HOLIDAY_CALENDAR,
    CONF_HOLIDAY_COLOR,
    CONF_HOURS,
    CONF_PRIVATE_CALENDARS,
    CONF_TODO_LISTS,
    CONF_VIEW,
    CONF_WEATHER,
    DEFAULT_HOLIDAY_COLOR,
    DEFAULT_HOURS,
    DEFAULT_VIEW,
)

if TYPE_CHECKING:
    from .coordinator import EMDXCoordinator

_LOGGER = logging.getLogger(__name__)


class CalendarPage:
    """Draws the page, keeps it for the preview, and sends it to the panel when it changed."""

    def __init__(self, hass: HomeAssistant, coord: EMDXCoordinator, subentry: ConfigSubentry) -> None:
        self.hass = hass
        self.coord = coord
        self.subentry = subentry
        self.png: bytes | None = None
        self.drawn: datetime | None = None
        self.sent: datetime | None = None
        self.error: str | None = None
        self._sent_digest: str | None = None
        self._unsubs: list[CALLBACK_TYPE] = []

    @property
    def signal(self) -> str:
        return f"emdx_calendar_{self.subentry.subentry_id}"

    @callback
    def async_start(self) -> None:
        hours = float(self.subentry.data.get(CONF_HOURS, DEFAULT_HOURS))
        self._unsubs.append(
            async_track_time_interval(self.hass, self._tick, timedelta(hours=hours), name="unsung calendar")
        )
        # Saving sends a page right away; after a restart, wait a minute for calendars to load.
        delay = 2 if self.hass.is_running else 60

        @callback
        def _started(_hass: HomeAssistant) -> None:
            self._unsubs.append(async_call_later(self.hass, delay, self._tick))

        self._unsubs.append(async_at_started(self.hass, _started))

    @callback
    def async_stop(self) -> None:
        while self._unsubs:
            self._unsubs.pop()()

    async def _tick(self, _now=None) -> None:
        try:
            await self.async_update()
        except HomeAssistantError as err:
            _LOGGER.warning("%s not sent: %s", self.subentry.title, err)

    async def async_update(self, force: bool = False) -> None:
        """Draw the page and send it if it changed (or if forced)."""
        cfg = self.subentry.data
        try:
            page_cfg = {
                "calendars": list(cfg.get(CONF_CALENDARS) or []),
                "private_calendars": list(cfg.get(CONF_PRIVATE_CALENDARS) or []),
                "holiday_calendar": cfg.get(CONF_HOLIDAY_CALENDAR) or None,
                "view": cfg.get(CONF_VIEW, DEFAULT_VIEW),
                "colors": dict(cfg.get(CONF_COLORS) or {}),
                "holiday_color": cfg.get(CONF_HOLIDAY_COLOR) or DEFAULT_HOLIDAY_COLOR,
                "dot_calendars": list(cfg.get(CONF_DOT_CALENDARS) or []),
                "dot_colors": dict(cfg.get(CONF_DOT_COLORS) or {}),
                "weather": cfg.get(CONF_WEATHER) or None,
                "todo_lists": list(cfg.get(CONF_TODO_LISTS) or []),
                "font": cfg.get(CONF_FONT, DEFAULT_FONT),
                "text_size": cfg.get(CONF_TEXT_SIZE, DEFAULT_TEXT_SIZE),
                "letter_spacing": cfg.get(CONF_LETTER_SPACING, DEFAULT_LETTER_SPACING),
                "yellow_text": cfg.get(CONF_YELLOW_TEXT, DEFAULT_YELLOW_TEXT),
            }
            png, look = await async_render_page(
                self.hass, page_cfg, portrait=bool(self.coord.data.portrait), with_preview=True
            )
            self.drawn = dt_util.utcnow()
            # The preview is the same page drawn in the panel's real (duller) ink colours.
            self.png = look
            digest = hashlib.sha256(png).hexdigest()
            if force or digest != self._sent_digest:
                await self.coord.async_push_png(png, force=force, wait=0)
                self._sent_digest, self.sent = digest, dt_util.utcnow()
            self.error = None
        except HomeAssistantError as err:
            self.error = str(err)
            raise
        finally:
            async_dispatcher_send(self.hass, self.signal)
