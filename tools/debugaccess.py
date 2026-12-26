#!/usr/bin/env python3
"""debugaccess — can the built board be programmed, debugged and probed (check `debug-access`)?

The DRC gate's part (tools/workcenter), read from the files the project already has: each pad's net, layer,
place and solder mask from the .kicad_pcb, each pin's name and type from the .kicad_sch beside it.

    way in   each programmable part has 1 whole way in: every signal its maker's document names (SWD: SWDIO,
             SWCLK, reset, ground and the target's supply; a bootloader: its UART or USB and the boot pin)
             ends at a connector's pad or a bare test pad
    load     no signal of that way is tied to a supply or to another signal, driven by another part's output,
             or loaded with a capacitor, a diode or a pull resistor its document rules out
    probe    each supply net and the ground has 1 place a probe reaches: a test pad, a connector, a plated
             hole, a 2-pin part's pad or a leg of a leaded package, not covered by the solder mask or a part

A part is found by its name or by its pins' names, whatever library it is from; one marked DNP or left out of
the BOM is judged like any other. The families, their ways in and each limit with its document stand in
rules/debug-access.json. Way in goes through what stands in series: a resistor, a ferrite, an inductor, a
bridged jumper, a line filter, a protection array's 2 pads of 1 name; not through a part marked DNP.

What the files cannot say, the project says once in `pins.json` beside the board, under "debug-access"
(tools/pinsfile.py):

    {"debug-access": {
       "pins": {"U7": {"document": "<maker's document, page>", "signals": {"SWDIO": "14", "GND": "3"}}},
       "host": {"U3": {"part": "U1", "why": "<the firmware that hands the program on>"}},
       "not_programmable": {"U4": "<what it is, and where its document says so>"},
       "through": {"U9": "<why its path is closed with no firmware running>"},
       "probe": ["SPI_CLK"]}}

A part that looks programmable and is of no known family, and a folder firmware/ with no programmable part on
the board, are `not judged`: a warning, and a failure under --strict. Standard library only.
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from collections import defaultdict
from dataclasses import dataclass, field
from pathlib import Path

import kicadgen
import legend
import pinsfile
from kicadgen import atoms, child, children

ROOT = Path(__file__).resolve().parent.parent
RULES = ROOT / "rules" / "debug-access.json"
INDEX = ROOT / "rules" / "references" / "index.json"
STATED = pinsfile.label("debug-access")  # the place of what the project states, as a line names it
KEYS = ("pins", "host", "not_programmable", "through", "probe")
GROUND = re.compile(r"[ADPS]?GND[A-Z0-9_]*|V_?SS[A-Z0-9_]*|[AD]V_?SS")
SUPPLY = re.compile(r"(A|D|IO|QSPI_IO|Q)?V_?(DD|CC)(_?IO\d?)?(\(.*\))?|VDDIN|VDD3P3(_CPU)?|\+?3V3")
# A switching regulator's switch node is typed power_out and is no supply: a probe is not asked on it.
SWITCHES = re.compile(r"(P|V)?SW(ITCH)?\d*|LX\d*|L\d|PH(ASE)?\d*|(C?B(OO)?ST|BOOT|HB|BTST)\d*")
# Packages whose pads lie under the body, where no probe reaches them.
LEADLESS = re.compile(r"BGA|[QD]FN|LGA|CSP|[WVXU]?SON[-_]|MLF|MLP|LCC|Module|MINI|WROOM|WROVER", re.I)
# A part these name is what they say, whatever its reference: a resistor called J2 is no connector.
DISCRETE = re.compile(
    r"Device:|Diode:|(Resistor|Capacitor|Inductor|Ferrite|Diode|LED|Crystal|Oscillator)_|.*(Crystal|XTAL|Resonator)",
    re.I,
)
PRE = "debug-access"


class Refusal(ValueError):
    """A file the check cannot read: the line names the file and why."""


# ---------------------------------------------------------------- the board and the schematic


@dataclass
class Pad:
    number: str
    net: str
    x: float
    y: float
    sides: tuple[str, ...]  # the faces its solder mask opening is on
    through: bool


@dataclass
class Part:
    ref: str
    value: str = ""
    footprint: str = ""
    symbol: str = ""
    names: str = ""  # its value, symbol, footprint and part-number fields, in capitals
    side: str = "F"
    dnp: bool = False
    pads: list[Pad] = field(default_factory=list)
    pins: dict[str, tuple[str, str]] = field(default_factory=dict)  # pad number -> (name, type)
    takes: dict | None = None  # the family of rules/debug-access.json it is of

    @property
    def kind(self) -> str:
        """connector, testpoint, switch, jumper, bridge, C, R, L, D, filter, guard or other."""
        if self.takes:
            return "other"  # a microcontroller named J1 is no connector
        sym, fp = self.symbol, self.footprint
        lib = fp.partition(":")[0]
        called = "" if DISCRETE.match(sym) or DISCRETE.match(fp) else self.ref
        if sym.startswith("Connector:TestPoint") or "TestPoint" in fp or re.match(r"TP\d", called):
            return "testpoint"
        if sym.startswith("Jumper:") or "SolderJumper" in fp:
            return "bridge" if "Bridged" in sym + fp else "jumper"
        if (
            sym.startswith("Connector")
            or lib.startswith("Connector")
            or re.match(r"(J|P|CN|X|CON)\d", called)
        ):
            return "connector"
        if sym.startswith("Switch:") or lib.startswith("Button_Switch") or re.match(r"SW\d", self.ref):
            return "switch"
        if re.search(r"Choke|CommonMode", sym + fp):
            return "filter"
        if re.match(r"Power_Protection:", sym) or re.search(r"USBLC|TPD\dE|ESDA|PRTR", self.names):
            return "guard"
        for kind, symbols, libs, refs in (
            ("C", r"Device:C(_|$)", "Capacitor_", r"C\d"),
            ("R", r"Device:R(_|$)", "Resistor_", r"R\d"),
            ("L", r"Device:(L|Ferrite)", "Inductor_|Ferrite", r"(L|FB)\d"),
            ("D", r"Device:(D|LED)|Diode:", "Diode_|LED_", r"(D|LED)\d"),
        ):
            if re.match(symbols, sym) or re.match(libs, lib) or (not sym and re.match(refs, self.ref)):
                return kind
        return next(
            (
                k
                for k, r in (("C", r"C\d"), ("R", r"R\d"), ("L", r"(L|FB)\d"), ("D", r"D\d"))
                if len(self.nets) == 2 and re.match(r, self.ref)
            ),
            "other",
        )

    @property
    def nets(self) -> list[str]:
        return list(dict.fromkeys(p.net for p in self.pads if p.net))

    def words(self, number: str) -> list[str]:
        return words(self.pins.get(number, ("", ""))[0])

    def pads_named(self, pattern: str, whole: bool = False) -> list[Pad]:
        rx = re.compile(pattern)
        out = []
        for p in self.pads:
            w = self.words(p.number)
            if (not whole or len(w) == 1) and any(rx.fullmatch(x) for x in w):
                out.append(p)
        return out


def words(name: str) -> list[str]:
    """The words of a pin's name in capitals: `PA13-JTMS_SWDIO/X` is PA13, JTMS_SWDIO and X."""
    name = re.sub(
        r"~\{([^}]*)\}|[_^]\{([^}]*)\}", lambda m: m.group(1) or m.group(2), name.replace("{slash}", "/")
    )
    split = re.split(r"[/()\s]+|(?<=\w)-(?=\w)", name.upper().strip("~"))
    return [w for w in split if w]


