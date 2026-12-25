"""bomcheck — the parts list, the placement file and the board agree, and each part can be bought as written.

EXPORT calls `gate` once it has written its files (check id: bom-consistency). It reads the schematic's
netlist (kicad-cli), the board file, the project's parts files, the parts' facts and EXPORT's
placement.csv, and holds them to each other:

- each fitted part has 1 row, and the row a maker's part number an order can be placed for;
- the number's package is the footprint's; its value is the schematic's; its tolerance and its voltage
  are no worse than what the schematic states. The number is read by rules/bom/part-numbers.json, each
  series from its maker's document, else by the part's facts, else by what bom.json states;
- a part is fitted, bought and placed in every file or in none, under 1 designator, with 1 footprint;
- a part not fitted is in no list, and its absence leaves no input or supply pin without a source;
- a row's Qty, where it is filled, is the count of the parts on the board.

A disagreement fails. What nothing could read is `not judged`: a warning, which --strict fails on.

bom.json, beside the board, says once what no file does (every key is optional):

    {"parts": ["../parts/catalog.csv"],
     "packages": {"PREC003SAAN-RC": {"package": "PinHeader_1x03_P2.54mm_Vertical",
                                     "document": "Sullins 11635, page 1", "value": "100n 16V 10%"}}}

`parts` replaces <project>/parts.csv. `package` is the words of the footprint's name that the maker's
document gives, or a chip's size (`0603`); `value` is a resistor's, a capacitor's or an inductor's value,
with its voltage and tolerance. Neither overrules a number a rule reads.

EXPORT then has fab/parts-list.csv: the list to hand to an assembler, 1 line for each number bought.
Standard library only, as the CLI is; it runs no engine: `tools/workcenter` does.
"""

from __future__ import annotations

import csv
import io
import json
import re
import xml.etree.ElementTree as ET
from collections import Counter
from dataclasses import dataclass, field
from pathlib import Path

import fabfiles
import kicadgen
import ratings

RULES = Path(__file__).resolve().parent.parent / "rules" / "bom"
STATED = "bom.json"
SHOWN = 20  # the lines of 1 kind a run prints; the last says how many more there are
# A Value that says the part is left out, where only KiCad's own mark leaves one out of the files.
NOT_FITTED_RE = re.compile(
    r"\b(DNP|DNI|DNF|DNM|not fitted|not populated|unpopulated|no[ -]?(fit|pop)|do not (fit|populate|place|"
    r"install|mount))\b",
    re.I,
)
NO_NUMBER_RE = re.compile(r"(tbd|tba|tbc|fill|todo|none|n/?a|generic|any|various|unknown|[?x.*-]+)", re.I)
CHIP_RE = re.compile(r"(?<!\d)(\d{4,5})_(\d{4})Metric")
# A footprint whose name gives a package that a chip's size or a TI drawing can be held against.
PACKAGE_RE = re.compile(
    r"(?<![A-Z])(SOT|TSOT|SC-?\d|SOIC|SOP|SSOP|TSSOP|MSOP|VSSOP|HTSSOP|QFN|VQFN|WQFN|DFN|SON|WSON|VSON|"
    r"PinHeader|PinSocket|X2SON|QFP|LQFP|TQFP|BGA|DSBGA|WLCSP|LGA|DIP|TO-?\d|SOD|DPAK|D2PAK|SMA|SMB|SMC)(?![a-z])"
)
NUMBER_FIELDS = ("mpn", "manufacturerpartnumber", "mfrpn", "mfrpartnumber", "mfr", "mfgpn", "partnumber")
VOLTS_RE = re.compile(r"(?<![\w.])(\d+(?:\.\d+)?) ?V(?:DC)?\b", re.I)
PERCENT_RE = re.compile(r"(\d+(?:\.\d+)?) ?%")
PASSIVE_RE = re.compile(r"(R|C|L)(?:_|\b)")  # KiCad's Device:R, C_Polarized, L_Core_Ferrite, ...
SOURCELESS = ("input", "power_in", "no_connect", "free")
SENSES = ("input", "power_in")
NEAR = 1e-3  # 2 values are 1 value when they differ by less than this share


class Unreadable(ValueError):
    """A file of the project the check cannot take; the text is the line printed."""


