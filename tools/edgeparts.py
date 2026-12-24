#!/usr/bin/env python3
"""edgeparts — copper and parts too near the board's edge, a V-cut, a mouse bite or a hole.

Read from the .kicad_pcb alone, whatever the project file's severities and minimums say:

    copper-edge    copper of any layer under the fab's published distance from Edge.Cuts
    copper-vcut    the same from a V-cut line
    copper-hole    copper over a hole with no plating, or under the fab's distance from its wall
    copper-bite    a track or a via too near a row of mouse-bite holes
    part-vcut      a part's body over a V-cut line or nearer it than the assembler states
    part-bite      a part's body too near a mouse bite
    part-edge      a part off the board, or its body over the edge. A 2-pad chip over the edge is a failure; a
                   side-entry connector or an antenna's module belongs there; any other part is not judged
                   until the project states why it does (a switch's lever)
    ceramic-vcut, ceramic-bite
                   a ceramic chip capacitor under its own, larger distance from a break line, and across
                   the line (not along it) inside the zone the capacitor makers name
    ceramic-hole   a ceramic chip capacitor in the zone round a screw hole that bends with the board

Each limit is in rules/edge-hole-parts.json with its document and place. A board that names its fab is held to
what that fab publishes; for what it does not publish, and for a board with no fab, to the least of the
fabs in the file.

What is read, and how:

    edge       Edge.Cuts: lines, arcs, circles, rectangles, polygons, curves, a footprint's own included
    V-cut      a straight line on a layer whose name, or a text on it, says V-cut, V-score or V-groove. It
               has to run across the whole board; one that does not is a failure of its own. A panel.json
               (a KiKit preset) with `cuts.type` vcuts makes each side of the board that meets another
               board or the frame a V-cut line
    mouse bite a row of 3 or more holes of 1 mm at most with no net, 1 mm at most between walls, by the edge
    screw hole a hole for a fastener: a footprint that is 1 hole and nothing else, or a circle on
               Edge.Cuts, FIXING_MM wide or more. A plated one whose footprint does not say MountingHole
               may be a wire's hole: not judged until the project states which
    ceramic    a 2-pad surface-mount part whose designator, footprint or value says capacitor, and whose
               name does not say tantalum, polymer, electrolytic or film
    body       the hull of the part's Fab drawing (its courtyard, then its pads, where it has none)

What cannot be read a project states once, in `edge-hole.json` beside the board, each with its reason:

    {"at_edge": {"SW1": "slide switch, its lever passes the edge"},
     "not_a_screw_hole": {"TP4": "a wire is soldered in it"},
     "soft_termination": {"C7": {"mpn": "GRJ188R61E106KE11", "document": "https://..."}}}

A statement the board contradicts is a failure. A part marked DNP or left out of the BOM is held too: its
lands are on the board, and the next order fits it. Standard library only; no engine.
"""

from __future__ import annotations

import csv
import json
import math
import re
from dataclasses import dataclass, field
from pathlib import Path

import legend
from kicadgen import atoms, child, children

ROOT = Path(__file__).resolve().parent.parent
RULES = ROOT / "rules" / "edge-hole-parts.json"
STATEMENT = "edge-hole.json"
# KiCad draws an arc of a fill as chords up to this far off it (board design settings, max_error 0.005 mm).
TOL = 0.005
CELL = 2.0  # mm, the grid the distances are looked up in; it bounds the work, not the result
# The smallest hole KiCad's MountingHole library draws, MountingHole_2.1mm (KiCad 10.0.8). A smaller hole is a
# screw's when its footprint says so.
FIXING_MM = 2.1
FIXING_MAX_MM = 8.0  # a round cutout wider than this is a window, not a screw's hole
BITE_MM = 1.0  # a mouse bite's widest hole, and the widest wall between 2 of a row (JLCPCB: 0.5 to 0.8 mm)
# "NO V-CUT, ROUTE ONLY" asks for none.
VCUT_RE = re.compile(
    r"^(?!.*\b(?:no|not|without)\b[^.]*v[\s._-]?cut).*(?<![a-z])v[\s._-]?(cut|scor|groov)",
    re.IGNORECASE | re.DOTALL,
)
CAP_VALUE_RE = re.compile(r"^\s*\d+([.,]\d+)?\s*([pnuµμ]F?\d*|mF)\b", re.IGNORECASE)
NOT_CERAMIC_RE = re.compile(
    r"tantal|polymer|electrolytic|film|supercap|\bCP_|CP_Elec|C_Elec|Capacitor_Tantalum", re.IGNORECASE
)
SCREW_RE = re.compile(r"mounting.?hole|screw|stand-?off|spacer", re.IGNORECASE)
# A part whose library says it belongs at the edge: a connector with a side entry, a module with an antenna.
AT_EDGE_RE = re.compile(
    r"^Connector|USB|RJ\d\d|HDMI|SMA_|BNC|receptacle|jack|microSD|RF_Module|antenna", re.IGNORECASE
)
CERAMIC_RE = re.compile(r"(^|[:_])C_\d{4}|Capacitor_SMD|MLCC|ceramic", re.IGNORECASE)
INDUCTOR_LIKE_RE = re.compile(r"(^|[:_])(R|L|D|LED|FB|F|Fuse|Diode)_", re.IGNORECASE)

Point = tuple[float, float]


@dataclass
class Shape:
    """A path of points and a radius round it: a track, a pad, a fill's outline, a hole, an edge."""

    path: list[Point]
    r: float = 0.0
    closed: bool = False  # its inside is part of it


@dataclass
class Copper:
    shape: Shape
    layer: str
    net: str
    what: str
    owner: str = ""  # the designator of the part it belongs to
    part: int = 0  # that footprint's identity: a panel holds a designator more than once


