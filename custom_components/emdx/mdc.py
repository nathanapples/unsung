"""Minimal async Secure MDC client for Samsung Color E-Paper (EMDX) panels.

No third-party dependencies. Protocol notes:
  * TCP 1515. The panel sends the banner ``MDCSTART<<TLS>>``, then both sides speak TLS
    (self-signed certificate, not verified). The client writes the PIN as raw bytes and
    the panel answers ``MDCAUTH<<PASS>>`` or ``MDCAUTH<<FAIL:0x01>>`` (wrong PIN) /
    ``MDCAUTH<<FAIL:0x02>>`` (blocked after too many attempts).
  * Request frame ``AA cmd id len data... sum``; response ``AA FF id len ack cmd payload... sum``
    where ``len`` counts ack + cmd + payload and ``sum`` is the low byte of every byte after AA.

Command and sub-command values come from our own decompilation of the Samsung E-Paper
Android app (com.samsung.android.ePaperApp 1.3.3), cross-checked against the protocol
notes of a-elkaim/emdx-controller (ISC), Here-Be-Dragons/samsung-epaper-calendar (MIT)
and lexdoudkin/frontpage (MIT).
"""
from __future__ import annotations

import asyncio
import ssl
from dataclasses import dataclass, field

MDC_PORT = 1515
HEADER = 0xAA
ACK = 0x41
NAK = 0x4E


class MDCError(Exception):
    """Base error."""


class MDCAuthError(MDCError):
    """Wrong PIN or PIN blocked."""

    def __init__(self, message: str, blocked: bool = False) -> None:
        super().__init__(message)
        self.blocked = blocked


class MDCNak(MDCError):
    """The panel refused a command."""


class CMD:
    CLOCK = 0xA7
    TERMS = 0xD2  # large frames
    SERIAL_NUMBER = 0x0B
    SOFTWARE_VERSION = 0x0E
    POWER = 0x11
    BATTERY = 0x1B  # also hosts Wi-Fi MAC and other subs
    SCREEN = 0x21
    DEVICE_NAME = 0x67
    NETWORK_STANDBY = 0xB5
    SLEEP_TIME = 0xC6
    CONTENT = 0xC7
    ORIENTATION = 0xC8
    BUTTON_LOCK = 0x5F
    PICTURE_MODE = 0x71
    CONTRAST = 0x24
    COLOR = 0x27
    GAMMA = 0x96


class SUB:
    TERMS = 0x70
    PIN = 0x87
    SETUP_STATUS = 0xB1
    BATTERY = 0x73
    WIFI_MAC = 0x81
    SLEEP_TIME = 0x81
    CONTENT_DOWNLOAD = 0x53  # with 0x80 len url
    IMMEDIATE_SLEEP = 0x53  # with 0x01 on/off
    THUMBNAIL = 0x54
    CONTENT_PLAYER = 0x81
    ORIENTATION = 0x81
    BG_COLOR = 0x90
    BRIGHTNESS = 0x4F  # under SCREEN
    USB_LOCK = 0x75  # under BATTERY
    DAILY_REFRESH = 0xB0  # under BATTERY


CONTENT_PLAYERS = {1: "custom_app", 3: "usb", 4: "mobile", 5: "vxt"}
BG_COLORS = ["white", "black", "red", "green", "blue", "yellow"]
# Picture modes as the Samsung app names them; "custom" uses the brightness/contrast/gamma/colour values.
PICTURE_MODES = {"vivid": 0x24, "text": 0x25, "custom": 0x22}
# Ranges from the Samsung app's sliders.
PICTURE_RANGES = {"brightness": (-5, 5), "contrast": (0, 50), "gamma": (-3, 3), "color": (0, 50)}
POWER_SOURCES = {0: "battery", 1: "ac", 2: "usb", 3: "wireless"}

# Auto-sleep presets: minutes -> code. 0 = never. Anything else is "custom" (0xF0 hi lo).
SLEEP_PRESETS = {5: 6, 10: 7, 20: 8, 30: 9, 60: 10}


def checksum(data: bytes) -> int:
    return sum(data) & 0xFF


def encode(cmd: int, data: bytes = b"", display_id: int = 0) -> bytes:
    if len(data) > 255:
        raise MDCError("MDC payload too long")
    body = bytes([cmd, display_id, len(data)]) + bytes(data)
    return bytes([HEADER]) + body + bytes([checksum(body)])


