#!/usr/bin/env python3
"""powerentry — every place power enters a board held to 3 protections: a reversed source does no harm, a
fuse or a limit stands under what the way in carries, and a clamp stands where the source can surge.

The check reads the schematic's netlist and needs no statement to find an entry: a connector's net that
reaches a part's supply pin, with no part of the board driving it, is a power entry. It walks from that
connector through the parts in series (fuses, ferrites, inductors, links, diodes, transistors) and says
which protections stand before the first part that takes power. A connector that can only be a source from
outside (USB, a barrel jack, a battery holder, a terminal block, a wire pad) fails on a bare way in. A
header or a cable connector can also be fed by another board of the product: a bare way in there is `not
judged` until `power.json` says what stands behind it, under "input-protection", and fails a --strict run.

The limits stand in `rules/power/entry.json`, each with its document and page. The ERC gate prints each
finding (`gate()`, check id `input-protection`). Standard library only.
"""

from __future__ import annotations

import json
import math
import re
import xml.etree.ElementTree as ET
from collections import deque
from dataclasses import dataclass, field
from pathlib import Path

import battery
import currentpaths
import powerfile
import ratings
from ratings import Refusal

# The documents this file cites, by their ids in rules/references/index.json (`workcenter references rules`).
CITES = {
    "ti-slva139": "figure 1, page 1; figure 3, page 2",
    "ti-slva862a": "section 3.8, figure 14(c), page 9",
    "ti-sluaal8": "section 3, page 4",
    "ti-slvae37": "section 1, page 2",
    "vishay-20035": "resistance range, page 1",
}

CHECK = "input-protection"
PROJECT_FILE = powerfile.label(CHECK)  # as a line names the place: power.json under "input-protection"
RULES = Path(__file__).resolve().parent.parent / "rules" / "power" / "entry.json"
CHECKS = ("reverse", "current", "surge")
FROM = ("board", "cell", "adapter", "vehicle", "cable")
PAGE_RE = re.compile(r"\bpages? \d+")
# IEEE 315's letters for a connector and a plug (J, P), X, which many schematics give one, and the letters
# KiCad's own symbols carry for a battery (BT) and that makers' schematics give a connector (CN, CON, TB).
CONNECTOR_RE = re.compile(r"^(J|P|X|BT|CN|CON|TB|USB)\d+[A-Z]?$")
CONNECTOR_LIB_RE = re.compile(r"(^|\s)(Connector\w*|TerminalBlock\w*|Battery):")
SUPPLY_RE = re.compile(
    r"(?!.*(SENSE|SNS|DET|MON|SEL))"
    r"([ADP]?V(CC|DD|IN(?!T)|BATT?|SYS|BUS)[A-Z]*\d*(_\w+)?|[ADP]?V(MOT|M|S)\d*|V\+|BATT?)",
    re.I,
)
SWITCHED_RE = re.compile(r"(SW|LX|PH|PHASE|SWITCH|VOUT|OUT|VREG)\d*[AB]?", re.I)
BATTERY_NET_RE = re.compile(r"(^|[^A-Z])V?_?(BATT?|BATTERY|CELL|LIPO|LI-?ION)([^A-Z]|$)", re.I)
CELL_VALUE_RE = re.compile(r"^(V?BATT?(ERY)?|CELL|LI-?PO|LI-?ION)\b", re.I)
CABLE_RE = re.compile(
    r"JST|Molex|CellTab|Battery_?Tab|Wire", re.I
)  # a connector or a tab a cell's leads take
POWER_NET_RE = re.compile(r"(^|/)\+?\d+(V\d*|\.\d+V)|(^|/)V(IN|CC|DD|BAT|SYS|BUS|MOT|S)", re.I)
VOLTS_RE = re.compile(r"(?<![A-Z0-9.])\+?(\d+)(?:V(\d*)|\.(\d+)V)(?![A-Z0-9])", re.I)
AMPS_RE = re.compile(r"(?<![\w.])(\d+(?:\.\d+)?)\s*(m?)A(?![a-z])")
UNFITTED_RE = re.compile(r"\b(DNP|DNF|DNI|DNM|NOT? (FITTED|POPULATED|STUFFED))\b", re.I)
SIZE_RE = re.compile(r"_(0402|0603|0805|1206|1210|1218|2010|2512)_")
WIRES = ("wire", "switch", "ferrite", "inductor")


def _ground_name(name: str) -> bool:
    return bool(ratings.GROUND_RE.fullmatch(name.lstrip("/").replace("-", "")))


@dataclass
class Finding:
    status: str  # fail, not judged, hold, note
    text: str
    source: str = ""

    @property
    def line(self) -> str:
        head = f"{CHECK}:" if self.status in ("fail", "hold") else f"{CHECK}: {self.status}:"
        return f"{head} {self.text}" + (f" [{self.source}]" if self.source else "")


# ---------------------------------------------------------------- the rules and the project's file


class Rules:
    def __init__(self, path: Path = RULES):
        self.data = json.loads(path.read_text(encoding="utf-8"))

    def cite(self, *keys: str) -> str:
        at = self.data
        for key in keys:
            at = at[key]
        doc = self.data["documents"][at["doc"]]
        name = "USB 2.0" if at["doc"] == "usb-20" else doc["number"]
        return f"{name}, {at['where']}"

    def matches(self, group: str, text: str) -> bool:
        return bool(re.search(self.data[group]["match"], text, re.I))

    def family(self, text: str) -> str:
        found = (k for k, v in self.data["families"].items() if re.search(v["match"], text, re.I))
        return next(found, "")


@dataclass
class Stated:
    entries: dict[str, dict] = field(default_factory=dict)
    leaves: dict[str, str] = field(default_factory=dict)
    protects: dict[str, dict] = field(default_factory=dict)


def _document(at: str, data: dict) -> None:
    ratings._text(f"{at}: document", data["document"])
    if not PAGE_RE.search(ratings._text(f"{at}: where", data["where"])):
        raise Refusal(f"{at}: where: name the page, as `table 2, page 4`")


def read_stated(path: Path, net: ratings.Netlist) -> Stated:
    """This check's part of power.json: what stands behind a connector, which the board cannot say. Every
    part it names is on the board, and every excuse names its document and page."""
    part = powerfile.section(path, CHECK)
    if part is None:
        return Stated()
    name = PROJECT_FILE
    data = ratings._keys(name, part, (), ("entries", "leaves", "protects"))
    out = Stated()

    def on_board(at: str, ref: str) -> None:
        if ref not in net.parts:
            raise Refusal(f"{at}: the schematic fits no such part")

    for ref, raw in ratings._object(f"{name}: entries", data.get("entries", {}), "connector").items():
        at = f"{name}: entries: {ref}"
        on_board(at, ref)
        entry = ratings._keys(
            at, raw, ("from", "why"), ("project", "connector", "volts", "one_way", "limited", "carries")
        )
        ratings._text(f"{at}: why", entry["why"])
        if entry["from"] not in FROM:
            raise Refusal(f"{at}: from: {entry['from']!r} is none of {', '.join(FROM)}")
        if ("project" in entry) != ("connector" in entry):
            raise Refusal(f"{at}: `project` and `connector` stand together: the board, and its connector")
        if "project" in entry and entry["from"] != "board":
            raise Refusal(f"{at}: project: only an entry from a board names one")
        for key in ("project", "connector"):
            if key in entry:
                ratings._text(f"{at}: {key}", entry[key])
        if "volts" in entry:
            ratings._span(f"{at}: volts", entry["volts"])
        for key in ("one_way", "limited", "carries"):
            if key in entry:
                amps = () if key == "one_way" else ("amps",)
                ratings._keys(f"{at}: {key}", entry[key], ("document", "where", *amps))
                _document(f"{at}: {key}", entry[key])
                if amps:
                    ratings._number(f"{at}: {key}: amps", entry[key]["amps"], above=0)
        out.entries[ref] = entry
    for ref, why in ratings._object(f"{name}: leaves", data.get("leaves", {}), "connector").items():
        on_board(f"{name}: leaves: {ref}", ref)
        if ref in out.entries:
            raise Refusal(f"{name}: leaves: {ref}: `entries` says power enters there")
        out.leaves[ref] = ratings._text(f"{name}: leaves: {ref}", why)
    for ref, raw in ratings._object(f"{name}: protects", data.get("protects", {}), "part").items():
        at = f"{name}: protects: {ref}"
        on_board(at, ref)
        ratings._keys(at, raw, ("gives", "document", "where"), ("amps",))
        for given in ratings._names(f"{at}: gives", raw["gives"]):
            if given not in CHECKS:
                raise Refusal(f"{at}: gives: {given!r} is none of {', '.join(CHECKS)}")
        if ("current" in raw["gives"]) != ("amps" in raw):
            raise Refusal(f"{at}: amps: the limit goes with `current` in `gives`")
        if "amps" in raw:
            ratings._number(f"{at}: amps", raw["amps"], above=0)
        _document(at, raw)
        out.protects[ref] = raw
    return out


