"""Rebuild the XOR / logic-probe schematic from the reference screenshot.

Circuit topology (7 outputs, 4 direct + 3 through XOR gates):

    Word Generator --- D0 ---+--> probe X1
                           +--> XOR U1.A   U1.Y --> probe X5
                   D1 ---+--> probe X2
                        +--> XOR U2.A   U2.Y --> probe X6
                   D2 ---+--> probe X3
                        +--> XOR U3.A   U3.Y --> probe X7
                   D3 -------> probe X4
                   D4 -------> XOR U1.B
                   D5 -------> XOR U2.B
                   D6 -------> XOR U3.B

The junctions on D0..D2 are EWB "connector" parts (PartNum 9) which act as
4-way soldered dots (left/up/right/down are one node).

Run:
    python examples/build_xor_probe_demo.py

Outputs:
    examples/out/xor_probe_demo.ewb   (opens in Electronics Workbench 5.12)
    examples/out/xor_probe_demo.png   (preview)
"""

from __future__ import annotations

import pathlib
import sys

HERE = pathlib.Path(__file__).resolve().parent
REPO = HERE.parent
sys.path.insert(0, str(REPO / "src"))

from ewb_mcp.router import DIR_DOWN, DIR_LEFT, DIR_RIGHT, DIR_UP, ewb_pin_geometry
from ewb_mcp.session import CircuitSession, SessionManager, load_session_from_ewb

OUT_DIR = HERE / "out"

# ---------------------------------------------------------------------------
# Layout (EWB Cartesian canvas: +X right, +Y up, anchor = bottom-left corner)
# ---------------------------------------------------------------------------
WG_X, WG_Y = 840, 1060            # word generator anchor; D0 = (WG_X+170, WG_Y)


def WG_PIN(i: int) -> tuple[int, int]:
    return WG_X + 170 - 10 * i, WG_Y


PROBE_X = 1820                    # probes in one vertical column
DIRECT_RAILS = [960, 900, 840, 780]        # D0..D3 horizontal runs
DIRECT_PROBE_ANCHORS = [y - 15 for y in DIRECT_RAILS]   # pin = anchor + (0,15)

GATE_X = 1500
GATE_ANCHORS = [700, 620, 540]    # U1..U3; A=+25, B=+5, Y=+15
GATE_PROBE_ANCHORS = list(GATE_ANCHORS)

# junction connectors sit centred on the three tapped rails
JUNCTION_CENTERS = [(1140, 960), (1160, 900), (1180, 840)]


def build() -> CircuitSession:
    mgr = SessionManager()
    s = mgr.create_session("xor_probe_demo", description="XOR gates + logic probes demo")

    s.add_instrument("word_generator", ref_id="WG1", x=WG_X, y=WG_Y)

    for idx, ay in enumerate(DIRECT_PROBE_ANCHORS + GATE_PROBE_ANCHORS, start=1):
        s.add_component("probe_red", ref_id=f"X{idx}", x=PROBE_X, y=ay, rotation=2)

    for idx, ay in enumerate(GATE_ANCHORS, start=1):
        s.add_component("xor2", ref_id=f"U{idx}", x=GATE_X, y=ay)

    # --- D0..D2: junction on the rail, branch down to the XOR A input -------
    for idx, ((jx, jy), rail_y) in enumerate(
        zip(JUNCTION_CENTERS, DIRECT_RAILS), start=1
    ):
        jref = f"J{idx}"
        xref = f"X{idx}"
        gref = f"U{idx}"
        # connector anchor is its bottom-left corner; centre = anchor+(5,5)
        s.add_component("connector", ref_id=jref, x=jx - 5, y=jy - 5)

        px, py = WG_PIN(idx - 1)
        s.connect_pins(
            "WG1", f"D{idx - 1}", jref, "left",
            waypoints=[(px, rail_y)],
        )
        s.connect_pins(jref, "right", xref, "in")
        gate_pin_y = GATE_ANCHORS[idx - 1] + 25           # A input
        s.connect_pins(
            jref, "down", gref, "A",
            waypoints=[(jx, gate_pin_y)],
        )

    # --- D3: plain wire to probe X4 ----------------------------------------
    px, _ = WG_PIN(3)
    s.connect_pins("WG1", "D3", "X4", "in", waypoints=[(px, DIRECT_RAILS[3])])

    # --- D4..D6: plain wires to the XOR B inputs ---------------------------
    for idx in range(1, 4):
        px, _ = WG_PIN(idx + 3)
        gate_pin_y = GATE_ANCHORS[idx - 1] + 5            # B input
        s.connect_pins(
            "WG1", f"D{idx + 3}", f"U{idx}", "B",
            waypoints=[(px, gate_pin_y)],
        )

    # --- XOR outputs -> probes X5..X7 --------------------------------------
    for idx in range(1, 4):
        s.connect_pins(f"U{idx}", "Y", f"X{idx + 4}", "in")

    return s


