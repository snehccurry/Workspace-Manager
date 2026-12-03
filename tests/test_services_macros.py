"""Macro steps, macro runs, workspace launches and global shortcuts — all on fakes."""

from __future__ import annotations

from typing import Any

import pytest

from wsm.core.models import Macro, Workspace, WorkspaceDesktop
from wsm.data.repository import Repository
from wsm.data.settings import SettingsStore
from wsm.platform.desktops import FakeBackend, FakeWindow
from wsm.platform.launcher import FakeLauncher
from wsm.platform.native_input import FakeInput
from wsm.services.desktops import DesktopService
from wsm.services.hotkeys import HotkeyService
from wsm.services.macros import MacroRunner, StepError, StepExecutor
from wsm.services.workspaces import TEMPLATES, WorkspaceError, WorkspaceLauncher, template_workspace


class Keys:
    def __init__(self, ok: bool = True) -> None:
        self.ok = ok
        self.sent: list[tuple[str, str]] = []

    def send_hotkey(self, text: str) -> bool:
        self.sent.append(("keys", text))
        return self.ok

    def type_text(self, text: str) -> bool:
        self.sent.append(("text", text))
        return self.ok


class Obs:
    def __init__(self) -> None:
        self.scenes: list[str] = []

    def set_scene(self, name: str) -> None:
        self.scenes.append(name)


class Recorder:
    def __init__(self) -> None:
        self.calls: list[tuple[str, str, str, int]] = []

    def __call__(self, kind: str, key: str, name: str, steps: int = 0) -> None:
        self.calls.append((kind, key, name, steps))


@pytest.fixture
def parts(qapp: Any, backend: FakeBackend):  # type: ignore[no-untyped-def]
    desktops = DesktopService(backend)
    launcher = FakeLauncher(missing={"ghost.exe"})
    keys = Keys()
    backend.windows[77] = FakeWindow(77, 0)
    executor = StepExecutor(desktops, launcher, keys, foreground=lambda: 77, obs=Obs())
    return desktops, launcher, keys, executor


# --------------------------------------------------------------------------- single steps


def test_executor_runs_every_step_kind(parts, backend: FakeBackend) -> None:  # type: ignore[no-untyped-def]
    desktops, launcher, keys, ex = parts
    assert ex.run({"type": "launch", "path": "code", "args": "."}) == 0
    ex.run({"type": "url", "url": "https://example.com"})
    ex.run({"type": "folder", "path": "C:\\Projects"})
    ex.run({"type": "command", "command": "git pull", "cwd": "C:\\x", "show_window": False})
    ex.run({"type": "keys", "keys": "Ctrl+Shift+T"})
    ex.run({"type": "text", "text": "hello"})
    ex.run({"type": "switch", "target": "music"})
    assert desktops.current() == 2
    ex.run({"type": "move_window", "target": "browser", "follow": False})
    assert backend.window_desktop(77) == 1 and desktops.current() == 2
    ex.run({"type": "obs_scene", "scene": "Live"})
    assert ex.obs.scenes == ["Live"]
    assert ex.run({"type": "wait", "ms": 750}) == 750
    assert [c[0] for c in launcher.calls] == ["launch", "url", "folder", "command"]
    assert keys.sent == [("keys", "Ctrl+Shift+T"), ("text", "hello")]


@pytest.mark.parametrize(
    ("step", "message"),
    [
        ({"type": "launch", "path": ""}, "Program is empty"),
        ({"type": "launch", "path": "ghost.exe"}, "Couldn't find ghost.exe"),
        ({"type": "switch", "target": "nowhere"}, "No desktop is called"),
        ({"type": "workspace", "name": "Coding"}, "Workspaces aren't available"),
    ],
)
def test_executor_errors_are_user_facing(parts, step: dict, message: str) -> None:  # type: ignore[no-untyped-def]
    *_rest, ex = parts
    with pytest.raises(StepError, match=message):
        ex.run(step)


def test_executor_without_active_window_or_obs(parts) -> None:  # type: ignore[no-untyped-def]
    desktops, launcher, keys, _ = parts
    ex = StepExecutor(desktops, launcher, keys, foreground=lambda: None)
    with pytest.raises(StepError, match="no active window"):
        ex.run({"type": "move_window", "target": "2", "follow": True})
    with pytest.raises(StepError, match="OBS isn't set up"):
        ex.run({"type": "obs_scene", "scene": "Live"})
    keys.ok = False
    with pytest.raises(StepError, match="Couldn't press"):
        ex.run({"type": "keys", "keys": "Ctrl+Alt+K"})


# --------------------------------------------------------------------------- macro runs


