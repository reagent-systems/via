#!/usr/bin/env python3
"""polarity — every part that can be soldered the wrong way round shows which way it goes.

A part can be turned when, turned by 90, 180 or 270 degrees, each of its leads still lands on a pad (a
quarter turn only for a square body). Where a turned part would join its leads to other nets, the board
must show the person or the machine that places it which way is right. `judge` reads that from the files a
project already has, the .kicad_pcb and the .kicad_sch, and gives 1 line per failure:

    missing    no mark on the silkscreen and none on the Fab layer (the assembly drawing)
    hidden     its only silkscreen mark is under the part, under another part, on a pad's opening, on a
               hole, off the board or under another text, and the Fab layer has none
    wrong pin  the mark stands at another pad than the cathode, the + pad or pin 1
    zero       in the placement file, the footprint's own zero has pin 1 on the right: neither level the
               assemblers state
    levels     footprints of both levels on 1 board: 1 placement file cannot follow both

What a mark is: what the drawing has that the drawing turned round does not cover. So a chevron, a dot, the
closed end of a diode's outline, a + sign, a bare corner between 3 marked ones, and the figure 1 or the
letters K and A as text are all marks, whatever library drew them; the designator is none.

Which pad it must stand at: the one the schematic's symbol names K (a diode), the + pad (a polarised
capacitor, a battery), else pad 1 (or A1). A polarised part whose files name no such pad is printed as not
judged, and fails with --strict.

The documents are in rules/polarity-marks.json. Standard library only.
"""

from __future__ import annotations

import argparse
import csv
import json
import math
import re
import sys
from dataclasses import dataclass, field
from pathlib import Path

import kicadgen
import legend
import mechfile
from kicadgen import atoms, child, children

ROOT = Path(__file__).resolve().parent.parent
PACK = ROOT / "rules" / "polarity-marks.json"
CITES = {
    "klc-f5.1": "Polarity marking / Pin-1 designator: on the silkscreen, visible after assembly",
    "klc-f5.2": "item 2: polarisation or pin 1 is drawn on the Fab layer",
    "klc-f4.2": "pin 1 top left; 2-terminal and in-line parts pin 1 left",
    "bittele-dfa": "section 3.1.1, pages 15-16: preferred markings; section 3.1.3, page 17: zero orientation",
}
STEP_MM = 0.05  # a drawn line is followed by points this far apart, under half the thinnest line's stroke
TURNS = (90, 180, 270)
REACH_MM = legend.read_pack()["designator_reach_mm"]  # how far a text or a mark stands from what it names
QUIET = {"", "passive", "unspecified", "free", "no_connect", "-"}  # pin types that say nothing of direction
CATHODE = {"K", "CATHODE", "KATHODE"}
ANODE = {"A", "ANODE"}
PLUS = {"+", "POS", "PLUS", "VBAT", "BAT+", "+VE"}
MINUS = {"-", "NEG", "MINUS", "BAT-", "-VE"}
CONTROL = {"G", "D", "S", "B", "C", "E", "GATE", "DRAIN", "SOURCE", "BASE", "COLLECTOR", "EMITTER"}
FIRST = ("1", "A1", "1A")  # the pads a part's first pin is numbered
POINTERS = set("•●○▶◀▲▼*.<>^v")  # a text of 1 of these points; it names no pad
UNPOLAR_RE = re.compile(r"\b(?:un|non|not|bi)[- ]?polar\w*", re.I)
POLAR_RE = re.compile(r"polari[sz]ed|tantal|electrolytic|\balu(?:minium|minum)?[- ]?(?:elko|cap)", re.I)
# A footprint of a kind of part that works 1 way round, and of 1 that works either way, by the names of
# KiCad's own libraries.
ONE_WAY_FP = re.compile(
    r"^(Package|RF|Sensor|Converter|Display|Battery|Buzzer|Relay|Transformer|Opto|Oscill)", re.I
)
ANY_WAY_FP = re.compile(r"^(Resistor|Capacitor|Inductor|Fuse|Crystal|Ferrite|Varistor|Button|Jumper)", re.I)

Point = tuple[float, float]


# ---------------------------------------------------------------- what the schematic says


@dataclass
class Symbol:
    lib_id: str = ""
    pins: dict[str, tuple[str, str]] = field(default_factory=dict)  # pad number -> (name, type)
    words: str = ""  # its value and description


def _lib_pins(node: list, out: dict) -> None:
    for c in node[1:]:
        if not isinstance(c, list) or not c:
            continue
        if c[0] == "pin" and child(c, "number") is not None:
            name = child(c, "name")
            said = str(name[1]) if name is not None and len(name) > 1 else ""
            out[str(child(c, "number")[1])] = ("" if said == "~" else said, str(c[1]))
        elif c[0] == "symbol":
            _lib_pins(c, out)


def _prop(node: list, key: str) -> str:
    return next((str(p[2]) for p in children(node, "property") if len(p) > 2 and str(p[1]) == key), "")


