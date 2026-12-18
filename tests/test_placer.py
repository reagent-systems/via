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
import json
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


class LBoard(kicadgen.Design):
    """A board whose edge is a polygon the design draws itself: an L, 40 x 30 mm less its top right
    20 x 15 mm, as a design with an outline of its own gives it (examples/fan-bulb's BulbDesign)."""

    L = [(100.0, 100.0), (120.0, 100.0), (120.0, 115.0), (140.0, 115.0), (140.0, 130.0), (100.0, 130.0)]

    def outline_polygon(self, inset: float = 0.0, n: int = 8) -> list[tuple[float, float]]:
        (x1, y1), (x2, _), (_, y2), (x3, _), (_, y3), _ = self.L
        i = inset
        top, notch = [(x1 + i, y1 + i), (x2 - i, y1 + i)], [(x2 - i, y2 + i), (x3 - i, y2 + i)]
        return [*top, *notch, (x3 - i, y3 - i), (x1 + i, y3 - i)]

    def inside_outline(self, x: float, y: float, margin: float = 0.0) -> bool:
        return kicadgen._inside_polygon(x, y, self.outline_polygon(margin))


def test_parts_stay_inside_an_outline_that_is_a_polygon():
    """8 blocks fill most of the L: none stands in the corner the outline leaves out, and every pad
    keeps the edge clearance from the polygon's edge, the notch's 2 edges too."""
    d = chain(8)
    d.__class__ = LBoard
    result = placer.place(d, chain_rules(8))
    assert result.problems == []
    assert overlaps(d) == []
    notch = (120.0, 100.0, 140.0, 115.0)
    edge = d.board_rules()["min_copper_edge_clearance"]
    for p in d.parts[1:]:
        x1, y1, x2, y2 = d.courtyard_box(p)
        assert not (x1 < notch[2] and notch[0] < x2 and y1 < notch[3] and notch[1] < y2), p.ref
        assert all(d.inside_outline(x, y) for x, y in ((x1, y1), (x2, y1), (x2, y2), (x1, y2))), p.ref
    for b in d.pad_boxes():
        if b.ref != "J1":
            corners = ((b.x1, b.y1), (b.x2, b.y1), (b.x2, b.y2), (b.x1, b.y2))
            assert all(d.inside_outline(x, y, edge - 1e-6) for x, y in corners), (b.ref, b.number)
    # A part fixed in the notch is named.
    d = chain(1)
    d.__class__ = LBoard
    d.add("J2", "Connector_Generic:Conn_01x03", "OUT", HEADER, sch_at=(0, 0), pcb_at=(130.0, 107.0),
          nets={"1": "VCC", "2": "S1", "3": "GND"})  # fmt: skip
    lines = placer.place(d, chain_rules(1)).problems
    assert any(line.startswith("outline: J2's courtyard") for line in lines)


def test_a_part_on_the_back_may_stand_under_a_header_s_body_and_never_on_its_pins():
    """J1's pins come through the board; its body stands on the front only. R2 on the back, held 1 mm
    from pin 3, stands inside J1's courtyard seen from above, 0.2 mm or more from each pin's pad."""
    d = chain(1)
    rules = chain_rules(1)
    rules.side("R2", "B.Cu")
    rules.near("R2", "J1", "3", 1.0)
    assert placer.place(d, rules).problems == []
    parts = {p.ref: p for p in d.parts}
    r2, j1 = d.courtyard_box(parts["R2"]), d.courtyard_box(parts["J1"])
    assert r2[0] < j1[2] and j1[0] < r2[2] and r2[1] < j1[3] and j1[1] < r2[3]
    for pad in d.pad_boxes(only=parts["J1"]):
        assert placer._gap(r2, (pad.x1, pad.y1, pad.x2, pad.y2)) >= 0.2 - 1e-6
    # Fixed on a pin, it is named.
    d = chain(1)
    parts = {p.ref: p for p in d.parts}
    parts["R2"].pcb_at, parts["R2"].pcb_layer = (102.5, 112.5), "B.Cu"
    lines = placer.place(d, chain_rules(1)).problems
    said = "holes: J1 pad 1 comes through the board 0 mm from R2's courtyard"
    assert any(line.startswith(said) for line in lines)


