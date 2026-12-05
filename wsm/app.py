"""Application bootstrap.

``main()`` is a thin wrapper around testable steps::

    ctx = create_context(app, data_dir)     # settings (+ 1.x migration), repo, theme, desktops, input
    window = create_main_window(ctx)        # sets ctx.window
    start_services(ctx)                     # tracker, OBS, macros, workspaces, shortcuts, dock, panel, deck
    after_show(ctx)                         # one-time notices, onboarding

Startup order: AUMID → single instance (a second launch shows the first one's window) → logging →
QApplication → command server → fonts → context → window → tray → services → show (or stay in the
tray) → onboarding. ``shutdown`` releases every shortcut and the raw-input listener, closes the
open time span and the database.
"""

from __future__ import annotations

import argparse
import logging
import os
import sys
from collections.abc import Sequence
from pathlib import Path
from typing import TYPE_CHECKING, Any

from PySide6.QtGui import QIcon
from PySide6.QtWidgets import QApplication, QSystemTrayIcon

from wsm import APP_ID, APP_NAME, __version__, paths
from wsm.context import AppContext, AppEvents
from wsm.core.clock import Clock, SystemClock
from wsm.platform import windows as win_platform

if TYPE_CHECKING:
    from wsm.platform.desktops import DesktopBackend
    from wsm.platform.launcher import Launcher
    from wsm.platform.native_input import InputBackend
    from wsm.ui.main_window import MainWindow

__all__ = [
    "main",
    "parse_args",
    "create_context",
    "create_main_window",
    "start_services",
    "after_show",
    "shutdown",
    "notify",
    "migrate_legacy",
    "resolve_tray_available",
]

log = logging.getLogger(__name__)

HUD_SOURCES = frozenset({"hotkey", "mouse", "cli", "tray"})


def parse_args(argv: Sequence[str]) -> argparse.Namespace:
    """``--minimized`` / ``--autostart`` start in the tray; unknown (Qt) args are ignored.

    ``--self-test [REPORT]`` (handled in :func:`main`) runs :mod:`wsm.selftest` instead."""
    parser = argparse.ArgumentParser(prog="workspace-manager", add_help=True)
    parser.add_argument("--autostart", action="store_true", help="launched at sign-in: start in the tray")
    parser.add_argument("--minimized", action="store_true", help="start in the tray")
    parser.add_argument("--version", action="version", version=f"{APP_NAME} {__version__}")
    args, _unknown = parser.parse_known_args(list(argv))
    return args


def resolve_tray_available(override: bool | None = None) -> bool:
    """*override*, else WSM_FORCE_TRAY, else ``QSystemTrayIcon.isSystemTrayAvailable()``."""
    if override is not None:
        return bool(override)
    forced = paths.force_tray()
    if forced is not None:
        return forced
    try:
        return bool(QSystemTrayIcon.isSystemTrayAvailable())
    except RuntimeError:
        return False


def _fake_mode() -> bool:
    return os.environ.get(paths.ENV_BACKEND, "").strip().lower() == "fake"


def _app_icon() -> QIcon:
    icon = QIcon()
    for name in ("icon.ico", "icon.png"):
        path = paths.asset(name)
        if path.is_file():
            icon.addFile(str(path))
    if not icon.isNull() and icon.availableSizes():
        return icon
    from wsm.ui.tray import tray_icon_for

    return tray_icon_for(0)


# =========================================================================== context


def migrate_legacy(settings: Any, roots: Sequence[Path] | None = None) -> dict[str, Any]:
    """Carry 1.x settings (config.json) over; returns what was applied."""
    from wsm.data.legacy import find_legacy_config, legacy_changes, read_legacy_config

    found = find_legacy_config(roots)
    if found is None:
        return {}
    record = read_legacy_config(found)
    changes = legacy_changes(record or {})
    if changes:
        settings.update(**changes)
        log.info("Imported 1.x settings from %s: %s", found, sorted(changes))
    return changes


