"""reviewintake — what a hand-drawn board does not state, proposed from the board alone.

`workcenter review` (tools/review.py) reads a KiCad project with no design file. The checks that hold a
board to its parts' ratings and to a maker's layout note ask facts no KiCad file states: which nets are
ground and power, which connectors leave the device, which parts protect against ESD, what each net off
the board stands at. `propose` reads the netlist, the board and the project's facts files, and names each
candidate with its reasons. It is a rule on names, pin types and footprint libraries, with no model.

A proposal is a file for the engineer and no input of a check. `accept` writes what the engineer left in
it into `ratings.json` and `board-rules.json`, the files `workcenter ratings` and `workcenter drc` read:

    ground, power     net: {"take": true | false, "why": [...]}
    connectors        reference: {"leaves": true | false | null, "why": [...]}; null asks the engineer
    protectors        reference: {"take": true | false, "why": [...]}
    regulators        reference: what the board and the part's facts say; for reading, written nowhere
    nets              net: {"volts": [least, greatest] | null, "source": "...", "why": [...]}
    loads             connector pin: {"amps": number | null, "source": "...", "why": [...]}

A voltage or a current is never guessed: it is null until the engineer writes it with its source. A null
is left out by `accept`, which says so. Standard library only.
"""

from __future__ import annotations

import csv
import hashlib
import io
import json
import re
import xml.etree.ElementTree as ET
from pathlib import Path
from types import SimpleNamespace

import boardrules
import layoutrules
import ratings
from ratings import Refusal

FORMAT = 1
RATINGS, RULES = "ratings.json", boardrules.PROJECT_FILE
RATINGS_PACK = ratings.FIRST["pack"]
LAYOUT_PACKS = ["ti-slva680a-esd"]
HOW = [
    "Proposed from the board's names, pin types and footprints. No check uses this file.",
    "Correct it: set `take` or `leaves` to true or false; a null under `leaves` asks you.",
    "Write `volts` as [least, greatest] and `amps` as a number, each with its `source`: the document or the "
    "requirement it comes from. A null is left out.",
    "Then run `workcenter review <project> --accept`: it writes ratings.json and board-rules.json.",
]

GROUND_NAME = re.compile(r"(A|C|D|E|P|S)?GND\w*|GND[AD]?|VSS\w*|0V", re.I)
POWER_NAME = re.compile(
    r"[+-]\d+(\.\d+)?V\w*|\d+(\.\d+)?V(\d+)?|\d+V\d*_\w+|[+-]?V(CC|DD|BUS|IN|OUT|BAT|SYS|EE|PP|AA)\w*|[+-]BATT?|"
    r"PWR\w*",
    re.I,
)
SENSED_NAME = re.compile(r".+_(DIV|SENSE|SNS|ADC|MON|EN|PG|FB)", re.I)  # made from a supply, and none itself
VOLTS_IN_NAME = re.compile(r"([+-]?)(\d+)(?:V(\d+)|\.(\d+)V|V)", re.I)
REGULATOR_LIBRARY = ("Regulator_Linear:", "Regulator_Switching:")
INPUT_PIN = re.compile(r"[PA]?V?IN\d*|VI|VCC|VDD", re.I)
OUTPUT_PIN = re.compile(r"V?OUT\d*|VO", re.I)
SWITCH_PIN = re.compile(r"SW\d*|LX\d*|PH", re.I)
# Families of ESD arrays and TVS diodes by the start of their part number, for a library with no words.
PROTECTOR_PART = re.compile(
    r"(USBLC|TPD\d|PRTR|PESD|DESD|ESD\d|ESDA|SP05\d\d|RCLAMP|SM[ABCF]J?\d+(\.\d+)?C?A)", re.I
)
PROTECTOR_WORDS = re.compile(r"\b(ESD|TVS|transient[- ]voltage)\b", re.I)
# KiCad's footprint libraries whose connectors take a cable or a plug from outside, and those that do not.
OUTSIDE = (
    "Connector_USB",
    "Connector_BarrelJack",
    "Connector_RJ",
    "Connector_Dsub",
    "Connector_DIN",
    "Connector_HDMI",
    "Connector_Audio",
    "Connector_Coaxial",
    "Connector_Card",
    "Connector_Video",
    "TerminalBlock",
)
INSIDE = ("Connector_PinHeader", "Connector_PinSocket", "Battery")
PART_NUMBER_FIELDS = ("mpn", "mfrpart", "mfrpartnumber", "manufacturerpart", "manufacturerpartnumber")
DRIVES = ("output", "power_out")


