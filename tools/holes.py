#!/usr/bin/env python3
"""holes — the copper round each hole of a board that joins no net, and what each mounting hole is for.

KiCad's DRC holds copper off a hole by `min_hole_clearance` alone. It does not know that a screw goes
through a hole, or that the screw's head, a washer or a standoff bears on the board round it: a ground
pour 0.25 mm from an M3 hole's wall passes, and the head of the M3 screw then stands on it with a solder
mask between, which is no insulation. The DRC gate (tools/workcenter) asks this module too:

    every hole      A bare hole, a plated hole on no net and a cutout inside the outline: the least
                    distance from its wall to copper of any net, on every copper layer, the inner planes
                    and the filled pours included, is not under what the project's fab publishes. A
                    countersink or a counterbore the board asks for is wall too, as wide as it is at the
                    depth of each layer.
    screw's hole    Any hole a fastener of rules/holes.json goes through, by its width alone, whatever its
                    footprint is called and whatever net it is on: a pad's, a via, a cutout, a slot open
                    to the board's edge. `mounting.json` beside the board says what goes through it and
                    what it is bonded to, or that no fastener does. One with no entry is `not judged`, a
                    warning that fails with --strict; one whose footprint or reference says that it is a
                    mounting hole fails with no entry, and so does copper that the least metal of its
                    own screw would stand on (least_metal). Round one with an entry:
                    outer layer   no copper of another net from the wall out to the edge of the metal that
                                  bears there, the screw pushed against the wall, a washer against the
                                  screw, and the hole drilled as far off as the fab allows: (bearing
                                  diameter - screw diameter) / 2 + (washer's bore - screw diameter) / 2 +
                                  the drill's position, or the router's for a cutout. The solder mask is
                                  not counted as insulation.
                    inner layer   the fab's hole to copper, and the drill's position on top.
                    the metal     it does not slip into the hole with the screw pushed to 1 side.
                    bond "none"   its pad, if it has one, is on no net and stays under the metal.
                    bond a net    it is plated, with a pad of that net on both faces.

mounting.json:

    {"holes": {
       "H1": {"fastener": "M3", "front": "washer", "back": "standoff", "bond": "none"},
       "H2": {"fastener": "#4", "front": "pan head", "back": "insulated", "bond": "GND",
              "why": "a nylon spacer under the board"},
       "H3": {"fastener": "M3", "front": {"diameter_mm": 9.0, "bore_mm": 3.4, "source": "<document, page>"},
              "back": "standoff", "bond": "none"},
       "J4": {"fastener": "none", "why": "the socket's own pegs"},
       "@112.5,107.5": {"fastener": "M4", "front": "washer", "back": "washer", "bond": "none"}}}

A key is the reference of the hole's footprint, for each of its holes a screw goes through, or `@x,y` (mm,
on the board) for 1 hole by its centre: a cutout drawn on Edge.Cuts, a via, 1 hole of several. `front` is
the F.Cu face and `back` the B.Cu face: the widest metal that touches the board there, "insulated" where
none does, with `why`. `bore_mm` is the bore of metal that lies loose on the screw. The diameters, and each
fab's distances, are in rules/holes.json, each with its document; a diameter of the project's own names a
document Via or the project holds (tools/documents.py).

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

import documents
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
SNUG = 0.05  # how far past a fastener's own clearance hole a hole is still that size, mm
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


def least_screw(pack: dict) -> float:
    return min(f["screw"] for f in pack["fasteners"].values())


def widest_metal(pack: dict) -> float:
    """The widest metal the table gives for any fastener: it bridges no wider hole."""
    return max(f.get(b, 0.0) for f in pack["fasteners"].values() for b in BEARINGS)


def passes(h: dict) -> float:
    """The width of the widest round thing that goes through a hole."""
    return h.get("passes", min(h["drill"]))


def takes_screw(h: dict, pack: dict) -> bool:
    """Whether a fastener of the table can go through a hole and hold the board there. No name is read."""
    return least_screw(pack) - SLACK <= passes(h) < widest_metal(pack)


def heights(root: list, names: list[str]) -> dict[str, float]:
    """How deep each copper layer lies, mm: the dielectric over it as the board file's stackup gives it.
    With no stackup 2 layers have the board's thickness between them, and more have 0, which is less than
    any board's."""
    setup = kicadgen.child(root, "setup")
    stack = kicadgen.child(setup, "stackup") if setup is not None else None
    if stack is not None:
        out, deep = {}, 0.0
        for layer in kicadgen.children(stack, "layer"):
            name = str(layer[1])
            if name in names:
                out[name] = deep
            elif name.startswith("dielectric"):
                deep += sum(float(kicadgen.atoms(t)[0]) for t in kicadgen.children(layer, "thickness"))
        if set(out) == set(names) and deep > 0:
            return out
    general = kicadgen.child(root, "general")
    thick = kicadgen.child(general, "thickness") if general is not None else None
    whole = float(kicadgen.atoms(thick)[0]) if thick is not None else 0.0
    return {name: whole if len(names) == 2 and k else 0.0 for k, name in enumerate(names)}


