#!/usr/bin/env python3
"""reglayout — a switching regulator laid out as its maker says (the check `regulator-layout`).

Every board is read, with nothing declared. A regulator is found where an inductor meets a switching pin:
a pin the schematic's symbol names so (SW, LX, L1, PH ...), one `rules/regulators/layout.json` names for
its part, or a transistor beside a rectifier or a second transistor. Its input pin, ground, feedback,
input capacitor, free-wheel diode and output follow from the netlist. Then the copper is measured: the hot
loop (input capacitor, switch, diode) short and on the regulator's own face, the ground side of it, the
feedback trace clear of the inductor and the switch node, the sense taken at the output capacitor, and the
switch node no larger than the pads it joins.

The makers' notes give no distance for `as close as possible`. The check holds what the board's own parts
say: a gap that takes a 2nd part of the smaller one's size, courtyard and all, is not that. Where the
netlist cannot say whether an inductor is a regulator's, the project says it once in
`power.json`, under "regulator-layout"; until then the line is `not judged`, which fails under --strict.
Standard library only.
"""

from __future__ import annotations

import argparse
import heapq
import json
import math
import re
import sys
from dataclasses import dataclass, field
from pathlib import Path

import boardrules
import kicadgen
import powerfile
import ratings
from ratings import Refusal

# The documents this file cites, by their ids in rules/references/index.json (`workcenter references rules`).
CITES = {
    "rohm-60an066e": "sections 2, 3, 5, 7 and 8, pages 1 to 8",
    "ti-snvsan3f": "section 10.1, page 33; section 10.1.1, page 34",
}
RULES = Path(__file__).resolve().parent.parent / "rules" / "regulators" / "layout.json"
CHECK = "regulator-layout"
PROJECT_FILE = powerfile.label(CHECK)  # as a line names the place: power.json under "regulator-layout"
STEP = 0.1  # mm, the side of the squares the switch node's area is counted in
EPS = 1e-6

# A pin's role by the name its symbol gives it, once `~{}` and a rail's prefix are set aside.
SWITCH_RE = re.compile(
    r"^(P|V)?(SW|LX|PH|PHASE|SWN|SWITCH)\d?[AB]?$|^L[12X]?$|^(DCC|DCCH|DCCD|SMPS_?LX)$", re.I
)
INPUT_RE = re.compile(
    r"^\+?[PADS]?V?(IN|INP|INP?\d|CCIN|SUP|SYS_IN)\d?[AB]?$|^VREG_(VIN|IN)$|^P?V[IMP]$|^INPUT$", re.I
)
SUPPLY_RE = re.compile(r"^(VCC|VDD|V?BAT|V\+|VS)$", re.I)  # taken where no pin is named as an input
POWER_INPUT_RE = re.compile(r"^\+?PV?IN|^VREG", re.I)
QUIET_INPUT_RE = re.compile(r"^(A|S)V?IN|^VINA$", re.I)
OUTPUT_RE = re.compile(r"^\+?P?V?OUT\d?[AB]?$|^VO$", re.I)
GROUND_RE = re.compile(
    r"^[PADS]?(GND|VSS)\d?$|^(EP|PAD|EPAD|DAP|RTN|RTNPAD|COM|GNDPAD|PADGND)$|^VREG_PGND$", re.I
)
FEEDBACK_RE = re.compile(
    r"^V?(FB|FBX|ADJ|SENSE|SNS)\d?$|^VOS$|^VSET$|^FEEDBACK$|^VOSENSE$|^FB\d?[NP]?$", re.I
)
# A pin that switches only where a rectifier stands beside it: LM2596's OUT, an off-line switcher's S or D.
LOOSE_SWITCH_RE = re.compile(r"^(OUT|OUTPUT|S|SOURCE|D|DRAIN|COLOUT|SWC)$", re.I)
QUIET_RE = re.compile(r"^(COMP|VC|ITH|EAO)\d?$", re.I)
CHANNEL_RE = re.compile(r"^(D|S|C|E|DRAIN|SOURCE|COLLECTOR|EMITTER)\d?$", re.I)  # a transistor's 2 ends
CLAMP_RE = re.compile(r"TVS|zener|SMAJ|SMBJ|SMF|esd", re.I)


# ---------------------------------------------------------------- the board's shapes


@dataclass
class Shape:
    """A piece of copper: a polygon, or a segment of a half width (a track, a via, a round pad)."""

    points: list[tuple[float, float]]
    half: float = 0.0  # for a segment of 2 points; 0 for a polygon
    box: tuple[float, float, float, float] = (0, 0, 0, 0)

    def __post_init__(self) -> None:
        xs, ys = [p[0] for p in self.points], [p[1] for p in self.points]
        h = self.half
        self.box = (min(xs) - h, min(ys) - h, max(xs) + h, max(ys) + h)

    def edges(self) -> list[tuple[tuple[float, float], tuple[float, float]]]:
        if self.half:
            return [(self.points[0], self.points[-1])]
        return list(zip(self.points, self.points[1:] + self.points[:1], strict=True))

    def rows(self) -> dict[int, list]:
        """A polygon's edges by the whole millimetres of y they pass: a pour has tens of thousands."""
        found = self.__dict__.get("_rows")
        if found is None:
            found = self.__dict__["_rows"] = {}
            for edge in self.edges():
                low, high = sorted((edge[0][1], edge[1][1]))
                for y in range(math.floor(low), math.floor(high) + 1):
                    found.setdefault(y, []).append(edge)
        return found

    def holds(self, xy: tuple[float, float]) -> bool:
        x0, y0, x1, y1 = self.box
        if not (x0 <= xy[0] <= x1 and y0 <= xy[1] <= y1):
            return False
        if self.half:
            return kicadgen._seg_dist(xy, self.points[0], self.points[-1]) <= self.half + EPS
        x, y = xy
        inside = False
        for (ax, ay), (bx, by) in self.rows().get(math.floor(y), []):
            if (ay > y) != (by > y) and x < ax + (y - ay) * (bx - ax) / (by - ay):
                inside = not inside
        return inside

    def beside(self, box: tuple[float, float, float, float], under: float) -> list:
        """The edges that can lie within `under` of a box; all of them for no limit or a small shape."""
        if self.half or len(self.points) < 16 or under == math.inf:
            return self.edges()
        x0, y0, x1, y1 = box[0] - under, box[1] - under, box[2] + under, box[3] + under
        rows = self.rows()
        near = [e for y in range(math.floor(y0), math.floor(y1) + 1) for e in rows.get(y, [])]
        return [
            (a, b)
            for a, b in near
            if min(a[0], b[0]) <= x1
            and max(a[0], b[0]) >= x0
            and min(a[1], b[1]) <= y1
            and max(a[1], b[1]) >= y0
        ]


def _apart(p, q, r, s) -> float:
    """The distance between segments pq and rs."""
    if kicadgen._segments_cross(p, q, r, s):
        return 0.0
    return min(
        kicadgen._seg_dist(p, r, s),
        kicadgen._seg_dist(q, r, s),
        kicadgen._seg_dist(r, p, q),
        kicadgen._seg_dist(s, p, q),
    )


def gap(a: Shape, b: Shape, under: float = math.inf) -> float:
    """The distance between 2 shapes, edge to edge; 0 where they touch. `under`: past this distance the
    answer is only `more`."""
    dx = max(a.box[0] - b.box[2], b.box[0] - a.box[2], 0.0)
    dy = max(a.box[1] - b.box[3], b.box[1] - a.box[3], 0.0)
    if math.hypot(dx, dy) > under:
        return math.inf
    if a.holds(b.points[0]) or b.holds(a.points[0]):
        return 0.0
    reach = a.half + b.half
    ones, others = a.beside(b.box, under), b.beside(a.box, under)
    return max(0.0, min((_apart(p, q, r, s) for p, q in ones for r, s in others), default=math.inf) - reach)


@dataclass
class Pad:
    ref: str
    number: str
    net: str
    at: tuple[float, float]
    layers: list[str]
    shapes: list[Shape]
    reach: float

    @property
    def name(self) -> str:
        return f"{self.ref}.{self.number}"


