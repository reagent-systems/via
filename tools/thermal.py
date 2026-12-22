"""A part's junction temperature at every corner of the SIM gate (`sim/thermal.json`).

A project names each part that dissipates power, its part number, and the measure of a deck that
prints that power. The part's facts (the facts `workcenter ratings` reads) give its thermal figures,
the JEDEC board each was measured on and its greatest junction temperature, with their pages; the
project's rating pack gives the derated limit. For every run the gate judged, the deck as written and
each corner ngspice finished at its own temperature, the junction is the run's temperature as the
ambient plus the figure times the power: TJ = TA + RthetaJA x power (TI SPRA953D, section 1.1,
equation 1, page 2).

That sum is an estimate on the datasheet's test board, not on the project's board. SPRA953D calls its
use for a system board a misapplication with erroneous results (section 1.1, page 2): the test board
is the heat sink, and RthetaJA changes with it. A JEDEC 2s2p board gives a best case, a 1s board a
typical one, and as much as a 50 % RthetaJA variation comes of that choice alone (section 1.2, page 3).
EIA/JESD51 defines how RthetaJA is measured, not this estimate. So every judged part carries
`assumes`, which names the board of each figure it used. A theta_ja whose board the facts do not name may
be the 2s2p best case, and figure 1-1 (page 3) counts that 50 % shift from the 1s figure (SOIC 8 Cu, 216
and 108 C/W): the 1s figure is then 2 times it. So such a theta_ja is taken 2 times (TJ = TA + 2 x
RthetaJA x power), which is stricter than a named 2s2p or 1s0p figure taken once; its record names the
board `unnamed` and the margin (`margin`), and its line says so. Any other figure whose board the facts
do not name holds no part: SPRA953D bounds the board's effect on RthetaJA alone. A part held on theta_ja
on the 2s2p board is held on SPRA953D's best-case estimate, not a bound, with no margin: its record
(`no_margin`) and its line say so.

Where the project states the case, the board or the package top's temperature at a run's ambient
(`from`: measured, or computed as `workcenter copper` computes a board), the junction there is that
temperature plus the figure the project names times the power (SPRA953D, equations 4, 8 and 9); the
part's record (`stated`) and its line name the stated temperature and its source, and, where the facts
give theta_ja, the junction theta_ja gives at those runs and its board (`theta_ja_gives`). A stated
temperature not above its ambient, or a figure the facts lack, is set aside; a junction from theta_jb,
or under the one theta_ja gives on the 2s2p board, holds no part. The junction theta_ja gives on the 2s2p
board is SPRA953D's best-case estimate, not a bound; it is the floor the gate holds a stated
temperature's junction to, the only check on a number the project states. With theta_ja on 1s0p, on no
board, or no theta_ja, the stated temperature is checked against no board and holds no part. Equation 4
with a measured case gives a junction above the real one (section 2.2, page 7), but the gate cannot tell
a measured case from a written one, so a case is held to the floor too. A case the project states on a
heat sink (`heat_sink`, theta_jc only) is what RthetaJC was devised for (SPRA953D, section 2, page 6):
the sink is named with its Rtheta(CS) and Rtheta(SA), each above 0 C/W, and their source. Equation 5,
TJ = TA + (RthetaJC + Rtheta(CS) + Rtheta(SA)) x power (section 2.2, page 7), needs only the run's
ambient and the sink's 2 resistances, so it is worked at every run whose ambient is known: the greater
of equation 5 and what judged the run before it (equation 4 from a stated case, in place of the floor,
or theta_ja where no case is stated) judges, and a junction over the limit by equation 5 fails whatever
else is set aside. The record (`equation`) and the line name the equation that gave the worst junction,
with its section and page; a run equation 5 judged names theta_jc as its figure, and keeps what equation 1
or 4 gave there under `beside`, with the stated case it started from. Equation 6, RthetaJA in parallel
with that sum, is not taken: SPRA953D calls it more accurate only if RthetaJA is known for the system
configuration (section 2.2, page 7), and the facts' RthetaJA is the test board's, a misapplication on
a system board (section 1.1, page 2) and on 2s2p a best case (section 1.2, page 3). A run or a corner
the gate could not judge leaves the part not held and named as not judged.

The gate asks for the parts itself, in the reverse form (`asked_parts`, the owner's decision of
2026-12-17): every fitted part of the board is asked, but one the tool shows carries no heat that
matters (fewer than 2 nets that reach another part; a switch or a jumper by its footprint, its symbol
and its facts; a connector held by its contacts from its own facts, whose part number is its parts.csv
row's and whose rating is from a document its library keeps; a passive whose ratings line holds; a part
bounded from held facts and
ratings.json), and an asked part that no row of sim/thermal.json judges, and that the owner does not
accept there (`accepted`), fails. A part whose facts carry
`thermal`, a junction_max and 1 figure at least, and that the bound does not hold, is asked for its row
on 1 line that names its figures and the row to write. A row whose part number is not the board part's
fails, as judge() reads the facts by the row's number; a part with no number and no facts entry whose
pins are those of an entry with a figure may be that part, and is not judged. A part whose entry names
it by its symbol alone cannot be named by a row, which reads facts by number: the line says it needs a
number. A row under a reference the board does not fit is named, and not judged. With no schematic
(`from_decks`), an entry with a figure whose part number a deck names is asked for.

Standard library only, as the CLI is. No engine runs here: `tools/workcenter` runs the decks.
"""

from __future__ import annotations

import math
import re
from dataclasses import dataclass, field, replace
from pathlib import Path

import ratings
import simneeds
from simcorners import TEMP_MATCH

# The documents this file cites, by their ids in rules/references/index.json (`workcenter references rules`).
CITES = {
    "ti-spra953d": (
        "section 1.1, equation 1, page 2; section 1.2, page 3; section 2.2, equations 4, 5 and 6, page 7; "
        "section 3, equation 8, page 8; table 3-1, note 11, page 9; section 4, figure 4-1, page 10; section "
        "5.1, equation 9, page 11"
    ),
    "ecss-q-st-30-11c-rev2": "clause 3.2, page 12",
    "ti-slva079": "equation 11, page 11",
    "ti-slva477c": "section 2, the efficiency",
    "nasa-eee-inst-002": "section C1, table 4: a capacitor derated by its voltage",
    "ti-sllseg9c": "sections 6.1, 6.3, 6.4 and 6.5, pages 3 and 4: a clamp's heat below its working voltage",
}
PLAN_FILE = "thermal.json"
# What SIM prints when a project's decks ran and it has no sim/thermal.json: no junction was judged.
NO_PLAN = (
    "thermal: no part's junction is judged: sim/thermal.json is not there (the simulate skill, A part's "
    "temperature, step 3)"
)
# What SIM says of the board's parts when it cannot or need not read them (`asked` reads them).
NO_LIBRARY = (
    "thermal: the project has no library/facts, so no part of the board carries a thermal figure and none "
    "is asked for; `workcenter ratings` names the parts with no facts"
)
# The same with a plan: its rows are judged on library/facts, so they are not judged (M362).
NO_LIBRARY_PLANNED = (
    "thermal: the project has no library/facts, so no part of the board carries a thermal figure and none "
    "is asked for beyond the {count} sim/thermal.json names, which are not judged until library/facts "
    "holds their entries; `workcenter ratings` names the parts with no facts"
)
NO_SCHEMATIC = (
    "thermal: the project has no schematic, so it names no part of a board: only the parts sim/thermal.json "
    "names are judged"
)
# The schematic says which parts the rule asks: one that cannot be read leaves none known to be held.
UNREAD_BOARD = (
    "thermal: which parts of the board the rule asks is not known, so none is known to be judged: {why}"
)
# The facts say which parts are passives and bound the others: facts that cannot be read leave none known
# to be held.
UNREAD_POWER = (
    "thermal: which parts of the board the rule asks is not known, so none is known to be judged: {why}: "
    "correct the facts (the ratings skill)"
)
ROW = '"{ref}": {{"mpn": "{mpn}", "watts": "<deck>.<measure>", "source": "<how the deck gives its power>"}}'
JUNCTION = ratings.JUNCTION
FIGURES = ratings.FIGURES
# The figures that give the junction from a temperature other than the ambient's, which no deck gives,
# and where each one's method stands.
FROM = {
    "theta_jc": "the case's temperature (ECSS-Q-ST-30-11C Rev.2, clause 3.2, page 12; SPRA953D, section 2)",
    "theta_jb": "the board's temperature (SPRA953D, section 4)",
    "psi_jt": "the package top's temperature (SPRA953D, section 3)",
    "psi_jb": "the board's temperature (SPRA953D, section 5)",
}
# The temperature each of those figures starts from, as a project states it in `from`.
STATED = {"theta_jc": "case", "theta_jb": "board", "psi_jt": "package top", "psi_jb": "board"}
# How each of them gives the junction, and where the method stands.
METHOD = {
    "theta_jc": (
        "TJ = TC + theta_jc x power puts all of the power through the case, so the junction it gives is "
        "above the real one in a plastic package (SPRA953D, section 2.2, equation 4, page 7; "
        "ECSS-Q-ST-30-11C Rev.2, clause 3.2, page 12)"
    ),
    "theta_jb": (
        "TJ = TB + theta_jb x power; SPRA953D calls theta_jb useful for a first-pass estimation only, as "
        "it takes the board under the part as 1 uniform temperature, which is erroneous, and gives no "
        "bound on the junction it gives (section 4, page 10); psi_jb gives the junction from the board's "
        "temperature (section 5.1, equation 9, page 11)"
    ),
    "psi_jt": (
        "TJ = TC + psi_jt x power, TC the package top's temperature (SPRA953D, section 3, equation 8, page 8)"
    ),
    "psi_jb": "TJ = T(PCB) + psi_jb x power (SPRA953D, section 5.1, equation 9, page 11)",
}
# Why a heat sink is stated with theta_jc alone.
HEAT_SINK = (
    "a heat sink is stated with theta_jc only: RthetaJC was devised for a case on a heat sink (SPRA953D, "
    "section 2, page 6; section 2.2, equation 5, page 7), and psi_jt should not be used with one "
    "(section 3.2, page 10)"
)
# What a heat sink is stated with: SPRA953D's equation 5 is TJ = TA + (RthetaJC + Rtheta(CS) +
# Rtheta(SA)) x power (section 2.2, page 7).
SINK_KEYS = ("name", "theta_cs", "theta_sa", "source")
SINK_ASKED = (
    "SPRA953D's equation 5 asks for the heat sink's Rtheta(CS) and Rtheta(SA) (section 2.2, page 7): state "
    '{"name": ..., "theta_cs": C/W, "theta_sa": C/W, "source": ...}'
)
EQUATION_5 = "SPRA953D, section 2.2, equation 5, page 7"
# Why a heat sink with a resistance of 0 is refused: equation 5 would take the junction from the ambient
# through the case alone.
NO_RESISTANCE = "a heat sink with no resistance to the air is not a part; state the C/W of its datasheet"
# The equation that gave a junction on a heat sink, by its number, with its place.
EQUATIONS = {
    "1": "SPRA953D, section 1.1, equation 1, page 2",
    "4": "SPRA953D, section 2.2, equation 4, page 7",
    "5": EQUATION_5,
}
# What a part judged on theta_ja on the 2s2p board, taken once on a board with 2 inner planes, stands on.
NO_MARGIN = (
    f"held on theta_ja on {ratings.BOARDS['2s2p']} with no margin, the board having 2 inner copper layers "
    "or more: SPRA953D calls that board a best case, not a bound, and gives as much as a 50 % RthetaJA "
    "variation between the 1s and 2s2p boards (section 1.2, page 3)"
)
# The 2s2p board of JESD 51-7 carries 2 buried planes (SPRA953D, section 1.2, page 3: 2 signal layers and 2
# planes). A board of fewer inner copper layers is not that board: its theta_ja on 2s2p, the best case, is
# taken 2 times, as one on no named board is.
PLANES = 2
FEWER_PLANES = (
    "taken 2 times: {board}, not the 2 planes of the 2s2p board, whose figure SPRA953D calls a best case, as "
    "much as 50 % under the 1s board's (section 1.2, figure 1-1, page 3)"
)
# A theta_ja on a board the facts do not name is taken this many times: SPRA953D gives as much as a 50 %
# RthetaJA variation between the 1s and 2s2p boards (section 1.2, page 3), and figure 1-1 counts the
# shift from the 1s figure (SOIC 8 Cu: 216 C/W on 1s, 108 C/W on 2s2p, 50 %), so a 2s2p figure is as
# little as half the 1s one.
UNNAMED_MARGIN = 2.0
UNNAMED_SOURCE = "SPRA953D, section 1.2, figure 1-1, page 3"
UNNAMED_SAID = (
    "taken 2 times: SPRA953D gives as much as a 50 % RthetaJA variation between the 1s and 2s2p boards, the "
    "2s2p figure half the 1s one at that shift (section 1.2, figure 1-1, page 3: SOIC 8 Cu, 216 and 108 C/W)"
)


def ja_margin(term: dict, inner: int | None) -> tuple[float, str]:
    """How many times a part's theta_ja is taken, and why: 2 on no board its facts name, 2 on the 2s2p board
    when the project's board has fewer than 2 inner copper layers (`inner`; None: no board is read), else
    1 (SPRA953D, section 1.2, figure 1-1, page 3)."""
    board = term.get("boards", {}).get("theta_ja")
    if board is None:
        return UNNAMED_MARGIN, UNNAMED_SAID
    if board == "2s2p" and (inner is None or inner < PLANES):
        said = (
            "the project has no board to read its inner layers from"
            if inner is None
            else f"the board has {inner} inner copper layer{'' if inner == 1 else 's'}"
        )
        return UNNAMED_MARGIN, FEWER_PLANES.format(board=said)
    return 1.0, ""


MEASURE_RE = re.compile(r"([A-Za-z_]\w*)\.([A-Za-z_]\w*)")
WRITTEN = "as written"  # the label of the run of a deck as written


@dataclass(frozen=True)
class HeatSink:
    """What holds a case: its name, the interface's Rtheta(CS) and the sink's Rtheta(SA) in C/W, and
    where the 2 come from (SPRA953D, section 2.2, equation 5, page 7)."""

    name: str
    theta_cs: float
    theta_sa: float
    source: str

    def record(self) -> dict:
        return {
            "name": self.name,
            "theta_cs": self.theta_cs,
            "theta_sa": self.theta_sa,
            "source": self.source,
        }

    def said(self) -> str:
        return (
            f"{self.name}, theta_cs {self.theta_cs:g} C/W and theta_sa {self.theta_sa:g} C/W ({self.source})"
        )


@dataclass(frozen=True)
class Stated:
    """A case, board or top temperature the project states: the figure that starts from it, the
    temperature at each ambient in C, and where the number comes from."""

    figure: str
    celsius: dict[float, float]
    source: str
    heat_sink: HeatSink | None = None  # what holds the case, with theta_jc only


@dataclass(frozen=True)
class Part:
    ref: str
    mpn: str
    deck: str
    measure: str
    source: str
    stated: Stated | None = None


@dataclass(frozen=True)
class Plan:
    pack: str
    parts: dict[str, Part]
    accepted: dict[str, dict] = field(default_factory=dict)


# The owner's word on a part the tool cannot hold, because its datasheet gives no figure the rule needs (no
# junction_max, no theta_ja) or its kind takes none (a resistor or a switch of more than 2 pads, a relay): the
# part, its number, why, and who accepted it. The gate holds it to nothing, and prints the entry on its own
# line wherever it prints the board's thermal lines; an entry for a part the rule does not leave asked fails.
ACCEPT_KEYS = ("mpn", "reason", "by")


def _accepted(where: str, raw: object) -> dict[str, dict]:
    entries = ratings._object(where, raw, "part")
    out = {}
    for ref, entry in entries.items():
        at = f"{where}: {ref}"
        data = ratings._keys(at, entry, ACCEPT_KEYS)
        out[ref] = {key: ratings._text(f"{at}: {key}", data[key]) for key in ACCEPT_KEYS}
    return out


def read_accepted(sim_dir: Path) -> tuple[dict[str, dict], list[str]]:
    """The `accepted` entries of the project's sim/thermal.json: (entries, problems)."""
    path = sim_dir / PLAN_FILE
    if not path.is_file():
        return {}, []
    try:
        data = ratings._json(path)
        if not isinstance(data, dict) or "accepted" not in data:
            return {}, []
        return _accepted(f"{PLAN_FILE}: accepted", data["accepted"]), []
    except ratings.Refusal as exc:
        message = str(exc)
        return {}, [message if message.startswith(PLAN_FILE) else f"{PLAN_FILE}: {message}"]


def read_plan(sim_dir: Path, decks: list[str]) -> tuple[Plan | None, list[str]]:
    """The project's sim/thermal.json: (plan, problems). No file is no plan and no problem. A file of
    `accepted` entries alone holds no row."""
    path = sim_dir / PLAN_FILE
    if not path.is_file():
        return None, []
    try:
        data = ratings._keys(PLAN_FILE, ratings._json(path), ("pack",), ("parts", "accepted"))
        pack = ratings._text(f"{PLAN_FILE}: pack", data["pack"])
        accepted = _accepted(f"{PLAN_FILE}: accepted", data["accepted"]) if "accepted" in data else {}
        raw_parts = ratings._object(f"{PLAN_FILE}: parts", data.get("parts", {}), "part")
        if not raw_parts and not accepted:
            raise ratings.Refusal(f"{PLAN_FILE}: parts: 1 part at least is asked")
        parts = {}
        for ref, raw in raw_parts.items():
            where = f"{PLAN_FILE}: parts: {ref}"
            entry = ratings._keys(where, raw, ("mpn", "watts", "source"), ("from",))
            watts = ratings._text(f"{where}: watts", entry["watts"])
            m = MEASURE_RE.fullmatch(watts)
            if not m:
                raise ratings.Refusal(f"{where}: watts: `{watts}` is no deck.measure, as ldo.p_u1")
            deck, measure = m.groups()
            if deck not in decks:
                raise ratings.Refusal(
                    f"{where}: watts: `{deck}` is no deck of sim/; the decks are {', '.join(decks)}"
                )
            if measure != measure.lower():
                raise ratings.Refusal(
                    f"{where}: watts: ngspice prints a name in lower case, so `{measure}` is never measured"
                )
            mpn = ratings._text(f"{where}: mpn", entry["mpn"])
            source = ratings._text(f"{where}: source", entry["source"])
            stated = _stated(f"{where}: from", entry["from"]) if "from" in entry else None
            parts[ref] = Part(ref, mpn, deck, measure, source, stated)
    except ratings.Refusal as exc:
        message = str(exc)
        return None, [message if message.startswith(PLAN_FILE) else f"{PLAN_FILE}: {message}"]
    return Plan(pack, parts, accepted), []


def _stated(where: str, raw: object) -> Stated:
    """A part's `from`: {"figure": "psi_jb", "celsius": {"85": 101.5}, "source": "..."}, and with
    theta_jc `heat_sink`: what holds the case, with the 2 resistances it adds and their source."""
    data = ratings._keys(where, raw, ("figure", "celsius", "source"), ("heat_sink",))
    figure = data["figure"]
    if not isinstance(figure, str) or figure not in STATED:
        raise ratings.Refusal(
            f"{where}: figure: `{figure}` is no figure from a stated temperature; they are "
            f"{', '.join(STATED)}"
        )
    sink = None
    if "heat_sink" in data:
        if figure != "theta_jc":
            raise ratings.Refusal(f"{where}: heat_sink: {HEAT_SINK}; `from` names {figure}")
        raw_sink = data["heat_sink"]
        if not isinstance(raw_sink, dict):
            raise ratings.Refusal(f"{where}: heat_sink: {SINK_ASKED}")
        at = f"{where}: heat_sink"
        ratings._keys(at, raw_sink, SINK_KEYS)
        resistances = {}
        for key in ("theta_cs", "theta_sa"):
            resistances[key] = ratings._number(f"{at}: {key}", raw_sink[key], 0)
            if resistances[key] == 0:
                raise ratings.Refusal(f"{at}: {key}: 0 C/W: {NO_RESISTANCE}")
        sink = HeatSink(
            ratings._text(f"{at}: name", raw_sink["name"]),
            resistances["theta_cs"],
            resistances["theta_sa"],
            ratings._text(f"{at}: source", raw_sink["source"]),
        )
    temps = data["celsius"]
    if not isinstance(temps, dict) or not temps:
        raise ratings.Refusal(
            f'{where}: celsius: 1 ambient at least is asked, as {{"85": 101.5}}: the {STATED[figure]} '
            "temperature at that ambient, in C"
        )
    celsius: dict[float, float] = {}
    keys: dict[float, str] = {}
    for at, value in temps.items():
        try:
            ambient = float(at)
        except ValueError:
            ambient = math.nan
        if not math.isfinite(ambient):
            raise ratings.Refusal(f"{where}: celsius: `{at}` is no ambient in C")
        same = [k for a, k in keys.items() if abs(a - ambient) <= TEMP_MATCH]
        if same:
            raise ratings.Refusal(
                f"{where}: celsius: `{same[0]}` and `{at}` are the same ambient: state it once"
            )
        keys[ambient] = at
        celsius[ambient] = ratings._number(f"{where}: celsius: {at}", value, -273.15)
    return Stated(figure, celsius, ratings._text(f"{where}: source", data["source"]), sink)


def kind_of(facts: ratings.Facts) -> str:
    """A part's kind as a pack's rule names it: an integrated circuit by its family, `ic.linear`."""
    return f"ic.{facts.data['family']}" if facts.kind == "ic" else facts.kind


def rule_for(pack: ratings.Pack, kind: str) -> ratings.JunctionRule | None:
    return pack.junction_rule(kind)


# What a limit says where the facts leave out the one figure that could stand under a rule's bare temperature.
UNSAID_OPERATING = ", and its facts give no recommended operating junction (`junction_operating`)"


def limit(
    rule: ratings.JunctionRule, junction_max: float, operating: float | None = None
) -> tuple[float, str]:
    """The derated limit of a junction rated `junction_max`, and how it was found: the least of the
    terms the rule names, and never above the maker's own greatest: `junction_max`, or `operating`, the
    recommended operating junction, where the facts give one. A rule that names a temperature alone takes
    nothing from the maker's figure, so facts that give no operating junction are named in the line."""
    own = junction_max if operating is None else min(junction_max, operating)
    bare = rule.share is None and rule.below is None
    terms = []
    if rule.celsius is not None:
        terms.append((rule.celsius, f"{rule.celsius:g} C"))
    if rule.share is not None:
        terms.append((rule.share * junction_max, f"{rule.share:g} x {junction_max:g} C"))
    if rule.below is not None:
        terms.append((junction_max - rule.below, f"{junction_max:g} C - {rule.below:g} C"))
    value = min(t[0] for t in terms)
    if value > own + ratings.EPS:
        return own, f"{own:g} C, the maker's own greatest, under {value:g} C"
    if len(terms) == 1:
        return value, f"{value:g} C" + (UNSAID_OPERATING if bare and operating is None else "")
    names = [t[1] for t in terms]
    return value, f"{value:g} C, the least of {', '.join(names[:-1])} and {names[-1]}"


