"""The check `regulator-layout` (tools/reglayout.py) on the boards of tests/boards/regulator_board.py: the
pass board holds every rule, and each fail board breaks the 1 rule it is named after. Then the ways to
fool it: another reference, another library, a capacitor that is not fitted, a statement that lies."""

from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools"))
import reglayout  # noqa: E402
from ratings import Refusal  # noqa: E402

CLI = ROOT / "tools" / "workcenter"
BOARDS = ROOT / "tests" / "boards"
RULES = (
    "capacitor", "close", "loop", "ground", "diode", "output", "under", "switch-node", "sense", "divider",
    "area",
)  # fmt: skip


def judged(folder: Path) -> reglayout.Judge:
    pcb = next(folder.glob("*.kicad_pcb"))
    sch = pcb.with_suffix(".kicad_sch")
    return reglayout.judge(pcb, sch if sch.is_file() else None)


def copied(tmp_path: Path, name: str = "pass-regulator") -> Path:
    out = tmp_path / name
    shutil.copytree(BOARDS / name, out)
    return out


def change(folder: Path, suffix: str, old: str, new: str, ref: str = "") -> None:
    """`old` to `new` in the file, or in 1 part's footprint or symbol alone."""
    path = next(folder.glob(f"*{suffix}"))
    text = path.read_text(encoding="utf-8")
    if ref:
        head = "\n\t(footprint " if suffix == ".kicad_pcb" else "\n\t(symbol"
        blocks = re.split(f"(?={re.escape(head)})", text)
        n = next(i for i, b in enumerate(blocks) if f'"Reference" "{ref}"' in b)
        assert old in blocks[n]
        blocks[n] = blocks[n].replace(old, new)
        text = "".join(blocks)
    else:
        assert old in text
        text = text.replace(old, new)
    path.write_text(text, encoding="utf-8")


def rules_of(held: reglayout.Judge) -> list[tuple[str, str]]:
    return [(f.status, f.rule) for f in held.found]


def test_the_pass_board_holds_every_rule_and_is_measured():
    """C1's pad ends at 105.925 and U1.2's starts at 106.55: 0.625 mm."""
    held = judged(BOARDS / "pass-regulator")
    assert held.found == []
    assert held.notes[0].startswith("U1 input +12V: C1 0.6")
    assert held.notes[1].startswith("U1 switch node /SW: ")


@pytest.mark.parametrize("rule", RULES)
def test_each_fail_board_breaks_its_own_rule_alone(rule):
    held = judged(BOARDS / f"fail-regulator-{rule}")
    assert rules_of(held) == [("fail", rule)]
    line = held.found[0].line
    assert line.startswith(f"regulator-layout: {rule}: ")
    assert "page" in line.split("[")[-1], "the line names its document and page"
    assert re.search(r"; (add|move|draw|pour|route|take|cut) |, (add|move) ", line), "the line names the step"


def test_every_rule_of_the_file_has_a_fail_board():
    assert set(reglayout.read_rules()["rules"]) == set(RULES)


# ---------------------------------------------------------------- ways to fool it


def test_an_inductor_of_another_reference_and_library_is_still_found(tmp_path):
    out = copied(tmp_path, "fail-regulator-close")
    for suffix in (".kicad_pcb", ".kicad_sch"):
        change(out, suffix, '"L1"', '"X9"')
    change(out, ".kicad_pcb", "Inductor_SMD:L_Coilcraft", "Mine:Coilcraft")
    change(out, ".kicad_sch", '"Device:L"', '"Mine:Choke"')
    assert rules_of(judged(out)) == [("fail", "close")]


def test_a_regulator_from_another_library_is_found_by_its_pins(tmp_path):
    out = copied(tmp_path, "fail-regulator-close")
    change(out, ".kicad_sch", "Regulator_Switching:TPS54233", "Mine:PART7")
    assert rules_of(judged(out)) == [("fail", "close")]


def test_a_power_stage_called_q_is_a_regulator(tmp_path):
    """examples/threadripper-matx names its CSD95490Q5MC stages Q1 to Q14: the reference says transistor
    and the pins say SW, VIN and PGND. The first form of the check passed all 14 without a word."""
    out = copied(tmp_path, "fail-regulator-close")
    change(out, ".kicad_sch", "Regulator_Switching:TPS54233", "Mine:STAGE")
    for suffix in (".kicad_pcb", ".kicad_sch"):
        change(out, suffix, '"U1"', '"Q1"')
    held = judged(out)
    assert rules_of(held) == [("fail", "close")]
    assert held.found[0].text.startswith("Q1.2 (VIN) to its nearest input capacitor")


def test_a_transistor_whose_pins_nothing_names_is_not_judged(tmp_path):
    out = copied(tmp_path)
    change(out, ".kicad_pcb", '"U1"', '"Q1"')
    next(out.glob("*.kicad_sch")).unlink()
    assert rules_of(judged(out)) == [("not judged", "regulator")]


