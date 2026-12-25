#!/usr/bin/env python3
"""solderability — whether each pad of a board can be soldered, read from the board file itself.

`judge` holds the copper, the solder mask, the paste openings and the holes the board file draws, whatever
its settings and its names say, to 6 rules. Each number is in rules/solderability.json with its document
and its place there; a rule with no number holds a property.

    relief     a part's plated through-hole pad joined solid to a filled zone of its net, on any layer: the
               plane takes the iron's or the wave's heat. Held for each such pad but a mounting hole's, a
               press-fit pin's and a via under a package. A pin whose current in ratings.json is more than
               4 spokes of its relief carry may be solid.
    tombstone  a chip part (2 pads, a body no longer than a 1206's) with 1 pad joined solid to a filled zone
               and the other not: 1 end melts first and the part stands up. The same current excuses it.
    web        less solder mask between the openings of 2 nets than the board's fab leaves (its colour and
               copper read from the stackup), or none
    paste      a surface-mount pad of a part that gets paste on its other pads and none itself; an exposed
               pad printed over all of its area
    via        an open via's hole in the mask opening of a pad that gets paste: the solder drains into it.
               A blind via does not drain. In an exposed pad a hole up to the maker's own size may stay open.
               A via is filled where the board file says `filling yes` and `capping yes`, where the fab
               fills it on every board of that many layers, or where solder.json states it; a fab that makes
               no filled via, or none of that size, fails it all the same.
    judged     what could not be judged, with the reason: --strict fails on it

A pad is solid where the zone's copper runs along its edge for longer than a spoke is wide. The edge is
walked GAP_MM out, the least spacing a fab in rules/ makes: a relief gap narrower than that is no gap. A zone
with no fill is judged by what KiCad would fill: the pad's, the footprint's and the zone's connection.

solder.json, beside the board, states the 1 thing no file of the board does where the generator wrote it:
    {"filled_vias": {"source": "the order: epoxy filled and capped"}}

`gate` is the DRC gate's part (tools/workcenter). Standard library only.
"""

from __future__ import annotations

import argparse
import json
import math
import re
import sys
from collections import defaultdict
from dataclasses import dataclass, field
from pathlib import Path

import boardrules
import creepage
import legend
from kicadgen import atoms, child, children

ROOT = Path(__file__).resolve().parent.parent
RULES = ROOT / "rules" / "solderability.json"
CURRENT_PACK = ROOT / "rules" / "board" / "ecss-q-st-70-12c-rev1.json"
PROJECT_FILE = "solder.json"
EPS = 1e-3  # mm: a board file holds 6 decimals, and a dimension in mil is rounded there
GAP_MM = 0.1  # the least spacing of the fabs in rules/ (jlcpcb-2layer, pcbway-standard)
STEP = 0.04  # mm between 2 looks along a pad's edge
SPOKES = 4  # KiCad's thermal relief joins a pad by up to 4 spokes
WIDEST = math.pi / 2  # a spoke's arc on a round pad over its width, at the most: a spoke as wide as the pad

NOT_SOLDERED = ("pad_prop_testpoint", "pad_prop_fiducial_glob", "pad_prop_fiducial_loc")
MOST = 4  # lines a rule prints whole for 1 part
LARGER = 2.0  # what tells a package's own large pad from its pins, by area; no limit of any rule

Point = tuple[float, float]
Core = tuple[list[Point], float]  # a polygon, a segment or a point, and the radius drawn round it


# ---------------------------------------------------------------- the board


@dataclass
class Pad:
    ref: str
    number: str
    kind: str  # smd, thru_hole, connect, np_thru_hole
    net: str
    at: Point
    cores: list[Core]
    layers: list[str]
    drill: list[Point]  # the hole's axis: 1 point, 2 for a slot, none for no hole
    drill_r: float
    prop: str
    connect: int | None
    bridge: float | None
    mask: float  # how much the mask opening stands off the copper
    paste: float
    paste_ratio: float
    area: float | None = None

    @property
    def where(self) -> str:
        net = f" ({self.net})" if self.net else ""
        return f"{self.ref} pad {self.number or 'with no number'}{net}"

    @property
    def least(self) -> float:
        """The pad's least dimension."""
        return min(_least(poly) + 2 * r for poly, r in self.cores)

    def on(self, layer: str) -> bool:
        side = layer.split(".", 1)
        return (
            layer in self.layers
            or f"*.{side[1]}" in self.layers
            or (f"F&B.{side[1]}" in self.layers and side[0] in "FB")
        )


@dataclass
class Part:
    ref: str
    footprint: str
    attr: set[str]
    dnp: bool
    side: str
    pads: list[Pad] = field(default_factory=list)
    body: float | None = None  # the greater side of its body as its Fab layer draws it
    frame: tuple[float, float, float] = (0.0, 0.0, 0.0)  # where it stands, and its angle
    stencil: list[Pad] = field(default_factory=list)  # its pads with no copper: openings of the stencil
    numbered: dict[str, list[Pad]] = field(default_factory=lambda: defaultdict(list))  # its copper pads
    lands: list[Pad] | None = None  # its large pads, once asked for
    least: dict[str, float] = field(default_factory=dict)  # the area of the smallest of each number
    stakes: list[Pad] = field(default_factory=list)  # its plated holes
    openings: list[tuple[str, Core]] = field(default_factory=list)  # (layer, shape) drawn on F.Paste, B.Paste


@dataclass
class Via:
    net: str
    at: Point
    size: float
    drill: float
    blind: bool
    filled: bool | None  # what its own words say, None for none
    bare: set[str]  # the sides, F and B, where no mask covers it


@dataclass
class Zone:
    net: str
    layers: list[str]
    outline: list[list[Point]]
    fills: dict[str, list[list[Point]]]
    mode: str  # thermal, solid, thru_hole_only, none
    bridge: float


@dataclass
class Board:
    copper: list[str]
    um: dict[str, float]
    thickness: float
    colour: dict[str, str]
    parts: list[Part]
    vias: list[Via]
    zones: list[Zone]


def _yes(node, name: str) -> bool | None:
    found = child(node, name) if node is not None else None
    got = [str(a) for a in atoms(found)] if found is not None else []
    return None if not got or got[0] == "none" else got[0] == "yes"


def _sides(node, name: str, default: set[str]) -> set[str]:
    """`(tenting front back)`, `(tenting none)` (KiCad 9) or `(tenting (front yes) (back no))` (KiCad 10)."""
    found = child(node, name) if node is not None else None
    if found is None:
        return set(default)
    words = {str(a) for a in atoms(found)}
    out = {s for s, w in (("F", "front"), ("B", "back")) if w in words}
    for s, w in (("F", "front"), ("B", "back")):
        said = _yes(found, w)
        if said or (said is None and child(found, w) is not None and s in default):
            out.add(s)
    return out


