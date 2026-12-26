#!/usr/bin/env python3
"""powerup — the level each reset, boot-mode, strapping and enable pin takes while a board powers up.

KiCad's ERC asks whether a pin is connected. It does not know that an ESP32 with GPIO12 pulled up feeds
its 3.3 V flash 1.8 V, that a regulator whose EN hangs on a microcontroller's pin has no state until the
program runs, or that a reset with no resistor resets on noise. The ERC gate (tools/workcenter) asks this
module too. It reads the schematic's netlist, works out what holds each such pin before any program runs,
and compares it with the part's document (rules/power-up.json, each pin with its page):

    strap    the level sampled at reset. It must stand at the level that starts the program.
    reset    the part runs at 1 level. The pin may not be left open where the document forbids it, nor be
             held in reset with nothing on the net that can release it.
    enable   the same: never open where the document forbids it, never held off with nothing to turn it on,
             never fed from the part's own output.

What holds a net: a rail, a resistor or a resistor array to a rail, an LED, a diode or a transistor's base
in the way it conducts, a pin of type output, and the pull inside the part when its document states one.
What does not: a capacitor, a push button, an open jumper, an input, an open drain, a bidirectional pin
whose part's document states no pull in reset (nothing says it drives the line then), a connector (it may
be unplugged), a part marked DNP and a resistor left out of the BOM.

A part the pack does not know is judged by its pins' names (EN, SHDN, nRESET, BOOT0, ...). Such a pin with
nothing to hold it is `not judged`: the part may hold it inside, and only its document says so. The line
fails with --strict. `pins.json` beside the schematic then states it once, under "power-up-state"
(tools/pinsfile.py):

    {"power-up-state": {"pins": {
        "U3.EN":    {"open": "high", "document": "MP2307 datasheet, Rev. 1.9", "where": "page 3"},
        "U1.GPIO0": {"level": "low", "why": "this fixture board always starts the download mode"},
        "U5.2":     {"driven": "J2.4", "level": "high", "why": "the main board holds it: its R7"}}}}

A key is the reference and the pin's number or name. `open` is the level the part takes with nothing on the
pin. `level` is the level this project wants; the net is still measured against it. `driven` names a pin on
the same net that holds it from off the board, or an output whose level at power-up is known. An entry that
names no such pin, or that the pack contradicts, fails. A pull inside a part that the same file states
with its page under "floating-inputs" (`held`: up or down) is read here as the pin's `open` level.
Standard library only.
"""

from __future__ import annotations

import csv
import json
import re
import xml.etree.ElementTree as ET
from collections.abc import Iterable
from dataclasses import dataclass, field
from pathlib import Path

import pinsfile
from ratings import Netlist, Node, Part, part_value, resistor_spans
from simneeds import GROUND_RE, is_rail, schematic_texts

ROOT = Path(__file__).resolve().parent.parent
PACK = ROOT / "rules" / "power-up.json"
ID = "power-up-state"
PROJECT_FILE = pinsfile.label(ID)  # the place of what the project states, as a line names it
HIGH, LOW, EITHER = "high", "low", "either"
FORBIDDEN, UNSAID = "forbidden", "unsaid"
WORD = {HIGH: "high", LOW: "low"}

# Parts that are no IC: their pins are no reset, strap or enable of their own.
PLAIN_LIB_RE = re.compile(
    r"(?:Connector\w*|Device|Mechanical|Jumper|TestPoint|Switch|Transistor_(?:BJT|FET|IGBT)|Diode|LED|Diode_Bridge|power)$"
)
PLAIN_REF_RE = re.compile(r"(?:J|P|CN|SW|S|TP|H|R|RN|C|L|D|F|FB|Y|X|BT|K|JP|FID|MH)\d")
# A finished board drawn as a part (a devkit, a Pico) holds its own chip's pins.
BOARD_LIB = "MCU_Module"
RESISTOR_RE = re.compile(r"R(?:_(?!Pot|Photo|Variable|Pack|Network|Array)\w+)?$")
ARRAY_PIN_RE = re.compile(r"R(\d+)\.([12])$")
JOIN_RE = re.compile(r"(?:L|FerriteBead|Fuse|Polyfuse|NetTie)(?:_\w+)?$|\w*Bridged$")
BRIDGED_RE = re.compile(r"Bridged(\d{2,3})$")  # KiCad's 3-pad jumpers: Bridged12, Bridged123
# A signal named after the supply it switches or senses (VBUS_EN, VIN_DET) is no supply.
SIGNAL_RE = re.compile(
    r"(?:^|_)(?:EN|ENABLE|ON|OFF|SEL|DET|SENSE|SNS|CTL|CTRL|OK|PG|GOOD|FB|FAULT|FLT|ADJ|DIV|MON)(?:_|\d|$)",
    re.I,
)
CAPACITOR_RE = re.compile(r"C(?:_\w+)?$")
CONTACT_RE = re.compile(r"SW_\w*[SD]PDT\w*$")  # KiCad numbers the moving contacts 2 and 5
VOLTS_RE = re.compile(r"\+?(\d+)V(\d*)(?:_\w+)?$|\+?(\d+\.\d+)V(?:_\w+)?$", re.IGNORECASE)

# The names a part's maker gives these pins, for a part the pack does not know. A word is 1 piece of the
# name between slashes.
ENABLE = (
    r"(?:EN|ENA|ENB|EN\d|EN_\w|ENABLE|CHIP_?EN|CHIP_PU|SHDN|SHUTDOWN|SD|STBY|STANDBY|SLEEP|SLP|PWDN"
    r"|PWR_?EN|ON|ON_OFF)"
)
RESET = r"(?:RESET|RST|MCLR|EXT_RSTB?|SYS_RST|CHIP_RST|POR|RUN)"
STRAP = r"(?:BOOT[0-3]|BOOTSEL\d?|BOOT_SEL\d?|BOOT_?MODE\d?|BMODE\d?|USB_BOOT|STRAP\d?|FORCE_RECOVERY)"
GENERIC = {
    "enable": re.compile(rf"N?{ENABLE}(?:_?N|B)?$"),
    "reset": re.compile(rf"N?{RESET}(?:_?N|B)?$"),
    "strap": re.compile(rf"(?:P[A-K]\d+-)?N?{STRAP}(?:_?N|B)?$"),
}
OFF_WHEN_HIGH = re.compile(r"(?:SHDN|SHUTDOWN|SD|STBY|STANDBY|SLEEP|SLP|PWDN|RESET|RST|MCLR|POR)")
SETS = frozenset({"output"})  # KiCad's pin types that hold a level at power-up
MAY_DRIVE = frozenset({"output", "bidirectional", "tri_state", "passive", "unspecified", "open_emitter"})
QUIET = frozenset(
    {"output", "power_out", "power_in", "open_collector", "open_emitter", "no_connect", "tri_state"}
)
KEYS = {"open", "level", "driven", "document", "where", "why"}


