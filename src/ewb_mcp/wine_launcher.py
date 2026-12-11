"""Cross-platform launcher and environment manager for EWB 5.12.

Linux
-----
Electronics Workbench 5.12 (1998 Win32 MDI app) spawns floating toolbars, parts
bins, and virtual instrument windows.  On tiling Wayland compositors like
Hyprland, Wine exposes each child/tool window separately, causing panels to
scatter, tile, and lose focus.  Running ``WEWB32.EXE`` inside an isolated Wine
Virtual Desktop (``wine explorer /desktop=EWB512,<WxH>``) keeps the entire EWB
workspace inside a single clean window while fixing Win98 compatibility,
``EWBFNT.FON``, and DLL overrides.

Windows 10/11
-------------
``WEWB32.EXE`` runs natively; no Wine is involved.  ``ensure_prefix`` only
creates a small state directory, verifies the installation, and can optionally
apply the ``WIN98`` application-compatibility shim (used by ``ewb-launch
setup``) so the 1998 UI behaves on modern Windows.
"""

from __future__ import annotations

import argparse
import dataclasses
import importlib.util
import os
import pathlib
import platform
import shutil
import subprocess
import sys
import tempfile
from typing import Literal

from ewb_mcp.paths import (
    IS_WINDOWS,
    default_ewb_dir,
    default_prefix_dir,
    find_imagemagick,
    image_magick_hint,
)

DEFAULT_EWB_DIR = default_ewb_dir()
DEFAULT_PREFIX_DIR = default_prefix_dir()
DEFAULT_DESKTOP_NAME = "EWB512"

# EWB 5.12 ignores command-line arguments.  On start it opens the file named
# ``Files.ewb`` from its current working directory; if that file is missing it
# pops a modal "Could not open file" box that blocks every later File->Open
# command.  Staging the circuit under that exact name is the only reliable way
# to open a file without GUI automation.
LIVE_SUBDIR = "live"
LIVE_DOCUMENT = "Files.ewb"
DEFAULT_RESOLUTION = "1280x960"
MARKER_FILE = ".ewb_mcp_prefix_v1"

#: Windows AppCompat layer applied by ``ewb-launch setup`` on Windows.
WINDOWS_COMPAT_LAYER = "WIN98"

WindowMode = Literal["visible", "headless"]


@dataclasses.dataclass
class WineConfig:
    """Installation + runtime configuration for EWB 5.12.

    The name is kept for backwards compatibility with the upstream project;
    on Windows the ``wineprefix`` field simply points at a state directory.
    """

    ewb_dir: pathlib.Path = DEFAULT_EWB_DIR
    wineprefix: pathlib.Path = DEFAULT_PREFIX_DIR
    desktop_name: str = DEFAULT_DESKTOP_NAME
    resolution: str = DEFAULT_RESOLUTION
    win_version: str = "win98"

    @classmethod
    def from_env(cls) -> "WineConfig":
        ewb_dir = pathlib.Path(os.environ.get("EWB_DIR", str(default_ewb_dir()))).expanduser()
        prefix = pathlib.Path(
            os.environ.get("EWB_STATE_DIR")
            or os.environ.get("EWB_WINEPREFIX")
            or str(default_prefix_dir())
        ).expanduser()
        resolution = os.environ.get("EWB_RESOLUTION", DEFAULT_RESOLUTION)
        return cls(ewb_dir=ewb_dir, wineprefix=prefix, resolution=resolution)

    @property
    def wewb_exe(self) -> pathlib.Path:
        return self.ewb_dir / "WEWB32.EXE"

    @property
    def font_file(self) -> pathlib.Path:
        return self.ewb_dir / "EWBFNT.FON"

    @property
    def models_dir(self) -> pathlib.Path:
        return self.ewb_dir / "MODELS"

    @property
    def marker_path(self) -> pathlib.Path:
        return self.wineprefix / MARKER_FILE

    def base_env(self) -> dict[str, str]:
        env = os.environ.copy()
        if IS_WINDOWS:
            return env

        env["WINEPREFIX"] = str(self.wineprefix)
        # Suppress noisy fixme logs by default unless user explicitly set WINEDEBUG.
        env.setdefault("WINEDEBUG", "-all")
        # Use bundled 1997 MFC42/MSVCRT shipped next to WEWB32.EXE when available.
        env["WINEDLLOVERRIDES"] = "mfc42,msvcrt=n,b;winemenubuilder.exe=d"
        # Ensure Wine runs under XWayland/X11 when DISPLAY is set (virtual desktop is
        # rock-solid under X11/XWayland and works identically under xvfb-run).
        if env.get("DISPLAY"):
            env.pop("WAYLAND_DISPLAY", None)
        return env


