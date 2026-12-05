"""DeckGrid: the Stream Deck–style grid of macro keys.

Used twice: in the floating macro deck (click a key to run it) and on the Macro deck page (click
a key to edit it, an empty slot to add one, drag a key onto another slot to move it there).
"""

from __future__ import annotations

from typing import Any

from PySide6.QtCore import QPoint, QPointF, QRectF, QSize, Qt, Signal
from PySide6.QtGui import QMouseEvent, QPainter, QPaintEvent
from PySide6.QtWidgets import QSizePolicy, QWidget

from wsm.core.models import Macro
from wsm.ui import theme
from wsm.ui.macro_style import paint_empty_key, paint_key

__all__ = ["DeckGrid"]

DRAG_THRESHOLD = 6


class DeckGrid(QWidget):
    """``cols × rows`` key slots of ``key`` px with ``gap`` px between them."""

    key_clicked = Signal(int)  # macro id
    empty_clicked = Signal(int)  # position
    key_moved = Signal(int, int)  # macro id, new position
    key_context = Signal(int, QPoint)  # macro id, global pos

    def __init__(self, cols: int = 5, rows: int = 3, parent: QWidget | None = None, *, key: int = 84, gap: int = 10, edit_mode: bool = False) -> None:
        super().__init__(parent)
        self._cols, self._rows = cols, rows
        self._key, self._gap = key, gap
        self._edit = edit_mode
        self._macros: dict[int, Macro] = {}
        self._hover = -1
        self._press_pos: QPoint | None = None
        self._press_slot = -1
        self._drag_slot = -1
        self._drag_point = QPointF()
        self._running: int | None = None
        self._numbers = False
        self.setMouseTracking(True)
        self.setAttribute(Qt.WidgetAttribute.WA_Hover, True)
        self.setSizePolicy(QSizePolicy.Policy.Fixed, QSizePolicy.Policy.Fixed)
        self._resize()

    # ------------------------------------------------------------------ data
    def set_size(self, cols: int, rows: int) -> None:
        """Change the grid dimensions."""
        self._cols, self._rows = cols, rows
        self._resize()
        self.update()

    def set_key_size(self, key: int, gap: int | None = None) -> None:
        """Change the key size."""
        self._key = key
        if gap is not None:
            self._gap = gap
        self._resize()
        self.update()

    def slots(self) -> int:
        """Number of visible slots."""
        return self._cols * self._rows

    def set_macros(self, macros: list[Macro]) -> None:
        """Place *macros* by their ``position`` (positions outside the grid aren't shown)."""
        self._macros = {m.position: m for m in macros if 0 <= m.position < self.slots()}
        self.update()

    def hidden_count(self, macros: list[Macro]) -> int:
        """How many of *macros* don't fit in the grid."""
        return sum(1 for m in macros if not 0 <= m.position < self.slots())

    def macro_at_slot(self, slot: int) -> Macro | None:
        """The macro in *slot*."""
        return self._macros.get(slot)

    def set_running(self, macro_id: int | None) -> None:
        """Outline the key of the macro that is running."""
        self._running = macro_id
        self.update()

    def set_show_numbers(self, on: bool) -> None:
        """Badge the first nine keys 1–9."""
        self._numbers = on
        self.update()

    # ------------------------------------------------------------------ geometry
    def _resize(self) -> None:
        w = self._cols * self._key + (self._cols - 1) * self._gap
        h = self._rows * self._key + (self._rows - 1) * self._gap
        self.setFixedSize(w, h)

    def sizeHint(self) -> QSize:  # noqa: N802
        return self.size()

    def slot_rect(self, slot: int) -> QRectF:
        """Rectangle of *slot* (row-major)."""
        r, c = divmod(slot, self._cols)
        return QRectF(c * (self._key + self._gap), r * (self._key + self._gap), self._key, self._key)

    def slot_at(self, pos: QPointF) -> int:
        """Slot under *pos*, -1 for none (the gaps count as none)."""
        for slot in range(self.slots()):
            if self.slot_rect(slot).contains(pos):
                return slot
        return -1

    # ------------------------------------------------------------------ mouse
    def mouseMoveEvent(self, event: QMouseEvent) -> None:  # noqa: N802
        pos = event.position()
        if self._edit and self._press_pos is not None and self._press_slot in self._macros:
            if self._drag_slot < 0 and (event.position().toPoint() - self._press_pos).manhattanLength() > DRAG_THRESHOLD:
                self._drag_slot = self._press_slot
                self.setCursor(Qt.CursorShape.ClosedHandCursor)
            if self._drag_slot >= 0:
                self._drag_point = pos
        hover = self.slot_at(pos)
        if hover != self._hover or self._drag_slot >= 0:
            self._hover = hover
            if self._drag_slot < 0:
                clickable = hover in self._macros or (self._edit and hover >= 0)
                self.setCursor(Qt.CursorShape.PointingHandCursor if clickable else Qt.CursorShape.ArrowCursor)
            self.update()
        super().mouseMoveEvent(event)

    def leaveEvent(self, event: Any) -> None:  # noqa: N802
        self._hover = -1
        self.update()
        super().leaveEvent(event)

    def mousePressEvent(self, event: QMouseEvent) -> None:  # noqa: N802
        slot = self.slot_at(event.position())
        if event.button() == Qt.MouseButton.RightButton and slot in self._macros:
            self.key_context.emit(self._macros[slot].id, event.globalPosition().toPoint())
            return
        if event.button() == Qt.MouseButton.LeftButton:
            self._press_pos = event.position().toPoint()
            self._press_slot = slot

    def mouseReleaseEvent(self, event: QMouseEvent) -> None:  # noqa: N802
        if event.button() != Qt.MouseButton.LeftButton:
            return
        slot = self.slot_at(event.position())
        drag, press = self._drag_slot, self._press_slot
        self._press_pos, self._press_slot, self._drag_slot = None, -1, -1
        self.setCursor(Qt.CursorShape.ArrowCursor)
        self.update()
        if drag >= 0:
            if slot >= 0 and slot != drag:
                self.key_moved.emit(self._macros[drag].id, slot)
            return
        if slot < 0 or slot != press:
            return
        if slot in self._macros:
            self.key_clicked.emit(self._macros[slot].id)
        elif self._edit:
            self.empty_clicked.emit(slot)

    # ------------------------------------------------------------------ paint
    def paintEvent(self, _event: QPaintEvent) -> None:  # noqa: N802
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        pal = theme.palette()
        for slot in range(self.slots()):
            rect = self.slot_rect(slot)
            macro = self._macros.get(slot)
            hover = 1.0 if slot == self._hover else 0.0
            if self._drag_slot >= 0 and slot == self._hover and slot != self._drag_slot:
                p.setPen(theme.with_alpha(pal.accent, 0.9))
                p.setBrush(theme.with_alpha(pal.accent, 0.10))
                p.drawRoundedRect(rect.adjusted(1, 1, -1, -1), 14.0, 14.0)
            if macro is None or slot == self._drag_slot:
                paint_empty_key(p, rect, hover=hover if self._edit else 0.0, plus=self._edit)
                continue
            badge = str(slot + 1) if self._numbers and slot < 9 else ""
            paint_key(p, rect, macro.name, macro.icon, macro.color, hover=hover, running=macro.id == self._running, badge=badge)
        if self._drag_slot >= 0 and self._drag_slot in self._macros:
            m = self._macros[self._drag_slot]
            r = QRectF(0, 0, self._key, self._key)
            r.moveCenter(self._drag_point)
            p.setOpacity(0.85)
            paint_key(p, r, m.name, m.icon, m.color, hover=1.0)
        p.end()
