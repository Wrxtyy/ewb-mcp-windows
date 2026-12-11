---
name: ewb-workbench
description: Use when building, editing or visually verifying Electronics Workbench 5.12 circuits through ewb-mcp (sessions, wiring, live EWB window, screenshots). Keeps tool calls and token usage low.
---

# EWB Workbench

Prerequisite: the `ewb-mcp` stdio server is configured in your MCP client with
`EWB_DIR` pointing at the folder that contains `WEWB32.EXE`; restart the client
after changing that config. A session cannot start the server for itself.
Every session call needs the `session_id` returned by `create_session`.

Minimal shape (arguments shown once):

```python
s = create_session(name="demo")["session_id"]
add_instrument(session_id=s, instrument_type="word_generator", ref_id="WGen1", x=840, y=1060)
add_component(session_id=s, component_type="xor2", ref_id="U1", x=1500, y=700)
add_component(session_id=s, component_type="probe", ref_id="X1", x=1820, y=1060)
connect_pins(session_id=s, from_ref="WGen1", from_pin="D0", to_ref="U1", to_pin="A")
connect_pins(session_id=s, from_ref="U1", from_pin="Y", to_ref="X1", to_pin=0)
save_circuit(session_id=s, output_path=r"C:\Users\Public\Documents\ewb-mcp\demo.ewb")
open_in_ewb(circuit_path=r"C:\Users\Public\Documents\ewb-mcp\demo.ewb")
screenshot_ewb(crop="circuit", output_path=r"C:\Users\Public\Documents\ewb-mcp\demo.png")
```

## Golden path

1. `create_session` once; keep `session_id`.
2. Instruments (`word_generator`, scopes, multimeter) → `add_instrument`;
   everything else (`xor2`, `probe`, `connector`, R/C/L) → `add_component`.
3. `connect_pins` (auto route) → `validate_circuit` → `save_circuit` →
   `open_in_ewb` → one screenshot. The wire result already has `from`/`to`/`net`.

## Windows launch facts (EWB 5.12)

- EWB ignores command-line arguments; on start it opens `Files.ewb` from its
  working directory.
- `open_in_ewb` stages the circuit as `Files.ewb` automatically (`<state>/live/`,
  or `%PUBLIC%\Documents\ewb-mcp\live` when the state path is non-ASCII).
- A wrong startup file shows a modal "Could not open file"; File→Open then
  stops responding. Never drive File→Open with Win32 messages or keyboard.
- Recovery: `open_in_ewb(circuit_path="<saved .ewb>", restart=True)` (restart
  stops a running instance).
- EWB saves into the staged copy; persist canonical changes with `save_circuit`.

## Hard limits (token budget)

- One screenshot per check, at most 3 per task. A failed launch allows one
  recovery relaunch (see above); stop after two failed checks and report
  `ewb_gui_status` plus one `crop="full"` shot.
- Never enumerate windows, menus or controls; never print full
  `get_session_state` / `validate_circuit` / `inspect_ewb_file` JSON.
- Reuse per-call results; re-read state only to diagnose a specific mismatch.
- Batch independent read-only calls; keep session mutations sequential.
- For more than ~20 elements, write one builder script (see
  `examples/build_xor_probe_demo.py`) and run it once instead of one MCP call
  per element.
- Artifacts default to `%TEMP%\ewb-mcp` (override `EWB_ARTIFACTS_DIR`); reuse one
  screenshot filename instead of accumulating files.

## Validation

- `MISSING_GROUND` is severity `error`, so `validate_circuit` reports
  `valid=false`. It is expected for digital-only circuits; ignore it only there.
- Trust `connect_pins` net names for wiring; use `inspect_ewb_file` once at the
  end to verify the saved file.

## Geometry cheat sheet

Canvas: +Y up, element anchor = bottom-left, units = EWB canvas pixels.

| Element | Size | Pins |
| :-- | :-- | :-- |
| `word_generator` | 180x60 | `D{i} = (170 - 10*i, 0)`; index/name `0`/`D0` is rightmost |
| `xor2` | 60x30 | A=(0,25), B=(0,5), Y=(60,15) |
| `probe` | 40x30 | pin 0 `in`; rot 0: (40,15); rot 2: (0,15) |
| `connector` | 10x10 | 0 left=(0,5), 1 up=(5,10), 2 right=(10,5), 3 down=(5,0) |

## Debug ladder

1. `ewb_gui_status` — running, window, current circuit.
2. One `screenshot_ewb(crop="full")` — look at the real state.
3. Relaunch per "Windows launch facts" if the window is wrong.
4. Only then inspect logs or code.

## Pitfalls

- Stale `ewb1.loc` blocks a new instance → `stop_ewb`.
- Use `encryption_type=0` only to debug the codec; ship type 2.