def last(net: str) -> str:
    """A net's name without its sheet: `/power/VIN` is VIN."""
    return net.rsplit("/", 1)[-1]


def _full(pattern: re.Pattern, name: str) -> bool:
    return bool(pattern.fullmatch(name))


def named_volts(net: str) -> float | None:
    """The voltage a net's name says: +5V is 5, 3V3 and 3.3V are 3.3. A name states no tolerance."""
    m = VOLTS_IN_NAME.match(last(net))
    if not m:
        return None
    value = float(f"{m[2]}.{m[3] or m[4] or 0}")
    return -value if m[1] == "-" else value


def descriptions(xml: str) -> dict[str, str]:
    """Each part's description and keywords, from a netlist in KiCad's XML form."""
    out = {}
    for comp in ET.fromstring(xml).findall("components/comp"):
        said = [comp.findtext("description") or ""]
        source = comp.find("libsource")
        said.append(source.get("description", "") if source is not None else "")
        said += [p.get("value", "") for p in comp.findall("property") if p.get("name") == "ki_keywords"]
        out[comp.get("ref", "")] = " ".join(dict.fromkeys(s for s in said if s))
    return out


def part_numbers(net: ratings.Netlist) -> tuple[dict[str, str], list[str]]:
    """The part number each symbol's own field states (`MPN`, `Mfr. Part #`, ...), and each Value and
    Footprint with 2 of them, which a parts file cannot hold: those are left out."""
    found: dict[str, str] = {}
    for ref, part in net.parts.items():
        for name, text in part.fields.items():
            if re.sub(r"[^a-z]", "", name.lower()) in PART_NUMBER_FIELDS and text.strip(" ~"):
                found[ref] = text.strip()
                break
    lines: dict[tuple[str, str], set[str]] = {}
    for ref, mpn in found.items():
        lines.setdefault((net.parts[ref].value, net.parts[ref].footprint), set()).add(mpn)
    split = {line for line, mpns in lines.items() if len(mpns) > 1}
    kept = {r: m for r, m in found.items() if (net.parts[r].value, net.parts[r].footprint) not in split}
    return kept, [f"{value} {footprint}: 2 part numbers in the schematic" for value, footprint in split]


def parts_file(net: ratings.Netlist, mpns: dict[str, str], columns: tuple[str, ...]) -> str:
    """A parts file from the schematic's own part numbers, in the form `ratings` reads."""
    rows = {(net.parts[r].value, net.parts[r].footprint): m for r, m in sorted(mpns.items())}
    text = io.StringIO()
    writer = csv.DictWriter(text, columns, restval="", lineterminator="\n")
    writer.writeheader()
    for (value, footprint), mpn in rows.items():
        writer.writerow({"Value": value, "Footprint": footprint, "MPN": mpn})
    return text.getvalue()


# ---------------------------------------------------------------- the proposal


def _pins(net: ratings.Netlist, ref: str) -> list[tuple[ratings.Node, str]]:
    return [(node, name) for name, nodes in net.nets.items() for node in nodes if node.ref == ref]


def _across(net: ratings.Netlist, name: str, letter: str) -> list[tuple[str, str]]:
    """The net on the other side of each 2-pin part on `name` whose reference is `letter` and digits."""
    out = []
    for node in net.nets.get(name, []):
        pins = net.parts[node.ref].pins
        if re.fullmatch(rf"{letter}\d+", node.ref) and len(pins) == 2:
            out += [(node.ref, other) for other in pins.values() if other != name]
    return out


