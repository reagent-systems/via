#!/usr/bin/env python3
"""ratings — a schematic held to its parts' ratings.

An electrical rules check knows a pin's type. It does not know that the pin dies above 3.6 V, that a
16 V capacitor on a 12 V rail is past its derating, or that a regulator gives 200 mA. This module judges
those from 4 things a project holds: its netlist, the facts of each part, the voltage of each net that
nothing on the board fixes, and a rule pack whose every limit names its document.

This module holds the parts that need no engine: reading the netlist kicad-cli writes, reading a part's
Value, and working out the voltage span of each net. `tools/workcenter` runs kicad-cli. Standard library
only.
"""

from __future__ import annotations

import csv
import datetime
import fnmatch
import hashlib
import itertools
import json
import math
import os
import re
import xml.etree.ElementTree as ET
from dataclasses import dataclass, field, replace
from pathlib import Path

import clock

# ---------------------------------------------------------------- the Value of a passive part

# A schematic's Value as its writer meant it: m is milli and M is mega (ngspice reads both as milli, and
# KiCad's own netlist writes 1M as 1Meg). Digits after the multiplier are the decimals: 4k7, 4R7.
MULTIPLIER = {
    "p": 1e-12, "n": 1e-9, "u": 1e-6, "µ": 1e-6, "μ": 1e-6, "m": 1e-3, "R": 1.0,
    "k": 1e3, "K": 1e3, "M": 1e6, "Meg": 1e6, "meg": 1e6, "MEG": 1e6, "G": 1e9,
}  # fmt: skip
VALUE_RE = re.compile(r"(\d+)(?:\.(\d+))?(Meg|meg|MEG|[pnuµμmRkKMG])?(\d+)?(?:F|H|Ω|ohm|Ohm|ohms)?")
BARE_RE = re.compile(r"\d+(?:\.\d+)?")  # a number with no prefix and no unit
UNIT_RE = re.compile(r"(?:Meg|meg|MEG|[pnuµμmRkKMG])?(?:F|H|Ω|ohm|Ohm|ohms)?")  # a prefix, a unit or both


def part_value(text: str) -> float | None:
    """The number a Value holds for a resistor, a capacitor or an inductor, in ohms, farads or henries:
    `4k7` is 4700, `100n` is 1e-7, `20m` is 0.02, `1M` is 1e6, and `100 nF` is 1e-7 too. What follows
    the value (`2.2u XAL4020-222`) or a slash (`100nF/50V`) is the part's name or its rating and is
    not read. None when the Value is no number written one of these ways, or holds a bare number
    before a second value (`0402 10k`): a wrong number is a wrong verdict."""
    words = [word.split("/")[0] for word in text.split()]
    if not words:
        return None
    head, rest = words[0], words[1:]
    bare = BARE_RE.fullmatch(head) is not None
    if bare and rest and rest[0] and UNIT_RE.fullmatch(rest[0]):
        head, rest, bare = head + rest[0], rest[1:], False  # `100 nF`: the prefix stands after a space
    found = VALUE_RE.fullmatch(head)
    if not found:
        return None
    whole, decimals, multiplier, after = found.groups()
    if decimals and after:  # 4.7k7
        return None
    if after and not multiplier:
        return None
    if bare and any(VALUE_RE.fullmatch(word) and not BARE_RE.fullmatch(word) for word in rest):
        return None  # `0402 10k`, `1/4W 10k`: 2 numbers, and the bare one is a size or a rating
    return float(f"{whole}.{decimals or after or 0}") * MULTIPLIER.get(multiplier or "R", 1.0)


# ---------------------------------------------------------------- the netlist


@dataclass(frozen=True)
class Node:
    """One pin on a net, as `kicad-cli sch export netlist --format kicadxml` writes it."""

    ref: str
    pin: str  # the pin's number
    name: str  # the pin's name on its symbol; "" for a pin with none (a resistor's)
    kind: str  # KiCad's electrical type: passive, input, output, bidirectional, power_in, power_out, ...
    open: bool  # marked as left open on the sheet (KiCad writes `+no_connect` after the type)


@dataclass
class Part:
    ref: str
    value: str
    footprint: str
    symbol: str  # library:name, as the schematic took it
    in_bom: bool
    fields: dict[str, str] = field(default_factory=dict)
    pins: dict[str, str] = field(default_factory=dict)  # pin number -> net


@dataclass
class Netlist:
    parts: dict[str, Part]
    nets: dict[str, list[Node]]
    absent: list[str] = field(default_factory=list)  # the parts marked DNP: not fitted, so not read


def read_netlist(text: str) -> Netlist:
    """The parts and nets of a netlist in KiCad's XML form. A net of the root sheet is written `/NAME`
    and is NAME here, unless another net has that name already; a net of a sheet below it keeps its
    whole name, `/sub/NAME`. A part marked DNP is not on the board: it is named in `absent` and stands
    on no net. Refuses what it cannot read whole."""
    try:
        root = ET.fromstring(text)
    except ET.ParseError as exc:
        raise ValueError(f"the netlist is not XML: {exc}") from None
    components, nets = root.find("components"), root.find("nets")
    if components is None or nets is None:
        raise ValueError(f"the netlist has no <{'components' if components is None else 'nets'}>")
    parts, absent = {}, []
    for comp in components.findall("comp"):
        source = comp.find("libsource")
        if any(p.get("name") == "dnp" for p in comp.findall("property")):
            absent.append(comp.get("ref", ""))
            continue
        parts[comp.get("ref", "")] = Part(
            ref=comp.get("ref", ""),
            value=comp.findtext("value") or "",
            footprint=comp.findtext("footprint") or "",
            symbol=f"{source.get('lib', '')}:{source.get('part', '')}" if source is not None else "",
            in_bom=all(p.get("name") != "exclude_from_bom" for p in comp.findall("property")),
            fields={f.get("name", ""): f.text or "" for f in comp.findall("fields/field")},
        )
    written = [net.get("name", "") for net in nets.findall("net")]
    out: dict[str, list[Node]] = {}
    for net, raw in zip(nets.findall("net"), written, strict=True):
        root_sheet = raw.startswith("/") and "/" not in raw[1:]
        name = raw[1:] if root_sheet and raw[1:] not in written else raw
        out[name] = []
        for node in net.findall("node"):
            ref, pin = node.get("ref", ""), node.get("pin", "")
            if ref in absent:
                continue
            kind, _, flag = (node.get("pintype") or "").partition("+")
            # kicad-cli 10 writes a pin's name, an underscore and its number: `VDD_3` for pin 3, VDD
            called = (node.get("pinfunction") or "").removesuffix(f"_{pin}")
            out[name].append(Node(ref, pin, called, kind, flag == "no_connect"))
            if ref not in parts:
                raise ValueError(f"net {name} names {ref}, which is no part of the netlist")
            if pin in parts[ref].pins:
                # kicad-cli writes 1 <comp> for 2 symbols of 1 reference, and the pins of both
                raise ValueError(
                    f"{ref} pin {pin} is on {parts[ref].pins[pin]} and on {name}: "
                    f"the schematic holds 2 parts with the reference {ref}"
                )
            parts[ref].pins[pin] = name
    return Netlist(parts, out, absent)


# ---------------------------------------------------------------- resistors between held nets

CORNERS = 4096  # the most corners of resistor tolerances one group is solved at


def _solve(matrix: list[list[float]], right: list[float]) -> list[float]:
    """Gaussian elimination with partial pivoting, for the few nodes of one group."""
    n = len(right)
    rows = [row[:] + [right[i]] for i, row in enumerate(matrix)]
    for col in range(n):
        pivot = max(range(col, n), key=lambda r: abs(rows[r][col]))
        rows[col], rows[pivot] = rows[pivot], rows[col]
        for r in range(col + 1, n):
            factor = rows[r][col] / rows[col][col]
            for c in range(col, n + 1):
                rows[r][c] -= factor * rows[col][c]
    out = [0.0] * n
    for r in range(n - 1, -1, -1):
        out[r] = (rows[r][n] - sum(rows[r][c] * out[c] for c in range(r + 1, n))) / rows[r][r]
    return out


def _group_volts(
    group: list[str],
    inside: list[tuple[str, str, float, float]],
    ohms: list[float],
    fixed: dict[str, tuple[float, float]],
    ends: dict[str, int],
) -> list[float]:
    """The voltage of each node of 1 group of free nodes, with each resistor at the value given and
    each held node at the end of its span that `ends` names."""
    index = {node: i for i, node in enumerate(group)}
    matrix = [[0.0] * len(group) for _ in group]
    right = [0.0] * len(group)
    for (a, b, _, _), r in zip(inside, ohms, strict=True):
        for near, far in ((a, b), (b, a)):
            if near in index:
                matrix[index[near]][index[near]] += 1 / r
                if far in index:
                    matrix[index[near]][index[far]] -= 1 / r
                else:
                    right[index[near]] += fixed[far][ends[far]] / r
    return _solve(matrix, right)


def resistor_spans(
    resistors: list[tuple[str, str, float, float]],
    held: dict[str, tuple[float, float]],
    drops: dict[tuple[str, str], float] | None = None,
) -> dict[str, tuple[float, float]]:
    """The voltage span of each node that only resistors tie to nodes held at a span.

    resistors: (node, node, least ohms, greatest ohms). held: node -> (least volts, greatest volts).
    A network of resistors puts each free node at a mean of its held nodes with weights that are never
    negative, so a node is highest when every held node is highest. Its voltage is monotone in each
    resistance, so over the tolerances the extreme lies at a corner: each group is solved at every
    corner, up to CORNERS of them. A group with more takes the hull of the held nodes it meets, which
    is coarser and never inside the truth. A node no resistor ties to a held node is left out.

    drops, when given, is filled with (node, node) -> the greatest voltage across the resistors
    between the 2, for each resistor of a solved group: the same solves, with each held node at each
    end of its span in turn, since a drop is greatest with one side up and the other down. The top of
    a divider stands its share, not the whole rail."""
    for a, b, least, greatest in resistors:
        if not 0 <= least <= greatest:
            raise ValueError(f"the resistor between {a} and {b} has the values {least} and {greatest}")
    leader: dict[str, str] = {}

    def find(node: str) -> str:
        leader.setdefault(node, node)
        while leader[node] != node:
            leader[node] = leader[leader[node]]
            node = leader[node]
        return node

    for a, b, _, greatest in resistors:
        find(a), find(b)
        if greatest == 0:  # a link: its 2 nodes are 1
            leader[find(a)] = find(b)
    fixed: dict[str, tuple[float, float]] = {}
    for node, (low, high) in held.items():
        seen = fixed.get(find(node))
        fixed[find(node)] = (low, high) if seen is None else (min(low, seen[0]), max(high, seen[1]))
    links = [(find(a), find(b), least, greatest) for a, b, least, greatest in resistors if greatest > 0]
    links = [link for link in links if link[0] != link[1]]
    free = sorted({n for a, b, _, _ in links for n in (a, b)} - set(fixed))
    spans: dict[str, tuple[float, float]] = dict(fixed)
    across: dict[tuple[str, str], float] = {}  # 2 nodes -> the greatest voltage between them, solved
    group_of: dict[str, int] = {}
    for start in free:
        if start in group_of:
            continue
        group, stack = [], [start]
        while stack:
            node = stack.pop()
            if node in group_of:
                continue
            group_of[node] = len(group_of)
            group.append(node)
            stack += [o for a, b, _, _ in links for n, o in ((a, b), (b, a)) if n == node and o not in fixed]
        inside = [link for link in links if link[0] in group or link[1] in group]
        edge = sorted({n for a, b, _, _ in inside for n in (a, b) if n in fixed})
        if not edge:
            continue
        hull = (min(fixed[n][0] for n in edge), max(fixed[n][1] for n in edge))
        loose = [i for i, link in enumerate(inside) if link[2] != link[3]]
        if 2 ** len(loose) > CORNERS or any(link[2] == 0 for link in inside):
            spans.update(dict.fromkeys(group, hull))
            continue
        index = {node: i for i, node in enumerate(group)}
        lows, highs = [hull[1]] * len(group), [hull[0]] * len(group)
        mixed = drops is not None and 2 ** (len(loose) + len(edge)) <= CORNERS
        for corner in itertools.product((2, 3), repeat=len(loose)):
            ohms = [link[2] for link in inside]
            for i, end in zip(loose, corner, strict=True):
                ohms[i] = inside[i][end]
            for end, best, pick in ((0, lows, min), (1, highs, max)):
                volts_at = _group_volts(group, inside, ohms, fixed, dict.fromkeys(edge, end))
                for i, volts in enumerate(volts_at):
                    best[i] = pick(best[i], volts)
            for picks in itertools.product((0, 1), repeat=len(edge)) if mixed else ():
                ends = dict(zip(edge, picks, strict=True))
                at = dict(zip(group, _group_volts(group, inside, ohms, fixed, ends), strict=True))
                at |= {n: fixed[n][ends[n]] for n in edge}
                for a, b, _, _ in inside:
                    across[(a, b)] = max(across.get((a, b), 0.0), abs(at[a] - at[b]))
        spans.update({node: (lows[index[node]], highs[index[node]]) for node in group})
    for a, b, _, _ in resistors if drops is not None else ():
        pair = (find(a), find(b))
        if pair in across or pair[::-1] in across:
            drops[(a, b)] = across.get(pair, across.get(pair[::-1], 0.0))
    return {node: spans[find(node)] for node in leader if node not in held and find(node) in spans}


# ---------------------------------------------------------------- the span of each net

Span = tuple[float, float]
# KiCad's pin types that put nothing on a net. Of a part with no facts, every other pin may.
QUIET_KINDS = frozenset({"input", "power_in", "no_connect"})


@dataclass(frozen=True)
class Drive:
    """What a pin puts on its net while it drives, from `low` to `high` volts. An end is a number, or
    (pin, plus): the voltage of that pin's net plus `plus`. An output swings from its part's ground
    pin to its supply pin; a regulator's output is 2 numbers."""

    low: float | tuple[str, float]
    high: float | tuple[str, float]


@dataclass
class Model:
    """What 1 part does to the nets it sits on, as far as their voltages go.

    ohms: a resistor between the part's 2 pins, least and greatest. (0, 0) joins them.
    links: pairs of pins that are 1 node: a fuse, a ferrite, a jumper.
    passes: (pin, pin, one_way). The 2 pins conduct or not, and nothing says which: a transistor's
        channel, a switch, an inductor. one_way is a diode from the first pin to the second.
    drives: pin -> what it puts on its net.
    quiet: the pins that put nothing on their net. None: every pin not named above is quiet (a
        capacitor). A set: a pin in none of these is a source nothing describes."""

    ohms: Span | None = None
    links: list[tuple[str, str]] = field(default_factory=list)
    passes: list[tuple[str, str, bool]] = field(default_factory=list)
    drives: dict[str, Drive] = field(default_factory=dict)
    quiet: frozenset[str] | None = None
    ohms_pins: tuple[str, str] | None = None  # the 2 pins `ohms` stands between: None, the part's 2 pins
    pulls: list[tuple[str, str, Span]] = field(default_factory=list)  # (pin, pin, ohms): a resistor inside
    # a feedback pin whose divider ends on its part's own floating ground pin -> what a line says of it
    floats: dict[str, str] = field(default_factory=dict)


@dataclass
class Spans:
    """stress: every voltage a net can stand at, with its sources on or off and each output driving
    or released; 0 V is always inside, since any net can be unpowered. A rating is held to it.
    held: what a net's own sources hold it to while they are on. A supply pin's working range is held
    to it. why: for a net with no span, the reason. drops: resistor -> the greatest voltage across it,
    for a resistor with an end that resistors alone hold: solved with its nets, not taken from the
    extremes of the 2 apart. node: net -> its node; the nets a wire joins (a fuse, a ferrite, a link, a
    0 ohm resistor, an inductor) are 1 node, and no voltage stands between 2 of them."""

    stress: dict[str, Span]
    held: dict[str, Span]
    why: dict[str, str]
    drops: dict[str, float] = field(default_factory=dict)
    node: dict[str, str] = field(default_factory=dict)


def _hull(spans: list[Span]) -> Span:
    return (min(s[0] for s in spans), max(s[1] for s in spans))


def net_spans(
    net: Netlist,
    models: dict[str, Model],
    declared: dict[str, Span],
    without: str | tuple[str, str] = "",
    forced: dict[str, Span] | None = None,
    fed: dict[str, list[tuple[str, Span]]] | None = None,
    follows: dict[str, str] | None = None,
) -> Spans:
    """The spans of every net, from the nets the project declares and what each part's model says.

    A net takes the hull of all that can reach it: its own sources, every net it meets through a part
    that may conduct, and, unless a declaration or a regulator holds it, every net it meets through a
    resistor: a released output follows its pull-up. A group of nets that resistors alone tie to
    others, with no source of its own, is solved (resistor_spans): a divider's tap is not its top
    rail. A net that a source nothing describes can reach has no span, unless the project declares it.
    Not modelled: a resistor from a higher rail that lifts a regulator's output while it is off.

    without: (part, pin), a pin whose own drive is left out: a pin is rated against what the others
    put on its net, never against itself, and another pin of its part is another source. An output a
    divider sets (fed) is never left out: the board sets it, and the pin has to stand it. A part's
    name alone leaves out every source of the part.
    forced: nets taken at a span whatever their sources give: a rail at its least, to judge a pin
    whose limit follows that rail.
    fed: net -> (the regulator, the span it holds the net at) for an output no pin's model gives: one
    a divider sets (divider_output).
    follows: net -> the net it follows (Project.follows): it stands from 0 V to that net, as behind a
    switch from it, and takes the net's forced span with it."""
    forced = forced or {}
    follows = {n: r for n, r in (follows or {}).items() if n not in forced}
    declared = {**declared, **forced}
    for name in declared:
        if name not in net.nets:
            raise ValueError(f"the declared net {name} is no net of the schematic")
    leader = {name: name for name in net.nets}

    def find(name: str) -> str:
        while leader[name] != name:
            leader[name] = leader[leader[name]]
            name = leader[name]
        return name

    def nets_of(ref: str, pins: tuple[str, ...]) -> list[str]:
        missing = [p for p in pins if p not in net.parts[ref].pins]
        if missing:
            raise ValueError(f"the facts of {ref} name pin {missing[0]}, which its symbol does not have")
        return [net.parts[ref].pins[p] for p in pins]

    kind_of = {(n.ref, n.pin): n.kind for nodes in net.nets.values() for n in nodes}
    for ref, part in net.parts.items():
        model = models.get(ref)
        if model is None:
            continue
        pairs = list(model.links)
        if model.ohms is not None:
            if model.ohms_pins is None and len(part.pins) != 2:
                raise ValueError(f"{ref} is given a resistance and has {len(part.pins)} pins, not 2")
            if model.ohms[1] == 0:
                pairs.append(model.ohms_pins or tuple(part.pins))
        for pair in pairs:
            a, b = nets_of(ref, pair)
            leader[find(a)] = find(b)

    held_by: dict[str, list[Span]] = {}  # node -> the spans its own sources give
    for name, span in declared.items():
        held_by.setdefault(find(name), []).append(span)
    stated = set(held_by) | {find(n) for n in follows}  # nodes the project states: never unknown
    pinned = {find(name) for name in forced}  # nodes taken at a span: their parts' drives are left out
    onboard: set[str] = set()  # nodes a part of the board holds: a regulator, a pin that drives
    for name, regulators in (fed or {}).items():
        for ref, span in regulators:
            if ref != without and find(name) not in pinned:
                held_by.setdefault(find(name), []).append(span)
                onboard.add(find(name))
    swings: list[tuple[str, str, str, Drive]] = []  # node, ref, pin, a drive that follows other pins
    unknown: dict[str, str] = {}  # node -> why it has no span
    edges: list[tuple[str, str, bool, str]] = []  # node, node, one_way, the part that joins them
    for name, rail in follows.items():  # the rail lifts its follower, as a switch from it would
        if find(rail) != find(name):
            edges.append((find(rail), find(name), True, f"ratings.json, which says {name} follows {rail}"))
    resistors: list[tuple[str, str, float, float, str]] = []
    for ref, part in net.parts.items():
        model = models.get(ref)
        if model is not None and model.ohms is not None and model.ohms[1] > 0:
            ends = [part.pins[p] for p in model.ohms_pins] if model.ohms_pins else part.pins.values()
            a, b = (find(n) for n in ends)
            if a != b:
                resistors.append((a, b, *model.ohms, ref))
        for pin, to, ohms in model.pulls if model is not None else ():  # a resistor inside the part
            a, b = (find(n) for n in nets_of(ref, (pin, to)))
            if a != b:
                resistors.append((a, b, *ohms, f"{ref}'s pull on pin {pin}"))
        for a_pin, b_pin, one_way in model.passes if model is not None else ():
            a, b = (find(n) for n in nets_of(ref, (a_pin, b_pin)))
            if a != b:
                edges.append((a, b, one_way, ref))
        if ref == without:
            continue
        own = without[1] if isinstance(without, tuple) and without[0] == ref else None
        named = set()
        if model is not None:
            named = {p for pair in model.links for p in pair} | {
                p for a, b, _ in model.passes for p in (a, b)
            }
            for pin, drive in model.drives.items():
                (name,) = nets_of(ref, (pin,))
                if find(name) in pinned or pin == own:
                    continue
                if isinstance(drive.low, tuple) or isinstance(drive.high, tuple):
                    swings.append((find(name), ref, pin, drive))
                else:
                    held_by.setdefault(find(name), []).append((drive.low, drive.high))
                    onboard.add(find(name))
        for pin, name in part.pins.items():
            if model is None:
                silent = kind_of[(ref, pin)] in QUIET_KINDS
            else:
                silent = (
                    model.ohms is not None
                    or pin in named
                    or pin in model.drives
                    or model.quiet is None
                    or pin in model.quiet
                    or pin == own
                )
            if not silent and find(name) not in stated:
                unknown.setdefault(
                    find(name), f"{ref} pin {pin} can put a voltage on {name} that nothing states"
                )

    # A resistor does not move a net that a declaration or a regulator holds; a released output it does.
    # A part that may conduct joins 2 such nets all the same: a closed switch between 2 sources. Nothing
    # moves a net the project declares at 0 V, the reference every other voltage is counted from.
    stiff = set(held_by)
    ground = {find(name) for name, span in declared.items() if span == (0.0, 0.0)}
    joins = [(e[0], e[1], e[3], stated) for e in edges] + [(r[0], r[1], r[4], stiff) for r in resistors]
    # A net the project states and no part of the board holds has its source off the board: with the
    # cable out or the driver released, a resistor to another rail moves it. Its held span stays.
    firm = onboard | ground | pinned

    def spread(reasons: dict[str, str]) -> None:
        """A net that meets one with no span, through a resistor or a part that may conduct, has none,
        unless it is one that such a part cannot move."""
        stack = list(reasons)
        while stack:
            node = stack.pop()
            for a, b, ref, firm in joins:
                for near, far in ((a, b), (b, a)):
                    if near == node and far not in firm and far not in reasons:
                        root = reasons[node].split("; ")[0]
                        reasons[far] = f"{root}; {ref} joins the 2 nets"
                        stack.append(far)

    spread(unknown)
    while True:
        span: dict[str, Span] = {}
        for node, spans in held_by.items():
            if node not in unknown:
                span[node] = _hull([*spans, (0.0, 0.0)])

        def widen(node: str, low: float, high: float, span: dict[str, Span] = span) -> bool:
            before = span.get(node)
            after = (
                (min(low, 0.0), max(high, 0.0))
                if before is None
                else (min(before[0], low), max(before[1], high))
            )
            span[node] = after
            return after != before

        def end(
            ref: str, value: float | tuple[str, float], which: int, span: dict[str, Span] = span
        ) -> float | None:
            if not isinstance(value, tuple):
                return value
            (name,) = nets_of(ref, (value[0],))
            return span[find(name)][which] + value[1] if find(name) in span else None

        def reach(ref: str, drive: Drive) -> tuple[float | None, float | None]:
            """The least and the greatest a drive gives. A pin that swings between 2 pins reaches both,
            whichever of the 2 its facts name first."""
            lows = [end(ref, value, 0) for value in (drive.low, drive.high)]
            highs = [end(ref, value, 1) for value in (drive.low, drive.high)]
            if not (isinstance(drive.low, tuple) and isinstance(drive.high, tuple)):
                return lows[0], highs[1]
            if None in lows or None in highs:
                return None, None
            return min(lows), max(highs)

        changed = True
        while changed:
            changed = False
            for node, ref, _, drive in swings:
                low, high = reach(ref, drive)
                if node not in unknown and low is not None and high is not None:
                    changed |= widen(node, low, high)
            for a, b, one_way, _ in edges:
                if a in unknown or b in unknown:
                    continue
                if a in span and b not in ground:  # the first pin lifts the second
                    changed |= widen(b, 0.0 if one_way else span[a][0], span[a][1])
                if b in span and a not in ground:  # the second pin pulls the first down
                    changed |= widen(a, span[b][0], 0.0 if one_way else span[b][1])
            for a, b, *_ in resistors:
                if a in unknown or b in unknown:
                    continue
                if a in span and b not in firm:
                    changed |= widen(b, *span[a])
                if b in span and a not in firm:
                    changed |= widen(a, *span[b])
        stuck = {}
        for node, ref, pin, drive in swings:
            for value, which in ((drive.low, 0), (drive.high, 1)):
                if node not in unknown and node not in stated and end(ref, value, which) is None:
                    (other,) = nets_of(ref, (value[0],))
                    stuck[node] = (
                        f"{ref} pin {pin} swings with its pin {value[0]} on {other}, which has no span"
                    )
        if not stuck:
            break
        unknown.update(stuck)
        spread(unknown)

    held: dict[str, Span] = {}
    sources = {node: list(spans) for node, spans in held_by.items()}
    for name in follows:  # a follower is held where its rail puts it: its source is the project's word
        if find(name) in span:
            sources.setdefault(find(name), []).append(span[find(name)])
    for node, ref, _, drive in swings:
        low, high = reach(ref, drive)
        if node in span and low is not None and high is not None:
            sources.setdefault(node, []).append((low, high))
    for node, spans in sources.items():
        if node in span:
            held[node] = _hull(spans)

    busy = {n for e in edges for n in e[:2]} | set(sources)
    loose = {n for r in resistors for n in r[:2] if n in span and n not in busy}
    across: dict[tuple[str, str], float] = {}
    solved = resistor_spans(
        [r[:4] for r in resistors if r[0] in loose or r[1] in loose],
        {n: span[n] for r in resistors for n in r[:2] if n in span and n not in loose},
        across,
    )
    for node in loose & set(solved):
        span[node] = (min(solved[node][0], 0.0), max(solved[node][1], 0.0))

    out = Spans({}, {}, {})
    out.drops = {r[4]: across[(r[0], r[1])] for r in resistors if (r[0], r[1]) in across}
    for name, nodes in net.nets.items():
        node = out.node[name] = find(name)
        if node in span:
            out.stress[name] = span[node]
            if node in held:
                out.held[name] = held[node]
        elif len(nodes) > 1 or node != name:
            out.why[name] = unknown.get(node, "nothing drives it")
    return out


# ---------------------------------------------------------------- the files a project holds


class Refusal(ValueError):
    """A file the command does not take. The message names the file, the place in it and what is wrong."""


def _json(path: Path) -> object:
    def once(pairs: list[tuple[str, object]]) -> dict:
        """An object whose every key stands 1 time: JSON's own reader keeps the last and says nothing."""
        seen: dict[str, object] = {}
        for key, value in pairs:
            if key in seen:
                raise Refusal(f"{path.name}: `{key}` stands 2 times")
            seen[key] = value
        return seen

    try:
        return json.loads(path.read_text(encoding="utf-8"), object_pairs_hook=once)
    except OSError as exc:
        raise Refusal(f"{path.name}: {exc.strerror}") from None
    except Refusal:
        raise
    except UnicodeDecodeError as exc:
        raise Refusal(f"{path.name}: not UTF-8: {exc}") from None
    except ValueError as exc:
        raise Refusal(f"{path.name}: not JSON: {exc}") from None
    except RecursionError:  # thousands of lists in each other: JSON's reader follows each one deeper
        raise Refusal(f"{path.name}: not JSON: nested deeper than a file of the command is") from None


def _keys(where: str, data: object, required: tuple[str, ...], optional: tuple[str, ...] = ()) -> dict:
    """An object with every required key and no key outside the 2 lists."""
    known = required + optional
    if not isinstance(data, dict):
        raise Refusal(f"{where}: an object is asked, with the keys {', '.join(known)}")
    for key in data:
        if key not in known:
            raise Refusal(f"{where}: `{key}` is no key here; the keys are {', '.join(known)}")
    for key in required:
        if key not in data:
            raise Refusal(f"{where}: `{key}` is missing")
    return data


def _object(where: str, value: object, of: str) -> dict:
    """An object whose keys are the writer's own: the nets, the parts."""
    if not isinstance(value, dict):
        raise Refusal(f"{where}: an object is asked, with 1 key for each {of} it states")
    return value


# Every number of a file is 0 or lies between these 2 on either side of it. No volt, amp, ohm, farad,
# hertz or degree of a board is outside, and inside them the square of a number and the product of 2
# stay numbers: 1e308 V squared is none, and 1e-320 Hz times an inductance is 0, which a ripple is
# divided by. JSON also writes whole numbers of any length, which no float holds.
SMALLEST, GREATEST = 1e-18, 1e15


def _number(
    where: str,
    value: object,
    least: float | None = None,
    most: float | None = None,
    above: float | None = None,
) -> float:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise Refusal(f"{where}: {value!r} is no number")
    if isinstance(value, float) and not math.isfinite(value):
        raise Refusal(f"{where}: {value!r} is no number")
    if value and not SMALLEST <= abs(value) <= GREATEST:
        raise Refusal(f"{where}: a number is 0, or from {SMALLEST:g} to {GREATEST:g} either side of 0")
    if least is not None and value < least:
        raise Refusal(f"{where}: {value:g} is under {least:g}")
    if most is not None and value > most:
        raise Refusal(f"{where}: {value:g} is over {most:g}")
    if above is not None and value <= above:
        raise Refusal(f"{where}: {value:g} is not above {above:g}")
    return float(value)


