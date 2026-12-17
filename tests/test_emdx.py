"""End-to-end tests: real HA core, real TLS, fake panel."""
from __future__ import annotations

import io
import json

import pytest
from PIL import Image
from pytest_homeassistant_custom_component.common import MockConfigEntry

from homeassistant import config_entries
from homeassistant.const import CONF_HOST
from homeassistant.core import HomeAssistant
from homeassistant.data_entry_flow import FlowResultType
from homeassistant.helpers import device_registry as dr
from homeassistant.setup import async_setup_component

from custom_components.emdx.const import CONF_BASE_URL, CONF_PIN, DOMAIN

from .fake_panel import PIN, FakePanel


@pytest.fixture(autouse=True)
def auto_enable_custom_integrations(enable_custom_integrations):
    yield


async def _start_network_flow(hass):
    result = await hass.config_entries.flow.async_init(DOMAIN, context={"source": config_entries.SOURCE_USER})
    assert result["type"] is FlowResultType.FORM and result["step_id"] == "network"
    return result


@pytest.fixture
async def panel(socket_enabled):
    p = FakePanel()
    await p.start()
    yield p
    await p.stop()


async def _setup(hass: HomeAssistant) -> MockConfigEntry:
    assert await async_setup_component(hass, "http", {})
    result = await _start_network_flow(hass)
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], {CONF_HOST: "127.0.0.1", CONF_PIN: PIN}
    )
    assert result["type"] is FlowResultType.CREATE_ENTRY, result
    await hass.async_block_till_done()
    entry = hass.config_entries.async_entries(DOMAIN)[0]
    hass.config_entries.async_update_entry(entry, options={CONF_BASE_URL: "http://127.0.0.1:8123", "scan_interval": 10, "auto_wake": False})
    await hass.async_block_till_done()
    return hass.config_entries.async_entries(DOMAIN)[0]


def _ent(hass, domain, suffix):
    matches = [s for s in hass.states.async_all(domain) if s.entity_id.endswith(suffix)]
    assert matches, f"no {domain}.*{suffix} in {[s.entity_id for s in hass.states.async_all(domain)]}"
    return matches[0]


async def test_wrong_pin(hass: HomeAssistant, panel: FakePanel) -> None:
    result = await _start_network_flow(hass)
    result = await hass.config_entries.flow.async_configure(result["flow_id"], {CONF_HOST: "127.0.0.1", CONF_PIN: "000000"})
    assert result["type"] is FlowResultType.FORM
    assert result["errors"] == {"base": "invalid_pin"}
    assert panel.auth_attempts == [b"000000"]  # exactly one attempt, bare PIN


async def test_setup_and_entities(hass: HomeAssistant, panel: FakePanel) -> None:
    entry = await _setup(hass)
    assert entry.title == "EM32DX-ABCD"
    assert entry.unique_id == "SERIAL0001"
    assert entry.data["mac"] == "A1:B2:C3:D4:E5:F6"
    assert _ent(hass, "sensor", "_battery").state == "87"
    assert _ent(hass, "sensor", "_power_source").state == "usb"
    assert _ent(hass, "binary_sensor", "_awake").state == "on"
    assert _ent(hass, "select", "_orientation").state == "landscape"
    assert _ent(hass, "select", "_sleep_after").state == "20_min"
    assert entry.runtime_data.data.content_player == "mobile"  # select hidden by default
    assert _ent(hass, "select", "_background_colour").state == "white"
    assert _ent(hass, "switch", "_network_standby").state == "on"
    assert _ent(hass, "switch", "_sleep_right_after_new_content").state == "off"


