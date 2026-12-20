"""blocks_battery — the blocks of a small battery product, each added in 1 call from its numbers.

    blocks.protect   1 lithium cell's protector: TI's BQ29700 and 2 CSD17313Q2 back to back
    blocks.shunt     a current-sense resistor with an INA180 amplifier, Kelvin-connected
    blocks.switch    a high-side switch for a load, a heater or a motor: TI's TPS22917, its slew capacitor
                     for the inrush, and a diode across an inductive load
    blocks.ntc       an NTC thermistor's divider for an ADC, with its table of codes
    blocks.guard     an input's fuse, its reverse-polarity transistor and its clamp
    blocks.swd       the 10-pin Cortex debug header with test pads
    blocks.sensor    an I2C temperature sensor, TI's TMP117, with its capacitor, its address and the bus's
                     pull-ups (blocks.i2c)
    blocks.display   a flat-cable connector for a small display behind its own supply switch

Each block makes its sums with tools/blockcalc.py or by the equation its datasheet prints, takes every part
from the designer's stock by its facts (`library/facts/`), and refuses on 1 line what no stocked part
meets. The numbers of each datasheet stand in `rules/blocks/battery.json` with their section and page;
the protector's stand in `rules/blocks/charger.json`, where the charger block reads them too.

A block places its parts from `pcb_at` when the design gives one. With none it adds them unplaced and
returns the rules tools/placer.py places them by: `block.place(rules)` before `placer.place(d, rules)`,
then `block.finish(d)` for the block's own tracks and `block.net_classes(d)` for its net classes.

Standard library only, as kicadgen is.
"""

from __future__ import annotations

import json
import math
from pathlib import Path

import blockcalc
import blocks
import ratings
import thermal
from blocks import Block, Refused, Stock

CITES = {
    "ti-sbos741h": "section 9.1.2, equations 1, 2 and 3, page 22; section 7.5, page 8",
    "ti-slvsdw8b": "section 10.2.2.1, equations 5 and 6, page 18; section 12.3, equation 12, page 20",
    "ti-slusbu9": "section 9.2.2, pages 19 and 20",
    "ti-slva139": "figure 3, page 2",
    "ti-snosd82d": "section 7.5.3.1.2, page 21; section 8.2.1, page 33",
    "vishay-28747": "pages 1 and 4",
    "vishay-29056": "page 1",
}
RULES = blocks.RULES / "battery.json"
si = ratings.si
_g = blocks._g
PITCH = 5.08  # mm between 2 parts a block places itself, and between 2 on its part of the sheet


def _number(block: str, u: str, name: str, x, least: float = 0.0) -> None:
    if not (isinstance(x, (int, float)) and not isinstance(x, bool) and math.isfinite(x) and x > least):
        raise Refused(f"{block} {u}: {name}={x!r}: a finite number over {least:g} is asked")


def _span(block: str, u: str, name: str, v, least: float = 0.0) -> None:
    two = isinstance(v, (tuple, list)) and len(v) == 2  # noqa: PLR2004
    if not two or not all(isinstance(x, (int, float)) and math.isfinite(x) and x > least for x in v):
        raise Refused(
            f"{block} {u}: {name}={v!r}: 2 finite numbers over {least:g} are asked, the least first"
        )
    if v[0] > v[1]:
        raise Refused(
            f"{block} {u}: {name}=({_g(v[0])}, {_g(v[1])}) is written greatest first: {name} is (least, "
            "greatest)"
        )


def _nets(block: str, u: str, nets, count: int, what: str) -> None:
    if not (isinstance(nets, (tuple, list)) and len(nets) == count and len(set(nets)) == count):
        raise Refused(f"{block} {u}: nets={nets!r}: {count} different nets are asked, {what}")


def _free(block: str, d, refs: dict) -> None:
    for ref in " ".join(refs.values()).split():
        if any(p.ref == ref for p in d.parts):
            raise Refused(f"{block} {ref}: the design holds {ref} already; name the block's parts with refs=")


def _doc(entry: dict, key: str) -> str:
    return f"{entry['short']}, {entry[key]['where']}"


class _Stock:
    """The designer's stock with each part's facts beside it."""

    def __init__(self, block: str, u: str, stock: list[Stock], facts: Path):
        self.block, self.u, self.folder = block, u, facts
        found = ratings.read_facts(Path(facts))
        self.items = [(s, blocks._facts(found, s)) for s in stock]

    def of(self, kind: str) -> list:
        return [(s, f) for s, f in self.items if f is not None and f.kind.startswith(kind)]

    def by_mpn(self, known: dict) -> list:
        """The stocked parts a rules table names, in the stock's order, each with its entry and facts."""
        out = []
        for s, f in self.items:
            if s.mpn in known:
                if f is None:
                    raise Refused(f"{self.block} {self.u}: {self.folder} holds no facts of {s.mpn}")
                out.append((s, f, known[s.mpn]))
        return out

    def capacitor(self, ref: str, least: float, volts: float, where: str, smallest: bool = False):
        """The first stocked capacitor of `least` farads or more rated over `volts`; with `smallest`, the
        least of them."""
        missed = []
        held = self.of("capacitor")
        if smallest:
            held = sorted(held, key=lambda one: ratings.part_value(one[0].value) or 0)
        for s, f in held:
            farads = ratings.part_value(s.value)
            rated = f.data.get("volts")
            if farads is None or farads < least * (1 - ratings.EPS):
                missed.append(f"{s.mpn}: {s.value}, under {si(least, 'F')}")
            elif rated is None or rated <= volts:
                missed.append(
                    f"{s.mpn}: rated {si(rated, 'V') if rated else 'no voltage'}, not over {si(volts, 'V')}"
                )
            else:
                return s, f"{ref}: {s.mpn}, {s.value}, rated {si(rated, 'V')}, on {si(volts, 'V')} [{where}]"
        raise Refused(
            f"{self.block} {self.u}: no stocked capacitor of {si(least, 'F')} or more rated over "
            f"{si(volts, 'V')} for {ref}: {'; '.join(missed) or 'the stock holds none with facts'} [{where}]"
        )

    def resistor(self, ref: str, ohms: float, where: str, nearest: bool = False):
        """The stocked fixed resistor of `ohms`; with `nearest`, the stock's nearest to it within a factor
        of 2. A sense resistor (its facts hold `ohms`) and a thermistor (an NTC of the ntc
        rules, or facts with a `beta`) is no fixed resistor."""
        thermistors = blocks.load_rules(RULES)["ntc"]["parts"]
        held = [(s, f, ratings.part_value(s.value)) for s, f in self.of("resistor")]
        held = [
            (s, f, r)
            for s, f, r in held
            if r is not None and "ohms" not in f.data and "beta" not in f.data and s.mpn not in thermistors
        ]
        if nearest and held:
            s, f, r = min(held, key=lambda one: abs(one[2] - ohms))
            if not ohms / 2 <= r <= ohms * 2:
                raise Refused(
                    f"{self.block} {self.u}: the stock's nearest fixed resistor to {si(ohms, 'ohm')} for "
                    f"{ref} is {s.mpn}, {s.value}, not within a factor of 2 of it [{where}]"
                )
            return s, f
        for s, f, r in held:
            if abs(r - ohms) <= ratings.EPS * ohms:
                return s, f
        raise Refused(f"{self.block} {self.u}: no stocked resistor of {si(ohms, 'ohm')} for {ref} [{where}]")


class _Adder:
    """Adds a block's parts: on the sheet in a row from `sch_at`, on the board in a row from `pcb_at`, or
    unplaced for tools/placer.py when the design gives no `pcb_at`."""

    def __init__(self, d, sch_at, pcb_at):
        self.d, self.sch, self.pcb, self.n = d, sch_at, pcb_at, 0
        self.refs: list[str] = []

    def add(self, ref: str, symbol: str, value: str, footprint: str, nets: dict, wide: float = 1.0) -> None:
        sx, sy = self.sch
        at = None if self.pcb is None else (self.pcb[0] + PITCH * self.n, self.pcb[1])
        self.d.add(ref, symbol, value, footprint, sch_at=(sx + 5 * PITCH * self.n, sy), pcb_at=at, nets=nets)
        self.n += wide
        self.refs.append(ref)


def _class(u: str, kind: str, nets: list[str], width: float | None) -> dict:
    spec = {"nets": nets} | ({} if width is None else {"width": width})
    return {f"{u}_{kind}": spec}


# ---------------------------------------------------------------- protect