# ---------------------------------------------------------------------------
# Linux: Wine Virtual Desktop prefix management
# ---------------------------------------------------------------------------

def _build_prefix_reg(cfg: WineConfig) -> str:
    """Build a .reg file applying Win98 compat, Virtual Desktop, and EWBFNT.FON."""
    return (
        "Windows Registry Editor Version 5.00\r\n"
        "\r\n"
        "[HKEY_CURRENT_USER\\Software\\Wine]\r\n"
        f'"Version"="{cfg.win_version}"\r\n'
        "\r\n"
        "[HKEY_CURRENT_USER\\Software\\Wine\\AppDefaults\\WEWB32.EXE]\r\n"
        f'"Version"="{cfg.win_version}"\r\n'
        "\r\n"
        "[HKEY_CURRENT_USER\\Software\\Wine\\Explorer]\r\n"
        f'"Desktop"="{cfg.desktop_name}"\r\n'
        "\r\n"
        "[HKEY_CURRENT_USER\\Software\\Wine\\Explorer\\Desktops]\r\n"
        f'"{cfg.desktop_name}"="{cfg.resolution}"\r\n'
        "\r\n"
        "[HKEY_CURRENT_USER\\Software\\Wine\\X11 Driver]\r\n"
        '"Managed"="Y"\r\n'
        '"Decorated"="Y"\r\n'
        '"GrabPointer"="N"\r\n'
        "\r\n"
        "[HKEY_LOCAL_MACHINE\\Software\\Microsoft\\Windows NT\\CurrentVersion\\Fonts]\r\n"
        '"Electronics Workbench Font"="EWBFNT.FON"\r\n'
    )


def _ensure_wine_prefix(cfg: WineConfig, force: bool) -> pathlib.Path:
    wine = shutil.which("wine")
    if not wine:
        raise RuntimeError(
            "`wine` binary not found in PATH. Install it (e.g. `sudo pacman -S wine`) "
            "or set EWB_DIR and run the server on Windows where EWB runs natively."
        )

    if cfg.marker_path.exists() and not force:
        return cfg.wineprefix

    cfg.wineprefix.mkdir(parents=True, exist_ok=True)
    env = cfg.base_env()
    # Prevent wineboot from popping up GUI prompts during headless setup.
    env["DISPLAY"] = ""

    subprocess.run([wine, "wineboot", "--init"], env=env, check=True)

    # Install EWB's custom bitmap schematic font into the prefix.
    fonts_dir = cfg.wineprefix / "drive_c" / "windows" / "Fonts"
    fonts_dir.mkdir(parents=True, exist_ok=True)
    if cfg.font_file.exists():
        shutil.copy2(cfg.font_file, fonts_dir / "EWBFNT.FON")

    reg_content = _build_prefix_reg(cfg)
    with tempfile.NamedTemporaryFile("w", suffix=".reg", delete=False, encoding="ascii") as tf:
        tf.write(reg_content)
        reg_path = pathlib.Path(tf.name)
    try:
        subprocess.run([wine, "regedit", str(reg_path)], env=env, check=True)
    finally:
        reg_path.unlink(missing_ok=True)

    # Flush wineserver so registry writes hit disk cleanly before returning.
    wineserver = shutil.which("wineserver")
    if wineserver:
        subprocess.run([wineserver, "-w"], env=env, check=False)

    cfg.marker_path.write_text(
        f"ewb_dir={cfg.ewb_dir}\nresolution={cfg.resolution}\nwin_version={cfg.win_version}\n",
        encoding="utf-8",
    )
    return cfg.wineprefix


# ---------------------------------------------------------------------------
# Windows: native installation checks + optional Win98 compatibility shim
# ---------------------------------------------------------------------------

