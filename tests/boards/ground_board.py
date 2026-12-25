"""The board of the ground fixtures (tools/groundstructure.py): 2 grounds, GND and GNDA, each poured on its
half of B.Cu, that meet at net tie NT1 under the only track that crosses the split. Each fixture's own
`design.py` calls `build()` with its variant; regenerate with
`workcenter design tests/boards/<fixture>/design.py`.

tie:       holds. SIG crosses at (120, 112), between NT1's pads; each ground pad has its own via.
apart:     holds. No tie, no track across, and power.json says why the 2 are kept apart.
floating:  `apart` with no such statement: no part joins the 2 grounds.
loop:      a 2nd net tie, NT2, at (120, 104).
crossing:  SIG runs straight and crosses at (120, 108.54), 3.46 mm from NT1.
return:    a 2nd supervisor, U2, at (116, 103). U1's ground pad has no via; a track takes it to U2's pad,
           whose via carries both: 2 active parts in a chain. (The same track to C3's pad, a capacitor's,
           is no fault: tests/test_groundstructure.py changes `tie` so.)
thread:    U1, C3 and U2 stand in a pour of their own on F.Cu, which 1 via joins to B.Cu.
neck:      a VIN track on B.Cu parts U1 and C3 from the rest but for 119.8 - 119.25 = 0.55 mm of pour, and
           GND's net class asks 0.8 mm. The pour's edge is at 119.8, the track ends at 118.9 with 0.15 mm
           of half width and 0.2 mm of clearance.
strip:     the same 0.55 mm, now beside 4 mm of track, and no net class: longer than 3 times its width.
lie:       `tie` with a power.json that says the 2 grounds are kept apart.

`power.json` beside each board is written by hand: the statement of `apart` and `lie`, and what the
other power checks ask of the same board (what feeds J1, and what U1 takes).
"""

from __future__ import annotations

import sys
import uuid
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "tools"))
import kicadgen  # noqa: E402

HEADER = "Connector_PinHeader_2.54mm:PinHeader_1x03_P2.54mm_Vertical"
C0805 = "Capacitor_SMD:C_0805_2012Metric"
R0805 = "Resistor_SMD:R_0805_2012Metric"
SOT23 = "Package_TO_SOT_SMD:SOT-23"
TIE = "NetTie:NetTie-2_SMD_Pad0.5mm"
VARIANTS = ("tie", "apart", "floating", "loop", "crossing", "return", "thread", "neck", "strip", "lie")


