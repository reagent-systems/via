#!/usr/bin/env python3
"""crystal_layout — a crystal placed, loaded and guarded as its own and the microcontroller's documents say.

The DRC gate runs it on every board (`gate`). A crystal is found from the board and the schematic, never
from a declaration: by its library, its symbol or its reference with a frequency, by its facts, or as the
part between the 2 oscillator pins of 1 IC. Of each crystal it holds: the 2 terminals on 2 nets that reach
1 IC; each wire no longer than a maker's figure; a capacitor from each terminal to 1 ground; no signal
under the crystal, between it and its capacitors or across its wires; a ground plane under it; each
capacitor's ground by itself; the load by C1 C2 / (C1 + C2) + Cs; the start margin and the drive level.
The numbers and their documents are in rules/crystal-layout.json. What the files cannot say (the board's
stray capacitance, a figure of an IC the rules do not hold) the project states in `crystals.json`; a figure
nobody states is `not judged`, and --strict fails on it. Standard library only.
"""

from __future__ import annotations

import json
import math
import re
from dataclasses import dataclass, field
from pathlib import Path

import boardrules
import kicadgen
import layoutrules
import ratings
from boardrules import Board, Finding, _p
from ratings import Refusal, si

# The documents this file cites, by their ids in rules/references/index.json (`workcenter references rules`).
CITES = {
    "ti-slaa322d": "equation 1, page 3; equation 2, page 4; equation 5, page 11",
    "st-an2867": "section 3.3, page 12; section 3.4, page 13; section 3.5.2, page 16",
}
RULES = Path(__file__).resolve().parent.parent / "rules" / "crystal-layout.json"
PROJECT_FILE = "crystals.json"
STEP = 0.1  # mm between the points a track, a wire or an area is read at
NEAR = 1e-3
SHOWN = 6  # the crossings a line names
EPS = 1e-9

LIBRARY_RE = re.compile(r"crystal(?!fontz)|resonator|xtal", re.IGNORECASE)  # CrystalFontz makes displays
REF_RE = re.compile(r"^(Y|X|XTAL|Q|QZ|CR)\d+$", re.IGNORECASE)
HERTZ_RE = re.compile(r"(?<![\w.])(\d+(?:\.\d+)?)\s*([kM])(?:Hz)?(?![\w.])", re.IGNORECASE)
MEGAHERTZ_RE = re.compile(r"(?<![\w.])\d+(?:\.\d+)?\s*[kM]Hz(?![\w.])|32[.k]768", re.IGNORECASE)
# The names makers give an oscillator's 2 pins: XIN and XOUT, OSC_IN and OSC_OUT, XTAL1 and XTAL2, XTAL_P
# and XTAL_N, XC1 and XC2, XTAL_32K_P and XTAL_32K_N, TOSC1 and TOSC2, XI and XO
PIN_RE = re.compile(
    r"(^|[/_])(X(32)?_?(IN|OUT)|XI|XO|XC[12]|XL[12]|E?XTAL\w*|T?OSC\w*|XCIN|XCOUT)($|[/_])", re.I
)
GROUND_PIN_RE = re.compile(r"^[ADPE]?(GND|VSS)\w*$|^(EP|EPAD|PAD)$", re.IGNORECASE)
TEST_RE = re.compile(r"testpoint|test_point|testpad", re.IGNORECASE)
MODULE_RE = re.compile(r"oscillator", re.IGNORECASE)
WHERE_RE = re.compile(
    r"\bpages? \d+|\bsection \d|\btable \d|\bfigure \d|\bmeasured\b|\bestimate", re.IGNORECASE
)

STATED = (
    "stray_farads",
    "internal_load_farads",
    "esr_most_ohms",
    "allowance_ohms",
    "gm_siemens",
    "gm_crit_most_siemens",
    "drive_watts",
)
START = ("esr_most_ohms", "allowance_ohms", "gm_siemens", "gm_crit_most_siemens")


@dataclass
class Land:
    """1 pad of a part: its number, net and copper, and its 4 corners on the board."""

    number: str
    net: str
    at: tuple[float, float]
    corners: list[tuple[float, float]]
    layers: list[str]
    name: str = ""  # its pin's name on the symbol
    kind: str = ""  # KiCad's electrical type of the pin


@dataclass
class Part:
    ref: str
    value: str = ""
    footprint: str = ""
    symbol: str = ""
    mpn: str = ""
    fitted: bool = True
    lands: list[Land] = field(default_factory=list)

    def nets(self) -> set[str]:
        return {p.net for p in self.lands if live(p.net)}

    def names(self) -> list[str]:
        return [n for n in (self.mpn, self.value, self.symbol.split(":")[-1]) if n]


@dataclass
class Side:
    """1 terminal of a crystal: its pad, the part in series with it (or None), the IC's pad it reaches."""

    land: Land
    ic: Part | None = None
    pin: Land | None = None
    series: Part | None = None
    nets: list[str] = field(default_factory=list)


def pf(farads: float) -> str:
    return f"{farads * 1e12:.3g} pF"


def live(net: str) -> bool:
    return bool(net) and not net.startswith("unconnected-")


# ---------------------------------------------------------------- what is read


def _text(node, key: str) -> str:
    found = kicadgen.child(node, key)
    return str(kicadgen.atoms(found)[0]) if found and kicadgen.atoms(found) else ""


def read_parts(text: str, board: Board) -> dict[str, Part]:
    """Every part of a .kicad_pcb with its pads as rectangles: boardrules.Pad keeps a radius alone."""
    parts: dict[str, Part] = {}
    pads = iter(board.pads)  # the same pads in the same order, their nets and layers read already
    for node in kicadgen.children(kicadgen.parse(text), "footprint"):
        props = {str(p[1]): str(p[2]) for p in kicadgen.children(node, "property")}
        attr = kicadgen.child(node, "attr")
        ref = props.get("Reference", "")
        part = parts.setdefault(ref, Part(ref, props.get("Value", ""), str(node[1]), "", _mpn(props)))
        if attr is not None and "dnp" in [str(a) for a in kicadgen.atoms(attr)]:
            part.fitted = False
        for pad in kicadgen.children(node, "pad"):
            known = next(pads)
            size = kicadgen.child(pad, "size")
            w, h = boardrules._xy(size) if size else (0.0, 0.0)
            at = kicadgen.atoms(kicadgen.child(pad, "at"))
            turn = math.radians(float(at[2]) if len(at) > 2 else 0.0)  # KiCad writes it with the part's
            cos, sin = math.cos(turn), math.sin(turn)
            corners = [
                (known.at[0] + x * cos + y * sin, known.at[1] - x * sin + y * cos)
                for x, y in ((-w / 2, -h / 2), (w / 2, -h / 2), (w / 2, h / 2), (-w / 2, h / 2))
            ]
            land = Land(str(pad[1]), known.net, known.at, corners, known.layers)
            land.name, land.kind = _text(pad, "pinfunction"), _text(pad, "pintype").partition("+")[0]
            part.lands.append(land)
    return parts