def pad_gap(a: Pad, b: Pad) -> float:
    return min(gap(x, y) for x in a.shapes for y in b.shapes)


@dataclass
class Part:
    ref: str
    value: str
    footprint: str
    side: str  # the copper layer it stands on
    fitted: bool
    why_not: str
    body: list[tuple[float, float]]  # the body's outline, on the board
    pads: list[Pad]
    court: Shape | None = None  # the box of its courtyard, on the board
    symbol: str = ""
    names: dict[str, str] = field(default_factory=dict)  # pad number -> pin name
    kinds: dict[str, str] = field(default_factory=dict)  # pad number -> KiCad's electrical type
    mpn: str = ""

    def nets(self) -> list[str]:
        return list(dict.fromkeys(p.net for p in self.pads if p.net))

    def on(self, net: str) -> list[Pad]:
        return [p for p in self.pads if p.net == net]

    def pin(self, pad: Pad) -> str:
        """`U1.4 (VIN)`."""
        name = self.names.get(pad.number, "")
        return f"{pad.name} ({name})" if name and name != pad.number else pad.name


@dataclass
class Board:
    copper: list[str]
    parts: dict[str, Part]
    tracks: list[boardrules.Track]
    vias: list[boardrules.Via]
    zones: list[tuple[str, str, Shape]]  # net, layer, shape

    def pads(self, net: str) -> list[Pad]:
        return [p for part in self.parts.values() for p in part.pads if p.net == net]


def _net(node, ids: dict[str, str]) -> str:
    found = kicadgen.child(node, "net")
    a = kicadgen.atoms(found) if found is not None else []
    quoted = [x for x in a if isinstance(x, kicadgen.Q)]
    return str(quoted[0]) if quoted else ids.get(str(a[0]), "") if a else ""


def _box(points: list[tuple[float, float]]) -> tuple[float, float, float, float]:
    xs, ys = [p[0] for p in points], [p[1] for p in points]
    return min(xs), min(ys), max(xs), max(ys)


def _drawn(node, layer: str) -> list[tuple[float, float]]:
    """The points of a footprint's own drawing on `layer`, in the footprint's frame."""
    out: list[tuple[float, float]] = []
    for item in node[1:]:
        if (
            not isinstance(item, list)
            or not item
            or not str(item[0]).startswith("fp_")
            or item[0] == "fp_text"
        ):
            continue
        on = kicadgen.child(item, "layer")
        if on is None or str(kicadgen.atoms(on)[0]) != layer:
            continue
        got = {
            k: boardrules._xy(n) for k in ("start", "mid", "end", "center") if (n := kicadgen.child(item, k))
        }
        if item[0] == "fp_circle" and "center" in got:
            (cx, cy), r = got["center"], math.dist(got["center"], got["end"])
            out += [(cx - r, cy - r), (cx + r, cy + r)]
        else:
            out += got.values()
        pts = kicadgen.child(item, "pts")
        out += [boardrules._xy(p) for p in kicadgen.children(pts, "xy")] if pts else []
    return out


def _pad(node, ref: str, place, ids: dict[str, str], copper: list[str]) -> Pad:
    px, py, *turn = (float(v) for v in kicadgen.atoms(kicadgen.child(node, "at")))
    at = place((px, py))
    r = math.radians(turn[0] if turn else 0.0)  # a pad's angle is the board's, its footprint's turn in it

    def own(x: float, y: float) -> tuple[float, float]:
        return (at[0] + x * math.cos(r) + y * math.sin(r), at[1] - x * math.sin(r) + y * math.cos(r))

    size = kicadgen.child(node, "size")
    w, h = boardrules._xy(size) if size else (0.0, 0.0)
    drill = kicadgen.child(node, "drill")
    moved = kicadgen.child(drill, "offset") if drill else None
    ox, oy = boardrules._xy(moved) if moved else (0.0, 0.0)
    shape = str(node[3]) if len(node) > 3 else "rect"
    if shape in ("circle", "oval") and max(w, h) > 0:
        half, run = min(w, h) / 2, (max(w, h) - min(w, h)) / 2
        ends = [(ox - run, oy), (ox + run, oy)] if w >= h else [(ox, oy - run), (ox, oy + run)]
        shapes = [Shape([own(*e) for e in ends], half)]
    else:
        corners = [(-w / 2, -h / 2), (w / 2, -h / 2), (w / 2, h / 2), (-w / 2, h / 2)]
        shapes = [Shape([own(ox + x, oy + y) for x, y in corners])]
    more = kicadgen.child(node, "primitives")
    for item in more[1:] if more else []:
        if isinstance(item, list) and item and item[0] == "gr_poly":
            pts = [boardrules._xy(p) for p in kicadgen.children(kicadgen.child(item, "pts"), "xy")]
            if len(pts) > 2:
                shapes.append(Shape([own(*p) for p in pts]))
    names = [str(x) for x in kicadgen.atoms(kicadgen.child(node, "layers") or ["layers"])]
    if "*.Cu" in names or "F&B.Cu" in names:
        on = list(copper) if "*.Cu" in names else [copper[0], copper[-1]]
    else:
        on = [n for n in names if n in copper]
    return Pad(ref, str(node[1]), _net(node, ids), at, on, shapes, max(w, h) / 2)


def read_board(text: str) -> Board:
    """The copper and the parts of a .kicad_pcb, each pad as the polygon it is."""
    root = kicadgen.parse(text)
    ids = {str(a[0]): str(a[1]) for n in kicadgen.children(root, "net") if len(a := kicadgen.atoms(n)) >= 2}
    copper = sorted(
        (str(ly[1]) for ly in (kicadgen.child(root, "layers") or [])[1:] if str(ly[1]).endswith(".Cu")),
        key=boardrules._copper_order,
    )
    if not copper:
        raise Refusal("`(layers ...)` names no copper layer")
    board = Board(copper, {}, [], [], [])
    for n, node in enumerate(root[1:]):
        head = node[0] if isinstance(node, list) and node else ""
        if head in ("segment", "arc"):
            layer = str(kicadgen.atoms(kicadgen.child(node, "layer"))[0])
            width = float(kicadgen.atoms(kicadgen.child(node, "width"))[0])
            ends = [boardrules._xy(kicadgen.child(node, k)) for k in ("start", "end")]
            if head == "arc":
                ends = boardrules._arc_points(ends[0], boardrules._xy(kicadgen.child(node, "mid")), ends[1])
            net = _net(node, ids)
            board.tracks += [
                boardrules.Track(net, layer, width, a, b) for a, b in zip(ends, ends[1:], strict=False)
            ]
        elif head == "via":
            named = [str(x) for x in kicadgen.atoms(kicadgen.child(node, "layers"))]
            on = sorted(copper.index(x) for x in named if x in copper)
            span = copper[on[0] : on[-1] + 1] if on else list(copper)
            size, drill = (float(kicadgen.atoms(kicadgen.child(node, k))[0]) for k in ("size", "drill"))
            board.vias.append(
                boardrules.Via(_net(node, ids), boardrules._xy(kicadgen.child(node, "at")), size, drill, span)
            )
        elif head == "zone":
            net = _net(node, ids)
            for filled in kicadgen.children(node, "filled_polygon"):
                pts = [boardrules._xy(p) for p in kicadgen.children(kicadgen.child(filled, "pts"), "xy")]
                if len(pts) > 2:
                    layer = str(kicadgen.atoms(kicadgen.child(filled, "layer"))[0])
                    board.zones.append((net, layer, Shape(pts)))
        elif head == "footprint":
            part = _part(node, ids, copper)
            if part.pads:
                board.parts[part.ref if part.ref not in board.parts and part.ref else f"{part.ref}#{n}"] = (
                    part
                )
    return board


