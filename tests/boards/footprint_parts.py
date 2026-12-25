"""The boards of the `footprint-drawing` fixtures: parts on the pads of their package, and on others.

Every pin of every part stands on no net, so nothing is routed and KiCad's own DRC finds no error: what
fails on these boards is the package alone (tools/landpattern.py). Each fixture's own `design.py` calls
`build()` with its variant, and holds beside it the parts.csv of its part numbers; regenerate with
`workcenter design tests/boards/<fixture>/design.py`.

pass       each part on the footprint of its package, 1 of them turned by 90 degrees and 1 on the back
package    each part on the library's footprint of a package that looks like its own:
             U1  a 5-lead SC-70 (0.65 mm pitch) on a SOT-23-5 (0.95 mm)
             U2  a 6-lead SOT-23 on a SOT-23-5
             U3  a wide SOIC-16 (10.3 mm over its leads) on the narrow one (6 mm)
             C1  an 0805 capacitor on an 0402's pads
pads       each part on a footprint of the project's own, made.pretty, that has 1 thing wrong:
             U1  a SOT-23-5 numbered as seen from below
             U2  a WSON-6 with no pad under its exposed one
             U3  the name SOT-23-5 on a pitch of 0.8 mm, and no part number
             J1  a 3-pin header of 2 mm pitch for one of 2.54 mm
             J2  a 2-pin header with holes of 0.8 mm for a square pin of 0.64 mm
unjudged   U1 has no part number, and nobody has the drawing of Y1's
"""

from __future__ import annotations

import sys
import uuid
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "tools"))
import kicadgen  # noqa: E402

SOT = "Package_TO_SOT_SMD:"
BUFFER, CHARGER, LDO = "74xGxx:74LVC1G17", "Battery_Management:BQ21040DBV", "Regulator_Linear:TLV75533PDRV"
EXPANDER, C, HEADER = "Interface_Expansion:TCA9534", "Device:C", "Connector_Generic:Conn_01x0"
PIN_HEADER = "Connector_PinHeader_2.54mm:PinHeader_1x0{}_P2.54mm_Vertical"
WSON = "Package_SON:WSON-6-1EP_2x2mm_P0.65mm_EP1x1.6mm"

# (reference, symbol, Value, footprint) of each variant's parts
PARTS = {
    "pass": [
        ("U1", BUFFER, "SN74LVC1G17", SOT + "SOT-23-5"),
        ("U2", CHARGER, "BQ21040", SOT + "SOT-23-6"),
        ("U3", EXPANDER, "TCA9534", "Package_SO:SOIC-16W_7.5x10.3mm_P1.27mm"),
        ("U4", LDO, "TLV75533P", WSON),
        ("C1", C, "470n", "Capacitor_SMD:C_0805_2012Metric"),
        ("J1", HEADER + "3", "IN", PIN_HEADER.format(3)),
    ],
    "package": [
        ("U1", BUFFER, "SN74LVC1G17", SOT + "SOT-23-5"),
        ("U2", BUFFER, "BQ21040", SOT + "SOT-23-5"),
        ("U3", EXPANDER, "TCA9534", "Package_SO:SOIC-16_3.9x9.9mm_P1.27mm"),
        ("C1", C, "470n", "Capacitor_SMD:C_0402_1005Metric"),
    ],
    "pads": [
        ("U1", BUFFER, "SN74LVC1G17", "Made:SOT-23-5_from_below"),
        ("U2", BUFFER, "TLV75533P", "Made:WSON-6_no_exposed_pad"),
        ("U3", BUFFER, "BUFFER", "Made:SOT-23-5"),
        ("J1", HEADER + "3", "IN", "Made:Header_1x03_2mm"),
        ("J2", HEADER + "2", "OUT", "Made:Header_1x02_small_holes"),
    ],
    "unjudged": [
        ("U1", BUFFER, "SN74LVC1G17", SOT + "SOT-23-5"),
        ("Y1", "Device:Crystal_GND24", "12MHz", "Crystal:Crystal_SMD_3225-4Pin_3.2x2.5mm"),
    ],
}
SPACES = {name: uuid.UUID(f"6f0a2c51-94be-4d0e-8a37-1c5d7e90b1{n:02d}") for n, name in enumerate(PARTS)}


def build(variant: str) -> kicadgen.Design:
    parts = PARTS[variant]
    d = kicadgen.Design(
        name="parts",
        namespace=SPACES[variant],
        outline=(100.0, 100.0, 102.0 + 14.0 * len(parts), 116.0),
        copper_layers=2,
        track_width=0.25,
        clearance=0.2,
    )
    if variant == "pads":
        d.footprint_dirs = {"Made": Path(__file__).resolve().parent / "fail-footprint-pads" / "made.pretty"}
    for n, (ref, symbol, value, footprint) in enumerate(parts):
        turned, back = variant == "pass" and ref == "U2", variant == "pass" and ref == "U1"
        d.add(
            ref,
            symbol,
            value,
            footprint,
            sch_at=(50.8 + 50.8 * (n % 4), 50.8 + 63.5 * (n // 4)),
            pcb_at=(108.0 + 14.0 * n, 108.0),
            pcb_rot=90.0 if turned else 0.0,
            pcb_layer="B.Cu" if back else "F.Cu",
            nets={},
        )
    return d
