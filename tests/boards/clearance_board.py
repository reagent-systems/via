"""The board of the part-clearance fixtures: `pass-part-clearance` and `fail-part-clearance-*`.

40 x 30 mm, corner at (100, 100) mm, 2 mounting holes. Every 2-pin part has both its pins on GND, and GND is
poured on both faces: no net needs a route but VBUS, 1 track. KiCad's own DRC finds no
error on any of the 9, and warns only of C1's silkscreen over the edge (overhang).
`build(variant)` moves or adds 1 thing:

pass:      J1, a USB4125 receptacle, faces the bottom edge: its footprint draws `PCB Edge` 3.4 mm from its
           origin, where its body ends, and 126.6 + 3.4 = 130. J2, a side-entry JST SH header, faces the right
           edge, 0.82 mm behind it. C1 is 7.7 mm high under 9 mm. J3 is a top-entry header.
overhang:  C1 at y 101.8: its 6.6 mm body reaches 101.8 - 3.3 = 98.5, 1.5 mm over the top edge.
edge:      J1 5 mm further in, and the board goes 5 mm past its mouth.
blocked:   J2 at x 130: its mouth is at 132.58, and R1's body starts 1.71 mm in front of it.
plugs:     J4, a 2nd USB4125 11 mm beside J1: 2 plugs of 12.85 mm overlap by 1.85 mm.
bodies:    L1, a choke whose footprint draws no courtyard, over R1.
leads:     the same choke on the back, under J3's 4 pins. (Under a part that draws a courtyard KiCad's
           own `pth_inside_courtyard` fails too.)
height:    the pass board under an enclosure 6 mm high.
stated:    the pass board with a mechanical.json that has J1's plug come from the top.
"""

from __future__ import annotations

import sys
import uuid
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "tools"))
import kicadgen  # noqa: E402

USB_C = "Connector_USB:USB_C_Receptacle_GCT_USB4125-xx-x_6P_TopMnt_Horizontal"
JST_SH = "Connector_JST:JST_SH_SM04B-SRSS-TB_1x04-1MP_P1.00mm_Horizontal"
HEADER = "Connector_PinHeader_2.54mm:PinHeader_1x04_P2.54mm_Vertical"
CAP = "Capacitor_SMD:CP_Elec_6.3x7.7"
CHOKE = "Clearance:L_Choke_12x12mm"
R_0603 = "Resistor_SMD:R_0603_1608Metric"
HOLE = "MountingHole:MountingHole_2.2mm_M2"
VARIANTS = ("pass", "overhang", "edge", "blocked", "plugs", "bodies", "leads", "height", "stated")
OWN = ("bodies", "leads")  # the variants with a footprint of their own library
NAMESPACE = uuid.UUID("5d1c8b3e-2f64-4a9b-b0c7-6e1f3a7d9c20")


def build(variant: str) -> kicadgen.Design:
    if variant not in VARIANTS:
        raise ValueError(f"{variant!r} is not 1 of {', '.join(VARIANTS)}")
    d = kicadgen.Design(
        name="clearance",
        namespace=uuid.uuid5(NAMESPACE, variant),
        outline=(100.0, 100.0, 140.0, 130.0),
        sheet="A3",
        place_designators=True,
    )

    d.footprint_dirs = {"Clearance": Path(__file__).parent / "clearance.pretty"} if variant in OWN else {}

    def add(ref, symbol, value, footprint, at, nets, rot=0.0, layer="F.Cu"):
        n = len(d.parts)
        d.add(ref, symbol, value, footprint, sch_at=(50.8 + 50.8 * (n % 5), 50.8 + 63.5 * (n // 5)),
              nets=nets, pcb_at=at, pcb_rot=rot, pcb_layer=layer)  # fmt: skip

    def usb(ref, x, y, vbus="VBUS"):
        pins = {"A9": vbus, "B9": vbus, "A12": "GND", "B12": "GND", "SH": "GND"}
        add(ref, "Connector:USB_C_Receptacle_PowerOnly_6P", "USB", USB_C, (x, y), pins)
        d.track(vbus, [(x + 1.52, y - 3.08), (x + 1.52, y - 4.2), (x - 1.52, y - 4.2), (x - 1.52, y - 3.08)])

    both = {"1": "GND", "2": "GND"}
    usb("J1", 110.0, 121.6 if variant == "edge" else 126.6)
    add("J2", "Connector_Generic_MountingPin:Conn_01x04_MountingPin", "I2C", JST_SH,
        (130.0 if variant == "blocked" else 136.6, 112.0), {"MP": "GND"}, 90.0)  # fmt: skip
    add("J3", "Connector_Generic:Conn_01x04", "UART", HEADER, (130.0, 118.0), {})
    add("C1", "Device:C_Polarized", "220u", CAP, (113.0, 101.8 if variant == "overhang" else 110.0), both)
    add(
        "R1",
        "Device:R",
        "10k",
        R_0603,
        (134.7, 112.0) if variant == "blocked" else (123.0, 108.0),
        both,
        90.0,
    )
    # 2 M2 screws, each a call that writes its entry of mounting.json and keeps the pours from under its
    # head: the DRC gate's hole check asks both (tools/holes.py). The board lies on plastic spacers, so no
    # metal bears on its back, where `leads` puts a choke beside H2.
    for ref, at in (("H1", (104.0, 104.0)), ("H2", (136.0, 126.0))):
        n = len(d.parts)
        d.mounting_hole(ref, at, fastener="M2", front="pan head", back="insulated", bond="none",
                        why="the board lies on plastic spacers",
                        sch_at=(50.8 + 50.8 * (n % 5), 50.8 + 63.5 * (n // 5)))  # fmt: skip
    if variant == "plugs":
        usb("J4", 121.0, 126.6, "VBUS2")
    if variant == "bodies":
        add("L1", "Device:L", "10u", CHOKE, (123.0, 108.0), both)
    if variant == "leads":
        add("L1", "Device:L", "10u", CHOKE, (130.0, 121.81), both, layer="B.Cu")
    d.zone("GND", layers=("F.Cu", "B.Cu"))
    return d
