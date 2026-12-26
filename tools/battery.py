"""battery — every cell of a schematic held to its hardware protection, whatever the firmware does.

A lithium cell needs a cut-off that works with the microcontroller stopped. This module reads the netlist,
finds every cell and battery connector, and judges 7 things: the protector (overcharge, over-discharge and
overcurrent cut-off), its transistors, the interrupter against a short, reverse connection, the charger's
voltage, current and temperature sense, and every path from another supply into the cell. `gate_erc` of
tools/workcenter calls `gate`; the check's id is battery-safety.

What no schematic holds is stated once in the project's `power.json`, under "battery-safety": the cell's
limits from its datasheet, a pack's own protection, how the cell is joined. A missing statement is `not
judged`: a warning, and a failure under --strict. The limits of parts stand in rules/battery/limits.json
with their documents.

How the netlist is read: a net is a node; a resistor, a fuse, an inductor, a jumper, a switch and any other
2-net part that is no capacitor, clamp or connector joins its 2 nets; a transistor joins its channel's.
An IC joins nothing: it is a load on the nets of its power pins.

Standard library only.
"""

from __future__ import annotations

import json
import re
import xml.etree.ElementTree as ET
from dataclasses import dataclass, field
from pathlib import Path

import powerfile
import ratings

CITES = {
    "nasa-jsc-20793d": "4.4 a, page 25; 5.1.2.1, page 34; 5.1.3.1, page 36; 6.4.2, page 61; 6.6.3, page 77",
    "ti-slva139": "pages 1 and 2",
}
RULES = Path(__file__).resolve().parent.parent / "rules" / "battery" / "limits.json"
CHECK = "battery-safety"
FILE = powerfile.label(CHECK)  # as a line names the place: power.json under "battery-safety"

# ---------------------------------------------------------------- the words a cell is known by

WORDS = re.compile(
    r"(?i)batter(?:y|ies)|\bli-?(?:po|ion|poly)\b|(?<!\d)(?:10440|14500|16340|18350|18650|21700|26650)(?!\d)"
    r"|\b(?:CR|BR|LIR|ER)\d{4,5}|\bV?BATT?\s*[+-]|\bCELL\s*[+-]|CellTab"
)
PRIMARY = re.compile(r"(?i)\b(?:CR|BR|ER)\d{4,5}|_(?:CR|BR)\d{4}")
BUTTON = re.compile(r"(?i)(?:\b|_)(?:CR|BR|LIR)\d{4}(?!\d)")
OTHER = re.compile(r"(?i)alkaline|ni-?mh|ni-?cd|(?:\b|_)A{2,4}(?:\b|_)|lead-?acid")
CELL_NET = re.compile(r"(?i)[+-]?V?_?(?:BATT?(?:ERY)?|CELL|LIPO|LIION)_?(?:P|N|POS|NEG|IN|RAW|\+|-)?\d?")
MINUS_NET = re.compile(r"(?i)-(?:BATT?|CELL|PACK)|.*(?:BATT?(?:ERY)?|CELL|PACK)_?(?:N|NEG|-)")
GROUND = re.compile(r"(?i)[ADP]?GND\w*|VSS\w*|0V|EARTH|GROUND")
SUPPLY_NET = re.compile(
    r"(?i)V?_?(?:VBUS|USB|VIN|VCHG|DC|DCIN|VDC|CHG|ADAPTER)\w*|\+\d+V?\d*(?:V\d*)?|VUSB\w*"
)
POWER_JOINT = re.compile(r"(?i)usb|barrel|jack|dc_?in")
KEYED = re.compile(
    r"Connector_(?:JST|AMASS|Hirose|JAE|Wuerth_WR-WTB):.*"
    r"|Connector_Molex:Molex_(?:PicoBlade|Pico-|PicoClasp|Micro-Fit|Micro-Latch|Mini-Fit|Nano-Fit|CLIK|DuraClik).*"
)
SOLDERED = re.compile(r"(?i)Connector_Wire:|TestPoint|SolderWire|CellTab|Tabs|SolderPad")
SCREEN = re.compile(
    r'(?i)batt|vbat|\bbat(?:[+\-_"]|\d\b)|"[+-]?bat"|\bcell|vcell|li-?po|li-?ion|18650|21700|"(?:CR|LIR|BR)\d{4}'
    r'|"BT\d|charger|\bDW01|BQ2[1459]|MCP738|TP405'
)
# A joint named CELL with more pins than plus, minus, a thermistor and 2 data lines may be the joint to the
# board that holds the cell: it is asked for (not judged), not called a cell. It is no limit of a rule.
PACK_PINS = 5
ION = "lithium-ion"
KINDS = (ION, "lithium primary", "other")
JOINED = ("keyed", "soldered", "blocked")


# ---------------------------------------------------------------- findings


@dataclass
class Finding:
    kind: str  # fail | not judged
    text: str


@dataclass
class Cell:
    ref: str
    plus: list[str]  # nets
    minus: list[str]
    pins: list[tuple[str, str]]  # (ref, pin)
    chemistry: str = ION
    button: bool = False
    series: int = 1
    stated: dict = field(default_factory=dict)

    def at(self, net: Board, nets: list[str]) -> str:
        """The cell's pins on these nets, as a line names them: J1 pin 1 (CELL+)."""
        got = [f"{r} pin {p} ({net.parts[r].pins.get(p, '')})" for r, p in self.pins]
        return next(
            (g for g, (r, p) in zip(got, self.pins, strict=True) if net.parts[r].pins.get(p) in nets),
            self.ref,
        )