def apply_windows_compat(cfg: WineConfig, layer: str = WINDOWS_COMPAT_LAYER) -> bool:
    """Register a per-user AppCompat layer for ``WEWB32.EXE`` (e.g. ``WIN98``).

    Returns ``True`` on success.  This is a per-user registry write and can be
    reverted from *Properties → Compatibility* in Explorer.
    """
    if not IS_WINDOWS:
        raise RuntimeError("Windows compatibility flags are only available on Windows.")

    import winreg

    exe = str(cfg.wewb_exe.resolve())
    key_path = r"Software\Microsoft\Windows NT\CurrentVersion\AppCompatFlags\Layers"
    try:
        with winreg.CreateKeyEx(
            winreg.HKEY_CURRENT_USER, key_path, 0, winreg.KEY_SET_VALUE
        ) as key:
            winreg.SetValueEx(key, exe, 0, winreg.REG_SZ, f"~ {layer}")
        return True
    except OSError:
        return False


def _ensure_windows_install(cfg: WineConfig, force: bool, compat: bool) -> pathlib.Path:
    if not cfg.wewb_exe.exists():
        raise FileNotFoundError(
            f"WEWB32.EXE not found at {cfg.wewb_exe}. "
            "Set the EWB_DIR environment variable to your EWB512 folder."
        )

    cfg.wineprefix.mkdir(parents=True, exist_ok=True)

    if compat and (force or not cfg.marker_path.exists()):
        apply_windows_compat(cfg)

    if force or not cfg.marker_path.exists():
        cfg.marker_path.write_text(
            "platform=windows\n"
            f"ewb_dir={cfg.ewb_dir}\n"
            f"resolution={cfg.resolution}\n"
            f"compat={WINDOWS_COMPAT_LAYER if compat else 'none'}\n",
            encoding="utf-8",
        )
    return cfg.wineprefix


def ensure_prefix(
    cfg: WineConfig,
    force: bool = False,
    compat: bool | None = None,
) -> pathlib.Path:
    """Prepare the runtime environment for EWB 5.12.

    * Linux: initialise/configure the dedicated Wine prefix.
    * Windows: verify the installation and (optionally) apply the Win98
      compatibility layer.  No Wine prefix is created.

    ``compat`` defaults to ``False`` for normal launches and ``True`` for the
    explicit ``ewb-launch setup`` command on Windows.
    """
    if IS_WINDOWS:
        return _ensure_windows_install(cfg, force=force, compat=bool(compat))
    return _ensure_wine_prefix(cfg, force=force)


def _to_windows_path(path: pathlib.Path, cfg: WineConfig) -> str:
    """Convert a host path to a path WEWB32.EXE can open."""
    resolved = path.expanduser().resolve()
    if IS_WINDOWS:
        return str(resolved)

    winepath = shutil.which("winepath")
    if winepath and cfg.wineprefix.exists():
        env = cfg.base_env()
        env["DISPLAY"] = ""
        res = subprocess.run(
            [winepath, "-w", str(resolved)],
            env=env,
            capture_output=True,
            text=True,
            check=False,
        )
        if res.returncode == 0 and res.stdout.strip():
            return res.stdout.strip()
    # Deterministic fallback: Wine always maps root '/' to Z:\
    return "Z:" + str(resolved).replace("/", "\\")


def linux_to_wine_path(path: pathlib.Path, cfg: WineConfig) -> str:
    """Convert an absolute host path to a Windows path inside the Wine prefix.

    Kept under its historical name; on Windows this is a plain identity
    conversion (absolute ``str`` path).
    """
    return _to_windows_path(path, cfg)


def build_launch_command(
    cfg: WineConfig,
    circuit_path: pathlib.Path | None = None,
    mode: WindowMode = "visible",
) -> list[str]:
    """Build the command vector to launch EWB 5.12."""
    if IS_WINDOWS:
        if mode == "headless":
            raise RuntimeError(
                "Headless/background EWB mode is not supported on Windows. "
                "Use mode='visible' (the app runs natively and can be minimised)."
            )
        cmd = [str(cfg.wewb_exe.expanduser().resolve())]
        # EWB 5.12 ignores command-line arguments.  Callers stage the circuit
        # as ``Files.ewb`` in the launch directory instead (see
        # :func:`stage_windows_circuit`).
        return cmd

    wine = shutil.which("wine") or "wine"
    wewb_win = linux_to_wine_path(cfg.wewb_exe, cfg)
    cmd = [
        wine,
        "explorer",
        f"/desktop={cfg.desktop_name},{cfg.resolution}",
        wewb_win,
    ]
    if circuit_path is not None:
        cmd.append(linux_to_wine_path(circuit_path, cfg))

    if mode == "headless":
        xvfb = shutil.which("xvfb-run")
        if not xvfb:
            raise RuntimeError(
                "`xvfb-run` is required for headless/background EWB mode. "
                "Install it with: sudo pacman -S xorg-server-xvfb"
            )
        w, h = cfg.resolution.lower().split("x", 1)
        cmd = [xvfb, "-a", "-s", f"-screen 0 {w}x{h}x24", *cmd]

    return cmd


