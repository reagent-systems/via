"""The orientation marks a board's parts carry, held by tools/polarity.py: on the fixtures of
tests/boards/polarity_board.py and on boards written in each test.

A footprint's own frame has y down the board; at rotation 0 a point (px, py) of a part at (100, 100) is
(100 + px, 100 + py). The SO-8 of these tests has its pads at x -+2.475 mm, y -+1.905 and -+0.635, pin 1
upper left and pin 5 lower right, where pin 1 lands when the part is turned 180 degrees.
"""

from __future__ import annotations

import json
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools"))

import kicadgen  # noqa: E402
import polarity  # noqa: E402

BOARDS = ROOT / "tests" / "boards"
FAULTS = {
    "missing": ("missing", "U1", "nothing marks pin 1 (pad 1)"),
    "hidden": ("hidden", "U1", "under the part itself"),
    "wrong-pin": ("wrong pin", "D1", "its mark is at pad 2; the cathode (pad 1)"),
    "zero": ("zero", "U1", "pad 1 is above right of the part"),
    "levels": ("levels", "U1", "U1: pin 1 is lower left at rotation 0"),
}
needs_libs = pytest.mark.skipif(
    not (kicadgen.SYMBOL_DIR / "Device.kicad_sym").is_file(),
    reason="KiCad symbol libraries are not installed",
)

CHEVRON = (
    "(fp_poly (pts (xy -2.6 -2.8) (xy -2.3 -3.2) (xy -2.9 -3.2)) (stroke (width 0.1)) (fill yes) "
    '(layer "F.SilkS"))'
)
BODY = '(fp_rect (start -1.95 -2.45) (end 1.95 2.45) (stroke (width 0.1)) (fill no) (layer "F.Fab"))'
IC = {str(n): ("", "input") for n in range(1, 9)}
LED_PINS = {"1": ("K", "passive"), "2": ("A", "passive")}
SO8 = [(-2.475, -1.905 + 1.27 * i) for i in range(4)] + [(2.475, 1.905 - 1.27 * i) for i in range(4)]
CHIP = [(-0.8, 0.0), (0.8, 0.0)]
LEFT_END = (
    '(fp_line (start -1.5 -0.8) (end -1.5 0.8) (stroke (width 0.12)) (layer "F.SilkS"))'
    '(fp_line (start -1.5 -0.8) (end 0.8 -0.8) (stroke (width 0.12)) (layer "F.SilkS"))'
    '(fp_line (start -1.5 0.8) (end 0.8 0.8) (stroke (width 0.12)) (layer "F.SilkS"))'
)
RIGHT_END = (
    LEFT_END.replace("start -1.5", "start 1.5").replace("end -1.5", "end 1.5").replace("end 0.8", "end -0.8")
)
CHIP_BODY = '(fp_rect (start -0.8 -0.4) (end 0.8 0.4) (stroke (width 0.1)) (fill no) (layer "F.Fab"))'


def fp(ref, pads, art="", name="Mine:thing", at="100 100", size="0.9 0.6", attr="smd", side="F", nets=None):
    rot = at.split()[2] if len(at.split()) > 2 else "0"
    copper = "".join(
        f'(pad "{n}" smd rect (at {x} {y} {rot}) (size {size}) (layers "{side}.Cu" "{side}.Mask")'
        f' (net {n} "{(nets or {}).get(n, f"N{n}")}"))'
        for n, (x, y) in enumerate(pads, 1)
    )
    return (
        f'(footprint "{name}" (layer "{side}.Cu") (at {at}) (property "Reference" "{ref}" (at 0 6 0) '
        f'(layer "{side}.Fab") (effects (font (size 1 1)))) (property "Value" "V-{ref}" (at 0 7 0) '
        f'(layer "{side}.Fab") (effects (font (size 1 1)))) (attr {attr}) {art} {copper})'
    )


def judge(*items, said=None, words=None, edge=True):
    outline = '(gr_rect (start 80 80) (end 120 120) (layer "Edge.Cuts"))' if edge else ""
    root = kicadgen.parse(f"(kicad_pcb {outline} {' '.join(items)})")
    symbols = {ref: polarity.Symbol(lib, pins) for ref, (lib, pins) in (said or {}).items()}
    return polarity.judge(root, symbols, words or {}, polarity.read_pack())


