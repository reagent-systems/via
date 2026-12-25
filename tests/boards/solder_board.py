"""The board of the solderability fixtures (tools/solderability.py): a 3.3 V regulator in a WSON-6 with an
exposed pad, its 2 capacitors and a load resistor between 2 headers, GND poured on both faces.

`build(way)` returns the design; `way` is what 1 fixture gets wrong, and tests/boards/README.md says what
`workcenter drc` prints for each. No router runs: every track is drawn here.

    pass       every GND pad on thermal relief, 2 vias of 0.3 mm in U1's exposed pad, none in another pad
    relief     the pour on B.Cu solid: the headers' GND holes sink the iron's heat
    tombstone  C1 solid on the pour of F.Cu at its GND pad, on a track at the other
    web        U1's mask openings 0.09 mm out: 0.07 mm of mask between 2 pins 0.65 mm apart. The gate
               names it by `copper mask`, the check copper-defects' line, and by no line of solderability
    paste      1 opening over all of U1's exposed pad, and none over R1.2
    via        a via in C2's GND pad
    split      another board, `split()`: a module whose exposed pad is 9 squares with its vias between them
"""

from __future__ import annotations

import copy
import json
import sys
import uuid
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "tools"))
import kicadgen  # noqa: E402
from kicadgen import Q, atoms, child, children  # noqa: E402

CITES = {"espressif-esp32-wroom-32e": "figure 13, page 43"}
OVERHANG = "ESP32-WROOM-32E datasheet, version 2.1, figure 13, page 43: the antenna area, 18 x 6.19 mm"
HEADER = "Connector_PinHeader_2.54mm:PinHeader_1x02_P2.54mm_Vertical"
C0603 = "Capacitor_SMD:C_0603_1608Metric"
R0603 = "Resistor_SMD:R_0603_1608Metric"
WSON = "Package_SON:WSON-6-1EP_2x2mm_P0.65mm_EP1x1.6mm"
WAYS = ("pass", "relief", "tombstone", "web", "paste", "via")


def build(way: str) -> kicadgen.Design:
    if way == "split":
        return split()
    d = kicadgen.Design(
        name="solder",
        namespace=uuid.uuid5(uuid.UUID("0f6d1c52-93ab-4be7-8a40-5d0c7be1f2a6"), way),
        outline=(100.0, 100.0, 126.0, 114.0),
        clearance=0.2,
    )
    d.power_nets = {"+5V": "+5V", "+3V3": "+3V3", "GND": "GND"}
    d.flagged_nets = ["+5V", "GND"]
    d.place_designators = True
    d.add("J1", "Connector_Generic:Conn_01x02", "5V IN", HEADER, sch_at=(50.8, 76.2), pcb_at=(123.0, 106.0),
          nets={"1": "+5V", "2": "GND"})  # fmt: skip
    d.add("J2", "Connector_Generic:Conn_01x02", "LOAD", HEADER, sch_at=(152.4, 76.2), pcb_at=(103.0, 106.0),
          nets={"1": "+3V3", "2": "GND"})  # fmt: skip
    d.add("U1", "Regulator_Linear:TLV75533PDRV", "TLV75533P", WSON,
          sch_at=(101.6, 76.2), pcb_at=(113.0, 106.65),
          nets={"1": "+3V3", "3": "GND", "4": "+5V", "6": "+5V", "7": "GND"})  # fmt: skip
    d.add("C1", "Device:C", "1u", C0603, sch_at=(76.2, 83.82), pcb_at=(118.0, 106.0),
          nets={"1": "+5V", "2": "GND"})  # fmt: skip
    d.add("C2", "Device:C", "1u", C0603, sch_at=(121.92, 83.82), pcb_at=(109.0, 106.0),
          nets={"1": "GND", "2": "+3V3"})  # fmt: skip
    d.add("R1", "Device:R", "10k", R0603, sch_at=(137.16, 83.82), pcb_at=(109.0, 110.0),
          nets={"1": "+3V3", "2": "GND"})  # fmt: skip
    part = {p.ref: p for p in d.parts}
    for p in d.parts:  # a fixture's own change to a footprint, never the library's copy in memory
        p.footprint = copy.deepcopy(p.footprint)

    def at(ref: str, number: str) -> tuple[float, float]:
        box = d.pad_box(ref, number)
        return ((box.x1 + box.x2) / 2, (box.y1 + box.y2) / 2)

    # +5V: J1.1 over C1's row to pin 6, and round U1 to its enable, pin 4
    vin, en, c1, j1 = at("U1", "6"), at("U1", "4"), at("C1", "1"), at("J1", "1")
    d.track("+5V", [j1, (j1[0], 103.5), (c1[0], 103.5), c1, vin])
    d.track("+5V", [c1, (c1[0], en[1]), en])
    # +3V3: pin 1 to C2.2, up and over C2 to J2.1; R1.1 from J2.1
    vout, c2, j2, r1 = at("U1", "1"), at("C2", "2"), at("J2", "1"), at("R1", "1")
    d.track("+3V3", [vout, c2, (c2[0], 103.5), (j2[0], 103.5), j2])
    d.track("+3V3", [j2, (105.5, 106.0), (105.5, r1[1]), r1])
    pad = at("U1", "7")
    for dy in (-0.5, 0.5):
        d.via("GND", pad[0], round(pad[1] + dy, 4), size=0.6, drill=0.3)
    d.zone("GND", layers=("F.Cu",), thermal_gap=0.2, thermal_bridge=0.3)
    d.zone("GND", layers=("B.Cu",), connect="solid" if way == "relief" else "thermal")
    if way == "tombstone":
        part["C1"].zone_connect = 2
    if way == "web":
        for node in children(part["U1"].footprint.node, "pad"):
            if str(node[1]) and "F.Mask" in atoms(child(node, "layers")):
                node.append(["solder_mask_margin", "0.09"])
    if way == "paste":
        whole(part["U1"].footprint.node)
        bare = children(part["R1"].footprint.node, "pad")[1]
        kicadgen.set_child(bare, "layers", ["layers", Q("F.Cu"), Q("F.Mask")])
    if way == "via":
        x, y = at("C2", "1")
        d.via("GND", x, y, size=0.6, drill=0.3)
    return d


