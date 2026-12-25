#!/usr/bin/env python3
"""partclearance — parts that hit each other, hang off the board, or stand where a plug has to go.

KiCad's courtyard check sees 2 footprints that overlap on 1 side of the board, and only where both draw a
courtyard and the project leaves the check on. The DRC gate (tools/workcenter) asks this module too, for
every footprint of the .kicad_pcb, whatever its reference, its library, its BOM flag or its DNP mark says:

    off-board   a part whose whole body lies off the board
    overhang    a body over the board's edge. A connector may pass it on the side its plug comes from
    edge        a connector whose footprint draws where the board has to end (`PCB Edge`): the board ends
                somewhere else. A USB plug's own body against the board in front of its receptacle
    blocked     a part, or its screw, in front of a side-entry connector, in its plug's way
    plugs       2 connectors side by side whose plugs do not both fit
    bodies      2 bodies in 1 place on 1 side, courtyard drawn or not, check on or off
    leads       a through-hole lead that comes out into a body on the other side
    height      a part taller than the space the project states over or under the board
    stated      a line of mechanical.json the board contradicts

What is read, and from where:

    body        the hull of the part's Fab drawing; its courtyard, then its pads, where it draws none
    connector   a part whose footprint or symbol library, footprint text or designator says so
    side entry  the footprint's name, description or tags say horizontal or right angle, or it draws a board
                edge. A top-entry connector's plug is in its courtyard: KiCad's library convention F5.3 has
                the courtyard include the clearance for mating, so `courtyards_overlap` holds it
    its mouth   the way from its pads to its drawn board edge; with none drawn, the side its body reaches
                furthest past its numbered pads. Of the 144 side-entry footprints of KiCad 10.0.8's
                libraries that draw an edge, that side is the drawn one on 128, undecided on 15 and
                wrong on 1 (BJB 46.110.1001). Undecided: not judged

What no file says a project states once, in `mechanical.json` beside the board:

    {"enclosure": {"above_mm": 8.0, "below_mm": 2.5, "source": "<drawing, page>"},
     "heights": {"C12": {"mm": 7.7, "source": "<datasheet, page>"},
                 "Resistor_SMD:R_0603_1608Metric": {"mm": 0.55, "source": "..."},
                 "J2": {"mm": 8.5, "tail_mm": 1.9, "source": "..."}},
     "overhang": {"U3": {"mm": 6.0, "source": "<the module maker's layout note, page>"}},
     "mates": {"J4": {"to": "left", "length_mm": 6.3, "width_mm": 8.0, "source": "<drawing, page>"}}}

`enclosure` is the space free over each face of the board, or {"none": "<why>"}. A board with a mounting
hole is mounted in or on something: without `enclosure` it is not judged, and fails with --strict. With
one, each part needs a height: by its reference, its value or its footprint. `tail_mm` is how far a
through-hole part's leads stand out of the other face, `over_mm` the space free under a heatsink or a shield
that stands over other parts. `edge_mm` is how far the board goes past the edge the connector's footprint
draws (under 0: how far it ends short), where the project means it. `to` is left, right, top or bottom of the
board as drawn, `up` for a plug from above, `none` for a connector nothing plugs into. Numbers are
the maker's.
Standard library only; no engine.
"""

from __future__ import annotations

import json
import math
import os
import re
import sys
from dataclasses import dataclass, field
from pathlib import Path

import hostos
import kicadgen
import legend
from kicadgen import atoms, child, children
from legend import Point

ROOT = Path(__file__).resolve().parent.parent
PACK = ROOT / "rules" / "part-clearance.json"
PROJECT_FILE = "mechanical.json"
ID = "part-clearance"
# The documents this file cites, by their ids in rules/references/index.json (`workcenter references rules`).
CITES = {
    "kicad-klc-f5.3": "F5.3: the courtyard includes any extra clearance for mating connectors",
}
EPS = 0.01  # mm: the grid the library convention draws courtyards on; 2 bodies that share less only touch
SIDES = {"left": (-1.0, 0.0), "right": (1.0, 0.0), "top": (0.0, -1.0), "bottom": (0.0, 1.0)}
UP, NO_PLUG = "up", "none"

SIDE_RE = re.compile(r"horizontal|right[-_ ]?angle|angled|side[-_ ]?entry|edge[-_ ]?mount", re.I)
UP_RE = re.compile(r"vertical|top[-_ ]?entry|straight|hinged", re.I)
EDGE_RE = re.compile(r"\b(?:pcb|board|panel)\s+(?:connector\s+)?edge", re.I)
CONNECTOR_REF_RE = re.compile(r"(?:J|P|X|CN|CON|USB|SK)\d+[A-Z]?$")
# In a part's name, and in its description, where "socket" and "header" also say what stands beside the part.
CONNECTOR_NAME_RE = re.compile(
    r"(?:^|[^a-z])(?:connector|conn|receptacle|socket|jack|header|plug)(?![a-z])", re.I
)
CONNECTOR_TEXT_RE = re.compile(r"\b(?:connector|receptacle|jack)\b", re.I)
# A footprint with these words that has no lead, no paste and no 3D body is flat copper: nothing stands on it.
FLAT_RE = re.compile(
    r"testpoint|test[-_ ]point|fiducial|nettie|net[-_ ]tie|solderjumper|solder[-_ ]jumper", re.I
)
HOLE_RE = re.compile(r"mounting[-_ ]?hole", re.I)
# Parts named J or P that no plug goes into: a wire soldered in, bare copper, a screw's hole.
NOT_MATED_RE = re.compile(
    rf"{FLAT_RE.pattern}|{HOLE_RE.pattern}|solder[-_ ]?wire|batteryholder|^battery:", re.I
)
# A part a finger reaches at the edge, and a radio module, whose antenna its maker may want off the
# board: that it hangs over is likely meant, so it is asked, not failed.
MEANT_RE = re.compile(r"button_switch|(?:^|:)SW_|potentiometer|encoder|rf_module", re.I)
# A part that stands over others by design, on posts or on their tops.
COVER_RE = re.compile(r"heat[-_ ]?sink|shield(?![a-z])|cover(?![a-z])|(?:^|[_:])lid(?![a-z])", re.I)
ANTENNA_RE = re.compile(r"^antenna$", re.I)
VIA_MM = (
    0.5  # KiCad's library draws a thermal via with a hole of 0.2 to 0.3 mm; a lead's hole is wider than this
)
MECHANICAL_PAD_RE = re.compile(r"^(?:|MP\d*|SH\d*|S\d+|SHIELD|~)$", re.I)