def create_context(
    app: Any,
    data_dir: str | os.PathLike[str] | Path,
    clock: Clock | None = None,
    *,
    tray_available: bool | None = None,
    backend: DesktopBackend | None = None,
    backend_error: str | None = None,
    input_backend: InputBackend | None = None,
    launcher: Launcher | None = None,
    legacy_roots: Sequence[Path] | None = None,
) -> AppContext:
    """Build the :class:`AppContext`. Pass *backend* / *input_backend* / *launcher* to replace
    the real ones (tests, screenshots); with ``WSM_BACKEND=fake`` fakes are used throughout."""
    from wsm import log as wsm_log
    from wsm.data.repository import Repository
    from wsm.data.settings import SettingsStore
    from wsm.services.desktops import DesktopService
    from wsm.ui.theme import ThemeManager

    clock = clock or SystemClock()
    data = Path(data_dir)
    data.mkdir(parents=True, exist_ok=True)
    settings_file = data / "settings.json"
    first_run = not settings_file.exists()
    settings = SettingsStore(settings_file)
    migrated: dict[str, Any] = {}
    if first_run:
        try:
            migrated = migrate_legacy(settings, legacy_roots)
        except Exception:  # noqa: BLE001 - migration is best effort
            log.exception("Could not import the 1.x settings")
        if "animations" not in migrated and not win_platform.client_animations_enabled():
            settings.update(animations=False)
    repo = Repository(data / "wsm.db", clock=clock)
    theme = ThemeManager(settings.theme, settings.accent, not settings.animations)
    if app is not None:
        theme.apply(app)
    wsm_log.set_window_titles(settings.log_window_titles)

    fake = _fake_mode()
    if backend is None and backend_error is None:
        from wsm.platform.desktops import load_backend

        backend, backend_error = load_backend("fake" if fake else None)
    desktops = DesktopService(backend, wrap=settings.wrap_around)
    if input_backend is None:
        from wsm.platform.native_input import FakeInput, create_input

        input_backend = FakeInput() if fake else create_input()
    if launcher is None:
        from wsm.platform.launcher import FakeLauncher, ShellLauncher

        launcher = FakeLauncher() if fake else ShellLauncher()

    events = AppEvents()
    ctx = AppContext(
        app=app,
        clock=clock,
        repo=repo,
        settings=settings,
        theme=theme,
        events=events,
        desktops=desktops,
        launcher=launcher,
        input=input_backend,
        data_dir=data,
        tray_available=resolve_tray_available(tray_available),
        backend_error=backend_error,
    )
    ctx.flags["first_run"] = first_run
    ctx.flags["migrated"] = bool(migrated)
    ctx.flags["recovered_from"] = getattr(repo, "recovered_from", None)

    def on_setting(key: str) -> None:
        try:
            if key == "theme":
                theme.set_theme(settings.theme)
            elif key == "accent":
                theme.set_accent(settings.accent)
            elif key == "animations":
                theme.set_reduce_motion(not settings.animations)
            elif key == "wrap_around":
                desktops.wrap = settings.wrap_around
            elif key == "log_window_titles":
                wsm_log.set_window_titles(settings.log_window_titles)
            elif key == "tracking_enabled" and ctx.tracker is not None:
                ctx.tracker.set_enabled(settings.tracking_enabled)
            elif key == "idle_minutes" and ctx.tracker is not None:
                ctx.tracker.idle_minutes = settings.idle_minutes
            elif key == "move_follows" and ctx.macros is not None:
                ctx.macros.executor.move_follows = settings.move_follows
        except ValueError:
            log.exception("Could not apply setting %s", key)
        events.data_changed.emit("settings")

    settings.changed.connect(on_setting)
    return ctx


def create_main_window(ctx: AppContext) -> MainWindow:
    """Create the main window (not shown) and set ``ctx.window``."""
    from wsm.ui.main_window import MainWindow

    window = MainWindow(ctx)
    ctx.window = window
    return window


# =========================================================================== services


def notify(ctx: AppContext, text: str, kind: str = "info") -> None:
    """Tell the user something: a toast when the window is in front, else the on-screen HUD."""
    window = ctx.window
    if window is not None and window.is_main_visible() and window.isActiveWindow():
        window.show_toast(text, kind)
    elif ctx.hud is not None:
        ctx.hud.show_message(text, kind)
    else:
        log.info("%s: %s", kind, text)