@dataclass
class Part:
    """1 part of the schematic, as KiCad's netlist writes it."""

    ref: str
    value: str
    footprint: str
    symbol: str
    marks: frozenset[str]  # dnp, exclude_from_bom, exclude_from_board, exclude_from_pos_files
    fields: dict[str, str] = field(default_factory=dict)

    @property
    def fitted(self) -> bool:
        return not self.marks & {"dnp", "exclude_from_board"}

    @property
    def listed(self) -> bool:
        return self.fitted and "exclude_from_bom" not in self.marks


@dataclass
class Land:
    """1 footprint of the board file."""

    ref: str
    value: str
    name: str  # library:name
    marks: frozenset[str]
    pasted: bool  # 1 pad at least gets solder paste: something is soldered on it
    copper: bool  # no paste and no hole: bare copper, on which nothing is fitted
    joined: bool  # 1 pad at least is on a net; a fiducial's is on none, and a machine may read its place

    @property
    def placed(self) -> bool:
        return not self.marks & {"dnp", "exclude_from_pos_files"}


@dataclass
class Read:
    """What is known of a part number, and from where."""

    where: str
    footprint: str = ""  # a pattern the footprint's name holds
    package: str = ""  # the package in words
    size: str = ""  # a chip's size, imperial
    value: float | None = None
    tolerance: float | None = None
    volts: float | None = None


def rules(name: str) -> dict:
    return json.loads((RULES / name).read_text(encoding="utf-8"))


def because(key: str) -> str:
    """The document that asks for it: ` (JLCPCB, BOM File for PCB Assembly: "...")`."""
    asked = rules("assembly.json")["requirements"][key]
    return f' ({asked["short"]}: "{asked["says"]}")'


# ---------------------------------------------------------------- the files


def read_netlist(text: str) -> tuple[dict[str, Part], dict[str, list[tuple[str, str, str, str]]]]:
    """Every part of a kicadxml netlist, those not fitted too, and each net's pins: (ref, pin, name, kind)."""
    root = ET.fromstring(text)
    parts = {}
    for comp in root.iterfind("components/comp"):
        source = comp.find("libsource")
        ref = comp.get("ref", "")
        parts[ref] = Part(
            ref,
            comp.findtext("value") or "",
            comp.findtext("footprint") or "",
            f"{source.get('lib', '')}:{source.get('part', '')}" if source is not None else "",
            frozenset(p.get("name", "") for p in comp.findall("property")),
            {f.get("name", ""): f.text or "" for f in comp.findall("fields/field")},
        )
    nets = {
        net.get("name", ""): [
            (n.get("ref", ""), n.get("pin", ""), n.get("pinfunction") or "", n.get("pintype") or "")
            for n in net.findall("node")
        ]
        for net in root.iterfind("nets/net")
    }
    return parts, nets


def read_board(text: str) -> list[Land]:
    lands = []
    for fp in fabfiles._children(kicadgen.parse(text), "footprint"):
        value = next(
            (str(p[2]) for p in fabfiles._children(fp, "property") if len(p) > 2 and p[1] == "Value"), ""
        )
        pads = fabfiles._children(fp, "pad")
        pasted = any(
            str(layer).endswith(".Paste")
            for pad in pads
            for layer in (fabfiles._child(pad, "layers") or [])[1:]
        )
        marks = frozenset(str(a) for a in (fabfiles._child(fp, "attr") or [])[1:])
        joined = any(len(fabfiles._child(pad, "net") or []) > 1 for pad in pads)
        copper = not pasted and not any(fabfiles._child(pad, "drill") for pad in pads)
        lands.append(Land(fabfiles._reference(fp), value, str(fp[1]), marks, pasted, copper, joined))
    return lands


