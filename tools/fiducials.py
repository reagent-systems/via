#!/usr/bin/env python3
"""fiducials: a board assembled by machine, held to what its assembler publishes about fiducial marks, edge
rails and tooling holes.

A pick-and-place machine finds a board by its fiducial marks: bare round copper pads with an opening in the
solder mask round them, on each side that holds surface-mount parts. A conveyor grips the board by 2
opposite edges. Neither is a net, so ERC and DRC say nothing when they are missing.

The parts, the marks, the holes and the edge are read from the board file. The 1 thing no file can say is
who assembles the board, and a project states it in `assembly.json`:

    {"assembler": "jlcpcb-standard"}                          a service of rules/assembly/assemblers.json
    {"assembler": "jlcpcb-standard", "rails": "assembler"}    the service adds the rails and their marks
    {"assembler": "house.json"}                               the project's own rules, in the same form
    {"assembler": "by hand", "why": "5 boards for the bench"} no machine places a part

A board with surface-mount parts and no assembly.json is not judged: 1 line, which fails a --strict run.

A mark is a footprint that says it is one (its library name, its tags or its designator, or KiCad's fiducial
property on its pad), or a lone round undrilled pad on no net, whatever it is called. A mark that breaks a
rule fails, and is not counted. A lone pad nothing calls a mark counts only when it holds every rule.

`gate` is the DRC gate's part, on the board. `panel_gate` is the EXPORT gate's part, on the panel KiKit made
from panel.json: marks, rails and tooling holes on a panel's frame are judged there, not on the board alone.
Standard library only.
"""

from __future__ import annotations

import json
import math
import re
from dataclasses import dataclass, field
from pathlib import Path

import legend as lg
import mechfile
from kicadgen import atoms, child, children

ROOT = Path(__file__).resolve().parent.parent
PACK = ROOT / "rules" / "assembly" / "assemblers.json"
ID = "fiducials-tooling"
FILE = mechfile.label(ID)
BY_HAND = "by hand"
EPS = 1e-3  # 1 um: KiCad writes a board to 1 nm, and a panel's turned places round at less than this
ASKS = {
    "marks": (
        "diameter_min_mm diameter_max_mm opening_ratio clear_ratio clear_of_silk edge_mm same_size no_paste"
    ).split(),
    "board": (
        "count corners local rail_mm part_edge_mm sides size_min_mm size_max_mm tooling_holes tooling_hole_mm"
    ).split(),
}
FIDUCIAL = re.compile(r"fiducial", re.IGNORECASE)
FID_REF = re.compile(r"^FID\d*$", re.IGNORECASE)
SIDES = {"F": "front", "B": "back"}

Point = tuple[float, float]


class Fault(ValueError):
    """An assembly.json or a rule file the check cannot take: the line names the file and the key."""


@dataclass
class Service:
    """What 1 assembler asks: each limit with the document it was read from."""

    key: str
    name: str
    asks: dict  # marks, board and panel, each {limit: {value, document, says}}
    documents: dict
    adds: dict | None  # the document that says it adds rails and marks itself

    def limits(self, panel: bool) -> dict:
        """The marks' and the board's limits, or, on a panel, the marks' as the panel's own replace them."""
        found = {**self.asks.get("marks", {}), **self.asks.get("panel" if panel else "board", {})}
        return {k: v for k, v in found.items() if v["value"] is not None}


@dataclass
class Stated:
    service: Service | None  # None: by hand
    rails: str  # "" or "assembler"
    why: str


@dataclass
class Mark:
    ref: str
    side: str  # F or B
    x: float
    y: float
    d: float  # the copper's diameter, 0 when it is not round
    opening: float  # the mask opening's diameter, 0 when mask covers it
    named: bool  # something calls it a mark
    round: bool
    drilled: bool
    paste: bool
    pad: list = field(repr=False, default_factory=list)

    @property
    def where(self) -> str:
        return f"{self.ref or 'a mark'} at ({_mm(self.x)}, {_mm(self.y)}) on {self.side}.Cu"


@dataclass
class Placed:
    ref: str
    side: str
    smd: bool
    body: list[Point]
    pads: list[tuple[float, float]]  # each soldered land's centre in the part's own frame
    x: float
    y: float
    rot: float

    @property
    def box(self) -> tuple[float, float, float, float]:
        xs, ys = [p[0] for p in self.body], [p[1] for p in self.body]
        return (min(xs), min(ys), max(xs), max(ys))


@dataclass
class Read:
    marks: list[Mark]
    parts: list[Placed]
    edge: list[tuple[Point, Point]]  # the outer outline
    straight: list[tuple[Point, Point]]  # its lines, no arc's chords
    holes: list[tuple[float, float, float]]  # holes with no plating: x, y, diameter
    root: list
    board: lg.Board

    @property
    def box(self) -> tuple[float, float, float, float] | None:
        pts = [p for s in self.edge for p in s]
        return lg._bounds(pts)


def _mm(v: float) -> str:
    return f"{v:.3f}".rstrip("0").rstrip(".")


# ---------------------------------------------------------------- the project's file and the rules


def _checked(data: object, path: Path) -> dict:
    if not isinstance(data, dict):
        raise Fault(f"{path.name}: a JSON object is asked")
    return data


