"""The board of the fixtures of tools/fiducials.py: `pass-fiducials*` and `fail-fiducials-*`.

2 resistors, R1 and R2, in a ring of 2 nets on the front of an 80 x 80 mm board with its corner at
(100, 100), and what the variant adds. Each fixture's own `design.py` calls `build()` with its variant;
regenerate with `workcenter design tests/boards/<fixture>/design.py`. A mark's centre stands 6 mm from 2
edges, so its 1 mm of copper is 5.5 mm from them: over JLCPCB's 3.35 mm and PCBWay's 5 mm
(rules/assembly/assemblers.json).

pass:     R3 on the back too, and 3 marks a side in 3 corners.
none:     no mark.
mark:     4 marks: FID1 holds; FID2 is 0.5 mm across; FID3 stands 2 mm from the left edge; FID4 is a bare
          test pad, its mask opening no wider than its copper.
line:     3 marks along the top edge, in 2 quarters of the board.
back:     R3 on the back, and marks on the front alone.
edge:     a header at each corner, 1.2 mm from the edges, on a 40 x 40 mm board.
blocked:  a right-angle header whose pins stand over the left edge, and one over the top edge.
sides:    R3 on the back, for a service that places 1 side.
local:    a 32-lead quad flat package beside 3 marks.
tooling:  marks of 2 sizes and no hole.
panel:    a 20 x 20 mm board with no mark: its panel carries them, or does not.
"""

from __future__ import annotations

import sys
import uuid
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "tools"))
import kicadgen  # noqa: E402

SPACE = uuid.UUID("7c1f0a52-3d64-4b0e-8f57-2e9ad1c0b600")
R0603 = "Resistor_SMD:R_0603_1608Metric"
HEADER = "Connector_PinHeader_2.54mm:PinHeader_1x02_P2.54mm_Vertical"
MARK = "Fiducial:Fiducial_1mm_Mask2mm"
CORNERS = ((106.0, 106.0), (174.0, 106.0), (106.0, 174.0))
SIZE = {"edge": 40.0, "panel": 20.0}
MARKED = ("pass", "back", "sides", "local", "blocked", "tooling")


def build(variant: str, fixture: str = "") -> kicadgen.Design:
    side = SIZE.get(variant, 80.0)
    d = kicadgen.Design(
        name="marks",
        namespace=uuid.uuid5(SPACE, fixture or variant),
        outline=(100.0, 100.0, 100.0 + side, 100.0 + side),
        copper_layers=2,
        track_width=0.3,
        clearance=0.2,
    )
    d.place_designators = True
    cx = cy = 100.0 + side / 2

    def resistor(ref: str, x: float, y: float, nets: dict[str, str], layer: str = "F.Cu") -> None:
        at = (50.8 + 25.4 * int(ref[1:]), 50.8)
        d.add(ref, "Device:R", "10k", R0603, sch_at=at, pcb_at=(x, y), nets=nets, pcb_layer=layer)

    def mark(n: int, at: tuple[float, float], layer: str = "F.Cu", footprint: str = MARK) -> None:
        sch = (50.8 + 12.7 * n, 101.6)
        d.add(f"FID{n}", "Mechanical:Fiducial", "Fiducial", footprint, sch, {}, pcb_at=at, pcb_layer=layer)

    # R1 at the left, R2 at the right, MID between them, RET round below.
    resistor("R1", cx - 3, cy, {"1": "RET", "2": "MID"})
    resistor("R2", cx + 3, cy, {"1": "MID", "2": "RET"})
    a, b = cx - 3 - 0.825, cx + 3 + 0.825
    d.track("MID", [(cx - 3 + 0.825, cy), (cx + 3 - 0.825, cy)], "F.Cu")
    d.track("RET", [(a, cy), (a, cy + 2.5), (b, cy + 2.5), (b, cy)], "F.Cu")

    if variant in ("pass", "back", "sides"):
        # R3 on the back, its lands under 2 vias' tracks.
        resistor("R3", cx, cy + 5, {"1": "MID", "2": "RET"}, "B.Cu")
        d.via("MID", cx, cy)
        d.track("MID", [(cx, cy), (cx - 0.825, cy + 1.5), (cx - 0.825, cy + 5)], "B.Cu")
        d.via("RET", b, cy + 2.5)
        d.track("RET", [(b, cy + 2.5), (b, cy + 5), (cx + 0.825, cy + 5)], "B.Cu")
    if variant in MARKED:
        small = "Fiducial:Fiducial_1.5mm_Mask3mm" if variant == "tooling" else MARK
        for n, at in enumerate(CORNERS, start=1):
            mark(n, at, footprint=small if n == 3 else MARK)
    if variant == "pass":
        for n, at in enumerate(CORNERS, start=4):
            mark(n, at, "B.Cu")
    if variant == "line":
        for n, x in enumerate((106.0, 140.0, 174.0), start=1):
            mark(n, (x, 106.0))
    if variant == "mark":
        mark(1, CORNERS[0])
        mark(2, CORNERS[1], footprint="Fiducial:Fiducial_0.5mm_Mask1mm")
        mark(3, (102.0, 174.0))
        mark(4, (140.0, 106.0), footprint="TestPoint:TestPoint_Pad_D1.0mm")
    if variant in ("edge", "blocked"):
        # A header's body reaches 1.27 mm past its pins' centres; its pin 2 stands 2.54 mm below pin 1.
        far, turned = 100.0 + side - 2.47, variant == "blocked"
        at = [(102.47, 102.47, 0), (far, far - 2.54, 0)]
        if turned:
            at = [(103.0, 130.0, 180), (130.0, 103.0, 90)]
        for n, (x, y, rot) in enumerate(at, start=1):
            sch = (50.8 + 25.4 * n, 152.4)
            foot = HEADER.replace("Vertical", "Horizontal") if turned else HEADER
            symbol = "Connector_Generic:Conn_01x02"
            d.add(f"J{n}", symbol, "Header", foot, sch, {}, pcb_at=(x, y), pcb_rot=rot)
    if variant == "local":
        d.add(
            "U1",
            "Connector_Generic:Conn_01x32",
            "Quad",
            "Package_QFP:LQFP-32_7x7mm_P0.8mm",
            sch_at=(203.2, 101.6),
            pcb_at=(140.0, 120.0),
            nets={},
        )
    return d
