"""The floating dock: every virtual desktop, one click away.

* One button per desktop with its number and/or name (Settings → Dock); the current desktop has
  an accent highlight that glides to the new one when you switch (when animations are on).
* Drag the grip (or any empty spot) to move it; the position is remembered per screen layout.
  Double-click the grip to collapse it to just the current desktop.
* **Pinned** mode keeps it on screen. **Auto-hide** keeps it out of the way until you summon it
  (mouse button, shortcut, tray, ``wsm dock``) or touch the top edge of the screen above it.
* Summoned with the mouse button or a shortcut it opens under the pointer and goes back (or
  away) after you pick a desktop or move the pointer off it.
* The sliders button next to ⋯ opens the quick panel beside the dock
  (:mod:`wsm.ui.overlays.quick_panel`); Settings → Dock can hide the button.

The dock never takes keyboard focus, so the window you were typing in stays active.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass
from typing import TYPE_CHECKING, Any

from PySide6.QtCore import QEasingCurve, QPoint, QRect, QRectF, QSize, Qt, QTimer, QVariantAnimation, Signal
from PySide6.QtGui import QColor, QCursor, QFontMetrics, QGuiApplication, QMouseEvent, QPainter, QPaintEvent
from PySide6.QtWidgets import QHBoxLayout, QWidget

from wsm.core.models import DesktopInfo
from wsm.ui import animations, fonts, icons, theme
from wsm.ui.overlays.base import SHADOW, OverlayWindow, clamp_to_screen, screen_at
from wsm.ui.widgets._common import fill_rounded
from wsm.ui.widgets.menu import Menu

if TYPE_CHECKING:
    from wsm.context import AppContext

__all__ = ["DockBar", "DockWindow", "DockItem", "layout_items", "POS_KEY"]

log = logging.getLogger(__name__)

POS_KEY = "dock_position"
BAR_HEIGHT = 36
TILE = 22
GRIP_W = 16
MORE_W = 28
PANEL_W = 28
GAP = 4
ITEM_PAD = 10
NAME_MAX = 132
SQUARE = 34
LEAVE_MS = 1400
AFTER_SWITCH_MS = 450
EDGE_POLL_MS = 250
INDICATOR_MS = 220


@dataclass(frozen=True)
class DockItem:
    """One desktop button: its index, number, label and rectangle (bar coordinates)."""

    index: int
    number: int
    label: str
    rect: QRectF


def layout_items(
    desktops: list[DesktopInfo],
    *,
    numbers: bool,
    names: bool,
    collapsed: bool,
    current: int,
    measure: Any,
    x0: float = GRIP_W + GAP,
) -> list[DockItem]:
    """Rectangles for the desktop buttons, left to right. *measure(text)* returns a text width.
    With both numbers and names off, numbers are shown (a dock of blank buttons is useless)."""
    if not numbers and not names:
        numbers = True
    shown = [d for d in desktops if d.index == current] if collapsed else list(desktops)
    if collapsed and not shown and desktops:
        shown = [desktops[0]]
    out: list[DockItem] = []
    x = float(x0)
    for d in shown:
        if names:
            text_w = min(NAME_MAX, measure(d.label))
            w = ITEM_PAD + (TILE + 8 if numbers else 0) + text_w + ITEM_PAD + 2
        else:
            w = SQUARE
        out.append(DockItem(d.index, d.number, d.label, QRectF(x, 1, w, BAR_HEIGHT - 2)))
        x += w + GAP
    return out


class DockBar(QWidget):
    """The painted row: grip · desktops · quick panel · ⋯. Emits ``activated(index)``,
    ``menu_requested(pos)``, ``panel_requested()``, ``drag_moved(delta)`` / ``drag_finished()``
    and ``collapse_toggled()``."""

    activated = Signal(int)
    panel_requested = Signal()
    menu_requested = Signal(QPoint)
    drag_moved = Signal(QPoint)
    drag_finished = Signal()
    collapse_toggled = Signal()

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._desktops: list[DesktopInfo] = []
        self._current = -1
        self._numbers = True
        self._names = True
        self._collapsed = False
        self._panel_button = True
        self._panel_open = False
        self._items: list[DockItem] = []
        self._hover = -1
        self._hover_panel = False
        self._press: QPoint | None = None
        self._press_target: str = ""
        self._dragging = False
        self._indicator: QRectF | None = None
        self._anim = QVariantAnimation(self)
        self._anim.setDuration(INDICATOR_MS)
        self._anim.setEasingCurve(QEasingCurve.Type.OutCubic)
        self._anim.valueChanged.connect(self._on_anim)
        self.setMouseTracking(True)
        self.setAttribute(Qt.WidgetAttribute.WA_Hover, True)
        self.setFixedHeight(BAR_HEIGHT)
        self.setFont(fonts.font(13, 500))

    # ------------------------------------------------------------------ data
    def set_state(
        self, desktops: list[DesktopInfo], current: int, *, numbers: bool, names: bool, collapsed: bool, panel_button: bool = True
    ) -> None:
        """Replace everything (no animation)."""
        self._desktops = list(desktops)
        self._numbers, self._names, self._collapsed = numbers, names, collapsed
        self._panel_button = panel_button
        self._current = current
        self._relayout()
        self._indicator = self._item_rect(current)
        self.update()

    def set_current(self, index: int) -> None:
        """Move the highlight to *index* (glides when animations are on)."""
        old = self._indicator
        self._current = index
        if self._collapsed:
            self._relayout()
        target = self._item_rect(index)
        if old is None or target is None or not animations.motion_enabled() or not self.isVisible() or self._collapsed:
            self._anim.stop()
            self._indicator = target
            self.update()
            return
        self._anim.stop()
        self._anim.setStartValue(old)
        self._anim.setEndValue(target)
        self._anim.start()

    def set_panel_open(self, open_: bool) -> None:
        """Highlight the quick panel button while the panel is open."""
        if open_ != self._panel_open:
            self._panel_open = open_
            self.update()

    @property
    def panel_open(self) -> bool:
        """Is the quick panel showing (its button is highlighted)?"""
        return self._panel_open

    def _on_anim(self, value: Any) -> None:
        self._indicator = QRectF(value)
        self.update()

    def items(self) -> list[DockItem]:
        """The laid-out desktop buttons."""
        return list(self._items)

    def current(self) -> int:
        """Highlighted desktop index."""
        return self._current

    def indicator_rect(self) -> QRectF | None:
        """Where the highlight is drawn now."""
        return self._indicator

    def _item_rect(self, index: int) -> QRectF | None:
        return next((i.rect for i in self._items if i.index == index), None)

    def _relayout(self) -> None:
        fm = QFontMetrics(fonts.font(13, 500))
        self._items = layout_items(
            self._desktops,
            numbers=self._numbers,
            names=self._names,
            collapsed=self._collapsed,
            current=self._current,
            measure=fm.horizontalAdvance,
        )
        end = self._items[-1].rect.right() if self._items else GRIP_W + GAP
        extra = PANEL_W + 2 if self._panel_button else 0
        self.setFixedWidth(int(end + GAP + extra + MORE_W))
        self.updateGeometry()

    def more_rect(self) -> QRectF:
        """The ⋯ button."""
        return QRectF(self.width() - MORE_W, (BAR_HEIGHT - MORE_W) / 2, MORE_W, MORE_W)

    def panel_rect(self) -> QRectF | None:
        """The quick panel button (None when it's turned off)."""
        if not self._panel_button:
            return None
        return QRectF(self.width() - MORE_W - 2 - PANEL_W, (BAR_HEIGHT - PANEL_W) / 2, PANEL_W, PANEL_W)

    def _over_panel(self, pos: QPoint) -> bool:
        r = self.panel_rect()
        return r is not None and r.contains(pos.toPointF())

    def grip_rect(self) -> QRectF:
        """The drag grip."""
        return QRectF(0, 0, GRIP_W, BAR_HEIGHT)

    def item_at(self, pos: QPoint) -> int:
        """Desktop index under *pos*, -1 for none."""
        return next((i.index for i in self._items if i.rect.contains(pos.toPointF() if hasattr(pos, "toPointF") else pos)), -1)

    def sizeHint(self) -> QSize:  # noqa: N802
        return QSize(self.width(), BAR_HEIGHT)

    # ------------------------------------------------------------------ mouse
    def mouseMoveEvent(self, event: QMouseEvent) -> None:  # noqa: N802
        pos = event.position().toPoint()
        if self._press is not None and event.buttons() & Qt.MouseButton.LeftButton:
            delta = event.globalPosition().toPoint() - self._press
            if self._dragging or delta.manhattanLength() > 4 and self._press_target in ("grip", "empty", "item"):
                if not self._dragging:
                    self._dragging = True
                    self.setCursor(Qt.CursorShape.ClosedHandCursor)
                self._press = event.globalPosition().toPoint()
                self.drag_moved.emit(delta)
                return
        hover = self.item_at(pos)
        if hover != self._hover:
            self._hover = hover
            self.update()
        over_grip = self.grip_rect().contains(pos.toPointF())
        over_panel = self._over_panel(pos)
        if over_panel != self._hover_panel:
            self._hover_panel = over_panel
            self.update()
        clickable = hover >= 0 or over_panel or self.more_rect().contains(pos.toPointF())
        self.setCursor(Qt.CursorShape.OpenHandCursor if over_grip else Qt.CursorShape.PointingHandCursor if clickable else Qt.CursorShape.ArrowCursor)
        super().mouseMoveEvent(event)

    def leaveEvent(self, event: Any) -> None:  # noqa: N802
        self._hover = -1
        self._hover_panel = False
        self.update()
        super().leaveEvent(event)

    def mousePressEvent(self, event: QMouseEvent) -> None:  # noqa: N802
        pos = event.position().toPoint()
        if event.button() == Qt.MouseButton.RightButton:
            self.menu_requested.emit(event.globalPosition().toPoint())
            return
        if event.button() != Qt.MouseButton.LeftButton:
            return
        self._press = event.globalPosition().toPoint()
        self._dragging = False
        if self.grip_rect().contains(pos.toPointF()):
            self._press_target = "grip"
        elif self.more_rect().contains(pos.toPointF()):
            self._press_target = "more"
        elif self._over_panel(pos):
            self._press_target = "panel"
        elif self.item_at(pos) >= 0:
            self._press_target = "item"
        else:
            self._press_target = "empty"

    def mouseReleaseEvent(self, event: QMouseEvent) -> None:  # noqa: N802
        if event.button() != Qt.MouseButton.LeftButton or self._press is None:
            return
        pos = event.position().toPoint()
        target, dragging = self._press_target, self._dragging
        self._press, self._dragging = None, False
        self.setCursor(Qt.CursorShape.ArrowCursor)
        if dragging:
            self.drag_finished.emit()
            return
        if target == "more" and self.more_rect().contains(pos.toPointF()):
            self.menu_requested.emit(self.mapToGlobal(self.more_rect().bottomLeft().toPoint()))
        elif target == "panel" and self._over_panel(pos):
            self.panel_requested.emit()
        elif target == "item":
            index = self.item_at(pos)
            if index >= 0:
                self.activated.emit(index)

    def mouseDoubleClickEvent(self, event: QMouseEvent) -> None:  # noqa: N802
        if self.grip_rect().contains(event.position()):
            self.collapse_toggled.emit()
            return
        super().mouseDoubleClickEvent(event)

    # ------------------------------------------------------------------ paint
    def paintEvent(self, _event: QPaintEvent) -> None:  # noqa: N802
        pal = theme.palette()
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        dpr = self.devicePixelRatioF()
        # grip: two columns of dots
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QColor(pal.text_subtle))
        cx = GRIP_W / 2.0
        for dy in (-6, 0, 6):
            for dx in (-2.5, 2.5):
                p.drawEllipse(QRectF(cx + dx - 1.25, BAR_HEIGHT / 2 + dy - 1.25, 2.5, 2.5))
        numbers = self._numbers or not self._names
        if self._indicator is not None:
            fill_rounded(p, self._indicator, 9.0, pal.accent_soft)
        for item in self._items:
            r = item.rect
            active = item.index == self._current
            if not active and item.index == self._hover:
                fill_rounded(p, r, 9.0, pal.hover)
            if self._names:
                x = r.left() + ITEM_PAD
                if numbers:
                    tile = QRectF(x, r.center().y() - TILE / 2, TILE, TILE)
                    fill_rounded(p, tile, 6.0, pal.accent if active else pal.track)
                    p.setFont(fonts.font(12, 700, tabular=True))
                    p.setPen(QColor(pal.accent_text if active else pal.text_muted))
                    p.drawText(tile, int(Qt.AlignmentFlag.AlignCenter), str(item.number))
                    x += TILE + 8
                f = fonts.font(13, 600 if active else 500)
                p.setFont(f)
                p.setPen(QColor(pal.text if active or item.index == self._hover else pal.text_muted))
                text = QFontMetrics(f).elidedText(item.label, Qt.TextElideMode.ElideRight, int(r.right() - ITEM_PAD - x + 2))
                p.drawText(QRectF(x, r.top(), r.right() - x, r.height()), int(Qt.AlignmentFlag.AlignVCenter), text)
            else:
                p.setFont(fonts.font(14, 700 if active else 600, tabular=True))
                p.setPen(QColor(pal.accent if active else pal.text_muted))
                p.drawText(r, int(Qt.AlignmentFlag.AlignCenter), str(item.number))
        panel = self.panel_rect()
        if panel is not None:
            if self._panel_open:
                fill_rounded(p, panel, 8.0, pal.accent_soft)
            elif self._hover_panel:
                fill_rounded(p, panel, 8.0, pal.hover)
            pm = icons.pixmap("sliders", 18, QColor(pal.accent if self._panel_open else pal.text_muted), dpr)
            p.drawPixmap(int(panel.center().x() - 9), int(panel.center().y() - 9), pm)
        more = self.more_rect()
        pm = icons.pixmap("more", 18, QColor(pal.text_muted), dpr)
        p.drawPixmap(int(more.center().x() - 9), int(more.center().y() - 9), pm)
        p.end()


