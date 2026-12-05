"""Desktops page: every virtual desktop — switch, rename, add, remove — plus today's time on each
and the shortcut that goes there."""

from __future__ import annotations

import logging
from typing import TYPE_CHECKING

from PySide6.QtCore import Qt
from PySide6.QtWidgets import QHBoxLayout, QSizePolicy, QVBoxLayout, QWidget

from wsm.core import analytics
from wsm.core.timefmt import fmt_duration
from wsm.ui.pages._kit import LazyRefresh, NumberTile, TextSheet
from wsm.ui.widgets.banner import InlineBanner
from wsm.ui.widgets.buttons import Button, IconButton
from wsm.ui.widgets.card import Card
from wsm.ui.widgets.empty_state import EmptyState
from wsm.ui.widgets.labels import Badge, Caption, ElidedLabel, Kbd, Label
from wsm.ui.widgets.list_row import ListRow
from wsm.ui.widgets.page import PageHeader, PageScroll
from wsm.ui.widgets.sheet import ConfirmSheet

if TYPE_CHECKING:
    from wsm.context import AppContext

__all__ = ["DesktopsPage"]

log = logging.getLogger(__name__)


class _DesktopRow(ListRow):
    """Number tile · name (+ today's time, shortcut, scene) · actions."""

    def __init__(self, page: DesktopsPage, index: int, name: str, label: str, *, current: bool, can_remove: bool, today: float, shortcut: str, scene: str) -> None:
        super().__init__(64, None, separator=True, clickable=not current, padding=(16, 12))
        self.index = index
        self.tile = NumberTile(index + 1, current, self, size=36)
        self.add_leading(self.tile)
        top = QHBoxLayout()
        top.setSpacing(8)
        self.name_label = ElidedLabel(label, "label", self)
        self.name_label.setTextFormat(Qt.TextFormat.PlainText)
        # As wide as the name (it elides only when the row is too narrow), badges right after it.
        self.name_label.setSizePolicy(QSizePolicy.Policy.Preferred, QSizePolicy.Policy.Preferred)
        top.addWidget(self.name_label, 0)
        if current:
            top.addWidget(Badge("Current", "accent", self))
        if not name.strip():
            top.addWidget(Badge("Unnamed", "neutral", self))
        top.addStretch(1)
        box = QWidget(self)
        box.setLayout(top)
        top.setContentsMargins(0, 0, 0, 0)
        self.add_content(box)
        bits = [f"{fmt_duration(today)} today" if today >= 60 else "Not used today"]
        if scene:
            bits.append(f"OBS: {scene}")
        self.set_subtitle(" · ".join(bits))
        if shortcut:
            self.add_trailing(Kbd(shortcut, self))
        go = Button("Switch", "secondary", size="sm", parent=self)
        go.setEnabled(not current)
        go.clicked.connect(lambda: page.switch_to(index))
        self.add_trailing(go, hover_only=True)
        rename = IconButton("edit", "Rename", 28, self)
        rename.clicked.connect(lambda: page.rename_desktop(index))
        self.add_trailing(rename, hover_only=True)
        remove = IconButton("trash", "Remove this desktop" if can_remove else "Windows needs at least one desktop", 28, self)
        remove.setEnabled(can_remove)
        remove.clicked.connect(lambda: page.remove_desktop(index))
        self.add_trailing(remove, hover_only=True)
        if not current:
            self.clicked.connect(lambda: page.switch_to(index))
        self.activated.connect(lambda: page.rename_desktop(index))