def _span(where: str, value: object) -> Span:
    if not isinstance(value, list) or len(value) != 2:
        raise Refusal(f"{where}: a span is asked, [least, greatest]")
    low, high = _number(where, value[0]), _number(where, value[1])
    if low > high:
        raise Refusal(f"{where}: the span's first number, {low:g}, is above its second, {high:g}")
    return (low, high)


def _text(where: str, value: object) -> str:
    if not isinstance(value, str) or not value.strip():
        raise Refusal(f"{where}: text is asked, and there is none")
    return value.strip()


def _names(where: str, value: object) -> list[str]:
    if not isinstance(value, list) or not value or not all(isinstance(v, str) and v for v in value):
        raise Refusal(f"{where}: a list of names is asked")
    return value


def _page(where: str, value: object) -> None:
    """A page of the source: a number from 1, or a list of them for facts read on more than 1 page."""
    pages = value if isinstance(value, list) and value else [value]
    if not all(isinstance(p, int) and not isinstance(p, bool) and p > 0 for p in pages):
        raise Refusal(f"{where}: page: a page number is asked, or a list of them")


def _p(page: int | list[int]) -> str:
    """A page as a finding's source names it: `p 4`, `p 4 and 5`."""
    pages = [str(p) for p in (page if isinstance(page, list) else [page])]
    return "p " + (", ".join(pages[:-1]) + " and " + pages[-1] if len(pages) > 1 else pages[0])


DATE_RE = re.compile(r"\d{4}-\d{2}-\d{2}")
URL_RE = re.compile(r"[a-z][a-z0-9+.-]*://\S+")
SHA256_RE = re.compile(r"[0-9a-fA-F]{64}")


def _date(where: str, value: object, or_no: bool = False) -> None:
    """A date the calendar has, as YYYY-MM-DD. `no` too where a second reader may not have read yet:
    any other word there would count as a reading. A day still to come has seen no reading yet: a
    reader writes the day of their own zone, at most 1 day ahead of UTC (UTC+14), so a date after the
    machine's day in UTC plus 1 is refused (`clock.wall_utc_today()`, the run's 1 reading of the
    machine's clock, whatever SOURCE_DATE_EPOCH pins)."""
    if or_no and value == "no":
        return
    try:
        if not isinstance(value, str) or not DATE_RE.fullmatch(value):
            raise ValueError
        day = datetime.date.fromisoformat(value)
    except ValueError:
        raise Refusal(f"{where}: write {'`no`, or ' if or_no else ''}the date as YYYY-MM-DD") from None
    if day > clock.wall_utc_today() + datetime.timedelta(days=1):
        raise Refusal(f"{where}: {value} is after today: write the date the document was read")


def _source(where: str, source: dict) -> None:
    """Where a document stands and who read it: a URL from its scheme on, the SHA256 of the file as 64
    hex digits, the date it was read, and the date a second reader read it or `no`. A source may hold
    no URL and no SHA256; a word in their place is none."""
    if "url" in source and not URL_RE.fullmatch(source["url"]):
        raise Refusal(f"{where}: url: a whole URL is asked, as https://example.com/file.pdf")
    if "sha256" in source and not SHA256_RE.fullmatch(source["sha256"]):
        raise Refusal(f"{where}: sha256: 64 hex digits are asked")
    _date(f"{where}: read", source["read"])
    _date(f"{where}: second_reader", source["second_reader"], or_no=True)


# ---------------------------------------------------------------- a rule pack

# The stresses the command computes. A pack gives each a factor and the place in its document.
STRESSES = (
    "capacitor.voltage",
    "resistor.voltage",
    "resistor.power",
    "diode.reverse",
    "diode.forward_current",
    "mosfet.drain_source",
    "mosfet.gate_source",
    "mosfet.drain_current",
    "fuse.current",
    "ferrite.current",
    "switch.current",
    "rail.load",
    "resistor.wiper",
    "thermistor.voltage",
    "thermistor.current",
    "thermistor.power",
    "varistor.voltage",
    "varistor.power",
    "diode.standoff",
    "bjt.collector_emitter",
    "bjt.collector_current",
    "link.current",
    "switch.voltage",
    "inductor.current",
    "inductor.heating",
    "connector.current",
    "relay.coil",
    "relay.contact",
    "relay.contact_current",
    "fuse.voltage",
    "resistor.open",
    "part.temperature",
)
# The stress judged in C: the board's greatest ambient under the part's own greatest temperature, less the
# margin a pack's rule names (`below_rating`).
WARMTH = "part.temperature"
# What a line says of a part a rule of `maker_limit` holds: the pack's document names no figure for it.
MAKER_LIMIT = "held at the maker's own limit; this pack adds no derating"
DOCUMENT_KEYS = ("issuer", "number", "title", "revision", "url", "sha256", "read", "second_reader")
# The stress the SIM gate judges (tools/thermal.py): a junction's temperature, held to a limit in C.
JUNCTION = "junction.temperature"
JUNCTION_LIMITS = ("celsius", "share", "below_rating")
SHARES = ("max", "by_rating", "no_share", "maker_limit")  # how a rule states its limit: 1 of these
# A resistor whose facts name a `wiper` is of this kind to a pack: a rule may cover it apart.
VARIABLE = "resistor.variable"


@dataclass(frozen=True)
class JunctionRule:
    """A junction's derated limit: the least of a temperature, a share of the part's greatest junction
    temperature, and that temperature less a margin, as many of the 3 as the document names."""

    id: str
    kinds: tuple[str, ...]
    celsius: float | None
    share: float | None
    below: float | None
    where: str
    # the date a second reader compared the rule with its document, or `no`; the document's when the
    # rule names none
    second_reader: str = "no"


@dataclass(frozen=True)
class Rule:
    id: str
    stress: str
    kinds: tuple[str, ...]
    max: float  # the share of the part's rating the stress may reach; of a rule by rating, its greatest
    where: str  # the clause, the table and the page of the pack's document
    above: tuple[str, float, float, float] | None  # ambient or case, from this C, falls to, at this C
    # a share that depends on the part's own rating: (the ratings a row names, its share, its `above`)
    bands: tuple[tuple[tuple[float, ...], float, tuple[str, float, float, float] | None], ...] = ()
    grants: bool = True  # False: the document grants the kind no share, and asks the user to justify one
    maker: bool = False  # True: the document names no figure, and the pack holds the maker's own limit
    below: float = 0.0  # of a rule of WARMTH: how many C under the maker's greatest temperature

    def at(self, rated: float) -> Rule | None:
        """The rule for a part of this rating: the row that names the rating, or None when no row does
        or the rule grants no share. A rule of 1 share is the same for every rating."""
        if not self.grants:
            return None
        if not self.bands:
            return self
        for ratings, share, above in self.bands:
            if any(math.isclose(rated, r, rel_tol=EPS) for r in ratings):
                return Rule(self.id, self.stress, self.kinds, share, self.where, above)
        return None


@dataclass
class Pack:
    name: str
    document: dict[str, str]
    rules: list[Rule]
    junction: list[JunctionRule] = field(default_factory=list)

    def rule(self, stress: str, kind: str) -> Rule | None:
        """The rule for a stress on a part kind: `capacitor` covers `capacitor.ceramic`."""
        for rule in self.rules:
            if rule.stress == stress and any(kind == k or kind.startswith(k + ".") for k in rule.kinds):
                return rule
        return None

    def junction_rule(self, kind: str) -> JunctionRule | None:
        """The first junction rule that covers a part kind, `ic.regulator.linear` or `diode.clamp`."""
        return next(
            (r for r in self.junction if any(kind == k or kind.startswith(k + ".") for k in r.kinds)), None
        )


def read_pack(path: Path) -> Pack:
    """A rule pack of rules/ratings/. No share of it is above 1, and `thermal.limit` keeps a junction's at
    or under the maker's own maximum: a pack takes from a maker's limit and never adds to it."""
    data = _keys(path.name, _json(path), ("pack", "document", "rules"), ("basis",))
    if "basis" in data:  # what the pack is, in words: for whom, and which column of its document
        _text(f"{path.name}: basis", data["basis"])
    document = _keys(f"{path.name}: document", data["document"], DOCUMENT_KEYS)
    for key in DOCUMENT_KEYS:
        _text(f"{path.name}: document: {key}", document[key])
    _source(f"{path.name}: document", document)
    if not isinstance(data["rules"], list) or not data["rules"]:
        raise Refusal(f"{path.name}: rules: a list of rules is asked")
    rules: list[Rule] = []
    junction: list[JunctionRule] = []
    for i, raw in enumerate(data["rules"], start=1):
        where = f"{path.name}: rule {i}"
        if isinstance(raw, dict) and raw.get("stress") == JUNCTION:
            rule = _keys(where, raw, ("id", "stress", "kinds", "where"), (*JUNCTION_LIMITS, "second_reader"))
        else:
            warmth = isinstance(raw, dict) and raw.get("stress") == WARMTH
            shares = ("below_rating", "maker_limit") if warmth else SHARES
            rule = _keys(where, raw, ("id", "stress", "kinds", "where"), (*shares, "above"))
            held = [key for key in shares if key in rule]
            if len(held) > 1:
                names = " and ".join((", ".join(f"`{key}`" for key in shares[:-1]), f"`{shares[-1]}`"))
                raise Refusal(f"{where}: {names}: a rule holds 1 of them")
            if not held:
                names = " or ".join((", ".join(f"`{key}`" for key in shares[:-1]), f"`{shares[-1]}`"))
                raise Refusal(f"{where}: {names} is asked")
            if "no_share" in rule and rule["no_share"] is not True:
                raise Refusal(f"{where}: no_share: true is asked")
            if "no_share" in rule and "above" in rule:
                raise Refusal(f"{where}: above: a rule that grants no share has none to lower")
            if "maker_limit" in rule and rule["maker_limit"] is not True:
                raise Refusal(f"{where}: maker_limit: true is asked")
            if "maker_limit" in rule and "above" in rule:
                raise Refusal(f"{where}: above: a rule of the maker's own limit adds no derating to lower")
        if rule["stress"] not in (*STRESSES, JUNCTION):
            known = ", ".join((*STRESSES, JUNCTION))
            raise Refusal(f"{where}: `{rule['stress']}` is no stress the command computes; they are {known}")
        if _text(f"{where}: id", rule["id"]) in {r.id for r in [*rules, *junction]}:
            raise Refusal(f"{where}: the id `{rule['id']}` stands 2 times")
        # a kind no part has holds nothing: its parts would be held to their own ratings without a word
        known = [*PASSIVE, *OTHER, VARIABLE, *(f"ic.{family}" for family in FAMILIES)]
        for kind in _names(f"{where}: kinds", rule["kinds"]):
            if not any(k == kind or k.startswith(f"{kind}.") for k in known):
                raise Refusal(
                    f"{where}: kinds: `{kind}` names no kind of part; a rule names a kind of the facts or "
                    "its start, as capacitor for capacitor.ceramic"
                )
        if rule["stress"] == JUNCTION:
            if not any(key in rule for key in JUNCTION_LIMITS):
                raise Refusal(f"{where}: 1 limit at least is asked, of {', '.join(JUNCTION_LIMITS)}")
            reader = rule.get("second_reader", document["second_reader"])
            _date(f"{where}: second_reader", reader, or_no=True)
            junction.append(
                JunctionRule(
                    rule["id"],
                    tuple(rule["kinds"]),
                    _number(f"{where}: celsius", rule["celsius"]) if "celsius" in rule else None,
                    _number(f"{where}: share", rule["share"], most=1, above=0) if "share" in rule else None,
                    _number(f"{where}: below_rating", rule["below_rating"], 0)
                    if "below_rating" in rule
                    else None,
                    _text(f"{where}: where", rule["where"]),
                    reader,
                )
            )
            continue
        bands = _bands(where, rule["by_rating"], rule.get("above")) if "by_rating" in rule else ()
        grants, maker = "no_share" not in rule, "maker_limit" in rule
        below = (
            _number(f"{where}: below_rating", rule["below_rating"], above=0)
            if "below_rating" in rule
            else 0.0
        )
        most = (
            max(b[1] for b in bands)
            if bands
            else 1.0
            if maker or below
            else _number(f"{where}: max", rule["max"], 0, 1)
            if grants
            else 0
        )
        rules.append(
            Rule(
                _text(f"{where}: id", rule["id"]),
                rule["stress"],
                tuple(_names(f"{where}: kinds", rule["kinds"])),
                most,
                _text(f"{where}: where", rule["where"]),
                None if bands or "above" not in rule else _above(where, rule["above"], most),
                bands,
                grants,
                maker,
                below,
            )
        )
    return Pack(_text(f"{path.name}: pack", data["pack"]), document, rules, junction)


def _above(where: str, raw: object, most: float) -> tuple[str, float, float, float]:
    """A share that falls in a line with the temperature, from `celsius` to `falls_to` at `at`."""
    term = _keys(f"{where}: above", raw, ("temperature", "celsius", "falls_to", "at"))
    if term["temperature"] not in ("ambient", "case"):
        raise Refusal(f"{where}: above: temperature is `ambient` or `case`")
    above = (
        term["temperature"],
        _number(f"{where}: above: celsius", term["celsius"]),
        _number(f"{where}: above: falls_to", term["falls_to"], 0, 1),
        _number(f"{where}: above: at", term["at"]),
    )
    if above[3] <= above[1]:
        raise Refusal(f"{where}: above: `at` is not above `celsius`")
    if above[2] > most:  # a share that rises with the temperature is no derating
        raise Refusal(f"{where}: above: `falls_to` is above `max`")
    return above


def _bands(where: str, raw: object, above: object) -> tuple:
    """The rows of a rule by rating: each names the ratings it covers, its share, and its own `above`
    or the rule's. A rating stands in 1 row: 2 that Rule.at() would take for 1 are refused."""
    if above is not None:  # held to its form whether or not a row takes it
        _above(where, above, 1)
    if not isinstance(raw, list) or not raw:
        raise Refusal(f"{where}: by_rating: a list of shares is asked")
    bands, seen = [], []
    for i, row in enumerate(raw, start=1):
        here = f"{where}: by_rating {i}"
        row = _keys(here, row, ("rated", "max"), ("above",))
        if not isinstance(row["rated"], list) or not row["rated"]:
            raise Refusal(f"{here}: rated: a list of ratings is asked")
        rated = tuple(_number(f"{here}: rated", r, above=0) for r in row["rated"])
        for r in rated:
            first = next((j for s, j in seen if math.isclose(r, s, rel_tol=EPS)), None)
            if first is not None:
                raise Refusal(f"{here}: rated: {r:g} stands in by_rating {first} too")
            seen.append((r, i))
        share = _number(f"{here}: max", row["max"], 0, 1)
        term = row.get("above", above)
        bands.append((rated, share, None if term is None else _above(here, term, share)))
    return tuple(bands)


def factor(rule: Rule, ambient: float | None) -> tuple[float, str]:
    """The share a rule allows at the project's ambient temperature, and what the report says of it."""
    if rule.above is None:
        return rule.max, ""
    kind, knee, floor, end = rule.above
    if ambient is None:
        return rule.max, f"{rule.id}: judged as under {knee:g} C, since the project states no ambient"
    note = "" if kind == "ambient" else f"{rule.id}: the part's own heating above the ambient is not counted"
    if ambient <= knee:
        return rule.max, note
    if ambient > end:  # past the last temperature the document names, the part is not allowed
        return 0.0, note
    if ambient == end:
        return floor, note
    return rule.max + (floor - rule.max) * (ambient - knee) / (end - knee), note


# ---------------------------------------------------------------- a project's ratings.json

OWNER_RE = re.compile(r"the owner's decision of \d{4}-\d{2}-\d{2}")


# The pack of a project whose ratings.json names none, and the one `--init` writes.
DEFAULT_PACK = "nasa-eee-inst-002"


@dataclass
class Project:
    pack: str
    ambient: float | None
    nets: dict[str, Span]  # the nets nothing on the board fixes, by the netlist's own names
    amps: dict[str, float]  # `R5`, or `J6.1` for 1 pin: a current nothing on the board gives
    # (part, rule) -> the owner's words for the report, or a list of (words of the 1 failure's line
    # that an entry means, the owner's words): an entry accepts 1 failure
    accepted: dict[tuple[str, str], str | list[tuple[str, str]]]
    # `C7`: the greatest voltage across a part of 2 pins, where the spans of its 2 nets cannot give it
    volts: dict[str, float] = field(default_factory=dict)
    # `U1`, or `U1.2` for 1 pad: the heat a part gives off, which `workcenter copper` spreads through
    # the board from its pads, or from the pad named
    watts: dict[str, float] = field(default_factory=dict)
    # (part, text, source): what a block or the designer states it could not judge, printed as not judged
    unjudged: list[tuple[str, str, str]] = field(default_factory=list)
    # (part, key) -> what the facts lack that the maker publishes: a not-judged line with `fill` is the
    # facts' to close, never the owner's to accept
    fill: dict[tuple[str, str], str] = field(default_factory=dict)
    # a net -> the net it follows: a signal that swings from 0 V to the rail its source stands on (a line
    # from another board's driver on a shared rail, a switch's output), at the same moment as that rail
    follows: dict[str, str] = field(default_factory=dict)
    # `RV1`: the RMS voltage of a sinusoidal line across a varistor, an open fuse or an open switch
    rms: dict[str, float] = field(default_factory=dict)

    def states(self, name: str) -> bool:
        """Whether ratings.json states a net, by its volts or by the rail it follows: its source is off
        the board, or the project's word."""
        return name in self.nets or name in self.follows


def read_project(path: Path, net: Netlist) -> Project:
    """A project's ratings.json, held to the netlist: a net or a part it names is one of the schematic."""
    name = path.name
    data = _keys(name, _json(path), ("nets",), ("pack", "ambient", "parts", "accepted", "not_judged"))
    nets: dict[str, Span] = {}
    follows: dict[str, str] = {}
    stated: dict[str, str] = {}  # a net of the schematic -> the key that states it

    def schematic_net(key: str) -> str | None:
        return next((n for n in (key, key.lstrip("/"), f"/{key}") if n in net.nets), None)

    for key, raw in _object(f"{name}: nets", data["nets"], "net").items():
        entry = _keys(f"{name}: nets: {key}", raw, ("source",), ("volts", "follows"))
        _text(f"{name}: nets: {key}: source", entry["source"])
        if ("volts" in entry) == ("follows" in entry):
            raise Refusal(
                f"{name}: nets: {key}: `volts` or `follows`: 1 of the 2 (the span it stands at, or the rail "
                "it swings to with its source)"
            )
        found = schematic_net(key)
        if found is None:
            raise Refusal(f"{name}: nets: {key}: no net of the schematic has this name")
        if found in stated:  # with and without its sheet's slash: the second span would replace the first
            raise Refusal(f"{name}: nets: {key}: this net stands 2 times, as {stated[found]} and as {key}")
        stated[found] = key
        if "volts" in entry:
            nets[found] = _span(f"{name}: nets: {key}: volts", entry["volts"])
            continue
        rail = schematic_net(_text(f"{name}: nets: {key}: follows", entry["follows"]))
        if rail is None:
            raise Refusal(f"{name}: nets: {key}: follows: `{entry['follows']}` is no net of the schematic")
        if rail == found:
            raise Refusal(f"{name}: nets: {key}: follows: a net follows another net, not itself")
        follows[found] = rail
    for found, rail in follows.items():
        if rail in follows:
            raise Refusal(
                f"{name}: nets: {stated[found]}: follows: {stated[rail]} follows a net itself: name the rail "
                f"{stated[rail]} follows"
            )
    ambient = None
    if "ambient" in data:
        entry = _keys(f"{name}: ambient", data["ambient"], ("max", "source"))
        _text(f"{name}: ambient: source", entry["source"])
        ambient = _number(f"{name}: ambient: max", entry["max"])
    amps: dict[str, float] = {}
    volts: dict[str, float] = {}
    watts: dict[str, float] = {}
    rms: dict[str, float] = {}
    for key, raw in _object(f"{name}: parts", data.get("parts", {}), "part or pin").items():
        entry = _keys(f"{name}: parts: {key}", raw, ("source",), ("amps", "volts", "volts_rms", "watts"))
        _text(f"{name}: parts: {key}: source", entry["source"])
        ref, _, pin = key.partition(".")
        if ref not in net.parts or (pin and pin not in net.parts[ref].pins):
            raise Refusal(
                f"{name}: parts: {key}: the schematic has no such part" + (" and pin" if pin else "")
            )
        if "volts_rms" in entry:
            if pin or "volts" in entry:
                raise Refusal(
                    f"{name}: parts: {key}: volts_rms: the part's own line voltage, with no `volts` beside it"
                )
            rms[key] = _number(f"{name}: parts: {key}: volts_rms", entry["volts_rms"], 0)
        if not any(k in entry for k in ("amps", "volts", "volts_rms", "watts")):
            raise Refusal(f"{name}: parts: {key}: `amps`, `volts` or `watts` is asked")
        if "watts" in entry:
            watts[key] = _number(f"{name}: parts: {key}: watts", entry["watts"], 0)
        if "amps" in entry:
            amps[key] = _number(f"{name}: parts: {key}: amps", entry["amps"], 0)
        if "volts" in entry:
            if pin or len(net.parts[ref].pins) != 2:
                raise Refusal(f"{name}: parts: {key}: volts: the voltage across a part of 2 pins is asked")
            volts[key] = _number(f"{name}: parts: {key}: volts", entry["volts"], 0)
    for key in watts:  # a part's heat on the part, or on its pads: both would count it twice
        ref, _, pin = key.partition(".")
        if pin and ref in watts:
            raise Refusal(
                f"{name}: parts: {key}: watts: {ref} states the whole part's heat; state it on the part or "
                "on its pads, not both"
            )
    accepted: dict[tuple[str, str], list[tuple[str, str]]] = {}
    first: dict[tuple[str, str, str], int] = {}
    if not isinstance(data.get("accepted", []), list):
        raise Refusal(f"{name}: accepted: a list is asked")
    for i, raw in enumerate(data.get("accepted", []), start=1):
        where = f"{name}: accepted: entry {i}"
        entry = _keys(where, raw, ("part", "rule", "why", "by"), ("line",))
        if not OWNER_RE.fullmatch(_text(f"{where}: by", entry["by"])):
            raise Refusal(f"{where}: by: write `the owner's decision of YYYY-MM-DD`")
        day = entry["by"].rsplit(" ", 1)[1]
        try:
            datetime.date.fromisoformat(day)
        except ValueError:
            said = f"`{day}` is no date: write `the owner's decision of YYYY-MM-DD`"
            raise Refusal(f"{where}: by: {said}") from None
        if "line" in entry and not (isinstance(entry["line"], str) and entry["line"].strip()):
            raise Refusal(f"{where}: line: words of the failure's line are asked")
        if entry["rule"] == "stated" and "line" not in entry:
            raise Refusal(
                f"{where}: line: an acceptance of rule `stated` names the not-judged line by its key, as "
                "`not_judged` or the block wrote it"
            )
        words = f"{_text(f'{where}: why', entry['why'])} ({entry['by']})"
        key = (_text(f"{where}: part", entry["part"]), _text(f"{where}: rule", entry["rule"]))
        piece = entry.get("line", "")
        if (*key, piece) in first:
            raise Refusal(f"{where}: entry {first[(*key, piece)]} accepts the same part, rule and line")
        first[(*key, piece)] = i
        accepted.setdefault(key, []).append((piece, words))
    unjudged: list[tuple[str, str, str]] = []
    fill: dict[tuple[str, str], str] = {}
    for key, raw in _object(f"{name}: not_judged", data.get("not_judged", {}), "item").items():
        where = f"{name}: not_judged: {key}"
        entry = _keys(where, raw, ("parts", "why", "source"), ("fill",))
        refs = entry["parts"]
        if (
            not isinstance(refs, list)
            or not refs
            or any(not isinstance(r, str) or r not in net.parts for r in refs)
        ):
            raise Refusal(f"{where}: parts: a list of parts of the schematic is asked")
        why, source = _text(f"{where}: why", entry["why"]), _text(f"{where}: source", entry["source"])
        unjudged.append((refs[0], f"{key}: {why}", source))
        if "fill" in entry:
            fill[(refs[0], key)] = _text(f"{where}: fill", entry["fill"])
    pack = _text(f"{name}: pack", data.get("pack", DEFAULT_PACK))  # 1 name for the whole board
    return Project(pack, ambient, nets, amps, accepted, volts, watts, unjudged, fill, follows, rms)


# ---------------------------------------------------------------- the facts of a part

