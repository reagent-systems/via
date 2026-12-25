"""The board of the copper-defects fixtures: `pass-defect` and `fail-defect-*` (tools/copperdefects.py).

A 2-pin header J1 (SIG, GND), 2 resistors from SIG to GND, and U1, a TSSOP-8 with no pin on a net, whose
pads leave 0.25 mm of solder mask between them. GND is poured on B.Cu; each resistor reaches it by a via.
Each fixture's `design.py` calls `build()` with its variant; regenerate with
`workcenter design tests/boards/<fixture>/design.py`.

pass:     SIG leaves J1.1 at (103, 104) along y = 104 to R1.1. A branch leaves it square at (106, 104),
          turns twice in 45 degree steps and enters R2.1 square.
acute:    the branch leaves at (105, 104) at 45 degrees.
slant:    the branch enters R2.1 at 45 degrees through the flat of its left side.
stub:     1.5 mm of SIG leaves the branch square and ends on nothing.
via:      a via stands on the branch, over the GND pour: it joins F.Cu alone.
loop:     a closed ring of SIG track with no pad on it: no end is loose.
island:   a pour with no net, 2 x 2 mm.
empty:    a pour of GND on F.Cu, 0.2 x 0.2 mm, under its own least width of 0.25 mm: KiCad fills nothing.
sliver:   the branch is 0.08 mm wide; the least track of the fabs in rules/ is 0.1 mm.
mask:     the mask opens 0.1 mm past each pad: 0.25 - 2 x 0.1 = 0.05 mm of mask between U1's pads.
silenced: `stub`, with KiCad's check track_dangling set to ignore in the project file.
"""

from __future__ import annotations

import json
import re
import sys
import uuid
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "tools"))
import kicadgen  # noqa: E402

NAMESPACE = uuid.UUID("5a1f0c52-9d3e-4b86-8f27-1c60e4d7b930")
VARIANTS = (
    "pass",
    "acute",
    "slant",
    "stub",
    "via",
    "loop",
    "island",
    "empty",
    "sliver",
    "mask",
    "silenced",
)
HEADER = "Connector_PinHeader_2.54mm:PinHeader_1x02_P2.54mm_Vertical"
R0805 = "Resistor_SMD:R_0805_2012Metric"
TSSOP = "Package_SO:TSSOP-8_4.4x3mm_P0.65mm"


class Board(kicadgen.Design):
    """A design whose files say what the generator has no word for: a wider mask opening, a severity."""

    mask_expansion = "0"
    ignored = ""
    no_net = False  # the pour on F.Cu alone loses its net

    def board(self) -> str:
        text = super().board()
        opening = "(pad_to_mask_clearance 0)"
        if opening not in text:
            raise ValueError(f"the board holds no {opening}")
        text = text.replace(opening, f"(pad_to_mask_clearance {self.mask_expansion})")
        if self.no_net:
            pour = r'\(net \d+\)(\s*)\(net_name "GND"\)(\s*\(layers "F\.Cu"\))'
            text, found = re.subn(pour, r'(net 0)\1(net_name "")\2', text)
            if found != 1:
                raise ValueError(f"{found} pours of GND on F.Cu, not 1")
        return text

    def project(self) -> str:
        text = super().project()
        if not self.ignored:
            return text
        data = json.loads(text)
        data["board"]["design_settings"]["rule_severities"][self.ignored] = "ignore"
        return json.dumps(data, indent=2) + "\n"


def build(variant: str = "pass") -> kicadgen.Design:
    d = Board(
        name="defect",
        namespace=uuid.uuid5(NAMESPACE, variant),
        outline=(100.0, 100.0, 124.0, 116.0),
        copper_layers=2,
        track_width=0.3,
        clearance=0.2,
    )
    d.power_nets = {"GND": "GND"}
    d.flagged_nets = ["GND"]
    d.add("J1", "Connector_Generic:Conn_01x02", "IN", HEADER, sch_at=(50.8, 50.8), pcb_at=(103.0, 104.0),
          nets={"1": "SIG", "2": "GND"})  # fmt: skip
    for ref, x, y in (("R1", 76.2, 104.0), ("R2", 101.6, 110.0)):
        d.add(
            ref, "Device:R", "10k", R0805, sch_at=(x, 50.8), pcb_at=(110.0, y), nets={"1": "SIG", "2": "GND"}
        )
        d.track("GND", [(110.9125, y), (112.5, y)])
        d.via("GND", 112.5, y)
    d.add("U1", "Connector_Generic:Conn_01x08", "IC", TSSOP, sch_at=(152.4, 76.2), pcb_at=(118.5, 107.0),
          nets={})  # fmt: skip
    for part in d.parts:
        part.hide_ref = True
    # Thermal relief at J1's ground pin: the DRC gate fails a plated pin joined solid to a pour
    # (solderability, tools/solderability.py).
    d.zone("GND", layers=("B.Cu",))
    # mechanical.json: who places the surface-mount parts, which the DRC gate asks (tools/fiducials.py).
    why = "a fixture of the gates: nobody builds it"
    by_hand = {"fiducials-tooling": {"assembler": "by hand", "why": why}}
    d.files["mechanical.json"] = json.dumps(by_hand, indent=2) + "\n"
    d.track("SIG", [(103.0, 104.0), (109.0875, 104.0)])
    r2 = (109.0875, 110.0)
    branch = [(106.0, 104.0), (106.0, 109.0), (107.0, 110.0), r2]
    if variant == "acute":
        branch = [(105.0, 104.0), (106.0, 105.0), *branch[1:]]
    elif variant == "slant":
        branch = [(106.0, 104.0), (106.0, 107.5125), (109.0875, 110.6)]
    d.track("SIG", branch, width=0.08 if variant == "sliver" else None)
    if variant in ("stub", "silenced"):
        d.track("SIG", [(106.0, 107.0), (104.5, 107.0)])
    if variant == "silenced":
        d.ignored = "track_dangling"
    elif variant == "via":
        d.via("SIG", 106.0, 107.0)
    elif variant == "loop":
        d.track("SIG", [(115.0, 112.0), (118.0, 112.0), (118.0, 114.0), (115.0, 114.0), (115.0, 112.0)])
    elif variant in ("island", "empty"):
        side = 2.0 if variant == "island" else 0.2
        x, y = 115.0, 112.0
        d.zone("GND", layers=("F.Cu",), polygon=[(x, y), (x + side, y), (x + side, y + side), (x, y + side)])
        d.no_net = variant == "island"
    elif variant == "mask":
        d.mask_expansion = "0.1"
    return d
