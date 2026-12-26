#!/usr/bin/env python3
"""logiclevels — each output's levels, held to the levels the input it drives reads (check `logic-levels`).

A signal can stay inside every absolute maximum and never read high: a 1.8 V output into a 3.3 V CMOS
input. The ERC gate asks this module, on every project with a schematic, whether

    high      the least voltage a driver gives for a high, at its supply and its load, through the
              resistors on the way, is at or above the least the receiver reads as a high
    low       the greatest voltage of its low is at or under the greatest the receiver reads as a low
    pull-up   a line that only open-drain outputs drive has a pull-up, to a rail the receiver reads high

Nothing is stated for a part and a rail the module can read by itself:

    nets, parts, resistors   the schematic's netlist (tools/ratings.py's reader); a part marked DNP is not
                             on the board, and a resistor out of the BOM pulls nothing
    levels                   rules/logic/levels.json, or the project's own library/logic/*.json in the same
                             form for a part Via's table lacks; each entry names its document and page
    a rail's voltage         ratings.json's `nets`, or pins.json's under "logic-levels" (tools/pinsfile.py,
                             which holds what else this check is told); what the parts' facts make of a
                             regulator; else the number in the rail's name (+3V3, 5V, VDD_1V8)

What no file gives is `not judged`, 1 line a part, and fails a strict run. A signal from an output at a
lower supply into a part at a higher one whose levels nothing states is `not judged` too, on a line of its
own that names the 2 voltages: the case the check is for, and not a fault until the reader's datasheet
says from what voltage it reads a high. A failure is a line the 2 datasheets prove: the driver's own
supply is under the receiver's threshold, or the datasheet's row at the net's own load is. The 2 halves
of a differential pair (OUT+ beside OUT-) carry no logic level and are not asked for one. Where the
datasheet states a level only at a heavier load than the net's, a shortfall is `not judged`: the true
level lies between that row and the rail.

Resistors are taken at their nominal values. Standard library only.
"""

from __future__ import annotations

import fnmatch
import itertools
import json
import re
from dataclasses import dataclass, field
from pathlib import Path

import pinsfile
import ratings
from ratings import Netlist, Node, Part, Refusal, Span, si

ROOT = Path(__file__).resolve().parent.parent
TABLE = ROOT / "rules" / "logic" / "levels.json"
CHECK = "logic-levels"
STATED = pinsfile.label(CHECK)  # the place of what the project states, as a line names it
EPS = 1e-9
SHOWN = 20  # the most lines of each kind the gate prints; <out>/logic-levels.json holds them all
ROLES = ("input", "output", "io", "open_drain", "analog", "unused")
DRIVES = ("output", "io", "open_drain")
PULL_UP = "@pull-up"  # a pin's `supply` where its levels follow the rail its line is pulled up to
# KiCad's pin type -> the role it gives a pin no levels name. A passive pin of a chip may be anything.
ROLE_OF_KIND = {
    "input": "input",
    "output": "output",
    "tri_state": "output",
    "bidirectional": "io",
    "open_collector": "open_drain",
    "open_emitter": "output",
    "passive": "unknown",
    "unspecified": "unknown",
}
TYPED = frozenset(ROLE_OF_KIND) - {"passive", "unspecified"}
GROUND_RE = re.compile(r"/?(?:.*/)?(?:[ADPSE]?GND\w*|[ADEP]?VSS\w*|0V)", re.I)
# +3V3, 5V, VDD_1V8, +5VSB, VCC3V3 and 3.3V; not RS485V: the digits and the V stand by themselves
NAMED_RE = re.compile(r"(?<![\d.])(?:(\d{1,2})V(\d{1,2})?(?!\d)|(\d{1,2}\.\d{1,2})V(?!\d))", re.I)


# ---------------------------------------------------------------- the levels


@dataclass
class Entry:
    """What a datasheet says of 1 part's logic pins."""

    where: str
    data: dict
    source: dict

    def cite(self, pin: dict) -> str:
        return f"{self.source['document']}, {ratings._p(pin['page'])}"


def _value(where: str, value: object) -> None:
    """A level: volts, or a share of the pin's supply and what is added: {"times": 0.7, "plus": 0}."""
    if isinstance(value, dict):
        ratings._keys(where, value, ("times",), ("plus",))
        ratings._number(f"{where}: times", value["times"], 0, 1)
        ratings._number(f"{where}: plus", value.get("plus", 0))
    else:
        ratings._number(where, value, 0)


def _rows(where: str, rows: object, required: tuple[str, ...], optional: tuple[str, ...]) -> None:
    if not isinstance(rows, list) or not rows:
        raise Refusal(f"{where}: a list of rows is asked")
    for i, row in enumerate(rows, start=1):
        here = f"{where} {i}"
        ratings._keys(here, row, required, optional)
        if "supply" in row:
            if isinstance(row["supply"], list):
                ratings._span(f"{here}: supply", row["supply"])
            else:
                ratings._number(f"{here}: supply", row["supply"], above=0)
        if "amps" in row:
            ratings._number(f"{here}: amps", row["amps"], 0)
            if row["amps"] == 0 and "load" not in row:
                raise Refusal(f"{here}: amps: 0 is a row with no load: `load` says what the table names")
        if "load" in row:
            ratings._text(f"{here}: load", row["load"])
        for key in ("vih", "vil", "voh", "vol"):
            if key in row:
                _value(f"{here}: {key}", row[key])
                if isinstance(row[key], dict) and "supply" not in row:
                    raise Refusal(f"{here}: {key}: a share of the supply, and the row names no supply")


def read_entry(where: str, raw: object, documents: dict) -> Entry:
    data = ratings._keys(where, raw, ("source", "pins"), ("mpns", "values", "note", "channels"))
    for pair in data.get("channels", []):  # a translator's 2 pins of 1 signal
        if len(ratings._names(f"{where}: channels", pair)) != 2:
            raise Refusal(f"{where}: channels: each is the 2 pins of 1 signal")
    if not data.get("mpns") and not data.get("values"):
        raise Refusal(f"{where}: `mpns`, or `values`, says which parts the entry speaks of")
    for key in ("mpns", "values"):
        if key in data:
            for one in ratings._names(f"{where}: {key}", data[key]):
                if len(re.sub(r"[^A-Za-z0-9]", "", one)) < 4:
                    raise Refusal(f"{where}: {key}: `{one}` names any part: 4 letters or digits are asked")
    source = data["source"]
    if isinstance(source, str):
        if source not in documents:
            raise Refusal(f"{where}: source: `{source}` is no document of the file")
        source = documents[source]
    source = ratings._keys(f"{where}: source", source, *ratings.SOURCE_KEYS)
    for key, value in source.items():
        ratings._text(f"{where}: source: {key}", value)
    ratings._source(f"{where}: source", source)
    if not isinstance(data["pins"], list) or not data["pins"]:
        raise Refusal(f"{where}: pins: a list of pins is asked")
    for i, pin in enumerate(data["pins"], start=1):
        here = f"{where}: pin group {i}"
        ratings._keys(
            here,
            pin,
            ("role", "page"),
            ("names", "numbers", "supply", "operating", "in", "out", "leak", "pull"),
        )
        if pin["role"] not in ROLES[:-1]:
            raise Refusal(f"{here}: role: one of {', '.join(ROLES[:-1])} is asked")
        ratings._page(here, pin["page"])
        if ("names" in pin) == ("numbers" in pin):
            raise Refusal(f"{here}: `names`, or `numbers`, says which pins the group holds: 1 of the 2")
        ratings._names(f"{here}: names", pin.get("names", pin.get("numbers")))
        if pin["role"] in ("input", "io") and "in" not in pin:
            raise Refusal(f"{here}: `in` is missing: the levels a pin of role {pin['role']} reads")
        if pin["role"] in DRIVES and "out" not in pin:
            raise Refusal(f"{here}: `out` is missing: the levels a pin of role {pin['role']} gives")
        if "in" in pin:
            _rows(f"{here}: in", pin["in"], ("vih", "vil"), ("supply",))
        if "out" in pin:
            # a pin that only pulls low has no high of its own; every other output has rows of both
            _rows(f"{here}: out", pin["out"], (), ("supply", "amps", "load", "voh", "vol"))
            keys = ("vol",) if pin["role"] == "open_drain" else ("voh", "vol")
            for key in keys:
                if not any(key in row for row in pin["out"]):
                    raise Refusal(f"{here}: out: no row holds `{key}`")
            if pin["role"] == "open_drain" and any("voh" in row for row in pin["out"]):
                raise Refusal(f"{here}: out: an open drain gives no high: `voh` is no key here")
        if "supply" not in pin and any("supply" in row for key in ("in", "out") for row in pin.get(key, [])):
            raise Refusal(f"{here}: `supply` is missing: the name of the pin its rows' supply stands on")
        if "operating" in pin:
            ratings._span(f"{here}: operating", pin["operating"])
        if "leak" in pin:
            ratings._number(f"{here}: leak", pin["leak"], 0)
        if "pull" in pin:  # a pull-up inside the part that is always there: a translator's 10 kohm
            ratings._number(f"{here}: pull", pin["pull"], above=0)
            if "supply" not in pin:
                raise Refusal(f"{here}: `pull` goes to the pin's supply, and `supply` is missing")
    return Entry(where, data, source)