# ---------------------------------------------------------------- the circuit


@dataclass
class Edge:
    ref: str
    to: str
    kind: str  # wire, ferrite, inductor, fuse, resistor, diode, fet, bridge
    reverse: str = ""  # "": lets a reversed source through; "block"; else why nobody can say
    cite: tuple[str, ...] = ()


class Circuit:
    """The netlist as parts in series between nets, each part's kind from its facts, else from its symbol."""

    def __init__(self, net: ratings.Netlist, texts: dict[str, str], facts: dict, spans: dict, rules: Rules):
        self.net, self.texts, self.facts, self.spans, self.rules = net, texts, facts, spans, rules
        self.left: set[str] = set()  # the connectors power leaves at, as find_entries reads them
        self.kinds = {ref: self._kind(p) for ref, p in net.parts.items()}
        self.names = {(n.ref, n.pin): n.name for nodes in net.nets.values() for n in nodes}
        self.types = {(n.ref, n.pin): n.kind for nodes in net.nets.values() for n in nodes}
        named = {n for n in net.nets if _ground_name(n) or spans.get(n) == (0.0, 0.0)}
        for name, nodes in net.nets.items():
            # An IC's ground pin says which net is ground, whatever the net is called.
            if any(self._is_ic(n.ref) and n.kind == "power_in" and _ground_name(n.name) for n in nodes):
                named.add(name)
        self.ground = named
        for ref, kind in self.kinds.items():  # a ground behind a link or a sense resistor is ground
            p = net.parts[ref]
            if kind in ("wire", "ferrite", "resistor") and set(p.pins.values()) & named:
                if kind != "resistor" or self._shunt(ref):
                    named.update(p.pins.values())
        self.near: dict[str, list[Edge]] = {n: [] for n in net.nets}
        for ref in net.parts:
            if ref in self.kinds and not net.parts[ref].pins:
                continue
            if self.kinds[ref] in (*WIRES, "fuse", "resistor"):
                self._series(ref)
        for ref in net.parts:  # after the resistors: a transistor's gate is read through them
            if self.kinds[ref] in ("diode", "bridge"):
                self._diodes(ref)
            elif self.kinds[ref] == "fet":
                self._fet(ref)

    def _is_ic(self, ref: str) -> bool:
        return self.kinds.get(ref) == "ic"

    def is_connector(self, p: ratings.Part) -> bool:
        f = self.facts.get(p.ref)
        # A pad a wire or a cell's tab is soldered to can carry a test point's facts: they do not settle it.
        if f is not None and f.kind not in ("testpoint", "mechanical", "link"):
            return f.kind == "connector"
        text = f"{p.symbol} {p.footprint}"
        # a U in a connector's symbol is a module; a test point is one only by a connector's reference
        if CONNECTOR_RE.match(p.ref) or self.rules.family(text):
            return True
        if "TestPoint:" not in p.footprint and CABLE_RE.search(p.footprint) and CELL_VALUE_RE.match(p.value):
            return True
        return bool(CONNECTOR_LIB_RE.search(text)) and "TestPoint" not in text and not p.ref.startswith("U")

    def _kind(self, p: ratings.Part) -> str:  # noqa: PLR0911, PLR0912
        """What the part does to a current through it. The facts say first; then the symbol's name and its
        library text. The reference alone says nothing: a resistor called F1 is a resistor."""
        f = self.facts.get(p.ref)
        fact = f.kind if f is not None else ""
        name = p.symbol.split(":")[-1]
        text = f"{name} {p.footprint.split(':')[-1]} {self.texts.get(p.ref, '')}"
        if UNFITTED_RE.search(p.value):
            return "absent"
        if self.is_connector(p):
            return "connector"
        by_fact = {
            "ferrite": "ferrite", "inductor": "inductor", "link": "wire", "switch": "switch",
            "resistor": "resistor", "diode.clamp": "clamp", "transistor.mosfet": "fet", "ic": "ic",
            "testpoint": "none", "mechanical": "none",
        }  # fmt: skip
        if fact.startswith("fuse"):
            return "fuse"
        if fact.startswith("capacitor"):
            return "capacitor"
        if fact in by_fact:
            return by_fact[fact]
        if re.search(r"\b(Poly)?fuse\b", name.replace("_", " "), re.I):
            return "wire" if ratings.part_value(p.value) == 0 else "fuse"
        if re.match(r"R(_|$)", name):
            return "fuse" if re.search(r"\bfusible\b", p.value, re.I) else "resistor"
        if re.match(r"C(P)?(_|$)", name):
            return "capacitor"
        if "Ferrite" in name:
            return "ferrite"
        if re.match(r"L(_|$)", name) or "CommonMode" in name:
            return "inductor"
        if re.search(r"NetTie|Jumper", name) and not re.search(r"Open\b", name):
            return "wire"
        if re.match(r"Relay_|SW_|SW", name) or p.symbol.startswith(("Switch:", "Relay:")):
            return "switch"
        if re.search(r"Bridge", p.symbol) and re.search(r"diode|rectif", f"{p.symbol} {text}", re.I):
            return "bridge"
        if p.symbol.startswith("Power_Protection:") and re.search(r"\bESD\b", text) and len(p.pins) <= 3:
            return "none"  # an ESD diode takes a finger's charge, not a supply's surge (TI SLVAE37, page 2)
        if re.search(r"TVS|Zener|Varistor|Transient Voltage|Suppress", f"{name} {text}", re.I):
            return "clamp" if len(p.pins) <= 3 else "ic"
        if re.search(r"\bLED\b", name.replace("_", " ")) and len(p.pins) == 2:
            return "led"
        if re.search(r"MOS(FET)?\b", text.replace("_", " "), re.I) and len(set(p.pins.values())) == 3:
            return "fet"
        if re.match(r"D(_|$)", name) or p.symbol.startswith("Diode:"):
            return "diode"
        if re.match(r"Q(_|$)", name) or p.symbol.startswith("Transistor_"):
            return "transistor"
        return "none" if re.match(r"TestPoint|Fiducial|MountingHole", name) else "ic"

    def _series(self, ref: str) -> None:
        p = self.net.parts[ref]
        kind = self.kinds[ref]
        nets = list(dict.fromkeys(p.pins.values()))
        if kind == "resistor":
            kind = "wire" if ratings.part_value(p.value) == 0 else "resistor"
        if len(nets) > 2 and kind == "inductor":  # a common mode choke: pins 1-2 and 3-4
            pins = p.pins
            pairs = [(pins[a], pins[b]) for a, b in (("1", "2"), ("3", "4")) if a in pins and b in pins]
        elif len(nets) > 2 and any(n in self.ground for n in nets):
            return  # a switch that also stands on ground is no wire of a supply
        else:
            pairs = [(a, b) for i, a in enumerate(nets) for b in nets[i + 1 :]]
        for a, b in pairs:
            if a != b:
                self.near[a].append(Edge(ref, b, kind))
                self.near[b].append(Edge(ref, a, kind))

    def pin_nets(self, ref: str, *names: str) -> list[str]:
        pins = self.net.parts[ref].pins
        return list(dict.fromkeys(n for p, n in pins.items() if self.names.get((ref, p), "") in names))

    def _diode_pairs(self, ref: str) -> list[tuple[str, str]]:
        """Each diode of a part, (its anode's net, its cathode's net): by its facts, else by its pins'
        names, else for a part of 3 pins by the words `common cathode` or `common anode` of its symbol,
        whose common pin is 3 in KiCad's library. Nothing for a part none of these reads."""
        f, pins = self.facts.get(ref), self.net.parts[ref].pins
        if f is not None and f.data.get("diodes"):

            def at(end: str | list[str]) -> str:
                return next((pins[n] for n in ratings._ends(end) if n in pins), "")

            ends = [(at(d["anode"]), at(d["cathode"])) for d in f.data["diodes"]]
            return [(a, k) for a, k in ends if a and k]
        a, k = self.pin_nets(ref, "A", "A1", "A2"), self.pin_nets(ref, "K", "C", "K1", "K2")
        if a and k and min(len(a), len(k)) == 1:
            return [(x, y) for x in a for y in k]
        common = re.search(r"common (cathode|anode)", self.texts.get(ref, ""), re.I)
        if common and set(pins) == {"1", "2", "3"}:
            each = [(pins[p], pins["3"]) for p in ("1", "2")]
            return each if common[1].lower() == "cathode" else [(k, a) for a, k in each]
        return []

    def _ends(self, ref: str) -> tuple[str, str] | None:
        """The anode's and the cathode's net of a part of 1 diode."""
        pairs = self._diode_pairs(ref)
        return pairs[0] if len(pairs) == 1 else None

    def _diodes(self, ref: str) -> None:
        if self.kinds[ref] == "bridge":
            plus, minus = self.pin_nets(ref, "+"), self.pin_nets(ref, "-")
            for ac in dict.fromkeys(self.net.parts[ref].pins.values()):  # KiCad writes no name for a `~` pin
                if ac in plus or ac in minus:
                    continue
                for out in plus:
                    self.near[ac].append(Edge(ref, out, "bridge", "block", ("reverse", "diode")))
            return
        for a, k in self._diode_pairs(ref):
            if a != k and a not in self.ground and not self._switched(a, ref):
                self.near[a].append(Edge(ref, k, "diode", "block", ("reverse", "diode")))

    def _switched(self, net: str, diode: str) -> bool:
        """The diode's anode stands on a net a part of the board switches or signals on: a flyback diode, a
        clamp to a rail. No supply comes in through it."""
        for name in self.closure(net):
            for n in self.net.nets[name]:
                kind = self.kinds.get(n.ref)
                if n.ref != diode and (kind == "transistor" or (kind == "fet" and n.name in ("D", "S"))):
                    return True
                if kind == "ic" and (n.ref, n.pin) not in self.supply_pins(name):
                    return True
        return False

    def fet_pins(self, ref: str) -> tuple[str, str, str, str] | None:
        """(P or N or "", gate net, drain net, source net)."""
        f, pins = self.facts.get(ref), self.net.parts[ref].pins
        text = f"{self.net.parts[ref].symbol} {self.texts.get(ref, '')}".replace("_", " ")
        sort = "P" if re.search(r"PMOS|P-?(Channel|MOS)", text, re.I) else ""
        sort = sort or ("N" if re.search(r"NMOS|N-?(Channel|MOS)", text, re.I) else "")
        if f is not None and len(f.data.get("transistors", ())) == 1:
            t = f.data["transistors"][0]
            found = [next((pins[n] for n in ratings._ends(t[e]) if n in pins), "") for e in
                     ("gate", "drain", "source")]  # fmt: skip
        else:
            found = [(self.pin_nets(ref, e) or [""])[0] for e in ("G", "D", "S")]
        return (sort, *found) if all(found) else None

    def _tied(self, a: str, nets: set[str]) -> bool:
        """Net `a` is one of `nets`, or a resistor joins it to one."""
        return a in nets or any(e.kind in ("resistor", "wire") and e.to in nets for e in self.near[a])

    def _fet(self, ref: str) -> None:
        got = self.fet_pins(ref)
        if got is None or got[2] == got[3]:
            return
        sort, g, d, s = got
        driven = any(self._is_ic(n.ref) for n in self.net.nets[g])
        if sort == "P" or (not sort and self._tied(g, self.ground)):
            self.near[s].append(Edge(ref, d, "fet"))
            if self._tied(g, self.ground):
                how = "block" if sort else f"nothing says whether {ref} is a P-channel transistor"
                self.near[d].append(Edge(ref, s, "fet", how, ("reverse", "pmos")))
            elif driven and not self._tied(g, {s}):
                how = f"{ref}'s gate stands on an IC, and nothing says it holds {ref} off on a reversed input"
                self.near[d].append(Edge(ref, s, "fet", how))
        else:
            if d not in self.ground and s not in self.ground:
                self.near[d].append(Edge(ref, s, "fet"))
                if driven:
                    how = f"{ref}'s gate stands on an IC, and nothing says it is an ideal diode controller"
                    self.near[s].append(Edge(ref, d, "fet", how))

    # -------------------------------------------------------- walks

    def closure(self, start: str) -> set[str]:
        """The nets that are 1 wire with this one: through links, ferrites, inductors and switches."""
        seen, todo = {start}, [start]
        while todo:
            for e in self.near[todo.pop()]:
                if e.kind in WIRES and e.to not in seen and e.to not in self.ground:
                    seen.add(e.to)
                    todo.append(e.to)
        return seen

    def reach(self, starts: set[str], blocked=lambda edge, net: False) -> dict[str, tuple[str, Edge | None]]:
        """Every net a current from `starts` reaches, each with the net and the part before it. A resistor
        is passed only where it feeds (`_feeds`)."""
        seen: dict[str, tuple[str, Edge | None]] = dict.fromkeys(sorted(starts), ("", None))
        todo = deque(sorted(starts))
        while todo:
            at = todo.popleft()
            for e in self.near[at]:
                if e.to in seen or e.to in self.ground or blocked(e, at):
                    continue
                if e.kind == "resistor" and not self._shunt(e.ref) and not self._feeds(e):
                    continue
                seen[e.to] = (at, e)
                todo.append(e.to)
        return seen

    def _feeds(self, e: Edge) -> bool:
        """A resistor is the 1 way a supply pin is fed, as in a filter, or stands before a diode or a fuse; a
        pull-up to a rail and a divider's top are not."""
        others = [x for x in self.near[e.to] if x.ref != e.ref and x.kind != "resistor"]
        on = {self.kinds.get(n.ref) for n in self.net.nets[e.to]}
        if "connector" in on or self.driven({e.to}):
            return False
        return not others if self.supply_pins(e.to) else bool(others) and "ic" not in on

    def way(self, seen: dict, net: str) -> list[Edge]:
        out = []
        while seen[net][1] is not None:
            out.append(seen[net][1])
            net = seen[net][0]
        return out[::-1]

    def _shunt(self, ref: str) -> bool:
        """A resistor a supply passes: 4 terminals, or under 1 ohm, the least resistance of a chip resistor
        that is no jumper and no sense resistor (Vishay document 20035, resistance range, page 1)."""
        p = self.net.parts[ref]
        ohms = ratings.part_value(p.value)
        return len(p.pins) == 4 or (ohms is not None and ohms < 1)

    def supply_pins(self, net: str) -> list[tuple[str, str]]:
        """The supply pins on a net: by the facts' role, else KiCad's type, else the pin's name."""
        out = []
        for n in self.net.nets[net]:
            if self.kinds.get(n.ref) == "connector" and n.kind == "power_in" and not _ground_name(n.name):
                out.append((n.ref, n.pin))  # a card's slot: the card takes power there
            if not self._is_ic(n.ref):
                continue
            f = self.facts.get(n.ref)
            if f is not None and "pins" in f.data:
                role = next((p["role"] for p in f.data["pins"] if n.pin in p["numbers"]), "")
                if role == "supply":
                    out.append((n.ref, n.pin))
            elif (n.kind == "power_in" and not _ground_name(n.name)) or (
                n.kind in ("passive", "input", "unspecified", "free") and SUPPLY_RE.fullmatch(n.name)
            ):
                out.append((n.ref, n.pin))
        return out

    def harmed(self, net: str) -> list[tuple[str, str]]:
        """The other parts on a net that a reversed or a shorted supply harms: a polarized capacitor, a
        transistor's channel, an LED, a diode to elsewhere, a motor's connector is a load of its own."""
        out = []
        for n in self.net.nets[net]:
            kind, p = self.kinds.get(n.ref), self.net.parts[n.ref]
            polar = "olarized" in p.symbol or p.symbol.endswith(":CP") or "CP_" in p.footprint
            if kind in ("led", "transistor") or (kind == "capacitor" and polar):
                out.append((n.ref, n.pin))
            elif kind == "fet" and n.name in ("D", "S"):
                out.append((n.ref, n.pin))
        return out

    def driven(self, nets: set[str]) -> str:
        """The part of the board that drives one of these nets, or ""."""
        for name in sorted(nets):
            ics = [n.ref for n in self.net.nets[name] if self._is_ic(n.ref)]
            if ics and any(x.kind == "inductor" for x in self.near[name]) and self._crowbars(name):
                return ics[0]  # a buck's switch node: its diode stands on ground, its inductor is the way out
            for n in self.net.nets[name]:
                if not self._is_ic(n.ref):
                    continue
                f = self.facts.get(n.ref)
                if f is not None and "pins" in f.data:
                    role = next((p["role"] for p in f.data["pins"] if n.pin in p["numbers"]), "")
                    if role in ("regulated", "switched"):
                        return n.ref
                elif n.kind == "power_out" or (
                    n.kind in ("output", "passive") and SWITCHED_RE.fullmatch(n.name)
                ):
                    return n.ref
        return ""

    def _crowbars(self, net: str) -> str:
        """A diode or a 1-way clamp whose anode is on ground and whose cathode is on this net."""
        for n in self.net.nets[net]:
            if self.kinds.get(n.ref) in ("clamp", "diode") and self.net.parts[n.ref].in_bom:
                ends = self._ends(n.ref)
                if ends and ends[0] in self.ground and ends[1] == net:
                    return n.ref
        return ""

    def volts(self, nets: set[str], stated: dict) -> float | None:
        """The greatest voltage of the source: as the project states it, else as its net's name says."""
        found = [abs(v) for n in nets if n in self.spans for v in self.spans[n]]
        found += [abs(v) for v in stated.get("volts", ())]
        if not found:
            for n in nets:
                for m in VOLTS_RE.finditer(n.replace("_", " ")):
                    found.append(float(f"{m[1]}.{m[2] or m[3] or 0}"))
        return max(found, default=None)