def _part(node, ids: dict[str, str], copper: list[str]) -> Part:
    place = boardrules._placed([float(v) for v in kicadgen.atoms(kicadgen.child(node, "at"))])
    said = {str(p[1]): str(p[2]) for p in kicadgen.children(node, "property") if len(p) > 2}
    ref = said.get("Reference", "")
    attr = [str(a) for a in kicadgen.atoms(kicadgen.child(node, "attr") or ["attr"])]
    side = str(kicadgen.atoms(kicadgen.child(node, "layer") or ["layer", "F.Cu"])[0])
    pads = [
        _pad(p, ref, place, ids, copper)
        for p in kicadgen.children(node, "pad")
        if p[1] != "" and str(p[2] if len(p) > 2 else "") != "np_thru_hole"
    ]
    pads = [p for p in pads if p.layers]
    face = side[0]
    local = _drawn(node, f"{face}.Fab") or _drawn(node, f"{face}.CrtYd")
    if local:
        x0, y0, x1, y1 = _box(local)
        body = [place(p) for p in ((x0, y0), (x1, y0), (x1, y1), (x0, y1))]
    else:
        x0, y0, x1, y1 = _box([q for p in pads for s in p.shapes for q in s.points] or [place((0, 0))])
        body = [(x0, y0), (x1, y0), (x1, y1), (x0, y1)]
    why = "it is marked DNP" if "dnp" in attr else ""
    if not why and "exclude_from_bom" in attr:
        why = "it is excluded from the BOM"
    name = str(node[1]) if len(node) > 1 else ""
    value = said.get("Value", "")
    mpn = said.get("MPN", "") or said.get("Manufacturer Part Number", "")
    court = None
    if drawn := _drawn(node, f"{face}.CrtYd"):
        x0, y0, x1, y1 = _box(drawn)
        court = Shape([place(p) for p in ((x0, y0), (x1, y0), (x1, y1), (x0, y1))])
    return Part(ref, value, name, side, not why, why, body, pads, court, mpn=mpn)


CELL = 2.0  # mm, the side of the squares a net's copper is filed by


class Net:
    """The copper of 1 net, each piece with the layers it stands on, filed by place."""

    def __init__(self, board: Board, net: str):
        self.items: list[tuple[Shape, frozenset[str], float]] = []  # shape, layers, length along it
        self.of: dict[int, int] = {}  # a shape's id: its place in `items`
        self.cells: dict[tuple[int, int], list[int]] = {}
        self.pours: list[int] = []
        for t in board.tracks:
            if t.net == net:
                self.add(_track(t), [t.layer], math.dist(t.start, t.end))
        for v in board.vias:
            if v.net == net:
                self.add(Shape([v.at, v.at], v.size / 2), v.layers)
        for p in board.pads(net):
            for s in p.shapes:
                self.add(s, p.layers)
        for n, layer, s in board.zones:
            if n == net:
                self.pours.append(len(self.items))
                self.items.append((s, frozenset([layer]), 0.0))
                self.of[id(s)] = len(self.items) - 1

    @staticmethod
    def squares(box):
        for x in range(math.floor(box[0] / CELL), math.floor(box[2] / CELL) + 1):
            for y in range(math.floor(box[1] / CELL), math.floor(box[3] / CELL) + 1):
                yield x, y

    def add(self, shape: Shape, layers: list[str], along: float = 0.0) -> None:
        n = len(self.items)
        self.items.append((shape, frozenset(layers), along))
        self.of[id(shape)] = n
        for cell in self.squares(shape.box):
            self.cells.setdefault(cell, []).append(n)

    def near(self, n: int, layer: str = "") -> list[int]:
        """The pieces that touch piece `n`, on `layer` alone where it is given."""
        shape, layers, _ = self.items[n]
        if n in self.pours:
            maybe = set(range(len(self.items)))
        else:
            maybe = {m for cell in self.squares(shape.box) for m in self.cells.get(cell, [])} | set(
                self.pours
            )
        out = []
        for m in maybe - {n}:
            other, on, _ = self.items[m]
            both = layers & on
            if not (layer in both if layer else both):
                continue
            if n in self.pours and m in self.pours:  # 2 fills of a net: they overlap, or do not touch
                touch = any(other.holds(p) for p in shape.points) or any(shape.holds(p) for p in other.points)
            else:
                touch = gap(shape, other, EPS) <= EPS
            if touch:
                out.append(m)
        return out


# ---------------------------------------------------------------- the schematic


def read_symbols(sch: Path, board: Board) -> None:
    """Each part's symbol, and the names and electrical types of its pins, from the schematic and every
    sheet below it; and the parts the schematic marks as not fitted."""
    todo, seen = [sch], set()
    while todo:
        path = todo.pop()
        if path in seen or not path.is_file():
            continue
        seen.add(path)
        root = kicadgen.parse(path.read_text(encoding="utf-8"))
        held: dict[str, dict[str, tuple[str, str]]] = {}
        for symbol in kicadgen.children(kicadgen.child(root, "lib_symbols") or ["lib_symbols"], "symbol"):
            pins = {}
            for unit in kicadgen.children(symbol, "symbol"):
                for pin in kicadgen.children(unit, "pin"):
                    number = kicadgen.atoms(kicadgen.child(pin, "number"))[0]
                    name = kicadgen.atoms(kicadgen.child(pin, "name"))[0]
                    pins[str(number)] = (str(name), str(pin[1]))
            held[str(symbol[1])] = pins
        for symbol in kicadgen.children(root, "symbol"):
            lib = str(kicadgen.atoms(kicadgen.child(symbol, "lib_id") or ["lib_id", ""])[0])
            own = kicadgen.child(symbol, "lib_name")
            pins = held.get(str(kicadgen.atoms(own)[0]) if own else lib, {})
            refs = {str(p[2]) for p in kicadgen.children(symbol, "property") if str(p[1]) == "Reference"}
            for project in kicadgen.children(kicadgen.child(symbol, "instances") or ["instances"], "project"):
                for where in kicadgen.children(project, "path"):
                    if (named := kicadgen.child(where, "reference")) is not None:
                        refs.add(str(kicadgen.atoms(named)[0]))
            off = kicadgen.child(symbol, "dnp"), kicadgen.child(symbol, "in_bom")
            for ref in refs & set(board.parts):
                part = board.parts[ref]
                part.symbol = lib
                part.names |= {n: _plain(name) for n, (name, _) in pins.items() if name not in ("", "~")}
                part.kinds |= {n: kind for n, (_, kind) in pins.items()}
                if part.fitted and off[0] and str(kicadgen.atoms(off[0])[0]) == "yes":
                    part.fitted, part.why_not = False, "the schematic marks it DNP"
                elif part.fitted and off[1] and str(kicadgen.atoms(off[1])[0]) == "no":
                    part.fitted, part.why_not = False, "the schematic leaves it out of the BOM"
        for sheet in kicadgen.children(root, "sheet"):
            for prop in kicadgen.children(sheet, "property"):
                if str(prop[1]) in ("Sheetfile", "Sheet file"):
                    todo.append(path.parent / str(prop[2]))


def _plain(name: str) -> str:
    return re.sub(r"[~_^]\{([^}]*)\}", r"\1", name).strip()


# ---------------------------------------------------------------- what a part is


def _library(part: Part) -> str:
    return part.symbol.split(":")[-1]


def is_a(part: Part, kind: str) -> bool:
    """A part's kind by its symbol; where that says nothing, by its footprint's library, then by its
    reference. The symbol comes first: a reference is the easiest of the 3 to get wrong."""
    names = {
        "C": (r"^C(_|$|P)|Capacitor", "Capacitor", r"^C\d"),
        "R": (r"^R(_|$)|Resistor|Shunt", "Resistor", r"^R\d"),
        "L": (r"^L(_|$)|Inductor|Ferrite", "Inductor", r"^L\d"),
        "D": (r"^D(_|$)|Diode|LED", "Diode", r"^D\d"),
        "Q": (r"^Q(_|$)|MOS|FET|NPN|PNP", "Transistor", r"^Q\d"),
    }
    libraries = {
        "Diode": "D",
        "Diode_Bridge": "D",
        "Transistor_FET": "Q",
        "Transistor_BJT": "Q",
        "Transistor_FET_Other": "Q",
        "Inductor": "L",
    }
    lib = part.symbol.split(":")[0]
    if part.symbol:
        if lib in libraries:
            return libraries[lib] == kind
        found = [
            k for k, (by, _, _) in names.items() if lib == "Device" and re.search(by, _library(part), re.I)
        ]
        if found:
            return found[0] == kind
    foot = [k for k, (_, by, _) in names.items() if part.footprint.split(":")[0].startswith(by)]
    if foot and foot[0] != "Q":
        return foot[0] == kind
    return bool(re.match(names[kind][2], part.ref))