def protect(  # noqa: PLR0913, PLR0915
    d,
    *,
    cell,
    amps: float,
    nets: tuple[str, str, str],
    stock: list[Stock],
    facts: Path,
    sch_at: tuple[float, float],
    pcb_at: tuple[float, float] | None = None,
    refs: dict[str, str] | None = None,
    width: float | None = None,
    rules: Path = blocks.RULES / "charger.json",
) -> Block:
    """1 lithium cell's protector between `nets` = (the cell's plus, the cell's minus, the pack's minus):
    TI's BQ29700, its filter, and 2 transistors back to back in the minus line. `cell` is a blocks.Cell,
    the cell's limits from its datasheet; `amps` is the greatest current the product draws. The
    thresholds are held to the cell's limits and the 2 transistors to section 9.2.2 of TI SLUSBU9I."""
    refs = {"ic": "U1", "filter": "R1", "sense": "R2", "bat": "C1", "dsg": "Q1", "chg": "Q2"} | (refs or {})
    u = refs["ic"]
    _free("protect", d, refs)
    _nets("protect", u, nets, 3, "the cell's plus, the cell's minus and the pack's minus")
    _number("protect", u, "amps", amps)
    data = blocks.load_rules(rules)
    g = data["protector"]
    pos, neg, pack = nets
    low, high = cell.volts
    sums = []
    for name, sign, limit, word in (("ovp", 1, high, "greatest"), ("uvp", -1, low, "least")):
        at = g[name]["value"] + sign * g[f"{name}_tolerance"]["value"]
        line = (
            f"{name.upper()} = {_g(g[name]['value'])} V {'+' if sign > 0 else '-'} "
            f"{_g(g[f'{name}_tolerance']['value'])} V = {_g(at)} V"
        )
        where = f"{_doc(g, name)}; {g[f'{name}_tolerance']['where']}; the cell: {cell.source}"
        if sign * (at - limit) > ratings.EPS:
            raise Refused(
                f"protect {u}: {line}, {'over' if sign > 0 else 'under'} the cell's {word} voltage, "
                f"{_g(limit)} V [{where}]"
            )
        sums.append(f"{u}: {line}, within the cell's {word} voltage, {_g(limit)} V [{where}]")
    have = _Stock("protect", u, stock, facts)
    fets = have.by_mpn({t["mpn"]: t for t in data["transistors"]})
    if not fets:
        names = ", ".join(t["mpn"] for t in data["transistors"])
        raise Refused(f"protect {u}: no stocked transistor is one of {Path(rules).name}; it holds {names}")
    fet, fet_facts, t = fets[0]
    typ, most = t["rds_on"]["value"]
    drive = g["gate_volts"]
    if drive["value"] < t["rds_on"]["gate_volts"]:
        raise Refused(
            f"protect {u}: the gates get {_g(drive['value'])} V, under the {_g(t['rds_on']['gate_volts'])} "
            "V of "
            f"{fet.mpn}'s on-resistance [{g['short']}, {drive['where']}; {t['rds_on']['where']}]"
        )
    for name, current, rule, word in (
        ("ocd", amps, "ocd_rule", "the product's greatest current"),
        ("occ", cell.charge_amps, "occ_rule", "the cell's greatest charge current"),
    ):
        least = g[name]["value"] - g[f"{name}_tolerance"]["value"]
        drop = 2 * most * current
        line = (
            f"2 x {si(most, 'ohm')} x {si(current, 'A')} = {si(drop, 'V')}, and V{name.upper()} is "
            f"{_g(g[name]['value'])} V - {_g(g[f'{name}_tolerance']['value'])} V = {si(least, 'V')} at the "
            "least"
        )
        where = f"{g['short']}, {g[rule]}; {g[name]['where']}; {t['rds_on']['where']}"
        if drop >= least:
            raise Refused(f"protect {u}: {line}: {word} would trip the protector [{where}]")
        sums.append(f"{refs['dsg']}, {refs['chg']}: {line}: {word} does not trip it [{where}]")
    trip = (g["ocd"]["value"] - g["ocd_tolerance"]["value"]) / (2 * most)
    # The cell is held to the latest the protector can trip: VOCD at its greatest over the least
    # on-resistance. SLPS260E prints no least, so the typical stands in for it; a part under typical
    # trips later still.
    latest = (g["ocd"]["value"] + g["ocd_tolerance"]["value"]) / (2 * typ)
    line = (
        f"the discharge trips from {si(trip, 'A')}, at {si(most, 'ohm')} a transistor, and by "
        f"({_g(g['ocd']['value'])} V + {_g(g['ocd_tolerance']['value'])} V) / (2 x {si(typ, 'ohm')}) = "
        f"{si(latest, 'A')} with the typical, the datasheet's least being unprinted"
    )
    where = f"{g['short']}, {g['ocd_rule']}; {g['ocd_tolerance']['where']}; {t['rds_on']['where']}"
    if latest > cell.discharge_amps * (1 + ratings.EPS):
        raise Refused(
            f"protect {u}: {line}: over the {si(cell.discharge_amps, 'A')} the cell gives, which the cell "
            f"carries before the protector opens [{where}; the cell: {cell.source}]"
        )
    hot = _hot(u, refs, g, t, fet, fet_facts, amps, cell.charge_amps, blocks.inner_layers(d))
    heat = (
        "its rise with heat is judged below" if isinstance(hot, tuple) else "its rise with heat is not judged"
    )
    sums.append(
        f"{u}: {line}; the cell gives {si(cell.discharge_amps, 'A')}. The on-resistance is at "
        f"{t['rds_on']['celsius']:g} C: {heat} [{where}; {g['derating_rule']}]"
    )
    # SLUSBU9I 9.2.2 asks the on-resistance derated for heat and gate drive; SLPS260E gives its MAX at 1
    # temperature and 1 gate voltage, and the BQ29700 its gate drive at 1 cell voltage, while the cell
    # runs down to UVP: there DOUT and COUT give about the cell's own voltage, under the 3 V of the MAX.
    # The UVP check above holds the cell's least under the threshold, so the cell runs down to UVP.
    run_down = g["uvp"]["value"] - g["uvp_tolerance"]["value"]
    pair = [refs["dsg"], refs["chg"]]
    if isinstance(hot, tuple):
        heat_sums, held, low_why = hot
        sums += heat_sums
        label = f"{refs['dsg']}, {refs['chg']}: the on-resistance at a low gate"
        why = (
            f"{u} drives the gates to {_g(drive['value'])} V at the least only at a cell of "
            f"{_g(drive['at_cell'])} V, while the cell runs down to {_g(run_down)} V, and {g['short']} "
            f"prints no least drive there{low_why}"
        )
        source = (
            f"{g['short']}, {g['derating_rule']}; {g['short']}, {drive['where']}; "
            f"{g['uvp_tolerance']['where']}{held}"
        )
    else:
        label = f"{refs['dsg']}, {refs['chg']}: the on-resistance at heat and at a low gate"
        why = (
            f"the drops above are worked out at RDS(on) MAX at {t['rds_on']['celsius']:g} C and VGS = "
            f"{_g(t['rds_on']['gate_volts'])} V; {fet.mpn}'s datasheet gives no MAX above "
            f"{t['rds_on']['celsius']:g} C or under VGS = {_g(t['rds_on']['gate_volts'])} V, and {u} drives "
            f"the gates to {_g(drive['value'])} V at the least only at a cell of {_g(drive['at_cell'])} V, "
            f"while the cell runs down to {_g(run_down)} V{hot}"
        )
        source = (
            f"{g['short']}, {g['derating_rule']}; {t['rds_on']['where']}; {g['short']}, {drive['where']}; "
            f"{g['uvp_tolerance']['where']}"
        )
    unjudged = {label: {"parts": pair, "why": why, "source": source}}
    if not isinstance(hot, tuple):
        # The maker publishes RDS(on) against temperature and RthetaJA: the heat is the facts' to close,
        # and `workcenter ratings` refuses the owner's acceptance of this line.
        unjudged[label]["fill"] = (
            f"{fet.mpn}'s rds_on_celsius (its normalized RDS(on) against temperature) and thermal theta_ja"
        )
    sums.append(f"not judged: {label}: {why} [{source}]")
    label = f"{refs['dsg']}, {refs['chg']}: the discharge trip"
    why = (
        f"under the typical {si(typ, 'ohm')}, which {fet.mpn}'s datasheet does not bound from below, the "
        f"discharge trips over {si(latest, 'A')}"
    )
    unjudged[label] = {
        "parts": pair,
        "why": why,
        "source": f"{t['rds_on']['where']}; the cell: {cell.source}",
    }
    sums.append(f"not judged: {label}: {why} [{unjudged[label]['source']}]")
    rated = fet_facts.data.get("amps_drain")
    most_amps = max(amps, cell.charge_amps)
    if isinstance(rated, (int, float)) and most_amps > rated:
        raise Refused(
            f"protect {u}: {si(most_amps, 'A')} is over {fet.mpn}'s {si(rated, 'A')} [{fet_facts.source}]"
        )
    r_filter, _ = have.resistor(refs["filter"], g["filter_ohms"]["value"], _doc(g, "filter_ohms"))
    r_sense, _ = have.resistor(refs["sense"], g["sense_ohms"]["value"], _doc(g, "sense_ohms"))
    c_bat, line = have.capacitor(refs["bat"], g["filter_farads"]["value"], high, _doc(g, "filter_farads"))
    sums.append(line)

    n_bat, n_vm, n_cout, n_dout, n_mid = (f"{u}_{n}" for n in ("BAT", "VM", "COUT", "DOUT", "MID"))
    gp, fp = g["pins"], t["pins"]
    a = _Adder(d, sch_at, pcb_at)
    a.add(refs["filter"], "Device:R", r_filter.value, r_filter.footprint, {"1": pos, "2": n_bat})
    a.add(refs["bat"], "Device:C", c_bat.value, c_bat.footprint, {"1": n_bat, "2": neg})
    guard_nets = {"BAT": n_bat, "VSS": neg, "V-": n_vm, "COUT": n_cout, "DOUT": n_dout}
    a.add(u, g["symbol"], g["value"], g["footprint"], {gp[k]: net for k, net in guard_nets.items()})
    a.add(refs["sense"], "Device:R", r_sense.value, r_sense.footprint, {"1": n_vm, "2": pack})
    links = []
    for ref, gate, source in ((refs["dsg"], n_dout, neg), (refs["chg"], n_cout, pack)):
        ends = {"G": gate, "S": source, "D": n_mid}
        a.add(
            ref, t["symbol"], fet.value, fet.footprint, {n: net for end, net in ends.items() for n in fp[end]}
        )
        # KiCad's Texas_DQK: pad 8, the drain's, and pad 7, the source's, lie under the part; FreeRouting
        # left both unjoined (rules/blocks/charger.json, `links`).
        links += [(ref, n_mid, fp["D"][-1], fp["D"][-2]), (ref, source, fp["S"][-1], fp["S"][0])]
    placement = [
        ("group", *a.refs),
        ("near", refs["bat"], u, gp["BAT"], {"within": 1.0}),
        ("near", refs["filter"], u, gp["BAT"], {"within": 3.0}),
        ("near", refs["chg"], refs["dsg"], fp["D"][0], {"within": 2.0}),
        # The 2 drains turned towards each other, with room round each transistor for its tracks to leave.
        # KiCad's Texas_DQK holds the drain's pads 1, 8 and 6 on 1 edge: the discharge transistor turned
        # half round has that edge below it, the charge one's above it. Placed by the rules above alone,
        # the pair stood with its drains apart and FreeRouting left U1_MID, U1_COUT, U1_VM or CELL- open
        # (3 open at every spacing tried, 2026-12-10); with these, pass-block-protect routes whole.
        ("rotations", refs["dsg"], 180),
        ("rotations", refs["chg"], 0),
        ("margin", refs["dsg"], 0.5),
        ("margin", refs["chg"], 0.5),
    ]
    rows = blocks.rows_of(
        [
            (Stock(g["maker"], g["mpn"], g["value"], g["footprint"]), 1),
            (r_filter, 1),
            (r_sense, 1),
            (c_bat, 1),
            (fet, 2),
        ]
    )
    ocd_high = g["ocd"]["value"] + g["ocd_tolerance"]["value"]
    across = (
        f"under {si(ocd_high, 'V')} from {pack}, or {u} opens the transistors "
        f"[{g['short']}, {g['ocd_tolerance']['where']}]"
    )
    entries = {
        "nets": {
            pos: {"volts": [low, high], "source": f"the cell of the protect block {u}: {cell.source}"},
            neg: {
                "volts": [-ocd_high, ocd_high],
                "source": f"the cell's negative, 2 transistors from {pack}: {across}",
            },
            n_mid: {"volts": [-ocd_high, ocd_high], "source": f"between the 2 transistors: {across}"},
        },
        "not_judged": unjudged,
    }
    sums.append(
        thermal.block_step(
            f"{refs['dsg']}, {refs['chg']}", fet.mpn, fet_facts, "this block writes no deck",
        )
    )  # fmt: skip
    return Block("protect", sums, entries, rows, {}, placement, _class(u, "power", [neg, pack, n_mid], width),
                 links)  # fmt: skip


