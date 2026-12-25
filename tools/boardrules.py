#!/usr/bin/env python3
"""boardrules — a board held to a rule pack from a standard.

A fab's rule set holds what a fab can make. A standard asks more of a board as its voltages and currents
rise: the gap between 2 conductors grows with the voltage between them, and a track's width and a via's
count with the current they carry. A project names its pack in `board-rules.json` beside its board; the
voltage of each net and the current on it come from the project's `ratings.json`, where `workcenter
ratings` reads them too. Each number of a pack names its document, clause, table and page
(`rules/board/README.md`).

KiCad's DRC measures the gaps: `clearance_rules` writes 1 rule for each pair of nets with a voltage
between them and each copper layer, and `clearance_findings` reads back the violations of those rules
alone. Widths and vias are judged here, from the board file. `tools/workcenter` runs kicad-cli.
Standard library only.
"""

from __future__ import annotations

import math
import re
from dataclasses import dataclass, field
from pathlib import Path

import kicadgen
import ratings
from ratings import Refusal

# The tables the docstrings name by number alone are the pack's standard's.
CITES = {
    "ecss-q-st-70-12c-rev1": "7.1.2j, table 7-1, page 38; 7.4.2a and b, table 7-3, page 45; "
    "table 13-7, page 130; 3.2.13, page 18; 3.2.40, page 22; 11.6, tables 11-1 and 11-2, page 100; "
    "13.6.3f and 13.6.3g, page 114; annex D"
}
PACKS = Path(__file__).resolve().parent.parent / "rules" / "board"
PROJECT_FILE = "board-rules.json"
DEFAULT_CU_UM = 35.0  # KiCad's own copper on a board whose file holds no stackup
EPS = 1e-9
PAGE_RE = re.compile(r"\bpages? \d+")

# ---------------------------------------------------------------- the pack


@dataclass
class Pack:
    name: str
    document: dict[str, str]
    voltage: dict
    spacing: list[dict]
    current: dict
    plating: dict  # the copper plated on an outer layer, as designed

    def th_um(self, layers: str, cu_um: float) -> float:
        """The thickness category of a layer of `cu_um` foil: basic plus plated copper on an outer layer."""
        return cu_um + self.plating["um"] if layers == "outer" else cu_um

    def cite(self, *where: str) -> str:
        """A finding's source: the document's number and the places in it."""
        return f"{self.document['number']}: " + "; ".join(w for w in where if w)


def _where(at: str, value: object) -> str:
    text = ratings._text(f"{at}: where", value)
    if not PAGE_RE.search(text):
        raise Refusal(f"{at}: where: name the page, as `table 13-7, page 130`")
    return text


def _num(
    at: str, value: object, least: float | None = 0, most: float | None = None, above: float | None = None
) -> float:
    return ratings._number(at, value, least, most, above)


def _rows(at: str, value: object, pair: str) -> None:
    """A table of a pack: a list of [number, number] rows, each number above 0."""
    if not isinstance(value, list) or not value:
        raise Refusal(f"{at}: rows: a list of rows is asked, each {pair}")
    for i, row in enumerate(value, start=1):
        if not isinstance(row, list) or len(row) != 2:
            raise Refusal(f"{at}: rows {i}: {pair} is asked")
        for x in row:
            _num(f"{at}: rows {i}", x, above=0)


def _current(name: str, current: dict) -> None:
    """Each key of `current` that the check reads, as a number in its range."""
    at = f"{name}: current"
    _num(f"{at}: rise_c", current["rise_c"], above=0)
    _num(f"{at}: outer_share", current["outer_share"], most=1, above=0)
    model = current["model"]
    for key in ("k0", "m0", "c1", "most_amps", "most_rise_c"):
        _num(f"{at}: model: {key}", model[key], above=0)
    for key in ("k1", "m1"):
        _num(f"{at}: model: {key}", model[key], least=None)
    valid = ratings._keys(f"{at}: valid", current["valid"], ("board_over_mm", "area_over_mm2", "where"))
    _num(f"{at}: valid: board_over_mm", valid["board_over_mm"])
    _num(f"{at}: valid: area_over_mm2", valid["area_over_mm2"])
    thin = ratings._keys(
        f"{at}: thin_board", current["thin_board"], ("over_mm", "up_to_mm", "rise_factor", "where")
    )
    over = _num(f"{at}: thin_board: over_mm", thin["over_mm"])
    _num(f"{at}: thin_board: up_to_mm", thin["up_to_mm"], above=over)
    _num(f"{at}: thin_board: rise_factor", thin["rise_factor"], above=0)
    copper = ratings._keys(f"{at}: copper", current["copper"], ("rows", "where"))
    _rows(f"{at}: copper", copper["rows"], "[designed um, as manufactured um]")
    tol = ratings._keys(f"{at}: tolerance", current["tolerance"], ("share", "rows", "where"))
    if _num(f"{at}: tolerance: share", tol["share"]) >= 1:
        raise Refusal(f"{at}: tolerance: share: {tol['share']:g} is not under 1")
    _rows(f"{at}: tolerance", tol["rows"], "[up to um, most um]")
    if "via_wall" in current:
        wall = ratings._keys(f"{at}: via_wall", current["via_wall"], ("um", "where"), ("boards",))
        _num(f"{at}: via_wall: um", wall["um"], above=0)
        if wall.get("boards", "hdi") != "hdi":
            raise Refusal(f"{at}: via_wall: boards: `hdi` is the one kind a wall is limited to")
    if "via_read" in current:
        _where(f"{at}: via_read", current["via_read"])
    if "microvia" in current:
        micro = ratings._keys(f"{at}: microvia", current["microvia"], ("under_mm", "where"))
        _num(f"{at}: microvia: under_mm", micro["under_mm"], above=0)
        _where(f"{at}: microvia", micro["where"])
    if "parallel" in current:
        par = ratings._keys(f"{at}: parallel", current["parallel"], ("under_mm", "where"))
        _num(f"{at}: parallel: under_mm", par["under_mm"], above=0)
        _where(f"{at}: parallel", par["where"])


def read_pack(path: Path) -> Pack:
    """A board rule pack. Every number stands with a `where` that names its page; the document has its
    URL, SHA256 and the dates it was read. A pack may be a project's own file, so every key the check
    reads later is held here."""
    name = path.name
    keys = ("pack", "document", "voltage", "spacing", "current", "plating")
    data = ratings._keys(name, ratings._json(path), keys)
    plating = ratings._keys(f"{name}: plating", data["plating"], ("um", "where"))
    _num(f"{name}: plating: um", plating["um"])
    _where(f"{name}: plating", plating["where"])
    document = ratings._keys(f"{name}: document", data["document"], ratings.DOCUMENT_KEYS)
    for key in ratings.DOCUMENT_KEYS:
        ratings._text(f"{name}: document: {key}", document[key])
    ratings._source(f"{name}: document", document)
    voltage = ratings._keys(f"{name}: voltage", data["voltage"], ("where", "most", "most_where"))
    _where(f"{name}: voltage", voltage["where"])
    _num(f"{name}: voltage: most", voltage["most"])
    _where(f"{name}: voltage: most", voltage["most_where"])
    if not isinstance(data["spacing"], list) or not data["spacing"]:
        raise Refusal(f"{name}: spacing: a list of rows is asked")
    for i, row in enumerate(data["spacing"], start=1):
        at = f"{name}: spacing {i}"
        ratings._keys(at, row, ("layers", "copper_um", "steps", "where"), ("above",))
        _where(at, row["where"])
        if row["layers"] not in ("outer", "inner"):
            raise Refusal(f"{at}: layers is `outer` or `inner`")
        if not isinstance(row["copper_um"], list) or len(row["copper_um"]) != 2:
            raise Refusal(f"{at}: copper_um: [over, up to] is asked, the second null for no end")
        low, high = row["copper_um"]
        _num(f"{at}: copper_um", low)
        if high is not None and _num(f"{at}: copper_um", high) <= low:
            raise Refusal(f"{at}: copper_um: the second number is not above the first")
        if "above" in row:
            _where(f"{at}: above", row["above"])
        last = 0.0
        if not isinstance(row["steps"], list) or not row["steps"]:
            raise Refusal(f"{at}: steps: a list of steps is asked, each with its `volts`")
        for j, step in enumerate(row["steps"], start=1):
            sat = f"{at}: step {j}"
            ratings._keys(sat, step, ("volts",), ("um", "um_per_volt", "plus_um", "at_least_um"))
            volts = _num(f"{sat}: volts", step["volts"])
            if volts <= last:
                raise Refusal(f"{sat}: volts: the steps rise")
            last = volts
            if ("um" in step) == ("um_per_volt" in step):
                raise Refusal(f"{sat}: `um`, or `um_per_volt` with `plus_um` and `at_least_um`, is asked")
            for key in ("um", "um_per_volt", "plus_um", "at_least_um"):
                if key in step:
                    _num(f"{sat}: {key}", step[key])
    current = data["current"]
    keys = ("rise_c", "rise_where", "model", "valid", "outer_share", "outer_where", "thin_board", "copper")
    ratings._keys(
        f"{name}: current",
        current,
        (*keys, "tolerance", "via_where"),
        ("via_wall", "via_read", "microvia", "parallel"),
    )
    _where(f"{name}: current: rise", current["rise_where"])
    _where(f"{name}: current: outer", current["outer_where"])
    _where(f"{name}: current: via", current["via_where"])
    ratings._keys(
        f"{name}: current: model",
        current["model"],
        ("k0", "k1", "m0", "m1", "c1", "most_amps", "most_rise_c", "where"),
    )
    for key in (
        "model",
        "valid",
        "thin_board",
        "copper",
        "tolerance",
        *(("via_wall",) * ("via_wall" in current)),
    ):
        _where(
            f"{name}: current: {key}", current[key].get("where") if isinstance(current[key], dict) else None
        )
    _current(name, current)
    pack = ratings._text(f"{name}: pack", data["pack"])
    return Pack(pack, document, voltage, data["spacing"], current, plating)