def encode_large(cmd: int, data: bytes = b"", display_id: int = 0) -> bytes:
    """Large frame: AA cmd id len_hi len_lo data... sum."""
    body = bytes([cmd, display_id]) + len(data).to_bytes(2, "big") + bytes(data)
    return bytes([HEADER]) + body + bytes([checksum(body)])


def clock_data(t) -> bytes:
    """Date/time register: day, hour(1-12), minute, month, year_hi, year_lo, am."""
    hour = t.hour
    h12, am = (12, 1) if hour == 0 else (hour, 1) if hour < 12 else (12, 0) if hour == 12 else (hour - 12, 0)
    return bytes([t.day, h12, t.minute, t.month, t.year >> 8 & 0xFF, t.year & 0xFF, am])


@dataclass
class Terms:
    agreed: bool | None = None
    url: str | None = None


def parse_terms(data: bytes) -> Terms:
    """Records of code:2 then a 1-byte agreed flag (code 0, 0 = agreed) or len:2 + data
    (code 0xC000 = JSON describing the terms page)."""
    import json  # noqa: PLC0415

    terms = Terms()
    i = 0
    while i + 3 <= len(data):
        code = data[i] << 8 | data[i + 1]
        if code == 0:
            terms.agreed = data[i + 2] == 0
            i += 3
            continue
        if i + 4 > len(data):
            break
        length = data[i + 2] << 8 | data[i + 3]
        body = data[i + 4 : i + 4 + length]
        if code == 0xC000:
            try:
                j = json.loads(body)
                join = lambda kv: "&".join(f"{x.get('key')}={x.get('value')}" for x in kv or [])  # noqa: E731
                terms.url = f"{j.get('URL', '')}/{j.get('OPENAPI', '')}/{j.get('ID', '')}?{join(j.get('PARAM'))}&{join(j.get('SUPPORT'))}"
            except (ValueError, AttributeError):
                pass
        i += length + 4
    return terms


def content_download_data(url: str) -> bytes:
    raw = url.encode()
    if len(raw) > 252:
        raise MDCError(f"URL too long for the panel ({len(raw)} > 252 bytes)")
    return bytes([SUB.CONTENT_DOWNLOAD, 0x80, len(raw)]) + raw


def thumbnail_data(url: str) -> bytes:
    raw = url.encode()
    if len(raw) > 254:
        raise MDCError("thumbnail callback URL too long")
    return bytes([SUB.THUMBNAIL]) + raw


def sleep_time_data(minutes: int) -> bytes:
    if minutes <= 0:
        return bytes([0])
    if minutes in SLEEP_PRESETS:
        return bytes([SLEEP_PRESETS[minutes]])
    if not 5 <= minutes <= 23 * 60 + 59:
        raise MDCError("sleep time must be 5 minutes to 23 h 59 min, or 0 for never")
    return bytes([0xF0, minutes >> 8, minutes & 0xFF])


def parse_sleep_time(data: bytes) -> int | None:
    """Minutes before auto sleep, 0 = never, None = unknown."""
    if not data:
        return None
    if data[0] == 0:
        return 0
    if data[0] == 0xF0 and len(data) >= 3:
        return (data[1] << 8) | data[2]
    for minutes, code in SLEEP_PRESETS.items():
        if code == data[0]:
            return minutes
    return None


def _signed_byte(b: int) -> int:
    return b - 256 if b > 127 else b


def text(payload: bytes) -> str:
    return payload.split(b"\0", 1)[0].decode(errors="replace").strip()


@dataclass
class Battery:
    level: int
    charging: bool
    power_source: str | None
    raw: bytes = field(repr=False, default=b"")

    @property
    def plugged_in(self) -> bool | None:
        if self.power_source is None:
            return None
        return self.power_source != "battery"


def parse_battery(payload: bytes) -> Battery:
    # 73 CC PP HH LL ?? SS : echo, charging, present, health, level, ?, power source
    if len(payload) < 5:
        raise MDCError(f"battery reply too short: {payload.hex()}")
    src = payload[6] if len(payload) > 6 else None
    return Battery(
        level=payload[4],
        charging=payload[1] == 0x01,
        power_source=POWER_SOURCES.get(src) if src is not None else None,
        raw=payload,
    )


def parse_wifi_mac(payload: bytes) -> str | None:
    hexstr = "".join(c for c in text(payload) if c not in ":-")
    if len(hexstr) != 12:
        return None
    try:
        int(hexstr, 16)
    except ValueError:
        return None
    return ":".join(hexstr[i : i + 2] for i in range(0, 12, 2)).upper()