def test_macro_runner_chains_steps(qtbot: Any, parts) -> None:  # type: ignore[no-untyped-def]
    desktops, launcher, _keys, ex = parts
    rec = Recorder()
    runner = MacroRunner(ex, record=rec, gap_ms=0)
    macro = Macro(5, "Code + docs", steps=[{"type": "switch", "target": "1"}, {"type": "launch", "path": "code"}, {"type": "url", "url": "docs.python.org"}])
    with qtbot.waitSignal(runner.finished, timeout=2000) as sig:
        assert runner.run(macro)
        assert runner.run(macro) is False  # one at a time
    assert sig.args == [5, True, "Ran “Code + docs”"]
    assert launcher.calls[-1] == ("url", "https://docs.python.org")
    assert rec.calls == [("macro", "macro:5", "Code + docs", 3)]
    assert runner.running is None


def test_macro_runner_stops_on_error(qtbot: Any, parts) -> None:  # type: ignore[no-untyped-def]
    _d, launcher, _k, ex = parts
    runner = MacroRunner(ex, gap_ms=0)
    steps = [{"type": "launch", "path": "ghost.exe"}, {"type": "launch", "path": "code"}]
    with qtbot.waitSignal(runner.finished, timeout=2000) as sig:
        runner.run(Macro(1, "Broken", steps=steps))
    assert sig.args[1] is False
    assert sig.args[2].startswith("Step 1 (Launch ghost.exe): Couldn't find")
    assert launcher.calls == []
    with qtbot.waitSignal(runner.finished, timeout=2000) as sig:
        runner.run(Macro(1, "Keep going", steps=steps, stop_on_error=False))
    assert sig.args[1] is False
    assert launcher.calls == [("launch", "code", "")]


def test_macro_without_steps(qtbot: Any, parts) -> None:  # type: ignore[no-untyped-def]
    *_r, ex = parts
    runner = MacroRunner(ex, gap_ms=0)
    with qtbot.waitSignal(runner.finished, timeout=500) as sig:
        assert runner.run(Macro(2, "Empty")) is False
    assert sig.args == [2, False, "“Empty” has no steps yet"]


def test_macro_cancel(qtbot: Any, parts) -> None:  # type: ignore[no-untyped-def]
    *_r, ex = parts
    runner = MacroRunner(ex, gap_ms=0)
    with qtbot.waitSignal(runner.finished, timeout=2000) as sig:
        runner.run(Macro(3, "Slow", steps=[{"type": "wait", "ms": 10_000}, {"type": "launch", "path": "code"}]))
        runner.cancel()
    assert sig.args[1] is False and sig.args[2] == "Stopped"


# --------------------------------------------------------------------------- workspaces


def _ws(**kw: Any) -> Workspace:
    desktops = [
        WorkspaceDesktop("Code", [{"type": "launch", "path": "code"}, {"type": "url", "url": "https://github.com"}]),
        WorkspaceDesktop("", []),
        WorkspaceDesktop("Chat", [{"type": "folder", "path": "C:\\Chat"}, {"type": "keys", "keys": "Ctrl+Alt+K"}]),
        WorkspaceDesktop("Notes", [{"type": "launch", "path": "notepad"}]),
    ]
    values: dict[str, Any] = {"id": 9, "name": "Coding", "desktops": desktops, "settle_ms": 0}
    values.update(kw)
    return Workspace(**values)


def test_workspace_plan(parts, repo: Repository) -> None:  # type: ignore[no-untyped-def]
    desktops, _l, _k, ex = parts
    launcher = WorkspaceLauncher(repo, desktops, ex)
    plan = launcher.plan(_ws())
    assert plan[0] == ("create", None)
    assert ("rename", (0, "Code")) in plan and ("rename", (2, "Chat")) in plan
    assert not any(op == "rename" and arg[0] == 1 for op, arg in plan)  # type: ignore[index]
    opens = [arg["type"] for op, arg in plan if op == "open"]  # type: ignore[index]
    assert opens == ["launch", "url", "folder", "launch"]  # "keys" isn't something a workspace opens
    assert plan[-1] == ("switch", 0)
    assert launcher.plan(_ws(return_to=0))[-1] == ("switch_origin", None)
    assert all(op != "rename" for op, _ in launcher.plan(_ws(rename_desktops=False)))
    with pytest.raises(WorkspaceError, match="needs 4 desktops"):
        launcher.plan(_ws(create_missing=False))


def test_workspace_launch(qtbot: Any, parts, repo: Repository, backend: FakeBackend) -> None:  # type: ignore[no-untyped-def]
    desktops, fake_launcher, _k, ex = parts
    rec = Recorder()
    launcher = WorkspaceLauncher(repo, desktops, ex, record=rec)
    sources: list[str] = []
    desktops.current_changed.connect(lambda _a, _b, s: sources.append(s))
    with qtbot.waitSignal(launcher.finished, timeout=8000) as sig:
        assert launcher.launch(_ws(return_to=3))
        assert launcher.launch(_ws()) is False
    assert sig.args == [9, True, "Coding is ready"]
    assert backend.names == ["Code", "Browser", "Chat", "Notes"]
    assert desktops.current() == 2
    assert [c[0] for c in fake_launcher.calls] == ["launch", "url", "folder", "launch"]
    assert set(sources) == {"workspace"}
    assert rec.calls == [("workspace", "workspace:9", "Coding", 4)]


