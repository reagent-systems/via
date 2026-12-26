#!/usr/bin/env python3
"""kicadgen — build KiCad 10 projects from the installed libraries.

A design is Python: parts placed from the KiCad symbol and footprint
libraries, nets as names. This module turns that into a schematic, a
board, a project file, a Specctra DSN for the autorouter, and merges the
router's session file back into the board. Standard library only.

    python3 tools/kicadgen.py pins Device:R MCU_ST_STM32G0:STM32G031F8Px
    python3 tools/kicadgen.py footprint Package_SO:TSSOP-20_4.4x6.5mm_P0.65mm
    python3 tools/kicadgen.py footprint --lib LastHit=footprints/LastHit.pretty LastHit:Connector_510
    python3 tools/kicadgen.py pins --lib LastHit=symbols/LastHit.kicad_sym LastHit:FDMB2307NZ
    python3 tools/kicadgen.py symbol-add symbols/LastHit.kicad_sym --from tps7a02.csv --name TPS7A02_DQN

A project keeps its own footprints in a `.pretty` folder and names it in
`Design.footprint_dirs`; the generated project gets an `fp-lib-table` for it.
Its own symbols go in a `.kicad_sym` file named in `Design.symbol_dirs`, for
a part the KiCad library lacks or draws only in several units; the project
gets a `sym-lib-table` for it. `symbol-add` writes one there from the
datasheet's pin table (a CSV of Number, Name, Type, Side).

Coordinates are millimetres. Schematic y grows downward (KiCad); symbol
library y grows upward and is flipped on placement. Board rotation keeps
footprint-local pad coordinates and adds the rotation to each pad's own
angle, which is how KiCad stores rotated footprints.
"""

from __future__ import annotations

import copy
import csv
import dataclasses
import hashlib
import importlib.util
import json
import math
import os
import re
import shutil
import subprocess
import sys
import tempfile
import uuid
from dataclasses import dataclass, field
from pathlib import Path

if str(Path(__file__).resolve().parent) not in sys.path:
    sys.path.insert(0, str(Path(__file__).resolve().parent))
import decisions  # noqa: E402  (tools/decisions.py: the run's decision log, standard library only)
import hostos  # noqa: E402  (tools/hostos.py: the platform differences, standard library only)

# KICAD_SYMBOL_DIR and KICAD_FOOTPRINT_DIR first, then (on macOS and Windows) KiCad's own KICAD10_
# variables, then the install's folders: /usr/share/kicad on Linux.
SYMBOL_DIR = hostos.kicad_dirs()["symbols"]
FOOTPRINT_DIR = hostos.kicad_dirs()["footprints"]
# Fabrication houses' published limits as KiCad design rules, one .kicad_dru each (rules/README.md).
FAB_DIR = Path(__file__).resolve().parent.parent / "rules"

SCH_VERSION = 20250114
PCB_VERSION = 20241229

# Tokens the KiCad 10 library format carries that the 9.0 file formats
# written here do not know. They are editor metadata, not design content.
DROP_SYMBOL_TOKENS = {"in_pos_files", "duplicate_pin_numbers_are_jumpers", "show_name", "do_not_autoplace"}
DROP_FOOTPRINT_TOKENS = {"version", "generator", "generator_version", "duplicate_pad_numbers_are_jumpers"}


# ------------------------------------------------------------ S-expressions


class Q(str):
    """A token that was quoted in the source and must stay quoted."""

    __slots__ = ()


Node = list  # [head: str, *children: str | Q | Node]

_TOKEN = re.compile(r'\s*(?:(\()|(\))|"((?:[^"\\]|\\.)*)"|([^\s()"]+))', re.S)


def parse(text: str) -> Node:
    """Parse one top-level S-expression."""
    stack: list[Node] = []
    root: Node | None = None
    pos, n = 0, len(text)
    while pos < n:
        m = _TOKEN.match(text, pos)
        if not m:
            raise ValueError(f"bad token at {pos}: {text[pos : pos + 40]!r}")
        pos = m.end()
        if m.group(1):
            node: Node = []
            if stack:
                stack[-1].append(node)
            stack.append(node)
        elif m.group(2):
            node = stack.pop()
            if not stack:
                root = node
                break
        elif m.group(3) is not None:
            stack[-1].append(Q(m.group(3).replace('\\"', '"').replace("\\\\", "\\")))
        elif m.group(4):
            if not stack:
                raise ValueError(f"atom outside list at {pos}")
            stack[-1].append(m.group(4))
        else:
            break
    if root is None:
        raise ValueError("unterminated S-expression")
    return root


def parse_all(text: str) -> list[Node]:
    """Parse every top-level S-expression in a file: a .kicad_sym has one, a .kicad_dru one per rule."""
    return parse(f"(\n{text}\n)")


def quote(s: str) -> str:
    return '"' + s.replace("\\", "\\\\").replace('"', '\\"') + '"'


def dumps(node: Node | str, indent: int = 0) -> str:
    """Serialize with KiCad's tab layout: one child list per line."""
    if isinstance(node, Q):
        return quote(node)
    if isinstance(node, str):
        return node
    tab = "\t" * indent
    head = node[0] if node and isinstance(node[0], str) and not isinstance(node[0], Q) else None
    parts = [dumps(node[0], indent) if node else ""]
    inline = True
    out = "(" + parts[0]
    for child in node[1:]:
        if isinstance(child, list):
            inline = False
            out += "\n" + tab + "\t" + dumps(child, indent + 1)
        else:
            out += " " + dumps(child, indent)
    if head is not None and not inline:
        out += "\n" + tab + ")"
    else:
        out += ")"
    return out


def children(node: Node, head: str) -> list[Node]:
    return [c for c in node[1:] if isinstance(c, list) and c and c[0] == head]


def child(node: Node, head: str) -> Node | None:
    found = children(node, head)
    return found[0] if found else None


def atoms(node: Node) -> list[str]:
    return [c for c in node[1:] if not isinstance(c, list)]


def set_child(node: Node, head: str, new: Node) -> None:
    for i, c in enumerate(node):
        if isinstance(c, list) and c and c[0] == head:
            node[i] = new
            return
    node.append(new)


def remove_children(node: Node, heads: set[str]) -> None:
    node[:] = [c for c in node if not (isinstance(c, list) and c and c[0] in heads)]


def num(s: str) -> float:
    return float(s)


def fmt(v: float) -> str:
    s = f"{v:.6f}".rstrip("0").rstrip(".")
    return "0" if s in ("", "-0") else s


def uid(ns: uuid.UUID, key: str) -> Q:
    return Q(str(uuid.uuid5(ns, key)))


URI_RE = re.compile(r'\(uri "([^"]*)"\)')
KIPRJMOD = "${KIPRJMOD}/"


def lib_uri(lib: Path, project: Path) -> str:
    """A project library as a library table of the project in `project` names it: from the project's
    own folder, `${KIPRJMOD}/footprints/Mine.pretty` or, for a library a level up that several boards
    share, `${KIPRJMOD}/../footprints/Mine.pretty`. The table then reads the same wherever the
    repository is cloned. The library's absolute path named the machine that wrote the table; it is
    written only where no relative path exists, a library on another drive under Windows."""
    lib = Path(lib).resolve()
    try:
        return KIPRJMOD + Path(os.path.relpath(lib, Path(project).resolve())).as_posix()
    except ValueError:
        return lib.as_posix()


def lib_table_at(text: str, written_in: Path, project: Path) -> str:
    """A library table that was written into `written_in`, as the same design writes it into `project`:
    each library named from the folder the table lies in. `design --check` regenerates into a scratch
    folder, and holds the project's own tables to this. A library named by its absolute path is one
    lib_uri found no relative path to from `written_in` (a scratch folder on drive C:, the library on D:,
    as on GitHub's Windows runner in run 46067841222): it is named from the project too."""

    def moved(found: re.Match) -> str:
        uri = found.group(1)
        if uri.startswith(KIPRJMOD):
            lib = Path(written_in) / uri[len(KIPRJMOD) :]
        elif Path(uri).is_absolute():
            lib = Path(uri)
        else:
            return found.group(0)
        return f'(uri "{lib_uri(lib, project)}")'

    return URI_RE.sub(moved, text)


# ------------------------------------------------------------- libraries

_LIB_CACHE: dict[Path, Node] = {}


def _load_lib(path: Path) -> Node:
    if path not in _LIB_CACHE:
        _LIB_CACHE[path] = parse(path.read_text(encoding="utf-8"))
    return _LIB_CACHE[path]


@dataclass
class Pin:
    number: str
    name: str
    etype: str  # input, output, bidirectional, power_in, power_out, passive, ...
    x: float  # symbol coordinates, y up
    y: float
    angle: float  # direction the pin points from its connection point toward the body
    length: float
    hidden: bool = False


@dataclass
class Symbol:
    lib: str
    name: str
    node: Node  # flattened, renamed "Lib:Name", 9.0-compatible
    pins: list[Pin]

    @property
    def lib_id(self) -> str:
        return f"{self.lib}:{self.name}"

    def pin(self, number: str) -> Pin:
        for p in self.pins:
            if p.number == number:
                return p
        raise KeyError(f"{self.lib_id}: no pin {number}")


def _strip_tokens(node: Node, drop: set[str]) -> None:
    node[:] = [c for c in node if not (isinstance(c, list) and c and c[0] in drop)]
    for c in node:
        if isinstance(c, list):
            _strip_tokens(c, drop)


class LibraryLacks(ValueError, KeyError):
    """A symbol or a footprint that no library holds, said on 1 line. A KeyError too, as a missing symbol
    was before (M358)."""

    __str__ = BaseException.__str__


def _find_symbol(lib_node: Node, name: str) -> Node:
    for c in children(lib_node, "symbol"):
        if atoms(c) and atoms(c)[0] == name:
            return c
    raise KeyError(f"symbol {name!r} not in library")


def _flatten(lib_node: Node, name: str) -> Node:
    node = copy.deepcopy(_find_symbol(lib_node, name))
    ext = child(node, "extends")
    if ext is None:
        return node
    parent = _flatten(lib_node, atoms(ext)[0])
    parent_name = atoms(parent)[0]
    merged = copy.deepcopy(parent)
    merged[1] = Q(name)
    # Child properties override parent properties of the same key.
    own = {atoms(p)[0]: p for p in children(node, "property")}
    merged[:] = [
        c for c in merged if not (isinstance(c, list) and c and c[0] == "property" and atoms(c)[0] in own)
    ]
    insert_at = 2
    for c in merged[2:]:
        if (
            isinstance(c, list)
            and c
            and c[0] in ("pin_numbers", "pin_names", "exclude_from_sim", "in_bom", "on_board")
        ):
            insert_at = merged.index(c) + 1
    for p in own.values():
        merged.insert(insert_at, p)
        insert_at += 1
    # Child-level flags (in_bom etc.) override parent ones.
    for head in ("exclude_from_sim", "in_bom", "on_board", "pin_numbers", "pin_names"):
        c = child(node, head)
        if c is not None:
            set_child(merged, head, copy.deepcopy(c))
    # Units are named after the symbol: Parent_0_1 -> Child_0_1.
    for unit in children(merged, "symbol"):
        unit_name = atoms(unit)[0]
        if unit_name.startswith(parent_name + "_"):
            unit[1] = Q(name + unit_name[len(parent_name) :])
    return merged


def load_symbol(lib_id: str, dirs: dict[str, Path] | None = None) -> Symbol:
    """A symbol by `Lib:Name`, from the file `dirs[Lib]` when the project names that library, else KiCad's."""
    lib, name = lib_id.split(":", 1)
    lib_node = _load_lib(Path(dirs[lib]) if dirs and lib in dirs else SYMBOL_DIR / f"{lib}.kicad_sym")
    node = _flatten(lib_node, name)
    _strip_tokens(node, DROP_SYMBOL_TOKENS)
    node[1] = Q(lib_id)
    pins: list[Pin] = []
    for unit in children(node, "symbol"):
        for p in children(unit, "pin"):
            at = child(p, "at")
            at_vals = atoms(at) if at else ["0", "0", "0"]
            length = child(p, "length")
            name_node = child(p, "name")
            number_node = child(p, "number")
            hide = child(p, "hide")
            pins.append(
                Pin(
                    number=str(atoms(number_node)[0]) if number_node else "",
                    name=str(atoms(name_node)[0]) if name_node else "",
                    etype=str(p[1]),
                    x=num(at_vals[0]),
                    y=num(at_vals[1]),
                    angle=num(at_vals[2]) if len(at_vals) > 2 else 0.0,
                    length=num(atoms(length)[0]) if length else 0.0,
                    hidden=bool(hide and atoms(hide) and atoms(hide)[0] == "yes"),
                )
            )
    return Symbol(lib, name, node, pins)


@dataclass
class Pad:
    number: str
    kind: str  # smd | thru_hole | np_thru_hole
    shape: str  # rect | roundrect | circle | oval | custom
    x: float
    y: float
    angle: float
    w: float
    h: float
    layers: list[str]
    drill: float = 0.0
    # A custom pad's copper as a convex polygon in the pad's own frame (before `angle`); empty for
    # every other shape. w x h is a box centred on the pad that covers it, which is wrong for the
    # router when the copper sits off the anchor (a mic's sealing ring round its port).
    outline: tuple[tuple[float, float], ...] = ()


def _hull(points: list[tuple[float, float]]) -> list[tuple[float, float]]:
    """The convex hull of the points, counter-clockwise (Andrew's monotone chain)."""
    pts = sorted(set(points))
    if len(pts) < 3:
        return pts

    def cross(o, a, b) -> float:
        return (a[0] - o[0]) * (b[1] - o[1]) - (a[1] - o[1]) * (b[0] - o[0])

    lower: list[tuple[float, float]] = []
    upper: list[tuple[float, float]] = []
    for p in pts:
        while len(lower) >= 2 and cross(lower[-2], lower[-1], p) <= 0:
            lower.pop()
        lower.append(p)
    for p in reversed(pts):
        while len(upper) >= 2 and cross(upper[-2], upper[-1], p) <= 0:
            upper.pop()
        upper.append(p)
    return lower[:-1] + upper[:-1]


def _custom_pad_outline(pad: Node, w: float, h: float) -> tuple[tuple[float, float], ...]:
    """A custom pad's copper, the anchor and every primitive with its stroke, as a convex polygon in
    the pad's frame. A stroke is taken as an octagon round each point it passes through."""
    pts: list[tuple[float, float]] = [(sx * w / 2, sy * h / 2) for sx in (-1, 1) for sy in (-1, 1)]
    prims = child(pad, "primitives")
    for prim in prims[1:] if prims else []:
        if not isinstance(prim, list) or not prim:
            continue
        width = child(prim, "width")
        half = num(atoms(width)[0]) / 2 if width else 0.0
        core: list[tuple[float, float]] = []
        if prim[0] == "gr_circle" and child(prim, "center") and child(prim, "end"):
            c, e = atoms(child(prim, "center")), atoms(child(prim, "end"))
            cx, cy = num(c[0]), num(c[1])
            r = math.hypot(num(e[0]) - cx, num(e[1]) - cy) + half
            pts += [
                (cx + r * math.cos(2 * math.pi * k / 32), cy + r * math.sin(2 * math.pi * k / 32))
                for k in range(32)
            ]
            continue
        if child(prim, "pts"):
            core += [(num(a[0]), num(a[1])) for a in map(atoms, children(child(prim, "pts"), "xy"))]
        if prim[0] == "gr_rect" and child(prim, "start") and child(prim, "end"):
            s, e = atoms(child(prim, "start")), atoms(child(prim, "end"))
            core += [(num(x), num(y)) for x in (s[0], e[0]) for y in (s[1], e[1])]
        else:
            core += [(num(a[0]), num(a[1])) for head in ("start", "end", "mid") if child(prim, head)
                     for a in [atoms(child(prim, head))]]  # fmt: skip
        for x, y in core:
            pts.append((x, y))
            if half:
                pts += [
                    (x + half * math.cos(math.pi * k / 4), y + half * math.sin(math.pi * k / 4))
                    for k in range(8)
                ]
    return tuple(_hull(pts))


@dataclass
class Footprint:
    lib: str
    name: str
    node: Node  # library footprint, 9.0-compatible, renamed "Lib:Name"
    pads: list[Pad]
    courtyard: tuple[float, float, float, float] | None  # x1 y1 x2 y2 local

    @property
    def lib_id(self) -> str:
        return f"{self.lib}:{self.name}"


def _custom_pad_extent(pad: Node, w: float, h: float) -> tuple[float, float]:
    """Width and height of a custom pad's copper: the anchor and every primitive, stroke included,
    as a box centred on the pad (the larger side of each axis, so the box covers it all)."""
    ex, ey = w / 2, h / 2
    prims = child(pad, "primitives")
    for prim in prims[1:] if prims else []:
        if not isinstance(prim, list) or not prim:
            continue
        width = child(prim, "width")
        half = num(atoms(width)[0]) / 2 if width else 0.0
        pts = [atoms(xy) for xy in children(child(prim, "pts"), "xy")] if child(prim, "pts") else []
        pts += [atoms(child(prim, head)) for head in ("start", "end", "mid") if child(prim, head)]
        if prim[0] == "gr_circle" and child(prim, "center") and child(prim, "end"):
            c, e = atoms(child(prim, "center")), atoms(child(prim, "end"))
            r = math.hypot(num(e[0]) - num(c[0]), num(e[1]) - num(c[1]))
            pts = [(num(c[0]) + sx * r, num(c[1]) + sy * r) for sx in (-1, 1) for sy in (-1, 1)]
        for x, y in ((num(pt[0]), num(pt[1])) for pt in pts):
            ex, ey = max(ex, abs(x) + half), max(ey, abs(y) + half)
    return 2 * ex, 2 * ey


def load_footprint(lib_id: str, dirs: dict[str, Path] | None = None) -> Footprint:
    """A footprint by `Lib:Name`, from `dirs[Lib]` when the project names that library, else KiCad's."""
    lib, name = lib_id.split(":", 1)
    base = Path(dirs[lib]) if dirs and lib in dirs else FOOTPRINT_DIR / f"{lib}.pretty"
    node = parse((base / f"{name}.kicad_mod").read_text(encoding="utf-8"))
    _strip_tokens(node, DROP_FOOTPRINT_TOKENS)
    node[1] = Q(lib_id)
    pads: list[Pad] = []
    for p in children(node, "pad"):
        at = atoms(child(p, "at"))
        size = atoms(child(p, "size"))
        layers = [str(a) for a in atoms(child(p, "layers"))]
        drill = child(p, "drill")
        drill_d = 0.0
        if drill:
            vals = [a for a in atoms(drill) if a not in ("oval",)]
            drill_d = num(vals[0]) if vals else 0.0
        w, h = num(size[0]), num(size[1])
        outline: tuple[tuple[float, float], ...] = ()
        if str(p[3]) == "custom":  # the copper is the primitives; `size` is only the anchor
            outline = _custom_pad_outline(p, w, h)
            w, h = _custom_pad_extent(p, w, h)
        pads.append(
            Pad(
                number=str(p[1]),
                kind=str(p[2]),
                shape=str(p[3]),
                x=num(at[0]),
                y=num(at[1]),
                angle=num(at[2]) if len(at) > 2 else 0.0,
                w=w,
                h=h,
                layers=layers,
                drill=drill_d,
                outline=outline,
            )
        )
    court = None
    xs: list[float] = []
    ys: list[float] = []
    for shape in node[1:]:
        if not isinstance(shape, list) or shape[0] not in ("fp_rect", "fp_line", "fp_poly", "fp_circle"):
            continue
        layer = child(shape, "layer")
        if not layer or atoms(layer)[0] not in ("F.CrtYd", "B.CrtYd"):
            continue
        if shape[0] == "fp_circle":  # (center) and a point on the circle, not two corners
            c, e = child(shape, "center"), child(shape, "end")
            if c and e:
                cx, cy = num(atoms(c)[0]), num(atoms(c)[1])
                r = math.hypot(num(atoms(e)[0]) - cx, num(atoms(e)[1]) - cy)
                xs.extend((cx - r, cx + r))
                ys.extend((cy - r, cy + r))
            continue
        for head in ("start", "end"):
            pt = child(shape, head)
            if pt:
                xs.append(num(atoms(pt)[0]))
                ys.append(num(atoms(pt)[1]))
        pts = child(shape, "pts")
        if pts:
            for xy in children(pts, "xy"):
                xs.append(num(atoms(xy)[0]))
                ys.append(num(atoms(xy)[1]))
    if xs:
        court = (min(xs), min(ys), max(xs), max(ys))
    return Footprint(lib, name, node, pads, court)


# ------------------------------------------------------------ schematic wiring

SCH_GRID = 1.27  # KiCad's connection grid: every pin end of a library symbol sits on it
TEXT_ADVANCE = 1.34  # mm a character of 1.27 mm text takes in KiCad's font, read off a plotted "R1"
SHEETS = {
    "A4": (297.0, 210.0),
    "A3": (420.0, 297.0),
    "A2": (594.0, 420.0),
    "A1": (841.0, 594.0),
    "A0": (1189.0, 841.0),
}
# What KiCad 10's board setup names for a solder mask or a legend, and for the pads' finish. Any other
# colour is "#RRGGBBAA": red, green, blue and opacity, 2 hexadecimal digits each.
COLOURS = ("Green", "Red", "Blue", "Purple", "Black", "White", "Yellow")
FINISHES = (
    "None",
    "ENIG",
    "ENEPIG",
    "HAL SnPb",
    "HAL lead-free",
    "Hard gold",
    "Immersion tin",
    "Immersion nickel",
    "Immersion silver",
    "Immersion gold",
    "HT_OSP",
    "OSP",
)
HEX_COLOUR_RE = re.compile(r"#[0-9A-Fa-f]{8}")
STEPS = ((1, 0), (0, 1), (-1, 0), (0, -1))  # east, south, west, north on the sheet (y down)
Cell = tuple[int, int]


def rot_vec(x: float, y: float, rot: int) -> tuple[float, float]:
    """A sheet vector (y down) turned counter-clockwise on screen by `rot` degrees, the way KiCad turns
    a symbol placed at that angle. Read from KiCad's ERC report: at 90 a resistor's pin 1 moves from
    the top to the left, at 270 to the right."""
    r = rot % 360
    if r == 0:
        return x, y
    if r == 90:
        return y, -x
    if r == 180:
        return -x, -y
    return -y, x


def symbol_box(sym: Symbol) -> tuple[float, float, float, float]:
    """The symbol's drawn body in library coordinates (y up): the rectangles, lines, circles, arcs and
    curves of every unit, without pins or text. A symbol that draws none is its pins' inner ends."""
    xs: list[float] = []
    ys: list[float] = []
    for unit in children(sym.node, "symbol"):
        for g in unit[2:]:
            if not isinstance(g, list) or not g:
                continue
            if g[0] == "circle":
                c, r = child(g, "center"), child(g, "radius")
                cx, cy, rr = num(atoms(c)[0]), num(atoms(c)[1]), num(atoms(r)[0])
                xs += [cx - rr, cx + rr]
                ys += [cy - rr, cy + rr]
            elif g[0] in ("rectangle", "polyline", "arc", "bezier"):
                for head in ("start", "mid", "end"):
                    p = child(g, head)
                    if p is not None:
                        xs.append(num(atoms(p)[0]))
                        ys.append(num(atoms(p)[1]))
                pts = child(g, "pts")
                for xy in children(pts, "xy") if pts is not None else []:
                    xs.append(num(atoms(xy)[0]))
                    ys.append(num(atoms(xy)[1]))
    if not xs:
        for p in sym.pins:
            a = math.radians(p.angle)
            xs.append(p.x + p.length * math.cos(a))
            ys.append(p.y + p.length * math.sin(a))
    return min(xs), min(ys), max(xs), max(ys)


def symbol_banks(sym: Symbol) -> list[tuple[float, float, float, float]]:
    """The rectangles of a symbol drawn as banks (2 or more rectangles, none touching another, and no
    other drawing), each in library coordinates; for any other symbol its one body, symbol_box. A part
    of a thousand pins is drawn as banks side by side, each with pins on its left and right; their
    bounding box would cover the pins between 2 banks."""
    rects: list[tuple[float, float, float, float]] = []
    for unit in children(sym.node, "symbol"):
        for g in unit[2:]:
            if (
                not isinstance(g, list)
                or not g
                or g[0] not in ("rectangle", "polyline", "arc", "bezier", "circle")
            ):
                continue  # pins, text
            if g[0] != "rectangle":
                return [symbol_box(sym)]
            (x0, y0), (x1, y1) = (tuple(num(v) for v in atoms(child(g, k))[:2]) for k in ("start", "end"))
            rects.append((min(x0, x1), min(y0, y1), max(x0, x1), max(y0, y1)))
    apart = all(
        a[2] < b[0] or b[2] < a[0] or a[3] < b[1] or b[3] < a[1]
        for i, a in enumerate(rects)
        for b in rects[i + 1 :]
    )
    return rects if len(rects) >= 2 and apart else [symbol_box(sym)]


class SchRouter:
    """Orthogonal schematic wires on the 1.27 mm grid, one net at a time.

    KiCad joins a wire to anything one of its ends touches, and to a wire it overlaps along its length;
    two wires that cross at right angles stay apart. So an edge between two cells carries one net, the
    ends and bends of a wire ("nodes") belong to one net, and a wire crosses another only straight
    through a cell where neither has a node.
    """

    BEND = 2.0  # a bend costs as much as two cells of wire
    CROSS = 3.0
    TEXT = 12.0  # over a part's name or value, or a label
    NEAR = 0.4  # beside a part's body
    BESIDE = 0.8  # one cell from another net's wire running the same way
    LIMIT = 400_000  # states expanded before a connection is given up

    def __init__(self, cols: int, rows: int, margin: int):
        self.lo = (margin, margin)
        self.hi = (cols - margin, rows - margin)
        self.blocked: set[Cell] = set()
        self.ends: set[Cell] = set()  # pin ends: a wire enters one only as the connection it routes
        self.soft: dict[Cell, float] = {}
        self.node: dict[Cell, str] = {}
        self.edge: dict[tuple[Cell, int], str] = {}  # (cell, 0): the edge east of it; (cell, 1): south

    @staticmethod
    def edge_key(a: Cell, b: Cell) -> tuple[Cell, int]:
        if a[1] == b[1]:
            return (min(a, b), 0)
        return ((a[0], min(a[1], b[1])), 1)

    def along(self, c: Cell, axis: int) -> set[str]:
        """Nets with a wire into cell c along an axis, 0 horizontal and 1 vertical."""
        if axis == 0:
            keys = (((c[0] - 1, c[1]), 0), (c, 0))
        else:
            keys = (((c[0], c[1] - 1), 1), (c, 1))
        return {self.edge[k] for k in keys if k in self.edge}

    def inside(self, c: Cell) -> bool:
        return self.lo[0] <= c[0] <= self.hi[0] and self.lo[1] <= c[1] <= self.hi[1]

    def free(self, c: Cell, net: str) -> bool:
        """Whether a wire of `net` may end or bend at c."""
        if c in self.blocked or not self.inside(c):
            return False
        if self.node.get(c, net) != net:
            return False
        return all(n == net for axis in (0, 1) for n in self.along(c, axis))

    def add_path(self, net: str, cells: list[Cell]) -> None:
        for a, b in zip(cells, cells[1:], strict=False):
            self.edge[self.edge_key(a, b)] = net
        for i, c in enumerate(cells):
            inner = 0 < i < len(cells) - 1
            if not inner or (cells[i - 1][0] != cells[i + 1][0] and cells[i - 1][1] != cells[i + 1][1]):
                self.node[c] = net

    def route(
        self, net: str, sources: dict[Cell, Cell | None], target: Cell, approach: Cell | None
    ) -> list[Cell] | None:
        """The cheapest path from any source to target, or None. `sources` maps a cell to the one cell
        a path may leave it by (a pin's exit), or None for any; the path enters target from `approach`
        when one is given."""
        import heapq

        tx, ty = target
        heap: list[tuple[float, int, float, Cell, int]] = []
        best: dict[tuple[Cell, int], float] = {}
        prev: dict[tuple[Cell, int], tuple[Cell, int] | None] = {}
        count = 0
        for s in sorted(sources):
            best[(s, 4)] = 0.0
            prev[(s, 4)] = None
            heapq.heappush(heap, (abs(s[0] - tx) + abs(s[1] - ty), count, 0.0, s, 4))
            count += 1
        expanded = 0
        while heap:
            _, _, g, c, d = heapq.heappop(heap)
            if c == target:
                path, state = [], (c, d)
                while state is not None:
                    path.append(state[0])
                    state = prev[state]
                return path[::-1]
            if g > best.get((c, d), math.inf):
                continue
            expanded += 1
            if expanded > self.LIMIT:
                return None
            # straight through another net's wire: no bend here
            crossing = d != 4 and any(n != net for axis in (0, 1) for n in self.along(c, axis))
            for nd, (sx, sy) in enumerate(STEPS):
                if d != 4 and nd == (d + 2) % 4:
                    continue
                if crossing and nd != d:
                    continue
                nb = (c[0] + sx, c[1] + sy)
                if d == 4 and sources.get(c) is not None and nb != sources[c]:
                    continue
                if not self.inside(nb):
                    continue
                if nb == target:
                    if approach is not None and c != approach:
                        continue
                elif nb in self.blocked or nb in self.ends:
                    continue
                if self.edge.get(self.edge_key(c, nb), net) != net:
                    continue
                if self.node.get(nb, net) != net:
                    continue
                axis = nd % 2
                if any(n != net for n in self.along(nb, axis)):
                    continue
                cross = any(n != net for n in self.along(nb, 1 - axis))
                if cross and nb == target:
                    continue
                step = 1.0 + self.soft.get(nb, 0.0)
                if d not in (4, nd):
                    step += self.BEND
                if cross:
                    step += self.CROSS
                for side in (-1, 1):  # another net's wire running alongside, one cell over
                    o = (nb[0] + side * (1 - axis), nb[1] + side * axis)
                    if any(n != net for n in self.along(o, axis)):
                        step += self.BESIDE
                ng = g + step
                if ng < best.get((nb, nd), math.inf):
                    best[(nb, nd)] = ng
                    prev[(nb, nd)] = (c, d)
                    heapq.heappush(heap, (ng + abs(nb[0] - tx) + abs(nb[1] - ty), count, ng, nb, nd))
                    count += 1
        return None

    def segments(
        self, net: str, keep: set[Cell], pins: set[Cell]
    ) -> tuple[list[tuple[Cell, Cell]], list[Cell]]:
        """The net's wires as straight segments that end at every bend, tee and cell in `keep` (pin ends,
        labels, power symbols), and the cells where three or more connections meet, a pin end counting
        as one."""
        adj: dict[Cell, set[Cell]] = {}
        for (c, axis), n in self.edge.items():
            if n != net:
                continue
            o = (c[0] + 1, c[1]) if axis == 0 else (c[0], c[1] + 1)
            adj.setdefault(c, set()).add(o)
            adj.setdefault(o, set()).add(c)

        def breaks(c: Cell) -> bool:
            nb = adj[c]
            if c in keep or len(nb) != 2:
                return True
            a, b = sorted(nb)
            return a[0] != b[0] and a[1] != b[1]

        segs: set[tuple[Cell, Cell]] = set()
        for c in adj:
            if not breaks(c):
                continue
            for o in adj[c]:
                dx, dy = o[0] - c[0], o[1] - c[1]
                e = o
                while not breaks(e):
                    e = (e[0] + dx, e[1] + dy)
                segs.add((min(c, e), max(c, e)))
        dots = sorted(c for c, nb in adj.items() if len(nb) + (1 if c in pins else 0) >= 3)
        return sorted(segs), dots


# ---------------------------------------------------------------- design

POWER_LIB = "power"

# A fab rule with no layer and no condition is a board-wide minimum; these are the board settings it
# raises (Design.board_rules), so the checks that read the board's own rules see the fab's too.
FAB_BOARD_RULES = {
    "track_width": "min_track_width",
    "clearance": "min_clearance",
    "hole_size": "min_through_hole_diameter",
    "annular_width": "min_via_annular_width",
    "hole_clearance": "min_hole_clearance",
    "hole_to_hole": "min_hole_to_hole",
    "edge_clearance": "min_copper_edge_clearance",
}
_DRU_MIN = re.compile(r"\(constraint\s+(\w+)\s+\(min\s+([\d.]+)mm\)\)")


def fab_rules(name: str) -> Path:
    """The .kicad_dru of a fab: a file name in rules/ without its suffix, or a path to one."""
    path = Path(name)
    if path.suffix == ".kicad_dru" and path.is_file():
        return path
    path = FAB_DIR / f"{name}.kicad_dru"
    if path.is_file():
        return path
    known = ", ".join(sorted(p.stem for p in FAB_DIR.glob("*.kicad_dru"))) or "none"
    raise ValueError(f"no fab rule set {name!r}: rules/ holds {known}, or name a .kicad_dru file")


def fab_minimums(text: str) -> dict[str, float]:
    """The board-wide minimums of a .kicad_dru: each rule with no layer and no condition, as the board
    setting it raises (FAB_BOARD_RULES), in mm. Rules that apply to a layer or a condition stay in the
    rule file only."""
    out: dict[str, float] = {}
    for block in re.split(r"(?m)^\(rule\b", text)[1:]:
        if "(layer" in block or "(condition" in block:
            continue
        for kind, value in _DRU_MIN.findall(block):
            if kind in FAB_BOARD_RULES:
                key = FAB_BOARD_RULES[kind]
                out[key] = max(out.get(key, 0.0), float(value))
    return out


_DRU_LAYER = re.compile(r'\(layer\s+"?([\w.]+)"?\s*\)')


def fab_layer_minimums(text: str, constraint: str, copper: list[str]) -> list[tuple[list[str], float]]:
    """The layer rules of a .kicad_dru for one constraint: (the copper layers each names, its minimum
    in mm). `inner` and `outer` are KiCad's own layer sets; a rule with a condition or no layer is
    not one of these."""
    out = []
    for block in re.split(r"(?m)^\(rule\b", text)[1:]:
        m = _DRU_LAYER.search(block)
        if m is None or "(condition" in block:
            continue
        sets = {"inner": copper[1:-1], "outer": [copper[0], copper[-1]]}
        layers = sets.get(m.group(1), [m.group(1)] if m.group(1) in copper else [])
        for kind, value in _DRU_MIN.findall(block):
            if kind == constraint and layers:
                out.append((layers, float(value)))
    return out


# A rule's constraint and the board setting that carries the same minimum, for raising a fab rule
# that stays in the rule file (one with a layer or a condition) to the board's own where that is
# stricter.
RULE_BOARD_KEYS = {
    **FAB_BOARD_RULES,
    "text_thickness": "min_text_thickness",
    "text_height": "min_text_height",
}


def fab_project_rules(text: str, board: dict[str, float]) -> str:
    """A fab's .kicad_dru as a project carries it. In KiCad a custom rule overrides the board's own
    constraints and every net class's: a board-wide rule (no layer, no condition) would put each net
    class's clearance down to the fab's floor and loosen a stricter board minimum (M62). So the
    board-wide rules are dropped here, since board_rules() raises the board's own minimums to them,
    and each rule kept has its minimum raised to the board's own setting where that is stricter."""

    def raised(m: re.Match) -> str:
        key = RULE_BOARD_KEYS.get(m.group(1))
        value = max(float(m.group(2)), float(board.get(key, 0.0))) if key else float(m.group(2))
        return f"(constraint {m.group(1)} (min {value:g}mm))"

    out, i = [], 0
    for start in (m.start() for m in re.finditer(r"(?m)^\(rule\b", text)):
        if start < i:
            continue
        out.append(text[i:start])
        depth, end = 0, start
        for end in range(start, len(text)):  # the rule's closing parenthesis
            depth += {"(": 1, ")": -1}.get(text[end], 0)
            if depth == 0:
                break
        rule = text[start : end + 1]
        if "(layer" in rule or "(condition" in rule:
            out.append(_DRU_MIN.sub(raised, rule))
        else:
            name = re.match(r'\(rule\s+"([^"]*)"', rule)
            mins = ", ".join(f"{FAB_BOARD_RULES.get(k, k)} {v} mm" for k, v in _DRU_MIN.findall(rule))
            out.append(
                f'# "{name.group(1) if name else "?"}" is board-wide: carried as the board\'s own minimum '
                f"({mins}), where it cannot override a net class."
            )
        i = end + 1
    out.append(text[i:])
    return "".join(out)


# A condition of a rule file that names a net class: `A.NetClass == 'HV'`, `B.NetClass != 'Default'`.
_NETCLASS_IS = re.compile(r"NetClass\s*==\s*'([^']+)'")
_NETCLASS_NOT_DEFAULT = re.compile(r"NetClass\s*!=\s*'Default'")


