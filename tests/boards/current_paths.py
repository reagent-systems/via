"""The board of the current-path fixtures: 12 V in on J1, through the fuse F1, to a 2 A load on J2.

No file names a net of the path: `workcenter drc` finds it from J1 through F1 to J2 and back.
`current-paths.json` states the load of J2.1 and what 1 contact of J1 and J2 carries. `build(fault)`
plants 1 fault; tests/boards/README.md says what each fixture prints.

    J1.1 VIN    F.Cu 1.5 mm to F1.1; F1.2 FUSED F.Cu 1.5 mm to 4 vias, a pour on B.Cu 20 mm long and
    8 mm wide, 4 vias, F.Cu 1.5 mm to J2.1; J2.2 GND F.Cu 1.5 mm to J1.2
    track   FUSED leaves F1 on 0.3 mm of track
    via     1 via takes FUSED down to the pour
    neck    the pour is 0.4 mm wide for 4 mm in its middle
    return  GND goes back on 0.3 mm

The boards are not routed: every track is drawn here.
"""

from __future__ import annotations

import uuid

# `workcenter design` puts Via's tools/ on the import path before it loads a design file.
import kicadgen

HEADER_2 = "Connector_PinHeader_2.54mm:PinHeader_1x02_P2.54mm_Vertical"


def build(fault: str = "") -> kicadgen.Design:
    d = kicadgen.Design(
        name="paths",
        namespace=uuid.UUID("3c1f7e52-94ab-4d07-8e6c-5b20d1a9f7c4"),
        outline=(100.0, 100.0, 156.0, 124.0),
        sheet="A4",
    )
    d.power_nets = {"GND": "GND"}
    d.flagged_nets = ["GND"]
    d.add("J1", "Connector_Generic:Conn_01x02", "12V IN", HEADER_2, sch_at=(50.8, 76.2),
          pcb_at=(104.0, 110.0), nets={"1": "VIN", "2": "GND"})  # fmt: skip
    d.add("F1", "Device:Fuse", "3A", "Fuse:Fuse_1206_3216Metric", sch_at=(88.9, 76.2), pcb_at=(112.0, 110.0),
          nets={"1": "VIN", "2": "FUSED"})  # fmt: skip
    d.add("J2", "Connector_Generic:Conn_01x02", "LOAD 2A", HEADER_2, sch_at=(127.0, 76.2),
          pcb_at=(152.0, 110.0), nets={"1": "FUSED", "2": "GND"})  # fmt: skip

    def centre(ref: str, number: str) -> tuple[float, float]:
        box = d.pad_box(ref, number)
        return ((box.x1 + box.x2) / 2, (box.y1 + box.y2) / 2)

    out, back = (0.3 if fault == "track" else 1.5), (0.3 if fault == "return" else 1.5)
    d.track("VIN", [centre("J1", "1"), centre("F1", "1")], "F.Cu", width=1.5)
    d.track("FUSED", [centre("F1", "2"), (120.0, 110.0)], "F.Cu", width=out)
    if fault != "via":
        d.track("FUSED", [(120.0, 110.0), (123.0, 110.0)], "F.Cu", width=1.5)
    for x in (120.0, 121.0, 122.0, 123.0)[: 1 if fault == "via" else 4]:
        d.via("FUSED", x, 110.0, size=0.7, drill=0.3)
    for x in (142.0, 143.0, 144.0, 145.0):
        d.via("FUSED", x, 110.0, size=0.7, drill=0.3)
    d.track("FUSED", [(142.0, 110.0), centre("J2", "1")], "F.Cu", width=1.5)
    if fault == "neck":
        shape = [(118.0, 104.0), (130.0, 104.0), (130.0, 107.8), (134.0, 107.8), (134.0, 104.0),
                 (147.0, 104.0), (147.0, 111.5), (134.0, 111.5), (134.0, 108.2), (130.0, 108.2),
                 (130.0, 111.5), (118.0, 111.5)]  # fmt: skip
    else:
        shape = [(118.0, 104.0), (147.0, 104.0), (147.0, 111.5), (118.0, 111.5)]
    d.zone("FUSED", ("B.Cu",), shape, connect="solid")
    (x1, y), (x2, _) = centre("J1", "2"), centre("J2", "2")
    d.track("GND", [(x1, y), (x1 + 4, y + 4), (x2 - 4, y + 4), (x2, y)], "F.Cu", width=back)
    return d
