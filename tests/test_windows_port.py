"""Tests for the Windows 10/11 port: paths, launch command, PNG writer, crop fallback."""

from __future__ import annotations

import pathlib
import struct

import pytest

from ewb_mcp import paths
from ewb_mcp.gui_controller import EWBGuiError, EWBGuiController, crop_ewb_screenshot
from ewb_mcp.paths import IS_WINDOWS
from ewb_mcp.win_gui import parse_modifiers, write_png_rgba
from ewb_mcp.wine_launcher import WineConfig, apply_windows_compat


def test_parse_modifiers() -> None:
    assert parse_modifiers("") == set()
    assert parse_modifiers("CTRL") == {"CTRL"}
    assert parse_modifiers("ctrl+shift") == {"CTRL", "SHIFT"}
    assert parse_modifiers("CTRL, ALT") == {"CTRL", "ALT"}
    with pytest.raises(ValueError):
        parse_modifiers("HYPER")


def test_png_writer_roundtrip(tmp_path: pathlib.Path) -> None:
    out = tmp_path / "shot.png"
    rgba = bytes(
        [
            255, 0, 0, 255,
            0, 255, 0, 255,
            0, 0, 255, 255,
            255, 255, 255, 255,
        ]
    )
    write_png_rgba(out, 2, 2, rgba)
    data = out.read_bytes()
    assert data[:8] == b"\x89PNG\r\n\x1a\n"
    assert data[12:16] == b"IHDR"
    width, height = struct.unpack(">II", data[16:24])
    assert (width, height) == (2, 2)


@pytest.mark.skipif(not IS_WINDOWS, reason="convert.exe collision only exists on Windows")
def test_imagemagick_helper_ignores_convert_exe_on_windows(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(
        paths.shutil,
        "which",
        lambda name: r"C:\Windows\System32\convert.exe" if name == "convert" else None,
    )
    assert paths.find_imagemagick() is None


@pytest.mark.skipif(IS_WINDOWS, reason="Windows AppCompat registry is Windows-only")
def test_apply_windows_compat_rejected_on_linux() -> None:
    with pytest.raises(RuntimeError, match="only available on Windows"):
        apply_windows_compat(WineConfig())


@pytest.mark.skipif(not IS_WINDOWS, reason="Native GUI backend is Windows-only")
def test_windows_headless_mode_rejected(tmp_path: pathlib.Path) -> None:
    ewb_dir = tmp_path / "EWB512"
    ewb_dir.mkdir()
    (ewb_dir / "WEWB32.EXE").write_bytes(b"MZ")
    ctrl = EWBGuiController(WineConfig(ewb_dir=ewb_dir, wineprefix=tmp_path / "state"))
    with pytest.raises(EWBGuiError, match="not supported on Windows"):
        ctrl.open_in_ewb(mode="headless", restart=False)


@pytest.mark.skipif(not IS_WINDOWS, reason="Native launch backend is Windows-only")
def test_windows_launch_stages_circuit_as_files_ewb(
    tmp_path: pathlib.Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    ewb_dir = tmp_path / "EWB512"
    ewb_dir.mkdir()
    (ewb_dir / "WEWB32.EXE").write_bytes(b"MZ")
    circuit = tmp_path / "design.ewb"
    circuit.write_bytes(b"CIRCUIT")

    cfg = WineConfig(ewb_dir=ewb_dir, wineprefix=tmp_path / "state")
    ctrl = EWBGuiController(cfg)
    captured: dict[str, object] = {}

    class FakeProc:
        pid = 4242

        def poll(self) -> None:
            return None

    def fake_popen(cmd: list[str], cwd: str | None = None, **kwargs: object) -> FakeProc:
        captured["cmd"] = cmd
        captured["cwd"] = pathlib.Path(cwd or "")
        return FakeProc()

    monkeypatch.setattr("subprocess.Popen", fake_popen)
    monkeypatch.setattr("ewb_mcp.gui_controller.ensure_prefix", lambda cfg: cfg.wineprefix)
    monkeypatch.setattr(
        ctrl, "_find_window", lambda: {"handle": 1, "pid": 4242, "title": "EWB"}
    )

    result = ctrl.open_in_ewb(circuit, restart=False)

    live_dir = pathlib.Path(captured["cwd"])  # type: ignore[arg-type]
    assert live_dir.name == "live"
    assert (live_dir / "Files.ewb").read_bytes() == b"CIRCUIT"
    assert len(captured["cmd"]) == 1  # type: ignore[arg-type]
    assert result["document"] == "Files.ewb"


def test_crop_with_pillow_fallback(
    tmp_path: pathlib.Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    Image = pytest.importorskip("PIL.Image")
    ImageDraw = pytest.importorskip("PIL.ImageDraw")

    img = Image.new("RGB", (1280, 960), "white")
    draw = ImageDraw.Draw(img)
    draw.rectangle([0, 0, 1280, 115], fill="#808080")
    draw.rectangle([0, 880, 1280, 960], fill="#808080")
    draw.rectangle([300, 300, 500, 450], fill="black")
    target = tmp_path / "fake_ewb.png"
    img.save(target)

    # Force the Pillow code path instead of ImageMagick.
    monkeypatch.setattr("ewb_mcp.gui_controller.find_imagemagick", lambda: None)

    crop_ewb_screenshot(target, crop="circuit", padding=20, border=1)
    with Image.open(target) as result:
        width, height = result.size
    assert 220 <= width <= 260
    assert 170 <= height <= 210
