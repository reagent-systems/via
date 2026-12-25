#!/usr/bin/env python3
"""The board of the access fixtures: `pass-access` and the 6 `fail-access-*`.

50 x 36 mm, 2 layers, a GND pour on the back. J1 is a USB-C receptacle whose footprint draws the board's edge,
J2 a terminal block, SW1 a button, D1 a light. KiCad's DRC finds 0 errors on each board: what is wrong is
wrong to tools/access.py alone.

pass:    J1's mouth over the right edge, J2's wires in from the left, SW1 and D1 on the front.
inward:  J1 turned by 180 degrees: its mouth looks across 27 mm of clear board.
blocked: R1 stands between J2's wire entry and the left edge.
edge:    J2 at the bottom edge, which mechanical.json does not give the user.
side:    SW1 on the back, and mechanical.json gives the user the front.
mating:  mechanical.json says J1 faces left, and its footprint draws the edge on its bottom side.
unsaid:  the pass board with nothing stated under "connector-access": nothing says which side of J2 takes
         the wire.

A board whose USB port stands too far in is `fail-part-clearance-edge`: the plug's own room is that check's.
2 bodies in 1 place are `fail-part-clearance-bodies`. Each board states who assembles it, as
fiducials-tooling asks.

Each folder's design.py names its variant; `workcenter design <folder>/design.py --route` writes it.
"""

from __future__ import annotations

import json
import sys
import uuid
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parents[1] / "tools"))
import kicadgen  # noqa: E402

USB = "Connector_USB:USB_C_Receptacle_GCT_USB4085"
TERMINAL = "TerminalBlock_Phoenix:TerminalBlock_Phoenix_PT-1,5-2-3.5-H_1x02_P3.50mm_Horizontal"
VARIANTS = ("pass", "inward", "blocked", "edge", "side", "mating", "unsaid")
HAND = {"assembler": "by hand", "why": "a fixture of the gates: nobody builds it"}
SAYS = {
    "user_edges": {"right": "the case's port", "left": "the case's wire opening"},
    "user_side": {"front": "the case's lid has the button and the light"},
    "faces": {
        TERMINAL: {
            "faces": "bottom",
            "document": "stated for this fixture alone: no copy of Phoenix Contact's drawing is held",
        }
    },
}


def folder(variant: str) -> Path:
    return HERE / ("pass-access" if variant == "pass" else f"fail-access-{variant}")


def stated(variant: str) -> dict:
    """The fixture's mechanical.json: what it states under each check's id."""
    said = says(variant)
    return ({"connector-access": said} if said is not None else {}) | {"fiducials-tooling": HAND}


def says(variant: str) -> dict | None:
    """What the fixture states under "connector-access"."""
    if variant == "unsaid":
        return None
    if variant == "mating":
        return {**SAYS, "faces": {**SAYS["faces"], "J1": {"faces": "left", "document": "a wrong word"}}}
    return SAYS


def below(line: list) -> bool:
    """A line that reaches the drawn edge of J1's footprint, y = 6.1, or the 0.1 mm before it."""
    return max(float(kicadgen.child(line, end)[2]) for end in ("start", "end")) >= 6.0


def build(variant: str) -> kicadgen.Design:
    d = kicadgen.Design(
        name="access",
        namespace=uuid.uuid5(uuid.UUID("5a0c1d1e-7a43-4c0a-9d0b-6a1f4be0c7d2"), variant),
        outline=(100.0, 100.0, 150.0, 136.0),
        clearance=0.15,  # J1's pads stand 0.15 mm apart
    )
    d.power_nets = {"GND": "GND", "VBUS": "VBUS"}
    d.flagged_nets = ["GND", "VBUS"]
    d.place_designators = True
    # The library's legend of J1 runs over the edge its own body overhangs, and KiCad warns of each line.
    shell = d.fp(USB).node
    shell[:] = [
        s
        for s in shell
        if not (str(s[0]) == "fp_line" and kicadgen.child(s, "layer")[1] == "F.SilkS" and below(s))
    ]
    # J1's footprint, turned by 90 degrees, has its drawn edge 6.1 mm right of its origin.
    usb = {"inward": ((136.0, 127.5), -90)}.get(variant, ((143.9, 121.0), 90))
    nets = {n: "GND" for n in ("A1", "A12", "B1", "B12", "SH")}
    nets |= {n: "VBUS" for n in ("A4", "A9", "B4", "B9")} | {"A5": "CC1", "B5": "CC2"}
    d.add("J1", "Connector:USB_C_Receptacle_USB2.0_16P", "USB4085-GF-A", USB, (76.2, 101.6), nets, *usb)
    wire = ((124.0, 130.7), 0) if variant == "edge" else ((105.3, 116.0), -90)
    if variant == "blocked":
        wire = ((108.6, 116.0), -90)
    d.add(
        "J2",
        "Connector:Screw_Terminal_01x02",
        "PT 1,5",
        TERMINAL,
        (203.2, 76.2),
        {"1": "VBUS", "2": "GND"},
        *wire,
    )
    small = "Resistor_SMD:R_0603_1608Metric"
    d.add("R2", "Device:R", "5.1k", small, (127.0, 76.2), {"1": "CC1", "2": "GND"}, (128.0, 109.0), 0)
    d.add("R3", "Device:R", "5.1k", small, (139.7, 76.2), {"1": "CC2", "2": "GND"}, (128.0, 114.0), 0)
    lamp = ((101.6, 117.5), 90) if variant == "blocked" else ((117.0, 106.0), 0)
    d.add("R1", "Device:R", "1k", small, (152.4, 76.2), {"1": "VBUS", "2": "LED_A"}, *lamp)
    lit = {"2": "LED_A", "1": "LED_K"}
    d.add("D1", "Device:LED", "green", "LED_SMD:LED_0603_1608Metric", (165.1, 76.2), lit, (117.0, 112.0))
    key, face = "Button_Switch_SMD:SW_SPST_PTS810", "B.Cu" if variant == "side" else "F.Cu"
    pressed = {"1": "LED_K", "2": "GND"}
    d.add("SW1", "Switch:SW_Push", "PTS810", key, (177.8, 101.6), pressed, (117.0, 121.0), pcb_layer=face)
    d.zone("GND", layers=("B.Cu",))
    d.files["mechanical.json"] = json.dumps(stated(variant), indent=2) + "\n"
    return d


if __name__ == "__main__":
    for v in VARIANTS:
        where = folder(v)
        where.mkdir(exist_ok=True)
        (where / "design.py").write_text(
            '"""The access fixture `' + v + '`: tests/boards/access_board.py holds the board."""\n\n'
            "import sys\nfrom pathlib import Path\n\n"
            "sys.path.insert(0, str(Path(__file__).resolve().parents[1]))\n"
            f'import access_board  # noqa: E402\n\n\ndef build():\n    return access_board.build("{v}")\n',
            encoding="utf-8",
        )
        print(f"wrote {where / 'design.py'}")
