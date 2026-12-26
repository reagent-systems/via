#!/usr/bin/env python3
"""currentpaths — every power path's copper, vias, connector contacts and return held to its current.

`workcenter copper` and the ECSS pack judge the nets a project names. A supply on a net copper.json names
is left to `workcenter copper`, which holds that net's real copper: 1 fault prints 1 line, and that check
owns it (tests/boards/fail-copper-neck). On every other net this check finds the paths itself:
it reads the board's nets, the electrical type and name of each pad's pin, the parts between 2 nets that
pass a current (a fuse, a ferrite, an inductor, a diode, a transistor's channel, a resistor under 1 ohm),
and the parts' facts, and follows each supply from its source to every load and back over the ground.

The current of each load comes from its part's facts (`amps` of a supply pin), from ratings.json, or from
`power.json`, under "current-paths"; a path with a load no file states is `not judged`, by name, never passed.

The copper of a path is a graph: tracks cut where copper meets them, via barrels, pads, and each pour as
a grid whose links are the exact length of copper on each cell's side. The path holds when a flow of the
loads' currents fits it (max-flow, min-cut): the least cut is the narrowest place, across every track,
via and pour that shares the current. A cell's side is never shorter than the copper it cuts, and
parallel ways share the current as well as they can, so the copper of a `fail` is never read narrower
than it is. The limits are `rules/copper/current-paths.json`'s, each with its document. Standard library only.
"""

from __future__ import annotations

import fnmatch
import json
import math
import re
from collections import deque
from dataclasses import dataclass, field
from pathlib import Path

import boardrules
import kicadgen
import layoutrules
import powerfile
import ratings
from ratings import Refusal

# The documents this file cites, by their ids in rules/references/index.json (`workcenter references rules`).
CITES = {
    "pcbway-trace-width": "FORMULA: the current of a conductor's section, and the rise of 10 C",
    "ti-slva959b": "section 3.1, table 3-1, page 12: the current of 1 via",
    "samtec-tsw": "page 1: the current of 1 pin of a 2.54 mm header",
    "ecss-q-st-70-12c-rev1": "13.8.2l, page 119: 500 V, the most a net of no stated voltage is taken at",
}
RULES = Path(__file__).resolve().parents[1] / "rules" / "copper" / "current-paths.json"
CHECK = "current-paths"
PROJECT_FILE = powerfile.label(CHECK)  # as a line names the place: power.json under "current-paths"
MIL = 0.0254
EPS = 1e-9
CELLS = 10000  # cells a pour's grid holds at the most; a pour of 1 net on 1 layer has 1 grid
FINEST = 0.1  # mm: the least side of a cell
CUTS = 12  # places found on 1 path before the search ends; places of 1 kind are 1 line
ROUNDS = 40  # least cuts looked at for 1 path at 1 current
SHOWN = 25  # not-judged lines the gate prints; the count names them all

# ---------------------------------------------------------------- the limits


@dataclass
class Limits:
    data: dict

    def cite(self, *kinds: str) -> str:
        out = []
        for kind in kinds:
            doc = self.data["documents"][self.data[kind]["document"]]
            name = f"{doc['maker']} {doc.get('number', '')}".strip()
            where = f"{name}, {self.data[kind]['where']}, {doc['url']}, read {doc['read']}"
            out.append(where)
        return "; ".join(out)

    def area(self, amps: float) -> float:
        """The section of an outer layer's copper, mm2, that carries `amps`."""
        c = self.data["copper"]
        return (amps / (c["k_outer"] * c["rise_c"] ** c["b"])) ** (1 / c["c"]) * MIL**2

    def amps(self, area: float) -> float:
        c = self.data["copper"]
        return c["k_outer"] * c["rise_c"] ** c["b"] * (area / MIL**2) ** c["c"]

    def contact(self, footprint: str) -> tuple[float, str] | None:
        """What 1 contact of a footprint's connector carries by its maker, and where it stands."""
        for row in self.data["contacts"]:
            if fnmatch.fnmatchcase(footprint, row["footprint"]):
                doc = self.data["documents"][row["document"]]
                return row[
                    "amps"
                ], f"{doc['maker']} {doc['number']}, {row['where']}, {doc['url']}, read {doc['read']}"
        return None

    def inner(self) -> float:
        """What 1 mm2 of an inner layer counts as, in mm2 of an outer one."""
        c = self.data["copper"]
        return (c["k_inner"] / c["k_outer"]) ** (1 / c["c"])

    def via(self, drill: float) -> tuple[float, float]:
        """(the current the table gives a via of this hole, the most it can be). Between 2 rows the lower
        row holds. Over the last row the table is silent: the last row's current is the least, and the most
        is in proportion to the hole, as its wall's section is. Under the first row: 0, and that row's."""
        rows = self.data["via"]["rows"]
        mil = drill / MIL
        if mil < rows[0][0] - 0.15:
            return 0.0, rows[0][1]
        if mil > rows[-1][0] + 0.15:
            return rows[-1][1], rows[-1][1] * mil / rows[-1][0]
        # 0.3 mm is 11.8 mil and 0.2 mm 7.9: a metric drill is the row it is sold as
        return (next(a for d, a in reversed(rows) if mil >= d - 0.3),) * 2


def read_limits(path: Path = RULES) -> Limits:
    return Limits(json.loads(path.read_text(encoding="utf-8")))


# ---------------------------------------------------------------- the parts


@dataclass
class Pin:
    ref: str
    number: str
    net: str
    kind: str  # KiCad's electrical type: power_in, power_out, passive, ...
    name: str
    at: tuple[float, float]
    size: tuple[float, float]
    turn: float  # degrees, the board's
    layers: list[str]
    drill: float
    outlines: list[list[tuple[float, float]]] = field(default_factory=list)  # a custom pad's own copper

    @property
    def label(self) -> str:
        return f"{self.ref}.{self.number}" + (f" ({self.name})" if self.name else "")

    def holds(self, x: float, y: float, more: float = 0.0) -> bool:
        dx, dy, r = x - self.at[0], y - self.at[1], math.radians(self.turn)
        u, v = dx * math.cos(r) - dy * math.sin(r), dx * math.sin(r) + dy * math.cos(r)
        if abs(u) <= self.size[0] / 2 + more and abs(v) <= self.size[1] / 2 + more:
            return True
        return any(kicadgen._inside_polygon(x, y, o) for o in self.outlines)

    def box(self) -> tuple[float, float, float, float]:
        reach = math.hypot(*self.size) / 2
        xs = [self.at[0] - reach, self.at[0] + reach] + [p[0] for o in self.outlines for p in o]
        ys = [self.at[1] - reach, self.at[1] + reach] + [p[1] for o in self.outlines for p in o]
        return min(xs), min(ys), max(xs), max(ys)


@dataclass
class Comp:
    ref: str
    value: str
    footprint: str
    symbol: str = ""
    dnp: bool = False
    pins: list[Pin] = field(default_factory=list)
    facts: ratings.Facts | None = None

    def part(self) -> ratings.Part:
        return ratings.Part(
            self.ref, self.value, self.footprint, self.symbol, True, {}, {p.number: p.net for p in self.pins}
        )

    def nets(self) -> list[str]:
        return list(dict.fromkeys(p.net for p in self.pins if p.net))


def _one(node, head: str, default: str = "") -> str:
    found = kicadgen.child(node, head)
    a = kicadgen.atoms(found) if found else []
    return str(a[0]) if a else default


def read_parts(root, board: boardrules.Board) -> dict[str, Comp]:
    """Each footprint with its pads: place, turn, size, net, and the pin's type and name as KiCad writes
    them beside the net."""
    ids = {}
    for node in kicadgen.children(root, "net"):
        a = kicadgen.atoms(node)
        if len(a) >= 2:
            ids[str(a[0])] = str(a[1])
    comps: dict[str, Comp] = {}
    for n, fp in enumerate(kicadgen.children(root, "footprint")):
        props = {str(p[1]): str(p[2]) for p in kicadgen.children(fp, "property") if len(p) > 2}
        fx, fy, *rot = (float(v) for v in kicadgen.atoms(kicadgen.child(fp, "at")))
        r = math.radians(rot[0] if rot else 0.0)
        ref = props.get("Reference") or f"(footprint {n + 1})"
        attrs = [str(a) for a in kicadgen.atoms(kicadgen.child(fp, "attr") or ["attr"])]
        comp = comps.setdefault(ref, Comp(ref, props.get("Value", ""), str(fp[1]), dnp="dnp" in attrs))
        comp.symbol = comp.symbol or _one(fp, "path").rsplit("/", 1)[-1]  # the symbol's uuid, until named
        for pad in kicadgen.children(fp, "pad"):
            net_node = kicadgen.child(pad, "net")
            a = kicadgen.atoms(net_node) if net_node else []
            quoted = [x for x in a if isinstance(x, kicadgen.Q)]
            net = str(quoted[0]) if quoted else ids.get(str(a[0]), "") if a else ""
            if not net:
                continue
            px, py, *turn = (float(v) for v in kicadgen.atoms(kicadgen.child(pad, "at")))
            at = (fx + px * math.cos(r) + py * math.sin(r), fy - px * math.sin(r) + py * math.cos(r))
            names = [str(x) for x in kicadgen.atoms(kicadgen.child(pad, "layers") or ["layers"])]
            on = (
                list(board.copper)
                if any(x in ("*.Cu", "F&B.Cu") for x in names)
                else [x for x in board.copper if x in names]
            )
            size = kicadgen.child(pad, "size")
            drill = [x for x in kicadgen.atoms(kicadgen.child(pad, "drill") or ["drill"]) if str(x) != "oval"]
            number, name = str(pad[1]), _one(pad, "pinfunction")
            spin = math.radians(turn[0] if turn else 0.0)
            outlines = []
            for prim in kicadgen.children(kicadgen.child(pad, "primitives") or ["primitives"], "gr_poly"):
                pts = [boardrules._xy(p) for p in kicadgen.children(kicadgen.child(prim, "pts"), "xy")]
                outlines.append(
                    [
                        (
                            at[0] + x * math.cos(spin) + y * math.sin(spin),
                            at[1] - x * math.sin(spin) + y * math.cos(spin),
                        )
                        for x, y in pts
                    ]
                )
            comp.pins.append(
                Pin(
                    ref,
                    number,
                    net,
                    _one(pad, "pintype").partition("+")[0],
                    name.removesuffix(f"_{number}"),
                    at,
                    boardrules._xy(size) if size else (0.0, 0.0),
                    turn[0] if turn else 0.0,
                    on,
                    float(drill[0]) if drill else 0.0,
                    outlines,
                )
            )
    return {ref: c for ref, c in comps.items() if c.pins}


