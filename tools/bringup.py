"""`workcenter bringup`: the checklist a technician follows to power a built board the first time, with a
bench supply and a meter.

From the netlist, the parts' facts and `ratings.json` it takes the power tree as `ratings` works it out
(tools/ratings.py, judge): each supply off the board, each rail a regulator makes, each net an IC's supply
pin stands on, what enables each and in which order they rise. For each step it gives the supply's voltage
and current limit (the sum of the stated loads), each rail's pad to probe on the board, the span the
reading must fall in, the voltage to stop at and what each wrong reading most likely means. It invents no
number: each comes from `ratings.json`, a part's facts or a deck's expect file, and is written with it.

A rail with no pad a probe can reach fails the command, and `workcenter gates` through `gate()` below.
It writes <out>/bringup/checklist.md and checklist.json. Standard library only, as the CLI is.
"""

from __future__ import annotations

import dataclasses
import json
import math
import re

import measureplan
import ratings

# The documents this file cites, by their ids in rules/references/index.json (`workcenter references rules`).
CITES = {"ti-slva477c": "equation 11: the output a divider sets, read at an open and a shorted resistor"}

EPS = 1e-9
FOLDER = "bringup"
NOT_PROBED = "no pad a probe can reach"


# ---------------------------------------------------------------- the pads of the board


def _atoms(node: list | None) -> list[float]:
    return [float(v) for v in (node or [])[1:] if not isinstance(v, list) and _number(v)]


def _number(text: object) -> bool:
    return re.fullmatch(r"[-+]?(?:\d+\.?\d*|\.\d+)(?:e[-+]?\d+)?", str(text), re.I) is not None


def _kids(node: list, head: str) -> list[list]:
    return [c for c in node[1:] if isinstance(c, list) and c and c[0] == head]


def _kid(node: list, head: str) -> list | None:
    return next(iter(_kids(node, head)), None)


def _box(points: list[tuple[float, float]]) -> tuple[float, float, float, float] | None:
    if not points:
        return None
    xs, ys = [p[0] for p in points], [p[1] for p in points]
    return min(xs), min(ys), max(xs), max(ys)


def _body(footprint: list, side: str) -> tuple[float, float, float, float] | None:
    """The box of what the footprint draws on its side's Fab layer, which is the part's body, in the
    footprint's own axes; None for a footprint that draws none."""
    points: list[tuple[float, float]] = []
    for shape in footprint[1:]:
        if not isinstance(shape, list) or not str(shape[0]).startswith("fp_") or shape[0] == "fp_text":
            continue
        layer = _kid(shape, "layer")
        if not layer or str(layer[1]) != f"{side}.Fab":
            continue
        if shape[0] == "fp_circle":
            (cx, cy), (ex, ey) = _atoms(_kid(shape, "center")), _atoms(_kid(shape, "end"))
            r = math.hypot(ex - cx, ey - cy)
            points += [(cx - r, cy - r), (cx + r, cy + r)]
            continue
        for key in ("start", "mid", "end"):
            at = _atoms(_kid(shape, key))
            points += [(at[0], at[1])] if len(at) == 2 else []
        for xy in _kids(_kid(shape, "pts") or ["pts"], "xy"):
            points.append(tuple(_atoms(xy)))
    return _box(points)


def _spread(pad: list, turn: float) -> tuple[float, float, float, float]:
    """A pad's box in its footprint's axes. turn: the pad's own angle, in degrees."""
    at, size = _atoms(_kid(pad, "at")), _atoms(_kid(pad, "size"))
    w, h = size[0] / 2, size[1] / 2
    corners = [(-w, -h), (w, -h), (w, h), (-w, h)]
    for shape in (_kid(pad, "primitives") or ["primitives"])[1:]:  # a custom pad reaches past its anchor
        for xy in _kids(_kid(shape, "pts") or ["pts"], "xy") if isinstance(shape, list) else []:
            corners.append(tuple(_atoms(xy)))
    c, s = math.cos(math.radians(turn)), math.sin(math.radians(turn))
    return _box([(at[0] + x * c + y * s, at[1] - x * s + y * c) for x, y in corners])


def board_pads(root: list) -> dict[str, list[dict]]:
    """Each net's pads: the part, the pad, the side a probe comes from, the place on the board, the size
    in mm2, and `why` a probe cannot reach it ("" when it can). A pad is reached where the solder mask is
    open over it and the part's body, as its Fab layer draws it, does not cover it whole; a plated hole is
    reached from the side away from the body."""
    nets: dict[str, list[dict]] = {}
    for footprint in _kids(root, "footprint"):
        ref = next((str(p[2]) for p in _kids(footprint, "property") if str(p[1]) == "Reference"), "")
        name = str(footprint[1])
        side = str((_kid(footprint, "layer") or ["", "F.Cu"])[1])[0]
        x, y, *angle = _atoms(_kid(footprint, "at"))
        turn = angle[0] if angle else 0.0
        body = _body(footprint, side)
        c, s = math.cos(math.radians(turn)), math.sin(math.radians(turn))
        for pad in _kids(footprint, "pad"):
            net = _kid(pad, "net")
            if not net or not str(net[-1]) or pad[2] == "np_thru_hole":
                continue
            layers = {str(layer) for layer in (_kid(pad, "layers") or [])[1:]}
            sides = [k for k in ("F", "B") if layers & {f"{k}.Mask", "*.Mask", "F&B.Mask"}]
            copper = [k for k in sides if layers & {f"{k}.Cu", "*.Cu", "F&B.Cu"}]
            if not layers & {"F.Cu", "B.Cu", "*.Cu", "F&B.Cu"}:
                continue  # a window of paste alone
            local = _atoms(_kid(pad, "at"))
            box = _spread(pad, (local[2] if len(local) > 2 else 0.0) - turn)
            why, probe = "", side
            covered = body is not None and (
                body[0] - 0.01 <= box[0]
                and body[1] - 0.01 <= box[1]
                and box[2] <= body[2] + 0.01
                and box[3] <= body[3] + 0.01
            )
            if not copper:
                why = "solder mask covers it"
            elif pad[2] == "thru_hole":
                away = "B" if side == "F" else "F"
                probe = away if away in copper else side
                if probe == side and covered:
                    why = "its part's body covers it"
            elif covered and side in copper:
                why = "its part's body covers it"
            elif side not in copper:
                probe = copper[0]
            nets.setdefault(str(net[-1]), []).append(
                {
                    "ref": ref,
                    "pad": str(pad[1]),
                    "side": {"F": "top", "B": "bottom"}[probe],
                    "at": [
                        round(x + local[0] * c + local[1] * s, 3),
                        round(y - local[0] * s + local[1] * c, 3),
                    ],
                    "size": round((box[2] - box[0]) * (box[3] - box[1]), 4),
                    "test_point": bool(re.match(r"TP\d", ref)) or name.split(":")[-1].startswith("TestPoint"),
                    "why": why,
                }
            )
    return nets