def read_stated(folder: Path) -> dict:
    """bom.json, checked: a key it does not know, or a statement with no document, is refused."""
    path = folder / STATED
    if not path.is_file():
        return {"packages": {}}
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        raise Unreadable(f"{STATED}: not read: {exc}") from None
    if not isinstance(data, dict) or set(data) - {"parts", "packages"}:
        raise Unreadable(f"{STATED}: an object with `parts` and `packages` alone is asked")
    parts, packages = data.get("parts"), data.setdefault("packages", {})
    if parts is not None and not (
        isinstance(parts, list) and parts and all(isinstance(p, str) for p in parts)
    ):
        raise Unreadable(f"{STATED}: parts: a list of paths from the project's folder is asked")
    if not isinstance(packages, dict):
        raise Unreadable(f"{STATED}: packages: an object of part numbers is asked")
    for mpn, said in packages.items():
        if not isinstance(said, dict) or not all(isinstance(v, str) and v.strip() for v in said.values()):
            raise Unreadable(f"{STATED}: packages: {mpn}: an object of texts is asked")
        if set(said) - {"package", "document", "value"} or not {"package", "document"} <= set(said):
            raise Unreadable(
                f"{STATED}: packages: {mpn}: `package` and `document` are asked, and `value` for a resistor, "
                "a capacitor or an inductor; no other key"
            )
    return data


# ---------------------------------------------------------------- what a part number says


def number_value(code: str, notation: str) -> float | None:
    """The value a number's code holds: `4K70` and `562R` in ohms (rkm), `104` and `1R8` in picofarads
    (pf), `103` in ohms (3-digit)."""
    if notation == "rkm":
        if code.isdigit():
            return 0.0 if int(code) == 0 else float(code) if len(code) < 4 else None
        whole, letter, rest = (
            re.fullmatch(r"(\d*)([RKM])(\d*)", code).groups()
            if re.fullmatch(r"\d*[RKM]\d*", code)
            else ("", "", "")
        )
        if not letter:
            return None
        return float(f"{whole or 0}.{rest or 0}") * {"R": 1.0, "K": 1e3, "M": 1e6}[letter]
    unit = 1e-12 if notation == "pf" else 1.0
    if "R" in code:
        return float(code.replace("R", ".")) * unit
    return int(code[:-1]) * 10.0 ** int(code[-1]) * unit


def by_rule(mpn: str) -> Read | str | None:
    """What a maker's own rule reads from a number: a Read, a line that says why the number is none the
    maker sells, or None when no rule knows the series."""
    for series in rules("part-numbers.json")["series"]:
        if not re.match(series["start"], mpn):
            continue
        where = f"{series['maker']}, {series['document']}, {series['where']}"
        found = re.fullmatch(series["number"], mpn)
        got = found.groupdict() if found else {}
        said = series.get("is", {})
        size = got.get("size", said.get("size", ""))
        if not found or (size and size not in series.get("sizes", [size])):
            return f"{mpn} is no number the maker sells: one is written like {series['example']} ({where})"
        value = number_value(got["value"], series["notation"]) if "value" in got else said.get("value")
        if "value" in got and value is None:
            return f"{mpn} is no number the maker sells: `{got['value']}` is no value ({where})"
        return Read(
            where,
            series.get("footprint", "").replace("{positions}", (got.get("positions") or "")[1:]),
            series.get("package", ""),
            size,
            value,
            series["tolerance"].get(got["tolerance"]) if "tolerance" in got else said.get("tolerance"),
            series["volts"].get(got["volts"]) if "volts" in got else said.get("volts"),
        )
    return None


def plain(text: str) -> str:
    return re.sub(r"[^A-Z0-9]", "", text.upper())


def named_by(name: str, mpn: str) -> bool | None:
    """Whether a footprint's name holds the part's own number (`..._GCT_USB4115-03-C` for USB4115-03-C,
    `L_Coilcraft_XAL4020-XXX` for XAL4020-222MEC): True, False when it holds another number of the same
    letters (XAL4020 for XAL6030-222MEC), None when it holds no number."""
    number, other = plain(mpn), None
    for word in name.split("_"):
        if (
            PACKAGE_RE.match(word)
            or CHIP_RE.search(f"{word}_")
            or re.fullmatch(r"\d+(\.\d+)?x.*|P\d.*", word)
        ):
            continue
        for token in {plain(re.sub(r"[-]?[Xx]+$", "", word)), plain(word.split("-")[0])}:
            own = re.search(r"[A-Z]", token) and re.search(r"\d", token) and len(token) >= 4
            if (own or len(token) >= 8) and number.startswith(token):
                return True
            letters = re.fullmatch(r"([A-Z]{2,})(\d{2,})", token)
            same = letters and re.match(rf"{letters[1]}(\d+)", number)
            if same and not same[1].startswith(letters[2]):
                other = False
    return other