def rules(verdict):
    return [(f.ref, f.rule, f.status) for f in verdict.findings]


U1 = {"U1": ("Mine:chip", IC)}
D1 = {"D1": ("Mine:led", LED_PINS)}


# ---------------------------------------------------------------- the fixtures


@pytest.mark.parametrize("fault", FAULTS)
def test_each_fault_fails_on_its_own_rule_and_on_no_other(fault, capsys):
    rule, ref, says = FAULTS[fault]
    assert polarity.main([str(BOARDS / f"fail-polarity-{fault}")]) == 1
    *lines, last = capsys.readouterr().out.splitlines()
    assert len(lines) == 1 and lines[0].startswith(f"polarity {rule}: {ref}"), lines
    assert says in lines[0] and "rules/polarity-marks.json" in lines[0]
    assert last.startswith("POLARITY RED: 1 fail, 0 not judged")


def test_the_kicad_librarys_footprints_hold_strict(capsys):
    assert polarity.main([str(BOARDS / "pass-polarity"), "--strict"]) == 0
    assert capsys.readouterr().out == (
        "POLARITY HELD: 0 fail, 0 not judged; 4 marked on the silkscreen, 1 go in 1 way only\n"
    )


@needs_libs
@pytest.mark.parametrize("fault", ["", *FAULTS])
def test_the_design_file_writes_the_fixtures_faults(fault, tmp_path):
    folder = BOARDS / (f"fail-polarity-{fault}" if fault else "pass-polarity")
    design = kicadgen.load_design(folder / "design.py")
    pcb, sch = tmp_path / "p.kicad_pcb", tmp_path / "p.kicad_sch"
    pcb.write_text(design.board(), encoding="utf-8")
    sch.write_text(design.schematic(), encoding="utf-8")
    found = [(f.rule, f.ref) for f in polarity.judge_project(pcb, sch).findings]
    assert found == ([FAULTS[fault][:2]] if fault else [])


@pytest.mark.engine
@pytest.mark.parametrize(("name", "code"), [("pass-polarity", 0), ("fail-polarity-wrong-pin", 1)])
def test_the_drc_gate_holds_the_marks(name, code, tmp_path):
    board = tmp_path / name
    shutil.copytree(BOARDS / name, board)
    cli = [sys.executable, str(ROOT / "tools" / "workcenter"), "--json", "drc", str(board)]
    proc = subprocess.run([*cli, "--out", str(tmp_path / "o")], capture_output=True, text=True, check=False)
    assert proc.returncode == code, proc.stdout + proc.stderr
    (result,) = json.loads(proc.stdout)
    marks = result["details"]["polarity"]
    assert marks["red"] == bool(code)
    lines = [line for line in result["details"]["failures"] if line.startswith("polarity ")]
    assert len(lines) == code and lines == marks["failures"]
    assert ("polarity: 1 fail" in result["summary"]) == bool(code)


# ---------------------------------------------------------------- the mark


def test_a_chevron_beside_pin_1_holds():
    v = judge(fp("U1", SO8, CHEVRON + BODY), said=U1)
    assert (rules(v), v.held) == ([], 1)


def test_the_same_chevron_turned_to_pin_5_is_at_the_wrong_pin():
    art = (
        CHEVRON.replace("-2.6 -2.8", "2.6 2.8")
        .replace("-2.3 -3.2", "2.3 3.2")
        .replace("-2.9 -3.2", "2.9 3.2")
    )
    v = judge(fp("U1", SO8, art + BODY), said=U1)
    assert rules(v) == [("U1", "wrong pin", "fail")]
    assert "its mark is at pad 5" in v.findings[0].line


@pytest.mark.parametrize("rot", ["0", "90", "180", "215"])
def test_the_mark_turns_with_the_part(rot):
    assert rules(judge(fp("U1", SO8, CHEVRON + BODY, at=f"100 100 {rot}"), said=U1)) == []


def test_a_part_on_the_back_is_marked_on_the_back():
    flipped = [(x, -y) for x, y in SO8]
    front = CHEVRON.replace("-2.8", "2.8").replace("-3.2", "3.2")
    back = front.replace("F.SilkS", "B.SilkS")
    body = BODY.replace("F.Fab", "B.Fab")
    assert rules(judge(fp("U1", flipped, back + body, side="B"), said=U1)) == []
    assert rules(judge(fp("U1", flipped, front + body, side="B"), said=U1)) == [("U1", "missing", "fail")]