def _along(points: list, x: float) -> float | None:
    """A curve's value at x, by a line between its 2 points round it; None before its first point or past
    its last, where the curve says nothing."""
    if x < points[0][0]:
        return None
    if x == points[0][0]:
        return points[0][1]
    for (x0, y0), (x1, y1) in zip(points, points[1:], strict=False):
        if x <= x1:
            return y0 + (y1 - y0) * (x - x0) / (x1 - x0)
    return None


def _hot(u, refs, g, t, fet, fet_facts, amps, charge_amps, inner=None):  # noqa: PLR0913
    """The 2 transistors' drops at heat, from the maker's normalized RDS(on) curve (`rds_on_celsius`):
    RDS(on) MAX x the curve's share at the hottest the protector runs plus the part's own heat by its
    theta_ja, iterated. Returns (the sums, the curve's source, words for the low gate's line) when judged;
    refuses a drop that trips the protector or a junction past its limit; returns the words why the heat
    is not judged when the facts lack a curve or a theta_ja."""
    data = fet_facts.data
    curve, gate, term = data.get("rds_on_celsius"), data.get("rds_on_gate"), data.get("thermal") or {}
    if curve is None:
        return ""
    if "theta_ja" not in term:
        return (
            f"; its facts give a curve of RDS(on) with heat ({curve['figure']}, page {curve['page']}) and no "
            "thermal theta_ja, so its own heat over the ambient is not known"
        )
    most = t["rds_on"]["value"][1]
    pair = f"{refs['dsg']}, {refs['chg']}"
    ambient = g["ambient"]["value"][1]
    # theta_ja as the SIM gate takes it: 2 times on no board its facts name, or on the 2s2p board on a
    # design of fewer than 2 inner copper layers (tools/thermal.py, `ja_margin`)
    margin, margin_why = thermal.ja_margin(term, inner)
    theta = term["theta_ja"]
    current = max(amps, charge_amps)
    page = f"{fet_facts.source}, {curve['figure']}, page {curve['page']}"
    rated, volts = t["rds_on"]["celsius"], t["rds_on"]["gate_volts"]
    if curve["gate_volts"] != volts:  # a normalized curve is drawn at 1 VGS; its share is said as taken
        page += f" (drawn at VGS = {_g(curve['gate_volts'])} V, its share taken for the MAX at {_g(volts)} V)"
    where = f"{page}; thermal theta_ja, {ratings._p(term['page'])}" + (
        f"; {margin_why}" if margin != 1.0 else ""
    )
    first = curve["share"][0][0]
    if first > min(rated, ambient):
        raise Refused(
            f"protect {u}: {pair}: {curve['figure']} starts at {_g(first)} C and the block reads it at "
            f"{_g(rated)} C, where RDS(on) MAX is given, and from the {_g(ambient)} C ambient up: give its "
            f"points from {_g(min(rated, ambient))} C [{page}; {t['rds_on']['where']}]"
        )
    celsius = ambient
    for _ in range(50):  # the share rises with heat and the heat with the share: a few steps settle it
        share = _along(curve["share"], celsius)
        if share is None:
            last = curve["share"][-1][0]
            raise Refused(
                f"protect {u}: {pair} reach {_g(round(celsius, 1))} C, past the {_g(last)} C where "
                f"{curve['figure']} ends [{page}]"
            )
        share /= _along(curve["share"], rated)
        watts = current**2 * most * share
        after = ambient + margin * theta * watts
        if abs(after - celsius) < 1e-6:
            break
        celsius = after
    heat = (
        f"{pair}: at {_g(ambient)} C ambient and {_g(margin)} x {_g(theta)} C/W x {si(watts, 'W')} of its "
        f"own, {round(celsius, 1):g} C: {curve['figure'].split(',')[0]} gives {share:.3g} x RDS(on) at "
        f"{_g(t['rds_on']['celsius'])} C"
    )
    if celsius > term["junction_max"]:
        raise Refused(
            f"protect {u}: {heat}, over the junction's {_g(term['junction_max'])} C "
            f"[{where}; {g['short']}, {g['ambient']['where']}]"
        )
    out = []
    worst: tuple[float, float] | None = None  # (the least VOCx over its drop, that VOCx)
    for name, amps_now, rule, word in (
        ("ocd", amps, "ocd_rule", "the product's greatest current"),
        ("occ", charge_amps, "occ_rule", "the cell's greatest charge current"),
    ):
        least = g[name]["value"] - g[f"{name}_tolerance"]["value"]
        drop = 2 * most * share * amps_now
        line = (
            f"{heat}; 2 x {si(most, 'ohm')} x {share:.3g} x {si(amps_now, 'A')} = {si(drop, 'V')}, "
            f"{'under' if drop < least else 'over'} V{name.upper()}'s {si(least, 'V')} at the least"
        )
        cites = f"{where}; {g['short']}, {g[rule]}; {g['ambient']['where']}; {t['rds_on']['where']}"
        if drop >= least:
            raise Refused(f"protect {u}: {line}: {word} would trip the protector [{cites}]")
        out.append(f"{line}; {fet.mpn} gives off {si(amps_now**2 * most * share, 'W')} [{cites}]")
        worst = min(worst or (least / drop, least), (least / drop, least))
    low = ""
    if gate is not None:
        at = _along(gate["ohms"], t["rds_on"]["gate_volts"])
        ratio, least = worst
        holds = [v for v, r in gate["ohms"] if at and r / at < ratio]
        if holds:
            low = (
                f"; the drop at {round(celsius, 1):g} C stays under {si(least, 'V')} down to VGS = "
                f"{_g(min(holds))} V on {gate['figure'].split(',')[0]} (page {gate['page']}, typical, at "
                f"{_g(gate['celsius'])} C)"
            )
    return out, f"; {page}", low


# ---------------------------------------------------------------- shunt