USB_C = "Connector_USB:USB_C_Receptacle_HCTL_HC-TYPE-C-16P-01A"


def usb_board() -> kicadgen.Design:
    """KiCad's HCTL USB-C fixed on the front: its 2 pegs are NPTH holes of 0.65 mm with `*.Mask` alone,
    no copper, 2.89 mm either side of its centre and 2.605 mm above it."""
    d = kicadgen.Design(
        "peg", uuid.UUID("0c5a2f7e-41d6-4b8e-a3f9-5d27c1e08b65"), outline=(100, 100, 120, 115)
    )
    d.add("J1", "Connector:USB_C_Receptacle_USB2.0_16P", "USB", USB_C, sch_at=(0, 0), pcb_at=(110.0, 106.0),
          nets={"A4": "VBUS", "B4": "VBUS", "A1": "GND", "B1": "GND"})  # fmt: skip
    d.add("R1", "Device:R", "1k", R0603, sch_at=(0, 0), nets={"1": "VBUS", "2": "SENSE"})
    return d


def test_a_part_on_the_back_never_stands_on_a_peg_hole_with_no_copper():
    """R1 on the back at (107.41, 103.395), turned 90, holds J1's left peg in its courtyard: check said
    nothing and the placer called the place legal, since a hole with no copper layer was no hole to them."""
    d = usb_board()
    parts = {p.ref: p for p in d.parts}
    parts["R1"].pcb_at, parts["R1"].pcb_layer, parts["R1"].pcb_rot = (107.41, 103.395), "B.Cu", 90
    assert placer.check(d, placer.Rules()) == [
        "holes: J1 the hole at (107.11, 103.395) comes through the board 0 mm from R1's courtyard, under the "
        "spacing 0.2 mm (both fixed)"
    ]
    rules = placer.Rules()
    rules.side("R1", "B.Cu")
    b = placer._Board(usb_board(), rules)
    b.put("J1", 110.0, 106.0, 0.0)
    assert not b.legal("R1", 107.41, 103.395, 90)
    assert b.legal("R1", 107.41, 109.0, 90)  # below the pegs, under the body: the other face is free
    # Pulled to the pin beside the peg, it is placed clear of the hole.
    d = usb_board()
    rules.near("R1", "J1", "A4", 1.0)
    assert placer.place(d, rules).problems == []
    r1 = d.courtyard_box({p.ref: p for p in d.parts}["R1"])
    for x in (110.0 - 2.89, 110.0 + 2.89):
        peg = (x - 0.325, 106.0 - 2.605 - 0.325, x + 0.325, 106.0 - 2.605 + 0.325)
        assert placer._gap(r1, peg) >= 0.2 - 1e-6


def test_a_chip_moves_with_the_parts_its_near_rules_hold():
    """U1 is placed first, by J1, the only part its nets know then. 6 resistors held within 3 mm of
    its output each run 50 mm to the 2 headers at the far end: 6 nets pull the chip and its parts right,
    3 pull them left. No part alone can go: the rules hold each to the chip, and the chip to each. The
    chip and its 7 parts go together, to the headers, and every rule still holds."""
    d = chain(1, outline=(100.0, 100.0, 160.0, 125.0))
    rules = chain_rules(1)
    for j, (ref, y) in enumerate((("J2", 105.0), ("J3", 115.0))):
        nets = {str(k): f"OUT{3 * j + k}" for k in (1, 2, 3)}
        d.add(ref, "Connector_Generic:Conn_01x03", "OUT", HEADER, sch_at=(0, 0), pcb_at=(157.0, y), nets=nets)
    for k in range(1, 7):
        d.add(f"R{k + 2}", "Device:R", "33", R0603, sch_at=(0, 0), nets={"1": "Y1", "2": f"OUT{k}"})
        rules.near(f"R{k + 2}", "U1", "4", 3.0)
    result = placer.place(d, rules)
    assert result.problems == []
    assert overlaps(d) == []
    u1 = next(p for p in d.parts if p.ref == "U1")
    assert u1.pcb_at[0] > 140.0, u1.pcb_at
    assert result.airwire < 200.0, result.airwire