@dataclass
class Hole:
    shape: Shape
    d: float  # its smaller size
    where: Point
    what: str
    ref: str = ""
    net: str = ""
    plated: bool = False
    part: int = 0  # its footprint's identity, 0 for a circle on Edge.Cuts
    alone: bool = False  # the board's own, or the widest hole of a footprint with no second contact
    says: bool = False  # its footprint says it is a screw's


@dataclass
class Part:
    ref: str
    name: str  # library:footprint
    value: str
    side: str
    body: list[Point]
    axis: Point | None  # from pad 1 to pad 2 of a 2-pad part
    smd: bool
    said: str  # its name, value and descriptions, for what they say it is
    mpn: str
    x: float
    y: float

    @property
    def chip(self) -> bool:
        return self.axis is not None and self.smd

    @property
    def side_entry(self) -> bool:
        return bool(AT_EDGE_RE.search(self.said)) and "vertical" not in self.name.lower()

    @property
    def ceramic(self) -> bool:
        if not self.chip or NOT_CERAMIC_RE.search(self.said):
            return False
        other = INDUCTOR_LIKE_RE.search(self.name) or re.match(r"(L|FB)\d", self.ref)
        value = CAP_VALUE_RE.match(self.value)
        return bool(
            CERAMIC_RE.search(self.name)
            or (value and value.group(0).upper().endswith("F"))
            or (not other and (value or re.match(r"C\d", self.ref)))
        )


@dataclass
class Line:
    a: Point
    b: Point
    what: str


@dataclass
class Board:
    edges: list[Shape] = field(default_factory=list)
    copper: list[Copper] = field(default_factory=list)
    holes: list[Hole] = field(default_factory=list)
    parts: list[Part] = field(default_factory=list)
    vcuts: list[Line] = field(default_factory=list)
    short_vcuts: list[str] = field(default_factory=list)
    bites: list[list[Hole]] = field(default_factory=list)
    unfilled: list[str] = field(default_factory=list)
    rounds: list[tuple[Point, float, str]] = field(default_factory=list)  # circles on Edge.Cuts
    box: tuple[float, float, float, float] | None = None


# ---------------------------------------------------------------- geometry


def seg_point(p: Point, a: Point, b: Point) -> float:
    dx, dy = b[0] - a[0], b[1] - a[1]
    n = dx * dx + dy * dy
    t = 0.0 if n == 0 else max(0.0, min(1.0, ((p[0] - a[0]) * dx + (p[1] - a[1]) * dy) / n))
    return math.hypot(p[0] - a[0] - t * dx, p[1] - a[1] - t * dy)


def _side(o: Point, a: Point, b: Point) -> float:
    return (a[0] - o[0]) * (b[1] - o[1]) - (a[1] - o[1]) * (b[0] - o[0])


def seg_seg(a: Point, b: Point, c: Point, d: Point) -> float:
    if _side(a, b, c) * _side(a, b, d) < 0 and _side(c, d, a) * _side(c, d, b) < 0:
        return 0.0
    return min(seg_point(a, c, d), seg_point(b, c, d), seg_point(c, a, b), seg_point(d, a, b))


def within(p: Point, poly: list[Point]) -> bool:
    inside = False
    for (x0, y0), (x1, y1) in zip(poly, poly[1:] + poly[:1], strict=True):
        if (y0 > p[1]) != (y1 > p[1]) and p[0] < (x1 - x0) * (p[1] - y0) / (y1 - y0) + x0:
            inside = not inside
    return inside


def segments(s: Shape) -> list[tuple[Point, Point]]:
    if len(s.path) == 1:
        return [(s.path[0], s.path[0])]
    out = list(zip(s.path, s.path[1:], strict=False))
    if s.closed and s.path[0] != s.path[-1]:
        out.append((s.path[-1], s.path[0]))
    return out


def gap(a: Shape, b: Shape) -> float:
    """The distance between 2 shapes; 0 where they touch or 1 holds the other."""
    if (a.closed and within(b.path[0], a.path)) or (b.closed and within(a.path[0], b.path)):
        return 0.0
    least = min(seg_seg(*p, *q) for p in segments(a) for q in segments(b))
    return max(0.0, least - a.r - b.r)


def _pieces(a: Point, b: Point):
    n = max(1, math.ceil(math.dist(a, b) / CELL))
    pts = [(a[0] + (b[0] - a[0]) * i / n, a[1] + (b[1] - a[1]) * i / n) for i in range(n + 1)]
    return zip(pts, pts[1:], strict=False)


