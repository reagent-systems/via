#!/usr/bin/env python3
"""busaddr — no 2 parts answer at 1 address, no 2 answer to 1 chip select, no 2 drive 1 line.

The ERC gate's part of 3 things an electrical rules check does not see, read from the schematic's
netlist:

    address   every I2C or SMBus target on a bus has an address of its own. The address comes from the
              part's own table (rules/buses/addresses.json, each entry with its datasheet and page) and
              from the nets its address pins stand on: ground, the supply, SDA, SCL, a pull-up's value.
              A bus goes on through a series resistor, a closed jumper, a level translator and a repeater;
              a switch's channels (TCA9548A) are buses that each see the bus above, and not each other.
    select    2 SPI targets on 1 clock whose data outputs share a net each have a select of their own.
    driver    1 net has 1 push-pull output, and 1 supply: KiCad's pin conflict check names no parts,
              takes a severity a project can lower, and stops at the inductor of a switching regulator.

What the netlist cannot say, the project states once in `pins.json` beside its schematic, under
"bus-addresses" (tools/pinsfile.py):

    {"bus-addresses": {
       "parts": {"J2": {"addresses": [], "source": "the controller's header: it answers at none"},
                 "U7": {"addresses": ["0x40"], "source": "its datasheet, page 12, both straps low"}},
       "joined": {"+3V3": {"parts": ["U1", "U2"], "source": "their datasheet, page 20: may be joined"}}}}

`parts` gives a connector's, an unknown part's or a firmware-strapped part's addresses, and a reserved
address that is meant; it is held to the part's table where there is one. `joined` names regulators whose
maker lets their outputs be joined, and SPI targets meant to take 1 write together. A statement that names
what the schematic does not hold fails.

What nothing says is `not judged`: a warning, and a failure under --strict. A part marked DNP is not
fitted and answers nowhere; a part left out of the BOM is on the board and is judged. Standard library
only. `tools/workcenter` exports the netlist.
"""

from __future__ import annotations

import itertools
import json
import re
from collections import defaultdict
from dataclasses import dataclass, field
from functools import cache
from pathlib import Path

import pinsfile
import simneeds
from ratings import Netlist, Node, Part, part_value

RULES = Path(__file__).resolve().parents[1] / "rules" / "buses" / "addresses.json"
ID = "bus-addresses"
STATED = pinsfile.label(ID)  # the place of what the project states, as a line names it
SKILL = ".claude/skills/board-gates/SKILL.md"

SDA_RE = re.compile(r"SDA(?:\d+|[A-D]|IN|OUT)?\d*|SMB?DATA?\d*")
SCL_RE = re.compile(r"SCL(?:\d+|[A-D]|IN|OUT)?\d*|SMB?CLK\d*|SMBCK\d*")
# A pin of a part whose firmware gives the pin its function: PB8, P0.13, GPIO4, IO21, GP5, RC4.
GPIO_RE = re.compile(r"P[A-Z]?\d+|GPIO\w*\d+|IO\d+|GP\d+|R[A-L]\d+")
CONTROLLER_LIB_RE = re.compile(r"(?:MCU|CPU|DSP|FPGA|CPLD)(?:_|:|$)")
# What stands on a bus and answers at no address: passives, protection, jumpers, test points, transistors.
QUIET_RE = re.compile(
    r"(?:Device|Jumper|Diode|LED|Power_Protection|Switch|NetTie|Mechanical|Fiducial|Transistor_\w+):.*"
    r"|Connector:TestPoint.*"
)
QUIET_REF_RE = re.compile(r"(?:R|RN|C|L|D|Q|TP|JP|SJ|FB|H|NT)\d+")
CONNECTOR_RE = re.compile(r"Connector\w*:.*")
CONNECTOR_REF_RE = re.compile(r"(?:J|P|X|CN|CON)\d+")
TRANSLATOR_RE = re.compile(r"Logic_LevelTranslator:.*|(?:.*:)?(?:TXS|TXB|LSF)\d.*")
PART_NUMBER_RE = re.compile(r"[A-Z]{2,}\d*-?\d{2,}\w*", re.I)

SELECT_RE = re.compile(r"N?S?CS[NB]?|S?CSN|N?SS[NB]?|NSS|SPICS")
SPI_CLOCK_RE = re.compile(r"S?CLK|SCK|SPC|SCKI|SCL")
SPI_OUT_RE = re.compile(r"DO|DOUT|SDO|MISO|SO|CIPO|POCI|SDOUT|Q")
SPI_IN_RE = re.compile(r"DI|DIN|SDI|MOSI|SI|COPI|PICO|SDIN|SDA")

SWITCH_RE = re.compile(r"V?SW\d?|LX\d?|PH|PHASE|L[12]")
SENSE_RE = re.compile(r"V?FB\d?|VOS|VSNS|VSENSE|ADJ|VOUT\d?|OUT\d?|VO|SYS|VSYS")
INPUT_RE = re.compile(r"P?VIN\d?|AVIN|IN\d?|VCC|VDD|VBUS|VBAT|BAT|PVDD")
OUTPUT_RE = re.compile(r"VOUT\d?|OUT\d?|VO")
REGULATOR_LIB_RE = re.compile(r"Regulator_(?:Linear|Switching|SwitchedCapacitor):.*")


