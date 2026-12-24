"""`workcenter feasible <spec>`: whether a product can exist, before any design work.

The spec (`feasibility.json`, its keys in rules/feasibility/README.md) states the power sources, the
loads, the size, the interfaces and the environment. Each hard constraint is checked against a table of
limits that each name their document (rules/feasibility/limits.json), and the answer is FEASIBLE, or
INFEASIBLE with what is required, what is available, the shortfall as a factor and ranked relaxations,
each worked out on the spec and judged again before it is offered.

A check is a necessary condition: INFEASIBLE holds whatever the design, FEASIBLE says that no limit of
the table forbids it. The same spec gives the same bytes: no clock, no network, no engine. Standard
library only.
"""

from __future__ import annotations

import copy
import functools
import json
import math
from dataclasses import dataclass, field
from pathlib import Path

import hostos
import ratings
from ratings import Refusal

ROOT = Path(__file__).resolve().parents[1]
RULES = ROOT / "rules" / "feasibility"
INDEX = ROOT / "rules" / "references" / "index.json"
AIR = ROOT / "rules" / "copper" / "materials.json"
SPEC_FILE = "feasibility.json"
# Decimal steps of a stated number (0.1 V, 0.01 A) do not add up in binary: 5 x 0.97 A x 20 V is 97 W
# with an error in the 16th digit, which is no shortfall.
SAME = 1e-9
# The checks no wish bends: limits of physics, of a standard or of a part.
UNBENDING = ("power", "battery-power", "voltage", "temperature")

TOP = ("product", "sources", "loads")
TOP_MAY = ("runtime_h", "size", "interfaces", "environment", "converters", "soft")
SOURCE_KEYS = {
    "port": (("name", "port"), ("count", "limit_w", "connector", "contacts")),
    "dc": (("name", "volts", "amps"), ("volts_max", "connector", "contacts")),
    "battery": (("name", "cell", "series", "parallel"), ("connector", "contacts")),
}
LOAD_KEYS = {
    "watts": (("name", "watts"), ()),
    "amps": (("name", "volts", "amps"), ()),
    "motor": (("name", "motor"), ()),
    "port": (("name", "port"), ()),
}
LOAD_MAY = ("count", "duty", "efficiency")
CONNECTOR_KEYS = ("label", "amps", "volts", "celsius", "sheet")
CELL_KEYS = ("label", "volts", "wh", "amps", "discharge_celsius", "charge_celsius", "diameter_mm")
CELL_KEYS += ("height_mm", "sheet")


@dataclass
class Check:
    id: str
    ok: bool
    required: str
    available: str
    short: str  # `~20.8x`, or degrees where a factor of temperatures says nothing
    factor: float | None  # how far over the limit, the worst first; None for a temperature
    hard: bool = True
    cites: list[tuple[str, str]] = field(default_factory=list)  # (index id or the spec's sheet, where)


@dataclass
class Source:
    name: str
    kind: str  # port, dc, battery
    volts: float
    volts_max: float
    watts: float  # what it gives, its connector's contacts counted
    label: str
    each: float  # what 1 of its ports gives
    held: str  # the connector that holds it under its own limit, or ""
    connector: dict | None
    cites: list[tuple[str, str]]
    needs: dict | None = None
    cell: dict | None = None
    cells: int = 0


# ---------------------------------------------------------------- numbers as a reader takes them


def _round(value: float) -> tuple[str, bool]:
    """3 significant digits, no exponent, and whether that changed the number."""
    if value == 0:
        return "0", False
    digits = 2 - math.floor(math.log10(abs(value)))
    near = round(value, digits)
    text = f"{near:.{max(digits, 0)}f}"
    return (text.rstrip("0").rstrip(".") if "." in text else text), abs(near - value) > SAME * abs(value)


def show(value: float, unit: str) -> str:
    """`~5.12 kW`: 3 digits, with a `~` where they are not the whole number."""
    if unit == "W" and abs(value) >= 1000:
        value, unit = value / 1000, "kW"
    text, cut = _round(value)
    gap = "" if unit in ("x", "") else " "
    return f"{'~' if cut else ''}{text}{gap}{unit}"


