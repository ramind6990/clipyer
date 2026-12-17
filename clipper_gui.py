#!/usr/bin/env python3
"""ClippYer GUI -- mark time ranges on a video while watching, then join them.

A small cross-platform PySide6 app (Windows / Ubuntu) that plays a video,
lets you mark cut periods with the keyboard or buttons, and converts all
marked periods into one new .mp4 in list order using fast keyframe copy
(the same cut/concat logic as clip.py / ffmpeg).

Usage:
    python clipper_gui.py [VIDEO]
    python clipper_gui.py --install-menu      # add "Open with ClippYer" menu entry
    python clipper_gui.py --uninstall-menu

Keys inside the window:
    Space             play / pause (click the video also toggles)
    I  or  [          mark segment start at the playhead
    O  or  ]          mark segment end   at the playhead
    M                 toggle mark (first press = start, second = end)
    Esc               cancel a pending start (in fullscreen: exit fullscreen)
    C                 cancel a pending start
    Left / Right      seek -1 s / +1 s      (hold Shift: -5 s / +5 s)
    , / .             step one frame back / forward
    F                 toggle fullscreen (double-click the video also works)
    Delete/Backspace  remove the selected segment
    Double-click a segment row to preview just that segment.

In fullscreen you only see the video; the progress HUD appears briefly on
any interaction (keys, mouse move, click) and hides again by itself.

Dependencies:
    Python 3.10+, ffmpeg + ffprobe on PATH, PySide6 (`pip install PySide6`).
    Ubuntu: `pip install PySide6` in a venv, or apt:
    `sudo apt install python3-pyside6.qtwidgets python3-pyside6.qtmultimedia
     python3-pyside6.qtmultimediawidgets`
    (if Qt fails to start on X11/Wayland, `sudo apt install libxcb-cursor0`).
"""

from __future__ import annotations

import argparse
import os
import shutil
import struct
import subprocess
import sys
import tempfile
from pathlib import Path

import clip

from PySide6.QtCore import (
    QBuffer,
    QEvent,
    QIODevice,
    QPointF,
    QRectF,
    Qt,
    QThread,
    QTimer,
    QUrl,
    Signal,
)
from PySide6.QtGui import (
    QColor,
    QDesktopServices,
    QFontDatabase,
    QIcon,
    QImage,
    QKeyEvent,
    QPainter,
    QPen,
)
from PySide6.QtMultimedia import QAudioOutput, QMediaPlayer, QVideoFrame, QVideoSink
from PySide6.QtMultimediaWidgets import QVideoWidget
from PySide6.QtWidgets import (
    QAbstractItemView,
    QApplication,
    QFileDialog,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QMainWindow,
    QMessageBox,
    QProgressBar,
    QPushButton,
    QSizePolicy,
    QStyle,
    QVBoxLayout,
    QWidget,
)


def fmt_ms(ms: float) -> str:
    """Format milliseconds like clip.format_time (MM:SS.mmm / H:MM:SS.mmm)."""
    return clip.format_time(max(0.0, ms / 1000.0))


def _stderr_tail(text: str, lines: int = 15) -> str:
    return "\n".join(text.strip().splitlines()[-lines:])


# --------------------------------------------------------------------------
# Right-click / Open With integration
# --------------------------------------------------------------------------

MENU_LABEL = "Open with ClippYer"

ICON_PNG = Path(__file__).resolve().with_name("clipper.png")
ICON_ICO = Path(__file__).resolve().with_name("clipper.ico")
ICON_SIZES = (16, 24, 32, 48, 64, 128, 256)

WINDOWS_VIDEO_EXTENSIONS = (
    ".mp4", ".m4v", ".mkv", ".mov", ".avi", ".webm", ".wmv", ".mpg", ".mpeg", ".ts",
)