def windows_live_dir(cfg: WineConfig) -> pathlib.Path:
    """Return a directory EWB can safely open ``Files.ewb`` from.

    EWB 5.12 is an ANSI Win32 application, so prefer an ASCII-only path even
    when the configured state directory contains non-ASCII characters.
    """
    public_dir = pathlib.Path(os.environ.get("PUBLIC", r"C:\Users\Public"))
    candidates = [
        cfg.wineprefix / LIVE_SUBDIR,
        public_dir / "Documents" / "ewb-mcp" / LIVE_SUBDIR,
    ]
    for candidate in candidates:
        if str(candidate).isascii():
            return candidate
    return candidates[-1]


def stage_windows_circuit(
    cfg: WineConfig,
    circuit_path: str | pathlib.Path,
) -> tuple[pathlib.Path, pathlib.Path]:
    """Copy a circuit to the startup document EWB opens on Windows.

    Returns ``(live_dir, staged_file)``.  Launch EWB with ``cwd=live_dir`` and
    no arguments; it will open the staged copy on startup.
    """
    live_dir = windows_live_dir(cfg)
    live_dir.mkdir(parents=True, exist_ok=True)
    staged = live_dir / LIVE_DOCUMENT
    shutil.copyfile(pathlib.Path(circuit_path), staged)
    return live_dir, staged


def launch_ewb(
    cfg: WineConfig,
    circuit_path: pathlib.Path | None = None,
    mode: WindowMode = "visible",
    wait: bool = False,
) -> subprocess.Popen[bytes]:
    """Launch EWB 5.12 (natively on Windows, inside Wine on Linux)."""
    if not cfg.wewb_exe.exists():
        raise FileNotFoundError(
            f"WEWB32.EXE not found at {cfg.wewb_exe}. "
            "Set EWB_DIR to your EWB512 folder."
        )
    if circuit_path is not None and not circuit_path.exists():
        raise FileNotFoundError(f"Circuit file not found: {circuit_path}")

    ensure_prefix(cfg)
    cmd = build_launch_command(cfg, circuit_path=circuit_path, mode=mode)
    env = cfg.base_env()

    cwd = cfg.ewb_dir
    if IS_WINDOWS and circuit_path is not None:
        # EWB ignores argv; it opens ./Files.ewb from its working directory.
        cwd, _ = stage_windows_circuit(cfg, circuit_path)

    proc = subprocess.Popen(cmd, cwd=str(cwd), env=env)
    if wait:
        proc.wait()
    return proc


# ---------------------------------------------------------------------------
# Diagnostics
# ---------------------------------------------------------------------------

def _windows_version_string() -> str:
    try:
        v = sys.getwindowsversion()  # type: ignore[attr-defined]
        return f"Windows {v.major}.{v.minor} build {v.build}"
    except Exception:  # pragma: no cover - non-Windows / exotic Python
        return platform.platform()


def _module_available(name: str) -> bool:
    try:
        return importlib.util.find_spec(name) is not None
    except (ImportError, ValueError):  # pragma: no cover - broken environments
        return False