def _num(node, name: str, default=None):
    found = child(node, name)
    return float(atoms(found)[0]) if found is not None and atoms(found) else default


def _pad(node, ref: str, place, margins: dict, connect, ids: dict[str, str]) -> Pad:
    px, py, *turn = (float(v) for v in atoms(child(node, "at")))
    deg = turn[0] if turn else 0.0
    hole = place((px, py))
    a = math.radians(deg)

    def turned(p: Point) -> Point:
        """A point of the pad's own frame on the board: a pad's angle there is the board's."""
        return (
            hole[0] + p[0] * math.cos(a) + p[1] * math.sin(a),
            hole[1] - p[0] * math.sin(a) + p[1] * math.cos(a),
        )

    drill = child(node, "drill")
    axis: list[Point] = []
    radius = 0.0
    off = (0.0, 0.0)
    if drill is not None:
        size = [float(v) for v in atoms(drill) if re.fullmatch(r"[-+.\deE]+", str(v))]
        if size:
            w, h = size[0], size[1] if len(size) > 1 else size[0]
            radius = min(w, h) / 2
            axis = [turned(p) for p in _axis(w, h)]
        if child(drill, "offset") is not None:
            off = legend._xy(child(drill, "offset"))
    w, h = legend._xy(child(node, "size"))
    shape = str(node[3])
    cores = [([(x + off[0], y + off[1]) for x, y in pts], r) for pts, r in _shape(node, shape, w, h)]
    own = {k: _num(node, k) for k in margins}
    m = {k: margins[k] if own[k] is None else own[k] for k in margins}
    said = _num(node, "zone_connect")
    prop = child(node, "property")
    return Pad(
        ref,
        str(node[1]),
        str(node[2]),
        creepage._net(node, ids),
        turned(off),
        [([turned(p) for p in pts], r) for pts, r in cores],
        [str(x) for x in atoms(child(node, "layers") or ["layers"])],
        axis,
        radius,
        str(atoms(prop)[0]) if prop is not None and atoms(prop) else "",
        connect if said is None else int(said),
        _num(node, "thermal_bridge_width"),
        m["solder_mask_margin"],
        m["solder_paste_margin"],
        m["solder_paste_margin_ratio"],
    )


def _axis(w: float, h: float) -> list[Point]:
    d = abs(w - h) / 2
    return [(0.0, 0.0)] if d < 1e-9 else [(-d, 0.0), (d, 0.0)] if w > h else [(0.0, -d), (0.0, d)]


def _rect(w: float, h: float) -> list[Point]:
    return [(-w / 2, -h / 2), (w / 2, -h / 2), (w / 2, h / 2), (-w / 2, h / 2)]


def _drawn(shape, place) -> list[Core]:
    """A drawn shape's area: a filled one's outline, else its strokes."""
    pts = [place(p) for p in legend._path(shape)]
    stroke = child(shape, "stroke")
    width = _num(stroke if stroke is not None else shape, "width", 0.0) or 0.0
    fill = child(shape, "fill")
    solid = str(shape[0])[3:] in ("poly", "rect", "circle") and (
        fill is None or str(atoms(fill)[0]) not in ("no", "none")
    )
    if solid and len(pts) > 3:
        return [(pts[:-1], width / 2)]
    return [([p, q], width / 2) for p, q in zip(pts, pts[1:], strict=False)]


def _shape(node, shape: str, w: float, h: float) -> list[Core]:
    """A pad's copper in its own frame."""
    if shape == "custom":
        opts = child(node, "options")
        anchor = str(atoms(child(opts, "anchor"))[0]) if opts and child(opts, "anchor") else "circle"
        cores = [([(0.0, 0.0)], w / 2)] if anchor == "circle" else [(_rect(w, h), 0.0)]
        for prim in (child(node, "primitives") or [])[1:]:
            if isinstance(prim, list):
                cores += _drawn(prim, lambda p: p)
        return cores
    if shape in ("circle", "oval"):
        return [(_axis(w, h), min(w, h) / 2)]
    if shape == "roundrect" and child(node, "chamfer_ratio") is None:
        r = min(w, h) * (_num(node, "roundrect_rratio", 0.25) or 0.0)
        return [(_rect(w - 2 * r, h - 2 * r), r)] if r < min(w, h) / 2 - 1e-9 else [(_axis(w, h), r)]
    if shape == "trapezoid" and child(node, "rect_delta") is not None:
        dy, dx = (v / 2 for v in legend._xy(child(node, "rect_delta")))
        return [
            (
                [
                    (-w / 2 - dx, -h / 2 + dy),
                    (w / 2 + dx, -h / 2 - dy),
                    (w / 2 - dx, h / 2 + dy),
                    (-w / 2 + dx, h / 2 - dy),
                ],
                0.0,
            )
        ]
    return [(_rect(w, h), 0.0)]


def read_board(root: list) -> Board:
    ids = {str(a[0]): str(a[1]) for a in (atoms(n) for n in children(root, "net")) if len(a) >= 2}
    names = [str(ly[1]) for ly in (child(root, "layers") or [])[1:] if isinstance(ly, list)]
    copper = sorted((n for n in names if n.endswith(".Cu")), key=boardrules._copper_order)
    setup = child(root, "setup")
    general = child(root, "general")
    um, colour = dict.fromkeys(copper, boardrules.DEFAULT_CU_UM), {}
    for ly in children(child(setup, "stackup") or [], "layer") if setup else []:
        name = str(ly[1])
        if name in um and child(ly, "thickness"):
            um[name] = round(1000 * _num(ly, "thickness"), 3)
        if name.endswith(".Mask") and child(ly, "color"):
            colour[name[0]] = str(atoms(child(ly, "color"))[0]).lower()
    margin = {
        "solder_mask_margin": _num(setup, "pad_to_mask_clearance", 0.0) if setup else 0.0,
        "solder_paste_margin": _num(setup, "pad_to_paste_clearance", 0.0) if setup else 0.0,
        "solder_paste_margin_ratio": _num(setup, "pad_to_paste_clearance_ratio", 0.0) if setup else 0.0,
    }
    # A board file with no word on tenting is KiCad's default: both sides covered.
    tented = _sides(setup, "tenting", {"F", "B"})
    fill, cap = _yes(setup, "filling"), _yes(setup, "capping")
    parts = [_part(fp, margin, ids) for fp in children(root, "footprint")]
    vias = []
    for v in children(root, "via"):
        on = [str(x) for x in atoms(child(v, "layers") or ["layers"])]
        typed = child(v, "type")
        words = {str(x) for x in atoms(v)} | ({str(atoms(typed)[0])} if typed else set())
        said = [
            mine if mine is not None else all_
            for mine, all_ in ((_yes(v, "filling"), fill), (_yes(v, "capping"), cap))
        ]
        vias.append(
            Via(
                creepage._net(v, ids),
                legend._xy(child(v, "at")),
                _num(v, "size"),
                _num(v, "drill", 0.0),
                bool(words & {"blind", "micro", "buried"}) and not {"F.Cu", "B.Cu"} <= set(on),
                None if said == [None, None] else bool(said[0] and said[1]),
                {"F", "B"} - _sides(v, "tenting", tented),
            )
        )
    zones = [z for z in (_zone(n, copper, ids) for n in children(root, "zone")) if z]
    for kind in ("gr_poly", "gr_rect", "gr_circle"):  # copper drawn as a shape sinks heat as a zone does
        for shape in children(root, kind):
            layer, net = legend._layer(shape), creepage._net(shape, ids)
            if layer in copper and net:
                solid = [c for c in _drawn(shape, lambda p: p) if len(c[0]) > 2]
                if solid:
                    zones.append(Zone(net, [layer], [], {layer: [pts for pts, _ in solid]}, "solid", 0.5))
    return Board(copper, um, _num(general, "thickness", 1.6) if general else 1.6, colour, parts, vias, zones)


