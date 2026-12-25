"""The boards of the review fixtures, `pass-review` and `fail-review`: KiCad projects with no design file.

A 3-way terminal block J1 (5 V, a signal, ground) where a cable enters the device, an ESD protector D1 at
its side, a TLV75533 regulator from 5 V to 3.3 V, a logic buffer on the signal, and a header J2 inside the
device. Neither folder holds a `design.py`, a `ratings.json` or a `board-rules.json`: `workcenter review`
gets what a hand-drawn board gives it, the KiCad files and a parts list. This script draws both;
`python3 tests/boards/review_board.py` writes them again.

`fail-review` holds 5 faults, 1 for each check that must find it:

    open pin      U1's EN (pin 3) is left open with no mark: KiCad's ERC, `pin_not_connected`
    gap           the track of SIG_R passes 0.1 mm from U2's pad 1, under the class's 0.2 mm: KiCad's DRC
    open net      no copper joins +3V3 at C2 to C3 and U2's supply pin: KiCad's DRC, `unconnected_items`
    no protector  the signal's pin of J1 has no ESD protector: `ti-slva680a-esd`
    derating      C1, on the 5 V input, is a 6.3 V part: `nasa-eee-inst-002`
"""

from __future__ import annotations

import re
import sys
import uuid
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "tools"))
import hostos  # noqa: E402
import kicadgen  # noqa: E402

CITES = {"ti-slva680a": "section 2.3, page 6"}

HERE = Path(__file__).resolve().parent
TERMINAL = "TerminalBlock_Phoenix:TerminalBlock_Phoenix_MPT-0,5-3-2.54_1x03_P2.54mm_Horizontal"
HEADER_3 = "Connector_PinHeader_2.54mm:PinHeader_1x03_P2.54mm_Vertical"
SOT_23_5 = "Package_TO_SOT_SMD:SOT-23-5"
SC_70 = "Package_TO_SOT_SMD:SOT-323_SC-70"
R_0603 = "Resistor_SMD:R_0603_1608Metric"
C_0603 = "Capacitor_SMD:C_0603_1608Metric"
C_0805 = "Capacitor_SMD:C_0805_2012Metric"
PARTS = f"""\
Value,Footprint,Qty,Manufacturer,MPN,Supplier,SKU,Pack,Breaks
TLV75533P,{SOT_23_5},1,Texas Instruments,TLV75533PDBVR,,,,
SN74AUP1G17,{SOT_23_5},1,Texas Instruments,SN74AUP1G17DBVR,,,,
TPD2E2U06,{SC_70},1,Texas Instruments,TPD2E2U06DCKR,,,,
100k,{R_0603},1,Vishay,CRCW0603100KFKEA,,,,
100n,{C_0603},1,Vishay,VJ0603Y104KXJAC,,,,
10u 16V,{C_0805},1,made up,FIXTURE-10U-16V,,,,
10u 6.3V,{C_0603},1,made up,FIXTURE-10U-6V3,,,,
"""