def _run_doctor_windows(cfg: WineConfig) -> dict[str, object]:
    checks: list[tuple[str, bool, str]] = []

    version = _windows_version_string()
    try:
        v = sys.getwindowsversion()  # type: ignore[attr-defined]
        win_ok = (v.major, v.minor) >= (10, 0)
    except Exception:  # pragma: no cover
        win_ok = False
    checks.append(("Windows 10/11", win_ok, version))

    wewb_ok = cfg.wewb_exe.exists()
    checks.append(
        ("EWB512 WEWB32.EXE", wewb_ok, str(cfg.wewb_exe) if wewb_ok else f"MISSING at {cfg.wewb_exe} (set EWB_DIR)")
    )

    font_ok = cfg.font_file.exists()
    checks.append(
        ("EWBFNT.FON", font_ok, str(cfg.font_file) if font_ok else f"MISSING at {cfg.font_file}")
    )

    models_ok = cfg.models_dir.exists()
    lib_count = (
        len(list(cfg.models_dir.rglob("*.LIB"))) if models_ok else 0
    )
    checks.append(
        (
            "MODELS/ SPICE library",
            models_ok and lib_count > 0,
            f"{lib_count} .LIB files under {cfg.models_dir}" if models_ok else f"MISSING at {cfg.models_dir}",
        )
    )

    py_ok = sys.version_info >= (3, 10)
    checks.append(("Python 3.10+", py_ok, platform.python_version()))

    ngspice = shutil.which("ngspice")
    checks.append(
        (
            "ngspice (optional)",
            bool(ngspice),
            ngspice or "Not installed -> install from https://ngspice.sourceforge.io/ or winget",
        )
    )

    pillow_ok = _module_available("PIL")
    checks.append(
        (
            "Pillow (optional, PNG crop)",
            pillow_ok,
            "available" if pillow_ok else "Not installed -> pip install pillow",
        )
    )

    magick = find_imagemagick()
    checks.append(
        (
            "ImageMagick (optional, PNG export)",
            bool(magick),
            magick or f"Not installed -> {image_magick_hint()}",
        )
    )

    try:
        from ewb_mcp.win_gui import find_ewb_window

        running = find_ewb_window() is not None
        detail = "running" if running else "not running"
    except Exception as exc:  # pragma: no cover - defensive
        running = False
        detail = f"unavailable: {exc}"
    checks.append(("WEWB32.EXE process/window", True, detail))

    return {
        "platform": "windows",
        "ewb_dir": str(cfg.ewb_dir),
        "wineprefix": str(cfg.wineprefix),
        "state_dir": str(cfg.wineprefix),
        "resolution": cfg.resolution,
        "checks": [{"name": n, "ok": ok, "detail": d} for n, ok, d in checks],
    }


def _run_doctor_linux(cfg: WineConfig) -> dict[str, object]:
    checks: list[tuple[str, bool, str]] = []

    wine = shutil.which("wine")
    checks.append(("wine", bool(wine), wine or "MISSING -> sudo pacman -S wine"))

    wewb_ok = cfg.wewb_exe.exists()
    checks.append(
        ("EWB512 WEWB32.EXE", wewb_ok, str(cfg.wewb_exe) if wewb_ok else f"MISSING at {cfg.wewb_exe}")
    )

    font_ok = cfg.font_file.exists()
    checks.append(
        ("EWBFNT.FON", font_ok, str(cfg.font_file) if font_ok else f"MISSING at {cfg.font_file}")
    )

    prefix_ok = cfg.marker_path.exists()
    checks.append(
        (
            "Dedicated Wine prefix",
            prefix_ok,
            str(cfg.wineprefix) if prefix_ok else "Not initialized yet -> run `ewb-launch setup`",
        )
    )

    ngspice = shutil.which("ngspice")
    checks.append(
        (
            "ngspice (optional, Stage 3)",
            bool(ngspice),
            ngspice or "Not installed -> sudo pacman -S ngspice",
        )
    )

    xvfb = shutil.which("xvfb-run")
    checks.append(
        (
            "xvfb-run (optional, headless mode)",
            bool(xvfb),
            xvfb or "Not installed -> sudo pacman -S xorg-server-xvfb",
        )
    )

    hyprctl = shutil.which("hyprctl")
    grim = shutil.which("grim")
    checks.append(("hyprctl", bool(hyprctl), hyprctl or "Not detected (non-Hyprland session)"))
    checks.append(("grim", bool(grim), grim or "Not installed -> sudo pacman -S grim"))

    return {
        "platform": "linux",
        "ewb_dir": str(cfg.ewb_dir),
        "wineprefix": str(cfg.wineprefix),
        "state_dir": str(cfg.wineprefix),
        "resolution": cfg.resolution,
        "checks": [{"name": n, "ok": ok, "detail": d} for n, ok, d in checks],
    }


