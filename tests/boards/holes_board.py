#!/usr/bin/env python3
"""The board of the hole fixtures: `pass-holes` and the 6 `fail-holes-*`.

40 x 30 mm, 4 layers, a GND pour on some of them, 2 pins on GND and 2 on SIG joined by 1 track. The holes are
M3. KiCad's DRC finds 0 errors on each: what is wrong is wrong to tools/holes.py alone.

pass:   H1 isolated and H2 bonded to GND, both placed with mounting_hole(); GND on all 4 layers.
plane:  H1 isolated, no metal on either face, and an inner GND plane that runs to the hole's wall: the
        project's own hole clearance is 0. The fault a reader saw on a published board, in small.
washer: H1 isolated under a washer, and the outer GND pour at KiCad's 0.25 mm: the washer stands on it.
bond:   H1 said to be bonded to GND in a hole with no plating.
unsaid: H1 with no mounting.json.
slot:   a slot of 1.5 x 8 mm cut through a GND pour whose clearance to the edge is 0.
unnamed: the pass board's 2 isolated and bonded holes, and 2 more no name gives away: SCR1, a bare 3.2 mm
        hole in a footprint called Screw_M3 with the inner GND planes at KiCad's 0.25 mm, and a GND via of 3.2
        mm. It fails with --strict alone: nobody has said what goes through them.

The faulty boards place H1 with add(), which `workcenter design` refuses, and are written without the areas
the generator adds round a hole (Design.pullbacks), so this script writes them all:

    python3 tests/boards/holes_board.py            # write the 7 fixtures
    python3 tests/boards/holes_board.py <variant> <folder>
"""

from __future__ import annotations

import copy
import json
import sys
import uuid
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parents[1] / "tools"))
import kicadgen  # noqa: E402

PIN = "Connector_PinHeader_2.54mm:PinHeader_1x01_P2.54mm_Vertical"
BARE = "MountingHole:MountingHole_3.2mm_M3"
ALL = ("F.Cu", "In1.Cu", "In2.Cu", "B.Cu")
ISOLATED = {"fastener": "M3", "front": "washer", "back": "standoff", "bond": "none"}
NO_METAL = {
    "fastener": "M3",
    "front": "insulated",
    "back": "insulated",
    "bond": "none",
    "why": "a nylon screw between 2 nylon spacers",
}
VARIANTS = ("pass", "plane", "washer", "bond", "unsaid", "slot", "unnamed")
# The layers the GND pour is on, the project's own rules, and what mounting.json says of H1.
POUR = {
    "pass": ALL,
    "unnamed": ALL,
    "plane": ("In1.Cu",),
    "washer": ("F.Cu",),
    "bond": ("In1.Cu",),
    "unsaid": ("In1.Cu",),
}
RULES = {"plane": {"min_hole_clearance": 0.0}, "slot": {"min_copper_edge_clearance": 0.0}}
SAYS = {"plane": NO_METAL, "washer": ISOLATED, "bond": {**NO_METAL, "bond": "GND"}}


class Unheld(kicadgen.Design):
    """A design as the generator wrote it before it kept copper off a hole by itself: the faulty boards
    hold what a board drawn by hand still can."""

    def pullbacks(self) -> list[dict]:
        return []


def folder(variant: str) -> Path:
    return HERE / ("pass-holes" if variant == "pass" else f"fail-holes-{variant}")


def build(variant: str) -> kicadgen.Design:
    d = (kicadgen.Design if variant in ("pass", "unnamed") else Unheld)(
        name="holes",
        namespace=uuid.uuid5(uuid.UUID("0b9c7a52-6d1e-4f38-9a47-3e5d8c2f1b60"), variant),
        outline=(100.0, 100.0, 140.0, 130.0),
        copper_layers=4,
    )
    d.power_nets = {"GND": "GND"}
    d.flagged_nets = ["GND"]
    d.rules = RULES.get(variant, {})
    pins = (
        ("J1", "GND", 118, 106),
        ("J2", "GND", 122, 124),
        ("J3", "SIG", 114, 115),
        ("J4", "SIG", 126, 115),
    )
    for k, (ref, net, x, y) in enumerate(pins):
        at = (50.8 + 25.4 * k, 50.8)
        d.add(ref, "Connector_Generic:Conn_01x01", net, PIN, sch_at=at, pcb_at=(x, y), nets={"1": net})
    d.track("SIG", [(114.0, 115.0), (126.0, 115.0)], layer="In2.Cu")
    if variant in ("pass", "unnamed"):
        for ref, at, bond in (("H1", (106.0, 106.0), "none"), ("H2", (134.0, 124.0), "GND")):
            d.mounting_hole(ref, at, **{**ISOLATED, "bond": bond}, sch_at=(at[0], 101.6))
        if variant == "unnamed":
            screw = d.add(
                "SCR1", "Mechanical:MountingHole", "M3", BARE, sch_at=(165.1, 101.6), nets={},
                pcb_at=(134.0, 106.0),
            )  # fmt: skip
            screw.footprint = copy.deepcopy(screw.footprint)
            screw.footprint.lib, screw.footprint.name = "Own", "Screw_M3"
            d.via("GND", 106.0, 124.0, size=6.0, drill=3.2)
    elif variant == "slot":
        d.cutouts = [(130.0, 111.0, 131.5, 119.0)]
    else:
        d.add(
            "H1", "Mechanical:MountingHole", "M3", BARE, sch_at=(106.0, 101.6), nets={}, pcb_at=(106.0, 106.0)
        )
        if variant in SAYS:
            d.files["mounting.json"] = json.dumps({"holes": {"H1": SAYS[variant]}}, indent=2) + "\n"
    clear = 0.0 if variant == "slot" else d.edge_clearance
    d.zone("GND", layers=POUR.get(variant, ("F.Cu",)), polygon=d.outline_polygon(max(clear, 0.5)))
    if variant != "slot":
        # A board with a mounting hole is mounted in something: part-clearance asks what space that leaves.
        why = "a fixture of the gates: it is mounted in nothing"
        stated = {"part-clearance": {"enclosure": {"none": why}}}
        d.files["mechanical.json"] = json.dumps(stated, indent=2) + "\n"
    return d


def main(argv: list[str]) -> int:
    for variant in [argv[1]] if argv[1:] else VARIANTS:
        out = Path(argv[2]) if argv[2:] else folder(variant)
        build(variant).write(out)
        print(f"wrote {out}")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
