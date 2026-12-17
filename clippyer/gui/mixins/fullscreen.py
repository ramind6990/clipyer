"""Fullscreen mode and HUD synchronization for MainWindow."""

from __future__ import annotations

from PySide6.QtWidgets import QWidget

from ..fullscreen_window import FullscreenWindow
from ..utils import fmt_ms


class FullscreenMixin:
    def _msg_parent(self) -> QWidget:
        if self.fullscreen and self.fs_window is not None:
            return self.fs_window
        return self

    def _sync_fs_hud(self, pos_ms: int | None = None) -> None:
        fs = self.fs_window
        if fs is None:
            return
        pos = self.player.position() if pos_ms is None else pos_ms
        fs.timeline.set_duration(self.duration_ms)
        fs.timeline.set_position(pos)
        fs.timeline.set_segments(self.segments, self._selected_index())
        fs.timeline.set_pending(self.pending_start)
        fs.time_label.setText(f"{fmt_ms(pos)} / {fmt_ms(self.duration_ms)}")
        fs.status_label.setText(self._status_text)

    def _reveal_fs_hud(self) -> None:
        if not self.fullscreen or self.fs_window is None:
            return
        self._sync_fs_hud()
        self.fs_window.reveal_hud()

    def toggle_fullscreen(self) -> None:
        if self.fullscreen:
            self.exit_fullscreen()
        else:
            self.enter_fullscreen()

    def enter_fullscreen(self) -> None:
        if self.fullscreen or self.source is None or self._locked():
            return
        if self.fs_window is None:
            self.fs_window = FullscreenWindow(self)
            self.fs_window.setWindowIcon(self.windowIcon())
        self.fullscreen = True
        self.fs_window.setGeometry(self.screen().geometry())
        self.player.setVideoOutput(self.fs_window.video.sink)
        self.fs_window.showFullScreen()
        self.fs_window.raise_()
        self.fs_window.activateWindow()
        self._sync_fs_hud()
        self.fs_window.reveal_hud()

    def exit_fullscreen(self) -> None:
        if not self.fullscreen:
            return
        self.fullscreen = False
        self.player.setVideoOutput(self.video)
        if self.fs_window is not None:
            self.fs_window.stop_hud()
            self.fs_window.video.clear()
            self.fs_window.hide()
        self.raise_()
        self.activateWindow()

    def _fs_timeline_seek(self, ms: int) -> None:
        if self.source is None or self._locked():
            return
        self.preview_end = None
        self.seek_to(ms)
        self._reveal_fs_hud()
