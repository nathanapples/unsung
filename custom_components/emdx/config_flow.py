"""Config flow: add a panel by IP + PIN, or from SSDP discovery."""
from __future__ import annotations

import logging
import secrets
from collections.abc import Mapping
from typing import TYPE_CHECKING, Any
from urllib.parse import urlparse

import voluptuous as vol

from homeassistant.config_entries import (
    ConfigEntry,
    ConfigFlow,
    ConfigFlowResult,
    ConfigSubentryFlow,
    OptionsFlow,
    SubentryFlowResult,
)
from homeassistant.const import CONF_HOST
from homeassistant.core import callback
from homeassistant.helpers import selector
from homeassistant.helpers.service_info.ssdp import SsdpServiceInfo
from homeassistant.util import dt as dt_util

from .const import (
    CONF_AUTO_WAKE,

    CONF_BASE_URL,
    CONF_MAC,
    CONF_PIN,
    CONF_SCAN_INTERVAL,
    CONF_SERIAL,
    CONF_TOKEN,
    DEFAULT_AUTO_WAKE,
    DEFAULT_SCAN_INTERVAL,
    DOMAIN,
    SUBENTRY_CALENDAR,
)
if TYPE_CHECKING:
    from homeassistant.helpers.service_info.dhcp import DhcpServiceInfo

from .mdc import MDCAuthError, MDCError, MDCSession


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
        return await self.async_step_network(user_input)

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

    @classmethod
    @callback
    def async_get_supported_subentry_types(cls, config_entry: ConfigEntry) -> dict[str, type[ConfigSubentryFlow]]:
        """Shows an "Add calendar" button under each panel."""
        from .calendar_flow import CalendarSubentryFlow

        return {SUBENTRY_CALENDAR: CalendarSubentryFlow}


class EMDXOptionsFlow(OptionsFlow):
    """Connection and status-check settings."""

    async def async_step_init(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        if user_input is not None:
            user_input[CONF_BASE_URL] = (user_input.get(CONF_BASE_URL) or "").strip()
            return self.async_create_entry(data={**self.config_entry.options, **user_input})
        opts = self.config_entry.options
        return self.async_show_form(
            step_id="init",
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