SOURCE_KEYS = (("document", "read", "second_reader"), ("revision", "url", "sha256"))
WHICH = ("mpn", "mpns", "match", "symbol")  # how an entry names the parts it speaks of: exactly 1 of these
# A capacitor's kind alone says it passes no steady current: an entry with no rating keeps its nets
# judged, and the capacitor's own voltage is then the 1 thing the report cannot judge.
# `kept_celsius_at`, `esr` and `esl` are the SIM gate's (tools/partdata.py), not judged here.
# `derating`: the maker's curve of its voltage against the ambient: no pack's share stands above it
CAPACITOR = (
    (),
    (
        "tolerance", "volts", "farads", "dielectric", "kept", "kept_celsius", "kept_celsius_at", "esr", "esl",
        "derating",
    ),
)  # fmt: skip
PASSIVE = {  # kind -> the keys an entry must hold, and those it may
    # `terminals`: a 4-pad (Kelvin) shunt's force and sense pads; `wiper`: a 3-pin trimmer's wiper and
    # ends (`resistor_pins`). Its power is taken between the 2 force pads or the 2 ends.
    # `fusible`: {"figure", "page"}, a fusible resistor's fusing curve: its steady state is a resistor's, and
    # a note names what is not judged of the fault that opens it
    # `derating`: the maker's curve of its power against the ambient: no pack's share stands above it
    "resistor": (("tolerance", "watts", "volts"), ("ohms", "terminals", "wiper", "fusible", "derating")),
    "capacitor.ceramic": CAPACITOR,
    "capacitor.tantalum": CAPACITOR,
    "capacitor.film": CAPACITOR,
    "capacitor.electrolytic": CAPACITOR,
    # an inductor's `kept` is pairs [amps, share of the value kept]: the SIM gate's, not judged here.
    # `ohms_dc` is its DC resistance at the most, which a buck block's dropout sum reads
    "inductor": (("tolerance", "amps_saturation"), ("henries", "amps_rms", "kept", "ohms_dc")),
    "ferrite": ((), ("amps", "volts")),
    # a fuse's and a switch's `volts` is what it stands open, `volts_rms` its rating on a sinusoidal line
    "fuse": (("amps",), ("volts", "volts_rms")),  # a fuse of no style a pack names: held to its own rating
    "fuse.cartridge": (("amps",), ("volts", "volts_rms")),  # NASA EEE-INST-002, section F3, table 4
    "fuse.cermet": (("amps",), ("volts", "volts_rms")),  # metal film on ceramic: ECSS-Q-ST-30-11C, table 6-17
    "link": ((), ("amps",)),  # a 0 ohm part: its rated current, held to the current the project states
    # `pairs`: a switch of more than 2 pins (a rotary switch), the pin pairs its contacts join, as a
    # relay's contacts name theirs; every other pin of its symbol stands in `nc`
    "switch": ((), ("amps", "volts", "volts_rms", "pairs")),
    # a thermistor: its resistance falls as it warms, so it is held at the least its maker's resistance
    # table gives at the board's greatest ambient, `ohms_hot` {"ohms", "celsius", "page"}, by the ratings
    # its maker prints: `volts`, and `watts` or `amps` (a greatest operating current)
    "thermistor": (("ohms_hot",), ("tolerance", "volts", "amps", "watts")),
    # a varistor stands its continuous voltage and conducts above it: `volts_rms` and `volts_dc`, the greatest
    # its maker allows without an end; `amps_standby` {"amps", "volts", "page"}, its greatest leakage at a
    # voltage (and `celsius`, where the maker prints one); `watts`, its rated average dissipation;
    # `derating`, the maker's curve of its voltage and its dissipation against the ambient, `of` volts
    "varistor": (("watts", "amps_standby", "operating"), ("volts_rms", "volts_dc", "derating")),
    "testpoint": ((), ()),
    "mechanical": ((), ()),
    # a crystal passes no steady current; tools/blocks_mcu.py reads its figures, nothing here judges them
    # farads_shunt: C0 typical; farads_shunt_max: C0 at the most; terminals: {"pads": [2 pads], "where"}
    "crystal": (
        ("hertz", "ohms_esr", "farads_load"),
        ("farads_shunt", "farads_shunt_max", "watts_drive", "terminals"),
    ),
}
# The kinds whose facts take `operating`, the greatest temperature the maker rates the part at, {"max",
# "row", "page"}: the board's greatest ambient is held to it, less what the pack's rule takes off.
WARM = tuple(k for k in PASSIVE if k not in ("testpoint", "mechanical", "crystal"))
# The kinds an element of an `assembly` may be of: each is held as a part of its own.
ELEMENTS = ("resistor", "switch")
OTHER = {
    # a part of several elements in 1 body (a joystick: 2 potentiometers and a push switch): `elements`, each
    # {"name", "kind", "pins"} and the keys of its kind, and `operating` {"max", "row", "page"}, the greatest
    # operating temperature its maker prints. `expanded` makes a part of each element, named SL/X.
    "assembly": (("elements", "operating"), ()),
    # `contact`: the maker's rated current per contact, {"amps", "page"}, with `groups` where the maker
    # rates some pins apart, each {"numbers", "amps", "together"} (`contact_rating`); ratings holds each
    # pin's current ratings.json states against it (`connector.current`), derated at the ambient by
    # `derating`. `loaded` {"amps", "contacts", "row", "page"}: its rating of each contact with up to
    # `contacts` of them carrying at once, which alone lets contacts side by side share a net's current
    # `ordering`: {"code", "page"}, the maker's ordering code as its document prints it (Sullins' drawing
    # 11635 prints `_R_C___S__N-RC`, a blank for each place the buyer picks), the 1 way a `match` pattern
    # holds a connector (tools/thermal.py, `connector_unheld`, M395)
    "connector": ((), ("pins", "contact", "derating", "ordering")),
    # a relay: its coil's pins and greatest allowed voltage, its contacts' pairs, current and voltage, and
    # its operating ambient (`ambient`); ratings holds `relay.coil` and `relay.contact`
    "relay": (("coil", "contacts"), ("ambient", "derating")),
    # a rectifier, a switching or a Schottky diode is rated for a reverse voltage; a clamp (a zener, a
    # TVS) stands off its working voltage and conducts above it
    # `volts_forward`: the datasheet's greatest forward voltage at a forward current, {"volts", "amps",
    # "page"}; the SIM gate's thermal check holds a rectifier's heat to it (tools/thermal.py, `floors`)
    # `amps_reverse`: the datasheet's greatest reverse current at a reverse voltage and a temperature,
    # {"amps", "volts", "celsius", "page"}; the SIM gate's bound of a diode's heat reads it with its rated
    # reverse voltage (tools/thermal.py, `bound`)
    "diode.rectifier": (
        ("diodes", "volts_reverse"),
        ("amps_forward", "thermal", "volts_forward", "amps_reverse"),
    ),
    # `ambient` and `theta_ja` ({"value", "row", "page"}, the datasheet's RthetaJA where it prints no
    # junction maximum): the SIM gate's thermal check holds a clamp under its working voltage by its
    # operating ambient, its steady heat its reverse current (tools/thermal.py, `clamp_held`)
    "diode.clamp": (("diodes", "volts_standoff"), ("thermal", "amps_reverse", "ambient", "theta_ja")),
    # an LED: its forward current, its reverse voltage when the datasheet gives one, and its thermal
    # figure (the SIM gate asks every part but a passive or a connector it shows small)
    "diode.led": (
        ("diodes", "amps_forward"),
        ("volts_reverse", "thermal", "volts_forward", "amps_reverse", "ambient", "derating"),
    ),
    # `rds_on_celsius`: the maker's normalized RDS(on) against the case temperature, {"gate_volts",
    # "share": [celsius, share of RDS(on) at 25 C], "figure", "page"}; `rds_on_gate`: RDS(on) against VGS,
    # {"celsius", "ohms": [volts, ohms], "figure", "page"}. tools/blocks_battery.py reads both. `ohms_on`:
    # the datasheet's greatest RDS(on), {"ohms", "celsius", "gate_volts", "page"}; the SIM gate's thermal
    # check holds a MOSFET's heat to it, risen by `rds_on_celsius` (tools/thermal.py, `floors`).
    "transistor.mosfet": (
        ("transistors", "volts_drain_source", "volts_gate_source"),
        ("amps_drain", "watts", "thermal", "rds_on_celsius", "rds_on_gate", "ohms_on"),
    ),
    # a bipolar transistor: its units' base, collector and emitter, VCEO, IC and its thermal figure;
    # `volts_saturation`: its greatest VCE(sat) at a collector current, {"volts", "amps", "page"}, which
    # the SIM gate's thermal check holds a row's measure to (tools/thermal.py, `floors`)
    "transistor.bjt": (
        ("transistors", "volts_collector_emitter"),
        ("amps_collector", "watts", "thermal", "volts_saturation"),
    ),
    # `ambient`: the datasheet's operating ambient maximum, {"max", "row", "page"}, the row's name as
    # printed; `derating`: the maker's curve of a rated load against the ambient, {"of", "points":
    # [[celsius, share]], "figure", "page"} (`workcenter curve` reads it). The SIM gate's thermal check
    # holds a part by them only where the circuit does not set its heat (tools/thermal.py, `ambient_held`).
    "ic": (("family", "pins"), ("needs", "switching", "thermal", "ambient", "derating")),
}
# A row of a datasheet's table that is no operating ambient: a storage, a junction, a case, a board's, a
# die's, a channel's or a shield's temperature (TSTG, TJ, TJMAX, TC, TCASE). A part held by its ambient is
# held to the air it works in, and none of these is that.
NOT_AMBIENT_RE = re.compile(
    r"storage|junction|case|board|die\b|channel|shield|pcb|surface|lead|solder|body|"
    r"\bT_?(?:stg|j|c|jmax|cmax|case|die|pcb|b)\b|\bT_?j\s*\(?max",
    re.I,
)
# A row of `operating` that is no temperature the part works at.
NOT_OPERATING_RE = re.compile(r"storage|solder|reflow|\bT_?stg\b", re.I)
# The row must name the ambient or the free air (TA, T_A, Tamb): an "operating temperature" alone may be
# the case's or the junction's, and the part is then not shown to be rated by the air it works in.
# An "environmental condition" row (Vantron's VOSM6490: "Environmental Condition ... Temperature Operating")
# is the air round the part, its ambient.
AMBIENT_ROW_RE = re.compile(r"ambient|free[- ]?air|environment|\bT_?(?:a|amb)\b|\bT_?opr?_?a\b", re.I)
# The families of an IC whose heat the circuit sets (the drop it chooses): never held by an ambient.
CIRCUIT_HEAT_FAMILIES = ("regulator.linear", "regulator.switching")
# The figures of a datasheet's thermal table, in C/W, as TI SPRA953D names them: the junction to the
# ambient, to the case, to the board, and the 2 characterisation parameters to the package's top and the
# board.
FIGURES = ("theta_ja", "theta_jc", "theta_jb", "psi_jt", "psi_jb")
# The JEDEC test boards a figure is measured on, as TI SPRA953D names them (table 3-1, note 11, page 9).
# JESD51 itself was not read: JEDEC refused Via's client name on 2026-11-17 and 2026-11-18.
BOARDS = {"1s0p": "the low-k 1s0p board of JESD 51-3", "2s2p": "the high-k 2s2p board of JESD 51-7"}
FAMILIES = ("digital", "linear", "regulator.linear", "regulator.switching")
# The topologies a switching regulator's `switching` term takes: the command works out a buck's inductor,
# and reads every topology's `efficiency` (a load's power over it, and the SIM gate's least heat).
TOPOLOGIES = ("buck", "boost", "buck-boost", "inverting", "sepic", "flyback", "cuk")
# The keys that hold a rating, or a value a current is divided by. Each is above 0: a stress is a share
# of its rating, and 0 V, 0 W, 0 A, 0 F and 0 H are wrong facts and no division. `ohms` may be 0, a link.
RATED = (
    "farads",
    "henries",
    "watts",
    "volts",
    "amps",
    "amps_saturation",
    "amps_rms",
    "volts_reverse",
    "volts_standoff",
    "volts_drain_source",
    "volts_gate_source",
    "amps_forward",
    "hertz",
    "ohms_esr",
    "farads_load",
    "farads_shunt",
    "farads_shunt_max",
    "watts_drive",
    "volts_rms",
    "volts_dc",
)
# A pin's role -> the keys it must hold beside numbers, name, role and page, and those it may.
# regulated: the pin its regulator holds at `volts`, or, with `set_by`, at what the divider on its
# feedback pin sets. feedback: the pin its regulator holds at `volts` through a divider from its output.
# `amps` of the 2 is what the regulator gives; `from` names the supply pin that current comes from.
ROLES = {
    "supply": (("abs",), ("operating", "amps")),
    "ground": ((), ()),
    # `farads`: the pin's greatest capacitance; `sink`: the current an open drain sinks at its low voltage,
    # {"amps", "volts"}. The I2C block (tools/blocks_i2c.py) reads both.
    # `pull`: a resistor inside the part from the pin to another of its pins, {"ohms": [least, greatest],
    # "to": a pin name, "page"} (an input's internal pull-down that a maker's divider is drawn with)
    "input": (("abs",), ("operating", "farads", "pull")),
    "analog": (("abs",), ("operating", "pull")),
    "output": (("abs", "swing"), ("amps", "operating")),
    "io": (("abs", "swing"), ("amps", "operating", "farads", "sink", "pull")),
    "open_drain": (("abs", "swing"), ("amps", "operating", "farads", "sink", "pull")),
    # a reference's output may stand in no table of limits: `abs` is then left out, and a note says so
    "regulated": ((), ("abs", "volts", "set_by", "amps", "from")),
    "feedback": (("abs", "volts"), ("amps", "from")),
    "switched": (("abs", "swing"), ()),
    "nc": ((), ()),
}
SWING = {"output": 2, "io": 2, "switched": 2, "open_drain": 1}  # how many pins a role's swing names
OUTSIDE = ("source", "load", "nothing")  # what stands behind a connector's pin
# The documents this file cites, by their ids in rules/references/index.json (`workcenter references rules`).
CITES = {
    "ti-slva477c": "section 2, the efficiency; equations 1, 2, 4 and 11",
    "ti-spra953d": "the names of a datasheet's thermal figures",
    "nasa-eee-inst-002": "section F3, table 4: a cartridge fuse's current by its rating",
    "ecss-q-st-30-11c-rev2": "table 6-17 and clause 6.17.1a: a cermet fuse, and no share for another",
}
# TI SLVA477C, "Basic Calculation of a Buck Converter's Power Stage" (revised September 2026): the
# efficiency its section 2 names for a duty cycle when a datasheet gives none, and where its sums stand.
BUCK_EFFICIENCY = 0.9
BUCK_NOTE = "TI SLVA477C, equations 1, 2 and 4"
DIVIDER_NOTE = "TI SLVA477C, equation 11"


@dataclass
class Facts:
    """What a datasheet says of 1 part, or of every part a pattern names."""

    where: str  # the file, and the entry's place in it
    kind: str
    data: dict

    def speaks_of(self, mpn: str, symbol: str, footprint: str, value: str | None = None) -> int:
        """How closely the entry names a part: 3 by its part number, 2 by a pattern of it, 1 by its
        symbol (and its footprint, when the entry names one, and its value, when the entry lists the
        `values` it speaks of), 0 not at all. A symbol's entry speaks only of a part with no part
        number: a part that has one is another part until an entry names its number."""
        data = self.data
        valued = self.of_value(value)
        if mpn and (data.get("mpn") == mpn or mpn in data.get("mpns", ())):
            return 3 if valued else 0
        if mpn and "match" in data and fnmatch.fnmatchcase(mpn, data["match"]):
            return 2
        by_symbol = data.get("symbol") == symbol and fnmatch.fnmatchcase(
            footprint, data.get("footprint", "*")
        )
        return 1 if by_symbol and valued and not mpn else 0

    def of_value(self, value: str | None) -> bool:
        """Whether the entry speaks of a part of this schematic Value: every Value when it lists none, or
        the part's Value is not known. A series' entry speaks of the values its maker makes in it, as
        numbers; a connector's of the Values it lists, as text."""
        if "values" not in self.data or value is None:
            return True
        if self.kind == "connector":
            return value.strip() in [v.strip() for v in self.data["values"]]
        return part_value(value) in [part_value(v) for v in self.data["values"]]

    @property
    def name(self) -> str:
        """The part number, the pattern or the symbol the entry names its parts by."""
        data = self.data
        return data.get("mpn") or data.get("match") or data.get("symbol") or data["mpns"][0]

    @property
    def source(self) -> str:
        source = self.data["source"]
        return ", ".join(v for v in (source["document"], source.get("revision", "")) if v)

    @property
    def thermal_source(self) -> str:
        """The document the thermal figures and their pages are read from: the thermal block's own
        source when it names one, else the entry's."""
        own = self.data.get("thermal", {}).get("source")
        return ", ".join(filter(None, (own["document"], own.get("revision")))) if own else self.source

    @property
    def read_twice(self) -> bool:
        return self.data["source"]["second_reader"] != "no"


def _limit(where: str, value: object) -> None:
    """A limit: a number, {"pin": NAME, "plus": X} for another pin's voltage plus X, or a list of such."""
    for one in value if isinstance(value, list) and value else [value]:
        if isinstance(one, dict):
            _keys(where, one, ("pin", "plus"))
            _text(f"{where}: pin", one["pin"])
            _number(f"{where}: plus", one["plus"])
        else:
            _number(where, one)


def _ordered(where: str, low: object, high: object) -> None:
    """The 2 ends of a span of limits stand least first. A number is held to a number, and a limit that
    follows a pin to one that follows the same pin, by what each adds. A number and a limit that
    follows a pin cannot be held to each other."""
    for a in low if isinstance(low, list) else [low]:
        for b in high if isinstance(high, list) else [high]:
            if isinstance(a, dict) and isinstance(b, dict):
                if a["pin"] == b["pin"] and a["plus"] > b["plus"]:
                    first, second = (f"pin {one['pin']} {one['plus']:+g}" for one in (a, b))
                    raise Refusal(f"{where}: the span's first limit, {first}, is above its second, {second}")
            elif not isinstance(a, dict) and not isinstance(b, dict) and a > b:
                raise Refusal(f"{where}: the span's first number, {a:g}, is above its second, {b:g}")


def _pin_facts(where: str, pins: object) -> None:
    if not isinstance(pins, list) or not pins:
        raise Refusal(f"{where}: pins: a list of pins is asked")
    # a name or a role that is no text is refused at its own pin, below
    named = [p for p in pins if isinstance(p, dict) and isinstance(p.get("name"), str)]
    names = [p["name"] for p in named]
    role_of = {p["name"]: p.get("role") for p in named}
    supplies = [name for name, role in role_of.items() if role == "supply"]
    held: dict[str, str] = {}  # a pin number -> the name of the pin that holds it
    for i, raw in enumerate(pins, start=1):
        # a pin is named by its name, never by its place in the list: "pin 38" reads as the pin numbered
        # 38. A name that is no text, or that 2 entries share, is named by the entry's place, said so.
        own = raw.get("name") if isinstance(raw, dict) else None
        unique = isinstance(own, str) and own.strip() and names.count(own) == 1
        here = f"{where}: pin {own.strip()}" if unique else f"{where}: entry {i} of pins"
        role = raw.get("role") if isinstance(raw, dict) else None
        if not isinstance(role, str) or role not in ROLES:
            raise Refusal(f"{here}: role: one of {', '.join(ROLES)} is asked")
        required, optional = ROLES[role]
        if "abs" in required and "abs" not in raw:
            # A maker who prints no absolute limit for a pin prints its working range: the pin is then
            # held to that range, which lies inside any absolute limit (`judge`). Never the range as `abs`.
            if "operating" not in raw:
                raise Refusal(
                    f"{here}: `abs` is missing: its absolute limits, or `operating` where its maker "
                    "prints none"
                )
            required = tuple(k for k in required if k != "abs")
            optional = (*optional, "operating")
        pin = _keys(here, raw, ("numbers", "name", "role") + required, ("page",) + optional)
        _text(f"{here}: name", pin["name"])
        # 1 name names 1 entry, and 1 number stands in 1: a limit, a swing and a rail's load find a pin
        # by its name, and the second entry of a name or of a number would be judged on the first one's
        first = next(j for j, p in enumerate(pins, start=1) if p in named and p["name"] == pin["name"])
        if first != i:
            raise Refusal(f"{here}: name: `{pin['name']}` is the name of entry {first} of pins too")
        here = f"{where}: pin {pin['name'].strip()}"
        for number in _names(f"{here}: numbers", pin["numbers"]):
            if number in held:
                other = "2 times" if held[number] == pin["name"] else f"in pin {held[number]} too"
                raise Refusal(f"{here}: numbers: `{number}` stands {other}")
            held[number] = pin["name"]
        if role == "regulated" and ("volts" in pin) == ("set_by" in pin):
            raise Refusal(f"{here}: `volts`, or `set_by` with the name of its feedback pin: 1 of the 2")
        if "set_by" in pin:
            _text(f"{here}: set_by", pin["set_by"])
            if role_of.get(pin["set_by"]) != "feedback":
                raise Refusal(f"{here}: set_by: `{pin['set_by']}` is no pin of role feedback")
            for key in ("amps", "from"):
                if key in pin:
                    raise Refusal(f"{here}: `{key}` stands on the feedback pin {pin['set_by']}")
        elif role in ("regulated", "feedback"):
            if "from" in pin and pin["from"] not in supplies:
                raise Refusal(f"{here}: from: `{pin['from']}` is no pin of role supply")
            if "from" not in pin and len(supplies) > 1:
                raise Refusal(
                    f"{here}: `from` is missing: which of {', '.join(supplies)} its current comes from"
                )
        if role not in ("ground", "nc") and "page" not in pin:
            raise Refusal(f"{here}: `page` is missing: the datasheet's page the numbers stand on")
        if "page" in pin:
            _page(here, pin["page"])
        # A supply pin's working range is 2 numbers. A signal pin's, like its absolute limits, may follow
        # another pin: "0 to VCC".
        for key in ("abs",) if role == "supply" else ("abs", "operating"):
            if key not in pin:
                continue
            if not isinstance(pin[key], list) or len(pin[key]) != 2:
                raise Refusal(f"{here}: {key}: a span of 2 limits is asked, [least, greatest]")
            if pin[key][1] is None:
                raise Refusal(f"{here}: {key}: the greatest limit is asked; only the least may be null")
            if pin[key][0] is None and key != "abs":
                raise Refusal(f"{here}: {key}: a span of 2 limits is asked, [least, greatest]")
            # `abs` [null, greatest]: the maker prints no least ("Voltage on any pin, Vmax 4 V"); the pin is
            # then held at its part's ground on that end (`judge`)
            for end in pin[key] if pin[key][0] is not None else pin[key][1:]:
                _limit(f"{here}: {key}", end)
                for one in end if isinstance(end, list) else [end]:
                    if isinstance(one, dict) and one["pin"] not in names:
                        raise Refusal(f"{here}: {key}: `{one['pin']}` is no pin name of this part")
            if pin[key][0] is not None:
                _ordered(f"{here}: {key}", *pin[key])
        for key in ("operating", "volts") if role == "supply" else ("volts",):
            if key in pin:
                _span(f"{here}: {key}", pin[key])
        if "amps" in pin and role in ("regulated", "feedback"):
            # what the regulator gives: its load is divided by it
            _number(f"{here}: amps", pin["amps"], above=0)
        elif "amps" in pin:
            _number(f"{here}: amps", pin["amps"], 0)
        if "farads" in pin:
            _number(f"{here}: farads", pin["farads"], above=0)
        if "pull" in pin:
            pull = _keys(f"{here}: pull", pin["pull"], ("ohms", "to", "page"))
            least, greatest = _span(f"{here}: pull: ohms", pull["ohms"])
            if least <= 0:
                raise Refusal(f"{here}: pull: ohms: a resistance above 0 is asked")
            if _text(f"{here}: pull: to", pull["to"]) not in names or pull["to"] == pin["name"]:
                raise Refusal(f"{here}: pull: to: `{pull['to']}` is no pin name of this part")
            _page(f"{here}: pull", pull["page"])
        if "sink" in pin:
            sink = _keys(f"{here}: sink", pin["sink"], ("amps", "volts"))
            _number(f"{here}: sink: amps", sink["amps"], above=0)
            _number(f"{here}: sink: volts", sink["volts"], 0)
        if "swing" in pin:
            swing = _names(f"{here}: swing", pin["swing"])
            if len(swing) != SWING[role] or any(s not in names for s in swing):
                known = ", ".join(map(str, names))
                raise Refusal(f"{here}: swing: {SWING[role]} of this part's pin names are asked, of {known}")
            if len(set(swing)) != len(swing):  # between 1 pin and itself an output drives nothing
                raise Refusal(f"{here}: swing: `{swing[0]}` stands 2 times: the 2 names are 2 pins")


def _needs(where: str, needs: object, names: list[str]) -> None:
    if not isinstance(needs, list):
        raise Refusal(f"{where}: needs: a list is asked")
    for i, raw in enumerate(needs, start=1):
        here = f"{where}: needs {i}"
        what = next((k for k in ("capacitor", "inductor") if isinstance(raw, dict) and k in raw), None)
        if what is None:
            raise Refusal(f"{here}: `capacitor` or `inductor` is asked")
        need = _keys(here, raw, (what, "page"))
        _page(here, need["page"])
        if what == "capacitor":  # a need for 0 asks for nothing
            part = _keys(f"{here}: capacitor", need[what], ("from", "to", "farads_min"), ("effective",))
            _number(f"{here}: capacitor: farads_min", part["farads_min"], above=0)
            if not isinstance(part.get("effective", False), bool):
                raise Refusal(f"{here}: capacitor: effective: true or false is asked")
        else:
            part = _keys(f"{here}: inductor", need[what], ("from", "to"), ("henries", "amps_saturation_min"))
            if "henries" in part:
                _span(f"{here}: inductor: henries", part["henries"])
            if "amps_saturation_min" in part:
                _number(f"{here}: inductor: amps_saturation_min", part["amps_saturation_min"], above=0)
        for end in ("from", "to"):
            if part[end] not in names:
                raise Refusal(f"{here}: {what}: {end}: `{part[end]}` is no pin name of this part")
        if part["from"] == part["to"]:
            raise Refusal(
                f"{here}: {what}: `{part['from']}` stands in `from` and in `to`: a part stands between 2 pins"
            )


# What `--facts-skeleton` writes in place of every fact the datasheet gives: no reader takes it for a
# number, a name or a date, and the loader names its place before any other check.
FILL = "FILL"


def _unfilled(value: object, path: tuple[str, ...] = ()) -> tuple[str, ...] | None:
    """The place of the first `FILL` in an entry, in the file's order: a pin of `pins` by its name."""
    return next(_fills(value, path), None)


def _fills(value: object, path: tuple[str, ...] = ()):
    """The place of every `FILL` in an entry, in the file's order."""
    if value == FILL:
        yield path
        return
    items: list[tuple[tuple[str, ...], object]] = []
    if isinstance(value, dict):
        items = [((*path, str(k)), v) for k, v in value.items()]
    elif isinstance(value, list):
        for i, v in enumerate(value, start=1):
            named = path[-1:] == ("pins",) and isinstance(v, dict) and isinstance(v.get("name"), str)
            items.append(((*path[:-1], f"pin {v['name']}") if named else (*path, str(i)), v))
    for place, v in items:
        yield from _fills(v, place)


# Places a skeleton fills that are no number of the datasheet's, so they carry no page.
NO_PAGE = {("kind",), ("source", "document"), ("source", "url"), ("source", "sha256"), ("source", "read")}


def _fill_line(where: str, places: list[tuple[str, ...]]) -> str:
    """1 line for a file's `FILL`s: how many stand, and the first by its place with what it asks."""
    first = places[0]
    at = ": ".join(first) or "the entry"
    count = f"{len(places)} `{FILL}` to read, the first at {at}"
    if first == ("kind",):
        asks = f"write its kind, 1 of {', '.join([*PASSIVE, *OTHER])}"
    elif first in NO_PAGE:
        asks = {
            "document": "write the datasheet's name",
            "url": "write where the datasheet is published",
            "sha256": "write the datasheet file's SHA256",
            "read": "write the day it was read, as 2026-12-01",
        }[first[-1]]
    else:
        asks = "write what the datasheet gives, with its page"
    return f"{where}: {count}: {asks}"