def _facts_of(facts: list[ratings.Facts], mpn: str) -> tuple[ratings.Facts | None, str]:
    """The entry that names a part number most closely, as `ratings` finds it: the number before a
    pattern. 2 entries that name it as closely leave the part unjudged."""
    close = [(f.speaks_of(mpn, "", ""), f) for f in facts]
    best = max((c for c, _ in close), default=0)
    if best == 0:
        return None, f"no facts entry names {mpn}: write one from its datasheet (the ratings skill)"
    named = [f for c, f in close if c == best]
    if len(named) > 1:
        return None, f"{len(named)} facts entries name {mpn} as closely: {', '.join(f.where for f in named)}"
    return named[0], ""


def celsius(temperatures: list[float]) -> str:
    """Temperatures as a line names them: `-20 C and 85 C`, `25 C, 60 C and 85 C`."""
    said = [f"{t:g} C" for t in sorted(temperatures)]
    return said[0] if len(said) == 1 else f"{', '.join(said[:-1])} and {said[-1]}"


def _at(label: str) -> str:
    return label if label == WRITTEN else f"at {label}"


def _unjudged(name: str, entry: ratings.Facts, part: Part) -> str | None:
    """Why a part with facts is not judged at all, or None when its facts give RthetaJA or the figure
    the project's stated temperature starts from."""
    term = entry.data.get("thermal")
    if term is None:
        return (
            f"{name} not judged: its facts ({entry.where}) give no thermal figure: write `thermal` from "
            "the datasheet's thermal table"
        )
    if part.stated:
        figure = part.stated.figure
        if figure not in term and "theta_ja" not in term:
            return (
                f"{name} not judged: sim/thermal.json names {figure} in `from`, and its facts "
                f"({entry.where}) give no {figure}"
            )
        return None
    if "theta_ja" in term:
        return None
    given = [f for f in FIGURES if f in term]
    said = [f"{given[0]} gives the junction from {FROM[given[0]]}"] + [
        f"{g} from {FROM[g]}" for g in given[1:]
    ]
    either = {1: "it", 2: "either"}.get(len(given), "one")
    return (
        f"{name} not judged: its facts give {' and '.join(given)}, and no theta_ja: "
        f"{', and '.join(said)}; state {either} in sim/thermal.json's `from`, with its source"
    )


def _board(figure: str, term: dict, inner: int | None = None) -> str:
    """Where a figure was measured, as a failure line says it."""
    boards = term.get("boards", {})
    if figure not in boards:
        return f"{figure} on no board its facts name" + (f", {UNNAMED_SAID}" if figure == "theta_ja" else "")
    said = f"{figure} on {ratings.BOARDS[boards[figure]]} ({ratings._p(boards['page'])})"
    margin, why = ja_margin(term, inner) if figure == "theta_ja" else (1.0, "")
    return said + (f", {why}" if margin != 1.0 else "")


def assumes(figure: str, term: dict, inner: int | None = PLANES) -> str:
    """What a junction from 1 figure rests on: the board it was measured on (SPRA953D, table 3-1, note
    11, page 9) and the method (sections 1.1 to 5.1). `inner` is the project's board's inner copper
    layers (None: no board read), which sets whether a 2s2p theta_ja is taken 2 times (`ja_margin`)."""
    value, boards = term[figure], term.get("boards", {})
    if figure == "theta_ja" and figure in boards and ja_margin(term, inner)[0] != 1.0:
        return (
            f"theta_ja {value:g} C/W was measured on {ratings.BOARDS[boards[figure]]} "
            f"({ratings._p(boards['page'])}), {ja_margin(term, inner)[1]}; a board unlike the test board "
            "changes it (SPRA953D, section 1.1, page 2)"
        )
    if figure == "theta_ja":
        if figure not in boards:
            return (
                f"theta_ja {value:g} C/W: its facts name no JEDEC board it was measured on, so the junction "
                f"takes it 2 times: {UNNAMED_SAID.removeprefix('taken 2 times: ')}; a board unlike the test "
                "board changes it (SPRA953D, section 1.1, page 2)"
            )
        return (
            f"theta_ja {value:g} C/W was measured on {ratings.BOARDS[boards[figure]]} "
            f"({ratings._p(boards['page'])}): a 2s2p board gives a best case and a 1s0p board a typical one "
            "(SPRA953D, section 1.2, page 3); a board unlike the test board changes it (section 1.1, page 2)"
        )
    on = (
        f"was measured on {ratings.BOARDS[boards[figure]]} ({ratings._p(boards['page'])})"
        if figure in boards
        else "is on no JEDEC board its facts name, so it holds no part"
    )
    return f"{figure} {value:g} C/W {on}: {METHOD[figure]}"


def sink_assumes(term: dict) -> str:
    """What a junction of a case on a heat sink rests on (SPRA953D, section 2.2, page 7). Equation 6
    takes RthetaJA in parallel with RthetaJC + Rtheta(CS) + Rtheta(SA), which is under that sum, so
    equation 5 gives a junction no lower than equation 6 for any RthetaJA. Equation 6 is not taken: it
    is more accurate only if RthetaJA is known for the system configuration (section 2.2, page 7), and
    the facts' RthetaJA is the test board's, whose use for a system board SPRA953D calls a misapplication
    (section 1.1, page 2), a best case on 2s2p (section 1.2, page 3)."""
    ratio = (
        f" (here {term['theta_jc']:g} / {term['theta_ja']:g} = {term['theta_jc'] / term['theta_ja']:.3g})"
        if "theta_ja" in term
        else ""
    )
    return (
        "on a heat sink, equation 5 gives TJ = TA + (RthetaJC + Rtheta(CS) + Rtheta(SA)) x power, most "
        f"accurate where RthetaJC is small against RthetaJA{ratio}; at every run the greater of equation 5 "
        "and equation 4 from a stated case, or theta_ja where no case is stated, judges; equation 5 gives a "
        "junction no lower than equation 6, which SPRA953D calls more accurate for any combination if "
        "RthetaJA is known for the system configuration (section 2.2, page 7); equation 6 is not taken: the "
        "facts' RthetaJA is the test board's, whose use for a system board SPRA953D calls a misapplication "
        "(section 1.1, page 2), and on 2s2p a best case (section 1.2, page 3)"
    )


def _how(part: Part, term: dict, ambient: float) -> tuple[str, float] | None:
    """The figure a run's junction comes from and the temperature it starts from: the project's stated
    one at that ambient, else RthetaJA from the ambient, else None. A stated temperature not above its
    ambient is set aside (`_under`)."""
    if part.stated:
        for at, temp in part.stated.celsius.items():
            if abs(at - ambient) <= TEMP_MATCH and temp > at:
                return part.stated.figure, temp
    if "theta_ja" in term:
        return "theta_ja", ambient
    return None


def _under(part: Part) -> dict[float, float]:
    """The stated temperatures not above their own ambient, by ambient. Heat flows from the junction
    through the case and the board to the air (SPRA953D, section 4, figure 4-1, page 10), so a part that
    dissipates holds its case and board above the air: a statement at or under it is set aside."""
    if not part.stated:
        return {}
    return {at: temp for at, temp in part.stated.celsius.items() if temp <= at}


def _stated_at(row: dict) -> float | None:
    """The stated temperature a run stood on: the row's own start, or, where equation 5 judged the run,
    the one equation 4 started from beside it."""
    return row.get("from", (row.get("beside") or {}).get("from"))


def no_figure(entries: int) -> str:
    """What SIM says when no facts entry of the library carries a thermal figure."""
    return (
        f"thermal: no facts entry of library/facts carries a thermal figure ({entries} "
        f"entr{'y' if entries == 1 else 'ies'}), so no part of the board is asked for"
    )


def _by_ref(ref: str) -> tuple:
    """A board reference in the board's order: U2 before U10."""
    m = re.fullmatch(r"(\D*)(\d*)(.*)", ref)
    return (m.group(1), int(m.group(2)) if m.group(2) else -1, m.group(3))


def could_be(part: ratings.Part, hot: list[ratings.Facts]) -> list[ratings.Facts]:
    """The entries with a thermal figure that a part with no part number and no facts entry could be:
    those whose every pin number is a pin of the part. A part of 2 pins is no regulator of 5. A
    transistor names its pins by its ends in `transistors`, a diode in `diodes`; an entry that names no
    pin at all is no part's: read by `pins` alone, a transistor's entry named none, and every part with
    no number could be it. A connector's symbol draws a connector, which is no other kind of entry."""
    out = []
    # A part drawn by a symbol of KiCad's connector libraries (Connector, Connector_Generic, ...) is a
    # connector: it could be a connector's entry alone, never a transistor's of as many pins.
    connector = part.symbol.split(":")[0].startswith("Connector")
    for f in hot:
        if connector and f.kind != "connector":
            continue
        numbers = {n for p in f.data.get("pins", []) for n in p["numbers"]}
        for key in ("diodes", "transistors"):  # every end of a unit: a MOSFET's or a bipolar's
            numbers |= {
                n for unit in f.data.get(key, []) for end in unit.values() for n in ratings._ends(end)
            }
        if numbers and numbers <= set(part.pins):
            out.append(f)
    return out


BY_SYMBOL = (
    "which no row of sim/thermal.json can name: a row names a part by its number, and judge() reads the "
    "facts by that number. Give the part its number in parts.csv beside the schematic, and a facts entry "
    "that names that number (the ratings skill)"
)


def _by_symbol_only(entry: ratings.Facts) -> bool:
    """Whether a facts entry names its parts by their symbol alone, with no number and no pattern of one
    (the ratings skill's form for a part with no number): no row's part number speaks of it."""
    return not any(key in entry.data for key in ("mpn", "mpns", "match"))


def _names_its_part(row_mpn: str, mpn: str, entry: ratings.Facts | None, maybe: list) -> bool:
    """Whether a row's part number is the board part's: its number from the parts file; with none, a
    number its facts entry names; with no entry, a number an entry it could be names."""
    if mpn:
        return row_mpn == mpn
    if entry is not None:
        return entry.speaks_of(row_mpn, "", "") >= 2
    return any(f.speaks_of(row_mpn, "", "") >= 2 for f in maybe)


# The rule of the asked parts, in the reverse form (the owner's decision of 2026-12-17: nothing is
# recognised). Every fitted part of the board is asked, except a part the tool shows carries no heat that
# matters, by what the part is on the board (its pins' nets and its footprint), never by what it is called:
# - Exempt by nature (`exempt`): a part whose pins stand on fewer than 2 nets that reach another part (a
#   mounting hole, a fiducial, a test point, a logo: every current it passes enters and leaves at 1
#   potential, so P = sum of V x I = V x sum of I = 0); a switch or a jumper that is truly one: its
#   footprint is of KiCad's own switch, jumper, net-tie or battery-holder footprint libraries, its symbol
#   of KiCad's own switch or jumper libraries, and its facts, if any, call it a switch or a link. A part
#   on an IC's, a diode's or a transistor's package is never one by its symbol or its facts.
# - A connector (`is_connector`) is never exempt: it is held by its contacts from its own facts
#   (`connector_unheld`, `connector_held`), or asked.
# - A resistor, a capacitor, an inductor, a ferrite, a fuse or a crystal by its facts (`PASSIVE_LINES`),
#   on 2 pins (a crystal of KiCad's Crystal footprints) and no package of an IC, a diode or a transistor:
#   covered when `workcenter ratings`, from the held facts, holds (hold or accepted) the line its kind
#   names; where it does not, or fails it, the part is asked.
# - Every other part is held by (a), a row of sim/thermal.json judge() holds on a thermal figure of its
#   facts, its measure held to the floor `floors` works where one can be worked, or by (b), the bound
#   `bound` works from held ratings and facts alone: its greatest dissipation times theta_ja (2 times on
#   no named board, or on the 2s2p board on a board of fewer than 2 inner planes), from the greatest
#   ambient, under the limit. A part with neither fails, unless the owner accepts it in sim/thermal.json
#   (`accepted`, `ACCEPT_KEYS`).
# No wattage decides it: no document Via holds gives one under which a part's heat does not matter.
EXEMPT_FOOTPRINT_RE = re.compile(
    r"(?:Connector(?:_[\w.-]+)?|TerminalBlock(?:_[\w.-]+)?|Button_Switch_[\w.-]+|Jumper|NetTie|Battery):.+"
)
EXEMPT_SYMBOL_RE = re.compile(r"(?:Connector(?:_\w+)?|Switch|Jumper):.+|Device:(?:Battery\w*|NetTie\w*)")
EXEMPT_KINDS = ("connector", "switch", "link")
# KiCad's footprint libraries of an IC's, a diode's, an LED's, a transistor's or a module's package: a
# part on one is no passive and no connector, whatever its symbol or its facts call it.
PACKAGE_FOOTPRINT_RE = re.compile(
    r"(?:Package_\w+|Diode_\w+|Transistor_\w+|LED_\w+|Module\w*|RF_Module|OptoDevice|Sensor\w*|Converter_\w+|"
    r"Relay_\w+|Inductor_SMD_Wurth|Varistor|Fuse_\w+):.+"
)
# KiCad's footprint libraries of a resistor's or a relay's own package, which PACKAGE_FOOTPRINT_RE takes in:
# facts of a resistor or a switch on one are the part's own.
OWN_FOOTPRINT_RE = re.compile(r"(?:Relay_\w+|Resistor_\w+):.+")
# The ratings line that holds each passive kind's heat or its current, from its facts. ratings holds no
# power or current line of a capacitor: the packs Via holds (EEE-INST-002 section C1, table 4; ECSS-Q-ST-
# 30-11C Rev.2) derate a capacitor by its voltage, so its capacitor.voltage line is the one that counts;
# ratings holds no line of a crystal at all (tools/ratings.py, PASSIVE), so a crystal is covered by its
# facts read alone. Neither holds a ripple's or a drive's heat: the gate says so in its line. A link (a 0
# ohm part) and a switch off their own footprints are held by their current against their rated `amps`.
PASSIVE_LINES = {
    "resistor": ("resistor.power",),
    "capacitor": ("capacitor.voltage",),
    "inductor": ("inductor.heating",),
    "ferrite": ("ferrite.current",),
    "fuse": ("fuse.current",),
    "link": ("link.current",),
    "switch": ("switch.current",),
    # a thermistor at the least resistance its maker's table gives at the board's ambient (ratings)
    "thermistor": ("thermistor.current", "thermistor.power"),
    "crystal": (),
    # a varistor's heat is its leakage's while it stands inside its continuous voltage, at a temperature its
    # maker rates it at: the 3 lines hold it
    "varistor": ("varistor.power", "varistor.voltage", ratings.WARMTH),
}
EVERY_LINE = ("varistor",)  # the kinds that every line above holds, where 1 of them holds another
JUDGED = ("hold", "accepted")  # the statuses of a ratings line that holds: a `fail` holds nothing
ASKED = "every fitted part but one the tool shows small"
# The roles of an IC's pin through which ratings takes no steady current (tools/ratings.py, NO_CURRENT),
# and a ground, which returns the currents the other pins take.
NO_CURRENT = ("input", "analog", "nc", "ground")
OUTPUT_ROLES = ("output", "io", "open_drain", "switched", "regulated", "feedback")


@dataclass(frozen=True)
class Held:
    """What the bound and the passives' lines read from ratings.json and `workcenter ratings`: its nets'
    volts, its parts' amps, the greatest ambient the project states and where, the pack, and the findings
    of ratings' judgement (None, with `why`, when ratings could not judge)."""

    volts: dict[str, tuple[float, float]]
    amps: dict[str, float]
    ambient: tuple[float, str] | None
    pack: ratings.Pack | None
    findings: list | None
    why: str = ""
    inner: int | None = None  # the board's inner copper layers (None: no board read), for `ja_margin`
    # the SHA256 of each file the project's library keeps beside its facts (a maker's document)
    documents: frozenset[str] = frozenset()
    # each net where `workcenter ratings` holds it (its report's `held`: a regulator's output by its
    # facts): the floors read a regulator's input from it, never a span the bound must have stated
    spans: dict = field(default_factory=dict)


def _library(part: ratings.Part) -> str:
    return part.symbol.split(":", 1)[0]


def _fp_library(part: ratings.Part) -> str:
    return part.footprint.split(":", 1)[0] if ":" in part.footprint else ""


def _reaching(net: ratings.Netlist, ref: str) -> list[str]:
    """The nets a part's pins stand on that hold a pin of another part."""
    part = net.parts[ref]
    return sorted({name for name in part.pins.values() if any(n.ref != ref for n in net.nets.get(name, []))})


def exempt(
    net: ratings.Netlist,
    ref: str,
    entry: ratings.Facts | None,
    footprints: frozenset[str] | None,
    symbols: frozenset[str] | None,
) -> str:
    """Why a part is not asked, or "": its pins stand on fewer than 2 nets that reach another part, or it
    is a switch or a jumper by its footprint, its symbol and its facts (the rule above; a connector is
    never exempt, and `asked_parts` takes it first)."""
    part = net.parts[ref]
    reaching = _reaching(net, ref)
    if len(reaching) < 2:
        on = (
            f"1 net that reaches another part, {reaching[0]}"
            if reaching
            else "no net that reaches another part"
        )
        return (
            f"its pins stand on {on}: every current it passes enters and leaves at 1 potential, so it "
            "dissipates nothing (a mounting hole, a fiducial, a test point, a logo)"
        )
    lib = _fp_library(part)
    if (
        EXEMPT_FOOTPRINT_RE.fullmatch(part.footprint)
        and footprints is not None
        and lib in footprints
        and EXEMPT_SYMBOL_RE.fullmatch(part.symbol)
        and (symbols is not None and _library(part) in symbols)
        and (entry is None or entry.kind.partition(".")[0] in EXEMPT_KINDS)
    ):
        return (
            f"a switch or a jumper: its footprint {part.footprint} is of KiCad's {lib} library "
            f"and its symbol {part.symbol} of KiCad's {_library(part)} library"
            + (f", and its facts ({entry.where}) call it a {entry.kind}" if entry is not None else "")
        )
    return ""


# A connector by what draws it: a symbol of KiCad's connector libraries, a footprint of its connector or
# terminal-block libraries, or facts of kind connector. No connector is exempt for lacking facts (the
# owner's word of 2026-12-18): a regulator drawn with a connector's symbol on a header's footprint, with
# no facts, passed as a connector. A connector is held only by facts of kind connector that name the part
# number of the board's parts.csv row for it, whose rated current per contact (`contact`) comes from the
# maker's document the library keeps, or one Via's references index holds (the SHA256 of its `source`),
# and with every contact through which a current flows stated in ratings.json and held (`connector_held`).
# A designer who writes a part number that is not the part fitted is outside what the tool can know.
CONNECTOR_SYMBOL_RE = re.compile(r"Connector(?:_\w+)?:.+")
CONNECTOR_FOOTPRINT_RE = re.compile(r"(?:Connector(?:_[\w.-]+)?|TerminalBlock(?:_[\w.-]+)?):.+")
CONNECTOR_FACTS = (
    "write its facts of kind connector under the part number of its parts.csv row, with `contact`, the "
    "maker's rated current per contact and its page, from the maker's document kept in library/ (`workcenter "
    "fetch`) or held by Via's references index (the source's sha256 is the document's), and state each "
    "contact's current in ratings.json as parts.{ref}.<pin>.amps"
)


def is_connector(part: ratings.Part, entry: ratings.Facts | None) -> bool:
    """Whether a part is a connector by its symbol, its footprint or its facts (`CONNECTOR_SYMBOL_RE`)."""
    if entry is not None:
        return entry.kind == "connector"
    return bool(
        CONNECTOR_SYMBOL_RE.fullmatch(part.symbol) or CONNECTOR_FOOTPRINT_RE.fullmatch(part.footprint)
    )


def ordering_kept(match: str, ordering: dict | None) -> bool:
    """Whether a `match` pattern is the maker's ordering code its facts give (M395): as long as the code,
    with no `*` or `[`, and every letter the code prints where it prints it; a blank `_` of the code is a
    place the buyer picks, which the pattern may fix or leave open with `?`. "*" or "TLV*" held a
    regulator drawn as a header."""
    if not ordering or any(c in match for c in "*[]"):
        return False
    code = ordering["code"]
    return len(code) == len(match) and all(c == "_" or c == m for c, m in zip(code, match, strict=True))


def connector_unheld(ref: str, mpn: str, entry: ratings.Facts | None, held: Held) -> str:
    """Why a connector's facts cannot hold it, or "": none, no parts.csv row, facts that do not name the
    row's part number (a pattern names it only as the document's ordering code, `ordering_kept`), no
    `contact`, or a source document the library does not keep."""
    step = CONNECTOR_FACTS.format(ref=ref)
    if entry is None:
        return f"a connector with no facts: no connector is exempt for lacking them: {step}"
    if not mpn:
        return (
            f"a connector with no parts.csv row: its facts ({entry.where}) cannot be shown to be the fitted "
            f"part's: write its row (Value, Footprint, MPN) in parts.csv beside the schematic; {step}"
        )
    close = entry.speaks_of(mpn, "", "")
    if close < 2:
        return (
            f"a connector whose facts ({entry.where}) name {entry.name}, and its parts.csv row {mpn}: {step}"
        )
    if close == 2 and not ordering_kept(entry.data["match"], entry.data.get("ordering")):
        return (
            f"a connector whose facts ({entry.where}) hold its parts.csv row {mpn} by the pattern "
            f"{entry.data['match']}, which is not the document's ordering code: a pattern holds a connector "
            'only as `ordering` {"code": the code as the maker\'s document prints it, a blank `_` for each '
            'place the buyer picks, "page"} gives it, kept letter for letter; else name the row\'s part '
            f"number as `mpn`: {step}"
        )
    if "contact" not in entry.data:
        return f"a connector whose facts ({entry.where}) give no rated current per contact: {step}"
    sha = entry.data["source"].get("sha256", "")
    if sha not in held.documents:
        kept = (
            f"no file of library/, and no document of Via's references index, has the SHA256 {sha[:12]}... "
            "its facts name"
            if sha
            else "they name no sha256"
        )
        return (
            f"a connector whose rated current per contact ({entry.source}) is from no document the library "
            f"keeps: {kept}: keep the maker's document in library/ (`workcenter fetch`) and write its sha256"
        )
    return ""


