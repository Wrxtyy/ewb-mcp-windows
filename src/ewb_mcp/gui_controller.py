"""Live EWB 5.12 GUI controller and screenshot capture.

Two backends share one public API:

* **Linux** — EWB runs inside an isolated Wine Virtual Desktop.  Visible mode
  discovers geometry via ``hyprctl clients -j``, sends shortcuts with
  ``hyprctl dispatch sendshortcut`` and captures windows via ``grim -g``.
  Headless mode uses ``Xvfb`` + ImageMagick ``import``.
* **Windows 10/11** — EWB runs natively.  Window discovery, foreground
  activation, keyboard injection and screenshots are implemented with
  ``ctypes``/Win32 in :mod:`ewb_mcp.win_gui` (no Wine, Hyprland or Xvfb).

Screenshot cropping works through ImageMagick when available and falls back to
Pillow; if neither is installed the uncropped PNG is returned.
"""

from __future__ import annotations

import json
import os
import pathlib
import shutil
import subprocess
import time
from typing import Any, Literal

from ewb_mcp.paths import IS_WINDOWS, find_imagemagick
from ewb_mcp.wine_launcher import (
    WineConfig,
    WindowMode,
    ensure_prefix,
    linux_to_wine_path,
    stage_windows_circuit,
)

CropMode = Literal["circuit", "canvas", "full"]

# EWB 5.12 Win98 layout chrome margins (verified on 1280x960 Wine desktop).
CHROME_LEFT = 8
CHROME_TOP = 118
CHROME_RIGHT = 84
CHROME_BOTTOM = 84


# ---------------------------------------------------------------------------
# Screenshot cropping
# ---------------------------------------------------------------------------

def _crop_with_imagemagick(
    png_path: pathlib.Path,
    *,
    crop: CropMode,
    padding: int,
    border: int,
) -> bool:
    magick = find_imagemagick()
    if not magick:
        return False

    is_magick = pathlib.Path(magick).stem.lower() == "magick"
    id_cmd = (
        [magick, "identify", "-format", "%w %h", str(png_path)]
        if is_magick
        else ["identify", "-format", "%w %h", str(png_path)]
    )
    proc = subprocess.run(id_cmd, capture_output=True, text=True, check=False)
    if proc.returncode != 0 or len(proc.stdout.strip().split()) != 2:
        return False
    try:
        w, h = map(int, proc.stdout.strip().split())
    except ValueError:
        return False

    if w < 300 or h < 300:
        return False

    cw = max(100, w - CHROME_LEFT - CHROME_RIGHT)
    ch = max(100, h - CHROME_TOP - CHROME_BOTTOM)

    tmp_canvas = png_path.with_suffix(".canvas.png")
    try:
        subprocess.run(
            [magick, str(png_path), "-crop", f"{cw}x{ch}+{CHROME_LEFT}+{CHROME_TOP}", "+repage", str(tmp_canvas)],
            check=True,
            capture_output=True,
        )
        if crop == "canvas":
            tmp_canvas.replace(png_path)
            return True

        cmd = [magick, str(tmp_canvas), "-fuzz", "5%", "-trim", "+repage"]
        if padding > 0:
            cmd.extend(["-bordercolor", "white", "-border", f"{int(padding)}x{int(padding)}"])
        if border > 0:
            cmd.extend(["-bordercolor", "#111111", "-border", f"{int(border)}x{int(border)}"])
        cmd.append(str(png_path))
        res = subprocess.run(cmd, capture_output=True, text=True, check=False)
        if res.returncode != 0:
            # Blank white canvas fallback: keep clean canvas
            tmp_canvas.replace(png_path)
        return True
    finally:
        tmp_canvas.unlink(missing_ok=True)