# ---------------------------------------------------------------- the entries


@dataclass
class Entry:
    connectors: list[str]
    pins: list[tuple[str, str]]  # (connector, pin) on the entry's nets
    nets: set[str]  # the nets that are 1 wire with the connector's pins
    family: str
    stated: dict
    twin: Entry | None = None  # the other pole of an alternating supply


def _candidates(c: Circuit, stated: Stated) -> list[Entry]:
    """Each connector's net of a supply, connectors on 1 wire together. Ground is none."""
    out: dict[frozenset, Entry] = {}
    refs = [r for r, k in c.kinds.items() if k == "connector" or r in stated.entries]
    for ref in sorted(refs, key=ratings._natural):
        p = c.net.parts[ref]
        text = f"{p.symbol} {p.footprint} {c.texts.get(ref, '')}"
        names = {c.names.get((ref, pin), "").upper() for pin in p.pins}
        family = c.rules.family(text) or (
            "usb" if "VBUS" in names and names & {"D+", "D-", "CC1", "CC2", "CC", "DP", "DM"} else ""
        )
        power = {pin for pin in p.pins if c.names.get((ref, pin), "").upper().startswith("VBUS")}
        for pin, net in p.pins.items():
            if net in c.ground or net.startswith("unconnected-"):
                continue
            if family == "usb" and power and pin not in power:
                continue  # a port's signals: its power comes in on VBUS
            if c.types[ref, pin] == "power_in" and not family and ref not in stated.entries:
                continue  # a slot's supply pin takes power: it is behind an entry, not one
            wire = frozenset(c.closure(net))
            entry = out.setdefault(wire, Entry([], [], set(wire), "", {}))
            entry.pins.append((ref, pin))
            if ref not in entry.connectors:
                entry.connectors.append(ref)
            # the family that can only be a source speaks for the net; a stated one speaks before it
            strong = family if family in ("usb", "battery", "jack") else ""
            if strong or not entry.family:
                entry.family = strong or family
            if ref in stated.entries:
                entry.stated = stated.entries[ref]
                entry.connectors.sort(key=lambda r: r not in stated.entries)
    for e in out.values():
        parts = [c.net.parts[r] for r in e.connectors]
        named = any(BATTERY_NET_RE.search(n) for n in e.nets)
        if not e.family and any(
            CABLE_RE.search(p.footprint) and (named or CELL_VALUE_RE.match(p.value)) for p in parts
        ):
            e.family = "cell"
    return list(out.values())


