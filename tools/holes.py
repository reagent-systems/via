#!/usr/bin/env python3
"""holes — the copper round each hole of a board that joins no net, and what each mounting hole is for.

KiCad's DRC holds copper off a hole by `min_hole_clearance` alone. It does not know that a screw goes
through a hole, or that the screw's head, a washer or a standoff bears on the board round it: a ground
pour 0.25 mm from an M3 hole's wall passes, and the head of the M3 screw then stands on it with a solder
mask between, which is no insulation. The DRC gate (tools/workcenter) asks this module too:

    every hole      A bare hole, a plated hole on no net and a cutout inside the outline: the least
                    distance from its wall to copper of any net, on every copper layer, the inner planes
                    and the filled pours included, is not under what the project's fab publishes.
    mounting hole   `mounting.json` beside the board says what goes through it and what it is bonded to.
                    One with no entry is `not judged`, a warning that fails with --strict; copper that the
                    least metal of its own screw would stand on fails without it (least_metal). Round one
                    with an entry:
                    outer layer   no copper of another net from the wall out to the edge of the metal that
                                  bears there, the screw pushed against the wall and the hole drilled as
                                  far off as the fab allows: (bearing diameter - screw diameter) / 2 +
                                  the drill's position. The solder mask is not counted as insulation.
                    inner layer   the fab's hole to copper, and the drill's position on top.
                    bond "none"   its pad, if it has one, is on no net and stays under the metal.
                    bond a net    it is plated, with a pad of that net on both faces.

mounting.json:

    {"holes": {
       "H1": {"fastener": "M3", "front": "washer", "back": "standoff", "bond": "none"},
       "H2": {"fastener": "#4", "front": "pan head", "back": "insulated", "bond": "GND"},
       "H3": {"fastener": "M3", "front": {"diameter_mm": 9.0, "source": "<document, page>"},
              "back": "standoff", "bond": "none"},
       "H4": {"fastener": "none", "why": "a tooling hole: no part stays in it"},
       "@112.5,107.5": {"fastener": "M4", "front": "washer", "back": "washer", "bond": "none"}}}

A key is the hole's reference, or `@x,y` (mm, on the board) for a cutout drawn on Edge.Cuts. `front` is the
F.Cu face and `back` the B.Cu face: the widest metal that touches the board there, "insulated" where none
does. The diameters, and each fab's distances, are in rules/holes.json, each with its document.

The distances are read by KiCad's own geometry (tools/kicadchild.py, `holes`), so a pour that is not filled
cannot be measured: it is printed `not judged` and fails with --strict. So is copper nearer than the least
any fab publishes on a board whose own fab publishes no distance. Standard library only.
"""

from __future__ import annotations

import json
import math
import re
from dataclasses import dataclass, field
from pathlib import Path

import kicadchild
import kicadgen
import legend

ROOT = Path(__file__).resolve().parent.parent
PACK = ROOT / "rules" / "holes.json"
PROJECT_FILE = "mounting.json"
OTHER_KEYS = ("barriers", "bodies")  # of the file, for tools/isolation.py
OUTER = ("F.Cu", "B.Cu")
FACES = {"F.Cu": "front", "B.Cu": "back"}
BEARINGS = ("pan head", "socket head", "washer", "standoff")
INSULATED = "insulated"
NONE = "none"
# KiCad draws an arc as chords and a fill stops at them: copper filled to 0.25 mm measures 0.2505 mm, and
# a rule area's side can stand as much inside. A distance short by less than this is not a failure.
SLACK = 0.001
REACH = 1.0  # how far past the greatest limit a distance is still measured, mm
KEYS = {"fastener", "front", "back", "bond", "why"}
NAME_RE = re.compile(r"mounting[ _-]?hole", re.IGNORECASE)
REF_RE = re.compile(r"(M?H|HOLE|MTG)\d+$", re.IGNORECASE)
CUTOUT_RE = re.compile(r"@\s*(-?[\d.]+)\s*,\s*(-?[\d.]+)$")