def split() -> kicadgen.Design:
    """An ESP32-WROOM-32E on KiCad's own footprint: its ground pad, 39, is 9 squares of 0.9 mm with 12 plated
    holes of 0.2 mm in the gaps between them, all of 1 number and all joined solid to a zone by the footprint.
    The antenna starts at the board's upper edge and hangs in the air."""
    x, y = 120.0, 110.0
    d = kicadgen.Design(
        name="solder",
        namespace=uuid.uuid5(uuid.UUID("0f6d1c52-93ab-4be7-8a40-5d0c7be1f2a6"), "split"),
        outline=(x - 13.0, y - 6.5, x + 13.0, y + 22.0),
        clearance=0.2,
    )
    d.power_nets = {"+3V3": "+3V3", "GND": "GND"}
    d.flagged_nets = ["+3V3", "GND"]
    d.add("J1", "Connector_Generic:Conn_01x02", "3V3 IN", HEADER, sch_at=(50.8, 50.8),
          pcb_at=(x - 3.0, y + 17.0), nets={"1": "+3V3", "2": "GND"})  # fmt: skip
    # The symbol of the WROOM-32: the same 39 pins, where the 32E's draws its 4 ground pins as 1.
    d.add("U1", "RF_Module:ESP32-WROOM-32", "ESP32-WROOM-32E", "RF_Module:ESP32-WROOM-32E",
          sch_at=(127.0, 88.9), pcb_at=(x, y),
          nets={"1": "GND", "2": "+3V3", "3": "EN", "4": "GND", "5": "GND", "15": "GND", "38": "GND", "39": "GND",
                "35": "TXD0", "34": "RXD0", "25": "BOOT"})  # fmt: skip
    d.add("C1", "Device:C", "10u", C0603, sch_at=(76.2, 50.8), pcb_at=(x - 7.0, y + 17.0),
          nets={"1": "+3V3", "2": "GND"})  # fmt: skip
    d.add("R1", "Device:R", "10k", R0603, sch_at=(88.9, 50.8), pcb_at=(x - 7.0, y + 14.9), pcb_rot=180,
          nets={"1": "+3V3", "2": "EN"})  # fmt: skip
    # What the checks of the pins ask of any ESP32 board (tools/decoupling.py, powerup.py, debugaccess.py):
    # C2 by the supply pin, its ground on a via of its own between the 2 tracks beside it; C3 from EN to
    # ground, the delay of the module's reset; and a bare pad on each line of the UART bootloader.
    d.add("C2", "Device:C", "100n", C0603, sch_at=(63.5, 50.8), pcb_at=(x - 11.25, y - 1.925), pcb_rot=270,
          nets={"1": "+3V3", "2": "GND"}, zone_connect=0)  # fmt: skip
    d.add("C3", "Device:C", "1u", C0603, sch_at=(101.6, 50.8), pcb_at=(x - 11.2, y + 11.0), pcb_rot=270,
          nets={"1": "EN", "2": "GND"}, zone_connect=0)  # fmt: skip
    # The 3 pads stand below the module, where a probe reaches them: each line runs down its right side.
    ways = (("TXD0", "35", x + 11.9, (x + 11.0, y + 20.8)), ("RXD0", "34", x + 11.1, (x + 10.2, y + 18.6)),
            ("BOOT", "25", x + 10.3, (x + 9.4, y + 16.4)))  # fmt: skip
    for k, (net, _pin, _down, pad) in enumerate(ways):
        d.add(f"TP{k + 1}", "Connector:TestPoint", net, "TestPoint:TestPoint_Pad_D1.0mm",
              sch_at=(177.8, 63.5 + 12.7 * k), pcb_at=pad, nets={"1": net})  # fmt: skip

    def at(ref: str, number: str) -> tuple[float, float]:
        box = d.pad_box(ref, number)
        return ((box.x1 + box.x2) / 2, (box.y1 + box.y2) / 2)

    vdd, en, c1, j1 = at("U1", "2"), at("U1", "3"), at("C1", "1"), at("J1", "1")
    pull, held = at("R1", "1"), at("R1", "2")
    row = y + 16.0  # +3V3 between R1 and C1
    left = x - 12.1
    d.track("+3V3", [vdd, (left, vdd[1]), (left, row), (c1[0], row), (pull[0], row), (j1[0], row), j1])
    d.track("+3V3", [(c1[0], row), c1])
    d.track("+3V3", [(pull[0], row), pull])
    d.track("EN", [en, (x - 10.25, en[1]), (x - 10.25, held[1]), held])
    by, ground = at("C2", "1"), at("C2", "2")
    d.track("+3V3", [(left, by[1]), by])
    d.track("GND", [ground, (ground[0], ground[1] + 1.45)])
    d.via("GND", ground[0], round(ground[1] + 1.45, 4))
    delay, low = at("C3", "1"), at("C3", "2")  # C3 in the same lane further down, off EN's own track
    d.track("EN", [(x - 10.25, delay[1]), delay])
    d.track("GND", [low, (low[0], low[1] + 1.45)])
    d.via("GND", low[0], round(low[1] + 1.45, 4))
    for net, pin, down, (tx, ty) in ways:
        px, py = at("U1", pin)
        d.track(net, [(px, py), (down, py), (down, ty), (tx, ty)])
    d.zone("GND", layers=("F.Cu", "B.Cu"), thermal_gap=0.2, thermal_bridge=0.3)
    d.rules = {"min_through_hole_diameter": 0.2}
    said = {
        "part-clearance": {"overhang": {"U1": {"mm": 6.25, "source": OVERHANG}}},
        "fiducials-tooling": {"assembler": "by hand", "why": "a fixture of the gates: nobody builds it"},
    }
    d.files["mechanical.json"] = json.dumps(said, indent=2) + "\n"
    for part in d.parts:  # the fixture is about copper: no designator to place
        part.hide_ref = True
    return d


def whole(footprint: list) -> None:
    """The stencil's windows over the exposed pad taken out, and the pad printed over all of its area."""
    footprint[:] = [n for n in footprint if not (isinstance(n, list) and n[0] == "pad" and not str(n[1]))]
    for node in children(footprint, "pad"):
        if str(node[1]) == "7":
            kicadgen.set_child(node, "layers", ["layers", Q("F.Cu"), Q("F.Mask"), Q("F.Paste")])