def shunt(  # noqa: PLR0913, PLR0915
    d,
    *,
    amps: tuple[float, float],
    full_scale: float,
    supply: tuple[float, float],
    bus: tuple[float, float],
    nets: tuple[str, str, str, str, str],
    stock: list[Stock],
    facts: Path,
    sch_at: tuple[float, float],
    pcb_at: tuple[float, float] | None = None,
    refs: dict[str, str] | None = None,
    width: float | None = None,
    rules: Path = RULES,
) -> Block:
    """A current-sense resistor in a supply line with its amplifier: `nets` = (the source's side, the
    load's side, the amplifier's output, its supply, ground). `amps` is (the least current that must read,
    the greatest), `full_scale` the ADC's, `supply` the amplifier's supply and `bus` the line's voltage.
    The first stocked INA180 and resistor that hold the datasheet's equations 1, 2 and 3 are taken. A
    resistor with 4 pads is Kelvin-connected: the amplifier's inputs go to its 2 sense pads on nets of
    their own."""
    refs = {"ic": "U1", "shunt": "R1", "bypass": "C1"} | (refs or {})
    u = refs["ic"]
    _free("shunt", d, refs)
    _nets("shunt", u, nets, 5, "the source's side, the load's side, the output, the supply and ground")
    for name, value in (("amps", amps), ("supply", supply), ("bus", bus)):
        _span("shunt", u, name, value, -1e-12 if name == "amps" else 0.0)
    _number("shunt", u, "full_scale", full_scale)
    data = blocks.load_rules(rules)["shunt"]
    amp = data["amplifier"]
    short = amp["short"]
    eq = {n: f"{short}, equation {n}, page {e['page']}" for n, e in amp["equations"].items()}
    i_min, i_max = amps
    lo, hi = amp["supply"]["value"]
    if supply[0] < lo or supply[1] > hi:
        raise Refused(
            f"shunt {u}: the supply, {_g(supply[0])} V to {_g(supply[1])} V, is outside VS's {_g(lo)} V to "
            f"{_g(hi)} V [{_doc(amp, 'supply')}]"
        )
    lo, hi = amp["common_mode"]["value"]
    if bus[0] < lo or bus[1] > hi:
        raise Refused(
            f"shunt {u}: the line, {_g(bus[0])} V to {_g(bus[1])} V, is outside VCM's {_g(lo)} V to "
            f"{_g(hi)} V "
            f"[{_doc(amp, 'common_mode')}]"
        )
    have = _Stock("shunt", u, stock, facts)
    amplifiers = have.by_mpn(amp["gains"]["value"])
    # A sense resistor's numbers stand in the rules: `workcenter ratings` takes a resistor's facts for a
    # part of 2 pins, and a Kelvin resistor has 4.
    resistors = [(s, data["resistors"][s.mpn]) for s in stock if s.mpn in data["resistors"]]
    if not amplifiers or not resistors:
        what = "amplifier of " + ", ".join(amp["gains"]["value"] if not amplifiers else data["resistors"])
        raise Refused(f"shunt {u}: the stock holds no {what} [{_doc(amp, 'gains')}]")
    top = min(full_scale, supply[0] - amp["swing_high"]["value"])
    floor = amp["swing_low"]["value"]
    taken, missed = None, []
    for chip, _f, gain in amplifiers:
        for r, rf in resistors:
            ohms = rf["ohms"]
            out, watts = i_max * ohms * gain, i_max**2 * ohms
            name = f"{chip.mpn} with {r.mpn}"
            if out > top * (1 + ratings.EPS):
                missed.append(
                    f"{name}: {si(i_max, 'A')} x {si(ohms, 'ohm')} x {gain} = {_g(out)} V, over {_g(top)} V"
                )
            elif watts > rf["watts"]:
                missed.append(f"{name}: {si(watts, 'W')}, over the resistor's {si(rf['watts'], 'W')}")
            elif i_min > 0 and i_min * ohms * gain <= floor:
                missed.append(
                    f"{name}: {si(i_min, 'A')} x {si(ohms, 'ohm')} x {gain} = "
                    f"{si(i_min * ohms * gain, 'V')}, not over {si(floor, 'V')}"
                )
            elif i_min > 0 and i_min * ohms <= amp["offset"]["value"]:
                missed.append(
                    f"{name}: {si(i_min, 'A')} x {si(ohms, 'ohm')} = {si(i_min * ohms, 'V')} across the "
                    "resistor, "
                    f"not over the offset, {si(amp['offset']['value'], 'V')}: the least current reads as none"
                )
            else:
                taken = (chip, gain, r, rf, ohms, out, watts)
                break
        if taken:
            break
    if taken is None:
        raise Refused(
            f"shunt {u}: no stocked amplifier and resistor read {si(i_min, 'A')} to {si(i_max, 'A')} on "
            f"{_g(top)} V: {'; '.join(missed)} [{short}, equations 1, 2 and 3, page "
            f"{amp['equations']['1']['page']}; "
            f"{amp['swing_high']['where']}; {amp['offset']['where']}]"
        )
    chip, gain, r, rf, ohms, out, watts = taken
    ideal = blockcalc.shunt(i_max, top, gain)
    rs = refs["shunt"]
    sums = [
        f"{rs}: {ideal.sum} [{ideal.source}]; the stock's {r.mpn} is {si(ohms, 'ohm')}",
        f"{u}: VOUT = {si(i_max, 'A')} x {si(ohms, 'ohm')} x {gain} = {_g(out)} V at the greatest current, "
        "under "
        f"{_g(top)} V, the least of the ADC's {_g(full_scale)} V and VS - {_g(amp['swing_high']['value'])} V "
        f"[{eq['2']}; {_doc(amp, 'swing_high')}]",
        f"{rs}: P = {si(i_max, 'A')}^2 x {si(ohms, 'ohm')} = {si(watts, 'W')}, under {r.mpn}'s "
        f"{si(rf['watts'], 'W')} [{eq['1']}; {rf['where']}]",
    ]
    if i_min > 0:
        sums.append(
            f"{u}: VOUT = {si(i_min * ohms * gain, 'V')} at the least current, over {si(floor, 'V')} "
            f"[{eq['3']}; "
            f"{_doc(amp, 'swing_low')}]; that current makes {si(i_min * ohms, 'V')} across {rs}, and the "
            f"offset, {si(amp['offset']['value'], 'V')} at the most, is "
            f"{amp['offset']['value'] / (i_min * ohms) * 100:.3g} % of that [{_doc(amp, 'offset')}]"
        )
    worst = amp["gain_error"]["value"] + rf["tolerance"]
    sums.append(
        f"{u}: the scale is {_g(ohms * gain)} V/A; the gain's {amp['gain_error']['value'] * 100:g} % and the "
        f"resistor's {rf['tolerance'] * 100:g} % make {worst * 100:g} % at the most "
        f"[{_doc(amp, 'gain_error')}]"
    )
    c, line = have.capacitor(
        refs["bypass"], amp["bypass_farads"]["value"], supply[1], _doc(amp, "bypass_farads")
    )
    sums.append(line)

    source, load, out_net, vs, gnd = nets
    kelvin = len({p.number for p in d.fp(r.footprint).pads if p.number}) == 4  # noqa: PLR2004
    sp, sn = (f"{u}_SP", f"{u}_SN") if kelvin else (source, load)
    p = amp["pins"]
    a = _Adder(d, sch_at, pcb_at)
    if kelvin:
        a.add(rs, "Device:R_Shunt", r.value, r.footprint, {"1": source, "2": sp, "3": sn, "4": load})
        sums.append(f"{rs}: IN+ and IN- go to its sense pads, 2 and 3, on {sp} and {sn} [{data['kelvin']}]")
    else:
        a.add(rs, "Device:R", r.value, r.footprint, {"1": source, "2": load})
        sums.append(
            f"{rs}: 2 pads: IN+ and IN- share its nets, {source} and {load}; a Kelvin connection is the "
            "layout's: each input's track leaves the pad's inner edge, apart from the current's"
        )
    a.add(u, amp["gains"]["symbols"][chip.mpn], amp["value"], amp["footprint"],
          {p["OUT"]: out_net, p["GND"]: gnd, p["IN+"]: sp, p["IN-"]: sn, p["VS"]: vs})  # fmt: skip
    a.add(refs["bypass"], "Device:C", c.value, c.footprint, {"1": vs, "2": gnd})
    placement = [
        ("group", *a.refs),
        ("near", refs["bypass"], u, p["VS"], {"within": 1.0}),
        ("near", u, rs, "2", {"within": 3.0}),
    ]
    classes = _class(u, "power", [source, load], width)
    if kelvin:
        classes |= _class(u, "sense", [sp, sn], None)
    rows = blocks.rows_of(
        [(Stock(amp["maker"], chip.mpn, amp["value"], amp["footprint"]), 1), (r, 1), (c, 1)]
    )
    limit = min(top, supply[0])
    # The deck's least: the greatest current at the least of the gain's and the resistor's error, so a
    # source driven backwards or a gain of the wrong sign fails as surely as an output over the top.
    least = i_max * ohms * gain * (1 - worst)
    deck = [
        f"shunt: the current-sense block {u} ({chip.mpn}), written by tools/blocks_battery.py",
        f"* {rs} carries the greatest current, {si(i_max, 'A')}; E{u} is the amplifier drawn as its gain, "
        f"{gain}.",
        f"* The bound is the least of the ADC's full scale and the amplifier's swing, {_g(limit)} V; the "
        f"least, {_g(float(f'{least:.6g}'))} V, is the gain's and the resistor's error under the sum.",
        "* The sums:",
        *[f"*   {s}" for s in sums],
        # A SPICE current source drives its current out of its second node: ILOAD sn sp pushes it into sp,
        # through the resistor from sp to sn, so v(sp) - v(sn) is the current times the resistance.
        f"ILOAD sn sp DC {_g(i_max)}",
        f"{rs} sp sn {_g(ohms)}",
        "VCM sn 0 DC 0",
        f"E{u} out 0 sp sn {gain}",
        "RLOAD out 0 10k",
        ".control",
        "op",
        "let vout = v(out)",
        "print vout",
        ".endc",
        ".end",
    ]
    files = {
        "sim/shunt.cir": "\n".join(deck) + "\n",
        "sim/shunt.expect.json": json.dumps(
            {
                "vout": {
                    "min": float(f"{least:.6g}"),
                    "max": limit,
                    "source": f"the ADC's full scale and {u}'s swing [{_doc(amp, 'swing_high')}]; at the "
                    f"least, {si(i_max, 'A')} x {si(ohms, 'ohm')} x {gain} less {worst * 100:g} % "
                    f"[{eq['2']}; {_doc(amp, 'gain_error')}]",
                }
            },
            indent=2,
        )
        + "\n",
    }
    unjudged = {
        f"{rs} as a sense resistor": {
            "parts": [rs],
            "why": f"`workcenter ratings` holds no facts of {r.mpn}; the shunt block holds its power, "
            f"{si(watts, 'W')} at {si(i_max, 'A')}, to its {si(rf['watts'], 'W')}, with no derating by the "
            "pack",
            "source": rf["where"],
        }
    }
    drop = i_max * ohms
    sensed = {}
    if kelvin:
        said = f"a sense pad of {rs}, on the line of the shunt block {u}: bus=({_g(bus[0])}, {_g(bus[1])})"
        sensed = {
            sp: {"volts": [bus[0], bus[1]], "source": said},
            sn: {
                "volts": [bus[0] - drop, bus[1]],
                "source": f"{said}, less {si(drop, 'V')} at {si(i_max, 'A')}",
            },
        }
    return Block("shunt", sums, {"nets": sensed, "not_judged": unjudged}, rows, files, placement, classes)


# ---------------------------------------------------------------- switch


def _row(rows: list, volts: float, over: bool):
    """The row of a table by VIN: the least VIN at or over `volts`, or the greatest at or under it."""
    held = [r for r in rows if (r[0] >= volts - ratings.EPS if over else r[0] <= volts + ratings.EPS)]
    if not held:
        return None
    return min(held, key=lambda r: r[0]) if over else max(held, key=lambda r: r[0])


