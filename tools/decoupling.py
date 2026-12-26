#!/usr/bin/env python3
"""decoupling — every supply pin has its capacitor, close to the pin.

Every IC needs, at each supply pin, a capacitor from the pin's rail to the part's ground: the current of
a switching edge comes from it and not down the rail. Nobody declares that, so this module reads it: the
supply pins and the grounds from the netlist's pin types and names, the capacitors from the schematic,
and how far each stands from its pin from the board's pads and tracks. The DRC gate runs it on every
board that holds a schematic. It fails, each on 1 line that names the pin, the rail, the capacitor, the
distance, the limit with its document and the step:

    missing    no fitted capacitor joins the pin's rail to its part's ground
    value      what stands there is under the least value
    far        the pin's nearest capacitor stands too far away, or reaches the pin by a long way round
    shared     2 parts have 1 capacitor between them, or a ball grid array too few
    return     the capacitor's own way to the ground is long

A capacitor 2 parts reach is the one of the part it stands nearest to along the copper, as long as no
part is left without one for it. A stick or a potentiometer of a project's own library (`is_control`) is
not judged: its pin named VCC is a sensor's supply or the end of a resistor's track.

A project states what a part's own datasheet says otherwise in `pins.json` under "decoupling"
(`read_stated`, tools/pinsfile.py). A part whose own datasheet, by the pack, asks for no capacitor is `not
judged` with its sentence: a general note does not fail it. `Nearest` is nearest along the copper. Each
limit stands in `rules/decoupling.json` with its document. Standard library only.
"""

from __future__ import annotations

import fnmatch
import heapq
import json
import math
import re
from dataclasses import dataclass, field
from pathlib import Path

import boardrules
import kicadgen
import layoutrules
import legend
import pinsfile
import ratings
from kicadgen import atoms, child, children
from ratings import Refusal

PACK = Path(__file__).resolve().parents[1] / "rules" / "decoupling.json"
ID = "decoupling"
STATED = pinsfile.label(ID)  # the place of what the project states, as a line names it

# A ground pin by its name on the symbol: GND, AGND, GNDA, VSS, DVSS, VSSA, EP. A net that holds one is a
# ground. V- and VEE are no ground: a negative rail wants its own capacitor.
GROUND_RE = re.compile(r"(?:[A-Z]{0,3}GND[A-Z0-9]*|[AD]?VSS[A-Z0-9]*|EP|EPAD|0V)")
# A supply pin by its name, for a symbol that calls it passive: VCC, VDD, AVDD, VDDIO, VCCA, V+.
SUPPLY_RE = re.compile(r"[A-Z]{0,3}(?:VDD|VCC)[A-Z0-9]*|V\+")
# An input rail by its name (VIN, VBAT, 3V3, +5V), on a pin the symbol calls passive: typed Input, VIN is a
# signal to measure. A connector's pin named so is the rail's way in or out (`CONNECTOR_RE`).
INPUT_RAIL_RE = re.compile(r"[AP]?VIN\d*|VBAT[A-Z0-9]*|\+?\d+V\d*")
CONNECTOR_RE = re.compile(r"(?:J|P|CN|X)\d+")
# What a project's own library calls a socket for a card, a module or a cable.
SOCKET_RE = re.compile(r"SLOT|SOCKET|CONN|HEADER|RECEPTACLE|JACK|PLUG|DIMM|PCIE|M\.?2", re.IGNORECASE)
# What a project's own library calls a control a hand moves: a stick or a potentiometer, whose pin named
# VCC is a Hall sensor's supply or the end of a resistor's track.
CONTROL_RE = re.compile(r"STICK|(?<![A-Z])POT(?![A-Z])|POTENTIOMETER|TRIMMER|FADER", re.IGNORECASE)
CHIP_RE = re.compile(r"(?:U|IC)\d+")
# A power switch's source: its own reference, which the symbol calls a power input.
SOURCE_NAMES = ("S", "SOURCE")
BALL_RE = re.compile(r"[A-Z]{1,2}\d{1,2}")
BALLS = 16  # the pads named by a letter and a number a part has at the least to be read as a ball grid
CAPACITOR_RE = re.compile(r"(?:C|CP|CP1|C_[A-Za-z0-9_]+)")  # the symbols of KiCad's Device library
PLAIN = ("passive", "unspecified")  # the types that say nothing of what a pin is for
NEAR = 1e-3
WINDOW_MM = 25.0  # the copper round a capacitor its way to the ground is looked for in first
RULES = ("missing", "value", "far", "shared", "return")

Point = tuple[float, float]


@dataclass
class Limit:
    value: float
    cite: str  # the document and the place in it


@dataclass
class Finding:
    status: str  # fail, or not judged
    rule: str
    pin: str
    text: str

    @property
    def line(self) -> str:
        mark = "" if self.status == "fail" else "not judged: "
        return f"{ID}: {mark}{self.rule}: {self.text}"


@dataclass
class Shape:
    """A pad as it lies on the board."""

    at: Point
    corners: list[Point]
    layers: list[str]
    least: float  # its lesser half side

    @property
    def side(self) -> str:
        return "B.Cu" if self.layers == ["B.Cu"] else "F.Cu"


