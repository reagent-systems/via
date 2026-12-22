"""Roadmap item 7, the planted fault of the parts the SIM gate asks for, on a whole board: kicad-cli reads
the schematic's parts and ngspice runs the deck, so this file starts both engines.

tests/boards/pass-block-ldo is the linear regulator block's board: U1, a TLV75533PDBVR (parts.csv), whose
facts (tests/boards/library/facts/ti-tlv755p.json) carry junction_max 150 C (TLV755P datasheet SBVS320D,
section 5.1, page 4) and RthetaJA 231.1 C/W with 4 more figures (section 5.4, page 5). Without its row in
sim/thermal.json U1 is not judged and `--strict` fails; with the row it is held.
"""

from __future__ import annotations

import json
import shutil
import subprocess
import sys
from pathlib import Path

import pytest
from conftest import engine

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools"))
import guide  # noqa: E402
import thermal  # noqa: E402

CLI = ROOT / "tools" / "workcenter"
BOARDS = ROOT / "tests" / "boards"

# The documents this file cites, by their ids in rules/references/index.json (`workcenter references rules`).
CITES = {"ti-sbvs320": "sections 5.1 and 5.4, pages 4 and 5"}

needs_engines = engine(
    pytest.mark.skipif(
        shutil.which("ngspice") is None or shutil.which("kicad-cli") is None,
        reason="ngspice or kicad-cli is not installed",
    )
)
# U1 is asked (every fitted part but one the gate shows small, the owner's decision of 2026-12-17), and
# its bound from its facts lacks the span of +3V3, which its regulated pin drives and ratings.json does not
# state (M382: a regulated pin's net may stand under its set voltage): not judged by a row, it fails, plain
# or strict.
UNPLANNED = (
    "thermal: U1 (TLV75533PDBVR) is asked (every fitted part but one the tool shows small) and is neither "
    "judged nor bounded: (b) ratings.json states no volts on +3V3, the net its regulated pin OUT drives: "
)
POWER_SAID = (
    "; 1 part asked and not bounded: U1, {} of them judged; 0 exempt by nature (fewer than 2 nets, or a "
    "switch or a jumper), 2 passives covered by ratings; 2 connectors held by their contacts: J1, J2"
)
# pass-block-ldo's headers J1 and J2 are Sullins PRPC002SAAN-RC, held by their contacts (M387); a line of
# J2's, were it asked again, is set aside here.
HEADER = "thermal: J2 (Connector_Generic:Conn_01x02) is asked"


def own(lines: list[str]) -> list[str]:
    """The lines but the header's."""
    return [line for line in lines if not line.startswith(HEADER)]


def copy_of(tmp_path: Path, board: str = "pass-block-ldo") -> Path:
    shutil.copytree(BOARDS / "library", tmp_path / "boards" / "library")
    project = tmp_path / "boards" / "ldo"
    shutil.copytree(BOARDS / board, project, ignore=shutil.ignore_patterns("build"))
    return project


def sim(project: Path, out: Path) -> tuple[int, dict]:
    proc = subprocess.run(
        [sys.executable, str(CLI), "--json", "sim", str(project), "--out", str(out), "--strict"],
        capture_output=True,
        text=True,
        check=False,
    )
    return proc.returncode, json.loads(proc.stdout)[0]


@needs_engines
def test_a_part_with_thermal_facts_and_no_row_is_not_judged_and_the_same_board_with_the_row_is_held(tmp_path):
    """The planted fault: pass-block-ldo with no sim/thermal.json. U1's facts carry a thermal figure, so
    the gate asks for it: 1 not-judged line, a failure under --strict. The same board with its row: U1
    held, and the board's line says the plan names the 1 part that carries a figure. pass-block-ldo is
    not GREEN under --strict today for 2 lines of its own (its regulator's load deck, its capacitors'
    data). Taking the file out adds 2 lines to them: U1's, and the gate's older warning that no measure
    of `ldo` moves with temperature, which a deck the file names is spared (the simulate skill, Corners,
    step 3). The row takes both away."""
    project = copy_of(tmp_path)
    plan = (project / "sim" / "thermal.json").read_text(encoding="utf-8")
    (project / "sim" / "thermal.json").unlink()
    code, bare = sim(project, tmp_path / "bare")
    assert code == 1
    asked = [f for f in own(bare["details"]["failures"]) if f.startswith("thermal: ")]
    assert len(asked) == 1 and asked[0].startswith(UNPLANNED), bare["details"]["failures"]
    assert bare["details"]["thermal"]["board"]["unplanned"] == ["U1"]
    (project / "sim" / "thermal.json").write_text(plan, encoding="utf-8")
    code, record = sim(project, tmp_path / "planned")
    assert not [f for f in own(record["details"]["failures"]) if f.startswith("thermal")]
    still = "ldo: no measure moves with temperature: nothing in the deck or its models carries one"
    assert sorted(bare["details"]["failures"]) == sorted([*asked, still, *record["details"]["failures"]])
    assert len(own(record["details"]["failures"])) == 2, record["details"]["failures"]
    heated = record["details"]["thermal"]
    assert heated["parts"]["U1"]["held"] is True
    assert heated["board"]["line"] == (
        "thermal: 1 part of the board carries a thermal figure in its facts: U1; sim/thermal.json names 1 "
        "of them" + POWER_SAID.format(1)
    )