def _mpn(props: dict[str, str]) -> str:
    for key, value in props.items():
        if key.upper().replace(" ", "") in ("MPN", "MANUFACTURERPARTNUMBER", "PARTNUMBER"):
            return value.strip()
    return ""


def name_parts(parts: dict[str, Part], net: ratings.Netlist, mpns: dict[str, str]) -> None:
    """The schematic's symbol, pin names and part numbers put on the board's parts."""
    for ref, part in parts.items():
        found = net.parts.get(ref)
        if found is None:
            continue
        part.symbol = found.symbol
        part.mpn = mpns.get(ref) or _mpn(found.fields) or part.mpn
    for nodes in net.nets.values():
        for node in nodes:
            for land in parts[node.ref].lands if node.ref in parts else ():
                if land.number == node.pin:
                    land.name, land.kind = node.name, node.kind


def hertz_of(part: Part, facts: dict | None) -> float | None:
    if facts:
        return facts["hertz"]
    for text in (part.value, part.mpn):
        found = HERTZ_RE.search(text) or re.search(r"(32\.768)()", text)
        if found:
            return float(found.group(1)) * {"k": 1e3, "m": 1e6, "": 1e3}[found.group(2).lower()]
    return None


# ---------------------------------------------------------------- which parts are crystals


def _is(part: Part, letter: str, words: str) -> bool:
    """A resistor, a capacitor or an inductor: 2 nets at the most, and named so by its symbol, its
    footprint's library or its reference."""
    if len({p.number for p in part.lands if p.number}) != 2:
        return False
    symbol = part.symbol.split(":")[-1]
    return (
        re.match(rf"^{letter}(_|$)", symbol) is not None
        or re.match(words, part.footprint.split(":")[0], re.IGNORECASE) is not None
        or re.match(rf"^{letter}\d+$", part.ref) is not None
    )


def is_capacitor(part: Part) -> bool:
    return _is(part, "C", r"capacitor")


def series_kind(part: Part) -> str:
    if _is(part, "R", r"resistor"):
        return "R"
    return "L" if _is(part, "L", r"inductor") else ""


def between_pins(part: Part, parts: dict[str, Part]) -> bool:
    """The part stands across 2 pins of 1 IC that carry an oscillator's names, directly or through 1
    series part on a side."""
    if is_capacitor(part) or series_kind(part) or TEST_RE.search(part.footprint + part.symbol):
        return False
    nets = part.nets()
    if not 2 <= len(nets) <= 4 or len(part.lands) > 6:
        return False
    pins: dict[str, dict[str, set[str]]] = {}
    for ic in parts.values():
        if ic is part or len(ic.lands) < 5:
            continue
        for land in ic.lands:
            if live(land.net) and PIN_RE.search(land.name):
                pins.setdefault(ic.ref, {}).setdefault(land.net, set()).add(land.number)
    for held in pins.values():
        reached = {net for net in nets if net in held}
        for other in parts.values():
            if other is not part and series_kind(other) and len(other.nets()) == 2:
                a, b = sorted(other.nets())
                reached |= {x for x, y in ((a, b), (b, a)) if x in nets and y in held and y not in nets}
        if len(reached) >= 2:
            return True
    return False


def find(parts: dict[str, Part], facts: dict[str, dict]) -> list[Part]:
    """The crystals and resonators of the board. An oscillator module has a supply pin and is none."""
    out = []
    for part in parts.values():
        if not part.ref or not part.lands:
            continue
        if between_pins(part, parts):  # whatever its symbol says: a module drives 1 pin, not 2
            out.append(part)
            continue
        if any(p.kind == "power_in" and not GROUND_PIN_RE.match(p.name) for p in part.lands):
            continue
        known = facts.get(part.ref)
        named = bool(LIBRARY_RE.search(part.footprint) or LIBRARY_RE.search(part.symbol))
        timed = bool(REF_RE.match(part.ref) and MEGAHERTZ_RE.search(part.value + " " + part.mpn))
        module = MODULE_RE.search(part.footprint) or part.symbol.startswith("Oscillator:")
        connector = layoutrules.CONNECTOR_LIBRARY + layoutrules.CONNECTOR_LIBRARY_NAMES
        if part.footprint.startswith(connector) or len(part.lands) > 6:
            named = timed = False
        if (known is not None and known["kind"] == "crystal") or ((named or timed) and not module):
            out.append(part)
    return sorted(out, key=lambda p: layoutrules._natural(p.ref))


# ---------------------------------------------------------------- geometry


def _inside(xy: tuple[float, float], polygon: list[tuple[float, float]]) -> bool:
    return kicadgen._inside_polygon(*xy, polygon)


def _hull(points: list[tuple[float, float]]) -> list[tuple[float, float]]:
    points = sorted(set(points))
    if len(points) < 3:
        return points

    def half(seq):
        out: list[tuple[float, float]] = []
        for p in seq:
            while len(out) > 1 and (out[-1][0] - out[-2][0]) * (p[1] - out[-2][1]) <= (
                out[-1][1] - out[-2][1]
            ) * (p[0] - out[-2][0]):
                out.pop()
            out.append(p)
        return out[:-1]

    return half(points) + half(points[::-1])


def _to_segment(p, a, b) -> float:
    dx, dy = b[0] - a[0], b[1] - a[1]
    span = dx * dx + dy * dy
    t = 0.0 if span == 0 else max(0.0, min(1.0, ((p[0] - a[0]) * dx + (p[1] - a[1]) * dy) / span))
    return math.dist(p, (a[0] + t * dx, a[1] + t * dy))