def switch(  # noqa: PLR0913, PLR0915
    d,
    *,
    vin: tuple[float, float],
    amps: float,
    ambient: float,
    nets: tuple[str, str, str, str],
    stock: list[Stock],
    facts: Path,
    sch_at: tuple[float, float],
    pcb_at: tuple[float, float] | None = None,
    load_farads: float | None = None,
    inrush: float | None = None,
    inductive: bool = False,
    refs: dict[str, str] | None = None,
    width: float | None = None,
    rules: Path = RULES,
) -> Block:
    """A high-side switch, TI's TPS22917, between `nets` = (the input, the switched output, its ON
    signal, ground), for a load of `amps` at an `ambient` in C. With `load_farads` and `inrush`, the
    capacitance behind the switch and the current it may draw at turn-on, the block sizes the slew
    capacitor CT (equations 5 and 6). `inductive` adds a diode from ground to the output for a motor or
    a solenoid. QOD is tied to the output, which the IC then discharges when it is off, and ON gets a
    resistor to ground so the load is off while the pin that drives it is not."""
    refs = {"ic": "U1", "input": "C1", "ct": "C2", "pull": "R1", "diode": "D1"} | (refs or {})
    u = refs["ic"]
    _nets("switch", u, nets, 4, "the input, the output, ON and ground")
    _span("switch", u, "vin", vin)
    _number("switch", u, "amps", amps)
    chip = blocks.load_rules(rules)["switch"]
    eq = {n: f"{chip['short']}, equation {n}, page {e['page']}" for n, e in chip["equations"].items()}
    lo, hi = chip["vin"]["value"]
    if vin[0] < lo or vin[1] > hi:
        raise Refused(
            f"switch {u}: the input, {_g(vin[0])} V to {_g(vin[1])} V, is outside VIN's {_g(lo)} V to "
            f"{_g(hi)} V "
            f"[{_doc(chip, 'vin')}]"
        )
    if amps > chip["amps_max"]["value"]:
        raise Refused(
            f"switch {u}: the load of {si(amps, 'A')} is over {si(chip['amps_max']['value'], 'A')} "
            f"[{_doc(chip, 'amps_max')}]"
        )
    ron = _row(chip["ron"]["rows"], vin[0], over=False)[1]
    watts = amps**2 * ron
    # The datasheet names no JEDEC board for its thetaJA, so the SIM gate takes it 2 times
    # (tools/thermal.py, `ja_margin`): the block does too, or it would pass what the gate fails.
    margin = thermal.UNNAMED_MARGIN
    junction = ambient + margin * chip["theta_ja"]["value"] * watts
    line = (
        f"VIN - VOUT = {si(amps, 'A')} x {si(ron, 'ohm')} = {si(amps * ron, 'V')}; PD = {si(amps, 'A')}^2 x "
        f"{si(ron, 'ohm')} = {si(watts, 'W')}; TJ = {ambient:g} C + {margin:g} x "
        f"{chip['theta_ja']['value']:g} "
        f"C/W x {si(watts, 'W')} = {junction:.4g} C, theta_ja on no board its datasheet names taken 2 times"
    )
    where = f"{_doc(chip, 'ron')}; {eq['12']}; {chip['theta_ja']['where']}"
    if junction > chip["junction"]["value"]:
        raise Refused(f"switch {u}: {line}, over {chip['junction']['value']:g} C [{where}]")
    sums = [f"{u}: {line}, under {chip['junction']['value']:g} C [{where}]"]
    have = _Stock("switch", u, stock, facts)
    used = ["ic", "input", "pull"]
    c_in, line = have.capacitor(
        refs["input"], chip["input_farads"]["value"], vin[1], _doc(chip, "input_farads")
    )
    sums.append(line)
    c_t = None
    if (load_farads is None) != (inrush is None):
        raise Refused(f"switch {u}: load_farads and inrush are given together: the slew capacitor needs both")
    if inrush is not None:
        _number("switch", u, "load_farads", load_farads)
        _number("switch", u, "inrush", inrush)
        vrow, sron, ct_least = _row(chip["slew"]["rows"], vin[1], over=True)
        slew = inrush / load_farads * 1e-3  # A/F is V/s; the table is in mV/us
        ct = max(sron / slew * 1e-12, ct_least)
        c_t, line = have.capacitor(refs["ct"], ct, max(vin[1], chip["ct_volts"]["value"] - 1e-9),
                                   f"{eq['6']}; {_doc(chip, 'ct_volts')}", smallest=True)  # fmt: skip
        got = load_farads * sron / (ratings.part_value(c_t.value) * 1e12) * 1e3
        sums.append(
            f"{refs['ct']}: slew = {si(inrush, 'A')} / {si(load_farads, 'F')} = {_g(slew)} mV/us; CT = "
            f"{sron:g} / {_g(slew)} = {_g(sron / slew)} pF at the least (the row of VIN = {vrow:g} V); with "
            f"{c_t.value} the inrush is {si(got, 'A')} [{eq['5']}; {eq['6']}; {_doc(chip, 'slew')}]"
        )
        sums.append(line)
        used.append("ct")
    _free("switch", d, {k: refs[k] for k in used + (["diode"] if inductive else [])})
    floating = f"{chip['short']}, {chip['pins_where']}: ON, do not leave floating"
    pull, _ = have.resistor(refs["pull"], 100e3, floating, nearest=True)
    sums.append(
        f"{refs['pull']}: {pull.value} from ON to ground: the load is off while nothing drives ON "
        f"[{chip['short']}, {chip['pins_where']}: do not leave floating]"
    )
    diode = None
    if inductive:
        # The diode holds VOUT at -VF while it carries the load's current: VF at that current stays within
        # VOUT's least, -0.3 V. VF is the rules' (rectifiers), at the least current printed at or over the
        # load's, which VF rises with.
        least = chip["vout_least"]
        missed = []
        for s, f in have.of("diode.rectifier"):
            vf_rows = chip.get("rectifiers", {}).get(s.mpn, {})
            row = next((r for r in sorted(vf_rows.get("volts_forward", [])) if r[0] >= amps - 1e-12), None)
            if f.data["volts_reverse"] <= vin[1] or f.data.get("amps_forward", 0) < amps:
                missed.append(f"{s.mpn}: {si(f.data['volts_reverse'], 'V')} and "
                              f"{si(f.data.get('amps_forward', 0), 'A')}")  # fmt: skip
            elif row is None:
                missed.append(f"{s.mpn}: the rules print no VF at {si(amps, 'A')} or more")
            elif -row[1] < least["value"] - 1e-12:
                missed.append(
                    f"{s.mpn}: VF is {_g(row[1])} V ({row[2]}) at {si(row[0], 'A')}, so VOUT reaches "
                    f"-{_g(row[1])} V, under VOUT's {_g(least['value'])} V [{vf_rows['where']}; "
                    f"{_doc(chip, 'vout_least')}]"
                )
            else:
                diode = (s, f, row, vf_rows["where"])
                break
        if diode is None:
            raise Refused(
                f"switch {u}: no stocked rectifier stands {si(vin[1], 'V')} in reverse, carries "
                f"{si(amps, 'A')} and holds VOUT over {_g(least['value'])} V: the load's current flows in it "
                f"when the switch opens: {'; '.join(missed) or 'the stock holds none'} [{chip['flyback']}]"
            )
        sums.append(
            f"{refs['diode']}: {diode[0].mpn}, {si(diode[1].data['volts_reverse'], 'V')} and "
            f"{si(diode[1].data['amps_forward'], 'A')}, from ground to the output: it carries the load's "
            f"{si(amps, 'A')} when the switch opens, and VF, {_g(diode[2][1])} V ({diode[2][2]}) at "
            f"{si(diode[2][0], 'A')}, holds VOUT over {_g(least['value'])} V [{chip['flyback']}; "
            f"{_doc(chip, 'vout_least')}; {diode[3]}; {diode[1].source}]"
        )
    vin_net, out, on, gnd = nets
    p = chip["pins"]
    n_ct = f"{u}_CT"
    a = _Adder(d, sch_at, pcb_at)
    a.add(refs["input"], "Device:C", c_in.value, c_in.footprint, {"1": vin_net, "2": gnd})
    pins = {p["VIN"]: vin_net, p["GND"]: gnd, p["ON"]: on, p["QOD"]: out, p["VOUT"]: out}
    a.add(u, chip["symbol"], chip["value"], chip["footprint"], pins | ({p["CT"]: n_ct} if c_t else {}))
    a.add(refs["pull"], "Device:R", pull.value, pull.footprint, {"1": on, "2": gnd})
    placement = [("near", refs["input"], u, p["VIN"], {"within": 1.0})]
    parts = [(Stock(chip["maker"], chip["mpn"], chip["value"], chip["footprint"]), 1), (c_in, 1), (pull, 1)]
    if c_t:
        a.add(refs["ct"], "Device:C", c_t.value, c_t.footprint, {"1": vin_net, "2": n_ct})
        placement.append(("near", refs["ct"], u, p["CT"], {"within": 1.0}))
        parts.append((c_t, 1))
    if diode:
        a.add(refs["diode"], "Device:D_Schottky", diode[0].value, diode[0].footprint, {"1": out, "2": gnd})
        placement.append(("near", refs["diode"], u, p["VOUT"], {"within": 3.0}))
        parts.append((diode[0], 1))
    placement.insert(0, ("group", *a.refs))
    sums.append(
        f"{u}: the capacitors close to the IC, wide traces for VIN, VOUT and GND [{chip['short']}, "
        f"{chip['layout']}]"
    )
    entries = {"nets": {vin_net: {"volts": [vin[0], vin[1]], "source": f"the input of the switch block {u}"}}}
    own = next((f for f in ratings.read_facts(facts) if f.speaks_of(chip["mpn"], "", "") >= 2), None)
    sums.append(
        thermal.block_step(
            u, chip["mpn"], own, "this block writes no deck",
        )
    )  # fmt: skip
    if diode:
        sums.append(
            thermal.block_step(
                refs["diode"], diode[0].mpn, diode[1], "this block writes no deck",
            )
        )  # fmt: skip
    return Block("switch", sums, entries, blocks.rows_of(parts), {}, placement,
                 _class(u, "power", [vin_net, out], width))  # fmt: skip


# ---------------------------------------------------------------- ntc