def _regulator(net: ratings.Netlist, ref: str, found: ratings.Facts | None) -> dict | None:
    """A regulator's input and output nets, and the input range its facts state with the page. A part
    with no facts is one by its symbol's library, and its nets are by its pins' names."""
    part = net.parts[ref]
    held = found is not None and found.kind == "ic" and found.data["family"].startswith("regulator.")
    if not held and not part.symbol.startswith(REGULATOR_LIBRARY):
        return None
    inputs, outputs, switched = [], [], []
    if held:
        for pin in found.data["pins"]:
            for number in pin["numbers"]:
                name = part.pins.get(number, "")
                if not name:
                    continue
                entry = {"pin": f"{ref}.{number}", "name": pin["name"], "net": name}
                if pin["role"] == "supply":
                    if "operating" in pin:
                        entry |= {"volts": pin["operating"], "page": pin["page"]}
                    inputs.append(entry)
                elif pin["role"] == "regulated":
                    if "volts" in pin:
                        entry |= {"volts": pin["volts"], "page": pin["page"]}
                    outputs.append(entry)
                elif pin["role"] == "switched":
                    switched.append(entry)
    else:
        for node, name in _pins(net, ref):
            entry = {"pin": f"{ref}.{node.pin}", "name": node.name, "net": name}
            if _full(INPUT_PIN, node.name):
                inputs.append(entry)
            elif _full(OUTPUT_PIN, node.name):
                outputs.append(entry)
            elif _full(SWITCH_PIN, node.name):
                switched.append(entry)
    for entry in switched:
        outputs += [entry | {"net": far, "through": coil} for coil, far in _across(net, entry["net"], "L")]
    source = "no facts entry for this part, so its input range is not known: `workcenter ratings` says how"
    if held:
        source = {k: found.data["source"].get(k, "") for k in ("document", "revision", "url")}
    return {
        "part": part.value or part.symbol,
        "inputs": inputs,
        "outputs": outputs,
        "switch_nets": sorted({entry["net"] for entry in switched}),
        "source": source,
    }


def _connector(part_ref: str, footprint: str, symbol: str) -> dict | None:
    """Whether a part is a connector, by the DRC's own test, and whether it leaves the device."""
    if not layoutrules.is_connector(SimpleNamespace(ref=part_ref, footprint=footprint)):
        return None
    library = footprint.split(":")[0]
    if symbol.startswith("Device:Crystal") or library == "Crystal":
        return {"leaves": False, "why": ["a crystal, which the DRC takes for a connector by its reference"]}
    if library.startswith(OUTSIDE):
        return {"leaves": True, "why": [f"its footprint is of {library}: a cable or a plug enters there"]}
    if library.startswith(INSIDE):
        return {"leaves": False, "why": [f"its footprint is of {library}: a joint inside the device"]}
    return {
        "leaves": None,
        "why": [f"nothing on the board says it: its footprint is {footprint or 'not named'}"],
    }