def test_the_lamp_s_driver_is_placed_on_its_own_outline_with_its_mains_clearances():
    """examples/fan-bulb's driver: a cone with 2 tongues, 4 layers, 56 parts on 2 faces, 10 nets of a
    class with 0.8 mm of clearance. 41 parts are placed by rules. Every line left names a fact of the
    15 parts the lamp's mechanics fix (2 chokes and a Hall switch whose courtyards pass the edge, 3
    capacitors 0.1 mm apart): no rule of a placed part is missed, none is without a place, and no pad
    stands nearer a mains net's than 0.8 mm."""
    import placed_boards

    d = placed_boards.driver()
    fixed = placed_boards.DRIVER_FIXED
    for line in d.placement["problems"]:
        what, _, rest = line.partition(": ")
        assert what in ("courtyards", "outline"), line
        named = [w.removesuffix("'s") for w in rest.split()[:3] if w[:1].isupper()]
        assert named and all(ref in fixed for ref in named), line
    assert d.placement["placed"] == 56 and d.placement["seconds"] < 60
    assert d.plane_vias_missed == []
    placed = [b for b in d.pad_boxes() if b.ref not in fixed]
    hv = {"/" + n for n in d.net_classes["HV"]["nets"]} | {n for n in d.net_classes["HV"]["nets"]}
    for a in placed:
        for b in d.pad_boxes():
            if a.ref != b.ref and a.layer == b.layer and a.net != b.net and (a.net in hv or b.net in hv):
                assert gap(a, b) >= 0.8 - 1e-6, (a.ref, a.number, b.ref, b.number)


def far_from(d: kicadgen.Design, nets: tuple[str, ...], others=None) -> float:
    """The least gap from a pad on 1 of `nets` to a pad of another part on another net (1 of `others`,
    where given), on 1 face."""
    boxes = d.pad_boxes()
    return min(
        gap(a, b)
        for a in boxes
        for b in boxes
        if a.net in nets and b.net != a.net and a.ref != b.ref and a.layer == b.layer
        and (others is None or b.net in others)
    )  # fmt: skip


def test_pads_keep_their_net_class_clearance_and_what_the_rules_set_apart():
    """A net class of 1.0 mm on Y1: no other part's pad of another net nearer than that to a pad on it,
    where courtyards 0.2 mm apart leave 2 0603s' pads 0.71 mm apart. `apart` holds S2 0.9 mm from the
    nets outside its list, and leaves S2 and Y2, both in the list, as near as the courtyards allow."""
    plain = chain(3)
    placer.place(plain, chain_rules(3))
    assert far_from(plain, ("/Y1",)) < 0.8
    d = chain(3)
    d.net_class("HV", ["Y1"], clearance=1.0)
    rules = chain_rules(3)
    rules.apart("S2", "Y2", mm=0.9)
    result = placer.place(d, rules)
    assert result.problems == []
    assert far_from(d, ("/Y1",)) >= 1.0 - 1e-6
    rest = tuple({b.net for b in d.pad_boxes()} - {"/S2", "/Y2"})
    assert far_from(d, ("/S2", "/Y2"), rest) >= 0.9 - 1e-6
    # A fixed part too near is named with the 2 pads, the gap and the clearance.
    d = chain(1)
    d.net_class("HV", ["S0"], clearance=3.0)
    d.add("J2", "Connector_Generic:Conn_01x03", "OUT", HEADER, sch_at=(0, 0), pcb_at=(106.5, 112.5),
          nets={"1": "VCC", "2": "S1", "3": "GND"})  # fmt: skip
    lines = [line for line in placer.place(d, chain_rules(1)).problems if line.startswith("clearance: ")]
    assert lines and lines[0].startswith("clearance: J1 pad 2 (S0) and J2 pad ")
    assert "under the 3 mm of S0" in lines[0] and lines[0].endswith("(both fixed)")


