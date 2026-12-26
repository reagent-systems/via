"""powerseq — the order a board's supplies come up in, and the charge its source and switches give at
switch-on, read from the schematic's netlist.

The ERC gate runs it on every schematic (`gate`). Nothing is declared for what the netlist says: each
supply net's source is the part whose output stands on it, and that part's input, enable and power-good
wiring say which net waits for which. 5 rules:

    usb       the capacitance a USB port meets at plug-in, against USB 2.0's limit
    source    the same behind any other connector or battery, against what power.json states of the source
    fuse      the charge through a fuse on that way, against the fuse's stated melting I2t
    switch    the charging current of a load switch, C x dV/dt, against the switch's own limit. A MOSFET
              whose body diode conducts from the supply to the load is none: it passes on, as a diode does
    order     a part on 2 supplies or more, against the order its datasheet asks for
    backfeed  a pin that a driver or a pull-up on another supply holds up while its own part is off

What is known of parts, and each number, is in rules/power/power-sequence.json with its document. What
no file of the board can say stands in the project's power.json, under "power-sequence" (KEYS). A thing
nobody could judge is `not judged`: a warning, and a failure under --strict. A part marked DNP is not on
the board; one left out of the BOM still is.

Standard library only. tools/workcenter exports the netlist, tools/ratings.py reads it.
"""

from __future__ import annotations

import fnmatch
import json
import re
from dataclasses import dataclass, field
from pathlib import Path

import battery
import powerentry
import powerfile
import ratings

# The documents this file cites, by their ids in rules/references/index.json (`workcenter references rules`).
CITES = {"ti-slva670a": "section 1, equation 1, page 2: the inrush current is C x dV/dt"}

RULES = Path(__file__).resolve().parents[1] / "rules" / "power" / "power-sequence.json"
CHECK = "power-sequence"
FILE = powerfile.label(CHECK)  # as a line names the place: power.json under "power-sequence"
INRUSH = "SLVA670A, section 1, page 2"

GROUND_RE = re.compile(r"(?:[ADPES]?GND|[ADPS]?VSS|VEE|EP|EPAD|PAD|SHIELD)[A-Z0-9]*", re.I)
SUPPLY_RE = re.compile(
    r"(?:[ADP]|IO|QSPI)?V(?:CC|DD|IN|BAT|IO|BUS|SYS|M|S|\+)\w*|V|\d+V\d*|V\d+(?:V?\d*)", re.I
)
OUTPUT_RE = re.compile(r"V?OUT\d*|VO|V?REG\w*OUT\w*|SYS|PMID", re.I)
SWITCHING_RE = re.compile(r"(?:\w*_)?(?:SW|LX|PH|PHASE)\d*|L[12]", re.I)
ENABLE_RE = re.compile(r"(?:EN|ENA|ENABLE|ON|RUN|CE|SHDN|SHUTDOWN|ONOFF|CTRL)\d*(?:UVLO)?", re.I)
GOOD_RE = re.compile(r"(?:PG|PGOOD|PWRGD|PWROK|POK|POWERGOOD)\d*", re.I)
DRIVES = ("output", "tri_state")  # KiCad's pin types that hold a net up by themselves
TAKES = ("input", "bidirectional", "tri_state")

KEYS = {  # a table of power.json -> the forms its entries take, each a set of keys beside `source`
    "sources": (
        {"farads_max"},
        {"limits_itself"},
        {"volts", "ohms_min", "amps_max"},
        {"volts", "rise_seconds", "amps_max"},
    ),
    "fuses": ({"volts", "melting_a2s", "ohms_min"},),
    "switches": ({"volts", "rise_seconds", "amps_max"},),
    "parts": ({"any_order"}, {"first_then"}, {"makes"}),
    "signals": ({"why"},),
}


def plain(name: str) -> str:
    """A pin's name as it is compared: `V_{CCA}` and `VCCA` are 1 name. An overbar stays, as `~`."""
    return re.sub(r"[^A-Za-z0-9+~]", "", name).upper()


def is_ground(name: str) -> bool:
    return GROUND_RE.fullmatch(plain(name)) is not None


def si(value: float, unit: str) -> str:
    return ratings.si(value, unit)


# ---------------------------------------------------------------- what a part is


def kind_of(part) -> str:
    """What a part is, by its symbol, else its footprint, else its reference: a changed name of 1 of
    them leaves the others."""
    lib, _, name = part.symbol.partition(":")
    foot, _, pattern = part.footprint.partition(":")
    ref = re.match(r"[A-Za-z]*", part.ref).group().upper()
    known_as = (
        ("led", r"LED(_.*)?", r"LED_", ()),
        ("ferrite", r"FerriteBead.*|L_Ferrite.*", None, ("FB",)),
        ("fuse", r"(Poly)?fuse.*", r"Fuse", ("F",)),
        ("capacitor", r"(C|CP|C_.*|CP_.*|CP1.*)", r"Capacitor_", ("C",)),
        ("inductor", r"(L|L_.*)", r"Inductor_", ("L",)),
        ("resistor", r"(R|R_(US|Small.*))", None, ("R",)),
        ("diode", r"(D|D_.*|BAT54.*|BAV.*)", r"Diode_", ("D",)),
        ("battery", r"Battery.*", r"Battery", ("BT", "BAT")),
    )
    for kind, symbol, _, _ in known_as:
        if re.fullmatch(symbol, name, re.I):
            return kind
    for kind, _, footprint, _ in known_as:
        if footprint and re.match(footprint, foot, re.I):
            return kind
    for kind, _, _, refs in known_as:
        if ref in refs and len(part.pins) <= 3 and lib not in ("Transistor_FET", "Transistor_BJT"):
            return kind
    if lib.startswith("Diode"):
        return "diode"
    if lib == "Jumper" or name.startswith("NetTie"):
        return "jumper"
    if lib.startswith("Connector") or foot.startswith("Connector") or ref in ("J", "P", "CN", "X", "USB"):
        return "connector"
    if lib.startswith("Transistor") or ref == "Q":
        return "transistor"
    return "ic"


@dataclass(frozen=True)
class Stage:
    """What feeds a supply net: a part, the nets it takes its power from and the net it gives."""

    ref: str
    kind: str  # ic, diode, transistor
    ins: tuple[str, ...]
    out: str
    waits: frozenset = frozenset()  # the nets its enable follows
    gated: str = ""  # the net that switches it, when that is no supply and no power-good


@dataclass
class Report:
    fails: list[str] = field(default_factory=list)
    unjudged: list[str] = field(default_factory=list)
    held: list[str] = field(default_factory=list)