def depths(root: list, names: list[str]) -> dict[str, tuple[float, float]]:
    """{layer: how far it lies from the front face and from the back, mm}. An inner layer whose depth the
    file does not give is taken to lie at both, where a countersink is widest."""
    deep, general = heights(root, names), kicadgen.child(root, "general")
    thick = kicadgen.child(general, "thickness") if general is not None else None
    whole = max(deep.values(), default=0.0) or (float(kicadgen.atoms(thick)[0]) if thick is not None else 0.0)
    stated = max(deep.values(), default=0.0) > 0
    out = {ly: (down, whole - down) if stated else (0.0, 0.0) for ly, down in deep.items()}
    return out | {names[0]: (0.0, whole), names[-1]: (whole, 0.0)}


def sunk(h: dict, deep: dict[str, tuple[float, float]]) -> dict[str, float]:
    """{layer: how far past the drill's wall a countersink or a counterbore of the hole reaches there, mm},
    for the layers it cuts. `deep` is depths()'s."""
    out: dict[str, float] = {}
    for sink in h.get("sinks", []):
        for layer, sides in deep.items():
            at = sides[sink["face"]]
            if sink["depth"] and at > sink["depth"]:
                continue
            wide = sink["size"] / 2 - at * math.tan(math.radians(sink["angle"] / 2))
            past = wide - min(h["drill"]) / 2
            if past > out.get(layer, 0.0):
                out[layer] = past
    return out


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
    sourced: bool = True  # that file names a document the references index holds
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
        for name, row in self._rows().items():
            mm = _published(row, kind, side, layers)
            if mm is not None:
                return Limit(mm, f"hole to copper, {name}")
        found = {n: _published(r, kind, side, layers) for n, r in self.pack["fabs"].items()}
        name, mm = min(((n, v) for n, v in found.items() if v is not None), key=lambda nv: nv[1])
        said = f"hole to copper, the least a fab publishes, {name}"
        if kind != "cutout" and self.own.get(layer):
            return self._own(self.own[layer], f"hole to copper, {self.name}", Limit(mm, said))
        tail = f"; {self.name} publishes none" if self.name else ""
        return Limit(mm, said + tail, not self.name)

    def _own(self, mm: float, why: str, least: Limit) -> Limit:
        """A distance of the project's own rule file: under the least any fab publishes it counts only when
        the file names a document the index holds."""
        if self.sourced or mm >= least.mm:
            return Limit(mm, why)
        return Limit(least.mm, f"{least.why}; {self.name} asks {mm:g} and names no document of the index")

    def edge(self, layer: str, layers: int) -> Limit:
        """The least copper to the board's own edge on `layer`. The generator keeps it (kicadgen.pullbacks,
        edge_room) and the gate asks it (tools/isolation.py judge_edge)."""
        if self.text:  # a rule file of the project's own
            mm = kicadgen.fab_minimums(self.text).get("min_copper_edge_clearance")
            if mm:
                least = Fab(None, pack=self.pack).edge(layer, layers)
                return self._own(mm, f"copper to the board's edge, {self.name}", least)
        limit = self.copper("cutout", layer, layers)
        return Limit(limit.mm, limit.why.replace("hole to copper", "copper to the board's edge"), limit.known)

    def position(self, kind: str = "bare") -> Limit:
        """How far off its place the wall of a hole of `kind` may be: the fab's drill, or the router that
        cuts a cutout, which misses by more."""
        key, what = ("route", "routed edge") if kind == "cutout" else ("position", "drill position")
        for name, row in self._rows().items():
            if key in row:
                return Limit(row[key]["mm"], f"{what}, {name}")
        name, mm = min(
            ((n, r[key]["mm"]) for n, r in self.pack["fabs"].items() if key in r),
            key=lambda nv: nv[1],
        )
        tail = f"; {self.name} publishes none" if self.name else ""
        return Limit(mm, f"{what}, the least a fab publishes, {name}{tail}")

    def inner(self, kind: str, layer: str, layers: int) -> Limit:
        """A mounting hole's copper on an inner layer: the fab's distance and its drill's position. With no
        fab named, the least sum of 1 fab: 1 fab's distance with another's drill is no fab's board."""
        key, what = ("route", "routed edge") if kind == "cutout" else ("position", "drill position")
        if self.name is None:
            sums = {}
            for name, row in self.pack["fabs"].items():
                mm = _published(row, kind, "inner", layers)
                if mm is not None and key in row:
                    sums[name] = (mm, row[key]["mm"])
            name = min(sums, key=lambda n: sum(sums[n]))
            mm, off = sums[name]
            return Limit(
                mm + off,
                f"{mm:g} hole to copper + {off:g} {what}, the least a fab publishes, {name}",
            )
        a, b = self.copper(kind, layer, layers), self.position(kind)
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
        fab.sourced = documents.known(text)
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
    bore: dict[str, float] = field(default_factory=dict)  # F.Cu, B.Cu -> the bore of metal loose on the screw
    size: float = 0.0  # the fastener's own clearance hole
    sources: dict[str, str] = field(default_factory=dict)  # front, back -> the document of its own diameter

    @property
    def text(self) -> str:
        if self.fastener == NONE:
            return f"no fastener ({self.why})"
        said = f"{self.fastener}, {self.front} on the front, {self.back} on the back, bond {self.bond}"
        return said + (f" ({self.why})" if self.why else "")

    def play(self, layer: str) -> float:
        """How far a loose washer slides on its screw, to 1 side."""
        return (self.bore.get(layer, self.screw) - self.screw) / 2

    def reach(self, layer: str) -> float:
        """How far past the hole's wall the metal on a face stands with the screw against the wall and the
        washer against the screw. The hole's width goes out of it, along a slot too."""
        return (self.bearing[layer] - self.screw) / 2 + self.play(layer)


