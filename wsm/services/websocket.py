"""A small WebSocket client (RFC 6455) on ``QTcpSocket`` — enough for obs-websocket.

Why not a library: PySide6-Essentials has no QtWebSockets, and the usual Python clients need a
thread or asyncio loop next to Qt's. This client runs on the Qt event loop like everything else:
plain ``ws://`` (obs-websocket listens on localhost without TLS), text frames, fragmented
messages, ping/pong and the closing handshake. Client frames are masked as the RFC requires.
The frame codec is pure (:func:`encode_frame`, :class:`FrameDecoder`) and tested on its own.
"""

from __future__ import annotations

import base64
import hashlib
import logging
import os
import struct
from collections.abc import Iterator

from PySide6.QtCore import QObject, Signal
from PySide6.QtNetwork import QAbstractSocket, QTcpSocket

__all__ = ["WebSocketClient", "encode_frame", "FrameDecoder", "accept_key", "OP_TEXT", "OP_CLOSE", "OP_PING", "OP_PONG"]

log = logging.getLogger(__name__)

OP_CONT = 0x0
OP_TEXT = 0x1
OP_BINARY = 0x2
OP_CLOSE = 0x8
OP_PING = 0x9
OP_PONG = 0xA

_GUID = "258EAFA5-E914-47DA-95CA-C5AB0DC85B11"
MAX_MESSAGE = 16 * 1024 * 1024


def accept_key(key: str) -> str:
    """``Sec-WebSocket-Accept`` value for a ``Sec-WebSocket-Key``."""
    return base64.b64encode(hashlib.sha1((key + _GUID).encode("ascii")).digest()).decode("ascii")


def encode_frame(opcode: int, payload: bytes, *, mask: bool = True, fin: bool = True) -> bytes:
    """One frame. Clients must mask; servers (and test servers) must not."""
    head = bytearray([(0x80 if fin else 0) | (opcode & 0x0F)])
    n = len(payload)
    mbit = 0x80 if mask else 0
    if n < 126:
        head.append(mbit | n)
    elif n < 65536:
        head.append(mbit | 126)
        head += struct.pack("!H", n)
    else:
        head.append(mbit | 127)
        head += struct.pack("!Q", n)
    if not mask:
        return bytes(head) + payload
    key = os.urandom(4)
    masked = bytes(b ^ key[i % 4] for i, b in enumerate(payload))
    return bytes(head) + key + masked


class FrameDecoder:
    """Incremental frame parser: feed bytes, iterate complete ``(opcode, payload)`` messages
    (fragments are joined; control frames come out as they arrive)."""

    def __init__(self) -> None:
        self._buf = bytearray()
        self._frag_op: int | None = None
        self._frag = bytearray()

    def feed(self, data: bytes) -> Iterator[tuple[int, bytes]]:
        """Add *data*; yields every message completed by it."""
        self._buf += data
        while True:
            frame = self._take()
            if frame is None:
                return
            fin, op, payload = frame
            if op >= 0x8:
                yield op, payload
                continue
            if op == OP_CONT:
                if self._frag_op is None:
                    raise ValueError("continuation without a start")
                self._frag += payload
            else:
                self._frag_op = op
                self._frag = bytearray(payload)
            if len(self._frag) > MAX_MESSAGE:
                raise ValueError("message too large")
            if fin:
                op_done = self._frag_op
                done = bytes(self._frag)
                self._frag_op = None
                self._frag = bytearray()
                yield op_done, done  # type: ignore[misc]

    def _take(self) -> tuple[bool, int, bytes] | None:
        b = self._buf
        if len(b) < 2:
            return None
        fin = bool(b[0] & 0x80)
        op = b[0] & 0x0F
        masked = bool(b[1] & 0x80)
        n = b[1] & 0x7F
        pos = 2
        if n == 126:
            if len(b) < 4:
                return None
            n = struct.unpack("!H", bytes(b[2:4]))[0]
            pos = 4
        elif n == 127:
            if len(b) < 10:
                return None
            n = struct.unpack("!Q", bytes(b[2:10]))[0]
            pos = 10
        if n > MAX_MESSAGE:
            raise ValueError("frame too large")
        key = b""
        if masked:
            if len(b) < pos + 4:
                return None
            key = bytes(b[pos : pos + 4])
            pos += 4
        if len(b) < pos + n:
            return None
        payload = bytes(b[pos : pos + n])
        if masked:
            payload = bytes(x ^ key[i % 4] for i, x in enumerate(payload))
        del b[: pos + n]
        return fin, op, payload