def read_symbols(folder: Path, comps: dict[str, Comp]) -> set[str]:
    """Names each part's symbol from the schematics beside the board, and gives the nets a power symbol
    names (its Value). A board with no schematic keeps its parts without a symbol."""
    symbols: dict[str, str] = {}
    supplies: set[str] = set()
    for path in sorted(folder.glob("*.kicad_sch")):
        root = kicadgen.parse(path.read_text(encoding="utf-8"))
        power = {
            str(s[1])
            for s in kicadgen.children(kicadgen.child(root, "lib_symbols") or ["lib_symbols"], "symbol")
            if kicadgen.child(s, "power")
        }
        for sym in kicadgen.children(root, "symbol"):
            lib = _one(sym, "lib_id")
            symbols[_one(sym, "uuid")] = lib
            if lib in power and not lib.endswith(":PWR_FLAG"):
                supplies |= {
                    str(p[2]) for p in kicadgen.children(sym, "property") if str(p[1]) == "Value" and p[2]
                }
    for comp in comps.values():
        comp.symbol = symbols.get(comp.symbol, "")
    return supplies


def is_source_connector(comp: Comp) -> bool:
    """A part a supply comes in by, whatever its reference: a battery or its holder, a USB receptacle,
    a barrel jack, by KiCad's own library and footprint names."""
    library, _, name = comp.footprint.partition(":")
    symbol = comp.symbol.partition(":")[2]
    return (
        library in ("Battery", "Connector_USB", "Connector_BarrelJack")
        or symbol.startswith(("Battery", "Barrel_Jack", "USB_"))
        or "BarrelJack" in name
        or bool(re.match(r"^BT\d+$", comp.ref))
    )


def is_connector(comp: Comp) -> bool:
    if comp.facts is not None:
        return comp.facts.kind == "connector"
    symbol = comp.symbol.partition(":")
    if symbol[2].startswith("TestPoint") or comp.footprint.startswith("TestPoint"):
        return False  # KiCad keeps its test point's symbol among the connectors
    return (
        is_source_connector(comp)
        or symbol[0].startswith("Connector")
        or comp.footprint.startswith(("Connector", "TerminalBlock"))
        or bool(layoutrules.CONNECTOR_RE.match(comp.ref) and not comp.ref.startswith("X"))
    )


# What a part is, by KiCad's symbol first, then its footprint's library, then its reference's letters:
# a renamed part, or one from another library, is still found by 1 of the 3.
SYMBOLS = {
    "wire": re.compile(
        r"^(Fuse|Polyfuse|Ferrite\w*|L(_\w+)?|Inductor\w*|NetTie\w*|\w*Jumper_\w*(Bridged|Closed)\w*|SW_\w+)$"
    ),
    "diode": re.compile(r"^(D|D_\w+|LED\w*)$"),
    "transistor": re.compile(r"^(Q_\w+)$"),
    "resistor": re.compile(r"^R(_\w+)?$"),
    "capacitor": re.compile(r"^C(_\w+)?$"),
    "quiet": re.compile(r"^(TestPoint\w*|MountingHole\w*|Crystal\w*|Fiducial)$"),
}
LIBRARIES = {
    "wire": ("Fuse", "Inductor", "NetTie", "Button_Switch"),
    "diode": ("Diode", "LED"),
    "resistor": ("Resistor",),
    "capacitor": ("Capacitor",),
    "quiet": ("TestPoint", "MountingHole", "Crystal", "Fiducial"),
}
LETTERS = {
    "wire": ("F", "FB", "L", "NT", "SW", "PTC"),
    "diode": ("D", "CR", "LED"),
    "transistor": ("Q", "M"),
    "resistor": ("R", "RS", "RN", "RSH"),
    "capacitor": ("C",),
    "quiet": ("TP", "H", "MH", "Y", "FID"),
}
FACT_KINDS = {
    "fuse": "wire",
    "ferrite": "wire",
    "inductor": "wire",
    "link": "wire",
    "switch": "wire",
    "diode": "diode",
    "transistor": "transistor",
    "resistor": "resistor",
    "capacitor": "capacitor",
    "testpoint": "quiet",
    "mechanical": "quiet",
    "crystal": "quiet",
    "ic": "ic",
    "connector": "connector",
}


def kind_of(comp: Comp) -> str:
    if comp.facts is not None:
        return FACT_KINDS.get(comp.facts.kind.partition(".")[0], "ic")
    if is_connector(comp):
        return "connector"
    name = comp.symbol.partition(":")[2]
    if name:
        for kind, pattern in SYMBOLS.items():
            if pattern.match(name):
                return kind
        if comp.symbol.startswith("Jumper:"):
            return "open"  # a jumper as it is drawn: open, or set by hand
    library = comp.footprint.partition(":")[0]
    for kind, starts in LIBRARIES.items():
        if library.startswith(starts):
            return kind
    letters = re.match(r"[A-Za-z]*", comp.ref).group(0).upper()
    if any(p.kind in ("power_in", "power_out") for p in comp.pins):
        return "ic"
    return next((kind for kind, names in LETTERS.items() if letters in names), "ic")


def ohms_of(comp: Comp) -> float | None:
    if comp.facts is not None and comp.facts.kind == "resistor":
        return ratings.value_of(comp.facts, comp.part())
    return ratings.part_value(comp.value)


CLAMP = re.compile(r"^D_(Zener|TVS)\w*$")  # KiCad's own symbols of a clamp
CHANNEL = {"D": "d", "S": "s", "C": "d", "E": "s", "DRAIN": "d", "SOURCE": "s"}


def passes(comp: Comp) -> list[tuple[str, str, bool]]:
    """The pairs of nets a current passes between inside this part: (net, net, one way from the first)."""
    if comp.dnp:
        return []
    kind, nets = kind_of(comp), comp.nets()
    if kind == "diode" and (
        comp.facts.kind == "diode.clamp"
        if comp.facts is not None
        else CLAMP.match(comp.symbol.partition(":")[2])
    ):
        return []  # a Zener or a TVS conducts in a fault alone: what stands behind it is no load
    if comp.facts is not None and kind in ("diode", "transistor"):
        model = ratings.model_of(comp.facts, comp.part())
        at = {p.number: p.net for p in comp.pins}
        return [(at[a], at[b], way) for a, b, way in model.passes if at.get(a) and at.get(b)]
    if kind == "wire":
        return [(nets[0], nets[1], False)] if len(nets) == 2 else []
    if kind == "resistor":  # a link, or a shunt, with its 2 sense pads where it has them
        ohms = ohms_of(comp)
        return [(nets[0], n, False) for n in nets[1:]] if ohms is not None and ohms < 1 else []
    if kind == "diode":
        ends = {"A": None, "K": None}
        for p in comp.pins:
            if p.name in ends:
                ends[p.name] = p.net
        if not all(ends.values()):  # KiCad's own footprints of 2 pads: 1 is the cathode, 2 the anode
            by = {p.number: p.net for p in comp.pins}
            ends = {"K": by.get("1"), "A": by.get("2")} if len(nets) == 2 else ends
        return [(ends["A"], ends["K"], True)] if all(ends.values()) else []
    if kind == "transistor":
        at: dict[str, str] = {}
        for p in comp.pins:
            end = CHANNEL.get(p.name.upper())
            if end:
                at.setdefault(end, p.net)
        return [(at["d"], at["s"], False)] if len(at) == 2 else []
    return []


# ---------------------------------------------------------------- the project's statements


@dataclass
class Stated:
    amps: dict[str, float] = field(default_factory=dict)  # `U3.1`, `J2.1` or a whole part, `R5`
    contacts: dict[str, tuple[float, str]] = field(
        default_factory=dict
    )  # `J1` -> (amps of 1 contact, where it is stated and its source)
    sources: dict[str, str] = field(default_factory=dict)  # a connector a supply comes in by -> the words
    # The same, as another check's part of power.json says it: it settles which end of a supply feeds it,
    # and makes no supply of a connector's other nets.
    ways_in: dict[str, str] = field(default_factory=dict)
    volts: dict[str, ratings.Span] = field(default_factory=dict)
    # The nets copper.json names: `workcenter copper` holds their real copper to a voltage drop and a
    # current density, so a supply on one of them is that check's, and this one says nothing of it.
    elsewhere: set[str] = field(default_factory=set)


