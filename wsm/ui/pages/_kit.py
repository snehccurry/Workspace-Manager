"""Small pieces shared by the pages: the number tile, a one-field sheet, lazy refresh."""

from __future__ import annotations

import logging
from collections.abc import Callable

from PySide6.QtCore import QRectF, QSize, Qt
from PySide6.QtGui import QColor, QPainter, QPaintEvent
from PySide6.QtWidgets import QSizePolicy, QWidget

from wsm.ui import fonts, icons, theme
from wsm.ui.macro_style import key_color
from wsm.ui.widgets._common import fill_rounded
from wsm.ui.widgets.buttons import Button
from wsm.ui.widgets.inputs import TextField
from wsm.ui.widgets.labels import Caption
from wsm.ui.widgets.sheet import SheetContent

__all__ = ["NumberTile", "IconTile", "TextSheet", "LazyRefresh"]

log = logging.getLogger(__name__)


class NumberTile(QWidget):
    """A desktop number in a rounded tile (accent when ``active``)."""

    def __init__(self, number: int, active: bool = False, parent: QWidget | None = None, *, size: int = 32) -> None:
        super().__init__(parent)
        self._number = number
        self._active = active
        self.setFixedSize(size, size)
        self.setSizePolicy(QSizePolicy.Policy.Fixed, QSizePolicy.Policy.Fixed)

    def set_active(self, active: bool) -> None:
        """Accent or neutral."""
        self._active = active
        self.update()

    def paintEvent(self, _event: QPaintEvent) -> None:  # noqa: N802
        pal = theme.palette()
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        r = QRectF(self.rect())
        fill_rounded(p, r, r.height() * 0.28, pal.accent if self._active else pal.surface_alt, None if self._active else pal.border)
        p.setFont(fonts.font(max(11, int(r.height() * 0.42)), 700, tabular=True))
        p.setPen(QColor(pal.accent_text if self._active else pal.text_muted))
        p.drawText(r, int(Qt.AlignmentFlag.AlignCenter), str(self._number))
        p.end()


class IconTile(QWidget):
    """A coloured icon in a tinted rounded square (macro / workspace lists)."""

    def __init__(self, icon: str, color: str = "accent", parent: QWidget | None = None, *, size: int = 36) -> None:
        super().__init__(parent)
        self._icon = icon
        self._color = color
        self.setFixedSize(size, size)

    def set_icon(self, icon: str, color: str | None = None) -> None:
        """Change the glyph (and colour)."""
        self._icon = icon
        if color is not None:
            self._color = color
        self.update()

    def sizeHint(self) -> QSize:  # noqa: N802
        return self.size()

    def paintEvent(self, _event: QPaintEvent) -> None:  # noqa: N802
        pal = theme.palette()
        c = key_color(self._color, pal)
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        r = QRectF(self.rect())
        fill_rounded(p, r, r.height() * 0.28, theme.with_alpha(c, 0.18))
        g = int(r.height() * 0.55)
        p.drawPixmap(int(r.center().x() - g / 2), int(r.center().y() - g / 2), icons.pixmap(self._icon if icons.has(self._icon) else "bolt", g, c, self.devicePixelRatioF()))
        p.end()


class TextSheet(SheetContent):
    """Title, optional hint, one text field and Cancel / OK. ``on_accept(text)`` returns an error
    message to show (and stay open) or None to close."""

    sheet_width = 420

    def __init__(
        self,
        title: str,
        text: str = "",
        *,
        placeholder: str = "",
        hint: str = "",
        ok_text: str = "Save",
        on_accept: Callable[[str], str | None],
        allow_empty: bool = True,
        max_length: int = 80,
    ) -> None:
        super().__init__()
        self._on_accept = on_accept
        self._allow_empty = allow_empty
        self.set_title(title)
        if hint:
            self.body.addWidget(Caption(hint, self))
        self.field = TextField(placeholder, parent=self, text=text)
        self.field.set_max_length(max_length)
        self.field.returnPressed.connect(self._accept)
        self.field.textChanged.connect(self._sync)
        self.body.addWidget(self.field)
        cancel = Button("Cancel", "ghost", parent=self)
        cancel.clicked.connect(self.close_sheet)
        self.ok = Button(ok_text, "primary", parent=self)
        self.ok.clicked.connect(self._accept)
        self.add_footer_button(cancel)
        self.add_footer_button(self.ok, primary=True)
        self._sync()

    def initial_focus_widget(self) -> QWidget | None:
        self.field.line_edit.selectAll()
        return self.field.line_edit

    def _sync(self, *_args: object) -> None:
        self.ok.setEnabled(self._allow_empty or bool(self.field.text().strip()))

    def _accept(self) -> None:
        if not self.ok.isEnabled():
            return
        error = self._on_accept(self.field.text().strip())
        if error:
            self.field.set_error(error)
            return
        self.close_sheet()


class LazyRefresh:
    """Mixin for pages: ``mark_dirty()`` from signals, the real ``refresh()`` runs when the page
    is (or becomes) visible."""

    _dirty = True

    def mark_dirty(self, *_args: object) -> None:
        """Refresh now when visible, else on the next ``on_shown``."""
        self._dirty = True
        if self.isVisible():  # type: ignore[attr-defined]
            self._run_refresh()

    def on_shown(self) -> None:
        """Called by the main window after the page is shown."""
        if self._dirty:
            self._run_refresh()

    def _run_refresh(self) -> None:
        self._dirty = False
        try:
            self.refresh()  # type: ignore[attr-defined]
        except Exception:  # noqa: BLE001 - a refresh error must not break the window
            log.exception("%s.refresh failed", type(self).__name__)