TSSOP = "Package_SO:TSSOP-16_4.4x5mm_P0.65mm"


def shifter(pulls: int = 6) -> kicadgen.Design:
    """A 74HC595 in a TSSOP-16 (0.65 mm pitch, 8 pins a side, every pin on a net), its capacitor and
    `pulls` resistors from its outputs to ground, on 30 x 25 mm."""
    namespace = uuid.UUID("5b0e7c1a-92d4-4f63-8a17-c3e9d2f4a650")
    d = kicadgen.Design("shifter", namespace, outline=(100.0, 100.0, 130.0, 125.0))
    d.power_nets = {"VCC": "VCC", "GND": "GND"}
    d.flagged_nets = ["VCC", "GND"]
    nets = {str(k): f"N{k}" for k in range(1, 17)}
    nets.update({"8": "GND", "16": "VCC"})
    d.add("U1", "74xx:74HC595", "74HC595", TSSOP, sch_at=(0, 0), nets=nets)
    d.add("C1", "Device:C", "100n", C0603, sch_at=(0, 0), nets={"1": "VCC", "2": "GND"})
    for k in range(1, pulls + 1):
        d.add(f"R{k}", "Device:R", "10k", R0603, sch_at=(0, 0), nets={"1": f"N{k}", "2": "GND"})
    return d


def meets(a: tuple, b: kicadgen.PadBox) -> bool:
    return a[0] < b.x2 - 1e-6 and b.x1 < a[2] - 1e-6 and a[1] < b.y2 - 1e-6 and b.y1 < a[3] - 1e-6


def test_a_fine_pitch_row_has_fan_out_room_by_its_pitch_and_pin_count():
    """A TSSOP-16's pads stand 0.25 mm apart, under a 0.25 mm track and 2 clearances of 0.2 mm: no
    track passes between 2, so each pin leaves straight out. 8 pins on nets: the room is the clearance
    and 2 rows of vias (0.6 mm and a clearance each), 1.8 mm, in front of each row. A SOT-23-5's rows of
    2 and 3 pins and a 0603 have none: an end pin leaves sideways."""
    d = shifter()
    placer.place(d, placer.Rules())
    rooms = placer.escape_room(d, "U1")
    assert len(rooms) == 2
    u1 = [b for b in d.pad_boxes() if b.ref == "U1"]
    left, right = min(b.x1 for b in u1), max(b.x2 for b in u1)
    for x1, _, x2, _ in rooms:
        assert abs((x2 - x1) - 1.8) < 1e-6
        assert abs(x2 - left) < 1e-6 or abs(x1 - right) < 1e-6
    c = chain(1)
    placer.place(c, chain_rules(1))
    assert placer.escape_room(c, "U1") == [] and placer.escape_room(c, "C1") == []
    # 3 pins of a row on nets, the rest open: 1 lane to turn in and 1 row of vias.
    d = shifter(0)
    part = next(p for p in d.parts if p.ref == "U1")
    part.nets = {"1": "N1", "2": "N2", "3": "N3", "16": "VCC"}
    placer.place(d, placer.Rules())
    assert [round(x2 - x1, 3) for x1, _, x2, _ in placer.escape_room(d, "U1")] == [1.45]


def test_no_other_part_s_pad_stands_in_a_row_s_fan_out_room():
    d = shifter()
    rules = placer.Rules()
    rules.decouple("U1", "C1", within=2.0)
    for k in (1, 3, 6):
        rules.near(f"R{k}", "U1", str(k), 3.0)
    result = placer.place(d, rules)
    assert result.problems == []
    rooms = placer.escape_room(d, "U1")
    others = [b for b in d.pad_boxes() if b.ref != "U1"]
    assert [f"{b.ref}.{b.number}" for b in others for room in rooms if meets(room, b)] == []
    # With no room kept, the parts stand against the row.
    d = shifter()
    rules.escape("U1", 0.0)
    placer.place(d, rules)
    assert placer.escape_room(d, "U1", rules) == []
    u1 = d.courtyard_box(next(p for p in d.parts if p.ref == "U1"))
    near = [p.ref for p in d.parts if p.ref != "U1" and placer._gap(u1, d.courtyard_box(p)) < 0.5]
    assert near != []


