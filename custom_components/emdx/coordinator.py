"""Coordinator: owns the panel connection, polling, wake, and image delivery."""
from __future__ import annotations

import asyncio
import contextlib
import hashlib
import json
import logging
import os
import socket
import time
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from typing import Any

from homeassistant.components.network import async_get_source_ip
from homeassistant.config_entries import ConfigEntry
from homeassistant.const import CONF_HOST
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import ConfigEntryAuthFailed, HomeAssistantError
from homeassistant.helpers.update_coordinator import DataUpdateCoordinator
from homeassistant.util import dt as dt_util

from .const import (
    CONF_AUTO_WAKE,
    CONF_BASE_URL,
    CONF_MAC,
    CONF_PIN,
    CONF_SCAN_INTERVAL,
    CONF_TOKEN,
    DEFAULT_AUTO_WAKE,
    DEFAULT_SCAN_INTERVAL,
    DOMAIN,
    EPD_FILE_PATH,
    KEEP_IMAGES,
    MANIFEST_DURATION,
    PROGRAM_ID,
)
from .imaging import prepare_image
from .mdc import MDCAuthError, MDCError, MDCSession, wake_on_lan_packet

_LOGGER = logging.getLogger(__name__)


@dataclass
class PanelState:
    awake: bool = False
    battery: int | None = None
    charging: bool | None = None
    power_source: str | None = None
    portrait: bool | None = None
    sleep_minutes: int | None = None
    immediate_sleep: bool | None = None
    network_standby: bool | None = None
    background_color: str | None = None
    content_player: str | None = None
    button_lock: bool | None = None
    usb_lock: bool | None = None
    picture_mode: str | None = None
    brightness: int | None = None
    contrast: int | None = None
    gamma: int | None = None
    color: int | None = None
    daily_refresh: tuple[int, int] | None = None
    name: str | None = None
    last_seen: datetime | None = None


@dataclass
class Content:
    file_id: str
    file_name: str
    path: str
    size: int
    created: str
    delivered: asyncio.Event = field(default_factory=asyncio.Event)
    delivered_at: datetime | None = None


