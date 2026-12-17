"""Cut one or more time ranges out of a video and join them into a new file.

Fast keyframe mode: the streams are copied without re-encoding, so cuts snap
to the keyframes around each requested range (typically a few frames of
slack per cut) and audio/video stay in sync.
"""

from __future__ import annotations

import argparse
import subprocess
import sys
import tempfile
from pathlib import Path

from .errors import ClipError
from .ffmpeg import concat_command, cut_command, probe, require_tool, run, write_concat_list
from .timecode import format_time, parse_segment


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
