"""The rules-based placer of tools/placer.py: parts placed by rules, every rule held or named.

Each test builds a design with kicadgen, lets the placer place it, and measures the result on the
Design's own geometry (`courtyard_box`, `pad_box`, `inside_outline`), not on the placer's. A 0603's
courtyard is 2.96 x 1.46 mm (KiCad's Resistor_SMD and Capacitor_SMD libraries), a SOT-23-5's 3.84 x
3.56 mm; a gap between 2 pads is copper edge to copper edge.

The boards of tests/boards/placed_boards.py are 3 of Via's own boards with their typed coordinates
taken out and rules put in; their hand placements are the comparison.
"""

from __future__ import annotations

import hashlib
import math
import os
import subprocess
import sys
import time
import uuid
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools"))
sys.path.insert(0, str(ROOT / "tests" / "boards"))
sys.dont_write_bytecode = True

import kicadgen  # noqa: E402
import placer  # noqa: E402

CLI = ROOT / "tools" / "workcenter"
pytestmark = pytest.mark.skipif(
    not (kicadgen.SYMBOL_DIR / "Device.kicad_sym").is_file(),
    reason="KiCad symbol libraries are not installed",
)
R0603 = "Resistor_SMD:R_0603_1608Metric"
C0603 = "Capacitor_SMD:C_0603_1608Metric"
SOT = "Package_TO_SOT_SMD:SOT-23-5"
HEADER = "Connector_PinHeader_2.54mm:PinHeader_1x03_P2.54mm_Vertical"


def chain(blocks: int, outline=(100.0, 100.0, 140.0, 125.0)) -> kicadgen.Design:
    """A header J1 fixed at the left, then `blocks` buffers in a row: each U with its capacitor C on
    VCC and 2 resistors, R in series to the next buffer and a pull-down. 4 parts a block, + J1."""
    d = kicadgen.Design("chain", uuid.UUID("0c5a2f7e-41d6-4b8e-a3f9-5d27c1e08b64"), outline=outline)
    d.power_nets = {"VCC": "VCC", "GND": "GND"}
    d.flagged_nets = ["VCC", "GND"]
    d.add("J1", "Connector_Generic:Conn_01x03", "IN", HEADER, sch_at=(0, 0), pcb_at=(102.5, 112.5),
          nets={"1": "VCC", "2": "S0", "3": "GND"})  # fmt: skip
    for k in range(1, blocks + 1):
        d.add(f"U{k}", "74xGxx:74LVC1G17", "SN74LVC1G17", SOT, sch_at=(0, 0),
              nets={"2": f"S{k - 1}", "3": "GND", "4": f"Y{k}", "5": "VCC"})  # fmt: skip
        d.add(f"C{k}", "Device:C", "100n", C0603, sch_at=(0, 0), nets={"1": "VCC", "2": "GND"})
        d.add(f"R{2 * k - 1}", "Device:R", "33", R0603, sch_at=(0, 0), nets={"1": f"Y{k}", "2": f"S{k}"})
        d.add(f"R{2 * k}", "Device:R", "100k", R0603, sch_at=(0, 0), nets={"1": f"S{k}", "2": "GND"})
    return d


def chain_rules(blocks: int) -> placer.Rules:
    r = placer.Rules()
    for k in range(1, blocks + 1):
        r.decouple(f"U{k}", f"C{k}", within=1.0)
        r.near(f"R{2 * k - 1}", f"U{k}", "4", 1.5)
    return r


def gap(a: kicadgen.PadBox, b: kicadgen.PadBox) -> float:
    dx = max(a.x1 - b.x2, b.x1 - a.x2, 0.0)
    dy = max(a.y1 - b.y2, b.y1 - a.y2, 0.0)
    return math.hypot(dx, dy)


def overlaps(d: kicadgen.Design) -> list[tuple[str, str]]:
    placed = [p for p in d.parts if p.on_board]
    out = []
    for i, p in enumerate(placed):
        for q in placed[i + 1 :]:
            a, b = d.courtyard_box(p), d.courtyard_box(q)
            if p.pcb_layer == q.pcb_layer and a[0] < b[2] and b[0] < a[2] and a[1] < b[3] and b[1] < a[3]:
                out.append((p.ref, q.ref))
    return out


def test_a_placed_board_has_no_overlap_every_courtyard_inside_and_its_fixed_part_unmoved():
    d = chain(3)
    result = placer.place(d, chain_rules(3))
    assert result.problems == []
    assert overlaps(d) == []
    for p in d.parts:
        x1, y1, x2, y2 = d.courtyard_box(p)
        assert all(d.inside_outline(x, y) for x, y in ((x1, y1), (x2, y1), (x2, y2), (x1, y2))), p.ref
    j1 = next(p for p in d.parts if p.ref == "J1")
    assert (j1.pcb_at, j1.pcb_rot, j1.pcb_layer) == ((102.5, 112.5), 0.0, "F.Cu")
    assert d.check_parts() == []
    # Every free part's centre on the grid of 0.1 mm, at a quarter turn.
    for p in d.parts[1:]:
        assert all(abs(v * 10 - round(v * 10)) < 1e-6 for v in p.pcb_at), p.ref
        assert p.pcb_rot in (0.0, 90.0, 180.0, 270.0)
    assert d.placement["problems"] == [] and d.placement["placed"] == 13