def _facts(where: str, raw: object) -> Facts:
    places = list(_fills(raw))
    if places:
        raise Refusal(_fill_line(where, places))
    kind = raw.get("kind") if isinstance(raw, dict) else None
    if not isinstance(kind, str) or (kind not in PASSIVE and kind not in OTHER):
        raise Refusal(f"{where}: kind: one of {', '.join([*PASSIVE, *OTHER])} is asked")
    required, optional = PASSIVE.get(kind) or OTHER[kind]
    if kind in WARM and "operating" not in required:
        optional = (*optional, "operating")
    data = _keys(
        where, raw, ("kind", "source") + required, WHICH + ("footprint", "values", "note", "nc") + optional
    )
    if sum(key in data for key in WHICH) != 1:
        raise Refusal(f"{where}: exactly 1 of {', '.join(WHICH)} says which parts the entry speaks of")
    if "footprint" in data and "symbol" not in data:
        raise Refusal(f"{where}: `footprint` narrows a `symbol`, and the entry names none")
    if "values" in data:
        # A connector's entry may name the schematic Values it speaks of, on its symbol's entry or its
        # part number's: what stands behind a joint's or a terminal's pins is the board's, and 2 parts of
        # 1 number or 1 symbol may stand on a source and on a load. A passive's values are numbers.
        if "symbol" not in data and not (kind == "connector" and ("mpn" in data or "mpns" in data)):
            raise Refusal(
                f"{where}: `values` narrows a `symbol`, or a connector's part number, and the entry names "
                "neither"
            )
        for value in _names(f"{where}: values", data["values"]):
            if kind != "connector" and part_value(value) is None:
                raise Refusal(
                    f"{where}: values: `{value}` is no value of a resistor, a capacitor or an inductor"
                )
    for key in ("mpn", "match", "symbol", "footprint", "note", "dielectric"):
        if key in data:
            _text(f"{where}: {key}", data[key])
    if "mpns" in data:
        _names(f"{where}: mpns", data["mpns"])
    if kind == "thermistor":
        hot = _keys(f"{where}: ohms_hot", data["ohms_hot"], ("ohms", "celsius", "page"))
        _number(f"{where}: ohms_hot: ohms", hot["ohms"], above=0)
        _number(f"{where}: ohms_hot: celsius", hot["celsius"])
        _page(f"{where}: ohms_hot", hot["page"])
        if "watts" not in data and "amps" not in data:
            raise Refusal(
                f"{where}: `watts` or `amps`: the rating its maker prints, its power or its current"
            )
    if "operating" in data:
        term = _keys(f"{where}: operating", data["operating"], ("max", "row", "page"))
        _number(f"{where}: operating: max", term["max"])
        row = _text(f"{where}: operating: row", term["row"])
        if NOT_OPERATING_RE.search(row):
            raise Refusal(
                f"{where}: operating: row: `{row}` is a storage or a soldering temperature: write the "
                "datasheet's operating row"
            )
        _page(f"{where}: operating", term["page"])
    if kind == "assembly":
        _elements(where, data)
    if kind == "varistor":
        if "volts_rms" not in data and "volts_dc" not in data:
            raise Refusal(f"{where}: `volts_rms` or `volts_dc`: its greatest continuous voltage is asked")
        term = _keys(f"{where}: amps_standby", data["amps_standby"], ("amps", "volts", "page"), ("celsius",))
        for key in ("amps", "volts"):
            _number(f"{where}: amps_standby: {key}", term[key], above=0)
        if "celsius" in term:
            _number(f"{where}: amps_standby: celsius", term["celsius"])
        _page(f"{where}: amps_standby", term["page"])
    if "fusible" in data:
        term = _keys(f"{where}: fusible", data["fusible"], ("figure", "page"))
        _text(f"{where}: fusible: figure", term["figure"])
        _page(f"{where}: fusible", term["page"])
    if "pairs" in data:  # a switch's contacts: each 2 pins its contact joins
        pairs = data["pairs"]
        if (
            not isinstance(pairs, list)
            or not pairs
            or any(
                not isinstance(pair, list) or len(pair) != 2 or len(set(map(str, pair))) != 2
                for pair in pairs
            )
        ):
            raise Refusal(f"{where}: pairs: a list of pin pairs is asked, [[pin, pin], ...]")
        for pair in pairs:
            _names(f"{where}: pairs", pair)
    if "nc" in data:  # pins of the symbol the datasheet leaves unconnected (`_covered`)
        nc = _keys(f"{where}: nc", data["nc"], ("numbers", "page"))
        _names(f"{where}: nc: numbers", nc["numbers"])
        _page(f"{where}: nc", nc["page"])
    if "ordering" in data:  # the document's ordering code a connector's `match` keeps (M395)
        if "match" not in data:
            raise Refusal(
                f"{where}: ordering: the document's ordering code reads a `match`, and the entry names none"
            )
        order = _keys(f"{where}: ordering", data["ordering"], ("code", "page"))
        _text(f"{where}: ordering: code", order["code"])
        _page(f"{where}: ordering", order["page"])
    source = _keys(f"{where}: source", data["source"], *SOURCE_KEYS)
    for key, value in source.items():
        _text(f"{where}: source: {key}", value)
    _source(f"{where}: source", source)
    for key in ("ohms", "ohms_dc"):  # 0 ohm is a link
        if key in data:
            _number(f"{where}: {key}", data[key], 0)
    for key in RATED:
        if key in data:
            _number(f"{where}: {key}", data[key], above=0)
    if isinstance(data.get("amps_drain"), list):  # a rating that falls with temperature: [celsius, amps]
        pairs = data["amps_drain"]
        if len(pairs) < 2 or not all(isinstance(p, list) and len(p) == 2 for p in pairs):
            raise Refusal(f"{where}: amps_drain: a number is asked, or 2 or more pairs [celsius, amps]")
        degrees = [_number(f"{where}: amps_drain: celsius", p[0]) for p in pairs]
        for pair in pairs:
            _number(f"{where}: amps_drain: amps", pair[1], 0)
        if degrees != sorted(set(degrees)):
            raise Refusal(f"{where}: amps_drain: the celsius rise from pair to pair")
    elif "amps_drain" in data:
        _number(f"{where}: amps_drain", data["amps_drain"], above=0)
    if "tolerance" in data:
        _number(f"{where}: tolerance", data["tolerance"], 0, 0.99)
    # the share of its value a part keeps: a capacitor's at a voltage and at a temperature, an inductor's
    # at a current
    # `kept_celsius_at`: the maker's temperature curve at 1 bias, {"volts": V, "kept": [celsius, share]}
    if "kept_celsius_at" in data:
        at = _keys(f"{where}: kept_celsius_at", data["kept_celsius_at"], ("volts", "kept"))
        _number(f"{where}: kept_celsius_at: volts", at["volts"], above=0)
    # `esr` and `esl`: a capacitor's series resistance and inductance at the frequency it was read at
    for key, unit in (("esr", "ohms"), ("esl", "henries")):
        if key in data:
            part = _keys(f"{where}: {key}", data[key], (unit, "hz"))
            _number(f"{where}: {key}: {unit}", part[unit], above=0)
            _number(f"{where}: {key}: hz", part["hz"], above=0)
    for key, unit, least, kept in (
        ("kept", "amps" if kind == "inductor" else "volts", 0, data.get("kept")),
        ("kept_celsius", "celsius", None, data.get("kept_celsius")),
        ("kept_celsius_at: kept", "celsius", None, data.get("kept_celsius_at", {}).get("kept")),
    ):
        if kept is None:
            continue
        if (
            not isinstance(kept, list)
            or len(kept) < 2
            or not all(isinstance(p, list) and len(p) == 2 for p in kept)
        ):
            raise Refusal(f"{where}: {key}: 2 or more pairs [{unit}, fraction of the value kept] are asked")
        xs = [_number(f"{where}: {key}: {unit}", p[0], least) for p in kept]
        for pair in kept:
            # no part keeps 0 % of its value: a share of 0 makes C or L zero in a deck
            _number(f"{where}: {key}: fraction", pair[1], most=1.5, above=0)
        if xs != sorted(set(xs)):
            raise Refusal(f"{where}: {key}: the {unit} rise from pair to pair")
    for key, at, unit, pairs in (
        ("rds_on_celsius", "gate_volts", "celsius", "share"),
        ("rds_on_gate", "celsius", "volts", "ohms"),
    ):
        if key in data:
            curve = _keys(f"{where}: {key}", data[key], (at, pairs, "figure", "page"))
            _number(f"{where}: {key}: {at}", curve[at])
            _text(f"{where}: {key}: figure", curve["figure"])
            _page(f"{where}: {key}", curve["page"])
            points = curve[pairs]
            if (
                not isinstance(points, list)
                or len(points) < 2
                or not all(isinstance(p, list) and len(p) == 2 for p in points)
            ):
                raise Refusal(f"{where}: {key}: {pairs}: 2 or more pairs [{unit}, {pairs}] are asked")
            xs = [_number(f"{where}: {key}: {unit}", p[0]) for p in points]
            for point in points:
                _number(f"{where}: {key}: {pairs}", point[1], above=0)
            if xs != sorted(set(xs)):
                raise Refusal(f"{where}: {key}: the {unit} rise from pair to pair")
    for key, ends in (
        ("diodes", ("anode", "cathode")),
        (
            "transistors",
            ("base", "collector", "emitter") if kind == "transistor.bjt" else ("gate", "drain", "source"),
        ),
    ):
        if key in data:
            if not isinstance(data[key], list) or not data[key]:
                raise Refusal(f"{where}: {key}: a list is asked")
            for i, one in enumerate(data[key], start=1):
                for end in _keys(f"{where}: {key} {i}", one, ends):
                    if isinstance(one[end], list):  # a part with several pins for 1 end
                        _names(f"{where}: {key} {i}: {end}", one[end])
                    else:
                        _text(f"{where}: {key} {i}: {end}", one[end])
    for key, asks in (
        ("ohms_on", ("ohms", "celsius", "gate_volts", "page")),
        ("volts_forward", ("volts", "amps", "page")),
        ("volts_saturation", ("volts", "amps", "page")),
        ("amps_reverse", ("amps", "volts", "celsius", "page")),
    ):
        if key not in data:
            continue
        # A forward or saturation voltage may be the datasheet's rows at several currents: the SIM gate's
        # floor reads the row at a current no greater than the stated one, which may be a typical value
        # off the maker's curve (`typical`), and its bound the greatest value at a current no less.
        rows = key in ("volts_forward", "volts_saturation") and isinstance(data[key], list)
        if rows and not data[key]:
            raise Refusal(f"{where}: {key}: 1 row or a list of rows is asked")
        terms = [(f"{where}: {key} {i}", one) for i, one in enumerate(data[key], 1)] if rows else []
        for here, raw in terms or [(f"{where}: {key}", data[key])]:
            term = _keys(
                here, raw, asks, ("typical",) if rows or key in ("volts_forward", "volts_saturation") else ()
            )
            for name in asks[:-1]:
                _number(f"{here}: {name}", term[name], above=None if name == "celsius" else 0)
            _page(here, term["page"])
            if not isinstance(term.get("typical", False), bool):
                raise Refusal(f"{here}: typical: true or false is asked")
    if "theta_ja" in data:
        term = _keys(f"{where}: theta_ja", data["theta_ja"], ("value", "row", "page"))
        _number(f"{where}: theta_ja: value", term["value"], above=0)
        _text(f"{where}: theta_ja: row", term["row"])
        _page(f"{where}: theta_ja", term["page"])
    if "thermal" in data:
        # the greatest junction temperature and the figures, all on the pages `page` names
        term = _keys(
            f"{where}: thermal",
            data["thermal"],
            ("junction_max", "page"),
            (*FIGURES, "junction_operating", "boards", "source"),
        )
        most = _number(f"{where}: thermal: junction_max", term["junction_max"], above=0)
        # the recommended operating junction's maximum, where the maker prints one under the absolute one:
        # no pack's limit stands above it (tools/thermal.py, `limit`)
        if (
            "junction_operating" in term
            and _number(f"{where}: thermal: junction_operating", term["junction_operating"], above=0) > most
        ):
            raise Refusal(
                f"{where}: thermal: junction_operating: {term['junction_operating']:g} is above "
                f"junction_max, {most:g}"
            )
        _page(f"{where}: thermal", term["page"])
        if "source" in term:
            # a maker that prints its thermal figures in another document than the entry's (Nordic's
            # Hardware Design Guidelines beside its Product Specification): the pages are that document's
            own = _keys(f"{where}: thermal: source", term["source"], *SOURCE_KEYS)
            for key, value in own.items():
                _text(f"{where}: thermal: source: {key}", value)
            _source(f"{where}: thermal: source", own)
        if not any(key in term for key in FIGURES):
            raise Refusal(f"{where}: thermal: 1 figure at least is asked, of {', '.join(FIGURES)}")
        for key in FIGURES:
            if key in term:
                _number(f"{where}: thermal: {key}", term[key], above=0)
        if "boards" in term:
            # the JEDEC board each figure was measured on, as the datasheet's thermal table says
            said = f"{where}: thermal: boards"
            boards = _keys(said, term["boards"], ("page",), FIGURES)
            _page(said, boards["page"])
            if len(boards) == 1:
                raise Refusal(f"{said}: 1 figure at least is asked, of {', '.join(FIGURES)}")
            for key in (k for k in FIGURES if k in boards):
                if not isinstance(boards[key], str) or boards[key] not in BOARDS:
                    raise Refusal(
                        f"{said}: {key}: `{boards[key]}` is no JEDEC board Via knows; they are "
                        f"{', '.join(BOARDS)}"
                    )
                if key not in term:
                    raise Refusal(f"{said}: {key}: the facts give no {key}")
    if "ambient" in data:
        here = f"{where}: ambient"
        term = _keys(here, data["ambient"], ("max", "row", "page"))
        _number(f"{here}: max", term["max"])
        _page(here, term["page"])
        row = _text(f"{here}: row", term["row"])
        if NOT_AMBIENT_RE.search(row):
            raise Refusal(
                f"{here}: row: `{row}` is a storage, a junction, a case, a board's or a die's temperature, "
                "not the operating ambient: write the datasheet's operating ambient row, or `thermal` for a "
                "junction"
            )
        if not AMBIENT_ROW_RE.search(row):
            raise Refusal(
                f"{here}: row: `{row}` does not name the ambient or the free air (TA): an operating "
                "temperature alone may be the case's or the junction's; write the row that names the "
                "ambient, "
                "or `thermal` for a junction"
            )
        if kind == "ic" and data["family"] in CIRCUIT_HEAT_FAMILIES:
            raise Refusal(
                f"{here}: a {data['family']}'s heat is set by the drop the circuit chooses: its junction is "
                "judged (`thermal`), never its ambient; choose a part whose maker prints a thermal figure"
            )
    if "derating" in data:
        here = f"{where}: derating"
        curve = _keys(here, data["derating"], ("of", "points", "figure", "page"))
        _text(f"{here}: of", curve["of"])
        _text(f"{here}: figure", curve["figure"])
        _page(here, curve["page"])
        if "ambient" not in data and kind != "connector" and kind not in WARM:
            raise Refusal(
                f"{here}: a derating curve governs an ambient rating, and the facts give no `ambient`"
            )
        points = curve["points"]
        if (
            not isinstance(points, list)
            or len(points) < 2
            or not all(isinstance(p, list) and len(p) == 2 for p in points)
        ):
            raise Refusal(f"{here}: points: 2 or more pairs [celsius, share of the rated load] are asked")
        xs = [_number(f"{here}: points: celsius", p[0]) for p in points]
        for point in points:
            _number(f"{here}: points: share", point[1], 0, 1)
        if sorted(set(xs)) != xs:
            raise Refusal(f"{here}: points: the celsius rise from pair to pair")
        what = {
            "diode.led": ("amps_forward",),
            "relay": ("contacts",),
            "connector": ("contact",),
            "resistor": ("watts",),
            "varistor": ("volts",),
        }.get(kind, ("volts",) if kind.startswith("capacitor") else None)
        if kind == "ic":
            what = tuple(p["name"] for p in data["pins"] if isinstance(p, dict) and "amps" in p)
        if curve["of"] not in (what or ()):
            raise Refusal(
                f"{here}: of: one of {', '.join(what or ('nothing',))} is asked: the load it derates"
            )
    if kind == "connector" and "contact" in data:
        contact = _keys(f"{where}: contact", data["contact"], ("amps", "page"), ("groups", "loaded"))
        _number(f"{where}: contact: amps", contact["amps"], above=0)
        _page(f"{where}: contact", contact["page"])
        if "loaded" in contact:
            here = f"{where}: contact: loaded"
            _keys(here, contact["loaded"], ("amps", "contacts", "row", "page"))
            _number(f"{here}: amps", contact["loaded"]["amps"], above=0)
            if contact["loaded"]["amps"] > contact["amps"]:
                raise Refusal(f"{here}: amps: over the {contact['amps']:g} A of 1 contact")
            count = contact["loaded"]["contacts"]
            if not isinstance(count, int) or isinstance(count, bool) or count < 2:
                raise Refusal(f"{here}: contacts: how many carry it at once, 2 or more, is asked")
            _text(f"{here}: row", contact["loaded"]["row"])
            _page(here, contact["loaded"]["page"])
        groups = contact.get("groups", [])
        if not isinstance(groups, list):
            raise Refusal(f"{where}: contact: groups: a list is asked")
        for i, group in enumerate(groups, start=1):
            here = f"{where}: contact: groups {i}"
            _keys(here, group, ("numbers", "amps", "together"))
            _names(f"{here}: numbers", group["numbers"])
            _number(f"{here}: amps", group["amps"], above=0)
            if not isinstance(group["together"], bool):
                raise Refusal(f"{here}: together: true or false is asked")
    if kind == "relay":
        coil = _keys(f"{where}: coil", data["coil"], ("pins", "volts_max", "celsius", "page"), ("derating",))
        if len(_names(f"{where}: coil: pins", coil["pins"])) != 2:
            raise Refusal(f"{where}: coil: pins: the coil's 2 pins are asked")
        _number(f"{where}: coil: volts_max", coil["volts_max"], above=0)
        _number(f"{where}: coil: celsius", coil["celsius"])
        _page(f"{where}: coil", coil["page"])
        if "derating" in coil:
            _curve(f"{where}: coil: derating", coil["derating"])
        contacts = _keys(f"{where}: contacts", data["contacts"], ("pairs", "amps", "volts", "page"))
        pairs = contacts["pairs"]
        if (
            not isinstance(pairs, list)
            or not pairs
            or not all(
                isinstance(p, list) and len(p) == 2 and all(isinstance(n, str) for n in p) for p in pairs
            )
        ):
            raise Refusal(f"{where}: contacts: pairs: a list of [common pin, contact pin] is asked")
        _number(f"{where}: contacts: amps", contacts["amps"], above=0)
        _number(f"{where}: contacts: volts", contacts["volts"], above=0)
        _page(f"{where}: contacts", contacts["page"])
    if kind == "resistor" and "terminals" in data and "wiper" in data:
        raise Refusal(f"{where}: `terminals` is a 4-pad shunt's and `wiper` a trimmer's: 1 of the 2")
    if kind == "resistor" and "terminals" in data:
        term = _keys(f"{where}: terminals", data["terminals"], ("force", "sense", "page"))
        for end in ("force", "sense"):
            if len(_names(f"{where}: terminals: {end}", term[end])) != 2:
                raise Refusal(f"{where}: terminals: {end}: 2 pins are asked")
        _page(f"{where}: terminals", term["page"])
    if kind == "resistor" and "wiper" in data:
        term = _keys(f"{where}: wiper", data["wiper"], ("pin", "ends", "page"), ("amps",))
        _text(f"{where}: wiper: pin", term["pin"])
        if len(_names(f"{where}: wiper: ends", term["ends"])) != 2:
            raise Refusal(f"{where}: wiper: ends: the element's 2 end pins are asked")
        if "amps" in term:
            _number(f"{where}: wiper: amps", term["amps"], above=0)
        _page(f"{where}: wiper", term["page"])
    if kind == "connector":
        if not isinstance(data.get("pins", []), list):
            raise Refusal(f"{where}: pins: a list of pins is asked")
        for i, pin in enumerate(data.get("pins", []), start=1):
            numbers = pin.get("numbers") if isinstance(pin, dict) else None
            said = isinstance(numbers, list) and numbers and all(isinstance(n, str) for n in numbers)
            here = f"{where}: pin {', '.join(numbers)}" if said else f"{where}: entry {i} of pins"
            _keys(here, pin, ("numbers", "outside"))
            _names(f"{here}: numbers", pin["numbers"])
            if pin["outside"] not in OUTSIDE:
                raise Refusal(f"{here}: outside: one of {', '.join(OUTSIDE)} is asked")
    if kind == "ic":
        if data["family"] not in FAMILIES:
            raise Refusal(f"{where}: family: one of {', '.join(FAMILIES)} is asked")
        _pin_facts(where, data["pins"])
        _needs(where, data.get("needs", []), [p["name"] for p in data["pins"]])
        if "switching" in data:
            here = f"{where}: switching"
            if data["family"] != "regulator.switching":
                raise Refusal(f"{here}: the family is {data['family']}, not regulator.switching")
            term = _keys(
                here, data["switching"], ("topology", "hertz", "page"), ("efficiency", "ohms_on", "node")
            )
            _page(here, term["page"])
            if "ohms_on" in term:
                _keys(f"{here}: ohms_on", term["ohms_on"], ("ohms", "page"))
                _number(f"{here}: ohms_on: ohms", term["ohms_on"]["ohms"], above=0)
                _page(f"{here}: ohms_on", term["ohms_on"]["page"])
            if "node" in term and term["node"] not in [p["name"] for p in data["pins"]]:
                raise Refusal(f"{here}: node: {term['node']} is the name of no pin of these facts")
            if term["topology"] not in TOPOLOGIES:
                raise Refusal(
                    f"{here}: topology: one of {', '.join(TOPOLOGIES)} is asked; the command computes a "
                    "buck's inductor, and of any other its `efficiency` alone"
                )
            if _span(f"{here}: hertz", term["hertz"])[0] <= 0:
                raise Refusal(f"{here}: hertz: the least frequency is above 0")
            if "efficiency" in term and _number(f"{here}: efficiency", term["efficiency"], 0, 1) == 0:
                raise Refusal(f"{here}: efficiency: a share above 0 is asked")
    return Facts(where, kind, data)


def _elements(where: str, data: dict) -> None:
    """The elements of an `assembly`, each held to the form of a part of its kind: a resistor (a
    potentiometer with its `wiper`; its `tolerance` where the maker prints one) or a switch, with the pins
    of the symbol it stands on. No pin stands in 2 elements, and no element's name is a pin's number.
    ratings.json states a switch's current on its first pin, and a wiper's on the wiper."""
    elements = data["elements"]
    if not isinstance(elements, list) or len(elements) < 2:
        raise Refusal(f"{where}: elements: a list of 2 or more is asked")
    names: list[str] = []
    pins: list[str] = []
    for i, raw in enumerate(elements, start=1):
        here = f"{where}: element {i}"
        if not isinstance(raw, dict) or raw.get("kind") not in ELEMENTS:
            raise Refusal(f"{here}: kind: one of {', '.join(ELEMENTS)} is asked")
        for key in ("name", "pins"):
            if key not in raw:
                raise Refusal(f"{here}: {key}: is asked")
        name = _text(f"{here}: name", raw["name"])
        if name in names:
            raise Refusal(f"{here}: the name {name} stands 2 times")
        names.append(name)
        here = f"{where}: element {name}"
        mine = _names(f"{here}: pins", raw["pins"])
        for pin in mine:
            if pin in pins:
                raise Refusal(f"{here}: pins: pin {pin} stands in 2 elements")
            pins.append(pin)
        entry = {k: v for k, v in raw.items() if k not in ("name", "pins")}
        if raw["kind"] == "resistor":
            entry.setdefault("tolerance", 0)
            if "terminals" in entry or "fusible" in entry:
                raise Refusal(f"{here}: a shunt and a fusible resistor are parts of their own")
        else:
            for key in ("amps", "volts"):
                if key not in entry:
                    raise Refusal(f"{here}: {key}: its rating is asked")
        for pin in [entry["wiper"].get("pin"), *entry["wiper"].get("ends", [])] if "wiper" in entry else []:
            if pin not in mine:
                raise Refusal(f"{here}: its wiper and ends name pin {pin}, and its pins do not")
        _facts(here, {**entry, "mpn": name, "source": data["source"]})
    for i, name in enumerate(names, start=1):
        if name in pins or "/" in name or "." in name:
            raise Refusal(f"{where}: element {i}: name: {name} is a pin's number, or holds a / or a dot")


def expanded(
    net: Netlist, mpns: dict[str, str], facts: list[Facts]
) -> tuple[Netlist, dict[str, str], list[Facts]]:
    """The netlist with each part of several elements as 1 part for each element, named `SL/X`, on its own
    pins, with facts of its own: every line, and the SIM gate's thermal rule, then holds an element as a
    part of its kind. A pin of the symbol no element names is refused, unless the facts list it `nc`. A
    netlist with no such part comes back as it is."""
    whole: dict[str, Facts] = {}
    for ref, part in net.parts.items():
        try:
            found = facts_of(facts, part, mpns.get(ref, ""))
        except Refusal:  # 2 entries speak of it: `judge` and the thermal rule each say so
            continue
        if found is not None and found.kind == "assembly":
            whole[ref] = found
    if not whole:
        return net, mpns, facts
    parts: dict[str, Part] = {}
    numbers, made, on = dict(mpns), {}, {}
    for ref, part in net.parts.items():
        found = whole.get(ref)
        if found is None:
            parts[ref] = part
            continue
        _covered(found, part, [p for e in found.data["elements"] for p in e["pins"]])
        numbers.pop(ref, None)
        for element in found.data["elements"]:
            name = f"{ref}/{element['name']}"
            mpn = f"{found.name}/{element['name']}"
            parts[name] = replace(part, ref=name, pins={p: part.pins[p] for p in element["pins"]})
            numbers[name] = mpn
            on.update({(ref, p): name for p in element["pins"]})
            if (id(found), element["name"]) in made:
                continue
            data = {k: v for k, v in element.items() if k not in ("name", "pins")}
            if element["kind"] == "resistor" and "tolerance" not in data:
                data.update(tolerance=0, untold=True)  # the maker prints none: no span is worked from it
            data.update(mpn=mpn, source=found.data["source"], element=True)
            made[(id(found), element["name"])] = Facts(
                f"{found.where}: element {element['name']}", element["kind"], data
            )
    nets = {
        name: [replace(n, ref=on[(n.ref, n.pin)]) if (n.ref, n.pin) in on else n for n in nodes
               if n.ref not in whole or (n.ref, n.pin) in on]
        for name, nodes in net.nets.items()
    }  # fmt: skip
    return replace(net, parts=parts, nets=nets), numbers, [*facts, *made.values()]


def read_facts(folder: Path) -> list[Facts]:
    """Every entry of every *.json in a facts folder. A file holds 1 part, or {"parts": [...]}."""
    out = []
    unread = []  # every file's FILLs, named at once: 1 run names them all, not 1 a run
    for path in sorted(folder.glob("*.json")):
        data = _json(path)
        if isinstance(data, dict) and set(data) == {"parts"} and isinstance(data["parts"], list):
            entries = [(f"{path.name}: part {i}", raw) for i, raw in enumerate(data["parts"], start=1)]
        else:
            entries = [(path.name, data)]
        unread += [(name, places) for name, raw in entries if (places := list(_fills(raw)))]
    if unread:
        total = sum(len(places) for _, places in unread)
        head = f"{total} `{FILL}` to read in {len(unread)} facts entr{'y' if len(unread) == 1 else 'ies'}"
        raise Refusal("\n".join([head, *(_fill_line(name, places) for name, places in unread)]))
    for path in sorted(folder.glob("*.json")):
        data = _json(path)
        if isinstance(data, dict) and set(data) == {"parts"}:
            if not isinstance(data["parts"], list) or not data["parts"]:
                raise Refusal(f"{path.name}: parts: a list of parts is asked")
            out += [_facts(f"{path.name}: part {i}", raw) for i, raw in enumerate(data["parts"], start=1)]
        else:
            out.append(_facts(path.name, data))
    return out


def facts_of(facts: list[Facts], part: Part, mpn: str) -> Facts | None:
    """The entry that names a part most closely: its part number before a pattern, a pattern before its
    symbol. None when none names it. 2 entries that name it equally closely are refused."""
    # a block's stock line names no value: it is matched by its part number, symbol and footprint
    close = [f.speaks_of(mpn, part.symbol, part.footprint, getattr(part, "value", None)) for f in facts]
    best = max(close, default=0)
    found = [f for f, level in zip(facts, close, strict=True) if best and level == best]
    narrowed = [f for f in found if "values" in f.data]
    if len(found) > 1 and len(narrowed) == 1:  # the entry that names the part's Value names it closer
        found = narrowed
    if len(found) > 1:
        name = mpn or part.symbol
        raise Refusal(f"{found[0].where} and {found[1].where} both speak of {part.ref} ({name})")
    return found[0] if found else None


def _plain(name: str) -> str:
    """A pin's name as 2 documents may spell it: `~{CHG}` and `CHG` are 1 name, `V+` and `V-` are 2."""
    return re.sub(r"[^a-z0-9+-]", "", name.lower())


def _ends(value: str | list[str]) -> list[str]:
    """The pins of 1 end of a diode or a transistor: 1 pin number, or the list of them."""
    return [value] if isinstance(value, str) else list(value)


def rated_at(value: float | list[list[float]], ambient: float | None) -> tuple[float | None, str]:
    """A rating a datasheet states at several temperatures, at the project's ambient: between 2 points
    by a line, the first point when the project states no ambient (the second answer says so), and
    None past the last point, where the data ends."""
    if not isinstance(value, list):
        return float(value), ""
    if ambient is None:
        return value[0][1], f"rated as at {value[0][0]:g} C, since the project states no ambient"
    if ambient <= value[0][0]:
        return value[0][1], ""
    for (t0, a0), (t1, a1) in itertools.pairwise(value):
        if ambient <= t1:
            return a0 + (a1 - a0) * (ambient - t0) / (t1 - t0), ""
    return None, f"its rating is stated up to {value[-1][0]:g} C, and the ambient is {ambient:g} C"


def resistor_pins(facts: Facts, part: Part) -> tuple[str, str]:
    """The 2 pins a resistor's current and power stand between: a 4-pad shunt's force pads, a trimmer's
    ends, else its 2 pins."""
    term = facts.data.get("terminals") or facts.data.get("wiper")
    if term is None:
        return _two_pins(facts, part)
    pins = term["force"] if "force" in term else term["ends"]
    named = [*pins, *term.get("sense", []), *([term["pin"]] if "pin" in term else [])]
    _held_pins(facts, part, named)
    if sorted(set(named)) != sorted(part.pins):
        raise Refusal(
            f"{facts.where}: {part.ref} has pins {', '.join(sorted(part.pins))}, and the facts name "
            f"{', '.join(named)}"
        )
    return pins[0], pins[1]


def _two_pins(facts: Facts, part: Part) -> tuple[str, str]:
    if len(part.pins) != 2:
        raise Refusal(f"{facts.where}: {part.ref} is a {facts.kind} and has {len(part.pins)} pins, not 2")
    first, second = part.pins
    return first, second


def _held_pins(facts: Facts, part: Part, pins: list[str]) -> list[str]:
    for pin in pins:
        if pin not in part.pins:
            raise Refusal(f"{facts.where}: pin {pin} is no pin of {part.ref} ({part.symbol})")
    return pins


def _covered(facts: Facts, part: Part, named: list[str]) -> None:
    """Facts that name each pin of the part's symbol, or list it `nc` with its page: facts that left out
    1 diode of a clamp array held it while that pin stood over its working voltage (M397)."""
    _held_pins(facts, part, named)
    nc = facts.data.get("nc", {}).get("numbers", [])
    _held_pins(facts, part, nc)
    missing = sorted(set(part.pins) - set(named) - set(nc), key=_natural)
    if missing:
        raise Refusal(
            f"{facts.where}: {part.ref} ({part.symbol}) has pin {missing[0]}, and the facts name no such "
            'pin: name it, or list it as `nc` {"numbers", "page"} where the datasheet leaves it unconnected'
        )


def _held_pairs(facts: Facts, part: Part) -> list[tuple[str, str]]:
    pairs = [tuple(p) for p in facts.data["contacts"]["pairs"]]
    _held_pins(facts, part, [*facts.data["coil"]["pins"], *(n for p in pairs for n in p)])
    return pairs


def _curve(here: str, raw: object) -> dict:
    """A maker's curve of a rating against the ambient: {"points": [[celsius, share]], "figure", "page"}."""
    curve = _keys(here, raw, ("points", "figure", "page"))
    _text(f"{here}: figure", curve["figure"])
    _page(here, curve["page"])
    points = curve["points"]
    if (
        not isinstance(points, list)
        or len(points) < 2
        or not all(isinstance(p, list) and len(p) == 2 for p in points)
    ):
        raise Refusal(f"{here}: points: 2 or more pairs [celsius, share of the rating] are asked")
    xs = [_number(f"{here}: points: celsius", p[0]) for p in points]
    for point in points:
        _number(f"{here}: points: share", point[1], 0, 1)
    if sorted(set(xs)) != xs:
        raise Refusal(f"{here}: points: the celsius rise from pair to pair")
    return curve


def coil_most(coil: dict, ambient: float | None) -> tuple[float | None, str]:
    """A relay coil's greatest voltage at the ambient, and how it was read: its `volts_max` up to the
    temperature the maker rates it at (`celsius`), past that its `derating` curve (Omron's G5V-1 sheet
    rates 200 % at 23 C and draws its 'Ambient Temperature vs. Maximum Coil Voltage' falling past it).
    None, with why, past the rated temperature with no curve, past the curve's end, or with no ambient."""
    most, rated, page = coil["volts_max"], coil["celsius"], _p(coil["page"])
    if ambient is None:
        return (
            None,
            f"its greatest coil voltage is rated at {rated:g} C ({page}), and ratings.json states no ambient",
        )
    if ambient <= rated:
        return most, f"rated at {rated:g} C, {page}"
    curve = coil.get("derating")
    if curve is None:
        return None, (
            f"its greatest coil voltage, {most:g} V, is rated at {rated:g} C ({page}), and the board's "
            "ambient "
            f"is {ambient:g} C: write the maker's curve of the greatest coil voltage against the ambient as "
            'coil.derating {"points": [[celsius, share of volts_max]], "figure", "page"} (`workcenter curve`)'
        )
    share, why = rated_at(curve["points"], ambient)
    where = f"{curve['figure']}, {_p(curve['page'])}"
    if share is None:
        return None, f"{why} ({where})"
    return most * share, f"{share:.3g} of {most:g} V at {ambient:g} C by its curve ({where})"


def contact_rating(contact: dict, part: Part, number: str, carrying: int = 1) -> tuple[float, str, str]:
    """A connector's rated current at 1 contact: (amps, how it is rated, why it is not known, or ""). A
    group of `contact` rates its pins on their own, or `together`: a maker's rating of pins in parallel
    (GCT's "5.00A collectively for VBUS pins"). A pin's stated current is the most it may carry, the whole
    the group passes at the worst, so a group rated together holds each pin's to the group's rating, where
    the group's pins the part has stand on 1 net; on several, no pin's share is known. `loaded` is the
    maker's rating of each contact with several of them carrying at once (Molex's by circuit size), which
    holds while the part's `carrying` contacts, those ratings.json states a current through, are 2 or more."""
    group = next((g for g in contact.get("groups", []) if number in g["numbers"]), None)
    if group is None:
        loaded = contact.get("loaded")
        if loaded is None or carrying < 2:
            return contact["amps"], "", ""
        if carrying > loaded["contacts"]:
            why = f"its maker rates it with {loaded['contacts']} contacts carrying at once, and {carrying} do"
            return loaded["amps"], "", why
        said = f" with up to {loaded['contacts']} contacts carrying at once ({loaded['row']})"
        return loaded["amps"], said, ""
    if not group["together"]:
        return group["amps"], "", ""
    nets = {part.pins[n] for n in group["numbers"] if n in part.pins}
    if len(nets) > 1:
        return (
            group["amps"],
            "",
            (
                f"its maker rates pins {', '.join(group['numbers'])} together, and they stand on "
                f"{len(nets)} nets: no pin's share of the rating is known"
            ),
        )
    return group["amps"], f" together with pins {', '.join(group['numbers'])}, in parallel on 1 net", ""


def derated(facts: Facts, ambient: float | None) -> tuple[float | None, str]:
    """The share of a rated load the maker's `derating` curve allows at the ambient: (1, "") with no
    curve; None past the curve's last point or with no ambient stated, with why."""
    curve = facts.data.get("derating")
    if curve is None:
        return 1.0, ""
    where = f"{curve['figure']}, {_p(curve['page'])}"
    if ambient is None:
        return None, f"its derating curve ({where}) is read at the ambient, and ratings.json states none"
    share, why = rated_at(curve["points"], ambient)
    if share is None:
        return None, f"{why} ({where})"
    return share, f"{share:.3g} of it at {ambient:g} C by its derating curve ({where})"


def value_of(facts: Facts, part: Part) -> float | None:
    """A passive part's value in ohms, farads or henries: the facts' own, or the schematic's Value. None
    when that is no number."""
    key = {"resistor": "ohms", "inductor": "henries"}.get(facts.kind, "farads")
    return facts.data[key] if key in facts.data else part_value(part.value)