def read_table(path: Path) -> list[Entry]:
    data = ratings._keys(path.name, ratings._json(path), ("parts",), ("documents", "note"))
    documents = ratings._object(f"{path.name}: documents", data.get("documents", {}), "document")
    if not isinstance(data["parts"], list) or not data["parts"]:
        raise Refusal(f"{path.name}: parts: a list of parts is asked")
    return [read_entry(f"{path.name}: part {i}", raw, documents) for i, raw in enumerate(data["parts"], 1)]


def read_own(project_dir: Path) -> list[Entry]:
    """The entries of the nearest library/logic at or above the project: files of the table's form."""
    for folder in (project_dir, *project_dir.parents):
        own = folder / "library" / "logic"
        if own.is_dir():
            return [entry for path in sorted(own.glob("*.json")) for entry in read_table(path)]
    return []


def entry_for(entries: list[Entry], part: Part, mpn: str) -> Entry | None:
    """The entry that names a part: by its part number, or, for a part with no number, by its Value."""
    key, name = ("mpns", mpn) if mpn else ("values", part.value.strip())
    # a number or a value matches in either case: `rp2040` is no other part
    found = [
        e for e in entries if any(fnmatch.fnmatchcase(name.upper(), p.upper()) for p in e.data.get(key, []))
    ]
    if len(found) > 1:
        raise Refusal(f"{found[0].where} and {found[1].where} both speak of {part.ref} ({name})")
    return found[0] if found else None


def plain(name: str) -> str:
    """A pin's name without KiCad's markup: `V_{CCA}` is vcca, `~{CS}` is cs, `DI/IO_{0}` is di/io0."""
    return re.sub(r"[~{}_\s]", "", name).lower()


# ---------------------------------------------------------------- the project's own statement


@dataclass
class Stated:
    """This check's part of pins.json: what the board cannot say of itself. nets: a rail's span, with its
    source. pins: what the firmware or the circuit makes of a pin (`REF.PIN`): 1 of ROLES. pulls: a
    pull-up inside a part that the firmware switches on: net -> (REF.PIN, greatest ohms). accepted: see
    below."""

    nets: dict[str, Span] = field(default_factory=dict)
    pins: dict[str, str] = field(default_factory=dict)
    pulls: dict[str, tuple[str, float]] = field(default_factory=dict)
    # (net, high or low) -> the owner's words: a level the 2 datasheets leave open, taken on by the owner
    accepted: dict[tuple[str, str], str] = field(default_factory=dict)


def read_stated(path: Path, net: Netlist) -> Stated:
    """`path` is pins.json or its folder."""
    out = Stated()
    said = pinsfile.section(path, CHECK)
    if said is None:
        return out
    data = ratings._keys(STATED, said, (), ("nets", "pins", "pulls", "accepted"))
    for name, raw in ratings._object(f"{STATED}: nets", data.get("nets", {}), "net").items():
        here = f"{STATED}: nets: {name}"
        if name not in net.nets:
            raise Refusal(f"{here}: the schematic has no such net")
        ratings._keys(here, raw, ("volts", "source"))
        ratings._text(f"{here}: source", raw["source"])
        out.nets[name] = ratings._span(f"{here}: volts", raw["volts"])
    for key, raw in ratings._object(f"{STATED}: pins", data.get("pins", {}), "pin").items():
        here = f"{STATED}: pins: {key}"
        ref, _, number = key.partition(".")
        if (
            ref in net.parts and "*" in number
        ):  # `J1.*`: every pin of a socket whose bus carries no logic level
            keys = [f"{ref}.{n}" for n in net.parts[ref].pins if fnmatch.fnmatchcase(n, number)]
        else:
            keys = [".".join(_pin_of(here, key, net))]
        ratings._keys(here, raw, ("role", "source"))
        ratings._text(f"{here}: source", raw["source"])
        if raw["role"] not in ROLES:
            raise Refusal(f"{here}: role: one of {', '.join(ROLES)} is asked")
        if "*" in number and raw["role"] not in ("analog", "unused"):
            raise Refusal(f"{here}: a pattern of pins is stated `analog` or `unused` alone")
        for one in keys:  # a pin named by itself wins over a pattern
            if one == key or one not in data["pins"]:
                out.pins[one] = raw["role"]
    for name, raw in ratings._object(f"{STATED}: pulls", data.get("pulls", {}), "net").items():
        here = f"{STATED}: pulls: {name}"
        ratings._keys(here, raw, ("pin", "ohms", "source"))
        ratings._text(f"{here}: source", raw["source"])
        if name not in net.nets:
            raise Refusal(f"{here}: the schematic has no such net")
        ref, pin = _pin_of(here, raw["pin"], net)
        if net.parts[ref].pins[pin] != name:
            raise Refusal(f"{here}: {raw['pin']} is on {net.parts[ref].pins[pin]}, not on {name}")
        out.pulls[name] = (raw["pin"], ratings._number(f"{here}: ohms", raw["ohms"], above=0))
    accepted = data.get("accepted", [])
    if not isinstance(accepted, list):
        raise Refusal(f"{STATED}: accepted: a list is asked")
    for i, raw in enumerate(accepted, start=1):
        here = f"{STATED}: accepted {i}"
        ratings._keys(here, raw, ("net", "state", "why", "by"))
        ratings._text(f"{here}: why", raw["why"])
        if raw["state"] not in ("high", "low"):
            raise Refusal(f"{here}: state: `high` or `low` is asked")
        if not isinstance(raw["by"], str) or not ratings.OWNER_RE.fullmatch(raw["by"]):
            raise Refusal(f"{here}: by: write `the owner's decision of YYYY-MM-DD`")
        if raw["net"] not in net.nets:
            raise Refusal(f"{here}: the schematic has no net {raw['net']}")
        out.accepted[(raw["net"], raw["state"])] = f"{raw['why']} ({raw['by']})"
    return out


def _pin_of(where: str, key: object, net: Netlist) -> tuple[str, str]:
    ref, _, pin = str(key).partition(".")
    if ref not in net.parts or pin not in net.parts[ref].pins:
        raise Refusal(f"{where}: `{key}` is no pin of the schematic: write REF.PIN, as U1.5")
    return ref, pin


# ---------------------------------------------------------------- the circuit


@dataclass
class Pin:
    """1 logic pin of a chip on a signal."""

    ref: str
    number: str
    name: str
    node: str  # the node its net belongs to
    net: str
    role: str
    levels: dict | None = None  # the pin group of its part's entry
    entry: Entry | None = None
    supply: str | None = None  # the net its levels follow

    @property
    def key(self) -> str:
        return f"{self.ref}.{self.number}"

    @property
    def label(self) -> str:
        return f"{self.ref} pin {self.number}" + (f" ({self.name})" if self.name else "")


@dataclass
class Finding:
    status: str  # fail, or not judged
    rule: str
    refs: list[str]
    net: str
    text: str
    # what makes 2 findings 1: the same 2 parts, state and levels on several nets print as 1 line
    same: tuple = ()
    nets: list[str] = field(default_factory=list)  # every net a merged finding stands on

    @property
    def line(self) -> str:
        return f"{CHECK}: {self.text}" if self.status == "fail" else f"{CHECK}: not judged: {self.text}"


@dataclass
class Report:
    findings: list[Finding] = field(default_factory=list)
    held: list[str] = field(default_factory=list)
    notes: list[str] = field(default_factory=list)