@dataclass
class Item:
    """A footprint of the board, every shape in board coordinates."""

    ref: str
    name: str
    value: str
    side: str
    x: float
    y: float
    rot: float
    text: str  # its description and tags
    symbol: str = ""  # its symbol's library id
    body: list[Point] = field(default_factory=list)  # a convex hull
    drawn: str = "body"  # what the hull was read from: body (Fab), courtyard, pads
    pads: list[Point] = field(default_factory=list)  # the numbered pads' centres
    leads: list[tuple[str, float, float, float]] = field(default_factory=list)  # pad, x, y, drill
    node: list = field(repr=False, default_factory=list)
    dnp: bool = False
    fenced: bool = False  # it draws a courtyard

    @property
    def flat(self) -> bool:
        if not (FLAT_RE.search(self.name) and not HOLE_RE.search(self.name)):
            return False
        if children(self.node, "model") or self.leads:
            return False
        return not any("Paste" in str(a) for p in children(self.node, "pad") for a in _layers(p))

    @property
    def hole(self) -> bool:
        """A screw's hole: named so, or 1 hole and nothing else."""
        return bool(HOLE_RE.search(self.name)) or (
            len(children(self.node, "pad")) == 1 and not self.pads and not self.leads and self.drawn != "body"
        )

    @property
    def connector(self) -> bool:
        if NOT_MATED_RE.search(self.name) or NOT_MATED_RE.search(self.symbol) or COVER_RE.search(self.name):
            return False
        return bool(
            re.match(r"connector", self.name, re.I)
            # A chip drawn with a generic connector's symbol keeps its package's library.
            or (re.match(r"connector", self.symbol, re.I) and not re.match(r"package_", self.name, re.I))
            or CONNECTOR_REF_RE.match(self.ref)
            or CONNECTOR_NAME_RE.search(self.name)
            or CONNECTOR_TEXT_RE.search(self.text)
        )

    @property
    def where(self) -> str:
        note = ", marked DNP: its place is held for it" if self.dnp else ""
        return f"{self.ref} ({self.name}) at ({_mm(self.x)}, {_mm(self.y)}) mm on {self.side}.Cu{note}"


@dataclass
class Mouth:
    d: Point  # the way the plug comes from, a unit vector on the board
    face: float  # the body's furthest point that way, as a projection on d
    lo: float  # the plug's sides, as projections on the way across
    hi: float
    edge: tuple[float, float, float] | None = None  # the drawn board edge: its place on d, its 2 ends across
    length: float | None = None
    plug: dict | None = None  # the family's row of the rule file, or the project's

    @property
    def across(self) -> Point:
        return (-self.d[1], self.d[0])


@dataclass
class Found:
    rule: str
    line: str
    fail: bool = True


def _mm(v: float) -> str:
    return f"{v:.2f}"


def _layers(pad: list) -> list:
    return atoms(child(pad, "layers") or ["layers"])


def _dot(p: Point, d: Point) -> float:
    return p[0] * d[0] + p[1] * d[1]


def _span(points: list[Point], d: Point) -> tuple[float, float]:
    at = [_dot(p, d) for p in points]
    return min(at), max(at)


def _turned(rot: float, d: Point) -> Point:
    return legend.to_board(0.0, 0.0, rot, *d)


def _side_name(d: Point) -> str:
    return max(SIDES, key=lambda s: _dot(SIDES[s], d))


# ---------------------------------------------------------------- the board


def symbols(sch: Path | None) -> dict[str, str]:
    """Each reference's symbol library id, from the schematic and its sheets beside it."""
    out: dict[str, str] = {}
    if sch is None:
        return out
    for path in sorted(sch.parent.glob("*.kicad_sch")):
        root = kicadgen.parse(path.read_text(encoding="utf-8"))
        for node in children(root, "symbol"):
            lib = child(node, "lib_id")
            for prop in children(node, "property"):
                if lib and str(prop[1]) == "Reference":
                    out[str(prop[2])] = str(atoms(lib)[0])
    return out


def read_items(root: list, lib_ids: dict[str, str] | None = None) -> list[Item]:
    out = []
    for n, node in enumerate(children(root, "footprint"), 1):
        props = {str(p[1]): str(p[2]) for p in children(node, "property") if len(p) > 2}
        ref = props.get("Reference", "") or f"footprint {n}"
        at = legend._numbers(node, "at", f"footprint {ref}")
        rot = at[2] if len(at) > 2 else 0.0
        origin = (at[0], at[1], rot)
        said = [str(a) for h in ("descr", "tags") for a in atoms(child(node, h) or [h])]
        item = Item(
            ref,
            str(node[1]),
            props.get("Value", ""),
            "B" if legend._layer(node).startswith("B.") else "F",
            *origin,
            " ".join(said),
            (lib_ids or {}).get(ref, ""),
            node=node,
            dnp="dnp" in atoms(child(node, "attr") or ["attr"]),
        )
        court, fab, copper = [], [], []
        for shape in node[1:]:
            if not isinstance(shape, list) or not str(shape[0]).startswith("fp_"):
                continue
            if str(shape[0]).startswith("fp_text"):
                continue
            points = [legend.to_board(*origin, *p) for p in legend._path(shape)]
            layer = legend._layer(shape)
            if layer.endswith(".CrtYd"):
                court += points
            elif layer.endswith(".Fab"):
                fab += points
        lands = [p for p in children(node, "pad") if "smd" in [str(a) for a in p[2:4]]]
        for pad in children(node, "pad"):
            pat = legend._numbers(pad, "at", f"{ref} pad {pad[1]}")
            cx, cy = legend.to_board(*origin, pat[0], pat[1])
            w, h = legend._xy(child(pad, "size") or ["size", "0", "0"])
            copper += legend._pad_corners(cx, cy, w, h, pat[2] if len(pat) > 2 else 0.0)
            number = str(pad[1])
            if not MECHANICAL_PAD_RE.match(number):
                item.pads.append((cx, cy))
            drill = [float(a) for a in atoms(child(pad, "drill") or ["drill"]) if str(a) != "oval"]
            # A small plated hole among the surface lands of its own number is a thermal via, not a lead.
            via = bool(drill) and min(drill[:2]) <= VIA_MM and _in_lands(pat, number, lands)
            if "thru_hole" in [str(a) for a in pad[2:4]] and drill and number and not via:
                item.leads.append((number, cx, cy, min(drill[:2])))
        if HOLE_RE.search(item.name) or FLAT_RE.search(item.name):
            item.leads = []
        for name, points in (("body", fab), ("courtyard", court), ("pads", copper)):
            if points:
                item.body, item.drawn = legend._hull(points), name
                break
        item.fenced = bool(court)
        out.append(item)
    return out


