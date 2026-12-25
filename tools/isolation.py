#!/usr/bin/env python3
"""isolation — the barriers a project says its board has, measured on its copper; the copper at the board's
edge; and the copper under a metal shell.

KiCad's DRC holds 1 clearance between any 2 nets. It does not know that the nets left of a line are at mains
or on a panel's own 0 V, that a screw is part of the cabinet, or that a capacitor across the line undoes it.
The DRC gate (tools/workcenter) asks this module too, after tools/holes.py:

    barrier     `barriers` in mounting.json: 2 groups that must stay apart and the least distances, each
                with its document. Between them the least distance is measured on every copper layer, from
                layer to layer through the laminate, from face to face round the board's edge and through its
                holes and slots, and by way of any conductor of neither group. A part with a pad in both
                groups is a bridge: the barrier names it with its reason and its rating, or it fails.
                A net of neither group that a part joins to 1 of them is still at that group's voltage, and is
                named until it is put in a group. A group that holds no metal keeps nothing apart and fails.
    edge        copper of any layer, the planes too, to the board's outline: the fab's published distance.
                Asked of every board. A pad that belongs at the edge is left out, and printed.
    shell       a connector's metal shell or another metal body: copper of another net bare of solder mask
                under it fails. Asked of every board.

What a README says of isolation is held to these lines by `workcenter claims` (tools/claims.py).

mounting.json, beside `holes` (tools/holes.py):

    {"barriers": {
       "0 V to chassis": {
         "a": {"nets": ["GND", "/LOOP_*"]},
         "b": {"chassis": true, "edges": {"left": 3.0}, "shells": ["J2"]},
         "clearance": {"mm": 1.5, "source": "<document, clause or table, page>", "volts": [0, 150]},
         "creepage": {"mm": 1.5, "source": "<...>", "slot_mm": 1.0},
         "laminate": {"mm": 0.4, "source": "<...>"},
         "bridges": {"C9": {"why": "<...>", "rating": "<...>", "source": "<...>"}}}},
     "bodies": {"J7": {"pads": ["2"], "source": "<drawing, page>"}}}

`nets` takes names and patterns; `*` is every net the other group does not take. `chassis` is every fastener
of `holes`, each metal shell that is on no net of the other group, and the sides under `edges`, where metal
bears on the board that many mm in from the edge. `shells` are connectors whose shell touches the chassis.
`laminate` is the least distance through the board's own material, on an inner layer and between layers; with
none stated the clearance is asked there too. `volts` are the voltages a distance is for, which a README may
name. A `source` names a document Via or the project holds (tools/documents.py), or it is not judged. A part
is named by its reference, or `<reference> at (x, y)` where 2 footprints have the same one.

The copper comes from KiCad's own geometry as polygons (tools/kicadchild.py, `copper`), never inside its
true edge; a distance is never read longer than it is. Solder mask is not counted as insulation.
"""

from __future__ import annotations

import fnmatch
import heapq
import json
import math
from collections.abc import Iterable
from dataclasses import dataclass, field
from pathlib import Path

import creepage
import documents
import holes
import kicadchild
import kicadgen
import legend

PROJECT_FILE = holes.PROJECT_FILE
KEYS = holes.OTHER_KEYS
SIDES = ("left", "right", "top", "bottom")
# KiCad draws an arc as chords (the outline's stand up to 5 um inside it) and each polygon stands up to 1 um
# outside its true edge (tools/kicadchild.py, ROUGH): a distance short by less than this is not a failure.
SLACK = 0.006
STEP = 0.5  # mm of the outline judged as 1 place: a way round the edge is read short by this at the most
SHOWN = 1.0  # how far past its limit a distance is still looked for, to print it, mm


class Refusal(ValueError):
    """An entry of mounting.json that says too little or names what the board lacks: 1 line."""


# ---------------------------------------------------------------- the declaration


@dataclass
class Limit:
    mm: float
    source: str
    volts: list[float] = field(default_factory=list)  # that the distance is for


@dataclass
class Side:
    nets: list[str]
    chassis: bool = False
    edges: dict[str, float] = field(default_factory=dict)  # side of the board -> mm the metal reaches in
    shells: list[str] = field(default_factory=list)


@dataclass
class Barrier:
    name: str
    a: Side
    b: Side
    clearance: Limit
    laminate: Limit
    creepage: Limit | None = None
    slot_mm: float | None = None  # the least width of a slot that lengthens the way along the face
    bridges: dict[str, dict] = field(default_factory=dict)


@dataclass
class Declared:
    barriers: list[Barrier] = field(default_factory=list)
    bodies: dict[str, dict] = field(default_factory=dict)


def _text(where: str, value: object) -> str:
    if not isinstance(value, str) or not value.strip():
        raise Refusal(f"{where}: a text is asked, not {value!r}")
    return value.strip()


def _object(where: str, value: object, needed: Iterable[str], more: Iterable[str] = ()) -> dict:
    if not isinstance(value, dict):
        raise Refusal(f"{where}: an object is asked, not {value!r}")
    needed, more = list(needed), list(more)
    if missing := [k for k in needed if k not in value]:
        raise Refusal(f"{where}: says no {', '.join(missing)}")
    if unknown := sorted(set(value) - {*needed, *more}):
        raise Refusal(f"{where}: no key {', '.join(unknown)}; the keys are {', '.join([*needed, *more])}")
    return value


def _mm(where: str, value: object, least: float = 0.0) -> float:
    if isinstance(value, bool) or not isinstance(value, int | float) or not math.isfinite(value):
        raise Refusal(f"{where}: a number of mm is asked, not {value!r}")
    if value < least:
        raise Refusal(f"{where}: {value:g} mm is under {least:g}")
    return float(value)


def _limit(where: str, value: object, more: Iterable[str] = ()) -> Limit:
    row = _object(where, value, ("mm", "source"), ("volts", *more))
    mm = _mm(f"{where}: mm", row["mm"])
    if not mm:
        raise Refusal(f"{where}: mm: a barrier of 0 mm keeps nothing apart")
    volts = row.get("volts", [])
    volts = volts if isinstance(volts, list) else [volts]
    if not all(isinstance(v, int | float) and not isinstance(v, bool) and math.isfinite(v) for v in volts):
        raise Refusal(f"{where}: volts: a number of volts, or a list of them, is asked, not {row['volts']!r}")
    return Limit(mm, _text(f"{where}: source", row["source"]), [float(v) for v in volts])


def _names(where: str, value: object) -> list[str]:
    if not isinstance(value, list) or not value:
        raise Refusal(f"{where}: a list of 1 name or more is asked")
    return [_text(where, v) for v in value]


