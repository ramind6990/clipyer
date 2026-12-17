"""Borderless full-screen window with the video and an auto-hiding HUD."""

from __future__ import annotations

from typing import TYPE_CHECKING

from PySide6.QtCore import Qt, QTimer
from PySide6.QtWidgets import (
    QHBoxLayout,
    QLabel,
    QSizePolicy,
    QVBoxLayout,
    QWidget,
)

from .constants import HUD_TIMEOUT_MS
from .timeline import Timeline
from .video_surface import VideoSurface

if TYPE_CHECKING:
    from .main_window import MainWindow


class FullscreenWindow(QWidget):
    """Borderless full-screen window: only the video plus an auto-hiding HUD."""

    def __init__(self, main: "MainWindow") -> None:
        super().__init__(None, Qt.WindowType.Window | Qt.WindowType.FramelessWindowHint)
        self._main = main
        self.setWindowTitle("ClippYer fullscreen")
        self.setStyleSheet("background-color: black;")
        self.setMouseTracking(True)

        self.video = VideoSurface(self)
        self.video.setStyleSheet("background-color: black;")

        self.hud = QWidget(self)
        self.hud.setObjectName("hud")
        self.hud.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        self.hud.setStyleSheet(
            "#hud { background-color: rgba(18, 20, 26, 232); border-radius: 12px; }"
        )
        hud_layout = QVBoxLayout(self.hud)
        hud_layout.setContentsMargins(16, 12, 16, 12)
        hud_layout.setSpacing(6)

        self.timeline = Timeline(self.hud)
        self.timeline.seekRequested.connect(main._fs_timeline_seek)
        hud_layout.addWidget(self.timeline)

        row = QHBoxLayout()
        row.setSpacing(14)
        self.time_label = QLabel("00:00 / 00:00")
        self.time_label.setFont(main._mono)
        self.time_label.setStyleSheet("color: #ffffff;")
        self.status_label = QLabel("")
        self.status_label.setStyleSheet("color: #c9d1dc;")
        self.status_label.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        self.status_label.setMinimumWidth(0)
        self.hint_label = QLabel("Space play \u00b7 M mark \u00b7 I/O start/end \u00b7 \u2190/\u2192 seek \u00b7 F/Esc exit")
        self.hint_label.setStyleSheet("color: #8b96a5;")
        row.addWidget(self.time_label)
        row.addWidget(self.status_label, 1)
        row.addWidget(self.hint_label)
        hud_layout.addLayout(row)
        self.hud.hide()

        self._hide_timer = QTimer(self)
        self._hide_timer.setSingleShot(True)
        self._hide_timer.setInterval(HUD_TIMEOUT_MS)
        self._hide_timer.timeout.connect(self.hide_hud)

    def resizeEvent(self, event) -> None:  # noqa: N802
        width, height = self.width(), self.height()
        self.video.setGeometry(0, 0, width, height)
        hud_width = max(360, min(width - 80, 1200))
        self.hud.setFixedWidth(hud_width)
        self.hud.adjustSize()
        self.hud.move((width - hud_width) // 2, max(0, height - self.hud.height() - 40))
        super().resizeEvent(event)

    def reveal_hud(self) -> None:
        self.unsetCursor()
        self.hud.show()
        self.hud.raise_()
        self._hide_timer.start()

    def hide_hud(self) -> None:
        self._hide_timer.stop()
        self.hud.hide()
        self.setCursor(Qt.CursorShape.BlankCursor)

    def stop_hud(self) -> None:
        self._hide_timer.stop()
        self.hud.hide()
        self.unsetCursor()

    def closeEvent(self, event) -> None:  # noqa: N802
        # Alt+F4 etc. leaves fullscreen instead of closing the app.
        self._main.exit_fullscreen()
        event.ignore()