def _crop_with_pillow(
    png_path: pathlib.Path,
    *,
    crop: CropMode,
    padding: int,
    border: int,
) -> bool:
    try:
        from PIL import Image, ImageChops, ImageOps
    except Exception:
        return False

    try:
        with Image.open(png_path) as opened:
            image = opened.convert("RGBA")
    except Exception:
        return False

    w, h = image.size
    if w < 300 or h < 300:
        return False

    cw = max(100, w - CHROME_LEFT - CHROME_RIGHT)
    ch = max(100, h - CHROME_TOP - CHROME_BOTTOM)
    canvas = image.crop((CHROME_LEFT, CHROME_TOP, CHROME_LEFT + cw, CHROME_TOP + ch))

    if crop == "canvas":
        canvas.save(png_path)
        return True

    rgb = canvas.convert("RGB")
    white = Image.new("RGB", rgb.size, (255, 255, 255))
    diff = ImageChops.difference(rgb, white).convert("L")
    # ~5% fuzz, matching `magick -fuzz 5% -trim`.
    mask = diff.point(lambda value: 255 if value > 13 else 0)
    bbox = mask.getbbox()
    trimmed = canvas.crop(bbox) if bbox else canvas
    if padding > 0:
        trimmed = ImageOps.expand(trimmed, border=int(padding), fill=(255, 255, 255, 255))
    if border > 0:
        trimmed = ImageOps.expand(trimmed, border=int(border), fill=(17, 17, 17, 255))
    trimmed.save(png_path)
    return True


def crop_ewb_screenshot(
    png_path: pathlib.Path,
    *,
    crop: CropMode = "circuit",
    padding: int = 20,
    border: int = 1,
) -> pathlib.Path:
    """Strip EWB 5.12 UI chrome (menus, toolbars, scrollbars, status bar) and optionally tight-crop the circuit.

    Modes:
      - "full":    keep full EWB 5.12 window untouched (including UI & popup instrument windows).
      - "canvas":  strip menus, toolbars, blue title bar, scrollbars, and status bar.
      - "circuit": strip UI chrome, auto-trim white margins around the drawn schematic,
                   add clean white padding and optional 1px dark frame.

    Uses ImageMagick if present, otherwise Pillow, otherwise returns the file
    unchanged (``crop="full"`` always means untouched).
    """
    if crop == "full":
        return png_path

    if _crop_with_imagemagick(png_path, crop=crop, padding=padding, border=border):
        return png_path
    if _crop_with_pillow(png_path, crop=crop, padding=padding, border=border):
        return png_path
    return png_path


class EWBGuiError(RuntimeError):
    """Raised when live EWB GUI control or screenshot capture fails."""


# ---------------------------------------------------------------------------
# Linux / Hyprland helpers (kept intact for the Wine workflow)
# ---------------------------------------------------------------------------

def find_hyprland_ewb_window(desktop_name: str = "EWB512") -> dict[str, Any] | None:
    """Locate the EWB Wine Virtual Desktop window via `hyprctl clients -j`."""
    hyprctl = shutil.which("hyprctl")
    if not hyprctl:
        return None
    proc = subprocess.run(
        [hyprctl, "clients", "-j"],
        capture_output=True,
        text=True,
        check=False,
    )
    if proc.returncode != 0 or not proc.stdout.strip():
        return None
    try:
        clients = json.loads(proc.stdout)
    except json.JSONDecodeError:
        return None

    target_lower = desktop_name.lower()
    # Prefer exact Virtual Desktop title match first
    for c in clients:
        title = str(c.get("title", "")).lower()
        cls = str(c.get("class", "")).lower()
        if target_lower in title and ("wine" in title or "explorer" in cls):
            return c
    # Fallback: WEWB32 window directly
    for c in clients:
        title = str(c.get("title", "")).lower()
        cls = str(c.get("class", "")).lower()
        if "electronics workbench" in title or "wewb32" in cls:
            return c
    return None


def _active_hyprland_workspace_id() -> int | None:
    hyprctl = shutil.which("hyprctl")
    if not hyprctl:
        return None
    proc = subprocess.run(
        [hyprctl, "activeworkspace", "-j"],
        capture_output=True,
        text=True,
        check=False,
    )
    if proc.returncode != 0 or not proc.stdout.strip():
        return None
    try:
        return int(json.loads(proc.stdout).get("id"))
    except (ValueError, TypeError, json.JSONDecodeError):
        return None


def _pick_free_x_display(start: int = 99) -> int:
    for d in range(start, start + 50):
        if not pathlib.Path(f"/tmp/.X{d}-lock").exists():
            return d
    return start


