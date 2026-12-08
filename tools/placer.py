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
    placer.place(d, rules)                          # in build(), after every d.add and before any d.track

A part added with `pcb_at` is FIXED: a connector, a cell or a hole where the mechanics put it. The placer
never moves it unless `rules.free(ref)` says it may. Every part added without `pcb_at` (or freed) is placed.
Areas no part may enter are the design's own: `d.keepout(polygon, parts=True, ...)` and `d.cutouts`.

What a placed board holds:

    courtyards  no 2 courtyards on 1 face nearer than `spacing` (the board's clearance, raised to the fab's
                least, unless the rules say another), and the `margin` the rules give either part; a part with
                a hole through the board takes both faces
    outline     every courtyard inside the outline (rounded corners too), every pad `min_copper_edge_
                clearance` inside it; an `edge` part's courtyard may pass its edge by `overhang`
    keep-outs   no courtyard in a parts keep-out on its face, nor in a cutout
    near        the gap from the named pin's pad to the part's nearest pad (one on the pin's net where it has
                one), copper to copper, at most `within`
    edge        the part's courtyard on that edge of the outline
    side, rot   the face and the angles the part may take (0, 90, 180, 270 unless the rules name fewer)

and, among the places that hold all of that, the placer looks for the shortest airwires: each net's
pads joined by their minimum spanning tree, the ratsnest KiCad draws, summed over the nets. A net the
design pours (`d.zone`) weighs a quarter: the pour joins its pads.

How: fixed parts first; then each free part in turn, the part most bound to what is placed first (a part
with a `near` rule whose partner is placed comes before every other), on a grid of `grid` mm round the
place its placed nets pull it to, at each angle it may take; every candidate that breaks a rule above is
refused, and of the rest the one with the least cost is taken. `passes` rounds then take each free part
up again and put it down where it costs least, and swap 2 free parts of 1 footprint where that costs less.
No randomness: every list is walked in a fixed order, so 1 input gives 1 board, byte for byte.

The verdict is honest: after placing, every rule is checked again on the Design's own geometry
(`courtyard_box`, `pad_box`), and each rule that does not hold is 1 line in `Placement.problems`, naming
the rule and the measure. `place` writes the report into `d.placement`; `workcenter design` prints each
line as `place:` and exits 1. A rule is never dropped: a part with no legal place is put where it breaks
the least, and the line says so. A rule that names a part or a pin the design does not have raises at once.

Standard library only.
"""

from __future__ import annotations

import math
import re
import time
from dataclasses import dataclass, field

import kicadgen
from kicadgen import _polygon_meets_box, fmt

ROTATIONS = (0.0, 90.0, 180.0, 270.0)
EDGES = ("left", "right", "top", "bottom")
POUR_WEIGHT = 0.25  # a poured net's airwire counts a quarter: the pour joins its pads
NEAR_PENALTY = 1000.0  # cost per mm a `near` rule is missed by: any place that meets it wins
REACH = 3.0  # mm searched past the nearest legal place: the cost can fall further out, not by much
EPS = 1e-6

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

    def weight(self, net: str, weight: float) -> None:
        """A net's airwire weight: 0 leaves it out of the cost, 2 pulls its pads twice as hard."""
        self.weights[net] = float(weight)


@dataclass
class Shape:
    """A part's courtyard and pads at 1 angle and face, relative to its centre."""

    court: Box
    pads: list[tuple[float, float, float, float, str, str]]  # dx, dy, half w, half h, pcb net, number
    through: bool  # a hole through the board: the part takes both faces
    copper: Box  # the box round every pad


@dataclass
class Placement:
    placed: dict[str, tuple[float, float, float, str]]  # ref -> x, y, angle, layer
    problems: list[str]
    airwire: float  # mm, every net's minimum spanning tree over its pads
    seconds: float

    def report(self) -> dict:
        return {
            "placed": len(self.placed),
            "problems": list(self.problems),
            "airwire_mm": round(self.airwire, 2),
            "seconds": round(self.seconds, 2),
        }


def _turn(fx: float, fy: float, rot: float, back: bool) -> tuple[float, float]:
    """A footprint point on the board relative to the part's centre, as Design.pad_boxes() turns it."""
    if back:
        fy = -fy
    c, s = {0.0: (1, 0), 90.0: (0, 1), 180.0: (-1, 0), 270.0: (0, -1)}[rot % 360]
    return fx * c + fy * s, -fx * s + fy * c