@dataclass
class Rail:
    """The supply pins 1 part has on 1 net."""

    ref: str
    net: str
    pins: list[ratings.Node]
    grounds: set[str]  # the nets its capacitor may go to
    near: list[tuple[float, str, str]] = field(default_factory=list)  # mm, capacitor, pin: within reach

    @property
    def name(self) -> str:
        return pin_name(self.pins[0]) + (f" and {len(self.pins) - 1} more" if len(self.pins) > 1 else "")


# ---------------------------------------------------------------- the files


def _keys(where: str, raw: object, asked: tuple[str, ...]) -> dict:
    if not isinstance(raw, dict) or set(raw) != set(asked):
        raise Refusal(f"{where}: the keys {', '.join(asked)} are asked, all of them and no other")
    return raw


def read_pack(path: Path = PACK) -> dict[str, Limit]:
    data = json.loads(path.read_text(encoding="utf-8"))
    out = {}
    for name, entry in data.items():
        if isinstance(entry, dict):
            value = ratings._number(f"{path.name}: {name}", entry["value"], above=0)
            out[name] = Limit(value, f"{entry['source']['document'].split(',')[0]}, {entry['where']}")
    return out


def read_needless(path: Path = PACK) -> list[tuple[list[str], str]]:
    """The parts whose own datasheet asks for no capacitor: (the names, what a line says of them)."""
    out = []
    for i, raw in enumerate(json.loads(path.read_text(encoding="utf-8")).get("no_capacitor", []), start=1):
        entry = _keys(f"{path.name}: no_capacitor {i}", raw, ("parts", "says", "where", "source"))
        document = entry["source"]["document"].split(",")[0]
        out.append((entry["parts"], f"`{entry['says']}` [{document}, {entry['where']}]"))
    return out


@dataclass
class Stated:
    within: dict[str, Limit] = field(default_factory=dict)  # a pin: how far its capacitor may stand
    none: dict[str, Limit] = field(default_factory=dict)  # a pin its datasheet asks no capacitor for


def read_stated(folder: Path) -> Stated:
    """This check's part of `pins.json` beside the board: what a part's own datasheet says of its pin's
    capacitor. `folder` is the file's folder, or the file.

    {"decoupling": {"pins": {
        "U3.4": {"none": true, "source": {"document": "...", "url": "https://...",
                                          "where": "section 9.3, page 31", "read": "2026-12-24"}},
        "U5.1": {"within_mm": 10, "source": {...}}}}}
    """
    out = Stated()
    data = pinsfile.section(folder, ID)
    if data is None:
        return out
    pins = _keys(STATED, data, ("pins",))["pins"]
    if not isinstance(pins, dict) or not pins:
        raise Refusal(f"{STATED}: pins: an object is asked, each pin as REF.NUMBER")
    for pin, raw in pins.items():
        here = f"{STATED}: {pin}"
        says = "none" if isinstance(raw, dict) and "none" in raw else "within_mm"
        entry = _keys(here, raw, (says, "source"))
        source = _keys(f"{here}: source", entry["source"], ("document", "url", "where", "read"))
        document = ratings._text(f"{here}: source: document", source["document"])
        if not str(source["url"]).startswith("https://"):
            raise Refusal(f"{here}: source: url: the datasheet's https address is asked")
        place = boardrules._where(f"{here}: source", source["where"])
        ratings._date(f"{here}: source: read", source["read"])
        cite = f"{document}, {place}, as {STATED} states"
        if says == "none":
            if entry["none"] is not True:
                raise Refusal(f"{here}: none: true is asked, or `within_mm` in its place")
            out.none[pin] = Limit(0, cite)
        else:
            out.within[pin] = Limit(ratings._number(f"{here}: within_mm", entry["within_mm"], above=0), cite)
    return out


def read_pads(root: list, copper: list[str]) -> tuple[dict[tuple[str, str], list[Shape]], set[str]]:
    """Each pad of the board by its part and number, and the parts the board marks DNP."""
    out: dict[tuple[str, str], list[Shape]] = {}
    absent = set()
    for fp in children(root, "footprint"):
        ref = next((str(p[2]) for p in children(fp, "property") if str(p[1]) == "Reference"), "")
        if "dnp" in atoms(child(fp, "attr") or ["attr"]):
            absent.add(ref)
        fx, fy, *turn = (float(v) for v in atoms(child(fp, "at")))
        for pad in children(fp, "pad"):
            px, py, *own = (float(v) for v in atoms(child(pad, "at")))
            x, y = legend.to_board(fx, fy, turn[0] if turn else 0.0, px, py)
            w, h = (float(v) for v in atoms(child(pad, "size"))[:2])
            a, b, c, d = legend._pad_corners(x, y, w, h, own[0] if own else 0.0)
            names = [str(n) for n in atoms(child(pad, "layers") or ["layers"])]
            on = list(copper) if "*.Cu" in names else [n for n in names if n in copper]
            out.setdefault((ref, str(pad[1])), []).append(Shape((x, y), [a, b, d, c], on, min(w, h) / 2))
    return out, absent


# ---------------------------------------------------------------- the circuit


def pin_name(node: ratings.Node) -> str:
    return f"{node.ref}.{node.pin}" + (f" ({node.name})" if node.name else "")


def _plain(name: str) -> str:
    """A pin's name without KiCad's marks: `V_{DD}`, `~{X}` and `VDD/IO` are VDD, X and VDDIO."""
    return re.sub(r"[^A-Z0-9+-]", "", name.upper())


def is_ground(node: ratings.Node) -> bool:
    return bool(GROUND_RE.fullmatch(_plain(node.name)))