class Refusal(ValueError):
    """This check's part of pins.json, or an entry of it, that says nothing the check can hold: 1 line
    with the place."""


@dataclass
class Finding:
    who: str  # reference
    pin: str  # `pin 3 (EN)`
    net: str
    rest: str  # what is wrong, the limit and the step
    status: str  # fail, warning or not judged

    def __str__(self) -> str:
        return self.line([self.who], [self.net])

    def line(self, refs: list[str], nets: list[str]) -> str:
        on = (
            "" if all(n.startswith("unconnected-") for n in nets) else f" on {', '.join(dict.fromkeys(nets))}"
        )
        mark = "not judged: " if self.status == "not judged" else ""
        return f"{ID}: {mark}{', '.join(refs)} {self.pin}{on}: {self.rest}"


@dataclass
class Level:
    """What holds a net while the board powers up, as shares of the part's supply, or in volts."""

    state: str  # high, low, open, between, driven, unread
    span: tuple[float, float] | None = None
    volts: bool = False
    up: list[str] = field(default_factory=list)  # what pulls it up, by reference
    down: list[str] = field(default_factory=list)
    lamps: list[str] = field(default_factory=list)  # diodes and bases that conduct
    outputs: list[Node] = field(default_factory=list)
    unread: list[str] = field(default_factory=list)  # resistors whose value is no number


def plain(name: str) -> str:
    """A pin's name with no overbar and no mark: `~{RESET}/PC6` is RESET/PC6, `SYS_RST#` is SYS_RST."""
    return re.sub(r"~\{([^}]*)\}", r"\1", name).replace("#", "").replace("*", "").strip().upper()


def words_of(name: str) -> list[str]:
    """The names a pin has: EN/UVLO is EN and UVLO, and ST's PH3-BOOT0 is BOOT0."""
    return [re.sub(r"^P[A-K]\d+[-_]", "", w.strip()) for w in plain(name).split("/") if w.strip()]


def active_low(name: str) -> bool:
    """Whether a pin's name says low is its working level: an overbar, a `#`, `_N`, or a small n in front."""
    first = name.split("/")[0]
    return bool("~{" in name or "#" in name or re.search(r"_[nN]$", first) or re.match(r"n[A-Z]", first))


def read_pack(path: Path = PACK) -> dict:
    return json.loads(path.read_text(encoding="utf-8"))


# ---------------------------------------------------------------- the board's nets as they power up