def _props(node: list) -> dict[str, str]:
    return {str(p[1]): str(p[2]) for p in children(node, "property") if len(p) > 2}


def read_schematic(sch: Path | None) -> dict[str, dict]:
    """Each part of the schematic and its sheets: its symbol, its fields and its pins' names and types."""
    parts: dict[str, dict] = {}
    todo, done = [sch] if sch else [], set()
    while todo:
        path = todo.pop()
        if path in done:
            continue
        done.add(path)
        try:
            root = kicadgen.parse(path.read_text(encoding="utf-8"))
        except (OSError, UnicodeDecodeError, ValueError) as exc:
            raise Refusal(f"{path}: {exc}") from exc
        pins: dict[str, dict[str, tuple[str, str]]] = {}
        for lib in children(child(root, "lib_symbols") or ["lib_symbols"], "symbol"):
            of = pins.setdefault(str(lib[1]), {})
            for unit in [lib, *children(lib, "symbol")]:
                for pin in children(unit, "pin"):
                    name, number = child(pin, "name"), child(pin, "number")
                    of[str(number[1]) if number else ""] = (str(name[1]) if name else "", str(pin[1]))
        for sym in children(root, "symbol"):
            props = _props(sym)
            lib_id = str((child(sym, "lib_id") or ["", ""])[1])
            lib_name = child(sym, "lib_name")
            refs = {props.get("Reference", "")}
            for project in children(child(sym, "instances") or ["instances"], "project"):
                for at in children(project, "path"):
                    if child(at, "reference"):
                        refs.add(str(child(at, "reference")[1]))
            dnp = child(sym, "dnp")
            for ref in refs - {""}:
                parts[ref] = {
                    "symbol": lib_id,
                    "fields": props,
                    "pins": pins.get(str(lib_name[1]) if lib_name else lib_id, {}),
                    "dnp": bool(dnp) and str(dnp[1]) == "yes",
                }
        for sheet in children(root, "sheet"):
            name = _props(sheet).get("Sheetfile") or _props(sheet).get("Sheet file")
            if name and (path.parent / name).is_file():
                todo.append(path.parent / name)
    return parts