def _in_lands(at: list[float], number: str, lands: list) -> bool:
    corners = []
    for land in lands:
        if str(land[1]) == number:
            lx, ly = legend._xy(child(land, "at"))
            w, h = legend._xy(child(land, "size") or ["size", "0", "0"])
            corners += legend._pad_corners(lx, ly, w, h, 0.0)
    box = legend._bounds(corners)
    return box is not None and box[0] <= at[0] <= box[2] and box[1] <= at[1] <= box[3]


def outline(root: list) -> list[tuple[Point, Point]]:
    """The segments of the board's outer edge: Edge.Cuts without the cutouts inside it."""
    board = legend.read_board(root)
    key = lambda p: (round(p[0], 2), round(p[1], 2))  # noqa: E731
    parent: dict = {}

    def find(a):
        while parent.setdefault(a, a) != a:
            parent[a] = parent[parent[a]]
            a = parent[a]
        return a

    for a, b in board.edges:
        parent[find(key(a))] = find(key(b))
    loops: dict = {}
    for seg in board.edges:
        loops.setdefault(find(key(seg[0])), []).append(seg)
    outer = []
    for name, segs in loops.items():
        inner = any(
            other != name and legend.inside(legend.Board(edges=rest), segs[0][0])
            for other, rest in loops.items()
        )
        outer += [] if inner else segs
    return outer


def _near(p: Point, a: Point, b: Point) -> float:
    dx, dy = b[0] - a[0], b[1] - a[1]
    n = dx * dx + dy * dy
    t = 0.0 if n == 0 else max(0.0, min(1.0, ((p[0] - a[0]) * dx + (p[1] - a[1]) * dy) / n))
    return math.hypot(p[0] - a[0] - t * dx, p[1] - a[1] - t * dy)


def reach(edges, d: Point, lo: float, hi: float) -> float | None:
    """How far the board goes along `d`, within the strip `lo`..`hi` across it."""
    across, best = (-d[1], d[0]), None
    for a, b in edges:
        ua, ub = _dot(a, across), _dot(b, across)
        if max(ua, ub) < lo or min(ua, ub) > hi:
            continue
        for t in (
            (0.0, 1.0) if ua == ub else [max(0.0, min(1.0, (u - ua) / (ub - ua))) for u in (lo, hi, ua, ub)]
        ):
            p = (a[0] + t * (b[0] - a[0]), a[1] + t * (b[1] - a[1]))
            if lo - 1e-9 <= _dot(p, across) <= hi + 1e-9:
                best = _dot(p, d) if best is None else max(best, _dot(p, d))
    return best


def shared(a: list[Point], b: list[Point]) -> float:
    """How deep 2 convex shapes lie in each other: the least shift that parts them, 0 where they do not
    meet (separating axes)."""
    if len(a) < 3 or len(b) < 3:
        return 0.0
    depth = math.inf
    for poly in (a, b):
        for p, q in zip(poly, poly[1:] + poly[:1], strict=True):
            n = math.hypot(q[0] - p[0], q[1] - p[1])
            axis = ((q[1] - p[1]) / n, (p[0] - q[0]) / n)
            (alo, ahi), (blo, bhi) = _span(a, axis), _span(b, axis)
            depth = min(depth, ahi - blo, bhi - alo)
            if depth <= 0:
                return 0.0
    return depth


def _within(p: Point, poly: list[Point], r: float) -> bool:
    """A round lead of radius `r` that enters a convex shape by more than EPS."""
    ring = [(p[0] + r * math.cos(i * math.pi / 8), p[1] + r * math.sin(i * math.pi / 8)) for i in range(16)]
    return shared(ring, poly) > EPS


# ---------------------------------------------------------------- the way a plug comes from


def drawn_edge(item: Item) -> tuple[str, float, float, float] | None:
    """The board edge the footprint draws: the way out of the part (left, right, top, bottom of the footprint
    as drawn), the line's place and its 2 ends, in the footprint's own frame. It is read from a text that
    names the edge, and the straight line nearest to it: on a drawing layer, else the line of the Fab drawing
    the text stands on."""
    marks = [legend._xy(child(t, "at")) for t in children(item.node, "fp_text") if EDGE_RE.search(str(t[2]))]
    if not marks or not item.pads:
        return None
    mx, my = marks[0]
    body = [legend.to_local(item.x, item.y, item.rot, *p) for p in item.body]
    best = None
    for shape in children(item.node, "fp_line"):
        layer = legend._layer(shape)
        rank = 0 if layer in ("Dwgs.User", "Cmts.User") else 1 if layer.endswith(".Fab") else 2
        (x1, y1), (x2, y2) = legend._path(shape)
        level, upright = abs(y1 - y2) < 1e-6, abs(x1 - x2) < 1e-6
        size = math.hypot(x2 - x1, y2 - y1)
        away = _near((mx, my), (x1, y1), (x2, y2))
        # The library writes the text at 0.5 to 1 mm, beside the line or on it.
        # A shorter line than half the body is the text's arrow.
        blo, bhi = _span(body, SIDES["right" if level else "bottom"])
        if rank == 2 or level == upright or size < (bhi - blo) / 2 or away > (2.5 if rank == 0 else 0.6):
            continue
        if best is None or (rank, round(away, 1), -size) < best[0]:
            best = ((rank, round(away, 1), -size), level, (x1, y1, x2, y2))
    if best is None:
        return None
    level, (x1, y1, x2, y2) = best[1], best[2]
    local = [legend.to_local(item.x, item.y, item.rot, *p) for p in item.pads]
    if level:
        out = 1.0 if y1 > sum(p[1] for p in local) / len(local) else -1.0
        return ("bottom" if out > 0 else "top", y1, min(x1, x2), max(x1, x2))
    out = 1.0 if x1 > sum(p[0] for p in local) / len(local) else -1.0
    return ("right" if out > 0 else "left", x1, min(y1, y2), max(y1, y2))