def build(variant: str) -> kicadgen.Design:
    number = VARIANTS.index(variant) + 1
    d = kicadgen.Design(
        name="ground",
        namespace=uuid.UUID(f"6d1f0b52-3c7e-4a90-8b1d-2f6a9c4e70{number:02d}"),
        outline=(100.0, 100.0, 140.0, 120.0),
        copper_layers=2,
        track_width=0.3,
        clearance=0.2,
    )
    d.power_nets = {"GND": "GND", "GNDA": "GNDA", "VIN": "VCC"}
    d.flagged_nets = ["GND", "GNDA", "VIN"]
    split = variant in ("apart", "floating")
    far = "SIGA" if split else "SIG"

    def add(ref, symbol, value, footprint, at, nets, col, **more):
        d.add(ref, symbol, value, footprint, sch_at=(50.8 + 25.4 * col, 50.8), pcb_at=at, nets=nets, **more)

    head = "Connector_Generic:Conn_01x03"
    add("J1", head, "IN", HEADER, (103.0, 106.0), {"1": "VIN", "2": "SIG", "3": "GND"}, 0)
    add("J2", head, "OUT", HEADER, (137.0, 106.0), {"1": "VREF", "2": far, "3": "GNDA"}, 1)
    super_nets = {"2": "VIN", "3": "GND"}  # U1.1, its output, is open
    add("U1", "Power_Supervisor:MCP101-300D", "MCP101-300D", SOT23, (108.0, 103.0), super_nets, 2)
    add("C3", "Device:C", "100n", C0805, (112.0, 103.0), {"1": "GND", "2": "VIN"}, 3)
    add("C2", "Device:C", "100n", C0805, (132.0, 103.0), {"1": "GNDA", "2": "VREF"}, 4)
    add("R1", "Device:R", "10k", R0805, (112.0, 116.0), {"1": "SIG", "2": "GND"}, 5)
    add("R2", "Device:R", "10k", R0805, (128.0, 116.0), {"1": "GNDA", "2": far}, 6)
    chained = variant in ("return", "thread")
    if chained:
        add("U2", "Power_Supervisor:MCP101-300D", "MCP101-300D", SOT23, (116.0, 103.0), super_nets, 9)
    ties = [] if split else [("NT1", 112.0)]
    ties += [("NT2", 104.0)] if variant == "loop" else []
    for i, (ref, y) in enumerate(ties):
        nets = {"1": "GND", "2": "GNDA"}
        add(ref, "Device:NetTie_2", "tie", TIE, (120.0, y), nets, 7 + i, pcb_layer="B.Cu")
    if variant == "neck":
        d.net_class("Ground", ["GND"], width=0.8)
    for part in d.parts:
        part.hide_ref = True

    d.zone("GND", polygon=[(100.5, 100.5), (119.8, 100.5), (119.8, 119.5), (100.5, 119.5)], connect="solid")
    d.zone("GNDA", polygon=[(120.2, 100.5), (139.5, 100.5), (139.5, 119.5), (120.2, 119.5)], connect="solid")
    # VIN from J1.1 to U1.2, and round over U1 to C3.2; VREF from C2.2 to J2.1.
    d.track("VIN", [(103.0, 106.0), (105.05, 103.95), (107.0625, 103.95)], "F.Cu")
    d.track("VIN", [(105.05, 103.95), (105.05, 101.0), (112.9125, 101.0), (112.9125, 103.0)], "F.Cu")
    d.track("VREF", [(132.9125, 103.0), (134.0, 103.0), (137.0, 106.0)], "F.Cu")
    # SIG: J1.2 to R1.1, across the split, to R2.2 and J2.2.
    d.track("SIG", [(103.0, 108.54), (110.0, 108.54), (110.0, 114.9), (111.0875, 116.0)], "F.Cu")
    d.track(far, [(137.0, 108.54), (130.0, 108.54), (130.0, 114.9), (128.9125, 116.0)], "F.Cu")
    if variant == "crossing":
        d.track("SIG", [(110.0, 108.54), (130.0, 108.54)], "F.Cu")
    elif not split:
        d.track("SIG", [(110.0, 112.0), (130.0, 112.0)], "F.Cu")
    # Each ground pad's via.
    vias = {
        ("GND", 112.9125, 116.0): (114.5, 116.0),
        ("GNDA", 127.0875, 116.0): (125.5, 116.0),
        ("GNDA", 131.0875, 103.0): (129.5, 103.0),
        ("GND", 111.0875, 103.0): (111.0875, 105.0),
        ("GND", 108.9375, 103.0): (108.9375, 105.0),
    }
    if chained:  # VIN to U2.2, clear of C3.2 and of U2.1
        d.track("VIN", [(112.9125, 101.0), (113.9, 101.0), (113.9, 103.95), (115.0625, 103.95)], "F.Cu")
    if variant == "return":
        del vias[("GND", 108.9375, 103.0)]
        vias[("GND", 116.9375, 103.0)] = (118.5, 103.0)
        d.track("GND", [(108.9375, 103.0), (108.9375, 106.5), (116.9375, 106.5), (116.9375, 103.0)], "F.Cu")
    if variant == "thread":
        del vias[("GND", 108.9375, 103.0)], vias[("GND", 111.0875, 103.0)]
        square = [(108.5, 102.2), (118.2, 102.2), (118.2, 105.6), (108.5, 105.6)]
        d.zone("GND", layers=("F.Cu",), polygon=square, connect="solid")
        d.via("GND", 110.0, 104.8)
    for (net, x, y), at in vias.items():
        d.track(net, [(x, y), at], "F.Cu")
        d.via(net, *at)
    if variant in ("neck", "strip"):
        cut = [(101.05, 106.0), (118.9, 106.0)] + ([(118.9, 110.0)] if variant == "strip" else [])
        d.track("VIN", cut, "B.Cu", width=0.3)
    return d
