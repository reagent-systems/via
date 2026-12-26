#!/usr/bin/env python3
"""floating_inputs — no input of a board left without a level while its driver is off, in reset or not fitted.

The ERC gate's part (tools/workcenter, check "floating-inputs"). KiCad's own ERC passes an input that
any pin could drive: a microcontroller's pin, which its firmware has not set yet, a connector's, which
may be unplugged, an output whose supply is switched off. This module reads the netlist kicad-cli exports
and asks of each input: does something hold it at all times?

An input is a pin KiCad's symbol types `input`, a pin the part's facts give the role `input` or
`analog`, the gate of a MOSFET or a JFET, and a pin of an IC with no facts whose symbol types it
`passive` and whose name is a control's (rules/floating-inputs.json). A net is held by:

    a rail     the net is a supply or ground, or resistors, ferrites, inductors, fuses and closed links
               alone lead from it to one; for a gate, to its transistor's own source too
    an output  a push-pull output of a fitted part that has its supply whenever the input's part has
    a pull     inside a part on the net, as the datasheet says and the facts or the project's file state,
               or the part's logic levels (`pull` in rules/logic/levels.json or library/logic): a
               translator's pull-up to its side's supply, while nothing can take its enable low; or the
               pull a port pin holds in reset, by its own part's document (`parts` in
               rules/floating-inputs.json)
    a crystal  the oscillator's own part biases its pins

It is not held by a bidirectional, 3-state, open-drain or passive pin, a connector, a switch, a diode, a
capacitor, a transistor's channel, or any part that is not fitted: marked DNP, off the board, with a
value that says so, or left out of the BOM.

A gate nothing holds fails: a MOSFET has no pull of its own. It is not judged where a port pin on it
belongs to a part whose reset state nobody read: what 1 family does in reset says nothing of another. An
IC's input nothing holds is not judged, and fails under --strict, until its datasheet's word on an undriven
pin is known: in `parts`, in the part's facts as the pin's `undriven`, or in pins.json beside the
schematic under "floating-inputs" (tools/pinsfile.py), which also states what stands behind a connector. A
statement the schematic does not bear out fails. A pull the same file states for the pin under
"power-up-state" (`open`, with its document) is read here too.

What another check of the ERC gate judges is left to it, so 1 fault is 1 line: a reset, a strap or an
enable pin to power-up-state (tools/powerup.py), a line that only open drains drive to logic-levels
(tools/logiclevels.py), which fails it without a pull-up. A net whose pull-up the project states under
"swapped-signals" (`pullups`) or "logic-levels" (`pulls`) is held.

An SPI slave's clock and data are passed while its chip select is held off: it does not read them.
A bipolar transistor's base is no input here: with the base open it is off. Standard library only.
"""

from __future__ import annotations

import fnmatch
import json
import re
import xml.etree.ElementTree as ET
from collections.abc import Iterator
from dataclasses import dataclass, field
from pathlib import Path

import logiclevels
import pinsfile
import powerup
import ratings
from ratings import UNDRIVEN, Netlist, Node, Part, Refusal

RULES = Path(__file__).resolve().parent.parent / "rules" / "floating-inputs.json"
ID = "floating-inputs"
STATED = pinsfile.label(ID)  # the place of what the project states, as a line names it
CHECK = ID  # each line starts with it
# The documents this file cites, by their ids in rules/references/index.json (`workcenter references rules`).
CITES = {
    "ti-scba004e": "section 2, pages 4 and 5: hold an input when the part driving it is high-impedance",
    "ti-slua618a": "section 3.5, page 21: a resistor between the gate and the source",
    "ti-sces651": "section 8.4, page 20: with OE low every I/O of the translator is high-impedance",
}
DRIVEN = "driven"  # what the project states of a pin its symbol gives no type: an output that never lets go
OFF_BOARD = ("up", "down", "driven")  # what the part behind a connector does to a line at all times
SHOWN = 40  # the most lines of 1 state a run prints
NOT_FITTED_RE = re.compile(r"\b(DNP|DNF|DNI|DNM|NF|NOFIT|NOPOP|NO[ _-]POP|NOT[ _-]FITTED)\b", re.I)
GROUND_RE = re.compile(r"[ADPES]?(GND|VSS)\w*", re.I)
SUPPLY_NAME_RE = re.compile(r"[+-]?\d+V\d*(_\w+)?|[+-]?(V(BUS|IN|BAT|CC|DD|SYS|MOT|EE)|BATT?)\d*[+-]?", re.I)
P_CHANNEL_RE = re.compile(r"\bP-?(Ch\b|Channel)|PMOS", re.I)
SOFT = ("passive", "unspecified", "free", "")  # KiCad types that say nothing of what a pin does
CONTROL = ("enable", "select", "reset", "address", "strap")  # names of pins whose level sets what a part does
IDLE = ("bidirectional", "tri_state", "open_collector", "open_emitter")  # pins that can let their net go
LOW_RE = re.compile(r"~|^[nN/]|#$")  # the marks of a pin that is active low: ~{OE}, nOE, /OE, OE#
# The ends of a transistor by the name of its pin; an insulated-gate bipolar one's emitter is its source.
ENDS = {"G": "gate", "D": "drain", "S": "source", "C": "drain", "E": "source"}


@dataclass
class Names:
    """rules/floating-inputs.json: the pin names of each sort, and the documents."""

    sorts: dict[str, re.Pattern]
    cite: dict[str, str]
    enables: list[tuple[str, list[str]]]  # a symbol's pattern -> the numbers of its unnamed enable pins
    parts: list[dict] = field(default_factory=list)  # what a part's own document says of its pins

    def sort(self, name: str) -> str:
        """The sort of a pin's name: `~{RESET}`, `nCS`, `EN/UVLO` and `CS#` are read past their marks."""
        words = [w for w in re.split(r"[/ (),]", re.sub(r"~?\{([^}]*)\}|~", r"\1", name).upper()) if w]
        if any(self.sorts["io"].fullmatch(word) for word in words):
            return "io"
        for word in [name.upper(), *words]:
            bare = word.strip("#_*")
            for sort, pattern in self.sorts.items():
                if pattern.fullmatch(bare) or (bare[:1] in "N/" and pattern.fullmatch(bare[1:])):
                    return sort
        return ""