LINUX_MIME_TYPES = (
    "video/mp4", "video/x-matroska", "video/quicktime", "video/x-msvideo",
    "video/webm", "video/x-ms-wmv", "video/mpeg", "video/mp2t", "video/x-flv",
    "video/3gpp",
)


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
        raise clip.ClipError("could not encode icon as PNG")
    data = bytes(buffer.data())
    buffer.close()
    return data


def build_ico(png_path: Path = ICON_PNG, ico_path: Path = ICON_ICO) -> Path:
    """Build a multi-size .ico (PNG-compressed entries) from the PNG icon."""
    image = QImage(str(png_path))
    if image.isNull():
        raise clip.ClipError(f"could not read icon image: {png_path}")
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
        raise clip.ClipError(f"icon image not found: {ICON_PNG}")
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


def _windows_menu_command() -> str:
    python = Path(sys.executable)
    pythonw = python.with_name("pythonw.exe")
    interpreter = pythonw if pythonw.is_file() else python
    script = Path(__file__).resolve()
    return f'"{interpreter}" "{script}" "%1"'


def _install_windows_menu() -> int:
    import winreg

    command = _windows_menu_command()
    icon_value: str | None = None
    try:
        icon_value = f'"{ensure_ico()}"'
    except clip.ClipError as exc:
        print(f"warning: {exc} -- installing without an icon", file=sys.stderr)

    for ext in WINDOWS_VIDEO_EXTENSIONS:
        base = rf"Software\Classes\SystemFileAssociations\{ext}\shell\Clipper"
        with winreg.CreateKeyEx(winreg.HKEY_CURRENT_USER, base, 0, winreg.KEY_WRITE) as key:
            winreg.SetValueEx(key, "", 0, winreg.REG_SZ, MENU_LABEL)
            if icon_value:
                winreg.SetValueEx(key, "Icon", 0, winreg.REG_SZ, icon_value)
        with winreg.CreateKeyEx(winreg.HKEY_CURRENT_USER, base + r"\command", 0, winreg.KEY_WRITE) as key:
            winreg.SetValueEx(key, "", 0, winreg.REG_SZ, command)

    print(f"Installed '{MENU_LABEL}' for: {', '.join(WINDOWS_VIDEO_EXTENSIONS)}")
    print("Right-click a video file to use it (on Windows 11 it lives under 'Show more options').")
    if icon_value:
        print(f"Icon: {icon_value}")
    print(f"Command: {command}")
    return 0


def _uninstall_windows_menu() -> int:
    import winreg

    removed = 0
    for ext in WINDOWS_VIDEO_EXTENSIONS:
        base = rf"Software\Classes\SystemFileAssociations\{ext}\shell\Clipper"
        for suffix in (r"\command", ""):
            try:
                winreg.DeleteKey(winreg.HKEY_CURRENT_USER, base + suffix)
                removed += 1
            except FileNotFoundError:
                pass
            except OSError as exc:
                print(f"warning: could not remove {base + suffix}: {exc}", file=sys.stderr)

    print(f"Removed '{MENU_LABEL}' menu entries ({removed} registry keys).")
    return 0


def _desktop_quote(value: str) -> str:
    escaped = (
        value.replace("\\", "\\\\").replace('"', '\\"').replace("`", "\\`").replace("$", "\\$")
    )
    return f'"{escaped}"'


def _linux_paths() -> tuple[Path, Path]:
    home = Path.home()
    app_entry = home / ".local" / "share" / "applications" / "clipper.desktop"
    kde_service = home / ".local" / "share" / "kio" / "servicemenus" / "clipper.desktop"
    return app_entry, kde_service


def _refresh_linux_caches() -> None:
    db = shutil.which("update-desktop-database")
    if db:
        subprocess.run([db, str(Path.home() / ".local" / "share" / "applications")],
                       capture_output=True, text=True)
    for name in ("kbuildsycoca6", "kbuildsycoca5"):
        tool = shutil.which(name)
        if tool:
            try:
                subprocess.run([tool, "--no-config"], capture_output=True, text=True, timeout=25)
            except (OSError, subprocess.TimeoutExpired):
                pass
            break


