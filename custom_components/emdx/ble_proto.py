"""EMDX Bluetooth LE setup protocol (pure functions, no I/O).

Ported from a-elkaim/emdx-controller (ISC licence, Copyright (c) the emdx-controller
authors), which reverse engineered it from the Samsung ePaper Android app 1.3.3.

Frames written to the "CMDDeviceSetting" characteristic::

    request    [h0 h1] cmd data...          h0 = id:2 frag:1 more:1 op:3 len_hi:1, h1 = len_lo
    reply      [h0 h1] status cmd data...   status & 0x3F, 0 = success
    auth reply [h0 h1] cmd data...          (commands 1-4 carry no status byte)

Payloads larger than the MTU are split into chunks prefixed with a 4-byte big-endian
total size (first chunk) or offset (later chunks).
"""
from __future__ import annotations

import ipaddress
from dataclasses import dataclass, field

import bcrypt

SERVICE_UUID = "53564344-6576-6963-6553-657474696e67"  # "SVCDeviceSetting"
COMMAND_UUID = "434d4444-6576-6963-6553-657474696e67"  # "CMDDeviceSetting"
PAIRING_UUID = "434d4444-6576-6963-6550-616972696e67"  # "CMDDevicePairing"
SAMSUNG_COMPANY_ID = 0x0075
EPD_SERVICE_ID = 34
MAX_MTU = 515

START_AUTH, CONFIRM_AUTH, QUERY_AUTH, ANSWER_AUTH = 1, 2, 3, 4
DEVICE_STATUS = 16
NETWORK_TYPE = 17
NETWORK_ADDRESS = 18
WIFI = 20
SCAN_ACCESS_POINTS = 21
POE_ACTIVATION = 24
GET_CA_CERT_LIST = 35

OP_REQUEST = 0
OP_AUTHORIZATION = 7

STATUS_NAMES = {0: "success", 33: "error", 36: "already exists", 37: "not supported",
                38: "invalid data", 39: "API error", 41: "fragment error", 63: "command-defined error"}

AUTH_SUCCESS, AUTH_ALREADY = 0, 1
AUTH_DENIED, AUTH_BAD_SEQUENCE, AUTH_WRONG_PIN = 128, 129, 130


class BLEProtocolError(Exception):
    """Malformed frame or protocol violation."""


class BLEStatusError(BLEProtocolError):
    def __init__(self, command: int, status: int) -> None:
        super().__init__(f"panel rejected BLE command {command}: {STATUS_NAMES.get(status, status)}")
        self.command = command
        self.status = status


def is_auth(command: int) -> bool:
    return START_AUTH <= command <= ANSWER_AUTH


def header(frag_id: int, fragment: bool, more: bool, op: int, length: int) -> bytes:
    return bytes([
        (frag_id & 3) << 6 | int(fragment) << 5 | int(more) << 4 | (op & 7) << 1 | (length >> 8) & 1,
        length & 0xFF,
    ])


