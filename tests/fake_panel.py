"""A fake EMDX panel: Secure MDC over real TLS on 127.0.0.1, with settings state."""
from __future__ import annotations

import asyncio
import os
import ssl
import subprocess
import tempfile

PIN = "123456"


def _checksum(b: bytes) -> int:
    return sum(b) & 0xFF


def _reply(cmd: int, payload: bytes, ack: int = 0x41) -> bytes:
    body = bytes([0xFF, 0, 2 + len(payload), ack, cmd]) + payload
    return b"\xAA" + body + bytes([_checksum(body)])


class FakePanel:
    def __init__(self, port: int = 1515) -> None:
        self.port = port
        self.state = {
            "battery": 87, "power": 2, "portrait": 0, "sleep": bytes([8]), "immediate": 0,
            "standby": 1, "bg": 0, "player": 4,
        }
        self.received: list[tuple[int, bytes]] = []
        self.download_urls: list[str] = []
        self.thumbnail_urls: list[str] = []
        self.auth_attempts: list[bytes] = []
        self.server = None
        d = tempfile.mkdtemp()
        self.cert, self.key = os.path.join(d, "c.pem"), os.path.join(d, "k.pem")
        subprocess.run(
            ["openssl", "req", "-x509", "-newkey", "rsa:2048", "-nodes", "-keyout", self.key,
             "-out", self.cert, "-days", "1", "-subj", "/CN=emdx"],
            check=True, capture_output=True,
        )

    async def start(self) -> None:
        self.server = await asyncio.start_server(self._handle, "127.0.0.1", self.port)

    async def stop(self) -> None:
        if self.server:
            self.server.close()
            await self.server.wait_closed()
            self.server = None

    async def _handle(self, r: asyncio.StreamReader, w: asyncio.StreamWriter) -> None:
        try:
            w.write(b"MDCSTART<<TLS>>")
            await w.drain()
            ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
            ctx.load_cert_chain(self.cert, self.key)
            await w.start_tls(ctx)
            pin = await r.read(64)
            self.auth_attempts.append(pin)
            if pin != PIN.encode():
                w.write(b"MDCAUTH<<FAIL:0x01>>")
                await w.drain()
                return
            w.write(b"MDCAUTH<<PASS>>")
            await w.drain()
            buf = b""
            while True:
                chunk = await r.read(1024)
                if not chunk:
                    return
                buf += chunk
                while len(buf) >= 5 and len(buf) >= 5 + buf[3]:
                    frame, buf = buf[: 5 + buf[3]], buf[5 + buf[3]:]
                    assert frame[0] == 0xAA
                    assert _checksum(frame[1:-1]) == frame[-1], "bad checksum from client"
                    cmd, data = frame[1], frame[4:-1]
                    self.received.append((cmd, data))
                    resp = self._respond(cmd, data)
                    if resp is not None:
                        w.write(resp)
                        await w.drain()
        except (ConnectionError, ssl.SSLError, asyncio.IncompleteReadError):
            pass
        finally:
            w.close()

    def _respond(self, cmd: int, data: bytes) -> bytes | None:
        s = self.state
        sub = data[:1]
        if cmd == 0x0B:
            return _reply(cmd, b"SERIAL0001\0")
        if cmd == 0x0E:
            return _reply(cmd, b"S-RSEDWWC-1130.7")
        if cmd == 0x67:
            return _reply(cmd, b"EM32DX-ABCD")
        if cmd == 0x1B and sub == b"\x73":
            return _reply(cmd, bytes([0x73, 1, 1, 1, s["battery"], 2, s["power"]]))
        if cmd == 0x1B and sub == b"\x81":
            return _reply(cmd, b"\x81" + b"a1b2c3d4e5f6")
        if cmd == 0xC8:
            if len(data) > 1:
                s["portrait"] = data[1]
            return _reply(cmd, bytes([0x81, s["portrait"]]))
        if cmd == 0xC6:
            if len(data) > 1:
                s["sleep"] = data[1:]
            return _reply(cmd, b"\x81" + s["sleep"])
        if cmd == 0xB5:
            if data:
                s["standby"] = data[0]
            return _reply(cmd, bytes([s["standby"]]))
        if cmd == 0x21 and sub == b"\x90":
            if len(data) > 2:
                s["bg"] = data[2]
            return _reply(cmd, bytes([0x90, 0, s["bg"]]))
        if cmd == 0xC7:
            if sub == b"\x81":
                if len(data) > 1:
                    s["player"] = data[1]
                return _reply(cmd, bytes([0x81, s["player"]]))
            if sub == b"\x53" and len(data) > 1 and data[1] == 0x80:
                assert data[2] == len(data) - 3
                self.download_urls.append(data[3:].decode())
                return _reply(cmd, b"\x53")
            if sub == b"\x53":
                if len(data) > 2:
                    s["immediate"] = data[2]
                return _reply(cmd, bytes([0x53, 1, s["immediate"]]))
            if sub == b"\x54":
                self.thumbnail_urls.append(data[1:].decode())
                return _reply(cmd, b"\x54")
        if cmd == 0x11:
            return None  # panel drops off instead of answering
        return _reply(cmd, b"", ack=0x4E)
