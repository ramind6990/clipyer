"""Playback, seeking and player-signal handling for MainWindow."""

from __future__ import annotations

from PySide6.QtMultimedia import QAudioOutput, QMediaPlayer
from PySide6.QtWidgets import QListWidgetItem, QStyle


class PlaybackMixin:
    def _build_player(self) -> None:
        self.audio = QAudioOutput(self)
        self.audio.setVolume(1.0)
        self.player = QMediaPlayer(self)
        self.player.setAudioOutput(self.audio)
        self.player.setVideoOutput(self.video)
        self.player.durationChanged.connect(self._on_duration)
        self.player.positionChanged.connect(self._on_position)
        self.player.playbackStateChanged.connect(self._on_state)
        self.player.errorOccurred.connect(self._on_player_error)

    def _on_duration(self, ms: int) -> None:
        if ms > 0:
            self.duration_ms = int(ms)
            self.timeline.set_duration(self.duration_ms)
            self._update_time_label()
            self._sync_fs_hud()

    def _on_position(self, ms: int) -> None:
        if self.preview_end is not None and ms >= self.preview_end:
            self.preview_end = None
            self.player.pause()
        self.timeline.set_position(ms)
        self._update_time_label(ms)
        self._sync_fs_hud(ms)

    def _on_state(self, state) -> None:
        playing = state == QMediaPlayer.PlaybackState.PlayingState
        self.play_btn.setText("Pause" if playing else "Play")
        icon = QStyle.StandardPixmap.SP_MediaPause if playing else QStyle.StandardPixmap.SP_MediaPlay
        self.play_btn.setIcon(self.style().standardIcon(icon))

    def toggle_play(self) -> None:
        if self.source is None or self._locked():
            return
        if self.player.playbackState() == QMediaPlayer.PlaybackState.PlayingState:
            self.player.pause()
            return
        self.preview_end = None
        if self.duration_ms > 0 and self.player.position() >= self.duration_ms - 30:
            self.seek_to(0)
        self.player.play()

    def seek_to(self, ms: float) -> None:
        if self.source is None:
            return
        ms = int(max(0, min(round(ms), self.duration_ms))) if self.duration_ms > 0 else max(0, int(round(ms)))
        self.player.setPosition(ms)
        self.timeline.set_position(ms)
        self._update_time_label(ms)
        self._sync_fs_hud(ms)

    def _timeline_seek(self, ms: int) -> None:
        if self.source is None or self._locked():
            return
        self.preview_end = None
        self.seek_to(ms)

    def _seek_by(self, delta_ms: int) -> None:
        if self.source is None or self._locked():
            return
        self.preview_end = None
        self.seek_to(self.player.position() + delta_ms)

    def _step_frame(self, direction: int) -> None:
        if self.source is None or self._locked():
            return
        self.player.pause()
        self.preview_end = None
        fps = self.info.fps if self.info and self.info.fps else 30.0
        step = 1000.0 / fps
        current = self.player.position()
        frame = round(current / step) + direction
        self.seek_to(frame * step)

    def _preview_item(self, item: QListWidgetItem) -> None:
        if self.source is None or self._locked():
            return
        row = self.list.row(item)
        if not 0 <= row < len(self.segments):
            return
        start, end = self.segments[row]
        self.preview_end = end
        self.player.setPosition(start)
        self.player.play()
        self._notify(f"Previewing part {row + 1} \u2014 stops at its end", 5000)
