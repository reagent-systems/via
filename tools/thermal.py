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
matters (fewer than 2 nets that reach another part; a connector, a switch or a jumper by its footprint,
its symbol and its facts; a passive whose ratings line holds; a part bounded from held facts and
ratings.json), and an asked part that no row of sim/thermal.json judges fails. A part whose facts carry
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
from dataclasses import dataclass, replace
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
# What a part judged on theta_ja on the 2s2p board stands on.
NO_MARGIN = (
    f"held on theta_ja on {ratings.BOARDS['2s2p']} with no margin: SPRA953D calls that board a best case, "
    "not a bound, and gives as much as a 50 % RthetaJA variation between the 1s and 2s2p boards "
    "(section 1.2, page 3)"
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


def read_plan(sim_dir: Path, decks: list[str]) -> tuple[Plan | None, list[str]]:
    """The project's sim/thermal.json: (plan, problems). No file is no plan and no problem."""
    path = sim_dir / PLAN_FILE
    if not path.is_file():
        return None, []
    try:
        data = ratings._keys(PLAN_FILE, ratings._json(path), ("pack", "parts"))
        pack = ratings._text(f"{PLAN_FILE}: pack", data["pack"])
        raw_parts = ratings._object(f"{PLAN_FILE}: parts", data["parts"], "part")
        if not raw_parts:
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
    return Plan(pack, parts), []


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


def limit(rule: ratings.JunctionRule, junction_max: float) -> tuple[float, str]:
    """The derated limit of a junction rated `junction_max`, and how it was found: the least of the
    terms the rule names."""
    terms = []
    if rule.celsius is not None:
        terms.append((rule.celsius, f"{rule.celsius:g} C"))
    if rule.share is not None:
        terms.append((rule.share * junction_max, f"{rule.share:g} x {junction_max:g} C"))
    if rule.below is not None:
        terms.append((junction_max - rule.below, f"{junction_max:g} C - {rule.below:g} C"))
    value = min(t[0] for t in terms)
    if len(terms) == 1:
        return value, f"{value:g} C"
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


def _board(figure: str, term: dict) -> str:
    """Where a figure was measured, as a failure line says it."""
    boards = term.get("boards", {})
    if figure not in boards:
        return f"{figure} on no board its facts name" + (f", {UNNAMED_SAID}" if figure == "theta_ja" else "")
    return f"{figure} on {ratings.BOARDS[boards[figure]]} ({ratings._p(boards['page'])})"


def assumes(figure: str, term: dict) -> str:
    """What a junction from 1 figure rests on: the board it was measured on (SPRA953D, table 3-1, note
    11, page 9) and the method (sections 1.1 to 5.1)."""
    value, boards = term[figure], term.get("boards", {})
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
#   potential, so P = sum of V x I = V x sum of I = 0); a connector, a switch or a jumper that is truly
#   one: its footprint is of KiCad's own connector, switch, jumper, net-tie or battery-holder footprint
#   libraries, its symbol of KiCad's own connector, switch or jumper libraries, and its facts, if any, call
#   it a connector, a switch or a link. A part on an IC's, a diode's or a transistor's package is never
#   one by its symbol or its facts.
# - A resistor, a capacitor, an inductor, a ferrite, a fuse or a crystal by its facts (`PASSIVE_LINES`),
#   on 2 pins (a crystal of KiCad's Crystal footprints) and no package of an IC, a diode or a transistor:
#   covered when `workcenter ratings`, from the held facts, holds (hold, fail or accepted) the line its
#   kind names; where it does not, the part is asked.
# - Every other part is held by (a), a row of sim/thermal.json judge() holds on a thermal figure of its
#   facts, its measure held to the floor `floors` works where one can be worked, or by (b), the bound
#   `bound` works from held ratings and facts alone: its greatest dissipation times theta_ja (2 times on
#   no named board), from the greatest ambient, under the limit. A part with neither fails.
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
    "crystal": (),
}
JUDGED = ("hold", "fail", "accepted")  # the statuses of a ratings line that was worked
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
    is a connector, a switch or a jumper by its footprint, its symbol and its facts (the rule above)."""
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
            f"a connector, a switch or a jumper: its footprint {part.footprint} is of KiCad's {lib} library "
            f"and its symbol {part.symbol} of KiCad's {_library(part)} library"
            + (f", and its facts ({entry.where}) call it a {entry.kind}" if entry is not None else "")
        )
    return ""


def passive_kind(part: ratings.Part, entry: ratings.Facts | None) -> str:
    """The passive kind of a part (a key of PASSIVE_LINES), or "": by its facts, on 2 pins (a crystal on
    a footprint of KiCad's Crystal library) and no package of an IC, a diode or a transistor."""
    if entry is None or PACKAGE_FOOTPRINT_RE.fullmatch(part.footprint):
        return ""
    kind = entry.kind.partition(".")[0]
    if kind not in PASSIVE_LINES:
        return ""
    if kind == "crystal":
        return kind if _fp_library(part) == "Crystal" else ""
    return kind if len(part.pins) == 2 else ""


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
    worked = [f for f in mine if f.status in JUDGED]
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


def _most_watts(ref: str, part: ratings.Part, entry: ratings.Facts, held: Held) -> tuple[float | None, str]:
    """The greatest heat a part can give, from held facts and ratings.json alone: (watts, how) or (None,
    what it lacks). An IC: each supply pin's greatest volts (its net's in ratings.json, else its own `abs`)
    times its greatest current (its facts' `amps`), and each pin that gives or takes a load (output, io,
    open drain, switched, regulated, feedback) its current (ratings.json's on its pin, else its facts'
    `amps`) times the most it can drop (the greatest supply volts, or a regulated net's least volts under
    it, or the pin's net's greatest in ratings.json, and an open drain's own absolute limit); an input,
    analog, open or ground pin takes no steady current (ratings' NO_CURRENT; the ground returns the
    others' currents). A diode: its stated current times its
    forward voltage at a current no less, and its rated reverse voltage times its reverse current, for
    each unit; a clamp, which ratings holds under its standoff, its standoff times its reverse current. A
    MOSFET: the most that stands across it (its rated VDS, or its 2 nets' spans) times its stated current.
    Any other kind has no bound."""
    kind, data = entry.kind, entry.data
    if kind == "ic":
        pins = data["pins"]
        supplies, total, said = [], 0.0, []
        for pin in pins:
            if pin["role"] != "supply":
                continue
            top = _top(pin, pins, part, held)
            if top is None:
                return None, f"ratings.json states no volts on its supply pin {pin['name']}'s net"
            amps = pin.get("amps")
            if not isinstance(amps, (int, float)):
                return None, (
                    f"its facts ({entry.where}) give its supply pin {pin['name']} no `amps`: write the "
                    "datasheet's greatest supply current, with its page"
                )
            supplies.append(top)
            total += top * amps
            said.append(f"{pin['name']} {top:g} V x {amps:g} A")
        if not supplies:
            return None, f"its facts ({entry.where}) give it no supply pin"
        top = max(supplies)
        for pin in pins:
            role = pin["role"]
            if role in NO_CURRENT or role == "supply":
                continue
            stated = [held.amps[f"{ref}.{n}"] for n in pin["numbers"] if f"{ref}.{n}" in held.amps]
            amps = sum(stated) if stated else pin.get("amps")
            if not isinstance(amps, (int, float)):
                return None, (
                    f"its facts ({entry.where}) give its {role} pin {pin['name']} no `amps`, and "
                    "ratings.json "
                    f"states none on {ref}.{pin['numbers'][0]}: write the datasheet's greatest current of "
                    "the "
                    "pin, with its page, or state the pin's load in ratings.json"
                )
            span = _span(part.pins.get(pin["numbers"][0]), held)
            if role == "regulated" and not span and isinstance(pin.get("volts"), list):
                span = (float(pin["volts"][0]), float(pin["volts"][1]))  # the output its facts hold it at
            if role == "regulated" and span:
                drop = max(0.0, top - span[0])
            elif role == "open_drain":
                # an open drain is pulled up from outside: it stands at most at its net's or its own limit
                own = _top(pin, pins, part, held)
                drop = max(top, own if own is not None else top)
            else:
                # a pin the part drives stands between its ground and its supply, or where its net is held
                drop = max(top, span[1]) if span else top
            total += drop * amps
            said.append(f"{pin['name']} {drop:g} V x {amps:g} A")
        return total, " + ".join(said)
    if kind.startswith("diode"):
        units = len(data["diodes"])
        reverse = data.get("amps_reverse")
        if not isinstance(reverse, dict):
            return None, (
                f"its facts ({entry.where}) give no `amps_reverse`: write the datasheet's greatest reverse "
                'current, {"amps": <the MAX>, "volts": <the VR it is given at>, "celsius": <its '
                "temperature>, "
                '"page": <page>}'
            )
        rated = data.get("volts_standoff") if kind == "diode.clamp" else data.get("volts_reverse")
        if not isinstance(rated, (int, float)):
            return None, f"its facts ({entry.where}) give no rated reverse voltage (`volts_reverse`)"
        back = rated * reverse["amps"]
        how = (
            f"{units} x ({rated:g} V, its rated reverse voltage, x {reverse['amps']:g} A, its reverse "
            f"current at {reverse['celsius']:g} C, {ratings._p(reverse['page'])}"
        )
        if kind == "diode.clamp":
            return units * back, how + "; a clamp ratings holds under its standoff passes no forward current)"
        if ref not in held.amps:
            return None, f"ratings.json states no current through it (parts.{ref}.amps)"
        amps = held.amps[ref]
        forward = data.get("volts_forward")
        if not isinstance(forward, dict):
            return None, (
                f"its facts ({entry.where}) give no `volts_forward`: write the datasheet's greatest forward "
                'voltage, {"volts": <the MAX>, "amps": <the IF it is given at>, "page": <page>}'
            )
        if forward["amps"] < amps * (1 - FLOOR_SLACK):
            return None, (
                f"its facts give volts_forward at {forward['amps']:g} A, under the {amps:g} A ratings.json "
                "states through it: write it at a current no less, from the datasheet's forward curve"
            )
        return units * (amps * forward["volts"] + back), (
            f"{how} + {amps:g} A, the current ratings.json states, x {forward['volts']:g} V, its greatest "
            f"forward voltage at {forward['amps']:g} A, {ratings._p(forward['page'])})"
        )
    if kind == "transistor.mosfet":
        if ref not in held.amps:
            return None, f"ratings.json states no current through it (parts.{ref}.amps)"
        amps, units = held.amps[ref], len(data["transistors"])
        volts, whose = data["volts_drain_source"], "its rated VDS"
        unit = data["transistors"][0]
        drain = _span(part.pins.get(ratings._ends(unit["drain"])[0]), held)
        source = _span(part.pins.get(ratings._ends(unit["source"])[0]), held)
        if units == 1 and drain and source:
            across = max(abs(drain[1] - source[0]), abs(source[1] - drain[0]))
            if across < volts:
                volts, whose = across, "the most its 2 nets' spans in ratings.json put across it"
        return units * volts * amps, (
            f"{units} x {volts:g} V, {whose}, x {amps:g} A, the current ratings.json states"
        )
    return None, f"no bound is worked for a part of kind {kind}: only a row of sim/thermal.json judges one"


def bound(ref: str, part: ratings.Part, entry: ratings.Facts | None, held: Held) -> tuple[dict | None, str]:
    """A part shown under its limit by the tool alone (b): its greatest heat from held facts and
    ratings.json (`_most_watts`) times its facts' theta_ja (2 times on no board its facts name, as judge()
    takes it), from the greatest ambient the project states: (record, "") or (None, what it lacks)."""
    if entry is None:
        return None, "it has no facts"
    term = entry.data.get("thermal")
    if not isinstance(term, dict) or "theta_ja" not in term:
        return None, (
            f"its facts ({entry.where}) carry no theta_ja"
            if entry.kind in THERMAL_KINDS
            else f"its facts ({entry.where}) are of kind {entry.kind}, which takes no thermal figure"
        )
    if held.ambient is None:
        return None, (
            'ratings.json states no ambient: write `"ambient": {"max": <the greatest C>, "source": ...}`'
        )
    watts, how = _most_watts(ref, part, entry, held)
    if watts is None:
        return None, how
    ambient, where = held.ambient
    rule = held.pack.junction_rule(kind_of(entry)) if held.pack is not None else None
    rated = term["junction_max"]
    if rule is None:
        most, said = rated, f"{rated:g} C, the part's own rating"
    else:
        most, said = limit(rule, rated)
        said = f"{said} ({held.pack.name}, {rule.where})"
    margin = UNNAMED_MARGIN if "theta_ja" not in term.get("boards", {}) else 1.0
    junction = ambient + margin * term["theta_ja"] * watts
    times = f"{margin:g} x " if margin != 1.0 else ""
    sum_said = f"{ambient:g} C ({where}) + {times}{term['theta_ja']:g} C/W x {watts:.4g} W = {junction:.4g} C"
    if junction > most:
        return None, (f"its bound is over its limit: {sum_said}, over {said}, the greatest heat being {how}")
    return {
        "watts": watts,
        "how": how,
        "junction": junction,
        "limit": most,
        "limit_source": said,
        "ambient": ambient,
        "margin": margin,
        "line": f"thermal {ref}: bounded at {junction:.4g} C, under {said}: {sum_said}; its greatest heat "
        f"{how}; {assumes('theta_ja', term)}",
    }, ""


# The kinds of facts that take a thermal figure (tools/ratings.py, OTHER).
THERMAL_KINDS = ("ic", "diode.rectifier", "diode.clamp", "diode.led", "transistor.mosfet", "transistor.bjt")


def asked_parts(
    net: ratings.Netlist,
    entries: dict[str, tuple[str, ratings.Facts | None]],
    held: Held,
    footprints: frozenset[str] | None,
    symbols: frozenset[str] | None,
) -> dict[str, dict]:
    """The board's parts under the rule above: {"exempt": {ref: why}, "covered": {ref: why}, "bounded":
    {ref: record}, "asked": {ref: why}}; `asked` are the parts (a) alone can hold, each with what it lacks
    for (b) or, for a passive, the ratings line not held. `entries` maps each part to its number and its
    facts entry (None: none); a part missing from it (2 entries speak of it) has its own line."""
    out: dict[str, dict] = {"exempt": {}, "covered": {}, "bounded": {}, "asked": {}}
    for ref in sorted(net.parts, key=_by_ref):
        if ref not in entries:
            continue
        part, entry = net.parts[ref], entries[ref][1]
        why = exempt(net, ref, entry, footprints, symbols)
        if why:
            out["exempt"][ref] = why
            continue
        kind = passive_kind(part, entry)
        if kind:
            ok, said = covered(ref, kind, entry, held)
            out["covered" if ok else "asked"][ref] = said if ok else f"a {kind}: {said}"
            continue
        record, lack = bound(ref, part, entry, held)
        if record is not None:
            out["bounded"][ref] = record
            continue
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
    Regulator_Linear library), "switching" (a switching regulator by its facts or library), "charger" (a
    regulated pin of 100 mA or more), or "" (none of them)."""
    family = entry.data.get("family")
    if family == "regulator.switching" or _library(part) in SWITCHING_LIBRARIES:
        return "switching"
    if family == "regulator.linear" or _library(part) == "Regulator_Linear":
        return "linear"
    big = [
        p for p in entry.data["pins"] if p["role"] == "regulated" and isinstance(p.get("amps"), (int, float))
    ]
    return "charger" if any(p["amps"] >= SIGNAL_AMPS for p in big) else ""


def _load_on(
    net: ratings.Netlist, entries: dict, ref: str, rail: str, amps: dict[str, float]
) -> list[tuple[str, float]]:
    """The loads ratings.json and the facts state beyond a rail (`_beyond`): (the net each stands on,
    its current), from a pin ratings.json gives `amps` or an IC's supply pin whose facts do."""
    found, _ = _beyond(net, entries, rail, ref)
    out, seen = [], set()
    for node in found:
        where = net.parts[node.ref].pins.get(node.pin, rail)
        key = f"{node.ref}.{node.pin}"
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
) -> tuple[dict[str, tuple[float, str]], dict[str, str]]:
    """The least heat each power IC gives at its worst input, where its facts and ratings.json state
    enough, and why it cannot be worked where they do not: ({ref: (watts, how)}, {ref: why}). `power`
    limits it to the board's power parts (None: every IC).

    A linear regulator: (its greatest input less its least output) times the load ratings.json states on
    its output (the regulated pin's own `amps`, else the pins beyond it that ratings.json gives `amps` and
    the supply pins whose facts do) (TI SLVA079, equation 11, page 11: a linear regulator's dissipation
    is its drop times its load current, and more by its own current). A charger: the same drop at the
    current ratings.json states on its regulated pin, the charge current: as it moves from a constant
    current to a constant voltage the cell stands at the least voltage its facts give the pin and the
    current is still the whole (the loads beyond the cell are not its charge current). A switching
    regulator: (1 - its efficiency, from the `switching` term of its facts) times the power its output
    gives its stated loads at their nets' least volts, over that efficiency (TI SLVA477C, section 2: its
    input power is its output power over its efficiency, so its loss is Pout x (1 / eta - 1)). A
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
        if kind == "switching":
            term = entry.data.get("switching") or {}
            eta = term.get("efficiency")
            if not isinstance(eta, (int, float)) or not 0 < eta < 1:
                unworked[ref] = (
                    "its least heat needs its efficiency, a number only its datasheet gives, and its facts' "
                    "`switching` term states none: write `efficiency` into it (the greatest the datasheet's "
                    "efficiency graph gives at the load, with its page)"
                )
                continue
            outputs = [p for p in pins if p["role"] in ("regulated", "switched")]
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
        why = "its facts give no regulated pin with its volts"
        for pin in regulated:
            if not isinstance(pin.get("volts"), list):
                continue
            source = next((p for p in supply if p["name"] == pin.get("from")), supply[0] if supply else None)
            if source is None:
                why = f"its facts give {pin['name']} no supply pin to draw from"
                continue
            feed = part.pins.get(source["numbers"][0])
            rail = part.pins.get(pin["numbers"][0])
            if rail is None:
                continue
            if feed not in volts:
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
            least, whose = pin["volts"][0], f"the least its facts give {pin['name']}"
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
            drop = volts[feed][1] - least
            if drop <= 0:
                why = ""
                continue
            out[ref] = (
                drop * load,
                f"({volts[feed][1]:g} V on {feed}, its greatest, less {least:g} V, {whose}) x {load:g} A, "
                f"{said} (TI SLVA079, equation 11, page 11)",
            )
            break
        if ref not in out and why:
            unworked[ref] = why
    return out, unworked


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
    term = entry.data.get(key)
    if term is None:
        return None, (
            f"its least heat needs its {what}, a number only its datasheet gives, and its facts "
            f"({entry.where}) state no `{key}`: write it, "
            '{"volts": <the MAX>, "amps": <the current it is given at>, "page": <page>}'
        )
    if term["amps"] > current * (1 + FLOOR_SLACK):
        return None, (
            f"its least heat needs its {what} at {current:g} A, the current ratings.json states "
            f"through it, and its facts give it at {term['amps']:g} A, more: write `{key}` at a "
            f"current no greater, from the datasheet's {curve}"
        )
    least = current * term["volts"]
    how = (
        f"{current:g} A, the current ratings.json states through it, x {term['volts']:g} V, its greatest "
        f"{what} at {term['amps']:g} A ({entry.where}, {ratings._p(term['page'])})"
    )
    return (least, how), ""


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


def facts_step(entry: ratings.Facts | None, where: str = "") -> str:
    """What a part's facts lack for the bound (b) by themselves, before ratings.json is read, as a step;
    "" when they lack nothing of their own."""
    if entry is None:
        return (
            f"write its facts from its datasheet ({where or 'none yet'}; `workcenter ratings "
            "--facts-skeleton`, "
            "the ratings skill): a resistor, a capacitor, an inductor, a ferrite, a fuse, a link or a "
            "switch on "
            "2 pins is then covered by the ratings line of its kind; any other part takes `thermal` from "
            f"{POWER_TABLE}"
        )
    if entry.kind not in THERMAL_KINDS:
        return (
            f"its facts ({entry.where}) are of kind {entry.kind}, which takes no thermal figure: write "
            "them as "
            "what its package holds (an ic, a transistor or a diode, the ratings skill)"
        )
    term = entry.data.get("thermal")
    if not isinstance(term, dict) or "theta_ja" not in term:
        return f"write `thermal` with theta_ja into its facts ({entry.where}) from {POWER_TABLE}"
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
    lack = facts_step(entry)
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
    if PASSIVE_WHY_RE.match(why):
        return (
            f"{name} and is not covered: {why}: make `workcenter ratings` hold that line from its facts (the "
            "ratings skill): state what the line lacks, in ratings.json or in its facts"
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
        return f"{name} and is neither judged nor bounded: (a) {lack_a}; (b) {why}: {facts_step(entry)}"
    if why.startswith(("its bound is over its limit", "no bound is worked")):
        step = f"print its power from a deck at every run and name it in sim/thermal.json{row or ''}"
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
    names the parts (b) holds, which need no row; `said` is what the line says of the rest."""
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
    for ref in sorted(power, key=_by_ref):
        if ref in mismatched or ref not in entries:
            continue
        mpn, entry = entries[ref]
        if entry is not None and "thermal" in entry.data and ref in held:
            continue
        failed.append(ref)
        failures.append(power_line(ref, mpn or (entry.name if entry else ""), power[ref], entry, ref in held))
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
    judged = [r for r in power if r not in failed and r not in mismatched]
    record["power_ready"] = judged
    record["power_failed"] = failed
    said_power = (
        f"; {len(power)} part{'s' if len(power) != 1 else ''} asked and not bounded: "
        f"{', '.join(record['power'])}, {len(judged)} of them judged"
        if power
        else ""
    )
    if bounded:
        said_power += f"; {len(bounded)} bounded by their facts: {', '.join(sorted(bounded, key=_by_ref))}"
    said_power += said
    record["bounded"] = {ref: bounded[ref] for ref in sorted(bounded, key=_by_ref)}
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
) -> dict:
    """Each part of the plan at each run of its deck: {"failures", "not_judged", "parts"}.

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
            most, said = (
                rated,
                f"{rated:g} C, the part's own rating: {pack.name} has no junction rule for {kind}",
            )
        else:
            most, how = limit(rule, rated)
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
        # A theta_ja on a board the facts do not name is taken 2 times (UNNAMED_MARGIN).
        margin = UNNAMED_MARGIN if "theta_ja" in term and "theta_ja" not in term.get("boards", {}) else 1.0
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
            "assumes": "; ".join([assumes(f, term) for f in used] + ([sink_assumes(term)] if sunk else [])),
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
        if ja_board == "2s2p" and any(r["figure"] == "theta_ja" and r.get("equation") != "5" for r in rows):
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
                f"junction_max of {entry.source}, {ratings._p(term['page'])}, {_board(figure, term)}; "
                f"limit {said}"
            )
    return {"failures": failures, "not_judged": not_judged, "parts": parts}


def lines(details: dict) -> list[str]:
    """The SIM gate's thermal lines from its record: that no junction was judged, or each part's junction
    as written and at its worst, what it started from, its limit and what it rests on. `sim` and `gates`
    print them, and `gates --report` writes them, where a reviewer decides a board is done."""
    said = []
    for record in (((details.get("thermal") or {}).get("board") or {}).get("bounded") or {}).values():
        said.append(record["line"])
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