def symbols(sch: Path | None) -> dict[str, Symbol]:
    """Each part of a schematic by its designator, its sub-sheets' too: its symbol's name and pins."""
    out: dict[str, Symbol] = {}
    todo, seen = [sch] if sch else [], set()
    while todo:
        path = todo.pop()
        if path in seen or not path.is_file():
            continue
        seen.add(path)
        root = kicadgen.parse(path.read_text(encoding="utf-8"))
        libs: dict[str, tuple[dict, str]] = {}
        nodes = {str(s[1]): s for s in children(child(root, "lib_symbols") or ["lib_symbols"], "symbol")}
        for name, node in nodes.items():
            pins: dict[str, tuple[str, str]] = {}
            parent = child(node, "extends")
            if parent is not None:
                lib = name.partition(":")[0]
                base = nodes.get(f"{lib}:{parent[1]}") or nodes.get(str(parent[1]))
                if base is not None:
                    _lib_pins(base, pins)
            _lib_pins(node, pins)
            libs[name] = (pins, _prop(node, "Description"))
        for inst in children(root, "symbol"):
            lib_id = str(atoms(child(inst, "lib_id") or ["lib_id", ""])[0])
            named = child(inst, "lib_name")
            pins, about = libs.get(str(atoms(named)[0]) if named else lib_id, ({}, ""))
            refs = {_prop(inst, "Reference")}
            for project in children(child(inst, "instances") or ["instances"], "project"):
                for at in children(project, "path"):
                    refs |= {str(atoms(r)[0]) for r in children(at, "reference")}
            words = " ".join((_prop(inst, "Value"), _prop(inst, "Description"), about))
            for ref in refs - {""}:
                if not ref.startswith("#"):
                    held = out.setdefault(ref, Symbol(lib_id, {}, words))
                    held.pins.update(pins)
        for sheet in children(root, "sheet"):
            name = _prop(sheet, "Sheetfile") or _prop(sheet, "Sheet file")
            if name:
                todo.append(path.parent / name)
    return out


def part_words(folder: Path) -> dict[tuple[str, str], str]:
    """Each row of the project's parts files as 1 text, by the value and the footprint it is for; {} with
    no such file. The files are those every check reads (ratings.parts_files); the first that names a
    part holds."""
    import ratings

    said: dict[tuple[str, str], str] = {}
    for path in reversed(ratings.parts_files(folder)):
        if not path.is_file():
            continue
        with path.open(encoding="utf-8", newline="") as fh:
            said |= {
                (row.get("Value") or "", row.get("Footprint") or ""): " ".join(
                    str(v) for v in row.values() if v
                )
                for row in csv.DictReader(fh)
            }
    return said


# ---------------------------------------------------------------- what the board says


@dataclass
class Pad:
    number: str
    x: float  # in the footprint's own frame
    y: float
    w: float
    h: float
    angle: float  # in the footprint's own frame
    net: str
    kind: str  # smd | hole
    mask: float | None = None  # how far its opening in the solder mask reaches past it; None: no opening

    def holds(self, x: float, y: float, past: float = 0.0) -> bool:
        lx, ly = self._own(x, y)
        return abs(lx) <= self.w / 2 + past + 1e-6 and abs(ly) <= self.h / 2 + past + 1e-6

    def _own(self, x: float, y: float) -> Point:
        """A point of the footprint in the pad's own frame."""
        return legend.to_local(self.x, self.y, self.angle, x, y)

    def gap(self, x: float, y: float) -> float:
        lx, ly = self._own(x, y)
        return math.hypot(max(0.0, abs(lx) - self.w / 2), max(0.0, abs(ly) - self.h / 2))


@dataclass
class Label:
    text: str
    x: float
    y: float
    box: legend.Box | None  # on the board


@dataclass
class Part:
    ref: str
    name: str  # library:footprint
    value: str
    side: str
    at: tuple[float, float, float]
    attrs: set[str]
    pads: list[Pad]
    silk: list[tuple[float, float, float]]  # points of its drawn lines, own frame, with the stroke
    fab: list[tuple[float, float, float]]
    solid: list[list[Point]]  # each filled shape of the silkscreen (a chevron, a dot), own frame
    plus: list[Point]  # the middle of each + drawn as 2 crossing lines on the silkscreen, own frame
    body: list[Point]  # the hull of its Fab drawing, own frame
    labels: list[Label]
    types: dict[str, tuple[str, str]]  # the pads' own (pinfunction, pintype)

    @property
    def through_hole(self) -> bool:
        return any(p.kind == "hole" and p.number for p in self.pads)

    def board(self, x: float, y: float) -> Point:
        return legend.to_board(*self.at, x, y)

    def local(self, x: float, y: float) -> Point:
        return legend.to_local(*self.at, x, y)


def _stroke(shape: list) -> float:
    width = child(shape, "width") or child(child(shape, "stroke") or ["stroke"], "width")
    return legend._f(width)


def _filled(shape: list) -> bool:
    f = child(shape, "fill")
    return f is not None and str(atoms(f)[0] if atoms(f) else "yes") not in ("no", "none")


def _ink(shape: list) -> list[tuple[float, float, float]]:
    """Points along a drawn shape's lines, STEP_MM apart at most, each with the line's stroke. A shape with
    no stroke that is filled has its edge; 1 with neither prints nothing."""
    stroke = _stroke(shape)
    if stroke <= 0 and not _filled(shape):
        return []
    path = legend._path(shape)
    if len(path) > 5:  # an arc's chords are 1 um off it: far more points than the check needs
        thin = [path[0]]
        for p in path[1:-1]:
            if math.dist(p, thin[-1]) >= STEP_MM / 2:
                thin.append(p)
        path = thin + path[-1:]
    out = []
    for (x1, y1), (x2, y2) in zip(path, path[1:], strict=False):
        n = max(1, math.ceil(math.hypot(x2 - x1, y2 - y1) / STEP_MM))
        out += [(x1 + (x2 - x1) * i / n, y1 + (y2 - y1) * i / n, stroke) for i in range(n)]
    if path:
        out.append((*path[-1], stroke))
    return out