def read_parts(root: list, drawn: dict[str, dict]) -> dict[str, Part]:
    parts: dict[str, Part] = {}
    for i, node in enumerate(children(root, "footprint")):
        props = _props(node)
        ref = props.get("Reference") or f"footprint {i + 1}"
        at = [float(a) for a in atoms(child(node, "at") or ["at", 0, 0])]
        attr = [str(a) for a in atoms(child(node, "attr") or ["attr"])]
        sch = drawn.get(ref, {})
        part = Part(ref, props.get("Value", ""), str(node[1]), sch.get("symbol", ""))
        part.side = "B" if str((child(node, "layer") or ["", "F.Cu"])[1]).startswith("B.") else "F"
        part.dnp = "dnp" in attr or bool(sch.get("dnp"))
        part.pins = dict(sch.get("pins", {}))
        fields = {**props, **sch.get("fields", {})}
        named = [v for k, v in fields.items() if k in ("Value", "MPN", "Footprint") or "part" in k.lower()]
        part.names = " ".join([part.symbol, part.footprint, part.value, *named]).upper()
        for pad in children(node, "pad"):
            pat = [float(a) for a in atoms(child(pad, "at") or ["at", 0, 0])]
            x, y = legend.to_board(at[0], at[1], at[2] if len(at) > 2 else 0.0, pat[0], pat[1])
            layers = [str(a) for a in atoms(child(pad, "layers") or ["layers"])]
            net = [str(a) for a in atoms(child(pad, "net") or ["net", ""])][-1]
            number = str(pad[1])
            fn, typ = child(pad, "pinfunction"), child(pad, "pintype")
            if fn and number not in part.pins:
                part.pins[number] = (str(fn[1]), str(typ[1]).partition("+")[0] if typ else "")
            sides = tuple(s for s in "FB" if f"{s}.Mask" in layers or "*.Mask" in layers)
            copper = any(a.endswith(".Cu") for a in layers)
            through = str(pad[2]) in ("thru_hole", "np_thru_hole")
            if copper:
                sides = tuple(s for s in sides if through or f"{s}.Cu" in layers or "*.Cu" in layers)
                part.pads.append(Pad(number, net, x, y, sides, through))
        parts[ref] = part
    return parts


# ---------------------------------------------------------------- the nets


@dataclass
class Reach:
    part: Part
    pad: Pad
    series: list[Part]


def ohms(value: str) -> float | None:
    """A resistor's value as text, in ohm; None where it is none (`100n`, `5m`, `DNP`)."""
    m = re.match(r"(\d+(?:\.\d+)?)(?:\s*([RrkKM])(\d*))?\s*(?:[Oo]hms?|Ω)?(?=$|[\s,/;%])", value.strip())
    if not m:
        return None
    whole, unit, rest = m.groups()
    return float(f"{whole}.{rest}" if rest else whole) * {"K": 1e3, "M": 1e6}.get((unit or "").upper(), 1.0)


def farads(value: str) -> float | None:
    m = re.match(r"(\d+(?:\.\d+)?)\s*([pnuµμ])(\d*)\s*F?", value.strip())
    if not m:
        return None
    whole, unit, rest = m.groups()
    return float(f"{whole}.{rest}" if rest else whole) * {"p": 1e-12, "n": 1e-9}.get(unit, 1e-6)


