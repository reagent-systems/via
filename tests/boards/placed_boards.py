"""3 boards placed by rules (tools/placer.py) instead of by typed coordinates, for tests/test_placer.py.

Each is a board of Via's own, built as its own design file builds it; then every part the design placed by
a typed coordinate is let go (its `pcb_at` set to None), and the rules below say what the coordinates
meant. The parts the mechanics fix (the connectors, the radio module) keep their places.

    node   tests/boards/ratings_node.py: a buck regulator and 2 logic buffers on 40 x 30 mm, 2 layers;
           J1, J2 and J3 fixed, 11 parts placed
    mcu    tests/boards/block_mcu.py: the MSP430 block with its crystal, 2 layers, 40 x 30 mm; J1 fixed,
           the programming header on the right edge, 11 parts placed
    radio  examples/ring-mouse/v0.1/radio/design.py: an STM32WB5MMG module on a tile 15.6 x 12 mm,
           4 layers; the module and the 2 edge joints fixed, 15 parts placed, 5 of them on the back

    workcenter design <a file whose build() returns placed_boards.radio()> --route
"""

from __future__ import annotations

import importlib.util
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
sys.path.insert(0, str(HERE))
sys.path.insert(0, str(ROOT / "tools"))
sys.dont_write_bytecode = True  # no __pycache__ beside the fixtures: a test lists the folders there

import block_mcu  # noqa: E402
import placer  # noqa: E402
import ratings_node  # noqa: E402

RADIO = ROOT / "examples" / "ring-mouse" / "v0.1" / "radio" / "design.py"


def let_go(d, keep: tuple[str, ...]) -> list[str]:
    """Every part but `keep` loses its typed place; the refs let go, in the design's order."""
    out = []
    for part in d.parts:
        if part.on_board and part.ref not in keep:
            part.pcb_at = None
            out.append(part.ref)
    return out


def node_rules() -> placer.Rules:
    r = placer.Rules()
    r.group("U1", "L1", "C1", "C2", "C3", "R1", "R2")  # the regulator's parts sit with it
    r.decouple("U1", "C1", within=1.0)  # its input capacitor by VIN
    r.near("R2", "U1", "5", 1.5)  # the divider's foot by FB
    r.decouple("U2", "C4", within=1.0)
    r.decouple("U3", "C5", within=1.0)
    return r


def node():
    d = ratings_node.build("")
    # Parts packed by the placer leave the library's designators on pads: 38 legend lines without this.
    d.place_designators = True
    let_go(d, ("J1", "J2", "J3"))
    placer.place(d, node_rules())
    return d


def mcu_rules() -> placer.Rules:
    r = placer.Rules()
    r.edge("J1", "bottom", overhang=0.32)  # the supply header 0.32 mm over the edge, as the block puts it
    r.edge("J2", "right")  # the programming header on the right edge
    r.margin("U1", 0.5)  # room for the QFN's 0.5 mm pins to leave it
    r.decouple("U1", "C4", "C5", within=2.0)  # DVCC (pin 20) and AVCC (pin 24), 1 each
    r.near("C3", "U1", "20", 3.0)  # the bulk capacitor
    r.near("C6", "U1", "18", 2.0)  # VCORE
    r.near("Y1", "U1", "21", 4.5)  # the crystal by XIN and XOUT
    r.near("C1", "Y1", "1", 1.0)  # each load capacitor by its crystal pin
    r.near("C2", "Y1", "4", 1.0)
    r.near("R1", "U1", "12", 3.0)  # the reset pull and its capacitor by RST
    r.near("C7", "U1", "12", 3.0)
    return r


def mcu():
    d = block_mcu.build([block_mcu.ABS25])
    let_go(d, ("J1",))
    placer.place(d, mcu_rules())
    return d


def radio_design():
    """The radio tile as its own design file builds it, coordinates and all."""
    spec = importlib.util.spec_from_file_location("ring_radio_v01", RADIO)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module.build()


def radio_rules() -> placer.Rules:
    r = placer.Rules()
    r.edge("U1", "top", overhang=0.2)  # the antenna end over the fingertip edge, as the design puts it
    # Each supply capacitor by the pin it serves, as the design's comments name them.
    for cap, pin in (("C1", "4"), ("C2", "4"), ("C3", "6"), ("C5", "15"), ("C6", "17"), ("C8", "32")):
        r.near(cap, "U1", pin, 2.0)
    r.near("C4", "U1", "10", 1.5)  # NRST
    r.near("R1", "U1", "13", 1.5)  # BOOT0
    r.near("R2", "U1", "46", 1.5)  # the light
    r.near("C7", "U1", "41", 1.5)  # the touch sampling capacitor
    for res, pin in (("R3", "38"), ("R4", "37"), ("R5", "35")):  # the touch channels
        r.near(res, "U1", pin, 1.5)
    for k in range(1, 6):
        r.side(f"TP{k}", "B.Cu")  # the pogo pads on the inner face
    return r


def radio():
    d = radio_design()
    let_go(d, ("U1", "J1", "J2"))
    placer.place(d, radio_rules())
    return d
