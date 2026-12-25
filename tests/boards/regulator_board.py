"""The board of the regulator-layout fixtures: `pass-regulator` and 1 `fail-regulator-<rule>` for each rule
of tools/reglayout.py.

A TPS54233 (SO-8, a switch inside and the free-wheel diode outside) from 12 V on J1 to 3.3 V on J2: C1 at
its VIN pin, D1 and L1 at its PH pin, C2 behind L1, and R1 over R2 at its VSENSE pin. 2 copper layers, GND
poured on both. The pins the layout does not turn on (BOOT, EN, SS, COMP) are open: the board is held to its
layout, and is no working supply. Each fixture's own `design.py` calls `build()` with its variant, and
each variant changes 1 thing; regenerate with `workcenter design tests/boards/<fixture>/design.py`.

capacitor:   C1 stands on B.Cu.
close:       C1 stands 4.6 mm further from VIN: a 2nd C1 fits between them.
loop:        C1 reaches VIN through 2 vias and B.Cu.
ground:      no GND pour on F.Cu: C1's ground reaches U1's by vias and B.Cu.
diode:       D1 stands 8 mm further from PH.
output:      no C2.
under:       the feedback net runs on B.Cu under L1.
switch-node: the feedback net runs on B.Cu across the switch node.
sense:       R1 takes 3.3 V at L1's pad, before C2.
divider:     R1 and R2 stand nearer L1 than the VSENSE pin.
area:        96 mm2 of the switch node's copper lie above L1, past the pads it joins.
"""

from __future__ import annotations

import sys
import uuid
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "tools"))
import kicadgen  # noqa: E402

VARIANTS = (
    "pass", "capacitor", "close", "loop", "ground", "diode", "output", "under", "switch-node", "sense",
    "divider", "area",
)  # fmt: skip
C0805 = "Capacitor_SMD:C_0805_2012Metric"
R0603 = "Resistor_SMD:R_0603_1608Metric"
HEADER = "Connector_PinHeader_2.54mm:PinHeader_1x02_P2.54mm_Vertical"