@dataclass
class Wall:
    """The copper of a via's wall, um, as the project states it from its fab's document."""

    um: float
    source: str


def read_project_file(project_dir: Path) -> tuple[str, Wall | None, str | None]:
    """board-rules.json: the pack it names, the via wall it states, and the source by which it states
    the board is built as HDI (ECSS-Q-ST-70-12C Rev.1, 11.6), each None where it states none."""
    path = project_dir / PROJECT_FILE
    data = ratings._keys(PROJECT_FILE, ratings._json(path), ("pack",), ("via_wall", "hdi", *LAYOUT_KEYS))
    name = ratings._text(f"{PROJECT_FILE}: pack", data["pack"])
    return (name, *stated_wall(data))


def stated_wall(data: dict) -> tuple[Wall | None, str | None]:
    """The via wall board-rules.json states (`via_wall`) and the source by which it states the board is
    built as HDI (`hdi`), each None where it states none."""
    wall = hdi = None
    if "via_wall" in data:
        raw = ratings._keys(f"{PROJECT_FILE}: via_wall", data["via_wall"], ("um", "source"))
        um = _num(f"{PROJECT_FILE}: via_wall: um", raw["um"], above=0)
        wall = Wall(um, ratings._text(f"{PROJECT_FILE}: via_wall: source", raw["source"]))
    if "hdi" in data:
        raw = ratings._keys(f"{PROJECT_FILE}: hdi", data["hdi"], ("source",))
        hdi = ratings._text(f"{PROJECT_FILE}: hdi: source", raw["source"])
    return wall, hdi


def find_pack(name: str, project_dir: Path) -> tuple[Path, str]:
    """A pack by its name among Via's, or by a path from the project's folder; and the name a
    report gives it."""
    shipped = PACKS / f"{name}.json"
    if "/" not in name and shipped.is_file():
        return shipped, name
    if (project_dir / name).is_file():
        return project_dir / name, f"{name} (the project's own)"
    known = ", ".join(sorted(p.stem for p in PACKS.glob("*.json")))
    raise Refusal(f"{PROJECT_FILE}: pack: `{name}` is no pack; Via holds {known}")


# ---------------------------------------------------------------- the current model of annex D


def amps_for(area_mm2: float, rise_c: float, model: dict) -> float:
    """The current a conductor of this section carries at this rise: I = k0 dT^k1 (c1 A)^(m0 dT^m1)."""
    exponent = model["m0"] * rise_c ** model["m1"]
    return model["k0"] * rise_c ** model["k1"] * (model["c1"] * area_mm2) ** exponent


def area_for(amps: float, rise_c: float, model: dict) -> float:
    """The section, mm2, that carries this current at this rise: the model turned round."""
    exponent = model["m0"] * rise_c ** model["m1"]
    return (amps / (model["k0"] * rise_c ** model["k1"])) ** (1 / exponent) / model["c1"]


@dataclass
class Need:
    mm: float | None  # the least as designed, or None when it is not judged
    where: str = ""  # the places of the pack it comes from
    why: str = ""  # for None: the reason


def _tolerance(pack: Pack, cu_um: float) -> tuple[float, float] | None:
    """Table 7-3: the share of a width or a gap that manufacture takes, and the most it takes, in mm."""
    tol = pack.current["tolerance"]
    for up_to, most in tol["rows"]:
        if cu_um <= up_to + EPS:
            return tol["share"], most / 1000
    return None


def designed_width(made_mm: float, cu_um: float, pack: Pack) -> float | None:
    """The width to draw so that the width made is at least `made_mm`: the made width is the drawn one
    less its share, or less the most, whichever takes less."""
    tol = _tolerance(pack, cu_um)
    if tol is None:
        return None
    share, most = tol
    return min(made_mm / (1 - share), made_mm + most)


def _rise(pack: Pack, board_mm: float) -> tuple[float, list[str]]:
    cur = pack.current
    thin = cur["thin_board"]
    if thin["over_mm"] < board_mm <= thin["up_to_mm"] + EPS:
        return cur["rise_c"] / thin["rise_factor"], [cur["rise_where"], thin["where"]]
    return cur["rise_c"], [cur["rise_where"]]


def track_need(pack: Pack, amps: float, outer: bool, cu_um: float, board_mm: float) -> Need:
    """The least width as designed of a track that carries `amps` on a layer of `cu_um` foil. The copper
    as manufactured is the foil's (table 7-1); the tolerance is that of the foil and, on an outer layer,
    its plating (table 7-3)."""
    cur, model = pack.current, pack.current["model"]
    rise, places = _rise(pack, board_mm)
    if outer:
        places.insert(1, cur["outer_where"])
    need = amps / cur["outer_share"] if outer else amps
    plated = [pack.plating["where"]] if outer else []
    where = "; ".join([*places, model["where"], cur["copper"]["where"], cur["tolerance"]["where"], *plated])
    if need > model["most_amps"]:
        return Need(None, why=f"{need:.3g} A in the model is over its {model['most_amps']:g} A (D.2c)")
    made = next((m for d, m in cur["copper"]["rows"] if abs(d - cu_um) < 0.05), None)
    if made is None:
        rows = ", ".join(f"{d:g}" for d, _ in cur["copper"]["rows"])
        return Need(None, why=f"{cu_um:g} um copper is none of {rows} um of {cur['copper']['where']}")
    th = pack.th_um("outer" if outer else "inner", cu_um)
    width = designed_width(area_for(need, rise, model) / (made / 1000), th, pack)
    if width is None:
        return Need(None, why=f"{th:g} um copper is over every row of {cur['tolerance']['where']}")
    return Need(width, where)


def via_amps(pack: Pack, drill_mm: float, board_mm: float, wall_um: float | None = None) -> float | None:
    """The current 1 via carries: a track of its wall's section (13.6.3f), at the board's rise. The wall
    is `wall_um`, or the pack's. None for no wall, or for a wall of half the drill or more: that fills
    the hole, and a filled via is not rated."""
    if wall_um is None:
        if pack.current.get("via_wall") is None:
            return None
        wall_um = pack.current["via_wall"]["um"]
    t = wall_um / 1000
    if 2 * t >= drill_mm - EPS:
        return None
    area = math.pi / 4 * (drill_mm**2 - (drill_mm - 2 * t) ** 2)
    rise, _ = _rise(pack, board_mm)
    return amps_for(area, rise, pack.current["model"])


# ---------------------------------------------------------------- spacing


def between(a: tuple[float, float], b: tuple[float, float]) -> float:
    """The most voltage that can stand between 2 nets of these spans."""
    return max(abs(a[1] - b[0]), abs(b[1] - a[0]))