def _side(where: str, value: object) -> Side:
    row = _object(where, value, (), ("nets", "chassis", "edges", "shells"))
    chassis = row.get("chassis", False)
    if not isinstance(chassis, bool):
        raise Refusal(f"{where}: chassis: true or false is asked")
    if not chassis and (extra := [k for k in ("edges", "shells") if k in row]):
        raise Refusal(
            f'{where}: {" and ".join(extra)} speak of the chassis: write "chassis": true beside them'
        )
    if not chassis and "nets" not in row:
        raise Refusal(f'{where}: names no nets and is no chassis: write "nets" or "chassis": true')
    edges = row.get("edges", {})
    if not isinstance(edges, dict) or (unknown := sorted(set(edges) - set(SIDES))):
        said = f"no side {', '.join(unknown)}; " if isinstance(edges, dict) else ""
        raise Refusal(f"{where}: edges: {said}an object of {', '.join(SIDES)} and mm is asked")
    return Side(
        _names(f"{where}: nets", row["nets"]) if "nets" in row else [],
        chassis,
        {side: _mm(f"{where}: edges: {side}", mm) for side, mm in edges.items()},
        _names(f"{where}: shells", row["shells"]) if "shells" in row else [],
    )


def read_barrier(name: str, value: object) -> Barrier:
    """1 barrier of mounting.json, or a Refusal that names what to write."""
    where = f"{PROJECT_FILE} barrier {name}"
    row = _object(where, value, ("a", "b", "clearance"), ("creepage", "laminate", "bridges"))
    a, b = _side(f"{where}: a", row["a"]), _side(f"{where}: b", row["b"])
    if a.chassis and b.chassis:
        raise Refusal(f"{where}: both groups are the chassis")
    clearance = _limit(f"{where}: clearance", row["clearance"])
    laminate = _limit(f"{where}: laminate", row["laminate"]) if "laminate" in row else clearance
    creep, slot = None, None
    if "creepage" in row:
        creep = _limit(f"{where}: creepage", row["creepage"], ("slot_mm",))
        if creep.mm < clearance.mm:
            raise Refusal(
                f"{where}: creepage: {creep.mm:g} mm is under the clearance, {clearance.mm:g} mm: no way "
                "along a surface is shorter than the way through air"
            )
        if "slot_mm" in row["creepage"]:
            slot = _mm(f"{where}: creepage: slot_mm", row["creepage"]["slot_mm"])
    bridges = row.get("bridges", {})
    if not isinstance(bridges, dict):
        raise Refusal(f"{where}: bridges: an object of references is asked")
    for ref, said in bridges.items():
        at = f"{where}: bridges: {ref}"
        _object(at, said, ("why", "rating", "source"), ("pads",))
        for key in ("why", "rating", "source"):
            _text(f"{at}: {key}", said[key])
        if "pads" in said:
            _limit(f"{at}: pads", said["pads"])
    return Barrier(name, a, b, clearance, laminate, creep, slot, bridges)


