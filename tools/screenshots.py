"""Render deterministic screenshots of Workspace Manager, offscreen.

Seeds demo data (``tools/seed_demo.py``) into a temporary data directory, pins a FakeClock to a
weekday afternoon (Wednesday 18 Nov 2026, 15:40), builds the real app (``create_context`` →
``create_main_window`` → ``start_services(start_timers=False)``) on Qt's offscreen platform with
a fake virtual-desktop backend (Code, Browser, Chat, Music) and saves PNGs with
``QWidget.grab()``. The real screen is never captured and no real desktop, window, shortcut or
OBS connection is touched::

    python tools/screenshots.py                 # the README set -> docs/screenshots/ (2x)
    python tools/screenshots.py --out build/shots --scale 1
    python tools/screenshots.py --only hero,dock
    python tools/screenshots.py --list

Floating windows (dock, quick panel, macro deck, HUD) are composited on a neutral desktop-like backdrop. Output
is deterministic: fixed clock and seed, animations off, no text cursor blink.
"""

from __future__ import annotations

import argparse
import contextlib
import io
import json
import os
import shutil
import sys
import tempfile
from collections.abc import Callable, Sequence
from datetime import datetime
from pathlib import Path
from typing import Any

REPO_ROOT = Path(__file__).resolve().parent.parent
OUT = REPO_ROOT / "docs" / "screenshots"
SCALE = 2.0

#: Wednesday afternoon.
NOW = datetime(2026, 11, 18, 15, 40)
SEED = 7
DAYS = 75
WINDOW_SIZE = (1180, 760)
SCREEN_SIZE = (1920, 1080)
HERO_SIZE = (1440, 960)

#: Monospaced fonts for the CLI picture, first found wins (read from the OS, never downloaded).
MONO_FONTS: tuple[str, ...] = (
    "C:/Windows/Fonts/CascadiaMono.ttf",
    "C:/Windows/Fonts/consola.ttf",
    "/usr/share/fonts/truetype/dejavu/DejaVuSansMono.ttf",
    "/System/Library/Fonts/Menlo.ttc",
)

#: (shot, theme, file name in docs/screenshots/) in render order.
SHOTS: tuple[tuple[str, str, str], ...] = (
    ("hero", "dark", "hero-dark.png"),
    ("desktops", "light", "desktops-light.png"),
    ("dock", "dark", "dock-dark.png"),
    ("dock", "light", "dock-light.png"),
    ("panel", "dark", "quick-panel-dark.png"),
    ("panel", "light", "quick-panel-light.png"),
    ("panel_tabs", "dark", "quick-panel-tabs-dark.png"),
    ("deck", "dark", "macro-deck-dark.png"),
    ("macros", "dark", "macros-dark.png"),
    ("macro_editor", "dark", "macro-editor-dark.png"),
    ("workspaces", "dark", "workspaces-dark.png"),
    ("insights", "dark", "insights-dark.png"),
    ("insights", "light", "insights-light.png"),
    ("shortcuts", "dark", "shortcuts-dark.png"),
    ("settings", "dark", "settings-dark.png"),
    ("obs", "dark", "obs-settings-dark.png"),
    ("onboarding_welcome", "dark", "onboarding-welcome-dark.png"),
    ("onboarding_names", "dark", "onboarding-names-dark.png"),
    ("cli", "dark", "cli-dark.png"),
)


# =========================================================================== environment