def read_names(path: Path = RULES) -> Names:
    data = json.loads(path.read_text(encoding="utf-8"))
    sorts = {sort: re.compile("|".join(f"(?:{n})" for n in names)) for sort, names in data["names"].items()}
    enables = [(one["symbol"], one["pins"]) for one in data["enable_pins"]]
    return Names(sorts, {key: doc["cite"] for key, doc in data["documents"].items()}, enables, data["parts"])


@dataclass
class Stated:
    """This check's part of pins.json: what a datasheet says of a pin, and what stands off the board."""

    pins: dict[tuple[str, str], str] = field(default_factory=dict)  # (reference, pin) -> of UNDRIVEN
    lines: dict[tuple[str, str], str] = field(default_factory=dict)  # (connector, pin) -> of OFF_BOARD
    used: set[tuple[str, str]] = field(default_factory=set)
    # (reference, pin) -> up or down: the pull inside the part that "power-up-state" states with its page
    elsewhere: dict[tuple[str, str], str] = field(default_factory=dict)
    # the nets whose pull-up the file states under "swapped-signals" (`pullups`) or "logic-levels" (`pulls`)
    pulled: set[str] = field(default_factory=set)

    def drives(self) -> set[tuple[str, str]]:
        return {key for key, held in self.pins.items() if held == DRIVEN}


def read_stated(path: Path, net: Netlist) -> Stated:
    """This check's part of pins.json; `path` is the file or its folder."""
    out = Stated()
    names = {(n.ref, n.name.upper()): n.pin for nodes in net.nets.values() for n in nodes}
    for key, level in pinsfile.pulls(path).items():
        ref, _, word = key.partition(".")
        pin = word if word in getattr(net.parts.get(ref), "pins", {}) else names.get((ref, word.upper()))
        if pin:
            out.elsewhere[(ref, pin)] = "up" if level == "high" else "down"
    for check, table in (("swapped-signals", "pullups"), ("logic-levels", "pulls")):
        try:
            out.pulled |= set((pinsfile.section(path, check) or {}).get(table) or {}) & set(net.nets)
        except (ValueError, TypeError):
            pass  # that check names the fault of its own part
    said = pinsfile.section(path, ID)
    if said is None:
        return out
    data = ratings._keys(STATED, said, (), ("pins", "connectors"))
    for table, words, held in (("pins", (*UNDRIVEN, DRIVEN), out.pins), ("connectors", OFF_BOARD, out.lines)):
        for key, raw in ratings._object(f"{STATED}: {table}", data.get(table, {}), "pins").items():
            where = f"{STATED}: {table}: {key}"
            asked = ("held", "part", "source", "page") if table == "pins" else ("held", "by", "source")
            said = ratings._keys(where, raw, asked)
            for word in asked[1:3]:
                ratings._text(f"{where}: {word}", said[word])
            if said["held"] not in words:
                raise Refusal(f"{where}: held: one of {', '.join(words)} is asked")
            ref, _, pin = key.partition(".")
            if ref not in net.parts or pin not in net.parts[ref].pins:
                raise Refusal(f"{where}: no such pin on the schematic: a pin is written `U3.4`")
            if table == "pins":
                ratings._page(where, said["page"])
                if said["part"] != net.parts[ref].value:
                    raise Refusal(
                        f"{where}: part: `{said['part']}` is stated, and {ref} is a {net.parts[ref].value} "
                        "now: read that part's datasheet"
                    )
                kind = next(
                    n.kind for n in net.nets[net.parts[ref].pins[pin]] if (n.ref, n.pin) == (ref, pin)
                )
                if said["held"] == DRIVEN and kind not in SOFT:
                    raise Refusal(
                        f"{where}: held: `{DRIVEN}` is for a pin whose symbol gives no type: this is {kind}"
                    )
            held[(ref, pin)] = said["held"]
    return out


@dataclass(frozen=True)
class Hold:
    """1 thing that gives a net a level: `needs` names the driver whose supply the level lives on, `rail`
    the rail a resistor pulls to."""

    why: str
    needs: str = ""
    rail: str = ""


@dataclass
class Finding:
    status: str  # fail, not judged or note
    line: str


