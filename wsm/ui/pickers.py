"""IconPicker and ColorPicker: compact painted pickers for macro keys and workspaces."""

from __future__ import annotations

from collections.abc import Sequence

from PySide6.QtCore import QRectF, QSize, Qt, Signal
from PySide6.QtGui import QColor, QKeyEvent, QMouseEvent, QPainter, QPaintEvent
from PySide6.QtWidgets import QSizePolicy, QWidget

from wsm.ui import icons, theme
from wsm.ui.macro_style import KEY_COLORS, KEY_ICONS, key_color
from wsm.ui.widgets._common import KeyboardFocusMixin, fill_rounded

__all__ = ["IconPicker", "ColorPicker"]


class _GridPicker(KeyboardFocusMixin, QWidget):
    valueChanged = Signal(str)

    def __init__(self, values: Sequence[str], value: str, cell: int, cols: int, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._values = list(values)
        self._value = value if value in self._values else self._values[0]
        self._cell = cell
        self._cols = cols
        self._hover = -1
        self._gap = 6
        self._ring_radius = 8.0
        self.setMouseTracking(True)
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setSizePolicy(QSizePolicy.Policy.Fixed, QSizePolicy.Policy.Fixed)
        rows = (len(self._values) + cols - 1) // cols
        self.setFixedSize(cols * cell + (cols - 1) * self._gap, rows * cell + (rows - 1) * self._gap)

    def value(self) -> str:
        return self._value

    def set_value(self, value: str) -> None:
        if value in self._values:
            self._value = value
            self.update()

    def sizeHint(self) -> QSize:  # noqa: N802
        return self.size()

    def cell_rect(self, i: int) -> QRectF:
        r, c = divmod(i, self._cols)
        return QRectF(c * (self._cell + self._gap), r * (self._cell + self._gap), self._cell, self._cell)

    def _index_at(self, pos: object) -> int:
        return next((i for i in range(len(self._values)) if self.cell_rect(i).contains(pos)), -1)  # type: ignore[arg-type]

    def mouseMoveEvent(self, event: QMouseEvent) -> None:  # noqa: N802
        i = self._index_at(event.position())
        if i != self._hover:
            self._hover = i
            self.update()

    def leaveEvent(self, event: object) -> None:  # noqa: N802
        self._hover = -1
        self.update()

    def mouseReleaseEvent(self, event: QMouseEvent) -> None:  # noqa: N802
        i = self._index_at(event.position())
        if i >= 0 and event.button() == Qt.MouseButton.LeftButton:
            self._pick(self._values[i])

    def _pick(self, value: str) -> None:
        if value != self._value:
            self._value = value
            self.update()
            self.valueChanged.emit(value)

    def keyPressEvent(self, event: QKeyEvent) -> None:  # noqa: N802
        i = self._values.index(self._value)
        step = {Qt.Key.Key_Left: -1, Qt.Key.Key_Right: 1, Qt.Key.Key_Up: -self._cols, Qt.Key.Key_Down: self._cols}.get(Qt.Key(event.key()))
        if step is not None:
            j = i + step
            if 0 <= j < len(self._values):
                self._pick(self._values[j])
            event.accept()
            return
        super().keyPressEvent(event)


class IconPicker(_GridPicker):
    """A grid of icons in the chosen colour."""

    def __init__(self, value: str = "bolt", color: str = "accent", parent: QWidget | None = None, *, cols: int = 10) -> None:
        super().__init__(KEY_ICONS, value, 32, cols, parent)
        self._color = color
        self.setAccessibleName("Icon")

    def set_color(self, color: str) -> None:
        self._color = color
        self.update()

    def paintEvent(self, _event: QPaintEvent) -> None:  # noqa: N802
        pal = theme.palette()
        c = key_color(self._color, pal)
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        for i, name in enumerate(self._values):
            r = self.cell_rect(i)
            selected = name == self._value
            if selected:
                fill_rounded(p, r, 8.0, theme.with_alpha(c, 0.18), theme.with_alpha(c, 0.7), 1.5)
            elif i == self._hover:
                fill_rounded(p, r, 8.0, pal.hover)
            color = c if selected else QColor(pal.text_muted)
            p.drawPixmap(int(r.center().x() - 9), int(r.center().y() - 9), icons.pixmap(name, 18, color, self.devicePixelRatioF()))
        p.end()


class ColorPicker(_GridPicker):
    """A row of colour dots."""

    def __init__(self, value: str = "accent", parent: QWidget | None = None) -> None:
        super().__init__(list(KEY_COLORS), value, 26, len(KEY_COLORS), parent)
        self.setAccessibleName("Colour")

    def paintEvent(self, _event: QPaintEvent) -> None:  # noqa: N802
        pal = theme.palette()
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        for i, name in enumerate(self._values):
            r = self.cell_rect(i)
            c = key_color(name, pal)
            if name == self._value:
                p.setPen(Qt.PenStyle.NoPen)
                p.setBrush(theme.with_alpha(c, 0.35))
                p.drawEllipse(r)
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(c)
            inset = 5 if name == self._value else (6 if i == self._hover else 7)
            p.drawEllipse(r.adjusted(inset, inset, -inset, -inset))
        p.end()