def is_ferrite(part: Part) -> bool:
    return bool(re.search(r"ferrite|bead", f"{part.symbol} {part.value}", re.I)) or "@" in part.value


def is_ic(part: Part) -> bool:
    if part.symbol.split(":")[0].startswith("Connector") or part.footprint.startswith("Connector"):
        return False
    if is_a(part, "Q") and any(_named_as(part, p, CHANNEL_RE) for p in part.pads):
        return False  # a transistor; one whose pins nothing names is no more known than an IC
    return not any(is_a(part, k) for k in "CRLD") and len(part.nets()) > 2


def _pins(part: Part, pattern: re.Pattern) -> list[Pad]:
    return [
        p
        for p in part.pads
        if p.net and any(pattern.match(_bare(n)) for n in part.names.get(p.number, "").split("/"))
    ]


def _named_as(part: Part, pad: Pad, pattern: re.Pattern) -> bool:
    return any(pattern.match(n) for n in part.names.get(pad.number, "").split("/"))


def _bare(name: str) -> str:
    return re.sub(r"^VREG_(?=LX|SW|FB|VOUT)", "", name.strip())


def _named(part: Part, names: list[str]) -> list[Pad]:
    asked = {n.upper() for n in names}
    return [
        p for p in part.pads if p.net and {part.names.get(p.number, "").upper(), p.number.upper()} & asked
    ]


# ---------------------------------------------------------------- the regulators


@dataclass
class Rail:
    """1 side of a hot loop: the switch's pads on it, and the ground's (or the other rail's) "
    "they return to."""

    what: str  # `input` or `output`
    net: str
    pads: list[Pad]
    back: list[Pad]
    returns: list[str]  # the nets the capacitor's other pad may stand on


@dataclass
class Regulator:
    ref: str
    inductor: Part
    switch: str  # the switch node's net
    pads: list[Pad]  # the regulator's pads on the switch node
    ground: str
    output: str
    rails: list[Rail] = field(default_factory=list)
    diodes: list[Part] = field(default_factory=list)
    feedback: list[Pad] = field(default_factory=list)
    cite: str = ""  # the part's own datasheet, beside the rule's


@dataclass
class Finding:
    status: str  # `fail` or `not judged`
    rule: str
    text: str
    source: str = ""

    @property
    def line(self) -> str:
        tail = f" [{self.source}]" if self.source else ""
        head = f"{CHECK}:" if self.status == "fail" else f"{CHECK}: {self.status}:"
        return f"{head} {self.rule}: {self.text}{tail}"