def _prepare_environment(scale: float, root: Path) -> None:
    """Headless Qt with a fixed virtual screen; fakes for every platform service. Must run
    before PySide6 is imported."""
    if "PySide6.QtWidgets" in sys.modules:
        raise SystemExit("tools/screenshots.py must configure Qt before PySide6 is imported")
    config = root / "screens.json"
    width, height = (round(v * scale) for v in SCREEN_SIZE)
    screen = {"name": "Desktop", "x": 0, "y": 0, "width": width, "height": height, "logicalDpi": 96, "dpr": 1}
    config.write_text(json.dumps({"screens": [screen]}), encoding="utf-8")
    # The platform string splits on ":", so a Windows drive letter can't be in it: the file is
    # named relative to the working directory, which main() points at *root* while Qt starts.
    os.environ["QT_QPA_PLATFORM"] = f"offscreen:configfile={config.name}"
    os.environ["QT_SCALE_FACTOR"] = f"{scale:g}"
    for key in ("QT_SCREEN_SCALE_FACTORS", "QT_ENABLE_HIGHDPI_SCALING", "QT_AUTO_SCREEN_SCALE_FACTOR"):
        os.environ.pop(key, None)
    os.environ["WSM_BACKEND"] = "fake"
    os.environ["WSM_NO_SINGLE_INSTANCE"] = "1"
    os.environ["WSM_FORCE_TRAY"] = "0"
    os.environ["WSM_DATA_DIR"] = str(root / "default-data")
    if str(REPO_ROOT) not in sys.path:
        sys.path.insert(0, str(REPO_ROOT))


_PLATFORM_NOISE = ("This plugin does not support", "QPlatformNativeInterface::systemTrayWindowChanged")


def _install_message_filter() -> None:
    from PySide6.QtCore import qInstallMessageHandler

    def handler(_kind: Any, _context: Any, message: str) -> None:
        if not any(noise in message for noise in _PLATFORM_NOISE):
            print(message, file=sys.stderr)

    qInstallMessageHandler(handler)


def _load_seed_demo() -> Any:
    import importlib.util

    spec = importlib.util.spec_from_file_location("wsm_seed_demo", REPO_ROOT / "tools" / "seed_demo.py")
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


# =========================================================================== the shooter