def ntc(  # noqa: PLR0913
    d,
    *,
    vref: tuple[float, float],
    bits: int,
    celsius: tuple[float, ...],
    nets: tuple[str, str, str],
    stock: list[Stock],
    facts: Path,
    sch_at: tuple[float, float],
    pcb_at: tuple[float, float] | None = None,
    filter_farads: float | None = None,
    refs: dict[str, str] | None = None,
    rules: Path = RULES,
) -> Block:
    """An NTC thermistor's divider for an ADC: `nets` = (the ADC's reference, the ADC's input, ground),
    the fixed resistor from the reference to the input and the NTC from the input to ground. `celsius`
    names the temperatures of the table; `bits` is the ADC's. The first stocked NTC the rules hold is
    taken, and the stocked resistor nearest the NTC's resistance at the middle of the span. The table,
    `ntc.csv`, holds each temperature's resistance, voltage as a share of the reference, and code."""
    refs = {"ntc": "TH1", "fixed": "R1", "filter": "C1"} | (refs or {})
    th = refs["ntc"]
    _nets("ntc", th, nets, 3, "the reference, the ADC's input and ground")
    _span("ntc", th, "vref", vref)
    data = blocks.load_rules(rules)["ntc"]
    if not (
        isinstance(bits, int) and bits > 0 and celsius and all(isinstance(c, (int, float)) for c in celsius)
    ):
        raise Refused(
            f"ntc {th}: bits={bits!r} and celsius={celsius!r}: a count of bits and 1 temperature at least"
        )
    lo, hi = data["celsius"]["value"]
    if min(celsius) < lo or max(celsius) > hi:
        raise Refused(
            f"ntc {th}: {min(celsius):g} C to {max(celsius):g} C is outside the NTC's {lo:g} C to {hi:g} C "
            f"[{_doc(data, 'celsius')}]"
        )
    have = _Stock("ntc", th, stock, facts)
    held = have.by_mpn(data["parts"])
    if not held:
        raise Refused(f"ntc {th}: no stocked NTC is one of {', '.join(data['parts'])} [{data['short']}]")
    part, _f, t = held[0]
    ideal = blockcalc.ntc(t["r25"], t["beta"], vref[1], bits, tuple(celsius))
    fixed, ff = have.resistor(refs["fixed"], ideal.value, ideal.source, nearest=True)
    ohms = ratings.part_value(fixed.value)
    got = blockcalc.ntc(t["r25"], t["beta"], vref[1], bits, tuple(celsius), fixed=ohms)
    table = got.more["table"]
    codes = [row[3] for row in table]
    if len(set(codes)) < len(codes):
        raise Refused(
            f"ntc {th}: 2 temperatures of {celsius!r} read 1 code with {fixed.value} on {bits} bits"
        )
    watts = vref[1] ** 2 / (4 * ohms)
    heat = watts / data["dissipation"]["value"]
    r_tol = t["tolerance"] + ff.data["tolerance"]
    sums = [
        f"{refs['fixed']}: {got.sum} [{got.source}]; the stock's nearest to {si(ideal.value, 'ohm')} is "
        f"{fixed.value}",
        f"{th}: {part.mpn}, R25 {si(t['r25'], 'ohm')} with {t['tolerance'] * 100:g} %, B25/85 {t['beta']} K "
        "with "
        f"{t['beta_tolerance'] * 100:g} %; with {refs['fixed']}'s {ff.data['tolerance'] * 100:g} % the "
        "ratio is "
        f"off by {r_tol * 100:g} % at 25 C at the most [{data['short']}, {data['parts_where']}]",
        f"{th}: it dissipates {si(watts, 'W')} at the most (the reference's {_g(vref[1])} V, the NTC equal "
        "to "
        f"{fixed.value}), which warms it {heat:.2g} K at {data['dissipation']['value'] * 1e3:g} mW/K "
        f"[{_doc(data, 'dissipation')}]",
        f"{th}: the reference of the divider is the ADC's own, so the code does not move with it; the "
        "formula is exact at 25 C and 85 C and an estimate elsewhere: the maker's table is the firmware's",
    ]
    ref_net, out, gnd = nets
    a = _Adder(d, sch_at, pcb_at)
    used = {"ntc": th, "fixed": refs["fixed"]} | ({"filter": refs["filter"]} if filter_farads else {})
    _free("ntc", d, used)
    a.add(refs["fixed"], "Device:R", fixed.value, fixed.footprint, {"1": ref_net, "2": out})
    # The NTC's Value names it an NTC: a fixed resistor of its resistance on its footprint would share
    # its parts.csv row, and the thermistor would be bought as the resistor.
    value = f"{t['value']} NTC"
    a.add(th, "Device:Thermistor_NTC", value, data["footprint"], {"1": out, "2": gnd})
    parts = [(fixed, 1), (Stock("Vishay", part.mpn, value, data["footprint"]), 1)]
    if filter_farads:
        c, line = have.capacitor(refs["filter"], filter_farads, vref[1], "the design's filter_farads")
        a.add(refs["filter"], "Device:C", c.value, c.footprint, {"1": out, "2": gnd})
        tau = ratings.part_value(c.value) * ohms / 2
        sums += [
            line,
            f"{refs['filter']}: with the divider's {si(ohms / 2, 'ohm')} at its middle it settles in "
            f"5 x {si(tau, 's')} = {si(5 * tau, 's')}",
        ]
        parts.append((c, 1))
    csv = "celsius,ohms,share,code\n" + "".join(
        f"{c:g},{o:.5g},{v / vref[1]:.5f},{code}\n" for c, o, v, code in table
    )
    return Block("ntc", sums, {"nets": {}}, blocks.rows_of(parts), {"ntc.csv": csv}, [("group", *a.refs)])


# ---------------------------------------------------------------- guard


