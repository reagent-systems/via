"""Rosetta v0.4: one game controller for a PS4, a PS5, an Xbox, a Switch or anything over Bluetooth,
picked with a 5-position knob, on a board shaped and laid out like an Xbox 360 controller's.

v0.4 holds every fitted part to its maker's ratings and heat (README.md, "What changed in v0.4"):
single pull-ups for the packs, a BMI160, a Midas screen, light rings of Vishay RGB LEDs on 3 TLC5947
sinks (in place of the WS2812Bs and their level shifter), a TPS63000 with its divider,
the DRV8833 in its PowerPAD, the charger's input held to 1.46 A, the gauge's sense resistor on the
cell's positive lead, an XH cell connector, and E-Switch and Omron buttons. The rest is as below.

What v0.2 changes from v0.1: the board is the controller's own main board, not a carrier for
modules. Everything a hand touches is on it.

- The thumbsticks (SL, SR) solder on: ALPS RKJXV122400R holes (Footprint Rosetta.pretty, from the
  catalog's mounting drawing), which Hall-effect drop-in sticks share. Each axis is VCC, output, GND.
  Their prohibited wiring areas are keep-outs on the front.
- The triggers read on-board linear Hall sensors (U15, U16, DRV5055A1) under each trigger's magnet,
  on the shoulder horns, beside each trigger's mounting hole.
- The bumpers (SW10, SW11) are right-angle switches on the horns' top edges.
- 2 rumble motors on J7 and J8 in the grips, driven by the DRV8833 (U6), as the 360's are.
- The outline: 2 shoulder horns, a dip between them where the ESP32's antenna hangs out, the grips
  and a tab at the bottom with both USB-C ports.

The knob (SW1 and its ladder R40-R46), the auth donor port (J2), the RP2040, the ESP32, the ADC,
the IMU, the shift registers and the light ring work as in v0.1.

    workcenter design design.py --route --router auto     # from this folder

Board: 148 x 82 mm, 6 layers (F.Cu signal, In1.Cu GND plane, In2.Cu to In4.Cu signal, B.Cu signal). The
front carries what a hand touches; the back carries the electronics.
"""

from __future__ import annotations

import math
import uuid
from pathlib import Path

import kicadgen

# ---- the outline: a polygon whose corners are filleted ------------------------------------------
#
# Each corner is (x, y, radius), clockwise on the page (y grows downward). A corner that turns the
# other way (the notch between the grips) is concave. Shrinking the outline by `inset` moves every
# edge in, takes `inset` from a convex corner's radius and adds it to a concave one's, with the
# same centres: the shrunk outline is exact, so the router's boundary, the pours and the DRC agree.
CORNERS = [
    (100.0, 100.0, 12.0),  # top left
    (240.0, 100.0, 12.0),  # top right
    (250.0, 150.0, 12.0),  # right shoulder
    (240.0, 192.0, 16.0),  # right grip, outer tip
    (208.0, 192.0, 14.0),  # right grip, inner tip
    (198.0, 152.0, 10.0),  # the notch, right (concave)
    (142.0, 152.0, 10.0),  # the notch, left (concave)
    (132.0, 192.0, 14.0),  # left grip, inner tip
    (100.0, 192.0, 16.0),  # left grip, outer tip
    (90.0, 150.0, 12.0),  # left shoulder
]
NOTCH_Y = 152.0


def _fillets(inset: float) -> list[tuple[tuple[float, float], float, tuple[float, float], tuple[float, float]]]:
    """For each corner: its centre, its radius at `inset`, and where the arc meets the edge in and out."""
    n = len(CORNERS)
    out = []
    for i in range(n):
        (px, py, _), (x, y, r), (nx, ny, _) = CORNERS[i - 1], CORNERS[i], CORNERS[(i + 1) % n]
        din = ((x - px), (y - py))
        dout = ((nx - x), (ny - y))
        lin, lout = math.hypot(*din), math.hypot(*dout)
        din, dout = (din[0] / lin, din[1] / lin), (dout[0] / lout, dout[1] / lout)
        nin, nout = (-din[1], din[0]), (-dout[1], dout[0])  # inward normals
        convex = din[0] * dout[1] - din[1] * dout[0] > 0
        s = r if convex else -r
        # The centre: on the lines `s` in from both edges.
        a = (x + s * nin[0], y + s * nin[1])
        b = (x + s * nout[0], y + s * nout[1])
        det = din[0] * (-dout[1]) - din[1] * (-dout[0])
        t = ((b[0] - a[0]) * (-dout[1]) - (b[1] - a[1]) * (-dout[0])) / det
        c = (a[0] + t * din[0], a[1] + t * din[1])
        rr = r - inset if convex else r + inset
        sign = 1.0 if convex else -1.0
        # Where the arc touches each shrunk edge: from the centre, against the inward normal.
        tin = (c[0] - sign * rr * nin[0], c[1] - sign * rr * nin[1])
        tout = (c[0] - sign * rr * nout[0], c[1] - sign * rr * nout[1])
        out.append((c, rr, tin, tout))
    return out


def _arc(c, r, a, b, n):
    a0 = math.atan2(a[1] - c[1], a[0] - c[0])
    a1 = math.atan2(b[1] - c[1], b[0] - c[0])
    sweep = (a1 - a0 + math.pi) % (2 * math.pi) - math.pi
    return [(c[0] + r * math.cos(a0 + sweep * k / n), c[1] + r * math.sin(a0 + sweep * k / n)) for k in range(n + 1)]


class ControllerDesign(kicadgen.Design):
    """A Design whose edge is the controller's outline (CORNERS), not a rectangle."""

    def outline_polygon(self, inset: float = 0.0, n: int = 8) -> list[tuple[float, float]]:
        pts: list[tuple[float, float]] = []
        for c, r, tin, tout in _fillets(inset):
            for p in _arc(c, r, tin, tout, max(n, 4)):
                p = (round(p[0], 4), round(p[1], 4))
                if not pts or math.hypot(p[0] - pts[-1][0], p[1] - pts[-1][1]) > 1e-6:
                    pts.append(p)
        return pts

    def inside_outline(self, x: float, y: float, margin: float = 0.0) -> bool:
        poly = self.outline_polygon(margin, 16)
        inside = False
        for (ax, ay), (bx, by) in zip(poly, poly[1:] + poly[:1], strict=True):
            if (ay > y) != (by > y) and x < ax + (y - ay) * (bx - ax) / (by - ay):
                inside = not inside
        return inside

    def _edge_cuts(self, ns: uuid.UUID) -> list:
        fmt, Q = kicadgen.fmt, kicadgen.Q
        stroke = ["stroke", ["width", "0.1"], ["type", "default"]]
        fil = _fillets(0.0)
        items = []
        for i, (c, r, tin, tout) in enumerate(fil):
            mid = _arc(c, r, tin, tout, 2)[1]
            items.append(
                ["gr_arc", ["start", fmt(tin[0]), fmt(tin[1])], ["mid", fmt(mid[0]), fmt(mid[1])],
                 ["end", fmt(tout[0]), fmt(tout[1])], stroke, ["layer", Q("Edge.Cuts")],
                 ["uuid", kicadgen.uid(ns, f"edge/arc/{i}")]]
            )  # fmt: skip
            nxt = fil[(i + 1) % len(fil)][2]
            items.append(
                ["gr_line", ["start", fmt(tout[0]), fmt(tout[1])], ["end", fmt(nxt[0]), fmt(nxt[1])], stroke,
                 ["layer", Q("Edge.Cuts")], ["uuid", kicadgen.uid(ns, f"edge/line/{i}")]]
            )  # fmt: skip
        return items


# ---- footprints ---------------------------------------------------------------------------------
R0603 = "Resistor_SMD:R_0603_1608Metric"
C0603 = "Capacitor_SMD:C_0603_1608Metric"
C0805 = "Capacitor_SMD:C_0805_2012Metric"
RPACK = "Resistor_SMD:R_Array_Convex_4x0603"
TACT = "Button_Switch_SMD:SW_SPST_TL3342"
SMALL = "Button_Switch_SMD:SW_SPST_TL3305A"  # v0.4: E-Switch TL3305A, whose maker serves its data sheet
USBC = "Rosetta:USB_C_Receptacle_GCT_USB4085_Edge"  # KiCad's, its silk past the tab's edge left out (footprints/)
SH2 = "Connector_JST:JST_SH_SM02B-SRSS-TB_1x02-1MP_P1.00mm_Horizontal"
SH3 = "Connector_JST:JST_SH_SM03B-SRSS-TB_1x03-1MP_P1.00mm_Horizontal"
SH5 = "Connector_JST:JST_SH_SM05B-SRSS-TB_1x05-1MP_P1.00mm_Horizontal"
SOIC16 = "Package_SO:SOIC-16_3.9x9.9mm_P1.27mm"
B = "B.Cu"
FP_PWP = "Package_SO:HTSSOP-16-1EP_4.4x5mm_P0.65mm_EP3.4x5mm_Mask2.46x2.31mm_ThermalVias"