def test_a_near_rule_missed_by_the_coarse_grid_is_found_on_the_fine_grid_round_its_pin():
    """best_place refines only round the best 0.5 mm point: chain(37) on 90 x 60 mm missed `near C32 to
    U32 pin 5 within 1 mm` by 25 um (77 s, 2026-12-10) with 11 legal places within reach. The last pass
    searches the fine grid round the pin. Here C1 stands just out of its reach, and the pass brings it in."""
    d = chain(1)
    b = placer._Board(d, chain_rules(1))
    b.put("J1", 102.5, 112.5, 0.0)
    b.put("U1", 115.0, 112.5, 0.0)
    near = next(n for n in b.nears if n.ref == "C1")
    pin = next(p for p in b.shape("U1", 0.0).pads if p[5] == near.pin)
    # 1.8 mm above pin 5 its pads are 1.025 mm from the pin's, as C32's were from U32's
    b.put("C1", round(115.0 + pin[0], 4), round(112.5 + pin[1] - 1.8, 4), 0.0)
    assert b.pad_gap("C1", *b.at["C1"], near) == pytest.approx(1.025)
    assert [m[0] for m in b.missed()] == ["C1"]
    placer._repair(b, [])
    assert b.missed() == []
    assert b.pad_gap("C1", *b.at["C1"], near) <= near.within + 1e-3


def test_a_near_rule_tighter_than_the_fan_out_room_still_holds():
    d = shifter()
    rules = placer.Rules()
    rules.decouple("U1", "C1", within=0.8)
    assert placer.place(d, rules).problems == []
    vcc = d.pad_box("U1", "16")
    cap = next(b for b in d.pad_boxes(only=next(p for p in d.parts if p.ref == "C1")) if b.net == "VCC")
    assert gap(vcc, cap) <= 0.8 + 1e-6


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


# ---- the placement cache (M349): 1 input placed once, its place read back, its rules checked again


def _place_cached(cache: Path, blocks: int = 4, change=None) -> tuple:
    d = chain(blocks)
    rules = chain_rules(blocks)
    if change:
        change(d, rules)
    t0 = time.monotonic()
    result = placer.place(d, rules, cache=cache)
    return d, result, time.monotonic() - t0


def test_unchanged_inputs_are_placed_once_and_read_back_byte_for_byte(tmp_path):
    cache = tmp_path / "build" / "place-cache.json"
    d1, first, t1 = _place_cached(cache, 6)
    assert first.cached is False and d1.placement["cached"] is False
    assert cache.is_file()
    d2, second, t2 = _place_cached(cache, 6)
    assert second.cached is True and d2.placement["cached"] is True
    assert d2.board() == d1.board()
    assert second.problems == first.problems
    assert second.placed == first.placed
    assert t2 < 0.1 * t1, (t1, t2)


def test_a_changed_rule_or_fixed_part_places_again_and_a_value_or_sheet_place_does_not(tmp_path):
    cache = tmp_path / "place-cache.json"
    _place_cached(cache)

    def within(d, rules):
        rules.nears[0].within = 1.4

    def fixed(d, rules):
        next(p for p in d.parts if p.ref == "J1").pcb_at = (102.5, 113.5)

    def value_and_sheet(d, rules):
        r1 = next(p for p in d.parts if p.ref == "R1")
        r1.value = "47"
        next(p for p in d.parts if p.ref == "C1").sch_at = (25.4, 12.7)

    assert _place_cached(cache, change=within)[1].cached is False
    assert _place_cached(cache, change=fixed)[1].cached is False
    d, result, _ = _place_cached(cache, change=value_and_sheet)
    assert result.cached is True
    plain = chain(4)
    placer.place(plain, chain_rules(4))
    assert {p.ref: p.pcb_at for p in d.parts} == {p.ref: p.pcb_at for p in plain.parts}


