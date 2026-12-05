"""OBS Studio integration over obs-websocket v5 (built into OBS 28 and later).

* :class:`ObsClient` speaks the protocol: ``Hello`` → ``Identify`` (with the salted SHA-256
  challenge when a password is set) → ``Identified``, then ``Request`` / ``RequestResponse``.
  Only two requests are used: ``GetSceneList`` (to offer scene names) and
  ``SetCurrentProgramScene``.
* :class:`ObsService` owns the connection for the app: it connects when OBS support is turned
  on, retries quietly while OBS isn't running (5 s, then up to every 60 s), and switches the OBS
  scene when you switch to a desktop that has a scene assigned (Settings → OBS). When OBS isn't
  running nothing happens and nothing is shown — the status line in Settings says why.
"""

from __future__ import annotations

import base64
import hashlib
import json
import logging
from collections.abc import Callable
from typing import Any

from PySide6.QtCore import QObject, QTimer, Signal

from wsm.services.websocket import WebSocketClient

__all__ = ["ObsClient", "ObsService", "ObsError", "auth_string", "STATUS_TEXT"]

log = logging.getLogger(__name__)

OP_HELLO, OP_IDENTIFY, OP_IDENTIFIED, OP_REQUEST, OP_RESPONSE = 0, 1, 2, 6, 7
CLOSE_AUTH_FAILED = 4009
REQUEST_TIMEOUT_MS = 5000
RETRY_STEPS_MS = (5_000, 10_000, 20_000, 40_000, 60_000)

STATUS_TEXT: dict[str, str] = {
    "off": "Off",
    "connecting": "Connecting…",
    "connected": "Connected",
    "unreachable": "OBS isn't running, or its WebSocket server is off",
    "auth_failed": "Wrong password",
    "error": "Couldn't talk to OBS",
}


class ObsError(RuntimeError):
    """An OBS request failed; ``str(err)`` is user-facing."""


def auth_string(password: str, salt: str, challenge: str) -> str:
    """obs-websocket v5 authentication: base64(sha256(base64(sha256(password + salt)) + challenge))."""
    secret = base64.b64encode(hashlib.sha256((password + salt).encode("utf-8")).digest()).decode("ascii")
    return base64.b64encode(hashlib.sha256((secret + challenge).encode("utf-8")).digest()).decode("ascii")


class ObsClient(QObject):
    """One obs-websocket v5 session."""

    #: off | connecting | connected | unreachable | auth_failed | error
    status_changed = Signal(str, str)  # status, detail

    def __init__(self, parent: QObject | None = None) -> None:
        super().__init__(parent)
        self._ws = WebSocketClient(self, subprotocol="obswebsocket.json")
        self._ws.text_received.connect(self._on_text)
        self._ws.disconnected.connect(self._on_disconnected)
        self._password = ""
        self._status = "off"
        self._detail = ""
        self._next_id = 0
        self._pending: dict[str, tuple[Callable[[dict[str, Any] | None, str], None], QTimer]] = {}

    @property
    def status(self) -> str:
        """Current status key (see :data:`STATUS_TEXT`)."""
        return self._status

    @property
    def detail(self) -> str:
        """Extra text for the status (server message, OBS version)."""
        return self._detail

    @property
    def is_connected(self) -> bool:
        """True once identified."""
        return self._status == "connected"

    def _set_status(self, status: str, detail: str = "") -> None:
        if (status, detail) != (self._status, self._detail):
            self._status, self._detail = status, detail
            self.status_changed.emit(status, detail)

    def open(self, host: str, port: int, password: str = "") -> None:
        """Connect and identify."""
        self._password = password
        self._fail_pending("Reconnecting")
        self._set_status("connecting")
        self._ws.connect_to(host, port)

    def close(self) -> None:
        """Disconnect (status ``off``)."""
        self._fail_pending("Disconnected")
        self._ws.abort()
        self._set_status("off")

    # ------------------------------------------------------------------ protocol
    def _send(self, op: int, d: dict[str, Any]) -> bool:
        return self._ws.send_text(json.dumps({"op": op, "d": d}))

    def _on_text(self, text: str) -> None:
        try:
            msg = json.loads(text)
            op, d = int(msg["op"]), msg.get("d") or {}
        except (ValueError, KeyError, TypeError):
            log.warning("OBS sent something unexpected")
            return
        if op == OP_HELLO:
            ident: dict[str, Any] = {"rpcVersion": 1, "eventSubscriptions": 0}
            auth = d.get("authentication")
            if auth:
                if not self._password:
                    self._ws.abort()
                    self._set_status("auth_failed", "OBS asks for a password")
                    return
                ident["authentication"] = auth_string(self._password, auth.get("salt", ""), auth.get("challenge", ""))
            self._send(OP_IDENTIFY, ident)
        elif op == OP_IDENTIFIED:
            self._set_status("connected", "")
            log.info("Connected to OBS (rpc %s)", d.get("negotiatedRpcVersion"))
        elif op == OP_RESPONSE:
            rid = str(d.get("requestId", ""))
            entry = self._pending.pop(rid, None)
            if entry is None:
                return
            callback, timer = entry
            timer.stop()
            timer.deleteLater()
            status = d.get("requestStatus") or {}
            if status.get("result"):
                callback(d.get("responseData") or {}, "")
            else:
                callback(None, str(status.get("comment") or f"OBS error {status.get('code')}"))

    def _on_disconnected(self, reason: str) -> None:
        self._fail_pending("Disconnected from OBS")
        code = self._ws.close_code
        if code == CLOSE_AUTH_FAILED:
            self._set_status("auth_failed", "")
        elif self._status in ("connecting",) and "listening" in reason.lower():
            self._set_status("unreachable", "")
        elif self._status == "connecting":
            self._set_status("unreachable" if not code else "error", reason)
        elif self._status != "off":
            self._set_status("unreachable", reason)

    def _fail_pending(self, why: str) -> None:
        pending, self._pending = self._pending, {}
        for callback, timer in pending.values():
            timer.stop()
            timer.deleteLater()
            callback(None, why)

    def request(self, request_type: str, data: dict[str, Any] | None, callback: Callable[[dict[str, Any] | None, str], None]) -> bool:
        """Send a request; *callback(response_data or None, error_text)* runs exactly once."""
        if not self.is_connected:
            callback(None, STATUS_TEXT.get(self._status, "Not connected"))
            return False
        self._next_id += 1
        rid = f"wsm-{self._next_id}"
        timer = QTimer(self)
        timer.setSingleShot(True)
        timer.timeout.connect(lambda r=rid: self._timeout(r))
        self._pending[rid] = (callback, timer)
        timer.start(REQUEST_TIMEOUT_MS)
        payload: dict[str, Any] = {"requestType": request_type, "requestId": rid}
        if data:
            payload["requestData"] = data
        self._send(OP_REQUEST, payload)
        return True

    def _timeout(self, rid: str) -> None:
        entry = self._pending.pop(rid, None)
        if entry is not None:
            entry[1].deleteLater()
            entry[0](None, "OBS didn't answer")