def is_header(part: ratings.Part) -> bool:
    """A plain connector: pins with nothing behind them that Via can know. KiCad's Conn_ symbols alone: a
    card's socket has a card in it, with a supply pin of its own."""
    lib, _, name = part.symbol.partition(":")
    return lib.startswith("Connector") and name.startswith("Conn_")


def is_socket(part: ratings.Part, ref: str) -> bool:
    """A connector that is no plain header: a card's or a module's socket, whose supply pins feed what is
    plugged in. It is held to a capacitor on each rail, and to no distance: the notes this check cites
    speak of a device's own pin. By a `Connector` library of its symbol or its footprint, or by a
    connector's reference together with a socket's name in a project's own library (`PCIe_x16_SLOT`).
    Never by its reference alone: a chip called J1 is a chip."""
    names = (part.symbol, part.footprint)
    if any(name.partition(":")[0].startswith("Connector") for name in names):
        return True
    return bool(CONNECTOR_RE.fullmatch(ref)) and any(SOCKET_RE.search(n.partition(":")[2]) for n in names)


def is_control(part: ratings.Part, ref: str) -> bool:
    """A stick or a potentiometer, by its name in a project's own library under a reference that is no
    chip's. The notes this check cites speak of a logic device's supply pin: such a part's pin is judged by
    what the project states of it alone. Never by its reference alone, and a chip called U1 is a chip."""
    return not CHIP_RE.fullmatch(ref) and bool(CONTROL_RE.search(part.symbol.partition(":")[2]))


def is_capacitor(part: ratings.Part, facts: ratings.Facts | None) -> bool:
    if len(part.pins) != 2:
        return False
    if facts is not None:
        return facts.kind.startswith("capacitor")
    lib, _, name = part.symbol.partition(":")
    if lib == "Device":  # a resistor on a capacitor's reference and footprint is a resistor
        return bool(CAPACITOR_RE.fullmatch(name))
    return part.footprint.startswith("Capacitor_") or bool(CAPACITOR_RE.fullmatch(name))


def farads(part: ratings.Part, facts: ratings.Facts | None) -> float | None:
    value = ratings.value_of(facts, part) if facts is not None else ratings.part_value(part.value)
    return value if value is not None and value < 1 else None  # `10k` is no capacitor's value


def _facts_name(facts: ratings.Facts | None, number: str) -> str:
    """The role a part's facts give a pin number, "" for none."""
    pins = facts.data.get("pins", []) if facts is not None else []
    return next((str(p.get("role", "")) for p in pins if number in p.get("numbers", ())), "")


def rails_of(net: ratings.Netlist, facts: dict[str, ratings.Facts]) -> tuple[list[Rail], list[Finding]]:
    """Each part's supply pins by the net they stand on, and the parts nobody can judge."""
    grounds = {
        name
        for name, nodes in net.nets.items()
        if any(is_ground(n) and n.kind in ("power_in", "power_out", "passive", "unspecified") for n in nodes)
        and not name.startswith("unconnected-")
    }
    grounds |= {
        name
        for name, nodes in net.nets.items()
        if any(_facts_name(facts.get(n.ref), n.pin) == "ground" for n in nodes)
    }
    rails: dict[tuple[str, str], Rail] = {}
    out = []
    for ref, part in net.parts.items():
        if is_header(part) or len(part.pins) < 3 and ref not in facts:
            continue
        nodes = [n for nodes in net.nets.values() for n in nodes if n.ref == ref]
        own = {part.pins[n.pin] for n in nodes} & grounds
        named = {_plain(n.name) for n in nodes if n.kind == "power_in"}
        supplies = []
        for n in nodes:
            on, name = part.pins[n.pin], _plain(n.name)
            if on in grounds or on.startswith("unconnected-") or n.open or is_ground(n):
                continue
            if (
                (n.kind == "power_in" and name not in SOURCE_NAMES)
                or (n.kind != "power_out" and SUPPLY_RE.fullmatch(name))
                or (n.kind in PLAIN and INPUT_RAIL_RE.fullmatch(name) and not CONNECTOR_RE.fullmatch(ref))
                or _facts_name(facts.get(ref), n.pin) == "supply"
                or (n.kind == "passive" and name in named and name not in ("", *SOURCE_NAMES))
            ):
                supplies.append(n)
        if (
            not supplies
            and ref not in facts
            and re.fullmatch(r"(?:U|IC)\d+", ref)
            and not any(_plain(n.name) for n in nodes if n.name != n.pin)
        ):
            text = (
                f"{ref} ({part.value or part.symbol}): its symbol {part.symbol} gives no pin a name or a "
                "power type, so nobody can say which pin is its supply. Name the pins in the symbol, and "
                "type each supply pin Power input"
            )
            out.append(Finding("not judged", "missing", ref, text))
        for n in supplies:
            rail = rails.setdefault((ref, part.pins[n.pin]), Rail(ref, part.pins[n.pin], [], own or grounds))
            rail.pins.append(n)
    return list(rails.values()), out


# ---------------------------------------------------------------- the board


def pad_gap(a: Shape, b: Shape) -> float:
    """The distance from the edge of 1 pad to the edge of another, seen from above."""
    p, q = a.corners, b.corners
    if any(kicadgen._inside_polygon(*x, q) for x in p) or any(kicadgen._inside_polygon(*x, p) for x in q):
        return 0.0
    return min(
        legend._to_segment(x, e, f)
        for these, those in ((p, q), (q, p))
        for x in these
        for e, f in zip(those, those[1:] + those[:1], strict=True)
    )