async def test_settings_send_right_bytes(hass: HomeAssistant, panel: FakePanel) -> None:
    await _setup(hass)
    panel.received.clear()
    await hass.services.async_call("select", "select_option",
        {"entity_id": _ent(hass, "select", "_orientation").entity_id, "option": "portrait"}, blocking=True)
    await hass.services.async_call("select", "select_option",
        {"entity_id": _ent(hass, "select", "_sleep_after").entity_id, "option": "2_hours"}, blocking=True)
    await hass.services.async_call("select", "select_option",
        {"entity_id": _ent(hass, "select", "_sleep_after").entity_id, "option": "never"}, blocking=True)
    await hass.services.async_call("select", "select_option",
        {"entity_id": _ent(hass, "select", "_background_colour").entity_id, "option": "black"}, blocking=True)
    await hass.services.async_call("switch", "turn_off",
        {"entity_id": _ent(hass, "switch", "_network_standby").entity_id}, blocking=True)
    await hass.services.async_call("switch", "turn_on",
        {"entity_id": _ent(hass, "switch", "_sleep_right_after_new_content").entity_id}, blocking=True)
    sets = [(c, d.hex()) for c, d in panel.received]
    assert (0xC8, "8101") in sets
    assert (0xC6, "81f00078") in sets  # custom 120 minutes
    assert (0xC6, "8100") in sets  # never
    assert (0x21, "900001") in sets
    assert (0xB5, "00") in sets
    assert (0xC7, "530101") in sets
    assert panel.state["portrait"] == 1
    assert _ent(hass, "select", "_orientation").state == "portrait"
    assert _ent(hass, "switch", "_network_standby").state == "off"


async def test_show_image_end_to_end(hass: HomeAssistant, panel: FakePanel, hass_client_no_auth, tmp_path) -> None:
    await _setup(hass)
    # Portrait, so the image must come out 1440x2560
    await hass.services.async_call("select", "select_option",
        {"entity_id": _ent(hass, "select", "_orientation").entity_id, "option": "portrait"}, blocking=True)
    src = tmp_path / "photo.jpg"
    Image.new("RGB", (800, 600), (200, 30, 30)).save(src)
    hass.config.allowlist_external_dirs = {str(tmp_path)}
    device = dr.async_get(hass).async_get_device(identifiers={(DOMAIN, "SERIAL0001")})

    resp = await hass.services.async_call(DOMAIN, "show_image",
        {"device_id": device.id, "file": str(src), "fit": "cover", "wait": 0},
        blocking=True, return_response=True)
    (result,) = resp["panels"].values()
    assert len(panel.download_urls) == 1
    url = panel.download_urls[0]
    assert url == result["manifest_url"] and len(url) <= 252
    assert url.startswith("http://127.0.0.1:8123/api/emdx/")

    # Be the panel: fetch manifest, then image (no User-Agent, like the real panel).
    client = await hass_client_no_auth()
    path = url.split("8123", 1)[1]
    r = await client.get(path, skip_auto_headers=["User-Agent"])
    assert r.status == 200
    raw = await r.read()
    assert b"http:\\/\\/" in raw and b"http://" not in raw  # every slash escaped
    doc = json.loads(raw)
    item = doc["schedule"][0]["contents"][0]
    assert doc["content_type"] == "ImageContent" and doc["deploy_type"] == "MOBILE"
    assert item["duration"] == 91326 and isinstance(item["file_size"], str)
    assert item["file_name"] == item["file_id"] + ".png"

    img_path = item["image_url"].split("://", 1)[1].split("/", 1)[1]
    r = await client.get("/" + img_path, skip_auto_headers=["User-Agent"])
    assert r.status == 200
    png = await r.read()
    assert str(len(png)) == item["file_size"]
    assert Image.open(io.BytesIO(png)).size == (1440, 2560)
    await hass.async_block_till_done()
    assert _ent(hass, "sensor", "_last_image_delivered").state not in ("unknown", "unavailable")

    # Same image again -> same id (panel will skip it); force -> new id.
    await hass.services.async_call(DOMAIN, "show_image",
        {"device_id": device.id, "file": str(src), "fit": "cover", "wait": 0}, blocking=True)
    await hass.services.async_call(DOMAIN, "show_image",
        {"device_id": device.id, "file": str(src), "fit": "cover", "wait": 0, "force": True}, blocking=True)
    ids = [u.rsplit("/", 1)[1] for u in panel.download_urls]
    assert ids[0] == ids[1] and ids[2] != ids[0]

    # Unknown token -> 404
    r = await client.get("/api/emdx/deadbeef/manifest/x.json")
    assert r.status == 404


