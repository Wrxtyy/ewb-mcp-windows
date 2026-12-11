# ewb-mcp

Full-cycle **MCP server**, native `.ewb` codec, SPICE/MNA circuit simulator, SVG/PNG schematic & Bode plotter, and **cross-platform** live controller for **Electronics Workbench 5.12**.

> **Note:** Proprietary Electronics Workbench 5.12 binaries (`WEWB32.EXE`, DLLs, `MODELS/`) are **not** included in this repository. Point `EWB_DIR` to your local `EWB512` folder.
>
> EWB runs **natively on Windows 10/11** and inside a **Wine Virtual Desktop** on Linux. The MCP tools have the same names on both platforms.

## Features

- **Native `.ewb` codec (`ewb_mcp.codec` / `ewb-codec`):** Full encode/decode for all three `WEWB32.EXE` modes (`EncryptionType: 0` plaintext, `1` reverse+XOR, `2` PKWARE DCL + 5+3-bit ASCII + XOR-CRC32), verified on 102/102 sample `.ewb` files.
- **Lossless AST & Component/Models Catalog (`ewb_tree.py`, `catalog.py`):** Lossless tree parser/serializer, 40 built-in `Comp` types (`PartNum 0..39`), all 7 virtual `Instrument` types (`PartNum 2..8`), `ExtComp` blocks (`DIGITAL:*`, `ANALOG:*`, `CHIP:*`), engineering value parser (`4.7k`, `10uF`, `1.5Meg`), plus indexers for `EWB512/MODELS/` (171 `.LIB` files) and `CIRCUITS/`.
- **Stateful Step-by-Step Workbench (`session.py`):** `create_session` / `open_circuit` → `add_component` / `add_instrument` → `connect_pins` → `set_value` / `move_component` → `validate_circuit` → `render_preview` → `save_circuit`.
- **SPICE Bridge & Dual Simulation Engine (`spice.py`, `simulator.py`, `plotter.py`):**
  - Bidirectional SPICE3 `.cir` export/import with automatic `MODELS/` lookup.
  - `ngspice -b` batch engine + built-in pure-Python **Modified Nodal Analysis (MNA)** linear solver fallback for DC OP (with automatic voltmeter/ammeter/multimeter readings), DC Sweep, AC / Bode response (with −3 dB cutoff detection), and Transient analysis.
  - Zero-dependency SVG schematic previews, Bode plots, and waveform plots (+ optional PNG rasterization via `rsvg-convert` / ImageMagick).
- **Live EWB GUI controller (`gui_controller.py`):**
  - **Windows 10/11:** native Win32 backend (`win_gui.py`) — window discovery by PID/process/title, foreground activation, keyboard shortcuts (`keybd_event`), and client-area PNG screenshots via `PrintWindow` with a `BitBlt` fallback. No Wine, Hyprland or external screenshot tools required. PNGs are written by a built-in zlib encoder.
  - **Linux:** dedicated isolated Wine prefix (`EWBFNT.FON`, `mfc42`/`msvcrt` overrides, `explorer /desktop=EWB512,1280x960`), Hyprland `hyprctl`/`grim` visible mode and `Xvfb` headless mode.
- **MCP Server (`server.py` / `ewb-mcp`):** 34 MCP tools over `stdio` (default) or `--http` (Streamable HTTP).

---

## Windows 10 / 11 quick start

### 1. Prerequisites

- **Python 3.10+** — install from <https://www.python.org/downloads/windows/> and tick *Add python.exe to PATH*.
- An **EWB512** folder containing `WEWB32.EXE` (e.g. `C:\EWB512`).
- Optional, recommended:
  - **Pillow** (`pip install pillow`) — used to crop circuit screenshots when ImageMagick is absent.
  - **ImageMagick** — `winget install ImageMagick.ImageMagick` (PNG schematic/plot export).
  - **ngspice** — <https://ngspice.sourceforge.io/> (nonlinear/transient SPICE; linear circuits use the built-in MNA solver).

### 2. Install

From an ordinary PowerShell window in the project folder:

```powershell
# One-shot setup: creates .venv, installs the package, applies Win98 compat, runs doctor
powershell -ExecutionPolicy Bypass -File .\scripts\setup-windows.ps1 -EwbDir 'C:\EWB512'
```

Or manually:

```powershell
python -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -e ".[dev,windows]"

$env:EWB_DIR = 'C:\EWB512'          # or set it permanently in System Properties
ewb-launch setup                     # verifies install + applies WIN98 AppCompat layer
ewb-mcp doctor
```

`ewb-launch setup` writes a per-user compatibility shim for `WEWB32.EXE`
(equivalent to *Properties → Compatibility → Run this program in compatibility
mode for Windows 98*). Use `ewb-launch setup --no-compat` to skip it, or
`--force` to re-apply.

### 3. Connect an MCP client

Claude Desktop (`%APPDATA%\Claude\claude_desktop_config.json`), Cursor (`.cursor/mcp.json`) or Antigravity — use the same `mcpServers` block:

```json
{
  "mcpServers": {
    "ewb-mcp": {
      "command": "C:\\path\\to\\ewb-mcp\\.venv\\Scripts\\ewb-mcp.exe",
      "args": [],
      "env": {
        "EWB_DIR": "C:\\EWB512",
        "EWB_STATE_DIR": "C:\\Users\\<you>\\AppData\\Local\\ewb-mcp"
      }
    }
  }
}
```

Or run Streamable HTTP mode:

```powershell
.\.venv\Scripts\ewb-mcp.exe --http --host 127.0.0.1 --port 8765
# Endpoint: http://127.0.0.1:8765/mcp
```

### 4. Launch EWB

```powershell
# Native launch, optionally opening a circuit
.\scripts\ewb-launch.ps1 open .\CIRCUITS\toe1.ewb

# Environment report
.\scripts\ewb-launch.ps1 doctor
```

The live GUI tools then work directly on the native window:
`open_in_ewb`, `run_in_ewb` (Ctrl+G), `screenshot_ewb`, `send_ewb_shortcut`,
`ewb_gui_status`, `stop_ewb`.

> **Startup file:** EWB 5.12 ignores command-line arguments and opens
> `Files.ewb` from its working directory on start. `ewb-launch open` /
> `open_in_ewb` stage the circuit under that name automatically, so no
> File→Open dialog or GUI automation is involved.

> **Headless mode:** not available on Windows (there is no Xvfb). Use
> `mode="visible"`; if EWB is minimised, screenshots restore and capture it.

---

## Linux (Wine + Hyprland)

```bash
cd ~/Projects/ewb-mcp
python3 -m venv .venv
.venv/bin/pip install -e ".[dev]"

# Verify environment (Wine, EWB512, prefix, optional ngspice/xvfb-run, Hyprland)
.venv/bin/ewb-mcp doctor

# Initialize dedicated Wine Virtual Desktop prefix for EWB 5.12
.venv/bin/ewb-launch setup

# Optional system packages on Arch Linux
sudo pacman -S ngspice xorg-server-xvfb
```

MCP client configuration on Linux:

```json
{
  "mcpServers": {
    "ewb-mcp": {
      "command": "/home/vinio666/Projects/ewb-mcp/.venv/bin/ewb-mcp",
      "args": [],
      "env": {
        "EWB_DIR": "/home/vinio666/Projects/EWB512",
        "EWB_WINEPREFIX": "/home/vinio666/.local/share/ewb-mcp/wineprefix",
        "EWB_RESOLUTION": "1280x960"
      }
    }
  }
}
```

Optional Hyprland window rule:

```ini
windowrulev2 = float, class:^(explorer\.exe)$, title:^(EWB512 - Wine desktop)$
windowrulev2 = center, class:^(explorer\.exe)$, title:^(EWB512 - Wine desktop)$
```

---

## CLI utilities

```powershell
# Windows
.\.venv\Scripts\ewb-codec.exe inspect C:\EWB512\toe1.ewb
.\.venv\Scripts\ewb-codec.exe decode  C:\EWB512\toe1.ewb -o $env:TEMP\toe1.txt
.\.venv\Scripts\ewb-codec.exe encode  $env:TEMP\toe1.txt -o $env:TEMP\toe1_rt.ewb -t 2
```