def read_stated(folder: Path, board: boardrules.Board, comps: dict[str, Comp]) -> Stated:
    """The currents of ratings.json and of power.json, and the contacts' ratings and the sources
    power.json names. Refuses a name the board lacks, and 2 numbers for 1 pin."""
    out = Stated()
    if (folder / "ratings.json").is_file():
        project = ratings.read_project(folder / "ratings.json", boardrules.netlist(board))
        out.amps, out.volts = dict(project.amps), dict(project.nets)
    if (folder / "copper.json").is_file():
        named = ratings._json(folder / "copper.json").get("nets")
        out.elsewhere = set(named) if isinstance(named, dict) else set()
    whole = powerfile.read(folder)
    data = ratings._keys(PROJECT_FILE, whole.get(CHECK, {}), (), ("currents", "contacts", "sources"))

    def comp_of(where: str, ref: str) -> Comp:
        if ref not in comps:
            raise Refusal(f"{where}: the board has no such part on a net")
        return comps[ref]

    for key, raw in ratings._object(f"{PROJECT_FILE}: currents", data.get("currents", {}), "pin").items():
        where = f"{PROJECT_FILE}: currents: {key}"
        entry = ratings._keys(where, raw, ("amps", "source"))
        ratings._text(f"{where}: source", entry["source"])
        ref, _, number = key.partition(".")
        comp = comp_of(where, ref)
        if number and number not in {p.number for p in comp.pins}:
            raise Refusal(f"{where}: {ref} has no pin {number} on a net")
        amps = ratings._number(f"{where}: amps", entry["amps"], 0)
        if key in out.amps and abs(out.amps[key] - amps) > EPS:
            raise Refusal(
                f"{where}: {amps:g} A here and {out.amps[key]:g} A in ratings.json: state it 1 time"
            )
        pins = [p for p in comp.pins if p.number == number] if number else comp.pins
        if amps == 0 and any(p.kind == "power_in" and not GROUND_RE.match(p.name) for p in pins):
            raise Refusal(
                f"{where}: 0 A, and the pin is a supply input: state its datasheet's supply current"
            )
        out.amps[key] = amps
    for ref, raw in ratings._object(f"{PROJECT_FILE}: contacts", data.get("contacts", {}), "part").items():
        where = f"{PROJECT_FILE}: contacts: {ref}"
        entry = ratings._keys(where, raw, ("amps", "source"))
        comp_of(where, ref)
        out.contacts[ref] = (
            ratings._number(f"{where}: amps", entry["amps"], above=0),
            f"{where}: " + ratings._text(f"{where}: source", entry["source"]),
        )
    for ref, raw in ratings._object(f"{PROJECT_FILE}: sources", data.get("sources", {}), "part").items():
        comp_of(f"{PROJECT_FILE}: sources: {ref}", ref)
        out.sources[ref] = ratings._text(f"{PROJECT_FILE}: sources: {ref}", raw)
    _stated_elsewhere(whole, comps, out)
    return out


def _stated_elsewhere(whole: dict, comps: dict[str, Comp], out: Stated) -> None:
    """What another check's part of power.json already says of a connector is not asked for a 2nd time: a
    way in input-protection names under `entries`, and a cell battery-safety names under `cells`, is a
    source here, and `carries` of an entry is what 1 contact of that connector carries. Each of those 2
    checks holds its own part to the board; a part that is not as its check reads it is passed over here.
    2 different numbers for 1 connector are refused."""
    entries = whole.get("input-protection", {}).get("entries", {})
    cells = whole.get("battery-safety", {}).get("cells", {})
    for ref, raw in entries.items() if isinstance(entries, dict) else ():
        if ref not in comps or not isinstance(raw, dict):
            continue
        at = f"{powerfile.label('input-protection')}: entries: {ref}"
        out.ways_in.setdefault(ref, f"{at}: {raw.get('why', '')}")
        carries = raw.get("carries")
        amps = carries.get("amps") if isinstance(carries, dict) else None
        if not isinstance(amps, (int, float)) or isinstance(amps, bool) or amps <= 0:
            continue
        if ref in out.contacts and abs(out.contacts[ref][0] - amps) > EPS:
            raise Refusal(
                f"{PROJECT_FILE}: contacts: {ref}: {out.contacts[ref][0]:g} A here and {amps:g} A under "
                f"`carries` in {at}: state it 1 time"
            )
        out.contacts.setdefault(ref, (float(amps), f"{at}: carries: {carries.get('document', '')}"))
    for ref in cells if isinstance(cells, dict) else ():
        if ref in comps:
            out.ways_in.setdefault(ref, f"{powerfile.label('battery-safety')}: cells: {ref}")


# ---------------------------------------------------------------- the copper as a graph


class Flow:
    """A graph whose links carry a current: copper (a section, mm2 of an outer layer), a via's barrel
    (amps) or a join of no limit. `solve` sends what is asked from the roots to the loads (Dinic)."""

    def __init__(self) -> None:
        self.head: list[list[int]] = []
        self.to: list[int] = []
        self.kind: list[str] = []  # copper, via, join
        self.size: list[float] = []
        self.one_way: list[bool] = []
        self.what: list[tuple | None] = []
        self.least: list[float] = []  # a via: what the table gives it, under `size` where it gives a range

    def node(self) -> int:
        self.head.append([])
        return len(self.head) - 1

    def link(self, a: int, b: int, kind: str, size: float = math.inf, what=None, one_way=False) -> None:
        if a == b:
            return
        self.head[a].append(len(self.to))
        self.to.append(b)
        self.head[b].append(len(self.to))
        self.to.append(a)
        for x in (self.kind, self.kind):
            x.append(kind)
        self.size += [size, size]
        low = what[3] if kind == "via" and what else size
        self.least += [low, low]
        self.one_way += [False, one_way]
        self.what += [what, what]


@dataclass
class Cut:
    amps: float  # the current the cut carries
    holds: float  # what its copper carries
    pieces: list[tuple]  # what of each link cut
    lost: list[int]  # the loads on its far side


def max_flow(n: int, head, to, cap, s: int, t: int) -> set[int]:
    """Pushes all a flow can, and gives the nodes the source still reaches: its side of the least cut."""
    while True:
        level = [-1] * n
        level[s] = 0
        queue = deque([s])
        while queue:
            u = queue.popleft()
            if 0 <= level[t] <= level[u] + 1:
                break
            for e in head[u]:
                if cap[e] > 1e-9 and level[to[e]] < 0:
                    level[to[e]] = level[u] + 1
                    queue.append(to[e])
        if level[t] < 0:
            return {i for i in range(n) if level[i] >= 0}
        turn = [0] * n
        path: list[int] = []
        u = s
        while True:
            if u == t:
                push = min(cap[e] for e in path)
                back = 0
                for e in path:
                    cap[e] -= push
                    cap[e ^ 1] += push
                for k, e in enumerate(path):
                    if cap[e] <= 1e-9:
                        back = k
                        break
                u = to[path[back] ^ 1]
                del path[back:]
                continue
            while turn[u] < len(head[u]):
                e = head[u][turn[u]]
                if cap[e] > 1e-9 and level[to[e]] == level[u] + 1:
                    break
                turn[u] += 1
            else:
                if u == s:
                    break
                e = path.pop()
                u = to[e ^ 1]
                turn[u] += 1
                continue
            path.append(e)
            u = to[e]


