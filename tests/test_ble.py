"""Bluetooth setup flow: fake BLE panel -> Wi-Fi -> fake MDC panel -> config entry."""
from __future__ import annotations

from unittest.mock import patch

import pytest
from bleak.backends.device import BLEDevice

from homeassistant import config_entries
from homeassistant.core import HomeAssistant
from homeassistant.data_entry_flow import FlowResultType
from homeassistant.components.bluetooth import BluetoothServiceInfoBleak
from homeassistant.setup import async_setup_component

from custom_components.emdx import ble_proto as p
from custom_components.emdx.const import DOMAIN

from .fake_ble import FakeBLEPanel
from .fake_panel import PIN, FakePanel

ADDR = "AA:BB:CC:DD:EE:01"


@pytest.fixture(autouse=True)
def auto_enable(enable_custom_integrations, mock_bluetooth):
    yield


@pytest.fixture
async def panel(socket_enabled):
    pnl = FakePanel()
    await pnl.start()
    yield pnl
    await pnl.stop()


def _info(manufacturer: bytes = bytes([0x42, 34, 0b11, 0, 0, 0])) -> BluetoothServiceInfoBleak:
    device = BLEDevice(ADDR, "[Signage] EM32DX", None)
    return BluetoothServiceInfoBleak(
        name="[Signage] EM32DX", address=ADDR, rssi=-60, manufacturer_data={0x75: manufacturer},
        service_data={}, service_uuids=[], source="local", device=device, advertisement=None,
        connectable=True, time=0, tx_power=None,
    )


@pytest.fixture
def ble_panel():
    fake = FakeBLEPanel(PIN)

    async def connect(device, *, old_ble):
        assert device.address == ADDR
        return fake

    with (
        patch("custom_components.emdx.ble_setup.BleakLink.connect", side_effect=connect),
        patch("homeassistant.components.bluetooth.async_ble_device_from_address",
              return_value=BLEDevice(ADDR, "[Signage] EM32DX", None)),
        patch("custom_components.emdx.ble_setup.asyncio.sleep", new=_fast_sleep),
    ):
        yield fake


import asyncio as _asyncio

_real_sleep = _asyncio.sleep


async def _fast_sleep(_delay, *args, **kwargs):
    await _real_sleep(0)


async def _run_progress(hass, result):
    while result["type"] is FlowResultType.SHOW_PROGRESS:
        await hass.async_block_till_done(wait_background_tasks=True)
        result = await hass.config_entries.flow.async_configure(result["flow_id"])
    return result


async def _discover_and_fill(hass, **overrides):
    assert await async_setup_component(hass, "http", {})
    result = await hass.config_entries.flow.async_init(
        DOMAIN, context={"source": config_entries.SOURCE_BLUETOOTH}, data=_info())
    assert result["type"] is FlowResultType.FORM and result["step_id"] == "bluetooth_confirm"
    data = {"setup_pin": PIN, "ssid": "HomeNet", "password": "hunter22", "name": "Hallway", "new_pin": ""}
    data.update(overrides)
    result = await hass.config_entries.flow.async_configure(result["flow_id"], data)
    return await _run_progress(hass, result)


async def test_ignores_other_samsung_devices(hass: HomeAssistant) -> None:
    result = await hass.config_entries.flow.async_init(
        DOMAIN, context={"source": config_entries.SOURCE_BLUETOOTH}, data=_info(bytes([0x42, 4, 0, 0, 0, 0])))
    assert result["type"] is FlowResultType.ABORT and result["reason"] == "not_emdx"


async def test_pin_format(hass: HomeAssistant) -> None:
    result = await hass.config_entries.flow.async_init(
        DOMAIN, context={"source": config_entries.SOURCE_BLUETOOTH}, data=_info())
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], {"setup_pin": "12", "ssid": "x", "password": "", "name": "", "new_pin": ""})
    assert result["errors"] == {"setup_pin": "pin_format"}


async def test_full_setup(hass: HomeAssistant, panel: FakePanel, ble_panel: FakeBLEPanel) -> None:
    result = await _discover_and_fill(hass, new_pin="654321")
    assert result["type"] is FlowResultType.CREATE_ENTRY, result
    assert ble_panel.authorized and ble_panel.wifi == ("HomeNet", "hunter22")
    cmds = [c for c, _ in ble_panel.received]
    assert cmds.index(p.WIFI) > cmds.index(p.ANSWER_AUTH)
    assert (p.NETWORK_ADDRESS, p.DHCP_CONFIG) in ble_panel.received
    # finished over MDC
    assert panel.clock is not None and len(panel.clock) == 7
    assert panel.pin == "654321" and result["data"]["pin"] == "654321"
    assert panel.state["player"] == 4 and panel.setup_done and panel.name == "Hallway"
    assert result["title"] == "Hallway" and result["data"]["host"] == "127.0.0.1"
    assert result["result"].unique_id == "SERIAL0001"
    assert not panel.terms_accepted  # terms were already agreed; nothing sent


async def test_terms_need_explicit_consent(hass: HomeAssistant, panel: FakePanel, ble_panel: FakeBLEPanel) -> None:
    panel.terms_agreed = False
    result = await _discover_and_fill(hass)
    assert result["type"] is FlowResultType.FORM and result["step_id"] == "terms"
    assert result["description_placeholders"]["url"].startswith("https://terms.example/api/7?a=1")
    result = await hass.config_entries.flow.async_configure(result["flow_id"], {"agree": False})
    result = await _run_progress(hass, result)
    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert not panel.terms_accepted  # declined: nothing sent


async def test_terms_accepted(hass: HomeAssistant, panel: FakePanel, ble_panel: FakeBLEPanel) -> None:
    panel.terms_agreed = False
    result = await _discover_and_fill(hass)
    result = await hass.config_entries.flow.async_configure(result["flow_id"], {"agree": True})
    result = await _run_progress(hass, result)
    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert panel.terms_accepted


async def test_wrong_setup_pin(hass: HomeAssistant, panel: FakePanel, ble_panel: FakeBLEPanel) -> None:
    result = await _discover_and_fill(hass, setup_pin="000000")
    assert result["type"] is FlowResultType.ABORT and result["reason"] == "invalid_pin"
    assert ble_panel.wifi is None  # never sent Wi-Fi credentials without authorization