class Board:
    """The netlist, and what each part is to a current."""

    def __init__(self, net: ratings.Netlist, words: dict[str, str], mpns: dict[str, str]):
        self.net, self.parts, self.nets = net, net.parts, net.nets
        self.words, self.mpns = words, mpns  # the library's description and keywords; the part numbers
        self.node = {(n.ref, n.pin): n for nodes in net.nets.values() for n in nodes}
        self.links: dict[str, list[tuple[str, str]]] = {}  # net -> (net, ref), resistors to switches
        self.diodes: list[tuple[str, str, str]] = []  # ref, anode net, cathode net
        self.fets: list[tuple[str, str, str, str, str]] = []  # ref, gate, drain, source, "n" | "p" | ""
        for ref, part in sorted(self.parts.items()):
            self._read(ref, part)

    def called(self, ref: str, pin: str) -> str:
        """A pin's name in capitals, without KiCad's marks: V_{BAT} is VBAT, ~{CHG} is CHG."""
        node = self.node.get((ref, pin))
        return re.sub(r"[{}~_\s]", "", node.name).upper() if node else ""

    def pin_net(self, ref: str, *names: str) -> str | None:
        part = self.parts[ref]
        return next((n for p, n in part.pins.items() if self.called(ref, p) in names), None)

    def text(self, ref: str) -> str:
        """What names a part: its number, its Value and its symbol, whatever library it came from."""
        part = self.parts[ref]
        fields = " ".join(
            v for k, v in part.fields.items() if k.upper() in ("MPN", "PARTNUMBER", "PART NUMBER")
        )
        return " ".join((self.mpns.get(ref, ""), fields, part.value, part.symbol.split(":")[-1]))

    def is_joint(self, ref: str) -> bool:
        """A connector, a pad, a holder: where something outside the board is joined to it."""
        part = self.parts[ref]
        if re.match(r"Jumper:|Switch:|Device:(?!Battery)", part.symbol):
            return False
        return bool(
            re.match(r"(?i)Connector|TestPoint|Battery:", part.footprint)
            or re.match(r"Connector|Device:Battery", part.symbol)
            or re.fullmatch(r"(?:J|P|CN|X|BT|TP|BAT)\d+\w*", ref)
        )

    def is_pad(self, ref: str) -> bool:
        part = self.parts[ref]
        return "TestPoint" in part.symbol or bool(re.fullmatch(r"TP\d+\w*", ref))

    def _read(self, ref: str, part: ratings.Part) -> None:
        names = {p: self.called(ref, p) for p in part.pins}
        said = f"{part.symbol} {part.value} {self.words.get(ref, '')}"
        by: dict[str, str] = {}
        for pin, name in names.items():
            by.setdefault(name, part.pins[pin])
        gates = [(n, m[1]) for n in by if (m := re.fullmatch(r"G(\d?)", n))]
        if gates and any(n.startswith("S") for n in by):
            low = said.lower()
            sort = "p" if re.search(r"p-?(?:channel|mos|ch\b)", low) else ""
            sort = sort or ("n" if re.search(r"n-?(?:channel|mos|ch\b)", low) else "")
            for gate, k in gates:
                drain, source = by.get(f"D{k}") or by.get("D"), by.get(f"S{k}") or by.get("S")
                if drain and source:
                    self.fets.append((ref, by[gate], drain, source, sort))
            return
        if {"C", "E"} <= set(by):
            self._link(by["C"], by["E"], ref)
            return
        if len(part.pins) > 2 and self._pair(ref, part, names, said):  # noqa: PLR2004
            return
        ends = sorted(set(part.pins.values()))
        if len(ends) != 2 or self.is_joint(ref):  # noqa: PLR2004
            return
        symbol = part.symbol.split(":")[-1]
        if re.fullmatch(r"C\d+\w*", ref) or re.fullmatch(r"C(?:_.*|P.*)?", symbol):
            return
        if {"A", "K"} <= set(by):
            if not re.search(r"(?i)\btvs|zener|esd|\bled\b|transient", said) and not symbol.startswith("LED"):
                self.diodes.append((ref, by["A"], by["K"]))
            return
        if re.search(r"(?i)crystal|oscillator|\btvs\b|varistor|\besd\b|protection|antenna", said):
            return
        if any(self.node[ref, p].kind in ("power_in", "power_out") for p in part.pins):
            return
        self._link(ends[0], ends[1], ref)

    def _pair(self, ref: str, part: ratings.Part, names: dict[str, str], said: str) -> bool:
        """A package of 2 diodes: its anodes and cathodes by its pins' names, else by its description.
        One that says neither passes a current both ways: a doubt is never a block."""
        if not (part.symbol.startswith("Diode") or re.search(r"(?i)\bdiodes?\b", said)):
            return False
        if re.search(r"(?i)\btvs|zener|\besd\b|transient|bridge", said):
            return False
        nets = part.pins
        up = [nets[p] for p, n in names.items() if re.fullmatch(r"A\d?", n)]
        down = [nets[p] for p, n in names.items() if re.fullmatch(r"(?:K|C)\d?", n)]
        middle = [nets[p] for p, n in names.items() if n == "COM"]
        live = [nets[p] for p in nets if self.node[ref, p].kind != "no_connect"]
        if not up and not down and "3" in nets:
            two = [nets[p] for p in nets if p != "3"]
            if re.search(r"(?i)common cathode", said):
                up, down = two, [nets["3"]]
            elif re.search(r"(?i)common anode", said):
                up, down = [nets["3"]], two
        if middle:
            pairs = [(a, m) for a in up for m in middle] + [(m, k) for m in middle for k in down]
        elif up and down:
            pairs = [(a, k) for a in up for k in down]
        else:
            pairs = [(a, k) for a in live for k in live]
        self.diodes += [(ref, a, k) for a, k in pairs if a != k]
        return True

    def _link(self, a: str, b: str, ref: str) -> None:
        self.links.setdefault(a, []).append((b, ref))
        self.links.setdefault(b, []).append((a, ref))

    def reach(  # noqa: PLR0913
        self,
        start: list[str],
        stop: set[str] = frozenset(),
        without: set[str] = frozenset(),
        channels: bool = True,
        diodes: bool = True,
    ) -> dict[str, tuple[str, str]]:
        """Each net a current from `start` can come to, with (the net before, the part between).
        `stop` nets are not entered; a part in `without` is open."""
        came = {n: ("", "") for n in start}
        queue = list(start)
        while queue:
            here = queue.pop(0)
            steps = list(self.links.get(here, ()))
            if channels:
                steps += [(s if d == here else d, r) for r, _, d, s, _ in self.fets if here in (d, s)]
            if diodes:
                steps += [(k if a == here else a, r) for r, a, k in self.diodes if here in (a, k)]
            for there, ref in steps:
                if there in came or there in stop or ref in without:
                    continue
                came[there] = (here, ref)
                queue.append(there)
        return came

    def way(self, came: dict[str, tuple[str, str]], net: str) -> str:
        """The parts passed from the start to a net: `through R9 and Q3`."""
        refs = []
        while net in came and came[net][1]:
            refs.append(came[net][1])
            net = came[net][0]
        return " through " + ", ".join(reversed(refs)) if refs else " directly"

    def loads(self, nets, cell: Cell, own: set[str]) -> list[tuple[str, str, str]]:
        """The pins on these nets that take or give a current: an IC's power, a connector, a module.
        (ref, pin, net). The cell, the parts in `own`, test pads and signal inputs are none."""
        out = []
        mine = {r for r, _ in cell.pins}
        for net in nets:
            for node in self.nets.get(net, ()):
                part = self.parts[node.ref]
                if node.ref in mine or node.ref in own or self.is_pad(node.ref) or node.open:
                    continue
                if any(node.ref == f[0] for f in self.fets) or any(node.ref == d[0] for d in self.diodes):
                    continue
                if self.is_joint(node.ref):
                    out.append((node.ref, node.pin, net))
                elif len(set(part.pins.values())) > 2 and node.kind not in ("input", "no_connect"):  # noqa: PLR2004
                    if not {"C", "E"} <= {self.called(node.ref, p) for p in part.pins}:
                        out.append((node.ref, node.pin, net))
                elif node.kind in ("power_in", "power_out"):
                    out.append((node.ref, node.pin, net))
        return out


# ---------------------------------------------------------------- power.json

SOURCE = ("document", "read", "second_reader")
SOURCE_MORE = ("revision", "url", "sha256", "where")


def _source(where: str, raw: object) -> None:
    source = ratings._keys(f"{where}: source", raw, SOURCE, SOURCE_MORE)
    ratings._text(f"{where}: source: document", source["document"])
    ratings._source(f"{where}: source", source)
    if re.search(r"(?i)firmware|software", str(source["document"])):
        raise ratings.Refusal(
            f"{where}: source: a limit in firmware is no protection; name the hardware's document"
        )
    if not ({"url", "sha256"} & set(source)) and "no datasheet" not in source["document"]:
        raise ratings.Refusal(
            f"{where}: source: `url` or `sha256` is asked, so that a reader can open the document"
        )


def read_stated(path: Path) -> dict:
    """This check's part of the project's power.json, refused whole on 1 line when a key, a number or a
    source is wrong."""
    part = powerfile.section(path, CHECK)
    if part is None:
        return {"cells": {}, "not_cells": {}, "protectors": {}, "chargers": {}, "outputs": {}}
    r = ratings
    try:
        data = r._keys(FILE, part, (), ("cells", "not_cells", "protectors", "chargers", "outputs"))
        for key in ("cells", "not_cells", "protectors", "chargers", "outputs"):
            data[key] = r._object(f"{FILE}: {key}", data.get(key, {}), "part")
        for ref, cell in data["cells"].items():
            _stated_cell(f"{FILE}: cells: {ref}", cell)
        for key in ("not_cells", "outputs"):
            for ref, why in data[key].items():
                r._text(f"{FILE}: {key}: {ref}: why", why)
        for ref, raw in data["protectors"].items():
            where = f"{FILE}: protectors: {ref}"
            r._keys(
                where,
                raw,
                ("over_charge_volts", "over_discharge_volts", "over_current", "source"),
                ("cells", "switch", "pins"),
            )
            _source(where, raw["source"])
            r._number(f"{where}: over_charge_volts", raw["over_charge_volts"], above=0)
            r._number(f"{where}: over_discharge_volts", raw["over_discharge_volts"], above=0)
            if raw["over_current"] not in (True, False):
                raise r.Refusal(f"{where}: over_current: true or false is asked")
            if raw.get("switch", "outside") not in ("inside", "outside"):
                raise r.Refusal(f"{where}: switch: inside or outside is asked")
        for ref, raw in data["chargers"].items():
            where = f"{FILE}: chargers: {ref}"
            r._keys(where, raw, ("volts", "amps", "source"), ("firmware_volts", "firmware_amps"))
            _source(where, raw["source"])
            for key in set(raw) - {"source"}:
                r._number(f"{where}: {key}", raw[key], above=0)
    except (AttributeError, TypeError) as exc:
        raise ratings.Refusal(f"{FILE}: a value is not of the kind asked: {exc}") from None
    return data