def _edges(polygon):
    return zip(polygon, polygon[1:] + polygon[:1], strict=True)


def _gap(a: list[tuple[float, float]], b: list[tuple[float, float]]) -> float:
    """The gap between 2 convex outlines; 0 where they meet."""
    if any(_inside(p, b) for p in a) or any(_inside(p, a) for p in b):
        return 0.0
    if any(layoutrules._crossing(*x, *y) for x in _edges(a) for y in _edges(b)):
        return 0.0
    near = [_to_segment(p, *e) for p in a for e in _edges(b)] + [
        _to_segment(p, *e) for p in b for e in _edges(a)
    ]
    return min(near)


def _points(a: tuple[float, float], b: tuple[float, float]) -> list[tuple[float, float]]:
    n = max(1, math.ceil(math.dist(a, b) / STEP))
    return [(a[0] + (b[0] - a[0]) * k / n, a[1] + (b[1] - a[1]) * k / n) for k in range(n + 1)]


class Ground:
    """Where the ground pours lie: `on(layer, xy)`."""

    def __init__(self, board: Board, grounds: set[str], clearance: float = 0.0):
        self.board, self.clearance = board, clearance
        self.polygons: dict[str, list[tuple[tuple, list]]] = {}
        for zone in board.zones:
            if zone.net in grounds:
                for q in zone.polygons:
                    xs, ys = [p[0] for p in q], [p[1] for p in q]
                    self.polygons.setdefault(zone.layer, []).append(((min(xs), min(ys), max(xs), max(ys)), q))

    def on(self, layer: str, xy: tuple[float, float]) -> bool:
        return any(
            x0 <= xy[0] <= x1 and y0 <= xy[1] <= y1 and _inside(xy, q)
            for (x0, y0, x1, y1), q in self.polygons.get(layer, ())
        )

    def hole(self, xy: tuple[float, float]) -> bool:
        """The point lies in the ring a pour leaves round a drilled item: no gap of the plane."""
        keep = self.clearance + STEP
        return any(math.dist(xy, v.at) <= v.size / 2 + keep for v in self.board.vias) or any(
            len(p.layers) > 1 and math.dist(xy, p.at) <= p.reach + keep for p in self.board.pads
        )

    def meets(self, layer: str, corners: list[tuple[float, float]]) -> bool:
        """A pad's copper meets a pour of the layer, by a thermal spoke too."""
        middle = (sum(x for x, _ in corners) / 4, sum(y for _, y in corners) / 4)
        if self.on(layer, middle):
            return True
        x0, x1 = min(p[0] for p in corners), max(p[0] for p in corners)
        y0, y1 = min(p[1] for p in corners), max(p[1] for p in corners)
        for (a0, b0, a1, b1), q in self.polygons.get(layer, ()):
            if a0 > x1 or a1 < x0 or b0 > y1 or b1 < y0:
                continue
            for a, b in _edges(q):
                if (
                    max(a[0], b[0]) < x0
                    or min(a[0], b[0]) > x1
                    or max(a[1], b[1]) < y0
                    or min(a[1], b[1]) > y1
                ):
                    continue
                if _inside(a, corners) or any(layoutrules._crossing(a, b, *e) for e in _edges(corners)):
                    return True
        return False


# ---------------------------------------------------------------- the rules and what the project states


def read_rules(path: Path = RULES) -> dict:
    return json.loads(path.read_text(encoding="utf-8"))


def row_of(rules: dict, ic: Part | None, hertz: float | None) -> dict:
    """The rules' row of the IC's oscillator, {} for an IC the rules do not hold."""
    for row in rules["oscillators"] if ic else ():
        if any(re.match(row["match"], name, re.IGNORECASE) for name in ic.names()):
            low, high = row.get("hertz", (0, math.inf))
            if "hertz" not in row or (hertz is not None and low <= hertz <= high):
                return row
    return {}


def read_stated(folder: Path) -> dict[str, dict]:
    """crystals.json: {"Y1": {"stray_farads": {"value": 3e-12, "where": "..."}}}. {} with no file."""
    path = folder / PROJECT_FILE
    if not path.is_file():
        return {}
    data = ratings._json(path)
    if not isinstance(data, dict):
        raise Refusal(f"{PROJECT_FILE}: an object of reference: figures is asked")
    for ref, held in data.items():
        ratings._keys(f"{PROJECT_FILE}: {ref}", held, (), STATED)
        for key, entry in held.items():
            at = f"{PROJECT_FILE}: {ref}: {key}"
            ratings._keys(at, entry, ("value", "where"))
            ratings._number(f"{at}: value", entry["value"], 0, None, None)
            if key != "drive_watts" and entry["value"] == 0 and key != "stray_farads":
                raise Refusal(f"{at}: value: a number above 0 is asked")
            if not WHERE_RE.search(ratings._text(f"{at}: where", entry["where"])):
                raise Refusal(
                    f"{at}: where: name the document with its section or page, or say how it was `measured` "
                    "or that it is an `estimate`"
                )
    return data


def _measured(entry: dict) -> bool:
    return re.search(r"\bmeasured\b", entry["where"], re.IGNORECASE) is not None


# ---------------------------------------------------------------- the judgement of 1 crystal


@dataclass
class Board1:
    """What each check of 1 crystal reads."""

    board: Board
    parts: dict[str, Part]
    grounds: set[str]
    power: set[str]
    ground: Ground
    rules: dict


def grounds_of(parts: dict[str, Part], board: Board) -> set[str]:
    """The nets a pin named GND or VSS stands on, and those named so."""
    # GND, AGND, GNDA, VSS, VSSA; a signal called GND_SENSE is none
    out = {n for n in board.nets if live(n) and re.match(r"^\w?(GND|VSS)\w?$", n.rsplit("/", 1)[-1], re.I)}
    for part in parts.values():
        if len(part.lands) > 4:
            out |= {
                p.net
                for p in part.lands
                if live(p.net) and p.kind == "power_in" and GROUND_PIN_RE.match(p.name)
            }
    return out


