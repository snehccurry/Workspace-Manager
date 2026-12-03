"""Render Workspace Manager's app icon into ``wsm/assets``.

The mark is the "logo" glyph of ``wsm/ui/icons.py`` (three stacked desktop cards, read straight
from its SVG markup) drawn as an app icon: sky-blue cards, the front one solid and lit from above,
the two behind it fading back, on a dark, slightly blue rounded square with a soft glow and a
hairline rim. Every size is painted natively with QPainter rather than scaled down from the
largest one; the small sizes drop the glow, the rim and the back card so the mark stays crisp in a
16 px title bar as well as on a 256 px desktop::

    python tools/make_assets.py                 # icon.png (512) and icon.ico (16-256)
    python tools/make_assets.py --out DIR       # write somewhere else
    python tools/make_assets.py --preview a.png # also a contact sheet of every size (for review)

Output is deterministic; re-run after changing the logo or the sky accent.
"""

from __future__ import annotations

import argparse
import os
import re
import struct
import sys
from collections.abc import Sequence
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
DEFAULT_OUT = REPO_ROOT / "wsm" / "assets"

PNG_SIZE = 512
ICO_SIZES: tuple[int, ...] = (16, 20, 24, 32, 40, 48, 64, 128, 256)

# Background: the dark theme's page colour, lifted towards sky blue at the top.
BG_TOP = "#1D3346"
BG_BOTTOM = "#0D1014"
# Cards: the sky accent, lighter at the top.
CARD_TOP = "#8FDCFA"
CARD_BOTTOM = "#1E9BD7"


def _prepare_environment() -> None:
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    if str(REPO_ROOT) not in sys.path:
        sys.path.insert(0, str(REPO_ROOT))


# =========================================================================== the logo


def logo_cards() -> list[tuple[float, float, float, float, float, float]]:
    """``(x, y, w, h, rx, opacity)`` of each card of the "logo" icon on its 24x24 grid, back to front."""
    from wsm.ui import icons

    cards = []
    for match in re.findall(r"<rect\b[^>]*>", icons.svg("logo")):
        attrs = {k: float(v) for k, v in re.findall(r'\b(x|y|width|height|rx|opacity)="([\d.]+)"', match)}
        if not {"x", "y", "width", "height", "rx"} <= set(attrs):
            raise SystemExit(f"Unexpected 'logo' icon markup: {match!r}")
        cards.append((attrs["x"], attrs["y"], attrs["width"], attrs["height"], attrs["rx"], attrs.get("opacity", 1.0)))
    if len(cards) != 3:
        raise SystemExit(f"Expected three cards in the 'logo' icon, found {len(cards)}")
    return cards