class Board:
    def __init__(self, parts: dict[str, Part], bodies: list, through: dict[str, str]):
        self.parts = parts
        self.bodies = bodies
        self.through = through
        self.on: dict[str, list[tuple[Part, Pad]]] = defaultdict(list)
        self.ground: set[str] = set()
        self.supplies: dict[str, str] = {}  # a supply net -> the pin that makes it one
        for part in parts.values():
            for pad in part.pads:
                if pad.net:
                    self.on[pad.net].append((part, pad))
        for part in parts.values():
            if part.kind in ("connector", "testpoint", "C", "R", "L", "D"):
                continue
            for pad in part.pads:
                name, typ = part.pins.get(pad.number, ("", ""))
                if not is_net(pad.net) or typ not in ("power_in", "power_out"):
                    continue
                if any(SWITCHES.fullmatch(w) for w in words(name)):
                    continue
                if any(GROUND.fullmatch(w) for w in words(name)):
                    self.ground.add(pad.net)
                else:
                    self.supplies.setdefault(pad.net, f"{part.ref} pin {pad.number} ({name})")
        for net in self.on:
            if GROUND.fullmatch(net.rpartition("/")[2].upper()):
                self.ground.add(net)
        for net in self.ground:
            self.supplies.pop(net, None)

    def rail(self, net: str) -> bool:
        return net in self.ground or net in self.supplies

    def covered(self, part: Part, pad: Pad) -> str:
        """Why no probe reaches this pad, or nothing where one does."""
        if not pad.sides:
            return "the solder mask covers it on both faces"
        why = ""
        for side in pad.sides:
            box = (pad.x - 0.01, pad.y - 0.01, pad.x + 0.01, pad.y + 0.01)
            over = next(
                (
                    b.ref
                    for b in self.bodies
                    if b.side == side and b.ref != part.ref and self.fitted(b.ref) and legend.under(box, b)
                ),
                None,
            )
            if over is None:
                return ""
            why = f"it lies under {over}"
        return why

    def fitted(self, ref: str) -> bool:
        """A body that hides copper: not a DNP part's, a test pad's or a mounting hole's."""
        part = self.parts.get(ref)
        return part is not None and not part.dnp and part.kind != "testpoint" and bool(part.pads)

    def joined(self, part: Part, pad: Pad) -> list[str]:
        """The nets a signal goes on to through this part, in series."""
        if part.dnp:
            return []
        others = [n for n in part.nets if n != pad.net]
        if part.ref in self.through or part.kind == "filter":
            return others
        if part.kind in ("R", "L", "bridge") and len(others) == 1:
            return others
        if part.kind == "guard":
            name = part.pins.get(pad.number, ("", ""))[0]
            return [
                p.net
                for p in part.pads
                if name and p.net in others and part.pins.get(p.number, ("",))[0] == name
            ]
        return []

    def walk(self, net: str) -> dict[str, list[Part]]:
        """Every net a signal reaches without crossing a supply, each with the parts in series to it."""
        seen: dict[str, list[Part]] = {net: []}
        todo = [net]
        while todo:
            here = todo.pop(0)
            for part, pad in self.on[here]:
                for there in self.joined(part, pad):
                    if there not in seen and is_net(there) and not self.rail(there):
                        seen[there] = [*seen[here], part]
                        todo.append(there)
        return seen

    def reach(self, net: str, control: bool = False) -> tuple[Reach | None, str]:
        """The nearest place a tool gets on this signal, or why the one that is there cannot be used.
        `control`: a switch or a jumper does too, as for a boot pin."""
        why = ""
        for there, series in sorted(self.walk(net).items(), key=lambda kv: len(kv[1])):
            for part, pad in self.on[there]:
                if part.kind == "connector" and not part.dnp:
                    return Reach(part, pad, series), ""
                if control and part.kind in ("switch", "jumper") and (part.kind == "jumper" or not part.dnp):
                    return Reach(part, pad, series), ""
                if part.kind in ("testpoint", "connector"):
                    hidden = self.covered(part, pad)
                    if not hidden:
                        return Reach(part, pad, series), ""
                    why = (
                        f"{part.ref} pad {pad.number} at ({pad.x:.2f}, {pad.y:.2f}) mm is no way on: {hidden}"
                    )
        return None, why

    def rail_access(self, net: str, tool: bool) -> bool:
        """Whether a supply net or the ground is reached: for a tool's own wire (`tool`) at a connector, a
        test pad or a plated hole; for a probe also at a 2-pin part's pad and at a leaded package's leg."""
        for part, pad in self.on[net]:
            if part.kind == "connector" and not part.dnp:
                return True
            loose = part.kind == "testpoint" or pad.through
            if not tool:
                loose = loose or len(part.pads) <= 2 or (part.pads and not LEADLESS.search(part.footprint))
            if loose and not self.covered(part, pad):
                return True
        return False


def is_net(net: str) -> bool:
    return bool(net) and not net.startswith("unconnected-(")


# ---------------------------------------------------------------- the rules and what the project states


def read_rules(path: Path = RULES) -> dict:
    data = json.loads(path.read_text(encoding="utf-8"))
    index = json.loads(INDEX.read_text(encoding="utf-8"))
    data["cite"] = {}
    for d in index["documents"]:
        if "url" in d:
            maker = "" if d["title"].startswith(d.get("maker", "")) else f"{d['maker']} "
            data["cite"][d["id"]] = f"{maker}{d['title']}, {d['url']}, read {d['read']}"
    return data


def read_stated(folder: Path) -> dict:
    """This check's part of pins.json; `folder` is the file's folder, or the file."""
    path = STATED
    try:
        data = pinsfile.section(folder, "debug-access")
    except ValueError as exc:
        raise Refusal(str(exc)) from exc
    if data is None:
        return {}
    if odd := [k for k in data if k not in KEYS]:
        raise Refusal(f"{path}: key {odd[0]!r}: the keys are {', '.join(KEYS)}")
    for key in KEYS[:-1]:
        if not isinstance(data.get(key, {}), dict):
            raise Refusal(f"{path}: {key}: an object of references is asked")
    probe = data.get("probe", [])
    if not isinstance(probe, list) or not all(isinstance(n, str) for n in probe):
        raise Refusal(f"{path}: probe: a list of net names is asked")
    for key in ("not_programmable", "through"):
        for ref, why in data.get(key, {}).items():
            if not isinstance(why, str) or not why.strip():
                raise Refusal(f"{path}: {key}.{ref}: say why, in words")
    for ref, host in data.get("host", {}).items():
        if not isinstance(host, dict) or not all(
            isinstance(host.get(k), str) and host[k].strip() for k in ("part", "why")
        ):
            raise Refusal(f'{path}: host.{ref}: {{"part": "<reference>", "why": "<words>"}} is asked')
    for ref, one in data.get("pins", {}).items():
        signals = one.get("signals") if isinstance(one, dict) else None
        ok = isinstance(signals, dict) and all(isinstance(v, str) for v in signals.values())
        if not ok or not isinstance(one.get("document"), str) or not one["document"].strip():
            raise Refusal(
                f'{path}: pins.{ref}: {{"document": "<document, page>", '
                f'"signals": {{"<signal>": "<pin>"}}}} is asked'
            )
        if len(signals) < 2 or not any(GROUND.fullmatch(s.upper()) for s in signals):
            raise Refusal(f"{path}: pins.{ref}: name the ground and each signal the tool needs")
    return data