def hours(value: float) -> str:
    return show(value, "h") if value >= 1 else show(value * 60, "minutes")


def over(required: float, available: float) -> bool:
    return required > available * (1 + SAME)


def factor(required: float, available: float) -> tuple[str, float]:
    return show(required / available, "x"), required / available


# ---------------------------------------------------------------- the tables and the spec


def tables() -> dict:
    return ratings._json(RULES / "limits.json")


def _pick(where: str, name: object, table: dict, own: tuple[str, ...] = ()) -> dict:
    """A row by its name, or the spec's own row with the sheet its numbers were read from."""
    if isinstance(name, dict) and own:
        row = dict(ratings._keys(where, name, own))
        for key, value in row.items():
            if key in ("label", "sheet"):
                ratings._text(f"{where}: {key}", value)
            elif key.endswith("celsius"):
                ratings._span(f"{where}: {key}", value)
            else:
                ratings._number(f"{where}: {key}", value, above=0)
        return {**row, "document": row["sheet"], "where": "as the spec states it"}
    if not isinstance(name, str) or name not in table:
        more = f", or an object with {', '.join(own)}" if own else ""
        raise Refusal(f"{where}: {json.dumps(name)} is not in the table; it holds {', '.join(table)}{more}")
    return table[name]


def _count(where: str, value: object) -> int:
    if isinstance(value, bool) or not isinstance(value, int) or not 1 <= value <= 10**6:
        raise Refusal(f"{where}: a whole number from 1 is asked")
    return value


def _positive(where: str, value: object, most: float | None = None) -> float:
    return ratings._number(where, value, above=0, most=most)


def _shape(where: str, item: object, shapes: dict, may: tuple[str, ...] = ()) -> str:
    """Which of the shapes an item has, by the 1 key that tells them apart."""
    if not isinstance(item, dict):
        raise Refusal(f"{where}: an object is asked")
    found = [kind for kind in shapes if (kind if kind not in ("dc", "battery") else "kind") in item]
    if "kind" in item:
        found = [item["kind"]] if item["kind"] in ("dc", "battery") and item["kind"] in shapes else []
    if len(found) != 1:
        tag = {"dc": 'kind "dc", ', "battery": 'kind "battery", '}
        asked = "; ".join(tag.get(kind, "") + ", ".join(keys) for kind, (keys, _) in shapes.items())
        raise Refusal(f"{where}: 1 of these is asked: {asked}")
    must, extra = shapes[found[0]]
    if found[0] in ("dc", "battery"):
        must = ("kind", *must)
    ratings._keys(where, item, must, (*extra, *may))
    ratings._text(f"{where}: name", item["name"])
    return found[0]