@dataclass
class Report:
    fails: list[str] = field(default_factory=list)
    unjudged: list[str] = field(default_factory=list)
    targets: int = 0  # the parts whose address on a bus is known
    devices: int = 0  # the SPI targets read


class Refused(ValueError):
    """A file that is not as this module reads it."""


# ---------------------------------------------------------------- the 2 files


def read_rules(path: Path = RULES) -> dict:
    return json.loads(path.read_text(encoding="utf-8"))


def address(where: str, value: object) -> int:
    """A 7-bit address, written `0x20`: 0xD4, an address with its read/write bit, is refused."""
    if not isinstance(value, str) or not re.fullmatch(r"0x[0-9A-Fa-f]{2}", value):
        raise Refused(f'{where}: write a 7-bit address as "0x20"')
    if int(value, 16) > 0x7F:
        raise Refused(f"{where}: {value} is over 0x7F: write the 7-bit address, without the read/write bit")
    return int(value, 16)


def read_stated(path: Path, net: Netlist) -> tuple[dict[str, list[int]], dict[str, set[str]]]:
    """This check's part of pins.json (`path` is the file or its folder) as (part -> its addresses, net ->
    the parts joined on it), held to the netlist."""
    try:
        data = pinsfile.section(path, ID)
    except ValueError as exc:
        raise Refused(str(exc)) from None
    if data is None:
        return {}, {}
    if not set(data) <= {"parts", "joined"}:
        raise Refused(f"{STATED}: an object with `parts` and `joined` is asked, and no other key")
    parts: dict[str, list[int]] = {}
    joined: dict[str, set[str]] = {}
    for section, key_of in (("parts", "addresses"), ("joined", "parts")):
        entries = data.get(section, {})
        if not isinstance(entries, dict):
            raise Refused(f"{STATED}: {section}: an object is asked")
        for name, entry in entries.items():
            where = f"{STATED}: {section}: {name}"
            if not isinstance(entry, dict) or set(entry) != {key_of, "source"}:
                raise Refused(f"{where}: `{key_of}` and `source` are asked, and no other key")
            if not isinstance(entry[key_of], list):
                raise Refused(f"{where}: {key_of}: a list is asked")
            source = entry["source"]
            if not isinstance(source, str) or not source.strip():
                raise Refused(f"{where}: source: say where this comes from")
            if section == "parts":
                if name not in net.parts:
                    raise Refused(f"{where}: the schematic has no fitted part {name}")
                parts[name] = [address(where, a) for a in entry[key_of]]
                told = CONNECTOR_REF_RE.fullmatch(name) or not parts[name]
                if not told and not re.search(r"\bp(?:ages?|p?\.)\s*\d|https?://", source, re.I):
                    raise Refused(f"{where}: source: name the datasheet and the page the address stands on")
            else:
                if name not in net.nets:
                    raise Refused(f"{where}: no net of the schematic has this name")
                refs = entry[key_of]
                gone = [r for r in refs if not isinstance(r, str) or r not in net.parts]
                if gone or len(set(refs)) < 2:
                    raise Refused(f"{where}: parts: 2 fitted parts of the schematic or more are asked")
                joined[name] = set(refs)
    return parts, joined


# ---------------------------------------------------------------- nets that are 1 line


class Groups:
    """Nets joined into 1 line: union-find over their names."""

    def __init__(self, names) -> None:
        self.parent = {n: n for n in names}

    def of(self, name: str) -> str:
        while self.parent[name] != name:
            self.parent[name] = self.parent[self.parent[name]]
            name = self.parent[name]
        return name

    def join(self, a: str, b: str) -> None:
        a, b = sorted((self.of(a), self.of(b)))
        self.parent[b] = a


@cache
def words(name: str) -> list[str]:
    """The words of a name. KiCad writes a subscript as V_{SS}: 1 word, VSS, and no pin SS."""
    return simneeds.words(re.sub(r"_\{([^}]*)\}", r"\1", name))


@cache
def matches(regex: re.Pattern, name: str) -> bool:
    """Whether a whole word of a name is one the expression takes."""
    return any(regex.fullmatch(w) for w in words(name))