def _stated_cell(where: str, cell: object) -> None:
    r = ratings
    more = (
        "chemistry",
        "series",
        "positive",
        "negative",
        "volts",
        "charge_volts",
        "charge_amps",
        "charge_celsius",
        "thermistor",
        "protected",
        "joined",
    )
    r._keys(where, cell, ("source",), more)
    _source(where, cell["source"])
    if cell.get("chemistry", ION) not in KINDS:
        raise r.Refusal(f"{where}: chemistry: 1 of {', '.join(KINDS)} is asked")
    if not isinstance(cell.get("series", 1), int) or cell.get("series", 1) < 1:
        raise r.Refusal(f"{where}: series: the count of cells in series is asked, from 1")
    for key in ("charge_volts", "charge_amps"):
        if key in cell:
            r._number(f"{where}: {key}", cell[key], above=0)
    for key in ("volts", "charge_celsius"):
        if key in cell:
            r._span(f"{where}: {key}", cell[key])
    if "volts" in cell and cell.get("charge_volts", 0) > cell["volts"][1]:
        raise r.Refusal(
            f"{where}: charge_volts is over the greatest of volts: the maker's charge limit lies in it"
        )
    if cell.get("thermistor", "asked") not in ("asked", "not asked"):
        raise r.Refusal(f"{where}: thermistor: `asked` or `not asked`, as the cell's maker says")
    if "protected" in cell:
        pack = r._keys(
            f"{where}: protected",
            cell["protected"],
            ("over_charge_volts", "over_discharge_volts", "over_current_amps", "source"),
            ("over_charge_amps",),
        )
        _source(f"{where}: protected", pack["source"])
        for key in set(pack) - {"source"}:
            r._number(f"{where}: protected: {key}", pack[key], above=0)
    if "joined" in cell:
        how = r._keys(f"{where}: joined", cell["joined"], ("how", "why"), ("by",))
        r._text(f"{where}: joined: why", how["why"])
        if how["how"] not in JOINED or (how["how"] == "blocked") != ("by" in how):
            raise r.Refusal(
                f"{where}: joined: how: 1 of {', '.join(JOINED)}; `blocked` names its part in `by`"
            )


# ---------------------------------------------------------------- the check