def start_services(ctx: AppContext, *, start_timers: bool = True) -> None:
    """Create the feature services and overlays and wire them together.

    ``start_timers=False`` builds everything without starting the polling timers, the tracker,
    the OBS connection or registering shortcuts (tests and screenshots)."""
    from wsm.platform import win32
    from wsm.services.actions import ActionDispatcher
    from wsm.services.hotkeys import HotkeyService
    from wsm.services.macros import MacroRunner, StepExecutor, SystemKeyboard
    from wsm.services.obs import ObsService
    from wsm.services.quick import QuickControls
    from wsm.services.tracker import UsageTracker
    from wsm.services.workspaces import WorkspaceLauncher

    fake = _fake_mode()
    s = ctx.settings
    tracker = UsageTracker(
        ctx.repo,
        ctx.desktops,
        ctx.clock,
        idle_probe=None if fake else win32.idle_seconds,
        enabled=s.tracking_enabled,
        idle_minutes=s.idle_minutes,
        parent=ctx.events,
    )
    ctx.tracker = tracker
    tracker.recorded.connect(lambda: ctx.events.data_changed.emit("history"))
    record = tracker.record_action

    ctx.obs = ObsService(s, ctx.desktops, ctx.events)

    class _NoKeys:
        def send_hotkey(self, text: str) -> bool:
            log.info("(fake) press %s", text)
            return True

        def type_text(self, text: str) -> bool:
            log.info("(fake) type %d characters", len(text))
            return True

    executor = StepExecutor(
        ctx.desktops,
        ctx.launcher,
        _NoKeys() if fake else SystemKeyboard(),
        obs=ctx.obs,
        move_follows=s.move_follows,
    )
    ctx.macros = MacroRunner(executor, record=record, parent=ctx.events)
    ctx.workspaces = WorkspaceLauncher(ctx.repo, ctx.desktops, executor, record=record, parent=ctx.events)
    executor.workspaces = ctx.workspaces
    ctx.actions = ActionDispatcher(ctx, notify=lambda text, kind: notify(ctx, text, kind))
    from wsm.platform.system import create_system

    ctx.quick = QuickControls(s, create_system("fake" if fake else None), ctx.clock, notify=lambda text, kind: notify(ctx, text, kind), parent=ctx.events)
    ctx.hotkeys = HotkeyService(
        s,
        ctx.repo,
        ctx.input,
        ctx.actions.run,
        record=record,
        on_mouse=lambda _button: ctx.events.summon_dock.emit(True),
        altgr_probe=(lambda: False) if fake else win32.layout_has_altgr,
        parent=ctx.events,
    )
    ctx.macros.finished.connect(lambda _mid, ok, msg: None if ok else notify(ctx, msg, "warning"))
    ctx.workspaces.finished.connect(lambda _wid, ok, msg: notify(ctx, msg, "success" if ok else "warning"))
    ctx.events.data_changed.connect(lambda kind: ctx.hotkeys.apply() if kind == "macros" and start_timers and ctx.hotkeys else None)

    from wsm.ui.overlays.deck import MacroDeckWindow
    from wsm.ui.overlays.dock import DockWindow
    from wsm.ui.overlays.hud import SwitchHud
    from wsm.ui.overlays.quick_panel import QuickPanelWindow

    ctx.dock = DockWindow(ctx)
    ctx.deck = MacroDeckWindow(ctx)
    ctx.panel = QuickPanelWindow(ctx)
    if fake:
        ctx.deck.mouse_probe = lambda: False
        ctx.panel.mouse_probe = lambda: False
        ctx.panel.foreground_probe = lambda: None
        ctx.panel.restore_focus = lambda _hwnd: None
    backend = ctx.desktops.backend
    ctx.hud = SwitchHud((lambda hwnd: backend.set_window_pinned(hwnd, True)) if backend is not None else None)

    def on_switch(_old: int, new: int, source: str) -> None:
        if source not in HUD_SOURCES or not s.switch_hud:
            return
        window = ctx.window
        if window is not None and window.is_main_visible() and window.isActiveWindow():
            return
        ctx.hud.show_desktop(new + 1, ctx.desktops.label(new))

    ctx.desktops.current_changed.connect(on_switch)
    if start_timers:
        ctx.desktops.start()
        tracker.start()
        ctx.hotkeys.apply()
        ctx.obs.start()
        ctx.dock.apply_mode()
        ctx.quick.apply_keep_awake()
        ctx.quick.refresh_brightness()  # PowerShell is slow to start: have it ready for the panel
    else:
        ctx.desktops.refresh()


def after_show(ctx: AppContext) -> None:
    """One-time notices and the first-run welcome."""
    window = ctx.window
    if window is None:
        return
    recovered = ctx.flags.get("recovered_from")
    if recovered:
        window.show_toast(f"The database was damaged, so Workspace Manager started fresh. The old file was kept as {recovered}.", "warning", duration_ms=10_000)
    if not ctx.settings.onboarded:
        try:
            from wsm.ui.overlays.onboarding import OnboardingSheet

            window.show_sheet(OnboardingSheet(ctx))
        except Exception:  # noqa: BLE001 - onboarding is optional
            log.exception("Could not show onboarding")