def read_sources(spec: dict, table: dict) -> list[Source]:
    out = []
    for i, item in enumerate(_list("sources", spec["sources"]), start=1):
        at = f"sources {i}"
        kind = _shape(at, item, SOURCE_KEYS)
        cell, cells, needs = None, 0, None
        if kind == "port":
            row = _pick(f"{at}: port", item["port"], table["ports"])
            count = _count(f"{at}: count", item.get("count", 1))
            volts = volts_max = row["volts"]
            watts, label = row["watts"], row["label"]
            if "limit_w" in item:
                stated = _positive(f"{at}: limit_w", item["limit_w"])
                if over(stated, watts):
                    raise Refusal(
                        f"{at}: limit_w: {show(stated, 'W')} is over the {show(watts, 'W')} a "
                        f"{label} gives at most; name the port that gives it, or leave limit_w out"
                    )
                watts, label = stated, f"{label}, a source of {show(stated, 'W')}"
            cites, needs = [(row["document"], row["where"])], row.get("needs")
        elif kind == "dc":
            count = 1
            volts = _positive(f"{at}: volts", item["volts"])
            volts_max = _positive(f"{at}: volts_max", item.get("volts_max", volts))
            if volts_max < volts:
                raise Refusal(f"{at}: volts_max is under volts, the least voltage of the input")
            watts = volts * _positive(f"{at}: amps", item["amps"])
            label, cites = item["name"], []
        else:
            cell = _pick(f"{at}: cell", item["cell"], table["cells"], CELL_KEYS)
            series, parallel = (_count(f"{at}: {k}", item[k]) for k in ("series", "parallel"))
            count, cells = 1, series * parallel
            volts = volts_max = series * cell["volts"]
            watts = cells * cell["volts"] * cell["amps"]
            label, cites = f"{cells} x {cell['label']}", [(cell["document"], cell["where"])]
        connector, held = None, ""
        if "contacts" in item and "connector" not in item:
            raise Refusal(f"{at}: contacts: name the connector whose contacts share the current")
        if "connector" in item:
            connector = _pick(f"{at}: connector", item["connector"], table["connectors"], CONNECTOR_KEYS)
            contacts = _count(f"{at}: contacts", item.get("contacts", 1))
            most = volts * connector["amps"] * contacts
            if over(watts, most):
                watts = most
                amps = show(connector["amps"] * contacts, "A")
                held = f"{connector['label']}: {amps} at {show(volts, 'V')}"
                cites = [*cites, (connector["document"], connector["where"])]
        label = f"{count} x {label}" if count > 1 else label
        out.append(
            Source(
                item["name"], kind, volts, volts_max, watts * count, label, watts, held, connector, cites,
                needs, cell, cells,
            )
        )  # fmt: skip
    return out


@dataclass
class Load:
    name: str
    watts: float  # every one of them on, at the source's side
    mean: float  # with its duty
    motor: dict | None
    volts: float
    share: float  # count / efficiency: the watts at the source for 1 W of 1 load


def read_loads(spec: dict, table: dict) -> list[Load]:
    out = []
    for i, item in enumerate(_list("loads", spec["loads"]), start=1):
        at = f"loads {i}"
        kind = _shape(at, item, LOAD_KEYS, LOAD_MAY)
        count = _count(f"{at}: count", item.get("count", 1))
        duty = _positive(f"{at}: duty", item.get("duty", 1), most=1)
        efficiency = _positive(f"{at}: efficiency", item.get("efficiency", 1), most=1)
        motor, volts = None, 0.0
        if kind == "watts":
            each = _positive(f"{at}: watts", item["watts"])
        elif kind == "amps":
            volts = _positive(f"{at}: volts", item["volts"])
            each = volts * _positive(f"{at}: amps", item["amps"])
        elif kind == "port":
            row = _pick(f"{at}: port", item["port"], table["ports"])
            each, volts = row["watts"], row["volts"]
        else:
            motor = ratings._keys(f"{at}: motor", item["motor"], ("volts",), ("stall_amps", "limit_amps"))
            volts = _positive(f"{at}: motor: volts", motor["volts"])
            amps = [
                _positive(f"{at}: motor: {k}", motor[k]) for k in ("stall_amps", "limit_amps") if k in motor
            ]
            if not amps:
                raise Refusal(
                    f"{at}: motor: state stall_amps, from the motor maker's sheet, or limit_amps, the "
                    "current its driver holds it to: a motor's running current says nothing of its stall"
                )
            each = volts * min(amps)
        share = count / efficiency
        out.append(Load(item["name"], each * share, each * share * duty, motor, volts, share))
    return out


def _list(where: str, value: object) -> list:
    if not isinstance(value, list) or not value:
        raise Refusal(f"{where}: a list with 1 entry at least is asked")
    return value


# ---------------------------------------------------------------- the checks