def spacing_need(pack: Pack, layers: str, cu_um: float, volts: float) -> Need:
    """The least gap as designed between 2 conductors on an `outer` or `inner` layer of `cu_um` foil
    with `volts` between them. An outer layer's row is the one of its foil and its plating."""
    if volts > pack.voltage["most"] + EPS:
        return Need(None, why=f"{volts:g} V is over {pack.voltage['most']:g} V: {pack.voltage['most_where']}")
    th = pack.th_um(layers, cu_um)
    plated = [pack.plating["where"]] if layers == "outer" else []
    for row in pack.spacing:
        low, high = row["copper_um"]
        if row["layers"] != layers or not (low < th <= (math.inf if high is None else high) + EPS):
            continue
        for step in row["steps"]:
            if volts <= step["volts"] + EPS:
                if "um" in step:
                    um = step["um"]
                else:
                    um = max(step["um_per_volt"] * volts + step["plus_um"], step["at_least_um"])
                return Need(um / 1000, "; ".join([row["where"], *plated]))
        return Need(None, why=f"{volts:g} V: {row.get('above') or 'over the last step of ' + row['where']}")
    return Need(None, why=f"no {layers} row of the pack holds {th:g} um copper")


# ---------------------------------------------------------------- the board


@dataclass
class Track:
    net: str
    layer: str
    width: float
    start: tuple[float, float]
    end: tuple[float, float]
    along: float = 0.0  # a chord of an arc: the length of the arc it stands for; 0 for a straight track


@dataclass
class Via:
    net: str
    at: tuple[float, float]
    size: float
    drill: float
    layers: list[str]
    kind: str = "through"  # or `blind`, `micro`: KiCad's word, which Board.microvia does not read


@dataclass
class Pad:
    ref: str
    number: str
    net: str
    at: tuple[float, float]
    reach: float  # half the pad's greater side
    layers: list[str]
    footprint: str = ""  # the footprint's library and name, as `Connector_USB:USB_C_...`


@dataclass
class Zone:
    net: str
    layer: str
    polygons: list[list[tuple[float, float]]]


@dataclass
class Board:
    thickness: float
    copper: list[str]
    cu_um: dict[str, float]
    stated_stackup: bool
    area_mm2: float | None
    area_why: str  # for None: the reason
    tracks: list[Track] = field(default_factory=list)
    vias: list[Via] = field(default_factory=list)
    pads: list[Pad] = field(default_factory=list)
    zones: list[Zone] = field(default_factory=list)
    nets: set[str] = field(default_factory=set)

    def outer(self, layer: str) -> bool:
        return layer in (self.copper[0], self.copper[-1])

    def microvia(self, via: Via, pack: Pack) -> bool:
        """A blind via, exposed on 1 side of the board (3.2.13), under the pack's diameter (3.2.40);
        KiCad's type word does not count. A pack with no `microvia` has none."""
        micro = pack.current.get("microvia")
        sides = (self.copper[0] in via.layers) + (self.copper[-1] in via.layers)
        return micro is not None and sides == 1 and via.drill < micro["under_mm"] - EPS


def _xy(node) -> tuple[float, float]:
    a = kicadgen.atoms(node)
    return (float(a[0]), float(a[1]))


def _copper_order(name: str) -> tuple[int, int]:
    if name == "F.Cu":
        return (0, 0)
    if name == "B.Cu":
        return (2, 0)
    return (1, int(re.sub(r"\D", "", name) or 0))


# The parts KiCad writes in each node the board's readers take, and how many atoms each holds; a point
# holds 2 numbers. `None`: a list of points, `(pts (xy x y) ...)`.
NODE_PARTS: dict[str, dict[str, int | None]] = {
    "segment": {"start": 2, "end": 2, "width": 1, "layer": 1},
    "arc": {"start": 2, "mid": 2, "end": 2, "width": 1, "layer": 1},
    "via": {"at": 2, "size": 1, "drill": 1, "layers": 1},
    "footprint": {"at": 2},
    "pad": {"at": 2, "size": 2},
    "filled_polygon": {"layer": 1, "pts": None},
    "gr_rect": {"start": 2, "end": 2},
    "gr_line": {"start": 2, "end": 2},
    "gr_arc": {"start": 2, "mid": 2, "end": 2},
    "gr_circle": {"center": 2, "end": 2},
    "gr_poly": {"pts": None},
}
NUMBERS = {"start", "mid", "end", "center", "at", "size", "width", "drill"}  # read as numbers


def check_board(text: str, name: str) -> None:
    """Refuses a board file that lacks a part KiCad writes in a node the readers take (a pad with no
    size, a track with no width, a footprint with no place), or that holds no copper layer: with the
    file and the node, never a traceback."""
    root = kicadgen.parse(text)
    layers = kicadgen.child(root, "layers")
    if not any(
        isinstance(ly, list) and len(ly) > 1 and str(ly[1]).endswith(".Cu") for ly in (layers or [])[1:]
    ):
        raise Refusal(f"{name}: `(layers ...)` names no copper layer")
    counts: dict[str, int] = {}

    def where(node, head: str, inside: str) -> str:
        at = kicadgen.child(node, "at") or kicadgen.child(node, "start") or kicadgen.child(node, "center")
        try:
            place = f" at {_p(_xy(at))}" if at is not None else ""
        except (ValueError, IndexError):
            place = ""
        if head == "pad":  # placed by its footprint
            return f"pad {node[1] if len(node) > 1 else ''} of {inside}"
        label = f"{head} {node[1]}" if head == "footprint" and len(node) > 1 else head
        return f"{label}{place}" if place else f"{label}, number {counts[head]} in the file"

    def check(node, inside: str = "") -> None:
        head = str(node[0])
        counts[head] = counts.get(head, 0) + 1
        for part, need in NODE_PARTS[head].items():
            found = kicadgen.child(node, part)
            if found is None or (need is not None and len(kicadgen.atoms(found)) < need):
                raise Refusal(f"{name}: {where(node, head, inside)}: `({part} ...)` is missing")
            if part in NUMBERS:
                for x in kicadgen.atoms(found)[:need]:
                    try:
                        float(x)
                    except ValueError:
                        bad = " ".join(str(a) for a in kicadgen.atoms(found))
                        raise Refusal(
                            f"{name}: {where(node, head, inside)}: `({part} {bad})` is no number"
                        ) from None
            if need is None:
                for xy in kicadgen.children(found, "xy"):
                    if len(kicadgen.atoms(xy)) < 2:
                        raise Refusal(
                            f"{name}: {where(node, head, inside)}: a point of `(pts ...)` is no x y"
                        )

    for node in root[1:]:
        if not isinstance(node, list) or not node or str(node[0]) not in NODE_PARTS:
            continue
        check(node)
        head = str(node[0])
        if head == "footprint":
            fp_place = (
                f"{node[1] if len(node) > 1 else 'a footprint'} at {_p(_xy(kicadgen.child(node, 'at')))}"
            )
            for pad in kicadgen.children(node, "pad"):
                check(pad, fp_place)
    for zone in kicadgen.children(root, "zone"):
        for filled in kicadgen.children(zone, "filled_polygon"):
            check(filled)