@needs_engines
def test_the_same_board_with_the_regulator_s_figure_taken_out_fails_plain_and_strict(tmp_path):
    """pass-block-ldo passes a plain `sim` with U1 judged. The same board with `thermal` taken out of U1's
    facts (ti-tlv755p.json), its row kept: U1 is asked with no figure, and the board fails without
    --strict on 1 line that names the step. Taking a figure out never turns a board GREEN."""
    project = copy_of(tmp_path)
    code, held = sim_loose(project, tmp_path / "held")
    assert own(held["details"]["failures"]) == [] and held["details"]["thermal"]["parts"]["U1"]["held"], held
    facts = tmp_path / "boards" / "library" / "facts" / "ti-tlv755p.json"
    raw = json.loads(facts.read_text(encoding="utf-8"))
    raw.pop("thermal")
    facts.write_text(json.dumps(raw), encoding="utf-8")
    code, bare = sim_loose(project, tmp_path / "bare")
    assert code == 1 and bare["status"] == "fail"
    assert [f for f in bare["details"]["failures"] if f.startswith("thermal: U1")] == [
        "thermal: U1 (TLV75533PDBVR) is asked (every fitted part but one the tool shows small) and is "
        "neither judged nor bounded: (a) its facts (ti-tlv755p.json) carry no thermal figure; (b) its facts "
        "(ti-tlv755p.json) carry no theta_ja: write `thermal` with theta_ja into its facts (ti-tlv755p.json) "
        "from the datasheet's thermal table (junction_max, theta_ja and the JEDEC board of each figure, with "
        f"the pages); {thermal.ACCEPT_STEP}"
    ]


@needs_engines
def test_a_row_that_names_the_wson_part_for_the_board_s_sot_23_part_fails(tmp_path):
    """Finding L7B-1. parts.csv gives U1 the DBV part, TLV75533PDBVR (RthetaJA 231.1 C/W, SBVS320D
    section 5.4, page 5); the row names the DRV part, TLV75533PDRVR (100.2 C/W, the same table). The gate
    judged U1 on the DRV facts and held it: now the row fails, and U1 is not held."""
    project = copy_of(tmp_path)
    plan = json.loads((project / "sim" / "thermal.json").read_text(encoding="utf-8"))
    plan["parts"]["U1"]["mpn"] = "TLV75533PDRVR"
    (project / "sim" / "thermal.json").write_text(json.dumps(plan), encoding="utf-8")
    code, record = sim(project, tmp_path / "out")
    assert code == 1
    assert (
        "thermal: U1 (TLV75533PDBVR) is judged on facts that are not its own: its row in sim/thermal.json "
        "names TLV75533PDRVR, and parts.csv gives TLV75533PDBVR: write the board's part number in its row "
        "(the simulate skill, A part's temperature, step 3)"
    ) in record["details"]["failures"]
    assert record["details"]["thermal"]["parts"]["U1"]["held"] is False
    assert record["details"]["thermal"]["board"]["line"].endswith(
        "sim/thermal.json names 0 of them" + POWER_SAID.format(0)
    )