class Judge:
    def __init__(self, board: Board, rules: dict, stated: dict):
        self.board, self.rules, self.stated = board, rules, stated
        self.found: list[Finding] = []
        self.notes: list[str] = []

    def cite(self, rule: str, own: str = "") -> str:
        r = self.rules["rules"][rule]
        return f"{self.rules['documents'][r['document']]['number']}, {r['where']}" + (
            f"; {own}" if own else ""
        )

    def fail(self, rule: str, text: str, own: str = "") -> None:
        self.found.append(Finding("fail", rule, text, self.cite(rule, own)))

    def unjudged(self, rule: str, text: str) -> None:
        self.found.append(Finding("not judged", rule, text))

    # ------------------------------------------------ finding them

    def table(self, part: Part) -> tuple[dict, str]:
        """What names the part's pins: the project's own word, else the row of the rule file for its part
        number, its value or its symbol."""
        own = self.stated.get("parts", {}).get(part.ref)
        if own:
            return own, own["source"]
        for row in self.rules["ics"]:
            for text in (part.mpn, part.value, _library(part)):
                if re.match(row["match"], text, re.I):
                    doc = self.rules["documents"][row["document"]]["number"]
                    return row, f"{doc}, {row['where']}"
        return {}, ""

    def switch_pads(self, part: Part) -> list[Pad]:
        row, _ = self.table(part)
        return _named(part, row["switch"]) if "switch" in row else _pins(part, SWITCH_RE)

    def regulators(self) -> list[Regulator]:
        parts = self.board.parts.values()
        by_net: dict[str, list[Part]] = {}
        for part in parts:
            for net in part.nets():
                by_net.setdefault(net, []).append(part)
        out = []
        grounds = _ground_nets(self.board)
        for part in parts:
            if len(part.nets()) != 2 or is_ferrite(part):
                continue
            stated = part.ref in self.stated.get("not_regulators", {})
            sure = is_a(part, "L")
            if not sure and any(is_a(part, k) for k in "CRDQ"):
                continue
            ends = part.nets()
            hits = [(n, p, pads) for n in ends for p in by_net[n] if (pads := self.on_switch(p, n, by_net))]
            # A controller names the switch node too, and its transistors carry the loop.
            staged = [r for n in ends if sure and (r := self.of_transistors(part, n, by_net, grounds))]
            if hits and not staged:
                if stated:
                    _, p, pads = hits[0]
                    raise Refusal(
                        f"{PROJECT_FILE}: not_regulators: {part.ref} stands on {p.pin(pads[0])}, "
                        "a switching pin"
                    )
                for net, ic, pads in hits:
                    out.append(self.of_ic(part, net, ic, pads, by_net, grounds))
                continue
            if not sure or stated:
                continue
            if staged:
                for reg in staged:
                    for net, ic, _ in hits:
                        if net == reg.switch:
                            pins = [*_pins(ic, FEEDBACK_RE), *_pins(ic, QUIET_RE)]
                            reg.feedback = [p for p in pins if p.net != reg.ground]
                out += staged
                continue
            for net in ends:
                if net in grounds:
                    continue
                for ic in by_net[net]:
                    if not is_ic(ic):
                        continue
                    pads = [
                        p for p in ic.on(net) if ic.kinds.get(p.number, "") not in ("power_in", "no_connect")
                    ]
                    if pads:
                        self.unjudged(
                            "regulator",
                            f"{part.ref} joins {ic.pin(pads[0])} on {net}, and nothing says whether that pin "
                            f"switches: name {ic.ref}'s pins in {PROJECT_FILE} under `parts`, or {part.ref} "
                            "under `not_regulators` with why",
                        )
                        break
                else:
                    continue
                break
        # A switching regulator with no inductor found: its inductor is a part this check does not know.
        for part in parts:
            if part.symbol.split(":")[0] == "Regulator_Switching" and not any(r.ref == part.ref for r in out):
                pads = self.switch_pads(part)
                if pads and not all(p.net.startswith("unconnected-") for p in pads):
                    self.unjudged(
                        "regulator",
                        f"{part.ref} ({part.value}): no inductor stands on its switching pin "
                        f"{part.pin(pads[0])}, net {pads[0].net}, so its layout is not judged",
                    )
        return out

    def is_rail(self, net: str) -> bool:
        """A capacitor of an input capacitor's size holds the net still: a filter's coil, no switch node."""
        return bool(
            _capacitors(self.board, net, list(_ground_nets(self.board)), self.rules["input_farads"]["value"])[
                0
            ]
        )

    def on_switch(self, part: Part, net: str, by_net: dict[str, list[Part]]) -> list[Pad]:
        if any(is_a(part, k) for k in "CRLD") or len(part.nets()) < 3:
            return []
        pads = self.switch_pads(part)  # of a part called Q1 too: a power stage names its switching pin
        if not pads and not is_a(part, "Q") and _rectifiers(by_net[net]) and not self.is_rail(net):
            pads = _pins(part, LOOSE_SWITCH_RE)
        return [p for p in pads if p.net == net]

    def of_ic(self, coil: Part, net: str, ic: Part, pads: list[Pad], by_net, grounds) -> Regulator:
        row, own = self.table(ic)
        ground_pads = _named(ic, row["ground"]) if "ground" in row else _pins(ic, GROUND_RE)
        ground = next(
            (p.net for p in ground_pads if ic.names.get(p.number, "").upper().startswith("PGND")), ""
        )
        ground = ground or (ground_pads[0].net if ground_pads else "")
        name = ic.names.get(pads[0].number, "").upper()
        if not ground and name in ("D", "DRAIN"):  # an off-line switcher on the low side: its source returns
            ground = next(
                (p.net for p in ic.pads if ic.names.get(p.number, "").upper() in ("S", "SOURCE")), ""
            )
        far = next(n for n in coil.nets() if n != net)
        reg = Regulator(ic.ref, coil, net, pads, ground, far, cite=own)
        inputs = (
            _named(ic, row["input"])
            if "input" in row
            else _best(ic, _pins(ic, INPUT_RE) or _pins(ic, SUPPLY_RE), pads)
        )
        inputs = [p for p in inputs if p.net != net]
        if not inputs and name in ("S", "SOURCE"):
            inputs = [p for p in ic.pads if ic.names.get(p.number, "").upper() in ("D", "DRAIN")]
        outputs = _named(ic, row["output"]) if "output" in row else _pins(ic, OUTPUT_RE)
        outputs = [p for p in outputs if p.net != net]
        back = [p for p in ic.pads if p.net == ground] if ground else []
        both = far in {p.net for p in self.on_switch(ic, far, by_net)}
        low = name in (
            "D",
            "DRAIN",
            "COLOUT",
            "SWC",
        )  # the switch pulls the node down: the diode's far side is hot
        boost = not both and "input" not in row and (low or far in {p.net for p in inputs})
        reg.diodes = _rectifiers(by_net[net])
        if (
            not ground and reg.diodes and not boost
        ):  # an IC that floats on its switch node: the diode's far side
            ground = reg.ground = next(n for n in reg.diodes[0].nets() if n != net)
            back = [p for d in reg.diodes for p in d.on(ground)]
        gnd = [ground] if ground else sorted(grounds)
        if boost or both:
            if outputs:
                reg.output = outputs[0].net
                reg.rails.append(
                    Rail("output", reg.output, [p for p in outputs if p.net == reg.output], back, gnd)
                )
            elif reg.diodes:
                reg.output = next(n for n in reg.diodes[0].nets() if n != net)
                reg.rails.append(
                    Rail("output", reg.output, [p for d in reg.diodes for p in d.on(reg.output)], back, gnd)
                )
        if not boost:
            nets = list(dict.fromkeys(p.net for p in inputs))
            reg.rails += [Rail("input", n, [p for p in inputs if p.net == n], back, gnd) for n in nets[:1]]
        if not reg.rails:
            self.unjudged(
                "regulator",
                f"{ic.ref} ({ic.value}): no pin of it is known for its input or its output, so "
                "the capacitor of "
                f"its loop is not judged: name its pins in {PROJECT_FILE} under `parts`",
            )
        feedback = _named(ic, row["feedback"]) if "feedback" in row else _pins(ic, FEEDBACK_RE)
        reg.feedback = [p for p in [*feedback, *_pins(ic, QUIET_RE)] if p.net != ground]
        return reg

    def of_transistors(self, coil: Part, net: str, by_net, grounds) -> Regulator | None:
        """A switch node made of single parts: a transistor and a rectifier, or 2 transistors, "
        "and the coil."""
        if net in grounds or self.is_rail(net):
            return None
        stages = []  # (the transistor, its pads on the node, its pads on 1 rail): 2 of them for a dual part
        for q in by_net[net]:
            if not is_a(q, "Q") or not q.fitted:
                continue
            carry = [p for p in q.pads if p.net and _named_as(q, p, CHANNEL_RE)]
            pads = [p for p in carry if p.net == net]
            for rail in dict.fromkeys(p.net for p in carry if p.net != net) if pads else ():
                stages.append((q, pads, [p for p in carry if p.net == rail]))
        if not stages:
            return None
        stages.sort(key=lambda e: e[2][0].net in grounds)  # the high side first
        diodes = _rectifiers(by_net[net])
        q, pads, far = stages[0]
        back = next((e[2] for e in stages if e[2][0].net != far[0].net), [])
        if not back:
            back = [p for d in diodes for p in d.pads if p.net not in (net, far[0].net)]
        if not back:
            return None  # a transistor alone, or with its own clamp: no second rail, so no loop
        # The transistor's rail is reached through its sense resistor where it has one.
        far_pads, far_net = far, far[0].net
        if not _capacitors(self.board, far_net, [back[0].net], 0.0)[0]:
            for r in by_net[far_net]:
                other = [n for n in r.nets() if n != far_net]
                if is_a(r, "R") and len(other) == 1:
                    if _capacitors(self.board, other[0], [back[0].net], 0.0)[0]:
                        far_pads, far_net = r.on(other[0]), other[0]
                        break
        hot, cold = (far_pads, back) if back[0].net in grounds else (back, far_pads)
        out = next(n for n in coil.nets() if n != net)
        reg = Regulator(q.ref, coil, net, pads, cold[0].net, out, diodes=diodes)
        reg.rails = [Rail("input", hot[0].net, hot, cold, [cold[0].net])]
        return reg

    # ------------------------------------------------ holding them

    def run(self) -> list[Finding]:
        done: set[tuple] = set()
        for reg in self.regulators():
            self.loop(reg, done)
            self.rectifier(reg)
            self.area(reg)
            if ("feedback", reg.ref) not in done:
                done.add(("feedback", reg.ref))
                self.feedback(reg)
        self.found = list({f.line: f for f in self.found}.values())
        return self.found

    def loop(self, reg: Regulator, done: set[tuple]) -> None:
        ic = self.board.parts[reg.ref]
        least = self.rules["input_farads"]["value"]
        for rail in reg.rails:
            if not rail.pads or (rail.net, reg.ref) in done:
                continue
            done.add((rail.net, reg.ref))
            pin = self.pin(rail.pads[0])
            found, not_counted = _capacitors(self.board, rail.net, rail.returns, least)
            said = f"; not counted: {', '.join(not_counted)}" if not_counted else ""
            if not found:
                self.fail(
                    "capacitor",
                    f"{pin}: no fitted capacitor of {least * 1e9:g} nF or more joins {rail.net} to "
                    f"{' or '.join(rail.returns)}{said}; add 1 beside the pin",
                    reg.cite,
                )
                continue
            face = [c for c in found if any(ic.side in p.layers for p in c.on(rail.net))]
            if not face:
                self.fail(
                    "capacitor",
                    f"{pin}: every {rail.what} capacitor on {rail.net} "
                    f"({', '.join(c.ref for c in found)}) stands "
                    f"on {found[0].side}, and {reg.ref} on {ic.side}{said}; move 1 to {ic.side} "
                    "beside the pin",
                    reg.cite,
                )
                continue
            near = min(face, key=lambda c: _closest(rail.pads, c.on(rail.net))[0])
            far, a, b = _closest(rail.pads, near.on(rail.net))
            limit, why = self.limit(a, b)
            back = next(p for p in near.pads if p.net in rail.returns)
            size = self.loop_area(reg, a, b, back, rail)
            if far > limit + EPS:
                self.fail(
                    "close",
                    f"{self.pin(a)} to its nearest {rail.what} capacitor {near.ref} on "
                    f"{rail.net}, {a.layers[0]}: "
                    f"{far:.2f} mm, limit {limit:.2f} mm ({why}); "
                    f"loop {size:.1f} mm2{said}; move {near.ref} to the pin",
                    reg.cite,
                )
            self.notes.append(
                f"{reg.ref} {rail.what} {rail.net}: {near.ref} {far:.2f} mm from {self.pin(a)}, limit "
                f"{limit:.2f} mm, loop {size:.1f} mm2"
            )
            hot = [p for p in near.on(rail.net)]
            if not self.joined(rail.net, ic.side, rail.pads, hot):
                self.fail(
                    "loop",
                    f"{self.pin(a)} to {b.name} on {rail.net}: no copper of {ic.side} joins them, "
                    "so the loop runs "
                    f"through a via; draw {rail.net} from {near.ref} to the pin on {ic.side}",
                    reg.cite,
                )
            self.ground(reg, rail, near, ic.side)

    def limit(self, a: Pad, b: Pad) -> tuple[float, str]:
        """The longest gap between pads a and b that still is `as close as possible`, and why: what the 2
        courtyards keep the pads apart, and the longer side of the smaller courtyard. Past that the smaller
        part fits whole, turned either way, in the room it was to leave out."""
        one, two = self.board.parts[a.ref], self.board.parts[b.ref]
        long, small = min((_long(one), one.ref), (_long(two), two.ref))
        return _inset(one, a) + _inset(two, b) + long, f"past it a 2nd {small} fits between them"

    def pin(self, pad: Pad) -> str:
        return self.board.parts[pad.ref].pin(pad)

    def loop_area(self, reg: Regulator, a: Pad, b: Pad, back: Pad, rail: Rail) -> float:
        """The area the loop's pads enclose: the switch's pad, the capacitor's 2, the return's nearest, and
        the switch node's where a diode closes the loop."""
        points = [a.at, b.at, back.at]
        if rail.back:
            points.append(_closest([back], rail.back)[2].at)
        points += [p.at for d in reg.diodes for p in d.on(reg.switch)]
        return _area(_hull(points))

    def ground(self, reg: Regulator, rail: Rail, cap: Part, side: str) -> None:
        backs = [p for p in cap.pads if p.net in rail.returns]
        if not rail.back or not backs:
            return
        net = backs[0].net
        ends = [p for p in rail.back if p.net == net]
        if not ends or self.joined(net, side, backs, ends):
            return
        plane = self.board.copper[1] if side == self.board.copper[0] else self.board.copper[-2]
        if len(self.board.copper) > 2 and self.plane(net, plane, backs, ends):
            return
        what = (
            f"nor by vias to 1 {net} plane on {plane}"
            if len(self.board.copper) > 2
            else "and the board has no inner plane"
        )
        self.fail(
            "ground",
            f"{backs[0].name} to {self.pin(ends[0])} on {net}: not joined on {side}, {what}; pour "
            f"{net} on {side} "
            f"between {cap.ref} and {ends[0].ref}",
            reg.cite,
        )

    def plane(self, net: str, layer: str, backs: list[Pad], ends: list[Pad]) -> bool:
        """Both ends reach 1 piece of pour on `layer`, each by a via the copper of its own face holds."""
        held = self.net(net)
        pours = [n for n in held.pours if layer in held.items[n][1]]

        def reached(pad: Pad) -> set[int]:
            side = pad.layers[0]
            todo = [held.of[id(s)] for s in pad.shapes]
            seen, out = set(todo), set()
            while todo:
                n = todo.pop()
                shape, layers, _ = held.items[n]
                if layer in layers and side in layers:  # a via, or a pad through the board
                    out |= {m for m in pours if gap(shape, held.items[m][0], EPS) <= EPS}
                    continue
                for m in held.near(n, side):
                    if m not in seen:
                        seen.add(m)
                        todo.append(m)
            return out

        return bool({m for p in backs for m in reached(p)} & {m for p in ends for m in reached(p)})

    def net(self, name: str) -> Net:
        held = self.__dict__.setdefault("_nets", {})
        if name not in held:
            held[name] = Net(self.board, name)
        return held[name]

    def joined(self, net: str, layer: str, ones: list[Pad], others: list[Pad]) -> bool:
        """The copper of `net` on `layer` alone joins a pad of `ones` to a pad of `others`."""
        held = self.net(net)
        todo = [held.of[id(s)] for p in ones if layer in p.layers for s in p.shapes]
        ends = {held.of[id(s)] for p in others if layer in p.layers for s in p.shapes}
        seen = set(todo)
        while todo:
            if seen & ends:
                return True
            for m in held.near(todo.pop(), layer):
                if m not in seen:
                    seen.add(m)
                    todo.append(m)
        return bool(seen & ends)

    def copper(self, net: str, layer: str) -> list[Shape]:
        key = (net, layer)
        cache = self.__dict__.setdefault("_copper", {})
        if key not in cache:
            b = self.board
            cache[key] = (
                [_track(t) for t in b.tracks if t.net == net and t.layer == layer]
                + [Shape([v.at, v.at], v.size / 2) for v in b.vias if v.net == net and layer in v.layers]
                + [s for p in b.pads(net) if layer in p.layers for s in p.shapes]
                + [s for n, ly, s in b.zones if n == net and ly == layer]
            )
        return cache[key]

    def rectifier(self, reg: Regulator) -> None:
        ic = self.board.parts[reg.ref]
        for d in reg.diodes:
            if not d.fitted:
                continue
            ends = d.on(reg.switch)
            if not any(ic.side in p.layers for p in ends):
                self.fail(
                    "diode",
                    f"{d.ref} stands on {d.side}, and {reg.ref} on {ic.side}; move it beside "
                    f"{self.pin(reg.pads[0])} on {ic.side}",
                    reg.cite,
                )
                continue
            far, a, b = _closest(reg.pads, ends)
            limit, why = self.limit(a, b)
            if far > limit + EPS:
                self.fail(
                    "diode",
                    f"{self.pin(a)} to {self.pin(b)} on {reg.switch}: {far:.2f} mm, limit {limit:.2f} mm "
                    f"({why}); move {d.ref} to the pin",
                    reg.cite,
                )
            if not self.joined(reg.switch, ic.side, reg.pads, ends):
                self.fail(
                    "diode",
                    f"{self.pin(a)} to {self.pin(b)} on {reg.switch}: no copper of {ic.side} "
                    "joins them, so the "
                    f"loop runs through a via; draw it on {ic.side}",
                    reg.cite,
                )

    def area(self, reg: Regulator) -> None:
        """The switch node's copper against the hull of the pads it joins: what lies outside the hull joins
        nothing."""
        copper = [(ly, self.copper(reg.switch, ly)) for ly in self.board.copper]
        pads = [p for p in self.board.pads(reg.switch)]
        hull = Shape(_hull([q for p in pads for s in p.shapes for q in _outline(s)]))
        inside = _area(hull.points)
        total = outside = 0.0
        for _, shapes in copper:
            cells = _cells(shapes)
            total += len(cells) * STEP * STEP
            outside += sum(not hull.holds((x * STEP, y * STEP)) for x, y in cells) * STEP * STEP
        self.notes.append(
            f"{reg.ref} switch node {reg.switch}: {total:.1f} mm2 of copper, {outside:.1f} mm2 outside the "
            f"{inside:.1f} mm2 its pads span"
        )
        if total > inside + STEP:
            on = ", ".join(ly for ly, shapes in copper if shapes)
            self.fail(
                "area",
                f"{reg.ref} switch node {reg.switch} on {on}: {total:.1f} mm2 of copper, limit "
                f"{inside:.1f} mm2 "
                f"(the area its {len(pads)} pads span: more joins nothing); cut the pour back to the pads",
                reg.cite,
            )

    # ------------------------------------------------ the feedback

    def feedback(self, reg: Regulator) -> None:
        board = self.board
        outputs = {reg.output}
        for net in dict.fromkeys(p.net for p in reg.feedback):
            pads = [p for p in reg.feedback if p.net == net]
            if net in outputs:
                self.tap(reg, pads[0], net)
                continue
            if net == reg.switch or net.startswith("unconnected-"):
                continue
            self.keep_clear(reg, net)
            for part in {p.ref: board.parts[p.ref] for p in board.pads(net) if p.ref != reg.ref}.values():
                if not is_a(part, "R") or not part.fitted or len(part.nets()) != 2:
                    continue
                mine = part.on(net)[0]
                far, pin, _ = _closest(pads, [mine])
                coil = min(gap(s, Shape(reg.inductor.body)) for s in mine.shapes)
                if far > coil + EPS:
                    self.fail(
                        "divider",
                        f"{self.pin(mine)} on {net}: {far:.2f} mm from {self.pin(pin)} and "
                        f"{coil:.2f} mm from "
                        f"{reg.inductor.ref}; move {part.ref} to the pin, away from the inductor",
                        reg.cite,
                    )
                other = next(n for n in part.nets() if n != net)
                if other in outputs:
                    self.tap(reg, part.on(other)[0], other)

    def keep_clear(self, reg: Regulator, net: str) -> None:
        board = self.board
        ends = [t for t in board.tracks if t.net == net]
        bodies = [reg.inductor, *[d for d in reg.diodes if d.fitted]]
        for body in bodies:
            outline = Shape(body.body)
            hits = [t for t in ends if gap(_track(t), outline, EPS) <= EPS]
            own = {id(p) for p in body.pads}
            under = [
                p
                for p in board.pads(net)
                if id(p) not in own and any(gap(s, outline, EPS) <= EPS for s in p.shapes)
            ]
            if hits or under:
                where = (
                    f"on {hits[0].layer} from {_p(hits[0].start)} to {_p(hits[0].end)} runs"
                    if hits
                    else f"at {under[0].name} {_p(under[0].at)} lies"
                )
                self.fail(
                    "under",
                    f"{reg.ref} {net} {where} under {body.ref}; route it round the {_kind(body)}",
                    reg.cite,
                )
        for t in ends:
            for layer in board.copper:
                if layer == t.layer:
                    continue
                for shape in self.copper(reg.switch, layer):
                    if gap(_track(t), shape, EPS) > EPS:
                        continue
                    spot = _meeting(t, shape)
                    if self.shielded(t.layer, layer, spot, reg.ground):
                        continue
                    shield = self.rules["shield"]
                    doc = self.rules["documents"][shield["document"]]["number"]
                    self.fail(
                        "switch-node",
                        f"{reg.ref} {net} on {t.layer} crosses the switch node {reg.switch} on "
                        f"{layer} at {_p(spot)} "
                        f"with no {reg.ground} plane between them; route it away from {reg.switch}",
                        f"{doc}, {shield['where']}",
                    )
                    return

    def shielded(self, one: str, other: str, spot: tuple[float, float], ground: str) -> bool:
        a, b = sorted((self.board.copper.index(one), self.board.copper.index(other)))
        between = self.board.copper[a + 1 : b]
        return any(n == ground and ly in between and s.holds(spot) for n, ly, s in self.board.zones)

    def tap(self, reg: Regulator, pad: Pad, net: str) -> None:
        """Where the sense takes the output: the way from `pad` along its tracks meets the output capacitor,
        not the inductor. A pour is entered at a place, and that place is nearer a capacitor than the coil."""
        least = 0.0
        caps, _ = _capacitors(self.board, net, [reg.ground], least)
        if not caps:
            self.fail(
                "output",
                f"{reg.ref} output {net}: no fitted capacitor joins it to {reg.ground}; add 1 beside "
                f"{reg.inductor.ref}",
                reg.cite,
            )
            return
        coils = reg.inductor.on(net) or [
            p for p in self.board.parts[reg.ref].pads if p.net == net and p.number != pad.number
        ]
        if not coils:
            return
        held = self.net(net)
        at_coil, at_cap = (
            {
                m
                for p in pads
                for shape in p.shapes
                for m in (held.of[id(shape)], *held.near(held.of[id(shape)]))
                if m not in held.pours
            }
            for pads in (coils, [p for c in caps for p in c.on(net)])
        )
        starts = {held.of[id(shape)] for shape in pad.shapes}
        place = pad.at if starts & (at_coil | set(held.pours)) or starts <= at_cap else None
        ways = [(0.0, n) for n in starts]
        seen = dict.fromkeys(starts, 0.0)
        while ways and place is None:
            far, n = heapq.heappop(ways)
            for m in held.near(n):
                if m in at_cap - at_coil:
                    return  # the output capacitor comes first
                if m in at_coil or m in held.pours:
                    place = _contact(held.items[n][0], held.items[m][0])
                    break
                if (total := far + held.items[m][2]) < seen.get(m, math.inf):
                    seen[m] = total
                    heapq.heappush(ways, (total, m))
        if place is None:
            return  # an open net: KiCad's DRC names it
        dot = Shape([place, place], EPS)
        coil = min(((min(gap(dot, s) for s in p.shapes), p) for p in coils), key=lambda e: e[0])
        cap = min(
            ((min(gap(dot, s) for s in p.shapes), p) for c in caps for p in c.on(net)), key=lambda e: e[0]
        )
        if coil[0] < cap[0] - EPS:
            self.fail(
                "sense",
                f"{self.pin(pad)} takes {net} at {_p(place)}, {coil[0]:.2f} mm from {self.pin(coil[1])} and "
                f"{cap[0]:.2f} mm from the output capacitor's {cap[1].name}; take it at {cap[1].name}",
                reg.cite,
            )