class Shooter:
    """Boots one app context at a time and writes the PNGs."""

    def __init__(self, app: Any, out: Path, scale: float, only: set[str] | None, root: Path, demo: Any) -> None:
        self.app = app
        self.out = out
        self.scale = scale
        self.only = only
        self.root = root
        self.demo = demo
        self.theme = "dark"
        self.ctx: Any = None
        self.backend: Any = None
        self.written: list[Path] = []

    # ------------------------------------------------------------------ plumbing
    def pump(self, rounds: int = 4) -> None:
        from PySide6.QtCore import QCoreApplication, QEvent

        for _ in range(rounds):
            self.app.processEvents()
            # Outside exec() deleteLater() never runs by itself: flush it so replaced widgets go.
            QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)

    def wanted(self, shot: str) -> bool:
        if self.only is not None and shot not in self.only:
            return False
        return any(s == shot and t == self.theme for s, t, _f in SHOTS)

    def save(self, pixmap: Any, shot: str) -> None:
        if not self.wanted(shot):
            return
        name = next(f for s, t, f in SHOTS if s == shot and t == self.theme)
        path = self.out / name
        if not pixmap.save(str(path)):
            raise RuntimeError(f"could not write {path}")
        self.written.append(path)

    @property
    def window(self) -> Any:
        return self.ctx.window

    def show_page(self, key: str) -> Any:
        self.window.show_page(key)
        self.pump(8)
        page = self.window.page(key)
        scroll = getattr(page, "scroll", None)
        if scroll is not None:
            scroll.verticalScrollBar().setValue(0)
        self.pump(4)
        return page

    def grab_window(self, shot: str) -> Any:
        self.pump(6)
        pm = self.window.grab()
        self.save(pm, shot)
        return pm

    # ------------------------------------------------------------------ compositing
    def backdrop(self, width: int, height: int) -> Any:
        """A soft desktop-like gradient (logical size; device pixels follow --scale)."""
        from PySide6.QtCore import QPointF, Qt
        from PySide6.QtGui import QColor, QLinearGradient, QPainter, QPixmap, QRadialGradient

        dpr = self.scale
        pm = QPixmap(round(width * dpr), round(height * dpr))
        pm.setDevicePixelRatio(dpr)
        pm.fill(Qt.GlobalColor.transparent)
        p = QPainter(pm)
        g = QLinearGradient(0, 0, width, height)
        if self.theme == "dark":
            g.setColorAt(0.0, QColor("#24364A"))
            g.setColorAt(1.0, QColor("#12161C"))
            glow = QColor(62, 193, 243, 40)
        else:
            g.setColorAt(0.0, QColor("#E4EEF6"))
            g.setColorAt(1.0, QColor("#C4D3E0"))
            glow = QColor(10, 111, 181, 30)
        p.fillRect(0, 0, width, height, g)
        r = QRadialGradient(QPointF(width * 0.75, height * 0.15), max(width, height) * 0.6)
        r.setColorAt(0.0, glow)
        r.setColorAt(1.0, QColor(0, 0, 0, 0))
        p.fillRect(0, 0, width, height, r)
        p.end()
        return pm

    @staticmethod
    def logical(pm: Any) -> tuple[int, int]:
        return round(pm.width() / pm.devicePixelRatio()), round(pm.height() / pm.devicePixelRatio())

    def compose_rows(self, rows: Sequence[Sequence[Any]], shot: str, *, pad: int = 28, gap: int = 8) -> None:
        """Grabs of floating windows (which paint their own shadow) in centred rows on the backdrop."""
        from PySide6.QtCore import QRect
        from PySide6.QtGui import QPainter

        if not self.wanted(shot):
            return
        row_widths = [sum(self.logical(g)[0] for g in row) + gap * (len(row) - 1) for row in rows]
        row_heights = [max(self.logical(g)[1] for g in row) for row in rows]
        width = max(row_widths) + 2 * pad
        height = sum(row_heights) + gap * (len(rows) - 1) + 2 * pad
        canvas = self.backdrop(width, height)
        p = QPainter(canvas)
        p.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform, True)
        y = pad
        for row, row_w, row_h in zip(rows, row_widths, row_heights, strict=True):
            x = (width - row_w) // 2
            for g in row:
                w, h = self.logical(g)
                p.drawPixmap(QRect(x, y + (row_h - h) // 2, w, h), g)
                x += w + gap
            y += row_h + gap
        p.end()
        self.save(canvas, shot)

    def compose_window(self, window_shot: Any, floating: Sequence[tuple[Any, str]], shot: str, size: tuple[int, int]) -> None:
        """The main window on the backdrop with floating windows placed by anchor
        (``top`` = centred above the window, ``bottom`` = centred near the bottom)."""
        from PySide6.QtCore import QRect, QRectF
        from PySide6.QtGui import QColor, QPainter, QPainterPath

        if not self.wanted(shot):
            return
        width, height = size
        canvas = self.backdrop(width, height)
        p = QPainter(canvas)
        p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        p.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform, True)
        win_w, win_h = self.logical(window_shot)
        frame = QRect((width - win_w) // 2, height - win_h - 60, win_w, win_h)
        # A soft shadow under the window.
        for i in range(18, 0, -1):
            c = QColor(0, 0, 0, round((0.45 if self.theme == "dark" else 0.16) * 255 / 18 * (19 - i) / 9))
            path = QPainterPath()
            path.addRoundedRect(QRectF(frame).adjusted(-i, -i + 10, i, i + 10), 10 + i, 10 + i)
            p.fillPath(path, c)
        clip = QPainterPath()
        clip.addRoundedRect(QRectF(frame), 10, 10)
        p.save()
        p.setClipPath(clip)
        p.drawPixmap(frame, window_shot)
        p.restore()
        for pm, anchor in floating:
            w, h = self.logical(pm)
            x = (width - w) // 2
            y = 14 if anchor == "top" else height - h - 18
            p.drawPixmap(QRect(x, y, w, h), pm)
        p.end()
        self.save(canvas, shot)

    # ------------------------------------------------------------------ contexts
    def boot(self, data_dir: Path, *, theme: str, onboarded: bool = True, settings: dict[str, Any] | None = None) -> Any:
        from wsm import app as appmod
        from wsm.core.clock import FakeClock
        from wsm.data.settings import SettingsStore
        from wsm.platform.desktops import FakeBackend

        self.theme = theme
        store = SettingsStore(data_dir / "settings.json")
        store.update(theme=theme, accent="sky", animations=True, onboarded=onboarded, **(settings or {}))
        store.flush()
        store.deleteLater()
        self.backend = FakeBackend(names=list(self.demo.DEMO_DESKTOPS) if onboarded else ["", "", ""], current_index=0)
        ctx = appmod.create_context(self.app, data_dir, FakeClock(NOW), tray_available=False, backend=self.backend, legacy_roots=[])
        self.ctx = ctx
        ctx.theme.set_reduce_motion(True)  # deterministic renders; the setting itself stays on
        window = appmod.create_main_window(ctx)
        window.quit_app = lambda: None  # type: ignore[method-assign]
        appmod.start_services(ctx, start_timers=False)
        window.resize(*WINDOW_SIZE)
        window.move(160, 140)
        window.show_main(activate=True)
        self.pump(8)
        appmod.after_show(ctx)
        self.pump(8)
        return ctx

    def dispose(self) -> None:
        from PySide6.QtCore import QCoreApplication, QEvent
        from PySide6.QtWidgets import QApplication

        from wsm import app as appmod
        from wsm.ui import theme

        if self.ctx is None:
            return
        appmod.shutdown(self.ctx)
        for w in QApplication.topLevelWidgets():
            w.hide()
            if w.parent() is None:
                w.deleteLater()
        QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)
        theme.set_current(None)
        self.pump()
        self.ctx = None

    def fresh_copy(self, template: Path, name: str) -> Path:
        target = self.root / name
        shutil.rmtree(target, ignore_errors=True)
        shutil.copytree(template, target)
        return target

    def fake_obs_connected(self) -> None:
        """Make the OBS service look connected with the demo scenes (no socket is opened)."""
        obs = self.ctx.obs
        obs.reconnect = lambda: None
        obs.client.open = lambda *_a, **_k: None

        def scenes(done: Callable[[list[str], str], None] | None = None) -> None:
            obs._scenes = list(self.demo.DEMO_SCENES)  # noqa: SLF001 - renderer only
            obs.scenes_changed.emit(obs.scenes)
            if done is not None:
                done(obs.scenes, "")

        obs.refresh_scenes = scenes
        obs.set_scene = lambda *_a, **_k: None
        obs.client._set_status("connected")  # noqa: SLF001 - renderer only
        self.pump(6)

    # ================================================================== scenarios
    def run(self, template: Path) -> None:
        self.dark_screens(template)
        self.light_screens(template)
        self.first_run_screens()
        self.cli_screen(template)

    def dark_screens(self, template: Path) -> None:
        data = self.fresh_copy(template, "WorkspaceManager")
        scene_map = {"1": "Live", "3": "Be right back"}
        self.boot(data, theme="dark", settings={"obs_enabled": True, "obs_scene_map": scene_map})
        try:
            self.fake_obs_connected()
            ctx = self.ctx
            # Hero: the Desktops page with the dock above it.
            self.show_page("desktops")
            window_shot = self.window.grab()
            dock = ctx.dock
            dock.refresh()
            dock.show()
            self.pump(6)
            self.compose_window(window_shot, [(dock.grab(), "top")], "hero", HERO_SIZE)
            self.dock_screens()
            self.panel_screens(["controls"], also_tabs=["performance", "focus", "desktops"])
            # Macro deck overlay.
            ctx.deck.open()
            self.pump(8)
            self.compose_rows([[ctx.deck.grab()]], "deck", pad=36)
            ctx.deck.dismiss()
            self.pump(4)
            # Pages.
            self.show_page("macros")
            self.grab_window("macros")
            page = self.window.page("macros")
            macro = next(m for m in ctx.repo.macros() if m.name == "Go live")
            page.edit_macro(macro.id)
            self.pump(10)
            self.grab_window("macro_editor")
            self.window.close_sheet()
            self.pump(10)
            self.show_page("workspaces")
            self.grab_window("workspaces")
            self.insights()
            self.show_page("shortcuts")
            self.grab_window("shortcuts")
            settings = self.show_page("settings")
            self.grab_window("settings")
            self.scroll_to(settings, settings.obs_group)
            self.grab_window("obs")
        finally:
            self.dispose()

    def dock_screens(self) -> None:
        """The dock (names, numbers only, compact) and the switch HUD, on the backdrop."""
        ctx = self.ctx
        dock = ctx.dock
        s = ctx.settings
        full = dock.grab()
        ctx.desktops.switch(1, source="app")
        self.pump(6)
        s.update(dock_show_names=False)
        self.pump(6)
        numbers = dock.grab()
        s.update(dock_show_names=True, dock_collapsed=True)
        self.pump(6)
        compact = dock.grab()
        s.update(dock_collapsed=False)
        ctx.desktops.switch(0, source="app")
        self.pump(6)
        ctx.hud.show_desktop(4, "Music")
        self.pump(6)
        hud = ctx.hud.grab()
        ctx.hud.hide()
        self.compose_rows([[full], [numbers, compact], [hud]], "dock", pad=36, gap=6)

    def compose_beside(self, dock: Any, panel: Any, shot: str, *, pad: int = 30) -> None:
        """The dock with the quick panel beside it, top edges aligned, as they sit on screen."""
        from PySide6.QtCore import QRect
        from PySide6.QtGui import QPainter

        from wsm.ui.overlays.base import SHADOW
        from wsm.ui.overlays.quick_panel import DOCK_GAP

        if not self.wanted(shot):
            return
        dw, dh = self.logical(dock)
        pw, ph = self.logical(panel)
        panel_x = dw - 2 * SHADOW + DOCK_GAP
        width = panel_x + pw + 2 * pad
        height = max(dh, ph) + 2 * pad
        canvas = self.backdrop(width, height)
        p = QPainter(canvas)
        p.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform, True)
        p.drawPixmap(QRect(pad, pad, dw, dh), dock)
        p.drawPixmap(QRect(pad + panel_x, pad, pw, ph), panel)
        p.end()
        self.save(canvas, shot)

    def panel_screens(self, tabs: Sequence[str], *, also_tabs: Sequence[str] = ()) -> None:
        """The quick panel beside the dock on *tabs[0]*; *also_tabs* side by side (panel_tabs)."""
        if not (self.wanted("panel") or self.wanted("panel_tabs")):
            return
        ctx = self.ctx
        dock, panel, quick = ctx.dock, ctx.panel, ctx.quick
        dock.refresh()
        dock.show()
        self.pump(4)
        # A few samples so the CPU history has a shape (fixed values, see FakeSystem).
        system = quick.system
        system.dark = self.theme == "dark"
        history = (12, 14, 19, 26, 22, 18, 17, 24, 38, 52, 47, 35, 28, 24, 21, 19, 23, 31, 29, 25,
                   20, 18, 16, 22, 34, 41, 37, 30, 26, 22, 19, 21, 27, 33, 28, 24, 22, 25, 23, 23)
        for busy in history:
            system.cpu_busy = busy
            quick.sample()
        ctx.settings.update(quick_tab=tabs[0])
        panel.open()
        self.pump(8)
        dock.bar.set_panel_open(True)
        self.pump(4)
        self.compose_beside(dock.grab(), panel.grab(), "panel")
        if also_tabs and self.wanted("panel_tabs"):
            quick.start_focus(25)
            ctx.clock.advance(9 * 60 + 18)
            quick.focus_changed.emit()
            grabs = []
            for key in also_tabs:
                panel.show_tab(key, remember=False, animate=False)
                self.pump(8)
                grabs.append(panel.grab())
            quick.stop_focus()
            ctx.clock.advance(-(9 * 60 + 18))
            self.compose_rows([grabs], "panel_tabs", pad=30, gap=4)
        panel.dismiss()
        dock.bar.set_panel_open(False)
        self.pump(4)

    def insights(self) -> None:
        page = self.show_page("insights")
        page.set_range(30)
        self.pump(8)
        page.scroll.verticalScrollBar().setValue(0)
        self.grab_window("insights")

    def scroll_to(self, page: Any, widget: Any) -> None:
        self.pump(6)
        bar = page.scroll.verticalScrollBar()
        y = widget.mapTo(page.scroll.widget(), widget.rect().topLeft()).y()
        bar.setValue(max(0, y - 24))
        self.pump(6)

    def light_screens(self, template: Path) -> None:
        if not any(t == "light" and (self.only is None or s in self.only) for s, t, _f in SHOTS):
            return
        data = self.fresh_copy(template, "WorkspaceManager")
        self.boot(data, theme="light")
        try:
            self.show_page("desktops")
            self.grab_window("desktops")
            self.ctx.dock.refresh()
            self.ctx.dock.show()
            self.pump(6)
            self.dock_screens()
            self.panel_screens(["performance"])
            self.insights()
        finally:
            self.dispose()

    def first_run_screens(self) -> None:
        if self.only is not None and not ({"onboarding_welcome", "onboarding_names"} & self.only):
            return
        fresh = self.root / "first-run"
        shutil.rmtree(fresh, ignore_errors=True)
        fresh.mkdir()
        self.boot(fresh, theme="dark", onboarded=False)
        try:
            self.ctx.flags["migrated"] = False
            sheet = self._onboarding()
            self.grab_window("onboarding_welcome")
            sheet.go(1)
            fields = sheet.name_fields
            for (_i, field), text in zip(fields, ("Code", "Browser"), strict=False):
                field.set_text(text)
            self.pump(8)
            self.grab_window("onboarding_names")
        finally:
            self.dispose()

    def _onboarding(self) -> Any:
        from wsm.ui.overlays.onboarding import OnboardingSheet

        host = self.window
        self.pump(8)
        for child in host.findChildren(OnboardingSheet):
            return child
        sheet = OnboardingSheet(self.ctx)
        host.show_sheet(sheet)
        self.pump(10)
        return sheet

    # ------------------------------------------------------------------ CLI
    def cli_screen(self, template: Path) -> None:
        if self.only is not None and "cli" not in self.only:
            return
        self.theme = "dark"
        data = self.fresh_copy(template, "WorkspaceManager-cli")
        (data / "settings.json").write_text(json.dumps({"onboarded": True}), encoding="utf-8")
        transcript = run_cli_session(data, self.demo.DEMO_DESKTOPS)
        self.save(render_terminal(transcript, self.scale), "cli")