def run_doctor(cfg: WineConfig) -> dict[str, object]:
    """Inspect system environment and return diagnostic status report."""
    if IS_WINDOWS:
        return _run_doctor_windows(cfg)
    return _run_doctor_linux(cfg)


# ---------------------------------------------------------------------------
# CLI
# ---------------------------------------------------------------------------

def _print_doctor(report: dict[str, object], cfg: WineConfig) -> None:
    print(f"PLATFORM:   {report.get('platform', 'unknown')}")
    print(f"EWB_DIR:    {report['ewb_dir']}")
    print(f"STATE_DIR:  {report['state_dir']}")
    if not IS_WINDOWS:
        print(f"DESKTOP:    {cfg.desktop_name} ({report['resolution']})")
    print("-" * 64)
    for item in report["checks"]:  # type: ignore[union-attr]
        mark = "OK  " if item["ok"] else "WARN"
        print(f"[{mark}] {item['name']:36s} {item['detail']}")


def main(argv: list[str] | None = None) -> int:
    cfg = WineConfig.from_env()
    parser = argparse.ArgumentParser(
        prog="ewb-launch",
        description=(
            "Manage the EWB 5.12 runtime environment and launch it: native on "
            "Windows, Wine Virtual Desktop on Linux."
        ),
    )
    parser.add_argument("--ewb-dir", type=pathlib.Path, default=cfg.ewb_dir)
    parser.add_argument(
        "--prefix",
        type=pathlib.Path,
        default=cfg.wineprefix,
        help="Wine prefix (Linux) or state directory (Windows)",
    )
    parser.add_argument("--resolution", default=cfg.resolution, help="Virtual desktop WxH (default 1280x960)")

    sub = parser.add_subparsers(dest="cmd")

    p_setup = sub.add_parser("setup", help="Initialise the runtime environment (Wine prefix or Windows state dir)")
    p_setup.add_argument("--force", action="store_true", help="Re-apply registry/font/compat settings")
    p_setup.add_argument(
        "--no-compat",
        action="store_true",
        help="Windows only: skip the Win98 AppCompat registry flag",
    )

    p_open = sub.add_parser("open", help="Launch EWB 5.12 (optionally opening a .ewb circuit)")
    p_open.add_argument("circuit", nargs="?", type=pathlib.Path, help="Optional .ewb file to open")
    p_open.add_argument("--mode", choices=("visible", "headless"), default="visible")
    p_open.add_argument("--wait", action="store_true", help="Wait for EWB process to exit")

    sub.add_parser(
        "doctor",
        help=(
            "Check the EWB install and optional tools (Wine/Hyprland on Linux, "
            "Pillow/ImageMagick/ngspice on Windows)"
        ),
    )

    args = parser.parse_args(argv)
    cfg = WineConfig(ewb_dir=args.ewb_dir, wineprefix=args.prefix, resolution=args.resolution)

    cmd = args.cmd or "open"
    if cmd == "setup":
        compat = (not args.no_compat) if IS_WINDOWS else None
        prefix = ensure_prefix(cfg, force=getattr(args, "force", False), compat=compat)
        if IS_WINDOWS:
            print(
                f"EWB 5.12 runtime ready: {prefix} "
                f"(compat={WINDOWS_COMPAT_LAYER if compat else 'none'})"
            )
        else:
            print(
                f"Wine Virtual Desktop prefix ready: {prefix} "
                f"({cfg.desktop_name}, {cfg.resolution}, {cfg.win_version})"
            )
        return 0

    if cmd == "doctor":
        report = run_doctor(cfg)
        _print_doctor(report, cfg)
        return 0

    if cmd == "open":
        circuit = getattr(args, "circuit", None)
        mode = getattr(args, "mode", "visible")
        wait = getattr(args, "wait", False)
        proc = launch_ewb(cfg, circuit_path=circuit, mode=mode, wait=wait)
        if not wait:
            print(
                f"Launched EWB 5.12 (pid={proc.pid}, mode={mode}, "
                f"platform={'windows' if IS_WINDOWS else 'linux'})"
            )
        return proc.returncode if wait and proc.returncode is not None else 0

    return 1


if __name__ == "__main__":
    raise SystemExit(main())