class Check:
    def __init__(self, board: Board, stated: dict, rules: dict, extra: dict[str, str]):
        self.b, self.stated, self.rules = board, stated, rules
        self.sourced = extra  # nets ratings.json says a cell holds
        self.elsewhere: frozenset[str] = frozenset()  # connectors input-protection's part says a board feeds
        self.out: list[Finding] = []
        self.cells: list[Cell] = []
        self.chargers = self._role("chargers", r"charger|charge management")
        self.protectors = self._role(
            "protectors", r"protection|protector", r"li-?ion|li-?po|li\+|lithium|cell|batter"
        )

    def fail(self, text: str, clause: str = "", fix: str = "") -> None:
        self._say("fail", text, clause, fix)

    def open(self, text: str, clause: str = "", fix: str = "") -> None:
        self._say("not judged", text, clause, fix)

    def _say(self, kind: str, text: str, clause: str, fix: str) -> None:
        cited = f" [{self.rules['clauses'][clause]}]" if clause else ""
        self.out.append(Finding(kind, f"{text}{cited}{'. Fix: ' + fix if fix else ''}"))

    # ---- what the parts are

    def _role(self, table: str, *said: str) -> dict[str, dict]:
        """The parts of a table of the rules, those power.json states, and those whose library text
        says the role with no numbers: {ref: entry}, an empty entry where nothing states the numbers."""
        out = {}
        for ref, part in self.b.parts.items():
            if len(part.pins) < 3 or self.b.is_joint(ref):  # noqa: PLR2004
                continue
            text = self.b.text(ref)
            entry = next((e for e in self.rules[table] if re.search(e["match"], text, re.I)), None)
            words = f"{part.symbol} {self.b.words.get(ref, '')}"
            if entry or ref in self.stated[table]:
                out[ref] = entry or {}
            elif all(re.search(w, words, re.I) for w in said) and not re.search(r"(?i)esd|tvs|gauge", words):
                if table == "protectors" or not re.search(r"(?i)supercap", words):
                    out[ref] = {}
            elif table == "protectors" and re.search(
                r"(?i)\bDW0[1-6]|\bAP9101|\bS-?82\d\d|\bFS312|\bR5478", text
            ):
                out[ref] = {}
        return out

    # ---- where the cells are

    def find(self) -> None:
        b = self.b
        for table in ("cells", "not_cells", "protectors", "chargers", "outputs"):
            for ref in self.stated[table]:
                if ref not in b.parts:
                    self.fail(
                        f"{FILE}: {table} names {ref}, which is no fitted part of the schematic",
                        "",
                        "name the part the schematic holds",
                    )
        found, weak = {}, {}
        for ref, part in b.parts.items():
            if not b.is_joint(ref):
                continue
            fields = [v for k, v in part.fields.items() if k not in ("Datasheet", "Footprint", "Description")]
            # `TO CELL` on a joint between 2 boards names the board behind it, and no cell
            value = re.sub(r"(?i)\b(?:to|from) .*", "", part.value)
            words = " ".join((value, part.footprint, part.symbol, *fields))
            nets = {n.split("/")[-1] for n in part.pins.values()}
            by_net = sorted(n for n in nets if CELL_NET.fullmatch(n) or MINUS_NET.fullmatch(n))
            plain = part.symbol.startswith("Device:Battery") or part.footprint.startswith("Battery:")
            if plain or re.fullmatch(r"BT\d+\w*", ref) or WORDS.search(words):
                found[ref] = plain
            elif by_net and re.search(r"(?i)\bcell\b", value) and len(part.pins) <= PACK_PINS:
                found[ref] = False
            elif by_net or any(n in self.sourced for n in part.pins.values()):
                weak[ref] = by_net or [n for n in part.pins.values() if n in self.sourced]
        for ref in self.stated["not_cells"]:
            if found.get(ref):
                self.fail(
                    f"{ref} is {b.parts[ref].symbol} on {b.parts[ref].footprint}, a cell, and {FILE} says it "
                    "is none",
                    "",
                    f"take {ref} out of not_cells and state it in cells",
                )
            elif ref in found:
                del found[ref]
            weak.pop(ref, None)
        for ref in self.stated["cells"]:
            if ref in b.parts:
                found[ref] = True
        self._group([r for r in found], weak)

    def _group(self, refs: list[str], weak: dict[str, list[str]]) -> None:
        """The cells: 1 for each part, 1 for the 2 tabs of a cell, and a series string as 1."""
        b = self.b
        pads = [r for r in refs if b.is_pad(r) or len(b.parts[r].pins) == 1]
        whole = [r for r in refs if r not in pads]
        cells = [c for r in whole if (c := self._cell(r))]
        held = {n for c in cells for n in c.plus + c.minus}
        loose = [r for r in pads if not (set(b.parts[r].pins.values()) & held) or r in self.stated["cells"]]
        plus = [r for r in loose if not self._is_minus(r)]
        minus = [r for r in loose if self._is_minus(r)]
        for r in plus:
            net = next(iter(b.parts[r].pins.values()), "")
            stated = self.stated["cells"].get(r, {})
            other = stated.get("negative", "").split(".")[0] if stated else ""
            pick = other if other in b.parts else (minus[0] if minus else "")
            if not pick:
                self.open(
                    f"{r} is a cell's tab on {net}, and no pad is named as its negative",
                    "",
                    f'state it in {FILE}, cells, {r}, as "negative": "TP2.1"',
                )
                continue
            low = next(iter(b.parts[pick].pins.values()), "")
            cells.append(
                self._made(
                    r,
                    [net],
                    [low],
                    [(r, p) for p in b.parts[r].pins] + [(pick, p) for p in b.parts[pick].pins],
                )
            )
        self.cells = self._strings(cells)
        self._unnamed(weak)

    def _is_minus(self, ref: str) -> bool:
        part = self.b.parts[ref]
        net = next(iter(part.pins.values()), "").split("/")[-1]
        return bool(GROUND.fullmatch(net) or MINUS_NET.fullmatch(net) or part.value.strip().endswith("-"))

    def _cell(self, ref: str) -> Cell | None:
        b, part = self.b, self.b.parts[ref]
        stated = self.stated["cells"].get(ref, {})
        live = {p: n for p, n in part.pins.items() if p != "MP" and not n.startswith("unconnected-")}
        want = {k: str(stated[k]).split(".")[-1] for k in ("positive", "negative") if k in stated}
        for key, pin in want.items():
            if pin not in part.pins:
                self.fail(
                    f"{FILE}: cells: {ref}: {key} names pin {pin}, and {ref} has {', '.join(part.pins)}"
                )
                return None
        by = {b.called(ref, p): n for p, n in live.items()}
        plus = [part.pins[want["positive"]]] if "positive" in want else [by["+"]] if "+" in by else []
        minus = [part.pins[want["negative"]]] if "negative" in want else [by["-"]] if "-" in by else []
        last = {n: n.split("/")[-1] for n in live.values()}
        if not minus:
            named = [n for n in last if MINUS_NET.fullmatch(last[n]) and n not in plus]
            ground = [n for n in last if GROUND.fullmatch(last[n]) and n not in plus]
            minus = (named or ground)[:1]
        if not plus:
            named = [n for n in last if CELL_NET.fullmatch(last[n]) and n not in minus]
            rest = [n for n in last if n not in minus and not GROUND.fullmatch(last[n])]
            plus = (named or (rest if len(rest) == 1 else []))[:1]
        if not plus or not minus or plus == minus:
            self.fail(
                f"{ref} is a cell and its {'negative' if plus else 'positive'} pin cannot be told from its "
                f"nets ({', '.join(sorted(last))})",
                "",
                f"state positive and negative for {ref} in {FILE}, cells",
            )
            return None
        pins = [(ref, p) for p, n in part.pins.items() if n in plus + minus]
        return self._made(ref, plus, minus, pins)

    def _made(self, ref: str, plus: list[str], minus: list[str], pins: list) -> Cell:
        part = self.b.parts[ref]
        stated = self.stated["cells"].get(ref, {})
        words = " ".join((part.value, part.footprint, part.symbol, *part.fields.values()))
        read = "lithium primary" if PRIMARY.search(words) else "other" if OTHER.search(words) else ION
        if re.search(r"(?i)li-?(?:po|ion)|\bLIR\d{4}", words):
            read = ION
        kind = stated.get("chemistry", read)
        ion = read == ION and re.search(r"(?i)li-?(?:po|ion)|\bLIR\d{4}|18350|18650|21700|26650", words)
        if stated and kind != read and (ion or read == "lithium primary"):
            self.fail(
                f"{ref} reads {part.value} on {part.footprint}, {read}, and {FILE} says {kind}",
                "charger",
                "state the chemistry of the cell the board takes",
            )
        return Cell(ref, plus, minus, pins, kind, bool(BUTTON.search(words)), stated.get("series", 1), stated)

    def _strings(self, cells: list[Cell]) -> list[Cell]:
        """Cells in series as 1 of their sum: the minus of one on the plus of the next."""
        cells = list(cells)
        joined = True
        while joined:
            joined = False
            for top in cells:
                low = next(
                    (
                        c
                        for c in cells
                        if c is not top and set(top.minus) & set(c.plus) and not set(top.plus) & set(c.plus)
                    ),
                    None,
                )
                if low:
                    top.minus, top.series = low.minus, top.series + low.series
                    top.pins = top.pins + low.pins
                    top.stated = top.stated or low.stated
                    cells.remove(low)
                    joined = True
                    break
        return cells

    def _unnamed(self, weak: dict[str, list[str]]) -> None:
        """A charger or a protector with no cell, and a connector only its net's name gives away."""
        b = self.b
        plus = {n for c in self.cells for n in b.reach(c.plus, set(c.minus))}
        minus = {n for c in self.cells for n in c.minus}
        for ref, sort in [(r, "charges") for r in self.chargers] + [(r, "guards") for r in self.protectors]:
            nets = self._cell_pins(ref, sort)
            if self.cells and (not nets or any(n in plus for n in nets)):
                continue
            came = b.reach(nets, {n for n in b.nets if GROUND.fullmatch(n.split("/")[-1])} | minus)
            joints = sorted(
                {
                    n.ref
                    for net in came
                    for n in b.nets.get(net, ())
                    if b.is_joint(n.ref) and not b.is_pad(n.ref)
                }
            )
            where = f"on {', '.join(joints)}" if joints else "on no connector or pad"
            denied = [j for j in joints if j in self.stated["not_cells"]]
            # A statement the board contradicts fails. A cell nobody stated is a fact no file holds: the
            # line says only that, with no clause of a standard beside it (PROCESSES.md P38 steps 4 and 5).
            (self.fail if denied else self.open)(
                f"{ref} ({b.parts[ref].value}) {sort} a cell on {', '.join(nets) or 'no net'}, {where}, "
                f"and no part is named as that cell{', and ' + FILE + ' denies it' if denied else ''}",
                "hardware" if denied else "",
                f"state the cell in {FILE}, cells, under the part it is joined at",
            )
            for j in joints:
                weak.pop(j, None)
        for ref in self.elsewhere:  # input-protection's part says what feeds it, and that is no cell
            weak.pop(ref, None)
        # An output is said of a cell's net: it answers for a joint only where a cell, or why there is none,
        # is stated too. A pad is asked for only when nothing else is joined on its net: wires go there.
        told = bool(self.cells or self.stated["not_cells"])
        whole = [r for r in weak if not b.is_pad(r) and not (told and r in self.stated["outputs"])]
        joint = {n for r in b.parts if b.is_joint(r) and not b.is_pad(r) for n in b.parts[r].pins.values()}
        lone: dict[str, str] = {}
        for ref in sorted(r for r in weak if b.is_pad(r) and not told):
            for net in b.parts[ref].pins.values():
                if net not in joint and not GROUND.fullmatch(net.split("/")[-1]):
                    lone.setdefault(net, ref)
        for ref in sorted(set(whole) | set(lone.values())):
            if self.cells and set(b.parts[ref].pins.values()) & (plus | minus):
                continue  # judged as another connector on the cell's net
            self.open(
                f"{ref} carries {', '.join(weak[ref])}, a cell's net by its name, and nothing says whether a "
                "cell is joined there",
                "hardware",
                f"state {ref} in {FILE}: in cells with the cell's limits, or in not_cells with why",
            )

    def _cell_pins(self, ref: str, sort: str) -> list[str]:
        """The nets on which a charger or a protector meets its cell."""
        entry = (self.chargers if sort == "charges" else self.protectors)[ref]
        names = entry.get("battery") if sort == "charges" else ["BAT", "VDD", "VCC"]
        got = [
            n
            for p, n in self.b.parts[ref].pins.items()
            if self.b.called(ref, p) in (names or ("BAT", "VBAT", "BATT", "BAT+", "OUT", "SRN"))
        ]
        return sorted({n for n in got if not n.startswith("unconnected-")})

    # ---- 1 cell

    def judge(self) -> None:
        self.find()
        for cell in self.cells:
            guard = self._guard(cell)
            self._short(cell, guard)
            self._reverse(cell)
            self._backfeed(cell)
            self._charge(cell, guard)
        self._parallel()

    def _guard(self, cell: Cell) -> dict | None:
        """The hardware that opens the cell's circuit: a protector on the board, or the pack's own."""
        b = self.b
        if cell.chemistry != ION:
            return None
        pack = cell.stated.get("protected")
        plus = b.reach(cell.plus, set(cell.minus), channels=False)
        minus = b.reach(cell.minus, set(cell.plus), channels=False)
        mine = [
            r
            for r in self.protectors
            if any(n in plus for n in self._cell_pins(r, "guards"))
            or any(n in minus for n in [b.pin_net(r, "VSS", "GND")] if n)
        ]
        if not mine and not pack:
            absent = f" ({', '.join(b.net.absent)} not fitted)" if b.net.absent else ""
            fix = (
                "add blocks.protect to design.py, or state the pack's own cut-offs from its "
                f"datasheet in {FILE}, cells, {cell.ref}, protected"
            )
            if not cell.stated:
                # Nobody stated this cell: whether its pack holds a protection board is a fact no file
                # holds. The line says what the board shows and asks, and cites no standard (P38 step 4).
                self.open(
                    f"{cell.at(b, cell.plus)}: no protector IC stands between the cell and the board"
                    f"{absent}, and {FILE} states no cell there: nothing says whether its pack holds "
                    "its own cut-offs",
                    "",
                    fix,
                )
                return {"told": True}
            self.fail(
                f"{cell.at(b, cell.plus)}: the cell has no hardware against overcharge, over-discharge or a "
                f"short: no protector IC stands between it and the board{absent}, and {FILE} states no "
                "protected pack. Firmware is no protection",
                "hardware",
                "add blocks.protect to design.py, or state the pack's own cut-offs from its "
                f"datasheet in {FILE}, cells, {cell.ref}, protected",
            )
            return {"told": True}
        guard: dict = {"over_current": False, "volts": None, "charge_amps": None}
        if pack:
            guard |= {"over_current": True, "charge_amps": pack.get("over_charge_amps")}
            guard["volts"] = (pack["over_charge_volts"], pack["over_discharge_volts"])
            self._window(cell, f"the pack on {cell.ref}", guard["volts"], pack["source"]["document"])
        for ref in mine:
            got = self._protector(cell, ref, plus)
            # The fault of a protector is 1 line, its own: nothing else is said of the short it leaves open.
            guard["told"] = guard.get("told") or not got.pop("cuts")
            if not guard["told"]:
                guard = {**guard, **got, "over_current": guard["over_current"] or got["over_current"]}
        return guard

    def _window(self, cell: Cell, who: str, volts: tuple[float, float], document: str) -> None:
        """Overcharge and over-discharge cut-off held to the cell's own limits (all cells of the string)."""
        limits = cell.stated.get("volts")
        if not limits:
            self.open(
                f"{cell.at(self.b, cell.plus)}: {FILE} states no `volts` for the cell, so {who} is held to "
                "no limit",
                "limits",
                "write the cell's least and greatest voltage from its datasheet in "
                f"{FILE}, cells, {cell.ref}, volts",
            )
            return
        over, under = volts
        if over > limits[1]:
            self.fail(
                f"{who} stops the charge at {over:g} V at the most, over the {limits[1]:g} V the cell on "
                f"{cell.ref} takes ({cell.stated['source']['document']}) [{document}]",
                "limits",
                "take a protector with a lower overcharge threshold",
            )
        if under < limits[0]:
            self.fail(
                f"{who} stops the discharge at {under:g} V at the least, under the {limits[0]:g} V the cell "
                f"on {cell.ref} takes ({cell.stated['source']['document']}) [{document}]",
                "limits",
                "take a protector with a higher over-discharge threshold",
            )

    def _protector(self, cell: Cell, ref: str, plus: dict) -> dict:
        b, part = self.b, self.b.parts[ref]
        entry, said = self.protectors[ref], self.stated["protectors"].get(ref, {})
        name = f"{ref} ({part.value})"
        if not part.in_bom:
            self.fail(
                f"{name} guards the cell on {cell.ref} and is out of the parts list: nobody buys or fits it",
                "hardware",
                f"put {ref} back into the parts list",
            )
            return {"cuts": False}
        cells = said.get("cells", entry.get("cells", 1))
        if cells != cell.series:
            self.fail(
                f"{name} watches {cells} cell(s), and {cell.ref} is {cell.series} in series",
                "over",
                "take a protector that watches every cell of the string",
            )
        inside = said.get("switch") == "inside"
        ok = (
            self._cuts(cell, ref, name, "its switch", set()) if inside else self._transistors(cell, ref, name)
        )
        ok = self._senses(cell, ref, name, plus, ok) and ok
        volts, document = None, ""
        if said:
            volts, document = (
                (said["over_charge_volts"], said["over_discharge_volts"]),
                said["source"]["document"],
            )
        elif entry:
            got = [t for t in entry["thresholds"] if t.lower() in b.text(ref).lower()]
            numbered = [t for t in got if t.lower() in b.mpns.get(ref, "").lower()]
            if got:
                over, under = entry["thresholds"][(numbered or got)[0]]
                up, down = entry["tolerance"]
                doc = self.rules["documents"][entry["document"]]
                volts = (round((over + up) * cell.series, 4), round((under - down) * cell.series, 4))
                document = f"{doc['number']}, {entry['where']}"
        if volts:
            self._window(cell, name, volts, document)
        else:
            self.open(
                f"{name}: nothing states its overcharge and over-discharge thresholds",
                "limits",
                f"write them from its datasheet in {FILE}, protectors, {ref}",
            )
        over_current = said.get("over_current", entry.get("over_current", False))
        return {"cuts": ok, "volts": volts, "over_current": bool(over_current) and ok}

    def _senses(self, cell: Cell, ref: str, name: str, plus: dict, cuts: bool) -> bool:  # noqa: PLR0913
        """The protector's supply on the cell's plus, its VSS on the cell's minus, its sense past the FETs."""
        b = self.b
        pins = self.stated["protectors"].get(ref, {}).get("pins", {})
        supply = (
            pins.get("supply")
            and b.parts[ref].pins.get(pins["supply"])
            or b.pin_net(ref, "BAT", "VDD", "VCC")
        )
        low = pins.get("ground") and b.parts[ref].pins.get(pins["ground"]) or b.pin_net(ref, "VSS", "GND")
        sense = b.pin_net(ref, "V-", "VM", "CS")
        minus = b.reach(cell.minus, set(cell.plus), channels=False)
        ok = True
        if supply is None or supply not in plus:
            self.fail(
                f"{name}: its supply pin is on {supply or 'no net'}, which does not come from the cell's "
                f"plus ({', '.join(cell.plus)})",
                "over",
                "join the pin to the cell through its filter resistor",
            )
            ok = False
        if low is None or low not in minus:
            self.fail(
                f"{name}: its VSS is on {low or 'no net'}, which is not the cell's own minus "
                f"({', '.join(cell.minus)}): it does not measure the cell",
                "over",
                "join VSS to the cell's minus, before the transistors",
            )
            ok = False
        if cuts and sense is not None and (sense in minus or sense.startswith("unconnected-")):
            self.fail(
                f"{name}: its sense pin is on {sense}, the cell's side of the transistors: "
                "it sees no current",
                "short",
                "join the sense pin to the pack's side through its resistor",
            )
            ok = False
        return ok

    def _transistors(self, cell: Cell, ref: str, name: str) -> bool:
        b, ok = self.b, True
        for what, names in (
            ("discharge", ("DOUT", "DO", "OD", "DSG")),
            ("charge", ("COUT", "CO", "OC", "CHG")),
        ):
            pin = self.stated["protectors"].get(ref, {}).get("pins", {}).get(what)
            net = b.parts[ref].pins.get(pin) if pin else b.pin_net(ref, *names)
            if net is None:
                self.fail(
                    f"{name}: no pin is known as its {what} output",
                    "over",
                    f'name it in {FILE}, protectors, {ref}, "pins": {{"{what}": "<number>"}}',
                )
                ok = False
                continue
            gates = set(b.reach([net], set(cell.plus + cell.minus), channels=False, diodes=False))
            fets = [f for f in b.fets if f[1] in gates]
            if not fets:
                self.fail(
                    f"{name}: its {what} output on {net} drives no transistor: it opens nothing",
                    "over",
                    "join it to the gate of the transistor in the cell's path",
                )
                ok = False
                continue
            ok = self._driven(cell, ref, name, what, gates) and ok
            unbought = sorted({f[0] for f in fets if not b.parts[f[0]].in_bom})
            if unbought:
                self.fail(
                    f"{', '.join(unbought)}, the {what} transistor of {name}, is out of the parts list",
                    "over",
                    "put it back into the parts list",
                )
                ok = False
            ok = (
                self._cuts(
                    cell,
                    ref,
                    name,
                    f"its {what} transistor {', '.join(sorted({f[0] for f in fets}))}",
                    {f[0] for f in fets},
                    what,
                    fets,
                )
                and ok
            )
            if not ok:
                break  # what goes round 1 transistor goes round the other
        return ok

    def _driven(self, cell: Cell, ref: str, name: str, what: str, gates: set[str]) -> bool:
        """No other part drives the gate: a pin of the microcontroller there overrules the protector."""
        b = self.b
        quiet = ("input", "no_connect", "passive")
        for net in sorted(gates - set(cell.plus + cell.minus)):
            if GROUND.fullmatch(net.split("/")[-1]):
                continue
            for node in b.nets.get(net, ()):
                other = b.parts[node.ref]
                if node.ref == ref or b.is_pad(node.ref) or any(node.ref == f[0] for f in b.fets):
                    continue
                if (len(other.pins) > 2 and node.kind not in quiet) or b.is_joint(node.ref):  # noqa: PLR2004
                    self.fail(
                        f"{name}: {node.ref} pin {node.pin} is on {net}, the gate of its {what} transistor: "
                        f"{node.ref} can hold the transistor on after {ref} opens it",
                        "hardware",
                        f"take {node.ref} off {net}",
                    )
                    return False
        held = [
            n for n in cell.plus if n in b.reach(sorted(gates), set(cell.minus), channels=False, diodes=False)
        ]
        if held:
            self.fail(
                f"{name}: a resistor joins the gate of its {what} transistor to {held[0]}, which holds it on",
                "hardware",
                "take the resistor off the gate",
            )
        return not held

    def _cuts(self, cell, ref, name, by, opened, what="", fets=()) -> bool:  # noqa: PLR0913
        """With `opened` off, 1 side of the cell reaches no load. Else the part that goes round it."""
        b = self.b
        low = b.reach(cell.minus, set(cell.plus), opened)
        high = b.reach(cell.plus, set(cell.minus), opened)
        loads_low, loads_high = b.loads(low, cell, {ref}), b.loads(high, cell, {ref})
        if loads_low and loads_high:
            whole = b.reach(cell.minus, set(cell.plus), channels=False)
            is_low = not fets or any({f[2], f[3]} & set(whole) for f in fets)
            came, loads, side = (low, loads_low, cell.minus) if is_low else (high, loads_high, cell.plus)
            r, p, net = loads[0]
            self.fail(
                f"{name}: with {by} open, {cell.at(b, side)} still reaches {r} pin {p} on "
                f"{net}{b.way(came, net)}: the current goes round the cut-off",
                "over",
                "leave nothing but the protector and its transistor on the cell's side",
            )
            return False
        if not loads_low and not loads_high and not b.loads(b.reach(cell.minus, set(cell.plus)), cell, {ref}):
            return True  # a board of the cell and its protector alone
        side_low = not loads_low
        return self._body(cell, name, what, fets, low if side_low else high, side_low)

    def _body(self, cell, name, what, fets, side, is_low) -> bool:  # noqa: PLR0913
        """The body diode of an open transistor blocks the current it is there to stop."""
        for ref, _, drain, source, sort in fets:
            if (drain in side) == (source in side):
                continue
            if not sort:
                self.open(
                    f"{ref}, the {what} transistor of {name}: its symbol does not say N-channel or "
                    "P-channel, so its body diode is not judged",
                    "",
                    "take a symbol whose description says it",
                )
                continue
            # The diode's anode: the source of an N-channel, the drain of a P-channel.
            anode_at_cell = (source if sort == "n" else drain) in side
            # On the minus side the discharge flows to the cell; an open discharge transistor must point away.
            if anode_at_cell != ((what == "discharge") == is_low):
                self.fail(
                    f"{ref}, the {what} transistor of {name}, stands with its source and drain changed over "
                    f"(source on {source}, drain on {drain}): its body diode carries the {what} current "
                    "while it is off",
                    "over",
                    f"change over {ref}'s source and drain nets",
                )
                return False
        return True

    def _short(self, cell: Cell, guard: dict | None) -> None:
        if (
            cell.chemistry == "other"
            or (cell.button and cell.chemistry != ION)
            or (guard or {}).get("over_current")
        ):
            return
        if (guard or {}).get("told"):
            return
        b = self.b
        for ref, part in b.parts.items():
            symbol = part.symbol.split(":")[-1]
            if (
                not (re.fullmatch(r"F\d+\w*", ref) or re.search(r"(?i)fuse|circuit_?breaker", symbol))
                or not part.in_bom
            ):
                continue
            if not b.loads(
                b.reach(cell.plus, set(cell.minus), {ref}), cell, set(self.protectors)
            ) or not b.loads(b.reach(cell.minus, set(cell.plus), {ref}), cell, set(self.protectors)):
                return
        self.fail(
            f"{cell.at(b, cell.plus)}: nothing interrupts a short on the board: no overcurrent cut-off and "
            "no fuse in series with the cell",
            "short",
            "add a protector (blocks.protect) or a fuse beside the cell, in series with all of its loads",
        )

    def _reverse(self, cell: Cell) -> None:
        b = self.b
        for ref in dict.fromkeys(r for r, _ in cell.pins):
            part = b.parts[ref]
            joined = self.stated["cells"].get(ref, cell.stated).get("joined", {})
            how, shape = joined.get("how"), part.footprint
            if how == "blocked":
                by = b.parts.get(joined["by"])
                near = b.reach(cell.plus + cell.minus, channels=False, diodes=False)
                if by is None or not by.in_bom or not set(by.pins.values()) & set(near):
                    self.fail(
                        f"{FILE}: cells: {ref}: joined names {joined['by']}, which is not fitted in the "
                        "cell's path",
                        "reverse",
                        "name the part that blocks a reversed cell",
                    )
                continue
            if (
                KEYED.match(shape)
                or SOLDERED.search(shape)
                or (b.is_pad(ref) and not shape.startswith("Battery:"))
            ):
                continue
            if how == "keyed" and re.search(r"PinHeader|PinSocket|TerminalBlock", shape):
                self.fail(
                    f"{FILE} says {ref} is keyed, and its footprint {shape} mates both ways",
                    "reverse",
                    "take a keyed connector, or block a reversed cell with a FET "
                    "(TI SLVA139, figure 3, page 2)",
                )
                continue
            if how == "soldered" and re.search(r"(?i)holder|clip", shape):
                self.fail(
                    f"{FILE} says {ref} is soldered, and its footprint {shape} is a holder",
                    "reverse",
                    "block a reversed cell with a FET (TI SLVA139, figure 3, page 2)",
                )
                continue
            if how or self._blocked(cell):
                continue
            if shape.startswith("Battery:") or part.symbol.startswith("Device:Battery"):
                self.open(
                    f"{ref} ({shape or 'no footprint'}): no diode or transistor blocks a cell put in the "
                    "wrong way round, and a footprint does not say whether the holder takes it",
                    "reverse",
                    "block it (TI SLVA139, figures 1 to 3, pages 1 and 2), or state how from the holder's "
                    f"drawing in {FILE}, cells, {ref}, joined",
                )
                continue
            self.fail(
                f"{ref} ({shape or 'no footprint'}): a cell joined the wrong way round reaches the board: "
                "the part is not a keyed connector and no diode or transistor blocks it",
                "reverse",
                "take a keyed connector (JST PH), add a P-channel FET in series (drain to the cell, gate to "
                f"GND), or state how the cell is joined in {FILE}, cells, {ref}, joined",
            )

    def _blocked(self, cell: Cell) -> bool:
        """A diode or a transistor in series that a reversed cell does not turn on."""
        b = self.b
        for side, far, is_plus in ((cell.plus, cell.minus, True), (cell.minus, cell.plus, False)):
            near = b.reach(side, set(far), channels=False, diodes=False)
            if b.loads(near, cell, set()):
                continue
            blocks, passes = 0, 0
            for _, anode, cathode in b.diodes:
                if (anode in near) != (cathode in near):
                    good = (anode in near) == is_plus
                    blocks, passes = (
                        blocks + good,
                        passes + (not good and cathode not in far and anode not in far),
                    )
            for _, gate, drain, source, sort in b.fets:
                if (drain in near) == (source in near):
                    continue
                tied = set(b.reach([gate], channels=False, diodes=False)) & set(b.reach(far, channels=False))
                good = sort == ("p" if is_plus else "n") and drain in near and bool(tied)
                blocks, passes = blocks + good, passes + (not good)
            if blocks and not passes:
                return True
        return False

    def _backfeed(self, cell: Cell) -> None:
        """A path from another supply into the cell that no charger controls."""
        b = self.b
        own = {
            f[0]
            for f in b.fets
            for r in self.protectors
            if f[1]
            in b.reach(
                [n for n in (b.pin_net(r, "DOUT", "DO", "OD"), b.pin_net(r, "COUT", "CO", "OC")) if n],
                set(cell.plus + cell.minus),
                channels=False,
                diodes=False,
            )
        }
        came = {n: ("", "") for n in cell.plus}
        queue = list(cell.plus)
        while queue:
            here = queue.pop(0)
            steps = list(b.links.get(here, ())) + [(a, r) for r, a, k in b.diodes if k == here]
            for ref, gate, drain, source, sort in b.fets:
                if here not in (drain, source):
                    continue
                there = source if here == drain else drain
                into = (here == source) if sort == "p" else (here == drain) if sort == "n" else True
                if ref in own or into or self._by_firmware(gate):
                    steps.append((there, ref))
            for there, ref in steps:
                if (
                    there not in came
                    and there not in cell.minus
                    and not GROUND.fullmatch(there.split("/")[-1])
                ):
                    came[there] = (here, ref)
                    queue.append(there)
        kind = "primary" if cell.chemistry != ION else "backfeed"
        mine = {r for r, _ in cell.pins}
        for net in came:
            for node in b.nets.get(net, ()):
                if node.ref in mine or node.ref in self.protectors:
                    continue
                why = self._feeds(node, net, came)
                if why == "ask":
                    self._ask_output(cell, node, net)
                elif why:
                    self.fail(
                        f"{node.ref} pin {node.pin} ({why}) on {net} feeds the cell on {cell.ref}"
                        f"{b.way(came, net)}, with no charger between",
                        kind,
                        "put a charger, or a diode that points away from the cell, in that path",
                    )

    def _by_firmware(self, gate: str) -> bool:
        """A transistor's gate a part's output drives that is neither a charger nor a protector. A gate
        that sits on a connector's own pin is that supply's to hold (the load-sharing transistor beside a
        charger, off while the supply is there): a pin that reads the same supply through a resistor does
        not drive it."""
        if any(self.b.is_joint(node.ref) for node in self.b.nets.get(gate, ())):
            return False
        for net in self.b.reach([gate], channels=False, diodes=False):
            if GROUND.fullmatch(net.split("/")[-1]):
                continue
            for node in self.b.nets.get(net, ()):
                if node.ref in self.chargers or node.ref in self.protectors or self.b.is_joint(node.ref):
                    continue
                if len(self.b.parts[node.ref].pins) > 3 and node.kind in (
                    "output",
                    "bidirectional",
                    "tri_state",
                ):  # noqa: PLR2004
                    return True
        return False

    def _feeds(self, node, net: str, came: dict) -> str:
        """What a pin on the cell's side gives it: '' nothing, `ask` when only the project knows."""
        b, ref = self.b, node.ref
        if ref in self.chargers:
            return ""
        part, name = b.parts[ref], b.called(ref, node.pin)
        if b.is_joint(ref):
            if b.is_pad(ref) or any(ref in (r for r, _ in c.pins) for c in self.cells):
                return ""
            said = f"{part.symbol} {part.footprint} {part.value}"
            if POWER_JOINT.search(said) or SUPPLY_NET.fullmatch(net.split("/")[-1]):
                return "a supply's connector"
            return "" if ref in self.stated["outputs"] else "ask"
        if node.kind == "power_out":
            return f"{part.value}'s output {name}"
        if name in ("SW", "LX", "PH"):
            sense = b.pin_net(ref, "FB", "VFB", "ADJ", "VOUT")
            if sense and sense in b.reach([n for n in came], channels=False, diodes=False):
                supply = b.pin_net(ref, "VIN", "IN", "VCC", "PVIN")
                if supply and supply not in came:
                    return f"{part.value}'s switching output"
        return ""

    def _ask_output(self, cell: Cell, node, net: str) -> None:
        text = (
            f"{node.ref} pin {node.pin} is on {net}, the cell's own net, and nothing says that no supply is "
            "joined there"
        )
        if not any(f.text.startswith(f"{node.ref} pin") for f in self.out):
            self.open(text, "backfeed", f"say what is joined at {node.ref} in {FILE}, outputs")

    # ---- the charger

    def _charge(self, cell: Cell, guard: dict | None) -> None:
        b = self.b
        plus = set(b.reach(cell.plus, set(cell.minus)))
        for ref, entry in sorted(self.chargers.items()):
            if not set(self._cell_pins(ref, "charges")) & plus:
                continue
            name = f"{ref} ({b.parts[ref].value})"
            if cell.chemistry == "lithium primary":
                self.fail(
                    f"{name} charges the cell on {cell.ref}, which is a primary cell",
                    "primary",
                    "take a rechargeable cell or take the charger out",
                )
                continue
            if cell.chemistry != ION:
                continue
            volts, amps, document = self._gives(ref, entry, name)
            self._most(cell, name, "volts", "charge_volts", "V", volts, document)
            self._most(cell, name, "amps", "charge_amps", "A", amps, document)
            self._by_host(cell, ref, entry, name, guard, document)
            self._warm(cell, ref, entry, name)

    def _gives(self, ref: str, entry: dict, name: str) -> tuple[float | None, float | None, str]:
        """The greatest voltage and current a charger gives as the board sets it, and the document."""
        said = self.stated["chargers"].get(ref)
        if said:
            return said["volts"], said["amps"], said["source"]["document"]
        if not entry:
            self.open(
                f"{name}: nothing states the voltage and the current it charges with",
                "charger",
                f"write them from its datasheet in {FILE}, chargers, {ref}",
            )
            return None, None, ""
        doc = self.rules["documents"][entry["document"]]
        document = f"{doc['number']}, {entry['where']}"
        volts, amps = entry.get("volts"), entry.get("amps")
        if "variants" in entry:
            got = re.search(entry["variant"], self.b.text(ref), re.I)
            volts = entry["variants"][got[1]] if got else None
            if volts is None:
                self.open(
                    f"{name}: its part number does not say which regulation voltage it has [{document}]",
                    "charger",
                    "write the whole part number in parts.csv",
                )
        if "program" in entry:
            amps = self._programmed(ref, entry["program"], name)
        return volts, amps, document

    def _programmed(self, ref: str, program: dict, name: str) -> float | None:
        """The current a resistor from the program pin to ground sets, at the most the datasheet gives."""
        b, net = self.b, self.b.pin_net(ref, program["pin"])
        others = [n for n in b.nets.get(net or "", ()) if n.ref != ref]
        ohms = [ratings.part_value(b.parts[n.ref].value) for n in others]
        if len(others) != 1 or not ohms[0] or not re.match(r"R\d|RV", others[0].ref):
            at = ", ".join(sorted({n.ref for n in others})) or "nothing"
            self.open(
                f"{name}: {program['pin']} on {net or 'no net'} holds {at}, not 1 resistor with a value, so "
                "its charge current is not read",
                "charger",
                f"set the current with 1 resistor, or state it in {FILE}, chargers, {ref}",
            )
            return None
        row = next((k for most, k in program["rows"] if ohms[0] <= most), None)
        return row / ohms[0] if row else 0.0

    def _most(self, cell, name, what, key, unit, given, document) -> None:  # noqa: PLR0913
        if given is None:
            return
        limit = cell.stated.get(key)
        if limit is None:
            self.open(
                f"{name} charges the cell on {cell.ref} with up to {given:.4g} {unit}, and {FILE} states no "
                f"`{key}` for the cell",
                "charger",
                f"write the cell's limit from its datasheet in {FILE}, cells, {cell.ref}, {key}",
            )
        elif given > limit * (1 + 1e-9):
            fix = (
                "take a charger with a lower regulation voltage"
                if what == "volts"
                else "set a lower charge current"
            )
            self.fail(
                f"{name} gives up to {given:.4g} {unit} and the cell on {cell.ref} takes {limit:g} {unit} "
                f"({cell.stated['source']['document']}) [{document}]",
                "tolerance",
                fix,
            )

    def _by_host(self, cell, ref, entry, name, guard, document) -> None:  # noqa: PLR0913
        """A charger whose registers firmware writes: its greatest setting, against hardware alone."""
        said = self.stated["chargers"].get(ref, {})
        most = (
            {"volts": said.get("firmware_volts"), "amps": said.get("firmware_amps")}
            if said
            else entry.get("firmware", {})
        )
        volts, amps = most.get("volts"), most.get("amps")
        limit = cell.stated.get("charge_volts")
        if volts and limit and volts > limit and not (guard or {}).get("volts"):
            self.fail(
                f"firmware can set {name} to {volts:.4g} V, the cell on {cell.ref} takes {limit:g} V, and no "
                f"hardware stops the charge above it [{document}]",
                "hardware",
                "add a protector whose overcharge threshold holds the cell's limit",
            )
        limit, trip = cell.stated.get("charge_amps"), (guard or {}).get("charge_amps")
        if amps and limit and amps > limit and not (trip and trip <= limit):
            self.open(
                f"firmware can set {name} to {amps:.4g} A, the cell on {cell.ref} takes {limit:g} A, and "
                f"nothing states a hardware limit of the charge current at or under it [{document}]",
                "hardware",
                f"state the pack's over_charge_amps in {FILE}, or take a charger set by a resistor",
            )

    def _warm(self, cell: Cell, ref: str, entry: dict, name: str) -> None:
        """The charger's temperature sense, where the cell's maker asks for one."""
        b, asked = self.b, cell.stated.get("thermistor")
        if asked == "not asked":
            return
        if asked is None:
            self.open(
                f"{name}: {FILE} does not say whether the maker of the cell on {cell.ref} asks for a "
                "temperature sense in charge",
                "temperature",
                f"write thermistor, `asked` or `not asked`, in {FILE}, cells, {cell.ref}",
            )
            return
        names = (
            [entry["thermistor"]]
            if entry.get("thermistor")
            else []
            if entry
            else ["TS", "NTC", "THERM", "TEMP"]
        )
        net = b.pin_net(ref, *names) if names else None
        if net is None:
            self.fail(
                f"{name} has no temperature input, and the maker of the cell on {cell.ref} asks for one",
                "temperature",
                "take a charger with a thermistor input",
            )
            return
        came = b.reach([net], {n for n in b.nets if GROUND.fullmatch(n.split("/")[-1])}, channels=False)
        for there in came:
            for node in b.nets.get(there, ()):
                part = b.parts[node.ref]
                if re.search(
                    r"(?i)thermistor|\bNTC", f"{part.symbol} {part.value} {b.words.get(node.ref, '')}"
                ):
                    return
                if re.fullmatch(r"(?:TH|RT|NTC)\d+", node.ref):
                    return
                if node.ref in {r for r, _ in cell.pins} and there not in cell.plus + cell.minus:
                    return
        self.fail(
            f"{name}: its temperature input is on {net}, which reaches no thermistor: the charge is not "
            "stopped by heat or cold",
            "temperature",
            "join the pack's NTC, or an NTC on the cell, to it",
        )

    def _parallel(self) -> None:
        for i, one in enumerate(self.cells):
            for two in self.cells[i + 1 :]:
                b = self.b
                if set(b.reach(one.plus, set(one.minus), channels=False, diodes=False)) & set(
                    two.plus
                ) and set(b.reach(one.minus, set(one.plus), channels=False, diodes=False)) & set(two.minus):
                    self.fail(
                        f"{one.ref} and {two.ref} are 2 cells in parallel on {', '.join(one.plus)} with no "
                        "blocking diode in either",
                        "parallel",
                        "put a diode or a protector in series with each",
                    )


