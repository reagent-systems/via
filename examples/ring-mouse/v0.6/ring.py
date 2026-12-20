"""Signet: what every tile of the ring shares, the ring's geometry and its joints.

The ring is 8 flat tiles on the faces of an octagonal prism round the finger (6 until v0.5). Each
tile is its own board, a folder beside this file with its own `design.py`; each `design.py` imports
this file. Seen from outside with the fingertip's edge up, every tile joins the next one in `TILES`
along its right edge and the one before along its left edge, the last joining the first: a closed
ring of 8 solder joints, each a row of 8 plated pads on both boards with a fillet across the V
between them.

The tiles' inner faces touch a cylinder of radius R_IN (a 19.4 mm finger, US size 9 1/2, in a 0.3 mm
silicone liner), and each 2 neighbours meet at a shared inner corner. From a corner, the 2 faces
that meet there touch the cylinder at the same distance, its tangent length (CORNER), so a tile's
width is the sum of its 2 corners' lengths, and the 8 corners' angles, 2 atan(t / R_IN) each, fill
the circle (v0.4's README: a ring of faces that all touch a circle closes only so).

The radio tile is 13.2 mm: the STM32WB5MMG module (7.99 mm with its courtyard), a column of 0201s
flat between it and J1 and another on end between it and J2; the module stands 0.35 mm right of the
middle, so its antenna's keep-out leaves a track's room beside J1's pads. Its 2 corners are half its
width, and the other 6 share the rest of the circle equally: the touch and motion tiles beside the
radio are 10.016 mm, the 5 others 6.831 mm. The ring turns 66.9 degrees at the radio's 2 corners and
37.7 at each of the 6 others; 9 tiles would leave the small ones 5.8 mm, less than the 6.4 mm a
SOT-23 and 2 joints take. The radio and the 5 small tiles touch the finger at their middles; the
touch and motion tiles 1.59 mm off theirs, away from the radio (TOUCH).
"""

from __future__ import annotations

import math
import uuid
from pathlib import Path

import kicadgen

Q = kicadgen.Q
HERE = Path(__file__).resolve().parent

R_IN = 10.0  # the inner faces' cylinder
T = 0.8  # every tile's thickness
H = 12.0  # every tile's height, along the finger
W_RADIO = 13.2
TILES = ["radio", "touch", "clicks", "charge", "cell", "rail", "gauge", "motion"]


def _corners() -> dict[tuple[str, str], float]:
    """Each joint's tangent length: from the shared inner corner to where either face touches the
    cylinder. The radio's are half its width; the other corners share what is left of the turn:
    2 atan(radio) + (N - 2) atan(each) is half a turn, seen from the axis."""
    r = W_RADIO / 2
    each = round(R_IN * math.tan((math.pi - 2 * math.atan(r / R_IN)) / (len(TILES) - 2)), 4)
    joints = list(zip(TILES, TILES[1:] + TILES[:1], strict=True))
    return {j: (r if "radio" in j else each) for j in joints}


CORNER = _corners()
# Where each tile touches the finger, from its left edge, and its width: its 2 corners' lengths.
TOUCH = {name: CORNER[(TILES[i - 1], name)] for i, name in enumerate(TILES)}
WIDTH = {name: round(TOUCH[name] + CORNER[(name, TILES[(i + 1) % len(TILES)])], 4) for i, name in enumerate(TILES)}
X0, Y0 = 100.0, 100.0  # every tile's top left corner on its own board; y grows toward the hand