class ObsService(QObject):
    """The app's OBS connection and the desktop → scene switching."""

    status_changed = Signal(str, str)
    scenes_changed = Signal(list)

    def __init__(self, settings: Any, desktops: Any, parent: QObject | None = None, *, password_reader: Callable[[str], str] | None = None) -> None:
        super().__init__(parent)
        from wsm.platform import secrets

        self._settings = settings
        self._desktops = desktops
        self._read_password = password_reader or secrets.unprotect
        self.client = ObsClient(self)
        self.client.status_changed.connect(self._on_status)
        self._scenes: list[str] = []
        self._retry = QTimer(self)
        self._retry.setSingleShot(True)
        self._retry.timeout.connect(self.reconnect)
        self._attempt = 0
        self.last_error = ""
        desktops.current_changed.connect(self._on_desktop)
        settings.changed.connect(self._on_setting)

    @property
    def scenes(self) -> list[str]:
        """Scene names from the last GetSceneList."""
        return list(self._scenes)

    @property
    def status(self) -> str:
        """Client status (``off`` when the integration is turned off)."""
        return self.client.status

    def start(self) -> None:
        """Connect when OBS support is on."""
        if self._settings.obs_enabled:
            self.reconnect()

    def stop(self) -> None:
        """Disconnect and stop retrying."""
        self._retry.stop()
        self.client.close()

    def reconnect(self) -> None:
        """(Re)connect now with the current settings."""
        self._retry.stop()
        if not self._settings.obs_enabled:
            self.client.close()
            return
        s = self._settings
        self.client.open(s.obs_host, s.obs_port, self._read_password(s.obs_password))

    def _on_setting(self, key: str) -> None:
        if key in ("obs_enabled", "obs_host", "obs_port", "obs_password"):
            self._attempt = 0
            self.reconnect()

    def _on_status(self, status: str, detail: str) -> None:
        self.status_changed.emit(status, detail)
        if status == "connected":
            self._attempt = 0
            self.refresh_scenes()
        elif status in ("unreachable", "error") and self._settings.obs_enabled:
            delay = RETRY_STEPS_MS[min(self._attempt, len(RETRY_STEPS_MS) - 1)]
            self._attempt += 1
            self._retry.start(delay)

    def refresh_scenes(self, done: Callable[[list[str], str], None] | None = None) -> None:
        """Ask OBS for its scenes."""

        def got(data: dict[str, Any] | None, error: str) -> None:
            if data is not None:
                scenes = [str(s.get("sceneName", "")) for s in data.get("scenes", []) if isinstance(s, dict)]
                # OBS lists scenes bottom-up; show them top-down like OBS's own Scenes dock.
                self._scenes = [s for s in reversed(scenes) if s]
                self.scenes_changed.emit(self.scenes)
            if done is not None:
                done(self.scenes, error)

        self.client.request("GetSceneList", None, got)

    def set_scene(self, name: str, done: Callable[[bool, str], None] | None = None) -> None:
        """Switch OBS's program scene (raises ObsError when not connected)."""
        if not self.client.is_connected:
            raise ObsError(STATUS_TEXT.get(self.client.status, "OBS isn't connected"))

        def got(data: dict[str, Any] | None, error: str) -> None:
            if data is None:
                self.last_error = error
                log.warning("OBS scene %r: %s", name, error)
            if done is not None:
                done(data is not None, error)

        self.client.request("SetCurrentProgramScene", {"sceneName": name}, got)

    def scene_for(self, index: int) -> str:
        """Scene assigned to desktop *index* (0-based), "" for none."""
        return str(self._settings.obs_scene_map.get(str(index + 1), "") or "")

    def _on_desktop(self, _old: int, new: int, _source: str) -> None:
        if not self._settings.obs_enabled:
            return
        scene = self.scene_for(new)
        if not scene:
            return
        if not self.client.is_connected:
            log.debug("OBS scene for desktop %d skipped: %s", new + 1, self.client.status)
            return
        self.set_scene(scene)
