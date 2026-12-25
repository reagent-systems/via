#!/usr/bin/env python3
"""returnpaths — every fast net of a board over an unbroken ground, declared or not (check `return-paths`).

`workcenter highspeed` judges the nets interfaces.json names. This module finds the fast nets itself, on
every board the DRC gate judges, from what stands on them (rules/returns/fast-nets.json, each kind with
its document):

    usb, serial   a pin or a net named as 1 side of a pair, whose other side is on the same part or board
    clock, data   a pin or a net named as a clock, or as a data line that a clock times
    oscillator    the output pin of an oscillator with a supply pin (a bare crystal has no fast edge)
    switch        the node between an inductor and a switch: a pin named so, a transistor or a diode
    gate          the gate of a transistor on such a node, whose source is on ground or a resistor to it
    declared      the nets of interfaces.json

A pin's names are the board's (`pinfunction`) and the schematic's own symbol, both. A name that lists
several functions (`PA5/SPI1_SCK`) tells nothing alone. A fast net carries on through a series resistor,
ferrite bead or capacitor to a part.

For each run of a fast net's copper on a layer, 1 ground plane is to lie under the whole of it: the
nearest ground above or below, with no other net's pour between. The hole a plane keeps round a single
via is no break; holes run together, a split and a slot are. A via that moves the net to a run held by
another plane needs a via of that ground which joins both planes within the document's distance.
Standard library only.
"""

from __future__ import annotations

import bisect
import json
import math
import re
from dataclasses import dataclass, field
from pathlib import Path

import boardrules
import highspeed
import kicadgen

RULES = Path(__file__).resolve().parents[1] / "rules" / "returns" / "fast-nets.json"
STEP = 0.05  # mm between the points of a centre line, under the least gap any fab of rules/ makes
GRID = 0.2  # mm between the points of a pour of a fast net
RAYS = 24  # directions looked along from a hole for the fill round it
BAND = 0.2  # mm: the squares and the bands of height a fill's edges are sorted into
CELL = 2.0  # mm: the side of the squares the holes are sorted into
SQUARE = math.sqrt(2) + 0.02  # a square pad's corner against its side: how far 1 hole's edge may vary
NEAR = 1e-3
CHECK = "return path"
FIX = (
    "Route it over whole ground: move the track off the gap, or pour the ground on under it "
    "(d.zone), and move what cuts the plane"
)
STITCH = "Put a ground via (d.via) beside that via, or keep the net on 1 side of the same plane"

TRANSISTOR = re.compile(r"^(?:Q|M|T)\d+")
INDUCTOR = re.compile(r"^L\d+")
# A 2-pin part a signal does not go on through: a connector, a diode, an inductor, a crystal, a button, ...
ENDS = re.compile(r"^(?:J|P|CN|X|D|LED|L|Y|XTAL|OSC|XO|BT|Q|M|T|F|K|LS|MK|ANT|SW|S|BTN|TP|H|MH|FID)\d+")
CRYSTAL = re.compile(r"^(?:Y|X|XTAL|OSC|XO)\d+")
DIODE = re.compile(r"^D\d+")
IDLE = re.compile(r"^(?:SW|S|BTN|TP|H|MH|FID)\d+")  # a part no signal ends at: a button, a pad, a hole
UNNAMED = re.compile(r"(?:PIN_?|[A-Z]{1,2})?\d+")  # a pin's name that says no more than its number


# ---------------------------------------------------------------- the names


def rules(path: Path = RULES) -> dict:
    data = json.loads(path.read_text(encoding="utf-8"))
    for kind in data["kinds"].values():
        for key in ("pairs", "names"):
            if key in kind:
                kind[key] = re.compile(kind[key])
    data["pins"] = {k: re.compile(v) for k, v in data["pins"].items()}
    return data


def plain(name: str) -> str:
    """A pin's or a net's name without KiCad's marks: `~{CS}` is CS, `{slash}` a slash."""
    return re.sub(r"~?\{([^}]*)\}", r"\1", name.replace("{slash}", "/")).strip().upper()


def functions(name: str) -> list[str]:
    """The functions a pin's name lists: `DI(IO0)` 2, `D+` 1."""
    return [x for x in re.split(r"[/(),;| ]+", plain(name)) if x]


def last(net: str) -> str:
    """A net's own name, without its sheets; '' for a name KiCad made up from a pin."""
    return (
        ""
        if net.startswith(("Net-(", "unconnected-("))
        else plain(net.replace("{slash}", "_")).split("/")[-1]
    )


def side(name: str, pattern: re.Pattern) -> tuple[str, str] | None:
    """(the pair's name with its side left out, + or -) of a name that is 1 side of a pair."""
    for start in [0, *(m.end() for m in re.finditer(r"[_\-. ]", name))]:
        m = pattern.fullmatch(name, start)
        if m:
            at = m.start("side")
            sign = "+" if name[at] in "+P" else "-"
            return name[:at] + "*" + name[at + 1 :], sign
    return None