class Board:
    """The netlist with the parts that are wires merged, the rails named and the conducting parts listed."""

    def __init__(
        self,
        net: Netlist,
        volts: dict[str, tuple[float, float]] | None = None,
        absent: dict[str, list[str]] | None = None,
    ):
        self.net = net
        self.absent = absent or {}  # net -> the parts marked DNP on it
        self.kind = {(n.ref, n.pin): n for nodes in net.nets.values() for n in nodes}
        self.stated = volts or {}
        self._leader = {name: name for name in net.nets}
        self.resistors: list[tuple[str, str, str, float | None]] = []  # ref, net, net, ohms
        self.diodes: list[tuple[str, str, str]] = []  # ref, the net it leaves, the net it enters
        self.caps: list[tuple[str, str, str, float | None]] = []
        self.left_out: dict[str, list[str]] = {}  # net -> resistors and capacitors not in the BOM
        for part in net.parts.values():
            self._read(part)
        self.group: dict[str, list[str]] = {}
        for name in net.nets:
            self.group.setdefault(self.root(name), []).append(name)
        self.rails = {root: k for root, names in self.group.items() if (k := self._rail(names))}

    def root(self, name: str) -> str:
        while self._leader[name] != name:
            name = self._leader[name]
        return name

    def nodes(self, root: str) -> list[Node]:
        return [n for name in self.group[root] for n in self.net.nets[name]]

    def called(self, root: str) -> str:
        """The name of a net and the nets a wire joins to it: a supply's before a signal's."""
        return min(self.group[root], key=lambda n: (not is_rail(n, []), len(n), n))

    def _join(self, a: str, b: str) -> None:
        self._leader[self.root(a)] = self.root(b)

    def _read(self, part: Part) -> None:
        name = part.symbol.rsplit(":", 1)[-1]
        letters = re.match(r"[A-Z]+", part.ref.upper())
        prefix = letters[0] if letters else ""
        nets = list(part.pins.values())
        two = len(nets) == 2
        resistor = two and bool(RESISTOR_RE.match(name) or prefix == "R")
        capacitor = two and not resistor and bool(CAPACITOR_RE.match(name) or prefix == "C")
        bridged = BRIDGED_RE.search(name)
        if (resistor or capacitor) and not part.in_bom:  # nobody buys it, so nobody solders it
            for n in nets:
                self.left_out.setdefault(n, []).append(part.ref)
        elif bridged:
            pads = [part.pins[p] for p in bridged[1] if p in part.pins]
            for other in pads[1:]:
                self._join(pads[0], other)
        elif resistor:
            ohms = part_value(part.value)
            if ohms == 0:
                self._join(*nets)
            else:
                self.resistors.append((part.ref, nets[0], nets[1], ohms))
        elif capacitor:
            self.caps.append((part.ref, nets[0], nets[1], part_value(part.value)))
        elif two and (JOIN_RE.match(name) or prefix in ("L", "FB", "F")):
            self._join(*nets)
        elif prefix == "RN" or name.startswith(("R_Pack", "R_Network", "R_Array")):
            self._array(part)
        else:
            self._junctions(part, prefix)

    def _array(self, part: Part) -> None:
        """KiCad's arrays: R_Pack04's pins are R1.1 and R1.2; R_Network08 has a common pin and R1 to R8."""
        ohms = part_value(part.value)
        named = {self.kind[(part.ref, pin)].name: net for pin, net in part.pins.items()}
        common = next((n for w, n in named.items() if w.lower() in ("common", "com")), None)
        for word, net in named.items():
            found = ARRAY_PIN_RE.match(word)
            if found and found[2] == "1" and f"R{found[1]}.2" in named:
                self.resistors.append((part.ref, net, named[f"R{found[1]}.2"], ohms))
            elif common and re.match(r"R\d+$", word):
                self.resistors.append((part.ref, net, common, ohms))

    def _junctions(self, part: Part, prefix: str) -> None:
        """The diodes of a part: an LED, a diode, and the base of a bipolar transistor to its emitter."""
        lib = part.symbol.split(":", 1)[0]
        named = [(plain(self.kind[(part.ref, pin)].name), net) for pin, net in part.pins.items()]
        of = dict(named)
        if {"B", "E", "C"} <= set(of):
            low, high = self._is_ground(of["E"]), not self._is_ground(of["E"])
            self.diodes += [(part.ref, of["B"], of["E"])] if low else []
            self.diodes += [(part.ref, of["E"], of["B"])] if high else []
        elif prefix in ("D", "LED") or lib in ("Diode", "LED"):
            anodes = [n for w, n in named if re.match(r"(?:A\d?|ANODE|[RGBW]?A)$", w)]
            cathodes = [n for w, n in named if re.match(r"(?:K\d?|CATHODE|[RGBW]K)$", w)]
            self.diodes += [(part.ref, a, k) for a in set(anodes) for k in set(cathodes)]

    def _is_ground(self, name: str) -> bool:
        power = [n.name for n in self.net.nets[name] if n.kind in ("power_in", "power_out")]
        return bool(GROUND_RE.fullmatch(name.rsplit("/", 1)[-1])) or (
            bool(power) and all(GROUND_RE.fullmatch(plain(p)) for p in power)
        )

    def _rail(self, names: list[str]) -> str | None:
        """high for a supply, low for ground, None for a signal. A net that only has a supply's name, with
        no power pin, no connector, no battery, no diode and no transistor on it, is no supply."""
        if any(self._is_ground(n) for n in names):
            return LOW
        for name in names:
            nodes = self.net.nets[name]
            if any(n.kind in ("power_in", "power_out") for n in nodes) and is_rail(name, nodes):
                return HIGH
            word = name.rsplit("/", 1)[-1]
            brought = any(
                re.match(r"(?:J|P|CN|BT|D|Q)\d", n.ref)
                or self.net.parts[n.ref].symbol.startswith("Connector")
                for n in nodes
            )
            if brought and is_rail(name, []) and not SIGNAL_RE.search(word):
                return HIGH
        return None

    def volts(self, root: str) -> tuple[float, float] | None:
        """A rail's voltage: what ratings.json states, else what its name says (+3V3, +5V, 1.8V)."""
        for name in self.group[root]:
            if name in self.stated:
                return self.stated[name]
        for name in self.group[root]:
            found = VOLTS_RE.match(name.rsplit("/", 1)[-1])
            if found:
                v = float(found[3] or f"{found[1]}.{found[2] or 0}")
                return (v, v)
        return None

    def supply(self, part: Part) -> str | None:
        """The rail a part runs from, when its supply pins stand on 1."""
        roots = {
            self.root(net)
            for pin, net in part.pins.items()
            if self.kind[(part.ref, pin)].kind == "power_in" and self.rails.get(self.root(net)) == HIGH
        }
        return roots.pop() if len(roots) == 1 else None

    def level(self, part: Part, pin: str, pull: tuple | None = None, extra: list[tuple] = ()) -> Level:
        """What holds the net of `part`'s `pin`. `pull`: (level, least ohms, greatest ohms) inside the part;
        `extra`: the same for the pins of other parts on the net, each with its reference."""
        start = self.root(part.pins[pin])
        outputs = [n for n in self.nodes(start) if n.kind in SETS and n.ref != part.ref]
        if start in self.rails:
            state = self.rails[start]
            named = [self.called(start)]
            up, down = (named, []) if state == HIGH else ([], named)
            span = self._scaled(part, {start: 1}, start).get(start) if state == HIGH else (0.0, 0.0)
            return Level(state, span[:2], span[2:] == (True,), up, down)
        reached, stack, wires, lamps = {start}, [start], [], []
        while stack:
            at = stack.pop()
            for ref, a, b, ohms in self.resistors:
                a, b = self.root(a), self.root(b)
                if at in (a, b) and a != b and (ref, a, b, ohms) not in wires:
                    wires.append((ref, a, b, ohms))
                    far = b if at == a else a
                    if far not in reached and far not in self.rails:
                        reached.add(far)
                        stack.append(far)
            for ref, a, k in self.diodes:
                a, k = self.root(a), self.root(k)
                if a == k or self.rails.get(a) == LOW or self.rails.get(k) == HIGH or (ref, a, k) in lamps:
                    continue
                if at in (a, k):
                    lamps.append((ref, a, k))
                    far = k if at == a else a
                    if far not in reached and far not in self.rails:
                        reached.add(far)
                        stack.append(far)
        out = Level("open", outputs=outputs, unread=[r for r, _, _, ohms in wires if ohms is None])
        ends = {n for _, a, b, _ in wires for n in (a, b)} | {n for _, a, k in lamps for n in (a, k)}
        rails = {n: 1 for n in ends if n in self.rails}
        held = self._scaled(part, rails, start)
        top = self._scaled(part, {s: 1 for s in [self.supply(part)] if s}, start)
        out.volts = any(len(v) == 3 for v in [*held.values(), *top.values()])
        full = next(iter(top.values()), None) or max((v for v in held.values() if v[0]), default=(1.0, 1.0))
        full = full[:2]

        def solve(shorted: bool) -> tuple[float, float] | None:
            """The pin's span; `shorted`: each diode that conducts taken as a wire, its greatest effect."""
            links = [(a, b, *((ohms, ohms) if ohms is not None else (1.0, 1e7))) for _, a, b, ohms in wires]
            if shorted:
                links += [(a, k, 0.001, 0.001) for _, a, k in lamps]
            at = {n: v[:2] for n, v in held.items()}
            for i, (level, least, greatest) in enumerate(
                [*([pull] if pull else []), *(e[1:] for e in extra)]
            ):
                links.append((start, f"inside {i}", least, greatest))
                at[f"inside {i}"] = full if level == HIGH else (0.0, 0.0)
            return resistor_spans(links, at).get(start) if links else None

        bare, lit = solve(False), solve(True)
        lit = lit if lamps else bare
        for ref, a, b, _ in wires:
            for end in (a, b):
                if self.rails.get(end) == HIGH:
                    out.up.append(ref)
                elif self.rails.get(end) == LOW:
                    out.down.append(ref)
        if lamps and lit is not None:
            out.lamps = list(dict.fromkeys(ref for ref, _, _ in lamps))
            falls = lit[0] < (bare[0] if bare else full[1] / 2)
            (out.down if falls else out.up).extend(out.lamps)
        for ref, level, *_ in extra:
            (out.up if level == HIGH else out.down).append(ref)
        out.up, out.down = list(dict.fromkeys(out.up)), list(dict.fromkeys(out.down))
        spans = [s for s in (bare, lit) if s is not None]
        if not out.up and not out.down:
            out.span = None
        elif spans:
            out.span = (min(s[0] for s in spans), max(s[1] for s in spans))
            out.state = "between"
        if out.state == "open" and outputs:
            out.state = "driven"
        elif outputs:
            out.state = "driven"
        return out

    def _scaled(self, part: Part, roots: dict[str, int], start: str) -> dict[str, tuple]:
        """Each rail's level: in volts with a third member when every one is known, else 1 for a supply."""
        supply = self.supply(part)
        highs = [r for r in {*roots, *([supply] if supply else [])} if self.rails.get(r) == HIGH]
        known = {r: self.volts(r) for r in highs}
        whole = bool(highs) and all(known.values())
        out: dict[str, tuple] = {}
        for r in roots:
            if self.rails[r] == LOW:
                out[r] = (0.0, 0.0)
            else:
                out[r] = (*known[r], True) if whole else (1.0, 1.0)
        return out


