"""The main ClippYer window.

The window class is assembled from mixins that group its behaviour:

- :class:`UiMixin`             layout construction
- :class:`PlaybackMixin`       playback, seeking, player signals
- :class:`MarkingMixin`        marking segments and managing the segment list
- :class:`ConversionMixin`     conversion flow and output handling
- :class:`FullscreenMixin`     fullscreen mode and HUD synchronization
- :class:`SourceMixin`         opening videos, player errors, preview proxy
- :class:`EventsMixin`         keyboard/mouse/drag-drop/close handling
"""

from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import QTimer
from PySide6.QtGui import QFontDatabase
from PySide6.QtWidgets import QApplication, QMainWindow, QStyle

from ..core import VideoInfo
from .icons import app_icon
from .mixins.conversion import ConversionMixin
from .mixins.events import EventsMixin
from .mixins.fullscreen import FullscreenMixin
from .mixins.marking import MarkingMixin
from .mixins.playback import PlaybackMixin
from .mixins.sources import SourceMixin
from .mixins.ui import UiMixin
from .utils import fmt_ms
from .workers import ConvertWorker, ProxyWorker


class MainWindow(
    EventsMixin,
    UiMixin,
    PlaybackMixin,
    MarkingMixin,
    ConversionMixin,
    FullscreenMixin,
    SourceMixin,
    QMainWindow,
):
    def __init__(self, initial_video: Path | None = None) -> None:
        super().__init__()
        self.setWindowTitle("ClippYer")
        self.resize(1060, 840)
        self.setAcceptDrops(True)
        icon = app_icon()
        self.setWindowIcon(icon if not icon.isNull() else self.style().standardIcon(QStyle.StandardPixmap.SP_MediaPlay))

        self.source: Path | None = None
        self.info: VideoInfo | None = None
        self.ffmpeg: str | None = None
        self.ffprobe: str | None = None
        self.segments: list[tuple[int, int]] = []  # (start_ms, end_ms) in join order
        self.pending_start: int | None = None
        self.preview_end: int | None = None
        self.duration_ms: int = 0

        self.worker: ConvertWorker | None = None
        self.proxy_worker: ProxyWorker | None = None
        self.proxy_dir: Path | None = None
        self._proxy_count = 0
        self.using_proxy = False
        self.proxy_prompted = False
        self.last_output: Path | None = None
        self.fs_window = None
        self.fullscreen = False
        self._status_text = ""

        self._mono = QFontDatabase.systemFont(QFontDatabase.SystemFont.FixedFont)

        self._build_ui()
        self._build_player()
        self._update_controls()
        QApplication.instance().installEventFilter(self)
        self._notify("Open a video to begin \u2014 or drop a file onto this window")

        if initial_video is not None:
            QTimer.singleShot(0, lambda: self.open_video(initial_video))

    # ---- state helpers ---------------------------------------------------

    def _converting(self) -> bool:
        return self.worker is not None and self.worker.isRunning()

    def _locked(self) -> bool:
        return self._converting() or self.proxy_worker is not None

    def _selected_index(self) -> int:
        row = self.list.currentRow()
        return row if 0 <= row < len(self.segments) else -1

    def _current_ms(self) -> int:
        pos = max(0, int(self.player.position()))
        if self.duration_ms > 0:
            pos = min(pos, self.duration_ms)
        return pos

    def _update_time_label(self, pos_ms: int | None = None) -> None:
        pos = self.player.position() if pos_ms is None else pos_ms
        self.time_label.setText(f"{fmt_ms(pos)} / {fmt_ms(self.duration_ms)}")

    def _update_controls(self) -> None:
        editable = self.source is not None and not self._locked()
        self.open_btn.setEnabled(editable)
        self.play_btn.setEnabled(editable)
        for button in self.transport_btns:
            button.setEnabled(editable)
        self.start_btn.setEnabled(editable)
        self.end_btn.setEnabled(editable)
        self.toggle_btn.setEnabled(editable)
        self.cancel_btn.setEnabled(editable and self.pending_start is not None)
        self.timeline.setEnabled(editable)
        self.output_edit.setEnabled(editable)
        self.browse_btn.setEnabled(editable)
        self.list.setEnabled(editable)
        self.convert_btn.setEnabled(editable and bool(self.segments))
        has_selection = editable and self._selected_index() >= 0
        for button in self.selection_btns:
            button.setEnabled(has_selection)
        self.clear_btn.setEnabled(editable and bool(self.segments))
        self.open_out_btn.setEnabled(not self._locked())
        self.open_dir_btn.setEnabled(not self._locked())

    # ---- status ----------------------------------------------------------

    def _notify(self, message: str, timeout: int = 0) -> None:
        """Show a status message in the main status bar and, if active, the fullscreen HUD."""
        self._status_text = message
        self.statusBar().showMessage(message, timeout)
        if self.fs_window is not None:
            self.fs_window.status_label.setText(message)
        if self.fullscreen:
            self._reveal_fs_hud()