def symbol_name(part: Part) -> str:
    return part.symbol.rpartition(":")[2]


def library(part: Part) -> str:
    return part.symbol.partition(":")[0]


def named_volts(name: str) -> float | None:
    """The voltage a rail's name says: +3V3 is 3.3. None for a name with none, or with 2 (5V_TO_3V3)."""
    found = NAMED_RE.findall(name.rpartition("/")[2])
    if len(found) != 1 or re.search(r"(^|/|_)-\d", name):
        return None
    whole, tenths, decimal = found[0]
    return float(decimal) if decimal else float(f"{whole}.{tenths or 0}")


def is_ground(name: str) -> bool:
    return GROUND_RE.fullmatch(name) is not None


class Circuit:
    """The netlist as this check reads it: nodes (nets a wire joins), the resistors between them, the
    rails and their spans, and the logic pins of the chips."""

    def __init__(self, net: Netlist, stated: Stated, spans: dict[str, tuple[Span, str]]) -> None:
        self.net, self.stated = net, stated
        self.kinds = {(n.ref, n.pin): n for nodes in net.nets.values() for n in nodes}
        self.leader = {name: name for name in net.nets}
        self.resistors: list[tuple[str, str, float, str]] = []  # node, node, ohms, reference
        self.unread: dict[str, str] = {}  # node -> a resistor on it whose value is no number
        self.unbought: list[tuple[str, str, str]] = []  # reference, node, node: out of the BOM
        elements: list[tuple[str, str, float | None, str, bool]] = []
        self.chips: set[str] = set()
        self.other: set[str] = set()  # transistors, diodes, sensors: a node of one takes a current
        for ref, part in net.parts.items():
            pairs = self._resistor_pairs(part)
            if pairs is not None:
                ohms = ratings.part_value(part.value)
                elements += [(a, b, ohms, ref, part.in_bom) for a, b in pairs]
            elif self._is_wire(part):
                a, b = part.pins.values()
                self._join(a, b)
            elif self._is_chip(part):
                self.chips.add(ref)
            elif self._takes_current(part):
                self.other.add(ref)
        for a, b, ohms, _, bought in elements:
            if ohms == 0 and bought:
                self._join(a, b)
        for a, b, ohms, ref, bought in elements:
            a, b = self.node(a), self.node(b)
            if a == b or ohms == 0 and bought:
                continue
            if not bought:
                self.unbought.append((ref, a, b))
            elif ohms is None:
                self.unread[a] = self.unread[b] = ref
            else:
                self.resistors.append((a, b, ohms, ref))
        self.spans: dict[str, tuple[Span, str]] = {}  # node -> its span, and what says so
        for name, span in spans.items():
            self.spans.setdefault(self.node(name), span)
        powered = {
            self.node(net.parts[ref].pins[n.pin])
            for (ref, _), n in self.kinds.items()
            if n.kind in ("power_in", "power_out") and ref in net.parts
        }
        self.rails = powered | set(self.spans)
        self.on: dict[str, list[Node]] = {}
        for name, nodes in net.nets.items():
            self.on.setdefault(self.node(name), []).extend(nodes)

    def node(self, name: str) -> str:
        while self.leader[name] != name:
            name = self.leader[name]
        return name

    def _join(self, a: str, b: str) -> None:
        a, b = self.node(a), self.node(b)
        if a != b:  # the shorter name stands for the 2: +3V3, not Net-(FB1-Pad2)
            keep, drop = sorted((a, b), key=lambda n: (n.startswith("Net-("), len(n), n))
            self.leader[drop] = keep

    def _resistor_pairs(self, part: Part) -> list[tuple[str, str]] | None:
        """The 2 ends of each resistor of a part, or None: by its symbol, or by its reference where 2
        passive pins stand on it, whatever library drew it."""
        name = symbol_name(part)
        kinds = [self.kinds[(part.ref, p)] for p in part.pins]
        if any(k.kind != "passive" for k in kinds):
            return None
        if len(part.pins) == 2:
            is_one = re.fullmatch(r"R(_US|_Small|_Small_US|es(istor)?)?(_\w*)?", name) or re.match(
                r"R\d", part.ref
            )
            varies = re.search(r"Variable|Trim|Photo|Therm|Varistor", name)
            return [tuple(part.pins.values())] if is_one and not varies else None
        ends: dict[str, list[str]] = {}
        common = [part.pins[k.pin] for k in kinds if k.name.lower() == "common"]
        for k in kinds:  # KiCad's packs name the 2 ends of resistor 1 `R1.1` and `R1.2`
            found = re.fullmatch(r"(R\d+)(?:\.[12])?", k.name)
            if found:
                ends.setdefault(found[1], []).append(part.pins[k.pin])
        if ends and common:
            return [(e, common[0]) for one in ends.values() for e in one]
        if ends and all(len(e) == 2 for e in ends.values()):
            return [(e[0], e[1]) for e in ends.values()]
        return None

    def _is_wire(self, part: Part) -> bool:
        if len(part.pins) != 2:
            return False
        name = symbol_name(part)
        if re.search(r"Open", name):  # a solder jumper drawn open joins nothing as built
            return False
        return bool(
            re.match(r"(L|FerriteBead|Fuse|Polyfuse|Jumper|SolderJumper|NetTie)(_|$|\d)", name)
            or re.match(r"(L|FB|F|JP|NT)\d", part.ref)
        )

    def _is_chip(self, part: Part) -> bool:
        """A part with a pin a chip has. A passive part, a connector and a transistor have none: KiCad
        draws a transistor's base as an input, and it has no supply pin."""
        kinds = {self.kinds[(part.ref, p)].kind for p in part.pins}
        if library(part).startswith(("Connector", "Transistor", "Power_Protection")):
            return False
        if re.match(r"(Q_|D_|LED(_|$))", symbol_name(part)) and library(part) == "Device":
            return False
        if kinds & {"power_in", "power_out"}:
            return library(part) != "power"
        if re.match(r"(Q|D|J|SW|TP|H|K|BT|Y|X|C|RV|RT|TH|RN)\d", part.ref):
            return False
        return bool(kinds & TYPED) or (re.match(r"(U|IC)\d", part.ref) is not None and len(part.pins) > 2)

    def _takes_current(self, part: Part) -> bool:
        lib = library(part)
        return lib.startswith(("Transistor", "LED", "Diode")) or bool(
            re.match(r"(Q|D|K|LS|BZ|M)\d", part.ref) or re.match(r"(Q_|D_|LED)", symbol_name(part))
        )

    def group(self, node: str) -> set[str]:
        """The nodes a resistor joins to a node, however many in a row, short of any rail."""
        seen, todo = {node}, [node]
        while todo:
            here = todo.pop()
            for a, b, _, _ in self.resistors:
                for one, other in ((a, b), (b, a)):
                    if one == here and other not in seen and other not in self.rails:
                        seen.add(other)
                        todo.append(other)
        return seen

    def solve(self, fixed: dict[str, float], extra: list, drawn: dict[str, float]) -> dict[str, float]:
        """Each node's voltage, with `fixed` nodes held, the resistors (and `extra` ones) between them,
        and the current `drawn` out of each node. A node no resistor joins to a held one is left out."""
        edges = [(a, b, r) for a, b, r, _ in self.resistors] + extra
        free: list[str] = []
        seen, todo = set(fixed), list(fixed)
        while todo:
            here = todo.pop()
            for a, b, _ in edges:
                for one, other in ((a, b), (b, a)):
                    if one == here and other not in seen and other not in self.rails:
                        seen.add(other)
                        free.append(other)
                        todo.append(other)
        at = {name: i for i, name in enumerate(free)}
        matrix = [[0.0] * len(free) for _ in free]
        right = [-drawn.get(name, 0.0) for name in free]
        for a, b, ohms in edges:
            for one, other in ((a, b), (b, a)):
                if one not in at or (other not in at and other not in fixed):
                    continue
                matrix[at[one]][at[one]] += 1 / ohms
                if other in at:
                    matrix[at[one]][at[other]] -= 1 / ohms
                else:
                    right[at[one]] += fixed[other] / ohms
        values = ratings._solve(matrix, right) if free else []
        return {**fixed, **dict(zip(free, values, strict=True))}


# ---------------------------------------------------------------- a level at a supply and a load