def test_a_mark_on_another_layer_is_no_mark():
    for layer in ("F.Cu", "Cmts.User", "F.Mask", "F.CrtYd"):
        v = judge(fp("U1", SO8, CHEVRON.replace("F.SilkS", layer) + BODY), said=U1)
        assert rules(v) == [("U1", "missing", "fail")], layer


def test_a_mark_on_the_fab_layer_alone_is_said_and_passes():
    cut = '(fp_line (start -1.95 -1.45) (end -0.95 -2.45) (stroke (width 0.1)) (layer "F.Fab"))'
    v = judge(fp("U1", SO8, cut + BODY), said=U1)
    assert (rules(v), v.drawing, v.held) == ([], ["U1"], 0)
    assert "1 marked on the assembly drawing alone (U1" in polarity.summary(v)


def test_a_bare_corner_beside_3_marked_ones_marks_it():
    """The QFN drawing of KiCad 5 to 7: a bracket at each corner but pin 1's."""
    legs = [(sx, sy) for sx in (-1, 1) for sy in (-1, 1) if (sx, sy) != (-1, -1)]
    art = "".join(
        f"(fp_line (start {2.1 * a} {2.6 * b}) (end {1.4 * a} {2.6 * b}) (stroke (width 0.12)) "
        '(layer "F.SilkS"))'
        for a, b in legs
    )
    assert rules(judge(fp("U1", SO8, art + BODY), said=U1)) == []


def test_a_mark_under_another_part_or_off_the_board_is_hidden():
    roof = '(fp_rect (start -3 -3) (end 3 3) (stroke (width 0.1)) (layer "F.Fab"))'
    lid = fp("R9", [(-9, 9), (9, 9)], roof, at="97.4 95")
    v = judge(fp("U1", SO8, CHEVRON + BODY), lid, said=U1)
    assert rules(v) == [("U1", "hidden", "fail")] and "is under R9" in v.findings[0].line
    v = judge(fp("U1", SO8, CHEVRON + BODY, at="100 82.7"), said=U1)
    assert rules(v) == [("U1", "hidden", "fail")] and "off the board" in v.findings[0].line


def test_a_mark_on_a_pad_or_under_a_text_is_hidden():
    dot = (
        "(fp_circle (center -2.475 -1.905) (end -2.275 -1.905) (stroke (width 0.05)) (fill yes) "
        '(layer "F.SilkS"))'
    )
    v = judge(fp("U1", SO8, dot + BODY), said=U1)
    assert rules(v) == [("U1", "hidden", "fail")] and "solder mask opening of U1 pad 1" in v.findings[0].line
    text = '(gr_text "ABC" (at 97.4 97) (layer "F.SilkS") (effects (font (size 1 1) (thickness 0.15))))'
    v = judge(fp("U1", SO8, CHEVRON + BODY), text, said=U1)
    assert rules(v) == [("U1", "hidden", "fail")] and 'under text "ABC"' in v.findings[0].line


def test_a_dot_under_the_smallest_mark_is_none():
    """KLC F5.1's smallest mark is 0.25 mm across: a 0.2 mm dot is none, a 0.3 mm one is."""
    dot = '(fp_circle (center -2.6 -3) (end {} -3) (stroke (width 0.02)) (fill yes) (layer "F.SilkS"))'
    assert rules(judge(fp("U1", SO8, dot.format(-2.52) + BODY), said=U1)) == [("U1", "missing", "fail")]
    assert rules(judge(fp("U1", SO8, dot.format(-2.45) + BODY), said=U1)) == []


# ---------------------------------------------------------------- a text as the mark


def gr(s, x, y):
    return f'(gr_text "{s}" (at {x} {y}) (layer "F.SilkS") (effects (font (size 1 1) (thickness 0.15))))'


def test_a_1_beside_pin_1_marks_it_and_beside_pin_5_fails():
    assert rules(judge(fp("U1", SO8, BODY), gr("1", 96, 98.1), said=U1)) == []
    v = judge(fp("U1", SO8, BODY), gr("1", 104, 101.9), said=U1)
    assert rules(v) == [("U1", "wrong pin", "fail")] and 'the text "1" stands at pad 5' in v.findings[0].line


