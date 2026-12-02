"""Config flow: add a panel by IP + PIN, or from SSDP discovery."""
from __future__ import annotations

import asyncio
import logging
import secrets
from collections.abc import Mapping
from typing import TYPE_CHECKING, Any
from urllib.parse import urlparse

import voluptuous as vol

from homeassistant.config_entries import ConfigEntry, ConfigFlow, ConfigFlowResult, OptionsFlow
from homeassistant.const import CONF_HOST
from homeassistant.core import callback
from homeassistant.helpers import selector
from homeassistant.helpers.service_info.ssdp import SsdpServiceInfo
from homeassistant.util import dt as dt_util

from .const import (
    CONF_AUTO_WAKE,
    CONF_CAL_COLORS,
    CONF_CAL_ENABLED,
    CONF_HOLIDAY_COLOR,
    CONF_CAL_HOURS,
    CONF_CALENDARS,
    CONF_HOLIDAY_CALENDAR,
    CONF_PRIVATE_CALENDARS,
    CONF_VIEW,
    DEFAULT_CAL_HOURS,

    CONF_BASE_URL,
    CONF_MAC,
    CONF_PIN,
    CONF_SCAN_INTERVAL,
    CONF_SERIAL,
    CONF_TOKEN,
    DEFAULT_AUTO_WAKE,
    DEFAULT_SCAN_INTERVAL,
    DOMAIN,
)
if TYPE_CHECKING:
    from homeassistant.components.bluetooth import BluetoothServiceInfoBleak
    from homeassistant.helpers.service_info.dhcp import DhcpServiceInfo

from .ble_proto import parse_advert
from .mdc import MDCAuthError, MDCError, MDCSession

CONF_SETUP_PIN = "setup_pin"
CONF_SSID = "ssid"
CONF_PASSWORD = "password"
CONF_NAME = "name"
CONF_NEW_PIN = "new_pin"
CONF_AGREE = "agree"

_LOGGER = logging.getLogger(__name__)


async def _probe(host: str, pin: str) -> dict[str, Any]:
    async with MDCSession(host, pin) as s:
        info: dict[str, Any] = {}
        for key, coro in (
            ("serial", s.serial_number()),
            ("mac", s.wifi_mac()),
            ("name", s.device_name()),
            ("version", s.software_version()),
        ):
            try:
                info[key] = await coro
            except MDCError as err:
                _LOGGER.debug("probe %s failed: %s", key, err)
                info[key] = None
        return info