class EMDXCoordinator(DataUpdateCoordinator[PanelState]):
    """One per panel."""

    config_entry: ConfigEntry

    def __init__(self, hass: HomeAssistant, entry: ConfigEntry) -> None:
        minutes = entry.options.get(CONF_SCAN_INTERVAL, DEFAULT_SCAN_INTERVAL)
        super().__init__(
            hass,
            _LOGGER,
            config_entry=entry,
            name=f"{DOMAIN} {entry.data[CONF_HOST]}",
            update_interval=timedelta(minutes=minutes) if minutes else None,
        )
        self.host: str = entry.data[CONF_HOST]
        self.pin: str = entry.data[CONF_PIN]
        self.mac: str | None = entry.data.get(CONF_MAC)
        self.token: str = entry.data[CONF_TOKEN]
        self.calendar_pages: dict = {}  # subentry id -> CalendarPage
        self._lock = asyncio.Lock()
        self.storage_dir = hass.config.path(DOMAIN, entry.entry_id)
        self.contents: dict[str, Content] = {}
        self.current: Content | None = None
        self.last_image_png: bytes | None = None
        self.last_image_at: datetime | None = None
        self.screen_image: bytes | None = None
        self.screen_content_type: str = "image/jpeg"
        self.screen_at: datetime | None = None
        self._screen_event = asyncio.Event()
        self.data = PanelState()

    # ------------------------------------------------------------- connection
    @property
    def auto_wake(self) -> bool:
        return self.config_entry.options.get(CONF_AUTO_WAKE, DEFAULT_AUTO_WAKE)

    async def async_send_wol(self) -> None:
        if not self.mac:
            raise HomeAssistantError("Panel MAC address unknown, cannot wake it")
        packet = wake_on_lan_packet(self.mac)

        def _send() -> None:
            with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as sock:
                sock.setsockopt(socket.SOL_SOCKET, socket.SO_BROADCAST, 1)
                for target in (self.host, "255.255.255.255"):
                    with contextlib.suppress(OSError):
                        sock.sendto(packet, (target, 9))

        await self.hass.async_add_executor_job(_send)

    @contextlib.asynccontextmanager
    async def session(self, wake: bool | None = None):
        """Locked, authenticated MDC session; wakes the panel first if needed."""
        wake = self.auto_wake if wake is None else wake
        async with self._lock:
            sess = await self._open(wake)
            try:
                yield sess
            finally:
                await sess.close()

    async def _open(self, wake: bool) -> MDCSession:
        sess = MDCSession(self.host, self.pin, connect_timeout=8)
        try:
            await sess.connect()
            return sess
        except MDCAuthError as err:
            self.config_entry.async_start_reauth(self.hass)
            raise ConfigEntryAuthFailed(str(err)) from err
        except MDCError as first_err:
            if not (wake and self.mac):
                self._mark_asleep()
                raise HomeAssistantError(f"Panel not reachable: {first_err}") from first_err
        # Asleep: Wake-on-LAN, then retry for ~20 s (the panel usually answers in ~2 s).
        _LOGGER.debug("Waking %s via Wake-on-LAN", self.host)
        for attempt in range(8):
            if attempt % 3 == 0:
                await self.async_send_wol()
            await asyncio.sleep(2.5)
            try:
                await sess.connect()
                return sess
            except MDCAuthError as err:
                self.config_entry.async_start_reauth(self.hass)
                raise ConfigEntryAuthFailed(str(err)) from err
            except MDCError:
                continue
        self._mark_asleep()
        raise HomeAssistantError("Panel did not wake up (is network standby on?)")

    def _mark_asleep(self) -> None:
        if self.data.awake:
            self.data.awake = False
            self.async_update_listeners()

    # ------------------------------------------------------------- polling
    async def _async_update_data(self) -> PanelState:
        """Poll without waking: a sleeping panel just reports 'asleep'."""
        state = self.data
        try:
            async with self.session(wake=False) as s:
                await self._read_all(s, state)
        except ConfigEntryAuthFailed:
            raise
        except (HomeAssistantError, MDCError) as err:
            _LOGGER.debug("Poll of %s failed: %s", self.host, err)
            state.awake = False
        return state

    async def _read_all(self, s: MDCSession, state: PanelState) -> None:
        state.awake = True
        state.last_seen = dt_util.utcnow()

        async def opt(coro):
            try:
                return await coro
            except MDCError as err:
                _LOGGER.debug("Read failed on %s: %s", self.host, err)
                return None

        if (bat := await opt(s.battery())) is not None:
            state.battery, state.charging, state.power_source = bat.level, bat.charging, bat.power_source
        for attr, coro in (
            ("portrait", s.portrait()),
            ("sleep_minutes", s.sleep_time()),
            ("immediate_sleep", s.immediate_sleep()),
            ("network_standby", s.network_standby()),
            ("background_color", s.background_color()),
            ("content_player", s.content_player()),
            ("button_lock", s.button_lock()),
            ("usb_lock", s.usb_lock()),
            ("picture_mode", s.picture_mode()),
            ("brightness", s.brightness()),
            ("contrast", s.contrast()),
            ("gamma", s.gamma()),
            ("color", s.color()),
            ("daily_refresh", s.daily_refresh()),
            ("name", s.device_name()),
        ):
            value = await opt(coro)
            if value is not None:
                setattr(state, attr, value)

    async def async_refresh_now(self) -> None:
        """Read everything, waking the panel if allowed."""
        async with self.session() as s:
            await self._read_all(s, self.data)
        self.async_set_updated_data(self.data)

    async def async_apply(self, func_name: str, *args: Any, attr: str | None = None, value: Any = None) -> None:
        """Run one setter, then reflect it in state."""
        async with self.session() as s:
            await getattr(s, func_name)(*args)
            self.data.awake = True
            self.data.last_seen = dt_util.utcnow()
        if attr:
            setattr(self.data, attr, value)
        self.async_set_updated_data(self.data)

    async def async_redraw_screen(self) -> None:
        await self.async_apply("redraw_screen")

    async def async_sleep_now(self) -> None:
        async with self.session(wake=False) as s:
            await s.sleep()
        self.data.awake = False
        self.async_set_updated_data(self.data)

    # ------------------------------------------------------------- URLs
    async def async_base_url(self) -> str:
        override = self.config_entry.options.get(CONF_BASE_URL)
        if override:
            return override.rstrip("/")
        ip = await async_get_source_ip(self.hass, target_ip=self.host)
        api = self.hass.config.api
        scheme = "https" if api and api.use_ssl else "http"
        port = api.port if api else 8123
        return f"{scheme}://{ip}:{port}"

    def path_prefix(self) -> str:
        return f"/api/{DOMAIN}/{self.token}"

    # ------------------------------------------------------------- content
    def manifest_bytes(self, content: Content, base_url: str) -> bytes:
        doc = {
            "schedule": [{
                "start_date": "1970-01-01",
                "stop_date": "2999-12-31",
                "start_time": "00:00:00",
                "contents": [{
                    "image_url": f"{base_url}{self.path_prefix()}/image/{content.file_name}",
                    "file_id": content.file_id,
                    "file_path": f"{EPD_FILE_PATH}{content.file_id}/{content.file_name}",
                    "duration": MANIFEST_DURATION,
                    "file_size": str(content.size),
                    "file_name": content.file_name,
                }],
            }],
            "name": "Home Assistant",
            "version": 1,
            "create_time": content.created,
            "id": content.file_id,
            "program_id": PROGRAM_ID,
            "content_type": "ImageContent",
            "deploy_type": "MOBILE",
        }
        # The panel's JSON parser rejects documents unless "/" is escaped.
        return json.dumps(doc, separators=(",", ":")).replace("/", "\\/").encode()

    async def async_push_png(self, png: bytes, *, force: bool = False, wait: float = 30) -> dict[str, Any]:
        """Store the PNG, tell the panel to fetch it, optionally wait for the download."""
        digest = hashlib.sha256(png).hexdigest()[:20]
        file_id = f"{digest}-{int(time.time())}" if force else digest
        file_name = f"{file_id}.png"
        path = os.path.join(self.storage_dir, file_name)

        def _write() -> None:
            os.makedirs(self.storage_dir, exist_ok=True)
            with open(path, "wb") as f:
                f.write(png)
            # prune old files
            files = sorted(
                (os.path.join(self.storage_dir, n) for n in os.listdir(self.storage_dir) if n.endswith(".png")),
                key=os.path.getmtime,
            )
            for old in files[:-KEEP_IMAGES]:
                with contextlib.suppress(OSError):
                    os.remove(old)

        await self.hass.async_add_executor_job(_write)
        content = Content(
            file_id=file_id,
            file_name=file_name,
            path=path,
            size=len(png),
            created=dt_util.now().strftime("%Y-%m-%d %H:%M:%S"),
        )
        self.contents[file_id] = content
        for old_id in list(self.contents)[:-KEEP_IMAGES]:
            self.contents.pop(old_id, None)
        self.current = content

        base = await self.async_base_url()
        url = f"{base}{self.path_prefix()}/manifest/{file_id}.json"
        async with self.session() as s:
            # Pictures from Home Assistant only show in the panel's "mobile" content mode.
            if self.data.content_player != "mobile":
                try:
                    if await s.content_player() != "mobile":
                        await s.set_content_player("mobile")
                    self.data.content_player = "mobile"
                except MDCError as err:
                    _LOGGER.debug("Could not check the content source: %s", err)
            await s.content_download(url)
            self.data.awake = True
            self.data.last_seen = dt_util.utcnow()
        self.last_image_png = png
        self.last_image_at = dt_util.utcnow()
        self.async_set_updated_data(self.data)

        delivered = False
        if wait > 0:
            with contextlib.suppress(asyncio.TimeoutError):
                await asyncio.wait_for(content.delivered.wait(), wait)
                delivered = True
        return {"file_id": file_id, "manifest_url": url, "delivered": delivered}

    async def async_show_raw(
        self,
        raw: bytes,
        *,
        fit: str = "contain",
        rotate: int = 0,
        background: str = "white",
        brightness: float = 1.0,
        contrast: float = 1.0,
        saturation: float = 1.0,
        sharpen: float = 0.0,
        color_mode: str = "panel",
        force: bool = False,
        wait: float = 30,
    ) -> dict[str, Any]:
        """Fit any image to the panel and send it."""
        portrait = bool(self.data.portrait)
        try:
            png = await self.hass.async_add_executor_job(
                lambda: prepare_image(
                    raw, portrait=portrait, fit=fit, rotate=rotate, background=background,
                    brightness=brightness, contrast=contrast, saturation=saturation,
                    sharpen=sharpen, color_mode=color_mode,
                )
            )
        except (OSError, ValueError) as err:
            raise HomeAssistantError(f"Could not read that image: {err}") from err
        return await self.async_push_png(png, force=force, wait=wait)

    async def async_resend(self) -> dict[str, Any]:
        if self.last_image_png is None:
            if self.current is None:
                raise HomeAssistantError("Nothing has been sent to this panel yet")
            self.last_image_png = await self.hass.async_add_executor_job(_read_file, self.current.path)
        return await self.async_push_png(self.last_image_png, force=True)

    async def async_restore_last(self) -> None:
        """After a restart, remember the newest stored image (for the image entity)."""

        def _newest() -> tuple[str, bytes] | None:
            if not os.path.isdir(self.storage_dir):
                return None
            files = [os.path.join(self.storage_dir, n) for n in os.listdir(self.storage_dir) if n.endswith(".png")]
            if not files:
                return None
            newest = max(files, key=os.path.getmtime)
            return newest, _read_file(newest)

        found = await self.hass.async_add_executor_job(_newest)
        if found:
            path, png = found
            name = os.path.basename(path)
            file_id = name[:-4]
            self.current = Content(file_id, name, path, len(png), dt_util.now().strftime("%Y-%m-%d %H:%M:%S"))
            self.contents[file_id] = self.current
            self.last_image_png = png

    def mark_image_fetched(self, file_name: str) -> None:
        for content in self.contents.values():
            if content.file_name == file_name and not content.delivered.is_set():
                content.delivered_at = dt_util.utcnow()
                content.delivered.set()
                self.data.awake = True
                self.data.last_seen = dt_util.utcnow()
                self.async_update_listeners()

    # ------------------------------------------------------------- screen preview
    async def async_request_screen(self, wait: float = 30) -> bool:
        base = await self.async_base_url()
        self._screen_event.clear()
        async with self.session() as s:
            await s.request_thumbnail(f"{base}{self.path_prefix()}/device-thumbnail")
        with contextlib.suppress(asyncio.TimeoutError):
            await asyncio.wait_for(self._screen_event.wait(), wait)
            return True
        return False

    def set_screen_image(self, data: bytes, content_type: str) -> None:
        self.screen_image = data
        self.screen_content_type = content_type
        self.screen_at = dt_util.utcnow()
        self._screen_event.set()
        self.async_update_listeners()


def _read_file(path: str) -> bytes:
    with open(path, "rb") as f:
        return f.read()