def test_k_and_a_mark_a_diode_and_plus_marks_a_capacitor():
    led = fp("D1", CHIP, CHIP_BODY)
    assert rules(judge(led, said=D1)) == [("D1", "missing", "fail")]
    assert rules(judge(led, gr("K", 97.8, 100), said=D1)) == []
    assert rules(judge(led, gr("A", 97.8, 100), said=D1)) == [("D1", "wrong pin", "fail")]
    cap, said = (
        fp("C1", CHIP, CHIP_BODY),
        {"C1": ("Device:C_Polarized", {"1": ("", "passive"), "2": ("", "passive")})},
    )
    assert rules(judge(cap, gr("+", 97.8, 100), said=said)) == []
    assert rules(judge(cap, gr("+", 102.2, 100), said=said)) == [("C1", "wrong pin", "fail")]


def test_a_text_that_belongs_to_another_part_is_no_mark():
    near = fp("R1", CHIP, CHIP_BODY, at="95 98.1")
    v = judge(fp("U1", SO8, BODY), near, gr("1", 95.9, 98.1), said=U1)
    assert rules(v) == [("U1", "missing", "fail")]


# ---------------------------------------------------------------- diodes and capacitors


def test_a_diodes_closed_end_is_at_the_pin_the_symbol_names_k():
    assert rules(judge(fp("D1", CHIP, LEFT_END + CHIP_BODY), said=D1)) == []
    assert rules(judge(fp("D1", CHIP, RIGHT_END + CHIP_BODY), said=D1)) == [("D1", "wrong pin", "fail")]
    swapped = {"D1": ("Mine:led", {"1": ("A", "passive"), "2": ("K", "passive")})}
    assert rules(judge(fp("D1", CHIP, LEFT_END + CHIP_BODY), said=swapped)) == [("D1", "wrong pin", "fail")]


def test_a_plus_outweighs_the_hatched_minus_half_of_a_can():
    """KiCad's CP_Radial: a + of 2 lines beside pad 1 and the minus half filled with lines."""
    plus = (
        '(fp_line (start -2.5 -1.5) (end -1.5 -1.5) (stroke (width 0.12)) (layer "F.SilkS"))'
        '(fp_line (start -2 -2) (end -2 -1) (stroke (width 0.12)) (layer "F.SilkS"))'
    )
    hatch = "".join(
        f'(fp_line (start {x} -1.5) (end {x} 1.5) (stroke (width 0.12)) (layer "F.SilkS"))'
        for x in (1.4, 1.5, 1.6, 1.7, 1.8, 1.9, 2.0, 2.1)
    )
    said = {"C1": ("Device:C_Polarized", {"1": ("", "passive"), "2": ("", "passive")})}
    assert rules(judge(fp("C1", CHIP, plus + hatch + CHIP_BODY), said=said)) == []
    turned = plus.replace("-2.5", "2.5").replace("end -1.5 ", "end 1.5 ").replace("(start -2 ", "(start 2 ")
    turned = turned.replace("(end -2 ", "(end 2 ")
    assert rules(judge(fp("C1", CHIP, turned + CHIP_BODY), said=said)) == [("C1", "wrong pin", "fail")]


def test_a_diode_whose_symbol_names_no_cathode_is_not_judged():
    v = judge(fp("D1", CHIP, LEFT_END + CHIP_BODY), said={"D1": ("Mine:x", {"1": ("", "passive")})})
    assert rules(v) == [("D1", "kind", "not judged")]


def test_a_clamp_that_works_both_ways_needs_no_mark():
    both = {"D1": ("Device:D_TVS", {"1": ("A1", "passive"), "2": ("A2", "passive")})}
    assert rules(judge(fp("D1", CHIP, CHIP_BODY), said=both)) == []


# ---------------------------------------------------------------- what needs a mark


def test_a_resistor_needs_none_and_a_renamed_ic_or_led_still_does():
    quiet = {"1": ("", "passive"), "2": ("", "passive")}
    assert rules(judge(fp("R1", CHIP, CHIP_BODY), said={"R1": ("Device:R", quiet)})) == []
    assert rules(judge(fp("R1", SO8, BODY), said={"R1": ("Mine:chip", IC)})) == [("R1", "missing", "fail")]
    assert rules(judge(fp("R1", CHIP, CHIP_BODY), said={"R1": ("Mine:led", LED_PINS)})) == [
        ("R1", "missing", "fail")
    ]