def pin_number(facts: Facts, part: Part, name: str) -> str:
    """The first pin of the part that the facts give this name."""
    for pin in facts.data["pins"]:
        if pin["name"] == name:
            return next(n for n in pin["numbers"] if n in part.pins)
    raise Refusal(f"{facts.where}: `{name}` is no pin name of this part")


def model_of(facts: Facts, part: Part) -> Model:
    """How a part acts on the voltages of its nets, from its facts. Refuses facts that do not fit the
    part's symbol: a pin number it lacks, a pin of an IC the facts do not name."""
    data, kind = facts.data, facts.kind
    if kind == "resistor":
        a, b = resistor_pins(facts, part)
        ohms = value_of(facts, part)
        # a shunt's sense pad is its force pad's node; a trimmer's wiper may meet either end
        links = list(zip((a, b), data["terminals"]["sense"], strict=True)) if "terminals" in data else []
        passes = [(data["wiper"]["pin"], end, False) for end in (a, b)] if "wiper" in data else []
        if ohms is None or data.get("untold"):  # it may conduct, and nothing says how much
            return Model(links=links, passes=[(a, b, False), *passes])
        span = (ohms * (1 - data["tolerance"]), ohms * (1 + data["tolerance"]))
        return Model(ohms=span, links=links, passes=passes, ohms_pins=(a, b))
    if kind == "relay":
        # its contacts conduct or not; its coil is a load that puts nothing on its nets
        pairs = _held_pairs(facts, part)
        _covered(facts, part, [*data["coil"]["pins"], *(n for p in pairs for n in p)])
        return Model(passes=[(c, n, False) for c, n in pairs])
    if kind.partition(".")[0] in ("ferrite", "fuse", "link", "inductor"):
        # An inductor is a wire to a steady voltage. One behind a switched pin is another matter: it
        # carries the average of the swing, and judge() takes its link away.
        return Model(links=[_two_pins(facts, part)])
    if kind == "thermistor":  # it conducts, by a resistance its temperature sets
        first, second = _two_pins(facts, part)
        return Model(passes=[(first, second, False)])
    if kind == "switch" and "pairs" in data:
        _covered(facts, part, [n for pair in data["pairs"] for n in pair])
        return Model(passes=[(a, b, False) for a, b in data["pairs"]])
    if kind == "switch":
        return Model(passes=[(*_two_pins(facts, part), False)])
    if kind in PASSIVE:  # a capacitor, a test point, a mounting hole
        if (
            kind.startswith("capacitor") or kind == "varistor"
        ):  # a varistor in its rating passes no steady current
            _two_pins(facts, part)  # its voltage is taken between 2 nets: a part of 3 pins has no such 2
        return Model()
    if kind == "connector":
        if "pins" in data:  # facts with no `pins` say nothing of any pin; facts with some say it of each
            _covered(facts, part, [n for pin in data["pins"] for n in pin["numbers"]])
        quiet = [n for pin in data.get("pins", []) if pin["outside"] != "source" for n in pin["numbers"]]
        return Model(quiet=frozenset(_held_pins(facts, part, quiet)))
    if kind.startswith(("diode", "transistor")):
        # An end with several pins is 1 node inside the part: its pins are linked, and the first one
        # stands for the end.
        one_way = kind.startswith("diode")
        bjt = kind == "transistor.bjt"
        first, second = (
            ("anode", "cathode") if one_way else ("collector", "emitter") if bjt else ("drain", "source")
        )
        units = data["diodes" if one_way else "transistors"]
        groups = [_ends(unit[end]) for unit in units for end in unit]
        _covered(facts, part, [p for group in groups for p in group])
        return Model(
            links=[(group[0], other) for group in groups for other in group[1:]],
            passes=[(_ends(unit[first])[0], _ends(unit[second])[0], one_way) for unit in units],
            quiet=frozenset(p for unit in units for p in _ends(unit.get("base" if bjt else "gate", []))),
        )
    _covered(facts, part, [n for pin in data["pins"] for n in pin["numbers"]])
    drives: dict[str, Drive] = {}
    quiet: set[str] = set()
    pulls = [
        (number, pin_number(facts, part, pin["pull"]["to"]), tuple(pin["pull"]["ohms"]))
        for pin in data["pins"]
        if "pull" in pin
        for number in pin["numbers"]
    ]
    for pin in data["pins"]:
        role = pin["role"]
        if role == "regulated" and "volts" in pin:
            drive = Drive(*pin["volts"])
        elif role in SWING:
            ends = [pin_number(facts, part, name) for name in pin["swing"]]
            drive = Drive((ends[0], 0.0), (ends[-1], 0.0))
        else:
            quiet.update(pin["numbers"])
            continue
        drives.update(dict.fromkeys(pin["numbers"], drive))
    return Model(drives=drives, quiet=frozenset(quiet), pulls=pulls)


def base_net(facts: Facts, part: Part) -> tuple[str, str]:
    """An IC's first ground pin's name and its net, or 2 empty texts."""
    pin = next((p for p in facts.data["pins"] if p["role"] == "ground"), None)
    return (pin["name"], part.pins[pin["numbers"][0]]) if pin else ("", "")


def divider_output(
    net: Netlist, models: dict[str, Model], ref: str, number: str, volts: Span, zero: set[str]
) -> tuple[str, Span, str] | str:
    """The net a feedback pin regulates, its span, and the resistors that set it: the pin's own voltage
    times (1 + top / bottom), where the top resistor stands between the output and the pin and the
    bottom one between the pin and a net at 0 V (DIVIDER_NOTE), each at the end of its tolerance that
    moves the output furthest. With no resistor on the pin's net the output is fed back whole: the
    pin's net is the output, and what else stands on it is its load. A reason in place of the 3 when
    a divider's tap holds anything else that can move it, or is not 1 resistor up and 1 down."""
    tap = net.parts[ref].pins[number]
    top: list[tuple[str, str, Span]] = []
    bottom: list[tuple[str, str, Span]] = []
    others: list[str] = []
    for node in net.nets[tap]:
        if node.ref == ref:
            continue
        model = models.get(node.ref)
        if model is not None and model.ohms is not None and model.ohms[0] > 0:
            far = next((n for p, n in net.parts[node.ref].pins.items() if p != node.pin), tap)
            if far != tap:
                (bottom if far in zero else top).append((node.ref, far, model.ohms))
            continue
        if model is None:
            still = node.kind in QUIET_KINDS
        else:
            named = {p for pair in model.links for p in pair} | {
                p for a, b, _ in model.passes for p in (a, b)
            }
            still = (
                model.ohms is None
                and node.pin not in named
                and node.pin not in model.drives
                and (model.quiet is None or node.pin in model.quiet)
            )
        if not still:
            others.append(f"{node.ref} pin {node.pin}")
    if all(node.ref == ref for node in net.nets[tap]):
        return "no other part stands on its net, and nothing sets the output"
    if not bottom and not top:
        return tap, volts, "fed back whole"
    if others:
        return f"{others[0]} stands on {tap} too, and is no resistor of a divider"
    if len(top) != 1 or len(bottom) != 1:
        return (
            f"its divider is {len(top)} resistor{'s' * (len(top) != 1)} to another net and "
            f"{len(bottom)} to a net at 0 V, not 1 and 1"
        )
    (over, out, above), (under, _, below) = top[0], bottom[0]
    # a reference under 0 V is furthest from 0 at the greatest ratio: the 4 corners, not 2 of them
    corners = [v * (1 + ratio) for v in volts for ratio in (above[0] / below[1], above[1] / below[0])]
    return out, (min(corners), max(corners)), f"{over} over {under} [{DIVIDER_NOTE}]"


def _efficiency(ref: str, term: dict, notes: list[str]) -> float:
    """A switching regulator's efficiency: its facts' own, or the one BUCK_NOTE's document names when
    a datasheet gives none, which the report then says."""
    if "efficiency" in term:
        return term["efficiency"]
    note = f"{ref}: its facts state no efficiency, and {BUCK_EFFICIENCY:g} is taken [TI SLVA477C, section 2]"
    if note not in notes:
        notes.append(note)
    return BUCK_EFFICIENCY


# ---------------------------------------------------------------- the judgement

STATUSES = ("fail", "accepted", "not judged", "hold")
EPS = 1e-9  # a stress that equals its limit holds, whatever the last bit of a division says
PREFIXES = (
    (1e9, "G"),
    (1e6, "M"),
    (1e3, "k"),
    (1.0, ""),
    (1e-3, "m"),
    (1e-6, "u"),
    (1e-9, "n"),
    (1e-12, "p"),
)
# The roles of an IC's pin through which no steady current flows.
NO_CURRENT = frozenset({"input", "analog", "nc"})


@dataclass
class Finding:
    status: str  # one of STATUSES
    part: str
    rule: str  # the pack's rule, or the stress when the limit is the part's own rating
    text: str
    source: str = ""

    @property
    def line(self) -> str:
        return f"{self.status} {self.text}" + (f" [{self.source}]" if self.source else "")


@dataclass
class Report:
    pack: str
    findings: list[Finding]
    unread: int  # the facts and the pack that were used and that no second reader has read
    notes: list[str]  # what the report says once
    # each net its sources hold, at the span they hold it (`net_spans`: a regulator's output by its
    # facts, a net ratings.json states): the SIM gate's least heat reads a regulator's input ratings.json
    # does not state from it, so a rail between 2 regulators is never stated as a second source
    held: dict[str, Span] = field(default_factory=dict)
    said: str = ""  # the line that names the pack and its document (`pack_line`)


def si(value: float, unit: str) -> str:
    """A quantity as an engineer writes it, to 3 digits: 4.7e-6 farads is `4.7 uF`. It is rounded
    before its prefix is chosen: 0.9997 A is `1 A`, where 999.7 of the prefix below is `1e+03 mA`."""
    value = float(f"{value:.3g}")
    for scale, prefix in PREFIXES:
        if abs(value) >= scale * (1 - EPS):
            return f"{value / scale:.3g} {prefix}{unit}"
    return f"0 {unit}"


def kept_at(kept: list[list[float]], volts: float) -> float | None:
    """The fraction of its value a capacitor keeps at a voltage, between the maker's points. None above
    the last point: the data ends there."""
    if volts <= kept[0][0]:
        return kept[0][1]
    for (v0, f0), (v1, f1) in itertools.pairwise(kept):
        if volts <= v1:
            return f0 + (f1 - f0) * (volts - v0) / (v1 - v0)
    return None


def _outputs(net, of, models, project, out, notes) -> tuple[dict, dict]:  # noqa: PLR0913
    """What each regulator regulates. rails: part -> (the pin that states the output, the output's net).
    fed: net -> (the regulator, the span) for each output a divider sets, as net_spans takes it; the
    sum goes into the notes. An inductor behind a switched pin loses its link here: it carries the
    average of the swing, and that is the output its regulator's facts state."""
    ics = {ref: found for ref, found in of.items() if found.kind == "ic"}
    switched = {
        net.parts[ref].pins[number]
        for ref, found in ics.items()
        for pin in found.data["pins"]
        if pin["role"] == "switched"
        for number in pin["numbers"]
    }
    for ref, found in of.items():
        if found.kind == "inductor" and switched & set(net.parts[ref].pins.values()):
            models[ref] = Model()
    zero = {name for name, span in project.nets.items() if span == (0.0, 0.0)}
    grew = True
    while grew:  # a net that a link, a fuse or a ferrite joins to a net at 0 V is at 0 V
        grew = False
        for ref, model in models.items():
            for pair in model.links:
                ends = {net.parts[ref].pins[p] for p in pair[:2]}
                if ends & zero and not ends <= zero:
                    zero |= ends
                    grew = True
    rails: dict[str, list[tuple[dict, str]]] = {}
    fed: dict[str, list[tuple[str, Span]]] = {}
    for ref, found in ics.items():
        part = net.parts[ref]
        for pin in found.data["pins"]:
            number = pin["numbers"][0]
            if pin["role"] == "regulated" and "volts" in pin:
                rails.setdefault(ref, []).append((pin, part.pins[number]))
            if pin["role"] != "feedback":
                continue
            got = divider_output(net, models, ref, number, (pin["volts"][0], pin["volts"][1]), zero)
            # A high-side buck's SOURCE pin is its reference and its switch node: a divider that ends on
            # that floating net sets its output above the pin, as the reference is given.
            base, floating = base_net(found, part)
            if isinstance(got, str) and floating and floating not in zero:
                above = divider_output(net, models, ref, number, tuple(pin["volts"]), {floating})
                if not isinstance(above, str) and above[0] != part.pins[number]:
                    name, span, how = above
                    models[ref].floats[pin["name"]] = (
                        f"above pin {base} on {floating}, where its divider holds it"
                    )
                    rails.setdefault(ref, []).append((pin, name))
                    notes.append(
                        f"{ref} holds {name} at {span[0]:.3g} to {span[1]:.3g} V above its pin {base} on "
                        f"{floating}: its pin {pin['name']} at {pin['volts'][0]:g} to {pin['volts'][1]:g} V, "
                        f"{how}. The rail behind its inductor is not worked out from it: `nets` states it"
                    )
                    for node in net.nets[floating]:
                        coil = of.get(node.ref)
                        if coil is not None and coil.kind == "inductor" and node.ref not in project.amps:
                            out.append(
                                Finding(
                                    "not judged",
                                    node.ref,
                                    "inductor.current",
                                    f"{node.ref} carries the load of {ref}, whose divider floats on "
                                    f"{floating}: "
                                    f"state its peak current as ratings.json parts.{node.ref}.amps",
                                )
                            )
                    continue
            if isinstance(got, str):
                label = f"{ref} pin {number} ({pin['name']}) on {part.pins[number]}"
                out.append(Finding("not judged", ref, "regulator.feedback", f"{label}: {got}"))
                continue
            name, span, how = got
            rails.setdefault(ref, []).append((pin, name))
            fed.setdefault(name, []).append((ref, span))
            notes.append(
                f"{ref} holds {name} at {span[0]:.3g} to {span[1]:.3g} V: its pin {pin['name']} at "
                f"{pin['volts'][0]:g} to {pin['volts'][1]:g} V, {how}"
            )
    return rails, fed