def _install_linux_menu() -> int:
    # Do not resolve symlinks here: a venv's python is a symlink and resolving it
    # would lose the venv's PySide6 installation.
    interpreter = os.path.abspath(sys.executable)
    script = str(Path(__file__).resolve())
    exec_line = f"{_desktop_quote(interpreter)} {_desktop_quote(script)} %f"
    mime = ";".join(LINUX_MIME_TYPES) + ";"
    icon_value = str(ICON_PNG) if ICON_PNG.is_file() else "media-video"

    app_entry, kde_service = _linux_paths()

    app_entry.parent.mkdir(parents=True, exist_ok=True)
    app_entry.write_text(
        "[Desktop Entry]\n"
        "Type=Application\n"
        f"Name={MENU_LABEL}\n"
        "Comment=Cut time ranges out of a video and join them\n"
        f"Exec={exec_line}\n"
        f"Icon={icon_value}\n"
        "Terminal=false\n"
        "Categories=AudioVideo;Video;\n"
        f"MimeType={mime}\n",
        encoding="utf-8",
    )

    # KDE Dolphin: direct right-click -> Actions entry (best effort; ignored by other DEs).
    kde_service.parent.mkdir(parents=True, exist_ok=True)
    kde_service.write_text(
        "[Desktop Entry]\n"
        "Type=Service\n"
        "ServiceTypes=KonqPopupMenu/Plugin\n"
        f"MimeType={mime}\n"
        "Actions=clipWithClipper;\n"
        "X-KDE-Priority=TopLevel\n"
        "\n"
        "[Desktop Action clipWithClipper]\n"
        f"Name={MENU_LABEL}\n"
        f"Icon={icon_value}\n"
        f"Exec={exec_line}\n",
        encoding="utf-8",
    )

    _refresh_linux_caches()
    print(f"Installed '{MENU_LABEL}':")
    print(f"  {app_entry}  (right-click -> Open With; remembered by GNOME Files/Nautilus)")
    print(f"  {kde_service}  (Dolphin: right-click -> Actions)")
    return 0


def _uninstall_linux_menu() -> int:
    app_entry, kde_service = _linux_paths()
    for path in (app_entry, kde_service):
        try:
            path.unlink()
        except FileNotFoundError:
            pass
    _refresh_linux_caches()
    print(f"Removed '{MENU_LABEL}' menu entries.")
    return 0


def install_menu() -> int:
    if sys.platform == "win32":
        return _install_windows_menu()
    if sys.platform.startswith("linux"):
        return _install_linux_menu()
    print("Menu installation is only supported on Windows and Linux.", file=sys.stderr)
    return 1


def uninstall_menu() -> int:
    if sys.platform == "win32":
        return _uninstall_windows_menu()
    if sys.platform.startswith("linux"):
        return _uninstall_linux_menu()
    print("Menu installation is only supported on Windows and Linux.", file=sys.stderr)
    return 1


# --------------------------------------------------------------------------
# Background workers
# --------------------------------------------------------------------------


def _run_ffmpeg(cmd: list[str]) -> None:
    result = subprocess.run(cmd, capture_output=True, text=True, errors="replace")
    if result.returncode != 0:
        raise RuntimeError(
            f"ffmpeg failed (exit code {result.returncode}):\n{_stderr_tail(result.stderr)}"
        )