class Refusal(ValueError):
    """mounting.json, or an entry of it, that says no hole's fastener: 1 line that names the place."""


# ---------------------------------------------------------------- the table


def read_pack(path: Path = PACK) -> dict:
    return json.loads(path.read_text(encoding="utf-8"))


def said(value: float) -> str:
    """A distance for a reader, in mm."""
    return f"{value:.3f}"


@dataclass
class Limit:
    mm: float
    why: str
    known: bool = True  # False: the board's own fab publishes none, and this is another's


def _published(row: dict, kind: str, side: str, layers: int) -> float | None:
    """What a fab's row gives for a hole of `kind` on an outer or inner layer of a board of `layers`."""
    cell = row.get("cutout") if kind == "cutout" else row.get(f"{side}_{kind}") or row.get(f"{side}_any")
    if cell is None:
        return None
    if "by_layers" in cell:
        steps = {int(n): mm for n, mm in cell["by_layers"].items()}
        return steps[max([n for n in steps if n <= layers], default=min(steps))]
    return cell["mm"]


@dataclass
class Fab:
    """The fab a board is held to: its own published distances, and for each it does not publish the
    least of the fabs that do, named as such: copper under that one is not judged, not a failure."""

    name: str | None  # a row of rules/holes.json, a rule file of the project's own, or None
    own: dict[str, float] = field(default_factory=dict)  # layer -> hole clearance of a project's own file
    text: str = ""  # that file's rules
    pack: dict = field(default_factory=read_pack)

    @property
    def label(self) -> str:
        return f"fab {self.name}" if self.name else "no fab named"

    def _rows(self) -> dict[str, dict]:
        fabs = self.pack["fabs"]
        return {self.name: fabs[self.name]} if self.name in fabs else {}

    def copper(self, kind: str, layer: str, layers: int) -> Limit:
        """The least copper to the wall of a hole of `kind` (bare, plated, cutout) on `layer`."""
        side = "outer" if layer in OUTER else "inner"
        if kind != "cutout" and self.own.get(layer):
            return Limit(self.own[layer], f"hole to copper, {self.name}")
        for name, row in self._rows().items():
            mm = _published(row, kind, side, layers)
            if mm is not None:
                return Limit(mm, f"hole to copper, {name}")
        found = {n: _published(r, kind, side, layers) for n, r in self.pack["fabs"].items()}
        name, mm = min(((n, v) for n, v in found.items() if v is not None), key=lambda nv: nv[1])
        tail = f"; {self.name} publishes none" if self.name else ""
        return Limit(mm, f"hole to copper, the least a fab publishes, {name}{tail}", not self.name)

    def edge(self, layer: str, layers: int) -> Limit:
        """The least copper to the board's own edge on `layer`. The generator keeps it (kicadgen.pullbacks,
        edge_room) and the gate asks it (tools/isolation.py judge_edge)."""
        if self.text:  # a rule file of the project's own
            mm = kicadgen.fab_minimums(self.text).get("min_copper_edge_clearance")
            if mm:
                return Limit(mm, f"copper to the board's edge, {self.name}")
        limit = self.copper("cutout", layer, layers)
        return Limit(limit.mm, limit.why.replace("hole to copper", "copper to the board's edge"), limit.known)

    def position(self) -> Limit:
        """How far off its place the fab's drill may be."""
        for name, row in self._rows().items():
            if "position" in row:
                return Limit(row["position"]["mm"], f"drill position, {name}")
        name, mm = min(
            ((n, r["position"]["mm"]) for n, r in self.pack["fabs"].items() if "position" in r),
            key=lambda nv: nv[1],
        )
        tail = f"; {self.name} publishes none" if self.name else ""
        return Limit(mm, f"drill position, the least a fab publishes, {name}{tail}")

    def inner(self, kind: str, layer: str, layers: int) -> Limit:
        """A mounting hole's copper on an inner layer: the fab's distance and its drill's position. With no
        fab named, the least sum of 1 fab: 1 fab's distance with another's drill is no fab's board."""
        if self.name is None:
            sums = {}
            for name, row in self.pack["fabs"].items():
                mm = _published(row, kind, "inner", layers)
                if mm is not None and "position" in row:
                    sums[name] = (mm, row["position"]["mm"])
            name = min(sums, key=lambda n: sum(sums[n]))
            mm, off = sums[name]
            return Limit(
                mm + off,
                f"{mm:g} hole to copper + {off:g} drill position, the least a fab publishes, {name}",
            )
        a, b = self.copper(kind, layer, layers), self.position()
        return Limit(a.mm + b.mm, f"{a.mm:g} {a.why} + {b.mm:g} {b.why}", a.known)