def family_of(part: Part, rules: dict) -> dict | None:
    """The part's family: by its name first, then by its pins' names, so a new name does not hide it."""
    if part.kind == "testpoint" or part.symbol.startswith("Connector"):
        return None
    for fam in rules["families"]:
        if fam["names"] and re.search(fam["names"], part.names) and len(part.pads) > 2:
            return fam
    socket = part.kind == "connector"
    for fam in rules["families"]:
        if fam["pins"] and all(part.pads_named(p) for p in fam["pins"]):
            if socket and (fam["id"] == "arm-swd" or not fam.get("sure", True)):
                continue  # a debug header of the project's own library has the same names on its pins
            return fam
    return None


def looks_programmable(part: Part, rules: dict) -> str:
    look = rules["looks_programmable"]
    if part.kind not in ("other", "connector") or part.symbol.startswith("Connector") or len(part.pads) < 4:
        return ""
    if m := re.search(look["names"], part.names):
        return f"its name has {m.group(0)}"
    if part.kind == "connector" or re.search(look["not_these"], part.names):
        return ""
    ports = sorted({w for p in part.pads for w in part.words(p.number) if re.fullmatch(look["pins"], w)})
    return (
        f"{len(ports)} of its pins are named like a port ({', '.join(ports[:4])})"
        if len(ports) >= look["count"]
        else ""
    )


# ---------------------------------------------------------------- the judgement


@dataclass
class Try:
    way: dict
    fails: list[str] = field(default_factory=list)
    open: list[str] = field(default_factory=list)
    notes: list[str] = field(default_factory=list)
    lacks: int = 0  # its signals the part has no pin for


def _pin(part: Part, pad: Pad) -> str:
    name = part.pins.get(pad.number, ("", ""))[0]
    return (
        f"{part.ref} pin {pad.number}" + (f" ({name})" if name else "") + f" at ({pad.x:.2f}, {pad.y:.2f}) mm"
    )


def judge_signal(
    board: Board, part: Part, name: str, sig: dict, rules: dict, host: str
) -> tuple[list[str], list[str], list[str], str]:
    """1 signal of a way: (failures, not judged, notes, its net)."""
    pads = (
        part.pads_named(sig["pins"], sig.get("whole", False))
        if "pad" not in sig
        else [p for p in part.pads if p.number == sig["pad"]]
    )
    if not pads:
        if sig.get("optional"):
            return [], [], [], ""
        return [], [f"no pin of {part.ref} is named {name} (looked for {sig['pins']})"], [], ""
    joined = [p for p in pads if is_net(p.net)]
    if not joined:
        return [f"{name}, {_pin(part, pads[0])}, is not connected"], [], [], ""
    best = None
    for pad in joined:
        found = (*_signal(board, part, pad, name, sig, rules, host), pad.net)
        if best is None or len(found[0]) < len(best[0]):
            best = found
    return best


def _signal(board: Board, part: Part, pad: Pad, name: str, sig: dict, rules: dict, host: str):
    fails, unjudged, notes = [], [], []
    at = f"{name}, {_pin(part, pad)}, net {pad.net}"
    if board.rail(pad.net):
        what = "the ground" if pad.net in board.ground else "a supply"
        return [f"{at}, is tied to {what}: no tool can drive it"], [], []
    role = sig["role"]
    got, why = board.reach(pad.net, control=role == "boot")
    joins = [q for n in board.walk(pad.net) for q, _ in board.on[n]]
    if got is None and any(q.ref == host for q in joins):
        notes.append(f"{name} from {host}")
    elif got is None and (by := next((q.ref for q in joins if q is not part and q.takes), "")):
        unjudged.append(
            f"{at}, goes to {by} alone, whose firmware must hand the program on: say so in {STATED} "
            f'(`"host": {{"{part.ref}": {{"part": "{by}", "why": "<the firmware file and function>"}}}}`), '
            f"or bring it to {'a button or ' if role == 'boot' else 'a connector or '}a test pad"
        )
    elif got is None:
        ends = ", ".join(sorted({f"{p.ref}.{q.number}" for n in board.walk(pad.net) for p, q in board.on[n]}))
        fails.append(
            f"{at}, reaches no connector and no bare test pad"
            + (f" ({why})" if why else f" (it joins only {ends})")
        )
    else:
        notes.append(f"{name} at {got.part.ref}.{got.pad.number}")
        limit = rules["series"].get(role)
        for r in got.series:
            if r.kind != "R" or limit is None:
                continue
            value = ohms(r.value)
            cite = f"[{rules['cite'][limit['document']]}, {limit['where']}]"
            if value is None or value > limit["ohm"]:
                unjudged.append(
                    f"{at}, runs through {r.ref} ({r.value or 'no value'}) to {got.part.ref}: the document "
                    f"shows {limit['ohm']} ohm {cite}"
                )
    if role not in ("debug", "reset"):
        return fails, unjudged, notes
    path = board.walk(pad.net)
    caps = 0.0
    for net in path:
        for other, opad in board.on[net]:
            if other.dnp or other is part:
                continue
            far = [n for n in other.nets if n != net]
            there = f"{other.ref} ({other.value}) at ({opad.x:.2f}, {opad.y:.2f}) mm"
            most = sig.get("capacitor")
            if other.kind == "C" and most and any(map(board.rail, far)):
                cap, cite = most["farad"], f"[{rules['cite'][most['document']]}, {most['where']}]"
                size = farads(other.value)
                caps += size or 0.0
                if cap == 0 or caps > cap * (1 + 1e-9):
                    limit = "none is allowed" if cap == 0 else f"{cap * 1e9:g} nF at the most"
                    fails.append(f"{at}, is loaded by the capacitor {there}: {limit} {cite}")
                elif size is None:
                    unjudged.append(
                        f"{at}, is loaded by the capacitor {there}, whose value is not read: {cap * 1e9:g} "
                        f"nF at the most {cite}"
                    )
            bare = sig.get("bare")  # the document that rules out a diode and a pull resistor
            if bare and (other.kind == "D" or (other.kind == "R" and any(map(board.rail, far)))):
                what = "the diode" if other.kind == "D" else "the pull resistor"
                fails.append(
                    f"{at}, is loaded by {what} {there}: none is allowed "
                    f"[{rules['cite'][bare['document']]}, {bare['where']}]"
                )
            if (
                other.kind == "other"
                and net == pad.net
                and other.pins.get(opad.number, ("", ""))[1] in ("output", "power_out")
                and other.ref not in board.through
            ):
                d = rules["driven"]
                fails.append(
                    f"{at}, is driven by the output {_pin(other, opad)} with nothing in series "
                    f"[{rules['cite'][d['document']]}, {d['where']}]"
                )
    return fails, unjudged, notes