def _takes(c: Circuit, seen: dict) -> list[tuple[str, str, str]]:
    """The supply pins a walk reached: (part, pin, net)."""
    return [(ref, pin, net) for net in seen for ref, pin in c.supply_pins(net)]


def _harmed(c: Circuit, seen: dict, e: Entry) -> list[tuple[str, str, str]]:
    """The parts with no supply pin that a source here harms. A terminal or a wire is read as a supply only
    by its net's name: a motor's terminal stands on transistors too. The way from a source to another
    connector is a load: a board that holds nothing else has its fuse there or nowhere."""
    if not (
        e.family in ("usb", "jack", "battery", "cell") or e.stated or any(map(POWER_NET_RE.search, e.nets))
    ):
        return []
    series = {x.ref for net in seen for x in c.near[net]}  # a part in the way is no load of its own
    out = [(ref, pin, net) for net in seen for ref, pin in c.harmed(net) if ref not in series]
    if e.family in ("terminal", "wire") or (e.stated and not e.family):
        out += [
            (n.ref, n.pin, net) for net in seen for n in c.net.nets[net]
            if c.kinds.get(n.ref) == "connector" and n.ref != e.connectors[0]
        ]  # fmt: skip
    if e.family in ("usb", "jack", "battery", "cell"):
        own = {
            r for r in e.connectors
            if c.rules.family(f"{c.net.parts[r].symbol} {c.net.parts[r].footprint}")
            or CELL_VALUE_RE.match(c.net.parts[r].value) or r in _cell_leads(c, e)
        }  # fmt: skip
        out += [
            (n.ref, n.pin, net) for net in seen for n in c.net.nets[net]
            if (c.kinds.get(n.ref) == "connector" and n.ref not in own)
            or (c.kinds.get(n.ref) == "ic" and not _ground_name(n.name) and n.kind != "power_out")
        ]  # fmt: skip
    return out


def _cell_leads(c: Circuit, e: Entry) -> set[str]:
    """The connectors of a cell's net a cell's leads take; the first of them when none is named so."""
    leads = {r for r in e.connectors if CABLE_RE.search(c.net.parts[r].footprint)}
    return leads or set(e.connectors[:1])


def find_entries(c: Circuit, stated: Stated) -> tuple[list[Entry], list[Entry], list[Finding]]:
    """The places power enters: a connector's net that reaches a part that takes power, and that no part of
    the board drives. A net behind another entry is fed by it. Second, the entries a stated `leaves`
    denies, each a failure."""
    notes: list[Finding] = []
    quiet: list[str] = []
    found: list[tuple[Entry, dict]] = []
    for e in _candidates(c, stated):
        seen = c.reach(e.nets)
        world = e.family in ("usb", "jack", "battery", "terminal", "wire")
        if not (_takes(c, seen) or (_harmed(c, seen, e))):
            if world:
                quiet += [r for r in e.connectors if r not in quiet]
            continue
        cell = e.family in ("battery", "cell") or e.stated.get("from") == "cell"
        # a net the board drives, or reaches as a wire or through a load switch or a fuse, is an output
        same = c.reach(e.nets, lambda x, _n: x.kind in ("diode", "bridge", "resistor") or x.reverse != "")
        by = c.driven(set(same))
        if by and not cell and not e.stated:
            notes.append(Finding("note", f"{'/'.join(e.connectors)}: {by} drives it: power leaves there"))
            c.left.update(e.connectors)
            continue
        found.append((e, seen))
    supplied = {r for e, seen in found if _takes(c, seen) for r in e.connectors}
    found = [(e, s) for e, s in found if _takes(c, s) or not set(e.connectors) & supplied]
    roots: list[Entry] = []
    denied: list[Entry] = []
    spoken = {r for e, _ in found for r in e.connectors}
    for ref in quiet:
        if ref not in spoken:
            says = f"{ref}: no part that takes power is behind it, by the parts' symbols and facts"
            alone = not found and not c.driven(set(c.net.nets)) and any(c.supply_pins(n) for n in c.net.nets)
            notes.append(Finding("not judged" if alone else "note", says))
    for e, seen in found:
        strong = e.family in ("usb", "battery", "jack", "cell") or e.stated
        ahead = [o for o, reached in found if o is not e and set(reached) & e.nets and not set(seen) & o.nets]
        own = any(c.supply_pins(n) for n in e.nets)
        ahead += [
            o for o, reached in found
            if o is not e and o not in ahead and own and set(reached) & e.nets
            and not any(c.supply_pins(n) for n in o.nets)
        ]  # fmt: skip
        if ahead and not strong:
            by = "/".join(ahead[0].connectors)
            notes.append(Finding("note", f"{'/'.join(e.connectors)}: fed by the entry at {by}"))
            continue
        left = [r for r in e.connectors if r in stated.leaves]
        if left and len(left) == len(e.connectors):
            denied.append(e)
            net = c.net.parts[left[0]].pins[next(p for r, p in e.pins if r == left[0])]
            notes.append(
                Finding(
                    "fail",
                    f"{'/'.join(left)} ({net}): {PROJECT_FILE} says power leaves there, and no part of the "
                    f"board drives {net}: name the connector it enters at under `entries`",
                )
            )
            continue
        c.left.update(left)
        if left and not e.stated:
            e.connectors = [r for r in e.connectors if r not in stated.leaves]
            e.pins = [(r, p) for r, p in e.pins if r in e.connectors]
        roots.append(e)
    return roots, denied, notes


def _pair(c: Circuit, entries: list[Entry]) -> None:
    """2 entries on the 2 alternating pins of 1 bridge are the poles of 1 supply."""
    by: dict[str, Entry] = {}
    for e in entries:
        for net, _ in ((n, 0) for n in c.reach(e.nets)):
            for edge in c.near[net]:
                if edge.kind == "bridge":
                    if edge.ref in by and by[edge.ref] is not e:
                        e.twin, by[edge.ref].twin = by[edge.ref], e
                    by.setdefault(edge.ref, e)


# ---------------------------------------------------------------- the 3 protections