class Circuit:
    """The netlist with every part on it, fitted or not, and what each part does to its nets."""

    def __init__(  # noqa: PLR0913
        self,
        text: str,
        facts: list,
        mpns,
        names: Names,
        volts: dict[str, tuple[float, float]],
        levels: list | None = None,
    ):
        # A part marked DNP is left out of ratings' netlist; here it is read, to name the pull that a
        # board without it lacks.
        root = ET.fromstring(text)
        self.dnp, self.about = set(), {}
        for comp in root.iter("comp"):
            ref, source = comp.get("ref", ""), comp.find("libsource")
            marks = {p.get("name") for p in comp.findall("property")}
            if marks & {"dnp", "exclude_from_board"}:
                self.dnp.add(ref)
            words = [p.get("value") or "" for p in comp.findall("property") if p.get("name") == "ki_keywords"]
            if source is not None:
                words += [source.get("part") or "", source.get("description") or ""]
            self.about[ref] = " ".join([*words, comp.findtext("description") or ""])
            for p in comp.findall("property"):
                if p.get("name") == "dnp":
                    comp.remove(p)
        self.net = ratings.read_netlist(ET.tostring(root, encoding="unicode"))
        self.names, self.volts = names, volts
        self.levels = levels or []  # the entries of logic levels (logiclevels.Entry): a pin's own pull-up
        self.numbers = mpns(self.net)
        self.always: dict[str, bool] = {}
        self.driven: set[tuple[str, str]] = set()  # the project's word on pins of no type
        self.facts = {
            ref: found
            for ref, part in self.net.parts.items()
            if (found := ratings.facts_of(facts, part, self.numbers.get(ref, ""))) is not None
        }
        self.pin_facts = {
            (ref, number): pin
            for ref, found in self.facts.items()
            if found.kind == "ic"
            for pin in found.data["pins"]
            for number in pin["numbers"]
        }
        self.pins = {(n.ref, n.pin): n for nodes in self.net.nets.values() for n in nodes}
        self.sorts = {ref: self._sort(part) for ref, part in self.net.parts.items()}
        self.absent = {
            ref: "marked not fitted" if ref in self.dnp else "left out of the BOM"
            for ref, part in self.net.parts.items()
            if ref in self.dnp
            or (self.sorts[ref] in ("resistor", "wire", "ic", "transistor", "network") and not part.in_bom)
        }
        for ref, part in self.net.parts.items():
            if ref not in self.absent and NOT_FITTED_RE.search(part.value):
                self.absent[ref] = f"valued `{part.value}`"
        self.rails = {name: why for name in self.net.nets if (why := self._rail(name))}
        self.grounds = {name for name in self.rails if self._ground(name)}

    # ------------------------------------------------------------ what a part is

    def _sort(self, part: Part) -> str:
        """What a part is to a level: its facts' word, before its symbol's, before its reference's."""
        lib, _, name = part.symbol.partition(":")
        kind = self.facts[part.ref].kind.partition(".")[0] if part.ref in self.facts else ""
        by_kind = {
            "resistor": "resistor",
            "ferrite": "wire",
            "fuse": "wire",
            "link": "wire",
            "inductor": "wire",
            "crystal": "crystal",
            "connector": "connector",
            "transistor": "transistor",
            "switch": "switch",
            "ic": "ic",
        }
        if kind:
            return by_kind.get(kind, "other")
        typed = {self.pins[(part.ref, p)].kind for p in part.pins if (part.ref, p) in self.pins}
        active = typed & {"input", "output", "power_out", "tri_state", "open_collector"}
        letters = re.match(r"[A-Za-z]*", part.ref).group(0).upper()
        if name.startswith("TestPoint"):
            return "other"
        control = any(
            self.pins[(part.ref, p)].kind == "input"
            and self.names.sort(self.pins[(part.ref, p)].name) in CONTROL
            for p in part.pins
        )
        if lib.startswith("Connector") or (letters in ("J", "P", "CN", "BT") and not control):
            return "connector"
        pins = {self.pins[key].name.upper() for key in self.pins if key[0] == part.ref}
        ends = {m.group(1) for p in pins if (m := re.fullmatch(r"([GDSBCE])_?\d*", p))}
        if (
            {"G", "S", "D"} <= ends
            or {"G", "C", "E"} <= ends
            or (lib == "Transistor_FET" and "input" in typed)
        ):
            return "transistor"
        if {"B", "C", "E"} <= ends and all(re.fullmatch(r"[BCE]_?\d*", p) for p in pins):
            return "bipolar"
        if re.match(r"(Crystal|Resonator)", name) or (letters in ("Y", "X") and not active):
            return "crystal"
        if name.startswith(("SolderJumper", "Jumper", "NetTie")) or lib == "NetTie":
            return "wire" if "Bridged" in name or "NetTie" in name else "other"
        if lib == "Switch" or letters in ("SW", "S"):
            return "switch"
        if lib == "Power_Protection" and typed <= {*SOFT, "no_connect"}:
            return "other"
        if active or typed & {"bidirectional", "power_in"}:
            return "ic"
        if re.match(r"R_(Pack|Network)", name) or (letters in ("RN", "RA", "RP") and len(part.pins) > 2):
            return "network"
        if re.match(r"(C|CP|D|LED|C_\w*|D_\w*)$", name) or letters in ("C", "D", "LED", "TP", "H", "MH", "T"):
            return "other"
        if re.match(r"(R|R_\w*|Thermistor\w*)$", name) or (letters in ("R", "RV", "RT", "TH", "NTC")):
            return "resistor"
        if re.match(r"(L|L_\w*|Ferrite\w*|Fuse\w*|Polyfuse\w*)$", name) or letters in ("L", "FB", "F"):
            return "wire"
        return "ic" if letters in ("U", "IC", "Q") and len(part.pins) > 2 else "other"

    def fet_ends(self, ref: str) -> list[dict[str, list[str]]]:
        """The transistors of a part, each as the pins of its gate, drain and source."""
        if ref in self.facts and "transistors" in self.facts[ref].data:
            units = self.facts[ref].data["transistors"]
            return [{end: ratings._ends(unit[end]) for end in ("gate", "drain", "source")} for unit in units]
        ends: dict[str, dict[str, list[str]]] = {}
        for pin in self.net.parts[ref].pins:
            found = re.fullmatch(r"([GDSCE])_?(\d*)", self.pins[(ref, pin)].name.upper())
            if found:
                unit = ends.setdefault(found.group(2), {"gate": [], "drain": [], "source": []})
                unit[ENDS[found.group(1)]].append(pin)
        whole = [u for u in ends.values() if u["gate"]]
        if not whole:  # a symbol that names no pin G: its input is the gate
            pins = self.net.parts[ref].pins
            gates = [p for p in pins if self.pins[(ref, p)].kind == "input"]
            whole = [{"gate": [p], "drain": [], "source": []} for p in gates]
        spare = [p for u in ends.values() if not u["gate"] for p in u["source"]]
        for unit in whole:  # 2 gates over 1 common source: the source belongs to each
            unit["source"] = unit["source"] or spare
        return whole

    # ------------------------------------------------------------ what a net is

    def _ground(self, name: str) -> bool:
        if self.volts.get(name) == (0, 0):
            return True
        # a name alone is no ground: GND_EN is one only where a supply pin or a connector stands on it
        if GROUND_RE.fullmatch(name.rpartition("/")[2]) and any(
            n.kind in ("power_in", "power_out") or self.sorts[n.ref] == "connector"
            for n in self.net.nets[name]
        ):
            return True
        return any(
            self.pin_facts.get((n.ref, n.pin), {}).get("role") == "ground"
            or (n.kind == "power_in" and ratings.GROUND_RE.fullmatch(n.name))
            for n in self.net.nets[name]
        )

    def _rail(self, name: str) -> str:
        """Why a net is a rail, or "": ground, a net a supply pin takes from or a supply output feeds, one
        ratings.json states above 0 V, or a net with a supply's name that something other than a resistor
        and a capacitor reaches."""
        nodes = self.net.nets[name]
        if self._ground(name):
            return "ground"
        if self.volts.get(name, (0, 0))[0] > 0:
            return "stated in ratings.json"
        for n in nodes:
            role = self.pin_facts.get((n.ref, n.pin), {}).get("role")
            if n.ref in self.dnp or self.sorts[n.ref] in ("connector", "transistor"):
                continue
            if role in ("supply", "regulated") or (role is None and n.kind in ("power_in", "power_out")):
                return f"{n.ref} pin {n.pin}"
        called = SUPPLY_NAME_RE.fullmatch(name.rpartition("/")[2])
        feeds = ("connector", "wire", "transistor", "switch")
        if called and any(self.sorts[n.ref] in feeds and n.ref not in self.absent for n in nodes):
            return "a supply's name"
        return ""

    def joined(self, name: str, fitted: bool = True) -> Iterator[tuple[str, str]]:
        """The nets resistors and wires lead to from a net: (the part, the net)."""
        for node in self.net.nets[name]:
            if fitted and node.ref in self.absent:
                continue
            part, sort = self.net.parts[node.ref], self.sorts[node.ref]
            others = [p for p in part.pins if p != node.pin]
            if sort == "network":
                unit = node.name.partition(".")[0]
                paired = [p for p in others if "." in node.name and self._unit(part.ref, p) == unit]
                common = [p for p in others if self.pins[(part.ref, p)].name.lower() == "common"]
                others = paired or common or (others if node.name.lower() == "common" else [])
            elif sort == "wire" and "Bridged" in part.symbol:
                pair = re.search(r"Bridged(\d)(\d)", part.symbol)
                closed = set(pair.groups()) if pair else set(part.pins)
                others = [p for p in others if {p, node.pin} <= closed]
            elif sort == "switch" and "SPDT" in part.symbol and node.name.upper() in ("B", "COM"):
                # a changeover switch between 2 rails stands on 1 of them
                if not all(part.pins[p] in self.rails for p in others):
                    continue
            elif sort not in ("resistor", "wire"):
                continue
            for pin in others:
                if part.pins[pin] != name:
                    yield part.ref, part.pins[pin]

    def _unit(self, ref: str, pin: str) -> str:
        return self.pins[(ref, pin)].name.partition(".")[0]

    def reach(self, name: str, fitted: bool = True, stop: frozenset[str] = frozenset()) -> dict[str, str]:
        """Each net resistors and wires lead to from `name`, with the part next to it; the way stops at a
        rail and at a net of `stop`."""
        found, todo = {name: ""}, [name]
        while todo:
            here = todo.pop(0)
            if here in self.rails or here in stop:
                continue
            for ref, other in self.joined(here, fitted):
                if other not in found:
                    found[other] = found[here] and f"{found[here]}, {ref}" or ref
                    todo.append(other)
        return found

    # ------------------------------------------------------------ what holds a net

    def role(self, node: Node) -> str:
        """What a pin does to its net: `output` holds it, `idle` can let it go, `in` takes from it, `soft`
        nobody has said, `none` nothing."""
        if node.ref in self.absent or self.sorts[node.ref] != "ic":
            return "none"
        if (node.ref, node.pin) in self.driven:
            return "output"
        known = self.pin_facts.get((node.ref, node.pin))
        if known:
            return {
                "output": "output",
                "regulated": "output",
                "switched": "output",
                "io": "idle",
                "open_drain": "idle",
                "supply": "none",
                "ground": "none",
                "nc": "none",
                "feedback": "none",
            }.get(known["role"], "in")
        if node.kind == "output":  # a symbol may call a port pin an output: its name says it is a port's
            return "idle" if self.names.sort(node.name) == "io" else "output"
        if node.kind in IDLE:
            return "output" if node.kind == "tri_state" and self.enabled(node.ref) else "idle"
        if node.kind == "input":
            return "in"
        return "soft" if node.kind in SOFT else "none"

    def holds(self, name: str, stated: Stated, sources: frozenset[str], fitted: bool = True) -> list[Hold]:
        """Everything that gives a net a level at rest."""
        out = []
        for net, way in self.reach(name, fitted, sources).items():
            by = f"{way} to {net}" if way else net
            if net in sources and net != name:
                out.append(Hold(by))
            elif net in self.rails:
                out.append(Hold(by, rail=net))
                continue
            for n in self.net.nets[net]:
                if n.ref in self.absent:
                    continue
                where = f"{n.ref} pin {n.pin}"
                said = self.undriven(n, stated)
                if said in ("up", "down") or (said == "biased" and self.sorts[n.ref] == "ic"):
                    out.append(Hold(f"{where}, held {said} inside"))
                elif inside := self.pull(n):
                    out.append(Hold(f"{where}, pulled up inside to {inside}", rail=inside))
                elif self.role(n) == "output":
                    out.append(Hold(where, needs=n.ref))
                elif self.role(n) == "idle" and self.reset(n, stated)[0] in ("up", "down"):
                    out.append(Hold(f"{where}, pulled {self.reset(n, stated)[0]} in reset", needs=n.ref))
                elif self.sorts[n.ref] == "crystal" and net == name:
                    out.append(Hold(f"the oscillator of {n.ref}"))
        return out

    def pull(self, node: Node) -> str:
        """The rail a pin is pulled up to inside its part at all times, or "": the net of the supply pin
        its entry of logic levels names, where the entry gives the pin a `pull`. A translator's I/O is
        high-impedance while its enable is low (TI SCES651K, section 8.4): an enable that more than a rail
        reaches, or one with no mark of an active low that stands on ground, leaves no pull to count."""
        part = self.net.parts[node.ref]
        number = self.numbers.get(node.ref) or next(
            (v.strip() for k, v in part.fields.items() if k.upper() == "MPN" and v.strip()), ""
        )
        try:
            entry = logiclevels.entry_for(self.levels, part, number)
        except Refusal:  # 2 entries speak of the part: logic-levels names it
            return ""
        group = entry and logiclevels._group_of(entry, node.pin, logiclevels.plain(node.name))
        if not group or "pull" not in group:
            return ""
        supply = logiclevels.plain(group["supply"])
        rails = {
            net
            for pin, net in part.pins.items()
            if pin == group["supply"] or logiclevels.plain(self._name(node.ref, pin)) == supply
        }
        enables = [p for p in part.pins if self.names.sort(self._name(node.ref, p)) == "enable"]
        low = [p for p in enables if not LOW_RE.search(self._name(node.ref, p))]
        if len(rails) != 1 or not rails <= set(self.rails) or rails & self.grounds:
            return ""
        if self.controlled(node.ref, enables) or any(part.pins[p] in self.grounds for p in low):
            return ""
        return rails.pop()

    def undriven(self, node: Node, stated: Stated) -> str:
        """What the project's file, the part's facts or its own document (`parts`) say of a pin nothing
        drives, or ""."""
        key = (node.ref, node.pin)
        by_facts = self.pin_facts.get(key, {}).get("undriven", {}).get("held", "")
        by_document = self.own_word(node).get("undriven", "")
        if key in stated.pins:
            stated.used.add(key)
            if by_facts and by_facts != stated.pins[key]:
                raise Refusal(
                    f"{STATED}: pins: {node.ref}.{node.pin}: held `{stated.pins[key]}` is stated, and the "
                    f"part's facts say `{by_facts}`: read the datasheet's page and correct 1 of the 2"
                )
            return stated.pins[key]
        return by_facts or stated.elsewhere.get(key, "") or by_document

    def own_word(self, node: Node) -> dict:
        """What the document of the part itself says of a pin with nothing on it: its row of `parts` in
        rules/floating-inputs.json, with `cite`. {} for a part or a pin nobody read."""
        if self.sorts[node.ref] != "ic":
            return {}
        name = re.sub(r"~?\{([^}]*)\}|~", r"\1", node.name).upper()
        texts = powerup.texts_of(self.net.parts[node.ref], self.numbers.get(node.ref, ""))
        for entry in self.names.parts:
            if not powerup.speaks_of(entry, texts):
                continue
            for row in entry["pins"]:
                if any(re.fullmatch(n, word) for n in row["names"] for word in (name, *name.split("/"))):
                    return {**row, "cite": f"{entry['source']['document'].split(',')[0]}, {row['where']}"}
        return {}

    def reset(self, node: Node, stated: Stated) -> tuple[str, str]:
        """(up, down or none: what a port pin does until its program sets it, where that is said). "" for a
        pin whose reset state nobody read."""
        said = self.undriven(node, stated)
        if said in ("up", "down", "open", "floats"):
            by = STATED if (node.ref, node.pin) in stated.pins else "its part's facts"
            return said if said in ("up", "down") else "none", by
        row = self.own_word(node)
        return row.get("reset", ""), row.get("cite", "")

    # ------------------------------------------------------------ which supplies can be off

    def supplies(self, ref: str) -> set[str]:
        """The rails a part lives on: its supply pins' nets; a transistor's are those of its channel."""
        out = set()
        for pin, net in self.net.parts[ref].pins.items():
            known = self.pin_facts.get((ref, pin), {}).get("role")
            takes = known == "supply" or (known is None and self.pins[(ref, pin)].kind == "power_in")
            if (takes or self.sorts[ref] == "transistor") and net in self.rails and net not in self.grounds:
                out.add(net)
        return out

    def feeders(self, name: str) -> list[tuple[str, str]]:
        """(the part, the net it takes from) of each part that feeds a net: a regulator's output, a
        transistor's channel in the direction its polarity says, a switch, a diode's cathode, a wire."""
        out = []
        for n in self.net.nets[name]:
            if n.ref in self.absent:
                continue
            part, sort = self.net.parts[n.ref], self.sorts[n.ref]
            known = self.pin_facts.get((n.ref, n.pin), {}).get("role")
            gives = (
                known in ("regulated", "switched") if known else n.kind == "power_out" or self.coil(n, name)
            )
            if sort == "ic" and gives:
                out += [(n.ref, net) for net in self.supplies(n.ref) if net != name]
            elif sort == "transistor":
                about = self.about.get(n.ref, "") + " " + part.symbol
                for unit in self.fet_ends(n.ref):
                    given, taken = ("drain", "source") if P_CHANNEL_RE.search(about) else ("source", "drain")
                    if n.pin in unit[given]:
                        out += [(n.ref, part.pins[p]) for p in unit[taken] if part.pins[p] != name]
            elif sort in ("wire", "switch") or (
                n.name == "K" and "A" in {self._name(n.ref, p) for p in part.pins}
            ):
                out += [(n.ref, net) for p, net in part.pins.items() if p != n.pin and net != name]
        return [(ref, net) for ref, net in dict.fromkeys(out) if net not in self.grounds]

    def coil(self, node: Node, name: str) -> bool:
        """A converter's switch pin on a symbol that types it an output: an inductor stands on its net."""
        coils = [n for n in self.net.nets[name] if n.ref.startswith("L") and self.sorts[n.ref] == "wire"]
        return bool(coils) and node.kind in ("output", *SOFT)

    def converter(self, ref: str, name: str) -> bool:
        """A net a part's own converter drives: a coil stands on it, or a capacitor from it to another pin
        of the part that is no rail (a bootstrap's, a charge pump's)."""
        for n in self.net.nets[name]:
            part = self.net.parts[n.ref]
            if n.ref in self.absent or len(part.pins) != 2 or not n.ref.startswith(("C", "L")):
                continue
            other = next(net for p, net in part.pins.items() if p != n.pin)
            own = other in self.net.parts[ref].pins.values() and other not in self.rails and other != name
            if (n.ref.startswith("L") and self.sorts[n.ref] == "wire") or (
                own and self.sorts[n.ref] == "other"
            ):
                return True
        return False

    def _name(self, ref: str, pin: str) -> str:
        return self.pins[(ref, pin)].name

    def switchable(self, ref: str) -> bool:
        """A part that feeds a rail and can be turned off while its own supply is on: a switch, or a
        regulator or transistor whose control pin more than a rail reaches."""
        sort = self.sorts[ref]
        if sort != "ic" and sort != "transistor":
            return sort == "switch"
        if sort == "transistor":
            controls = [p for unit in self.fet_ends(ref) for p in unit["gate"]]
        else:
            controls = [
                p
                for p in self.net.parts[ref].pins
                if self.names.sort(self._name(ref, p)) == "enable" and self.role(self.pins[(ref, p)]) == "in"
            ]
        return self.controlled(ref, controls)

    def controlled(self, ref: str, pins: list[str]) -> bool:
        """Something other than a rail reaches 1 of a part's control pins."""
        for pin in pins:
            for net in self.reach(self.net.parts[ref].pins[pin]):
                if net in self.rails:
                    continue
                for n in self.net.nets[net]:
                    good = re.match(r"P(WR)?_?G(OO)?D?", self._name(n.ref, n.pin).upper())
                    if n.ref == ref or n.ref in self.absent or good:
                        continue
                    if self.role(n) in ("output", "idle") or self.sorts[n.ref] in (
                        "switch",
                        "connector",
                        "transistor",
                        "bipolar",
                    ):
                        return True
        return False

    def enabled(self, ref: str) -> bool:
        """A part of 3-state outputs whose enables stand on rails: its outputs never let go."""
        if ref not in self.always:
            self.always[ref] = False  # while it is asked of itself, through its own nets
            part = self.net.parts[ref]
            pins = [p for p in part.pins if self.names.sort(self._name(ref, p)) in ("enable", "select")]
            for symbol, numbers in self.names.enables:
                if fnmatch.fnmatchcase(part.symbol, symbol):
                    pins += [p for p in numbers if p in part.pins]
            self.always[ref] = bool(pins) and not self.controlled(ref, pins)
        return self.always[ref]

    def upstream(
        self, name: str, seen: frozenset[str] = frozenset()
    ) -> tuple[frozenset[str], frozenset[str]]:
        """(the parts that each can turn a rail off, the connectors it can come from). A rail with 2
        sources is off only when both are. A connector on a rail an IC makes takes from it."""
        off, roots, _ = self._upstream(name, seen)
        return off, roots

    def _upstream(self, name: str, seen: frozenset[str]) -> tuple[frozenset[str], frozenset[str], bool]:
        ways, roots, made = [], set(), False
        for ref, source in self.feeders(name):
            if source in seen or source == name:
                continue
            off, origin, active = self._upstream(source, seen | {name})
            ways.append(off | {ref} if self.switchable(ref) else off)
            roots |= origin
            made = made or active or self.sorts[ref] == "ic"
        outside = {n.ref for n in self.net.nets[name] if self.sorts[n.ref] == "connector"}
        if not made:
            roots |= outside
        if not ways or (outside and not made):
            return frozenset(), frozenset(roots), made
        return frozenset.intersection(*ways), frozenset(roots), made

    def off_without(self, hold: Hold, taker: str) -> str:
        """Why a hold can be off while the input's part has its supply, or ""."""
        theirs = {hold.rail} - self.grounds if hold.rail in self.rails else set()
        theirs = self.supplies(hold.needs) if hold.needs and hold.needs != taker else theirs
        ours = self.supplies(taker)
        if not theirs or not ours or theirs & ours:
            return ""
        lives = [self.upstream(net) for net in sorted(ours)]
        cut = frozenset().union(*(off for off, _ in lives))
        ours_from = frozenset().union(*(origin for _, origin in lives))
        for net in sorted(theirs):
            off, roots = self.upstream(net)
            where = f"{hold.needs}, which drives it, is on {net}" if hold.needs else f"its pull is to {net}"
            if off - cut:
                return f"{where}, which {sorted(off - cut)[0]} can turn off, while {taker} has its supply"
            if hold.needs and roots and ours_from and not roots & ours_from:
                return f"{where}, from {', '.join(sorted(roots))}, while {taker} has its supply"
        return ""

    # ------------------------------------------------------------ the inputs

    def inputs(self) -> Iterator[tuple[str, str, list[Node], frozenset[str]]]:
        """(`gate` or `input`, the reference, its pins on 1 net, the nets of a gate's source), 1 for each
        net of a part."""
        for ref, part in self.net.parts.items():
            if ref in self.dnp or NOT_FITTED_RE.search(part.value):
                continue
            if self.sorts[ref] == "transistor":
                for unit in self.fet_ends(ref):
                    source = frozenset(part.pins[p] for p in unit["source"] if p in part.pins)
                    gates = [self.pins[(ref, p)] for p in unit["gate"] if p in part.pins]
                    if gates:
                        yield "gate", ref, gates, source
            elif self.sorts[ref] == "ic":
                groups: dict[str, list[Node]] = {}
                for pin, net in part.pins.items():
                    if self.is_input(self.pins[(ref, pin)]):
                        groups.setdefault(net, []).append(self.pins[(ref, pin)])
                for nodes in groups.values():
                    yield "input", ref, nodes, frozenset()

    def is_input(self, node: Node) -> bool:
        known = self.pin_facts.get((node.ref, node.pin))
        if known:
            return known["role"] in ("input", "analog")
        if node.kind == "input":  # a port's pin a symbol calls an input is its firmware's to set
            return self.names.sort(node.name) != "io"
        return node.kind in SOFT and self.names.sort(node.name) in CONTROL

    def untyped(self) -> list[str]:
        """The ICs of no facts whose symbol types none of their pins: nobody can say which are inputs."""
        return [
            ref
            for ref, part in self.net.parts.items()
            if self.sorts[ref] == "ic"
            and ref not in self.facts
            and ref not in self.absent
            and all(self.pins[(ref, p)].kind in (*SOFT, "no_connect") for p in part.pins)
        ]