async def test_screen_preview(hass: HomeAssistant, panel: FakePanel, hass_client_no_auth) -> None:
    await _setup(hass)
    import asyncio
    import aiohttp

    task = hass.async_create_task(
        hass.services.async_call("button", "press",
            {"entity_id": _ent(hass, "button", "_refresh_screen_preview").entity_id}, blocking=True))
    for _ in range(50):
        if panel.thumbnail_urls:
            break
        await asyncio.sleep(0.05)
    cb = panel.thumbnail_urls[0]
    assert cb.endswith("/device-thumbnail")
    jpg = io.BytesIO()
    Image.new("RGB", (320, 180), (0, 0, 255)).save(jpg, format="JPEG")
    form = aiohttp.FormData()
    form.add_field("device_id", "SERIAL0001")
    form.add_field("thumbnail_1.jpg", jpg.getvalue(), filename="thumbnail_1.jpg", content_type="image/jpeg")
    client = await hass_client_no_auth()
    r = await client.post(cb.split("8123", 1)[1], data=form)
    assert r.status == 200
    await task
    coord = hass.config_entries.async_entries(DOMAIN)[0].runtime_data
    assert coord.screen_image == jpg.getvalue()


async def test_sleeping_panel_keeps_values(hass: HomeAssistant, panel: FakePanel) -> None:
    entry = await _setup(hass)
    await panel.stop()
    await entry.runtime_data.async_refresh()
    await hass.async_block_till_done()
    assert _ent(hass, "binary_sensor", "_awake").state == "off"
    assert _ent(hass, "sensor", "_battery").state == "87"  # last known value kept


async def test_ssdp_discovery(hass: HomeAssistant, panel: FakePanel) -> None:
    from homeassistant.helpers.service_info.ssdp import SsdpServiceInfo

    info = SsdpServiceInfo(
        ssdp_usn="uuid:x", ssdp_st="urn:schemas-upnp-org:device:MediaRenderer:1",
        ssdp_location="http://127.0.0.1:7676/dmr", upnp={"modelName": "EM32DX", "friendlyName": "Hallway", "manufacturer": "Samsung Electronics"},
    )
    result = await hass.config_entries.flow.async_init(DOMAIN, context={"source": config_entries.SOURCE_SSDP}, data=info)
    assert result["type"] is FlowResultType.FORM and result["step_id"] == "network"
    tv = SsdpServiceInfo(ssdp_usn="uuid:y", ssdp_st="x", ssdp_location="http://10.0.0.9/", upnp={"modelName": "QE55Q80"})
    result = await hass.config_entries.flow.async_init(DOMAIN, context={"source": config_entries.SOURCE_SSDP}, data=tv)
    assert result["type"] is FlowResultType.ABORT and result["reason"] == "not_emdx"


async def test_dhcp_follows_new_ip(hass: HomeAssistant, panel: FakePanel) -> None:
    from homeassistant.helpers.service_info.dhcp import DhcpServiceInfo

    entry = await _setup(hass)
    info = DhcpServiceInfo(ip="192.168.5.77", hostname="em32dx", macaddress="a1b2c3d4e5f6")
    result = await hass.config_entries.flow.async_init(DOMAIN, context={"source": config_entries.SOURCE_DHCP}, data=info)
    assert result["type"] is FlowResultType.ABORT and result["reason"] == "already_configured"
    assert hass.config_entries.async_get_entry(entry.entry_id).data[CONF_HOST] == "192.168.5.77"
    other = DhcpServiceInfo(ip="192.168.5.78", hostname="x", macaddress="001122334455")
    result = await hass.config_entries.flow.async_init(DOMAIN, context={"source": config_entries.SOURCE_DHCP}, data=other)
    assert result["reason"] == "not_emdx"


