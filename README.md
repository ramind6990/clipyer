# ClippYer

A small desktop app for cutting time ranges out of a video and joining them into one new
file. You play the video, mark the parts you want to keep (or cut) while watching, and press
**Convert**. Cuts use ffmpeg's fast **keyframe copy** mode (`-c copy`), so exporting is quick
and the quality is untouched.

Two ways to use it:

- **`clipper_gui.py`** — PySide6 GUI: playback, timeline, segment list, fullscreen preview,
  drag & drop, right-click "Open with ClippYer" integration.
- **`clip.py`** — command-line tool with the same cut/join engine (no GUI dependencies).

## Project files

Keep the whole folder together — the top-level scripts are thin entry points and need the
`clippyer/` package next to them:

```text
clipper/
├── clipper_gui.py          GUI entry point (also used by the menu entries)
├── clip.py                 CLI entry point
├── README.md
├── icon/
│   ├── clipper.png         App icon and Linux menu icon
│   └── clipper.ico         Generated on Windows from clipper.png (menu icon)
└── clippyer/
    ├── __init__.py
    ├── paths.py            Locations of the icon files and GUI launcher
    ├── core/               Pure Python + ffmpeg logic (no Qt)
    │   ├── __init__.py     Re-exports the public helpers
    │   ├── errors.py       ClipError
    │   ├── models.py       Segment, VideoInfo
    │   ├── timecode.py     parse_time, format_time, parse_segment
    │   ├── ffmpeg.py       probe, cut/concat commands, concat list writer
    │   └── cli.py          clip.py argument parser and main
    └── gui/                PySide6 desktop application
        ├── __init__.py
        ├── app.py          QApplication setup and argument handling
        ├── constants.py    HUD timeout
        ├── utils.py        fmt_ms, ffmpeg stderr helper
        ├── icons.py        PNG loading, .ico builder, app_icon
        ├── menu.py         Windows registry / Linux .desktop integration
        ├── workers.py      ConvertWorker and ProxyWorker QThreads
        ├── timeline.py     Timeline seek-bar widget
        ├── video_surface.py  Frame-painting video widget for fullscreen
        ├── fullscreen_window.py  Fullscreen window + auto-hiding HUD
        ├── main_window.py  MainWindow state, setup and control updates
        └── mixins/         MainWindow behaviour, grouped by concern
            ├── ui.py       Layout construction
            ├── playback.py Playback, seeking, player signals
            ├── marking.py  Marking segments and the segment list
            ├── conversion.py  Conversion flow and output handling
            ├── fullscreen.py  Fullscreen mode and HUD sync
            ├── sources.py  Opening videos, errors, preview proxy
            └── events.py   Keyboard/mouse/drag-drop/close handling
```

| Top-level file | Purpose |
| --- | --- |
| `clipper_gui.py` | Launches the GUI / menu installer from `clippyer.gui`; also re-exports the main GUI classes for compatibility. |
| `clip.py` | Launches the CLI from `clippyer.core.cli`; also re-exports the core helpers for compatibility. |
| `icon/clipper.png` | App icon and Linux menu icon. **Keep it in `icon/`** (the code also accepts it at the project root as a fallback). |
| `icon/clipper.ico` | Generated automatically on Windows from `clipper.png` (menu icon). |

`clippyer.core` has no Qt dependency and can be used on its own; `clippyer.gui` imports it.

## Requirements

| | Windows | Ubuntu / Linux |
| --- | --- | --- |
| Python | 3.10+ (tested on 3.14) | 3.10+ |
| GUI toolkit | `PySide6` (pip) | `PySide6` (pip in a venv, or apt packages) |
| Video tools | `ffmpeg` + `ffprobe` on `PATH` | `ffmpeg` + `ffprobe` on `PATH` |
| Extra | — | `libxcb-cursor0`, `libxkbcommon-x11-0`, `libegl1`, `libgl1` for Qt on X11 |

`clip.py` needs only Python + ffmpeg; PySide6 is only for the GUI.

---

## Windows

### 1. Install the prerequisites

1. **Python 3.10+** — from [python.org](https://www.python.org/downloads/windows/) (tick
   "Add python.exe to PATH"). Verify:

   ```powershell
   python --version
   ```

2. **PySide6**:

   ```powershell
   python -m pip install --upgrade PySide6
   ```