def read_board(text: str | list) -> Board:
    """The copper of a .kicad_pcb: its layers and their thickness, its outline's area, and the tracks,
    arcs (as chords), vias, pads and filled zones of each net. Takes the file's text, or its parsed root."""
    root = kicadgen.parse(text) if isinstance(text, str) else text  # current-paths: 1 parse for 2 readers
    ids: dict[str, str] = {}
    for node in kicadgen.children(root, "net"):
        a = kicadgen.atoms(node)
        if len(a) >= 2:
            ids[str(a[0])] = str(a[1])

    def net_of(node) -> str:
        found = kicadgen.child(node, "net")
        if found is None:
            return ""
        a = kicadgen.atoms(found)
        quoted = [x for x in a if isinstance(x, kicadgen.Q)]
        return str(quoted[0]) if quoted else ids.get(str(a[0]), "") if a else ""

    layers_node = kicadgen.child(root, "layers")
    copper = sorted(
        (str(ly[1]) for ly in (layers_node or [])[1:] if isinstance(ly, list) and str(ly[1]).endswith(".Cu")),
        key=_copper_order,
    )
    general = kicadgen.child(root, "general")
    thick = kicadgen.child(general, "thickness") if general else None
    thickness = float(kicadgen.atoms(thick)[0]) if thick else 1.6
    cu_um: dict[str, float] = {}
    setup = kicadgen.child(root, "setup")
    stack = kicadgen.child(setup, "stackup") if setup else None
    for ly in kicadgen.children(stack, "layer") if stack else []:
        kind = kicadgen.child(ly, "type")
        t = kicadgen.child(ly, "thickness")
        if kind and str(kicadgen.atoms(kind)[0]) == "copper" and t:
            cu_um[str(ly[1])] = round(float(kicadgen.atoms(t)[0]) * 1000, 3)
    stated = all(name in cu_um for name in copper)
    if not stated:
        cu_um = dict.fromkeys(copper, DEFAULT_CU_UM)
    board = Board(thickness, copper, cu_um, stated, *_area(root))

    def span(names: list[str]) -> list[str]:
        """A via's layers: the 2 it names and every layer between them."""
        if any(n in ("*.Cu", "F&B.Cu") for n in names):
            return list(copper)
        on = sorted(copper.index(n) for n in names if n in copper)
        return copper[on[0] : on[-1] + 1] if on else []

    for node in root[1:]:
        if not isinstance(node, list) or not node:
            continue
        head = node[0]
        if head in ("segment", "arc"):
            layer = str(kicadgen.atoms(kicadgen.child(node, "layer"))[0])
            width = float(kicadgen.atoms(kicadgen.child(node, "width"))[0])
            start, end = _xy(kicadgen.child(node, "start")), _xy(kicadgen.child(node, "end"))
            net = net_of(node)
            if head == "arc":  # 2 chords through the middle: the copper the width is judged on
                mid = _xy(kicadgen.child(node, "mid"))
                first, second = _arc_halves(start, mid, end)
                board.tracks += [
                    Track(net, layer, width, start, mid, first),
                    Track(net, layer, width, mid, end, second),
                ]
            else:
                board.tracks.append(Track(net, layer, width, start, end))
        elif head == "via":
            names = [str(x) for x in kicadgen.atoms(kicadgen.child(node, "layers"))]
            typed = kicadgen.child(node, "type")
            words = [str(x) for x in kicadgen.atoms(node)] + (
                [str(kicadgen.atoms(typed)[0])] if typed else []
            )
            kind = next((w for w in ("micro", "blind") if w in words), "through")
            board.vias.append(
                Via(
                    net_of(node),
                    _xy(kicadgen.child(node, "at")),
                    float(kicadgen.atoms(kicadgen.child(node, "size"))[0]),
                    float(kicadgen.atoms(kicadgen.child(node, "drill"))[0]),
                    span(names),
                    kind,
                )
            )
        elif head == "footprint":
            fx, fy, *rot = (float(v) for v in kicadgen.atoms(kicadgen.child(node, "at")))
            ref = ""
            for prop in kicadgen.children(node, "property"):
                if str(prop[1]) == "Reference":
                    ref = str(prop[2])
            for pad in kicadgen.children(node, "pad"):
                px, py, *_ = (float(v) for v in kicadgen.atoms(kicadgen.child(pad, "at")))
                r = math.radians(rot[0] if rot else 0.0)
                at = (fx + px * math.cos(r) + py * math.sin(r), fy - px * math.sin(r) + py * math.cos(r))
                size = kicadgen.child(pad, "size")
                reach = max(_xy(size)) / 2 if size else 0.0
                names = [str(x) for x in kicadgen.atoms(kicadgen.child(pad, "layers") or ["layers"])]
                on = list(copper) if "*.Cu" in names else [n for n in names if n in copper]
                board.pads.append(Pad(ref, str(pad[1]), net_of(pad), at, reach, on, str(node[1])))
        elif head == "zone":
            net = net_of(node)
            for filled in kicadgen.children(node, "filled_polygon"):
                layer = str(kicadgen.atoms(kicadgen.child(filled, "layer"))[0])
                pts = [_xy(p) for p in kicadgen.children(kicadgen.child(filled, "pts"), "xy")]
                board.zones.append(Zone(net, layer, [pts]))
    board.nets = {t.net for t in board.tracks} | {v.net for v in board.vias} | {p.net for p in board.pads}
    board.nets.discard("")
    return board


ARC_STEPS = 64  # chords an arc of the outline is taken as


def _arc_halves(s: tuple, m: tuple, e: tuple) -> tuple[float, float]:
    """The lengths along the arc through start, mid and end: from start to mid, and from mid to end, each
    the radius times the angle it turns. 3 points in a line are 2 straight lengths."""
    d = 2 * (s[0] * (m[1] - e[1]) + m[0] * (e[1] - s[1]) + e[0] * (s[1] - m[1]))
    if abs(d) < EPS:
        return math.dist(s, m), math.dist(m, e)
    sq = [p[0] ** 2 + p[1] ** 2 for p in (s, m, e)]
    cx = (sq[0] * (m[1] - e[1]) + sq[1] * (e[1] - s[1]) + sq[2] * (s[1] - m[1])) / d
    cy = (sq[0] * (e[0] - m[0]) + sq[1] * (s[0] - e[0]) + sq[2] * (m[0] - s[0])) / d
    r = math.hypot(s[0] - cx, s[1] - cy)

    def turn(a: tuple, b: tuple) -> float:
        """The angle from a to b about the centre, the short way: each half of an arc turns under pi."""
        da = math.atan2(a[1] - cy, a[0] - cx)
        db = math.atan2(b[1] - cy, b[0] - cx)
        return abs((db - da + math.pi) % math.tau - math.pi)

    return r * turn(s, m), r * turn(m, e)


def _shoelace(points: list[tuple[float, float]]) -> float:
    pairs = zip(points, points[1:] + points[:1], strict=True)
    return abs(sum(a[0] * b[1] - b[0] * a[1] for a, b in pairs)) / 2


def _arc_points(s: tuple, m: tuple, e: tuple) -> list[tuple[float, float]]:
    """An arc through start, mid and end, as ARC_STEPS chords from start to end."""
    d = 2 * (s[0] * (m[1] - e[1]) + m[0] * (e[1] - s[1]) + e[0] * (s[1] - m[1]))
    if abs(d) < EPS:
        return [s, e]
    sq = [p[0] ** 2 + p[1] ** 2 for p in (s, m, e)]
    cx = (sq[0] * (m[1] - e[1]) + sq[1] * (e[1] - s[1]) + sq[2] * (s[1] - m[1])) / d
    cy = (sq[0] * (e[0] - m[0]) + sq[1] * (s[0] - e[0]) + sq[2] * (m[0] - s[0])) / d
    r = math.hypot(s[0] - cx, s[1] - cy)
    a0, am, a1 = (math.atan2(p[1] - cy, p[0] - cx) for p in (s, m, e))
    sweep, to_mid = (a1 - a0) % math.tau, (am - a0) % math.tau
    if to_mid > sweep:
        sweep -= math.tau
    angles = [a0 + sweep * i / ARC_STEPS for i in range(1, ARC_STEPS)]
    return [s, *((cx + r * math.cos(a), cy + r * math.sin(a)) for a in angles), e]


def _bezier_points(p0: tuple, p1: tuple, p2: tuple, p3: tuple) -> list[tuple[float, float]]:
    """A cubic curve through its 4 points, as ARC_STEPS chords from p0 to p3."""
    out = []
    for i in range(ARC_STEPS + 1):
        t = i / ARC_STEPS
        w = ((1 - t) ** 3, 3 * t * (1 - t) ** 2, 3 * t**2 * (1 - t), t**3)
        out.append(tuple(sum(wk * p[k] for wk, p in zip(w, (p0, p1, p2, p3), strict=True)) for k in (0, 1)))
    return out


def _placed(at: list[float]):
    """A footprint's point on the board: turned by its angle and moved to its place, as KiCad does."""
    fx, fy, *rot = at
    r = math.radians(rot[0] if rot else 0.0)
    return lambda p: (
        fx + p[0] * math.cos(r) + p[1] * math.sin(r),
        fy - p[0] * math.sin(r) + p[1] * math.cos(r),
    )


def _edge_shapes(root):
    """Each shape on Edge.Cuts, the board's own and those drawn inside a footprint, with the function
    that places its points on the board."""
    for node in root[1:]:
        if not isinstance(node, list) or not node:
            continue
        if node[0] == "footprint":
            place = _placed([float(v) for v in kicadgen.atoms(kicadgen.child(node, "at"))])
            shapes = [
                (s, place) for s in node[1:] if isinstance(s, list) and s and str(s[0]).startswith("fp_")
            ]
        elif str(node[0]).startswith("gr_"):
            shapes = [(node, lambda p: p)]
        else:
            continue
        for shape, place in shapes:
            layer = kicadgen.child(shape, "layer")
            if layer is not None and str(kicadgen.atoms(layer)[0]) == "Edge.Cuts":
                yield shape, place