class EMDXConfigFlow(ConfigFlow, domain=DOMAIN):
    VERSION = 1

    def __init__(self) -> None:
        self._host: str | None = None
        self._name: str | None = None
        self._ble: BluetoothServiceInfoBleak | None = None
        self._ble_found: dict[str, BluetoothServiceInfoBleak] = {}
        self._setup: dict[str, Any] = {}
        self._task: asyncio.Task | None = None
        self._error: tuple[str, str] | None = None
        self._terms_url: str | None = None
        self._result: dict[str, Any] | None = None

    async def _validate(self, host: str, pin: str) -> tuple[dict[str, Any] | None, dict[str, str]]:
        errors: dict[str, str] = {}
        try:
            return await _probe(host, pin), errors
        except MDCAuthError as err:
            errors["base"] = "pin_blocked" if err.blocked else "invalid_pin"
        except MDCError as err:
            _LOGGER.debug("Cannot connect to %s: %s", host, err)
            errors["base"] = "cannot_connect"
        return None, errors

    async def async_step_user(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        return self.async_show_menu(step_id="user", menu_options=["network", "bluetooth_pick"])

    async def async_step_network(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        errors: dict[str, str] = {}
        if user_input is not None:
            host, pin = user_input[CONF_HOST].strip(), user_input[CONF_PIN].strip()
            info, errors = await self._validate(host, pin)
            if info is not None:
                unique = info.get("serial") or info.get("mac") or host
                await self.async_set_unique_id(unique)
                self._abort_if_unique_id_configured(updates={CONF_HOST: host, CONF_PIN: pin})
                return self.async_create_entry(
                    title=info.get("name") or self._name or f"E-Paper {host}",
                    data={
                        CONF_HOST: host,
                        CONF_PIN: pin,
                        CONF_MAC: info.get("mac"),
                        CONF_SERIAL: info.get("serial"),
                        CONF_TOKEN: secrets.token_hex(16),
                        "sw_version": info.get("version"),
                    },
                )
        return self.async_show_form(
            step_id="network",
            data_schema=vol.Schema(
                {
                    vol.Required(CONF_HOST, default=self._host or ""): str,
                    vol.Required(CONF_PIN): str,
                }
            ),
            errors=errors,
            description_placeholders={"name": self._name or "the panel"},
        )

    async def async_step_dhcp(self, discovery_info: DhcpServiceInfo) -> ConfigFlowResult:
        """A known panel got a (possibly new) IP address: follow it."""
        mac = ":".join(discovery_info.macaddress.replace(":", "")[i : i + 2] for i in range(0, 12, 2)).upper()
        for entry in self._async_current_entries(include_ignore=False):
            if (entry.data.get(CONF_MAC) or "").upper() == mac:
                if entry.data.get(CONF_HOST) != discovery_info.ip:
                    _LOGGER.info("%s moved to %s", entry.title, discovery_info.ip)
                    self.hass.config_entries.async_update_entry(
                        entry, data={**entry.data, CONF_HOST: discovery_info.ip}
                    )
                    self.hass.config_entries.async_schedule_reload(entry.entry_id)
                return self.async_abort(reason="already_configured")
        return self.async_abort(reason="not_emdx")

    async def async_step_ssdp(self, discovery_info: SsdpServiceInfo) -> ConfigFlowResult:
        upnp = discovery_info.upnp or {}
        model = str(upnp.get("modelName", ""))
        if not model.upper().startswith("EM") or "DX" not in model.upper():
            return self.async_abort(reason="not_emdx")
        host = urlparse(discovery_info.ssdp_location or "").hostname
        if not host:
            return self.async_abort(reason="cannot_connect")
        serial = upnp.get("serialNumber")
        if serial:
            await self.async_set_unique_id(serial)
            self._abort_if_unique_id_configured(updates={CONF_HOST: host})
        self._async_abort_entries_match({CONF_HOST: host})
        self._host = host
        self._name = upnp.get("friendlyName") or model
        self.context["title_placeholders"] = {"name": self._name}
        return await self.async_step_network()

    # ------------------------------------------------------------------ Bluetooth setup
    async def async_step_bluetooth(self, discovery_info: BluetoothServiceInfoBleak) -> ConfigFlowResult:
        """A panel in setup mode was seen over Bluetooth."""
        if parse_advert(discovery_info.manufacturer_data) is None:
            return self.async_abort(reason="not_emdx")
        await self.async_set_unique_id(f"ble_{discovery_info.address}")
        self._abort_if_unique_id_configured()
        self._ble = discovery_info
        self.context["title_placeholders"] = {"name": discovery_info.name or "E-Paper panel"}
        return await self.async_step_bluetooth_confirm()

    async def async_step_bluetooth_pick(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        """Choose a panel in setup mode from what Home Assistant's Bluetooth sees."""
        from homeassistant.components import bluetooth  # noqa: PLC0415

        if user_input is not None:
            self._ble = self._ble_found[user_input["address"]]
            await self.async_set_unique_id(f"ble_{self._ble.address}", raise_on_progress=False)
            return await self.async_step_bluetooth_confirm()
        self._ble_found = {
            info.address: info
            for info in bluetooth.async_discovered_service_info(self.hass, connectable=True)
            if parse_advert(info.manufacturer_data) is not None
        }
        if not self._ble_found:
            return self.async_abort(reason="no_ble_panels")
        return self.async_show_form(
            step_id="bluetooth_pick",
            data_schema=vol.Schema(
                {
                    vol.Required("address"): vol.In(
                        {a: f"{i.name or 'E-Paper panel'} ({a}, {i.rssi} dBm)" for a, i in self._ble_found.items()}
                    )
                }
            ),
        )

    async def async_step_bluetooth_confirm(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        errors: dict[str, str] = {}
        if user_input is not None:
            pin = user_input[CONF_SETUP_PIN].strip()
            new_pin = (user_input.get(CONF_NEW_PIN) or "").strip()
            if len(pin) != 6 or not pin.isdigit():
                errors[CONF_SETUP_PIN] = "pin_format"
            elif new_pin and (len(new_pin) != 6 or not new_pin.isdigit()):
                errors[CONF_NEW_PIN] = "pin_format"
            else:
                self._setup = {**user_input, CONF_SETUP_PIN: pin, CONF_NEW_PIN: new_pin}
                return await self.async_step_ble_provision()
        name = self._ble.name if self._ble else None
        return self.async_show_form(
            step_id="bluetooth_confirm",
            data_schema=vol.Schema(
                {
                    vol.Required(CONF_SETUP_PIN): str,
                    vol.Required(CONF_SSID): str,
                    vol.Optional(CONF_PASSWORD, default=""): selector.TextSelector(
                        selector.TextSelectorConfig(type=selector.TextSelectorType.PASSWORD)
                    ),
                    vol.Optional(CONF_NAME, default=""): str,
                    vol.Optional(CONF_NEW_PIN, default=""): str,
                }
            ),
            errors=errors,
            description_placeholders={"name": name or "the panel"},
        )

    async def async_step_ble_provision(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        if self._task is None:
            self._error = None
            self._task = self.hass.async_create_task(self._run_network_phase(), eager_start=False)
        if not self._task.done():
            return self.async_show_progress(
                step_id="ble_provision", progress_action="provisioning", progress_task=self._task
            )
        self._task = None
        if self._error:
            return self.async_show_progress_done(next_step_id="ble_failed")
        if self._terms_url:
            return self.async_show_progress_done(next_step_id="terms")
        return self.async_show_progress_done(next_step_id="ble_finish")

    async def _run_network_phase(self) -> None:
        """Bluetooth: authorize, send Wi-Fi, get an address. Then MDC: clock, terms query."""
        from homeassistant.components import bluetooth  # noqa: PLC0415

        from .ble_setup import BLESetupError, BleakLink, provision_wifi  # noqa: PLC0415

        cfg = self._setup
        try:
            device = bluetooth.async_ble_device_from_address(self.hass, self._ble.address, connectable=True)
            if device is None:
                raise BLESetupError("The panel is no longer visible over Bluetooth.", "ble_connect")
            advert = parse_advert(self._ble.manufacturer_data)
            link = await BleakLink.connect(device, old_ble=bool(advert and advert.old_ble))
            try:
                addr = await provision_wifi(link, cfg[CONF_SETUP_PIN], cfg[CONF_SSID], cfg[CONF_PASSWORD])
            finally:
                await link.close()
            self._host = addr.ip
            _LOGGER.info("Panel joined Wi-Fi at %s", addr.ip)
            sess = await self._mdc_connect(addr.ip, cfg[CONF_SETUP_PIN])
            async with sess:
                await sess.set_clock(dt_util.now())
                try:
                    terms = await sess.terms()
                except MDCError:
                    terms = None
            self._terms_url = terms.url if terms and terms.agreed is not True and terms.url else None
        except BLESetupError as err:
            _LOGGER.warning("Bluetooth setup failed: %s", err)
            detail = str(err)
            advert = parse_advert(self._ble.manufacturer_data) if self._ble else None
            if advert and advert.old_ble and err.reason in ("ble_failed", "ble_service", "ble_pair"):
                detail += (
                    " This panel's firmware asks for a Bluetooth passkey, which Home Assistant "
                    "cannot enter. Set it up once with emdx-controller or the Samsung app, then "
                    "add it here by IP address."
                )
            self._error = (err.reason, detail)
        except MDCError as err:
            _LOGGER.warning("Setup over the network failed: %s", err)
            self._error = ("mdc_failed", str(err))
        except Exception as err:  # noqa: BLE001 - surface anything to the user
            _LOGGER.exception("Unexpected error during Bluetooth setup")
            self._error = ("unknown", repr(err))

    async def _mdc_connect(self, host: str, pin: str, window: float = 60) -> MDCSession:
        """The panel can take a while to open MDC after joining Wi-Fi."""
        loop = asyncio.get_running_loop()
        deadline = loop.time() + window
        while True:
            sess = MDCSession(host, pin)
            try:
                await sess.connect()
                return sess
            except MDCAuthError:
                raise
            except MDCError:
                if loop.time() >= deadline:
                    raise
                await asyncio.sleep(2)

    async def async_step_terms(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        """Samsung's terms must be accepted by the user, never automatically."""
        if user_input is not None:
            self._setup[CONF_AGREE] = bool(user_input.get(CONF_AGREE))
            return await self.async_step_ble_finish()
        return self.async_show_form(
            step_id="terms",
            data_schema=vol.Schema({vol.Required(CONF_AGREE, default=False): bool}),
            description_placeholders={"url": self._terms_url or ""},
        )

    async def async_step_ble_finish(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        if self._task is None:
            self._error = None
            self._task = self.hass.async_create_task(self._run_finish_phase(), eager_start=False)
        if not self._task.done():
            return self.async_show_progress(
                step_id="ble_finish", progress_action="finishing", progress_task=self._task
            )
        self._task = None
        if self._error:
            return self.async_show_progress_done(next_step_id="ble_failed")
        return self.async_show_progress_done(next_step_id="ble_create")

    async def _run_finish_phase(self) -> None:
        """MDC: accept terms (only if agreed), new PIN, content source, setup done, name."""
        cfg = self._setup
        pin = cfg[CONF_SETUP_PIN]
        try:
            async with await self._mdc_connect(self._host, pin, window=20) as s:
                if cfg.get(CONF_AGREE):
                    await s.accept_terms()
                if cfg.get(CONF_NEW_PIN):
                    await s.set_pin(cfg[CONF_NEW_PIN])
                    pin = cfg[CONF_NEW_PIN]
                await s.set_content_player("mobile")
                await s.set_setup_done(True)
                if cfg.get(CONF_NAME):
                    await s.set_device_name(cfg[CONF_NAME])
            info = await _probe(self._host, pin)
            self._result = {"pin": pin, **info}
        except MDCError as err:
            _LOGGER.warning("Finishing setup failed: %s", err)
            self._error = ("mdc_failed", str(err))

    async def async_step_ble_create(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        info = self._result or {}
        unique = info.get("serial") or info.get("mac") or self._host
        await self.async_set_unique_id(unique, raise_on_progress=False)
        self._abort_if_unique_id_configured(updates={CONF_HOST: self._host, CONF_PIN: info["pin"]})
        return self.async_create_entry(
            title=self._setup.get(CONF_NAME) or info.get("name") or f"E-Paper {self._host}",
            data={
                CONF_HOST: self._host,
                CONF_PIN: info["pin"],
                CONF_MAC: info.get("mac"),
                CONF_SERIAL: info.get("serial"),
                CONF_TOKEN: secrets.token_hex(16),
                "sw_version": info.get("version"),
            },
        )

    async def async_step_ble_failed(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        reason, detail = self._error or ("unknown", "")
        return self.async_abort(reason=reason, description_placeholders={"detail": detail})

    async def async_step_reauth(self, entry_data: Mapping[str, Any]) -> ConfigFlowResult:
        return await self.async_step_reauth_confirm()

    async def async_step_reauth_confirm(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        entry = self._get_reauth_entry()
        errors: dict[str, str] = {}
        if user_input is not None:
            info, errors = await self._validate(entry.data[CONF_HOST], user_input[CONF_PIN])
            if info is not None:
                return self.async_update_reload_and_abort(entry, data_updates={CONF_PIN: user_input[CONF_PIN]})
        return self.async_show_form(
            step_id="reauth_confirm",
            data_schema=vol.Schema({vol.Required(CONF_PIN): str}),
            errors=errors,
        )

    async def async_step_reconfigure(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        entry = self._get_reconfigure_entry()
        errors: dict[str, str] = {}
        if user_input is not None:
            info, errors = await self._validate(user_input[CONF_HOST], user_input[CONF_PIN])
            if info is not None:
                return self.async_update_reload_and_abort(entry, data_updates=user_input)
        return self.async_show_form(
            step_id="reconfigure",
            data_schema=vol.Schema(
                {
                    vol.Required(CONF_HOST, default=entry.data[CONF_HOST]): str,
                    vol.Required(CONF_PIN, default=entry.data[CONF_PIN]): str,
                }
            ),
            errors=errors,
        )

    @staticmethod
    @callback
    def async_get_options_flow(config_entry: ConfigEntry) -> OptionsFlow:
        return EMDXOptionsFlow()


class EMDXOptionsFlow(OptionsFlow):
    """Two pages: panel connection settings, and the built-in calendar page."""

    _calendar: dict[str, Any]

    async def async_step_calendar_colors(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        """Second calendar page: a colour for each calendar and for the holidays."""
        from .calendar_render import DEFAULT_STYLES, STYLES
        from .calendar_view import calendar_name

        cals = [c for c in self._calendar[CONF_CALENDARS] if c != self._calendar[CONF_HOLIDAY_CALENDAR]]
        if user_input is not None:
            holiday = user_input.pop(CONF_HOLIDAY_COLOR, "red_outline")
            # Field labels are calendar names; map them back to the calendars.
            by_name = {calendar_name(self.hass, c): c for c in cals}
            colors = {by_name[k]: v for k, v in user_input.items() if k in by_name}
            return self._save({**self._calendar, CONF_CAL_COLORS: colors, CONF_HOLIDAY_COLOR: holiday})
        saved = self.config_entry.options.get(CONF_CAL_COLORS) or {}
        pick = selector.SelectSelector(selector.SelectSelectorConfig(
            options=STYLES, translation_key="cal_color", mode=selector.SelectSelectorMode.DROPDOWN))
        fields: dict[Any, Any] = {}
        for i, cal in enumerate(cals):
            default = saved.get(cal) or DEFAULT_STYLES[i % len(DEFAULT_STYLES)]
            fields[vol.Required(calendar_name(self.hass, cal), default=default)] = pick
        if self._calendar[CONF_HOLIDAY_CALENDAR]:
            fields[vol.Required(CONF_HOLIDAY_COLOR, default=self.config_entry.options.get(
                CONF_HOLIDAY_COLOR, "red_outline"))] = pick
        return self.async_show_form(step_id="calendar_colors", data_schema=vol.Schema(fields))

    async def async_step_init(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        return self.async_show_menu(step_id="init", menu_options=["calendar", "panel"])

    def _save(self, changes: dict[str, Any]) -> ConfigFlowResult:
        return self.async_create_entry(data={**self.config_entry.options, **changes})

    async def async_step_panel(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        if user_input is not None:
            user_input[CONF_BASE_URL] = (user_input.get(CONF_BASE_URL) or "").strip()
            return self._save(user_input)
        opts = self.config_entry.options
        return self.async_show_form(
            step_id="panel",
            data_schema=vol.Schema(
                {
                    vol.Required(
                        CONF_SCAN_INTERVAL, default=opts.get(CONF_SCAN_INTERVAL, DEFAULT_SCAN_INTERVAL)
                    ): vol.All(vol.Coerce(int), vol.Range(0, 1440)),
                    vol.Required(CONF_AUTO_WAKE, default=opts.get(CONF_AUTO_WAKE, DEFAULT_AUTO_WAKE)): bool,
                    vol.Optional(CONF_BASE_URL, description={"suggested_value": opts.get(CONF_BASE_URL, "")}): str,
                }
            ),
        )

    async def async_step_calendar(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        errors: dict[str, str] = {}
        opts = self.config_entry.options
        if user_input is not None:
            user_input.setdefault(CONF_CALENDARS, [])
            user_input.setdefault(CONF_PRIVATE_CALENDARS, [])
            user_input[CONF_HOLIDAY_CALENDAR] = user_input.get(CONF_HOLIDAY_CALENDAR) or ""
            if user_input.get(CONF_CAL_ENABLED) and not user_input[CONF_CALENDARS]:
                errors[CONF_CALENDARS] = "no_calendars"
            elif user_input[CONF_CALENDARS] or user_input[CONF_HOLIDAY_CALENDAR]:
                self._calendar = user_input
                return await self.async_step_calendar_colors()
            else:
                return self._save(user_input)
        cal = selector.EntitySelector(selector.EntitySelectorConfig(domain="calendar", multiple=True))
        current = user_input or opts
        return self.async_show_form(
            step_id="calendar",
            data_schema=vol.Schema(
                {
                    vol.Required(CONF_CAL_ENABLED, default=current.get(CONF_CAL_ENABLED, False)): bool,
                    vol.Optional(CONF_CALENDARS, description={"suggested_value": current.get(CONF_CALENDARS, [])}): cal,
                    vol.Optional(
                        CONF_PRIVATE_CALENDARS, description={"suggested_value": current.get(CONF_PRIVATE_CALENDARS, [])}
                    ): cal,
                    vol.Optional(
                        CONF_HOLIDAY_CALENDAR, description={"suggested_value": current.get(CONF_HOLIDAY_CALENDAR) or None}
                    ): selector.EntitySelector(selector.EntitySelectorConfig(domain="calendar")),
                    vol.Required(CONF_VIEW, default=current.get(CONF_VIEW, "year")): selector.SelectSelector(
                        selector.SelectSelectorConfig(options=["year", "three_months"], translation_key="view")
                    ),
                    vol.Required(CONF_CAL_HOURS, default=current.get(CONF_CAL_HOURS, DEFAULT_CAL_HOURS)):
                        selector.NumberSelector(selector.NumberSelectorConfig(
                            min=1, max=24, step=1, mode=selector.NumberSelectorMode.BOX, unit_of_measurement="h")),
                }
            ),
            errors=errors,
        )
