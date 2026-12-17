"""Platform-independent core: time parsing, probing, cutting and joining.

This subpackage has no Qt dependency and is re-exported by ``clip.py``.
"""

from .errors import ClipError
from .ffmpeg import (
    concat_command,
    cut_command,
    probe,
    require_tool,
    run,
    write_concat_list,
)
from .models import Segment, VideoInfo
from .timecode import format_time, parse_segment, parse_time

__all__ = [
    "ClipError",
    "Segment",
    "VideoInfo",
    "concat_command",
    "cut_command",
    "format_time",
    "parse_segment",
    "parse_time",
    "probe",
    "require_tool",
    "run",
    "write_concat_list",
]
