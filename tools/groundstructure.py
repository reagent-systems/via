#!/usr/bin/env python3
"""ground-structure: a board's grounds, read from its file: 2 grounds meet, and at 1 place; no pour is an
orphan or hangs on a thread; each ground pad has its own way to the pour; no track crosses a split.

Nothing has to be declared for a board of 1 ground. `power.json` in the project states, under
"ground-structure", what no file can say: that 2 grounds are kept apart, that they meet at several parts
on purpose, that a net with a pin named GND is no ground, that a net crosses the split. Every statement
is held to the board: one that names a part or a net it does not have, or that the copper contradicts,
fails. The DRC gate prints each finding. Standard library only; it starts no engine.
"""

from __future__ import annotations

import fnmatch
import json
import math
import re
from collections import defaultdict
from dataclasses import dataclass, field
from pathlib import Path

import boardrules
import creepage
import kicadgen
import layoutrules
import powerfile
import ratings
from boardrules import Finding, _p
from ratings import Refusal

# The documents this file cites, by their ids in rules/references/index.json (`workcenter references rules`).
CITES = {
    "ti-slyt512": "page 1 and figure 3; page 3",
    "ti-szza009": "sections 2.1.1, 2.1.7, 2.2.1 and 2.2.3, pages 4 to 8",
}
PACK = Path(__file__).resolve().parents[1] / "rules" / "ground-structure.json"
CHECK = "ground-structure"
STATED = powerfile.label(CHECK)  # as a line names the place: power.json under "ground-structure"
KEYS = ("apart", "joints", "not_ground", "crosses")
PITCH = 0.05  # mm, the cell the pours are drawn in; no fab here keeps 2 pieces of copper nearer than 0.1 mm
CELLS = 16  # cells across the width a neck is held to, so a neck is read to 1/16 of it
STEP = 0.25  # mm between the points a track is looked under at
Point = tuple[float, float]


# ---------------------------------------------------------------- the board


@dataclass
class Pad:
    ref: str
    number: str
    net: str
    at: Point
    layers: list[str]
    shapes: list[list[Point]]
    drilled: bool

    @property
    def name(self) -> str:
        return f"{self.ref}.{self.number} {_p((round(self.at[0], 2), round(self.at[1], 2)))}"


@dataclass
class Part:
    ref: str
    value: str
    footprint: str
    attributes: set[str]
    tie: bool  # the footprint joins pads of 2 nets in its own copper
    pads: list[Pad] = field(default_factory=list)


@dataclass
class Track:
    net: str
    layer: str
    width: float
    points: list[Point]


@dataclass
class Via:
    net: str
    at: Point
    size: float
    layers: list[str]


@dataclass
class Pour:
    net: str
    layer: str
    points: list[Point]
    least: float  # the zone's least thickness


@dataclass
class Board:
    copper: list[str]
    parts: list[Part] = field(default_factory=list)
    tracks: list[Track] = field(default_factory=list)
    vias: list[Via] = field(default_factory=list)
    pours: list[Pour] = field(default_factory=list)
    unfilled: list[tuple[str, str]] = field(default_factory=list)
    ends: dict | None = None  # the tracks by the place an end stands at, made when first asked

    @property
    def pads(self) -> list[Pad]:
        return [p for part in self.parts for p in part.pads]

    @property
    def left(self) -> float:
        """The x every picture of the board starts at, 5 mm left of its copper."""
        xs = [q[0] for p in self.pads for s in p.shapes for q in s]
        xs += [q[0] for i in (*self.tracks, *self.pours) for q in i.points] + [v.at[0] for v in self.vias]
        return math.floor(min(xs, default=0.0)) - 5.0

    @property
    def nets(self) -> set[str]:
        items = [*self.pads, *self.tracks, *self.vias, *self.pours]
        return {i.net for i in items} - {""}


def _word(node, head: str, default: str = "") -> str:
    found = kicadgen.child(node, head)
    got = kicadgen.atoms(found) if found is not None else []
    return str(got[0]) if got else default


def read_board(text: str) -> Board:
    """The copper of a .kicad_pcb this check reads, with each part's value, attributes and pad shapes."""
    root = kicadgen.parse(text)
    ids = {str(a[0]): str(a[1]) for n in kicadgen.children(root, "net") if len(a := kicadgen.atoms(n)) >= 2}

    def net_of(node) -> str:
        found = kicadgen.child(node, "net")
        a = kicadgen.atoms(found) if found is not None else []
        quoted = [x for x in a if isinstance(x, kicadgen.Q)]
        return str(quoted[0]) if quoted else ids.get(str(a[0]), "") if a else ""

    named = [str(ly[1]) for ly in (kicadgen.child(root, "layers") or [])[1:] if isinstance(ly, list)]
    copper = sorted((n for n in named if n.endswith(".Cu")), key=boardrules._copper_order)
    board = Board(copper)

    def on(names: list[str], through: bool = False) -> list[str]:
        if any(n in ("*.Cu", "F&B.Cu") for n in names):
            return list(copper)
        held = sorted(copper.index(n) for n in names if n in copper)
        return copper[held[0] : held[-1] + 1] if through and held else [copper[i] for i in held]

    for node in root[1:]:
        if not isinstance(node, list) or not node:
            continue
        head = node[0]
        if head in ("segment", "arc"):
            points = [boardrules._xy(kicadgen.child(node, "start"))]
            end = boardrules._xy(kicadgen.child(node, "end"))
            if head == "arc":
                points = boardrules._arc_points(points[0], boardrules._xy(kicadgen.child(node, "mid")), end)
            else:
                points.append(end)
            board.tracks.append(
                Track(net_of(node), _word(node, "layer"), float(_word(node, "width")), points)
            )
        elif head == "via":
            names = [str(x) for x in kicadgen.atoms(kicadgen.child(node, "layers"))]
            at = boardrules._xy(kicadgen.child(node, "at"))
            board.vias.append(Via(net_of(node), at, float(_word(node, "size")), on(names, through=True)))
        elif head == "footprint":
            board.parts.append(_part(node, net_of, on))
        elif head == "zone" and kicadgen.child(node, "keepout") is None:
            _zone(board, node, net_of(node), on)
    return board


def _zone(board: Board, node, net: str, on) -> None:
    fills = kicadgen.children(node, "filled_polygon")
    least = float(_word(node, "min_thickness", "0"))
    for filled in fills:
        points = [boardrules._xy(p) for p in kicadgen.children(kicadgen.child(filled, "pts"), "xy")]
        board.pours.append(Pour(net, _word(filled, "layer"), points, least))
    asked = kicadgen.child(node, "layers") or kicadgen.child(node, "layer")
    if not fills:
        names = [str(x) for x in kicadgen.atoms(asked)] if asked is not None else []
        board.unfilled += [(net, layer) for layer in on(names)]