def leans(item: Item) -> str | None:
    """The side the body reaches furthest past the numbered pads, in the footprint's frame. None where no
    side is ahead of the next by 0.25 mm, or where the pads run along more than half the body that way, as an
    audio jack's do: they then do not say which end is the back."""
    if not item.pads or item.drawn != "body":
        return None
    pads = [legend.to_local(item.x, item.y, item.rot, *p) for p in item.pads]
    body = [legend.to_local(item.x, item.y, item.rot, *p) for p in item.body]
    past = {s: _span(body, d)[1] - _span(pads, d)[1] for s, d in SIDES.items()}
    first, second = sorted(past, key=past.get, reverse=True)[:2]
    (plo, phi), (blo, bhi) = _span(pads, SIDES[first]), _span(body, SIDES[first])
    return first if past[first] - past[second] > 0.25 and phi - plo <= (bhi - blo) / 2 else None


def entry(item: Item, pack: dict) -> str | None:
    """side, up, or None where the footprint does not say."""
    for text in (item.name, item.text):
        up, side = UP_RE.search(text), SIDE_RE.search(text)
        if bool(up) != bool(side):
            return UP if up else "side"
    if drawn_edge(item):
        return "side"
    return next((e["entry"] for e in pack["entries"] if re.search(e["footprint"], item.name)), None)


def family(item: Item, pack: dict) -> dict | None:
    text = f"{item.name.split(':')[-1]} {item.text}"
    return next((p for p in pack["plugs"] if re.search(p["footprint"], text, re.I)), None)


def mouth(item: Item, pack: dict, stated: dict | None) -> Mouth | str | None:
    """Where a connector's plug comes from; None for one no plug reaches from the side; a line that says
    what the project has to state where the footprint does not show it."""
    if stated and stated["to"] in (UP, NO_PLUG):
        return None
    way, edge = entry(item, pack), drawn_edge(item)
    if stated:
        d = SIDES[stated["to"]]
    elif way == UP:
        return None
    elif way is None:
        return "its footprint does not say if the plug comes from above or from the side"
    else:
        local = edge[0] if edge else leans(item)
        if local is None:
            return "its footprint does not show which side the plug comes from"
        d = _turned(item.rot, SIDES[local])
    across = (-d[1], d[0])
    lo, hi = _span(item.body, across)
    plug = family(item, pack) or stated  # a document of the rule file before the project's word
    if plug and plug.get("width_mm"):
        mid = (lo + hi) / 2
        lo, hi = mid - plug["width_mm"] / 2, mid + plug["width_mm"] / 2
    line = None
    if edge:
        way_out, place, a, b = edge
        ends = [(p, place) if way_out in ("top", "bottom") else (place, p) for p in (a, b)]
        ends = [legend.to_board(item.x, item.y, item.rot, *p) for p in ends]
        if _dot(_turned(item.rot, SIDES[way_out]), d) > 0.99:
            line = (_dot(ends[0], d), *sorted(_dot(p, across) for p in ends))
    length = max((row.get("length_mm") or 0.0 for row in (stated, plug) if row), default=0.0) or None
    return Mouth(d, _span(item.body, d)[1], lo, hi, line, length, plug)


# ---------------------------------------------------------------- mechanical.json

SECTIONS = {
    "enclosure": ("above_mm", "below_mm", "source", "none"),
    "heights": ("mm", "tail_mm", "over_mm", "source"),
    "overhang": ("mm", "source"),
    "mates": ("to", "length_mm", "width_mm", "edge_mm", "source"),
}


def read_statement(folder: Path) -> tuple[dict, list[str]]:
    """mechanical.json, and a line for each thing in it the tool cannot take."""
    path = folder / PROJECT_FILE
    if not path.is_file():
        return {}, []
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        return {}, [f"{PROJECT_FILE}: {exc}"]
    if not isinstance(data, dict):
        return {}, [f"{PROJECT_FILE}: not an object of {', '.join(SECTIONS)}"]
    faults: list[str] = []
    out: dict = {}
    for key, value in data.items():
        if key not in SECTIONS or not isinstance(value, dict):
            faults.append(f"{PROJECT_FILE}: {key!r} is not 1 of {', '.join(SECTIONS)}, each an object")
            continue
        rows = {"": value} if key == "enclosure" else value
        good = {}
        for name, row in rows.items():
            why = _row_fault(key, row)
            if why:
                faults.append(f"{PROJECT_FILE}: {key}{f' {name}' if name else ''}: {why}")
            else:
                good[name] = row
        out[key] = good.get("") if key == "enclosure" else good
    return out, faults


def _row_fault(key: str, row: object) -> str:
    if not isinstance(row, dict):
        return f"not an object of {', '.join(SECTIONS[key])}"
    extra = [k for k in row if k not in SECTIONS[key]]
    if extra:
        return f"{extra[0]!r} is not 1 of {', '.join(SECTIONS[key])}"
    for k, v in row.items():
        least = -1000 if k == "edge_mm" else 0
        if k.endswith("mm") and (
            isinstance(v, bool) or not isinstance(v, (int, float)) or not least <= v < 1000
        ):
            return f"{k} is {v!r}, not a number of mm{'' if least else ' from 0'}"
        if not k.endswith("mm") and not (isinstance(v, str) and v.strip()):
            return f"{k} is empty"
    if key == "enclosure":
        if "none" in row:
            return "" if len(row) == 1 else '"none" stands alone, with the reason'
        need = ("above_mm", "below_mm", "source")
    else:
        need = {"heights": ("mm", "source"), "overhang": ("mm", "source"), "mates": ("to", "source")}[key]
    for k in need:
        if k not in row:
            return f"no {k}"
    if key == "mates" and row["to"] not in (*SIDES, UP, NO_PLUG):
        return f"to is {row['to']!r}, not 1 of {', '.join((*SIDES, UP, NO_PLUG))}"
    return ""


# ---------------------------------------------------------------- the rules