# ---------------------------------------------------------------- helpers


def _long(part: Part) -> float:
    box = part.court.points if part.court else part.body
    return max(math.dist(box[0], box[1]), math.dist(box[1], box[2]))


def _inset(part: Part, pad: Pad) -> float:
    """How far the pad stands inside its part's courtyard: the least a neighbour's courtyard keeps off it."""
    if part.court is None or not part.court.holds(pad.at):
        return 0.0
    return min(
        _apart(p, q, r, s) for shape in pad.shapes for p, q in shape.edges() for r, s in part.court.edges()
    )


def _kind(part: Part) -> str:
    return "diode" if is_a(part, "D") else "inductor"


def _p(xy: tuple[float, float]) -> str:
    return f"({xy[0]:.2f}, {xy[1]:.2f}) mm"


def _track(t: boardrules.Track) -> Shape:
    return Shape([t.start, t.end], t.width / 2)


def _via_pad(v: boardrules.Via, layer: str) -> Pad:
    return Pad("via", "", v.net, v.at, [layer], [Shape([v.at, v.at], v.size / 2)], v.size / 2)


def _contact(a: Shape, b: Shape) -> tuple[float, float]:
    """A place where shape a, a track, a via or a pad, meets b."""
    ends = [a.points[0], a.points[-1]] if a.half else a.points
    return min(ends, key=lambda p: gap(Shape([p, p], EPS), b))