def render_icon(size: int) -> object:
    """The app icon at *size* x *size* px (a premultiplied ARGB32 ``QImage``)."""
    from PySide6.QtCore import QRectF, Qt
    from PySide6.QtGui import QBrush, QColor, QImage, QLinearGradient, QPainter, QPainterPath, QPen, QRadialGradient

    cards = logo_cards()
    s = float(size)
    image = QImage(size, size, QImage.Format.Format_ARGB32_Premultiplied)
    image.fill(Qt.GlobalColor.transparent)
    p = QPainter(image)
    p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
    small = size <= 24

    margin = 0.0 if size < 32 else s / 32.0
    tile = QRectF(margin, margin, s - 2 * margin, s - 2 * margin)
    t = tile.width()
    radius = t * (0.2 if small else 0.225)
    shape = QPainterPath()
    shape.addRoundedRect(tile, radius, radius)
    bg = QLinearGradient(tile.topLeft(), tile.bottomLeft())
    bg.setColorAt(0.0, QColor(BG_TOP))
    bg.setColorAt(1.0, QColor(BG_BOTTOM))
    p.fillPath(shape, QBrush(bg))

    if not small:
        glow = QRadialGradient(tile.center(), t * 0.5)
        inner = QColor(CARD_BOTTOM)
        inner.setAlphaF(0.28)
        outer = QColor(CARD_BOTTOM)
        outer.setAlphaF(0.0)
        glow.setColorAt(0.0, inner)
        glow.setColorAt(1.0, outer)
        p.save()
        p.setClipPath(shape)
        p.fillRect(tile, QBrush(glow))
        p.restore()
        rim_w = max(1.0, s / 256.0)
        rim = QLinearGradient(tile.topLeft(), tile.bottomLeft())
        top = QColor("#FFFFFF")
        top.setAlphaF(0.16)
        bottom = QColor("#FFFFFF")
        bottom.setAlphaF(0.04)
        rim.setColorAt(0.0, top)
        rim.setColorAt(1.0, bottom)
        p.setPen(QPen(QBrush(rim), rim_w))
        p.setBrush(Qt.BrushStyle.NoBrush)
        half = rim_w / 2.0
        p.drawRoundedRect(tile.adjusted(half, half, -half, -half), radius - half, radius - half)

    # The cards: map the logo's 24x24 grid onto the middle of the tile (bigger when small).
    xs = [c[0] for c in cards] + [c[0] + c[2] for c in cards]
    ys = [c[1] for c in cards] + [c[1] + c[3] for c in cards]
    gx0, gx1, gy0, gy1 = min(xs), max(xs), min(ys), max(ys)
    span = max(gx1 - gx0, gy1 - gy0)
    fill = 0.74 if small else 0.62
    scale = t * fill / span
    ox = tile.center().x() - (gx0 + gx1) / 2 * scale
    oy = tile.center().y() - (gy0 + gy1) / 2 * scale
    drawn = cards[1:] if small else cards
    for i, (x, y, w, h, rx, opacity) in enumerate(drawn):
        rect = QRectF(ox + x * scale, oy + y * scale, w * scale, h * scale)
        front = i == len(drawn) - 1
        grad = QLinearGradient(rect.topLeft(), rect.bottomLeft())
        grad.setColorAt(0.0, QColor(CARD_TOP))
        grad.setColorAt(1.0, QColor(CARD_BOTTOM))
        p.save()
        if not front:
            p.setOpacity(max(opacity, 0.5 if small else opacity))
        path = QPainterPath()
        path.addRoundedRect(rect, rx * scale, rx * scale)
        if not front:
            # Cut away what the next card covers so the stack reads as separate sheets.
            nx, ny, nw, nh, nrx, _o = drawn[i + 1]
            nxt = QPainterPath()
            gap = max(1.0, scale * 0.9)
            nxt.addRoundedRect(
                QRectF(ox + nx * scale - gap, oy + ny * scale - gap, nw * scale + 2 * gap, nh * scale + 2 * gap),
                nrx * scale + gap,
                nrx * scale + gap,
            )
            path = path.subtracted(nxt)
        p.fillPath(path, QBrush(grad))
        p.restore()
    p.end()
    return image


# =========================================================================== containers


def png_bytes(image: object) -> bytes:
    """*image* encoded as PNG by Qt."""
    from PySide6.QtCore import QBuffer, QByteArray, QIODevice

    data = QByteArray()
    buf = QBuffer(data)
    buf.open(QIODevice.OpenModeFlag.WriteOnly)
    if not image.save(buf, "PNG"):  # type: ignore[attr-defined]
        raise SystemExit("Qt could not encode a PNG")
    buf.close()
    return bytes(data.data())