def judge(net: Netlist, mpns: dict[str, str], facts: list[Facts], project: Project, pack: Pack) -> Report:
    """Every stress of every part against its limit. A part with no facts, a net with no span and a
    number nothing gives are findings of their own: not judged, with the reason."""
    out: list[Finding] = []
    notes: list[str] = []
    whole_term: dict[str, dict] = {}  # a part of several elements -> its maker's greatest temperature
    for ref, part in net.parts.items():  # a part of several elements: the air round it, then each element
        found = facts_of(facts, part, mpns.get(ref, ""))
        if found is None or found.kind != "assembly":
            continue
        term = whole_term[ref] = found.data["operating"]
        text = f"{ref} {part.value}: "
        said = (
            f"its operating temperature is up to {term['max']:g} C ({term['row']}); its elements' own lines "
            "hold their heat"
        )
        source = f"{found.source}, {_p(term['page'])}"
        if project.ambient is None:
            text += f"ratings.json states no ambient, and {said}"
            out.append(Finding("not judged", ref, "assembly.operating", text, source))
            continue
        text += f"the board's greatest ambient is {project.ambient:g} C, {said}"
        status = "hold" if project.ambient <= term["max"] + EPS else "fail"
        out.append(Finding(status, ref, "assembly.operating", text, source))
    whole = net
    net, mpns, facts = expanded(net, mpns, facts)
    if net is not whole:  # a current stated on a pin of the part, on the element the pin is of
        by = {}
        for name, part in net.parts.items():
            if "/" in name:
                switch = facts_of(facts, part, mpns[name]).kind == "switch"
                by |= {f"{name.partition('/')[0]}.{p}": name if switch else f"{name}.{p}" for p in part.pins}
        project = replace(project, amps={by.get(key, key): amps for key, amps in project.amps.items()})
    of: dict[str, Facts] = {}
    models: dict[str, Model] = {}
    for ref, part in net.parts.items():
        found = facts_of(facts, part, mpns.get(ref, ""))
        if found is None:
            name = mpns.get(ref) or f"a part with no part number ({part.symbol})"
            out.append(Finding("not judged", ref, "facts", f"{ref} {part.value}: no facts for {name}"))
            continue
        of[ref] = found
        models[ref] = model_of(found, part)
    for found in {id(f): f for f in of.values()}.values():  # what an entry says its facts leave out
        if "note" in found.data:
            refs = ", ".join(ref for ref, f in of.items() if f is found)
            notes.append(f"{refs} ({found.name}): {found.data['note']}")
    if net.absent:
        notes.append(f"not fitted (DNP), and left out of every line: {', '.join(net.absent)}")
    # A datasheet may number a package another way than the footprint the symbol follows. Where the
    # facts give a name to 1 pin number and the symbol gives the same name to another, 1 of the 2 is
    # wrong, and every line of the part would be judged on the wrong net.
    symbol_names = {(n.ref, n.pin): n.name for nodes in net.nets.values() for n in nodes}
    for ref, found in of.items():
        if found.kind != "ic":
            continue
        theirs = {pin: _plain(name) for (r, pin), name in symbol_names.items() if r == ref}
        for pin in found.data["pins"]:
            same = _plain(pin["name"])
            if not same or any(theirs.get(number) == same for number in pin["numbers"]):
                continue
            other = next((n for n, name in sorted(theirs.items()) if name == same), None)
            if other is not None:
                text = (
                    f"{ref}: its facts name pin {pin['numbers'][0]} {pin['name']}, and the symbol names "
                    f"pin {other} {symbol_names[(ref, other)]}: the 2 number the pins differently"
                )
                out.append(Finding("fail", ref, "facts", text, found.source))
    rails, fed = _outputs(net, of, models, project, out, notes)
    for key in project.amps:  # a connector's pin the project states a current for is a load: no source
        ref, _, pin = key.partition(".")
        connector = ref in of and of[ref].kind == "connector"
        sources = [
            n
            for p in (of[ref].data.get("pins", []) if connector else [])
            if p["outside"] == "source"
            for n in p["numbers"]
        ]
        # a pin its facts call a source keeps its source: the current stated is what its contact carries
        if pin and ref in of and of[ref].kind == "connector" and pin not in sources:
            models[ref].quiet = (models[ref].quiet or frozenset()) | {pin}
    spans = net_spans(net, models, project.nets, fed=fed, follows=project.follows)
    alone: dict[tuple, Spans] = {}
    loads: dict[tuple[str, str], tuple[float, list[str]]] = {}  # (regulator, net) -> its load, or why not
    taken: dict[frozenset[str], float] = {}  # 2 nets -> the farads the needs judged so far took there
    # (a net, the net behind 1 resistor, how far the first can stand under the second, and how far over)
    behind: list[tuple[str, str, float, float]] = []
    # 2 nets -> the most that can stand between them, and the resistor whose stated current says so
    ties: dict[frozenset[str], tuple[float, str]] = {}

    def follow(sp: Spans) -> Spans:
        """While its sources are on, a net that 1 resistor alone feeds stands at the net behind the
        resistor, less the drop of what its pins take: a supply pin behind its filter resistor is held
        at what holds the rail. A resistor whose current the project states holds its 2 nets within its
        drop of each other, whichever way the current runs: Ohm's law, with the owner's number. The net
        stands no higher than its span allows, which is the highest source that reaches it. A net
        behind 2 resistors in a row follows the first one's net, whichever part comes first; and what
        holds a net holds every net of its node."""
        moved = True
        while moved:
            moved = False
            for lone, rail, drop, rise in behind:
                if rail in sp.held and lone not in sp.held:
                    top = sp.held[rail][1] + rise
                    if lone in sp.stress:
                        top = min(top, sp.stress[lone][1])
                    for name, node in sp.node.items():
                        if node == sp.node[lone]:
                            sp.held[name] = (sp.held[rail][0] - drop, top)
                    moved = True
        return sp

    def seen_by(ref: str, number: str, forced: tuple = ()) -> Spans:
        """The spans 1 pin is rated against: every source but the pin's own drive, and a rail put
        where the limit is tightest."""
        if not forced and number not in models[ref].drives:
            return spans
        if (ref, number, forced) not in alone:
            alone[(ref, number, forced)] = follow(
                net_spans(
                    net,
                    models,
                    project.nets,
                    without=(ref, number),
                    forced=dict(forced),
                    fed=fed,
                    follows=project.follows,
                )
            )
        return alone[(ref, number, forced)]

    def tie(a: str, b: str, but: str = "") -> tuple[float, str] | None:
        """The most that can stand between 2 nets a resistor with a stated current holds together, and
        that resistor; None for 2 other nets, and for the resistor `but` itself."""
        found = ties.get(frozenset((spans.node[a], spans.node[b])))
        return None if found is None or found[1] == but else found

    def wired(a: str, b: str, but: str = "") -> str:
        """What a line says of 2 nets that are 1 node, where no voltage stands between them, and of 2
        that a resistor with a stated current holds together."""
        if spans.node[a] != spans.node[b]:
            held = tie(a, b, but)
            return f", which {held[1]} holds within {si(held[0], 'V')}" if held else ""
        return ", both pins on 1 net" if a == b else ", 2 nets that a wire joins"

    def gap(sp: Spans, a: str, b: str) -> float | str:
        """The greatest voltage between 2 nets, or why it has none. 2 nets of 1 node never part: taken
        at their extremes, a resistor beside a ferrite would stand the rail's whole voltage. 2 nets a
        resistor with a stated current holds together part by its drop at the most."""
        if sp.node[a] == sp.node[b]:
            return 0.0
        held = tie(a, b)
        for name in (a, b):
            if name not in sp.stress:
                return held[0] if held else f"{name} has no span: {sp.why.get(name, 'nothing drives it')}"
        apart = max(sp.stress[a][1] - sp.stress[b][0], sp.stress[b][1] - sp.stress[a][0])
        return min(apart, held[0]) if held else apart

    def unrated(ref: str, stress: str) -> None:
        """A current the project states for a part whose facts rate none: it is held to nothing, and
        is no hold."""
        text = f"{name_of(ref)}: the project states {si(project.amps[ref], 'A')} through it"
        out.append(Finding("not judged", ref, stress, f"{text}, and its facts hold no current rating"))

    def rule_of(stress: str, ref: str) -> Rule | None:
        """The pack's rule of a stress on a part: a resistor with a wiper is of the kind VARIABLE."""
        found = of[ref]
        return pack.rule(stress, VARIABLE if "wiper" in found.data else found.kind)

    def limit_of(stress: str, ref: str, rated: float) -> tuple[float | None, str, str]:
        """The share of its rating a part may reach, the rule's name, and the source for the line. The
        share is None when the rule grants none for this part, by its kind or its rating."""
        rule = rule_of(stress, ref)
        if rule is None:
            return 1.0, stress, f"{of[ref].source}: the part's own rating"
        if rule.maker:
            return 1.0, rule.id, f"{of[ref].source}: the part's own rating"
        row = rule.at(rated)
        if row is None:
            return None, rule.id, f"{pack.document['number']}, {rule.where}"
        share, note = factor(row, project.ambient)
        if note and note not in notes:
            notes.append(note)
        return share, rule.id, f"{pack.document['number']}, {rule.where}"

    def makers(stress: str, ref: str) -> str:
        """What a line adds where the pack holds the maker's own limit, by a rule that says so."""
        rule = rule_of(stress, ref)
        return f", {MAKER_LIMIT}" if rule is not None and rule.maker else ""

    def allowed(stress: str, ref: str, rated: float, unit: str, source: str) -> tuple[float, str, str, str]:
        """The most a stress held to a rating with no share of its own may reach under the pack: the limit,
        the rule's name, what the line adds and its source. With no rule, the rating itself and `source`."""
        rule = rule_of(stress, ref)
        if rule is None or rule.at(rated) is None:
            return rated, stress, "", source
        if rule.maker:
            return rated, rule.id, f": {MAKER_LIMIT}", source
        share, _, where = limit_of(stress, ref, rated)
        said = f": the limit is {share:.2f} of it, {si(rated * share, unit)}"
        return rated * share, rule.id, said, where

    def entries(key: tuple[str, str]) -> list[tuple[str, str]]:
        """The acceptances of 1 part under 1 rule: (words of the line an entry means, the owner's)."""
        said = project.accepted.get(key, [])
        return [("", said)] if isinstance(said, str) else said

    met: dict[tuple[str, str, str], list[Finding]] = {}  # an acceptance -> the failures it meets

    def judged(ref: str, rule: str, holds: bool, text: str, source: str) -> None:
        if holds:
            out.append(Finding("hold", ref, rule, text, source))
            return
        out.append(Finding("fail", ref, rule, text, source))
        for piece, _ in entries((ref, rule)):
            if piece in text:  # an entry with no `line` means the part's 1 failure under the rule
                met.setdefault((ref, rule, piece), []).append(out[-1])
                break

    def ratio(  # noqa: PLR0913
        ref: str,
        stress: str,
        label: str,
        value: float | str,
        rated: float,
        unit: str,
        maker: tuple[float, str] = (1.0, ""),
    ) -> None:
        """One stress against one rating: a voltage across a part, a power in it. `maker` is the share the
        maker's own curve allows and where it stands: the limit is the least of it and the pack's."""
        if isinstance(value, str):
            out.append(Finding("not judged", ref, stress, f"{label}: {value}"))
            return
        share, rule, source = limit_of(stress, ref, rated)
        if rated <= 0:  # a rating that falls with the temperature has reached 0 at this ambient
            text = f"{label}: {si(value, unit)} on {si(rated, unit)} rated: nothing of the rating is left"
            judged(ref, rule, value <= EPS, text, source)
            return
        if share is None:  # no derated share: the part's own rating, 1.00, holds all the same
            if rule_of(stress, ref).grants:
                why = f"the pack names no share for a rating of {si(rated, unit)}"
            else:
                why = "the pack's document grants no share for this kind of part"
            if value > rated + EPS:
                over = value / rated
                text = f"{label}: {si(value, unit)} on {si(rated, unit)} rated is {over:.2f}"
                own = f"{of[ref].source}: the part's own rating"
                judged(ref, rule, False, f"{text}, the limit is 1.00, the part's own rating: {why}", own)
                return
            text = f"{label}: {si(value, unit)} on {si(rated, unit)} rated: {why}"
            out.append(Finding("not judged", ref, rule, text, source))
            return
        said = makers(stress, ref)
        if maker[0] < share:
            share, said = maker[0], f", by its maker's own curve ({maker[1]})"
            source = f"{of[ref].source}: the part's own rating"
        holds = value <= rated * share + EPS
        of_it = f"{value / rated:.2f}"
        if not holds and of_it == f"{share:.2f}":  # 0.603 on a limit of 0.60: show which side it is on
            of_it = f"{value / rated:.3f}"
        text = f"{label}: {si(value, unit)} on {si(rated, unit)} rated is {of_it}"
        judged(ref, rule, holds, f"{text}, the limit is {share:.2f}{said}", source)

    def own(key: str, ref: str, stress: str, label: str, value: float, rated: float, unit: str, page: str):
        """1 stress of a relay's or a connector's against its rating, through the pack as `ratio` takes it;
        a pack that names no line of it holds it at 1.00 of the part's own rating, and the line says so. A
        contact's current is a stress of its own to a pack that names one, and `relay.contact` to another."""
        if stress == "relay.contact_current" and rule_of(stress, ref) is None:
            stress = "relay.contact"
        share, rule, source = limit_of(stress, ref, rated)
        if share is None:
            out.append(Finding("not judged", key, rule, f"{label}: the pack grants no share of it", source))
            return
        said = f", the limit is {share:.2f}"
        if rule_of(stress, ref) is None:
            said += f" of the part's own rating: the pack ({pack.document['number']}) names no line of it"
            source = f"{of[ref].source}, {page}: the part's own rating"
        elif makers(stress, ref):
            said += makers(stress, ref)
            source = f"{of[ref].source}, {page}: the part's own rating"
        judged(key, rule, value <= rated * share + EPS, f"{label}{said}", source)

    def carries(name: str, but: str, resistors: bool = True) -> bool:
        """Whether a steady current can leave a net by another way than through the part `but`; with
        resistors False, by another way than through a resistor too."""
        if project.states(name):
            return True
        for node in net.nets[name]:
            if node.ref == but:
                continue
            if node.ref not in of:
                if node.kind not in QUIET_KINDS or node.kind == "power_in":
                    return True
                continue
            data, kind = of[node.ref].data, of[node.ref].kind
            if kind == "resistor" and not resistors:
                continue
            if kind == "ic":
                role = next(p["role"] for p in data["pins"] if node.pin in p["numbers"])
                if role not in NO_CURRENT:
                    return True
            elif kind == "connector":
                quiet = [n for p in data.get("pins", []) if p["outside"] == "nothing" for n in p["numbers"]]
                if node.pin not in quiet:
                    return True
            elif kind.startswith("transistor"):
                drive = "base" if kind == "transistor.bjt" else "gate"
                if node.pin not in [p for t in data["transistors"] for p in _ends(t[drive])]:
                    return True
            elif not kind.startswith("capacitor") and kind not in ("testpoint", "mechanical"):
                return True
        return False

    def shares(ref: str, a: str, b: str) -> bool:
        """Whether the solved drop of a resistor is the whole of what it stands: no free net of its
        network of resistors holds a part that takes a steady current, which the solve cannot know."""
        seen: set[str] = set()
        stack = [name for name in (a, b) if name not in spans.held]
        while stack:
            name = stack.pop()
            if name in seen:
                continue
            seen.add(name)
            if carries(name, ref, resistors=False):
                return False
            for node in net.nets[name]:
                if node.ref in of and of[node.ref].kind == "resistor":
                    stack += [n for n in net.parts[node.ref].pins.values() if n not in spans.held]
        return True

    def fed_through(ref: str, a: str, b: str) -> tuple[float, str] | None:
        """The current through a resistor that alone feeds 1 of its 2 nets, and that net: what the pins
        there take, when the facts state every one. None when another source reaches the net, when a
        pin there takes a current nothing states, or when nothing there takes any."""

        def gated(ref_: str, number: str) -> bool:
            """Whether a pin's net takes no steady current but at the pin's own part: only capacitors,
            transistors' gates and IC pins that take none stand on it (a protector's gate drive)."""
            for other_node in net.nets.get(net.parts[ref_].pins.get(number, ""), []):
                if other_node.ref == ref_:
                    continue
                found_ = of.get(other_node.ref)
                if found_ is None:
                    return False
                if found_.kind.startswith("capacitor"):
                    continue
                if found_.kind == "transistor.mosfet" and other_node.pin in [
                    p for t in found_.data["transistors"] for p in _ends(t["gate"])
                ]:
                    continue
                theirs = (
                    next((p for p in found_.data["pins"] if other_node.pin in p["numbers"]), None)
                    if found_.kind == "ic"
                    else None
                )
                if theirs is None or theirs["role"] not in NO_CURRENT:
                    return False
            return True

        def taken(name: str) -> float | None:
            """What the pins on 1 net take, or None when one of them could feed the net or takes a
            current nothing states: only capacitors, gates, inputs and supply pins may stand there."""
            if project.states(name):
                return None
            total, counted = 0.0, set()
            for node in net.nets[name]:
                other = of.get(node.ref)
                if node.ref == ref:
                    continue
                if other is None:
                    return None
                data, kind = other.data, other.kind
                if kind.startswith("capacitor") or kind in ("testpoint", "mechanical"):
                    continue
                if kind == "transistor.mosfet":
                    if node.pin in [p for t in data["transistors"] for p in _ends(t["gate"])]:
                        continue
                    return None
                if kind != "ic":
                    return None
                pin = next(p for p in data["pins"] if node.pin in p["numbers"])
                if pin["role"] in NO_CURRENT:
                    continue
                if pin["role"] != "supply" or "amps" not in pin or node.ref in rails:
                    return None  # an output, or a supply whose current is its regulator's load
                if (node.ref, pin["name"]) not in counted:
                    counted.add((node.ref, pin["name"]))
                    total += pin["amps"]
                if node.ref not in counted:
                    # the currents the part gives or takes at its other pins come in at its supply too:
                    # a pin's load, as ratings.json states it, else its facts' greatest current
                    counted.add(node.ref)
                    for out_pin in data["pins"]:
                        if out_pin["role"] not in FED_ROLES:
                            continue
                        stated = [
                            project.amps[k]
                            for n in out_pin["numbers"]
                            if (k := f"{node.ref}.{n}") in project.amps
                        ]
                        if stated or isinstance(out_pin.get("amps"), (int, float)):
                            total += sum(stated) if stated else out_pin["amps"]
                        elif not all(gated(node.ref, n) for n in out_pin["numbers"]):
                            return None  # a load nothing states
            return total

        lone = [(amps, name) for name in (a, b) if (amps := taken(name)) is not None]
        return lone[0] if len(lone) == 1 else None

    def name_of(ref: str) -> str:
        return f"{ref} {net.parts[ref].value}".strip()

    def curve_of(ref: str) -> tuple[tuple[float, str], str]:
        """What the maker's own `derating` curve allows a part at the ambient, as `ratio` takes it, and
        why it cannot be read there, or ""."""
        found = of[ref]
        if "derating" not in found.data:
            return (1.0, ""), ""
        share, why = derated(found, project.ambient)
        curve = found.data["derating"]
        said = f"{curve['figure']}, {_p(curve['page'])}"
        return (share or 0.0, said), why if share is None else ""

    def least_gap(sp: Spans, a: str, b: str) -> float:
        """The voltage 2 nets reach between them at the least, whatever their timing: each net reaches both
        ends of its span, and the other stands inside its own then. A net no source holds is not known to
        stay inside the span worked for it (an LED string on another board lifts its cathodes' net), so
        only the ends it reaches itself count. 0 where a net has no span."""
        if sp.node[a] == sp.node[b] or a not in sp.stress or b not in sp.stress:
            return 0.0
        past = [0.0]
        for out, inside in ((a, b), (b, a)):
            if inside in sp.held:
                past += [
                    sp.stress[out][1] - sp.stress[inside][1],
                    sp.stress[inside][0] - sp.stress[out][0],
                ]
        return max(past)

    def stated_volts(crest: float, said: str, label: str, across: float | str, least: float):
        """The voltage the project states of a part, never under `least`, what the board's own nets put
        across it, and its label: which of the 2 stands, and what its nets alone could part by."""
        if least > crest + EPS:
            label += f", which its 2 nets part by {si(least, 'V')}: "
            return least, label + f"the {said} the project states is under that"
        label += f", with the {said} the project states"
        if not isinstance(across, str) and across > crest + EPS:
            label += f" (its 2 nets alone could part by {si(across, 'V')})"
        return crest, label

    def continuous(ref: str, stress: str, label: str, across: float | str, least: float):
        """The voltage a varistor, a fuse or a switch stands, against its rating: the RMS one of a sinusoidal
        line the project states, else the crest on the DC one (or on the crest of the RMS one). What the
        project states of the part never stands under `least`, what the board's own nets put across it:
        (the crest, the label)."""
        data, rms = of[ref].data, project.rms.get(ref)
        crest = project.volts.get(ref, across) if rms is None else rms * math.sqrt(2)
        maker, why = curve_of(ref)
        if rms is not None or ref in project.volts:
            said = f"{si(rms, 'V')} RMS" if rms is not None else si(crest, "V")
            taken, label = stated_volts(crest, said, label, across, least)
            if taken != crest:
                rms, crest = None, taken
        if rms is not None and "volts_rms" in data:
            ratio(ref, stress, label, why or rms, data["volts_rms"], "V", maker)
        elif rms is not None:
            text = f"{label}: its facts give no greatest RMS voltage (`volts_rms`)"
            out.append(Finding("not judged", ref, stress, text))
        else:
            most = data.get("volts_dc", data.get("volts"))
            most = data["volts_rms"] * math.sqrt(2) if most is None else most
            ratio(ref, stress, label, why or crest, most, "V", maker)
        return crest, label

    def to_dead(sp: Spans, a: str, b: str) -> float | str:
        """The most that stands across an open part when 1 of its nets is at 0 V: the side its opening cuts
        from its source, or a rail that is not up yet."""
        ends = [sp.stress[n] for n in (a, b) if n in sp.stress]
        if not ends:
            return f"{a} has no span: {sp.why.get(a, 'nothing drives it')}"
        return max(abs(v) for end in ends for v in end)

    def stands_open(ref: str, part: Part) -> None:
        """The voltage a fuse stands once it has opened, and a switch while it is open, against its rating."""
        found = of[ref]
        stress = f"{found.kind.partition('.')[0]}.voltage"
        switch = stress == "switch.voltage"
        sp = spans
        if switch:  # its own contact is no path to the net behind it
            bare = {**models, ref: Model()}
            sp = net_spans(net, bare, project.nets, fed=fed, follows=project.follows)
        for pins in found.data.get("pairs") or [_two_pins(found, part)]:
            a, b = (part.pins[p] for p in pins)
            label = f"{name_of(ref)} open between {a} and {b}" + (wired(a, b) if switch else "")
            if "volts" not in found.data and "volts_rms" not in found.data:
                out.append(Finding("not judged", ref, stress, f"{label}: its facts hold no voltage rating"))
                continue
            across = 0.0 if a == b else to_dead(sp, a, b)
            least = 0.0 if isinstance(across, str) else across
            apart = gap(sp, a, b) if switch else across
            if switch and not isinstance(apart, str) and not isinstance(across, str):
                least = least_gap(sp, a, b)
                across = max(across, apart)
            continuous(ref, stress, label, across, least)

    through: dict[str, float] = {}  # resistor -> the current it is judged with, where one is known
    for ref, found in of.items():  # the nets that 1 resistor alone feeds: see follow()
        ohms = value_of(found, net.parts[ref]) if found.kind == "resistor" else None
        if ref in project.amps and found.kind == "resistor":
            through[ref] = project.amps[ref]
        ends = (
            [net.parts[ref].pins[p] for p in resistor_pins(found, net.parts[ref])]
            if found.kind == "resistor"
            else []
        )
        if found.kind == "resistor" and (ref in project.volts or (ohms and ref in project.amps)):
            a, b = ends
            drop = project.volts.get(ref)
            if drop is None:
                drop = project.amps[ref] * ohms * (1 + found.data["tolerance"])
            behind += [(a, b, drop, drop), (b, a, drop, drop)]
            pair = frozenset((spans.node[a], spans.node[b]))
            if len(pair) == 2 and (pair not in ties or drop < ties[pair][0]):
                ties[pair] = (drop, ref)
        if not ohms or ref in project.amps or ref in project.volts or "untold" in found.data:
            continue
        a, b = ends
        fed_by = fed_through(ref, a, b)
        if fed_by is not None:
            amps, lone = fed_by
            through[ref] = amps
            behind.append((lone, b if lone == a else a, amps * ohms * (1 + found.data["tolerance"]), 0.0))
    follow(spans)

    for ref, found in of.items():
        part, data, kind = net.parts[ref], found.data, found.kind
        if kind.startswith("capacitor") or kind == "resistor":
            a, b = (
                (part.pins[p] for p in resistor_pins(found, part))
                if kind == "resistor"
                else part.pins.values()
            )
            label = f"{name_of(ref)} between {a} and {b}{wired(a, b, ref)}"
            volts = gap(spans, a, b)
            if ref in spans.drops and not isinstance(volts, str) and shares(ref, a, b):
                volts = min(volts, spans.drops[ref])  # solved with its nets: a divider's share
            ohms = value_of(found, part) if kind == "resistor" else None
            said, amps = "", None
            if ref in project.volts:
                stated = project.volts[ref]
                volts, label = stated_volts(stated, si(stated, "V"), label, volts, least_gap(spans, a, b))
            elif ohms and ref in project.amps:
                # a stated current sets the voltage across a resistor: its 2 nets' spans say what a
                # load beside it could see, and a 20 mohm shunt never sees the cell's 4.2 V
                amps = project.amps[ref]
                said = f", with the {si(amps, 'A')} the project states"
            elif ohms and (lone := fed_through(ref, a, b)) is not None and lone[0] > 0:
                # the filter resistor of a supply pin: the pin is no short, it takes what its facts say
                amps = lone[0]
                said = f", with the {si(amps, 'A')} that {lone[1]} takes"
            if amps is not None:
                volts = amps * ohms * (1 + data["tolerance"])
            what = "capacitor.voltage" if kind != "resistor" else "resistor.voltage"
            if "volts" in data:
                most, why = curve_of(ref) if kind != "resistor" else ((1.0, ""), "")
                ratio(ref, what, label + said, why or volts, data["volts"], "V", most)
            else:
                out.append(Finding("not judged", ref, what, f"{label}: its facts hold no voltage rating"))
        if kind == "thermistor":
            a, b = (part.pins[p] for p in _two_pins(found, part))
            label = f"{name_of(ref)} between {a} and {b}{wired(a, b, ref)}"
            hot = data["ohms_hot"]
            volts = gap(spans, a, b)
            if ref in project.volts:
                stated = project.volts[ref]
                volts, label = stated_volts(stated, si(stated, "V"), label, volts, least_gap(spans, a, b))
            if "volts" in data:
                ratio(ref, "thermistor.voltage", label, volts, data["volts"], "V")
            hot_said = f"its least resistance {si(hot['ohms'], 'ohm')} at {hot['celsius']:g} C"
            if project.ambient is not None and project.ambient > hot["celsius"]:
                text = (
                    f"{label}: its facts give {hot_said} ({_p(hot['page'])}), under the board's greatest "
                    f"ambient {project.ambient:g} C: write the row of its resistance table at that ambient"
                )
                out.append(Finding("not judged", ref, "thermistor.current", text))
                continue
            if isinstance(volts, str):
                amps, how = volts, ""
            elif ref in project.amps:
                amps, how = project.amps[ref], f"with the {si(project.amps[ref], 'A')} the project states"
            else:
                amps = volts / hot["ohms"]
                how = f"{si(volts, 'V')} across it, over {hot_said}: {si(amps, 'A')}"
            if "amps" in data:
                ratio(ref, "thermistor.current", f"{label}, {how}", amps, data["amps"], "A")
            if "watts" in data:
                watts = amps if isinstance(amps, str) else amps**2 * hot["ohms"]
                ratio(ref, "thermistor.power", f"{label}, {how}", watts, data["watts"], "W")
            continue
        if kind == "varistor":
            a, b = (part.pins[p] for p in _two_pins(found, part))
            label = f"{name_of(ref)} between {a} and {b}{wired(a, b, ref)}"
            crest, label = continuous(
                ref, "varistor.voltage", label, gap(spans, a, b), least_gap(spans, a, b)
            )
            leak = data["amps_standby"]
            at = f"its leakage is given at {leak['volts']:g} V, {_p(leak['page'])}"
            if isinstance(crest, str):
                watts = crest
            elif crest > leak["volts"] + EPS:
                watts = f"{si(crest, 'V')} can stand across it, and {at}"
            elif "celsius" in leak and (project.ambient is None or project.ambient > leak["celsius"]):
                watts = f"{at}, at {leak['celsius']:g} C, and the board's ambient is over it or not stated"
            else:
                watts = crest * leak["amps"]
            how = f"{label}, its standby heat with {si(leak['amps'], 'A')} ({at}) at its greatest voltage"
            maker, why = curve_of(ref)
            ratio(ref, "varistor.power", how, why or watts, data["watts"], "W", maker)
            continue
        if kind == "resistor":
            if ohms is None:
                out.append(Finding("not judged", ref, "resistor.power", f"{label}: its Value is no number"))
            elif ohms > 0 and not isinstance(volts, str):
                if amps is not None:
                    watts = amps**2 * ohms * (1 + data["tolerance"])
                    how = said[2:]
                elif not (carries(a, ref) and carries(b, ref)):
                    watts, how = 0.0, "no steady current: one end meets no source"
                else:
                    watts = volts**2 / (ohms * (1 - data["tolerance"]))
                    how = f"with {si(volts, 'V')} across it"
                    if "untold" in data:
                        # worked at the printed ohms. The maker rates its voltage for every part it ships,
                        # whatever its resistance: inside that rating the power is inside the maker's too
                        how += f" and the {si(ohms, 'ohm')} its maker prints (its maker prints no tolerance)"
                        share = limit_of("resistor.voltage", ref, data["volts"])[0]
                        if volts > data["volts"] * share + EPS:
                            watts = "its maker prints no tolerance, and its voltage is past its limit"
                most, why = curve_of(ref)
                ratio(ref, "resistor.power", f"{label}, {how}", why or watts, data["watts"], "W", most)
            if "fusible" in data:
                term = data["fusible"]
                open_ = to_dead(spans, a, b)
                said = f"{name_of(ref)} once it has opened between {a} and {b}"
                ratio(ref, "resistor.open", said, open_, data["volts"], "V")
                notes.append(
                    f"{ref}: a fusible resistor ({term['figure']}, {_p(term['page'])}), held as a resistor "
                    "in its steady state and to its voltage rating once it has opened; the overload that "
                    "opens it is not judged"
                )
            if "wiper" in data:  # a trimmer's wiper: the current it carries against its own rating
                wiper = data["wiper"]
                there = part.pins[wiper["pin"]]
                key = f"{ref}.{wiper['pin']}"
                label = f"{name_of(ref)} wiper (pin {wiper['pin']}) on {there}"
                source = f"{found.source}, {_p(wiper['page'])}"
                if key in project.amps and "amps" in wiper:
                    amps = project.amps[key]
                    text = (
                        f"{label}: the project states {si(amps, 'A')}, its wiper is rated "
                        f"{si(wiper['amps'], 'A')}"
                    )
                    most, rule, said, source = allowed("resistor.wiper", ref, wiper["amps"], "A", source)
                    judged(key, rule, amps <= most + EPS, text + said, source)
                elif key in project.amps:
                    text = f"{label}: the project states its current, and its facts give the wiper no rating"
                    out.append(Finding("not judged", key, "resistor.wiper", text))
                elif not carries(there, ref):
                    text = f"{label}: no steady current: only pins that take none stand on {there}"
                    judged(key, "resistor.wiper", True, text, source)
                else:
                    text = (
                        f"{label}: {there} carries a current nothing states: state it as "
                        f"ratings.json parts.{re.sub(r'/[^.]*', '', key)}.amps"
                    )
                    out.append(Finding("not judged", key, "resistor.wiper", text))
        elif kind == "relay":
            ambient = project.ambient
            share, how = derated(found, ambient)
            coil = data["coil"]
            a, b = (part.pins[n] for n in coil["pins"])
            volts = gap(spans, a, b)
            label = f"{name_of(ref)} coil between {a} and {b}{wired(a, b)}"
            most, at = coil_most(coil, ambient)
            if isinstance(volts, str):
                out.append(Finding("not judged", ref, "relay.coil", f"{label}: {volts}"))
            elif most is None:
                out.append(Finding("not judged", ref, "relay.coil", f"{label}: {at}"))
            else:
                text = (
                    f"{label}: {si(volts, 'V')} can stand across it, its greatest is {si(most, 'V')} ({at})"
                )
                own(ref, ref, "relay.coil", text, volts, most, "V", _p(coil["page"]))
            contacts = data["contacts"]
            for common, other in contacts["pairs"]:
                a, b = part.pins[common], part.pins[other]
                key = f"{ref}.{common}"
                label = f"{name_of(ref)} contact {common}-{other} between {a} and {b}{wired(a, b)}"
                volts = gap(spans, a, b)
                if isinstance(volts, str):
                    out.append(Finding("not judged", key, "relay.contact", f"{label}: {volts}"))
                else:
                    text = (
                        f"{label}: {si(volts, 'V')} can stand across it open, it is rated "
                        f"{contacts['volts']:g} V"
                    )
                    own(key, ref, "relay.contact", text, volts, contacts["volts"], "V", _p(contacts["page"]))
                if key in project.amps:
                    amps = project.amps[key]
                    if share is None:
                        out.append(Finding("not judged", key, "relay.contact", f"{label}: {how}"))
                        continue
                    most = contacts["amps"] * share
                    said = f" ({how})" if how else ""
                    text = (
                        f"{label}: the project states {si(amps, 'A')} through it, it is rated "
                        f"{si(most, 'A')}{said}"
                    )
                    own(key, ref, "relay.contact_current", text, amps, most, "A", _p(contacts["page"]))
                elif carries(b, ref) and carries(a, ref):
                    text = (
                        f"{label}: it carries a current nothing states: state it as ratings.json "
                        f"parts.{key}.amps"
                    )
                    out.append(Finding("not judged", key, "relay.contact", text))
        elif kind == "connector" and "contact" in data:
            share, how = derated(found, project.ambient)
            carrying = sum(1 for n in part.pins if project.amps.get(f"{ref}.{n}", 0) > 0)
            for number in sorted(part.pins, key=_natural):
                key = f"{ref}.{number}"
                if key not in project.amps:
                    continue  # tools/thermal.py names a contact whose current is not stated
                amps = project.amps[key]
                label = f"{name_of(ref)} pin {number} on {part.pins[number]}"
                rated, per, lone = contact_rating(data["contact"], part, number, carrying)
                if lone:
                    out.append(Finding("not judged", key, "connector.current", f"{label}: {lone}"))
                    continue
                if share is None:
                    out.append(Finding("not judged", key, "connector.current", f"{label}: {how}"))
                    continue
                said = f" ({how})" if how else ""
                text = (
                    f"{label}: the project states {si(amps, 'A')} through its contact, rated "
                    f"{si(rated * share, 'A')}{per}{said}"
                )
                page = (data["contact"]["loaded"] if "at once" in per else data["contact"])["page"]
                own(key, ref, "connector.current", text, amps, rated * share, "A", _p(page))
        elif kind == "inductor" and ref in project.amps:
            amps, rated = project.amps[ref], data["amps_saturation"]
            text = f"{name_of(ref)}: the project states {si(amps, 'A')}, and it saturates at {si(rated, 'A')}"
            mine = f"{found.source}: the part's own rating"
            most, rule, said, source = allowed("inductor.current", ref, rated, "A", mine)
            judged(ref, rule, amps <= most + EPS, text + said, source)
            if "amps_rms" in data:  # its heating: the stated current against its rated (rms) current
                text = (
                    f"{name_of(ref)}: the project states {si(amps, 'A')}, its rated current is "
                    f"{si(data['amps_rms'], 'A')}"
                )
                most, rule, said, source = allowed("inductor.heating", ref, data["amps_rms"], "A", mine)
                judged(ref, rule, amps <= most + EPS, text + said, source)
        elif kind.partition(".")[0] in ("fuse", "ferrite", "switch", "link") and ref in project.amps:
            stress = f"{kind.partition('.')[0]}.current"  # a cartridge fuse's is a fuse's current
            if "amps" in data:
                amps = project.amps[ref]
                label = f"{name_of(ref)} current, with the {si(amps, 'A')} the project states"
                ratio(ref, stress, label, amps, data["amps"], "A")
            else:
                unrated(ref, stress)
        elif kind == "switch" and "element" in data:
            text = (
                f"{name_of(ref)}: it may carry a current nothing states: state it as ratings.json "
                f"parts.{ref.partition('/')[0]}.{next(iter(part.pins))}.amps"
            )
            out.append(Finding("not judged", ref, "switch.current", text))
        if kind.partition(".")[0] in ("fuse", "switch"):
            stands_open(ref, part)
        elif kind.startswith("diode"):
            if ref in project.amps and "amps_forward" in data:
                amps = project.amps[ref]
                label = f"{name_of(ref)} forward current, with the {si(amps, 'A')} the project states"
                most, why = curve_of(ref)
                ratio(ref, "diode.forward_current", label, why or amps, data["amps_forward"], "A", most)
            elif ref in project.amps:
                unrated(ref, "diode.forward_current")
            for diode in data["diodes"]:
                anode, cathode = (part.pins[_ends(diode[end])[0]] for end in ("anode", "cathode"))
                label = f"{name_of(ref)} from {anode} to {cathode}{wired(anode, cathode)}"
                both = all(n in spans.stress for n in (anode, cathode)) and not wired(anode, cathode)
                volts = (
                    spans.stress[cathode][1] - spans.stress[anode][0] if both else gap(spans, anode, cathode)
                )
                if all(n in spans.held for n in (anode, cathode)):
                    least, most = spans.held[anode][0], spans.held[cathode][1]
                    if least > most + EPS:  # held forward whatever its sources do: no limit on its current
                        text = (
                            f"{label}: its anode is held at {least:.3g} V or more and its cathode at "
                            f"{most:.3g} V or less: it stands forward between 2 sources"
                        )
                        judged(ref, "diode.forward", False, text, f"{found.source}: the part's own rating")
                        continue
                if kind == "diode.rectifier":
                    ratio(ref, "diode.reverse", label, volts, data["volts_reverse"], "V")
                elif kind == "diode.led":
                    if "volts_reverse" not in data:
                        continue  # an LED's datasheet that gives no reverse voltage: nothing to hold
                    if isinstance(volts, str):
                        out.append(Finding("not judged", ref, "diode.reverse", f"{label}: {volts}"))
                        continue
                    off = data["volts_reverse"]
                    text = (
                        f"{label}: {si(volts, 'V')} can stand across it in reverse, and it is rated {off:g} V"
                    )
                    mine = f"{found.source}: the part's own rating"
                    most, rule, said, source = allowed("diode.reverse", ref, off, "V", mine)
                    judged(ref, rule, volts <= most + EPS, text + said, source)
                elif isinstance(volts, str):
                    out.append(Finding("not judged", ref, "diode.standoff", f"{label}: {volts}"))
                else:
                    off = data["volts_standoff"]
                    text = f"{label}: {si(volts, 'V')} can stand across it, and it stands off {off:g} V"
                    mine = f"{found.source}: the part's own rating"
                    most, rule, said, source = allowed("diode.standoff", ref, off, "V", mine)
                    judged(ref, rule, volts <= most + EPS, text + said, source)
        elif kind == "transistor.mosfet":
            if ref in project.amps and "amps_drain" in data:
                rated, said = rated_at(data["amps_drain"], project.ambient)
                if rated is None:
                    out.append(
                        Finding(
                            "not judged", ref, "mosfet.drain_current", f"{name_of(ref)} drain current: {said}"
                        )
                    )
                else:
                    if not said and project.ambient is not None and not isinstance(data["amps_drain"], list):
                        said = (
                            "rated at 1 temperature, and its facts give no other: the ambient is not counted"
                        )
                    if said and f"{ref}: its drain current is {said}" not in notes:
                        notes.append(f"{ref}: its drain current is {said}")
                    amps = project.amps[ref]
                    label = f"{name_of(ref)} drain current, with the {si(amps, 'A')} the project states"
                    ratio(ref, "mosfet.drain_current", label, amps, rated, "A")
            elif ref in project.amps:
                unrated(ref, "mosfet.drain_current")
            for fet in data["transistors"]:
                gate, drain, source = (part.pins[_ends(fet[end])[0]] for end in ("gate", "drain", "source"))
                label = f"{name_of(ref)} drain {drain} to source {source}{wired(drain, source)}"
                ratio(
                    ref,
                    "mosfet.drain_source",
                    label,
                    gap(spans, drain, source),
                    data["volts_drain_source"],
                    "V",
                )
                label = f"{name_of(ref)} gate {gate} to source {source}{wired(gate, source)}"
                ratio(
                    ref, "mosfet.gate_source", label, gap(spans, gate, source), data["volts_gate_source"], "V"
                )
        elif kind == "transistor.bjt":
            if ref in project.amps and "amps_collector" in data:
                amps, rated = project.amps[ref], data["amps_collector"]
                text = (
                    f"{name_of(ref)} collector current: the project states {si(amps, 'A')}, rated "
                    f"{si(rated, 'A')}"
                )
                mine = f"{found.source}: the part's own rating"
                most, rule, said, source = allowed("bjt.collector_current", ref, rated, "A", mine)
                judged(ref, rule, amps - most <= EPS, text + said, source)
            elif ref in project.amps:
                unrated(ref, "bjt.collector_current")
            for unit in data["transistors"]:
                collector, emitter = (part.pins[_ends(unit[end])[0]] for end in ("collector", "emitter"))
                label = (
                    f"{name_of(ref)} collector {collector} to emitter {emitter}{wired(collector, emitter)}"
                )
                volts = gap(spans, collector, emitter)
                if isinstance(volts, str):
                    out.append(Finding("not judged", ref, "bjt.collector_emitter", f"{label}: {volts}"))
                    continue
                rated = data["volts_collector_emitter"]
                text = f"{label}: {si(volts, 'V')} can stand across it, and it is rated {rated:g} V (VCEO)"
                mine = f"{found.source}: the part's own rating"
                most, rule, said, source = allowed("bjt.collector_emitter", ref, rated, "V", mine)
                judged(ref, rule, volts <= most + EPS, text + said, source)
        elif kind == "ic":
            _judge_ic(
                net,
                ref,
                of,
                models,
                spans,
                seen_by,
                project,
                pack,
                notes,
                judged,
                out,
                rails,
                loads,
                taken,
                through,
                tie,
            )
    for ref, found in of.items():
        if found.kind == "ic" and found.data.get("switching", {}).get("topology") == "buck":
            _judge_buck(net, ref, of, spans, project, notes, judged, out, rails, loads, allowed, models)
    for key, amps in project.amps.items():  # a current behind a pin of an IC stands in no line
        ref, _, number = key.partition(".")
        if number and ref in of and of[ref].kind == "ic":
            notes.append(
                f"{key}: ratings.json states {si(amps, 'A')} behind the pin, "
                "and the command holds no pin's current to a limit"
            )

    unsaid = []  # the parts whose facts give no greatest temperature, where no rule of the pack asks it
    for ref, found in of.items():
        if found.kind not in WARM:
            continue
        rule, term = rule_of(WARMTH, ref), found.data.get("operating")
        name, below = (rule.id if rule else WARMTH), rule.below if rule else 0.0
        under = f"{below:g} C under its maker's greatest temperature"
        where = f"{pack.document['number']}, {rule.where}" if rule else ""
        of_whole = ""
        if term is None and below and "element" in found.data:
            # a maker rates the whole part, and prints no more for 1 element of it: that is its greatest
            term = whole_term[ref.partition("/")[0]]
            of_whole = "the whole part's, and its maker prints none of this element: "
        if term is None and below:
            text = (
                f"{name_of(ref)}: the pack holds it {under}, and its facts give none: write `operating` "
                '{"max", "row", "page"} from its datasheet'
            )
            out.append(Finding("not judged", ref, name, text, where))
        elif term is None:
            if "derating" not in found.data and found.kind != "resistor":
                unsaid.append(ref)
        else:
            text = f"{name_of(ref)}: it is rated up to {term['max']:g} C ({of_whole}{term['row']})"
            source = where if below else f"{found.source}, {_p(term['page'])}"
            text += f", the limit is {term['max'] - below:g} C" + (
                f", {under}" if below else makers(WARMTH, ref)
            )
            if project.ambient is None:
                text += ", and ratings.json states no ambient"
                out.append(Finding("not judged", ref, name, text, source))
                continue
            text += f", and the board's greatest ambient is {project.ambient:g} C"
            judged(ref, name, project.ambient <= term["max"] - below + EPS, text, source)
    if unsaid and project.ambient is not None:
        notes.append(
            f"{', '.join(unsaid)}: their facts give no greatest temperature (`operating`), so their ratings "
            f"are taken as printed and the board's greatest ambient, {project.ambient:g} C, is held to none"
        )
    bare = [r for r, f in of.items() if f.kind == "resistor" and "derating" not in f.data]
    for ref in bare if project.ambient is not None else []:
        rule = rule_of("resistor.power", ref)
        if rule is not None and rule.above is not None and project.ambient > rule.above[1]:
            notes.append(
                f"{ref}: its facts give no `derating`, its maker's curve of its power: past "
                f"{rule.above[1]:g} C the pack's own line alone holds it ({rule.where})"
            )

    out += [Finding("not judged", ref, "stated", text, source) for ref, text, source in project.unjudged]

    # An acceptance is the owner's word on 1 failure. One that meets 1 failure accepts it. One that
    # meets 2 accepts neither: the second is a failure the owner has not seen. One that meets none
    # fails the run, unless its part is not judged now.
    for ref, rule in project.accepted:
        if rule == "stated":  # a not-judged line the owner accepts by its key: no failure, no stress
            for piece, words in entries((ref, rule)):
                if (ref, piece) in project.fill:
                    out.append(
                        Finding(
                            "fail",
                            ref,
                            "accepted",
                            f"{ref}: ratings.json accepts the not-judged line `{piece}`, which the maker's "
                            f"documents bound: write {project.fill[(ref, piece)]} in the facts, and the line "
                            "is judged; take the entry out",
                        )
                    )
                    continue
                lines_of = [
                    f
                    for f in out
                    if f.status == "not judged"
                    and f.rule == "stated"
                    and f.part == ref
                    and piece
                    and f.text.startswith(f"{piece}: ")
                ]
                if len(lines_of) == 1:
                    lines_of[0].status = "accepted"
                    lines_of[0].text = f"{lines_of[0].text}; accepted: {words}"
                else:
                    text = (
                        f"{ref}: ratings.json accepts the not-judged line `{piece}`, and no such line stands"
                    )
                    out.append(
                        Finding("fail", ref, "accepted", f"{text}: take the entry out or name its key")
                    )
            continue
        for piece, words in entries((ref, rule)):
            hits = met.get((ref, rule, piece), [])
            text = f"{ref}: ratings.json accepts a failure of {rule}"
            part_ref = ref.partition(".")[0]
            if len(hits) == 1:
                hits[0].status, hits[0].text = "accepted", f"{hits[0].text}; accepted: {words}"
            elif hits:
                text = f"{ref}: ratings.json accepts 1 failure of {rule}, and {len(hits)} fail there"
                out.append(Finding("fail", ref, "accepted", f"{text}: name the 1 it means with `line`"))
            elif any(f.status == "not judged" and f.part.partition(".")[0] == part_ref for f in out):
                # the failure is not gone: it comes back with what is missing
                out.append(
                    Finding("not judged", ref, "accepted", f"{text}, and {part_ref} is not judged now")
                )
            else:
                out.append(
                    Finding("fail", ref, "accepted", f"{text}, and nothing fails there: take the entry out")
                )
    judged_parts = {f.part.partition(".")[0] for f in out}
    idle: dict[str, list[str]] = {}  # kind -> the parts with facts that no stress was computed for
    for ref, found in of.items():
        if ref not in judged_parts:
            idle.setdefault(found.kind, []).append(ref)
    if idle:
        named = ", ".join(f"{', '.join(refs)} ({kind})" for kind, refs in sorted(idle.items()))
        notes.append(f"no stress is judged of {named}")
    used = {id(f): f for f in of.values()}
    unread = sum(not f.read_twice for f in used.values()) + (pack.document["second_reader"] == "no")
    out.sort(key=lambda f: STATUSES.index(f.status))
    return Report(pack.name, out, unread, notes, dict(spans.held))