@needs_engines
def test_with_the_parts_list_elsewhere_the_regulator_is_not_judged_and_no_part_is_said_to_carry_none(
    tmp_path,
):
    """Finding L7B-2. pass-block-ldo with parts.csv moved to ../parts/catalog.csv (Last Hit's layout) and
    no sim/thermal.json: U1 has no part number, so no facts entry; its 5 pins are the DBV entry's, and
    those of the INA180 and of DMG2305UX-7 (pins 1 to 3), which the battery blocks' facts added to the
    library. The gate cannot say that no part carries a thermal figure: U1 is not judged, a failure under
    --strict."""
    project = copy_of(tmp_path)
    (project / "sim" / "thermal.json").unlink()
    (tmp_path / "boards" / "parts").mkdir()
    (project / "parts.csv").rename(tmp_path / "boards" / "parts" / "catalog.csv")
    code, record = sim(project, tmp_path / "out")
    assert code == 1
    asked = [f for f in record["details"]["failures"] if f.startswith("thermal: U1")]
    # With no number and no facts entry, U1 is asked and cannot be shown small: its 1 line asks for its
    # facts, in place of the line that it may be 1 of 3 entries.
    assert len(asked) == 1 and asked[0].startswith(
        "thermal: U1 (no part number) is asked (every fitted part but one the tool shows small) and is "
        "neither judged nor bounded: (a) it has no facts; (b) it has no facts: write its facts from its "
        "datasheet"
    ), asked
    assert "no part of the board carries" not in record["details"]["thermal"]["board"]["line"]


@needs_engines
def test_with_no_schematic_and_no_plan_the_regulator_a_deck_names_fails_strict(tmp_path):
    """Finding L7B2-1. tests/boards/fail-sim-thermal has a deck, thermal facts and no schematic; with its
    sim/thermal.json taken away the gate judged no junction and passed --strict, while U1 runs at 85 +
    231.1 x 0.1729537 = 124.97 C over ECSS's 110 C (the fixture's own failure). Its deck names
    TLV75533PDBVR, whose facts carry a thermal figure: that number is not judged, and --strict fails."""
    project = copy_of(tmp_path, "fail-sim-thermal")
    (project / "sim" / "thermal.json").unlink()
    code, record = sim(project, tmp_path / "out")
    assert code == 1 and record["status"] == "fail"
    assert [f[:52] for f in record["details"]["failures"]] == [
        "thermal: TLV75533PDBVR (named by ldo.cir) not judged"
    ]


def at_60(project: Path) -> None:
    """The ldo deck's corners at 0 C and 60 C, where U1 runs at 60 + 231.1 x 0.20016 = 106.26 C, over
    NASA EEE-INST-002's 85 C: a row judged there fails by its junction."""
    path = project / "sim" / "corners.json"
    corners = json.loads(path.read_text(encoding="utf-8"))
    corners["temperature"]["values"] = [0, 60]
    path.write_text(json.dumps(corners), encoding="utf-8")


def sim_loose(project: Path, out: Path) -> tuple[int, dict]:
    """`sim` without --strict."""
    proc = subprocess.run(
        [sys.executable, str(CLI), "--json", "sim", str(project), "--out", str(out)],
        capture_output=True,
        text=True,
        check=False,
    )
    return proc.returncode, json.loads(proc.stdout)[0]


def stray(ref: str, mpn: str) -> str:
    return (
        f"thermal: {ref} of sim/thermal.json is no fitted part of the board: the schematic has no {ref}, or "
        f"marks it not fitted, so its row ({mpn}) is not judged: write the row under the board part's "
        "reference, or take it out; if it is the only row, delete sim/thermal.json"
    )