class Board:
    """The netlist with what this module asks of it: grounds, rails, joined nets, each part's role."""

    def __init__(self, net: Netlist, mpns: dict[str, str], rules: dict) -> None:
        self.net, self.mpns, self.rules = net, mpns, rules
        self.pins: dict[str, list[tuple[Node, str]]] = defaultdict(list)
        for name, nodes in net.nets.items():
            for node in nodes:
                self.pins[node.ref].append((node, name))
        self.grounds = {n for n, nodes in net.nets.items() if self._ground(n, nodes)}
        self.rails = {n for n, nodes in net.nets.items() if n not in self.grounds and self._rail(n, nodes)}
        self._runs: dict[str, bool] = {}  # is_controller, answered once for each part
        self.odd: dict[str, str] = {}  # a part 2 of whose names speak of 2 parts -> what they say
        self.entry = {ref: self._entry(part) for ref, part in net.parts.items()}
        self.resistors = [(ref, *ends) for ref in net.parts for ends in self._resistor(ref)]
        self._pull_nets()
        self.hard, self.line = Groups(net.nets), Groups(net.nets)
        self._join()
        self.members: dict[str, list[str]] = defaultdict(list)  # a line's nets, joined by wire alone
        for name in net.nets:
            self.members[self.hard.of(name)].append(name)

    # -- nets

    @staticmethod
    def _ground(name: str, nodes: list[Node]) -> bool:
        bare = name.rsplit("/", 1)[-1]
        if simneeds.GROUND_RE.fullmatch(bare):
            return True
        power = [n.name for n in nodes if n.kind in ("power_in", "power_out")]
        named = [p for p in power if simneeds.GROUND_RE.fullmatch(re.sub(r"[^A-Za-z0-9]", "", p))]
        return bool(power) and len(named) == len(power)

    @staticmethod
    def _rail(name: str, nodes: list[Node]) -> bool:
        """A supply: by its name, or by a power pin on it that is no strap's (`power_in`, `power_out`)."""
        return not matches(SDA_RE, name) and not matches(SCL_RE, name) and simneeds.is_rail(name, nodes)

    def _pull_nets(self) -> None:
        """A net with a resistor to an SDA line and to an SCL line is the bus's pull-up supply, whatever
        its name: the 2 lines are not joined through it."""
        ends: dict[str, set[str]] = defaultdict(set)
        for _, a, b, _ohms in self.resistors:
            for here, far in ((a, b), (b, a)):
                for word, regex in (("sda", SDA_RE), ("scl", SCL_RE)):
                    if self.carries(far, regex) and not self.carries(here, regex):
                        ends[here].add(word)
        self.rails |= {n for n, seen in ends.items() if len(seen) == 2 and n not in self.grounds}

    def carries(self, name: str, regex: re.Pattern) -> bool:
        return matches(regex, name) or any(
            matches(regex, n.name) for n in self.net.nets[name] if not self.is_controller(n.ref)
        )

    def _resistor(self, ref: str):
        """The 2 nets of each resistor of a part, with its ohms: 1 for a resistor, each of an array."""
        part = self.net.parts[ref]
        if simneeds.RESISTOR_SYMBOL_RE.fullmatch(part.symbol) and len(part.pins) == 2:
            yield (*part.pins.values(), part_value(part.value))
        elif simneeds.ARRAY_SYMBOL_RE.fullmatch(part.symbol):
            pairs: dict[str, list[str]] = defaultdict(list)
            for node, name in self.pins[ref]:
                pairs[node.name.split(".")[0]].append(name)
            for key, nets in pairs.items():
                if key and len(nets) == 2:
                    yield (*nets, part_value(part.value))

    def _signal(self, name: str) -> bool:
        return name not in self.grounds and name not in self.rails

    def _join(self) -> None:
        for ref, a, b, ohms in self.resistors:
            if ohms == 0:
                self.hard.join(a, b)
                self.line.join(a, b)
            elif self._signal(a) and self._signal(b) and ref in self.net.parts:
                self.line.join(a, b)
        for ref, part in self.net.parts.items():
            nets = [name for _, name in self.pins[ref]]
            by_pin = part.pins
            if part.symbol.startswith("NetTie:") or re.fullmatch(r"Device:FerriteBead\w*", part.symbol):
                pairs = list(itertools.pairwise(nets))
            elif re.match(r"Jumper:\w*(?:2\w*_Bridged|Bridged12)", part.symbol):
                pairs = [(by_pin["1"], by_pin["2"])] if {"1", "2"} <= set(by_pin) else []
                if part.symbol.endswith("Bridged123") and "3" in by_pin:
                    pairs.append((by_pin["2"], by_pin["3"]))
            else:
                pairs = []
            for a, b in pairs:
                self.hard.join(a, b)
                self.line.join(a, b)
            for a, b in self._carried(ref):
                self.line.join(a, b)

    def _carried(self, ref: str) -> list[tuple[str, str]]:
        """The nets a part passes a bus between: a repeater's or an isolator's SDA pins and SCL pins, a
        level translator's A1 and B1, and a transistor whose gate a rail holds."""
        part = self.net.parts[ref]
        if self.entry[ref] is not None or self.is_controller(ref):
            return []
        out = []
        for regex in (SDA_RE, SCL_RE):
            nets = [name for node, name in self.pins[ref] if matches(regex, node.name)]
            if not CONNECTOR_RE.fullmatch(part.symbol) and len(set(nets)) > 1:
                out += [(nets[0], other) for other in nets[1:]]
        if TRANSLATOR_RE.fullmatch(part.symbol):
            sides = {node.name.upper(): name for node, name in self.pins[ref]}
            out += [(sides[f"A{n}"], sides[f"B{n}"]) for n in range(1, 9) if {f"A{n}", f"B{n}"} <= set(sides)]
        if part.symbol.startswith("Transistor_FET:") or re.fullmatch(r"Device:Q_N\w*MOS\w*", part.symbol):
            by_name = {node.name.upper(): name for node, name in self.pins[ref]}
            if {"G", "D", "S"} <= set(by_name) and by_name["G"] in self.rails:
                ends = (by_name["D"], by_name["S"])
                if all(any(self.carries(e, r) for r in (SDA_RE, SCL_RE)) for e in ends):
                    out.append(ends)
        return out

    # -- parts

    def is_controller(self, ref: str) -> bool:
        """A part whose firmware runs the bus: a microcontroller's library, a pin that is a GPIO on a line
        named SDA or SCL, or 2 numbered buses of its own (I2C1_SDA, I2C2_SDA)."""
        if ref not in self._runs:
            self._runs[ref] = self._controls(ref)
        return self._runs[ref]

    def _controls(self, ref: str) -> bool:
        part = self.net.parts[ref]
        if CONTROLLER_LIB_RE.match(part.symbol):
            return True
        own = [n.name for n, _ in self.pins[ref] if matches(SDA_RE, n.name)]
        if len({n for n in own if any(w.startswith("I2C") for w in words(n))}) > 1:
            return True
        return any(
            matches(GPIO_RE, node.name) and (matches(SDA_RE, name) or matches(SCL_RE, name))
            for node, name in self.pins[ref]
        )

    def is_connector(self, ref: str) -> bool:
        symbol = self.net.parts[ref].symbol
        return bool(CONNECTOR_RE.fullmatch(symbol) or CONNECTOR_REF_RE.fullmatch(ref))

    def is_quiet(self, ref: str) -> bool:
        symbol = self.net.parts[ref].symbol
        return bool(QUIET_RE.fullmatch(symbol) or QUIET_REF_RE.fullmatch(ref))

    def _entry(self, part: Part) -> dict | None:
        """The table's entry of a part, by the number it is ordered by, its Value or its symbol. 2 of them
        that speak of 2 parts, or an order for a part the table lacks, is no entry: `odd` says so."""
        names = [
            self.mpns.get(part.ref) or part.fields.get("MPN", ""),
            *part.value.split()[:1],
            part.symbol.partition(":")[2],
        ]
        found = []
        for name in filter(None, names):
            hit = next(
                (d for d in self.rules["devices"] if re.match(d["match"], name, re.I)),
                None,
            )
            if hit is not None or PART_NUMBER_RE.match(name):
                found.append((name, hit))
        hits = {id(hit): hit for _, hit in found if hit is not None}
        if not hits:
            return None
        if len(hits) > 1 or found[0][1] is None:
            self.odd[part.ref] = " and ".join(dict.fromkeys(name for name, _ in found))
            return None
        return next(iter(hits.values()))

    def label(self, ref: str) -> str:
        part = self.net.parts[ref]
        return f"{ref} ({self.mpns.get(ref) or part.value or part.symbol})"

    def doc(self, cite: dict) -> str:
        return f"{self.rules['documents'][cite['doc']]['number']}, {cite['where']}"

    # -- the level a pin is wired to

    def level(self, ref: str, net: str, sda: str = "", scl: str = "") -> tuple[str, float | None, str]:
        """What holds a strap: ("gnd" | "supply" | "sda" | "scl", the resistor's ohms or None for a wire,
        the words for the report), or ("", None, why it is not known)."""
        nets = self.members[self.hard.of(net)]
        if any(n in self.grounds for n in nets):
            return "gnd", None, f"on {net}"
        if any(n in self.rails for n in nets):
            return "supply", None, f"on {net}"
        for word, line in (("sda", sda), ("scl", scl)):
            if line and self.line.of(net) == line:
                return word, None, f"on {net}"
        pulls = []
        for r, a, b, ohms in self.resistors:
            for here, far in ((a, b), (b, a)):
                if here in nets and far not in nets and not self._signal(far):
                    pulls.append(("gnd" if far in self.grounds else "supply", ohms, f"{r} to {far}"))
        others = [
            node
            for n in nets
            for node in self.net.nets[n]
            if node.ref != ref
            and (self.is_connector(node.ref) or not self.is_quiet(node.ref))
            and node.kind not in ("input", "power_in", "no_connect")
        ]
        if others:
            return "", None, f"on {net}, which {others[0].ref} pin {others[0].pin} can drive"
        if len({p[0] for p in pulls}) == 1:
            return pulls[0][0], pulls[0][1] if len(pulls) == 1 else None, f"pulled by {pulls[0][2]}"
        if pulls:
            return "", None, f"on {net}, pulled up and down"
        return "", None, "left open" if net.startswith("unconnected-") else f"on {net}, which nothing holds"

    def pin(self, ref: str, names: str) -> tuple[Node, str] | None:
        """A part's pin by a name of its datasheet: `ADD0|A0`, as a whole word of the symbol's name."""
        for want in names.split("|"):
            for node, name in self.pins[ref]:
                if want == node.name.upper() or want in words(node.name):
                    return node, name
        return None