class Near:
    """Shapes looked up by place: which of them lie within `reach` of another shape, and how near."""

    def __init__(self, targets: list[Shape], reach: float) -> None:
        self.reach = reach
        self.cells: dict[tuple[int, int], list[tuple[int, Point, Point]]] = {}
        self.targets = targets
        for i, s in enumerate(targets):
            grow = reach + s.r + CELL / 2
            for a, b in segments(s):
                for p, q in _pieces(a, b):
                    x0, x1 = sorted((p[0], q[0]))
                    y0, y1 = sorted((p[1], q[1]))
                    for cx in range(math.floor((x0 - grow) / CELL), math.floor((x1 + grow) / CELL) + 1):
                        for cy in range(math.floor((y0 - grow) / CELL), math.floor((y1 + grow) / CELL) + 1):
                            self.cells.setdefault((cx, cy), []).append((i, p, q))

    def of(self, s: Shape) -> dict[int, tuple[float, Point]]:
        """Each target nearer `s` than the reach: its number, the distance and the place on `s`."""
        out: dict[int, tuple[float, Point]] = {}
        # A track or a round pad wider than the cell reaches past the cell its middle lies in.
        wide = math.ceil(s.r / CELL)
        cells = self.cells
        for a, b in segments(s):
            if not wide and abs(b[0] - a[0]) + abs(b[1] - a[1]) < CELL:  # a fill's outline is mostly these
                if (int((a[0] + b[0]) / 2 // CELL), int((a[1] + b[1]) / 2 // CELL)) not in cells:
                    continue
            for p, q in _pieces(a, b):
                mx, my = (p[0] + q[0]) / 2, (p[1] + q[1]) / 2
                kx, ky = math.floor(mx / CELL), math.floor(my / CELL)
                for ix in range(kx - wide, kx + wide + 1):
                    for iy in range(ky - wide, ky + wide + 1):
                        for i, c, d in self.cells.get((ix, iy), ()):
                            g = max(0.0, seg_seg(p, q, c, d) - s.r - self.targets[i].r)
                            if g < self.reach and (i not in out or g < out[i][0]):
                                out[i] = (g, (mx, my))
        if s.closed:
            xs, ys = [p[0] for p in s.path], [p[1] for p in s.path]
            box = (min(xs), min(ys), max(xs), max(ys))
            for i, t in enumerate(self.targets):
                x, y = t.path[0]
                if box[0] < x < box[2] and box[1] < y < box[3] and out.get(i, (1,))[0] > 0:
                    if within((x, y), s.path):
                        out[i] = (0.0, (x, y))
        return out


# ---------------------------------------------------------------- the board


def _net(node, names: dict[str, str]) -> str:
    found = child(node, "net")
    a = [str(v) for v in atoms(found)] if found else []
    return "" if not a else a[1] if len(a) > 1 else names.get(a[0], a[0])


def _stroke(node) -> float:
    w = child(node, "width") or child(child(node, "stroke") or ["stroke"], "width")
    return legend._f(w)


def _drawn(node, place) -> Shape | None:
    """A drawn line, arc, circle, rectangle, polygon or curve as a shape; a filled one holds its inside."""
    path = [place(p) for p in legend._path(node)]
    if not path:
        return None
    fill = child(node, "fill")
    full = fill is not None and str((atoms(fill) or ["no"])[0]) not in ("no", "none")
    full = full or str(node[0]).endswith("_poly") and fill is None
    return Shape(path, _stroke(node) / 2, full)


def _pad_shape(pad, cx: float, cy: float, angle: float) -> list[Shape]:
    kind = str(pad[3])
    w, h = legend._xy(child(pad, "size")) if child(pad, "size") else (0.0, 0.0)
    drill = child(pad, "drill")
    off = child(drill, "offset") if drill is not None else None
    ox, oy = legend._xy(off) if off is not None else (0.0, 0.0)

    def at(x: float, y: float) -> Point:
        return legend.to_board(cx, cy, angle, x + ox, y + oy)

    def bar(w: float, h: float, r: float, closed: bool) -> Shape:
        x, y = w / 2 - r, h / 2 - r
        return Shape([at(-x, -y), at(x, -y), at(x, y), at(-x, y)], r, closed)

    if kind == "custom":
        anchor = str((atoms(child(child(pad, "options") or ["options"], "anchor") or ["", "circle"]))[0])
        out = [Shape([at(0, 0)], min(w, h) / 2)] if anchor == "circle" else [bar(w, h, 0.0, True)]
        for prim in (child(pad, "primitives") or ["primitives"])[1:]:
            if isinstance(prim, list) and (s := _drawn(prim, lambda p: at(*p))) is not None:
                out.append(s)
        return out
    if kind in ("circle", "oval"):
        r = min(w, h) / 2
        x, y = w / 2 - r, h / 2 - r
        return [Shape([at(-x, -y), at(x, y)] if x or y else [at(0, 0)], r)]
    ratio = child(pad, "roundrect_rratio")
    r = legend._f(ratio) * min(w, h) if kind == "roundrect" and ratio is not None else 0.0
    return [bar(w, h, min(r, min(w, h) / 2 - 1e-6), True)]


def _copper_layers(node, copper: list[str]) -> list[str]:
    said = child(node, "layers") or child(node, "layer")
    names = [str(a) for a in atoms(said)] if said else []
    if "*.Cu" in names:
        return copper
    out = [n for n in names if n.endswith(".Cu")]
    if "F&B.Cu" in names:
        out += ["F.Cu", "B.Cu"]
    if node[0] == "via" and len(out) == 2 and set(out) <= set(copper):
        i, j = sorted(copper.index(n) for n in out)
        out = copper[i : j + 1]
    return out


def read_board(root: list) -> Board:
    board = Board()
    names = {
        str(n[1]): str(n[2]) for n in children(root, "net") if len(n) > 2
    }  # KiCad 9 numbers its nets; 10 writes the name in place
    table = child(root, "layers") or ["layers"]
    copper = [str(n[1]) for n in table[1:] if isinstance(n, list) and str(n[1]).endswith(".Cu")]
    # F.Cu, the inner layers in their order, B.Cu: KiCad 9 and 10 list B.Cu second.
    copper.sort(
        key=lambda n: (
            (0, 0) if n == "F.Cu" else (2, 0) if n == "B.Cu" else (1, int(re.sub(r"\D", "", n) or 0))
        )
    )
    called = {
        str(n[1]): str(n[3])
        for n in table[1:]
        if isinstance(n, list) and len(n) > 3 and VCUT_RE.search(str(n[3]))
    }
    vlayers = {layer: f'layer "{name}"' for layer, name in called.items()}
    zones = filled = 0
    lines: list[tuple[str, Point, Point]] = []

    def whole(p: Point) -> Point:
        return p

    def drawn(node, place, net: str, what: str, owner: str = "") -> None:
        layer = legend._layer(node)
        head = str(node[0])
        shape = None
        if head[3:] in ("line", "arc", "circle", "rect", "poly", "curve"):
            shape = _drawn(node, place)
        if shape is None:
            return
        if layer == "Edge.Cuts":
            c = child(node, "center")
            if head.endswith("circle") and c is not None:
                r = math.dist(legend._xy(c), legend._xy(child(node, "end")))
                at = place(legend._xy(c))
                board.rounds.append((at, r, owner))
            else:
                board.edges.append(Shape(shape.path, 0.0, False))
        elif layer.endswith(".Cu"):
            board.copper.append(Copper(shape, layer, net, what, owner))
        elif head.endswith("line"):
            lines.append((layer, shape.path[0], shape.path[1]))

    for node in root[1:]:
        if not isinstance(node, list) or not node:
            continue
        head = str(node[0])
        if head == "gr_text":
            if VCUT_RE.search(str(node[1])):
                vlayers.setdefault(legend._layer(node), f'text "{node[1]}"')
        elif head.startswith("gr_"):
            drawn(node, whole, _net(node, names), head.replace("gr_", "copper ", 1))
        elif head == "segment" or head == "arc":
            get = {h: legend._xy(child(node, h)) for h in ("start", "mid", "end") if child(node, h)}
            path = (
                [get["start"], get["end"]]
                if head == "segment"
                else legend._three(*(get[h] for h in ("start", "mid", "end")))
            )
            board.copper.append(
                Copper(
                    Shape(path, legend._f(child(node, "width")) / 2),
                    legend._layer(node),
                    _net(node, names),
                    "track",
                )
            )
        elif head == "via":
            at, d = legend._xy(child(node, "at")), legend._f(child(node, "size"))
            for layer in _copper_layers(node, copper):
                board.copper.append(Copper(Shape([at], d / 2), layer, _net(node, names), "via"))
        elif head == "zone":
            if child(node, "keepout") is not None:
                continue
            zones += 1
            net = str((atoms(child(node, "net_name") or ["", ""]) or [""])[0]) or _net(node, names)
            for fill in children(node, "filled_polygon"):
                pts = [legend._xy(p) for p in children(child(fill, "pts") or ["pts"], "xy")]
                if len(pts) > 2:
                    filled += 1
                    board.copper.append(Copper(Shape(pts, 0.0, True), legend._layer(fill), net, "pour"))
        elif head == "footprint":
            _footprint(board, node, names, copper, drawn, vlayers)
    if zones and not filled:
        board.unfilled.append(f"{zones} pour{'s' if zones > 1 else ''}, none of them filled in the file")
    pts = [p for s in board.edges for p in s.path]
    pts += [(c[0] + dx, c[1] + dy) for c, r, _ in board.rounds for dx in (-r, r) for dy in (-r, r)]
    if pts:
        xs, ys = [p[0] for p in pts], [p[1] for p in pts]
        board.box = (min(xs), min(ys), max(xs), max(ys))
    _rounds(board)
    _vcuts(board, lines, vlayers)
    _bites(board)
    return board


def _rounds(board: Board) -> None:
    """A circle on Edge.Cuts is a round hole, or the outline of a round board or of a round window."""
    for at, r, owner in board.rounds:
        x0, y0, x1, y1 = board.box
        outer = (
            at[0] - r <= x0 + 1e-6
            or at[0] + r >= x1 - 1e-6
            or at[1] - r <= y0 + 1e-6
            or at[1] + r >= y1 - 1e-6
        )
        if outer or 2 * r > FIXING_MAX_MM:
            board.edges.append(Shape(legend._arc(*at, r, 0.0, 2 * math.pi)))
            continue
        board.edges.append(Shape([at], r))
        board.holes.append(
            Hole(board.edges[-1], 2 * r, at, f"the {2 * r:g} mm circle on Edge.Cuts", owner, alone=True)
        )


def _footprint(board: Board, node, names, copper, drawn, vlayers) -> None:
    props = {str(p[1]): str(p[2]) for p in children(node, "property") if len(p) > 2}
    ref, name = props.get("Reference", ""), str(node[1])
    at = legend._numbers(node, "at", f"footprint {ref or name}")
    fx, fy, rot = at[0], at[1], at[2] if len(at) > 2 else 0.0

    def place(p: Point) -> Point:
        return legend.to_board(fx, fy, rot, *p)

    layers: dict[str, list[Point]] = {}
    for item in node[1:]:
        if not isinstance(item, list) or not str(item[0]).startswith("fp_"):
            continue
        if item[0] == "fp_text":
            if VCUT_RE.search(str(item[2])):
                vlayers.setdefault(legend._layer(item), f'text "{item[2]}" of {ref}')
            continue
        drawn(item, place, "", f"copper drawn in {ref}", ref)
        key = legend._layer(item)[2:]
        layers.setdefault(key, []).extend(place(p) for p in legend._path(item))
    pads = children(node, "pad")
    more = [props.get(k, "") for k in ("Description", "ki_description", "ki_keywords", "Dielectric")]
    descr = [str(a) for h in ("descr", "tags") for a in atoms(child(node, h) or [h])]
    said = " ".join([name, props.get("Value", ""), *more, *descr])
    screw = bool(SCREW_RE.search(said) or re.match(r"(H|MH)\d", ref))
    first = len(board.holes)
    middle: dict[str, list[Point]] = {}
    corners: list[Point] = []
    smd = bool(pads)
    for pad in pads:
        number, kind = str(pad[1]), str(pad[2])
        pat = legend._numbers(pad, "at", f"{ref} pad {number}")
        cx, cy = place((pat[0], pat[1]))
        angle = pat[2] if len(pat) > 2 else 0.0
        net = _net(pad, names)
        shapes = _pad_shape(pad, cx, cy, angle)
        smd = smd and kind == "smd"
        w, h = legend._xy(child(pad, "size")) if child(pad, "size") else (0.0, 0.0)
        drill = child(pad, "drill")
        size = [float(a) for a in atoms(drill) if str(a) != "oval"] if drill is not None else []
        bare = False
        if size and size[0] > 0 and kind in ("thru_hole", "np_thru_hole"):
            dw, dh = size[0], size[1] if len(size) > 1 else size[0]
            r = min(dw, dh) / 2
            x, y = dw / 2 - r, dh / 2 - r
            path = [legend.to_board(cx, cy, angle, -x, -y), legend.to_board(cx, cy, angle, x, y)]
            board.holes.append(
                Hole(
                    Shape(path if x or y else [(cx, cy)], r),
                    2 * r,
                    (cx, cy),
                    f"the {2 * r:g} mm hole of {ref or name}" + (f" pad {number}" if number else ""),
                    ref,
                    net,
                    kind == "thru_hole",
                    id(node),
                    says=screw,
                )
            )
            bare = kind == "np_thru_hole" and w <= dw and h <= dh
        # A half hole on the edge is plated through; the property on any other pad excuses nothing.
        half = any(str(a) == "pad_prop_castellated" for a in atoms(child(pad, "property") or ["property"]))
        if half and kind == "thru_hole":
            continue
        on = [] if bare else _copper_layers(pad, copper)
        if on:
            middle.setdefault(number, []).append((cx, cy))
        for s in shapes:
            corners += [(p[0] + dx, p[1] + dy) for p in s.path for dx in (-s.r, s.r) for dy in (-s.r, s.r)]
            for layer in on:
                board.copper.append(Copper(s, layer, net, f"pad {number} of {ref or name}", ref, id(node)))
    if len(board.holes) > first and (screw or len({str(p[1]) for p in pads}) == 1):
        max(board.holes[first:], key=lambda h: h.d).alone = True
    # A 2-pad part: 2 pads with numbers of their own, or 2 with 1.
    ends = [p for v in middle.values() for p in v]
    axis = (ends[1][0] - ends[0][0], ends[1][1] - ends[0][1]) if len(ends) == 2 else None
    # A courtyard stands off the body, so a footprint with 1 contact and no body (a test point) is its pad.
    body = layers.get("Fab") or (layers.get("CrtYd") if len(middle) > 1 else None) or corners
    hull = legend._hull(body) if body else []
    if not hull or not ends:
        return
    board.parts.append(
        Part(
            ref or name,
            name,
            props.get("Value", ""),
            legend._layer(node)[:1],
            hull,
            axis,
            smd,
            said,
            next(
                (
                    v
                    for k, v in props.items()
                    if k.upper() in ("MPN", "PART NUMBER", "MANUFACTURER PART NUMBER")
                ),
                "",
            ),
            fx,
            fy,
        )
    )


def _vcuts(board: Board, lines, vlayers: dict[str, str]) -> None:
    """The straight lines of each layer that says V-cut: held as break lines, or named where they do not
    run across the board (a V-cut's cutter runs from side to side)."""
    if board.box is None:
        return
    x0, y0, x1, y1 = board.box
    seen = set()
    for layer, a, b in lines:
        if layer not in vlayers or math.dist(a, b) < 1.0:
            continue
        level, upright = abs(a[1] - b[1]) < 0.01, abs(a[0] - b[0]) < 0.01
        place = f"y {a[1]:g}" if level else f"x {a[0]:g}"
        what = f"the V-cut line at {place} on {layer} ({vlayers[layer]})"
        across = (level and min(a[0], b[0]) <= x0 + 0.5 and max(a[0], b[0]) >= x1 - 0.5) or (
            upright and min(a[1], b[1]) <= y0 + 0.5 and max(a[1], b[1]) >= y1 - 0.5
        )
        if across:
            seen.add(layer)
            board.vcuts.append(Line(a, b, what))
        else:
            board.short_vcuts.append(
                f"a line on {layer} ({vlayers[layer]}) from ({a[0]:g}, {a[1]:g}) to ({b[0]:g}, {b[1]:g}) mm"
            )
    # A layer with a line across the board holds the V-cuts; its short lines are its arrows and frames.
    board.short_vcuts = [] if seen else board.short_vcuts
    for layer, why in vlayers.items():
        if layer not in seen and not any(f" {layer} (" in s for s in board.short_vcuts):
            board.short_vcuts.append(f"no line at all on {layer} ({why})")


def _bites(board: Board) -> None:
    """Rows of 3 or more small holes with no net by the edge: where a tab breaks."""
    small = [h for h in board.holes if h.d <= BITE_MM + 1e-6 and not h.net]
    if len(small) < 3:
        return
    near = Near(board.edges, BITE_MM)
    small = [h for h in small if any(board.edges[i] is not h.shape for i in near.of(h.shape))]
    left = set(range(len(small)))
    while left:
        group, todo = [], [left.pop()]
        while todo:
            i = todo.pop()
            group.append(i)
            for j in sorted(left):
                if math.dist(small[i].where, small[j].where) - (small[i].d + small[j].d) / 2 <= BITE_MM:
                    left.discard(j)
                    todo.append(j)
        if len(group) >= 3:
            board.bites.append([small[i] for i in group])


# ---------------------------------------------------------------- the limits and the statement


@dataclass
class Limit:
    mm: float
    source: str
    whose: str


class Limits:
    """rules/edge-hole-parts.json, for the board's fab: `get(rule)` is the fab's own number, or the least of
    those published where the fab gives none or the board names none."""

    def __init__(self, fab: str | None, path: Path = RULES) -> None:
        self.data = json.loads(path.read_text(encoding="utf-8"))
        self.fab = Path(fab).stem if fab else None
        self.own: Limit | None = None
        dru = Path(fab) if fab and Path(fab).suffix == ".kicad_dru" else None
        if dru is not None and dru.is_file():  # a rule set from elsewhere, the project's own copy
            found = re.findall(
                r"\(constraint edge_clearance \(min ([\d.]+)mm\)\)", dru.read_text(encoding="utf-8")
            )
            if found:
                self.own = Limit(
                    max(map(float, found)), f"{dru.name}, its rule edge_clearance", "the project's fab rules"
                )

    def get(self, rule: str) -> Limit:
        if rule == "copper-edge" and self.own is not None:
            return self.own
        rows = self.data["limits"][rule]["published"]
        own = [r for r in rows if r["by"] == self.fab]
        row = own[0] if own else min(rows, key=lambda r: r["mm"])
        doc = self.data["documents"][row["document"]]
        whose = row["by"] if own or len(rows) == 1 else f"{row['by']}, the least published"
        return Limit(
            float(row["mm"]),
            f'{doc["title"]}, {row["where"]}: "{row["says"]}"; {doc["url"]}, read {doc["read"]}',
            whose,
        )

    def fix(self, rule: str) -> str:
        return self.data["limits"][rule]["fix"]


def read_statement(folder: Path) -> tuple[dict, list[str]]:
    path = folder / STATEMENT
    empty = {"at_edge": {}, "not_a_screw_hole": {}, "soft_termination": {}}
    if not path.is_file():
        return empty, []
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        return empty, [f"edge-hole statement: {path.name}: {exc}"]
    if not isinstance(data, dict):
        return empty, [f"edge-hole statement: {path.name}: an object of {', '.join(empty)} is asked"]
    bad = [
        f"edge-hole statement: {path.name}: {k!r} is not one of {', '.join(empty)}"
        for k in data
        if k not in empty
    ]
    out = dict(empty)
    for key in ("at_edge", "not_a_screw_hole", "soft_termination"):
        rows = data.get(key, {})
        if not isinstance(rows, dict):
            bad.append(f"edge-hole statement: {path.name}: {key} is an object, designator to reason")
            continue
        kept = {}
        for ref, why in rows.items():
            if key == "soft_termination":
                ok = isinstance(why, dict) and all(str(why.get(k, "")).strip() for k in ("mpn", "document"))
                want = "its `mpn` and the `document` that says its terminations are soft"
            else:
                ok, want = isinstance(why, str) and len(why.split()) >= 2, "a reason in words"
            if ok:
                kept[ref] = why
            else:
                bad.append(f"edge-hole statement: {path.name}: {key} of {ref} needs {want}")
        out[key] = kept
    return out, bad


def panel_vcuts(folder: Path, box) -> tuple[list[Line], list[str]]:
    """The sides of the board a KiKit preset cuts with V-cuts: each side that meets another board of the
    grid or the panel's frame."""
    path = folder / "panel.json"
    if box is None or not path.is_file():
        return [], []
    try:
        preset = json.loads(path.read_text(encoding="utf-8"))
        cuts, layout, framing = (preset.get(k) or {} for k in ("cuts", "layout", "framing"))
        if cuts.get("type") != "vcuts":
            return [], []
        frame = str(framing.get("type", "none"))
        turned = round(float(re.sub(r"[^\d.-]", "", str(layout.get("rotation", 0))) or 0)) % 180 == 90
        wide = int(layout.get("cols", 1)) > 1 or frame in ("railslr", "frame", "tightframe")
        high = int(layout.get("rows", 1)) > 1 or frame in ("railstb", "frame", "tightframe")
    except (OSError, ValueError, AttributeError) as exc:
        return [], [f"edge-hole not judged: panel.json: {exc}"]
    if turned:
        wide, high = high, wide
    x0, y0, x1, y1 = box
    out = []
    if wide:
        out += [
            Line((x, y0), (x, y1), f"the V-cut on the board's {n} side (panel.json, cuts vcuts)")
            for x, n in ((x0, "left"), (x1, "right"))
        ]
    if high:
        out += [
            Line((x0, y), (x1, y), f"the V-cut on the board's {n} side (panel.json, cuts vcuts)")
            for y, n in ((y0, "top"), (y1, "bottom"))
        ]
    return out, []


# ---------------------------------------------------------------- the judgement


@dataclass
class Finding:
    rule: str
    status: str  # fail | not judged
    line: str


def _at(p: Point) -> str:
    return f"({p[0]:.3f}, {p[1]:.3f}) mm".replace(".000", "")


def across(axis: Point, a: Point, b: Point) -> bool:
    """A part whose 2 ends lie across a line more than along it."""
    dx, dy = b[0] - a[0], b[1] - a[1]
    along = abs(axis[0] * dx + axis[1] * dy)
    return abs(axis[0] * dy - axis[1] * dx) > along + 1e-6


def judge(board: Board, limits: Limits, stated: dict | None = None, name: str = "") -> list[Finding]:
    stated = stated or {"at_edge": {}, "not_a_screw_hole": {}, "soft_termination": {}}
    out: list[Finding] = []
    head = f"{name}: " if name else ""

    def fail(rule: str, said: str, limit: Limit | None = None, fix: str = "") -> None:
        why = f"; at least {limit.mm:g} mm is asked ({limit.whose}: {limit.source})" if limit else ""
        fix = fix or (limits.fix(rule) if rule in limits.data["limits"] else "")
        out.append(Finding(rule, "fail", f"edge-hole {rule}: {head}{said}{why}. Fix: {fix}"))

    def unjudged(rule: str, said: str) -> None:
        out.append(Finding(rule, "not judged", f"edge-hole not judged: {rule}: {head}{said}"))

    if not board.edges:
        unjudged("copper-edge", "the board has no outline on Edge.Cuts. Fix: draw it")
    for said in board.unfilled:
        unjudged("copper-edge", f"{said}: their copper is not known. Fix: fill the zones and save the board")
    for said in board.short_vcuts:
        fail(
            "vcut-line",
            f"{said} says V-cut and no straight line on it runs from one side of the board to the other",
            fix=limits.data["vcut_line"]["fix"] + f" ({limits.data['vcut_line']['where']})",
        )

    # A 2-pad chip has no business at the edge: a statement for one fails below and excuses nothing.
    at_edge = {p.ref for p in board.parts if p.ref in stated["at_edge"] and not p.chip}
    # Copper: the least distance of each net on each layer to the edge, a V-cut, a bare hole, a bite.
    vshapes = [Shape([v.a, v.b]) for v in board.vcuts]
    bare = [h for h in board.holes if not h.plated and h.part]
    bites = [(h, row) for row in board.bites for h in row]
    bite_ids = {id(h) for h, _ in bites}
    targets = (
        (
            "copper-edge",
            board.edges,
            [f"the board's edge{'' if s.closed or s.r == 0 else ' (a round cutout)'}" for s in board.edges],
        ),
        ("copper-vcut", vshapes, [v.what for v in board.vcuts]),
        ("copper-hole", [h.shape for h in bare], [f"{h.what} at {_at(h.where)}" for h in bare]),
        (
            "copper-bite",
            [h.shape for h, _ in bites],
            [f"the mouse bite at {_at(row[0].where)}" for _, row in bites],
        ),
    )
    for rule, shapes, names in targets:
        if not shapes:
            continue
        limit = limits.get(rule)
        near = Near(shapes, limit.mm - TOL)
        worst: dict[tuple, tuple[float, Point, str]] = {}
        for c in board.copper:
            # The assembler's number is for traces; a pour is held to the edge, a pad by its part.
            if rule == "copper-bite" and c.what not in ("track", "via"):
                continue
            for i, (g, p) in near.of(c.shape).items():
                if rule == "copper-hole" and bare[i].part == c.part and c.part:
                    continue  # the maker's own land pattern round its own peg or port
                if rule == "copper-edge" and c.owner in at_edge:
                    continue
                key = (names[i], c.net or c.what, c.layer)
                if key not in worst or g < worst[key][0]:
                    worst[key] = (g, p, c.what)
        # 1 line for each net and target, its layers joined.
        joined: dict[tuple, list] = {}
        for (target, net, layer), (g, p, what) in sorted(
            worst.items(), key=lambda kv: (kv[0][0], kv[0][1], kv[1][0], kv[0][2])
        ):
            joined.setdefault((target, net), []).append((g, p, what, layer))
        for (target, net), rows in joined.items():
            g, p, what, _ = min(rows)
            of = f" of net {net}" if net and net != what else ""
            on = ", ".join(dict.fromkeys(r[3] for r in rows))
            fail(
                rule,
                f"{what}{of} on {on} near {_at(p)} is {g:.3f} mm from {target}",
                limit,
            )

    # Parts.
    fixing = []
    zone = limits.get("ceramic-hole")
    for h in board.holes:
        if not h.alone or id(h) in bite_ids:
            continue
        if not h.says and not FIXING_MM - 1e-6 <= h.d <= FIXING_MAX_MM:
            continue
        if h.ref and h.ref in stated["not_a_screw_hole"]:
            if h.says or not h.plated:
                why = "its footprint says it is one" if h.says else "it has no plating, so it holds no wire"
                fail(
                    "statement",
                    f"{STATEMENT} says {h.ref} is no screw hole, and {why}",
                    fix=f"take {h.ref} out of not_a_screw_hole",
                )
                fixing.append(h)
        elif h.plated and not h.says:
            by = [
                p.ref for p in board.parts if p.ceramic and gap(Shape(p.body, 0.0, True), h.shape) < zone.mm
            ]
            if by:
                unjudged(
                    "ceramic-hole",
                    f"{h.what} at {_at(h.where)} may be a screw's or a wire's, and {', '.join(by)} stands "
                    f"within {zone.mm:g} mm of it. Fix: name its footprint MountingHole, or state it in "
                    f"{STATEMENT} under not_a_screw_hole with the reason",
                )
        else:
            fixing.append(h)

    edge_near = Near(board.edges, 1e-6)
    for part in board.parts:
        body = Shape(part.body, 0.0, True)
        kind = "ceramic capacitor" if part.ceramic else "part"
        who = (
            f"{kind} {part.ref} ({part.name.rpartition(':')[2]}) at {_at((part.x, part.y))} on {part.side}.Cu"
        )
        soft = part.ceramic and _soft(part, stated["soft_termination"], fail)
        for v in board.vcuts:
            g = gap(body, Shape([v.a, v.b]))
            rule = "ceramic-vcut" if part.ceramic and not soft else "part-vcut"
            if g < limits.get(rule).mm - TOL:
                fail(rule, f"{who} is {g:.3f} mm from {v.what}", limits.get(rule))
            elif (
                rule == "ceramic-vcut"
                and g < limits.get("ceramic-zone").mm - TOL
                and across(part.axis, v.a, v.b)
            ):
                fail(
                    "ceramic-zone",
                    f"{who} stands across {v.what}, {g:.3f} mm from it",
                    limits.get("ceramic-zone"),
                )
        for row in board.bites:
            g = min(gap(body, h.shape) for h in row)
            rule = "ceramic-bite" if part.ceramic and not soft else "part-bite"
            if g < limits.get(rule).mm - TOL:
                fail(
                    rule, f"{who} is {g:.3f} mm from the mouse bite at {_at(row[0].where)}", limits.get(rule)
                )
        if part.ceramic and not soft:
            for h in fixing:
                g = gap(body, h.shape)
                if g < limits.get("ceramic-hole").mm - TOL:
                    fail(
                        "ceramic-hole",
                        f"{who} is {g:.3f} mm from {h.what} at {_at(h.where)}, a screw's",
                        limits.get("ceramic-hole"),
                    )
        if part.ref in stated["at_edge"]:
            if part.chip:
                fail(
                    "statement",
                    f"{STATEMENT} says {part.ref} belongs at the edge, and it is a 2-pad chip",
                    fix=f"take {part.ref} out of at_edge and move it inside",
                )
            else:
                continue
        over = _over(board, part, edge_near)
        if not over or (part.side_entry and over != "off the board"):
            continue
        if part.chip or over == "off the board":
            fail("part-edge", f"{who} lies {over}", fix=limits.data["part_edge"]["fix"])
        else:
            unjudged(
                "part-edge",
                f"{who} lies {over}. Fix: move it inside, or state in {STATEMENT} under at_edge why it "
                "belongs there (a switch's lever, a display's tail)",
            )
    known = {p.ref for p in board.parts} | {h.ref for h in board.holes}
    for key, rows in stated.items():
        for ref in rows:
            if ref not in known:
                fail(
                    "statement",
                    f"{STATEMENT} names {ref} under {key}, and the board has no such part",
                    fix="take it out or correct the designator",
                )
    return out


def _over(board: Board, part: Part, near: Near) -> str:
    """Where the body lies when it is not inside: over the edge by more than 0.01 mm, or off the board."""
    cx = sum(p[0] for p in part.body) / len(part.body)
    cy = sum(p[1] for p in part.body) / len(part.body)
    shrunk = []
    for x, y in part.body:
        k = max(0.0, 1 - 0.01 / (math.hypot(x - cx, y - cy) or 1.0))
        shrunk.append((cx + (x - cx) * k, cy + (y - cy) * k))

    # Clear of every edge, so wholly on the board or wholly off it: a ray from it crosses the edge an odd
    # number of times when it is on the board.
    def on(x: float, y: float) -> bool:
        crossed = 0
        for s in board.edges:
            for (x0, y0), (x1, y1) in segments(s):
                if (y0 > y) != (y1 > y) and x < (x1 - x0) * (y - y0) / (y1 - y0) + x0:
                    crossed += 1
        return bool(crossed % 2)

    # By its corners: a part that bridges a slot, or whose lands stand round one, has each of them on the
    # board. A part with none on it lies off the board, unless the edge runs through it.
    held = [on(*p) for p in shrunk] if board.box else [True]
    if all(held):
        return ""
    return "over the board's edge" if any(held) or near.of(Shape(shrunk)) else "off the board"


def _soft(part: Part, rows: dict, fail) -> bool:
    """A capacitor stated to have soft terminations; the statement must name the part the board carries."""
    row = rows.get(part.ref)
    if row is None:
        return False
    if part.mpn != str(row["mpn"]):
        fail(
            "statement",
            f"{STATEMENT} says {part.ref} is {row['mpn']}, and the board's {part.ref} is "
            + (part.mpn or "a part with no MPN on the board and none in parts.csv"),
            fix="name the part the board carries, or take the statement out",
        )
        return False
    return True


# ---------------------------------------------------------------- the gates


def plain_edge(board: Board, limits: Limits) -> str:
    """The ceramic capacitors in the makers' zone of a plain edge. No failure: with no V-cut and no tab in
    the files the edge is routed, and a router does not bend the board; the makers' distance is for an edge
    that is broken off. Named, because a panel made by the fab's own hand is not in the files."""
    zone = limits.get("ceramic-zone").mm
    near = Near(board.edges, zone - TOL)
    refs = [p.ref for p in board.parts if p.ceramic and near.of(Shape(p.body, 0.0, True))]
    if not refs or board.vcuts or board.bites:
        return ""
    return (
        f"edge-hole: {len(refs)} ceramic capacitors stand within {zone:g} mm of the edge "
        f"({', '.join(refs)}): held for a routed edge only. A panel the "
        "fab or the assembler draws is not in these files: ask for routed "
        "slots by them, or add panel.json and run the gates again"
    )


def gate(project, strict: bool, fab: str | None) -> dict:
    """The DRC gate's part: the project's board, its statement and the V-cuts its panel.json asks for."""
    try:
        limits = Limits(fab or legend.fab_named(project.dir, project.name))
        board = load(project.pcb, project.dir)
        stated, bad = read_statement(project.dir)
        lines, unread = panel_vcuts(project.dir, board.box)
        board.vcuts += lines
        found = judge(board, limits, stated)
        note = plain_edge(board, limits)
    except (ValueError, OSError) as exc:
        return {
            "red": True,
            "summary": ", edge-hole: not run",
            "failures": [f"edge-hole: not run: {exc}"],
            "warnings": [],
        }
    fails = bad + [f.line for f in found if f.status == "fail"]
    unjudged = unread + [f.line for f in found if f.status != "fail"]
    return {
        "red": bool(fails) or (strict and bool(unjudged)),
        # Said only when there is something to say: a board that holds keeps the summary it had.
        "summary": f", edge-hole: {len(fails)} fail, {len(unjudged)} not judged" if fails or unjudged else "",
        "failures": fails + (unjudged if strict else []),
        "warnings": [] if strict else unjudged,
        "note": note,
        "read": {
            "vcuts": len(board.vcuts),
            "mouse_bites": len(board.bites),
            "ceramics": sum(p.ceramic for p in board.parts),
        },
    }


def load(pcb: Path, folder: Path) -> Board:
    """The board, each part with no MPN of its own given the one the project's parts.csv holds for its value
    and footprint."""
    try:
        board = read_board(legend.read_file(pcb))
    except legend.Refusal as exc:
        raise exc if str(exc).startswith(f"{pcb}: ") else legend.Refusal(f"{pcb}: {exc}") from exc
    if (folder / "parts.csv").is_file():
        with (folder / "parts.csv").open(encoding="utf-8", newline="") as file:
            rows = {(r.get("Value"), r.get("Footprint")): r.get("MPN") or "" for r in csv.DictReader(file)}
        for part in board.parts:
            part.mpn = part.mpn or rows.get((part.value, part.name), "")
    return board


def panel_lines(pcb: Path, project_dir: Path, name: str) -> list[str]:
    """The EXPORT gate's part: the panel KiKit made, whose V-cuts and mouse bites are drawn in it. What is
    wrong with the board by itself the DRC gate has said; these are the failures the panel adds."""
    board = load(pcb, project_dir)
    stated, _ = read_statement(project_dir)
    found = judge(board, Limits(legend.fab_named(project_dir, name)), stated, f"panel {pcb.name}")
    added = (
        "copper-vcut",
        "copper-bite",
        "part-vcut",
        "part-bite",
        "ceramic-vcut",
        "ceramic-zone",
        "ceramic-bite",
        "vcut-line",
    )
    return [f.line for f in found if f.status == "fail" and f.rule in added]
