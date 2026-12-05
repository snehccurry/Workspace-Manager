"""Settings page: appearance, dock, switching, OBS, insights & privacy, system, about.

Every control writes straight to the settings store (no Save button); services listen for the
change. "Start with Windows" mirrors the real registry state each time the page is shown.
"""

from __future__ import annotations

import logging
from typing import TYPE_CHECKING, Any

from PySide6.QtCore import QUrl
from PySide6.QtGui import QDesktopServices
from PySide6.QtWidgets import QHBoxLayout, QLabel, QVBoxLayout, QWidget

from wsm import ORG_URL, __version__, paths
from wsm.core.analytics import saved_assumption_text
from wsm.platform import autostart, secrets
from wsm.ui import fonts, theme
from wsm.ui.pages._kit import LazyRefresh
from wsm.ui.pages._settings_kit import AccentPicker, open_path
from wsm.ui.widgets.buttons import Button, LinkButton
from wsm.ui.widgets.chips import SegmentedControl
from wsm.ui.widgets.empty_state import IconMedallion
from wsm.ui.widgets.inputs import Stepper, TextField
from wsm.ui.widgets.labels import Badge, Label
from wsm.ui.widgets.page import PageHeader, PageScroll
from wsm.ui.widgets.select import Select
from wsm.ui.widgets.settings_row import SettingsGroup, SettingsRow
from wsm.ui.widgets.sheet import ConfirmSheet
from wsm.ui.widgets.toggle import Toggle

if TYPE_CHECKING:
    from wsm.context import AppContext

__all__ = ["SettingsPage", "OBS_STATUS_TONES"]

log = logging.getLogger(__name__)

OBS_STATUS_TONES = {"connected": "success", "connecting": "neutral", "off": "neutral", "unreachable": "warning", "auth_failed": "danger", "error": "danger"}
_NO_SCENE = "__none__"