# ---------------------------------------------------------------- I2C


@dataclass
class Target:
    ref: str
    bus: tuple[str, str]
    can: set[int]  # the addresses it can answer at, as wired
    how: str
    entry: dict | None = None
    stated: bool = False


def wired(board: Board, ref: str, entry: dict, bus: tuple[str, str]) -> tuple[set[int], str]:
    """The addresses a part of the table can answer at as its pins are wired, and how that was read."""
    if "fixed" in entry:
        return {int(entry["fixed"], 16)}, "its address is fixed"
    if "pull_up" in entry:
        rule = entry["pull_up"]
        every = {int(a, 16) for _, a in rule["ohms"]}
        found = board.pin(ref, rule["pin"])
        if found is None:
            return every, f"its symbol has no pin {rule['pin']}"
        level, ohms, words = board.level(ref, found[1])
        near = [a for r, a in rule["ohms"] if ohms and abs(ohms - r) <= r * rule["tolerance"]]
        if level == "supply" and near:
            return {int(near[0], 16)}, f"{rule['pin']} {words}, {ohms:g} ohm"
        return every, f"{rule['pin']} {words}, no pull-up of its table"
    addresses, said = {int(entry["base"], 16)}, []
    for names, weight in zip(entry["pins"], entry["weights"], strict=True):
        found = board.pin(ref, names)
        level, words = "", "not on its symbol"
        if found is not None:
            level, _, words = board.level(ref, found[1], *bus)
        steps = [entry["levels"][level]] if level in entry["levels"] else entry["levels"].values()
        addresses = {a + weight * s for a in addresses for s in steps}
        said.append(f"{names.split('|')[0]} {words}")
    return addresses, ", ".join(said)