class Board:
    """The supplies of a netlist: wires joined, grounds named, and each supply net's stages."""

    def __init__(self, net, words: dict[str, str] | None = None) -> None:
        self.net = net
        self.words = words or {}  # reference -> its library's description and keywords
        self.kind = {ref: kind_of(part) for ref, part in net.parts.items()}
        self.pins: dict[str, list] = {ref: [] for ref in net.parts}  # ref -> (node of the netlist, net)
        for name, nodes in net.nets.items():
            for node in nodes:
                self.pins[node.ref].append((node, name))
        self.up: dict[str, str] = {name: name for name in net.nets}  # a fuse is a wire
        self.unfused: dict[str, str] = dict(self.up)  # a fuse is open
        self.grounds = {
            name
            for name, nodes in net.nets.items()
            if is_ground(name.rsplit("/", 1)[-1])
            or name.rsplit("/", 1)[-1] in ("0V", "COM")
            or any(n.kind == "power_in" and is_ground(n.name) for n in nodes)
            or any(n.kind == "passive" and plain(n.name) in ("GND", "VSS") for n in nodes)
        }
        self.switching = {
            name
            for ref in net.parts
            if self.kind[ref] in ("ic", "transistor")
            for n, name in self.pins[ref]
            if SWITCHING_RE.fullmatch(plain(n.name))
        }
        for name, nodes in net.nets.items():  # a discrete converter's node: a coil, a transistor and a diode
            met = {self.kind[n.ref] for n in nodes if plain(n.name) not in ("G", "B")}
            if {"inductor", "transistor", "diode"} <= met:
                self.switching.add(name)
        for ref, part in net.parts.items():
            if len(part.pins) == 2 and self._wire(ref):
                a, b = part.pins.values()
                self._join(self.up, a, b)
                if self.kind[ref] != "fuse":
                    self._join(self.unfused, a, b)
        self.ground = {self.at(g) for g in self.grounds}
        self.called: dict[tuple[str, str], str] = {}  # (reference, plain pin name) -> the symbol's name
        self.supplies = {ref: self._supplies(ref) for ref in net.parts}
        self.wired = dict(self.up)  # the wires alone: a filter's resistor limits what flows at switch-on
        self._filtered()
        self.ground = {self.at(g) for g in self.grounds}
        self.supplies = {ref: self._supplies(ref) for ref in net.parts}
        self.fed: dict[str, list[Stage]] = {}
        self._stages()

    def at(self, name: str) -> str:
        while self.up[name] != name:
            name = self.up[name]
        return name

    def _join(self, up: dict[str, str], a: str, b: str) -> None:
        while up[a] != a:
            a = up[a]
        while up[b] != b:
            b = up[b]
        up[max(a, b)] = min(a, b)

    def _wire(self, ref: str) -> bool:
        kind, part = self.kind[ref], self.net.parts[ref]
        if kind == "inductor":
            return not self.switching & set(part.pins.values())
        if kind == "resistor":
            return ratings.part_value(part.value) == 0
        return kind in ("fuse", "ferrite") or (kind == "jumper" and "Bridged" in part.symbol)

    def show(self, at: str) -> str:
        """A node by the name its reader knows: the shortest of its nets that KiCad did not make up."""
        names = [n for n in self.net.nets if self.at(n) == at]
        return min(names, key=lambda n: (n.startswith(("Net-(", "unconnected-")), len(n), n))

    def _typed(self, ref: str) -> bool:
        """Whether a symbol gives its supply pins a power type: 1 that types its ground alone does not."""
        return any(n.kind in ("power_in", "power_out") and not is_ground(n.name) for n, _ in self.pins[ref])

    def _supplies(self, ref: str) -> dict[str, str]:
        """An IC's supply pins by plain name -> net. A symbol whose pins carry no power type is read by
        its pins' names. A pin left open takes nothing."""
        if self.kind[ref] in ("capacitor", "resistor", "inductor", "diode", "led", "fuse", "battery"):
            return {}
        pins = [(n, name) for n, name in self.pins[ref] if self.at(name) not in self.ground]
        typed = self._typed(ref)
        out = {}
        for n, name in pins:
            called = plain(n.name)
            alone = len(self.net.nets[name]) == 1
            named = not typed and self.kind[ref] == "ic" and SUPPLY_RE.fullmatch(called)
            if alone or is_ground(n.name) or called in ("S", "D", "SOURCE", "DRAIN"):
                continue  # a switch's own ends, inside a part that holds one, are no supply of it
            if (n.kind == "power_in" or named) and not self._bypass(ref, name):
                out[called or n.pin] = name
                self.called[ref, called or n.pin] = n.name or n.pin
        return out

    def _bypass(self, ref: str, name: str) -> bool:
        """A net of 1 part and its capacitors: the part's own regulator stands on it, or ERC names it."""
        others = {n.ref for n in self.net.nets[name]} - {ref}
        return all(self.kind[r] == "capacitor" for r in others)

    def _filtered(self) -> None:
        """A supply pin whose net 1 resistor alone feeds stands on the net behind the resistor."""
        for name in {n for pins in self.supplies.values() for n in pins.values()}:
            others, feeds = [], []
            for n in self.net.nets[name]:
                kind = self.kind[n.ref]
                if kind == "resistor" and len(self.net.parts[n.ref].pins) == 2:
                    feeds.append(next(v for v in self.net.parts[n.ref].pins.values() if v != name))
                elif kind != "capacitor" and n.kind not in ("power_in", "input"):
                    others.append(n)
            taken = {self.at(v) for pins in self.supplies.values() for v in pins.values()}
            feeds = [
                f
                for f in feeds
                if self.at(f) not in self.ground
                and (self.at(f) in taken or any(self.kind[n.ref] == "connector" for n in self.net.nets[f]))
            ]
            if len(feeds) == 1 and not others:
                self._join(self.up, name, feeds[0])

    # ------------------------------------------------------------ what feeds what

    def _stages(self) -> None:
        self.outputs: dict[str, set[str]] = {}
        for ref in self.net.parts:
            if self.kind[ref] == "ic":
                self._ic(ref)
        self.doors = self._doors()
        waiting = [r for r in self.net.parts if self.kind[r] in ("diode", "transistor")]
        while True:  # a diode or a transistor passes on what stands before it, so each pass may find more
            found = [s for r in waiting if not self.stage_of(r) for s in self._passed(r)]
            for s in found:
                self.fed.setdefault(s.out, []).append(s)
            if not found:
                return
            self.doors = self._doors()

    def make(self, ref: str, pins: list[str]) -> None:
        """A supply pin that the part itself drives, as its datasheet says and its symbol does not."""
        for pin in pins:
            if pin not in self.supplies[ref]:
                raise ValueError(f"{FILE}: parts: {ref}: makes: {ref} has no supply pin {pin}")
            at = self.at(self.supplies[ref].pop(pin))
            ins = tuple(sorted({self.at(n) for n in self.supplies[ref].values()} - {at}))
            self.outputs.setdefault(ref, set()).add(at)
            self.fed.setdefault(at, []).append(Stage(ref, "ic", ins, at))

    def stage_of(self, ref: str) -> list[Stage]:
        return [s for stages in self.fed.values() for s in stages if s.ref == ref]

    def _ic(self, ref: str) -> None:
        typed = self._typed(ref)
        outs = set()
        for n, name in self.pins[ref]:
            called, at = plain(n.name), self.at(name)
            if at in self.ground:
                continue
            if SWITCHING_RE.fullmatch(called) or name in self.switching and n.kind in ("output", "power_out"):
                for other in self.net.nets[name]:
                    if self.kind[other.ref] == "inductor":
                        far = next((v for v in self.net.parts[other.ref].pins.values() if v != name), name)
                        if far not in self.switching and self.at(far) not in self.ground:
                            outs.add(self.at(far))
            elif n.kind == "power_out" or (not typed and OUTPUT_RE.fullmatch(called)):
                if len(self.net.nets[name]) > 1:
                    outs.add(at)
        ins = tuple(sorted({self.at(n) for n in self.supplies[ref].values()} - outs))
        self.outputs[ref] = outs
        if not ins:
            return  # nothing it is fed from: its output is no supply this reader can place
        waits, gated = set(), ""
        for n, name in self.pins[ref]:
            called = plain(n.name)
            if n.kind in ("power_in", "power_out") or not ENABLE_RE.fullmatch(called):
                continue
            nets, driver = self._held_by(name)
            waits |= nets
            gated = gated or driver
        for out in outs:
            self.fed.setdefault(out, []).append(Stage(ref, "ic", ins, out, frozenset(waits), gated))

    def _held_by(self, name: str) -> tuple[set[str], str]:
        """What an enable's net follows: the supplies it is tied to or that a power-good pin answers for,
        and the net's own name when something else switches it."""
        at = self.at(name)
        ins = {self.at(v) for pins in self.supplies.values() for v in pins.values()}
        if at in ins or at in self.ground or len(self.net.nets[name]) == 1:
            return ({at} if at in ins else set()), ""
        pulls, nets = set(), set()
        gated = ""
        for n in self.net.nets[name]:
            kind = self.kind[n.ref]
            if kind == "resistor" and len(self.net.parts[n.ref].pins) == 2:
                far = self.at(next((v for v in self.net.parts[n.ref].pins.values() if v != name), name))
                pulls |= {far} - self.ground
            elif GOOD_RE.fullmatch(plain(n.name)):
                good = {self.at(v) for m, v in self.pins[n.ref] if m.kind == "power_out"}
                good |= self._behind_coil(n.ref)
                nets |= {("open", *sorted(good))} if n.kind in ("open_collector", "passive") else good
            elif kind in ("connector", "transistor", "jumper") or n.kind in (
                *DRIVES, "bidirectional", "open_collector",
            ):  # fmt: skip
                gated = name
            elif kind == "ic" and "Switch" in self.net.parts[n.ref].symbol:
                gated = name
        waits = set()
        for good in nets:
            if isinstance(good, tuple):  # an open-drain power-good raises nothing without its pull-up
                waits |= set(good[1:]) if pulls else set()
            else:
                waits.add(good)
        return waits | {p for p in pulls if p in ins}, gated

    def _behind_coil(self, ref: str) -> set[str]:
        out = set()
        for _, name in self.pins[ref]:
            if name in self.switching:
                for other in self.net.nets[name]:
                    if self.kind[other.ref] == "inductor":
                        out |= {self.at(v) for v in self.net.parts[other.ref].pins.values() if v != name}
        return out - {self.at(n) for n in self.switching} - self.ground

    def _taken(self) -> set[str]:
        """Every net a part takes power from."""
        taken = {self.at(v) for pins in self.supplies.values() for v in pins.values()}
        return taken | {i for stages in self.fed.values() for s in stages for i in s.ins}

    def _doors(self) -> dict[str, list]:
        """The nets a source off the board, or a battery, feeds: net -> its connector's pins."""
        taken = self._taken()
        out: dict[str, list] = {}
        taken |= self._before(taken)
        for ref in self.net.parts:
            if self.kind[ref] not in ("connector", "battery"):
                continue
            for n, name in self.pins[ref]:
                at = self.at(name)
                port = plain(n.name).startswith("VBUS")
                own = self.supplies[ref].values()
                if at in self.ground or self.fed.get(at) or (name in own and not port):
                    continue
                if at in taken or port or self.kind[ref] == "battery":
                    out.setdefault(at, []).append(n)
        return out

    def _before(self, taken: set[str]) -> set[str]:
        """The nets that stand before a taken one, behind a diode or a transistor: a plug's own net."""
        out: set[str] = set()
        coils = {self.at(n) for n in self.switching}
        while True:
            more = set()
            for ref in self.net.parts:
                ends = self._ends(ref)
                ways = [(a, k) for a in ends.get("A", []) for k in ends.get("K", [])]
                for x, y in ((x, y) for x in ends.get("S", []) for y in ends.get("D", [])):
                    ways += [(x, y), (y, x)]
                more |= {
                    a for a, k in ways if k in taken | out and a not in taken | out | self.ground | coils
                }
            if not more:
                return out
            out |= more

    def _ends(self, ref: str) -> dict[str, list[str]]:
        """A diode's or a transistor's nets by the end: A and K, or G, S and D (a base is G, an emitter S,
        a collector D). {} for a clamp: a zener, a TVS, a pair of diodes with an end at ground."""
        if self.kind[ref] not in ("diode", "transistor"):
            return {}
        ends: dict[str, list[str]] = {}
        for n, name in self.pins[ref]:
            called = re.sub(r"\d", "", plain(n.name))
            ends.setdefault({"B": "G", "E": "S", "C": "D"}.get(called, called), []).append(self.at(name))
        if self.kind[ref] == "diode":
            clamp = re.match(
                r"(D_TVS|D_Zener|SM[ABCF]|ESD|PESD|BZ|MMSZ)", self.net.parts[ref].symbol.split(":")[-1]
            )
            if clamp or {at for on in ends.values() for at in on} & self.ground:
                return {}
        return ends

    def _passed(self, ref: str) -> list[Stage]:
        ends, live = self._ends(ref), set(self.fed) | set(self.doors)
        if self.kind[ref] == "diode":
            pairs = {(a, k) for a in ends.get("A", []) for k in ends.get("K", []) if a in live and a != k}
            return [Stage(ref, "diode", (a,), k) for a, k in sorted(pairs)]
        if not all(ends.get(e) for e in "GSD"):
            return []
        a, b = ends["S"][0], ends["D"][0]
        if a == b or {a, b} & self.ground or (a in live) == (b in live):
            return []
        source, load = (a, b) if a in live else (b, a)
        if load not in self._taken() | self._before(self._taken()):
            return []
        # The diode inside a MOSFET conducts from an N-channel's source, and from a P-channel's drain.
        # Where the supply stands on that end, the load follows it whatever the gate does.
        if source == {"N": a, "P": b}.get(self._channel(ref)):
            return [Stage(ref, "transistor", (source,), load)]
        return [Stage(ref, "transistor", (source,), load, gated=self._gate(ref, ends["G"][0]))]

    def _channel(self, ref: str) -> str:
        """N or P, as a MOSFET's symbol or its library's words say; '' where neither says, or both do."""
        said = f"{self.net.parts[ref].symbol} {self.words.get(ref, '')}"
        sorts = {s.upper() for s in re.findall(r"(?i)(?<![a-z])([np])-?(?:channel|mos)", said)}
        return sorts.pop() if len(sorts) == 1 else ""

    def _gate(self, ref: str, at: str) -> str:
        """'' for a gate that hangs at ground, which is a transistor always on; else what drives it."""
        if at in self.ground:
            return ""
        for name in (n for n in self.net.nets if self.at(n) == at):
            for n in self.net.nets[name]:
                if n.ref != ref and self.kind[n.ref] not in ("resistor", "capacitor", "diode"):
                    return name
        return "" if self._far_ground(at) else self.show(at)

    def _far_ground(self, at: str) -> bool:
        return any(
            self.kind[r] == "resistor"
            and at in (ends := [self.at(v) for v in p.pins.values()])
            and set(ends) & self.ground
            for r, p in self.net.parts.items()
        )

    # ------------------------------------------------------------ which net waits for which

    def follows(self, at: str, seen: tuple = ()) -> set[str]:
        """The nets that are up whenever `at` is: those its sources take their power or enable from. Of
        2 sources, and of the 2 inputs of 1, either may be the one that runs: only what both ask for."""
        if at in seen:
            return set()
        each = []
        for s in self.fed.get(at, []):
            inputs = [{i} | self.follows(i, (*seen, at)) for i in s.ins]
            own = set.intersection(*inputs) if inputs else set()
            for w in s.waits:
                own |= {w} | self.follows(w, (*seen, at))
            each.append(own)
        return set.intersection(*each) if each else set()

    def switched(self, at: str, seen: tuple = ()) -> dict[str, str]:
        """The parts that can each keep `at` down: reference -> the net that switches it."""
        if at in seen or not self.fed.get(at):
            return {}
        each = []
        for s in self.fed[at]:
            inputs = [self.switched(i, (*seen, at)) for i in s.ins]
            own = {r: g for r, g in inputs[0].items() if all(r in i for i in inputs)} if inputs else {}
            each.append(own | ({s.ref: s.gated} if s.gated else {}))
        return {r: g for r, g in each[0].items() if all(r in e for e in each)}

    def roots(self, at: str, seen: tuple = ()) -> set[str]:
        if at in seen:
            return set()
        if not self.fed.get(at):
            return {at}
        return set().union(*(self.roots(i, (*seen, at)) for s in self.fed[at] for i in s.ins))

    def alone(self, a: str, b: str) -> str:
        """Why `a` can stand while `b` is down; '' when it cannot, as far as the netlist says."""
        if a == b or b in self.follows(a):
            return ""
        gates = {r: g for r, g in self.switched(b).items() if r not in self.switched(a)}
        if gates:
            ref, gate = min(gates.items())
            return f"{ref} switches {self.show(b)} by {gate}"
        extra = self.roots(a) - self.roots(b)
        if any(self._plugs(x) & self._plugs(y) for x in extra for y in self.roots(b)):
            return ""  # 1 plug brings both
        if extra and (self.fed.get(a) or a in self.doors) and (self.fed.get(b) or b in self.doors):
            return f"{self.show(min(extra))} feeds {self.show(a)} and not {self.show(b)}"
        return ""

    def _plugs(self, at: str) -> set[str]:
        return {n.ref for n in self.doors.get(at, [])}

    # ------------------------------------------------------------ capacitance

    def reach(self, starts: set[str], fused: bool = True, most_ohms: float = 0.0) -> tuple[set[str], list]:
        """The nets a source charges at once from `starts`: through wires, diodes, transistors that are
        always on, and resistors under `most_ohms`. The switched transistors it ends at come beside."""
        table = self.wired if fused else self.unfused

        def root(name: str) -> str:
            while table[name] != name:
                name = table[name]
            return name

        groups: dict[str, set[str]] = {}
        for name in self.net.nets:
            groups.setdefault(root(name), set()).add(name)
        seen, todo, gates = set(), [root(s) for s in starts], []
        while todo:
            here = todo.pop()
            if here in seen or groups[here] & self.grounds:
                continue
            seen.add(here)
            for name in groups[here]:
                for n in self.net.nets[name]:
                    kind, part = self.kind[n.ref], self.net.parts[n.ref]
                    if kind == "resistor" and len(part.pins) == 2:
                        ohms = ratings.part_value(part.value)
                        if ohms is not None and ohms < most_ohms:
                            todo += [root(v) for v in part.pins.values()]
                    elif kind in ("diode", "transistor"):
                        for s in self.stage_of(n.ref):
                            if self.at(name) not in s.ins:
                                continue
                            if s.gated:
                                gates.append(s)
                            else:
                                todo += [root(v) for v in part.pins.values() if self.at(v) == s.out]
        return {n for r in seen for n in groups[r]}, gates

    def stands(self, at: str, refs: set[str]) -> set[str]:
        """The nets of a node that these parts' own pins stand on, or all of it when none does."""
        names = {n for n in self.net.nets if self.at(n) == at}
        return {n for n in names if any(p.ref in refs for p in self.net.nets[n])} or names

    def capacitors(self, names: set[str]) -> list[str]:
        """The capacitors from these nets to ground, an electrolytic's and a ceramic's alike."""
        out = []
        for ref, part in self.net.parts.items():
            if self.kind[ref] == "capacitor" and len(part.pins) >= 2:
                on = set(part.pins.values())
                if on & names and on & self.grounds:
                    out.append(ref)
        return sorted(out, key=lambda r: (re.sub(r"\d", "", r), int(re.sub(r"\D", "", r) or 0)))