class DockWindow(OverlayWindow):
    """The dock as a floating window, driven by settings and the desktop service."""

    radius = 13.0

    def __init__(self, ctx: AppContext) -> None:
        pin = None
        backend = ctx.desktops.backend
        if backend is not None:
            pin = lambda hwnd: backend.set_window_pinned(hwnd, True)  # noqa: E731
        super().__init__(pin=pin, padding=4)
        self._ctx = ctx
        self.setAccessibleName("Workspace Manager dock")
        self.bar = DockBar(self)
        lay = QHBoxLayout(self)
        lay.setContentsMargins(*self.content_margins())
        lay.setSpacing(0)
        lay.addWidget(self.bar)
        self.summoned = False
        self._home: QPoint | None = None
        self._leave = QTimer(self)
        self._leave.setSingleShot(True)
        self._leave.timeout.connect(self._on_leave_timeout)
        self._edge = QTimer(self)
        self._edge.setInterval(EDGE_POLL_MS)
        self._edge.timeout.connect(self._poll_edge)
        self.bar.activated.connect(self._on_activated)
        self.bar.menu_requested.connect(self.open_menu)
        self.bar.panel_requested.connect(ctx.events.toggle_panel.emit)
        self.bar.drag_moved.connect(lambda d: self.move(self.pos() + d))
        self.bar.drag_finished.connect(self._on_drag_finished)
        self.bar.collapse_toggled.connect(lambda: ctx.settings.update(dock_collapsed=not ctx.settings.dock_collapsed))
        ctx.desktops.desktops_changed.connect(self.refresh)
        ctx.desktops.current_changed.connect(self._on_current)
        ctx.settings.changed.connect(self._on_setting)
        ctx.theme.changed.connect(self.update)
        ctx.events.summon_dock.connect(self.summon)
        self.refresh()

    # ------------------------------------------------------------------ state
    def refresh(self) -> None:
        """Rebuild from the desktop list and settings."""
        s = self._ctx.settings
        d = self._ctx.desktops
        self.bar.set_state(
            d.desktops(), d.current(), numbers=s.dock_show_numbers, names=s.dock_show_names, collapsed=s.dock_collapsed, panel_button=s.dock_panel_button
        )
        self.adjustSize()
        self.update()

    def apply_mode(self) -> None:
        """Show / hide according to the settings (startup and after a change)."""
        s = self._ctx.settings
        if not s.dock_enabled or not self._ctx.desktops.available:
            self._edge.stop()
            self.summoned = False
            self.dismiss()
            return
        if s.dock_mode == "autohide":
            if not self.summoned:
                self.dismiss()
            self._edge.start()
        else:
            self._edge.stop()
            self._go_home()
            self.present()

    def _on_setting(self, key: str) -> None:
        if key in ("dock_show_numbers", "dock_show_names", "dock_collapsed", "dock_panel_button"):
            home = self.card_pos()
            self.refresh()
            if self.isVisible():
                self.move_card_to(home)
        elif key in ("dock_enabled", "dock_mode"):
            self.apply_mode()

    def _on_current(self, _old: int, new: int, _source: str) -> None:
        self.bar.set_current(new)
        if self._ctx.settings.dock_collapsed:
            home = self.card_pos()
            self.adjustSize()
            self.move_card_to(home)

    # ------------------------------------------------------------------ position
    def home_position(self) -> QPoint:
        """Where the dock lives: the saved spot when it's still on a screen, else top centre."""
        size = self.sizeHint() - QSize(2 * SHADOW, 2 * SHADOW)
        try:
            saved = self._ctx.repo.kv_get(POS_KEY)
        except Exception:  # noqa: BLE001 - a missing position is not an error
            saved = None
        if isinstance(saved, dict) and isinstance(saved.get("x"), int) and isinstance(saved.get("y"), int):
            pt = QPoint(saved["x"], saved["y"])
            screen = QGuiApplication.screenAt(pt + QPoint(20, 10))
            if screen is not None:
                area = screen.availableGeometry()
                return clamp_to_screen(QRect(pt, size), area).topLeft()
        screen = QGuiApplication.primaryScreen()
        area = screen.availableGeometry() if screen is not None else QRect(0, 0, 1920, 1080)
        return QPoint(area.center().x() - size.width() // 2, area.top() + 10)

    def _go_home(self) -> None:
        self.adjustSize()
        self.move_card_to(self.home_position())

    def _on_drag_finished(self) -> None:
        pos = self.card_pos()
        if not self.summoned:
            try:
                self._ctx.repo.kv_set(POS_KEY, {"x": pos.x(), "y": pos.y()})
            except Exception:  # noqa: BLE001
                log.debug("Could not save the dock position", exc_info=True)
        else:
            # Dragging a summoned dock adopts the new spot as home.
            self.summoned = False
            try:
                self._ctx.repo.kv_set(POS_KEY, {"x": pos.x(), "y": pos.y()})
            except Exception:  # noqa: BLE001
                log.debug("Could not save the dock position", exc_info=True)

    # ------------------------------------------------------------------ summon
    def summon(self, at_cursor: bool = True) -> None:
        """Show the dock under the pointer (or at home); a second summon while it's summoned closes it."""
        if not self._ctx.desktops.available:
            self._ctx.toast(self._ctx.backend_error or "Virtual desktops aren't available", "error")
            return
        if self.summoned and self.isVisible():
            self._restore()
            return
        self.refresh()
        self.summoned = True
        if at_cursor:
            self.place_near_cursor()
        else:
            self._go_home()
        self.present()
        self._leave.start(LEAVE_MS * 3)  # a summon nobody moves to closes on its own

    def _restore(self) -> None:
        """Back home (pinned) or away (auto-hide / dock off) after a summon."""
        self._leave.stop()
        self.summoned = False
        s = self._ctx.settings
        if s.dock_enabled and s.dock_mode == "pinned":
            if animations.motion_enabled() and self.isVisible():
                animations.slide(self, None, self.home_position() - QPoint(SHADOW, SHADOW), 200)
            else:
                self._go_home()
        else:
            self.dismiss()

    def _on_leave_timeout(self) -> None:
        if self.summoned and not self.geometry().contains(QCursor.pos()):
            self._restore()

    def enterEvent(self, event: Any) -> None:  # noqa: N802
        self._leave.stop()
        super().enterEvent(event)

    def leaveEvent(self, event: Any) -> None:  # noqa: N802
        if self.summoned:
            self._leave.start(LEAVE_MS)
        elif self._ctx.settings.dock_mode == "autohide" and self.isVisible():
            self._leave.start(LEAVE_MS)
            self.summoned = True  # edge-peeked: hide again like a summon
        super().leaveEvent(event)

    def _poll_edge(self) -> None:
        if self.isVisible() or QGuiApplication.mouseButtons() != Qt.MouseButton.NoButton:
            return
        cursor = QCursor.pos()
        screen = screen_at(cursor)
        if screen is None:
            return
        geo = screen.geometry()
        if cursor.y() > geo.top() + 1:
            return
        home = self.home_position()
        width = self.card_size().width() or self.sizeHint().width()
        if home.x() - 40 <= cursor.x() <= home.x() + width + 40 and geo.contains(home):
            self.refresh()
            self._go_home()
            self.summoned = True
            self.present()
            self._leave.start(LEAVE_MS * 2)

    # ------------------------------------------------------------------ actions
    def _on_activated(self, index: int) -> None:
        try:
            self._ctx.desktops.switch(index, "dock")
        except Exception as err:  # noqa: BLE001 - DesktopError text is user-facing
            self._ctx.toast(str(err), "error")
            return
        if self.summoned:
            QTimer.singleShot(AFTER_SWITCH_MS, self._restore)

    def open_menu(self, pos: QPoint) -> None:
        """The ⋯ / right-click menu."""
        ctx = self._ctx
        s = ctx.settings
        self._leave.stop()
        menu = Menu(None, delete_on_hide=True)
        menu.add_action("New desktop", self._new_desktop, icon="plus")
        menu.add_action("Rename this desktop…", self._rename_current, icon="edit")
        menu.add_separator()
        menu.add_action("Show numbers", lambda: s.update(dock_show_numbers=not s.dock_show_numbers), checkable=True, checked=s.dock_show_numbers)
        menu.add_action("Show names", lambda: s.update(dock_show_names=not s.dock_show_names), checkable=True, checked=s.dock_show_names)
        menu.add_action("Compact (current desktop only)", lambda: s.update(dock_collapsed=not s.dock_collapsed), checkable=True, checked=s.dock_collapsed)
        menu.add_action(
            "Auto-hide",
            lambda: s.update(dock_mode="pinned" if s.dock_mode == "autohide" else "autohide"),
            checkable=True,
            checked=s.dock_mode == "autohide",
        )
        menu.add_separator()
        menu.add_action("Quick panel", ctx.events.toggle_panel.emit, icon="sliders")
        menu.add_action("Macro deck", ctx.events.toggle_deck.emit, icon="grid")
        menu.add_action("Open Workspace Manager", lambda: ctx.window.show_main("desktops") if ctx.window else None, icon="external")
        menu.add_action("Hide the dock", lambda: s.update(dock_enabled=False), icon="eye_off")
        menu.aboutToHide.connect(lambda: self._leave.start(LEAVE_MS) if self.summoned else None)
        menu.popup(pos)

    def _new_desktop(self) -> None:
        try:
            index = self._ctx.desktops.create("")
            self._ctx.toast(f"Created desktop {index + 1}", "success")
        except Exception as err:  # noqa: BLE001
            self._ctx.toast(str(err), "error")

    def _rename_current(self) -> None:
        window = self._ctx.window
        if window is None:
            return
        window.show_main("desktops")
        page = window.page("desktops")
        hook = getattr(page, "rename_desktop", None)
        if callable(hook):
            hook(self._ctx.desktops.current())

    def paintEvent(self, event: QPaintEvent) -> None:  # noqa: N802
        super().paintEvent(event)