def _shape(d: kicadgen.Design, part: kicadgen.Part, rot: float, layer: str, open_nets: dict) -> Shape:
    fp = part.footprint
    back = layer == "B.Cu"
    pads = []
    xs: list[float] = []
    ys: list[float] = []
    through = False
    for pad in fp.pads:
        if not any(lay.endswith(".Cu") for lay in pad.layers):
            continue
        through |= pad.kind in ("thru_hole", "np_thru_hole")
        dx, dy = _turn(pad.x, pad.y, rot, back)
        w, h = (pad.h, pad.w) if round((pad.angle + rot) % 180) == 90 else (pad.w, pad.h)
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
    return Shape(court, pads, through, copper)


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

    def __init__(self, d: kicadgen.Design, rules: Rules, shapes: dict | None = None):
        self.d = d
        self.rules = rules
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
        self.keepouts = [
            (k["polygon"], k["layers"]) for k in d.keepouts if k.get("parts")
        ] + [  # a cutout is a keep-out on both faces
            ([(x1, y1), (x2, y1), (x2, y2), (x1, y2)], ("F.Cu", "B.Cu")) for x1, y1, x2, y2 in d.cutouts
        ]
        x1, y1, x2, y2 = d.outline
        self.outline = (x1, y1, x2, y2)
        tl, tr, br, bl = d._corner_radii()
        self.corners = [
            (r, left, top) for r, left, top in ((tl, 1, 1), (tr, 0, 1), (br, 0, 0), (bl, 1, 0)) if r > 0
        ]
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
            self._shapes[key] = _shape(self.d, self.parts[ref], rot, self.layer[ref], self.open_nets)
        return self._shapes[key]

    def legal(self, ref: str, x: float, y: float, rot: float) -> bool:
        s = self.shape(ref, rot)
        c = (x + s.court[0], y + s.court[1], x + s.court[2], y + s.court[3])
        layer = self.layer[ref]
        for other, (b, through, olayer) in self.boxes.items():
            if other == ref or not (olayer == layer or through or s.through):
                continue
            sp = self.spacing + self.margin[ref] + self.margin[other]
            if c[0] < b[2] + sp and b[0] < c[2] + sp and c[1] < b[3] + sp and b[1] < c[3] + sp:
                return False
        if not self._on_board(ref, c, s, x, y):
            return False
        for poly, layers in self.keepouts:
            if (layer in layers or s.through) and _polygon_meets_box(poly, c):
                return False
        return True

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
        for dx, dy, _, _, net, _ in s.pads:
            if net and self.weights.get(net, 0) > 0:
                self.pads_by_net.setdefault(net, {}).setdefault(ref, []).append((x + dx, y + dy))

    def take(self, ref: str) -> None:
        if ref not in self.at:
            return
        del self.at[ref]
        del self.boxes[ref]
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
            for k, px, py in pts:
                if first is not None and k > first + reach:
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

    def missed(self) -> list[tuple[str, float]]:
        """Each `near` rule's part and how far past its reach it stands, for the rules missed."""
        out = []
        for n in self.nears:
            if n.ref in self.at and n.to in self.at:
                gap = self.pad_gap(n.ref, *self.at[n.ref], n)
                if gap > n.within + 1e-3:
                    out.append((n.ref, gap - n.within))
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


def _attempt(d: kicadgen.Design, rules: Rules, first: list[str], shapes: dict) -> tuple[_Board, list[str]]:
    """1 placement from scratch: fixed parts, then each free part in turn (those of `first` before the
    rest of their rank), then the improvement passes. Returns the board and the parts with no legal place."""
    b = _Board(d, rules, shapes)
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
        if not moved:
            break
    return b, stuck


def place(d: kicadgen.Design, rules: Rules) -> Placement:
    """Place every free part of `d` by `rules`, write each part's place into the design, check every rule
    on the result, and keep the report in `d.placement`.

    Where a `near` rule is missed, the placement starts again with that rule's part placed before the
    others of its rank, up to `rules.retries` times; the attempt kept is the one that leaves the fewest
    parts without a place, then misses the fewest `near` rules, then has the least airwire."""
    t0 = time.monotonic()
    first: list[str] = []
    best = None
    shapes: dict = {}  # each part's shape at each angle, shared by the attempts
    for _ in range(rules.retries + 1):
        b, stuck = _attempt(d, rules, first, shapes)
        missed = b.missed()
        score = (len(stuck), len(missed), round(sum(m[1] for m in missed), 4), round(b.wire(), 4))
        if best is None or score < best[0]:
            best = (score, b, stuck)
        late = [ref for ref, _ in missed if ref not in first]
        if not late:
            break
        first = first + late
    _, b, stuck = best
    # A part with no legal place: at the point its nets pull it to, so the check names what it breaks.
    for ref in stuck:
        tx, ty = b.target(ref)
        b.put(ref, b.snap(tx), b.snap(ty), b.angles[ref][0])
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
    )
    d.placement = result.report()
    return result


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
    for i, p in enumerate(placed):
        for q in placed[i + 1 :]:
            if not (p.pcb_layer == q.pcb_layer or through[p.ref] or through[q.ref]):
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
    for n in b.nears:
        pin = d.pad_box(n.to, n.pin)
        own = d.pad_boxes(only=next(p for p in d.parts if p.ref == n.ref))
        same = [x for x in own if x.net and x.net == pin.net] or own
        g = min(_gap((pin.x1, pin.y1, pin.x2, pin.y2), (x.x1, x.y1, x.x2, x.y2)) for x in same)
        if g > n.within + 1e-3:
            out.append(f"near {n.ref} to {n.to} pin {n.pin} within {fmt(n.within)} mm: {fmt(round(g, 3))} mm")
    return out
