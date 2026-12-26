"""The generator keeps copper off every hole, slot and edge by the hole check's own distances, on every
layer and without being asked (Design.pullbacks), and the routers and the placer are
handed the same distances.

The check is tools/holes.py; here a design that turns KiCad's own rules down to 0 is written, filled by
KiCad and held to it.
"""

from __future__ import annotations

import json
import math
import shutil
import sys
import uuid
from pathlib import Path

import pytest
from conftest import engine, engine_absent

ROOT = Path(__file__).resolve().parents[1]
BOARDS = ROOT / "tests" / "boards"
sys.path.insert(0, str(ROOT / "tools"))
sys.path.insert(0, str(BOARDS))
sys.dont_write_bytecode = True
import boardroute  # noqa: E402
import holes  # noqa: E402
import holes_board  # noqa: E402
import kicadgen  # noqa: E402
import placer  # noqa: E402

pytestmark = pytest.mark.skipif(
    not (kicadgen.SYMBOL_DIR / "Mechanical.kicad_sym").is_file(), reason="KiCad's libraries are not installed"
)
needs_kicad = engine(pytest.mark.skipif(engine_absent("kicad-cli"), reason="kicad-cli is not installed"))
ISOLATED = holes_board.ISOLATED
BARE = holes_board.BARE
NO_RULES = {"min_hole_clearance": 0.0, "min_copper_edge_clearance": 0.0}
R0603 = "Resistor_SMD:R_0603_1608Metric"


def design(**more) -> kicadgen.Design:
    d = kicadgen.Design(
        name="t", namespace=uuid.UUID(int=78), copper_layers=4, outline=(100.0, 100.0, 140.0, 130.0), **more
    )
    d.power_nets = {"GND": "GND"}
    d.flagged_nets = ["GND"]
    for k, (net, x) in enumerate((("GND", 118.0), ("SIG", 122.0), ("SIG", 126.0))):
        d.add(
            f"J{k + 1}",
            "Connector_Generic:Conn_01x01",
            net,
            holes_board.PIN,
            sch_at=(50.8 + 25.4 * k, 50.8),
            pcb_at=(x, 106.0),
            nets={"1": net},
        )
    return d


def peg(d: kicadgen.Design, at=(106.0, 106.0)) -> None:
    """A bare 3.2 mm hole that is no mounting hole of the design's saying."""
    d.add("H1", "Mechanical:MountingHole", "M3", BARE, sch_at=(50.8, 101.6), nets={}, pcb_at=at)


def reach(polygon, at) -> float:
    """How near `at` the polygon's nearest side comes."""
    sides = zip(polygon, polygon[1:] + polygon[:1], strict=True)
    return min(kicadgen._seg_dist(at, a, b) for a, b in sides)


def test_a_board_whose_own_rules_hold_the_distance_gets_no_area():
    """KiCad's 0.25 mm at a bare hole and 0.3 mm at an edge are over every fab's least: nothing is added,
    so a board made before this one is written as it was."""
    d = design()
    peg(d)
    d.cutouts = [(130.0, 111.0, 131.5, 119.0)]
    assert d.pullbacks() == []


def test_a_rule_turned_down_to_0_brings_an_area_on_each_layer_at_the_check_s_own_distance():
    d = design(rules=dict(NO_RULES))
    peg(d)
    least = {ly: holes.Fab(None).copper("bare", ly, 4).mm for ly in holes_board.ALL}
    areas = [k for k in d.pullbacks() if k["name"].startswith("H1 ")]
    by_layer = {ly: k for k in areas for ly in k["layers"]}
    assert sorted(by_layer) == sorted(holes_board.ALL)
    assert all(k["pours"] and k["copper"] for k in areas)
    for ly, k in by_layer.items():
        assert 1.6 + least[ly] <= reach(k["polygon"], (106.0, 106.0)) < 1.6 + least[ly] + 0.02, ly


def test_a_slot_is_covered_along_its_whole_length():
    d = design(rules=dict(NO_RULES))
    peg(d)
    pad = d.parts[-1].footprint.pads[0]
    pad.w, pad.h, pad.shape = 1.0, 4.0, "oval"
    pad.drill = 1.0
    d.parts[-1].pcb_rot = 90
    [area, *_] = [k for k in d.pullbacks() if "F.Cu" in k["layers"] and k["name"].startswith("H1 ")]
    xs, ys = zip(*area["polygon"], strict=True)
    assert max(xs) - min(xs) > 4.0 + 2 * 0.2 and 1.0 + 2 * 0.2 < max(ys) - min(ys) < 1.5