def _part(node, net_of, on) -> Part:
    at = [float(v) for v in kicadgen.atoms(kicadgen.child(node, "at"))[:3]]
    place = boardrules._placed(at)
    texts = {str(p[1]): str(p[2]) for p in kicadgen.children(node, "property") if len(p) > 2}
    attributes = {str(a) for a in kicadgen.atoms(kicadgen.child(node, "attr") or ["attr"])}
    tie = kicadgen.child(node, "net_tie_pad_groups")
    part = Part(
        texts.get("Reference", ""),
        texts.get("Value", ""),
        str(node[1]),
        attributes,
        tie is not None and any(str(a).strip() for a in kicadgen.atoms(tie)),
    )
    for pad in kicadgen.children(node, "pad"):
        names = [str(x) for x in kicadgen.atoms(kicadgen.child(pad, "layers") or ["layers"])]
        x, y, *turn = (float(v) for v in kicadgen.atoms(kicadgen.child(pad, "at")))
        size = kicadgen.child(pad, "size")
        w, h = boardrules._xy(size) if size else (0.0, 0.0)
        # A pad's angle in the file is the board's, its place the footprint's.
        deg = turn[0] if turn else 0.0
        hole = kicadgen.child(pad, "drill")
        offset = kicadgen.child(hole, "offset") if hole is not None else None
        centre = place((x, y))
        if offset is not None:
            dx, dy = boardrules._xy(offset)
            r = math.radians(deg)
            centre = (
                centre[0] + dx * math.cos(r) + dy * math.sin(r),
                centre[1] - dx * math.sin(r) + dy * math.cos(r),
            )
        shapes = [creepage._pad_shape(centre, str(pad[3]), w, h, deg)] if min(w, h) > 0 else []
        for shape in (kicadgen.child(pad, "primitives") or [])[1:]:
            points = kicadgen.child(shape, "pts") if isinstance(shape, list) else None
            if points is not None and shape[0] == "gr_poly":
                r = math.radians(deg)
                shapes.append(
                    [
                        (
                            centre[0] + px * math.cos(r) + py * math.sin(r),
                            centre[1] - px * math.sin(r) + py * math.cos(r),
                        )
                        for px, py in (boardrules._xy(p) for p in kicadgen.children(points, "xy"))
                    ]
                )
        drilled = str(pad[2]) == "thru_hole"
        layers = on(names)
        if layers and shapes:
            part.pads.append(Pad(part.ref, str(pad[1]), net_of(pad), centre, layers, shapes, drilled))
    return part


# ---------------------------------------------------------------- a picture of the copper, 1 bit a cell