STICK = "Rosetta:Thumbstick_ALPS_RKJXV122400R"
BUMPER = "Button_Switch_THT:SW_SPST_Omron_B3F-315x_Angled"  # v0.4: Omron B3F-3150, side-operated
HOLE = "MountingHole:MountingHole_2.5mm_Pad"

# The outline, clockwise from the left horn's top left: (x, y, radius). The dip between the horns
# and the corners beside the bottom tab turn the other way (concave).
CORNERS[:] = [
    (96.0, 100.0, 10.0),  # left horn, outer
    (132.0, 100.0, 6.0),  # left horn, inner
    (140.0, 112.0, 6.0),  # the dip, left (concave)
    (180.0, 112.0, 6.0),  # the dip, right (concave)
    (188.0, 100.0, 6.0),  # right horn, inner
    (224.0, 100.0, 10.0),  # right horn, outer
    (234.0, 136.0, 14.0),  # right shoulder
    (212.0, 168.0, 12.0),  # right grip
    (184.0, 170.0, 6.0),  # beside the tab, right (concave)
    (178.0, 182.0, 5.0),  # the tab, right
    (142.0, 182.0, 5.0),  # the tab, left
    (136.0, 170.0, 6.0),  # beside the tab, left (concave)
    (108.0, 168.0, 12.0),  # left grip
    (86.0, 136.0, 14.0),  # left shoulder
]
DIP_Y = 112.0  # the edge between the horns: the ESP32's antenna hangs past it
TAB_Y = 182.0  # the bottom tab's edge: the 2 USB-C ports open through it

# ---- where things are ---------------------------------------------------------------------------
KNOB = (160.0, 144.0)  # the centre of SW1's shaft, where the 360 has its guide button
RING_R = 10.5  # the LEDs' circle round it
LABEL_R = 13.6  # the modes' names, outside the LEDs
STICK_L = (112.0, 128.0)  # left stick high, as an Xbox pad has it
STICK_R = (182.0, 154.0)  # right stick low, 3 mm lower than v0.2's to clear its LED ring
DPAD = (138.0, 151.0)
STICK_RING_R = 15.0  # each stick's ring of 8 LEDs, just outside its footprint's courtyard
STICK_RING_PHASE = 22.5  # the first LED's angle: 8 LEDs between the stick's 4 directions
OLED_AT = (177.5, 114.6)  # the screen module's pin 1; its body runs left across the dip
OLED_ROT = 270
FACE = (208.0, 127.0)
# The ESP32 module on the back, turned so its antenna hangs past the dip's edge into the air
# between the horns: the antenna's clearance (the bar of its courtyard) is off the board.
ESP_AT = (160.0, DIP_Y + 6.31)
# The 3 LED drivers (TLC5947, HTSSOP-32) on the back, each beside its ring, where the back is clear.
# KiCad's HTSSOP-32 without its thermal vias: they pass through to the front, where the rings' LEDs and
# the sticks' pins stand over each driver; the pad joins GND on the back.
FP_TLC = "Package_SO:HTSSOP-32-1EP_6.1x11mm_P0.65mm_EP5.2x11mm_Mask4.11x4.36mm"
KNOB_TLC = (149.3, 142.5)
LEFT_TLC = (103.0, 116.0)
RIGHT_TLC = (184.0, 139.5)
# Each driver's RIREF and VCC capacitor beside its pins 31 (IREF) and 32 (VCC), the top right at 0
# degrees and the top left at 90: (dx, dy, rotation) from the driver, each driver's own.
TLC_PARTS = {
    "U14": (((3.0, -7.0), 0), ((5.6, -5.5), 90)),  # R74 above the knob's pin row, C41 beside pin 32
    "U18": (((5.6, -2.3), 90), ((5.6, -5.5), 90)),
    "U19": (((-1.8, -6.1), 0), ((-5.0, -6.1), 0)),
}


def label_at(deg: float) -> tuple[float, float]:
    """Where a mode's name sits: outside its LED, the top one closer in."""
    r = 12.4 if deg == 90 else LABEL_R
    a = math.radians(deg)
    return (round(KNOB[0] + r * math.cos(a), 2), round(KNOB[1] - r * math.sin(a), 2))


# The 5 modes, left to right round the top of the knob: the angle of each LED on the ring, its label.
MODES = [(162, "PS4"), (126, "PS5"), (90, "XBOX"), (54, "SWITCH"), (18, "BT")]


def usb_at(x: float) -> tuple[float, float]:
    """A GCT USB4085's place for a receptacle centred on x that opens out of the bottom tab: the
    footprint's origin is pin A1, 2.975 mm from its centre line, at rotation 0."""
    return (x - 2.975, TAB_Y - 7.6)


def stick_keepouts(d: kicadgen.Design, x: float, y: float, name: str) -> None:
    """The stick's prohibited wiring area from its mounting drawing, as keep-outs on the front: d4 at
    the centre, d3.5 at (0, 8), the 2.2 mm slot between, and 4 x d2.6 at (+-3.5, +-3.4)."""
    for k, (cx, cy, r) in enumerate([(0, 0, 2.0), (0, 8, 1.75), (-3.5, -3.4, 1.3), (3.5, -3.4, 1.3),
                                      (-3.5, 3.4, 1.3), (3.5, 3.4, 1.3)]):  # fmt: skip
        d.keepout(d.circle(x + cx, y + cy, r, 16), layers=("F.Cu",), name=f"{name} {k}")
    d.keepout([(x - 1.1, y), (x + 1.1, y), (x + 1.1, y + 8), (x - 1.1, y + 8)], layers=("F.Cu",), name=f"{name} slot")


# ---- the schematic: blocks, each IC with its own parts; labels between blocks -----------------
BLOCKS = [
    # name, sheet origin in 2.54 mm steps (the A0 sheet is 468 x 331 steps), the parts
    ("console USB", (12, 14), ["J1", "R1", "R2", "R3", "R4"]),
    ("auth port", (12, 52), ["J2", "R5", "R6", "R7", "R8", "R9", "R10", "U13", "C1", "C2", "R11"]),
    ("power", (12, 100), ["J9", "U11", "U17", "U12", "L1", "L2", "R12", "R13", "R15", "C3", "C4", "C5", "C6", "C7",
                          "C8", "C9", "R14", "R53", "R77", "C52", "C47", "C48", "C49", "C50", "R72", "R73", "R54", "R55", "C53"]),
    ("screen", (12, 185), ["DS1", "C54"]),
    ("mechanical", (60, 185), ["H1", "H2", "H3", "H4"]),
    ("RP2040", (115, 14), ["U1", "C10", "C11", "C12", "C13", "C14", "C15", "C16", "C17", "C18", "Y1", "C19", "C20",
                          "R16", "U2", "C21", "R17", "R18", "SW17", "R19", "J10", "R26", "R27", "R47", "R48", "R49"]),
    ("ESP32", (115, 105), ["U3", "C22", "C23", "R20", "C24", "R21"]),
    ("light rings", (12, 240), ["U14", "U18", "U19", "C41", "C42", "C43", "R74", "R75", "R76"]
                                + [f"D{k}" for k in range(2, 23)]),
    ("sticks, ADC, knob", (200, 14), ["U4", "C25", "C26", "R22", "SL", "SR", "SW1", "R40", "R41", "R42", "R43",
                                       "R44", "R45", "R46", "C27"]),
    ("rumble", (200, 70), ["U6", "C28", "C29", "C30", "R23", "R24", "R50", "R51", "J7", "J8"]),
    ("IMU", (200, 125), ["U5", "R52", "C37", "C38"]),
    ("triggers", (200, 165), ["U15", "U16", "C31", "C32"]),
    ("buttons", (245, 125), ["U7", "C39", "U8", "C40"] + [f"R{k}" for k in range(56, 72)] + [ "SW2", "SW3", "SW4", "SW5", "SW6",
                             "SW7", "SW8", "SW9", "SW10", "SW11", "SW12", "SW13", "SW14", "SW18", "SW15", "SW16",
                             "SW19", "SW20"]),
]