def _part(fp, margin: dict, ids: dict[str, str]) -> Part:
    fx, fy, *turn = (float(v) for v in atoms(child(fp, "at")))
    rot = turn[0] if turn else 0.0
    ref = next((str(p[2]) for p in children(fp, "property") if str(p[1]) == "Reference"), "") or str(fp[1])
    attr = {str(a) for a in atoms(child(fp, "attr") or ["attr"])}
    side = str(atoms(child(fp, "layer"))[0])[0]
    said = _num(fp, "zone_connect")
    own = {k: margin[k] if _num(fp, k) is None else _num(fp, k) for k in margin}
    if _num(fp, "solder_paste_ratio") is not None:
        own["solder_paste_margin_ratio"] = _num(fp, "solder_paste_ratio")

    def place(p: Point) -> Point:
        return legend.to_board(fx, fy, rot, *p)

    part = Part(ref, str(fp[1]), attr, "dnp" in attr, side, frame=(fx, fy, rot))
    connect = None if said is None else int(said)
    part.pads = [_pad(p, ref, place, own, connect, ids) for p in children(fp, "pad")]
    drawn = [
        p
        for s in fp[1:]
        if isinstance(s, list) and str(s[0]).startswith("fp_") and not str(s[0]).startswith("fp_text")
        if legend._layer(s) == f"{side}.Fab"
        for p in legend._path(s)
    ]
    for s in fp[1:]:
        if isinstance(s, list) and str(s[0]).startswith("fp_") and legend._layer(s) in ("F.Paste", "B.Paste"):
            part.openings += [(legend._layer(s), c) for c in _drawn(s, place)]
    contacts = [p for p in part.pads if p.kind == "connect"]
    placed = "exclude_from_pos_files" not in part.attr and "dnp" not in part.attr
    couple = placed and len(part.pads) == 2 and len({p.number for p in part.pads}) == 2
    for p in contacts:  # an edge finger gets no paste, and a placed part of 2 pads is no edge connector
        if couple or p.on("F.Paste") or p.on("B.Paste"):
            p.kind = "smd"
    part.stencil = [p for p in part.pads if not any(p.on(f"{s}.Cu") for s in "FB")]
    part.stakes = [p for p in part.pads if p.kind == "thru_hole" and p.drill]
    for p in part.pads:
        if any(p.on(f"{s}.Cu") for s in "FB"):
            part.numbered[p.number].append(p)
    part.least = {n: min(map(_size, pads)) for n, pads in part.numbered.items()}
    if drawn:
        part.body = max(max(p[i] for p in drawn) - min(p[i] for p in drawn) for i in (0, 1))
    return part


def _zone(node, copper: list[str], ids: dict[str, str]) -> Zone | None:
    kind = child(node, "attr")
    # A teardrop widens the end of a track; a rule area holds no copper.
    if child(node, "keepout") is not None or (kind is not None and child(kind, "teardrop") is not None):
        return None
    net = str(atoms(child(node, "net_name"))[0]) if child(node, "net_name") else creepage._net(node, ids)
    if not net:
        return None
    on = [str(x) for x in atoms(child(node, "layers") or child(node, "layer") or ["layer"])]
    if "*.Cu" in on:
        on = copper
    elif "F&B.Cu" in on:
        on = ["F.Cu", "B.Cu"]
    fills: dict[str, list[list[Point]]] = defaultdict(list)
    for f in children(node, "filled_polygon"):
        fills[str(atoms(child(f, "layer"))[0])].append(
            [legend._xy(p) for p in children(child(f, "pts"), "xy")]
        )
    outline = [[legend._xy(q) for q in children(child(p, "pts"), "xy")] for p in children(node, "polygon")]
    word = next((str(a) for a in atoms(child(node, "connect_pads") or ["connect_pads"])), "")
    mode = {"yes": "solid", "no": "none", "thru_hole_only": "thru_hole_only"}.get(word, "thermal")
    fill = child(node, "fill")
    bridge = _num(fill, "thermal_bridge_width", 0.5) if fill is not None else 0.5
    return Zone(net, [n for n in on if n in copper], outline, dict(fills), mode, bridge)


# ---------------------------------------------------------------- geometry


def _least(poly: list[Point]) -> float:
    """The least width of a polygon, over the directions of its sides."""
    if len(poly) < 3:
        return 0.0
    best = math.inf
    for (x1, y1), (x2, y2) in zip(poly, poly[1:] + poly[:1], strict=True):
        n = math.hypot(x2 - x1, y2 - y1)
        if n > 1e-9:
            far = [((p[0] - x1) * (y2 - y1) - (p[1] - y1) * (x2 - x1)) / n for p in poly]
            best = min(best, max(far) - min(far))
    return best


def distance(a: list[Core], b: list[Core], cutoff: float = math.inf) -> float:
    """The gap between 2 shapes, less than 0 where they overlap; infinite where it is over `cutoff`."""
    best = math.inf
    for core in a:
        box = _bounds([core])
        for other in b:
            if creepage._box_gap(box, _bounds([other])) <= cutoff:
                best = min(best, _apart(core[0], other[0]) - core[1] - other[1])
    return best