def _area(root) -> tuple[float | None, str]:
    """The area inside the board's outline on Edge.Cuts, and for None the reason. Lines and arcs are
    joined end to end into closed outlines; the greatest is the board and the others its holes."""
    near = 1e-3
    areas: list[float] = []
    edges: list[list[tuple[float, float]]] = []
    for node, place in _edge_shapes(root):
        kind = str(node[0])[3:]
        at = {
            k: _xy(kicadgen.child(node, k))
            for k in ("start", "mid", "end", "center")
            if kicadgen.child(node, k)
        }
        pts = (
            [_xy(p) for p in kicadgen.children(kicadgen.child(node, "pts"), "xy")]
            if kind in ("poly", "curve")
            else []
        )
        if kind == "rect":  # an area, which a footprint's turn keeps
            (x0, y0), (x1, y1) = at["start"], at["end"]
            areas.append(abs(x1 - x0) * abs(y1 - y0))
        elif kind == "circle":
            areas.append(math.pi * math.dist(at["center"], at["end"]) ** 2)
        elif kind == "poly":
            areas.append(_shoelace(pts))
        elif kind == "line":
            edges.append([place(at["start"]), place(at["end"])])
        elif kind == "arc":
            edges.append([place(p) for p in _arc_points(at["start"], at["mid"], at["end"])])
        elif kind == "curve" and len(pts) == 4:
            edges.append([place(p) for p in _bezier_points(*pts)])
        else:
            return None, f"the outline on Edge.Cuts holds a {node[0]}, whose area is not taken"
    while edges:
        loop = edges.pop(0)
        while math.dist(loop[0], loop[-1]) > near:
            nxt = next(
                (e for e in edges if min(math.dist(loop[-1], e[0]), math.dist(loop[-1], e[-1])) <= near), None
            )
            if nxt is None:
                return None, f"the outline on Edge.Cuts does not close at {_p(loop[-1])}"
            edges.remove(nxt)
            loop += (nxt if math.dist(loop[-1], nxt[0]) <= near else nxt[::-1])[1:]
        areas.append(_shoelace(loop[:-1]))
    if not areas:
        return None, "the board has no outline on Edge.Cuts"
    areas.sort(reverse=True)
    return round(areas[0] - sum(areas[1:]), 6), ""


def netlist(board: Board) -> ratings.Netlist:
    """The board's parts and nets, as ratings.json is held to a netlist: a part is a footprint, a pin
    its pad."""
    parts: dict[str, ratings.Part] = {}
    nets: dict[str, list[ratings.Node]] = {}
    for pad in board.pads:
        if not pad.ref or not pad.net:
            continue
        part = parts.setdefault(pad.ref, ratings.Part(pad.ref, "", "", "", True))
        part.pins[pad.number] = pad.net
        nets.setdefault(pad.net, []).append(ratings.Node(pad.ref, pad.number, "", "passive", False))
    for name in board.nets:
        nets.setdefault(name, [])
    return ratings.Netlist(parts, nets)


def net_amps(project: ratings.Project, net: ratings.Netlist) -> dict[str, float]:
    """The current on each net: the sum of the currents ratings.json states for the pins on it, a part
    of 2 pins counted on both of its nets. A track that feeds 2 loads carries both (Kirchhoff's current
    law); where a source and its loads are all stated, the sum counts the current 2 times."""
    out: dict[str, float] = {}
    for key, amps in project.amps.items():
        ref, _, pin = key.partition(".")
        pins = net.parts[ref].pins
        for name in [pins[pin]] if pin else dict.fromkeys(pins.values()):
            out[name] = out.get(name, 0.0) + amps
    return out


MOST_SIDES = 10  # pieces a track's removal may leave and still be split every way; more take half the sum


def _copper_graph(board: Board, net: str) -> tuple[list[tuple], list[set[int]]]:
    """The items of 1 net's copper on every layer, and which touch which. An item is (shape, layers,
    track index or None, pad or None); a via and a pad stand on each of their layers."""
    items: list[tuple] = []
    for i, t in enumerate(board.tracks):
        if t.net == net:
            items.append((("seg", t.start, t.end, t.width / 2), {t.layer}, i, None))
    for p in board.pads:
        if p.net == net:
            items.append((("seg", p.at, p.at, p.reach), set(p.layers), None, p))
    for v in board.vias:
        if v.net == net:
            items.append((("seg", v.at, v.at, v.size / 2), set(v.layers), None, None))
    for z in board.zones:
        if z.net == net:
            items += [(("zone", poly), {z.layer}, None, None) for poly in z.polygons]
    near: list[set[int]] = [set() for _ in items]
    for a in range(len(items)):
        for b in range(a + 1, len(items)):
            if items[a][1] & items[b][1] and _meets(items[a][0], items[b][0]):
                near[a].add(b)
                near[b].add(a)
    return items, near


def _parts_without(near: list[set[int]], gone: int) -> dict[int, int]:
    """The piece each item lies in once item `gone` is taken away."""
    piece: dict[int, int] = {}
    for start in range(len(near)):
        if start == gone or start in piece:
            continue
        piece[start] = start
        todo = [start]
        while todo:
            for n in near[todo.pop()]:
                if n != gone and n not in piece:
                    piece[n] = start
                    todo.append(n)
    return piece


def stretch_amps(board: Board, stated: dict[str, float]) -> tuple[dict[int, float], dict[str, float]]:
    """The most current each track can carry, by its index in `board.tracks`, and the most on each net,
    for each net whose every pad has a stated current (`R5`, or `J6.1` for 1 pin) and whose copper is 1
    piece. There the currents in balance the currents out (Kirchhoff's current law), so a track carries
    at most the lesser of the currents on its 2 sides, and no track more than half the pins' sum. A track
    with 1 end on nothing carries nothing. Any other net is left out: its tracks keep the sum."""
    per_track: dict[int, float] = {}
    most: dict[str, float] = {}
    for net in sorted({t.net for t in board.tracks if t.net}):
        items, near = _copper_graph(board, net)
        groups: dict[int, tuple] = {}  # item -> the stated current its pad belongs to
        amps: dict[tuple, float] = {}
        for i, item in enumerate(items):
            p = item[3]
            if p is None:
                continue
            key = f"{p.ref}.{p.number}"
            gid = (key,) if key in stated else (p.ref,) if p.ref in stated else None
            if gid is None:
                break
            groups[i] = gid
            amps[gid] = stated[gid[0]]
        else:
            if not groups or len(set(_parts_without(near, -1).values())) != 1:
                continue
            half = sum(amps.values()) / 2
            most[net] = half
            for i, item in enumerate(items):
                if item[2] is None:
                    continue
                per_track[item[2]] = _track_bound(i, items, near, groups, amps, half)
    return per_track, most


def _track_bound(
    i: int, items: list[tuple], near: list[set[int]], groups: dict, amps: dict, half: float
) -> float:
    piece = _parts_without(near, i)
    sides = sorted({piece[n] for n in near[i]})
    if len(sides) <= 1:
        _, a, b, reach = items[i][0]
        at_a, at_b = ([_meets(("seg", e, e, reach), items[n][0]) for n in near[i]] for e in (a, b))
        stub = (all(at_a) and not any(at_b)) or (all(at_b) and not any(at_a))
        return 0.0 if stub else half
    if len(sides) > MOST_SIDES:
        return half
    held = [{gid for n, gid in groups.items() if piece.get(n) == s} for s in sides]
    best = 0.0
    for mask in range(1, 2 ** len(sides) - 1):
        one = set().union(*(held[k] for k in range(len(sides)) if mask >> k & 1))
        other = set().union(*(held[k] for k in range(len(sides)) if not mask >> k & 1))
        best = max(best, min(sum(amps[g] for g in one), sum(amps[g] for g in other)))
    return min(best, half)


# ---------------------------------------------------------------- findings


@dataclass
class Finding:
    status: str  # fail, not judged
    text: str
    source: str = ""

    @property
    def line(self) -> str:
        return f"{self.status} {self.text}" + (f" [{self.source}]" if self.source else "")


def _p(xy: tuple[float, float]) -> str:
    return f"({xy[0]:g}, {xy[1]:g})"


def _mm(value: float) -> str:
    """A least width or gap, up to the next micrometre: a limit is never printed under itself."""
    return f"{math.ceil(value * 1000 - 1e-6) / 1000:g}"


