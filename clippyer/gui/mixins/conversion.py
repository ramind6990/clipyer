"""Conversion flow and output handling for MainWindow."""

from __future__ import annotations

import subprocess
import sys
from pathlib import Path

from PySide6.QtCore import QUrl
from PySide6.QtGui import QDesktopServices
from PySide6.QtWidgets import QFileDialog, QMessageBox

from ...core import format_time
from ..workers import ConvertWorker


class ConversionMixin:
    def _choose_output(self) -> None:
        if self.source is None or self._locked():
            return
        current = self.output_edit.text().strip() or str(
            self.source.with_name(self.source.stem + "_clipped.mp4")
        )
        path, _ = QFileDialog.getSaveFileName(self, "Save output as", current, "MP4 video (*.mp4)")
        if path:
            if not path.lower().endswith(".mp4"):
                path += ".mp4"
            self.output_edit.setText(path)

    def start_conversion(self) -> None:
        if self.source is None or self._locked():
            return
        if self.pending_start is not None:
            self._notify(
                "You have a pending start mark \u2014 press O/M to finish it or Esc to cancel, then convert", 8000
            )
            return
        if not self.segments:
            self._notify("Mark at least one segment first", 5000)
            return
        if self.ffmpeg is None or self.ffprobe is None:
            QMessageBox.warning(self, "ClippYer", "ffmpeg / ffprobe were not found on PATH.")
            return

        out_text = self.output_edit.text().strip()
        if not out_text:
            QMessageBox.warning(self, "ClippYer", "Please choose an output .mp4 path.")
            return
        output = Path(out_text).expanduser()
        if output.suffix.lower() != ".mp4":
            QMessageBox.warning(self, "ClippYer", "Output must be an .mp4 file.")
            return
        if not output.parent.is_dir():
            QMessageBox.warning(self, "ClippYer", f"Output folder does not exist:\n{output.parent}")
            return
        output = output.resolve()
        if output == self.source:
            QMessageBox.warning(self, "ClippYer", "Output must be a different file from the input.")
            return
        if output.exists():
            answer = QMessageBox.question(
                self, "ClippYer", f"'{output.name}' already exists.\nOverwrite it?"
            )
            if answer != QMessageBox.StandardButton.Yes:
                return

        self.player.pause()
        self.preview_end = None
        self.last_output = None
        self.output_edit.setText(str(output))
        self.progress.setRange(0, len(self.segments) + 1)
        self.progress.setValue(0)
        self.progress.setVisible(True)
        self.result_label.setVisible(False)
        self.open_out_btn.setVisible(False)
        self.open_dir_btn.setVisible(False)

        worker = ConvertWorker(self.ffmpeg, self.ffprobe, self.source, list(self.segments), output)
        worker.progress.connect(self._on_convert_progress)
        worker.succeeded.connect(self._on_convert_succeeded)
        worker.failed.connect(self._on_convert_failed)
        worker.finished.connect(self._on_convert_finished)
        self.worker = worker
        self._update_controls()
        self._notify("Converting\u2026")
        worker.start()

    def _on_convert_progress(self, step: int, total: int, message: str) -> None:
        self.progress.setRange(0, total)
        self.progress.setValue(step)
        self._notify(message)

    def _on_convert_succeeded(self, result: dict) -> None:
        self.last_output = Path(result["output"])
        size_mb = result["size"] / (1024 * 1024)
        self.result_label.setText(
            f"Done: {format_time(result['duration'])}  "
            f"(requested {format_time(result['requested'])})  \u00b7  {size_mb:.1f} MB"
        )
        self.result_label.setVisible(True)
        self.progress.setValue(self.progress.maximum())
        self.open_out_btn.setVisible(True)
        self.open_dir_btn.setVisible(True)
        self._notify(f"Saved {self.last_output}", 8000)

    def _on_convert_failed(self, message: str) -> None:
        self.progress.setVisible(False)
        self._notify("Conversion failed", 8000)
        QMessageBox.warning(self, "Conversion failed", message)

    def _on_convert_finished(self) -> None:
        worker = self.worker
        self.worker = None
        if worker is not None:
            worker.wait()
            worker.deleteLater()
        self._update_controls()

    def _open_output(self) -> None:
        if self.last_output is not None and self.last_output.is_file():
            QDesktopServices.openUrl(QUrl.fromLocalFile(str(self.last_output)))

    def _open_output_folder(self) -> None:
        if self.last_output is None or not self.last_output.exists():
            return
        if sys.platform == "win32":
            subprocess.Popen(["explorer", "/select,", str(self.last_output)])
        else:
            QDesktopServices.openUrl(QUrl.fromLocalFile(str(self.last_output.parent)))