def cause(c: Circuit, name: str, taker: str, stated: Stated) -> tuple[str, str, Node | None]:
    """(what could drive the net and why it does not always, the pin nobody has said a word of, a pin that
    can let the net go and of which nobody has read whether it does). Each reason is the part's own
    document's, the schematic's, or the word that nothing is known."""
    said, soft, unread = [], "", None
    for net in c.reach(name):
        if net in c.rails:
            continue
        for n in c.net.nets[net]:
            if n.ref == taker and net == name:
                continue
            pin = f"{n.ref} pin {n.pin}" + (f" {n.name}" if n.name else "")
            role, sort = c.role(n), c.sorts[n.ref]
            if n.ref in c.absent:
                if sort in ("ic", "transistor"):
                    said.append(f"{n.ref} is {c.absent[n.ref]}")
            elif role == "idle":
                kind = c.pin_facts.get((n.ref, n.pin), {}).get("role") or n.kind
                quiet = {
                    "open_drain": "only pulls one way",
                    "open_collector": "only pulls one way",
                    "open_emitter": "only pulls one way",
                    "tri_state": "lets go while it is not enabled",
                }.get(kind)
                if quiet is None:
                    state, by = c.reset(n, stated)
                    if state:
                        quiet = "high-impedance" if state == "none" else f"pulled {state}"
                        quiet = f"is {quiet} in reset [{by}]"
                    else:
                        unread = unread or n
                        quiet = "is bidirectional, and nothing says it drives the line at all times"
                        if c.names.sort(n.name) == "io":
                            quiet = f"is a port pin, and no reset state is read for {called(c, n.ref)}"
                said.append(f"{pin} {quiet}")
            elif sort == "connector":
                said.append(f"{pin} is a connector's, open while nothing is plugged in")
            elif sort == "switch":
                said.append(f"{n.ref} is a switch, open at rest")
            elif sort in ("transistor", "bipolar") and n.kind != "input":
                said.append(f"{n.ref} lets go while it is off")
            elif role == "soft":
                soft = soft or pin
    for net, way in c.reach(name, fitted=False).items():
        gone = [ref for ref in way.split(", ") if ref in c.absent]
        if net in c.rails and gone:
            said.append(f"{gone[0]} to {net} is {c.absent[gone[0]]}")
    return "; ".join(list(dict.fromkeys(said))[:3]) or "no other part drives it", soft, unread


