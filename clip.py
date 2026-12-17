#!/usr/bin/env python3
"""Cut one or more time ranges out of a video and join them into a new file.

Fast keyframe mode: the streams are copied without re-encoding, so cuts snap
to the keyframes around each requested range (typically a few frames of
slack per cut) and audio/video stay in sync.  Requires only ffmpeg and
ffprobe on PATH -- no third-party Python packages.

Usage:
    python clip.py INPUT OUTPUT START-END [START-END ...]

Timestamps accept SS, MM:SS or HH:MM:SS with optional decimals
(e.g. 90, 1:30, 01:30.5).  Ranges are joined in the order you list them,
so they may overlap, repeat, or be reordered.

Examples:
    python clip.py in.mp4 out.mp4 0:10-0:25
    python clip.py in.mp4 out.mp4 0:10-0:25 1:30-2:05 1:05.5-1:20
    python clip.py in.mp4 out.mp4 --dry-run 0:10-0:25
"""

from __future__ import annotations

import argparse
import json
import re
import shutil
import subprocess
import sys
import tempfile
from dataclasses import dataclass
from pathlib import Path


class ClipError(Exception):
    """User-facing error with a readable message."""


@dataclass(frozen=True)
class Segment:
    start: float  # seconds from the start of the source
    end: float  # seconds from the start of the source

    @property
    def duration(self) -> float:
        return self.end - self.start


@dataclass(frozen=True)
class VideoInfo:
    duration: float
    width: int
    height: int
    has_audio: bool
    fps: float | None = None


# --------------------------------------------------------------------------
# Time parsing / formatting
# --------------------------------------------------------------------------

_NUMBER_RE = re.compile(r"^\d+(?:\.\d+)?$")


def parse_time(text: str) -> float:
    """Parse SS, MM:SS or HH:MM:SS (optional decimals) into seconds."""
    parts = [p.strip() for p in text.strip().split(":")]
    if not 1 <= len(parts) <= 3 or not all(_NUMBER_RE.match(p) for p in parts):
        raise ClipError(
            f"invalid timestamp {text!r}: expected SS, MM:SS or HH:MM:SS (e.g. 90, 1:30, 0:01:30.5)"
        )
    if any("." in p for p in parts[:-1]):
        raise ClipError(f"invalid timestamp {text!r}: only seconds may have decimals")

    values = [float(p) for p in parts]
    seconds = values[-1]
    if len(values) > 1 and seconds >= 60:
        raise ClipError(f"invalid timestamp {text!r}: seconds must be below 60")
    if len(values) == 3 and values[1] >= 60:
        raise ClipError(f"invalid timestamp {text!r}: minutes must be below 60")

    total = 0.0
    for value in values:
        total = total * 60 + value
    return round(total, 3)


def format_time(seconds: float) -> str:
    """Format seconds as [H:]MM:SS[.mmm] for human-readable output."""
    total_ms = round(seconds * 1000)
    hours, rem = divmod(total_ms, 3_600_000)
    minutes, rem = divmod(rem, 60_000)
    secs, ms = divmod(rem, 1000)
    text = f"{minutes:02d}:{secs:02d}" if hours == 0 else f"{hours}:{minutes:02d}:{secs:02d}"
    return f"{text}.{ms:03d}" if ms else text


def parse_segment(text: str, duration: float) -> Segment:
    """Parse 'START-END' and validate it against the source duration."""
    raw = text.strip()
    start_text, dash, end_text = raw.partition("-")
    if not dash or "-" in end_text or not start_text.strip() or not end_text.strip():
        raise ClipError(f"invalid range {text!r}: expected START-END (e.g. 0:10-0:25)")

    start = parse_time(start_text)
    end = parse_time(end_text)
    if end <= start:
        raise ClipError(f"invalid range {text!r}: end must be after start")
    if start >= duration:
        raise ClipError(
            f"range {text!r} starts at {format_time(start)} but the video ends at {format_time(duration)}"
        )
    if end > duration:
        print(
            f"warning: range {text!r} ends at {format_time(end)}, past the video end "
            f"({format_time(duration)}); clamping",
            file=sys.stderr,
        )
        end = duration
    return Segment(start, end)