def judge(spec: object, table: dict) -> tuple[list[Check], list[str]]:
    """Each check of the spec, and the lines of guidance that turn no verdict."""
    ratings._keys("spec", spec, TOP, TOP_MAY)
    ratings._text("product", spec["product"])
    sources, loads = read_sources(spec, table), read_loads(spec, table)
    names = [s.name for s in sources] + [x.name for x in loads]
    for name in names:
        if names.count(name) > 1:
            raise Refusal(f"name `{name}` stands {names.count(name)} times among the sources and the loads")
    soft = ratings._object("soft", spec.get("soft", {}), "wish")
    for key, wish in soft.items():
        ratings._text(f"soft: {key}", wish)
        if key in UNBENDING:
            raise Refusal(f"soft: {key} is a limit of physics or of a part, and no wish bends it")
    checks = [power_check("power", sources, loads)]
    batteries = [s for s in sources if s.kind == "battery"]
    if "runtime_h" in spec:
        runtime = _positive("runtime_h", spec["runtime_h"])
        if not batteries:
            raise Refusal("runtime_h: no source is a battery; add 1, or leave runtime_h out")
        if len(batteries) < len(sources):
            checks.append(power_check("battery-power", batteries, loads))
        need, have = sum(x.mean for x in loads) * runtime, sum(s.cells * s.cell["wh"] for s in batteries)
        checks.append(
            Check("energy", not over(need, have), f"{show(need, 'Wh')} for {hours(runtime)} on 1 charge",
                  f"{show(have, 'Wh')} ({', '.join(s.label for s in batteries)})", *factor(need, have),
                  cites=[c for s in batteries for c in s.cites[:1]])
        )  # fmt: skip
    for s in sources:
        if s.connector and over(s.volts_max, s.connector["volts"]):
            checks.append(
                Check("voltage", False, f"{show(s.volts_max, 'V')} at {s.name}",
                      f"{show(s.connector['volts'], 'V')} rated ({s.connector['label']})",
                      *factor(s.volts_max, s.connector["volts"]),
                      cites=[(s.connector["document"], s.connector["where"])])
            )  # fmt: skip
    guides = [
        f"{s.name}: over {show(s.needs['over_watts'], 'W')} it needs {s.needs['says']}"
        for s in sources
        if s.needs and over(s.each, s.needs["over_watts"])
    ]
    if "environment" in spec:
        checks += temperature_checks(spec["environment"], sources, guides)
    if "size" in spec:
        checks += size_check(spec, batteries, guides)
    for i, item in enumerate(_list("interfaces", spec["interfaces"]) if "interfaces" in spec else [], 1):
        at = f"interfaces {i}"
        ratings._keys(at, item, ("name", "interface", "mbps"))
        row = _pick(f"{at}: interface", item["interface"], table["interfaces"])
        need = _positive(f"{at}: mbps", item["mbps"])
        checks.append(
            Check("rate", not over(need, row["mbps"]),
                  f"{show(need, 'Mb/s')} for {ratings._text(f'{at}: name', item['name'])}",
                  f"{show(row['mbps'], 'Mb/s')} signaled ({row['label']})", *factor(need, row["mbps"]),
                  cites=[(row["document"], row["where"])])
        )  # fmt: skip
    for i, item in enumerate(_list("converters", spec["converters"]) if "converters" in spec else [], 1):
        at = f"converters {i}"
        ratings._keys(at, item, ("name", "topology", "watts"))
        row = _pick(f"{at}: topology", item["topology"], table["topologies"])
        need = _positive(f"{at}: watts", item["watts"])
        if over(need, row["watts"]):
            guides.append(
                f"{ratings._text(f'{at}: name', item['name'])}: {show(need, 'W')} from a {row['label']}; the "
                f"maker's note gives it to {show(row['watts'], 'W')} [{cite(row['document'], row['where'])}]"
            )
    for check in checks:
        check.hard = check.id not in soft
    return checks, guides


def power_check(name: str, sources: list[Source], loads: list[Load]) -> Check:
    need, have = sum(x.watts for x in loads), sum(s.watts for s in sources)
    steady = all(x.motor is None and x.mean == x.watts for x in loads)
    most = max(loads, key=lambda x: x.watts)
    what = "continuous" if steady else f"with every load on (most: {most.name}, {show(most.watts, 'W')})"
    given = " + ".join(f"{s.label}{f', held by {s.held}' if s.held else ''}" for s in sources)
    alone = " on the battery alone" if name == "battery-power" else ""
    return Check(name, not over(need, have), f"{show(need, 'W')} {what}{alone}",
                 f"{show(have, 'W')} max ({given})", *factor(need, have),
                 cites=[c for s in sources for c in s.cites])  # fmt: skip


