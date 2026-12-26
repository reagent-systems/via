#!/usr/bin/env python3
"""placer — parts placed on a kicadgen board by rules, not by typed coordinates.

A design file states what must hold and the placer finds where each part goes:

    import placer

    rules = placer.Rules()
    rules.edge("J1", "left")                       # its courtyard on the board's left edge
    rules.group("U1", "L1", "C1", "C2", "R1", "R2")  # the regulator and its parts sit together
    rules.near("C1", "U1", pin="1", within=1.0)    # C1's pad on U1 pin 1's net, 1.0 mm from that pad
    rules.decouple("U2", within=1.5)               # each capacitor across U2's supply, by a supply pin
    rules.side("U3", "B.Cu")
    rules.apart("AC_L", "AC_N", mm=0.8)            # these nets' pads 0.8 mm from every other net's
    placer.place(d, rules)                          # in build(), after every d.add and before any d.track

A part added with `pcb_at` is FIXED: a connector, a cell or a hole where the mechanics put it. The placer
never moves it unless `rules.free(ref)` says it may. Every part added without `pcb_at` (or freed) is placed.
Areas no part may enter are the design's own: `d.keepout(polygon, parts=True, ...)`, `d.cutouts` and the
room of each `d.mounting_hole()`, where the screw's metal lies.

What a placed board holds:

    courtyards  no 2 courtyards on 1 face nearer than `spacing` (the board's clearance, raised to the fab's
                least, unless the rules say another), and the `margin` the rules give either part; a part with
                a hole through the board takes the other face at each hole (a peg with no copper too),
                not under its body
    outline     every courtyard inside the outline, every pad `min_copper_edge_clearance` inside it: the
                rectangle with its rounded corners, or the polygon of a design that draws its own
                (`outline_polygon`, with `hole_polygons` where it has them); an `edge` part's courtyard may
                pass its edge by `overhang`
    keep-outs   no courtyard in a parts keep-out on its face, nor in a cutout
    clearance   2 parts' pads on 2 nets no nearer than the larger of the nets' class clearances, where a
                class asks more than the board, and than what `apart` says of a net
    near        the gap from the named pin's pad to the part's nearest pad (one on the pin's net where it has
                one), copper to copper, at most `within`
    edge        the part's courtyard on that edge of the outline
    side, rot   the face and the angles the part may take (0, 90, 180, 270 unless the rules name fewer)

and, among the places that hold all of that, the placer looks for the shortest airwires: each net's
pads joined by their minimum spanning tree, the ratsnest KiCad draws, summed over the nets. A net the
design pours (`d.zone`) weighs a quarter: the pour joins its pads.

Room for the router, beside `spacing` and `margin`: a row of 4 pads or more that no track passes between
(a QFN's, a TSSOP's) gets fan-out room in front of it, by its pitch and the count of its pins on nets
(`escape_depth`; `rules.escape(ref, mm)` for another depth, `escape_room` to read it). A pad of another
part that stands in that room in front of a pin of another net costs 20 mm of airwire for each mm it
reaches in, so a capacitor goes to the end of its `near` rule's reach, and beside the row, not across it.
A `near` rule outranks the room: where 1 is missed, its part may stand in the room, and where 1 is missed
still, every part may.

How: fixed parts first; then each free part in turn, the part most bound to what is placed first (a part
with a `near` rule whose partner is placed comes before every other), on a grid of `grid` mm round the
place its placed nets pull it to, at each angle it may take; every candidate that breaks a rule above is
refused, and of the rest the one with the least cost is taken. `passes` rounds then take each free part
up again and put it down where it costs least, swap 2 free parts of 1 footprint where that costs less,
and move a part with the parts its `near` rules hold, as 1 piece, where that saves 2 mm of airwire or more.
No randomness: every list is walked in a fixed order, so 1 input gives 1 board, byte for byte.

The cache: given a file (`place(d, rules, cache=path)`, or `CACHE`, which `workcenter design` sets to
`build/place-cache.json` beside the project or in --out), `place` hashes what the placer reads (each
board part's reference, footprint pads and courtyard, symbol pins, nets, face, and a fixed part's place
and angle; the Rules; the outline, its corners and own polygon, cutouts, parts keep-outs, pours, net
classes, power nets, the board's rules, track and via; and the source of placer.py and kicadgen.py)
and keeps each answer's places under that hash. A value, a field or a schematic place is no input.
On a hit the parts are put where the entry says and `check` runs on them as on every placement: the
places are read back, the verdict never is. The report says `cached`.

The verdict is honest: after placing, every rule is checked again on the Design's own geometry
(`courtyard_box`, `pad_box`), and each rule that does not hold is 1 line in `Placement.problems`, naming
the rule and the measure. `place` writes the report into `d.placement`; `workcenter design` prints each
line as `place:` and exits 1. A rule is never dropped: a part with no legal place is put where it breaks
the least, and the line says so. A rule that names a part or a pin the design does not have raises at once.

Standard library only.
"""

from __future__ import annotations

import dataclasses
import hashlib
import json
import math
import os
import re
import time
from dataclasses import dataclass, field
from pathlib import Path

import decisions
import kicadgen
from kicadgen import _polygon_meets_box, fmt

ROTATIONS = (0.0, 90.0, 180.0, 270.0)
EDGES = ("left", "right", "top", "bottom")
POUR_WEIGHT = 0.25  # a poured net's airwire counts a quarter: the pour joins its pads
NEAR_PENALTY = 1000.0  # cost per mm a `near` rule is missed by: any place that meets it wins
CELL = 4.0  # mm: the side of a square of the map of which parts stand where
REACH = 3.0  # mm searched past the nearest legal place: the cost can fall further out, not by much
ESCAPE_PENALTY = 20.0  # cost per mm a pad reaches into another net's pin's way out: under a `near` rule
CLUSTER_STEPS = (0.5, 1.0, 2.0, 4.0)  # mm a chip and its parts are tried at, in each of 8 directions
CLUSTER_MOVES = 40  # moves of 1 cluster in 1 round, at most
# The least a move of a chip with its parts must save, in mm of airwire. Moves that saved 0.5 to 1.6 mm
# on tests/boards/placed_boards.py's mcu left 1 connection open at 4 router settings of 4; none did without.
CLUSTER_GAIN = 2.0
ROW_PINS = 4  # a row of fewer pads has no fan-out room: an end pin leaves sideways
EPS = 1e-6
CACHE: Path | None = None  # the cache file place() reads and writes when it is given none; None: no cache
CACHE_ENTRIES = 8  # answers kept in 1 file, the newest last: a design toggled between 2 states hits both

Box = tuple[float, float, float, float]


def _natural(ref: str) -> tuple:
    """R2 before R10."""
    return tuple(int(t) if t.isdigit() else t for t in re.split(r"(\d+)", ref))


@dataclass
class Near:
    ref: str
    to: str
    pin: str
    within: float


@dataclass
class Rules:
    """What a placement must hold. Each method names parts by reference; `place` checks every name."""

    # mm between courtyards; None: the board's clearance, raised to the fab's least. Courtyards that touch
    # (KiCad's DRC allows it) left FreeRouting 1 to 8 connections open on 2 of Via's boards that routed
    # whole at 0.2 mm (tests/boards/placed_boards.py).
    spacing: float | None = None
    grid: float = 0.1  # mm: every free part's centre lands on a multiple of it
    passes: int = 3  # improvement rounds after the first placement
    retries: int = 4  # placements started again with a missed `near` rule's part first
    groups: list[tuple[str, ...]] = field(default_factory=list)
    nears: list[Near] = field(default_factory=list)
    decouples: list[tuple[str, float]] = field(default_factory=list)
    edges: dict[str, tuple[str, float]] = field(default_factory=dict)  # ref -> (edge, overhang)
    sides: dict[str, str] = field(default_factory=dict)
    angles: dict[str, tuple[float, ...]] = field(default_factory=dict)
    freed: list[str] = field(default_factory=list)
    weights: dict[str, float] = field(default_factory=dict)  # net -> airwire weight
    margins: dict[str, float] = field(default_factory=dict)  # ref -> mm kept clear round it besides `spacing`
    escapes: dict[str, float] = field(default_factory=dict)  # ref -> mm of fan-out room, in place of its own
    aparts: list[tuple[tuple[str, ...], float]] = field(default_factory=list)  # (nets, mm from other nets)
    # layout-lock: accepted copper no free part's pad of another net comes near (tools/layoutlock.py):
    # (pcb net, one end, other end, half the width, its layer or "" for every layer)
    copper: list[tuple] = field(default_factory=list)

    def group(self, *refs: str) -> None:
        """Parts that sit together: each is pulled to the others' centre as it is placed."""
        if len(refs) < 2:
            raise ValueError("a group needs at least 2 parts")
        self.groups.append(tuple(refs))

    def near(self, ref: str, to: str, pin: str, within: float = 1.0) -> None:
        """`ref`'s pad on the net of `to` pin `pin` (its nearest pad, where it has none on that net) at most
        `within` mm from that pin's pad, copper edge to copper edge."""
        self.nears.append(Near(ref, to, str(pin), float(within)))

    def decouple(self, ic: str, *caps: str, within: float = 2.0) -> None:
        """Decoupling capacitors by a supply pin of `ic`, each a `near` rule to a pin of its rail: the rail's
        pins in turn, by pin number, the capacitors in reference order. `caps` names them; with none named,
        every capacitor that joins a supply net of `ic` to another of its nets, and that no other rule
        names, is taken. A rail 2 parts share: name each part's own."""
        self.decouples.append((ic, tuple(caps), float(within)))

    def edge(self, ref: str, edge: str, overhang: float = 0.0) -> None:
        """`ref`'s courtyard on the `edge` (left, right, top, bottom) of the outline, passing it by
        `overhang` mm (a receptacle whose mouth stands over the edge)."""
        if edge not in EDGES:
            raise ValueError(f"edge {edge!r} for {ref}: one of {', '.join(EDGES)}")
        self.edges[ref] = (edge, float(overhang))

    def side(self, ref: str, layer: str) -> None:
        """`ref` on `layer`, F.Cu or B.Cu."""
        if layer not in ("F.Cu", "B.Cu"):
            raise ValueError(f"side {layer!r} for {ref}: F.Cu or B.Cu")
        self.sides[ref] = layer

    def rotations(self, ref: str, *angles: float) -> None:
        """The angles `ref` may take, each a multiple of 90 degrees."""
        bad = [a for a in angles if a % 90]
        if not angles or bad:
            raise ValueError(f"rotations for {ref}: multiples of 90 degrees, not {bad or 'none'}")
        self.angles[ref] = tuple(float(a % 360) for a in angles)

    def free(self, *refs: str) -> None:
        """Parts added with a `pcb_at` (a block places its own) that the placer may move all the same."""
        self.freed.extend(refs)

    def margin(self, ref: str, mm: float) -> None:
        """Room kept round `ref`'s courtyard besides `spacing`, for its tracks to leave it: a QFN's
        0.5 mm pins with capacitors 1.5 mm off and no margin left FreeRouting 3 connections of
        tests/boards/placed_boards.py's mcu open."""
        self.margins[ref] = float(mm)

    def apart(self, *nets: str, mm: float) -> None:
        """Pads on `nets` at least `mm` from every pad on a net outside the list, on 1 face: a spacing
        the board's own rule file holds and no net class says (mains to logic). 2 nets of the list keep
        their classes' clearance. A net class's own clearance is held without a rule."""
        if not nets or mm <= 0:
            raise ValueError("apart: 1 net or more, and a distance above 0")
        self.aparts.append((tuple(nets), float(mm)))

    def escape(self, ref: str, mm: float) -> None:
        """The fan-out room in front of each fine-pitch pin row of `ref`, in place of the depth its
        pitch and pin count give (`escape_depth`); 0 keeps none."""
        if mm < 0:
            raise ValueError(f"escape {ref}: {mm:g} mm is under 0")
        self.escapes[ref] = float(mm)

    def weight(self, net: str, weight: float) -> None:
        """A net's airwire weight: 0 leaves it out of the cost, 2 pulls its pads twice as hard."""
        self.weights[net] = float(weight)