def lay_out_schematic(d: kicadgen.Design) -> None:
    """Each block's ICs in a row, its small parts in rows of 8 under them. A net that stays in 1
    block is drawn as a wire; a net that joins 2 blocks is a label at each pin."""
    g = 2.54
    parts = {p.ref: p for p in d.parts}
    block_of = {}
    for name, (bx, by), refs in BLOCKS:
        x, col_h = bx, 0
        big = [r for r in refs if not (r[0] in "RCDQYHL" or r.startswith("SW"))]
        small = [r for r in refs if r not in big]
        for ref in big:
            p = parts[ref]
            xs = [pin.x for pin in p.symbol.pins] or [0]
            ys = [pin.y for pin in p.symbol.pins] or [0]
            w = (max(xs) - min(xs)) / g + 6
            h = (max(ys) - min(ys)) / g + 6
            p.sch_at = ((x + round(w / 2)) * g, (by + round(h / 2)) * g)
            p.sch_rot = 0
            x += round(w) + 4
            col_h = max(col_h, round(h))
            block_of[ref] = name
        sx, sy = bx, by + col_h + 6
        row = 32 if name == "light rings" else 8  # the light rings' 27 small parts in 1 row
        for k, ref in enumerate(small):
            p = parts[ref]
            p.sch_at = ((sx + 10 * (k % row)) * g, (sy + 9 * (k // row)) * g)
            p.sch_rot = 0
            block_of[ref] = name
    missing = [r for r in parts if r not in block_of]
    if missing:
        raise ValueError(f"no block for {missing}")
    blocks_of_net = {}
    for p in d.parts:
        for net in p.nets.values():
            blocks_of_net.setdefault(net, set()).add(block_of[p.ref])
    d.sch_label_nets = tuple(sorted(n for n, b in blocks_of_net.items() if len(b) > 1 and n not in d.power_nets))
    d.sch_wires = True


def build() -> kicadgen.Design:
    d = ControllerDesign(
        name="rosetta",
        namespace=uuid.UUID("9b2f6c41-5d0e-4a8b-b3c7-2e8f1a6d4c90"),
        outline=(86.0, 100.0, 234.0, 182.0),
        sheet="A0",  # v0.4: A1 had no room for the light rings' 3 drivers and 21 LEDs
        # 6 layers: F.Cu, In1.Cu a whole GND plane, In2-In4 signal, B.Cu. On 4 the RP2040's 0.4 mm
        # pins had 1 inner layer to fan out on, and every route left 2 to 6 of them open.
        copper_layers=6,
        plane_layers=("In1.Cu",),
        track_width=0.2,
        clearance=0.15,
        via_size=0.45,
        via_drill=0.2,
    )
    here = Path(__file__).resolve().parent
    d.symbol_dirs = {"Rosetta": here / "symbols" / "rosetta.kicad_sym"}
    d.footprint_dirs = {"Rosetta": here / "footprints" / "Rosetta.pretty"}
    d.power_nets = {
        "GND": "GND", "VBUS": "VBUS", "VSYS": "VCC", "BAT": "+BATT", "+3V3": "+3V3", "+1V1": "+1V1",
        "VBUS_HOST": "VBUS", "VINT": "VINT",
    }  # fmt: skip
    # No power-output pin drives these: VBUS comes in on J1, VSYS and BAT through the charger's
    # passive SYS and BAT pins.
    d.flagged_nets = ["GND", "VBUS", "VSYS", "VINT", "BAT"]
    d.net_classes = {
        # 0.4 mm: the widest track that enters the charger's 0.5 mm pins with 0.15 mm to the next;
        # up to 3 A in, 2.5 A to the cell, on short runs in the left grip.
        "power": {"width": 0.4, "clearance": 0.15, "via": 0.6, "via_drill": 0.3,
                  "nets": ["VBUS", "VSYS", "BAT", "CELL_N", "PMID", "CHG_SW", "BB_L1", "BB_L2", "VBUS_HOST"]},
        # 0.25 mm and 0.45 mm vias: the rails enter the RP2040's 0.4 mm pins (0.3 mm and 0.6 mm vias
        # left 3 of its supply pins open on every route). Under 300 mA on any branch.
        "rail": {"width": 0.25, "clearance": 0.15, "via": 0.45, "via_drill": 0.2, "nets": ["+3V3", "+1V1"]},
        # 0.3 mm: a motor draws 357 mA at most (R50, R51), about 60 mV over the 100 mm run to J7.
        # 0.15 mm: the rings' cathodes, 5.5 mA each, out of the LEDs' 0.45 mm pads 0.40 mm apart.
        "led": {"width": 0.15, "clearance": 0.15, "via": 0.45, "via_drill": 0.2,
                "nets": [f"{p}{k}_{c}" for p, n in (("LK", 5), ("LL", 8), ("LR", 8)) for k in range(n) for c in "RGB"]},
        "motor": {"width": 0.3, "clearance": 0.15, "via": 0.6, "via_drill": 0.3,
                  "nets": ["MOT_L+", "MOT_L-", "MOT_R+", "MOT_R-"]},
    }  # fmt: skip
    d.rules = {"min_through_hole_diameter": 0.2, "min_via_diameter": 0.45, "min_text_height": 0.8, "min_text_thickness": 0.12}
    d.zone("GND", layers=("In1.Cu",), connect="solid")

    def add(ref, lib, value, fp, at, nets, rot=0.0, layer="F.Cu"):
        return d.add(ref, lib, value, fp, sch_at=(0.0, 0.0), pcb_at=at, pcb_rot=rot, pcb_layer=layer, nets=nets)

    def r(ref, value, a, b, at, rot=0.0, layer=B, fp=R0603):
        return add(ref, "Device:R", value, fp, at, {"1": a, "2": b}, rot, layer)

    def c(ref, value, a, at, rot=0.0, layer=B, b="GND", fp=C0603):
        return add(ref, "Device:C", value, fp, at, {"1": a, "2": b}, rot, layer)

    # ---- USB to the console (J1) and to the auth donor (J2), both through the bottom tab ----------
    usb = {"A4": "VBUS", "A9": "VBUS", "B4": "VBUS", "B9": "VBUS", "A1": "GND", "A12": "GND", "B1": "GND",
           "B12": "GND", "SH": "GND", "A5": "CC1", "B5": "CC2", "A6": "USB_D+", "B6": "USB_D+",
           "A7": "USB_D-", "B7": "USB_D-"}  # fmt: skip
    J1X, J2X = 152.5, 167.5
    add("J1", "Connector:USB_C_Receptacle_USB2.0_16P", "CONSOLE", USBC, usb_at(J1X), usb)
    r("R1", "5.1k", "CC1", "GND", (J1X - 3.0, 170.0), 90)  # a device's Rd on each CC pin
    r("R2", "5.1k", "CC2", "GND", (J1X - 0.6, 170.0), 90)
    r("R3", "27", "USB_D+", "RP_D+", (J1X + 1.8, 170.0), 90)
    r("R4", "27", "USB_D-", "RP_D-", (J1X + 4.2, 170.0), 90)
    # By hand: J1's CC pins to their pull-downs, under and between the receptacle's 2 rows of pins.
    # The 30-pass route left both open; each piece was probed clear on that board.
    d.via("CC1", 148.6, 171.6)
    d.track("CC1", [(149.5, 170.82), (148.6, 171.6)], "B.Cu")
    d.track("CC1", [(148.6, 171.6), (148.6, 173.2), (151.22, 173.6), (151.22, 174.4)], "F.Cu")
    d.via("CC2", 151.9, 172.3)
    d.track("CC2", [(151.9, 170.82), (151.9, 172.3)], "B.Cu")
    d.track("CC2", [(151.9, 172.3), (156.1, 172.3), (156.1, 175.08), (153.78, 175.08), (153.78, 175.75)], "F.Cu")
    # And J2's CC2 the same way, 15 mm to the right.
    d.via("HCC2", 165.7, 172.3)
    d.track("HCC2", [(165.7, 170.82), (165.7, 172.3)], "B.Cu")
    d.track("HCC2", [(165.7, 172.3), (171.1, 172.3), (171.1, 175.08), (168.78, 175.08), (168.78, 175.75)], "F.Cu")
    host = {k: v.replace("VBUS", "VBUS_HOST").replace("CC", "HCC").replace("USB_D", "HOST_D")
            for k, v in usb.items()}  # fmt: skip
    add("J2", "Connector:USB_C_Receptacle_USB2.0_16P", "AUTH", USBC, usb_at(J2X), host)
    r("R5", "56k", "HCC1", "VBUS_HOST", (J2X - 4.2, 170.0), 90)  # a source's Rp: default USB power
    r("R6", "56k", "HCC2", "VBUS_HOST", (J2X - 1.8, 170.0), 90)
    r("R7", "27", "HOST_D+", "PIO_D+", (J2X + 0.6, 170.0), 90)
    r("R8", "27", "HOST_D-", "PIO_D-", (J2X + 3.0, 170.0), 90)
    r("R9", "15k", "HOST_D+", "GND", (J2X + 0.6, 166.6), 90)  # a host's pull-downs
    r("R10", "15k", "HOST_D-", "GND", (J2X + 3.0, 166.6), 90)
    add("U13", "Power_Management:TPS2051CDBV", "TPS2051C", "Package_TO_SOT_SMD:SOT-23-5", (J2X - 2.0, 162.5),
        {"1": "VBUS_HOST", "2": "GND", "3": "FAULT_N", "4": "HOST_EN", "5": "VBUS"}, 0, B)  # fmt: skip
    c("C1", "1u", "VBUS", (J2X - 6.0, 162.5), 90)
    c("C2", "10u", "VBUS_HOST", (J2X + 2.5, 162.5), 90, fp=C0805)
    r("R11", "100k", "HOST_EN", "GND", (J2X - 2.0, 159.0))  # the donor port is off in reset

    # ---- power, in the left grip: cell, charger with power path, fuel gauge, 3.3 V buck-boost ---
    # The cell: a 1-cell Li-ion pack with its 10k NTC (103AT) on a 3-way JST PH, on the back.
    # v0.4: a JST XH header (3 A a contact, JST's XH page) in place of v0.3's PH (2 A): the cell carries
    # the whole system on its own, up to 2.01 A, stated as 2.06 A (ratings.json, R14): 0.69 of the contact's rating, under
    # the commercial pack's 0.70. The motors' chop limit (R50, R51) is what keeps it there.
    add("J9", "Connector_Generic_MountingPin:Conn_01x03_MountingPin", "BATTERY",
        "Connector_JST:JST_XH_S3B-XH-SM4-TB_1x03-1MP_P2.50mm_Horizontal", (104.5, 150.0),
        {"1": "BAT", "2": "TS", "3": "CELL_N", "MP": "GND"}, 0, B)  # fmt: skip
    # U11, BQ25895: a 5 A switching charger whose power path runs the controller from USB with a flat
    # or missing cell, so USB-C is a data cable whatever the cell holds. v0.4: ILIM (R12, 270 ohm) caps
    # the input at KILIM's greatest over R12's least, 390 / 267.3 = 1.46 A (SLUSC88C, page 9), and the
    # firmware sets 1.536 A into the cell: the BQ25895's RthetaJA, 31.8 C/W on no named board, holds it
    # to 0.71 W of heat at 40 C (sim/heat.cir); v0.3's 2.96 A in and 2.5 A of charge made more. D+ and D- are left open: with no BC1.2 or HVDCP handshake the charger never asks
    # a quick charger for 9 or 12 V, which would reach the auth donor's 5 V port through U13.
    add("U11", "Battery_Management:BQ25895RTW", "BQ25895", "Package_DFN_QFN:Texas_RTW_WQFN-24-1EP_4x4mm_P0.5mm_EP2.7x2.7mm_ThermalVias",
        (118.0, 152.0), {"1": "VBUS", "4": "CHG_STAT", "5": "I2C0_SCL", "6": "I2C0_SDA", "7": "CHG_INT",
                         "8": "GND", "9": "GND", "10": "ILIM", "11": "TS", "13": "BAT", "14": "BAT", "15": "VSYS",
                         "16": "VSYS", "17": "GND", "18": "GND", "25": "GND", "19": "CHG_SW", "20": "CHG_SW",
                         "21": "BTST", "22": "REGN", "23": "PMID"}, 0, B)  # fmt: skip
    add("L1", "Device:L", "1u", "Inductor_SMD:L_Coilcraft_XAL4020-XXX", (118.0, 159.5),
        {"1": "CHG_SW", "2": "VSYS"}, 0, B)  # fmt: skip
    r("R12", "270", "ILIM", "GND", (113.5, 156.6), 90)  # clear of PMID's neck; v0.4: 270 ohm, 1.46 A at most
    r("R13", "5.23k", "REGN", "TS", (122.6, 155.5), 90)  # the TS divider of TI's BQ2589x EVM for a 103AT
    r("R15", "30.1k", "TS", "GND", (125.0, 155.5), 90)
    c("C3", "1u", "VBUS", (113.5, 149.0), 90)
    c("C4", "10u", "PMID", (113.5, 152.5), 90, fp=C0805)
    c("C5", "47n", "BTST", (122.6, 149.0), 90, b="CHG_SW")
    c("C6", "4.7u", "REGN", (125.0, 149.0), 90, fp=C0805)  # 25 V in 0805: REGN reaches 6.4 V (SLUSC88C, 7.5)
    c("C7", "10u", "VSYS", (123.0, 160.5), 90, fp=C0805)
    c("C8", "10u", "VSYS", (125.4, 160.5), 90, fp=C0805)
    c("C9", "10u", "BAT", (127.8, 160.5), 90, fp=C0805)
    # U17, STC3115: the gas gauge the screen reads (ST DocID023755 Rev 9). v0.4: in place of TI's
    # BQ27441-G1, whose data sheet prints neither a junction limit nor a supply current's maximum, so
    # the SIM gate could neither bound it nor hold it by its ambient (its VDD is a regulator's output).
    # ST prints its operating free-air range (table 3, page 6) and no internal regulator. It counts
    # charge through R14 (10 mOhm) in the cell's return, as ST's application schematic draws Rcg
    # (figure 4, page 10): CG on the cell's side (CELL_N), GND on the board's; 2.01 A makes 20 mV, inside
    # CG's +-40 mV (table 4, page 7). VCC and VIN on the cell's positive terminal (BAT); C52 is the
    # 1 uF of table 6. BATD/CD to GND through R53: the cell is screwed in, so it reads "present"
    # (below 1.61 V); 10k, not table 6's 1k, keeps the pin's charge-inhibit drive to 0.45 mA, under the
    # 3 mA it is rated at (page 8). RSTIO pulled up to +3V3 by R77 (an open drain, page 5). ALM is not
    # used: no GPIO is free, and the firmware reads the alarm bits over I2C (address 0x70, table 9, page 22).
    add("U17", "Rosetta:STC3115", "STC3115", "Rosetta:ST_DFN-10_2x3mm_P0.5mm", (134.0, 165.0),
        {"2": "I2C0_SDA", "3": "I2C0_SCL", "5": "GND", "6": "CELL_N", "7": "GAUGE_RST", "8": "GAUGE_BATD",
         "9": "BAT", "10": "BAT"}, 0, B)  # fmt: skip
    r("R14", "10m", "CELL_N", "GND", (108.5, 157.6), 0, fp="Resistor_SMD:R_0805_2012Metric")
    r("R53", "10k", "GAUGE_BATD", "GND", (131.2, 161.6), 0)
    r("R77", "10k", "GAUGE_RST", "+3V3", (137.4, 167.0), 90)
    c("C52", "1u", "BAT", (139.4, 166.0), 90)
    # U12, TPS63000: a buck-boost that holds +3V3 from the cell's 4.35 V down to its end, where the
    # v0.1 regulator dropped out. PS/SYNC low: power save at light load, for battery life. v0.4: the
    # adjustable TPS63000 with R72 and R73 in place of v0.3's fixed TPS63001, whose data sheet prints no
    # accuracy of its 3.3 V; the TPS63000's feedback is 495 to 505 mV (SLVS520C, 6.5), so +3V3 is
    # 0.5 V x (1 + 1M / 169k) = 3.46 V (R2 near TI's 200k, section 8.2.2.1), 3.42 V to 3.50 V at the
    # corners of VFB and R72 and R73 of 0.1 % (Vishay TNPW e3, document 28758; 1M is an 0805, past the
    # TNPW0603's 332k). The least keeps the debug host's 3.63 V (SWCLK, SWDIO) and a USB line's 3.6 V
    # within IOVDD + 0.3 V of the RP2040's pins; the greatest leaves the 79 mV a load step lifts it by
    # (sim/load_step_u12.cir) under the ESP32's 3.6 V. With 1 % resistors, 3.37 V to 3.55 V, the step
    # took it to 3.63 V. L2: 2.2 uH, the inductance of TI's typical application (page 1),
    # in Coilcraft's XAL4020 (4.0 A rms): the LPS4018's 1.5 A left U12's 1.07 A peak over the commercial
    # pack's 0.60 of it.
    add("U12", "Regulator_Switching:TPS63000", "TPS63000", "Package_SON:Texas_DRC0010J_ThermalVias", (116.0, 166.0),
        {"1": "+3V3", "2": "BB_L2", "3": "GND", "4": "BB_L1", "5": "VSYS", "6": "VSYS", "7": "GND", "8": "VSYS",
         "9": "GND", "10": "BB_FB", "11": "GND"}, 0, B)  # fmt: skip
    r("R72", "1M", "+3V3", "BB_FB", (122.0, 165.5), 90, layer="F.Cu", fp="Resistor_SMD:R_0805_2012Metric")  # on the front, behind L2
    r("R73", "169k", "BB_FB", "GND", (124.4, 165.5), 90, layer="F.Cu")
    add("L2", "Device:L", "2.2u", "Inductor_SMD:L_Coilcraft_XAL4020-XXX", (122.0, 166.0), {"1": "BB_L1", "2": "BB_L2"}, 90, B)
    c("C47", "10u", "VSYS", (112.0, 166.0), 90, fp=C0805)
    c("C48", "10u", "+3V3", (127.0, 165.0), 90, fp=C0805)
    c("C49", "10u", "+3V3", (129.4, 165.0), 90, fp=C0805)
    c("C50", "100n", "VSYS", (114.6, 163.2))

    # Necks out of the 0.5 mm pins of U11 and U12 (P4 step 11). The power class's 0.4 mm does
    # not fit between them, and an 8-pass route left each of these open. Each pin leaves at its own
    # width and widens past the pad row. v0.4: the via that took VINA's neck to the front is gone;
    # Tracewright reaches the neck on the back, and left the via joined on 1 layer (DRC via_dangling).
    d.track("GND", [(114.6, 166.0), (115.4, 166.0)], B, width=0.24)  # U12 PGND to its pad
    d.track("VSYS", [(117.4, 166.0), (118.2, 166.0), (118.2, 165.0), (117.4, 165.0)], B, width=0.24)  # VINA, EN
    for y in (165.5, 166.5):  # PS/SYNC and GND, inside the VSYS neck: in to the pad
        d.track("GND", [(117.4, y), (116.7, y)], B, width=0.24)
    d.track("VSYS", [(113.825, 163.2), (114.6, 164.0), (114.6, 165.0)], B, width=0.24)  # C50 to VIN
    d.track("GND", [(115.375, 163.2), (115.6, 163.7), (115.6, 164.6)], B, width=0.24)
    # The charge path: BAT's 2 pins into a bar and 2 vias.
    d.track("BAT", [(119.963, 150.75), (120.9, 150.75)], B, width=0.25)
    d.track("BAT", [(119.963, 151.25), (120.9, 151.25)], B, width=0.25)
    d.track("VSYS", [(120.2, 151.75), (120.2, 152.25)], B, width=0.24)  # SYS's 2 pins joined at their pads
    d.track("BAT", [(120.9, 149.6), (120.9, 151.25)], B, width=0.5)
    d.track("BAT", [(120.9, 150.6), (121.6, 150.6)], B, width=0.5)
    d.via("BAT", 120.9, 149.6)
    d.via("BAT", 121.6, 150.6)
    # PMID to its capacitor, under the package's edge.
    d.track("PMID", [(117.25, 153.963), (117.25, 154.85)], B, width=0.25)
    d.track("PMID", [(117.25, 154.85), (114.4, 154.85), (113.9, 154.35), (113.9, 153.6)], B, width=0.4)
    # The system rail for the ADC (channel 7), halved.
    r("R54", "100k", "VSYS", "VSYS_DIV", (135.6, 147.2), 90)
    r("R55", "100k", "VSYS_DIV", "GND", (137.6, 147.2), 90)
    c("C53", "100n", "VSYS_DIV", (139.6, 147.2), 90)

    # ---- RP2040 (U1), its flash (U2), crystal (Y1), on the back left of centre --------------------
    rp = {
        "1": "+3V3", "10": "+3V3", "22": "+3V3", "33": "+3V3", "42": "+3V3", "49": "+3V3",
        "48": "+3V3", "43": "+3V3", "44": "+3V3", "45": "+1V1", "23": "+1V1", "50": "+1V1", "57": "GND",
        "19": "GND", "20": "XIN", "21": "XOUT", "24": "SWCLK", "25": "SWDIO", "26": "RUN",
        "46": "RP_D-", "47": "RP_D+",
        "51": "QSPI_SD3", "52": "QSPI_SCLK", "53": "QSPI_SD0", "54": "QSPI_SD2", "55": "QSPI_SD1", "56": "QSPI_SS",
        "2": "ESP_RXD", "3": "ESP_TXD", "4": "ESP_EN", "5": "ESP_IO0", "6": "I2C0_SDA", "7": "I2C0_SCL", "8": "TURBO_A", "9": "TURBO_B",
        "11": "ADC_MISO", "12": "ADC_CS", "13": "ADC_SCK", "14": "ADC_MOSI",
        "15": "SR_PL", "16": "SR_CLK", "17": "SR_Q", "18": "LED_LAT",
        "27": "PIO_D+", "28": "PIO_D-", "29": "HOST_EN", "30": "FAULT_N",
        "31": "RUMBLE_L_A", "32": "RUMBLE_L_B", "34": "RUMBLE_R_A", "35": "RUMBLE_R_B",
        "36": "MOT_SLEEP", "37": "IMU_INT", "38": "CHG_INT", "39": "PADDLE_L", "40": "PADDLE_R", "41": "CHG_STAT",
    }  # fmt: skip
    U1 = (138.0, 127.0)
    add("U1", "MCU_RaspberryPi:RP2040", "RP2040", "Package_DFN_QFN:QFN-56-1EP_7x7mm_P0.4mm_EP3.2x3.2mm", U1, rp, 0, B)
    for vx in (-0.8, 0.8):
        for vy in (-0.8, 0.8):
            d.via("GND", U1[0] + vx, U1[1] + vy)  # the exposed pad into the In1 plane
    # 4 of the IO supply's caps on the QFN's corners, where it has no pins; the rest a row out.
    for i, (dx, dy) in enumerate([(-5.4, -5.4), (-5.4, 5.4), (5.4, -5.4), (5.4, 5.4), (-2.2, -8.0), (2.2, -8.0)]):
        c(f"C{10 + i}", "100n", "+3V3", (U1[0] + dx, U1[1] + dy))
    # By hand: the core supply from VREG_VOUT (pin 45, the bottom row) to DVDD (pin 23, the top row),
    # down through a via at each and along In2 under the chip, between its ground vias.
    d.via("+1V1", 139.8, 132.2)
    d.via("+1V1", 138.6, 121.8)
    d.track("+3V3", [(138.2, 130.6), (138.6, 130.6)], B, width=0.2)  # IOVDD pins 48 and 49, joined at their pads
    d.track("+1V1", [(139.8, 130.44), (139.8, 132.2)], "B.Cu")
    d.track("+1V1", [(138.6, 123.56), (138.6, 121.8)], "B.Cu")
    d.track("+1V1", [(138.6, 121.8), (139.5, 122.7), (139.5, 131.3), (139.8, 132.2)], "In2.Cu")
    c("C16", "1u", "+3V3", (U1[0] - 2.2, U1[1] + 8.0))  # VREG_VIN
    c("C17", "1u", "+1V1", (U1[0] + 2.2, U1[1] + 8.0))  # VREG_VOUT
    c("C18", "100n", "+1V1", (U1[0] + 6.2, U1[1] + 8.0))
    add("Y1", "Device:Crystal_GND24", "12MHz", "Crystal:Crystal_SMD_3225-4Pin_3.2x2.5mm", (129.5, 127.0),
        {"1": "XIN", "2": "GND", "3": "XTAL_O", "4": "GND"}, 90, B)  # fmt: skip
    c("C19", "15p", "XIN", (126.0, 124.5))
    c("C20", "15p", "XTAL_O", (126.0, 129.5))
    r("R16", "1k", "XTAL_O", "XOUT", (129.5, 132.5))
    add("U2", "Memory_Flash:W25Q128JVS", "W25Q128JV", "Package_SO:SOIC-8_5.3x5.3mm_P1.27mm", (138.0, 141.0),
        {"1": "QSPI_SS", "2": "QSPI_SD1", "3": "QSPI_SD2", "4": "GND", "5": "QSPI_SD0", "6": "QSPI_SCLK",
         "7": "QSPI_SD3", "8": "+3V3"}, 0, B)  # fmt: skip
    c("C21", "100n", "+3V3", (143.5, 138.5), 90)
    r("R17", "10k", "QSPI_SS", "+3V3", (132.0, 138.5), 90)
    r("R18", "10k", "RUN", "+3V3", (131.0, 119.0))
    add("SW17", "Switch:SW_Push", "BOOTSEL", SMALL, (125.5, 115.0), {"1": "BOOT_R", "2": "GND"}, 90, B)
    r("R19", "1k", "QSPI_SS", "BOOT_R", (133.5, 114.5))
    add("J10", "Connector_Generic_MountingPin:Conn_01x03_MountingPin", "SWD", SH3, (131.0, 106.0),
        {"1": "SWCLK", "2": "GND", "3": "SWDIO", "MP": "GND"}, 0, B)  # fmt: skip
    # I2C0's pull-ups: 2.2k, so the bus rises in time at Standard-mode's 400 pF (sim/i2c_rise.cir).
    for k, net in enumerate(("I2C0_SDA", "I2C0_SCL")):
        r(f"R{26 + k}", "2.2k", net, "+3V3", (140.0 + 2.4 * k, 115.0), 90)

    # ---- ESP32 (U3): Bluetooth Classic and BLE, on the back, its antenna past the dip -------------
    add("U3", "Rosetta:ESP32-WROOM-32E", "ESP32-WROOM-32E", "Rosetta:ESP32-WROOM-32E_Edge", ESP_AT,
        {"2": "+3V3", "1": "GND", "15": "GND", "38": "GND", "39": "GND", "3": "ESP_EN", "25": "ESP_IO0",
         "34": "ESP_RXD", "35": "ESP_TXD"}, 180, B)  # fmt: skip
    c("C22", "10u", "+3V3", (181.0, 114.5), 90, fp=C0805)
    c("C23", "100n", "+3V3", (183.4, 114.5), 90)
    r("R20", "10k", "ESP_EN", "+3V3", (181.0, 118.5), 90)
    c("C24", "1u", "ESP_EN", (183.4, 118.5), 90)
    r("R21", "10k", "ESP_IO0", "+3V3", (147.4, 128.0), 90)

    # ---- the analog inputs: sticks, Hall triggers, knob, cell (U4) --------------------------------
    U4 = (181.0, 128.0)
    add("U4", "Analog_ADC:MCP3208", "MCP3208", SOIC16, U4,
        {"1": "STICK_LX", "2": "STICK_LY", "3": "STICK_RX", "4": "STICK_RY", "5": "TRIG_L", "6": "TRIG_R",
         "7": "MODE_SENSE", "8": "VSYS_DIV", "9": "GND", "10": "ADC_CS", "11": "ADC_MOSI", "12": "ADC_MISO",
         "13": "ADC_SCK", "14": "GND", "15": "+3V3", "16": "+3V3"}, 90, B)  # fmt: skip
    c("C25", "100n", "+3V3", (U4[0] + 6.5, U4[1] - 4.0), 90)
    c("C26", "1u", "+3V3", (U4[0] + 6.5, U4[1] - 1.0), 90)
    r("R22", "10k", "ADC_CS", "+3V3", (U4[0] + 6.5, U4[1] + 2.0), 90)

    def stick(ref, at, side):
        # Each axis's ends on the rails and its middle pin out: a pot as a divider, a Hall drop-in
        # as VCC, output, GND. a and d are the push switch's 2 sides; b and c are soldered, unused.
        add(ref, "Rosetta:THUMBSTICK_HALL", f"STICK_{side}", STICK, at,
            {"A1": "+3V3", "A2": f"STICK_{side}X", "A3": "GND", "B1": "+3V3", "B2": f"STICK_{side}Y", "B3": "GND",
             "a": f"BTN_{side}3", "d": "GND", "MP": "GND"})  # fmt: skip
        stick_keepouts(d, *at, f"{side} stick")

    stick("SL", STICK_L, "L")
    stick("SR", STICK_R, "R")

    # The triggers: a linear Hall sensor under each trigger's magnet, on the horn, with its cap.
    for ref, cref, at, side in (("U15", "C31", (106.0, 110.0), "L"), ("U16", "C32", (214.0, 110.0), "R")):
        add(ref, "Sensor_Magnetic:DRV5055A1xDBZxQ1", "DRV5055A1", "Package_TO_SOT_SMD:SOT-23", at,
            {"1": "+3V3", "2": f"TRIG_{side}", "3": "GND"}, 0)  # fmt: skip
        c(cref, "100n", "+3V3", (at[0], at[1] - 3.2), 0, layer="F.Cu")  # above it: the stick ring's LED is below

    # The knob and its ladder (see sim/mode_*.cir): taps from 5/6 of 3.3 V down to 1/6.
    sw1 = {"C": "MODE_SENSE", "MP": "GND"} | {str(k): f"TAP{k}" for k in range(1, 6)}
    add("SW1", "Switch:SW_SP5T_NR01105", "MODE", "Button_Switch_THT:SW_NKK_NR01",
        (KNOB[0] - 5.08, KNOB[1] - 2.54), sw1)  # fmt: skip
    ladder = ["+3V3", "TAP1", "TAP2", "TAP3", "TAP4", "TAP5", "GND"]
    for k in range(6):
        r(f"R{40 + k}", "1k", ladder[k], ladder[k + 1], (152.8 + 2.4 * k, 153.5), 90)
    # By hand: the knob's pin 5 to R44, on the front round the knob's mounting pads (2 routes
    # left this 1 link open; each piece was probed clear on the routed board).
    d.via("TAP5", 162.4, 151.4)
    d.track("TAP5", [(154.92, 146.54), (154.92, 150.6), (162.4, 150.6), (162.4, 151.4)], "F.Cu")
    d.track("TAP5", [(162.4, 151.4), (162.4, 152.68)], "B.Cu")
    r("R46", "100k", "MODE_SENSE", "GND", (167.2, 153.5), 90)
    c("C27", "100n", "MODE_SENSE", (169.6, 153.5), 90)

    # ---- rumble: 2 motors in the grips, on the DRV8833's 2 bridges (U6) ---------------------------
    U6 = (196.0, 141.0)
    # v0.4: the DRV8833 in its PowerPAD package (PWP), its pad on GND through vias into In1: the plain
    # TSSOP's RthetaJA is 103.1 C/W, the PWP's 40.5 (SLVSAR1E, 6.4), and 2 stalled motors at the chop
    # current heat the bridges by about 0.3 W (sim/heat.cir).
    add("U6", "Driver_Motor:DRV8833PWP", "DRV8833", FP_PWP, U6,
        {"1": "MOT_SLEEP", "2": "MOT_L+", "3": "ISEN_A", "4": "MOT_L-", "5": "MOT_R-", "6": "ISEN_B", "7": "MOT_R+",
         "8": "FAULT_N", "9": "RUMBLE_R_A", "10": "RUMBLE_R_B", "11": "VCP", "12": "VSYS", "13": "GND",
         "14": "VINT", "15": "RUMBLE_L_B", "16": "RUMBLE_L_A", "17": "GND"}, 90, B)  # fmt: skip
    c("C28", "10u", "VSYS", (U6[0] - 5.0, U6[1] - 2.0), 90, fp=C0805)
    c("C29", "2.2u", "VINT", (U6[0] - 5.0, U6[1] + 2.0), 90)
    c("C30", "10n", "VCP", (U6[0] + 5.0, U6[1] + 2.0), 90, b="VSYS")
    r("R23", "100k", "MOT_SLEEP", "GND", (U6[0] + 5.0, U6[1] - 2.0), 90)
    r("R24", "10k", "FAULT_N", "+3V3", (U6[0] + 7.4, U6[1] - 2.0), 90)
    # Each bridge's current through 0.68 ohm: the DRV8833 chops at 200 mV, 294 mA, a stalled motor's
    # (240 mV over 0.68 ohm - 1 %, 357 mA, at the most). v0.3's 0.5 ohm let the 2 motors take the cell's
    # current over 0.70 of J9's contacts' 3 A.
    r("R50", "0.68", "ISEN_A", "GND", (U6[0] - 1.2, U6[1] + 5.5), 90)
    r("R51", "0.68", "ISEN_B", "GND", (U6[0] + 1.2, U6[1] + 5.5), 90)
    for jref, at, side in (("J7", (98.0, 146.0), "L"), ("J8", (222.0, 146.0), "R")):
        add(jref, "Connector_Generic_MountingPin:Conn_01x02_MountingPin", f"RUMBLE_{side}", SH2, at,
            {"1": f"MOT_{side}+", "2": f"MOT_{side}-", "MP": "GND"}, 0)  # fmt: skip
        # Each mounting pad down to the ground plane: the first routes left both pads of each apart.
        for mx in (-1.8, 1.8):
            d.via("GND", at[0] + mx, at[1] + 3.6)
            d.track("GND", [(at[0] + mx, at[1] + 1.875), (at[0] + mx, at[1] + 3.6)], "F.Cu")

    # ---- the IMU (U5), on the back under the right stick's top -----------------------------------
    # v0.4: a Bosch BMI160 in place of v0.3's LSM6DSL. ST prints its operating range as "Top", which
    # names neither the ambient nor the junction, and no thermal figure; Bosch's datasheet gives the
    # operating ambient, TA -40 to +85 C (BST-BMI160-DS000, section 1.1). In I2C: CSB to VDDIO, SDO to
    # GND through R52 for address 0x68 (table 25). INT2 is not used and left open (DNC, the note under
    # the pin table); the secondary interface's ASDx, ASCx, OCSB and OSDO are left open: unused, they
    # are high impedance (the same note).
    U5 = (173.0, 136.0)
    add("U5", "Sensor_Motion:BMI160", "BMI160", "Package_LGA:Bosch_LGA-14_3x2.5mm_P0.5mm", U5,
        {"1": "IMU_SDO", "4": "IMU_INT", "5": "+3V3", "6": "GND", "7": "GND", "8": "+3V3",
         "12": "+3V3", "13": "I2C0_SCL", "14": "I2C0_SDA"}, 0, B)  # fmt: skip
    r("R52", "10k", "IMU_SDO", "GND", (U5[0], U5[1] + 3.8), 90)
    c("C37", "100n", "+3V3", (U5[0] + 3.5, U5[1] - 1.0), 90)
    c("C38", "100n", "+3V3", (U5[0] + 3.5, U5[1] + 2.0), 90)

    # ---- buttons: 16 on 2 shift registers (U7 left, U8 right), each input pulled up -------------
    left = ["UP", "DOWN", "LEFT", "RIGHT", "L1", "L3", "SHARE", "HOME"]
    right = ["Y", "B", "A", "X", "R1", "R3", "OPTIONS", "CAPTURE"]
    shift = {"1": "SR_PL", "2": "SR_CLK", "8": "GND", "15": "GND", "16": "+3V3"}
    order = ["11", "12", "13", "14", "3", "4", "5", "6"]  # D0..D7
    add("U7", "74xx:74HC165", "74HC165", SOIC16, (138.0, 158.0),
        shift | {"10": "GND", "9": "SR_MID"} | {p: f"BTN_{n}" for p, n in zip(order, left, strict=True)}, 90, B)  # fmt: skip
    add("U8", "74xx:74HC165", "74HC165", SOIC16, (208.0, 127.0),
        shift | {"10": "SR_MID", "9": "SR_Q"} | {p: f"BTN_{n}" for p, n in zip(order, right, strict=True)}, 0, B)  # fmt: skip
    r("R47", "10k", "SR_PL", "+3V3", (144.5, 115.0), 90)  # the RP2040's pins float in reset
    r("R48", "100k", "SR_CLK", "GND", (146.9, 115.0), 90)
    r("R49", "10k", "LED_LAT", "+3V3", (149.3, 115.0), 90)  # the LED drivers' BLANK high in reset
    c("C39", "100n", "+3V3", (138.0, 163.0))
    c("C40", "100n", "+3V3", (208.0, 120.5))
    # Each input's 10k pull-up to +3V3, 1 resistor a button. v0.3 had 4 resistor packs (RN1-RN4): a
    # pack of 4 resistors in 1 body has no line of `workcenter ratings` that holds its power, so v0.4
    # takes 16 single 0603s, in 4 rows where the packs stood.
    for k, (names, (gx, gy), vertical) in enumerate(((left[:4], (133.5, 151.0), True),
                                                       (left[4:], (142.5, 151.0), True),
                                                       (right[:4], (202.5, 127.0), False),
                                                       (right[4:], (213.5, 127.0), False))):  # fmt: skip
        for j, name in enumerate(names):
            o = (j - 1.5) * 1.6
            at = (gx + o, gy) if vertical else (gx, gy + o)
            r(f"R{56 + 4 * k + j}", "10k", f"BTN_{name}", "+3V3", at, 90 if vertical else 0)

    def button(ref, name, at, rot=0.0, fp=TACT, layer="F.Cu", net=None):
        add(ref, "Switch:SW_Push", name, fp, at, {"1": net or f"BTN_{name}", "2": "GND"}, rot, layer)

    dx, dy = DPAD
    button("SW2", "UP", (dx, dy - 7.5))
    button("SW3", "DOWN", (dx, dy + 7.5))
    button("SW4", "LEFT", (dx - 7.5, dy), 90)
    button("SW5", "RIGHT", (dx + 7.5, dy), 90)
    fx, fy = FACE
    button("SW6", "Y", (fx, fy - 7.5))
    button("SW7", "A", (fx, fy + 7.5))
    button("SW8", "X", (fx - 7.5, fy), 90)
    button("SW9", "B", (fx + 7.5, fy), 90)
    # The bumpers: right-angle switches whose plungers stand out of the horns' top edge.
    # The B3F-3150's plunger stands 6.4 mm past its pins (its footprint's body): pins 6.4 mm in from
    # the horn's edge put the plunger's face at the edge, where v0.3's PTS645 had it.
    button("SW10", "L1", (114.0 - 2.25, 106.45), fp=BUMPER)
    button("SW11", "R1", (206.0 - 2.25, 106.45), fp=BUMPER)
    # The TL3305A's leads reach 3.6 mm from its centre: the 4 small buttons stand turned, their leads
    # up and down, and their names stand clear of them.
    button("SW12", "SHARE", (146.0, 131.0), 90, fp=SMALL)  # View
    button("SW13", "OPTIONS", (174.0, 131.0), 90, fp=SMALL)  # Menu
    button("SW14", "HOME", (156.5, 160.0), 90, fp=SMALL)
    button("SW18", "CAPTURE", (163.5, 160.0), 90, fp=SMALL)
    button("SW15", "PADDLE_L", (100.0, 140.0), layer=B, net="PADDLE_L")
    # The turbo buttons beside the paddles: each press steps its side's turbo mode (firmware/src/turbo.c).
    button("SW19", "TURBO_A", (98.0, 126.0), layer=B, net="TURBO_A")
    button("SW20", "TURBO_B", (222.0, 126.0), layer=B, net="TURBO_B")
    button("SW16", "PADDLE_R", (220.0, 140.0), layer=B, net="PADDLE_R")

    # ---- mounting: the shell's 4 screws, 2 by the triggers' pivots, 2 in the grips -------------
    for ref, at in (("H1", (124.0, 108.0)), ("H2", (196.0, 108.0)), ("H3", (126.0, 140.0)), ("H4", (202.0, 160.0))):
        add(ref, "Mechanical:MountingHole_Pad", "M2.5", HOLE, at, {"1": "GND"})

    # ---- the light rings: 21 RGB LEDs, each colour sunk by a constant-current driver -----------
    # v0.4: v0.3's WS2812B-2020s took VDD 3.7 to 5.3 V, and VSYS runs from 2.9 V; Worldsemi prints no
    # thermal figure and no ambient. Each ring is now Vishay VLMRGB1500s (1 x 1 mm, common anode, held by
    # their operating ambient, Tamb to 85 C, and their derating curve, document 80510 pages 2 and 4),
    # their anodes on VSYS, each colour's cathode on 1 output of a TI TLC5947 (SBVS114B), a 24-channel
    # 12-bit PWM sink: U14 the knob's 5, U18 the left stick's 8, U19 the right stick's 8. Each output
    # sinks 41 x VIREF / RIREF (equation 2, page 6): R74-R76 10k, 4.9 mA. The 3 drivers are 1 chain on
    # the ADC's SPI lines (the MCP3208 ignores them while ADC_CS is high, and the drivers' shift registers
    # are latched only by XLAT): SIN from ADC_MOSI, SCLK from ADC_SCK, SOUT to the next SIN. XLAT and
    # BLANK are 1 line, LED_LAT (GPIO15, v0.3's LED_DATA): a pulse latches the new data and restarts the
    # PWM count; R49 holds it high through reset, so the outputs stay off until the firmware has written
    # the latch (section 8.3, page 16: the latch holds random data at power-up).
    LED = "Rosetta:LED_Vishay_VLMRGB1500"
    tlc_in = {"1": "GND", "33": "GND", "32": "+3V3", "3": "ADC_SCK", "2": "LED_LAT", "30": "LED_LAT"}

    def tlc(ref, at, rot, sin, sout, iref, rref, cref, ring):
        nets = tlc_in | {"4": sin, "31": iref}
        if sout:
            nets["29"] = sout
        for k, prefix in enumerate(ring):
            for j, colour in enumerate("RGB"):
                nets[str(5 + 3 * k + j)] = f"{prefix}_{colour}"
        add(ref, "Driver_LED:TLC5947DAP", "TLC5947", FP_TLC, at, nets, rot, B)
        ((dx, dy), rr), ((cx, cy), cr) = TLC_PARTS[ref]
        r(rref, "10k", iref, "GND", (at[0] + dx, at[1] + dy), rr)
        dx, dy = cx, cy
        c(cref, "100n", "+3V3", (at[0] + dx, at[1] + dy), cr)

    def rgb(ref, at, rot, prefix):
        add(ref, "Device:LED_ARGB", "VLMRGB1500", LED, at,
            {"1": "VSYS", "2": f"{prefix}_R", "3": f"{prefix}_G", "4": f"{prefix}_B"}, rot)

    knob = [f"LK{k}" for k in range(len(MODES))]
    tlc("U14", KNOB_TLC, 0, "ADC_MOSI", "LED_SO1", "IREF_K", "R74", "C41", knob)
    for k, (deg, label) in enumerate(MODES):
        a = math.radians(deg)
        at = (round(KNOB[0] + RING_R * math.cos(a), 3), round(KNOB[1] - RING_R * math.sin(a), 3))
        rgb(f"D{k + 2}", at, 90 - deg, knob[k])
        d.text(label, *label_at(deg), "F.SilkS", 1.0, 0.15)

    # ---- the screen: a 0.91 in 128 x 32 OLED module on I2C0, over the ESP32, between the horns ----
    # v0.4: Midas's MDOB128032GV-WI in place of East Rising's ER-OLEDM0.91-1, whose data sheet its maker
    # refused to serve (HTTP 403): the same 4 pins in the same order on a 2.54 mm row 2.19 mm from the
    # module's side (Midas's drawing, page 4), so KiCad's ER footprint takes it; the Midas module is
    # 35.8 mm long with its pins 2 mm from its end, inside the ER outline but for 0.5 mm at that end.
    add("DS1", "Display_Graphic:ER_OLEDM0.91_1x-I2C", "MDOB128032GV-WI", "Display:ER_OLEDM0.91_1x-I2C", OLED_AT,
        {"1": "GND", "2": "+3V3", "3": "I2C0_SCL", "4": "I2C0_SDA"}, OLED_ROT)  # fmt: skip
    c("C54", "100n", "+3V3", (OLED_AT[0] - 3.0, OLED_AT[1] + 2.54), 90, layer=B)

    # ---- a ring of 8 RGB LEDs round each stick, each ring on its own driver ---------------------
    n = 0
    for side, (sx, sy), (uref, at, rot, sin, sout, iref, rref, cref) in (
        ("L", STICK_L, ("U18", LEFT_TLC, 0, "LED_SO1", "LED_SO2", "IREF_L", "R75", "C42")),
        ("R", STICK_R, ("U19", RIGHT_TLC, 90, "LED_SO2", None, "IREF_R", "R76", "C43")),
    ):  # fmt: skip
        ring = [f"L{side}{k}" for k in range(8)]
        tlc(uref, at, rot, sin, sout, iref, rref, cref, ring)
        for k in range(8):
            deg = STICK_RING_PHASE + 45 * k
            a = math.radians(deg)
            led_at = (round(sx + STICK_RING_R * math.cos(a), 3), round(sy - STICK_RING_R * math.sin(a), 3))
            rgb(f"D{7 + n}", led_at, 0, ring[k])
            n += 1

    # ---- the face's words -----------------------------------------------------------------------
    for label, x, y in (("LB", 114.0, 112.6), ("RB", 206.0, 112.6), ("LT", 101.5, 110.0), ("RT", 218.5, 110.0),
                        ("Y", fx, fy - 11.8), ("A", fx, fy + 11.8), ("X", fx - 12.0, fy), ("B", fx + 12.0, fy),
                        ("VIEW", 146.0, 125.6), ("MENU", 174.0, 125.6), ("HOME", 156.5, 165.3),
                        ("CAPTURE", 163.5, 165.3), ("ROSETTA v0.4", 160.0, 167.3)):  # fmt: skip
        d.text(label, x, y, "F.SilkS", 1.0, 0.15)

    # 3D bodies for the parts KiCad's 3D library has none for (models/make_models.py).
    d.model("SW1", "${KIPRJMOD}/models/nr01.wrl", replace=True)
    d.model("DS1", "${KIPRJMOD}/models/oled_091.wrl", replace=True)
    d.model("U12", "${KIPRJMOD}/models/son10_drc.wrl", replace=True)

    # Pulls the board does not hold itself, each with what holds it.
    d.defined_nets = {
        "CHG_STAT": "GPIO29's internal pull-up, set in firmware (the BQ25895's STAT is open-drain)",
        "CHG_INT": "GPIO26's internal pull-up, set in firmware (the BQ25895's INT is open-drain)",
        "TURBO_A": "GPIO6's internal pull-up, set in firmware",
        "TURBO_B": "GPIO7's internal pull-up, set in firmware",
        "BB_L1": "the TPS63000's switch node: its power stage drives it",
        "BB_L2": "the TPS63000's switch node: its power stage drives it",
        "PADDLE_L": "GPIO27's internal pull-up, set in firmware",
        "PADDLE_R": "GPIO28's internal pull-up, set in firmware",
        "IMU_INT": "the BMI160 drives INT1 push-pull",
        "SR_Q": "U8 drives Q7",
        "SR_MID": "U7 drives Q7",
        "LED_SO1": "U14 drives SOUT push-pull",
        "LED_SO2": "U18 drives SOUT push-pull",
        "SWCLK": "the RP2040's internal pull-up on SWCLK (datasheet 2.3.4)",
        "XIN": "the crystal Y1 and C19; the RP2040's oscillator drives the pair",
        "BOOT_R": "R19 (1k) to QSPI_SS, which R17 pulls up to +3V3",
    }
    for net in ("ADC_SCK", "ADC_MOSI"):
        d.defined_nets[net] = "R22 holds ADC_CS high in reset, and the MCP3208 ignores its clock and data then"
    for net in ("TAP2", "TAP3", "TAP4"):
        d.defined_nets[net] = "the ladder R40-R45 holds every tap between +3V3 and GND"
    for k, names in enumerate((left[:4], left[4:], right[:4], right[4:])):
        for name in names:
            d.defined_nets[f"BTN_{name}"] = f"R{56 + 4 * k + names.index(name)}, 10k to +3V3"
    for net in ("STICK_LX", "STICK_LY", "STICK_RX", "STICK_RY"):
        d.defined_nets[net] = "the stick's Hall sensor (or its pot's wiper between the rails) drives it"
    for net in ("TRIG_L", "TRIG_R"):
        d.defined_nets[net] = "the DRV5055 drives its output push-pull"
    for net in ("RUMBLE_L_A", "RUMBLE_L_B", "RUMBLE_R_A", "RUMBLE_R_B"):
        d.defined_nets[net] = "the DRV8833's inputs have internal pull-downs, and R23 holds nSLEEP low in reset"
    d.check_pulls = True
    for part in d.parts:
        part.hide_ref = True
    lay_out_schematic(d)
    return d