def _natural(text: str) -> list:
    return [(0, int(t), "") if t.isdigit() else (1, 0, t) for t in re.split(r"(\d+)", text) if t]


def pads_of(net: str, board: dict[str, list[dict]]) -> list[dict] | None:
    """The pads of a net the netlist names: the board writes a net of the root sheet `/NAME`, and the
    netlist's reader NAME. None when the board holds no such net."""
    return next((board[n] for n in (net, f"/{net}") if n in board), None)


def probe_at(net: str, board: dict[str, list[dict]]) -> tuple[dict | None, str]:
    """The pad to probe a net at: a test point, else a connector's pin, else a part with 2 pads or an
    IC, the largest first. None and the reason when no pad can be reached."""
    pads = pads_of(net, board)
    if pads is None:
        return None, f"the board holds no pad on {net}"

    def rank(p: dict) -> tuple:
        kind = 0 if p["test_point"] else 1 if re.match(r"(J|P|CN|X)\d", p["ref"]) else 2
        kind += re.match(r"(U|IC)\d", p["ref"]) is not None
        return kind, -p["size"], _natural(p["ref"]), _natural(p["pad"]), p["at"]

    reached = sorted((p for p in pads if not p["why"]), key=rank)
    if reached:
        return reached[0], ""
    shut = "; ".join(f"{p['ref']} pad {p['pad']}: {p['why']}" for p in sorted(pads, key=rank)[:4])
    more = f"; and {len(pads) - 4} more" if len(pads) > 4 else ""
    return None, f"{NOT_PROBED}: {shut}{more}"


# ---------------------------------------------------------------- the power tree

# A pin that turns its part on, by the names datasheets give it. A bar, a leading `n` or a closing `N`,
# `B` or `#` turns the sense round; a shutdown pin's sense is the other way about.
ENABLE_RE = re.compile(r"(?:EN|ENABLE|CE|CHIP_?EN|ON|RUN)\d*(?:/UVLO|/SYNC)?|ON/OFF", re.I)
SHUT_RE = re.compile(r"SHDN\d*|SHUTDOWN|SD|OFF", re.I)
GOOD_RE = re.compile(r"PG\d*|PGOOD\d*|POK\d*|PWRGD|PWR_?GOOD|POWER_?GOOD", re.I)


def enable_sense(name: str) -> str:
    """`high` or `low`: the level that turns a part on by the pin of this name; "" for another pin."""
    bare = re.sub(r"^~\{(.*)\}$", r"\1", name.strip())
    barred = bare != name.strip()
    for pattern, sense in ((ENABLE_RE, "high"), (SHUT_RE, "low")):
        for text, turned in ((bare, False), (re.sub(r"^(?:n|/|!)|(?:_N|#)$", "", bare), True)):
            if text and pattern.fullmatch(text) and (not turned or text != bare):
                flip = barred or turned
                return {"high": "low", "low": "high"}[sense] if flip else sense
    return ""