def rule_class_clearances(text: str, classes: list[str]) -> dict[str, tuple[float, str]]:
    """The clearance each net class is held to by a rule of a .kicad_dru with a condition on net
    classes, the largest where several name it, with the rule's name: a class named `== 'X'` in the
    condition, and every class but Default where it says `!= 'Default'`. The Default class is never
    raised (that would hold every net apart), and the rule's layer and the other side of its condition
    are not read: what a board router is handed is stricter than the rule, never looser."""
    out: dict[str, tuple[float, str]] = {}
    for start in (m.start() for m in re.finditer(r"(?m)^\(rule\b", text)):
        depth, end = 0, start
        for end in range(start, len(text)):
            depth += {"(": 1, ")": -1}.get(text[end], 0)
            if depth == 0:
                break
        rule = text[start : end + 1]
        condition = re.search(r'\(condition\s+"([^"]*)"', rule)
        mins = [float(v) for kind, v in _DRU_MIN.findall(rule) if kind == "clearance"]
        if not condition or not mins:
            continue
        named = {c for c in _NETCLASS_IS.findall(condition.group(1)) if c != "Default"}
        if _NETCLASS_NOT_DEFAULT.search(condition.group(1)):
            named |= {c for c in classes if c != "Default"}
        title = re.match(r'\(rule\s+"([^"]*)"', rule)
        for c in sorted(named & set(classes)):
            if max(mins) > out.get(c, (0.0, ""))[0]:
                out[c] = (max(mins), title.group(1) if title else "?")
    return out


# The last line of a project's rule file: who copied it, and from which source. Before 2026-11-19 it
# said "the workcenter", the product's older name (tools/legend.py fab_named reads both).
RULE_HEADER = re.compile(
    r"# Copied by (?:Via|the workcenter) from (\S+\.kicad_dru) \(Design\.fab\); "
    r"edit the source, not this file\."
)


def rule_file_changes(kept: str, written: str) -> list[int]:
    """The 1-based numbers of the lines where a project's rule file differs from the one the design
    writes, besides its header's wording: a header line differs only when the copier's name does, and
    the two name the same source. Lines one file has and the other lacks are counted as differing."""
    old, new = kept.split("\n"), written.split("\n")
    changed = []
    for i in range(max(len(old), len(new))):
        a = old[i] if i < len(old) else None
        b = new[i] if i < len(new) else None
        if a == b:
            continue
        ma = RULE_HEADER.fullmatch(a) if a is not None else None
        mb = RULE_HEADER.fullmatch(b) if b is not None else None
        if ma and mb and ma.group(1) == mb.group(1):
            continue
        changed.append(i + 1)
    return changed


def _inside_polygon(x: float, y: float, poly: list[tuple[float, float]]) -> bool:
    """Even-odd point-in-polygon test."""
    inside = False
    for (x1, y1), (x2, y2) in zip(poly, poly[1:] + poly[:1], strict=True):
        if (y1 > y) != (y2 > y) and x < x1 + (y - y1) * (x2 - x1) / (y2 - y1):
            inside = not inside
    return inside


def _seg_dist(p: tuple[float, float], a: tuple[float, float], b: tuple[float, float]) -> float:
    """Distance from point p to segment ab."""
    (px, py), (ax, ay), (bx, by) = p, a, b
    dx, dy = bx - ax, by - ay
    if dx == dy == 0:
        return math.hypot(px - ax, py - ay)
    u = max(0.0, min(1.0, ((px - ax) * dx + (py - ay) * dy) / (dx * dx + dy * dy)))
    return math.hypot(px - (ax + u * dx), py - (ay + u * dy))


def _segments_cross(a, b, c, d) -> bool:
    """True when segment ab meets segment cd (touching counts)."""

    def side(p, q, r) -> float:
        return (q[0] - p[0]) * (r[1] - p[1]) - (q[1] - p[1]) * (r[0] - p[0])

    if side(c, d, a) * side(c, d, b) < 0 and side(a, b, c) * side(a, b, d) < 0:
        return True
    return min(_seg_dist(a, c, d), _seg_dist(b, c, d), _seg_dist(c, a, b), _seg_dist(d, a, b)) < 1e-9


def _segs_dist(a, b, c, d) -> float:
    """The distance between segments a-b and c-d, 0 where they cross."""
    if _segments_cross(a, b, c, d):
        return 0.0
    return min(_seg_dist(a, c, d), _seg_dist(b, c, d), _seg_dist(c, a, b), _seg_dist(d, a, b))


def _seg_polygon_dist(a, b, poly: list[tuple[float, float]]) -> float:
    """The distance from segment a-b to a polygon's area, 0 where it enters it."""
    if _inside_polygon(a[0], a[1], poly) or _inside_polygon(b[0], b[1], poly):
        return 0.0
    return min(_segs_dist(a, b, p, q) for p, q in zip(poly, poly[1:] + poly[:1], strict=True))


def _polygon_meets_box(poly: list[tuple[float, float]], box: tuple[float, float, float, float]) -> bool:
    """True when polygon `poly` and the box (x1, y1, x2, y2) overlap: one holds a corner of the other,
    or their edges cross."""
    x1, y1, x2, y2 = box
    corners = [(x1, y1), (x2, y1), (x2, y2), (x1, y2)]
    if any(_inside_polygon(x, y, poly) for x, y in corners):
        return True
    if any(x1 <= x <= x2 and y1 <= y <= y2 for x, y in poly):
        return True
    edges = list(zip(poly, poly[1:] + poly[:1], strict=True))
    sides = list(zip(corners, corners[1:] + corners[:1], strict=True))
    return any(_segments_cross(a, b, c, d) for a, b in edges for c, d in sides)


# A value KiCad reads as a number when it writes the R, C or L line of a part that has no Sim field:
# 10k, 4.7uF, 1e3, 4k7, 0R1, 1Meg. Narrower than KiCad's own reading on purpose: each form here was
# seen to come out as a number from KiCad 10.0.8. `10k 1%`, `100nF/50V`, `10kOhm`, `R47` and `DNP` go
# into the netlist as written, and `10µ` leaves a line with no nodes.
PLAIN_VALUE_RE = re.compile(
    r"(?:\d+(?:[.,]\d+)?|\.\d+)(?:[eE][-+]?\d+)? ?(?:[fpnumkKMGT]|[Mm]eg|MEG)?[RFH]?|\d+[pnumkKMR]\d*[1-9]"
)
# The terminals KiCad names for a `.model` of each type, as a Sim.Pins map writes them. A MOSFET
# model of ngspice's levels has 4: with the bulk left out KiCad writes a node of its own for it
# (`NC-Q1-0`), which floats.
MODEL_TERMINALS = {
    "d": ("A", "K"),
    "npn": ("C", "B", "E"),
    "pnp": ("C", "B", "E"),
    "nmos": ("D", "G", "S", "B"),
    "pmos": ("D", "G", "S", "B"),
    "vdmos": ("D", "G", "S"),
    "njf": ("D", "G", "S"),
    "pjf": ("D", "G", "S"),
}


def spice_models(text: str) -> dict[str, tuple[str, list[str]]]:
    """Each `.subckt` and `.model` a SPICE library defines, by its name in lower case: `("subckt",
    nodes)` or `("model", [type])`. Continuation lines are joined. A subcircuit's nodes end at
    `params:` or at the first `name=value`."""
    lines: list[str] = []
    for raw in text.splitlines():
        line = re.split(r";| \$", raw, maxsplit=1)[0].rstrip()
        if line.lstrip().startswith("+") and lines:
            lines[-1] += " " + line.lstrip()[1:]
        elif line.strip() and not line.lstrip().startswith("*"):
            lines.append(line.strip())
    found: dict[str, tuple[str, list[str]]] = {}
    for line in lines:
        words = line.replace("(", " ( ").split()
        kind = words[0].lower()
        if kind == ".subckt" and len(words) > 1:
            nodes = []
            for word in words[2:]:
                if "=" in word or word.lower() == "params:":
                    break
                nodes.append(word)
            found.setdefault(words[1].lower(), ("subckt", nodes))
        elif kind == ".model" and len(words) > 2:
            found.setdefault(words[1].lower(), ("model", [words[2].lower()]))
    return found


def spice_library_text(path: Path, seen: set[Path] | None = None) -> str:
    """A SPICE library's text with the text of each file it includes after it (`.include file`,
    `.inc file`, `.lib file` with no section), found from the including file's folder. A model a
    library takes from another file is then found where KiCad finds it."""
    seen = set() if seen is None else seen
    path = path.resolve()
    if path in seen or not path.is_file():
        return ""
    seen.add(path)
    text = path.read_text(encoding="utf-8", errors="replace")
    more = []
    for line in text.splitlines():
        words = line.split()
        if len(words) == 2 and words[0].lower() in (".include", ".inc", ".lib"):
            more.append(spice_library_text(path.parent / words[1].strip("\"'"), seen))
    return "\n".join([text, *more])


@dataclass
class Part:
    ref: str
    symbol: Symbol
    value: str
    footprint: Footprint | None
    sch_at: tuple[float, float]
    pcb_at: tuple[float, float] | None = None
    pcb_rot: float = 0.0
    pcb_layer: str = "F.Cu"
    nets: dict[str, str] = field(default_factory=dict)  # pin number -> net name
    descr: str = ""
    datasheet: str = ""
    stub: float = 2.54  # schematic stub wire length
    hide_ref: bool = False  # hide the reference designator on the board silkscreen
    zone_connect: int | None = (
        None  # how zones meet this part's pads: None inherit, 0 none, 1 thermal, 2 solid
    )
    models: list[dict] = field(default_factory=list)  # extra 3D bodies, see Design.model()
    # How far other nets' copper keeps from a bonded mounting hole's pad, where that is over the net's own
    # clearance (mounting_hole()). 1 number for every layer: KiCad has no pad clearance by layer.
    pad_room: float = 0.0
    sch_rot: int = (
        0  # the symbol's angle on the sheet, 0, 90, 180 or 270, counter-clockwise as KiCad shows it
    )

    @property
    def on_board(self) -> bool:
        return self.footprint is not None

    @property
    def in_bom(self) -> bool:
        """Follow the footprint: a test point or fiducial is excluded from the BOM in its library footprint."""
        if self.footprint is None:
            return False
        attr = child(self.footprint.node, "attr")
        return not (attr and "exclude_from_bom" in atoms(attr))

    def unconnected_net(self, pin: Pin) -> str:
        """KiCad's name for the net of a pin with no connection: unconnected-(REF-PINNAME-PadN)."""
        return f"unconnected-({self.ref}-{pin.name.replace('/', '{slash}')}-Pad{pin.number})"


# A drilled pad's kind as the hole check names it (tools/holes.py).
HOLE_KINDS = {"np_thru_hole": "bare", "thru_hole": "plated"}


@dataclass
class PadBox:
    """A placed pad's copper on one layer, in board coordinates."""

    ref: str
    net: str  # pcb net name, "" for a pad with no net
    x1: float
    y1: float
    x2: float
    y2: float
    layer: str
    kind: str  # smd | thru_hole | np_thru_hole
    drill: float
    number: str = ""
    shape: str = ""  # the footprint's pad shape; a circle is measured as one, not as its box


