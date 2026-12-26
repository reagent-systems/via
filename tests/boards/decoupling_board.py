"""The board of the decoupling fixtures: 2 logic buffers in a row on +3V3, each with its capacitor.

`build(fault)` returns the design with no fault, or with 1 planted. ERC and KiCad's own DRC pass on each;
tools/decoupling.py fails each planted one, in the DRC gate. Every track is drawn here: no router runs.

    ""         C1 stands 1.7 mm from U1's VCC pin and C2 1.7 mm from U2's, each with a via to GND by it
    missing    neither capacitor is there: +3V3 has none
    far        C1 stands 11 mm from U1's VCC pin, and C2, U2's, 9.3 mm of track from it
    long       C1 stands where it does on the sound board, and its track goes 30 mm round to the pin
    shared     C2 is left out, and C1 stands between the 2 VCC pins, 3.6 mm from each
    value      C1 and C2 are 1 pF
    return     C1's ground pad reaches the ground plane by 11 mm of track
"""

from __future__ import annotations

import json
import uuid

# `workcenter design` puts Via's tools/ on the import path before it loads a design file.
import kicadgen

FAULTS = ("", "missing", "far", "long", "shared", "value", "return")
HEADER_2 = "Connector_PinHeader_2.54mm:PinHeader_1x02_P2.54mm_Vertical"
HEADER_3 = "Connector_PinHeader_2.54mm:PinHeader_1x03_P2.54mm_Vertical"
SOT_23_5 = "Package_TO_SOT_SMD:SOT-23-5"
C_0603 = "Capacitor_SMD:C_0603_1608Metric"
R_0603 = "Resistor_SMD:R_0603_1608Metric"
RAIL_X = 114.2  # +3V3 runs down the board here, right of both buffers
VCC1, VCC2 = (113.1375, 109.05), (113.1375, 117.05)  # pin 5 of each


def build(fault: str = "") -> kicadgen.Design:
    if fault not in FAULTS:
        raise ValueError(f"{fault!r} is no fault of this board: {', '.join(FAULTS[1:])}")
    d = kicadgen.Design(
        name="buffers",
        namespace=uuid.UUID("5d0f7a34-6c1b-4a0e-9b7a-2f3f0d9c1e60"),
        outline=(100.0, 100.0, 132.0, 125.0),
        sheet="A4",
        copper_layers=2,
        track_width=0.3,
        clearance=0.2,
    )
    d.power_nets = {"+3V3": "+3V3", "GND": "GND"}
    d.flagged_nets = ["+3V3", "GND"]
    d.defined_nets = {"IN": "the source on J2 pin 1 drives it"}
    d.add("J1", "Connector_Generic:Conn_01x02", "3V3 IN", HEADER_2, sch_at=(50.8, 76.2),
          pcb_at=(103.0, 104.0), nets={"1": "+3V3", "2": "GND"})  # fmt: skip
    d.add("J2", "Connector_Generic:Conn_01x03", "SIGNAL", HEADER_3, sch_at=(50.8, 127.0),
          pcb_at=(103.0, 112.0), nets={"1": "IN", "2": "OUT", "3": "GND"})  # fmt: skip
    # What the other checks of the gates ask of any board: who places the parts (tools/fiducials.py), each
    # part's number (tools/landpattern.py), and a level on U1's input while nothing is plugged into J2
    # (tools/floating_inputs.py): R1 pulls it down, with a via to the ground pour at its other pad.
    by_hand = {
        "fiducials-tooling": {"assembler": "by hand", "why": "a fixture of the gates: nobody builds it"}
    }
    d.files["mechanical.json"] = json.dumps(by_hand, indent=2) + "\n"
    d.files["parts.csv"] = (
        "Value,Footprint,Qty,Manufacturer,MPN,Supplier,SKU,Pack,Breaks\n"
        f"SN74LVC1G17,{SOT_23_5},2,Texas Instruments,SN74LVC1G17DBVR,,,,\n"
        f"100n,{C_0603},2,Vishay,VJ0603Y104KXJAC,,,,\n"
        f"100k,{R_0603},1,Vishay,CRCW0603100KFKEA,,,,\n"
    )
    d.add("R1", "Device:R", "100k", R_0603, sch_at=(76.2, 139.7), pcb_at=(107.0, 108.5), pcb_rot=90.0,
          nets={"1": "IN", "2": "GND"})  # fmt: skip
    d.track("IN", [(107.0, 110.0), (107.0, 109.325)])
    d.track("GND", [(107.0, 107.675), (107.0, 106.4)])
    d.via("GND", 107.0, 106.4)
    for ref, y, sx, a, out in (("U1", 110.0, 101.6, "IN", "MID"), ("U2", 118.0, 152.4, "MID", "OUT")):
        d.add(ref, "74xGxx:74LVC1G17", "SN74LVC1G17", SOT_23_5, sch_at=(sx, 127.0), pcb_at=(112.0, y),
              nets={"2": a, "3": "GND", "4": out, "5": "+3V3"})  # fmt: skip

    farads = "1p" if fault == "value" else "100n"
    c1 = {"far": (125.0, 109.05), "shared": (116.0, 113.05)}.get(fault, (116.0, 109.05))
    fitted = {"missing": [], "shared": [("C1", c1)]}.get(fault, [("C1", c1), ("C2", (116.0, 117.05))])
    for i, (ref, at) in enumerate(fitted):
        d.add(ref, "Device:C", farads, C_0603, sch_at=(101.6 + 50.8 * i, 76.2), pcb_at=at,
              nets={"1": "+3V3", "2": "GND"})  # fmt: skip
        plus, minus = (at[0] - 0.775, at[1]), (at[0] + 0.775, at[1])
        if fault == "long" and ref == "C1":
            d.track("+3V3", [plus, (plus[0], 105.5), (125.0, 105.5), (125.0, 104.0), (RAIL_X, 104.0)])
        else:
            d.track("+3V3", [(RAIL_X, at[1]), plus])
        gnd = (minus[0] + (11.8 if fault == "return" and ref == "C1" else 1.4), minus[1])
        d.track("GND", [minus, gnd])
        d.via("GND", *gnd)

    d.track("+3V3", [(103.0, 104.0), (RAIL_X, 104.0), (RAIL_X, 109.05), (RAIL_X, 117.05), VCC2])
    d.track("+3V3", [(RAIL_X, 109.05), VCC1])
    d.track("IN", [(103.0, 112.0), (107.0, 112.0), (107.0, 110.0), (110.8625, 110.0)])
    d.track("MID", [(113.1375, 110.95), (113.1375, 114.0), (109.0, 114.0), (109.0, 118.0), (110.8625, 118.0)])
    d.track("OUT", [(113.1375, 118.95), (113.1375, 121.8), (106.0, 121.8), (106.0, 114.54), (103.0, 114.54)])
    for y in (110.95, 118.95):  # pin 3 of each buffer
        d.track("GND", [(110.8625, y), (110.8625, y + 1.3)])
        d.via("GND", 110.8625, y + 1.3)
    d.zone("GND", layers=("B.Cu",))
    return d
