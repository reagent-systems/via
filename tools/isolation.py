#!/usr/bin/env python3
"""isolation — the barriers a project says its board has, measured on its copper; the copper at the board's
edge; the copper under a metal shell; and a README's words of isolation with no barrier behind them.

KiCad's DRC holds 1 clearance between any 2 nets. It does not know that the nets left of a line are at mains
or on a panel's own 0 V, that a screw is part of the cabinet, or that a capacitor across the line undoes it.
The DRC gate (tools/workcenter) asks this module too, after tools/holes.py:

    barrier     `barriers` in mounting.json: 2 groups that must stay apart and the least distances, each
                with its document. Between them the least distance is measured on every copper layer, from
                layer to layer through the laminate, from face to face round the board's edge and through its
                holes and slots, and by way of any conductor of neither group. A part with a pad in both
                groups is a bridge: the barrier names it with its reason and its rating, or it fails.
    edge        copper of any layer, the planes too, to the board's outline: the fab's published distance.
                Asked of every board.
    shell       a connector's metal shell or another metal body: copper of another net bare of solder mask
                under it fails. Asked of every board.
    README      a sentence that says isolated, mains, creepage and the like (WORDS) on a project with no
                barrier fails, quoted.

mounting.json, beside `holes` (tools/holes.py):

    {"barriers": {
       "0 V to chassis": {
         "a": {"nets": ["GND", "/LOOP_*"]},
         "b": {"chassis": true, "edges": {"left": 3.0}, "shells": ["J2"]},
         "clearance": {"mm": 1.5, "source": "<document, clause or table, page>"},
         "creepage": {"mm": 1.5, "source": "<...>", "slot_mm": 1.0},
         "laminate": {"mm": 0.4, "source": "<...>"},
         "bridges": {"C9": {"why": "<...>", "rating": "<...>", "source": "<...>"}}}},
     "bodies": {"J7": {"pads": ["2"], "source": "<drawing, page>"}},
     "not_isolation": {"<words of a README sentence>": "<why it claims no barrier>"}}

`nets` takes names and patterns; `*` is every net the other group does not take. `chassis` is every fastener
of `holes`, each metal shell that is on no net of the other group, and the sides under `edges`, where metal
bears on the board that many mm in from the edge. `shells` are connectors whose shell touches the chassis.
`laminate` is the least distance through the board's own material, on an inner layer and between layers; with
none stated the clearance is asked there too.

The copper comes from KiCad's own geometry as polygons (tools/kicadchild.py, `copper`), never inside its
true edge; a distance is never read longer than it is. Solder mask is not counted as insulation.
"""

from __future__ import annotations

import fnmatch
import heapq
import json
import math
import re
from collections.abc import Iterable
from dataclasses import dataclass, field
from pathlib import Path

import creepage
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
# The words that say a board isolates something. Each is a whole word, in any case of letters.
WORDS = re.compile(
    r"\b(isolated|isolation|galvanic(?:ally)?|earth[ -]faults?|floating|creepage|clearances?|SELV|mains|"
    r"double[ -]insulat(?:ed|ion)|reinforced)\b",
    re.IGNORECASE,
)
VERSION_RE = re.compile(r"v\d+(\.\d+)*$")


class Refusal(ValueError):
    """An entry of mounting.json that says too little or names what the board lacks: 1 line."""


# ---------------------------------------------------------------- the declaration


