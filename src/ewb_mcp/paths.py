"""Cross-platform defaults and helpers shared by the EWB 5.12 tools.

The original project targeted Linux + Wine + Hyprland.  This module centralises
the platform differences so the rest of the code can run unchanged on both
Linux and Windows 10/11:

* On Windows, Electronics Workbench 5.12 runs natively (``WEWB32.EXE`` is a
  32-bit Win32 application), so there is no Wine prefix.
* On Linux we keep the dedicated Wine prefix default that the upstream project
  used.
"""

from __future__ import annotations

import os
import pathlib
import shutil
import sys

IS_WINDOWS = sys.platform == "win32"
IS_LINUX = sys.platform.startswith("linux")


def _first_existing_ewb_dir(candidates: list[pathlib.Path]) -> pathlib.Path | None:
    for candidate in candidates:
        if (candidate / "WEWB32.EXE").is_file():
            return candidate
    return None


def default_ewb_dir() -> pathlib.Path:
    """Return the EWB512 directory, honouring the ``EWB_DIR`` environment variable.

    On Windows we probe a handful of conventional install locations before
    falling back to ``C:\\EWB512``.  The value is resolved lazily so setting
    ``EWB_DIR`` after importing a module still works for new configs.
    """
    env = os.environ.get("EWB_DIR")
    if env:
        return pathlib.Path(env).expanduser()

    if IS_WINDOWS:
        program_files_x86 = pathlib.Path(
            os.environ.get("ProgramFiles(x86)", r"C:\Program Files (x86)")
        )
        program_files = pathlib.Path(os.environ.get("ProgramFiles", r"C:\Program Files"))
        local_appdata = pathlib.Path(os.environ.get("LOCALAPPDATA", str(pathlib.Path.home())))
        user_profile = pathlib.Path(os.environ.get("USERPROFILE", str(pathlib.Path.home())))
        found = _first_existing_ewb_dir(
            [
                program_files_x86 / "EWB512",
                program_files / "EWB512",
                pathlib.Path(r"C:\EWB512"),
                pathlib.Path(r"C:\EWB"),
                pathlib.Path(r"C:\Program Files (x86)\Electronics Workbench"),
                user_profile / "EWB512",
                user_profile / "Downloads" / "EWB512",
                local_appdata / "EWB512",
            ]
        )
        return found or pathlib.Path(r"C:\EWB512")

    return pathlib.Path("/home/vinio666/Projects/EWB512")


def default_state_dir() -> pathlib.Path:
    """Per-user state directory (Wine prefix on Linux, app state on Windows)."""
    if IS_WINDOWS:
        base = os.environ.get("LOCALAPPDATA")
        root = pathlib.Path(base) if base else pathlib.Path.home() / "AppData" / "Local"
        return root / "ewb-mcp"
    return pathlib.Path.home() / ".local" / "share" / "ewb-mcp"


def default_prefix_dir() -> pathlib.Path:
    """Backwards-compatible name for :func:`default_state_dir`.

    Kept as ``*_prefix_dir`` because the public CLI/API/doctor report uses the
    ``wineprefix`` key on Linux.  On Windows the same directory simply stores
    the installation marker and generated artifacts.
    """
    return default_state_dir()


def find_imagemagick() -> str | None:
    """Locate ImageMagick.

    On Windows we deliberately ignore ``convert.exe``: ``C:\\Windows\\System32``
    ships an unrelated FAT-to-NTFS utility with that name.
    """
    magick = shutil.which("magick")
    if magick:
        return magick
    if IS_WINDOWS:
        return None
    return shutil.which("convert")


def find_svg_rasterizer() -> str | None:
    """Return ``rsvg-convert`` when available (used for SVG → PNG)."""
    return shutil.which("rsvg-convert")


def ngspice_install_hint() -> str:
    """Platform-appropriate instructions for installing ngspice."""
    if IS_WINDOWS:
        return (
            "install ngspice for Windows from https://ngspice.sourceforge.io/ "
            "(or `winget install ngspice`) and add ngspice.exe to PATH"
        )
    return "sudo pacman -S ngspice"


def image_magick_hint() -> str:
    if IS_WINDOWS:
        return "winget install ImageMagick.ImageMagick"
    return "sudo pacman -S imagemagick"
