"""``--self-test``: a headless run of the whole app that fails when a module, page or asset is missing.

Used by CI on the PyInstaller build (``"Workspace Manager.exe" --self-test report.txt``) and handy
after packaging by hand. It runs on Qt's ``offscreen`` platform with the in-memory desktop backend
and a throwaway data folder, so it never shows a window, touches a real virtual desktop, registers
a shortcut, starts a listener or reads your settings. Exit code 0 = every check passed.
"""

from __future__ import annotations

import os
import shutil
import sys
import tempfile
import traceback
from collections.abc import Callable, Sequence
from datetime import datetime
from pathlib import Path
from typing import Any

__all__ = ["run_self_test"]

_ENV = {
    "QT_QPA_PLATFORM": "offscreen",
    "WSM_BACKEND": "fake",
    "WSM_NO_SINGLE_INSTANCE": "1",
    "WSM_FORCE_TRAY": "0",
}


def _checks(ctx: Any, app: Any) -> list[tuple[str, Callable[[], object]]]:
    from wsm import paths
    from wsm.core.models import Macro
    from wsm.ui.main_window import PAGE_KEYS
    from wsm.ui.overlays.onboarding import OnboardingSheet
    from wsm.ui.tray import render_tray_pixmap

    def grab(widget: Any) -> None:
        pix = widget.grab()
        if pix.isNull() or pix.width() <= 0:
            raise RuntimeError("rendered nothing")

    def asset(name: str) -> Callable[[], None]:
        def check() -> None:
            if not paths.asset(name).is_file():
                raise FileNotFoundError(paths.asset(name))

        return check

    def page(key: str) -> Callable[[], None]:
        def check() -> None:
            ctx.window.show_page(key)
            p = ctx.window.page(key)
            if hasattr(p, "refresh"):
                p.refresh()
            app.processEvents()
            grab(p)

        return check

    def deck() -> None:
        ctx.repo.save_macro(Macro(0, "Self-test", steps=[{"type": "wait", "ms": 1}]))
        ctx.events.data_changed.emit("macros")
        ctx.deck.open()
        grab(ctx.deck)
        ctx.deck.dismiss()

    def dock() -> None:
        ctx.dock.apply_mode()
        grab(ctx.dock)

    def panel() -> None:
        ctx.panel.open()
        for key in ("controls", "performance", "focus", "desktops"):
            ctx.panel.show_tab(key, remember=False, animate=False)
            grab(ctx.panel)
        ctx.panel.dismiss()

    def onboarding() -> None:
        sheet = OnboardingSheet(ctx)
        ctx.window.show_sheet(sheet)
        for i in range(3):
            sheet.go(i)
            grab(sheet)
        ctx.window.close_sheet()

    checks: list[tuple[str, Callable[[], object]]] = [
        ("asset VirtualDesktopAccessor.dll", asset("VirtualDesktopAccessor.dll")),
        ("asset icon.ico", asset("icon.ico")),
        ("asset icon.png", asset("icon.png")),
        ("asset fonts", asset("fonts/Inter-Regular.otf")),
    ]
    checks += [(f"page {key}", page(key)) for key in PAGE_KEYS]
    checks += [
        ("dock", dock),
        ("quick panel", panel),
        ("macro deck", deck),
        ("switch HUD", lambda: (ctx.hud.show_desktop(1, "Code"), grab(ctx.hud))),
        ("onboarding", onboarding),
        ("tray icon", lambda: render_tray_pixmap(32, 2)),
        ("switch through the service", lambda: ctx.desktops.switch_to("2", "app")),
        ("command line module", lambda: __import__("wsm.cli")),
    ]
    return checks


def run_self_test(argv: Sequence[str]) -> int:
    """Run every check; write the report to ``argv[0]`` when given (else stdout). Returns 0 / 1."""
    os.environ.update(_ENV)
    data = Path(tempfile.mkdtemp(prefix="wsm-selftest-"))
    os.environ["WSM_DATA_DIR"] = str(data)
    lines: list[str] = []
    failed = 0
    ctx = None
    try:
        from PySide6.QtWidgets import QApplication

        from wsm import __version__
        from wsm import app as appmod
        from wsm.core.clock import SystemClock
        from wsm.ui import fonts

        lines.append(f"Workspace Manager {__version__} self-test, {datetime.now():%Y-%m-%d %H:%M}, frozen={getattr(sys, 'frozen', False)}")
        app = QApplication.instance() or QApplication(["workspace-manager", "-platform", "offscreen"])
        fonts.apply_app_font(app)
        ctx = appmod.create_context(app, data, SystemClock(), tray_available=False, legacy_roots=[])
        ctx.settings.update(onboarded=True)
        window = appmod.create_main_window(ctx)
        window.quit_app = lambda: None  # type: ignore[method-assign]
        appmod.start_services(ctx, start_timers=False)
        window.resize(1180, 760)
        window.show_main(activate=False)
        app.processEvents()
        for name, check in _checks(ctx, app):
            try:
                check()
                lines.append(f"ok    {name}")
            except Exception as err:  # noqa: BLE001 - report every failure
                failed += 1
                lines.append(f"FAIL  {name}: {type(err).__name__}: {err}")
    except Exception:  # noqa: BLE001 - startup itself failed
        failed += 1
        lines.append("FAIL  startup:\n" + traceback.format_exc())
    finally:
        if ctx is not None:
            try:
                from wsm import app as appmod

                appmod.shutdown(ctx)
            except Exception:  # noqa: BLE001
                lines.append("FAIL  shutdown:\n" + traceback.format_exc())
                failed += 1
        shutil.rmtree(data, ignore_errors=True)
    lines.append("PASSED" if failed == 0 else f"FAILED ({failed})")
    report = "\n".join(lines) + "\n"
    if argv:
        Path(argv[0]).write_text(report, encoding="utf-8")
    elif sys.stdout is not None:
        sys.stdout.write(report)
    return 0 if failed == 0 else 1