def _judge_ic(  # noqa: PLR0913
    net, ref, of, models, spans, seen_by, project, pack, notes, judged, out, rails, loads, taken, through, tie
) -> None:
    """The pins of 1 IC: each against its limits, its supply against its working range, the load on
    what it regulates, and the support parts its datasheet asks for. tie(net, net) is the most that can
    stand between 2 nets a resistor with a stated current holds together, and that resistor."""
    part, found = net.parts[ref], of[ref]
    data = found.data
    # A datasheet's limits are against the part's ground pin. Where that pin's net is not at the board's
    # 0 V (a part on a negative rail, a high-side part), a plain number is a limit that follows the pin.
    base = next((p for p in data["pins"] if p["role"] == "ground"), None)
    base_net = part.pins[base["numbers"][0]] if base else ""
    if base and spans.stress.get(base_net) == (0.0, 0.0):
        base = None

    told: set[str] = set()  # the `not judged` lines of this part's pins, each said 1 time

    def from_ground(value: object) -> object:
        if base is None or isinstance(value, dict):
            return value
        if isinstance(value, list):
            return [from_ground(one) for one in value]
        return {"pin": base["name"], "plus": value}

    def bound(pin: dict, number: str, which: int, key: str = "abs") -> tuple | None:
        """1 end of a pin's absolute limits, or of a signal pin's working range (key `operating`): which
        is 0 for the least and 1 for the greatest. Whether it holds, the voltage and the limit as the
        line names it; an empty tuple when nothing but the pin puts a voltage on its net. None when no
        limit of this end could be judged. Of 2 limits, each is judged on its own: one that cannot be
        gets its `not judged` line, and never hides one that is certainly passed."""
        name = part.pins[number]
        label = f"{ref} pin {number} ({pin['name']}) on {name}"
        # `abs` [null, greatest]: the maker prints no least. The pin is held at its part's ground there,
        # which is at or above any least limit a maker prints; under it, that end is not judged.
        unprinted = pin[key][which] is None
        lowest = next((p for p in data["pins"] if p["role"] == "ground"), None)
        ground = f"its ground pin {lowest['name']}" if lowest is not None else "the board's 0 V"
        raw = from_ground(0.0 if unprinted else pin[key][which])
        worst: tuple[float, str, str] | None = None
        missed = False

        def shown(volts: float, limit: float, over: float) -> str:
            """A voltage to 3 digits; past its limit, to as many as tell it from the limit: 4.001 V on
            a limit of 4 V does not print as `4 V can stand on it, its limit is 4 V`."""
            for digits in (3, 4, 5, 6):
                text = f"{volts:.{digits}g}"
                if over <= EPS or text != f"{limit:.{digits}g}":
                    break
            return text

        def miss(text: str) -> None:
            if text not in told:  # the pin's other end would say the same again
                told.add(text)
                out.append(Finding("not judged", ref, "pin.voltage", text))

        floats = models[ref].floats.get(pin["name"])
        for one in raw if isinstance(raw, list) else [raw]:
            forced, how = (), ""
            if floats and isinstance(one, dict) and base is not None and one["pin"] == base["name"]:
                # its divider holds it at its reference above this pin, whatever net the pin rides on
                volts, limit = pin["volts"][which], one["plus"]
                over = (volts - limit) if which else (limit - volts)
                if worst is None or over > worst[0]:
                    worst = (over, shown(volts, limit, over), f"{limit:.3g} V ({floats})")
                continue
            if isinstance(one, dict):
                rail = part.pins[pin_number(found, part, one["pin"])]
                if rail == name:
                    continue  # the pin is on the rail its limit follows
                if rail not in spans.held:
                    miss(f"{label}: its limit follows pin {one['pin']} on {rail}, which no source holds")
                    missed = True
                    continue
                held = tie(name, rail)
                if held is not None:
                    # The 2 pins stand on the 2 nets of a resistor whose current the project states. The
                    # limit is between the 2 pins, and so is the drop, wherever the rail stands and
                    # whichever way the current runs: the line gives both with the rail at its greatest.
                    at = spans.held[rail][1]
                    volts = at + held[0] if which else at - held[0]
                    limit = at + one["plus"]
                    how = (
                        f" (pin {one['pin']} at {at:.3g} V, {one['plus']:+g} V; "
                        f"{held[1]} holds the 2 nets within {si(held[0], 'V')})"
                    )
                    over = (volts - limit) if which else (limit - volts)
                    if worst is None or over > worst[0]:
                        worst = (over, shown(volts, limit, over), f"{limit:.3g} V{how}")
                    continue
                at = spans.held[rail][1 - which]  # the rail where the limit is tightest
                forced, limit = ((rail, (at, at)),), at + one["plus"]
                how = f" (pin {one['pin']} at {at:.3g} V, {one['plus']:+g} V)"
            else:
                limit = one
            if unprinted:
                how = f" ({ground}: the maker prints no least)"
            sp = seen_by(ref, number, forced)
            if name not in sp.stress:
                why = sp.why.get(name, "nothing drives it")
                if why == "nothing drives it":
                    continue  # nothing but the pin itself puts a voltage on its net
                miss(f"{label}: {name} has no span: {why}")
                missed = True
                continue
            volts = sp.stress[name][which]
            if forced and not which:
                # A least limit that follows a pin that is on: with every source off both nets are at
                # 0 V and no limit between 2 pins is broken, so the pin is taken where its own sources
                # hold it. The order rails come up in is not judged.
                if name not in sp.held:
                    miss(f"{label}: its least limit follows pin {one['pin']}, and no source holds {name}")
                    missed = True
                    continue
                volts = sp.held[name][0]
            over = (volts - limit) if which else (limit - volts)
            if worst is None or over > worst[0]:
                worst = (over, shown(volts, limit, over), f"{limit:.3g} V{how}")
        if worst is None:
            return None if missed else ()
        if unprinted and worst[0] > EPS:
            miss(
                f"{label}: {worst[1]} V can stand on it, under {ground}, and its maker prints no least limit"
            )
            return None
        limit_text = worst[2]
        if key == "operating" and "abs" not in pin:
            said = "its working range: its maker prints no absolute limit"
            limit_text = (
                limit_text[:-1] + f"; {said})" if limit_text.endswith(")") else f"{limit_text} ({said})"
            )
        return (worst[0] <= EPS, worst[1], limit_text)

    for pin in data["pins"]:
        for number in pin["numbers"]:
            name = part.pins[number]
            nodes = net.nets[name]
            if len(nodes) == 1 and (nodes[0].open or name.startswith("unconnected-(")):
                continue  # a pin left open
            # a pin whose maker prints no absolute limit is held to its working range (`_pin_facts`)
            limits = "abs" if "abs" in pin else "operating" if "abs" in ROLES[pin["role"]][0] else None
            # a supply pin's range is where it works while its supply is on (supply.range, below): with every
            # source off it stands at 0 V, which is no stress past the end of the range beside 0 V
            off = limits == "operating" and pin["role"] == "supply"
            high = bound(pin, number, 1, limits) if limits else None
            low = bound(pin, number, 0, limits) if limits else None
            if off and pin["operating"][0] > 0:
                low = ()
            elif off and pin["operating"][1] < 0:
                high = ()
            if limits is None and pin["role"] not in ("ground", "nc"):
                notes.append(
                    f"{ref} pin {number} ({pin['name']}): its facts hold no limits, "
                    f"and no voltage on {name} is held to one"
                )
            label = f"{ref} pin {number} ({pin['name']}) on {name}"
            source = f"{found.source}, {_p(pin['page'])}" if "page" in pin else found.source
            if low and high and low[0] and high[0]:  # both ends hold: 1 line says so
                text = (
                    f"{label}: {low[1]} to {high[1]} V can stand on it, its limits are {low[2]} and {high[2]}"
                )
                judged(f"{ref}.{number}", "pin.voltage", True, text, source)
            else:
                for end in (high, low):
                    if end:
                        text = f"{label}: {end[1]} V can stand on it, its limit is {end[2]}"
                        judged(f"{ref}.{number}", "pin.voltage", end[0], text, source)
            broke = any(end and not end[0] for end in (high, low))  # past a limit: 1 line says it
            if (
                pin["role"] != "supply"
                and limits == "abs"
                and "operating" in pin
                and low is not None
                and not broke
            ):
                # a signal pin's working range, against what the other parts put on its net
                most, least = bound(pin, number, 1, "operating"), bound(pin, number, 0, "operating")
                if most and least:
                    text = (
                        f"{label}: {least[1]} to {most[1]} V can stand on it, "
                        f"the pin works from {least[2]} to {most[2]}"
                    )
                    judged(f"{ref}.{number}", "pin.range", least[0] and most[0], text, source)
            if pin["role"] == "supply" and "operating" in pin:
                label = f"{ref} pin {number} ({pin['name']}) on {name}"
                if name not in spans.held:
                    out.append(Finding("not judged", ref, "supply.range", f"{label}: no source holds {name}"))
                    continue
                low, high = spans.held[name]
                works, where = pin["operating"], f"at {low:.3g} to {high:.3g} V"
                if base is not None and name != base_net:  # the range is from the part's ground pin
                    under = f"pin {base['name']} on {base_net}"
                    if base_net not in spans.held:
                        text = f"{label}: its range is from {under}, which no source holds"
                        out.append(Finding("not judged", ref, "supply.range", text))
                        continue
                    low, high = low - spans.held[base_net][1], high - spans.held[base_net][0]
                    where = f"{low:.3g} to {high:.3g} V above {under}"
                text = (
                    f"{label}: its sources hold it {where}, the pin works from {works[0]:g} to {works[1]:g} V"
                )
                holds = low >= works[0] - EPS and high <= works[1] + EPS
                judged(f"{ref}.{number}", "supply.range", holds, text, f"{found.source}, {_p(pin['page'])}")
        if "set_by" in pin:  # the output pin of a regulator a divider sets: is it on the divider's net
            there = part.pins[pin["numbers"][0]]
            set_to = next((name for p, name in rails.get(ref, []) if p["name"] == pin["set_by"]), None)
            if set_to is not None:
                text = (
                    f"{ref} pin {pin['numbers'][0]} ({pin['name']}) is on {there}, and the divider on its "
                    f"pin {pin['set_by']} regulates {set_to}"
                )
                source = f"{found.source}, {_p(pin['page'])}"
                judged(ref, "regulator.feedback", there == set_to, text, source)
    for pin, name in rails.get(ref, []):
        if pin["name"] in models[ref].floats:
            continue  # the net stands above a floating pin: it is no rail a load is counted on
        _judge_rail(
            net, ref, pin, name, of, models, spans, project, pack, notes, judged, out, rails, loads, through
        )
    for need in data.get("needs", []):
        _judge_need(net, ref, need, of, spans, judged, out, rails, taken)


def _rail(
    net: Netlist,
    models: dict[str, Model],
    start: str,
    stops: frozenset[str] = frozenset(),
    blind: frozenset[str] = frozenset(),
) -> tuple[set[str], set[str]]:
    """The nets a current from 1 net reaches without passing a resistor: through a fuse, a ferrite, a
    switch, a transistor or an inductor either way, and through a diode from its anode to its cathode.
    stops: nets the walk does not enter, since another source holds them (the nets the project
    states); the second set is those it met. blind: parts it does not walk through (a resistor with
    no number, which may conduct and is no wire)."""
    rail, met, stack = set(), set(), [start]
    while stack:
        name = stack.pop()
        if name in rail:
            continue
        rail.add(name)
        for node in net.nets[name]:
            model = models.get(node.ref)
            if model is None or node.ref in blind:
                continue
            ways = [way for a, b in (pair[:2] for pair in model.links) for way in ((a, b), (b, a))]
            for a, b, one_way in model.passes:
                ways += [(a, b)] if one_way else [(a, b), (b, a)]
            for near, far in ways:
                if node.pin != near:
                    continue
                other = net.parts[node.ref].pins[far]
                if other in stops:
                    met.add(other)
                else:
                    stack.append(other)
    return rail, met


def _judge_rail(  # noqa: PLR0913
    net, ref, pin, name, of, models, spans, project, pack, notes, judged, out, rails, loads, through
) -> None:
    """The load on the net 1 pin regulates: the supply pins on its rail, each regulator among them
    passing its own load on (a linear one its current, a switching one its power over its efficiency),
    the pins of connectors the project gives a current for, and the resistors, each with the current
    it is judged with (through) where one is known. The load is kept in `loads` for the regulator's
    inductor; it is judged when the pin's facts say what it gives. A rail that meets a net the project
    states has a second source, and nothing says how the 2 share the load: it is noted, not judged."""
    found = of[ref]
    label = f"{name}: {ref} pin {pin['numbers'][0]} ({pin['name']})"
    seen: set[tuple[str, str]] = set()  # the supply pins counted: one of 2 numbers is counted 1 time
    stops = frozenset(project.nets) | frozenset(project.follows)
    blind = frozenset(r for r, f in of.items() if f.kind == "resistor")

    def others(start: str) -> list[str]:
        """The nets above 0 V or under it that the project states and a rail meets."""
        nets, met = _rail(net, models, start, stops, blind)
        return sorted(
            n for n in nets | met if n in project.follows or project.nets.get(n, (0.0, 0.0)) != (0.0, 0.0)
        )

    def load(start: str, came: frozenset[str]) -> tuple[float, list[str]]:
        total, unknown = 0.0, []
        here, _ = _rail(net, models, start, stops, blind)
        if came != frozenset({ref}) and others(start):
            unknown.append(f"{start} meets {others(start)[0]}, which ratings.json states: a second source")
        for rail in sorted(here):
            for node in net.nets[rail]:
                if node.ref in came:
                    continue
                other = of.get(node.ref)
                where = f"{node.ref} pin {node.pin}"
                if other is None:
                    # what the project states for the pin is on the rail whatever the part is; a pin
                    # nothing describes may take a current, unless it is an input or left open
                    key = f"{node.ref}.{node.pin}"
                    if key in project.amps:
                        total += project.amps[key]
                    elif node.kind == "power_in":
                        unknown.append(f"{where} takes current from {rail} and has no facts")
                    elif node.kind not in ("input", "no_connect") and not node.open:
                        unknown.append(f"{where} stands on {rail} and has no facts")
                elif other.kind == "ic":
                    theirs = next(p for p in other.data["pins"] if node.pin in p["numbers"])
                    if theirs["role"] != "supply" or (node.ref, theirs["name"]) in seen:
                        continue
                    seen.add((node.ref, theirs["name"]))
                    if "amps" not in theirs:
                        unknown.append(f"{where} ({theirs['name']}) has no `amps` in its facts")
                        continue
                    total += theirs["amps"]
                    first = next(p["name"] for p in other.data["pins"] if p["role"] == "supply")
                    for out_pin, below in rails.get(node.ref, []):
                        if out_pin.get("from", first) != theirs["name"]:
                            continue
                        more, more_unknown = load(below, came | {node.ref})
                        unknown += more_unknown
                        term = other.data.get("switching")
                        if other.data["family"] != "regulator.switching":
                            total += more
                        elif term is None:
                            unknown.append(
                                f"{node.ref} is a switching regulator, and its facts state no `switching`"
                            )
                        elif rail not in spans.held or below not in spans.held or spans.held[rail][0] <= 0:
                            unknown.append(
                                f"{node.ref} takes its load's power from {rail}, and no source holds "
                                f"{rail} and {below} above 0 V"
                            )
                        else:  # its load's power, over its efficiency, at its least input
                            share = _efficiency(node.ref, term, notes)
                            total += more * spans.held[below][1] / (share * spans.held[rail][0])
                elif other.kind == "connector":
                    outside = next(
                        (p["outside"] for p in other.data.get("pins", []) if node.pin in p["numbers"]), ""
                    )
                    key = f"{node.ref}.{node.pin}"
                    if outside == "load" and key not in project.amps:
                        unknown.append(f"{where} feeds a load, and ratings.json states no amps for {key}")
                    total += project.amps.get(key, 0.0)
                elif other.kind == "resistor":
                    ohms = value_of(other, net.parts[node.ref])
                    far = next(n for p, n in net.parts[node.ref].pins.items() if p != node.pin)
                    if far in here:
                        continue  # both ends on the rail: it takes nothing from it
                    if node.ref in through:  # the current the resistor itself is judged with
                        total += through[node.ref]
                    elif ohms is None:
                        unknown.append(f"{node.ref} has no number for its Value, and may take a current")
                    elif "untold" in other.data and all(n in spans.stress for n in (rail, far)):
                        # no tolerance to work it from: the most its rated power lets it take
                        across = max(
                            spans.stress[rail][1] - spans.stress[far][0],
                            spans.stress[far][1] - spans.stress[rail][0],
                        )
                        total += other.data["watts"] / across if across > EPS else 0.0
                    elif ohms and all(n in spans.stress for n in (rail, far)):
                        volts = max(
                            spans.stress[rail][1] - spans.stress[far][0],
                            spans.stress[far][1] - spans.stress[rail][0],
                        )
                        total += volts / (ohms * (1 - other.data["tolerance"]))
        return total, unknown

    shared = others(name)
    if shared:
        why = f"{label} stands on a net ratings.json states, {shared[0]}: another source feeds its loads too"
        loads[(ref, name)] = (0.0, [why])
        if "amps" in pin:
            notes.append(f"{why}, and its load is not judged")
        return
    total, unknown = load(name, frozenset({ref}))
    loads[(ref, name)] = (total, unknown)
    if "amps" not in pin:
        return
    # a pack may hold a digital part and a linear one to 2 limits: the kind is `ic.` and the family
    rule = pack.rule("rail.load", f"{found.kind}.{found.data['family']}")
    share, rule_id = 1.0, "rail.load"
    source = f"{found.source}, {_p(pin['page'])}: the part's own rating"
    if rule is not None:
        share, note = factor(rule, project.ambient)
        rule_id, source = rule.id, f"{pack.document['number']}, {rule.where}"
        if note and note not in notes:
            notes.append(note)
    holds = total <= pin["amps"] * share + EPS
    if unknown and holds:  # what is known is inside the limit, and what is not known decides
        out.append(
            Finding("not judged", ref, "rail.load", f"{label} feeds a load nothing states: {unknown[0]}")
        )
        return
    of_it = f"{total / pin['amps']:.2f}"
    if not holds and of_it == f"{share:.2f}":  # 0.701 on a limit of 0.70: show which side it is on
        of_it = f"{total / pin['amps']:.3f}"
    text = (
        f"{label} gives {si(pin['amps'], 'A')}, its loads take {'at least ' * bool(unknown)}"
        f"{si(total, 'A')}: {of_it}, the limit is {share:.2f}"
    )
    judged(ref, rule_id, holds, text, source)


def _joined(net: Netlist, of: dict[str, Facts]) -> dict[str, str]:
    """Each net's node: the nets that a fuse, a ferrite, a link or a 0 ohm resistor joins are 1 node."""
    leader = {name: name for name in net.nets}

    def find(name: str) -> str:
        while leader[name] != name:
            leader[name] = leader[leader[name]]
            name = leader[name]
        return name

    for ref, found in of.items():
        pins = list(net.parts[ref].pins.values())
        wire = found.kind.partition(".")[0] in ("fuse", "ferrite", "link")
        wire = wire or (found.kind == "resistor" and value_of(found, net.parts[ref]) == 0)
        if wire and len(pins) == 2:
            leader[find(pins[0])] = find(pins[1])
    return {name: find(name) for name in net.nets}


def _judge_buck(  # noqa: PLR0913
    net, ref, of, spans, project, notes, judged, out, rails, loads, allowed, models
) -> None:
    """The inductor of 1 buck regulator. Against its saturation: the load on the output and half the
    ripple, at the greatest input, the least frequency and the least inductance (BUCK_NOTE). Against its
    rated current: the load. allowed(stress, part, rating, unit, source) is the pack's limit on each."""
    found, part = of[ref], net.parts[ref]
    term = found.data["switching"]
    outputs = {name for pin, name in rails.get(ref, []) if pin["name"] not in models[ref].floats}
    asked = any("inductor" in need for need in found.data.get("needs", []))
    for pin in found.data["pins"]:
        if pin["role"] != "switched":
            continue
        node = part.pins[pin["numbers"][0]]
        supply = part.pins[pin_number(found, part, pin["swing"][-1])]
        joined = _joined(net, of)  # a ferrite or a link after the inductor: still the output's node
        reached = {joined[name]: name for name in outputs}
        coils = [
            (n.ref, reached[joined[far]])
            for n in net.nets[node]
            if n.ref in of and of[n.ref].kind == "inductor"
            for far in net.parts[n.ref].pins.values()
            if joined[far] in reached
        ]
        if not coils and outputs and not asked:
            text = (
                f"{ref} pin {pin['numbers'][0]} ({pin['name']}) on {node}: a buck needs an inductor to "
                f"{', '.join(sorted(outputs))}, and none stands there"
            )
            judged(ref, "needs.inductor", False, text, f"{found.source}, {_p(term['page'])}")
        for coil, name in coils:
            data, label = of[coil].data, f"{coil} {net.parts[coil].value}".strip()
            source = f"{of[coil].source}: the part's own rating"
            total, unknown = loads.get((ref, name), (0.0, ["it was not worked out"]))
            beside = sum(1 for _, other in coils if other == name)  # inductors side by side share the load
            total, shared = total / beside, f", 1 of {beside} inductors side by side," if beside > 1 else ""
            henries = value_of(of[coil], net.parts[coil])
            why = ""
            if coil in project.amps:
                continue  # the project states its current: judged against both ratings in `judge`
            if unknown and total > 0:
                # what is known of the load is a least value: past a rating, it fails whatever is left
                least = f"{label}: its loads take at least {si(total, 'A')}"
                over = False
                if "amps_rms" in data:
                    most, rule, said, where = allowed("inductor.heating", coil, data["amps_rms"], "A", source)
                    if total > most + EPS:
                        text = f"{least}, its rated current is {si(data['amps_rms'], 'A')}{said}"
                        judged(coil, rule, False, text, where)
                        over = True
                most, rule, said, where = allowed(
                    "inductor.current", coil, data["amps_saturation"], "A", source
                )
                if total > most + EPS:
                    text = (
                        f"{least} before any ripple, and it saturates at {si(data['amps_saturation'], 'A')}"
                        f"{said}"
                    )
                    judged(coil, rule, False, text, where)
                    over = True
                if over:
                    continue
            if unknown:
                why = f"the load on {name} is not known: {unknown[0]}"
            elif henries is None:
                why = "its Value is no number"
            elif not henries:  # `0u`: a number, and no inductance to divide a ripple by
                why = "its Value is 0 H"
            elif name not in spans.held or spans.held.get(supply, (0.0, 0.0))[1] <= 0:
                why = f"no source holds {supply if name in spans.held else name}"
            if why:
                text = f"{label}: its peak current is not worked out: {why}"
                out.append(Finding("not judged", coil, "inductor.current", text))
                continue
            if "amps_rms" in data:
                rated = si(data["amps_rms"], "A")
                most, rule, said, where = allowed("inductor.heating", coil, data["amps_rms"], "A", source)
                text = f"{label}: its loads take {si(total, 'A')}, its rated current is {rated}{said}"
                judged(coil, rule, total <= most + EPS, text, where)
            least, hertz = henries * (1 - data["tolerance"]), term["hertz"][0]
            vin, share = spans.held[supply][1], _efficiency(ref, term, notes)

            def ripple(volts: float, vin=vin, share=share, least=least, hertz=hertz) -> float:
                return max(0.0, vin - volts) * min(1.0, volts / (vin * share)) / (hertz * least)

            low, high = spans.held[name]
            volts = max([low, high] + ([vin / 2] if low < vin / 2 < high else []), key=ripple)
            peak = total + ripple(volts) / 2
            text = (
                f"{label}: its peak current is {si(peak, 'A')}: {si(total, 'A')} of load{shared} and half of "
                f"{si(ripple(volts), 'A')} of ripple ({vin:.3g} V in, {volts:.3g} V out, {si(least, 'H')}, "
                f"{si(hertz, 'Hz')}); it saturates at {si(data['amps_saturation'], 'A')}"
            )
            most, rule, said, where = allowed("inductor.current", coil, data["amps_saturation"], "A", source)
            judged(coil, rule, peak <= most + EPS, text + said, f"{where}; {BUCK_NOTE}")


def _judge_need(net, ref, need, of, spans, judged, out, rails, taken) -> None:  # noqa: PLR0913
    """1 support part a datasheet asks for: there, in range, and enough of it at its working voltage.
    An end that names a feedback pin is the net that pin's divider regulates. A value a datasheet names
    is a part's nominal value; an effective one is what the part keeps of it. taken: what the needs
    judged before this one took of the capacitors between each 2 nets."""
    found, part = of[ref], net.parts[ref]
    what = "capacitor" if "capacitor" in need else "inductor"
    asked = need[what]
    ends = []
    for end in ("from", "to"):
        pin = next(p for p in found.data["pins"] if p["name"] == asked[end])
        if pin["role"] != "feedback":
            ends.append(part.pins[pin_number(found, part, asked[end])])
            continue
        name = next((n for p, n in rails.get(ref, []) if p is pin), None)
        if name is None:
            return  # the divider was not read, and its own line says so
        ends.append(name)
    label = f"{ref} pin {asked['from']} ({ends[0]})"
    source = f"{found.source}, {_p(need['page'])}"
    joined = _joined(net, of)  # a part behind a fuse or a link stands on the pin's node
    spot = {joined[name] for name in ends}

    def between(r: str) -> bool:
        pins = net.parts[r].pins
        return len(pins) == 2 and {joined[name] for name in pins.values()} == spot

    there = [r for r, f in of.items() if f.kind.startswith(what) and between(r)]
    if not there:
        one = "a capacitor" if what == "capacitor" else "an inductor"
        blank = [r for r in net.parts if r not in of and between(r)]
        if blank:  # a part stands there, and nothing says what it is or what it gives
            text = f"{label} needs {one} to {ends[1]}: {blank[0]} stands there and has no facts"
            out.append(Finding("not judged", ref, f"needs.{what}", text))
            return
        judged(
            ref, f"needs.{what}", False, f"{label} needs {one} to {ends[1]}, and none stands there", source
        )
        return
    if what == "inductor":
        for r in there:
            henries, data = value_of(of[r], net.parts[r]), of[r].data
            if henries is None:
                out.append(
                    Finding("not judged", ref, "needs.inductor", f"{label}: the Value of {r} is no number")
                )
                continue
            low, high = henries * (1 - data["tolerance"]), henries * (1 + data["tolerance"])
            if "henries" in asked:
                text = (
                    f"{label} needs {si(asked['henries'][0], 'H')} to {si(asked['henries'][1], 'H')}, "
                    f"{r} is {si(low, 'H')} to {si(high, 'H')}"
                )
                holds = low >= asked["henries"][0] * (1 - EPS) and high <= asked["henries"][1] * (1 + EPS)
                judged(ref, "needs.inductor", holds, text, source)
            if "amps_saturation_min" in asked:
                least = si(asked["amps_saturation_min"], "A")
                text = (
                    f"{label} needs an inductor that saturates above {least}, "
                    f"{r} saturates at {si(data['amps_saturation'], 'A')}"
                )
                judged(
                    ref,
                    "needs.inductor",
                    data["amps_saturation"] >= asked["amps_saturation_min"] - EPS,
                    text,
                    source,
                )
        return
    held = all(n in spans.held for n in ends)
    if held:
        volts = max(
            spans.held[ends[0]][1] - spans.held[ends[1]][0], spans.held[ends[1]][1] - spans.held[ends[0]][0]
        )
    elif all(n in spans.stress for n in ends):
        volts = max(
            spans.stress[ends[0]][1] - spans.stress[ends[1]][0],
            spans.stress[ends[1]][1] - spans.stress[ends[0]][0],
        )
    else:
        volts = None
    total, most, parts, missing = 0.0, 0.0, [], ""
    for r in there:
        farads, data = value_of(of[r], net.parts[r]), of[r].data
        if farads is None:
            out.append(
                Finding("not judged", ref, "needs.capacitor", f"{label}: the Value of {r} is no number")
            )
            return
        if asked.get("effective") and "tolerance" not in data:
            # nothing for sure, and nothing bounds the most it gives: the need cannot be judged
            out.append(
                Finding("not judged", ref, "needs.capacitor", f"{label}: {r} has no tolerance in its facts")
            )
            return
        if asked.get("effective"):  # what is left of it: less its tolerance, at this voltage
            share = kept_at(data["kept"], volts) if "kept" in data and volts is not None else None
            if share is None:  # it gives its whole value at the most, and nothing for sure
                at = "its working voltage" if volts is None else si(volts, "V")
                why = "no data on the value it keeps"
                if "kept" in data:
                    why = f"its data on the value it keeps ends below {at}"
                missing = missing or (f"{r}: {why}" if "kept" in data else f"{r} has {why} at {at}")
                most += farads * (1 + data["tolerance"])
                parts.append(f"{r} gives {si(farads * (1 + data['tolerance']), 'F')} at most ({why})")
                continue
            farads *= (1 - data["tolerance"]) * share
        total += farads
        parts.append(f"{r} gives {si(farads, 'F')}")
    # The needs on 2 nets share the capacitors between them: each takes its own, in the order of the
    # parts, and the one that finds too little left is the one that fails.
    before = taken.get(frozenset(ends), 0.0)
    taken[frozenset(ends)] = before + asked["farads_min"]
    enough = total - before >= asked["farads_min"] * (1 - EPS)
    if not enough and total + most - before >= asked["farads_min"] * (1 - EPS):
        # short for sure, enough at the most: the data that is missing decides
        out.append(Finding("not judged", ref, "needs.capacitor", f"{label}: {missing}"))
        return
    kind = "effective " if asked.get("effective") else ""
    text = f"{label} needs {si(asked['farads_min'], 'F')} {kind}to {ends[1]}: {', '.join(parts)}"
    if before:
        text += f", and the needs before it take {si(before, 'F')}"
    judged(ref, "needs.capacitor", enough, text, source)