class ConvertWorker(QThread):
    """Cuts all segments and joins them, without blocking the UI."""

    progress = Signal(int, int, str)  # completed steps, total steps, message
    succeeded = Signal(dict)  # output, duration, requested, size
    failed = Signal(str)

    def __init__(self, ffmpeg: str, ffprobe: str, source: Path,
                 segments: list[tuple[int, int]], output: Path) -> None:
        super().__init__()
        self.ffmpeg = ffmpeg
        self.ffprobe = ffprobe
        self.source = source
        self.segments = list(segments)
        self.output = output

    def run(self) -> None:
        requested = sum(end - start for start, end in self.segments) / 1000.0
        total_steps = len(self.segments) + 1
        try:
            with tempfile.TemporaryDirectory(prefix="clip_") as tmp:
                temp = Path(tmp)
                parts: list[Path] = []
                for index, (start_ms, end_ms) in enumerate(self.segments, start=1):
                    segment = clip.Segment(round(start_ms / 1000.0, 3), round(end_ms / 1000.0, 3))
                    part = temp / f"part_{index:03d}.mp4"
                    self.progress.emit(
                        index - 1, total_steps,
                        f"Cutting part {index}/{len(self.segments)}  "
                        f"({fmt_ms(start_ms)} \u2192 {fmt_ms(end_ms)})\u2026",
                    )
                    _run_ffmpeg(clip.cut_command(self.ffmpeg, self.source, segment, part))
                    if not part.is_file() or part.stat().st_size == 0:
                        raise RuntimeError(
                            f"Range {fmt_ms(start_ms)} \u2192 {fmt_ms(end_ms)} produced no data"
                        )
                    parts.append(part)

                list_file = temp / "concat.txt"
                clip.write_concat_list(parts, list_file)
                self.progress.emit(len(self.segments), total_steps, "Joining parts\u2026")
                _run_ffmpeg(clip.concat_command(self.ffmpeg, list_file, self.output))

            if not self.output.is_file():
                raise RuntimeError("ffmpeg finished but no output file was created")
            info = clip.probe(self.ffprobe, self.output)
            self.progress.emit(total_steps, total_steps, "Done")
            self.succeeded.emit({
                "output": str(self.output),
                "duration": info.duration,
                "requested": requested,
                "size": self.output.stat().st_size,
            })
        except Exception as exc:  # noqa: BLE001 - report every failure in the UI
            self.failed.emit(str(exc))


class ProxyWorker(QThread):
    """Builds a temporary low-res H.264 preview for files Qt cannot play."""

    succeeded = Signal(str)
    failed = Signal(str)

    def __init__(self, ffmpeg: str, source: Path, dest: Path) -> None:
        super().__init__()
        self.ffmpeg = ffmpeg
        self.source = source
        self.dest = dest

    def run(self) -> None:
        cmd = [
            self.ffmpeg, "-hide_banner", "-loglevel", "error", "-nostdin", "-y",
            "-i", str(self.source),
            "-map", "0:v:0", "-map", "0:a?",
            "-vf", "scale=-2:480",
            "-c:v", "libx264", "-preset", "veryfast", "-crf", "28",
            "-c:a", "aac", "-b:a", "96k",
            "-movflags", "+faststart",
            str(self.dest),
        ]
        try:
            _run_ffmpeg(cmd)
            if not self.dest.is_file():
                raise RuntimeError("preview file was not created")
            self.succeeded.emit(str(self.dest))
        except Exception as exc:  # noqa: BLE001
            self.failed.emit(str(exc))


# --------------------------------------------------------------------------
# Widgets
# --------------------------------------------------------------------------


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


HUD_TIMEOUT_MS = 2200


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


# --------------------------------------------------------------------------
# Main window
# --------------------------------------------------------------------------