def named(name: str, kind: dict) -> bool:
    """A clock or a data line by its whole name, or by 1 word of it with no word that makes it an enable."""
    if kind["names"].fullmatch(name):
        return True
    words = [w for w in re.split(r"[_\-. ]", name) if w]
    if any(
        re.sub(r"[\d#N]+$", "", w) in kind.get("not_with", ()) or w in kind.get("not_with", ()) for w in words
    ):
        return False
    return any(kind["names"].fullmatch(w) for w in words)


# ---------------------------------------------------------------- the parts


@dataclass
class Pin:
    ref: str
    number: str
    net: str
    names: set[str]
    kinds: set[str]  # KiCad's electrical types: output, power_in, ...
    library: str

    @property
    def at(self) -> str:
        return f"{self.ref}.{self.number}"


def schematic_pins(folder: Path) -> dict[tuple[str, str], tuple[str, str]]:
    """(reference, pin number): (name, type), from the symbols the project's schematics embed."""
    out: dict[tuple[str, str], tuple[str, str]] = {}
    for path in sorted(folder.glob("*.kicad_sch")):
        root = kicadgen.parse(path.read_text(encoding="utf-8"))
        held: dict[str, dict[str, tuple[str, str]]] = {}
        library = kicadgen.child(root, "lib_symbols")
        for symbol in kicadgen.children(library, "symbol") if library else []:
            pins: dict[str, tuple[str, str]] = {}
            for body in (symbol, *kicadgen.children(symbol, "symbol")):
                for pin in kicadgen.children(body, "pin"):
                    number, name = kicadgen.child(pin, "number"), kicadgen.child(pin, "name")
                    if number is not None and name is not None:
                        pins[str(number[1])] = (str(name[1]), str(pin[1]))
            held[str(symbol[1])] = pins
        for symbol in kicadgen.children(root, "symbol"):
            lib = kicadgen.child(symbol, "lib_name") or kicadgen.child(symbol, "lib_id")
            refs = {str(p[2]) for p in kicadgen.children(symbol, "property") if str(p[1]) == "Reference"}
            stack = [kicadgen.child(symbol, "instances")]
            while stack:
                node = stack.pop()
                if isinstance(node, list) and node:
                    if node[0] == "reference":
                        refs.add(str(node[1]))
                    stack += node[1:]
            for ref in refs:
                for number, pin in held.get(str(lib[1]) if lib else "", {}).items():
                    out[ref, number] = pin
    return out


def read_pins(root, folder: Path) -> list[Pin]:
    drawn = schematic_pins(folder)
    out = []
    for item in kicadgen.children(root, "footprint"):
        ref = next((str(p[2]) for p in kicadgen.children(item, "property") if str(p[1]) == "Reference"), "")
        for pad in kicadgen.children(item, "pad"):
            net, number = highspeed._text(pad, "net"), str(pad[1])
            if not net or not number:
                continue
            if net.isdigit():  # KiCad 9 and older: (net 3 "GND")
                vals = kicadgen.atoms(kicadgen.child(pad, "net"))
                net = str(vals[-1])
            name, kind = drawn.get((ref, number), ("", ""))
            names = {n for n in (highspeed._text(pad, "pinfunction"), name) if n and n != "~"}
            kinds = {k.split("+")[0] for k in (highspeed._text(pad, "pintype"), kind) if k}
            out.append(Pin(ref, number, net, names, kinds, str(item[1]).split(":")[0]))
    return out