def _apart(a: list[Point], b: list[Point]) -> float:
    """The gap between 2 polygons, segments or points."""
    if (len(b) > 2 and creepage._inside(a[0], b)) or (len(a) > 2 and creepage._inside(b[0], a)):
        return 0.0
    ea, eb = (list(zip(p, p[1:] + p[:1], strict=True)) for p in (a, b))
    if any(creepage._cross(*x, *y) for x in ea for y in eb):
        return 0.0
    return min(
        min(creepage._seg_point(p, *y)[0] for p in a for y in eb),
        min(creepage._seg_point(q, *x)[0] for q in b for x in ea),
    )


def _signed(poly: list[Point]) -> float:
    return sum(p[0] * q[1] - q[0] * p[1] for p, q in zip(poly, poly[1:] + poly[:1], strict=True)) / 2


def _area(core: Core) -> float:
    poly, r = core
    edge = sum(math.dist(p, q) for p, q in zip(poly, poly[1:] + poly[:1], strict=True))
    return abs(_signed(poly)) + edge * r + math.pi * r * r


def _size(pad: Pad) -> float:
    """The area of a pad: its greatest shape's, where it is drawn of several."""
    if pad.area is None:
        pad.area = max(map(_area, pad.cores))
    return pad.area


def _bounds(cores: list[Core]) -> tuple[float, float, float, float]:
    xs = [x for pts, r in cores for p in pts for x in (p[0] - r, p[0] + r)]
    ys = [y for pts, r in cores for p in pts for y in (p[1] - r, p[1] + r)]
    return min(xs), min(ys), max(xs), max(ys)


def _box(part: Part, cores: list[Core]) -> tuple[float, float, float, float]:
    """The bounds of a shape in the part's own frame: a part at any angle is read the same."""
    return _bounds([([legend.to_local(*part.frame, *p) for p in pts], r) for pts, r in cores])


def _ring(core: Core, out: float) -> list[tuple[Point, float]]:
    """Points along the edge of a shape, `out` off it, each with the length of edge it stands for."""
    poly, r = core
    far = r + out
    poly = [p for p, q in zip(poly, poly[1:] + poly[:1], strict=True) if math.dist(p, q) > 1e-9] or poly[:1]
    if len(poly) == 1:
        (x, y), k = poly[0], max(16, math.ceil(2 * math.pi * far / STEP))
        turns = [2 * math.pi * i / k for i in range(k)]
        return [((x + far * math.cos(t), y + far * math.sin(t)), 2 * math.pi * r / k) for t in turns]
    if _signed(poly) < 0:
        poly = poly[::-1]
    edges = list(zip(poly, poly[1:] + poly[:1], strict=True))
    out_of = [math.atan2(-(q[0] - p[0]), q[1] - p[1]) for p, q in edges]  # the way out of each edge
    pts: list[tuple[Point, float]] = []
    reflex = False
    for i, (p, q) in enumerate(edges):
        n = math.dist(p, q)
        k = max(2, math.ceil(n / STEP))
        c, s = far * math.cos(out_of[i]), far * math.sin(out_of[i])
        for j in range(k):
            u = (j + 0.5) / k
            pts.append(((p[0] + (q[0] - p[0]) * u + c, p[1] + (q[1] - p[1]) * u + s), n / k))
        turn = (out_of[(i + 1) % len(edges)] - out_of[i] + math.pi) % (2 * math.pi) - math.pi
        if len(poly) == 2:
            turn = math.pi  # round the end of a segment
        reflex = reflex or turn < -1e-6
        k = math.ceil(max(turn, 0.0) * far / STEP)
        for j in range(k):
            t = out_of[i] + turn * (j + 0.5) / k
            pts.append(((q[0] + far * math.cos(t), q[1] + far * math.sin(t)), turn * r / k))
    if reflex:  # past a corner that turns in, a point may stand nearer another edge, or inside
        pts = [(p, n) for p, n in pts if distance([([p], 0.0)], [core], out) > out - 1e-3]
    return pts


class Pour:
    """The filled copper of 1 net on 1 layer. Its edges stand in rows, so a point asks only its own row."""

    ROW = 0.25

    def __init__(self) -> None:
        self.polys: list[tuple[tuple[float, float, float, float], dict[int, list[tuple[Point, Point]]]]] = []

    def add(self, poly: list[Point]) -> None:
        rows: dict[int, list[tuple[Point, Point]]] = defaultdict(list)
        for a, b in zip(poly, poly[1:] + poly[:1], strict=True):
            for r in range(
                math.floor(min(a[1], b[1]) / self.ROW), math.floor(max(a[1], b[1]) / self.ROW) + 1
            ):
                rows[r].append((a, b))
        self.polys.append((_bounds([(poly, 0.0)]), rows))

    def near(self, box) -> bool:
        return any(creepage._box_gap(b, box) <= GAP_MM for b, _ in self.polys)

    def holds(self, p: Point) -> bool:
        for (x0, y0, x1, y1), rows in self.polys:
            if not (x0 <= p[0] <= x1 and y0 <= p[1] <= y1):
                continue
            hit = False
            for a, b in rows.get(math.floor(p[1] / self.ROW), ()):
                if (a[1] > p[1]) != (b[1] > p[1]) and a[0] + (p[1] - a[1]) * (b[0] - a[0]) / (
                    b[1] - a[1]
                ) > p[0]:
                    hit = not hit
            if hit:
                return True
        return False


def contact(pad: Pad, pour: Pour) -> tuple[float, float]:
    """The longest unbroken stretch of the pad's edge the pour runs along, and the whole edge, mm."""
    best = whole = 0.0
    for i, core in enumerate(pad.cores):
        ring = _ring(core, GAP_MM * 0.99)
        others = [c for j, c in enumerate(pad.cores) if j != i]
        on = []
        for p, length in ring:
            own = others and distance([([p], 0.0)], others, GAP_MM) < GAP_MM * 0.98
            on.append((None if own else pour.holds(p), length))
        whole += sum(n for state, n in on if state is not None)
        run = 0.0
        for state, length in on + on:  # twice round: a stretch may run over the start
            run = run + length if state else 0.0
            best = max(best, run)
    return min(best, whole), whole


# ---------------------------------------------------------------- the rules


@dataclass
class Finding:
    status: str  # fail, not judged
    rule: str
    line: str
    ref: str = ""  # the part, and its pad: the lines of 1 part past the first few are told as 1
    pad: str = ""


def read_rules(path: Path = RULES) -> dict:
    return json.loads(path.read_text(encoding="utf-8"))