def guard(  # noqa: PLR0913, PLR0915
    d,
    *,
    vin: tuple[float, float],
    amps: float,
    withstand: float,
    nets: tuple[str, str, str],
    stock: list[Stock],
    facts: Path,
    sch_at: tuple[float, float],
    pcb_at: tuple[float, float] | None = None,
    inrush: tuple[float, float] | None = None,
    pulse_share: float = blockcalc.PULSE_SHARE,
    refs: dict[str, str] | None = None,
    width: float | None = None,
    rules: Path = RULES,
) -> Block:
    """An input's protection between `nets` = (the input, the protected output, ground): a fuse, a
    P-channel transistor that blocks a reversed input (TI SLVA139, figure 3), and a clamp on the output.
    `vin` is the input's range, `amps` the load, `withstand` the greatest voltage the parts behind it
    take, and `inrush` = (the capacitance charged at plug-in, the resistance it charges through), held to
    `pulse_share` of the fuse's pre-arcing I2t (blockcalc.PULSE_SHARE: the block's own margin). When the
    clamp's voltage is over the transistor's gate-source rating, the gate gets a clamp of its own to the
    source and a resistor to ground, `refs` "gate_clamp" and "gate"."""
    refs = {"fuse": "F1", "fet": "Q1", "clamp": "D1", "gate": "R1", "gate_clamp": "D2"} | (refs or {})
    f1 = refs["fuse"]
    _free("guard", d, {k: refs[k] for k in ("fuse", "fet", "clamp")})
    _nets("guard", f1, nets, 3, "the input, the protected output and ground")
    _span("guard", f1, "vin", vin)
    _number("guard", f1, "amps", amps)
    _number("guard", f1, "withstand", withstand)
    data = blocks.load_rules(rules)["guard"]
    have = _Stock("guard", f1, stock, facts)
    fuses = have.of("fuse")
    if not fuses:
        raise Refused(f"guard {f1}: the stock holds no fuse with facts [{_doc(data['fuse'], 'share')}]")
    melt = dict(blockcalc.MFU0603)
    listed = tuple((f.data["amps"], melt[f.data["amps"]]) for _, f in fuses if f.data["amps"] in melt)
    surge = blockcalc.inrush_i2t(inrush[0], vin[1], inrush[1]) if inrush else 0.0
    try:
        chosen = blockcalc.fuse(amps, surge, listed, data["fuse"]["share"]["value"], pulse_share)
    except blockcalc.Unfit as exc:
        held = ", ".join(si(r, "A") for r, _ in sorted(listed)) or "none of the MFU 0603 table"
        raise Refused(f"guard {f1}: {str(exc).removeprefix('fuse: ')}; the stock's ratings: {held}") from None
    fuse, fuse_facts = next((s, f) for s, f in fuses if f.data["amps"] == chosen.value)
    if fuse_facts.data.get("volts", math.inf) < vin[1]:
        raise Refused(
            f"guard {f1}: {fuse.mpn} is rated {si(fuse_facts.data['volts'], 'V')}, under {_g(vin[1])} V"
        )
    sums = [f"{f1}: {chosen.sum}: {fuse.mpn} [{chosen.source}]"]
    if inrush:
        sums.append(
            f"{f1}: the inrush, {si(inrush[0], 'F')} charged to {_g(vin[1])} V through "
            f"{si(inrush[1], 'ohm')}: "
            f"I2t = C x V^2 / (2 x R) = {_g(surge)} A2s, {chosen.more['i2t_share'] * 100:.3g} % of the "
            f"fuse's, at or under the {pulse_share * 100:g} % a pulse at every plug-in may take; the "
            "datasheet prints no share for repeated pulses"
        )
    q = refs["fet"]
    fets = have.by_mpn(data["reverse"]["fets"])
    if not fets:
        raise Refused(f"guard {q}: no stocked transistor is one of {', '.join(data['reverse']['fets'])}")
    fet, fet_facts, t = fets[0]
    gate, drain = fet_facts.data["volts_gate_source"], fet_facts.data["volts_drain_source"]
    if vin[1] > gate or vin[1] > drain:
        raise Refused(
            f"guard {q}: the input reaches {_g(vin[1])} V: the gate, on ground, sees it whole, and {fet.mpn} "
            f"takes {_g(gate)} V from gate to source and {_g(drain)} V from drain to source "
            f"[{fet_facts.source}]"
        )
    dz = refs["clamp"]
    clamps = have.by_mpn(data["clamp"]["clamps"])
    taken, missed = None, []
    for s, _f, c in clamps:
        if c["standoff"] < vin[1]:
            missed.append(f"{s.mpn} stands off {_g(c['standoff'])} V, under the input's {_g(vin[1])} V")
        elif c["clamp"] > withstand:
            missed.append(
                f"{s.mpn} clamps at {_g(c['clamp'])} V, over the {_g(withstand)} V the parts behind take"
            )
        else:
            taken = (s, c)
            break
    if taken is None:
        raise Refused(
            f"guard {dz}: no stocked clamp stands off {_g(vin[1])} V and clamps under {_g(withstand)} V: "
            f"{'; '.join(missed) or 'the stock holds none of the rules'} [{data['clamp']['where']}]"
        )
    clamp, c = taken
    # In a surge the source rides on the clamp's voltage while the gate stays on ground: VGS reaches the
    # whole clamp voltage. Over the gate's rating, a gate clamp from gate to source and a resistor from
    # the gate to ground hold VGS to the gate clamp's breakdown at the current the resistor lets through.
    gate_net = gnd_net = nets[2]
    network = None
    drive = vin[0]
    if c["clamp"] > gate:
        network = _gate_network(refs, have, data, c, gate, vin, fet, fet_facts)
        _free("guard", d, {k: refs[k] for k in ("gate", "gate_clamp")})
        gate_net = f"{q}_G"
        drive = vin[0] - network["rise"]
        sums.extend(network["sums"])
    row = _row(t["rds_on"]["rows"], drive, over=False)
    if row is None or drive <= t["threshold"]["value"]:
        raise Refused(
            f"guard {q}: the least input, {_g(vin[0])} V, gives the gate {_g(drive)} V, under the least VGS "
            f"of {fet.mpn}'s on-resistance table [{t['rds_on']['where']}]"
        )
    drop = amps * row[1]
    junction = fet_facts.data["thermal"]
    held = "on ground" if network is None else f"on {gate_net}, {refs['gate']} to ground"
    sums.append(
        f"{q}: {fet.mpn}, the drain to the input and the gate {held}: on at VGS = -{_g(drive)} V or "
        "more; "
        f"RDS(on) is {si(row[1], 'ohm')} at the most at VGS = -{row[0]:g} V; it drops {si(amps, 'A')} x "
        f"{si(row[1], 'ohm')} = {si(drop, 'V')} and dissipates {si(amps**2 * row[1], 'W')}, "
        f"{junction['theta_ja'] * amps**2 * row[1]:.3g} K over the ambient; a reversed input of "
        f"{_g(vin[1])} V "
        f"is under its {_g(drain)} V [{data['reverse']['where']}; {data['reverse']['drop_where']}; "
        f"{t['rds_on']['where']}; {fet_facts.source}]"
    )
    sums.append(
        f"{dz}: {clamp.mpn} stands off {_g(c['standoff'])} V, the input reaches {_g(vin[1])} V; it clamps at "
        f"{_g(c['clamp'])} V with {_g(c['clamp_amps'])} A, under the {_g(withstand)} V stated [{c['where']}]"
    )
    vin_net, out, gnd = nets
    fused = f"{f1}_OUT"
    a = _Adder(d, sch_at, pcb_at)
    a.add(f1, "Device:Fuse", f"{_g(chosen.value)}A", fuse.footprint, {"1": vin_net, "2": fused})
    fp = t["pins"]
    a.add(q, t["symbol"], t["value"], t["footprint"], {fp["G"]: gate_net, fp["D"]: fused, fp["S"]: out})
    cp = c["pins"]
    a.add(dz, c["symbol"], c["value"], c["footprint"], {cp["K"]: out, cp["A"]: gnd})
    placement = [("near", dz, q, fp["S"], {"within": 3.0})]
    parts = [
        (Stock(fuse.maker, fuse.mpn, f"{_g(chosen.value)}A", fuse.footprint), 1),
        (Stock(t["maker"], fet.mpn, t["value"], t["footprint"]), 1),
        (Stock(c["maker"], clamp.mpn, c["value"], c["footprint"]), 1),
    ]
    if network:
        gz, gc, gr = network["clamp"], network["entry"], network["resistor"]
        gp = gc["pins"]
        a.add(
            refs["gate_clamp"], gc["symbol"], gc["value"], gc["footprint"], {gp["K"]: out, gp["A"]: gate_net}
        )
        a.add(refs["gate"], "Device:R", gr.value, gr.footprint, {"1": gate_net, "2": gnd_net})
        placement.append(("near", refs["gate_clamp"], q, fp["G"], {"within": 3.0}))
        parts += [(Stock(gc["maker"], gz.mpn, gc["value"], gc["footprint"]), 1), (gr, 1)]
    placement.insert(0, ("group", *a.refs))
    rows = blocks.rows_of(parts)
    entries = {"nets": {vin_net: {"volts": [vin[0], vin[1]], "source": f"the input of the guard block {f1}"}}}
    sums.append(
        thermal.block_step(
            q, fet.mpn, fet_facts, "this block writes no deck",
        )
    )  # fmt: skip
    return Block(
        "guard", sums, entries, rows, {}, placement, _class(f1, "power", [vin_net, fused, out], width)
    )


def _gate_network(refs, have, data, c, gate, vin, fet, fet_facts) -> dict:  # noqa: PLR0913
    """The gate clamp and the gate resistor of guard: a stocked clamp of the rules that stands off the
    input (it is off while the input is normal) and breaks down under the gate's rating at its test
    current, and the stock's 10 kohm resistor, which holds the surge's current in the gate clamp under that
    test current and the clamp's leakage at the input's greatest to a small rise of the gate."""
    q, gz = refs["fet"], refs["gate_clamp"]
    ohms = 10e3
    taken, missed = None, []
    for s, _f, gc in have.by_mpn(data["clamp"]["clamps"]):
        if "breakdown" not in gc:
            missed.append(f"{s.mpn}: the rules hold no breakdown voltage of it")
        elif gc["standoff"] < vin[1]:
            missed.append(f"{s.mpn} stands off {_g(gc['standoff'])} V, under the input's {_g(vin[1])} V")
        elif gc["breakdown"][1] >= gate:
            missed.append(f"{s.mpn} breaks down at up to {_g(gc['breakdown'][1])} V, not under {_g(gate)} V")
        elif (c["clamp"] - gc["breakdown"][0]) / ohms > gc["test_amps"]:
            missed.append(f"{s.mpn}: the surge drives over its {si(gc['test_amps'], 'A')} through 10 kohm")
        else:
            taken = (s, gc)
            break
    if taken is None:
        raise Refused(
            f"guard {q}: the clamp's {_g(c['clamp'])} V reaches the gate from the source in a surge, over "
            f"{fet.mpn}'s {_g(gate)} V from gate to source, and no stocked clamp holds the gate: "
            f"{'; '.join(missed) or 'the stock holds none of the rules'} [{data['clamp']['gate_where']}; "
            f"{fet_facts.source}]"
        )
    gate_clamp, gc = taken
    resistor, _ = have.resistor(refs["gate"], ohms, data["clamp"]["gate_where"])
    current = (c["clamp"] - gc["breakdown"][0]) / ohms
    rise = gc["leakage"] * ohms
    sums = [
        f"{q}: in a surge the source reaches the clamp's {_g(c['clamp'])} V and the gate stays on the "
        f"return: over {fet.mpn}'s {_g(gate)} V from gate to source [{c['where']}; {fet_facts.source}]",
        f"{gz}: {gate_clamp.mpn} from the gate to the source, the cathode on the source: it stands off "
        f"{_g(gc['standoff'])} V, the input reaches {_g(vin[1])} V; it holds VGS to its breakdown, "
        f"{_g(gc['breakdown'][1])} V at the most at {si(gc['test_amps'], 'A')}, under {_g(gate)} V: "
        f"{refs['gate']}, {resistor.value} to the return, lets ({_g(c['clamp'])} V - "
        f"{_g(gc['breakdown'][0])} V) / {si(ohms, 'ohm')} = {si(current, 'A')} through it at the most "
        f"[{data['clamp']['gate_where']}; {gc['where']}]",
        f"{refs['gate']}: {gate_clamp.mpn}'s leakage, {si(gc['leakage'], 'A')} at the most at "
        f"{_g(gc['standoff'])} V, raises the gate {si(rise, 'V')} at the most: the least drive is "
        f"{_g(vin[0])} V - {si(rise, 'V')} = {_g(vin[0] - rise)} V [{gc['where']}]",
    ]
    return {"clamp": gate_clamp, "entry": gc, "resistor": resistor, "rise": rise, "sums": sums}


# ---------------------------------------------------------------- swd