def _meeting(t: boardrules.Track, shape: Shape) -> tuple[float, float]:
    """The point of the track's line nearest the shape's middle that lies in the shape, or its nearest."""
    steps = [i / 50 for i in range(51)]
    points = [
        (t.start[0] + k * (t.end[0] - t.start[0]), t.start[1] + k * (t.end[1] - t.start[1])) for k in steps
    ]
    held = [p for p in points if shape.holds(p)]
    if held:
        return held[len(held) // 2]
    return min(points, key=lambda p: gap(Shape([p, p], EPS), shape))


def _closest(ones: list[Pad], others: list[Pad]) -> tuple[float, Pad, Pad]:
    return min(((pad_gap(a, b), a, b) for a in ones for b in others), key=lambda x: x[0])


def _rectifiers(parts: list[Part]) -> list[Part]:
    """The diodes on a net that carry a coil's current on: no clamp, and none marked as not fitted."""
    return [
        d
        for d in parts
        if is_a(d, "D") and d.fitted and len(d.nets()) == 2 and not CLAMP_RE.search(f"{d.symbol} {d.value}")
    ]


def _best(ic: Part, inputs: list[Pad], switch: list[Pad]) -> list[Pad]:
    """The pins the power stage takes its input by: PVIN before VIN before a quiet supply pin; where a part
    holds several regulators, those of the switch pin's own number."""
    names = {p.number: ic.names.get(p.number, "") for p in inputs}
    wanted = {re.sub(r"\D", "", ic.names.get(p.number, "")) for p in switch} - {""}
    same = [p for p in inputs if re.sub(r"\D", "", names[p.number]) in wanted]
    inputs = same or inputs
    prefix = [p for p in inputs if any(ic.names.get(s.number, "").startswith("VREG_") for s in switch)]
    power = [p for p in (prefix or inputs) if POWER_INPUT_RE.match(names[p.number])]
    loud = [p for p in inputs if not QUIET_INPUT_RE.match(names[p.number])]
    return power or loud or inputs


def _ground_nets(board: Board) -> set[str]:
    """The nets a pin named as ground stands on, and those KiCad's own ground names name."""
    nets = {p.net for part in board.parts.values() if is_ic(part) for p in _pins(part, GROUND_RE)}
    named = {p.net for part in board.parts.values() for p in part.pads}
    return {n for n in nets if n} | {n for n in named if re.match(r"^/?[PAD]?GND[A-Z]*$", n, re.I)}


def _capacitors(board: Board, net: str, returns: list[str], least: float) -> tuple[list[Part], list[str]]:
    """The fitted capacitors between `net` and a net of `returns` of at least `least` farads, and each other
    one with why it does not count."""
    good, out = [], []
    for part in board.parts.values():
        nets = part.nets()
        if len(nets) != 2 or net not in nets or not is_a(part, "C"):
            continue
        if next(n for n in nets if n != net) not in returns:
            continue
        farads = ratings.part_value(part.value)
        if not part.fitted:
            out.append(f"{part.ref}, {part.why_not}")
        elif farads is None and least:
            out.append(f"{part.ref}, whose value `{part.value}` is no capacitance")
        elif farads is not None and farads < least * (1 - 1e-9):
            out.append(f"{part.ref}, {part.value}")
        else:
            good.append(part)
    return good, out


def _outline(s: Shape) -> list[tuple[float, float]]:
    if not s.half:
        return s.points
    return [
        (x + s.half * math.cos(k * math.pi / 8), y + s.half * math.sin(k * math.pi / 8))
        for x, y in s.points
        for k in range(16)
    ]


def _hull(points: list[tuple[float, float]]) -> list[tuple[float, float]]:
    """The convex hull, by Andrew's monotone chain."""
    pts = sorted(set(points))
    if len(pts) < 3:
        return pts
    halves = []
    for run in (pts, pts[::-1]):
        chain: list[tuple[float, float]] = []
        for p in run:
            while len(chain) > 1 and _turn(chain[-2], chain[-1], p) <= 0:
                chain.pop()
            chain.append(p)
        halves.append(chain[:-1])
    return halves[0] + halves[1]


def _turn(a, b, c) -> float:
    return (b[0] - a[0]) * (c[1] - a[1]) - (b[1] - a[1]) * (c[0] - a[0])


def _area(points: list[tuple[float, float]]) -> float:
    return boardrules._shoelace(points) if len(points) > 2 else 0.0


def _cells(shapes: list[Shape]) -> set[tuple[int, int]]:
    """The squares of STEP whose middle a shape holds: the area of overlapping copper, counted once."""
    out: set[tuple[int, int]] = set()
    for s in shapes:
        x0, y0, x1, y1 = s.box
        for x in range(math.ceil(x0 / STEP), math.floor(x1 / STEP) + 1):
            for y in range(math.ceil(y0 / STEP), math.floor(y1 / STEP) + 1):
                if (x, y) not in out and s.holds((x * STEP, y * STEP)):
                    out.add((x, y))
    return out


# ---------------------------------------------------------------- the run


def read_rules(path: Path = RULES) -> dict:
    keys = ("about", "documents", "input_farads", "rules", "shield", "ics")
    data = ratings._keys(path.name, ratings._json(path), keys)
    for name, entry in [
        *data["rules"].items(),
        ("shield", data["shield"]),
        ("input_farads", data["input_farads"]),
    ]:
        boardrules._where(f"{path.name}: {name}", entry.get("where"))
        if entry["document"] not in data["documents"]:
            raise Refusal(f"{path.name}: {name}: document `{entry['document']}` is not under `documents`")
    return data


def read_stated(folder: Path, board: Board) -> dict:
    """This check's part of power.json: `parts`, the pins of a regulator whose symbol does not name them,
    each with a `source`; `not_regulators`, the inductors that are none, each with why."""
    part = powerfile.section(folder, CHECK)
    if part is None:
        return {}
    data = ratings._keys(PROJECT_FILE, part, (), ("parts", "not_regulators"))
    for ref, row in ratings._object(PROJECT_FILE, data.get("parts", {}), "parts").items():
        at = f"{PROJECT_FILE}: parts: {ref}"
        if ref not in board.parts:
            raise Refusal(f"{at}: is not on the board")
        roles = ("switch", "input", "output", "ground", "feedback")
        ratings._keys(at, row, ("source",), roles)
        ratings._text(f"{at}: source", row["source"])
        for role in roles:
            for name in ratings._names(f"{at}: {role}", row[role]) if role in row else []:
                if not _named(board.parts[ref], [name]):
                    raise Refusal(f"{at}: {role}: {ref} has no pin {name}")
        named = {p.number for p in _pins(board.parts[ref], SWITCH_RE)}
        if "switch" in row and named - {p.number for p in _named(board.parts[ref], row["switch"])}:
            raise Refusal(f"{at}: switch: leaves out a pin the symbol names as switching")
    for ref, why in ratings._object(PROJECT_FILE, data.get("not_regulators", {}), "not_regulators").items():
        ratings._text(f"{PROJECT_FILE}: not_regulators: {ref}", why)
        if ref not in board.parts:
            raise Refusal(f"{PROJECT_FILE}: not_regulators: {ref} is not on the board")
    return data


def judge(pcb: Path, sch: Path | None) -> Judge:
    board = read_board(Path(pcb).read_text(encoding="utf-8"))
    if sch is not None:
        read_symbols(Path(sch), board)
    held = Judge(board, read_rules(), read_stated(Path(pcb).parent, board))
    held.run()
    return held


def gate(project, out, strict: bool, cli) -> dict:
    """The DRC gate's part: red on a failure, and with --strict on what was not judged."""
    try:
        held = judge(project.pcb, project.sch)
        found = held.found
    except Exception as exc:  # a fault of the tool is no pass: the gate is red and names it
        why = f"{CHECK}: not run: {exc}"
        return {
            "red": True,
            "summary": f"{CHECK}: not run",
            "failures": [why],
            "warnings": [],
            "measured": [],
        }
    fails = [f.line for f in found if f.status == "fail"]
    unjudged = [f.line for f in found if f.status != "fail"]
    return {
        "red": bool(fails) or (strict and bool(unjudged)),
        "summary": f"{CHECK}: {len(fails)} fail, {len(unjudged)} not judged" if found else "",
        "failures": fails + (unjudged if strict else []),
        "warnings": [] if strict else unjudged,
        "measured": held.notes,
    }


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="reglayout.py", description=__doc__.splitlines()[0])
    ap.add_argument("project", help="a project folder, or a .kicad_pcb")
    ap.add_argument("--strict", action="store_true", help="what was not judged fails too")
    ap.add_argument("--json", action="store_true")
    args = ap.parse_args(argv)
    path = Path(args.project)
    boards = sorted(path.glob("*.kicad_pcb")) if path.is_dir() else [path]
    if len(boards) != 1 or not boards[0].is_file():
        print(f"regulator-layout: refused: {path} holds {len(boards)} boards; name 1")
        return 2
    sch = boards[0].with_suffix(".kicad_sch")
    try:
        held = judge(boards[0], sch if sch.is_file() else None)
    except (ValueError, OSError) as exc:
        print(f"regulator-layout: refused: {exc}")
        return 2
    fails = sum(f.status == "fail" for f in held.found)
    left = len(held.found) - fails
    if args.json:
        print(json.dumps({"findings": [f.line for f in held.found], "measured": held.notes}, indent=2))
    else:
        for line in [*held.notes, *(f.line for f in held.found)]:
            print(line)
        print(f"REGULATOR LAYOUT: {fails} fail, {left} not judged")
    return 1 if fails or (args.strict and left) else 0


if __name__ == "__main__":
    sys.exit(main())