class DesktopsPage(LazyRefresh, QWidget):
    """The first page."""

    def __init__(self, ctx: AppContext, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._ctx = ctx
        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        self.scroll = PageScroll(860, self)
        outer.addWidget(self.scroll)
        lay = self.scroll.content_layout
        self.new_btn = Button("New desktop", "primary", "plus")
        self.new_btn.clicked.connect(self.new_item)
        self.header = PageHeader(
            "Desktops",
            [self.new_btn],
            subtitle="Click a desktop to go there. Names show in the dock, the tray and the command line.",
        )
        lay.addWidget(self.header)
        self.error = InlineBanner("danger", "", icon="alert")
        self.error.hide()
        lay.addWidget(self.error)
        self.tip = InlineBanner(
            "info",
            "Tip: give your desktops names like Code, Browser or Music. They appear in the dock, and "
            "“wsm switch code” finds a desktop by name.",
            [("Name desktop 1", lambda: self.rename_desktop(self._first_unnamed()))],
            dismissible=True,
            icon="sparkle",
        )
        self.tip.dismissed.connect(lambda: ctx.repo.kv_set("tip_rename_dismissed", True))
        self.tip.hide()
        lay.addWidget(self.tip)
        self.card = Card(padding=(4, 4, 4, 4))
        self.rows_box = QVBoxLayout()
        self.rows_box.setSpacing(0)
        self.card.body.addLayout(self.rows_box)
        lay.addWidget(self.card)
        self.unavailable = EmptyState(
            "desktops",
            "Virtual desktops aren't available",
            "Workspace Manager couldn't load VirtualDesktopAccessor.dll. It needs 64-bit Windows 10 or 11.",
        )
        self.unavailable.hide()
        lay.addWidget(self.unavailable)

        tips = Card("Windows and desktops", padding=20)
        tbox = QVBoxLayout()
        tbox.setSpacing(10)
        self.tips_labels: list[tuple[Label, Kbd]] = []
        for action, text in (
            ("move_next", "Move the active window to the next desktop"),
            ("move_prev", "Move it to the previous desktop"),
            ("pin_window", "Pin the active window to every desktop (press again to unpin)"),
            ("pin_app", "Pin every window of the active app, like a chat app you always want"),
            ("last", "Jump back to the desktop you were just on"),
        ):
            row = QHBoxLayout()
            label = Label(text, "body")
            row.addWidget(label, 1)
            kbd = Kbd("")
            kbd.setProperty("wsm_action", action)
            row.addWidget(kbd)
            tbox.addLayout(row)
            self.tips_labels.append((label, kbd))
        tbox.addWidget(Caption("Change these on the Shortcuts page. Some windows (Task Manager, elevated apps) can't be moved or pinned by other programs."))
        tips.body.addLayout(tbox)
        self.tips_card = tips
        lay.addWidget(tips)

        d = ctx.desktops
        d.desktops_changed.connect(self.mark_dirty)
        d.current_changed.connect(self.mark_dirty)
        ctx.events.data_changed.connect(lambda kind: self.mark_dirty() if kind in ("history", "settings", "all") else None)
        ctx.settings.changed.connect(lambda key: self.mark_dirty() if key in ("hotkeys", "obs_scene_map") else None)
        self.refresh()

    # ------------------------------------------------------------------ data
    def _first_unnamed(self) -> int:
        return next((x.index for x in self._ctx.desktops.desktops() if not x.name.strip()), 0)

    def refresh(self) -> None:
        """Rebuild the list."""
        ctx = self._ctx
        d = ctx.desktops
        available = d.available and d.count() > 0
        self.unavailable.setVisible(not available)
        self.card.setVisible(available)
        self.new_btn.setEnabled(available)
        self.tips_card.setVisible(available)
        if not available:
            self.error.set_text(ctx.backend_error or "Virtual desktops aren't available.")
            self.error.setVisible(bool(ctx.backend_error))
            self.tip.hide()
            return
        self.error.hide()
        while self.rows_box.count():
            item = self.rows_box.takeAt(0)
            w = item.widget()
            if w is not None:
                w.deleteLater()
        today = ctx.today()
        try:
            per = dict(analytics.time_per_desktop_index(ctx.repo.spans(today, today), today, today))
        except Exception:  # noqa: BLE001 - a history read error shouldn't hide the desktops
            log.exception("Could not read today's time")
            per = {}
        if ctx.tracker is not None:
            per[d.current()] = per.get(d.current(), 0.0) + ctx.tracker.open_seconds()
        binds = ctx.hotkeys.bindings() if ctx.hotkeys is not None else {}
        scenes = ctx.settings.obs_scene_map if ctx.settings.obs_enabled else {}
        cur = d.current()
        infos = d.desktops()
        for info in infos:
            row = _DesktopRow(
                self,
                info.index,
                info.name,
                info.label,
                current=info.index == cur,
                can_remove=len(infos) > 1,
                today=per.get(info.index, 0.0),
                shortcut=binds.get(f"desktop:{info.number}", ""),
                scene=str(scenes.get(str(info.number), "")),
            )
            row.set_separator(info.index != infos[-1].index)
            self.rows_box.addWidget(row)
        unnamed = [x for x in infos if not x.name.strip()]
        dismissed = bool(ctx.repo.kv_get("tip_rename_dismissed"))
        if unnamed and not dismissed:
            self.tip.set_actions([(f"Name desktop {unnamed[0].number}", lambda: self.rename_desktop(self._first_unnamed()))])
            self.tip.show()
        else:
            self.tip.hide()
        for _label, kbd in self.tips_labels:
            kbd.set_keys(binds.get(str(kbd.property("wsm_action")), "") or "Not set")

    # ------------------------------------------------------------------ actions
    def switch_to(self, index: int) -> None:
        """Go to desktop *index*."""
        try:
            self._ctx.desktops.switch(index, "app")
        except Exception as err:  # noqa: BLE001 - DesktopError is user-facing
            self._ctx.toast(str(err), "error")

    def new_item(self) -> None:
        """Ask for a name, then create a desktop."""
        if not self._ctx.desktops.available:
            return

        def create(name: str) -> str | None:
            try:
                index = self._ctx.desktops.create(name)
            except Exception as err:  # noqa: BLE001
                return str(err)
            self._ctx.toast(f"Created desktop {index + 1}", "success")
            return None

        self._show(TextSheet("New desktop", "", placeholder="Name (optional), e.g. Music", ok_text="Create", on_accept=create))

    def rename_desktop(self, index: int) -> None:
        """Rename sheet for desktop *index*."""
        d = self._ctx.desktops
        if not d.available or not 0 <= index < d.count():
            return
        current = d.desktops()[index].name

        def rename(name: str) -> str | None:
            try:
                d.rename(index, name)
            except Exception as err:  # noqa: BLE001
                return str(err)
            return None

        self._show(
            TextSheet(
                f"Rename desktop {index + 1}",
                current,
                placeholder=f"Desktop {index + 1}",
                hint="Leave it empty to go back to Windows' default name.",
                on_accept=rename,
            )
        )

    def remove_desktop(self, index: int) -> None:
        """Confirm, then remove desktop *index* (its windows move next door)."""
        d = self._ctx.desktops
        if d.count() <= 1:
            return
        label = d.label(index)
        neighbour = index - 1 if index > 0 else 1
        sheet = ConfirmSheet(
            f"Remove “{label}”?",
            f"Its windows move to {d.label(neighbour)}. Nothing is closed.",
            "Remove desktop",
            danger=True,
        )

        def go() -> None:
            try:
                d.remove(index)
            except Exception as err:  # noqa: BLE001
                self._ctx.toast(str(err), "error")
                return
            self._ctx.toast(f"Removed {label}", "success")

        sheet.accepted.connect(go)
        self._show(sheet)

    def _show(self, sheet: object) -> None:
        window = self._ctx.window
        if window is not None:
            window.show_sheet(sheet)