def run_cli_session(data_dir: Path, names: Sequence[str]) -> list[tuple[str, str]]:
    """Run real ``wsm`` commands in-process against a fake backend and the demo history;
    returns ``(command, output)`` pairs. No app is contacted (``send_command`` says none runs)."""
    import wsm.core.clock as clock_mod
    import wsm.platform.desktops as desktops_mod
    import wsm.services.single_instance as si
    from wsm import cli
    from wsm.core.clock import FakeClock
    from wsm.platform.desktops import FakeBackend

    backend = FakeBackend(names=list(names), current_index=0)
    saved = (desktops_mod.load_backend, si.send_command, clock_mod.SystemClock, os.environ.get("WSM_DATA_DIR"))
    desktops_mod.load_backend = lambda kind=None: (backend, None)
    si.send_command = lambda *_a, **_k: None
    clock_mod.SystemClock = lambda: FakeClock(NOW)  # type: ignore[assignment,misc]
    os.environ["WSM_DATA_DIR"] = str(data_dir)
    out: list[tuple[str, str]] = []
    try:
        for command in ("wsm list", "wsm switch music", "wsm stats --days 7"):
            buf = io.StringIO()
            with contextlib.redirect_stdout(buf), contextlib.redirect_stderr(buf):
                cli.main(command.split()[1:])
            out.append((command, buf.getvalue().rstrip("\n")))
    finally:
        desktops_mod.load_backend, si.send_command, clock_mod.SystemClock = saved[:3]
        if saved[3] is None:
            os.environ.pop("WSM_DATA_DIR", None)
        else:
            os.environ["WSM_DATA_DIR"] = saved[3]
    return out