@dataclass
class Verdict:
    state: str  # hold, fail, unsure
    text: str
    source: str = ""


class Judge:
    def __init__(self, c: Circuit, stated: Stated, rules: Rules):
        self.c, self.stated, self.rules = c, stated, rules
        self.volts: float | None = None

    def bought(self, ref: str) -> bool:
        return self.c.net.parts[ref].in_bom

    def gives(self, ref: str, what: str) -> dict | None:
        raw = self.stated.protects.get(ref)
        return raw if raw is not None and what in raw["gives"] else None

    def _first(self, seen: dict, takes: list) -> tuple[str, str, str]:
        return min(takes, key=lambda t: (len(self.c.way(seen, t[2])), ratings._natural(t[0]), t[1]))

    def _taking(self, e: Entry, seen: dict, what: str) -> list[tuple[str, str, str]]:
        """What takes power on this walk and is not stated to protect itself against `what`."""
        c = self.c
        returns = _returns(c, e)
        for ref in self.stated.protects:  # a cell's protector opens the return, for everything behind it
            if (
                self.gives(ref, what)
                and returns & set(c.net.parts[ref].pins.values())
                and not self._entered(e)
            ):
                return []
        takes = _takes(self.c, seen)
        takes += _harmed(self.c, seen, e) if what == "reverse" or not takes else []
        return [t for t in takes if self.gives(t[0], what) is None]

    def _entered(self, e: Entry) -> bool:
        """The connector stands on ground too: its return does not pass through a protector."""
        c = self.c
        return bool({n for r, p in e.pins for q, n in c.net.parts[r].pins.items()
                     if c.names.get((r, q)) != "MountPin"} & c.ground)  # fmt: skip

    # ------------------------------------------------ a reversed source

    def reverse(self, e: Entry) -> Verdict:  # noqa: PLR0911
        c, rules = self.c, self.rules
        if e.family == "usb":
            return Verdict("hold", "its plug fits 1 way", rules.cite("reverse", "usb"))
        way = e.stated.get("one_way")
        if way is not None:
            loose = [
                r for r in e.connectors
                if rules.matches("either_way", f"{c.net.parts[r].symbol} {c.net.parts[r].footprint}")
            ]  # fmt: skip
            if loose:
                fp = c.net.parts[loose[0]].footprint
                return Verdict(
                    "fail",
                    f"{PROJECT_FILE} says {loose[0]} takes its plug 1 way, and {fp} does not: "
                    f"{rules.data['either_way']['says']}: fit a series diode or a P-channel "
                    "transistor behind it",
                    rules.cite("reverse"),
                )
            return Verdict("hold", "its plug fits 1 way", f"{way['document']}, {way['where']}")
        if (low := self._low_side(e)) is not None:
            return low
        crowbars: set[str] = set()

        # A diode from ground behind a fuse carries a reversed source, and the fuse opens (TI SLVA862A,
        # section 3.8, figure 14(c), page 9).
        def blocked(edge: Edge, _net: str) -> bool:
            if edge.reverse == "block" and self.bought(edge.ref):
                return True
            if edge.kind == "fuse" and self.bought(edge.ref) and (d := c._crowbars(edge.to)):
                crowbars.add(f"{edge.ref} and {d}")
                return True
            return False

        seen = c.reach(e.nets, blocked)
        takes = [t for t in self._taking(e, seen, "reverse") if not self._survives(t)]
        if not takes:
            if crowbars:
                return Verdict("hold", ", ".join(sorted(crowbars)), rules.cite("reverse", "crowbar"))
            return Verdict("hold", "a part blocks it", rules.cite("reverse"))
        ref, pin, net = self._first(seen, takes)
        passed = c.way(seen, net)
        for edge in passed:
            if edge.reverse not in ("", "block"):
                return Verdict(
                    "unsure",
                    f"{edge.reverse}: name the IC under `protects` in {PROJECT_FILE} with `reverse`, its "
                    "datasheet and the page",
                    rules.cite("reverse", "controller"),
                )
        said = f"a reversed source reaches {ref} pin {pin} ({net})"
        for edge in passed:
            if edge.kind == "fet" and not edge.reverse and c.fet_pins(edge.ref)[0] == "P":
                said += (
                    f" through {edge.ref}, whose source stands at the input: turn it, the drain at the input"
                )
                return Verdict("fail", said, rules.cite("reverse", "pmos"))
            if edge.reverse == "block":
                said += f", and {edge.ref} that would block it is excluded from the BOM: put it back"
                return Verdict("fail", said, rules.cite("reverse"))
        said += (
            ": fit a diode in series, its anode at the connector, or a P-channel transistor, its drain at "
        )
        return Verdict("fail", said + "the connector and its gate on ground", rules.cite("reverse"))

    def _survives(self, take: tuple[str, str, str]) -> bool:
        """The part's own facts give the pin the whole input reversed: its least absolute limit."""
        f = self.c.facts.get(take[0])
        if f is None or self.volts is None:
            return False
        pin = next((p for p in f.data.get("pins", ()) if take[1] in p["numbers"]), {})
        least = (pin.get("abs") or [None])[0]
        return isinstance(least, (int, float)) and least <= -self.volts

    def _low_side(self, e: Entry) -> Verdict | None:
        """An N-channel transistor between the connector's return and the board's ground."""
        c = self.c
        for ref in e.connectors:
            nets = set(c.net.parts[ref].pins.values())
            if nets & c.ground:
                continue
            for q, kind in c.kinds.items():
                got = c.fet_pins(q) if kind == "fet" else None
                if got is None or got[0] == "P" or not {got[2], got[3]} & nets or not self.bought(q):
                    continue
                _, g, d, s = got
                fed = set(c.reach(e.nets))
                if d in nets and s in c.ground and c._tied(g, fed):
                    return Verdict("hold", f"{q} opens the return", self.rules.cite("reverse", "nmos"))
        return None

    # ------------------------------------------------ over-current

    def current(self, e: Entry) -> tuple[Verdict, list[str]]:
        """The verdict, and the fuses it stands on."""
        c, rules = self.c, self.rules
        if e.family == "usb" and not any(c.kinds[x.ref] == "fuse" for n in e.nets for x in c.near[n]):
            u = rules.data["current"]["usb"]
            return Verdict("hold", f"the port limits it to {u['amps']:g} A", rules.cite("current", "usb")), []
        fuses: list[str] = []

        def blocked(edge: Edge, _net: str) -> bool:
            if edge.kind == "fuse" and self.bought(edge.ref):
                if edge.ref not in fuses:
                    fuses.append(edge.ref)
                return True
            return edge.kind == "resistor" and self._holds_a_short(edge.ref)

        seen = c.reach(e.nets, blocked)
        takes = self._taking(e, seen, "current")
        if not takes:
            for ref, raw in self.stated.protects.items():
                if "current" in raw["gives"] and any(ref == t[0] for t in _takes(c, seen)):
                    fuses.append(ref)
            return Verdict("hold", ", ".join(fuses) or "a resistor holds it", rules.cite("current")), fuses
        if e.twin is not None and any(
            c.kinds[x.ref] == "fuse" for n in c.reach(e.twin.nets) for x in c.near[n]
        ):
            return Verdict("hold", "the other pole's fuse", rules.cite("current")), []
        if (held := e.stated.get("limited")) is not None:
            says = f"the source gives {held['amps']:g} A at the most"
            return Verdict("hold", says, f"{held['document']}, {held['where']}"), []
        ref, pin, net = self._first(seen, takes)
        for edge in c.way(seen, net):
            if edge.kind == "fuse":
                said = (
                    f"{edge.ref} on the way to {ref} is excluded from the BOM, so nobody buys it: put it back"
                )
                return Verdict("fail", said, rules.cite("current")), []
        said = (
            f"no fuse or current limit stands before {ref} pin {pin} ({net}): fit a fuse "
            "behind the connector, "
            f"or state the source's own limit as `limited` in {PROJECT_FILE}"
        )
        return Verdict("fail", said, rules.cite("current")), []

    def _holds_a_short(self, ref: str) -> bool:
        """A resistor in series stands the whole input across it: V^2 / R within its rated heat, from its
        facts, else from its size (rules/power/entry.json)."""
        p, f = self.c.net.parts[ref], self.c.facts.get(ref)
        ohms = ratings.part_value(p.value)
        size = SIZE_RE.search(p.footprint)
        watts = f.data.get("watts") if f is not None else None
        watts = watts or self.rules.data["current"]["resistor"]["watts"].get(size[1] if size else "")
        return bool(ohms and watts and self.volts is not None and self.volts**2 / ohms <= watts)

    def fuse_amps(self, ref: str) -> float | None:
        if (raw := self.stated.protects.get(ref)) is not None and "amps" in raw:
            return float(raw["amps"])
        f = self.c.facts.get(ref)
        if f is not None and isinstance(f.data.get("amps"), (int, float)):
            return float(f.data["amps"])
        m = AMPS_RE.search(self.c.net.parts[ref].value)
        return float(m[1]) / (1000 if m[2] else 1) if m else None

    def contact(self, e: Entry) -> dict | None:
        """What 1 contact of the entry's connectors carries where no file states it: the row current-paths
        holds the same footprint to (rules/copper/current-paths.json), the least of them, or nothing when
        1 of the connectors has no row."""
        limits = currentpaths.read_limits()
        rows = [limits.contact(self.c.net.parts[ref].footprint) for ref in e.connectors]
        if not rows or None in rows:
            return None
        amps, where = min(rows)
        return {"amps": amps, "document": where, "where": "the rule file rules/copper/current-paths.json"}

    def sizes(self, e: Entry, fuses: list[str], copper) -> list[Verdict]:
        """Each fuse under what the connector, the source and the tracks carry."""
        out = []
        for ref in fuses:
            amps = self.fuse_amps(ref)
            if amps is None:
                said = f"{ref}'s Value and facts hold no rated current: write it in the Value, as `500mA`"
                out.append(Verdict("unsure", said, self.rules.cite("current")))
                continue
            f = self.c.facts.get(ref)
            rated = f.data.get("volts") if f is not None and f.kind.startswith("fuse") else None
            if rated is not None and self.volts is not None and rated < self.volts:
                said = (
                    f"{ref} is rated {rated:g} V and the source reaches {self.volts:g} V: fit one "
                    "rated over it"
                )
                out.append(Verdict("fail", said, f.source))
            contact = e.stated.get("carries") or self.contact(e)
            for held, what in (
                (contact, "the connector carries"),
                (e.stated.get("limited"), "the source gives"),
            ):
                if held is not None and amps > held["amps"]:
                    said = (
                        f"{ref} is {amps:g} A and {what} {held['amps']:g} A: fit a fuse of "
                        f"{held['amps']:g} A "
                        "or less"
                    )
                    out.append(Verdict("fail", said, f"{held['document']}, {held['where']}"))
            if contact is None:
                said = (
                    f"{ref} is {amps:g} A, and nothing says what {'/'.join(e.connectors)} carries: state "
                    f"`carries` in {PROJECT_FILE} from its datasheet"
                )
                out.append(Verdict("unsure", said))
            out += copper(ref, amps, e) if copper else []
        return out

    # ------------------------------------------------ surge

    def surge(self, e: Entry) -> list[Verdict]:  # noqa: PLR0911
        c, rules = self.c, self.rules
        data = rules.data["surge"]
        vehicle = e.stated.get("from") == "vehicle"
        seen = c.reach(e.nets)
        nets = [n for n in seen if all(x.kind != "resistor" or c._shunt(x.ref) for x in c.way(seen, n))]
        clamps, turned, unbought = self._clamps(nets, e)
        snub = "" if vehicle else self._snubber(nets)
        cite = rules.cite("surge", "vehicle") if vehicle else rules.cite("surge")
        out = []
        if clamps:
            for ref in clamps:
                f = c.facts.get(ref)
                standoff = f.data.get("volts_standoff") if f is not None else None
                if standoff is not None and self.volts is not None and standoff < self.volts:
                    said = (
                        f"{ref} stands off {standoff:g} V, and the source reaches "
                        f"{self.volts:g} V: fit one that "
                        f"stands off {self.volts:g} V or more"
                    )
                    out.append(Verdict("fail", said, rules.cite("surge", "standoff")))
            return out or [Verdict("hold", ", ".join(clamps), cite)]
        if turned:
            said = (
                f"{turned[0]} stands the wrong way round, its anode on {turned[1]}: turn it, the "
                "cathode there"
            )
            return [Verdict("fail", said, cite)]
        takes = self._taking(e, seen, "surge")
        if snub or (not takes and _takes(c, seen)):
            return [Verdict("hold", snub or "the part that takes it is stated to stand it", cite)]
        volts = self.volts
        if e.family == "usb" and volts is None:
            volts = data["over_volts"]
        if volts is None and not vehicle:
            said = (
                "nothing says the source's voltage: state its net in ratings.json, or `volts` in "
                f"{PROJECT_FILE}"
            )
            return [Verdict("unsure", said, cite)]
        if vehicle or volts > data["over_volts"]:
            of = "a vehicle's supply" if vehicle else f"a source of {volts:g} V"
            left = f" ({unbought} is excluded from the BOM)" if unbought else ""
            more = "" if vehicle else ", or a snubber of a resistor and a capacitor in series"
            said = (
                f"{of} surges and no clamp stands from its way in to ground{left}: fit a TVS "
                "diode, its cathode on "
                f"the supply and its stand-off voltage over the source's greatest{more}"
            )
            return [Verdict("fail", said, cite)]
        if e.family == "usb":
            need = data["usb"]["farads"]
            have = self._farads(nets)
            if have < need * (1 - 1e-9):
                said = (
                    f"{ratings.si(have, 'F') if have else 'no capacitor'} stands from VBUS to ground: fit "
                    f"{ratings.si(need, 'F')} or more"
                )
                return [Verdict("fail", said, rules.cite("surge", "usb"))]
            return [Verdict("hold", f"{ratings.si(have, 'F')} on VBUS", rules.cite("surge", "usb"))]
        return [Verdict("hold", f"the source is {volts:g} V, not over {data['over_volts']:g} V", cite)]

    def _clamps(self, nets: list[str], e: Entry) -> tuple[list[str], tuple[str, str] | None, str]:
        c = self.c
        low = c.ground | (set(c.reach(e.twin.nets)) if e.twin is not None else set())
        found, turned, unbought = [], None, ""
        for net in nets:
            for n in c.net.nets[net]:
                if c.kinds.get(n.ref) != "clamp" or n.ref in found:
                    continue
                if not set(c.net.parts[n.ref].pins.values()) & (low - {net}):
                    continue
                if not self.bought(n.ref):
                    unbought = n.ref
                    continue
                ends = c._ends(n.ref)
                if ends is not None and ends[0] == net and ends[1] in c.ground:
                    turned = (n.ref, net)
                    continue
                found.append(n.ref)
        return found, turned, unbought

    def _snubber(self, nets: list[str]) -> str:
        """A resistor and a capacitor in series to ground (TI SLUAAL8, section 3, page 4)."""
        c = self.c
        for net in nets:
            for edge in c.near[net]:
                if edge.kind != "resistor" or not self.bought(edge.ref):
                    continue
                others = [n.ref for n in c.net.nets[edge.to] if n.ref != edge.ref]
                if len(others) == 1 and c.kinds[others[0]] == "capacitor" and self.bought(others[0]):
                    if set(c.net.parts[others[0]].pins.values()) & c.ground:
                        return f"{edge.ref} and {others[0]}"
        return ""

    def _farads(self, nets: list[str]) -> float:
        c, total = self.c, 0.0
        for ref in sorted({n.ref for net in nets for n in c.net.nets[net]}):
            if c.kinds.get(ref) == "capacitor" and self.bought(ref):
                if set(c.net.parts[ref].pins.values()) & c.ground:
                    total += ratings.part_value(c.net.parts[ref].value.split()[0] if
                                                c.net.parts[ref].value.split() else "") or 0.0  # fmt: skip
        return total