# --------------------------------------------------------------------------
# ffmpeg / ffprobe helpers
# --------------------------------------------------------------------------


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


# --------------------------------------------------------------------------
# CLI
# --------------------------------------------------------------------------


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="clip.py",
        description=(
            "Cut one or more time ranges out of a video and join them, in the order "
            "given, into a new video. Uses fast keyframe copy mode (no re-encoding), "
            "so cuts may include or miss a few frames at each boundary."
        ),
        epilog=(
            "examples:\n"
            "  python clip.py in.mp4 out.mp4 0:10-0:25\n"
            "  python clip.py in.mp4 out.mp4 0:10-0:25 1:30-2:05 1:05.5-1:20\n"
            "  python clip.py in.mp4 out.mp4 --dry-run 0:10-0:25\n"
        ),
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    parser.add_argument("input", type=Path, help="source video file")
    parser.add_argument("output", type=Path, help="output video file (overwritten if it exists)")
    parser.add_argument(
        "ranges",
        nargs="+",
        metavar="START-END",
        help="time range to keep, e.g. 0:10-0:25 (joined in the order listed)",
    )
    parser.add_argument("--dry-run", action="store_true", help="print the ffmpeg commands without running them")
    parser.add_argument("-v", "--verbose", action="store_true", help="print each ffmpeg command as it runs")
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    try:
        _run(args)
    except ClipError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1
    return 0


def _run(args: argparse.Namespace) -> None:
    source: Path = args.input
    output: Path = args.output

    if not source.is_file():
        raise ClipError(f"input file not found: {source}")
    if not output.parent.is_dir():
        raise ClipError(f"output folder does not exist: {output.parent}")
    if output.exists() and output.resolve() == source.resolve():
        raise ClipError("output must be a different file from the input")

    ffmpeg = require_tool("ffmpeg")
    ffprobe = require_tool("ffprobe")

    info = probe(ffprobe, source)
    segments = [parse_segment(text, info.duration) for text in args.ranges]

    print(
        f"source: {source}  ({info.width}x{info.height}, {format_time(info.duration)}, "
        f"{'with' if info.has_audio else 'no'} audio)"
    )
    for index, segment in enumerate(segments, start=1):
        print(f"  part {index}: {format_time(segment.start)} -> {format_time(segment.end)}  ({segment.duration:.3f}s)")

    if args.dry_run:
        temp = Path(tempfile.gettempdir()) / "clip_parts"
        parts = [temp / f"part_{i:03d}.mp4" for i in range(len(segments))]
        for segment, part in zip(segments, parts):
            print(subprocess.list2cmdline(cut_command(ffmpeg, source, segment, part)))
        print(subprocess.list2cmdline(concat_command(ffmpeg, temp / "concat.txt", output)))
        return

    requested = sum(segment.duration for segment in segments)
    with tempfile.TemporaryDirectory(prefix="clip_") as temp_dir:
        temp = Path(temp_dir)
        parts: list[Path] = []
        for index, segment in enumerate(segments, start=1):
            part = temp / f"part_{index:03d}.mp4"
            print(f"[{index}/{len(segments)}] cutting {format_time(segment.start)}-{format_time(segment.end)} ...", flush=True)
            run(cut_command(ffmpeg, source, segment, part), verbose=args.verbose)
            if not part.is_file() or part.stat().st_size == 0:
                raise ClipError(
                    f"range {format_time(segment.start)}-{format_time(segment.end)} produced no data"
                )
            parts.append(part)

        list_file = temp / "concat.txt"
        write_concat_list(parts, list_file)
        print("joining parts ...", flush=True)
        run(concat_command(ffmpeg, list_file, output), verbose=args.verbose)

    if not output.is_file():
        raise ClipError("ffmpeg finished but no output file was created")

    result = probe(ffprobe, output)
    size_mb = output.stat().st_size / (1024 * 1024)
    print(f"done: {output}")
    print(f"  duration: {format_time(result.duration)}  (requested {format_time(requested)})")
    print(f"  size:     {size_mb:.1f} MB")


if __name__ == "__main__":
    sys.exit(main())