# ---------------------------------------------------------------------------
# Preview rasterizer (Pillow) - draws EWB Cartesian coords with Y flipped
# ---------------------------------------------------------------------------
def render_png(session: CircuitSession, out_path: pathlib.Path) -> pathlib.Path:
    from PIL import Image, ImageDraw, ImageFont

    wires: list[list[tuple[int, int]]] = []
    xs: list[int] = []
    ys: list[int] = []
    for w in session.wires:
        e1 = session.get_element(w.from_ref)
        e2 = session.get_element(w.to_ref)
        x1, y1, _ = ewb_pin_geometry(e1, w.from_pin)
        x2, y2, _ = ewb_pin_geometry(e2, w.to_pin)
        pts = [(x1, y1)]
        cx, cy = x1, y1
        for d, ln in w.segs:
            if d == DIR_RIGHT:
                cx += ln
            elif d == DIR_LEFT:
                cx -= ln
            elif d == DIR_UP:
                cy += ln
            elif d == DIR_DOWN:
                cy -= ln
            pts.append((cx, cy))
        if pts[-1] != (x2, y2):
            pts.append((x2, y2))
        wires.append(pts)
        xs.extend(p for p, _ in pts)
        ys.extend(q for _, q in pts)

    # include component bodies so nothing is clipped on the preview edges
    for el in session.elements:
        if el.type_id == "word_generator":
            extents = (180, 60)
        elif el.type_id == "xor2":
            extents = (60, 30)
        elif el.type_id == "probe":
            extents = (40, 30)
        else:
            extents = (10, 10)
        xs.extend((el.x, el.x + extents[0]))
        ys.extend((el.y, el.y + extents[1]))

    margin = 60
    min_x, max_x = min(xs) - margin, max(xs) + margin
    min_y, max_y = min(ys) - margin, max(ys) + margin
    width = int(max_x - min_x)
    height = int(max_y - min_y)
    img = Image.new("RGB", (width, height), "white")
    draw = ImageDraw.Draw(img)
    font = ImageFont.load_default()

    def to_screen(x: float, y: float) -> tuple[float, float]:
        return (x - min_x, max_y - y)

    for pts in wires:
        draw.line([to_screen(x, y) for x, y in pts], fill="black", width=2)

    for el in session.elements:
        if el.type_id == "connector":
            cx, cy = el.x + 5, el.y + 5
            sx, sy = to_screen(cx, cy)
            draw.ellipse([sx - 4, sy - 4, sx + 4, sy + 4], fill="black")

    for el in session.elements:
        if el.type_id == "word_generator":
            x0, y0 = to_screen(el.x, el.y)
            x1, y1 = to_screen(el.x + 180, el.y + 60)
            draw.rounded_rectangle([x0, y1, x1, y0], radius=3, fill="#0b1f4d", outline="black", width=2)
            draw.rectangle([x0 + 8, y1 + 6, x1 - 8, y0 - 8], outline="white")
            draw.text((x0 + 22, y1 + 16), "0000", fill="#4aa3ff", font=font)
            draw.text((x0 + 108, y1 + 16), "XXXX", fill="white", font=font)
            for i in range(16):
                px, py = to_screen(el.x + 170 - 10 * i, el.y)
                draw.ellipse([px - 3, py - 3, px + 3, py + 3], fill="white", outline="black")
            draw.text((x0, y0 + 6), el.ref_id, fill="#1e40af", font=font)
        elif el.type_id == "xor2":
            x0, y0 = to_screen(el.x, el.y)
            x1, y1 = to_screen(el.x + 60, el.y + 30)
            draw.rectangle([x0, y1, x1, y0], fill="white", outline="black", width=2)
            draw.text((x0 + 18, y1 + 8), "=1", fill="black", font=font)
            draw.text((x0, y0 + 6), el.ref_id, fill="#1e40af", font=font)
        elif el.type_id == "probe":
            cx, cy = to_screen(el.x + 20, el.y + 15)
            r = 12
            draw.ellipse([cx - r, cy - r, cx + r, cy + r], fill="#f4a3a8", outline="black", width=2)
            draw.text((cx - 6, cy - 5), "R", fill="black", font=font)
            draw.text((cx - 8, cy + r + 4), el.ref_id, fill="#1e40af", font=font)

    out_path.parent.mkdir(parents=True, exist_ok=True)
    img.save(out_path)
    return out_path


def main() -> int:
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    session = build()

    issues = session.validate()
    print(f"elements={len(session.elements)} wires={len(session.wires)}")
    for issue in issues:
        print(f"  [{issue.severity}] {issue.code}: {issue.message}")

    ewb_path = session.save(OUT_DIR / "xor_probe_demo.ewb", encryption_type=2, auto_center=False)
    print(f"saved: {ewb_path} ({ewb_path.stat().st_size} bytes)")

    png_path = render_png(session, OUT_DIR / "xor_probe_demo.png")
    print(f"preview: {png_path}")

    # --- self check: every wire must land exactly on its two pins --------
    reloaded = load_session_from_ewb(ewb_path)
    ok = bad = 0
    for w in reloaded.wires:
        e1 = reloaded.get_element(w.from_ref)
        e2 = reloaded.get_element(w.to_ref)
        x1, y1, _ = ewb_pin_geometry(e1, w.from_pin)
        x2, y2, _ = ewb_pin_geometry(e2, w.to_pin)
        cx, cy = x1, y1
        for d, ln in w.segs:
            if d == DIR_RIGHT:
                cx += ln
            elif d == DIR_LEFT:
                cx -= ln
            elif d == DIR_UP:
                cy += ln
            elif d == DIR_DOWN:
                cy -= ln
        if (cx, cy) == (x2, y2):
            ok += 1
        else:
            bad += 1
            print(f"  WIRE MISMATCH {w.from_ref}.{w.from_pin}->{w.to_ref}.{w.to_pin}: "
                  f"landed {(cx, cy)}, expected {(x2, y2)}")
    print(f"wire endpoints: {ok} ok, {bad} bad")

    nets: dict[str, set[str]] = {}
    for (ref, pin), net in reloaded.compute_nets().items():
        nets.setdefault(net, set()).add(f"{ref}.{pin}")
    for net in sorted(nets, key=lambda n: (len(n), int(n) if n.isdigit() else 0)):
        pins = sorted(nets[net])
        if len(pins) > 1:
            print(f"  net {net}: {', '.join(pins)}")

    return 0 if bad == 0 else 1


if __name__ == "__main__":
    raise SystemExit(main())

