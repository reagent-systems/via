"""The board of the edge-hole fixtures: `pass-edge-hole` and the 5 `fail-edge-hole-*`.

40 x 30 mm, its corner at (100, 100). J1 and J2, 2 single pins, joined by a track; C1, a 0603 ceramic
capacitor; R1, a 0603 resistor; H1, an M3 screw hole at (135, 125). The right side (x 140) is a V-cut, a line
on Cmts.User with the text "V-CUT", and the left side has a break-off tab: 5 mouse-bite holes of 0.5 mm in a
row at x 100.6 from y 113.4 to 116.6. A pass and 5 ways of getting it wrong, 1 thing changed in each:

pass:   C1 at (120, 115), along the V-cut; the track 1 mm from the top edge.
vcut:   C1 at (138, 110), across the V-cut line, its body 1.2 mm from it; 3.18 mm is asked.
tab:    C1 at (105, 115), its body 3.75 mm from the holes; 6.35 mm is asked.
screw:  C1 at (130, 125), its body 3 mm from the hole's wall; 5 mm is the zone.
over:   R1 at (110, 129.8), over the bottom edge.
copper: the track 0.125 mm from the top edge, where the board's own rule (0.1 mm) lets KiCad's DRC pass it;
        0.2 mm is asked.
"""

from __future__ import annotations

import sys
import uuid
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "tools"))
import kicadgen  # noqa: E402
from kicadgen import Q, fmt, uid  # noqa: E402

PIN = "Connector_PinHeader_2.54mm:PinHeader_1x01_P2.54mm_Vertical"
C_0603 = "Capacitor_SMD:C_0603_1608Metric"
R_0603 = "Resistor_SMD:R_0603_1608Metric"
M3 = "MountingHole:MountingHole_3.2mm_M3"
VARIANTS = ("pass", "vcut", "tab", "screw", "over", "copper")
C1_AT = {"vcut": (138.0, 110.0, 0), "tab": (105.0, 115.0, 90), "screw": (130.0, 125.0, 90)}


class EdgeBoard(kicadgen.Design):
    """The design's own board, with a V-cut line and a row of mouse bites, which `Design` does not draw."""

    def board(self) -> str:
        root = kicadgen.parse(super().board())
        ns = self.namespace
        root.append(
            [
                "gr_line",
                ["start", "140", "98"],
                ["end", "140", "132"],
                ["stroke", ["width", "0.4"], ["type", "solid"]],
                ["layer", Q("Cmts.User")],
                ["uuid", uid(ns, "vcut/line")],
            ]
        )
        root.append(
            [
                "gr_text",
                Q("V-CUT"),
                ["at", "143", "97", "0"],
                ["layer", Q("Cmts.User")],
                ["uuid", uid(ns, "vcut/text")],
                ["effects", ["font", ["size", "1", "1"], ["thickness", "0.15"]]],
            ]
        )
        for i in range(5):
            root.append(
                [
                    "footprint",
                    Q("edge_hole:bite"),
                    ["layer", Q("F.Cu")],
                    ["uuid", uid(ns, f"bite/{i}")],
                    ["at", "100.6", fmt(113.4 + 0.8 * i)],
                    # A designator each: KiCad's parity check takes 2 footprints with none as duplicates.
                    [
                        "property",
                        Q("Reference"),
                        Q(f"MB{i + 1}"),
                        ["at", "0", "0", "0"],
                        ["layer", Q("F.Fab")],
                        ["hide", "yes"],
                        ["uuid", uid(ns, f"bite/{i}/ref")],
                        ["effects", ["font", ["size", "1", "1"], ["thickness", "0.15"]]],
                    ],
                    ["attr", "board_only", "exclude_from_pos_files", "exclude_from_bom"],
                    [
                        "pad",
                        Q(""),
                        "np_thru_hole",
                        "circle",
                        ["at", "0", "0"],
                        ["size", "0.5", "0.5"],
                        ["drill", "0.5"],
                        ["layers", Q("*.Cu"), Q("*.Mask")],
                        ["uuid", uid(ns, f"bite/{i}/pad")],
                    ],
                ]
            )
        return kicadgen.dumps(root) + "\n"


def build(variant: str) -> kicadgen.Design:
    d = EdgeBoard(
        name="edge_hole",
        namespace=uuid.uuid5(uuid.UUID("7e0c1f52-93ab-4c1d-8f60-5b2d8a4e6c10"), variant),
        outline=(100.0, 100.0, 140.0, 130.0),
        edge_clearance=0.1 if variant == "copper" else 0.3,
        place_designators=True,
    )
    c = C1_AT.get(variant, (120.0, 115.0, 90))
    r = (110.0, 129.8) if variant == "over" else (120.0, 120.0)
    pin = "Connector_Generic:Conn_01x01"
    d.add("J1", pin, "IN", PIN, sch_at=(50.8, 50.8), pcb_at=(108.0, 104.0), nets={"1": "SIG"})
    d.add("J2", pin, "OUT", PIN, sch_at=(76.2, 50.8), pcb_at=(128.0, 104.0), nets={"1": "SIG"})
    d.add("C1", "Device:C", "100n", C_0603, sch_at=(50.8, 76.2), pcb_at=c[:2], pcb_rot=c[2], nets={})
    d.add("R1", "Device:R", "10k", R_0603, sch_at=(76.2, 76.2), pcb_at=r, nets={})
    # The screw hole is a call that writes its entry of mounting.json: the DRC gate's hole check asks what
    # goes through a mounting hole (tools/holes.py).
    d.mounting_hole(
        "H1", (135.0, 125.0), fastener="M3", front="pan head", back="standoff", bond="none",
        sch_at=(101.6, 76.2), footprint=M3,
    )  # fmt: skip
    y = 100.25 if variant == "copper" else 101.0
    d.track("SIG", [(108.0, 104.0), (108.0, y), (128.0, y), (128.0, 104.0)], "F.Cu", width=0.25)
    return d