def propose(
    net: ratings.Netlist,
    footprints: dict[str, str],
    words: dict[str, str],
    facts: list[ratings.Facts],
    mpns: dict[str, str],
) -> dict:
    """Every candidate with its reasons. `footprints`: each part's footprint as the board has it;
    `words`: each symbol's description."""
    of = {ref: ratings.facts_of(facts, part, mpns.get(ref, "")) for ref, part in net.parts.items()}
    ground: dict[str, dict] = {}
    power: dict[str, dict] = {}
    regulators = {r: found for r in sorted(net.parts, key=layoutrules._natural)
                  if (found := _regulator(net, r, of[r]))}  # fmt: skip
    made = {out["net"]: f"{out['pin']} regulates it" for reg in regulators.values() for out in reg["outputs"]}
    switches = {n for reg in regulators.values() for n in reg["switch_nets"]}  # they swing: no supply
    names = [n for n in net.nets if n not in switches and not last(n).startswith("unconnected-")]
    for name in sorted(names, key=layoutrules._natural):
        short, nodes = last(name), net.nets[name]
        supplied = [n for n in nodes if n.kind == "power_in"]
        grounded = [n for n in supplied if _full(GROUND_NAME, n.name)]
        fed = [n for n in supplied if n not in grounded and not n.ref.startswith("#")]
        sources = [n for n in nodes if n.kind == "power_out" and not n.ref.startswith("#")]

        def pins(found: list[ratings.Node]) -> str:
            said = ", ".join(f"{n.ref}.{n.pin} {n.name}".strip() for n in found[:4])
            return said + (f" and {len(found) - 4} more" if len(found) > 4 else "")

        why_ground = [f"its name, {short}"] if _full(GROUND_NAME, short) else []
        supply_name = _full(POWER_NAME, short) and not _full(SENSED_NAME, short)
        why_power = [f"its name, {short}"] if supply_name else []
        by_name = bool(why_ground), bool(why_power)
        why_ground += [f"it joins ground pins: {pins(grounded)}"] if grounded else []
        why_power += [f"it feeds supply pins: {pins(fed)}"] if fed else []
        why_power += [f"a power output drives it: {pins(sources)}"] if sources else []
        why_power += [made[name]] if name in made else []
        if why_ground and not by_name[1]:
            ground[name] = {"take": True, "why": why_ground}
        elif why_ground:
            said = f"{'; '.join(why_ground)}, and yet its name, {short}, is a supply's: say which it is"
            ground[name] = {"take": None, "why": [said]}
        elif why_power:
            power[name] = {"take": True, "why": why_power}
    connectors = {}
    for ref in sorted(net.parts, key=layoutrules._natural):
        part = net.parts[ref]
        found = _connector(ref, footprints.get(ref) or part.footprint, part.symbol)
        if found:
            connectors[ref] = found
    grounds = {n for n, entry in ground.items() if entry["take"]}
    protectors = {}
    for ref in sorted(net.parts, key=layoutrules._natural):
        part, why = net.parts[ref], []
        if ref in connectors or ref in regulators:
            continue
        said = " ".join((part.value, part.symbol, words.get(ref, "")))
        if part.symbol.startswith("Power_Protection:"):
            why.append(f"its symbol, {part.symbol}")
        elif PROTECTOR_PART.match(part.value) or PROTECTOR_PART.match(mpns.get(ref, "")):
            why.append(f"its part number, {mpns.get(ref) or part.value}")
        elif re.match(r"(D|TVS|Z|RV|VR|CR)\d", ref) and PROTECTOR_WORDS.search(said.replace("_", " ")):
            why.append(f"its words, {said.strip()}")
        elif of[ref] is not None and of[ref].kind == "diode.clamp":
            why.append(f"its facts, {of[ref].where}: a clamp diode")
        joined = set(part.pins.values())
        guards = sorted(
            {
                f"{n.ref}.{n.pin} {name}"
                for name in joined - grounds
                for n in net.nets[name]
                if n.ref in connectors
            },
            key=layoutrules._natural,
        )
        if why and joined & grounds and guards:
            why.append(f"it joins {', '.join(guards)} to {', '.join(sorted(joined & grounds))}")
            protectors[ref] = {"take": True, "why": why}
    nets, loads = {}, {}
    for name, entry in ground.items():
        if entry["take"]:
            said = "the board's reference, 0 V: every other voltage is stated against it"
            nets[name] = {"volts": [0, 0], "source": said, "why": entry["why"]}

    def driver(name: str) -> str:
        if name in made:
            return made[name]
        out = [n for n in net.nets[name] if n.kind in DRIVES and n.ref not in connectors]
        return f"{out[0].ref}.{out[0].pin} {out[0].name}".strip() + " drives it" if out else ""

    asked = set(power)
    for ref in connectors:
        for pin, name in sorted(net.parts[ref].pins.items(), key=lambda p: layoutrules._natural(p[0])):
            if name in ground or last(name).startswith("unconnected-"):
                continue
            if by := driver(name):
                loads[f"{ref}.{pin}"] = {
                    "amps": None,
                    "source": "",
                    "why": [f"a load may stand behind it on {name}: {by}"],
                }
            else:
                asked.add(name)
    for name in sorted(asked, key=layoutrules._natural):
        if driver(name):
            continue
        behind = [f"{n.ref}.{n.pin}" for n in net.nets[name] if n.ref in connectors]
        why = [f"nothing on the board drives it; it stands on {', '.join(behind)}" if behind
               else "nothing the netlist names drives it"]  # fmt: skip
        if (volts := named_volts(name)) is not None:
            why.append(f"its name says {volts:g} V, and no tolerance")
        for reg in regulators.values():
            why += [
                f"{i['pin']} {i['name']} works from {i['volts'][0]:g} V to {i['volts'][1]:g} V "
                f"({reg['source']['document']}, {ratings._p(i['page'])})"
                for i in reg["inputs"]
                if i["net"] == name and "volts" in i
            ]
        nets[name] = {"volts": None, "source": "", "why": why}
    return {
        "ground": ground,
        "power": power,
        "connectors": connectors,
        "protectors": protectors,
        "regulators": regulators,
        "nets": nets,
        "loads": loads,
        "packs": {"ratings": RATINGS_PACK, "layout": list(LAYOUT_PACKS)},
    }