class Circuit:
    """The board's nets by what stands on them."""

    def __init__(self, pins: list[Pin], data: dict):
        self.pins, self.data = pins, data
        self._said: dict[tuple, bool] = {}
        self._earth: dict[str, bool] = {}
        self.on: dict[str, list[Pin]] = {}
        self.of: dict[str, list[Pin]] = {}
        for p in pins:
            self.on.setdefault(p.net, []).append(p)
            self.of.setdefault(p.ref, []).append(p)
        self.switches = self._switches()
        self.grounds = {
            n
            for n, on in self.on.items()
            if highspeed.is_ground(n) or (n not in self.switches and any(self.is_a("ground", p) for p in on))
        }

    def is_a(self, what: str, pin: Pin) -> bool:
        key = (what, *sorted(pin.names))
        if key not in self._said:
            pattern = self.data["pins"][what]
            self._said[key] = any(
                all(pattern.fullmatch(f) for f in functions(n)) for n in pin.names if functions(n)
            )
        return self._said[key]

    def ends(self, ref: str) -> list[str]:
        """The nets of a part that joins 2, else []."""
        nets = sorted({p.net for p in self.of[ref]})
        return nets if len(nets) == 2 else []

    def across(self, ref: str, net: str) -> str:
        ends = self.ends(ref)
        return (ends[1] if ends[0] == net else ends[0]) if ends else ""

    def through(self, ref: str, net: str) -> str:
        """The net on the other side of a series part: 2 passive pins, a resistor, a bead, a capacitor or
        a jumper, by what it is and not by its letter; '' for any other part."""
        if ENDS.match(ref) or any(p.kinds - {"passive", "unspecified", "free"} for p in self.of[ref]):
            return ""
        return self.across(ref, net) if len(self.of[ref]) == 2 else ""

    def _held_low(self, net: str) -> bool:
        """A capacitor stands from the net to a ground: the net is a rail or a filtered line."""
        return any(
            re.match(r"^C\d", p.ref) and self._ground_name(self.across(p.ref, net)) for p in self.on[net]
        )

    def _ground_name(self, net: str) -> bool:
        if net and net not in self._earth:
            self._earth[net] = (
                highspeed.is_ground(net) or sum(self.is_a("ground", p) for p in self.on.get(net, [])) > 1
            )
        return bool(net) and self._earth[net]

    def _switches(self) -> dict[str, str]:
        out: dict[str, str] = {}
        ends = [
            (ref, net)
            for ref in self.of
            if INDUCTOR.match(ref)
            for net in self.ends(ref)
            if not self._ground_name(net)
        ]
        for ref, net in ends:
            for p in self.on[net]:
                if self.is_a("switch", p) and p.ref != ref:
                    out[net] = f"{p.at} is named {sorted(p.names)[0]} and {ref} stands on it"
        # With no pin named so: a transistor or a diode, no capacitor to ground, and not the output side of
        # an inductor whose other end is a switching node by name.
        named_ = set(out)
        for ref, net in ends:
            if net in named_ or self.across(ref, net) in named_ or self._held_low(net):
                continue
            for p in self.on[net]:
                if p.ref != ref and (TRANSISTOR.match(p.ref) or DIODE.match(p.ref)):
                    out.setdefault(net, f"{p.at} and the inductor {ref} meet on it")
        return out

    def powered(self, net: str) -> bool:
        """A ground, or a net a supply pin stands on."""
        if net in self.grounds:
            return True
        return net not in self.switches and any(
            p.kinds & {"power_out", "power_in"} for p in self.on.get(net, [])
        )

    def rail(self, net: str) -> bool:
        """A supply or a ground, by its pins or its name: what a pull or a bypass capacitor goes to."""
        name = last(net)
        by_name = r"\+.*|V(?:CC|DD|BUS|BAT|IN|SYS|IO|REF)\w*|\d+V\d*\w*"
        return self.powered(net) or bool(re.fullmatch(by_name, name))

    def live(self, net: str) -> list[Pin]:
        """The pins a signal goes between: not a pull, a bypass or a button."""
        out = []
        for p in self.on.get(net, []):
            far = self.through(p.ref, net)
            if not (far and self.rail(far)):
                out.append(p)
        return out

    def crystal(self, ref: str) -> bool:
        """A bare crystal: passive pins on 2 nets and ground. An oscillator has a supply and an output, and
        a connector lettered X has a connector's footprint or more nets."""
        pins = self.of[ref]
        return (
            bool(CRYSTAL.match(ref))
            and not pins[0].library.startswith("Connector")
            and len({p.net for p in pins} - self.grounds) <= 2
            and not any(
                self.is_a("supply", p) or p.kinds & {"power_in", "output", "tri_state", "input"} for p in pins
            )
        )

    def unnamed(self) -> list[str]:
        """The chips whose pins say nothing, on the board and in the schematic: what stands on their nets
        is then known by the nets' names alone. A chip with no pin on a net drives nothing: not listed."""
        return [
            ref
            for ref, pins in sorted(self.of.items())
            if re.match(r"^(?:U|IC)\d", ref)
            and len({p.number for p in pins}) > 3
            and any(p.net and not p.net.startswith("unconnected-") for p in pins)
            and all(UNNAMED.fullmatch(plain(n)) for p in pins for n in p.names)
        ]