def render_terminal(transcript: Sequence[tuple[str, str]], scale: float) -> Any:
    """A terminal-style picture of *transcript* (rendered text, not a screen capture)."""
    from PySide6.QtCore import QRectF, Qt
    from PySide6.QtGui import QColor, QFont, QFontDatabase, QFontMetricsF, QPainter, QPainterPath, QPixmap

    from wsm.ui import fonts

    # Qt's offscreen platform sees no system fonts: load a monospaced one from the OS by path.
    mono_family = None
    for path in MONO_FONTS:
        if Path(path).is_file():
            loaded = QFontDatabase.applicationFontFamilies(QFontDatabase.addApplicationFont(path))
            if loaded:
                mono_family = loaded[0]
                break
    mono = QFont(mono_family) if mono_family else QFontDatabase.systemFont(QFontDatabase.SystemFont.FixedFont)
    mono.setStyleHint(QFont.StyleHint.Monospace)
    mono.setPixelSize(14)
    fm = QFontMetricsF(mono)
    line_h = round(fm.height() + 5)
    prompt = "PS C:\\Users\\you> "
    lines: list[tuple[str, str]] = []  # (kind, text)
    for i, (command, output) in enumerate(transcript):
        if i:
            lines.append(("blank", ""))
        lines.append(("cmd", command))
        lines.extend(("out", text) for text in output.splitlines())
    lines.append(("blank", ""))
    lines.append(("cmd", ""))
    pad_x, pad_top, title_h = 22, 16, 38
    text_w = max(fm.horizontalAdvance((prompt if k == "cmd" else "") + t) for k, t in lines)
    width = round(max(640.0, text_w + 2 * pad_x))
    height = title_h + pad_top + line_h * len(lines) + 14
    margin = 24
    total_w, total_h = width + 2 * margin, height + 2 * margin
    pm = QPixmap(round(total_w * scale), round(total_h * scale))
    pm.setDevicePixelRatio(scale)
    pm.fill(Qt.GlobalColor.transparent)
    p = QPainter(pm)
    p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
    p.setRenderHint(QPainter.RenderHint.TextAntialiasing, True)
    # Backdrop matching the other dark shots.
    p.fillRect(QRectF(0, 0, total_w, total_h), QColor("#1A2430"))
    frame = QRectF(margin, margin, width, height)
    for i in range(12, 0, -1):
        path = QPainterPath()
        path.addRoundedRect(frame.adjusted(-i, -i + 6, i, i + 6), 10 + i, 10 + i)
        p.fillPath(path, QColor(0, 0, 0, 10))
    body = QPainterPath()
    body.addRoundedRect(frame, 10, 10)
    p.fillPath(body, QColor("#0F1216"))
    p.setPen(QColor("#2A313A"))
    p.drawPath(body)
    # Title bar.
    p.save()
    p.setClipPath(body)
    p.fillRect(QRectF(frame.left(), frame.top(), width, title_h), QColor("#181C22"))
    p.restore()
    p.setPen(QColor("#2A313A"))
    p.drawLine(frame.left(), frame.top() + title_h, frame.right(), frame.top() + title_h)
    title = fonts.font(12, 500)
    p.setFont(title)
    p.setPen(QColor("#9AA4B2"))
    p.drawText(QRectF(frame.left() + 18, frame.top(), width - 36, title_h), Qt.AlignmentFlag.AlignVCenter, "PowerShell · wsm")
    for j, colour in enumerate(("#3A414B", "#3A414B", "#3A414B")):
        p.setBrush(QColor(colour))
        p.setPen(Qt.PenStyle.NoPen)
        p.drawEllipse(QRectF(frame.right() - 22 - j * 20, frame.top() + title_h / 2 - 5, 10, 10))
    # Text.
    p.setFont(mono)
    accent, text_c, dim, prompt_c = QColor("#3EC1F3"), QColor("#E6EAF0"), QColor("#9AA4B2"), QColor("#7F8A99")
    y = frame.top() + title_h + pad_top
    for kind, text in lines:
        x = frame.left() + pad_x
        base = y + fm.ascent()
        if kind == "cmd":
            p.setPen(prompt_c)
            p.drawText(QRectF(x, y, width, line_h), Qt.AlignmentFlag.AlignLeft, prompt)
            x += fm.horizontalAdvance(prompt)
            if text:
                head, _, rest = text.partition(" ")
                p.setPen(accent)
                p.drawText(QRectF(x, y, width, line_h), Qt.AlignmentFlag.AlignLeft, head)
                x += fm.horizontalAdvance(head + " ")
                p.setPen(text_c)
                p.drawText(QRectF(x, y, width, line_h), Qt.AlignmentFlag.AlignLeft, rest)
            else:
                p.fillRect(QRectF(x, base - fm.ascent() + 1, fm.horizontalAdvance("M"), fm.ascent() + fm.descent() - 2), QColor(text_c))
        elif kind == "out":
            if text.startswith("●"):
                p.setPen(accent)
                p.drawText(QRectF(x, y, width, line_h), Qt.AlignmentFlag.AlignLeft, "●")
                x += fm.horizontalAdvance("●")
                text = text[1:]
                p.setPen(text_c)
            elif text.startswith("Workspace Manager"):
                p.setPen(text_c)
            elif text.startswith("  ") and not text.startswith("    "):
                p.setPen(dim if not text.strip().startswith(("Desktop", "Time", "Streak")) else text_c)
                if text.strip() in ("Time per desktop", "How you switched", "Top macros"):
                    p.setPen(accent)
            else:
                p.setPen(dim if text.startswith("    ") else text_c)
            p.drawText(QRectF(x, y, width, line_h), Qt.AlignmentFlag.AlignLeft, text)
        y += line_h
    p.end()
    return pm