@dataclass
class Level:
    volts: float
    amps: float | None = None  # the load its row states; None where the row states none
    load: str = ""  # that load in the table's words, where a current alone does not say it


def _at(value: object, volts: float | None) -> float:
    if isinstance(value, dict):
        return value["times"] * volts + value.get("plus", 0)
    return float(value)


def level(group: dict, key: str, supply: float | None, span: Span | None, load: float = 0.0):
    """A pin group's level at a supply and a load: a Level, or the reason there is none. A row over a
    range holds inside it. Rows at single supplies hold between 2 of them by a line. Above the last, to
    the top of the group's `operating` range, an output is no weaker than at the last row, the low an input
    reads no lower, and the high it reads no greater a share of the supply, where that share falls over the
    group's last 2 rows. Past that, the nearest row the rail's own span takes in. Of rows at several
    loads, the lightest at or above the net's; a row that states no load holds at any."""
    rows = [row for row in group["in" if key in ("vih", "vil") else "out"] if key in row]
    fits, stops = [], []

    def lightest(some: list[dict]) -> dict | None:
        strong = [r for r in some if r.get("amps") is None or r["amps"] >= load - EPS]
        stops.extend(r["amps"] for r in some if r.get("amps") is not None and r["amps"] < load - EPS)
        return min(strong, key=lambda r: 1e9 if r.get("amps") is None else r["amps"], default=None)

    for row in rows:
        if "supply" not in row:
            fits.append((row, _at(row[key], None)))
    if supply is None:
        if not fits:
            return "nothing states its supply's voltage"
    else:
        inside = [r for r in rows if isinstance(r.get("supply"), list) and _in(supply, r["supply"])]
        fits += [(r, _at(r[key], supply)) for r in inside]
        points = sorted({r["supply"] for r in rows if isinstance(r.get("supply"), (int, float))})
        under = max((p for p in points if p <= supply + EPS), default=None)
        over = min((p for p in points if p >= supply - EPS), default=None)
        rise = 1.0
        if under is not None and over is None and supply <= group.get("operating", (0, 0))[1] + EPS:
            over = under
            if key == "vih":
                share = [_at(r[key], r["supply"]) / r["supply"] for r in rows if r["supply"] in points[-2:]]
                rise = supply / under
                if len(points) < 2 or share[-1] > share[0] + EPS:
                    under = over = None
        if (under is None) != (over is None):
            one = under if over is None else over
            under = over = one if span is not None and _in(one, span) else None
        if under is not None and over is not None:
            low = lightest([r for r in rows if r.get("supply") == under])
            high = lightest([r for r in rows if r.get("supply") == over])
            if low is not None and high is not None:
                a, b = _at(low[key], under), _at(high[key], over)
                share = 0.0 if over == under else (supply - under) / (over - under)
                share = min(1.0, max(0.0, share))
                loaded = [r for r in (low, high) if r.get("amps") is not None]
                fits.append((max(loaded, key=lambda r: r["amps"], default={}), (a + (b - a) * share) * rise))
    good = lightest([{**row, "volts": volts} for row, volts in fits])
    if good is not None:
        return Level(good["volts"], good.get("amps"), good.get("load", ""))
    if stops:
        most, takes = si(max(stops), "A"), si(load, "A")
        return f"its datasheet states the level up to {most}, and the net takes {takes}: raise the ohms on it"
    return f"its datasheet states no level at a supply of {supply:.3g} V"


def _in(volts: float, span) -> bool:
    return span[0] - EPS <= volts <= span[1] + EPS


# ---------------------------------------------------------------- the judgement


def judge(net: Netlist, mpns: dict[str, str], entries: list[Entry], stated: Stated, spans) -> Report:
    """Every driver on every signal against every chip that reads it."""
    report = Report()
    wiring = Circuit(net, stated, spans)
    pins = _pins(net, mpns, entries, stated, wiring, report)
    by_node: dict[str, list[Pin]] = {}
    for pin in pins:
        by_node.setdefault(pin.node, []).append(pin)
    _directed(pins, by_node, stated, wiring)
    lacks: dict[str, set[str]] = {}  # a part -> the pins on a signal whose levels nothing states
    unstated: dict[str, set[str]] = {}  # a supply net nothing states -> the pins judged by it
    done: set[frozenset[str]] = set()
    for node in by_node:
        if node in wiring.rails:
            _tied(node, by_node[node], wiring, report)
            continue
        group = frozenset(wiring.group(node))
        if group in done:
            continue
        done.add(group)
        here = [p for n in group for p in by_node.get(n, []) if p.role not in ("analog", "unused")]
        _signal(Signal(wiring, report, group, here, lacks, unstated))
    for ref, a, b in wiring.unbought:
        ends = [[p for n in wiring.group(node) for p in by_node.get(n, [])] for node in (a, b)]
        if all(ends) and not {a, b} & wiring.rails and wiring.group(a) != wiring.group(b):
            text = (
                f"{ref} joins {a} to {b} and is out of the BOM: nothing says whether it is fitted; put it in "
                "the BOM, or mark it DNP"
            )
            report.findings.append(Finding("not judged", "value", [ref], a, text))
    alike: dict[str, dict[str, set[str]]] = {}
    for ref, on in lacks.items():
        part = net.parts[ref]
        name = mpns.get(ref) or (symbol_name(part) if library(part).startswith("LED") else part.value)
        alike.setdefault(name or symbol_name(part), {})[ref] = on
    for name, parts in sorted(alike.items()):
        refs = sorted(parts, key=ratings._natural)
        on = sorted(parts[refs[0]], key=ratings._natural)
        text = (
            f"{_few(refs)} ({name}): nothing states the logic levels of its pin{'s' * (len(on) > 1)} "
            f"{_few(on)}: write them from its datasheet's DC characteristics in library/logic/<part>.json "
            f"(rules/logic/README.md), or state a pin that carries no logic level under `pins` of {STATED}"
        )
        report.findings.append(Finding("not judged", "levels", refs, "", text))
    for rail, on in sorted(unstated.items()):
        named = _few(sorted(on))
        refs = sorted({k.partition(".")[0] for k in on})
        if rail in net.nets:
            text = (
                f"nothing states the voltage of {rail}, the supply of {named}: state it in {STATED} as "
                f'"nets": {{"{rail}": {{"volts": [least, greatest], "source": "..."}}}}'
            )
        else:
            text = (
                f"nothing gives the voltage the levels of {named} follow, {rail}: name the pin in the symbol "
                f"as the datasheet does, or state the rail it stands on under `nets` of {STATED}"
            )
        report.findings.append(Finding("not judged", "rail", refs, rail, text))
    report.findings = _accepted(_merged(report.findings), stated, report)
    return report


def _directed(pins: list[Pin], by_node: dict[str, list[Pin]], stated: Stated, wiring: Circuit) -> None:
    """The direction of a bidirectional translator's 2 pins of 1 signal (an entry's `channels`), from the
    pins on the 2 sides: an output on 1 side drives that pin, and its other pin drives the far side. A side
    where only inputs of chips stand is driven the same way. A line with anything else on it, or 1 the
    project states, is left as it is."""
    of = {(p.ref, plain(p.name)): p for p in pins}
    for pin in pins:
        if pin.entry is None or pin.role != "io" or pin.key in stated.pins:
            continue
        pairs = [[plain(n) for n in pair] for pair in pin.entry.data.get("channels", [])]
        name = plain(pin.name)
        other = next((a if b == name else b for a, b in pairs if name in (a, b)), None)
        mate = of.get((pin.ref, other))
        if mate is None or mate.role != "io" or mate.key in stated.pins:
            continue
        group = wiring.group(pin.node)
        beside = [p for n in group for p in by_node.get(n, []) if p is not pin]
        roles = {p.role for p in beside}
        strange = any(
            n.ref not in wiring.chips and wiring._resistor_pairs(wiring.net.parts[n.ref]) is None
            for g in group
            for n in wiring.on.get(g, [])
        )
        if roles and roles <= {"output", "input"} and "output" in roles:
            pin.role, mate.role = "input", "output"
        elif roles == {"input"} and not strange:
            pin.role, mate.role = "output", "input"


def _few(names: list[str], most: int = 8) -> str:
    left = len(names) - most
    return ", ".join(names[:most]) + (f" and {left} more" if left > 0 else "")