@dataclass
class Design:
    name: str
    # Every UUID in the generated files is uuid5(namespace, key): a design writes the same bytes each
    # time, and 2 designs with their own namespaces share no UUID. Required: None is the default only so
    # that a design without one gets __post_init__'s message, which says what to write, and not Python's.
    namespace: uuid.UUID | None = None
    parts: list[Part] = field(default_factory=list)
    power_nets: dict[str, str] = field(
        default_factory=dict
    )  # net name -> power symbol name (e.g. GND -> GND)
    flagged_nets: list[str] = field(default_factory=list)  # nets that get a PWR_FLAG
    # The schematic: False writes a stub and a net label on every pin; True draws wires between the
    # pins of each net round the parts (SchRouter) and keeps labels for the nets in sch_label_nets,
    # one-pin nets, and a pin no wire can reach. Wiring needs every pin on the 1.27 mm grid.
    sch_wires: bool = False
    sch_label_nets: tuple[str, ...] = ()
    sheet: str = "A3"  # paper: A4, A3, A2, A1 or A0 (a processor with a thousand pins and its slots)
    outline: tuple[float, float, float, float] = (100.0, 100.0, 125.0, 120.0)
    track_width: float = 0.25
    clearance: float = 0.2
    edge_clearance: float = 0.3
    # Rounded board corners: one radius for all four (0 a rectangle, half the short side a stadium),
    # or four, (top-left, top-right, bottom-right, bottom-left), to round one end and square the other.
    corner_radius: float | tuple[float, float, float, float] = 0.0
    # Rectangles cut through the board, (x1, y1, x2, y2): a slot that lengthens the way along the face
    # between 2 nets (tools/creepage.py). The router does not see them: place no track across one.
    cutouts: list[tuple[float, float, float, float]] = field(default_factory=list)
    thickness: float = 1.6  # the finished board, mm; any other value writes a stackup on two layers too
    # The solder mask's colour, the legend's colour and the pads' finish: a colour is one of COLOURS or
    # "#RRGGBBAA", a finish one of FINISHES. Each goes into the board's stackup, where the 3D renders
    # and the fab's job file read it, and any of the 3 writes a stackup on two layers too. A design
    # that names none writes the board it wrote before.
    mask_color: str = ""
    silk_color: str = ""
    copper_finish: str = ""
    footprint_dirs: dict[str, Path] = field(
        default_factory=dict
    )  # project footprint libraries: name -> .pretty
    symbol_dirs: dict[str, Path] = field(default_factory=dict)  # project symbol libraries: name -> .kicad_sym
    via_size: float = 0.6
    via_drill: float = 0.3
    # Copper layers, an even count: F.Cu, In1.Cu .. In(n-2).Cu, B.Cu. Set it first: track, zone and
    # keepout check their layer against it.
    copper_layers: int = 2
    # Inner layers given whole to pours (a ground plane): no track goes there and the router never sees
    # them; its through vias still pass, and KiCad clears each other-net via when it fills the plane.
    plane_layers: tuple[str, ...] = ()
    # name -> {"width", "clearance", "via", "via_drill", "nets": [...], "route"?} for nets that need more
    # copper or more room, or that the design routes by hand (net_class())
    net_classes: dict[str, dict] = field(default_factory=dict)
    title: str = ""
    segments: list[tuple[str, tuple[float, float], tuple[float, float], float, str]] = field(
        default_factory=list
    )
    vias: list[tuple[str, tuple[float, float], float, float]] = field(
        default_factory=list
    )  # net, at, size, drill
    texts: list[tuple[str, float, float, str, float, float]] = field(
        default_factory=list
    )  # text, x, y, layer, size, thickness
    rules: dict[str, float] = field(default_factory=dict)  # overrides for board.design_settings.rules
    # The fab the board is made for: a rule set in rules/ (or a .kicad_dru path) written into the project
    # as <name>.kicad_dru, its board-wide minimums laid over the board's own (rules/README.md).
    fab: str = ""
    # The legend (tools/legend.py): True places every designator round its part, the same on every run;
    # `designators` holds those a design fixes by hand (designator()). Off by default, so boards made
    # before the placer write the bytes they wrote. `legend_notes` names each designator the placer moved
    # to the Fab layer.
    place_designators: bool = False
    designators: dict[str, tuple[float, float, float]] = field(default_factory=dict)
    legend_notes: list[str] = field(default_factory=list)
    # The report of tools/placer.py's place(), for a design that places its parts by rules: the count
    # placed, each rule that does not hold (`problems`), the airwire and the time. Empty for every other.
    placement: dict = field(default_factory=dict)
    # The locks load_design() kept (tools/layoutlock.py): the file, the parts, the nets, the notes. Empty
    # for a design with no lock file beside it.
    locks: dict = field(default_factory=dict)
    zones: list[dict] = field(default_factory=list)  # copper pours, see zone()
    keepouts: list[dict] = field(default_factory=list)  # areas no track, via or part enters, see keepout()
    # Each mounting hole's entry of mounting.json, by its reference (mounting_hole()); write() writes the file.
    mounting: dict[str, dict] = field(default_factory=dict)
    # The other keys of mounting.json, as the file takes them: `barriers` and `bodies`
    # (tools/isolation.py). write() puts them beside the holes; the DRC gate measures them.
    isolation: dict[str, dict] = field(default_factory=dict)
    # What hold_mounting() worked out for each: its room by layer, the room the design asked, its entry.
    mounting_room: dict[str, dict] = field(default_factory=dict)
    # The fab the hole check holds the board to where that is not `fab`: a board read from its file, whose
    # rule file is a copy of a fab's (tools/boardroute.py).
    hole_fab: str = ""
    islands: list[list[str]] = field(default_factory=list)  # pads cut off from their pour, set by write()
    filled: dict = field(default_factory=dict)  # the DRC report of the last zone fill write() ran
    # Nets taken as held at a level though nothing on this board holds them, each with the reason: an
    # internal pull in a datasheet, a pull on the other board of a joint (undefined_inputs()).
    defined_nets: dict[str, str] = field(default_factory=dict)
    # Fail `workcenter design` on a control input that can float (undefined_inputs()); off by default so
    # boards made before the check regenerate as they were.
    check_pulls: bool = False
    # How each part simulates (sim()), the parts left out of the simulation with the reason (no_sim()),
    # and SPICE lines the schematic carries as text (`.param V_out=3.1`). KiCad writes them into the
    # netlist it exports (`kicad-cli sch export netlist --format spice`). A design that names none of
    # the three writes the schematic and the project it wrote before.
    sims: dict[str, dict] = field(default_factory=dict)
    not_simulated: dict[str, str] = field(default_factory=dict)
    sim_directives: list[str] = field(default_factory=list)
    # Fail `workcenter design` on a part with neither a sim() nor a no_sim() (sim_problems()); off by
    # default so boards made before the check regenerate as they were.
    check_sim: bool = False
    # Each via write() adds through a pour's island after routing, with the island it ties, so a via
    # that moves between two runs can be traced to the pads it serves (stitch_zones()).
    stitches: list[dict] = field(default_factory=list)
    # Text files write() puts beside the project, by their path under it: a block's deck, ratings.json and
    # parts.csv (tools/blocks.py). A design that names none writes what it wrote before.
    files: dict[str, str] = field(default_factory=dict)
    _holes_cache: tuple | None = field(default=None, repr=False)
    _fab_cache: tuple | None = field(default=None, repr=False)
    _symcache: dict[str, Symbol] = field(default_factory=dict, repr=False)
    _fpcache: dict[str, Footprint] = field(default_factory=dict, repr=False)

    # ---- construction

    def __post_init__(self) -> None:
        if not isinstance(self.namespace, uuid.UUID):
            raise TypeError(
                f"Design({self.name!r}): namespace is {self.namespace!r}, not a uuid.UUID. Write "
                f'Design({quote(str(self.name))}, uuid.UUID("{uuid.uuid4()}")) after `import uuid`. That UUID '
                "is new; keep it, since every UUID in the generated files comes from it."
            )

    def uid(self, key: str) -> Q:
        return uid(self.namespace, key)

    def symbol(self, lib_id: str) -> Symbol:
        if lib_id not in self._symcache:
            lib, _, name = lib_id.partition(":")
            path = Path(self.symbol_dirs[lib]) if lib in self.symbol_dirs else SYMBOL_DIR / f"{lib}.kicad_sym"
            if not path.is_file():
                raise LibraryLacks(
                    f"no symbol library {lib} ({hostos.shell_word(str(path))}); a project's own library is "
                    "named in d.symbol_dirs"
                )
            try:
                self._symcache[lib_id] = load_symbol(lib_id, self.symbol_dirs)
            except KeyError:
                raise LibraryLacks(
                    f"{path.name} has no symbol {name}; `python3 tools/kicadgen.py pins {lib}:<name>` reads "
                    "one that is there"
                ) from None
        return self._symcache[lib_id]

    def fp(self, lib_id: str) -> Footprint:
        if lib_id not in self._fpcache:
            lib, _, name = lib_id.partition(":")
            base = (
                Path(self.footprint_dirs[lib])
                if lib in self.footprint_dirs
                else FOOTPRINT_DIR / f"{lib}.pretty"
            )
            if not (base / f"{name}.kicad_mod").is_file():
                raise LibraryLacks(
                    f"no footprint {name} in {hostos.shell_word(str(base))}; `python3 tools/kicadgen.py "
                    f"footprint {lib}:<name>` reads one that is there"
                )
            self._fpcache[lib_id] = load_footprint(lib_id, self.footprint_dirs)
        return self._fpcache[lib_id]

    def add(
        self,
        ref: str,
        lib_id: str,
        value: str,
        footprint: str | None,
        sch_at: tuple[float, float],
        nets: dict[str, str],
        pcb_at: tuple[float, float] | None = None,
        pcb_rot: float = 0.0,
        descr: str = "",
        datasheet: str = "~",
        stub: float = 2.54,
        pcb_layer: str = "F.Cu",
        zone_connect: int | None = None,
        sch_rot: int = 0,
    ) -> Part:
        if sch_rot not in (0, 90, 180, 270):
            raise ValueError(f"{ref}: sch_rot must be 0, 90, 180 or 270, not {sch_rot!r}")
        # 2 blocks with their default references both added U1: the design held 2 parts under 1 (M359).
        held = next((p for p in self.parts if p.ref == ref), None)
        if held is not None:
            raise ValueError(
                f"{ref}: the design holds {ref} already ({held.value}, {held.symbol.lib_id}): 2 parts cannot "
                "share a reference; give a block's parts their own with refs="
            )
        try:
            sym = self.symbol(lib_id)
            fpo = self.fp(footprint) if footprint else None
        except LibraryLacks as exc:
            raise LibraryLacks(f"{ref}: {exc}") from None
        for pin_no in nets:
            sym.pin(pin_no)  # raises on a typo
        if fpo is not None:
            pad_numbers = {p.number for p in fpo.pads}
            for pin_no in nets:
                if pin_no not in pad_numbers:
                    raise KeyError(f"{ref}: pin {pin_no} has no pad in {footprint}")
        if pcb_layer not in ("F.Cu", "B.Cu"):
            raise ValueError(f"{ref}: pcb_layer must be F.Cu or B.Cu, not {pcb_layer!r}")
        if zone_connect not in (None, 0, 1, 2):
            raise ValueError(f"{ref}: zone_connect must be None, 0, 1 or 2, not {zone_connect!r}")
        part = Part(
            ref, sym, value, fpo, sch_at, pcb_at, pcb_rot, pcb_layer, dict(nets), descr, datasheet, stub
        )
        part.zone_connect = zone_connect
        part.sch_rot = sch_rot
        if LOCKS is not None:  # layout-lock: a part whose place was accepted stands there (layoutlock.py)
            LOCKS.added(part)
        self.parts.append(part)
        decisions.added(part)
        return part

    def model(
        self,
        ref: str,
        path: str,
        offset: tuple[float, float, float] = (0.0, 0.0, 0.0),
        scale: tuple[float, float, float] = (1.0, 1.0, 1.0),
        rotate: tuple[float, float, float] = (0.0, 0.0, 0.0),
        replace: bool = False,
    ) -> None:
        """Attach a 3D body to a part's footprint, for the renders and the STEP export.

        `path` is what KiCad resolves: `${KIPRJMOD}/models/x.wrl` for a file kept with the project,
        `${KICAD10_3DMODEL_DIR}/...` for a library body. `replace` drops the library's own model.
        A `.wrl` body is in 0.1 inch units (KiCad scales VRML by 2.54); `tools/wrlgen.py` writes them.
        """
        part = next((p for p in self.parts if p.ref == ref), None)
        if part is None:
            raise KeyError(f"{ref}: no such part")
        part.models.append(
            {
                "path": path,
                "offset": tuple(offset),
                "scale": tuple(scale),
                "rotate": tuple(rotate),
                "replace": replace,
            }
        )

    def sim(
        self,
        ref: str,
        library: str = "",
        name: str = "",
        pins: dict[str, str | None] | None = None,
        params: str = "",
        device: str = "",
        kind: str = "",
    ) -> None:
        """How a part simulates, written as KiCad's Sim fields on its symbol.

        A subcircuit or a `.model` in a file: `library` is the file's path from the design's folder
        (KiCad reads a relative path from the project's folder), `name` the `.subckt` or `.model` in
        it, `params` its parameters (`"vref=1.242 tpd=4u"`). `pins` maps every pin number of the
        symbol to the model's node, or to None for a pin the model has no node for:
        `{"1": "IN", "2": "GND", "3": "EN", "4": None, "5": "OUT"}`. A `.model`'s nodes are KiCad's
        names for its terminals (MODEL_TERMINALS): `{"1": "G", "2": "S", "3": "D"}`.

        A part with no file: `device` is KiCad's device (`"R"`, `"C"`, `"L"`, `"D"`, `"NPN"`), `kind`
        its model type where the device has several (`"GUMMELPOON"`), `params` its values
        (`"r=0.13"`). A 2-pin R, C or L needs no `pins`.

        sim_problems() checks the map against the symbol and the file. KiCad binds a pin the map leaves
        out by its position and says nothing, so no map is taken on trust."""
        if not any(p.ref == ref for p in self.parts):
            raise KeyError(f"{ref}: no such part")
        self.sims[ref] = {
            "library": library,
            "name": name,
            # pin numbers and nodes are text to KiCad: `{1: "IN"}` means `{"1": "IN"}`
            "pins": None
            if pins is None
            else {str(n): None if node is None else str(node) for n, node in pins.items()},
            "params": params,
            "device": device,
            "kind": kind,
        }

    def no_sim(self, ref: str, reason: str) -> None:
        """Leave a part out of the simulation (`exclude_from_sim yes` on its symbol), with the reason:
        a connector, a test point, a part the decks stand in for."""
        if not any(p.ref == ref for p in self.parts):
            raise KeyError(f"{ref}: no such part")
        self.not_simulated[ref] = reason

    # ---- outline

    def _corner_radii(self) -> tuple[float, float, float, float]:
        """The four corner radii (top-left, top-right, bottom-right, bottom-left), checked.

        One number rounds every corner alike: at most half the short side (a stadium). Four give
        each corner its own: none negative, and the two on any side together no longer than it.
        """
        x1, y1, x2, y2 = self.outline
        w, h = x2 - x1, y2 - y1
        r = self.corner_radius
        if isinstance(r, (int, float)):
            if r < 0 or r > min(w, h) / 2 + 1e-9:
                raise ValueError(f"corner_radius {r} must be between 0 and half the board's short side")
            return (float(r),) * 4
        radii = tuple(float(v) for v in r)
        if len(radii) != 4:
            raise ValueError(
                f"corner_radius takes one radius or four (top-left, top-right, bottom-right, bottom-left), not {r!r}"
            )
        tl, tr, br, bl = radii
        sides = (("top", tl + tr, w), ("right", tr + br, h), ("bottom", br + bl, w), ("left", bl + tl, h))
        if min(radii) < 0 or any(both > side + 1e-9 for _, both, side in sides):
            long = [name for name, both, side in sides if both > side + 1e-9]
            raise ValueError(
                f"corner_radius {r!r}: radii must not be negative, and the two on a side must fit along it"
                + (f" (too long: {', '.join(long)})" if long else "")
            )
        return radii  # type: ignore[return-value]

    def copper_names(self) -> list[str]:
        """The copper layers, top to bottom."""
        n = self.copper_layers
        if n < 2 or n > 32 or n % 2:
            raise ValueError(f"copper_layers must be an even count from 2 to 32, not {n!r}")
        return ["F.Cu", *[f"In{i}.Cu" for i in range(1, n - 1)], "B.Cu"]

    def routing_layers(self) -> list[str]:
        """The copper layers tracks may use, top to bottom: every layer but the plane layers."""
        names = self.copper_names()
        for layer in self.plane_layers:
            if layer not in names[1:-1]:
                raise ValueError(f"plane layer {layer!r} must be an inner layer of this board: {names[1:-1]}")
        return [layer for layer in names if layer not in self.plane_layers]

    def _check_layer(self, what: str, layer: str, routing: bool = False) -> None:
        names = self.routing_layers() if routing else self.copper_names()
        if layer not in names:
            raise ValueError(f"{what} layer must be one of {', '.join(names)}, not {layer!r}")

    def outline_polygon(self, inset: float = 0.0, n: int = 8) -> list[tuple[float, float]]:
        """The board outline shrunk by `inset`, clockwise; a rounded corner becomes `n` segments.

        A stadium (radius half the short side) has no straight ends: the arcs meet, and the point
        they share is listed once. A square corner is one point.
        """
        x1, y1, x2, y2 = self.outline
        x1, y1, x2, y2 = x1 + inset, y1 + inset, x2 - inset, y2 - inset
        tl, tr, br, bl = (max(0.0, r - inset) for r in self._corner_radii())
        corners = [  # clockwise from the top right, as (centre, start angle, radius)
            ((x2 - tr, y1 + tr), -90.0, tr),
            ((x2 - br, y2 - br), 0.0, br),
            ((x1 + bl, y2 - bl), 90.0, bl),
            ((x1 + tl, y1 + tl), 180.0, tl),
        ]
        pts: list[tuple[float, float]] = []
        for (cx, cy), a0, r in corners:
            for i in range(n + 1 if r > 0 else 1):
                a = math.radians(a0 + 90.0 * i / n)
                pt = (round(cx + r * math.cos(a), 4), round(cy + r * math.sin(a), 4)) if r > 0 else (cx, cy)
                if not pts or math.hypot(pt[0] - pts[-1][0], pt[1] - pts[-1][1]) > 1e-6:
                    pts.append(pt)
        if len(pts) > 1 and math.hypot(pts[0][0] - pts[-1][0], pts[0][1] - pts[-1][1]) <= 1e-6:
            pts.pop()
        return pts

    def inside_outline(self, x: float, y: float, margin: float = 0.0) -> bool:
        """Is (x, y) at least `margin` inside the board edge, rounded corners included?"""
        x1, y1, x2, y2 = self.outline
        if not (x1 + margin <= x <= x2 - margin and y1 + margin <= y <= y2 - margin):
            return False
        tl, tr, br, bl = self._corner_radii()
        for r, left, top in ((tl, True, True), (tr, False, True), (br, False, False), (bl, True, False)):
            if r - margin <= 0:
                continue  # a square corner: the inset rectangle above already decided
            cx = x1 + r if left else x2 - r
            cy = y1 + r if top else y2 - r
            in_corner = (x < cx if left else x > cx) and (y < cy if top else y > cy)
            if in_corner and math.hypot(x - cx, y - cy) > r - margin:
                return False
        return True

    def _edge_cuts(self, ns: uuid.UUID) -> list[Node]:
        """The Edge.Cuts graphics: one rectangle, or lines and an arc per round corner.

        A stadium drops the two lines that would have no length; a square corner has no arc.
        """
        x1, y1, x2, y2 = self.outline
        tl, tr, br, bl = self._corner_radii()

        def stroke() -> Node:
            return ["stroke", ["width", "0.1"], ["type", "default"]]

        if max(tl, tr, br, bl) <= 0:
            return [
                [
                    "gr_rect",
                    ["start", fmt(x1), fmt(y1)],
                    ["end", fmt(x2), fmt(y2)],
                    stroke(),
                    ["fill", "no"],
                    ["layer", Q("Edge.Cuts")],
                    ["uuid", uid(ns, "edge")],
                ]
            ]

        def k(r: float) -> float:  # an arc's midpoint sits this far in from both edges
            return r - r / math.sqrt(2.0)

        lines = [
            ((x1 + tl, y1), (x2 - tr, y1)),
            ((x2, y1 + tr), (x2, y2 - br)),
            ((x2 - br, y2), (x1 + bl, y2)),
            ((x1, y2 - bl), (x1, y1 + tl)),
        ]
        arcs = [  # numbered as before per-corner radii, so a uniform radius keeps its uuids
            (tr, (x2 - tr, y1), (x2 - k(tr), y1 + k(tr)), (x2, y1 + tr)),
            (br, (x2, y2 - br), (x2 - k(br), y2 - k(br)), (x2 - br, y2)),
            (bl, (x1 + bl, y2), (x1 + k(bl), y2 - k(bl)), (x1, y2 - bl)),
            (tl, (x1, y1 + tl), (x1 + k(tl), y1 + k(tl)), (x1 + tl, y1)),
        ]
        out: list[Node] = []
        for i, ((sx, sy), (ex, ey)) in enumerate(lines):
            if math.hypot(ex - sx, ey - sy) < 1e-6:
                continue  # a stadium's end: the two arcs meet here
            out.append(
                [
                    "gr_line",
                    ["start", fmt(sx), fmt(sy)],
                    ["end", fmt(ex), fmt(ey)],
                    stroke(),
                    ["layer", Q("Edge.Cuts")],
                    ["uuid", uid(ns, f"edge/line/{i}")],
                ]
            )
        for i, (r, (sx, sy), (mx, my), (ex, ey)) in enumerate(arcs):
            if r <= 0:
                continue  # a square corner: the two lines meet here
            out.append(
                [
                    "gr_arc",
                    ["start", fmt(sx), fmt(sy)],
                    ["mid", fmt(mx), fmt(my)],
                    ["end", fmt(ex), fmt(ey)],
                    stroke(),
                    ["layer", Q("Edge.Cuts")],
                    ["uuid", uid(ns, f"edge/arc/{i}")],
                ]
            )
        return out

    # ---- nets

    def net_names(self) -> list[str]:
        names: list[str] = []
        for p in self.parts:
            for n in p.nets.values():
                if n not in names:
                    names.append(n)
        return names

    def pcb_net_name(self, name: str) -> str:
        """Power nets are global; signal nets are local labels on the root sheet."""
        return name if name in self.power_nets else f"/{name}"

    def check_power_nets(self) -> None:
        """Raise on a `power_nets` or a `flagged_nets` the schematic writer cannot read, with what to
        write. The writer would stop on it with a bare TypeError or KeyError, and only after the route."""
        nets, flagged = self.power_nets, self.flagged_nets
        # An empty list or tuple names no net and reads as an empty dict everywhere: it stays allowed.
        if nets and not isinstance(nets, dict):
            listed = isinstance(nets, (list, tuple, set, frozenset))
            names = [n for n in nets if isinstance(n, str)] if listed else []
            if isinstance(nets, (set, frozenset)):
                names.sort()  # a set has no order of its own
            example = ", ".join(f"{quote(n)}: {quote(n)}" for n in names or ("GND", "VCC"))
            raise TypeError(
                f"power_nets is a {type(nets).__name__}, not a dict. Write d.power_nets = {{{example}}}: each "
                "power net, then the symbol of KiCad's power library that draws it."
            )
        if flagged and isinstance(flagged, str):
            raise TypeError(
                f"flagged_nets is the str {flagged!r}, not a list. Write d.flagged_nets = [{quote(flagged)}]."
            )
        missing = [n for n in flagged if n not in nets]
        if missing:
            first = quote(str(missing[0]))
            raise ValueError(
                f"flagged_nets names {', '.join(map(repr, missing))}, and power_nets does not. A PWR_FLAG stands "
                f"on a power symbol: write d.power_nets[{first}] = {first} (the net, then the symbol of KiCad's "
                "power library that draws it), or take the net out of flagged_nets."
            )
        # Each net's symbol, looked up now: the schematic writer met a missing one after the route (M358).
        for net in nets or {}:
            self._power_symbol(net)

    def _power_symbol(self, net: str) -> Symbol:
        """The symbol that draws the power net `net`: the one `power_nets` names, from the power library."""
        name = self.power_nets[net]
        try:
            return self.symbol(f"{POWER_LIB}:{name}")
        except KeyError:
            raise ValueError(
                f"power_nets[{net!r}] is {name!r}, and KiCad's power library has no symbol of that name. Write "
                f'one it has, as d.power_nets[{quote(net)}] = "VCC": GND, VCC, VDD, VBUS, +3V3, +5V and +BATT '
                f"are there, and `python3 tools/kicadgen.py pins {POWER_LIB}:VCC` prints a symbol that is."
            ) from None

    def unconnected_nets(self) -> dict[tuple[str, str], str]:
        """(ref, pad number) -> unconnected-(...) net for every board pin the schematic leaves open."""
        out: dict[tuple[str, str], str] = {}
        for part in self.parts:
            if not part.on_board or part.footprint is None:
                continue
            pad_numbers = {p.number for p in part.footprint.pads}
            for pin in part.symbol.pins:
                if pin.number and pin.number not in part.nets and pin.number in pad_numbers:
                    out[(part.ref, pin.number)] = part.unconnected_net(pin)
        return out

    def net_ids(self) -> dict[str, int]:
        ids = {self.pcb_net_name(n): i + 1 for i, n in enumerate(self.net_names())}
        for name in self.unconnected_nets().values():
            ids.setdefault(name, len(ids) + 1)
        return ids

    def bare_connections(self) -> int:
        """The pad-to-pad connections of a board that holds copper for none of them, else 0.

        A net counts when the router gets it (2 or more pins on placed parts, as dsn() lists them) and
        no pour carries it. With a track or a via on any such net the answer is 0: only the DRC can
        then say what is joined."""
        poured = {self.pcb_net_name(z["net"]) for z in self.zones}
        pins: dict[str, int] = {}
        for part in self.parts:
            if part.on_board and part.pcb_at and part.footprint:
                for net in part.nets.values():
                    name = self.pcb_net_name(net)
                    pins[name] = pins.get(name, 0) + 1
        needed = {name: n for name, n in pins.items() if n >= 2 and name not in poured}
        if any(item[0] in needed for item in (*self.segments, *self.vias)):
            return 0
        return sum(n - 1 for n in needed.values())

    def route_load(self) -> int:
        """How much a router is asked: the pad-to-pad connections of the nets it must join from nothing
        (2 or more pins on placed parts, no pour, not of a hand class, no track or via drawn on the
        net). `design --route --router auto` picks the router by it."""
        skip = {self.pcb_net_name(z["net"]) for z in self.zones}
        skip |= {self.pcb_net_name(n) for c in self.hand_classes() for n in self.net_classes[c]["nets"]}
        skip |= {item[0] for item in (*self.segments, *self.vias)}
        pins: dict[str, int] = {}
        for part in self.parts:
            if part.on_board and part.pcb_at and part.footprint:
                for net in part.nets.values():
                    name = self.pcb_net_name(net)
                    pins[name] = pins.get(name, 0) + 1
        return sum(n - 1 for name, n in pins.items() if n >= 2 and name not in skip)

    def designator(self, ref: str, x: float, y: float, angle: float = 0.0) -> None:
        """Fix a part's designator by hand: its centre at (x, y) on the board, at `angle`. The placer
        (place_designators) leaves it there, and `workcenter drc` still judges it."""
        self.designators[ref] = (float(x), float(y), float(angle))

    def text(
        self,
        text: str,
        x: float,
        y: float,
        layer: str = "F.SilkS",
        size: float = 0.8,
        thickness: float = 0.12,
    ) -> None:
        """Free text on the board, e.g. a contact label on the silkscreen. Centered on (x, y)."""
        self.texts.append((text, x, y, layer, size, thickness))

    def track(
        self, net: str, points: list[tuple[float, float]], layer: str = "F.Cu", width: float | None = None
    ) -> None:
        """Pre-route a net by hand: a polyline on one layer. The router keeps it and routes around it."""
        self._check_layer("track", layer, routing=True)
        pcb_net = self.pcb_net_name(net)
        w = self.class_of(pcb_net)["width"] if width is None else width
        decisions.track(pcb_net, w)
        for a, b in zip(points, points[1:], strict=False):
            self.segments.append((pcb_net, (float(a[0]), float(a[1])), (float(b[0]), float(b[1])), w, layer))

    def via(
        self, net: str, x: float, y: float, size: float | None = None, drill: float | None = None
    ) -> None:
        """Place a via by hand, e.g. a ground stitch; the router keeps it."""
        pcb_net = self.pcb_net_name(net)
        spec = self.class_of(pcb_net)
        decisions.via(pcb_net, (float(x), float(y)))
        self.vias.append(
            (
                pcb_net,
                (float(x), float(y)),
                spec["via"] if size is None else size,
                spec["via_drill"] if drill is None else drill,
            )
        )

    def pad_box(self, ref: str, number: str, layer: str | None = None, which: int = 0) -> PadBox:
        """1 placed pad's copper, as `pad_boxes()` gives it: on the part's own face, or on `layer` for a
        through-hole pad, which is on every copper layer. `which` picks among pads that share a number
        (a shield's tabs), in the footprint's order. A hand track or a via takes its place from here,
        never from a position worked out by hand (P1 step 2)."""
        part = next((p for p in self.parts if p.ref == ref), None)
        if part is None:
            raise ValueError(f"pad_box: no part {ref!r} in the design")
        if not (part.on_board and part.footprint and part.pcb_at):
            raise ValueError(f"pad_box: {ref} is not placed on the board")
        boxes = self.pad_boxes(only=part)
        found = [b for b in boxes if b.number == str(number)]
        if not found:
            numbers = sorted({b.number for b in boxes}, key=lambda n: (len(n), n))
            raise ValueError(f"pad_box: {ref} has no pad {number!r}; its pads are {', '.join(numbers)}")
        face = layer or part.pcb_layer
        there = [b for b in found if b.layer == face]
        if not there:
            layers = ", ".join(sorted({b.layer for b in found}))
            raise ValueError(f"pad_box: {ref} pad {number} has no copper on {face}; it is on {layers}")
        if not 0 <= which < len(there):
            count = f"{len(there)} pad{'' if len(there) == 1 else 's'}"
            raise ValueError(f"pad_box: {ref} has {count} numbered {number} on {face}; which={which}")
        return there[which]

    def pad_at(self, ref: str, number: str, layer: str | None = None, which: int = 0) -> tuple[float, float]:
        """1 placed pad's centre in board coordinates, mm (see `pad_box`)."""
        box = self.pad_box(ref, number, layer, which)
        return (round((box.x1 + box.x2) / 2, 4), round((box.y1 + box.y2) / 2, 4))

    def pad_boxes(self, only: Part | None = None) -> list[PadBox]:
        """Every pad as placed on the board; a through-hole pad appears once per copper layer. `only`
        gives the pads of that 1 part."""
        boxes: list[PadBox] = []
        open_nets = self.unconnected_nets()
        for part in self.parts if only is None else [only]:
            if not (part.on_board and part.footprint and part.pcb_at):
                continue
            px, py = part.pcb_at
            back = part.pcb_layer == "B.Cu"
            th = math.radians(part.pcb_rot)
            for pad in part.footprint.pads:
                if not any(layer.endswith(".Cu") for layer in pad.layers):
                    continue  # a paste-only aperture (an exposed pad's paste windows): no copper
                fx, fy = pad.x, -pad.y if back else pad.y
                x = px + fx * math.cos(th) + fy * math.sin(th)
                y = py - fx * math.sin(th) + fy * math.cos(th)
                w, h = (pad.h, pad.w) if round((pad.angle + part.pcb_rot) % 180) == 90 else (pad.w, pad.h)
                net = part.nets.get(pad.number)
                name = self.pcb_net_name(net) if net else open_nets.get((part.ref, pad.number), "")
                layers = (
                    self.copper_names() if pad.kind in ("thru_hole", "np_thru_hole") else [part.pcb_layer]
                )
                for layer in layers:
                    boxes.append(
                        PadBox(
                            part.ref,
                            name,
                            x - w / 2,
                            y - h / 2,
                            x + w / 2,
                            y + h / 2,
                            layer,
                            pad.kind,
                            pad.drill,
                            pad.number,
                            "circle"
                            if pad.shape == "circle" or (pad.shape == "oval" and abs(pad.w - pad.h) < 1e-6)
                            else pad.shape,
                        )
                    )
        return boxes

    def stitch_pads(self, net: str, gap: float = 0.1) -> int:
        """A via of `net` beside every surface pad of `net` on a poured layer, where one fits.

        The router leaves a poured net's pads alone and other nets' tracks can wall a pad off from the
        pour; a via of its own, placed before routing, keeps each pad on the pour. Tries the four sides
        of the pad, `gap` from its edge, and keeps the design clearance from everything else.
        Returns the number of vias placed.
        """
        pcb_net = self.pcb_net_name(net)
        poured = {layer for z in self.zones if z["net"] == net for layer in z["layers"]}
        spec = self.class_of(pcb_net)
        r, drill = spec["via"] / 2, spec["via_drill"]
        boxes = self.pad_boxes()
        placed = 0
        for pad in boxes:
            if pad.net != pcb_net or pad.layer not in poured or pad.kind != "smd":
                continue
            cx, cy = (pad.x1 + pad.x2) / 2, (pad.y1 + pad.y2) / 2
            candidates = [
                (cx, pad.y2 + gap + r),
                (cx, pad.y1 - gap - r),
                (pad.x2 + gap + r, cy),
                (pad.x1 - gap - r, cy),
            ]
            for vx, vy in candidates:
                if self._via_fits(vx, vy, r, drill, pcb_net, boxes):
                    self.via(net, round(vx, 3), round(vy, 3))
                    placed += 1
                    break
        return placed

    def reserve_vias(self, pads: list[str], gaps: tuple[float, ...] = (0.1, 0.3, 0.5, 0.8)) -> int:
        """A fixed via beside each named pad ("REF.N") of a poured net, for the next routing pass.

        Call it with only the hand-routed copper on the design: the routed tracks are about to be
        redone around the new vias. Returns how many vias were placed.
        """
        boxes = self.pad_boxes()
        # A reserved via is a router's via to the legend check: none under a text (legend_keepoffs).
        legend = self.legend_keepoffs()
        placed = 0
        for name in pads:
            ref, _, number = name.partition(".")
            pad = next((b for b in boxes if b.ref == ref and b.number == number and b.kind == "smd"), None)
            if pad is None or pad.net == "":
                continue
            spec = self.class_of(pad.net)
            r, drill = spec["via"] / 2, spec["via_drill"]
            cx, cy = (pad.x1 + pad.x2) / 2, (pad.y1 + pad.y2) / 2
            spots = [
                (vx, vy)
                for gap in gaps
                for vx, vy in (
                    (cx, pad.y2 + gap + r),
                    (cx, pad.y1 - gap - r),
                    (pad.x2 + gap + r, cy),
                    (pad.x1 - gap - r, cy),
                )
            ]
            for vx, vy in spots:
                # The fixed tracks count, the routed ones are gone.
                if self._via_fits(vx, vy, r, drill, pad.net, boxes) and _area_at(legend, vx, vy, r) is None:
                    self.vias.append((pad.net, (round(vx, 3), round(vy, 3)), spec["via"], drill))
                    decisions.reserved(pad.net, (round(vx, 3), round(vy, 3)), name)
                    placed += 1
                    break
        return placed

    def _via_fits(
        self,
        vx: float,
        vy: float,
        r: float,
        drill: float,
        pcb_net: str,
        boxes: list[PadBox],
        tracks: bool = True,
    ) -> bool:
        """Clearance check for a via at (vx, vy): board edge, other nets' pads, holes, vias and tracks.

        A non-plated hole is board edge to the DRC: the via's copper keeps `edge_clearance` from the
        hole's outline (its box, which covers an oval peg), whatever the net.
        """
        return not self._via_problems(vx, vy, r, drill, pcb_net, boxes, tracks, first=True)

    def _via_problems(
        self,
        vx: float,
        vy: float,
        r: float,
        drill: float,
        pcb_net: str,
        boxes: list[PadBox],
        tracks: bool = True,
        first: bool = False,
        skip_via: int | None = None,
        same_net_vias: bool = True,
        vias: list | None = None,
        segments: list | None = None,
    ) -> list[str]:
        """What stops a via at (vx, vy), one line each; empty when it fits. A via passes every copper
        layer, so a pad or track of another net on any layer blocks it (M41). `first` stops at the
        first problem; `skip_via` leaves out the via of that index in `vias`; `same_net_vias=False`
        holds a via of the same net only to the hole-to-hole rule, as the DRC does (the placers keep
        their vias apart). `vias` and `segments` are the design's own unless the caller gives the ones
        near the via (`check_vias`)."""
        vias = self.vias if vias is None else vias
        segments = self.segments if segments is None else segments
        out: list[str] = []
        if not self.inside_outline(vx, vy, self.edge_clearance + r):
            out.append(f"closer than {fmt(self.edge_clearance)} mm to the board edge")
            if first:
                return out
        name = self.keepout_at(vx, vy, r)
        if name:
            out.append(f"in keepout {name!r}")
            if first:
                return out
        # The clearance between two nets is the larger of their net classes', as in KiCad's DRC; a hair
        # under it is the floating point, since the DRC measures in whole nanometres.
        mine = self.class_of(pcb_net)["clearance"]
        # A via's hole keeps each layer's hole clearance from other nets' copper too, and the other
        # copper's holes keep it from this via's copper; on an inner layer Sierra's 13 mil can be the
        # larger rule (M79).
        holes = self.hole_clearances()
        hole_max = max(holes.values()) - 1e-6
        fab = self._hole_fab()
        bare = {ly: fab.copper("bare", ly, self.copper_layers).mm for ly in holes}

        def clear(other: str) -> float:
            return max(mine, self.class_of(other)["clearance"]) - 1e-6

        def reach(layer: str, other: str) -> float:
            return max(r + clear(other), drill / 2 + holes[layer] - 1e-6)

        for pad in boxes:
            dx = max(pad.x1 - vx, 0.0, vx - pad.x2)
            dy = max(pad.y1 - vy, 0.0, vy - pad.y2)
            gap = math.hypot(dx, dy)
            if pad.shape == "circle":
                gap = max(
                    0.0,
                    math.hypot(vx - (pad.x1 + pad.x2) / 2, vy - (pad.y1 + pad.y2) / 2)
                    - (pad.x2 - pad.x1) / 2,
                )
            if pad.kind == "np_thru_hole":
                if gap < max(r + bare[pad.layer] - 1e-6, r + self.edge_clearance, drill / 2 + 0.25):
                    out.append(f"too near {pad.ref}'s non-plated hole")
            elif (
                pad.drill
                and math.hypot(vx - (pad.x1 + pad.x2) / 2, vy - (pad.y1 + pad.y2) / 2)
                < drill / 2 + pad.drill / 2 + 0.25
            ):
                out.append(f"hole to hole with {pad.ref}.{pad.number}")
            elif pad.net != pcb_net and gap < reach(pad.layer, pad.net):
                out.append(f"on {pad.ref}.{pad.number} ({pad.net or 'no net'}, {pad.layer})")
            elif (
                pad.net != pcb_net
                and pad.drill
                and math.hypot(vx - (pad.x1 + pad.x2) / 2, vy - (pad.y1 + pad.y2) / 2)
                < pad.drill / 2 + holes[pad.layer] + r - 1e-6
            ):
                out.append(
                    f"within {fmt(holes[pad.layer])} mm of {pad.ref}.{pad.number}'s hole ({pad.layer})"
                )
            if first and out:
                return out
        for i, (net, (ox, oy), size, odrill) in enumerate(vias):
            if i == skip_via:
                continue
            copper = 0.0
            if net != pcb_net or same_net_vias:
                copper = max(
                    r + size / 2 + clear(net), drill / 2 + hole_max + size / 2, odrill / 2 + hole_max + r
                )
            if math.hypot(ox - vx, oy - vy) < max(copper, drill / 2 + odrill / 2 + 0.25):
                out.append(f"on the {net} via at ({fmt(ox)}, {fmt(oy)})")
                if first:
                    return out
        for n, (sx, sy), (ex, ey), w, layer in segments:
            if tracks and n != pcb_net and _seg_dist((vx, vy), (sx, sy), (ex, ey)) < reach(layer, n) + w / 2:
                out.append(f"on a {n} track ({layer})")
                if first:
                    return out
        return list(dict.fromkeys(out))  # a through pad appears once per layer; say it once

    def undefined_inputs(self) -> list[str]:
        """Control inputs that can float: every net with a logic or gate input, a switch, or an I2C line
        (a pin or net named SDA or SCL) that no output drives and no resistor holds at a level.

        The level is a resistor to a rail (a power net, ground, or a net a power pin sits on) or, for a
        transistor's gate, to its own source. A pin of an MCU is bidirectional and is high-impedance in
        reset and until firmware sets it, so it does not count as driving the net. A net the design names
        in `defined_nets`, with the reason (an internal pull in a datasheet, a pull on the other board),
        is taken as defined. Returns one line per net, empty when every input has a level."""
        pins_on: dict[str, list[tuple[Part, Pin]]] = {}
        for part in self.parts:
            for number, net in part.nets.items():
                try:
                    pins_on.setdefault(net, []).append((part, part.symbol.pin(number)))
                except KeyError:
                    continue
        rails = set(self.power_nets) | {
            net
            for net, pins in pins_on.items()
            if re.fullmatch(r"GND\w*|VSS\w*|AGND\w*", net)
            or any(pin.etype in ("power_in", "power_out") for _, pin in pins)
        }

        def resistor(part: Part) -> bool:
            return part.symbol.lib_id.split(":")[-1].startswith("R") and len(part.nets) == 2

        def held(net: str, pins: list[tuple[Part, Pin]]) -> bool:
            gates = [p for p, pin in pins if pin.name.upper() == "G"]
            for part, _ in pins:
                if not resistor(part):
                    continue
                (other,) = [n for n in part.nets.values() if n != net] or [net]
                if other in rails:
                    return True
                # a gate pulled to its own transistor's source
                if any(src == other for q in gates for src in self._pins_named(q, "S")):
                    return True
            return False

        out = []
        for net, pins in sorted(pins_on.items()):
            if net in rails or net in self.defined_nets:
                continue
            if any(pin.etype in ("output", "power_out") for _, pin in pins):
                continue
            what = [
                f"{p.ref}.{pin.number} ({pin.name or 'pin'}, input)"
                for p, pin in pins
                if pin.etype == "input"
            ]
            what += [f"{p.ref} (switch)" for p, _ in pins if p.symbol.lib_id.startswith("Switch:")]
            i2c = re.search(r"\b(SDA|SCL)\b", net.upper().replace("_", " ")) or any(
                pin.name.upper() in ("SDA", "SCL") for _, pin in pins
            )
            if i2c:
                what.append("an I2C line")
            if not what or held(net, pins):
                continue
            drivers = [
                f"{p.ref}.{pin.number}" for p, pin in pins if pin.etype in ("bidirectional", "tri_state")
            ]
            by = f", driven only by {', '.join(drivers)} (high-impedance in reset)" if drivers else ""
            out.append(
                f"{net}: {', '.join(dict.fromkeys(what))}{by}, and no resistor to a rail holds it: add a pull, or"
                f" name the net in defined_nets with the reason, as d.defined_nets[{quote(net)}] ="
                ' "a 10k resistor to a rail on the other board, R4"'
            )
        return out

    @staticmethod
    def _pins_named(part: Part, name: str) -> list[str]:
        """The nets on `part`'s pins named `name`."""
        out = []
        for number, net in part.nets.items():
            try:
                if part.symbol.pin(number).name.upper() == name:
                    out.append(net)
            except KeyError:
                continue
        return out

    def simulates(self) -> bool:
        """Whether the design says anything about simulation. Only then do the schematic and the project
        carry it, so a design that says nothing regenerates as it was."""
        return bool(self.sims or self.not_simulated or self.sim_directives or self.check_sim)

    def _sim_fields(self, ref: str, sym: Symbol) -> list[tuple[str, str]]:
        """A part's Sim fields as KiCad reads them, in one fixed order. A 2-pin R, C or L declared
        without `pins` takes KiCad's own names for a passive's ends."""
        s = self.sims.get(ref)
        if s is None:
            return []
        numbers = list(dict.fromkeys(p.number for p in sym.pins if p.number))
        pins = s["pins"]
        if pins is None and not s["library"] and s["device"].upper() in ("R", "C", "L") and len(numbers) == 2:
            pins = {numbers[0]: "+", numbers[1]: "-"}
        fields = [
            ("Sim.Device", s["device"]),
            ("Sim.Type", s["kind"]),
            ("Sim.Library", s["library"]),
            ("Sim.Name", s["name"]),
            ("Sim.Params", s["params"]),
            ("Sim.Pins", " ".join(f"{n}={node}" for n, node in (pins or {}).items() if node)),
        ]
        return [(name, text) for name, text in fields if text]

    def sim_problems(self, base: Path | None = None) -> list[str]:
        """What stands between the design and a schematic KiCad simulates, one line each; empty when
        nothing does. Checked without KiCad.

        A pin map names every pin number of the symbol, each mapped to a node of the model or to None,
        and every node of the model once: KiCad binds a node the map leaves out to a pin by position
        and says nothing (a regulator's rail read 1981 V with exit code 0). `base` is the design's
        folder, where a `library` path starts; with it, each file is read for the `.subckt` or `.model`
        the part names and for its nodes. With `check_sim`, every part has a sim() or a no_sim(); an R,
        C or L (by its reference) with 2 pins and a value KiCad reads as a number needs neither."""
        out: list[str] = []
        parts = {p.ref: p for p in self.parts}
        for ref, reason in sorted(self.not_simulated.items()):
            if not reason.strip():
                out.append(f"{ref}: no_sim without a reason")
            if ref in self.sims:
                out.append(f"{ref}: both sim() and no_sim(): keep one")
        for ref, s in sorted(self.sims.items()):
            part = parts[ref]
            numbers = list(dict.fromkeys(p.number for p in part.symbol.pins if p.number))
            pins, library, name = s["pins"], s["library"], s["name"]
            if library and not name:
                out.append(f"{ref}: library {library} without the name of a .subckt or .model in it")
            if name and not library:
                out.append(f"{ref}: name {name} without the library that holds it")
            if not library and not name and not s["device"]:
                out.append(f"{ref}: neither a library nor a device")
            passive = not library and s["device"].upper() in ("R", "C", "L") and len(numbers) == 2
            mapped: list[str] = []
            if pins is None:
                if not passive:
                    out.append(
                        f"{ref}: no pins: KiCad would bind the symbol's pins by position; map each of "
                        f"{', '.join(numbers)} to a node of the model, or to None"
                    )
            else:
                unknown = [n for n in pins if n not in numbers]
                missing = [n for n in numbers if n not in pins]
                mapped = [node for node in pins.values() if node]
                lowered = [node.lower() for node in mapped]
                twice = list(dict.fromkeys(node for node in mapped if lowered.count(node.lower()) > 1))
                if unknown:
                    out.append(
                        f"{ref}: pins names {', '.join(unknown)}, which {part.symbol.lib_id} does not have"
                    )
                if missing:
                    out.append(
                        f"{ref}: pins leaves out {', '.join(missing)}: map each to a node of the model, or "
                        "to None for a pin the model has no node for"
                    )
                if twice:
                    out.append(
                        f"{ref}: pins maps 2 pins to {', '.join(twice)}: KiCad takes 1 pin for a node; "
                        "map the others to None"
                    )
            if base is None or not (library and name):
                continue
            path = Path(base) / library
            if not path.is_file():
                out.append(f"{ref}: library {library} is not a file in {base}")
                continue
            found = spice_models(spice_library_text(path)).get(name.lower())
            if found is None:
                out.append(f"{ref}: {library} holds no .subckt or .model named {name}")
                continue
            what, info = found
            nodes = info if what == "subckt" else list(MODEL_TERMINALS.get(info[0], ()))
            if pins is None or not nodes:
                continue
            said = f".subckt {name}" if what == "subckt" else f".model {name} ({info[0]})"
            known = {n.lower() for n in nodes}
            extra = [node for node in dict.fromkeys(mapped) if node.lower() not in known]
            unbound = [n for n in nodes if n.lower() not in {m.lower() for m in mapped}]
            if extra:
                out.append(
                    f"{ref}: pins names {', '.join(extra)}, no node of {said}: its nodes are {', '.join(nodes)}"
                )
            if unbound and what == "subckt":
                out.append(
                    f"{ref}: no pin maps to {', '.join(unbound)} of {said}: KiCad would bind it by position"
                )
            elif unbound:
                out.append(
                    f"{ref}: no pin maps to {', '.join(unbound)} of {said}: KiCad writes a node of its own "
                    "for it, which floats; map a pin to it, or name a model or a subcircuit with the "
                    "terminals the part has"
                )
        if self.check_sim:
            for part in self.parts:
                if part.ref in self.sims or part.ref in self.not_simulated:
                    continue
                numbers = list(dict.fromkeys(p.number for p in part.symbol.pins if p.number))
                if re.fullmatch(r"[RCL]\d+", part.ref) and len(numbers) == 2:
                    if PLAIN_VALUE_RE.fullmatch(part.value):
                        continue
                    out.append(
                        f"{part.ref}: KiCad does not read the value {part.value!r} as a number: give the "
                        f'part a sim() with its value (device="{part.ref[0]}", params="{part.ref[0].lower()}=..."), '
                        "or a no_sim() with the reason"
                    )
                    continue
                out.append(
                    f"{part.ref}: neither sim() nor no_sim(): say how the part simulates, or leave it out "
                    "with the reason"
                )
        return out

    def check_vias(self) -> list[str]:
        """Every via on the design that breaks a clearance, a keepout or the board edge, with what it
        hits: the hand-placed ones are checked before routing, where the DRC would find them only
        after (M40, M41).

        Each via is shown only the pads, vias and tracks that could be too near it: every item is filed
        in the cells of a grid within its reach, the largest distance any rule asks between it and a
        via, and a via is held to the items filed in its own cell. The verdicts are those of holding it
        to everything, in the same order; a socket's 7000 vias took a minute that way, and take a
        second."""
        boxes = self.pad_boxes()
        holes = self.hole_clearances()
        sizes = [(s, d) for _, _, s, d in self.vias] or [(0.0, 0.0)]
        classes = [self.clearance, *(spec["clearance"] for spec in self.net_classes.values())]
        # A via of the largest size and drill, the largest clearance and hole clearance, the edge's
        # clearance to a non-plated hole and the 0.25 mm hole to hole: no rule reaches farther.
        base = (
            max(s for s, _ in sizes)
            + max(d for _, d in sizes)
            + max(classes)
            + max(holes.values(), default=0.0)
            + self.edge_clearance
            + 0.25
        )
        cell = max(base, 1.0)
        grid: dict[tuple[int, int], tuple[list, list, list]] = {}

        def file(kind: int, item, x1: float, y1: float, x2: float, y2: float, reach: float) -> None:
            for gx in range(math.floor((x1 - reach) / cell), math.floor((x2 + reach) / cell) + 1):
                for gy in range(math.floor((y1 - reach) / cell), math.floor((y2 + reach) / cell) + 1):
                    grid.setdefault((gx, gy), ([], [], []))[kind].append(item)

        for b in boxes:
            file(0, b, b.x1, b.y1, b.x2, b.y2, base + b.drill)
        for i, (_, (x, y), _, _) in enumerate(self.vias):
            file(1, i, x, y, x, y, base)
        for i, (_, (sx, sy), (ex, ey), w, _) in enumerate(self.segments):
            file(2, i, min(sx, ex), min(sy, ey), max(sx, ex), max(sy, ey), base + w)
        out = []
        for i, (net, (x, y), size, drill) in enumerate(self.vias):
            near_b, near_v, near_s = grid[(math.floor(x / cell), math.floor(y / cell))]
            for problem in self._via_problems(
                x,
                y,
                size / 2,
                drill,
                net,
                near_b,
                skip_via=near_v.index(i),
                same_net_vias=False,
                vias=[self.vias[j] for j in near_v],
                segments=[self.segments[j] for j in near_s],
            ):
                out.append(f"{net} via at ({fmt(x)}, {fmt(y)}): {problem}")
        return out

    def keepout(
        self,
        polygon: list[tuple[float, float]],
        layers: tuple[str, ...] = ("F.Cu",),
        name: str = "",
        parts: bool = False,
        copper: bool = True,
        pours: bool = False,
    ) -> None:
        """An area no track or via may enter on `layers` (a metal shell sitting on the board).

        `pours=True` keeps every filled zone out too: the area is then bare of copper but for pads, as
        round a hole no net may touch. Without it pads and pours may: a ground pour under a grounded shell is what the area is for. KiCad gets a
        rule area, the router a Specctra keepout, and the generator's own via checks honour it.

        `parts=True` keeps every footprint out too: the board's mechanical neighbours (a strip standing
        on the face, a spacer, a body over the board) as the design's own areas (M87). A part on the
        face of one of `layers` whose courtyard enters it is listed by `check_parts()` and by KiCad's
        DRC. `copper=False` lets tracks and vias through such an area (a body that rests on the mask).
        """
        for layer in layers:
            self._check_layer("keepout", layer)
        if len(polygon) < 3:
            raise ValueError("keepout needs a polygon of at least 3 points")
        if not (parts or copper or pours):
            raise ValueError("a keepout with copper=False needs parts=True: it would keep nothing out")
        self.keepouts.append(
            {
                "polygon": [(float(x), float(y)) for x, y in polygon],
                "layers": tuple(layers),
                "name": name or f"keepout{len(self.keepouts) + 1}",
                "parts": parts,
                "copper": copper,
                **({"pours": True} if pours else {}),
            }
        )

    def mounting_hole(
        self,
        ref: str,
        at: tuple[float, float],
        *,
        fastener: str,
        front: str | dict,
        back: str | dict,
        bond: str,
        sch_at: tuple[float, float],
        footprint: str = "",
        why: str = "",
        room: float = 0.0,
    ) -> Part:
        """A hole a fastener goes through, at `at` on the board: the part, its entry in the project's
        mounting.json, and the room round it, so that the DRC gate's hole check (tools/holes.py) holds.

        `fastener` is M2, M2.5, M3, M4, M5, M6, #2, #4, #6, #8 or #10. `front` (the F.Cu face) and `back`
        name the widest metal that touches the board there: "pan head", "socket head", "washer",
        "standoff", "insulated" for none, or {"diameter_mm": 9.0, "source": "<document, page>"}. `bond` is
        "none" for a fastener that touches no net, or the net the fastener is tied to.

        A hole with bond "none" is bare, with a rule area on every copper layer that no track, via or pour
        enters. A bonded hole is plated, with a pad of its net on both faces; its pad asks other nets'
        copper the same distance, and its own net's pour joins it. The footprint is KiCad's clearance hole
        for the fastener, or `footprint`; the distances come from rules/holes.json and the design's fab, so
        set `fab`, `copper_layers` and `rules` before the call. `room` asks for more, in mm from the hole's
        wall on every layer; under the greatest distance the check asks it is refused."""
        import holes  # tools/holes.py: the table, the entry's rules and the distances the gate asks

        pack = holes.read_pack()
        said = {
            "fastener": fastener,
            "front": front,
            "back": back,
            "bond": bond,
            **({"why": why} if why else {}),
        }
        entry = holes.read_entry(f"mounting_hole {ref}", said, pack)
        if entry.fastener == holes.NONE:
            raise ValueError(f"mounting_hole {ref}: a hole with no fastener is a part: place it with add()")
        tied = entry.bond != holes.NONE
        name = footprint or f"MountingHole:{pack['fasteners'][fastener]['footprint']}{'_Pad' if tied else ''}"
        part = self.add(
            ref,
            "Mechanical:MountingHole_Pad" if tied else "Mechanical:MountingHole",
            fastener,
            name,
            sch_at,
            {"1": entry.bond} if tied else {},
            pcb_at=at,
        )
        self.no_sim(ref, "a mounting hole")
        assert part.footprint
        bore = self._bore(part)
        if bore is None or (tied and HOLE_KINDS[bore.kind] != "plated"):
            self.parts.remove(part)
            raise ValueError(
                f"mounting_hole {ref}: {name} has no {'plated ' if tied else ''}hole"
                + (f", and bond {entry.bond} needs one" if tied else "")
            )
        if entry.screw > bore.drill:
            self.parts.remove(part)
            raise ValueError(
                f"mounting_hole {ref}: a {fastener} screw, {fmt(entry.screw)} mm, does not pass the "
                f"{fmt(bore.drill)} mm hole of {name}"
            )
        if room:
            limits = [
                holes.keep_out(entry, HOLE_KINDS[bore.kind], ly, self.copper_layers, self._hole_fab())
                for ly in self.copper_names()
            ]
            least = max(limits, key=lambda limit: limit.mm)
            if room < least.mm:
                self.parts.remove(part)
                raise ValueError(
                    f"mounting_hole {ref}: room {fmt(room)} mm is under the {fmt(round(least.mm, 4))} mm the "
                    f"DRC gate asks ({least.why}): a room is widened, never narrowed"
                )
        self.mounting[ref] = said
        self.hold_mounting(part, entry, room)
        return part

    def no_fastener(self, hole: str, why: str) -> None:
        """Say that no fastener goes through a hole a screw would pass: a connector's pegs, the slots of its
        shell, a window for a display, a tooling hole. `hole` is the reference of a part already added, for
        all of its holes, or `@x,y` for 1 hole by its centre on the board; `why` is what it is for. The DRC
        gate's hole check asks for the entry of each such hole, whatever its footprint is called."""
        import holes

        said = {"fastener": holes.NONE, "why": why}
        holes.read_entry(f"no_fastener {hole}", said)
        if not holes.CUTOUT_RE.match(hole) and all(part.ref != hole for part in self.parts):
            raise ValueError(f"no_fastener {hole}: no part of the design; add it first, or write @x,y")
        self.mounting[hole] = said

    @staticmethod
    def _bore(part: Part) -> Pad | None:
        """The hole of a mounting hole's footprint the fastener goes through: its widest."""
        assert part.footprint
        return max((p for p in part.footprint.pads if p.drill), key=lambda p: p.drill, default=None)

    def _hole_fab(self):
        """The fab whose distances the hole check holds this board to (tools/holes.py Fab)."""
        import holes

        key = (self.hole_fab or self.fab or None, self.copper_layers)
        if self._fab_cache is None or self._fab_cache[0] != key:
            self._fab_cache = (key, holes.fab_of(key[0], self.copper_names()))
        return self._fab_cache[1]

    def _mounting_rooms(self, part: Part, entry, asked: float) -> dict[str, float]:
        """How far from a mounting hole's wall other nets' copper stays on each layer: the hole check's
        limit for its entry, what KiCad's own rules ask, and what the design asked, whichever is most."""
        import holes

        bore = self._bore(part)
        assert bore
        tied = entry.bond != holes.NONE
        held = self.hole_clearances()
        return {
            layer: max(
                holes.keep_out(entry, HOLE_KINDS[bore.kind], layer, self.copper_layers, self._hole_fab()).mm,
                held[layer],
                0.0 if tied else self.edge_clearance,  # KiCad takes a bare hole for board edge (M33)
                asked,
            )
            for layer in self.copper_names()
        }

    def hold_mounting(self, part: Part, entry, asked: float = 0.0) -> None:
        """Keep copper off a mounting hole as its entry (tools/holes.py Entry) asks: rule areas round a
        hole that joins no net, the pad's own clearance round a bonded one."""
        import holes

        bore = self._bore(part)
        assert bore and part.footprint
        room = self._mounting_rooms(part, entry, asked)
        self.mounting_room[part.ref] = {"room": room, "asked": asked, "entry": entry}
        if entry.bond != holes.NONE:
            # A rule area would keep the hole's own net out as well: the pad's own clearance does not.
            # It takes the place of the net's own clearance, so a smaller one is not written.
            need = round(max(room.values()) + bore.drill / 2 - max(bore.w, bore.h) / 2, 4)
            part.pad_room = need if need > self.class_of(self.pcb_net_name(entry.bond))["clearance"] else 0.0
            return
        for polygon, layers, mm in self._rings(part, bore, room):
            self.keepout(
                polygon,
                layers=layers,
                name=f"{part.ref} {entry.fastener} keep-out {fmt(round(mm, 3))}",
                pours=True,
            )

    @staticmethod
    def _pad_center(part: Part, pad: Pad) -> tuple[float, float]:
        """A pad's centre on the board."""
        assert part.pcb_at
        fx, fy = pad.x, -pad.y if part.pcb_layer == "B.Cu" else pad.y
        th = math.radians(part.pcb_rot)
        return (
            part.pcb_at[0] + fx * math.cos(th) + fy * math.sin(th),
            part.pcb_at[1] - fx * math.sin(th) + fy * math.cos(th),
        )

    def _rings(
        self, part: Part, pad: Pad, room: dict[str, float]
    ) -> list[tuple[list[tuple[float, float]], tuple[str, ...], float]]:
        """(polygon, layers, mm) for each distance of `room` round a pad's hole, the widest first. A slot
        gets the shape of a slot. The polygon stands outside the true shape: its sides touch it, and
        0.01 mm more."""
        sides = 32
        x, y = self._pad_center(part, pad)
        w, h = (pad.w, pad.h) if pad.kind == "np_thru_hole" else (pad.drill, pad.drill)
        if pad.kind == "thru_hole" and pad.shape == "oval":  # a slot, with an even ring round it
            w, h = pad.drill, max(pad.drill, pad.h - (pad.w - pad.drill))
        w, h = max(w, pad.drill), max(h, pad.drill)
        turn = math.radians(part.pcb_rot + (-pad.angle if part.pcb_layer == "B.Cu" else pad.angle))
        half = abs(w - h) / 2
        # The long axis on the board (y down, an angle turns counter-clockwise).
        ax, ay = (math.cos(turn), -math.sin(turn)) if w >= h else (math.sin(turn), math.cos(turn))
        out = []
        for mm in sorted(set(room.values()), reverse=True):
            r = (min(w, h) / 2 + mm + 0.01) / math.cos(math.pi / sides)
            if half < 1e-6:
                polygon = Design.circle(x, y, r, sides)
            else:
                base = math.atan2(ay, ax)
                polygon = []
                for end in (1, -1):
                    for i in range(sides // 2 + 1):
                        a = base + (0 if end > 0 else math.pi) - math.pi / 2 + 2 * math.pi * i / sides
                        px = x + end * half * ax + r * math.cos(a)
                        py = y + end * half * ay + r * math.sin(a)
                        polygon.append((round(px, 4), round(py, 4)))
            out.append((polygon, tuple(ly for ly in self.copper_names() if room.get(ly) == mm), mm))
        return out

    def bare_rooms(self) -> dict[str, float]:
        """How far copper stays from a hole without copper, by layer: KiCad's hole clearance and at least
        0.25 mm, the edge clearance (KiCad takes the hole for board edge, M33), and the distance the hole
        check asks of it (tools/holes.py). Both routers and the via checks are handed this 1 number."""
        held = self.hole_clearances()
        fab = self._hole_fab()
        return {
            ly: max(0.25, self.edge_clearance, held[ly], fab.copper("bare", ly, self.copper_layers).mm)
            for ly in self.copper_names()
        }

    def _own_rule_file(self, constraint: str) -> bool:
        """Whether the design writes a KiCad rule file of its own with a rule of `constraint`: KiCad takes
        such a rule in place of the board's minimum, so the minimum holds nothing (M377)."""
        return f"(constraint {constraint}" in self.files.get(f"{self.name}.kicad_dru", "")

    def pullbacks(self) -> list[dict]:
        """The areas board() adds where KiCad's own rules would let a pour, a track or a via nearer a
        hole, a cutout or the edge than the hole check allows, as keepouts: a rule turned down, a fab
        that asks more of a plated hole on no net than the board's minimum. Empty on a board whose rules
        already hold every distance. A mounting hole placed with mounting_hole() has areas of its own."""
        fab, copper, n = self._hole_fab(), self.copper_names(), self.copper_layers
        loose = self._own_rule_file("hole_clearance")
        held = dict.fromkeys(copper, 0.0) if loose else self.hole_clearances()
        out: list[dict] = []

        def add(polygon, layers, name: str, pours_only: bool = False) -> None:
            out.append(
                {
                    "polygon": polygon,
                    "layers": layers,
                    "name": name,
                    "parts": False,
                    "copper": not pours_only,
                    "pours": True,
                }
            )

        open_nets = self.unconnected_nets()
        for part in self.parts:
            if not (part.on_board and part.footprint and part.pcb_at) or part.ref in self.mounting_room:
                continue
            for i, pad in enumerate(part.footprint.pads):
                if not pad.drill or pad.kind not in HOLE_KINDS:
                    continue
                kind, ring = HOLE_KINDS[pad.kind], 0.0
                if kind == "plated":
                    if part.nets.get(pad.number) or (part.ref, pad.number) in open_nets:
                        continue  # a hole of a net: KiCad's clearances are its rule
                    if not self._own_rule_file("clearance") and pad.shape != "custom":
                        ring = (min(pad.w, pad.h) - pad.drill) / 2 + self.clearance
                room = {
                    ly: mm for ly in copper if (mm := fab.copper(kind, ly, n).mm) > max(held[ly], ring) + 1e-6
                }
                for polygon, layers, mm in self._rings(part, pad, room):
                    add(polygon, layers, f"{part.ref} hole {i} keep-out {fmt(round(mm, 4))}")
        edge = 0.0 if self._own_rule_file("edge_clearance") else self._edge_rule()

        def short(need: dict[str, float]) -> list[tuple[float, tuple[str, ...]]]:
            """(mm, layers) for each distance the edge rule is under."""
            under = {ly: mm for ly, mm in need.items() if mm > edge + 1e-6}
            return [(mm, tuple(ly for ly in under if under[ly] == mm)) for mm in sorted(set(under.values()))]

        for i, (x1, y1, x2, y2) in enumerate(self.cutouts):
            for mm, layers in short({ly: fab.copper("cutout", ly, n).mm for ly in copper}):
                g = mm + 0.01
                box = [(x1 - g, y1 - g), (x2 + g, y1 - g), (x2 + g, y2 + g), (x1 - g, y2 + g)]
                add(box, layers, f"cutout {i} keep-out {fmt(mm)}")
        # The board's edge, and the holes of an outline the design draws itself: a strip along each side
        # that no pour enters. A pad may stand there (a card's fingers, a half hole), so its track may too.
        rings = [self.outline_polygon(), *(list(h) for h in getattr(self, "hole_polygons", list)())]
        sides = [side for ring in rings for side in zip(ring, ring[1:] + ring[:1], strict=True)]
        for mm, layers in short({ly: fab.edge(ly, n).mm for ly in copper}):
            for i, (a, b) in enumerate(sides):
                long = math.hypot(b[0] - a[0], b[1] - a[1])
                if long < 1e-6:
                    continue
                g = mm + 0.01
                ux, uy = (b[0] - a[0]) / long * g, (b[1] - a[1]) / long * g
                (sx, sy), (ex, ey) = (a[0] - ux, a[1] - uy), (b[0] + ux, b[1] + uy)
                strip = [(sx - uy, sy + ux), (ex - uy, ey + ux), (ex + uy, ey - ux), (sx + uy, sy - ux)]
                corners = [(round(px, 4), round(py, 4)) for px, py in strip]
                add(corners, layers, f"edge {i} keep-out {fmt(mm)}", pours_only=True)
        return out

    def _edge_rule(self) -> float:
        """How far KiCad's DRC and its fill keep copper from the board's edge."""
        return float(self.board_rules()["min_copper_edge_clearance"])

    def edge_room(self) -> float:
        """How far copper stays from the board's edge and its cutouts: the board's rule, and at least the
        distance the DRC gate asks on any layer."""
        fab, n = self._hole_fab(), self.copper_layers
        need = (max(fab.edge(ly, n).mm, fab.copper("cutout", ly, n).mm) for ly in self.copper_names())
        return max(self.edge_clearance, *need)

    def metal_areas(self) -> list[dict]:
        """The room of each mounting hole, for what places parts: {ref, net, polygon, layers}. No pad of a
        net other than `net` ("" for none) may enter it."""
        import holes

        out = []
        for part in self.parts:
            said = self.mounting_room.get(part.ref)
            bore = self._bore(part) if said and part.footprint else None
            if said is None or bore is None:
                continue
            tied = said["entry"].bond != holes.NONE
            room = said["room"]
            if tied:  # its pad's clearance is 1 number for every layer
                room = dict.fromkeys(room, max(room.values()))
            net = self.pcb_net_name(said["entry"].bond) if tied else ""
            for polygon, layers, _ in self._rings(part, bore, room):
                out.append({"ref": part.ref, "net": net, "polygon": polygon, "layers": layers})
        return out

    def check_mounting(self) -> list[str]:
        """1 line for the mounting holes placed as plain parts: nothing says what goes through them, and
        nothing keeps a pour off the screw's head (tools/holes.py). And 1 for each whose room was worked
        out from another fab, layer count or rule than the design ended with."""
        import holes

        pack = holes.read_pack()
        stale = []
        for part in self.parts:
            said = self.mounting_room.get(part.ref)
            if said is None or part.footprint is None:
                continue
            now = self._mounting_rooms(part, said["entry"], said["asked"])
            less = [ly for ly, mm in now.items() if mm > said["room"].get(ly, 0.0) + 1e-6]
            if less:
                stale.append(
                    f"{part.ref}: its room was worked out before `fab`, `copper_layers` or `rules` was set, and "
                    f"is too small on {', '.join(less)}: set them before d.mounting_hole()"
                )
        old = []
        for part in self.parts:
            if part.ref in self.mounting or part.footprint is None:
                continue
            drill = max((p.drill for p in part.footprint.pads), default=0.0)
            symbol = part.symbol.lib_id if part.symbol else ""
            if holes.is_mounting(part.footprint.lib_id, part.ref, drill, pack) or holes.NAME_RE.search(
                symbol
            ):
                old.append(part.ref)
        if not old:
            return stale
        return stale + [
            f"{', '.join(old)}: placed with d.add(), which says nothing of the fastener and keeps no copper off "
            f'it: write d.mounting_hole("{old[0]}", at=(x, y), fastener="M3", front="washer", back="standoff", '
            'bond="none", sch_at=(x, y))'
        ]

    def check_parts(self) -> list[str]:
        """Every placed part whose courtyard enters a keepout made with `parts=True` on its own face,
        named with the area, before anything is written or routed (M87). Then every part with all of its
        pads outside the outline's box: `pcb_at` was written from another origin, and the router joins
        nothing there. A part with 1 pad on the board stays: a connector may overhang the edge."""
        out = []
        for part in self.parts:
            box = self.courtyard_box(part)
            if box is None:
                continue
            for k in self.keepouts:
                if k.get("parts") and part.pcb_layer in k["layers"] and _polygon_meets_box(k["polygon"], box):
                    x1, y1, x2, y2 = box
                    out.append(
                        f"{part.ref} (courtyard {fmt(x1)}..{fmt(x2)}, {fmt(y1)}..{fmt(y2)}) in keepout {k['name']!r}"
                    )
        x1, y1, x2, y2 = self.outline
        pads: dict[str, list[PadBox]] = {}
        for b in self.pad_boxes():
            pads.setdefault(b.ref, []).append(b)
        # A pad in a mounting hole's room is copper under the screw's metal: the hole check fails it.
        for area in self.metal_areas():
            for ref, boxes in pads.items():
                if ref == area["ref"]:
                    continue
                for b in boxes:
                    if b.kind == "np_thru_hole" or b.layer not in area["layers"]:
                        continue
                    if area["net"] and b.net == area["net"]:
                        continue
                    if _polygon_meets_box(area["polygon"], (b.x1, b.y1, b.x2, b.y2)):
                        out.append(
                            f"{ref} pad {b.number} ({b.net.removeprefix('/') or 'no net'}, {b.layer}) lies in the "
                            f"room of mounting hole {area['ref']}, where the DRC gate lets no copper of another "
                            f"net: move {ref} or the hole"
                        )
        for part in self.parts:
            boxes = pads.get(part.ref, [])
            if not boxes or any(b.x1 < x2 and b.x2 > x1 and b.y1 < y2 and b.y2 > y1 for b in boxes):
                continue
            px, py = part.pcb_at
            line = (
                f"{part.ref} at ({fmt(px)}, {fmt(py)}): every pad lies outside the outline, ({fmt(x1)}, {fmt(y1)}) "
                f"to ({fmt(x2)}, {fmt(y2)}). pcb_at is in board coordinates, as the outline is: the board's top "
                f"left corner is ({fmt(x1)}, {fmt(y1)})"
            )
            # The place read as an offset from that corner, when it then lies on the board: what to write.
            if px >= 0 and py >= 0 and self.inside_outline(x1 + px, y1 + py):
                line += (
                    f", so a part {fmt(px)} mm right of it and {fmt(py)} mm below it is at "
                    f"pcb_at=({fmt(x1 + px)}, {fmt(y1 + py)})"
                )
            out.append(line)
        return out

    def courtyard_box(self, part: Part) -> tuple[float, float, float, float] | None:
        """The part's courtyard as placed, as a box in board coordinates (x1, y1, x2, y2), or None
        for a part with no footprint, position or courtyard."""
        if not (part.footprint and part.pcb_at and part.footprint.courtyard):
            return None
        cx1, cy1, cx2, cy2 = part.footprint.courtyard
        px, py = part.pcb_at
        back = part.pcb_layer == "B.Cu"
        th = math.radians(part.pcb_rot)
        xs, ys = [], []
        for fx, fy in ((cx1, cy1), (cx2, cy1), (cx2, cy2), (cx1, cy2)):
            fy = -fy if back else fy  # the same mirror and turn as pad_boxes()
            xs.append(px + fx * math.cos(th) + fy * math.sin(th))
            ys.append(py - fx * math.sin(th) + fy * math.cos(th))
        return (min(xs), min(ys), max(xs), max(ys))

    def in_keepout(self, x: float, y: float, r: float) -> bool:
        """True when a via of radius `r` at (x, y) would touch any keepout. A via spans every layer,
        so a keepout on either face refuses it. Every path that places a via asks this (P17)."""
        return self.keepout_at(x, y, r) is not None

    def keepout_at(self, x: float, y: float, r: float) -> str | None:
        """The name of the first keepout a via of radius `r` at (x, y) would touch, or None. An area
        made with `copper=False` lets vias through."""
        return _area_at(self.keepouts, x, y, r)

    @staticmethod
    def circle(cx: float, cy: float, r: float, n: int = 24) -> list[tuple[float, float]]:
        """A circle as an `n`-sided polygon, for keepouts and zones."""
        return [
            (
                round(cx + r * math.cos(2 * math.pi * i / n), 4),
                round(cy + r * math.sin(2 * math.pi * i / n), 4),
            )
            for i in range(n)
        ]

    def zone(
        self,
        net: str,
        layers: tuple[str, ...] = ("B.Cu",),
        polygon: list[tuple[float, float]] | None = None,
        clearance: float | None = None,
        min_thickness: float = 0.25,
        connect: str = "thermal",
        thermal_gap: float = 0.25,
        thermal_bridge: float = 0.4,
    ) -> None:
        """A copper pour of `net` on `layers`, the whole board unless a polygon is given.

        KiCad fills it when the design is written (`write`); the router sees it as a plane, so the
        net's pads need no tracks on those layers. `connect` is "thermal" (reliefs) or "solid".
        """
        for layer in layers:
            self._check_layer("zone", layer)
        if connect not in ("thermal", "solid"):
            raise ValueError(f"zone connect must be thermal or solid, not {connect!r}")
        if polygon is None:
            polygon = self.outline_polygon(self.edge_clearance)
        # FreeRouting 1.9.0 read a plane of 2 points with `IntPoint: p_x is out of range` and waited at
        # its dialog to the time limit (tests/test_routeguard.py).
        if len({(float(p[0]), float(p[1])) for p in polygon}) < 3:
            raise ValueError(f"zone {net}: a polygon has 3 points or more that differ, not {polygon!r}")
        self.zones.append(
            {
                "net": net,
                "layers": tuple(layers),
                "polygon": [tuple(p) for p in polygon],
                "clearance": self.clearance if clearance is None else clearance,
                "min_thickness": min_thickness,
                "connect": connect,
                "thermal_gap": thermal_gap,
                "thermal_bridge": thermal_bridge,
            }
        )

    def net_class(
        self,
        name: str,
        nets: list[str],
        width: float | None = None,
        clearance: float | None = None,
        via: float | None = None,
        via_drill: float | None = None,
        route: str = "router",
    ) -> None:
        """A net class: its nets' track width, clearance and via, each the board's own where not given.
        The DSN hands the router each class's rule, and the project file KiCad's DRC the same. `route`
        is "router" (the router routes the nets to the class's rule) or "hand" (the router leaves them
        alone: the design draws them with track() and via(), and the router routes round that copper).
        A net is in 1 class; a class of 1 net is a rule for that net."""
        if not re.fullmatch(r"[A-Za-z0-9_.+-]+", name) or name.lower() in ("default", "kicad_default"):
            raise ValueError(
                f"net class {name!r}: letters, digits and _ . + - only, and not Default (the board's own)"
            )
        if route not in ("router", "hand"):
            raise ValueError(f"net class {name}: route={route!r}; write route='router' or route='hand'")
        if isinstance(nets, str) or not nets or not all(isinstance(n, str) and n for n in nets):
            raise ValueError(f"net class {name}: nets is a list of net names, as the parts name them")
        spec = {
            "width": self.track_width if width is None else float(width),
            "clearance": self.clearance if clearance is None else float(clearance),
            "via": self.via_size if via is None else float(via),
            "via_drill": self.via_drill if via_drill is None else float(via_drill),
        }
        for key, value in spec.items():
            if not value > 0:
                raise ValueError(f"net class {name}: {key} {value:g} is not above 0")
        if spec["via_drill"] >= spec["via"]:
            raise ValueError(
                f"net class {name}: via drill {spec['via_drill']:g} is not below via {spec['via']:g}"
            )
        for other, s in self.net_classes.items():
            twice = [n for n in nets if n in s["nets"] and other != name]
            if twice:
                raise ValueError(
                    f"net class {name}: {', '.join(twice)} already in class {other}; a net is in 1 class"
                )
        self.net_classes[name] = {
            **spec,
            "nets": list(nets),
            **({"route": "hand"} if route == "hand" else {}),
        }
        decisions.net_class(name, width)

    def route_problems(self) -> list[str]:
        """The hand copper a router cannot be handed, 1 line each: the net, the item, what is wrong and
        the fix. `route()` refuses a board that has one before it writes a file or starts the router.

        FreeRouting 1.9.0 shows a dialog after a board it read with a warning and waits for a click
        until its time limit (routers.RouterStuck). Each case here made it wait on the boards of
        tests/test_routeguard.py, which also holds the shapes beside each that it reads:
        - a via on a net no pad carries (`net with name ... not found`); a track on such a net is read,
          and board() then has no net to write it on;
        - 2 vias of 1 net at 1 point (`Multiple vias skipped`);
        - a track end on or past the board edge (`wire corner outside board`); refused from where
          KiCad's DRC fails it, the board's edge rule (board_rules) to its copper;
        - a track that ends on a corner of a closed loop of hand track of its width, with no pad and
          no via of the net there (`The normalization of net ... failed`). A track that ends on the
          middle of a side of the loop is read."""
        U = 10000  # the DSN's unit: 2 points the DSN writes with the same digits are 1 point
        waits = "FreeRouting 1.9.0 waits at a dialog until the time limit"
        problems: list[str] = []

        def pt(p: tuple[float, float]) -> str:
            return f"({p[0]:.4f}".rstrip("0").rstrip(".") + f", {p[1]:.4f}".rstrip("0").rstrip(".") + ")"

        def key(p: tuple[float, float]) -> tuple[int, int]:
            return (round(p[0] * U), round(p[1] * U))

        pads: dict[str, int] = {}
        for part in self.parts:
            if part.on_board and part.pcb_at and part.footprint:
                for net in part.nets.values():
                    name = self.pcb_net_name(net)
                    pads[name] = pads.get(name, 0) + 1
        # 1. Copper on a net no pad carries.
        items: dict[str, list[str]] = {}
        for net, a, b, _, layer in self.segments:
            if not pads.get(net):
                items.setdefault(net, []).append(f"track {pt(a)}-{pt(b)} on {layer}")
        for net, at, _, _ in self.vias:
            if not pads.get(net):
                items.setdefault(net, []).append(f"via at {pt(at)}")
        for net, found in items.items():
            more = f" ({len(found)} items on it)" if len(found) > 1 else ""
            problems.append(
                f"net {net}: {found[0]} is on a net no pad carries{more}; the board file has no such net, "
                f"and at a via of it {waits}. Fix: name a net a pad carries (check the spelling), or take "
                "the copper out."
            )
        # 2. 2 vias of 1 net at 1 point.
        at_point: dict[tuple[str, tuple[int, int]], int] = {}
        for net, at, _, _ in self.vias:
            at_point[(net, key(at))] = at_point.get((net, key(at)), 0) + 1
        for (net, k), n in at_point.items():
            if n > 1 and pads.get(net):
                problems.append(
                    f"net {net}: {n} vias at {pt((k[0] / U, k[1] / U))}; the router skips them with a "
                    f"warning, and {waits}. Fix: keep 1 via there."
                )
        # 3. A track end the DRC fails at the board edge; on or past the edge the router waits. The
        # distance is the board's own rule, as the project file carries it (`rules` may lay another
        # over `edge_clearance`): KiCad's DRC judges by that one.
        edge_rule = float(self.board_rules()["min_copper_edge_clearance"])
        for net, a, b, w, layer in self.segments:
            if not pads.get(net):
                continue
            need = edge_rule + w / 2
            out = next((p for p in (a, b) if not self.inside_outline(*p, need - 1e-6)), None)
            if out is not None:
                problems.append(
                    f"net {net}: track {pt(a)}-{pt(b)} on {layer} ends at {pt(out)} on {layer}, nearer the "
                    f"board edge than the edge clearance allows; KiCad's DRC fails it, and for an end on or "
                    f"past the edge {waits}. Fix: end the track {need:g} mm or more inside the outline."
                )
        # 4. A track that ends on a corner of a closed loop of hand track.
        boxes = None
        groups: dict[tuple[str, str, int], set[frozenset]] = {}
        for net, a, b, w, layer in self.segments:
            if pads.get(net) and key(a) != key(b):
                groups.setdefault((net, layer, round(w * U)), set()).add(frozenset((key(a), key(b))))
        for (net, layer, _), edges in groups.items():
            near: dict[tuple[int, int], set[tuple[int, int]]] = {}
            for edge in edges:
                u, v = tuple(edge)
                near.setdefault(u, set()).add(v)
                near.setdefault(v, set()).add(u)
            if all(len(n) < 3 for n in near.values()):
                continue

            def loops_back(u, v, near=near) -> bool:
                """Whether u reaches v without the track between them: that track is on a closed loop."""
                seen, todo = {u}, [u]
                while todo:
                    here = todo.pop()
                    for there in near[here]:
                        if here == u and there == v:
                            continue
                        if there == v:
                            return True
                        if there not in seen:
                            seen.add(there)
                            todo.append(there)
                return False

            for node, others in sorted(near.items()):
                if len(others) < 3 or not any(loops_back(node, other) for other in others):
                    continue
                x, y = node[0] / U, node[1] / U
                if any(n == net and key(at) == node for n, at, _, _ in self.vias):
                    continue
                boxes = self.pad_boxes() if boxes is None else boxes
                if any(
                    b.net == net and b.layer == layer and b.x1 <= x <= b.x2 and b.y1 <= y <= b.y2
                    for b in boxes
                ):
                    continue
                problems.append(
                    f"net {net}: {len(others)} tracks meet at {pt((x, y))} on {layer}, a corner of a closed "
                    f"loop of hand track; the router cannot join them (`The normalization of net '{net}' "
                    f"failed`), and {waits}. Fix: end the joining track on the middle of a side of the "
                    "loop, not on its corner, or open the loop."
                )
        return problems

    def connections(self) -> int:
        """The pad-to-pad connections the router is asked for: each net of 2 or more pads on placed
        parts, less 1. The time limit of a route nobody gave one follows it (routers.sane_seconds)."""
        pins: dict[str, int] = {}
        for part in self.parts:
            if part.on_board and part.pcb_at and part.footprint:
                for net in part.nets.values():
                    pins[net] = pins.get(net, 0) + 1
        return sum(n - 1 for n in pins.values() if n >= 2)

    def hand_classes(self) -> tuple[str, ...]:
        """The net classes the router leaves alone (net_class(..., route="hand"))."""
        return tuple(name for name, s in self.net_classes.items() if s.get("route") == "hand")

    def class_notes(self) -> list[str]:
        """1 line for each net a class names and no part carries: a misspelt net is routed by the
        board's own rule, and a misspelt hand net by the router."""
        have = set(self.net_names())
        return [
            f"class {name} names {net}, which no part has"
            for name, s in self.net_classes.items()
            for net in s["nets"]
            if net not in have
        ]

    def why_open(self, report: dict, seed: bool = True, auto: bool = False) -> list[dict]:
        """What a route left open, 1 row per net with a likely cause the design can change: the net's
        class is routed by hand; its class's track is too wide to reach an end pad; an end pad is walled
        in (every way out within EXIT_REACH mm meets another net's copper on every layer it is on); or
        no lane (the straight line between the ends meets other nets' copper on every routing layer,
        and those nets are named). Else the router gave up with room left. Read after a route, from the
        DRC report of the board written with the route's copper. A class too wide for an end pad is
        named last: FreeRouting 1.9.0 necks a track down at the pad, so it is the cause only where no
        other is seen. With `seed` False (a board router, which takes no --seed) the last cause leads
        straight to the placement; with `auto` (a DSN router's route where a board router is installed)
        it names `--router auto` first, which hands the board to that router after this one."""
        rows: dict[str, dict] = {}
        boxes = self.pad_boxes()
        layers = self.routing_layers()
        for item in open_items(report):
            net = item["net"]
            row = rows.setdefault(net, {"net": net.removeprefix("/"), "open": 0, "ends": [], "cause": ""})
            row["open"] += 1
            names = [
                f"{e['ref']}.{e['pad']}" if e["ref"] else e["what"].split(" on ")[0] for e in item["ends"]
            ]
            if len(item["ends"]) == 2 and not row["ends"]:
                (ax, ay), (bx, by) = item["ends"][0]["at"], item["ends"][1]["at"]
                row["ends"] = names
                row["mm"] = round(math.hypot(bx - ax, by - ay), 2)
            if not row["cause"]:
                row["cause"] = self._open_cause(net, item["ends"], boxes, layers, seed, auto)
        return list(rows.values())

    def _open_cause(
        self,
        net: str,
        ends: list[dict],
        boxes: list[PadBox],
        layers: list[str],
        seed: bool = True,
        auto: bool = False,
    ) -> str:
        spec = self.class_of(net)
        if spec.get("route") == "hand":
            return f"class {spec['name']} is routed by hand: draw it with d.track and d.via"
        width, clear = spec["width"], spec["clearance"]
        tracks = [(n, a, b, w, ly) for n, a, b, w, ly in self.segments if n != net]
        vias = [(n, at, size) for n, at, size, _ in self.vias if n != net]
        others = [b for b in boxes if b.net != net]

        def corners(b: PadBox) -> list[tuple[float, float]]:
            return [(b.x1, b.y1), (b.x2, b.y1), (b.x2, b.y2), (b.x1, b.y2)]

        def hits(a, b, layer: str, room: float, past: tuple[str, ...] = ()) -> set[str]:
            """The nets whose copper on `layer` comes within `room` of the segment a-b; the pads of the
            parts `past` names are left out (a track goes round its own part's pads)."""
            found = {n for n, s, e, w, ly in tracks if ly == layer and _segs_dist(a, b, s, e) < room + w / 2}
            found |= {n for n, at, size in vias if _seg_dist(at, a, b) < room + size / 2}
            found |= {
                o.net or "no net"
                for o in others
                if o.layer == layer and o.ref not in past and _seg_polygon_dist(a, b, corners(o)) < room
            }
            return found

        edge = self.outline_polygon(self.edge_clearance)
        wide = ""
        for end in ends:
            if not end["ref"]:
                continue
            mine = [b for b in boxes if b.ref == end["ref"] and b.number == end["pad"] and b.layer in layers]
            if not mine:
                continue
            pad = mine[0]
            cx, cy = (pad.x1 + pad.x2) / 2, (pad.y1 + pad.y2) / 2
            # A track ends on the pad. The widest that can: twice the room from the point of the pad
            # farthest from its part's other pads (its corners, edge middles and centre), less the
            # clearance.
            neighbours = [corners(o) for o in others if o.layer == pad.layer and o.ref == pad.ref]
            spots = [(x, y) for x in (pad.x1, cx, pad.x2) for y in (pad.y1, cy, pad.y2)]
            room = max(
                (min((_seg_polygon_dist(s, s, n) for n in neighbours), default=math.inf) for s in spots),
                default=math.inf,
            )
            if width / 2 + clear > room + 1e-9 and not wide:
                fits = max(0.0, 2 * (room - clear))
                wide = (
                    f"class {spec['name']}'s {fmt(width)} mm track does not fit at {pad.ref}.{pad.number}: "
                    f"{fmt(fits)} mm fits beside its neighbours; narrow the class or give the pad its own"
                )
            # FreeRouting 1.9.0 necks a track down to the pad's own width at the pad (a 2 mm class
            # left a 0402 at 0.54 mm), so the way out is looked for at that width.
            neck = min(width, pad.x2 - pad.x1, pad.y2 - pad.y1)
            reach = max(pad.x2 - pad.x1, pad.y2 - pad.y1) / 2 + EXIT_REACH
            walls: set[str] = set()
            free = False
            for layer in [b.layer for b in mine]:
                for k in range(EXIT_RAYS):
                    a = 2 * math.pi * k / EXIT_RAYS
                    far = (cx + reach * math.cos(a), cy + reach * math.sin(a))
                    start = (
                        cx + 0.5 * min(pad.x2 - pad.x1, pad.y2 - pad.y1) * math.cos(a),
                        cy + 0.5 * min(pad.x2 - pad.x1, pad.y2 - pad.y1) * math.sin(a),
                    )
                    met = hits(start, far, layer, neck / 2 + clear)
                    if not _inside_polygon(far[0], far[1], edge):
                        met.add("the board edge")
                    if met:
                        walls |= met
                    else:
                        free = True
                        break
                if free:
                    break
            if not free:
                return (
                    f"{pad.ref}.{pad.number} is walled in: every way out within {fmt(EXIT_REACH)} mm meets "
                    f"{', '.join(sorted(n.removeprefix('/') for n in walls))}; move a part or that copper"
                )
        if len(ends) == 2:
            a, b = ends[0]["at"], ends[1]["at"]
            past = (ends[0]["ref"], ends[1]["ref"])
            met = {layer: hits(a, b, layer, width / 2 + clear, past) for layer in layers}
            if all(met.values()):
                crossed = sorted({n.removeprefix("/") for found in met.values() for n in found})
                shown = ", ".join(crossed[:4]) + (f" and {len(crossed) - 4} more" if len(crossed) > 4 else "")
                return (
                    f"no lane: the line between the ends meets other nets' copper on every layer ({shown}); "
                    "place the parts nearer or leave a lane"
                )
        if wide:
            return wide
        # Placement first: the open ends' parts given room or turned is what holds a route on the next
        # run, and a hand track is the way back to coordinates typed into the design.
        parts = sorted({e["ref"] for e in ends if e.get("ref")}, key=str)
        named = " and ".join(parts) if parts else "the parts at its ends"
        # A seed is a routed board of the version before; a first route has none to give.
        again = (
            "route with --router auto; if it stays open, give "
            if auto
            else "route again with --seed <the version before's routed board>, where there is one; if it "
            "stays open, give "
            if seed
            else "give "
        )
        return (
            f"the router gave up with room left: {again}"
            f"{named} room or turn them (rules.margin, rules.rotations, a near rule) and place again; "
            "draw it with d.track only where no placement holds it"
        )

    def class_of(self, pcb_net: str) -> dict:
        for name, spec in self.net_classes.items():
            if pcb_net in [self.pcb_net_name(n) for n in spec["nets"]]:
                return {"name": name, **spec}
        return {
            "name": "Default",
            "width": self.track_width,
            "clearance": self.clearance,
            "via": self.via_size,
            "via_drill": self.via_drill,
            "nets": [],
        }

    # ---- schematic

    def _pin_point(self, part: Part, pin: Pin) -> tuple[float, float, float, float]:
        """Connection point in schematic coordinates plus the outward unit vector."""
        vx, vy = rot_vec(pin.x, -pin.y, part.sch_rot)
        x = part.sch_at[0] + vx
        y = part.sch_at[1] + vy
        a = math.radians(pin.angle)
        dx, dy = rot_vec(-math.cos(a), math.sin(a), part.sch_rot)  # outward, schematic y down
        return x, y, round(dx), round(dy)

    @staticmethod
    def _sheet_box(
        sym: Symbol, at: tuple[float, float], rot: int, box: tuple[float, float, float, float] | None = None
    ) -> tuple[float, float, float, float]:
        """A symbol's body (or `box`, a part of it in library coordinates) on the sheet (y down) at a
        position and angle."""
        x0, y0, x1, y1 = box or symbol_box(sym)
        pts = [rot_vec(x, -y, rot) for x, y in ((x0, y0), (x1, y0), (x1, y1), (x0, y1))]
        xs = [at[0] + p[0] for p in pts]
        ys = [at[1] + p[1] for p in pts]
        return min(xs), min(ys), max(xs), max(ys)

    def _field_spots(
        self,
        sym: Symbol,
        at: tuple[float, float],
        rot: int,
        texts: list[str],
        sides: set[tuple[int, int]],
        fields: tuple[str, ...] = ("Reference", "Value"),
    ) -> list[tuple[float, float]]:
        """Where each of `fields` (showing `texts`) starts, its left end at mid-height, so it reads level
        beside the body: the library's own spot for a symbol at 0 whose field is level, otherwise a side
        no pin leaves from, right, left, above, below in that order. `sides` holds the pins' outward
        directions."""
        x0, y0, x1, y1 = self._sheet_box(sym, at, rot)
        widths = [len(t) * TEXT_ADVANCE for t in texts]
        lib = {atoms(p)[0]: p for p in children(sym.node, "property")}
        spots: list[tuple[float, float]] = []
        names = fields
        if rot == 0 and all(n in lib and len(atoms(child(lib[n], "at"))) > 2 for n in names):
            for name, w in zip(names, widths, strict=True):
                fx, fy, fa = (num(v) for v in atoms(child(lib[name], "at"))[:3])
                if fa != 0:
                    break
                eff = child(lib[name], "effects")
                just = atoms(child(eff, "justify")) if eff is not None and child(eff, "justify") else []
                sx = at[0] + fx - (0 if "left" in just else w if "right" in just else w / 2)
                spots.append((round(sx, 3), round(at[1] - fy, 3)))
            if len(spots) == len(texts):
                return spots
            spots = []
        cy, cx = (y0 + y1) / 2, (x0 + x1) / 2
        rows = [cy - 1.27 * (len(texts) - 1) + 2.54 * i for i in range(len(texts))]
        if (1, 0) not in sides:
            return [(round(x1 + 0.635, 3), round(r, 3)) for r in rows]
        if (-1, 0) not in sides:
            return [(round(x0 - 0.635 - w, 3), round(r, 3)) for r, w in zip(rows, widths, strict=True)]
        if (0, -1) not in sides:
            top = y0 - 1.27 - 2.54 * (len(texts) - 1)
            return [(round(cx - w / 2, 3), round(top + 2.54 * i, 3)) for i, w in enumerate(widths)]
        if (0, 1) not in sides:
            return [(round(cx - w / 2, 3), round(y1 + 1.905 + 2.54 * i, 3)) for i, w in enumerate(widths)]
        return [(round(x0, 3), round(y0 - 1.27, 3)), (round(x0, 3), round(y1 + 1.905, 3))][: len(texts)]

    def schematic(self) -> str:
        self.check_power_nets()
        ns = self.namespace
        root = uid(ns, "sheet/root")
        lib_symbols: dict[str, Node] = {}
        body: list[Node] = []
        power_counter = 0
        symbols_used: list[tuple[str, Symbol]] = []

        for part in self.parts:
            lib_symbols.setdefault(part.symbol.lib_id, part.symbol.node)
            symbols_used.append((part.ref, part.symbol))

        def power_symbol(net: str, x: float, y: float, key: str) -> None:
            nonlocal power_counter
            power_counter += 1
            sym = self._power_symbol(net)
            lib_symbols.setdefault(sym.lib_id, sym.node)
            ref = f"#PWR{power_counter:02d}"
            body.append(
                self._symbol_instance(ref, sym, net, "", (x, y), root, key, hidden_fields=True, in_bom=False)
            )

        for part in self.parts if not self.sch_wires else ():
            places = None
            if part.sch_rot:
                sides = {self._pin_point(part, p)[2:] for p in part.symbol.pins if not p.hidden and p.number}
                spots = self._field_spots(
                    part.symbol, part.sch_at, part.sch_rot, [part.ref, part.value], sides
                )
                places = dict(zip(("Reference", "Value"), spots, strict=True))
            body.append(
                self._symbol_instance(
                    part.ref,
                    part.symbol,
                    part.value,
                    part.footprint.lib_id if part.footprint else "",
                    part.sch_at,
                    root,
                    f"symbol/{part.ref}",
                    part.descr,
                    part.datasheet,
                    in_bom=part.in_bom,
                    rot=part.sch_rot,
                    places=places,
                )
            )
            for pin in part.symbol.pins:
                if pin.hidden or not pin.number:
                    continue
                x, y, dx, dy = self._pin_point(part, pin)
                net = part.nets.get(pin.number)
                if net is None:
                    body.append(
                        [
                            "no_connect",
                            ["at", fmt(x), fmt(y)],
                            ["uuid", uid(ns, f"nc/{part.ref}/{pin.number}")],
                        ]
                    )
                    continue
                ex, ey = x + dx * part.stub, y + dy * part.stub
                body.append(
                    [
                        "wire",
                        ["pts", ["xy", fmt(x), fmt(y)], ["xy", fmt(ex), fmt(ey)]],
                        ["stroke", ["width", "0"], ["type", "default"]],
                        ["uuid", uid(ns, f"stub/{part.ref}/{pin.number}")],
                    ]
                )
                if net in self.power_nets:
                    power_symbol(net, ex, ey, f"pwr/{part.ref}/{pin.number}")
                else:
                    body.append(self._label(net, ex, ey, dx, dy, uid(ns, f"label/{part.ref}/{pin.number}")))

        # PWR_FLAG pairs: a flag wired to a power symbol drives the net for ERC.
        flag_sym = self.symbol(f"{POWER_LIB}:PWR_FLAG")
        lib_symbols.setdefault(flag_sym.lib_id, flag_sym.node)
        fx, fy = 20.32, 20.32
        if self.sch_wires:
            self._wired(root, lib_symbols, body)
        for i, net in enumerate(self.flagged_nets if not self.sch_wires else ()):
            x = fx + i * 12.7
            body.append(
                self._symbol_instance(
                    f"#FLG{i + 1:02d}",
                    flag_sym,
                    "PWR_FLAG",
                    "",
                    (x, fy),
                    root,
                    f"flag/{net}",
                    hidden_fields=True,
                    in_bom=False,
                )
            )
            body.append(
                [
                    "wire",
                    ["pts", ["xy", fmt(x), fmt(fy)], ["xy", fmt(x), fmt(fy + 2.54)]],
                    ["stroke", ["width", "0"], ["type", "default"]],
                    ["uuid", uid(ns, f"flagwire/{net}")],
                ]
            )
            power_symbol(net, x, fy + 2.54, f"flagpwr/{net}")

        sch: Node = [
            "kicad_sch",
            ["version", str(SCH_VERSION)],
            ["generator", Q("eeschema")],
            ["generator_version", Q("9.0")],
            ["uuid", root],
            ["paper", Q(self.sheet)],
        ]
        if self.title:
            sch.append(["title_block", ["title", Q(self.title)], ["company", Q("Via")]])
        sch.append(["lib_symbols", *lib_symbols.values()])
        sch.extend(body)
        # A text item that starts with a dot is a SPICE line to KiCad: it copies each into the netlist
        # it exports. They stand in the sheet's bottom left corner, the first on top.
        height = SHEETS.get(self.sheet, SHEETS["A3"])[1]
        for i, line in enumerate(self.sim_directives):
            sch.append(
                [
                    "text",
                    Q(line),
                    ["exclude_from_sim", "no"],
                    ["at", "25.4", fmt(height - 25.4 - 2.54 * (len(self.sim_directives) - 1 - i)), "0"],
                    ["effects", ["font", ["size", "1.27", "1.27"]], ["justify", "left", "bottom"]],
                    ["uuid", uid(ns, f"simtext/{i}")],
                ]
            )
        sch.append(["sheet_instances", ["path", Q("/"), ["page", Q("1")]]])
        sch.append(["embedded_fonts", "no"])
        return dumps(sch) + "\n"

    def _wired(self, root: Q, lib_symbols: dict[str, Node], body: list[Node]) -> None:
        """The parts, power symbols, labels and wires of a wired schematic (`sch_wires`).

        Every pin gets one cell of wire out of its end (its exit). A power pin's exit takes a power
        symbol pointing away from the part, and the exits of neighbouring pins of one power net on one
        side of a part share a wire and a symbol. A net in `sch_label_nets` or with one pin gets a label
        on each exit. Every other net is wired, shortest first, by growing a tree from one pin to the
        nearest pin left; a pin no path reaches gets a label, and so does the tree it was cut from.
        """
        ns = self.namespace
        g = SCH_GRID
        if self.sheet not in SHEETS:
            raise ValueError(f"sheet must be one of {', '.join(SHEETS)}, not {self.sheet!r}")
        w, h = SHEETS[self.sheet]
        r = SchRouter(int(w / g), int(h / g), round(12.7 / g))
        for i in range(int((w - 122) / g), int(w / g) + 1):  # the title block, bottom right
            for j in range(int((h - 46) / g), int(h / g) + 1):
                r.blocked.add((i, j))

        def cell(x: float, y: float, what: str) -> Cell:
            i, j = round(x / g), round(y / g)
            if abs(i * g - x) > 1e-3 or abs(j * g - y) > 1e-3:
                raise ValueError(f"{what} at {x:.3f}, {y:.3f} is off the {g} mm grid; move the part")
            return (i, j)

        def cells_in(box: tuple[float, float, float, float]) -> list[Cell]:
            x0, y0, x1, y1 = box
            return [
                (i, j)
                for i in range(math.ceil(x0 / g - 1e-6), math.floor(x1 / g + 1e-6) + 1)
                for j in range(math.ceil(y0 / g - 1e-6), math.floor(y1 / g + 1e-6) + 1)
            ]

        def area(box: tuple[float, float, float, float], soft: float | None = None) -> None:
            for c in cells_in(box):
                if soft is None:
                    r.blocked.add(c)
                else:
                    r.soft[c] = max(r.soft.get(c, 0.0), soft)

        def text_area(x: float, y: float, text: str) -> None:
            area((x, y - 0.635, x + len(text) * TEXT_ADVANCE, y + 0.635), SchRouter.TEXT)

        anchors: set[Cell] = set()  # power symbols and labels: wire ends that are not pins
        names: set[Cell] = set()  # the labels that name a wired net, on a run of its wire
        labelled: dict[str, list[Cell]] = {}

        def label(net: str, p: Cell, e: Cell, key: str) -> None:
            r.add_path(net, [p, e])
            dx, dy = e[0] - p[0], e[1] - p[1]
            body.append(self._label(net, e[0] * g, e[1] * g, dx, dy, uid(ns, key)))
            anchors.add(e)
            labelled.setdefault(net, []).append(e)
            length = len(net) * TEXT_ADVANCE
            x, y = e[0] * g, e[1] * g
            if dx:  # level text above the wire's line
                area((min(x, x + dx * length), y - 1.27, max(x, x + dx * length), y), SchRouter.TEXT)
            else:
                area((x - 1.27, min(y, y + dy * length), x, max(y, y + dy * length)), SchRouter.TEXT)

        power_count = 0

        def power(net: str, e: Cell, d: tuple[int, int], key: str) -> None:
            """A power symbol on the wire end e, pointing along d; moved out along d, the wire with it,
            while its drawing would land on something already on the sheet."""
            nonlocal power_count
            power_count += 1
            sym = self._power_symbol(net)
            lib_symbols.setdefault(sym.lib_id, sym.node)
            y0, y1 = symbol_box(sym)[1::2]
            natural = (0, 1) if y0 + y1 < 0 else (0, -1)  # where the symbol's drawing hangs from its pin
            rot = next(t for t in (0, 90, 180, 270) if tuple(round(v) for v in rot_vec(*natural, t)) == d)
            a = e
            a, run = e, [e]
            for k in range(5):
                cand = [(e[0] + d[0] * i, e[1] + d[1] * i) for i in range(k + 1)]
                if not all(r.free(c, net) and (c == e or c not in r.ends) for c in cand):
                    break  # the wire out would touch something: no further
                drawn = cells_in(self._sheet_box(sym, (cand[-1][0] * g, cand[-1][1] * g), rot))
                if all(
                    c not in r.blocked and c not in r.node and not r.along(c, 0) and not r.along(c, 1)
                    for c in drawn
                    if c != cand[-1]
                ):
                    a, run = cand[-1], cand
                    break
            # with no clear spot the symbol stays on e and only its drawing overlaps: a symbol joins
            # the sheet at its pin, so the overlap is untidy but never a connection
            if len(run) > 1:
                r.add_path(net, run)
            at = (a[0] * g, a[1] * g)
            area(self._sheet_box(sym, at, rot))
            r.blocked.discard(a)
            (spot,) = self._field_spots(sym, at, rot, [net], {(-d[0], -d[1])}, ("Value",))
            text_area(*spot, net)
            anchors.add(a)
            labelled.setdefault(net, []).append(a)  # power symbols of one name join, as labels do
            body.append(
                self._symbol_instance(
                    f"#PWR{power_count:02d}",
                    sym,
                    net,
                    "",
                    at,
                    root,
                    key,
                    in_bom=False,
                    rot=rot,
                    places={"Value": spot},
                    hidden=("Reference",),
                )
            )

        # parts and their pins
        terminals: dict[str, list[tuple[Cell, Cell, str, str]]] = {}  # net -> (end, exit, ref, "REF pin N")
        pin_ends: set[Cell] = set()
        for part in self.parts:
            sym = part.symbol
            for bank in symbol_banks(sym):  # a banked symbol's rectangles each, else its body
                box = self._sheet_box(sym, part.sch_at, part.sch_rot, bank)
                area((box[0] - g, box[1] - g, box[2] + g, box[3] + g), SchRouter.NEAR)
                area(box)
            sides: set[tuple[int, int]] = set()
            for pin in sym.pins:
                if pin.hidden or not pin.number:
                    continue
                x, y, dx, dy = self._pin_point(part, pin)
                sides.add((dx, dy))
                what = f"{part.ref} pin {pin.number}"
                p = cell(x, y, what)
                for k in range(1, round(pin.length / g)):  # the pin's own line, from its end to the body
                    r.blocked.add((p[0] - dx * k, p[1] - dy * k))
                net = part.nets.get(pin.number, f"~nc/{part.ref}/{pin.number}")
                if r.node.get(p, net) != net:
                    raise ValueError(f"{what}: its end touches another net's pin; move the part")
                r.node[p] = net
                r.ends.add(p)
                if pin.number not in part.nets:
                    body.append(
                        [
                            "no_connect",
                            ["at", fmt(x), fmt(y)],
                            ["uuid", uid(ns, f"nc/{part.ref}/{pin.number}")],
                        ]
                    )
                    continue
                pin_ends.add(p)
                t = terminals.setdefault(net, [])
                if all(o[0] != p for o in t):  # stacked pins of one net are one connection
                    t.append((p, (p[0] + dx, p[1] + dy), part.ref, what))
            texts = [part.ref, part.value]
            spots = self._field_spots(sym, part.sch_at, part.sch_rot, texts, sides)
            for (sx, sy), text in zip(spots, texts, strict=True):
                text_area(sx, sy, text)
            body.append(
                self._symbol_instance(
                    part.ref,
                    sym,
                    part.value,
                    part.footprint.lib_id if part.footprint else "",
                    part.sch_at,
                    root,
                    f"symbol/{part.ref}",
                    part.descr,
                    part.datasheet,
                    in_bom=part.in_bom,
                    rot=part.sch_rot,
                    places=dict(zip(("Reference", "Value"), spots, strict=True)),
                )
            )
        for net, terms in sorted(terminals.items()):
            for _, e, _, what in terms:
                if not r.free(e, net) or e in r.ends:
                    raise ValueError(f"{what}: the cell beside its end is taken; move the part")
                r.node[e] = net

        # power flags, top left, as the stub-and-label schematic has them
        flag_sym = self.symbol(f"{POWER_LIB}:PWR_FLAG")
        for i, net in enumerate(self.flagged_nets):
            fx, fy = 20.32 + i * 12.7, 20.32
            f, a = cell(fx, fy, f"PWR_FLAG of {net}"), cell(fx, fy + 2.54, f"PWR_FLAG of {net}")
            area(self._sheet_box(flag_sym, (fx, fy), 0))
            r.blocked.discard(f)
            body.append(
                self._symbol_instance(
                    f"#FLG{i + 1:02d}",
                    flag_sym,
                    "PWR_FLAG",
                    "",
                    (fx, fy),
                    root,
                    f"flag/{net}",
                    hidden_fields=True,
                    in_bom=False,
                )
            )
            r.add_path(net, [f, (f[0], f[1] + 1), a])
            power(net, a, (0, 1), f"flagpwr/{net}")

        # power pins: a symbol on each run of neighbouring exits
        for net in sorted(n for n in terminals if n in self.power_nets):
            sides_of: dict[tuple[str, tuple[int, int]], list[tuple[Cell, Cell]]] = {}
            for p, e, ref, _ in terminals.pop(net):
                sides_of.setdefault((ref, (e[0] - p[0], e[1] - p[1])), []).append((p, e))
            for (ref, d), items in sorted(sides_of.items()):
                along = 1 if d[0] else 0  # the coordinate that runs along the side
                items.sort(key=lambda t: (t[1][along], t[1][1 - along]))
                runs = [[items[0]]]
                for p, e in items[1:]:
                    q = runs[-1][-1][1]
                    gap = e[along] - q[along]
                    between = [
                        (q[0] + (k if along == 0 else 0), q[1] + (k if along == 1 else 0))
                        for k in range(1, gap)
                    ]
                    if e[1 - along] == q[1 - along] and gap <= 2 and all(r.free(c, net) for c in between):
                        runs[-1].append((p, e))
                    else:
                        runs.append([(p, e)])
                for run in runs:
                    for p, e in run:
                        r.add_path(net, [p, e])
                    first, last = run[0][1], run[-1][1]
                    if first != last:
                        r.add_path(
                            net,
                            [
                                (first[0] + (k if along == 0 else 0), first[1] + (k if along == 1 else 0))
                                for k in range(last[along] - first[along] + 1)
                            ],
                        )
                    power(net, first, d, f"pwr/{ref}/{first[0]}/{first[1]}")

        # labels where asked, and on one-pin nets
        for net in sorted(terminals):
            terms = terminals[net]
            if net in self.sch_label_nets or len(terms) == 1:
                for p, e, _, what in terminals.pop(net):
                    label(net, p, e, f"label/{what}")

        # wires, the shortest nets first
        def spread(terms: list) -> tuple[int, str]:
            xs = [t[1][0] for t in terms]
            ys = [t[1][1] for t in terms]
            return max(xs) - min(xs) + max(ys) - min(ys)

        for net in sorted(terminals, key=lambda n: (spread(terminals[n]), n)):
            terms = sorted(terminals[net], key=lambda t: (t[1][0], t[1][1]))
            p0, e0, _, what0 = terms[0]
            r.add_path(net, [p0, e0])
            tree = {e0}
            left, failed = terms[1:], []
            while left:
                t = min(
                    left, key=lambda t: (min(abs(t[1][0] - c[0]) + abs(t[1][1] - c[1]) for c in tree), t[1])
                )
                left.remove(t)
                p, e = t[0], t[1]
                sources = {
                    c: None for c in tree if not any(n != net for axis in (0, 1) for n in r.along(c, axis))
                }
                path = r.route(net, sources, p, e)
                if path is None:
                    failed.append(t)
                    continue
                r.add_path(net, path)
                tree.update(path[:-1])
            if failed:
                for p, e, _, what in failed:
                    label(net, p, e, f"label/{what}")
                d0 = (e0[0] - p0[0], e0[1] - p0[1])
                body.append(self._label(net, e0[0] * g, e0[1] * g, d0[0], d0[1], uid(ns, f"label/{what0}")))
                anchors.add(e0)
                labelled.setdefault(net, []).append(e0)

        # Each wired net carries its name once, so KiCad's net is the board's and a reader sees it: a
        # label on a level run of its wire, never on a bend, a tee or a crossing (a label joins every
        # wire through its point), where its text covers the least.
        def covered(c: Cell) -> bool:
            return (
                c in r.blocked or r.soft.get(c, 0.0) >= SchRouter.TEXT or bool(r.along(c, 0) | r.along(c, 1))
            )

        for net in sorted(n for n in terminals if n not in labelled):
            reach = math.ceil(len(net) * TEXT_ADVANCE / g)
            best = None
            for (c, axis), n in sorted(r.edge.items()):
                # c inside a straight run: wire of this net on both sides, no end, bend or crossing at c
                before = ((c[0] - 1, c[1]), 0) if axis == 0 else ((c[0], c[1] - 1), 1)
                if n != net or r.edge.get(before) != net:
                    continue
                if c in r.node or any(o != net for o in r.along(c, 1 - axis)):
                    continue
                if axis == 0:  # level text above the wire, reading right
                    over = sum(covered((c[0] + k, c[1] - 1)) for k in range(reach + 1))
                else:  # text left of the wire, reading up
                    over = sum(covered((c[0] - 1, c[1] - k)) for k in range(reach + 1))
                key = (over, axis, c[1], c[0])
                if best is None or key < best[0]:
                    best = (key, c, (1, 0) if axis == 0 else (0, -1))
            if best is None:  # no level run: the name goes on the first pin's exit
                p0, e0 = sorted(terminals[net], key=lambda t: (t[1][0], t[1][1]))[0][:2]
                best = (None, e0, (e0[0] - p0[0], e0[1] - p0[1]))
            _, at, (dx, dy) = best
            body.append(self._label(net, at[0] * g, at[1] * g, dx, dy, uid(ns, f"name/{net}")))
            r.node[at] = net
            anchors.add(at)
            labelled.setdefault(net, []).append(at)
            names.add(at)

        # every net's wires in one piece, or each piece labelled
        for net in sorted(set(r.edge.values())):
            parent: dict[Cell, Cell] = {}

            def find(c: Cell, parent: dict[Cell, Cell] = parent) -> Cell:
                while parent.setdefault(c, c) != c:
                    parent[c] = parent[parent[c]]
                    c = parent[c]
                return c

            for (c, axis), n in r.edge.items():
                if n == net:
                    o = (c[0] + 1, c[1]) if axis == 0 else (c[0], c[1] + 1)
                    parent[find(c)] = find(o)
            pieces = {find(c) for c in parent}
            if len(pieces) > 1 and {find(c) for c in labelled.get(net, [])} != pieces:
                raise RuntimeError(f"schematic wiring: {net} came out in {len(pieces)} unlabelled pieces")
            segs, dots = r.segments(net, pin_ends | anchors, pin_ends | (anchors - names))
            for a, b in segs:
                body.append(
                    [
                        "wire",
                        ["pts", ["xy", fmt(a[0] * g), fmt(a[1] * g)], ["xy", fmt(b[0] * g), fmt(b[1] * g)]],
                        ["stroke", ["width", "0"], ["type", "default"]],
                        ["uuid", uid(ns, f"wire/{net}/{a}/{b}")],
                    ]
                )
            for c in dots:
                body.append(
                    [
                        "junction",
                        ["at", fmt(c[0] * g), fmt(c[1] * g)],
                        ["diameter", "0"],
                        ["color", "0", "0", "0", "0"],
                        ["uuid", uid(ns, f"junction/{net}/{c}")],
                    ]
                )

    def _label(self, net: str, x: float, y: float, dx: int, dy: int, u: Q) -> Node:
        if dx > 0:
            rot, justify = "0", ["justify", "left", "bottom"]
        elif dx < 0:
            rot, justify = "180", ["justify", "right", "bottom"]
        elif dy < 0:
            rot, justify = "90", ["justify", "left", "bottom"]
        else:
            rot, justify = "270", ["justify", "right", "bottom"]
        return [
            "label",
            Q(net),
            ["at", fmt(x), fmt(y), rot],
            ["effects", ["font", ["size", "1.27", "1.27"]], justify],
            ["uuid", u],
        ]

    def _symbol_instance(
        self,
        ref: str,
        sym: Symbol,
        value: str,
        footprint: str,
        at: tuple[float, float],
        root: Q,
        key: str,
        descr: str = "",
        datasheet: str = "~",
        hidden_fields: bool = False,
        in_bom: bool = True,
        rot: int = 0,
        places: dict[str, tuple[float, float]] | None = None,
        hidden: tuple[str, ...] = (),
    ) -> Node:
        """`places` puts a field's text start (left end, mid-height, from `_field_spots`) where given and
        level: KiCad adds the field's angle to the symbol's and flips its justification at 90 and 180,
        read from its plots. `hidden` hides those fields."""
        ns = self.namespace
        x, y = at
        hide = ["effects", ["font", ["size", "1.27", "1.27"]], ["hide", "yes"]]
        shown = [
            "effects",
            ["font", ["size", "1.27", "1.27"]],
            ["justify", "left" if rot in (0, 270) else "right"],
        ]
        # Default field positions: reference above-right, value below-right of the anchor.
        spots = {"Reference": (x + 1.27, y - 1.27), "Value": (x + 1.27, y + 1.27), **(places or {})}
        texts = {"Reference": ref, "Value": value}
        fields = [
            [
                "property",
                Q(name),
                Q(texts[name]),
                ["at", fmt(spots[name][0]), fmt(spots[name][1]), str(rot % 180)],
                hide if hidden_fields or name in hidden else shown,
            ]
            for name in ("Reference", "Value")
        ]
        node: Node = [
            "symbol",
            ["lib_id", Q(sym.lib_id)],
            ["at", fmt(x), fmt(y), str(rot)],
            ["unit", "1"],
            ["exclude_from_sim", "yes" if ref in self.not_simulated else "no"],
            ["in_bom", "yes" if in_bom else "no"],
            ["on_board", "no" if ref.startswith("#") else "yes"],
            ["dnp", "no"],
            ["uuid", uid(ns, key)],
            *fields,
        ]
        node.append(["property", Q("Footprint"), Q(footprint), ["at", fmt(x), fmt(y), "0"], hide])
        node.append(["property", Q("Datasheet"), Q(datasheet), ["at", fmt(x), fmt(y), "0"], hide])
        node.append(["property", Q("Description"), Q(descr), ["at", fmt(x), fmt(y), "0"], hide])
        for name, text in self._sim_fields(ref, sym):
            node.append(["property", Q(name), Q(text), ["at", fmt(x), fmt(y), "0"], hide])
        for pin in sym.pins:
            if pin.number:
                node.append(["pin", Q(pin.number), ["uuid", uid(ns, f"{key}/pin/{pin.number}")]])
        node.append(
            [
                "instances",
                ["project", Q(self.name), ["path", Q(f"/{root}"), ["reference", Q(ref)], ["unit", "1"]]],
            ]
        )
        return node

    # ---- board

    _FLIP_LAYERS = {
        "F.Cu": "B.Cu",
        "F.SilkS": "B.SilkS",
        "F.Mask": "B.Mask",
        "F.Paste": "B.Paste",
        "F.CrtYd": "B.CrtYd",
        "F.Fab": "B.Fab",
        "F.Adhes": "B.Adhes",
    }

    @classmethod
    def _flip(cls, node: Node) -> None:
        """Mirror a library footprint about the X axis onto the back side, the way KiCad's Flip does:
        y negated, angles negated, front layers swapped for back layers, text mirrored."""
        for item in node:
            if not isinstance(item, list) or not item:
                continue
            head = item[0]
            if head in ("layer", "layers"):
                item[1:] = [Q(cls._FLIP_LAYERS.get(str(a), str(a))) for a in item[1:]]
            elif head == "at":
                vals = atoms(item)
                item[:] = ["at", vals[0], fmt(-num(vals[1]))] + (
                    [fmt(-num(vals[2]))] if len(vals) > 2 else []
                )
            elif head in ("start", "end", "center", "mid", "xy"):
                vals = atoms(item)
                item[:] = [head, vals[0], fmt(-num(vals[1]))]
            elif head == "effects":
                just = child(item, "justify")
                if just is None:
                    item.append(["justify", "mirror"])
                elif "mirror" not in atoms(just):
                    just.append("mirror")
            if head in (
                "pad",
                "fp_text",
                "property",
                "fp_line",
                "fp_rect",
                "fp_circle",
                "fp_arc",
                "fp_poly",
                "pts",
                # A custom pad's copper: its shapes are in the pad's frame and mirror with it (M38).
                "primitives",
                "gr_poly",
                "gr_line",
                "gr_rect",
                "gr_circle",
                "gr_arc",
                "gr_curve",
            ):
                cls._flip(item)

    def _footprint_instance(self, part: Part, net_ids: dict[str, int]) -> Node:
        assert part.footprint and part.pcb_at
        ns = self.namespace
        fpn = copy.deepcopy(part.footprint.node)
        back = part.pcb_layer == "B.Cu"
        if back:
            self._flip(fpn)
        rot = part.pcb_rot
        x, y = part.pcb_at
        out: Node = [
            "footprint",
            Q(part.footprint.lib_id),
            ["layer", Q("B.Cu" if back else "F.Cu")],
            ["uuid", uid(ns, f"fp/{part.ref}")],
            ["at", fmt(x), fmt(y)] + ([fmt(rot)] if rot else []),
        ]
        for head in ("descr", "tags"):
            c = child(fpn, head)
            if c:
                out.append(c)
        # Properties: Reference and Value from the design, the rest from the library, each with a uuid.
        props = {atoms(p)[0]: p for p in children(fpn, "property")}
        for key_name, val in (("Reference", part.ref), ("Value", part.value)):
            p = copy.deepcopy(
                props.get(key_name)
                or ["property", Q(key_name), Q(val), ["at", "0", "0", "0"], ["layer", Q("F.Fab")]]
            )
            p[2] = Q(val)
            self._rotate_at(p, rot)
            if key_name == "Reference" and part.hide_ref and child(p, "hide") is None:
                p.insert(4, ["hide", "yes"])
            p.insert(3, ["uuid", uid(ns, f"fp/{part.ref}/{key_name}")])
            out.append(p)
        fab_hidden = ["effects", ["font", ["size", "1", "1"], ["thickness", "0.15"]]]
        out.append(
            [
                "property",
                Q("Datasheet"),
                Q(part.datasheet if part.datasheet != "~" else ""),
                ["at", "0", "0", fmt(rot)],
                ["layer", Q("F.Fab")],
                ["hide", "yes"],
                ["uuid", uid(ns, f"fp/{part.ref}/Datasheet")],
                fab_hidden,
            ]
        )
        out.append(
            [
                "property",
                Q("Description"),
                Q(part.descr),
                ["at", "0", "0", fmt(rot)],
                ["layer", Q("F.Fab")],
                ["hide", "yes"],
                ["uuid", uid(ns, f"fp/{part.ref}/Description")],
                fab_hidden,
            ]
        )
        # The symbol's Sim fields, hidden, as KiCad's own update from the schematic copies every field: a
        # footprint without them is a parity warning ("Missing symbol field 'Sim.Library'"). A part that
        # says nothing about simulation has none, and its footprint is written as before.
        for name, text in self._sim_fields(part.ref, part.symbol):
            out.append(
                [
                    "property",
                    Q(name),
                    Q(text),
                    ["at", "0", "0", fmt(rot)],
                    ["layer", Q("F.Fab")],
                    ["hide", "yes"],
                    ["uuid", uid(ns, f"fp/{part.ref}/{name}")],
                    fab_hidden,
                ]
            )
        out.append(["path", Q(f"/{uid(ns, f'symbol/{part.ref}')}")])
        out.append(["sheetname", Q("/")])
        out.append(["sheetfile", Q(f"{self.name}.kicad_sch")])
        attr = child(fpn, "attr")
        out.append(attr if attr else ["attr", "smd"])
        # Without the groups a net tie's own copper is a short of its 2 nets to KiCad.
        tie = child(fpn, "net_tie_pad_groups")
        if tie:
            out.append(tie)
        if part.zone_connect is not None:
            out.append(["zone_connect", str(part.zone_connect)])
        shape_i = 0
        for item in fpn[1:]:
            if not isinstance(item, list):
                continue
            head = item[0]
            if head in ("fp_line", "fp_rect", "fp_circle", "fp_arc", "fp_poly"):
                item = copy.deepcopy(item)
                item.append(["uuid", uid(ns, f"fp/{part.ref}/shape/{shape_i}")])
                shape_i += 1
                out.append(item)
            elif head == "fp_text":
                item = copy.deepcopy(item)
                self._rotate_at(item, rot)
                item.insert(3, ["uuid", uid(ns, f"fp/{part.ref}/text/{shape_i}")])
                shape_i += 1
                out.append(item)
        open_nets = self.unconnected_nets()
        for p in children(fpn, "pad"):
            p = copy.deepcopy(p)
            self._rotate_at(p, rot)
            number = str(p[1])
            net = part.nets.get(number)
            tail: Node = []
            # A part read from a board file (boardroute.read_board) has no symbol, so no pin type.
            pins = part.symbol.pins if part.symbol else ()
            pin = next((pp for pp in pins if pp.number == number), None)
            if net is not None:
                pcb_net = self.pcb_net_name(net)
                tail.append(["net", str(net_ids[pcb_net]), Q(pcb_net)])
            elif (part.ref, number) in open_nets:
                pcb_net = open_nets[(part.ref, number)]
                tail.append(["net", str(net_ids[pcb_net]), Q(pcb_net)])
            if pin and tail:
                tail.append(["pintype", Q(pin.etype)])
            tail.append(["uuid", uid(ns, f"fp/{part.ref}/pad/{number}/{len(tail)}")])
            if part.pad_room:
                tail.insert(-1, ["clearance", fmt(part.pad_room)])
            # KiCad writes net/pintype/uuid after the geometry tokens.
            p.extend(tail)
            out.append(p)
        out.append(["embedded_fonts", "no"])
        model = child(fpn, "model")
        if model and not any(m["replace"] for m in part.models):
            out.append(model)
        for m in part.models:
            out.append(
                [
                    "model",
                    Q(m["path"]),
                    ["offset", ["xyz", *(fmt(v) for v in m["offset"])]],
                    ["scale", ["xyz", *(fmt(v) for v in m["scale"])]],
                    ["rotate", ["xyz", *(fmt(v) for v in m["rotate"])]],
                ]
            )
        return out

    @staticmethod
    def _rotate_at(item: Node, rot: float) -> None:
        if not rot:
            return
        at = child(item, "at")
        if at is None:
            return
        vals = atoms(at)
        a = num(vals[2]) if len(vals) > 2 else 0.0
        at[:] = ["at", vals[0], vals[1], fmt((a + rot) % 360)]

    @staticmethod
    def _stackup(copper: list[str], thickness: float = 1.6) -> Node:
        """An FR4 stackup, 1.6 mm unless told otherwise: 35 um outer and 15 um inner copper; on a
        multilayer board 7628 prepreg (0.21 mm) under each outer layer and between core pairs, the
        cores sharing the rest; on two layers one core between the faces."""
        outer, inner_cu, prepreg = 0.035, 0.0152, 0.2104
        n = len(copper)
        if n == 2:
            prepreg = 0.0  # no prepreg: the one core is the board
        cores = max(n // 2 - 1, 1)
        rest = thickness - 2 * outer - (n - 2) * inner_cu - (n // 2) * prepreg
        core = round(rest / cores, 4)
        if core <= 0:
            raise ValueError(f"a {thickness} mm board is too thin for {n} copper layers")
        out: Node = [
            "stackup",
            ["layer", Q("F.SilkS"), ["type", Q("Top Silk Screen")]],
            ["layer", Q("F.Paste"), ["type", Q("Top Solder Paste")]],
            ["layer", Q("F.Mask"), ["type", Q("Top Solder Mask")], ["thickness", "0.01"]],
        ]
        for i, name in enumerate(copper):
            cu = outer if i in (0, n - 1) else inner_cu
            out.append(["layer", Q(name), ["type", Q("copper")], ["thickness", fmt(cu)]])
            if i < n - 1:
                kind, t = ("prepreg", prepreg) if i % 2 == 0 and n > 2 else ("core", core)
                out.append(
                    [
                        "layer",
                        Q(f"dielectric {i + 1}"),
                        ["type", Q(kind)],
                        ["thickness", fmt(t)],
                        ["material", Q("FR4")],
                        ["epsilon_r", "4.5"],
                        ["loss_tangent", "0.02"],
                    ]
                )
        out += [
            ["layer", Q("B.Mask"), ["type", Q("Bottom Solder Mask")], ["thickness", "0.01"]],
            ["layer", Q("B.Paste"), ["type", Q("Bottom Solder Paste")]],
            ["layer", Q("B.SilkS"), ["type", Q("Bottom Silk Screen")]],
            ["copper_finish", Q("None")],
            ["dielectric_constraints", "no"],
        ]
        return out

    def check_look(self) -> None:
        """Refuse a mask colour, a legend colour or a finish that KiCad's board setup does not name."""
        for name in ("mask_color", "silk_color"):
            value = getattr(self, name)
            if value and value not in COLOURS and not HEX_COLOUR_RE.fullmatch(value):
                raise ValueError(
                    f"{name} is {value!r}. KiCad names {', '.join(COLOURS)}. Any other colour is "
                    '"#RRGGBBAA": red, green, blue and opacity, 2 hexadecimal digits each.'
                )
        if self.copper_finish and self.copper_finish not in FINISHES:
            raise ValueError(f"copper_finish is {self.copper_finish!r}. KiCad names {', '.join(FINISHES)}.")

    def _look(self, stack: Node) -> Node:
        """A stackup with the design's mask colour, legend colour and finish, each where KiCad writes
        it: a layer's colour after its type, the finish in `copper_finish`."""
        self.check_look()
        colours = {
            "F.Mask": self.mask_color,
            "B.Mask": self.mask_color,
            "F.SilkS": self.silk_color,
            "B.SilkS": self.silk_color,
        }
        for item in stack[1:]:
            if item[0] == "layer" and colours.get(str(item[1])):
                item[:] = [c for c in item if not (isinstance(c, list) and c[0] == "color")]
                item.insert(3, ["color", Q(colours[str(item[1])])])
            elif item[0] == "copper_finish" and self.copper_finish:
                item[1] = Q(self.copper_finish)
        return stack

    def board(self) -> str:
        ns = self.namespace
        net_ids = self.net_ids()
        x1, y1, x2, y2 = self.outline
        copper = self.copper_names()
        self.routing_layers()  # refuses a plane layer that is not an inner layer
        inner = [[str(2 + 2 * i), Q(name), "signal"] for i, name in enumerate(copper[1:-1], start=1)]
        layers = [
            ["0", Q("F.Cu"), "signal"],
            *inner,
            ["2", Q("B.Cu"), "signal"],
            ["9", Q("F.Adhes"), "user", Q("F.Adhesive")],
            ["11", Q("B.Adhes"), "user", Q("B.Adhesive")],
            ["13", Q("F.Paste"), "user"],
            ["15", Q("B.Paste"), "user"],
            ["5", Q("F.SilkS"), "user", Q("F.Silkscreen")],
            ["7", Q("B.SilkS"), "user", Q("B.Silkscreen")],
            ["1", Q("F.Mask"), "user"],
            ["3", Q("B.Mask"), "user"],
            ["17", Q("Dwgs.User"), "user", Q("User.Drawings")],
            ["19", Q("Cmts.User"), "user", Q("User.Comments")],
            ["21", Q("Eco1.User"), "user", Q("User.Eco1")],
            ["23", Q("Eco2.User"), "user", Q("User.Eco2")],
            ["25", Q("Edge.Cuts"), "user"],
            ["27", Q("Margin"), "user"],
            ["31", Q("F.CrtYd"), "user", Q("F.Courtyard")],
            ["29", Q("B.CrtYd"), "user", Q("B.Courtyard")],
            ["35", Q("F.Fab"), "user"],
            ["33", Q("B.Fab"), "user"],
        ]
        plot = [
            "pcbplotparams",
            ["layerselection", "0x00000000_00000000_55555555_5755f5ff"],
            ["plot_on_all_layers_selection", "0x00000000_00000000_00000000_00000000"],
            ["disableapertmacros", "no"],
            ["usegerberextensions", "no"],
            ["usegerberattributes", "yes"],
            ["usegerberadvancedattributes", "yes"],
            ["creategerberjobfile", "yes"],
            ["dashed_line_dash_ratio", "12.000000"],
            ["dashed_line_gap_ratio", "3.000000"],
            ["svgprecision", "4"],
            ["plotframeref", "no"],
            ["mode", "1"],
            ["useauxorigin", "no"],
            ["hpglpennumber", "1"],
            ["hpglpenspeed", "20"],
            ["hpglpendiameter", "15.000000"],
            ["pdf_front_fp_property_popups", "yes"],
            ["pdf_back_fp_property_popups", "yes"],
            ["pdf_metadata", "yes"],
            ["pdf_single_document", "no"],
            ["dxfpolygonmode", "yes"],
            ["dxfimperialunits", "yes"],
            ["dxfusepcbnewfont", "yes"],
            ["psnegative", "no"],
            ["psa4output", "no"],
            ["plot_black_and_white", "yes"],
            ["plotinvisibletext", "no"],
            ["sketchpadsonfab", "no"],
            ["plotpadnumbers", "no"],
            ["hidednponfab", "no"],
            ["sketchdnponfab", "yes"],
            ["crossoutdnponfab", "yes"],
            ["subtractmaskfromsilk", "no"],
            ["outputformat", "1"],
            ["mirror", "no"],
            ["drillshape", "1"],
            ["scaleselection", "1"],
            ["outputdirectory", Q("")],
        ]
        pcb: Node = [
            "kicad_pcb",
            ["version", str(PCB_VERSION)],
            ["generator", Q("pcbnew")],
            ["generator_version", Q("9.0")],
            ["general", ["thickness", fmt(self.thickness)], ["legacy_teardrops", "no"]],
            ["paper", Q("A4")],
            ["layers", *layers],
            [
                "setup",
                # A two-layer board at the default thickness keeps KiCad's own stackup, as it always has,
                # unless the design names a colour or a finish: the stackup is where KiCad keeps them.
                *(
                    [self._look(self._stackup(copper, self.thickness))]
                    if len(copper) > 2
                    or abs(self.thickness - 1.6) > 1e-9
                    or self.mask_color
                    or self.silk_color
                    or self.copper_finish
                    else []
                ),
                ["pad_to_mask_clearance", "0"],
                ["allow_soldermask_bridges_in_footprints", "no"],
                ["tenting", "front", "back"],
                plot,
            ],
            ["net", "0", Q("")],
        ]
        for name, i in sorted(net_ids.items(), key=lambda kv: kv[1]):
            pcb.append(["net", str(i), Q(name)])
        for part in self.parts:
            if part.on_board and part.pcb_at:
                pcb.append(self._footprint_instance(part, net_ids))
        pcb.extend(self._edge_cuts(ns))
        for i, (cx1, cy1, cx2, cy2) in enumerate(self.cutouts):
            pcb.append(
                [
                    "gr_rect",
                    ["start", fmt(cx1), fmt(cy1)],
                    ["end", fmt(cx2), fmt(cy2)],
                    ["stroke", ["width", "0.1"], ["type", "default"]],
                    ["fill", "no"],
                    ["layer", Q("Edge.Cuts")],
                    ["uuid", uid(ns, f"edge/cutout/{i}")],
                ]
            )
        if self.title:
            pcb.append(
                [
                    "gr_text",
                    Q(self.title),
                    ["at", fmt(x1 + 1.5), fmt(y2 - 1.2), "0"],
                    ["layer", Q("F.SilkS")],
                    ["uuid", uid(ns, "title")],
                    ["effects", ["font", ["size", "0.8", "0.8"], ["thickness", "0.12"]], ["justify", "left"]],
                ]
            )
        for i, (text, tx, ty, layer, size, thickness) in enumerate(self.texts):
            effects: Node = [
                "effects",
                ["font", ["size", fmt(size), fmt(size)], ["thickness", fmt(thickness)]],
            ]
            if layer.startswith("B."):
                effects.append(["justify", "mirror"])
            pcb.append(
                [
                    "gr_text",
                    Q(text),
                    ["at", fmt(tx), fmt(ty), "0"],
                    ["layer", Q(layer)],
                    ["uuid", uid(ns, f"text/{i}")],
                    effects,
                ]
            )
        for i, (net, (sx, sy), (ex, ey), w, layer) in enumerate(self.segments):
            pcb.append(
                [
                    "segment",
                    ["start", fmt(sx), fmt(sy)],
                    ["end", fmt(ex), fmt(ey)],
                    ["width", fmt(w)],
                    ["layer", Q(layer)],
                    ["net", str(net_ids[net])],
                    ["uuid", uid(ns, f"seg/{i}")],
                ]
            )
        for i, (net, (vx, vy), size, drill) in enumerate(self.vias):
            pcb.append(
                [
                    "via",
                    ["at", fmt(vx), fmt(vy)],
                    ["size", fmt(size)],
                    ["drill", fmt(drill)],
                    ["layers", Q("F.Cu"), Q("B.Cu")],
                    ["net", str(net_ids[net])],
                    ["uuid", uid(ns, f"via/{i}")],
                ]
            )
        for i, z in enumerate(self.zones):
            pcb_net = self.pcb_net_name(z["net"])
            if pcb_net not in net_ids:
                raise KeyError(f"zone net {z['net']!r} is on no part")
            connect: Node = ["connect_pads", ["clearance", fmt(z["clearance"])]]
            if z["connect"] == "solid":
                connect.insert(1, "yes")
            pcb.append(
                [
                    "zone",
                    ["net", str(net_ids[pcb_net])],
                    ["net_name", Q(pcb_net)],
                    ["layers", *[Q(layer) for layer in z["layers"]]],
                    ["uuid", uid(ns, f"zone/{i}")],
                    ["hatch", "edge", "0.5"],
                    ["priority", "0"],
                    connect,
                    ["min_thickness", fmt(z["min_thickness"])],
                    ["filled_areas_thickness", "no"],
                    [
                        "fill",
                        "yes",
                        ["thermal_gap", fmt(z["thermal_gap"])],
                        ["thermal_bridge_width", fmt(z["thermal_bridge"])],
                    ],
                    ["polygon", ["pts", *[["xy", fmt(px), fmt(py)] for px, py in z["polygon"]]]],
                ]
            )
        for i, k in enumerate([*self.keepouts, *self.pullbacks()]):
            pcb.append(
                [
                    "zone",
                    ["net", "0"],
                    ["net_name", Q("")],
                    ["layers", *[Q(layer) for layer in k["layers"]]],
                    ["uuid", uid(ns, f"keepout/{i}")],
                    ["name", Q(k["name"])],
                    ["hatch", "edge", "0.5"],
                    ["connect_pads", ["clearance", "0"]],
                    ["min_thickness", "0.25"],
                    ["filled_areas_thickness", "no"],
                    [
                        "keepout",
                        [
                            "tracks",
                            "not_allowed" if k.get("copper", True) and not k.get("vias_only") else "allowed",
                        ],
                        ["vias", "not_allowed" if k.get("copper", True) else "allowed"],
                        ["pads", "allowed"],
                        ["copperpour", "not_allowed" if k.get("pours") else "allowed"],
                        ["footprints", "not_allowed" if k.get("parts") else "allowed"],
                    ],
                    ["fill", ["thermal_gap", "0.5"], ["thermal_bridge_width", "0.5"]],
                    ["polygon", ["pts", *[["xy", fmt(px), fmt(py)] for px, py in k["polygon"]]]],
                ]
            )
        if self.place_designators or self.designators:
            import legend  # tools/legend.py reads the board this method builds

            self.legend_notes = legend.lay(pcb, self.fab or None, self.designators, self.place_designators)
        pcb.append(["embedded_fonts", "no"])
        return dumps(pcb) + "\n"

    # ---- project

    def board_rules(self) -> dict:
        """The board's design rules as the project file carries them: Via's defaults, raised
        to the fab's board-wide minimums where `fab` names one, with `rules` laid over them. The key
        order is the file's; changing it changes every project."""
        base = {
            "min_clearance": 0.0,
            "min_connection": 0.0,
            "min_copper_edge_clearance": self.edge_clearance,
            "min_hole_clearance": 0.25,
            "min_hole_to_hole": 0.25,
            "min_microvia_diameter": 0.2,
            "min_microvia_drill": 0.1,
            "min_resolved_spokes": 2,
            "min_silk_clearance": 0.0,
            "min_text_height": 0.8,
            "min_text_thickness": 0.08,
            "min_through_hole_diameter": 0.3,
            "min_track_width": 0.0,
            "min_via_annular_width": 0.1,
            "min_via_diameter": 0.5,
            "solder_mask_to_copper_clearance": 0.0,
            "use_height_for_length_calcs": True,
        }
        if self.fab:
            for key, value in fab_minimums(fab_rules(self.fab).read_text(encoding="utf-8")).items():
                base[key] = max(base[key], value)
        return {**base, **self.rules}

    def hole_clearances(self) -> dict[str, float]:
        """The hole-to-copper distance the DRC asks on each copper layer, in mm: the board's own
        minimum, raised by each of the fab's rules that names the layer, such as Sierra's 13 mil
        inner drill to copper (M79). A rule with a condition stays the DRC's alone."""
        key = (self.fab, tuple(sorted(self.rules.items())), self.copper_layers)
        if self._holes_cache and self._holes_cache[0] == key:
            return dict(self._holes_cache[1])
        names = self.copper_names()
        out = dict.fromkeys(names, self.board_rules()["min_hole_clearance"])
        if self.fab:
            for layers, value in fab_layer_minimums(
                fab_rules(self.fab).read_text(encoding="utf-8"), "hole_clearance", names
            ):
                for layer in layers:
                    out[layer] = max(out[layer], value)
        self._holes_cache = (key, out)
        return dict(out)

    def via_reach(self, r: float, drill: float, layer: str, clear: float, holes: dict[str, float]) -> float:
        """How far a via of radius `r` and hole `drill` keeps its centre from another net's copper on
        `layer`: its copper's `clear`, or the layer's hole clearance (`holes`) from its hole,
        whichever is further."""
        return max(r + clear, drill / 2 + holes[layer])

    def check_via_rules(self) -> list[str]:
        """Every via size the board's own rules refuse: the default via, each net class's and each
        hand via's, against the minimum hole, via diameter and annular ring. The router places the
        default and net class vias, so the DRC of an unrouted board never sees one (M46)."""
        rules = self.board_rules()
        hole, dia, ring = (
            rules["min_through_hole_diameter"],
            rules["min_via_diameter"],
            rules["min_via_annular_width"],
        )
        sizes = [("default via", self.via_size, self.via_drill)]
        sizes += [(f"net class {name} via", s["via"], s["via_drill"]) for name, s in self.net_classes.items()]
        sizes += [
            (f"{net} via at ({fmt(x)}, {fmt(y)})", size, drill) for net, (x, y), size, drill in self.vias
        ]
        out = []
        for what, size, drill in sizes:
            if drill < hole - 1e-9:
                out.append(f"{what}: drill {fmt(drill)} is below the board's minimum hole {fmt(hole)}")
            if size < dia - 1e-9:
                out.append(f"{what}: diameter {fmt(size)} is below the board's minimum via {fmt(dia)}")
            if (size - drill) / 2 < ring - 1e-9:
                out.append(
                    f"{what}: annular ring {fmt((size - drill) / 2)} is below the board's minimum {fmt(ring)}"
                )
        return out

    def project(self) -> str:
        import json

        def netclass(
            name: str, width: float, clearance: float, via: float, via_drill: float, priority: int
        ) -> dict:
            return {
                "bus_width": 12,
                "clearance": clearance,
                "diff_pair_gap": 0.25,
                "diff_pair_via_gap": 0.25,
                "diff_pair_width": 0.2,
                "line_style": 0,
                "microvia_diameter": 0.3,
                "microvia_drill": 0.1,
                "name": name,
                "pcb_color": "rgba(0, 0, 0, 0.000)",
                "priority": priority,
                "schematic_color": "rgba(0, 0, 0, 0.000)",
                "track_width": width,
                "via_diameter": via,
                "via_drill": via_drill,
                "wire_width": 6,
            }

        root = str(uid(self.namespace, "sheet/root"))
        data = {
            "board": {
                "design_settings": {
                    "defaults": {},
                    "rule_severities": {"lib_footprint_issues": "ignore", "lib_footprint_mismatch": "ignore"},
                    "rules": self.board_rules(),
                },
                "ipc2581": {"dist": "", "distpn": "", "internal_id": "", "mfg": "", "mpn": ""},
                "layer_presets": [],
                "viewports": [],
            },
            "boards": [],
            "cvpcb": {"equivalence_files": []},
            "erc": {
                "erc_exclusions": [],
                "meta": {"version": 0},
                # A design that declares simulation has KiCad's own check of each binding (the library,
                # the model's name, each pin) raised to an error, so the ERC gate reports a broken one.
                "rule_severities": {
                    "footprint_link_issues": "ignore",
                    "lib_symbol_issues": "ignore",
                    **({"simulation_model_issue": "error"} if self.simulates() else {}),
                },
            },
            "libraries": {"pinned_footprint_libs": [], "pinned_symbol_libs": []},
            "meta": {"filename": f"{self.name}.kicad_pro", "version": 3},
            "net_settings": {
                "classes": [
                    netclass(
                        "Default", self.track_width, self.clearance, self.via_size, self.via_drill, 2147483647
                    )
                ]
                + [
                    netclass(name, s["width"], s["clearance"], s["via"], s["via_drill"], i)
                    for i, (name, s) in enumerate(self.net_classes.items())
                ],
                "meta": {"version": 4},
                "net_colors": None,
                "netclass_assignments": None,
                "netclass_patterns": [
                    {"netclass": name, "pattern": self.pcb_net_name(n)}
                    for name, s in self.net_classes.items()
                    for n in s["nets"]
                ],
            },
            "pcbnew": {
                "last_paths": {
                    "gencad": "",
                    "idf": "",
                    "netlist": "",
                    "plot": "",
                    "pos_files": "",
                    "specctra_dsn": "",
                    "step": "",
                    "svg": "",
                    "vrml": "",
                },
                "page_layout_descr_file": "",
            },
            "schematic": {"legacy_lib_dir": "", "legacy_lib_list": [], "meta": {"version": 1}},
            "sheets": [[root, "Root"]],
            "text_variables": {},
        }
        return json.dumps(data, indent=2) + "\n"

    # ---- Specctra

    def route_stages(self) -> list[tuple[str, list[str]]]:
        """The nets the router gets, in the order `route(order=True)` routes them: the nets with a pour,
        the nets of each fine-pitch part (pitch at most FINE_PITCH), pairs by name, then the rest. A
        net with copper drawn by hand (`track`, `via`) is in the first stage with the pours: the router
        is handed a net's copper only with the net, and the first stage's router must see it. A stage
        with no net is left out; a net with fewer than 2 pads is in none."""
        pads: dict[str, int] = {}
        fine: set[str] = set()
        for part in self.parts:
            if not (part.on_board and part.pcb_at and part.footprint):
                continue
            small = pad_pitch(part.footprint) <= FINE_PITCH
            for net in part.nets.values():
                name = self.pcb_net_name(net)
                pads[name] = pads.get(name, 0) + 1
                if small:
                    fine.add(name)
        left = {n for n, count in pads.items() if count >= 2}
        stages = []

        def take(stage: str, nets: set[str]) -> None:
            nets &= left
            left.difference_update(nets)
            if nets:
                stages.append((stage, sorted(nets)))

        drawn = {item[0] for item in (*self.segments, *self.vias)}
        take("pours", {self.pcb_net_name(z["net"]) for z in self.zones} | drawn)
        take("fan-out", fine)
        take("pairs", {n for n in left if pair_of(n) in left})
        take("rest", set(left))
        return stages

    def dsn(self, seed: dict | None = None, nets: set[str] | None = None) -> str:
        """Specctra DSN of the placed board, in 0.1 um units with y up (KiCad's own convention).

        `seed` (from `seed_wiring()`) is the router's starting wiring: held where it connects, so the
        router keeps it, and unfixed at its loose ends, which the router reuses or removes. `nets`, when
        given, are the only nets the network lists: the router joins those and treats the other pads as
        obstacles."""
        U = 10000.0  # mm -> 0.1 um

        def c(v: float) -> str:
            return str(int(round(v * U)))

        def um(v: float) -> str:
            return str(int(round(v * 1000)))

        x1, y1, x2, y2 = self.outline
        net_ids = self.net_ids()
        images: dict[str, str] = {}
        padstacks: dict[str, str] = {}
        bodies: dict[str, str] = {}
        placement: list[str] = []
        pins_by_net: dict[str, list[str]] = {n: [] for n in net_ids}
        # The router sees the routing layers only; a plane layer is KiCad's to fill. A through pad or
        # via has copper on every layer it sees, or the router would run an inner track through it.
        routing = self.routing_layers()
        # A hole keeps each layer's hole clearance from other nets' copper (Sierra's 13 mil on the inner
        # layers, M79), and FreeRouting 1.9.0 knows only copper clearances: it ignores a via_wire rule in
        # the structure, and a net class's applies to that class's own vias and wires only. So a drilled
        # item reaches the router with its copper grown on each layer to cover a circle of `hole/2 +
        # hole clearance - clearance` round its centre; with the smallest clearance any net uses, every
        # pair keeps at least the hole clearance from the hole.
        holes = self.hole_clearances()
        bare = self.bare_rooms()
        c_min = min([self.clearance, *(s["clearance"] for s in self.net_classes.values())])

        def padstack_for(pad: Pad, part_rot: float, reach: dict[str, float] | None = None) -> str:
            """`reach`: per layer, the radius round the pad's centre its copper must cover."""
            w, h = pad.w, pad.h
            # Pad angle relative to the image: the image is rotated by the placement.
            if round((pad.angle) % 180) == 90:
                w, h = h, w
            through = pad.kind in ("thru_hole", "np_thru_hole")
            layers = routing if through else ["F.Cu"]
            shape = (
                "circle" if pad.shape == "circle" or (pad.shape == "oval" and abs(w - h) < 1e-6) else "rect"
            )
            if reach is None and pad.kind == "thru_hole" and pad.drill:
                reach = {layer: pad.drill / 2 + holes[layer] - c_min for layer in layers}
            if pad.outline and not reach:
                # A custom pad goes to the router as its own outline, turned by the pad's angle (KiCad
                # turns counter-clockwise with y down); the image's y is up.
                a = math.radians(pad.angle)
                ring = [
                    (u * math.cos(a) + v * math.sin(a), -u * math.sin(a) + v * math.cos(a))
                    for u, v in pad.outline
                ]
                coords = " ".join(f"{c(x)} {c(-y)}" for x, y in ring)
                name = f"Pad_custom_{uuid.uuid5(uuid.NAMESPACE_OID, coords).hex[:12]}_{'TH' if through else 'SMD'}"
                if name not in padstacks:
                    shapes = [f"(shape (polygon {layer} 0 {coords}))" for layer in layers]
                    padstacks[name] = (
                        f'    (padstack "{name}"\n      '
                        + "\n      ".join(shapes)
                        + "\n      (attach off)\n    )"
                    )
                return name
            own = (max(w, h),) * 2 if shape == "circle" else (w, h)
            size = {}
            for layer in layers:
                rr = 2 * (reach or {}).get(layer, 0.0)
                size[layer] = (max(own[0], rr), max(own[1], rr))
            # Sizes in whole micrometres, so that no name holds a decimal point: FreeRouting's readers
            # drop `\.\d+` from a padstack's name, and a router that keys its padstacks by the name left
            # (fastroute 0.2.0) then takes Pad_rect_0.625x0.35_SMD and Pad_rect_0.35x0.625_SMD for 1.
            key = f"{shape}_{um(w)}x{um(h)}_um_{'TH' if through else 'SMD'}"
            if any(size[layer] != own for layer in layers):
                key += "_" + "_".join(f"{um(size[layer][0])}x{um(size[layer][1])}" for layer in layers)
            shapes = []
            for layer in layers:
                sw, sh = size[layer]
                if shape == "circle":
                    shapes.append(f"(shape (circle {layer} {c(sw)}))")
                else:
                    shapes.append(f"(shape (rect {layer} {c(-sw / 2)} {c(-sh / 2)} {c(sw / 2)} {c(sh / 2)}))")
            body = "\n      ".join(shapes) + "\n      (attach off)\n    )"
            # 2 pads that differ below a micrometre keep 2 padstacks: the second takes a number.
            name, n = f"Pad_{key}", 1
            while bodies.get(name, body) != body:
                n += 1
                name = f"Pad_{key}_{n}"
            if name not in padstacks:
                bodies[name] = body
                padstacks[name] = f'    (padstack "{name}"\n      ' + body
            return name

        for part in self.parts:
            if not (part.on_board and part.pcb_at and part.footprint):
                continue
            fp = part.footprint
            # A bonded mounting hole's pads are grown by its own room, so its image is its own.
            image = f"{fp.lib_id}#{part.ref}" if part.pad_room else fp.lib_id
            if image not in images:
                pins = []
                for i, pad in enumerate(fp.pads):
                    if pad.kind == "np_thru_hole":
                        # A hole with no copper: an unconnected pin the router must avoid. The DRC treats
                        # a non-plated hole as board edge (copper keeps `edge_clearance` from it) and
                        # wants at least the 0.25 mm hole clearance; the obstacle is grown by the
                        # difference to the track clearance so the router keeps the larger one (M33).
                        margin = 2 * max(0.0, max(0.25, self.edge_clearance) - self.clearance)
                        hole = Pad(
                            f"NPTH{i}",
                            "thru_hole",
                            "circle",
                            pad.x,
                            pad.y,
                            0.0,
                            pad.drill + margin,
                            pad.drill + margin,
                            ["*.Cu"],
                        )
                        # The hole clearance of each layer counts as well (Sierra's inner 13 mil, M79), and
                        # the hole check's own distance (bare_rooms).
                        keep = {layer: pad.drill / 2 + bare[layer] - self.clearance for layer in routing}
                        pins.append(
                            f'      (pin {padstack_for(hole, part.pcb_rot, keep)} "{hole.number}" {c(pad.x)} {c(-pad.y)})'
                        )
                        continue
                    grown = None
                    if part.pad_room and pad.drill:
                        grown = dict.fromkeys(routing, max(pad.w, pad.h) / 2 + part.pad_room - c_min)
                    ps = padstack_for(pad, part.pcb_rot, grown)
                    pins.append(f'      (pin {ps} "{pad.number}" {c(pad.x)} {c(-pad.y)})')
                images[image] = f'    (image "{image}"\n' + "\n".join(pins) + "\n    )"
            px, py = part.pcb_at
            back = part.pcb_layer == "B.Cu"
            side = "back" if back else "front"
            # Specctra mirrors a back-side image about the Y axis; KiCad flips about the X axis.
            # The two differ by a half turn, so the router gets the rotation plus 180 degrees.
            rot = (part.pcb_rot + 180) % 360 if back else part.pcb_rot
            placement.append(
                f'    (component "{image}"\n      (place "{part.ref}" {c(px)} {c(-py)} {side} {fmt(rot)})\n    )'
            )
            for pin_no, net in part.nets.items():
                pins_by_net[self.pcb_net_name(net)].append(f"{part.ref}-{pin_no}")

        def via_name(size: float, drill: float) -> str:
            return f"Via[0-{len(routing) - 1}]_{int(round(size * 1000))}:{int(round(drill * 1000))}_um"

        vias = {via_name(self.via_size, self.via_drill): (self.via_size, self.via_drill)}
        for s in self.net_classes.values():
            vias.setdefault(via_name(s["via"], s["via_drill"]), (s["via"], s["via_drill"]))
        nets_out = []
        routable = []
        # A net of 1 pad asks for no connection, and FreeRouting 1.9.0 stops at a via whose net the
        # network lacks (`net with name ... not found`, then its dialog): a net the board holds copper
        # for is listed with its 1 pin, in every stage of an ordered route.
        drawn = {item[0] for item in (*self.segments, *self.vias)}
        drawn |= {item[0] for item in (*(seed or {}).get("segments", []), *(seed or {}).get("vias", []))}
        for name in sorted(net_ids, key=net_ids.get):
            pins = pins_by_net.get(name, [])
            if (len(pins) >= 2 and (nets is None or name in nets)) or (len(pins) == 1 and name in drawn):
                nets_out.append(f'    (net "{name}"\n      (pins {" ".join(pins)})\n    )')
                routable.append(name)
        classed = {self.pcb_net_name(n) for s in self.net_classes.values() for n in s["nets"]}
        classes = []
        default_nets = " ".join(f'"{n}"' for n in routable if n not in classed)
        classes.append(
            f'    (class kicad_default "" {default_nets}\n'
            f'      (circuit (use_via "{via_name(self.via_size, self.via_drill)}"))\n'
            f"      (rule (width {c(self.track_width)}) (clearance {c(self.clearance)}))\n    )"
        )
        for cname, s in self.net_classes.items():
            cnets = " ".join(f'"{self.pcb_net_name(n)}"' for n in s["nets"])
            classes.append(
                f"    (class {cname} {cnets}\n"
                f'      (circuit (use_via "{via_name(s["via"], s["via_drill"])}"))\n'
                f"      (rule (width {c(s['width'])}) (clearance {c(s['clearance'])}))\n    )"
            )
        # Tracks and vias already on the board (pre-routed by hand or stitched) are fixed for the router.
        wiring = [
            f'    (wire (path {layer} {c(w)} {c(sx)} {c(-sy)} {c(ex)} {c(-ey)}) (net "{net}") (type fix))'
            for net, (sx, sy), (ex, ey), w, layer in self.segments
        ] + [
            f'    (via "{via_name(size, drill)}" {c(vx)} {c(-vy)} (net "{net}") (type fix))'
            for net, (vx, vy), size, drill in self.vias
        ]
        # A previous route's copper. Held as shove_fixed, which FreeRouting may push aside but never rips
        # up or reworks: as unfixed wiring its optimiser moved 32 of the 117 seed tracks on Last Hit
        # v0.16's display board, where a route from nothing moved 1. Loose ends go in with no type,
        # unfixed, so the router reuses them or removes them as tails.
        seed = seed or {"segments": [], "vias": []}
        loose_t, loose_v = seed.get("loose", [[], []])

        def hold(item, loose) -> str:
            return "" if item in loose else " (type shove_fixed)"

        wiring += [
            f'    (wire (path {s[4]} {c(s[3])} {c(s[1][0])} {c(-s[1][1])} {c(s[2][0])} {c(-s[2][1])}) (net "{s[0]}"){hold(s, loose_t)})'
            for s in seed["segments"]
        ] + [
            f'    (via "{via_name(v[2], v[3])}" {c(v[1][0])} {c(-v[1][1])} (net "{v[0]}"){hold(v, loose_v)})'
            for v in seed["vias"]
        ]
        for _net, _at, size, drill in [*self.vias, *seed["vias"]]:
            vias.setdefault(via_name(size, drill), (size, drill))
        # The router keeps `clearance` from the boundary; the DRC wants edge_clearance, and the pours stand
        # off the edge by edge_room() at least. Shrink the boundary.
        e = max(0.0, self.edge_room() - self.clearance)
        via_ps = [
            f'    (padstack "{n}"\n'
            + "".join(
                f"      (shape (circle {layer} {c(max(d, drill + 2 * (holes[layer] - c_min)))}))\n"
                for layer in routing
            )
            + "      (attach off)\n    )"
            for n, (d, drill) in vias.items()
        ]
        ring = self.outline_polygon(e)
        boundary = "      (path pcb 0 " + " ".join(f"{c(px)} {c(-py)}" for px, py in [*ring, ring[0]]) + ")"
        # A zone is a plane to the router: pads of its net on that layer count as connected, other
        # nets route across it, and KiCad fills around their tracks.
        planes = [
            f'    (plane "{self.pcb_net_name(z["net"])}" (polygon {layer} 0 '
            + " ".join(f"{c(px)} {c(-py)}" for px, py in z["polygon"])
            + "))"
            for z in self.zones
            for layer in z["layers"]
            if layer in routing
        ]
        # A keepout on a plane layer still refuses vias, which pass through every layer: the router
        # gets it as a via keepout on the top layer.
        keepouts = [
            f'    ({"keepout" if layer in routing else "via_keepout"} "{k["name"]}" '
            f"(polygon {layer if layer in routing else routing[0]} 0 "
            + " ".join(f"{c(px)} {c(-py)}" for px, py in k["polygon"])
            + "))"
            for k in [*self.keepouts, *self.pullbacks()]
            if k.get("copper", True)  # the router moves no part: a parts-only area is not its business
            for layer in k["layers"]
        ]
        # No via under a text of the legend (legend_keepoffs): a via passes every layer, so 1 via
        # keepout on the top layer, as for a keepout on a plane layer.
        keepouts += [
            f'    (via_keepout "{k["name"]}" (polygon {routing[0]} 0 '
            + " ".join(f"{c(px)} {c(-py)}" for px, py in k["polygon"])
            + "))"
            for k in self.legend_keepoffs()
        ]
        layer_defs = [
            f"    (layer {layer} (type signal) (property (index {i})))" for i, layer in enumerate(routing)
        ]
        return "\n".join(
            [
                f'(pcb "{self.name}.dsn"',
                '  (parser (string_quote ") (space_in_quoted_tokens on) (host_cad "KiCad\'s Pcbnew") (host_version "9.0"))',
                "  (resolution um 10)",
                "  (unit um)",
                "  (structure",
                *layer_defs,
                "    (boundary",
                boundary,
                "    )",
                *planes,
                *keepouts,
                *[f'    (via "{n}")' for n in vias],
                f"    (rule (width {c(self.track_width)}) (clearance {c(self.clearance)}) "
                f"(clearance {c(self.clearance)} (type default_smd)) (clearance {c(self.clearance / 2)} (type smd_smd)))",
                "  )",
                "  (placement",
                *placement,
                "  )",
                "  (library",
                *images.values(),
                *padstacks.values(),
                *via_ps,
                "  )",
                "  (network",
                *nets_out,
                *classes,
                "  )",
                "  (wiring",
                *wiring,
                "  )",
                ")",
                "",
            ]
        )

    def _session_scale(self, routes: Node, declared: float) -> float:
        """The scale of a session that has no placement block to take it from: the declared one, else 10
        times it, whichever puts every point of its wires and vias on the board. FreeRouting writes its
        numbers at 10 times the declared resolution; Tracewright 0.1.1 does the same and writes no
        placement block (measured on ring-mouse v0.5 motion: at the declared scale its tracks came out
        10 times too long and off the board). With neither scale on the board, the declared one."""
        points = []
        for net in children(child(routes, "network_out") or [], "net"):
            for wire in children(net, "wire"):
                path = child(wire, "path")
                vals = atoms(path) if path is not None else []
                points += [(float(vals[i]), float(vals[i + 1])) for i in range(2, len(vals) - 1, 2)]
            points += [(float(atoms(v)[1]), float(atoms(v)[2])) for v in children(net, "via")]
        x1, y1, x2, y2 = self.outline
        for scale in (declared, declared * 10):
            if all(x1 <= u / scale <= x2 and y1 <= -v / scale <= y2 for u, v in points):
                return scale
        return declared

    def merge_ses(self, text: str) -> tuple[int, int]:
        """Read a Specctra session and append its wires and vias to the board. Returns (segments, vias) added."""
        ses = parse(text)
        routes = child(ses, "routes")
        if routes is None:
            raise ValueError("session has no (routes)")
        res = child(routes, "resolution")
        unit_per_mm = 1000.0
        if res is not None:
            unit, count = atoms(res)[0], float(atoms(res)[1])
            unit_per_mm = {"um": 1000.0, "mm": 1.0, "mil": 39.37007874, "inch": 0.03937007874}[unit] * count
        # FreeRouting declares one resolution and writes coordinates at another. The placement block
        # echoes component positions we know, so the real scale comes from there when it is present.
        placement = child(ses, "placement")
        scaled = False
        for comp in children(placement, "component") if placement else []:
            for pl in children(comp, "place"):
                vals = atoms(pl)
                part = next((p for p in self.parts if p.ref == str(vals[0]) and p.pcb_at), None)
                if part and abs(part.pcb_at[0]) > 1e-9 and abs(part.pcb_at[1]) > 1e-9:
                    sx, sy = float(vals[1]) / part.pcb_at[0], -float(vals[2]) / part.pcb_at[1]
                    if abs(sx - sy) / sx > 0.01:
                        raise ValueError(
                            f"session placement of {part.ref} is not a uniform scale of the design"
                        )
                    unit_per_mm = sx
                    scaled = True
                    break
            else:
                continue
            break
        if not scaled:
            unit_per_mm = self._session_scale(routes, unit_per_mm)

        def mm(v: str) -> float:
            return float(v) / unit_per_mm

        net_ids = self.net_ids()
        added_s = added_v = 0
        network = child(routes, "network_out")
        for net in children(network, "net") if network else []:
            name = str(atoms(net)[0])
            if name not in net_ids:
                raise KeyError(f"session net {name!r} is not in the design")
            for wire in children(net, "wire"):
                path = child(wire, "path")
                if path is None:
                    continue
                vals = atoms(path)
                layer, width = str(vals[0]), mm(vals[1])
                pts = [(mm(vals[i]), -mm(vals[i + 1])) for i in range(2, len(vals) - 1, 2)]
                # the router echoes fixed wires with a hair of a stub
                pieces = [
                    (a, b)
                    for a, b in zip(pts, pts[1:], strict=False)
                    if math.hypot(a[0] - b[0], a[1] - b[1]) >= 0.02
                ]
                echo = [
                    self._has_segment(name, a, b, layer) or self._covered(name, a, b, layer)
                    for a, b in pieces
                ]
                for i, (a, b) in enumerate(pieces):
                    # An echo piece that crosses the fixed wire at an angle, next to a piece of the same
                    # wire that is the router's own, is the joint of a T onto the fixed wire: dropped, it
                    # left the rest of the wire ending off the fixed wire's centre line, which KiCad
                    # reports as dangling. A wire that only echoes keeps none of its pieces.
                    link = (
                        echo[i]
                        and not self._has_segment(name, a, b, layer)
                        and any(0 <= j < len(pieces) and not echo[j] for j in (i - 1, i + 1))
                        and self._crosswise(name, a, b, layer)
                    )
                    if not echo[i] or link:
                        self.segments.append((name, a, b, width, layer))
                        added_s += 1
            for via in children(net, "via"):
                vals = atoms(via)
                m = re.match(r"Via\[\d+-\d+\]_(\d+):(\d+)_um", str(vals[0]))
                size, drill = (
                    (int(m.group(1)) / 1000, int(m.group(2)) / 1000) if m else (self.via_size, self.via_drill)
                )
                at = (mm(vals[1]), -mm(vals[2]))
                if not self._has_via(name, at):  # fixed vias come back in the session
                    self.vias.append((name, at, size, drill))
                    added_v += 1
        self._split_junctions()
        return added_s, added_v

    def _split_junctions(self) -> None:
        """Split a segment wherever another segment of its net ends on it, so a T-junction the
        router made onto a hand-routed track is two proper segment ends, not a dangling end.

        FreeRouting 1.9.0 also writes 2 wires of a net that share a stretch. Each is split at the
        other's end, and the shared piece comes out 2 times: 1 of them is kept, at the greater width."""
        ends = [(n, p, ly) for n, a, b, _, ly in self.segments for p in (a, b)]
        out = []
        for n, a, b, w, ly in self.segments:
            cuts = sorted(
                {
                    round(
                        ((p[0] - a[0]) * (b[0] - a[0]) + (p[1] - a[1]) * (b[1] - a[1]))
                        / max((b[0] - a[0]) ** 2 + (b[1] - a[1]) ** 2, 1e-12),
                        6,
                    )
                    for m, p, lay in ends
                    if m == n
                    and lay == ly
                    and _seg_dist(p, a, b) < 0.005
                    and math.hypot(p[0] - a[0], p[1] - a[1]) > 0.02
                    and math.hypot(p[0] - b[0], p[1] - b[1]) > 0.02
                }
            )
            pts = [a] + [(a[0] + u * (b[0] - a[0]), a[1] + u * (b[1] - a[1])) for u in cuts] + [b]
            out.extend((n, p, q, w, ly) for p, q in zip(pts, pts[1:], strict=False))
        # The same segment is one the board file would write with the same ends: `fmt` is what it writes.
        first: dict[tuple, int] = {}
        distinct = []
        for n, p, q, w, ly in out:
            key = (n, ly, *sorted(((fmt(p[0]), fmt(p[1])), (fmt(q[0]), fmt(q[1])))))
            if key in first:
                kept = distinct[first[key]]
                distinct[first[key]] = (*kept[:3], max(kept[3], w), kept[4])
                continue
            first[key] = len(distinct)
            distinct.append((n, p, q, w, ly))
        self.segments = distinct

    def _has_via(self, net: str, at: tuple[float, float]) -> bool:
        return any(n == net and math.hypot(vx - at[0], vy - at[1]) < 0.01 for n, (vx, vy), _, _ in self.vias)

    def _covered(self, net: str, a: tuple[float, float], b: tuple[float, float], layer: str) -> bool:
        """True when a and b both lie on one existing segment of the net: the router's echo of a
        fixed wire, cut at a different point."""
        return any(
            n == net and ly == layer and _seg_dist(a, s, e) < 0.03 and _seg_dist(b, s, e) < 0.03
            for n, s, e, _, ly in self.segments
        )

    def _crosswise(self, net: str, a: tuple[float, float], b: tuple[float, float], layer: str) -> bool:
        """True when a piece within reach of a segment of the net crosses it at an angle rather than
        running along it."""
        length = math.hypot(b[0] - a[0], b[1] - a[1])
        for n, s, e, _, ly in self.segments:
            if n != net or ly != layer or _seg_dist(a, s, e) >= 0.03 or _seg_dist(b, s, e) >= 0.03:
                continue
            along = math.hypot(e[0] - s[0], e[1] - s[1])
            cross = (b[0] - a[0]) * (e[1] - s[1]) - (b[1] - a[1]) * (e[0] - s[0])
            if length > 1e-9 and along > 1e-9 and abs(cross) / (length * along) < 0.1:  # within 6 degrees
                return False
        return True

    def _has_segment(self, net: str, a: tuple[float, float], b: tuple[float, float], layer: str) -> bool:
        def same(p, q):
            return math.hypot(p[0] - q[0], p[1] - q[1]) < 0.01

        return any(
            n == net and ly == layer and ((same(s, a) and same(e, b)) or (same(s, b) and same(e, a)))
            for n, s, e, _, ly in self.segments
        )

    # ---- a previous route as the router's starting point

    def seed_wiring(self, copper: dict) -> dict:
        """The router's starting wiring from a previous board's copper (`board_copper()`), for
        `workcenter design --route --seed`: the routed tracks and vias that still fit this design.

        Left out as not the router's: copper of a net the design no longer has (`net gone`), the
        design's own hand copper (`hand copper`: it goes to the router fixed), a via no track ends on
        (`stitching via`: write() places those again) and arcs (`arc`: the router draws none).
        Dropped: a track or via that now meets another net's pad (`on a pad`), hand copper or seed
        copper already kept (`on other copper`), a keepout on its layer (`in a keepout`) or the board
        edge (`past the edge`), at the clearances and hole clearances the via check uses (P17).
        Returns {"segments", "vias", "loose": [tracks, vias] that hang from nothing (`_loose_ends()`),
        "given": [tracks, vias], "left": {reason: count}}."""
        nets = set(self.net_ids())
        boxes = self.pad_boxes()
        holes = self.hole_clearances()
        hole_max = max(holes.values())
        left: dict[str, int] = {}

        def note(reason: str, count: int = 1) -> None:
            left[reason] = left.get(reason, 0) + count

        def clear(n1: str, n2: str) -> float:
            return max(self.class_of(n1)["clearance"], self.class_of(n2)["clearance"]) - 1e-6

        if copper.get("arcs"):
            note("arc", copper["arcs"])
        tracks: list = []
        for seg in copper["segments"]:
            net, a, b, _, layer = seg
            if net not in nets:
                note("net gone")
            elif self._covered(net, a, b, layer):
                note("hand copper")
            elif why := self._track_problem(seg, boxes, holes, clear, tracks):
                note(why)
            else:
                tracks.append(seg)
        ends = [(n, p) for n, a, b, _, _ in [*copper["segments"], *self.segments] for p in (a, b)]
        vias: list = []
        for via in copper["vias"]:
            net, (x, y), size, drill = via
            if net not in nets:
                note("net gone")
                continue
            if self._has_via(net, (x, y)):
                note("hand copper")
                continue
            if not any(n == net and math.hypot(p[0] - x, p[1] - y) < 0.01 for n, p in ends):
                note("stitching via")
                continue
            problems = self._via_problems(x, y, size / 2, drill, net, boxes, first=True, same_net_vias=False)
            for n, s, e, w, ly in tracks:
                if (
                    n != net
                    and _seg_dist((x, y), s, e)
                    < self.via_reach(size / 2, drill, ly, clear(net, n), holes) + w / 2
                ):
                    problems.append("on a track")
            for n, (ox, oy), osize, odrill in vias:
                gap = drill / 2 + odrill / 2 + 0.25
                if n != net:
                    gap = max(
                        gap,
                        size / 2 + osize / 2 + clear(net, n),
                        drill / 2 + hole_max + osize / 2,
                        odrill / 2 + hole_max + size / 2,
                    )
                if math.hypot(ox - x, oy - y) < gap - 1e-6:
                    problems.append("on the via")
            if problems:
                text = problems[0]
                note(
                    "past the edge"
                    if text.startswith(("closer than", "too near"))
                    else "in a keepout"
                    if text.startswith("in keepout")
                    else "on other copper"
                    if text.startswith(("on the ", "on a "))
                    else "on a pad"
                )
                continue
            vias.append(via)
        loose_tracks, loose_vias = self._loose_ends(tracks, vias, boxes)
        return {
            "segments": tracks,
            "vias": vias,
            "loose": [loose_tracks, loose_vias],
            "given": [len(copper["segments"]), len(copper["vias"])],
            "left": left,
        }

    def _loose_ends(self, tracks: list, vias: list, boxes: list[PadBox]) -> tuple[list, list]:
        """The seed tracks and vias that hang from nothing: a track with an end that meets no pad,
        hand copper or other seed copper of its net, a via that joins fewer than two layers, and,
        round by round, what only those held. They reach the router unfixed, the rest held."""

        def on_pad(net: str, p: tuple[float, float], layer: str) -> bool:
            return any(
                b.net == net
                and b.layer == layer
                and b.x1 - 0.01 <= p[0] <= b.x2 + 0.01
                and b.y1 - 0.01 <= p[1] <= b.y2 + 0.01
                for b in boxes
            )

        def held(net, p, layer, live_t, live_v, skip) -> bool:
            if on_pad(net, p, layer):
                return True
            for n, s, e, w, ly in self.segments:
                if n == net and ly == layer and _seg_dist(p, s, e) < w / 2:
                    return True
            for i, (n, s, e, _, ly) in enumerate(live_t):
                if i != skip and n == net and ly == layer and _seg_dist(p, s, e) < 0.01:
                    return True
            return any(
                n == net and math.hypot(p[0] - x, p[1] - y) < size / 2
                for n, (x, y), size, _ in [*self.vias, *live_v]
            )

        live_t, live_v = list(tracks), list(vias)
        while True:
            keep_t = [
                s
                for i, s in enumerate(live_t)
                if held(s[0], s[1], s[4], live_t, live_v, i) and held(s[0], s[2], s[4], live_t, live_v, i)
            ]
            keep_v = []
            for net, (x, y), size, drill in live_v:
                layers = {
                    ly
                    for n, a, b, _, ly in [*keep_t, *self.segments]
                    for p in (a, b)
                    if n == net and math.hypot(p[0] - x, p[1] - y) < size / 2
                }
                layers |= {b.layer for b in boxes if b.net == net and on_pad(net, (x, y), b.layer)}
                if len(layers) >= 2:
                    keep_v.append((net, (x, y), size, drill))
            if len(keep_t) == len(live_t) and len(keep_v) == len(live_v):
                break
            live_t, live_v = keep_t, keep_v
        return [s for s in tracks if s not in live_t], [v for v in vias if v not in live_v]

    def _track_problem(
        self, seg: tuple, boxes: list[PadBox], holes: dict[str, float], clear, kept: list
    ) -> str:
        """Why a seed track no longer fits the design, or "" when it does."""
        net, a, b, w, layer = seg
        hw = w / 2
        margin = self.edge_clearance + hw - 1e-6
        if not (self.inside_outline(*a, margin) and self.inside_outline(*b, margin)):
            return "past the edge"
        for k in self.keepouts:
            # A keepout with copper allowed (`copper=False`) keeps footprints out, not tracks.
            if k.get("copper", True) and layer in k["layers"] and _seg_polygon_dist(a, b, k["polygon"]) < hw:
                return "in a keepout"
        # Nothing more than 2 mm off the track's box can reach it: no clearance here is that large.
        x1, x2 = min(a[0], b[0]) - hw - 2.0, max(a[0], b[0]) + hw + 2.0
        y1, y2 = min(a[1], b[1]) - hw - 2.0, max(a[1], b[1]) + hw + 2.0

        def far(bx1: float, by1: float, bx2: float, by2: float) -> bool:
            return bx2 < x1 or bx1 > x2 or by2 < y1 or by1 > y2

        for pad in boxes:
            if pad.layer != layer or pad.net == net or far(pad.x1, pad.y1, pad.x2, pad.y2):
                continue
            cx, cy = (pad.x1 + pad.x2) / 2, (pad.y1 + pad.y2) / 2
            if pad.shape == "circle":
                gap = max(0.0, _seg_dist((cx, cy), a, b) - (pad.x2 - pad.x1) / 2)
            else:
                box = [(pad.x1, pad.y1), (pad.x2, pad.y1), (pad.x2, pad.y2), (pad.x1, pad.y2)]
                gap = _seg_polygon_dist(a, b, box)
            if pad.kind == "np_thru_hole":  # board edge to the DRC (M33)
                need = max(self.edge_clearance, 0.25, holes[layer]) - 1e-6
            else:
                need = clear(net, pad.net)
            if gap < need + hw:
                return "on a pad"
            if (
                pad.kind == "thru_hole"
                and pad.drill
                and _seg_dist((cx, cy), a, b) < pad.drill / 2 + holes[layer] + hw - 1e-6
            ):
                return "on a pad"
        for n, (vx, vy), size, drill in self.vias:
            if (
                n != net
                and _seg_dist((vx, vy), a, b)
                < self.via_reach(size / 2, drill, layer, clear(net, n), holes) + hw
            ):
                return "on other copper"
        for n, s, e, w2, ly in [*self.segments, *kept]:
            if (
                ly != layer
                or n == net
                or far(min(s[0], e[0]), min(s[1], e[1]), max(s[0], e[0]), max(s[1], e[1]))
            ):
                continue
            if _segs_dist(a, b, s, e) < hw + w2 / 2 + clear(net, n):
                return "on other copper"
        return ""

    def seed_kept(self, seed: dict) -> int:
        """How many of a seed's tracks the routed design still has, each along its whole length."""

        def on_copper(net: str, p: tuple[float, float], layer: str) -> bool:
            return any(
                n == net and ly == layer and _seg_dist(p, s, e) < 0.03 for n, s, e, _, ly in self.segments
            )

        kept = 0
        for net, a, b, _, layer in seed["segments"]:
            points = [(a[0] + u * (b[0] - a[0]), a[1] + u * (b[1] - a[1])) for u in (0, 0.25, 0.5, 0.75, 1)]
            kept += all(on_copper(net, p, layer) for p in points)
        return kept

    # ---- files

    # ---- a board router's copy of the board

    def router_keepoffs(self) -> list[dict]:
        """Areas only a board router is handed, as keepouts on every copper layer: round each hole
        without copper (an NPTH pad: a peg hole, a mounting hole) the distance KiCad's DRC asks of
        copper there. KiCad counts such a hole as board edge (`edge_clearance`, and at least the 0.25 mm
        hole clearance and each layer's own, as dsn() grows it, M33 and M79); Tracewright 0.1.1 keeps
        only the track's own clearance from it, and KiCad's DRC then counts a track beside a peg hole
        as `copper_edge_clearance`. The distance is bare_rooms(), so it is never under the one the pours
        keep. The design's own board never holds these areas."""
        keep = max(self.bare_rooms().values())
        sides = 24
        out = []
        for part in self.parts:
            if not (part.on_board and part.footprint and part.pcb_at):
                continue
            px, py = part.pcb_at
            back = part.pcb_layer == "B.Cu"
            th = math.radians(part.pcb_rot)
            for i, pad in enumerate(part.footprint.pads):
                if pad.kind != "np_thru_hole":
                    continue
                fx, fy = pad.x, -pad.y if back else pad.y
                x = px + fx * math.cos(th) + fy * math.sin(th)
                y = py - fx * math.sin(th) + fy * math.cos(th)
                # A slot is covered by the circle round its longer side. The polygon stands outside the
                # circle at every point: its corners are further out by 1 / cos(pi / sides), and 0.01 mm
                # more keeps a track that touches a side clear of the distance itself.
                r = (max(pad.drill, pad.w, pad.h) / 2 + keep + 0.01) / math.cos(math.pi / sides)
                out.append(
                    {
                        # Design.circle, by the class: a design may name an attribute of its own `circle`.
                        "polygon": Design.circle(x, y, r, sides),
                        "layers": tuple(self.copper_names()),
                        "name": f"router keep-off {part.ref} hole {i}",
                        "parts": False,
                        "copper": True,
                    }
                )
        return out

    def legend_keepoffs(self) -> list[dict]:
        """Areas only a router is handed, where it places no via: under each text of the legend. The
        legend check (tools/legend.py, `overlap`) fails a text whose box a via's hole enters, on either
        face, and no router reads the silkscreen: a route put a via under a board's version text and
        the DRC gate went red for it with 0 DRC errors. The texts are the board's own as the check
        reads them (`legend.read_board`): each `text()` and title on a silkscreen, and each designator
        and value shown there; a designator the placer lays again after the route (place_designators)
        is left out, since it moves off a via by itself. An area is the text's box drawn in by
        size/(2 sqrt 2) - drill/2 of the via of any net where that is least: a router keeps a via's
        copper out of an area, and the check asks the square round the hole out of the box, also
        where the via stands off a corner of the area. Tracks pass. The design's own board never
        holds these areas, and a hand via under a text stays the check's to find."""
        import legend  # tools/legend.py: the check's own reading of the board's texts and their boxes

        # A design read from a hand-drawn board (tools/boardroute.py) has parts without symbols and
        # writes no board of its own, so its texts are not read here: `autoroute --apply` hands none.
        if any(part.symbol is None for part in self.parts):
            return []
        # How far in the area may be drawn. The check holds the square round a via's hole (half side
        # drill/2) against the box; a router keeps the via's copper (radius size/2) out of the area. At
        # a corner a via stands off the area's corner diagonally, so its hole's square stays out of
        # the box only when the area's corner lies within size/2 of the corner of the box grown by
        # drill/2: drawn in by size/(2 sqrt 2) - drill/2 at most (less than the ring, which holds only
        # along the edges), for every via in use. Below 0 the area stands out of the box.
        ring = min(
            size / (2 * math.sqrt(2)) - drill / 2
            for size, drill in [
                (self.via_size, self.via_drill),
                *((c["via"], c["via_drill"]) for c in self.net_classes.values()),
            ]
        )
        ring = math.floor(ring * 10000) / 10000  # the corners are written to 0.1 um, never further in
        # The texts are read from the board without its tracks and vias: they do not move the texts,
        # and hand copper on a net no pad carries cannot be written (dsn() of a board the route guard
        # refuses raised a KeyError here).
        copper = self.segments, self.vias
        self.segments, self.vias = [], []
        try:
            texts = legend.read_board(parse(self.board())).texts
        finally:
            self.segments, self.vias = copper
        out = []
        for t in texts:
            if t.unmeasured:
                continue
            if t.kind == "designator" and self.place_designators and t.owner not in self.designators:
                continue
            x1, y1, x2, y2 = t.box
            # Drawn in, and never to nothing: a box narrower than twice that keeps its middle. Each
            # corner is rounded outward to 0.1 um, so the area never ends up smaller than the rule.
            dx, dy = min(ring, (x2 - x1) / 2 - 0.005), min(ring, (y2 - y1) / 2 - 0.005)
            x1, y1 = (math.floor(round(v * 10000, 6)) / 10000 for v in (x1 + dx, y1 + dy))
            x2, y2 = (math.ceil(round(v * 10000, 6)) / 10000 for v in (x2 - dx, y2 - dy))
            out.append(
                {
                    "polygon": [(x1, y1), (x2, y1), (x2, y2), (x1, y2)],
                    "layers": tuple(self.copper_names()),
                    "name": f"legend keep-off {len(out) + 1}",
                    "parts": False,
                    "copper": True,
                    "vias_only": True,
                    "what": t.what,
                    "box": tuple(t.box),
                }
            )
        return out

    def texts_in_the_way(self, report: dict, reach: float = 1.0) -> list[str]:
        """The legend's texts whose keep-off lies within `reach` mm of the straight line between the 2
        ends of a connection the DRC report lists as open: where a route left connections open, the
        texts a via could not go under on the way. A text can be moved; a pad cannot."""
        areas = self.legend_keepoffs()
        found = []
        for item in open_items(report):
            ends = [e["at"] for e in item["ends"]]
            if len(ends) != 2:
                continue
            for k in areas:
                x1, y1, x2, y2 = k["box"]
                box = [(x1, y1), (x2, y1), (x2, y2), (x1, y2)]
                near = _seg_polygon_dist(ends[0], ends[1], box) <= reach
                if (near or _inside_polygon(*ends[0], box)) and k["what"] not in found:
                    found.append(k["what"])
        return found

    def router_board(self) -> tuple[str, str]:
        """The board and the project file a board router is handed, as text: the design's own board
        with `router_keepoffs()` and `legend_keepoffs()` added as rule areas, and its project with the hole clearance raised to
        the largest any copper layer asks (a fab's inner drill to copper, M79), since such a router
        reads the project's board-wide numbers and not the rule file beside it. Neither is written into
        the project: the router's copper comes back into the design, which writes its own board."""
        handed = copy.copy(self)
        handed.keepouts = [*self.keepouts, *self.router_keepoffs(), *self.legend_keepoffs()]
        project = json.loads(self.project())
        rules = project["board"]["design_settings"]["rules"]
        rules["min_hole_clearance"] = max(rules["min_hole_clearance"], *self.hole_clearances().values())
        # A limit of the pours the board's own rule is under: the router keeps it too (bare_rooms, edge_room).
        asked = (self._hole_fab().copper("bare", ly, self.copper_layers).mm for ly in self.copper_names())
        rules["min_hole_clearance"] = max(rules["min_hole_clearance"], *asked)
        rules["min_copper_edge_clearance"] = max(rules["min_copper_edge_clearance"], self.edge_room())
        raised = self.router_class_clearances()
        for c in project["net_settings"]["classes"]:
            if c["name"] in raised:
                c["clearance"] = raised[c["name"]][0]
        return handed.board(), json.dumps(project, indent=2) + "\n"

    def router_class_clearances(self) -> dict[str, tuple[float, str]]:
        """The net classes whose clearance a board router's copy of the project raises, to the rule
        file's (rule_class_clearances), with the rule: such a router reads the project's net classes
        and no rule file, and drew 13 errors of a `HV to logic 0.8 mm` rule on a driver board whose
        classes ask 0.2 mm. Only where the rule asks more than the class does; the design's own
        classes, and the DRC that judges the board, stay as they are."""
        rules = self.rule_file()
        if rules is None:
            return {}
        own = {"Default": self.clearance, **{n: s["clearance"] for n, s in self.net_classes.items()}}
        found = rule_class_clearances(rules[1], list(own))
        return {c: (mm, rule) for c, (mm, rule) in found.items() if mm > own[c] + 1e-9}

    def lib_tables(self, out_dir: Path) -> dict[Path, str]:
        """The project's library tables as files of `out_dir`: `fp-lib-table` for its own footprints
        and `sym-lib-table` for its own symbols, so KiCad finds them when the project is opened. Both
        are embedded in the board and the schematic as well. A library is named from the project's
        folder (`lib_uri`), so a table reads the same on every machine."""
        tables = {}
        for libs, name, head in (
            (self.footprint_dirs, "fp-lib-table", "fp_lib_table"),
            (self.symbol_dirs, "sym-lib-table", "sym_lib_table"),
        ):
            if not libs:
                continue
            rows = [
                f'  (lib (name "{lib}")(type "KiCad")(uri "{lib_uri(d, out_dir)}")(options "")(descr ""))'
                for lib, d in sorted(libs.items())
            ]
            tables[out_dir / name] = f"({head}\n  (version 7)\n" + "\n".join(rows) + "\n)\n"
        return tables

    def rule_file(self) -> tuple[str, str] | None:
        """The project's copy of its fab's rules: (file name, text), or None for a design that names no
        fab. KiCad reads <name>.kicad_dru beside the project: its DRC, and so the gates, check the fab's
        layer and condition rules with the board's own; the fab's board-wide limits are already the
        board's own minimums (board_rules), where they cannot override a net class (M62). The text
        depends on the design's rules and the fab's source only, never on the board's copper, so
        `workcenter design --rules-only` writes it again without writing the board."""
        if not self.fab:
            return None
        src = fab_rules(self.fab)
        return f"{self.name}.kicad_dru", (
            fab_project_rules(src.read_text(encoding="utf-8"), self.board_rules()).rstrip("\n")
            + f"\n\n# Copied by Via from {src.name} (Design.fab); edit the source, not this file.\n"
        )

    def write(self, out_dir: Path) -> list[Path]:
        out_dir.mkdir(parents=True, exist_ok=True)
        files = {
            out_dir / f"{self.name}.kicad_pro": self.project(),
            out_dir / f"{self.name}.kicad_sch": self.schematic(),
            out_dir / f"{self.name}.kicad_pcb": self.board(),
        }
        rules = self.rule_file()
        if rules is not None:
            files[out_dir / rules[0]] = rules[1]
        files.update(self.lib_tables(out_dir))
        for rel in self.files:  # all are judged before any is written
            if Path(rel).is_absolute() or ".." in Path(rel).parts:
                raise ValueError(f"Design.files: {rel} is no path under the project")
            if not Path(rel).parts:
                raise ValueError(f"Design.files: {rel} names no file under the project")
            if out_dir / rel in files:
                raise ValueError(f"Design.files: {rel} is a file write() makes itself")
        for rel, text in self.files.items():
            (out_dir / rel).parent.mkdir(parents=True, exist_ok=True)
            files[out_dir / rel] = text
        if self.mounting or self.isolation:
            if out_dir / "mounting.json" in files:
                raise ValueError("Design.files: mounting.json is the file mounting_hole() writes")
            if "holes" in self.isolation:
                raise ValueError("Design.isolation: `holes` is what mounting_hole() writes")
            said = {**({"holes": self.mounting} if self.mounting else {}), **self.isolation}
            files[out_dir / "mounting.json"] = json.dumps(said, indent=2) + "\n"
        for p, text in files.items():
            hostos.write_text(p, text)  # LF on Windows too: `design --check` compares bytes
        self.stitches = []
        self.filled = {}
        if self.zones:
            pcb = out_dir / f"{self.name}.kicad_pcb"
            self.filled = fill_zones(pcb)
            if self.segments:  # a routed board: tracks cut the pours, stitch the pieces back together
                added, self.islands = stitch_zones(self, pcb)
                if added:
                    hostos.write_text(pcb, self.board())
                    self.filled = fill_zones(pcb)
        return list(files)


def _kicadchild():
    """tools/kicadchild.py: the step that reads KiCad's pcbnew, run as a child under KiCad's Python."""
    here = str(Path(__file__).resolve().parent)
    if here not in sys.path:
        sys.path.insert(0, here)
    import kicadchild

    return kicadchild


def _stitch_request(design: Design, pcb: Path, legend: list[dict] | None = None) -> dict:
    """What the stitch search needs of the design, as JSON (tools/kicadchild.py stitch): once per poured
    net, its via and that via's reach on each copper layer; the copper layers; the keepouts; every
    track; every pad's box. The design does not change during a round but for the vias it gains, and the
    search reads those from the written board."""
    copper = design.copper_names()
    holes = design.hole_clearances()
    nets = []
    # Once per poured net: the search reads every zone of the net, so a net with two zones (a plane
    # and a face pour) looped per zone would stitch each island twice in one round (M37).
    for net in dict.fromkeys(design.pcb_net_name(z["net"]) for z in design.zones):
        spec = design.class_of(net)
        size, drill = spec["via"], spec["via_drill"]
        reach = {ly: design.via_reach(size / 2, drill, ly, design.clearance, holes) for ly in copper}
        nets.append({"net": net, "size": size, "drill": drill, "reach": reach})
    return {
        "pcb": str(pcb),
        "copper": copper,
        "nets": nets,
        **_blocker_data(design, design.pad_boxes(), legend),
    }


def _area_at(areas: list[dict], x: float, y: float, r: float) -> str | None:
    """The name of the first of `areas` a via of radius `r` at (x, y) would touch, or None; an area made
    with `copper=False` lets vias through."""
    for k in areas:
        if not k.get("copper", True):
            continue
        poly = k["polygon"]
        edges = zip(poly, poly[1:] + poly[:1], strict=True)
        if _inside_polygon(x, y, poly) or min(_seg_dist((x, y), a, b) for a, b in edges) < r:
            return k["name"]
    return None


def _blocker_data(design: Design, boxes: list[PadBox], legend: list[dict] | None = None) -> dict:
    """The keepouts, tracks and pads a stitching via keeps clear of, as JSON. The keepouts are the
    design's and the legend's via keep-offs (`Design.legend_keepoffs()`, or `legend` where the caller
    read them once): a stitching via under a text fails the legend check as a router's does."""
    legend = design.legend_keepoffs() if legend is None else legend
    return {
        "keepouts": [
            {"name": k["name"], "polygon": [list(p) for p in k["polygon"]], "copper": k.get("copper", True)}
            for k in (*design.keepouts, *design.pullbacks(), *legend)
        ],
        "segments": [[n, list(a), list(b), w, ly] for n, a, b, w, ly in design.segments],
        "boxes": [
            {"net": b.net, "layer": b.layer, "x1": b.x1, "y1": b.y1, "x2": b.x2, "y2": b.y2} for b in boxes
        ],
    }


def stitch_zones(design: Design, pcb: Path, rounds: int = 6) -> int:
    """Add vias of a poured net wherever a track has cut a pad off from the rest of its pour.

    The router treats a pour as a plane and leaves its pads alone; KiCad then fills around the
    other nets' tracks, and a pad can end up on an island. Each round reads the filled board, finds
    the islands that hold pads, and drops a via through each one into the main pour on the other
    side; the board is re-filled and read again until every pad is on the main pour or no via fits.
    Returns (vias added, islands left), an island being the sorted pad names it holds.

    The reading is KiCad's own geometry (pcbnew), which on macOS and Windows only KiCad's own Python
    imports: each round runs in tools/kicadchild.py as a child under that Python. Without it the board
    stays unstitched, in 1 line, and the DRC judges the islands.
    """
    child = _kicadchild()
    added = 0
    left: list[list[str]] = []
    legend = design.legend_keepoffs()  # the texts do not move between rounds
    for _ in range(rounds):
        request = _stitch_request(design, pcb, legend)
        try:
            said = child.run("stitch", request)
        except child.Missing as exc:
            print(f"stitch: {exc}; islands are left to the DRC", file=sys.stderr)
            return added, left
        left = [list(island) for island in said["left"]]
        sizes = {job["net"]: (job["size"], job["drill"]) for job in request["nets"]}
        for found in said["stitches"]:
            net, spot = found["net"], (found["at"][0], found["at"][1])
            size, drill = sizes[net]
            design.vias.append((net, spot, size, drill))
            design.stitches.append(
                {
                    "net": net,
                    "at": spot,
                    "layer": found["layer"],
                    "to": found["to"],
                    "pads": [n for n in found["island"] if not n.startswith("via@")],
                }
            )
            added += 1
        if not said["stitches"]:
            break
        hostos.write_text(pcb, design.board())
        fill_zones(pcb)
    return added, left


def _via_blocker(
    pcbnew,
    design: Design,
    pieces: list,
    boxes: list[PadBox],
    net: str,
    r: float,
    rest: list[str],
    drill: float = 0.0,
):
    """The `blocked` test for a stitching via of `net`, radius `r` and hole `drill`: True where a
    keepout refuses it, or where on one of the `rest` layers (those it passes without joining) it is
    neither inside the net's own fill nor clear of the other nets' tracks and pads, by the copper
    clearance or the layer's hole clearance, whichever is further (M79). The test itself is the
    child's (tools/kicadchild.py via_blocker), on the design's data as the child gets it."""
    holes = design.hole_clearances()
    reach = {ly: design.via_reach(r, drill, ly, design.clearance, holes) for ly in design.copper_names()}
    return _kicadchild().via_blocker(pcbnew, _blocker_data(design, boxes), pieces, net, r, rest, reach)


def fill_zones(pcb: Path, kicad_cli: str | None = None) -> dict:
    """Fill the board's zones in place with KiCad (headless) and save it in KiCad's own format. Returns
    the DRC report of the filled board."""
    return drc_report(pcb, kicad_cli, fill=True)


def drc_report(pcb: Path, kicad_cli: str | None = None, fill: bool = False) -> dict:
    """KiCad's DRC of a board as its JSON report; with `fill`, after it fills the zones and saves the
    board. The kicad-cli is the one doctor and the gates run (hostos.kicad_cli: PATH, then where KiCad's
    installer puts it, or the file KICAD_CLI names), or `kicad_cli` when given; never `kicad-cli` on
    PATH alone, which found none on macOS and Windows (M374)."""
    exe = hostos.found_program([kicad_cli]) if kicad_cli else hostos.kicad_cli()
    if exe is None:
        raise FileNotFoundError("kicad-cli is needed to fill zones" if fill else "kicad-cli")
    with tempfile.TemporaryDirectory() as tmp:
        out = Path(tmp) / "drc.json"
        refill = ["--refill-zones", "--save-board"] if fill else []
        proc = subprocess.run(
            [exe, "pcb", "drc", *refill, "--format", "json", "--output", str(out), str(pcb)],
            capture_output=True,
            encoding="utf-8",
            errors="replace",
            check=False,
        )
        report = json.loads(out.read_text(encoding="utf-8")) if out.is_file() else {}
    if proc.returncode not in (0, 5):  # 5: violations found, the gates report those
        doing = "fill the zones of" if fill else "check"
        raise RuntimeError(f"kicad-cli could not {doing} {pcb}: {proc.stderr.strip() or proc.stdout.strip()}")
    return report


NET_IN_ITEM_RE = re.compile(r"\[([^\]]+)\]")


def open_connections(report: dict) -> tuple[int, dict | None]:
    """The count of a DRC report's unconnected items, and the first: its net as the design names it
    (KiCad writes a local net /NAME) and its 2 ends, each as KiCad describes it with its place."""
    items = report.get("unconnected_items", [])
    if not items:
        return 0, None
    ends = items[0].get("items", [])
    m = next((NET_IN_ITEM_RE.search(e.get("description", "")) for e in ends), None)
    net = m.group(1).removeprefix("/") if m else "?"
    said = [
        f"{e.get('description', '')} at ({e.get('pos', {}).get('x', 0):g}, {e.get('pos', {}).get('y', 0):g})"
        for e in ends
    ]
    return len(items), {"net": net, "ends": said}


PAD_IN_ITEM_RE = re.compile(r"^Pad (\S+) (?:\[[^\]]*\] )?of (\S+) on")
# How far out from a pad the report looks for a way in or out, mm: a lane through a part's neighbours.
EXIT_REACH = 1.0
EXIT_RAYS = 16


def open_items(report: dict) -> list[dict]:
    """Every unconnected item of a DRC report: its net as KiCad writes it (/NAME for a local net), and
    its 2 ends, each with KiCad's description, its place, and its part and pad when it is a pad."""
    out = []
    for item in report.get("unconnected_items", []):
        ends = []
        for e in item.get("items", []):
            said = e.get("description", "")
            m = PAD_IN_ITEM_RE.match(said)
            pos = e.get("pos", {})
            ends.append(
                {
                    "what": said,
                    "at": (float(pos.get("x", 0)), float(pos.get("y", 0))),
                    "ref": m.group(2) if m else "",
                    "pad": m.group(1) if m else "",
                }
            )
        m = next((NET_IN_ITEM_RE.search(e["what"]) for e in ends if NET_IN_ITEM_RE.search(e["what"])), None)
        out.append({"net": m.group(1) if m else "?", "ends": ends})
    return out


# A DRC violation's rule, as KiCad 10 writes it inside the description's brackets: "rule 'fab: inner
# drill to copper 13 mil' clearance 0.3302 mm", "netclass 'HV' clearance 0.8000 mm", "board setup
# constraints edge clearance 0.3000 mm"; the actual value follows a semicolon.
RULE_IN_VIOLATION_RE = re.compile(r"\(([^();]+);")
RULE_FILE_RE = re.compile(r"^rule '")
# The kinds of DRC error a router's copper can make.
COPPER_KINDS = (
    "clearance",
    "hole_clearance",
    "hole_to_hole",
    "copper_edge_clearance",
    "shorting_items",
    "tracks_crossing",
    "track_width",
    "annular_width",
    "via_diameter",
    "drill_out_of_range",
    "items_not_allowed",
)


def drc_errors(report: dict) -> dict[str, int]:
    """A DRC report's violations of severity error, counted by kind, the most frequent first."""
    kinds: dict[str, int] = {}
    for v in report.get("violations", []):
        if v.get("severity") == "error":
            kinds[v.get("type", "?")] = kinds.get(v.get("type", "?"), 0) + 1
    return dict(sorted(kinds.items(), key=lambda kv: (-kv[1], kv[0])))


# A track as KiCad's DRC report names it: "Track [/A] on F.Cu, length 8.0000 mm".
TRACK_ITEM_RE = re.compile(r"^Track \[.*\] on (\S+), length ([\d.]+) mm")


def _hand_track(net: str, said: str, at: tuple[float, float], hand: list, board: list) -> bool | None:
    """Whether the track a DRC item names is the design's own, by its geometry: the track of the written
    board (`board`) on that net and layer, of that length, with an end at the item's place (or the place
    on it), lies along a hand segment of the net and layer. A hand track split where the router joined
    it is still the design's; a router track that starts on a hand track's end is not. None where no
    track of `board` fits the item."""
    m = TRACK_ITEM_RE.match(said)
    if not m:
        return None
    layer, length = m.group(1), float(m.group(2))
    fits = [
        s
        for s in board
        if s[0] == net
        and s[4] == layer
        and abs(math.hypot(s[2][0] - s[1][0], s[2][1] - s[1][1]) - length) < 0.002
    ]
    ends = [s for s in fits if min(math.hypot(p[0] - at[0], p[1] - at[1]) for p in s[1:3]) < 0.002]
    fits = ends or [s for s in fits if _seg_dist(at, s[1], s[2]) < 0.002]
    if not fits:
        return None
    return all(
        any(
            n == net and ly == layer and _seg_dist(s[1], a, b) < 0.003 and _seg_dist(s[2], a, b) < 0.003
            for n, a, b, _, ly in hand
        )
        for s in fits
    )


def router_breaks(
    report: dict, hand_segments: list, hand_vias: list, board_segments: list = ()
) -> list[dict]:
    """The rules a router's copper broke, from KiCad's DRC of the routed board: 1 row per kind and
    rule, with the count, the nets of the router's tracks and vias in it, and `file_rule` when the rule
    is one of the project's rule file (<name>.kicad_dru), which a board router does not read. An error
    counts when 1 of its items is a track or a via the design did not draw: `hand_segments` and
    `hand_vias` are the design's own copper before the route. A via is told from the router's by net
    and place; a track by its geometry on the written board's tracks, `board_segments` (_hand_track),
    and by net and end where none of them fits the item."""
    ends = {(n, round(x, 3), round(y, 3)) for n, a, b, _, _ in hand_segments for x, y in (a, b)}
    ends |= {(n, round(x, 3), round(y, 3)) for n, (x, y), _, _ in hand_vias}
    rows: dict[tuple[str, str], dict] = {}
    for v in report.get("violations", []):
        if v.get("severity") != "error" or v.get("type") not in COPPER_KINDS:
            continue
        nets = []
        for item in v.get("items", []):
            said = item.get("description", "")
            if not said.startswith(("Track", "Via")):
                continue
            m = NET_IN_ITEM_RE.search(said)
            net = m.group(1) if m else ""
            pos = item.get("pos", {})
            at = (float(pos.get("x", 0)), float(pos.get("y", 0)))
            hand = _hand_track(net, said, at, hand_segments, list(board_segments))
            if hand is None:
                hand = (net, round(at[0], 3), round(at[1], 3)) in ends
            if not hand:
                nets.append(net.removeprefix("/"))
        if not nets:
            continue
        m = RULE_IN_VIOLATION_RE.search(v.get("description", ""))
        rule = m.group(1).strip() if m else v.get("description", "")
        row = rows.setdefault(
            (v["type"], rule),
            {
                "kind": v["type"],
                "rule": rule,
                "count": 0,
                "nets": [],
                "file_rule": bool(RULE_FILE_RE.match(rule)),
            },
        )
        row["count"] += 1
        row["nets"] = sorted({*row["nets"], *nets})
    return sorted(rows.values(), key=lambda r: (-r["count"], r["kind"], r["rule"]))


# ------------------------------------------------------- design files, routing


LOCKS = None  # layout-lock: the layoutlock.Session in force while a build() runs


def load_design(path: Path, locks=None) -> Design:
    """Import a design file and call its build() -> Design. The layout locks beside the file
    (tools/layoutlock.py; `locks` is a session in place of the file's) hold on the design it gives;
    where 1 cannot, layoutlock.NotHonoured, a ValueError, names each."""
    path = Path(path).resolve()
    import layoutlock

    locks = locks or layoutlock.Session.of(path)
    with layoutlock.holding(locks):
        design = _build_design(path)
    if locks is not None:
        locks.finish(design)
    return design


def _build_design(path: Path) -> Design:
    spec = importlib.util.spec_from_file_location(path.stem, path)
    if spec is None or spec.loader is None:
        raise ImportError(f"cannot import {path}")
    module = importlib.util.module_from_spec(spec)
    sys.modules[path.stem] = module
    spec.loader.exec_module(module)
    build = getattr(module, "build", None)
    if build is None:
        raise AttributeError(f"{path} has no build() -> Design")
    design = build()
    if not isinstance(design, Design):
        raise TypeError(f"{path}: build() returned {type(design).__name__}, not Design")
    design.check_power_nets()  # here, before a caller checks, routes or writes anything
    design.check_look()
    return design


def board_copper(path: Path) -> dict:
    """The tracks and vias of a .kicad_pcb as a Design holds them: "segments" (net, start, end, width,
    layer) and "vias" (net, at, size, drill), with the number of "arcs", which are not read. Takes
    the numbered nets kicadgen writes and the named nets KiCad 10 saves."""
    root = parse(Path(path).read_text(encoding="utf-8"))
    names = {str(a[0]): str(a[1]) for a in (atoms(n) for n in children(root, "net")) if len(a) >= 2}

    def net_of(node: Node) -> str:
        n = child(node, "net")
        value = atoms(n)[0] if n is not None and atoms(n) else ""
        return str(value) if isinstance(value, Q) else names.get(str(value), str(value))

    def point(node: Node, head: str) -> tuple[float, float]:
        x, y = atoms(child(node, head))[:2]
        return (num(x), num(y))

    segments = [
        (
            net_of(s),
            point(s, "start"),
            point(s, "end"),
            num(atoms(child(s, "width"))[0]),
            str(atoms(child(s, "layer"))[0]),
        )
        for s in children(root, "segment")
    ]
    vias = [
        (net_of(v), point(v, "at"), num(atoms(child(v, "size"))[0]), num(atoms(child(v, "drill"))[0]))
        for v in children(root, "via")
    ]
    # What a through via is not: a type token (blind, buried, micro) and the 2 layers it joins, 1 row
    # per via in the order of "vias".
    via_kinds = [
        (" ".join(str(a) for a in atoms(v)), tuple(str(a) for a in atoms(child(v, "layers") or ["layers"])))
        for v in children(root, "via")
    ]

    def layers_of(node: Node) -> tuple[str, ...]:
        found = child(node, "layers") or child(node, "layer")
        return tuple(str(a) for a in atoms(found)) if found is not None else ()

    # The copper pours (a rule area is no copper), and each footprint's reference and place.
    zones = [(net_of(z), layers_of(z)) for z in children(root, "zone") if child(z, "keepout") is None]
    footprints = []
    for fp in children(root, "footprint"):
        ref = next(
            (str(atoms(p)[1]) for p in children(fp, "property") if atoms(p)[:1] == ["Reference"]),
            "",
        )
        at = tuple(num(a) for a in atoms(child(fp, "at") or ["at"]))
        footprints.append((ref, at, layers_of(fp)))
    return {
        "segments": segments,
        "vias": vias,
        "arcs": len(children(root, "arc")),
        "via_kinds": via_kinds,
        "zones": zones,
        "footprints": footprints,
    }


def board_parts(text: str) -> dict[str, tuple]:
    """What a route of a board holds to, from a .kicad_pcb's text: each footprint by its reference, with
    its library name, its place (x, y, angle, to 0.1 um), its side, and its pads' nets by pad number.
    2 boards whose parts are equal by this are 1 placement: a track of one lands on the same pads of the
    other, so their counts of open connections can be compared. Takes the numbered nets kicadgen writes
    and the named nets KiCad 10 saves."""
    root = parse(text)
    names = {str(a[0]): str(a[1]) for a in (atoms(n) for n in children(root, "net")) if len(a) >= 2}

    def net_of(node: Node) -> str:
        found = atoms(child(node, "net") or ["net"])
        if not found:
            return ""
        last = found[-1]
        return str(last) if isinstance(last, Q) else names.get(str(last), str(last))

    parts: dict[str, tuple] = {}
    for fp in children(root, "footprint"):
        ref = next(
            (str(atoms(p)[1]) for p in children(fp, "property") if atoms(p)[:1] == ["Reference"]),
            "",
        )
        at = [round(num(a), 4) for a in atoms(child(fp, "at") or ["at"])]
        side = atoms(child(fp, "layer") or ["layer"])
        pads = sorted((str(atoms(p)[0]), net_of(p)) for p in children(fp, "pad") if atoms(p))
        lib = atoms(fp)[0] if atoms(fp) else ""
        parts[ref] = (str(lib), tuple(at + [0.0] * (3 - len(at))), str(side[0]) if side else "", tuple(pads))
    return parts


def parts_changed(before: dict[str, tuple], after: dict[str, tuple]) -> str:
    """How 2 boards' parts (board_parts) differ, in a few words; "" when they are 1 placement."""
    gone, new = sorted(set(before) - set(after)), sorted(set(after) - set(before))
    moved = sorted(r for r in set(before) & set(after) if before[r][:3] != after[r][:3])
    rewired = sorted(r for r in set(before) & set(after) if before[r][3] != after[r][3])
    said = []
    for words, refs in (
        ("left out", gone),
        ("added", new),
        ("moved", moved),
        ("with other pad nets", rewired),
    ):
        if refs:
            shown = ", ".join(refs[:4]) + (f" and {len(refs) - 4} more" if len(refs) > 4 else "")
            said.append(f"{shown} {words}")
    return "; ".join(said)


# What a route of 1 design changes in its board: the copper a router draws and the fill of each pour.
ROUTE_COPPER = ("segment", "arc", "via")
ROUTE_FILL = ("filled_polygon", "fill_segments", "filled_areas_thickness")


def board_frame(text: str) -> str:
    """A .kicad_pcb's text without what a route changes (ROUTE_COPPER at the top, ROUTE_FILL in each
    pour): its outline, parts, pours as drawn, rule areas, texts and setup. 2 boards of 1 design and 1
    project file have 1 frame, whatever routed them; a board made from an older design (an outline, a
    pour, a rule area or a board setting changed since) has another."""
    root = parse(text)
    kept: Node = [root[0]]
    for item in root[1:]:
        if isinstance(item, list) and item and item[0] in ROUTE_COPPER:
            continue
        if isinstance(item, list) and item and item[0] == "zone":
            item = [c for c in item if not (isinstance(c, list) and c and c[0] in ROUTE_FILL)]
        kept.append(item)
    return dumps(kept)


if str(Path(__file__).resolve().parent) not in sys.path:
    sys.path.insert(0, str(Path(__file__).resolve().parent))
import routers  # noqa: E402  (tools/routers.py: the routers behind route())
import timings  # noqa: E402  (tools/timings.py: the stages of the running command's timing line)

# A fine-pitch part: 0.5 mm pitch or less (PROCESSES.md P4 step 11). Its nets are the route's second stage.
FINE_PITCH = 0.5
# 2 nets are a pair when their names differ only in an ending of a pair: `TX_P` and `TX_N`, `USB_D+`
# and `USB_D-`, `USB_DP` and `USB_DN`. A bare + and - (a rail V+ and V-, BAT+ and BAT-) or a last N or P
# alone (CAN, EN, VIN) names no pair.
PAIR_ENDS = {"_P": "_N", "_N": "_P", "D+": "D-", "D-": "D+", "DP": "DN", "DN": "DP"}


def pad_pitch(fp: Footprint) -> float:
    """The pin pitch of a footprint: the least distance between the centres of 2 pads of 2 different
    pins, inf with fewer than 2 pins. A pin is the copper pads of 1 number: pads of 1 number (a pin
    drawn as 2 shapes, an exposed pad in pieces) are never measured against each other. Left out: pads
    with no copper or no number (paste-only), and on a part whose pins are all surface pads, a number
    with a plated hole among its pads (an exposed pad's thermal vias)."""
    copper = [
        p
        for p in fp.pads
        if p.number and p.kind != "np_thru_hole" and any(lay.endswith(".Cu") for lay in p.layers)
    ]
    holed = {p.number for p in copper if p.kind == "thru_hole"}
    others = [p for p in copper if p.number not in holed]
    if others and all(p.kind == "smd" for p in others):
        copper = others
    gaps = [
        math.hypot(a.x - b.x, a.y - b.y)
        for i, a in enumerate(copper)
        for b in copper[i + 1 :]
        if a.number != b.number
    ]
    return round(min((g for g in gaps if g > 1e-6), default=math.inf), 6)


def pair_of(net: str) -> str:
    """The name of the other net of a pair, by its last 2 characters; "" when they end no pair."""
    end = PAIR_ENDS.get(net[-2:])
    return net[:-2] + end if end else ""


class RouteRefused(RuntimeError):
    """The board holds hand copper a router cannot be handed; `problems` is Design.route_problems()."""

    def __init__(self, problems: list[str]):
        super().__init__(f"{len(problems)} problem(s) in the hand copper: {problems[0]}")
        self.problems = problems


# The sessions `route(reuse=True)` keeps: a design's rounds of 1 route and the last few boards.
SESSIONS_KEPT = 8


def route(
    design: Design,
    build_dir: Path,
    jar: Path | None = None,
    passes: int = 60,
    timeout: int | None = 900,
    java: str | None = None,
    seed: dict | None = None,
    threads: int = 0,
    order: bool = False,
    router: str = routers.FREEROUTING,
    reuse: bool = False,
) -> dict:
    """Export the DSN, run the router, merge the session into the design. Returns a summary.
    `reuse` keeps each session of a router that repeats (`routers.Router.repeatable`) in
    `build_dir`/sessions/ under the hash of what the router was handed, the newest SESSIONS_KEPT of
    them, and reads the kept one in place of a run with the same input: the summary's `reused` says
    whether every run of this route was read so.
    `router` names 1 router, of `routers.ROUTERS` or `routers.BOARD_ROUTERS` (FreeRouting 1.9.0 when the
    caller names none: `--router auto`, every command's default, is `workcenter design`'s choice between
    2 runs of this function); `jar` and `java`, when given,
    replace its own. `threads` above 0 is the router's `-mt`. `order` routes the stages of
    `Design.route_stages()` one after the other, a router run each, and lists them in the summary's
    "stages"; it takes no seed.
    `seed` is a previous route's copper as `Design.seed_wiring()` keeps it. The summary's `unrouted` is
    the router's own count when its log has one, else `Design.bare_connections()` when the route left
    every connection without copper, else None. Every rule here is Via's: the router only
    turns the DSN into a session (the autoroute skill's "The rules around a route")."""
    board = routers.BOARD_ROUTERS.get(router)
    if board is not None:
        if order or seed:
            raise ValueError(f"{board.label} reads the board, not a DSN: it takes no --order and no --seed")
        engine = None
        why = board.absent()
    else:
        engine = routers.get(router)
        if jar is not None or java is not None:
            engine = dataclasses.replace(
                engine,
                jar_env="",
                jar_default=Path(jar) if jar is not None else engine.jar(),
                java_env="",
                java_default=java if java is not None else engine.java(),
            )
        why = engine.absent()
    if why:
        raise FileNotFoundError(why)
    # Hand copper a router cannot be handed: refused before a file is written or any router starts
    # (RouteRefused, a RuntimeError as every failed route is). FreeRouting reads it with a warning and
    # waits; a board router is handed the same copper, and it is refused for it too.
    problems = design.route_problems()
    if problems:
        raise RouteRefused(problems)
    # `timeout=None`: the time limit follows the board's size, for every router, and the stop says so.
    sized = ""
    if timeout is None:
        n = design.connections()
        timeout = routers.sane_seconds(n)
        sized = (
            f"The limit is the one for a board of {n} connections ({routers.SANE_FLOOR} s and "
            f"{routers.SANE_EACH} s for each, {routers.SANE_MOST} s at most). Try: `--timeout N` for a "
            "board that needs longer; else give the router room (parts further apart, a second routing "
            "layer), or take hand copper out until it routes, to find the track it cannot pass"
        )
    if board is not None:
        return route_board(design, build_dir, board, passes, timeout, threads, sized=sized, reuse=reuse)
    build_dir = Path(build_dir)
    build_dir.mkdir(parents=True, exist_ok=True)
    dsn, ses, log = (
        build_dir / f"{design.name}.dsn",
        build_dir / f"{design.name}.ses",
        build_dir / "freerouting.log",
    )

    # What the router was handed and what it gave back, hashed: 2 routes with 1 `input` and a repeatable
    # router give 1 `session`, so a changed session says the input changed.
    given, got = hashlib.sha256(), hashlib.sha256()
    given.update(
        f"{engine.name} {engine.version()} passes {passes} threads {threads} {design.hand_classes()}".encode()
    )

    keeps = reuse and engine.repeatable()
    read_again: list[bool] = []

    def freerouting(dsn: Path, ses: Path, log: Path) -> str:
        given.update(dsn.read_bytes())
        kept = build_dir / "sessions" / given.hexdigest()[:24]
        if keeps and kept.with_suffix(".ses").is_file() and kept.with_suffix(".log").is_file():
            shutil.copyfile(kept.with_suffix(".ses"), ses)
            shutil.copyfile(kept.with_suffix(".log"), log)
            text = log.read_text(encoding="utf-8")
            os.utime(kept.with_suffix(".ses"))
            read_again.append(True)
        else:
            with timings.stage(f"route: {engine.name}"):
                text = engine.run(
                    dsn, ses, log, passes, threads, timeout, build_dir, design.hand_classes(), sized
                )
            read_again.append(False)
            if keeps:
                kept.parent.mkdir(exist_ok=True)
                shutil.copyfile(ses, kept.with_suffix(".ses"))
                shutil.copyfile(log, kept.with_suffix(".log"))
                by_age = sorted(kept.parent.glob("*.ses"), key=lambda p: p.stat().st_mtime_ns)
                for old in by_age[:-SESSIONS_KEPT]:
                    old.unlink(missing_ok=True)
                    old.with_suffix(".log").unlink(missing_ok=True)
        got.update(ses.read_bytes())
        return text

    stages = []
    if order and seed:
        raise ValueError("an ordered route takes no seed")
    if order and design.route_stages():
        # Each stage routes its nets on the copper of the stages before it, which merge_ses has made
        # the design's own and dsn() hands the router as fixed wiring. A net the design draws copper
        # for is in the first stage (route_stages): the router is not handed wiring of a net it lacks.
        done: set[str] = set()
        for i, (stage, nets) in enumerate(design.route_stages(), start=1):
            done |= set(nets)
            files = [build_dir / f"{design.name}.{i}-{stage}{ext}" for ext in (".dsn", ".ses", ".log")]
            hostos.write_text(files[0], design.dsn(nets=done))
            text = freerouting(*files)
            s, v = design.merge_ses(files[1].read_text(encoding="utf-8"))
            stages.append(
                {
                    "stage": stage,
                    "nets": nets,
                    "segments": s,
                    "vias": v,
                    "unrouted": engine.unrouted(text),
                    "log": str(files[2]),
                }
            )
        dsn, ses, log = files
        segments, vias = sum(s["segments"] for s in stages), sum(s["vias"] for s in stages)
    else:
        hostos.write_text(dsn, design.dsn(seed))
        text = freerouting(dsn, ses, log)
        segments, vias = design.merge_ses(ses.read_text(encoding="utf-8"))
    # FreeRouting 1.9.0 logs no count, and it ends with exit code 0 on a board where it joined nothing
    # (every part outside the outline, a width that enters no pad). Such a board holds no copper for any
    # net that needs it, and its connections are the count; with copper on one of them the DRC decides.
    count = engine.unrouted(text)
    unrouted = count if count is not None else design.bare_connections() or None
    return {
        "router": engine.name,
        "repeatable": engine.repeatable(),
        "input": given.hexdigest()[:12],
        "session": got.hexdigest()[:12],
        "dsn": str(dsn),
        "ses": str(ses),
        "log": str(log),
        "segments": segments,
        "vias": vias,
        "unrouted": unrouted,
        # The router's own count of clearance violations, not judged here: the DRC judges clearances.
        "violations": engine.violations(text),
        **({"stages": stages} if stages else {}),
        **({"reused": bool(read_again) and all(read_again)} if reuse else {}),
    }


def route_board(
    design: Design,
    build_dir: Path,
    engine: routers.BoardRouter,
    passes: int = 60,
    timeout: int = 900,
    threads: int = 0,
    sized: str = "",
    reuse: bool = False,
) -> dict:
    """Route the design with a router that reads and writes a .kicad_pcb, and add the copper it drew
    to the design. Returns route()'s summary, with `board_in` and `board_out` where a DSN route has
    `dsn` and `ses`. route() has already refused hand copper (Design.route_problems) and sized a time
    limit nobody gave; `sized` says where it came from and ends the time limit's line.

    `reuse` keeps each routed board, its statistics and its log in `build_dir`/sessions/<router>/
    under the hash of all the router was handed (its name and version, the passes, the threads, the
    budget, the layers, the nets left alone, the board and the project), the newest SESSIONS_KEPT of
    them, and reads the kept one in place of a run with the same input: the summary's `reused` says so.
    A run that ended at its time budget is not kept: a second run may stop elsewhere.

    The router gets a copy of the board in `build_dir/<router>/` (`Design.router_board()`: the board
    with a keep-off round each hole without copper, the project with every layer's hole clearance),
    never the project's own file. It is told the routing layers (a plane layer takes no track), the
    passes, the threads, a time budget inside `timeout`, and each net of a hand class to leave alone.
    Copper the design already holds (`track`, `via`, a reserved via) must come back as it went in; what
    follows it in the routed board is the router's and joins the design as a session's wires do. The
    summary's `unrouted` is the router's own count from its statistics file."""
    why = engine.absent()
    if why:
        raise FileNotFoundError(why)
    folder = Path(build_dir) / engine.name
    shutil.rmtree(folder, ignore_errors=True)
    folder.mkdir(parents=True)
    pcb, pro = folder / f"{design.name}.kicad_pcb", folder / f"{design.name}.kicad_pro"
    out, stats_file = folder / f"{design.name}.routed.kicad_pcb", folder / "stats.json"
    log = Path(build_dir) / f"{engine.name}.log"
    board_text, project_text = design.router_board()
    hostos.write_text(pcb, board_text)
    hostos.write_text(pro, project_text)
    if design.zones:
        # The pours filled and the board saved by KiCad, as write() leaves a board. Tracewright 0.1.1
        # on the board as kicadgen writes it, pours unfilled, drew its ground stubs on a plane layer it
        # was told to leave alone and then threw the whole ground net away ("discarded by final DRC":
        # 8 of 28 connections open on ring-mouse v0.5's motion board); on the filled board it joined 28.
        with timings.stage("route: fill"):
            fill_zones(pcb)
    layers = tuple(design.routing_layers())
    have = set(design.net_ids())
    skip = tuple(
        dict.fromkeys(
            design.pcb_net_name(n)
            for name in design.hand_classes()
            for n in design.net_classes[name]["nets"]
            if design.pcb_net_name(n) in have
        )
    )
    version = engine.version()
    threads_run = threads if threads > 0 else engine.threads_default
    given = hashlib.sha256()
    given.update(
        f"{engine.name} {version} passes {passes} threads {threads_run} budget {engine.budget(timeout)} "
        f"{layers} {skip}".encode()
    )
    given.update(pcb.read_bytes())
    given.update(pro.read_bytes())
    before = board_copper(pcb)
    kept = Path(build_dir) / "sessions" / engine.name / given.hexdigest()[:24]
    kept_files = [kept.with_suffix(ext) for ext in (".kicad_pcb", ".json", ".log")]
    read_again = reuse and engine.repeatable() and all(f.is_file() for f in kept_files)
    if read_again:
        for src, dst in zip(kept_files, (out, stats_file, log), strict=True):
            shutil.copyfile(src, dst)
        os.utime(kept_files[0])
    else:
        with timings.stage(f"route: {engine.name}"):
            engine.run(pcb, out, stats_file, log, passes, threads, timeout, folder, layers, skip, sized)
    after = board_copper(out)
    n_seg, n_via = len(before["segments"]), len(before["vias"])
    if after["segments"][:n_seg] != before["segments"] or after["vias"][:n_via] != before["vias"]:
        raise RuntimeError(
            f"{engine.label} changed copper it was handed: {out} does not start with the "
            f"{n_seg} tracks and {n_via} vias of {pcb}"
        )
    if after["arcs"]:
        raise RuntimeError(
            f"{engine.label} drew {after['arcs']} arc tracks, which a design does not hold; {out}"
        )
    segments, vias = after["segments"][n_seg:], after["vias"][n_via:]
    stray = sorted({s[4] for s in segments} - set(layers))
    if stray:
        raise RuntimeError(
            f"{engine.label} drew tracks on {', '.join(stray)}, which it was told to leave alone "
            f"(the routing layers are {', '.join(layers)}); {out}"
        )
    # Every refusal below is a RuntimeError: 1 `route failed:` line, nothing merged, and `--router auto`
    # keeps the first route.
    net_ids = design.net_ids()
    for item in (*segments, *vias):
        if item[0] not in net_ids:
            raise RuntimeError(
                f"{engine.label} drew copper on net {item[0]!r}, which is not in the design; {out}"
            )
    hand_class = {n: name for name in design.hand_classes() for n in design.net_classes[name]["nets"]}
    hand_class = {design.pcb_net_name(n): name for n, name in hand_class.items()}
    for item in (*segments, *vias):
        if item[0] in skip:
            raise RuntimeError(
                f"{engine.label} drew copper on {item[0]}, a net of hand class {hand_class[item[0]]} it was "
                f"told to leave alone (--skip-net); {out}"
            )
    for net, a, b, width, layer in segments:
        hand = next(
            (
                s
                for s in before["segments"]
                if s[0] == net
                and s[4] == layer
                and _seg_dist(a, s[1], s[2]) < 0.03
                and _seg_dist(b, s[1], s[2]) < 0.03
            ),
            None,
        )
        if hand is not None and abs(hand[3] - width) > 1e-6:
            raise RuntimeError(
                f"{engine.label} drew {net} over a track the design holds, {fmt(width)} mm wide on "
                f"{fmt(hand[3])} mm, from ({fmt(a[0])}, {fmt(a[1])}) to ({fmt(b[0])}, {fmt(b[1])}) on "
                f"{layer}; {out}"
            )
    # A through via joins the first copper layer to the last; a blind, buried or micro via read as one
    # would be a hole through every layer.
    ends = (design.copper_names()[0], design.copper_names()[-1])
    for (net, at, _size, _drill), (kind, joins) in zip(vias, after["via_kinds"][n_via:], strict=True):
        if kind or tuple(joins) != ends:
            raise RuntimeError(
                f"{engine.label} drew a {kind or 'through'} via on {net} at ({fmt(at[0])}, {fmt(at[1])}) "
                f"from {' to '.join(joins) or 'no layer'}; a design holds through vias only "
                f"({ends[0]} to {ends[1]}); {out}"
            )
    new_zones = sorted(set(after["zones"]) - set(before["zones"]))
    if len(after["zones"]) > len(before["zones"]) or new_zones:
        net, on = new_zones[0] if new_zones else after["zones"][-1]
        raise RuntimeError(
            f"{engine.label} drew a pour on {net} ({', '.join(on)}), which the design does not hold; {out}"
        )
    if after["footprints"] != before["footprints"]:
        moved = next(
            (
                f"{a[0] or b[0]}"
                for a, b in zip(before["footprints"], after["footprints"], strict=False)
                if a != b
            ),
            "a footprint",
        )
        raise RuntimeError(f"{engine.label} moved or changed {moved}, a part the design places; {out}")
    got = hashlib.sha256(repr((segments, vias)).encode())
    design.segments.extend(segments)
    design.vias.extend(vias)
    design._split_junctions()
    try:
        stats = json.loads(stats_file.read_text(encoding="utf-8"))
        total, joined = int(stats["connections_total"]), int(stats["connections_routed"])
    except (OSError, ValueError, KeyError, TypeError):
        stats, total, joined = {}, None, None
    count = total - joined if total is not None else None
    unrouted = count if count is not None else design.bare_connections() or None
    # The router ended at its time budget and wrote its best board: more time may join more, and a
    # second run may stop elsewhere.
    budget = bool(stats) and float(stats.get("seconds", 0.0)) >= engine.budget(timeout) - 1
    if reuse and engine.repeatable() and not read_again and not budget and stats:
        kept.parent.mkdir(parents=True, exist_ok=True)
        for src, dst in zip((out, stats_file, log), kept_files, strict=True):
            shutil.copyfile(src, dst)
        by_age = sorted(kept.parent.glob("*.kicad_pcb"), key=lambda p: p.stat().st_mtime_ns)
        for old in by_age[:-SESSIONS_KEPT]:
            for ext in (".kicad_pcb", ".json", ".log"):
                old.with_suffix(ext).unlink(missing_ok=True)
    return {
        "router": engine.name,
        "version": version,
        "repeatable": engine.repeatable(),
        "budget": budget,
        "input": given.hexdigest()[:12],
        "session": got.hexdigest()[:12],
        "board_in": str(pcb),
        "board_out": str(out),
        "log": str(log),
        "segments": len(segments),
        "vias": len(vias),
        "unrouted": unrouted,
        "violations": None,
        "keepoffs": len(design.router_keepoffs()),
        "legend_keepoffs": len(design.legend_keepoffs()),
        "raised_classes": {c: mm for c, (mm, _rule) in design.router_class_clearances().items()},
        **({"reused": bool(read_again)} if reuse else {}),
    }


# ----------------------------------------------------------- symbol-add
#
# A project symbol from a datasheet's pin table: one unit, a rectangle, each pin on the side the table
# row names, in the row's order, 2.54 mm apart, every pin end on KiCad's 1.27 mm connection grid.

PIN_TYPES = (
    "input",
    "output",
    "bidirectional",
    "tri_state",
    "passive",
    "free",
    "unspecified",
    "power_in",
    "power_out",
    "open_collector",
    "open_emitter",
    "no_connect",
)
PIN_SIDES = ("left", "right", "top", "bottom")
PIN_COLUMNS = ("Number", "Name", "Type", "Side")
PIN_PITCH = 2.54
PIN_LENGTH = 2.54
SYMBOL_LIB_VERSION = 20241209  # KiCad 9's symbol library format, which KiCad 10 and _load_lib read
NAME_WIDTH = 1.1  # mm per character of a 1.27 mm pin name (measured on a plot), to size the body round them


def read_pin_table(path: Path) -> list[dict]:
    """A datasheet's pin table as a CSV: Number, Name, Type (KiCad's electrical type), Side."""
    with path.open(encoding="utf-8", newline="") as fh:
        reader = csv.DictReader(fh)
        missing = [c for c in PIN_COLUMNS if c not in (reader.fieldnames or [])]
        if missing:
            raise ValueError(
                f"{path.name}: no column {', '.join(missing)} (the columns are {', '.join(PIN_COLUMNS)})"
            )
        pins = []
        for n, row in enumerate(reader, start=2):
            pin = {k.lower(): (row.get(k) or "").strip() for k in PIN_COLUMNS}
            where = f"{path.name}:{n}"
            if not pin["number"]:
                raise ValueError(f"{where}: no pin number")
            if pin["type"] not in PIN_TYPES:
                raise ValueError(f"{where}: Type {pin['type']!r} is not one of {', '.join(PIN_TYPES)}")
            if pin["side"].lower() not in PIN_SIDES:
                raise ValueError(f"{where}: Side {pin['side']!r} is not one of {', '.join(PIN_SIDES)}")
            pin["side"] = pin["side"].lower()
            pin["name"] = pin["name"] or "~"
            pins.append(pin)
    numbers = [p["number"] for p in pins]
    twice = sorted({n for n in numbers if numbers.count(n) > 1})
    if twice:
        raise ValueError(f"{path.name}: pin number {', '.join(twice)} twice")
    if not pins:
        raise ValueError(f"{path.name}: no pins")
    return pins


def _grid_up(v: float) -> float:
    """Up to the next multiple of the pin pitch."""
    return math.ceil(round(v / PIN_PITCH, 6)) * PIN_PITCH


def symbol_node(
    name: str,
    pins: list[dict],
    reference: str = "U",
    footprint: str = "",
    datasheet: str = "",
    description: str = "",
) -> Node:
    """The library node of a one-unit symbol with `pins` placed on their sides, in their order."""
    side = {s: [p for p in pins if p["side"] == s] for s in PIN_SIDES}
    across = max(len(side["left"]), len(side["right"]), 1)
    along = max(len(side["top"]), len(side["bottom"]), 0)

    def longest(*sides: str) -> int:
        return max((len(p["name"]) for s in sides for p in side[s] if p["name"] != "~"), default=0)

    # A name is drawn inside the body from its pin's edge, 0.762 mm in. The left and right names must not
    # meet; the top and bottom names, standing upright, must end before the rows of side names begin.
    half_w = _grid_up(
        max(
            2 * PIN_PITCH,
            (along - 1) * PIN_PITCH / 2 + PIN_PITCH,
            (longest("left") + longest("right")) * NAME_WIDTH / 2 + 0.762 + 0.5,
        )
    )
    side_rows = (across - 1) * PIN_PITCH / 2 + 0.75 if side["left"] or side["right"] else 0
    upright = max(longest("top"), longest("bottom")) * NAME_WIDTH + 0.762 if along else 0
    half_h = _grid_up(max(PIN_PITCH, (across - 1) * PIN_PITCH / 2 + PIN_PITCH, side_rows + upright + 0.5))

    def font(hide: bool = False) -> Node:
        effects: Node = ["effects", ["font", ["size", "1.27", "1.27"]]]
        if hide:
            effects.append(["hide", "yes"])
        return effects

    def prop(key: str, value: str, x: float, y: float, hide: bool) -> Node:
        return ["property", Q(key), Q(value), ["at", fmt(x), fmt(y), "0"], font(hide)]

    def pin(p: dict, x: float, y: float, angle: int) -> Node:
        return [
            "pin",
            p["type"],
            "line",
            ["at", fmt(x), fmt(y), str(angle)],
            ["length", fmt(PIN_LENGTH)],
            ["name", Q(p["name"]), font()],
            ["number", Q(p["number"]), font()],
        ]

    drawn: list[Node] = []
    for s, angle in (("left", 0), ("right", 180)):
        row = side[s]
        top = (len(row) - 1) * PIN_PITCH / 2
        x = -(half_w + PIN_LENGTH) if s == "left" else half_w + PIN_LENGTH
        drawn += [pin(p, x, top - i * PIN_PITCH, angle) for i, p in enumerate(row)]
    for s, angle in (("top", 270), ("bottom", 90)):
        row = side[s]
        first = -(len(row) - 1) * PIN_PITCH / 2
        y = half_h + PIN_LENGTH if s == "top" else -(half_h + PIN_LENGTH)
        drawn += [pin(p, first + i * PIN_PITCH, y, angle) for i, p in enumerate(row)]
    above = half_h + (PIN_LENGTH if side["top"] else 0) + 1.27
    below = half_h + (PIN_LENGTH if side["bottom"] else 0) + 1.27
    return [
        "symbol",
        Q(name),
        ["pin_names", ["offset", "0.762"]],
        ["exclude_from_sim", "no"],
        ["in_bom", "yes"],
        ["on_board", "yes"],
        prop("Reference", reference, 0, above, False),
        prop("Value", name, 0, -below, False),
        prop("Footprint", footprint, 0, -below - 2.54, True),
        prop("Datasheet", datasheet, 0, -below - 5.08, True),
        prop("Description", description, 0, 0, True),
        [
            "symbol",
            Q(f"{name}_0_1"),
            [
                "rectangle",
                ["start", fmt(-half_w), fmt(half_h)],
                ["end", fmt(half_w), fmt(-half_h)],
                ["stroke", ["width", "0.254"], ["type", "default"]],
                ["fill", ["type", "background"]],
            ],
        ],
        ["symbol", Q(f"{name}_1_1"), *drawn],
        ["embedded_fonts", "no"],
    ]


def symbol_add(lib: Path, name: str, pins: list[dict], **props: str) -> Path:
    """Add a symbol to a project library, creating the library when it does not exist. The symbol goes in
    as text before the library's closing parenthesis, so the symbols already there keep their bytes; the
    new file replaces the old one only once it reads back with the symbol in it. A name already in the
    library is refused."""
    if not re.fullmatch(r"[A-Za-z0-9_.+-]+", name):
        raise ValueError(f"symbol name {name!r}: letters, digits and _ . + - only")
    text = lib.read_bytes().decode("utf-8") if lib.is_file() else ""
    if text:
        existing = {atoms(c)[0] for c in children(parse(text), "symbol") if atoms(c)}
        if name in existing:
            raise ValueError(f"{lib.name} already has a symbol {name}")
        body = text.rstrip()
        if not body.endswith(")"):
            raise ValueError(f"{lib.name} does not end with the library's closing parenthesis")
        head = body[:-1].rstrip() + "\n"
    else:
        head = f'(kicad_symbol_lib\n\t(version {SYMBOL_LIB_VERSION})\n\t(generator "kicadgen")\n'
    new = head + "\t" + dumps(symbol_node(name, pins, **props), 1) + "\n)\n"
    part = lib.with_name(lib.name + ".part")
    lib.parent.mkdir(parents=True, exist_ok=True)
    hostos.write_text(part, new)
    try:
        _find_symbol(parse(new), name)
    except (KeyError, ValueError) as exc:
        part.unlink()
        raise ValueError(f"{lib.name}: the new library does not read back ({exc})") from None
    part.replace(lib)
    _LIB_CACHE.pop(lib, None)
    return lib


# ------------------------------------------------------------------- cli


def _libs_and_ids(args: list[str]) -> tuple[dict[str, Path], list[str]]:
    """`--lib NAME=PATH` options (a project library) and the `Lib:Name` ids among them."""
    dirs: dict[str, Path] = {}
    ids: list[str] = []
    rest = iter(args)
    for a in rest:
        if a == "--lib":
            name, _, d = next(rest, "").partition("=")
            dirs[name] = Path(d)
        else:
            ids.append(a)
    return dirs, ids


def _symbol_add_cli(args: list[str]) -> int:
    """`symbol-add LIB --from PINS.csv [--name N] [--reference R] [--footprint F] [--datasheet URL]
    [--description TEXT]`: writes LIB only."""
    lib, table = None, None
    props: dict[str, str] = {}
    name = ""
    rest = iter(args)
    for a in rest:
        if a == "--from":
            table = Path(next(rest, ""))
        elif a == "--name":
            name = next(rest, "")
        elif a == "--reference":
            props["reference"] = next(rest, "")
        elif a == "--footprint":
            props["footprint"] = next(rest, "")
        elif a == "--datasheet":
            props["datasheet"] = next(rest, "")
        elif a == "--description":
            props["description"] = next(rest, "")
        elif lib is None and not a.startswith("--"):
            lib = Path(a)
        else:
            print(f"symbol-add: {a!r} is not an option", file=sys.stderr)
            return 2
    if lib is None or table is None:
        print("symbol-add: name the library and --from PINS.csv", file=sys.stderr)
        return 2
    try:
        pins = read_pin_table(table)
        symbol_add(lib, name or table.stem, pins, **props)
    except (OSError, ValueError) as exc:
        print(f"symbol-add: {exc}", file=sys.stderr)
        return 1
    sym = load_symbol(f"lib:{name or table.stem}", {"lib": lib})
    print(f"symbol-add: {sym.name} with {len(sym.pins)} pins into {lib}")
    for p in sym.pins:
        print(f"  {p.number:>4}  {p.name:<14} {p.etype:<14} at=({fmt(p.x)}, {fmt(p.y)}) ang={fmt(p.angle)}")
    return 0


def main(argv: list[str]) -> int:
    if len(argv) >= 2 and argv[0] == "symbol-add":
        return _symbol_add_cli(argv[1:])
    if len(argv) >= 2 and argv[0] == "pins":
        dirs, ids = _libs_and_ids(argv[1:])  # --lib NAME=FILE: a project symbol library
        for lib_id in ids:
            sym = load_symbol(lib_id, dirs)
            print(f"== {sym.lib_id}  ({len(sym.pins)} pins)")
            for p in sorted(sym.pins, key=lambda p: (len(p.number), p.number)):
                print(
                    f"  {p.number:>4}  {p.name:<14} {p.etype:<14} at=({fmt(p.x)}, {fmt(p.y)}) ang={fmt(p.angle)} len={fmt(p.length)}{'  hidden' if p.hidden else ''}"
                )
        return 0
    if len(argv) >= 2 and argv[0] == "footprint":
        dirs, ids = _libs_and_ids(argv[1:])  # --lib NAME=DIR: a project footprint library
        for lib_id in ids:
            fp = load_footprint(lib_id, dirs)
            print(f"== {fp.lib_id}  courtyard={fp.courtyard}")
            for pad in fp.pads:
                print(
                    f"  {pad.number:>4} {pad.kind:<10} {pad.shape:<9} at=({fmt(pad.x)}, {fmt(pad.y)}) ang={fmt(pad.angle)} size={fmt(pad.w)}x{fmt(pad.h)} {pad.layers}{' drill=' + fmt(pad.drill) if pad.drill else ''}"
                )
        return 0
    print(__doc__)
    return 2


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
