"""Bluetooth LE first-time setup (Wi-Fi provisioning) through Home Assistant's
Bluetooth stack: a local adapter or an ESPHome Bluetooth proxy.

The flow follows the Samsung app, as documented by a-elkaim/emdx-controller (ISC):
connect over LE, pair (newer firmware: we start "Just Works"; older firmware: the panel
starts it), authorize with the 6-digit PIN shown on the setup screen (bcrypt challenge),
send Wi-Fi settings, then poll until the panel reports an IP address.
"""
from __future__ import annotations

import asyncio
import contextlib
import logging
from typing import Protocol

from bleak.backends.device import BLEDevice
from bleak.exc import BleakError
from bleak_retry_connector import BleakClientWithServiceCache, establish_connection

from . import ble_proto as p

_LOGGER = logging.getLogger(__name__)

CHUNK_DELAY = 0.2
REPLY_TIMEOUT = 20


class BLESetupError(Exception):
    """Setup over Bluetooth failed; message is user-facing."""

    def __init__(self, message: str, reason: str = "ble_failed") -> None:
        super().__init__(message)
        self.reason = reason


class Link(Protocol):
    mtu: int

    async def write(self, frame: bytes) -> None: ...
    async def recv(self) -> bytes: ...
    async def close(self) -> None: ...


class BleakLink:
    """GATT link to the panel's setup characteristic."""

    def __init__(self, client: BleakClientWithServiceCache, char) -> None:
        self.client = client
        self.char = char
        self.mtu = max(23, getattr(client, "mtu_size", 23) or 23)
        self._queue: asyncio.Queue[bytes] = asyncio.Queue()

    @classmethod
    async def connect(cls, ble_device: BLEDevice, *, old_ble: bool) -> "BleakLink":
        for attempt in range(3):
            client = await _connect(ble_device)
            try:
                if not old_ble:
                    # Newer firmware hides the setup service until the link is encrypted
                    # and never starts pairing itself: start LE Secure Connections
                    # "Just Works".
                    await _pair(client)
                char = client.services.get_characteristic(p.COMMAND_UUID) if client.services else None
                if char is not None:
                    link = cls(client, char)
                    await client.start_notify(char, lambda _c, data: link._queue.put_nowait(bytes(data)))
                    if old_ble:
                        await link._bond_by_protected_write()
                    return link
                # Services may have been cached before pairing revealed the setup service.
                _LOGGER.debug("setup characteristic not visible (attempt %d); refreshing", attempt + 1)
                with contextlib.suppress(Exception):
                    await client.clear_cache()
            except BaseException:
                with contextlib.suppress(Exception):
                    await client.disconnect()
                raise
            with contextlib.suppress(Exception):
                await client.disconnect()
            await asyncio.sleep(2)
        raise BLESetupError(
            "The panel's setup service did not appear. If the panel is not in setup mode, "
            "factory reset it; a reset also clears a lockout after failed attempts.",
            "ble_service",
        )

    async def _bond_by_protected_write(self) -> None:
        """Older firmware: the first write to the protected characteristic makes the OS
        bond (the panel shows a passkey). Then discard the stale reply."""
        for frame in p.encode_request(p.START_AUTH, b"", p.OP_AUTHORIZATION, self.mtu):
            with contextlib.suppress(BleakError):
                await self.write(frame)
        await asyncio.sleep(1.5)
        while not self._queue.empty():
            self._queue.get_nowait()

    async def write(self, frame: bytes) -> None:
        await self.client.write_gatt_char(self.char, frame, response=True)

    async def recv(self) -> bytes:
        return await self._queue.get()

    async def close(self) -> None:
        with contextlib.suppress(Exception):
            await self.client.stop_notify(self.char)
        # Forget the bond like the Samsung app does, so a later setup starts clean.
        with contextlib.suppress(Exception):
            await self.client.unpair()
        with contextlib.suppress(Exception):
            await self.client.disconnect()


async def _connect(ble_device: BLEDevice) -> BleakClientWithServiceCache:
    try:
        return await establish_connection(
            BleakClientWithServiceCache, ble_device, ble_device.name or ble_device.address, max_attempts=3
        )
    except (BleakError, asyncio.TimeoutError) as err:
        raise BLESetupError(
            f"Could not connect over Bluetooth ({err}). Move the panel closer to Home Assistant "
            "or an ESPHome Bluetooth proxy.",
            "ble_connect",
        ) from err