def _own_bearing(where: str, key: str, value: dict, screw: float) -> tuple[str, float]:
    """A face's metal as the project gives it: its name and its diameter."""
    if unknown := sorted(set(value) - {"diameter_mm", "bore_mm", "source"}):
        raise Refusal(
            f"{where}: {key}: no key {', '.join(unknown)}; the keys are diameter_mm, bore_mm, source"
        )
    mm, bore, source = value.get("diameter_mm"), value.get("bore_mm", screw), value.get("source")
    if isinstance(mm, bool) or not isinstance(mm, int | float) or not mm > screw:
        raise Refusal(f"{where}: {key}: diameter_mm is a number over the screw's {screw:g} mm, not {mm!r}")
    if isinstance(bore, bool) or not isinstance(bore, int | float) or not screw <= bore < mm:
        raise Refusal(
            f"{where}: {key}: bore_mm lies between the screw's {screw:g} mm and diameter_mm, not {bore!r}"
        )
    if not isinstance(source, str) or not source.strip():
        raise Refusal(f"{where}: {key}: a diameter_mm of your own needs `source`: the document and its page")
    return f"metal of {mm:g} mm", float(mm)


def _bearing(where: str, key: str, value, fastener: str, sizes: dict) -> tuple[str, float | None]:
    """The metal on 1 face, as (its name, its greatest diameter; None for none)."""
    if value == INSULATED:
        return INSULATED, None
    if isinstance(value, dict):
        return _own_bearing(where, key, value, sizes["screw"])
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
    bore, sources = {}, {}
    for layer, key in FACES.items():
        if data[key] == "washer":
            bore[layer] = sizes["washer_bore"]
        elif isinstance(data[key], dict):
            sources[key] = data[key]["source"].strip()
            bore[layer] = float(data[key].get("bore_mm", sizes["screw"]))
    return Entry(
        fastener,
        front,
        back,
        bond.strip(),
        str(data.get("why", "")).strip(),
        sizes["screw"],
        bearing,
        bore,
        clearance_hole(sizes),
        sources,
    )