def _merged(findings: list[Finding]) -> list[Finding]:
    """The findings, with those of 1 cause as 1: the first line, and the other nets it stands on."""
    out: list[Finding] = []
    first: dict[tuple, Finding] = {}
    also: dict[int, list[str]] = {}
    for f in findings:
        lead = first.setdefault((f.status, f.rule, *f.same), f) if f.same else f
        if lead is f:
            out.append(f)
        elif f.net != lead.net and f.net not in also.setdefault(id(lead), []):
            also[id(lead)].append(f.net)
    for f in out:
        if also.get(id(f)):
            f.text += f"; the same on {_few(also[id(f)])}"
            f.nets = [f.net, *also[id(f)]]
    return out


def _accepted(findings: list[Finding], stated: Stated, report: Report) -> list[Finding]:
    """Takes out each open level the owner took on, and fails an entry that no open level needs. An entry
    accepts what the datasheets leave open, never a level they prove wrong."""
    met, out = set(), []
    for f in findings:
        keys = [(n, f.rule) for n in (f.nets or [f.net])]
        if f.status == "not judged" and f.same and all(k in stated.accepted for k in keys):
            met.update(keys)
            report.notes.append(f"accepted: {f.text}: {stated.accepted[keys[0]]}")
        else:
            out.append(f)
            met.update(k for k in keys if f.status == "not judged" and f.same)
    for net, state in stated.accepted:
        if (net, state) not in met:
            text = f"{STATED} accepts a {state} on {net}, and no line leaves one open there: take it out"
            out.append(Finding("fail", "accepted", [], net, text))
    return out


def _pins(net, mpns, entries, stated, wiring, report) -> list[Pin]:
    """Each chip's logic pins with their role and levels: what the project states, then the part's entry,
    then the symbol's pin type. A statement a datasheet contradicts fails."""
    out = []
    by_value = []
    stated_on: dict[tuple[str, str], list[str]] = {}
    # a symbol that types its other signal pins means `passive` where it says so (a stick's switch); one
    # whose signal pins are all passive says nothing of any
    typed = {ref for (ref, _), n in wiring.kinds.items() if n.kind in TYPED}
    for ref in sorted(wiring.chips, key=ratings._natural):
        part = net.parts[ref]
        entry = entry_for(entries, part, mpns.get(ref, ""))
        if entry is not None and not mpns.get(ref):
            by_value.append(f"{ref} ({part.value})")
        nets_of: dict[str, set[str]] = {}
        for number, name in part.pins.items():
            for key in (number, plain(wiring.kinds[(ref, number)].name)):
                nets_of.setdefault(key, set()).add(name)
        halves = {plain(wiring.kinds[(ref, number)].name) for number in part.pins}
        for number, name in part.pins.items():
            node = wiring.kinds[(ref, number)]
            if node.kind in ("power_in", "power_out", "no_connect", "free") or node.open:
                continue
            group = _group_of(entry, number, plain(node.name)) if entry else None
            role = group["role"] if group else ROLE_OF_KIND.get(node.kind, "unknown")
            if group is None and (library(part).startswith("Amplifier_") or _half(plain(node.name), halves)):
                role = "analog"
            if group is None and role == "unknown" and ref in typed:
                continue
            pin = Pin(ref, number, node.name, wiring.node(name), name, role, group, entry if group else None)
            if group and "supply" in group:
                stands = (
                    [PULL_UP]
                    if group["supply"] == PULL_UP
                    else sorted(nets_of.get(plain(group["supply"]), set()))
                )
                pin.supply = stands[0] if stands else None
            said = stated.pins.get(pin.key)
            if said:
                stated_on.setdefault((ref, said), []).append(number)
                against = {
                    "input": ("output",), "open_drain": ("input", "output"),
                    "output": ("input", "open_drain"), "io": ("input", "output", "open_drain"),
                    "analog": ("input", "output", "open_drain"),
                    "unused": ("input", "output", "open_drain"),
                }[said]  # fmt: skip
                if group and role in against:
                    text = (
                        f"{STATED} states {pin.label} as `{said}`, and its datasheet gives it the levels "
                        f"of an `{role}` pin [{entry.cite(group)}]: take the statement out"
                    )
                    report.findings.append(Finding("fail", "statement", [ref], name, text))
                else:
                    pin.role = said
            out.append(pin)
    for (ref, said), numbers in stated_on.items():
        report.notes.append(f"{STATED} states {ref} pin {_few(numbers)} as `{said}`")
    if by_value:
        report.notes.append(
            f"named by their Value alone, with no part number in parts.csv: {', '.join(by_value)}: "
            "another maker's part of that name may read other levels"
        )
    return out


def _half(name: str, names: set[str]) -> bool:
    """A pin that is 1 half of a differential pair of its part (OUT+ beside OUT-, D+ beside D-): the 2
    carry a difference, no logic level of their own, unless the part's entry gives the pin levels."""
    return name[-1:] in ("+", "-") and name[:-1] + ("-" if name[-1] == "+" else "+") in names


def _group_of(entry: Entry, number: str, name: str) -> dict | None:
    """The pin group of an entry that holds a pin. The first that names it wins, so an entry names its
    odd pins before a pattern that takes the rest."""
    for group in entry.data["pins"]:
        if number in group.get("numbers", ()):
            return group
        if name and any(fnmatch.fnmatchcase(name, plain(p)) for p in group.get("names", ())):
            return group
    return None


def supply_of(pin: Pin, wiring: Circuit) -> tuple[Span, str, str] | None:
    """(span, the rail, what states it) of the supply a pin's levels follow. For a pin with no levels:
    the 1 supply its part has."""
    if pin.supply == PULL_UP:  # an I2C pin whose threshold is a share of the rail its line is pulled to
        group = wiring.group(pin.node)
        for a, b, _, _ in wiring.resistors:
            for one, other in ((a, b), (b, a)):
                if one in group and other in wiring.spans and wiring.spans[other][0][0] > 0:
                    return wiring.spans[other][0], other, wiring.spans[other][1]
        return None
    if pin.supply is not None:
        node = wiring.node(pin.supply)
        found = wiring.spans.get(node)
        return (found[0], node, found[1]) if found else None
    if pin.levels is not None and "supply" not in pin.levels:
        return None
    # a symbol may name the supply otherwise than the datasheet (VDD for VCC): a part's only one is it
    rails = {
        wiring.node(name)
        for number, name in wiring.net.parts[pin.ref].pins.items()
        if wiring.kinds[(pin.ref, number)].kind == "power_in"
    }
    rails = {r for r in rails if wiring.spans.get(r, ((1, 1), ""))[0] != (0.0, 0.0) and not is_ground(r)}
    if len(rails) != 1 or not rails <= set(wiring.spans):
        return None
    rail = rails.pop()
    return (wiring.spans[rail][0], rail, wiring.spans[rail][1])


def _tied(node: str, pins: list[Pin], wiring: Circuit, report: Report) -> None:
    """An input wired to a rail reads that rail: a high under its threshold is none."""
    span = wiring.spans.get(node)
    if span is None or span[0] == (0.0, 0.0):
        return
    for pin in pins:
        if pin.role != "input" or pin.levels is None:
            continue
        supply = supply_of(pin, wiring)
        for volts in sorted(set(supply[0])) if supply else [None]:
            read = level(pin.levels, "vih", volts, supply[0] if supply else None)
            same = supply is not None and supply[1] == node
            if isinstance(read, Level) and (volts if same else span[0][0]) < read.volts - EPS:
                text = (
                    f"{pin.label} is tied to {node}, {span[0][0]:.3g} V at the least, and reads a high from "
                    f"{read.volts:.3g} V [{pin.entry.cite(pin.levels)}]: tie it to its own supply"
                )
                report.findings.append(Finding("fail", "high", [pin.ref], node, text))
                break


@dataclass
class Signal:
    """1 signal: the nodes resistors join, and the logic pins on them."""

    wiring: Circuit
    report: Report
    group: frozenset[str]
    pins: list[Pin]
    lacks: dict[str, set[str]]
    unstated: dict[str, set[str]]


@dataclass
class Shortfall:
    margin: float
    volts: float
    needs: float
    proved: bool  # the 2 datasheets prove it: not only a row at a heavier load than the net's
    load: float
    row: Level | None  # the driver's own level, with the load its table states it at


