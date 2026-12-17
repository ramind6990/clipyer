"""Application icon: loading the PNG and building the multi-size Windows .ico."""

from __future__ import annotations

import struct
from pathlib import Path

from PySide6.QtCore import QBuffer, QIODevice, Qt
from PySide6.QtGui import QColor, QIcon, QImage, QPainter

from ..core import ClipError
from ..paths import ICON_ICO, ICON_PNG

ICON_SIZES = (16, 24, 32, 48, 64, 128, 256)


def _square_icon(image: QImage) -> QImage:
    """Pad a non-square image onto a square canvas filled with its corner color."""
    side = max(image.width(), image.height())
    if image.width() == image.height():
        return image.convertToFormat(QImage.Format.Format_ARGB32)
    corner = QColor(image.pixel(1, 1))
    corner.setAlpha(255)
    canvas = QImage(side, side, QImage.Format.Format_ARGB32)
    canvas.fill(corner)
    painter = QPainter(canvas)
    painter.drawImage((side - image.width()) // 2, (side - image.height()) // 2, image)
    painter.end()
    return canvas


def _png_bytes(image: QImage) -> bytes:
    buffer = QBuffer()
    buffer.open(QIODevice.OpenModeFlag.WriteOnly)
    if not image.save(buffer, "PNG"):
        raise ClipError("could not encode icon as PNG")
    data = bytes(buffer.data())
    buffer.close()
    return data


def build_ico(png_path: Path = ICON_PNG, ico_path: Path = ICON_ICO) -> Path:
    """Build a multi-size .ico (PNG-compressed entries) from the PNG icon."""
    image = QImage(str(png_path))
    if image.isNull():
        raise ClipError(f"could not read icon image: {png_path}")
    square = _square_icon(image)
    blobs: list[tuple[int, bytes]] = []
    for size in ICON_SIZES:
        scaled = square.scaled(
            size, size,
            Qt.AspectRatioMode.IgnoreAspectRatio,
            Qt.TransformationMode.SmoothTransformation,
        )
        blobs.append((size, _png_bytes(scaled)))

    header = struct.pack("<HHH", 0, 1, len(blobs))
    offset = 6 + 16 * len(blobs)
    entries = bytearray()
    for size, blob in blobs:
        dim = 0 if size >= 256 else size  # 0 means 256 in the ICO directory
        entries += struct.pack("<BBBBHHII", dim, dim, 0, 0, 1, 32, len(blob), offset)
        offset += len(blob)
    ico_path.write_bytes(header + bytes(entries) + b"".join(blob for _, blob in blobs))
    return ico_path


def ensure_ico() -> Path:
    """Return clipper.ico, building/refreshing it from clipper.png if needed."""
    if not ICON_PNG.is_file():
        raise ClipError(f"icon image not found: {ICON_PNG}")
    if not ICON_ICO.is_file() or ICON_ICO.stat().st_mtime < ICON_PNG.stat().st_mtime:
        build_ico()
    return ICON_ICO


def app_icon() -> QIcon:
    for candidate in (ICON_PNG, ICON_ICO):
        if candidate.is_file():
            icon = QIcon(str(candidate))
            if not icon.isNull():
                return icon
    return QIcon()