# ---------------------------------------------------------------- the files


def read_rules(path: Path = RULES) -> dict:
    return json.loads(path.read_text(encoding="utf-8"))


def cite(rules: dict, entry: dict) -> str:
    return f"[{rules['documents'][entry['doc']]['number']}, {entry['where']}]"


def _positive(value: object) -> bool:
    return isinstance(value, (int, float)) and not isinstance(value, bool) and 0 < value < 1e15


def read_stated(path: Path) -> dict:
    """This check's part of power.json, or its tables empty when there is none. Raises ValueError on what
    it does not take."""
    data = powerfile.section(path, CHECK)
    if data is None:
        return {k: {} for k in KEYS}
    if set(data) - set(KEYS):
        raise ValueError(f"{FILE}: an object with {', '.join(KEYS)} is asked, and no other key")
    for table, entries in data.items():
        if not isinstance(entries, dict):
            raise ValueError(f"{FILE}: {table}: an object is asked")
        for name, entry in entries.items():
            where = f"{FILE}: {table}: {name}"
            if not isinstance(entry, dict) or set(entry) - {"source"} not in KEYS[table]:
                forms = " or ".join("+".join(sorted(f)) for f in KEYS[table])
                raise ValueError(f"{where}: `source` and {forms} are asked, and no other key")
            if not isinstance(entry.get("source"), str) or len(entry["source"].split()) < 2:
                raise ValueError(f"{where}: `source` names the document and the page its facts come from")
            for key, value in entry.items():
                if key in ("source", "why"):
                    if not isinstance(value, str) or not value.strip():
                        raise ValueError(f"{where}: {key}: a text is asked")
                elif key in ("any_order", "limits_itself"):
                    if value is not True:
                        raise ValueError(f"{where}: {key}: only true is taken")
                elif key == "makes":
                    if not isinstance(value, list) or not value or not all(isinstance(x, str) for x in value):
                        raise ValueError(
                            f"{where}: makes: a list of the part's own output pins' names is asked"
                        )
                elif key == "first_then":
                    pairs = isinstance(value, list) and value
                    if not pairs or not all(
                        isinstance(p, list) and len(p) == 2 and all(isinstance(x, str) for x in p)
                        for p in value
                    ):
                        raise ValueError(f"{where}: first_then: pairs of 2 supply pins' names are asked")
                elif not _positive(value):
                    raise ValueError(f"{where}: {key}: a number above 0 is asked")
    return {k: data.get(k, {}) for k in KEYS}