def passive_kind(part: ratings.Part, entry: ratings.Facts | None) -> str:
    """The passive kind of a part (a key of PASSIVE_LINES), or "": by its facts, on 2 pins (a crystal on
    a footprint of KiCad's Crystal library) and no package of an IC, a diode or a transistor."""
    if entry is None:
        return ""
    kind = entry.kind.partition(".")[0]
    own = kind == "varistor" and _fp_library(part) == "Varistor"  # KiCad's library of a varistor's body
    if PACKAGE_FOOTPRINT_RE.fullmatch(part.footprint) and not own:
        return ""
    if kind not in PASSIVE_LINES:
        return ""
    if kind == "crystal":
        return kind if _fp_library(part) == "Crystal" else ""
    # a 4-pad shunt's and a trimmer's facts name each pin (ratings.resistor_pins): its power line is
    # taken between its force pads or its ends
    pins = 4 if "terminals" in entry.data else 3 if "wiper" in entry.data else 2
    return kind if len(part.pins) == pins else ""


def covered(ref: str, kind: str, entry: ratings.Facts, held: Held) -> tuple[bool, str]:
    """Whether ratings holds a passive's line from its held facts: (covered, what is said)."""
    lines = PASSIVE_LINES[kind]
    if not lines:
        return True, (
            f"a {kind}: ratings holds no line of one; its facts ({entry.where}) are read, and its drive's "
            "heat is held by no line"
        )
    if held.findings is None:
        return (
            False,
            f"its {lines[0]} line is not held: `workcenter ratings` did not judge the board: {held.why}",
        )
    ids = set(lines)
    if held.pack is not None:
        ids |= {r.id for r in held.pack.rules if r.stress in lines}
    mine = [f for f in held.findings if f.part == ref and f.rule in ids]
    if "wiper" in entry.data:  # a trimmer's wiper line is its own: held, or the part is not covered
        mine += [f for f in held.findings if f.part == f"{ref}.{entry.data['wiper']['pin']}"]
    worked = [f for f in mine if f.status in JUDGED]
    # a line ratings fails holds nothing: the part is over a rating (its power, its voltage, its greatest
    # temperature), which the thermal rule does not pass as covered
    failed = [f for f in [*mine, *(f for f in held.findings if f.part == ref)] if f.status == "fail"]
    if failed:
        line = lines[0] if failed[0] in mine else failed[0].rule
        return False, f"ratings fails its {line} line: {failed[0].text}"
    whole, _, element = ref.partition("/")  # an element of a part of several: the air round the part
    air = [f for f in held.findings if element and f.part == whole and f.rule == "assembly.operating"]
    if element and not any(f.status in JUDGED for f in air):
        said = air[0].text if air else "ratings wrote no assembly.operating line of it"
        return False, f"ratings does not hold the operating temperature of {whole}: {said}"
    if kind in EVERY_LINE:
        stresses = {
            s: {s} | {r.id for r in (held.pack.rules if held.pack else ()) if r.stress == s} for s in lines
        }
        missing = [s for s, names in stresses.items() if not any(f.rule in names for f in worked)]
        if missing:
            why = next((f.text for f in mine if f.status not in JUDGED), "ratings wrote no such line of it")
            return False, f"ratings does not hold its {missing[0]} line: {why}"
    if worked:
        said = f"ratings holds its {lines[0]} line ({worked[0].status})"
        if kind == "capacitor":
            said += (
                "; ratings holds no ripple current of a capacitor, so its ripple's heat is held by no line"
            )
        return True, said
    why = next((f.text for f in mine), f"ratings wrote no {lines[0]} line of it")
    return False, f"ratings does not hold its {lines[0]} line: {why}"


def _ambient(held: Held) -> tuple[float, str] | None:
    return held.ambient


def _span(name: str | None, held: Held) -> tuple[float, float] | None:
    """A net's volts as ratings.json states them, the ground's 0, or None."""
    if name is None:
        return None
    if simneeds.GROUND_RE.fullmatch(name.rsplit("/", 1)[-1]):
        return (0.0, 0.0)
    return held.volts.get(name.lstrip("/"))


def _top(
    pin: dict, pins: list[dict], part: ratings.Part, held: Held, seen: tuple[str, ...] = ()
) -> float | None:
    """The greatest volts a pin can stand at: its net's in ratings.json, else its own absolute limit (a
    limit that follows another pin is that pin's greatest plus what it adds; of a list, the least), else
    None."""
    span = _span(part.pins.get(pin["numbers"][0]), held)
    if span:
        return span[1]
    if not isinstance(pin.get("abs"), list) or pin["name"] in seen:
        return None
    found = []
    for one in pin["abs"][1] if isinstance(pin["abs"][1], list) else [pin["abs"][1]]:
        if isinstance(one, dict):
            other = next((p for p in pins if p["name"] == one["pin"]), None)
            top = _top(other, pins, part, held, (*seen, pin["name"])) if other else None
            if top is None:
                return None
            found.append(top + one["plus"])
        else:
            found.append(float(one))
    return min(found) if found else None


# The step of a bound the facts and ratings.json cannot work: only (a), a deck's row, holds the part.
NO_BOUND = "no bound is worked"
# How a facts amps or an absolute limit the bound took could be narrowed: the keys ratings.json takes.
LOAD_STATED = ratings.LOAD_ROLES


def _rail(pin: dict, pins: list[dict], part: ratings.Part, held: Held) -> tuple[float, float] | None:
    """The least and greatest volts a supply pin can stand at: its net's span in ratings.json, else its own
    absolute limits (`_top`, and the low limit of its `abs` when that is a number), else None."""
    span = _span(part.pins.get(pin["numbers"][0]), held)
    if span:
        return span
    top = _top(pin, pins, part, held)
    if top is None or not isinstance(pin["abs"][0], (int, float)):
        return None
    return (min(float(pin["abs"][0]), top), top)


def _rail_net(net: ratings.Netlist, ref: str, name: str, entries: dict) -> bool:
    """Whether a net is a rail by what stands on it: a connector's pin with a source outside (its facts),
    or an IC's supply or regulated pin (the part's own: an enable tied to its own supply). A net
    ratings.json states is not one by that alone: a span is stated for any net."""
    for node in net.nets.get(name, []):
        other = entries.get(node.ref, ("", None))[1]
        if other is None:
            continue
        if other.kind == "connector" and any(
            p["outside"] == "source" and node.pin in p["numbers"] for p in other.data.get("pins", [])
        ):
            return True
        if other.kind == "ic" and any(
            p["role"] in ("supply", "regulated") and node.pin in p["numbers"] for p in other.data["pins"]
        ):
            return True
    return False


def _sink(
    net: ratings.Netlist, ref: str, pin: dict, part: ratings.Part, entries: dict, held: Held
) -> tuple[float | None, str]:
    """The greatest current that can enter an input or analog pin from its net, and how: (amps, how) or
    (None, why not). A datasheet types a sink pin (a constant-current driver's) as an input as often as
    not, so the role does not say the pin takes nothing: the net does. A capacitor, another IC's input,
    analog, open or ground pin, a supply or regulated pin (a pin tied to a rail takes its own input current)
    and a connector's pin with nothing or a source outside bring none; a connector's pin with a load outside
    brings the current ratings.json states for it; a resistor brings at most its far net's greatest volts
    over its least ohms; another IC's driving pin at most its current (ratings.json's, else its facts'
    `amps`). Any other part on the net (a connector, a diode, a transistor, a part with no facts) can bring
    a current nothing bounds."""
    name = part.pins.get(pin["numbers"][0])
    if name is None or simneeds.GROUND_RE.fullmatch(name.rsplit("/", 1)[-1]):
        return 0.0, ""
    if _rail_net(net, ref, name, entries):
        return 0.0, ""  # a pin tied to a rail takes its own input current; the rail's other parts load it
    total, how = 0.0, []
    for node in net.nets.get(name, []):
        if node.ref == ref:
            continue
        other = entries.get(node.ref, ("", None))[1]
        kind = other.kind if other is not None else ""
        if kind.startswith("capacitor") or kind in ("testpoint", "mechanical"):
            continue
        if kind == "resistor" and len(net.parts[node.ref].pins) == 2:
            ohms = ratings.part_value(net.parts[node.ref].value)
            far = next((n for p, n in net.parts[node.ref].pins.items() if p != node.pin), None)
            span = _span(far, held)
            if ohms and span is not None:
                amps = max(abs(span[0]), abs(span[1])) / (ohms * (1 - other.data["tolerance"]))
                total += amps
                how.append(f"{amps:.3g} A through {node.ref} from {far}")
                continue
            if ohms == 0:
                return None, f"{node.ref}, a link to {far}"
            if ohms and span is None:
                return None, f"{node.ref} to {far}, a net ratings.json states no volts on"
        if kind == "connector":
            # what its facts say stands behind the pin: nothing brings no current, and a source is a rail,
            # which a pin tied to takes its own input current from; a load brings the current ratings.json
            # states for the pin
            outside = next((p["outside"] for p in other.data.get("pins", []) if node.pin in p["numbers"]), "")
            key = f"{node.ref}.{node.pin}"
            if outside in ("nothing", "source"):
                continue
            if outside and key in held.amps:
                total += held.amps[key]
                how.append(f"{held.amps[key]:g} A from {key}, a {outside} outside")
                continue
            if outside:
                return None, f"STATE{key}"  # a load whose current ratings.json can state
            return (
                None,
                f"{node.ref} pin {node.pin} (a connector's, its facts say nothing of what stands behind it)",
            )
        if kind == "ic":
            theirs = next((p for p in other.data["pins"] if node.pin in p["numbers"]), None)
            if theirs is not None and theirs["role"] in (*NO_CURRENT, "supply", "regulated"):
                continue  # a pin tied to a rail takes its own input current
            if theirs is not None and theirs["role"] in OUTPUT_ROLES:
                key = f"{node.ref}.{node.pin}"
                amps = held.amps.get(key, theirs.get("amps"))
                if isinstance(amps, (int, float)):
                    total += amps
                    how.append(f"{amps:g} A from {node.ref} pin {theirs['name']}")
                    continue
        return None, f"{node.ref} pin {node.pin}" + (f" ({kind})" if kind else " (no facts)")
    return total, ", ".join(how)


def _most_watts(
    net: ratings.Netlist, entries: dict, ref: str, part: ratings.Part, entry: ratings.Facts, held: Held
) -> tuple[float | None, str, list[str]]:
    """The greatest heat a part can give, from held facts and ratings.json alone: (watts, how, what it took
    that ratings.json could state instead) or (None, what it lacks, []).

    An IC: the power in is the sum of each pin's volts times the current into it, which is the same sum with
    the volts taken from the part's lowest pin (ground or a negative supply), since the currents sum to 0;
    a pin's term is at most its greatest volts above that lowest times the current it takes. So each supply
    pin gives (its greatest volts - the part's least) x its greatest current (its facts' `amps`); each pin
    that gives or takes a load (output, io, open drain, switched, feedback) its current (ratings.json's on
    its pin, else its facts' `amps`) times the part's whole span (its greatest volts less its least); a
    regulated pin its current times the most it can drop from a supply: the greater of a supply's greatest
    less its own least and its own greatest less a supply's least (a negative regulator's |VI| - |VO|), its
    net's span from ratings.json, which must state it (a charger's cell stands under its set voltage); an
    input or analog pin what its net can bring into it (`_sink`) times that span. An open or ground pin takes
    no steady current. A digital part has no bound: the supply current its facts give is static, and its
    switching power (Cpd x V^2 x f) rests on a frequency no held fact states. A diode: its stated current
    times its forward voltage at a current no less, and its rated reverse voltage times its reverse current,
    for each unit; a clamp ratings holds under its standoff (its diode.standoff line holds), its standoff
    times its reverse current. A MOSFET: the most that stands across it (its rated VDS, or its 2 nets'
    spans) times its stated current. Any other kind has no bound."""
    kind, data = entry.kind, entry.data
    took: list[str] = []
    if kind == "ic":
        if data.get("family") == "digital":
            return (
                None,
                (
                    f"{NO_BOUND} for a digital part: the supply current its facts give is static, and its "
                    "switching power, Cpd x V^2 x f and its loads' C x V^2 x f, rests on a frequency no held "
                    "fact states"
                ),
                [],
            )
        pins = data["pins"]
        rails, total, said = [], 0.0, []
        for pin in pins:
            if pin["role"] != "supply":
                continue
            span = _rail(pin, pins, part, held)
            if span is None:
                return None, f"ratings.json states no volts on its supply pin {pin['name']}'s net", []
            amps = pin.get("amps")
            if not isinstance(amps, (int, float)):
                return (
                    None,
                    (
                        f"its facts ({entry.where}) give its supply pin {pin['name']} no `amps`: write the "
                        "datasheet's greatest supply current, with its page"
                    ),
                    [],
                )
            if _span(part.pins.get(pin["numbers"][0]), held) is None:
                took.append(f"{part.pins.get(pin['numbers'][0], pin['name'])}'s volts")
            rails.append((pin, span, amps))
        if not rails:
            return None, f"its facts ({entry.where}) give it no supply pin", []
        grounded = any(p["role"] == "ground" for p in pins)
        low = min([s[0] for _, s, _ in rails] + ([0.0] if grounded else []))
        top = max([s[1] for _, s, _ in rails] + ([0.0] if grounded else []))
        whole = top - low
        lowest = f" over {low:g} V, its lowest pin's least" if low != 0 else ""
        for pin, span, amps in rails:
            total += (span[1] - low) * amps
            said.append(f"{pin['name']} {span[1] - low:g} V{lowest} x {amps:g} A")
        for pin in pins:
            role = pin["role"]
            if role in ("nc", "ground", "supply"):
                continue
            if role in ("input", "analog"):
                amps, how = _sink(net, ref, pin, part, entries, held)
                if amps is None and how.startswith("STATE"):
                    key = how.removeprefix("STATE")
                    return (
                        None,
                        (
                            f"its {role} pin {pin['name']} stands on {part.pins.get(pin['numbers'][0])} with "
                            f"{key}, a "
                            "connector's pin with a load outside, which can bring it the load's current (a "
                            "sink "
                            f"pin's, which a datasheet may type as an input): state {key}'s amps in "
                            "ratings.json"
                        ),
                        [],
                    )
                if amps is None:
                    return (
                        None,
                        (
                            f"{NO_BOUND}: its {role} pin {pin['name']} stands on "
                            f"{part.pins.get(pin['numbers'][0])} with {how}, which can bring it a current no "
                            "held fact bounds (a sink pin's, which a datasheet may type as an input)"
                        ),
                        [],
                    )
                if amps:
                    total += whole * amps
                    said.append(f"{pin['name']} {whole:g} V x {amps:.4g} A ({how})")
                continue
            stated = [held.amps[f"{ref}.{n}"] for n in pin["numbers"] if f"{ref}.{n}" in held.amps]
            amps = sum(stated) if stated else pin.get("amps")
            key = f"{ref}.{pin['numbers'][0]}"
            if not isinstance(amps, (int, float)):
                # only the ways the facts' loader and ratings take: a switched pin's facts take no `amps`,
                # and ratings.json takes no feedback pin's load
                state = f", and ratings.json states none on {key}" if role in LOAD_STATED else ""
                ways = (["write the datasheet's greatest current of the pin, with its page"]
                        if "amps" in ratings.ROLES[role][1] else [])  # fmt: skip
                ways += ["state the pin's load in ratings.json"] if role in LOAD_STATED else []
                step = ", or ".join(ways)
                return (
                    None,
                    (f"its facts ({entry.where}) give its {role} pin {pin['name']} no `amps`{state}: {step}"),
                    [],
                )
            if not stated and role in LOAD_STATED:
                took.append(f"{key}'s load")
            rail = part.pins.get(pin["numbers"][0])
            if role == "regulated":
                span = _span(rail, held)
                if span is None:
                    return (
                        None,
                        (
                            f"ratings.json states no volts on {rail}, the net its regulated pin "
                            f"{pin['name']} "
                            "drives: state its span there, the least it stands at under load (a charger's "
                            "cell "
                            "at the start of its fast charge, a regulator's output in dropout or at its "
                            "limit)"
                        ),
                        [],
                    )
                fed = [s for p, s, _ in rails if p["name"] == pin.get("from")] or [s for _, s, _ in rails]
                drop = max([0.0] + [max(s[1] - span[0], span[1] - s[0]) for s in fed])
            else:
                # a pin that gives or takes a load stands anywhere between the part's lowest and highest pin,
                # or where its net is held: an open drain's pull-up can hold it at its own limit
                span = _span(rail, held)
                own = _top(pin, pins, part, held) if role == "open_drain" else None
                drop = max(
                    [whole] + ([span[1] - low] if span else []) + ([own - low] if own is not None else [])
                )
            total += drop * amps
            said.append(f"{pin['name']} {drop:g} V x {amps:g} A")
        return total, " + ".join(said), took
    if kind.startswith("diode"):
        units = len(data["diodes"])
        reverse = data.get("amps_reverse")
        if not isinstance(reverse, dict):
            return (
                None,
                (
                    f"its facts ({entry.where}) give no `amps_reverse`: write the datasheet's greatest "
                    "reverse "
                    'current, {"amps": <the MAX>, "volts": <the VR it is given at>, "celsius": <its '
                    "temperature, the hottest the datasheet gives>, "
                    '"page": <page>}'
                ),
                [],
            )
        rated = data.get("volts_standoff") if kind == "diode.clamp" else data.get("volts_reverse")
        if not isinstance(rated, (int, float)):
            return None, f"its facts ({entry.where}) give no rated reverse voltage (`volts_reverse`)", []
        back = rated * reverse["amps"]
        how = (
            f"{units} x ({rated:g} V, its rated reverse voltage, x {reverse['amps']:g} A, its reverse "
            f"current at {reverse['celsius']:g} C, {ratings._p(reverse['page'])}"
        )
        if kind == "diode.clamp":
            line = _line_of(ref, ("diode.standoff",), held)
            if line is None or line.status not in JUDGED:
                said = line.text if line is not None else "ratings wrote no diode.standoff line of it"
                return (
                    None,
                    (
                        f"ratings does not hold its diode.standoff line ({line.status if line else 'none'}: "
                        f"{said}): a clamp over its standoff conducts, and its heat is then its current "
                        "times "
                        "its clamping voltage"
                    ),
                    [],
                )
            return (
                units * back,
                how + "; a clamp ratings holds under its standoff passes no forward current)",
                [],
            )
        if ref not in held.amps:
            return None, f"ratings.json states no current through it (parts.{ref}.amps)", []
        amps = held.amps[ref]
        # the bound reads the greatest forward voltage at the least current no less than the stated one: a
        # typical row is no bound
        greatest = [r for r in voltage_rows(data.get("volts_forward")) if not r.get("typical")]
        over = [r for r in greatest if r["amps"] >= amps * (1 - FLOOR_SLACK)]
        forward = (
            min(over, key=lambda r: (r["amps"], -r["volts"]))
            if over
            else (max(greatest, key=lambda r: r["amps"]) if greatest else None)
        )
        if not isinstance(forward, dict):
            return (
                None,
                (
                    f"its facts ({entry.where}) give no `volts_forward`: write the datasheet's greatest "
                    "forward "
                    'voltage, {"volts": <the MAX>, "amps": <the IF it is given at>, "page": <page>}'
                ),
                [],
            )
        if forward["amps"] < amps * (1 - FLOOR_SLACK):
            return (
                None,
                (
                    f"its facts give volts_forward at {forward['amps']:g} A, under the {amps:g} A "
                    "ratings.json "
                    "states through it: write it at a current no less, from the datasheet's forward curve"
                ),
                [],
            )
        return (
            units * (amps * forward["volts"] + back),
            (
                f"{how} + {amps:g} A, the current ratings.json states, x {forward['volts']:g} V, its "
                "greatest "
                f"forward voltage at {forward['amps']:g} A, {ratings._p(forward['page'])})"
            ),
            [],
        )
    if kind == "transistor.mosfet":
        if ref not in held.amps:
            return None, f"ratings.json states no current through it (parts.{ref}.amps)", []
        amps, units = held.amps[ref], len(data["transistors"])
        volts, whose = data["volts_drain_source"], "its rated VDS"
        unit = data["transistors"][0]
        drain = _span(part.pins.get(ratings._ends(unit["drain"])[0]), held)
        source = _span(part.pins.get(ratings._ends(unit["source"])[0]), held)
        if units == 1 and drain and source:
            across = max(abs(drain[1] - source[0]), abs(source[1] - drain[0]))
            if across < volts:
                volts, whose = across, "the most its 2 nets' spans in ratings.json put across it"
        return (
            units * volts * amps,
            (f"{units} x {volts:g} V, {whose}, x {amps:g} A, the current ratings.json states"),
            [],
        )
    return None, f"{NO_BOUND} for a part of kind {kind}: only a row of sim/thermal.json judges one", []


def _line_of(ref: str, lines: tuple[str, ...], held: Held):
    """The finding of `workcenter ratings` on a part's line of these stresses (a pack's rule of one of them
    counts), or None."""
    if held.findings is None:
        return None
    ids = set(lines)
    if held.pack is not None:
        ids |= {r.id for r in held.pack.rules if r.stress in lines}
    return next((f for f in held.findings if f.part == ref and f.rule in ids), None)


def bound(
    ref: str,
    part: ratings.Part,
    entry: ratings.Facts | None,
    held: Held,
    net: ratings.Netlist,
    entries: dict,
) -> tuple[dict | None, str]:
    """A part shown under its limit by the tool alone (b): its greatest heat from held facts and
    ratings.json (`_most_watts`) times its facts' theta_ja (2 times on no board its facts name, or on the
    2s2p board when the project's board has fewer than 2 inner planes, as judge() takes it), from the
    greatest ambient the project states: (record, "") or (None, what it lacks). A diode's reverse current
    counts only at a temperature no lower than the junction the bound gives: a Schottky's grows many times
    over that span."""
    if entry is None:
        return None, "it has no facts"
    term = entry.data.get("thermal")
    if not isinstance(term, dict) or "theta_ja" not in term:
        if entry.kind in THERMAL_KINDS:
            return None, f"its facts ({entry.where}) carry no theta_ja"
        # Facts of a kind with no figure on an IC's, a diode's or a transistor's package call it what it is
        # not; on a resistor's or a relay's own footprint they are its own (a 4-pad shunt, a relay).
        on = (
            f", on {part.footprint}, a package of an IC, a diode or a transistor"
            if PACKAGE_FOOTPRINT_RE.fullmatch(part.footprint)
            and not OWN_FOOTPRINT_RE.fullmatch(part.footprint)
            else ""
        )
        return None, f"its facts ({entry.where}) are of kind {entry.kind}, which takes no thermal figure{on}"
    if held.ambient is None:
        return None, (
            'ratings.json states no ambient: write `"ambient": {"max": <the greatest C>, "source": ...}`'
        )
    watts, how, took = _most_watts(net, entries, ref, part, entry, held)
    if watts is None:
        return None, how
    ambient, where = held.ambient
    rule = held.pack.junction_rule(kind_of(entry)) if held.pack is not None else None
    rated = term["junction_max"]
    if rule is None:
        rated = min(rated, term.get("junction_operating", rated))
        most, said = rated, f"{rated:g} C, the part's own rating"
    else:
        most, said = limit(rule, rated, term.get("junction_operating"))
        said = f"{said} ({held.pack.name}, {rule.where})"
    margin, _ = ja_margin(term, held.inner)
    junction = ambient + margin * term["theta_ja"] * watts
    times = f"{margin:g} x " if margin != 1.0 else ""
    sum_said = f"{ambient:g} C ({where}) + {times}{term['theta_ja']:g} C/W x {watts:.4g} W = {junction:.4g} C"
    if junction > most:
        narrow = (
            f"; it took {', '.join(took)} from the facts' limits: state {'them' if len(took) > 1 else 'it'} "
            "in ratings.json to narrow the bound"
            if took
            else ""
        )
        return (
            None,
            f"its bound is over its limit: {sum_said}, over {said}, the greatest heat being {how}{narrow}",
        )
    reverse = entry.data.get("amps_reverse")
    if entry.kind.startswith("diode") and isinstance(reverse, dict) and reverse["celsius"] < junction:
        return None, (
            f"its facts give amps_reverse at {reverse['celsius']:g} C, under the {junction:.4g} C junction "
            "its bound gives, and a diode's reverse current grows with its junction: write amps_reverse at a "
            "temperature no lower, from the datasheet's reverse-current curve (its hottest row)"
        )
    read_once = (
        f"; read once: the facts {entry.where}" if "source" in entry.data and not entry.read_twice else ""
    )
    return {
        "watts": watts,
        "how": how,
        "junction": junction,
        "limit": most,
        "limit_source": said,
        "ambient": ambient,
        "margin": margin,
        "line": f"thermal {ref}: bounded at {junction:.4g} C, under {said}: {sum_said}; its greatest heat "
        f"{how}; {assumes('theta_ja', term, held.inner)}{read_once}",
    }, ""