def _signal(s: Signal) -> None:
    drivers = [p for p in s.pins if p.role in DRIVES]
    readers = [p for p in s.pins if p.role in ("input", "io") or (p.role == "open_drain" and _read(p))]
    unknown = [p for p in s.pins if p.role == "unknown"]
    # a pin of unknown type meets a logic pin of another chip: it may drive or read, and nothing says so
    for pin in unknown:
        if any(p.ref != pin.ref for p in s.pins):
            s.lacks.setdefault(pin.ref, set()).add(pin.number)
            for other in s.pins:
                if other.ref != pin.ref and other.levels is None:
                    s.lacks.setdefault(other.ref, set()).add(other.number)
    # 1 open-drain output makes the line a released one: its high is its pull-up's, whoever else is on it
    released = any(p.role == "open_drain" for p in drivers)
    # a part's own output into its own input (a regulator's feedback) is a link only where both have levels
    links = [
        (d, r)
        for d in drivers
        for r in readers
        if d.ref != r.ref or (d is not r and d.levels and r.levels and d.role == "output")
    ]
    if released and links and not _pulled(s, [d for d in drivers if d.role == "open_drain"]):
        return
    if not drivers and readers:
        _idle(s, readers)
        return
    ways: dict[frozenset[str], list[tuple[Pin, Pin, list]]] = {}
    for driver, reader in links:
        found = _link(s, driver, reader, released)
        ways.setdefault(frozenset((driver.key, reader.key)), []).append((driver, reader, found))
    # an open-drain line's high is the same for each driver: its failure is said once for a reader
    said: set[tuple] = set()
    for both in ways.values():
        fails = [w for w in both if any(f.status == "fail" for f in w[2] or [])]
        if len(both) == 2 and len(fails) == 1 and not released:
            driver, reader, found = fails[0]
            text = (
                f"{driver.label} and {reader.label} on {reader.net} can each drive, and only 1 way holds: "
                f"{found[0].text}; if the signal never runs that way, state under `pins` of {STATED} "
                f'"{driver.key}": {{"role": "input", "source": "the firmware\'s pin plan"}}'
            )
            both = [
                (
                    driver,
                    reader,
                    [Finding("not judged", "direction", [driver.ref, reader.ref], reader.net, text)],
                )
            ]
        for driver, reader, found in both:
            for f in found or []:
                key = (f.rule, f.status, reader.key, "" if released and f.rule == "high" else driver.key)
                if key not in said:
                    said.add(key)
                    s.report.findings.append(f)
            if found == []:
                s.report.held.append(f"{driver.label} on {reader.net} into {reader.label}")


def _read(pin: Pin) -> bool:
    return pin.levels is not None and "in" in pin.levels


def _pull_ups(s: Signal) -> tuple[list[tuple[str, str, float]], list[str], list[str]]:
    """(the pull-ups inside parts as resistors, the rails a resistor joins to the signal, the resistors
    with no number on it)."""
    extra = []
    for pin in s.pins:
        if pin.levels and "pull" in pin.levels and pin.supply:
            extra.append((pin.node, s.wiring.node(pin.supply), pin.levels["pull"]))
    for name, (key, ohms) in s.wiring.stated.pulls.items():
        if s.wiring.node(name) not in s.group:
            continue
        pin = next((p for p in s.pins if p.key == key), None)
        supply = supply_of(pin, s.wiring) if pin else None
        if supply:
            extra.append((s.wiring.node(name), supply[1], ohms))
    rails = [
        other
        for a, b, _, _ in s.wiring.resistors
        for one, other in ((a, b), (b, a))
        if one in s.group and other in s.wiring.rails
    ]
    rails += [rail for _, rail, _ in extra]
    return extra, rails, [s.wiring.unread[n] for n in s.group if n in s.wiring.unread]


def _pulled(s: Signal, drains: list[Pin]) -> bool:
    """Whether a line that is only pulled low has a pull-up. A line with none never reads high."""
    _, rails, unread = _pull_ups(s)
    up = [r for r in rails if r not in s.wiring.spans or s.wiring.spans[r][0][1] > 0]
    up = [r for r in up if not is_ground(r)]
    if up:
        return True
    names = ", ".join(p.label for p in drains)
    line = drains[0].net
    refs = [p.ref for p in drains]
    if unread:
        text = f"{line}: {unread[0]} stands on it, and its Value is no number: write the ohms as its Value"
        s.report.findings.append(Finding("not judged", "pull-up", [unread[0]], line, text))
        return False
    left = [ref for ref, a, b in s.wiring.unbought if s.group & {a, b}]
    why = f" ({', '.join(left)} is out of the BOM: nothing fits it)" if left else ""
    text = (
        f"{names} on {line} only pulls low, and no resistor joins {line} to a rail{why}: the line never "
        f"reads high without a pull-up; fit 1 from {line} to the supply of the part that reads it, or state "
        f"a pull-up inside a part under `pulls` of {STATED}"
    )
    s.report.findings.append(Finding("fail", "pull-up", refs, line, text))
    return False


def _idle(s: Signal, readers: list[Pin]) -> None:
    """A signal no chip drives (a button, a transistor, a cable) with a pull-up: the pull-up is its high."""
    extra, rails, _ = _pull_ups(s)
    if not any(r in s.wiring.spans and s.wiring.spans[r][0][1] > 0 for r in rails):
        return
    for reader in readers:
        if reader.levels is None or _reads_unstated(s, reader):
            continue
        found = _worst(s, None, reader, "high", extra)
        if isinstance(found, Shortfall) and found.margin < -EPS:
            # a divider or a lone pull-down can hold a line low on purpose: only a pull-up is judged
            tops = [s.wiring.spans[r][0][1] for r in rails if r in s.wiring.spans]
            if all(t > 0 for t in tops):
                s.report.findings.append(_shortfall(s, None, reader, "high", found))
        elif isinstance(found, Shortfall):
            s.report.held.append(f"the pull-up on {reader.net} into {reader.label}")


def _reads_unstated(s: Signal, pin: Pin, rows: str = "in") -> bool:
    """Whether a pin's levels follow a supply nothing states; the supply is then named, once."""
    if supply_of(pin, s.wiring) is not None or all("supply" not in r for r in pin.levels[rows]):
        return False
    if pin.supply == PULL_UP:
        rail = "the rail its line is pulled up to"
    else:
        rail = pin.supply or f"its pin {pin.levels['supply']}"
    s.unstated.setdefault(rail, set()).add(pin.key)
    return True


def _link(s: Signal, driver: Pin, reader: Pin, released: bool) -> list[Finding] | None:
    """What is wrong of 1 driver into 1 reader: its findings, none where both levels hold, and None where
    a level or a rail is not known: the part or the rail is then named once, for all its pins."""
    extra, rails, unread = _pull_ups(s)
    supply, theirs = supply_of(driver, s.wiring), supply_of(reader, s.wiring)
    refs = [driver.ref, reader.ref]
    if unread:
        text = (
            f"{reader.net}: {unread[0]} stands on it, and its Value is no number: write the ohms as its Value"
        )
        return [Finding("not judged", "value", [unread[0]], reader.net, text)]
    if reader.levels is None:
        s.lacks.setdefault(reader.ref, set()).add(reader.number)
        # the high the line can reach: the driver's supply, or the best rail a resistor joins to it
        tops = [s.wiring.spans[r][0][1] for r in rails if r in s.wiring.spans]
        known = all(r in s.wiring.spans for r in rails) and (released or supply is not None)
        if not released and supply is not None:
            tops.append(supply[0][1])
        if theirs is not None and known and tops and max(tops) < theirs[0][0] - EPS:
            what = "its pull-up" if released else f"{supply[1]}, the supply of {driver.label}"
            text = (
                f"{driver.label} drives {reader.label} on {reader.net}: a high is at most {max(tops):.3g} V "
                f"({what}), {reader.ref} is supplied at {theirs[0][0]:.3g} V ({theirs[1]}), and nothing "
                f"states from what voltage it reads a high: write its levels in library/logic/<part>.json, "
                "and fit a level shifter where its VIH is above"
            )
            return [Finding("not judged", "crossing", refs, reader.net, text)]
        if driver.levels is None:
            s.lacks.setdefault(driver.ref, set()).add(driver.number)
        return None
    if _reads_unstated(s, reader):
        return None
    out: list[Finding] = []
    whole = driver.levels is not None  # whether both states are judged
    if released:
        states = ["high"] + ["low"] * (driver.levels is not None)
    elif driver.levels is None:
        s.lacks.setdefault(driver.ref, set()).add(driver.number)
        if supply is None:
            return None
        states = ["reach"]  # its levels are not known, and its high is no more than its supply
    else:
        states = ["high", "low"]
    if driver.levels is None:
        s.lacks.setdefault(driver.ref, set()).add(driver.number)
    elif _reads_unstated(s, driver, "out"):
        states = ["high"] if released else []
        whole = False
    for state in states:
        found = _worst(s, None if released and state == "high" else driver, reader, state, extra)
        if isinstance(found, str):
            who = f"{driver.label} into {reader.label} on {reader.net}"
            what = f"{who}, a {state}: {found}"
            out.append(Finding("not judged", state, refs, reader.net, what, (*refs, state, found)))
        elif found.margin < -EPS:
            out.append(_shortfall(s, driver, reader, state, found))
    return out if out or whole else None