@dataclass
class Limit:
    mm: float
    source: str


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
    not_isolation: dict[str, str] = field(default_factory=dict)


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
    row = _object(where, value, ("mm", "source"), more)
    mm = _mm(f"{where}: mm", row["mm"])
    if not mm:
        raise Refusal(f"{where}: mm: a barrier of 0 mm keeps nothing apart")
    return Limit(mm, _text(f"{where}: source", row["source"]))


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
    """The barriers, the metal bodies and the sentences of the project's mounting.json, and 1 line for each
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
                elif key == "bodies":
                    said = _object(where, row, ("source",), ("pads",))
                    _text(f"{where}: source", said["source"])
                    out.bodies[name] = {
                        "pads": _names(f"{where}: pads", said["pads"]) if "pads" in said else []
                    }
                else:
                    out.not_isolation[_text(where, name)] = _text(where, row)
            except Refusal as exc:
                bad.append(str(exc))
    return out, bad


# ---------------------------------------------------------------- the README


def sentences(text: str) -> list[str]:
    """The sentences of a Markdown text: no fenced code, no comment, nothing between 2 comments of
    `workcenter`, which a command fills. A cell of a table is a text of its own."""
    text = re.sub(r"<!-- (workcenter [\w -]+?) -->.*?<!-- /\1 -->", "\n\n", text, flags=re.S)
    text = re.sub(r"<!--.*?-->", "", text, flags=re.S)
    text = re.sub(r"^( {0,3})(```+|~~~+).*?^ {0,3}\2[^\n]*$", "\n", text, flags=re.S | re.M)
    text = re.sub(r"\]\([^)\s]*(?:\s+\"[^\"]*\")?\)", "]", text)  # a link's target says nothing
    blocks, run = [], []
    for line in [*text.splitlines(), ""]:
        row = line.strip()
        starts = re.match(r"([-*+]|\d+[.)])\s|[#>|]", row)
        if (not row or starts) and run:
            blocks.append(" ".join(run))
            run = []
        if row.startswith("|"):
            blocks += [cell.strip() for cell in row.strip("|").split("|")]
        elif row:
            run.append(re.sub(r"^([-*+]|\d+[.)]|#+|>)\s+", "", row))
    out = []
    for block in blocks:
        out += [s.strip() for s in re.split(r"(?<=[.!?])\s+(?=[\"'`*(\[]*[A-Z0-9])", block) if s.strip()]
    return out


def readmes(folder: Path) -> list[Path]:
    """The README of a board: the one beside it, and its version folder's when the board lies in a folder
    of the version (`v0.1/driver/`)."""
    found = [folder / "README.md"]
    if VERSION_RE.match(folder.parent.name) and not VERSION_RE.match(folder.name):
        found.append(folder.parent / "README.md")
    return [p for p in found if p.is_file()]


def judge_readme(folder: Path, declared: Declared) -> tuple[list[str], list[str]]:
    """(failures, lines): each sentence that speaks of isolation on a project that states no barrier. A
    version's README is answered by a barrier of any of its boards."""
    failures, lines = [], []
    spent: set[str] = set()
    for path in readmes(folder):
        kin = [] if path.parent == folder else sorted(p.parent for p in path.parent.glob(f"*/{PROJECT_FILE}"))
        barred = bool(declared.barriers) or any(read_project(d)[0].barriers for d in kin)
        name = path.name if path.parent == folder else f"../{path.name}"
        for said in sentences(path.read_text(encoding="utf-8", errors="replace")):
            found = list(dict.fromkeys(m.group(0) for m in WORDS.finditer(said)))
            if not found:
                continue
            words = " ".join(said.split())
            why = next((k for k in declared.not_isolation if " ".join(k.split()) in words), None)
            if why is not None:
                spent.add(why)
                if not barred:
                    lines.append(
                        f'isolation {name}: "{words}": no claim of a barrier: {declared.not_isolation[why]}'
                    )
            elif not barred:
                failures.append(
                    f'isolation {name}: "{words}" says {", ".join(found)}, and {PROJECT_FILE} declares no '
                    "barrier: nothing measured it"
                )
    failures += [
        f'isolation {PROJECT_FILE} not_isolation: "{k}" stands in no sentence of the README that speaks of '
        "isolation"
        for k in declared.not_isolation
        if k not in spent
    ]
    return failures, lines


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
    pins: frozenset[str] = frozenset()  # of a shell: the nets of its own part's pads

    def said(self) -> str:
        return f"{holes.bare(self.node)} ({self.what})" if self.kind in COPPER else self.what


COPPER = ("pad", "via", "track", "drawing", "pour")


def _ring(points: list) -> list:
    """A polygon of the child's answer in mm. The copper's polygons lie on KiCad's grid of 1 nm."""
    return [(x / 1e6, y / 1e6) for x, y in points]