def terminals(y: Part, known: dict | None, grounds: set[str]) -> tuple[list[Land], str]:
    """The crystal's 2 terminal pads, or a list of another length and why."""
    pads = known.get("terminals", {}).get("pads") if known else None
    if pads:
        found = [next((p for p in y.lands if p.number == n), None) for n in pads]
        for number, land in zip(pads, found, strict=True):
            if land is None or not live(land.net) or land.net in grounds:
                on = "is not on the footprint" if land is None else f"carries {land.net or 'no net'}"
                return [], (
                    f"{y.ref}.{number} is a terminal of the crystal and {on}: put the 2 clock nets on pads "
                    f"{pads[0]} and {pads[1]} [{known['source']['document']}, {known['terminals']['where']}]"
                )
        return found, "" if found[0].net != found[1].net else f"{y.ref}: both terminals are on {found[0].net}"
    by_net: dict[str, Land] = {}
    for land in y.lands:
        if live(land.net) and land.net not in grounds:
            by_net.setdefault(land.net, land)
    if len(by_net) == 2:
        return list(by_net.values()), ""
    if len(by_net) > 2:
        return [], "?"
    return (
        [],
        f"{y.ref}: {len(by_net)} of its pads carry a clock net ({', '.join(by_net) or 'none'}), and 2 must",
    )


def side_of(land: Land, y: Part, parts: dict[str, Part], pair: set[str]) -> Side:
    """The IC's pin a terminal reaches: on its own net, or behind 1 resistor or inductor in series."""
    side = Side(land, nets=[land.net])

    def pin_on(net: str) -> tuple[Part, Land] | None:
        found = [
            (p, pad)
            for p in parts.values()
            for pad in p.lands
            if pad.net == net and p is not y and len(p.lands) > 4 and not TEST_RE.search(p.footprint)
        ]
        # an oscillator's pin by its name first, then the part of most pins
        return max(found, key=lambda f: (bool(PIN_RE.search(f[1].name)), len(f[0].lands)), default=None)

    direct = pin_on(land.net)
    if direct:
        side.ic, side.pin = direct
        return side
    for part in parts.values():
        if series_kind(part) and land.net in part.nets() and part.fitted:
            other = next(iter(part.nets() - {land.net}), None)
            behind = pin_on(other) if other and other not in pair else None
            if behind:
                side.series, (side.ic, side.pin) = part, behind
                side.nets.append(other)
                return side
    return side


def _pad(board: Board, ref: str, number: str, net: str):
    return next(p for p in board.pads if (p.ref, p.number, p.net) == (ref, number, net))


