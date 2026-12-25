"""The board of the parts list's fixtures: `pass-bom` and the `fail-bom-*` (check id bom-consistency).

A 3-pin header J1 (VCC, OUT, GND), a divider of R1 and R2, 10k 1 %, and C1, 100 nF 16 V, on OUT. GND is
poured on both faces; VCC and OUT are drawn here, so no router runs. `parts.csv` buys each part by a
number whose maker's document says its package, its value and its ratings (rules/bom/part-numbers.json).
Each fixture's own `design.py` calls `build()` with its variant, which breaks 1 thing:

package:   R1 and R2 are bought as CRCW040210K0FKEA, a 0402 part, for a 0603 footprint.
value:     C1 is bought as VJ0603Y103KXJAC, 10 nF, for 100 nF.
rating:    the schematic asks for 100 nF at 25 V, and VJ0603Y104KXJAC is a 16 V part.
number:    R1 and R2 are bought as CRCW060310K0FK, which lacks its packaging code.
quantity:  parts.csv says 1 resistor a board, and the board fits 2.
unlisted:  parts.csv has no row for C1: not judged, so only --strict fails.
unplaced:  C1's footprint is excluded from the placement file, and the parts list buys it.
unbought:  C1 is excluded from the BOM in the schematic and on the board, and the board places it.
left-out:  C1's Value says DNP and nothing marks the part so: it is fitted.

Regenerate with `workcenter design tests/boards/<fixture>/design.py`.
"""

from __future__ import annotations

import json
import sys
import uuid
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "tools"))
import kicadgen  # noqa: E402

VARIANTS = ("pass", "package", "value", "rating", "number", "quantity", "unlisted", "unplaced", "unbought")
VARIANTS += ("left-out",)
R_0603 = "Resistor_SMD:R_0603_1608Metric"
C_0603 = "Capacitor_SMD:C_0603_1608Metric"
HEADER = "Connector_PinHeader_2.54mm:PinHeader_1x03_P2.54mm_Vertical"
CAP = {"rating": "100n 25V", "left-out": "100n 16V DNP"}
RESISTOR = {"package": "CRCW040210K0FKEA", "number": "CRCW060310K0FK"}


def rows(variant: str) -> str:
    """parts.csv: the header `procure` reads, and 1 row for each Value and footprint."""
    cap = "VJ0603Y103KXJAC" if variant == "value" else "VJ0603Y104KXJAC"
    lines = [
        "Value,Footprint,Qty,Manufacturer,MPN,Supplier,SKU,Pack,Breaks",
        f"DIVIDER,{HEADER},1,Sullins,PREC003SAAN-RC,,,,",
        f"10k 1%,{R_0603},{1 if variant == 'quantity' else 2},Vishay,"
        f"{RESISTOR.get(variant, 'CRCW060310K0FKEA')},,,,",
        f"{CAP.get(variant, '100n 16V')},{C_0603},1,Vishay,{cap},,,,",
    ]
    return "\n".join(lines[:3] if variant in ("unlisted", "unbought") else lines) + "\n"


def build(variant: str = "pass") -> kicadgen.Design:
    d = kicadgen.Design(
        name="bom",
        namespace=uuid.uuid5(uuid.UUID("5e0c6f8a-7a4e-4d0b-9c55-3f1d2b7a9e10"), variant),
        outline=(100.0, 100.0, 120.0, 116.0),
        copper_layers=2,
        track_width=0.3,
        clearance=0.2,
    )
    d.power_nets = {"VCC": "VCC", "GND": "GND"}
    d.flagged_nets = ["VCC", "GND"]
    d.add("J1", "Connector_Generic:Conn_01x03", "DIVIDER", HEADER, sch_at=(50.8, 50.8),
          pcb_at=(104.0, 105.0), nets={"1": "VCC", "2": "OUT", "3": "GND"})  # fmt: skip
    d.add("R1", "Device:R", "10k 1%", R_0603, sch_at=(76.2, 50.8), pcb_at=(110.0, 105.0),
          nets={"1": "VCC", "2": "OUT"})  # fmt: skip
    d.add("R2", "Device:R", "10k 1%", R_0603, sch_at=(101.6, 50.8), pcb_at=(110.0, 109.0),
          nets={"1": "OUT", "2": "GND"})  # fmt: skip
    d.add("C1", "Device:C", CAP.get(variant, "100n 16V"), C_0603, sch_at=(127.0, 50.8),
          pcb_at=(110.0, 112.5), nets={"1": "OUT", "2": "GND"})  # fmt: skip
    mark = {"unplaced": "exclude_from_pos_files", "unbought": "exclude_from_bom"}.get(variant)
    if mark:
        c1 = next(p for p in d.parts if p.ref == "C1")
        kicadgen.child(c1.footprint.node, "attr").append(mark)
    # Thermal relief: the DRC gate fails a plated pin and 1 end of a chip part joined solid to a pour
    # (solderability, tools/solderability.py).
    d.zone("GND", layers=("F.Cu", "B.Cu"), thermal_gap=0.15, thermal_bridge=0.25)
    left, right = 110.0 - 0.825, 110.0 + 0.825  # the pads of a 0603 at (110, y)
    d.track("VCC", [(104.0, 105.0), (left, 105.0)], "F.Cu")
    d.track("OUT", [(right, 105.0), (right, 107.0), (left, 107.0)], "F.Cu")
    d.track("OUT", [(104.0, 107.54), (left, 107.54), (left, 112.5)], "F.Cu")
    d.track("OUT", [(left, 107.0), (left, 107.54)], "F.Cu")
    # mechanical.json: who places the surface-mount parts, which the DRC gate asks (tools/fiducials.py).
    why = "a fixture of the gates: nobody builds it"
    by_hand = {"fiducials-tooling": {"assembler": "by hand", "why": why}}
    d.files = {"parts.csv": rows(variant), "mechanical.json": json.dumps(by_hand, indent=2) + "\n"}
    return d