def test_a_fab_that_asks_more_than_the_board_s_rule_brings_the_area_for_a_plated_hole_on_no_net():
    """JLCPCB asks 0.3 mm of an inner layer at a plated hole; the board's own rule holds 0.25."""
    d = design(fab="jlcpcb-2layer")
    d.add(
        "J9",
        "Mechanical:MountingHole",
        "peg",
        "MountingHole:MountingHole_3.2mm_M3",
        sch_at=(50.8, 101.6),
        nets={},
        pcb_at=(110.0, 120.0),
    )
    pad = d.parts[-1].footprint.pads[0]
    pad.kind = "thru_hole"
    pad.w = pad.h = 3.2
    held = {ly: k for k in d.pullbacks() for ly in k["layers"]}
    assert sorted(held) == sorted(holes_board.ALL)
    assert reach(held["In1.Cu"]["polygon"], (110.0, 120.0)) >= 1.6 + 0.3
    pad.w = pad.h = 4.2  # its own ring and the clearance round it are past the distance already
    assert d.pullbacks() == []


def test_a_rule_file_of_the_design_s_own_is_not_trusted_to_hold_a_hole():
    """A .kicad_dru rule of 0 lets a fill run to the wall whatever the project's minimum says (M377)."""
    d = design()
    peg(d)
    d.files["t.kicad_dru"] = "(version 1)\n(rule a (constraint hole_clearance (min 0mm)))\n"
    assert {ly for k in d.pullbacks() for ly in k["layers"]} == set(holes_board.ALL)


@needs_kicad
def test_a_pour_whose_rules_are_0_still_stands_off_the_hole_the_slot_and_the_edge(tmp_path):
    d = design(rules=dict(NO_RULES))
    peg(d)
    d.mounting_hole("H2", (134.0, 124.0), **ISOLATED, sch_at=(76.2, 101.6))
    d.cutouts = [(130.0, 111.0, 131.5, 119.0)]
    d.zone("GND", layers=holes_board.ALL, polygon=d.outline_polygon(0.0))
    d.mounting["H1"] = {"fastener": "none", "why": "a peg"}
    d.write(tmp_path)
    assert kicadgen.drc_errors(d.filled) == {}
    found = holes.check(tmp_path / "t.kicad_pcb", tmp_path, None)
    assert found["failures"] == [] and found["not_judged"] == []
    assert {h["ref"] for h in found["holes"]} == {"H1", "H2", "@130.75,115"}
    # The edge of the board: no filled point is nearer than the least any fab publishes.
    root = kicadgen.parse((tmp_path / "t.kicad_pcb").read_text(encoding="utf-8"))
    points = [
        (float(p[1]), float(p[2]))
        for zone in kicadgen.children(root, "zone")
        for fill in kicadgen.children(zone, "filled_polygon")
        for p in kicadgen.children(kicadgen.child(fill, "pts"), "xy")
    ]
    assert points
    assert min(min(x - 100, 140 - x, y - 100, 130 - y) for x, y in points) >= 0.2 - holes.SLACK


# ------------------------------------------------------------------ a mounting hole's room


def test_a_mounting_hole_s_room_can_be_widened_and_never_narrowed():
    d = design()
    d.mounting_hole("H1", (110.0, 120.0), **ISOLATED, sch_at=(50.8, 101.6), room=3.0)
    assert len(d.keepouts) == 1 and set(d.keepouts[0]["layers"]) == set(holes_board.ALL)
    assert reach(d.keepouts[0]["polygon"], (110.0, 120.0)) >= 1.6 + 3.0
    with pytest.raises(ValueError, match=r"mounting_hole H2: room 1 mm is under the 2\.2408 mm .*washer"):
        d.mounting_hole("H2", (130.0, 120.0), **ISOLATED, sch_at=(76.2, 101.6), room=1.0)
    assert "H2" not in d.mounting and [p.ref for p in d.parts if p.ref == "H2"] == []


def test_a_fab_named_after_the_hole_was_placed_is_refused():
    d = design()
    d.mounting_hole("H1", (110.0, 120.0), **ISOLATED, sch_at=(50.8, 101.6))
    assert d.check_mounting() == []
    d.fab = "sierra-circuits-web"
    [line] = d.check_mounting()
    assert line.startswith("H1: its room was worked out before `fab`, `copper_layers` or `rules` was set")
    d.fab, d.copper_layers = "", 6
    assert "In3.Cu" in d.check_mounting()[0]