def test_workspace_launch_keeps_going_after_a_failure(qtbot: Any, parts, repo: Repository) -> None:  # type: ignore[no-untyped-def]
    desktops, fake_launcher, _k, ex = parts
    fake_launcher.missing.add("code")
    launcher = WorkspaceLauncher(repo, desktops, ex)
    with qtbot.waitSignal(launcher.finished, timeout=8000) as sig:
        launcher.launch(_ws())
    assert sig.args[1] is False
    assert sig.args[2] == "Coding: Couldn't find code"
    assert len(fake_launcher.calls) == 3


def test_workspace_by_name_and_templates(parts, repo: Repository) -> None:  # type: ignore[no-untyped-def]
    desktops, _l, _k, ex = parts
    launcher = WorkspaceLauncher(repo, desktops, ex)
    with pytest.raises(WorkspaceError, match="No workspace"):
        launcher.launch_by_name("Gaming")
    for name in TEMPLATES:
        ws = template_workspace(name)
        assert ws.id == 0 and ws.name == name and len(ws.desktops) == 3
        launcher.plan(ws)


# --------------------------------------------------------------------------- global shortcuts


@pytest.fixture
def hotkey_parts(qapp: Any, settings_store: SettingsStore, repo: Repository):  # type: ignore[no-untyped-def]
    inp = FakeInput(taken={"Ctrl+Alt+Backspace"})
    ran: list[tuple[str, str]] = []
    rec = Recorder()
    mouse: list[str] = []

    def run(action: str, source: str) -> bool:
        ran.append((action, source))
        return True

    svc = HotkeyService(settings_store, repo, inp, run, record=rec, on_mouse=mouse.append)
    yield svc, inp, ran, rec, mouse
    svc.shutdown()


def test_hotkeys_register_and_dispatch(hotkey_parts) -> None:  # type: ignore[no-untyped-def]
    svc, inp, ran, rec, _mouse = hotkey_parts
    assert svc.status("next") == ("off", "")  # bound, not registered yet
    svc.apply()
    assert svc.status("next") == ("ok", "")
    assert svc.status("last")[0] == "in_use"  # another program has Ctrl+Alt+Backspace
    assert inp.press("Ctrl+Alt+Right")
    assert ran == [("next", "hotkey")]
    assert rec.calls == [("hotkey", "next", "Next desktop", 0)]
    assert inp.button == "x1"


def test_hotkey_statuses_for_problems(hotkey_parts, settings_store: SettingsStore) -> None:  # type: ignore[no-untyped-def]
    svc, inp, ran, _rec, _mouse = hotkey_parts
    settings_store.update(hotkeys={**settings_store.hotkeys, "next": "", "prev": "Ctrl+Win+Left", "dock": "Ctrl+Alt+M"})
    assert svc.status("next")[0] == "unbound"
    assert svc.status("prev") == ("reserved", "Windows switches desktops with it")
    assert svc.status("dock")[0] == "ok"  # first one wins …
    assert svc.status("deck")[0] == "duplicate"  # … the second is not registered
    inp.press("Ctrl+Alt+M")
    assert ran == [("dock", "hotkey")]


def test_hotkeys_off_suspend_and_macros(hotkey_parts, settings_store: SettingsStore, repo: Repository) -> None:  # type: ignore[no-untyped-def]
    svc, inp, ran, _rec, mouse = hotkey_parts
    mid = repo.save_macro(Macro(0, "Go live"))
    settings_store.update(hotkeys={**settings_store.hotkeys, f"macro:{mid}": "Ctrl+Alt+G", "macro:999": "Ctrl+Alt+H"})
    assert svc.bindings()[f"macro:{mid}"] == "Ctrl+Alt+G"
    assert "macro:999" not in svc.bindings()  # the macro is gone
    assert svc.labels()[f"macro:{mid}"] == "Macro: Go live"
    inp.press("Ctrl+Alt+G")
    assert ran == [(f"macro:{mid}", "hotkey")]
    svc.suspend()
    assert inp.registered() == {}
    svc.resume()
    assert inp.registered()
    settings_store.update(hotkeys_enabled=False)
    assert inp.registered() == {}
    assert svc.status("next") == ("off", "Global shortcuts are off")
    settings_store.update(hotkeys_enabled=True, mouse_button="x2")
    inp.click("x2")
    assert mouse == ["x2"]


def test_temporary_grab(hotkey_parts) -> None:  # type: ignore[no-untyped-def]
    svc, inp, _ran, _rec, _mouse = hotkey_parts
    hits: list[int] = []
    hid = svc.grab_temporary("Esc", lambda: hits.append(1))
    assert hid is not None
    assert inp.press("Esc") and hits == [1]
    svc.release_temporary(hid)
    assert not inp.press("Esc")