def read_parts(root: list) -> list[Part]:
    found = []
    setup = child(root, "setup")
    margin = legend._f(child(setup, "pad_to_mask_clearance")) if setup else 0.0
    for node in children(root, "footprint"):
        ref = _prop(node, "Reference")
        at = legend._numbers(node, "at", f"footprint {ref or node[1]}")
        rot = at[2] if len(at) > 2 else 0.0
        side = "B" if legend._layer(node).startswith("B.") else "F"
        pads, types = [], {}
        for p in children(node, "pad"):
            pat = legend._numbers(p, "at", f"{ref} pad {p[1]}")
            layers = [str(a) for a in atoms(child(p, "layers") or ["layers"])]
            kind = "smd" if str(p[2]) in ("smd", "connect") else "hole"
            if kind == "smd" and not any(ly in (f"{side}.Cu", "*.Cu") for ly in layers):
                continue  # paste alone, or copper of the other side: no lead lands on it
            w, h = legend._xy(child(p, "size")) if child(p, "size") else (0.0, 0.0)
            net = child(p, "net")
            number = str(p[1])
            angle = (pat[2] if len(pat) > 2 else 0.0) - rot  # KiCad writes a pad's angle on the board
            pads.append(Pad(number, pat[0], pat[1], w, h, angle, str(net[-1]) if net else "", kind))
            if any(ly in (f"{side}.Mask", "*.Mask") for ly in layers):
                pads[-1].mask = legend._f(child(p, "solder_mask_margin"), 0, margin)
            says = [str(atoms(child(p, k) or [k, ""])[0]) for k in ("pinfunction", "pintype")]
            if number and (number not in types or any(says)):
                types[number] = (says[0], says[1])
        silk, fab, body, solid = [], [], [], []
        for shape in node[1:]:
            if not isinstance(shape, list) or not str(shape[0]).startswith("fp_"):
                continue
            if str(shape[0]).startswith("fp_text"):
                continue
            layer = legend._layer(shape)
            if layer == f"{side}.SilkS":
                silk += _ink(shape)
                if _filled(shape):
                    solid.append(legend._path(shape))
            elif layer == f"{side}.Fab":
                fab += _ink(shape)
                body += legend._path(shape)
        labels = []
        for item in children(node, "fp_text"):
            if legend._layer(item) == f"{side}.SilkS" and not legend._hidden(item):
                t = legend._text(item, "text", ref, str(item[2]), (at[0], at[1], rot))
                if t.text != "${REFERENCE}" and str(item[1]) == "user":
                    labels.append(
                        Label(t.text.strip(), (t.box[0] + t.box[2]) / 2, (t.box[1] + t.box[3]) / 2, t.box)
                    )
        attr = child(node, "attr")
        found.append(
            Part(ref, str(node[1]), _prop(node, "Value"), side, (at[0], at[1], rot),
                 {str(a) for a in atoms(attr)} if attr else set(),
                 pads, silk, fab, solid, _pluses(node, f"{side}.SilkS"),
                 legend._hull(body), labels, types)
        )  # fmt: skip
    return found


def _pluses(node: list, layer: str) -> list[Point]:
    """Each + of 2 lines of 1 length that cross square at their middles: the sign of the positive end, which
    no other line of the drawing outweighs (a can's minus half is hatched)."""
    lines = []
    for shape in children(node, "fp_line"):
        path = legend._path(shape) if legend._layer(shape) == layer else []
        if len(path) == 2 and math.dist(*path) > 0:
            lines.append(
                (path, ((path[0][0] + path[1][0]) / 2, (path[0][1] + path[1][1]) / 2), _stroke(shape))
            )
    out = []
    for i, (a, mid, stroke) in enumerate(lines):
        for b, other, _ in lines[i + 1 :]:
            if math.dist(mid, other) > stroke or abs(math.dist(*a) - math.dist(*b)) > stroke:
                continue
            ax, ay, bx, by = a[1][0] - a[0][0], a[1][1] - a[0][1], b[1][0] - b[0][0], b[1][1] - b[0][1]
            if abs(ax * bx + ay * by) < 0.01 * math.dist(*a) * math.dist(*b):
                out.append(mid)
    return out


class Near:
    """Whether a point has another of a set within `reach`."""

    def __init__(self, points: list, reach: float) -> None:
        self.reach = max(reach, 1e-3)
        self.cells: dict[tuple[int, int], list] = {}
        for p in points:
            self.cells.setdefault(self._cell(p[0], p[1]), []).append(p)

    def _cell(self, x: float, y: float) -> tuple[int, int]:
        return (math.floor(x / self.reach), math.floor(y / self.reach))

    def __call__(self, x: float, y: float) -> bool:
        i, j = self._cell(x, y)
        for a in (i - 1, i, i + 1):
            for b in (j - 1, j, j + 1):
                for p in self.cells.get((a, b), ()):
                    if math.hypot(p[0] - x, p[1] - y) <= self.reach:
                        return True
        return False


# ---------------------------------------------------------------- which way round


def turn(x: float, y: float, about: Point, degrees: int) -> Point:
    dx, dy = x - about[0], y - about[1]
    c, s = {90: (0, 1), 180: (-1, 0), 270: (0, -1)}[degrees]
    return (about[0] + dx * c - dy * s, about[1] + dx * s + dy * c)


def middle(part: Part) -> Point:
    """The middle of the pads' copper, the point a part turns about when it is put in the wrong way round."""
    x1, y1, x2, y2 = _extent(part.pads)
    return ((x1 + x2) / 2, (y1 + y2) / 2)


def _extent(pads: list[Pad]) -> legend.Box:
    boxes = [legend._pad_box(p.x, p.y, p.w, p.h, p.angle) for p in pads]
    return (
        min(b[0] for b in boxes),
        min(b[1] for b in boxes),
        max(b[2] for b in boxes),
        max(b[3] for b in boxes),
    )


def square(part: Part) -> bool:
    """A body as wide as it is high, to the 0.05 mm a drawing is rounded to: only it goes in a quarter turn
    round. A part with no Fab drawing is taken by its pads."""
    pts = part.body or [
        c for p in part.pads for c in ((p.x - p.w / 2, p.y - p.h / 2), (p.x + p.w / 2, p.y + p.h / 2))
    ]
    xs, ys = [p[0] for p in pts], [p[1] for p in pts]
    return abs((max(xs) - min(xs)) - (max(ys) - min(ys))) <= 0.05