# ---------------------------------------------------------------- the copper


def copper_judge(pcb: Path | None, c: Circuit, rules: Rules):
    """(fuse, amps, entry) -> a verdict for the narrowest track from the connector to the fuse and from the
    fuse to the next part in series, on the widest way the copper offers. A track fails when the fuse's
    rated current, which the fuse passes for ever, is over what the standard's model gives the track at
    the greatest temperature rise it is written for."""
    if pcb is None:
        return None
    import boardrules
    import layoutrules

    board = boardrules.read_board(pcb.read_text(encoding="utf-8"))
    pack = boardrules.read_pack(boardrules.find_pack(rules.data["copper"]["pack"], pcb.parent)[0])
    model = pack.current["model"]
    if not board.tracks:
        return None

    def carries(width: float, layer: str) -> float | None:
        foil = board.cu_um.get(layer)
        made = next((m for d, m in pack.current["copper"]["rows"] if foil and abs(d - foil) < 0.05), None)
        if made is None:
            return None
        share = pack.current["outer_share"] if board.outer(layer) else 1.0
        return share * boardrules.amps_for(width * made / 1000, model["most_rise_c"], model)

    def narrowest(net: str, a: set, b: set) -> tuple[float, str, float, tuple] | None:
        """(amps, layer, width, place) of the weakest track on the strongest way from pads a to pads b."""
        import heapq

        copper = layoutrules.Copper(board, net)
        pads = [p for p in board.pads if p.net == net]
        starts = {copper.node(p) for p in pads if (p.ref, p.number) in a or p.ref in a}
        ends = {copper.node(p) for p in pads if p.ref in b}
        best = {n: (math.inf, "", 0.0, (0.0, 0.0)) for n in starts}
        heap = [(-math.inf, i, n) for i, n in enumerate(starts)]
        count = len(heap)
        while heap:
            amps, _, node = heapq.heappop(heap)
            if -amps < best[node][0]:
                continue
            if node in ends:
                return None if best[node][0] == math.inf else best[node]
            for nxt, _length, width, layer, xa, _xb in copper.adj.get(node, []):
                can = carries(width, layer)
                here = best[node]
                if can is not None and can < here[0]:
                    here = (can, layer, width, xa)
                if here[0] > best.get(nxt, (-1.0,))[0]:
                    best[nxt] = here
                    count += 1
                    heapq.heappush(heap, (-here[0], count, nxt))
        return None

    def judge(fuse: str, amps: float, e: Entry) -> list[Verdict]:
        if c.kinds.get(fuse) != "fuse":
            return []
        pairs = []
        for net in dict.fromkeys(c.net.parts[fuse].pins.values()):
            if net in e.nets:
                series = {x.ref for x in c.near[net] if x.kind in WIRES}
                pairs.append((net, series | set(e.pins)))
            else:
                pairs.append((net, {x.ref for x in c.near[net] if x.kind != "resistor" and x.ref != fuse}
                              or {r for r, _ in c.supply_pins(net)}))  # fmt: skip
        out = []
        for net, others in pairs:
            weak = narrowest(net, others, {fuse}) if others else None
            if weak is not None and amps > weak[0]:
                can, layer, width, at = weak
                out.append(
                    Verdict(
                        "fail",
                        f"{fuse} is {amps:g} A, and the track of {net} at ({at[0]:g}, "
                        f"{at[1]:g}) mm on {layer}, "
                        f"{width:g} mm wide, carries {can:.3g} A at a rise of "
                        f"{model['most_rise_c']} C: widen the "
                        "track or fit a smaller fuse",
                        pack.cite(
                            model["where"], pack.current["outer_where"], pack.current["copper"]["where"]
                        ),
                    )
                )
        return out

    return judge


