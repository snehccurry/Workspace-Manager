"""Colours and icons a macro key (or workspace) can wear, and the painter for a deck key."""

from __future__ import annotations

from PySide6.QtCore import QRectF, Qt
from PySide6.QtGui import QColor, QFontMetrics, QPainter

from wsm.ui import fonts, icons, theme
from wsm.ui.widgets._common import fill_rounded

__all__ = ["KEY_COLORS", "KEY_ICONS", "key_color", "key_label_lines", "paint_key", "paint_empty_key"]

#: name → (dark scheme, light scheme). "accent" follows the app accent.
KEY_COLORS: dict[str, tuple[str, str]] = {
    "accent": ("", ""),
    "blue": ("#5B8DEF", "#2F64CF"),
    "green": ("#3FB97F", "#1E8A57"),
    "amber": ("#E9A23B", "#B4720F"),
    "red": ("#EF6A6A", "#C93C3C"),
    "violet": ("#A27BF0", "#7048CC"),
    "pink": ("#EE6FB0", "#C43E86"),
    "teal": ("#2EC4B6", "#12867B"),
    "slate": ("#8A94A6", "#5D6778"),
}

#: Icons offered in the macro / workspace editors.
KEY_ICONS: tuple[str, ...] = (
    "bolt", "rocket", "code", "terminal", "globe", "app", "folder", "layers", "desktops", "broadcast",
    "video", "mic", "music", "camera", "gamepad", "chat", "mail", "book", "note", "calendar",
    "coffee", "home", "star", "heart", "flame", "target", "keyboard", "move", "pin", "refresh",
)


def key_color(name: str, palette: theme.Palette | None = None) -> QColor:
    """The colour for *name* in the current scheme."""
    pal = palette or theme.palette()
    pair = KEY_COLORS.get(name)
    if not pair or not pair[0]:
        return QColor(pal.accent)
    return QColor(pair[0] if pal.is_dark else pair[1])


def key_label_lines(name: str, fm: QFontMetrics, width: int) -> list[str]:
    """*name* on one line, or wrapped at a space onto two (the second elided if still too long)."""
    name = " ".join(name.split())
    if fm.horizontalAdvance(name) <= width or " " not in name:
        return [fm.elidedText(name, Qt.TextElideMode.ElideRight, width)]
    words = name.split(" ")
    first = words[0]
    i = 1
    while i < len(words) and fm.horizontalAdvance(f"{first} {words[i]}") <= width:
        first = f"{first} {words[i]}"
        i += 1
    rest = " ".join(words[i:])
    return [fm.elidedText(first, Qt.TextElideMode.ElideRight, width), fm.elidedText(rest, Qt.TextElideMode.ElideRight, width)]


def paint_key(
    p: QPainter,
    rect: QRectF,
    name: str,
    icon: str,
    color: str,
    *,
    hover: float = 0.0,
    pressed: bool = False,
    running: bool = False,
    badge: str = "",
) -> None:
    """A deck key: tinted rounded square, centred icon, label below the icon."""
    pal = theme.palette()
    c = key_color(color, pal)
    bg = theme.mix(pal.surface_alt, c, 0.20 + 0.10 * hover + (0.10 if pressed else 0.0))
    border = theme.with_alpha(c, 0.55 + 0.35 * hover) if running or hover else QColor(pal.border)
    fill_rounded(p, rect, 14.0, bg, border, 2.0 if running else 1.0)
    glyph = 30 if rect.height() >= 84 else 24
    f = fonts.font(12, 600)
    fm = QFontMetrics(f)
    lines = key_label_lines(name, fm, int(rect.width() - 14))
    line_h = fm.height()
    label_h = line_h * len(lines)
    total = glyph + 8 + label_h
    top = rect.center().y() - total / 2
    pm = icons.pixmap(icon if icons.has(icon) else "bolt", glyph, c, p.device().devicePixelRatioF() if p.device() else 1.0)
    p.drawPixmap(int(rect.center().x() - glyph / 2), int(top), pm)
    p.setFont(f)
    p.setPen(QColor(pal.text))
    y = top + glyph + 8
    for line in lines:
        p.drawText(QRectF(rect.left() + 7, y, rect.width() - 14, line_h), int(Qt.AlignmentFlag.AlignCenter), line)
        y += line_h
    if badge:
        bf = fonts.font(10, 700, tabular=True)
        p.setFont(bf)
        bw = QFontMetrics(bf).horizontalAdvance(badge) + 10
        br = QRectF(rect.right() - bw - 6, rect.top() + 6, bw, 16)
        fill_rounded(p, br, 8.0, theme.with_alpha(pal.bg, 0.6))
        p.setPen(QColor(pal.text_muted))
        p.drawText(br, int(Qt.AlignmentFlag.AlignCenter), badge)


def paint_empty_key(p: QPainter, rect: QRectF, *, hover: float = 0.0, plus: bool = False) -> None:
    """An empty slot: dashed outline (and a + on hover when it can be filled)."""
    pal = theme.palette()
    pen_color = theme.mix(pal.border, pal.border_strong, hover)
    from PySide6.QtGui import QPen

    pen = QPen(pen_color, 1.2, Qt.PenStyle.DashLine)
    pen.setDashPattern([4.0, 4.0])
    p.setPen(pen)
    p.setBrush(theme.with_alpha(pal.hover, hover * 0.6) if hover else Qt.BrushStyle.NoBrush)
    p.drawRoundedRect(rect.adjusted(0.6, 0.6, -0.6, -0.6), 14.0, 14.0)
    if plus and hover > 0.01:
        pm = icons.pixmap("plus", 20, theme.with_alpha(pal.text_muted, hover), p.device().devicePixelRatioF() if p.device() else 1.0)
        p.drawPixmap(int(rect.center().x() - 10), int(rect.center().y() - 10), pm)