class Judge:
    def __init__(self, b: Board1, y: Part, known: dict | None, stated: dict):
        self.b, self.y, self.known, self.stated = b, y, known, stated
        self.out: list[Finding] = []
        self.notes: list[str] = []
        self.copper: dict[str, layoutrules.Copper] = {}

    def fail(self, text: str, *rules: str | dict) -> None:
        cite = "; ".join(self.b.rules[r]["where"] if isinstance(r, str) else r["where"] for r in rules)
        self.out.append(Finding("fail", f"crystal {text}", cite))

    def open(self, text: str) -> None:
        self.out.append(Finding("not judged", f"crystal {text}"))

    def run(self) -> tuple[list[Finding], list[str]]:
        y = self.y
        self.hertz = hertz_of(y, self.known)
        ends, why = terminals(y, self.known, self.b.grounds)
        if why == "?":
            self.open(
                f"{y.ref}: more than 2 nets on its pads: which 2 are its terminals is not known; write its "
                f"facts with `terminals` into library/facts"
            )
            return self.out, self.notes
        if len(ends) != 2 or why:
            self.fail(why)
            return self.out, self.notes
        pair = {e.net for e in ends}
        self.sides = [side_of(e, y, self.b.parts, pair) for e in ends]
        self.ic = next((s.ic for s in self.sides if s.ic), None)
        self.row = row_of(self.b.rules, self.ic, self.hertz)
        self.clock = {n for s in self.sides for n in s.nets}
        self.caps = [self.capacitors(s) for s in self.sides]
        lost = [s for s in self.sides if s.ic is None]
        for s in lost:
            self.fail(
                f"{y.ref}.{s.land.number} {s.land.net}: reaches no pin of an IC: join it to the oscillator's "
                "pin, directly or through 1 series part",
                "load",
            )
        if not lost and self.sides[0].ic is not self.sides[1].ic:
            a, c = self.sides
            self.fail(
                f"{y.ref}: its terminals reach 2 ICs, {a.ic.ref} and {c.ic.ref}: join both to 1", "load"
            )
        self.wires()
        self.area()
        self.plane()
        self.returns()
        self.maker()
        self.load()
        self.start()
        self.drive()
        return self.out, self.notes

    # -------------------------------------------------------- the wires

    def net_copper(self, net: str) -> layoutrules.Copper:
        if net not in self.copper:
            self.copper[net] = layoutrules.Copper(self.b.board, net)
        return self.copper[net]

    def run_mm(self, net: str, a: tuple[Part, Land], c: tuple[Part, Land]) -> float | None:
        copper = self.net_copper(net)
        dist, _ = copper.reach(copper.node(_pad(self.b.board, a[0].ref, a[1].number, net)))
        return dist.get(copper.node(_pad(self.b.board, c[0].ref, c[1].number, net)))

    def wires(self) -> None:
        most = self.b.rules["wire_most_mm"]
        said = []
        for s, caps in zip(self.sides, self.caps, strict=True):
            own = (self.y, s.land)
            at = f"{self.y.ref}.{s.land.number} {s.land.net}"
            if s.pin:
                if s.series:
                    near = next(p for p in s.series.lands if p.net == s.nets[0])
                    far = next(p for p in s.series.lands if p.net == s.nets[1])
                    legs = [
                        self.run_mm(s.nets[0], own, (s.series, near)),
                        self.run_mm(s.nets[1], (s.series, far), (s.ic, s.pin)),
                    ]
                else:
                    legs = [self.run_mm(s.nets[0], own, (s.ic, s.pin))]
                to = f"{s.ic.ref}.{s.pin.number}" + (f" through {s.series.ref}" if s.series else "")
                self.length(at, to, legs, most, said)
            for cap, land in caps:
                self.length(
                    at, f"{cap.ref}.{land.number}", [self.run_mm(s.land.net, own, (cap, land))], most, []
                )
            for part in self.b.parts.values():
                for land in part.lands:
                    if land.net in s.nets and TEST_RE.search(part.footprint + " " + part.symbol):
                        self.fail(
                            f"{part.ref}.{land.number} {land.net} {_p(land.at)}: a test point on the "
                            "crystal's "
                            f"wire: take {part.ref} off the net",
                            "wires",
                        )
        if said:
            self.notes.append(f"crystal {self.y.ref}: wires {', '.join(said)}")

    def length(self, at: str, to: str, legs: list, most: dict, said: list[str]) -> None:
        if any(leg is None for leg in legs):
            self.open(f"{at}: no copper joins it to {to}, so its wire's length is not judged: route it")
            return
        mm = sum(legs)
        said.append(f"{at} to {to} {mm:.3g} mm")
        if mm > most["value"] + NEAR:
            self.fail(
                f"{at}: {mm:.3g} mm of wire to {to}, limit {most['value']:g} mm: move them together and "
                "route again",
                "wire_most_mm",
            )

    # -------------------------------------------------------- what runs under it

    def area(self) -> None:
        """No signal under the crystal, between it and its capacitors, or across its wires. A layer
        behind a ground pour, seen from the crystal, is shielded."""
        b, board = self.b, self.b.board
        layer = self.sides[0].land.layers[0]
        corners = [c for p in self.y.lands for c in p.corners]
        corners += [c for caps in self.caps for cap, _ in caps for p in cap.lands for c in p.corners]
        hull = _hull(corners)
        x0, x1 = min(p[0] for p in hull), max(p[0] for p in hull)
        y0, y1 = min(p[1] for p in hull), max(p[1] for p in hull)
        wires = [t for t in board.tracks if t.net in self.clock]
        for t in wires:
            x0, x1 = min(x0, t.start[0], t.end[0]), max(x1, t.start[0], t.end[0])
            y0, y1 = min(y0, t.start[1], t.end[1]), max(y1, t.start[1], t.end[1])
        # the net that joins the crystal's own case pads, where its maker lets them float, is no signal
        others = [p.nets() for p in b.parts.values() if p is not self.y]
        own = {n for n in self.y.nets() if not any(n in nets for nets in others)}
        quiet = self.clock | b.grounds | b.power | own

        def shielded(other: str, source: str, xy) -> bool:
            i, j = sorted((board.copper.index(source), board.copper.index(other)))
            between = [ly for ly in board.copper[i + 1 : j] if b.ground.polygons.get(ly)]
            return any(b.ground.on(ly, xy) for ly in between) or (bool(between) and b.ground.hole(xy))

        hits: dict[tuple[str, str, str, str], tuple[float, float]] = {}
        for t in board.tracks:
            if t.net in quiet or not live(t.net):
                continue
            if (
                max(t.start[0], t.end[0]) < x0 - 1
                or min(t.start[0], t.end[0]) > x1 + 1
                or max(t.start[1], t.end[1]) < y0 - 1
                or min(t.start[1], t.end[1]) > y1 + 1
            ):
                continue
            for xy in _points(t.start, t.end):
                if _inside(xy, hull) and not shielded(t.layer, layer, xy):
                    hits.setdefault(("under", t.net, t.layer, ""), xy)
                    break
                over = next(
                    (
                        w
                        for w in wires
                        if w.layer != t.layer
                        and _to_segment(xy, w.start, w.end) < (w.width + t.width) / 2
                        and not shielded(t.layer, w.layer, xy)
                    ),
                    None,
                )
                if over:
                    hits.setdefault(("across", t.net, t.layer, f"over {over.net} on {over.layer}"), xy)
                    break
        for v in board.vias:
            if v.net not in quiet and live(v.net) and _inside(v.at, hull):
                hits.setdefault(("under", v.net, "a via", ""), v.at)
        for how, fix in (("under", "round the crystal and its capacitors"), ("across", "round its wires")):
            found = [
                f"{net} on {on}{f' ({wire})' if wire else ''} at {_p((round(xy[0], 3), round(xy[1], 3)))}"
                for (kind, net, on, wire), xy in sorted(hits.items())
                if kind == how
            ]
            if found:
                where = "under it or between it and its capacitors" if how == "under" else "across its wires"
                more = f" and {len(found) - SHOWN} more" if len(found) > SHOWN else ""
                self.fail(
                    f"{self.y.ref}: signals run {where}: {', '.join(found[:SHOWN])}{more}: route them "
                    f"{fix}, or "
                    "on a layer behind a ground plane",
                    "under",
                    "wires",
                )

    def plane(self) -> None:
        """A ground pour on another layer under the whole of the crystal's pads."""
        if "own_ground" in self.row:
            self.notes.append(
                f"crystal {self.y.ref}: the ground under it is not held: {self.row['own_ground']['where']}"
            )
            return
        b = self.b
        layer = self.sides[0].land.layers[0]
        others = [ly for ly in b.board.copper if ly != layer]
        hull = _hull([c for p in self.y.lands for c in p.corners])
        xs, ys = [p[0] for p in hull], [p[1] for p in hull]
        bare = None
        drawn = any(b.ground.polygons.get(ly) for ly in others)
        for i in range(int((max(xs) - min(xs)) / (2 * STEP)) + 1):
            for j in range(int((max(ys) - min(ys)) / (2 * STEP)) + 1):
                xy = (min(xs) + 2 * STEP * i, min(ys) + 2 * STEP * j)
                if bare is None and _inside(xy, hull) and not any(b.ground.on(ly, xy) for ly in others):
                    bare = None if drawn and b.ground.hole(xy) else xy
        if bare:
            how = "the ground pour under it has a gap" if drawn else "no ground pour lies under it"
            self.fail(
                f"{self.y.ref}: {how}, at {_p(bare)}: pour ground on another layer under the whole "
                "crystal and "
                "keep every track out of it",
                "ground_under",
            )

    def returns(self) -> None:
        """Each load capacitor's ground pad reaches the ground pour by copper no other part's ground
        pad stands on, and within the wires' own length."""
        b = self.b
        most = b.rules["wire_most_mm"]["value"]
        own = {
            self.y.ref,
            *(c.ref for caps in self.caps for c, _ in caps),
            *(s.ic.ref for s in self.sides if s.ic),
        }
        for caps in self.caps:
            for cap, _ in caps:
                pad = next(p for p in cap.lands if p.net in b.grounds)
                if not any(b.ground.polygons.values()):
                    continue  # plane() failed on it already
                if any(b.ground.meets(ly, pad.corners) for ly in pad.layers):
                    continue
                part = self.nearby(pad.net, pad.at, most)
                copper = layoutrules.Copper(part, pad.net)
                start = copper.node(_pad(part, cap.ref, pad.number, pad.net))
                if start in copper.pours:
                    continue
                dist, prev = copper.reach(start)
                pours = [n for n in copper.pours if dist.get(n, math.inf) <= most]
                if not pours:
                    self.fail(
                        f"{cap.ref}.{pad.number} {pad.net} {_p(pad.at)}: no ground pour within {most:g} "
                        "mm of "
                        "track: put a via to the ground plane at the pad",
                        "ground_return",
                        "wire_most_mm",
                    )
                    continue
                path = copper.path(prev, min(pours, key=lambda n: dist[n]))
                met = [p for n, *_ in path[1:-1] for p in copper.pads.get(n, []) if p.ref not in own]
                if met:
                    self.fail(
                        f"{cap.ref}.{pad.number} {pad.net} {_p(pad.at)}: its ground runs through "
                        f"{met[0].ref}.{met[0].number} before it reaches the ground pour: put a via to the "
                        "ground plane at the pad",
                        "ground_return",
                    )

    def nearby(self, net: str, at: tuple[float, float], reach: float) -> Board:
        """The board's copper of `net` near a place: a ground net whole is thousands of joins."""
        b = self.b.board
        return Board(
            b.thickness, b.copper, b.cu_um, b.stated_stackup, None, "",
            [t for t in b.tracks if t.net == net and _to_segment(at, t.start, t.end) <= reach],
            [v for v in b.vias if v.net == net and math.dist(at, v.at) <= reach],
            [p for p in b.pads if p.net == net and math.dist(at, p.at) <= reach],
            [z for z in b.zones if z.net == net],
        )  # fmt: skip

    # -------------------------------------------------------- what the IC's maker asks

    def maker(self) -> None:
        row, y = self.row, self.y
        if "no_via" in row:
            for v in self.b.board.vias:
                if v.net in self.clock:
                    self.fail(f"{y.ref}: a via on {v.net} at {_p(v.at)}: route it on 1 layer", row["no_via"])
        if "gap_least_mm" in row:
            outline = _hull([c for p in y.lands for c in p.corners])
            for s in self.sides:
                gap = _gap(outline, s.pin.corners) if s.pin else math.inf
                if gap < row["gap_least_mm"]["value"] - NEAR:
                    self.fail(
                        f"{y.ref}: its pads stand {gap:.3g} mm from {s.ic.ref}.{s.pin.number}, limit "
                        f"{row['gap_least_mm']['value']:g} mm: move the crystal away",
                        row["gap_least_mm"],
                    )
        if "series" in row:
            asked = row["series"]
            named = [
                s for s in self.sides if s.pin and re.search(rf"(^|[/_]){asked['pin']}($|[/_])", s.pin.name)
            ]
            side = named[0] if named else next((s for s in self.sides if s.series), self.sides[1])
            words = " or ".join({"R": "resistor", "L": "inductor"}[k] for k in asked["kinds"])
            if side.series is None or series_kind(side.series) not in asked["kinds"]:
                pin = f"{side.ic.ref}.{side.pin.number} {side.pin.name}" if side.pin else side.land.net
                self.fail(
                    f"{y.ref}: no {words} in series between {pin} and {y.ref}.{side.land.number}: put "
                    + (f"{si(asked['ohms'], 'ohm')} there" if "ohms" in asked else "1 there"),
                    asked,
                )
            elif "ohms" in asked and "drive_watts" not in self.stated:
                ohms = ratings.part_value(side.series.value)
                if ohms is None:
                    self.open(f"{side.series.ref}: its Value `{side.series.value}` is no resistance")
                elif abs(ohms - asked["ohms"]) > EPS * asked["ohms"]:
                    self.fail(
                        f"{side.series.ref} is {si(ohms, 'ohm')}, and {asked['pin']} asks "
                        f"{si(asked['ohms'], 'ohm')}: change it, or state the measured `drive_watts` of "
                        f"{y.ref} in {PROJECT_FILE}",
                        asked,
                    )

    # -------------------------------------------------------- the load

    def capacitors(self, side: Side) -> list[tuple[Part, Land]]:
        """The capacitors from the terminal's net to a ground, fitted ones alone (all of them where the
        crystal itself is not fitted)."""
        return [
            (part, land)
            for part in self.b.parts.values()
            if is_capacitor(part) and (part.fitted or not self.y.fitted)
            for land in part.lands
            if land.net == side.land.net and any(p.net in self.b.grounds for p in part.lands)
        ]

    def load(self) -> None:
        y, b = self.y, self.b
        inside = self.stated.get("internal_load_farads")
        count = [len(c) for c in self.caps]
        series = 0.0
        if not any(count) and inside:
            series = inside["value"]
            self.notes.append(f"crystal {y.ref}: load inside the IC, {pf(series)} [{inside['where']}]")
        elif 0 in count:
            for s, held in zip(self.sides, self.caps, strict=True):
                if not held:
                    unfitted = [
                        p.ref for p in b.parts.values()
                        if is_capacitor(p) and not p.fitted and s.land.net in p.nets()
                    ]  # fmt: skip
                    but = f" ({', '.join(unfitted)} is marked DNP)" if unfitted else ""
                    self.fail(
                        f"{y.ref}.{s.land.number} {s.land.net}: no load capacitor to ground{but}: put 1 "
                        "on each "
                        f"terminal, or state the IC's own as `internal_load_farads` in {PROJECT_FILE}",
                        "load",
                    )
            return
        else:
            on = [{p.net for c, _ in held for p in c.lands if p.net in b.grounds} for held in self.caps]
            if not on[0] & on[1]:
                self.fail(
                    f"{y.ref}: its load capacitors stand on 2 grounds, "
                    f"{', '.join(sorted(on[0] | on[1]))}: put "
                    "both on the oscillator's ground",
                    "ground_return",
                )
            sums = []
            for held in self.caps:
                values = [ratings.part_value(c.value) for c, _ in held]
                if None in values or 0 in values:
                    bad = next(c for (c, _), v in zip(held, values, strict=True) if not v)
                    self.open(
                        f"{y.ref}: the Value `{bad.value}` of {bad.ref} is no capacitance: write 1, as 15p"
                    )
                    return
                sums.append(sum(values))
            if inside:
                sums = [c + 2 * inside["value"] for c in sums]
            series = sums[0] * sums[1] / (sums[0] + sums[1])
        self.series_farads = series
        asked = self.known.get("farads_load") if self.known else None
        if asked is None:
            self.open(
                f"{y.ref}: its load of {pf(series)} beside the board's stray is not judged: no facts of "
                "kind `crystal` name it: write its datasheet's `farads_load`, `ohms_esr`, "
                "`farads_shunt` and "
                "`watts_drive` into library/facts, and its part number into parts.csv"
            )
            return
        stray = self.stray()
        off = b.rules["load_off_most"]
        if stray is None:
            if series > asked * (1 + off["value"]):
                self.fail(
                    f"{y.ref}: its capacitors alone load it with {pf(series)}, over its {pf(asked)}: "
                    "take smaller ones",
                    "load",
                )
                return
            self.open(
                f"{y.ref}: its load is judged only with the stray capacitance of the pins and the tracks: "
                f"state `stray_farads` in {PROJECT_FILE} (its capacitors give {pf(series)} of "
                f"{pf(asked)}, so {pf(asked - series)} would fit)"
            )
            return
        got = series + stray
        if abs(got - asked) > off["value"] * asked * (1 + EPS):
            each = 2 * (asked - stray)
            fix = f"2 of {pf(each)} would fit" if each > 0 else "the stray alone is over it"
            self.fail(
                f"{y.ref}: its load is {pf(series)} + {pf(stray)} of stray = {pf(got)}, and it "
                f"asks {pf(asked)}, {off['value'] * 100:g} % off at the most: change the load "
                f"capacitors, {fix}",
                "load",
                "load_off_most",
            )

    def stray(self) -> float | None:
        """Cs, in farads: the project's figure, held to what the IC's maker states, or the maker's."""
        own, row = self.stated.get("stray_farads"), self.row
        maker, least = row.get("stray_farads"), row.get("stray_least_farads")
        if own is None:
            return maker["value"] if maker else None
        if maker and not _measured(own) and abs(own["value"] - maker["value"]) > EPS * maker["value"]:
            self.fail(
                f"{self.y.ref}: {PROJECT_FILE} states {pf(own['value'])} of stray and the maker "
                f"{pf(maker['value'])}: take the maker's, or measure it and say `measured`",
                maker,
            )
            return maker["value"]
        if least and own["value"] < least["value"] * (1 - EPS):
            self.fail(
                f"{self.y.ref}: {PROJECT_FILE} states {pf(own['value'])} of stray, and the pins alone hold "
                f"{pf(least['value'])}: add the tracks' to the pins'",
                least,
            )
            return least["value"]
        self.notes.append(
            f"crystal {self.y.ref}: stray {pf(own['value'])}, as {PROJECT_FILE} states: {own['where']}"
        )
        return own["value"]

    # -------------------------------------------------------- the start margin and the drive level

    def start(self) -> None:
        y, b, known = self.y, self.b, self.known
        if known is None:
            return  # load() asked for the facts
        esr, cl = known["ohms_esr"], known["farads_load"]
        c0 = known.get("farads_shunt_max", known.get("farads_shunt"))
        low = known["hertz"] < b.rules["safety"]["low_below_hz"]
        rules = {**{k: self.stated[k] for k in START if k in self.stated}}
        for key in ("esr_most_ohms",):
            if key in self.row:
                rules[key] = self.row[key]  # the maker's own figure stands over the project's
        rows = self.row.get("allowance")
        if rows:
            at = next((r for r in rows["rows"] if abs(r[0] - cl) <= EPS * cl), None)
            rules.pop("allowance_ohms", None)
            if at:
                rules["allowance_ohms"] = {"value": at[1], "where": rows["where"]}
        if not rules:
            self.open(
                f"{y.ref}: whether {self.ic.ref if self.ic else 'the oscillator'} starts it is not "
                "judged: state 1 "
                f"of {', '.join(f'`{k}`' for k in START)} from the IC's datasheet in {PROJECT_FILE}"
            )
            return
        if "esr_most_ohms" in rules and esr > rules["esr_most_ohms"]["value"] * (1 + EPS):
            self.fail(
                f"{y.ref}: its ESR is {si(esr, 'ohm')}, limit "
                f"{si(rules['esr_most_ohms']['value'], 'ohm')}: take a "
                "crystal of lower ESR",
                rules["esr_most_ohms"],
            )
        if not {"allowance_ohms", "gm_siemens", "gm_crit_most_siemens"} & set(rules):
            return
        if c0 is None:
            self.open(f"{y.ref}: its facts give no `farads_shunt`, which its start margin takes: add it")
            return
        if "allowance_ohms" in rules:
            loaded = esr * (1 + c0 / cl) ** 2  # SLAA322D equation 1, page 3
            factor = rules["allowance_ohms"]["value"] / loaded  # SLAA322D equation 5, page 11
            least = b.rules["safety"]["low_frequency" if low else "high_frequency"]
            if factor < least * (1 - EPS):
                self.fail(
                    f"{y.ref}: the oscillation allowance {si(rules['allowance_ohms']['value'], 'ohm')} is "
                    f"{factor:.3g} times its loaded ESR of {si(loaded, 'ohm')}, limit {least:g}: take a "
                    "crystal of "
                    "lower ESR",
                    "safety",
                    rules["allowance_ohms"],
                )
        added = [s.series for s in self.sides if s.series and series_kind(s.series) == "R"]
        ohms = esr + sum(ratings.part_value(r.value) or 0.0 for r in added)  # AN2867 section 3.5.3, page 16
        needed = (
            4 * ohms * (2 * math.pi * known["hertz"]) ** 2 * (c0 + cl) ** 2
        )  # AN2867 section 3.4, page 13
        for key, share in (("gm_siemens", b.rules["gain"]["value"]), ("gm_crit_most_siemens", 1)):
            if key in rules and rules[key]["value"] < share * needed * (1 - EPS):
                self.fail(
                    f"{y.ref}: it needs a gm of {si(needed, 'A/V')}, and the oscillator's "
                    f"{si(rules[key]['value'], 'A/V')} "
                    f"is {rules[key]['value'] / needed:.3g} times that, limit {share:g}: take a crystal "
                    "of lower "
                    "ESR or load",
                    "gain",
                    rules[key],
                )

    def drive(self) -> None:
        y, known, own = self.y, self.known, self.stated.get("drive_watts")
        if known is None:
            return
        most = known.get("watts_drive")
        if own is not None and most is not None:
            if own["value"] > most * (1 + EPS):
                self.fail(
                    f"{y.ref}: driven with {si(own['value'], 'W')}, limit {si(most, 'W')} "
                    f"({known['source']['document']}): put a larger resistor in series",
                    "drive",
                )
            return
        if most is None:
            self.open(f"{y.ref}: its facts give no `watts_drive`: add its datasheet's greatest drive level")
        elif "ohms" in self.row.get("series", {}):
            return  # the maker's series resistor sets it, and maker() held it
        elif "drive_not_stated" in self.row:
            self.notes.append(
                f"crystal {y.ref}: the drive level is held by nothing: {self.row['drive_not_stated']}; "
                "measure it on "
                f"the built board, {si(most, 'W')} at the most [{self.b.rules['drive']['where']}]"
            )
        else:
            self.open(
                f"{y.ref}: its drive level is not judged: state `drive_watts` in {PROJECT_FILE}, from "
                "the IC's "
                f"datasheet or measured by AN2867 section 3.5.2, page 16; {si(most, 'W')} at the most"
            )