async def test_show_image_from_uploaded_media(hass: HomeAssistant, panel: FakePanel, tmp_path) -> None:
    """An image uploaded through Home Assistant's media picker ("My media") is sent."""
    entry = await _setup(hass)
    media = tmp_path / "media"
    media.mkdir()
    Image.new("RGB", (1000, 1500), (0, 90, 200)).save(media / "calendar.png")
    hass.config.media_dirs = {"local": str(media)}
    assert await async_setup_component(hass, "media_source", {})
    device = dr.async_get(hass).async_get_device(identifiers={(DOMAIN, "SERIAL0001")})
    resp = await hass.services.async_call(DOMAIN, "show_image", {
        "device_id": device.id,
        "media": {"media_content_id": "media-source://media_source/local/calendar.png",
                  "media_content_type": "image/png"},
        "wait": 0,
    }, blocking=True, return_response=True)
    assert len(panel.download_urls) == 1
    assert entry.runtime_data.last_image_png is not None
    assert list(resp["panels"].values())[0]["manifest_url"] == panel.download_urls[0]


async def test_picture_dropdown(hass: HomeAssistant, panel: FakePanel, tmp_path) -> None:
    """Pictures uploaded to Media → My media → Unsung show up in the dropdown; picking one sends it."""
    import datetime as dt

    from pytest_homeassistant_custom_component.common import async_fire_time_changed

    media = tmp_path / "media"
    media.mkdir()
    hass.config.media_dirs = {"local": str(media)}
    entry = await _setup(hass)
    assert (media / "Unsung").is_dir()  # created for you
    picture = _ent(hass, "select", "_picture")
    assert picture.attributes["options"] == []

    Image.new("RGB", (900, 600), (0, 120, 60)).save(media / "Unsung" / "Garden.jpg")
    Image.new("RGB", (600, 900), (200, 0, 0)).save(media / "Unsung" / "art.png")
    (media / "Unsung" / "notes.txt").write_text("not a picture")
    from homeassistant.util import dt as dt_util

    async_fire_time_changed(hass, dt_util.utcnow() + dt.timedelta(seconds=31))
    await hass.async_block_till_done(wait_background_tasks=True)
    picture = _ent(hass, "select", "_picture")
    assert picture.attributes["options"] == ["art.png", "Garden.jpg"]

    await hass.services.async_call("select", "select_option",
        {"entity_id": picture.entity_id, "option": "Garden.jpg"}, blocking=True)
    assert len(panel.download_urls) == 1
    assert entry.runtime_data.last_image_png is not None
    assert _ent(hass, "select", "_picture").state == "Garden.jpg"