class Tree:
    """The power tree of 1 circuit, from what ratings.judge() worked out of it (Report.worked)."""

    def __init__(self, net, project, worked: dict, texts: dict[str, str]):
        self.net, self.project, self.texts = net, project, texts
        self.of, self.models, self.spans = worked["of"], worked["models"], worked["spans"]
        self.through = worked["through"]
        self.made = {ref: list(outs) for ref, outs in worked["rails"].items()}
        self.zero = {n for n, span in project.nets.items() if span == (0.0, 0.0)}
        self.zero |= {n for n in net.nets if any(self._same(n, z) for z in self.zero)}
        self.notes: list[str] = []
        self.not_planned: list[str] = []
        self._find()

    def _same(self, a: str, b: str) -> bool:
        return self.spans.node.get(a, a) == self.spans.node.get(b, b)

    def pins(self, ref: str, *roles: str) -> list[dict]:
        found = self.of.get(ref)
        if found is None or found.kind != "ic":
            return []
        return [p for p in found.data["pins"] if p["role"] in roles]

    def at(self, ref: str, pin: dict) -> str:
        """The net 1 pin of an IC's facts stands on."""
        part = self.net.parts[ref]
        return next(part.pins[n] for n in pin["numbers"] if n in part.pins)

    def role(self, ref: str, number: str) -> dict:
        found = self.of.get(ref)
        named = found.data["pins"] if found is not None and found.kind == "ic" else []
        return next((p for p in named if number in p["numbers"]), {})

    def supply_of(self, ref: str, out: dict) -> str | None:
        """The net a regulator's output takes its current from: the pin its facts name in `from`, else
        its first supply pin; for a switch's output, the pin it swings up to."""
        name = out.get("from") or (out["swing"][-1] if out["role"] == "output" else None)
        found = next((p for p in self.pins(ref, "supply") if name in (None, p["name"])), None)
        return self.at(ref, found) if found else None

    def _back(self, name: str, resistors: bool) -> list[tuple[str, str]]:
        """The nets a current can come from into a net, through 1 part each: (the net, the part)."""
        out = []
        for node in self.net.nets[name]:
            model = self.models.get(node.ref)
            if model is None:
                continue
            pins = self.net.parts[node.ref].pins
            far = [b if node.pin == a else a for a, b in model.links if node.pin in (a, b)]
            for a, b, one_way in model.passes:
                far += [a] if node.pin == b else [b] if node.pin == a and not one_way else []
            if model.ohms is not None and (resistors or model.ohms == (0.0, 0.0)):
                far += [p for p in pins if p != node.pin]
            out += [(pins[p], node.ref) for p in far]
        return sorted((n, r) for n, r in out if n != name and n not in self.zero)

    def source_of(self, name: str, known: set[str]) -> tuple[str, list[str]] | None:
        """The nearest known rail a net is fed from, and the parts between, by a way with no resistor
        when there is one."""
        for resistors in (False, True):
            seen, line = {name}, [(name, [])]
            while line:
                here, path = line.pop(0)
                if here in known:
                    return here, path
                for far, ref in self._back(here, resistors):
                    if far not in seen:
                        seen.add(far)
                        line.append((far, [ref, *path]))
        return None

    def connectors(self, name: str) -> list[str]:
        """The pins a source off the board can come in at: a connector's that no facts call a load, and
        that ratings.json states no current for."""
        out = []
        for node in self.net.nets[name]:
            found = self.of.get(node.ref)
            plug = found.kind == "connector" if found else re.match(r"(J|P|CN|X|BT)\d", node.ref)
            if not plug:
                continue
            named = found.data.get("pins", []) if found else []
            outside = next((p["outside"] for p in named if node.pin in p["numbers"]), "source")
            if outside == "source" and f"{node.ref}.{node.pin}" not in self.project.amps:
                out.append(f"{node.ref}.{node.pin}")
        return sorted(out, key=_natural)

    def _find(self) -> None:
        """Every rail, by its net: what makes it, what it is fed from, and through which parts."""
        rails: dict[str, dict] = {}
        for ref in sorted(self.made, key=_natural):
            for pin, name in self.made[ref]:
                if name in self.zero:
                    continue
                if name in rails:
                    self.notes.append(f"{name}: {ref} makes it too, beside {rails[name]['by']}")
                    continue
                rails[name] = {"net": name, "kind": "regulated", "by": ref, "pin": pin, "path": []}
        taking = []  # the nets current is taken from: an IC's supply pins, a load behind a connector
        for ref in sorted(self.net.parts, key=_natural):
            taking += [self.at(ref, p) for p in self.pins(ref, "supply")]
        for key, amps in self.project.amps.items():
            ref, _, number = key.partition(".")
            if number and amps > 0:
                taking.append(self.net.parts[ref].pins[number])
        taking = [n for n in dict.fromkeys(taking) if n not in self.zero]
        # a part between 2 supplies' nets of 1 node (a fuse): the net with the connector is the supply
        stated = [n for n, span in self.project.nets.items() if n not in self.zero and span != (0.0, 0.0)]
        stated = [n for n in stated if n not in rails]
        entered = [n for n in stated if self.connectors(n)]
        for ref in sorted(self.net.parts, key=_natural):  # a load switch: an IC's output that feeds pins
            for pin in self.pins(ref, "output"):
                name = self.at(ref, pin)
                if name in taking and name not in rails and name not in stated and self.supply_of(ref, pin):
                    rails[name] = {"net": name, "kind": "switched", "by": ref, "pin": pin, "path": []}
                    self.made.setdefault(ref, []).append((pin, name))
        roots = [*taking, *(s for r in rails.values() if (s := self.supply_of(r["by"], r["pin"])))]
        used = set()
        for name in roots:
            got = self.source_of(name, set(entered) | set(rails))
            used |= {got[0]} if got else set()
        for name in entered:
            if name in used:
                rails[name] = {"net": name, "kind": "supply", "by": None, "pin": None, "path": []}
        known = set(rails)
        for name in dict.fromkeys(n for n in roots if n not in rails):
            got = self.source_of(name, known - {name})
            if got is None and name in stated:  # no connector brings it in: the supply goes on a pad
                rails[name] = {"net": name, "kind": "supply", "by": None, "pin": None, "path": []}
                continue
            if got is None:
                self.not_planned.append(
                    f"{name}: an IC or a load takes current from it, and no supply, regulator or part the "
                    "facts describe feeds it"
                )
                continue
            rails[name] = {
                "net": name,
                "kind": "fed",
                "by": None,
                "pin": None,
                "path": got[1],
                "from": got[0],
            }
        for rail in rails.values():
            rail["after"], rail["waits"], rail["enables"] = [], "", []
            if rail["kind"] == "fed":
                rail["after"] = [rail["from"]]
            if rail["by"]:
                self._regulator(rail, rails)
        self.rails = rails
        self.supplies = [n for n in self.project.nets if n in rails and rails[n]["kind"] == "supply"]
        for ref, part in self.net.parts.items():
            if ref in self.of:
                continue
            for name in dict.fromkeys(part.pins.values()):
                nodes = [n for n in self.net.nets[name] if n.ref == ref]
                if any(n.kind in ("power_in", "power_out") for n in nodes) and name not in self.zero:
                    self.not_planned.append(
                        f"{ref} {part.value}: no facts, so what its pin {nodes[0].pin} takes from {name} "
                        "or gives it is not known"
                    )
                    break

    def _regulator(self, rail: dict, rails: dict) -> None:
        ref = rail["by"]
        rail["in"] = self.supply_of(ref, rail["pin"])
        if rail["in"]:
            got = self.source_of(rail["in"], set(rails) - {rail["net"]})
            rail["after"] += [got[0]] if got else []
            if got is None:
                self.not_planned.append(
                    f"{rail['net']}: nothing the facts describe feeds {ref} on {rail['in']}"
                )
        for pin in self.pins(ref, "input", "analog", "io"):
            sense = enable_sense(pin["name"])
            if not sense:
                continue
            got = self._enable(ref, pin, sense, rails, rail)
            rail["enables"].append(got)
            rail["after"] += got.pop("after")
            rail["waits"] = rail["waits"] or got["waits"]

    def _enable(self, ref: str, pin: dict, sense: str, rails: dict, rail: dict) -> dict:
        """What holds 1 enable pin: `how` in words, `waits` for what no supply alone sets, and the rails
        it rises after."""
        name = self.at(ref, pin)
        out = {"pin": f"{ref} pin {pin['numbers'][0]} ({pin['name']})", "net": name, "on": sense, "waits": ""}
        out["after"] = []
        if name in self.zero:
            out["how"] = "tied to 0 V"
            out["waits"] = "" if sense == "low" else f"{out['pin']} is tied to 0 V, which holds {ref} off"
            return out
        others = [n for n in self.net.nets[name] if n.ref != ref]
        wire = next((r for r in rails if self._same(r, name)), None)
        if wire is not None:
            out["how"] = f"tied to {wire}"
            out["after"] = [wire] if wire != rail["net"] else []
            if sense == "low":
                out["waits"] = f"{out['pin']} is tied to {wire}, which holds {ref} off"
            return out
        for node in others:  # an IC that drives it: a power-good chain, or a pin its firmware sets
            role = self.role(node.ref, node.pin)
            if role.get("role") in ("output", "io"):
                out["how"] = f"{node.ref} pin {node.pin} ({role['name']}) drives it"
                out["waits"] = f"{node.ref} pin {node.pin} ({role['name']}) must drive {name} {sense}"
                return out
        drains = [n for n in others if self.role(n.ref, n.pin).get("role") == "open_drain"]
        above, below = None, False
        for node in others:
            model = self.models.get(node.ref)
            if model is None or model.ohms is None:
                continue
            far = next((n for p, n in self.net.parts[node.ref].pins.items() if p != node.pin), name)
            below = below or far in self.zero
            got = None if far in self.zero else self.source_of(far, set(rails) - {rail["net"]})
            above = above or (got and (got[0], node.ref))
        chain = [r for n in drains for r in rails if rails[r]["by"] == n.ref and r != rail["net"]]
        if above and sense == "high":
            out["how"] = f"{above[1]} pulls it up to {above[0]}"
            out["after"] = [above[0], *chain]
            if drains:
                said = ", ".join(f"{n.ref} pin {n.pin} ({self.role(n.ref, n.pin)['name']})" for n in drains)
                out["how"] += f", and {said} holds it low until released"
                if not chain:
                    out["waits"] = f"{said} must release {name}"
            return out
        if below and sense == "low" and not above:
            out["how"] = "a resistor pulls it down to 0 V"
            return out
        hand = [n for n in others if n.ref not in self.of or self.of[n.ref].kind in ("connector", "switch")]
        if hand:
            out["how"] = f"set from {hand[0].ref} pin {hand[0].pin}"
        elif above or below:
            out["how"] = f"a resistor holds it at {above[0] if above else '0 V'}"
        else:
            out["how"] = "nothing on the board drives it"
        out["waits"] = f"{out['pin']} must be {sense}: {out['how']}"
        return out

    def order(self) -> list[str]:
        """The rails in the order they rise: each after the rails it needs. A ring of enables has no
        first rail: it is named, and its rails come last."""
        left, done = dict(self.rails), []
        while left:
            ready = [n for n, r in left.items() if not [a for a in r["after"] if a in left and a != n]]
            if not ready:
                ring = ", ".join(sorted(left))
                self.not_planned.append(f"{ring}: each waits for another of them, and none rises first")
                done += sorted(left)
                break
            first = min(ready, key=lambda n: (self.rails[n]["kind"] != "supply", list(self.rails).index(n)))
            done.append(first)
            del left[first]
        return done

    def load(self, start: str, on: set[str], plugged: bool = True) -> tuple[float, list[str]]:
        """What a net's loads take with the regulators in `on` running, as `ratings` sums a rail
        (ratings._judge_rail): a linear regulator passes its load on, a switching one its power over its
        efficiency. plugged: with the loads ratings.json states behind connectors."""
        amps = {k: 0.0 if self._behind(k) and not plugged else v for k, v in self.project.amps.items()}
        # The net itself is no second source, nor is a rail the board makes: the checklist leaves a source
        # that also stands on one off.
        nets = {
            n: span
            for n, span in self.project.nets.items()
            if not self._same(n, start) and self.rails.get(n, {"kind": "supply"})["kind"] == "supply"
        }
        project = dataclasses.replace(self.project, nets=nets, amps=amps)
        nobody = ratings.Facts("", "none", {})
        loads: dict = {}
        ratings._judge_rail(
            self.net, "", {"numbers": [""], "name": start}, start, {**self.of, "": nobody}, self.models,
            self.spans, project, None, self.notes, None, [], {r: self.made[r] for r in on if r in self.made},
            loads, self.through,
        )  # fmt: skip
        return loads[("", start)]

    def _behind(self, key: str) -> bool:
        ref, _, number = key.partition(".")
        return bool(number) and (ref not in self.of or self.of[ref].kind == "connector")

    def stop_above(self, name: str) -> dict | None:
        """The least of the greatest voltages the parts on a net stand: the absolute maximum of each IC's
        pin that is a number, and each capacitor's rating to 0 V."""
        found = []
        for node in self.net.nets[name]:
            facts = self.of.get(node.ref)
            if facts is None:
                continue
            if facts.kind == "ic":
                pin = self.role(node.ref, node.pin)
                most = pin.get("abs", [None, None])[1]
                for end in most if isinstance(most, list) else [most]:
                    if isinstance(end, int | float):
                        what = f"{node.ref} pin {node.pin} ({pin['name']}), absolute maximum"
                        found.append((end, f"{what} [{facts.source}, {ratings._p(pin['page'])}]"))
            elif facts.kind.startswith("capacitor") and "volts" in facts.data:
                if any(n in self.zero for n in self.net.parts[node.ref].pins.values()):
                    found.append((facts.data["volts"], f"{node.ref}, its rating [{facts.source}]"))
        if not found:
            return None
        volts, why = min(found)
        return {"volts": volts, "why": why}

    def output(self, rail: dict) -> tuple[float, float] | None:
        """What a regulator holds its output at by its own facts, whatever else stands on the net."""
        pin = rail["pin"]
        if pin["role"] != "feedback":
            return pin["volts"][0], pin["volts"][1]
        got = self.divider(rail["by"])
        if got is None:
            return None
        ratios = (got["top"][1][0] / got["bottom"][1][1], got["top"][1][1] / got["bottom"][1][0])
        ends = [v * (1 + ratio) for v in pin["volts"] for ratio in ratios]
        return min(ends), max(ends)

    def divider(self, ref: str) -> dict | None:
        """The 2 resistors that set a regulator's output, as ratings.divider_output takes them, with the
        reference: None for an output nothing divides."""
        for pin in self.pins(ref, "feedback"):
            tap, top, bottom = self.at(ref, pin), None, None
            for node in self.net.nets[tap]:
                model = self.models.get(node.ref)
                if node.ref == ref or model is None or model.ohms is None or model.ohms[0] <= 0:
                    continue
                far = next(n for p, n in self.net.parts[node.ref].pins.items() if p != node.pin)
                if far in self.zero:
                    bottom = (node.ref, model.ohms)
                else:
                    top = (node.ref, model.ohms)
            if top and bottom:
                return {"pin": pin, "tap": tap, "top": top, "bottom": bottom, "ref": pin["volts"]}
        return None