def read_project(folder: Path) -> tuple[Declared, list[str]]:
    """The barriers and the metal bodies of the project's mounting.json, and 1 line for each
    that cannot be read. A file that is no object is tools/holes.py's to refuse."""
    out, bad = Declared(), []
    try:
        data = json.loads((folder / PROJECT_FILE).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return out, bad
    if not isinstance(data, dict):
        return out, bad
    for key in KEYS:
        rows = data.get(key, {})
        if not isinstance(rows, dict):
            bad.append(f"{PROJECT_FILE}: {key}: an object is asked")
            continue
        for name, row in rows.items():
            where = f"{PROJECT_FILE} {key}: {name}"
            try:
                if key == "barriers":
                    out.barriers.append(read_barrier(name, row))
                else:
                    said = _object(where, row, ("source",), ("pads",))
                    _text(f"{where}: source", said["source"])
                    out.bodies[name] = {
                        "pads": _names(f"{where}: pads", said["pads"]) if "pads" in said else [],
                        "source": said["source"],
                    }
            except Refusal as exc:
                bad.append(str(exc))
    return out, bad


# ---------------------------------------------------------------- the copper


@dataclass
class Thing:
    """1 conductor: a net's pad, track or pour, a fastener, a shell, or the metal at an edge."""

    node: str  # the net it is on, or a name of its own
    what: str
    kind: str
    layers: dict[str, list]  # layer -> polygons, mm
    ref: str = ""
    off: dict[str, float] = field(default_factory=dict)  # layer -> mm the metal reaches past its polygon
    # Of a track or a via: the parts whose metal body it only leaves a pin of (body_things).
    leaves: set[str] = field(default_factory=set)

    def said(self) -> str:
        return f"{holes.bare(self.node)} ({self.what})" if self.kind in COPPER else self.what


COPPER = ("pad", "via", "track", "drawing", "pour")


def _ring(points: list) -> list:
    """A polygon of the child's answer in mm. The copper's polygons lie on KiCad's grid of 1 nm."""
    return [(x / 1e6, y / 1e6) for x, y in points]


def _apart(a: Thing, b: Thing) -> bool:
    """Whether the way between 2 things counts. A shell stands over its own part's pads, and a track that
    leaves one of them runs out under it: the maker's distance there, not the board's (_leaves)."""
    for shell, other in ((a, b), (b, a)):
        if shell.kind == "shell" and (
            (other.kind == "pad" and other.ref == shell.ref) or shell.ref in other.leaves
        ):
            return False
    return True


def _within(poly: list, hull: list) -> list:
    """The part of a convex polygon inside a convex hull (Sutherland and Hodgman's clipping)."""
    way = 1 if creepage._area(hull) > 0 else -1
    out = list(poly)
    for a, b in zip(hull, hull[1:] + hull[:1], strict=True):

        def side(p: tuple, a: tuple = a, b: tuple = b) -> float:
            return way * ((b[0] - a[0]) * (p[1] - a[1]) - (b[1] - a[1]) * (p[0] - a[0]))

        cut, ring = [], out
        for p, q in zip(ring, ring[1:] + ring[:1], strict=True):
            sp, sq = side(p), side(q)
            if sp >= 0:
                cut.append(p)
            if (sp > 0 > sq) or (sp < 0 < sq):
                t = sp / (sp - sq)
                cut.append((p[0] + t * (q[0] - p[0]), p[1] + t * (q[1] - p[1])))
        out = cut
        if not out:
            break
    return out


def _grown(hull: list, room: float) -> list:
    """A convex hull with each side moved out by `room`, the corners left sharp."""
    way = 1 if creepage._area(hull) > 0 else -1
    x0, y0, x1, y1 = creepage._index(hull).box
    far = 2 * (room + max(x1 - x0, y1 - y0))
    out = [(x0 - far, y0 - far), (x1 + far, y0 - far), (x1 + far, y1 + far), (x0 - far, y1 + far)]
    for a, b in zip(hull, hull[1:] + hull[:1], strict=True):
        long = math.dist(a, b)
        if long < 1e-6:
            continue
        nx, ny = way * (b[1] - a[1]) / long * room, -way * (b[0] - a[0]) / long * room
        ux, uy = way * (b[0] - a[0]) / long * 2 * far, way * (b[1] - a[1]) / long * 2 * far
        ax, ay = a[0] + nx, a[1] + ny
        # The half of the plane on the hull's side of the moved line, as a square that far across.
        ix, iy = -nx / room * 2 * far, -ny / room * 2 * far
        half = [
            (ax - ux, ay - uy),
            (ax + ux, ay + uy),
            (ax + ux + ix, ay + uy + iy),
            (ax - ux + ix, ay - uy + iy),
        ]
        out = _within(out, half)
    return out


def _leaves(track: Thing, hull: list, pads: list[list], layer: str, room: float) -> bool:
    """Whether a track or a via at a metal body is only its pin's way out: what of it lies under the body, or
    within `room` of its side, stands no further from a pad of its net than the pad's own way there, taken at
    45 degrees, and the track's width."""
    ways = []
    for pad in pads:
        out_of = min(
            kicadgen._seg_dist(p, a, b) for p in pad for a, b in zip(hull, hull[1:] + hull[:1], strict=True)
        )
        ways.append((pad, math.sqrt(2) * out_of))
    met = False
    around = _grown(hull, room) if room else hull
    for poly in track.layers.get(layer, ()):
        # Twice a long track's width, and a via's diameter, whatever way it runs.
        wide = 4 * abs(creepage._area(poly)) / sum(math.dist(a, b) for a, b in creepage._edges(poly))
        for shape, more in ((hull, 0.0), (around, math.sqrt(2) * room)):
            under = _within(poly, shape)
            met = met or bool(under)
            if not all(any(_far(p, pad) <= way + more + wide for pad, way in ways) for p in under):
                return False
    return met and bool(pads)


def _far(p: tuple, poly: list) -> float:
    """How far a point stands from a polygon; 0 inside it."""
    if kicadgen._inside_polygon(*p, poly):
        return 0.0
    return min(kicadgen._seg_dist(p, a, b) for a, b in zip(poly, poly[1:] + poly[:1], strict=True))


class Field:
    """Things on 1 layer in a grid of squares, to find the nearest to a shape."""

    CELL = 4.0

    def __init__(self, things: list[Thing], layer: str) -> None:
        self.layer = layer
        self.rows: list[tuple[Thing, list, tuple]] = []
        self.grid: dict[tuple[int, int], list[int]] = {}
        for t in things:
            for poly in t.layers.get(layer, ()):
                self.rows.append((t, poly, creepage._index(poly).box))
        for k, (_, _, box) in enumerate(self.rows):
            for cell in self._cells(box):
                self.grid.setdefault(cell, []).append(k)
        # The furthest a thing here reaches past its polygon: fasteners, and metal at an edge.
        self.past = max((t.off.get(layer, 0.0) for t, _, _ in self.rows), default=0.0)

    def _cells(self, box: tuple):
        c = self.CELL
        for i in range(math.floor(box[0] / c), math.floor(box[2] / c) + 1):
            for j in range(math.floor(box[1] / c), math.floor(box[3] / c) + 1):
                yield (i, j)

    def near(self, box: tuple, reach: float) -> list[tuple[Thing, list, tuple]]:
        wide = (box[0] - reach, box[1] - reach, box[2] + reach, box[3] + reach)
        seen = {k for cell in self._cells(wide) for k in self.grid.get(cell, ())}
        return [self.rows[k] for k in sorted(seen) if creepage._box_gap(self.rows[k][2], box) <= reach]


@dataclass
class Gap:
    """The least distance found between 2 sets of things."""

    mm: float
    a: Thing
    b: Thing
    at: tuple[float, float]
    layers: tuple[str, str]


def least(a: Field, b: Field, reach: float, skip=None) -> Gap | None:
    """The nearest 2 things of 2 fields under `reach` mm in the board's plane, less what the metal of each
    reaches past its polygon. `skip(x, y)` leaves a pair out."""
    best: Gap | None = None
    for ta, pa, box in a.rows:
        lim = reach if best is None else best.mm
        off_a = ta.off.get(a.layer, 0.0)
        for tb, pb, _ in b.near(box, lim + off_a + b.past):
            if not _apart(ta, tb) or (skip is not None and skip(ta, tb)):
                continue
            off = off_a + tb.off.get(b.layer, 0.0)
            lim = reach if best is None else best.mm
            d, at, _ = creepage.gap([pa], [pb], lim + off)
            d = max(0.0, d - off)
            if d < lim and (best is None or d < best.mm):
                best = Gap(d, ta, tb, at, (a.layer, b.layer))
        if best is not None and best.mm <= 0:
            break
    return best


@dataclass
class Board:
    """What the child measured, as things."""

    copper: list[str]
    things: list[Thing]
    outline: list[list[tuple[float, float]]]  # the board's own outlines, not its cutouts
    walls: list[dict]  # {what, ring (mm), outline, ref, plated}
    footprints: dict[str, dict]
    exposed: list[dict]
    unfilled: list[dict]
    deep: dict[str, float]

    @property
    def faces(self) -> tuple[str, str]:
        return self.copper[0], self.copper[-1]


def read_board(answer: dict, root: list) -> Board:
    things = []
    for item in answer["items"]:
        shapes = {ly: [_ring(r) for r in rings if len(r) > 2] for ly, rings in item["layers"].items()}
        alone = holes.no_net(item["net"])
        named = item["what"] + (" with no net" if alone else "")
        node = f"{named} #{len(things)}" if alone else item["net"]
        kind = "loose" if alone else item["kind"]
        things.append(Thing(node, named, kind, shapes, item["ref"]))
    walls = [{**w, "ring": _ring(w["ring"])} for w in answer["walls"]]
    return Board(
        answer["copper"],
        things,
        [w["ring"] for w in walls if w["outline"]],
        walls,
        answer["footprints"],
        answer["exposed"],
        answer["unfilled"],
        holes.heights(root, answer["copper"]),
    )


def _pieces(ring: list, step: float = STEP) -> list[list]:
    """A closed outline cut into pieces no longer than `step`."""
    out = []
    for a, b in zip(ring, ring[1:] + ring[:1], strict=True):
        n = max(1, math.ceil(math.dist(a, b) / step))
        cut = [(a[0] + (b[0] - a[0]) * k / n, a[1] + (b[1] - a[1]) * k / n) for k in range(n + 1)]
        out += [[p, q] for p, q in zip(cut, cut[1:], strict=False) if math.dist(p, q) > 1e-9]
    return out


# ---------------------------------------------------------------- the edge


def judge_edge(rows: list[dict], names: list[str], fab: holes.Fab) -> tuple[list[str], list[str], dict]:
    """(failures, not judged, the least on each layer): copper to the board's own outline, every layer, from
    the child's `edge`. A cutout inside it is a hole to tools/holes.py."""
    failures, unjudged, found = [], [], {}
    for row in rows:
        layer, mm = row["layer"], row["mm"]
        if row.get("rim"):
            continue
        net = "no net" if holes.no_net(row["net"]) else holes.bare(row["net"])
        limit = fab.edge(layer, len(names))
        found.setdefault(layer, {"least": mm, "net": net, "limit": limit.mm})
        if mm >= limit.mm - SLACK:
            continue
        line = (
            f"{layer}: copper of {net} ({row['what']}) is {holes.said(mm)} mm from the board's edge at "
            f"({row['at'][0]:.2f}, {row['at'][1]:.2f}), under {holes.said(limit.mm)} mm ({limit.why})"
        )
        if limit.known:
            failures.append(f"edge {line}")
        else:
            unjudged.append(f"edge not judged: {line}: ask the fab, or keep the copper that far in")
    return failures, unjudged, found


def rim_lines(rows: list[dict], names: list[str], fab: holes.Fab) -> list[str]:
    """1 line for each pad the edge check leaves out by its type, with the copper it lets stand there."""
    at: dict[tuple[str, str], list[dict]] = {}
    for row in rows:
        if row.get("rim") and row["mm"] < fab.edge(row["layer"], len(names)).mm - SLACK:
            at.setdefault((row["what"], row["net"]), []).append(row)
    return [
        f"edge: {what} of {'no net' if holes.no_net(net) else holes.bare(net)} stands "
        f"{holes.said(min(r['mm'] for r in found))} mm from the board's edge on "
        f"{', '.join(r['layer'] for r in found)}: not held to the fab's distance, its type is an edge "
        "connector's or a castellated pad's"
        for (what, net), found in sorted(at.items())
    ]


# ---------------------------------------------------------------- the metal bodies


def shell_nets(board: Board, declared: Declared, facts: dict[str, list[str]]) -> tuple[dict, list[str]]:
    """({reference: the nets of its shell's pads}, failures) of every part with a metal body: a pad called SH
    in its footprint, `shell` in its facts, or an entry of `bodies`."""
    out, bad = {}, []
    said = {**facts, **{ref: row["pads"] for ref, row in declared.bodies.items()}}
    for ref, pads in said.items():
        part = board.footprints.get(ref)
        if part is None:
            bad.append(f"shell {PROJECT_FILE} bodies: {ref} is no part of the board")
            continue
        for pad in pads:
            if pad not in part["pads"]:
                bad.append(f"shell {ref}: pad {pad}, said to be its shell's, is no pad of its footprint")
        out[ref] = {n for p in pads for n in part["pads"].get(p, []) if not holes.no_net(n)}
    for ref, part in board.footprints.items():
        if part["shell"] and ref not in out:
            found = [n for p, nets in part["pads"].items() if p.upper() == "SH" for n in nets]
            out[ref] = {n for n in found if not holes.no_net(n)}
    return out, bad


def judge_shells(board: Board, shells: dict[str, set[str]]) -> list[str]:
    """Copper bare of solder mask under a metal body, of a net the body is not on."""
    out, seen = [], set()
    for row in board.exposed:
        ref, net = row["ref"], row["net"]
        if ref not in shells or net in shells[ref] or (ref, net, row["layer"]) in seen:
            continue
        seen.add((ref, net, row["layer"]))
        on = ", ".join(sorted(holes.bare(n) for n in shells[ref])) or "no net"
        out.append(
            f"shell {ref}: {row['layer']}: copper of {'no net' if holes.no_net(net) else holes.bare(net)} "
            f"({row['what']}) is bare of solder mask at ({row['at'][0]:.2f}, {row['at'][1]:.2f}), under the "
            f"metal body of {ref}, which is on {on}"
        )
    return out


def facts_shells(project, root: list) -> dict[str, list[str]]:
    """{reference: its shell's pads} of each part of a parsed board whose facts (library/facts) give a
    `shell`."""
    import ratings  # tools/ratings.py reads the facts; most boards have none that name a shell

    folder = ratings.find_facts(project.dir)
    if not ratings.shell_facts(folder):
        return {}
    facts = ratings.read_facts(folder)
    mpns, symbols = _part_names(project)
    out = {}
    for fp in kicadgen.children(root, "footprint"):
        said = {str(p[1]): str(p[2]) for p in kicadgen.children(fp, "property")}
        ref, value, lib = said.get("Reference", ""), said.get("Value", ""), str(fp[1])
        part = ratings.Part(ref, value, lib, symbols.get(ref, ""), True)
        found = ratings.facts_of(facts, part, mpns.get((value, lib), ""))
        if found is not None and "shell" in found.data:
            out[ref] = found.data["shell"]["pads"]
    return out


def _part_names(project) -> tuple[dict, dict]:
    """The part number of each (value, footprint) in the project's parts.csv, and each reference's symbol."""
    import csv

    mpns, symbols = {}, {}
    rows = project.dir / "parts.csv"
    if rows.is_file():
        with rows.open(encoding="utf-8", newline="") as fh:
            for r in csv.DictReader(fh):
                if r.get("MPN"):
                    mpns.setdefault((r.get("Value", ""), r.get("Footprint", "")), r["MPN"].strip())
    for sch in sorted(project.dir.glob("*.kicad_sch")):
        for sym in kicadgen.children(kicadgen.parse(sch.read_text(encoding="utf-8")), "symbol"):
            lib = kicadgen.child(sym, "lib_id")
            for p in kicadgen.children(sym, "property"):
                if lib is not None and str(p[1]) == "Reference":
                    symbols[str(p[2])] = str(kicadgen.atoms(lib)[0])
    return mpns, symbols


# ---------------------------------------------------------------- the metal round the board


def fasteners(board: Board, entries: dict[str, holes.Entry], fab: holes.Fab) -> list[Thing]:
    """Each fastener as a conductor: the hole's wall, and past it on each face the metal that bears there with
    the screw pushed against the wall, and the drill's position on every layer (tools/holes.py keep_out)."""
    out = []
    nets = {t.node for t in board.things if t.kind in COPPER}
    places = {key: m for key in entries if (m := holes.CUTOUT_RE.match(key))}
    named = [w for w in board.walls if not w["outline"]]

    def by_place(wall: dict) -> str:
        at = _middle(wall["ring"])
        return next((k for k, m in places.items() if math.dist((float(m[1]), float(m[2])), at) < 0.05), "")

    for key, entry in entries.items():
        if entry.fastener == holes.NONE:
            continue
        if key in places:
            walls = [w for w in named if by_place(w) == key][:1]
        else:
            # Each hole of the part the screw passes, but for 1 an entry names by its place.
            mine = [w for w in named if w["ref"] == key and not by_place(w)]
            walls = [w for w in mine if _narrow(w["ring"]) >= entry.screw - SLACK]
            walls = walls or sorted(mine, key=lambda w: _narrow(w["ring"]))[-1:]
        for wall in walls:  # none: tools/holes.py names an entry of no hole
            cut = not wall["ref"] or wall["ref"].startswith("@")
            off = fab.position("cutout" if cut else "bare").mm
            room = dict.fromkeys(board.copper, off)
            for face in entry.bearing:
                room[board.faces[0] if face == "F.Cu" else board.faces[1]] = entry.reach(face) + off
            what = f"the fastener in {key}"
            node = holes.net_called(entry.bond, nets) if entry.bond != holes.NONE else what
            shape = dict.fromkeys(board.copper, [wall["ring"]])
            out.append(Thing(node if node in nets else what, what, "fastener", shape, key, room))
    return out


def _narrow(ring: list) -> float:
    x0, y0, x1, y1 = creepage._index(ring).box
    return min(x1 - x0, y1 - y0)


def _middle(ring: list) -> tuple[float, float]:
    x0, y0, x1, y1 = creepage._index(ring).box
    return ((x0 + x1) / 2, (y0 + y1) / 2)


def body_things(board: Board, shells: dict[str, set[str]], room: float = 0.0) -> list[Thing]:
    """Each metal body on its face, on its shell's net, or a conductor of its own. `room` is the greatest
    distance a barrier asks round it."""
    out = []
    for ref, nets in sorted(shells.items()):
        part = board.footprints[ref]
        if len(part["body"]) < 3:
            continue
        node = sorted(nets)[0] if nets else f"the shell of {ref}"
        face, hull = part["face"], _ring(part["body"])
        out.append(Thing(node, f"the shell of {ref}", "shell", {face: [hull]}, ref))
        pads: dict[str, list] = {}
        for t in board.things:
            if t.kind == "pad" and t.ref == ref:
                pads.setdefault(t.node, []).extend(t.layers.get(face, ()))
        for t in board.things:
            if t.kind in ("track", "via") and t.node in pads and _leaves(t, hull, pads[t.node], face, room):
                t.leaves.add(ref)
    return out


def edge_metal(board: Board, edges: dict[str, float]) -> list[Thing]:
    """The metal at each side of the outline a barrier names. A place on the outline is of the side of the
    board's box it stands nearest to."""
    pieces = [p for ring in board.outline for p in _pieces(ring)]
    if not pieces or not edges:
        return []
    x0, y0, x1, y1 = creepage._union([creepage._index(p).box for p in pieces])
    sides: dict[str, list] = {}
    for piece in pieces:
        x, y = _middle(piece)
        far = {"left": x - x0, "right": x1 - x, "top": y - y0, "bottom": y1 - y}
        sides.setdefault(min(far, key=lambda s: far[s]), []).append(piece)
    return [
        Thing(
            f"the metal at the {side} edge",
            f"the metal at the {side} edge",
            "edge",
            dict.fromkeys(board.copper, sides[side]),
            off=dict.fromkeys(board.faces, mm),
        )
        for side, mm in edges.items()
        if side in sides
    ]


# ---------------------------------------------------------------- a barrier


def _take(side: Side, other: Side, nets: list[str], where: str) -> tuple[set[str], list[str]]:
    """The nets of a group: by name, then by pattern less every net the other group names or takes by a
    narrower one (`*` is the rest). A name the board has is that net alone: GND is not /GND beside it."""
    out, bad = set(), []

    def match(patterns: Iterable[str], net: str) -> bool:
        return any(
            net == p if p in nets else fnmatch.fnmatchcase(net, p) or fnmatch.fnmatchcase(holes.bare(net), p)
            for p in patterns
        )

    named = {n for n in nets if match([p for p in other.nets if p != "*"], n)}
    for pattern in side.nets:
        found = {n for n in nets if match([pattern], n)} - (named if pattern == "*" else set())
        if not found:
            bad.append(f"{where}: `{pattern}` is no net of the board")
        out |= found
    return out, bad


@dataclass
class Group:
    label: str  # a or b
    nodes: set[str]
    side: Side

    def said(self) -> str:
        nets = sorted(holes.bare(n) for n in self.nodes if not n.startswith("the "))
        head = nets[:4] + ([f"{len(nets) - 4} nets more"] if len(nets) > 4 else [])
        return ", ".join([*head, *(["the chassis"] if self.side.chassis else [])])


def judge_barrier(
    barrier: Barrier,
    board: Board,
    metal: list[Thing],
    shells: dict[str, set[str]],
    entries: dict,
    cuts,
    crossing: frozenset[str] = frozenset(),
    unsaid: tuple[str, ...] = (),
) -> dict:
    """1 barrier held: {line, lines, failures, not_judged, layers, nets}. `crossing` is every part a barrier
    of the project names as a bridge, `unsaid` the holes a screw goes through that have no entry."""
    head = f"isolation {barrier.name}"
    fails: list[str] = []
    nets = sorted({t.node for t in board.things if t.kind in COPPER})
    a_nets, bad_a = _take(barrier.a, barrier.b, nets, f"{head}: a")
    b_nets, bad_b = _take(barrier.b, barrier.a, nets, f"{head}: b")
    fails += bad_a + bad_b
    both = a_nets & b_nets
    if both:
        fails.append(f"{head}: {', '.join(holes.bare(n) for n in sorted(both))}: in both groups")
    if fails:
        return {
            "line": f"{head}: FAIL: its groups are not the board's",
            "lines": [],
            "failures": fails,
            "not_judged": [],
            "layers": {},
            "nets": {"a": [], "b": []},
        }
    a, b = Group("a", a_nets, barrier.a), Group("b", b_nets, barrier.b)
    edges = [t for g in (a, b) for t in edge_metal(board, g.side.edges)]
    things = [*board.things, *metal, *edges]
    crossed, unjudged = _bridges(head, barrier, a, b, board, shells, metal, edges, crossing)
    fails += crossed
    for group in (a, b):
        if not fails and not any(t.node in group.nodes for t in things):
            fails.append(
                f"{head}: group {group.label}, {group.said()}, holds no copper and no metal, so nothing was "
                "measured: name the fasteners in `holes`, the `edges` or the `shells` that are the chassis"
            )
        if group.side.chassis and unsaid:
            unjudged.append(
                f"{head} not judged: nothing says whether a screw of the chassis goes through "
                f"{', '.join(unsaid)}: write {'each' if unsaid[1:] else 'its'} entry in {PROJECT_FILE}"
            )

    own = {ref: row["pads"]["mm"] for ref, row in barrier.bridges.items() if "pads" in row}

    def skip(x: Thing, y: Thing) -> bool:  # a bridge's own pads, held to its own distance below
        return bool(x.ref) and x.ref == y.ref and x.ref in own and x.kind == y.kind == "pad"

    in_a = [t for t in things if t.node in a.nodes]
    in_b = [t for t in things if t.node in b.nodes]
    fa = {ly: Field(in_a, ly) for ly in board.copper}
    fb = {ly: Field(in_b, ly) for ly in board.copper}
    air, creep, slab = barrier.clearance, barrier.creepage, barrier.laminate
    top = max(air.mm, creep.mm if creep else 0.0)
    layers: dict[str, dict] = {}
    hit: set[str] = set()
    notes: list[str] = []
    for layer in board.copper:
        outer = layer in board.faces
        limit = air if outer else slab
        got = least(fa[layer], fb[layer], (top if outer else slab.mm) + SHOWN, skip)
        layers[layer] = {"least": None if got is None else round(got.mm, 4), "limit": limit.mm}
        if got is None:
            continue
        broken = []
        if got.mm < limit.mm - SLACK:
            broken.append(
                f"{limit.mm:g} mm of {'clearance' if outer else _through(barrier)} ({limit.source})"
            )
        way = got.mm
        if outer and creep and got.mm < creep.mm - SLACK:
            way, note = _along(barrier, fa[layer], fb[layer], cuts, got.mm)
            notes += [f"{layer}: {note}"] if note else []
            if way < creep.mm - SLACK:
                broken.append(f"{creep.mm:g} mm of creepage ({creep.source})")
        if broken:
            hit.add(layer)
            along = f", {holes.said(way)} mm along the face" if way > got.mm + SLACK else ""
            fails.append(f"{head}: {layer}: {_said(got)}{along}, under {' and '.join(broken)}")
    for ref, mm in own.items():
        for layer in board.copper:
            mine = [
                Field([t for t in side if t.ref == ref and t.kind == "pad"], layer) for side in (in_a, in_b)
            ]
            got = least(*mine, mm)
            if got is not None and got.mm < mm - SLACK:
                source = barrier.bridges[ref]["pads"]["source"]
                fails.append(
                    f"{head}: {layer}: {_said(got)}, under the {mm:g} mm its pads are said to keep ({source})"
                )
                break
    fails += _between_layers(head, barrier, board, fa, fb, hit, skip)
    if not hit:
        fails += _round(head, barrier, board, fa, fb)
        fails += _across(head, barrier, board, things, in_a, in_b, a, b)
    stands = [_stands(head, g, board, in_g) for g, in_g in ((a, in_a), (b, in_b)) if g.nodes]
    parts = [
        f"{ly} " + (f"over {row['limit'] + SHOWN:g}" if row["least"] is None else holes.said(row["least"]))
        + f" (least {row['limit']:g})"
        for ly, row in layers.items()
    ]  # fmt: skip
    if creep:
        parts.append(f"creepage asked {creep.mm:g}")
    parts += [
        f"{ref} bridges it: {row['why']}, rated {row['rating']} ({row['source']})"
        for ref, row in barrier.bridges.items()
    ]
    left = sorted({f"{t.what} of {holes.bare(t.node)}" for t in things for ref in t.leaves if ref in shells})
    if left and any(t.kind == "shell" for t in in_a + in_b):
        more = f" and {len(left) - 4} more" if left[4:] else ""
        notes.append(
            f"left out as a pin's way out from under its own metal shell: {', '.join(left[:4])}{more}"
        )
    verdict = "FAIL" if fails else "not judged" if unjudged else "held"
    return {
        "line": f"{head}: {verdict}: {a.said()} against {b.said()}: {', '.join(parts)}",
        "lines": [s for s in stands if s] + [f"{head}: {n}" for n in notes],
        "failures": fails,
        "not_judged": unjudged,
        "layers": layers,
        "nets": {g.label: sorted(holes.bare(n) for n in g.nodes if n in nets) for g in (a, b)},
    }


def _through(barrier: Barrier) -> str:
    return (
        "laminate" if barrier.laminate is not barrier.clearance else "clearance, no laminate distance stated"
    )


def _said(g: Gap) -> str:
    return f"{g.a.said()} is {holes.said(g.mm)} mm from {g.b.said()} at ({g.at[0]:.2f}, {g.at[1]:.2f})"


def _along(barrier: Barrier, a: Field, b: Field, cuts, straight: float) -> tuple[float, str]:
    """The way along a face between 2 groups nearer than the creepage: round the slots a barrier's `slot_mm`
    lets count (tools/creepage.py), else the straight one."""
    if barrier.slot_mm is None or not cuts or a.past or b.past:
        return straight, ""
    lim = barrier.creepage.mm
    near_a = [p for _, p, box in a.rows if b.near(box, lim)]
    near_b = [p for _, p, box in b.rows if a.near(box, lim)]
    m = creepage.measure_sets(near_a, near_b, cuts, lim, barrier.slot_mm)
    return (straight, m.why) if m.creepage is None else (m.creepage, "")


def _bridges(
    head, barrier, a: Group, b: Group, board: Board, shells, metal, edges, crossing
) -> tuple[list[str], list[str]]:
    """(failures, not judged): every part that joins the groups and is not named, every name that joins
    nothing, every net of neither group with a part to each, and every net of neither group that parts join
    to 1. Adds the chassis's own conductors to its group."""
    fails: list[str] = []
    unjudged: list[str] = []
    joins: dict[str, str] = {}

    def on(nets: Iterable[str]) -> str:
        return ", ".join(sorted(holes.bare(n) for n in nets))

    for ref, part in board.footprints.items():
        nets = {n for ns in part["pads"].values() for n in ns if not holes.no_net(n)}
        if nets & a.nodes and nets & b.nodes:
            joins[ref] = f"has pads on {on(nets & a.nodes)} (group a) and on {on(nets & b.nodes)} (group b)"
    for group, other in ((a, b), (b, a)):
        if not group.side.chassis:
            continue
        group.nodes |= {t.node for t in edges}
        for t in metal:
            listed = t.ref in group.side.shells
            if t.node in other.nodes:
                if t.kind == "fastener" or listed:
                    joins.setdefault(
                        t.ref, f"ties {on([t.node])} (group {other.label}) to the chassis through {t.what}"
                    )
            else:
                group.nodes.add(t.node)
        fails += [
            f"{head}: {group.label}: shells: {ref} has no metal shell the board or its facts name: write it "
            "under `bodies`"
            for ref in group.side.shells
            if ref not in shells
        ]
    for ref, how in sorted(joins.items()):
        if ref not in barrier.bridges:
            fails.append(
                f"{head}: {ref} {how}, and `bridges` does not name it: take it off the barrier, or name it "
                "with its reason, its rating and the rating's document"
            )
    fails += [
        f"{head}: bridges: {ref} joins nothing across the barrier"
        for ref in barrier.bridges
        if ref not in joins
    ]
    # A net of neither group with a part to each: a run of parts carries the current as 1 part would. With a
    # part to 1 group alone it is at that group's voltage, and nothing holds it off the other group. A part
    # any barrier names as a bridge is where a circuit ends.
    touch: dict[str, set[str]] = {}
    for ref, part in board.footprints.items():
        for n in {n for ns in part["pads"].values() for n in ns if not holes.no_net(n)}:
            touch.setdefault(n, set()).add(ref)
    free = {n for n in touch if n not in a.nodes | b.nodes}
    done: set[str] = set()
    for start in sorted(free):
        if start in done:
            continue
        run, todo, ends = set(), [start], {"a": set(), "b": set()}
        while todo:
            n = todo.pop()
            if n in run:
                continue
            run.add(n)
            for ref in touch[n] - set(barrier.bridges) - crossing:
                nets = {m for ns in board.footprints[ref]["pads"].values() for m in ns}
                ends["a"] |= {ref} if nets & a.nodes else set()
                ends["b"] |= {ref} if nets & b.nodes else set()
                todo += [m for m in nets & free if m not in run]
        done |= run
        if ends["a"] and ends["b"] and not (ends["a"] | ends["b"]) <= set(joins):
            fails.append(
                f"{head}: {on(run)}: in neither group, and joined to group a by "
                f"{', '.join(sorted(ends['a']))} and to group b by {', '.join(sorted(ends['b']))}: "
                "put each net in the group it belongs to"
            )
        elif bool(ends["a"]) != bool(ends["b"]):
            label = "a" if ends["a"] else "b"
            parts = sorted(ends[label])
            said = ", ".join(parts[:4]) + (f" and {len(parts) - 4} parts more" if len(parts) > 4 else "")
            named = sorted(run)
            free_said = on(named[:6]) + (f" and {len(named) - 6} nets more" if len(named) > 6 else "")
            how = f"join{'' if parts[1:] else 's'} {'them' if len(run) > 1 else 'it'}"
            unjudged.append(
                f"{head} not judged: {free_said}: in neither group, and {said} {how} to group {label}: put "
                "each net in the group it is part of"
            )
    return fails, unjudged


def _between_layers(head, barrier, board: Board, fa, fb, hit: set, skip) -> list[str]:
    """The least distance from a layer of 1 group to another layer of the other, through the laminate. Not
    asked of a layer that fails on its own: the same copper would be named again."""
    worst: tuple[float, Gap] | None = None
    slab = barrier.laminate
    for la in board.copper:
        for lb in board.copper:
            deep = abs(board.deep[la] - board.deep[lb])
            if la == lb or deep >= slab.mm or hit & {la, lb}:
                continue
            got = least(fa[la], fb[lb], math.sqrt(slab.mm**2 - deep**2), skip)
            if got is not None and (worst is None or math.hypot(got.mm, deep) < worst[0]):
                worst = (math.hypot(got.mm, deep), got)
    if worst is None or worst[0] >= slab.mm - SLACK:
        return []
    mm, g = worst
    return [
        f"{head}: {g.layers[0]} to {g.layers[1]}: {g.a.said()} is {holes.said(mm)} mm from {g.b.said()} "
        f"through the board at ({g.at[0]:.2f}, {g.at[1]:.2f}), under {slab.mm:g} mm of {_through(barrier)} "
        f"({slab.source})"
    ]


def _round(head, barrier, board: Board, fa, fb) -> list[str]:
    """From 1 face to the other round the board's edge, or through a hole or a slot with no plating: along the
    1 face to the wall, down it, and along the other face."""
    asked = [(barrier.clearance, "clearance"), (barrier.creepage, "creepage")]
    front, back = board.faces
    thick = abs(board.deep[front] - board.deep[back])
    reach = max(lim.mm for lim, _ in asked if lim) - thick
    if reach <= 0 or front == back:
        return []
    worst: tuple[float, str, Gap, Gap] | None = None
    for wall in board.walls:
        if wall["plated"]:
            continue
        pieces = _pieces(wall["ring"]) if wall["outline"] else [wall["ring"]]
        for piece in pieces:
            w = Thing("", wall["what"], "wall", {front: [piece], back: [piece]})
            for one, two in ((front, back), (back, front)):
                x = least(Field([w], one), fa[one], reach)
                y = least(Field([w], two), fb[two], reach - x.mm) if x is not None else None
                if y is not None and (worst is None or x.mm + thick + y.mm < worst[0]):
                    worst = (x.mm + thick + y.mm, wall["what"], x, y)
    if worst is None:
        return []
    mm, what, x, y = worst
    broken = [f"{lim.mm:g} mm of {name} ({lim.source})" for lim, name in asked if lim and mm < lim.mm - SLACK]
    if not broken:
        return []
    return [
        f"{head}: {x.layers[1]} to {y.layers[1]} by way of {what}: {x.b.said()} is {holes.said(mm)} mm from "
        f"{y.b.said()} at ({x.at[0]:.2f}, {x.at[1]:.2f}), under {' and '.join(broken)}"
    ]


def _across(head, barrier, board: Board, things, in_a, in_b, a: Group, b: Group) -> list[str]:
    """The shortest way from 1 group to the other by conductors of neither: copper with no net, a net the
    barrier does not name, a fastener. Each gap counts as its share of the distance asked there, and the
    conductor itself as nothing."""
    rest: dict[str, list[Thing]] = {}
    for t in things:
        if t.node not in a.nodes | b.nodes:
            rest.setdefault(t.node, []).append(t)
    if not rest:
        return []
    creep = barrier.creepage or barrier.clearance
    asked = {ly: creep.mm if ly in board.faces else barrier.laminate.mm for ly in board.copper}

    def fields(some: list[Thing]) -> dict[str, Field]:
        return {ly: Field([t for t in some if ly in t.layers], ly) for ly in board.copper}

    parts = {node: fields(some) for node, some in rest.items()}

    def share(x: dict[str, Field], y: dict[str, Field], left: float) -> float | None:
        found = None
        for ly in board.copper:
            if x[ly].rows and y[ly].rows:
                got = least(x[ly], y[ly], (left if found is None else found) * asked[ly])
                found = found if got is None else got.mm / asked[ly]
        return found

    fa, fb = fields(in_a), fields(in_b)
    best: dict[str, float] = {}
    first: dict[str, list[str]] = {}
    for node, f in parts.items():
        if (got := share(f, fa, 1.0)) is not None:
            best[node], first[node] = got, [node]
    heap = [(c, n) for n, c in best.items()]
    heapq.heapify(heap)
    end: tuple[float, list[str]] | None = None
    while heap:
        cost, node = heapq.heappop(heap)
        if cost > best[node] or (end is not None and cost >= end[0]):
            continue
        last = share(parts[node], fb, (1.0 if end is None else end[0]) - cost)
        if last is not None:
            end = (cost + last, first[node])
        for other, f in parts.items():
            if other in first[node]:
                continue
            step = share(parts[node], f, 1.0 - cost)
            if step is not None and cost + step < best.get(other, 1.0):
                best[other], first[other] = cost + step, [*first[node], other]
                heapq.heappush(heap, (cost + step, other))
    if end is None or end[0] >= 1.0 - SLACK / min(asked.values()):
        return []
    way = " and ".join(holes.bare(n) if rest[n][0].kind in COPPER else rest[n][0].what for n in end[1])
    return [
        f"{head}: by way of {way}, in neither group, the gaps from {a.said()} to {b.said()} add up to "
        f"{end[0] * 100:.0f} % of the {creep.mm:g} mm asked ({creep.source})"
    ]


def _stands(head: str, group: Group, board: Board, things: list[Thing]) -> str:
    """How near a group's own copper stands to the board's edge and to a hole: 1 line, no verdict."""
    copper = [t for t in things if t.kind in COPPER]
    if not copper:
        return ""
    segments = [[p, q] for ring in board.outline for p, q in creepage._edges(ring) if p != q]
    said = []
    for what, walls in (
        ("the board's edge", [Thing("", "the board's edge", "wall", dict.fromkeys(board.copper, segments))]),
        ("a hole", [Thing("", w["what"], "wall", dict.fromkeys(board.copper, [w["ring"]]))
                    for w in board.walls if not w["outline"] and not w["plated"]]),
    ):  # fmt: skip
        got = [
            g for ly in board.copper
            if (g := least(Field(copper, ly), Field(walls, ly), 10.0)) is not None
        ]  # fmt: skip
        if got:
            g = min(got, key=lambda g: g.mm)
            said.append(f"{holes.said(g.mm)} mm from {g.b.what} ({g.layers[0]}, {holes.bare(g.a.node)})")
        elif walls:
            said.append(f"over 10 mm from {what}")
    return f"{head}: group {group.label}'s copper stands " + " and ".join(said)


# ---------------------------------------------------------------- the check


def check(project, fab_name: str | None) -> dict:
    """The board held to its barriers, its edge and its shells: {summary, lines, failures, not_judged, edge,
    barriers}. Raises when it cannot run."""
    declared, failures = read_project(project.dir)
    failures = [f"isolation {line}" for line in failures]
    lines: list[str] = []
    root = legend.read_file(project.pcb)
    facts = facts_shells(project, root)
    fab = holes.fab_of(fab_name, list(holes.OUTER))
    asked = {
        "pcb": str(project.pcb),
        "bodies": sorted({*facts, *declared.bodies}),
        "polygons": bool(declared.barriers),
        "reach": fab.edge("F.Cu", 2).mm + SHOWN,
        **(holes.child_asks([], fab.pack) if declared.barriers else {}),
    }
    board = read_board(answer := kicadchild.run("copper", asked), root)
    fab = holes.fab_of(fab_name, board.copper)
    red, unjudged, edge = judge_edge(answer["edge"], board.copper, fab)
    failures += red
    lines += rim_lines(answer["edge"], board.copper, fab)
    shells, bad = shell_nets(board, declared, facts)
    failures += bad + judge_shells(board, shells)
    unjudged += [
        f"shell not judged: {ref} has a metal body and its footprint draws none, on the Fab layer or as a "
        "courtyard: what lies under it is not known: draw its outline on the Fab layer"
        for ref in sorted(shells)
        if len(board.footprints[ref]["body"]) < 3
    ]
    unjudged += [f"isolation {line}" for line in unsourced(declared, project.dir)]
    barriers = []
    if declared.barriers:
        entries, _ = holes.read_project(project.dir, fab.pack)
        crossing = frozenset(ref for b in declared.barriers for ref in b.bridges)
        unsaid = unsaid_holes(answer["holes"], entries, fab.pack)
        room = max(lim.mm for b in declared.barriers for lim in (b.clearance, b.creepage) if lim)
        metal = fasteners(board, entries, fab) + body_things(board, shells, room)
        cuts = (
            creepage.read_copper(project.pcb.read_text(encoding="utf-8")).cuts
            if any(b.slot_mm is not None for b in declared.barriers)
            else []
        )
        for barrier in declared.barriers:
            got = judge_barrier(barrier, board, metal, shells, entries, cuts, crossing, unsaid)
            lines += [got["line"], *got["lines"]]
            failures += got["failures"]
            unjudged += got["not_judged"]
            limits = [lim for lim in (barrier.clearance, barrier.creepage, barrier.laminate) if lim]
            barriers.append(
                {
                    "name": barrier.name,
                    "asked": [lim.mm for lim in limits],
                    "volts": sorted({v for lim in limits for v in lim.volts}),
                    "nets": got["nets"],
                    "chassis": barrier.a.chassis or barrier.b.chassis,
                    "bridges": sorted(barrier.bridges),
                    "layers": got["layers"],
                    "failures": got["failures"],
                }
            )
    if board.outline or declared.barriers:
        unjudged += [
            f"isolation not judged: the pour of {holes.bare(z['net']) or 'no net'} on "
            f"{', '.join(z['layers'])} is not filled, so its distance to a barrier and to the board's edge "
            "is not known: fill the zones (`workcenter design`, or B in KiCad)"
            for z in board.unfilled
        ]
    return {
        "summary": f"isolation: {len(barriers)} barrier{'s' * (len(barriers) != 1)}, {len(failures)} fail, "
        f"{len(unjudged)} not judged",
        "lines": lines,
        "failures": failures,
        "not_judged": unjudged,
        "edge": edge,
        "barriers": barriers,
        "nets": sorted(
            {holes.bare(n) for f in board.footprints.values() for ns in f["pads"].values() for n in ns}
        ),
    }


def unsaid_holes(found: list[dict], entries: dict[str, holes.Entry], pack: dict) -> tuple[str, ...]:
    """The holes a screw goes through (holes.takes_screw) that no entry of mounting.json speaks for."""
    keys, _ = holes.assign(entries, found, pack)
    left = (h["ref"] for k, h in enumerate(found) if k not in keys and holes.takes_screw(h, pack))
    return tuple(dict.fromkeys(left))


def unsourced(declared: Declared, folder: Path) -> list[str]:
    """1 line for each source of a barrier or a body that names no document Via or the project holds."""
    said = []
    for b in declared.barriers:
        for key in ("clearance", "creepage", "laminate"):
            limit = getattr(b, key)
            if limit and (key == "clearance" or limit is not b.clearance):
                said.append((f"{b.name}: {key}", limit.source))
        for ref, row in b.bridges.items():
            said.append((f"{b.name}: bridges: {ref}", row["source"]))
            if "pads" in row:
                said.append((f"{b.name}: bridges: {ref}: pads", row["pads"]["source"]))
    said += [(f"bodies: {ref}", row["source"]) for ref, row in declared.bodies.items()]
    return [
        f"{where} not judged: the source {source!r} names no document: {documents.ASK}"
        for where, source in said
        if not documents.known(source, folder)
    ]


def gate(project, strict: bool, fab: str | None) -> dict:
    """The DRC gate's part: red on a failure, and with --strict on what was not judged. A check that did not
    run is a failure."""
    try:
        found = check(project, fab or legend.fab_named(project.dir, project.name))
    except (ValueError, OSError, RuntimeError, kicadchild.Missing) as exc:
        return {
            "red": True,
            "summary": "isolation: not run",
            "lines": [],
            "failures": [f"isolation check not run: {exc}"],
            "warnings": [],
        }
    unjudged = found["not_judged"]
    return {
        "red": bool(found["failures"]) or (strict and bool(unjudged)),
        "summary": found["summary"],
        "lines": found["lines"],
        "failures": found["failures"] + (unjudged if strict else []),
        "warnings": [] if strict else unjudged,
        "edge": found["edge"],
        "barriers": found["barriers"],
        "nets": found["nets"],
    }


def inspect(project, as_json: bool) -> int:
    """`workcenter inspect isolation`: the same lines without the gate, and the copper nearest the edge on
    each layer. Exit 0 held, 1 a failure, 2 not run."""
    try:
        found = check(project, legend.fab_named(project.dir, project.name))
    except (ValueError, OSError, RuntimeError, kicadchild.Missing) as exc:
        print(f"inspect isolation: {exc}")
        return 2
    if as_json:
        print(json.dumps(found, indent=2))
    else:
        for layer, row in found["edge"].items():
            print(
                f"edge: {layer} {holes.said(row['least'])} to {row['net']} (least {holes.said(row['limit'])})"
            )
        for line in found["lines"] + found["failures"] + found["not_judged"]:
            print(line)
        print(found["summary"])
    return 1 if found["failures"] else 0