def fab_of(name: str | None, copper: list[str]) -> Fab:
    """The fab by its rule set's name or its path (legend.fab_named, `drc --fab`): a set of the project's
    own, which rules/holes.json does not hold, gives the hole clearances written in it."""
    if not name:
        return Fab(None)
    path = kicadgen.fab_rules(name)
    fab = Fab(path.stem)
    if path.stem not in fab.pack["fabs"]:
        text = fab.text = path.read_text(encoding="utf-8")
        board = kicadgen.fab_minimums(text).get("min_hole_clearance", 0.0)
        fab.own = {layer: board for layer in copper if board}
        for layers, mm in kicadgen.fab_layer_minimums(text, "hole_clearance", copper):
            for layer in layers:
                fab.own[layer] = max(fab.own.get(layer, 0.0), mm)
    return fab


# ---------------------------------------------------------------- mounting.json


@dataclass
class Entry:
    """What goes through 1 hole, as mounting.json says it."""

    fastener: str  # a row of rules/holes.json, or none
    front: str = INSULATED
    back: str = INSULATED
    bond: str = NONE
    why: str = ""
    screw: float = 0.0
    bearing: dict[str, float] = field(default_factory=dict)  # F.Cu, B.Cu -> diameter, where metal bears

    @property
    def text(self) -> str:
        if self.fastener == NONE:
            return f"no fastener ({self.why})"
        return f"{self.fastener}, {self.front} on the front, {self.back} on the back, bond {self.bond}"


def _bearing(where: str, key: str, value, fastener: str, sizes: dict) -> tuple[str, float | None]:
    """The metal on 1 face, as (its name, its greatest diameter; None for none)."""
    if value == INSULATED:
        return INSULATED, None
    if isinstance(value, dict):
        mm, source = value.get("diameter_mm"), value.get("source")
        if isinstance(mm, bool) or not isinstance(mm, int | float) or not mm > sizes["screw"]:
            raise Refusal(
                f"{where}: {key}: diameter_mm is a number over the screw's {sizes['screw']:g} mm, not {mm!r}"
            )
        if not isinstance(source, str) or not source.strip():
            raise Refusal(
                f"{where}: {key}: a diameter_mm of your own needs `source`: the document and its page"
            )
        return f"metal of {mm:g} mm", float(mm)
    if value not in BEARINGS:
        raise Refusal(
            f"{where}: {key} is {value!r}; write {', '.join(BEARINGS)}, {INSULATED}, or "
            '{"diameter_mm": <mm>, "source": "<document, page>"}'
        )
    if value == "standoff":
        flats = sizes.get("standoff_hex")
        mm = flats / math.cos(math.radians(30)) if flats else None
    else:
        mm = sizes.get(value)
    if mm is None:
        raise Refusal(
            f"{where}: rules/holes.json holds no {value} for {fastener}; write {key} as "
            '{"diameter_mm": <mm>, "source": "<document, page>"}'
        )
    return value, mm