def temperature_checks(environment: object, sources: list[Source], guides: list[str]) -> list[Check]:
    ratings._keys("environment", environment, ("celsius",))
    low, high = ratings._span("environment: celsius", environment["celsius"])
    out = []
    parts = [(s, s.connector, "celsius") for s in sources if s.connector]
    parts += [(s, s.cell, "discharge_celsius") for s in sources if s.cell]
    for s, part, key in parts:
        least, greatest = part[key]
        gap = max(least - low, high - greatest, 0)
        out.append(
            Check("temperature", gap <= 0, f"{low:g} to {high:g} C ({s.name})",
                  f"{least:g} to {greatest:g} C ({part['label']})", f"{gap:g} C", None,
                  cites=[(part["document"], part["where"])])
        )  # fmt: skip
        if part is s.cell and (low < part["charge_celsius"][0] or high > part["charge_celsius"][1]):
            a, b = part["charge_celsius"]
            guides.append(f"{s.name}: {part['label']} takes charge from {a:g} to {b:g} C alone")
    return out


def size_check(spec: dict, batteries: list[Source], guides: list[str]) -> list[Check]:
    size = ratings._keys("size", spec["size"], ("w_mm", "h_mm"), ("d_mm", "heat_w", "board_celsius"))
    side = {k: _positive(f"size: {k}", v) for k, v in size.items()}
    if ("heat_w" in side) != ("board_celsius" in side) or ("heat_w" in side and "environment" not in spec):
        raise Refusal("size: heat_w, board_celsius and environment are stated together")
    if "heat_w" in side:
        air = ratings._json(AIR)["air_natural_convection"]
        rise = side["board_celsius"] - spec["environment"]["celsius"][1]
        most = air["value"] * 2 * side["w_mm"] * side["h_mm"] * 1e-6 * max(rise, 0)
        if over(side["heat_w"], most):
            guides.append(
                f"heat: {show(side['heat_w'], 'W')} in the board; still air takes about "
                f"{show(most, 'W')} off its 2 faces at {side['board_celsius']:g} C "
                f"[{cite(air['document'], air['where'])}]"
            )
    if not batteries:
        return []
    if "d_mm" not in side:
        guides.append("size: not judged: d_mm is not stated, and the cells take a volume")
        return []
    need = sum(s.cells * math.pi / 4 * s.cell["diameter_mm"] ** 2 * s.cell["height_mm"] for s in batteries)
    have = side["w_mm"] * side["h_mm"] * side["d_mm"]
    return [
        Check("size", not over(need, have),
              f"{show(need / 1000, 'cm3')} of cells ({', '.join(s.label for s in batteries)})",
              f"{show(have / 1000, 'cm3')} in the product", *factor(need, have),
              cites=[c for s in batteries for c in s.cites[:1]])
    ]  # fmt: skip


# ---------------------------------------------------------------- the relaxations


def _up(value: float) -> int:
    return math.ceil(value * (1 - SAME))


def _down(value: float, step: int = 100) -> float:
    return math.floor(value * step * (1 + SAME)) / step


