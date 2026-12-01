"""A fake panel speaking the BLE setup protocol (mirrors emdx-controller's FakeDisplay)."""
from __future__ import annotations

import asyncio

from custom_components.emdx import ble_proto as p


class FakeBLEPanel:
    """Implements the Link protocol used by ble_setup.BLESession."""

    def __init__(self, pin: str, ip: str = "127.0.0.1", mtu: int = 23) -> None:
        self.mtu = mtu
        self.pin = pin
        self.salt = bytes(range(16))
        self.cost = 4
        self.authorized = False
        self.ip = ip
        self.address_polls_before_ip = 1
        self.wifi: tuple[str, str] | None = None
        self.received: list[tuple[int, bytes]] = []
        self.closed = False
        self._out: asyncio.Queue[bytes] = asyncio.Queue()
        self._assembling = b""

    # Link protocol
    async def write(self, frame: bytes) -> None:
        more, fragment = frame[0] >> 4 & 1, frame[0] >> 5 & 1
        if not more and not fragment:
            self._handle(frame[2], bytes(frame[3:]))
            return
        body = bytes(frame[6:])
        self._assembling = body if not fragment else self._assembling + body
        if not more:
            payload, self._assembling = self._assembling, b""
            self._handle(payload[0], payload[1:])

    async def recv(self) -> bytes:
        return await self._out.get()

    async def close(self) -> None:
        self.closed = True

    # replies
    def _reply(self, command: int, status: int, data: bytes = b"") -> None:
        self._out.put_nowait(p.header(0, False, False, 1, 2 + len(data)) + bytes([status, command]) + data)

    def _auth_reply(self, command: int, data: bytes) -> None:
        self._out.put_nowait(p.header(0, False, False, 7, 1 + len(data)) + bytes([command]) + data)

    def _handle(self, command: int, data: bytes) -> None:
        self.received.append((command, data))
        if not p.is_auth(command) and not self.authorized:
            return self._reply(command, 33)
        if command == p.START_AUTH:
            if self.authorized:
                return self._auth_reply(p.CONFIRM_AUTH, b"\x01")
            return self._auth_reply(p.QUERY_AUTH, bytes([self.cost]) + self.salt)
        if command == p.ANSWER_AUTH:
            self.authorized = data == p.auth_digest(self.pin, self.cost, self.salt)
            return self._auth_reply(p.CONFIRM_AUTH, bytes([0 if self.authorized else p.AUTH_WRONG_PIN]))
        if command in (p.POE_ACTIVATION, p.GET_CA_CERT_LIST):
            return self._reply(command, 37)  # not supported
        if command == p.NETWORK_TYPE:
            return self._reply(command, 0, b"\x00")
        if command == p.WIFI:
            n = data[0] & 63
            ssid = data[1 : 1 + n].decode()
            pw = data[2 + n : 2 + n + data[1 + n]].decode() if data[0] & 0x40 else ""
            self.wifi = (ssid, pw)
            return self._reply(command, 0)
        if command == p.NETWORK_ADDRESS:
            if data:
                return self._reply(command, 0)
            if self.wifi is None or self.address_polls_before_ip > 0:
                self.address_polls_before_ip -= 1
                return self._reply(command, 0, b"\xC0" + bytes(12))
            ip = bytes(int(x) for x in self.ip.split("."))
            return self._reply(command, 0, b"\xC0" + ip + bytes([127, 0, 0, 254]) + bytes(4))
        return self._reply(command, 37)
