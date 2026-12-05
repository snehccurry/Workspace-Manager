"""The action dispatcher, the command handlers shared by the CLI and the app, and the IPC channel."""

from __future__ import annotations

import threading
from pathlib import Path
from typing import Any

import pytest

from wsm.context import AppContext
from wsm.core.models import Macro, Workspace, WorkspaceDesktop
from wsm.platform import win32
from wsm.platform.desktops import FakeBackend, FakeWindow
from wsm.services import single_instance
from wsm.services.actions import ActionDispatcher
from wsm.services.commands import app_command, desktop_command, desktop_list
from wsm.services.desktops import DesktopService


@pytest.fixture
def dispatcher(ctx: AppContext, backend: FakeBackend, monkeypatch: pytest.MonkeyPatch):  # type: ignore[no-untyped-def]
    """An ActionDispatcher whose "active window" is fake window 77 on desktop 1."""
    backend.windows[77] = FakeWindow(77, 0)
    monkeypatch.setattr(win32, "is_real_window", lambda hwnd: hwnd == 77)
    monkeypatch.setattr(win32, "window_title", lambda hwnd: "Secret")
    monkeypatch.setattr(win32, "window_process_name", lambda hwnd: "app.exe")
    notes: list[tuple[str, str]] = []
    d = ActionDispatcher(ctx, foreground=lambda: 77, notify=lambda t, k: notes.append((t, k)))
    return d, notes


# --------------------------------------------------------------------------- actions


def test_desktop_actions(ctx: AppContext, dispatcher) -> None:  # type: ignore[no-untyped-def]
    d, notes = dispatcher
    sources: list[str] = []
    ctx.desktops.current_changed.connect(lambda _a, _b, s: sources.append(s))
    assert d.run("desktop:3", "hotkey") and ctx.desktops.current() == 2
    assert d.run("next", "tray") and ctx.desktops.current() == 0
    assert d.run("prev") and ctx.desktops.current() == 2
    assert d.run("last") and ctx.desktops.current() == 0
    assert sources == ["hotkey", "tray", "hotkey", "hotkey"]
    assert d.run("desktop:7") is False
    assert notes[-1] == ("You have 3 desktops; there's no desktop 7", "info")
    assert d.run("teleport") is False


def test_move_and_pin_actions(ctx: AppContext, dispatcher, backend: FakeBackend) -> None:  # type: ignore[no-untyped-def]
    d, notes = dispatcher
    ctx.settings.update(move_follows=False)
    assert d.run("move_next")
    assert backend.window_desktop(77) == 1 and ctx.desktops.current() == 0
    assert notes[-1] == ("Moved to Browser", "success")
    ctx.settings.update(move_follows=True)
    assert d.run("move_prev")
    assert backend.window_desktop(77) == 2 and ctx.desktops.current() == 2  # prev wraps to the last desktop
    assert d.run("pin_window") and backend.is_window_pinned(77)
    assert notes[-1] == ("Pinned to all desktops", "success")
    backend.windows[78] = FakeWindow(78, 1, app=backend.windows[77].app)
    assert d.run("pin_app") and backend.is_app_pinned(78)
    assert notes[-1] == ("This app's windows are on all desktops", "success")
    assert d.run("pin_app") and not backend.is_app_pinned(77)
    nobody = ActionDispatcher(ctx, foreground=lambda: None, notify=lambda t, k: notes.append((t, k)))
    assert nobody.run("pin_window") is False
    assert notes[-1][0] == "Click the window you want to pin first"


def test_overlay_and_macro_actions(qtbot: Any, ctx: AppContext, dispatcher) -> None:  # type: ignore[no-untyped-def]
    d, notes = dispatcher
    summoned: list[bool] = []
    toggled: list[int] = []
    ctx.events.summon_dock.connect(summoned.append)
    ctx.events.toggle_deck.connect(lambda: toggled.append(1))
    assert d.run("dock") and d.run("deck")
    assert summoned == [True] and toggled == [1]
    assert d.run("macro:999") is False
    assert notes[-1] == ("That macro no longer exists", "error")
    mid = ctx.repo.save_macro(Macro(0, "Wait a bit", steps=[{"type": "wait", "ms": 50}]))
    with qtbot.waitSignal(ctx.macros.finished, timeout=2000):
        assert d.run(f"macro:{mid}")
        assert d.run(f"macro:{mid}") is False
    assert notes[-1] == ("“Wait a bit” is still running", "info")


# --------------------------------------------------------------------------- commands