def test_each_near_rule_is_met_within_its_reach_measured_on_the_pads():
    d = chain(3)
    placer.place(d, chain_rules(3))
    for k in (1, 2, 3):
        # C's pad on VCC within 1.0 mm of U's VCC pin; R's pad on Y within 1.5 mm of U's output.
        vcc = d.pad_box(f"U{k}", "5")
        cap = next(
            b for b in d.pad_boxes(only=next(p for p in d.parts if p.ref == f"C{k}")) if b.net == "VCC"
        )
        assert gap(vcc, cap) <= 1.0 + 1e-6
        out = d.pad_box(f"U{k}", "4")
        res = d.pad_box(f"R{2 * k - 1}", "1")
        assert gap(out, res) <= 1.5 + 1e-6


def test_the_placement_is_shorter_in_airwire_than_the_parts_in_a_row():
    """A row of the parts in the order added, 4 mm apart, is the dumbest legal placement: the placer's
    ratsnest is shorter."""
    d = chain(3)
    for k, p in enumerate(d.parts[1:]):
        p.pcb_at = (107.0 + 4.0 * (k % 8), 104.0 + 5.0 * (k // 8))
    row = placer.airwire(d)
    d = chain(3)
    placed = placer.place(d, chain_rules(3)).airwire
    assert placed < row * 0.8, (placed, row)


def test_2_runs_write_the_same_board_byte_for_byte_whatever_the_hash_seed():
    script = (
        "import sys, hashlib; sys.path[:0] = [{tools!r}, {tests!r}]; import test_placer as t, placer; "
        "d = t.chain(4); placer.place(d, t.chain_rules(4)); "
        "print(hashlib.sha256(d.board().encode()).hexdigest())"
    ).format(tools=str(ROOT / "tools"), tests=str(ROOT / "tests"))
    digests = set()
    for seed in ("1", "2"):
        env = {**os.environ, "PYTHONHASHSEED": seed, "PYTHONDONTWRITEBYTECODE": "1"}
        run = subprocess.run(
            [sys.executable, "-c", script], capture_output=True, text=True, env=env, timeout=300
        )
        assert run.returncode == 0, run.stderr
        digests.add(run.stdout.strip())
    d = chain(4)
    placer.place(d, chain_rules(4))
    digests.add(hashlib.sha256(d.board().encode()).hexdigest())
    assert len(digests) == 1


def test_a_rule_that_cannot_be_met_is_named_with_its_measure():
    """A 0603 cannot stand 0.01 mm from a SOT-23-5's pin: its courtyard keeps it further off. The line
    names the rule and the gap the placer reached; the other rules still hold."""
    d = chain(1)
    rules = chain_rules(1)
    rules.near("R2", "U1", "2", 0.01)
    result = placer.place(d, rules)
    assert len(result.problems) == 1
    line = result.problems[0]
    assert line.startswith("near R2 to U1 pin 2 within 0.01 mm: ")
    reached = float(line.rsplit(": ", 1)[1].removesuffix(" mm"))
    assert reached > 0.01
    assert overlaps(d) == []


def test_a_part_with_no_room_on_the_board_is_named_and_never_dropped():
    """6 blocks on a board 12 x 10 mm: J1 and the parts do not fit. Each part left over is named, and
    every rule its place breaks too; every part still has a place."""
    d = chain(6, outline=(100.0, 107.0, 112.0, 117.0))
    result = placer.place(d, chain_rules(6))
    stuck = [p for p in result.problems if "no legal place on the board" in p]
    assert stuck, result.problems
    assert any(p.startswith("courtyards: ") for p in result.problems)
    assert all(p.pcb_at is not None for p in d.parts)


def test_a_fixed_part_that_breaks_a_rule_is_named_as_fixed():
    d = chain(1)
    d.add("J2", "Connector_Generic:Conn_01x03", "OUT", HEADER, sch_at=(0, 0), pcb_at=(103.0, 113.0),
          nets={"1": "VCC", "2": "S1", "3": "GND"})  # fmt: skip
    result = placer.place(d, chain_rules(1))
    assert "courtyards: J1 and J2 overlap (both fixed)" in result.problems


def test_edge_side_rotation_margin_and_keepout_rules_hold():
    d = chain(2)
    # A parts keep-out over the middle of the board, on the front.
    d.keepout([(115.0, 100.0), (125.0, 100.0), (125.0, 125.0), (115.0, 125.0)], parts=True, copper=False)
    rules = placer.Rules()
    for k in (1, 2):  # the margin keeps the capacitors further off than chain_rules' 1.0 mm
        rules.decouple(f"U{k}", f"C{k}", within=1.5)
        rules.near(f"R{2 * k - 1}", f"U{k}", "4", 1.5)
    rules.edge("U2", "bottom")
    rules.side("R4", "B.Cu")
    rules.rotations("U1", 90)
    rules.margin("U1", 0.5)
    result = placer.place(d, rules)
    assert result.problems == []
    parts = {p.ref: p for p in d.parts}
    u1 = d.courtyard_box(parts["U1"])
    for p in d.parts:
        if p.ref != "U1" and p.pcb_layer == "F.Cu":
            box = d.courtyard_box(p)
            apart = max(box[0] - u1[2], u1[0] - box[2], box[1] - u1[3], u1[1] - box[3])
            assert apart >= 0.7 - 1e-6, p.ref  # the board's clearance, 0.2 mm, and the margin
    assert abs(d.courtyard_box(parts["U2"])[3] - 125.0) < 1e-6
    assert parts["R4"].pcb_layer == "B.Cu"
    assert parts["U1"].pcb_rot == 90.0
    assert d.check_parts() == []  # no courtyard in the keep-out


def test_a_rule_that_names_no_part_or_no_pin_raises():
    d = chain(1)
    rules = placer.Rules()
    rules.near("C9", "U1", "5")
    with pytest.raises(ValueError, match="no part on the board named C9"):
        placer.place(d, rules)
    rules = placer.Rules()
    rules.near("C1", "U1", "9")
    with pytest.raises(ValueError, match="U1 has no pad 9"):
        placer.place(chain(1), rules)


def test_decouple_finds_each_capacitor_of_a_supply_pin():
    d = chain(2)
    rules = placer.Rules()
    rules.decouple("U1")  # finds C1 and C2: both join VCC (pin 5, power_in) to GND
    rules.decouple("U2", "C2")  # C2 named here: U1's rule leaves it to U2
    placer.place(d, rules)
    vcc = d.pad_box("U1", "5")
    cap = next(b for b in d.pad_boxes(only=next(p for p in d.parts if p.ref == "C1")) if b.net == "VCC")
    assert gap(vcc, cap) <= 2.0 + 1e-6


def test_60_parts_are_placed_in_seconds():
    """15 blocks, 61 parts, on 60 x 40 mm."""
    d = chain(15, outline=(100.0, 100.0, 160.0, 140.0))
    t0 = time.monotonic()
    result = placer.place(d, chain_rules(15))
    took = time.monotonic() - t0
    assert result.problems == []
    assert overlaps(d) == []
    assert took < 60, took


def test_workcenter_design_prints_each_rule_not_held_and_exits_1(tmp_path):
    (tmp_path / "design.py").write_text(
        "import sys\n"
        f"sys.path[:0] = [{str(ROOT / 'tests')!r}]\n"
        "import placer, test_placer as t\n\n"
        "def build():\n"
        "    d = t.chain(1)\n"
        "    r = t.chain_rules(1)\n"
        "    r.near('R2', 'U1', '2', 0.01)\n"
        "    placer.place(d, r)\n"
        "    return d\n",
        encoding="utf-8",
    )
    run = subprocess.run(
        [sys.executable, str(CLI), "design", str(tmp_path / "design.py")],
        capture_output=True,
        text=True,
        timeout=600,
        env={**os.environ, "PYTHONDONTWRITEBYTECODE": "1"},
    )
    assert run.returncode == 1, run.stdout + run.stderr
    lines = run.stdout.splitlines()
    assert any(line.startswith("  placed: 5 parts by rules, ") for line in lines), run.stdout
    assert any(line.startswith("  place: near R2 to U1 pin 2 within 0.01 mm: ") for line in lines), run.stdout
    assert "1 placement rule(s) not held" in lines[-1]


@pytest.mark.parametrize("board", ["node", "mcu", "radio"])
def test_via_s_own_boards_placed_by_rules_hold_every_rule_with_less_airwire(board):
    """The rules hold on each board, its fixed parts stand where the design put them, and the ratsnest
    is shorter than the hand placement's, which breaks rules the placer holds."""
    import placed_boards

    hand = {"node": lambda: __import__("ratings_node").build(""),
            "mcu": lambda: __import__("block_mcu").build([__import__("block_mcu").ABS25]),
            "radio": placed_boards.radio_design}[board]()  # fmt: skip
    rules = getattr(placed_boards, f"{board}_rules")()
    d = getattr(placed_boards, board)()
    assert d.placement["problems"] == []
    assert overlaps(d) == []
    fixed = {"node": ("J1", "J2", "J3"), "mcu": ("J1",), "radio": ("U1", "J1", "J2")}[board]
    was = {p.ref: (p.pcb_at, p.pcb_rot) for p in hand.parts}
    for p in d.parts:
        if p.ref in fixed:
            assert (p.pcb_at, p.pcb_rot) == was[p.ref]
    assert placer.check(hand, rules) != []
    assert placer.airwire(d) < placer.airwire(hand)