def build(variant: str) -> kicadgen.Design:
    number = VARIANTS.index(variant) + 1
    d = kicadgen.Design(
        name="regulator",
        namespace=uuid.UUID(f"6f1f0a52-94d7-4c1b-8a0e-3d5c7b2e90{number:02x}"),
        outline=(96.0, 86.0, 131.0, 115.0),
        copper_layers=2,
        track_width=0.3,
        clearance=0.2,
    )
    d.power_nets = {"GND": "GND", "+12V": "+12V", "+3V3": "+3V3"}
    d.flagged_nets = ["GND", "+12V", "+3V3"]
    c1_x = 100.6 if variant == "close" else 105.2
    d1_y = 90.7 if variant == "diode" else 98.7
    r_at = [(117.6, 106.2), (117.6, 108.0)] if variant == "divider" else [(113.2, 109.2), (113.2, 111.2)]
    d.add("U1", "Regulator_Switching:TPS54233", "TPS54233", "Package_SO:SOIC-8_3.9x4.9mm_P1.27mm",
          sch_at=(101.6, 76.2), pcb_at=(110.0, 105.0),
          nets={"2": "+12V", "7": "GND", "8": "SW", "5": "FB"})  # fmt: skip
    d.add("C1", "Device:C", "10u", C0805, sch_at=(63.5, 76.2), pcb_at=(c1_x, 103.415), pcb_rot=90,
          pcb_layer="B.Cu" if variant == "capacitor" else "F.Cu", nets={"1": "+12V", "2": "GND"})  # fmt: skip
    d.add("D1", "Device:D_Schottky", "SS34", "Diode_SMD:D_SMA", sch_at=(139.7, 88.9), sch_rot=90,
          pcb_at=(112.6, d1_y), pcb_rot=90, nets={"1": "SW", "2": "GND"})  # fmt: skip
    d.add("L1", "Device:L", "6.8u", "Inductor_SMD:L_Coilcraft_XAL4020-XXX", sch_at=(152.4, 63.5),
          pcb_at=(118.5, 102.2), nets={"1": "SW", "2": "+3V3"})  # fmt: skip
    if variant != "output":
        d.add("C2", "Device:C", "22u", C0805, sch_at=(203.2, 76.2), pcb_at=(122.6, 101.25), pcb_rot=90,
              nets={"1": "+3V3", "2": "GND"})  # fmt: skip
    d.add("R1", "Device:R", "31.6k", R0603, sch_at=(177.8, 63.5), pcb_at=r_at[0], pcb_rot=180,
          nets={"1": "+3V3", "2": "FB"})  # fmt: skip
    d.add("R2", "Device:R", "10k", R0603, sch_at=(177.8, 88.9), pcb_at=r_at[1],
          nets={"1": "FB", "2": "GND"})  # fmt: skip
    d.add("J1", "Connector_Generic:Conn_01x02", "12V IN", HEADER, sch_at=(38.1, 76.2), pcb_at=(98.5, 109.0),
          nets={"1": "+12V", "2": "GND"})  # fmt: skip
    d.add("J2", "Connector_Generic:Conn_01x02", "3V3 OUT", HEADER, sch_at=(228.6, 76.2),
          pcb_at=(128.5, 102.2), nets={"1": "+3V3", "2": "GND"})  # fmt: skip
    for part in d.parts:
        part.hide_ref = True
    d.zone("GND", layers=("B.Cu",) if variant == "ground" else ("F.Cu", "B.Cu"), connect="solid")

    at = d.pad_at
    vin, cap = at("U1", "2"), at("C1", "1", "B.Cu" if variant == "capacitor" else "F.Cu")
    if variant in ("capacitor", "loop"):
        near = (vin[0] + 1.6, vin[1])  # under U1, clear of C1's own pad
        d.track("+12V", [vin, near], "F.Cu", width=0.6)
        d.via("+12V", *near)
        out = near
        if variant == "loop":
            out = (cap[0] - 1.6, cap[1])
            d.via("+12V", *out)
            d.track("+12V", [cap, out], "F.Cu", width=0.6)
            d.track("+12V", [near, out], "B.Cu", width=0.6)
        else:
            d.track("+12V", [near, cap], "B.Cu", width=0.6)
        j1 = at("J1", "1")
        d.track("+12V", [out, (out[0], j1[1] - 3), (j1[0], j1[1] - 3), j1], "B.Cu", width=0.6)
    else:
        j1 = at("J1", "1")
        d.track("+12V", [vin, cap], "F.Cu", width=0.6)
        d.track("+12V", [cap, (cap[0], j1[1] - 2.5), (j1[0], j1[1] - 2.5), j1], "F.Cu", width=0.6)
    # The switch node: PH to L1, and to D1 above it.
    ph, coil, diode = at("U1", "8"), at("L1", "1"), at("D1", "1")
    d.track("SW", [ph, (coil[0], ph[1])], "F.Cu", width=0.6)
    d.track("SW", [ph, (diode[0], diode[1])], "F.Cu", width=0.6)
    if variant == "area":
        d.track("SW", [diode, (115.2, 98.0), (117.0, 95.0)], "F.Cu", width=0.6)
        d.track("SW", [(117.0, 93.0), (121.0, 93.0)], "F.Cu", width=8.0)
    # The output: L1 to C2 to J2, and the sense back from C2 round the inductor.
    out = at("L1", "2")
    top, j2 = at("R1", "1"), at("J2", "1")
    if variant == "output":
        d.track("+3V3", [out, j2], "F.Cu", width=1.0)
        d.track("+3V3", [top, (j2[0] - 4, top[1]), (j2[0] - 4, j2[1])], "F.Cu")
    else:
        c2 = at("C2", "1")
        d.track("+3V3", [out, c2, j2], "F.Cu", width=1.0)
        if variant == "sense":
            d.track("+3V3", [top, (out[0], top[1]), out], "F.Cu")
        else:
            d.track("+3V3", [top, (c2[0], top[1]), c2], "F.Cu")
    # The feedback: VSENSE to R1 and R2.
    fb, r1, r2 = at("U1", "5"), at("R1", "2"), at("R2", "1")
    if variant in ("under", "switch-node"):
        x, y = (118.4, 102.4) if variant == "under" else (115.2, 101.6)
        start, end = (fb[0] + 1.6, fb[1]), (r1[0] - 1.6, r1[1])
        d.track("FB", [fb, start], "F.Cu")
        d.via("FB", *start)
        d.track("FB", [start, (x - 0.3, fb[1]), (x - 0.3, y), (x + 0.3, y), (x + 0.3, 110.2),
                       (end[0], 110.2), end], "B.Cu")  # fmt: skip
        d.via("FB", *end)
        d.track("FB", [end, r1], "F.Cu")
    else:
        d.track("FB", [fb, (fb[0], r1[1]) if variant != "divider" else (r1[0], fb[1]), r1], "F.Cu")
    d.track("FB", [r1, r2], "F.Cu")
    # Ground: each part's own via to the other face.
    for ref, number, dx, dy in (
        ("C1", "2", 0, -1.5),
        ("U1", "7", 1.5, 0),
        ("D1", "2", 1.9, 0),
        ("R2", "2", 1.3, 0),
    ):
        x, y = at(ref, number, "B.Cu" if variant == "capacitor" and ref == "C1" else None)
        d.via("GND", x + dx, y + dy)
        d.track(
            "GND", [(x, y), (x + dx, y + dy)], "B.Cu" if variant == "capacitor" and ref == "C1" else "F.Cu"
        )
    if variant != "output":
        x, y = at("C2", "2")
        d.via("GND", x, y - 1.6)
        d.track("GND", [(x, y), (x, y - 1.6)], "F.Cu")
    return d