class Pour:
    """1 filled piece of a pour. Its edges are kept by the height they cross, so that a point is looked up
    against a few of them: a ground pour holds thousands."""

    def __init__(self, layer: str, points: list[Point]):
        self.layer = layer
        self.rows: dict[int, list[tuple[float, float, float, float]]] = {}
        for (x1, y1), (x2, y2) in zip(points, points[1:] + points[:1], strict=True):
            for row in range(math.floor(min(y1, y2)), math.floor(max(y1, y2)) + 1):
                self.rows.setdefault(row, []).append((x1, y1, x2, y2))

    def holds(self, at: Point) -> bool:
        x, y = at
        inside = False
        for x1, y1, x2, y2 in self.rows.get(math.floor(y), ()):
            if (y1 > y) != (y2 > y) and x < x1 + (y - y1) * (x2 - x1) / (y2 - y1):
                inside = not inside
        return inside

    def touches(self, shape: Shape) -> bool:
        """The pour's copper reaches the pad: whole, or by the spokes of a thermal relief, which end
        inside the pad and leave its middle out."""
        if self.layer not in shape.layers:
            return False
        if self.holds(shape.at):
            return True
        cx, cy = shape.at
        inner = [(cx + (x - cx) * 0.98, cy + (y - cy) * 0.98) for x, y in shape.corners]
        for (x1, y1), (x2, y2) in zip(inner, inner[1:] + inner[:1], strict=True):
            steps = max(2, math.ceil(math.dist((x1, y1), (x2, y2)) / 0.05))
            for i in range(steps):
                if self.holds((x1 + (x2 - x1) * i / steps, y1 + (y2 - y1) * i / steps)):
                    return True
        return False


def _foot(at: Point, a: Point, b: Point) -> tuple[float, Point]:
    """The point of the line from a to b nearest to `at`, and how far along the line it lies (0 to 1)."""
    dx, dy = b[0] - a[0], b[1] - a[1]
    span = dx * dx + dy * dy
    t = 0.0 if span == 0 else max(0.0, min(1.0, ((at[0] - a[0]) * dx + (at[1] - a[1]) * dy) / span))
    return t, (a[0] + t * dx, a[1] + t * dy)


class Way:
    """The copper of 1 net as a graph: a track is as long as it is, and a pad, a via or a pour joins
    what touches it into 1 node, at no length."""

    def __init__(self, tracks: list, vias: list, pads: list[tuple[str, str, Shape]], pours: list[Pour]):
        self.parent: dict = {}
        self.adj: dict = {}
        self.pads = pads
        self.pours = [("pour", k) for k in range(len(pours))]
        discs = [(("via", k), v.at, v.size / 2, v.layers) for k, v in enumerate(vias)]
        for i, t in enumerate(tracks):
            cuts = {0.0: t.start, 1.0: t.end}
            wide = t.width / 2 + NEAR
            for j, o in enumerate(tracks):
                if i == j or o.layer != t.layer or not _boxes_meet(t, o):
                    continue
                for end in (o.start, o.end):
                    along, on = _foot(end, t.start, t.end)
                    if math.dist(end, on) <= wide:
                        cuts[along] = on
                        self._join(self._point(o.layer, end), self._point(t.layer, on))
                cross = layoutrules._crossing(t.start, t.end, o.start, o.end)
                if cross is not None:
                    cuts[_foot(cross, t.start, t.end)[0]] = cross
            for node, at, reach, layers in discs:
                along, on = _foot(at, t.start, t.end)
                if t.layer in layers and math.dist(at, on) <= wide + reach:
                    cuts[along] = on
                    self._join(node, self._point(t.layer, on))
            for k, (_, _, shape) in enumerate(pads):
                along, on = _foot(shape.at, t.start, t.end)
                if t.layer in shape.layers and kicadgen._inside_polygon(*on, shape.corners):
                    cuts[along] = on
                for end in (*cuts.values(),) if t.layer in shape.layers else ():
                    if kicadgen._inside_polygon(*end, shape.corners):
                        self._join(("pad", k), self._point(t.layer, end))
            chord = math.dist(t.start, t.end)
            scale = t.along / chord if t.along and chord else 1.0
            spots = [xy for _, xy in sorted(cuts.items())]
            for a, b in zip(spots, spots[1:], strict=False):
                pa, pb, mm = self._point(t.layer, a), self._point(t.layer, b), math.dist(a, b) * scale
                self.adj.setdefault(pa, []).append((pb, mm))
                self.adj.setdefault(pb, []).append((pa, mm))
            for k, pour in enumerate(pours):
                if pour.layer == t.layer:
                    for xy in spots:
                        if pour.holds(xy):
                            self._join(("pour", k), self._point(t.layer, xy))
        for k, pour in enumerate(pours):
            for node, at, _, layers in discs:
                if pour.layer in layers and pour.holds(at):
                    self._join(("pour", k), node)
            for n, (_, _, shape) in enumerate(pads):
                if pour.touches(shape):
                    self._join(("pour", k), ("pad", n))
        for n, (_, _, shape) in enumerate(pads):
            for node, at, _, layers in discs:
                if set(layers) & set(shape.layers) and kicadgen._inside_polygon(*at, shape.corners):
                    self._join(("pad", n), node)
        self.edges: dict = {}
        for a, ends in self.adj.items():
            self.edges.setdefault(self._find(a), []).extend((self._find(b), mm) for b, mm in ends)

    @staticmethod
    def _point(layer: str, xy: Point) -> tuple:
        return ("at", layer, round(xy[0] * 1000), round(xy[1] * 1000))

    def _find(self, x: tuple) -> tuple:
        self.parent.setdefault(x, x)
        while self.parent[x] != x:
            self.parent[x] = self.parent[self.parent[x]]
            x = self.parent[x]
        return x

    def _join(self, a: tuple, b: tuple) -> None:
        self.parent[self._find(a)] = self._find(b)

    def nodes(self, ref: str, number: str, at: Point | None = None) -> list[tuple]:
        return [
            self._find(("pad", k))
            for k, (r, n, shape) in enumerate(self.pads)
            if (r, n) == (ref, number) and (at is None or shape.at == at)
        ]

    def reach(self, start: tuple, stops: set | frozenset = frozenset()) -> dict[tuple, float]:
        """The least length of track from a node to each node it is joined to, not going on through a
        node of `stops`."""
        dist = {start: 0.0}
        heap = [(0.0, start)]
        while heap:
            d, node = heapq.heappop(heap)
            if d > dist[node] or (node in stops and node != start):
                continue
            for nxt, mm in self.edges.get(node, ()):
                if d + mm < dist.get(nxt, math.inf) - 1e-12:
                    dist[nxt] = d + mm
                    heapq.heappush(heap, (d + mm, nxt))
        return dist


