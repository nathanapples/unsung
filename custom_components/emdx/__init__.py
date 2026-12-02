"""Samsung Color E-Paper (EMDX) integration: setup, settings and image delivery
over the panel's local Secure MDC protocol. No Samsung app, account or cloud."""
from __future__ import annotations

import logging
import os
from typing import Any

import voluptuous as vol

from homeassistant.config_entries import ConfigEntry
from homeassistant.const import ATTR_DEVICE_ID, Platform
from homeassistant.core import HomeAssistant, ServiceCall, ServiceResponse, SupportsResponse
from homeassistant.exceptions import HomeAssistantError, ServiceValidationError
from homeassistant.helpers import aiohttp_client, config_validation as cv, device_registry as dr
from homeassistant.helpers.network import get_url
from homeassistant.helpers.typing import ConfigType

from .const import COLOR_MODES, DOMAIN, FIT_MODES, SUBENTRY_CALENDAR
from .coordinator import EMDXCoordinator
from .views import async_register_views

_LOGGER = logging.getLogger(__name__)

PLATFORMS = [
    Platform.BINARY_SENSOR,
    Platform.BUTTON,
    Platform.IMAGE,
    Platform.NUMBER,
    Platform.SELECT,
    Platform.SENSOR,
    Platform.SWITCH,
    Platform.TEXT,
    Platform.TIME,
]

CONFIG_SCHEMA = cv.config_entry_only_config_schema(DOMAIN)

type EMDXConfigEntry = ConfigEntry[EMDXCoordinator]

SHOW_IMAGE_SCHEMA = vol.Schema(
    {
        vol.Required(ATTR_DEVICE_ID): vol.All(cv.ensure_list, [cv.string]),
        vol.Exclusive("media", "source"): dict,
        vol.Exclusive("url", "source"): cv.string,
        vol.Exclusive("entity_id", "source"): cv.entity_id,
        vol.Exclusive("file", "source"): cv.string,
        vol.Optional("fit", default="contain"): vol.In(FIT_MODES),
        vol.Optional("rotate", default=0): vol.All(vol.Coerce(int), vol.In([0, 90, 180, 270])),
        vol.Optional("background", default="white"): cv.string,
        vol.Optional("brightness", default=100): vol.All(vol.Coerce(int), vol.Range(0, 200)),
        vol.Optional("contrast", default=100): vol.All(vol.Coerce(int), vol.Range(0, 300)),
        vol.Optional("saturation", default=100): vol.All(vol.Coerce(int), vol.Range(0, 300)),
        vol.Optional("sharpen", default=0): vol.All(vol.Coerce(float), vol.Range(0, 10)),
        vol.Optional("color_mode", default="panel"): vol.In(COLOR_MODES),
        vol.Optional("force", default=False): cv.boolean,
        vol.Optional("wait", default=30): vol.All(vol.Coerce(int), vol.Range(0, 900)),
    }
)
DEVICE_SCHEMA = vol.Schema({vol.Required(ATTR_DEVICE_ID): vol.All(cv.ensure_list, [cv.string])})


async def async_setup(hass: HomeAssistant, config: ConfigType) -> bool:
    hass.data.setdefault(DOMAIN, {"tokens": {}})
    async_register_views(hass)

    async def show_image(call: ServiceCall) -> ServiceResponse:
        data = call.data
        raw = await _load_source(hass, data)
        results = {}
        for coord in _coordinators_for(hass, data[ATTR_DEVICE_ID]):
            results[coord.config_entry.title] = await coord.async_show_raw(
                raw,
                fit=data["fit"],
                rotate=data["rotate"],
                background=data["background"],
                brightness=data["brightness"] / 100,
                contrast=data["contrast"] / 100,
                saturation=data["saturation"] / 100,
                sharpen=data["sharpen"],
                color_mode=data["color_mode"],
                force=data["force"],
                wait=data["wait"],
            )
        return {"panels": results} if call.return_response else None

    def _per_panel(method: str):
        async def handler(call: ServiceCall) -> None:
            for coord in _coordinators_for(hass, call.data[ATTR_DEVICE_ID]):
                await getattr(coord, method)()

        return handler

    hass.services.async_register(
        DOMAIN, "show_image", show_image, schema=SHOW_IMAGE_SCHEMA, supports_response=SupportsResponse.OPTIONAL
    )
    for name, method in (
        ("wake", "async_refresh_now"),
        ("sleep", "async_sleep_now"),
        ("resend", "async_resend"),
        ("refresh_screen_preview", "async_request_screen"),
    ):
        hass.services.async_register(DOMAIN, name, _per_panel(method), schema=DEVICE_SCHEMA)
    return True