def cite(rules: dict, rule: dict) -> str:
    doc = rules["documents"][rule["cite"]]
    name = doc.get("number") or f"{doc['issuer']}, {doc['title']}"
    if doc.get("number") and doc["issuer"] not in name and "ECSS" not in name:
        name = f"{doc['issuer']} {name}"
    return f'[{name}: {rule["where"]}: "{rule["says"]}" ({doc["url"]}, read {doc["read"]})]'


def _p(p: Point) -> str:
    return f"at ({p[0]:.2f}, {p[1]:.2f}) mm"


def _mm(v: float) -> str:
    return f"{v:.3f}".rstrip("0").rstrip(".")


def _one_number(part: Part) -> bool:
    return len({p.number for p in part.pads}) <= 1


def _hole_only(part: Part) -> bool:
    """A mounting hole takes a screw, not solder: KiCad's own footprints of that name, out of the parts list
    and the placement file, with 1 pad number at the most. A part of 2 pins under that name is a part."""
    name = part.footprint.rsplit(":", 1)[-1]
    return (
        name.startswith("MountingHole")
        and _one_number(part)
        and {"exclude_from_bom", "exclude_from_pos_files"} <= part.attr
    )


def _under(part: Part, pad: Pad) -> Pad | None:
    """The package's own large pad a plated hole of the same number stands in: a thermal via drawn as a pad.
    A hole in any other land takes a lead, a slot too: a connector's shell stake."""
    if pad.kind != "thru_hole" or len(pad.drill) != 1:
        return None
    if part.lands is None:
        smd = [p for p in part.pads if p.kind == "smd" and any(p.on(f"{s}.Cu") for s in "FB")]
        under = exposed(part)
        part.lands = [p for p in smd if p in under or p.prop == "pad_prop_heatsink" or _tab(part, p)]
    for big in part.lands:
        if big.number == pad.number and distance([(pad.drill, 0.0)], big.cores, 1.0) <= 0:
            return big
    return None


def exposed(part: Part) -> list[Pad]:
    """The pads under a package's body: a surface-mount pad KiCad marks as a heat sink, or one of LARGER
    times the area of any other that stands between them, with a pad straight across on 2 opposite sides."""
    copper = [p for p in part.pads if p.kind == "smd" and any(p.on(f"{s}.Cu") for s in "FB")]
    sizes = [_size(p) for p in copper]
    out = []
    for p, area in zip(copper, sizes, strict=True):
        if p.prop != "pad_prop_heatsink" and area < LARGER * min(sizes):
            continue
        rest = [(q, a) for q, a in zip(copper, sizes, strict=True) if q.number != p.number]
        if len({q.number for q, _ in rest}) < 4:  # fewer pins stand round a tab, as a SOT-89's 2
            continue
        x0, y0, x1, y1 = _box(part, p.cores)
        at = [legend.to_local(*part.frame, *q.at) for q, _ in rest]
        level, upright = [x for x, y in at if y0 <= y <= y1], [y for x, y in at if x0 <= x <= x1]
        between = (any(x < x0 for x in level) and any(x > x1 for x in level)) or (
            any(y < y0 for y in upright) and any(y > y1 for y in upright)
        )
        if p.prop == "pad_prop_heatsink" or (between and area >= LARGER * max(a for _, a in rest)):
            out.append(p)
    return out


def _tab(part: Part, pad: Pad) -> bool:
    """The largest pad of a part of 3 pins or more, at least 2 times the next: a power package's tab."""
    areas = sorted(_size(p) for p in part.pads if p.kind == "smd" and p.number != pad.number)
    return len(areas) >= 2 and _size(pad) >= LARGER * areas[-1]


class Relief:
    """How each pad meets the zones of its net."""

    def __init__(self, board: Board, project: Path | None) -> None:
        self.board = board
        self.pours: dict[tuple[str, str], Pour] = defaultdict(Pour)
        self.bare: list[tuple[Zone, str]] = []
        for z in board.zones:
            for layer in z.layers:
                for poly in z.fills.get(layer, []):
                    if len(poly) > 2:
                        self.pours[(z.net, layer)].add(poly)
                if not z.fills:
                    self.bare.append((z, layer))
        self.amps = _amps(project)
        self.pack = boardrules.read_pack(CURRENT_PACK)

    def bridge(self, pad: Pad) -> float:
        """The widest spoke the pad and the zones of its net state, no wider than the pad."""
        said = [z.bridge for z in self.board.zones if z.net == pad.net and z.outline]
        return min(pad.bridge if pad.bridge is not None else max(said, default=0.5), pad.least)

    def solid(self, pad: Pad) -> list[tuple[str, str]]:
        """The layers the pad is joined solid on, each with what was measured."""
        out = []
        if not pad.net:
            return out
        spoke = self.bridge(pad)
        for layer in self.board.copper:
            if not pad.on(layer):
                continue
            pour = self.pours.get((pad.net, layer))
            if pour and pour.near(_bounds(pad.cores)):
                run, whole = contact(pad, pour)
                if run > WIDEST * spoke + 2 * STEP:
                    out.append(
                        (
                            layer,
                            f"its copper runs unbroken along {_mm(run)} of the pad's {_mm(whole)} mm edge",
                        )
                    )
                    continue
            for z, at in self.bare:
                mode = {0: "none", 1: "thermal", 2: "solid", 3: "thru_hole_only"}.get(pad.connect, z.mode)
                if mode == "thru_hole_only":
                    mode = "thermal" if pad.drill else "solid"
                if (
                    at == layer
                    and z.net == pad.net
                    and mode == "solid"
                    and any(creepage._inside(pad.at, o) for o in z.outline)
                ):
                    out.append((layer, "the zone is not filled, and KiCad fills it solid to this pad"))
                    break
        return out

    def excused(self, part: Part, pad: Pad, layers: list[str]) -> str | None:
        """None where ratings.json states a current 4 spokes do not carry; else what they carry, in words."""
        amps = self.amps.get(f"{part.ref}.{pad.number}")
        if amps is None and len({p.number for p in part.pads}) == 2:
            amps = self.amps.get(part.ref)
        spokes = SPOKES * self.bridge(pad)
        if amps is None:
            return f"ratings.json states no current for {part.ref}.{pad.number} that would need solid copper"
        for layer in layers:
            outer = layer in (self.board.copper[0], self.board.copper[-1])
            need = boardrules.track_need(self.pack, amps, outer, self.board.um[layer], self.board.thickness)
            if need.mm is None and "over its" not in need.why:
                return f"whether 4 spokes carry its {amps:g} A is not known: {need.why}"
            if need.mm is not None and need.mm <= spokes:
                return (
                    f"its {amps:g} A in ratings.json needs {_mm(need.mm)} mm of copper on {layer}, and 4 "
                    f"spokes of {_mm(self.bridge(pad))} mm are {_mm(spokes)} mm"
                )
        return None