def fast_nets(circuit: Circuit, declared: list[str] = ()) -> dict[str, tuple[str, str]]:
    """Each fast net: its kind and what says so."""
    kinds, out = circuit.data["kinds"], {}

    def add(net: str, kind: str, why: str) -> None:
        if net not in out and not circuit.powered(net):
            out[net] = (kind, why)

    for name in declared:
        for net in (name, f"/{name.lstrip('/')}", name.lstrip("/")):
            if net in circuit.on:
                add(net, "declared", "interfaces.json names it")
                break
    signals = {n: last(n) for n in circuit.on if last(n)}
    for kind in ("usb", "serial"):
        pattern = kinds[kind]["pairs"]
        for pins in circuit.of.values():
            sides: dict[tuple[str, str], list[tuple[Pin, str]]] = {}
            for p in pins:
                for n in p.names:
                    found = {s for f in functions(n) if (s := side(f, pattern))}
                    if len(found) == 1 and all(side(f, pattern) for f in functions(n)):
                        sides.setdefault(found.pop(), []).append((p, n))
            for (stem, sign), these in sides.items():
                if (stem, "-" if sign == "+" else "+") in sides:
                    for p, n in these:
                        add(p.net, kind, f"{p.at} is named {plain(n)}")
        both = {s: n for n, own in signals.items() if (s := side(own, pattern))}
        for (stem, sign), net in both.items():
            if (stem, "-" if sign == "+" else "+") in both:
                add(net, kind, "its name and its partner's say so")
    for kind in ("clock", "data"):
        for net, pins in circuit.on.items():
            for p in pins:
                for n in p.names:
                    if functions(n) and all(named(f, kinds[kind]) for f in functions(n)):
                        add(net, kind, f"{p.at} is named {plain(n)}")
            if net in signals and named(signals[net], kinds[kind]):
                add(net, kind, "its name says so")
    for ref, pins in circuit.of.items():
        if (CRYSTAL.match(ref) or pins[0].library.startswith("Oscillator")) and not circuit.crystal(ref):
            for p in pins:
                if "output" in p.kinds or "tri_state" in p.kinds or circuit.is_a("output", p):
                    add(p.net, "oscillator", f"{p.at} is the output of an oscillator")
    for net, why in circuit.switches.items():
        out.setdefault(net, ("switch", why))
    for ref, pins in circuit.of.items():
        gates = [p for p in pins if circuit.is_a("gate", p)]
        others = {p.net for p in pins if p not in gates}
        if not TRANSISTOR.match(ref) or not gates or not others & set(circuit.switches):
            continue
        # The gate's current returns through the source. A source on the switching node or on a supply
        # (a high side) returns there, not in the ground plane: those gates are left aside.
        low = others & circuit.grounds or any(
            re.match(r"^R\d", q.ref) and circuit.across(q.ref, net) in circuit.grounds
            for net in others - set(circuit.switches)
            for q in circuit.on[net]
        )
        for p in gates if low else ():
            add(p.net, "gate", f"{p.at} is the gate of a transistor on a switching node")
    # Through a series part to the next part. A switching node ends at its inductor.
    queue = [n for n, (kind, _) in out.items() if kind != "switch"]
    while queue:
        net = queue.pop()
        for p in circuit.on.get(net, []):
            far = circuit.through(p.ref, net)
            if not far or far in out or circuit.rail(far):
                continue
            if any(not circuit.through(q.ref, far) and not IDLE.match(q.ref) for q in circuit.live(far)):
                add(far, out[net][0], f"{p.ref} joins it to {net}")
                queue.append(far)

    def judged(net: str) -> bool:
        if out[net][0] in ("declared", "switch"):
            return True
        if any(circuit.crystal(p.ref) for p in circuit.on.get(net, [])):
            return False
        return len({p.ref for p in circuit.live(net)}) > 1

    return {n: out[n] for n in sorted(out) if judged(n)}


# ---------------------------------------------------------------- the copper