def stray_is_not_judged(tmp_path: Path, project: Path, ref: str, asked: tuple[str, ...] = ()) -> dict:
    """The gate on a board whose only row is a stray, at 60 C: the stray line alone, a warning without
    --strict and a failure with it; no junction line, no part held or failed by the row; the record
    names the row under `strays`; the stray line is the first thermal line, so `next` reaches it before
    the part the row leaves out, and answers it with its own step. `asked`: the parts the board's own
    state leaves asked whatever the row (their lines are set aside)."""
    code, loose = sim_loose(project, tmp_path / "loose")
    own = tuple(f"thermal: {r} (" for r in asked)
    line = stray(ref, "TLV75533PDBVR")
    assert not [
        f
        for f in loose["details"]["failures"]
        if f.startswith("thermal") and not f.startswith(own) and f != line
    ], loose["details"]
    assert loose["details"]["thermal"]["parts"] == {}
    # With an asked part failing, the stray fails too and comes first (`strays_fail`); else it warns.
    said = loose["details"]["failures"] if asked else loose["details"]["warnings"]
    thermal = [w for w in said if w.startswith("thermal: ")]
    assert thermal[0] == stray(ref, "TLV75533PDBVR"), loose["details"]["warnings"]
    assert [w for w in thermal if w.startswith(f"thermal: {ref}")] == [stray(ref, "TLV75533PDBVR")]
    assert loose["details"]["thermal"]["board"]["strays"] == {
        ref: {"mpn": "TLV75533PDBVR", "line": stray(ref, "TLV75533PDBVR")}
    }
    code, strict = sim(project, tmp_path / "strict")
    assert code == 1
    assert [f for f in strict["details"]["failures"] if f.startswith(f"thermal: {ref}")] == [
        stray(ref, "TLV75533PDBVR")
    ]
    assert not [f for f in strict["details"]["failures"] if " junction " in f], strict["details"]
    do, _ = guide.hint("sim", stray(ref, "TLV75533PDBVR"))
    assert do.startswith("Write the row under the reference the board gives the part.")
    assert do.endswith("If it is the only row, delete sim/thermal.json.")
    return loose


@needs_engines
def test_a_row_for_a_reference_the_board_does_not_carry_is_named_and_not_judged(tmp_path):
    """Finding L7B2-5, and the check after it. pass-block-ldo at 60 C with U1's row moved under U2,
    which the board does not carry. The row was judged all the same: U2 at 106.26 C over 85 C failed the
    gate without --strict, and `next` answered that line, for a part the board has not. Now the row is
    named and not judged. U1 is then asked for: its facts carry a thermal figure and no row names it."""
    project = copy_of(tmp_path)
    at_60(project)
    path = project / "sim" / "thermal.json"
    plan = json.loads(path.read_text(encoding="utf-8"))
    plan["parts"] = {"U2": plan["parts"]["U1"]}
    path.write_text(json.dumps(plan), encoding="utf-8")
    # U1 is asked and its bound lacks +3V3's span: left out, it fails, plain or strict, and the
    # stray that leaves it out fails before it, so `next` answers the stray first (the owner's decision of
    # 2026-12-16).
    code, loose = sim_loose(project, tmp_path / "loose")
    assert code == 1 and loose["details"]["thermal"]["parts"] == {}
    said = [f for f in own(loose["details"]["failures"]) if f.startswith("thermal: ")]
    assert said[0] == stray("U2", "TLV75533PDBVR") and said[1].startswith(UNPLANNED), said
    assert not [f for f in loose["details"]["failures"] if " junction " in f], loose["details"]
    assert not [w for w in loose["details"]["warnings"] if w.startswith("thermal: U2")]


@needs_engines
def test_a_row_for_a_part_marked_not_fitted_is_not_judged_and_deleting_the_file_clears_it(tmp_path):
    """pass-block-ldo at 60 C with U1 marked not fitted and its row left in: the row is named and not
    judged (it failed at 106.26 C before). Taking the only row out leaves a file the gate refuses
    (1 part at least is asked); deleting the file, as the line says, clears it."""
    project = copy_of(tmp_path)
    at_60(project)
    sch = project / "node.kicad_sch"
    text = sch.read_text(encoding="utf-8")
    head = text.rindex("(dnp no)", 0, text.index('(property "Reference" "U1"'))
    sch.write_text(text[:head] + "(dnp yes)" + text[head + len("(dnp no)") :], encoding="utf-8")
    # Third review: the schematic alone marking U1 not fitted leaves the board placing it, and the gate
    # fails on that; the board marked as the schematic is, the row is a stray.
    code, record = sim_loose(project, tmp_path / "schematic-only")
    assert code == 1 and record["details"]["failures"][0].startswith(
        "thermal: U1: the schematic marks it not fitted (DNP) and the board places it"
    ), record["details"]["failures"]
    pcb = project / "node.kicad_pcb"
    board = pcb.read_text(encoding="utf-8")
    at = board.index('(property "Reference" "U1"')
    attr = board.index("(attr smd)", at)
    pcb.write_text(board[:attr] + "(attr smd dnp)" + board[attr + len("(attr smd)") :], encoding="utf-8")
    # With U1 not fitted nothing drives +3V3, so ratings holds no capacitor.voltage line of C2: the
    # thermal check asks C2 (M381), whatever the row.
    stray_is_not_judged(tmp_path, project, "U1", asked=("C2", "J2"))
    (project / "sim" / "thermal.json").unlink()
    code, record = sim_loose(project, tmp_path / "deleted")
    said = [*record["details"]["failures"], *record["details"]["warnings"]]
    assert not [line for line in own(said) if "thermal" in line and not line.startswith("thermal: C2 (")], (
        said
    )