@pytest.mark.parametrize(
    ("suffix", "old", "new", "says"),
    [
        (".kicad_pcb", "(attr smd)", "(attr smd dnp)", "C1, it is marked DNP"),
        (".kicad_pcb", "(attr smd)", "(attr smd exclude_from_bom)", "C1, it is excluded from the BOM"),
        (".kicad_sch", "(dnp no)", "(dnp yes)", "C1, the schematic marks it DNP"),
        (".kicad_sch", "(in_bom yes)", "(in_bom no)", "C1, the schematic leaves it out of the BOM"),
        (".kicad_pcb", '"Value" "10u"', '"Value" "10p"', "C1, 10p"),
        (".kicad_pcb", '"Value" "10u"', '"Value" "GRM21"', "C1, whose value `GRM21` is no capacitance"),
    ],
)
def test_a_capacitor_that_is_not_there_is_not_counted(tmp_path, suffix, old, new, says):
    out = copied(tmp_path)
    change(out, suffix, old, new, "C1")
    held = judged(out)
    assert rules_of(held) == [("fail", "capacitor")]
    assert f"not counted: {says}" in held.found[0].text


def test_a_diode_on_the_other_face_fails(tmp_path):
    out = copied(tmp_path)
    change(out, ".kicad_pcb", '"F.Cu"', '"B.Cu"', "D1")
    assert ("fail", "diode") in rules_of(judged(out))


def test_a_board_whose_pins_have_no_names_is_not_judged_and_never_passes(tmp_path):
    """With no schematic nothing names a pin. The rectifier stands beside L1, and no pin is known."""
    out = copied(tmp_path)
    next(out.glob("*.kicad_sch")).unlink()
    held = judged(out)
    assert rules_of(held) == [("not judged", "regulator")]
    assert 'name U1\'s pins in power.json under "regulator-layout" under `parts`' in held.found[0].text


def state(folder: Path, **data) -> None:
    (folder / "power.json").write_text(json.dumps({"regulator-layout": data}), encoding="utf-8")


def test_the_project_names_the_pins_once_and_the_board_is_judged(tmp_path):
    out = copied(tmp_path, "fail-regulator-close")
    next(out.glob("*.kicad_sch")).unlink()
    pins = {"switch": ["8"], "input": ["2"], "ground": ["7"], "feedback": ["5"], "source": "the datasheet"}
    state(out, parts={"U1": pins})
    assert rules_of(judged(out)) == [("fail", "close")]


def test_an_inductor_on_a_switching_pin_cannot_be_stated_away(tmp_path):
    out = copied(tmp_path)
    state(out, not_regulators={"L1": "a filter"})
    with pytest.raises(Refusal, match=r"not_regulators: L1 stands on U1.8 \(PH\), a switching pin"):
        judged(out)


def test_a_statement_cannot_move_the_switching_pin(tmp_path):
    out = copied(tmp_path)
    state(out, parts={"U1": {"switch": ["1"], "source": "none"}})
    with pytest.raises(Refusal, match="leaves out a pin the symbol names as switching"):
        judged(out)


@pytest.mark.parametrize(
    ("data", "says"),
    [
        ({"parts": {"U9": {"source": "x"}}}, "U9: is not on the board"),
        ({"parts": {"U1": {"input": ["77"], "source": "x"}}}, "U1 has no pin 77"),
        ({"parts": {"U1": {"input": ["2"]}}}, "source"),
        ({"accepted": ["close"]}, "accepted"),
        ({"not_regulators": {"L1": ""}}, "not_regulators: L1"),
    ],
)
def test_a_statement_the_board_does_not_bear_out_is_refused(tmp_path, data, says):
    out = copied(tmp_path)
    state(out, **data)
    with pytest.raises(Refusal, match=re.escape(says)):
        judged(out)


# ---------------------------------------------------------------- finding one, and what is none


def test_2_transistors_in_1_part_are_a_switch_node(tmp_path):
    """U1 read as a dual transistor: pin 2 the high side's drain, 8 the middle, 7 the low side's source.
    D1 is taken off, so the 2nd transistor is what closes the loop."""
    out = copied(tmp_path, "fail-regulator-close")
    change(out, ".kicad_pcb", "(attr smd)", "(attr smd dnp)", "D1")
    path = next(out.glob("*.kicad_sch"))
    body = path.read_text(encoding="utf-8")
    for old, new in (("VIN", "D1"), ("PH", "S1/D2"), ("GND", "S2")):
        assert f'(name "{old}"' in body
        body = body.replace(f'(name "{old}"', f'(name "{new}"')
    path.write_text(body.replace("Regulator_Switching:TPS54233", "Transistor_FET:DUAL"), encoding="utf-8")
    assert ("fail", "close") in rules_of(judged(out))