# ---------------------------------------------------------------- the checks


def num(x: float) -> str:
    return f"{x:.4g}"


def limit_up(amps: float) -> float:
    """A current rounded up to 2 digits: a limit set under the loads stops a board that is sound."""
    if amps <= 0:
        return 0.0
    step = 10.0 ** (math.floor(math.log10(amps)) - 1)
    return float(f"{math.ceil(amps / step - 1e-6) * step:.2g}")


def deck_bounds(name: str, decks: list[dict]) -> list[dict]:
    """Each deck's bound on the net's voltage to ground."""
    out = []
    for deck in decks:
        for measure, bound in deck["bounds"].items():
            got = deck["measures"].get(measure) or {}
            nodes = got.get("nodes") or []
            to_ground = len(nodes) == 1 or (len(nodes) == 2 and nodes[1] in measureplan.GROUND)
            if got.get("quantity") != "voltage" or got.get("unit") != "V" or not to_ground:
                continue
            if nodes[0] != measureplan._norm(name):
                continue
            steady = got["analysis"] == "op" and not got["conditions"]
            out.append(
                {
                    "deck": deck["name"],
                    "measure": measure,
                    "min": bound.get("min"),
                    "max": bound.get("max"),
                    "steady": steady,
                    "source": bound.get("source", ""),
                }
            )
    return out