def made_from(project) -> dict[str, str]:
    """The SHA256 of each file of the drawing a proposal was read from."""
    files = sorted(project.dir.rglob("*.kicad_sch")) if project.sch else []
    files = [f for f in files if "build" not in f.relative_to(project.dir).parts]
    files += [project.pcb] if project.pcb else []
    return {f.relative_to(project.dir).as_posix(): hashlib.sha256(f.read_bytes()).hexdigest() for f in files}


def proposal_text(project, body: dict) -> str:
    head = {"format": FORMAT, "project": project.name, "how": HOW, "made_from": made_from(project)}
    return json.dumps(head | body, indent=2, ensure_ascii=False) + "\n"


# ---------------------------------------------------------------- the engineer's file

SECTIONS = {
    "ground": ("take",),
    "power": ("take",),
    "connectors": ("leaves",),
    "protectors": ("take",),
    "nets": ("volts", "source"),
    "loads": ("amps", "source"),
}


def read_proposal(path: Path) -> dict:
    """The proposal as the engineer left it. A word that is not true, false or null, or a section that is
    not there, is refused with its place."""
    name = path.name
    data = ratings._keys(
        name,
        ratings._json(path),
        ("format", "project", "made_from", *SECTIONS, "packs"),
        ("how", "regulators"),
    )
    if data["format"] != FORMAT:
        raise Refusal(f"{name}: format: {data['format']!r} is not {FORMAT}: run `review --propose` again")
    for section, keys in SECTIONS.items():
        for key, entry in ratings._object(f"{name}: {section}", data[section], "name").items():
            at = f"{name}: {section}: {key}"
            ratings._keys(at, entry, keys, ("why",))
            for word in ("take", "leaves"):
                if word in keys and not (entry[word] is None or isinstance(entry[word], bool)):
                    raise Refusal(f"{at}: {word}: {entry[word]!r} is not true, false or null")
            value = entry.get("volts", entry.get("amps"))
            if "source" in keys and value is not None and not str(entry["source"] or "").strip():
                raise Refusal(
                    f"{at}: a value stands there and `source` is blank: name the document or the requirement"
                )
    packs = ratings._keys(f"{name}: packs", data["packs"], ("ratings", "layout"))
    if packs["layout"]:
        ratings._names(f"{name}: packs: layout", packs["layout"])
    return data


def _load(path: Path) -> dict:
    data = ratings._json(path) if path.is_file() else {}
    if not isinstance(data, dict):
        raise Refusal(f"{path.name}: an object is asked")
    return data


def _why(entry: dict) -> str:
    why = entry.get("why")
    return "; ".join(str(w) for w in why) if isinstance(why, list) else str(why or "")


