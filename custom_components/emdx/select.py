"""Selects: picture to show, orientation, auto sleep, background colour, content source."""
from __future__ import annotations

import os
from datetime import timedelta

from homeassistant.components.select import SelectEntity
from homeassistant.const import EntityCategory
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers.event import async_track_time_interval
from homeassistant.helpers.restore_state import RestoreEntity

from .const import PICTURE_FOLDER, PICTURE_TYPES, SLEEP_OPTIONS
from .entity import EMDXEntity
from .mdc import BG_COLORS, CONTENT_PLAYERS, PICTURE_MODES


async def async_setup_entry(hass, entry, async_add_entities) -> None:
    coord = entry.runtime_data
    async_add_entities([
        PictureSelect(coord), OrientationSelect(coord), SleepSelect(coord), BackgroundSelect(coord), SourceSelect(coord),
        PictureModeSelect(coord),
    ])


def picture_folder(hass) -> str:
    """Media → My media → Unsung (created on first use)."""
    media = hass.config.media_dirs.get("local") or next(iter(hass.config.media_dirs.values()), None)
    return os.path.join(media or hass.config.path("media"), PICTURE_FOLDER)


def _list_pictures(folder: str) -> list[str]:
    os.makedirs(folder, exist_ok=True)
    return sorted(
        (n for n in os.listdir(folder) if n.lower().endswith(PICTURE_TYPES) and not n.startswith(".")),
        key=str.lower,
    )


class PictureSelect(EMDXEntity, RestoreEntity, SelectEntity):
    """Pick a picture from the Unsung media folder and it goes to the panel."""

    _attr_icon = "mdi:image"

    def __init__(self, coord) -> None:
        super().__init__(coord, "picture")
        self._attr_options: list[str] = []
        self._picked: str | None = None

    async def async_added_to_hass(self) -> None:
        await super().async_added_to_hass()
        if (last := await self.async_get_last_state()) and last.state not in ("unknown", "unavailable"):
            self._picked = last.state
        await self._rescan()
        # New uploads show up in the list within a minute.
        self.async_on_remove(async_track_time_interval(self.hass, self._rescan, timedelta(seconds=30)))

    async def _rescan(self, _now=None) -> None:
        names = await self.hass.async_add_executor_job(_list_pictures, picture_folder(self.hass))
        if names != self._attr_options:
            self._attr_options = names
            self.async_write_ha_state()

    @property
    def current_option(self):
        return self._picked if self._picked in self._attr_options else None

    @property
    def extra_state_attributes(self):
        return {"folder": f"Media → My media → {PICTURE_FOLDER}"}

    async def async_select_option(self, option: str) -> None:
        path = os.path.join(picture_folder(self.hass), option)

        def _read() -> bytes:
            with open(path, "rb") as f:
                return f.read()

        try:
            raw = await self.hass.async_add_executor_job(_read)
        except OSError as err:
            raise HomeAssistantError(f"Could not open {option}: {err}") from err
        self._picked = option
        self.async_write_ha_state()
        await self.coordinator.async_show_raw(raw, wait=0)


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
    """Set to 'mobile' automatically before every send, so it's hidden by default."""

    _attr_options = list(CONTENT_PLAYERS.values())
    _attr_entity_category = EntityCategory.DIAGNOSTIC
    _attr_entity_registry_enabled_default = False

    def __init__(self, coord) -> None:
        super().__init__(coord, "content_source")

    @property
    def current_option(self):
        return self.coordinator.data.content_player

    async def async_select_option(self, option: str) -> None:
        await self.coordinator.async_apply("set_content_player", option, attr="content_player", value=option)


class PictureModeSelect(EMDXEntity, SelectEntity):
    """The panel's own picture mode, as in the Samsung app. Custom uses the four adjustments."""

    _attr_options = list(PICTURE_MODES)
    _attr_entity_category = EntityCategory.CONFIG

    def __init__(self, coord) -> None:
        super().__init__(coord, "picture_mode")

    @property
    def current_option(self):
        return self.coordinator.data.picture_mode

    async def async_select_option(self, option: str) -> None:
        await self.coordinator.async_apply("set_picture_mode", option, attr="picture_mode", value=option)