class Outline:
    """1 filled polygon of a pour. A plane's outline has tens of thousands of edges, so they stand in
    squares of BAND: a point in a square no edge touches is as the whole square is, and any other is
    counted from the nearest such square to its right. The edges are sorted at the first look, when the
    board file's nodes are gone: a board of 45 MB would hold both in memory."""

    def __init__(self, polygon: list[tuple[float, float]]):
        self.polygon = polygon
        xs, ys = [p[0] for p in polygon], [p[1] for p in polygon]
        self.box = (min(xs), min(ys), max(xs), max(ys)) if polygon else (0.0, 0.0, 0.0, 0.0)
        self.squares: dict[tuple[int, int], list[tuple]] = {}
        self.bands: dict[int, list[tuple]] = {}
        self.rows: dict[int, list[float]] = {}

    def _sort(self) -> None:
        polygon, self.polygon = self.polygon, []
        for (x1, y1), (x2, y2) in zip(polygon, polygon[1:] + polygon[:1], strict=True):
            low, high, edge = min(y1, y2), max(y1, y2), (x1, y1, x2, y2)
            for band in range(int(low // BAND), int(high // BAND) + 1):
                ends = [x1, x2]
                if y1 != y2:
                    cut = [min(max(y, low), high) for y in (band * BAND, (band + 1) * BAND)]
                    ends = [x1 + (y - y1) * (x2 - x1) / (y2 - y1) for y in cut]
                    self.bands.setdefault(band, []).append(edge)
                for column in range(int((min(ends) - NEAR) // BAND), int((max(ends) + NEAR) // BAND) + 1):
                    self.squares.setdefault((column, band), []).append(edge)

    @staticmethod
    def _crossing(edge: tuple, y: float) -> float | None:
        """Where an edge crosses the height y, or None."""
        x1, y1, x2, y2 = edge
        return x1 + (y - y1) * (x2 - x1) / (y2 - y1) if (y1 > y) != (y2 > y) else None

    def holds(self, pt: tuple[float, float]) -> bool:
        x, y = pt
        if not (self.box[0] <= x <= self.box[2] and self.box[1] <= y <= self.box[3]):
            return False
        if self.polygon:
            self._sort()
        column, band = int(x // BAND), int(y // BAND)
        passed: set[tuple] = set()
        while (edges := self.squares.get((column, band))) is not None:
            passed.update(edges)
            column += 1
        if band not in self.rows:
            middle = (band + 0.5) * BAND
            crossed = (self._crossing(e, middle) for e in self.bands.get(band, ()))
            self.rows[band] = sorted(c for c in crossed if c is not None)
        row = self.rows[band]
        right = len(row) - bisect.bisect_right(row, (column + 0.5) * BAND)
        right += sum(1 for e in passed if (c := self._crossing(e, y)) is not None and c > x)
        return right % 2 == 1


class Fill:
    """The filled polygons of 1 net on 1 layer."""

    def __init__(self, polygons: list[list[tuple[float, float]]]):
        self.outlines = [Outline(p) for p in polygons]

    def holds(self, pt: tuple[float, float]) -> bool:
        return any(outline.holds(pt) for outline in self.outlines)


def arc(ground: list[bool]) -> int:
    """The longest unbroken stretch of a circle's rays that meet ground."""
    if all(ground):
        return len(ground)
    best = now = 0
    for held in ground + ground:
        now = now + 1 if held else 0
        best = max(best, now)
    return best


@dataclass
class Hole:
    net: str
    at: tuple[float, float]
    reach: float  # half its copper's greatest width
    layers: list[str]


@dataclass
class Run:
    """The copper of a net on 1 layer that hangs together: its tracks, or 1 pour."""

    layer: str
    lines: list[list[tuple[float, float]]]
    widths: list[float] = field(default_factory=list)  # of each line's track; none for a pour
    ends: list[tuple[float, float]] = field(default_factory=list)
    pour: bool = False
    good: list[str] = field(default_factory=list)  # the planes that lie under the whole of it


@dataclass
class Finding:
    status: str  # fail | not judged
    line: str


class Copper:
    def __init__(self, root: list, circuit: Circuit):
        self.board = boardrules.read_board(root)
        self.circuit = circuit
        fills: dict[tuple[str, str], list] = {}
        for z in self.board.zones:
            fills.setdefault((z.net, z.layer), []).extend(z.polygons)
        self.fills = {key: Fill(polys) for key, polys in fills.items()}
        self.margin: dict[str, float] = {}
        self.unfilled: list[tuple[str, str]] = []  # (net, layer) of a pour the file holds no fill of
        for zone in kicadgen.children(root, "zone"):
            if kicadgen.child(zone, "keepout") is not None:
                continue
            net = highspeed._text(zone, "net_name") or highspeed._text(zone, "net")
            named_ = kicadgen.child(zone, "layers") or kicadgen.child(zone, "layer")
            layers = [str(x) for x in kicadgen.atoms(named_)] if named_ else []
            if any(x in ("*.Cu", "F&B.Cu") for x in layers):
                layers = list(self.board.copper)
            pads, fill = kicadgen.child(zone, "connect_pads"), kicadgen.child(zone, "fill")
            clear = float(highspeed._text(pads, "clearance") or 0) if pads else 0.0
            clear = max(clear, float(highspeed._text(fill, "thermal_gap") or 0) if fill else 0.0)
            thick = float(highspeed._text(zone, "min_thickness") or 0)
            for layer in layers:
                self.margin[layer] = max(self.margin.get(layer, 0.0), clear + thick)
                if (net, layer) not in fills:
                    self.unfilled.append((net, layer))
        self.holes = [Hole(v.net, v.at, v.size / 2, v.layers) for v in self.board.vias]
        self.holes += [
            Hole(p.net, p.at, p.reach * math.sqrt(2), p.layers) for p in self.board.pads if len(p.layers) > 1
        ]
        self._hollow: dict[tuple, float] = {}
        # The holes by the squares of CELL mm their plane's hole can reach into.
        self.cells: dict[tuple[int, int], list[Hole]] = {}
        most = max(self.margin.values(), default=0.0) + STEP
        for hole in self.holes:
            r = (hole.reach + most) * SQUARE
            x, y = hole.at
            for i in range(int((x - r) // CELL), int((x + r) // CELL) + 1):
                for j in range(int((y - r) // CELL), int((y + r) // CELL) + 1):
                    self.cells.setdefault((i, j), []).append(hole)

    def near(self, hole: Hole) -> list[Hole]:
        """The holes whose plane's hole can meet this one's."""
        x, y = hole.at
        r = 2 * (hole.reach + max(self.margin.values(), default=0.0) + STEP)
        cells = (
            (i, j)
            for i in range(int((x - r) // CELL), int((x + r) // CELL) + 1)
            for j in range(int((y - r) // CELL), int((y + r) // CELL) + 1)
        )
        return list({id(h): h for c in cells for h in self.cells.get(c, ())}.values())

    def runs(self, net: str) -> list[Run]:
        out = []
        tracks = [t for t in self.board.tracks if t.net == net]
        for layer in self.board.copper:
            left = [t for t in tracks if t.layer == layer]
            while left:
                group = [left.pop()]
                for t in group:
                    near = [
                        o
                        for o in left
                        if highspeed._between(t.start, t.end, o.start, o.end)
                        <= (t.width + o.width) / 2 + NEAR
                    ]
                    group += near
                    left = [o for o in left if o not in near]
                lines, widths = [], [t.width for t in group]
                for t in group:
                    n = max(1, math.ceil(math.dist(t.start, t.end) / STEP))
                    (x1, y1), (x2, y2) = t.start, t.end
                    lines.append([(x1 + (x2 - x1) * i / n, y1 + (y2 - y1) * i / n) for i in range(n + 1)])
                out.append(Run(layer, lines, widths, [e for t in group for e in (t.start, t.end)]))
        for z in self.board.zones:
            if z.net == net:
                for poly in z.polygons:
                    own, xs, ys = Fill([poly]), [p[0] for p in poly], [p[1] for p in poly]
                    points = [
                        (min(xs) + i * GRID, min(ys) + j * GRID)
                        for j in range(int((max(ys) - min(ys)) / GRID) + 1)
                        for i in range(int((max(xs) - min(xs)) / GRID) + 1)
                    ]
                    inside = [p for p in points if own.holds(p)]
                    if inside:
                        ends = [h.at for h in self.holes if h.net == net and own.holds(h.at)]
                        out.append(Run(z.layer, [inside], [], ends, pour=True))
        return out

    def _round(self, hole: Hole, net: str, layer: str, own: bool) -> float:
        """How far the plane's hole round 1 via or pin goes, or 0 where the fill does not close round it
        alone: a slot, a split, or several holes run together. Round a hole of the net itself (`own`) a
        neighbour's hole may touch it, as `workcenter highspeed` takes it: the net leaves the layer there."""
        key = (hole.at, net, layer, own)
        if key not in self._hollow:
            fill, most = self.fills[net, layer], hole.reach + self.margin.get(layer, 0.0) + STEP
            rays = []
            for k in range(RAYS):
                a = 2 * math.pi * k / RAYS
                r = hole.reach / 2 if hole.net != net else 0.0  # no ground lies on another net's pad
                pt = (hole.at[0] + r * math.cos(a), hole.at[1] + r * math.sin(a))
                while r <= most * SQUARE and not fill.holds(pt):
                    r += STEP
                    pt = (hole.at[0] + r * math.cos(a), hole.at[1] + r * math.sin(a))
                if (
                    own
                    and r > most
                    and any(
                        math.dist(pt, h.at) <= h.reach + self.margin.get(layer, 0.0) + STEP
                        for h in self.cells.get((int(pt[0] // CELL), int(pt[1] // CELL)), ())
                        if h is not hole and layer in h.layers
                    )
                ):
                    r = most
                rays.append(r)
            if own:  # ground round half a turn or more, unbroken: a via in a split has 2 lesser arcs
                closed = arc([r <= most * SQUARE for r in rays]) * 2 >= RAYS
                rays = [min(r, most) for r in rays]
            else:
                closed = min(rays) <= most and max(rays) <= most * SQUARE
                if hole.net != net:  # a ground's own hole may hang on spokes, which end its rays early
                    closed = closed and max(rays) <= (min(rays) + STEP) * SQUARE
            self._hollow[key] = max(rays) if closed else 0.0
        return self._hollow[key]

    def under(self, pt: tuple[float, float], net: str, ground: str, layer: str) -> bool:
        """The ground's plane on `layer` lies under a point of `net`, or keeps 1 hole there: round a
        single via or pin, or round a pin or via of the net itself, where the net leaves the layer."""
        if self.fills[ground, layer].holds(pt):
            return True
        for hole in self.cells.get((int(pt[0] // CELL), int(pt[1] // CELL)), ()):
            if layer not in hole.layers or not hole.net:
                continue
            away = math.dist(pt, hole.at)
            if away > (hole.reach + self.margin.get(layer, 0.0) + STEP) * SQUARE:
                continue
            if away <= hole.reach and hole.net == net:
                return True
            if away <= self._round(hole, ground, layer, hole.net == net) + NEAR:
                return True
        return False


def _place(p: tuple[float, float]) -> str:
    return f"({p[0]:.2f}, {p[1]:.2f})"


def grazes(
    copper: Copper, net: str, ground: str, layer: str, line: list, bare: list, run: Run, n: int
) -> bool:
    """A gap no longer than the track is wide that is no break: the ground lies under 1 of the track's 2
    edges all along; or the gap is the seam where the holes of 2 vias touch, or where a neighbour's hole
    touches the one the net itself leaves the layer in. 3 holes and more in a row are a slot."""
    if run.pour:
        return False
    width = run.widths[n]
    (x1, y1), (x2, y2) = line[0], line[-1]
    size = math.dist(line[0], line[-1])
    if not size or math.dist(bare[0], bare[-1]) > width:
        return False
    dx, dy = -(y2 - y1) / size * width / 2, (x2 - x1) / size * width / 2
    fill = copper.fills[ground, layer]
    if any(all(fill.holds((x + s * dx, y + s * dy)) for x, y in bare) for s in (1, -1)):
        return True
    margin = copper.margin.get(layer, 0.0) + STEP
    cells = {(int(x // CELL), int(y // CELL)) for x, y in bare}
    holes = [
        h for c in cells for h in copper.cells.get(c, ()) if layer in h.layers and h.net and h.net != ground
    ]
    at = {id(h): h for h in holes if any(math.dist(p, h.at) <= h.reach + margin for p in bare)}
    if not at or any(all(math.dist(p, h.at) > h.reach + margin for h in at.values()) for p in bare):
        return False  # some of the gap is no via's hole: a split
    if any(h.net == net and math.dist(p, h.at) <= h.reach + margin + width for h in holes for p in bare):
        return True
    if len(at) > 2:
        return False
    row = list(at.values())
    return not any(
        id(o) not in at and layer in o.layers and o.net and o.net != ground and touch(fill, h, o, margin)
        for h in row
        for o in copper.near(h)
    )


def touch(fill: Fill, a: Hole, b: Hole, margin: float) -> bool:
    """The plane's holes round 2 vias run together: no ground on the line between their centres."""
    away = math.dist(a.at, b.at)
    if away > a.reach + b.reach + 2 * margin:
        return False
    steps = max(1, math.ceil(away / STEP))
    return not any(
        fill.holds((a.at[0] + (b.at[0] - a.at[0]) * i / steps, a.at[1] + (b.at[1] - a.at[1]) * i / steps))
        for i in range(steps + 1)
    )


def judge_run(
    copper: Copper, net: str, run: Run, grounds: set[str]
) -> tuple[str, float, tuple, tuple, int] | None:
    """None where 1 plane lies under the whole run; else, of the plane that comes nearest to it, the
    text, the length left bare, where the longest gap starts and ends, and how many gaps there are."""
    order = copper.board.copper
    best = None
    for step in (1, -1):
        seen: list[tuple[str, str]] = []  # the pours passed on the way, nearest first
        i = order.index(run.layer) + step
        while 0 <= i < len(order):
            layer = order[i]
            here = [key for key in copper.fills if key[1] == layer]
            for ground, _ in (k for k in here if k[0] in grounds):
                gaps: list[list[tuple[float, float]]] = []
                why = ""
                for n, line in enumerate(run.lines):
                    bare: list = []
                    for pt in line:
                        screen = next((k for k in seen if k[0] != net and copper.fills[k].holds(pt)), None)
                        if screen is None and copper.under(pt, net, ground, layer):
                            if bare and not grazes(copper, net, ground, layer, line, bare, run, n):
                                gaps.append(bare)
                            bare = []
                        else:
                            if screen:
                                why = f"the pour of {screen[0]} on {screen[1]} lies between them"
                            bare.append(pt)
                    if bare and not grazes(copper, net, ground, layer, line, bare, run, n):
                        gaps.append(bare)
                if not gaps:
                    run.good.append(layer)
                    continue
                if run.pour:
                    size = sum(len(g) for g in gaps) * GRID * GRID
                else:
                    size = sum(max(math.dist(g[0], g[-1]), STEP) for g in gaps)
                if best is None or size < best[1]:
                    longest = max(gaps, key=lambda g: math.dist(g[0], g[-1]))
                    text = f"the {ground} plane on {layer}" + (f" ({why})" if why else "")
                    best = (text, size, longest[0], longest[-1], len(gaps))
            seen += here
            i = -1 if layer in run.good else i + step  # no plane past a whole one is this run's
    if run.good:
        return None
    return best or ("", 0.0, run.lines[0][0], run.lines[0][-1], 1)


def judge(text: str, folder: Path, data: dict | None = None) -> tuple[dict, list[Finding]]:
    """The fast nets of a board, and what is wrong with their return paths."""
    data = data or rules()
    root = kicadgen.parse(text)
    declared: list[str] = []
    if (folder / highspeed_file()).is_file():
        for entry in highspeed.read_interfaces(folder):
            declared += [n for n in entry.get("nets", []) if isinstance(n, str)]
    circuit = Circuit(read_pins(root, folder), data)
    fast = fast_nets(circuit, declared)
    out = [
        Finding(
            "not judged",
            f"{CHECK} not judged: {ref}'s pins carry no names on the board or in the schematic, so whether "
            "it drives a clock or a fast bus is not known. Give its symbol the datasheet's pin names",
        )
        for ref in circuit.unnamed()
    ]
    if not fast:
        return fast, out
    copper = Copper(root, circuit)
    del root
    documents = data["documents"]

    def cite(limit: dict) -> str:
        return f"{documents[limit['document']]['number']}, {limit['where'].split(':')[0]}"

    for net, (kind, why) in fast.items():
        what = data["kinds"][kind]
        # The ground of the parts on the net: a plane of another ground does not carry its return.
        near = {p.ref for p in circuit.live(net)}
        for p in circuit.on[net]:
            far = circuit.through(p.ref, net)
            near |= {q.ref for q in circuit.on.get(far, []) if not circuit.rail(far)}
        own = {q.net for ref in near for q in circuit.of.get(ref, []) if q.net in circuit.grounds}
        grounds = own or circuit.grounds
        ends = ", ".join(dict.fromkeys(p.at for p in circuit.live(net)[:3]))
        head = f"{net} ({what['what']}: {why}; on {ends})"
        source = f"{cite(data['limits']['gap'])}; {cite(data['limits']['slot'])}"
        found = copper.runs(net)
        if found and not any(k[0] in grounds for k in copper.fills):
            waiting = sorted({ly for n, ly in copper.unfilled if n in grounds})
            if waiting:
                line = f"{head}: the ground pour on {', '.join(waiting)} is not filled in the board file"
                out.append(Finding("not judged", f"{CHECK} not judged: {line}. Fill the zones and save"))
                continue
        for run in found:
            bad = judge_run(copper, net, run, grounds)
            if bad is None:
                continue
            plane, size, a, b, count = bad
            if not plane:
                names = ", ".join(sorted(n.lstrip("/") for n in grounds)) or "ground"
                said = f"no plane of {names} lies above or below {run.layer}"
                fix = "Pour ground (d.zone) on the layer next to it, under its whole length"
            else:
                more = f", the longest of {count}" if count > 1 else ""
                amount = f"{size:.2f} mm2 of its pour" if run.pour else f"{size:.2f} mm of it"
                said = (
                    f"{amount} has no unbroken ground: {plane} is open "
                    f"from {_place(a)} to {_place(b)} mm{more}"
                )
                fix = FIX
            basis = f"{cite(what['basis'])}; {source}"
            out.append(
                Finding(
                    "fail",
                    f"{CHECK} gap: {head} on {run.layer}: {said}; limit: whole ground under all of it "
                    f"[{basis}]. {fix}",
                )
            )
        out += stitches(copper, net, head, found, grounds, data["limits"]["stitch"], cite)
    return fast, out


def stitches(
    copper: Copper, net: str, head: str, runs: list[Run], grounds: set[str], limit: dict, cite
) -> list:
    """A via or a through pin that takes the net from a run over 1 plane to a run over another."""
    out = []
    for hole in dict.fromkeys((h.at, h.reach) for h in copper.holes if h.net == net):
        at, reach = hole
        here = [r for r in runs if r.good and any(math.dist(e, at) <= reach + NEAR for e in r.ends)]
        for i, a in enumerate(here):
            for b in here[i + 1 :]:
                if a.layer == b.layer or set(a.good) & set(b.good):
                    continue
                joins = [
                    math.dist(h.at, at)
                    for h in copper.holes
                    if h.net in grounds and set(h.layers) & set(a.good) and set(h.layers) & set(b.good)
                ]
                near = min(joins, default=None)
                if near is not None and near <= limit["max"] + NEAR:
                    continue
                got = f"the nearest is {near:.2f} mm away" if near is not None else "the board has none"
                out.append(
                    Finding(
                        "fail",
                        f"{CHECK} via: {head}: at {_place(at)} mm it goes from {a.layer} over "
                        f"{'/'.join(a.good)} to {b.layer} over {'/'.join(b.good)} with no ground via beside "
                        f"it that joins the 2 planes: {got}; limit {limit['max']:g} mm "
                        f"[{cite(limit)}]. {STITCH}",
                    )
                )
    return out


def highspeed_file() -> str:
    return "interfaces.json"


def gate(project, out, strict: bool, cli) -> dict:
    """The DRC gate's part: red on a failure, and with --strict on what was not judged. `out` and `cli`
    are the gate's, as every check of tools/workcenter's DRC_CHECKS takes them; this one reads neither."""
    try:
        fast, found = judge(project.pcb.read_text(encoding="utf-8"), project.dir)
    except (ValueError, OSError) as exc:
        line = f"{CHECK} not run: {exc}"
        return {"red": True, "summary": f"{CHECK}: not run", "failures": [line], "warnings": []}
    fails = [f.line for f in found if f.status == "fail"]
    unjudged = [f.line for f in found if f.status != "fail"]
    return {
        "red": bool(fails) or (strict and bool(unjudged)),
        "summary": f"{CHECK} ({len(fast)} fast nets): {len(fails)} fail, {len(unjudged)} not judged"
        if fast or found
        else "",
        "nets": {net: list(why) for net, why in fast.items()},
        "failures": fails + (unjudged if strict else []),
        "warnings": [] if strict else unjudged,
    }