def _apart(a: Thing, b: Thing) -> bool:
    """Whether the way between 2 things counts. A shell stands over its own part's pads, and a track that
    leaves one of them runs out under it: the maker's distance there, not the board's."""
    for shell, other in ((a, b), (b, a)):
        if shell.kind == "shell" and (
            (other.kind == "pad" and other.ref == shell.ref)
            or (other.kind in ("track", "via") and other.node in shell.pins)
        ):
            return False
    return True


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


def heights(root: list, names: list[str]) -> dict[str, float]:
    """How deep each copper layer lies, mm: the dielectric over it as the board file's stackup gives it.
    With no stackup 2 layers have the board's thickness between them, and more have 0, which is less than
    any board's: `stackup_said` says so."""
    setup = kicadgen.child(root, "setup")
    stack = kicadgen.child(setup, "stackup") if setup is not None else None
    if stack is not None:
        out, deep = {}, 0.0
        for layer in kicadgen.children(stack, "layer"):
            name = str(layer[1])
            if name in names:
                out[name] = deep
            elif name.startswith("dielectric"):
                deep += sum(float(kicadgen.atoms(t)[0]) for t in kicadgen.children(layer, "thickness"))
        if set(out) == set(names) and deep > 0:
            return out
    general = kicadgen.child(root, "general")
    thick = kicadgen.child(general, "thickness") if general is not None else None
    whole = float(kicadgen.atoms(thick)[0]) if thick is not None else 0.0
    return {name: whole if len(names) == 2 and k else 0.0 for k, name in enumerate(names)}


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
        heights(root, answer["copper"]),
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


def edge_limit(fab: holes.Fab, layer: str, layers: int) -> holes.Limit:
    """The least copper to the board's edge: the fab's, and the least any fab publishes with none named."""
    if fab.name and fab.name not in fab.pack["fabs"]:  # a rule file of the project's own
        mm = kicadgen.fab_minimums(fab.text).get("min_copper_edge_clearance")
        if mm:
            return holes.Limit(mm, f"copper to the board's edge, {fab.name}")
    limit = fab.copper("cutout", layer, layers)
    return holes.Limit(
        limit.mm, limit.why.replace("hole to copper", "copper to the board's edge"), limit.known
    )


def judge_edge(rows: list[dict], names: list[str], fab: holes.Fab) -> tuple[list[str], list[str], dict]:
    """(failures, not judged, the least on each layer): copper to the board's own outline, every layer, from
    the child's `edge`. A cutout inside it is a hole to tools/holes.py."""
    failures, unjudged, found = [], [], {}
    for row in rows:
        layer, mm = row["layer"], row["mm"]
        net = "no net" if holes.no_net(row["net"]) else holes.bare(row["net"])
        limit = edge_limit(fab, layer, len(names))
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
    if folder is None or not any('"shell"' in p.read_text(encoding="utf-8") for p in folder.glob("*.json")):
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
    off = fab.position().mm
    for key, entry in entries.items():
        if entry.fastener == holes.NONE:
            continue
        m = holes.CUTOUT_RE.match(key)
        rings = [w["ring"] for w in board.walls if not w["outline"] and w["ref"] == key]
        if m:
            at = (float(m[1]), float(m[2]))
            rings = [
                w["ring"]
                for w in board.walls
                if not w["outline"] and not w["ref"] and math.dist(at, _middle(w["ring"])) < 0.05
            ]
        if not rings:
            continue  # tools/holes.py names an entry of no hole
        ring = max(rings, key=lambda r: abs(creepage._area(r)))
        room = dict.fromkeys(board.copper, off)
        for face, mm in entry.bearing.items():
            layer = board.faces[0] if face == "F.Cu" else board.faces[1]
            room[layer] = (mm - entry.screw) / 2 + off
        node = f"the fastener in {key}"
        if entry.bond != holes.NONE:
            nets = {t.node for t in board.things}
            node = next((n for n in nets if holes.bare(n) == holes.bare(entry.bond)), node)
        out.append(
            Thing(node, f"the fastener in {key}", "fastener", dict.fromkeys(board.copper, [ring]), key, room)
        )
    return out