def called(c: Circuit, ref: str) -> str:
    """A part as a line names it: U2 (STM32G031G8U6)."""
    part = c.net.parts[ref]
    return f"{ref} ({c.numbers.get(ref) or part.value or part.symbol.partition(':')[2]})"


def judge(c: Circuit, stated: Stated, taken: frozenset[tuple[str, str]] = frozenset()) -> list[Finding]:
    """`taken`: the pins power-up-state judges (powerup.judged), left to that check."""
    found, bare = [], {}
    c.driven = stated.drives()
    stated.used |= c.driven
    for sort, ref, nodes, sources in c.inputs():
        part = c.net.parts[ref]
        name = part.pins[nodes[0].pin]
        pins = f"pin {', '.join(n.pin for n in nodes)}" + (f" ({nodes[0].name})" if nodes[0].name else "")
        at = f"{CHECK}: {ref} {pins} on {name}"
        stated.used |= {(n.ref, n.pin) for n in nodes}
        if name in c.rails or name in sources:
            continue
        if name in stated.pulled:
            found.append(Finding("note", f"{at}: held by the pull-up {pinsfile.FILE} states for {name}"))
            continue
        if sort == "input" and c.converter(ref, name):
            continue
        said = {c.undriven(n, stated) for n in nodes} - {""}
        # A reset, a strap or an enable that no datasheet's word is known of here is 1 line of 1 check.
        if sort == "input" and not said and all((n.ref, n.pin) in taken for n in nodes):
            found.append(Finding("note", f"{at}: left to power-up-state, which judges it at power-up"))
            continue
        if said & ({"up", "down"} if sort == "gate" else {"up", "down", "biased"}):
            continue
        if "open" in said and sort == "input":
            continue
        holds = c.holds(name, stated, sources)
        off = [why for h in holds if (why := c.off_without(h, ref))]
        if len(off) < len(holds):
            continue
        why, soft, unread = cause(c, name, ref, stated)
        if off:
            why, soft, unread = off[0], "", None
        elif sort == "input" and not soft and all(w.endswith("only pulls one way") for w in why.split("; ")):
            found.append(Finding("note", f"{at}: left to logic-levels: only open drains drive {name}"))
            continue
        behind = beyond(c, name, ref, stated)
        if behind == "held" and not off:
            continue
        if gated(c, ref, nodes, name, stated):
            found.append(Finding("note", f"{at}: passed while the chip select of {ref} is held off"))
            continue
        # Nothing is known to hold it. It is a failure only where each reason is known too: a pin whose
        # part nobody read may hold it.
        if soft:
            found.append(Finding("not judged", f"{at}: {untold(c, soft)}"))
            continue
        if unread and (sort == "gate" or "floats" in said):
            found.append(Finding("not judged", f"{at}: {unsaid(c, unread)}"))
            continue
        if sort == "gate":
            to = f"{min(sources)}, the source of {ref}" if sources else "its source"
            fix = f"add a resistor from {name} to {to}, in the design file"
            line = f"{at}: nothing holds this gate: {why}. {c.names.cite['gate']}: {fix}{behind}"
            found.append(Finding("fail", line))
            continue
        if "floats" in said:
            fix = "add a resistor to a rail that gives its safe level, in the design file"
            line = f"{at}: nothing holds it, and its datasheet gives it no pull: {why}"
            found.append(Finding("fail", f"{line}. {c.names.cite['input']}: {fix}{behind}"))
            continue
        if len(nodes) == len(c.net.nets[name]):
            bare.setdefault(ref, []).append(nodes)
            continue
        line = f"{at}: not judged: nothing is known to hold it: {why}. {step(c, nodes[0])}{behind}"
        found.append(Finding("not judged", line))
    for ref, open_pins in bare.items():  # every pin of a part that stands alone on its net, in 1 line
        pins = [n for nodes in open_pins for n in nodes]
        named = ", ".join(f"{n.pin} ({n.name})" if n.name else n.pin for n in pins)
        line = f"{CHECK}: {ref} pin{'s' * (len(pins) > 1)} {named}: not judged: left open, wired to nothing"
        found.append(Finding("not judged", f"{line}. {step(c, pins[0], len(pins) > 1)}"))
    for ref in c.untyped():
        kind = c.net.parts[ref].symbol
        found.append(
            Finding(
                "not judged",
                f"{CHECK}: {ref}: not judged: its symbol {kind} types none of its pins, so nobody can say "
                f"which are inputs: take KiCad's own symbol, or write its facts (`workcenter ratings "
                f"<project> --facts-skeleton {ref}`)",
            )
        )
    for table, held in (("pins", stated.pins), ("connectors", stated.lines)):
        for ref, pin in sorted(set(held) - stated.used):
            found.append(
                Finding("fail", f"{CHECK}: {STATED}: {table}: {ref}.{pin} holds no input: take the entry out")
            )
    return found