def read_entry(where: str, data, pack: dict | None = None) -> Entry:
    """1 entry of mounting.json, or a Refusal that names what to write."""
    pack = pack or read_pack()
    if not isinstance(data, dict):
        raise Refusal(f"{where}: an entry is an object with fastener, front, back and bond")
    unknown = sorted(set(data) - KEYS)
    if unknown:
        raise Refusal(f"{where}: no key {', '.join(unknown)}; the keys are {', '.join(sorted(KEYS))}")
    fastener = data.get("fastener")
    if fastener == NONE:
        why = data.get("why")
        if not isinstance(why, str) or not why.strip():
            raise Refusal(f'{where}: a hole with "fastener": "none" says `why`: what the hole is for')
        if set(data) - {"fastener", "why"}:
            raise Refusal(f'{where}: a hole with "fastener": "none" has `why` and no other key')
        return Entry(NONE, why=why.strip())
    if fastener not in pack["fasteners"]:
        raise Refusal(
            f"{where}: fastener is {fastener!r}; rules/holes.json holds {', '.join(pack['fasteners'])} "
            '(or "none" with `why`)'
        )
    sizes = pack["fasteners"][fastener]
    missing = [k for k in ("front", "back", "bond") if k not in data]
    if missing:
        raise Refusal(f"{where}: says no {', '.join(missing)}")
    bond = data["bond"]
    if not isinstance(bond, str) or not bond.strip():
        raise Refusal(f'{where}: bond is "none" or the name of a net, not {bond!r}')
    front, f_mm = _bearing(where, "front", data["front"], fastener, sizes)
    back, b_mm = _bearing(where, "back", data["back"], fastener, sizes)
    bearing = {ly: mm for ly, mm in (("F.Cu", f_mm), ("B.Cu", b_mm)) if mm is not None}
    return Entry(fastener, front, back, bond.strip(), str(data.get("why", "")), sizes["screw"], bearing)


def read_project(folder: Path, pack: dict | None = None) -> tuple[dict[str, Entry], list[str]]:
    """The project's mounting.json: its entries, and 1 line for each that cannot be read."""
    path = folder / PROJECT_FILE
    if not path.is_file():
        return {}, []
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        return {}, [f"{PROJECT_FILE}: {exc}"]
    if not isinstance(data, dict) or not data or not isinstance(data.get("holes", {}), dict):
        return {}, [f'{PROJECT_FILE}: the file is {{"holes": {{"<reference>": {{...}}}}}}']
    if unknown := sorted(set(data) - {"holes", *OTHER_KEYS}):
        return {}, [
            f"{PROJECT_FILE}: no key {', '.join(unknown)}; the keys are holes, {', '.join(OTHER_KEYS)}"
        ]
    entries, bad = {}, []
    for ref, row in data.get("holes", {}).items():
        try:
            entries[ref] = read_entry(f"{PROJECT_FILE} {ref}", row, pack)
        except Refusal as exc:
            bad.append(str(exc))
    return entries, bad


def bare(net: str) -> str:
    """A net's name as a person writes it: KiCad puts a `/` before a local label's."""
    return net.removeprefix("/")


def no_net(net: str) -> bool:
    """KiCad gives a pin nothing is wired to a net of its own, `unconnected-(...)`."""
    return not net or net.startswith("unconnected-(")


def keep_out(entry: Entry, kind: str, layer: str, layers: int, fab: Fab) -> Limit:
    """The least distance from a mounting hole's wall to copper of a net it is not bonded to."""
    limit = fab.copper(kind, layer, layers)
    if entry.fastener == NONE:
        return limit
    if layer not in OUTER:
        return fab.inner(kind, layer, layers)
    if layer in entry.bearing:
        # The drill's width goes out of it: a screw pushed against the wall carries the metal's edge
        # (bearing - screw) / 2 past the wall whatever the hole's size, along a slot too.
        off = fab.position()
        mm = (entry.bearing[layer] - entry.screw) / 2 + off.mm
        if mm > limit.mm:
            name = entry.front if layer == "F.Cu" else entry.back
            return Limit(
                mm,
                f"a {entry.bearing[layer]:.4g} mm {name} on a {entry.screw:g} mm screw against the wall "
                f"+ {off.mm:g} {off.why}",
            )
    return limit