def open_items(project, data: dict) -> list[str]:
    """What the proposal names and neither project file states yet, 1 line each. An item the engineer
    set to false is settled."""
    stated, rules = _load(project.dir / RATINGS), _load(project.dir / RULES)
    held = {last(n) for n in stated.get("nets", {})}
    out = []
    for key in ("ground", "power"):
        known = {last(n) for n in rules.get(key, [])}
        out += [f"{key} net {n}: {_why(e)}" for n, e in data[key].items()
                if e["take"] is not False and last(n) not in known]  # fmt: skip
    said = {**rules.get("connectors", {}), **dict.fromkeys(rules.get("inside", []))}
    for ref, entry in data["connectors"].items():
        if ref not in said:
            how = {True: "leaves the device", False: "stays inside", None: "leaves the device or not?"}
            out.append(f"connector {ref} {how[entry['leaves']]}: {_why(entry)}")
    out += [f"ESD protector {r}: {_why(e)}" for r, e in data["protectors"].items()
            if e["take"] is not False and r not in rules.get("protectors", {})]  # fmt: skip
    out += [f"voltage of {n}: {_why(e)}" for n, e in data["nets"].items() if last(n) not in held]
    out += [f"load on {p}: {_why(e)}" for p, e in data["loads"].items() if p not in stated.get("parts", {})]
    return out


def accept(project, data: dict, net: ratings.Netlist, board: boardrules.Board | None, day: str, work: Path):
    """The 2 project files with what the engineer confirmed, and what was left out: ({file: its text},
    lines). An entry the project's files hold already stays as it is. Refuses what the commands that
    read the files would refuse, before anything is written; `work` takes the copies they are read from."""
    now = made_from(project)
    if data["made_from"] != now:
        changed = sorted(k for k in {*now, *data["made_from"]} if now.get(k) != data["made_from"].get(k))
        raise Refusal(
            f"the proposal was made before {', '.join(changed)} changed: run "
            f"`review {project.dir} --propose` and correct the new one"
        )
    lines: list[str] = []
    stated = _load(project.dir / RATINGS)
    stated.setdefault("pack", data["packs"]["ratings"])
    nets, parts = stated.setdefault("nets", {}), stated.setdefault("parts", {})
    by = f"confirmed with `workcenter review --accept` on {day}: "
    for section, target, key in (("nets", nets, "volts"), ("loads", parts, "amps")):
        same = {last(n) for n in target} if section == "nets" else set(target)
        for name, entry in data[section].items():
            if (last(name) if section == "nets" else name) in same:
                lines.append(f"{name}: {RATINGS} states it already: kept as it is")
            elif entry[key] is None:
                lines.append(f"{name}: no {key} written: left out")
            else:
                target[name] = {key: entry[key], "source": by + str(entry["source"]).strip()}
    if not parts:
        del stated["parts"]
    texts = {RATINGS: stated}
    if board is not None and data["packs"]["layout"]:
        rules = _load(project.dir / RULES)

        def add(key: str, names: list[str]) -> None:
            kept = rules.setdefault(key, [])
            kept += [n for n in names if n not in kept]

        def on_board(names: list[str]) -> list[str]:
            """The schematic's net names as the board writes them: a local label's has its sheet's slash."""
            return [n if n in board.nets else f"/{n}" for n in names]

        leaves = {r: _why(e) for r, e in data["connectors"].items() if e["leaves"]}
        if not leaves and not rules.get("connectors"):
            lines.append(f"no connector leaves the device: {RULES} is not written")
        else:
            add("layout", data["packs"]["layout"])
            guards = {r: _why(e) for r, e in data["protectors"].items() if e["take"]}
            for key, found in (("connectors", leaves), ("protectors", guards)):
                kept = rules.setdefault(key, {})
                for ref, why in found.items():
                    kept.setdefault(ref, by + (why or "named by the engineer"))
            add("inside", [r for r, e in data["connectors"].items() if e["leaves"] is False])
            for key in ("ground", "power"):
                add(key, on_board([n for n, e in data[key].items() if e["take"]]))
            texts[RULES] = rules
    for section, word in (("ground", "take"), ("connectors", "leaves")):
        lines += [f"{n}: {word} is null: left out" for n, e in data[section].items() if e[word] is None]
    out = {name: json.dumps(value, indent=2, ensure_ascii=False) + "\n" for name, value in texts.items()}
    for name, text in out.items():
        (work / name).write_text(text, encoding="utf-8")
    ratings.read_project(work / RATINGS, net)
    if RULES in texts:
        boardrules.project_keys(texts[RULES])
        for name in texts[RULES].get("layout", []):
            path, _ = boardrules.find_pack(name, project.dir)
            layoutrules.stated(board, layoutrules.read_pack(path), texts[RULES])
    return out, lines