def ask(c: Circuit, pin: str) -> str:
    ref, _, number = pin.partition(" pin ")
    number = number.partition(" ")[0]
    if ref in c.facts:
        return f"`undriven` of pin {number} in {c.facts[ref].where}"
    return f"`{ref}.{number}` under `pins` of {STATED}"


def step(c: Circuit, node: Node, several: bool = False) -> str:
    """What to do about an input of a part whose document nobody read here: read it, and no other part's."""
    it = "each pin" if several else "the pin"
    return (
        f"No document read here says what {called(c, node.ref)} does with {it} undriven: state what its "
        f"datasheet says ({ask(c, f'{node.ref} pin {node.pin}')}), or, where it asks for a level, give the "
        "pin that level in the design file"
    )


def unsaid(c: Circuit, node: Node) -> str:
    """The line of an input a pin may hold whose own document nobody read."""
    pin = f"{node.ref} pin {node.pin}"
    at = ask(c, pin)
    if c.names.sort(node.name) == "io":
        return (
            f"not judged: no reset state is read for {called(c, node.ref)}, whose port pin {node.pin} "
            f"{node.name} may hold it: state what its datasheet gives the pin in reset (`up`, `down` or "
            f"`floats`), as {at}, with its page"
        )
    return (
        f"not judged: {pin} {node.name} may hold it: it is bidirectional, and nothing says whether it drives "
        f"the line at all times: state what the pin does undriven, as {at}, with its datasheet's page"
    )