@pytest.mark.parametrize(
    "attr", ["smd dnp", "smd exclude_from_bom", "smd exclude_from_pos_files exclude_from_bom"]
)
def test_a_part_left_out_of_a_file_is_held_all_the_same(attr):
    assert rules(judge(fp("U1", SO8, BODY, attr=attr), said=U1)) == [("U1", "missing", "fail")]
    assert rules(judge(fp("D1", CHIP, CHIP_BODY, attr=attr), said=D1)) == [("D1", "missing", "fail")]


def test_a_copper_pattern_in_neither_file_is_no_part():
    pads = fp("J1", CHIP, attr="smd exclude_from_pos_files exclude_from_bom")
    quiet = {"1": ("Pin_1", "passive"), "2": ("Pin_2", "passive")}
    assert rules(judge(pads, said={"J1": ("Connector_Generic:Conn_01x02", quiet)})) == []


def test_an_ic_whose_symbol_says_nothing_is_known_by_its_designator_or_its_package():
    """8 passive pins with no names, in neither file of the assembler: a U is a part all the same, and so is
    an SO-8 called R9."""
    quiet = {str(n): ("", "passive") for n in range(1, 9)}
    off = "smd exclude_from_pos_files exclude_from_bom"
    said = {"U1": ("Mine:x", quiet), "R9": ("Mine:x", quiet)}
    v = judge(
        fp("U1", SO8, BODY, attr=off), fp("R9", SO8, BODY, name="Package_SO:x", at="110 100"), said=said
    )
    assert rules(v) == [("R9", "missing", "fail"), ("U1", "missing", "fail")]


@pytest.mark.parametrize(
    ("ref", "lib", "name", "words"),
    [
        ("C1", "Device:C_Polarized", "Mine:x", ""),
        ("C1", "Device:C", "Capacitor_Tantalum_SMD:CP_EIA-3528-21_Kemet-B", ""),
        ("C1", "Device:C", "Mine:x", "T491B106K016AT tantalum 10 uF"),
        ("C1", "Mine:cap", "Mine:x", "aluminium electrolytic"),
    ],
)
def test_a_capacitor_is_polarised_when_any_file_says_so(ref, lib, name, words, tmp_path):
    """The last 2 are said by parts.csv alone, whose rows are for a value and a footprint."""
    quiet = {"1": ("", "passive"), "2": ("", "passive")}
    rows = tmp_path / "parts.csv"
    rows.write_text(f"Value,Footprint,Qty,MPN\nV-{ref},{name},1,{words}\n", encoding="utf-8")
    said = polarity.part_words(tmp_path)
    v = judge(fp(ref, CHIP, CHIP_BODY, name=name), said={ref: (lib, quiet)}, words=said)
    assert rules(v) == [(ref, "missing", "fail")]
    rows.write_text(f"Value,Footprint,Qty,MPN\nV-{ref},Mine:thing,1,unpolarized 100n X7R\n", encoding="utf-8")
    said = polarity.part_words(tmp_path)
    assert rules(judge(fp(ref, CHIP, CHIP_BODY), said={ref: ("Device:C", quiet)}, words=said)) == []


def test_a_part_that_goes_in_1_way_needs_no_mark():
    """A SOT-23: 2 pads and 1 opposite. Turned 180 degrees, no lead lands on a pad."""
    v = judge(fp("Q1", [(-1, -0.95), (-1, 0.95), (1, 0)]), said={"Q1": ("Mine:fet", {"1": ("G", "input")})})
    assert (rules(v), v.one_way) == ([], 1)


def test_a_square_part_is_held_at_each_quarter_turn():
    """4 pads round a square body. The mark tells 180 degrees apart; at a quarter turn it must too."""
    pads = [(-1, -1), (-1, 1), (1, 1), (1, -1)]
    body = '(fp_rect (start -1 -1) (end 1 1) (stroke (width 0.1)) (fill no) (layer "F.Fab"))'
    bars = "".join(
        f'(fp_line (start -1 {y}) (end 1 {y}) (stroke (width 0.12)) (layer "F.SilkS"))' for y in (-1.8, 1.8)
    )
    pins = {"U1": ("Mine:chip", {str(n): ("", "input") for n in range(1, 5)})}
    v = judge(fp("U1", pads, body + bars, size="0.6 0.6"), said=pins)
    assert rules(v) == [("U1", "missing", "fail")] and "turned 90 or 180 or 270 degrees" in v.findings[0].line