# ---------------------------------------------------------------- a board


def descriptions(text: str) -> dict[str, str]:
    """Each part's description and keywords, as its symbol's library wrote them into the netlist: what says
    a transistor's channel and a clamp's kind."""
    out = {}
    for comp in ET.fromstring(text).findall("components/comp"):
        source = comp.find("libsource")
        words = [source.get("description", "")] if source is not None else []
        words += [p.get("value", "") for p in comp.findall("property") if p.get("name") == "ki_keywords"]
        out[comp.get("ref", "")] = " ".join(words)
    return out


def _spans(path: Path, net: ratings.Netlist) -> dict[str, tuple[float, float]]:
    """The voltage of each net ratings.json states. A file `ratings` refuses is `ratings`' to report."""
    try:
        return ratings.read_project(path, net).nets if path.is_file() else {}
    except (ValueError, OSError):
        return {}


def _facts(project_dir: Path, net: ratings.Netlist, cli) -> dict:
    folder = ratings.find_facts(project_dir)
    if folder is None:
        return {}
    try:
        library = ratings.read_facts(folder)
        parts = [p for p in (project_dir / "parts.csv",) if p.is_file()]
        mpns = ratings.part_numbers(net, ratings.parts_rows(parts, cli))
        return {r: f for r, p in net.parts.items() if (f := ratings.facts_of(library, p, mpns.get(r, "")))}
    except (ValueError, OSError):  # a facts file `ratings` refuses is `ratings`' to report
        return {}


def judge(  # noqa: PLR0913
    net: ratings.Netlist,
    texts: dict[str, str],
    stated: Stated,
    facts: dict | None = None,
    spans: dict | None = None,
    pcb: Path | None = None,
    feeder=None,
    cells: dict[str, dict] | None = None,
) -> list[Finding]:
    """Every power entry of a board, each protection a finding. `feeder(entry)` judges the board that
    `project` names: "" when it holds, else why not. `cells`: the connectors battery-safety judges as a
    cell's (battery.judged_cells). That check holds a reversed cell, and a lithium cell's interrupter by
    the cell's own rules: a protector with an over-current cut-off stands for a fuse there. Here such a way
    in is held to its surge, at the voltage the cell is stated with, and to a fuse only where that check
    holds no interrupter (a cell of another chemistry): 1 fault is 1 line."""
    cells = cells or {}
    rules = Rules()
    c = Circuit(net, texts, facts or {}, spans or {}, rules)
    entries, denied, out = find_entries(c, stated)
    for e in entries:  # the connector a finding names: the one stated, else the one that can only be a source
        lead = [r for r in e.connectors if r in stated.entries] or [
            r for r in e.connectors if rules.family(f"{net.parts[r].symbol} {net.parts[r].footprint}")
            or CELL_VALUE_RE.match(net.parts[r].value)
        ]  # fmt: skip
        if lead:
            e.connectors.sort(key=lambda r: r not in lead)
            e.pins.sort(key=lambda p: p[0] != e.connectors[0])
    _pair(c, entries)
    names = {r for e in entries for r in e.connectors}
    for ref in stated.entries:
        if ref not in names:
            out.append(
                Finding(
                    "fail",
                    f"{ref}: {PROJECT_FILE} says power enters there, and no part that takes "
                    "power is behind it: "
                    "take the entry out, or name the connector power enters at",
                )
            )
    copper = None
    for e in entries:
        ref, pin = e.pins[0]
        name = net.parts[ref].pins[pin]
        others = f" and {', '.join(e.connectors[1:4])}" if len(e.connectors) > 1 else ""
        others += f" and {len(e.connectors) - 4} more" if len(e.connectors) > 4 else ""
        at = f"{ref} pin {pin}{others} ({name}){_place(pcb, ref, pin)}"
        cell = next((cells[r] for r in e.connectors if r in cells), None)
        if cell and e.stated.get("from", "cell") != "cell":
            text = (
                f"{at}: {PROJECT_FILE} says a {e.stated['from']} feeds it, and "
                f"{powerfile.label('battery-safety')} states a cell there: take 1 of the 2 out"
            )
            out.append(Finding("fail", text))
            continue
        if e.stated.get("from") == "board" and (said := _from_board(e, feeder)) is not None:
            # A USB port, a barrel jack and a battery holder take a cable, a plug and a cell: the statement
            # contradicts the part. A terminal block takes wires, and the wires of another board of the
            # product as well as any: no file contradicts that statement, so it stands (pass-review).
            if e.family in ("usb", "jack", "battery"):
                kind = rules.data["families"][e.family]["says"]
                text = (
                    f"{at}: {PROJECT_FILE} says a board of the product feeds it, and it is "
                    f"{kind}: state its source"
                )
                out.append(Finding("fail", text))
            else:
                out.append(Finding(said[0], f"{at}: {said[1]}"))
            continue
        if cell and not set(e.nets) & set(cell["plus"]):
            out.append(Finding("note", f"{at}: a pin of a cell's connector that is not the cell's plus"))
            continue
        j = Judge(c, stated, rules)
        j.volts = c.volts(set(c.reach(e.nets, lambda x, _n: x.kind not in (*WIRES, "fuse"))), e.stated)
        found = []
        if cell:
            j.volts = cell["volts"] if j.volts is None else j.volts
            held = "battery-safety holds a reversed cell" + ", and its interrupter" * cell["interrupter"]
            found = [("cell", Verdict("hold", held, ""))]
        else:
            found = [("reverse connection", j.reverse(e))]
        if not (cell and cell["interrupter"]):
            over, fuses = j.current(e)
            found.append(("over-current", over))
            if fuses:
                copper = copper or copper_judge(pcb, c, rules)
                found += [("over-current", v) for v in j.sizes(e, fuses, copper)]
        found += [("surge", v) for v in j.surge(e)]
        sure = bool(e.family or e.stated or cell)
        # the protections a header lacks go on 1 line, which asks for the 1 statement that answers them all
        bare = [] if sure else [what for what, v in found if v.state == "fail"]
        for what, v in found:
            if v.state == "hold" or not bare:
                status = {"hold": "hold", "unsure": "not judged", "fail": "fail"}[v.state]
                out.append(Finding(status, f"{at}: {what}: {v.text}", v.source))
        if bare:
            first = next(v for _, v in found if v.state == "fail")
            text = (
                f"{at}: nothing says what stands behind it, and nothing here protects against "
                f"{' or '.join(bare)}: {first.text}. If another board of the product feeds it, state it in "
                f'{PROJECT_FILE}: {{"entries": {{"{ref}": {{"from": "board", "why": "..."}}}}}}'
            )
            out.append(Finding("not judged", text, first.source))
    out += _stated_parts(c, entries, stated)
    out += _nowhere(c, entries + denied)
    return out