def _amps(project: Path | None) -> dict[str, float]:
    """REF.PIN or REF of a 2-pin part -> A, as ratings.json states it. The ratings gate judges that file."""
    path = project / "ratings.json" if project else None
    if path is None or not path.is_file():
        return {}
    try:
        parts = json.loads(path.read_text(encoding="utf-8")).get("parts", {})
        return {k: float(v["amps"]) for k, v in parts.items() if isinstance(v, dict) and "amps" in v}
    except (ValueError, TypeError, AttributeError, KeyError):
        return {}


FIX_RELIEF = (
    'give the zone thermal relief: d.zone(..., connect="thermal"), or zone_connect=1 on the part in d.add; '
    "a pin whose current needs solid copper states it in ratings.json"
)


def relief(board: Board, rules: dict, joins: Relief) -> list[Finding]:
    out = []
    for part in board.parts:
        if _hole_only(part):
            continue
        for pad in part.pads:
            if (
                pad.kind != "thru_hole"
                or not pad.drill
                or pad.prop == "pad_prop_pressfit"
                or _under(part, pad)
            ):
                continue
            solid = joins.solid(pad)
            why = joins.excused(part, pad, [la for la, _ in solid]) if solid else None
            if why:
                on = ", ".join(la for la, _ in solid)
                out.append(
                    Finding(
                        "fail",
                        "relief",
                        f"solderability relief: {pad.where} {_p(pad.at)}: its plated hole is joined solid "
                        f"to the {pad.net} zone on {on}: {solid[0][1]}, and a relief's spoke here is "
                        f"{_mm(joins.bridge(pad))} mm; {why}. Fix: {FIX_RELIEF}. "
                        f"{cite(rules, rules['relief'])}",
                        part.ref,
                        pad.number,
                    )
                )
    return out


def _chip(part: Part, rules: dict) -> tuple[list[Pad], str]:
    """The 2 pads of a chip part, or none; and why it could not be told."""
    pads = [p for p in part.pads if any(p.on(f"{s}.Cu") for s in "FB")]
    if len(pads) != 2 or any(p.kind != "smd" for p in pads) or pads[0].number == pads[1].number:
        return [], ""
    x0, y0, x1, y1 = _box(part, pads[0].cores + pads[1].cores)
    span = max(x1 - x0, y1 - y0)
    most = rules["chip"]["most_length_mm"]
    if part.body is not None and part.body <= span + EPS or span <= most:
        # A chip's pads run past its ends: a body drawn longer than its pads is no body of a chip.
        return (pads if min(part.body or span, span) <= most + 0.05 else []), ""
    if part.body is not None:
        return [], ""
    return (
        [],
        f"no body is drawn on {part.side}.Fab and its pads span {_mm(span)} mm, over a {_mm(most)} mm chip",
    )


def tombstone(board: Board, rules: dict, joins: Relief) -> list[Finding]:
    out = []
    for part in board.parts:
        pads, unknown = _chip(part, rules)
        if unknown:
            solid = [bool(joins.solid(p)) for p in part.pads if p.kind == "smd"]
            if len(set(solid)) > 1:
                line = (
                    f"solderability tombstone: {part.ref}: {unknown}, and 1 of its 2 pads is solid on a zone"
                )
                out.append(
                    Finding("not judged", "tombstone", f"{line}. Fix: draw the body on the Fab layer.")
                )
            continue
        if not any(_pasted(part, p) > 0 for p in pads):
            continue  # a solder jumper: nothing stands on its pads, and a placed part fails `paste`
        solid = [(p, joins.solid(p)) for p in pads]
        if len([1 for _, s in solid if s]) != 1:
            continue
        (hot, how), other = next((p, s) for p, s in solid if s), next(p for p, s in solid if not s)
        why = joins.excused(part, hot, [la for la, _ in how])
        if why:
            out.append(
                Finding(
                    "fail",
                    "tombstone",
                    f"solderability tombstone: {hot.where} {_p(hot.at)}: joined solid to the {hot.net} zone "
                    f"on {how[0][0]}: {how[0][1]}, and pad {other.number} ({other.net or 'no net'}) is "
                    f"not; the end on the zone melts last and the part stands up; {why}. Fix: {FIX_RELIEF}. "
                    f"{cite(rules, rules['plane'])}",
                )
            )
    return out


def web_limit(board: Board, side: str, fab: str | None, rules: dict) -> tuple[float, dict, str]:
    """The least web of the board's fab for its mask colour and its copper; with no fab, the least of all."""

    def row(name: str) -> dict:
        colour = board.colour.get(side, "green")
        um = board.um.get(f"{side}.Cu", boardrules.DEFAULT_CU_UM)
        for r in rules["fabs"][name]["web"]:
            if um <= r.get("most_um", math.inf) + 1 and colour in r.get("colours", [colour]):
                return r
        raise ValueError(f"rules/solderability.json: {name}: no web for {colour} and {um} um")

    if fab in rules["fabs"]:
        return row(fab)["mm"], row(fab), f"fab {fab}"
    name = min(rules["fabs"], key=lambda n: row(n)["mm"])
    said = f"{fab}: no web in rules/solderability.json, so" if fab else "no fab named:"
    return row(name)["mm"], row(name), f"{said} the least of the {len(rules['fabs'])} fabs Via knows, {name}"


@dataclass
class Opening:
    owner: str
    number: str
    net: str
    what: str
    cores: list[Core]
    box: tuple[float, float, float, float]
    bridged: bool  # a net tie or a solder jumper: its pads share 1 opening by design


def _openings(board: Board, side: str) -> list[Opening]:
    out = []
    for part in board.parts:
        # Pads that share an opening by design are no part's: KiCad's net ties and solder jumpers.
        joined = (
            "allow_soldermask_bridges" in part.attr
            and {"exclude_from_bom", "exclude_from_pos_files"} <= part.attr
        )
        for i, pad in enumerate(part.pads):
            if pad.kind == "np_thru_hole" or not pad.on(f"{side}.Mask") or not pad.on(f"{side}.Cu"):
                continue
            cores = [(pts, r + pad.mask) for pts, r in pad.cores]
            net = pad.net or f"{part.ref}/{pad.number or i}"
            out.append(
                Opening(part.ref, pad.number, net, f"{pad.where} {_p(pad.at)}", cores, _bounds(cores), joined)
            )
    for v in board.vias:
        if side in v.bare:
            cores = [([v.at], v.size / 2)]
            out.append(
                Opening("", "", v.net, f"the bare via of {v.net} {_p(v.at)}", cores, _bounds(cores), False)
            )
    return out