# ---------------------------------------------------------------- the pins to judge


@dataclass
class Pin:
    part: Part
    number: str
    name: str
    rule: dict
    document: str  # what the document says, its number and the place, or ""
    family: dict | None
    known: bool  # the pack knows it


def texts_of(part: Part, mpn: str) -> list[str]:
    """What names a part: its symbol, its value, its part number and its fields that hold a
    part number (MPN, Part Number, Manufacturer Part)."""
    said = [part.symbol.rsplit(":", 1)[-1], part.value, mpn]
    return [
        t.upper() for t in said + [v for k, v in part.fields.items() if re.search(r"MPN|Part", k, re.I)] if t
    ]


def is_plain(part: Part) -> bool:
    return bool(PLAIN_LIB_RE.match(part.symbol.split(":", 1)[0]))


def families(part: Part, mpn: str, pack: dict) -> list[dict]:
    if is_plain(part) or part.symbol.split(":", 1)[0] == BOARD_LIB:
        return []
    # KiCad draws a module on another's footprint (the S3-MINI-1 on the S2-MINI-1's), so the footprint
    # names a part only when nothing else does.
    for texts in (texts_of(part, mpn), [part.footprint.rsplit(":", 1)[-1]]):
        found = [f for f in pack["parts"].values() if speaks_of(f, texts)]
        if found:
            return found
    return []


def speaks_of(rule: dict, texts: list[str]) -> bool:
    """Whether a rule's `match` stands in a text and its `unless` in none."""

    def stands(key: str) -> bool:
        return any(re.search(rule[key], t, re.IGNORECASE) for t in texts)

    return ("match" not in rule or stands("match")) and not ("unless" in rule and stands("unless"))


def cite(pack: dict, rule: dict, family: dict) -> str:
    doc = pack["documents"][rule.get("document", family["document"])]
    name = doc.get("number") or doc["title"]
    return f"{name}{', ' + doc['revision'] if doc.get('revision') else ''}, {rule['where']}"


def pins_of(board: Board, mpns: dict[str, str], pack: dict) -> tuple[list[Pin], list[Finding]]:
    """The pins to judge: the pack's by the part, then every other part's by their names."""
    out: list[Pin] = []
    lost: list[Finding] = []
    for ref, part in sorted(board.net.parts.items()):
        taken: set[str] = set()
        texts = texts_of(part, mpns.get(ref, ""))
        named = {pin: board.kind[(ref, pin)].name for pin in part.pins}
        seen: list[str] = []
        for family in families(part, mpns.get(ref, ""), pack):
            for rule in family["pins"]:
                if set(rule["names"]) & set(seen):
                    continue
                if not speaks_of(rule, texts):
                    continue
                found = [
                    p
                    for p, n in named.items()
                    if {plain(n), *words_of(n)} & set(rule["names"]) and p not in taken
                ]
                seen += rule["names"]
                if not found and not rule.get("optional"):
                    lost.append(
                        Finding(
                            ref,
                            f"({part.value})",
                            "unconnected-",
                            f"its symbol {part.symbol} has no pin named {' or '.join(rule['names'][:3])}: "
                            f"{rule['says']} ({cite(pack, rule, family)}). Name the symbol's pin as the "
                            "datasheet does, or take the part's symbol from KiCad's library",
                            "not judged",
                        )
                    )
                for p in found:
                    taken.add(p)
                    text = f"{rule['says']} ({cite(pack, rule, family)})"
                    out.append(Pin(part, p, named[p], rule, text, family, True))
        if is_plain(part) or PLAIN_REF_RE.match(ref) or part.symbol.split(":", 1)[0] == BOARD_LIB:
            continue
        for p, name in named.items():
            role = role_of(name, board.kind[(ref, p)].kind) if p not in taken else None
            if role and not bootstrap(board, part, p):
                rule = {"names": [name], "role": role, "open": UNSAID, "want": EITHER}
                if role != "strap":
                    rule["active"] = by_name(name)
                out.append(Pin(part, p, name, rule, "", None, False))
    return out, lost


