"""Unit tests for the cross-platform EWB 5.12 launcher."""

from __future__ import annotations

import pathlib

import pytest

from ewb_mcp.paths import IS_WINDOWS, default_ewb_dir
from ewb_mcp.wine_launcher import (
    WineConfig,
    _build_prefix_reg,
    build_launch_command,
    linux_to_wine_path,
    run_doctor,
    stage_windows_circuit,
)


@pytest.mark.skipif(IS_WINDOWS, reason="Wine registry files are Linux-only")
def test_prefix_registry_contains_virtual_desktop_and_font() -> None:
    cfg = WineConfig(resolution="1440x900", win_version="win98")
    reg = _build_prefix_reg(cfg)
    assert '"Version"="win98"' in reg
    assert '"Desktop"="EWB512"' in reg
    assert '"EWB512"="1440x900"' in reg
    assert '"Electronics Workbench Font"="EWBFNT.FON"' in reg


def test_build_launch_command_visible(tmp_path: pathlib.Path) -> None:
    ewb_dir = tmp_path / "EWB512"
    ewb_dir.mkdir()
    (ewb_dir / "WEWB32.EXE").write_bytes(b"MZ")
    circuit = tmp_path / "sample.ewb"
    circuit.write_bytes(b"test")

    cfg = WineConfig(ewb_dir=ewb_dir, wineprefix=tmp_path / "pfx", resolution="1280x960")
    cmd = build_launch_command(cfg, circuit_path=circuit, mode="visible")

    if IS_WINDOWS:
        assert cmd[0].endswith("WEWB32.EXE")
        # EWB ignores argv; the circuit is staged as Files.ewb at launch time.
        assert len(cmd) == 1
    else:
        assert "explorer" in cmd
        assert "/desktop=EWB512,1280x960" in cmd
        assert cmd[-2].endswith("WEWB32.EXE")
        assert cmd[-1].endswith("sample.ewb")


def test_linux_to_wine_path(tmp_path: pathlib.Path) -> None:
    cfg = WineConfig(wineprefix=tmp_path / "nonexistent_prefix")
    target = tmp_path / "foo" / "bar.ewb"
    win_path = linux_to_wine_path(target, cfg)
    if IS_WINDOWS:
        assert win_path == str(target.resolve())
    else:
        assert win_path.startswith("Z:\\")
        assert win_path.endswith("\\foo\\bar.ewb")


def test_doctor_returns_structured_checks(tmp_path: pathlib.Path) -> None:
    cfg = WineConfig(ewb_dir=tmp_path / "missing", wineprefix=tmp_path / "pfx")
    report = run_doctor(cfg)
    assert "checks" in report
    names = [c["name"] for c in report["checks"]]  # type: ignore[index]
    if IS_WINDOWS:
        assert report["platform"] == "windows"
        assert "Windows 10/11" in names
        assert "EWB512 WEWB32.EXE" in names
        assert "MODELS/ SPICE library" in names
    else:
        assert report["platform"] == "linux"
        assert "wine" in names
        assert "EWB512 WEWB32.EXE" in names
        assert "Dedicated Wine prefix" in names


@pytest.mark.skipif(IS_WINDOWS, reason="xvfb-run is Linux-only")
def test_headless_raises_helpful_error_without_xvfb(
    tmp_path: pathlib.Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    cfg = WineConfig(ewb_dir=tmp_path, wineprefix=tmp_path / "pfx")
    monkeypatch.setattr("shutil.which", lambda name: "/usr/bin/wine" if name == "wine" else None)
    with pytest.raises(RuntimeError, match="xorg-server-xvfb"):
        build_launch_command(cfg, mode="headless")


@pytest.mark.skipif(not IS_WINDOWS, reason="Headless mode is rejected on Windows")
def test_headless_rejected_on_windows(tmp_path: pathlib.Path) -> None:
    cfg = WineConfig(ewb_dir=tmp_path, wineprefix=tmp_path / "pfx")
    with pytest.raises(RuntimeError, match="not supported on Windows"):
        build_launch_command(cfg, mode="headless")


def test_stage_windows_circuit_uses_files_ewb(tmp_path: pathlib.Path) -> None:
    circuit = tmp_path / "design.ewb"
    circuit.write_bytes(b"CIRCUIT")
    cfg = WineConfig(ewb_dir=tmp_path / "EWB512", wineprefix=tmp_path / "state")

    live_dir, staged = stage_windows_circuit(cfg, circuit)

    assert staged.name == "Files.ewb"
    assert staged.parent == live_dir
    assert staged.read_bytes() == b"CIRCUIT"


def test_default_ewb_dir_honours_env(monkeypatch: pytest.MonkeyPatch, tmp_path: pathlib.Path) -> None:
    monkeypatch.setenv("EWB_DIR", str(tmp_path / "custom"))
    assert default_ewb_dir() == tmp_path / "custom"