def web(board: Board, rules: dict, fab: str | None) -> list[Finding]:
    out = []
    for side in "FB":
        limit, rule, said = web_limit(board, side, fab, rules)
        found = sorted(_openings(board, side), key=lambda o: o.box[0])
        for i, a in enumerate(found):
            for b in found[i + 1 :]:
                if b.box[0] - a.box[2] >= limit:
                    break
                if (
                    a.net == b.net
                    or (a.bridged and a.owner == b.owner)
                    or creepage._box_gap(a.box, b.box) >= limit
                ):
                    continue
                gap = distance(a.cores, b.cores, limit)
                if gap >= limit - EPS:
                    continue
                has = "no solder mask stands" if gap <= EPS else f"{_mm(gap)} mm of solder mask stands"
                out.append(
                    Finding(
                        "fail",
                        "web",
                        f"solderability web: {a.what} and {b.what} on {side}.Mask: {has} between their "
                        f"openings, and the fab leaves none under {_mm(limit)} mm: solder bridges the 2 nets "
                        f"({said}). Fix: a smaller solder_mask_margin, the maker's land pattern, or the "
                        "pads further apart. "
                        f"{cite(rules, rule)}",
                        a.owner,
                        a.number,
                    )
                )
    return out


def _in(q: Pad, pad: Pad) -> bool:
    """A pad drawn on another's copper: its middle stands on it."""
    return q is not pad and distance([([q.at], 0.0)], pad.cores, 1.0) <= 0


def _own_paste(part: Part, pad: Pad, side: str) -> float:
    """The area of the stencil's opening a pad has of its own: KiCad's absolute margin and its margin as a
    share of each side, both on every side."""
    if not pad.on(f"{side}.Paste"):
        return 0.0
    big = max(pad.cores, key=_area)
    x0, y0, x1, y1 = _box(part, [big])
    w, h = x1 - x0, y1 - y0
    dx, dy = (2 * (pad.paste + pad.paste_ratio * v) for v in (w, h))
    return max(0.0, 1 + dx / w) * max(0.0, 1 + dy / h) * _area(big)


def _pasted(part: Part, pad: Pad) -> float:
    """The area of the stencil's openings on a pad, over the pad's own: its own, those of the footprint's
    pads with no copper, of smaller pads of its number drawn on it, and of shapes on the paste layer."""
    side = "F" if pad.on("F.Cu") else "B"
    total = _own_paste(part, pad, side)
    windows = list(part.stencil)
    if _size(pad) > part.least[pad.number]:
        windows += [q for q in part.numbered[pad.number] if q.kind == "smd" and _size(q) < _size(pad)]
    total += sum(_own_paste(part, q, side) for q in windows if _in(q, pad))
    for layer, core in part.openings:
        if layer == f"{side}.Paste" and distance([core], pad.cores, 1.0) < 0:
            total += _area(core)
    return total / _size(pad)


def paste(board: Board, rules: dict) -> list[Finding]:
    out = []
    for part in board.parts:
        pads = [
            p
            for p in part.pads
            if p.kind == "smd" and any(p.on(f"{s}.Cu") and p.on(f"{s}.Mask") for s in "FB")
        ]
        share = [(p, _pasted(part, p)) for p in pads]
        under = exposed(part)
        # A part nobody fits may have no paste at all; so may a test point, a jumper or a pad for a wire.
        none = [p for p, s in share if s <= 0 and p.prop not in NOT_SOLDERED]
        some = len(none) < len(share)
        # Copper round a soldered pin, or beside a pasted pad of its own number, is soldered with it.
        fed = [q for q, s in share if s > 0] + part.stakes
        none = [
            p
            for p in none
            if p in under
            or not any(q.number == p.number and distance(p.cores, q.cores, 1.0) <= 0 for q in fed)
        ]
        placed = (
            "exclude_from_pos_files" not in part.attr and not part.dnp and len({p.number for p in pads}) > 1
        )
        for p in none if some or placed else []:
            rule = rules["soldered"] if p in under else None
            out.append(
                Finding(
                    "fail",
                    "paste",
                    f"solderability paste: {p.where} {_p(p.at)}: the stencil has no opening over it"
                    + (
                        ", while the part's other pads get paste"
                        if some
                        else ", nor over any pad of the part"
                    )
                    + ": nothing solders it in reflow. Fix: put F.Paste (B.Paste on the back) on the pad, or "
                    "paste openings over it, as the maker's stencil drawing shows"
                    + (
                        f". {cite(rules, rule)}"
                        if rule
                        else ". [a property: a pad of a placed part is soldered]"
                    ),
                    part.ref,
                    p.number,
                )
            )
        for p, s in share:
            # A land drawn as several pads of 1 number is printed in as many openings, with gaps between.
            if p not in under or sum(
                _size(q) for q in pads if q.number == p.number and not _in(q, p)
            ) > 2 * _size(p):
                continue
            if s >= rules["paste"]["most_share"] - 0.005:
                out.append(
                    Finding(
                        "fail",
                        "paste",
                        f"solderability paste: {p.where} {_p(p.at)}: the stencil's openings cover "
                        f"{100 * s:.0f} % of the exposed pad: the part floats on the solder and its "
                        "pins stay open. Fix: the maker's stencil pattern, or a solder_paste_margin_ratio "
                        "that leaves 50 % to 70 %. "
                        f"{cite(rules, rules['paste'])}",
                        part.ref,
                        p.number,
                    )
                )
    return out


def _filled(board: Board, fab: str | None, rules: dict, stated: str | None, said: bool | None, drill: float):
    """(filled and capped, why, the rule that says so): the fab's word over the board's and the project's."""
    offer = rules["fabs"].get(fab or "", {}).get("fill")
    claim = "the board file" if said else f"{PROJECT_FILE} ({stated})" if stated else ""
    if offer is None:
        return bool(claim), "nothing says it is filled" if not claim else claim, None
    always = offer["offered"] and len(board.copper) >= offer.get("always_from_layers", math.inf)
    if not claim and not always:
        return False, "nothing says it is filled", None
    if not offer["offered"]:
        return False, f"{claim} says it is filled, and {fab} fills no via", offer
    if not offer.get("least_drill_mm", 0) - EPS <= drill <= offer.get("most_drill_mm", math.inf) + EPS:
        return False, f"{fab} fills no hole of {_mm(drill)} mm", offer
    return True, claim or f"{fab} fills it on this board", offer