@dataclass
class Shape:
    """A part's courtyard and pads at 1 angle and face, relative to its centre."""

    court: Box
    pads: list[tuple[float, float, float, float, str, str]]  # dx, dy, half w, half h, pcb net, number
    through: bool  # a hole through the board: the part takes the other face too, at each hole's pad
    copper: Box  # the box round every pad
    drilled: list[Box] = field(default_factory=list)  # each drilled pad's copper, or its hole
    # Each fine-pitch row's fan-out room, the side it is on, and its pins on nets: (from, to, net) along it.
    rooms: list[tuple[Box, str, list[tuple[float, float, str]]]] | None = None


@dataclass
class Placement:
    placed: dict[str, tuple[float, float, float, str]]  # ref -> x, y, angle, layer
    problems: list[str]
    airwire: float  # mm, every net's minimum spanning tree over its pads
    seconds: float
    cached: bool = False  # the places were read from the cache; the problems were checked again

    def report(self) -> dict:
        return {
            "placed": len(self.placed),
            "problems": list(self.problems),
            "airwire_mm": round(self.airwire, 2),
            "seconds": round(self.seconds, 2),
            "cached": self.cached,
        }


def _turn(fx: float, fy: float, rot: float, back: bool) -> tuple[float, float]:
    """A footprint point on the board relative to the part's centre, as Design.pad_boxes() turns it."""
    if back:
        fy = -fy
    right = {0.0: (1, 0), 90.0: (0, 1), 180.0: (-1, 0), 270.0: (0, -1)}
    # A fixed part may stand at any angle; a right angle is exact.
    c, s = right.get(rot % 360) or (math.cos(math.radians(rot)), math.sin(math.radians(rot)))
    return fx * c + fy * s, -fx * s + fy * c


def _extent(w: float, h: float, angle: float, rot: float) -> tuple[float, float]:
    """The sides of the box a pad of w x h at `angle` in its footprint takes with the part at `rot`: as
    Design.pad_boxes() takes them at a right angle, and the upright box round the pad at any other."""
    if rot % 90 == 0:
        return (h, w) if round((angle + rot) % 180) == 90 else (w, h)
    turned = math.radians(angle + rot)
    c, s = abs(math.cos(turned)), abs(math.sin(turned))
    return w * c + h * s, w * s + h * c


def _shape(d: kicadgen.Design, part: kicadgen.Part, rot: float, layer: str, open_nets: dict) -> Shape:
    fp = part.footprint
    back = layer == "B.Cu"
    pads = []
    xs: list[float] = []
    ys: list[float] = []
    through = False
    drilled: list[Box] = []
    for pad in fp.pads:
        copper = any(lay.endswith(".Cu") for lay in pad.layers)
        dx, dy = _turn(pad.x, pad.y, rot, back)
        w, h = _extent(pad.w, pad.h, pad.angle, rot)
        if pad.kind in ("thru_hole", "np_thru_hole"):
            # A hole goes through the board whatever its layers: a connector's peg is an NPTH with
            # `*.Mask` alone, no copper, and drills through the part on the other face all the same.
            through = True
            drilled.append(_hole_box(pad, dx, dy, w, h, copper))
        if not copper:
            continue
        net = part.nets.get(pad.number)
        name = d.pcb_net_name(net) if net else open_nets.get((part.ref, pad.number), "")
        pads.append((dx, dy, w / 2, h / 2, name, pad.number))
        xs += [dx - w / 2, dx + w / 2]
        ys += [dy - h / 2, dy + h / 2]
    if fp.courtyard:
        cx1, cy1, cx2, cy2 = fp.courtyard
        pts = [_turn(x, y, rot, back) for x, y in ((cx1, cy1), (cx2, cy1), (cx2, cy2), (cx1, cy2))]
        court = (
            min(p[0] for p in pts),
            min(p[1] for p in pts),
            max(p[0] for p in pts),
            max(p[1] for p in pts),
        )
    elif xs:  # no courtyard: the pads and IPC-7351's 0.25 mm round them
        court = (min(xs) - 0.25, min(ys) - 0.25, max(xs) + 0.25, max(ys) + 0.25)
    else:
        court = (-0.5, -0.5, 0.5, 0.5)
    copper = (min(xs), min(ys), max(xs), max(ys)) if xs else court
    return Shape(court, pads, through, copper, drilled)


def _hole_box(pad, dx: float, dy: float, w: float, h: float, copper: bool) -> Box:
    """A drilled pad's box relative to the part's centre: its copper, or its hole (its drill, else its
    size) when it has none."""
    if not copper and pad.drill > 0:
        w = h = pad.drill
    return (dx - w / 2, dy - h / 2, dx + w / 2, dy + h / 2)


def _holes(part: kicadgen.Part) -> list[tuple[str, Box]]:
    """Each drilled pad of a placed part on the board, copper or none: its name and its box."""
    px, py = part.pcb_at
    back = part.pcb_layer == "B.Cu"
    out = []
    for pad in part.footprint.pads:
        if pad.kind in ("thru_hole", "np_thru_hole"):
            dx, dy = _turn(pad.x, pad.y, part.pcb_rot, back)
            w, h = _extent(pad.w, pad.h, pad.angle, part.pcb_rot)
            box = _hole_box(pad, dx, dy, w, h, any(lay.endswith(".Cu") for lay in pad.layers))
            x, y = px + dx, py + dy
            label = (
                f"pad {pad.number}" if pad.number else f"the hole at ({fmt(round(x, 3))}, {fmt(round(y, 3))})"
            )
            out.append((label, (px + box[0], py + box[1], px + box[2], py + box[3])))
    return out


def escape_depth(pins: int, track: float, clearance: float, via: float) -> float:
    """The fan-out room, in mm, in front of a fine-pitch row with `pins` pins on nets. No track passes
    between 2 pads of such a row, so each pin leaves straight out, then turns or drops a via. The 2 end
    pins turn at once; a pin k from the nearer end passes k - 1 tracks before it can turn, and a via
    with its clearance stands past them. Never more than 2 rows of vias: every pin has its own there.
    A row with 1 pin on a net needs none."""
    if pins < 2:
        return 0.0
    lanes = (pins + 1) // 2 - 1
    return round(
        min(clearance + lanes * (track + clearance) + via + clearance, clearance + 2 * (via + clearance)), 4
    )


def _rooms(s: Shape, track: float, clearance: float, via: float, depth: float | None) -> list:
    """The fan-out room of each fine-pitch row of a shape, relative to the part's centre: a row is
    ROW_PINS pads or more on 1 side of the part's copper, a neighbour nearer than a track and 2
    clearances. The room spans the row's pins on nets and reaches `depth` mm out (None: escape_depth)."""
    out = []
    c = s.copper
    for side in EDGES:
        along = 1 if side in ("left", "right") else 0  # the axis the row runs on: 0 x, 1 y
        at = {"left": c[0], "right": c[2], "top": c[1], "bottom": c[3]}[side]
        sign = -1 if side in ("left", "top") else 1
        row = [p for p in s.pads if abs(p[1 - along] + sign * p[3 - along] - at) < 0.05]
        if len(row) < ROW_PINS:
            continue
        row.sort(key=lambda p: p[along])
        gaps = [
            b[along] - b[2 + along] - (a[along] + a[2 + along]) for a, b in zip(row, row[1:], strict=False)
        ]
        if min(gaps) >= track + 2 * clearance - EPS:
            continue
        on_net = [p for p in row if p[4] and not p[4].startswith("unconnected-")]
        reach = escape_depth(len(on_net), track, clearance, via) if depth is None else depth
        if reach <= 0 or not on_net:
            continue
        lo = min(p[along] - p[2 + along] for p in on_net)
        hi = max(p[along] + p[2 + along] for p in on_net)
        box = {
            "left": (at - reach, lo, at, hi),
            "right": (at, lo, at + reach, hi),
            "top": (lo, at - reach, hi, at),
            "bottom": (lo, at, hi, at + reach),
        }[side]
        out.append((box, side, [(p[along] - p[2 + along], p[along] + p[2 + along], p[4]) for p in on_net]))
    return out


