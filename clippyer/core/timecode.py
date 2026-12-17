"""Parsing and formatting of timestamps and time ranges."""

from __future__ import annotations

import re
import sys

from .errors import ClipError
from .models import Segment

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