def offers(kind: str, spec: dict, table: dict) -> list[tuple[dict, dict]]:
    """The changed specs 1 kind of relaxation can give, the least change first, each with the numbers
    its texts name. The caller judges each and keeps the first that clears a check."""
    sources, loads = read_sources(spec, table), read_loads(spec, table)
    need, have = sum(x.watts for x in loads), sum(s.watts for s in sources)
    mean = sum(x.mean for x in loads)
    alone = sum(s.watts for s in sources if s.kind == "battery")
    limit = min(have, alone) if "runtime_h" in spec else have
    new = copy.deepcopy(spec)
    out = []
    if kind == "cap-motors":
        motors = [i for i, x in enumerate(loads) if x.motor]
        others = need - sum(loads[i].watts for i in motors)
        amps = _down((limit - others) / sum(loads[i].volts * loads[i].share for i in motors)) if motors else 0
        if amps > 0:
            for i in motors:
                motor = new["loads"][i]["motor"]
                motor["limit_amps"] = min(amps, motor.get("limit_amps", amps))  # a stated cap stays
            stalls = [x.motor["stall_amps"] for x in loads if x.motor and "stall_amps" in x.motor]
            drawn = max(stalls or [x.motor["limit_amps"] for x in loads if x.motor])
            share = {"share": show(100 * amps / drawn, "%"), "of": "stall" if stalls else "present"}
            out.append((new, {"amps": show(amps, "A"), **share}))
    elif kind == "higher-usb-level":
        for i, item in enumerate(spec["sources"]):
            for port, row in table["ports"].items():
                if sources[i].kind == "port" and row["watts"] > table["ports"][item["port"]]["watts"]:
                    new = copy.deepcopy(spec)
                    new["sources"][i]["port"] = port
                    new["sources"][i].pop("limit_w", None)
                    needs = row["needs"]["says"] if "needs" in row else "a source that gives it"
                    out.append((new, {"label": f"{row['label']}, {show(row['watts'], 'W')}", "needs": needs}))
    elif kind == "larger-connector":
        for i, s in enumerate(sources):
            for name, row in sorted(table["connectors"].items(), key=lambda x: x[1]["amps"]):
                if s.kind == "port" or row.get("usb"):
                    continue  # a USB source keeps its receptacle, and no other source takes 1
                if s.connector and row["amps"] >= s.connector["amps"]:
                    new = copy.deepcopy(spec)
                    new["sources"][i]["connector"] = name
                    texts = {"label": row["label"], "source": s.name, "amps": show(row["amps"], "A")}
                    out.append((new, texts))
    elif kind == "dc-input":
        volts = max([s.volts for s in sources] + [x.volts for x in loads])
        amps = need / volts
        fits = [r for r in table["connectors"].values() if not r.get("usb") and r["amps"] >= amps]
        fits = [r for r in fits if r["volts"] >= volts]
        best = min(fits, key=lambda r: r["amps"])["label"] if fits else ""
        carrier = f"{best} carries it" if best else "no connector of the table carries it on 1 contact"
        new["sources"].append({"name": "added input", "kind": "dc", "volts": volts, "amps": amps})
        out.append((new, {"amps": show(amps, "A"), "volts": show(volts, "V"), "carrier": carrier}))
    elif kind == "battery" and not alone:
        name, cell = next(iter(table["cells"].items()))
        cells = max(_up(need / (cell["volts"] * cell["amps"])), 1)
        new["sources"].append(
            {"name": "added pack", "kind": "battery", "cell": name, "series": cells, "parallel": 1}
        )
        texts = {"source": " and ".join(s.name for s in sources), "cell": cell["label"], "cells": cells}
        out.append((new, {**texts, "runtime": hours(cells * cell["wh"] / mean)}))
    elif kind == "more-cells":
        for i, s in enumerate(sources):
            if s.kind == "battery":
                item, one = new["sources"][i], s.cells // spec["sources"][i]["parallel"]
                want = need / (s.cell["volts"] * s.cell["amps"])
                want = max(want, mean * spec.get("runtime_h", 0) / s.cell["wh"])
                item["parallel"] = _up(want / one)
                texts = {"parallel": item["parallel"], "more": item["parallel"] * one - s.cells}
                out.append((new, texts))
                break
    elif kind == "shorter-runtime":
        held = _down(sum(s.cells * s.cell["wh"] for s in sources if s.kind == "battery") / mean, 1000)
        if held > 0:
            new["runtime_h"] = held
            out.append((new, {"runtime": hours(held), "lost": hours(spec["runtime_h"] - held)}))
    elif kind == "faster-interface":
        rows = sorted(table["interfaces"].items(), key=lambda x: x[1]["mbps"])
        labels, which = [], []
        for item in new["interfaces"]:
            if over(item["mbps"], table["interfaces"][item["interface"]]["mbps"]):
                fast = [(k, r) for k, r in rows if r["mbps"] >= item["mbps"]]
                if not fast:
                    return []
                item["interface"] = fast[0][0]
                labels.append(fast[0][1]["label"])
                which.append(item["name"])
        out.append((new, {"label": " and ".join(labels), "interface": " and ".join(which)}))
    elif kind == "larger-box":
        volume = sum(s.cells * math.pi / 4 * s.cell["diameter_mm"] ** 2 * s.cell["height_mm"]
                     for s in sources if s.kind == "battery")  # fmt: skip
        deep = math.ceil(volume / (spec["size"]["w_mm"] * spec["size"]["h_mm"]))
        new["size"]["d_mm"] = deep
        out.append((new, {"deep": f"{deep} mm"}))
    elif kind == "narrow-environment":
        spans = [s.connector["celsius"] for s in sources if s.connector]
        spans += [s.cell["discharge_celsius"] for s in sources if s.cell]
        low, high = spec["environment"]["celsius"]
        low, high = max([low] + [a for a, _ in spans]), min([high] + [b for _, b in spans])
        if low < high:
            new["environment"]["celsius"] = [low, high]
            out.append((new, {"least": f"{low:g}", "greatest": f"{high:g} C"}))
    elif kind == "scale-loads":
        for item, load in zip(new["loads"], loads, strict=True):
            for key in ("motor", "volts", "amps", "port", "count", "efficiency"):
                item.pop(key, None)
            item["watts"] = load.watts * limit / need
        out.append((new, {"watts": show(limit, "W")}))
    return out


