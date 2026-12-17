#!/usr/bin/env python3
"""Graphical entry point for ClippYer.

Usage:
    python clipper_gui.py [VIDEO]
    python clipper_gui.py --install-menu      # add "Open with ClippYer" menu entry
    python clipper_gui.py --uninstall-menu

The application lives in the ``clippyer`` package:
    clippyer.core      time parsing, probing, cutting and joining (no Qt)
    clippyer.gui       PySide6 window, fullscreen player, workers, menu installer

Dependencies: Python 3.10+, ffmpeg + ffprobe on PATH, PySide6.
"""

from __future__ import annotations

import sys

from clippyer.gui.app import main
from clippyer.gui.constants import HUD_TIMEOUT_MS
from clippyer.gui.fullscreen_window import FullscreenWindow
from clippyer.gui.icons import app_icon, build_ico, ensure_ico
from clippyer.gui.main_window import MainWindow
from clippyer.gui.menu import MENU_LABEL, install_menu, uninstall_menu
from clippyer.gui.timeline import Timeline
from clippyer.gui.video_surface import VideoSurface
from clippyer.gui.workers import ConvertWorker, ProxyWorker

__all__ = [
    "ConvertWorker",
    "FullscreenWindow",
    "HUD_TIMEOUT_MS",
    "MENU_LABEL",
    "MainWindow",
    "ProxyWorker",
    "Timeline",
    "VideoSurface",
    "app_icon",
    "build_ico",
    "ensure_ico",
    "install_menu",
    "main",
    "uninstall_menu",
]

if __name__ == "__main__":
    sys.exit(main())