def untold(c: Circuit, soft: str) -> str:
    """The line of an input beside a pin that may drive it, for all its symbol says."""
    pin = " ".join(soft.split()[:3])
    return (
        f"not judged: {soft} may drive it, and its symbol gives the pin no type: take KiCad's own symbol, or "
        f"state `{DRIVEN}`, or what the pin does undriven, as {ask(c, pin)}, with its datasheet's page"
    )


def beyond(c: Circuit, name: str, taker: str, stated: Stated) -> str:
    """`held` where a connector's stated pin holds the net and the input's part is fed through the same
    connector, so that it has no supply while the connector is open; else what to add to the line."""
    more = ""
    for net in c.reach(name):
        for n in c.net.nets[net]:
            key = (n.ref, n.pin)
            if c.sorts[n.ref] != "connector" or n.ref in c.absent or net in c.rails:
                continue
            roots = frozenset().union(*(c.upstream(rail)[1] for rail in c.supplies(taker)))
            fed = roots == {n.ref}
            if key in stated.lines:
                stated.used.add(key)
                if fed:
                    return "held"
                away = ", ".join(sorted(roots - {n.ref})) or "no connector the schematic shows"
                more = f". {STATED} states {n.ref}.{n.pin}, and {taker} is fed from {away} with {n.ref} open"
            elif fed:
                more = f"; or state what holds {n.ref}.{n.pin} on the other board, "
                more += f"under `connectors` of {STATED}"
    return more