def test_a_switch_node_of_single_parts_is_judged(tmp_path):
    """U1 with the name of its switching pin and its library gone, and its pins a transistor's: D is VIN, S
    the switch node, and D1 the rectifier."""
    out = copied(tmp_path, "fail-regulator-close")
    text = next(out.glob("*.kicad_sch"))
    body = text.read_text(encoding="utf-8")
    for old, new in (('(name "VIN"', '(name "D"'), ('(name "PH"', '(name "S"')):
        assert old in body
        body = body.replace(old, new)
    text.write_text(body.replace("Regulator_Switching:TPS54233", "Transistor_FET:FET8"), encoding="utf-8")
    assert ("fail", "close") in rules_of(judged(out))


def test_a_pin_called_out_switches_beside_a_rectifier_and_not_on_a_rail(tmp_path):
    """LM2596's switching pin is OUT. With 22 uF from its net to ground that net is a rail: L1 is then a
    filter's coil, and the regulator has no switching pin anybody knows."""
    out = copied(tmp_path, "fail-regulator-close")
    change(out, ".kicad_sch", '(name "PH"', '(name "OUT"')
    assert rules_of(judged(out)) == [("fail", "close")]
    change(out, ".kicad_pcb", '"+3V3"', '"/SW"', "C2")
    assert ("fail", "close") not in rules_of(judged(out))
    assert ("not judged", "regulator") in rules_of(judged(out))


def test_a_ferrite_bead_and_a_board_with_no_inductor_say_nothing(tmp_path):
    assert judged(BOARDS / "pass-layout").found == []
    out = copied(tmp_path)
    change(out, ".kicad_pcb", '"Value" "6.8u"', '"Value" "600R@100MHz"', "L1")
    # The coil is then no coil, and the regulator's switching pin has none: said, not passed.
    assert rules_of(judged(out)) == [("not judged", "regulator")]


@pytest.mark.parametrize(
    ("name", "role"),
    [
        ("SW", "SWITCH"), ("LX1", "SWITCH"), ("PH", "SWITCH"), ("L2", "SWITCH"), ("VREG_LX", "SWITCH"),
        ("VIN", "INPUT"), ("PVIN", "INPUT"), ("VREG_VIN", "INPUT"), ("+VIN", "INPUT"),
        ("PGND", "GROUND"), ("EP", "GROUND"), ("RTN", "GROUND"),
        ("VSENSE", "FEEDBACK"), ("VREG_FB", "FEEDBACK"),
    ],
)  # fmt: skip
def test_the_names_a_pin_is_read_by(name, role):
    assert getattr(reglayout, f"{role}_RE").match(reglayout._bare(name))


@pytest.mark.parametrize("name", ["REFIN", "SWDIO", "SWCLK", "PHY", "LSET", "GPIO1", "SWO"])
def test_a_name_that_only_looks_like_one_is_none(name):
    for role in ("SWITCH", "INPUT", "GROUND", "FEEDBACK"):
        assert not getattr(reglayout, f"{role}_RE").match(name), role


@pytest.mark.parametrize("text", ["I_{TH}", "V_{IN}", "~{SHDN}"])
def test_kicads_marks_are_taken_off_a_name(text):
    assert reglayout._plain(text) in ("ITH", "VIN", "SHDN")


# ---------------------------------------------------------------- the gate


def drc(folder: Path, out: Path, *more: str) -> tuple[int, str]:
    proc = subprocess.run(
        [sys.executable, str(CLI), "drc", str(folder), "--out", str(out), *more],
        capture_output=True,
        text=True,
        check=False,
        env=os.environ,
    )
    return proc.returncode, proc.stdout + proc.stderr


@pytest.mark.engine
@pytest.mark.skipif(shutil.which("kicad-cli") is None, reason="kicad-cli is not installed")
def test_the_drc_gate_passes_strict_and_fails_on_the_1_line(tmp_path):
    code, text = drc(BOARDS / "pass-regulator", tmp_path / "a", "--strict")
    assert code == 0, text
    code, text = drc(BOARDS / "fail-regulator-close", tmp_path / "b")
    assert code == 1, text
    assert "0 errors, 0 warnings" in text
    assert "regulator-layout: 1 fail, 0 not judged" in text
    assert "- regulator-layout: close: U1.2 (VIN) to its nearest input capacitor C1" in text


@pytest.mark.engine
@pytest.mark.skipif(shutil.which("kicad-cli") is None, reason="kicad-cli is not installed")
def test_what_is_not_judged_fails_the_gate_under_strict_alone(tmp_path):
    out = copied(tmp_path)
    next(out.glob("*.kicad_sch")).unlink()
    code, text = drc(out, tmp_path / "a")
    assert code == 0, text
    assert "regulator-layout: not judged: regulator: " in text
    code, text = drc(out, tmp_path / "b", "--strict")
    assert code == 1, text