def _worst(s: Signal, driver: Pin | None, reader: Pin, state: str, extra: list):
    """The least margin of 1 state over the corners of the supplies: a Shortfall (its margin may be above
    0), or the reason nothing can be said. With no driver, the line is released: resistors alone hold it."""
    wiring = s.wiring
    joined = {
        other for a, b, _, _ in wiring.resistors for one, other in ((a, b), (b, a))
        if one in s.group and other in wiring.rails
    } | {rail for _, rail, _ in extra}  # fmt: skip
    for rail in sorted(joined):
        if rail not in wiring.spans:
            if is_ground(rail):
                continue
            return f"a resistor joins it to {rail}, and nothing states that rail's voltage"
    mine = supply_of(driver, wiring) if driver else None
    theirs = supply_of(reader, wiring)
    rails = joined | {x[1] for x in (mine, theirs) if x}
    span_of = {r: wiring.spans[r][0] if r in wiring.spans else (0.0, 0.0) for r in rails}
    corners = {r: set(span) for r, span in span_of.items()}
    for pin, supply, key in ((driver, mine, "out"), (reader, theirs, "in")):
        if supply is None or pin.levels is None:
            continue
        for row in pin.levels[key]:  # a row that ends inside the rail's span is a corner too
            ends = row.get("supply", [])
            for end in ends if isinstance(ends, list) else [ends]:
                if _in(end, supply[0]):
                    corners[supply[1]].add(end)
    # a transistor's or a diode's node behind a resistor takes what current it can: 0 V under a high, the
    # highest rail over a low. On the reader's or the driver's own node it is another driver, at rest.
    loaded = {
        n for n in s.group - {reader.node, driver.node if driver else reader.node}
        if any(x.ref in wiring.other for x in wiring.on.get(n, []))
    }  # fmt: skip
    leak = {}
    sign = -1.0 if state == "low" else 1.0
    for pin in s.pins:
        if pin.levels:
            leak[pin.node] = leak.get(pin.node, 0.0) + sign * pin.levels.get("leak", 0.0)
    worst: Shortfall | None = None
    names = sorted(corners)
    top = max((span[1] for span in span_of.values()), default=0.0)
    for volts in itertools.product(*(sorted(corners[n]) for n in names)):
        at = dict(zip(names, volts, strict=True))
        read = level(
            reader.levels, "vil" if state == "low" else "vih",
            at[theirs[1]] if theirs else None, theirs[0] if theirs else None,
        )  # fmt: skip
        if isinstance(read, str):
            return f"{reader.ref}: {read}"
        held = {**at, **dict.fromkeys(loaded, top if state == "low" else 0.0)}

        def reach(volts: float | None, held=held) -> tuple[float | None, float]:
            fixed = dict(held) if volts is None else {**held, driver.node: volts}
            solved = wiring.solve(fixed, extra, leak)
            if volts is None:
                return solved.get(reader.node), 0.0
            took = leak.get(driver.node, 0.0)
            for a, b, ohms in [(a, b, r) for a, b, r, _ in wiring.resistors] + extra:
                for one, other in ((a, b), (b, a)):
                    if one == driver.node and other in solved:
                        took += (volts - solved[other]) / ohms
            return solved.get(reader.node), max(0.0, sign * took)

        if driver is None:
            got, load = reach(None)
            if got is None:
                return "no resistor holds it"
            shown, row, proved = got, None, True
        else:
            rail = at[mine[1]] if mine else None
            if state == "reach":
                got, load = reach(rail)
                shown, row, proved = got, None, True
            else:
                key = "vol" if state == "low" else "voh"
                load, given = 0.0, None
                for _ in range(8):  # the row depends on the load, and the load on the row's level
                    given = level(driver.levels, key, rail, mine[0] if mine else None, load)
                    if isinstance(given, str):
                        break
                    got, now = reach(given.volts)
                    if now <= load * (1 + 1e-6) + EPS:
                        load = now  # what the net takes at the level of the row that holds it
                        break
                    load = now
                if isinstance(given, str):
                    return f"{driver.ref}: {given}"
                shown, row = got, given
                # a row at the net's own load proves a shortfall; else the driver's best level must miss. A
                # row with no load proves none: an output that carries nothing may stand nearer its rail.
                best, _ = reach(0.0 if state == "low" else (rail if rail is not None else given.volts))
                short = best is not None and (
                    best > read.volts + EPS if state == "low" else best < read.volts - EPS
                )
                proved = short or (bool(row.amps) and row.amps <= load + EPS)
        if shown is None:
            return "no resistor joins the 2 pins"
        margin = read.volts - shown if state == "low" else shown - read.volts
        if worst is None or (margin, not proved) < (worst.margin, not worst.proved):
            worst = Shortfall(margin, shown, read.volts, proved, load, row)
    return worst


def _shortfall(s: Signal, driver: Pin | None, reader: Pin, state: str, found: Shortfall) -> Finding:
    """A shortfall as a line: who drives whom, the 2 levels with their documents, and what to do."""
    theirs = supply_of(reader, s.wiring)
    mine = supply_of(driver, s.wiring) if driver else None
    reads = f"{reader.ref} reads a {'low up to' if state == 'low' else 'high from'} {found.needs:.3g} V"
    reads += f" at {theirs[1]}" if theirs else ""
    reads += f" [{reader.entry.cite(reader.levels)}]"
    low = state == "low"
    refs = [p.ref for p in (driver, reader) if p]
    same = (*refs, state, f"{found.volts:.3g}", f"{found.needs:.3g}")
    if state == "high" and (driver is None or mine is None or _is_released(s)):
        rails = sorted({r for r in _pull_ups(s)[1] if s.wiring.spans.get(r, ((0, 0), ""))[0][1] > 0})
        who = f"{driver.label} releases" if driver else "nothing but a resistor drives"
        text = (
            f"{who} {reader.net} into {reader.label}: a high is {found.volts:.3g} V at the least, from its "
            f"pull-up to {', '.join(rails)}; {reads}: move the pull-up to {theirs[1] if theirs else 'a rail'}"
            f"{' where every part on the line stands that voltage' if theirs else ''}, or lower its ohms"
        )
        return Finding("fail", "high", refs, reader.net, text, same)
    at = f" at {mine[1]}" if mine else ""
    cite = f" [{driver.entry.cite(driver.levels)}]" if driver.levels and state != "reach" else ""
    if state == "reach":
        give = f"a high is no more than its supply, {found.volts:.3g} V{at}"
    else:
        give = f"a {state} is {found.volts:.3g} V at the {'most' if low else 'least'}{at}{cite}"
    # 2 pins that may each drive: nothing on the schematic says which 1 does
    where = "where " if driver.role == "io" and reader.role == "io" else ""
    text = f"{where}{driver.label} drives {reader.label} on {reader.net}: {give}; {reads}"
    # a level shifter is no cure for a level shifter's own levels, nor for a low
    shifter = not low and not any(p.entry and "channels" in p.entry.data for p in (driver, reader))
    if not found.proved:
        row = found.row
        at = row.load or (f"at {si(row.amps, 'A')}" if row.amps else "and names no load for it")
        text += (
            f": the datasheet states that level {at}, and the net takes {si(found.load, 'A')}: fit parts "
            f"whose datasheets meet{', or a level shifter' if shifter else ''}"
        )
        return Finding("not judged", "high" if state == "reach" else state, refs, reader.net, text, same)
    text += (
        ": weaken the resistor that holds the line up, or fit a stronger driver" if low
        else f": fit {'a level shifter, ' if shifter else ''}a receiver whose VIH is lower (a TTL-input "
        "part), or supply the 2 alike"
    )  # fmt: skip
    return Finding("fail", "high" if state == "reach" else state, refs, reader.net, text, same)