class SettingsPage(LazyRefresh, QWidget):
    """All settings in titled groups."""

    def __init__(self, ctx: AppContext, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._ctx = ctx
        self._syncers: dict[str, Any] = {}
        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        self.scroll = PageScroll(820, self)
        outer.addWidget(self.scroll)
        lay = self.scroll.content_layout
        lay.addWidget(PageHeader("Settings", subtitle="Changes apply right away."))
        self._build_appearance(lay)
        self._build_dock(lay)
        self._build_switching(lay)
        self._build_obs(lay)
        self._build_privacy(lay)
        self._build_system(lay)
        self._build_about(lay)
        lay.addSpacing(8)
        ctx.settings.changed.connect(self._on_setting)
        ctx.desktops.desktops_changed.connect(self.mark_dirty)
        self.refresh()

    # ------------------------------------------------------------------ helpers
    def _get(self, key: str) -> Any:
        return self._ctx.settings.get(key)

    def _set(self, key: str, value: Any) -> None:
        if self._get(key) != value:
            self._ctx.settings.update(**{key: value})

    def _toggle(self, key: str, name: str) -> Toggle:
        t = Toggle(bool(self._get(key)), accessible_name=name)
        t.clicked.connect(lambda _c=False: self._set(key, t.isChecked()))
        self._syncers[key] = lambda: t.setChecked(bool(self._get(key)))
        return t

    def _on_setting(self, key: str) -> None:
        sync = self._syncers.get(key)
        if sync is not None:
            sync()
        if key in ("obs_enabled", "obs_scene_map", "obs_password", "seconds_saved_per_action", "dock_enabled"):
            self.mark_dirty()

    # ------------------------------------------------------------------ groups
    def _build_appearance(self, lay: QVBoxLayout) -> None:
        g = SettingsGroup("Appearance")
        self.theme_ctl = SegmentedControl([("system", "System"), ("light", "Light"), ("dark", "Dark")], self._get("theme"))
        self.theme_ctl.set_key_commit_delay(350)
        self.theme_ctl.valueChanged.connect(lambda v: self._set("theme", v))
        self._syncers["theme"] = lambda: self.theme_ctl.set_value(self._get("theme"))
        g.add("Theme", "System follows Windows' light or dark mode.", self.theme_ctl)
        self.accent = AccentPicker(self._get("accent"))
        self.accent.set_key_commit_delay(350)
        self.accent.valueChanged.connect(lambda v: self._set("accent", v))
        self._syncers["accent"] = lambda: self.accent.set_value(self._get("accent"))
        g.add("Accent colour", None, self.accent)
        g.add("Animations", "Fades, the dock highlight gliding to the new desktop, page transitions.", self._toggle("animations", "Animations"))
        lay.addWidget(g)

    def _build_dock(self, lay: QVBoxLayout) -> None:
        g = SettingsGroup("Dock", "The floating bar with your desktops. Drag its grip to move it; right-click it for options.")
        g.add("Show the dock", None, self._toggle("dock_enabled", "Show the dock"))
        self.dock_mode = SegmentedControl([("pinned", "Always visible"), ("autohide", "Auto-hide")], self._get("dock_mode"))
        self.dock_mode.valueChanged.connect(lambda v: self._set("dock_mode", v))
        self._syncers["dock_mode"] = lambda: self.dock_mode.set_value(self._get("dock_mode"))
        g.add("Behaviour", "Auto-hide: it appears when you summon it or touch the top edge of the screen above it.", self.dock_mode)
        g.add("Desktop numbers", None, self._toggle("dock_show_numbers", "Desktop numbers"))
        g.add("Desktop names", "Turn off for a compact dock of numbers.", self._toggle("dock_show_names", "Desktop names"))
        g.add("Compact", "Show only the current desktop until you hover it.", self._toggle("dock_collapsed", "Compact dock"))
        g.add("Quick panel button", "The sliders button on the dock opens the quick panel. Ctrl+Alt+Q opens it too.", self._toggle("dock_panel_button", "Quick panel button"))
        reset = Button("Reset position", "secondary", size="sm")
        reset.clicked.connect(self._reset_dock)
        g.add("Position", "Put the dock back at the top centre of the main screen.", reset)
        lay.addWidget(g)

    def _build_switching(self, lay: QVBoxLayout) -> None:
        g = SettingsGroup("Switching")
        g.add("Wrap around", "Next on the last desktop goes to the first (and back).", self._toggle("wrap_around", "Wrap around"))
        g.add("Go with a moved window", "After moving the active window with a shortcut, switch to its new desktop.", self._toggle("move_follows", "Go with a moved window"))
        g.add("Show the desktop name when switching", "A brief label on screen when you switch with a shortcut, the mouse or the command line.", self._toggle("switch_hud", "Switch label"))
        lay.addWidget(g)

    def _build_obs(self, lay: QVBoxLayout) -> None:
        g = SettingsGroup("OBS Studio", "Change the OBS scene when you switch desktops, and from macros. Needs OBS 28 or later.")
        self.obs_toggle = self._toggle("obs_enabled", "OBS integration")
        g.add("Connect to OBS", "In OBS: Tools → WebSocket Server Settings → Enable WebSocket server.", self.obs_toggle)
        status_box = QWidget()
        sl = QHBoxLayout(status_box)
        sl.setContentsMargins(0, 0, 0, 0)
        sl.setSpacing(8)
        self.obs_badge = Badge("Off", "neutral", status_box)
        sl.addWidget(self.obs_badge)
        self.obs_retry = Button("Connect now", "secondary", size="sm", parent=status_box)
        self.obs_retry.clicked.connect(self._obs_reconnect)
        sl.addWidget(self.obs_retry)
        self.obs_status_row = g.add("Status", None, status_box)
        self.obs_host = TextField("127.0.0.1", parent=None, height=36, text=self._get("obs_host"))
        self.obs_host.setFixedWidth(180)
        self.obs_host.editingFinished.connect(self._save_host)
        self.obs_port = Stepper(1, 65535, 1, float(self._get("obs_port")), parent=None, fmt=lambda v: str(int(v)))
        self.obs_port.valueChanged.connect(lambda v: self._set("obs_port", int(v)))
        addr = QWidget()
        al = QHBoxLayout(addr)
        al.setContentsMargins(0, 0, 0, 0)
        al.setSpacing(8)
        al.addWidget(self.obs_host)
        al.addWidget(Label(":", "caption"))
        al.addWidget(self.obs_port)
        self.obs_addr_row = g.add("Server", "Usually this computer (127.0.0.1), port 4455.", addr)
        self.obs_password = TextField("Password", parent=None, height=36)
        self.obs_password.line_edit.setEchoMode(self.obs_password.line_edit.EchoMode.Password)
        self.obs_password.setFixedWidth(240)
        self.obs_password.editingFinished.connect(self._save_password)
        self.obs_forget = LinkButton("Forget")
        self.obs_forget.clicked.connect(lambda: self._set("obs_password", ""))
        pw_box = QWidget()
        pl = QHBoxLayout(pw_box)
        pl.setContentsMargins(0, 0, 0, 0)
        pl.setSpacing(10)
        pl.addWidget(self.obs_forget)
        pl.addWidget(self.obs_password)
        pw_desc = "Shown in OBS under Show Connect Info. Saved encrypted for your Windows account."
        self.obs_pw_row = g.add("Password", pw_desc, pw_box)
        self.obs_group = g
        lay.addWidget(g)
        self.scene_group = SettingsGroup("Scene for each desktop", "Going to a desktop switches OBS to its scene, however you get there.")
        self.scene_rows: list[tuple[int, Select]] = []
        lay.addWidget(self.scene_group)
        obs = self._ctx.obs
        if obs is not None:
            obs.status_changed.connect(lambda *_a: self._sync_obs_status())
            obs.scenes_changed.connect(lambda *_a: self.mark_dirty())

    def _build_privacy(self, lay: QVBoxLayout) -> None:
        g = SettingsGroup("Insights & privacy", "Everything is stored on this computer only. Workspace Manager sends nothing anywhere.")
        g.add("Record usage", "Desktop switches, time per desktop, and which macros and shortcuts you use.", self._toggle("tracking_enabled", "Record usage"))
        idle = Stepper(1, 60, 1, float(self._get("idle_minutes")), " min", parent=None)
        idle.valueChanged.connect(lambda v: self._set("idle_minutes", int(v)))
        self._syncers["idle_minutes"] = lambda: idle.set_value(float(self._get("idle_minutes")))
        g.add("Count as away after", "Time without keyboard or mouse input isn't counted.", idle)
        per = Stepper(0, 10, 1, float(self._get("seconds_saved_per_action")), " s", parent=None)
        per.valueChanged.connect(lambda v: self._set("seconds_saved_per_action", int(v)))
        self._syncers["seconds_saved_per_action"] = lambda: per.set_value(float(self._get("seconds_saved_per_action")))
        self.saved_row = g.add("Time saved per action", "", per)
        g.add(
            "Window titles in the log",
            "Off: the log names only the program (a window of chrome.exe). On: it includes window titles, which can contain private text.",
            self._toggle("log_window_titles", "Window titles in the log"),
        )
        clear = Button("Clear history…", "danger", size="sm")
        clear.clicked.connect(self._clear_history)
        g.add("History", "Delete every recorded switch, time span and action. Macros, workspaces and settings stay.", clear)
        lay.addWidget(g)

    def _build_system(self, lay: QVBoxLayout) -> None:
        g = SettingsGroup("System")
        self.autostart = Toggle(False, accessible_name="Start with Windows")
        self.autostart.clicked.connect(lambda _c=False: self._set_autostart(self.autostart.isChecked()))
        self.autostart_row = g.add("Start with Windows", None, self.autostart)
        g.add("Start in the tray", "Don't open this window at startup; the dock, tray and shortcuts are ready.", self._toggle("start_minimized", "Start in the tray"))
        g.add("Close button hides to the tray", "Off: closing the window quits Workspace Manager.", self._toggle("close_to_tray", "Close to tray"))
        logs = Button("Open logs folder", "secondary", "folder", "sm")
        logs.clicked.connect(lambda: open_path(paths.log_dir()))
        data = Button("Open data folder", "secondary", "folder", "sm")
        data.clicked.connect(lambda: open_path(paths.data_dir()))
        box = QWidget()
        bl = QHBoxLayout(box)
        bl.setContentsMargins(0, 0, 0, 0)
        bl.setSpacing(8)
        bl.addWidget(logs)
        bl.addWidget(data)
        g.add("Files", f"Logs rotate at 1 MB. Data: {paths.data_dir()}", box)
        lay.addWidget(g)

    def _build_about(self, lay: QVBoxLayout) -> None:
        g = SettingsGroup("About")
        head = QWidget()
        hl = QHBoxLayout(head)
        hl.setContentsMargins(20, 16, 20, 16)
        hl.setSpacing(14)
        medallion = IconMedallion("logo", 40, head)
        hl.addWidget(medallion)
        col = QVBoxLayout()
        col.setSpacing(2)
        name = QLabel("Workspace Manager", head)
        name.setFont(fonts.font(15, 600))
        col.addWidget(name)
        col.addWidget(Label("Every desktop, one click away.", "caption", head))
        hl.addLayout(col, 1)
        version = Label(f"Version {__version__}", "caption", head)
        version.setFont(fonts.font(12, 400, tabular=True))
        hl.addWidget(version)
        theme.current().changed.connect(medallion.update)
        g.add_widget(head)
        links = QWidget()
        ll = QHBoxLayout(links)
        ll.setContentsMargins(0, 0, 0, 0)
        ll.setSpacing(16)
        site = LinkButton("Project page")
        site.clicked.connect(lambda: QDesktopServices.openUrl(QUrl(ORG_URL)))
        keys = LinkButton("Keyboard shortcuts")
        keys.clicked.connect(lambda: self._ctx.window.show_shortcuts() if self._ctx.window else None)
        welcome = LinkButton("Show the welcome again")
        welcome.clicked.connect(self._show_welcome)
        for b in (site, keys, welcome):
            ll.addWidget(b)
        ll.addStretch(1)
        row = SettingsRow("Links", None, links)
        g.add_row(row)
        g.add_row(
            SettingsRow(
                "Acknowledgments",
                "Desktop switching uses VirtualDesktopAccessor by Jari Pennanen (Ciantic), MIT licence. "
                "Interface font: Inter (SIL Open Font License).",
            )
        )
        lay.addWidget(g)

    # ------------------------------------------------------------------ refresh
    def refresh(self) -> None:
        """Re-read the dynamic parts (autostart, OBS, desktops for scene mapping)."""
        ctx = self._ctx
        self._refresh_autostart()
        per = ctx.settings.seconds_saved_per_action
        self.saved_row.set_description(saved_assumption_text(per, settings_hint=False))
        self._sync_obs_status()
        enabled = ctx.settings.obs_enabled
        for row in (self.obs_status_row, self.obs_addr_row, self.obs_pw_row, self.scene_group):
            row.setVisible(enabled)
        saved = bool(ctx.settings.obs_password)
        self.obs_password.set_placeholder("Saved · type to replace" if saved else "Only if OBS asks for one")
        self.obs_forget.setVisible(saved)
        self._build_scene_rows()

    def on_shown(self) -> None:
        """Autostart can change outside the app: always re-read."""
        self._dirty = True
        super().on_shown()

    def _refresh_autostart(self) -> None:
        if not autostart.is_supported():
            self.autostart.setEnabled(False)
            self.autostart_row.set_description("Available on Windows.")
            return
        state = autostart.status()
        self.autostart.setChecked(state in ("on", "needs_repair", "disabled_by_os"))
        text = {
            "off": "Starts in the tray when you sign in.",
            "on": "Starts in the tray when you sign in.",
            "needs_repair": "The startup entry points to another copy. Turn it off and on to fix it.",
            "disabled_by_os": "Turned off in Task Manager → Startup apps. Turn it on there.",
        }.get(state, "")
        self.autostart_row.set_description(text)

    def _set_autostart(self, enabled: bool) -> None:
        if not autostart.set_enabled(enabled):
            self._ctx.toast("Couldn't change the startup setting", "error")
        self._refresh_autostart()

    # ------------------------------------------------------------------ OBS
    def _sync_obs_status(self) -> None:
        obs = self._ctx.obs
        from wsm.services.obs import STATUS_TEXT

        status = obs.status if obs is not None else "off"
        if not self._ctx.settings.obs_enabled:
            status = "off"
        text = STATUS_TEXT.get(status, status)
        if status == "connected" and obs is not None:
            n = len(obs.scenes)
            text = f"Connected · {n} scene{'s' if n != 1 else ''}"
        self.obs_badge.set_text(text)
        self.obs_badge.set_tone(OBS_STATUS_TONES.get(status, "neutral"))
        self.obs_retry.setVisible(status in ("unreachable", "error", "auth_failed"))

    def _obs_reconnect(self) -> None:
        if self._ctx.obs is not None:
            self._ctx.obs.reconnect()

    def _save_host(self) -> None:
        host = self.obs_host.text().strip() or "127.0.0.1"
        self._set("obs_host", host[:255])

    def _save_password(self) -> None:
        text = self.obs_password.text()
        if not text:
            return
        self._set("obs_password", secrets.protect(text))
        self.obs_password.set_text("")

    def _build_scene_rows(self) -> None:
        g = self.scene_group
        g.clear()
        self.scene_rows = []
        ctx = self._ctx
        if not ctx.settings.obs_enabled:
            return
        scenes = list(ctx.obs.scenes) if ctx.obs is not None else []
        mapping = dict(ctx.settings.obs_scene_map)
        if not ctx.desktops.available:
            return
        for info in ctx.desktops.desktops():
            current = mapping.get(str(info.number), "")
            options = [(_NO_SCENE, "Don't change the scene")] + [(s, s) for s in scenes]
            if current and current not in scenes:
                options.append((current, f"{current} (not in OBS now)"))
            sel = Select(options, current or _NO_SCENE, min_width=240)
            sel.valueChanged.connect(lambda v, n=info.number: self._set_scene(n, v))
            row = SettingsRow(f"Desktop {info.number} · {info.label}", None, sel)
            g.add_row(row)
            self.scene_rows.append((info.number, sel))
        if not scenes:
            g.add_row(SettingsRow("Scenes", "Connect to OBS to pick scenes for your desktops."))

    def _set_scene(self, number: int, value: object) -> None:
        mapping = dict(self._ctx.settings.obs_scene_map)
        if value in (None, _NO_SCENE):
            mapping.pop(str(number), None)
        else:
            mapping[str(number)] = str(value)
        self._set("obs_scene_map", mapping)

    # ------------------------------------------------------------------ actions
    def _reset_dock(self) -> None:
        from wsm.ui.overlays.dock import POS_KEY

        self._ctx.repo.kv_set(POS_KEY, None)
        dock = self._ctx.dock
        if dock is not None:
            dock.apply_mode()
        self._ctx.toast("The dock is back at the top of the screen", "success")

    def _clear_history(self) -> None:
        sheet = ConfirmSheet(
            "Clear all history?",
            "Every recorded switch, time span and action is deleted. This can't be undone.",
            "Clear history",
            danger=True,
            type_to_confirm="clear",
        )

        def go() -> None:
            self._ctx.repo.clear_history()
            self._ctx.events.data_changed.emit("history")
            self._ctx.toast("History cleared", "success")

        sheet.accepted.connect(go)
        if self._ctx.window is not None:
            self._ctx.window.show_sheet(sheet)

    def _show_welcome(self) -> None:
        from wsm.ui.overlays.onboarding import OnboardingSheet

        if self._ctx.window is not None:
            self._ctx.window.show_sheet(OnboardingSheet(self._ctx))
