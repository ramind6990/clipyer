"""Keyboard, mouse, drag-and-drop and close handling for MainWindow."""

from __future__ import annotations

import shutil
from pathlib import Path

from PySide6.QtCore import QEvent, Qt
from PySide6.QtGui import QKeyEvent
from PySide6.QtWidgets import QApplication, QLineEdit, QMessageBox, QWidget


class EventsMixin:
    def eventFilter(self, obj, event) -> bool:  # noqa: N802 - Qt naming
        etype = event.type()
        fs = self.fs_window
        fs_video = fs.video if fs is not None else None

        # Click on the video (normal or fullscreen) toggles play/pause.
        if (
            (obj is self.video or obj is fs_video)
            and etype == QEvent.Type.MouseButtonRelease
            and event.button() == Qt.MouseButton.LeftButton
        ):
            if self.source is not None and not self._locked():
                self.toggle_play()
                if self.fullscreen:
                    self._reveal_fs_hud()
            return False

        # Double-click: enter fullscreen from the normal view, leave it from fullscreen.
        if (
            etype == QEvent.Type.MouseButtonDblClick
            and event.button() == Qt.MouseButton.LeftButton
            and self.source is not None
            and not self._locked()
            and (obj is self.video or obj is fs_video)
        ):
            self.toggle_fullscreen()
            return False

        # Any mouse movement over the fullscreen window (video or HUD) brings the HUD back.
        if self.fullscreen and fs is not None and etype == QEvent.Type.MouseMove:
            if obj is fs or (isinstance(obj, QWidget) and fs.isAncestorOf(obj)):
                self._reveal_fs_hud()
            return False

        if etype == QEvent.Type.KeyPress and isinstance(event, QKeyEvent):
            focus = QApplication.focusWidget()
            if (
                isinstance(focus, QLineEdit)
                or QApplication.activeModalWidget() is not None
                or QApplication.activePopupWidget() is not None
            ):
                return False
            if self.source is None or self._locked():
                return False
            handled = self._handle_key(event)
            if handled and self.fullscreen:
                self._reveal_fs_hud()
            return handled
        return False

    def _handle_key(self, event: QKeyEvent) -> bool:
        modifiers = event.modifiers()
        if modifiers & (
            Qt.KeyboardModifier.ControlModifier
            | Qt.KeyboardModifier.AltModifier
            | Qt.KeyboardModifier.MetaModifier
        ):
            return False
        shift = bool(modifiers & Qt.KeyboardModifier.ShiftModifier)
        key = event.key()

        if key == Qt.Key.Key_Space:
            self.toggle_play()
        elif key == Qt.Key.Key_Left:
            self._seek_by(-5000 if shift else -1000)
        elif key == Qt.Key.Key_Right:
            self._seek_by(5000 if shift else 1000)
        elif key == Qt.Key.Key_Comma:
            self._step_frame(-1)
        elif key == Qt.Key.Key_Period:
            self._step_frame(1)
        elif key in (Qt.Key.Key_I, Qt.Key.Key_BracketLeft):
            self.mark_start()
        elif key in (Qt.Key.Key_O, Qt.Key.Key_BracketRight):
            self.mark_end()
        elif key == Qt.Key.Key_M:
            self.toggle_mark()
        elif key == Qt.Key.Key_C:
            self.cancel_pending()
        elif key == Qt.Key.Key_Escape:
            if self.fullscreen:
                self.exit_fullscreen()
            else:
                self.cancel_pending()
        elif key == Qt.Key.Key_F:
            self.toggle_fullscreen()
        elif key in (Qt.Key.Key_Delete, Qt.Key.Key_Backspace):
            self.remove_selected()
        else:
            return False
        return True

    def dragEnterEvent(self, event) -> None:  # noqa: N802
        mime = event.mimeData()
        if mime.hasUrls() and any(url.isLocalFile() for url in mime.urls()):
            event.acceptProposedAction()

    def dropEvent(self, event) -> None:  # noqa: N802
        for url in event.mimeData().urls():
            if url.isLocalFile():
                event.acceptProposedAction()
                self.open_video(Path(url.toLocalFile()))
                return

    def closeEvent(self, event) -> None:  # noqa: N802
        if self.fullscreen:
            self.exit_fullscreen()
        if self._locked():
            QMessageBox.information(
                self, "ClippYer", "A job is still running \u2014 please wait until it finishes."
            )
            event.ignore()
            return
        self.player.stop()
        if self.fs_window is not None:
            self.fs_window.stop_hud()
            self.fs_window.hide()
            self.fs_window.deleteLater()
            self.fs_window = None
        if self.proxy_dir is not None:
            shutil.rmtree(self.proxy_dir, ignore_errors=True)
        event.accept()