async def async_setup_entry(hass: HomeAssistant, entry: EMDXConfigEntry) -> bool:
    coord = EMDXCoordinator(hass, entry)
    await coord.async_restore_last()
    await coord.async_refresh()  # never raises for a sleeping panel
    entry.runtime_data = coord
    hass.data[DOMAIN]["tokens"][coord.token] = coord
    # One page per "Add calendar" under this panel.
    from .calendar_page import CalendarPage

    for subentry in entry.subentries.values():
        if subentry.subentry_type == SUBENTRY_CALENDAR:
            coord.calendar_pages[subentry.subentry_id] = CalendarPage(hass, coord, subentry)
    await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)
    for page in coord.calendar_pages.values():
        page.async_start()
        entry.async_on_unload(page.async_stop)
    entry.async_on_unload(entry.add_update_listener(_reload))
    return True


async def async_unload_entry(hass: HomeAssistant, entry: EMDXConfigEntry) -> bool:
    ok = await hass.config_entries.async_unload_platforms(entry, PLATFORMS)
    if ok:
        hass.data[DOMAIN]["tokens"].pop(entry.runtime_data.token, None)
    return ok


async def _reload(hass: HomeAssistant, entry: ConfigEntry) -> None:
    await hass.config_entries.async_reload(entry.entry_id)


def _coordinators_for(hass: HomeAssistant, device_ids: list[str]) -> list[EMDXCoordinator]:
    reg = dr.async_get(hass)
    out = []
    for device_id in device_ids:
        device = reg.async_get(device_id)
        if device is None:
            raise ServiceValidationError(f"Unknown device {device_id}")
        for entry_id in device.config_entries:
            entry = hass.config_entries.async_get_entry(entry_id)
            if entry and entry.domain == DOMAIN:
                if getattr(entry, "runtime_data", None) is None:
                    raise HomeAssistantError(f"{entry.title} is not loaded")
                out.append(entry.runtime_data)
    if not out:
        raise ServiceValidationError("No Samsung E-Paper panel among the selected devices")
    return out


async def _load_source(hass: HomeAssistant, data: dict[str, Any]) -> bytes:
    """Get raw image bytes from whichever source the call named."""
    session = aiohttp_client.async_get_clientsession(hass, verify_ssl=False)

    async def fetch(url: str) -> bytes:
        if url.startswith("/"):
            url = get_url(hass, prefer_external=False, allow_ip=True) + url
        async with session.get(url, timeout=60) as resp:
            if resp.status != 200:
                raise HomeAssistantError(f"Fetching {url} failed: HTTP {resp.status}")
            return await resp.read()

    if "file" in data:
        path = data["file"]
        if not hass.config.is_allowed_path(path):
            raise ServiceValidationError(
                f"{path} is not in allowlist_external_dirs (add the folder in configuration.yaml)"
            )
        if not await hass.async_add_executor_job(os.path.isfile, path):
            raise ServiceValidationError(f"{path} not found")
        return await hass.async_add_executor_job(lambda: open(path, "rb").read())  # noqa: SIM115

    if "url" in data:
        return await fetch(data["url"])

    if "entity_id" in data:
        entity_id = data["entity_id"]
        if entity_id.startswith("camera."):
            from homeassistant.components import camera  # noqa: PLC0415 - lazy, heavy deps

            img = await camera.async_get_image(hass, entity_id, timeout=30)
            return img.content
        state = hass.states.get(entity_id)
        picture = state.attributes.get("entity_picture") if state else None
        if not picture:
            raise ServiceValidationError(f"{entity_id} has no picture")
        return await fetch(picture)

    if "media" in data:
        media = data["media"]
        content_id = media.get("media_content_id") if isinstance(media, dict) else None
        if not content_id:
            raise ServiceValidationError("Pick an image in the media field")
        from homeassistant.components import media_source  # noqa: PLC0415
        from homeassistant.components.media_player.browse_media import (  # noqa: PLC0415
            async_process_play_media_url,
        )

        play = await media_source.async_resolve_media(hass, content_id, None)
        local = getattr(play, "path", None)
        if local:
            return await hass.async_add_executor_job(lambda: open(local, "rb").read())  # noqa: SIM115
        return await fetch(async_process_play_media_url(hass, play.url))

    raise ServiceValidationError("Give one of: media, url, entity_id, file")