def _boxes_meet(a, b) -> bool:
    grow = (a.width + b.width) / 2
    return all(
        min(a.start[k], a.end[k]) - grow <= max(b.start[k], b.end[k])
        and min(b.start[k], b.end[k]) - grow <= max(a.start[k], a.end[k])
        for k in (0, 1)
    )


class Ways:
    """How far apart 2 pads of a net are on the real copper: along the tracks and vias that join them,
    and never less than the straight line. A pour or a plane is crossed in a straight line."""

    def __init__(self, board: boardrules.Board, pads: dict[tuple[str, str], list[Shape]]):
        self.board, self.pads = board, pads
        on: dict[tuple[str, str], str] = {(p.ref, p.number): p.net for p in board.pads}
        self.by_net: dict[str, list[tuple[str, str, Shape]]] = {}
        for key, shapes in pads.items():
            self.by_net.setdefault(on.get(key, ""), []).extend((*key, shape) for shape in shapes)
        self.pours: dict[str, list[Pour]] = {}
        for z in board.zones:
            self.pours.setdefault(z.net, []).extend(Pour(z.layer, q) for q in z.polygons)
        self.nets: dict[str, Way] = {}

    def way(self, net: str, round_: Point | None = None) -> Way:
        """The copper of a net, whole or within WINDOW_MM of a point."""

        def near(xy: Point) -> bool:
            return round_ is None or max(abs(xy[0] - round_[0]), abs(xy[1] - round_[1])) <= WINDOW_MM

        return Way(
            [t for t in self.board.tracks if t.net == net and (near(t.start) or near(t.end))],
            [v for v in self.board.vias if v.net == net and near(v.at)],
            [p for p in self.by_net.get(net, []) if near(p[2].at)],
            self.pours.get(net, []),
        )

    def between(self, net: str, a: tuple[str, str], b: tuple[str, str]) -> tuple[float, float] | None:
        """(mm along the copper, mm in a straight line) from pad `a` to pad `b`; None when the board lacks
        1 of them. 2 pads no copper joins yet are as far as the straight line: the DRC names what is
        unconnected."""
        if a not in self.pads or b not in self.pads:
            return None
        if net not in self.nets:
            self.nets[net] = self.way(net)
        copper = self.nets[net]
        found = []
        for sa in self.pads[a]:
            reached = [copper.reach(node) for node in copper.nodes(*a, sa.at)]
            for sb in self.pads[b]:
                straight = pad_gap(sa, sb)
                ends = copper.nodes(*b, sb.at)
                ways = [d[e] - sa.least - sb.least for d in reached for e in ends if e in d]
                way = max(straight, min(ways, default=straight))
                found.append((way, straight))
        return min(found)

    def ground_way(self, net: str, cap: tuple[str, str], ref: str, grounds: list[str]) -> float | None:
        """The track from a capacitor's ground pad to the nearest pour of the net, or on tracks alone to a
        ground pin of the part, less the straight line to that pin; None when no copper joins them."""
        found = []
        for shape in self.pads.get(cap, []):
            if any(pour.touches(shape) for pour in self.pours.get(net, [])):
                return 0.0
            for round_ in (shape.at, None):
                copper = self.way(net, round_)
                nodes = copper.nodes(*cap, shape.at)
                if not nodes:
                    break
                poured = set(map(copper._find, copper.pours))
                dist = copper.reach(nodes[0], poured)
                ways = [dist[p] for p in poured if p in dist]
                for number in grounds:
                    for to in self.pads.get((ref, number), []):
                        for node in copper.nodes(ref, number, to.at):
                            if node in dist and node not in poured:
                                ways.append(dist[node] - math.dist(shape.at, to.at))
                if ways:
                    found.append(max(0.0, min(ways) - shape.least))
                    break
        return min(found, default=None)


