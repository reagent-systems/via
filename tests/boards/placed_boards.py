"""4 boards placed by rules (tools/placer.py) instead of by typed coordinates, for tests/test_placer.py.

Each is a board of Via's own, built as its own design file builds it; then every part the design placed by
a typed coordinate is let go (its `pcb_at` set to None), and the rules below say what the coordinates
meant. The parts the mechanics fix (the connectors, the radio module) keep their places.

    node   tests/boards/ratings_node.py: a buck regulator and 2 logic buffers on 40 x 30 mm, 2 layers;
           J1, J2 and J3 fixed, 11 parts placed
    mcu    tests/boards/block_mcu.py: the MSP430 block with its crystal, 2 layers, 40 x 30 mm; J1 fixed,
           the programming header on the right edge, 11 parts placed
    radio  examples/ring-mouse/v0.1/radio/design.py: an STM32WB5MMG module on a tile 15.6 x 12 mm,
           4 layers; the module and the 2 edge joints fixed, 15 parts placed, 5 of them on the back
    driver examples/fan-bulb/v0.1/driver/design.py: a lamp's mains driver on a cone with 2 tongues,
           4 layers, a net class with 0.8 mm of clearance; none of its hand tracks, the 15 parts of
           DRIVER_FIXED fixed, 41 parts placed, each on the face the design names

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
DRIVER = ROOT / "examples" / "fan-bulb" / "v0.1" / "driver" / "design.py"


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


def driver_module():
    sys.path.insert(0, str(DRIVER.parents[1]))  # bulb.py, the lamp's shape
    spec = importlib.util.spec_from_file_location("lark_driver_v01", DRIVER)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def driver_design(hand: bool = True):
    """The lamp's driver as its own design file builds it; with `hand` False, without the tracks and
    vias of its hand_routes()."""
    module = driver_module()
    if not hand:
        module.hand_routes = lambda d: None
    return module.build()


# The driver's parts the lamp's mechanics fix: the 2 mains pads and the 4 tongues, the 2 Hall switches
# under the mode slider, and the tall parts, which stand where the housing is deep enough (bulb.fit).
DRIVER_FIXED = ("J1", "J2", "J3", "J4", "J5", "J6", "U5", "U6", "C2", "C3", "C4", "L1", "L2", "L3", "L4")


def driver_rules() -> placer.Rules:
    r = placer.Rules()
    # The mains: the fuse by the eyelet, the varistor and the bridge after it, C1 across the bridge.
    r.near("F1", "J1", "1", 4.0)
    r.near("RV1", "F1", "2", 4.0)
    r.near("BR1", "F1", "2", 5.0)
    r.near("C1", "BR1", "3", 4.0)
    # The 3.3 V buck: bypass, feedback divider and its capacitor by U3, the 2 diodes by the switch node.
    r.group("U3", "L4", "D3", "D4", "C10", "C11", "C12", "C13", "R10", "R11", "R12")
    r.near("C10", "U3", "1", 2.5)
    r.near("R11", "U3", "2", 2.5)
    r.near("R10", "U3", "2", 3.5)
    r.near("C11", "R10", "1", 3.0)
    r.near("D3", "U3", "5", 4.0)
    r.near("D4", "C11", "1", 4.0)
    # Each LED channel: the MOSFET by its gate pin, the sense resistor by the source, the timing and
    # supply parts by their pins, the dimming filter by LD, the diode by the drain.
    for u, q, dio, rcs, rt, cdd, ra, rb, cl in (
        ("U1", "Q1", "D1", "R1", "R2", "C5", "R5", "R6", "C7"),
        ("U2", "Q2", "D2", "R3", "R4", "C6", "R7", "R8", "C8"),
    ):
        r.near(q, u, "4", 9.0)
        r.near(rcs, q, "3", 3.0)
        r.near(rt, u, "8", 3.0)
        r.near(cdd, u, "6", 3.0)
        r.near(rb, u, "7", 3.0)
        r.near(cl, u, "7", 4.0)
        r.near(ra, u, "7", 5.0)
        r.near(dio, q, "2", 8.0)
    # The bus divider for the brain's ADC, and each Hall switch's capacitor.
    r.group("R13", "R14", "R15", "C16")
    r.near("C16", "R15", "1", 2.0)
    r.near("C17", "U5", "1", 2.0)
    r.near("C18", "U6", "1", 2.0)
    # rules/lark.kicad_dru: the LinkSwitch's nets 0.8 mm from the logic, as the HV class's own are.
    r.apart("LNK_SW", "LNK_BP", "LNK_FB", "LNK_FBV", mm=0.8)
    return r


def driver():
    """The driver with none of its hand tracks and every part but DRIVER_FIXED placed by rules, each
    on the face its design names. The 2 joins the design draws from pads follow the parts: each
    MOSFET's tab to its drain pin, and a via to the ground plane beside each ground pad."""
    module = driver_module()
    module.hand_routes = lambda d: None
    d = module.build()
    d.segments, d.vias = [], []
    let_go(d, DRIVER_FIXED)
    placer.place(d, driver_rules())
    for q, net in (("Q1", "SW_W"), ("Q2", "SW_C")):
        a, b = [x for x in d.pad_boxes(only=next(p for p in d.parts if p.ref == q)) if x.number == "2"]
        ends = [((x.x1 + x.x2) / 2, (x.y1 + x.y2) / 2) for x in (a, b)]
        d.track(net, ends, "F.Cu", width=0.6)
    d.plane_vias_missed = module.plane_vias(d)
    return d