def try_way(board: Board, part: Part, way: dict, rules: dict, host: str) -> Try:
    out = Try(way)
    nets: dict[str, str] = {}
    for name, sig in way["signals"].items():
        out.lacks += "pad" not in sig and not sig.get("optional") and not part.pads_named(sig["pins"])
        fails, unjudged, notes, net = judge_signal(board, part, name, sig, rules, host)
        out.fails += fails
        out.open += unjudged
        out.notes += notes
        if net and net in nets.values() and not fails:
            other = next(k for k, v in nets.items() if v == net)
            out.fails.append(f"{name} and {other} of {part.ref} are on 1 net, {net}")
        if net:
            nets[name] = net
    ground = [p for p in part.pads if is_net(p.net) and p.net in board.ground]
    if not ground:
        out.fails.append(f"no pin of {part.ref} is on a ground net: the tool needs the ground")
    elif not any(board.rail_access(p.net, tool=True) for p in ground):
        out.fails.append(
            f"the ground, net {ground[0].net}, is on no connector, bare test pad or plated hole: the tool "
            "needs it"
        )
    if way["supply"]:
        fed = [
            p
            for p in part.pads
            if is_net(p.net)
            and p.net not in board.ground
            and any(SUPPLY.fullmatch(w) for w in part.words(p.number))
        ]
        fed = fed or [
            p
            for p in part.pads
            if p.net in board.supplies and part.pins.get(p.number, ("", ""))[1] == "power_in"
        ]
        if not fed:
            out.open.append(f"no supply pin of {part.ref} is found by its name")
        elif not any(board.rail_access(p.net, tool=True) for p in fed):
            p = fed[0]
            out.fails.append(
                f"the target's supply, {_pin(part, p)}, net {p.net}, is on no connector, bare test pad or "
                "plated hole: the tool reads its level there"
            )
    return out


FIX = (
    "Fix: bring each named net to a connector or a Connector:TestPoint in the design file, take off what "
    "loads it, then `workcenter design <file> --route`"
)


def judge_part(
    board: Board, part: Part, ways: list[dict], rules: dict, host: str = ""
) -> tuple[list[str], list[str], str]:
    """(failures, not judged, the way in that holds)."""
    tries = [try_way(board, part, w, rules, host) for w in ways]
    good = next((t for t in tries if not t.fails and not t.open), None)
    if good:
        return [], [], f"{part.ref} by {good.way['id']} ({', '.join(good.notes)})"
    # The way with the least to mend is named. One whose pins this part has not got says nothing of it.
    tries = [t for t in tries if not t.lacks] or tries
    best = min(tries, key=lambda t: (t.lacks, len(t.fails), len(t.open)))
    head = f"{PRE}: {part.ref} ({part.value or part.symbol}): {best.way['id']}: "
    others = [t.way["id"] for t in tries if t is not best]
    # A processor module whose own pins name a recovery or a boot mode, its debug port left open: the way in
    # it uses is not in its pins' names.
    spare = (part.takes or {}).get("other_way")
    unused = not any(is_net(p.net) for s in best.way["signals"].values() for p in part.pads_named(s["pins"]))
    if spare and unused and not others and (other := part.pads_named(spare)):
        return (
            [],
            [
                f"{head}its debug port is not connected, and {_pin(part, other[0])} names another way in. "
                f"State the pins of that one with their document in {STATED} (`pins`)"
            ],
            "",
        )
    tail = f" [{best.way['cite']}]" + (f"; no other way in is whole ({', '.join(others)})" if others else "")
    if best.fails:
        return [f"{head}{f}{tail}. {FIX}" for f in best.fails], [f"{head}{o}" for o in best.open], ""
    ask = f". State its pins in {STATED} (`pins`) or change the part"
    return [], [head + o + ("" if STATED in o else ask) for o in best.open], ""