# Each joint's 8 pads, top to bottom, as the left tile names its right edge and the right tile its
# left edge. A pad no signal needs is ground: every joint holds 8 fillets.
JOINT_NETS = {
    # Each signal sits level with the module pin it serves (radio/design.py), and passes straight
    # across the tiles between at the same height.
    ("radio", "touch"): ["GND", "GND", "BTN_R", "GND", "BTN_L", "TSC_C", "TSC_B", "TSC_A"],
    ("touch", "clicks"): ["GND", "GND", "BTN_R", "GND", "BTN_L", "GND", "GND", "GND"],
    ("clicks", "charge"): ["GND"] * 8,
    ("charge", "cell"): ["GND", "VBAT", "VBAT", "GND", "CHG_STAT", "VCHG", "VCHG", "GND"],
    ("cell", "rail"): ["GND", "VBAT", "VBAT", "GND", "CHG_STAT", "GND", "GND", "GND"],
    ("rail", "gauge"): ["GND", "+3V3", "VBAT", "GND", "CHG_STAT", "GND", "GND", "GND"],
    ("gauge", "motion"): ["GND", "+3V3", "GND", "VBAT_SENSE", "CHG_STAT", "GND", "GND", "GND"],
    ("motion", "radio"): ["LED", "+3V3", "IMU_INT", "VBAT_SENSE", "CHG_STAT", "I2C_SDA", "I2C_SCL", "GND"],
}
JOINT_PITCH = 1.3
JOINT_FP = "Ring:Joint_Edge_1x08_P1.3mm"
# A joint is KiCad's Conn_01x08, but where a tile's ratings need what stands behind each pad (since
# v0.6: the motion tile's IMU, held by its operating ambient, whose pins reach both joints): there it
# is the ring's own symbol, its pins named by their nets, so that its facts (library/facts/
# ring-joint-motion.json) speak of that joint alone. Facts tell parts apart by symbol, not by value.
JOINT_SYMBOLS = {("motion", "gauge"): "Ring:Joint_MOTION_GAUGE", ("motion", "radio"): "Ring:Joint_MOTION_RADIO"}
JOINT_INSET = 0.8  # the pads' centres from the edge: 0.3 mm of board, then half a pad 1.0 mm across

R0402 = "Resistor_SMD:R_0402_1005Metric"
C0402 = "Capacitor_SMD:C_0402_1005Metric"
R0201 = "Resistor_SMD:R_0201_0603Metric"
C0201 = "Capacitor_SMD:C_0201_0603Metric"


def neighbours(name: str) -> tuple[str, str]:
    i = TILES.index(name)
    return TILES[i - 1], TILES[(i + 1) % len(TILES)]


def face_angle(name: str) -> float:
    """Where a tile touches the finger, in degrees round the ring from the radio tile's middle, in
    the direction the ring runs (each tile's +x)."""
    a = 0.0
    for prev, cur in zip(TILES, TILES[1:], strict=False):
        a += 2 * math.degrees(math.atan(CORNER[(prev, cur)] / R_IN))
        if cur == name:
            return a
    return 0.0


def on_face(name: str, r: float, s: float) -> tuple[float, float]:
    """A point of the ring's cross-section, seen from the hand with the radio on top: `r` out from
    the axis along the tile's normal, `s` along the tile from where it touches the finger (+x)."""
    a = math.radians(face_angle(name))
    return (r * math.sin(a) + s * math.cos(a), r * math.cos(a) - s * math.sin(a))


def _check_closed() -> None:
    """Every 2 neighbours share their inner corner, to 0.005 mm, the last tile and the radio too."""
    for i, name in enumerate(TILES):
        nxt = TILES[(i + 1) % len(TILES)]
        mine = on_face(name, R_IN, WIDTH[name] - TOUCH[name])
        theirs = on_face(nxt, R_IN, -TOUCH[nxt])
        if math.dist(mine, theirs) > 0.005:
            raise SystemExit(f"ring.py: the {name} and {nxt} tiles miss by {math.dist(mine, theirs):.3f} mm")


_check_closed()


class TileDesign(kicadgen.Design):
    """A tile: its stackup names the colours KiCad's 3D views read, matte black mask, white legend
    and gold (ENIG) pads."""

    @staticmethod
    def _stackup(copper: list[str], thickness: float = 1.6) -> list:
        out = kicadgen.Design._stackup(copper, thickness)
        colours = {"F.SilkS": "White", "B.SilkS": "White", "F.Mask": "Black", "B.Mask": "Black"}
        for item in out[1:]:
            if isinstance(item, list) and item[0] == "layer" and str(item[1]) in colours:
                item.insert(3, ["color", Q(colours[str(item[1])])])
            if isinstance(item, list) and item[0] == "copper_finish":
                item[1] = Q("ENIG")
        return out