def clearance_hole(sizes: dict) -> float:
    """The drill of KiCad's own hole for a fastener of the table, as its footprint's name gives it."""
    return float(re.search(r"_([\d.]+)mm", sizes["footprint"])[1])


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


def net_called(name: str, nets) -> str:
    """The board's own name of the net a person wrote: that very name where the board has it, else the
    local label's (`/GND` for GND). A board may hold both, and they are 2 nets."""
    return name if name in nets or f"/{name}" not in nets else f"/{name}"


def keep_out(entry: Entry | None, kind: str, layer: str, layers: int, fab: Fab, sink: float = 0.0) -> Limit:
    """The least distance from a hole's wall to copper of a net it does not join, with what its entry says
    goes through it. `sink` is how far past the wall a countersink cuts this layer (sunk)."""
    limit = fab.copper(kind, layer, layers)
    if entry is not None and entry.fastener != NONE and layer not in OUTER:
        limit = fab.inner(kind, layer, layers)
    if sink:
        why = f"{sink:.3g} of countersink + {limit.mm:.4g}, {limit.why}"
        limit = Limit(limit.mm + sink, why, limit.known)
    if entry is not None and layer in entry.bearing:
        off = fab.position(kind)
        mm = entry.reach(layer) + off.mm
        if mm > limit.mm:
            name = entry.front if layer == "F.Cu" else entry.back
            loose = f", {entry.play(layer):.3g} mm of play in its bore," if entry.play(layer) else ""
            return Limit(
                mm,
                f"a {entry.bearing[layer]:.4g} mm {name} on a {entry.screw:g} mm screw against the wall"
                f"{loose} + {off.mm:g} {off.why}",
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


def largest_screw(h: dict, pack: dict) -> str:
    """The largest fastener of the table that goes through a hole."""
    fits = {n: f["screw"] for n, f in pack["fasteners"].items() if f["screw"] <= passes(h) + SLACK}
    return max(fits, key=lambda n: fits[n])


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
    reference, whether it has a hole to judge at all, and whether KiCad has to `look`: an outline that is
    no plain rectangle may hold a notch (no KiCad is started for a board that has nothing to judge)."""
    pack = read_pack()
    screw = least_screw(pack)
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
            wide = min(sizes, default=0.0)
            widest = max(widest, wide)
            net = kicadgen.child(pad, "net")
            bare = pad[2] == "np_thru_hole" or net is None or not str(kicadgen.atoms(net)[-1])
            any_hole = any_hole or bare or wide >= screw
        if is_mounting(str(fp[1]), ref, widest, pack):
            mounting.append(ref)
        any_hole = any_hole or any(_on_edge(n) for n in fp[1:])
    for via in kicadgen.children(root, "via"):
        net, drill = kicadgen.child(via, "net"), kicadgen.child(via, "drill")
        wide = float(kicadgen.atoms(drill)[0]) if drill is not None else 0.0
        if net is None or str(kicadgen.atoms(net)[-1]) in ("", "0") or wide >= screw:
            any_hole = True
    # 1 closed outline of lines and arcs is the board; a shape closed by itself beside it is a cutout.
    edges = [n for n in root[1:] if _on_edge(n)]
    closed = sum(n[0] in ("gr_rect", "gr_circle", "gr_poly", "gr_curve") for n in edges)
    loose = [n for n in edges if n[0] in ("gr_line", "gr_arc")]
    any_hole = any_hole or bool(mounting) or closed + bool(loose) > 1 or _loops(loose) > 1
    plain = all(n[0] in ("gr_rect", "gr_line") for n in edges) and len(loose) <= 4
    return {"mounting": mounting, "refs": refs, "any": any_hole, "look": any_hole or not plain}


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
    # A screw's hole nobody spoke for; copper under another fab's distance where the board's publishes none.
    unjudged: list[str]
    layers: dict[str, dict]  # layer -> {least, net, what, limit, why}
    entry: Entry | None
    record: dict
    joined: str = ""  # the net whose copper may reach the wall, by the board's own name of it


def place_of(h: dict) -> str:
    """The key of mounting.json that names 1 hole by its centre."""
    return f"@{h['at'][0]:g},{h['at'][1]:g}"


def assign(entries: dict[str, Entry], found: list[dict], pack: dict) -> tuple[dict[int, str], list[str]]:
    """({a hole's index: the key of mounting.json it answers to}, 1 line for each key that names no hole or
    not 1 footprint's). A reference speaks for each hole of its footprint a fastener goes through, or for
    its widest; an entry with no fastener for all of them. A place speaks for 1 hole, over a reference."""
    out: dict[int, str] = {}
    bad = []
    for key, entry in sorted(entries.items(), key=lambda kv: kv[0].startswith("@")):
        if m := CUTOUT_RE.match(key):
            at = (float(m[1]), float(m[2]))
            near = min(range(len(found)), key=lambda k: math.dist(at, found[k]["at"]), default=None)
            mine = [near] if near is not None and math.dist(at, found[near]["at"]) < 0.05 else []
        else:
            mine = [k for k, h in enumerate(found) if key in (h.get("of"), h["ref"])]
            if len(names := sorted({found[k]["ref"] for k in mine})) > 1:
                places = ", ".join(place_of(found[k]) for k in mine)
                bad.append(
                    f"hole {PROJECT_FILE}: {key} is the reference of {len(names)} footprints with a hole: "
                    f"give each a reference of its own, or name each hole by its place ({places})"
                )
                continue
            if entry.fastener != NONE and mine:
                wide = [k for k in mine if takes_screw(found[k], pack)]
                most = max(passes(found[k]) for k in mine)
                mine = wide or [k for k in mine if passes(found[k]) == most]
        if not mine:
            bad.append(f"hole {PROJECT_FILE}: {key} names no hole of the board")
        out |= dict.fromkeys(mine, key)
    return out, bad


def judge_hole(
    h: dict,
    entry: Entry | None,
    mounting: bool,
    copper: list[str],
    fab: Fab,
    reach: float,
    name: str,
    nets: tuple[str, ...] = (),
    sinks: dict[str, float] | None = None,
) -> Judged:
    """A hole of the child's answer held to its limits, called `name` in its lines. `mounting` is whether its
    footprint says it is a mounting hole, `nets` every net of the board, `sinks` what sunk() gives."""
    stand_in = least_metal(passes(h), fab.pack) if mounting and entry is None else None
    size = "x".join(f"{v:g}" for v in dict.fromkeys(h["drill"]))
    fails: list[str] = []
    unjudged: list[str] = []
    layers: dict[str, dict] = {}
    known = {*nets, h["net"], *(n for near in h["near"].values() for n in near)}
    known |= {o["net"] for o in h["own"].values()}
    fastened = entry is not None and entry.fastener != NONE
    bond = net_called(entry.bond, known) if fastened and entry.bond != NONE else ""
    # Copper that may reach the wall: the net the entry ties the hole to, or, with no fastener said to go
    # through it, its pad's own.
    joined = bond or ("" if fastened or no_net(h["net"]) or h["kind"] != "plated" else h["net"])
    for layer in copper:
        sink = (sinks or {}).get(layer, 0.0)
        limit = keep_out(entry or stand_in, h["kind"], layer, len(copper), fab, sink)
        if stand_in and layer in OUTER:
            limit.why += f"; {stand_in.fastener} is the largest screw that passes, and no metal of it is less"
        others = {n: v for n, v in h["near"][layer].items() if not joined or n != joined}
        row = {"least": None, "net": "", "what": "", "limit": round(limit.mm, 4), "why": limit.why}
        # A net that only its `/` tells from the hole's own is written whole.
        called = {n: (n if bare(n) == bare(joined) else bare(n)) or "no net" for n in others}
        if others:
            net, (mm, what) = min(others.items(), key=lambda kv: (kv[1][0], kv[0]))
            row.update(least=mm, net=called[net], what=what)
            if mm < limit.mm - SLACK:
                row["short"] = True
        layers[layer] = row
        for net, (mm, what) in sorted(others.items(), key=lambda kv: kv[1][0]):
            if mm < limit.mm - SLACK:
                line = (
                    f"{name}: {layer}: copper of {called[net]} ({what}) is {said(mm)} mm from "
                    f"the wall, under {said(limit.mm)} mm ({limit.why})"
                )
                if limit.known:
                    fails.append(f"hole {line}")
                else:
                    unjudged.append(f"hole not judged: {line}: ask the fab, or keep the copper that far off")
    asked = entry is None and not mounting and takes_screw(h, fab.pack)
    if mounting and entry is None:
        fails.insert(
            0,
            f"hole {name}: {h['ref']} is a mounting hole and the project does not say what goes through it "
            f"or what it is bonded to: write its entry in {PROJECT_FILE}",
        )
    elif asked:
        tied = f" (its pad is on {bare(h['net'])})" if not no_net(h["net"]) else ""
        key = h["ref"] if h.get("of", h["ref"]) == h["ref"] and h["kind"] != "cutout" else place_of(h)
        called = name if key.startswith("@") else key
        unjudged.insert(
            0,
            f"hole {called}: a {largest_screw(h, fab.pack)} screw passes it{tied} and the project does not "
            f"say what goes through it: write the entry {key} in {PROJECT_FILE}, the fastener, or "
            '"fastener": "none" with `why`',
        )
    tie_fails = _fastener(name, h, entry, bond) if fastened else []
    fails += tie_fails
    unjudged += _unsure(name, h, entry) if fastened else []
    shape = "cutout" if not h.get("notch") else "notch in the edge"
    parts = [f"{size} mm {h['kind']} hole" if h["kind"] != "cutout" else f"{size} mm {shape}"]
    if sinks:
        cut = ", ".join(f"{ly} {mm:.3g}" for ly, mm in sinks.items())
        parts.append(f"countersunk, past its wall by mm: {cut}")
    if entry:
        parts.append(entry.text)
    elif mounting:
        parts.append("a mounting hole with no entry")
    elif asked:
        parts.append("a screw's size with no entry")
    if bond and not tie_fails:
        parts.append(f"ties {bare(bond)} to the fastener")
    elif joined:
        parts.append(f"on {bare(joined)}")
    for layer, row in layers.items():
        got = (
            f"nothing within {reach:.1f}" if row["least"] is None else f"{said(row['least'])} to {row['net']}"
        )
        parts.append(f"{layer} {got} (least {said(row['limit'])})")
    verdict = "FAIL" if fails else "not judged" if unjudged else "held"
    line = f"hole {name}: {verdict}: " + ", ".join(parts)
    return Judged(h["ref"], line, fails, unjudged, layers, entry, h, joined)


def _unsure(name: str, h: dict, entry: Entry) -> list[str]:
    """What an entry says that no geometry confirms, and that asks for a word more: `why`."""
    out = []
    if not entry.why and passes(h) > entry.size + SNUG:
        out.append(
            f"hole {name}: a {entry.fastener} screw stands in a hole of {passes(h):g} mm, wider than its own "
            f"{entry.size:g} mm: name the fastener that goes through it, or say `why` in its entry"
        )
    bare_faces = [face for face in FACES.values() if getattr(entry, face) == INSULATED]
    if not entry.why and bare_faces:
        out.append(
            f"hole {name}: {' and '.join(bare_faces)} {'are' if bare_faces[1:] else 'is'} {INSULATED}: say "
            "`why` in its entry, what keeps the screw's metal off the board there"
        )
    return out


def _fastener(name: str, h: dict, entry: Entry, bond: str) -> list[str]:
    """What a hole with a fastener is, against what its entry says it is. `bond` is the board's own name
    of the net."""
    out = []
    if entry.screw > passes(h) + SLACK * 3:  # a cutout's arc comes as chords
        out.append(
            f"hole {name}: a {entry.fastener} screw, {entry.screw:g} mm, does not pass a "
            f"{passes(h):.3g} mm hole"
        )
    # The screw against 1 side of the hole: metal that does not reach over the other side slips in.
    wide = {} if h.get("sinks") else entry.bearing
    for layer in (ly for ly, mm in wide.items() if mm + entry.screw < 2 * passes(h)):
        out.append(
            f"hole {name}: {layer}: the metal there, {entry.bearing[layer]:.4g} mm wide, slips into the "
            f"{passes(h):g} mm hole with the {entry.screw:g} mm screw against the wall: it holds no board"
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
        to = bare(bond)
        out.append(f"hole {name}: it is bonded to {to} and is not plated: nothing joins the fastener to {to}")
        return out
    for face, layer in enumerate(OUTER):
        own = h["own"].get(layer)
        if own is None or own["net"] != bond:
            net = own["net"] if own else ""
            alike = bare(net) == bare(bond)  # GND and /GND
            on = "no pad" if own is None else f"a pad on {(net if alike else bare(net)) or 'no net'}"
            to = bond if alike else bare(bond)
            out.append(f"hole {name}: it is bonded to {to} and has {on} on {layer}")
        elif layer in entry.bearing and not h["open"][face]:
            out.append(
                f"hole {name}: it is bonded to {bare(bond)} and the solder mask covers its pad on {layer}"
            )
    return out


def is_named(h: dict, mounting: list[str], found: list[dict], pack: dict) -> bool:
    """Whether a hole is the mounting hole its footprint's name or reference speaks of."""
    mine = [other for other in found if other["ref"] == h["ref"]]
    return h.get("of", h["ref"]) in mounting and (
        takes_screw(h, pack) or not any(takes_screw(other, pack) for other in mine)
    )


def judge(
    answer: dict,
    entries: dict[str, Entry],
    keys: dict[int, str],
    mounting: list[str],
    fab: Fab,
    reach: float,
    deep: dict[str, tuple[float, float]],
) -> list[Judged]:
    """Every hole the child measured, those a fastener goes through first. `keys` is assign()'s, `deep`
    depths()'."""
    out = []
    for k, h in enumerate(answer["holes"]):
        name = f"cutout {h['ref']}" if h["kind"] == "cutout" else h["ref"]
        if sum(other["ref"] == h["ref"] for other in answer["holes"]) > 1:
            name += f" at ({h['at'][0]:g}, {h['at'][1]:g})"
        named = is_named(h, mounting, answer["holes"], fab.pack)
        entry, nets = entries.get(keys.get(k, "")), tuple(answer["nets"])
        out.append(judge_hole(h, entry, named, answer["copper"], fab, reach, name, nets, sunk(h, deep)))
    natural = lambda s: [(int(p), "") if p.isdigit() else (0, p) for p in re.split(r"(\d+)", s)]  # noqa: E731
    return sorted(
        out, key=lambda j: (j.entry is None and not takes_screw(j.record, fab.pack), natural(j.ref))
    )


def of_screws(j: Judged, mounting: list[str], found: list[dict], pack: dict) -> bool:
    """Whether a sentence about the board's mounting holes speaks of this one: a fastener goes through it, its
    footprint says so, or nobody has said that none does."""
    if j.entry is not None and j.entry.fastener != NONE:
        return True
    return is_named(j.record, mounting, found, pack) or (j.entry is None and takes_screw(j.record, pack))


def child_asks(refs: list[str], pack: dict) -> dict:
    """What tools/kicadchild.py is told to find the board's holes by."""
    return {"refs": refs, "screw": least_screw(pack) - SLACK, "metal": widest_metal(pack)}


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
    if not seen["look"] and not entries:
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
    kinds = ("bare", "plated", "cutout")
    for entry in [*entries.values(), *stand_ins]:
        limits += [keep_out(entry, kind, ly, n, fab).mm for kind in kinds for ly in copper]
    deep = depths(root, copper)
    sinks = [float(v) for v in re.findall(r"\(size ([\d.]+)\)", " ".join(_machining(root)))]
    reach = math.ceil((max(limits) + max(sinks, default=0.0) / 2 + REACH) * 10) / 10
    refs = sorted({*seen["mounting"], *(k for k in entries if not k.startswith("@"))} & seen["refs"])
    asked = {"pcb": str(pcb), "reach": reach, **child_asks(refs, fab.pack)}
    answer = kicadchild.run("holes", asked)
    if not answer["holes"] and not entries and not seen["any"]:
        return {
            "summary": "holes: none to judge",
            "lines": [],
            "failures": failures,
            "not_judged": [],
            "holes": [],
        }
    keys, bad = assign(entries, answer["holes"], fab.pack)
    failures += bad
    judged = judge(answer, entries, keys, seen["mounting"], fab, reach, deep)
    # A mounting hole's footprint with no drilled pad: nothing goes through it, and nothing was measured.
    drilled = {h["of"] for h in answer["holes"]}
    undrilled = [ref for ref in seen["mounting"] if ref not in drilled]
    failures += [f"hole {ref}: its footprint is a mounting hole and has no drill" for ref in undrilled]
    failures += [line for j in judged for line in j.failures]
    unjudged = [
        f"hole not judged: the pour of {bare(z['net']) or 'no net'} on {', '.join(z['layers'])} is not "
        "filled, so its distance to a hole is not known: fill the zones (`workcenter design`, or B in KiCad)"
        for z in answer["unfilled"]
        if judged
    ]
    # The holes of 1 footprint that ask for 1 entry are 1 line.
    unjudged += dict.fromkeys(line for j in judged for line in j.unjudged)
    unjudged += [
        f"hole {PROJECT_FILE} {key}: {face}: the source {source!r} names no document: {documents.ASK}"
        for key, entry in entries.items()
        for face, source in entry.sources.items()
        if not documents.known(source, folder)
    ]
    return {
        "summary": f"holes ({fab.label}): {len(judged)} measured, {len(failures)} fail, "
        f"{len(unjudged)} not judged",
        # What the child was asked for: the sheets ask it for the same holes.
        "asked": child_asks(refs, fab.pack),
        "lines": [j.line for j in judged],
        "failures": failures,
        "not_judged": unjudged,
        "holes": [
            {
                "ref": j.ref,
                "of": j.record["of"],
                "kind": j.record["kind"],
                "at": j.record["at"],
                "drill": j.record["drill"],
                "says": j.entry.text if j.entry else None,
                "key": keys.get(answer["holes"].index(j.record), ""),
                "bond": j.entry.bond if j.entry and j.entry.fastener != NONE else "",
                "mounting": of_screws(j, seen["mounting"], answer["holes"], fab.pack),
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


def _machining(root: list) -> list[str]:
    """The text of each countersink and counterbore the board's pads ask for."""
    return [
        kicadgen.dumps(node)
        for fp in kicadgen.children(root, "footprint")
        for pad in kicadgen.children(fp, "pad")
        for node in pad[1:]
        if isinstance(node, list) and str(node[0]).endswith("post_machining")
    ]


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