def ratings_in(text: str) -> tuple[float | None, float | None]:
    """The voltage and the tolerance a Value states: `10u 16V 10%` gives (16, 0.1)."""
    volts, percent = VOLTS_RE.search(text.replace("/", " ")), PERCENT_RE.search(text)
    return float(volts[1]) if volts else None, float(percent[1]) / 100 if percent else None


# ---------------------------------------------------------------- the judgement


def say(refs: list[str], limit: int = 6) -> str:
    refs = sorted(refs, key=lambda r: [int(t) if t.isdigit() else t for t in re.split(r"(\d+)", r)])
    return ", ".join(refs[:limit]) + (f" and {len(refs) - limit} more" if len(refs) > limit else "")


def judge_files(
    parts: dict[str, Part], lands: list[Land], placed: list[str] | None, unbought: set[str] = frozenset()
) -> list[str]:
    """The schematic, the board and the placement file fit the same parts, each under 1 designator.
    `unbought`: the parts whose row says there is nothing to buy."""
    out = []
    count = Counter(land.ref for land in lands if land.placed or "exclude_from_bom" not in land.marks)
    for ref, n in count.items():
        if n > 1:
            out.append(f"{ref}: {n} footprints of the board have this designator: give each part its own")
    upper: dict[str, set[str]] = {}
    for ref in {*parts, *(land.ref for land in lands)}:
        upper.setdefault(ref.upper(), set()).add(ref)
    for same in upper.values():
        if len(same) > 1:
            out.append(
                f"{say(sorted(same))}: designators that differ in the case of a letter alone are 1 "
                f"designator to an assembler{because('designator')}: number 1 of them again"
            )
    for ref in sorted(r for r in {*parts, *count} if "?" in r):
        out.append(f"{ref}: the part has no number yet: annotate the schematic")
    on_board = {land.ref: land for land in lands}
    for ref, part in parts.items():
        land = on_board.get(ref)
        if "exclude_from_board" in part.marks:
            continue
        if land is None:
            if part.fitted:
                out.append(
                    f"{ref} ({part.value}): the schematic has the part and the board has no footprint for "
                    "it: regenerate the board from its design file"
                )
            continue
        for mark, word in (("dnp", "not fitted (DNP)"), ("exclude_from_bom", "excluded from the BOM")):
            if (mark in part.marks) != (mark in land.marks):
                has, lacks = ("schematic", "board") if mark in part.marks else ("board", "schematic")
                out.append(
                    f"{ref} ({part.value}): {word} in the {has} and not in the {lacks}: set it in both, from "
                    "the design file"
                )
        if land.value != part.value:
            out.append(
                f"{ref}: its Value is {part.value!r} in the schematic and {land.value!r} on the board: "
                "regenerate the board from its design file"
            )
        if part.footprint and land.name != part.footprint:
            out.append(
                f"{ref} ({part.value}): the schematic's footprint is {part.footprint} and the board's is "
                f"{land.name}: regenerate the board from its design file"
            )
        said = NOT_FITTED_RE.search(part.value)
        if said and part.fitted:
            out.append(
                f"{ref}: its Value {part.value!r} says the part is not fitted, and no file leaves it out: "
                "mark the part DNP in the schematic and on the board"
            )
        if "dnp" in part.marks | land.marks:
            continue
        in_file = land.placed if placed is None else ref in placed
        if part.listed and ref in unbought:
            continue  # copper by its row's word, which judge_list holds against the pads
        if part.listed and land.copper and not in_file:
            out.append(
                f"{ref} ({part.value}): the parts list asks to buy a part, and its footprint is bare copper "
                f"that the placement file leaves out{because('matched')}: exclude it from the BOM, or give "
                "its row the Supplier `none`"
            )
        elif part.listed and "exclude_from_bom" not in land.marks and not in_file:
            out.append(
                f"{ref} ({part.value}): the parts list buys the part and the placement file does not place it"
                f"{because('placed')}: take exclude_from_pos_files off its footprint, or mark it DNP"
            )
        elif not part.listed and (in_file or land.pasted) and (land.joined or not land.copper):
            if land.copper:
                out.append(
                    f"{ref} ({part.value}): the placement file places a footprint of bare copper that the "
                    f"schematic excludes from the BOM{because('matched')}: set exclude_from_pos_files on it"
                )
                continue
            where = "the placement file places it" if in_file else "its pads take solder paste"
            out.append(
                f"{ref} ({part.value}): {where} and the schematic excludes the part from the BOM, so nobody "
                f"buys it{because('matched')}: put it in the BOM, or mark it DNP"
            )
    for land in lands:
        if land.ref not in parts and (land.placed or "exclude_from_bom" not in land.marks and land.pasted):
            out.append(
                f"{land.ref} ({land.value}): the board has the part and the schematic does not"
                f"{because('matched')}: add it to the design file, or exclude its footprint from the BOM and "
                "the placement file"
            )
    for ref in sorted(set(placed or ()) - set(on_board)):
        out.append(f"placement.csv: {ref} is no part of the board: run the export again")
    return out