# Path (c), the maker's operating ambient (the owner's brief of 2026-12-18): a part whose heat its own
# rated operation sets, not a drop the circuit chooses, is held when the board's greatest stated ambient
# is at or under its datasheet's operating ambient and ratings holds every one of its pins and its rated
# load. The kinds that may take it: an IC that regulates, switches and feeds no power (a module, a
# memory, a sensor, a microphone, a display), a relay, an LED at a current its own derating curve
# allows at that ambient, and a clamp (a TVS, an ESD array) that its nets hold under its working voltage
# (`clamp_held`). A part whose facts carry a junction figure is judged by junction, never here.
AMBIENT_KINDS = ("ic", "relay", "diode.led", "diode.clamp")
# The pin roles whose heat the circuit sets: what a regulator holds, a switch passes, a loop feeds back.
CIRCUIT_ROLES = ("regulated", "switched", "feedback")
DRIVE_ROLES = ("output", "io", "open_drain")
REFUSED_C = (
    "(c) {what}: the circuit sets its heat, so no ambient rating holds it; its junction is judged: choose a "
    "part whose maker prints a thermal figure, and write junction_max and theta_ja into its facts as "
    "`thermal` (the ratings skill)"
)
# A pin that feeds power: the netlist may be the fix as well as the part.
FED_FIX = (
    "; or change the netlist so the pin feeds no power: an LED through the resistor that sets its current, "
    "standing between the pin and the LED, and a supply from a rail, not from the pin"
)
UNKNOWN_C = (
    "(c) its pin {pin} on {name} reaches {who}; until then the tool cannot tell whether a power load stands "
    "there, and the part is not judged"
)
SUPPLIES_C = (
    "(c) its pin {pin} (role {role}) on {name} and the supply pin of {other} take power from {name}, and no "
    "part's facts hold {name} up: write the pin that feeds {name} in its part's facts by the role its "
    "datasheet gives it (regulated, switched or output); until then the tool cannot tell which feeds which, "
    "and the part is not judged"
)
# KiCad's symbol libraries of parts whose heat the circuit sets (a driver, a transistor array, a regulator,
# a power switch, a converter): such a part never takes (c), whatever its facts' family says.
CIRCUIT_SYMBOL_RE = re.compile(
    r"(?:Driver_\w+|Transistor_\w+|Regulator_\w+|Power_Management|Power_Protection|Converter_\w+|"
    r"Battery_Management|Amplifier_Audio|Motor\w*):.+"
)
# KiCad's symbol libraries of an IC, a transistor or a diode: facts of a connector, a relay or a passive
# never speak of a part drawn from one of them.
ACTIVE_SYMBOL_RE = re.compile(
    r"(?:Driver_\w+|Transistor_\w+|Regulator_\w+|Power_\w+|Converter_\w+|Battery_Management|Amplifier_\w+|"
    r"MCU_\w+|Interface\w*|Memory_\w+|Sensor\w*|RF_\w+|Logic_\w+|74xx\w*|4xxx\w*|CPU\w*|FPGA\w*|"
    r"Analog\w*|Timer\w*|Reference_\w+|Diode\w*|LED|Display_\w+|Audio|Video|Comparator|Motor\w*):.+"
)
PASSIVE_FACT_KINDS = ("connector", "relay", *PASSIVE_LINES)
# The roles of an IC's pin that may hold its net up: another part feeds the net, not the pin judged.
SOURCE_ROLES = ("regulated", "switched", "output", "io", "open_drain")
# The symbol libraries of copper that is no fitted part (a pad group, an electrode, a mark): a part drawn
# from any other of KiCad's libraries is a part, whatever its footprint says.
COPPER_SYMBOL_RE = re.compile(r"(?:Mechanical|Connector(?:_\w+)?|Jumper|NetTie|TestPoint\w*|Graphic):.+")
COPPER_FACT_KINDS = ("testpoint", "mechanical", "connector")
UNHELD_C = "(c) its operating ambient does not hold it: {why}"
CONTACT_STEP = (
    "write `contact` into its facts ({where}), the maker's rated current per contact with its page "
    "(and `derating` where the maker prints one), and state each contact's current in ratings.json as "
    "parts.{ref}.<pin>.amps"
)


def _other_nodes(net: ratings.Netlist, name: str, ref: str) -> list[ratings.Node]:
    return [n for n in net.nets.get(name, []) if n.ref != ref]


def _open(net: ratings.Netlist, name: str) -> bool:
    nodes = net.nets.get(name, [])
    return name.startswith("unconnected-(") or (len(nodes) == 1 and nodes[0].open)


def _role_of(entry: ratings.Facts, pin: str) -> str | None:
    return next((p["role"] for p in entry.data["pins"] if pin in p["numbers"]), None)


def takes_current(net: ratings.Netlist, entries: dict, name: str, ref: str) -> str:
    """The first part on a net, but `ref`, through which a steady current may leave it, as `R5 pin 1`;
    "" when only pins that take none stand there (an IC's input, analog or unconnected pin, a capacitor,
    a MOSFET's gate, a connector's pin with nothing behind it). A part with no facts may take any."""
    for node in _other_nodes(net, name, ref):
        entry = entries.get(node.ref, ("", None))[1]
        at = f"{node.ref} pin {node.pin}"
        if entry is None:
            return f"{at} (no facts)"
        kind = entry.kind
        if kind.startswith("capacitor") or kind in ("testpoint", "mechanical"):
            continue
        # an io pin of another IC is its input while this pin drives: CMOS takes no steady current there
        if kind == "ic" and _role_of(entry, node.pin) in ("input", "analog", "nc", "io"):
            continue
        if kind == "transistor.mosfet" and node.pin in [
            p for t in entry.data["transistors"] for p in ratings._ends(t["gate"])
        ]:
            continue
        if kind == "connector" and node.pin in [
            n for p in entry.data.get("pins", []) if p["outside"] == "nothing" for n in p["numbers"]
        ]:
            continue
        return at
    return ""


def _sourced(net: ratings.Netlist, entries: dict, name: str, ref: str) -> str:
    """Another part that may hold a net up, as `U2 pin 3`: a connector's pin with a source outside, an
    IC's regulated, switched or driving pin, a buck's switched pin behind its inductor, a transistor's
    channel, a rectifier; "" for none."""
    for node in _other_nodes(net, name, ref):
        entry = entries.get(node.ref, ("", None))[1]
        if entry is None:
            continue
        at = f"{node.ref} pin {node.pin}"
        if entry.kind == "inductor":
            buck = _bucked(net, entries, name, node.ref, ref)
            if buck:
                return buck
        if entry.kind == "connector" and node.pin in [
            n for p in entry.data.get("pins", []) if p["outside"] == "source" for n in p["numbers"]
        ]:
            return at
        if entry.kind == "ic" and _role_of(entry, node.pin) in SOURCE_ROLES:
            return at
        if entry.kind.startswith("transistor") and not _gate(node, entry):
            return at
        if entry.kind == "diode.rectifier":
            return at
    return ""


def _bucked(net: ratings.Netlist, entries: dict, name: str, coil: str, ref: str) -> str:
    """The switched pin of a buck regulator, not `ref`, at the other end of an inductor on a net, as `U4
    pin 4 behind L3`: the net is that buck's output, held up as by a regulated pin. "" for any other: a
    boost's inductor stands on its input, which it does not hold up."""
    for far in {n for n in net.parts[coil].pins.values() if n != name}:
        for node in _other_nodes(net, far, ref):
            entry = entries.get(node.ref, ("", None))[1]
            if (
                entry is not None
                and entry.kind == "ic"
                and entry.data.get("switching", {}).get("topology") == "buck"
                and node.pin in _switched(entry)
            ):
                return f"{node.ref} pin {node.pin} behind {coil}"
    return ""


def _switched(entry: ratings.Facts) -> list[str]:
    """The pins a switching regulator's inductor stands on: its switched pins, or the pin its facts'
    `switching` term names as its `node` (a high-side switch's SOURCE pins, which are its ground too)."""
    node = entry.data.get("switching", {}).get("node")
    return [
        n for p in entry.data["pins"] if p["role"] == "switched" or p["name"] == node for n in p["numbers"]
    ]


def _held_up(net: ratings.Netlist, entries: dict, name: str, ref: str, seen: frozenset = frozenset()) -> str:
    """Another part that holds a net up (`_sourced`), or a resistor from a net another part holds up, not
    the ground (a pull-up, an RC filter's resistor from a rail), as `R1 pin 2 from +3V3`; "" for none.
    Read only for a pin that drives nothing by its role: whether that pin may be what feeds its net."""
    direct = _sourced(net, entries, name, ref)
    if direct:
        return direct
    for node in _other_nodes(net, name, ref):
        part = net.parts[node.ref]
        if not _series(part, entries.get(node.ref, ("", None))[1]):
            continue
        far = next((n for p, n in part.pins.items() if p != node.pin), None)
        if far is None or far in seen or far == name or simneeds.GROUND_RE.fullmatch(far.rsplit("/", 1)[-1]):
            continue
        if _held_up(net, entries, far, ref, seen | {name}):
            return f"{node.ref} pin {node.pin} from {far}"
    return ""


def _series(part: ratings.Part, entry: ratings.Facts | None) -> bool:
    """A resistor of 2 pins (by its facts, or by KiCad's Device:R with none): a current passes it, set by
    it."""
    if entry is None:
        return part.symbol.startswith("Device:R") and len(part.pins) == 2
    return entry.kind == "resistor" and len(part.pins) == 2


def _behind(
    net: ratings.Netlist, entries: dict, name: str, ref: str, resistors: bool = True
) -> tuple[list[tuple[ratings.Node, bool]], list[tuple[str, bool]]]:
    """The pins a pin's current reaches from its net through parts in series: what passes a current whole
    (`_passes`: a link, a fuse, a ferrite, an inductor, a switch, a shunt, a transistor's channel, a
    rectifier) and a resistor, never into the ground nor into a net another part holds up (`_sourced`, a
    pull-up's rail). (each pin found, whether a resistor stands before it), (each part passed, the same)."""
    seen: set[str] = set()
    todo: list[tuple[str, bool]] = [(name, False)]
    found: list[tuple[ratings.Node, bool]] = []
    via: list[tuple[str, bool]] = []
    while todo:
        here, limited = todo.pop(0)
        if here in seen or here is None:
            continue
        seen.add(here)
        if here != name and _sourced(net, entries, here, ref):
            continue
        hidden = [n for n in _other_nodes(net, here, ref) if _unread(net, entries, n)]
        if here != name and hidden:
            # a part the tool cannot read may hold this net up: what stands past it is not known
            found += [(n, limited) for n in hidden]
            continue
        for node in net.nets.get(here, []):
            if node.ref == ref or node.ref in [v for v, _ in via]:
                continue
            part = net.parts[node.ref]
            entry = entries.get(node.ref, ("", None))[1]
            resistor = resistors and _series(part, entry) and not _passes(part, entry)
            if (_passes(part, entry) and not _gate(node, entry)) or resistor:
                via.append((node.ref, limited))
                todo += [
                    (n, limited or resistor)
                    for p, n in part.pins.items()
                    if p != node.pin and not simneeds.GROUND_RE.fullmatch(n.rsplit("/", 1)[-1])
                ]
            else:
                found.append((node, limited))
    return found, via


def _unread(net: ratings.Netlist, entries: dict, node: ratings.Node) -> str:
    """Why the tool cannot read what a pin of another part does to its net, or "": a part with no facts
    on 2 nets or more, a connector's pin its facts give no `outside`."""
    entry = entries.get(node.ref, ("", None))[1]
    at = f"{node.ref} pin {node.pin}"
    if entry is None:
        return f"{at}, a part with no facts: write its facts" if len(_reaching(net, node.ref)) >= 2 else ""
    if entry.kind == "connector" and not any(node.pin in p["numbers"] for p in entry.data.get("pins", [])):
        return (
            f"{at}, a connector's pin its facts ({entry.where}) give no `outside`: write what stands behind "
            "it (source, load or nothing) in its facts' `pins`"
        )
    return ""


def _power_fed(
    net: ratings.Netlist, entries: dict, name: str, ref: str, resistors: bool = True
) -> tuple[str, str]:
    """What makes a pin's net a power output's, through the parts in series behind it (`_behind`):
    another IC's supply pin, a connector's pin with a load behind it, an LED with no resistor before it,
    an inductor, a relay's coil, a transistor's channel. (that, ""); ("", the part the tool cannot read:
    one with no facts, a connector's pin whose facts say nothing of what stands behind it); ("", "")."""
    found, via = _behind(net, entries, name, ref, resistors)
    for other, _ in via:
        entry = entries.get(other, ("", None))[1]
        kind = entry.kind if entry is not None else ""
        if kind.startswith("transistor"):
            return f"the channel of {other}", ""
        if kind == "inductor" or (
            entry is None and re.fullmatch(r"Device:L(?:_\w*)?", net.parts[other].symbol)
        ):
            return f"the inductor {other}", ""
    unknown = next((why for why in (_unread(net, entries, n) for n, _ in found) if why), "")
    if unknown and not resistors:
        return "", unknown  # a pin that drives nothing: a part the tool cannot read may be the net's source
    for node, limited in found:
        entry = entries.get(node.ref, ("", None))[1]
        if entry is None:
            continue
        kind, at = entry.kind, f"{node.ref} pin {node.pin}"
        if kind == "ic" and _role_of(entry, node.pin) == "supply":
            return f"the supply pin of {at}", ""
        # a load reached only through a resistor takes what the resistor lets through, as an LED does: the
        # pin is then held by the current ratings.json states through it (`ambient_held`)
        if (
            kind == "connector"
            and not limited
            and node.pin
            in [n for p in entry.data.get("pins", []) if p["outside"] == "load" for n in p["numbers"]]
        ):
            return f"a load behind {at}", ""
        if kind == "diode.led" and not limited:
            return f"the led {node.ref}", ""
        if kind == "relay" and node.pin in entry.data["coil"]["pins"]:
            return f"the coil of {at}", ""
    return "", unknown


def _findings_of(held: Held, ref: str) -> list:
    return [f for f in held.findings or [] if f.part == ref or f.part.startswith(f"{ref}.")]


def ambient_held(
    ref: str,
    part: ratings.Part,
    entry: ratings.Facts,
    held: Held,
    net: ratings.Netlist,
    entries: dict,
) -> tuple[dict | None, str]:
    """Path (c): a part held by its maker's operating ambient, (record, "") or (None, why not). Refused
    for a part whose heat the circuit sets: an IC of a regulator's family or with a switching term, a pin
    that regulates, switches or feeds back, an output that feeds another part's supply or a load (the
    netlist says so whatever its kind says); a part of another kind. Not held where its facts give no
    `ambient`, the board states no ambient or one over the part's, ratings fails or does not judge a
    line of the part, a supply pin is not held inside its recommended range, an output's current is not
    stated or is over its rating (derated by the maker's curve where one is given)."""
    data, kind = entry.data, entry.kind
    if kind not in AMBIENT_KINDS:
        return None, REFUSED_C.format(what=f"its facts ({entry.where}) are of kind {kind}")
    if kind == "ic":
        if data["family"] in ratings.CIRCUIT_HEAT_FAMILIES or "switching" in data:
            return None, REFUSED_C.format(what=f"its facts ({entry.where}) make it a {data['family']}")
        if CIRCUIT_SYMBOL_RE.fullmatch(part.symbol):
            return None, REFUSED_C.format(
                what=f"its symbol {part.symbol} is of a library of drivers, transistors, regulators or power "
                "parts"
            )
        set_by = [p for p in data["pins"] if p["role"] in CIRCUIT_ROLES]
        if set_by:
            p = set_by[0]
            return None, REFUSED_C.format(what=f"its pin {p['name']} is of role {p['role']}")
        for p in (p for p in data["pins"] if p["role"] not in ("ground", "nc")):
            drives = p["role"] in DRIVE_ROLES
            for number in p["numbers"]:
                name = part.pins.get(number)
                if name is None or _open(net, name):
                    continue
                if not drives:
                    # a pin of any other role feeds its net when no other part holds the net up: a
                    # module's power out written as `supply` or `analog` is read by what it feeds. A
                    # resistor from a held rail (a pull-up, a filter's resistor) holds the net up too.
                    if _held_up(net, entries, name, ref):
                        continue
                fed, unknown = _power_fed(net, entries, name, ref, resistors=drives)
                said = f"its pin {p['name']} on {name}" + (
                    "" if drives else f" (role {p['role']}, and no other part holds {name} up)"
                )
                if fed and not drives and fed.startswith("the supply pin of "):
                    # 2 supply pins on a net no part's facts hold up: either may feed the other (a
                    # memory fed by its processor's own rail out, written `supply` in the processor's facts)
                    return None, SUPPLIES_C.format(pin=p["name"], role=p["role"], name=name, other=fed[18:])
                if fed:
                    return None, REFUSED_C.format(what=f"{said} feeds {fed}") + FED_FIX
                if unknown:
                    pin_said = p["name"] + ("" if drives else f" (role {p['role']})")
                    return None, UNKNOWN_C.format(pin=pin_said, name=name, who=unknown)
    if "ambient" not in data and kind == "diode.clamp":
        return None, UNHELD_C.format(why=f"its facts ({entry.where}) give no `ambient`: {CLAMP_KEYS}")
    if "ambient" not in data:
        return None, UNHELD_C.format(
            why=f"its facts ({entry.where}) give no `ambient`: write the datasheet's operating ambient "
            'maximum as {"max": <C>, "row": <the row as printed>, "page": <its page>} (the ratings skill)'
        )
    rated = data["ambient"]
    rated_said = f"{rated['max']:g} C ({rated['row']}, {entry.source}, {ratings._p(rated['page'])})"
    if held.ambient is None:
        return None, UNHELD_C.format(
            why='ratings.json states no ambient: write `"ambient": {"max": <the greatest C>, "source": ...}`'
        )
    ambient, where = held.ambient
    if ambient > rated["max"]:
        return None, UNHELD_C.format(
            why=f"the board's greatest ambient, {ambient:g} C ({where}), is over its operating ambient "
            f"{rated_said}"
        )
    if held.findings is None:
        return None, UNHELD_C.format(why=f"`workcenter ratings` did not judge the board: {held.why}")
    mine = _findings_of(held, ref)
    bad = next((f for f in mine if f.status == "fail"), None) or next(
        (f for f in mine if f.status == "not judged"), None
    )
    if bad is not None:
        said = "fails" if bad.status == "fail" else "does not judge"
        return None, UNHELD_C.format(why=f"ratings {said} its line: {bad.text}")
    share, how = ratings.derated(entry, ambient)
    curve = data.get("derating", {}).get("of")
    held_said: list[str] = []
    if kind == "ic":
        for p in data["pins"]:
            for number in p["numbers"]:
                name = part.pins.get(number)
                if name is None or _open(net, name):
                    continue
                label = f"pin {number} ({p['name']}) on {name}"
                if p["role"] == "supply":
                    if "operating" not in p:
                        return None, UNHELD_C.format(
                            why=f"its facts give its supply {label} no recommended range: write `operating`"
                        )
                    if not any(f.rule == "supply.range" and f.part == f"{ref}.{number}" for f in mine):
                        return None, UNHELD_C.format(why=f"ratings holds no supply range of its {label}")
                if p["role"] not in DRIVE_ROLES:
                    continue
                who = takes_current(net, entries, name, ref)
                if not who:
                    continue
                key = f"{ref}.{number}"
                if key not in held.amps:
                    return None, UNHELD_C.format(
                        why=f"its {label} drives {who}, and ratings.json states no current for it: state "
                        f"parts.{key}.amps with its source"
                    )
                if not isinstance(p.get("amps"), (int, float)):
                    return None, UNHELD_C.format(
                        why=f"its facts give its {label} no rated current: write `amps`, the datasheet's "
                        "greatest output current, with its page"
                    )
                most = p["amps"] * (share if curve == p["name"] and share is not None else 1.0)
                if curve == p["name"] and share is None:
                    return None, UNHELD_C.format(why=how)
                amps = held.amps[key]
                if amps > most + ratings.EPS:
                    return None, UNHELD_C.format(
                        why=f"its {label} carries {ratings.si(amps, 'A')} (ratings.json), over its rated "
                        f"{ratings.si(most, 'A')}" + (f", {how}" if curve == p["name"] else "")
                    )
                held_said.append(f"{label} {ratings.si(amps, 'A')} of {ratings.si(most, 'A')}")
        if not any(p["role"] == "supply" for p in data["pins"]):
            return None, UNHELD_C.format(why=f"its facts ({entry.where}) name no supply pin to hold")
    elif kind == "diode.led":
        if ref not in held.amps:
            return None, UNHELD_C.format(
                why=f"ratings.json states no current through it: state parts.{ref}.amps"
            )
        if "derating" not in data or share is None:
            return None, UNHELD_C.format(
                why=how
                or "its facts give no `derating` of amps_forward: an LED is held by its ambient only at a "
                "current its own curve rates there; write the curve with `workcenter curve`, or `thermal`"
            )
        most, amps = data["amps_forward"] * share, held.amps[ref]
        if amps > most + ratings.EPS:
            return None, UNHELD_C.format(
                why=f"it carries {ratings.si(amps, 'A')} (ratings.json), over the {ratings.si(most, 'A')} "
                f"its curve rates at the ambient: {how}"
            )
        line = _line_of(ref, ("diode.forward_current",), held)
        if line is None or line.status not in JUDGED:
            return None, UNHELD_C.format(why="ratings holds no forward current line of it")
        held_said.append(f"{ratings.si(amps, 'A')} of {ratings.si(most, 'A')} ({how})")
    elif kind == "diode.clamp":
        said, why = clamp_held(part, entry, held, ambient, rated)
        if why:
            return None, UNHELD_C.format(why=why)
        held_said.append(said)
    else:  # a relay
        lines = {f.rule for f in mine if f.status in JUDGED}
        if not {"relay.coil", "relay.contact"} <= lines:
            return None, UNHELD_C.format(why="ratings holds no relay.coil and relay.contact lines of it")
        held_said.append("its coil and its contacts")
    read_once = f"; read once: the facts {entry.where}" if not entry.read_twice else ""
    held_said = held_said or [f"{len(mine)} line{'s' if len(mine) != 1 else ''}"]
    return {
        "ambient": ambient,
        "rated": rated["max"],
        "line": f"thermal {ref}: held by its operating ambient: the board's greatest ambient {ambient:g} C "
        f"({where}) is at or under {rated_said}; ratings holds every line of it: "
        f"{', '.join(held_said)}{read_once}",
    }, ""