def gated(c: Circuit, ref: str, nodes: list[Node], name: str, stated: Stated) -> bool:
    """A clock or data input of a part whose chip select a resistor or a pull holds off."""
    if any(c.names.sort(n.name) != "bus" for n in nodes):
        return False
    for pin, net in c.net.parts[ref].pins.items():
        node = c.pins[(ref, pin)]
        if c.names.sort(node.name) != "select" or net == name or net in c.rails:
            continue
        holds = c.holds(net, stated, frozenset())
        if c.undriven(node, stated) == "up" or any(
            h.rail in c.rails and h.rail not in c.grounds for h in holds
        ):
            return True
    return False


def gate(project, out: Path, strict: bool, cli) -> dict:
    """The ERC gate's part: red on an input nothing holds, and with --strict on one not judged."""
    text, stderr = pinsfile.netlist(project, out / "pins", cli)
    if text is None:
        return told([Finding("fail", f"{CHECK}: kicad-cli wrote no netlist: {stderr}")], strict)
    names, spans, unread = read_names(), volts(project.dir), []
    try:
        library = ratings.find_facts(project.dir)
        facts = ratings.read_facts(library) if library else []
        parts = project.dir / "parts.csv"
        rows = ratings.parts_rows([parts], cli) if parts.is_file() else []
        circuit = Circuit(
            text, facts, lambda net: ratings.part_numbers(net, rows), names, spans, levels(project.dir)
        )
    except (ValueError, OSError) as exc:  # a Refusal is a ValueError: what the symbols say is judged alone
        first = str(exc).splitlines()[0]
        unread = [Finding("not judged", f"{CHECK}: not judged with the parts' facts: {first}")]
        circuit = Circuit(text, [], lambda net: {}, names, spans, levels(project.dir))
    try:
        taken = powerup.judged(
            circuit.net,
            powerup.part_numbers(circuit.net, project.dir / "parts.csv"),
            powerup.stated_volts(project.dir / "ratings.json"),
            powerup.absent_on(text),
        )
        found = judge(circuit, read_stated(project.dir, circuit.net), frozenset(taken))
    except Refusal as exc:
        found = [Finding("fail", f"{CHECK}: {exc}")]
    return told(unread + found, strict)


def levels(folder: Path) -> list:
    """The entries of logic levels, Via's table before the project's own, as logic-levels reads them. A
    file that is not as that check reads it gives none here: its own line names the fault."""
    try:
        return [*logiclevels.read_table(logiclevels.TABLE), *logiclevels.read_own(folder)]
    except (ValueError, OSError):
        return []


def volts(folder: Path) -> dict[str, tuple[float, float]]:
    """The spans ratings.json states for its nets. A file that is not as `ratings` reads it states none:
    `workcenter ratings` names its fault."""
    try:
        nets = json.loads((folder / "ratings.json").read_text(encoding="utf-8"))["nets"]
        return {name: (float(said["volts"][0]), float(said["volts"][1])) for name, said in nets.items()}
    except (OSError, ValueError, KeyError, TypeError, IndexError, AttributeError):
        return {}


def told(found: list[Finding], strict: bool) -> dict:
    fails = [f.line for f in found if f.status == "fail"]
    unjudged = [f.line for f in found if f.status == "not judged"]
    said = f"floating inputs: {len(fails)} fail, {len(unjudged)} not judged"
    return {
        "red": bool(fails) or (strict and bool(unjudged)),
        # Said only where there is something to say: ERC's summary is quoted in every board's report.
        "summary": said if fails or unjudged else "",
        "failures": short(fails + (unjudged if strict else [])),
        "warnings": [] if strict else short(unjudged),
        "notes": [f.line for f in found if f.status == "note"],
        "not_judged": len(unjudged),
    }


def short(lines: list[str]) -> list[str]:
    more = len(lines) - SHOWN
    return lines[:SHOWN] + ([f"{CHECK}: ... {more} more: correct these and run again"] if more > 0 else [])