def vias(board: Board, rules: dict, fab: str | None, stated: str | None) -> tuple[list[Finding], int]:
    """The open vias in soldered pads, and how many filled ones the order has to name."""
    out: list[Finding] = []
    order = 0
    cells: dict[tuple[int, int], list[Via]] = defaultdict(list)
    for v in board.vias:
        if not v.blind:
            cells[(math.floor(v.at[0]), math.floor(v.at[1]))].append(v)
    for part in board.parts:
        under = exposed(part)
        stands = [(q, _under(part, q)) for q in part.stakes]
        for pad in part.pads:
            if pad.kind != "smd" or not any(pad.on(f"{s}.Cu") and pad.on(f"{s}.Mask") for s in "FB"):
                continue
            x0, y0, x1, y1 = _bounds(pad.cores)
            near = [
                (v.at, v.drill, v.filled, "via")
                for i in range(math.floor(x0 - 1), math.floor(x1 + 1) + 1)
                for j in range(math.floor(y0 - 1), math.floor(y1 + 1) + 1)
                for v in cells.get((i, j), ())
            ]
            near += [(q.at, 2 * q.drill_r, None, "via of the footprint") for q, big in stands if big is pad]
            holes = [n for n in near if distance([([n[0]], n[1] / 2)], pad.cores, 1.0) < pad.mask - EPS]
            if not holes or _pasted(part, pad) <= 0:
                continue
            thermal = pad in under or pad.prop == "pad_prop_heatsink" or _tab(part, pad)
            most = rules["thermal_via"]["most_drill_mm"]
            for at, drill, said, what in sorted(holes):
                filled, why, offer = _filled(board, fab, rules, stated, said, drill)
                if filled:
                    order += 1
                    continue
                if thermal and drill <= most + EPS:
                    continue
                rule = offer or rules["thermal_via" if thermal else "open_via"]
                size = f", and a thermal pad's open via is no more than {_mm(most)} mm" if thermal else ""
                out.append(
                    Finding(
                        "fail",
                        "via",
                        f"solderability via: {pad.where}: the {_mm(drill)} mm hole of a {what} {_p(at)} "
                        f"stands in the pad's mask opening and {why}{size}: the solder drains into it. Fix: "
                        "move the via off the pad (a short track, mask between), or order it filled and "
                        f"capped and state that in {PROJECT_FILE}. {cite(rules, rule)}",
                        part.ref,
                        pad.number,
                    )
                )
    return out, order


def read_statement(project: Path | None) -> str | None:
    """solder.json's statement that the board is ordered with its vias filled and capped."""
    path = project / PROJECT_FILE if project else None
    if path is None or not path.is_file():
        return None
    data = json.loads(path.read_text(encoding="utf-8"))
    vias_ = data.get("filled_vias") if isinstance(data, dict) else None
    source = vias_.get("source") if isinstance(vias_, dict) else None
    if set(data) - {"filled_vias"} if isinstance(data, dict) else True:
        raise ValueError(f'{PROJECT_FILE}: it holds 1 key, "filled_vias"')
    if not isinstance(source, str) or not source.strip():
        raise ValueError(f'{PROJECT_FILE}: write {{"filled_vias": {{"source": "<the order\'s words>"}}}}')
    return source.strip()


def told(found: list[Finding]) -> list[Finding]:
    """Each rule's failures on 1 part: the first MOST lines whole, and 1 line that names the other pads. A
    socket with a via in each of 2,000 pads is 1 thing to fix."""
    by: dict[tuple[str, str], list[Finding]] = defaultdict(list)
    for f in found:
        by[(f.rule, f.ref or f.line)].append(f)
    out = []
    for (rule, ref), group in by.items():
        out += group[:MOST]
        rest = list(dict.fromkeys(f.pad for f in group[MOST:]))
        if rest:
            names = ", ".join(rest[:20]) + (f" and {len(rest) - 20} others" if len(rest) > 20 else "")
            what = f"{len(group) - MOST} more on {ref} the same way, pads {names}"
            out.append(Finding("fail", rule, f"solderability {rule}: {what}. Fix: as above.", ref))
    return out


def judge(root: list, project: Path | None, fab: str | None) -> tuple[list[Finding], int]:
    rules = read_rules()
    board = read_board(root)
    joins = Relief(board, project)
    found = (
        relief(board, rules, joins)
        + tombstone(board, rules, joins)
        + web(board, rules, fab)
        + paste(board, rules)
    )
    more, order = vias(board, rules, fab, read_statement(project))
    return told(found + more), order


# ---------------------------------------------------------------- the gate and the command


def gate(project, strict: bool, fab: str | None) -> dict:
    """The DRC gate's part: red on a failure, and with --strict on what was not judged."""
    try:
        fab = fab or legend.fab_named(project.dir, project.name)
        found, order = judge(legend.read_file(project.pcb), project.dir, fab)
    except (ValueError, OSError) as exc:
        said = [f"solderability: not run: {exc}"]
        return {
            "red": True,
            "summary": "solderability: not run",
            "said": ", solderability: not run",
            "failures": said,
            "warnings": [],
        }
    fails = [f.line for f in found if f.status == "fail"]
    unjudged = [f.line for f in found if f.status != "fail"]
    summary = f"solderability: {len(fails)} fail, {len(unjudged)} not judged"
    if order:
        summary += f", {order} vias in pads to order filled and capped"
    return {
        "red": bool(fails) or (strict and bool(unjudged)),
        "summary": summary,
        # what the gate's own line adds: nothing on a board with nothing to say
        "said": f", {summary}" if found or order else "",
        "failures": fails + (unjudged if strict else []),
        "warnings": [] if strict else unjudged,
    }


def main(argv: list[str] | None = None) -> int:
    """0 held, 1 red, 2 refused. The gate's own words on 1 board, without KiCad."""
    ap = argparse.ArgumentParser(prog="solderability", description=__doc__.splitlines()[0])
    ap.add_argument("board", help="a .kicad_pcb")
    ap.add_argument("--fab", help="the fab's rule set in rules/, for this run")
    ap.add_argument("--strict", action="store_true", help="what was not judged fails too")
    args = ap.parse_args(argv)
    pcb = Path(args.board)
    try:
        fab = args.fab or legend.fab_named(pcb.parent, pcb.stem)
        found, order = judge(legend.read_file(pcb), pcb.parent, fab)
    except (ValueError, OSError) as exc:
        print(f"solderability: refused: {exc}")
        return 2
    for f in found:
        print(f"{f.status} {f.line}")
    fails = sum(f.status == "fail" for f in found)
    red = fails or (args.strict and found)
    filled = f", {order} vias in pads to order filled and capped" if order else ""
    print(f"SOLDERABILITY {'RED' if red else 'HELD'}: {fails} fail, {len(found) - fails} not judged{filled}")
    return 1 if red else 0


if __name__ == "__main__":
    sys.exit(main())