# A clamp (a TVS, an ESD array) is rated for surges, not for a steady load: below its working voltage
# (VRWM) it conducts only its reverse current, which its maker gives at a voltage and a temperature. Its
# steady heat is then at most that current times the volts across it, for each of its diodes, and its
# junction stands over the air by that heat times its theta_ja, taken 2 times as (b) takes a theta_ja on
# no named board. Over its working voltage, or forward, it conducts: the circuit sets its heat, and it
# is not held here. TI's TPD2E2U06 (SLLSEG9C, page 4): IIO under 10 uA at VRWM 5.5 V over the operating
# free-air range, TA to 125 C, RthetaJA 308.3 C/W (DCK): at most 55 uW a diode, under 0.07 C of rise.
CLAMP_KEYS = (
    "write `ambient` (the operating free-air row), `amps_reverse` (the greatest reverse current at its "
    "working voltage, over the operating range) and `theta_ja` (`value`, `row`, `page`) from its datasheet "
    "into its facts, or `thermal` for (b)"
)


def clamp_held(
    part: ratings.Part, entry: ratings.Facts, held: Held, ambient: float, rated: dict
) -> tuple[str, str]:
    """A clamp held by its operating ambient: (what is said, "") or ("", why not)."""
    data = entry.data
    if "amps_reverse" not in data or "theta_ja" not in data:
        return "", f"its facts ({entry.where}) do not bound its steady heat: {CLAMP_KEYS}"
    leak, theta = data["amps_reverse"], data["theta_ja"]
    if leak["celsius"] < ambient - ratings.EPS:
        return "", (
            f"its facts give its reverse current at {leak['celsius']:g} C ({ratings._p(leak['page'])}), "
            f"under the board's greatest ambient {ambient:g} C: write the figure the maker gives over its "
            "operating range"
        )
    watts, across = 0.0, []
    for i, unit in enumerate(data["diodes"], start=1):
        anode = {part.pins.get(p) for p in ratings._ends(unit["anode"])}
        cathode = {part.pins.get(p) for p in ratings._ends(unit["cathode"])}
        spans = [_span(n, held) for n in (*anode, *cathode)]
        if None in anode | cathode or None in spans:
            unstated = ", ".join(sorted(str(n) for n in anode | cathode if _span(n, held) is None))
            return (
                "",
                f"ratings.json states no volts for {unstated}, so the volts across its diode {i} are not "
                "known",
            )
        low_a = min(_span(n, held)[0] for n in anode)
        high_a = max(_span(n, held)[1] for n in anode)
        low_k = min(_span(n, held)[0] for n in cathode)
        high_k = max(_span(n, held)[1] for n in cathode)
        reverse, forward = high_k - low_a, high_a - low_k
        nets = f"{'/'.join(sorted(cathode))} to {'/'.join(sorted(anode))}"
        if forward > ratings.EPS:
            return "", (
                f"its diode {i} ({nets}) can stand {ratings.si(forward, 'V')} forward (ratings.json): it "
                "conducts, and the circuit sets its heat"
            )
        if reverse > data["volts_standoff"] + ratings.EPS:
            return "", (
                f"its diode {i} ({nets}) can stand {ratings.si(reverse, 'V')} (ratings.json), over its "
                f"working voltage {data['volts_standoff']:g} V ({entry.source}): it conducts there, and the "
                "circuit sets its heat"
            )
        if reverse > leak["volts"] + ratings.EPS:
            return "", (
                f"its diode {i} ({nets}) can stand {ratings.si(reverse, 'V')}, over the {leak['volts']:g} V "
                f"its facts give its reverse current at ({ratings._p(leak['page'])})"
            )
        watts += leak["amps"] * max(reverse, 0.0)
        across.append(ratings.si(max(reverse, 0.0), "V"))
    rise = 2 * theta["value"] * watts
    if ambient + rise > rated["max"] + ratings.EPS:
        return "", (
            f"its leakage's heat lifts its junction {rise:.3g} C over the board's greatest ambient "
            f"{ambient:g} C, past its operating ambient {rated['max']:g} C"
        )
    return (
        f"its steady heat is its reverse current, at most {ratings.si(leak['amps'], 'A')} at "
        f"{leak['volts']:g} V ({ratings._p(leak['page'])}) times {' and '.join(across)} across its "
        f"{len(across)} diode{'s' * (len(across) != 1)}, {ratings.si(watts, 'W')}, which lifts its junction "
        f"2 x {theta['value']:g} C/W x {ratings.si(watts, 'W')} = {rise:.2g} C over the air "
        f"({theta['row']}, {ratings._p(theta['page'])})",
        "",
    )


def connector_held(
    ref: str,
    part: ratings.Part,
    entry: ratings.Facts,
    held: Held,
    net: ratings.Netlist,
    entries: dict,
) -> tuple[bool, str]:
    """A connector held by its contacts (on any footprint): each pin on a net through which a current
    flows has its current stated in ratings.json, and ratings holds it under the maker's rated current
    per contact (derated at the ambient where the maker prints a curve). (held, what is said)."""
    if held.findings is None:
        return (
            False,
            f"a connector: its contacts are not held: `workcenter ratings` did not judge: {held.why}",
        )
    mine = {
        f.part: f for f in held.findings if f.rule == "connector.current" and f.part.startswith(f"{ref}.")
    }
    bad = next((f for f in mine.values() if f.status != "hold" and f.status != "accepted"), None)
    if bad is not None:
        said = "fails" if bad.status == "fail" else "does not judge"
        return False, f"a connector: ratings {said} its connector.current line: {bad.text}"
    carrying = []
    for number in sorted(part.pins, key=ratings._natural):
        name = part.pins[number]
        if _open(net, name):
            continue
        who = takes_current(net, entries, name, ref)
        if not who:
            continue
        if f"{ref}.{number}" not in mine:
            return False, (
                f"a connector: its pin {number} on {name} carries a current (through {who}) that "
                f"ratings.json does not state: state parts.{ref}.{number}.amps, and ratings holds it "
                f"against the rated current per contact of its facts ({entry.where})"
            )
        carrying.append(number)
    if not mine:
        return False, (
            f"a connector: no current of its contacts is stated: state each pin's as parts.{ref}.<pin>.amps "
            "in ratings.json"
        )
    for pin in (p for p in entry.data.get("pins", []) if p["outside"] == "source"):
        for number in (n for n in pin["numbers"] if f"{ref}.{n}" in mine):
            short = _drawn(net, entries, held, ref, number)
            if short:
                return False, f"a connector: {short}"
    rated = entry.data["contact"]
    return True, (
        f"a connector held by its contacts: ratings holds {len(mine)} contact current"
        f"{'s' if len(mine) != 1 else ''} under {rated['amps']:g} A per contact ({entry.source}, "
        f"{ratings._p(rated['page'])})"
    )


def _drawn(net: ratings.Netlist, entries: dict, held: Held, ref: str, number: str) -> str:
    """Why a connector's source pin's stated current is not what its net draws, or "": where it alone
    holds its net up, every current ratings.json states on the net and past what a current passes whole
    leaves through it (Kirchhoff's current law), so its stated current is no less than their sum, an IC's
    supply pin there counted by `_ic_draw`; a pin of another connector there that takes a current nothing
    states is not known. Several source pins of 1 connector on the net share it, each no less than the sum
    over their count, only where the maker rates its contacts with that many carrying at once (`loaded` of
    the facts' `contact`): ratings holds each to that rating. Without it each states the whole."""
    name = net.parts[ref].pins[number]
    if _sourced(net, entries, name, ref):
        return ""  # another part holds the net up too: the share of each is not read here
    found, _ = _beyond(net, entries, name, ref)
    drawn, said, counted = 0.0, [], set()
    for node in found:
        entry = entries.get(node.ref, ("", None))[1]
        part = net.parts[node.ref]
        key = f"{node.ref}.{node.pin}"
        if key in held.amps:
            amps = held.amps[key]
        elif len(part.pins) == 2 and node.ref in held.amps and node.ref not in counted:
            counted.add(node.ref)
            amps = held.amps[node.ref]
        elif entry is not None and entry.kind == "ic":
            # an IC's pins carry a role, not an `outside` (M394): a supply pin takes its facts' current,
            # and a linear regulator's passes on the loads stated beyond its regulated pins
            amps = _ic_draw(net, entries, held, node, entry, counted)
            if amps is None:
                continue
        else:
            connector = (entry is not None and entry.kind == "connector") or (
                entry is None and bool(EXEMPT_SYMBOL_RE.fullmatch(part.symbol))
            )
            outside = next(
                (
                    p.get("outside", "")
                    for p in (entry.data.get("pins", []) if entry else [])
                    if node.pin in p["numbers"]
                ),
                "",
            )
            if connector and outside != "nothing":
                return (
                    f"its pin {number} alone holds {name} up, and {node.ref} pin {node.pin} there takes a "
                    f"current ratings.json does not state: state parts.{key}.amps, so its sum is held "
                    "against "
                    f"the {ratings.si(held.amps[f'{ref}.{number}'], 'A')} stated through pin {number}"
                )
            continue
        drawn += amps
        said.append(f"{node.ref} pin {node.pin} {ratings.si(amps, 'A')}")
    stated = held.amps[f"{ref}.{number}"]
    mine = entries[ref][1].data
    beside = [
        n
        for p in mine["pins"]
        if p["outside"] == "source"
        for n in p["numbers"]
        if net.parts[ref].pins.get(n) == name and f"{ref}.{n}" in held.amps
    ]
    if drawn > stated + ratings.EPS and len(beside) > 1:
        beside.sort(key=ratings._natural)
        pins = f"its pins {', '.join(beside)} hold {name} up side by side"
        of_net = f"ratings.json states {ratings.si(drawn, 'A')} drawn from it ({', '.join(said)})"
        loaded = mine["contact"].get("loaded")
        if loaded is None or loaded["contacts"] < len(beside):
            rated = (
                f"rates it with {loaded['contacts']}" if loaded else "does not rate its contacts with several"
            )
            return (
                f"not judged: {pins}, and {of_net}: a share of it for each is the maker's to allow, and by "
                f"its facts ({entries[ref][1].where}) the maker {rated} carrying at once: write `loaded` "
                "into their `contact`, the row that gives the rated current with that many contacts "
                f"carrying, with its page, or state the whole through each (parts.{ref}.{number}.amps)"
            )
        if stated < drawn / len(beside) - ratings.EPS:
            return (
                f"{pins}, and {of_net}: {ratings.si(drawn / len(beside), 'A')} each, over the "
                f"{ratings.si(stated, 'A')} it states through pin {number}: state "
                f"parts.{ref}.{number}.amps as its share of what the net draws"
            )
        return ""
    if drawn > stated + ratings.EPS:
        return (
            f"its pin {number} alone holds {name} up, and ratings.json states {ratings.si(drawn, 'A')} drawn "
            f"from it ({', '.join(said)}), over the {ratings.si(stated, 'A')} it states through pin "
            f"{number}: "
            f"state parts.{ref}.{number}.amps as what the net draws"
        )
    return ""


def _ic_draw(
    net: ratings.Netlist, entries: dict, held: Held, node: ratings.Node, entry: ratings.Facts, counted: set
) -> float | None:
    """What an IC's pin takes from the net a connector's source pin alone holds up: a supply pin its
    facts' `amps` (1 time for pins of 1 name), and a linear regulator's supply the loads ratings.json and
    the facts state beyond its regulated pins (`_load_on`); None for any other pin, or one counted."""
    theirs = next((p for p in entry.data["pins"] if node.pin in p["numbers"]), None)
    if theirs is None or theirs["role"] != "supply" or (node.ref, theirs["name"]) in counted:
        return None
    counted.add((node.ref, theirs["name"]))
    amps = float(theirs.get("amps", 0.0))
    if _floor_kind(net.parts[node.ref], entry) == "linear":
        part = net.parts[node.ref]
        for out in (p for p in entry.data["pins"] if p["role"] == "regulated"):
            rail = next((part.pins[n] for n in out["numbers"] if n in part.pins), None)
            if rail is not None:
                amps += sum(a for _, a in _load_on(net, entries, node.ref, rail, held.amps))
    return amps


# Where the netlist fixes a current (the owner's word of 2026-12-18): a resistor, or resistors in series,
# between 2 nets whose volts ratings.json states pass at most the greatest volts across over the least
# resistance their facts give (value x (1 - tolerance)), by Ohm's law. A link, a fuse, a ferrite or an
# inductor in the chain is taken as 0 ohm, and a MOSFET's channel too: each only lowers the current. A
# diode or a bipolar transistor ends the chain: the netlist fixes no drop of a junction. A net between 2
# parts of the chain holds no other pin that may take a steady current (`_quiet`). A current ratings.json
# states under that figure for any part of the chain, or any pin of it, is refused with the figure: the
# bound and the floors read the stated current, and an understated one made a FET switching 1 ohm from 5 V
# look cool (M388).
CHAIN_KINDS = ("link", "fuse", "ferrite", "inductor")
UNDERSTATED = "the netlist fixes"


def _quiet(node: ratings.Node, entry: ratings.Facts | None) -> bool:
    """Whether a pin takes no steady current from its net: a capacitor's, a test point's, an IC's input,
    analog or unconnected pin, a MOSFET's gate, a connector's pin with nothing behind it."""
    if entry is None:
        return False
    kind = entry.kind
    if kind.startswith("capacitor") or kind in ("testpoint", "mechanical"):
        return True
    if kind == "ic":
        return _role_of(entry, node.pin) in ("input", "analog", "nc")
    if kind == "transistor.mosfet":
        return node.pin in [p for t in entry.data["transistors"] for p in ratings._ends(t["gate"])]
    if kind == "connector":
        return node.pin in [
            n for p in entry.data.get("pins", []) if p["outside"] == "nothing" for n in p["numbers"]
        ]
    return False


def _through(
    net: ratings.Netlist, part: ratings.Part, entry: ratings.Facts, pin: str
) -> tuple[str | None, float]:
    """The net a chain leaves a part by when it enters at `pin`, and the least ohms the part puts in it:
    (None, 0) when a current does not pass the part whole there (`CHAIN_KINDS`)."""
    kind = entry.kind
    if kind == "resistor" and len(part.pins) == 2 and not {"terminals", "wiper"} & set(entry.data):
        ohms = ratings.value_of(entry, part)
        if ohms is None or ohms <= 0:
            return None, 0.0
        other = next(p for p in part.pins if p != pin)
        return part.pins[other], ohms * (1 - entry.data["tolerance"])
    if kind.partition(".")[0] in CHAIN_KINDS and len(part.pins) == 2:
        return part.pins[next(p for p in part.pins if p != pin)], 0.0
    if kind == "transistor.mosfet":
        for unit in entry.data["transistors"]:
            ends = {end: ratings._ends(unit[end]) for end in ("drain", "source")}
            for end, other in (("drain", "source"), ("source", "drain")):
                if pin in ends[end]:
                    nets = {part.pins[p] for p in ends[other] if p in part.pins}
                    return (nets.pop(), 0.0) if len(nets) == 1 else (None, 0.0)
    return None, 0.0


def _chain(
    net: ratings.Netlist, entries: dict, held: Held, ref: str
) -> tuple[list[str], float, tuple[str, str]] | None:
    """The chain through a resistor to a net of stated volts at each end: (its parts, their least ohms,
    the 2 nets), or None where the netlist does not fix the chain's current."""
    part, entry = net.parts[ref], entries[ref][1]
    if entry is None or len(part.pins) != 2:
        return None
    pins = sorted(part.pins, key=ratings._natural)
    _, least = _through(net, part, entry, pins[0])
    if least <= 0:
        return None
    members, ends = [ref], []
    for pin in pins:
        name = part.pins[pin]
        while _span(name, held) is None:
            carrying = {
                n.ref
                for n in net.nets.get(name, [])
                if n.ref not in members and not _quiet(n, entries.get(n.ref, ("", None))[1])
            }
            nodes = [n for n in net.nets.get(name, []) if n.ref in carrying]
            if (
                len(carrying) != 1
                or entries.get(nodes[0].ref, ("", None))[1] is None
                or name.startswith("unconnected-(")
            ):
                return None
            node = nodes[0]
            name, ohms = _through(net, net.parts[node.ref], entries[node.ref][1], node.pin)
            if name is None:
                return None
            members.append(node.ref)
            least += ohms
        ends.append(name)
    if ends[0] == ends[1]:
        return None
    return members, least, (ends[0], ends[1])


def understated(net: ratings.Netlist, entries: dict, held: Held) -> dict[str, str]:
    """Each part of a chain whose current the netlist fixes (`_chain`) for which ratings.json states a
    current, on the part or a pin of it, under the greatest the chain passes: {ref: why}."""
    out: dict[str, str] = {}
    seen: set[tuple[str, ...]] = set()
    for ref in sorted(net.parts, key=_by_ref):
        entry = entries.get(ref, ("", None))[1]
        if entry is None or entry.kind != "resistor":
            continue
        found = _chain(net, entries, held, ref)
        if found is None or tuple(sorted(found[0])) in seen:
            continue
        members, least, (a, b) = found
        seen.add(tuple(sorted(members)))
        (a_low, a_high), (b_low, b_high) = _span(a, held), _span(b, held)
        volts = max(a_high - b_low, b_high - a_low)
        if volts <= ratings.EPS:
            continue
        amps = volts / least
        resistors = [
            f"{m} {net.parts[m].value} - {entries[m][1].data['tolerance']:.0%} ({entries[m][1].where})"
            for m in members
            if entries[m][1].kind == "resistor"
        ]
        chain = ", ".join(members)
        for m in members:
            keys = [m] + [f"{m}.{p}" for p in sorted(net.parts[m].pins, key=ratings._natural)]
            low = [(k, held.amps[k]) for k in keys if k in held.amps and held.amps[k] < amps - ratings.EPS]
            if not low or m in out:
                continue
            key, stated = low[0]
            out[m] = (
                f"{UNDERSTATED} up to {ratings.si(amps, 'A')} through it, and ratings.json states "
                f"{ratings.si(stated, 'A')} for {key}: {chain} stand in series between {a} and {b} "
                "(ratings.json), "
                f"whose greatest {ratings.si(volts, 'V')} across over the least {ratings.si(least, 'ohm')} "
                f"({'; '.join(resistors)}) is {ratings.si(amps, 'A')}: state parts.{key}.amps at "
                f"{ratings.si(amps, 'A')} or more, the greatest the netlist lets through it"
            )
    return out


# The kinds of facts that take a thermal figure (tools/ratings.py, OTHER).
THERMAL_KINDS = ("ic", "diode.rectifier", "diode.clamp", "diode.led", "transistor.mosfet", "transistor.bjt")


def asked_parts(
    net: ratings.Netlist,
    entries: dict[str, tuple[str, ratings.Facts | None]],
    held: Held,
    footprints: frozenset[str] | None,
    symbols: frozenset[str] | None,
    unfitted: dict[str, str] | None = None,
) -> dict[str, dict]:
    """The board's parts under the rule above: {"exempt": {ref: why}, "covered": {ref: why}, "bounded":
    {ref: record}, "ambient": {ref: record}, "asked": {ref: why}}; `asked` are the parts (a) alone can
    hold, each with what it lacks for (b) or (c) or, for a passive or a connector, the ratings line not
    held. `entries` maps each part to its number and its facts entry (None: none); a part missing from it
    (2 entries speak of it) has its own line. `unfitted` maps the parts the board marks as no fitted part
    (copper alone, out of the bill of materials and the placement file, `unfitted_copper`) to why."""
    out: dict[str, dict] = {"exempt": {}, "covered": {}, "bounded": {}, "ambient": {}, "asked": {}}
    low = understated(net, entries, held)
    for ref in sorted(net.parts, key=_by_ref):
        if ref not in entries:
            continue
        part, entry = net.parts[ref], entries[ref][1]
        if ref in low:
            out["asked"][ref] = low[ref]
            continue
        kicad = symbols is not None and _library(part) in symbols
        if ref in (unfitted or {}) and not (
            (entry is not None and entry.kind not in COPPER_FACT_KINDS)
            or (kicad and not COPPER_SYMBOL_RE.fullmatch(part.symbol))
        ):
            # copper and no fitted part; a part with a component's facts or symbol is asked as any part
            out["exempt"][ref] = unfitted[ref]
            continue
        if (
            entry is not None
            and entry.kind.partition(".")[0] in PASSIVE_FACT_KINDS
            and kicad
            and ACTIVE_SYMBOL_RE.fullmatch(part.symbol)
        ):
            out["asked"][ref] = (
                f"its symbol {part.symbol} is of KiCad's {_library(part)} library, of an IC, a transistor "
                "or a "
                f"diode, and its facts ({entry.where}) call it a {entry.kind}: they speak of another part; "
                "write this part's own facts"
            )
            continue
        # a connector on an IC's, a diode's or a transistor's package is none, whatever its facts say
        on_package = bool(PACKAGE_FOOTPRINT_RE.fullmatch(part.footprint))
        if is_connector(part, entry) and not on_package and len(_reaching(net, ref)) >= 2:
            # held by its contacts' rated current from its own facts, on any footprint, never exempted
            lack = connector_unheld(ref, entries[ref][0], entry, held)
            if lack:
                out["asked"][ref] = lack
                continue
            ok, said = connector_held(ref, part, entry, held, net, entries)
            out["covered" if ok else "asked"][ref] = said
            continue
        why = exempt(net, ref, entry, footprints, symbols)
        stated = [
            n
            for n in sorted(part.pins, key=ratings._natural)
            if held.amps.get(f"{ref}.{n}", 0.0) > ratings.EPS
        ]
        if why and stated and (entry is None or entry.kind == "connector"):
            # a connector the project states a current through is held by its contacts, on any footprint
            out["asked"][ref] = (
                f"a connector whose pin {stated[0]} carries "
                f"{ratings.si(held.amps[f'{ref}.{stated[0]}'], 'A')} "
                "(ratings.json) is held by its contacts, whatever its library: "
                + CONTACT_STEP.format(where=entry.where if entry else "none yet", ref=ref)
            )
            continue
        if why:
            out["exempt"][ref] = why
            continue
        kind = passive_kind(part, entry)
        if kind:
            ok, said = covered(ref, kind, entry, held)
            out["covered" if ok else "asked"][ref] = said if ok else f"a {kind}: {said}"
            continue
        if (
            entry is not None
            and "thermal" not in entry.data
            and ("ambient" in entry.data or entry.kind in AMBIENT_KINDS[1:])
        ):
            record, lack = ambient_held(ref, part, entry, held, net, entries)
            if record is not None:
                out["ambient"][ref] = record
            else:
                out["asked"][ref] = lack
            continue
        record, lack = bound(ref, part, entry, held, net, entries)
        if record is not None:
            out["bounded"][ref] = record
            continue
        if entry is not None and entry.kind == "diode.led" and "derating" in entry.data:
            # an LED's maker rates its current against the ambient by its junction: where (b) finds no
            # bound, that curve holds it as (c) does an LED with no thermal figure
            record, lack_c = ambient_held(ref, part, entry, held, net, entries)
            if record is not None:
                record["line"] += f"; (b) worked no bound: {lack}"
                out["ambient"][ref] = record
                continue
            lack = f"{lack}; and {lack_c}"
        elif entry is not None and entry.kind == "diode.led":
            lack += (
                "; or write the maker's curve of its forward current against the ambient as `derating` with "
                "`ambient` (`workcenter curve`), which holds it by (c)"
            )
        out["asked"][ref] = lack
    return out