# ---------------------------------------------------------------- the gate


def library_words(xml: str) -> dict[str, str]:
    """Each part's library description and keywords, which say `N-Channel` or `battery charger`."""
    out = {}
    for comp in ET.fromstring(xml).iter("comp"):
        source = comp.find("libsource")
        words = [source.get("description", "")] if source is not None else []
        words += [p.get("value", "") for p in comp.findall("property") if p.get("name") == "ki_keywords"]
        out[comp.get("ref", "")] = " ".join(words)
    return out


def sourced_nets(folder: Path) -> dict[str, str]:
    """The nets whose span in ratings.json comes from a cell, by the words of its source."""
    try:
        nets = json.loads((folder / "ratings.json").read_text(encoding="utf-8")).get("nets", {})
        return {
            n: v["source"]
            for n, v in nets.items()
            if re.search(r"(?i)\blithium|\bli-?(?:ion|po)\b|\b\d ?S\b.*cell", str(v.get("source", "")))
            and max(map(abs, v.get("volts", [0]))) >= 1
        }
    except (OSError, ValueError, AttributeError, KeyError, TypeError):
        return {}


def judge(
    net: ratings.Netlist,
    words: dict[str, str],
    mpns: dict[str, str],
    stated: dict,
    extra: dict[str, str] | None = None,
    elsewhere: frozenset[str] = frozenset(),
) -> tuple[list[Cell], list[Finding]]:
    rules = json.loads(RULES.read_text(encoding="utf-8"))
    check = Check(Board(net, words, mpns), stated, rules, extra or {})
    check.elsewhere = elsewhere
    check.judge()
    return check.cells, check.out