def read_pack(path: Path = PACK) -> dict:
    return json.loads(path.read_text(encoding="utf-8"))


def cite(pack: dict, row: dict) -> str:
    doc = pack["documents"][row["document"]]
    name = ", ".join(x for x in (doc["issuer"], doc["title"], doc.get("revision", "")) if x)
    return f"{name}, {row['where'].split(':')[0]}, {doc['url']}, read {doc['read']}"


def judge(root: list, pack: dict, said: dict, lib_ids: dict[str, str] | None = None) -> list[Found]:
    items = read_items(root, lib_ids)
    edges = outline(root)
    found: list[Found] = []
    refs = {i.ref for i in items}
    for key in ("overhang", "mates"):
        for ref in said.get(key, {}):
            if ref not in refs:
                found.append(
                    Found("stated", f"{PROJECT_FILE} names {ref} in {key}, and the board has no {ref}")
                )
    names = refs | {i.name for i in items} | {i.value for i in items}
    for name in said.get("heights", {}):
        if name not in names:
            found.append(
                Found(
                    "stated",
                    f"{PROJECT_FILE} gives a height for {name}, which is no part, value "
                    "or footprint of the board",
                )
            )
    mouths: dict[int, Mouth] = {}
    unknown: dict[int, str] = {}
    for n, item in enumerate(items):
        row = said.get("mates", {}).get(item.ref)
        if not item.body or item.flat or not (item.connector or row):
            continue
        if row:
            lies = _mates_lie(item, row, pack)
            found += lies
            row = None if lies else row  # the footprint's own drawing is judged instead
        got = mouth(item, pack, row)
        if isinstance(got, str):
            unknown[n] = got
        elif got:
            mouths[n] = got
        elif not item.fenced and (row or {}).get("to") != NO_PLUG:
            found.append(
                Found(
                    "blocked",
                    f"{item.where}: its plug comes from above, and its footprint draws no "
                    "courtyard to keep that place free: draw one round the plug's body",
                    False,
                )
            )
    for why in dict.fromkeys(unknown.values()):
        of = [items[n] for n, w in unknown.items() if w == why]
        found.append(
            Found(
                "blocked",
                f"{', '.join(f'{i.ref} ({i.name})' for i in of)}: {why}; state it in "
                f'{PROJECT_FILE}: "mates": {{"{of[0].ref}": {{"to": "left", "source": "<drawing, page>"}}}} '
                f"(left, right, "
                "top, bottom, up, or none where nothing plugs in)",
                False,
            )
        )
    if not edges:
        found.append(
            Found("overhang", "the board has no outline on Edge.Cuts: no body can be held to it", False)
        )
    else:
        found += _over_edge(items, mouths, unknown, edges, pack, said.get("overhang", {}))
        found += _at_edge(items, mouths, edges, pack, said.get("mates", {}))
    found += _in_the_way(items, mouths, edges, pack)
    found += _meet(items, said.get("heights", {}))
    found += _heights(items, said)
    return found


def _mates_lie(item: Item, row: dict, pack: dict) -> list[Found]:
    way, edge, known = entry(item, pack), drawn_edge(item), family(item, pack) or {}
    to = row["to"]
    out = []
    for key in ("length_mm", "width_mm"):
        if key in row and row[key] < known.get(key, 0.0):
            out.append(
                Found(
                    "stated",
                    f"{PROJECT_FILE} gives {item.ref}'s plug {key} {row[key]}, and a "
                    f"{known['family']} plug's is {known[key]} ({cite(pack, known)}): correct the line",
                )
            )
    says = ""
    if to == NO_PLUG:
        says = (
            f"it is a {known['family']} receptacle"
            if known
            else "its footprint draws a board edge"
            if edge
            else ""
        )
    elif way == UP and to != UP:
        says = "its footprint is a top-entry one"
    elif edge or way == "side":
        local = edge[0] if edge else leans(item)
        real = _side_name(_turned(item.rot, SIDES[local])) if local else ""
        if to == UP:
            says = "its footprint is a side-entry one"
        elif real and real != to:
            says = f"its footprint's drawing has the plug come from the {real}"
    if says:
        comes = "has no plug go into" if to == NO_PLUG else f"has a plug come from {to} into"
        out.append(
            Found(
                "stated",
                f"{PROJECT_FILE} {comes} {item.ref}, and {says} ({item.name}): correct the line, "
                "or turn the part",
            )
        )
    return out


def _over_edge(items, mouths, unknown, edges, pack, stated) -> list[Found]:
    out = []
    tol = pack["outline_tolerance_mm"]
    ring = legend.Board(edges=edges)
    for n, item in enumerate(items):
        if not item.body or item.flat:
            continue
        off = [p for p in item.body if not legend.inside(ring, p)]
        far = {p: min(_near(p, a, b) for a, b in edges) for p in off}
        row = stated.get(item.ref)
        on = any(legend.inside(ring, p) for p in item.body) or any(
            shared(item.body, _thin(s)) > 0 for s in edges
        )
        if not on:
            out.append(
                Found("off-board", f"{item.where}: its whole body lies off the board: move it onto the board")
            )
            continue
        if n in unknown and row is None:
            continue  # its plug may come over this edge: the line that asks which side stays open
        way = mouths.get(n)
        marks = [t for t in children(item.node, "fp_text") if ANTENNA_RE.match(str(t[2]))]
        if marks and row is None:  # a module whose maker's antenna area is what lies off the board
            at = legend.to_board(item.x, item.y, item.rot, *legend._xy(child(marks[0], "at")))
            if not legend.inside(ring, at):
                continue
        if way:  # over the edge on the plug's side, and on the board behind that point
            deep = way.face - _span(item.body, way.d)[0]
            far = {p: v for p, v in far.items() if not _behind(ring, p, way.d, deep)}
        worst = max(far, key=far.get, default=None)
        over = far[worst] if worst else 0.0
        if row is None:
            if over > tol["value"]:
                kind = {
                    "body": "body",
                    "courtyard": "courtyard (it draws no body)",
                    "pads": "pads (it draws no body)",
                }
                out.append(
                    Found(
                        "overhang",
                        f"{item.where}: its {kind[item.drawn]} hangs {_mm(over)} mm over the board's edge at "
                        f"({_mm(worst[0])}, {_mm(worst[1])}) mm; limit {tol['value']} mm, a routed edge's "
                        f"tolerance "
                        f"({cite(pack, tol)}). Move it in; where its maker has it hang over, state that in "
                        f"{PROJECT_FILE}: "
                        f'"overhang": {{"{item.ref}": {{"mm": {_mm(over)}, "source": "<drawing, page>"}}}}',
                        not MEANT_RE.search(item.name),
                    )
                )
        elif abs(over - row["mm"]) > tol["value"]:
            out.append(
                Found(
                    "stated",
                    f"{PROJECT_FILE} has {item.ref} hang {row['mm']} mm over the edge, and it "
                    f"hangs {_mm(over)} mm on the board: correct the line or move the part",
                )
            )
    return out