LINK_KINDS = ("fuse", "ferrite", "inductor", "switch", "link")
LINK_SYMBOL_RE = re.compile(
    r"Device:(?:L(?:_\w*)?|Fuse\w*|Polyfuse\w*|FerriteBead\w*|NetTie\w*)|Jumper:\w+|NetTie:\w+"
)
GATE_NAMES = ("G", "GATE", "B", "BASE")
SHUNT_OHMS = 1.0  # a resistor of 1 ohm or less is a shunt or a link: a supply's current passes it
SIGNAL_AMPS = 0.1  # a regulated pin whose facts give it this much or more is a charger's


def _passes(part: ratings.Part, entry: ratings.Facts | None) -> bool:
    """Whether a load's current passes a part whole on its way from a regulator's output (`_load_on`): a
    link, a fuse, a ferrite, an inductor, a switch, a shunt of 1 ohm or less, a transistor or a rectifier
    by its facts, or with no facts a link's symbol."""
    if entry is None:
        return bool(LINK_SYMBOL_RE.fullmatch(part.symbol))
    if entry.kind.partition(".")[0] in LINK_KINDS:
        return True
    if entry.kind == "resistor":
        ohms = ratings.part_value(part.value)
        return ohms is not None and ohms <= SHUNT_OHMS
    return entry.kind.startswith("transistor") or entry.kind == "diode.rectifier"


def _gate(node: ratings.Node, entry: ratings.Facts | None) -> bool:
    """Whether a pin is a transistor's gate or base: a current does not pass a transistor from it."""
    if entry is not None and entry.kind.startswith("transistor"):
        drive = "base" if entry.kind == "transistor.bjt" else "gate"
        return any(node.pin in ratings._ends(u[drive]) for u in entry.data["transistors"] if drive in u)
    return node.name.upper() in GATE_NAMES


def _beyond(
    net: ratings.Netlist, entries: dict, rail: str, skip: str
) -> tuple[list[ratings.Node], list[str]]:
    """The pins a current from `rail` reaches through parts it passes whole (`_passes`), not through the
    part `skip` and not past the ground: (those pins, the parts it passed)."""
    seen, todo, found, via = set(), [rail], [], []
    while todo:
        name = todo.pop(0)
        if name in seen or name is None:
            continue
        seen.add(name)
        for node in net.nets.get(name, []):
            if node.ref == skip:
                continue
            part = net.parts[node.ref]
            entry = entries.get(node.ref, ("", None))[1]
            if entry is not None and entry.kind == "diode.rectifier":
                anodes = {p for d in entry.data["diodes"] for p in ratings._ends(d["anode"])}
                if node.pin not in anodes:
                    continue  # a rectifier's cathode on the rail feeds it: no load of the rail leaves there
            if _passes(part, entry) and not _gate(node, entry):
                if node.ref not in via:
                    via.append(node.ref)
                todo += [
                    n
                    for p, n in part.pins.items()
                    if p != node.pin and not simneeds.GROUND_RE.fullmatch(n.rsplit("/", 1)[-1])
                ]
            else:
                found.append(node)
    return found, via


SWITCHING_LIBRARIES = (
    "Regulator_Switching",
    "Regulator_Controller",
    "Regulator_SwitchedCapacitor",
    "Converter_ACDC",
    "Converter_DCDC",
    "Converter_DCDC_Isolated",
)


def _floor_kind(part: ratings.Part, entry: ratings.Facts) -> str:
    """How a power IC's least heat is worked: "linear" (a linear regulator by its facts or KiCad's
    Regulator_Linear library, or a digital IC's own core regulator of 100 mA or more), "switching" (a
    switching regulator by its facts or library), "charger" (an analog IC's regulated pin of 100 mA or
    more), or "" (none of them). A charger's facts are of family linear; a processor's regulated pin
    (an RP2040's VREG_VOUT) feeds its own core from the volts its facts give, and charges no cell."""
    family = entry.data.get("family")
    if family == "regulator.switching" or _library(part) in SWITCHING_LIBRARIES:
        return "switching"
    if family == "regulator.linear" or _library(part) == "Regulator_Linear":
        return "linear"
    big = [
        p for p in entry.data["pins"] if p["role"] == "regulated" and isinstance(p.get("amps"), (int, float))
    ]
    if not any(p["amps"] >= SIGNAL_AMPS for p in big):
        return ""
    return "linear" if family == "digital" else "charger"


def _load_on(
    net: ratings.Netlist, entries: dict, ref: str, rail: str, amps: dict[str, float]
) -> list[tuple[str, float]]:
    """The loads ratings.json and the facts state beyond a rail (`_beyond`): (the net each stands on,
    its current), from a pin ratings.json gives `amps` or an IC's supply pin whose facts do. A
    connector's pin with a source behind it feeds the net: what ratings.json states through it (a cell's
    discharge, for its contact's check) is no load."""
    found, _ = _beyond(net, entries, rail, ref)
    out, seen = [], set()
    for node in found:
        where = net.parts[node.ref].pins.get(node.pin, rail)
        key = f"{node.ref}.{node.pin}"
        other = entries.get(node.ref, ("", None))[1]
        if (
            other is not None
            and other.kind == "connector"
            and node.pin
            in [n for p in other.data.get("pins", []) if p["outside"] == "source" for n in p["numbers"]]
        ):
            continue
        if key in amps:
            out.append((where, amps[key]))
            continue
        other = entries.get(node.ref, ("", None))[1]
        if other is not None and other.kind == "ic":
            theirs = next((p for p in other.data["pins"] if node.pin in p["numbers"]), None)
            if theirs and theirs["role"] == "supply" and (node.ref, theirs["name"]) not in seen:
                seen.add((node.ref, theirs["name"]))
                out.append((where, float(theirs.get("amps", 0.0))))
    return out


def floors(
    net: ratings.Netlist,
    entries: dict[str, tuple[str, ratings.Facts | None]],
    volts: dict[str, tuple[float, float]],
    amps: dict[str, float],
    power: dict[str, str] | None = None,
    spans: dict[str, tuple[float, float]] | None = None,
) -> tuple[dict[str, tuple[float, str]], dict[str, str]]:
    """The least heat each power IC gives at its worst input, where its facts and ratings.json state
    enough, and why it cannot be worked where they do not: ({ref: (watts, how)}, {ref: why}). `power`
    limits it to the board's power parts (None: every IC).

    A linear regulator: (its greatest input less its least output) times the load ratings.json states on
    its output (the regulated pin's own `amps`, else the pins beyond it that ratings.json gives `amps` and
    the supply pins whose facts do) (TI SLVA079, equation 11, page 11: a linear regulator's dissipation
    is its drop times its load current, and more by its own current); an adjustable one, whose output the
    divider on its feedback pin sets (`set_by`), from the least ratings.json states on that output's net.
    A charger: the same drop at the
    current ratings.json states on its regulated pin, the charge current: as it moves from a constant
    current to a constant voltage the cell stands at the least voltage its facts give the pin and the
    current is still the whole (the loads beyond the cell are not its charge current). A switching
    regulator: (1 - its efficiency, from the `switching` term of its facts) times the power its output
    gives its stated loads at their nets' least volts, over that efficiency (TI SLVA477C, section 2: its
    input power is its output power over its efficiency, so its loss is Pout x (1 / eta - 1)); a buck
    whose datasheet prints none, from its switch's RDS(on) (`_switch_floor`); a controller whose MOSFET
    stands outside it, from its own supply current (`_controller_floor`). A
    charger's cell stands at the least volts ratings.json states on its net: its fast charge starts there
    (a charger's precharge threshold is under it), with the whole charge current. A linear controller
    whose regulated pin drives a transistor's base or gate carries the drive current alone, the one
    ratings.json states on that pin: the pass transistor carries the load, and is a power part of its own.
    A MOSFET: the square of the current ratings.json states through it times its greatest RDS(on) at 25 C
    (`ohms_on`), risen by its `rds_on_celsius` share at the junction its row gives (a third element, the
    share's points, that the SIM gate applies). A rectifier: that current times its greatest forward
    voltage at a current no greater (`volts_forward`). The SIM gate fails a row whose deck measure gives
    less at every run, and a row whose floor cannot be worked: that measure is not shown to be the part's
    heat."""
    # a regulator's input where ratings.json does not state it: where ratings holds it (an upstream
    # regulator's output by its facts), so a rail between 2 regulators is never stated as a second source
    fed = {**(spans or {}), **volts}
    out: dict[str, tuple] = {}
    unworked: dict[str, str] = {}
    for ref, (_, entry) in entries.items():
        part = net.parts.get(ref)
        if entry is None or part is None or (power is not None and ref not in power):
            continue
        if entry.kind in ("transistor.mosfet", "transistor.bjt", "diode.rectifier", "diode.led"):
            floor, why = _channel_floor(ref, part, entry, amps)
            if floor:
                out[ref] = floor
            else:
                unworked[ref] = why
            continue
        if entry.kind != "ic":
            continue
        kind = _floor_kind(part, entry)
        if not kind:
            continue
        pins = entry.data["pins"]
        gates = _drives(net, entries, part, entry) if kind == "switching" and not _switched(entry) else []
        if gates:
            floor, why = _controller_floor(ref, part, entry, gates, fed, amps)
            if floor:
                out[ref] = floor
            else:
                unworked[ref] = why
            continue
        if kind == "switching":
            term = entry.data.get("switching") or {}
            eta, on = term.get("efficiency"), term.get("ohms_on")
            on = on if term.get("topology") == "buck" else None
            if on is None and (not isinstance(eta, (int, float)) or not 0 < eta < 1):
                unworked[ref] = (
                    "its least heat needs its efficiency, a number only its datasheet gives, and its facts' "
                    "`switching` term states none: write `efficiency` into it (the greatest the datasheet's "
                    "efficiency graph gives at the load, with its page), or, for a buck whose datasheet "
                    "prints none, `ohms_on` (its own switch's RDS(on), with its page)"
                )
                continue
            outputs = [
                p for p in pins if p["role"] == "regulated" or set(p["numbers"]) & set(_switched(entry))
            ]
            loads = [
                (where, a)
                for p in outputs
                for n in p["numbers"]
                if part.pins.get(n)
                for where, a in _load_on(net, entries, ref, part.pins[n], amps)
            ]
            given = sum(volts[w][0] * a for w, a in loads if w in volts and volts[w][0] > 0)
            if given <= 0:
                unworked[ref] = (
                    "its least heat needs the power its output gives, and ratings.json states no load "
                    "with the volts of its net beyond its output"
                )
                continue
            if eta is None:
                floor, why = _switch_floor(part, entry, loads, volts, fed)
                if floor:
                    out[ref] = floor
                else:
                    unworked[ref] = why
                continue
            out[ref] = (
                given * (1 / eta - 1),
                f"{given:.4g} W, the power its output gives the loads ratings.json and the facts state at "
                f"their nets' least volts, x (1 / {eta:g} - 1), {eta:g} the efficiency its facts give (TI "
                "SLVA477C, section 2: its input power is its output power over its efficiency)",
            )
            continue
        supply = [p for p in pins if p["role"] == "supply"]
        regulated = [p for p in pins if p["role"] == "regulated"]
        if kind == "charger":
            regulated = [
                p for p in regulated if isinstance(p.get("amps"), (int, float)) and p["amps"] >= SIGNAL_AMPS
            ]
        why = "its facts give no regulated pin with its volts or the feedback pin that sets them"
        for pin in regulated:
            # an adjustable regulator's output stands where the divider on its feedback pin sets it, which
            # ratings.json states on the rail (ratings holds the pin to the divider's net)
            set_by = None if isinstance(pin.get("volts"), list) else pin.get("set_by")
            if not isinstance(pin.get("volts"), list) and not set_by:
                continue
            source = next((p for p in supply if p["name"] == pin.get("from")), supply[0] if supply else None)
            if source is None:
                why = f"its facts give {pin['name']} no supply pin to draw from"
                continue
            feed = part.pins.get(source["numbers"][0])
            rail = part.pins.get(pin["numbers"][0])
            if rail is None:
                continue
            if feed not in fed:
                why = f"ratings.json states no volts on {feed}, its input"
                continue
            own = [amps[f"{ref}.{n}"] for n in pin["numbers"] if f"{ref}.{n}" in amps]
            drives = sorted(
                {
                    n.ref
                    for n in net.nets.get(rail, [])
                    if n.ref != ref
                    and _gate(n, entries.get(n.ref, ("", None))[1])
                    and (
                        entries.get(n.ref, ("", None))[1] is None
                        or entries[n.ref][1].kind.startswith("transistor")
                    )
                },
                key=_by_ref,
            )
            if drives and not own:
                why = (
                    f"its least heat needs the current its pin {pin['name']} drives into the base or gate of "
                    f"{', '.join(drives)}, and ratings.json states none on {ref}.{pin['numbers'][0]}: state "
                    f"that drive current ({', '.join(drives)} carries the load, and is judged as a power "
                    "part of its own)"
                )
                continue
            if own:
                load, said = sum(own), f"the current ratings.json states on {ref} pin {pin['name']}"
                if drives:
                    said += (
                        f", the drive into the base or gate of {', '.join(drives)}, which carries the load "
                        "and is judged as a power part of its own"
                    )
            elif kind == "charger":
                why = (
                    f"its least heat needs its charge current, and ratings.json states none on "
                    f"{ref}.{pin['numbers'][0]} ({pin['name']}): state it, with the equation of its "
                    "datasheet that sets it"
                )
                continue
            else:
                load = sum(a for _, a in _load_on(net, entries, ref, rail, amps))
                said = f"the load ratings.json and the facts state on {rail}"
            if load <= 0:
                why = f"its least heat needs its load, and ratings.json states none on {rail}"
                continue
            if set_by:
                if rail not in volts:
                    why = (
                        f"its output {pin['name']} is set by the divider on its pin {set_by}, and "
                        f"ratings.json states no volts on {rail}: state the span the divider holds it to"
                    )
                    continue
                least, whose = (
                    volts[rail][0],
                    f"the least ratings.json states on {rail}, where the divider on its pin {set_by} sets it",
                )
                most = volts[rail][1]
            else:
                least, whose = pin["volts"][0], f"the least its facts give {pin['name']}"
                most = pin["volts"][1]
            if kind == "charger":
                if rail not in volts:
                    why = (
                        f"its least heat is at the start of its fast charge, where the cell on {rail} stands "
                        f"at its least, and ratings.json states no volts on {rail}: state the cell's span "
                        "there (its least the charger's fast charge starts at, its datasheet's precharge "
                        "threshold or over)"
                    )
                    continue
                least, whose = (
                    volts[rail][0],
                    f"the least ratings.json states on {rail}, where its fast charge runs",
                )
                most = volts[rail][1]
            # A positive regulator drops its greatest input less its least output; a negative one (its input
            # under its output) its greatest output less its least input: |VI| - |VO| on the input's side.
            above, below = fed[feed][1] - least, most - fed[feed][0]
            drop = max(above, below)
            if drop <= 0:
                why = (
                    f"its least heat needs a drop from {feed} ({fed[feed][0]:g} V to {fed[feed][1]:g} V "
                    "in "
                    f"ratings.json) to {rail} ({least:g} V to {most:g} V), and the 2 spans give none: state "
                    "both as the board holds them"
                )
                continue
            said_drop = (
                f"({fed[feed][1]:g} V on {feed}, its greatest, less {least:g} V, {whose})"
                if above >= below
                else f"({most:g} V on {rail}, its greatest, less {fed[feed][0]:g} V on {feed}, its least)"
            )
            out[ref] = (
                drop * load,
                f"{said_drop} x {load:g} A, {said} (TI SLVA079, equation 11, page 11)",
            )
            break
        if ref not in out and why:
            unworked[ref] = why
    return out, unworked


def _drives(net: ratings.Netlist, entries: dict, part: ratings.Part, entry: ratings.Facts) -> list[tuple]:
    """The transistors a controller switches: [(its output pin's number, the part whose gate it feeds,
    straight or through a resistor)]."""
    out = []
    for pin in entry.data["pins"]:
        for number in pin["numbers"] if pin["role"] == "output" else []:
            here = part.pins.get(number)
            nets = [here] + [
                far
                for node in _other_nodes(net, here, part.ref)
                if _series(net.parts[node.ref], entries.get(node.ref, ("", None))[1])
                for far in net.parts[node.ref].pins.values()
                if far != here
            ]
            for node in (n for name in nets for n in _other_nodes(net, name, part.ref)):
                other = entries.get(node.ref, ("", None))[1]
                if other is not None and other.kind == "transistor.mosfet" and _gate(node, other):
                    out.append((number, node.ref))
    return out


def _controller_floor(
    ref: str, part: ratings.Part, entry: ratings.Facts, gates: list[tuple], fed: dict, amps: dict
) -> tuple[tuple | None, str]:
    """The least heat of a controller whose MOSFET stands outside it: its own supply current, which runs to
    the ground inside it, times its greatest supply, and the gate's current ratings.json states times the
    drop from that supply to the pin it regulates for its driver. The converter's losses are its
    MOSFET's, its rectifier's and its inductor's, each a part of its own; the driver's share of the gate's
    charge is left out, as the gate's own resistance takes some of it."""
    supply = next((p for p in entry.data["pins"] if p["role"] == "supply"), None)
    feed = part.pins.get(supply["numbers"][0]) if supply else None
    if feed not in fed:
        return None, f"ratings.json states no volts on {feed}, its input"
    own = supply.get("amps", 0.0)
    if own <= 0:
        return None, (
            f"its least heat needs its own supply current, a number only its datasheet gives, and its facts "
            f"state none on {supply['name']}: write `amps` into that pin, with its page"
        )
    outside = ", ".join(sorted({other for _, other in gates}, key=_by_ref))
    top = fed[feed][1]
    watts, said = top * own, f"{top:g} V on {feed}, its greatest, x {own:g} A, its own supply current"
    vdd = next((p for p in entry.data["pins"] if p["role"] == "regulated" and "volts" in p), None)
    drive = sum(amps.get(f"{ref}.{n}", 0.0) for n in {number for number, _ in gates})
    if vdd is not None and drive > 0 and top > vdd["volts"][0]:
        watts += (top - vdd["volts"][0]) * drive
        said += (
            f", and ({top:g} V less {vdd['volts'][0]:g} V, the least its facts give {vdd['name']}) x "
            f"{drive:g} A, the gate's current ratings.json states"
        )
    return (watts, f"{said}: the converter's power passes {outside}, a power part of its own"), ""


def _switch_floor(
    part: ratings.Part, entry: ratings.Facts, loads: list[tuple], volts: dict, fed: dict
) -> tuple[tuple | None, str]:
    """The least heat of a buck whose datasheet prints no efficiency, from its own switch's RDS(on)
    (`ohms_on`): that times the square of its load times its output's volts over its input's, and its own
    supply current times its greatest input. The switch passes the input's current, no less than the
    load's power over the input's volts, in pulses whose mean is no less than the load, so the square of
    its RMS current is no less than the product of the 2. Its switching losses are left out."""
    supply = next((p for p in entry.data["pins"] if p["role"] == "supply"), None)
    feed = part.pins.get(supply["numbers"][0]) if supply else None
    if feed not in fed or fed[feed][1] <= 0:
        return None, f"ratings.json states no volts on {feed}, its input"
    top, on = fed[feed][1], entry.data["switching"]["ohms_on"]["ohms"]
    load = sum(a for w, a in loads if w in volts and volts[w][0] > 0)
    power = sum(volts[w][0] * a for w, a in loads if w in volts and volts[w][0] > 0)
    own = supply.get("amps", 0.0)
    return (
        on * load * power / top + top * own,
        f"{on:g} ohm, its switch's RDS(on) by its facts, x {load:g} A, the load ratings.json and the facts "
        f"state, x {power / top:.3g} A, the least its input gives for it at {top:g} V on {feed}, its "
        f"greatest, and {top:g} V x {own:g} A, its own supply current; its switching losses are left out",
    ), ""