def stated_way(board: Board, part: Part, one: dict, fails: list[str]) -> dict | None:
    """The way in the project states for this part, or none and a failure where the part has no such pin,
    its symbol gives the signal's name to another pin, or the ground's pin is on no ground net."""
    for name, number in one["signals"].items():
        if number not in {p.number for p in part.pads}:
            continue
        said = f"{PRE}: {STATED} pins.{part.ref}: {name} is stated as pin {number}"
        said += f" ({part.pins[number][0]})" if number in part.pins else ""
        if GROUND.fullmatch(name.upper()):
            if not any(p.number == number and p.net in board.ground for p in part.pads):
                fails.append(f"{said}, which is on no ground net")
                return None
        elif (at := part.pads_named(re.escape(name.upper()))) and number not in {p.number for p in at}:
            pin = at[0].number
            fails.append(f"{said}, and the symbol names pin {pin} ({part.pins[pin][0]})")
            return None
    signals = {
        k: {"pad": v, "pins": v, "role": "debug"}
        for k, v in one["signals"].items()
        if not GROUND.fullmatch(k.upper()) and not SUPPLY.fullmatch(k.upper())
    }
    missing = [v for v in one["signals"].values() if v not in {p.number for p in part.pads}]
    if missing or not signals:
        why = (
            f"{part.ref} has no pin {missing[0]}"
            if missing
            else "no signal is named beside the ground and the supply"
        )
        fails.append(f"{PRE}: {STATED} pins.{part.ref}: {why}")
        return None
    supply = any(SUPPLY.fullmatch(k.upper()) for k in one["signals"])
    cite = f"{STATED}: {one['document']}"
    return {"id": "its stated pins", "signals": signals, "supply": supply, "cite": cite}


def judge(board: Board, stated: dict, rules: dict, firmware: bool) -> tuple[list[str], list[str], list[str]]:
    """(failures, not judged, the ways in that hold)."""
    fails: list[str] = []
    unjudged: list[str] = []
    ways: list[str] = []
    for key in KEYS[:-1]:
        for ref in stated.get(key, {}):
            if ref not in board.parts:
                fails.append(f"{PRE}: {STATED} {key}.{ref}: the board has no part {ref}")
    for ref in [r for r in board.through if r in board.parts]:
        part = board.parts[ref]
        looks = ref not in stated.get("not_programmable", {}) and looks_programmable(part, rules)
        if part.takes or ref in stated.get("pins", {}) or looks:
            why = "a programmable part's pins are joined by its firmware alone. Use `host`"
        elif part.kind in ("connector", "testpoint", "C"):
            what = "a capacitor" if part.kind == "C" else f"a {part.kind}"
            why = f"{what} joins none of its nets to another. Delete the entry"
        else:
            continue
        fails.append(f"{PRE}: {STATED} through.{ref}: {why}")
        del board.through[ref]
    found: dict[str, list[dict]] = {}
    for ref, part in board.parts.items():
        fam = part.takes
        said = stated.get("not_programmable", {}).get(ref)
        if fam and said and fam.get("sure", True):
            fails.append(
                f"{PRE}: {STATED} not_programmable.{ref}: its {'name says' if fam['names'] else 'pins say'} "
                f"{fam['id']}, a part that is programmed. Delete the entry"
            )
        if fam and not (said and not fam.get("sure", True)):
            found[ref] = []
            for way in fam["ways"]:
                cite = f"{rules['cite'][way['document']]}, {way['where']}"
                if pins := way.get("pins_from"):
                    cite += f"; {rules['cite'][pins['document']]}, {pins['where']}"
                found[ref].append({**way, "cite": cite})
            if ref in stated.get("pins", {}):
                if fam["names"]:
                    fails.append(
                        f"{PRE}: {STATED} pins.{ref}: {ref} is of the family {fam['id']}, whose pins Via "
                        "reads from its maker's document. Delete the entry"
                    )
                elif way := stated_way(board, part, stated["pins"][ref], fails):
                    found[ref].append(way)
        elif ref in stated.get("pins", {}):
            if way := stated_way(board, part, stated["pins"][ref], fails):
                found[ref] = [way]
        elif (why := looks_programmable(part, rules)) and said and why.startswith("its name"):
            fails.append(
                f"{PRE}: {STATED} not_programmable.{ref}: {why}, a part that is programmed. State its pins "
                "with their document instead (`pins`)"
            )
        elif why and not said:
            unjudged.append(
                f"{PRE}: {ref} ({part.value or part.symbol}) looks programmable: {why}, and no family of "
                f"rules/debug-access.json has it. State its pins with their document in {STATED} (`pins`), "
                "or that it takes no program (`not_programmable`)"
            )
    held: set[str] = set()
    hosts = {ref: one["part"] for ref, one in stated.get("host", {}).items()}
    for ref in sorted(found, key=lambda r: r in hosts):  # a host is judged before the part it programs
        host = hosts.get(ref, "")
        if host and host not in held:
            fails.append(
                f"{PRE}: {STATED} host.{ref}: {host} is no programmable part of the board with a whole way "
                "in of its own"
            )
            host = ""
        f, o, how = judge_part(board, board.parts[ref], found[ref], rules, host)
        fails += f
        unjudged += o
        if how:
            held.add(ref)
            ways.append(how)
    if firmware and not found and not unjudged:
        unjudged.append(
            f"{PRE}: the project has a folder firmware/ and no part of the board is known to take a "
            f"program. Name the part and its pins in {STATED} (`pins`)"
        )
    for net, pin in sorted(board.supplies.items()) + [(n, "the ground") for n in sorted(board.ground)]:
        if not board.rail_access(net, tool=False):
            joins = ", ".join(
                f"{p.ref}.{q.number} at ({q.x:.2f}, {q.y:.2f}) mm" for p, q in board.on[net][:3]
            )
            fails.append(
                f"{PRE}: net {net} ({pin}) has no place a probe reaches: each pad lies under its package, "
                f"another part or the solder mask ({joins}). Fix: add a Connector:TestPoint on {net} in "
                "the design file, then `workcenter design <file> --route`"
            )
    for name in stated.get("probe", []):
        net = next((n for n in (name, f"/{name}") if n in board.on), None)
        if net is None:
            fails.append(f"{PRE}: {STATED} probe: the board has no net {name}")
        elif not (board.rail_access(net, tool=True) if board.rail(net) else board.reach(net)[0]):
            fails.append(
                f"{PRE}: net {net}, stated in {STATED} to be probed, is on no connector and no bare test "
                "pad. Fix: add a Connector:TestPoint on it"
            )
    unjudged = [u.replace(f"{PRE}: ", f"{PRE}: not judged: ", 1) for u in unjudged]
    return fails, unjudged, ways