def expected(tree: Tree, rail: dict, decks: list[dict]) -> dict:
    """The span a rail's reading must fall in and where it comes from: what ratings.json states, the
    regulator's own output, the net the rail is fed from, else a deck's bound on its steady voltage."""
    name, ref = rail["net"], rail["by"]
    held = tree.spans.held.get(name)
    bounds = deck_bounds(name, decks)
    own = tree.output(rail) if rail["kind"] == "regulated" and name in tree.project.nets else None
    held = own or held  # ratings.json states what a source off the board holds there, and that one is off
    if held is not None and held != (0.0, 0.0):
        if name in tree.project.nets and own is None:
            why = f"ratings.json: {tree.texts.get(name, 'stated')}"
        elif rail["kind"] == "regulated":
            facts, pin = tree.of[ref], rail["pin"]
            why = f"{ref} pin {pin['name']} at {num(pin['volts'][0])} to {num(pin['volts'][1])} V"
            got = tree.divider(ref) if pin["role"] == "feedback" else None
            why += f", {got['top'][0]} over {got['bottom'][0]} [{ratings.DIVIDER_NOTE}]" if got else ""
            why += f" [{facts.source}, {ratings._p(pin['page'])}]"
        else:
            why = f"what holds {rail.get('from') or rail.get('in')}, less the drop of the parts between"
        return {"min": held[0], "max": held[1], "source": why, "decks": bounds}
    steady = next((b for b in bounds if b["steady"]), None)
    if steady:
        why = f"sim/{steady['deck']}.expect.json, {steady['measure']}: {steady['source']}"
        return {"min": steady["min"], "max": steady["max"], "source": why, "decks": bounds}
    why = "a part whose drop no facts hold stands before it" if rail["kind"] in ("fed", "switched") else ""
    return {"min": None, "max": None, "source": why or "no source holds it", "decks": bounds}


def _coils(tree: Tree, ref: str) -> list[str]:
    nets = {tree.at(ref, p) for p in tree.pins(ref, "switched")}
    found = {n.ref for name in nets for n in tree.net.nets[name]}
    return sorted((r for r in found if r in tree.of and tree.of[r].kind == "inductor"), key=_natural)


def wrong_readings(tree: Tree, rail: dict, where) -> list[dict]:
    """What each wrong reading most likely means, from the circuit's structure, the likeliest first.
    where(net): the words that name the net's pad to probe."""
    name, ref, out = rail["net"], rail["by"], []

    def say(reading: str, means: str) -> None:
        out.append({"reading": reading, "means": means})

    if rail["kind"] == "supply":
        say("0 V, and the supply is in current limit", f"{name} is shorted to 0 V: power off, find the short")
        say("0 V, and the supply shows its voltage", "the lead or the connector is open")
        say("under 0 V", "the 2 leads are swapped: power off at once")
        return out
    if rail["kind"] == "fed":
        parts = ", ".join(rail["path"]) or "the wire"
        say(
            "0 V",
            f"{parts} is open or not soldered, between {rail['from']} ({where(rail['from'])}) and {name}",
        )
        say("low, and the supply is in current limit", f"{name} is shorted or overloaded: power off")
        return out
    if rail.get("in"):
        say("0 V", f"{ref} has no input: read {rail['in']} at {where(rail['in'])}")
    for en in rail["enables"]:
        off = "low" if en["on"] == "high" else "high"
        say(
            "0 V",
            f"{en['pin']} is {off}, which turns {ref} off: read {en['net']} at {where(en['net'])}; "
            f"{en['how']}",
        )
    coils = _coils(tree, ref)
    if coils:
        say("0 V", f"{', '.join(coils)} is open or not soldered, between {ref}'s switch pin and {name}")
    say("0 V or low, and the supply is in current limit", f"{name} is shorted or overloaded: power off")
    got = tree.divider(ref) if rail["kind"] == "regulated" and rail["pin"]["role"] == "feedback" else None
    if got:
        (top, t), (bottom, b), (low, high) = got["top"], got["bottom"], got["ref"]
        note = ratings.DIVIDER_NOTE
        if low > 0:
            say(
                f"about {num(low)} to {num(high)} V, the reference itself",
                f"{bottom} is open or {top} is shorted: the output is the reference [{note}]",
            )
        swapped = [v * (1 + r) for v in (low, high) for r in (b[0] / t[1], b[1] / t[0])]
        held = tree.spans.held.get(name, (0.0, 0.0))
        if min(swapped) > held[1] + EPS or max(swapped) < held[0] - EPS:
            say(
                f"{num(min(swapped))} to {num(max(swapped))} V",
                f"{top} and {bottom} are fitted in each other's place [{note}]",
            )
        say(
            f"high, up to {rail.get('in') or 'its input'}",
            f"feedback open: {top} is open, {bottom} is shorted, or {ref} pin {got['pin']['numbers'][0]} "
            f"({got['pin']['name']}) is not soldered. {ref} no longer reads {name} and drives it up: "
            "power off",
        )
    elif rail["kind"] == "regulated":
        ground = next((p for p in tree.pins(ref, "ground")), None)
        pin = f", its pin {ground['numbers'][0]} ({ground['name']}) is open" if ground else ""
        say("high", f"{ref} is the wrong part{pin}, or its input and its output are bridged: power off")
    return out