def judge_flow(
    g: Flow, roots: list[int], loads: list[tuple[int, float]], limits: Limits, least: bool = False
) -> tuple[list[Cut], bool | None]:
    """The cuts between the roots and the loads that carry less than the loads beyond them take, and
    whether every load is joined to a root; None when the cuts that hold were too many to look at. `least`
    takes each via at the least its table gives. A conductor's current rises with its section to the power c
    < 1, so the section a current asks is convex in it: at the slope of the whole current, copper that
    fits the flow fits it at every cut. A cut that does not is judged on its own current, and set aside
    when it holds; the lesser currents' slopes are tried in turn, so that a neck on 1 branch is found."""
    loads = [(n, a) for n, a in loads if a > EPS]
    total = sum(a for _, a in loads)
    sizes, settled = g.least if least else g.size, True
    if not loads or not roots:
        return [], bool(roots)
    n = len(g.head) + 2
    s, t = n - 2, n - 1
    out: list[Cut] = []
    wider: dict[int, float] = {}
    least = min(a for _, a in loads)
    levels = [total]
    while levels[-1] > least * 1.01 and len(levels) < 7:
        levels.append(max(levels[-1] / 2, least))
    for level in levels:
        slope = level / limits.area(level)
        for _ in range(ROUNDS):
            head = [list(h) for h in g.head] + [[], []]
            to = list(g.to)
            cap = []
            for e in range(len(g.to)):
                size = sizes[e] * slope if g.kind[e] == "copper" else sizes[e]
                cap.append(0.0 if g.one_way[e] else min(size * wider.get(e // 2, 1.0), 1e6))

            def tie(a, b, c, head=head, to=to, cap=cap):
                head[a].append(len(to))
                to.append(b)
                cap.append(c)
                head[b].append(len(to))
                to.append(a)
                cap.append(0.0)

            for r in roots:
                tie(s, r, 1e6)
            for node, amps in loads:
                tie(node, t, amps)
            near = max_flow(n, head, to, cap, s, t)
            far = [k for k, (node, _) in enumerate(loads) if node not in near]
            carried = sum(loads[k][1] for k in far)
            if not far:
                break
            links = {e // 2: e for u in near if u < n - 2 for e in g.head[u] if g.to[e] not in near}
            links = {k: e for k, e in links.items() if not g.one_way[e]}
            if not links:
                return out, False
            section = sum(sizes[e] for e in links.values() if g.kind[e] == "copper")
            barrels = sum(sizes[e] for e in links.values() if g.kind[e] == "via")
            if any(g.kind[e] == "join" for e in links.values()):
                break  # a join is cut by rounding alone
            holds = barrels + carried * section / limits.area(carried)  # the share of each, in amps
            cut = [g.what[e] for e in links.values()]
            more = 1.001 * max(carried / max(holds, 1e-6), carried / max(barrels + section * slope, 1e-6), 1)
            if holds < carried * (1 - 1e-6):
                # a band of a pour is as narrow at each cell along it: its first neck stands for its layer
                poured = {g.what[e][1] for e in links.values() if g.what[e][0] == "pour"}
                links |= {} if not poured else {
                    e // 2: links.get(e // 2, e)
                    for e in range(0, len(g.to), 2)
                    if g.what[e] and g.what[e][0] == "pour" and g.what[e][1] in poured
                }  # fmt: skip
            for k in links:
                wider[k] = wider.get(k, 1.0) * more
            if holds < carried * (1 - 1e-6):
                if not barrels:
                    holds = limits.amps(section)
                out.append(Cut(carried, holds, cut, far))
                if len(out) >= CUTS:
                    return out, True
        else:
            settled = False
        if level == total and not out and not wider:
            return [], True  # every load's flow fits at the slope of the whole: every cut holds
    return out, True if out or settled else None


def faces(polys: list, start: float, pitch: float, count: int, axis: int) -> list[list[tuple[float, float]]]:
    """For each line `start + k pitch` (k = 0 .. count - 1) across axis `axis` (0: lines x = c, 1: lines
    y = c), the spans of copper on it, of every polygon together."""
    lines: list[list[tuple[float, float]]] = [[] for _ in range(count)]
    for poly in polys:
        hits: dict[int, list[float]] = {}
        for i in range(len(poly)):
            p, q = poly[i - 1], poly[i]
            a, b = p[axis], q[axis]
            if a == b:
                continue
            low, high = (a, b) if a < b else (b, a)
            k = max(0, math.ceil((low - start) / pitch))
            while k < count and start + k * pitch < high:
                c = start + k * pitch
                if c >= low:
                    hits.setdefault(k, []).append(
                        p[1 - axis] + (q[1 - axis] - p[1 - axis]) * (c - a) / (b - a)
                    )
                k += 1
        for k, cuts in hits.items():
            cuts.sort()
            lines[k] += [(cuts[j], cuts[j + 1]) for j in range(0, len(cuts) - 1, 2)]
    for k, spans in enumerate(lines):
        if len(spans) > 1:
            spans.sort()
            joined = [spans[0]]
            for a, b in spans[1:]:
                if a <= joined[-1][1]:
                    joined[-1] = (joined[-1][0], max(b, joined[-1][1]))
                else:
                    joined.append((a, b))
            lines[k] = joined
    return lines


class Pour:
    """The filled copper of 1 net on 1 layer as cells; each 2 neighbours are linked by the length of
    copper on the side between them, times the layer's thickness."""

    def __init__(self, g: Flow, net: str, layer: str, polys: list, thick: float) -> None:
        self.g, self.layer, self.polys = g, layer, polys
        self.x0 = min(p[0] for poly in polys for p in poly)
        self.y0 = min(p[1] for poly in polys for p in poly)
        wide = max(p[0] for poly in polys for p in poly) - self.x0
        tall = max(p[1] for poly in polys for p in poly) - self.y0
        self.pitch = max(FINEST, math.sqrt(max(wide * tall, 1e-6) / CELLS))
        self.x0 -= self.pitch * 0.37  # no side of a cell on a straight edge of the pour
        self.y0 -= self.pitch * 0.37
        self.cells: dict[tuple[int, int], int] = {}
        nx, ny = int(wide / self.pitch) + 3, int(tall / self.pitch) + 3
        for axis, count, other in ((0, nx, self.y0), (1, ny, self.x0)):
            first = self.x0 if axis == 0 else self.y0
            for k, spans in enumerate(faces(polys, first, self.pitch, count, axis)):
                found: dict[int, float] = {}
                for a, b in spans:
                    for j in range(int((a - other) / self.pitch), int((b - other) / self.pitch) + 1):
                        low = other + j * self.pitch
                        got = min(b, low + self.pitch) - max(a, low)
                        if got > 1e-9:
                            found[j] = found.get(j, 0.0) + got
                for j, length in found.items():
                    one, two = ((k - 1, j), (k, j)) if axis == 0 else ((j, k - 1), (j, k))
                    line = first + k * self.pitch
                    mid = other + (j + 0.5) * self.pitch
                    at = (line, mid) if axis == 0 else (mid, line)
                    g.link(
                        self.cell(one),
                        self.cell(two),
                        "copper",
                        length * thick,
                        ("pour", layer, length, at, net),
                    )

    def cell(self, key: tuple[int, int]) -> int:
        if key not in self.cells:
            self.cells[key] = self.g.node()
        return self.cells[key]

    def inside(self, x: float, y: float) -> bool:
        return any(kicadgen._inside_polygon(x, y, p) for p in self.polys)

    def under(self, box: tuple[float, float, float, float], holds) -> list[int]:
        """The cells whose middle `holds(x, y)` takes, within a box; else the one at the box's middle
        when that point is copper."""
        i0, i1 = (int((v - self.x0) // self.pitch) for v in (box[0], box[2]))
        j0, j1 = (int((v - self.y0) // self.pitch) for v in (box[1], box[3]))
        out = []
        for i in range(i0, i1 + 1):
            for j in range(j0, j1 + 1):
                if (i, j) in self.cells:
                    x, y = self.x0 + (i + 0.5) * self.pitch, self.y0 + (j + 0.5) * self.pitch
                    if holds(x, y):
                        out.append(self.cells[i, j])
        if not out:
            x, y = (box[0] + box[2]) / 2, (box[1] + box[3]) / 2
            key = (int((x - self.x0) // self.pitch), int((y - self.y0) // self.pitch))
            if key in self.cells and self.inside(x, y):
                out.append(self.cells[key])
        return out


def _on(track: boardrules.Track, p: tuple[float, float]) -> tuple[float, float]:
    """(the place along the track, 0 to 1, nearest the point, the distance)."""
    (ax, ay), (bx, by) = track.start, track.end
    dx, dy = bx - ax, by - ay
    long = dx * dx + dy * dy
    u = 0.0 if long == 0 else max(0.0, min(1.0, ((p[0] - ax) * dx + (p[1] - ay) * dy) / long))
    return u, math.hypot(ax + u * dx - p[0], ay + u * dy - p[1])


def _at(track: boardrules.Track, u: float) -> tuple[float, float]:
    (ax, ay), (bx, by) = track.start, track.end
    return ax + u * (bx - ax), ay + u * (by - ay)


class Copper:
    """The copper of some nets as a Flow: `pads` gives each pad's node."""

    def __init__(self, board: boardrules.Board, comps: dict[str, Comp], nets: set[str], limits: Limits):
        self.g = Flow()
        self.pads: dict[tuple[str, int], int] = {}
        self.unfilled: list[str] = []
        self.big: list[tuple[float, float]] = []  # vias the table gives no row
        inner = limits.inner()

        def thick(layer: str) -> float:
            return board.cu_um[layer] / 1000 * (1.0 if board.outer(layer) else inner)

        for net in sorted(nets):
            tracks = [t for t in board.tracks if t.net == net and t.layer in board.cu_um]
            vias = [v for v in board.vias if v.net == net]
            pins = [(c.ref, i, p) for c in comps.values() for i, p in enumerate(c.pins) if p.net == net]
            polys: dict[str, list] = {}
            for z in board.zones:
                if z.net == net and z.layer in board.cu_um:
                    polys.setdefault(z.layer, []).extend(p for p in z.polygons if len(p) > 2)
            pours = {ly: Pour(self.g, net, ly, ps, thick(ly)) for ly, ps in polys.items() if ps}
            for ref, i, _ in pins:
                self.pads[ref, i] = self.g.node()
            marks: list[dict[float, list[int]]] = [{0.0: [], 1.0: []} for _ in tracks]
            near: dict[tuple[str, int, int], list[int]] = {}
            for k, t in enumerate(tracks):
                x0, x1 = sorted((t.start[0], t.end[0]))
                y0, y1 = sorted((t.start[1], t.end[1]))
                w = t.width / 2
                for i in range(int((x0 - w) // 4), int((x1 + w) // 4) + 1):
                    for j in range(int((y0 - w) // 4), int((y1 + w) // 4) + 1):
                        near.setdefault((t.layer, i, j), []).append(k)

            def close(layer: str, x0: float, y0: float, x1: float, y1: float, near=near) -> set[int]:
                return {
                    k
                    for i in range(int(x0 // 4), int(x1 // 4) + 1)
                    for j in range(int(y0 // 4), int(y1 // 4) + 1)
                    for k in near.get((layer, i, j), ())
                }

            for some in near.values():
                for a in some:
                    for b in some:
                        if a >= b:
                            continue
                        one, two = tracks[a], tracks[b]
                        reach = (one.width + two.width) / 2 + 1e-6
                        meets = []
                        for u, p in ((0.0, one.start), (1.0, one.end)):
                            v, d = _on(two, p)
                            meets += [(u, v)] if d <= reach else []
                        for v, p in ((0.0, two.start), (1.0, two.end)):
                            u, d = _on(one, p)
                            meets += [(u, v)] if d <= reach else []
                        if not meets and kicadgen._segments_cross(one.start, one.end, two.start, two.end):
                            cross = layoutrules._crossing(one.start, one.end, two.start, two.end)
                            if cross is not None:
                                meets = [(_on(one, cross)[0], _on(two, cross)[0])]
                        for u, v in meets:
                            joint = self.g.node()
                            marks[a].setdefault(u, []).append(joint)
                            marks[b].setdefault(v, []).append(joint)
            for ref, i, p in pins:
                node, box = self.pads[ref, i], p.box()
                for layer in p.layers:
                    for k in close(layer, *box):
                        t = tracks[k]
                        u, _ = _on(t, p.at)
                        for v in (0.0, 1.0, u):
                            if p.holds(*_at(t, v), more=t.width / 2):
                                marks[k].setdefault(v, []).append(node)
                    if layer in pours:
                        for cell in pours[layer].under(box, p.holds):
                            self.g.link(node, cell, "join")
            grid: dict[tuple[int, int], list] = {}
            for ref, i, p in pins:
                x0, y0, x1, y1 = p.box()
                for a in range(int(x0 // 2), int(x1 // 2) + 1):
                    for b in range(int(y0 // 2), int(y1 // 2) + 1):
                        grid.setdefault((a, b), []).append((self.pads[ref, i], p))
            for some in grid.values():  # 2 pads of 1 net drawn into each other: a net tie, a big pad's parts
                for a, (one, p) in enumerate(some):
                    for two, q in some[a + 1 :]:
                        if set(p.layers) & set(q.layers) and (p.holds(*q.at) or q.holds(*p.at)):
                            self.g.link(one, two, "join")
            for v in vias:
                low, high = limits.via(v.drill)
                on = [ly for ly in v.layers if ly in board.cu_um]
                levels = {ly: self.g.node() for ly in on}
                for a, b in zip(on, on[1:], strict=False):
                    self.g.link(levels[a], levels[b], "via", high, ("via", v.at, v.drill, low, high, net))
                r = v.size / 2
                box = (v.at[0] - r, v.at[1] - r, v.at[0] + r, v.at[1] + r)
                for layer, node in levels.items():
                    for k in close(layer, *box):
                        u, d = _on(tracks[k], v.at)
                        if d <= r + tracks[k].width / 2 + 1e-6:
                            marks[k].setdefault(u, []).append(node)
                    if layer in pours:
                        for cell in pours[layer].under(
                            box, lambda x, y, v=v, r=r: math.hypot(x - v.at[0], y - v.at[1]) <= r
                        ):
                            self.g.link(node, cell, "join")
                for _, p in grid.get((int(v.at[0] // 2), int(v.at[1] // 2)), ()):
                    if p.holds(*v.at, more=r):
                        for layer in set(p.layers) & set(levels):
                            self.g.link(levels[layer], _, "join")
            for k, t in enumerate(tracks):
                pour = pours.get(t.layer)
                if pour is not None:
                    long = math.hypot(t.end[0] - t.start[0], t.end[1] - t.start[1])
                    steps = max(1, min(50, int(long / max(pour.pitch, t.width))))
                    r = t.width / 2
                    for u in {*marks[k], *(j / steps for j in range(steps + 1))}:
                        x, y = _at(t, u)
                        if pour.inside(x, y):
                            cells = pour.under(
                                (x - r, y - r, x + r, y + r),
                                lambda a, b, x=x, y=y, r=r: math.hypot(a - x, b - y) <= r,
                            )
                            if cells:
                                marks[k].setdefault(u, []).append(-1)
                                joint = self.g.node()
                                marks[k][u][-1] = joint
                                for cell in cells:
                                    self.g.link(joint, cell, "join")
                last = None
                for u in sorted(marks[k]):
                    node = self.g.node()
                    for other in marks[k][u]:
                        self.g.link(node, other, "join")
                    if last is not None:
                        what = ("track", t.layer, t.width, _at(t, (last[0] + u) / 2), net)
                        self.g.link(last[1], node, "copper", t.width * thick(t.layer), what)
                    last = (u, node)

    def group(self, pins: list[tuple[str, int]], out: bool) -> int:
        """1 node for several pads of 1 part. A current goes from the node to the pads (`out`) or from
        them to it, never in at 1 pad and out at another."""
        node = self.g.node()
        for key in pins:
            if key in self.pads:
                a, b = (node, self.pads[key]) if out else (self.pads[key], node)
                self.g.link(a, b, "join", one_way=True)
        return node


# ---------------------------------------------------------------- the paths

GROUND_RE = re.compile(r"^(A|D|P|E|S|C)?(GND|VSS)\w*$", re.I)
VOLTS_RE = re.compile(r"(?<![\d.A-Za-z])\+?(\d+)(?:V(\d*)|\.(\d+)V)(?![A-Za-z])", re.I)
SUPPLY_NAME_RE = re.compile(r"^(\+?\d+V\d*|\+?\d+\.\d+V|V(CC|DD|BUS|BAT|IN|SYS|MOT)|\+?BATT?|PVIN)$", re.I)
SUPPLY_OUT_RE = re.compile(r"^(SW\d*|LX\d*|PH|VOUT\w*|OUT\d*|VREG\w*|VO)$", re.I)


@dataclass
class Load:
    label: str
    pads: list[tuple[str, int]]
    low: float  # what it takes at the least, by what the files state
    high: float | None  # at the most; None when no file states it


@dataclass
class Source:
    label: str
    ref: str
    pads: list[tuple[str, int]]
    kind: str  # connector, switching, linear, unknown
    most: float | None = None  # what its facts give


@dataclass
class System:
    """The nets a current passes between without a load: 1 supply, through its fuse, its inductor, ..."""

    nets: set[str]
    joins: list[tuple[str, str, str, bool]]  # part, net, net, one way
    sources: list[Source] = field(default_factory=list)
    loads: list[Load] = field(default_factory=list)
    open: list[Source] = field(default_factory=list)  # connectors nothing says a current of: they may feed it
    end: list[str] = field(default_factory=list)  # low-side switches that take it to ground

    @property
    def name(self) -> str:
        shown = sorted(self.nets, key=lambda n: (n.startswith(("Net-", "/Net-", "unconnected")), len(n), n))
        return shown[0] if shown else ""


@dataclass
class Finding:
    status: str
    text: str
    source: str = ""

    @property
    def line(self) -> str:
        return f"{self.status} {self.text}" + (f" [{self.source}]" if self.source else "")


def net_volts(net: str, stated: dict[str, ratings.Span]) -> ratings.Span | None:
    """A net's voltage: the project's own span, or the one its name says (`+3V3`, `12V`, `VCC_1.8V`)."""
    if net in stated:
        return stated[net]
    m = VOLTS_RE.search(net.rsplit("/", 1)[-1])
    if not m:
        return None
    volts = float(f"{m.group(1)}.{m.group(2) or m.group(3) or 0}")
    return volts, volts


class Paths:
    def __init__(self, board, comps: dict[str, Comp], supplies: set[str], stated: Stated, limits: Limits):
        self.board, self.comps, self.stated, self.limits = board, comps, stated, limits
        self.findings: list[Finding] = []
        self.kept: tuple[set[str], Copper] | None = None
        self.on: dict[str, list[tuple[str, int, Pin]]] = {}
        for c in comps.values():
            for i, p in enumerate(c.pins):
                self.on.setdefault(p.net, []).append((c.ref, i, p))
        self.ground = {
            net
            for net, pins in self.on.items()
            if GROUND_RE.match(net.rsplit("/", 1)[-1])
            or stated.volts.get(net) == (0.0, 0.0)
            or any(self.role(c, p) == "ground" for c, _, p in pins)
        }
        self.joined: dict[str, str] = {net: net for net in self.on}
        self.links: list[tuple[str, str, str, bool]] = []
        self.low_side: list[tuple[str, str, str]] = []  # part, the net it takes down, the ground net
        for c in comps.values():
            for a, b, way in passes(c):
                if (a in self.ground) == (b in self.ground):
                    self.links.append((c.ref, a, b, way))
                    self.joined[self.find(a)] = self.find(b)
                elif kind_of(c) == "transistor":
                    self.low_side.append((c.ref, *((b, a) if a in self.ground else (a, b))))
        self.supplies = supplies
        self.poured = {z.net for z in board.zones}
        self.systems: dict[str, System] = {}
        for net in self.on:
            if net not in self.ground:
                self.systems.setdefault(self.find(net), System(set(), [])).nets.add(net)
        for link in self.links:
            if link[1] not in self.ground:
                self.systems[self.find(link[1])].joins.append(link)
        for system in self.systems.values():
            self.fill(system)

    def find(self, net: str) -> str:
        while self.joined[net] != net:
            self.joined[net] = self.joined[self.joined[net]]
            net = self.joined[net]
        return net

    def entry(self, ref: str, pin: Pin) -> dict | None:
        facts = self.comps[ref].facts
        if facts is None or facts.kind != "ic":
            return None
        return next((e for e in facts.data["pins"] if pin.number in e["numbers"]), None)

    def role(self, ref: str, pin: Pin) -> str:
        """What a pin is to a supply: ground, source, load, connector, or nothing."""
        comp = self.comps[ref]
        kind = kind_of(comp)
        if kind == "connector":
            return "connector"
        if kind != "ic":
            return ""
        entry = self.entry(ref, pin)
        if entry is not None:
            role = entry["role"]
            if role == "output" and pin.kind == "power_out":
                return "source"
            return {"ground": "ground", "supply": "load", "regulated": "source", "switched": "source"}.get(
                role, ""
            )
        if GROUND_RE.match(pin.name) and pin.kind in ("power_in", "passive", "power_out", "unspecified", ""):
            return "ground"
        if pin.kind == "power_out" or (pin.kind == "output" and SUPPLY_OUT_RE.match(pin.name)):
            return "source"
        if pin.kind == "power_in":
            return "load"
        return "maybe" if pin.kind in ("passive", "unspecified", "free", "") else ""

    def is_power(self, system: System) -> bool:
        """A net a supply pin stands on, one a power symbol or its own name says is a supply, one drawn
        as a pour, one a fuse stands in, or one a current is stated on."""
        for ref, *_ in system.joins:
            comp = self.comps[ref]
            if "Fuse" in comp.symbol.partition(":")[2].title() + comp.footprint or re.match(r"^F\d+$", ref):
                return True
        for net in system.nets:
            if net.lstrip("/") in self.supplies or net in self.poured:
                return True
            if SUPPLY_NAME_RE.match(net.rsplit("/", 1)[-1]):
                return True
            for ref, _, p in self.on[net]:
                if self.role(ref, p) in ("load", "source") or p.kind in ("power_in", "power_out"):
                    return True
                if self.stated.amps.get(f"{ref}.{p.number}", 0) > 0 or ref in self.stated.sources:
                    return True
        return False

    def fill(self, system: System) -> None:
        """The sources and the loads that stand on a supply."""
        pins = [(ref, i, p) for net in sorted(system.nets) for ref, i, p in self.on[net]]
        if len(pins) < 2:  # a pin left open: ERC's
            return
        system.end = [ref for ref, net, _ in self.low_side if net in system.nets]
        if not self.is_power(system):
            return
        amps = self.stated.amps
        made: dict[str, Source] = {}
        open_ends: dict[str, list[tuple[str, int]]] = {}
        taken: dict[tuple[str, str], Load] = {}
        for ref, i, p in pins:
            comp, role, key = self.comps[ref], self.role(ref, p), f"{ref}.{p.number}"
            if role == "source" and key not in amps:
                facts = comp.facts
                family = facts.data["family"] if facts is not None else ""
                kind = {"regulator.switching": "switching"}.get(family, "linear" if family else "unknown")
                source = made.setdefault(ref, Source(p.label, ref, [], kind))
                source.pads.append((ref, i))
                if facts is not None:
                    gives = [
                        e["amps"]
                        for e in facts.data["pins"]
                        if e["role"] in ("regulated", "feedback") and "amps" in e
                    ]
                    entry = self.entry(ref, p)
                    source.most = entry["amps"] if "amps" in entry else gives[0] if len(gives) == 1 else None
            elif role == "connector" and key not in amps:
                outside = ""
                if comp.facts is not None:
                    outside = next(
                        (e["outside"] for e in comp.facts.data.get("pins", []) if p.number in e["numbers"]),
                        "",
                    )
                if outside != "nothing":
                    open_ends.setdefault(ref, []).append((ref, i))
            elif role in ("load", "maybe") or key in amps:
                entry = self.entry(ref, p)
                name = entry["name"] if entry else p.name or p.number
                low, high = 0.0, None
                if entry is not None and "amps" in entry and role == "load":
                    low = high = float(entry["amps"])
                if key in amps:
                    low = high = max(low, amps[key])
                    name = p.number
                elif ref in amps and kind_of(comp) in ("ic", "connector"):
                    low = high = max(low, amps[ref])
                    name = ref
                load = taken.setdefault((ref, name), Load(p.label, [], low, high))
                load.pads.append((ref, i))
            elif kind_of(comp) == "resistor" and not comp.dnp and ref not in {j[0] for j in system.joins}:
                load = self.resistor(comp, i, p, system)
                if load is not None:
                    taken[ref, p.number] = load
        # a pin of a name some of whose pads state a current is stated: its others share it
        for (ref, name), load in list(taken.items()):
            if load.high is None and any(
                key in amps
                for q in self.comps[ref].pins
                if q.name and q.name == self.comps[ref].pins[load.pads[0][1]].name
                for key in [f"{ref}.{q.number}"]
            ):
                del taken[ref, name]
        system.sources = list(made.values())
        said = {r for r in open_ends if r in self.stated.sources or r in self.stated.ways_in}
        given = said or (set() if made else {r for r in open_ends if is_source_connector(self.comps[r])})
        if not given and not made and len(open_ends) == 1:
            given = set(open_ends)
        if not given and not made and not open_ends:
            given = self.stated_source(system, taken)
        for ref, pads in sorted(open_ends.items()):
            label = self.comps[ref].pins[pads[0][1]].label
            if ref in given:
                system.sources.append(Source(label, ref, pads, "connector"))
            else:
                taken[ref, "open"] = Load(label, pads, 0.0, None)
                system.open.append(Source(label, ref, pads, "connector"))
        system.loads = [taken[k] for k in sorted(taken)]
        if not system.sources and not open_ends:  # a filtered supply pin: fed through a resistor
            for load in [ld for ld in system.loads if kind_of(self.comps[ld.pads[0][0]]) == "resistor"]:
                ref = load.pads[0][0]
                far = [p.net for p in self.comps[ref].pins if p.net not in system.nets | self.ground]
                if far:  # it passes no more than its far net's voltage puts through it
                    ohms = ohms_of(self.comps[ref])
                    volts = self.volts_of(next(s for s in self.systems.values() if far[0] in s.nets))
                    most = max(map(abs, volts)) / ohms if volts and ohms else None
                    system.sources.append(Source(load.label, ref, load.pads, "resistor", most))
                    system.loads.remove(load)

    def stated_source(self, system: System, taken: dict[tuple[str, str], Load]) -> set[str]:
        """A supply on which every connector states a current: the 1 connector is its source, or the one
        whose current is the sum of the others'. Its load then stands as a source."""
        ends = {k: ld for k, ld in taken.items() if kind_of(self.comps[k[0]]) == "connector"}
        if not ends or len(taken) == 1:
            return set()
        best = max(sorted(ends), key=lambda k: ends[k].low)
        rest = sum(ld.low for k, ld in ends.items() if k != best)
        if len(ends) > 1 and ends[best].low < rest * 0.999:
            return set()
        load = taken.pop(best)
        system.sources.append(Source(load.label, best[0], load.pads, "connector", load.low))
        return set()

    def resistor(self, comp: Comp, i: int, p: Pin, system: System) -> Load | None:
        """What a resistor takes from the supply: V / R to the net at its other end, at the least 0
        unless that is ground."""
        far = next((q.net for q in comp.pins if q.net != p.net), None)
        ohms = ohms_of(comp)
        if far is None or far in system.nets:
            return None
        if comp.ref in self.stated.amps:
            amps = self.stated.amps[comp.ref]
            return Load(p.label, [(comp.ref, i)], amps, amps)
        volts = self.volts_of(system)
        if ohms is None or volts is None:
            if not ohms:
                return Load(p.label, [(comp.ref, i)], 0.0, None)
            volts = (
                0.0,
                float(self.limits.data["volts_unstated"]["most"]),
            )  # no more on any board's own rules
        top = max(abs(volts[0]), abs(volts[1])) / ohms
        return Load(p.label, [(comp.ref, i)], abs(volts[0]) / ohms if far in self.ground else 0.0, top)

    def volts_of(self, system: System) -> ratings.Span | None:
        found = [v for n in sorted(system.nets) if (v := net_volts(n, self.stated.volts))]
        for net in system.nets:
            for ref, _, p in self.on[net]:
                entry = self.entry(ref, p)
                if entry and entry["role"] == "regulated" and "volts" in entry:
                    found.append(tuple(entry["volts"]))
        return (min(v[0] for v in found), max(v[1] for v in found)) if found else None

    def takes(self, load: Load, seen: frozenset = frozenset()) -> tuple[float, float | None]:
        """What a load takes, a converter's own current and what it passes on: a linear one its load's
        current, a switching one its load's power over its efficiency, at its least input."""
        ref = load.pads[0][0]
        comp = self.comps[ref]
        outs = [s for s in self.systems.values() for src in s.sources if src.ref == ref]
        pin = comp.pins[load.pads[0][1]]
        if (
            not outs
            or self.role(ref, pin) != "load"
            or f"{ref}.{pin.number}" in self.stated.amps
            or ref in seen
        ):
            return load.low, load.high
        low, high = load.low, load.high
        family = comp.facts.data["family"] if comp.facts is not None else ""
        here = next(s for s in self.systems.values() if pin.net in s.nets)
        for system in outs:
            if system is here:
                continue
            more, most = self.total(system, seen | {ref})
            source = next(src for src in system.sources if src.ref == ref)
            if len(system.sources) + len(system.open) > 1:
                more = 0.0  # another source may feed them
            if source.most is not None:  # it passes no more than it gives
                more, most = min(more, source.most), source.most if most is None else min(most, source.most)
            if family == "regulator.switching":
                vin, vout = self.volts_of(here), self.volts_of(system)
                term = comp.facts.data.get("switching")
                if vin is None or vout is None or vin[0] <= 0 or term is None:
                    high = None
                    continue
                low += more * vout[0] / vin[1]
                share = ratings._efficiency(ref, term, [])
                high = None if high is None or most is None else high + most * vout[1] / (share * vin[0])
            elif family:
                low += more
                high = None if high is None or most is None else high + most
            else:
                high = None
        return low, high

    def total(self, system: System, seen: frozenset = frozenset()) -> tuple[float, float | None]:
        low, high = 0.0, 0.0
        for load in system.loads:
            a, b = self.takes(load, seen)
            low += a
            high = None if high is None or b is None else high + b
        return low, high

    # ------------------------------------------------------------ the judgement

    def judge(self) -> list[Finding]:
        for system in sorted(self.systems.values(), key=lambda s: s.name):
            if (system.sources or system.loads) and not system.nets & self.stated.elsewhere:
                self.supply(system)
        self.low_ends()
        self.returns()
        self.contacts()
        return self.findings

    def add(self, status: str, text: str, source: str = "") -> None:
        found = Finding(status, text, source)
        if all(f.line != found.line for f in self.findings):
            self.findings.append(found)

    def net_at(self, pads: list[tuple[str, int]]) -> str:
        return self.comps[pads[0][0]].pins[pads[0][1]].net

    def narrow(self, system: System) -> str:
        """The narrowest track of a supply and what it carries alone: a figure for the reader of a line
        that is not judged."""
        some = [t for t in self.board.tracks if t.net in system.nets and t.layer in self.board.cu_um]
        if not some:
            return ""

        def amps(t) -> float:
            inner = 1.0 if self.board.outer(t.layer) else self.limits.inner()
            return self.limits.amps(t.width * self.board.cu_um[t.layer] / 1000 * inner)

        t = min(some, key=lambda t: (amps(t), t.start))
        x, y = _at(t, 0.5)
        where = f"{t.width:g} mm on {t.layer} at ({x:.2f}, {y:.2f})"
        return f"; its narrowest track, {where}, carries {amps(t):.2g} A"

    def supply(self, system: System) -> None:
        loads = [(load, *self.takes(load)) for load in system.loads]
        known = sum(low for _, low, _ in loads)
        unknown = [load for load, _, high in loads if high is None]
        name = system.name
        if not loads or (known <= EPS and not unknown):
            return
        if not system.sources:
            if len({load.pads[0][0] for load in system.loads}) == 1 and known <= EPS:
                return  # 1 part's supply pins with nothing to feed them: ERC's `power_pin_not_driven`
            ends = [ld for ld in system.loads if kind_of(self.comps[ld.pads[0][0]]) == "connector"]
            what = ", ".join(load.label for load in (ends if len(ends) > 1 else system.loads)[:3])
            said = (
                f"{what} all stand on it, and no file says which feeds it"
                if len(ends) > 1
                else (f"no source found for {what}")
            )
            one = ends[0].pads[0][0] if ends else "J1"
            self.add(
                "not judged",
                f"current path {name}: {said}; name the connector its supply comes in by "
                f'in {PROJECT_FILE} as `"sources": {{"{one}": "what feeds it"}}`',
            )
            return
        fine, total = True, sum(high or 0.0 for _, _, high in loads)
        settled = all(high is not None and high <= low + EPS for _, low, high in loads)
        if known > EPS:  # every source at once: copper that fails so fails whichever of them feeds it
            every = [*system.sources, *system.open]
            fine = self.path(system, every, [(ld, low) for ld, low, _ in loads], fail=True)
        if not fine or (settled and len(system.sources) == 1):
            return
        bound = system.sources[0].most if len(system.sources) == 1 else None
        if unknown:
            if bound is not None and all(high is None or high <= bound for _, _, high in loads):
                top = sum(high for _, _, high in loads if high is not None)
                rest = max(bound - top, 0.0)
                if all(
                    self.path(
                        system,
                        system.sources,
                        [(ld, rest if ld is one else high or 0.0) for ld, _, high in loads],
                        fail=False,
                    )
                    for one in unknown
                ):
                    return
            first = unknown[0].pads[0]
            pin = self.comps[first[0]].pins[first[1]]
            whole = kind_of(self.comps[pin.ref]) == "resistor"  # its current, or its net's volts
            key = pin.ref if whole else f"{pin.ref}.{pin.number}"
            more = f" and {len(unknown) - 1} more" if len(unknown) > 1 else ""
            self.add(
                "not judged",
                f"current path {name} from {system.sources[0].label}: no file states the current of "
                f'{unknown[0].label}{more}; state it in {PROJECT_FILE} as `"currents": {{"{key}": '
                f'{{"amps": ..., "source": "its datasheet, page"}}}}`, or in ratings.json'
                + self.narrow(system),
            )
            return
        for source in system.sources:
            if len(system.sources) > 1 and source.most is not None and source.most < total:
                continue  # it cannot feed them alone
            if not self.path(system, [source], [(ld, high) for ld, _, high in loads], fail=False):
                self.add(
                    "not judged",
                    f"current path {name} from {source.label} alone: its copper does not carry "
                    f"{total:.3g} A, the most its loads take; widen it, or state each load's own current in "
                    f"{PROJECT_FILE}{self.narrow(system)}",
                )

    def copper(self, nets: set[str], joins) -> Copper:
        """The copper of these nets, joined through the parts that pass a current between them. The last
        one is kept: a supply is judged from the same copper for the least and for the most its loads
        take, each time with groups of its own, which hang on it one way and change no other flow."""
        if self.kept is not None and self.kept[0] == nets:
            return self.kept[1]
        built = Copper(self.board, self.comps, nets, self.limits)
        for ref, a, b, way in joins:
            ends = []
            for net in (a, b):
                node = built.g.node()
                for i, p in enumerate(self.comps[ref].pins):
                    if p.net == net:
                        built.g.link(node, built.pads[ref, i], "join")
                ends.append(node)
            built.g.link(*ends, "join", one_way=way)
        self.kept = (set(nets), built)
        return built

    def path(
        self, system: System, sources: list[Source], asked: list[tuple[Load, float]], fail: bool
    ) -> bool:
        """Whether the copper from the sources, taken together, to the loads carries `asked`; with
        `fail`, a line for each place that does not."""
        built = self.copper(system.nets, system.joins)
        pads = {pad for source in sources for pad in source.pads}
        root = built.group(sorted(pads), out=True)
        asked = [(load, amps) for load, amps in asked if not set(load.pads) & pads]
        ends = [(built.group(load.pads, out=False), amps) for load, amps in asked]
        kept = [(load, amps) for load, amps in asked if amps > EPS]
        label = " or ".join(source.label for source in sources[:3])
        return self.flow(built, root, ends, system.name, label, [ld.label for ld, _ in kept], fail, False)

    def flow(self, built: Copper, root, ends, name, source, labels, fail: bool, back: bool) -> bool:  # noqa: PLR0913
        """The least cuts of 1 path: a `fail` takes each via at the most it can carry, a hold at the
        least, and a path between the 2 is not judged."""
        if fail:
            cuts, whole = judge_flow(built.g, [root], ends, self.limits)
            if cuts or not whole or built.g.least == built.g.size:
                return self.say(name, source, labels, cuts, whole, "fail", back)
        cuts, whole = judge_flow(built.g, [root], ends, self.limits, least=True)
        return self.say(name, source, labels, cuts, whole, "not judged" if fail else "", back)

    def say(self, name, source, labels, cuts: list[Cut], whole: bool | None, status: str, back: bool) -> bool:
        """A line of `status` for each cut (none for ""), and whether the path holds."""
        if whole is None:
            self.add(
                "not judged",
                f"current path {name} from {source}: its copper has more necks near the limit than the check "
                "looks at; widen its narrowest tracks",
            )
            return False
        if not whole:
            self.add(
                "not judged",
                f"current path {name}: the board's copper does not join {source} to every load; route it "
                "whole and fill its pours (`workcenter design --route`), then run DRC again",
            )
            return False
        if not status:
            return not cuts
        kinds: dict[tuple, list[Cut]] = {}  # cuts of the same copper for the same current: 1 line
        for cut in cuts:
            pieces = tuple(
                sorted((w[0], w[1], w[2], w[-1]) if w[0] == "track" else (w[0],) for w in cut.pieces)
            )
            pour = id(cut) if ("pour",) in pieces else 0
            kinds.setdefault((round(cut.amps, 9), tuple(cut.lost), pieces, pour), []).append(cut)
        for same in kinds.values():
            cut = same[0]
            text, limit, source_text = describe(cut, self.limits, self.board)
            others = [p for p in dict.fromkeys(map(_place, same[1:])) if p != _place(cut)]
            if others:
                text += f" and at {len(others)} more place{'s' * (len(others) > 1)}: " + ", ".join(others[:3])
            beyond = [labels[k] for k in cut.lost]
            ends = ", ".join(beyond[:3]) + (f" and {len(beyond) - 3} more" if len(beyond) > 3 else "")
            way = f"from {ends} back to {source}" if back else f"from {source} to {ends}"
            what = "return path" if back else "current path"
            name = ", ".join(sorted({w[-1] for w in cut.pieces}))
            carries = f"which carries {cut.holds:.3g} A"
            if status != "fail":
                carries += " at the least, and the table has no row for its hole"
            self.add(
                status,
                f"{what} {name} {way}: {cut.amps:.3g} A through {text}, {carries}; {limit}, then route again",
                source_text,
            )
        return not cuts

    def low_ends(self) -> None:
        """A load switched to ground: its second pin's net, to the transistor that takes it down."""
        self.sunk: dict[str, tuple[str, float]] = {}  # a load's part -> (the transistor, the current)
        for system in self.systems.values():
            if not system.end or system.sources:
                continue
            here = {ref for net in system.nets for ref, _, _ in self.on[net]}
            for other in list(self.systems.values()):
                if other is system or not other.sources:
                    continue
                for load in other.loads:
                    ref = load.pads[0][0]
                    comp = self.comps[ref]
                    if ref not in here or len(comp.nets()) != 2 or load.low <= EPS:
                        continue
                    switch = system.end[0]
                    self.sunk[ref] = (switch, load.low)
                    pads = [(ref, i) for i, p in enumerate(comp.pins) if p.net in system.nets]
                    drain = [
                        (switch, i) for i, p in enumerate(self.comps[switch].pins) if p.net in system.nets
                    ]
                    end = Source(
                        f"{switch}.{self.comps[switch].pins[drain[0][1]].number}", switch, drain, "end"
                    )
                    self.path(
                        system,
                        [end],
                        [(Load(comp.pins[pads[0][1]].label, pads, load.low, load.low), load.low)],
                        True,
                    )

    def ground_pads(self, ref: str) -> list[tuple[str, int]]:
        return [(ref, i) for i, p in enumerate(self.comps[ref].pins) if p.net in self.ground]

    def returning(self, system: System, seen: frozenset = frozenset()) -> list[tuple[str, list, float]]:
        """The currents the loads of a supply give to the ground: (label, pads, amps). A linear
        converter's load gives its own; a switching converter takes its load's back itself and gives the
        ground what it takes at its input."""
        out = []
        for load in system.loads:
            ref = load.pads[0][0]
            if ref in seen:
                continue
            comp = self.comps[ref]
            low, _ = self.takes(load)
            pin = comp.pins[load.pads[0][1]]
            family = comp.facts.data["family"] if comp.facts is not None and comp.facts.kind == "ic" else ""
            if family and family != "regulator.switching" and self.role(ref, pin) == "load":
                for below in self.systems.values():
                    if below is not system and [s.ref for s in (*below.sources, *below.open)] == [ref]:
                        out += self.returning(below, seen | {ref})
                low = load.low
            said = [
                ([(ref, i)], self.stated.amps[f"{ref}.{p.number}"])
                for i, p in enumerate(comp.pins)
                if p.net in self.ground and f"{ref}.{p.number}" in self.stated.amps
            ]
            if said:
                out += [(comp.pins[pads[0][1]].label, pads, a) for pads, a in said]
                continue
            if ref in self.sunk:
                switch = self.sunk[ref][0]
                out.append((switch, self.ground_pads(switch), low))
                continue
            pads = self.ground_pads(ref)
            if pads:
                out.append((comp.pins[pads[0][1]].label, pads, low))
        return out

    def returns(self) -> None:
        """Each source's loads back to its ground pins over the ground's copper."""
        grounds: dict[str, set[str]] = {}
        for net in self.ground:
            grounds.setdefault(self.find(net), set()).add(net)
        for system in sorted(self.systems.values(), key=lambda s: s.name):
            every = [*system.sources, *system.open]
            if system.sources and all(s.kind not in ("linear", "resistor") for s in every):
                source = every[0]  # a linear source's loads give theirs back to what feeds it
                back: dict[tuple, tuple[str, list, float]] = {}
                for label, pads, amps in self.returning(system):
                    key = tuple(pads)
                    was = back[key][2] if key in back else 0.0
                    said = (
                        f"{pads[0][0]}.{self.comps[pads[0][0]].pins[pads[0][1]].number}" in self.stated.amps
                    )
                    back[key] = (label, pads, max(was, amps) if said else was + amps)
                asked = [b for b in back.values() if b[2] > EPS and b[1][0][0] not in {s.ref for s in every}]
                if not asked:
                    if self.total(system)[0] > EPS:
                        self.add(
                            "not judged",
                            f"return path of {system.name} to {source.label}: none of its loads has a pin on "
                            "a ground net; name the return GND, or give it 0 V in ratings.json's `nets`",
                        )
                    continue
                home = [pad for s in every for pad in self.ground_pads(s.ref)] or [
                    pad
                    for ref, comp in self.comps.items()
                    if kind_of(comp) == "connector"
                    and set(comp.nets()) <= self.ground
                    and not any(f"{ref}.{p.number}" in self.stated.amps for p in comp.pins)
                    for pad in self.ground_pads(ref)
                ]
                if not home:
                    self.add(
                        "not judged",
                        f"return path of {system.name}: {source.ref} has no pin on a ground net, and no "
                        "connector with only ground pins stands for its return",
                    )
                    continue
                for nets in grounds.values():
                    here = [p for p in home if self.comps[p[0]].pins[p[1]].net in nets]
                    some = [b for b in asked if self.comps[b[1][0][0]].pins[b[1][0][1]].net in nets]
                    if here and some:
                        self.back(system, source, nets, here, some)

    def back(self, system: System, source: Source, nets: set[str], home: list, asked: list) -> None:
        joins = [j for j in self.links if j[1] in nets]
        built = self.copper(nets, joins)
        root = built.group(home, out=True)
        ends = [(built.group(pads, out=False), amps) for _, pads, amps in asked]
        name = min(nets, key=lambda n: (len(n), n))
        label = self.comps[home[0][0]].pins[home[0][1]].label
        self.flow(built, root, ends, name, label, [a[0] for a in asked], True, True)

    def contacts(self) -> None:
        """Each connector's current over its contacts, against the rating of 1 contact: the least it
        carries fails it, the most holds it, and no rating stated is not judged. A source with a load no
        file states is left to its path's own line."""
        amps: dict[tuple[str, str], tuple[float, float | None, set[str]]] = {}

        def add(ref: str, name: str, low: float, high: float | None, pins: set[str]) -> None:
            l0, h0, p0 = amps.get((ref, name), (0.0, 0.0, set()))
            amps[ref, name] = (l0 + low, None if h0 is None or high is None else h0 + high, p0 | pins)

        for system in self.systems.values():
            alone = len(system.sources) + len(system.open) == 1
            for source in system.sources:
                if source.kind == "connector":
                    low, high = self.total(system)
                    if source.most is not None:  # its own statement, where it is more than its loads'
                        low, high = max(low, source.most), max(high or 0.0, source.most)
                    pins = {self.comps[source.ref].pins[i].number for _, i in source.pads}
                    add(source.ref, self.net_at(source.pads), low if alone else 0.0, high, pins)
            for load in system.loads:
                ref, i = load.pads[0]
                if kind_of(self.comps[ref]) == "connector" and load.high is not None:
                    add(ref, self.net_at(load.pads), load.low, load.high, {self.comps[ref].pins[i].number})
        for (ref, _), (low, high, _) in list(amps.items()):  # the ground's contacts carry it back
            pins = {self.comps[ref].pins[i].number for _, i in self.ground_pads(ref)}
            if pins:
                add(ref, "its ground", low, high, pins)
        silent: dict[str, tuple[float, str]] = {}
        for (ref, name), (low, high, pins) in sorted(amps.items()):
            many, most = len(pins), high if high is not None else low
            if most <= EPS:
                continue
            rated = None
            if ref in self.stated.contacts:
                rated = self.stated.contacts[ref]
            else:
                rated = self.limits.contact(self.comps[ref].footprint)
            if rated is None:
                if high is not None:
                    silent.setdefault(ref, (most / many, name))
                continue
            limit, source = rated
            if most / many <= limit + EPS:
                continue
            sure = low / many > limit + EPS
            self.add(
                "fail" if sure else "not judged",
                f"connector {ref} on {name}: {low if sure else most:.3g} A on "
                f"{many} contact{'s' * (many > 1)}, "
                f"{(low if sure else most) / many:.3g} A each, over {limit:g} A; give it "
                f"{math.ceil(most / limit - EPS)} contacts, or take a connector rated for it",
                source,
            )
        if silent:
            some = list(silent.items())
            what = ", ".join(
                f"{ref} ({each:.3g} A at the most on each of {name})" for ref, (each, name) in some[:4]
            )
            more = f" and {len(some) - 4} more" if len(some) > 4 else ""
            self.add(
                "not judged",
                f"connectors {what}{more}: no file states what 1 contact carries; state it in {PROJECT_FILE} "
                f'as `"contacts": {{"{some[0][0]}": {{"amps": ..., "source": "its datasheet, page"}}}}`',
            )


def _place(cut: Cut) -> str:
    w = cut.pieces[0]
    x, y = w[1] if w[0] == "via" else w[3]
    return f"({x:.2f}, {y:.2f})" + ("" if w[0] == "via" else f" on {w[1]}")


def describe(cut: Cut, limits: Limits, board: boardrules.Board) -> tuple[str, str, str]:
    """What a cut goes through, what would carry its current, and the documents."""
    vias = [w for w in cut.pieces if w[0] == "via"]
    parts, asks, cites = [], [], []
    widths: dict[str, list] = {}
    for w in cut.pieces:
        if w[0] in ("track", "pour"):
            widths.setdefault(w[1], []).append(w)
    for layer, some in sorted(widths.items(), key=lambda kv: board.copper.index(kv[0])):
        tracks = [w for w in some if w[0] == "track"]
        pours = [w for w in some if w[0] == "pour"]
        um = f"{board.cu_um[layer]:g} um"
        if tracks:
            each = ", ".join(f"{w[2]:g} mm" for w in tracks[:4])
            x, y = tracks[0][3]
            parts.append(
                f"{len(tracks)} track{'s' * (len(tracks) > 1)} ({each}) of {um} on {layer} "
                f"at ({x:.2f}, {y:.2f})"
            )
        if pours:
            x, y = pours[len(pours) // 2][3]
            parts.append(
                f"a pour's neck of {sum(w[2] for w in pours):.2g} mm of {um} on {layer} at ({x:.2f}, {y:.2f})"
            )
    if widths:
        cites.append("copper")
        layer = max(widths, key=lambda ly: sum(w[2] for w in widths[ly]))
        need = limits.area(cut.amps) / (
            board.cu_um[layer] / 1000 * (1 if board.outer(layer) else limits.inner())
        )
        asks.append(f"make it at least {math.ceil(need * 100 - 1e-6) / 100:g} mm wide on {layer}")
    if vias:
        cites.append("via")
        places = ", ".join(f"({w[1][0]:.2f}, {w[1][1]:.2f})" for w in vias[:3])
        parts.append(f"{len(vias)} via{'s' * (len(vias) > 1)} of {vias[0][2]:g} mm hole at {places}")
        low = min(w[3] for w in vias)
        if low > 0:
            asks.append(f"put {math.ceil(cut.amps / low - EPS)} such vias there")
    return " and ".join(parts), " or ".join(asks) or "add copper", limits.cite(*cites)


# ---------------------------------------------------------------- the gate's part


def judge(folder: Path, pcb: Path, rows: list) -> list[Finding]:
    """Every power path of a board against its current. `rows` are the parts files' rows."""
    root = kicadgen.parse(pcb.read_text(encoding="utf-8"))
    board = boardrules.read_board(root)
    for poly in kicadgen.children(root, "gr_poly"):  # copper drawn as a shape on a net
        layer, net = _one(poly, "layer"), _one(poly, "net")
        if layer in board.cu_um and net in board.nets:
            pts = [boardrules._xy(p) for p in kicadgen.children(kicadgen.child(poly, "pts"), "xy")]
            board.zones.append(boardrules.Zone(net, layer, [pts]))
    comps = read_parts(root, board)
    del root  # a large board's tree is gigabytes
    supplies = read_symbols(folder, comps)
    library = ratings.find_facts(folder)
    facts = ratings.read_facts(library) if library else []
    if facts:
        net = ratings.Netlist({ref: c.part() for ref, c in comps.items()}, {})
        mpns = ratings.part_numbers(net, rows)
        for ref, comp in comps.items():
            comp.facts = ratings.facts_of(facts, net.parts[ref], mpns.get(ref, ""))
    stated = read_stated(folder, board, comps)
    return Paths(board, comps, supplies, stated, read_limits()).judge()


def said(f: Finding) -> str:
    """A finding as the gate prints it: the check's id, then `not judged:` where it is that."""
    head = f"{CHECK}:" if f.status == "fail" else f"{CHECK}: {f.status}:"
    return f"{head} {f.text}" + (f" [{f.source}]" if f.source else "")


def gate(project, out, strict: bool, cli) -> dict:
    """The DRC gate's part: red on a failure, and with --strict on what was not judged."""
    try:
        parts = project.dir / "parts.csv"
        rows = ratings.parts_rows([parts], cli) if parts.is_file() else []
        try:
            found = judge(project.dir, project.pcb, rows)
        except (TypeError, IndexError, AttributeError):  # a node that lacks a part: named, where it is that
            boardrules.check_board(project.pcb.read_text(encoding="utf-8"), project.pcb.name)
            raise
    except (ValueError, OSError) as exc:
        return {
            "red": True,
            "summary": f"{CHECK}: not run",
            "failures": [f"{CHECK}: not run: {line}" for line in str(exc).splitlines()],
            "warnings": [],
        }
    fails = [said(f) for f in found if f.status == "fail"]
    unjudged = [said(f) for f in found if f.status != "fail"]
    count = len(unjudged)
    if count > SHOWN:
        unjudged = [*unjudged[:SHOWN], f"{CHECK}: not judged: {count - SHOWN} more current paths"]
    return {
        "red": bool(fails) or (strict and bool(unjudged)),
        "summary": f"{CHECK}: {len(fails)} fail, {count} not judged" if found else "",
        "failures": fails + (unjudged if strict else []),
        "warnings": [] if strict else unjudged,
    }