def test_a_turn_that_joins_the_same_nets_needs_no_mark():
    pins = {"U1": ("Mine:chip", {str(n): ("", "input") for n in range(1, 9)})}
    nets = {n: f"N{(n - 1) % 4}" for n in range(1, 9)}
    assert rules(judge(fp("U1", SO8, BODY, nets=nets), said=pins)) == []


def test_a_part_nothing_describes_is_not_judged_and_fails_strict(tmp_path):
    v = judge(fp("X1", CHIP, CHIP_BODY))
    assert rules(v) == [("X1", "kind", "not judged")]
    (tmp_path / "x.kicad_pcb").write_text(f"(kicad_pcb {fp('X1', CHIP, CHIP_BODY)})", encoding="utf-8")
    project = type("P", (), {"pcb": tmp_path / "x.kicad_pcb", "sch": None})()
    loose, strict = polarity.gate(project, None, False), polarity.gate(project, None, True)
    assert (loose["red"], len(loose["warnings"]), loose["failures"]) == (False, 1, [])
    assert (strict["red"], strict["warnings"], len(strict["failures"])) == (True, [], 1)


def test_a_schematics_sub_sheet_names_its_pins(tmp_path):
    pins = '(pin passive line (name "K") (number "1")) (pin passive line (name "A") (number "2"))'
    lib = f'(symbol "Mine:led" (symbol "led_1_1" {pins}))'
    placed = '(instances (project "p" (path "/a" (reference "D1"))))'
    part = f'(symbol (lib_id "Mine:led") (property "Reference" "D?") {placed})'
    (tmp_path / "sub.kicad_sch").write_text(f"(kicad_sch (lib_symbols {lib}) {part})", encoding="utf-8")
    top = tmp_path / "top.kicad_sch"
    top.write_text('(kicad_sch (sheet (property "Sheetfile" "sub.kicad_sch")))', encoding="utf-8")
    assert polarity.symbols(top)["D1"].pins == {"1": ("K", "passive"), "2": ("A", "passive")}


# ---------------------------------------------------------------- rotation 0


def test_a_through_hole_part_and_a_connector_are_not_held_to_a_zero():
    right = [(-x, y) for x, y in SO8]  # pin 1 upper right
    art = CHEVRON.replace("-2.6 ", "2.6 ").replace("-2.3 ", "2.3 ").replace("-2.9 ", "2.9 ") + BODY
    assert rules(judge(fp("U1", right, art), said=U1)) == [("U1", "zero", "fail")]
    assert rules(judge(fp("J1", right, art), said={"J1": ("Connector:x", IC)})) == []
    hole = fp("U1", right, art).replace(" smd rect", " thru_hole rect")
    assert rules(judge(hole, said=U1)) == []


# ---------------------------------------------------------------- the command


def test_a_file_that_is_no_board_is_refused(tmp_path, capsys):
    bad = tmp_path / "x.kicad_pcb"
    bad.write_text("(kicad_sch)", encoding="utf-8")
    assert polarity.main([str(bad)]) == 2
    assert capsys.readouterr().out.startswith("polarity: refused: ")


@pytest.mark.parametrize("rule", ["missing", "hidden", "wrong pin", "zero", "levels", "not judged"])
def test_next_answers_a_polarity_line_with_the_footprint_or_the_text(rule):
    import guide

    do, read = guide.hint("drc", f"polarity {rule}: U1 at (1, 1) mm on F.SilkS: the reason")
    assert "KiCad library's" in do and "d.text" in do
    assert read == '.claude/skills/board-gates/SKILL.md, "The mechanical checks"'


def test_the_rule_file_cites_each_document_the_code_names():
    pack = polarity.read_pack()
    assert set(polarity.CITES) < set(pack["documents"])
    assert pack["smallest_mark_mm"] == 0.25
    assert not set(pack["any_way_round"]) & set(pack["one_way_round"])