def names_of(part, mpn: str) -> set[str]:
    """Every name a part goes by: its Value, its symbol, its part number, its fields of a number."""
    out = {part.symbol.partition(":")[2], mpn, *(part.value.split() or [""])}
    out |= {v for k, v in part.fields.items() if re.search(r"mpn|part.?n|manufacturer.?p", k, re.I)}
    return {n.upper() for n in out if n}


def known(rules: dict, part, mpn: str) -> dict | None:
    names = names_of(part, mpn)
    for entry in rules["parts"]:
        if any(fnmatch.fnmatchcase(n, m.upper()) for n in names for m in entry["match"]):
            return entry
    return None


# ---------------------------------------------------------------- the judgement


class Judge:
    # The connectors power leaves the board at (powerentry.leaves): no source's charge is asked there.
    leaves: frozenset[str] = frozenset()

    def __init__(self, net, rules: dict, stated: dict, mpns=None, facts=None, words=None) -> None:  # noqa: PLR0913
        self.b, self.rules, self.stated = Board(net, words), rules, stated
        self.net, self.mpns = net, mpns or {}
        self.facts = {}
        for ref, part in net.parts.items():
            self.facts[ref] = ratings.facts_of(facts, part, self.mpns.get(ref, "")) if facts else None
        self.of = {ref: known(rules, part, self.mpns.get(ref, "")) for ref, part in net.parts.items()}
        self.out, self.used = Report(), set()
        for ref, entry in stated["parts"].items():
            if "makes" in entry and ref in net.parts:
                self.used.add(("parts", ref))
                self.b.make(ref, [plain(p) for p in entry["makes"]])

    def run(self) -> Report:
        self.doors()
        self.switches()
        self.order()
        self.backfeed()
        self.unused()
        return self.out

    def take(self, table: str, *names: str) -> dict | None:
        for name in names:
            if name in self.stated[table]:
                self.used.add((table, name))
                return self.stated[table][name]
        return None

    def farads(self, refs: list[str], volts: float) -> tuple[float, list[str]]:
        """The capacitance that charge between 0 V and `volts` stands for, and the parts whose Value holds
        no number. A capacitor whose facts hold its DC bias curve counts as its charge over the voltage."""
        total, unread = 0.0, []
        for ref in refs:
            value = ratings.part_value(self.net.parts[ref].value)
            data = self.facts[ref].data if self.facts[ref] is not None else {}
            if value is None:
                value = data.get("farads")
            if value is None or len(self.net.parts[ref].pins) > 2:  # an array: 1 Value, several parts
                unread.append(ref)
                continue
            total += value * _kept(data.get("kept"), volts)
        return total, unread

    def list_caps(self, refs: list[str]) -> str:
        said = [f"{r} {self.net.parts[r].value}" for r in refs[:6]]
        return ", ".join(said) + (f" and {len(refs) - 6} more" if len(refs) > 6 else "")

    def doors(self) -> None:
        """The charge each source off the board gives at plug-in: rules usb, source and fuse."""
        b, usb = self.b, self.rules["usb"]
        fed = {s.ref for stages in b.fed.values() for s in stages}
        unfed = (
            {  # a net a supply pin stands on and nothing read here feeds: a bridge, a test point
                b.at(v)
                for ref, pins in b.supplies.items()
                if b.kind[ref] == "ic" and (ref in fed or b.supplies[ref])
                for v in pins.values()
            }
            - set(b.doors)
            - set(b.fed)
        )
        charged = {
            b.at(n)
            for at in b.doors
            for n in b.reach(b.stands(at, b._plugs(at)), most_ohms=usb["load_ohms"])[0]
        }
        for at in sorted(set(b.doors) | (unfed - charged)):
            pins = b.doors.get(at, [])
            port = self.usb_port(pins)
            stands = b.stands(at, {n.ref for n in pins})
            nets, _ = b.reach(stands, most_ohms=usb["load_ohms"])
            refs = b.capacitors(nets)
            if not refs:
                continue
            name = min(stands, key=lambda n: (n.startswith(("Net-(", "unconnected-")), len(n), n))
            fuses = [
                r for r, p in self.net.parts.items() if b.kind[r] == "fuse" and set(p.pins.values()) & nets
            ]
            said = self.take("sources", *(n for n in self.net.nets if b.at(n) == at))
            if port:
                self.port(name, port, refs, said)
            else:
                self.source(name, pins, refs, said)
            for ref in fuses:
                self.fuse(ref, at, pins)

    def usb_port(self, pins: list):
        """The pin of a USB port that feeds a net, or None. A port with a VBUS pin is one; a connector that
        only its Value, symbol or footprint calls USB, and a type A receptacle, which gives power, are one
        when no other connector feeds the net."""
        for node in pins:
            part = self.net.parts[node.ref]
            said = " ".join((part.value, part.symbol, part.footprint)).replace("_", " ")
            other = any(n.ref != node.ref for n in pins)
            named = plain(node.name).startswith("VBUS")
            gives = re.search(r"USB\d* ?A\b|USB\d* A |type.?A\b", said, re.I)
            if (named and not (gives and other)) or (re.search(r"\bUSB", said, re.I) and not other):
                return node
        return None

    def port(self, name: str, node, refs: list[str], said: dict | None) -> None:
        usb = self.rules["usb"]
        total, unread = self.farads(refs, usb["volts_max"])
        doc, pin = cite(self.rules, usb), f"{node.ref} pin {node.pin}"
        if said is not None:
            self.out.fails.append(
                f"{CHECK}: usb: {FILE} states a source for {name}, which is the USB port {node.ref}: USB "
                f"sets what it gives. Take the entry out {doc}"
            )
        if total > usb["farads_max"] * (1 + 1e-9):
            self.out.fails.append(
                f"{CHECK}: usb: {pin} ({name}) charges {si(total, 'F')} at plug-in: {self.list_caps(refs)}; "
                f"the limit is {si(usb['farads_max'], 'F')} {doc}. Fit less there, or put the rest "
                "behind a load switch that limits its current"
            )
        elif unread:
            self.out.unjudged.append(
                f"{CHECK}: usb: not judged: {pin} ({name}): {', '.join(unread)} has no capacitance in its "
                "Value. Write it there, as 4.7u"
            )
        else:
            self.out.held.append(f"{CHECK}: usb: {pin} ({name}) charges {si(total, 'F')} {doc}")

    def source(self, name: str, pins: list, refs: list[str], said: dict | None) -> None:
        volts = said.get("volts", 0) if said else 0
        total, unread = self.farads(refs, volts)
        where = (
            f"{pins[0].ref} pin {pins[0].pin} ({name})" if pins else f"{name}, which no part read here feeds,"
        )
        if said is None and pins and all(n.ref in self.leaves for n in pins):
            self.out.held.append(
                f"{CHECK}: source: {where}: a part of the board drives it, power leaves there"
            )
            return
        if said is None:
            self.out.unjudged.append(
                f"{CHECK}: source: not judged: {where} charges {si(total, 'F')} at switch-on "
                f"({self.list_caps(refs)}), and nothing says what its source gives. State it in {FILE}, "
                f'as "sources": {{"{name}": {{"farads_max": ..., "source": "..."}}}}'
            )
            return
        src = f"[{FILE}: {said['source']}]"
        if unread and "farads_max" in said:
            self.out.unjudged.append(
                f"{CHECK}: source: not judged: {where}: {', '.join(unread)} has no capacitance in its Value"
            )
            return
        if "farads_max" in said:
            stress, limit, unit, how = total, said["farads_max"], "F", f"charges {si(total, 'F')}"
        elif "rise_seconds" in said:
            stress, limit, unit = total * volts / said["rise_seconds"], said["amps_max"], "A"
            how = f"draws {si(stress, 'A')} into {si(total, 'F')} [{INRUSH}]"
        elif "ohms_min" in said:
            stress, limit, unit = volts / said["ohms_min"], said["amps_max"], "A"
            how = f"draws {si(stress, 'A')} through {si(said['ohms_min'], 'ohm')} into {si(total, 'F')}"
        else:
            self.out.held.append(f"{CHECK}: source: {where}: its source limits its own current {src}")
            return
        line = f"{CHECK}: source: {where} {how} at switch-on; its source gives {si(limit, unit)}"
        if stress > limit * (1 + 1e-9):
            self.out.fails.append(
                f"{line} {src}. Fit less capacitance ({self.list_caps(refs)}) or a switch that limits it"
            )
        else:
            self.out.held.append(f"{line} {src}")

    def fuse(self, ref: str, at: str, pins: list) -> None:
        """The capacitors behind the fuse charge through it once: the energy in them, C V2 / 2, is spent in
        the loop's resistance, so the I2t is C V2 / (2 R), and with the fuse's own R alone the most."""
        b, ends = self.b, list(self.net.parts[ref].pins.values())
        doors = {n for p in pins for n in self.net.nets if self._pin_on(p, n)}
        near, far = ends[0], ends[-1]
        if not doors & b.reach({near}, fused=False)[0]:
            near, far = far, near
        refs = b.capacitors(b.reach({far}, fused=False, most_ohms=self.rules["usb"]["load_ohms"])[0])
        said = self.take("fuses", ref)
        if not refs:
            if said is not None:
                self.out.held.append(f"{CHECK}: fuse: {ref} charges no capacitor")
            return
        if said is None:
            self.out.unjudged.append(
                f"{CHECK}: fuse: not judged: {ref} charges {self.list_caps(refs)} at switch-on, and nothing "
                f'says what it takes. State under "fuses" in {FILE}, from its datasheet, volts, ohms_min and '
                "melting_a2s (for a resettable fuse its trip current squared times its time to trip)"
            )
            return
        total, unread = self.farads(refs, said["volts"])
        i2t = total * said["volts"] ** 2 / (2 * said["ohms_min"])
        line = (
            f"{CHECK}: fuse: {ref} takes {i2t:.3g} A2s while {si(total, 'F')} charges to {said['volts']:g} V"
        )
        tail = f"it melts at {said['melting_a2s']:g} A2s [{FILE}: {said['source']}]"
        if i2t > said["melting_a2s"]:
            self.out.fails.append(f"{line}; {tail}. Fit a slower fuse, or less capacitance behind it")
        elif unread:
            self.out.unjudged.append(
                f"{CHECK}: fuse: not judged: {ref}: {', '.join(unread)} has no capacitance in its Value"
            )
        else:
            self.out.held.append(f"{line}; {tail}")

    def _pin_on(self, node, name: str) -> bool:
        return node in self.net.nets[name]

    def switches(self) -> None:
        """The charging current of each load switch, C x dV/dt."""
        b = self.b
        for stages in sorted(b.fed.values(), key=lambda s: s[0].ref):
            for s in stages:
                part, entry = self.net.parts[s.ref], self.of[s.ref]
                fact = (entry or {}).get("switch")
                said = self.take("switches", s.ref)
                if s.kind == "diode" or (s.kind == "transistor" and not s.gated):
                    continue
                switch = s.kind == "transistor" or fact or "load switch" in _described(part)
                switch = switch or part.symbol.startswith("Power_Management:")
                if not switch:
                    continue  # a regulator raises its output under its own current limit
                refs = b.capacitors(b.reach(b.stands(s.out, {s.ref}))[0])
                if not refs:
                    continue
                name = b.show(s.out)
                if fact and said is not None:
                    self.out.fails.append(
                        f"{CHECK}: switch: {FILE} states {s.ref}, which Via knows "
                        f"{cite(self.rules, entry)}. Take the entry out"
                    )
                if fact and fact.get("limits_itself"):
                    self.out.held.append(
                        f"{CHECK}: switch: {s.ref} limits its current {cite(self.rules, entry)}"
                    )
                    continue
                if not fact and said is None:
                    self.out.unjudged.append(
                        f"{CHECK}: switch: not judged: {s.ref} ({part.value}) switches "
                        f"{self.list_caps(refs)} onto {name}, and nothing says how fast. State volts, "
                        "rise_seconds and amps_max from its datasheet, or for a transistor from its "
                        f'gate\'s RC, under "switches" in {FILE}'
                    )
                    continue
                if fact:
                    volts, limit, src = fact["volts"], fact["amps_max"], cite(self.rules, entry)
                    slew = self.slew(s.ref, fact)
                else:
                    volts, limit = said["volts"], said["amps_max"]
                    slew, src = volts / said["rise_seconds"], f"[{FILE}: {said['source']}]"
                total, unread = self.farads(refs, volts)
                amps = total * slew
                line = (
                    f"{CHECK}: switch: {s.ref} ({part.value}) charges {si(total, 'F')} on {name} at "
                    f"{slew / 1000:.3g} V/ms: {si(amps, 'A')} [{INRUSH}], its limit is {si(limit, 'A')} {src}"
                )
                if amps > limit:
                    self.out.fails.append(f"{line}. Slow the switch (its CT capacitor, its gate) or fit less")
                elif unread:
                    self.out.unjudged.append(
                        f"{CHECK}: switch: not judged: {s.ref}: {', '.join(unread)} has no "
                        "capacitance in its Value"
                    )
                else:
                    self.out.held.append(line)

    def slew(self, ref: str, fact: dict) -> float:
        ct = fact.get("ct")
        for n, name in self.b.pins[ref]:
            if ct and plain(n.name) == ct["pin"]:
                on = [
                    ratings.part_value(self.net.parts[m.ref].value) or 0.0
                    for m in self.net.nets[name]
                    if self.b.kind[m.ref] == "capacitor"
                ]
                if sum(on) >= ct["farads_min"]:
                    return ct["slew_farads"] / sum(on)
        return fact["slew_volts_per_second"]

    # ------------------------------------------------------------ order

    def rails(self, ref: str) -> dict[str, str]:
        """The supplies a part takes from others: plain pin name -> net. Its own outputs, and what stands
        behind its own coil, are its own business."""
        b = self.b
        own = b.outputs.get(ref, set()) | b._behind_coil(ref)
        return {pin: b.at(name) for pin, name in b.supplies[ref].items() if b.at(name) not in own}

    def order(self) -> None:
        b, unread = self.b, {}
        for ref in sorted(self.net.parts, key=_natural):
            rails, entry = self.rails(ref), self.of[ref] or {}
            told = {k: entry[k] for k in ("any_order", "first_then") if k in entry}
            said = self.take("parts", ref)
            if said is not None and "makes" in said:
                said = None
            if told and said is not None:
                self.out.fails.append(
                    f"{CHECK}: order: {FILE} states {ref}, which Via knows {cite(self.rules, entry)}. "
                    "Take the entry out"
                )
            if len(set(rails.values())) < 2:
                if said is not None and not told:
                    self.out.fails.append(
                        f"{CHECK}: order: {FILE} states an order for {ref}, which stands on 1 supply. "
                        "Take the entry out"
                    )
                continue
            part = self.net.parts[ref]
            on = ", ".join(f"{b.called[ref, pin]} on {b.show(at)}" for pin, at in sorted(rails.items()))
            if not told and said is None:
                unread.setdefault((part.symbol, on), []).append(ref)
                continue
            src = cite(self.rules, entry) if told else f"[{FILE}: {said['source']}]"
            told = told or said
            if "any_order" in told:
                self.out.held.append(
                    f"{CHECK}: order: {ref} ({part.value}) takes its supplies in any order {src}"
                )
                continue
            for first, then in told["first_then"]:
                missing = [p for p in (first, then) if plain(p) not in rails]
                if missing:
                    pins = ", ".join(sorted(rails))
                    self.out.fails.append(
                        f"{CHECK}: order: {ref} ({part.value}) has no supply pin {', '.join(missing)}: its "
                        f"symbol names {pins}. Correct the name {src}"
                    )
                    continue
                self.pair(ref, plain(first), plain(then), rails, entry, src)
        for (_, on), refs in unread.items():
            value = self.net.parts[refs[0]].value
            self.out.unjudged.append(
                f"{CHECK}: order: not judged: {_span(refs)} ({value}) stands on {on}, and nothing says "
                f'which comes first. Read its datasheet\'s power-up section and state it under "parts" in '
                f'{FILE}: "first_then": [["PIN", "PIN"]] or "any_order": true'
            )

    def pair(self, ref: str, first: str, then: str, rails: dict, entry: dict, src: str) -> None:  # noqa: PLR0913
        b, a, z = self.b, rails[first], rails[then]
        part = self.net.parts[ref]
        if entry.get("unless_pulled_to_first") and not self.pulled(ref, entry["unless_pulled_to_first"], a):
            self.out.held.append(f"{CHECK}: order: {ref}: no pin is pulled to a supply but {first}'s {src}")
            return
        said = (
            f"{CHECK}: order: {ref} ({part.value}) needs {first} ({b.show(a)}) up before {then} ({b.show(z)})"
        )
        if a == z or a in b.follows(z):
            self.out.held.append(f"{said}, and it is {src}")
            return
        if z in b.follows(a):
            self.out.fails.append(
                f"{said}, and {b.show(a)} comes up after {b.show(z)}: {self.why(a, z)} {src}. Feed or enable "
                f"{b.show(z)}'s source from {b.show(a)}, not the other way round"
            )
            return
        gates = b.switched(z)
        if gates or not b.fed.get(z):
            by = (
                f"{min(gates)} waits for {gates[min(gates)]}"
                if gates
                else f"{b.show(z)} comes from off the board"
            )
            self.out.unjudged.append(
                f"{CHECK}: order: not judged: {said[13:]}, and {by}, which the schematic does not time. "
                f"Enable its source from {b.show(a)} or its power-good pin {src}"
            )
            return
        ref_z = b.fed[z][0].ref
        self.out.fails.append(
            f"{said}, and nothing makes {b.show(z)} wait: {ref_z} feeds it with no enable from {b.show(a)}"
            f"{self.dead_good(ref_z)} {src}. Tie {ref_z}'s enable to {b.show(a)} "
            "or to the power-good of its source"
        )

    def dead_good(self, ref: str) -> str:
        """A power-good that reaches the enable with no pull-up is the wiring, and does nothing."""
        for n, name in self.b.pins[ref]:
            if ENABLE_RE.fullmatch(plain(n.name)):
                for m in self.net.nets[name]:
                    if GOOD_RE.fullmatch(plain(m.name)) and m.kind == "open_collector":
                        return f" ({m.ref}'s open-drain {m.name} on {name} has no pull-up)"
        return ""

    def why(self, late: str, early: str) -> str:
        s = next(iter(self.b.fed[late]))
        how = "is fed from" if early in s.ins else "waits for"
        return f"{s.ref} makes it and {how} {self.b.show(early if early in {*s.ins, *s.waits} else s.ins[0])}"

    def pulled(self, ref: str, names: list[str], first: str) -> bool:
        """Whether a pin of these is pulled, through resistors and LEDs, to a supply that is not `first`."""
        b, asked = self.b, {plain(n) for n in names}
        supplies = set(b.fed) | set(b.doors)
        todo = [name for n, name in b.pins[ref] if plain(n.name) in asked]
        seen = set()
        while todo:
            name = todo.pop()
            if name in seen or b.at(name) in b.ground:
                continue
            seen.add(name)
            if b.at(name) in supplies:
                if b.at(name) != first:
                    return True
                continue
            for n in self.net.nets[name]:
                if b.kind[n.ref] in ("resistor", "led", "diode"):
                    todo += self.net.parts[n.ref].pins.values()
        return False

    # ------------------------------------------------------------ a pin held up with its part off

    def backfeed(self) -> None:
        b, found = self.b, {}
        supplies = set(b.fed) | set(b.doors)
        for name, nodes in self.net.nets.items():
            if b.at(name) in b.ground or b.at(name) in supplies:
                continue
            for pin in nodes:
                if b.kind[pin.ref] != "ic" or pin.kind not in TAKES:
                    continue
                own = set(self.rails(pin.ref).values())
                if not own:
                    continue
                for who, rails in self.holds(name, nodes, pin):
                    if rails & own:
                        continue  # both stand on 1 supply: no file says which of a part's a pin is of
                    whys = [b.alone(a, z) for a in sorted(rails) for z in sorted(own)]
                    if not any(whys):
                        continue
                    if self.take("signals", name) is not None:
                        self.out.held.append(
                            f"{CHECK}: backfeed: {name}: {self.stated['signals'][name]['why']}"
                        )
                        continue
                    a, z = min(rails), min(own)
                    kind, doc = self.limit(pin) if all(whys) else ("unknown", "")
                    key = (pin.ref, a, z, next(w for w in whys if w), kind, doc)
                    pins, whos = found.setdefault(key, ([], []))
                    pins += (
                        [said]
                        if (said := f"{pin.pin} ({pin.name or 'no name'}) on {name}") not in pins
                        else []
                    )
                    whos += [who] if who not in whos else []
        for (ref, a, z, why, kind, doc), (pins, whos) in found.items():
            who = ", ".join(whos[:4]) + (f" and {len(whos) - 4} more" if len(whos) > 4 else "")
            what = (
                f"{ref} ({self.net.parts[ref].value}) pin {', '.join(pins[:4])}"
                + (f" and {len(pins) - 4} more" if len(pins) > 4 else "")
                + f": {who} on {b.show(a)} can hold it up while {b.show(z)} is down ({why})"
            )
            if kind == "tolerant":
                self.out.held.append(f"{CHECK}: backfeed: {what}; the pin takes it {doc}")
            elif kind == "follows":
                self.out.fails.append(
                    f"{CHECK}: backfeed: {what}; its limit follows its supply, so the pin powers the part "
                    f"{doc}. Put {who} on {b.show(z)}, or a buffer with a partial power-down rating between"
                )
            else:
                self.out.unjudged.append(
                    f"{CHECK}: backfeed: not judged: {what}, and nothing says the pin takes that. Write the "
                    f"part's facts with the pin's `abs` (the ratings skill), or say under \"signals\" "
                    f"in {FILE} what keeps the pin down"
                )

    def holds(self, name: str, nodes: list, pin):
        """What can hold a net up against `pin`: (its name, its supplies). A part that makes the pin's own
        supply is left out, and so is a bidirectional pin against another: neither says which drives."""
        b, own = self.b, set(self.rails(pin.ref).values())
        for n in nodes:
            kind = b.kind[n.ref]
            if kind == "ic" and n.ref != pin.ref:
                drives = n.kind in DRIVES or (n.kind == "bidirectional" and pin.kind == "input")
                if drives and not b.outputs.get(n.ref, set()) & own:
                    rails = set(self.rails(n.ref).values())
                    if rails:
                        yield f"{n.ref} pin {n.pin}", rails
            elif kind == "resistor" and len(self.net.parts[n.ref].pins) == 2:
                far = b.at(next((v for v in self.net.parts[n.ref].pins.values() if v != name), name))
                if far in b.fed or far in b.doors:
                    yield n.ref, {far}

    def limit(self, pin) -> tuple[str, str]:
        """Whether a pin's greatest voltage is a number of its own or follows its part's supply, from the
        part's facts."""
        facts = self.facts[pin.ref]
        if facts is None or facts.kind != "ic":
            return "unknown", ""
        for p in facts.data["pins"]:
            if pin.pin in p["numbers"] and "abs" in p:
                high = p["abs"][1]
                highs = high if isinstance(high, list) else [high]
                doc = f"[{facts.data['source']['document']}, {ratings._p(p['page'])}]"
                return ("follows" if any(isinstance(h, dict) for h in highs) else "tolerant"), doc
        return "unknown", ""

    def unused(self) -> None:
        """An entry of power.json that nothing took names what is not on the board, or no such thing."""
        for table, entries in self.stated.items():
            for name in entries:
                if (table, name) not in self.used:
                    self.out.fails.append(
                        f"{CHECK}: stated: {FILE}: {table}: {name}: the board has nothing by that name "
                        "that asks for it. Correct the name or take the entry out"
                    )