class MDCSession:
    """One authenticated connection. Use ``async with MDCSession(host, pin) as s:``.

    The panel handles one session at a time reliably, so keep sessions short and
    serialize them (the integration does this with a lock).
    """

    def __init__(
        self,
        host: str,
        pin: str,
        *,
        port: int = MDC_PORT,
        display_id: int = 0,
        connect_timeout: float = 10,
        command_timeout: float = 8,
    ) -> None:
        self.host = host
        self.pin = str(pin)
        self.port = port
        self.display_id = display_id
        self.connect_timeout = connect_timeout
        self.command_timeout = command_timeout
        self._reader: asyncio.StreamReader | None = None
        self._writer: asyncio.StreamWriter | None = None
        self._buf = b""

    async def __aenter__(self) -> "MDCSession":
        if self._writer is None:
            await self.connect()
        return self

    async def __aexit__(self, *exc) -> None:
        await self.close()

    async def connect(self) -> None:
        try:
            self._reader, self._writer = await asyncio.wait_for(
                asyncio.open_connection(self.host, self.port), self.connect_timeout
            )
        except (OSError, asyncio.TimeoutError) as err:
            raise MDCError(f"cannot reach {self.host}:{self.port} ({err!r})") from err
        try:
            banner = await self._read_until(b">>", self.connect_timeout)
            if b"MDCSTART<<TLS>>" not in banner:
                raise MDCError(f"unexpected banner {banner!r} (Secure MDC not enabled?)")
            ctx = await asyncio.get_running_loop().run_in_executor(None, _client_ssl_context)
            await self._writer.start_tls(ctx)
            self._buf = b""
            self._writer.write(self.pin.encode())
            await self._writer.drain()
            resp = await self._read_until(b">>", self.connect_timeout)
        except (OSError, asyncio.TimeoutError, ssl.SSLError) as err:
            await self.close()
            raise MDCError(f"handshake with {self.host} failed ({err!r})") from err
        if b"MDCAUTH<<PASS>>" in resp:
            return
        await self.close()
        if b"FAIL:0x02" in resp:
            raise MDCAuthError("PIN blocked after too many attempts", blocked=True)
        if b"FAIL" in resp:
            raise MDCAuthError("wrong PIN")
        raise MDCError(f"unexpected auth reply {resp!r}")

    async def close(self) -> None:
        if self._writer is not None:
            self._writer.close()
            try:
                await asyncio.wait_for(self._writer.wait_closed(), 3)
            except Exception:  # noqa: BLE001 - best effort
                pass
        self._reader = self._writer = None
        self._buf = b""

    async def _read_until(self, marker: bytes, timeout: float) -> bytes:
        async def _inner() -> bytes:
            while marker not in self._buf:
                chunk = await self._reader.read(256)
                if not chunk:
                    raise MDCError("connection closed by panel")
                self._buf += chunk
            idx = self._buf.index(marker) + len(marker)
            out, self._buf = self._buf[:idx], self._buf[idx:]
            return out

        return await asyncio.wait_for(_inner(), timeout)

    async def command(
        self, cmd: int, data: bytes = b"", *, expect_reply: bool = True, large: bool = False
    ) -> bytes:
        """Send a command; return the reply payload (after ack and cmd bytes)."""
        if self._writer is None:
            raise MDCError("not connected")
        frame = encode_large(cmd, data, self.display_id) if large else encode(cmd, data, self.display_id)
        self._writer.write(frame)
        await self._writer.drain()
        if not expect_reply:
            return b""
        try:
            return await asyncio.wait_for(self._read_reply(cmd, large), self.command_timeout)
        except asyncio.TimeoutError as err:
            raise MDCError(f"no reply to command 0x{cmd:02X}") from err

    async def _read_reply(self, cmd: int, large: bool = False) -> bytes:
        head = 5 if large else 4
        while True:
            # Frame: AA FF id len[,len_lo] ack cmd payload sum
            while True:
                start = self._buf.find(bytes([HEADER, 0xFF]))
                if start >= 0 and len(self._buf) >= start + head:
                    length = (
                        self._buf[start + 3] << 8 | self._buf[start + 4] if large else self._buf[start + 3]
                    )
                    if len(self._buf) >= start + head + length + 1:
                        break
                elif start < 0:
                    self._buf = self._buf[-1:]  # keep a possible lone AA
                chunk = await self._reader.read(4096)
                if not chunk:
                    raise MDCError("connection closed by panel")
                self._buf += chunk
            frame = self._buf[start : start + head + length + 1]
            self._buf = self._buf[start + head + length + 1 :]
            if checksum(frame[1:-1]) != frame[-1]:
                raise MDCError("bad checksum in reply")
            ack, rcmd, payload = frame[head], frame[head + 1], frame[head + 2 : -1]
            if rcmd != cmd:
                continue  # stale reply
            if ack == NAK:
                raise MDCNak(f"panel refused command 0x{cmd:02X} ({payload.hex()})")
            return payload

    # ------------------------------------------------------------------ commands
    async def battery(self) -> Battery:
        return parse_battery(await self.command(CMD.BATTERY, bytes([SUB.BATTERY])))

    async def wifi_mac(self) -> str | None:
        p = await self.command(CMD.BATTERY, bytes([SUB.WIFI_MAC]))
        return parse_wifi_mac(p[1:] if p[:1] == bytes([SUB.WIFI_MAC]) else p)

    async def serial_number(self) -> str:
        return text(await self.command(CMD.SERIAL_NUMBER))

    async def software_version(self) -> str:
        return text(await self.command(CMD.SOFTWARE_VERSION))

    async def device_name(self) -> str:
        return text(await self.command(CMD.DEVICE_NAME))

    async def portrait(self) -> bool:
        p = await self.command(CMD.ORIENTATION, bytes([SUB.ORIENTATION]))
        return len(p) > 1 and p[1] == 1

    async def set_portrait(self, portrait: bool) -> None:
        await self.command(CMD.ORIENTATION, bytes([SUB.ORIENTATION, int(portrait)]))

    async def sleep_time(self) -> int | None:
        p = await self.command(CMD.SLEEP_TIME, bytes([SUB.SLEEP_TIME]))
        return parse_sleep_time(p[1:])

    async def set_sleep_time(self, minutes: int) -> None:
        await self.command(CMD.SLEEP_TIME, bytes([SUB.SLEEP_TIME]) + sleep_time_data(minutes))

    async def immediate_sleep(self) -> bool:
        p = await self.command(CMD.CONTENT, bytes([SUB.IMMEDIATE_SLEEP]))
        return p[1:3] == b"\x01\x01"

    async def set_immediate_sleep(self, on: bool) -> None:
        await self.command(CMD.CONTENT, bytes([SUB.IMMEDIATE_SLEEP, 1, int(on)]))

    async def network_standby(self) -> bool:
        p = await self.command(CMD.NETWORK_STANDBY)
        return p[:1] == b"\x01"

    async def set_network_standby(self, on: bool) -> None:
        await self.command(CMD.NETWORK_STANDBY, bytes([int(on)]))

    async def background_color(self) -> str | None:
        p = await self.command(CMD.SCREEN, bytes([SUB.BG_COLOR]))
        idx = p[2] if len(p) > 2 else None
        return BG_COLORS[idx] if idx is not None and idx < len(BG_COLORS) else None

    async def set_background_color(self, color: str) -> None:
        await self.command(CMD.SCREEN, bytes([SUB.BG_COLOR, 0x00, BG_COLORS.index(color)]))

    async def content_player(self) -> str | None:
        p = await self.command(CMD.CONTENT, bytes([SUB.CONTENT_PLAYER]))
        return CONTENT_PLAYERS.get(p[1]) if len(p) > 1 else None

    async def set_content_player(self, player: str) -> None:
        code = next(k for k, v in CONTENT_PLAYERS.items() if v == player)
        await self.command(CMD.CONTENT, bytes([SUB.CONTENT_PLAYER, code]))

    async def content_download(self, manifest_url: str) -> None:
        await self.command(CMD.CONTENT, content_download_data(manifest_url))

    async def request_thumbnail(self, callback_url: str) -> None:
        await self.command(CMD.CONTENT, thumbnail_data(callback_url))

    # ---------------------------------------------------------- first-time setup
    async def set_clock(self, t) -> None:
        await self.command(CMD.CLOCK, clock_data(t))

    async def terms(self) -> Terms:
        p = await self.command(CMD.TERMS, bytes([SUB.TERMS]), large=True)
        return parse_terms(p[1:])

    async def accept_terms(self) -> None:
        """What the Samsung app sends on "Agree". Only call with the user's consent."""
        await self.command(CMD.TERMS, bytes([SUB.TERMS, 0, 0, 0]), large=True)

    async def set_pin(self, pin: str) -> None:
        if len(pin) != 6 or not pin.isdigit():
            raise MDCError("the PIN must be 6 digits")
        await self.command(CMD.BATTERY, bytes([SUB.PIN]) + pin.encode())

    async def set_setup_done(self, done: bool = True) -> None:
        await self.command(CMD.BATTERY, bytes([SUB.SETUP_STATUS, int(done)]))

    async def set_device_name(self, name: str) -> None:
        raw = name.encode()
        if not 1 <= len(raw) <= 64:
            raise MDCError("the device name must be 1-64 bytes")
        await self.command(CMD.DEVICE_NAME, raw)

    # ---- settings the Samsung app shows (formats from its MDC command classes)
    async def button_lock(self) -> bool:
        p = await self.command(CMD.BUTTON_LOCK)
        return bool(p) and p[0] == 1

    async def set_button_lock(self, on: bool) -> None:
        await self.command(CMD.BUTTON_LOCK, bytes([1 if on else 0]))

    async def usb_lock(self) -> bool:
        p = await self.command(CMD.BATTERY, bytes([SUB.USB_LOCK]))
        return len(p) > 2 and p[2] == 1

    async def set_usb_lock(self, on: bool) -> None:
        await self.command(CMD.BATTERY, bytes([SUB.USB_LOCK, 0, 1 if on else 0]))

    async def picture_mode(self) -> str | None:
        p = await self.command(CMD.PICTURE_MODE)
        return next((k for k, v in PICTURE_MODES.items() if p and v == p[0]), None)

    async def set_picture_mode(self, mode: str) -> None:
        await self.command(CMD.PICTURE_MODE, bytes([PICTURE_MODES[mode]]))

    async def brightness(self) -> int | None:
        p = await self.command(CMD.SCREEN, bytes([SUB.BRIGHTNESS]))
        return _signed_byte(p[1]) if len(p) > 1 else None

    async def set_brightness(self, value: int) -> None:
        await self.command(CMD.SCREEN, bytes([SUB.BRIGHTNESS, value & 0xFF]))

    async def contrast(self) -> int | None:
        p = await self.command(CMD.CONTRAST)
        return p[0] if p else None

    async def set_contrast(self, value: int) -> None:
        await self.command(CMD.CONTRAST, bytes([value]))

    async def color(self) -> int | None:
        p = await self.command(CMD.COLOR)
        return p[0] if p else None

    async def set_color(self, value: int) -> None:
        await self.command(CMD.COLOR, bytes([value]))

    async def gamma(self) -> int | None:
        # The panel stores -1..-3 as 17..19.
        p = await self.command(CMD.GAMMA)
        return (16 - p[0] if p[0] > 16 else p[0]) if p else None

    async def set_gamma(self, value: int) -> None:
        await self.command(CMD.GAMMA, bytes([16 - value if value < 0 else value]))

    async def redraw_screen(self) -> None:
        """The app's "refresh now": a full redraw that clears ghosting."""
        await self.command(CMD.BATTERY, bytes([SUB.DAILY_REFRESH, 0, 0]))

    async def set_daily_refresh(self, hour: int, minute: int) -> None:
        await self.command(CMD.BATTERY, bytes([SUB.DAILY_REFRESH, 0x80, 2, hour, minute]))

    async def daily_refresh(self) -> tuple[int, int] | None:
        """(hour, minute) of the next daily full redraw."""
        p = await self.command(CMD.BATTERY, bytes([SUB.DAILY_REFRESH]))
        i = p.find(b"\x81")
        if i < 0 or len(p) < i + 4:
            return None
        return p[i + 2], p[i + 3]

    async def sleep(self) -> None:
        """Sleep now. The panel may drop the connection instead of replying."""
        try:
            await self.command(CMD.POWER, b"\x00")
        except MDCError:
            pass


def _client_ssl_context() -> ssl.SSLContext:
    # Created in an executor: loading defaults touches the filesystem.
    ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
    ctx.check_hostname = False
    ctx.verify_mode = ssl.CERT_NONE
    try:
        ctx.minimum_version = ssl.TLSVersion.MINIMUM_SUPPORTED
        ctx.set_ciphers("DEFAULT:@SECLEVEL=0")
    except (ValueError, ssl.SSLError):
        pass
    return ctx


def wake_on_lan_packet(mac: str) -> bytes:
    raw = bytes.fromhex(mac.replace(":", "").replace("-", ""))
    if len(raw) != 6:
        raise ValueError("bad MAC address")
    return b"\xff" * 6 + raw * 16