def tile(name: str, namespace: uuid.UUID, sheet: str = "A4") -> TileDesign:
    """A tile's design with what every tile shares: its outline, rules, footprints, 4 layers with a
    ground plane on In1 (the only pour: both faces stay black), and its 2 joints (J1 on its left
    edge, J2 on its right). The caller adds its parts and calls `finish`."""
    w = WIDTH[name]
    d = TileDesign(
        name=f"signet_{name}",
        namespace=namespace,
        outline=(X0, Y0, X0 + w, Y0 + H),
        corner_radius=0.6,
        thickness=T,
        copper_layers=4,
        plane_layers=("In1.Cu",),
        sheet=sheet,
        track_width=0.15,
        clearance=0.12,
        via_size=0.45,
        via_drill=0.2,
    )
    d.footprint_dirs = {"Ring": HERE / "footprints" / "Ring.pretty"}
    d.symbol_dirs = {"Ring": HERE / "symbols" / "ring.kicad_sym"}
    d.rules = {"min_through_hole_diameter": 0.2, "min_via_diameter": 0.45, "min_text_height": 0.6,
               "min_text_thickness": 0.1}  # fmt: skip
    if name != "radio":  # the radio cuts its plane away under the antenna (radio/design.py)
        d.zone("GND", layers=("In1.Cu",), connect="solid")
    left, right = neighbours(name)
    for ref, other, nets, x in (
        ("J1", left, JOINT_NETS[(left, name)], X0 + JOINT_INSET),
        ("J2", right, JOINT_NETS[(name, right)], X0 + w - JOINT_INSET),
    ):
        d.add(ref, JOINT_SYMBOLS.get((name, other), "Connector_Generic:Conn_01x08"), other.upper(), JOINT_FP, sch_at=(0, 0), pcb_at=(x, Y0 + H / 2),
              pcb_rot=0, pcb_layer="F.Cu", nets={str(k + 1): net for k, net in enumerate(nets)},
              descr=f"Solder joint to the {other} tile")  # fmt: skip
    return d


def at(name: str, dx: float, dy: float) -> tuple[float, float]:
    """A point on a tile given from its middle: dx toward its right edge, dy toward the hand."""
    return (round(X0 + WIDTH[name] / 2 + dx, 4), round(Y0 + H / 2 + dy, 4))


def finish(d: kicadgen.Design, words: list[tuple[str, float, float, str, float]]) -> None:
    """Every tile's last step: its words, no references on the legend, and the schematic in rows."""
    for text, x, y, layer, size in words:
        d.text(text, x, y, layer, size, 0.1 if size < 0.8 else 0.15)
    for part in d.parts:
        part.hide_ref = True
    lay_out_schematic(d)


def lay_out_schematic(d: kicadgen.Design) -> None:
    """The joints at the sheet's left and right, the chips in a row between them, the small parts in
    rows under the chips; every net wired."""
    g = 2.54
    parts = {p.ref: p for p in d.parts}

    def size(p) -> tuple[int, int]:
        xs = [pin.x for pin in p.symbol.pins] or [0]
        ys = [pin.y for pin in p.symbol.pins] or [0]
        return round((max(xs) - min(xs)) / g) + 6, round((max(ys) - min(ys)) / g) + 6

    big = [p for r, p in parts.items() if r not in ("J1", "J2") and not (r[0] in "RCD" or r.startswith(("SW", "TP")))]
    small = [p for r, p in parts.items() if r not in ("J1", "J2") and p not in big]
    x, tall = 30, 20
    for p in big:
        w, h = size(p)
        p.sch_at, p.sch_rot = ((x + w // 2) * g, (12 + h // 2) * g), 0
        x += w + 6
        tall = max(tall, h)
    x = max(x, 30 + 9 * min(len(small), 6))
    for k, p in enumerate(small):
        p.sch_at, p.sch_rot = ((30 + 9 * (k % 6)) * g, (12 + tall + 8 + 10 * (k // 6)) * g), 0
    parts["J1"].sch_at, parts["J1"].sch_rot = (14 * g, (12 + tall // 2) * g), 0
    parts["J2"].sch_at, parts["J2"].sch_rot = ((x + 8) * g, (12 + tall // 2) * g), 180
    d.sch_wires = True
