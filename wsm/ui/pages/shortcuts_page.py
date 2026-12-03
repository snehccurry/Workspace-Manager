"""Shortcuts page: every global shortcut with a recorder, its live status, conflict checks, and the
mouse button that summons the dock."""

from __future__ import annotations

from typing import TYPE_CHECKING

from PySide6.QtCore import Qt
from PySide6.QtWidgets import QHBoxLayout, QVBoxLayout, QWidget

from wsm.core.actions import ACTION_GROUPS, DEFAULT_BINDINGS, macro_id_of
from wsm.ui.pages._kit import LazyRefresh
from wsm.ui.shortcut_recorder import ShortcutRecorder
from wsm.ui.widgets.banner import InlineBanner
from wsm.ui.widgets.buttons import Button, IconButton
from wsm.ui.widgets.labels import Caption, Label
from wsm.ui.widgets.page import PageHeader, PageScroll
from wsm.ui.widgets.select import Select
from wsm.ui.widgets.settings_row import SettingsGroup, SettingsRow
from wsm.ui.widgets.sheet import ConfirmSheet
from wsm.ui.widgets.toggle import Toggle

if TYPE_CHECKING:
    from wsm.context import AppContext

__all__ = ["ShortcutsPage", "MOUSE_OPTIONS"]

MOUSE_OPTIONS: tuple[tuple[str, str], ...] = (
    ("off", "Off"),
    ("x1", "Mouse button 4 (back)"),
    ("x2", "Mouse button 5 (forward)"),
    ("ctrl_middle", "Ctrl + middle click"),
)

_TONE_FOR = {"ok": None, "unbound": None, "off": None, "invalid": "danger", "reserved": "danger", "duplicate": "danger", "in_use": "warning"}


class _ShortcutRow(SettingsRow):
    """Label + status line, recorder, reset."""

    def __init__(self, page: ShortcutsPage, action: str, label: str) -> None:
        super().__init__(label, None)
        self.action = action
        self.recorder = ShortcutRecorder("", self, on_listen=page.on_listen)
        self.recorder.recorded.connect(lambda text: page.set_binding(action, text))
        self.recorder.refused.connect(lambda why: self.show_status("invalid", why))
        self.reset = IconButton("undo", "Back to the default", 28, self)
        self.reset.clicked.connect(lambda: page.set_binding(action, DEFAULT_BINDINGS.get(action, "")))
        self.add_control(self.recorder)
        self.add_control(self.reset)

    def show_status(self, status: str, message: str) -> None:
        tone = _TONE_FOR.get(status)
        self.set_description(message or None)
        self.description_label.setProperty("tone", tone or "")
        self.description_label.style().unpolish(self.description_label)
        self.description_label.style().polish(self.description_label)
        self.recorder.set_error(tone == "danger")