@needs_engines
def test_pass_sim_bus_in_place_fails_on_its_made_up_regulator_alone(tmp_path):
    """tests/boards/pass-sim-bus, in place beside tests/boards/library. Its U1 is the fixture's own
    made-up regulator (sim/models/fixreg.lib) on KiCad's TLV75533PDBV symbol. With no parts list, U1 had
    no number and the pins of TLV75533PDBVR's entry, which carries a thermal figure, so the gate could not
    tell and failed --strict. Its parts.csv gives U1 the number FIXREG, which no facts entry names: a part
    with no facts, and the fixture was GREEN under `sim --strict` again until M377."""
    code, record = sim(BOARDS / "pass-sim-bus", tmp_path / "out")
    # Since the owner's decision of 2026-12-17 every part the gate cannot show small is asked: U1, with no
    # facts entry for FIXREG (made up, with no datasheet), and R1, R2, C1 and C2, which have no facts in
    # this fixture, and its headers J1 and J2, connectors with no facts (M387). The fixture fails SIM on
    # those 7 lines, and on nothing else.
    assert code == 1 and record["status"] == "fail", record
    assert [f.split(" (every fitted part")[0] for f in record["details"]["failures"]] == [
        "thermal: C1 (no part number) is asked", "thermal: C2 (no part number) is asked",
        "thermal: J1 (Connector_Generic:Conn_01x02) is asked", "thermal: J2 (no part number) is asked",
        "thermal: R1 (no part number) is asked",
        "thermal: R2 (no part number) is asked", "thermal: U1 (FIXREG) is asked",
    ], record["details"]  # fmt: skip
    board = record["details"]["thermal"]["board"]
    assert board["line"] == (
        "thermal: no part of the board carries a thermal figure in its facts, so no junction is asked for "
        "(7 parts; 6 with no facts entry, which `workcenter ratings` names); 7 parts asked and not bounded: "
        "C1, C2, J1, J2, R1, R2, U1, 0 of them judged; 0 exempt by nature (fewer than 2 nets, or a switch or "
        "a jumper), 0 passives covered by ratings"
    ), board
    assert board["unplanned"] == ["C1", "C2", "J1", "J2", "R1", "R2", "U1"] and board["asked"] == []


@needs_engines
def test_pass_legend_dense_in_place_is_what_it_was_before_the_rule(tmp_path):
    """tests/boards/pass-legend-dense, in place beside tests/boards/library: a legend fixture with no deck.
    Before item 7's rule `sim --strict` skipped it (no sim/*.cir). Its U1, a made-up 8-pin part on an
    SOIC-8, had no number and the pins of 3 entries with a thermal figure, and the rule failed it. Its
    parts.csv gives U1 the number FIXTURE-IC-SOIC-8, which no facts entry names, and it skipped again.
    Third review: U1 is drawn with Connector_Generic:Conn_01x08 on KiCad's SOIC-8 package, and a part
    on an IC's package whose symbol says nothing of it may be a regulator: the rule names it, and the
    gate failed on that 1 line. In the reverse form (M381) nothing is named by its symbol: every part of
    this fixture stands on no net that reaches another part, so no current passes it and none is asked;
    the gate skips, as before item 7's rule."""
    code, record = sim(BOARDS / "pass-legend-dense", tmp_path / "out")
    assert code == 2 and record["status"] == "skip", record
    assert record["summary"] == "no sim/*.cir in project", record
    exempt = record["details"]["thermal"]["board"]["exempt"]
    assert "U1" in exempt and exempt["U1"].startswith("its pins stand on no net that reaches another part")