def _valid(board: Board, pack: Pack) -> str:
    """Why the current model does not hold for this board, or ''."""
    valid = pack.current["valid"]
    if board.thickness <= valid["board_over_mm"]:
        return f"the board is {board.thickness:g} mm thick"
    if board.area_mm2 is None:
        return board.area_why
    if board.area_mm2 <= valid["area_over_mm2"]:
        return f"the board's outline holds {board.area_mm2:g} mm2"
    return ""


def width_findings(
    board: Board, amps: dict[str, float], pack: Pack, per_track: dict[int, float] | None = None
) -> list[Finding]:
    """Each track of a net with a current, held to the least width that carries it: the track's own
    current where `stretch_amps` worked it out, else the net's."""
    per_track = per_track or {}
    out: list[Finding] = []
    nets = sorted({t.net for t in board.tracks if t.net})
    for name in [n for n in nets if n not in amps]:
        out.append(Finding("not judged", f"track width {name}: ratings.json states no current on it"))
    carrying = [n for n in nets if amps.get(n, 0.0) > 0]
    if not carrying:
        return out
    why = _valid(board, pack)
    if why:
        model = pack.current["valid"]
        text = f"track widths of {', '.join(carrying)}: {why}, and the model holds only over that"
        return [*out, Finding("not judged", text, pack.cite(model["where"]))]
    needs: dict[tuple[str, str, float], Need] = {}
    for i, track in enumerate(board.tracks):
        if amps.get(track.net, 0.0) <= 0:
            continue
        carried = per_track.get(i, amps[track.net])
        if carried <= 0:
            continue
        key = (track.net, track.layer, carried)
        if key not in needs:
            needs[key] = track_need(
                pack, carried, board.outer(track.layer), board.cu_um[track.layer], board.thickness
            )
            if needs[key].mm is None:
                out.append(
                    Finding("not judged", f"track width {track.net} on {track.layer}: {needs[key].why}")
                )
        need = needs[key]
        if need.mm is not None and track.width < need.mm - 1e-6:
            text = (
                f"track width {track.net} on {track.layer} from {_p(track.start)} to {_p(track.end)}: "
                f"{track.width:g} mm, limit {_mm(need.mm)} mm for {carried:.4g} A"
            )
            out.append(Finding("fail", text, pack.cite(need.where)))
    return out


# A .kicad_pcb holds a coordinate to 6 decimals of a mm (the boards under examples/, as KiCad and
# FreeRouting wrote them, hold no more). 2 tracks are parallel when their gap changes over their overlap by
# no more than that rounding can make: 4 ends, each off by half the grain in x and in y.
GRAIN_MM = 1e-6
PARALLEL_WITHIN_MM = 4 * math.hypot(GRAIN_MM / 2, GRAIN_MM / 2)


@dataclass
class Beside:
    """2 straight tracks side by side, seen over the stretch of the first that the second spans."""

    least: float  # the least gap over that stretch, mm, edge to edge
    most: float  # the greatest
    degrees: float  # the angle between them


def _side_by_side(a: Track, b: Track) -> Beside | None:
    """The gaps, edge to edge, between 2 straight tracks over the stretch of `a` that `b` spans, and the
    angle between them; None for 2 that do not overlap along `a` or cross over that stretch."""
    ax, ay = a.end[0] - a.start[0], a.end[1] - a.start[1]
    bx, by = b.end[0] - b.start[0], b.end[1] - b.start[1]
    la, lb = math.hypot(ax, ay), math.hypot(bx, by)
    if la < EPS or lb < EPS:
        return None
    ux, uy = ax / la, ay / la
    t0, t1 = ((p[0] - a.start[0]) * ux + (p[1] - a.start[1]) * uy for p in (b.start, b.end))
    lo, hi = max(min(t0, t1), 0.0), min(max(t0, t1), la)
    if hi - lo <= EPS:
        return None
    s0, s1 = ((p[0] - a.start[0]) * uy - (p[1] - a.start[1]) * ux for p in (b.start, b.end))
    ends = [s0 + (s1 - s0) * (t - t0) / (t1 - t0) for t in (lo, hi)]  # b's offset from a's line
    if min(ends) <= 0 <= max(ends):
        return None
    half = a.width / 2 + b.width / 2
    degrees = math.degrees(math.atan2(abs(ax * by - ay * bx), abs(ax * bx + ay * by)))
    return Beside(min(map(abs, ends)) - half, max(map(abs, ends)) - half, degrees)


def _made_mm2(pack: Pack, board: Board, track: Track) -> float | None:
    """A track's section as manufactured: its width less table 7-3's tolerance, by its foil's least
    thickness as manufactured (table 7-1). None where a table holds no row for its copper."""
    cu_um = board.cu_um[track.layer]
    made_um = next((m for d, m in pack.current["copper"]["rows"] if abs(d - cu_um) < 0.05), None)
    tol = _tolerance(pack, pack.th_um("outer" if board.outer(track.layer) else "inner", cu_um))
    if made_um is None or tol is None:
        return None
    share, most = tol
    return max(track.width * (1 - share), track.width - most) * made_um / 1000


def parallel_findings(
    board: Board, amps: dict[str, float], pack: Pack, per_track: dict[int, float] | None = None
) -> list[Finding]:
    """13.6.3g: 2 tracks with a current that run in parallel on 1 layer, closer than the pack's gap,
    are held as 1 conductor: the sum of their currents on the sum of their sections as manufactured.
    2 tracks at an angle that fail as 1 conductor are not judged, by name: the clause names no angle.
    Those that hold as 1 conductor hold whether or not they are in parallel."""
    par = pack.current.get("parallel")
    if par is None or _valid(board, pack):
        return []
    per_track = per_track or {}
    cur, model = pack.current, pack.current["model"]
    live = [
        (i, t, per_track.get(i, amps.get(t.net, 0.0)))
        for i, t in enumerate(board.tracks)
        if per_track.get(i, amps.get(t.net, 0.0)) > 0
    ]
    out: list[Finding] = []
    for n, (_, a, ia) in enumerate(live):
        for _, b, ib in live[n + 1 :]:
            side = _side_by_side(a, b) if a.layer == b.layer and a.net != b.net else None
            if side is None or side.least <= 0 or side.least >= par["under_mm"]:
                continue
            outer = board.outer(a.layer)
            rise, places = _rise(pack, board.thickness)
            need = (ia + ib) / cur["outer_share"] if outer else ia + ib
            sections = [_made_mm2(pack, board, t) for t in (a, b)]
            what = f"parallel tracks {a.net} and {b.net} on {a.layer} from {_p(a.start)} and {_p(b.start)}"
            if need > model["most_amps"] or None in sections:
                why = (
                    f"{need:.3g} A is over the model's {model['most_amps']:g} A"
                    if None not in sections
                    else ""
                )
                out.append(
                    Finding("not judged", f"{what}: {why or 'no row of table 7-1 or 7-3 holds its copper'}")
                )
                continue
            asked = area_for(need, rise, model)
            if sum(sections) >= asked - 1e-12:
                continue
            made = f"{sum(sections):.4g} mm2 as manufactured, limit {asked:.4g} mm2 for {ia + ib:.4g} A"
            if side.most - side.least > PARALLEL_WITHIN_MM:
                text = (
                    f"{what}, at {side.degrees:.3g} degrees, {side.least:g} to {side.most:g} mm apart: as 1 "
                    f"conductor {made}; 13.6.3g names no angle within which 2 tracks are in parallel"
                )
                out.append(Finding("not judged", text, pack.cite(par["where"])))
                continue
            where = [par["where"], *places, *([cur["outer_where"]] * outer), model["where"]]
            where += [cur["copper"]["where"], cur["tolerance"]["where"]]
            out.append(Finding("fail", f"{what}, {side.least:g} mm apart: {made}", pack.cite(*where)))
    return out


def _touch(a: tuple, b: tuple, c: tuple, d: tuple, reach: float) -> bool:
    """Segment ab and segment cd come within `reach` of each other."""
    if kicadgen._segments_cross(a, b, c, d):
        return True
    near = min(kicadgen._seg_dist(a, c, d), kicadgen._seg_dist(b, c, d))
    return min(near, kicadgen._seg_dist(c, a, b), kicadgen._seg_dist(d, a, b)) <= reach + 1e-6