# ---------------------------------------------------------------- the judgement


def _mm(value: float) -> str:
    return f"{value:.2f} mm"


def share_out(asked: dict[str, tuple[int, dict[str, float]]]) -> dict[str, list[str]]:
    """Capacitors dealt to the parts that ask for them, each to 1 part: the greatest number of asks met,
    and of the deals that meet as many the one with the least copper in sum, so that a capacitor 2 parts
    reach is the one of the part it stands nearest to. `asked`: a name -> (how many, the capacitors within
    its reach with the mm to each). Each turn takes the shortest augmenting path (Bellman-Ford: a deal
    taken back counts its mm off)."""
    holder: dict[str, str] = {}
    got: dict[str, list[str]] = {name: [] for name in asked}
    caps = sorted({cap for _, near in asked.values() for cap in near})
    while True:
        dist = {("part", name): 0.0 for name, (count, _) in asked.items() if len(got[name]) < count}
        prev: dict[tuple[str, str], str] = {}
        for _ in range(len(asked) + len(caps) + 1):
            moved = False
            for name, (_, near) in asked.items():
                here = dist.get(("part", name))
                for cap, mm in near.items() if here is not None else ():
                    if holder.get(cap) != name and here + mm < dist.get(("cap", cap), math.inf) - 1e-9:
                        dist[("cap", cap)], prev[("cap", cap)], moved = here + mm, name, True
            for cap, name in holder.items():
                here = dist.get(("cap", cap), math.inf) - asked[name][1][cap]
                if here < dist.get(("part", name), math.inf) - 1e-9:
                    dist[("part", name)], prev[("part", name)], moved = here, cap, True
            if not moved:
                break
        free = [(dist[("cap", cap)], cap) for cap in caps if cap not in holder and ("cap", cap) in dist]
        if not free:
            return got
        cap = min(free)[1]
        while cap is not None:
            name = prev[("cap", cap)]
            holder[cap] = name
            got[name].append(cap)
            cap = prev.get(("part", name))  # the capacitor this part gives up for it, if it held one
            if cap is not None:
                got[name].remove(cap)