def good_checks(tree: Tree, order: list[str], where_pad) -> dict[str, list[dict]]:
    """Each regulator's power-good pin with a pull-up: read after the later of its rail and the rail the
    pull-up stands on. rail -> its checks."""
    out: dict[str, list[dict]] = {}
    for name in order:
        rail = tree.rails[name]
        if rail["kind"] != "regulated":
            continue
        for pin in tree.pins(rail["by"], "open_drain"):
            if not GOOD_RE.fullmatch(re.sub(r"[~{}]", "", pin["name"])):
                continue
            net = tree.at(rail["by"], pin)
            for node in tree.net.nets[net]:
                model = tree.models.get(node.ref)
                if model is None or model.ohms is None:
                    continue
                far = next((n for p, n in tree.net.parts[node.ref].pins.items() if p != node.pin), net)
                got = None if far in tree.zero else tree.source_of(far, set(tree.rails))
                held = tree.spans.held.get(got[0]) if got else None
                if held is None:
                    continue
                probe, why = where_pad(net)
                at = max(name, got[0], key=order.index)
                on = [r for r in order for e in tree.rails[r]["enables"] if e["net"] == net and r != name]
                out.setdefault(at, []).append(
                    {
                        "net": net,
                        "pin": f"{rail['by']} pin {pin['numbers'][0]} ({pin['name']})",
                        "probe": probe,
                        "why": why,
                        "min": None,
                        "max": held[1],
                        "expect": f"near {got[0]}, which {node.ref} pulls it up to",
                        "low": f"{rail['by']} holds {name} out of its range, or {node.ref} is open"
                        + (f"; {', '.join(on)} stays off with it" if on else ""),
                    }
                )
                break
    return out


def plan(tree: Tree, board: dict[str, list[dict]], decks: list[dict]) -> dict:
    """The whole checklist as data: what is written to checklist.json."""
    order = tree.order()
    unreachable: list[str] = []

    def pad(name: str) -> tuple[dict | None, str]:
        return probe_at(name, board)

    def where(name: str) -> str:
        probe, why = pad(name)
        return f"{probe['ref']} pad {probe['pad']}" if probe else why

    grounds = [(pad(z)[0], z) for z in tree.zero]
    grounds = [(p, z) for p, z in grounds if p]
    ground = min(
        grounds,
        key=lambda g: (not g[0]["test_point"], not re.match(r"J|P", g[0]["ref"]), -g[0]["size"], g[1]),
        default=(None, ""),
    )
    if ground[0] is None:
        unreachable.append(
            "0 V: ratings.json states no net at 0 V that has " + NOT_PROBED.removeprefix("no ")
        )
    good = good_checks(tree, order, pad)
    # the step a rail rises in: the last supply it needs, or the last thing it waits for
    level: dict[str, tuple[int, str]] = {}
    waits = [n for n in order if tree.rails[n]["waits"]]
    for name in order:
        rail = tree.rails[name]
        if rail["kind"] == "supply":
            level[name] = (tree.supplies.index(name), "")
            continue
        level[name] = max((level[a] for a in rail["after"] if a in level), default=(0, ""))
        if rail["waits"]:
            level[name] = (len(tree.supplies) + waits.index(name), name)
    steps, on, up = [], set(), []
    for key in sorted(set(level.values())):
        names = [n for n in order if level[n] == key]
        on |= {tree.rails[n]["by"] for n in names if tree.rails[n]["by"]}
        up += [n for n in names if tree.rails[n]["kind"] == "supply"]
        limits = []
        for supply in up:
            total, unknown = tree.load(supply, on)
            own, _ = tree.load(supply, on, plugged=False)
            limits.append(
                {
                    "supply": supply,
                    "loads_amps": total,
                    "limit_amps": limit_up(total) if total > 0 and not unknown else None,
                    "own_amps": own,
                    "unknown": unknown,
                }
            )
            if unknown or total <= 0:
                why = unknown[0] if unknown else "ratings.json and the facts state no load on it"
                tree.not_planned.append(f"{supply}: no current limit is worked out for the supply: {why}")
        checks = []
        for name in names:
            rail = tree.rails[name]
            probe, why = pad(name)
            if probe is None:
                made = f" ({rail['by']})" if rail["by"] else ""
                unreachable.append(f"rail {name}{made}: {why}")
            said = expected(tree, rail, decks)
            if said["min"] is None and said["max"] is None:
                tree.not_planned.append(f"{name}: no span to hold its reading to: {said['source']}")
            load = tree.load(name, on)
            checks.append(
                {
                    "rail": name,
                    "kind": rail["kind"],
                    "by": rail["by"],
                    "through": rail["path"],
                    "enables": rail["enables"],
                    "probe": probe,
                    "why": why,
                    **said,
                    "stop_above": tree.stop_above(name),
                    "load_amps": load[0],
                    "load_unknown": load[1],
                    "wrong": wrong_readings(tree, rail, where),
                    "power_good": good.get(name, []),
                }
            )
        supply = next((n for n in names if tree.rails[n]["kind"] == "supply"), None)
        step = {"rails": checks, "limits": limits, "supply": None, "turn_on": None}
        if supply:
            low, high = tree.project.nets[supply]
            step["supply"] = {
                "net": supply,
                "at": tree.connectors(supply) or [where(supply)],
                "min": low,
                "max": high,
                "set": round((low + high) / 2, 4) if low * high > 0 else None,
                "source": tree.texts.get(supply, ""),
            }
            if step["supply"]["set"] is None:
                tree.not_planned.append(
                    f"{supply}: ratings.json states it from {num(low)} to {num(high)} V, which names no "
                    "voltage to set the supply to"
                )
        elif key[1]:
            step["turn_on"] = tree.rails[key[1]]["waits"]
        steps.append(step)
    if not tree.supplies:
        tree.not_planned.append(
            "no supply: ratings.json states no net that a connector brings in and a part takes current from"
        )
    # a source that also stands on a rail the board makes (a cell on its charger) is left off
    apart = [
        {"net": n, "at": tree.connectors(n)}
        for n in order
        if tree.rails[n]["kind"] == "regulated" and n in tree.project.nets and tree.connectors(n)
    ]
    before = [{"net": n, "probe": pad(n)[0]} for n in order]
    return {
        "ground": {"net": ground[1], "probe": ground[0]} if ground[0] else None,
        "leave_off": apart,
        "before": before,
        "steps": steps,
        "unreachable": list(dict.fromkeys(unreachable)),
        "not_planned": list(dict.fromkeys(tree.not_planned)),
        "notes": list(dict.fromkeys(tree.notes)),
    }