def lines(report: Report, limit: int = 20) -> list[str]:
    """What the command prints: 1 line of counts, then the findings that are no hold, failures first."""
    count = {s: sum(f.status == s for f in report.findings) for s in STATUSES}
    head = (
        f"ratings: {count['fail']} fail, {count['accepted']} accepted, {count['hold']} hold, "
        f"{count['not judged']} not judged; pack {report.pack}"
    )
    if report.unread:
        head += f"; {report.unread} source{'s' * (report.unread != 1)} not read a second time"
    shown = [f for f in report.findings if f.status != "hold"]
    out = [head] + [f.line for f in shown[:limit]]
    if len(shown) > limit:
        out.append(f"... {len(shown) - limit} more in the report")
    return out


def verdict(report: Report, strict: bool = False) -> tuple[str, int]:
    """The last line and the exit code. A verdict is never stronger than its run: what was not judged is
    in the line, and fails the run when strict."""
    fail = sum(f.status == "fail" for f in report.findings)
    left = sum(f.status == "not judged" for f in report.findings)
    if fail:
        return f"RATINGS NOT HELD ({fail} fail{f', {left} not judged' if left else ''})", 1
    if fail + left == len(report.findings):  # no stress was held to a limit: that is no pass
        return f"NOTHING JUDGED ({left} not judged)", 1
    if left:
        return f"RATINGS HELD, {left} NOT JUDGED", 1 if strict else 0
    return "RATINGS HELD", 0


# The rules of 2 failures that are no stress past a limit: an entry of `accepted` that nothing fails
# under, and facts that number a pin another way than the symbol. No entry of `accepted` takes either.
NO_STRESS = ("accepted", "facts")


def markdown(report: Report, strict: bool = False) -> str:
    """The whole report as a page: every finding, the holds too, and what the report says once."""
    out = ["# Ratings", "", lines(report, 0)[0], "", verdict(report, strict)[0], ""]
    out += [report.said, ""] if report.said else []
    for status in STATUSES:
        found = [f for f in report.findings if f.status == status]
        if found:
            out += [f"## {status.capitalize()}: {len(found)}", ""]
            for f in found:
                out.append(f"- {f.text}" + (f" [{f.source}]" if f.source else ""))
                if status == "fail" and f.rule not in NO_STRESS:  # what ratings.json's `accepted` names
                    out.append(f"  - to accept it, the owner names part `{f.part}` and rule `{f.rule}`")
            out.append("")
    if report.notes:
        out += ["## Notes", ""] + [f"- {note}" for note in report.notes] + [""]
    return "\n".join(out)


def unjudged(summary: str, why: list[str]) -> str:
    """The page of a run that judged nothing: a file the command does not take, a schematic kicad-cli
    did not load. It takes the place of an earlier run's page, which holds the verdict of other files."""
    out = ["# Ratings", "", f"ratings: {summary}", "", "Nothing was judged.", ""]
    said = [f"- {line.strip()}" for line in why if line.strip()]
    return "\n".join(out + (said + [""] if said else []))


# ---------------------------------------------------------------- the command

FIRST = {"pack": DEFAULT_PACK, "nets": {}}  # what --init writes: a pack, and no net stated yet
SHOWN = 20  # the most finding lines the command prints; the report file holds them all


def find_facts(start: Path) -> Path | None:
    """The nearest library/facts at or above a folder."""
    for folder in (start, *start.parents):
        if (folder / "library" / "facts").is_dir():
            return folder / "library" / "facts"
    return None


def find_pack(name: str, packs: Path) -> Path:
    """A pack by its name among Via's, and by nothing else: a file of a project is no pack, since its writer
    could hold the board to nothing with it, and neither is a path to one of Via's."""
    shipped = {p.stem: p for p in packs.glob("*.json")}
    if name in shipped:
        return shipped[name]
    raise Refusal(
        f"ratings.json: pack: `{name}` is no pack; Via holds {', '.join(sorted(shipped))}, and takes no pack "
        "file of a project"
    )


def pack_line(pack: Pack, how: str = "") -> str:
    """The line that names the pack that judged a board, and its document."""
    said = pack.document
    return (
        f"rating pack {pack.name}{how}: {said['issuer']}, {said['number']}, {said['revision']}, {said['url']}"
    )


def named_pack(project_dir: Path) -> tuple[str, str] | None:
    """The pack a project's ratings.json names, and what a line adds when it names none. None with no
    file, or one that says no pack a reader can take: `workcenter ratings` names its fault."""
    try:
        data = json.loads((project_dir / "ratings.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    if not isinstance(data, dict):
        return None
    if "pack" not in data:
        return DEFAULT_PACK, ", the default (ratings.json names none)"
    return (data["pack"], "") if isinstance(data["pack"], str) else None


def pack_line_of(project_dir: Path, packs: Path) -> str:
    """The pack_line of the pack a project's ratings.json names, or, with no ratings.json, of the one its
    sim/thermal.json names, which judges its junctions; "" with none a reader can take."""
    named = named_pack(project_dir)
    if named is None and not (project_dir / "ratings.json").exists():
        try:
            data = json.loads((project_dir / "sim" / "thermal.json").read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return ""
        pack = data.get("pack") if isinstance(data, dict) else None
        named = (pack, "") if isinstance(pack, str) else None
    if named is None:
        return ""
    try:
        return pack_line(read_pack(find_pack(named[0], packs)), named[1])
    except (Refusal, OSError):
        return ""


def read_by_run(project, parts: list[Path], cli) -> dict[str, Path]:
    """The files a run of `project` with these parts files reads, each by its path from the project's
    folder: the schematics, ratings.json, the parts files, the pack ratings.json names and every facts
    file. A pack that cannot be found is left out: the run refuses ratings.json then."""
    stated = project.dir / "ratings.json"
    files = sorted(project.dir.glob("*.kicad_sch")) + [stated, *parts]
    named = named_pack(project.dir)
    try:
        files.append(find_pack(named[0], cli.SRC_DIR / "rules" / "ratings") if named else None)
    except ValueError:
        pass
    library = find_facts(project.dir)
    files += sorted(library.glob("*.json")) if library else []
    return {os.path.relpath(f, project.dir): f for f in files if f is not None}


def sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def parts_rows(paths: list[Path], cli) -> list:
    """The rows of the parts files, as `procure` and `sources` read them. A file that is not there, that
    is no UTF-8, or that holds a row with fewer fields than its header is refused with its name and its
    line: Via's reader of a row asks every field of it."""
    rows = []
    for path in paths:
        try:
            with path.open(encoding="utf-8", newline="") as fh:
                reader = csv.reader(fh)
                header = next(reader, [])
                for row in reader:
                    if row and len(row) < len(header):
                        fields = f"{len(row)} field{'s' * (len(row) != 1)}"
                        raise Refusal(
                            f"{path.name}:{reader.line_num}: {fields}, and the header names {len(header)}"
                        )
        except OSError as exc:
            raise Refusal(f"{path}: {exc.strerror or exc}") from None
        except UnicodeDecodeError as exc:
            raise Refusal(f"{path.name}: not UTF-8: {exc}") from None
        except csv.Error as exc:
            raise Refusal(f"{path.name}: {exc}") from None
        try:
            rows += cli.read_parts(path)
        except ValueError as exc:  # Via's reader names the file and the line
            raise Refusal(str(exc)) from None
    return rows


def export_netlist(project, folder: Path, cli) -> tuple[Netlist | None, str]:
    """The schematic's netlist, exported into a folder: the netlist, or None and what kicad-cli said.
    A run that exports none leaves none: the netlist of an earlier run is of another schematic. A
    netlist its reader does not take is refused with the name of the schematic, the file the fault
    is in."""
    text, stderr = cli.schematic_netlist(project, folder)
    if text is None:
        (folder / "netlist.xml").unlink(missing_ok=True)
        return None, stderr
    try:
        return read_netlist(text), ""
    except ValueError as exc:
        raise Refusal(f"{project.sch.name}: {exc}") from None


def refusal(exc: Exception, cli):
    """A file or a flag the command does not take, as a Result of Via's kind."""
    lines = str(exc).splitlines() or [str(exc)]
    return cli.Result("ratings", "fail", "a file is not as the command reads it", {"failures": lines})


def part_numbers(net: Netlist, rows: list) -> dict[str, str]:
    """Each part's manufacturer part number from the parts files: the first row with the part's Value
    and Footprint, as `sources` and `procure` match a line."""
    out = {}
    for ref, part in net.parts.items():
        row = next(
            (r for r in rows if r.footprint and (r.value, r.footprint) == (part.value, part.footprint)), None
        )
        if row is not None and row.buys and row.mpn:
            out[ref] = row.mpn
    return out


# What `parts` of ratings.json may state, by the kind of the part's facts. judge() reads the current
# through a resistor, an inductor, a diode, a transistor, a fuse, a ferrite and a switch, the load
# behind a connector's pin, and the voltage across a capacitor and a resistor. The current behind an
# output pin of an IC is taken and held to nothing yet: the report's notes name it.
CURRENT_KINDS = (
    "resistor",
    "inductor",
    "diode.rectifier",
    "diode.led",
    "transistor.mosfet",
    "transistor.bjt",
    "fuse",
    "ferrite",
    "switch",
    "link",
    "thermistor",
)
VOLTAGE_KINDS = ("capacitor", "resistor", "thermistor", "varistor")
RMS_KINDS = ("varistor", "fuse", "switch")  # held to an RMS rating on a sinusoidal line
# A regulated pin's current is a charger's charge current: the SIM gate's thermal check reads it
# (tools/thermal.py, `floors`).
LOAD_ROLES = ("output", "io", "open_drain", "regulated", "switched")
# The pins of an IC whose current comes in at its supply: a resistor that feeds the supply carries them too.
FED_ROLES = ("output", "io", "open_drain", "switched", "feedback")


def check_stated(project: Project, net: Netlist, mpns: dict[str, str], facts: list[Facts]) -> None:
    """Refuses a current or a voltage ratings.json states for a part or a pin the command reads none
    for: it would be taken without a word and held to nothing, and `J2` written for `J2.1` leaves a
    load out of its rail. A part with no facts is passed over: nothing says yet what it is."""

    def among(kinds: tuple[str, ...], kind: str) -> bool:
        return any(kind == k or kind.startswith(f"{k}.") for k in kinds)

    for key in project.amps:
        ref, _, pin = key.partition(".")
        found = facts_of(facts, net.parts[ref], mpns.get(ref, ""))
        if found is None:
            continue
        kind, where = found.kind, f"ratings.json: parts: {key}: amps"
        if kind == "assembly":
            switches = [e["pins"][0] for e in found.data["elements"] if e["kind"] == "switch"]
            wipers = [e["wiper"]["pin"] for e in found.data["elements"] if "wiper" in e]
            if pin not in (*switches, *wipers):
                raise Refusal(
                    f"{where}: {ref} is a part of several elements: a current is stated on the first "
                    f"pin of a "
                    f"switch ({', '.join(f'{ref}.{n}' for n in switches) or 'none'}) or on a wiper "
                    f"({', '.join(f'{ref}.{n}' for n in wipers) or 'none'})"
                )
            continue
        if not pin and kind == "connector":
            one = min(net.parts[ref].pins, default="")
            how = f", as {ref}.{one}" if one else ""
            raise Refusal(f"{where}: {ref} is a connector: its load is stated for 1 pin{how}")
        if not pin and not among(CURRENT_KINDS, kind):
            raise Refusal(f"{where}: {ref} is of kind {kind}: the command reads no current through one")
        if pin and kind == "ic":
            # a pin its facts do not name has no role here: judge() refuses those facts
            role = next((p["role"] for p in found.data["pins"] if pin in p["numbers"]), None)
            if role is not None and role not in LOAD_ROLES:
                raise Refusal(
                    f"{where}: pin {pin} of {ref} is of role {role}: the command reads no load behind one"
                )
        elif pin and kind == "relay":
            commons = [c for c, _ in found.data["contacts"]["pairs"]]
            if pin not in commons:
                raise Refusal(
                    f"{where}: pin {pin} of {ref} is no common pin of its contacts ({', '.join(commons)}): "
                    "a contact's current is stated on its common pin"
                )
        elif pin and kind == "resistor" and "wiper" in found.data:
            if pin != found.data["wiper"]["pin"]:
                raise Refusal(
                    f"{where}: pin {pin} of {ref} is not its wiper: a trimmer's pin current is its wiper's"
                )
        elif pin and kind != "connector":
            raise Refusal(f"{where}: {ref} is of kind {kind}: the command reads no load behind a pin of one")
    for ref in project.rms:
        found = facts_of(facts, net.parts[ref], mpns.get(ref, ""))
        if found is not None and not among(RMS_KINDS, found.kind):
            where = f"ratings.json: parts: {ref}: volts_rms"
            raise Refusal(
                f"{where}: {ref} is of kind {found.kind}: the line voltage of a varistor, a fuse or a switch "
                "is stated in RMS"
            )
    for ref in project.volts:
        found = facts_of(facts, net.parts[ref], mpns.get(ref, ""))
        if found is not None and not among(VOLTAGE_KINDS, found.kind):
            where = f"ratings.json: parts: {ref}: volts"
            raise Refusal(f"{where}: {ref} is of kind {found.kind}: the command reads no voltage across one")


# A role guessed from KiCad's electrical type of a pin, for the skeleton. A guess: the reader holds each
# against the datasheet's pin table, and the numbers of every role are `FILL` until read.
ROLE_OF_TYPE = {
    "power_in": "supply",
    "power_out": "output",
    "passive": "io",
    "no_connect": "nc",
    "input": "input",
    "output": "output",
    "bidirectional": "io",
    "tri_state": "io",
    "open_collector": "open_drain",
}
GROUND_RE = re.compile(r"(A|D|P|E|S)?(GND|VSS)\w*|EP|EPAD|PAD", re.I)
# A kind guessed from a reference's letters; any other part's kind is `FILL`.
KIND_OF_REF = {"U": "ic", "IC": "ic", "R": "resistor", "L": "inductor", "J": "connector", "P": "connector"}
KIND_OF_REF |= {"FB": "ferrite", "Y": "crystal", "X": "crystal", "F": "fuse"}
REF_LETTERS_RE = re.compile(r"[A-Za-z]+")


def _natural(number: str) -> tuple:
    """A pin number's place: 2 before 10, and A1 before A2."""
    return tuple((0, int(p), "") if p.isdigit() else (1, 0, p) for p in re.findall(r"\d+|\D+", number))


def _skeleton_pin(name: str, numbers: list[str], kinds: list[str]) -> dict:
    """1 pin of the skeleton: its numbers, its name, a role guessed from its types and every key the
    role asks or takes as `FILL`, `operating` and `amps` among them: a key the datasheet gives no number
    for is deleted by the reader."""
    if "power_in" in kinds:
        role = "ground" if GROUND_RE.fullmatch(name) else "supply"
    else:
        role = ROLE_OF_TYPE.get(kinds[0], FILL)
    pin: dict = {"numbers": numbers, "name": name, "role": role}
    if role in ROLES:
        required, optional = ROLES[role]
        for key in (*required, *(k for k in ("operating", "amps") if k in optional)):
            if key == "swing":
                pin[key] = [FILL] * SWING[role]
            elif key in ("abs", "operating"):
                pin[key] = [FILL, FILL]
            else:
                pin[key] = FILL
    pin["page"] = FILL  # a ground's and an open pin's page too: every pin is read in the pin table
    return pin


def skeleton(net: Netlist, ref: str, mpn: str, row=None) -> dict:
    """A facts entry for 1 part: its part number (or its symbol), a kind guessed from its reference,
    every pin of its symbol grouped by name with a role guessed from its KiCad type, and every fact the
    datasheet gives as `FILL`, which the loader refuses by its place. `row` is the part's datasheet row
    of library/sources.csv: the source names its file, URL, revision and SHA256; with none they are
    `FILL` too. An unfilled skeleton is refused: it cannot pass."""
    part = net.parts[ref]
    letters = REF_LETTERS_RE.match(ref)
    kind = KIND_OF_REF.get(letters.group(0).upper() if letters else "", FILL)
    groups: dict[str, list[Node]] = {}
    for nodes in net.nets.values():
        for node in nodes:
            if node.ref == ref:
                groups.setdefault(node.name or node.pin, []).append(node)
    if row is not None:
        source = {"document": row.file or f"{row.mpn} {row.kind}"}
        source |= {k: v for k, v in (("revision", row.revision), ("url", row.url)) if v}
        source["sha256"] = row.sha256 or FILL
    else:
        source = {"document": FILL, "url": FILL, "sha256": FILL}
    source |= {"read": FILL, "second_reader": "no"}
    entry: dict = {"kind": kind, **({"mpn": mpn} if mpn else {"symbol": part.symbol})}
    if kind in PASSIVE or kind in OTHER:
        required, _ = PASSIVE.get(kind) or OTHER[kind]
        entry |= {key: FILL for key in required if key != "pins"}
    elif letters and letters.group(0).upper() == "C":  # its kind is the reader's: ceramic, tantalum, ...
        entry |= {key: FILL for key in ("volts", "farads", "tolerance", "dielectric")}
    entry["source"] = source
    ordered = sorted(groups.items(), key=lambda g: min(_natural(n.pin) for n in g[1]))
    if kind == "connector":
        entry["pins"] = [
            {"numbers": sorted((n.pin for n in nodes), key=_natural), "outside": FILL} for _, nodes in ordered
        ]
    elif kind == "ic" or (kind == FILL and len(part.pins) > 2):
        entry["pins"] = [
            _skeleton_pin(name, sorted((n.pin for n in nodes), key=_natural), [n.kind for n in nodes])
            for name, nodes in ordered
        ]
    if kind == "ic" or (kind == FILL and not (letters and letters.group(0).upper() == "C")):
        # the SIM gate asks every part but a passive or a connector: its bound reads theta_ja and the
        # board it was measured on (tools/thermal.py, `bound`); the reader deletes what the datasheet lacks
        entry["thermal"] = {
            "junction_max": FILL,
            "junction_operating": FILL,
            "theta_ja": FILL,
            "boards": {"theta_ja": FILL, "page": FILL},
            "page": FILL,
        }
    if kind == FILL and letters and letters.group(0).upper() in ("D", "LED"):
        # a diode's bound: its forward voltage at its greatest current, and its reverse current
        entry["volts_forward"] = {"volts": FILL, "amps": FILL, "page": FILL}
        entry["amps_reverse"] = {"amps": FILL, "volts": FILL, "celsius": FILL, "page": FILL}
    return entry


def facts_text(entry: dict) -> str:
    """An entry as JSON with 1 pin a line: 65 pins stay 65 lines to read down against the pin table."""
    head = {k: v for k, v in entry.items() if k != "pins"}
    text = json.dumps(head, indent=2)
    if "pins" not in entry:
        return text + "\n"
    pins = ",\n".join(f"    {json.dumps(pin)}" for pin in entry["pins"])
    return f'{text[:-2]},\n  "pins": [\n{pins}\n  ]\n}}\n'


def datasheet_row(project_dir: Path, mpn: str, cli):
    """The part's datasheet row of the nearest library/sources.csv, or None: a row that keeps a file
    before one that keeps none."""
    found = cli.find_sources(project_dir) if mpn else None
    if found is None:
        return None
    rows = [r for r in cli.read_sources(found) if r.mpn.upper() == mpn.upper() and r.kind == "datasheet"]
    return next((r for r in rows if r.file), rows[0] if rows else None)


def gate_ratings(project, out: Path, parts: list[Path], strict: bool, cli):
    """The command's run as a Result of Via's kind: skip when the project asks for no
    judgement or holds no schematic, fail on a file the command does not take, on a failure, and with
    --strict on what was not judged."""
    if not project.sch:
        return cli.Result("ratings", "skip", "no schematic in project")
    stated = project.dir / "ratings.json"
    if not stated.is_file():
        how = f"`workcenter ratings {project.dir} --init` writes one"
        return cli.Result("ratings", "skip", f"no ratings.json beside the schematic: {how}")
    folder = out / "ratings"
    folder.mkdir(parents=True, exist_ok=True)
    try:  # the reader's refusal alone: kicad-cli that is not installed goes on to `timed`, which names it
        with cli.timings.stage("netlist"):
            net, stderr = export_netlist(project, folder, cli)
    except ValueError as exc:
        return refusal(exc, cli)
    if net is None:
        return cli.Result("ratings", "error", "kicad-cli wrote no netlist", {"stderr": stderr})
    try:
        asked = read_project(stated, net)
        packs = cli.SRC_DIR / "rules" / "ratings"
        pack = read_pack(find_pack(asked.pack, packs))
        library = find_facts(project.dir)
        facts = read_facts(library) if library else []
        mpns = part_numbers(net, parts_rows(parts, cli))
        report = judge(net, mpns, facts, asked, pack)
        report.said = pack_line_of(project.dir, packs)
        # after the judgement, which refuses facts that do not fit their part: those are the fault
        # then, and not the number ratings.json states for the part
        check_stated(asked, net, mpns, facts)
    except (ValueError, OSError) as exc:
        return refusal(exc, cli)
    cli.timings.lap("judge")
    said, code = verdict(report, strict)
    page = folder / "report.md"
    page.write_text(markdown(report, strict), encoding="utf-8")
    red = ("fail", "not judged") if strict else ("fail",)
    failures = [f.line for f in report.findings if f.status in red]
    warnings = [f.line for f in report.findings if f.status not in (*red, "hold")]
    more = len(failures) + len(warnings) - SHOWN
    failures, warnings = failures[:SHOWN], warnings[: max(0, SHOWN - len(failures))]
    if more > 0:
        (failures if not warnings else warnings).append(f"... {more} more in {page}")
    # what this run read, so that `gates` and `next` can tell a record of other files (guide.ratings_state)
    inputs = {
        "parts": [os.path.relpath(p, project.dir) for p in parts],
        "files": {rel: sha256(path) for rel, path in read_by_run(project, parts, cli).items()},
    }
    details = {
        "failures": failures,
        "warnings": warnings,
        "verdict": said,
        "inputs": inputs,
        "pack": report.pack,
        "pack_line": report.said,
        "notes": report.notes,
        "findings": [vars(f) for f in report.findings],
    }
    summary = lines(report, 0)[0].removeprefix("ratings: ")
    cli.timings.lap("report")
    return cli.Result("ratings", "fail" if code else "pass", summary, details, [str(page)])


def cmd_ratings(args, cli) -> int:
    """A run, or with --init or --facts 1 thing that judges nothing and leaves no record of a run. A
    file or a flag the command does not take is answered the same way in all 3: the line of a refusal,
    and exit code 1."""
    project = cli.find_project(args.project)
    stated = project.dir / "ratings.json"
    if args.init:  # 1 file beside the schematic: no folder of output is asked for, and none is made
        if stated.is_file():
            print(f"{stated} is there already: nothing written")
        else:
            stated.write_text(json.dumps(FIRST, indent=2) + "\n", encoding="utf-8")
            print(f"wrote {stated}: pack {FIRST['pack']}, no net stated yet")
        return 0
    parts = [Path(p).resolve() for p in args.parts or []]
    if not parts and (project.dir / "parts.csv").is_file():
        parts = [project.dir / "parts.csv"]
    # with --facts-skeleton, an --out that names a .json file is the file the entry is written to
    written = Path(args.out).resolve() if args.facts and args.out and args.out.endswith(".json") else None
    try:
        out = cli.out_dir_for(project, None if written else args.out)
    except OSError as exc:
        folder = Path(args.out).resolve() if args.out else project.dir / "build"
        why = "a file stands there, and a folder is asked" if folder.is_file() else exc.strerror or exc
        where = f"--out {folder}" if args.out else folder
        return cli.emit([refusal(Refusal(f"{where}: {why}"), cli)], args, None)
    if args.facts:
        if not project.sch:  # as a run says it: kicad-cli is not asked, and no folder is made
            return cli.emit([cli.Result("ratings", "skip", "no schematic in project")], args, None)
        folder = out / "ratings"
        try:
            folder.mkdir(parents=True, exist_ok=True)
            net, stderr = export_netlist(project, folder, cli)
            if net is None:
                raise SystemExit(f"{project.dir}: kicad-cli wrote no netlist: {stderr}")
            if args.facts not in net.parts:
                raise SystemExit(f"{args.facts} is no part of the schematic")
            mpn = part_numbers(net, parts_rows(parts, cli)).get(args.facts, "")
            entry = skeleton(net, args.facts, mpn, datasheet_row(project.dir, mpn, cli))
        except FileNotFoundError as exc:  # kicad-cli itself: a file that is not there is a Refusal
            missing = {"engine_missing": str(exc.filename)}
            return cli.emit(
                [cli.Result("ratings", "skip", f"engine missing: {exc.filename}", missing)], args, None
            )
        except (ValueError, OSError) as exc:
            return cli.emit([refusal(exc, cli)], args, None)
        text = facts_text(entry)
        if written is None:
            print(text, end="")
            return 0
        if written.exists():  # a skeleton filled from the datasheet is never written over
            print(f"{written} is there already: nothing written")
            return 1
        try:
            written.parent.mkdir(parents=True, exist_ok=True)
            written.write_text(text, encoding="utf-8")
        except OSError as exc:
            return cli.emit([refusal(Refusal(f"{written}: {exc.strerror or exc}"), cli)], args, None)
        unfilled = text.count(f'"{FILL}"')
        print(f"wrote {written}: {args.facts} {mpn or net.parts[args.facts].symbol}, {unfilled} FILL to read")
        return 0
    result = cli.timed(gate_ratings)(project, out, parts, args.strict, cli)
    if result.status != "skip":  # a refusal and an error leave their record too: `next` reads it
        folder = out / "ratings"
        if "verdict" not in result.details:  # and their page, in place of an earlier run's verdict
            why = result.details.get("failures") or result.details.get("stderr", "").splitlines()
            (folder / "report.md").write_text(unjudged(result.summary, why), encoding="utf-8")
            result.artifacts.append(str(folder / "report.md"))
        (folder / "report.json").write_text(json.dumps(vars(result), indent=2), encoding="utf-8")
    code = cli.emit([result], args, None)
    if not args.json and "verdict" in result.details:
        print(result.details["pack_line"])
        print(f"{result.details['verdict']}: {project.name}  report {result.artifacts[0]}")
    return code


def register(sub, cli) -> None:
    """Add `ratings` to Via's parser; it sets `run` to its handler."""
    p = sub.add_parser(
        "ratings",
        help="hold the schematic to its parts' ratings: each pin's voltage limits, each capacitor's, "
        "resistor's, diode's and transistor's derating by the rule pack ratings.json names, each "
        "regulator's load and the support parts its datasheet asks for; writes netlist.xml, report.md "
        "and report.json into <out>/ratings/, and lists what it could not judge",
    )
    p.add_argument("project", help="project directory or a .kicad_pro/.kicad_sch/.kicad_pcb file")
    p.add_argument("--out", help="output directory (default <project>/build)")
    p.add_argument("--strict", action="store_true", help="what is not judged fails the run")
    p.add_argument(
        "--parts",
        action="append",
        metavar="FILE",
        help="a parts CSV naming each line's MPN (repeatable); default <project>/parts.csv",
    )
    p.add_argument(
        "--init",
        action="store_true",
        help="write ratings.json beside the schematic when there is none, and judge nothing",
    )
    p.add_argument(
        "--facts-skeleton",
        "--facts",
        dest="facts",
        metavar="REF",
        help="write a facts entry for one part to fill from its datasheet: every pin of its symbol grouped "
        "by name, a role guessed from each pin's type, its source from library/sources.csv, and FILL in "
        "every number, which the loader refuses; printed, or written to --out FILE.json (never over a "
        "file that is there). Judges nothing",
    )
    p.set_defaults(run=lambda a: cmd_ratings(a, cli))