def bootstrap(board: Board, part: Part, pin: str) -> bool:
    """A converter's BOOT1 is its gate drive's supply, no strap: a capacitor ties it to another pin of the
    part, not to ground."""
    root = board.root(part.pins[pin])
    far = [
        b if board.root(a) == root else a
        for _, a, b, _ in board.caps
        if root in (board.root(a), board.root(b))
    ]
    mine = {board.root(n) for p, n in part.pins.items() if p != pin}
    return any(board.root(f) in mine and board.root(f) not in board.rails for f in far)


def role_of(name: str, kind: str) -> str | None:
    """The role a pin's name gives it. A pin of type input is read word by word. Any other type may be an
    output of the same name (a module's USB_EN), so its whole name must be the pin's."""
    if kind in QUIET:
        return None
    words = words_of(name) if kind == "input" else [plain(name)]
    if kind != "input" and plain(name) in ("ON", "SD", "RUN"):
        return None
    return next((r for w in words for r, rx in GENERIC.items() if rx.match(w)), None)


def by_name(name: str) -> str:
    """The level at which a part with this pin runs: SHDN is on when high if it has an overbar."""
    off = bool(OFF_WHEN_HIGH.search(plain(name).split("/")[0]))
    low = active_low(name)
    if off:  # ~SHDN and ~RESET run at high; SHDN and RESET with no mark are drawn both ways
        return HIGH if low else "?"
    return LOW if low else HIGH


# ---------------------------------------------------------------- the project's own file


def read_project(path: Path) -> dict[str, dict]:
    """This check's part of pins.json; `path` is the file or its folder."""
    try:
        data = pinsfile.section(path, ID)
    except ValueError as exc:
        raise Refusal(f"{ID}: {exc}") from None
    if data is None:
        return {}
    pins = data.get("pins")
    if not isinstance(pins, dict) or set(data) != {"pins"}:
        raise Refusal(f'{ID}: {PROJECT_FILE}: write {{"pins": {{"U1.EN": {{...}}}}}} and nothing else')
    for key, entry in pins.items():
        at = f"{ID}: {PROJECT_FILE}: {key}"
        if not isinstance(entry, dict) or not all(isinstance(v, str) and v.strip() for v in entry.values()):
            raise Refusal(f"{at}: every value is a text that says something")
        if set(entry) - KEYS:
            raise Refusal(f"{at}: no such key: {', '.join(sorted(set(entry) - KEYS))}")
        for word in ("open", "level"):
            if word in entry and entry[word] not in (HIGH, LOW):
                raise Refusal(f"{at}: {word} is high or low, not {entry[word]!r}")
        if "open" in entry and not {"document", "where"} <= set(entry):
            raise Refusal(f"{at}: open needs `document` and `where`: the datasheet and its page")
        if ("level" in entry or "driven" in entry) and "why" not in entry:
            raise Refusal(f"{at}: level and driven need `why`")
        if "driven" in entry and "level" not in entry:
            raise Refusal(f"{at}: driven needs `level`: the level that pin holds at power-up")
        if not {"open", "level"} & set(entry):
            raise Refusal(f"{at}: says neither open nor level")
    return pins


def entry_for(pin: Pin, project: dict[str, dict], used: set[str]) -> dict:
    keys = {
        f"{pin.part.ref}.{w}".upper() for w in (pin.number, pin.name, plain(pin.name), *words_of(pin.name))
    }
    found = [k for k in project if k.upper() in keys]
    used.update(found)
    if len(found) > 1:
        raise Refusal(f"{ID}: {PROJECT_FILE}: {' and '.join(found)} speak of 1 pin")
    return project[found[0]] if found else {}


def borrowed(path: Path) -> dict[str, dict]:
    """The pulls inside parts that the file states under "floating-inputs" (`held`: up or down, with the
    datasheet and its page), each as an `open` entry of this check: {"U3.4": {"open": "high", ...}}. A pin
    stated there is not asked for a second time here."""
    try:
        said = (pinsfile.section(path, "floating-inputs") or {}).get("pins") or {}
    except ValueError:
        return {}
    out = {}
    for key, entry in said.items():
        if isinstance(entry, dict) and entry.get("held") in ("up", "down"):
            level = HIGH if entry["held"] == "up" else LOW
            where = f'page {entry.get("page")}, as stated under "floating-inputs"'
            out[key] = {"open": level, "document": str(entry.get("source", "")), "where": where}
    return out


# ---------------------------------------------------------------- the judgement


def controls(board: Board, part: Part, root: str, level: str) -> list[str]:
    """What on a net can bring it to `level` after power-up, by reference: a pin that drives, a connector, a
    switch, a transistor. An open drain only pulls low. A pin on a rail stays there."""
    if root in board.rails:
        return []
    out = []
    for n in board.nodes(root):
        other = board.net.parts[n.ref]
        if (
            n.ref == part.ref
            or re.match(r"(?:R|RN|C|L|FB|F|TP|D|LED)\d", n.ref)
            or CAPACITOR_RE.match(other.symbol.rsplit(":", 1)[-1])
        ):
            continue
        if n.kind in MAY_DRIVE or (n.kind in ("open_collector",) and level == LOW):
            out.append(n.ref)
    return list(dict.fromkeys(out))


