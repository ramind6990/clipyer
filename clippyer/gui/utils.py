"""Small formatting/output helpers shared by GUI modules."""

from __future__ import annotations

from clippyer.core import format_time


def fmt_ms(ms: float) -> str:
    """Format milliseconds like format_time (MM:SS.mmm / H:MM:SS.mmm)."""
    return format_time(max(0.0, ms / 1000.0))


def stderr_tail(text: str, lines: int = 15) -> str:
    return "\n".join(text.strip().splitlines()[-lines:])
