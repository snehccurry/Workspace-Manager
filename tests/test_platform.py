"""Platform layer: the fakes behind the interfaces and the pure helpers.

Nothing here touches a real desktop, window, shortcut or registry key. The only real-DLL check
(``test_real_dll_read_only``) makes read-only calls (count, current, names) and is skipped where
virtual desktops aren't available (CI runners, other systems).
"""

from __future__ import annotations

import os
import sys
from pathlib import Path
from typing import Any

import pytest

from wsm import log as wsm_log
from wsm import paths
from wsm.core import hotkeys
from wsm.platform import autostart, native_input, secrets, win32
from wsm.platform.desktops import BackendError, FakeBackend, FakeWindow, load_backend
from wsm.platform.launcher import FakeLauncher, LaunchError

# --------------------------------------------------------------------------- fake desktops


def test_fake_backend_operations() -> None:
    b = FakeBackend(names=["A", "B", "C"], current_index=0)
    b.windows[10] = FakeWindow(10, 2, app="code.exe")
    assert b.count() == 3 and [d.label for d in b.desktops()] == ["A", "B", "C"]
    assert b.switch(1) and b.current() == 1
    assert not b.switch(7)
    assert b.create() == 3 and b.names[-1] == ""
    assert b.rename(3, "D") and b.names[3] == "D"
    assert b.move_window(10, 3) and b.window_desktop(10) == 3
    assert not b.move_window(99, 0)
    assert b.set_window_pinned(10, True) and b.is_window_pinned(10)
    assert b.set_app_pinned(10, True) and b.is_app_pinned(10)
    # Removing a desktop moves its windows to the fallback and shifts later ones.
    assert b.remove(3, 2)
    assert b.window_desktop(10) == 2 and b.count() == 3
    assert not b.remove(0, 0)
    b.fail.add("switch")
    assert not b.switch(0)


def test_load_backend_fake(monkeypatch: pytest.MonkeyPatch) -> None:
    backend, error = load_backend("fake")
    assert error is None and isinstance(backend, FakeBackend)
    monkeypatch.setenv(paths.ENV_BACKEND, "fake")
    backend, _ = load_backend()
    assert isinstance(backend, FakeBackend)


