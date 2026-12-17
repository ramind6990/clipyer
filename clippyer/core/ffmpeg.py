"""ffmpeg / ffprobe helpers and command builders."""

from __future__ import annotations

import json
import shutil
import subprocess
import sys
from pathlib import Path

from .errors import ClipError
from .models import Segment, VideoInfo


def require_tool(name: str) -> str:
    path = shutil.which(name)
    if path is None:
        raise ClipError(
            f"'{name}' was not found on PATH.\n"
            "Install FFmpeg (it provides both ffmpeg and ffprobe), then reopen your terminal."
        )
    return path


def probe(ffprobe: str, media: Path) -> VideoInfo:
    cmd = [
        ffprobe,
        "-v", "error",
        "-print_format", "json",
        "-show_format",
        "-show_streams",
        str(media),
    ]
    result = subprocess.run(cmd, capture_output=True, text=True, errors="replace")
    if result.returncode != 0:
        raise ClipError(f"ffprobe could not read {media}:\n{result.stderr.strip()}")
    try:
        data = json.loads(result.stdout)
    except json.JSONDecodeError:
        raise ClipError(f"ffprobe returned unreadable output for {media}") from None

    streams = data.get("streams", [])
    video = next((s for s in streams if s.get("codec_type") == "video"), None)
    if video is None:
        raise ClipError(f"{media} has no video stream")

    duration = _to_float(data.get("format", {}).get("duration"))
    if duration is None:
        stream_durations = [_to_float(s.get("duration")) for s in streams]
        known = [d for d in stream_durations if d is not None]
        duration = max(known) if known else None
    if duration is None or duration <= 0:
        raise ClipError(f"could not determine the duration of {media}")

    return VideoInfo(
        duration=duration,
        width=int(video.get("width") or 0),
        height=int(video.get("height") or 0),
        has_audio=any(s.get("codec_type") == "audio" for s in streams),
        fps=_parse_rate(video.get("avg_frame_rate")) or _parse_rate(video.get("r_frame_rate")),
    )


def _parse_rate(value: object) -> float | None:
    """Parse an ffprobe frame-rate string such as '30000/1001' into fps."""
    if not isinstance(value, str) or "/" not in value:
        return None
    num_text, _, den_text = value.partition("/")
    num, den = _to_float(num_text), _to_float(den_text)
    if num is None or den is None or num <= 0 or den <= 0:
        return None
    return round(num / den, 3)


def _to_float(value: object) -> float | None:
    try:
        return float(value)  # type: ignore[arg-type]
    except (TypeError, ValueError):
        return None


def run(cmd: list[str], *, verbose: bool) -> None:
    if verbose:
        print("$ " + subprocess.list2cmdline(cmd), file=sys.stderr)
    result = subprocess.run(cmd, capture_output=True, text=True, errors="replace")
    if result.returncode != 0:
        tail = "\n".join(result.stderr.strip().splitlines()[-15:])
        raise ClipError(
            f"ffmpeg failed (exit code {result.returncode}):\n"
            f"  {subprocess.list2cmdline(cmd)}\n{tail}"
        )


def cut_command(ffmpeg: str, source: Path, segment: Segment, part: Path) -> list[str]:
    return [
        ffmpeg,
        "-hide_banner", "-loglevel", "error", "-nostdin", "-y",
        "-ss", f"{segment.start:.3f}",
        "-i", str(source),
        "-t", f"{segment.duration:.3f}",
        "-map", "0:v:0",
        "-map", "0:a?",
        "-c", "copy",
        "-avoid_negative_ts", "make_zero",
        str(part),
    ]


def concat_command(ffmpeg: str, list_file: Path, output: Path) -> list[str]:
    return [
        ffmpeg,
        "-hide_banner", "-loglevel", "error", "-nostdin", "-y",
        "-f", "concat",
        "-safe", "0",
        "-i", str(list_file),
        "-c", "copy",
        "-movflags", "+faststart",
        str(output),
    ]


def write_concat_list(parts: list[Path], list_file: Path) -> None:
    lines = []
    for part in parts:
        escaped = part.as_posix().replace("'", "'\\''")
        lines.append(f"file '{escaped}'")
    list_file.write_text("\n".join(lines) + "\n", encoding="utf-8")