def turns(part: Part) -> dict[int, dict[int, Pad]]:
    """Each turn a part can be soldered at, every lead on a pad, with the pad each pad's lead lands on; a
    turn that joins each lead to its own net is left out."""
    if len({p.number for p in part.pads if p.number}) < 2:
        return {}
    about, out = middle(part), {}
    cell = max(max(p.w, p.h) for p in part.pads) / 2 + 1e-3
    grid: dict[tuple[int, int], list[Pad]] = {}
    for p in part.pads:
        r = math.hypot(p.w, p.h) / 2
        for i in range(math.floor((p.x - r) / cell), math.floor((p.x + r) / cell) + 1):
            for j in range(math.floor((p.y - r) / cell), math.floor((p.y + r) / cell) + 1):
                grid.setdefault((i, j), []).append(p)
    for degrees in TURNS:
        if degrees != 180 and not square(part):
            continue
        lands: dict[int, Pad] = {}
        for n, p in enumerate(part.pads):
            x, y = turn(p.x, p.y, about, degrees)
            over = [
                q for q in grid.get((math.floor(x / cell), math.floor(y / cell)), ())
                if q.kind == p.kind and bool(q.number) == bool(p.number) and q.holds(x, y)
            ]  # fmt: skip
            if not over:
                break
            lands[n] = min(over, key=lambda q: math.hypot(q.x - x, q.y - y))
        else:
            if any(
                q.number != part.pads[n].number and not (q.net and q.net == part.pads[n].net)
                for n, q in lands.items()
            ):
                out[degrees] = lands
    return out


@dataclass
class Kind:
    what: str  # diode | polarised | part | any | unknown
    pad: str = ""  # the pad the mark stands at
    pad_name: str = ""


def prefix(ref: str) -> str:
    m = re.match(r"[A-Za-z]+", ref)
    return m.group(0).upper() if m else ""


def kind_of(part: Part, symbol: Symbol | None, words: str, pack: dict) -> Kind:
    """What a part is, from what its files say of it: the pins' names and types, the symbol and footprint's
    names, its row in parts.csv, and its designator last, so that a new designator hides nothing."""
    pins = dict(part.types)
    if symbol:
        for number, said in symbol.pins.items():
            own = pins.get(number, ("", ""))
            pins[number] = (said[0] or own[0], said[1] or own[1])
    numbers = {p.number for p in part.pads if p.number}
    names = {n: pins.get(n, ("", ""))[0].strip().upper() for n in numbers}
    kinds = {pins.get(n, ("", ""))[1] for n in numbers}
    first = min(numbers, key=lambda n: (n not in FIRST, _order(n)))
    of = {k: [n for n, name in names.items() if name in s]
          for k, s in (("K", CATHODE), ("A", ANODE), ("+", PLUS), ("-", MINUS))}  # fmt: skip
    if of["K"] and of["A"] and len(numbers) == 2:
        return Kind("diode", of["K"][0], "cathode")
    if of["+"] and of["-"] and len(numbers) == 2:
        return Kind("polarised", of["+"][0], "+")
    lib, _, fp = part.name.rpartition(":")
    ref = prefix(part.ref)
    text = UNPOLAR_RE.sub(
        "", f"{symbol.lib_id if symbol else ''} {symbol.words if symbol else ''} {words}".replace("_", " ")
    )
    capacitor = ref == "C" or lib.lower().startswith("capacitor") or bool(re.match(r"(CP|C)_", fp))
    if len(numbers) == 2 and capacitor and (re.match(r"CP_", fp) or POLAR_RE.search(text)):
        return Kind("polarised", first, "+")
    one_way_ends = {"A1", "A2"}
    if len(numbers) == 2 and set(names.values()) == one_way_ends:
        return Kind("any")  # KiCad's names for the 2 ends of a clamp or a diac that works both ways
    if kinds - QUIET or len(set(names.values()) & CONTROL) >= 3 or (of["+"] and of["-"]):
        return Kind("part", first, "pin 1")
    sym_lib = symbol.lib_id.partition(":")[0].lower() if symbol else ""
    if lib.lower().startswith("connector") or sym_lib.startswith("connector"):
        return Kind("part", first, "pin 1")
    if any("COMMON" in n for n in names.values()):
        return Kind("part", first, "pin 1")
    diode = ref in ("D", "Z", "LED") or re.match(r"(diode|led)_", lib, re.I) or re.match(r"(D|LED)_", fp)
    if diode and len(numbers) == 2:
        return Kind("diode", "", "cathode")
    if ref in pack["one_way_round"] or ONE_WAY_FP.match(lib):
        return Kind("part", first, "pin 1")
    if ref in pack["any_way_round"] or ANY_WAY_FP.match(lib):
        return Kind("any")
    return Kind("unknown", first, "pin 1")


def _order(number: str) -> tuple:
    return tuple((0, int(s)) if s.isdigit() else (1, s) for s in re.findall(r"\d+|\D+", number))


# ---------------------------------------------------------------- the mark


@dataclass
class Seen:
    held: bool  # every turn has a mark, at the right pad or at no pad's side
    wrong: str = ""  # the pad the mark stands at, when it is another