def around(board: Board, part: Part, root: str) -> str:
    """What stands on a net that nothing holds, for the line: a reader sees why each does not count."""
    said = []
    for n in board.nodes(root):
        if n.ref == part.ref:
            continue
        other = board.net.parts[n.ref]
        name = other.symbol.rsplit(":", 1)[-1]
        if n.kind == "bidirectional":
            said.append(
                f"{n.ref} pin {n.pin} ({n.name}) is bidirectional, and nothing here says it drives the line "
                "at power-up"
            )
        elif n.kind == "open_collector":
            said.append(f"{n.ref} pin {n.pin} ({n.name}) only pulls low")
        elif other.symbol.startswith("Connector") or re.match(r"(?:J|P|CN)\d", n.ref):
            said.append(f"{n.ref} may be unplugged")
        elif CAPACITOR_RE.match(name):
            said.append(f"{n.ref} is a capacitor")
        elif name.startswith("SW") or n.ref.startswith("SW"):
            said.append(f"{n.ref} is an open contact")
        elif re.match(r"Q\d", n.ref):
            said.append(f"{n.ref} is off")
    for name in board.group[root]:
        said += [f"{r} is left out of the BOM, so nobody fits it" for r in board.left_out.get(name, [])]
        said += [f"{r} is marked DNP" for r in board.absent.get(name, [])]
    return f" ({'; '.join(dict.fromkeys(said))})" if said else ""


def own_output(board: Board, part: Part, up: Iterable[str], root: str) -> str | None:
    """The part's own output that alone holds its enable up: the net's name, or None."""
    rails = [root] if board.rails.get(root) == HIGH else []
    for ref, a, b, _ in board.resistors:
        a, b = board.root(a), board.root(b)
        if ref in up and root in (a, b):
            rails += [r for r in (a, b) if board.rails.get(r) == HIGH]
    if not rails:
        return None
    for rail in rails:
        sources = [
            n
            for n in board.nodes(rail)
            if n.kind in ("power_out", "output") or re.match(r"(?:BT|D|Q)\d", n.ref)
        ]
        if not sources or any(n.ref != part.ref for n in sources):
            return None
    return board.called(rails[0])


def throws(board: Board, root: str) -> list[str]:
    """The changeover switches that hold a net: in each position its contact stands on a rail."""
    out = []
    for n in board.nodes(root):
        part = board.net.parts[n.ref]
        if CONTACT_RE.match(part.symbol.rsplit(":", 1)[-1]) and n.pin in ("2", "5"):
            sides = {"2": ("1", "3"), "5": ("4", "6")}[n.pin]
            others = {board.root(part.pins[p]) for p in sides if p in part.pins}
            if len(others) > 1 and all(o in board.rails for o in others):
                out.append(n.ref)
    return out


def compared(rule: dict, level: Level, full: float | None) -> str:
    """high, low or between, by the part's thresholds; `unread` when a resistor's value is no number."""
    least, greatest = level.span
    high = low = None
    if "high" in rule and full:
        high, low = rule["high"] * full, rule["low"] * full
    elif "high_v" in rule and level.volts:
        high, low = rule["high_v"], rule.get("low_v")
    if high is None:  # no threshold to hold it to: 1 side alone is a level, 2 sides are none
        return HIGH if not level.down else LOW if not level.up else "between"
    if least >= high:
        return HIGH
    if low is not None and greatest <= low or (low is None and greatest < high):
        return LOW
    return "unread" if level.unread else "between"


def shown(level: Level) -> str:
    if level.span is None:
        return ""
    a, b = (f"{v:.2f}" for v in level.span)
    unit = " V" if level.volts else " of its supply"
    return f"{a}{unit}" if a == b else f"{a} to {b}{unit}"