def judged_cells(
    net: ratings.Netlist, words: dict[str, str], mpns: dict[str, str], stated: dict, extra: dict | None = None
) -> dict[str, dict]:
    """The cells this check judges, with no finding made: {the part a cell is joined at: {"plus": its plus
    nets, "volts": the greatest voltage stated for the battery, or None, "interrupter": whether the cell's
    interrupter is this check's}}. input-protection leaves a reversed cell of each to this check, and the
    over-current rule where `interrupter` is true (powerentry.judge): this check holds it (`_short`), or
    asks for none on a primary button cell. A cell of another chemistry is held to no interrupter here,
    and input-protection asks for its fuse."""
    check = Check(Board(net, words, mpns), stated, json.loads(RULES.read_text(encoding="utf-8")), extra or {})
    check.find()
    out = {}
    for cell in check.cells:
        span = cell.stated.get("volts")
        mine = cell.chemistry != "other"
        out[cell.ref] = {"plus": list(cell.plus), "volts": max(span) if span else None, "interrupter": mine}
    return out


def fed_elsewhere(folder: Path) -> frozenset[str]:
    """The connectors that input-protection's part of power.json says a board, an adapter, a vehicle or a
    cable feeds: no cell is joined there, and this check does not ask a 2nd time. input-protection holds
    its own part to the board."""
    entries = powerfile.read(folder).get("input-protection", {}).get("entries", {})
    if not isinstance(entries, dict):
        return frozenset()
    return frozenset(
        ref for ref, raw in entries.items() if isinstance(raw, dict) and raw.get("from") not in (None, "cell")
    )