class ShortcutsPage(LazyRefresh, QWidget):
    """Grouped shortcut rows."""

    def __init__(self, ctx: AppContext, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._ctx = ctx
        self._listening = False
        self.rows: dict[str, _ShortcutRow] = {}
        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        self.scroll = PageScroll(860, self)
        outer.addWidget(self.scroll)
        lay = self.scroll.content_layout
        reset_all = Button("Reset all", "ghost", "undo")
        reset_all.clicked.connect(self._reset_all)
        self.enabled = Toggle(ctx.settings.hotkeys_enabled, accessible_name="Global shortcuts")
        self.enabled.clicked.connect(lambda: ctx.settings.update(hotkeys_enabled=self.enabled.isChecked()))
        on_box = QWidget()
        ob = QHBoxLayout(on_box)
        ob.setContentsMargins(0, 0, 0, 0)
        ob.setSpacing(8)
        ob.addWidget(Label("On", "body"), 0, Qt.AlignmentFlag.AlignVCenter)
        ob.addWidget(self.enabled, 0, Qt.AlignmentFlag.AlignVCenter)
        on_box.setFixedHeight(reset_all.sizeHint().height())
        self.header = PageHeader(
            "Shortcuts",
            [reset_all, on_box],
            subtitle="Global shortcuts work everywhere, even when this window is hidden. Click one to change it, Backspace to clear it.",
        )
        lay.addWidget(self.header)
        self.off_banner = InlineBanner("warning", "Global shortcuts are off. Turn them on to use them.", icon="alert")
        lay.addWidget(self.off_banner)
        self.problem_banner = InlineBanner("warning", "", icon="alert")
        lay.addWidget(self.problem_banner)
        self.altgr_note = InlineBanner(
            "info",
            "Your keyboard layout has an AltGr key, where Ctrl+Alt+key types characters like @ or €. "
            "Shortcuts marked below may block typing them.",
            icon="info",
        )
        self.altgr_note.hide()
        lay.addWidget(self.altgr_note)

        mouse = SettingsGroup("Mouse")
        self.mouse = Select(MOUSE_OPTIONS, ctx.settings.mouse_button, min_width=220)
        self.mouse.valueChanged.connect(lambda v: ctx.settings.update(mouse_button=v))
        mouse.add(
            "Show the dock at the pointer",
            "The button keeps doing its usual job in other apps too (Back in a browser).",
            self.mouse,
        )
        lay.addWidget(mouse)

        for title, actions in ACTION_GROUPS:
            group = SettingsGroup(title)
            for action in actions:
                label = ctx.hotkeys.labels().get(action, action) if ctx.hotkeys is not None else action
                row = _ShortcutRow(self, action, label)
                self.rows[action] = row
                group.add_row(row)
            lay.addWidget(group)
        self.macro_group = SettingsGroup("Macros")
        lay.addWidget(self.macro_group)
        self.macro_hint = Caption("Give a macro its own shortcut in its editor on the Macro deck page.")
        lay.addWidget(self.macro_hint)
        lay.addSpacing(8)

        ctx.settings.changed.connect(self._on_setting)
        ctx.events.data_changed.connect(lambda kind: self.mark_dirty() if kind in ("macros", "all") else None)
        if ctx.hotkeys is not None:
            ctx.hotkeys.statuses_changed.connect(self.mark_dirty)
        self.refresh()

    def _on_setting(self, key: str) -> None:
        if key == "hotkeys_enabled":
            self.enabled.setChecked(self._ctx.settings.hotkeys_enabled)
            self.mark_dirty()
        elif key == "mouse_button":
            self.mouse.set_value(self._ctx.settings.mouse_button)
        elif key == "hotkeys":
            self.mark_dirty()

    # ------------------------------------------------------------------ data
    def refresh(self) -> None:
        """Re-read bindings and statuses."""
        ctx = self._ctx
        service = ctx.hotkeys
        binds = service.bindings() if service is not None else dict(ctx.settings.hotkeys)
        conflicts = service.conflicts(binds) if service is not None else {}
        problems = 0
        for action, row in self.rows.items():
            text = binds.get(action, "")
            if not row.recorder.is_listening():
                row.recorder.set_value(text)
            status, message = service.status(action) if service is not None else ("ok", "")
            warn = next((c.message for c in conflicts.get(action, []) if c.level == "warning"), "")
            if status == "ok" and warn:
                status, message = "warning", warn
            row.show_status(status if status != "warning" else "in_use", message)
            row.reset.setVisible(text != DEFAULT_BINDINGS.get(action, ""))
            if status in ("invalid", "reserved", "duplicate", "in_use"):
                problems += 1
        # macro rows
        self.macro_group.clear()
        macro_rows = 0
        for macro in ctx.repo.macros():
            action = f"macro:{macro.id}"
            text = binds.get(action, "")
            if not text:
                continue
            row = _ShortcutRow(self, action, f"Run “{macro.name}”")
            row.recorder.set_value(text)
            status, message = service.status(action) if service is not None else ("ok", "")
            row.show_status(status, message)
            row.reset.setToolTip("Remove the shortcut")
            row.reset.clicked.disconnect()
            row.reset.clicked.connect(lambda _c=False, a=action: self.set_binding(a, ""))
            self.macro_group.add_row(row)
            macro_rows += 1
            if status in ("invalid", "reserved", "duplicate", "in_use"):
                problems += 1
        self.macro_group.setVisible(macro_rows > 0)
        self.off_banner.setVisible(not ctx.settings.hotkeys_enabled)
        self.problem_banner.set_text(
            f"{problems} shortcut{'s' if problems != 1 else ''} can't be used as set. See the notes below."
        )
        self.problem_banner.setVisible(problems > 0 and ctx.settings.hotkeys_enabled)
        altgr = any(c.kind == "altgr" for cs in conflicts.values() for c in cs)
        self.altgr_note.setVisible(altgr)

    # ------------------------------------------------------------------ editing
    def on_listen(self, listening: bool) -> None:
        """Release the global shortcuts while a recorder listens."""
        service = self._ctx.hotkeys
        if service is None or listening == self._listening:
            return
        self._listening = listening
        (service.suspend if listening else service.resume)()

    def set_binding(self, action: str, text: str) -> None:
        """Store *text* for *action* unless it conflicts (then show why and keep the old one)."""
        ctx = self._ctx
        service = ctx.hotkeys
        binds = service.bindings() if service is not None else dict(ctx.settings.hotkeys)
        binds[action] = text
        if text and service is not None:
            errors = [c for c in service.conflicts(binds).get(action, []) if c.level == "error"]
            if errors:
                row = self.rows.get(action) or next((r for r in self.macro_group.rows() if getattr(r, "action", "") == action), None)
                if row is not None:
                    row.recorder.set_value(service.bindings().get(action, ""))
                    row.show_status("duplicate", errors[0].message)
                return
        stored = dict(ctx.settings.hotkeys)
        if macro_id_of(action) is not None and not text:
            stored.pop(action, None)
        else:
            stored[action] = text
        ctx.settings.update(hotkeys=stored)

    def _reset_all(self) -> None:
        sheet = ConfirmSheet("Reset every shortcut?", "Desktop, window and deck shortcuts go back to their defaults. Macro shortcuts are kept.", "Reset")

        def go() -> None:
            stored = {a: t for a, t in self._ctx.settings.hotkeys.items() if macro_id_of(a) is not None}
            stored.update(DEFAULT_BINDINGS)
            self._ctx.settings.update(hotkeys=stored)

        sheet.accepted.connect(go)
        if self._ctx.window is not None:
            self._ctx.window.show_sheet(sheet)