def _middle(ring: list) -> tuple[float, float]:
    x0, y0, x1, y1 = creepage._index(ring).box
    return ((x0 + x1) / 2, (y0 + y1) / 2)


def body_things(board: Board, shells: dict[str, set[str]]) -> list[Thing]:
    """Each metal body on its face, on its shell's net, or a conductor of its own."""
    out = []
    for ref, nets in sorted(shells.items()):
        part = board.footprints[ref]
        if len(part["body"]) < 3:
            continue
        node = sorted(nets)[0] if nets else f"the shell of {ref}"
        pins = frozenset(n for ns in part["pads"].values() for n in ns)
        shape = {part["face"]: [_ring(part["body"])]}
        out.append(Thing(node, f"the shell of {ref}", "shell", shape, ref, pins=pins))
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
    narrower one (`*` is the rest)."""
    out, bad = set(), []

    def match(patterns: Iterable[str], net: str) -> bool:
        return any(fnmatch.fnmatchcase(net, p) or fnmatch.fnmatchcase(holes.bare(net), p) for p in patterns)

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
    barrier: Barrier, board: Board, metal: list[Thing], shells: dict[str, set[str]], entries: dict, cuts
) -> dict:
    """1 barrier held: {line, lines, failures, layers}."""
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
            "layers": {},
        }
    a, b = Group("a", a_nets, barrier.a), Group("b", b_nets, barrier.b)
    edges = [t for g in (a, b) for t in edge_metal(board, g.side.edges)]
    things = [*board.things, *metal, *edges]
    fails += _bridges(head, barrier, a, b, board, shells, entries, metal, edges)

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
        f"{ref} bridges it: {row['why']}, rated {row['rating']}" for ref, row in barrier.bridges.items()
    ]
    verdict = "FAIL" if fails else "held"
    return {
        "line": f"{head}: {verdict}: {a.said()} against {b.said()}: {', '.join(parts)}",
        "lines": [s for s in stands if s] + [f"{head}: {n}" for n in notes],
        "failures": fails,
        "layers": layers,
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


def _bridges(head, barrier, a: Group, b: Group, board: Board, shells, entries, metal, edges) -> list[str]:
    """Every part that joins the groups and is not named, every name that joins nothing, and every net of
    neither group with a part to each. Adds the chassis's own conductors to its group."""
    fails: list[str] = []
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
    # A net of neither group with a part to each: a run of parts carries the current as 1 part would.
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
            for ref in touch[n] - set(barrier.bridges):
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
    return fails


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
    """The board held to its barriers, its edge and its shells, and its README to its barriers: {summary,
    lines, failures, not_judged, edge, barriers}. Raises when it cannot run."""
    declared, failures = read_project(project.dir)
    failures = [f"isolation {line}" for line in failures]
    said, lines = judge_readme(project.dir, declared)
    failures += said
    root = legend.read_file(project.pcb)
    facts = facts_shells(project, root)
    fab = holes.fab_of(fab_name, list(holes.OUTER))
    asked = {
        "pcb": str(project.pcb),
        "bodies": sorted({*facts, *declared.bodies}),
        "polygons": bool(declared.barriers),
        "reach": edge_limit(fab, "F.Cu", 2).mm + SHOWN,
    }
    board = read_board(answer := kicadchild.run("copper", asked), root)
    fab = holes.fab_of(fab_name, board.copper)
    red, unjudged, edge = judge_edge(answer["edge"], board.copper, fab)
    failures += red
    shells, bad = shell_nets(board, declared, facts)
    failures += bad + judge_shells(board, shells)
    barriers = []
    if declared.barriers:
        entries, _ = holes.read_project(project.dir, fab.pack)
        metal = fasteners(board, entries, fab) + body_things(board, shells)
        cuts = (
            creepage.read_copper(project.pcb.read_text(encoding="utf-8")).cuts
            if any(b.slot_mm is not None for b in declared.barriers)
            else []
        )
        for barrier in declared.barriers:
            got = judge_barrier(barrier, board, metal, shells, entries, cuts)
            lines += [got["line"], *got["lines"]]
            failures += got["failures"]
            barriers.append({"name": barrier.name, "layers": got["layers"], "failures": got["failures"]})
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
    }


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