def _thin(seg) -> list[Point]:
    """An edge segment as a shape with an inside, for `shared`."""
    (ax, ay), (bx, by) = seg
    n = math.hypot(bx - ax, by - ay) or 1.0
    nx, ny = -(by - ay) / n * 1e-6, (bx - ax) / n * 1e-6
    return [(ax + nx, ay + ny), (bx + nx, by + ny), (bx - nx, by - ny), (ax - nx, ay - ny)]


def _behind(ring, p: Point, d: Point, deep: float) -> bool:
    steps = max(1, math.ceil(deep / 0.1))
    return any(
        legend.inside(ring, (p[0] - d[0] * deep * i / steps, p[1] - d[1] * deep * i / steps))
        for i in range(1, steps + 1)
    )


def _at_edge(items, mouths, edges, pack, stated) -> list[Found]:
    out = []
    tol = pack["outline_tolerance_mm"]
    for n, way in mouths.items():
        item, row = items[n], stated.get(items[n].ref) or {}
        lo, hi = _span(item.body, way.across)
        if not way.edge and not (way.plug and "gap_mm" in way.plug):
            continue  # a cable's housing over the board, as a wire connector's, is free to stand anywhere
        free = (way.plug or {}).get("gap_mm", 0.0)
        ends = reach(edges, way.d, way.lo, way.hi)
        ahead = ends - way.face if ends is not None else 0.0
        if ahead > free + tol["value"]:
            what = f"{way.plug['family']} plug" if free else "plug"
            why = f"{free} mm ({cite(pack, way.plug)}) and " if free else ""
            out.append(
                Found(
                    "edge",
                    f"{item.where}: the board goes {_mm(ahead)} mm past its mouth, so the {what}'s "
                    f"body meets the board; limit {_mm(free + tol['value'])} mm: {why}{tol['value']} mm, a "
                    f"routed edge's "
                    f"tolerance ({cite(pack, tol)}). Move it {_mm(ahead)} mm to the {_side_name(way.d)}, or "
                    f"turn it to "
                    "face the edge",
                )
            )
            continue
        if not way.edge:
            continue
        place, a, b = way.edge
        ends = reach(edges, way.d, max(lo, a) if a < hi else lo, min(hi, b) if b > lo else hi)
        gap = ends - place if ends is not None else 0.0
        if gap < 0 and abs(way.face - place) <= tol["value"]:
            continue  # the line is the body's own front: how far it may stand out is not drawn
        if "edge_mm" in row:
            if abs(gap - row["edge_mm"]) > tol["value"]:
                out.append(
                    Found(
                        "stated",
                        f"{PROJECT_FILE} has the board go {row['edge_mm']} mm past the edge "
                        f"{item.ref}'s footprint draws, and it goes {_mm(gap)} mm: correct the line or move "
                        f"the part",
                    )
                )
        elif abs(gap) > tol["value"]:
            how = f"goes {_mm(gap)} mm past" if gap > 0 else f"ends {_mm(-gap)} mm short of"
            to = way.d if gap > 0 else (-way.d[0], -way.d[1])
            out.append(
                Found(
                    "edge",
                    f"{item.where}: the board {how} the edge its footprint draws (PCB Edge); limit "
                    f"{tol['value']} mm, a routed edge's tolerance ({cite(pack, tol)}). Move it "
                    f"{_mm(abs(gap))} mm to the "
                    f"{_side_name(to)}, or say why it stands there in {PROJECT_FILE}: "
                    f'"mates": {{"{item.ref}": {{"to": "{_side_name(way.d)}", "edge_mm": {_mm(gap)}, '
                    f'"source": "<why>"}}}}',
                    False,
                )
            )
    return out


def _strip(way: Mouth, end: float) -> list[Point]:
    d, u = way.d, way.across
    return [
        (d[0] * f + u[0] * s, d[1] * f + u[1] * s)
        for f, s in ((way.face, way.lo), (end, way.lo), (end, way.hi), (way.face, way.hi))
    ]