def swd(  # noqa: PLR0913
    d,
    *,
    nets: tuple[str, str, str, str],
    sch_at: tuple[float, float],
    pcb_at: tuple[float, float] | None = None,
    reset: str | None = None,
    swo: str | None = None,
    pads: bool = True,
    refs: dict[str, str] | None = None,
    rules: Path = RULES,
) -> Block:
    """The 10-pin Cortex debug connector: `nets` = (the target's supply, SWDIO, SWCLK, ground), with
    `reset` and `swo` when the design has them. `pads` adds a test pad on each signal, for a bed of
    nails when the header is not fitted."""
    refs = {"header": "J1", "pads": "TP1 TP2 TP3 TP4 TP5 TP6"} | (refs or {})
    j = refs["header"]
    _nets("swd", j, nets, 4, "the supply, SWDIO, SWCLK and ground")
    data = blocks.load_rules(rules)["swd"]
    vref, dio, clk, gnd = nets
    p = data["pins"]
    signals = [("VTref", vref), ("SWDIO", dio), ("SWCLK", clk), ("GND", gnd)]
    signals += [(name, net) for name, net in (("RESET", reset), ("SWO", swo)) if net]
    names = refs["pads"].split()[: len(signals)] if pads else []
    if pads and len(names) < len(signals):
        raise Refused(f"swd {j}: {len(signals)} test pads are asked and refs['pads'] names {len(names)}")
    _free("swd", d, {"header": j, "pads": " ".join(names)})
    pins = {p["VTref"]: vref, p["SWDIO"]: dio, p["SWCLK"]: clk} | {n: gnd for n in p["GND"]}
    pins |= {p[name]: net for name, net in (("RESET", reset), ("SWO", swo)) if net}
    a = _Adder(d, sch_at, pcb_at)
    a.add(j, data["symbol"], "SWD", data["footprint"], pins, wide=2.0)
    for ref, (_name, net) in zip(names, signals, strict=False):
        a.add(ref, data["pad"]["symbol"], net, data["pad"]["footprint"], {"1": net}, wide=0.5)
    left = [name for name, net in (("nRESET", reset), ("SWO", swo)) if not net]
    sums = [
        f"{j}: {', '.join(f'{name} on {net}' for name, net in signals)}; pin 7 is the key and pin 8 is open "
        f"[{data['short']}, {data['pins_where']}]",
        f"{j}: {data['header_where']}; KiCad's {data['footprint'].split(':')[1]}",
    ]
    if left:
        sums.append(
            f"{j}: {' and '.join(left)} open: the design names no net for "
            f"{'it' if len(left) == 1 else 'them'}"
        )
    if names:
        sums.append(
            f"{', '.join(names)}: a 1.0 mm pad on {', '.join(net for _, net in signals)}, in this order"
        )
    rows = [blocks.Row("SWD", data["footprint"], 1, "Samtec", "FTSH-105-01-L-DV-K")]
    return Block("swd", sums, {"nets": {}}, rows, {}, [("group", *a.refs)] if names else [])


# ---------------------------------------------------------------- sensor


def sensor(  # noqa: PLR0913
    d,
    *,
    ic: str,
    address: int,
    volts: tuple[float, float],
    speed: str,
    nets: tuple[str, str, str, str],
    stock: list[Stock],
    facts: Path,
    sch_at: tuple[float, float],
    pcb_at: tuple[float, float] | None = None,
    devices: dict[str, str] | None = None,
    pullups: bool = True,
    refs: dict[str, str] | None = None,
    rules: Path = RULES,
    **bus,
) -> Block:
    """An I2C sensor on `nets` = (SDA, SCL, its supply, ground) at `address`: the IC, its bypass
    capacitor and its address pin, then the bus's 2 pull-ups by blocks.i2c, which holds every device on
    the bus (`devices` names the others) and takes `farads=` or `track=` for the bus capacitance.
    `pullups=False` leaves the pull-ups to another block of the same bus."""
    refs = {"ic": "U1", "bypass": "C1", "sda": "R1", "scl": "R2"} | (refs or {})
    u = refs["ic"]
    _free("sensor", d, {"ic": u, "bypass": refs["bypass"]})
    _nets("sensor", u, nets, 4, "SDA, SCL, the supply and ground")
    _span("sensor", u, "volts", volts)
    known = blocks.load_rules(rules)["sensor"]
    if ic not in known:
        raise Refused(f"sensor {u}: {ic} is no sensor of {Path(rules).name}; it holds {', '.join(known)}")
    chip = known[ic]
    lo, hi = chip["supply"]["value"]
    if volts[0] < lo or volts[1] > hi:
        raise Refused(
            f"sensor {u}: the supply, {_g(volts[0])} V to {_g(volts[1])} V, is outside {ic}'s {_g(lo)} V to "
            f"{_g(hi)} V [{_doc(chip, 'supply')}]"
        )
    sda, scl, vdd, gnd = nets
    strap = chip["address"]["value"].get(str(address))
    if strap is None:
        held = ", ".join(f"0x{int(k):02X}" for k in chip["address"]["value"])
        raise Refused(
            f"sensor {u}: {ic} answers at {held}, not at "
            f"{f'0x{address:02X}' if isinstance(address, int) else repr(address)} [{_doc(chip, 'address')}]"
        )
    have = _Stock("sensor", u, stock, facts)
    c, line = have.capacitor(
        refs["bypass"], chip["bypass_farads"]["value"], volts[1], _doc(chip, "bypass_farads")
    )
    p = chip["pins"]
    to = {"gnd": gnd, "supply": vdd, "sda": sda, "scl": scl}[strap]
    a = _Adder(d, sch_at, pcb_at)
    a.add(u, chip["symbol"], chip["value"], chip["footprint"],
          {p["SCL"]: scl, p["SDA"]: sda, p["V+"]: vdd, p["GND"]: gnd,
           p[chip["address"]["pin"]]: to})  # fmt: skip
    a.add(refs["bypass"], "Device:C", c.value, c.footprint, {"1": vdd, "2": gnd})
    sums = [
        f"{u}: {ic} at 0x{address:02X}: {chip['address']['pin']} on {to} [{_doc(chip, 'address')}]",
        line,
        *[f"{u}: {name} open [{chip['short']}, {where}]" for name, where in chip["open"].items()],
    ]
    rows = blocks.rows_of([(Stock(chip["maker"], ic, chip["value"], chip["footprint"]), 1), (c, 1)])
    own = Block("sensor", sums, {"nets": {}}, rows, {},
                [("near", refs["bypass"], u, p["V+"], {"within": 1.0}), ("group", *a.refs)])  # fmt: skip
    if not pullups:
        return own
    at = None if pcb_at is None else (pcb_at[0] + PITCH * a.n, pcb_at[1])
    bus_block = blocks.i2c(
        d, volts=volts, speed=speed, nets=(sda, scl, vdd), devices=(devices or {}) | {u: ic}, stock=stock,
        facts=facts, sch_at=(sch_at[0] + 5 * PITCH * a.n, sch_at[1]), pcb_at=at,
        refs={"sda": refs["sda"], "scl": refs["scl"]}, **bus,
    )  # fmt: skip
    bus_block.placement.append(("group", u, refs["sda"], refs["scl"]))
    return blocks.join("sensor", own, bus_block)


# ---------------------------------------------------------------- display


def display(  # noqa: PLR0913
    d,
    *,
    connector: str,
    pins: dict[str, str],
    supply_pins: tuple[str, ...],
    vin: tuple[float, float],
    amps: float,
    ambient: float,
    nets: tuple[str, str, str],
    stock: list[Stock],
    facts: Path,
    sch_at: tuple[float, float],
    pcb_at: tuple[float, float] | None = None,
    farads: float | None = None,
    inrush: float | None = None,
    refs: dict[str, str] | None = None,
    rules: Path = RULES,
) -> Block:
    """A small display's flat-cable connector behind its own supply switch: `nets` = (the supply, the
    signal that turns the display on, ground). `pins` maps each contact to its net, as the display's
    datasheet numbers them; `supply_pins` are the contacts the switched supply goes to, and a capacitor
    of `farads` (the display's datasheet's; the rules' value when none is given) sits at them. The switch
    is blocks.switch: `amps` is the display's current, and `inrush` the current its capacitor may draw."""
    refs = {"connector": "J1", "bypass": "C3", "ic": "U1", "input": "C1", "ct": "C2", "pull": "R1"} | (
        refs or {}
    )
    j = refs["connector"]
    _free("display", d, {"connector": j, "bypass": refs["bypass"]})
    _nets("display", j, nets, 3, "the supply, the ON signal and ground")
    data = blocks.load_rules(rules)["display"]
    if connector not in data["connectors"]:
        raise Refused(
            f"display {j}: {connector} is no connector of {Path(rules).name}; it holds "
            f"{', '.join(data['connectors'])}"
        )
    plug = data["connectors"][connector]
    contacts = [str(n) for n in range(1, plug["pins"] + 1)]
    wrong = [n for n in [*pins, *supply_pins] if n not in contacts]
    if wrong or not supply_pins:
        what = (
            f"contact {wrong[0]!r} is none of 1 to {plug['pins']}"
            if wrong
            else "supply_pins names no contact"
        )
        raise Refused(f"display {j}: {what} [{plug['where']}]")
    twice = [n for n in supply_pins if n in pins]
    if twice:
        raise Refused(
            f"display {j}: contact {twice[0]} is in pins and in supply_pins: the block gives it the "
            "switched supply"
        )
    vdd_in, on, gnd = nets
    switched = f"{j}_VDD"
    least = data["bypass_farads"]["value"] if farads is None else farads
    have = _Stock("display", j, stock, facts)
    c, line = have.capacitor(refs["bypass"], least, vin[1], data["bypass_farads"]["where"])
    sw = switch(
        d, vin=vin, amps=amps, ambient=ambient, nets=(vdd_in, switched, on, gnd), stock=stock, facts=facts,
        sch_at=sch_at, pcb_at=pcb_at, load_farads=None if inrush is None else ratings.part_value(c.value),
        inrush=inrush, refs={k: refs[k] for k in ("ic", "input", "ct", "pull")}, rules=rules,
    )  # fmt: skip
    at = None if pcb_at is None else (pcb_at[0], pcb_at[1] + 2 * PITCH)
    a = _Adder(d, (sch_at[0], sch_at[1] + 10 * PITCH), at)
    a.add(j, plug["symbol"], plug["value"], plug["footprint"],
          pins | dict.fromkeys(supply_pins, switched) | {plug["mount"]: gnd}, wide=3.0)  # fmt: skip
    a.add(refs["bypass"], "Device:C", c.value, c.footprint, {"1": switched, "2": gnd})
    sums = [
        f"{j}: {connector}, contact{'s' if len(supply_pins) > 1 else ''} {', '.join(supply_pins)} on "
        f"{switched}, "
        f"the switched supply; {len(pins)} of its {plug['pins']} contacts carry the design's nets "
        f"[{plug['where']}]",
        line,
    ]
    own = Block(
        "display", sums, {"nets": {}},
        blocks.rows_of([(Stock(plug["maker"], connector, plug["value"], plug["footprint"]), 1), (c, 1)]), {},
        [
            ("near", refs["bypass"], j, supply_pins[0], {"within": 2.0}),
            ("group", j, refs["bypass"], refs["ic"]),
        ],
    )  # fmt: skip
    return blocks.join("display", sw, own)