def _is_released(s: Signal) -> bool:
    return any(p.role == "open_drain" for p in s.pins)


# ---------------------------------------------------------------- the rails' voltages


def rail_spans(net: Netlist, stated: Stated, rated: dict[str, Span], made: dict[str, Span]):
    """(net -> (its span, what says so), the findings of 2 files or a name that disagree): what a file
    states, then what the parts' facts make, then the number in the name."""
    out: dict[str, tuple[Span, str]] = {}
    findings = []
    for name in net.nets:
        said = named_volts(name)
        if name in stated.nets and name in rated and stated.nets[name] != rated[name]:
            a, b = stated.nets[name], rated[name]
            text = (
                f"{name}: {STATED} states {a[0]:g} to {a[1]:g} V and ratings.json {b[0]:g} to {b[1]:g} V: "
                "state it in ratings.json alone"
            )
            findings.append(Finding("fail", "statement", [], name, text))
        for spans, what in ((rated, "ratings.json"), (stated.nets, STATED), (made, "its parts' facts")):
            if name in spans:
                out[name] = (spans[name], what)
                break
        if name in out and said is not None and not _in(said, out[name][0]):
            (low, high), what = out[name]
            text = (
                f"{name}: its name says {said:g} V, and {what} {low:.4g} to {high:.4g} V: correct the 1 that "
                "is wrong, or name the net for what it holds"
            )
            findings.append(Finding("not judged", "statement", [], name, text))
        if name not in out and is_ground(name):
            out[name] = ((0.0, 0.0), "its name")
        elif name not in out and said is not None and _is_rail(net, name):
            out[name] = ((said, said), "its name")
    return out, findings


def _is_rail(net: Netlist, name: str) -> bool:
    """Whether a net named for a voltage is a rail: a `+`, or a supply pin on it. `EN_5V` is a signal."""
    return name.rpartition("/")[2].startswith("+") or any(
        n.kind in ("power_in", "power_out") for n in net.nets[name]
    )


def by_facts(
    net: Netlist, mpns: dict[str, str], project_dir: Path
) -> tuple[dict[str, Span], dict[str, Span]]:
    """(the nets ratings.json states, what the parts' facts hold the other nets at): the same sums
    `workcenter ratings` does. Files it does not take give nothing here: that command names their fault."""
    path = project_dir / "ratings.json"
    if not path.is_file():
        return {}, {}
    try:
        project = ratings.read_project(path, net)
    except (ValueError, OSError):
        return {}, {}
    try:
        folder = ratings.find_facts(project_dir)
        facts = ratings.read_facts(folder) if folder else []
        of = {r: f for r, p in net.parts.items() if (f := ratings.facts_of(facts, p, mpns.get(r, "")))}
        models = {ref: ratings.model_of(found, net.parts[ref]) for ref, found in of.items()}
        _, fed = ratings._outputs(net, of, models, project, [], [])
        spans = ratings.net_spans(net, models, project.nets, fed=fed)
        return project.nets, {k: v for k, v in spans.held.items() if k not in project.nets}
    except (ValueError, OSError, KeyError):
        return project.nets, {}


# ---------------------------------------------------------------- the ERC gate's part


def files(folder: Path) -> list[Path]:
    """The files a run on a project reads beside its schematic: `workcenter check` runs ERC again when 1
    changed."""
    out = [folder / name for name in (pinsfile.FILE, "ratings.json", "parts.csv")]
    own = next(
        (p / "library" / "logic" for p in (folder, *folder.parents) if (p / "library" / "logic").is_dir()),
        None,
    )
    # the parts' facts give a rail's voltage only where ratings.json states the nets they start from
    facts = ratings.find_facts(folder) if (folder / "ratings.json").is_file() else None
    for shelf in (own, facts):
        out += sorted(shelf.glob("*.json")) if shelf else []
    return [p for p in out if p.is_file()]


def run(net: Netlist, project_dir: Path, rows: list) -> Report:
    mpns = ratings.part_numbers(net, rows)
    for ref, part in net.parts.items():  # a part number the symbol itself carries
        number = next((v for k, v in part.fields.items() if k.upper() == "MPN" and v.strip()), "")
        if number:
            mpns.setdefault(ref, number.strip())
    stated = read_stated(project_dir, net)
    entries = read_table(TABLE)
    own = read_own(project_dir)
    notes = []
    for ref, part in net.parts.items():  # a part Via's table holds is read there, whatever a project writes
        name = mpns.get(ref, "")
        if entry_for(entries, part, name) and entry_for(own, part, name):
            notes.append(
                f"{ref}: rules/logic/levels.json holds its levels, and the project's own are not read"
            )
    ours = {id(e) for r, p in net.parts.items() if (e := entry_for(entries, p, mpns.get(r, "")))}
    if own:
        entries = [e for e in entries if id(e) in ours] + [
            e for e in own if not any(entry_for([x], p, mpns.get(r, "")) for r, p in net.parts.items()
                                      if entry_for([e], p, mpns.get(r, "")) for x in entries)
        ]  # fmt: skip
    rated, made = by_facts(net, mpns, project_dir)
    # ratings.json bounds signals too (0 to 3.6 V on a connector's pin): a net that can stand at 0 V and
    # has no supply pin on it is no rail
    rated, made = (
        {n: s for n, s in spans.items() if is_ground(n) or s[0] > 0 or s == (0.0, 0.0) or _is_rail(net, n)}
        for spans in (rated, {n: s for n, s in made.items() if _is_rail(net, n)})
    )
    spans, findings = rail_spans(net, stated, rated, made)
    report = judge(net, mpns, entries, stated, spans)
    report.findings = findings + report.findings
    report.notes += notes
    if net.absent:
        report.notes.append(f"not fitted (DNP), and on no net here: {', '.join(net.absent)}")
    return report


def gate(project, out: Path, strict: bool, cli) -> dict:
    """The ERC gate's part (tools/workcenter): red on a failure, and with --strict on what was not
    judged. Every finding, each link held and the notes go to <out>/logic-levels.json."""
    folder = out / "logic-levels"
    folder.mkdir(parents=True, exist_ok=True)
    try:
        text, stderr = pinsfile.netlist(project, out / "pins", cli)
        if text is None:
            raise Refusal(f"kicad-cli wrote no netlist: {stderr.strip()}")
        try:
            net = ratings.read_netlist(text)
        except ValueError as exc:
            raise Refusal(f"{project.sch.name}: {exc}") from None
        parts = project.dir / "parts.csv"
        report = run(net, project.dir, ratings.parts_rows([parts], cli) if parts.is_file() else [])
    except (ValueError, OSError) as exc:
        lines = [f"{CHECK}: not run: {line}" for line in str(exc).splitlines() or [repr(exc)]]
        return {"red": True, "summary": f"{CHECK}: not run", "failures": lines, "warnings": []}
    page = folder / "report.json"
    page.write_text(
        json.dumps(
            {
                "findings": [vars(f) for f in report.findings],
                "held": report.held,
                "notes": report.notes,
            },
            indent=2,
        )
        + "\n",
        encoding="utf-8",
    )
    fails = [f.line for f in report.findings if f.status == "fail"]
    left = [f.line for f in report.findings if f.status != "fail"]
    # Said only where there is something to say: ERC's summary is quoted in every board's report.
    said = fails or left
    summary = f"{CHECK}: {len(report.held)} held, {len(fails)} fail, {len(left)} not judged" if said else ""

    def cut(lines: list[str]) -> list[str]:
        more = len(lines) - SHOWN
        return lines if more <= 0 else [*lines[:SHOWN], f"{CHECK}: ... {more} more in {page}"]

    return {
        "red": bool(fails) or (strict and bool(left)),
        "summary": summary,
        "held": len(report.held),
        "failures": cut(fails) + (cut(left) if strict else []),
        "warnings": [] if strict else cut(left),
    }