class WebSocketClient(QObject):
    """``connect_to(host, port)``, then ``send_text``; ``text_received`` per message."""

    connected = Signal()
    disconnected = Signal(str)  # reason ("" for a normal close)
    text_received = Signal(str)

    def __init__(self, parent: QObject | None = None, *, subprotocol: str | None = None) -> None:
        super().__init__(parent)
        self._sock = QTcpSocket(self)
        self._sock.connected.connect(self._on_tcp_connected)
        self._sock.readyRead.connect(self._on_ready_read)
        self._sock.disconnected.connect(self._on_tcp_disconnected)
        self._sock.errorOccurred.connect(self._on_error)
        self._subprotocol = subprotocol
        self._host = ""
        self._port = 0
        self._key = ""
        self._handshaken = False
        self._head = bytearray()
        self._decoder = FrameDecoder()
        self._closing_reason: str | None = None
        self._down = True
        #: Close code sent by the server (None when the connection just dropped).
        self.close_code: int | None = None

    @property
    def is_open(self) -> bool:
        """True after the opening handshake and until the connection closes."""
        return self._handshaken and self._sock.state() == QAbstractSocket.SocketState.ConnectedState

    def connect_to(self, host: str, port: int) -> None:
        """Open a connection (``connected`` or ``disconnected(reason)`` follows)."""
        self.abort()
        self._host, self._port = host, int(port)
        self._handshaken = False
        self._head = bytearray()
        self._decoder = FrameDecoder()
        self._closing_reason = None
        self._down = False
        self.close_code: int | None = None
        self._sock.connectToHost(host, int(port))

    def send_text(self, text: str) -> bool:
        """Send a text message; False when not connected."""
        if not self.is_open:
            return False
        self._sock.write(encode_frame(OP_TEXT, text.encode("utf-8")))
        return True

    def close(self, reason: str = "") -> None:
        """Start the closing handshake."""
        if self.is_open:
            self._sock.write(encode_frame(OP_CLOSE, struct.pack("!H", 1000)))
            self._sock.flush()
        self._closing_reason = reason
        self._sock.disconnectFromHost()

    def abort(self) -> None:
        """Drop the connection immediately, silently."""
        was = self._sock.state() != QAbstractSocket.SocketState.UnconnectedState
        self._closing_reason = ""
        self._handshaken = False
        self._down = True
        if was:
            self._sock.blockSignals(True)
            self._sock.abort()
            self._sock.blockSignals(False)

    # ------------------------------------------------------------------ socket events
    def _on_tcp_connected(self) -> None:
        self._key = base64.b64encode(os.urandom(16)).decode("ascii")
        lines = [
            "GET / HTTP/1.1",
            f"Host: {self._host}:{self._port}",
            "Upgrade: websocket",
            "Connection: Upgrade",
            f"Sec-WebSocket-Key: {self._key}",
            "Sec-WebSocket-Version: 13",
        ]
        if self._subprotocol:
            lines.append(f"Sec-WebSocket-Protocol: {self._subprotocol}")
        self._sock.write(("\r\n".join(lines) + "\r\n\r\n").encode("ascii"))

    def _on_ready_read(self) -> None:
        data = bytes(self._sock.readAll().data())
        if not self._handshaken:
            self._head += data
            end = self._head.find(b"\r\n\r\n")
            if end < 0:
                if len(self._head) > 16384:
                    self._fail("Not a WebSocket server")
                return
            head = bytes(self._head[:end]).decode("latin-1")
            rest = bytes(self._head[end + 4 :])
            self._head = bytearray()
            if not self._check_handshake(head):
                return
            self._handshaken = True
            self.connected.emit()
            data = rest
            if not data:
                return
        try:
            for op, payload in self._decoder.feed(data):
                self._on_message(op, payload)
        except ValueError as err:
            self._fail(f"Bad data from server: {err}")

    def _check_handshake(self, head: str) -> bool:
        lines = head.split("\r\n")
        status = lines[0].split(" ")
        if len(status) < 2 or status[1] != "101":
            self._fail(f"Server refused the connection ({lines[0].strip()})")
            return False
        headers = {}
        for line in lines[1:]:
            if ":" in line:
                k, v = line.split(":", 1)
                headers[k.strip().lower()] = v.strip()
        if headers.get("sec-websocket-accept") != accept_key(self._key):
            self._fail("Bad WebSocket handshake")
            return False
        return True

    def _on_message(self, op: int, payload: bytes) -> None:
        if op == OP_TEXT:
            self.text_received.emit(payload.decode("utf-8", "replace"))
        elif op == OP_PING:
            self._sock.write(encode_frame(OP_PONG, payload))
        elif op == OP_CLOSE:
            code = struct.unpack("!H", payload[:2])[0] if len(payload) >= 2 else 1005
            reason = payload[2:].decode("utf-8", "replace")
            if self.is_open:
                self._sock.write(encode_frame(OP_CLOSE, payload[:2]))
                self._sock.flush()
            self.close_code = code
            self._closing_reason = "" if code == 1000 else (reason or f"closed ({code})")
            self._sock.disconnectFromHost()

    def _fail(self, reason: str) -> None:
        self._closing_reason = reason
        self._sock.abort()
        self._emit_disconnected()  # no-op when abort() already announced it

    def _on_tcp_disconnected(self) -> None:
        self._emit_disconnected()

    def _emit_disconnected(self) -> None:
        if self._down:
            return
        self._down = True
        reason = self._closing_reason if self._closing_reason is not None else "Connection lost"
        self._handshaken = False
        self._closing_reason = None
        self.disconnected.emit(reason)

    def _on_error(self, error: QAbstractSocket.SocketError) -> None:
        if error == QAbstractSocket.SocketError.RemoteHostClosedError:
            return  # disconnected() follows
        if error == QAbstractSocket.SocketError.ConnectionRefusedError:
            self._closing_reason = "Nothing is listening there (is OBS running?)"
        elif error == QAbstractSocket.SocketError.HostNotFoundError:
            self._closing_reason = "Host not found"
        elif self._closing_reason is None:
            self._closing_reason = self._sock.errorString()
        if self._sock.state() == QAbstractSocket.SocketState.UnconnectedState:
            self._emit_disconnected()