def every_address(entry: dict | None) -> set[int]:
    if entry is None or "pins" not in entry:
        return {int(a, 16) for _, a in entry["pull_up"]["ohms"]} if entry and "pull_up" in entry else set()
    out = {int(entry["base"], 16)}
    for weight in entry["weights"]:
        out = {a + weight * s for a in out for s in entry["levels"].values()}
    return out


def in_spi_mode(board: Board, ref: str) -> bool:
    """A sensor that speaks both: its chip select is not held high, and its lines have no pull-up."""
    selects = [name for node, name in board.pins[ref] if matches(SELECT_RE, node.name)]
    if not selects:
        return False
    level, _, words = board.level(ref, selects[0])
    if level == "gnd":
        return True
    if level == "supply" or words == "left open":
        return False
    lines = {
        name for node, name in board.pins[ref] if matches(SDA_RE, node.name) or matches(SPI_IN_RE, node.name)
    }
    return not any(
        (a in lines and b in board.rails) or (b in lines and a in board.rails)
        for _, a, b, _ohms in board.resistors
    )


def hexes(addresses) -> str:
    return ", ".join(f"0x{a:02X}" for a in sorted(addresses))


def judge_i2c(board: Board, stated: dict[str, list[int]], report: Report) -> None:  # noqa: PLR0912, PLR0915
    net, of = board.net, board.line.of
    # Each part's 2 bus pins: by the table's names, else by a word SDA and a word SCL of the pins' names.
    ends: dict[str, tuple[str, str]] = {}
    away: set[str] = set()  # the parts that speak SPI here
    for ref in net.parts:
        entry = board.entry[ref]
        if entry is None and (
            board.is_quiet(ref) or board.is_connector(ref) or board.is_controller(ref) or board._carried(ref)
        ):
            continue
        by = [entry.get(k, "") if entry else "" for k in ("sda", "scl")]
        found = []
        for names, regex in zip(by, (SDA_RE, SCL_RE), strict=True):
            hit = board.pin(ref, names) if names else None
            hit = hit or next(((n, name) for n, name in board.pins[ref] if matches(regex, n.name)), None)
            found.append(of(hit[1]) if hit else "")
        if entry is not None and not all(found):
            report.unjudged.append(
                f"bus address: {board.label(ref)} is an I2C part and its symbol names no "
                f"{'SDA' if not found[0] else 'SCL'} pin: its bus is not known. Draw it with a "
                "symbol whose pins "
                "have their datasheet's names"
            )
        elif in_spi_mode(board, ref):
            away.add(ref)
        elif all(found):
            ends[ref] = (found[0], found[1])
    # The buses: a target's 2 lines, and each pair of lines named SDA and SCL that 1 part stands on.
    named = [{of(n) for n in net.nets if board.carries(n, r)} for r in (SDA_RE, SCL_RE)]
    buses = set(ends.values())
    lines = {ref: {of(name) for _, name in pins} for ref, pins in board.pins.items()}
    for ref in net.parts:
        if ref not in ends and not board.is_quiet(ref):
            here = [sorted(lines[ref] & side) for side in named]
            if len(here[0]) == len(here[1]) == 1:
                buses.add((here[0][0], here[1][0]))
    called = {}
    for bus in buses:
        nets = [[n for n in net.nets if of(n) == g] for g in bus]
        called[bus] = "/".join(
            min(side, key=lambda n: (not matches(r, n), len(n), n))
            for side, r in zip(nets, (SDA_RE, SCL_RE), strict=True)
        )
    for ref, bus in sorted(ends.items()):
        right = sorted(r for r, b in ends.items() if b == bus[::-1])
        if right and (len(right), right) > (sum(b == bus for b in ends.values()), [ref]):
            report.unjudged.append(
                f"bus address: {board.label(ref)} has its SDA on the line of {right[0]}'s SCL, and its "
                "SCL on the SDA: it answers at no address there. Swap its 2 nets"
            )
    # A switch's channels: each is a bus below the switch's own.
    above: dict[tuple[str, str], set[tuple[str, str]]] = defaultdict(set)
    for ref, bus in ends.items():
        for data, clock in (board.entry[ref] or {}).get("channels", []):
            pins = [board.pin(ref, data), board.pin(ref, clock)]
            if all(pins):
                channel = (of(pins[0][1]), of(pins[1][1]))
                if channel != bus:
                    above[channel].add(bus)

    def over(bus: tuple[str, str]) -> set[tuple[str, str]]:
        seen, todo = set(), [bus]
        while todo:
            here = todo.pop()
            if here not in seen:
                seen.add(here)
                todo += above.get(here, ())
        return seen

    targets: list[Target] = []
    unknown: list[tuple[str, tuple[str, str], str]] = []
    used: set[str] = set()
    for bus in sorted(buses):
        for ref in sorted(net.parts):
            own = ends.get(ref)
            if own != bus if own else not set(bus) <= lines[ref] or board.is_quiet(ref) or ref in away:
                continue
            entry = board.entry[ref]
            where = f"bus address: {board.label(ref)} on {called[bus]}"
            if entry is None and not own and board._carried(ref):
                continue
            can, how = wired(board, ref, entry, bus) if entry else (set(), "")
            if ref in stated:
                used.add(ref)
                said = set(stated[ref])
                if entry and (not said or not said <= can):
                    report.fails.append(
                        f"{where}: {STATED} states {hexes(said) or 'no address'} and it answers at "
                        f"{hexes(can)} "
                        f"as wired ({how}) [{board.doc(entry)}]. Correct {STATED}, or the wiring"
                    )
                    said = can
                for a in sorted(said):
                    targets.append(Target(ref, bus, {a}, f"stated in {STATED}", entry, True))
            elif entry:
                targets.append(Target(ref, bus, can, how, entry))
            elif board.is_controller(ref):
                continue
            elif board.is_connector(ref):
                unknown.append((ref, bus, "what is plugged into it is not on the schematic"))
            elif ref in board.odd:
                unknown.append((ref, bus, f"its names speak of 2 parts, {board.odd[ref]}"))
            else:
                unknown.append((ref, bus, "it is in no entry of rules/buses/addresses.json"))
    for ref in sorted(set(stated) - used):
        report.fails.append(
            f"bus address: {STATED} states {ref}, which stands on no I2C bus. Take the line out"
        )
    report.targets = len({t.ref for t in targets})
    # A part with no address known matters only where another part can answer too.
    for ref, bus, why in unknown:
        beside = {t.ref for t in targets if bus in over(t.bus) or t.bus in over(bus)}
        beside |= {r for r, b, _ in unknown if bus in over(b) or b in over(bus)}
        beside -= {ref}
        if beside:
            report.unjudged.append(
                f"bus address: {board.label(ref)} on {called[bus]} beside "
                f"{', '.join(sorted(beside))}: {why}, so its "
                f"address is not known. State it in {STATED} under `parts`: its 7-bit addresses with the "
                "datasheet and page, or [] where it answers at none (the controller)"
            )
    reserved = board.rules["reserved"]
    spans = [(int(a, 16), int(b, 16)) for a, b in reserved["ranges"]]
    for t in targets:
        a = min(t.can)
        if len(t.can) == 1 and not t.stated and any(lo <= a <= hi for lo, hi in spans):
            report.fails.append(
                f"bus address: {board.label(t.ref)} on {called[t.bus]} answers at 0x{a:02X} ({t.how}) "
                f"[{board.doc(t.entry)}], a reserved address [{board.doc(reserved)}]. Wire its "
                "address pins to "
                f"another address, or state 0x{a:02X} in {STATED} with why nothing on the bus uses it"
            )
    unique = board.doc(board.rules["unique"])
    for a, b in itertools.combinations(targets, 2):
        if a.ref == b.ref or not (a.bus in over(b.bus) or b.bus in over(a.bus)):
            continue
        both = a.can & b.can
        place = (
            called[a.bus] if a.bus == b.bus else f"{called[a.bus]} and {called[b.bus]}, joined by a switch"
        )
        pair = f"bus address: {board.label(a.ref)} and {board.label(b.ref)} on {place}"
        ways = f"{a.ref}: {a.how}{_cite(board, a)}; {b.ref}: {b.how}{_cite(board, b)}"
        taken = set().union(*(t.can for t in targets if t.bus in over(a.bus) or a.bus in over(t.bus)))
        if both and len(a.can) == len(b.can) == 1:
            free = [
                f"{t.ref} can take {hexes(sorted(left)[:4])}"
                for t in (b, a)
                if (
                    left := {
                        x
                        for x in every_address(t.entry) - taken
                        if not any(lo <= x <= hi for lo, hi in spans)
                    }
                )
            ]
            fix = (
                f"wire an address pin to another level: {free[0]}"
                if free
                else "neither has another address free"
            )
            report.fails.append(
                f"{pair} both answer at {hexes(both)} ({ways}). 1 bus takes 1 part to an address [{unique}]: "
                f"{fix}, or put 1 of them on another bus or behind an I2C switch"
            )
        elif both:
            loose = " and ".join(t.ref for t in (a, b) if len(t.can) > 1)
            report.unjudged.append(
                f"{pair} can both answer at {hexes(both)} ({ways}). Tie the address pins of {loose} "
                "to ground or "
                f"the supply, or state in {STATED} the address the firmware sets"
            )
        for t, other in ((a, b), (b, a)):
            more = {int(x, 16) for x in (t.entry or {}).get("also", [])}
            if t.entry is not other.entry and len(other.can) == 1 and more & other.can:
                report.fails.append(
                    f"{pair}: {other.ref} answers at {hexes(other.can)}, and so does {t.ref}: "
                    f"{t.entry['also_name']} [{board.doc(t.entry)}]. Wire an address pin of "
                    f"{other.ref} to another "
                    "level"
                )
    for t in targets:  # its own broadcast address, or one its maker forbids it
        more = {int(x, 16) for x in (t.entry or {}).get("also", [])}
        if len(t.can) == 1 and more & t.can:
            report.fails.append(
                f"bus address: {board.label(t.ref)} on {called[t.bus]} is wired to {hexes(t.can)} ({t.how}), "
                f"{t.entry['also_name']} [{board.doc(t.entry)}]. Wire an address pin to another level"
            )