def judge_absent(parts: dict[str, Part], nets: dict) -> list[str]:
    """A part not fitted leaves each input and supply pin of its nets with something that can hold it: a
    capacitor holds none, nor does another input."""
    out = []
    absent = {ref for ref, part in parts.items() if "dnp" in part.marks}
    for net, pins in nets.items():
        gone = sorted({ref for ref, *_ in pins if ref in absent})
        left = [p for p in pins if p[0] not in absent]
        senses = [p for p in left if p[3].partition("+")[0] in SENSES]
        if not gone or not senses:
            continue

        def holds(pin: tuple[str, str, str, str]) -> bool:
            symbol = parts[pin[0]].symbol.partition(":")[2] if pin[0] in parts else ""
            return pin[3].partition("+")[0] not in SOURCELESS and not re.match(r"C(_|\b)", symbol)

        if not any(holds(p) for p in left):
            ref, pin, name, kind = senses[0]
            what = "supply pin" if kind.startswith("power_in") else "input"
            out.append(
                f"{', '.join(gone)}: not fitted, and without it {what} {ref} pin {pin}"
                f"{f' ({name})' if name else ''} on net {net} has no source: fit the part, or hold the net "
                "by a part that is fitted"
            )
    return out


def judge_row(part: Part, refs: list[str], row, facts: list, stated: dict) -> tuple[list[str], list[str]]:
    """1 line of the parts list: its number against its footprint, its value and its ratings. (failures,
    what was not read of it)."""
    mpn, name = row.mpn, part.footprint.partition(":")[2] or part.footprint
    who = f"{say(refs)} ({part.value})"
    out, unread = [], []
    if NO_NUMBER_RE.fullmatch(mpn):
        return [
            f"{who}: {row.source} gives the number {mpn!r}, which nobody can order{because('part-number')}: "
            "write the maker's part number"
        ], []
    for key, own in part.fields.items():
        if plain(key).lower() in NUMBER_FIELDS and own.strip() not in ("", "~") and plain(own) != plain(mpn):
            out.append(
                f"{who}: the schematic's field {key} says {own} and {row.source} buys {mpn}: make "
                "them 1 number"
            )
    read = by_rule(mpn)
    if isinstance(read, str):
        return [*out, f"{who}: {read}: write the whole number in {row.source}"], []
    said = stated["packages"].get(mpn)
    chip = CHIP_RE.search(name)
    fix = "take the number of the footprint's package, or change the footprint in the design file"
    # the package
    if read and (read.size or read.footprint):
        package = read.size or read.package
        if read.size:
            fits = chip[1] == read.size if chip else None
        else:
            fits = (
                True
                if re.search(read.footprint, name)
                else (False if chip or PACKAGE_RE.search(name) else None)
            )
        if fits is False:
            out.append(
                f"{who}: {mpn} comes in {package} [{read.where}] and the footprint is {name}"
                f"{because('package')}: {fix}"
            )
        elif fits is None:
            unread.append(f"{mpn} comes in {package}, and the footprint's name {name} gives no package")
    else:
        fits = named_by(name, mpn)
        if fits is False:
            out.append(f"{who}: the footprint {name} is drawn for another part than {mpn}: {fix}")
        elif fits is None and said is None:
            unread.append(f"nothing Via holds gives the package of {mpn}")
        elif fits is None:
            asked = said["package"].strip()
            held = (
                asked in chip.groups()[:1]
                if re.fullmatch(r"\d{4,5}", asked) and chip
                else (
                    plain(asked) == plain(name)
                    or len(plain(asked)) >= 4
                    and any(c.isdigit() for c in asked)  # `Metric` and `Vertical` are no package
                    and plain(asked) in plain(name)
                )
            )
            if not held:
                out.append(
                    f"{who}: {STATED} says {mpn} comes in {asked} [{said['document']}] and the footprint is "
                    f"{name}{because('package')}: {fix}"
                )
    # the value and what it states of the ratings
    symbol = part.symbol.partition(":")[2]
    wanted = ratings.part_value(part.value)
    passive = PASSIVE_RE.match(symbol) or (re.match(r"[RCL]\d", part.ref) and wanted is not None)
    if not passive and (wanted is None or not isinstance(read, Read) or read.value is None):
        return out, unread
    known = read if read and read.value is not None else None
    if known is None:
        entry = ratings.facts_of(
            facts, ratings.Part(part.ref, part.value, part.footprint, part.symbol, True), mpn
        )
        data = entry.data if entry else {}
        amount = next((data[k] for k in ("ohms", "farads", "henries") if k in data), None)
        if amount is not None and not isinstance(amount, list):
            known = Read(entry.where, value=amount, tolerance=data.get("tolerance"), volts=data.get("volts"))
        elif said and "value" in said:
            volts, tolerance = ratings_in(said["value"])
            known = Read(f"{STATED}: {said['document']}", value=ratings.part_value(said["value"]))
            known.volts, known.tolerance = volts, tolerance
    if wanted is None:
        unread.append(f"the schematic's Value {part.value!r} is no number")
    elif known is None or known.value is None:
        unread.append(f"nothing Via holds gives the value of {mpn}")
    elif abs(known.value - wanted) > NEAR * max(known.value, wanted):
        unit = {"C": "F", "L": "H"}.get((symbol or part.ref)[:1], "ohm")
        out.append(
            f"{who}: {mpn} is {ratings.si(known.value, unit)} [{known.where}] and the schematic asks for "
            f"{ratings.si(wanted, unit)}{because('value')}: buy the schematic's value, or change it "
            "in the design file"
        )
    volts, tolerance = ratings_in(part.value)
    for key, own in part.fields.items():
        if plain(key) in ("VOLTAGE", "VOLTAGERATING", "RATEDVOLTAGE"):
            volts = volts or ratings_in(own if "V" in own.upper() else f"{own}V")[0]
        if plain(key) in ("TOLERANCE", "TOL"):
            tolerance = tolerance or ratings_in(own if "%" in own else f"{own}%")[1]
    for asked, got, unit, worse in (
        (volts, known and known.volts, "V", lambda a, g: g < a),
        (
            tolerance and tolerance * 100,
            known and known.tolerance is not None and known.tolerance * 100,
            "%",
            lambda a, g: g > a * (1 + NEAR),
        ),
    ):
        if asked is None or known is None or known.value is None:
            continue
        if got is None or got is False:
            unread.append(
                f"the schematic asks for {asked:g} {unit}, and nothing Via holds gives it for {mpn}"
            )
        elif worse(asked, got):
            out.append(
                f"{who}: {mpn} is a {got:g} {unit} part [{known.where}] and the schematic asks for {asked:g} "
                f"{unit}{because('value')}: buy a part that holds it"
            )
    return out, unread