# =========================================================================== CLI


def parse_args(argv: Sequence[str]) -> argparse.Namespace:
    parser = argparse.ArgumentParser(prog="screenshots.py", description="Render Workspace Manager's README screenshots offscreen.")
    parser.add_argument("--out", type=Path, default=OUT, help="output directory (default: docs/screenshots)")
    parser.add_argument("--scale", type=float, default=SCALE, help="device pixel ratio of the renders (default 2)")
    parser.add_argument("--only", type=lambda s: {x.strip() for x in s.split(",") if x.strip()}, default=None, help="comma-separated shot names")
    parser.add_argument("--list", action="store_true", help="list the shots and exit")
    parser.add_argument("--keep-temp", action="store_true", help="keep the temporary data folder")
    return parser.parse_args(list(argv))


def main(argv: Sequence[str] | None = None) -> int:
    args = parse_args(sys.argv[1:] if argv is None else argv)
    if args.list:
        print("\n".join(f"{shot:<20} {theme:<6} {file}" for shot, theme, file in SHOTS))
        return 0
    root = Path(tempfile.gettempdir()) / "wsm-screenshots"
    shutil.rmtree(root, ignore_errors=True)
    root.mkdir(parents=True)
    try:
        _prepare_environment(args.scale, root)
        from PySide6.QtWidgets import QApplication

        from wsm.core.clock import FakeClock
        from wsm.data.repository import Repository
        from wsm.ui import fonts

        _install_message_filter()
        cwd = os.getcwd()
        os.chdir(root)
        try:
            app = QApplication.instance() or QApplication([sys.argv[0]])
        finally:
            os.chdir(cwd)
        app.setStyle("Fusion")
        app.setCursorFlashTime(0)
        fonts.apply_app_font(app)

        demo = _load_seed_demo()
        template = root / "template"
        template.mkdir()
        repo = Repository(template / "wsm.db", clock=FakeClock(NOW))
        try:
            demo.seed_demo(repo, NOW, days=DAYS, seed=SEED)
        finally:
            repo.close()

        out = args.out.expanduser().resolve()
        out.mkdir(parents=True, exist_ok=True)
        shooter = Shooter(app, out, args.scale, args.only, root, demo)
        shooter.run(template)
        for path in shooter.written:
            print(path)
        size_mb = sum(p.stat().st_size for p in shooter.written) / 1e6
        print(f"{len(shooter.written)} screenshots ({size_mb:.1f} MB) in {out}")
        return 0
    finally:
        if args.keep_temp:
            print(f"temp data kept in {root}", file=sys.stderr)
        else:
            shutil.rmtree(root, ignore_errors=True)


if __name__ == "__main__":
    raise SystemExit(main())