def failing(checks: list[Check]) -> dict[str, int]:
    """The hard checks that fail, each with how many times (2 parts can miss 1 temperature)."""
    ids = [c.id for c in checks if c.hard and not c.ok]
    return {name: ids.count(name) for name in ids}


def relax(spec: dict, table: dict, bad: dict[str, int]) -> list[dict]:
    """The ranked relaxations of a spec: each clears 1 failing check at least and fails no new one."""
    out = []
    for row in ratings._json(RULES / "relaxations.json")["relaxations"]:
        if not set(row["for"]) & set(bad):
            continue
        for new, texts in offers(row["id"], spec, table):
            left = failing(judge(new, table)[0])
            gone = [name for name in bad if name not in left]
            if not set(gone) & set(row["for"]) or any(n > bad.get(name, 0) for name, n in left.items()):
                continue
            entry = {k: row[k].format(**texts) for k in ("says", "cost")}
            out.append({"id": row["id"], **entry, "clears": gone, "leaves": list(left), "spec": new})
            break
    return out


# ---------------------------------------------------------------- the report


@functools.cache
def documents() -> dict[str, dict]:
    return {doc["id"]: doc for doc in ratings._json(INDEX)["documents"]}


def cite(document: str, where: str) -> str:
    """A document as the index names it and where in it; a sheet the spec names, as written."""
    if document not in documents():
        return f"{document}: {where}"
    doc = documents()[document]
    return f"{doc.get('issuer', doc.get('maker'))}, {doc['title']}, {doc['revision']}: {where}"


def answer(spec: object) -> dict:
    """The verdict and what stands behind it, as `--json` prints it."""
    table = tables()
    checks, guides = judge(spec, table)
    bad = failing(checks)
    return {
        "verdict": "INFEASIBLE" if bad else "FEASIBLE",
        "checks": [
            {"check": c.id, "ok": c.ok, "hard": c.hard, "required": c.required, "available": c.available,
             "factor": c.factor, "short_by": "" if c.ok else c.short,
             "sources": list(dict.fromkeys(cite(*x) for x in c.cites))}
            for c in sorted(checks, key=lambda c: (c.ok, not c.hard, -(c.factor or 0)))
        ],
        "relaxations": relax(spec, table, bad) if bad else [],
        "guides": guides,
        "soft": {key: spec["soft"][key] for key in sorted(spec.get("soft", {}))},
    }  # fmt: skip


