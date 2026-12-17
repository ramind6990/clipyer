"""Seek bar widget that also draws marked segments and a pending start."""

from __future__ import annotations

from PySide6.QtCore import QPointF, QRectF, Qt, Signal
from PySide6.QtGui import QColor, QPainter, QPen
from PySide6.QtWidgets import QWidget


class Timeline(QWidget):
    """A slim seek bar that also draws marked segments and a pending start."""

    seekRequested = Signal(int)  # milliseconds

    MARGIN = 10.0
    TRACK_H = 10.0

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setMinimumHeight(64)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self._duration = 0
        self._position = 0
        self._segments: list[tuple[int, int]] = []
        self._selected = -1
        self._pending_start: int | None = None

    def set_duration(self, ms: int) -> None:
        self._duration = max(0, int(ms))
        self.update()

    def set_position(self, ms: int) -> None:
        self._position = max(0, int(ms))
        self.update()

    def set_segments(self, segments: list[tuple[int, int]], selected: int) -> None:
        self._segments = list(segments)
        self._selected = selected
        self.update()

    def set_pending(self, start_ms: int | None) -> None:
        self._pending_start = start_ms
        self.update()

    def _x_for(self, ms: float) -> float:
        usable = max(1.0, self.width() - 2 * self.MARGIN)
        if self._duration <= 0:
            return self.MARGIN
        clamped = min(max(ms, 0.0), float(self._duration))
        return self.MARGIN + usable * clamped / self._duration

    def _ms_for(self, x: float) -> int:
        usable = max(1.0, self.width() - 2 * self.MARGIN)
        if self._duration <= 0:
            return 0
        ratio = min(max((x - self.MARGIN) / usable, 0.0), 1.0)
        return int(round(ratio * self._duration))

    def mousePressEvent(self, event) -> None:
        if event.button() == Qt.MouseButton.LeftButton and self.isEnabled():
            self.seekRequested.emit(self._ms_for(event.position().x()))
            event.accept()
            return
        super().mousePressEvent(event)

    def mouseMoveEvent(self, event) -> None:
        if event.buttons() & Qt.MouseButton.LeftButton and self.isEnabled():
            self.seekRequested.emit(self._ms_for(event.position().x()))
            event.accept()
            return
        super().mouseMoveEvent(event)

    def paintEvent(self, event) -> None:
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        width, height = float(self.width()), float(self.height())
        radius = 8.0

        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(QColor("#1d2026"))
        painter.drawRoundedRect(QRectF(0, 0, width, height), radius, radius)

        cy = height / 2.0
        half = self.TRACK_H / 2.0
        track = QRectF(self.MARGIN, cy - half, max(1.0, width - 2 * self.MARGIN), self.TRACK_H)
        painter.setBrush(QColor("#3a4049"))
        painter.drawRoundedRect(track, half, half)

        if self._duration <= 0:
            painter.end()
            return

        for index, (start, end) in enumerate(self._segments):
            x1 = self._x_for(start)
            x2 = max(self._x_for(end), x1 + 3.0)
            rect = QRectF(x1, cy - half, x2 - x1, self.TRACK_H)
            painter.setBrush(QColor("#2fa36b"))
            painter.drawRoundedRect(rect, 4, 4)
            if index == self._selected:
                pen = QPen(QColor("#e6fff1"))
                pen.setWidthF(1.6)
                painter.setPen(pen)
                painter.setBrush(Qt.BrushStyle.NoBrush)
                painter.drawRoundedRect(rect, 4, 4)
                painter.setPen(Qt.PenStyle.NoPen)

        if self._pending_start is not None:
            x1 = self._x_for(self._pending_start)
            x2 = self._x_for(max(self._pending_start, self._position))
            rect = QRectF(x1, cy - half, max(3.0, x2 - x1), self.TRACK_H)
            painter.setBrush(QColor(245, 170, 60, 170))
            painter.drawRoundedRect(rect, 4, 4)

        x = self._x_for(self._position)
        pen = QPen(QColor("#ffffff"))
        pen.setWidthF(2.0)
        painter.setPen(pen)
        painter.drawLine(QPointF(x, 9.0), QPointF(x, height - 9.0))
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(QColor("#ffffff"))
        painter.drawEllipse(QPointF(x, cy), 6.0, 6.0)
        painter.end()