def _channel_floor(
    ref: str, part: ratings.Part, entry: ratings.Facts, amps: dict[str, float]
) -> tuple[tuple | None, str]:
    """A MOSFET's, a bipolar's, a rectifier's or an LED's least heat at the current ratings.json states
    through it (`floors`), or why it cannot be worked: (floor, "") or (None, why). A bipolar's is that
    current times its collector-emitter saturation voltage at a current no greater (`volts_saturation`), as
    a rectifier's and an LED's is times its forward voltage (`volts_forward`)."""
    stated = [amps[k] for k in (ref, *(f"{ref}.{p}" for p in part.pins)) if k in amps]
    if not stated:
        return None, (
            f"its least heat needs the current through it, and ratings.json states none (parts.{ref}.amps): "
            "state the greatest its load draws"
        )
    current = max(stated)
    if entry.kind == "transistor.mosfet":
        term, curve = entry.data.get("ohms_on"), entry.data.get("rds_on_celsius")
        if term is None:
            return None, (
                "its least heat needs its greatest RDS(on), a number only its datasheet gives, and its facts "
                f"({entry.where}) state no `ohms_on`: write it, "
                '{"ohms": <the MAX>, "celsius": 25, "gate_volts": <the VGS it is given at>, "page": <page>}'
            )
        if curve is None:
            return None, (
                "its least heat needs its RDS(on) at its junction's heat, and its facts "
                f"({entry.where}) state no `rds_on_celsius`: write the datasheet's normalized RDS(on) curve"
            )
        least = current**2 * term["ohms"]
        how = (
            f"({current:g} A, the current ratings.json states through it)^2 x {term['ohms']:g} ohm, its "
            f"greatest RDS(on) at {term['celsius']:g} C ({entry.where}, {ratings._p(term['page'])})"
        )
        return (least, how, [list(p) for p in curve["share"]]), ""
    key, what, curve = (
        ("volts_saturation", "collector-emitter saturation voltage", "saturation curve")
        if entry.kind == "transistor.bjt"
        else ("volts_forward", "forward voltage", "forward curve")
    )
    rows = voltage_rows(entry.data.get(key))
    if not rows:
        return None, (
            f"its least heat needs its {what}, a number only its datasheet gives, and its facts "
            f"({entry.where}) state no `{key}`: write it, "
            '{"volts": <the MAX>, "amps": <the current it is given at>, "page": <page>}'
        )
    # the row at the greatest current no greater than the stated one: a voltage that rises with the
    # current, so its value there is under what the stated current gives; a typical value off the maker's
    # curve serves, as a deck at the greatest stands above it
    under = [r for r in rows if r["amps"] <= current * (1 + FLOOR_SLACK)]
    if not under:
        least_at = min(r["amps"] for r in rows)
        return None, (
            f"its least heat needs its {what} at {current:g} A, the current ratings.json states "
            f"through it, and its facts give it at {least_at:g} A, more: write `{key}` at a "
            f"current no greater, from the datasheet's {curve} (a row of a list, with `typical` true where "
            "it is the curve's typical value)"
        )
    term = max(under, key=lambda r: (r["amps"], r["volts"]))
    least = current * term["volts"]
    word = "typical" if term.get("typical") else "greatest"
    how = (
        f"{current:g} A, the current ratings.json states through it, x {term['volts']:g} V, its {word} "
        f"{what} at {term['amps']:g} A ({entry.where}, {ratings._p(term['page'])})"
    )
    return (least, how), ""


def voltage_rows(term: dict | list | None) -> list[dict]:
    """A forward or saturation voltage's rows: 1 row, or the list the facts give (ratings, `_facts`)."""
    if term is None:
        return []
    return list(term) if isinstance(term, list) else [term]


def _share_at(points: list[list[float]], celsius: float) -> float:
    """A curve's share at a temperature, along its straight pieces, held at its ends."""
    points = sorted(points)
    if celsius <= points[0][0]:
        return points[0][1]
    for (x0, y0), (x1, y1) in zip(points, points[1:], strict=False):
        if celsius <= x1:
            return y0 + (y1 - y0) * (celsius - x0) / (x1 - x0)
    return points[-1][1]


def unworked_line(ref: str, why: str, measure: str) -> str:
    """The failure of a row whose part's least heat cannot be worked: its measure is not shown to be the
    part's heat, so the junction it gives is not judged."""
    return (
        f"thermal: {ref}: not judged: {measure} cannot be held to the least heat {ref} gives at its worst "
        f"input, as {why}"
    )


# A deck's measure is a power when what defines it multiplies a voltage or a current, or reads a device's
# power: v(...) or vm(...), i(...), a source's #branch or @dev[i...]; or @dev[p].
VOLTAGE_RE = re.compile(r"(?<![\w@#])v[mrpi]?\s*\(", re.I)
CURRENT_RE = re.compile(r"(?<![\w@#])i[mrpi]?\s*\(|#branch|@[\w.]+\[i\w*\]", re.I)
POWER_RE = re.compile(r"@[\w.]+\[p\]", re.I)
DEFINES_RE = re.compile(r"^\s*\.?(?:let\s+(\w+)\s*=|meas(?:ure)?\s+\w+\s+(\w+)\s)(.*)$", re.I)


def computes_power(text: str, measure: str) -> bool:
    """Whether a deck computes a measure as a power: its `let` or `meas` line, and the lines of the names
    it reads in turn, hold a voltage and a current, a voltage or a current multiplied by another number
    (a drop times a load the deck's author worked out), or a device's power. A constant, a current alone
    or a voltage alone is no part's heat. A product too small is held by the floor (`floors`), not here."""
    defined: dict[str, list[str]] = {}
    for line in text.splitlines():
        found = DEFINES_RE.match(line)
        if found:
            name = (found.group(1) or found.group(2)).lower()
            defined.setdefault(name, []).append(found.group(3))
    seen, todo, body = set(), [measure.lower()], []
    while todo:
        name = todo.pop()
        if name in seen:
            continue
        seen.add(name)
        for expr in defined.get(name, []):
            body.append(expr)
            todo += [w.lower() for w in re.findall(r"[A-Za-z_]\w*", expr) if w.lower() in defined]
    joined = " ".join(body)
    volts, amps = bool(VOLTAGE_RE.search(joined)), bool(CURRENT_RE.search(joined))
    return bool(POWER_RE.search(joined)) or volts and amps or (volts or amps) and "*" in joined


def not_a_power(ref: str, measure: str) -> str:
    """The failure of a row whose measure the deck does not compute as a power."""
    return (
        f"thermal: {ref}: not judged: {measure} is no power the deck computes: no `let` or `meas` it is "
        "made of multiplies a voltage or a current or reads a device's power; name the measure that gives "
        "its whole dissipation, its input power less its output power"
    )


def under_floor(ref: str, part: dict, floor: tuple, measure: str) -> str | None:
    """The failure of a judged part whose deck measure gives less heat at every run than its floor. A
    floor with a third element, an RDS(on) curve's points, is risen by its share at the junction the
    row's worst run gives."""
    worst = part.get("worst") or {}
    watts = worst.get("watts")
    least, how = floor[0], floor[1]
    if len(floor) > 2 and isinstance(worst.get("junction"), (int, float)):
        share = _share_at(floor[2], worst["junction"])
        least *= share
        how += f" x {share:.3g}, its rds_on_celsius share at {worst['junction']:.4g} C, the junction it gives"
    if not isinstance(watts, (int, float)) or watts >= least * (1 - FLOOR_SLACK):
        return None
    return (
        f"thermal: {ref}: {measure} gives at most {watts:.4g} W, under the {least:.4g} W it dissipates at "
        f"the least, {how}: the row's measure is not its heat; name the measure that gives its whole "
        "dissipation, its input power less its output power"
    )


FLOOR_SLACK = 0.02  # the measure may sit this share under the floor: a deck's own rounding


POWER_TABLE = (
    "the datasheet's thermal table (junction_max, theta_ja and the JEDEC board of each figure, with the "
    "pages)"
)
POWER_NAME = "then name it in sim/thermal.json with the deck measure that gives its watts"
# The step when the datasheet gives no figure the rule needs, or the part's kind takes none: the tool cannot
# hold it, and only the owner's word lets the board pass with it.
ACCEPT_STEP = (
    "if its datasheet gives none, the tool cannot hold it: the owner may accept it in sim/thermal.json "
    '`accepted`, {"<ref>": {"mpn": ..., "reason": <what the datasheet gives instead, with its page>, "by": '
    "<the owner>}} (the simulate skill, A part's temperature), and until then the SIM gate fails on it"
)


def facts_step(
    entry: ratings.Facts | None, where: str = "", package: bool = False, accept: bool = True
) -> str:
    """What a part's facts lack for the bound (b) by themselves, before ratings.json is read, as a step;
    "" when they lack nothing of their own. `package`: the part stands on an IC's, a diode's or a
    transistor's package, so facts of a kind with no figure call it what it is not. `accept`: name the
    owner's `accepted` entry for a datasheet that gives no figure (the gate's line does; a block's, which
    a deck comment carries, names the figure alone)."""
    if entry is None:
        return (
            f"write its facts from its datasheet ({where or 'none yet'}; `workcenter ratings "
            "--facts-skeleton`, "
            "the ratings skill): a resistor, a capacitor, an inductor, a ferrite, a fuse, a link or a "
            "switch on "
            "2 pins is then covered by the ratings line of its kind; any other part takes `thermal` from "
            f"{POWER_TABLE}"
        )
    if entry.kind not in THERMAL_KINDS and package:
        return (
            f"its facts ({entry.where}) are of kind {entry.kind}, which takes no thermal figure: write them "
            "as "
            "what its package holds (an ic, a transistor or a diode, the ratings skill)"
        )
    if entry.kind not in THERMAL_KINDS:
        # Never another kind for a part on its own footprint: the facts say what it is (the simulate skill).
        return (
            f"its facts ({entry.where}) are of kind {entry.kind}, which takes no thermal figure, and no "
            "ratings line covers it on this footprint or this many pins (a resistor or a switch of more than "
            "2 "
            "pads, a relay): the tool cannot hold it; the owner may accept it in sim/thermal.json "
            '`accepted`, {"<ref>": {"mpn": ..., "reason": <its heat as its datasheet bounds it, with the '
            'page>, "by": <the owner>}} (the simulate skill, A part\'s temperature); until then the SIM gate '
            "fails on it"
        )
    term = entry.data.get("thermal")
    if not isinstance(term, dict) or "theta_ja" not in term:
        said = f"write `thermal` with theta_ja into its facts ({entry.where}) from {POWER_TABLE}"
        return f"{said}; {ACCEPT_STEP}" if accept else said
    if entry.kind == "ic":
        bare = [
            p["name"]
            for p in entry.data["pins"]
            if p["role"] not in NO_CURRENT and not isinstance(p.get("amps"), (int, float))
        ]
        if bare:
            return (
                f"write `amps` into its facts ({entry.where}) for {', '.join(bare)}: each pin's greatest "
                "current, with its page, or state a pin's load in ratings.json"
            )
    if entry.kind.startswith("diode") and not isinstance(entry.data.get("amps_reverse"), dict):
        return (
            f"write `amps_reverse` into its facts ({entry.where}): the datasheet's greatest reverse current"
        )
    if entry.kind.startswith("diode") and entry.kind != "diode.clamp" and "volts_forward" not in entry.data:
        return f"write `volts_forward` into its facts ({entry.where}) at its greatest forward current"
    return ""


def block_step(refs: str, mpn: str, entry: ratings.Facts | None, files: str) -> str:
    """What a block says of a part it adds that the SIM gate's thermal check asks (every part but a
    passive or a connector it shows small): the part, and the step that satisfies the gate, (b) the bound
    its facts give, or (a) a deck's row."""
    lack = facts_step(entry, accept=False)
    held_by = (
        f"(b) its bound: {lack}, and ratings.json then states the ambient and its loads"
        if lack
        else "(b) its bound from its facts and the ambient and loads ratings.json states, which the gate "
        "works"
    )
    them, each = ("them", "each is") if "," in refs else ("it", "it is")
    return (
        f"{refs} ({mpn}): the SIM gate's thermal check asks {them} ({ASKED}), and {files}: {each} held by "
        f"{held_by}, or by (a) a deck that prints its power at every run, named in sim/thermal.json (the "
        f"simulate skill, A part's temperature, steps 1 to 3); until one holds {them} the SIM gate fails on "
        f"{them}"
    )


PASSIVE_WHY_RE = re.compile(r"a (resistor|capacitor|inductor|ferrite|fuse|link|switch|crystal): ")


def power_line(ref: str, number: str, why: str, entry: ratings.Facts | None, named: bool) -> str:
    """The failure of an asked part that is neither (a) judged nor (b) bounded: the part, what it lacks
    of each, and the step. `why` is what (b) lacks (`asked_parts`), or for a passive the ratings line not
    held. No step asks for a key the facts' kind refuses."""
    row = "" if named else ": " + ROW.format(ref=ref, mpn=number or "<part number>")
    name = f"thermal: {ref} ({number or 'no part number'}) is asked ({ASKED})"
    if why.startswith("(c) "):
        return f"{name} and is not held: {why}"
    if why.startswith(("a connector", UNDERSTATED)):
        return f"{name} and is not held: {why}"
    if PASSIVE_WHY_RE.match(why):
        if "ratings fails its" in why:
            return (
                f"{name} and is not covered: {why}: the part is over its rating; change the part or the "
                "circuit until `workcenter ratings` holds the line (an entry of ratings.json's `accepted` is "
                "the owner's word on it)"
            )
        across = (
            f" (a net's span; for a part between 2 nets that move together, as a bootstrap capacitor's, the "
            f"volts across it as parts.{ref}.volts)"
            if why.startswith(("a capacitor", "a resistor"))
            else ""
        )
        return (
            f"{name} and is not covered: {why}: make `workcenter ratings` hold that line from its facts (the "
            f"ratings skill): state what the line lacks, in ratings.json{across} or in its facts"
        )
    lack_a = "sim/thermal.json names no row for it" if not named else "its row is not judged"
    if entry is None or entry.kind not in THERMAL_KINDS or "thermal" not in entry.data:
        lack_a = (
            "it has no facts"
            if entry is None
            else f"its facts ({entry.where}) carry no thermal figure"
            if entry.kind in THERMAL_KINDS
            else f"its facts ({entry.where}) are of kind {entry.kind}, which takes no thermal figure"
        )
        package = "a package of an IC, a diode or a transistor" in why
        step = facts_step(entry, "", package)
        return f"{name} and is neither judged nor bounded: (a) {lack_a}; (b) {why}: {step}"
    if why.startswith(("its bound is over its limit", NO_BOUND)):
        step = f"print its power from a deck at every run and name it in sim/thermal.json{row or ''}"
        if "; it took " in why:
            step = f"state what the bound took in ratings.json, or {step}"
        return f"{name} and is neither judged nor bounded: (b) {why}; (a) {lack_a}: {step}"
    return (
        f"{name} and is neither judged nor bounded: (b) {why}; (a) {lack_a}: do what (b) lacks, or print "
        f"its power from a deck at every run and name it in sim/thermal.json{row}"
    )


def asked(
    entries: dict[str, tuple[str, ratings.Facts | None]],
    named: dict[str, str] | None,
    maybe: dict[str, list[ratings.Facts]] | None = None,
    parts: str | None = "parts.csv",
    unread: tuple[str, ...] = (),
    power: dict[str, str] | None = None,
    bounded: dict[str, dict] | None = None,
    said: str = "",
    accepted: dict[str, dict] | None = None,
    ambient: dict[str, dict] | None = None,
) -> dict:
    """The parts of the board that can get hot, and those sim/thermal.json leaves out: {"line", "asked",
    "unplanned", "not_judged", "failures", "mismatched", "strays"}; a stray is a row for a reference that
    is no fitted part of the board, {ref: {"mpn", "line"}}, and is not judged. `entries` maps each part
    of the board to its part number and the facts entry that names it (None: no entry); `unread` names
    the fitted parts whose facts could not be read (2 entries speak of them as closely): they are no
    strays, and their rows are judged by number. `named` maps the plan's parts to the
    part numbers of their rows (None: no plan). A part is asked for because its facts carry `thermal`, a
    junction_max and 1 figure at least: no power is guessed. `maybe` maps a part with no number and no
    entry to the entries with a figure it could be (`could_be`): it is not judged, as the gate cannot
    tell. `parts` names the parts file the numbers came from, None when the project has none. A row whose
    part number is not the board part's names facts that are not its own: it fails, and does not count
    as naming the part (judge() reads the facts by the row's number). `power` maps the parts the rule asks
    that (b) does not hold (`asked_parts`) to what they lack: each fails until a row holds it; `bounded`
    names the parts (b) holds, which need no row; `said` is what the line says of the rest. `accepted` is
    sim/thermal.json's `accepted` (`ACCEPT_KEYS`): an asked part no row holds that the owner accepts under
    its own number is not failed, and is printed on its own line (record `accepted`); an entry for any other
    part, or under another number, fails. `ambient` names the parts (c) holds by their maker's operating
    ambient (`ambient_held`), which need no row."""
    named, maybe = named or {}, {ref: m for ref, m in (maybe or {}).items() if m}
    failures, mismatched = [], []
    for ref in sorted(set(named) & set(entries), key=_by_ref):
        mpn, entry = entries[ref]
        if _names_its_part(named[ref], mpn, entry, maybe.get(ref, [])):
            continue
        remedy = (
            ": write the board's part number in its row (the simulate skill, A part's temperature, step 3)"
        )
        if mpn:
            why = f"{parts} gives {mpn}"
        elif entry is not None and _by_symbol_only(entry):
            why, remedy = f"the facts entry of the board's part ({entry.where}) names it by its symbol", ""
        elif entry is not None:
            why = f"the facts entry of the board's part ({entry.where}) does not name it"
        else:
            why = (
                "the board's part has no part number and no facts entry, and no entry whose pins it has "
                "names it"
            )
        mismatched.append(ref)
        failures.append(
            f"thermal: {ref} ({mpn or (entry.name if entry else 'no part number')}) is judged on facts that "
            f"are not its own: its row in sim/thermal.json names {named[ref]}, and {why}"
            + (remedy or f", {BY_SYMBOL}")
        )
    held = {ref for ref in named if ref not in mismatched}
    # A power part fails until it is judged: its facts carry a figure and its row names its watts.
    power, failed, first = power or {}, [], len(failures)
    accepted, taken = accepted or {}, {}
    for ref in sorted(power, key=_by_ref):
        if ref in mismatched or ref not in entries:
            continue
        mpn, entry = entries[ref]
        if (
            entry is not None
            and "thermal" in entry.data
            and ref in held
            and not power[ref].startswith(UNDERSTATED)
        ):
            continue
        number = mpn or (entry.name if entry else "")
        if ref in accepted and accepted[ref]["mpn"] == (number or accepted[ref]["mpn"]):
            word = accepted[ref]
            taken[ref] = (
                f"thermal {ref} ({word['mpn']}): accepted by {word['by']} and held to nothing: "
                f"{word['reason']}; "
                f"the rule asks it, and (b) {power[ref]}"
            )
            continue
        failed.append(ref)
        failures.append(power_line(ref, mpn or (entry.name if entry else ""), power[ref], entry, ref in held))
    for ref in sorted(set(accepted) - set(taken), key=_by_ref):
        number = (
            entries[ref][0] or (entries[ref][1].name if entries[ref][1] else "") if ref in entries else ""
        )
        why = (
            f"the board's part is {number}, and the entry names {accepted[ref]['mpn']}"
            if ref in power and ref not in held and ref in entries
            else "the rule does not leave it asked: it is exempt, covered by ratings, bounded, held by its "
            "row, or no fitted part of the board"
        )
        failures.append(f"thermal: {ref}: sim/thermal.json accepts it, and {why}: take the entry out")
    # A row for a reference the board does not carry, or marks not fitted, is no part of the board: the
    # gate does not judge it (tools/workcenter leaves it out of judge()), and names it with its number.
    # A file with no row is refused, so the line says to delete the file when the row is its only one.
    strays = {
        ref: {
            "mpn": named[ref],
            "line": f"thermal: {ref} of sim/thermal.json is no fitted part of the board: the schematic has "
            f"no {ref}, or marks it not fitted, so its row ({named[ref]}) is not judged: write the row under "
            "the board part's reference, or take it out; if it is the only row, delete sim/thermal.json",
        }
        for ref in sorted(set(named) - set(entries) - set(unread), key=_by_ref)
    }
    # A stray row leaves its part out: with a power part failing, the stray fails too and comes first, so
    # `next` names its step, and moving the row clears both lines.
    strays_fail = bool(failed and strays)
    if strays_fail:
        failures[first:first] = [s["line"] for s in strays.values()]
    hot = sorted(
        (ref for ref, (_, f) in entries.items() if f is not None and "thermal" in f.data), key=_by_ref
    )
    # A part with no number and no entry, whose row names an entry it could be, is judged on that entry's
    # figures (judge() reads them by the row's number): it carries a figure, and its number is the row's.
    by_row = sorted((ref for ref in maybe if ref in entries and ref in held), key=_by_ref)
    unsure = sorted((ref for ref in maybe if ref in entries and ref not in held), key=_by_ref)
    bounded = bounded or {}
    left = [
        ref
        for ref in hot
        if ref not in held and ref not in mismatched and ref not in failed and ref not in bounded
    ]
    not_judged = []
    for ref in [r for r in unsure if r not in mismatched and r not in failed]:
        could = maybe[ref]
        listed = ", ".join(f"{f.name} ({f.where})" for f in could)
        why = (
            f"no row of {parts} names its Value and Footprint"
            if parts
            else "the project has no parts.csv to give its part number"
        )
        not_judged.append(
            f"thermal: {ref} not judged: {why} and no facts entry names it by its symbol, and it has the "
            f"pins of {listed}, whose facts carry a thermal figure: give its part number in parts.csv beside "
            "the schematic, the file the gate reads it from"
        )
    unplanned = sorted({*left, *(r for r in unsure if r not in mismatched)}, key=_by_ref)
    unplanned = sorted({*unplanned, *(r for r in failed if r not in held)}, key=_by_ref)
    record = {
        "unplanned": unplanned,
        "failures": failures,
        "mismatched": mismatched,
        "strays": strays,
        "strays_fail": strays_fail,
        "power": dict(sorted(power.items(), key=lambda kv: _by_ref(kv[0]))),
    }
    # Ready to be judged: a figure and a row. The SIM gate counts as judged only those judge() judged.
    judged = [r for r in power if r not in failed and r not in mismatched and r not in taken]
    record["power_ready"] = judged
    record["power_failed"] = failed
    record["accepted"] = taken
    said_power = (
        f"; {len(power)} part{'s' if len(power) != 1 else ''} asked and not bounded: "
        f"{', '.join(record['power'])}, {len(judged)} of them judged"
        if power
        else ""
    )
    if taken:
        said_power += f"; {len(taken)} accepted by the owner: {', '.join(taken)}"
    if bounded:
        said_power += f"; {len(bounded)} bounded by their facts: {', '.join(sorted(bounded, key=_by_ref))}"
    ambient = ambient or {}
    if ambient:
        said_power += (
            f"; {len(ambient)} held by their operating ambient: {', '.join(sorted(ambient, key=_by_ref))}"
        )
    said_power += said
    record["bounded"] = {ref: bounded[ref] for ref in sorted(bounded, key=_by_ref)}
    record["ambient"] = {ref: ambient[ref] for ref in sorted(ambient, key=_by_ref)}
    carrying = sorted([*hot, *by_row], key=_by_ref)
    if not carrying:
        bare = sum(1 for _, f in entries.values() if f is None)
        count = f"{len(entries)} part{'s' if len(entries) != 1 else ''}"
        said = f"{count}; {bare} with no facts entry, which `workcenter ratings` names" if bare else count
        line = (
            "thermal: no part of the board carries a thermal figure in its facts, so no junction is asked "
            f"for ({said})"
        )
        if unsure:
            line = (
                "thermal: no part of the board is known to carry a thermal figure in its facts; "
                f"{len(unsure)} part{'s' if len(unsure) != 1 else ''} with no part number may: "
                f"{', '.join(unsure)}"
            )
        return {"line": line + said_power, "asked": [], "not_judged": not_judged, **record}
    for ref in left:
        mpn, entry = entries[ref]
        if not mpn and _by_symbol_only(entry):
            # A row reads the facts by its part number: no row can name an entry named by its symbol.
            not_judged.append(
                f"thermal: {ref} ({entry.name}) not judged: {_carries(entry)} and name it by its symbol, "
                + BY_SYMBOL
            )
            continue
        number = mpn or entry.name
        not_judged.append(
            f"thermal: {ref} ({number}) not judged: {_carries(entry)}, and sim/thermal.json names no row for "
            "it: write its row under `parts` (the simulate skill, A part's temperature, step 3): "
            + ROW.format(ref=ref, mpn=number)
        )
    line = (
        f"thermal: {len(carrying)} part{'s' if len(carrying) != 1 else ''} of the board "
        f"carr{'ies' if len(carrying) == 1 else 'y'} a thermal figure in "
        f"{'its' if len(carrying) == 1 else 'their'} facts: {', '.join(carrying)}; sim/thermal.json names "
        f"{len([r for r in carrying if r in held])} of them"
    )
    for ref in by_row:
        line += f"; {ref} has no part number from a parts file: {named[ref]} is its row's in sim/thermal.json"
    if unsure:
        line += f"; {len(unsure)} more with no part number may: {', '.join(unsure)}"
    return {"line": line + said_power, "asked": carrying, "not_judged": not_judged, **record}