```bash
# Linux
.venv/bin/ewb-codec inspect /home/vinio666/Projects/EWB512/toe1.ewb
.venv/bin/ewb-codec decode /home/vinio666/Projects/EWB512/toe1.ewb -o /tmp/toe1.txt
.venv/bin/ewb-codec encode /tmp/toe1.txt -o /tmp/toe1_rt.ewb -t 2
```

---

## Environment variables

| Variable | Meaning | Default |
| :--- | :--- | :--- |
| `EWB_DIR` | Folder containing `WEWB32.EXE` | auto-detected (`C:\EWB512` on Windows, `/home/vinio666/Projects/EWB512` on Linux) |
| `EWB_STATE_DIR` / `EWB_WINEPREFIX` | State folder (Windows) / Wine prefix (Linux) | `%LOCALAPPDATA%\ewb-mcp` / `~/.local/share/ewb-mcp/wineprefix` |
| `EWB_RESOLUTION` | Wine virtual desktop size | `1280x960` |
| `EWB_ARTIFACTS_DIR` | Where generated previews/screenshots are stored | `<temp>\ewb-mcp` |

---

## MCP Tools Reference

| Group | Tools |
| :--- | :--- |
| **Diagnostics & Catalog** | `doctor`, `list_components`, `search_models`, `get_model`, `list_example_circuits`, `inspect_ewb_file` |
| **Workbench Sessions** | `create_session`, `open_circuit`, `list_sessions`, `get_session_state`, `close_session`, `add_component`, `add_instrument`, `configure_instrument`, `set_value`, `move_component`, `remove_element`, `connect_pins`, `disconnect_pins`, `validate_circuit`, `save_circuit`, `render_preview` |
| **SPICE & Simulation** | `export_spice`, `import_spice`, `simulate_dc_op`, `simulate_dc_sweep`, `simulate_ac_bode`, `simulate_transient` |
| **Live EWB GUI** | `open_in_ewb`, `run_in_ewb`, `screenshot_ewb`, `send_ewb_shortcut`, `ewb_gui_status`, `stop_ewb` |

## Agent skill

`.opencode/skill/ewb-workbench/SKILL.md` is a compact, model-facing playbook for
this project: golden path, Windows launch quirks, geometry cheat sheet and
token-budget rules. It is plain Markdown and can be copied into any agent
runtime that loads skills.

---

## Troubleshooting (Windows)

- **"Could not open file" at startup, or File→Open stops working** — EWB did not
  find its startup document `Files.ewb` in the working directory; the modal box
  then swallows every menu command. Call `stop_ewb`, then `open_in_ewb` (it
  stages the circuit automatically). Never start `WEWB32.EXE` from an arbitrary
  folder and then try to drive the file dialog.
- **`WEWB32.EXE not found`** — set `EWB_DIR` to the folder that *directly* contains
  `WEWB32.EXE` (not its parent), then rerun `ewb-launch doctor`.
- **EWB refuses to start / "another instance is running"** — close EWB and delete the
  stale `ewb1.loc` file in the EWB512 folder (or call `stop_ewb`).
- **Screenshots are black** — the controller retries with a screen `BitBlt`; make sure
  the EWB window is visible (not fully off-screen or locked) and pass
  `focus_if_hidden=True`.
- **Crop does nothing** — install Pillow (`pip install pillow`) or ImageMagick.
- **PNG previews fail** — install ImageMagick or `rsvg-convert`; SVG output always works.
- **Transient/nonlinear simulation fails** — install `ngspice` and ensure `ngspice.exe`
  is on `PATH`.

---

## Credits

This project is a Windows 10/11 port of
[okiner7/ewb-mcp](https://github.com/okiner7/ewb-mcp) (MIT). The `.ewb` codec,
session model, SPICE bridge, simulator, renderer and the Linux/Wine workflow
come from the upstream project; the native Win32 GUI backend, cross-platform
paths and Windows setup scripts were added here.