def _pieces(board: Board, net: str, layer: str) -> tuple[list[tuple], dict[int, int]]:
    """The copper of 1 net on 1 layer, each item a shape, and the piece of copper each item lies in."""
    items: list[tuple] = []  # ("seg", a, b, half width) | ("dot", at, reach) | ("zone", polygon)
    for t in board.tracks:
        if t.net == net and t.layer == layer:
            items.append(("seg", t.start, t.end, t.width / 2))
    for p in board.pads:
        if p.net == net and layer in p.layers:
            items.append(("seg", p.at, p.at, p.reach))
    for z in board.zones:
        if z.net == net and z.layer == layer:
            items += [("zone", poly) for poly in z.polygons]
    parent = list(range(len(items)))

    def find(i: int) -> int:
        while parent[i] != i:
            parent[i] = parent[parent[i]]
            i = parent[i]
        return i

    for a in range(len(items)):
        for b in range(a + 1, len(items)):
            if _meets(items[a], items[b]):
                parent[find(a)] = find(b)
    return items, {i: find(i) for i in range(len(items))}


def _meets(x: tuple, y: tuple) -> bool:
    if x[0] == "zone" and y[0] == "zone":
        return any(kicadgen._inside_polygon(*p, y[1]) for p in x[1][:1])
    if x[0] == "zone" or y[0] == "zone":
        zone, seg = (x, y) if x[0] == "zone" else (y, x)
        return kicadgen._inside_polygon(*seg[1], zone[1]) or kicadgen._inside_polygon(*seg[2], zone[1])
    return _touch(x[1], x[2], y[1], y[2], x[3] + y[3])


def _wall(pack: Pack, stated: Wall | None, hdi: str | None) -> tuple[float, str] | None:
    """The via wall a board's vias are held to, um, and its source: the pack's where it holds for this
    board (an HDI wall where board-rules.json states, with `hdi`, that the board is built as HDI), the
    project's stated one, and the lesser of the 2 where both are."""
    walls: list[tuple[float, str]] = []
    own = pack.current.get("via_wall")
    if own is not None and (own.get("boards") != "hdi" or hdi is not None):
        built = f"; {PROJECT_FILE}: hdi: {hdi}" if own.get("boards") == "hdi" else ""
        walls.append((own["um"], f"{pack.document['number']}: {own['where']}{built}"))
    if stated is not None:
        walls.append((stated.um, f"{PROJECT_FILE}: via_wall {stated.um:g} um: {stated.source}"))
    return min(walls, key=lambda w: w[0]) if walls else None


def via_findings(
    board: Board, amps: dict[str, float], pack: Pack, stated: Wall | None = None, hdi: str | None = None
) -> list[Finding]:
    """The vias of each net with a current, in groups that join the same pieces of copper: a group
    carries the net's whole current, and holds as many vias as that asks. A via's wall is the pack's
    or the one `board-rules.json` states (`_wall`); a microvia is filled, and not judged. Refuses a
    stated wall of half a judged via's drill or more."""
    out: list[Finding] = []
    via_where = pack.current["via_where"]
    wall = _wall(pack, stated, hdi)
    live = sorted({v.net for v in board.vias if amps.get(v.net, 0.0) > 0})
    for via in board.vias:
        full = stated is not None and 2 * stated.um / 1000 >= via.drill - EPS
        if full and via.net in live and not board.microvia(via, pack):
            raise Refusal(
                f"{PROJECT_FILE}: via_wall: {stated.um:g} um fills the hole of the via of {via.net} at "
                f"{_p(via.at)}, drill {via.drill:g} mm: a wall is under half the drill"
            )
    for name in live:
        micro = [v for v in board.vias if v.net == name and board.microvia(v, pack)]
        if micro:
            filled = pack.current["microvia"]["where"]
            text = (
                f"microvias of {name}: {len(micro)} at {_p(micro[0].at)}, a filled via, "
                "whose section the pack rates not"
            )
            out.append(Finding("not judged", text, pack.cite(filled)))
        vias = [v for v in board.vias if v.net == name and not board.microvia(v, pack)]
        if not vias:
            continue
        if wall is None:
            text = (
                f"vias of {name}: the pack states no copper of a via's wall for this board; state the fab's "
                f'in {PROJECT_FILE} as `via_wall`: {{"um": ..., "source": ...}}, or, for a board built as '
                f'HDI under 11.6, as `hdi`: {{"source": ...}}'
            )
            out.append(Finding("not judged", text, pack.cite(via_where, pack.current.get("via_read", ""))))
            continue
        filled = [v for v in vias if via_amps(pack, v.drill, board.thickness, wall[0]) is None]
        if filled:
            text = (
                f"vias of {name}: {wall[0]:g} um of wall fills the hole of the via at {_p(filled[0].at)}, "
                f"drill {filled[0].drill:g} mm, and a filled via is not rated"
            )
            out.append(Finding("not judged", text, wall[1]))
            continue
        why = _valid(board, pack)
        if why:
            text = f"vias of {name}: {why}, and the model holds only over that"
            out.append(Finding("not judged", text, pack.cite(pack.current["valid"]["where"])))
            continue
        layers = sorted({ly for v in vias for ly in v.layers}, key=board.copper.index)
        pieces = {ly: _pieces(board, name, ly) for ly in layers}
        groups: dict[frozenset, list[Via]] = {}
        for via in vias:
            joined = set()
            for ly in via.layers:
                items, root = pieces[ly]
                dot = ("seg", via.at, via.at, via.size / 2)
                joined |= {(ly, root[i]) for i, item in enumerate(items) if _meets(dot, item)}
            if len({ly for ly, _ in joined}) >= 2:  # a via that joins copper on 1 layer carries nothing
                groups.setdefault(frozenset(joined), []).append(via)
        for group in groups.values():
            each = min(via_amps(pack, v.drill, board.thickness, wall[0]) for v in group)
            asked = math.ceil(amps[name] / each - 1e-9)
            if len(group) < asked:
                first = group[0]
                rise, places = _rise(pack, board.thickness)
                text = (
                    f"vias {name} between {first.layers[0]} and {first.layers[-1]} at {_p(first.at)}: "
                    f"{len(group)}, limit {asked} for {amps[name]:g} A ({each:.3g} A each at {rise:.3g} C)"
                )
                source = pack.cite(via_where, *places, pack.current["model"]["where"])
                out.append(Finding("fail", text, f"{source}; {wall[1]}"))
    return out


# A rule's condition quotes a net name in '...' inside "...": KiCad's expressions have no escape for a
# quote, the file's strings read a backslash as one, and * and ? in a name match other nets.
UNHELD = "'\"\\*?"


@dataclass
class Rule:
    nets: tuple[str, str]
    layer: str
    mm: float
    volts: float
    source: str
    pack: str


def clearance_rules(
    board: Board, spans: dict[str, tuple[float, float]], pack: Pack
) -> tuple[str, dict[str, Rule], list[Finding]]:
    """KiCad rules for every pair of nets on the board with a voltage between them, on each copper
    layer: the rule file's text, its rules by name, and what is not judged."""
    lines = ["(version 1)"]
    rules: dict[str, Rule] = {}
    missing: list[Finding] = []
    known = []
    folded: dict[str, list[str]] = {}
    for name in board.nets:
        folded.setdefault(name.casefold(), []).append(name)
    for name in sorted(board.nets):
        bad = sorted(set(name) & set(UNHELD))
        twins = [n for n in folded[name.casefold()] if n != name]
        if name not in spans:
            missing.append(Finding("not judged", f"spacing of {name}: ratings.json states no voltage for it"))
        elif bad:
            held = "which a KiCad rule's condition cannot hold"
            missing.append(
                Finding("not judged", f"spacing of {name}: its name holds {' '.join(bad)}, {held}")
            )
        elif twins:
            text = f"a KiCad rule's condition takes it for {', '.join(twins)}, as it reads no case"
            missing.append(Finding("not judged", f"spacing of {name}: {text}"))
        else:
            known.append(name)
    for i, a in enumerate(known):
        for b in known[i + 1 :]:
            volts = between(spans[a], spans[b])
            if volts <= 0:
                continue
            for layer in board.copper:
                kind = "outer" if board.outer(layer) else "inner"
                need = spacing_need(pack, kind, board.cu_um[layer], volts)
                if need.mm is None:
                    missing.append(Finding("not judged", f"spacing {a} to {b} on {layer}: {need.why}"))
                    continue
                name = f"{pack.name} {len(rules) + 1}"
                rules[name] = Rule((a, b), layer, need.mm, volts, pack.cite(need.where), pack.name)
                ab, ba = (
                    f"A.NetName == '{a}' && B.NetName == '{b}'",
                    f"A.NetName == '{b}' && B.NetName == '{a}'",
                )
                both = f"({ab}) || ({ba})"
                lines.append(
                    f'(rule "{name}"\n\t(layer "{layer}")\n\t(condition "{both}")\n'
                    f"\t(constraint clearance (min {need.mm:g}mm)))"
                )
    for net in sorted({n for r in rules.values() for n in r.nets}):
        lines.append(
            f'(rule "{witness(pack.name, net)}"\n\t(condition "A.NetName == \'{net}\'")\n'
            f"\t(constraint assertion \"A.NetName != '{net}'\"))"
        )
    return "\n".join(lines) + "\n", rules, missing