def _marks(ink: list, near: Near, hull: list[Point], about: Point, degrees: int, reach: float) -> list[Point]:
    """Where the drawing tells this turn from the right way round: the points the turned drawing does not
    cover. 2 of them mean the place they are turned from, which is bare: ink whose mirror images on both axes
    are drawn (3 corners of 4 are marked), and, where both ends of the part have such points, the full corner
    opposite a cut one (its turned place is outside the drawing's hull)."""
    left = []
    for x, y, _ in ink:
        back = turn(x, y, about, 360 - degrees)
        if not near(*back):
            left.append(((x, y), back))
    if not left:
        return []
    corner = {
        n for n, ((x, y), _) in enumerate(left)
        if near(2 * about[0] - x, y) and near(x, 2 * about[1] - y)
    }  # fmt: skip
    cut = {n for n, (_, back) in enumerate(left) if not _within(back, hull, reach)}
    inner = [p for n, (p, _) in enumerate(left) if n not in cut and n not in corner]
    some = sorted(cut)[:: len(cut) // 100 + 1]  # a hundred points tell the ends as well as all of them
    both_ends = any(
        math.dist(p, left[n][1]) < math.dist(p, left[n][0])
        for n in some
        for p in inner[:: len(inner) // 100 + 1]
    )
    return [back if n in corner or (n in cut and both_ends) else p for n, (p, back) in enumerate(left)]


def look(
    part: Part,
    ink: list,
    pad: str,
    lands: dict[int, dict[int, Pad]],
    least: float,
    solid: list | None = None,
    plus: list | None = None,
    few: bool = False,
) -> Seen:
    """Whether a drawing tells each turn from the right way round, and at which pad its mark stands. `solid`:
    the middles of its filled shapes. On a diode or a polarised part of 2 pads (`few`) the mark stands at the
    end all of it is nearer, a + sign before any other. On every other part a filled shape says the pad; lines
    say another pad only when all of them are by it, since a keyed housing is drawn wherever its key is."""
    if not ink:
        return Seen(False)
    about = middle(part)
    reach = max(max(p[2] for p in ink), STEP_MM)
    near = Near(ink, reach)
    hull = legend._hull([(x, y) for x, y, _ in ink])
    own = [p for p in part.pads if p.number == pad]

    def away(p: Point, there: list[Pad]) -> float:
        """How much nearer `p` is to the wrong place of the pad than to its own."""
        right = min(math.dist(p, (q.x, q.y)) for q in own)
        return right - min(math.dist(p, (q.x, q.y)) for q in there)

    for degrees, landed in lands.items():
        mark = _marks(ink, near, hull, about, degrees, reach)
        if not mark:
            return Seen(False)
        xs, ys = [p[0] for p in mark], [p[1] for p in mark]
        if max(max(xs) - min(xs), max(ys) - min(ys)) + max(p[2] for p in ink) < least - 1e-6:
            return Seen(False)
        if not own:
            continue
        there = [landed[n] for n, p in enumerate(part.pads) if p.number == pad]
        c = (sum(xs) / len(xs), sum(ys) / len(ys))
        dots = [
            d for d in solid or []
            if not _twin(d, solid, about, degrees)
            and min(q.gap(*d) for q in part.pads if q.number) <= REACH_MM
        ]  # fmt: skip
        if few and plus:
            c = plus[0]
            wrong = away(c, there) > 0
        elif dots and not few:
            c = min(dots, key=lambda d: min(math.dist(d, (q.x, q.y)) for q in part.pads if q.number))
            wrong = away(c, there) > reach
        else:
            by = [away(p, there) for p in mark]
            wrong = max(by) > reach and min(by) >= -reach
            if not few:
                wrong = wrong and all(min(q.gap(*p) for q in there) <= REACH_MM for p in mark)
        if wrong:
            at = min((q for q in part.pads if q.number and q.number != pad), key=lambda q: q.gap(*c))
            return Seen(False, at.number)
    return Seen(True)


def _twin(d: Point, solid: list[Point], about: Point, degrees: int) -> bool:
    """A filled shape with its like where the turned part has it: it tells nothing."""
    back = turn(*d, about, 360 - degrees)
    return any(math.dist(back, e) <= STEP_MM for e in solid)


def said_by(part: Part, labels: list[Label], kind: Kind) -> tuple[bool, str]:
    """(a text by a pad names that pad, a line for a text that names a pad and stands at another)."""
    right = False
    numbers = {p.number for p in part.pads if p.number}
    for t in labels:
        x, y = part.local(t.x, t.y)
        near = sorted((p for p in part.pads if p.number), key=lambda p: p.gap(x, y))
        other = next((p for p in near if p.number != near[0].number), None)
        if other is None or other.gap(x, y) - near[0].gap(x, y) < 1e-6:
            continue
        at, word = near[0].number, t.text.upper()
        meant = ""
        if word in numbers:
            meant = word if word == kind.pad or at == word else ""
            if word == "1" and kind.what == "part":
                meant = word
        if kind.what == "diode" and kind.pad and word in CATHODE | ANODE:
            meant = kind.pad if word in CATHODE else next(n for n in numbers if n != kind.pad)
        if kind.what == "polarised" and word in ("+", "-"):
            meant = kind.pad if word == "+" else next(n for n in numbers if n != kind.pad)
        if not meant:
            continue
        if meant != at:
            return False, f'the text "{t.text}" stands at pad {at}, not at pad {meant}'
        right = True
    return right, ""


# ---------------------------------------------------------------- the judgement


@dataclass
class Finding:
    ref: str
    rule: str
    status: str  # fail | not judged
    line: str


@dataclass
class Verdict:
    findings: list[Finding] = field(default_factory=list)
    held: int = 0
    drawing: list[str] = field(default_factory=list)  # marked on the assembly drawing alone
    one_way: int = 0


def read_pack(path: Path = PACK) -> dict:
    data = json.loads(path.read_text(encoding="utf-8"))
    out = {k: v["value"] for k, v in data.items() if isinstance(v, dict) and "value" in v}
    out["documents"] = data["documents"]
    return out


def source(pack: dict, doc_id: str) -> str:
    d = pack["documents"][doc_id]
    return f"{d['number']}, read {d['read']}: rules/polarity-marks.json"


def _mm(v: float) -> str:
    return f"{v:.2f}".rstrip("0").rstrip(".")


def _inside(p: Point, poly: list[Point], deep: float) -> bool:
    """A point more than `deep` inside a convex polygon."""
    n = len(poly)
    if n < 3:
        return False
    sides = []
    for (x1, y1), (x2, y2) in zip(poly, poly[1:] + poly[:1], strict=True):
        length = math.hypot(x2 - x1, y2 - y1)
        sides.append(((x2 - x1) * (p[1] - y1) - (y2 - y1) * (p[0] - x1)) / length if length else 0.0)
    return all(s > deep for s in sides) or all(s < -deep for s in sides)


def _within(p: Point, poly: list[Point], reach: float) -> bool:
    """A point inside a convex polygon, or no more than `reach` outside it."""
    return len(poly) < 3 or _inside(p, poly, -reach)


def _body(part: Part) -> list[Point]:
    """The body in the part's own frame: its Fab drawing's hull, or its pads' where it has none."""
    if len(part.body) >= 3:
        return part.body
    return legend._hull(
        [(p.x + sx * p.w / 2, p.y + sy * p.h / 2) for p in part.pads for sx in (-1, 1) for sy in (-1, 1)]
    )


class Cover:
    """What stands over the silkscreen of 1 side once the board is built."""

    def __init__(self, parts: list[Part], board: legend.Board, side: str) -> None:
        self.board, self.side = board, side
        self.bodies = []
        for p in parts:
            poly = [p.board(*q) for q in _body(p)] if p.side == side and p.pads else []
            if len(poly) >= 3 and "dnp" not in p.attrs:
                self.bodies.append((p.ref, legend._bounds(poly), poly))
        self.openings = []
        for p in parts:
            for q in p.pads:
                # A part of the other side opens the mask here only where its lead comes through.
                if q.mask is not None and (p.side == side or q.kind == "hole"):
                    r = math.hypot(q.w, q.h) / 2 + q.mask
                    x, y = p.board(q.x, q.y)
                    self.openings.append(((x - r, y - r, x + r, y + r), p, q))
        self.texts = [(t.box, t.what) for t in board.texts if t.side == side and not t.unmeasured]
        self.holes, self.off = board.holes, None

    def around(self, box: legend.Box) -> Cover:
        """The same, of what meets `box` alone."""
        near = Cover.__new__(Cover)
        near.board, near.side = self.board, self.side

        def meets(b) -> bool:
            return b[0] <= box[2] and box[0] <= b[2] and b[1] <= box[3] and box[1] <= b[3]

        near.bodies = [b for b in self.bodies if meets(b[1])]
        near.openings = [o for o in self.openings if meets(o[0])]
        near.texts = [t for t in self.texts if meets(t[0])]
        near.holes = [h for h in self.board.holes if meets(h[0])]
        # With no edge through the box it is all on the board or all off it; else each point is asked.
        near.off = None
        if not self.board.edges:
            near.off = False
        elif not any(legend.crosses(e, box) for e in self.board.edges):
            near.off = not legend.inside(self.board, ((box[0] + box[2]) / 2, (box[1] + box[3]) / 2))
        return near

    def over(self, x: float, y: float, stroke: float, part: Part, label: Label | None = None) -> str:
        for ref, box, poly in self.bodies:
            if ref == part.ref and part.through_hole:
                continue  # a through-hole part is put in by a person who sees the mark under it first
            if box[0] <= x <= box[2] and box[1] <= y <= box[3] and _inside((x, y), poly, stroke / 2):
                return "under the part itself" if ref == part.ref else f"under {ref}"
        for (x1, y1, x2, y2), p, q in self.openings:
            if x1 <= x <= x2 and y1 <= y <= y2 and q.holds(*p.local(x, y), q.mask):
                return f"on the solder mask opening of {p.ref} pad {q.number}"
        for (x1, y1, x2, y2), what in self.holes:
            if x1 <= x <= x2 and y1 <= y <= y2:
                return f"on {what}"
        for (x1, y1, x2, y2), what in self.texts:
            if label is not None and label.box == (x1, y1, x2, y2):
                continue
            if x1 <= x <= x2 and y1 <= y <= y2:
                return f"under {what}"
        if self.off if self.off is not None else not legend.inside(self.board, (x, y)):
            return "off the board"
        return ""


def _own_board_marks(root: list, parts: list[Part], board: legend.Board, reach: float) -> None:
    """The board's own texts and small drawings on the silkscreen, each given to the part it stands by: the
    part whose pads are nearest, no further than the reach a designator is held to (rules/legend.json)."""

    def owner(points: list[Point], side: str) -> Part | None:
        cx = sum(p[0] for p in points) / len(points)
        cy = sum(p[1] for p in points) / len(points)
        best, least = None, math.inf
        for p in parts:
            if p.side != side or not p.pads:
                continue
            x, y = p.local(cx, cy)
            gap = min(q.gap(x, y) for q in p.pads)
            if gap < least:
                best, least = p, gap
        if best is None:
            return None
        far = max(min(q.gap(*best.local(*pt)) for q in best.pads) for pt in points)
        return best if far <= reach else None

    for t in board.texts:
        if t.owner or t.unmeasured:
            continue
        x, y = (t.box[0] + t.box[2]) / 2, (t.box[1] + t.box[3]) / 2
        part = owner([(x, y)], t.side)
        if part:
            part.labels.append(Label(t.text.strip(), x, y, t.box))
    for node in root[1:]:
        if not isinstance(node, list) or not str(node[0]).startswith("gr_") or "text" in str(node[0]):
            continue
        layer = legend._layer(node)
        if layer not in legend.SILK:
            continue
        ink = _ink(node)
        part = owner([(x, y) for x, y, _ in ink], layer[0]) if ink else None
        if part:
            part.silk += [(*part.local(x, y), s) for x, y, s in ink]
            if _filled(node):
                part.solid.append([part.local(*p) for p in legend._path(node)])


def judge(
    root: list, parts_said: dict[str, Symbol], words: dict[tuple[str, str], str], pack: dict
) -> Verdict:
    parts = read_parts(root)
    board = legend.read_board(root)
    _own_board_marks(root, parts, board, REACH_MM)
    cover = {side: Cover(parts, board, side) for side in "FB"}
    least = pack["smallest_mark_mm"]
    out = Verdict()
    levels: dict[str, list[str]] = {"A": [], "B": []}
    asks = source(pack, "klc-f5.1")
    for part in sorted(parts, key=lambda p: (prefix(p.ref), _order(p.ref))):
        if len({p.number for p in part.pads if p.number}) < 2:
            continue
        kind = kind_of(part, parts_said.get(part.ref), words.get((part.value, part.name), ""), pack)
        # A connector or a pattern of no kind that is in neither file of the assembler is copper, not a part,
        # unless its pins' types say it is one.
        copper = {"exclude_from_pos_files", "exclude_from_bom"} <= part.attrs
        if kind.what == "any" or (
            copper
            and _all_quiet(part, parts_said)
            and (kind.what == "unknown" or kind.what == "part" and _connector(part, parts_said))
        ):
            continue
        where = f"{part.ref} at ({_mm(part.at[0])}, {_mm(part.at[1])}) mm on {part.side}.SilkS"
        placed = not part.attrs & {"exclude_from_pos_files", "dnp"}
        lands = turns(part)
        # PCBWay's ordering guide leaves through-hole parts out of the placement file: a person puts them in.
        if (
            placed
            and not part.through_hole
            and kind.what != "unknown"
            and kind.pad
            and not _connector(part, parts_said)
        ):
            first = min((p.number for p in part.pads if p.number), key=lambda n: (n not in FIRST, _order(n)))
            level = zero_level(part, first)
            if level in levels:
                levels[level].append(part.ref)
            elif level:
                out.findings.append(Finding(part.ref, "zero", "fail", (
                    f"polarity zero: {part.ref} ({part.name}): at rotation 0 its pad {first} is {level} of "
                    f"the part, and the placement file's rotation {_mm(part.at[2])} counts from there; an "
                    f"assembler takes pin 1 upper left or lower left at 0 ({source(pack, 'bittele-dfa')}, "
                    f"section 3.1.3): turn the footprint in its library until pad {first} is upper left, "
                    f"then turn the part in the design"
                )))  # fmt: skip
        if not lands:
            out.one_way += 1
            continue
        if kind.what == "unknown" or not kind.pad:
            what = (
                "a diode whose symbol names no pin K and A, so nothing says which end is the cathode: "
                "take a symbol whose pins are named K and A"
                if kind.what == "diode"
                else f"its designator {part.ref} and its pins do not say what it is: give it a designator of "
                f"its kind ({source(pack, 'klc-s6.1-refdes')}) or a symbol whose pins have names and types"
            )
            out.findings.append(
                Finding(part.ref, "kind", "not judged", f"polarity not judged: {where}: {what}")
            )
            continue
        out_line = _mark(part, kind, lands, cover[part.side], least, where, asks, pack, out)
        if out_line:
            out.findings.append(out_line)
    if levels["A"] and levels["B"]:
        few = min(("B", "A"), key=lambda k: len(levels[k]))
        many = "A" if few == "B" else "B"
        corner = {"A": "upper left", "B": "lower left"}
        out.findings.append(Finding(levels[few][0], "levels", "fail", (
            f"polarity levels: {', '.join(levels[few])}: pin 1 is {corner[few]} at rotation 0, and "
            f"{corner[many]} on the board's {len(levels[many])} other parts: 1 placement file has 1 level "
            f"({source(pack, 'bittele-dfa')}, section 3.1.3): turn those footprints in their library"
        )))  # fmt: skip
    return out


def _all_quiet(part: Part, said: dict[str, Symbol]) -> bool:
    symbol = said.get(part.ref)
    types = {t for _, t in part.types.values()} | ({t for _, t in symbol.pins.values()} if symbol else set())
    return not types - QUIET


def _connector(part: Part, said: dict[str, Symbol]) -> bool:
    symbol = said.get(part.ref)
    return (
        prefix(part.ref) in ("J", "P")
        or part.name.lower().startswith("connector")
        or bool(symbol and symbol.lib_id.lower().startswith("connector"))
    )


def zero_level(part: Part, pad: str) -> str:
    """Where a part's pin 1 lies at rotation 0, seen from its own side: "A" upper left or the middle of the
    top, "B" lower left, "" left in a row, which both levels have, else the words of a place neither has."""
    x0, y0 = middle(part)
    mine = [p for p in part.pads if p.number == pad]
    p = min(mine, key=lambda q: (q.x, q.y))
    dx, dy = p.x - x0, (p.y - y0) * (-1 if part.side == "B" else 1)
    flat_x, flat_y = abs(dx) <= p.w / 2, abs(dy) <= p.h / 2
    if flat_y and (flat_x or dx < 0):
        return ""
    if dy < 0 and (flat_x or dx < 0):
        return "A"
    if dx < 0 and dy > 0:
        return "B"
    return " ".join(
        w for w in ("" if flat_y else "above" if dy < 0 else "below", "" if flat_x else "right") if w
    )


def _mark(part, kind, lands, cover, least, where, asks, pack, out) -> Finding | None:
    who = f"the {kind.pad_name} (pad {kind.pad})" if kind.pad_name != "pin 1" else f"pin 1 (pad {kind.pad})"
    points = [part.board(x, y) for x, y, _ in part.silk] + [(t.x, t.y) for t in part.labels]
    box = legend._bounds(points, 1.0)
    near = cover.around(box) if box else cover
    clear, over = [], {}
    for (x, y, stroke), (bx, by) in zip(part.silk, points, strict=False):
        what = near.over(bx, by, stroke, part)
        if what:
            over[what] = over.get(what, 0) + 1
        else:
            clear.append((x, y, stroke))
    labels, lost = [], []
    for t in part.labels:
        what = near.over(t.x, t.y, 0.0, part, t)
        if what:
            lost.append((t, what))
        elif t.text in POINTERS:
            clear.append((*part.local(t.x, t.y), least))
        else:
            labels.append(t)
    named, contradicts = said_by(part, labels, kind)
    solid = []
    for shape in part.solid:
        c = (sum(p[0] for p in shape) / len(shape), sum(p[1] for p in shape) / len(shape))
        if shape and not near.over(*part.board(*c), 0.0, part):
            solid.append(c)
    solid += [part.local(t.x, t.y) for t in part.labels if t.text in POINTERS]
    few = kind.what in ("diode", "polarised")
    plus = [c for c in part.plus if kind.what == "polarised" and not near.over(*part.board(*c), 0.0, part)]
    silk = look(part, clear, kind.pad, lands, least, solid, plus, few)
    fab = look(part, part.fab, kind.pad, lands, 0.0, few=few)
    if fab.wrong and not few:
        fab = Seen(True)  # a housing's own shape: it tells the ways apart and names no pad
    fix = (
        "take the KiCad library's footprint for the package, whose silkscreen has the mark, or print the "
        f'mark in the design with d.text("{_word(kind)}", x, y) beside pad {kind.pad}, clear of every part'
    )
    if contradicts or (silk.wrong and not named):
        why = contradicts or f"its mark is at pad {silk.wrong}"
        return Finding(part.ref, "wrong pin", "fail", (
            f"polarity wrong pin: {where}: {why}; {who} is what the assembler reads it for ({asks}): the "
            f"part is fitted the wrong way round. Compare the symbol's pin numbers with the footprint's and "
            f"the datasheet's, and correct the one that differs"
        ))  # fmt: skip
    if fab.wrong and not named:
        return Finding(part.ref, "wrong pin", "fail", (
            f"polarity wrong pin: {where[:-5]}Fab: the assembly drawing's mark is at pad {fab.wrong}, not at "
            f"{who} ({source(pack, 'klc-f5.2')}, item 2): correct the footprint's Fab drawing"
        ))  # fmt: skip
    if named or silk.held:
        out.held += 1
        return None
    if fab.held:
        out.drawing.append(part.ref)
        return None
    covered = (
        look(part, part.silk, kind.pad, lands, least).held or said_by(part, [t for t, _ in lost], kind)[0]
    )
    if covered:
        what = max(over, key=over.get) if over else lost[0][1]
        return Finding(part.ref, "hidden", "fail", (
            f"polarity hidden: {where}: the mark of {who} is {what}, where nobody sees it once the board "
            f"is built, and the assembly drawing (Fab) has none ({asks}: \"The marking must be visible after "
            f"board assembly\"): move it clear, or {fix}"
        ))  # fmt: skip
    return Finding(part.ref, "missing", "fail", (
        f"polarity missing: {where}: nothing marks {who}, and the part also fits turned "
        f"{' or '.join(str(d) for d in lands)} degrees; the assembly drawing (Fab) has no mark either; a "
        f"mark is {_mm(least)} mm across or more ({asks}, \"Polarity marking / Pin-1 designator must be "
        f"drawn\"): {fix}"
    ))  # fmt: skip


def _word(kind: Kind) -> str:
    return {"diode": "K", "polarised": "+"}.get(kind.what, "1")


# ---------------------------------------------------------------- the gate and the command


def judge_project(pcb: Path, sch: Path | None) -> Verdict:
    return judge(mechfile.board(pcb), symbols(sch), part_words(pcb.parent), read_pack())


def gate(project, out, strict: bool, cli=None) -> dict:
    """The DRC gate's part (tools/workcenter): red on a failure, and with --strict on what was not judged. The
    summary is empty for a board with nothing to say."""
    try:
        verdict = judge_project(project.pcb, project.sch)
    except (ValueError, OSError) as exc:
        why = f"polarity: not run: {exc}"
        return {"red": True, "summary": "polarity: not run", "failures": [why], "warnings": []}
    fails = [f.line for f in verdict.findings if f.status == "fail"]
    unjudged = [f.line for f in verdict.findings if f.status != "fail"]
    said = summary(verdict)
    return {
        "red": bool(fails) or (strict and bool(unjudged)),
        "summary": said if fails or unjudged or verdict.drawing else "",
        "failures": fails + (unjudged if strict else []),
        "warnings": [] if strict else unjudged,
        "held": verdict.held,
        "one_way": verdict.one_way,
        "assembly_drawing_alone": verdict.drawing,
    }


def summary(verdict: Verdict) -> str:
    fails = sum(f.status == "fail" for f in verdict.findings)
    said = f"polarity: {fails} fail, {len(verdict.findings) - fails} not judged"
    if verdict.drawing:
        said += (
            f", {len(verdict.drawing)} marked on the assembly drawing alone ({', '.join(verdict.drawing)}: "
            "send build/fab/assembly-*.pdf with the order)"
        )
    return said


def main(argv: list[str] | None = None) -> int:
    """`python3 tools/polarity.py <project or .kicad_pcb>`: each line, then the count. 0 held, 1 red, 2
    refused (a file the tool cannot read)."""
    ap = argparse.ArgumentParser(prog="polarity.py", description=__doc__.splitlines()[0])
    ap.add_argument("board", help="a .kicad_pcb, or a project folder")
    ap.add_argument("--strict", action="store_true", help="what was not judged fails too")
    args = ap.parse_args(argv)
    path = Path(args.board)
    if path.is_dir():
        boards = sorted(path.glob("*.kicad_pcb"))
        if len(boards) != 1:
            print(f"polarity: refused: {path} holds {len(boards)} boards; name 1")
            return 2
        path = boards[0]
    try:
        sch = path.with_suffix(".kicad_sch")
        verdict = judge_project(path, sch if sch.is_file() else None)
    except (ValueError, OSError) as exc:
        print(f"polarity: refused: {exc}")
        return 2
    for f in verdict.findings:
        print(f.line)
    fails = any(f.status == "fail" for f in verdict.findings)
    red = fails or (args.strict and bool(verdict.findings))
    print(
        f"POLARITY {'RED' if red else 'HELD'}: {summary(verdict).removeprefix('polarity: ')}; {verdict.held} "
        f"marked on the silkscreen, {verdict.one_way} go in 1 way only"
    )
    return 1 if red else 0


if __name__ == "__main__":
    sys.exit(main())