def _cite(board: Board, target: Target) -> str:
    return f" [{board.doc(target.entry)}]" if target.entry else ""


# ---------------------------------------------------------------- SPI


@dataclass
class Spi:
    ref: str
    pin: str  # its select's pin number
    select: str  # the select's line
    held: bool  # the select is held low: it answers always
    clock: str
    out: set[str]
    into: set[str]


def spi_targets(board: Board) -> list[Spi]:
    """The parts with a select and a clock pin that are no controller. A select held high is a part that
    never answers, or one in its I2C mode."""
    out = []
    of = board.line.of
    for ref in board.net.parts:
        if board.is_controller(ref) or board.is_connector(ref) or board.is_quiet(ref):
            continue
        pins = [(n, name) for n, name in board.pins[ref] if not name.startswith("unconnected-")]
        select = next(
            (
                (n, name)
                for n, name in pins
                if matches(SELECT_RE, n.name) and n.kind in ("input", "bidirectional", "passive")
            ),
            None,
        )
        clock = next((name for n, name in pins if matches(SPI_CLOCK_RE, n.name) and n.kind != "output"), None)
        if select is None or clock is None or not board._signal(clock):
            continue
        level = board.level(ref, select[1])[0]
        if level == "supply" and not in_spi_mode(board, ref):
            others = [n for n in board.net.nets[select[1]] if n.ref != ref and not board.is_quiet(n.ref)]
            if select[1] in board.rails or not others:
                continue
        signal = [(n, name) for n, name in pins if board._signal(name) and n is not select[0]]
        out.append(
            Spi(
                ref,
                select[0].pin,
                of(select[1]),
                level == "gnd",
                of(clock),
                {of(name) for n, name in signal if matches(SPI_OUT_RE, n.name)},
                {of(name) for n, name in signal if matches(SPI_IN_RE, n.name)},
            )
        )
    return out