def _json(path: Path) -> dict:
    try:
        return _checked(json.loads(path.read_text(encoding="utf-8")), path)
    except (OSError, UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise Fault(f"{path.name}: {exc}") from exc


def _service(key: str, data: dict, documents: dict, where: str) -> Service:
    """1 assembler's rules, each limit held to have a value of its kind and a document."""
    for part in ("marks", "board", "panel"):
        if not isinstance(data.get(part, {}), dict):
            raise Fault(f"{where}: {part}: an object of limits is asked")
        for name, limit in data.get(part, {}).items():
            at = f"{where}: {part}.{name}"
            if name not in ASKS["marks"] + ASKS["board"]:
                raise Fault(f"{at}: no such limit; the limits are {', '.join(ASKS['marks'] + ASKS['board'])}")
            if not isinstance(limit, dict) or "value" not in limit or not str(limit.get("says", "")).strip():
                raise Fault(f"{at}: write {{value, document, says}}, `says` the document's own words")
            if limit.get("document") not in documents:
                raise Fault(f"{at}: its document is not in `documents` with a url and the day it was read")
            value = limit["value"]
            pair = name in ("size_min_mm", "size_max_mm")
            flag = name in ("clear_of_silk", "same_size", "no_paste")
            numbers = value if pair and isinstance(value, list) and len(value) == 2 else [value]
            held = (
                value is None
                or (flag and value is True)
                or (
                    not flag
                    and pair == (len(numbers) == 2)
                    and all(
                        isinstance(n, int | float) and not isinstance(n, bool) and math.isfinite(n) and n > 0
                        for n in numbers
                    )
                )
            )
            if not held:
                raise Fault(f"{at}: its value {value!r} is not {'2 numbers' if pair else 'a number'} over 0")
    for doc, entry in documents.items():
        if not isinstance(entry, dict) or not all(str(entry.get(k, "")).strip() for k in ("url", "read")):
            raise Fault(f"{where}: documents.{doc}: write its url and the day it was read")
    return Service(key, str(data.get("name", key)), data, documents, data.get("assembler_adds"))


def services(path: Path = PACK) -> dict[str, Service]:
    data = _json(path)
    return {k: _service(k, v, data["documents"], f"{path.name}: {k}") for k, v in data["assemblers"].items()}


def stated(folder: Path) -> Stated | None:
    """What the check's part of mechanical.json says, or None with none."""
    data = mechfile.section(folder, ID)
    if data is None:
        return None
    known = services()
    for key in data:
        if key not in ("assembler", "rails", "why"):
            raise Fault(f"{FILE}: no key {key!r}: its keys are assembler, rails and why")
    name, rails, why = data.get("assembler"), data.get("rails", ""), str(data.get("why") or "").strip()
    if rails not in ("", "assembler"):
        raise Fault(
            f'{FILE}: rails is {rails!r}: write "assembler" when the assembler adds them, or leave it out'
        )
    if name == BY_HAND:
        if not why:
            raise Fault(f'{FILE}: "{BY_HAND}" asks for `why`: who places the parts, and how many boards')
        if rails:
            raise Fault(f'{FILE}: "{BY_HAND}" and rails by an assembler cannot both hold: leave 1 out')
        return Stated(None, "", why)
    if name in known:
        service = known[name]
    elif isinstance(name, str) and name.endswith(".json"):
        own = folder / name
        data = _json(own)
        documents = data.get("documents")
        if not isinstance(documents, dict) or not isinstance(data.get("board"), dict):
            raise Fault(f"{name}: write `documents`, `marks` and `board` as rules/assembly/README.md shows")
        if "count" not in data["board"]:
            raise Fault(
                f"{name}: board.count: write the marks a side the assembler asks, "
                "or null with the words that say none"
            )
        service = _service(own.stem, data, documents, own.name)
    else:
        raise Fault(
            f"{FILE}: assembler {name!r} is not known: write {', '.join(sorted(known))}, "
            f'the name of your own rules file (.json), or "{BY_HAND}" with why'
        )
    if rails and not service.adds:
        raise Fault(
            f"{FILE}: {service.name}'s pages do not say it adds rails and marks: draw them, or ask it"
        )
    return Stated(service, rails, why)


# ---------------------------------------------------------------- the board


def _layers(node: list) -> set[str]:
    """The layers an item names, `*.Cu` and `F&B.Cu` written out for the 2 outer ones."""
    found: set[str] = set()
    for a in atoms(child(node, "layers") or child(node, "layer") or ["layers"]):
        side, _, kind = str(a).partition(".")
        found |= {f"{s}.{kind}" for s in (("F", "B") if side in ("*", "F&B") else (side,))}
    return found


def _net(node: list, names: dict[str, str] | None = None) -> str:
    """An item's net. A track and a via name it by its number in an older board file: `names` has them."""
    net = child(node, "net")
    name = str(atoms(net)[-1]) if net and atoms(net) else ""
    name = (names or {}).get(name, name)
    return "" if name.startswith("unconnected-") or name == "0" else name


def _drill(pad: list) -> float:
    drill = child(pad, "drill")
    sizes = [float(a) for a in atoms(drill) if a != "oval"] if drill else []
    return min(sizes[:2]) if sizes else 0.0


def _shapes(node: list, head: str, layer: str) -> list[list]:
    return [
        n
        for n in node[1:]
        if isinstance(n, list)
        and n
        and str(n[0]).startswith(head)
        and "text" not in str(n[0])
        and layer in _layers(n)
    ]


def _ref(fp: list) -> str:
    return next((str(p[2]) for p in children(fp, "property") if str(p[1]) == "Reference"), "")


def _place(fp: list) -> tuple[float, float, float]:
    at = [float(a) for a in atoms(child(fp, "at") or ["at"])]
    return (at[0], at[1], at[2] if len(at) > 2 else 0.0)


def _flag(fp: list, *names: str) -> bool:
    words = [str(a) for a in atoms(child(fp, "attr") or ["attr"])]
    return any(n in words for n in names)


def _mark(fp: list, margin: float) -> Mark | None:
    """The mark a footprint is, or None: 1 copper pad, called a mark or lone, round and on no net."""
    ref, origin = _ref(fp), _place(fp)
    copper = [p for p in children(fp, "pad") if _layers(p) & {"F.Cu", "B.Cu"}]
    tags = " ".join(str(a) for a in atoms(child(fp, "tags") or ["tags"]))
    # KiCad's own property: pad_prop_fiducial_glob or pad_prop_fiducial_loc
    called = any(FIDUCIAL.search(str(a)) for p in copper for c in children(p, "property") for a in atoms(c))
    name = str(fp[1]).rpartition(":")[2]
    called = called or bool(FIDUCIAL.search(name) or FIDUCIAL.search(tags) or FID_REF.match(ref))
    lone = (
        len(copper) == 1
        and str(copper[0][2]) == "smd"
        and str(copper[0][3]) == "circle"
        and not _net(copper[0])
    )
    if not copper or not (called or lone):
        return None
    pad = copper[0]
    at = [float(a) for a in atoms(child(pad, "at"))]
    x, y = lg.to_board(*origin, at[0], at[1])
    w, h = lg._xy(child(pad, "size"))
    side = "F" if "F.Cu" in _layers(pad) else "B"
    is_round = len(copper) == 1 and (
        str(pad[3]) == "circle" or (str(pad[3]) in ("oval", "roundrect") and abs(w - h) < EPS and _full(pad))
    )
    opening, mask = 0.0, f"{side}.Mask"
    if mask in _layers(pad):
        own = next(
            (lg._f(child(n, "solder_mask_margin")) for n in (pad, fp) if child(n, "solder_mask_margin")),
            margin,
        )
        opening = w + 2 * own
    # An opening drawn on its own: a pad on the mask alone, or a filled circle, about the same centre.
    for other in children(fp, "pad"):
        if other is not pad and _layers(other) & {mask} and not _layers(other) & {"F.Cu", "B.Cu"}:
            oat = [float(a) for a in atoms(child(other, "at"))]
            if math.hypot(oat[0] - at[0], oat[1] - at[1]) < EPS and str(other[3]) == "circle":
                opening = max(opening, lg._f(child(other, "size")))
    for shape in _shapes(fp, "fp_circle", mask):
        (cx, cy), (ex, ey) = lg._xy(child(shape, "center")), lg._xy(child(shape, "end"))
        if math.hypot(cx - at[0], cy - at[1]) < EPS and _filled(shape):
            opening = max(opening, 2 * math.hypot(ex - cx, ey - cy))
    drilled = _drill(pad) > 0
    paste = any(
        f"{side}.Paste" in _layers(p) for p in children(fp, "pad")
    )  # paste on the mark hides its copper
    return Mark(ref, side, x, y, w if is_round else 0.0, opening, called, is_round, drilled, paste, pad)


def _full(pad: list) -> bool:
    """A square oval pad, or a square roundrect whose corners take half its side: a circle."""
    return str(pad[3]) == "oval" or abs(lg._f(child(pad, "roundrect_rratio")) - 0.5) < 1e-9


def _filled(shape: list) -> bool:
    fill = child(shape, "fill")
    words = [str(a) for a in atoms(fill)] if fill else []
    kind = child(fill, "type") if fill else None
    return "yes" in words or "solid" in words or bool(kind and "solid" in atoms(kind))


def _part(fp: list) -> Placed | None:
    """A part the assembler solders: some land on a net or with paste, fitted, and in the placement file or
    in the parts list. A part taken out of the placement file alone still has to be soldered."""
    if _flag(fp, "dnp") or (_flag(fp, "exclude_from_pos_files") and _flag(fp, "exclude_from_bom")):
        return None
    pads = children(fp, "pad")
    side = "B" if (_layers(fp) & {"B.Cu"}) else "F"
    pasted = [p for p in pads if str(p[2]) == "smd" and _layers(p) & {"F.Paste", "B.Paste"}]
    lands = [p for p in pasted if _layers(p) & {"F.Cu", "B.Cu"}]
    plated = [p for p in pads if str(p[2]) == "thru_hole"]
    if not lands and (not plated or _flag(fp, "exclude_from_pos_files")):
        return None
    origin = _place(fp)
    body: list[Point] = []
    for layer in ("Fab", "CrtYd"):
        body = body or [
            lg.to_board(*origin, *p) for s in _shapes(fp, "fp_", f"{side}.{layer}") for p in lg._path(s)
        ]
    for p in [] if body else pads:
        at = [float(a) for a in atoms(child(p, "at"))]
        w, h = lg._xy(child(p, "size"))
        cx, cy = lg.to_board(*origin, at[0], at[1])
        body += lg._pad_corners(cx, cy, w, h, at[2] if len(at) > 2 else 0.0)
    centres = [lg._xy(child(p, "at")) for p in lands]
    return Placed(_ref(fp), side, bool(lands), lg._hull(body), centres, *origin)


def _outer(edges: list[tuple[Point, Point]]) -> list[tuple[Point, Point]]:
    """The outer outline: of the closed runs of Edge.Cuts lines, the one with the largest box. A slot or a
    cutout is another run, and no conveyor touches it."""
    group: dict[tuple[float, float], tuple[float, float]] = {}

    def top(p):
        while group.setdefault(p, p) != p:
            group[p] = group[group[p]]
            p = group[p]
        return p

    def key(p: Point):
        return (round(p[0], 3), round(p[1], 3))

    for a, b in edges:
        group[top(key(a))] = top(key(b))
    runs: dict[tuple[float, float], list] = {}
    for a, b in edges:
        runs.setdefault(top(key(a)), []).append((a, b))

    def area(run) -> float:
        x1, y1, x2, y2 = lg._bounds([p for s in run for p in s])
        return (x2 - x1) * (y2 - y1)

    return max(runs.values(), key=area, default=[])


def _straight(root: list) -> list[tuple[Point, Point]]:
    """Each straight line of Edge.Cuts, a footprint's own included: no chord of an arc or a circle."""
    found = []
    for holder, head, origin in [
        (root, "gr_", (0.0, 0.0, 0.0)),
        *((f, "fp_", _place(f)) for f in children(root, "footprint")),
    ]:
        for s in _shapes(holder, head, "Edge.Cuts"):
            if s[0][3:] in ("line", "rect", "poly"):
                pts = [lg.to_board(*origin, *p) for p in lg._path(s)]
                found += list(zip(pts, pts[1:], strict=False))
    return found


def read(root: list) -> Read:
    setup = child(root, "setup")
    margin = lg._f(child(setup, "pad_to_mask_clearance")) if setup else 0.0
    marks, parts, holes = [], [], []
    for fp in children(root, "footprint"):
        mark = _mark(fp, margin)
        if mark:
            marks.append(mark)
        else:
            part = _part(fp)
            if part and part.body:
                parts.append(part)
        for pad in children(fp, "pad"):
            if str(pad[2]) == "np_thru_hole" and "oval" not in atoms(child(pad, "drill") or ["drill"]):
                at = lg._xy(child(pad, "at"))
                holes.append((*lg.to_board(*_place(fp), *at), _drill(pad)))
    board = lg.read_board(root)
    return Read(marks, parts, _outer(board.edges), _straight(root), holes, root, board)


# ---------------------------------------------------------------- what stands by a mark


def _inside(p: Point, poly: list[Point]) -> bool:
    odd = False
    for (x1, y1), (x2, y2) in zip(poly, poly[1:] + poly[:1], strict=True):
        if (y1 > p[1]) != (y2 > p[1]) and p[0] < (x2 - x1) * (p[1] - y1) / (y2 - y1) + x1:
            odd = not odd
    return odd


def _to_path(p: Point, pts: list[Point], filled: bool) -> float:
    if not pts:
        return math.inf
    if filled and len(pts) > 2 and _inside(p, pts):
        return 0.0
    if len(pts) == 1:
        return math.dist(p, pts[0])
    return min(lg._to_segment(p, a, b) for a, b in zip(pts, pts[1:], strict=False))


def _pad_gap(p: Point, pad: list, origin) -> float:
    """From a point to a pad's copper."""
    at = [float(a) for a in atoms(child(pad, "at"))]
    cx, cy = lg.to_board(*origin, at[0], at[1])
    angle = at[2] if len(at) > 2 else 0.0
    w, h = lg._xy(child(pad, "size"))
    kind = str(pad[3])
    r = 0.0
    if kind in ("circle", "oval"):
        r = min(w, h) / 2
    elif kind == "roundrect":
        r = lg._f(child(pad, "roundrect_rratio")) * min(w, h)
    corners = lg._pad_corners(cx, cy, max(w - 2 * r, 1e-9), max(h - 2 * r, 1e-9), angle)
    gap = _to_path(p, [*corners, corners[0]], True) - r
    for prim in (child(pad, "primitives") or ["primitives"])[1:]:
        if isinstance(prim, list):
            pts = [lg.to_board(cx, cy, angle, *q) for q in lg._path(prim)]
            gap = min(gap, _to_path(p, pts, True) - _width(prim) / 2)
    return gap


def _width(node: list) -> float:
    return lg._f(child(node, "width") or child(child(node, "stroke") or ["stroke"], "width"))


def _box_gap(p: Point, b) -> float:
    return math.hypot(max(b[0] - p[0], 0, p[0] - b[2]), max(b[1] - p[1], 0, p[1] - b[3]))


def crowd(got: Read, m: Mark, silk: bool) -> tuple[list[tuple[float, str]], bool]:
    """What stands on a mark's side, nearest first: (from the mark's centre, what it is). The second is
    whether a pour covers the mark and holds no copper yet: KiCad fills it at the next DRC with a refill."""
    p, layer, near, unfilled = (m.x, m.y), f"{m.side}.Cu", [], False
    root = got.root
    nets = {str(a[0]): str(a[1]) for a in map(atoms, children(root, "net")) if len(a) == 2}
    for node in root[1:]:
        if not isinstance(node, list) or not node:
            continue
        head = node[0]
        if head in ("segment", "arc") and layer in _layers(node):
            pts = lg._path([f"gr_{'line' if head == 'segment' else 'arc'}", *node[1:]])
            near.append(
                (_to_path(p, pts, False) - _width(node) / 2, f"a track of {_net(node, nets) or 'no net'}")
            )
        elif head == "via":
            if layer in _layers(node):
                gap = math.dist(p, lg._xy(child(node, "at"))) - lg._f(child(node, "size")) / 2
                near.append((gap, f"a via of {_net(node, nets) or 'no net'}"))
        elif head == "zone" and layer in _layers(node) and child(node, "keepout") is None:
            fills = [f for f in children(node, "filled_polygon") if layer in _layers(f)]
            named = child(node, "net_name")
            name = _net(["zone", ["net", *atoms(named)] if named else child(node, "net")], nets)
            for f in fills:
                pts = [lg._xy(q) for q in children(child(f, "pts"), "xy")]
                near.append((_to_path(p, pts + pts[:1], True), f"the pour of {name or 'no net'}"))
            if not fills:
                for poly in children(node, "polygon"):
                    pts = [lg._xy(q) for q in children(child(poly, "pts"), "xy")]
                    unfilled = unfilled or _inside(p, pts)
        elif head == "footprint":
            origin = _place(node)
            ref = _ref(node)
            for pad in children(node, "pad"):
                if pad is m.pad:
                    continue
                if layer in _layers(pad) or _drill(pad):
                    gap = _pad_gap(p, pad, origin)
                    near.append((gap, f"{'a hole' if str(pad[2]) == 'np_thru_hole' else 'a pad'} of {ref}"))
            near += _drawn(node, "fp_", layer, p, origin, f"copper drawn in {ref}")
            if silk:
                near += _drawn(node, "fp_", f"{m.side}.SilkS", p, origin, f"a legend line of {ref}")
    near += _drawn(root, "gr_", layer, p, (0.0, 0.0, 0.0), "copper drawn on the board")
    near += [
        (_box_gap(p, t.box), t.what)
        for t in _copper_texts(root, layer)
        + ([t for t in got.board.texts if t.layer == f"{m.side}.SilkS"] if silk else [])
    ]
    if silk:
        near += _drawn(root, "gr_", f"{m.side}.SilkS", p, (0.0, 0.0, 0.0), "a legend line")
        near += [
            (_box_gap(p, u.box), u.where) for u in got.board.unread if u.box and u.layer == f"{m.side}.SilkS"
        ]
    return sorted(near), unfilled


def _copper_texts(root: list, layer: str) -> list[lg.Text]:
    found = [lg._text(n, "text", "", str(n[1])) for n in children(root, "gr_text") if lg._layer(n) == layer]
    for fp in children(root, "footprint"):
        found += [
            lg._text(n, "text", _ref(fp), str(n[2]), _place(fp))
            for n in children(fp, "fp_text")
            if lg._layer(n) == layer and not lg._hidden(n)
        ]
    return found


def _drawn(node: list, head: str, layer: str, p: Point, origin, what: str) -> list[tuple[float, str]]:
    return [
        (
            _to_path(p, [lg.to_board(*origin, *q) for q in lg._path(s)], _filled(s) or s[0].endswith("poly"))
            - _width(s) / 2,
            what,
        )
        for s in _shapes(node, head, layer)
    ]


# ---------------------------------------------------------------- the rules


ADD_MARKS = (
    "add Fiducial:Fiducial_1mm_Mask2mm footprints (symbol Mechanical:Fiducial) in the design file, "
    "before the route"
)


def _names(refs: list[str], most: int = 8) -> str:
    more = f" and {len(refs) - most} more" if len(refs) > most else ""
    return ", ".join(refs[:most]) + more


class Judge:
    def __init__(self, got: Read, said: Stated | None, panel: bool, panelled: bool):
        self.got, self.said, self.panel, self.panelled = got, said, panel, panelled
        self.service = said.service if said else None
        self.lim = self.service.limits(panel) if self.service else {}
        self.added = bool(said and said.rails)
        self.fails: list[str] = []
        self.unjudged: list[str] = []
        self.good: list[Mark] = []

    def value(self, name: str):
        return self.lim[name]["value"] if name in self.lim else None

    def cite(self, name: str) -> str:
        limit = self.lim[name]
        doc = self.service.documents[limit["document"]]
        return f'[{self.service.name}: "{limit["says"]}", {doc["url"]}, read {doc["read"]}]'

    def fail(self, rule: str, what: str, limit: str = "", fix: str = "") -> None:
        self.fails.append(f"assembly {rule}: {what}{' ' + self.cite(limit) if limit else ''}: {fix}")

    def run(self) -> Judge:
        self.marks()
        if self.service:
            self.sides()
            if not self.panelled:
                self.count()
                self.edges()
                self.size()
                self.tooling()
            self.local()
        return self

    # -- each mark

    def marks(self) -> None:
        for m in self.got.marks:
            before = len(self.fails)
            self.mark(m)
            if not m.named and len(self.fails) > before:
                del self.fails[before:]  # a lone pad nothing calls a mark: it does not count, and is no fault
            elif len(self.fails) == before:
                self.good.append(m)
        if self.value("same_size"):
            sizes = sorted({round(m.d, 3) for m in self.good})
            if len(sizes) > 1:
                said = ", ".join(f"{m.ref} {_mm(m.d)} mm" for m in self.good)
                self.fail(
                    "mark",
                    f"the marks are of {len(sizes)} sizes: {said}",
                    "same_size",
                    "give each 1 footprint",
                )

    def mark(self, m: Mark) -> None:
        swap = "use Fiducial:Fiducial_1mm_Mask2mm"
        if m.drilled:
            return self.fail("mark", f"{m.where} has a hole in it; a mark is an undrilled pad", "", swap)
        if not m.round:
            return self.fail("mark", f"{m.where} is not 1 round pad of copper", "", swap)
        if m.opening <= 0:
            return self.fail(
                "mark", f"{m.where} is under the solder mask; the camera looks for bare copper", "", swap
            )
        low, high = self.value("diameter_min_mm"), self.value("diameter_max_mm")
        if low and m.d < low - EPS:
            self.fail(
                "mark", f"{m.where} is {_mm(m.d)} mm across, under {_mm(low)} mm", "diameter_min_mm", swap
            )
        if high and m.d > high + EPS:
            self.fail(
                "mark", f"{m.where} is {_mm(m.d)} mm across, over {_mm(high)} mm", "diameter_max_mm", swap
            )
        if self.value("no_paste") and m.paste:
            self.fail(
                "mark", f"{m.where} has solder paste on it", "no_paste", "take the Paste layer off its pad"
            )
        ratio = self.value("opening_ratio") or 1.0
        if m.opening < ratio * m.d - EPS:
            what = f"{m.where}: its mask opening is {_mm(m.opening)} mm across, under {_mm(ratio * m.d)} mm"
            name = "opening_ratio" if "opening_ratio" in self.lim else ""
            self.fail("mark", what, name, f"{swap}, or give its pad a solder mask margin of half its size")
        elif clear := self.value("clear_ratio"):
            near, unfilled = crowd(self.got, m, bool(self.value("clear_of_silk")))
            radius = clear * m.d / 2
            if near and near[0][0] < radius - EPS:
                others = [f"{what} {_mm(max(gap, 0))} mm" for gap, what in near if gap < radius - EPS]
                what = f"{m.where}: from its centre stand {_names(list(dict.fromkeys(others)), 4)}, inside"
                self.fail(
                    "mark",
                    f"{what} the {_mm(radius)} mm it is to be clear for",
                    "clear_ratio",
                    "move the mark or what stands by it, and keep the pour off it (the pad's clearance)",
                )
            elif unfilled:
                self.unjudged.append(
                    f"assembly not judged: {m.where} stands in a pour that holds no copper yet: fill the "
                    "zones (`workcenter design --route`)"
                )
        far = self.value("edge_mm")
        if far and self.got.edge and not self.panelled and not self.added:
            # The distance is from the edge a conveyor's clamp covers: the outline's outermost sides. A
            # rail's inner side, where a panel's slot opens to the outside, is part of the outline and no
            # such edge: the assembler's own 5 mm rail holds a mark 1.15 mm from it.
            x1, y1, x2, y2 = self.got.box
            gap = min(m.x - x1, x2 - m.x, m.y - y1, y2 - m.y) - m.d / 2
            if not (x1 < m.x < x2 and y1 < m.y < y2):
                self.fail("mark", f"{m.where} is outside the board", "", "move it onto the board")
            elif gap < far - EPS:
                self.fail(
                    "mark",
                    f"{m.where}: copper {_mm(gap)} mm from the {self.thing}'s edge, under {_mm(far)} mm",
                    "edge_mm",
                    f"move its centre to {_mm(far + m.d / 2)} mm or more from the edge",
                )

    @property
    def thing(self) -> str:
        return "panel" if self.panel else "board"

    # -- each side

    def smd(self, side: str) -> list[Placed]:
        return [p for p in self.got.parts if p.smd and p.side == side]

    def sides(self) -> None:
        both = [s for s in "FB" if self.smd(s)]
        most = self.value("sides")
        if most and len(both) > most:
            fewer = min(both, key=lambda s: len(self.smd(s)))
            refs = sorted({p.ref for p in self.smd(fewer)})
            self.fail(
                "sides",
                f"parts stand on both sides ({_names(refs)} on the {SIDES[fewer]})",
                "sides",
                "move them to 1 side, or state a service that places both",
            )

    def count(self) -> None:
        asked, corners = self.value("count"), self.value("corners")
        if self.added or not asked:
            return
        for side in "FB":
            parts = self.smd(side)
            if not parts:
                continue
            good = [m for m in self.good if m.side == side]
            drawn = sum(m.side == side and m.named for m in self.got.marks)
            refs = sorted({p.ref for p in parts})
            have = f"the {SIDES[side]} of the {self.thing} holds surface-mount parts ({_names(refs, 4)})"
            added = (
                f', or state {{"rails": "assembler"}} in {FILE} when {self.service.name} is to add them'
                if self.service.adds
                else ""
            )
            fix = (
                "set `fiducials` in panel.json: type 3fid or 4fid, coppersize 1mm, opening 2mm"
                if self.panel
                else ADD_MARKS
            ) + added
            if len(good) < asked:
                more = f", of {drawn} drawn" if drawn > len(good) else ""
                self.fail(
                    "marks",
                    f"{have} and {len(good)} fiducial marks that hold{more}, under {asked}",
                    "count",
                    fix,
                )
            elif corners and self.got.box and (n := self.quarters(good)) < corners:
                self.fail(
                    "marks",
                    f"{have} and its {len(good)} marks stand in {n} of its 4 quarters, under {corners}",
                    "corners",
                    "move them near 3 corners, so that a board put in turned round is seen",
                )

    def quarters(self, marks: list[Mark]) -> int:
        x1, y1, x2, y2 = self.got.box
        return len({(m.x > (x1 + x2) / 2, m.y > (y1 + y2) / 2) for m in marks})

    def local(self) -> None:
        asked = self.value("local")
        if not asked:
            return
        whole = 0 if self.panelled else self.value("count") or 0  # a panel's frame carries the board's own
        for side in "FB":
            marks = [m for m in self.good if m.side == side]
            for part in (p for p in self.smd(side) if quad(p.pads)):
                x1, y1, x2, y2 = part.box
                cx, cy = (x1 + x2) / 2, (y1 + y2) / 2
                out = [m for m in marks if not (x1 <= m.x <= x2 and y1 <= m.y <= y2)]
                spare = len(marks) - asked >= whole
                pair = any(
                    (a.x - cx) * (b.x - cx) < 0 and (a.y - cy) * (b.y - cy) < 0
                    for i, a in enumerate(out)
                    for b in out[i + 1 :]
                )
                if not (pair and spare):
                    self.fail(
                        "local",
                        f"{part.ref} at ({_mm(part.x)}, {_mm(part.y)}) on {side}.Cu has lands on 4 sides, "
                        f"and the side has {len(marks)} marks that hold: {whole} for the "
                        f"board and {asked} on a diagonal of the part are asked",
                        "local",
                        f"{ADD_MARKS}, 2 of them on opposite corners outside {part.ref}",
                    )

    # -- the edge

    def edges(self) -> None:
        parts = self.got.parts
        if not parts:
            return
        if not self.got.edge:
            if any(n in self.lim for n in ("rail_mm", "part_edge_mm", "edge_mm")):
                self.unjudged.append("assembly not judged: the board has no outline on Edge.Cuts")
            return
        room = self.room(parts)
        if self.added:
            over = {s: [r for d, r in v if d < -EPS] for s, v in room.items()}
            blocked = [pair for pair in PAIRS if over[pair[0]] or over[pair[1]]]
            if len(blocked) == len(PAIRS):
                said = "; ".join(f"{_names(sorted(set(v)))} over the {s} edge" for s, v in over.items() if v)
                self.fails.append(
                    f"assembly rails: {self.service.name} adds rails on 2 opposite edges, and no 2 opposite "
                    f"edges are free: {said}: move a part inside the edge, or make a panel with its own "
                    "frame (panel.json, the fabrication skill)"
                )
            return
        rail, railed = self.value("rail_mm"), False
        add = (
            f'state {{"rails": "assembler"}} in {FILE} when {self.service.name} is to add them, '
            if self.service.adds
            else ""
        )
        add += "make a panel with a frame (panel.json: framing railstb), or move the parts"
        if rail:
            short = {}
            for pair in PAIRS:
                near = sorted({r for s in pair for d, r in room[s] if d < rail - EPS})
                bent = [s for s in pair if not self.flat(s)]
                short[pair] = (near, bent)
            railed = any(not near and not bent for near, bent in short.values())
            if not railed:
                pair = min(short, key=lambda k: (len(short[k][1]), len(short[k][0])))
                near, bent = short[pair]
                why = f"the {' and '.join(bent)} edge is not straight" if bent else ""
                if near:
                    why += (", and " if why else "") + f"{_names(near)} stand nearer"
                self.fail(
                    "rails",
                    f"the {self.thing} has no 2 opposite edges with {_mm(rail)} mm free of parts for the "
                    f"conveyor; at best the {pair[0]} and the {pair[1]}: {why}",
                    "rail_mm",
                    add,
                )
        least = self.value("part_edge_mm")
        if least and not railed:
            near = []
            for p in parts:
                gap = self.gap(p, least)
                if gap < least - EPS:
                    near.append((gap, p.ref))
            if near:
                said = ", ".join(
                    f"{r} {'over the edge' if g <= 0 else _mm(g) + ' mm'}" for g, r in sorted(near)[:8]
                )
                more = f" and {len(near) - 8} more" if len(near) > 8 else ""
                self.fail(
                    "edge",
                    f"{len(near)} parts' bodies stand under {_mm(least)} mm from the {self.thing}'s edge: "
                    f"{said}{more}",
                    "part_edge_mm",
                    add,
                )

    def room(self, parts: list[Placed]) -> dict[str, list[tuple[float, str]]]:
        """From each edge of the outline's box, the room to each part's body, under 0 over the edge."""
        x1, y1, x2, y2 = self.got.box
        found: dict[str, list] = {"left": [], "right": [], "top": [], "bottom": []}
        for p in parts:
            b = p.box
            for side, d in (
                ("left", b[0] - x1),
                ("right", x2 - b[2]),
                ("top", b[1] - y1),
                ("bottom", y2 - b[3]),
            ):
                found[side].append((d, p.ref))
        return found

    def flat(self, side: str) -> bool:
        """The outline runs along that side of its box for some length: a round board gives no rail."""
        x1, y1, x2, y2 = self.got.box
        axis, at = {"left": (0, x1), "right": (0, x2), "top": (1, y1), "bottom": (1, y2)}[side]
        return any(
            abs(a[axis] - at) < EPS and abs(b[axis] - at) < EPS and math.dist(a, b) > EPS
            for a, b in self.got.straight
        )

    def gap(self, p: Placed, enough: float) -> float:
        """From a part's body to the outline, 0 when it crosses it or stands outside."""
        x1, y1, x2, y2 = p.box
        body = [*p.body, p.body[0]]
        best = math.inf
        for a, b in self.got.edge:
            if (
                min(a[0], b[0]) > x2 + enough
                or max(a[0], b[0]) < x1 - enough
                or min(a[1], b[1]) > y2 + enough
                or max(a[1], b[1]) < y1 - enough
            ):
                continue
            best = min(best, lg._to_segment(a, body[0], body[1]), lg._to_segment(b, body[0], body[1]))
            for u, v in zip(body, body[1:], strict=False):
                if _cross(a, b, u, v):
                    return 0.0
                best = min(
                    best,
                    lg._to_segment(u, a, b),
                    lg._to_segment(a, u, v),
                    lg._to_segment(b, u, v),
                )
        gx1, gy1, gx2, gy2 = self.got.box
        if x1 < gx1 - EPS or y1 < gy1 - EPS or x2 > gx2 + EPS or y2 > gy2 + EPS:
            return 0.0
        return best

    def size(self) -> None:
        if not self.got.box or not self.got.parts:
            return
        x1, y1, x2, y2 = self.got.box
        size = sorted((x2 - x1, y2 - y1))
        said = f"the {self.thing} is {_mm(x2 - x1)} x {_mm(y2 - y1)} mm"
        low, high = self.value("size_min_mm"), self.value("size_max_mm")
        if low and not self.added and any(s < v - EPS for s, v in zip(size, sorted(low), strict=True)):
            more = f', or state {{"rails": "assembler"}} in {FILE}' if self.service.adds else ""
            self.fail(
                "size",
                f"{said}, under {_mm(low[0])} x {_mm(low[1])} mm",
                "size_min_mm",
                f"make a panel of more boards (panel.json){more}",
            )
        if high and any(s > v + EPS for s, v in zip(size, sorted(high), strict=True)):
            self.fail(
                "size",
                f"{said}, over {_mm(high[0])} x {_mm(high[1])} mm",
                "size_max_mm",
                "make it smaller, or ask the assembler",
            )

    def tooling(self) -> None:
        asked = self.value("tooling_holes")
        if not asked or self.added or not self.got.parts:
            return
        least = self.value("tooling_hole_mm") or 0.0
        have = [h for h in self.got.holes if h[2] >= least - EPS]
        if len(have) < asked:
            self.fail(
                "tooling",
                f"the {self.thing} has {len(have)} round holes with no plating of {_mm(least)} mm or more, "
                f"under {asked}",
                "tooling_holes",
                "set `tooling` in panel.json (type 4hole, size 2mm)"
                if self.panel
                else "add a hole with no plating (MountingHole:MountingHole_2.2mm_M2)",
            )


PAIRS = (("left", "right"), ("top", "bottom"))


def _cross(a: Point, b: Point, u: Point, v: Point) -> bool:
    def turn(o, p, q):
        return (p[0] - o[0]) * (q[1] - o[1]) - (p[1] - o[1]) * (q[0] - o[0])

    return turn(a, b, u) * turn(a, b, v) < 0 and turn(u, v, a) * turn(u, v, b) < 0


def quad(pads: list[tuple[float, float]]) -> bool:
    """Lands on 4 sides: 2 or more on each side of the lands' box, a corner's own land not counted, so a
    crystal's 4 corner lands are no quad package and a QFN's or a ball grid's are."""
    if len(pads) < 8:
        return False
    x1, y1, x2, y2 = lg._bounds(pads)
    rows = [[], [], [], []]
    for x, y in pads:
        on = [abs(x - x1) < 0.01, abs(x - x2) < 0.01, abs(y - y1) < 0.01, abs(y - y2) < 0.01]
        if sum(on) == 1:
            rows[on.index(True)].append((x, y))
    return all(len(r) >= 2 for r in rows)


# ---------------------------------------------------------------- the gates' parts


def _result(judge: Judge, label: str, strict: bool) -> dict:
    fails, unjudged = judge.fails, judge.unjudged
    count = f"{len(judge.good)} marks, {len(fails)} fail, {len(unjudged)} not judged"
    return {
        "red": bool(fails) or (strict and bool(unjudged)),
        "summary": f"assembly ({label}): {count}" if fails or unjudged else "",
        "counts": f"assembly ({label}): {count}",
        "failures": fails + (unjudged if strict else []),
        "warnings": [] if strict else unjudged,
    }


def _fault(exc: Exception) -> dict:
    line = f"assembly stated: {exc}"
    return {"red": True, "summary": "assembly: not run", "failures": [line], "warnings": []}


def gate(project, out, strict: bool, cli=None) -> dict:
    """The DRC gate's part: the board held to the assembler mechanical.json names. The summary is empty
    for a board with no surface-mount part and nothing stated; `counts` holds it always."""
    folder, pcb = project.dir, project.pcb
    try:
        said = stated(folder)
        got = read(mechfile.board(pcb))
        panelled = (folder / "panel.json").is_file()
        judge = Judge(got, said, panel=False, panelled=panelled).run()
    except (ValueError, OSError) as exc:
        return _fault(exc)
    smd = sorted({p.ref for p in got.parts if p.smd})
    if said is None and smd:
        sides = " and ".join(SIDES[s] for s in "FB" if judge.smd(s))
        judge.unjudged.append(
            f"assembly not judged: the {sides} holds {len(smd)} surface-mount parts ({_names(smd, 4)}) and "
            f"nothing says who places them: state it in {FILE}, beside the board: "
            f'{{"assembler": "<name>"}} with 1 of {", ".join(sorted(services()))}, or '
            f'{{"assembler": "{BY_HAND}", "why": "..."}}'
        )
    if said is None:
        label = "no assembler stated" if smd else "no surface-mount part"
    elif said.service is None:
        label = f"by hand: {said.why}"
    else:
        label = said.service.key + (", its rails" if said.rails else "")
        label += ", the panel's marks in EXPORT" if panelled else ""
    return _result(judge, label, strict)


def panel_gate(folder: Path, panel: Path) -> list[str]:
    """The EXPORT gate's part: the panel made from panel.json, held to the stated assembler's panel. 1 line
    per failure, and per thing not judged: a panel nothing judged is not handed out as passed."""
    try:
        said = stated(folder)
        if said is None or said.service is None:
            return []  # DRC has said that nothing is stated, or that no machine places a part
        judge = Judge(read(lg.read_file(panel)), said, panel=True, panelled=False).run()
    except (ValueError, OSError) as exc:
        return _fault(exc)["failures"]
    return [f"{panel.name}: {line}" for line in judge.fails + judge.unjudged]