def _in_the_way(items, mouths, edges, pack) -> list[Found]:
    out = []
    points = [p for seg in edges for p in seg] + [p for i in items for p in i.body]
    for n, way in mouths.items():
        item = items[n]
        gap = (way.plug or {}).get("gap_mm", 0.0)
        end = way.face + gap + way.length if way.length else max(_span(points, way.d)[1], way.face) + 1.0
        strip = _strip(way, end)
        near = []
        for m, other in enumerate(items):
            if m == n or other.side != item.side or other.flat or not other.body:
                continue
            if shared(strip, other.body) > EPS:
                near.append((max(0.0, _span(other.body, way.d)[0] - way.face), other))
        for ahead, other in sorted(near, key=lambda x: (x[0], x[1].ref))[:3]:
            what = "the screw of its hole stands" if other.hole else "it stands"
            if way.length:
                rule = (
                    (cite(pack, way.plug) if "document" in way.plug else way.plug["source"])
                    if way.plug
                    else ""
                )
                rule = rule or PROJECT_FILE
                limit = f"the plug is {way.length} mm long ({rule})"
                fix = "Move one of the 2"
            else:
                limit = f"nothing says how long {item.ref}'s plug is"
                fix = (
                    f"Move one of the 2, or state the plug's length from its maker's drawing in "
                    f"{PROJECT_FILE}: "
                    f'"mates": {{"{item.ref}": {{"to": "{_side_name(way.d)}", "length_mm": 0.0, "source": '
                    f'"<drawing, page>"}}}}'
                )
            out.append(
                Found(
                    "blocked",
                    f"{item.where}: {other.where} is in its plug's way: {what} "
                    f"{_mm(ahead)} mm in front of the mouth, which opens to the {_side_name(way.d)}; "
                    f"{limit}. {fix}",
                    bool(way.length),
                )
            )
    done = list(mouths.items())
    for i, (n, a) in enumerate(done):
        for m, b in done[i + 1 :]:
            if _dot(a.d, b.d) < 0.99 or items[n].side != items[m].side:
                continue
            blo, bhi = sorted(_dot((b.across[0] * v, b.across[1] * v), a.across) for v in (b.lo, b.hi))
            over = min(a.hi, bhi) - max(a.lo, blo)
            # Where 1 stands behind the other the part itself is in the way, and `blocked` says so.
            alone = min(_span(items[n].body, a.across)[1], _span(items[m].body, a.across)[1]) - max(
                _span(items[n].body, a.across)[0], _span(items[m].body, a.across)[0]
            )
            if over <= EPS or alone > EPS or not (a.plug or b.plug):
                continue
            rows = [w.plug for w in (a, b) if w.plug]
            limit = "; ".join(
                dict.fromkeys(
                    f"{r.get('family', 'the stated')} plug, {r.get('width_mm', 0)} mm wide "
                    f"({cite(pack, r) if 'document' in r else r['source']})"
                    for r in rows
                )
            )
            out.append(
                Found(
                    "plugs",
                    f"{items[n].where} and {items[m].where}: their plugs overlap by {_mm(over)} mm "
                    f"side by side, so only 1 goes in at a time; limit: {limit}. Move them {_mm(over)} mm "
                    f"apart",
                )
            )
    return out


def _meet(items, rows) -> list[Found]:
    out = []
    solid = [i for i in items if i.body and not i.flat]
    covers: dict[str, list[Item]] = {}
    for i, a in enumerate(solid):
        for b in solid[i + 1 :]:
            if a.side == b.side:
                if "pads" in (a.drawn, b.drawn) and a.drawn != b.drawn and (a.hole or b.hole):
                    continue
                deep = shared(a.body, b.body)
                if deep > EPS and (COVER_RE.search(a.name) or COVER_RE.search(b.name)):
                    top, low = (a, b) if COVER_RE.search(a.name) else (b, a)
                    covers.setdefault(top.ref, [top]).append(low)
                elif deep > EPS:
                    out.append(
                        Found(
                            "bodies",
                            f"{a.where} and {b.where}: their bodies are in 1 place, "
                            f"{_mm(deep)} mm into each other; limit: 2 bodies share none. Move 1 of them "
                            f"{_mm(deep)} mm",
                        )
                    )
                continue
            for through, other in ((a, b), (b, a)):
                hit = [p for p in through.leads if _within((p[1], p[2]), other.body, p[3] / 2)]
                if hit and other.drawn == "body":
                    pad, x, y, _ = hit[0]
                    more = f" and {len(hit) - 1} more" if len(hit) > 1 else ""
                    out.append(
                        Found(
                            "leads",
                            f"{through.where}: the lead of pad {pad}{more} comes out at ({_mm(x)}, "
                            f"{_mm(y)}) mm on {other.side}.Cu into the body of {other.where}; limit: no lead "
                            f"under a "
                            "body. Move 1 of them",
                        )
                    )
    for top, *low in covers.values():
        room = _row(rows, top).get("over_mm")
        if room is None:
            out.append(
                Found(
                    "bodies",
                    f"{top.where} stands over {', '.join(i.ref for i in low)}: nothing says how "
                    f'much space it leaves; add {PROJECT_FILE}: "heights": {{"{top.ref}": {{"mm": 0.0, '
                    f'"over_mm": 0.0, '
                    '"source": "<drawing, page>"}}, and a height for each part under it',
                    False,
                )
            )
            continue
        for item in low:
            high = _row(rows, item).get("mm")
            if high is None or high > room:
                size = (
                    "has no height stated"
                    if high is None
                    else f"is {high} mm high ({_row(rows, item)['source']})"
                )
                out.append(
                    Found(
                        "bodies",
                        f"{item.where} {size}, and {top.ref} leaves {room} mm under it "
                        f"({_row(rows, top)['source']}). Take a lower part, or move it",
                        high is not None,
                    )
                )
    return out


def _row(rows: dict, item: Item) -> dict:
    """The height a project states for a part: by its reference, then its value, then its footprint."""
    return rows.get(item.ref) or (item.value and rows.get(item.value)) or rows.get(item.name) or {}


def model_height(item: Item, folder: Path) -> float | None:
    """The top of the part's own 3D body over the board, mm, where its file is on disk and is a VRML of
    plain points turned about the board's normal only."""
    best = None
    for model in children(item.node, "model"):
        text = re.sub(r"\$\{(\w+)\}", lambda m: _variable(m, folder), str(model[1]))
        path = Path(text) if Path(text).is_absolute() else folder / text
        if path.suffix.lower() != ".wrl" or not path.is_file():
            continue
        xyz = {}
        for head, plain in (("offset", 0.0), ("scale", 1.0), ("rotate", 0.0)):
            node = child(child(model, head) or [head], "xyz")
            xyz[head] = [float(a) for a in atoms(node)] if node else [plain] * 3
        body = path.read_text(encoding="utf-8", errors="replace")
        if xyz["rotate"][0] or xyz["rotate"][1] or re.search(r"\b(?:translation|rotation|scale)\b", body):
            continue
        for block in re.findall(r"\bpoint\s*\[([^\]]*)\]", body):
            z = [float(v) for v in re.findall(r"[-+]?[\d.]+(?:[eE][-+]?\d+)?", block)][2::3]
            if z:
                top = max(z) * 2.54 * xyz["scale"][2] + xyz["offset"][2]  # KiCad reads VRML in 0.1 inch
                best = top if best is None else max(best, top)
    return best


def _variable(m: re.Match, folder: Path) -> str:
    if m.group(1) == "KIPRJMOD":
        return str(folder)
    if m.group(1).endswith("3DMODEL_DIR"):
        return os.environ.get(m.group(1), str(hostos.kicad_share() / "3dmodels"))
    return os.environ.get(m.group(1), m.group(0))