def judge(  # noqa: PLR0913
    net: ratings.Netlist,
    root: list,
    board: boardrules.Board,
    pack: dict[str, Limit],
    stated: Stated,
    facts: dict[str, ratings.Facts],
) -> tuple[list[Finding], list[str]]:
    """The findings, failures first, and a note for each pin the project's own word took out or moved."""
    pads, absent = read_pads(root, board.copper)
    ways = Ways(board, pads)
    rails, out = rails_of(net, facts)
    known = {f"{n.ref}.{n.pin}" for rail in rails for n in rail.pins}
    notes = []

    def say(status: str, rule: str, pin: str, text: str) -> None:
        out.append(Finding(status, rule, pin, text))

    for pin, limit in (*stated.none.items(), *stated.within.items()):
        if pin not in known:
            text = f"{STATED} speaks of {pin}, which is no supply pin of this board. Take the entry out"
            say("fail", "missing", pin, text)
        else:
            what = "no capacitor asked" if pin in stated.none else f"held to {_mm(limit.value)}"
            notes.append(f"decoupling: {pin}: {what}: {limit.cite}")

    caps: dict[str, list[tuple[str, str, str]]] = {}  # a net -> (capacitor, its pin there, its other net)
    unfitted: dict[str, list[tuple[str, str, str]]] = {}
    for ref, part in net.parts.items():
        if not is_capacitor(part, facts.get(ref)):
            continue
        (p1, n1), (p2, n2) = part.pins.items()
        why = "is marked DNP on the board" if ref in absent else "is excluded from the BOM"
        for pin, here, other in ((p1, n1, n2), (p2, n2, n1)):
            if ref in absent or not part.in_bom:
                unfitted.setdefault(here, []).append((ref, other, why))
            elif (ref, pin) in pads:
                caps.setdefault(here, []).append((ref, pin, other))

    reach: dict[str, dict[str, tuple[int, dict[str, float]]]] = {}
    judged: dict[tuple[str, str], Rail] = {}  # (net, reference) -> the rail whose capacitor is dealt below
    needless = read_needless()
    spared: dict[tuple[str, str], list[Rail]] = {}  # (net, its datasheet's words) -> the parts it frees
    for rail in rails:
        rail.pins = [n for n in rail.pins if f"{n.ref}.{n.pin}" not in stated.none and (n.ref, n.pin) in pads]
        if not rail.pins:
            continue
        part = net.parts[rail.ref]
        if is_control(part, rail.ref) and not any(f"{n.ref}.{n.pin}" in stated.within for n in rail.pins):
            text = (
                f"{rail.name} on {rail.net}: the symbol {part.symbol} of {rail.ref} names a hand control (a "
                "stick, a potentiometer), whose pin is a sensor's supply or the end of a resistor's track, "
                f"and the board cannot say which; {pack['away_mm'].cite.split(',')[0]} speaks of a logic "
                f"device's supply pin. State what {rail.ref}'s datasheet asks of the pin: `none` for a "
                f"resistor's end, or `within_mm`, under `pins` of {STATED}"
            )
            say("not judged", "missing", rail.ref, text)
            continue
        named = (part.value, part.symbol.partition(":")[2])
        own = next((w for names, w in needless for n in names for x in named if fnmatch.fnmatch(x, n)), "")
        if own and not any(f"{n.ref}.{n.pin}" in stated.within for n in rail.pins):
            spared.setdefault((rail.net, own), []).append(rail)
            continue
        ground = " or ".join(sorted(rail.grounds)) or "its ground"
        if not rail.grounds:
            text = (
                f"{rail.name} on {rail.net}: no pin of the board is named as a ground (GND, VSS, EP), so its "
                "capacitor cannot be told. Name the part's ground pin in its symbol"
            )
            say("not judged", "missing", rail.pins[0].ref, text)
            continue
        there = [c for c in caps.get(rail.net, []) if c[2] in rail.grounds]
        if not there:
            left = [f"{r} {why}" for r, other, why in unfitted.get(rail.net, []) if other in rail.grounds]
            text = (
                f"{rail.name} on {rail.net} has no capacitor to {ground}"
                + (f" ({', '.join(left)})" if left else "")
                + f"; {pack['asked'].cite}. Add 1 of the value {rail.ref}'s datasheet asks for from "
                f"{rail.net} to {ground}, by the pin"
            )
            say("fail", "missing", rail.pins[0].ref, text)
            continue
        good, low, unread = [], [], []
        for cap in there:
            value = farads(net.parts[cap[0]], facts.get(cap[0]))
            if value is None:
                unread.append(cap[0])
            (good if value is None or value >= pack["least_farads"].value * (1 - 1e-9) else low).append(cap)
        if not good:
            text = (
                f"{rail.name} on {rail.net}: its capacitors to {ground} are "
                f"{', '.join(f'{c[0]} ({net.parts[c[0]].value})' for c in low)}, each under "
                f"{ratings.si(pack['least_farads'].value, 'F')}; {pack['least_farads'].cite}. Add 1 of the "
                f"value {rail.ref}'s datasheet asks for"
            )
            say("fail", "value", rail.pins[0].ref, text)
            continue
        within: dict[str, float] = {}
        away = []
        if is_socket(net.parts[rail.ref], rail.ref):
            continue  # the card behind a socket has its capacitors at its own pins: no distance is asked here
        for n in rail.pins:
            limit = stated.within.get(f"{n.ref}.{n.pin}", pack["away_mm"])
            found = []
            for cap, pin, _ in good:
                way = ways.between(rail.net, (n.ref, n.pin), (cap, pin))
                if way is not None:
                    found.append((*way, cap, pin))
            found.sort()
            for mm, _, cap, _ in found:
                if mm < limit.value:
                    within[cap] = min(mm, within.get(cap, math.inf))
            if not found or found[0][0] < limit.value:
                continue
            # `nearest` is the nearest along the copper, here and below. The one that stands by the pin and is
            # reached the long way round is named beside it, with both its distances.
            away.append((found[0], n, limit, min(found, key=lambda f: (f[1], f[0]))))
        if away:
            (mm, straight, cap, pin), n, limit, beside = max(away, key=lambda a: a[0][0])
            round_way = mm > straight + NEAR
            side = "" if _same_side(pads, (n.ref, n.pin), (cap, pin)) else ", on the board's other side"
            along = f" along the copper and {_mm(straight)} in a straight line" if round_way else ""
            step, by = f"Put a capacitor by pin {n.pin}", ""
            if beside[1] < limit.value:
                step = f"Shorten the track from {beside[2]} to pin {n.pin}, or put a capacitor by pin {n.pin}"
                if beside[2] != cap:
                    by = (
                        f"; {beside[2]} stands {_mm(beside[1])} from the pin in a straight line and "
                        f"{_mm(beside[0])} along the copper"
                    )
            more = [f"{o.pin} ({_mm(f[0])} from {f[2]})" for f, o, _, _ in away if o is not n]
            text = (
                f"{pin_name(n)} on {rail.net} at {_at(pads, n)}: its nearest capacitor to {ground}, {cap}"
                f"{side}, stands {_mm(mm)} away{along}, and less than {_mm(limit.value)} is asked{by}; "
                f"{limit.cite}. {step}"
                + (f"; the same for pin{'s' * (len(more) > 1)} {', '.join(more)}" if more else "")
            )
            say("fail", "far", n.ref, text)
        for cap in unread:
            if cap in within:
                text = f"{rail.name} on {rail.net}: the Value `{net.parts[cap].value}` of {cap} is no number"
                say("not judged", "value", rail.ref, f"{text}. Write it as 100n")
        if not away and within:
            nearest = sorted(within, key=lambda c: (within[c], c))
            count = 1
            if is_ball_grid(net.parts[rail.ref]):
                count = math.ceil(len(rail.pins) / pack["balls_a_capacitor"].value)
            reach.setdefault(rail.net, {})[rail.ref] = (count, {cap: within[cap] for cap in nearest})
            judged[(rail.net, rail.ref)] = rail

    for name, asked in reach.items():
        got = share_out(asked)
        for ref, (count, near) in asked.items():
            if got[ref]:  # the way back is asked of the part the capacitor is dealt to, and of no other
                _judge_return(net, pads, ways, judged[(name, ref)], min(got[ref], key=near.get), pack, say)
            if len(got[ref]) >= count:
                continue
            if count > 1:
                text = (
                    f"{ref} has {count_of(len(got[ref]), 'capacitor')} of its own on {name} and "
                    f"{pack['balls_a_capacitor'].cite}: {count} are asked. Add {count - len(got[ref])}"
                )
            else:
                others = sorted({r for r, caps_of in got.items() if set(caps_of) & set(near)})
                text = (
                    f"{ref} on {name} has no capacitor of its own: {', '.join(near)} within "
                    f"{_mm(pack['away_mm'].value)} of its pin {'is' if len(near) == 1 else 'are'} the "
                    f"capacitor of {', '.join(others)}; {pack['away_mm'].cite}. Add 1 by {ref}"
                )
            say("fail", "shared", ref, text)
    for (name, own), free in spared.items():
        refs = sorted({r.ref for r in free}, key=ratings._natural)
        kind = net.parts[refs[0]].symbol.partition(":")[2]
        text = (
            f"{', '.join(refs)} ({kind}) on {name}: the part's own datasheet says {own}, so no distance to a "
            "capacitor is held here. State what the board is held to, `none` or `within_mm`, for each supply "
            f"pin under `pins` of {STATED}"
        )
        say("not judged", "far", refs[0], text)
    out.sort(key=lambda f: (f.status != "fail", RULES.index(f.rule)))
    return out, notes