def verdict(found: dict) -> str:
    if found["unreachable"]:
        return f"BRING-UP NOT READY ({len(found['unreachable'])} not reachable)"
    left = len(found["not_planned"])
    return f"BRING-UP READY, {left} NOT PLANNED" if left else "BRING-UP READY"


# ---------------------------------------------------------------- the page


def _pad(probe: dict | None, why: str = "") -> str:
    if probe is None:
        return f"**none**: {why}" if why else "**none**"
    kind = "test point " if probe["test_point"] else ""
    x, y = (num(v) for v in probe["at"])
    return f"{kind}{probe['ref']} pad {probe['pad']}, {probe['side']}, ({x}, {y})"


def _span(low: float | None, high: float | None) -> str:
    if low is None and high is None:
        return "not known"
    if low is None or high is None:
        return f"at most {num(high)} V" if low is None else f"at least {num(low)} V"
    return f"{num(low)} to {num(high)} V"


def _cell(text: str) -> str:
    return text.replace("|", "\\|").replace("\n", " ")


def _row(*cells: str) -> str:
    return "| " + " | ".join(_cell(c) for c in cells) + " |"


def markdown(name: str, found: dict) -> str:
    ground = found["ground"]
    out = [
        f"# First power-on: {name}",
        "",
        f"{verdict(found)}. Written by `workcenter bringup`. Do not edit: change the design, its facts or",
        "`ratings.json`, and run the command again. Places are in mm, as KiCad's board editor shows them.",
        "",
        "You need a bench supply with a current limit and a DC voltmeter. Do the steps in order. Do not go",
        "on past a reading outside its span. Write each reading in its last column.",
        "",
        "## Stop",
        "",
        "Turn the supply off at once when:",
        "",
        "- the supply goes into current limit and stays there,",
        "- a reading is above its row's `Stop above`,",
        "- a reading is under 0 V where the span is above it,",
        "- a part smokes, smells or is too hot to touch.",
        "",
        "## Step 0: the board without power",
        "",
        "1. Check the direction of each part with a polarity against the assembly drawing.",
    ]
    out.append("2. Unplug every connector but the one a step names.")
    n = 3
    for apart in found["leave_off"]:
        out.append(
            f"{n}. Leave the source of {apart['net']} off: {', '.join(apart['at'])}. The board makes that "
            "rail."
        )
        n += 1
    black = f"{_pad(ground['probe'])} ({ground['net']})" if ground else "**none**"
    out += [
        f"{n}. Put the meter's black lead on {black}. It stays there for every reading.",
        f"{n + 1}. Measure the resistance of each rail. A reading that stays near 0 ohm is a short: stop, "
        "find it.",
        "",
        "| Rail | Red lead | Reading (ohm) | Short? |",
        "|---|---|---|---|",
    ]
    out += [f"| {_cell(b['net'])} | {_cell(_pad(b['probe']))} |  |  |" for b in found["before"]]
    for i, step in enumerate(found["steps"], 1):
        supply = step["supply"]
        title = (
            f"power {supply['net']}" if supply else "turn on " + ", ".join(r["rail"] for r in step["rails"])
        )
        out += ["", f"## Step {i}: {title}", ""]
        n = 1
        if supply:
            span = _span(supply["min"], supply["max"])
            put = (
                f"{num(supply['set'])} V, the middle of {span}"
                if supply["set"] is not None
                else f"{span}: not 1 voltage"
            )
            out += [
                f"{n}. With its output off, set the supply to {put} ({supply['source']}).",
            ]
            n += 1
        for lim in step["limits"]:
            if lim["limit_amps"] is not None:
                most, loads, own = (ratings.si(lim[k], "A") for k in ("limit_amps", "loads_amps", "own_amps"))
                out.append(
                    f"{n}. Set the current limit of the supply on {lim['supply']} to {most}. "
                    f"The stated loads take {loads} at the most. "
                    f"With nothing plugged in, the parts' stated supply currents come to {own}. "
                    "A supply that cannot be set so low goes to the least it can. "
                    "It may show its limit for a moment while the board's capacitors charge."
                )
            else:
                why = lim["unknown"][0] if lim["unknown"] else "no load on it is stated"
                known = (
                    f"at least {ratings.si(lim['loads_amps'], 'A')}, and " if lim["loads_amps"] > 0 else ""
                )
                out.append(f"{n}. **No current limit is worked out for {lim['supply']}**: {known}{why}.")
            n += 1
        if supply:
            out.append(
                f"{n}. Connect the supply's plus to {', '.join(supply['at'])} ({supply['net']}) and its "
                f"minus to {ground['net'] if ground else '0 V'}. Turn it on."
            )
            n += 1
        elif step["turn_on"]:
            out.append(f"{n}. Turn it on: {step['turn_on']}.")
            n += 1
        out += [
            f"{n}. Read each rail, top to bottom: a rail needs the ones above it.",
            "",
            "| Rail | Made by | Red lead | Expect | Stop above | Source | Reading | Inside? |",
            "|---|---|---|---|---|---|---|---|",
        ]
        for r in step["rails"]:
            by = r["by"] or {"supply": "the bench supply"}.get(r["kind"], ", ".join(r["through"]))
            stop = r["stop_above"]
            most = f"{num(stop['volts'])} V: {stop['why']}" if stop else "not stated"
            span = _span(r["min"], r["max"])
            out.append(_row(r["rail"], by, _pad(r["probe"], r["why"]), span, most, r["source"], "", ""))
            for g in r["power_good"]:
                most = f"{num(g['max'])} V: the rail it is pulled to"
                probe = _pad(g["probe"], g["why"])
                made = f"{g['pin']}, power good"
                out.append(_row(g["net"], made, probe, g["expect"], most, "the schematic", "", ""))
        bounds = [(r["rail"], b) for r in step["rails"] for b in r["decks"]]
        if bounds:
            out += [
                "",
                "A deck holds these rails too. Read a bound that is not steady with an oscilloscope.",
                "",
            ]
            for rail, b in bounds:
                steady = "" if b["steady"] else ", not steady"
                at = f"sim/{b['deck']}.cir, {b['measure']}: {b['source']}"
                out.append(f"- {rail}: {_span(b['min'], b['max'])}{steady} ({at})")
        out += ["", "| Rail | A wrong reading | Most likely |", "|---|---|---|"]
        for r in step["rails"]:
            out += [
                f"| {_cell(r['rail'])} | {_cell(w['reading'])} | {_cell(w['means'])} |" for w in r["wrong"]
            ]
            out += [f"| {_cell(g['net'])} | low | {_cell(g['low'])} |" for g in r["power_good"]]
    for title, key in (("Not reachable", "unreachable"), ("Not planned", "not_planned"), ("Notes", "notes")):
        if found[key]:
            out += ["", f"## {title}", ""] + [f"- {line}" for line in found[key]]
    return "\n".join(out) + "\n"