def build(faults: bool = False) -> kicadgen.Design:
    d = kicadgen.Design(
        name="sensor",
        namespace=uuid.UUID(
            "5d0a7c42-3e19-4b6f-a1d8-92c4e7b05f12" if faults else "5d0a7c42-3e19-4b6f-a1d8-92c4e7b05f11"
        ),
        outline=(98.0, 98.0, 138.0, 119.0),
        sheet="A4",
        place_designators=True,
    )
    d.power_nets = {"+5V": "+5V", "+3V3": "+3V3", "GND": "GND"}
    d.flagged_nets = ["+5V", "GND"]
    d.add("J1", "Connector_Generic:Conn_01x03", "5V SIG GND", TERMINAL, sch_at=(38.1, 76.2),
          pcb_at=(103.0, 106.0), pcb_rot=270, nets={"1": "+5V", "2": "SIG", "3": "GND"})  # fmt: skip
    d.add("D1", "Power_Protection:TPD2E2U06DCK", "TPD2E2U06", SC_70, sch_at=(63.5, 101.6),
          pcb_at=(109.0, 107.27),
          nets={"1": "+5V", "2": "+5V" if faults else "SIG", "3": "GND"})  # fmt: skip
    c1 = ("10u 6.3V", C_0603) if faults else ("10u 16V", C_0805)
    d.add("C1", "Device:C", *c1, sch_at=(76.2, 83.82), pcb_at=(115.5, 105.0), pcb_rot=270,
          nets={"1": "+5V", "2": "GND"})  # fmt: skip
    d.add("U1", "Regulator_Linear:TLV75533PDBV", "TLV75533P", SOT_23_5, sch_at=(101.6, 76.2),
          pcb_at=(120.0, 105.0),
          nets={"1": "+5V", "2": "GND", "5": "+3V3"} | ({} if faults else {"3": "+5V"}))  # fmt: skip
    d.add("C2", "Device:C", "10u 6.3V", C_0603, sch_at=(127.0, 83.82), pcb_at=(124.5, 104.9), pcb_rot=270,
          nets={"1": "+3V3", "2": "GND"})  # fmt: skip
    d.add("R1", "Device:R", "100k", R_0603, sch_at=(76.2, 127.0), pcb_at=(116.0, 112.0),
          nets={"1": "SIG", "2": "SIG_R"})  # fmt: skip
    d.add("U2", "74xGxx:74AUP1G17", "SN74AUP1G17", SOT_23_5, sch_at=(114.3, 127.0), pcb_at=(124.0, 112.0),
          nets={"2": "SIG_R", "3": "GND", "4": "OUT", "5": "+3V3"})  # fmt: skip
    d.add("C3", "Device:C", "100n", C_0603, sch_at=(146.05, 134.62), pcb_at=(128.0, 111.9), pcb_rot=270,
          nets={"1": "+3V3", "2": "GND"})  # fmt: skip
    d.add("J2", "Connector_Generic:Conn_01x03", "LOGIC", HEADER_3, sch_at=(177.8, 101.6),
          pcb_at=(134.0, 106.0), nets={"1": "+3V3", "2": "OUT", "3": "GND"})  # fmt: skip
    # Thermal relief, narrow enough for 2 spokes at a 0603's pad: the DRC gate fails a plated pin and 1 end
    # of a chip part joined solid to a pour (solderability, tools/solderability.py).
    d.zone("GND", layers=("F.Cu", "B.Cu"), thermal_gap=0.15, thermal_bridge=0.25)

    at = d.pad_at
    # +5V: the connector, the protector, C1, U1 and its enable pin.
    # Every corner is square: J1's track meets the line from D1 up to U1 at 90 degrees. Drawn through D1's
    # pad from J1's, it met that line at 83.1 degrees (copper-defects).
    j1, d1, u1, c1 = at("J1", "1"), at("D1", "1"), at("U1", "1"), at("C1", "1")
    d.track("+5V", [j1, (d1[0], j1[1])], "F.Cu", width=0.5)
    d.track("+5V", [d1, (d1[0], u1[1]), u1], "F.Cu", width=0.5)
    if faults:
        d.track("+5V", [d1, at("D1", "2")], "F.Cu")
    if c1[1] != u1[1]:  # the 0805's pad lies on that line; a track from it to the line has no length
        d.track("+5V", [c1, (c1[0], u1[1])], "F.Cu", width=0.5)
    if not faults:
        d.track("+5V", [at("U1", "3"), (117.3, at("U1", "3")[1]), (117.3, u1[1])], "F.Cu")
    # +3V3: U1, C2, J2, and down to C3 and U2.
    out, supply = at("U1", "5"), at("U2", "5")
    top = out[1]
    d.track("+3V3", [out, (at("J2", "1")[0], top), at("J2", "1")], "F.Cu", width=0.5)
    d.track("+3V3", [at("C2", "1"), (at("C2", "1")[0], top)], "F.Cu", width=0.5)
    c3 = at("C3", "1")
    d.track("+3V3", [supply, (c3[0], supply[1]), c3], "F.Cu", width=0.4)
    if not faults:
        d.track("+3V3", [c3, (c3[0], top)], "F.Cu", width=0.4)
    # SIG: the connector, the protector, R1; past it to the buffer.
    r1, r2, a = at("R1", "1"), at("R1", "2"), at("U2", "2")
    if faults:
        d.track("SIG", [at("J1", "2"), (106.0, at("J1", "2")[1]), (106.0, r1[1]), r1], "F.Cu")
        # the pad is 0.6 mm high: the track's edge passes 0.1 mm under it
        y = at("U2", "1")[1] + 0.3 + 0.1 + d.track_width / 2
        d.track("SIG_R", [r2, (119.5, r2[1]), (120.0, y), (a[0], y), a], "F.Cu")
    else:
        d2 = at("D1", "2")
        d.track("SIG", [at("J1", "2"), d2, (d2[0], r1[1]), r1], "F.Cu")
        d.track("SIG_R", [r2, a], "F.Cu")
    # OUT: the buffer to the header.
    y4, j2 = at("U2", "4"), at("J2", "2")
    d.track("OUT", [y4, (y4[0], 115.0), (131.0, 115.0), (131.0, j2[1]), j2], "F.Cu")
    d.files = {"parts.csv": PARTS}
    return d


def draw(faults: bool, folder: Path) -> list[Path]:
    """The project's files in `folder`. The generator marks every open pin with a cross; the mark of U1's
    EN is taken out, as a pin a person forgot has none."""
    design = build(faults)
    files = design.write(folder)
    if faults:
        sch = folder / "sensor.kicad_sch"
        text = sch.read_text(encoding="utf-8")
        part = next(p for p in design.parts if p.ref == "U1")
        x, y, *_ = design._pin_point(part, part.symbol.pin("3"))
        mark = rf"\t\(no_connect\n\t\t\(at {re.escape(f'{x:g} {y:g}')}\)\n\t\t\(uuid \"[^\"]+\"\)\n\t\)\n"
        text, count = re.subn(mark, "", text)
        if count != 1:
            raise RuntimeError(f"the no-connect of U1 pin 3 stands {count} times")
        hostos.write_text(sch, text)
    return files


if __name__ == "__main__":
    for name, faults in (("pass-review", False), ("fail-review", True)):
        draw(faults, HERE / name)