def _from_board(e: Entry, feeder) -> tuple[str, str] | None:
    if "project" not in e.stated:
        return "hold", f"a board outside this project feeds it, by {PROJECT_FILE} alone: {e.stated['why']}"
    why = feeder(e.stated) if feeder else ""
    of = f"{e.stated['project']} {e.stated['connector']}"
    return ("fail", f"it is fed by {of}, {why}") if why else ("hold", f"fed by {of}, whose entries hold")


def _stated_parts(c: Circuit, entries: list[Entry], stated: Stated) -> list[Finding]:
    """A part stated to protect the way in stands on it, or on its return, and its facts do not deny it."""
    out = []
    for ref, raw in stated.protects.items():
        on = set(c.net.parts[ref].pins.values()) - c.ground
        ways = [e for e in entries if on & set(c.reach(e.nets)) or on & _returns(c, e)]
        if not ways:
            text = (
                f"{ref} stands on no way in, and {PROJECT_FILE} says it protects one: take it out "
                "of `protects`"
            )
            out.append(Finding("fail", text))
            continue
        f = c.facts.get(ref)
        volts = max((v for e in ways if (v := c.volts(set(e.nets), e.stated)) is not None), default=None)
        for pin in f.data.get("pins", ()) if f is not None and "reverse" in raw["gives"] and volts else ():
            least = (pin.get("abs") or [None])[0]
            if pin["role"] == "supply" and isinstance(least, (int, float)) and least > -volts:
                number = next((n for n in pin["numbers"] if n in c.net.parts[ref].pins), pin["numbers"][0])
                text = (
                    f"{ref} pin {number} takes {least:g} V at the least by its facts, and "
                    f"{PROJECT_FILE} says it "
                    f"stands {volts:g} V reversed: fit a series diode or a P-channel transistor ahead of it"
                )
                out.append(Finding("fail", text, f.data["source"]["document"] if "source" in f.data else ""))
    return out


def _returns(c: Circuit, e: Entry) -> set[str]:
    return {n for r in e.connectors for n in c.net.parts[r].pins.values() if n not in c.ground} - e.nets


def _nowhere(c: Circuit, entries: list[Entry]) -> list[Finding]:
    """A supply pin that no part drives and no entry reaches: the way in is one this check cannot see."""
    fed: set[str] = set()
    for e in entries:
        fed |= set(c.reach(e.nets))
    out = []
    net_of: dict[str, set[str]] = {}
    for name in c.net.nets:
        for ref, _ in c.supply_pins(name):
            net_of.setdefault(ref, set()).add(name)
    done: set[str] = set()
    for net in sorted(c.net.nets):
        if net in fed or net in done or net in c.ground or net.startswith("unconnected-"):
            continue
        if not c.supply_pins(net):
            continue
        wire = set(c.reach({net})) | c.closure(net)
        done |= wire
        supplies = {pin for n in wire for pin in c.supply_pins(n)}
        # An IC's other pin may be what drives the net. A part whose every pin is passive drives nothing: a
        # connector drawn with a symbol this check does not know.
        others = [
            n for w in wire for n in c.net.nets[w]
            if c._is_ic(n.ref) and (n.ref, n.pin) not in supplies
            and any(c.types[n.ref, p] != "passive" for p in c.net.parts[n.ref].pins)
        ]  # fmt: skip
        behind = any(
            e.to in wire
            for n in c.near
            for e in c.near[n]
            if n not in wire and (e.kind != "resistor" or c._feeds(e))
        )
        if others or behind or c.driven(wire) or fed & wire:
            continue
        ref, pin = c.supply_pins(net)[0]
        lives = [n for r, _ in supplies for n in net_of[r] - wire]
        if not c.net.absent and any(n in fed or c.driven(c.closure(n)) for n in lives):
            continue  # a pin the part's own regulator feeds
        absent = f" ({', '.join(c.net.absent[:4])} marked DNP)" if c.net.absent else ""
        text = (
            f"{ref} pin {pin} ({net}): no part drives it and no connector feeds it{absent}: draw the way in "
        )
        out.append(
            Finding(
                "not judged", text + f"as a connector, or name its part under `entries` in {PROJECT_FILE}"
            )
        )
    return out


_PLACES: dict[Path, dict] = {}


def _place(pcb: Path | None, ref: str, pin: str) -> str:
    """Where the pin stands on the board: ` at (x, y) mm on F.Cu`, or nothing with no board."""
    if pcb is None:
        return ""
    if pcb not in _PLACES:
        import boardrules

        board = boardrules.read_board(pcb.read_text(encoding="utf-8"))
        _PLACES[pcb] = {(p.ref, p.number): (p.at, p.layers) for p in reversed(board.pads)}
    got = _PLACES[pcb].get((ref, pin))
    return f" at ({got[0][0]:g}, {got[0][1]:g}) mm on {got[1][0]}" if got and got[1] else ""


def judge_project(project, folder: Path, cli, asked: tuple[Path, ...] = ()) -> list[Finding]:
    """A project's schematic, its power.json, its facts, its ratings.json's voltages and its board."""
    text, stderr = powerfile.netlist(project, folder, cli)
    if text is None:
        raise Refusal(f"kicad-cli wrote no netlist of {project.sch.name}: {stderr.strip()[-200:]}")
    try:
        net = ratings.read_netlist(text)
    except ValueError as exc:
        raise Refusal(f"{project.sch.name}: {exc}") from None
    stated = read_stated(project.dir / powerfile.FILE, net)

    def feeder(entry: dict) -> str:
        path = (project.dir / entry["project"]).resolve()
        if path in asked or path == project.dir.resolve():
            return "which names this board as its own source: 1 of them is where the power enters"
        try:
            other = cli.find_project(str(path))
        except SystemExit as exc:
            return f"which is no project: {exc}"
        if not other.sch:
            return "which has no schematic"
        sub = folder / f"feeds-{len(asked)}-{other.name}"
        try:
            found = judge_project(other, sub, cli, (*asked, project.dir.resolve()))
            fed = ratings.read_netlist(powerfile.netlist(other, sub, cli)[0])
        except ValueError as exc:
            return f"which is not judged: {exc}"
        if entry["connector"] not in fed.parts:
            return f"which has no {entry['connector']}"
        bad = [f for f in found if f.status in ("fail", "not judged")]
        if bad:
            return f"which does not hold: {bad[0].text}"
        if any(f.status == "hold" and f.text.startswith(f"{entry['connector']} pin ") for f in found):
            return f"where power enters at {entry['connector']} too: neither board is the source"
        return ""

    spans = _spans(project.dir / "ratings.json", net)
    facts = _facts(project.dir, net, cli)
    return judge(
        net, descriptions(text), stated, facts, spans, project.pcb, feeder, _cells(project, net, text)
    )


def leaves(project, net: ratings.Netlist, text: str, cli) -> set[str]:
    """The connectors power leaves the board at, as this check reads them: a part of the board drives the
    net, or power.json says so. power-sequence asks for no source's charge there. What this check refuses
    of its part of power.json is its own line to print: here no connector is then known."""
    try:
        stated = read_stated(project.dir / powerfile.FILE, net)
        spans = _spans(project.dir / "ratings.json", net)
        c = Circuit(net, descriptions(text), _facts(project.dir, net, cli), spans, Rules())
        find_entries(c, stated)
        return set(c.left)
    except ValueError:
        return set()


def _cells(project, net: ratings.Netlist, text: str) -> dict[str, dict]:
    """The cells battery-safety judges on this board. What that check refuses of its own part of power.json
    is its line to print: here no cell is then known."""
    try:
        said = battery.read_stated(project.dir / powerfile.FILE)
        words, sourced = battery.library_words(text), battery.sourced_nets(project.dir)
        return battery.judged_cells(net, words, {}, said, sourced)
    except ValueError:
        return {}


def gate(project, out: Path, strict: bool, cli) -> dict:
    """The ERC gate's part: red on a failure, and with --strict on what was not judged. A board that holds
    gives no summary; its `findings` name each entry and what holds it."""
    try:
        found = judge_project(project, out / "power", cli)
    except (ValueError, OSError) as exc:
        lines = [f"{CHECK}: not run: {line}" for line in str(exc).splitlines() or [str(exc)]]
        return {
            "red": True,
            "summary": f"{CHECK}: not run",
            "failures": lines,
            "warnings": [],
            "findings": [],
        }
    fails = [f.line for f in found if f.status == "fail"]
    unjudged = [f.line for f in found if f.status == "not judged"]
    summary = f"{CHECK}: {len(fails)} fail, {len(unjudged)} not judged" if fails or unjudged else ""
    return {
        "red": bool(fails) or (strict and bool(unjudged)),
        "summary": summary,
        "failures": fails + (unjudged if strict else []),
        "warnings": [] if strict else unjudged,
        "findings": [vars(f) for f in found],
    }
