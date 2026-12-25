"""The board of the return path fixtures: an oscillator X1 whose output goes to pin 2 of J1, on 4 layers.

`build(fault)` returns the design with no fault, or with 1 planted. Each fixture's `design.py` names its
own, and `tests/boards/README.md` says what each makes the DRC gate print. Nothing on the board declares
the net fast, and its name, T1, says nothing: the check finds it at X1, an oscillator.

    ""      T1 runs on F.Cu over the ground on In1.Cu, and at x = 118 mm by a via to B.Cu, over the ground
            on In2.Cu; a ground via stands 1 mm from that via and joins the 2 planes
    split   the plane on In1.Cu is 2 pours with a 0.3 mm gap at x = 124 to 124.3 mm, under T1
    slot    4 vias of +3V3 in a row 1.2 mm apart, 2 on each side of T1: the holes the plane on In1.Cu
            keeps round them (0.3 mm of via and 0.5 mm of clearance) run together into 1 slot, 5.2 mm
            long, and T1 crosses it between the second and the third: 2 x sqrt(0.8^2 - 0.6^2) = 1.06 mm
    power   In1.Cu is poured with +3V3, and T1 on F.Cu has its ground behind it, on In2.Cu;
            the ground via is left out, for it would join 1 plane alone
    none    no pour at all: GND is a track
    via     the ground via beside the via of T1 is left out: the nearest is C1's, 13.48 mm away

Every track is drawn here: the boards are written with `workcenter design`, not routed.
"""

from __future__ import annotations

import json
import uuid

# `workcenter design` puts Via's tools/ on the import path before it loads a design file.
import kicadgen

FAULTS = ("", "split", "slot", "power", "none", "via")
PAGE = (100.3, 100.3, 139.7, 115.7)


def pour(d: kicadgen.Design, net: str, layer: str, x0: float = PAGE[0], x1: float = PAGE[2]) -> None:
    corners = [(x0, PAGE[1]), (x1, PAGE[1]), (x1, PAGE[3]), (x0, PAGE[3])]
    # Thermal relief at J1's pins: the DRC gate fails a plated pin joined solid to a plane (solderability,
    # tools/solderability.py). A via is joined solid, as KiCad joins every via.
    d.zone(net, layers=(layer,), polygon=corners, clearance=0.5)


def build(fault: str = "") -> kicadgen.Design:
    if fault not in FAULTS:
        raise ValueError(f"{fault!r} is no fault of this board: {', '.join(FAULTS[1:])}")
    d = kicadgen.Design(
        name="clock",
        namespace=uuid.UUID("3e1b7a90-5c2d-4f68-9a47-c0d8e6f21b35"),
        outline=(100.0, 100.0, 140.0, 116.0),
        copper_layers=4,
        track_width=0.2,
        clearance=0.2,
    )
    d.power_nets = {"+3V3": "+3V3", "GND": "GND"}
    d.flagged_nets = ["+3V3", "GND"]
    # mechanical.json: who places the surface-mount part, which the DRC gate asks (tools/fiducials.py).
    why = "a fixture of the gates: nobody builds it"
    by_hand = {"fiducials-tooling": {"assembler": "by hand", "why": why}}
    d.files["mechanical.json"] = json.dumps(by_hand, indent=2) + "\n"
    d.add("J1", "Connector_Generic:Conn_01x03", "HOST",
          "Connector_PinHeader_2.54mm:PinHeader_1x03_P2.54mm_Vertical", sch_at=(50.8, 76.2),
          pcb_at=(104.0, 105.46), nets={"1": "+3V3", "2": "T1", "3": "GND"})  # fmt: skip
    d.add("X1", "Oscillator:ASE-xxxMHz", "ASE-25.000MHZ",
          "Oscillator:Oscillator_SMD_Abracon_ASE-4Pin_3.2x2.5mm",
          sch_at=(101.6, 76.2), pcb_at=(134.0, 108.0),
          nets={"1": "+3V3", "2": "GND", "3": "T1", "4": "+3V3"})  # fmt: skip
    # X1's own capacitor, which the DRC gate asks (tools/decoupling.py): level with Vdd on its left, its
    # ground pad on a via of its own, on the line the ground track of the board with no plane runs along.
    d.add("C1", "Device:C", "100n", "Capacitor_SMD:C_0603_1608Metric", sch_at=(88.9, 91.44),
          pcb_at=(130.5, 107.95), pcb_rot=270.0, nets={"1": "+3V3", "2": "GND"})  # fmt: skip
    d.designator("C1", 128.4, 107.95)  # on its left: X1's pads are on its right
    d.track("+3V3", [(132.95, 107.175), (130.5, 107.175)], "F.Cu")
    d.track("GND", [(130.5, 108.725), (130.5, 110.54)], "F.Cu")
    d.via("GND", 130.5, 110.54)
    d.track("T1", [(135.05, 107.175), (135.05, 105.5), (118.0, 105.5)], "F.Cu")
    d.via("T1", 118.0, 105.5)
    d.track("T1", [(118.0, 105.5), (115.5, 108.0), (104.0, 108.0)], "B.Cu")
    d.track(
        "+3V3", [(132.95, 107.175), (132.95, 112.5), (102.0, 112.5), (102.0, 105.46), (104.0, 105.46)], "F.Cu"
    )
    d.track("GND", [(135.05, 108.825), (135.05, 110.54)], "F.Cu")
    d.via("GND", 135.05, 110.54)
    if fault == "none":
        d.track("GND", [(135.05, 110.54), (104.0, 110.54)], "B.Cu")
        return d
    if fault not in ("via", "power"):
        d.via("GND", 118.0, 106.5)
    if fault == "power":
        # The plane of +3V3 hangs on 2 points, J1 pin 1 by its thermal relief and this via: on J1's pin
        # alone KiCad calls the relief starved, its spokes on copper that joins nothing else.
        d.via("+3V3", 132.95, 112.5)
    if fault == "split":
        pour(d, "GND", "In1.Cu", x1=124.0)
        pour(d, "GND", "In1.Cu", x0=124.3)
    else:
        pour(d, "+3V3" if fault == "power" else "GND", "In1.Cu")
    pour(d, "GND", "In2.Cu")
    if fault == "slot":
        for y in (103.7, 104.9, 106.1, 107.3, 112.5):
            d.via("+3V3", 124.0, y)
        d.track("+3V3", [(124.0, 103.7), (124.0, 112.5)], "B.Cu")
        for y in (103.7, 106.1):  # each via on 2 layers: none is left dangling
            d.track("+3V3", [(124.0, y), (124.0, y + 1.2)], "F.Cu")
    return d
