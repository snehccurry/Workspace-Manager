"""SwitchHud: a brief on-screen label ("2 · Browser") when you switch with a shortcut, the mouse
or the command line while the main window isn't in front — and the place where shortcut and macro
messages appear then ("Moved to Music", "OBS isn't running").

It sits near the bottom centre of the screen with the pointer, never takes focus, ignores the
mouse and fades away after about a second.
"""

from __future__ import annotations

from PySide6.QtCore import QPoint, QRect, QRectF, Qt, QTimer
from PySide6.QtGui import QColor, QCursor, QFontMetrics, QPainter, QPaintEvent

from wsm.ui import fonts, icons, theme
from wsm.ui.overlays.base import SHADOW, OverlayWindow, screen_at
from wsm.ui.widgets._common import fill_rounded

__all__ = ["SwitchHud", "HUD_MS", "MESSAGE_MS"]

HUD_MS = 1100
MESSAGE_MS = 2600
_TONES = {"error": "danger", "warning": "warning", "success": "success"}


class SwitchHud(OverlayWindow):
    """Shows a desktop number + name, or a one-line message with an icon."""

    radius = 14.0

    def __init__(self, pin: object = None) -> None:
        super().__init__(pin=pin, padding=0)  # type: ignore[arg-type]
        self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)
        self._number = 0
        self._text = ""
        self._kind = "desktop"
        self._timer = QTimer(self)
        self._timer.setSingleShot(True)
        self._timer.timeout.connect(self.dismiss)

    def text(self) -> str:
        """What is shown."""
        return f"{self._number} · {self._text}" if self._kind == "desktop" else self._text

    def show_desktop(self, number: int, name: str) -> None:
        """Flash "number · name"."""
        self._kind, self._number, self._text = "desktop", number, name
        self._show(HUD_MS)

    def show_message(self, text: str, kind: str = "info") -> None:
        """Flash a message ("info" | "success" | "warning" | "error")."""
        self._kind, self._number, self._text = kind, 0, text
        self._show(MESSAGE_MS)

    def _show(self, ms: int) -> None:
        self._resize_to_fit()
        cursor = QCursor.pos()
        screen = screen_at(cursor)
        area = screen.availableGeometry() if screen is not None else QRect(0, 0, 1920, 1080)
        card = self.card_size()
        self.move_card_to(QPoint(area.center().x() - card.width() // 2, area.bottom() - card.height() - 72))
        self.update()
        self.present()
        self._timer.start(ms)

    def _resize_to_fit(self) -> None:
        if self._kind == "desktop":
            w = 56 + 14 + QFontMetrics(fonts.font(20, 600)).horizontalAdvance(self._text) + 28
            h = 80
        else:
            w = 18 + 20 + 12 + min(520, QFontMetrics(fonts.font(14, 500)).horizontalAdvance(self._text)) + 22
            h = 52
        self.setFixedSize(w + 2 * SHADOW, h + 2 * SHADOW)

    def paintEvent(self, _event: QPaintEvent) -> None:  # noqa: N802
        pal = theme.palette()
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        self.paint_card(p)
        card = self.card_rect()
        if self._kind == "desktop":
            tile = QRectF(card.left() + 14, card.center().y() - 26, 52, 52)
            fill_rounded(p, tile, 12.0, pal.accent)
            p.setFont(fonts.font(24, 700, tabular=True))
            p.setPen(QColor(pal.accent_text))
            p.drawText(tile, int(Qt.AlignmentFlag.AlignCenter), str(self._number))
            p.setFont(fonts.font(20, 600))
            p.setPen(QColor(pal.text))
            rect = QRectF(tile.right() + 14, card.top(), card.right() - tile.right() - 28, card.height())
            text = QFontMetrics(p.font()).elidedText(self._text, Qt.TextElideMode.ElideRight, int(rect.width()))
            p.drawText(rect, int(Qt.AlignmentFlag.AlignVCenter), text)
        else:
            tone = _TONES.get(self._kind)
            color = QColor(getattr(pal, tone)) if tone else QColor(pal.accent)
            icon = {"error": "alert", "warning": "alert", "success": "check_circle"}.get(self._kind, "info")
            pm = icons.pixmap(icon, 20, color, self.devicePixelRatioF())
            p.drawPixmap(int(card.left() + 18), int(card.center().y() - 10), pm)
            p.setFont(fonts.font(14, 500))
            p.setPen(QColor(pal.text))
            rect = QRectF(card.left() + 50, card.top(), card.width() - 50 - 18, card.height())
            text = QFontMetrics(p.font()).elidedText(self._text, Qt.TextElideMode.ElideRight, int(rect.width()))
            p.drawText(rect, int(Qt.AlignmentFlag.AlignVCenter), text)
        p.end()