def witness(pack: str, net: str) -> str:
    """The rule that fails on every item of `net`: KiCad names it in its report only if it read the
    net's name in a condition, as each clearance rule of the net quotes it."""
    return f"{pack} reads {net}"


WITNESS_RE = re.compile(r"^Assertion failure \(rule '(.*)'\)$")
RULE_RE = re.compile(r"\(rule '([^']*)' clearance [\d.]+ mm; actual ([\d.]+) mm\)")


def clearance_findings(report: dict, rules: dict[str, Rule]) -> list[Finding]:
    """The violations of a KiCad report that break a rule of `clearance_rules`, 1 line each. Raises
    RuntimeError when the report names no violation of a net's witness: KiCad did not read that net's
    rules, and their silence is no pass."""
    read = {
        m.group(1)
        for v in report.get("violations", [])
        if (m := WITNESS_RE.search(str(v.get("description"))))
    }
    unread = sorted({witness(r.pack, n) for r in rules.values() for n in r.nets} - read)
    if unread:
        raise RuntimeError(f"kicad-cli did not read the pack's rules: no violation of {', '.join(unread)}")
    out: list[Finding] = []
    for v in report.get("violations", []):
        found = RULE_RE.search(str(v.get("description", "")))
        if not found or found.group(1) not in rules:
            continue
        rule = rules[found.group(1)]
        pos = next((i["pos"] for i in v.get("items", []) if "pos" in i), None)
        at = f" at {_p((pos['x'], pos['y']))}" if pos else ""
        text = (
            f"clearance {rule.nets[0]} to {rule.nets[1]} on {rule.layer}{at}: {float(found.group(2)):g} mm, "
            f"limit {rule.mm:g} mm at {rule.volts:g} V"
        )
        out.append(Finding("fail", text, rule.source))
    return out


# ---------------------------------------------------------------- the run

NOT_CHECKED = (
    "not checked by any pack here: the gap in Z between layers, to a hole's wall, to the board's edge and "
    "between holes; the current through a pad or a pour, and through a plated pad's barrel as a path "
    "beside a via; 13.6.3g between 2 tracks of 1 net, on 2 layers, or 3 side by side"
)


LAYOUT_KEYS = ("layout", "connectors", "inside", "protectors", "ground", "power")


def project_keys(data: object) -> dict:
    """board-rules.json: a voltage pack (`pack`), layout packs (`layout`, tools/layoutrules.py), or both,
    with what the layout packs ask the project to state."""
    data = ratings._keys(PROJECT_FILE, data, (), ("pack", "via_wall", "hdi", "creepage", *LAYOUT_KEYS))
    if not any(k in data for k in ("pack", "layout", "creepage")):
        raise Refusal(f"{PROJECT_FILE}: names no pack: give `pack`, `layout`, `creepage` or more")
    if "layout" in data:
        ratings._names(f"{PROJECT_FILE}: layout", data["layout"])
    stated_wall(data)
    return data


def judge(project, out: Path, cli) -> tuple[str, list[Finding], list[str]]:
    """The board held to the packs its board-rules.json names: the packs' names for the report, the
    findings, and the notes. Refuses a file it does not take; raises RuntimeError when kicad-cli did
    not measure the gaps."""
    data = project_keys(ratings._json(project.dir / PROJECT_FILE))
    check_board(project.pcb.read_text(encoding="utf-8"), project.pcb.name)
    board = read_board(project.pcb.read_text(encoding="utf-8"))
    labels: list[str] = []
    findings: list[Finding] = []
    notes: list[str] = []
    for name in data.get("layout", []):
        import layoutrules

        path, label = find_pack(name, project.dir)
        lpack = layoutrules.read_pack(path)
        labels.append(label)
        notes.append(f"board rules: {label}, {lpack.document['number']} ({lpack.document['revision']})")
        notes += layoutrules.notes(board, lpack)
        findings += layoutrules.findings(board, lpack, data)
    if "creepage" in data:  # clearance and creepage to each net's working voltage: tools/creepage.py
        import creepage

        spans = _ratings(project, board).nets
        label, more, notes_c = creepage.judge(
            project, data["creepage"], project.pcb.read_text("utf-8"), spans
        )
        labels.append(label)
        findings += more
        notes += notes_c
    if "pack" not in data:
        return " + ".join(labels), findings, notes
    label, more, notes_v = judge_voltage(project, out, cli, data, board)
    return " + ".join([label, *labels]), more + findings, notes_v + notes


def _ratings(project, board: Board) -> ratings.Project:
    """The project's ratings.json, held to the board's nets."""
    stated = project.dir / "ratings.json"
    if not stated.is_file():
        raise Refusal(
            f"{PROJECT_FILE}: the voltage of each net and the current on it come from ratings.json, and "
            f"there is none beside the board: `workcenter ratings {project.dir} --init` writes one"
        )
    return ratings.read_project(stated, netlist(board))


def judge_voltage(project, out: Path, cli, data: dict, board: Board) -> tuple[str, list[Finding], list[str]]:
    """The board held to its voltage pack (`pack`): gaps, widths and vias, each via to the wall
    board-rules.json states (`via_wall`, `hdi`)."""
    path, label = find_pack(ratings._text(f"{PROJECT_FILE}: pack", data["pack"]), project.dir)
    wall, hdi = stated_wall(data)
    pack = read_pack(path)
    net = netlist(board)
    asked = _ratings(project, board)
    amps = net_amps(asked, net)
    notes = [f"board rules: {label}, {pack.document['number']} ({pack.document['revision']})", NOT_CHECKED]
    if not board.stated_stackup:
        notes.append(f"the board states no stackup: KiCad's own {DEFAULT_CU_UM:g} um on each copper layer")
    text, rules, findings = clearance_rules(board, asked.nets, pack)
    if rules:
        folder = out / "board-rules"
        folder.mkdir(parents=True, exist_ok=True)
        for f in project.dir.iterdir():
            if f.suffix in (".kicad_pcb", ".kicad_pro"):
                (folder / f.name).write_bytes(f.read_bytes())
        (folder / f"{project.pcb.stem}.kicad_dru").write_text(text, encoding="utf-8")
        report = folder / "drc.json"
        report.unlink(missing_ok=True)
        cmd = [cli.KICAD_CLI, "pcb", "drc", "--output", report, "--format", "json", "--severity-all"]
        proc = cli.run([*cmd, folder / project.pcb.name], cwd=folder)
        if proc.returncode not in (0, 5) or not report.is_file():
            raise RuntimeError(f"kicad-cli exited {proc.returncode} on the pack's gaps: {proc.stderr[-500:]}")
        findings = clearance_findings(cli.load_json(report), rules) + findings
    per_track, most = stretch_amps(board, asked.amps)
    if most:
        nets = ", ".join(sorted(most))
        notes.append(f"each track's current from its net's copper, every pad's current stated: {nets}")
    findings += parallel_findings(board, amps, pack, per_track)
    findings += width_findings(board, amps, pack, per_track) + via_findings(
        board, {**amps, **most}, pack, wall, hdi
    )
    return label, findings, notes


def gate(project, out: Path, strict: bool, cli) -> dict:
    """The DRC gate's part: red on a failure, and with --strict on what was not judged. `summary` goes
    after the gate's own; `failures` and `warnings` are printed 1 line each."""
    try:
        label, findings, notes = judge(project, out, cli)
    except (ValueError, OSError, RuntimeError) as exc:
        return {"red": True, "summary": "board rules: not run", "failures": [str(exc)], "warnings": []}
    fails = [f.line for f in findings if f.status == "fail"]
    unjudged = [f.line for f in findings if f.status != "fail"]
    return {
        "red": bool(fails) or (strict and bool(unjudged)),
        "summary": f"board rules {label}: {len(fails)} fail, {len(unjudged)} not judged",
        "pack": label,
        "failures": fails + (unjudged if strict else []),
        "warnings": [] if strict else unjudged,
        "notes": notes,
    }