async def test_samsung_app_settings(hass: HomeAssistant, panel: FakePanel) -> None:
    """The settings the Samsung app shows, read from and written to the panel."""
    import datetime as dt

    entry = await _setup(hass)
    await hass.services.async_call("button", "press", {"entity_id": _ent(hass, "button", "_wake").entity_id}, blocking=True)
    assert _ent(hass, "select", "_picture_mode").state == "vivid"
    assert _ent(hass, "number", "_contrast").state == "25"
    assert _ent(hass, "time", "_daily_screen_refresh").state == "03:00:00"
    assert _ent(hass, "text", "_panel_name").state == "EM32DX-ABCD"

    await hass.services.async_call("switch", "turn_on", {"entity_id": _ent(hass, "switch", "_button_lock").entity_id}, blocking=True)
    await hass.services.async_call("switch", "turn_on", {"entity_id": _ent(hass, "switch", "_usb_lock").entity_id}, blocking=True)
    await hass.services.async_call("select", "select_option",
        {"entity_id": _ent(hass, "select", "_picture_mode").entity_id, "option": "custom"}, blocking=True)
    await hass.services.async_call("number", "set_value", {"entity_id": _ent(hass, "number", "_brightness").entity_id, "value": -3}, blocking=True)
    await hass.services.async_call("number", "set_value", {"entity_id": _ent(hass, "number", "_gamma").entity_id, "value": -2}, blocking=True)
    await hass.services.async_call("time", "set_value", {"entity_id": _ent(hass, "time", "_daily_screen_refresh").entity_id, "time": "04:30:00"}, blocking=True)
    await hass.services.async_call("text", "set_value", {"entity_id": _ent(hass, "text", "_panel_name").entity_id, "value": "Kitchen"}, blocking=True)
    await hass.services.async_call("button", "press", {"entity_id": _ent(hass, "button", "_redraw_screen").entity_id}, blocking=True)

    s = panel.state
    assert (s["button_lock"], s["usb_lock"], s["pmode"]) == (1, 1, 0x22)
    assert s["bright"] == 0xFD and s["gamma"] == 18  # -3 and -2 as the panel stores them
    assert s["refresh"] == (4, 30) and panel.name == "Kitchen" and panel.redraws == 1

    # Read back through a fresh poll
    await hass.services.async_call("button", "press", {"entity_id": _ent(hass, "button", "_wake").entity_id}, blocking=True)
    assert _ent(hass, "number", "_brightness").state == "-3"
    assert _ent(hass, "number", "_gamma").state == "-2"
    assert _ent(hass, "time", "_daily_screen_refresh").state == "04:30:00"


async def test_send_switches_content_source_to_mobile(hass: HomeAssistant, panel: FakePanel, tmp_path) -> None:
    await _setup(hass)
    panel.state["player"] = 3  # USB slideshow
    entry = hass.config_entries.async_entries(DOMAIN)[0]
    entry.runtime_data.data.content_player = "usb"
    src = tmp_path / "a.png"
    Image.new("RGB", (100, 100), (0, 0, 0)).save(src)
    hass.config.allowlist_external_dirs = {str(tmp_path)}
    device = dr.async_get(hass).async_get_device(identifiers={(DOMAIN, "SERIAL0001")})
    await hass.services.async_call(DOMAIN, "show_image", {"device_id": device.id, "file": str(src), "wait": 0}, blocking=True)
    assert panel.state["player"] == 4 and len(panel.download_urls) == 1