def least_metal(drill: float, pack: dict) -> Entry | None:
    """What stands in for the entry of a mounting hole that has none: the largest screw of the table that
    passes the hole, under the smallest metal the table gives for it on either face, tied to nothing. Copper
    under that is under any metal the hole's owner could name. None where no screw passes."""
    fits = {name: f["screw"] for name, f in pack["fasteners"].items() if f["screw"] <= drill}
    if not fits:
        return None
    name = max(fits, key=lambda n: fits[n])
    sizes = pack["fasteners"][name]
    # A standoff's row is there only where a maker gives one.
    kinds = [b for b in BEARINGS if ("standoff_hex" if b == "standoff" else b) in sizes]
    metal, mm = min((_bearing(name, "front", b, name, sizes) for b in kinds), key=lambda found: found[1])
    return Entry(name, metal, metal, screw=sizes["screw"], bearing=dict.fromkeys(OUTER, mm))


# ---------------------------------------------------------------- the board's file


def is_mounting(name: str, ref: str = "", drill: float = 0.0, pack: dict | None = None) -> bool:
    """Whether a footprint is a mounting hole: its name says so, or its reference is H1 or MH1 and its
    hole passes the smallest screw the table holds (a header called H1 has pins of 1 mm)."""
    if NAME_RE.search(name.partition(":")[2] or name):
        return True
    least = min(f["screw"] for f in (pack or read_pack())["fasteners"].values())
    return bool(REF_RE.match(ref)) and drill >= least


def survey(root: list) -> dict:
    """What a parsed .kicad_pcb asks of this module: the references of its mounting holes, every
    reference, and whether it has a hole to judge at all (no KiCad is started for a board that has none)."""
    pack = read_pack()
    mounting, refs, any_hole = [], set(), False
    for fp in kicadgen.children(root, "footprint"):
        ref = next(
            (
                str(kicadgen.atoms(p)[1])
                for p in kicadgen.children(fp, "property")
                if kicadgen.atoms(p)[0] == "Reference"
            ),
            "",
        )
        refs.add(ref)
        widest = 0.0
        for pad in kicadgen.children(fp, "pad"):
            drill = kicadgen.child(pad, "drill")
            if drill is None:
                continue
            sizes = [float(a) for a in kicadgen.atoms(drill) if a != "oval"]
            widest = max(widest, min(sizes, default=0.0))
            net = kicadgen.child(pad, "net")
            if pad[2] == "np_thru_hole" or net is None or not str(kicadgen.atoms(net)[-1]):
                any_hole = True
        if is_mounting(str(fp[1]), ref, widest, pack):
            mounting.append(ref)
        any_hole = any_hole or any(_on_edge(n) for n in fp[1:])
    for via in kicadgen.children(root, "via"):
        net = kicadgen.child(via, "net")
        if net is None or str(kicadgen.atoms(net)[-1]) in ("", "0"):
            any_hole = True
    # 1 closed outline of lines and arcs is the board; a shape closed by itself beside it is a cutout.
    edges = [n for n in root[1:] if _on_edge(n)]
    closed = sum(n[0] in ("gr_rect", "gr_circle", "gr_poly", "gr_curve") for n in edges)
    loose = [n for n in edges if n[0] in ("gr_line", "gr_arc")]
    any_hole = any_hole or closed + bool(loose) > 1 or _loops(loose) > 1
    return {"mounting": mounting, "refs": refs, "any": any_hole or bool(mounting)}


def _on_edge(node) -> bool:
    if not isinstance(node, list):
        return False
    layer = kicadgen.child(node, "layer")
    return layer is not None and str(kicadgen.atoms(layer)[0]) == "Edge.Cuts"


def _loops(lines: list) -> int:
    """How many separate runs the lines and arcs of the edge make, joined where their ends meet."""
    ends = []
    for n in lines:
        pts = [kicadgen.atoms(kicadgen.child(n, k)) for k in ("start", "end")]
        ends.append([(float(p[0]), float(p[1])) for p in pts])
    left, runs = list(range(len(ends))), 0
    while left:
        runs += 1
        todo = [left.pop()]
        while todo:
            here = ends[todo.pop()]
            near = [k for k in left if any(math.dist(a, b) < 0.01 for a in here for b in ends[k])]
            left = [k for k in left if k not in near]
            todo += near
    return runs


