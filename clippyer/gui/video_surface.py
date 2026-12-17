"""Qt widget that paints video frames from a QVideoSink itself."""

from __future__ import annotations

from PySide6.QtCore import Qt
from PySide6.QtGui import QColor, QImage, QPainter
from PySide6.QtMultimedia import QVideoFrame, QVideoSink
from PySide6.QtWidgets import QWidget


class VideoSurface(QWidget):
    """Paints video frames from a QVideoSink itself, as a plain Qt widget.

    Unlike QVideoWidget (which becomes a native child window on Windows and
    would cover every sibling widget), this surface lives in the same paint
    stack as the HUD, so overlays are always visible and mouse events arrive
    as normal Qt events.
    """

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setAttribute(Qt.WidgetAttribute.WA_OpaquePaintEvent, True)
        self.setMouseTracking(True)
        self.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.sink = QVideoSink(self)
        self.sink.videoFrameChanged.connect(self._on_frame)
        self._image: QImage | None = None
        self._scaled: QImage | None = None
        self._serial = 0
        self._scaled_serial = -1
        self._scaled_size = (0, 0)

    def _on_frame(self, frame: QVideoFrame) -> None:
        if not frame.isValid():
            return
        image = frame.toImage()
        if image.isNull():
            return
        self._image = image
        self._serial += 1
        self.update()

    def clear(self) -> None:
        self._image = None
        self._scaled = None
        self.update()

    def paintEvent(self, event) -> None:  # noqa: N802
        painter = QPainter(self)
        painter.fillRect(self.rect(), QColor("black"))
        image = self._image
        if image is not None and not image.isNull():
            width, height = self.width(), self.height()
            scale = min(width / image.width(), height / image.height())
            target_w = max(1, round(image.width() * scale))
            target_h = max(1, round(image.height() * scale))
            if (
                self._scaled is None
                or self._scaled_serial != self._serial
                or self._scaled_size != (width, height)
            ):
                self._scaled = image.scaled(
                    target_w, target_h,
                    Qt.AspectRatioMode.IgnoreAspectRatio,
                    Qt.TransformationMode.SmoothTransformation,
                )
                self._scaled_serial = self._serial
                self._scaled_size = (width, height)
            painter.drawImage((width - target_w) // 2, (height - target_h) // 2, self._scaled)
        painter.end()
