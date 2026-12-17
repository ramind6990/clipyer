"""Locations of the files that live next to the package (project root)."""

from __future__ import annotations

from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parent.parent

# Icons live in an ``icon/`` folder in the project; fall back to the root if they
# are placed directly next to the scripts.
_ICON_DIR = PROJECT_ROOT / "icon"
ICON_DIR = _ICON_DIR if _ICON_DIR.is_dir() else PROJECT_ROOT
ICON_PNG = ICON_DIR / "clipper.png"
ICON_ICO = ICON_DIR / "clipper.ico"

# The menu entries and shortcuts launch the thin ``clipper_gui.py`` script.
GUI_LAUNCHER = PROJECT_ROOT / "clipper_gui.py"