def _heights(items, said) -> list[Found]:
    out = []
    space, rows = said.get("enclosure"), said.get("heights", {})
    folder = Path(said.get("folder", "."))
    held = {}
    for n, item in enumerate(items):
        row = _row(rows, item)
        held[n] = row
        body = model_height(item, folder)
        if row and body is not None and body > row["mm"] + EPS:
            out.append(
                Found(
                    "stated",
                    f"{PROJECT_FILE} gives {item.ref} {row['mm']} mm, and its own 3D body is "
                    f"{_mm(body)} mm high: correct the height from the datasheet",
                )
            )
    if not space:
        holes = [i.ref for i in items if i.hole]
        if holes:
            out.append(
                Found(
                    "height",
                    f"the board has a mounting hole ({holes[0]}), so it is mounted in or on "
                    f"something, and {PROJECT_FILE} does not say how much space that leaves over and under "
                    f"it; state "
                    '"enclosure": {"above_mm": 0.0, "below_mm": 0.0, "source": "<drawing, page>"}, or '
                    '{"none": "<why no part can touch anything>"}',
                    False,
                )
            )
        return out
    if "none" in space:
        return out
    missing: dict[str, list[str]] = {}
    for n, item in enumerate(items):
        if item.flat or item.hole or not item.body:
            continue
        row = held[n]
        body = model_height(item, folder)
        room, other = (
            (space["above_mm"], space["below_mm"])
            if item.side == "F"
            else (space["below_mm"], space["above_mm"])
        )
        faces = ("over", "under") if item.side == "F" else ("under", "over")
        high = max(row["mm"] if row else 0.0, body or 0.0)
        if high > room:
            whose = row["source"] if row and row["mm"] >= (body or 0.0) else "its 3D body"
            out.append(
                Found(
                    "height",
                    f"{item.where}: it is {_mm(high)} mm high ({whose}), and the space {faces[0]} "
                    f"the board is {room} mm ({space['source']}). Take a lower part, or move it to the other "
                    f"face",
                )
            )
        elif not row:
            missing.setdefault(item.name, []).append(item.ref)
        if item.leads:
            tail = row.get("tail_mm") if row else None
            if other == 0 or (tail is not None and tail > other):
                size = f"{tail} mm" if tail is not None else "some way"
                out.append(
                    Found(
                        "height",
                        f"{item.where}: its leads stand {size} out of the other face, and the "
                        f"space {faces[1]} the board is {other} mm ({space['source']}). Give the board more "
                        f"space there, "
                        "or take a surface-mount part",
                    )
                )
            elif tail is None and row:
                out.append(
                    Found(
                        "height",
                        f"{item.where}: {PROJECT_FILE} does not say how far its leads stand out "
                        f'of the other face; add "tail_mm" to its row of "heights"',
                        False,
                    )
                )
    for name, refs in missing.items():
        out.append(
            Found(
                "height",
                f"{', '.join(refs)}: no height of {name} is stated, so it is not held to the "
                f'enclosure; add it to {PROJECT_FILE}: "heights": {{"{name}": {{"mm": 0.0, "source": '
                f'"<datasheet, '
                'page>"}}',
                False,
            )
        )
    return out


# ---------------------------------------------------------------- the gate


def silenced(pro: Path | None) -> list[Found]:
    """KiCad's courtyard check is what keeps a part out of a top-entry plug's way: a project that turns it
    down, or excludes a line of it, says so in its .kicad_pro."""
    if pro is None:
        return []
    rules = json.loads(pro.read_text(encoding="utf-8")).get("board", {}).get("design_settings", {})
    out = []
    level = rules.get("rule_severities", {}).get("courtyards_overlap", "error")
    if level != "error":
        out.append(
            Found(
                "bodies",
                f"{pro.name} sets courtyards_overlap to {level}: 2 parts in 1 place, or in a "
                "top-entry plug's way, then pass the DRC; set it to error "
                "(board.design_settings.rule_severities)",
            )
        )
    left = [e for e in rules.get("drc_exclusions", []) if "courtyards_overlap" in str(e)]
    if left:
        out.append(
            Found(
                "bodies",
                f"{pro.name} excludes {len(left)} courtyards_overlap line(s) from the DRC: "
                "delete them (board.design_settings.drc_exclusions) and move the parts",
                False,
            )
        )
    return out


def check(project) -> list[Found]:
    root = legend.read_file(project.pcb)
    said, faults = read_statement(project.dir)
    said["folder"] = str(project.dir)
    found = [Found("stated", f) for f in faults] + judge(root, read_pack(), said, symbols(project.sch))
    return found + silenced(project.pro)


def gate(project, strict: bool) -> dict:
    """The DRC gate's part: red on a failure, and with --strict on what was not judged."""
    try:
        found = check(project)
    except (ValueError, OSError) as exc:
        line = f"{ID} not run: {exc}"
        return {"red": True, "summary": f"{ID}: not run", "failures": [line], "warnings": []}
    fails = [f"{ID} {f.rule}: {f.line}" for f in found if f.fail]
    open_ = [f"{ID} not judged: {f.rule}: {f.line}" for f in found if not f.fail]
    space = read_statement(project.dir)[0].get("enclosure")
    heights = (
        "" if space or any(f.rule == "height" for f in found) else ", heights not asked: no enclosure stated"
    )
    return {
        "red": bool(fails) or (strict and bool(open_)),
        "summary": f"{ID}: {len(fails)} fail, {len(open_)} not judged{heights}",
        "failures": fails + (open_ if strict else []),
        "warnings": [] if strict else open_,
    }


def main(argv: list[str] | None = None) -> int:
    """The check alone, with no engine: `python3 tools/partclearance.py <board.kicad_pcb>...`."""
    from types import SimpleNamespace

    red = False
    for name in sys.argv[1:] if argv is None else argv:
        pcb = Path(name).resolve()
        sch, pro = (p if p.is_file() else None for p in map(pcb.with_suffix, (".kicad_sch", ".kicad_pro")))
        got = gate(SimpleNamespace(pcb=pcb, dir=pcb.parent, sch=sch, pro=pro), False)
        print(f"{name}: {got['summary']}")
        for line in got["failures"] + got["warnings"]:
            print(f"  - {line}")
        red = red or got["red"]
    return int(red)


if __name__ == "__main__":
    sys.exit(main())
