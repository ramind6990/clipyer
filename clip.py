#!/usr/bin/env python3
"""Command-line entry point for ClippYer.

Usage:
    python clip.py INPUT OUTPUT START-END [START-END ...]

Examples:
    python clip.py in.mp4 out.mp4 0:10-0:25
    python clip.py in.mp4 out.mp4 0:10-0:25 1:30-2:05 1:05.5-1:20
    python clip.py in.mp4 out.mp4 --dry-run 0:10-0:25

The implementation lives in the ``clippyer.core`` package; this script only
keeps ``clip.py`` as the CLI entry point and re-exports the public helpers.
"""

from __future__ import annotations

import sys

from clippyer.core import (
    ClipError,
    Segment,
    VideoInfo,
    concat_command,
    cut_command,
    format_time,
    parse_segment,
    parse_time,
    probe,
    require_tool,
    run,
    write_concat_list,
)
from clippyer.core.cli import build_parser, main

__all__ = [
    "ClipError",
    "Segment",
    "VideoInfo",
    "build_parser",
    "concat_command",
    "cut_command",
    "format_time",
    "main",
    "parse_segment",
    "parse_time",
    "probe",
    "require_tool",
    "run",
    "write_concat_list",
]

if __name__ == "__main__":
    sys.exit(main())