# ---------------------------------------------------------------- the gate


def check(folder: Path, pcb: Path, sch: Path | None) -> tuple[list[str], list[str], list[str]]:
    root = legend.read_file(pcb)
    drawn = read_schematic(sch)
    stated = read_stated(folder)
    bodies = legend.read_board_file(pcb, root).parts
    rules = read_rules()
    parts = read_parts(root, drawn)
    for part in parts.values():
        part.takes = family_of(part, rules)
    board = Board(parts, bodies, dict(stated.get("through", {})))
    firmware = folder / "firmware"
    return judge(board, stated, rules, firmware.is_dir() and any(firmware.iterdir()))


def gate(project, out: Path, strict: bool, cli) -> dict:
    """The DRC gate's part: red on a failure, and with --strict on what was not judged. The summary is
    empty on a board that holds; `ways` names each programmable part's way in."""
    try:
        fails, unjudged, ways = check(project.dir, project.pcb, project.sch)
    except (ValueError, OSError) as exc:
        return {
            "red": True,
            "summary": f"{PRE}: not run",
            "failures": [f"{PRE}: not run: {exc}"],
            "warnings": [],
            "ways": [],
        }
    said = f"{PRE}: {len(fails)} fail, {len(unjudged)} not judged" + (
        f", {len(ways)} with a way in" if ways else ""
    )
    return {
        "red": bool(fails) or (strict and bool(unjudged)),
        # Said only where there is something to say: DRC's summary is quoted in every board's report.
        "summary": said if fails or unjudged else "",
        "failures": fails + (unjudged if strict else []),
        "warnings": [] if strict else unjudged,
        "ways": ways,
    }


def main(argv: list[str] | None = None) -> int:
    """The check alone, without KiCad: 0 held, 1 failed, 2 a file it cannot read."""
    ap = argparse.ArgumentParser(prog="debugaccess.py", description=__doc__.splitlines()[0])
    ap.add_argument("board", type=Path, help="a .kicad_pcb, its schematic of the same name beside it")
    ap.add_argument("--strict", action="store_true", help="what was not judged fails too")
    args = ap.parse_args(argv)
    sch = args.board.with_suffix(".kicad_sch")
    try:
        fails, unjudged, ways = check(args.board.resolve().parent, args.board, sch if sch.is_file() else None)
    except (ValueError, OSError) as exc:
        print(f"{PRE}: not run: {exc}", file=sys.stderr)
        return 2
    for line in fails:
        print(f"fail {line}")
    for line in unjudged:
        print(line)
    for line in ways:
        print(f"way in {line}")
    print(f"{PRE}: {len(fails)} fail, {len(unjudged)} not judged, {len(ways)} with a way in")
    return int(bool(fails) or (args.strict and bool(unjudged)))


if __name__ == "__main__":
    sys.exit(main())