def judge_spi(board: Board, joined: dict[str, set[str]], used: set[str], report: Report) -> None:
    found = spi_targets(board)
    report.devices = len(found)
    for a, b in itertools.combinations(found, 2):
        if a.clock != b.clock:
            continue
        same = a.select == b.select or a.held and b.held
        share = a.out & b.out
        pair = f"bus select: {board.label(a.ref)} pin {a.pin} and {board.label(b.ref)} pin {b.pin}"
        if share and (same or a.held or b.held):
            line = min(share)
            why = (
                f"share the chip select {a.select}"
                if a.select == b.select and not a.held
                else "are on 1 bus and the select of "
                f"{' and '.join(t.ref for t in (a, b) if t.held)} is held low"
            )
            report.fails.append(
                f"{pair} {why}: both drive {line} at once. Give each SPI part a select line of its own from "
                "the controller"
            )
        elif same and a.into & b.into and not (a.out and b.out) and not (a.out & b.into or b.out & a.into):
            stated = next(
                (n for n, refs in joined.items() if {a.ref, b.ref} <= refs and board.line.of(n) == a.select),
                "",
            )
            if stated:
                used.add(stated)
                continue
            report.unjudged.append(
                f"{pair} share the chip select {a.select} and the data line {min(a.into & b.into)}: "
                "both take every "
                f"write. Give each a select of its own, or state {a.select} in {STATED} under "
                "`joined` where 1 "
                "write for both is meant"
            )


# ---------------------------------------------------------------- 2 drivers


@dataclass(frozen=True)
class Driver:
    ref: str
    pin: str
    net: str
    supply: bool
    sure: bool  # KiCad's pin type or its regulator library says it drives; else only its pins' names do


def drivers(board: Board) -> dict[str, list[Driver]]:
    """Each line's push-pull outputs and supplies. An SPI part's data output is let go while its select
    is high, and is judged with the selects."""
    out: dict[str, list[Driver]] = defaultdict(list)
    free = {t.ref for t in spi_targets(board) if not t.held}
    coils = [
        tuple(part.pins.values())
        for part in board.net.parts.values()
        if re.fullmatch(r"Device:L(?:_\w+)?", part.symbol) and len(part.pins) == 2
    ]
    for ref, part in board.net.parts.items():
        if board.is_quiet(ref) or board.is_connector(ref):
            continue
        pins = board.pins[ref]
        inputs = {board.hard.of(name) for n, name in pins if matches(INPUT_RE, n.name)}
        switched = {board.hard.of(name) for n, name in pins if matches(SWITCH_RE, n.name)}
        sensed = any(matches(SENSE_RE, n.name) for n, _ in pins)
        shaped = inputs and any(name in board.grounds for _, name in pins)
        for node, name in pins:
            if name.startswith("unconnected-") or name in board.grounds:
                continue
            group = board.hard.of(name)
            regulator = REGULATOR_LIB_RE.fullmatch(part.symbol) is not None
            if matches(SWITCH_RE, node.name) and sensed:
                for coil in coils:
                    ends = [board.hard.of(e) for e in coil]
                    if group in ends:
                        far = ends[1] if ends[0] == group else ends[0]
                        if far not in inputs | switched and far not in board.grounds:
                            out[far].append(
                                Driver(ref, node.pin, coil[1] if ends[0] == group else coil[0], True, True)
                            )
            elif node.kind == "power_out":
                out[group].append(Driver(ref, node.pin, name, True, True))
            elif node.kind == "output":
                if not (ref in free and matches(SPI_OUT_RE, node.name)):
                    out[group].append(Driver(ref, node.pin, name, False, True))
            elif matches(OUTPUT_RE, node.name) and shaped and node.kind != "input" and group not in inputs:
                out[group].append(Driver(ref, node.pin, name, True, regulator))
    return out