async def test_add_calendar_under_panel(hass: HomeAssistant, panel: FakePanel, fake_calendars) -> None:
    """'Add calendar' on the panel: settings, colours, a page sent right away, its own entities."""
    import datetime as dt

    from homeassistant.config_entries import SOURCE_RECONFIGURE, SOURCE_USER as SUB_USER
    from homeassistant.helpers import entity_registry as er
    from homeassistant.util import dt as dt_util
    from pytest_homeassistant_custom_component.common import async_fire_time_changed

    entry = await _setup(hass)
    hass.states.async_set("calendar.home", "off", {"friendly_name": "Nathan"})
    hass.states.async_set("calendar.kid", "off", {"friendly_name": "Sage"})
    result = await hass.config_entries.subentries.async_init((entry.entry_id, "calendar"), context={"source": SUB_USER})
    assert result["step_id"] == "user"
    hass.states.async_set("calendar.trips", "off", {"friendly_name": "Trips"})
    weather_calls = []

    async def forecasts(call):
        weather_calls.append(call.data)
        return {"weather.home": {"forecast": [
            {"datetime": "2026-05-01T12:00:00+00:00", "condition": "sunny", "temperature": 70, "templow": 50}]}}

    from homeassistant.core import SupportsResponse
    hass.services.async_register("weather", "get_forecasts", forecasts, supports_response=SupportsResponse.ONLY)
    result = await hass.config_entries.subentries.async_configure(result["flow_id"], {
        "calendars": ["calendar.home", "calendar.kid"], "holiday_calendar": "calendar.holidays",
        "view": "three_months", "hours": 6, "dot_calendars": ["calendar.trips"],
        "weather": "weather.home", "todo_list_1": "todo.my_tasks", "todo_list_2": "todo.groceries",
        "font": "ubuntu", "text_size": 16, "letter_spacing": 1, "month_order": "this_month_last"})
    assert result["step_id"] == "colors"
    assert [str(k) for k in result["data_schema"].schema] == [
        "Nathan", "Sage", "holiday_color", "Trips · dots"]
    result = await hass.config_entries.subentries.async_configure(result["flow_id"], {
        "Nathan": "red", "Sage": "purple", "holiday_color": "blue", "Trips · dots": "green"})
    assert result["type"] is FlowResultType.CREATE_ENTRY
    await hass.async_block_till_done()
    entry = hass.config_entries.async_get_entry(entry.entry_id)
    (sub,) = entry.subentries.values()
    assert sub.title == "Calendar (3 months)"
    assert sub.data["colors"] == {"calendar.home": "red", "calendar.kid": "purple"}
    assert sub.data["dot_colors"] == {"calendar.trips": "green"} and "day_colors" not in sub.data
    assert sub.data["todo_lists"] == ["todo.my_tasks", "todo.groceries"] and "todo_list_1" not in sub.data
    assert (sub.data["font"], sub.data["text_size"], sub.data["letter_spacing"]) == ("ubuntu", 16, 1)
    assert sub.data["month_order"] == "this_month_last"

    sent_before = len(panel.download_urls)
    async_fire_time_changed(hass, dt_util.utcnow() + dt.timedelta(seconds=3))
    await hass.async_block_till_done()
    assert len(panel.download_urls) == sent_before + 1
    assert weather_calls and weather_calls[0]["type"] == "daily"

    ents = [e for e in er.async_entries_for_config_entry(er.async_get(hass), entry.entry_id)
            if e.config_subentry_id == sub.subentry_id]
    assert {e.domain for e in ents} == {"button", "image", "sensor"}
    device = dr.async_get(hass).async_get(ents[0].device_id)
    panel_device = dr.async_get(hass).async_get_device(identifiers={(DOMAIN, "SERIAL0001")})
    assert device.via_device_id == panel_device.id and device.name == "Calendar (3 months)"

    # Unchanged page isn't sent again on the next run
    async_fire_time_changed(hass, dt_util.utcnow() + dt.timedelta(hours=6, seconds=5))
    await hass.async_block_till_done()
    assert len(panel.download_urls) == sent_before + 1
    button = next(e.entity_id for e in ents if e.domain == "button")
    await hass.services.async_call("button", "press", {"entity_id": button}, blocking=True)
    assert len(panel.download_urls) == sent_before + 2

    # Change it with its gear button
    result = await hass.config_entries.subentries.async_init(
        (entry.entry_id, "calendar"), context={"source": SOURCE_RECONFIGURE, "subentry_id": sub.subentry_id})
    assert result["step_id"] == "reconfigure"
    result = await hass.config_entries.subentries.async_configure(result["flow_id"], {
        "calendars": ["calendar.kid"], "view": "year", "hours": 2})
    result = await hass.config_entries.subentries.async_configure(result["flow_id"], {"Sage": "green_outline"})
    assert result["type"] is FlowResultType.ABORT and result["reason"] == "reconfigure_successful"
    await hass.async_block_till_done()
    sub = hass.config_entries.async_get_entry(entry.entry_id).subentries[sub.subentry_id]
    assert sub.data["calendars"] == ["calendar.kid"] and sub.data["view"] == "year"
    assert sub.data["colors"] == {"calendar.kid": "green_outline"} and sub.data["holiday_calendar"] == ""