def asked(project) -> bool:
    """Whether a sheet of the project, or power.json, says a word of a cell: no netlist is made else."""
    try:
        if CHECK in powerfile.read(project.dir):
            return True
    except ValueError:  # a file that is not read is the gate's line; `gate` says it too when asked alone
        return True
    return any(
        SCREEN.search(p.read_text(encoding="utf-8", errors="replace"))
        for p in project.dir.rglob("*.kicad_sch")
    ) or bool(sourced_nets(project.dir))


def gate(project, out: Path, strict: bool, cli) -> dict:
    """The check's part of the ERC gate: {summary, failures, warnings, red, cells}."""
    if not asked(project):
        return {"summary": "", "failures": [], "warnings": [], "red": False, "cells": []}
    folder = out / "power"  # the 1 netlist of the ERC gate's checks (powerfile.netlist)
    cells: list[Cell] = []
    try:
        stated = read_stated(project.dir / powerfile.FILE)
        text, stderr = powerfile.netlist(project, folder, cli)
        if text is None:
            found = [
                Finding("fail", f"kicad-cli wrote no netlist, so no cell is judged: {stderr.strip()[-200:]}")
            ]
        else:
            net = ratings.read_netlist(text)
            table = project.dir / "parts.csv"
            rows = ratings.parts_rows([table], cli) if table.is_file() else []
            mpns = ratings.part_numbers(net, rows)
            fed = fed_elsewhere(project.dir)
            cells, found = judge(net, library_words(text), mpns, stated, sourced_nets(project.dir), fed)
    except (ratings.Refusal, ValueError) as exc:
        found = [Finding("fail", str(exc))]
    fails = [f"{CHECK}: {f.text}" for f in found if f.kind == "fail"]
    left = [f"{CHECK}: not judged: {f.text}" for f in found if f.kind != "fail"]
    return {
        "summary": f"{CHECK}: {len(cells)} cell(s), {len(fails)} fail, {len(left)} not judged"
        if found
        else "",
        "failures": fails + (left if strict else []),
        "warnings": [] if strict else left,
        "red": bool(fails or (strict and left)),
        "cells": [c.ref for c in cells],
    }