def judge_list(
    parts: dict[str, Part], lands: list[Land], rows: list, own: bool, facts: list, stated: dict
) -> tuple[list[str], list[str], list[tuple]]:
    """Each fitted line of the schematic against its row. (failures, not judged, the lines bought: (refs,
    part, row))."""
    out, unread, bought = [], [], []
    pasted = {land.ref for land in lands if land.pasted}
    copper = {land.ref for land in lands if land.copper}
    placed = {land.ref for land in lands if land.placed}
    groups: dict[tuple[str, str], list[str]] = {}
    for ref, part in parts.items():
        if part.listed:
            groups.setdefault((part.value, part.footprint), []).append(ref)
    without = []
    for (value, footprint), refs in groups.items():
        part = parts[refs[0]]
        found = [r for r in rows if r.footprint and (r.value, r.footprint) == (value, footprint)]
        numbers = sorted({r.mpn for r in found if r.buys and r.mpn})
        if len(numbers) > 1 or len({r.buys for r in found}) > 1:
            differ = ", ".join(numbers) if len(numbers) > 1 else "1 buys a part and 1 buys nothing"
            out.append(
                f"{say(refs)} ({value}): {', '.join(r.source for r in found)} are {len(found)} rows for 1 "
                f"line ({differ}): keep 1 row, and name the other part in its Alternates"
            )
            continue
        row = found[0] if found else None
        if row is not None and not row.buys:
            told = f"({value}): {row.source} says there is nothing to buy, and"
            there, soldered = sorted(set(refs) & placed), sorted(set(refs) & pasted - placed)
            if there:
                out.append(
                    f"{say(there)} {told} the placement file places a part there{because('matched')}: give "
                    "the row its part number, or set exclude_from_pos_files on the footprint"
                )
            if soldered:  # a joint of 2 boards takes paste and no part
                unread.append(
                    f"{say(soldered)} {told} the pads take solder paste: leave the paste off the footprint, "
                    "or give the row the part that goes there"
                )
            continue
        if row is None and copper.issuperset(refs):
            continue  # judge_files names it: there is nothing to buy
        if row is None or not row.mpn:
            without.append((refs, value))
            continue
        if own and row.qty and row.qty != len(refs):
            out.append(
                f"{say(refs)} ({value}): {row.source} says {row.qty} a board and the schematic fits "
                f"{len(refs)}{because('quantity')}: write {len(refs)}"
            )
        failures, notes = judge_row(part, refs, row, facts, stated)
        out += failures
        if notes:
            unread.append(f"{say(refs)} ({value}): {'; '.join(notes)}")
        bought.append((refs, part, row))
    sizes: dict[str, dict[str, list[str]]] = {}
    for refs, part, row in bought:
        chip = CHIP_RE.search(part.footprint)
        if chip:
            sizes.setdefault(row.mpn, {}).setdefault(chip[1], []).extend(refs)
    for mpn, by_size in sizes.items():
        if len(by_size) > 1:
            where = " and ".join(f"{size} ({say(refs)})" for size, refs in sorted(by_size.items()))
            out.append(f"{mpn} is bought for footprints of 2 sizes, {where}: 1 number has 1 package")
    if without:
        lines = "; ".join(f"{say(refs)} ({value})" for refs, value in without[:SHOWN])
        more = f"; and {len(without) - SHOWN} lines more" if len(without) > SHOWN else ""
        unread.insert(
            0,
            f"{len(without)} line{'s' * (len(without) != 1)} of the parts list with no part number, so "
            f"nobody can buy the part{because('part-number')}: {lines}{more}",
        )
    if own:
        used = {(p.value, p.footprint) for p in parts.values()}
        for r in rows:
            if r.footprint and (r.value, r.footprint) not in used:
                unread.append(
                    f"{r.source} buys {r.mpn or r.value} for {r.value} on {r.footprint}, and the schematic "
                    "has no such part: take the row out, or write the schematic's Value and footprint"
                )
    for mpn in sorted(set(stated["packages"]) - {row.mpn for _, _, row in bought}):
        unread.append(f"{STATED} speaks of {mpn}, which no line of the parts list buys: take it out")
    return out, unread, bought


