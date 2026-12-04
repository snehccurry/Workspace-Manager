"""System tray icon + menu.

The icon shows the number of the desktop you're on (an accent tile with the number), so you can
tell where you are at a glance; it is drawn for the taskbar's own light/dark mode. Click it to
open or hide the window. The menu switches desktops, toggles the dock, opens the quick panel and the macro deck,
launches workspaces and turns the global shortcuts off and on.
"""

from __future__ import annotations

import logging
import sys
from typing import TYPE_CHECKING

from PySide6.QtCore import QObject, QRectF, Qt
from PySide6.QtGui import QColor, QFont, QIcon, QPainter, QPixmap
from PySide6.QtWidgets import QSystemTrayIcon

from wsm import APP_NAME
from wsm.ui import fonts, icons, theme
from wsm.ui.widgets.menu import Menu

if TYPE_CHECKING:
    from wsm.context import AppContext

__all__ = ["Tray", "render_tray_pixmap", "tray_icon_for", "taskbar_is_light", "tray_palette", "ICON_SIZES"]

log = logging.getLogger(__name__)

ICON_SIZES: tuple[int, ...] = (16, 20, 24, 32, 48, 64)
_PERSONALIZE_KEY = r"Software\Microsoft\Windows\CurrentVersion\Themes\Personalize"


def taskbar_is_light() -> bool | None:
    """Windows: True when the taskbar is light (``SystemUsesLightTheme``), None when unknown."""
    if sys.platform != "win32":
        return None
    try:
        import winreg

        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, _PERSONALIZE_KEY) as key:
            value, _kind = winreg.QueryValueEx(key, "SystemUsesLightTheme")
        return bool(int(value))
    except (ImportError, OSError, TypeError, ValueError):
        return None


def tray_palette(palette: theme.Palette | None = None, light_taskbar: bool | None = None) -> theme.Palette:
    """The app palette, or the same accent in the taskbar's scheme when that differs."""
    pal = palette or theme.palette()
    if light_taskbar is None or light_taskbar != pal.is_dark:
        return pal
    return theme.build_palette("light" if light_taskbar else "dark", pal.accent_name)


def render_tray_pixmap(size: int, number: int, palette: theme.Palette | None = None) -> QPixmap:
    """An accent rounded tile with *number* (1–99) in it; the logo when *number* is 0."""
    pal = palette or theme.palette()
    pm = QPixmap(size, size)
    pm.fill(Qt.GlobalColor.transparent)
    p = QPainter(pm)
    p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
    p.setRenderHint(QPainter.RenderHint.TextAntialiasing, True)
    if number <= 0:
        p.drawPixmap(0, 0, icons.pixmap("logo", size, QColor(pal.accent), 1.0))
        p.end()
        return pm
    inset = max(1.0, size * 0.06)
    rect = QRectF(inset, inset, size - 2 * inset, size - 2 * inset)
    p.setPen(Qt.PenStyle.NoPen)
    p.setBrush(QColor(pal.accent))
    radius = size * 0.24
    p.drawRoundedRect(rect, radius, radius)
    text = str(number) if number < 100 else "99"
    f = QFont(fonts.font(10, 700))
    f.setPixelSize(max(8, int(size * (0.62 if len(text) == 1 else 0.5))))
    p.setFont(f)
    p.setPen(QColor(pal.accent_text))
    p.drawText(rect, int(Qt.AlignmentFlag.AlignCenter), text)
    p.end()
    return pm


def tray_icon_for(number: int, palette: theme.Palette | None = None) -> QIcon:
    """A QIcon with every tray size drawn natively."""
    icon = QIcon()
    for s in ICON_SIZES:
        icon.addPixmap(render_tray_pixmap(s, number, palette))
    return icon