# ---------------------------------------------------------------- the judgment


@dataclass
class Judged:
    """1 hole held to its limits."""

    ref: str
    line: str  # the 1 line the gate prints
    failures: list[str]
    # A mounting hole nobody spoke for; copper under another fab's distance where the board's publishes none.
    unjudged: list[str]
    layers: dict[str, dict]  # layer -> {least, net, what, limit, why}
    entry: Entry | None
    record: dict
    joined: str = ""  # the net whose copper may reach the wall


def match_cutouts(entries: dict[str, Entry], found: list[dict]) -> dict[str, str]:
    """The key of mounting.json each cutout answers to, by its place: {the cutout's name: the key}."""
    out = {}
    for key in entries:
        m = CUTOUT_RE.match(key)
        if not m:
            continue
        at = (float(m[1]), float(m[2]))
        near = [h for h in found if h["kind"] == "cutout" and math.dist(at, h["at"]) < 0.05]
        if near:
            out[near[0]["ref"]] = key
    return out


def judge_hole(
    h: dict, entry: Entry | None, mounting: bool, copper: list[str], fab: Fab, reach: float, name: str
) -> Judged:
    """A hole of the child's answer held to its limits, called `name` in its lines."""
    stand_in = least_metal(min(h["drill"]), fab.pack) if mounting and entry is None else None
    size = "x".join(f"{v:g}" for v in dict.fromkeys(h["drill"]))
    fails: list[str] = []
    unjudged: list[str] = []
    layers: dict[str, dict] = {}
    bond = bare(entry.bond) if entry and entry.fastener != NONE and entry.bond != NONE else ""
    # Copper that may reach the wall: the net the entry ties the hole to, or, with no entry, its pad's own.
    joined = bond or ("" if entry or no_net(h["net"]) else bare(h["net"]))
    for layer in copper:
        held_to = entry or stand_in
        limit = (
            keep_out(held_to, h["kind"], layer, len(copper), fab)
            if held_to
            else fab.copper(h["kind"], layer, len(copper))
        )
        if stand_in and layer in OUTER:
            limit.why += f"; {stand_in.fastener} is the largest screw that passes, and no metal of it is less"
        others = {n: v for n, v in h["near"][layer].items() if not joined or bare(n) != joined}
        row = {"least": None, "net": "", "what": "", "limit": round(limit.mm, 4), "why": limit.why}
        if others:
            net, (mm, what) = min(others.items(), key=lambda kv: (kv[1][0], kv[0]))
            row.update(least=mm, net=bare(net) or "no net", what=what)
            if mm < limit.mm - SLACK:
                row["short"] = True
        layers[layer] = row
        for net, (mm, what) in sorted(others.items(), key=lambda kv: kv[1][0]):
            if mm < limit.mm - SLACK:
                line = (
                    f"{name}: {layer}: copper of {bare(net) or 'no net'} ({what}) is {said(mm)} mm from "
                    f"the wall, under {said(limit.mm)} mm ({limit.why})"
                )
                if limit.known:
                    fails.append(f"hole {line}")
                else:
                    unjudged.append(f"hole not judged: {line}: ask the fab, or keep the copper that far off")
    if mounting and entry is None:
        unjudged.insert(
            0,
            f"hole {name}: {h['ref']} is a mounting hole and the project does not say what goes through it "
            f"or what it is bonded to: write its entry in {PROJECT_FILE}",
        )
    tie_fails = _fastener(name, h, entry, bond) if entry and entry.fastener != NONE else []
    fails += tie_fails
    parts = [f"{size} mm {h['kind']}" + (" hole" if h["kind"] != "cutout" else "")]
    if entry:
        parts.append(entry.text)
    elif mounting:
        parts.append("a mounting hole with no entry")
    elif h["kind"] == "cutout" and h["drill"][0] == h["drill"][1]:
        parts.append(f"round: name it in {PROJECT_FILE} if a fastener goes through it")
    if bond and not tie_fails:
        parts.append(f"ties {bond} to the fastener")
    for layer, row in layers.items():
        got = (
            f"nothing within {reach:.1f}" if row["least"] is None else f"{said(row['least'])} to {row['net']}"
        )
        parts.append(f"{layer} {got} (least {said(row['limit'])})")
    verdict = "FAIL" if fails else "not judged" if unjudged else "held"
    line = f"hole {name}: {verdict}: " + ", ".join(parts)
    return Judged(h["ref"], line, fails, unjudged, layers, entry, h, joined)