async def _pair(client) -> None:
    try:
        await asyncio.wait_for(client.pair(), 25)
    except NotImplementedError as err:
        raise BLESetupError(
            "This Bluetooth adapter or proxy cannot pair. Use the Home Assistant host's adapter "
            "or update ESPHome on the proxy.",
            "ble_pair",
        ) from err
    except asyncio.TimeoutError:
        # BlueZ's Pair() may never return although pairing completed; carry on and
        # let service discovery tell.
        _LOGGER.debug("pair() timed out; continuing")
    except BleakError as err:
        if "already" not in str(err).lower():
            raise BLESetupError(f"The panel refused Bluetooth pairing ({err}).", "ble_pair") from err
    await asyncio.sleep(1)


class BLESession:
    """Command/response session over a Link."""

    def __init__(self, link: Link, reply_timeout: float = REPLY_TIMEOUT) -> None:
        self.link = link
        self.reply_timeout = reply_timeout
        self._reasm = p.Reassembler()

    async def request(self, command: int, data: bytes = b"", op: int = p.OP_REQUEST) -> bytes:
        frames = p.encode_request(command, data, op, self.link.mtu)
        for frame in frames:
            if len(frames) > 1:
                await asyncio.sleep(CHUNK_DELAY)
            await self.link.write(frame)

        async def wait() -> bytes:
            while True:
                reply = self._reasm.feed(await self.link.recv())
                if reply is None or not p.replies_to(command, reply.command):
                    continue
                if reply.status:
                    raise p.BLEStatusError(command, reply.status)
                return reply.data

        try:
            return await asyncio.wait_for(wait(), self.reply_timeout)
        except asyncio.TimeoutError as err:
            raise BLESetupError(f"No reply from the panel to Bluetooth command {command}.") from err

    async def authorize(self, pin: str) -> int:
        result, cost, salt = p.parse_challenge(await self.request(p.START_AUTH, op=p.OP_AUTHORIZATION))
        if result is not None:
            return result
        digest = p.auth_digest(pin, cost, salt)
        reply = await self.request(p.ANSWER_AUTH, digest, p.OP_AUTHORIZATION)
        if not reply:
            raise BLESetupError("Empty authorization answer from the panel.")
        return reply[0]

    async def _optional(self, command: int, data: bytes = b"") -> bytes | None:
        try:
            return await self.request(command, data)
        except p.BLEStatusError:
            return None

    async def configure_wifi(self, ssid: str, password: str, poe_pause: float = 3) -> None:
        await self._optional(p.POE_ACTIVATION)  # probes, like the app
        await self._optional(p.GET_CA_CERT_LIST)
        await self._optional(p.POE_ACTIVATION, b"\x00")
        await asyncio.sleep(poe_pause)
        await self.request(p.NETWORK_TYPE, p.NETWORK_TYPE_WIFI)
        await self.request(p.WIFI, p.wifi_data(ssid, password))
        await self.request(p.NETWORK_ADDRESS, p.DHCP_CONFIG)

    async def wait_for_address(self, timeout: float = 90, poll: float = 3) -> p.NetworkAddress:
        loop = asyncio.get_running_loop()
        deadline = loop.time() + timeout
        while True:
            addr = p.parse_network_address(await self.request(p.NETWORK_ADDRESS))
            if addr.ip != "0.0.0.0":
                return addr
            if loop.time() >= deadline:
                raise BLESetupError(
                    "The panel did not join Wi-Fi. Check the network name and password "
                    "(2.4 GHz and 5 GHz are both supported, but hidden networks may not be).",
                    "wifi_failed",
                )
            await asyncio.sleep(poll)


async def provision_wifi(
    link: Link, pin: str, ssid: str, password: str, *, auth_pause: float = 2, poe_pause: float = 3,
    address_timeout: float = 90, address_poll: float = 3,
) -> p.NetworkAddress:
    """Bluetooth phase of setup. Returns the panel's new address."""
    s = BLESession(link)
    await asyncio.sleep(auth_pause)  # the app waits 2 s before authorizing
    result = await s.authorize(pin)
    if result == p.AUTH_WRONG_PIN:
        raise BLESetupError("Wrong setup PIN: use the 6 digits under the QR code on the panel.", "invalid_pin")
    if result not in (p.AUTH_SUCCESS, p.AUTH_ALREADY):
        raise BLESetupError(f"The panel refused Bluetooth authorization (code {result}).", "ble_auth")
    await s.configure_wifi(ssid, password, poe_pause)
    return await s.wait_for_address(address_timeout, address_poll)