# ---------------------------------------------------------------- the run


def judge(
    board: Board,
    parts: dict[str, Part],
    facts: dict[str, dict],
    stated: dict[str, dict],
    rules: dict | None = None,
    clearance: float = 0.0,
) -> tuple[list[str], list[Finding], list[str]]:
    """The crystals' references, the findings and the notes. `clearance` is the widest a pour keeps."""
    crystals = find(parts, facts)
    grounds = grounds_of(parts, board)
    power = {p.net for part in parts.values() for p in part.lands if p.kind == "power_in" and live(p.net)}
    b = Board1(board, parts, grounds, power, Ground(board, grounds, clearance), rules or read_rules())
    findings: list[Finding] = []
    notes: list[str] = []
    refs = [y.ref for y in crystals]
    for ref in stated:
        if ref not in refs:
            findings.append(
                Finding("fail", f"crystal {ref}: {PROJECT_FILE} names it, and it is no crystal of the board")
            )
    for y in crystals:
        known = facts.get(y.ref)
        known = known if known and known["kind"] == "crystal" else None
        found, said = Judge(b, y, known, stated.get(y.ref, {})).run()
        findings += found
        notes += said
    return refs, findings, notes


def worth_reading(texts: list[str]) -> bool:
    """A board or a schematic that may hold a crystal: 1 word of its library, its value or its pins."""
    words = re.compile(
        r"crystal|resonator|xtal|oscillat|\d\s*[kM]Hz|\bT?OSC|\"X(IN|OUT|I|O|C1|L1|CIN)\b|32[.k]768", re.I
    )
    return any(words.search(t) for t in texts)