def _in_the_way(room: Box, side: str, pins: list, at: float, pad: Box, net: str) -> list[tuple[str, float]]:
    """The pins whose way out of a fan-out room a pad stands in, each with the mm the pad reaches into
    the room from its open end: a pin of another net that the pad covers along the row. `at` is the
    part's place along the row, which `pins` are relative to."""
    if not (
        room[0] < pad[2] - EPS
        and pad[0] < room[2] - EPS
        and room[1] < pad[3] - EPS
        and pad[1] < room[3] - EPS
    ):
        return []
    if side == "left":
        deep = min(pad[2], room[2]) - room[0]
    elif side == "right":
        deep = room[2] - max(pad[0], room[0])
    elif side == "top":
        deep = min(pad[3], room[3]) - room[1]
    else:
        deep = room[3] - max(pad[1], room[1])
    lo, hi = (pad[1], pad[3]) if side in ("left", "right") else (pad[0], pad[2])
    return [(n, deep) for a, b, n in pins if n != net and lo < at + b - EPS and at + a < hi - EPS]


def escape_room(d: kicadgen.Design, ref: str, rules: Rules | None = None) -> list[Box]:
    """The fan-out room in front of each fine-pitch pin row of a placed part, on the board: the room
    the placer keeps other parts' pads out of (`escape_depth`; `rules.escape` for another depth)."""
    part = next(p for p in d.parts if p.ref == ref)
    s = _shape(d, part, part.pcb_rot % 360, part.pcb_layer, d.unconnected_nets())
    depth = rules.escapes.get(ref) if rules else None
    x, y = part.pcb_at
    return [
        (round(x + b[0], 4), round(y + b[1], 4), round(x + b[2], 4), round(y + b[3], 4))
        for b, _, _ in _rooms(s, d.track_width, d.clearance, d.via_size, depth)
    ]


def _bands(poly: list[tuple[float, float]]) -> dict[int, list[tuple[float, float, float, float]]]:
    """A polygon's sides as (x1, y1, x2, y2), each under every 1 mm band of y it passes: a box is held
    to the sides of its own bands, not to all of them."""
    out: dict[int, list[tuple[float, float, float, float]]] = {}
    for a, b in zip(poly, poly[1:] + poly[:1], strict=True):
        for band in range(math.floor(min(a[1], b[1])), math.floor(max(a[1], b[1])) + 1):
            out.setdefault(band, []).append((a[0], a[1], b[0], b[1]))
    return out


def _box_in(bands: dict[int, list[tuple[float, float, float, float]]], box: Box) -> bool:
    """Whether a box lies inside a polygon given by `_bands`: no side enters the box, and 1 of its
    corners is inside (even-odd). A side along the box's edge does not enter it."""
    bx1, by1, bx2, by2 = box[0] + EPS, box[1] + EPS, box[2] - EPS, box[3] - EPS
    inside = False
    first = math.floor(by1)
    for x1, y1, x2, y2 in bands.get(first, ()):
        if (y1 > by1) != (y2 > by1) and bx1 < x1 + (by1 - y1) * (x2 - x1) / (y2 - y1):
            inside = not inside
    if not inside:
        return False
    for band in range(first, math.floor(by2) + 1):
        for x1, y1, x2, y2 in bands.get(band, ()):
            if (
                (x1 < bx1 and x2 < bx1)
                or (x1 > bx2 and x2 > bx2)
                or (y1 < by1 and y2 < by1)
                or (y1 > by2 and y2 > by2)
            ):
                continue
            t0, t1 = 0.0, 1.0  # the part of the side inside the box (Liang-Barsky)
            dx, dy = x2 - x1, y2 - y1
            for p, q in ((-dx, x1 - bx1), (dx, bx2 - x1), (-dy, y1 - by1), (dy, by2 - y1)):
                if p == 0:
                    if q < 0:
                        t0, t1 = 1.0, 0.0
                        break
                elif p < 0:
                    t0 = max(t0, q / p)
                else:
                    t1 = min(t1, q / p)
            if t0 < t1:
                return False
    return True


def _gap_under(a: Box, b: Box, room: float) -> bool:
    """Whether 2 boxes stand nearer than `room` on both axes."""
    return a[0] < b[2] + room and b[0] < a[2] + room and a[1] < b[3] + room and b[1] < a[3] + room


def _gap(a: Box, b: Box) -> float:
    """The distance between 2 boxes, 0 where they meet."""
    dx = max(a[0] - b[2], b[0] - a[2], 0.0)
    dy = max(a[1] - b[3], b[1] - a[3], 0.0)
    return math.hypot(dx, dy)


def _mst(points: list[tuple[float, float]]) -> float:
    """The length of the minimum spanning tree of the points (Prim)."""
    if len(points) < 2:
        return 0.0
    best = [math.inf] * len(points)
    done = [False] * len(points)
    best[0] = 0.0
    total = 0.0
    for _ in range(len(points)):
        i = min((k for k in range(len(points)) if not done[k]), key=lambda k: best[k])
        done[i] = True
        total += best[i]
        xi, yi = points[i]
        for k in range(len(points)):
            if not done[k]:
                dist = math.hypot(points[k][0] - xi, points[k][1] - yi)
                if dist < best[k]:
                    best[k] = dist
    return total


def airwire(d: kicadgen.Design, weights: dict[str, float] | None = None) -> float:
    """The board's ratsnest length: each net's pads joined by their minimum spanning tree, summed, with
    each net's weight (1 where `weights` names none). Through-hole pads count once."""
    pts: dict[str, dict[tuple[str, str], tuple[float, float]]] = {}
    for b in d.pad_boxes():
        if b.net and not b.net.startswith("unconnected-"):
            pts.setdefault(b.net, {})[(b.ref, b.number)] = ((b.x1 + b.x2) / 2, (b.y1 + b.y2) / 2)
    return sum((weights or {}).get(net, 1.0) * _mst(list(p.values())) for net, p in sorted(pts.items()))