def judge_drivers(board: Board, joined: dict[str, set[str]], used: set[str], report: Report) -> None:
    for group, found in sorted(drivers(board).items()):
        first = {d.ref: d for d in reversed(found)}
        if len(first) < 2:
            continue
        ds = [first[r] for r in sorted(first)]
        supplies = all(d.supply for d in ds)
        stated = next((n for n in joined if board.hard.of(n) == group), "")
        if stated:
            used.add(stated)
            if supplies and set(first) <= joined[stated]:
                continue
        nets = " and ".join(sorted({d.net for d in ds}))
        who = ", ".join(f"{board.label(d.ref)} pin {d.pin}" for d in ds)
        if not all(d.sure for d in ds):
            report.unjudged.append(
                f"bus driver: {nets} looks driven by {len(ds)} supplies: {who}. Give the output "
                "pins the type "
                f"`power output` on their symbols, part the outputs, or state {nets} in {STATED} "
                "under `joined` "
                "with the maker's page that lets them be joined"
            )
        elif supplies:
            report.fails.append(
                f"bus driver: {nets} is driven by {len(ds)} supplies: {who}. 2 regulators do not "
                "share a load by "
                "themselves: give each a net of its own, join them through diodes or a power "
                "multiplexer, or "
                f"state {nets} in {STATED} under `joined` with the maker's page that lets them be joined"
            )
        else:
            report.fails.append(
                f"bus driver: {nets} is driven by {len(ds)} outputs: {who}. When 1 is high and 1 is "
                "low they short "
                "the supply: give each output a net of its own, or put a gate or a multiplexer between them"
            )


# ---------------------------------------------------------------- the ERC gate's part

# What a schematic must hold before its netlist is worth an export: a line or a pin of an I2C or SPI bus,
# or an output pin. A divider's or a connector board's costs the gate no second kicad-cli run.
WORTH_RE = re.compile(
    r"\(pin\s+(?:output|power_out)\b|Regulator_\w+:|(?<![A-Za-z0-9])(?:SDA|SCL|SMB?DATA?|SMB?CLK)\w*", re.I
)


def judge(
    net: Netlist,
    mpns: dict[str, str] | None = None,
    stated: dict[str, list[int]] | None = None,
    joined: dict[str, set[str]] | None = None,
    rules: dict | None = None,
) -> Report:
    board, report = Board(net, mpns or {}, rules or read_rules()), Report()
    joined, used = joined or {}, set()
    judge_i2c(board, stated or {}, report)
    judge_spi(board, joined, used, report)
    judge_drivers(board, joined, used, report)
    for name in sorted(set(joined) - used):
        report.fails.append(
            f"bus driver: {STATED} joins {', '.join(sorted(joined[name]))} on {name}, where no 2 of "
            "them drive or "
            "are selected together. Take the line out"
        )
    return report


def gate(project, out: Path, strict: bool, cli) -> dict:
    """The ERC gate's part: red on a failure, and with --strict on what was not judged."""
    texts, unread = simneeds.schematic_texts(project.sch)
    try:
        stated = pinsfile.section(project.dir, ID) is not None
    except ValueError:
        stated = True  # read_stated says what the file's fault is
    if not unread and not stated and not any(WORTH_RE.search(t) for t in texts):
        return {"red": False, "summary": "", "failures": [], "warnings": []}
    try:
        text, err = pinsfile.netlist(project, out / "pins", cli)
        if text is None:
            raise Refused(f"no netlist ({err.strip()[-200:]})")
        net = cli.ratings().read_netlist(text)
        mpns = {}
        if (project.dir / "parts.csv").is_file():
            mpns = cli.ratings().part_numbers(net, cli.read_parts(project.dir / "parts.csv"))
        report = judge(net, mpns, *read_stated(project.dir, net))
    except ValueError as exc:
        return {
            "red": True,
            "summary": "buses: not run",
            "failures": [f"{ID}: bus file: {exc}"],
            "warnings": [],
        }
    fails = [f"{ID}: {line}" for line in report.fails]
    unjudged = [f"{ID}: not judged: {line}" for line in report.unjudged]
    return {
        "red": bool(fails) or (strict and bool(unjudged)),
        # Said only where there is something to say: ERC's summary is quoted in every board's report.
        "summary": f"buses: {report.targets} addresses, {report.devices} selects, {len(fails)} fail, "
        f"{len(unjudged)} not judged"
        if fails or unjudged
        else "",
        "addresses": report.targets,
        "selects": report.devices,
        "failures": fails + (unjudged if strict else []),
        "warnings": [] if strict else unjudged,
    }