def read(project, out: Path, cli) -> tuple[Board, dict[str, Part], dict[str, dict], float] | None:
    import simneeds

    text = project.pcb.read_text(encoding="utf-8")
    texts, _ = simneeds.schematic_texts(project.sch) if project.sch else ([], [])
    library = ratings.find_facts(project.dir)
    stated = (project.dir / PROJECT_FILE).is_file()
    if not worth_reading([text, *texts]) and not stated:
        return None
    board = boardrules.read_board(text)  # KiCad's DRC has just read the same file
    parts = read_parts(text, board)
    clearance = max(
        (float(c) for c in re.findall(r"\(connect_pads[^()]*\(clearance ([\d.]+)\)", text)), default=0.0
    )
    facts: dict[str, dict] = {}
    if project.sch:
        folder = out / "crystal-layout"
        folder.mkdir(parents=True, exist_ok=True)
        net, stderr = ratings.export_netlist(project, folder, cli)
        if net is None:
            raise RuntimeError(f"kicad-cli wrote no netlist: {stderr[-300:]}")
        rows = project.dir / "parts.csv"
        mpns = ratings.part_numbers(net, ratings.parts_rows([rows], cli) if rows.is_file() else [])
        name_parts(parts, net, mpns)
    if library and find(parts, {}):
        held = ratings.read_facts(library)
        for ref, part in parts.items():
            as_drawn = ratings.Part(ref, part.value, part.footprint, part.symbol, True)
            found = ratings.facts_of(held, as_drawn, part.mpn)
            if found is not None:
                facts[ref] = found.data
    return board, parts, facts, clearance


def gate(project, out: Path, strict: bool, cli) -> dict:
    """The DRC gate's part: red on a failure, and with --strict on what was not judged. A board with no
    crystal has no summary."""
    try:
        held = read(project, out, cli)
        if held is None:
            return {"red": False, "summary": "", "failures": [], "warnings": [], "notes": []}
        refs, findings, notes = judge(*held[:3], read_stated(project.dir), clearance=held[3])
    except (ValueError, OSError, RuntimeError) as exc:
        why = [f"crystal layout: not run: {exc}"]
        return {
            "red": True,
            "summary": "crystal layout: not run",
            "failures": why,
            "warnings": [],
            "notes": [],
        }
    fails = [f.line for f in findings if f.status == "fail"]
    unjudged = [f.line for f in findings if f.status != "fail"]
    said = f"crystal layout ({', '.join(refs)}): {len(fails)} fail, {len(unjudged)} not judged"
    return {
        "red": bool(fails) or (strict and bool(unjudged)),
        "summary": said if refs or findings else "",
        "failures": fails + (unjudged if strict else []),
        "warnings": [] if strict else unjudged,
        "notes": notes,
    }