class Tray(QObject):
    """The tray icon (``ctx.tray``)."""

    def __init__(self, ctx: AppContext, parent: QObject | None = None) -> None:
        super().__init__(parent or ctx.events)
        self._ctx = ctx
        self._icon = QSystemTrayIcon(self)
        self._number = -1
        self._light = taskbar_is_light()
        self.menu = Menu(None)
        self.menu.aboutToShow.connect(self.rebuild_menu)
        self._icon.setContextMenu(self.menu)
        self._icon.activated.connect(self._on_activated)
        ctx.desktops.current_changed.connect(lambda *_a: self.refresh())
        ctx.desktops.desktops_changed.connect(self.refresh)
        ctx.theme.changed.connect(lambda: self.refresh(force=True))
        self.rebuild_menu()
        self.refresh(force=True)

    def show(self) -> None:
        """Show the icon."""
        self._icon.show()

    def hide(self) -> None:
        """Hide the icon (quit)."""
        self._icon.hide()

    def is_visible(self) -> bool:
        """True while shown."""
        return self._icon.isVisible()

    def tooltip(self) -> str:
        """Current tooltip text."""
        return self._icon.toolTip()

    def notify(self, title: str, text: str) -> None:
        """A tray balloon / Windows notification."""
        if self._icon.isVisible():
            self._icon.showMessage(title, text, self._icon.icon(), 5000)

    def refresh(self, force: bool = False) -> None:
        """Redraw for the current desktop (only when the number changed, unless *force*)."""
        d = self._ctx.desktops
        number = d.current() + 1 if d.available and d.count() else 0
        if number == self._number and not force:
            return
        self._number = number
        if force:
            self._light = taskbar_is_light()
        self._icon.setIcon(tray_icon_for(number, tray_palette(None, self._light)))
        if number:
            self._icon.setToolTip(f"{APP_NAME} · {d.label(number - 1)} ({number} of {d.count()})")
        else:
            self._icon.setToolTip(f"{APP_NAME} · virtual desktops unavailable")

    def _on_activated(self, reason: QSystemTrayIcon.ActivationReason) -> None:
        if reason in (QSystemTrayIcon.ActivationReason.Trigger, QSystemTrayIcon.ActivationReason.DoubleClick):
            window = self._ctx.window
            if window is not None:
                window.toggle_main()

    # ------------------------------------------------------------------ menu
    def rebuild_menu(self) -> None:
        """Rebuild the menu from the current state (on every open)."""
        ctx = self._ctx
        s = ctx.settings
        m = self.menu
        m.clear()
        m.add_action(f"Open {APP_NAME}", lambda: ctx.window.show_main() if ctx.window else None, icon="external")
        m.add_separator()
        desk = m.add_menu("Switch desktop", "desktops")
        if ctx.desktops.available:
            cur = ctx.desktops.current()
            for d in ctx.desktops.desktops():
                desk.add_action(
                    f"{d.number}   {d.label}",
                    lambda i=d.index: self._switch(i),
                    checkable=True,
                    checked=d.index == cur,
                )
            desk.add_separator()
            desk.add_action("New desktop", self._new_desktop, icon="plus")
        else:
            desk.add_action("Virtual desktops aren't available", enabled=False)
        m.add_action("Show the dock", lambda: s.update(dock_enabled=not s.dock_enabled), checkable=True, checked=s.dock_enabled)
        m.add_action("Quick panel", ctx.events.toggle_panel.emit, icon="sliders")
        m.add_action("Macro deck", ctx.events.toggle_deck.emit, icon="grid")
        spaces = ctx.repo.workspaces()
        ws_menu = m.add_menu("Launch workspace", "layers")
        if spaces:
            for ws in spaces:
                ws_menu.add_action(ws.name, lambda w=ws: self._launch(w))
        else:
            ws_menu.add_action("No workspaces yet", enabled=False)
        ws_menu.add_separator()
        ws_menu.add_action("Manage workspaces…", lambda: ctx.window.show_main("workspaces") if ctx.window else None)
        m.add_separator()
        m.add_action("Global shortcuts", lambda: s.update(hotkeys_enabled=not s.hotkeys_enabled), checkable=True, checked=s.hotkeys_enabled)
        m.add_action("Settings", lambda: ctx.window.show_main("settings") if ctx.window else None, icon="settings")
        m.add_separator()
        m.add_action(f"Quit {APP_NAME}", self._quit, icon="power")

    def _switch(self, index: int) -> None:
        try:
            self._ctx.desktops.switch(index, "tray")
        except Exception as err:  # noqa: BLE001
            self._ctx.toast(str(err), "error")

    def _new_desktop(self) -> None:
        try:
            index = self._ctx.desktops.create("")
        except Exception as err:  # noqa: BLE001
            self._ctx.toast(str(err), "error")
            return
        self.notify(APP_NAME, f"Created desktop {index + 1}")

    def _launch(self, ws: object) -> None:
        launcher = self._ctx.workspaces
        if launcher is None:
            return
        try:
            launcher.launch(ws)  # type: ignore[arg-type]
        except Exception as err:  # noqa: BLE001
            self._ctx.toast(str(err), "error")

    def _quit(self) -> None:
        window = self._ctx.window
        if window is not None:
            window.quit_app()
        else:
            from PySide6.QtWidgets import QApplication

            QApplication.quit()
