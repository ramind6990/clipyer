"""Application entry point for the ClippYer GUI."""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

from PySide6.QtWidgets import QApplication

from .icons import app_icon
from .main_window import MainWindow
from .menu import install_menu, uninstall_menu


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="clipper_gui.py",
        description=(
            "ClippYer \u2014 play a video, mark cut periods with I/O/M, then press Convert "
            "to join them into one .mp4 (fast keyframe copy, same engine as clip.py)."
        ),
    )
    parser.add_argument("video", nargs="?", type=Path, help="video file to open")
    parser.add_argument(
        "--install-menu", action="store_true",
        help="add 'Open with ClippYer' to the right-click menu (Windows) or Open With list (Linux)",
    )
    parser.add_argument("--uninstall-menu", action="store_true", help="remove the menu entry")
    args = parser.parse_args(argv)

    if args.install_menu:
        return install_menu()
    if args.uninstall_menu:
        return uninstall_menu()

    app = QApplication(sys.argv[:1])
    app.setApplicationName("ClippYer")
    app.setApplicationDisplayName("ClippYer")
    icon = app_icon()
    if not icon.isNull():
        app.setWindowIcon(icon)
    window = MainWindow(args.video)
    window.show()
    return app.exec()