# ---------------------------------------------------------------- the command


def read_decks(project, cli) -> list[dict]:
    folder, out = project.dir / "sim", []
    for deck in sorted(folder.glob("*.cir")) if folder.is_dir() else []:
        bounds, _ = cli.read_expect(folder / f"{deck.stem}.expect.json")
        text = deck.read_text(encoding="utf-8", errors="replace")
        out.append({"name": deck.stem, "bounds": bounds, "measures": measureplan.measures(text)})
    return out


def build(project, out, parts: list, cli) -> dict:
    """The checklist's data for a project with a schematic, a board and a ratings.json. Raises ValueError
    (ratings.Refusal) for a file `ratings` refuses, and FileNotFoundError with no kicad-cli."""
    folder = out / FOLDER
    folder.mkdir(parents=True, exist_ok=True)
    net, stderr = ratings.export_netlist(project, folder, cli)
    if net is None:
        raise ratings.Refusal(f"kicad-cli wrote no netlist: {stderr}")
    stated = project.dir / "ratings.json"
    asked = ratings.read_project(stated, net)
    packs = cli.SRC_DIR / "rules" / "ratings"
    pack = ratings.read_pack(ratings.find_pack(asked.pack, project.dir, packs))
    library = ratings.find_facts(project.dir)
    facts = ratings.read_facts(library) if library else []
    mpns = ratings.part_numbers(net, ratings.parts_rows(parts, cli))
    worked = ratings.judge(net, mpns, facts, asked, pack).worked
    texts = {
        n: v.get("source", "") for n, v in json.loads(stated.read_text(encoding="utf-8"))["nets"].items()
    }
    root = cli.fabfiles().kicadgen().parse(project.pcb.read_text(encoding="utf-8"))
    return plan(Tree(net, asked, worked, texts), board_pads(root), read_decks(project, cli))


def cannot(project) -> str:
    """What a project lacks for a checklist, or ""."""
    if not project.sch or not project.pcb:
        return f"no {'board' if project.sch else 'schematic'} in {project.dir}"
    if not (project.dir / "ratings.json").is_file():
        return f"no ratings.json beside the schematic: `workcenter ratings {project.dir} --init` writes one"
    return ""


def own_parts(project) -> list:
    path = project.dir / "parts.csv"
    return [path] if path.is_file() else []


def gate(project, out, strict: bool, cli):
    """What `gates` adds after its last gate: a Result when a rail of the board has no pad to measure it
    at, a failure with --strict and a warning without; None when each has one, and for a project
    `bringup` cannot read, whose own fault `ratings` names."""
    if cannot(project):
        return None
    try:
        found = build(project, out, own_parts(project), cli)
    except (ValueError, OSError):
        return None
    lines = found["unreachable"]
    if not lines:
        return None
    many = "1 rail has" if len(lines) == 1 else f"{len(lines)} rails have"
    details = {"failures" if strict else "warnings": lines}
    return cli.Result("bringup", "fail" if strict else "pass", f"{many} no pad to measure at", details)


def cmd_bringup(args, cli) -> int:
    project = cli.find_project(args.project)
    lacks = cannot(project)
    if lacks:
        print(f"SKIP   bringup    {lacks}")
        return cli.EXIT_SKIP
    out = cli.out_dir_for(project, args.out)
    try:
        found = build(project, out, own_parts(project), cli)
    except FileNotFoundError as exc:
        print(f"SKIP   bringup    engine missing: {exc.filename}")
        return cli.EXIT_SKIP
    except ValueError as exc:
        print(f"FAIL   bringup    a file is not as the command reads it: {exc}")
        return cli.EXIT_FAIL
    said = verdict(found)
    folder = out / FOLDER
    data = {"project": project.name, "verdict": said, **found}
    text = json.dumps(data, indent=2, ensure_ascii=False) + "\n"
    (folder / "checklist.json").write_text(text, encoding="utf-8")
    (folder / "checklist.md").write_text(markdown(project.name, found), encoding="utf-8")
    if getattr(args, "json", False):
        print(text, end="")
    else:
        for i, step in enumerate(found["steps"], 1):
            for lim in step["limits"]:
                amps = (
                    ratings.si(lim["limit_amps"], "A") if lim["limit_amps"] is not None else "not worked out"
                )
                print(f"STEP {i} supply {lim['supply']}: current limit {amps}")
            for r in step["rails"]:
                probe = f"{r['probe']['ref']} pad {r['probe']['pad']}" if r["probe"] else "no pad"
                print(f"STEP {i} read {r['rail']} at {probe}: {_span(r['min'], r['max'])}")
        for line in found["unreachable"]:
            print(f"FAIL   {line}")
        for line in found["not_planned"]:
            print(f"NOT PLANNED {line}")
        print(f"{said}: {project.name}  checklist {folder / 'checklist.md'}")
    red = found["unreachable"] or (args.strict and found["not_planned"])
    return cli.EXIT_FAIL if red else cli.EXIT_PASS


def register(sub, cli) -> None:
    """Add `bringup` to Via's parser; it sets `run` to its handler."""
    p = sub.add_parser(
        "bringup",
        help="write the first power-on checklist of a built board: the order its rails rise in, the bench "
        "supply's current limit at each step, the pad to probe each rail at, the span to expect, when to "
        "stop and what a wrong reading means, into <out>/bringup/; exit 1 when a rail has no pad to probe",
    )
    p.add_argument("project", help="project directory or a .kicad_pro/.kicad_sch/.kicad_pcb file")
    p.add_argument("--out", help="output directory (default <project>/build)")
    p.add_argument("--strict", action="store_true", help="what the checklist leaves out fails the run")
    p.set_defaults(run=lambda args: cmd_bringup(args, cli))