def dib_bytes(image: object) -> bytes:
    """*image* as an ICO frame: BITMAPINFOHEADER, 32-bit BGRA rows bottom-up, then the AND mask."""
    from PySide6.QtGui import QImage

    img = image.convertToFormat(QImage.Format.Format_RGBA8888)  # type: ignore[attr-defined]
    w, h = img.width(), img.height()
    raw = bytes(img.constBits())[: img.sizeInBytes()]
    stride = img.bytesPerLine()
    rows = [bytearray(raw[y * stride : y * stride + w * 4]) for y in range(h)]
    for row in rows:  # RGBA → BGRA
        row[0::4], row[2::4] = row[2::4], row[0::4]
    pixels = b"".join(bytes(row) for row in reversed(rows))
    mask_stride = ((w + 31) // 32) * 4
    mask = bytearray()
    for row in reversed(rows):
        bits = bytearray(mask_stride)
        for x in range(w):
            if row[x * 4 + 3] == 0:  # fully transparent → set in the AND mask
                bits[x // 8] |= 0x80 >> (x % 8)
        mask += bits
    header = struct.pack("<IiiHHIIiiII", 40, w, h * 2, 1, 32, 0, len(pixels) + len(mask), 0, 0, 0, 0)
    return header + pixels + bytes(mask)


def ico_bytes(images: Sequence[object]) -> bytes:
    """A multi-size .ico: DIB frames below 256 px (most compatible), PNG at 256 px."""
    frames = []
    for image in images:
        size = image.width()  # type: ignore[attr-defined]
        frames.append((size, png_bytes(image) if size >= 256 else dib_bytes(image)))
    out = bytearray(struct.pack("<HHH", 0, 1, len(frames)))
    offset = 6 + 16 * len(frames)
    for size, data in frames:
        dim = 0 if size >= 256 else size
        out += struct.pack("<BBBBHHII", dim, dim, 0, 0, 1, 32, len(data), offset)
        offset += len(data)
    for _size, data in frames:
        out += data
    return bytes(out)


def _check_readable(path: Path, expected: int) -> None:
    """Read *path* back with Qt and insist on *expected* frames."""
    from PySide6.QtGui import QImageReader

    reader = QImageReader(str(path))
    count = reader.imageCount()
    if count != expected:
        raise SystemExit(f"{path.name}: Qt reads {count} frames, expected {expected}")
    for _ in range(count):
        if reader.read().isNull():
            raise SystemExit(f"{path.name}: Qt could not decode a frame ({reader.errorString()})")
        reader.jumpToNextImage()


# =========================================================================== preview


def contact_sheet(path: Path) -> None:
    """Every ICO size at 1x and 4x (nearest neighbour) on a dark and a light strip."""
    from PySide6.QtCore import QPointF, QRectF
    from PySide6.QtGui import QColor, QImage, QPainter

    zoom = 4
    gap = 16
    width = gap + sum(s * zoom + gap for s in ICO_SIZES[:6]) + PNG_SIZE // 2 + gap
    strip = gap + max(ICO_SIZES[5] * zoom, PNG_SIZE // 2) + gap + ICO_SIZES[-1] + gap
    sheet = QImage(width, strip * 2, QImage.Format.Format_ARGB32_Premultiplied)
    p = QPainter(sheet)
    for band, colour in enumerate(("#202225", "#F3F3F3")):
        top = band * strip
        p.fillRect(QRectF(0, top, width, strip), QColor(colour))
        x = float(gap)
        for size in ICO_SIZES[:6]:
            p.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform, False)
            p.drawImage(QRectF(x, top + gap, size * zoom, size * zoom), render_icon(size))
            x += size * zoom + gap
        p.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform, True)
        p.drawImage(QRectF(x, top + gap, PNG_SIZE // 2, PNG_SIZE // 2), render_icon(PNG_SIZE // 2))
        x = float(gap)
        y = top + strip - gap - ICO_SIZES[-1]
        for size in ICO_SIZES:
            p.drawImage(QPointF(x, y + ICO_SIZES[-1] - size), render_icon(size))
            x += size + gap
    p.end()
    sheet.save(str(path))


# =========================================================================== CLI


def write_assets(out: Path) -> list[Path]:
    """Render and write every icon file into *out*; returns the paths written."""
    out.mkdir(parents=True, exist_ok=True)
    png = out / "icon.png"
    png.write_bytes(png_bytes(render_icon(PNG_SIZE)))
    _check_readable(png, 1)
    ico = out / "icon.ico"
    ico.write_bytes(ico_bytes([render_icon(s) for s in ICO_SIZES]))
    _check_readable(ico, len(ICO_SIZES))
    return [png, ico]


def parse_args(argv: Sequence[str]) -> argparse.Namespace:
    parser = argparse.ArgumentParser(prog="make_assets.py", description="Render Workspace Manager's app icon (PNG, ICO).")
    parser.add_argument("--out", type=Path, default=DEFAULT_OUT, help="output directory (default: wsm/assets)")
    parser.add_argument("--preview", type=Path, default=None, help="also write a contact sheet of every size to this PNG")
    return parser.parse_args(list(argv))


def main(argv: Sequence[str] | None = None) -> int:
    args = parse_args(sys.argv[1:] if argv is None else argv)
    _prepare_environment()
    from PySide6.QtGui import QGuiApplication

    _app = QGuiApplication.instance() or QGuiApplication([sys.argv[0]])  # noqa: F841
    for path in write_assets(args.out.expanduser().resolve()):
        print(f"{path} ({path.stat().st_size:,} bytes)")
    if args.preview is not None:
        contact_sheet(args.preview.expanduser().resolve())
        print(args.preview)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