def _described(part) -> str:
    return " ".join([part.value, part.symbol, *part.fields.values()]).lower()


def _natural(ref: str) -> tuple:
    return re.sub(r"\d", "", ref), int(re.sub(r"\D", "", ref) or 0)


def _span(refs: list[str]) -> str:
    return ", ".join(refs) if len(refs) < 4 else f"{refs[0]} to {refs[-1]} ({len(refs)} parts)"


def _kept(curve, volts: float) -> float:
    """The mean share of its value a capacitor keeps from 0 V to `volts`: its charge over C x V."""
    if not curve or volts <= 0:
        return 1.0
    at = [v for v, _ in curve if v < volts]
    points = [(0.0, ratings.kept_at(curve, 0.0) or 1.0)]
    points += [(v, k) for v, k in curve if 0 < v < volts and v in at]
    last = ratings.kept_at(curve, volts)
    if last is None:
        return 1.0
    points.append((volts, last))
    area = sum((v2 - v1) * (k1 + k2) / 2 for (v1, k1), (v2, k2) in zip(points, points[1:], strict=False))
    return area / volts


# ---------------------------------------------------------------- the gate

# The text a schematic must hold before its netlist is worth exporting: a part that takes power, a port
# or a child sheet. A schematic of resistors and capacitors alone costs the gate no kicad-cli run.
WORTH_RE = re.compile(r"\bpower_in\b|\bpower_out\b|USB|VBUS|\(sheet\b|\"[UQ]\d")