def test_desktop_commands(qapp: Any, backend: FakeBackend) -> None:
    svc = DesktopService(backend)
    backend.windows[5] = FakeWindow(5, 0)
    listed = desktop_command(svc, {"cmd": "list"})
    assert listed["desktops"][0] == {"number": 1, "name": "Code", "current": True}
    assert desktop_command(svc, {"cmd": "switch", "target": "mus"})["message"] == "Switched to 3 · Music"
    assert desktop_command(svc, {"cmd": "next"})["current"] == 1
    assert desktop_command(svc, {"cmd": "back"})["current"] == 3
    assert desktop_command(svc, {"cmd": "move-window", "target": "2", "hwnd": 5})["ok"]
    assert backend.window_desktop(5) == 1
    assert desktop_command(svc, {"cmd": "move-window", "target": "2"}, foreground=lambda: None)["error"] == "There is no active window to move"
    assert desktop_command(svc, {"cmd": "pin", "hwnd": 5})["message"] == "Pinned the active window to all desktops"
    assert desktop_command(svc, {"cmd": "pin", "hwnd": 5, "app": True})["message"] == "Pinned the active app to all desktops"
    assert backend.is_app_pinned(5)
    assert desktop_command(svc, {"cmd": "new", "name": "Chat"})["number"] == 4
    assert desktop_command(svc, {"cmd": "rename", "target": "chat", "name": "Talk"})["message"] == "Renamed desktop 4 to Talk"
    assert desktop_command(svc, {"cmd": "remove", "target": "talk"})["ok"]
    assert svc.count() == 3
    assert desktop_command(svc, {"cmd": "switch", "target": "nowhere"}) == {"ok": False, "error": "No desktop is called “nowhere”"}
    assert desktop_command(svc, {"cmd": "fly"})["error"] == "Unknown command 'fly'"
    assert desktop_command(DesktopService(None), {"cmd": "list"})["ok"] is False
    assert [d["current"] for d in desktop_list(svc)].count(True) == 1


def test_app_commands(qtbot: Any, ctx: AppContext) -> None:
    assert app_command(ctx, {"cmd": "ping"}) == {"ok": True, "message": "pong"}
    assert app_command(ctx, {"cmd": "switch", "target": "2"})["ok"]
    assert app_command(ctx, {"cmd": "macro", "name": "nope"})["ok"] is False
    ctx.repo.save_macro(Macro(0, "Quick", steps=[{"type": "wait", "ms": 10}]))
    with qtbot.waitSignal(ctx.macros.finished, timeout=2000):
        assert app_command(ctx, {"cmd": "macro", "name": "quick"})["message"] == "Running “Quick”"
    assert app_command(ctx, {"cmd": "workspace", "name": "none"})["ok"] is False
    ctx.repo.save_workspace(Workspace(0, "Tiny", desktops=[WorkspaceDesktop("Code")], settle_ms=0))
    with qtbot.waitSignal(ctx.workspaces.finished, timeout=4000):
        assert app_command(ctx, {"cmd": "workspace", "name": "tiny"})["ok"]
    summoned: list[bool] = []
    ctx.events.summon_dock.connect(summoned.append)
    assert app_command(ctx, {"cmd": "dock"})["ok"] and summoned == [True]
    assert app_command(ctx, {"cmd": "show", "page": "insights"})["ok"]
    assert ctx.window.is_main_visible()
    assert app_command(ctx, {"cmd": "explode"})["ok"] is False


# --------------------------------------------------------------------------- IPC


def test_send_command_is_off_without_single_instance() -> None:
    assert single_instance.send_command({"cmd": "ping"}) is None


def test_command_round_trip(qtbot: Any, data_dir: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """A real QLocalServer in this process, scoped to this test's data folder."""
    monkeypatch.delenv("WSM_NO_SINGLE_INSTANCE")
    guard = single_instance.SingleInstance(data_dir)
    assert guard.acquire() is single_instance.InstanceStatus.PRIMARY
    try:
        assert guard.is_listening
        guard.command_handler = lambda payload: {"ok": True, "echo": payload["cmd"]}
        replies: list[Any] = []
        worker = threading.Thread(target=lambda: replies.append(single_instance.send_command({"cmd": "list"}, data_dir)))
        worker.start()
        qtbot.waitUntil(lambda: bool(replies), timeout=5000)
        worker.join(2)
        assert replies == [{"ok": True, "echo": "list"}]

        guard.command_handler = lambda payload: 1 / 0  # a bad handler must not kill the app
        replies.clear()
        worker = threading.Thread(target=lambda: replies.append(single_instance.send_command({"cmd": "x"}, data_dir)))
        worker.start()
        qtbot.waitUntil(lambda: bool(replies), timeout=5000)
        worker.join(2)
        assert replies[0]["ok"] is False and "division" in replies[0]["error"]
    finally:
        guard.release()
    assert not guard.is_listening
    assert single_instance.send_command({"cmd": "ping"}, data_dir) is None  # nobody listening now


def test_server_name_is_per_data_dir(tmp_path: Path) -> None:
    a = single_instance.server_name_for(tmp_path / "a")
    assert a.startswith("wsm-") and a != single_instance.server_name_for(tmp_path / "b")
    assert a == single_instance.server_name_for(tmp_path / "a")
