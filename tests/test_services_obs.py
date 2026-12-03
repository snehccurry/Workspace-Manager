"""The WebSocket client and the obs-websocket v5 integration, against a fake OBS on loopback.

The fake server listens on 127.0.0.1 with a random port for the length of one test only.
"""

from __future__ import annotations

import base64
import hashlib
import json
import struct
from typing import Any

import pytest
from PySide6.QtNetwork import QHostAddress, QTcpServer, QTcpSocket

from wsm.platform.desktops import FakeBackend
from wsm.services import websocket as ws
from wsm.services.desktops import DesktopService
from wsm.services.obs import ObsError, ObsService, auth_string

# --------------------------------------------------------------------------- frames


def test_accept_key_rfc6455_example() -> None:
    assert ws.accept_key("dGhlIHNhbXBsZSBub25jZQ==") == "s3pPLMBiTxaQ9kYGzzhZRbK+xOo="


@pytest.mark.parametrize("size", [0, 5, 125, 126, 65535, 65536, 70000])
def test_frames_round_trip(size: int) -> None:
    payload = bytes(range(256)) * (size // 256) + bytes(size % 256)
    for mask in (True, False):
        frame = ws.encode_frame(ws.OP_TEXT, payload, mask=mask)
        assert list(ws.FrameDecoder().feed(frame)) == [(ws.OP_TEXT, payload)]


def test_decoder_handles_partial_and_fragmented_frames() -> None:
    dec = ws.FrameDecoder()
    data = ws.encode_frame(ws.OP_TEXT, b"hel", fin=False) + ws.encode_frame(ws.OP_PING, b"!") + ws.encode_frame(0x0, b"lo")
    out: list[tuple[int, bytes]] = []
    for i in range(len(data)):  # one byte at a time
        out += list(dec.feed(data[i : i + 1]))
    assert out == [(ws.OP_PING, b"!"), (ws.OP_TEXT, b"hello")]
    with pytest.raises(ValueError):
        list(ws.FrameDecoder().feed(ws.encode_frame(0x0, b"orphan")))


def test_auth_string_matches_the_protocol() -> None:
    password, salt, challenge = "supersecret", "lM1GncleQOaCu9lT1yeUZhFYnqhsLLP1G5lAGo3ixaI=", "+IxH4CnCiqpX1rM9scsNynZzbOe4KhDeYcTNS3PDaeY="
    secret = base64.b64encode(hashlib.sha256((password + salt).encode()).digest()).decode()
    expected = base64.b64encode(hashlib.sha256((secret + challenge).encode()).digest()).decode()
    assert auth_string(password, salt, challenge) == expected


# --------------------------------------------------------------------------- fake OBS


class FakeObs:
    """Just enough obs-websocket v5: handshake, Hello/Identify/Identified, two requests."""

    def __init__(self, password: str = "", scenes: tuple[str, ...] = ("Ending", "Live", "Starting soon")) -> None:
        self.server = QTcpServer()
        assert self.server.listen(QHostAddress.SpecialAddress.LocalHost, 0)
        self.port = self.server.serverPort()
        self.server.newConnection.connect(self._on_connection)
        self.password = password
        self.scenes = list(scenes)
        self.program = ""
        self.requests: list[dict[str, Any]] = []
        self.identify: dict[str, Any] | None = None
        self.socks: list[QTcpSocket] = []
        self._state: dict[int, dict[str, Any]] = {}

    def close(self) -> None:
        for s in self.socks:
            s.abort()
        self.server.close()

    def _on_connection(self) -> None:
        while self.server.hasPendingConnections():
            sock = self.server.nextPendingConnection()
            self.socks.append(sock)
            self._state[id(sock)] = {"head": b"", "open": False, "dec": ws.FrameDecoder()}
            sock.readyRead.connect(lambda s=sock: self._on_read(s))

    def _send(self, sock: QTcpSocket, op: int, d: dict[str, Any]) -> None:
        sock.write(ws.encode_frame(ws.OP_TEXT, json.dumps({"op": op, "d": d}).encode(), mask=False))

    def _on_read(self, sock: QTcpSocket) -> None:
        st = self._state[id(sock)]
        data = bytes(sock.readAll().data())
        if not st["open"]:
            st["head"] += data
            if b"\r\n\r\n" not in st["head"]:
                return
            head, _, data = st["head"].partition(b"\r\n\r\n")
            key = next(line.split(":", 1)[1].strip() for line in head.decode().split("\r\n") if line.lower().startswith("sec-websocket-key"))
            sock.write(
                (
                    "HTTP/1.1 101 Switching Protocols\r\nUpgrade: websocket\r\nConnection: Upgrade\r\n"
                    f"Sec-WebSocket-Accept: {ws.accept_key(key)}\r\nSec-WebSocket-Protocol: obswebsocket.json\r\n\r\n"
                ).encode()
            )
            st["open"] = True
            hello: dict[str, Any] = {"obsWebSocketVersion": "5.5.0", "rpcVersion": 1}
            if self.password:
                hello["authentication"] = {"salt": "salt", "challenge": "challenge"}
            self._send(sock, 0, hello)
        for op, payload in st["dec"].feed(data):
            if op != ws.OP_TEXT:
                continue
            msg = json.loads(payload)
            if msg["op"] == 1:
                self.identify = msg["d"]
                if self.password and msg["d"].get("authentication") != auth_string(self.password, "salt", "challenge"):
                    sock.write(ws.encode_frame(ws.OP_CLOSE, struct.pack("!H", 4009) + b"Authentication failed.", mask=False))
                    sock.disconnectFromHost()
                    return
                self._send(sock, 2, {"negotiatedRpcVersion": 1})
            elif msg["op"] == 6:
                d = msg["d"]
                self.requests.append(d)
                status: dict[str, Any] = {"result": True, "code": 100}
                data_out: dict[str, Any] = {}
                if d["requestType"] == "GetSceneList":
                    data_out = {"scenes": [{"sceneName": s, "sceneIndex": i} for i, s in enumerate(self.scenes)]}
                elif d["requestType"] == "SetCurrentProgramScene":
                    name = d["requestData"]["sceneName"]
                    if name in self.scenes:
                        self.program = name
                    else:
                        status = {"result": False, "code": 600, "comment": f"No source was found by the name of `{name}`."}
                self._send(sock, 7, {"requestType": d["requestType"], "requestId": d["requestId"], "requestStatus": status, "responseData": data_out})


@pytest.fixture
def fake_obs(qapp: Any):  # type: ignore[no-untyped-def]
    server = FakeObs()
    yield server
    server.close()


@pytest.fixture
def obs_service(qapp: Any, settings_store, backend: FakeBackend, fake_obs: FakeObs):  # type: ignore[no-untyped-def]
    desktops = DesktopService(backend)
    settings_store.update(obs_port=fake_obs.port, obs_scene_map={"2": "Live", "3": "Missing"})
    service = ObsService(settings_store, desktops, password_reader=lambda stored: stored)
    yield service, desktops
    service.stop()


def test_connects_lists_scenes_and_follows_desktops(qtbot: Any, obs_service, fake_obs: FakeObs, settings_store) -> None:  # type: ignore[no-untyped-def]
    service, desktops = obs_service
    with qtbot.waitSignal(service.scenes_changed, timeout=5000) as sig:
        settings_store.update(obs_enabled=True)
    assert service.status == "connected"
    assert sig.args[0] == ["Starting soon", "Live", "Ending"]  # top-down, like OBS's Scenes dock
    assert fake_obs.identify == {"rpcVersion": 1, "eventSubscriptions": 0}
    desktops.switch(1)  # desktop 2 → "Live"
    qtbot.waitUntil(lambda: fake_obs.program == "Live", timeout=3000)
    desktops.switch(0)  # no scene for desktop 1
    desktops.switch(2)  # "Missing" doesn't exist in OBS
    qtbot.waitUntil(lambda: bool(service.last_error), timeout=3000)
    assert "No source" in service.last_error
    assert service.scene_for(0) == ""
    results: list[tuple[bool, str]] = []
    service.set_scene("Ending", lambda ok, err: results.append((ok, err)))
    qtbot.waitUntil(lambda: bool(results), timeout=3000)
    assert results == [(True, "")] and fake_obs.program == "Ending"


def test_password_authentication(qtbot: Any, obs_service, fake_obs: FakeObs, settings_store) -> None:  # type: ignore[no-untyped-def]
    service, _ = obs_service
    fake_obs.password = "hunter2"
    statuses: list[str] = []
    service.status_changed.connect(lambda s, _d: statuses.append(s))
    settings_store.update(obs_enabled=True)
    qtbot.waitUntil(lambda: service.status == "auth_failed", timeout=5000)
    assert service.client.detail == "OBS asks for a password"
    settings_store.update(obs_password="wrong")
    qtbot.waitUntil(lambda: statuses[-1] == "auth_failed" and statuses.count("connecting") >= 2, timeout=5000)
    with qtbot.waitSignal(service.scenes_changed, timeout=5000):
        settings_store.update(obs_password="hunter2")
    assert service.status == "connected"


def test_unreachable_obs_fails_gracefully(qtbot: Any, obs_service, fake_obs: FakeObs, settings_store) -> None:  # type: ignore[no-untyped-def]
    service, desktops = obs_service
    fake_obs.close()  # nothing listens on that port any more
    settings_store.update(obs_enabled=True)
    qtbot.waitUntil(lambda: service.status == "unreachable", timeout=5000)
    assert service._retry.isActive()  # retries quietly
    with pytest.raises(ObsError, match="isn't running"):
        service.set_scene("Live")
    desktops.switch(1)  # a mapped desktop while OBS is away: nothing happens, nothing raises
    errors: list[str] = []
    service.refresh_scenes(lambda _scenes, err: errors.append(err))
    assert errors and errors[0]
    settings_store.update(obs_enabled=False)
    assert service.status == "off" and not service._retry.isActive()


def test_websocket_rejects_a_non_websocket_server(qtbot: Any) -> None:
    server = QTcpServer()
    assert server.listen(QHostAddress.SpecialAddress.LocalHost, 0)
    socks: list[QTcpSocket] = []

    def answer() -> None:
        s = server.nextPendingConnection()
        socks.append(s)
        s.readyRead.connect(lambda: (s.readAll(), s.write(b"HTTP/1.1 404 Not Found\r\nContent-Length: 0\r\n\r\n")))

    server.newConnection.connect(answer)
    client = ws.WebSocketClient()
    try:
        with qtbot.waitSignal(client.disconnected, timeout=5000) as sig:
            client.connect_to("127.0.0.1", server.serverPort())
        assert "refused" in sig.args[0]
        assert not client.is_open and client.send_text("x") is False
    finally:
        client.abort()
        for s in socks:
            s.abort()
        server.close()