def test_a_cached_place_is_checked_again_and_its_problem_named(tmp_path):
    """The verdict is never read from the cache: a place that breaks a rule on a hit is named."""
    cache = tmp_path / "place-cache.json"
    d, first, _ = _place_cached(cache, 1)
    assert first.problems == []
    entries = json.loads(cache.read_text(encoding="utf-8"))
    (key,) = entries
    u1 = entries[key]["placed"]["U1"]
    entries[key]["placed"]["C1"] = list(u1)  # C1 on top of U1, as a stale or tampered entry would put it
    cache.write_text(json.dumps(entries), encoding="utf-8")
    _, second, _ = _place_cached(cache, 1)
    assert second.cached is True
    assert any(p.startswith("courtyards: C1 and U1 overlap") or p.startswith("courtyards: U1 and C1 overlap")
               for p in second.problems), second.problems  # fmt: skip


@pytest.mark.parametrize("place", [[109.6, 100.0], [1, 2, "x", "F.Cu"], [1, 2, 0, "In1.Cu"], "C1"])
def test_a_cached_place_of_the_wrong_shape_is_a_miss_not_a_refusal_of_the_design(tmp_path, place):
    """A hand-edited entry once failed `workcenter design` on the design file's place() line."""
    cache = tmp_path / "place-cache.json"
    _, first, _ = _place_cached(cache, 1)
    entries = json.loads(cache.read_text(encoding="utf-8"))
    (key,) = entries
    entries[key]["placed"]["C1"] = place
    cache.write_text(json.dumps(entries), encoding="utf-8")
    _, second, _ = _place_cached(cache, 1)
    assert second.cached is False and second.problems == first.problems
    assert _place_cached(cache, 1)[1].cached is True  # written again whole


def test_no_cache_is_read_or_written_unless_one_is_named(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    d = chain(1)
    assert placer.place(d, chain_rules(1)).cached is False
    assert placer.place(chain(1), chain_rules(1)).cached is False
    assert list(tmp_path.iterdir()) == []


def test_workcenter_design_keeps_the_cache_in_build_and_check_reads_it(tmp_path):
    (tmp_path / "design.py").write_text(
        "import sys\n"
        f"sys.path[:0] = [{str(ROOT / 'tests')!r}]\n"
        "import placer, test_placer as t\n\n"
        "def build():\n"
        "    d = t.chain(1)\n"
        "    placer.place(d, t.chain_rules(1))\n"
        "    return d\n",
        encoding="utf-8",
    )

    def run(*extra: str) -> list[str]:
        out = subprocess.run(
            [sys.executable, str(CLI), "design", str(tmp_path / "design.py"), *extra],
            capture_output=True,
            text=True,
            timeout=600,
            env={**os.environ, "PYTHONDONTWRITEBYTECODE": "1"},
        )
        assert out.returncode == 0, out.stdout + out.stderr
        return [line for line in out.stdout.splitlines() if line.startswith("  placed: ")]

    assert "cached" not in run()[0]
    cache = tmp_path / "build" / "place-cache.json"
    assert cache.is_file()
    board = (tmp_path / "chain.kicad_pcb").read_bytes()
    assert "cached" in run()[0]
    assert (tmp_path / "chain.kicad_pcb").read_bytes() == board
    assert "cached" not in run("--no-cache")[0]
    before = sorted(p.name for p in tmp_path.rglob("*"))
    stamp = cache.stat().st_mtime_ns
    check = subprocess.run(
        [sys.executable, str(CLI), "design", str(tmp_path / "design.py"), "--check", "--json"],
        capture_output=True,
        text=True,
        timeout=600,
        env={**os.environ, "PYTHONDONTWRITEBYTECODE": "1"},
    )
    assert json.loads(check.stdout)["design"]["placement"]["cached"] is True, check.stdout
    assert sorted(p.name for p in tmp_path.rglob("*")) == before
    assert cache.stat().st_mtime_ns == stamp