def gate(project, out: Path, strict: bool, cli) -> dict:
    """The ERC gate's part: red on a failure, and with --strict on what was not judged."""

    def answer(fails: list[str], unjudged: list[str], held: list[str], summary: str) -> dict:
        return {
            "red": bool(fails) or (strict and bool(unjudged)),
            "summary": summary,
            "failures": fails + (unjudged if strict else []),
            "warnings": [] if strict else unjudged,
            "held": held,
        }

    stated = project.dir / powerfile.FILE
    text = project.sch.read_text(encoding="utf-8")
    if not stated.is_file() and not WORTH_RE.search(text):
        return answer([], [], [], "")
    try:
        said = read_stated(stated)
        folder = out / "power"  # the 1 netlist of the ERC gate's checks (powerfile.netlist)
        xml, stderr = powerfile.netlist(project, folder, cli)
        if xml is None:
            return answer(
                [f"{CHECK}: not run: kicad-cli wrote no netlist: {stderr.strip()}"],
                [],
                [],
                f"{CHECK}: not run",
            )
        net = ratings.read_netlist(xml)
        judge = Judge(net, read_rules(), said, *_facts(project, net, cli), battery.library_words(xml))
        judge.leaves = frozenset(powerentry.leaves(project, net, xml, cli))
        report = judge.run()
    except ValueError as exc:
        return answer([f"{CHECK}: not run: {exc}"], [], [], f"{CHECK}: not run")
    if not (report.fails or report.unjudged):  # a board that holds adds nothing to the gate's line
        return answer([], [], report.held, "")
    summary = f"{CHECK}: {len(report.fails)} fail, {len(report.unjudged)} not judged"
    return answer(report.fails, report.unjudged, report.held, summary)


def _facts(project, net, cli) -> tuple[dict, list]:
    """The project's part numbers and facts, as `ratings` reads them. A file `ratings` refuses is its line
    to print: here the parts it speaks of are then not known."""
    try:
        parts = project.dir / "parts.csv"
        mpns = ratings.part_numbers(net, ratings.parts_rows([parts], cli)) if parts.is_file() else {}
        library = ratings.find_facts(project.dir)
        facts = ratings.read_facts(library) if library else []
        for part in net.parts.values():
            ratings.facts_of(facts, part, mpns.get(part.ref, ""))
        return mpns, facts
    except (ValueError, OSError):
        return {}, []