@needs_engines
def test_a_board_with_no_deck_still_asks_for_its_charger_s_junction(tmp_path):
    """Finding L7B-3. pass-block-charger with its sim/ folder taken away: U1, BQ21040DBVR, whose facts
    carry junction_max 150 C and RthetaJA 130.8 C/W (BQ21040 datasheet, sections 7.1 and 7.4, pages 3 and
    4), is not judged, and --strict fails where the gate skipped before."""
    project = copy_of(tmp_path, "pass-block-charger")
    shutil.rmtree(project / "sim")
    code, record = sim(project, tmp_path / "out")
    assert code == 1 and record["status"] == "fail"
    # U1, Q1, Q2 and the protector U2 are asked (the owner's decision of 2026-12-17), none bounded: no
    # deck gives U1's power, and Q1's, Q2's and U2's facts carry no thermal figure.
    # The headers J1 to J3 have no facts of their own and no parts.csv row: no connector is exempt (M387).
    assert [f.split(" (every fitted part")[0] for f in record["details"]["failures"]] == [
        "thermal: J1 (Connector_Generic:Conn_01x03) is asked",
        "thermal: J2 (Connector_Generic:Conn_01x02) is asked",
        "thermal: J3 (Connector_Generic:Conn_01x02) is asked",
        "thermal: Q1 (CSD17313Q2) is asked",
        "thermal: Q2 (CSD17313Q2) is asked",
        "thermal: U1 (BQ21040DBVR) is asked",
        "thermal: U2 (BQ29700DSER) is asked",
    ]


@needs_engines
def test_a_row_whose_measure_is_no_power_or_whose_least_heat_cannot_be_worked_fails(tmp_path):
    """Second review, finding 2 (b, c), on pass-block-ldo: its row pointed at `p_q = v(in) * 40u`, with
    the load taken out of ratings.json, held U1 at 30 C; and a deck run at 4.0 V, the least of a 4.0 V to
    5.5 V input, held it under its heat at 5.5 V; a row on a current alone held too. Now the first fails
    as no floor can be worked, the second on the floor worked at the greatest input, the third as no
    power; the fixture as written holds."""
    project = copy_of(tmp_path)
    deck = project / "sim" / "ldo.cir"
    deck.write_text(
        deck.read_text().replace("print iout vout p_u1", "let p_q = v(in) * 40u\nprint iout vout p_u1 p_q")
    )
    plan = json.loads((project / "sim" / "thermal.json").read_text())
    plan["parts"]["U1"]["watts"] = "ldo.p_q"
    (project / "sim" / "thermal.json").write_text(json.dumps(plan))
    rated = json.loads((project / "ratings.json").read_text())
    load = rated.pop("parts")
    (project / "ratings.json").write_text(json.dumps(rated))
    code, record = sim(project, tmp_path / "a")
    assert code == 1
    assert [f for f in record["details"]["failures"] if f.startswith("thermal: U1")] == [
        "thermal: U1: not judged: ldo.p_q cannot be held to the least heat U1 gives at its worst input, as "
        "its least heat needs its load, and ratings.json states none on +3V3",
    ]
    plan["parts"]["U1"]["watts"] = "ldo.iout"
    (project / "sim" / "thermal.json").write_text(json.dumps(plan))
    code, record = sim(project, tmp_path / "i")
    assert code == 1 and [f for f in record["details"]["failures"] if f.startswith("thermal: U1")][0] == (
        "thermal: U1: not judged: ldo.iout is no power the deck computes: no `let` or `meas` it is made of "
        "multiplies a voltage or a current or reads a device's power; name the measure that gives its whole "
        "dissipation, its input power less its output power"
    )
    # The honest measure at the least input: under its heat at the greatest input.
    plan["parts"]["U1"]["watts"] = "ldo.p_u1"
    (project / "sim" / "thermal.json").write_text(json.dumps(plan))
    rated["parts"] = load
    rated["nets"]["+5V"]["volts"] = [4.0, 5.5]
    (project / "ratings.json").write_text(json.dumps(rated))
    deck.write_text(deck.read_text().replace("VIN in 0 DC 5.25", "VIN in 0 DC 4.0"))
    code, record = sim(project, tmp_path / "c")
    low = [f for f in record["details"]["failures"] if f.startswith("thermal: U1")]
    assert code == 1 and len(low) == 1 and low[0].startswith("thermal: U1: ldo.p_u1 gives at most 0.0376"), (
        low
    )
    assert "(5.5 V on +5V, its greatest, less 3.2505 V, the least its facts give OUT) x 0.05 A" in low[0]
    code, record = sim(copy_of(tmp_path / "fixture"), tmp_path / "f")
    assert not [f for f in record["details"]["failures"] if f.startswith("thermal: U1")], record