def test_a_pad_under_the_metal_of_a_mounting_hole_is_named_before_the_board_is_written():
    d = design()
    d.mounting_hole("H1", (110.0, 120.0), **ISOLATED, sch_at=(50.8, 101.6))
    d.mounting_hole("H2", (130.0, 120.0), **{**ISOLATED, "bond": "GND"}, sch_at=(76.2, 101.6))
    said = {"sch_at": (101.6, 101.6), "nets": {"1": "SIG", "2": "GND"}}
    d.add("R1", "Device:R", "1k", R0603, pcb_at=(113.5, 120.0), **said)
    d.add("R2", "Device:R", "1k", R0603, pcb_at=(133.6, 120.0), pcb_rot=180, **said)  # GND towards H2
    lines = [ln for ln in d.check_parts() if "mounting hole" in ln]
    assert lines == [
        "R1 pad 1 (SIG, F.Cu) lies in the room of mounting hole H1, where the DRC gate lets no copper of "
        "another net: move R1 or the hole"
    ]
    d.parts[-1].pcb_rot = 0  # its SIG pad towards the screw
    assert any(
        ln.startswith("R2 pad 1 (SIG, F.Cu) lies in the room of mounting hole H2") for ln in d.check_parts()
    )


def test_the_placer_puts_no_part_under_the_metal_of_a_mounting_hole():
    d = design()
    d.mounting_hole("H1", (110.0, 120.0), **ISOLATED, sch_at=(50.8, 101.6), room=5.0)
    d.mounting_hole("H2", (130.0, 120.0), **{**ISOLATED, "bond": "GND"}, sch_at=(76.2, 101.6), room=5.0)
    for k in range(6):
        d.add(
            f"R{k + 1}",
            "Device:R",
            "1k",
            R0603,
            sch_at=(101.6 + 12.7 * k, 101.6),
            nets={"1": "SIG", "2": "GND"},
        )
    rules = placer.Rules()
    placer.place(d, rules)
    placed = [p for p in d.parts if p.ref.startswith("R")]
    assert all(p.pcb_at for p in placed)
    assert [ln for ln in d.check_parts() if "mounting hole" in ln] == []
    for p in placed:
        x1, y1, x2, y2 = d.courtyard_box(p)
        for hx, hy in ((110.0, 120.0), (130.0, 120.0)):
            near = math.hypot(max(x1 - hx, 0.0, hx - x2), max(y1 - hy, 0.0, hy - y2))
            assert near >= 1.6 + 5.0, p.ref


# ------------------------------------------------------------------ the routers


def test_the_router_is_handed_the_areas_and_the_distances_the_pour_is_held_to():
    d = design(rules=dict(NO_RULES))
    peg(d)
    d.edge_clearance = 0.0
    names = {k["name"] for k in d.pullbacks() if k["copper"]}
    dsn = d.dsn()
    assert names and all(f'(keepout "{n}"' in dsn for n in names)
    board, project = d.router_board()
    assert all(f'(name "{n}")' in board for n in names)
    rules = json.loads(project)["board"]["design_settings"]["rules"]
    assert rules["min_copper_edge_clearance"] == 0.2 and rules["min_hole_clearance"] >= 0.2
    [area] = d.router_keepoffs()
    assert reach(area["polygon"], (106.0, 106.0)) >= 1.6 + 0.25


def test_a_hand_drawn_board_s_mounting_json_reaches_the_router(tmp_path):
    folder = tmp_path / "b"
    shutil.copytree(BOARDS / "pass-holes", folder, ignore=shutil.ignore_patterns("build"))
    d, _ = boardroute.read_board(folder / "holes.kicad_pcb")
    [front] = [k for k in d.keepouts if "F.Cu" in k["layers"]]
    assert reach(front["polygon"], (106.0, 106.0)) >= 1.6 + 2.2408
    assert next(p for p in d.parts if p.ref == "H2").pad_room == pytest.approx(0.6408)
    (folder / "mounting.json").unlink()
    d, _ = boardroute.read_board(folder / "holes.kicad_pcb")
    assert d.keepouts == []


def test_no_tool_and_no_template_places_a_mounting_hole_as_a_plain_part():
    """The blocks and the design `workcenter new` writes: a mounting hole is d.mounting_hole()."""
    for path in [*(ROOT / "tools").glob("blocks*.py"), *(ROOT / "templates").rglob("*.py")]:
        text = path.read_text(encoding="utf-8")
        assert "Mechanical:MountingHole" not in text and "MountingHole:" not in text, path.name
    assert "d.mounting_hole(" in (ROOT / "templates/project/design.py").read_text(encoding="utf-8")