def test_missing_dll_reports_an_error(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    monkeypatch.setenv(paths.ENV_BACKEND, "")
    monkeypatch.setenv(paths.ENV_VDA_DLL, str(tmp_path / "nope.dll"))
    backend, error = load_backend()
    assert backend is None and error


def test_bundled_dll_is_present() -> None:
    assert (paths.asset("VirtualDesktopAccessor.dll")).is_file()


@pytest.mark.skipif(sys.platform != "win32", reason="Windows only")
@pytest.mark.skipif(bool(os.environ.get("CI")), reason="CI runners have no interactive desktop session")
def test_real_dll_read_only() -> None:
    """Load the bundled DLL and read the desktops — no switching, creating or renaming."""
    from wsm.platform.desktops import VdaBackend

    try:
        backend = VdaBackend(paths.dll_path())
    except BackendError as err:
        pytest.skip(f"virtual desktops unavailable here: {err}")
    count = backend.count()
    assert count >= 1
    assert 0 <= backend.current() < count
    assert len(backend.desktops()) == count


# --------------------------------------------------------------------------- fake input & launcher


def test_fake_input(qapp: Any) -> None:
    inp = native_input.FakeInput(taken={"Ctrl+Alt+T"})
    pressed: list[int] = []
    clicked: list[str] = []
    inp.hotkey_pressed.connect(pressed.append)
    inp.mouse_button.connect(clicked.append)
    assert inp.register_hotkey(1, hotkeys.parse("Ctrl+Alt+Right"))
    assert not inp.register_hotkey(2, hotkeys.parse("Ctrl+Alt+T"))  # another program has it
    assert not inp.register_hotkey(3, hotkeys.parse("alt+ctrl+right"))  # already ours
    assert inp.press("Ctrl+Alt+Right") and pressed == [1]
    assert not inp.press("Ctrl+Alt+Left")
    inp.set_mouse_button("x1")
    inp.click()
    inp.click("x2")
    assert clicked == ["x1"]
    inp.unregister_all()
    assert inp.registered() == {}


def test_fake_launcher() -> None:
    launcher = FakeLauncher(missing={"ghost.exe"})
    launcher.launch("code", "--new-window")
    launcher.open_url("https://example.com")
    launcher.open_folder("C:\\Projects")
    launcher.run_command("git pull", "C:\\Projects")
    assert [c[0] for c in launcher.calls] == ["launch", "url", "folder", "command"]
    with pytest.raises(LaunchError):
        launcher.launch("ghost.exe")


@pytest.mark.parametrize(
    ("flags", "button", "ctrl", "expected"),
    [
        (native_input.RI_MOUSE_BUTTON_4_DOWN, "x1", False, True),
        (native_input.RI_MOUSE_BUTTON_5_DOWN, "x1", False, False),
        (native_input.RI_MOUSE_BUTTON_5_DOWN, "x2", False, True),
        (native_input.RI_MOUSE_MIDDLE_BUTTON_DOWN, "ctrl_middle", True, True),
        (native_input.RI_MOUSE_MIDDLE_BUTTON_DOWN, "ctrl_middle", False, False),
        (native_input.RI_MOUSE_BUTTON_4_DOWN, "off", False, False),
    ],
)
def test_decode_buttons(flags: int, button: str, ctrl: bool, expected: bool) -> None:
    assert native_input.decode_buttons(flags, button, ctrl) is expected


def test_hotkey_inputs_press_and_release_in_order() -> None:
    seq = win32.hotkey_inputs("Ctrl+Shift+T")
    assert seq == [(0x11, False), (0x10, False), (ord("T"), False), (ord("T"), True), (0x10, True), (0x11, True)]
    with pytest.raises(hotkeys.HotkeyError):
        win32.hotkey_inputs("nonsense")


# --------------------------------------------------------------------------- autostart (pure parts)


def test_autostart_command_line() -> None:
    frozen = autostart.command_line("C:\\Apps\\Workspace Manager\\WorkspaceManager.exe", frozen=True)
    assert frozen == '"C:\\Apps\\Workspace Manager\\WorkspaceManager.exe" --autostart'
    src = autostart.command_line("C:\\nowhere\\python.exe", frozen=False)
    assert src == '"C:\\nowhere\\python.exe" -m wsm --autostart'
    boot = autostart.command_line("C:\\nowhere\\python.exe", frozen=False, source_root="D:\\src\\")
    assert boot.endswith('"D:\\src\\\\" --autostart')
    assert "from wsm.app import main" in boot


def test_autostart_status() -> None:
    expected = '"C:\\x.exe" --autostart'
    assert autostart.windows_status(None, expected, None) == "off"
    assert autostart.windows_status(expected, expected, None) == "on"
    assert autostart.windows_status(expected.upper(), expected, b"\x02\x00") == "on"
    assert autostart.windows_status(expected, expected, b"\x03\x00") == "disabled_by_os"
    assert autostart.windows_status('"C:\\old.exe"', expected, None) == "needs_repair"


def test_autostart_set_enabled_is_patched_in_tests() -> None:
    """Guard: the suite must never write the real Run key."""
    assert autostart.set_enabled(True) is True
    assert autostart._test_calls == [True]  # type: ignore[attr-defined]


# --------------------------------------------------------------------------- secrets & privacy


def test_secrets_round_trip() -> None:
    assert secrets.protect("") == ""
    assert secrets.unprotect("") == ""
    stored = secrets.protect("hunter2 ünïcode")
    assert "hunter2" not in stored
    if sys.platform == "win32":
        assert stored.startswith("dpapi:")
    assert secrets.unprotect(stored) == "hunter2 ünïcode"
    assert secrets.unprotect("plain:aGk=") == "hi"
    assert secrets.unprotect("dpapi:!!!") == ""
    assert secrets.unprotect("garbage") == ""


def test_window_titles_stay_out_of_logs_unless_allowed() -> None:
    try:
        wsm_log.set_window_titles(False)
        assert wsm_log.window_label("Secret plan.docx - Word", "WINWORD.EXE") == "a window (WINWORD.EXE)"
        assert wsm_log.window_label("Inbox") == "a window"
        wsm_log.set_window_titles(True)
        assert wsm_log.window_label("Inbox", "outlook.exe") == "'Inbox' (outlook.exe)"
        assert wsm_log.window_label(None, "x.exe") == "a window (x.exe)"
    finally:
        wsm_log.set_window_titles(False)


def test_paths_respect_data_dir(data_dir: Path) -> None:
    assert paths.data_dir() == data_dir
    assert paths.db_path().parent == data_dir
    assert paths.no_single_instance()
    assert paths.force_tray() is False