def _fastener(name: str, h: dict, entry: Entry, bond: str) -> list[str]:
    """What a hole with a fastener is, against what its entry says it is."""
    out = []
    if entry.screw > min(h["drill"]):
        out.append(
            f"hole {name}: a {entry.fastener} screw, {entry.screw:g} mm, does not pass a "
            f"{min(h['drill']):g} mm hole"
        )
    pad = next((o["net"] for o in h["own"].values() if not no_net(o["net"])), "")
    if not bond:
        if pad or not no_net(h["net"]):
            out.append(
                f'hole {name}: bond is "none" and its pad is on {bare(pad or h["net"])}: the fastener is '
                "tied to that net"
            )
        for layer, mm in entry.bearing.items():
            own = h["own"].get(layer)
            if own and own["out"] > mm / 2 + SLACK:
                out.append(
                    f"hole {name}: {layer}: its own copper reaches {said(own['out'])} mm from the centre, "
                    f"past the {mm / 2:.4g} mm of the metal that bears on it"
                )
        return out
    if h["kind"] != "plated":
        out.append(
            f"hole {name}: it is bonded to {bond} and is not plated: nothing joins the fastener to {bond}"
        )
        return out
    for face, layer in enumerate(OUTER):
        own = h["own"].get(layer)
        if own is None or bare(own["net"]) != bond:
            on = "no pad" if own is None else f"a pad on {bare(own['net']) or 'no net'}"
            out.append(f"hole {name}: it is bonded to {bond} and has {on} on {layer}")
        elif layer in entry.bearing and not h["open"][face]:
            out.append(f"hole {name}: it is bonded to {bond} and the solder mask covers its pad on {layer}")
    return out


def judge(
    answer: dict, entries: dict[str, Entry], mounting: list[str], fab: Fab, reach: float
) -> list[Judged]:
    """Every hole the child measured, the mounting holes first."""
    keys = match_cutouts(entries, answer["holes"])
    out = []
    for h in answer["holes"]:
        entry = entries.get(keys.get(h["ref"], h["ref"]))
        name = f"cutout {h['ref']}" if h["kind"] == "cutout" else h["ref"]
        if sum(other["ref"] == h["ref"] for other in answer["holes"]) > 1:
            name += f" at ({h['at'][0]:g}, {h['at'][1]:g})"
        out.append(judge_hole(h, entry, h["ref"] in mounting, answer["copper"], fab, reach, name))
    natural = lambda s: [int(p) if p.isdigit() else p for p in re.split(r"(\d+)", s)]  # noqa: E731
    return sorted(out, key=lambda j: (j.entry is None and j.ref not in mounting, natural(j.ref)))