def judge_pin(board: Board, pin: Pin, entry: dict, pack: dict, mpns: dict[str, str]) -> list[Finding]:
    rule, part = pin.rule, pin.part
    root = board.root(part.pins[pin.number])
    net = part.pins[pin.number]
    where = f"pin {pin.number} ({pin.name})"
    doc = f": {pin.document}" if pin.document else ""
    fix = f"{PROJECT_FILE}: {part.ref}.{pin.number}"

    def say(status: str, rest: str) -> list[Finding]:
        return [Finding(part.ref, where, net, rest, status)]

    role = rule["role"]
    open_level = rule["open"]
    if "open" in entry:
        if open_level != UNSAID and open_level != entry["open"]:
            return say("fail", f"{fix} says open is {entry['open']}, and its document says otherwise{doc}")
        open_level = entry["open"]
        doc = doc or f": {entry['document']}, {entry['where']}"
    active = rule.get("active", rule.get("want"))
    if active == "name":
        active = LOW if active_low(pin.name) else HIGH
    want = rule.get("want", EITHER) if role == "strap" else EITHER
    want = entry.get("level", want)

    pull = None
    if open_level in (HIGH, LOW) and "pull_ohms" in rule:
        pull = (open_level, *rule["pull_ohms"])
    extra = []
    for n in board.nodes(root):
        if n.ref != part.ref and re.match(r"GPIO\d+", plain(n.name)):
            for family in families(board.net.parts[n.ref], mpns.get(n.ref, ""), pack):
                if "gpio_open" in family:
                    ohms = family["gpio_open"].get("ohms", [1e4, 1e6])
                    extra.append((n.ref, family["gpio_open"]["level"], *ohms))
    level = board.level(part, pin.number, pull, extra)
    supply = board.supply(part)
    volts = board.volts(supply) if supply else None
    full = (volts[1] if volts else None) if level.volts else 1.0

    state = level.state
    if "driven" in entry:
        ref, _, word = entry["driven"].partition(".")
        there = [n for n in board.nodes(root) if n.ref == ref and word in (n.pin, n.name, plain(n.name))]
        if not there or ref == part.ref:
            return say(
                "fail",
                f"{fix} says {entry['driven']} drives it, and no such pin of another part is on the net",
            )
        if state in ("open", "driven"):
            state = entry["level"]
    if state in ("between",):
        state = compared(rule, level, full)
        if state == "between" and level.down and level.up and not pin.known:
            state = "divider"
    elif state in (HIGH, LOW) and level.span and "driven" not in entry and state == HIGH:
        state = compared(rule, level, full) if ("high" in rule and full) or "high_v" in rule else HIGH
    if state == "open" and throws(board, root):
        return []  # a changeover switch holds it in every position
    held = state != "open"
    if not held:
        if open_level == FORBIDDEN:
            to = (
                "ground"
                if want == LOW or (want == EITHER and active == LOW and role == "enable")
                else "its supply"
            )
            return say(
                "fail",
                f"nothing holds it while the board powers up{around(board, part, root)}{doc}. Tie it, or put "
                f"a resistor from it, to {to}"
                + (" (on) or to ground (off)" if role == "enable" and to != "ground" else ""),
            )
        if open_level == UNSAID and not doc:
            lacks = "this part is not in rules/power-up.json"
            if families(part, mpns.get(part.ref, ""), pack):
                lacks = "rules/power-up.json has the part and no word of this pin"
            return say(
                "not judged",
                f"nothing on the board holds it while it powers up{around(board, part, root)}, and {lacks}. "
                f"State in {fix} what its datasheet says it does open, with its page, or, where it asks for "
                "a level, hold it with a resistor to a rail",
            )
        if open_level == UNSAID:
            return say(
                "not judged",
                f"nothing on the board holds it while it powers up{around(board, part, root)}"
                f"{doc}. Hold it with a resistor to a rail, or state in {fix} what the datasheet says it "
                "does open, with its page",
            )
        state = open_level
    by = {HIGH: level.up, LOW: level.down}.get(state, [])
    held_by = (
        f"{', '.join(by)} hold{'s' if len(by) == 1 else ''} it {state}"
        if held and by
        else f"open, it is {state}"
    )

    if want == EITHER and (state == "driven" or role == "strap"):
        return []  # it may be at any level, and something holds it
    if state == "driven":
        out = ", ".join(f"{n.ref} pin {n.pin} ({n.name})" for n in level.outputs)
        return say(
            "not judged",
            f"{out} drives it, and the level it gives at power-up is not known{doc}. Take a pin that lets go "
            f"at power-up, or state `driven`, `level` and `why` in {fix}",
        )
    if state == "unread":
        return say(
            "not judged",
            f"{', '.join(level.unread)} has a value that is no number, so its level is not known{doc}. Write "
            "the value as 10k or 4k7",
        )
    if state in ("between", "divider"):
        if state == "divider" or (level.span and not level.lamps and "high" not in rule and not level.volts):
            return [] if not pin.known else say(
                "not judged",
                f"{', '.join(level.up)} and {', '.join(level.down)} divide a supply whose voltage nothing "
                f"states{doc}. State the supply's volts under `nets` in ratings.json",
            )  # fmt: skip
        asked = f"it must be {want}" if want in (HIGH, LOW) else "that is neither its low nor its high"
        lamps = f", with {', '.join(level.lamps)} taken as a wire" if level.lamps else ""
        ends = level.span
        if level.lamps and want == HIGH:
            level.span = (ends[0], ends[0])
        elif level.lamps and want == LOW:
            level.span = (ends[1], ends[1])
        return say(
            "fail",
            f"{', '.join([*level.up, *level.down])} bring it to {shown(level)}{lamps}, and {asked}{doc}. "
            f"Take the load off the pin, or hold it {WORD.get(want, 'at 1 level')} with 1 resistor to 1 rail",
        )
    if want in (HIGH, LOW) and state != want:
        asked = f"this project wants {want} ({entry['why']})" if "level" in entry else f"it must be {want}"
        at = f" ({shown(level)})" if level.span and held and level.state == "between" else ""
        return say(
            "fail",
            f"{held_by}{at} while the board powers up, and {asked}{doc}. Take what holds it "
            f"{state} off the pin{'' if open_level == want else f' and hold it {want}'}, or move the part",
        )
    if role != "strap" and "level" not in entry and active in (HIGH, LOW):
        if state != active and not controls(board, part, root, active):
            what = "in reset" if role == "reset" else "off"
            return say(
                "fail",
                f"{held_by}, which keeps the part {what}, and nothing on the net can release it{doc}. Hold "
                f"it {active}, or say why it stays so with `level` and `why` in {fix}",
            )
        fed = held and state == active == HIGH and role == "enable" and "driven" not in entry
        own = own_output(board, part, level.up, root) if fed else None
        if own:
            return say(
                "fail",
                f"{own} holds it on, and {own} is this part's own output: it is 0 V until the part is on{doc}"
                ". Tie it to the part's input supply",
            )
    return support(board, pin, level, pack, say, doc)


def support(board: Board, pin: Pin, level: Level, pack: dict, say, doc: str) -> list[Finding]:
    """The resistor and capacitor a document advises at a pin, and the capacitor it warns of."""
    rule, part, family = pin.rule, pin.part, pin.family
    root = board.root(part.pins[pin.number])
    out: list[Finding] = []
    caps = []
    for ref, a, b, farads in board.caps:
        far = (
            [board.root(b) if board.root(a) == root else board.root(a)]
            if root in (board.root(a), board.root(b))
            else []
        )
        if root not in board.rails and any(board.rails.get(f) == LOW for f in far):
            caps.append((ref, farads))
    watched = any(n.kind in ("output", "open_collector") and n.ref != part.ref for n in board.nodes(root))
    missing = []
    for need in rule.get("advised", []) if not watched else []:
        has = bool(caps) if need["what"] == "capacitor" else bool(level.up) and board.rails.get(root) is None
        if not has:
            missing.append(need)
    if missing:
        what = " and ".join(
            f"{'resistor to the supply' if m['what'] == 'resistor' else 'capacitor to ground'}"
            for m in missing
        )
        out += say("warning", f"no {what}: {cite(pack, missing[0], family)}. Add it at the pin")
    if caps and "no_capacitor" in rule:
        refs = ", ".join(r for r, _ in caps)
        out += say(
            "warning",
            f"{refs} holds it low while it charges, and the pin is read then: "
            f"{cite(pack, rule['no_capacitor'], family)}. Take {refs} off",
        )
    if "capacitor_max" in rule:
        most = rule["capacitor_max"]
        total = sum(f for _, f in caps if f)
        if total > most["farads"] * 1.000001:
            out += say(
                "warning",
                f"{', '.join(r for r, _ in caps)} is {total * 1e9:.3g} nF, over "
                f"{most['farads'] * 1e9:.3g} nF: {cite(pack, most, family)}. Fit a smaller one",
            )
    return out