class MainWindow(QMainWindow):
    def __init__(self, initial_video: Path | None = None) -> None:
        super().__init__()
        self.setWindowTitle("ClippYer")
        self.resize(1060, 840)
        self.setAcceptDrops(True)
        icon = app_icon()
        self.setWindowIcon(icon if not icon.isNull() else self.style().standardIcon(QStyle.StandardPixmap.SP_MediaPlay))

        self.source: Path | None = None
        self.info: clip.VideoInfo | None = None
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
        self.fs_window: FullscreenWindow | None = None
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

    # ---- UI construction -------------------------------------------------

    def _build_ui(self) -> None:
        central = QWidget(self)
        self.setCentralWidget(central)
        root = QVBoxLayout(central)
        root.setContentsMargins(12, 12, 12, 12)
        root.setSpacing(8)

        # Top bar: open button + source info
        top = QHBoxLayout()
        self.open_btn = QPushButton("Open video\u2026")
        self.open_btn.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.open_btn.clicked.connect(self._choose_video)
        self.source_label = QLabel("No video loaded")
        self.source_label.setStyleSheet("font-weight: 600;")
        self.source_label.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        self.info_label = QLabel("")
        self.info_label.setStyleSheet("color: gray;")
        top.addWidget(self.open_btn)
        top.addWidget(self.source_label, 1)
        top.addWidget(self.info_label)
        root.addLayout(top)

        # Video surface
        self.video = QVideoWidget()
        self.video.setMinimumHeight(300)
        self.video.setStyleSheet("background-color: black;")
        self.video.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)
        self.video.installEventFilter(self)  # click on video = play/pause
        root.addWidget(self.video, 1)

        # Timeline
        self.timeline = Timeline()
        self.timeline.seekRequested.connect(self._timeline_seek)
        root.addWidget(self.timeline)

        # Transport row
        transport = QHBoxLayout()
        transport.setSpacing(6)
        self.play_btn = QPushButton("Play")
        self.play_btn.setIcon(self.style().standardIcon(QStyle.StandardPixmap.SP_MediaPlay))
        self.play_btn.setMinimumWidth(100)
        self.play_btn.clicked.connect(self.toggle_play)
        transport.addWidget(self.play_btn)

        self.transport_btns: list[QPushButton] = []
        for text, callback in (
            ("-5 s", lambda: self._seek_by(-5000)),
            ("-1 s", lambda: self._seek_by(-1000)),
            ("Frame \u25c0", lambda: self._step_frame(-1)),
            ("Frame \u25b6", lambda: self._step_frame(1)),
            ("+1 s", lambda: self._seek_by(1000)),
            ("+5 s", lambda: self._seek_by(5000)),
        ):
            button = QPushButton(text)
            button.clicked.connect(callback)
            transport.addWidget(button)
            self.transport_btns.append(button)

        self.fullscreen_btn = QPushButton("Fullscreen (F)")
        self.fullscreen_btn.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.fullscreen_btn.setToolTip("Watch the video fullscreen with only the video visible (F)")
        self.fullscreen_btn.clicked.connect(self.toggle_fullscreen)
        transport.addWidget(self.fullscreen_btn)
        self.transport_btns.append(self.fullscreen_btn)

        transport.addStretch(1)
        self.time_label = QLabel("00:00 / 00:00")
        self.time_label.setFont(self._mono)
        self.time_label.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        transport.addWidget(self.time_label)
        root.addLayout(transport)

        # Mark row
        marks = QHBoxLayout()
        marks.setSpacing(8)
        self.start_btn = QPushButton("Mark start  (I)")
        self.start_btn.setStyleSheet(
            "QPushButton { background-color: #1e7d52; color: white; font-weight: 600;"
            " padding: 7px 14px; border-radius: 4px; }"
            "QPushButton:disabled { background-color: #7fa391; }"
        )
        self.end_btn = QPushButton("Mark end  (O)")
        self.end_btn.setStyleSheet(
            "QPushButton { background-color: #a33f3f; color: white; font-weight: 600;"
            " padding: 7px 14px; border-radius: 4px; }"
            "QPushButton:disabled { background-color: #a98b8b; }"
        )
        self.toggle_btn = QPushButton("Mark toggle  (M)")
        self.toggle_btn.setStyleSheet("QPushButton { font-weight: 600; padding: 7px 14px; }")
        self.cancel_btn = QPushButton("Cancel pending  (Esc)")
        self.cancel_btn.setToolTip("Discard the pending start mark")

        self.start_btn.clicked.connect(self.mark_start)
        self.end_btn.clicked.connect(self.mark_end)
        self.toggle_btn.clicked.connect(self.toggle_mark)
        self.cancel_btn.clicked.connect(self.cancel_pending)

        for button in (self.start_btn, self.end_btn, self.toggle_btn, self.cancel_btn):
            button.setFocusPolicy(Qt.FocusPolicy.NoFocus)
            button.setMinimumHeight(34)
            marks.addWidget(button)
        marks.addStretch(1)
        hint = QLabel("Space play \u00b7 \u2190/\u2192 \u00b11 s \u00b7 Shift \u00b15 s \u00b7 , . frame \u00b7 F fullscreen \u00b7 Del remove")
        hint.setStyleSheet("color: gray;")
        marks.addWidget(hint)
        root.addLayout(marks)

        # Segment list
        seg_header = QHBoxLayout()
        seg_header.addWidget(QLabel("Segments (joined in this order \u2014 double-click to preview one)"))
        seg_header.addStretch(1)
        self.total_label = QLabel("No segments yet")
        self.total_label.setStyleSheet("color: gray;")
        seg_header.addWidget(self.total_label)
        root.addLayout(seg_header)

        self.list = QListWidget()
        self.list.setMinimumHeight(120)
        self.list.setMaximumHeight(190)
        self.list.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        self.list.itemSelectionChanged.connect(self._on_selection_changed)
        self.list.itemDoubleClicked.connect(self._preview_item)
        root.addWidget(self.list)

        seg_buttons = QHBoxLayout()
        seg_buttons.setSpacing(6)
        self.use_start_btn = QPushButton("Playhead \u2192 start")
        self.use_start_btn.setToolTip("Set the selected segment's start to the current playhead position")
        self.use_start_btn.clicked.connect(self._use_playhead_start)
        self.use_end_btn = QPushButton("Playhead \u2192 end")
        self.use_end_btn.setToolTip("Set the selected segment's end to the current playhead position")
        self.use_end_btn.clicked.connect(self._use_playhead_end)
        self.up_btn = QPushButton("Move up")
        self.up_btn.clicked.connect(lambda: self._move_selected(-1))
        self.down_btn = QPushButton("Move down")
        self.down_btn.clicked.connect(lambda: self._move_selected(1))
        self.remove_btn = QPushButton("Remove")
        self.remove_btn.clicked.connect(self.remove_selected)
        self.clear_btn = QPushButton("Clear all")
        self.clear_btn.clicked.connect(self.clear_segments)

        self.selection_btns = [self.use_start_btn, self.use_end_btn, self.up_btn, self.down_btn, self.remove_btn]
        for button in (*self.selection_btns, self.clear_btn):
            button.setFocusPolicy(Qt.FocusPolicy.NoFocus)
            seg_buttons.addWidget(button)
        seg_buttons.addStretch(1)
        root.addLayout(seg_buttons)

        # Output row
        out_row = QHBoxLayout()
        out_row.setSpacing(6)
        out_row.addWidget(QLabel("Output:"))
        self.output_edit = QLineEdit()
        self.output_edit.setPlaceholderText("output .mp4 path")
        out_row.addWidget(self.output_edit, 1)
        self.browse_btn = QPushButton("Browse\u2026")
        self.browse_btn.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.browse_btn.clicked.connect(self._choose_output)
        out_row.addWidget(self.browse_btn)
        self.convert_btn = QPushButton("Convert")
        self.convert_btn.setMinimumWidth(150)
        self.convert_btn.setMinimumHeight(38)
        self.convert_btn.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.convert_btn.setToolTip("Cut all marked segments and join them into the output file")
        self.convert_btn.setStyleSheet(
            "QPushButton { background-color: #2f81f7; color: white; font-weight: 700;"
            " font-size: 14px; border-radius: 4px; }"
            "QPushButton:disabled { background-color: #93a9c4; }"
        )
        self.convert_btn.clicked.connect(self.start_conversion)
        out_row.addWidget(self.convert_btn)
        root.addLayout(out_row)

        # Progress/result row
        progress_row = QHBoxLayout()
        progress_row.setSpacing(8)
        self.progress = QProgressBar()
        self.progress.setTextVisible(False)
        self.progress.setFixedWidth(260)
        self.progress.setVisible(False)
        self.result_label = QLabel("")
        self.result_label.setVisible(False)
        self.open_out_btn = QPushButton("Open video")
        self.open_out_btn.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.open_out_btn.setVisible(False)
        self.open_out_btn.clicked.connect(self._open_output)
        self.open_dir_btn = QPushButton("Open folder")
        self.open_dir_btn.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.open_dir_btn.setVisible(False)
        self.open_dir_btn.clicked.connect(self._open_output_folder)
        progress_row.addWidget(self.progress)
        progress_row.addWidget(self.result_label, 1)
        progress_row.addWidget(self.open_out_btn)
        progress_row.addWidget(self.open_dir_btn)
        root.addLayout(progress_row)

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

    # ---- status + fullscreen ---------------------------------------------

    def _notify(self, message: str, timeout: int = 0) -> None:
        """Show a status message in the main status bar and, if active, the fullscreen HUD."""
        self._status_text = message
        self.statusBar().showMessage(message, timeout)
        if self.fs_window is not None:
            self.fs_window.status_label.setText(message)
        if self.fullscreen:
            self._reveal_fs_hud()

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

    # ---- opening a video -------------------------------------------------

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
            ffmpeg = clip.require_tool("ffmpeg")
            ffprobe = clip.require_tool("ffprobe")
            info = clip.probe(ffprobe, path)
        except clip.ClipError as exc:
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
            f"{info.width}x{info.height} \u00b7 {fps_text}{clip.format_time(info.duration)}"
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

    # ---- player signals --------------------------------------------------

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

    # ---- proxy fallback --------------------------------------------------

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

    # ---- playback controls -----------------------------------------------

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

    # ---- marking ---------------------------------------------------------

    def mark_start(self) -> None:
        if self.source is None or self._locked():
            return
        self.preview_end = None
        self.pending_start = self._current_ms()
        self.timeline.set_pending(self.pending_start)
        self.timeline.set_position(self.pending_start)
        self._notify(
            f"Start marked at {fmt_ms(self.pending_start)} \u2014 mark the end with O (or M)", 8000
        )
        self._update_controls()

    def mark_end(self) -> None:
        if self.source is None or self._locked():
            return
        if self.pending_start is None:
            self._notify("Mark a start first (I or M)", 5000)
            return
        end = self._current_ms()
        if end <= self.pending_start:
            self._notify(
                "End must be after start \u2014 move the playhead forward, then press O", 6000
            )
            return
        self.segments.append((self.pending_start, end))
        self.pending_start = None
        self.preview_end = None
        self.timeline.set_pending(None)
        self._refresh_segments(select=len(self.segments) - 1)
        self._notify(
            f"Added part {len(self.segments)}: {fmt_ms(self.segments[-1][0])} \u2192 {fmt_ms(end)}", 5000
        )

    def toggle_mark(self) -> None:
        if self.pending_start is None:
            self.mark_start()
        else:
            self.mark_end()

    def cancel_pending(self) -> None:
        if self.pending_start is None:
            return
        self.pending_start = None
        self.timeline.set_pending(None)
        self._notify("Pending start cleared", 3000)
        self._update_controls()

    # ---- segment list ----------------------------------------------------

    def _refresh_segments(self, select: int | None = None) -> None:
        if select is None:
            row = self.list.currentRow()
            select = row if 0 <= row < len(self.segments) else (0 if self.segments else -1)
        self.list.blockSignals(True)
        self.list.clear()
        for index, (start, end) in enumerate(self.segments):
            length = clip.format_time((end - start) / 1000.0)
            item = QListWidgetItem(f"{index + 1:>2}.   {fmt_ms(start)}  \u2192  {fmt_ms(end)}      length {length}")
            item.setFont(self._mono)
            self.list.addItem(item)
        if 0 <= select < len(self.segments):
            self.list.setCurrentRow(select)
        self.list.blockSignals(False)
        self._on_selection_changed()

    def _on_selection_changed(self) -> None:
        row = self._selected_index()
        self.timeline.set_segments(self.segments, row)
        if self.segments:
            total = sum(end - start for start, end in self.segments)
            plural = "part" if len(self.segments) == 1 else "parts"
            self.total_label.setText(f"{len(self.segments)} {plural} \u00b7 total {fmt_ms(total)}")
        else:
            self.total_label.setText("No segments yet")
        self._sync_fs_hud()
        self._update_controls()

    def _use_playhead_start(self) -> None:
        index = self._selected_index()
        if index < 0:
            return
        current = self._current_ms()
        start, end = self.segments[index]
        if current >= end:
            self._notify(
                f"Playhead ({fmt_ms(current)}) must be before the segment end ({fmt_ms(end)})", 6000
            )
            return
        self.segments[index] = (current, end)
        self._refresh_segments(select=index)
        self._notify(f"Part {index + 1} start set to {fmt_ms(current)}", 4000)

    def _use_playhead_end(self) -> None:
        index = self._selected_index()
        if index < 0:
            return
        current = self._current_ms()
        start, end = self.segments[index]
        if current <= start:
            self._notify(
                f"Playhead ({fmt_ms(current)}) must be after the segment start ({fmt_ms(start)})", 6000
            )
            return
        self.segments[index] = (start, current)
        self._refresh_segments(select=index)
        self._notify(f"Part {index + 1} end set to {fmt_ms(current)}", 4000)

    def _move_selected(self, delta: int) -> None:
        index = self._selected_index()
        target = index + delta
        if index < 0 or not 0 <= target < len(self.segments):
            return
        self.segments[index], self.segments[target] = self.segments[target], self.segments[index]
        self._refresh_segments(select=target)

    def remove_selected(self) -> None:
        if self.source is None or self._locked():
            return
        index = self._selected_index()
        if index < 0:
            return
        del self.segments[index]
        self._refresh_segments(select=min(index, len(self.segments) - 1))
        self._notify("Segment removed", 3000)

    def clear_segments(self) -> None:
        if self.source is None or self._locked() or not self.segments:
            return
        answer = QMessageBox.question(
            self, "ClippYer", f"Remove all {len(self.segments)} marked segments?"
        )
        if answer != QMessageBox.StandardButton.Yes:
            return
        self.segments = []
        self.pending_start = None
        self.timeline.set_pending(None)
        self._refresh_segments(select=-1)

    # ---- conversion ------------------------------------------------------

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
            f"Done: {clip.format_time(result['duration'])}  "
            f"(requested {clip.format_time(result['requested'])})  \u00b7  {size_mb:.1f} MB"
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

    # ---- events ----------------------------------------------------------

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


# --------------------------------------------------------------------------
# Entry point
# --------------------------------------------------------------------------


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="clipper_gui.py",
        description=(
            "ClippYer \u2014 play a video, mark cut periods with I/O/M, then press Convert "
            "to join them into one .mp4 (fast keyframe copy, same engine as clip.py)."
        ),
    )
    parser.add_argument("video", nargs="?", type=Path, help="video file to open")
    parser.add_argument(
        "--install-menu", action="store_true",
        help="add 'Open with ClippYer' to the right-click menu (Windows) or Open With list (Linux)",
    )
    parser.add_argument("--uninstall-menu", action="store_true", help="remove the menu entry")
    args = parser.parse_args(argv)

    if args.install_menu:
        return install_menu()
    if args.uninstall_menu:
        return uninstall_menu()

    app = QApplication(sys.argv[:1])
    app.setApplicationName("ClippYer")
    app.setApplicationDisplayName("ClippYer")
    icon = app_icon()
    if not icon.isNull():
        app.setWindowIcon(icon)
    window = MainWindow(args.video)
    window.show()
    return app.exec()


if __name__ == "__main__":
    sys.exit(main())