def encode_request(command: int, data: bytes, op: int, mtu: int) -> list[bytes]:
    mtu = min(mtu, MAX_MTU)
    if mtu < 12:
        raise BLEProtocolError(f"MTU {mtu} too small")
    if len(data) + 5 <= mtu - 5:
        return [header(0, False, False, op, 1 + len(data)) + bytes([command]) + bytes(data)]
    payload = bytes([command]) + bytes(data)
    chunk = mtu - 3 - 2 - 4
    count = -(-len(payload) // chunk)
    frames = []
    for i in range(count):
        start = i * chunk
        end = len(payload) if i == count - 1 else start + chunk
        prefix = len(payload) if i == 0 else start
        body_len = 4 + end - start
        frames.append(header(0, i > 0, i < count - 1, op, body_len) + prefix.to_bytes(4, "big") + payload[start:end])
    return frames


@dataclass
class Reply:
    command: int
    status: int
    data: bytes


def decode_reply(frame: bytes) -> Reply:
    if len(frame) < 3:
        raise BLEProtocolError(f"BLE reply too short ({len(frame)} bytes)")
    if frame[0] >> 4 & 1 or frame[0] >> 5 & 1:
        raise BLEProtocolError("unexpected fragment")
    length = (frame[0] & 1) << 8 | frame[1]
    if is_auth(frame[2]):
        end = max(min(2 + length, len(frame)), 3)
        return Reply(frame[2], 0, bytes(frame[3:end]))
    if len(frame) < 4:
        raise BLEProtocolError("BLE reply missing command byte")
    return Reply(frame[3], frame[2] & 0x3F, bytes(frame[4:]))


def replies_to(request: int, reply: int) -> bool:
    if request == START_AUTH:
        return reply in (START_AUTH, CONFIRM_AUTH, QUERY_AUTH)
    if request == ANSWER_AUTH:
        return reply in (ANSWER_AUTH, CONFIRM_AUTH)
    return request == reply


@dataclass
class Reassembler:
    _partial: Reply | None = field(default=None)

    def feed(self, frame: bytes) -> Reply | None:
        if len(frame) < 2:
            raise BLEProtocolError("BLE notification too short")
        more = bool(frame[0] >> 4 & 1)
        fragment = bool(frame[0] >> 5 & 1)
        if not more and not fragment:
            self._partial = None
            return decode_reply(frame)
        if not fragment:
            if len(frame) < 8:
                raise BLEProtocolError("first reply fragment too short")
            self._partial = Reply(frame[7], frame[6] & 0x3F, bytes(frame[8:]))
            return None
        if self._partial is None:
            raise BLEProtocolError("reply fragment without its first part")
        self._partial.data += bytes(frame[6:])
        if more:
            return None
        done, self._partial = self._partial, None
        return done


# ----------------------------------------------------------------- authorization
_B64 = b"./ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789"


def bcrypt_b64_decode(s: str) -> bytes:
    acc = bits = 0
    out = bytearray()
    for ch in s.encode():
        if ch == ord("="):
            break
        v = _B64.find(bytes([ch]))
        if v < 0:
            raise BLEProtocolError(f"invalid bcrypt base64 character {chr(ch)!r}")
        acc = (acc << 6 | v) & 0xFFFF
        bits += 6
        if bits >= 8:
            bits -= 8
            out.append((acc >> bits) & 0xFF)
    return bytes(out[: len(s) * 3 // 4])


def bcrypt_b64_encode(data: bytes) -> str:
    out = []
    acc = bits = 0
    for b in data:
        acc = (acc << 8) | b
        bits += 8
        while bits >= 6:
            bits -= 6
            out.append(_B64[(acc >> bits) & 63])
    if bits:
        out.append(_B64[(acc << (6 - bits)) & 63])
    return bytes(out).decode()


def parse_challenge(data: bytes) -> tuple[int | None, int | None, bytes | None]:
    """Return (result, None, None) for a bare result, or (None, cost, salt) for bcrypt."""
    if not data:
        raise BLEProtocolError("empty authorization challenge")
    if len(data) == 1:
        return data[0], None, None
    return None, data[0] & 31, bytes(data[1:])


def auth_digest(pin: str, cost: int, salt: bytes) -> bytes:
    """The 23-byte hash part of bcrypt($2a$, cost, salt, PIN), as the panel expects."""
    if len(salt) != 16:
        raise BLEProtocolError(f"bcrypt salt must be 16 bytes, got {len(salt)}")
    setting = f"$2a${cost:02d}${bcrypt_b64_encode(salt)[:22]}".encode()
    full = bcrypt.hashpw(pin.encode(), setting).decode()
    return bcrypt_b64_decode(full[-31:])


# ----------------------------------------------------------------- payloads
def wifi_data(ssid: str, password: str) -> bytes:
    s, p = ssid.encode(), password.encode()
    if not 1 <= len(s) <= 32:
        raise BLEProtocolError("Wi-Fi name must be 1-32 bytes")
    if len(p) > 64:
        raise BLEProtocolError("Wi-Fi password must be at most 64 bytes")
    out = bytes([(0x40 if p else 0) | len(s)]) + s
    if p:
        out += bytes([len(p)]) + p
    return out


NETWORK_TYPE_WIFI = b"\x01"
DHCP_CONFIG = b"\xC0" + bytes(12)


@dataclass
class NetworkAddress:
    dhcp: bool
    ip: str
    gateway: str


def parse_network_address(data: bytes) -> NetworkAddress:
    if len(data) < 13:
        raise BLEProtocolError(f"network address reply too short ({len(data)} bytes)")
    return NetworkAddress(
        dhcp=bool(data[0] & 0x80),
        ip=str(ipaddress.IPv4Address(bytes(data[1:5]))),
        gateway=str(ipaddress.IPv4Address(bytes(data[5:9]))),
    )


@dataclass
class Advert:
    setup_mode: bool
    configured: bool
    old_ble: bool


def parse_advert(manufacturer_data: dict[int, bytes]) -> Advert | None:
    """Return the e-paper setup advert, or None for any other Samsung device."""
    data = manufacturer_data.get(SAMSUNG_COMPANY_ID)
    if not data or len(data) <= 5 or data[1] != EPD_SERVICE_ID:
        return None
    return Advert(setup_mode=True, configured=data[2] & 1 == 0, old_ble=data[2] >> 1 & 1 == 0)