def _carries(entry: ratings.Facts) -> str:
    """What a facts entry's thermal figures are, with their pages: `its facts (x.json) carry ...`."""
    term = entry.data["thermal"]
    figures = [f"{f} {term[f]:g} C/W" for f in FIGURES if f in term]
    listed = figures[0] if len(figures) == 1 else f"{', '.join(figures[:-1])} and {figures[-1]}"
    return (
        f"its facts ({entry.where}) carry junction_max {term['junction_max']:g} C and {listed} "
        f"({ratings._p(term['page'])})"
    )


# A deck's text in words: a part number is 1 of them (`TLV75533PDBVR,` and `(TLV75533PDBVR)` alike).
DECK_WORD_RE = re.compile(r"[A-Za-z0-9][A-Za-z0-9_.+#/-]*[A-Za-z0-9+#]|[A-Za-z0-9]")


def from_decks(decks: dict[str, str], hot: list[ratings.Facts], named: dict[str, str] | None) -> dict:
    """With no schematic, the parts the decks name: {"line", "asked", "not_judged"}. `decks` maps each
    deck's file name to its text; `hot` are the facts entries with a thermal figure; `named` maps the
    plan's parts to their rows' part numbers (None: no plan). An entry whose part number a deck names
    (a word of its text, by its number or its pattern) is asked for, and one no row names is not
    judged: a project that simulates before layout has decks and no board, and its decks give the
    power. A deck that names no number names no part: only the plan's parts are judged then."""
    found: dict[str, tuple[ratings.Facts, str, list[str]]] = {}
    for deck, text in sorted(decks.items()):
        for word in dict.fromkeys(DECK_WORD_RE.findall(text)):
            for f in hot:
                if f.speaks_of(word, "", "") >= 2:
                    entry = found.setdefault(f.where, (f, word, []))
                    if deck not in entry[2]:
                        entry[2].append(deck)
    if not found:
        return {"line": NO_SCHEMATIC, "asked": [], "not_judged": []}
    rows = list((named or {}).values())
    numbers, not_judged, held = [], [], 0
    for f, number, where in found.values():
        numbers.append(number)
        if any(f.speaks_of(row, "", "") >= 2 for row in rows):
            held += 1
            continue
        not_judged.append(
            f"thermal: {number} (named by {', '.join(where)}) not judged: {_carries(f)}, and "
            "sim/thermal.json names no row for it: write its row under `parts`, under the reference the part "
            "will have on the board (the simulate skill, A part's temperature, step 3): "
            + ROW.format(ref="<reference>", mpn=number)
        )
    line = (
        "thermal: the project has no schematic, so it names no part of a board; its decks name "
        f"{len(numbers)} part number{'s' if len(numbers) != 1 else ''} whose facts carry a thermal figure: "
        f"{', '.join(numbers)}; sim/thermal.json names {held} of them"
    )
    return {"line": line, "asked": numbers, "not_judged": not_judged}


def _more(count: int) -> str:
    return f" (and {count} more run{'s' if count > 1 else ''})" if count else ""


def judge(
    plan: Plan,
    runs: dict[str, list[tuple[str, float | str, dict[str, float]]] | None],
    facts: list[ratings.Facts],
    pack: ratings.Pack,
    unrun: dict[str, str] | None = None,
    inner: int | None = None,
) -> dict:
    """Each part of the plan at each run of its deck: {"failures", "not_judged", "parts"}.

    `inner` is the inner copper layers of the project's board (None: no board read): a theta_ja on the
    2s2p board is taken once only on a board with 2 of them or more (`ja_margin`).

    `runs` maps a deck to its runs, each (label, ambient in C, measures), the run as written first, or
    to None when the deck did not run to its end. An ambient that is text is the reason the run's
    temperature is not known: that run is not judged. `unrun` maps a deck to the reason its corners
    of sim/corners.json were not run. A part with a run or corners not judged is never held: it is
    named as not judged, and fails only on the runs judged. A part past its limit fails on 1 line: the
    worst run, how many more are past the limit, the sum, and where each number stands."""
    unrun = unrun or {}
    failures: list[str] = []
    not_judged: list[str] = []
    parts: dict[str, dict] = {}
    for ref, part in plan.parts.items():
        name = f"thermal: {ref} ({part.mpn})"
        entry, why = _facts_of(facts, part.mpn)
        if entry is None:
            not_judged.append(f"{name} not judged: {why}")
            continue
        why = _unjudged(name, entry, part)
        if why:
            not_judged.append(why)
            continue
        ran = runs.get(part.deck)
        if ran is None:
            not_judged.append(f"{name} not judged: its deck {part.deck} did not run to its end")
            continue
        term = entry.data["thermal"]
        lacking = part.stated is not None and part.stated.figure not in term
        if lacking:
            figure = part.stated.figure
            not_judged.append(
                f"{name} not judged from its stated {STATED[figure]} temperature: sim/thermal.json names "
                f"{figure} in `from`, and its facts ({entry.where}) give no {figure}; theta_ja judges its "
                "runs"
            )
            part = replace(part, stated=None)
        rated = term["junction_max"]
        kind = kind_of(entry)
        rule = rule_for(pack, kind)
        if rule is None:
            rated = min(rated, term.get("junction_operating", rated))
            most, said = (
                rated,
                f"{rated:g} C, the part's own rating: {pack.name} has no junction rule for {kind}",
            )
        else:
            most, how = limit(rule, rated, term.get("junction_operating"))
            said = f"{how} ({pack.name}, {rule.where})"
        measure = f"{part.deck}.{part.measure}"
        missing = [label for label, _, measures in ran if part.measure not in measures]
        if missing:
            more = len(missing) - 1
            failures.append(
                f"thermal: {ref}: {measure} is not printed {_at(missing[0])}"
                + (f" (and {more} more run{'s' if more > 1 else ''})" if more else "")
                + ": its junction there is not known"
            )
            continue
        negative = [(label, m[part.measure]) for label, _, m in ran if m[part.measure] < 0]
        if negative:
            label, watts = negative[0]
            failures.append(
                f"thermal: {ref}: {measure} is {watts:g} W {_at(label)}: a part's dissipation is not "
                "under 0; read the sign of the deck's sum"
            )
            continue
        unknown = [(label, ambient) for label, ambient, _ in ran if isinstance(ambient, str)]
        if unknown:
            more = len(unknown) - 1
            not_judged.append(
                f"{name} not judged {_at(unknown[0][0])}"
                + (f" (and {more} more run{'s' if more > 1 else ''})" if more else "")
                + f": {unknown[0][1]}, so the ambient of the run that printed {measure} is not known"
            )
        if part.deck in unrun:
            not_judged.append(f"{name} not judged at the corners of sim/corners.json: {unrun[part.deck]}")
        # A part on a heat sink: equation 5 from the ambient (SPRA953D, section 2.2, page 7) needs only the
        # run's ambient and the sink's 2 resistances, so it is worked at every run whose ambient is known,
        # beside equation 4 from a stated case or theta_ja where none is stated: the greater judges, and
        # a junction over the limit by equation 5 fails whatever else is set aside.
        sink = part.stated.heat_sink if part.stated else None
        sunk = sink is not None
        # A theta_ja on a board the facts do not name, or on the 2s2p board with the project's board under
        # 2 inner planes, is taken 2 times (`ja_margin`).
        margin = ja_margin(term, inner)[0] if "theta_ja" in term else 1.0
        rows, unstated = [], []
        for label, ambient, m in ran:
            if isinstance(ambient, str):
                continue
            watts = m[part.measure]
            how = _how(part, term, ambient)
            if how is None:
                unstated.append(label)
                if not sunk:
                    continue
                figure, junction = "theta_jc", -math.inf  # equation 5 alone gives this run's junction
            else:
                figure, start = how
                times = margin if figure == "theta_ja" else 1.0
                junction = start + times * term[figure] * watts
            row = {"run": label, "ambient": ambient, "watts": watts, "figure": figure}
            if how is not None and figure == "theta_ja" and margin != 1.0:
                row["margin"] = margin
            if how is not None and figure != "theta_ja":
                row["from"] = start
            if sunk:
                row["sink_junction"] = ambient + (term["theta_jc"] + sink.theta_cs + sink.theta_sa) * watts
                before = "1" if figure == "theta_ja" else "4"
                row["equation"] = "5" if row["sink_junction"] > junction else before
                if row["equation"] == "5":
                    # Equation 5 judged the run: theta_jc from the ambient. What equation 1 or 4 gave
                    # there stays beside it, with the stated case it started from.
                    if how is not None:
                        row["beside"] = {"figure": figure, "equation": before, "junction": junction}
                        if "from" in row:
                            row["beside"]["from"] = row.pop("from")
                        if "margin" in row:
                            row["beside"]["margin"] = row.pop("margin")
                    row["figure"] = "theta_jc"
                junction = max(junction, row["sink_junction"])
            rows.append({**row, "junction": junction})
        if unstated:
            not_judged.append(
                f"{name} not judged {_at(unstated[0])}{_more(len(unstated) - 1)}: sim/thermal.json states "
                f"its {STATED[part.stated.figure]} temperature at {celsius(list(part.stated.celsius))} "
                "ambient only, and its facts give no theta_ja"
                + (f"; equation 5 from the ambient ({EQUATION_5}) is worked there alone" if sunk else "")
            )
        under = _under(part)
        if under:
            said_under = " and ".join(f"{temp:g} C at {at:g} C ambient" for at, temp in under.items())
            not_judged.append(
                f"{name} not judged from its stated {STATED[part.stated.figure]} temperature: "
                f"sim/thermal.json states {said_under}, not above the air; a part's heat flows from its "
                "junction through its case and board to the air (SPRA953D, section 4, figure 4-1, page 10), "
                "so it is set aside"
            )
        if part.stated:
            idle = [
                t
                for t in part.stated.celsius
                if t not in under
                and not any(_stated_at(r) is not None and abs(r["ambient"] - t) <= TEMP_MATCH for r in rows)
            ]
            if idle:
                not_judged.append(
                    f"{name}: sim/thermal.json states its {STATED[part.stated.figure]} temperature at "
                    f"{celsius(idle)} ambient, where no run of {part.deck} stands"
                )
        if not rows:
            continue
        # On a heat sink equation 5 takes theta_jc at every run, so its board is asked for too.
        # A figure that equation 5 outweighed at a run (`beside`) was still worked there: its board is
        # asked for too, as before the record named equation 5's figure.
        beside = [r["beside"]["figure"] for r in rows if "beside" in r]
        used = list(dict.fromkeys([r["figure"] for r in rows] + beside + (["theta_jc"] if sunk else [])))
        # A theta_ja on no named board was taken 2 times; every other figure on no named board holds no part.
        unboarded = [f for f in used if f not in term.get("boards", {}) and f != "theta_ja"]
        not_judged += [
            f"{name} not held: its facts ({entry.where}) name no JEDEC board for {f}: write `boards` in "
            "`thermal` from the datasheet's thermal table"
            for f in unboarded
        ]
        # A junction from a stated temperature under the one theta_ja gives on the 2s2p board, which
        # SPRA953D calls a best case (section 1.2, page 3), holds no part. With no theta_ja on the 2s2p
        # board nothing bounds a stated temperature, so it holds no part either. A case the project
        # states on a heat sink is what theta_jc was devised for (section 2, page 6; section 2.2,
        # equation 5, page 7): the 2s2p board bounds it not.
        ja_board = term.get("boards", {}).get("theta_ja") if "theta_ja" in term else None
        from_stated = [r for r in rows if _stated_at(r) is not None]
        best, unchecked = [], []
        if from_stated and not sunk:
            if ja_board == "2s2p":
                for r in from_stated:
                    ja = r["ambient"] + term["theta_ja"] * r["watts"]
                    if r["junction"] < ja:
                        best.append((r, ja))
            else:
                unchecked = from_stated
        if unchecked:
            r = unchecked[0]
            if "theta_ja" not in term:
                why = "its facts give no theta_ja"
            elif ja_board is None:
                why = "its facts name no JEDEC board for theta_ja"
            else:
                why = (
                    f"its facts give theta_ja on {ratings.BOARDS[ja_board]}, which SPRA953D calls a "
                    "typical case"
                )
            not_judged.append(
                f"{name} not held {_at(r['run'])}{_more(len(unchecked) - 1)}: its stated "
                f"{STATED[r['figure']]} {r['from']:g} C, which gives a junction of {r['junction']:.5g} C, "
                f"was checked against no board: {why}, and only theta_ja on {ratings.BOARDS['2s2p']}, a best "
                "case and no bound (SPRA953D, section 1.2, page 3), is the floor the gate holds a stated "
                "temperature's junction to"
            )
        if best:
            r, ja = best[0]
            not_judged.append(
                f"{name} not held {_at(r['run'])}{_more(len(best) - 1)}: its stated "
                f"{STATED[r['figure']]} {r['from']:g} C gives a junction of {r['junction']:.5g} C, under the "
                f"{ja:.5g} C theta_ja gives on {ratings.BOARDS['2s2p']}, which SPRA953D calls a best case "
                "(section 1.2, page 3)"
            )
        # SPRA953D gives theta_jb as a first-pass estimation only, with no bound (section 4, page 10).
        rough = [r for r in rows if r["figure"] == "theta_jb"]
        if rough:
            not_judged.append(
                f"{name} not held {_at(rough[0]['run'])}{_more(len(rough) - 1)}: its junction there comes "
                "from theta_jb, which SPRA953D calls useful for a first-pass estimation only and gives no "
                "bound on (section 4, page 10); psi_jb gives the junction from the board's temperature "
                "(section 5.1, equation 9, page 11)"
            )
        read_once = [f"the facts {entry.where}"] if not entry.read_twice else []
        if rule is not None and rule.second_reader == "no":
            read_once.append(f"{pack.name} rule {rule.id}")
        worst = max(rows, key=lambda r: r["junction"])
        over = [r for r in rows if r["junction"] > most]
        parts[ref] = {
            "mpn": part.mpn,
            "facts": entry.where,
            "theta_ja": term.get("theta_ja"),
            "figures": {f: term[f] for f in used},
            "boards": {
                f: term.get("boards", {}).get(f, "unnamed" if f == "theta_ja" else None) for f in used
            },
            "junction_max": rated,
            "limit": most,
            "limit_source": said,
            "assumes": "; ".join(
                [assumes(f, term, inner) for f in used] + ([sink_assumes(term)] if sunk else [])
            ),
            "read_once": read_once,
            "written": rows[0] if rows[0]["run"] == WRITTEN else None,
            "worst": worst,
            "runs": len(rows),
            # Held only when every run and every corner was judged, each on a figure whose board the
            # facts name (or theta_ja on no named board, taken 2 times) and that SPRA953D bounds, no
            # stated temperature was set aside, and none gives a junction under the 2s2p best case; None
            # when some were not.
            "held": False
            if over
            else (
                None
                if unknown
                or part.deck in unrun
                or unstated
                or unboarded
                or under
                or lacking
                or best
                or unchecked
                or rough
                else True
            ),
        }
        if "theta_ja" in used and margin != 1.0:
            parts[ref]["margin"] = {"theta_ja": margin, "source": UNNAMED_SOURCE}
        if (
            ja_board == "2s2p"
            and margin == 1.0
            and any(r["figure"] == "theta_ja" and r.get("equation") != "5" for r in rows)
        ):
            # SPRA953D calls the 2s2p figure a best case, with as much as a 50 % RthetaJA variation from
            # the board alone (section 1.2, page 3): a part judged on it stands with no margin.
            parts[ref]["no_margin"] = True
        if from_stated or sunk:
            parts[ref]["stated"] = {
                "figure": part.stated.figure,
                "temperature": STATED[part.stated.figure],
                "source": part.stated.source,
            }
        if sunk:
            parts[ref]["stated"]["heat_sink"] = sink.record()
            # The equation that gave the worst junction, with its section and page.
            parts[ref]["equation"] = EQUATIONS[worst["equation"]]
        if from_stated:
            if "theta_ja" in term:
                # What theta_ja gives where a stated temperature judged, so the owner sees how far the
                # statement moves the verdict.
                gives = [(r["ambient"] + term["theta_ja"] * r["watts"], r) for r in from_stated]
                ja, r = max(gives, key=lambda g: g[0])
                parts[ref]["theta_ja_gives"] = {
                    "run": r["run"],
                    "ambient": r["ambient"],
                    "junction": ja,
                    "theta_ja": term["theta_ja"],
                    "board": ja_board,
                }
        if over:
            # Equation 5 takes theta_jc from the ambient, whatever judged the run before it.
            figure = "theta_jc" if worst.get("equation") == "5" else worst["figure"]
            start = (
                f"{worst['ambient']:g} C"
                if figure == "theta_ja" or worst.get("equation") == "5"
                else f"{STATED[figure]} {worst['from']:g} C at {worst['ambient']:g} C ambient "
                f"({part.stated.source})"
            )
            through = f"{term[figure]:g} C/W"
            if worst.get("margin"):
                through = f"{worst['margin']:g} x {through}"
            if worst.get("equation") == "5":
                through = (
                    f"({term[figure]:g} C/W + theta_cs {sink.theta_cs:g} C/W + theta_sa "
                    f"{sink.theta_sa:g} C/W of the heat sink, {sink.name} ({sink.source}))"
                )
            measure_said = f"{measure}, {EQUATIONS[worst['equation']]}" if sunk else measure
            more = len(over) - 1
            failures.append(
                f"{name} at {worst['ambient']:g} C ambient: junction {worst['junction']:.5g} C, over "
                f"{most:g} C ({worst['run']}"
                + (f", and {more} more run{'s' if more > 1 else ''}" if more else "")
                + f"): {start} + {through} x {worst['watts']:.5g} W of {measure_said}, {figure} and "
                f"junction_max of {entry.thermal_source}, {ratings._p(term['page'])}, "
                f"{_board(figure, term, inner)}; "
                f"limit {said}"
            )
    return {"failures": failures, "not_judged": not_judged, "parts": parts}


def block_judge(
    ref: str,
    mpn: str,
    entry: ratings.Facts,
    pack: ratings.Pack,
    watts: float,
    ambients: list[float],
    inner: int | None,
) -> list[str]:
    """A block's part judged as the SIM gate judges its row (`judge`), at the block's greatest heat and at
    each ambient it names: the gate's failures and not-judged lines, empty when the gate would hold it. A
    block that works a junction itself calls this, so it never accepts what the gate then fails."""
    plan = Plan(pack.name, {ref: Part(ref, mpn, "block", "p", "the block's greatest heat")})
    runs = {"block": [(WRITTEN if i == 0 else f"{t:g} C", t, {"p": watts}) for i, t in enumerate(ambients)]}
    judged = judge(plan, runs, [entry], pack, None, inner)
    return judged["failures"] + judged["not_judged"]


def lines(details: dict) -> list[str]:
    """The SIM gate's thermal lines from its record: that no junction was judged, or each part's junction
    as written and at its worst, what it started from, its limit and what it rests on. `sim` and `gates`
    print them, and `gates --report` writes them, where a reviewer decides a board is done."""
    said = []
    board = (details.get("thermal") or {}).get("board") or {}
    if (details.get("thermal") or {}).get("pack_line"):  # the pack that judged, on a line of its own
        said.append(details["thermal"]["pack_line"])
    for record in [*(board.get("bounded") or {}).values(), *(board.get("ambient") or {}).values()]:
        said.append(record["line"])
    said += list((((details.get("thermal") or {}).get("board") or {}).get("accepted") or {}).values())
    if (details.get("thermal") or {}).get("unplanned"):
        said.append(details["thermal"]["unplanned"])
    if ((details.get("thermal") or {}).get("board") or {}).get("line"):
        said.append(details["thermal"]["board"]["line"])
    for ref, part in ((details.get("thermal") or {}).get("parts") or {}).items():
        w, worst = part["written"], part["worst"]
        sink = (part.get("stated") or {}).get("heat_sink")
        said.append(
            f"thermal {ref}: junction "
            + (f"{w['junction']:.5g} C as written ({w['ambient']:g} C), " if w else "not judged as written, ")
            + f"{worst['junction']:.5g} C at its worst of {part['runs']} "
            f"run{'s' if part['runs'] > 1 else ''} ({worst['run']})"
            + (
                f", from {part['stated']['temperature']} {worst['from']:g} C at {worst['ambient']:g} C "
                f"ambient ({part['stated']['source']})"
                if worst.get("from") is not None
                else ""
            )
            + (
                f", the case on a heat sink, {sink['name']}, theta_cs {sink['theta_cs']:g} C/W and "
                f"theta_sa {sink['theta_sa']:g} C/W ({sink['source']}), the worst junction by "
                f"{part['equation']}"
                if sink
                else ""
            )
            + f"; limit {part['limit']:g} C"
            + (UNSAID_OPERATING if UNSAID_OPERATING in part["limit_source"] else "")
            + (
                f"; where a stated temperature judged, theta_ja {gives['theta_ja']:g} C/W "
                + (
                    f"on {ratings.BOARDS[gives['board']]}"
                    if gives["board"]
                    else "on no JEDEC board its facts name"
                )
                + f" gives {gives['junction']:.5g} C at its worst ({gives['run']})"
                if (gives := part.get("theta_ja_gives"))
                else ""
            )
            + ("; not judged at every run" if part["held"] is None else "")
            + (f"; {NO_MARGIN}" if part.get("no_margin") and part["held"] else "")
            + f"; {part['assumes']}"
            + (f"; read once: {', '.join(part['read_once'])}" if part["read_once"] else "")
        )
    return said
