"""Open a circuit in live EWB 5.12 and capture a screenshot.

Uses the same controller as the MCP server, so it works on Windows (native)
and Linux (Wine desktop):

    python examples/open_in_ewb.py examples/out/xor_probe_demo.ewb shot.png

On Windows, EWB ignores command-line arguments and opens ``Files.ewb`` from
its working directory.  ``EWBGuiController`` stages the circuit under that
name automatically, so no File->Open dialog is needed.
"""

from __future__ import annotations

import pathlib
import sys

HERE = pathlib.Path(__file__).resolve().parent
REPO = HERE.parent
sys.path.insert(0, str(REPO / "src"))

from ewb_mcp.gui_controller import EWBGuiController
from ewb_mcp.wine_launcher import WineConfig


def main() -> int:
    if len(sys.argv) < 2:
        print(__doc__)
        return 2

    circuit = pathlib.Path(sys.argv[1]).resolve()
    shot = (
        pathlib.Path(sys.argv[2]).resolve()
        if len(sys.argv) > 2
        else circuit.with_suffix(".live.png")
    )

    ctrl = EWBGuiController(WineConfig.from_env())
    status = ctrl.open_in_ewb(circuit, restart=True)
    print("running:", status["running"], "pid:", status["pid"])
    if status.get("document"):
        print("document:", status["document"])
    if status.get("staged_copy"):
        print("staged copy:", status["staged_copy"])

    written = ctrl.screenshot_ewb(shot, crop="circuit")
    print("screenshot:", written)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
