"""HTTP endpoints the panel calls. The panel sends no credentials, so these views are
unauthenticated; each panel gets a random 32-hex token in the path instead."""
from __future__ import annotations

import logging
import os

from aiohttp import web

from homeassistant.components.http import HomeAssistantView
from homeassistant.core import HomeAssistant

from .const import DOMAIN

_LOGGER = logging.getLogger(__name__)


def _coordinator(hass: HomeAssistant, token: str):
    return hass.data.get(DOMAIN, {}).get("tokens", {}).get(token)


class ManifestView(HomeAssistantView):
    url = "/api/emdx/{token}/manifest/{file_id}.json"
    name = "api:emdx:manifest"
    requires_auth = False

    async def get(self, request: web.Request, token: str, file_id: str) -> web.Response:
        hass = request.app["hass"]
        coord = _coordinator(hass, token)
        content = coord.contents.get(file_id) if coord else None
        if content is None:
            return web.Response(status=404)
        # Use the same host the panel used to reach us, so URLs stay consistent.
        base = f"{request.scheme}://{request.host}"
        _LOGGER.debug("Panel %s fetched manifest %s", request.remote, file_id)
        return web.Response(body=coord.manifest_bytes(content, base), content_type="application/json")


class ImageView(HomeAssistantView):
    url = "/api/emdx/{token}/image/{file_name}"
    name = "api:emdx:image"
    requires_auth = False

    async def get(self, request: web.Request, token: str, file_name: str) -> web.StreamResponse:
        hass = request.app["hass"]
        coord = _coordinator(hass, token)
        if coord is None or "/" in file_name or not file_name.endswith(".png"):
            return web.Response(status=404)
        path = os.path.join(coord.storage_dir, file_name)
        if not await hass.async_add_executor_job(os.path.isfile, path):
            return web.Response(status=404)
        data = await hass.async_add_executor_job(_read, path)
        _LOGGER.debug("Panel %s fetched image %s (%d bytes)", request.remote, file_name, len(data))
        # Count as delivered only when the request looks like the panel (it sends no User-Agent).
        if request.remote == coord.host or "User-Agent" not in request.headers:
            hass.loop.call_soon(coord.mark_image_fetched, file_name)
        # Content-Length (not chunked) is what the panel expects.
        return web.Response(body=data, content_type="image/png")


class ThumbnailView(HomeAssistantView):
    url = "/api/emdx/{token}/device-thumbnail"
    name = "api:emdx:thumbnail"
    requires_auth = False

    async def post(self, request: web.Request, token: str) -> web.Response:
        hass = request.app["hass"]
        coord = _coordinator(hass, token)
        if coord is None:
            return web.Response(status=404)
        try:
            form = await request.post()
        except Exception as err:  # noqa: BLE001
            _LOGGER.warning("Bad thumbnail upload from %s: %s", request.remote, err)
            return web.Response(status=400)
        for key, value in form.items():
            if hasattr(value, "file"):
                data = value.file.read()
                ctype = value.content_type or "image/jpeg"
                if not ctype.startswith("image/"):
                    name = (value.filename or key).lower()
                    ctype = "image/png" if name.endswith(".png") else "image/jpeg"
                coord.set_screen_image(data, ctype)
                _LOGGER.debug("Panel %s uploaded screen preview (%d bytes)", request.remote, len(data))
                return web.Response(text="OK")
        _LOGGER.debug("Thumbnail upload without a file part: %s", list(form.keys()))
        return web.Response(status=400)

    async def get(self, request: web.Request, token: str) -> web.Response:
        return web.Response(text="OK")


def _read(path: str) -> bytes:
    with open(path, "rb") as f:
        return f.read()


def async_register_views(hass: HomeAssistant) -> None:
    hass.http.register_view(ManifestView())
    hass.http.register_view(ImageView())
    hass.http.register_view(ThumbnailView())