def shutdown(ctx: AppContext) -> None:
    """Release shortcuts and raw input, close the time span, stop timers, close the DB. Idempotent."""
    if ctx.flags.get("shut_down"):
        return
    ctx.flags["shut_down"] = True
    window = ctx.window
    if window is not None:
        try:
            window.save_geometry()
            window.flush_toasts()
        except Exception:  # noqa: BLE001
            log.exception("Saving the window state failed")
    for name, stop in (
        ("shortcuts", lambda: ctx.hotkeys.shutdown() if ctx.hotkeys else None),
        ("input", ctx.input.close),
        ("tracker", lambda: ctx.tracker.stop() if ctx.tracker else None),
        ("desktops", ctx.desktops.stop),
        ("obs", lambda: ctx.obs.stop() if ctx.obs else None),
        ("dock", lambda: ctx.dock.hide() if ctx.dock else None),
        ("quick panel", lambda: ctx.panel.hide() if ctx.panel else None),
        ("keep awake", lambda: ctx.quick.shutdown() if ctx.quick else None),
        ("deck", lambda: ctx.deck.hide() if ctx.deck else None),
        ("hud", lambda: ctx.hud.hide() if ctx.hud else None),
        ("tray", lambda: ctx.tray.hide() if ctx.tray else None),
    ):
        try:
            stop()
        except Exception:  # noqa: BLE001 - keep shutting the rest down
            log.exception("Stopping %s failed", name)
    ctx.settings.flush()
    ctx.repo.close()
    log.info("%s shut down cleanly", APP_NAME)


# =========================================================================== main


def _create_tray(ctx: AppContext) -> None:
    try:
        from wsm.ui.tray import Tray

        ctx.tray = Tray(ctx)
        ctx.tray.show()
    except Exception:  # noqa: BLE001 - the app works without a tray
        log.exception("Could not create the tray icon")
        ctx.tray = None


def _error_reporter(holder: list[AppContext]) -> Any:
    def report(message: str) -> None:
        from wsm import log as wsm_log
        from wsm.ui import dialogs

        ctx = holder[0] if holder else None
        window = ctx.window if ctx is not None else None
        detail = f"{message}\n\nThe details were saved to {wsm_log.log_file()}."
        if window is not None and window.is_main_visible():
            window.show_toast("Something went wrong. The details are in the log.", "error", "Details", lambda: dialogs.show_error(window, "Something went wrong", detail), 8000)
        else:
            dialogs.show_error(None, "Something went wrong", detail)

    return report


def main(argv: Sequence[str] | None = None) -> int:
    """Run Workspace Manager; returns the exit code."""
    argv_list = list(sys.argv if argv is None else argv) or ["workspace-manager"]
    if "--self-test" in argv_list[1:]:
        from wsm.selftest import run_self_test

        rest = argv_list[argv_list.index("--self-test") + 1 :]
        return run_self_test(rest[:1])
    args = parse_args(argv_list[1:])
    win_platform.set_app_user_model_id(APP_ID)

    from wsm.services.single_instance import InstanceStatus, SingleInstance

    guard = SingleInstance()
    status = guard.acquire()
    if status is not InstanceStatus.PRIMARY:
        if status is InstanceStatus.FAILED and sys.stderr is not None:
            print(guard.error or f"{APP_NAME} is already running.", file=sys.stderr)
        return guard.exit_code(status)

    from wsm.log import install_excepthook, setup_logging

    setup_logging()
    log.info("Starting %s %s", APP_NAME, __version__)
    app = QApplication.instance() or QApplication(argv_list)
    guard.listen()
    app.setApplicationName(APP_NAME)
    app.setApplicationDisplayName(APP_NAME)
    app.setOrganizationName(APP_NAME)
    app.setApplicationVersion(__version__)
    app.setStyle("Fusion")
    app.setQuitOnLastWindowClosed(False)
    app.setWindowIcon(_app_icon())
    win_platform.register_app_user_model_id(APP_ID, APP_NAME, paths.asset("icon.png"))

    from wsm.ui import fonts
    from wsm.ui.widgets.inputs import install_wheel_guard

    fonts.apply_app_font(app)
    install_wheel_guard(app)
    holder: list[AppContext] = []
    install_excepthook(_error_reporter(holder))

    ctx = create_context(app, paths.data_dir(), SystemClock())
    holder.append(ctx)
    if ctx.backend_error:
        log.warning("Desktop backend: %s", ctx.backend_error)
    window = create_main_window(ctx)
    if ctx.tray_available:
        _create_tray(ctx)
    start_services(ctx)

    from wsm.services.commands import app_command

    guard.command_handler = lambda payload: app_command(ctx, payload)
    guard.show_requested.connect(lambda: window.show_main())
    app.aboutToQuit.connect(lambda: shutdown(ctx))

    start_hidden = bool(args.autostart or args.minimized or ctx.settings.start_minimized) and ctx.settings.onboarded
    if not start_hidden:
        window.show_main()
    elif not ctx.tray_available:
        window.showMinimized()
    after_show(ctx)
    code = app.exec()
    shutdown(ctx)
    guard.release()
    return int(code)


if __name__ == "__main__":
    sys.exit(main())
