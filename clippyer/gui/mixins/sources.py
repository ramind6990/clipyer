"""Opening videos, player errors and preview-proxy fallback for MainWindow."""

from __future__ import annotations

import tempfile
from pathlib import Path

from PySide6.QtCore import QUrl
from PySide6.QtMultimedia import QMediaPlayer
from PySide6.QtWidgets import QFileDialog, QMessageBox

from ...core import ClipError, format_time, probe, require_tool
from ..workers import ProxyWorker


class SourceMixin:
    def _choose_video(self) -> None:
        if self.source is not None and self._locked():
            return
        start_dir = str(self.source.parent) if self.source else ""
        path, _ = QFileDialog.getOpenFileName(
            self, "Open video", start_dir,
            "Video files (*.mp4 *.m4v *.mkv *.mov *.avi *.webm *.wmv *.mpg *.mpeg *.ts);;All files (*)",
        )
        if path:
            self.open_video(Path(path))

    def open_video(self, path: Path) -> None:
        if self._locked():
            return
        path = path.resolve()
        if not path.is_file():
            QMessageBox.warning(self, "ClippYer", f"File not found:\n{path}")
            return
        if self.segments or self.pending_start is not None:
            answer = QMessageBox.question(
                self, "ClippYer", "Discard the marked segments and open another video?"
            )
            if answer != QMessageBox.StandardButton.Yes:
                return
        try:
            ffmpeg = require_tool("ffmpeg")
            ffprobe = require_tool("ffprobe")
            info = probe(ffprobe, path)
        except ClipError as exc:
            QMessageBox.warning(self, "ClippYer", str(exc))
            return

        self.ffmpeg, self.ffprobe, self.info = ffmpeg, ffprobe, info
        self.source = path
        self.segments = []
        self.pending_start = None
        self.preview_end = None
        self.duration_ms = round(info.duration * 1000)
        self.using_proxy = False
        self.proxy_prompted = False
        self.last_output = None

        self.player.stop()
        self.player.setSource(QUrl.fromLocalFile(str(path)))

        self.setWindowTitle(f"ClippYer \u2014 {path.name}")
        self.source_label.setText(path.name)
        self.source_label.setToolTip(str(path))
        fps_text = f"{info.fps:g} fps \u00b7 " if info.fps else ""
        self.info_label.setText(
            f"{info.width}x{info.height} \u00b7 {fps_text}{format_time(info.duration)}"
            f" \u00b7 {'audio' if info.has_audio else 'no audio'}"
        )
        self.output_edit.setText(str(path.with_name(path.stem + "_clipped.mp4")))

        self.timeline.set_duration(self.duration_ms)
        self.timeline.set_position(0)
        self.timeline.set_pending(None)
        self._refresh_segments(select=-1)
        self.progress.setVisible(False)
        self.result_label.setVisible(False)
        self.open_out_btn.setVisible(False)
        self.open_dir_btn.setVisible(False)
        self._update_time_label(0)
        self._update_controls()
        self._notify(f"Loaded {path.name}", 4000)

    def _on_player_error(self, error, error_string: str) -> None:
        if error == QMediaPlayer.Error.NoError or self.source is None:
            return
        self._notify(f"Preview error: {error_string}", 8000)
        if self.using_proxy or self.proxy_prompted:
            return
        self.proxy_prompted = True
        answer = QMessageBox.question(
            self._msg_parent(), "Preview unavailable",
            f"Qt cannot preview '{self.source.name}' directly:\n{error_string}\n\n"
            "Build a temporary low-resolution preview so you can still mark segments?\n"
            "(Cutting and the final output always use the original file.)",
        )
        if answer == QMessageBox.StandardButton.Yes:
            self._build_proxy()

    def _build_proxy(self) -> None:
        if self.source is None or self.ffmpeg is None:
            return
        self.player.stop()
        self.player.setSource(QUrl())
        if self.proxy_dir is None:
            self.proxy_dir = Path(tempfile.mkdtemp(prefix="clipper_proxy_"))
        self._proxy_count += 1
        dest = self.proxy_dir / f"preview_{self._proxy_count}.mp4"
        worker = ProxyWorker(self.ffmpeg, self.source, dest)
        worker.succeeded.connect(self._on_proxy_succeeded)
        worker.failed.connect(self._on_proxy_failed)
        worker.finished.connect(self._on_proxy_finished)
        self.proxy_worker = worker
        self._update_controls()
        self._notify("Building preview proxy\u2026")
        worker.start()

    def _on_proxy_succeeded(self, dest: str) -> None:
        self.using_proxy = True
        self.player.setSource(QUrl.fromLocalFile(dest))
        self.player.setPosition(0)
        self._notify(
            "Preview ready (low-resolution proxy \u2014 cuts still use the original)", 6000
        )

    def _on_proxy_failed(self, message: str) -> None:
        QMessageBox.warning(self._msg_parent(), "Preview unavailable", "Could not build a preview:\n\n" + message)

    def _on_proxy_finished(self) -> None:
        worker = self.proxy_worker
        self.proxy_worker = None
        if worker is not None:
            worker.wait()
            worker.deleteLater()
        self._update_controls()