def parts_list(bought: list[tuple]) -> str:
    """The list an assembler takes: 1 line for each number and footprint, with its designators."""
    lines: dict[tuple, list] = {}
    for refs, part, row in bought:
        key = (part.value, part.footprint, row.manufacturer, row.mpn, row.supplier, row.sku)
        lines.setdefault(key, []).extend(refs)
    fh = io.StringIO()
    w = csv.writer(fh, lineterminator="\n")
    w.writerow(
        ["Designator", "Quantity", "Comment", "Footprint", "Manufacturer", "Manufacturer Part Number"]
        + ["Supplier", "Supplier Part Number"]
    )
    for (value, footprint, *rest), refs in lines.items():
        w.writerow([say(refs, len(refs)).replace(", ", ","), len(refs), value, footprint, *rest])
    return fh.getvalue()


def placed_in(path: Path) -> list[str] | None:
    """The designators of EXPORT's placement file; None when it wrote none."""
    if not path.is_file():
        return None
    with path.open(encoding="utf-8", newline="") as fh:
        return [row.get(fabfiles.POS_REF) or "" for row in csv.DictReader(fh)]


def check(project, net_text: str | None, why: str, fab: Path, cli) -> dict:
    """The judgement of a project whose files are written: failures, what was not judged, the list's lines."""
    lands = read_board(project.pcb.read_text(encoding="utf-8"))
    if net_text is None:
        said = why or "the project has no schematic"
        asked = any(land.placed for land in lands)
        lines = [f"the parts list is not held to the board: {said}"] if asked else []
        return {"failures": [], "warnings": lines, "lines": 0}
    try:
        parts, nets = read_netlist(net_text)
    except ET.ParseError as exc:
        return {"failures": [f"the netlist is not XML: {exc}"], "warnings": [], "lines": 0}
    placed = placed_in(fab / "placement.csv")
    failures = judge_absent(parts, nets)
    own = project.dir / "parts.csv"
    try:
        stated = read_stated(project.dir)
        named = [project.dir / p for p in stated.get("parts", [])]
        rows = ratings.parts_rows(named or ([own] if own.is_file() else []), cli)
    except ValueError as exc:
        failures = [*judge_files(parts, lands, placed), *failures, *str(exc).splitlines()]
        return {"failures": failures, "warnings": [], "lines": 0}
    nothing = {(r.value, r.footprint) for r in rows if not r.buys}
    unbought = {ref for ref, p in parts.items() if (p.value, p.footprint) in nothing}
    failures = judge_files(parts, lands, placed, unbought) + failures
    # A parts file in the project's folder is this board's alone; one outside it serves other boards too.
    whole = all(p.resolve().parent == project.dir.resolve() for p in named)
    facts, unread = [], []
    library = ratings.find_facts(project.dir)
    try:
        facts = ratings.read_facts(library) if library else []
    except ValueError as exc:  # a facts entry not filled yet is `ratings`' to name: here it says nothing
        unread.append(f"the parts' facts were not read: {str(exc).splitlines()[0]}")
    try:
        more, notes, bought = judge_list(parts, lands, rows, whole, facts, stated)
    except ratings.Refusal as exc:  # 2 facts entries that speak of 1 part
        return {"failures": [*failures, str(exc)], "warnings": unread, "lines": 0}
    failures += more
    if bought:
        fab.mkdir(parents=True, exist_ok=True)
        (fab / "parts-list.csv").write_text(parts_list(bought), encoding="utf-8")
    return {"failures": failures, "warnings": unread + notes, "lines": len(bought)}


def gate(project, out: Path, strict: bool, cli) -> dict:
    """EXPORT's part of the check: {failures, warnings, summary, artifacts}, each line with its mark."""
    fab = out / "fab"
    (fab / "parts-list.csv").unlink(missing_ok=True)  # an earlier run's list is of another board
    net, why = cli.schematic_netlist(project, out) if project.sch else (None, "")
    if project.sch and net is None:
        why = f"kicad-cli wrote no netlist ({why.strip()[-200:]})"
    got = check(project, net, why, fab, cli)

    def cut(lines: list[str]) -> list[str]:
        return lines[:SHOWN] + ([f"... {len(lines) - SHOWN} more"] if len(lines) > SHOWN else [])

    failures = [f"bom: {line}" for line in cut(got["failures"])]
    warnings = [f"bom: not judged: {line}" for line in cut(got["warnings"])]
    listed = fab / "parts-list.csv"
    summary = (
        f"bom: {got['lines']} lines bought, {len(got['failures'])} fail, {len(got['warnings'])} not judged"
    )
    return {
        "failures": failures + (warnings if strict else []),
        "warnings": [] if strict else warnings,
        "summary": summary,
        "artifacts": [str(listed)] if listed.is_file() else [],
    }