def count_of(n: int, word: str) -> str:
    return f"{n} {word}{'' if n == 1 else 's'}"


def is_ball_grid(part: ratings.Part) -> bool:
    return sum(bool(BALL_RE.fullmatch(p)) for p in part.pins) >= BALLS and not re.match(r"[JPX]\d", part.ref)


def _at(pads, n: ratings.Node) -> str:
    x, y = pads[(n.ref, n.pin)][0].at
    return f"({x:.2f}, {y:.2f}) on {pads[(n.ref, n.pin)][0].side}"


def _same_side(pads, a: tuple[str, str], b: tuple[str, str]) -> bool:
    return any(set(x.layers) & set(y.layers) for x in pads[a] for y in pads[b])


def _judge_return(net, pads, ways, rail, cap, pack, say) -> None:  # noqa: PLR0913
    part = net.parts[cap]
    pin, name = next((p, n) for p, n in part.pins.items() if n in rail.grounds)
    own = [p for p, n in net.parts[rail.ref].pins.items() if n == name]
    way = ways.ground_way(name, (cap, pin), rail.ref, own)
    if way is None or way < pack["away_mm"].value:
        return
    text = (
        f"{cap}, the capacitor of {rail.name} on {rail.net}, reaches {name} by {_mm(way)} of track more than "
        f"the way back asks, and less than {_mm(pack['away_mm'].value)} is asked; {pack['away_mm'].cite}: "
        f"the loop of the pin, the ground and the capacitor is kept small. Put a via to {name} by pad {pin} "
        f"of {cap}"
    )
    say("fail", "return", rail.ref, text)


# ---------------------------------------------------------------- the gate


def part_facts(project, net: ratings.Netlist, cli) -> dict[str, ratings.Facts]:
    """The facts of each part the project's library holds, as `workcenter ratings` finds them."""
    library = ratings.find_facts(project.dir)
    if library is None:
        return {}
    facts = ratings.read_facts(library)
    rows = project.dir / "parts.csv"
    mpns = ratings.part_numbers(net, ratings.parts_rows([rows] if rows.is_file() else [], cli))
    found = {ref: ratings.facts_of(facts, part, mpns.get(ref, "")) for ref, part in net.parts.items()}
    return {ref: f for ref, f in found.items() if f is not None}


def gate(project, out: Path, strict: bool, cli) -> dict:
    """The DRC gate's part: red on a failure, and with --strict on what was not judged. The board's parts
    are read from the schematic's netlist: a board with no schematic is not judged when a pad of it is a
    power input."""
    fails: list[str] = []
    unjudged: list[str] = []
    notes: list[str] = []
    try:
        text = project.pcb.read_text(encoding="utf-8")
        if '(pintype "power_in' not in text and not project.sch:
            return _answer(fails, unjudged, notes, strict)
        if not project.sch:
            unjudged = [
                "decoupling: not judged: the board has supply pins and no schematic beside it to name them"
            ]
            return _answer(fails, unjudged, notes, strict)
        netlist, stderr = pinsfile.netlist(project, out / "pins", cli)
        if netlist is None:
            raise Refusal(f"kicad-cli wrote no netlist: {stderr.strip()}")
        try:
            net = ratings.read_netlist(netlist)
        except ValueError as exc:
            raise Refusal(f"{project.sch.name}: {exc}") from None
        boardrules.check_board(text, project.pcb.name)
        found, notes = judge(
            net,
            kicadgen.parse(text),
            boardrules.read_board(text),
            read_pack(),
            read_stated(project.dir),
            part_facts(project, net, cli),
        )
        fails = [f.line for f in found if f.status == "fail"]
        unjudged = [f.line for f in found if f.status != "fail"]
    except (ValueError, OSError) as exc:
        fails = [f"decoupling: not run: {line}" for line in str(exc).splitlines()]
    return _answer(fails, unjudged, notes, strict)


def _answer(fails: list[str], unjudged: list[str], notes: list[str], strict: bool) -> dict:
    return {
        "red": bool(fails) or (strict and bool(unjudged)),
        # Said only where there is something to say: DRC's summary is quoted in every board's report.
        "summary": f"decoupling: {len(fails)} fail, {len(unjudged)} not judged" if fails or unjudged else "",
        "failures": fails + (unjudged if strict else []),
        "warnings": ([] if strict else unjudged) + notes,
    }
