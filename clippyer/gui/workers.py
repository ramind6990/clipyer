"""Qt worker threads for converting clips and building preview proxies."""

from __future__ import annotations

import subprocess
import tempfile
from pathlib import Path

from PySide6.QtCore import QThread, Signal

from ..core import (
    Segment,
    concat_command,
    cut_command,
    probe,
    write_concat_list,
)
from .utils import fmt_ms, stderr_tail


def _run_ffmpeg(cmd: list[str]) -> None:
    result = subprocess.run(cmd, capture_output=True, text=True, errors="replace")
    if result.returncode != 0:
        raise RuntimeError(
            f"ffmpeg failed (exit code {result.returncode}):\n{stderr_tail(result.stderr)}"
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
                    segment = Segment(round(start_ms / 1000.0, 3), round(end_ms / 1000.0, 3))
                    part = temp / f"part_{index:03d}.mp4"
                    self.progress.emit(
                        index - 1, total_steps,
                        f"Cutting part {index}/{len(self.segments)}  "
                        f"({fmt_ms(start_ms)} \u2192 {fmt_ms(end_ms)})\u2026",
                    )
                    _run_ffmpeg(cut_command(self.ffmpeg, self.source, segment, part))
                    if not part.is_file() or part.stat().st_size == 0:
                        raise RuntimeError(
                            f"Range {fmt_ms(start_ms)} \u2192 {fmt_ms(end_ms)} produced no data"
                        )
                    parts.append(part)

                list_file = temp / "concat.txt"
                write_concat_list(parts, list_file)
                self.progress.emit(len(self.segments), total_steps, "Joining parts\u2026")
                _run_ffmpeg(concat_command(self.ffmpeg, list_file, self.output))

            if not self.output.is_file():
                raise RuntimeError("ffmpeg finished but no output file was created")
            info = probe(self.ffprobe, self.output)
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