class _Board:
    """The placer's working state: each part's shapes, where each placed part stands, the rules' costs."""

    def __init__(
        self, d: kicadgen.Design, rules: Rules, shapes: dict | None = None, crowded: frozenset = frozenset()
    ):
        self.d = d
        self.rules = rules
        self.crowded = (
            crowded  # parts that may stand in a fan-out room: their `near` rule did not hold outside it
        )
        self.parts = {p.ref: p for p in d.parts if p.on_board and p.footprint}
        self._check_names()
        board = d.board_rules()
        self.spacing = (
            rules.spacing if rules.spacing is not None else max(d.clearance, board["min_clearance"])
        )
        self.edge_margin = board["min_copper_edge_clearance"]
        self.grid = rules.grid
        poured = {d.pcb_net_name(z["net"]) for z in d.zones}
        self.weights: dict[str, float] = {}
        for net in d.net_names():
            name = d.pcb_net_name(net)
            self.weights[name] = rules.weights.get(net, POUR_WEIGHT if name in poured else 1.0)
        self.free = sorted(
            (r for r, p in self.parts.items() if p.pcb_at is None or r in rules.freed), key=_natural
        )
        self.fixed = sorted((r for r in self.parts if r not in self.free), key=_natural)
        self.layer = {r: rules.sides.get(r, self.parts[r].pcb_layer) for r in self.parts}
        self.angles = {
            r: rules.angles.get(r, ROTATIONS if r in self.free else (self.parts[r].pcb_rot % 360,))
            for r in self.parts
        }
        self._shapes: dict[tuple[str, float, str], Shape] = {} if shapes is None else shapes
        self.open_nets = d.unconnected_nets()
        # Each net's own clearance where it is over the board's (its class's), and the nets a rule sets
        # apart from the rest: net -> (the rule's number, mm).
        self.clear = {}
        for spec in d.net_classes.values():
            if spec["clearance"] > d.clearance:
                self.clear.update({d.pcb_net_name(n): spec["clearance"] for n in spec["nets"]})
        known = set(d.net_names())
        unknown = sorted({n for nets, _ in rules.aparts for n in nets if n not in known})
        if unknown:
            raise ValueError(f"placer: apart names no net of the design: {', '.join(unknown)}")
        self.set_apart = {
            d.pcb_net_name(n): (k, mm) for k, (nets, mm) in enumerate(rules.aparts) for n in nets
        }
        self.reach = max([0.0, *self.clear.values(), *(mm for _, mm in rules.aparts)])
        self.wide = {
            r: any(
                (d.pcb_net_name(n) in self.clear or d.pcb_net_name(n) in self.set_apart)
                for n in p.nets.values()
            )
            for r, p in self.parts.items()
        }
        self.margin = {r: rules.margins.get(r, 0.0) for r in self.parts}
        self.nears = list(rules.nears) + self._decoupling()
        self.group_of: dict[str, list[tuple[str, ...]]] = {}
        for g in rules.groups:
            for r in g:
                self.group_of.setdefault(r, []).append(g)
        self.at: dict[str, tuple[float, float, float]] = {}  # ref -> x, y, angle
        self.first: list[str] = []  # parts placed before the others of their rank (place()'s retries)
        self.pads_by_net: dict[str, dict[str, list[tuple[float, float]]]] = {}  # net -> ref -> centres
        self.boxes: dict[str, tuple[Box, bool, str]] = {}  # ref -> courtyard, through, layer
        self.drilled: dict[str, list[Box]] = {}  # ref -> each drilled pad's copper, for a part with holes
        # Which parts stand where: a square of CELL mm -> the parts whose courtyard, grown by all that
        # can keep 2 parts apart, enters it. A dict for its order: no answer hangs on a set's.
        self.cells: dict[tuple[int, int], dict[str, None]] = {}
        self.grown = self.spacing + 2 * max([0.0, *rules.margins.values()]) + self.reach + 0.5
        self._fits: dict = shapes.setdefault("fits", {}) if shapes is not None else {}  # _on_board's answers
        self.copper: dict[str, list[tuple[Box, str]]] = {}  # ref -> each pad's copper and net
        self.rooms: dict[str, list] = {}  # ref -> its rows' fan-out rooms on the board, where it has any
        self.keepouts = [
            (k["polygon"], k["layers"]) for k in d.keepouts if k.get("parts")
        ] + [  # a cutout is a keep-out on both faces
            ([(x1, y1), (x2, y1), (x2, y2), (x1, y2)], ("F.Cu", "B.Cu")) for x1, y1, x2, y2 in d.cutouts
        ]
        # The room of each mounting hole: a pad there is copper under the screw's metal (tools/holes.py).
        self.metal = [
            (a["polygon"], a["layers"], (*map(min, zip(*a["polygon"])), *map(max, zip(*a["polygon"]))))  # noqa: B905
            for a in d.metal_areas()
            if {"F.Cu", "B.Cu"} & set(a["layers"])
        ]
        x1, y1, x2, y2 = d.outline
        self.outline = (x1, y1, x2, y2)
        tl, tr, br, bl = d._corner_radii()
        self.corners = [
            (r, left, top) for r, left, top in ((tl, 1, 1), (tr, 0, 1), (br, 0, 0), (bl, 1, 0)) if r > 0
        ]
        # An outline the design draws itself (a polygon, a circle, holes in it) is read as the design
        # gives it: its polygon, and the same shrunk by the edge clearance for the pads.
        own = type(d).outline_polygon is not kicadgen.Design.outline_polygon
        self.polygon = _bands(d.outline_polygon(0.0, 16)) if own else None
        self.copper_polygon = _bands(d.outline_polygon(self.edge_margin, 16)) if own else None
        self.holes = [list(h) for h in getattr(d, "hole_polygons", list)()] if own else []
        self._rings: list[list[tuple[int, int]]] = []

    # ---- names

    def _check_names(self) -> None:
        r = self.rules
        named = [ref for g in r.groups for ref in g] + [n.ref for n in r.nears] + [n.to for n in r.nears]
        named += (
            [ic for ic, _, _ in r.decouples]
            + [c for _, caps, _ in r.decouples for c in caps]
            + list(r.edges)
            + list(r.sides)
            + list(r.angles)
            + list(r.freed)
            + list(r.margins)
            + list(r.escapes)
        )
        unknown = sorted({ref for ref in named if ref not in self.parts}, key=_natural)
        if unknown:
            raise ValueError(f"placer: no part on the board named {', '.join(unknown)}")
        for n in r.nears:
            pads = {p.number for p in self.parts[n.to].footprint.pads}
            if n.pin not in pads:
                raise ValueError(f"placer: near {n.ref} to {n.to} pin {n.pin}: {n.to} has no pad {n.pin}")

    def _decoupling(self) -> list[Near]:
        out: list[Near] = []
        taken = {n.ref for n in self.rules.nears} | {c for _, caps, _ in self.rules.decouples for c in caps}
        for ic, named, within in self.rules.decouples:
            part = self.parts[ic]
            supply: dict[str, list[str]] = {}  # net -> the IC's supply pins on it
            for pin in part.symbol.pins:
                net = part.nets.get(pin.number)
                if net and not _is_ground(self.d, net) and pin.etype == "power_in":
                    supply.setdefault(net, []).append(pin.number)
            if not supply:  # a symbol that draws no pin as a supply: the design's power nets
                for number, net in part.nets.items():
                    if net in self.d.power_nets and not _is_ground(self.d, net):
                        supply.setdefault(net, []).append(number)
            on_ic = set(part.nets.values())
            caps: dict[str, list[str]] = {}
            for ref in sorted(named or self.parts, key=_natural):
                nets = sorted(set(self.parts[ref].nets.values()))
                rails = [n for n in nets if n in supply]
                if named:
                    if len(rails) != 1:
                        raise ValueError(f"placer: decouple {ic} {ref}: {ref} is on no supply net of {ic}")
                elif ref == ic or ref in taken or not ref.startswith("C") or len(nets) != 2:
                    continue
                elif len(rails) != 1 or not set(nets) <= on_ic:
                    continue
                caps.setdefault(rails[0], []).append(ref)
                taken.add(ref)
            if not caps:
                raise ValueError(f"placer: decouple {ic}: no capacitor joins a supply net of {ic} to another")
            for rail, refs in caps.items():
                pins = sorted(supply[rail], key=_natural)
                for k, ref in enumerate(refs):
                    out.append(Near(ref, ic, pins[k % len(pins)], within))
        return out

    # ---- geometry

    def shape(self, ref: str, rot: float) -> Shape:
        key = (ref, rot, self.layer[ref])
        if key not in self._shapes:
            s = _shape(self.d, self.parts[ref], rot, self.layer[ref], self.open_nets)
            d = self.d
            s.rooms = _rooms(s, d.track_width, d.clearance, d.via_size, self.rules.escapes.get(ref))
            self._shapes[key] = s
        return self._shapes[key]

    def _squares(self, box: Box, pad: float = 0.0) -> list[tuple[int, int]]:
        i1, j1 = int((box[0] - pad) // CELL), int((box[1] - pad) // CELL)
        i2, j2 = int((box[2] + pad) // CELL), int((box[3] + pad) // CELL)
        return [(i, j) for i in range(i1, i2 + 1) for j in range(j1, j2 + 1)]

    def around(self, c: Box) -> list[str]:
        """The placed parts that can stand within the spacing, a margin or a clearance of the box `c`."""
        squares = self._squares(c)
        if len(squares) == 1:
            return list(self.cells.get(squares[0], ()))
        seen: dict[str, None] = {}
        for sq in squares:
            seen.update(self.cells.get(sq, ()))
        return list(seen)

    def legal(self, ref: str, x: float, y: float, rot: float) -> bool:
        s = self.shape(ref, rot)
        c = (x + s.court[0], y + s.court[1], x + s.court[2], y + s.court[3])
        layer = self.layer[ref]
        key = (ref, x, y, rot, layer)
        fits = self._fits.get(key)
        if fits is None:
            fits = self._fits[key] = self._on_board(ref, c, s, x, y)
        if not fits:
            return False
        around = self.around(c)
        for other in around:
            b, through, olayer = self.boxes[other]
            if other == ref or not (olayer == layer or through or s.through):
                continue
            sp = self.spacing + self.margin[ref] + self.margin[other]
            if c[0] < b[2] + sp and b[0] < c[2] + sp and c[1] < b[3] + sp and b[1] < c[3] + sp:
                if olayer == layer:
                    return False
                # On 2 faces: only a drilled pad of the one under the other's courtyard.
                if any(_gap_under(c, h, sp) for h in self.drilled.get(other, ())):
                    return False
                if any(_gap_under((x + h[0], y + h[1], x + h[2], y + h[3]), b, sp) for h in s.drilled):
                    return False
        for poly, layers in self.keepouts:
            if (layer in layers or s.through) and _polygon_meets_box(poly, c):
                return False
        if self.rules.copper and self.on_copper(ref, x, y, s):
            return False
        for poly, layers, (bx1, by1, bx2, by2) in self.metal:
            if c[0] < bx2 and bx1 < c[2] and c[1] < by2 and by1 < c[3]:
                if (layer in layers or s.through) and _polygon_meets_box(poly, c):
                    return False
        return not self.reach or not self.too_near(ref, x, y, s, around)

    def on_copper(self, ref: str, x: float, y: float, s: Shape) -> tuple[str, str, float, float] | None:
        """layout-lock: the first pad of `ref` at (x, y) nearer accepted copper of another net than the 2
        nets' clearance: the pad's number, the copper's net, the gap and the clearance."""
        layer = self.layer[ref]
        for net, a, b, half, on in self.rules.copper:
            if on and on != layer and not s.through:
                continue
            for dx, dy, hw, hh, mine, number in s.pads:
                if mine == net:
                    continue
                need = max(self.d.clearance, self.clear.get(net, 0.0), self.clear.get(mine, 0.0))
                x1, y1, x2, y2 = x + dx - hw, y + dy - hh, x + dx + hw, y + dy + hh
                far = need + half
                if (
                    max(a[0], b[0]) + far < x1
                    or min(a[0], b[0]) - far > x2
                    or max(a[1], b[1]) + far < y1
                    or min(a[1], b[1]) - far > y2
                ):
                    continue
                gap = kicadgen._seg_polygon_dist(a, b, [(x1, y1), (x2, y1), (x2, y2), (x1, y2)]) - half
                if gap < need - 1e-6:
                    return number, net, max(gap, 0.0), need
        return None

    def net_gap(self, a: str, b: str) -> float:
        """The clearance 2 pads on nets `a` and `b` keep, 0 where the board's own covers it."""
        if a == b:
            return 0.0
        need = max(self.clear.get(a, 0.0), self.clear.get(b, 0.0))
        ga, gb = self.set_apart.get(a), self.set_apart.get(b)
        if ga and (not gb or gb[0] != ga[0]):
            need = max(need, ga[1])
        if gb and (not ga or ga[0] != gb[0]):
            need = max(need, gb[1])
        return need

    def too_near(
        self, ref: str, x: float, y: float, s: Shape, around: list[str]
    ) -> tuple[str, str, float, float] | None:
        """The first pad of `ref` at (x, y) nearer a placed part's pad than their nets' clearance: the
        2 nets, the gap and the clearance."""
        layer = self.layer[ref]
        m = self.reach
        cb = (x + s.copper[0] - m, y + s.copper[1] - m, x + s.copper[2] + m, y + s.copper[3] + m)
        mine = None
        for other in around:
            b, through, olayer = self.boxes[other]
            if other == ref or not (self.wide[ref] or self.wide[other]):
                continue
            if not (olayer == layer or through or s.through):
                continue
            if not (cb[0] < b[2] and b[0] < cb[2] and cb[1] < b[3] and b[1] < cb[3]):
                continue
            if mine is None:
                mine = self._pads(s, x, y)
            for pad, net in mine:
                for opad, onet in self.copper[other]:
                    need = self.net_gap(net, onet)
                    if need and _gap(pad, opad) < need - 1e-6:
                        return net, onet, _gap(pad, opad), need
        return None

    def _on_board(self, ref: str, c: Box, s: Shape, x: float, y: float) -> bool:
        x1, y1, x2, y2 = self.outline
        edge, over = self.rules.edges.get(ref, ("", 0.0))
        box = list(c)
        if edge == "left":
            box[0] = max(box[0], x1)
        elif edge == "right":
            box[2] = min(box[2], x2)
        elif edge == "top":
            box[1] = max(box[1], y1)
        elif edge == "bottom":
            box[3] = min(box[3], y2)
        bx1, by1, bx2, by2 = box
        if bx1 < x1 - EPS or by1 < y1 - EPS or bx2 > x2 + EPS or by2 > y2 + EPS:
            return False
        if self.polygon is not None:
            if not _box_in(self.polygon, (bx1, by1, bx2, by2)):
                return False
            if any(_polygon_meets_box(h, c) for h in self.holes):
                return False
            if over > 0:
                return True
            m = self.edge_margin
            pads = (x + s.copper[0], y + s.copper[1], x + s.copper[2], y + s.copper[3])
            return _box_in(self.copper_polygon, pads) and not any(
                _polygon_meets_box(h, (pads[0] - m, pads[1] - m, pads[2] + m, pads[3] + m))
                for h in self.holes
            )
        inside = self.inside
        if not all(inside(px, py) for px, py in ((bx1, by1), (bx2, by1), (bx2, by2), (bx1, by2))):
            return False
        if over > 0:
            return True  # a part over the edge: its pads there are the point of it
        # The box round the pads inside the edge less its margin: the outline is convex, so every pad is.
        m = self.edge_margin - EPS
        px1, py1, px2, py2 = x + s.copper[0], y + s.copper[1], x + s.copper[2], y + s.copper[3]
        return all(inside(px, py, m) for px, py in ((px1, py1), (px2, py1), (px2, py2), (px1, py2)))

    def inside(self, x: float, y: float, margin: float = 0.0) -> bool:
        """Design.inside_outline, with the corners' radii read once."""
        x1, y1, x2, y2 = self.outline
        if not (x1 + margin <= x <= x2 - margin and y1 + margin <= y <= y2 - margin):
            return False
        for r, left, top in self.corners:
            if r - margin <= 0:
                continue
            cx = x1 + r if left else x2 - r
            cy = y1 + r if top else y2 - r
            if (x < cx if left else x > cx) and (y < cy if top else y > cy):
                return math.hypot(x - cx, y - cy) <= r - margin
        return True

    def put(self, ref: str, x: float, y: float, rot: float) -> None:
        self.take(ref)
        s = self.shape(ref, rot)
        self.at[ref] = (x, y, rot)
        self.boxes[ref] = (
            (x + s.court[0], y + s.court[1], x + s.court[2], y + s.court[3]),
            s.through,
            self.layer[ref],
        )
        self.copper[ref] = self._pads(s, x, y)
        for sq in self._squares(self.boxes[ref][0], self.grown):
            self.cells.setdefault(sq, {})[ref] = None
        if s.drilled:
            self.drilled[ref] = [(x + h[0], y + h[1], x + h[2], y + h[3]) for h in s.drilled]
        if s.rooms:
            self.rooms[ref] = self._rooms_at(s, x, y)
        for dx, dy, _, _, net, _ in s.pads:
            if net and self.weights.get(net, 0) > 0:
                self.pads_by_net.setdefault(net, {}).setdefault(ref, []).append((x + dx, y + dy))

    def take(self, ref: str) -> None:
        if ref not in self.at:
            return
        del self.at[ref]
        for sq in self._squares(self.boxes[ref][0], self.grown):
            del self.cells[sq][ref]
        del self.boxes[ref]
        del self.copper[ref]
        self.rooms.pop(ref, None)
        self.drilled.pop(ref, None)
        for by_ref in self.pads_by_net.values():
            by_ref.pop(ref, None)

    # ---- cost

    def pad_gap(self, ref: str, x: float, y: float, rot: float, n: Near) -> float | None:
        """The gap of a `near` rule with `ref` at (x, y, rot), None while its partner is not placed."""
        other = n.to if n.ref == ref else n.ref
        if other not in self.at:
            return None
        if n.ref == ref:
            mine, theirs = (x, y, rot), self.at[n.to]
        else:
            mine, theirs = self.at[n.ref], (x, y, rot)
        pin = next(p for p in self.shape(n.to, theirs[2]).pads if p[5] == n.pin)
        pbox = (
            theirs[0] + pin[0] - pin[2],
            theirs[1] + pin[1] - pin[3],
            theirs[0] + pin[0] + pin[2],
            theirs[1] + pin[1] + pin[3],
        )
        ms = self.shape(n.ref, mine[2])
        same = [p for p in ms.pads if p[4] and p[4] == pin[4]] or ms.pads
        return min(
            _gap(
                pbox,
                (mine[0] + p[0] - p[2], mine[1] + p[1] - p[3], mine[0] + p[0] + p[2], mine[1] + p[1] + p[3]),
            )
            for p in same
        )

    def cost(self, ref: str, x: float, y: float, rot: float) -> float:
        s = self.shape(ref, rot)
        total = 0.0
        best: dict[str, float] = {}
        for dx, dy, _, _, net, _ in s.pads:
            w = self.weights.get(net, 0)
            if not net or w <= 0:
                continue
            px, py = x + dx, y + dy
            for other, pts in self.pads_by_net.get(net, {}).items():
                if other == ref:
                    continue
                for qx, qy in pts:
                    dist = math.hypot(px - qx, py - qy)
                    if dist < best.get(net, math.inf):
                        best[net] = dist
        for net, dist in best.items():
            total += self.weights[net] * dist
        for g in self.group_of.get(ref, []):
            mates = [self.at[r] for r in g if r != ref and r in self.at]
            if mates:
                gx = sum(m[0] for m in mates) / len(mates)
                gy = sum(m[1] for m in mates) / len(mates)
                total += math.hypot(x - gx, y - gy)
        for n in self.nears:
            if ref in (n.ref, n.to):
                gap = self.pad_gap(ref, x, y, rot, n)
                if gap is not None and gap > n.within:
                    total += NEAR_PENALTY * (gap - n.within)
                elif gap is None and n.to == ref and not self.room(n, x, y, rot):
                    total += NEAR_PENALTY
        return total + ESCAPE_PENALTY * self.crowding(ref, x, y, s)

    @staticmethod
    def _pads(s: Shape, x: float, y: float) -> list[tuple[Box, str]]:
        return [((x + p[0] - p[2], y + p[1] - p[3], x + p[0] + p[2], y + p[1] + p[3]), p[4]) for p in s.pads]

    @staticmethod
    def _rooms_at(s: Shape, x: float, y: float) -> list:
        return [
            ((x + b[0], y + b[1], x + b[2], y + b[3]), side, pins, y if side in ("left", "right") else x)
            for b, side, pins in s.rooms or ()
        ]

    def crowding(self, ref: str, x: float, y: float, s: Shape) -> float:
        """The mm that pads stand in pins' ways out with `ref` at (x, y): its pads in the fan-out rooms
        of the placed parts, and the placed parts' pads in its own, a pad counted once for each pin of
        another net it covers. A pad counts on its own face; a part with a hole through the board on both."""
        total = 0.0
        layer = self.layer[ref]
        mine = None
        cb = (x + s.copper[0], y + s.copper[1], x + s.copper[2], y + s.copper[3])
        for other, rooms in () if ref in self.crowded else self.rooms.items():
            if other == ref or not (self.layer[other] == layer or s.through):
                continue
            for room, side, pins, at in rooms:
                if not (room[0] < cb[2] and cb[0] < room[2] and room[1] < cb[3] and cb[1] < room[3]):
                    continue
                if mine is None:
                    mine = self._pads(s, x, y)
                total += sum(
                    deep for pad, net in mine for _, deep in _in_the_way(room, side, pins, at, pad, net)
                )
        for room, side, pins, at in self._rooms_at(s, x, y):
            for other, (_, through, olayer) in self.boxes.items():
                if other != ref and other not in self.crowded and (olayer == layer or through):
                    total += sum(
                        deep
                        for pad, net in self.copper[other]
                        for _, deep in _in_the_way(room, side, pins, at, pad, net)
                    )
        return total

    def room(self, n: Near, x: float, y: float, rot: float) -> bool:
        """Whether `n.ref`, not yet placed, could meet its rule with `n.to` at (x, y, rot): its courtyard
        against the side of `n.to`'s courtyard its pin is nearest, level with the pin, at an angle it may
        take, clear of what is placed. A look ahead, so a chip is not put where its pins have no room."""
        s = self.shape(n.to, rot)
        pin = next(p for p in s.pads if p[5] == n.pin)
        pbox = (x + pin[0] - pin[2], y + pin[1] - pin[3], x + pin[0] + pin[2], y + pin[1] + pin[3])
        c = s.court
        sides = sorted(
            (
                (pin[0] - c[0], "left"),
                (c[2] - pin[0], "right"),
                (pin[1] - c[1], "top"),
                (c[3] - pin[1], "bottom"),
            )
        )
        side = sides[0][1]
        sp = self.spacing + self.margin[n.to] + self.margin[n.ref]
        for a in self.angles[n.ref]:
            ds = self.shape(n.ref, a)
            if side == "left":
                cx, cy = x + c[0] - sp - ds.court[2] - EPS, y + pin[1] - (ds.court[1] + ds.court[3]) / 2
            elif side == "right":
                cx, cy = x + c[2] + sp - ds.court[0] + EPS, y + pin[1] - (ds.court[1] + ds.court[3]) / 2
            elif side == "top":
                cx, cy = x + pin[0] - (ds.court[0] + ds.court[2]) / 2, y + c[1] - sp - ds.court[3] - EPS
            else:
                cx, cy = x + pin[0] - (ds.court[0] + ds.court[2]) / 2, y + c[3] + sp - ds.court[1] + EPS
            same = [p for p in ds.pads if p[4] and p[4] == pin[4]] or ds.pads
            gap = min(
                _gap(pbox, (cx + p[0] - p[2], cy + p[1] - p[3], cx + p[0] + p[2], cy + p[1] + p[3]))
                for p in same
            )
            if gap <= n.within and self.legal(n.ref, cx, cy, a):
                return True
        return False

    # ---- search

    def target(self, ref: str) -> tuple[float, float]:
        """Where the part's placed nets, its `near` partners and its group pull it."""
        for n in self.nears:
            if n.ref == ref and n.to in self.at:
                tx, ty, trot = self.at[n.to]
                for p in self.shape(n.to, trot).pads:
                    if p[5] == n.pin:
                        return tx + p[0], ty + p[1]
        sx = sy = sw = 0.0
        part = self.parts[ref]
        for net in sorted({self.d.pcb_net_name(n) for n in part.nets.values()}):
            w = self.weights.get(net, 0)
            for other, pts in sorted(self.pads_by_net.get(net, {}).items()):
                if other == ref:
                    continue
                for qx, qy in pts:
                    sx, sy, sw = sx + w * qx, sy + w * qy, sw + w
        for g in self.group_of.get(ref, []):
            for r in g:
                if r != ref and r in self.at:
                    sx, sy, sw = sx + 2 * self.at[r][0], sy + 2 * self.at[r][1], sw + 2
        if sw > 0:
            return sx / sw, sy / sw
        x1, y1, x2, y2 = self.outline
        return (x1 + x2) / 2, (y1 + y2) / 2

    def snap(self, v: float) -> float:
        return round(round(v / self.grid) * self.grid, 4)

    def along_edge(
        self, ref: str, rot: float, step: float, span: float, centre: tuple[float, float]
    ) -> list[tuple[int, float, float]]:
        """Centres that put the courtyard on its edge, on the grid along it, nearest `centre` first."""
        edge, over = self.rules.edges[ref]
        s = self.shape(ref, rot)
        x1, y1, x2, y2 = self.outline
        steps = sorted(range(-int(span / step) - 1, int(span / step) + 2), key=lambda k: (abs(k), k))
        if edge in ("left", "right"):
            x = x1 - over - s.court[0] if edge == "left" else x2 + over - s.court[2]
            return [(abs(k), round(x, 4), round(self.snap(centre[1]) + k * step, 4)) for k in steps]
        y = y1 - over - s.court[1] if edge == "top" else y2 + over - s.court[3]
        return [(abs(k), round(self.snap(centre[0]) + k * step, 4), round(y, 4)) for k in steps]

    def candidates(self, step: float, radius: float, centre: tuple[float, float]):
        """Grid points round `centre`, ring by ring outward, nearest first in a ring, out to `radius` mm."""
        cx, cy = self.snap(centre[0]), self.snap(centre[1])
        n = int(math.ceil(radius / step))
        if len(self._rings) <= n:
            self._rings = [
                sorted(
                    ((i, j) for i in range(-k, k + 1) for j in range(-k, k + 1) if max(abs(i), abs(j)) == k),
                    key=lambda ij: (ij[0] * ij[0] + ij[1] * ij[1], ij),
                )  # fmt: skip
                for k in range(n + 1)
            ]
        for k in range(n + 1):
            for i, j in self._rings[k]:
                yield k, round(cx + i * step, 4), round(cy + j * step, 4)

    def best_place(self, ref: str, keep: bool = True) -> tuple[float, float, float, float] | None:
        """The least cost legal place: (cost, x, y, angle), or None where no place on the board is legal.
        `keep` puts the part's present place in the running."""
        tx, ty = self.target(ref)
        x1, y1, x2, y2 = self.outline
        span = max(x2 - x1, y2 - y1)
        coarse = max(self.grid, round(0.5 / self.grid) * self.grid)
        reach = int(math.ceil(REACH / coarse))  # rings searched past the first that holds a legal place
        best: tuple[float, float, float, float] | None = None
        if keep and ref in self.at:
            x, y, rot = self.at[ref]
            self.take(ref)
            if self.legal(ref, x, y, rot):
                best = (self.cost(ref, x, y, rot), x, y, rot)
        for rot in self.angles[ref]:
            if ref in self.rules.edges:
                pts = self.along_edge(ref, rot, coarse, span, (tx, ty))
            else:
                pts = self.candidates(coarse, span, (tx, ty))
            first = None
            # With a place in hand, an angle is searched no further than that place is from the target,
            # and the reach past it: a board with no room for the angle is not walked end to end.
            far = None
            if best is not None:
                far = int(math.ceil(max(abs(best[1] - tx), abs(best[2] - ty)) / coarse)) + reach + 1
            for k, px, py in pts:
                if (first is not None and k > first + reach) or (
                    first is None and far is not None and k > far
                ):
                    break
                if not self.legal(ref, px, py, rot):
                    continue
                if first is None:
                    first = k
                c = self.cost(ref, px, py, rot)
                if best is None or c < best[0] - EPS:
                    best = (c, px, py, rot)
        if best is None:
            return None
        # Refine round the best on the fine grid.
        _, bx, by, brot = best
        edge = self.rules.edges.get(ref, ("", 0.0))[0]
        n = int(round(coarse / self.grid))
        for i in range(-n, n + 1):
            for j in range(-n, n + 1):
                if (edge in ("left", "right") and i) or (edge in ("top", "bottom") and j):
                    continue
                px, py = round(bx + i * self.grid, 4), round(by + j * self.grid, 4)
                if (i or j) and self.legal(ref, px, py, brot):
                    c = self.cost(ref, px, py, brot)
                    if c < best[0] - EPS:
                        best = (c, px, py, brot)
        return best

    def missed(self) -> list[tuple[str, float, str]]:
        """Each `near` rule's part, how far past its reach it stands and the part it is to stand by, for
        the rules missed."""
        out = []
        for n in self.nears:
            if n.ref in self.at and n.to in self.at:
                gap = self.pad_gap(n.ref, *self.at[n.ref], n)
                if gap > n.within + 1e-3:
                    out.append((n.ref, gap - n.within, n.to))
        return out

    def wire(self) -> float:
        """The weighted airwire of what is placed."""
        return sum(
            self.weights[net] * _mst([pt for ref in sorted(by_ref) for pt in by_ref[ref]])
            for net, by_ref in sorted(self.pads_by_net.items())
        )

    def order(self) -> list[str]:
        """The free parts in the order they are first placed."""
        left = list(self.free)
        done = set(self.fixed)
        out: list[str] = []
        nets = {r: {self.d.pcb_net_name(n) for n in self.parts[r].nets.values()} for r in self.parts}
        while left:

            def bound(r: str) -> tuple:
                tied = any(n.ref == r and n.to in done for n in self.nears)
                # The tightest `near` rule first: a part that must stand within 1 mm of a pin takes its
                # place before one that may stand 3 mm off takes it.
                reach = min((n.within for n in self.nears if n.ref == r and n.to in done), default=math.inf)
                waits = any(n.ref == r and n.to not in done for n in self.nears)
                pull = sum(
                    self.weights.get(net, 0) for net in sorted(nets[r]) if any(net in nets[o] for o in done)
                )
                grouped = any(m in done for g in self.group_of.get(r, []) for m in g if m != r)
                return (
                    not tied,
                    waits,
                    r not in self.first,
                    reach,
                    r not in self.rules.edges,
                    -(pull + (2 if grouped else 0)),
                    -len(self.parts[r].footprint.pads),
                    _natural(r),
                )

            nxt = min(left, key=bound)
            left.remove(nxt)
            done.add(nxt)
            out.append(nxt)
        return out


def _is_ground(d: kicadgen.Design, net: str) -> bool:
    return "GND" in net.upper() or "GND" in d.power_nets.get(net, "").upper()


def _attempt(
    d: kicadgen.Design, rules: Rules, first: list[str], shapes: dict, crowded: frozenset = frozenset()
) -> tuple[_Board, list[str]]:
    """1 placement from scratch: fixed parts, then each free part in turn (those of `first` before the
    rest of their rank), then the improvement passes. Returns the board and the parts with no legal place."""
    b = _Board(d, rules, shapes, crowded)
    b.first = first
    for ref in b.fixed:
        part = b.parts[ref]
        if part.pcb_at is not None:
            b.put(ref, part.pcb_at[0], part.pcb_at[1], part.pcb_rot % 360)
    stuck: list[str] = []
    for ref in b.order():
        found = b.best_place(ref)
        if found is None:
            stuck.append(ref)
            continue
        b.put(ref, found[1], found[2], found[3])
    for _ in range(rules.passes):
        moved = False
        for ref in b.free:
            if ref in stuck:
                continue
            before = b.cost(ref, *b.at[ref])
            found = b.best_place(ref)
            b.put(ref, found[1], found[2], found[3])
            moved |= found[0] < before - EPS
        moved |= _swaps(b, stuck)
        for members in _clusters(b, stuck):
            for _ in range(CLUSTER_MOVES):
                if not _move_cluster(b, members):
                    break
                moved = True
        if not moved:
            break
    return b, stuck


def _clusters(b: _Board, stuck: list[str]) -> list[list[str]]:
    """Each free part that `near` rules hold free parts by, first, then those parts, and the parts held
    by them: what moves as 1 piece. A cluster with a part on an edge, or with none of a place, stays."""
    held: dict[str, list[str]] = {}
    for n in b.nears:
        if n.ref in b.free and n.to in b.free:
            held.setdefault(n.to, []).append(n.ref)
    out = []
    for chip in sorted(held, key=_natural):
        members = [chip]
        for m in members:  # grows as it is walked
            members += [r for r in sorted(held.get(m, ()), key=_natural) if r not in members]
        if not any(m in stuck or m in b.rules.edges for m in members):
            out.append(members)
    return out


def _move_cluster(b: _Board, members: list[str]) -> bool:
    """Move a chip and the parts held by it as 1 piece to where the piece costs least: CLUSTER_STEPS mm
    in each of 8 directions, at each quarter turn round the chip, where that saves CLUSTER_GAIN or more.
    No part of it moves against another, so every `near` rule inside it holds as before. True where a
    move was made."""
    was = {m: b.at[m] for m in members}
    before = sum(b.cost(m, *was[m]) for m in members)
    cx, cy, _ = was[members[0]]
    for m in members:
        b.take(m)
    best: tuple[float, dict] | None = None
    shifts = [(0.0, 0.0)] + [
        (i * step, j * step)
        for step in CLUSTER_STEPS
        for i, j in ((1, 0), (-1, 0), (0, 1), (0, -1), (1, 1), (1, -1), (-1, 1), (-1, -1))
    ]
    for quarter in range(4):
        spots = {}
        for m in members:
            ox, oy, rot = was[m][0] - cx, was[m][1] - cy, (was[m][2] + 90.0 * quarter) % 360
            for _ in range(quarter):
                ox, oy = oy, -ox
            if rot in b.angles[m]:
                spots[m] = (ox, oy, rot)
        if len(spots) < len(members):
            continue
        for dx, dy in shifts if quarter else shifts[1:]:
            at = {
                m: (round(cx + dx + ox, 4), round(cy + dy + oy, 4), rot) for m, (ox, oy, rot) in spots.items()
            }
            if not all(b.legal(m, *at[m]) for m in members):
                continue
            for m in members:
                b.put(m, *at[m])
            cost = sum(b.cost(m, *at[m]) for m in members)
            for m in members:
                b.take(m)
            if cost < (best[0] if best else before - CLUSTER_GAIN) - EPS:
                best = (cost, at)
    for m in members:
        b.put(m, *(best[1][m] if best else was[m]))
    return best is not None


def _source(name: str) -> str:
    return hashlib.sha256(Path(__file__).with_name(name).read_bytes()).hexdigest()


def placement_key(d: kicadgen.Design, rules: Rules) -> str:
    """The hash of everything `place` reads: 2 designs with 1 key are placed alike, byte for byte."""
    parts = []
    for p in d.parts:
        if not (p.on_board and p.footprint):
            continue
        fixed = p.pcb_at is not None and p.ref not in rules.freed
        parts.append(
            {
                "ref": p.ref,
                "footprint": p.footprint.lib_id,
                "pads": [dataclasses.astuple(pad) for pad in p.footprint.pads],
                "courtyard": p.footprint.courtyard,
                "pins": [(pin.number, pin.name, pin.etype) for pin in p.symbol.pins],
                "nets": sorted(p.nets.items()),
                "layer": p.pcb_layer,
                "at": (p.pcb_at, p.pcb_rot % 360) if fixed else None,
            }
        )
    own = type(d).outline_polygon is not kicadgen.Design.outline_polygon
    board = d.board_rules()
    shape = None
    if own:
        shape = (
            d.outline_polygon(0.0, 16),
            d.outline_polygon(board["min_copper_edge_clearance"], 16),
            [list(h) for h in getattr(d, "hole_polygons", list)()],
        )
    design = {
        "parts": parts,
        "outline": d.outline,
        "corners": d._corner_radii(),
        "shape": shape,
        "cutouts": d.cutouts,
        "keepouts": [(k["polygon"], k["layers"]) for k in d.keepouts if k.get("parts")],
        "metal": [(a["polygon"], a["layers"]) for a in d.metal_areas()],
        "pours": sorted({d.pcb_net_name(z["net"]) for z in d.zones}),
        "classes": {k: (v["clearance"], sorted(v["nets"])) for k, v in sorted(d.net_classes.items())},
        "power": sorted(d.power_nets.items()),
        "nets": d.net_names(),
        "board": board,
        "clearance": d.clearance,
        "track": d.track_width,
        "via": d.via_size,
        "rules": dataclasses.asdict(rules),
        "source": (_source("placer.py"), _source("kicadgen.py")),
    }
    text = json.dumps(design, sort_keys=True, default=repr, separators=(",", ":"))
    return hashlib.sha256(text.encode()).hexdigest()


def _read_cache(path: Path) -> dict:
    try:
        entries = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):  # none yet, or a file cut short: placed again and written whole
        return {}
    return entries if isinstance(entries, dict) else {}


def _write_cache(path: Path, key: str, b: _Board, stuck: list[str]) -> None:
    entries = _read_cache(path)
    entries.pop(key, None)
    entries[key] = {
        "placed": {r: [*b.at[r], b.layer[r]] for r in b.free},
        "stuck": list(stuck),
    }
    keep = dict(list(entries.items())[-CACHE_ENTRIES:])
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(f"{path.name}.{os.getpid()}.tmp")
    tmp.write_text(json.dumps(keep, indent=1) + "\n", encoding="utf-8")
    os.replace(tmp, path)  # a reader never sees half a file


def _from_cache(d: kicadgen.Design, rules: Rules, entry: dict) -> tuple[_Board, list[str]] | None:
    """The board of a cache entry: fixed parts where the design puts them, free ones where the entry
    does. None for an entry that does not name every free part, or names one in a shape other than
    [x, y, rotation, layer], which is placed again."""
    b = _Board(d, rules)
    placed, stuck = entry.get("placed"), entry.get("stuck", [])
    if not isinstance(placed, dict) or sorted(placed) != sorted(b.free):
        return None
    for ref in b.free:  # a hand-edited or foreign entry of the wrong shape is a miss, not the design's fault
        place = placed[ref]
        if (
            not isinstance(place, list)
            or len(place) != 4
            or not all(isinstance(v, (int, float)) and not isinstance(v, bool) for v in place[:3])
            or place[3] not in ("F.Cu", "B.Cu")
        ):
            return None
    for ref in b.fixed:
        part = b.parts[ref]
        if part.pcb_at is not None:
            b.put(ref, part.pcb_at[0], part.pcb_at[1], part.pcb_rot % 360)
    for ref in b.free:
        x, y, rot, layer = placed[ref]
        b.layer[ref] = layer
        b.put(ref, float(x), float(y), float(rot))
    return b, [r for r in stuck if r in b.free]


def place(d: kicadgen.Design, rules: Rules, cache: Path | None = None) -> Placement:
    """Place every free part of `d` by `rules`, write each part's place into the design, check every rule
    on the result, and keep the report in `d.placement`.

    Where a `near` rule is missed, the placement starts again with that rule's part placed before the
    others of its rank, up to `rules.retries` times. A rule still missed after that outranks the fan-out
    room of the part it names: the placement starts again with the missed rules' parts free to stand in
    a room, and where a rule is missed still, with every part free to. The attempt kept is the one that
    leaves the fewest parts without a place, then misses the fewest `near` rules, then lets the fewest
    parts into a room, then has the least airwire.

    With a cache file (`cache`, else `CACHE`), places found for the same inputs before are read back
    from it instead (`placement_key`), and every rule is checked on them all the same."""
    t0 = time.monotonic()
    if kicadgen.LOCKS is not None:  # layout-lock: accepted places are fixed, and an input of the key
        rules = kicadgen.LOCKS.before_place(d, rules)
    path = Path(cache) if cache is not None else CACHE
    key = placement_key(d, rules) if path is not None else ""
    hit = None
    if path is not None:
        entry = _read_cache(path).get(key)
        hit = _from_cache(d, rules, entry) if isinstance(entry, dict) else None
    if hit is not None:
        b, stuck = hit
    else:
        b, stuck = _search(d, rules)
        if path is not None:
            _write_cache(path, key, b, stuck)
    for ref in b.free:
        x, y, rot = b.at[ref]
        part = b.parts[ref]
        part.pcb_at, part.pcb_rot, part.pcb_layer = (x, y), rot, b.layer[ref]
    problems = [
        f"{ref}: no legal place on the board for its courtyard; put where its nets pull it, breaking a rule"
        for ref in stuck
    ]
    problems += check(d, rules, b)
    result = Placement(
        {r: (*b.at[r][:2], b.at[r][2], b.layer[r]) for r in sorted(b.at, key=_natural)},
        problems,
        airwire(d),
        time.monotonic() - t0,
        hit is not None,
    )
    d.placement = result.report()
    decisions.placed(rules, b)  # last: it reads the costs off `b`, which nothing reads after
    return result


def _search(d: kicadgen.Design, rules: Rules) -> tuple[_Board, list[str]]:
    """The placement itself: the attempts, the repair, and each part with no legal place put down."""
    best = None
    shapes: dict = {}  # each part's shape at each angle, shared by the attempts
    crowded: frozenset = frozenset()
    seen: list[str] = []
    while True:
        first: list[str] = []
        for _ in range(rules.retries + 1):
            b, stuck = _attempt(d, rules, first, shapes, crowded)
            missed = b.missed()
            miss = round(sum(m[1] for m in missed), 4)
            score = (len(stuck), len(missed), miss, len(crowded), round(b.wire(), 4))
            if best is None or score < best[0]:
                best = (score, b, stuck)
            late = [m[0] for m in missed if m[0] not in first]
            if not late:
                break
            first = first + late
        # Only a rule that names a part with a fan-out room.
        everyone = frozenset(b.free)
        tight = {m[0] for m in best[1].missed() if m[2] in b.rooms}
        same = crowded and seen == [m[0] for m in b.missed()]  # the rooms are not what the rules miss by
        if not (tight or best[2]) or not b.rooms or crowded == everyone or same:
            break
        seen = [m[0] for m in best[1].missed()]
        crowded = crowded | tight if tight - crowded and not crowded else everyone
    _, b, stuck = best
    _repair(b, stuck)
    # A part with no legal place: at the point its nets pull it to, so the check names what it breaks.
    for ref in stuck:
        tx, ty = b.target(ref)
        b.put(ref, b.snap(tx), b.snap(ty), b.angles[ref][0])
    return b, stuck


def _repair(b: _Board, stuck: list[str]) -> None:
    """The last pass over each `near` rule still missed: best_place searches the fine grid only round
    the best point of its 0.5 mm grid, and a place within reach can lie between. Each missed part is
    tried on the fine grid in a window of its reach and its own size round its partner's pin, at each
    angle it may take; the least cost place that holds every `near` rule of the part is kept, and only
    where the rules missed on the board are then fewer."""
    for ref, _, to in b.missed():
        if ref not in b.free or ref in stuck or ref in b.rules.edges or ref not in b.at:
            continue
        before = len(b.missed())
        mine = [n for n in b.nears if ref in (n.ref, n.to)]
        n = next(n for n in mine if n.ref == ref and n.to == to)
        tx, ty, trot = b.at[to]
        pin = next(p for p in b.shape(to, trot).pads if p[5] == n.pin)
        px, py = b.snap(tx + pin[0]), b.snap(ty + pin[1])
        was = b.at[ref]
        b.take(ref)
        found = None
        for rot in b.angles[ref]:
            sh = b.shape(ref, rot)
            span = n.within + max(sh.court[2] - sh.court[0], sh.court[3] - sh.court[1])
            steps = int(math.ceil(span / b.grid))
            for i in range(-steps, steps + 1):
                for j in range(-steps, steps + 1):
                    x, y = round(px + i * b.grid, 4), round(py + j * b.grid, 4)
                    if not b.legal(ref, x, y, rot):
                        continue
                    gaps = [(m, b.pad_gap(ref, x, y, rot, m)) for m in mine]
                    if any(g is not None and g > m.within + 1e-3 for m, g in gaps):
                        continue
                    c = b.cost(ref, x, y, rot)
                    if found is None or c < found[0] - EPS:
                        found = (c, x, y, rot)
        if found is None:
            b.put(ref, *was)
            continue
        b.put(ref, *found[1:])
        if len(b.missed()) >= before:
            b.put(ref, *was)


def _swaps(b: _Board, stuck: list[str]) -> bool:
    """Swap 2 free parts of 1 footprint and face where the 2 together cost less."""
    swapped = False
    refs = [r for r in b.free if r not in stuck and b.rules.edges.get(r) is None]
    for i, r1 in enumerate(refs):
        for r2 in refs[i + 1 :]:
            p1, p2 = b.parts[r1], b.parts[r2]
            if p1.footprint.lib_id != p2.footprint.lib_id or b.layer[r1] != b.layer[r2]:
                continue
            a1, a2 = b.at[r1], b.at[r2]
            if a2[2] not in b.angles[r1] or a1[2] not in b.angles[r2]:
                continue
            before = b.cost(r1, *a1) + b.cost(r2, *a2)
            b.take(r1)
            b.take(r2)
            ok = b.legal(r1, *a2)
            if ok:
                b.put(r1, *a2)
                ok = b.legal(r2, *a1)
                if ok:
                    b.put(r2, *a1)
                    if b.cost(r1, *a2) + b.cost(r2, *a1) < before - EPS:
                        swapped = True
                        continue
                b.take(r1)
            b.put(r1, *a1)
            b.put(r2, *a2)
    return swapped


def check(d: kicadgen.Design, rules: Rules, b: _Board | None = None) -> list[str]:
    """Every rule held to the placed design, on the Design's own geometry: 1 line for each that fails."""
    b = b or _Board(d, rules)
    out: list[str] = []
    placed = [p for p in d.parts if p.on_board and p.footprint and p.pcb_at]
    boxes = {p.ref: d.courtyard_box(p) or b.boxes.get(p.ref, (None,))[0] for p in placed}
    through = {
        p.ref: any(pad.kind in ("thru_hole", "np_thru_hole") for pad in p.footprint.pads) for p in placed
    }
    drilled = {p.ref: _holes(p) for p in placed if through[p.ref]}
    for i, p in enumerate(placed):
        for q in placed[i + 1 :]:
            if not (p.pcb_layer == q.pcb_layer or through[p.ref] or through[q.ref]):
                continue
            if p.pcb_layer != q.pcb_layer:
                # On 2 faces: a drilled pad of the one under the other's courtyard.
                need = b.spacing + b.margin.get(p.ref, 0.0) + b.margin.get(q.ref, 0.0)
                fixed = " (both fixed)" if p.ref in b.fixed and q.ref in b.fixed else ""
                for holed, other in ((p, q), (q, p)):
                    for label, h in drilled.get(holed.ref, ()):
                        g = _gap(h, boxes[other.ref])
                        if g < need - 1e-3:
                            out.append(
                                f"holes: {holed.ref} {label} comes through the board "
                                f"{fmt(round(g, 3))} mm from {other.ref}'s courtyard, under the spacing "
                                f"{fmt(round(need, 3))} mm{fixed}"
                            )
                            break
                continue
            g = _gap(boxes[p.ref], boxes[q.ref])
            overlap = all(
                (boxes[p.ref][k] < boxes[q.ref][k + 2] and boxes[q.ref][k] < boxes[p.ref][k + 2])
                for k in (0, 1)
            )
            need = b.spacing + b.margin.get(p.ref, 0.0) + b.margin.get(q.ref, 0.0)
            if overlap or g < need - 1e-3:
                what = (
                    "overlap"
                    if overlap
                    else f"are {fmt(round(g, 3))} mm apart, under the spacing {fmt(round(need, 3))} mm"
                )
                fixed = " (both fixed)" if p.ref in b.fixed and q.ref in b.fixed else ""
                out.append(f"courtyards: {p.ref} and {q.ref} {what}{fixed}")
    x1, y1, x2, y2 = d.outline
    for p in placed:
        c = boxes[p.ref]
        edge, over = rules.edges.get(p.ref, ("", 0.0))
        box = list(c)
        if edge == "left":
            box[0] = max(box[0], x1)
        elif edge == "right":
            box[2] = min(box[2], x2)
        elif edge == "top":
            box[1] = max(box[1], y1)
        elif edge == "bottom":
            box[3] = min(box[3], y2)
        corners = ((box[0], box[1]), (box[2], box[1]), (box[2], box[3]), (box[0], box[3]))
        if not all(d.inside_outline(x, y, -1e-3) for x, y in corners):
            out.append(f"outline: {p.ref}'s courtyard ({fmt(round(c[0], 3))}..{fmt(round(c[2], 3))}, "
                       f"{fmt(round(c[1], 3))}..{fmt(round(c[3], 3))}) leaves the board")  # fmt: skip
        elif over <= 0:
            m = b.edge_margin
            for pb in d.pad_boxes(only=p):
                pc = ((pb.x1, pb.y1), (pb.x2, pb.y1), (pb.x2, pb.y2), (pb.x1, pb.y2))
                if not all(d.inside_outline(x, y, m - 1e-3) for x, y in pc):
                    out.append(f"outline: {p.ref} pad {pb.number} is under {fmt(m)} mm from the board's edge")
                    break
        for poly, layers in b.keepouts:
            if (p.pcb_layer in layers or through[p.ref]) and _polygon_meets_box(poly, c):
                out.append(f"keep-out: {p.ref}'s courtyard enters a parts keep-out")
        if edge:
            at = {
                "left": c[0] - (x1 - over),
                "right": (x2 + over) - c[2],
                "top": c[1] - (y1 - over),
                "bottom": (y2 + over) - c[3],
            }[edge]
            if abs(at) > b.grid + 1e-3:
                out.append(f"edge {p.ref} {edge}: its courtyard stands {fmt(round(at, 3))} mm from the edge")
        side = rules.sides.get(p.ref)
        if side and p.pcb_layer != side:
            out.append(f"side {p.ref} {side}: it is on {p.pcb_layer}")
        if p.ref in rules.angles and p.pcb_rot % 360 not in rules.angles[p.ref]:
            out.append(f"rotations {p.ref}: it stands at {fmt(p.pcb_rot)} degrees")
    if b.reach:
        pads = [x for x in d.pad_boxes() if x.ref in b.wide]
        for i, p in enumerate(pads):
            for q in pads[i + 1 :]:
                if p.ref == q.ref or p.layer != q.layer or not (b.wide[p.ref] or b.wide[q.ref]):
                    continue
                need = b.net_gap(p.net, q.net)
                g = _gap((p.x1, p.y1, p.x2, p.y2), (q.x1, q.y1, q.x2, q.y2)) if need else 0.0
                if need and g < need - 1e-3:
                    wide = p.net if b.net_gap(p.net, "") >= need else q.net
                    fixed = " (both fixed)" if p.ref in b.fixed and q.ref in b.fixed else ""
                    pn, qn, wn = (n.removeprefix("/") for n in (p.net, q.net, wide))
                    line = (
                        f"clearance: {p.ref} pad {p.number} ({pn}) and {q.ref} pad {q.number} ({qn}) are "
                        f"{fmt(round(g, 3))} mm apart, under the {fmt(need)} mm of {wn}{fixed}"
                    )
                    if line not in out:  # a pad through the board is 1 pad on each layer
                        out.append(line)
    for ref in b.free if rules.copper else ():  # layout-lock
        part = b.parts[ref]
        if part.pcb_at is None:
            continue
        b.layer[ref] = part.pcb_layer
        hit = b.on_copper(ref, *part.pcb_at, b.shape(ref, part.pcb_rot % 360))
        if hit:
            out.append(
                f"copper: {ref} pad {hit[0]} is {fmt(round(hit[2], 3))} mm from the accepted copper of "
                f"{hit[1].removeprefix('/')}, under {fmt(hit[3])} mm"
            )
    for n in b.nears:
        pin = d.pad_box(n.to, n.pin)
        own = d.pad_boxes(only=next(p for p in d.parts if p.ref == n.ref))
        same = [x for x in own if x.net and x.net == pin.net] or own
        g = min(_gap((pin.x1, pin.y1, pin.x2, pin.y2), (x.x1, x.y1, x.x2, x.y2)) for x in same)
        if g > n.within + 1e-3:
            out.append(f"near {n.ref} to {n.to} pin {n.pin} within {fmt(n.within)} mm: {fmt(round(g, 3))} mm")
    return out