def check(pcb: Path, folder: Path, fab_name: str | None) -> dict:
    """The board held to its fab's distances and to mounting.json: {summary, lines, failures, not_judged,
    holes}. Raises Refusal, kicadchild.Missing or RuntimeError when it cannot run."""
    root = legend.read_file(pcb)
    seen = survey(root)
    copper = [
        str(row[1]) for row in kicadgen.child(root, "layers")[1:] if str(row[1]).endswith(".Cu")
    ] or list(OUTER)
    fab = fab_of(fab_name, copper)
    entries, failures = read_project(folder, fab.pack)
    failures = [f"hole {line}" for line in failures]
    if not seen["any"] and not entries:
        return {
            "summary": "holes: none to judge",
            "lines": [],
            "failures": failures,
            "not_judged": [],
            "holes": [],
        }
    n = len(copper)
    limits = [fab.copper(kind, ly, n).mm for kind in ("bare", "plated", "cutout") for ly in copper]
    stand_ins = []
    if any(ref not in entries for ref in seen["mounting"]):
        stand_ins = [least_metal(f["screw"], fab.pack) for f in fab.pack["fasteners"].values()]
    for entry in [*entries.values(), *stand_ins]:
        limits += [keep_out(entry, kind, ly, n, fab).mm for kind in ("bare", "plated") for ly in copper]
    reach = math.ceil((max(limits) + REACH) * 10) / 10
    refs = sorted({*seen["mounting"], *(k for k in entries if not k.startswith("@"))} & seen["refs"])
    answer = kicadchild.run("holes", {"pcb": str(pcb), "refs": refs, "reach": reach})
    judged = judge(answer, entries, seen["mounting"], fab, reach)
    named = {j.ref for j in judged} | set(match_cutouts(entries, answer["holes"]).values())
    failures += [f"hole {PROJECT_FILE}: {k} names no hole of the board" for k in entries if k not in named]
    # A mounting hole's footprint with no drilled pad: nothing goes through it, and nothing was measured.
    undrilled = [ref for ref in seen["mounting"] if ref not in named]
    failures += [f"hole {ref}: its footprint is a mounting hole and has no drill" for ref in undrilled]
    failures += [line for j in judged for line in j.failures]
    unjudged = [
        f"hole not judged: the pour of {bare(z['net']) or 'no net'} on {', '.join(z['layers'])} is not "
        "filled, so its distance to a hole is not known: fill the zones (`workcenter design`, or B in KiCad)"
        for z in answer["unfilled"]
        if judged
    ]
    unjudged += [line for j in judged for line in j.unjudged]
    return {
        "summary": f"holes ({fab.label}): {len(judged)} measured, {len(failures)} fail, "
        f"{len(unjudged)} not judged",
        "refs": refs,  # what the child was asked for: the sheets ask it for the same holes
        "lines": [j.line for j in judged],
        "failures": failures,
        "not_judged": unjudged,
        "holes": [
            {
                "ref": j.ref,
                "kind": j.record["kind"],
                "at": j.record["at"],
                "drill": j.record["drill"],
                "says": j.entry.text if j.entry else None,
                "mounting": j.ref in seen["mounting"] or j.entry is not None,
                "layers": j.layers,
                "failures": j.failures,
                "not_judged": j.unjudged,
                "joined": j.joined,
                # The metal that bears on each face, by diameter: the circle of the isolation sheets.
                "bearing": j.entry.bearing if j.entry else {},
            }
            for j in judged
        ],
    }


def gate(project, strict: bool, fab: str | None) -> dict:
    """The DRC gate's part: red on a failure, and with --strict on what was not judged. A check that did not
    run is a failure: a board whose holes nobody measured is not called good."""
    try:
        found = check(project.pcb, project.dir, fab or legend.fab_named(project.dir, project.name))
    except (ValueError, OSError, RuntimeError, kicadchild.Missing) as exc:
        return {
            "red": True,
            "summary": "holes: not run",
            "lines": [],
            "failures": [f"hole check not run: {exc}"],
            "warnings": [],
            "holes": [],
        }
    unjudged = found["not_judged"]
    return {
        "red": bool(found["failures"]) or (strict and bool(unjudged)),
        "summary": found["summary"],
        "lines": found["lines"],
        "failures": found["failures"] + (unjudged if strict else []),
        "warnings": [] if strict else unjudged,
        "holes": found["holes"],
    }


def inspect(project, as_json: bool) -> int:
    """`workcenter inspect holes`: the same lines without the gate. Exit 0 held, 1 a failure, 2 not run."""
    try:
        found = check(project.pcb, project.dir, legend.fab_named(project.dir, project.name))
    except (ValueError, OSError, RuntimeError, kicadchild.Missing) as exc:
        print(f"inspect holes: {exc}")
        return 2
    if as_json:
        print(json.dumps(found, indent=2))
    else:
        for line in found["lines"] + found["failures"] + found["not_judged"]:
            print(line)
        print(found["summary"])
    return 1 if found["failures"] else 0