class EWBGuiController:
    """Manages lifecycle, shortcuts, and screenshots of live EWB 5.12."""

    def __init__(self, cfg: WineConfig | None = None) -> None:
        self.cfg = cfg or WineConfig.from_env()
        self._ewb_proc: subprocess.Popen[bytes] | None = None
        self._xvfb_proc: subprocess.Popen[bytes] | None = None
        self._headless_display: str | None = None
        self._mode: WindowMode = "visible"
        self._current_circuit: pathlib.Path | None = None
        self._win_pid: int | None = None

    # -- window discovery ---------------------------------------------------

    def _find_window(self) -> dict[str, Any] | None:
        if IS_WINDOWS:
            from ewb_mcp.win_gui import find_ewb_window

            return find_ewb_window(pid=self._win_pid)
        return find_hyprland_ewb_window(self.cfg.desktop_name)

    # -- status / lifecycle -------------------------------------------------

    def is_running(self) -> bool:
        if IS_WINDOWS:
            from ewb_mcp.win_gui import pid_alive

            if self._ewb_proc is not None and self._ewb_proc.poll() is None:
                return True
            if self._win_pid and pid_alive(self._win_pid):
                return True
            return self._find_window() is not None

        if self._ewb_proc is not None and self._ewb_proc.poll() is None:
            return True
        if self._mode == "visible" and find_hyprland_ewb_window(self.cfg.desktop_name) is not None:
            return True
        return False

    def status(self) -> dict[str, Any]:
        win = self._find_window()
        return {
            "running": self.is_running(),
            "mode": self._mode,
            "pid": (
                self._ewb_proc.pid
                if self._ewb_proc and self._ewb_proc.poll() is None
                else (self._win_pid if IS_WINDOWS else None)
            ),
            "circuit_path": str(self._current_circuit) if self._current_circuit else None,
            "headless_display": self._headless_display,
            "window": (
                {
                    "address": win.get("address"),
                    "title": win.get("title"),
                    "at": win.get("at"),
                    "size": win.get("size"),
                    "workspace": (win.get("workspace") or {}).get("id"),
                }
                if win
                else None
            ),
        }

    def stop_ewb(self) -> dict[str, Any]:
        """Stop the EWB instance managed by this controller."""
        if IS_WINDOWS:
            from ewb_mcp import win_gui

            win = self._find_window()
            if win is not None:
                win_gui.close_window(int(win["handle"]))
                # Give EWB a moment to close cleanly (and show any save prompt).
                if self._ewb_proc is not None and self._ewb_proc.poll() is None:
                    try:
                        self._ewb_proc.wait(timeout=2.0)
                    except subprocess.TimeoutExpired:
                        pass

            if self._ewb_proc is not None and self._ewb_proc.poll() is None:
                self._ewb_proc.terminate()
                try:
                    self._ewb_proc.wait(timeout=3.0)
                except subprocess.TimeoutExpired:
                    self._ewb_proc.kill()
            self._ewb_proc = None
            self._win_pid = None
            self._headless_display = None

            loc_file = self.cfg.ewb_dir / "ewb1.loc"
            if loc_file.exists():
                loc_file.unlink(missing_ok=True)
            return {"stopped": True}

        # Linux: stop the isolated Wine prefix only (never touches ~/.wine).
        wineserver = shutil.which("wineserver")
        if wineserver and self.cfg.wineprefix.exists():
            env = self.cfg.base_env()
            env["DISPLAY"] = ""
            subprocess.run([wineserver, "-k"], env=env, check=False)

        if self._ewb_proc is not None and self._ewb_proc.poll() is None:
            self._ewb_proc.terminate()
            try:
                self._ewb_proc.wait(timeout=3.0)
            except subprocess.TimeoutExpired:
                self._ewb_proc.kill()
        self._ewb_proc = None

        if self._xvfb_proc is not None and self._xvfb_proc.poll() is None:
            self._xvfb_proc.terminate()
            try:
                self._xvfb_proc.wait(timeout=2.0)
            except subprocess.TimeoutExpired:
                self._xvfb_proc.kill()
        self._xvfb_proc = None
        self._headless_display = None

        # Clean up EWB single-instance lock file if left behind
        loc_file = self.cfg.ewb_dir / "ewb1.loc"
        if loc_file.exists():
            loc_file.unlink(missing_ok=True)

        return {"stopped": True}

    # -- launch -------------------------------------------------------------

    def open_in_ewb(
        self,
        circuit_path: str | pathlib.Path | None = None,
        *,
        mode: WindowMode = "visible",
        restart: bool = True,
        wait_ready_s: float = 8.0,
    ) -> dict[str, Any]:
        """Launch EWB 5.12, optionally opening a `.ewb` file."""
        if not self.cfg.wewb_exe.exists():
            raise EWBGuiError(
                f"WEWB32.EXE not found at {self.cfg.wewb_exe}. "
                "Set the EWB_DIR environment variable to your EWB512 folder."
            )

        cpath: pathlib.Path | None = None
        if circuit_path is None and self._current_circuit is not None:
            # Restart the last circuit instead of launching a blank window.
            circuit_path = self._current_circuit
        if circuit_path is not None:
            cpath = pathlib.Path(circuit_path).expanduser().resolve()
            if not cpath.exists():
                raise EWBGuiError(f"Circuit file not found: {cpath}")

        if restart and self.is_running():
            self.stop_ewb()
            time.sleep(0.3)

        if IS_WINDOWS:
            return self._open_in_ewb_windows(cpath, mode=mode, wait_ready_s=wait_ready_s)

        return self._open_in_ewb_wine(cpath, mode=mode, wait_ready_s=wait_ready_s)

    def _open_in_ewb_windows(
        self,
        cpath: pathlib.Path | None,
        *,
        mode: WindowMode,
        wait_ready_s: float,
    ) -> dict[str, Any]:
        if mode == "headless":
            raise EWBGuiError(
                "Headless/background EWB mode is not supported on Windows. "
                "Use mode='visible' (the window can be minimised)."
            )
        try:
            ensure_prefix(self.cfg)
        except FileNotFoundError as exc:  # pragma: no cover - checked above
            raise EWBGuiError(str(exc)) from exc

        cmd = [str(self.cfg.wewb_exe.expanduser().resolve())]
        cwd = self.cfg.ewb_dir
        staged: pathlib.Path | None = None
        launch_source = cpath
        if launch_source is None:
            # Even a blank session needs a startup document; otherwise EWB pops
            # the modal "Could not open file" box and ignores the menu.
            template = self.cfg.ewb_dir / "UNTITLED.EWB"
            if template.exists():
                launch_source = template
        if launch_source is not None:
            # EWB 5.12 ignores command-line arguments.  It opens ``Files.ewb``
            # from its working directory on startup, so stage the circuit there
            # instead of driving the File->Open dialog (which hangs on a modal
            # "Could not open file" box if the startup file is missing).
            cwd, staged = stage_windows_circuit(self.cfg, launch_source)

        self._mode = mode
        self._current_circuit = cpath
        self._ewb_proc = subprocess.Popen(
            cmd,
            cwd=str(cwd),
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )
        self._win_pid = self._ewb_proc.pid

        deadline = time.monotonic() + wait_ready_s
        while time.monotonic() < deadline:
            if self._find_window() is not None:
                # Give EWB a short beat to finish drawing the loaded circuit.
                time.sleep(0.8)
                break
            if self._ewb_proc.poll() is not None:
                raise EWBGuiError(
                    f"EWB exited prematurely with code {self._ewb_proc.returncode}. "
                    "Check EWB_DIR and that WEWB32.EXE can start on this machine."
                )
            time.sleep(0.25)

        result = self.status()
        if staged is not None and cpath is not None:
            result["document"] = staged.name
            result["staged_copy"] = str(staged)
            result["note"] = (
                "EWB opens the staged copy; save canonical changes with save_circuit."
            )
        return result

    def _open_in_ewb_wine(
        self,
        cpath: pathlib.Path | None,
        *,
        mode: WindowMode,
        wait_ready_s: float,
    ) -> dict[str, Any]:
        ensure_prefix(self.cfg)
        wine = shutil.which("wine")
        if not wine:
            raise EWBGuiError("`wine` not found in PATH.")

        env = self.cfg.base_env()
        self._mode = mode
        self._current_circuit = cpath

        if mode == "headless":
            xvfb_bin = shutil.which("Xvfb")
            if not xvfb_bin:
                raise EWBGuiError(
                    "`Xvfb` is required for headless/background EWB mode. "
                    "Install with: sudo pacman -S xorg-server-xvfb"
                )
            disp_num = _pick_free_x_display()
            disp = f":{disp_num}"
            w, h = self.cfg.resolution.lower().split("x", 1)
            self._xvfb_proc = subprocess.Popen(
                [xvfb_bin, disp, "-screen", "0", f"{w}x{h}x24", "-nolisten", "tcp"],
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
            )
            self._headless_display = disp
            env["DISPLAY"] = disp
            env.pop("WAYLAND_DISPLAY", None)
            time.sleep(0.5)

        wewb_win = linux_to_wine_path(self.cfg.wewb_exe, self.cfg)
        cmd = [
            wine,
            "explorer",
            f"/desktop={self.cfg.desktop_name},{self.cfg.resolution}",
            wewb_win,
        ]
        if cpath is not None:
            cmd.append(linux_to_wine_path(cpath, self.cfg))

        self._ewb_proc = subprocess.Popen(
            cmd,
            cwd=str(self.cfg.ewb_dir),
            env=env,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )

        # Wait for window readiness
        deadline = time.monotonic() + wait_ready_s
        if mode == "visible":
            while time.monotonic() < deadline:
                if find_hyprland_ewb_window(self.cfg.desktop_name) is not None:
                    # Give EWB a short beat to finish drawing the loaded circuit
                    time.sleep(0.8)
                    break
                if self._ewb_proc.poll() is not None:
                    raise EWBGuiError(f"EWB exited prematurely with code {self._ewb_proc.returncode}")
                time.sleep(0.25)
        else:
            time.sleep(min(2.5, wait_ready_s))

        return self.status()

    # -- input --------------------------------------------------------------

    def send_shortcut(self, mods: str, key: str) -> dict[str, Any]:
        """Send a keyboard shortcut directly to the running EWB window.

        Examples:
          - send_shortcut("CTRL", "G")  -> toggle EWB simulation power switch
          - send_shortcut("", "F9")     -> pause/resume simulation
          - send_shortcut("", "space")  -> toggle Space-bound switches
        """
        if IS_WINDOWS:
            from ewb_mcp import win_gui

            win = self._find_window()
            if win is None:
                raise EWBGuiError(
                    "EWB window not found. Launch EWB first via `open_in_ewb`."
                )
            try:
                return win_gui.send_shortcut(mods, key, hwnd=int(win["handle"]))
            except (RuntimeError, ValueError) as exc:
                raise EWBGuiError(str(exc)) from exc

        if self._mode == "visible":
            hyprctl = shutil.which("hyprctl")
            if not hyprctl:
                raise EWBGuiError("`hyprctl` is required to send shortcuts in Hyprland visible mode.")
            win = find_hyprland_ewb_window(self.cfg.desktop_name)
            if not win:
                raise EWBGuiError("EWB Wine Virtual Desktop window not found in Hyprland.")
            addr = win["address"]
            spec = f"{mods},{key},address:{addr}"
            proc = subprocess.run(
                [hyprctl, "dispatch", "sendshortcut", spec],
                capture_output=True,
                text=True,
                check=False,
            )
            if proc.returncode != 0:
                raise EWBGuiError(f"hyprctl sendshortcut failed: {proc.stderr or proc.stdout}")
            return {"sent": True, "shortcut": f"{mods}+{key}" if mods else key, "address": addr}

        # Headless Xvfb fallback via xdotool if installed
        xdotool = shutil.which("xdotool")
        if xdotool and self._headless_display:
            combo = f"{mods.lower()}+{key}" if mods else key
            env = os.environ.copy()
            env["DISPLAY"] = self._headless_display
            subprocess.run([xdotool, "key", combo], env=env, check=True)
            return {"sent": True, "shortcut": combo, "display": self._headless_display}

        raise EWBGuiError(
            "Sending keys in headless Xvfb mode requires `xdotool` (`sudo pacman -S xdotool`)."
        )

    def toggle_simulation(self) -> dict[str, Any]:
        """Toggle EWB 5.12's Activate/Stop power switch (Ctrl+G)."""
        return self.send_shortcut("CTRL", "G")

    def pause_simulation(self) -> dict[str, Any]:
        """Pause or resume EWB 5.12 simulation (F9)."""
        return self.send_shortcut("", "F9")

    # -- screenshots --------------------------------------------------------

    def screenshot_ewb(
        self,
        output_path: str | pathlib.Path,
        *,
        focus_if_hidden: bool = False,
        crop: CropMode = "circuit",
        padding: int = 20,
        border: int = 1,
    ) -> pathlib.Path:
        """Capture a PNG screenshot of EWB 5.12 (cropped to clean circuit by default)."""
        out = pathlib.Path(output_path).expanduser().resolve()
        out.parent.mkdir(parents=True, exist_ok=True)

        if IS_WINDOWS:
            from ewb_mcp import win_gui

            win = self._find_window()
            if win is None:
                raise EWBGuiError(
                    "EWB window not found. Launch EWB first via `open_in_ewb`."
                )
            try:
                if focus_if_hidden:
                    win_gui.bring_to_foreground(int(win["handle"]))
                win_gui.capture_window_png(int(win["handle"]), out)
            except RuntimeError as exc:
                raise EWBGuiError(str(exc)) from exc
            return crop_ewb_screenshot(out, crop=crop, padding=padding, border=border)

        if self._mode == "headless":
            if not self._headless_display:
                raise EWBGuiError("Headless EWB is not running.")
            imp = shutil.which("import")
            if not imp:
                raise EWBGuiError("ImageMagick `import` not found. Install: sudo pacman -S imagemagick")
            env = os.environ.copy()
            env["DISPLAY"] = self._headless_display
            subprocess.run([imp, "-window", "root", str(out)], env=env, check=True)
            return crop_ewb_screenshot(out, crop=crop, padding=padding, border=border)

        # Visible Hyprland mode using `grim -g`
        grim = shutil.which("grim")
        if not grim:
            raise EWBGuiError("`grim` is required for Hyprland screenshots (`sudo pacman -S grim`).")

        win = find_hyprland_ewb_window(self.cfg.desktop_name)
        if not win:
            raise EWBGuiError(
                "EWB Wine Virtual Desktop window not found. Launch EWB first via `open_in_ewb`."
            )

        win_ws = (win.get("workspace") or {}).get("id")
        active_ws = _active_hyprland_workspace_id()
        if win_ws is not None and active_ws is not None and win_ws != active_ws:
            if focus_if_hidden:
                hyprctl = shutil.which("hyprctl")
                if hyprctl:
                    subprocess.run(
                        [hyprctl, "dispatch", "workspace", str(win_ws)],
                        check=False,
                    )
                    time.sleep(0.3)
                    win = find_hyprland_ewb_window(self.cfg.desktop_name) or win
            else:
                raise EWBGuiError(
                    f"EWB window is on Hyprland workspace {win_ws}, while active workspace is {active_ws}. "
                    "Pass focus_if_hidden=True or switch to that workspace to capture it with grim."
                )

        at = win.get("at") or [0, 0]
        size = win.get("size") or [1280, 960]
        geom = f"{int(at[0])},{int(at[1])} {int(size[0])}x{int(size[1])}"
        proc = subprocess.run([grim, "-g", geom, str(out)], capture_output=True, text=True, check=False)
        if proc.returncode != 0:
            raise EWBGuiError(f"`grim` failed ({geom}): {proc.stderr.strip()}")
        return crop_ewb_screenshot(out, crop=crop, padding=padding, border=border)

    def run_in_ewb(
        self,
        circuit_path: str | pathlib.Path | None = None,
        *,
        mode: WindowMode = "visible",
        settle_s: float = 1.5,
        screenshot_path: str | pathlib.Path | None = None,
        crop: CropMode = "circuit",
    ) -> dict[str, Any]:
        """Open a circuit in live EWB, start simulation (Ctrl+G), and optionally take a screenshot."""
        if circuit_path is not None or not self.is_running():
            self.open_in_ewb(circuit_path, mode=mode, restart=True)

        shortcut_res = self.toggle_simulation()
        time.sleep(max(0.1, settle_s))

        result: dict[str, Any] = {
            "status": self.status(),
            "simulation_toggled": shortcut_res,
        }
        if screenshot_path is not None:
            shot = self.screenshot_ewb(screenshot_path, crop=crop)
            result["screenshot_path"] = str(shot)
        return result