def lines(found: dict) -> list[str]:
    out = [found["verdict"]]
    failed = [c for c in found["checks"] if not c["ok"] and c["hard"]]
    for check in failed or [c for c in found["checks"] if c["check"] == "power"]:
        out += [f"  required:  {check['required']}", f"  available: {check['available']}"]
        if not check["ok"]:
            out.append(f"  short by:  {check['short_by']}")
        elif check["factor"]:
            left = max(100 * (1 - check["factor"]), 0)
            out.append(f"  left:      {show(left, '%')} for every loss of conversion")
        out.append("")
    if failed:
        out.append("  Ranked relaxations:")
        wide = max((len(r["says"]) for r in found["relaxations"]), default=0)
        for n, r in enumerate(found["relaxations"], start=1):
            left = f"; {', '.join(r['leaves'])} still short" if r["leaves"] else ""
            out.append(f"  {f'{n}.':3}{r['says']:{wide}}  cost: {r['cost']}{left}")
        if not found["relaxations"]:
            out.append("  none that 1 change gives: change 2 of the lines above")
        out.append("")
    out.append("  Checks:")
    for c in found["checks"]:
        word = "ok" if c["ok"] else "short" if c["hard"] else "bends"
        out.append(f"  {word:6}{c['check']}: {c['required']}, of {c['available']}")
        out += [f"        {source}" for source in c["sources"]]
    out += [f"  guide {text}" for text in found["guides"]]
    out += [f"  soft  {key}: {text}" for key, text in found["soft"].items()]
    return out


def spec_path(target: str) -> Path:
    path = Path(target)
    return path / SPEC_FILE if path.is_dir() else path


def read(target: str) -> dict:
    path = spec_path(target)
    if not path.is_file():
        raise Refusal(f"{path.name}: there is none; its keys are in rules/feasibility/README.md")
    return ratings._json(path)


def next_step(target: str) -> tuple[str, str, str, str, str] | None:
    """What `workcenter next` says of a folder whose feasibility.json cannot be built, or None: no such
    file, or a spec that no limit forbids. The spec is judged as it stands; nothing is recorded."""
    folder = Path(target)
    if not (folder.is_dir() and (folder / SPEC_FILE).is_file()):
        return None
    run = f"workcenter feasible {hostos.shell_word(target)}"
    read_at = ".claude/skills/feasible/SKILL.md"
    try:
        found = answer(read(target))
    except Refusal as exc:
        return (f"Mend {SPEC_FILE}.", run, str(exc), read_at, f"`{run}` prints FEASIBLE")
    if found["verdict"] == "FEASIBLE":
        return None
    worst = found["checks"][0]
    return (
        f"Ask the product's owner which relaxation of {SPEC_FILE} to take, and write it there. The RUN "
        "line ranks them.",
        run,
        f"INFEASIBLE: {worst['required']}, {worst['available']}: short by {worst['short_by']}",
        read_at,
        f"`{run}` prints FEASIBLE",
    )


def cmd_feasible(args, cli) -> int:
    if args.list:
        for name, rows in tables().items():
            if isinstance(rows, dict):
                print(f"{name}: " + ", ".join(rows))
        return cli.EXIT_PASS
    try:
        if not args.spec:
            raise Refusal(f"name the spec: a {SPEC_FILE}, or the folder that holds 1")
        found = answer(read(args.spec))
    except (Refusal, OSError) as exc:
        # Not judged is no verdict: exit 2, as a gate that cannot run.
        print(f"feasible: {exc}")
        return 2
    print(json.dumps(found, indent=2) if getattr(args, "json", False) else "\n".join(lines(found)))
    return cli.EXIT_PASS if found["verdict"] == "FEASIBLE" else cli.EXIT_FAIL


def register(sub, cli) -> None:
    """Add `feasible` to Via's parser."""
    text = (
        "say whether a product can exist before any design work: its power, runtime, size, data rates and "
        "temperatures against limits that each name their document; exit 0 FEASIBLE, 1 INFEASIBLE with "
        "the shortfall and ranked relaxations, 2 a spec that cannot be read; runs no engine"
    )
    p = sub.add_parser("feasible", help=text, description=text[0].upper() + text[1:] + ".")
    p.add_argument("spec", nargs="?", help=f"a {SPEC_FILE}, or the folder that holds 1")
    p.add_argument("--list", action="store_true", help="print the names the tables hold")
    p.set_defaults(run=lambda a: cmd_feasible(a, cli))