3. **FFmpeg** (provides `ffmpeg` and `ffprobe`). Either:

   ```powershell
   winget install Gyan.FFmpeg
   ```

   or download a build from [ffmpeg.org](https://ffmpeg.org/download.html), extract it, and
   add its `bin` folder to your `PATH`. Verify in a **new** terminal:

   ```powershell
   ffmpeg -version
   ffprobe -version
   ```

### 2. Put the project somewhere permanent

Copy the whole project folder — for example to `C:\Tools\clipper\` — keeping
`clipper_gui.py`, `clip.py`, the `icon\` folder, and the `clippyer\` package together.

### 3. Install the right-click menu entry (optional)

```powershell
cd C:\Tools\clipper
python clipper_gui.py --install-menu
```

This adds **"Open with ClippYer"** for `.mp4 .m4v .mkv .mov .avi .webm .wmv .mpg .mpeg .ts`
under your user account (no admin rights needed). It also builds `clipper.ico` from
`clipper.png` and uses it as the menu icon.

- On Windows 11 the entry lives under **Show more options** (the classic context menu).
- The menu launches the app with `pythonw.exe`, so no console window appears.
- Remove it again with:

  ```powershell
  python clipper_gui.py --uninstall-menu
  ```

If Explorer still shows an old label or icon, that is the icon cache — the entry itself is
correct.

### 4. Run it

```powershell
python clipper_gui.py
python clipper_gui.py "D:\Videos\movie.mp4"   # open a file directly
```

You can also drag a video file onto the window.

> Re-run `--install-menu` if you move the folder, rename the scripts, or change Python
> installations — the menu command stores absolute paths.

---

## Ubuntu / Linux

### 1. Install the prerequisites

```bash
sudo apt update
sudo apt install -y python3 python3-venv python3-pip ffmpeg \
    libxcb-cursor0 libxkbcommon-x11-0 libegl1 libgl1
```

- `ffmpeg` supplies both `ffmpeg` and `ffprobe` (the proxy/preview fallback also uses
  libx264, which Ubuntu's ffmpeg includes).
- The `libxcb-*`, `libegl1`, and `libgl1` packages are what Qt 6 needs to open a window on
  X11; most desktop installs already have them.

Verify:

```bash
ffmpeg -version
ffprobe -version
```

### 2. Put the project in one folder

Copy the whole project folder — for example to `~/clipper/` — keeping
`clipper_gui.py`, `clip.py`, the `icon/` folder, and the `clippyer/` package together.
`clipper.ico` is Windows-only and is not needed here.

### 3. Create a Python environment

A virtual environment avoids Ubuntu's "externally-managed-environment" error and provides a
recent Qt with a bundled multimedia backend:

```bash
cd ~/clipper
python3 -m venv .venv
source .venv/bin/activate
python -m pip install --upgrade pip PySide6
```

If you prefer distribution packages instead of a venv, the equivalent apt packages are
`python3-pyside6.qtwidgets python3-pyside6.qtmultimedia
python3-pyside6.qtmultimediawidgets` (availability varies by Ubuntu release, so the venv is
the recommended route).

### 4. Run it

```bash
cd ~/clipper
source .venv/bin/activate
python clipper_gui.py
python clipper_gui.py ~/Videos/movie.mp4
```

If Qt fails to start on Wayland, or fullscreen/cursor behaviour looks odd, compare with:

```bash
QT_QPA_PLATFORM=xcb python clipper_gui.py
```

### 5. Install the right-click menu entry (optional)

With the venv activated:

```bash
python clipper_gui.py --install-menu
```

This creates:

- `~/.local/share/applications/clipper.desktop` — registers **"Open with ClippYer"** for the
  common video MIME types, using `clipper.png` as its icon.
  - **GNOME Files (Nautilus):** right-click a video → **Open With → Open With Other
    Application…** → **Open with ClippYer**. It is remembered after the first use.
  - To make it the default for a type: `xdg-mime default clipper.desktop video/mp4`.
- `~/.local/share/kio/servicemenus/clipper.desktop` — on **KDE Dolphin**, right-click →
  **Actions → Open with ClippYer**.

It also refreshes the desktop database and KDE's service cache when those tools are present.

Remove both with:

```bash
python clipper_gui.py --uninstall-menu
```

> The `.desktop` entries store the absolute path to the venv's Python and to the script.
> Re-run `--install-menu` if you move the folder or recreate the venv.

Menu integration is best-effort across desktops: GNOME and KDE are covered, and other file
managers simply fall back to their normal "Open With" handling.

---

## Using the GUI

1. **Open** a video (button, argument, or drag & drop).
2. Move the playhead and mark the parts you want to keep:
   - **I** or **[** — set a start mark
   - **O** or **]** — set an end mark (creates a segment)
   - **M** — toggle: first press sets the start, second press closes the segment
3. The segment list shows every marked range in **join order**. You can:
   - double-click a row to preview just that segment,
   - move rows up/down, remove a row, or clear all,
   - set the selected segment's start/end to the current playhead ("Playhead → start/end").
4. Choose the **Output** file (defaults to `<name>_clipped.mp4` next to the source).
5. Press **Convert**. Progress and the result duration/size are shown when it finishes;
   buttons open the output video or its folder.

### Keyboard shortcuts

| Key | Action |
| --- | --- |
| `Space` | Play / pause (clicking the video does the same) |
| `I` / `[` | Mark segment start |
| `O` / `]` | Mark segment end |
| `M` | Toggle mark (start → end) |
| `Left` / `Right` | Seek −1 s / +1 s (hold `Shift`: −5 s / +5 s) |
| `,` / `.` | Step one frame back / forward |
| `F` | Toggle fullscreen (double-clicking the video also works) |
| `Esc` | Cancel a pending start; **in fullscreen:** leave fullscreen |
| `C` | Cancel a pending start |
| `Delete` / `Backspace` | Remove the selected segment |

### Fullscreen

`F`, the **Fullscreen (F)** button, or a double-click enters a borderless window that shows
**only the video**. Any interaction — a key, mouse movement, or a click — briefly reveals a
HUD with the timeline, playhead, time, status, and hints; it hides again after ~2.2 seconds
and the mouse cursor is hidden while it is gone. All marking and seeking shortcuts work in
fullscreen. `Esc`, `F`, or a double-click leaves fullscreen; Alt+F4 leaves fullscreen
instead of closing the app.

---

## Command line

```bash
python clip.py INPUT OUTPUT START-END [START-END ...]
```

Ranges are joined in the order given. Times accept `SS`, `MM:SS`, or `HH:MM:SS`, with
optional decimals on seconds (`90`, `1:30`, `0:01:30.5`).

```bash
# keep 10s–25s and 1:00–1:10, joined in that order
python clip.py movie.mp4 highlights.mp4 0:10-0:25 1:00-1:10

# print the ffmpeg commands without running them
python clip.py movie.mp4 out.mp4 --dry-run 0:10-0:25

# show every ffmpeg command while running
python clip.py movie.mp4 out.mp4 -v 0:10-0:25
```

The CLI requires only `ffmpeg`/`ffprobe` on `PATH` — no PySide6.

---

## How it works (and what to expect)

- Each marked range is cut with ffmpeg stream copy (`-c copy`) into a temporary part, then
  the parts are concatenated. Nothing is re-encoded, so exports are fast and lossless.
- Because cuts happen on **keyframes**, boundaries can be a few frames early or late, and
  the actual output length can differ slightly from the requested length. This is expected
  in fast copy mode.
- If Qt cannot preview a particular codec/container, the GUI offers to build a temporary
  low-resolution **preview proxy** so you can still mark segments. Cutting and the final
  output always use the original file.
- Output is an `.mp4`; all segments come from the same source, so stream copy + concat stays
  compatible.
- The two top-level scripts are thin entry points; the implementation lives in the
  `clippyer/` package (`core` for the Qt-free engine, `gui` for the desktop app, with
  `gui/mixins` grouping `MainWindow` behaviour). There is no platform-specific logic except
  the menu installer (Windows registry vs. Linux `.desktop` files) and opening the output
  folder. The GUI and fullscreen playback are the same code on Windows and Ubuntu.

## Troubleshooting

| Problem | Fix |
| --- | --- |
| "ffmpeg not found" | Install ffmpeg and make sure `ffmpeg`/`ffprobe` are on `PATH`; reopen the terminal. |
| `ModuleNotFoundError: PySide6` | Install it in the interpreter you launch with (`python -m pip install PySide6`), or activate the venv first. |
| Qt won't start on Ubuntu (X11 plugin error) | `sudo apt install libxcb-cursor0 libxkbcommon-x11-0 libegl1 libgl1`. |
| Black video / preview error | Accept the offered preview-proxy build, or install codec support. Under Wayland try `QT_QPA_PLATFORM=xcb`. |
| Windows menu entry missing | Windows 11 hides it under **Show more options**; re-run `--install-menu`. |
| Old menu label/icon on Windows | Icon cache — the registry entry is already updated. |
| Menu entry does nothing after moving files | Re-run `--install-menu` from the new location. |