def judge(
    net: Netlist,
    project: dict[str, dict] | None = None,
    mpns: dict[str, str] | None = None,
    volts: dict[str, tuple[float, float]] | None = None,
    absent: dict[str, list[str]] | None = None,
    pack: dict | None = None,
    elsewhere: dict[str, dict] | None = None,
) -> tuple[int, list[Finding]]:
    """Every reset, strap and enable pin of a netlist: how many there are, and what is wrong with them.
    `elsewhere`: the `open` entries another check's part of the file gives (`borrowed`), each read for a
    pin this check's own part says nothing of."""
    project, mpns, pack = project or {}, mpns or {}, pack or read_pack()
    board = Board(net, volts, absent)
    pins, out = pins_of(board, mpns, pack)
    used: set[str] = set()
    for pin in pins:
        entry = entry_for(pin, project, used)
        if "open" not in entry:
            entry = {**entry_for(pin, elsewhere or {}, set()), **entry}
        out += judge_pin(board, pin, entry, pack, mpns)
    for key in project:
        if key not in used:
            out.append(
                Finding(
                    PROJECT_FILE, key, "unconnected-",
                    "no reset, strap or enable pin of the schematic has this reference and number or name. "
                    "Correct the key, or take the entry out", "fail",
                )
            )  # fmt: skip
    return len(pins), out


def judged(net: Netlist, mpns: dict[str, str], volts: dict, absent: dict) -> set[tuple[str, str]]:
    """The pins this check judges, each as (reference, pin number): floating-inputs leaves them to it, so a
    reset, a strap or an enable with nothing to hold it is 1 line of 1 check."""
    pins, _ = pins_of(Board(net, volts, absent), mpns, read_pack())
    return {(pin.part.ref, pin.number) for pin in pins}


def lines_of(found: list[Finding]) -> dict[str, list[str]]:
    """The findings as lines, by status; equal findings of equal pins are 1 line that names every part."""
    groups: dict[tuple, list[Finding]] = {}
    for f in sorted(found, key=lambda f: [int(w) if w.isdigit() else w for w in re.split(r"(\d+)", f.who)]):
        groups.setdefault((f.status, f.pin, f.rest.replace(f"{f.who}.", "REF.")), []).append(f)
    out: dict[str, list[str]] = {"fail": [], "warning": [], "not judged": []}
    for (status, *_), same in groups.items():
        out[status].append(same[0].line([f.who for f in same], [f.net for f in same]))
    return out


# ---------------------------------------------------------------- the gate


def part_numbers(net: Netlist, path: Path) -> dict[str, str]:
    """Each part's number from parts.csv, by its Value and Footprint. A file that cannot be read gives none:
    `procure` and `sources` name its fault."""
    try:
        with path.open(encoding="utf-8", newline="") as fh:
            rows = [{k: v for k, v in r.items() if isinstance(v, str)} for r in csv.DictReader(fh)]
    except (OSError, ValueError, csv.Error):
        return {}
    by = {(r.get("Value"), r.get("Footprint")): r.get("MPN", "") for r in reversed(rows)}
    return {ref: by.get((p.value, p.footprint), "") for ref, p in net.parts.items()}


def absent_on(text: str) -> dict[str, list[str]]:
    """The parts marked DNP, by the net they stand on: ratings.read_netlist takes them off it."""
    root = ET.fromstring(text)
    gone = {
        c.get("ref", "")
        for c in root.iterfind("components/comp")
        if any(p.get("name") == "dnp" for p in c.findall("property"))
    }
    out: dict[str, list[str]] = {}
    for net in root.iterfind("nets/net"):
        name = net.get("name", "")
        for node in net.findall("node"):
            if node.get("ref") in gone:
                for n in {name, name.removeprefix("/")}:
                    out.setdefault(n, []).append(node.get("ref", ""))
    return out


def stated_volts(path: Path) -> dict[str, tuple[float, float]]:
    """The volts ratings.json states for each net; a file of another shape states none here."""
    try:
        nets = json.loads(path.read_text(encoding="utf-8")).get("nets", {})
        return {n: (float(e["volts"][0]), float(e["volts"][1])) for n, e in nets.items()}
    except (OSError, ValueError, AttributeError, KeyError, TypeError, IndexError):
        return {}


def worth_reading(texts: list[str]) -> bool:
    """Whether a schematic holds a part with pins to judge: any part that is no passive and no connector."""
    libs = {m[1] for t in texts for m in re.finditer(r'\(lib_id\s+"([^":]+):', t)}
    return any(not PLAIN_LIB_RE.match(lib) for lib in libs)


def gate(project, out: Path, strict: bool, cli) -> dict:
    """The ERC gate's question. `red` when a pin fails, or with --strict when 1 is warned of or not judged."""

    def said(fails: list[str], warned: list[str], count: int = 0, stated: int = 0) -> dict:
        shown = [*fails, *(warned if strict else [])]
        text = f"power-up ({count} pins, {len(fails)} failed, {len(warned)} warned of or not judged"
        text += f", {stated} stated in {pinsfile.FILE})" if stated else ")"
        return {
            "red": bool(shown),
            # Said only where there is something to say: ERC's summary is quoted in every board's report.
            "summary": text if fails or warned else "",
            "pins": count,
            "failures": shown,
            "warnings": [] if strict else warned,
        }

    texts, unread = schematic_texts(project.sch)
    try:
        entries = read_project(project.dir)
    except Refusal as exc:
        return said([str(exc)], [])
    if not unread and not entries and not worth_reading(texts):
        return said([], [])
    text, err = pinsfile.netlist(project, out / "pins", cli)
    try:
        net = cli.ratings().read_netlist(text) if text is not None else None
    except ValueError as exc:
        net, err = None, f"{project.sch.name}: {exc}"
    if net is None:
        return said([], [f"{ID}: not judged: the schematic gives no netlist: {err.strip()[-200:]}"])
    try:
        count, found = judge(
            net,
            entries,
            part_numbers(net, project.dir / "parts.csv"),
            stated_volts(project.dir / "ratings.json"),
            absent_on(text),
            elsewhere=borrowed(project.dir),
        )
    except Refusal as exc:
        return said([str(exc)], [])
    lines = lines_of(found)
    return said(lines["fail"], lines["warning"] + lines["not judged"], count, len(entries))