class Bits:
    """Copper drawn on a grid of `pitch` mm: a row of the grid is 1 whole number, a cell 1 bit of it, the
    1st at `left` mm. 2 of them are compared only on the same grid."""

    def __init__(self, pitch: float, left: float, rows: dict[int, int] | None = None):
        self.pitch, self.left, self.rows = pitch, left, rows if rows is not None else {}

    def draw(self, points: list[Point]) -> None:
        """Fills a polygon: every cell whose centre it holds. A pour KiCad writes is 1 outline whose holes
        are joined to it by cuts of no width, which the rule of even and odd crossings leaves out."""
        p, left, crossed = self.pitch, self.left, defaultdict(list)
        for (x1, y1), (x2, y2) in zip(points, points[1:] + points[:1], strict=True):
            if y1 == y2:
                continue
            if y1 > y2:
                x1, y1, x2, y2 = x2, y2, x1, y1
            slope = (x2 - x1) / (y2 - y1)
            for row in range(math.ceil(y1 / p - 0.5), math.ceil(y2 / p - 0.5)):
                crossed[row].append(x1 - left + ((row + 0.5) * p - y1) * slope)
        for row, xs in crossed.items():
            xs.sort()
            bits = 0
            for a, b in zip(xs[::2], xs[1::2], strict=False):
                lo, hi = math.ceil(a / p - 0.5), math.ceil(b / p - 0.5)
                if hi > lo:
                    bits |= ((1 << (hi - lo)) - 1) << lo
            if bits:
                self.rows[row] = self.rows.get(row, 0) | bits

    def meets(self, other: Bits) -> bool:
        a, b = (self, other) if len(self.rows) < len(other.rows) else (other, self)
        return any(bits & b.rows.get(row, 0) for row, bits in a.rows.items())

    def holds(self, xy: Point) -> bool:
        row, col = math.floor(xy[1] / self.pitch), math.floor((xy[0] - self.left) / self.pitch)
        return col >= 0 and bool(self.rows.get(row, 0) >> col & 1)

    def shrunk(self, k: int) -> Bits:
        """What is left when each edge moves k cells in: copper under 2k + 1 cells wide is gone."""
        widths = [math.isqrt(k * k - dy * dy) for dy in range(k + 1)]
        level: dict[int, dict[int, int]] = {}
        for w in set(widths):
            level[w] = {}
            for row, bits in self.rows.items():
                left = right = bits
                done = 0
                while done < w and bits:  # and of every shift up to w, by doubling
                    by = min(done or 1, w - done)
                    left &= left << by
                    right &= right >> by
                    done += by
                level[w][row] = left & right
        out = {}
        for row in self.rows:
            bits = level[widths[0]][row]
            for dy in range(1, k + 1):
                if not bits:
                    break
                bits &= level[widths[dy]].get(row - dy, 0) & level[widths[dy]].get(row + dy, 0)
            if bits:
                out[row] = bits
        return Bits(self.pitch, self.left, out)

    def grown(self, within: Bits) -> Bits:
        """1 cell further on every side, inside `within`."""
        out = {}
        for row, bits in self.rows.items():
            wide = bits | bits << 1 | bits >> 1
            for at in (row - 1, row, row + 1):
                got = (wide if at == row else bits) & within.rows.get(at, 0)
                if got:
                    out[at] = out.get(at, 0) | got
        return Bits(self.pitch, self.left, out)

    def pieces(self) -> list[Bits]:
        """The pieces of it that touch side to side."""
        runs: list[tuple[int, int, int]] = []
        parent: list[int] = []

        def find(i: int) -> int:
            while parent[i] != i:
                parent[i] = parent[parent[i]]
                i = parent[i]
            return i

        last_row, last = None, []
        for row in sorted(self.rows):
            bits, here, at = self.rows[row], [], 0
            while bits:
                skip = (bits & -bits).bit_length() - 1
                bits >>= skip
                at += skip
                length = (~bits & (bits + 1)).bit_length() - 1
                bits >>= length
                parent.append(len(runs))
                runs.append((row, at, at + length))
                here.append(len(runs) - 1)
                at += length
            if last_row == row - 1:
                i = j = 0
                while i < len(last) and j < len(here):
                    (_, a0, a1), (_, b0, b1) = runs[last[i]], runs[here[j]]
                    if a0 < b1 and b0 < a1:
                        parent[find(last[i])] = find(here[j])
                    if a1 < b1:
                        i += 1
                    else:
                        j += 1
            last_row, last = row, here
        out: dict[int, dict[int, int]] = {}
        for i, (row, a, b) in enumerate(runs):
            rows = out.setdefault(find(i), {})
            rows[row] = rows.get(row, 0) | ((1 << (b - a)) - 1) << a
        return [Bits(self.pitch, self.left, rows) for rows in out.values()]

    def count(self) -> int:
        return sum(bits.bit_count() for bits in self.rows.values())

    def away(self, xy: Point) -> float:
        """The straight way from a point to the nearest cell of it."""
        row0, col = math.floor(xy[1] / self.pitch), math.floor((xy[0] - self.left) / self.pitch)
        best = math.inf
        for row, bits in self.rows.items():
            if abs(row - row0) >= best:
                continue
            over, under = bits >> col, bits & ((1 << col) - 1)
            right = (over & -over).bit_length() - 1 if over else math.inf
            left = col - under.bit_length() + 1 if under else math.inf
            best = min(best, math.hypot(row - row0, min(right, left)))
        return best * self.pitch

    def middle(self) -> Point:
        """A cell of it, the middle one of its middle row."""
        rows = sorted(self.rows)
        row = rows[len(rows) // 2]
        bits = self.rows[row]
        low, high = (bits & -bits).bit_length() - 1, bits.bit_length() - 1
        cell = (low + high) // 2
        while not bits >> cell & 1:
            cell -= 1
        return (round((cell + 0.5) * self.pitch + self.left, 2), round((row + 0.5) * self.pitch, 2))


def _drawn(pitch: float, left: float, polygons: list[list[Point]]) -> Bits:
    out = Bits(pitch, left)
    for points in polygons:  # 1 at a time: 2 shapes that overlap are copper where both lie
        out.draw(points)
    return out


def _shapes(track: Track) -> list[list[Point]]:
    return [creepage.capsule(a, b, track.width) for a, b in zip(track.points, track.points[1:], strict=False)]


class Union:
    def __init__(self) -> None:
        self.parent: dict = {}

    def find(self, x):
        self.parent.setdefault(x, x)
        while self.parent[x] != x:
            self.parent[x] = self.parent[self.parent[x]]
            x = self.parent[x]
        return x

    def join(self, a, b) -> bool:
        ra, rb = self.find(a), self.find(b)
        self.parent[ra] = rb
        return ra != rb


# ---------------------------------------------------------------- which nets are grounds


def leaf(net: str) -> str:
    return net.rsplit("/", 1)[-1]


def is_ground(name: str, words: list[str]) -> bool:
    """A net or pin whose name holds a ground word: at the start or end of a piece of it (AGND, GND_PWR,
    VSSA), 0V alone as a piece. An open pin's net is none."""
    if name.startswith("unconnected-"):
        return False
    for piece in re.split(r"[^A-Z0-9]+", leaf(name).upper()):
        for word in words:
            if word == "0V":
                if piece == word:
                    return True
            elif piece.rstrip("0123456789").endswith(word) or piece.startswith(word):
                return True
    return False


def pin_facts(folder: Path) -> dict[tuple[str, str], tuple[str, str]]:
    """Each pin's name and electrical type by the part's reference and the pad's number, from the symbols
    the schematic embeds."""
    out: dict[tuple[str, str], tuple[str, str]] = {}
    for sheet in sorted(folder.glob("*.kicad_sch")):
        root = kicadgen.parse(sheet.read_text(encoding="utf-8"))
        pins: dict[str, list[tuple[str, tuple[str, str]]]] = {}
        for symbol in kicadgen.children(kicadgen.child(root, "lib_symbols") or ["x"], "symbol"):
            pins[str(symbol[1])] = [
                (_word(pin, "number"), (_word(pin, "name"), str(pin[1])))
                for unit in kicadgen.children(symbol, "symbol")
                for pin in kicadgen.children(unit, "pin")
            ]
        for symbol in kicadgen.children(root, "symbol"):
            texts = {str(p[1]): str(p[2]) for p in kicadgen.children(symbol, "property") if len(p) > 2}
            refs = {texts.get("Reference", "")}
            for project in kicadgen.children(kicadgen.child(symbol, "instances") or ["x"], "project"):
                refs |= {_word(path, "reference") for path in kicadgen.children(project, "path")}
            held = pins.get(_word(symbol, "lib_name")) or pins.get(_word(symbol, "lib_id")) or []
            for ref in refs:
                out.update({(ref, number): facts for number, facts in held})
    return out


def own_ground(board: Board, pins: dict[tuple[str, str], tuple[str, str]]) -> set[str]:
    """The parts that need a ground of their own (SZZA009 section 2.2.1: "each active component", and the
    supply's own minus): a part with a pin the symbol calls a power pin, and a connector. Without a
    schematic, a part of 3 pads or more."""
    out = set()
    for part in board.parts:
        types = [pins[(part.ref, p.number)][1] for p in part.pads if (part.ref, p.number) in pins]
        library = part.footprint.partition(":")[0]
        plug = layoutrules.CONNECTOR_RE.match(part.ref) or library.startswith(layoutrules.CONNECTOR_LIBRARY)
        if plug or any(t in ("power_in", "power_out") for t in types) or (not types and len(part.pads) > 2):
            out.add(part.ref)
    return out


# ---------------------------------------------------------------- what the project states


def stated(folder: Path, board: Board) -> dict:
    """This check's part of power.json, each part and net of it on the board. A project of 1 ground needs
    none."""
    part = powerfile.section(folder, CHECK)
    out: dict = {"apart": [], "joints": [], "not_ground": {}, "crosses": {}}
    if part is None:
        return out
    data = ratings._keys(STATED, part, (), KEYS)
    known = {leaf(n): n for n in board.nets} | {n: n for n in board.nets}
    refs = {p.ref for p in board.parts}

    def net(where: str, name: object) -> str:
        if not isinstance(name, str) or name not in known:
            raise Refusal(f"{STATED}: {where}: {name} is no net of the board")
        return known[name]

    for key, extra in (("apart", ()), ("joints", ("at",))):
        rows = data.get(key, [])
        if not isinstance(rows, list):
            raise Refusal(f"{STATED}: {key}: a list is asked")
        for i, row in enumerate(rows, start=1):
            at = f"{key} {i}"
            ratings._keys(f"{STATED}: {at}", row, ("nets", *extra, "why"))
            ratings._text(f"{STATED}: {at}: why", row["why"])
            nets = [net(at, n) for n in ratings._names(f"{STATED}: {at}: nets", row["nets"])]
            if len(set(nets)) != 2:
                raise Refusal(f"{STATED}: {at}: nets: 2 different grounds are asked")
            entry = {"nets": frozenset(nets), "why": row["why"]}
            if extra:
                entry["at"] = set(ratings._names(f"{STATED}: {at}: at", row["at"]))
                for ref in sorted(entry["at"] - refs):
                    raise Refusal(f"{STATED}: {at}: at: {ref} is not on the board")
            out[key].append(entry)
    for key in ("not_ground", "crosses"):
        rows = data.get(key, {})
        if not isinstance(rows, dict):
            raise Refusal(f"{STATED}: {key}: an object of net: why is asked")
        for name, why in rows.items():
            ratings._text(f"{STATED}: {key}: {name}", why)
            out[key][net(key, name)] = why
    return out


# ---------------------------------------------------------------- where 2 grounds meet


CAPACITOR_VALUE = re.compile(r"^\d+(\.\d+)?\s*[pnuµμm]\d*F?\b", re.IGNORECASE)
RESISTOR_VALUE = re.compile(
    r"^0+(\.0+)?$|^\d+(\.\d+)?\s*(m|k|M)?(R|Ω|ohm)\d*\b|^0\s*(R|Ω|ohm)", re.IGNORECASE
)


def kind(part: Part) -> str:
    """What a part whose every net is a ground does between them: `joint` conducts, `open` does not, `switch`
    conducts at times. The value and the footprint say it as well as the reference: a 0 ohm part named C5
    is a joint."""
    library, _, name = part.footprint.partition(":")
    letters = re.match(r"[A-Za-z]*", part.ref).group(0).upper()
    if part.tie:
        return "joint"
    if "Open" in name and "Bridged" not in name:
        return "open"  # a solder jumper that is made open
    if RESISTOR_VALUE.match(part.value) or library.startswith("Resistor"):
        return "joint"
    if letters == "C" or library.startswith("Capacitor") or CAPACITOR_VALUE.match(part.value):
        return "joint" if letters in ("L", "FB") or library.startswith("Inductor") else "open"
    if letters in ("Q", "K", "SW", "S"):
        return "switch"
    if letters in ("R", "L", "FB", "NT", "JP", "SJ", "W", "F") or library.startswith(
        ("Inductor", "Fuse", "NetTie")
    ):
        return "joint"
    return "open"


@dataclass
class Meeting:
    ref: str
    nets: frozenset
    box: tuple[float, float, float, float]
    how: str  # joint, switch
    missing: str = ""  # why the part is not on the built board

    @property
    def middle(self) -> Point:
        x1, y1, x2, y2 = self.box
        return (round((x1 + x2) / 2, 2), round((y1 + y2) / 2, 2))


def meetings(board: Board, grounds: set[str]) -> list[Meeting]:
    """Each part that stands between 2 grounds or more and can conduct from one to the other."""
    out = []
    for part in board.parts:
        nets = sorted({p.net for p in part.pads if p.net and not p.net.startswith("unconnected-")})
        held = [n for n in nets if n in grounds]
        if len(held) < 2:
            continue
        how = kind(part)
        if how == "open" or (len(held) < len(nets) and how != "switch"):
            continue
        missing = ""
        if "dnp" in part.attributes:
            missing = "is marked DNP"
        elif "exclude_from_bom" in part.attributes and not part.tie:
            missing = "is left out of the BOM"
        points = [q for p in part.pads for s in p.shapes for q in s]
        xs, ys = [q[0] for q in points], [q[1] for q in points]
        box = (min(xs), min(ys), max(xs), max(ys))
        out += [Meeting(part.ref, frozenset((held[0], n)), box, how, missing) for n in held[1:]]
    return out


ZERO_VALUE = re.compile(r"^0+(\.0+)?\s*(R|Ω|ohms?)?$|^0R0*$", re.IGNORECASE)
SMALL_VALUE = re.compile(r"^0|^\d+(\.\d+)?\s*m(R|Ω|ohm)?\d*\b")  # 0R, 0.01, 10m: a tie or a shunt, no pull


def tied(board: Board, grounds: set[str]) -> set[str]:
    """The grounds, with each poured net a tie or a 0 ohm part joins to one, whatever its name says."""
    poured = {p.net for p in board.pours} - {""}
    out = set(grounds)
    pairs = []
    for part in board.parts:
        nets = {p.net for p in part.pads if p.net and not p.net.startswith("unconnected-")}
        if len(nets) > 1 and (part.tie or (kind(part) == "joint" and ZERO_VALUE.match(part.value))):
            pairs.append(nets)
    while more := [n for nets in pairs if nets & out for n in nets & poured if n not in out]:
        out |= set(more)
    return out


def switched(board: Board, grounds: set[str]) -> set[str]:
    """The nets a transistor, a switch, a tie or a shunt stands between and a ground, one after another: a
    battery protector's VSS stands on the cell's own minus, which its 2 transistors part from ground."""
    sets = []
    for part in board.parts:
        how = kind(part)
        if how == "switch" or (how == "joint" and (part.tie or SMALL_VALUE.match(part.value))):
            sets.append({p.net for p in part.pads if p.net})
    reached = set(grounds)
    while more := [s for s in sets if s & reached and not s <= reached]:
        for nets in more:
            reached |= nets
    return reached


def _nets(names) -> str:
    return " and ".join(leaf(n) for n in sorted(names))


def joint_findings(board: Board, grounds: set[str], said: dict, cite) -> list[Finding]:
    out: list[Finding] = []
    met = meetings(board, grounds)
    real = [m for m in met if not m.missing]
    apart = {row["nets"]: row["why"] for row in said["apart"]}
    whole = Union()
    for m in real:
        whole.join(*m.nets)
    for pair, _ in sorted(apart.items(), key=lambda kv: sorted(kv[0])):
        a, b = sorted(pair)
        for net in (a, b):
            if net not in grounds:
                raise Refusal(f"{STATED}: apart: {leaf(net)} is no ground of the board")
        if whole.find(a) == whole.find(b):
            by = ", ".join(sorted({m.ref for m in real if whole.find(next(iter(m.nets))) == whole.find(a)}))
            text = (
                f"grounds {_nets(pair)}: {STATED} says they are kept apart, and {by} joins them; take 1 out"
            )
            out.append(Finding("fail", text, cite("joined")))
    # Every ground reaches every other through a part, or the project says that the 2 sides are apart.
    sides: dict = defaultdict(set)
    for net in grounds:
        sides[whole.find(net)].add(net)
    linked = Union()
    for net in grounds:
        linked.join(whole.find(net), whole.find(net))
    for a, b in (sorted(p) for p in apart):
        linked.join(whole.find(a), whole.find(b))
    groups: dict = defaultdict(set)
    for net in grounds:
        groups[linked.find(whole.find(net))].add(net)
    ordered = sorted(groups.values(), key=lambda g: (-sum(p.net in g for p in board.pads), sorted(g)))
    for group in ordered[1:]:
        away = sorted(group)
        first = sorted(ordered[0])
        pads = sorted(p.name for p in board.pads if p.net in group)
        idle = [m for m in met if m.missing and m.nets & group]
        why = "; ".join(sorted({f"{m.ref} stands between them and {m.missing}" for m in idle}))
        text = (
            f"grounds {_nets(first[:1])} and {_nets(away)}: no part joins them"
            + (f" ({why})" if why else "")
            + f"; {_nets(away)} holds {', '.join(pads[:4])}"
            + (f" and {len(pads) - 4} more" if len(pads) > 4 else "")
            + "; join them with 1 net tie or 1 fitted 0 ohm part, make them 1 net, or state them under "
            f"`apart` in {STATED} with why"
        )
        out.append(Finding("fail", text, cite("joined")))
    out += _loops(real, said, cite)
    return out


def _loops(real: list[Meeting], said: dict, cite) -> list[Finding]:
    """2 grounds that meet at more places than 1 make a loop, unless the project names every one."""
    joints = [m for m in real if m.how == "joint"]
    for row in said["joints"]:
        have = {m.ref for m in joints if m.nets == row["nets"]}
        if have != row["at"]:
            extra = ", ".join(sorted(have - row["at"])) or "nothing else"
            lost = ", ".join(sorted(row["at"] - have)) or "none of them missing"
            text = (
                f"grounds {_nets(row['nets'])}: {STATED} says they meet at {', '.join(sorted(row['at']))}; "
                f"on the board they meet also at {extra}, and not at: {lost}; mend the board or the statement"
            )
            return [Finding("fail", text, cite("loop"))]
    named = {(ref, row["nets"]) for row in said["joints"] for ref in row["at"]}
    tree, looped = Union(), set()
    for m in joints:
        if not tree.join(*m.nets):
            looped.add(tree.find(next(iter(m.nets))))
    out = []
    for root in sorted({tree.find(r) for r in looped}, key=str):
        members = [m for m in joints if tree.find(next(iter(m.nets))) == root]
        if all((m.ref, m.nets) in named for m in members):
            continue
        nets = {n for m in members for n in m.nets}
        places = ", ".join(
            f"{m.ref} ({_nets(m.nets)}) at {_p(m.middle)}" for m in sorted(members, key=lambda m: m.ref)
        )
        text = (
            f"grounds {_nets(nets)}: they meet at {len(members)} parts, {places}: a ground loop, limit 1 way "
            f"between 2 grounds; take out all but 1, or name every one under `joints` in {STATED} with why"
        )
        out.append(Finding("fail", text, cite("loop")))
    return out


# ---------------------------------------------------------------- the copper of 1 ground


def _distance(p: Point, a: Point, b: Point) -> float:
    return creepage._seg_point(p, a, b)[0]


class Copper:
    """1 ground's copper: its pieces of pour, pads, vias and tracks, and which touches which."""

    def __init__(self, board: Board, net: str):
        self.net, self.left = net, board.left
        self.pours = [p for p in board.pours if p.net == net and len(p.points) > 2]
        self.pads = [p for p in board.pads if p.net == net]
        self.vias = [v for v in board.vias if v.net == net]
        self.tracks = [t for t in board.tracks if t.net == net]
        self.bits = [_drawn(PITCH, self.left, [p.points]) for p in self.pours]
        self.near: dict[tuple, set[tuple]] = defaultdict(set)
        self._touch()

    def _touch(self) -> None:
        by_layer = defaultdict(list)
        for i, pour in enumerate(self.pours):
            by_layer[pour.layer].append(i)

        def pour_of(node: tuple, layers: list[str], shapes: list[list[Point]]) -> None:
            drawn = _drawn(PITCH, self.left, shapes)
            for layer in layers:
                for i in by_layer.get(layer, []):
                    if drawn.meets(self.bits[i]):
                        self._link(node, ("pour", i))

        for i, pad in enumerate(self.pads):
            pour_of(("pad", i), pad.layers, pad.shapes)
        for i, via in enumerate(self.vias):
            pour_of(("via", i), via.layers, [creepage.circle(via.at, via.size / 2)])
        for i, track in enumerate(self.tracks):
            pour_of(("track", i), [track.layer], _shapes(track))
        # Pads, vias and tracks among themselves, by the squares of 2 mm each lies in.
        squares: dict[tuple, set[tuple]] = defaultdict(set)
        for node, box in self._boxes():
            for x in range(math.floor(box[0] / 2), math.floor(box[2] / 2) + 1):
                for y in range(math.floor(box[1] / 2), math.floor(box[3] / 2) + 1):
                    squares[(x, y)].add(node)
        tried = set()
        for held in squares.values():
            items = sorted(held)
            for n, a in enumerate(items):
                for b in items[n + 1 :]:
                    if (a, b) not in tried:
                        tried.add((a, b))
                        if self._meets(a, b):
                            self._link(a, b)

    def _boxes(self):
        for i, pad in enumerate(self.pads):
            points = [q for s in pad.shapes for q in s]
            yield ("pad", i), creepage._union([(*p, *p) for p in points])
        for i, v in enumerate(self.vias):
            r = v.size / 2
            yield ("via", i), (v.at[0] - r, v.at[1] - r, v.at[0] + r, v.at[1] + r)
        for i, t in enumerate(self.tracks):
            xs, ys, r = [p[0] for p in t.points], [p[1] for p in t.points], t.width / 2
            yield ("track", i), (min(xs) - r, min(ys) - r, max(xs) + r, max(ys) + r)

    def _link(self, a: tuple, b: tuple) -> None:
        self.near[a].add(b)
        self.near[b].add(a)

    def layers(self, node: tuple) -> set[str]:
        what, i = node
        if what == "track":
            return {self.tracks[i].layer}
        return set((self.pads if what == "pad" else self.vias)[i].layers)

    def outline(self, node: tuple) -> list[list[Point]]:
        what, i = node
        if what == "pad":
            return self.pads[i].shapes
        if what == "via":
            return [creepage.circle(self.vias[i].at, self.vias[i].size / 2)]
        return _shapes(self.tracks[i])

    def _meets(self, a: tuple, b: tuple) -> bool:
        if not self.layers(a) & self.layers(b):
            return False
        return any(creepage.gap([p], [q])[0] <= 1e-3 for p in self.outline(a) for q in self.outline(b))

    def meet_in(self, a: tuple, b: tuple, pads: set[tuple]) -> bool:
        """Every place a and b, each a track or a via, meet at lies in 1 of the pads: they meet through it."""
        ways = []
        for node in (a, b):
            if node[0] == "via":
                via = self.vias[node[1]]
                ways.append(([via.at], via.size / 2, [(via.at, via.at)]))
            else:
                t = self.tracks[node[1]]
                ways.append((t.points, t.width / 2, list(zip(t.points, t.points[1:], strict=False))))
        places = [
            xy
            for (points, _, _), (_, reach, lines) in (ways, ways[::-1])
            for xy in points
            if min(_distance(xy, *line) for line in lines) <= reach
        ]
        shapes = [s for n in pads for s in self.pads[n[1]].shapes]
        return bool(places) and all(any(creepage._inside(xy, s) for s in shapes) for xy in places)

    def label(self, node: tuple) -> str:
        if node[0] == "pad":
            return self.pads[node[1]].name
        return f"the via at {_p(self.vias[node[1]].at)}"


def pour_findings(copper: Copper, active: set[str], cite) -> list[Finding]:
    """Orphan pieces; pads of the parts in `active` that reach the pour only through another of them;
    pieces 2 such parts share that hang on 1 via."""
    out: list[Finding] = []
    net = leaf(copper.net)
    for i, pour in enumerate(copper.pours):
        if not copper.near[("pour", i)] and copper.bits[i].rows:
            area = copper.bits[i].count() * PITCH * PITCH
            text = (
                f"ground {net} on {pour.layer}: a piece of the pour at {_p(copper.bits[i].middle())}, "
                f"{area:.2f} mm2, touches no pad, via or track of {net}: an orphan island; "
                f"put a via of {net} in it, or let KiCad take islands out of the pour "
                "(the zone's `remove islands: always`)"
            )
            out.append(Finding("fail", text, cite("orphan")))
    for i, pad in enumerate(copper.pads):
        blocked = _through(copper, ("pad", i), active) if pad.ref in active else None
        if blocked is not None:
            text = (
                f"ground {net}: {pad.name} on {pad.layers[0]} reaches the {net} pour only through "
                f"{copper.label(blocked)}, the pad of another part with a power pin; limit: a way of its "
                f"own for a part with a power pin and for a connector; put a via of {net} at "
                f"{pad.ref}.{pad.number}"
            )
            out.append(Finding("fail", text, cite("own_path")))
    if len(copper.pours) > 1:
        out += [
            _thread(copper, i, *found, cite)
            for i in range(len(copper.pours))
            if (found := _exit(copper, i)) and len(active & set(found[1])) > 1
        ]
    return out


def _through(copper: Copper, start: tuple, active: set[str]) -> tuple | None:
    """The pad of another part of `active` a pad's way to the pour goes through, or None when it has a way
    of its own. The document speaks of active components in a chain: a capacitor's or a resistor's pad on
    the way is copper like a track. A pad that itself stands in the pour is the pour. No way at all is
    KiCad's open connection."""
    ref = copper.pads[start[1]].ref

    def foreign(node: tuple) -> set[tuple]:
        """The other parts' pads that a piece of copper touches and that do not stand in the pour."""
        return {n for n in copper.near[node] if n[0] == "pad" and other(n)}

    def other(node: tuple) -> bool:
        """A pad of another active part that does not itself stand in the pour."""
        its = copper.pads[node[1]].ref
        return its != ref and its in active and not _in_pour(copper, node)

    seen, queue, others = {start}, [start], []
    while queue:
        node = queue.pop(0)
        for nxt in sorted(copper.near[node]):
            if nxt[0] == "pour":
                return None
            if nxt in seen:
                continue
            if nxt[0] == "pad" and other(nxt):
                seen.add(nxt)
                others.append(nxt)
                continue
            if "pad" not in (node[0], nxt[0]) and copper.meet_in(node, nxt, foreign(node) & foreign(nxt)):
                continue  # 2 tracks that meet on another part's pad meet through it
            seen.add(nxt)
            queue.append(nxt)
    if not others:
        return None
    # Past the other parts, is there a pour at all?
    queue, seen = list(others), set(others)
    while queue:
        node = queue.pop()
        for nxt in copper.near[node]:
            if nxt[0] == "pour":
                return others[0]
            if nxt not in seen:
                seen.add(nxt)
                queue.append(nxt)
    return None


def _in_pour(copper: Copper, node: tuple) -> bool:
    return any(n[0] == "pour" for n in copper.near[node])


def _exit(copper: Copper, start: int) -> tuple[tuple, list[str]] | None:
    """The 1 via a piece of pour hangs on, with the parts that share it; None when it has another way out,
    or holds pads of fewer than 2 parts."""
    seen, queue, exits, refs = {("pour", start)}, [("pour", start)], set(), set()
    while queue:
        node = queue.pop()
        for nxt in copper.near[node]:
            if nxt in seen:
                continue
            seen.add(nxt)
            if nxt[0] == "pour":
                return None
            if nxt[0] == "pad":
                refs.add(copper.pads[nxt[1]].ref)
            through = nxt[0] == "via" or (nxt[0] == "pad" and len(copper.layers(nxt)) > 1)
            if through and (copper.near[nxt] - {node}):
                exits.add(nxt)
            else:
                queue.append(nxt)
    if len(exits) != 1 or len(refs) < 2:
        return None
    only = exits.pop()
    return (only, sorted(refs)) if only[0] == "via" else None


def _thread(copper: Copper, i: int, via: tuple, refs: list[str], cite) -> Finding:
    net, layer = leaf(copper.net), copper.pours[i].layer
    text = (
        f"ground {net} on {layer}: the piece of the pour at {_p(copper.bits[i].middle())} carries the return "
        f"of {', '.join(refs)} and hangs on the rest of {net} by {copper.label(via)} alone; limit: 2 ways; "
        f"put another via of {net} in it, beside each part's ground pad"
    )
    return Finding("fail", text, cite("own_path"))


# ---------------------------------------------------------------- necks


def class_width(folder: Path, name: str, net: str) -> tuple[float, str] | None:
    """The least track width the project's own net class gives a net, and the class."""
    path = folder / f"{name}.kicad_pro"
    try:
        settings = json.loads(path.read_text(encoding="utf-8"))["net_settings"]
        classes = {c["name"]: c for c in settings["classes"]}
    except (OSError, ValueError, KeyError, TypeError):
        return None
    mine = list((settings.get("netclass_assignments") or {}).get(net) or [])
    mine += [
        p["netclass"]
        for p in settings.get("netclass_patterns") or []
        if fnmatch.fnmatchcase(net, p["pattern"]) or fnmatch.fnmatchcase(leaf(net), p["pattern"])
    ]
    held = sorted((classes[c] for c in mine if c in classes), key=lambda c: c.get("priority", 0))
    held += [classes[c] for c in ("Default",) if c in classes]
    for one in held:
        if one.get("track_width"):
            return float(one["track_width"]), str(one["name"])
    return None


def neck_findings(
    copper: Copper, layers: int, held: tuple[float, str] | None, pack: dict, cite
) -> list[Finding]:
    """The pieces of the plane that hang on a neck: one narrower than the project's own net class track; and
    on a board of 2 copper layers, one longer than the maker's note lets a ground trace be for its width."""
    out, told = [], set()
    least = min((p.least for p in copper.pours), default=math.inf)
    head = (
        "ground {net} on {layer}: the piece of the plane at {at} with the return of {refs} hangs on the rest "
        "by a neck {wide:.2f} mm wide{long} at {neck}; limit {limit}; "
    )
    mend = "move the track or the vias that cut the plane there, or join the piece with vias"

    def tell(neck: Neck, rule: str, long: str, limit: str) -> None:
        told.add(neck.refs)
        text = head.format(
            net=leaf(copper.net),
            layer=neck.layer,
            at=_p(neck.piece),
            refs=", ".join(neck.refs),
            wide=neck.wide,
            long=long,
            neck=_p(neck.at),
            limit=limit,
        )
        out.append(Finding("fail", text + mend, cite(rule)))

    rule = pack["rules"]["neck_ratio"]
    widths = {w: "neck_ratio" for w in rule["looked_at_mm"]} if layers == rule["copper_layers"] else {}
    if held:
        widths[held[0]] = "neck"
    seen: dict[float, list[Neck]] = {}
    for width in sorted(widths, reverse=True):
        # A pour is nowhere thinner than its zone's least thickness; one whole at 1 width is whole at less.
        found = necks(copper, width) if least < width - 1e-9 else None
        if found is None:
            break
        seen[width] = found
    if held and held[0] in seen:
        for neck in seen[held[0]]:
            limit = f"{held[0]:g} mm, the track of the project's own net class {held[1]}"
            tell(neck, "neck", "", limit)
    for width in sorted(set(seen) & set(rule["looked_at_mm"])) if layers == rule["copper_layers"] else ():
        for neck in seen[width]:
            if neck.refs not in told and neck.long > rule["most"] * neck.wide + 2 * width / CELLS:
                limit = f"{rule['most']:g} to 1 on a board of {layers} copper layers"
                tell(neck, "neck_ratio", f" and {neck.long:.2f} mm long", limit)
    return out


@dataclass
class Neck:
    layer: str
    piece: Point
    refs: tuple[str, ...]
    at: Point
    wide: float
    long: float


def necks(copper: Copper, width: float) -> list[Neck] | None:
    """Each piece of the plane, with ground pads of 2 parts or more, that every way out of is narrower than
    `width`. All copper of the net counts, on every layer, joined by its vias.
    None where no copper that wide is parted."""
    pitch, k = width / CELLS, (CELLS - 1) // 2
    layers = sorted({p.layer for p in copper.pours})
    metal: dict[str, Bits] = {}
    cores: list[tuple[str, Bits]] = []
    for layer in layers:
        shapes = [p.points for p in copper.pours if p.layer == layer]
        poured = _drawn(pitch, copper.left, shapes).shrunk(k)
        nodes = [
            n
            for what, items in (("pad", copper.pads), ("via", copper.vias), ("track", copper.tracks))
            for n in ((what, i) for i in range(len(items)))
            if layer in copper.layers(n)
        ]
        metal[layer] = _drawn(pitch, copper.left, shapes + [s for n in nodes for s in copper.outline(n)])
        cores += [(layer, core) for core in metal[layer].shrunk(k).pieces() if core.meets(poured)]
    joined = Union()
    for i in range(len(cores)):
        joined.find(i)
    grown = []
    for layer, core in cores:
        for _ in range(k + 2):
            core = core.grown(metal[layer])
        grown.append((layer, core))
    drilled = [(v.at, v.layers, v.size / 2) for v in copper.vias]
    drilled += [(p.at, p.layers, 0.0) for p in copper.pads if p.drilled]
    for at, on, r in drilled:
        spot = _drawn(pitch, copper.left, [creepage.circle(at, max(r, pitch * 2))])
        held = [i for i, (layer, core) in enumerate(grown) if layer in on and spot.meets(core)]
        for i in held[1:]:
            joined.join(held[0], i)
    groups: dict = defaultdict(list)
    for i in range(len(cores)):
        groups[joined.find(i)].append(i)
    if len(groups) < 2:
        return None
    owners: dict = defaultdict(set)
    for n, pad in enumerate(copper.pads):
        for node in _reached(copper, ("pad", n)):
            for i in _stands_in(copper, node, grown, metal):
                owners[joined.find(i)].add(pad.ref)
    area = {g: sum(cores[i][1].count() for i in members) for g, members in groups.items()}
    main = max(groups, key=lambda g: (len(owners[g]), area[g]))
    out = []
    for g in sorted(groups):
        if g == main or len(owners[g]) < 2:
            continue
        i = max(groups[g], key=lambda n: cores[n][1].count())
        found = _neck(copper, metal, grown, groups, g)
        if found is None:
            continue  # it hangs on a via or is cut off: _exit() and KiCad's open connections hold those
        layer, at, wide, long = found
        out.append(Neck(layer, cores[i][1].middle(), tuple(sorted(owners[g])), at, wide, long))
    return out


def _reached(copper: Copper, start: tuple) -> set[tuple]:
    """A pad and the vias its own tracks take it to, short of the pour."""
    seen, queue = {start}, [start]
    while queue:
        node = queue.pop()
        if node[0] == "via":
            continue
        for nxt in copper.near[node]:
            if nxt[0] in ("track", "via") and nxt not in seen:
                seen.add(nxt)
                queue.append(nxt)
    return {n for n in seen if n[0] != "track"}


def _stands_in(
    copper: Copper, node: tuple, grown: list[tuple[str, Bits]], metal: dict[str, Bits]
) -> list[int]:
    """The wide pieces a pad or via stands in, or meets at the end of the spokes of its relief."""
    layers = [layer for layer in copper.layers(node) if layer in metal]
    if not layers or not _in_pour(copper, node):
        return []
    pitch = grown[0][1].pitch if grown else PITCH
    spot = _drawn(pitch, copper.left, copper.outline(node))
    for _ in range(CELLS * 3):
        held = [i for i, (layer, core) in enumerate(grown) if layer in layers and spot.meets(core)]
        if held:
            return held
        rows = dict(spot.rows)
        for layer in layers:
            for row, bits in spot.grown(metal[layer]).rows.items():
                rows[row] = rows.get(row, 0) | bits
        if rows == spot.rows:
            return []
        spot = Bits(pitch, copper.left, rows)
    return []


def _neck(copper: Copper, metal, grown, groups, g) -> tuple[str, Point, float, float] | None:
    """Where the copper of a group first meets the rest's, on the layer where that is nearest, how wide the
    copper is there, and how far the 2 are apart in a straight line."""
    best = None
    for i in groups[g]:
        layer, core = grown[i]
        rest = [
            grown[j][1] for h, members in groups.items() if h != g for j in members if grown[j][0] == layer
        ]
        front, steps = core, 0
        while rest and steps < 2000:
            hit = next((r for r in rest if front.meets(r)), None)
            if hit is not None:
                rows = {
                    row: both for row, bits in front.rows.items() if (both := bits & hit.rows.get(row, 0))
                }
                if best is None or steps < best[0]:
                    best = (steps, layer, Bits(core.pitch, core.left, rows).middle(), core, hit)
                break
            wider = front.grown(metal[layer])
            if wider.rows == front.rows:
                break
            front, steps = wider, steps + 1
    if best is None:
        return None
    _, layer, at, core, hit = best
    long = core.away(at)
    for k in range((CELLS - 1) // 2 - 1, -1, -1):
        for piece in metal[layer].shrunk(k).pieces():
            if piece.meets(core) and piece.meets(hit):
                return layer, at, (2 * k + 1) * core.pitch, long
    return layer, at, core.pitch, long


# ---------------------------------------------------------------- tracks across a split


def crossing_findings(
    board: Board, coppers: dict[str, Copper], met: list[Meeting], said, cite
) -> list[Finding]:
    """A track that runs from over 1 ground's pour to over another's, anywhere but at the part that joins
    the 2: its return current has no way beside it."""
    under: dict[str, list[tuple[str, Bits]]] = defaultdict(list)
    for net, copper in coppers.items():
        for pour, bits in zip(copper.pours, copper.bits, strict=True):
            under[pour.layer].append((net, bits))
    if not any(len({n for n, _ in held}) > 1 for held in under.values()):
        return []

    def refs(layer: str) -> list[str]:
        """The nearest layer with a ground pour above, and below."""
        at = board.copper.index(layer)
        sides = (range(at - 1, -1, -1), range(at + 1, len(board.copper)))
        return [
            found
            for side in sides
            if (found := next((board.copper[i] for i in side if under[board.copper[i]]), None))
        ]

    out, crossed = [], set()
    for net in sorted(board.nets - set(coppers)):
        for track in (t for t in board.tracks if t.net == net and t.layer in board.copper):
            views = []
            for ref in refs(track.layer):
                seen: list[tuple[str, Point]] = []
                for xy in _samples(_chain(board, track)):
                    here = next((n for n, bits in under[ref] if bits.holds(xy)), None)
                    if here is not None:
                        seen.append((here, xy))
                views.append((ref, seen))
            if not views or any(seen and len({n for n, _ in seen}) == 1 for _, seen in views):
                continue
            for ref, seen in views:
                for (a, p), (b, q) in zip(seen, seen[1:], strict=False):
                    at = ((p[0] + q[0]) / 2, (p[1] + q[1]) / 2)
                    if a == b or _bridged(at, frozenset((a, b)), met):
                        continue
                    key = (net, ref, round(at[0], 1), round(at[1], 1))
                    if key in crossed:
                        continue
                    crossed.add(key)
                    if net in said["crosses"]:
                        continue
                    text = (
                        f"split {_nets((a, b))} on {ref}: {leaf(net)} on {track.layer} crosses it at "
                        f"{_p((round(at[0], 2), round(at[1], 2)))}, away from every part that joins them; "
                        "limit: every track crosses at the joint; route it past the joint, pour 1 "
                        f"ground under it, or state it under `crosses` in {STATED} with why"
                    )
                    out.append(Finding("fail", text, cite("crossing")))
    for net in sorted(set(said["crosses"]) - {k[0] for k in crossed}):
        text = f"split: {STATED} says {leaf(net)} crosses a split, and no track of it does; take the line out"
        out.append(Finding("fail", text, cite("crossing")))
    return out


def _chain(board: Board, track: Track) -> list[Point]:
    """The track, with the tracks that go on from its ends in the gap: 2 tracks may meet between the pours."""
    points = list(track.points)
    if board.ends is None:
        board.ends = defaultdict(list)
        for t in board.tracks:
            for end, other in ((t.points[0], t.points), (t.points[-1], t.points[::-1])):
                board.ends[(t.net, t.layer, round(end[0], 3), round(end[1], 3))].append((t, other))
    for t, onward in board.ends[(track.net, track.layer, round(points[-1][0], 3), round(points[-1][1], 3))]:
        if t is not track:
            return points + onward[1:]
    return points


def _samples(points: list[Point]):
    for a, b in zip(points, points[1:], strict=False):
        n = max(1, math.ceil(math.dist(a, b) / STEP))
        for i in range(n + 1):
            yield (a[0] + (b[0] - a[0]) * i / n, a[1] + (b[1] - a[1]) * i / n)


def _bridged(at: Point, nets: frozenset, met: list[Meeting]) -> bool:
    """The place lies in the box round the pads of a fitted part that joins the 2 grounds."""
    return any(
        m.nets == nets
        and not m.missing
        and m.how == "joint"
        and m.box[0] <= at[0] <= m.box[2]
        and m.box[1] <= at[1] <= m.box[3]
        for m in met
    )


# ---------------------------------------------------------------- the run


def judge(board: Board, folder: Path, name: str, pack: dict | None = None) -> list[Finding]:
    pack = pack or ratings._json(PACK)
    words = pack["ground_words"]["value"]

    def cite(rule: str) -> str:
        found = pack["rules"][rule]
        return f"{pack['documents'][found['document']]['number']}: {found['where']}"

    said = stated(folder, board)
    out: list[Finding] = []
    grounds = tied(board, {n for n in board.nets if is_ground(n, words)})
    for net in sorted(set(said["not_ground"]) & grounds):
        text = (
            f"ground {leaf(net)}: {STATED} says it is no ground, and its name says it is one; rename the "
            "net or take the line out"
        )
        out.append(Finding("fail", text, cite("joined")))
    pins = pin_facts(folder)
    by_pin: dict[str, list[str]] = defaultdict(list)
    behind = switched(board, grounds)
    for pad in board.pads:
        pin = pins.get((pad.ref, pad.number), ("", ""))[0]
        if (
            pad.net
            and pad.net not in grounds
            and is_ground(pin, words)
            and not pad.net.startswith("unconnected-")
        ):
            by_pin[pad.net].append(f"{pad.ref}.{pad.number} ({pin})")
    for net, held in sorted(by_pin.items()):
        if net in said["not_ground"] or net in behind:
            continue
        text = (
            f"ground {leaf(net)}: ground pins {', '.join(held[:4])} stand on it, and its name is no "
            f"ground's; name it as one (a word of {', '.join(words)}), or state it under `not_ground` in "
            f"{STATED} with why"
        )
        out.append(Finding("not judged", text))
    for net, layer in sorted(set(board.unfilled)):
        if net in grounds:
            text = (
                f"ground {leaf(net)} on {layer}: the pour is not filled; fill it (`workcenter design`), and "
                "run again"
            )
            out.append(Finding("not judged", text))
    if not grounds:
        return out
    out += joint_findings(board, grounds, said, cite)
    active = own_ground(board, pins)
    coppers = {net: Copper(board, net) for net in sorted(grounds)}
    for net, copper in coppers.items():
        out += pour_findings(copper, active, cite)
        out += neck_findings(copper, len(board.copper), class_width(folder, name, net), pack, cite)
    out += crossing_findings(board, coppers, meetings(board, grounds), said, cite)
    return out


def said(f: Finding) -> str:
    """A finding as the gate prints it: the check's id, then `not judged:` where it is that."""
    head = f"{CHECK}:" if f.status == "fail" else f"{CHECK}: {f.status}:"
    return f"{head} {f.text}" + (f" [{f.source}]" if f.source else "")


def gate(project, out, strict: bool, cli) -> dict:
    """The DRC gate's part: red on a failure, and with --strict on what was not judged."""
    try:
        text = project.pcb.read_text(encoding="utf-8")
        boardrules.check_board(text, project.pcb.name)
        found = judge(read_board(text), project.dir, project.pcb.stem)
    except (ValueError, OSError) as exc:
        return {
            "red": True,
            "summary": f"{CHECK}: not run",
            "failures": [f"{CHECK}: not run: {exc}"],
            "warnings": [],
        }
    fails = [said(f) for f in found if f.status == "fail"]
    unjudged = [said(f) for f in found if f.status != "fail"]
    return {
        "red": bool(fails) or (strict and bool(unjudged)),
        "summary": f"{CHECK}: {len(fails)} fail, {len(unjudged)} not judged" if found else "",
        "failures": fails + (unjudged if strict else []),
        "warnings": [] if strict else unjudged,
    }


def main(argv: list[str]) -> int:
    """`groundstructure.py <board.kicad_pcb>...`: the findings alone, with no engine."""
    red = 0
    for arg in argv:
        path = Path(arg)
        found = judge(read_board(path.read_text(encoding="utf-8")), path.parent, path.stem)
        print(f"{path}: {len(found)}")
        for f in found:
            print(f"  - {f.line}")
        red |= any(f.status == "fail" for f in found)
    return int(red)


if __name__ == "__main__":
    import sys

    raise SystemExit(main(sys.argv[1:]))
