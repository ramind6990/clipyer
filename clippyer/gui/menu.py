"""Right-click / Open With integration for Windows and Linux."""

from __future__ import annotations

import os
import shutil
import subprocess
import sys
from pathlib import Path

from ..core import ClipError
from ..paths import GUI_LAUNCHER, ICON_PNG
from .icons import ensure_ico

MENU_LABEL = "Open with ClippYer"

WINDOWS_VIDEO_EXTENSIONS = (
    ".mp4", ".m4v", ".mkv", ".mov", ".avi", ".webm", ".wmv", ".mpg", ".mpeg", ".ts",
)

LINUX_MIME_TYPES = (
    "video/mp4", "video/x-matroska", "video/quicktime", "video/x-msvideo",
    "video/webm", "video/x-ms-wmv", "video/mpeg", "video/mp2t", "video/x-flv",
    "video/3gpp",
)


# ---- Windows registry -----------------------------------------------------


def _windows_menu_command() -> str:
    python = Path(sys.executable)
    pythonw = python.with_name("pythonw.exe")
    interpreter = pythonw if pythonw.is_file() else python
    script = GUI_LAUNCHER.resolve()
    return f'"{interpreter}" "{script}" "%1"'


def _install_windows_menu() -> int:
    import winreg

    command = _windows_menu_command()
    icon_value: str | None = None
    try:
        icon_value = f'"{ensure_ico()}"'
    except ClipError as exc:
        print(f"warning: {exc} -- installing without an icon", file=sys.stderr)

    for ext in WINDOWS_VIDEO_EXTENSIONS:
        base = rf"Software\Classes\SystemFileAssociations\{ext}\shell\Clipper"
        with winreg.CreateKeyEx(winreg.HKEY_CURRENT_USER, base, 0, winreg.KEY_WRITE) as key:
            winreg.SetValueEx(key, "", 0, winreg.REG_SZ, MENU_LABEL)
            if icon_value:
                winreg.SetValueEx(key, "Icon", 0, winreg.REG_SZ, icon_value)
        with winreg.CreateKeyEx(winreg.HKEY_CURRENT_USER, base + r"\command", 0, winreg.KEY_WRITE) as key:
            winreg.SetValueEx(key, "", 0, winreg.REG_SZ, command)

    print(f"Installed '{MENU_LABEL}' for: {', '.join(WINDOWS_VIDEO_EXTENSIONS)}")
    print("Right-click a video file to use it (on Windows 11 it lives under 'Show more options').")
    if icon_value:
        print(f"Icon: {icon_value}")
    print(f"Command: {command}")
    return 0


def _uninstall_windows_menu() -> int:
    import winreg

    removed = 0
    for ext in WINDOWS_VIDEO_EXTENSIONS:
        base = rf"Software\Classes\SystemFileAssociations\{ext}\shell\Clipper"
        for suffix in (r"\command", ""):
            try:
                winreg.DeleteKey(winreg.HKEY_CURRENT_USER, base + suffix)
                removed += 1
            except FileNotFoundError:
                pass
            except OSError as exc:
                print(f"warning: could not remove {base + suffix}: {exc}", file=sys.stderr)

    print(f"Removed '{MENU_LABEL}' menu entries ({removed} registry keys).")
    return 0


# ---- Linux .desktop entries ----------------------------------------------


def _desktop_quote(value: str) -> str:
    escaped = (
        value.replace("\\", "\\\\").replace('"', '\\"').replace("`", "\\`").replace("$", "\\$")
    )
    return f'"{escaped}"'


def _linux_paths() -> tuple[Path, Path]:
    home = Path.home()
    app_entry = home / ".local" / "share" / "applications" / "clipper.desktop"
    kde_service = home / ".local" / "share" / "kio" / "servicemenus" / "clipper.desktop"
    return app_entry, kde_service


def _refresh_linux_caches() -> None:
    db = shutil.which("update-desktop-database")
    if db:
        subprocess.run([db, str(Path.home() / ".local" / "share" / "applications")],
                       capture_output=True, text=True)
    for name in ("kbuildsycoca6", "kbuildsycoca5"):
        tool = shutil.which(name)
        if tool:
            try:
                subprocess.run([tool, "--no-config"], capture_output=True, text=True, timeout=25)
            except (OSError, subprocess.TimeoutExpired):
                pass
            break


def _install_linux_menu() -> int:
    # Do not resolve symlinks here: a venv's python is a symlink and resolving it
    # would lose the venv's PySide6 installation.
    interpreter = os.path.abspath(sys.executable)
    script = str(GUI_LAUNCHER.resolve())
    exec_line = f"{_desktop_quote(interpreter)} {_desktop_quote(script)} %f"
    mime = ";".join(LINUX_MIME_TYPES) + ";"
    icon_value = str(ICON_PNG) if ICON_PNG.is_file() else "media-video"

    app_entry, kde_service = _linux_paths()

    app_entry.parent.mkdir(parents=True, exist_ok=True)
    app_entry.write_text(
        "[Desktop Entry]\n"
        "Type=Application\n"
        f"Name={MENU_LABEL}\n"
        "Comment=Cut time ranges out of a video and join them\n"
        f"Exec={exec_line}\n"
        f"Icon={icon_value}\n"
        "Terminal=false\n"
        "Categories=AudioVideo;Video;\n"
        f"MimeType={mime}\n",
        encoding="utf-8",
    )

    # KDE Dolphin: direct right-click -> Actions entry (best effort; ignored by other DEs).
    kde_service.parent.mkdir(parents=True, exist_ok=True)
    kde_service.write_text(
        "[Desktop Entry]\n"
        "Type=Service\n"
        "ServiceTypes=KonqPopupMenu/Plugin\n"
        f"MimeType={mime}\n"
        "Actions=clipWithClipper;\n"
        "X-KDE-Priority=TopLevel\n"
        "\n"
        "[Desktop Action clipWithClipper]\n"
        f"Name={MENU_LABEL}\n"
        f"Icon={icon_value}\n"
        f"Exec={exec_line}\n",
        encoding="utf-8",
    )

    _refresh_linux_caches()
    print(f"Installed '{MENU_LABEL}':")
    print(f"  {app_entry}  (right-click -> Open With; remembered by GNOME Files/Nautilus)")
    print(f"  {kde_service}  (Dolphin: right-click -> Actions)")
    return 0


def _uninstall_linux_menu() -> int:
    app_entry, kde_service = _linux_paths()
    for path in (app_entry, kde_service):
        try:
            path.unlink()
        except FileNotFoundError:
            pass
    _refresh_linux_caches()
    print(f"Removed '{MENU_LABEL}' menu entries.")
    return 0


# ---- platform dispatch ----------------------------------------------------


def install_menu() -> int:
    if sys.platform == "win32":
        return _install_windows_menu()
    if sys.platform.startswith("linux"):
        return _install_linux_menu()
    print("Menu installation is only supported on Windows and Linux.", file=sys.stderr)
    return 1


def uninstall_menu() -> int:
    if sys.platform == "win32":
        return _uninstall_windows_menu()
    if sys.platform.startswith("linux"):
        return _uninstall_linux_menu()
    print("Menu installation is only supported on Windows and Linux.", file=sys.stderr)
    return 1
