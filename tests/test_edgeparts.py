"""Copper and parts too near the edge, a V-cut, a tab or a hole (tools/edgeparts.py).

The boards written here are 40 x 30 mm, their corner at (100, 100), and name no fab unless a test says so.
A 0603's Fab body here is 1.6 x 0.8 mm with 0.8 mm pads 1.55 mm apart, so a capacitor at (x, y) that lies
along x reaches x - 0.8 to x + 0.8 and y - 0.4 to y + 0.4. The limits are those of rules/edge-hole-parts.json;
`test_the_limits_are_the_documents_numbers` holds each to the number its document prints.
"""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest
from conftest import engine

ROOT = Path(__file__).resolve().parents[1]
CLI = ROOT / "tools" / "workcenter"
BOARDS = ROOT / "tests" / "boards"
sys.path.insert(0, str(ROOT / "tools"))

import edgeparts  # noqa: E402
import kicadgen  # noqa: E402

# The documents this file cites, by their ids in rules/references/index.json (`workcenter references rules`).
CITES = {
    "jlcpcb-pcb-capabilities": "copper to a routed edge and to a V-cut",
    "oshpark-two-layer": "Board Edge Keepout",
    "mcl-component-edge": "V-Groove Clearances and Breakout Tab Clearances",
    "vishay-49088": "page 2, Design for Reducing Board Flexure",
    "knowles-board-flex": "page 3, Figure 3",
}
needs_kicad = engine(
    pytest.mark.skipif(shutil.which("kicad-cli") is None, reason="kicad-cli is not installed")
)
needs_libs = pytest.mark.skipif(
    not (kicadgen.SYMBOL_DIR / "Device.kicad_sym").is_file(),
    reason="KiCad symbol libraries are not installed",
)

LAYERS = (
    '(layers (0 "F.Cu" signal) (4 "In1.Cu" signal) (6 "In2.Cu" signal) (2 "B.Cu" signal) '
    '(19 "Cmts.User" user "User.Comments") (39 "User.1" user) (25 "Edge.Cuts" user))'
)
OUTLINE = '(gr_rect (start 100 100) (end 140 130) (stroke (width 0.1) (type default)) (layer "Edge.Cuts"))'
VCUT = (
    '(gr_line (start 140 98) (end 140 132) (layer "Cmts.User")) '
    + '(gr_text "V-CUT" (at 143 97) (layer "Cmts.User"))'
)


def chip(ref, x, y, rot=0, lib="Capacitor_SMD:C_0603_1608Metric", value="100n", extra="", side="F"):
    pads = "".join(
        f'(pad "{n}" smd roundrect (at {px} 0 {rot}) (size 0.8 0.95) (layers "{side}.Cu") '
        "(roundrect_rratio 0.25))"
        for n, px in ((1, -0.775), (2, 0.775))
    )
    return (
        f'(footprint "{lib}" (layer "{side}.Cu") (at {x} {y} {rot}) '
        f'(property "Reference" "{ref}" (at 0 0 0)) '
        f'(property "Value" "{value}" (at 0 0 0)) {extra} '
        f'(fp_rect (start -0.8 -0.4) (end 0.8 0.4) (layer "{side}.Fab")) {pads})'
    )


def hole(ref, x, y, d=3.2, lib="MountingHole:MountingHole_3.2mm_M3", plated=False, net="", more=""):
    kind = "thru_hole" if plated else "np_thru_hole"
    size = d + 1 if plated else d
    n = f'(net 1 "{net}")' if net else ""
    return (
        f'(footprint "{lib}" (layer "F.Cu") (at {x} {y}) (property "Reference" "{ref}" (at 0 0 0)) '
        f'(property "Value" "{ref}" (at 0 0 0)) '
        f'(pad "{1 if plated else ""}" {kind} circle (at 0 0) (size {size} {size}) (drill {d}) '
        f'(layers "*.Cu") {n}) {more})'
    )


def bites(x, y0, n=5, d=0.5, pitch=0.8):
    return "".join(hole("", x, y0 + i * pitch, d, "kikit:NPTH") for i in range(n))


def track(x1, y1, x2, y2, w=0.25, layer="F.Cu", net="SIG"):
    return f'(segment (start {x1} {y1}) (end {x2} {y2}) (width {w}) (layer "{layer}") (net "{net}"))'


def pour(pts, layer="In1.Cu", net="GND"):
    xy = " ".join(f"(xy {x} {y})" for x, y in pts)
    return f'(zone (net "{net}") (layer "{layer}") (filled_polygon (layer "{layer}") (pts {xy})))'


def judged(*items, outline=OUTLINE, fab=None, stated=None, folder=None):
    root = kicadgen.parse(f"(kicad_pcb (version 20260206) {LAYERS} {outline} {' '.join(items)})")
    board = edgeparts.read_board(root)
    rows = {"at_edge": {}, "not_a_screw_hole": {}, "soft_termination": {}} | (stated or {})
    if folder:
        board.vcuts += edgeparts.panel_vcuts(folder, board.box)[0]
    return edgeparts.judge(board, edgeparts.Limits(fab), rows)


def rules(found):
    return sorted((f.rule, f.status) for f in found)


def test_the_limits_are_the_documents_numbers():
    asked = {
        "copper-edge": 0.2, "copper-vcut": 0.4, "copper-bite": 3.18, "part-vcut": 1.0,
        "part-bite": 3.18, "ceramic-vcut": 3.18, "ceramic-zone": 5.0, "ceramic-bite": 6.35,
        "ceramic-hole": 5.0,
    }  # fmt: skip
    limits = edgeparts.Limits(None)
    assert {k: limits.get(k).mm for k in limits.data["limits"]} == asked
    assert edgeparts.Limits("oshpark-2layer").get("copper-edge").mm == 0.381
    index = {
        d["id"]: d
        for d in json.loads((ROOT / "rules/references/index.json").read_text(encoding="utf-8"))["documents"]
    }
    for rule in limits.data["limits"].values():
        for row in rule["published"]:
            assert row["document"] in index and f"{row['mm']:g}" in row["says"].replace("5-mm", "5")
    for doc_id, doc in limits.data["documents"].items():
        assert index[doc_id]["url"] == doc["url"]


def test_a_board_with_room_everywhere_has_nothing_to_say():
    assert (
        judged(
            VCUT, bites(100.6, 113), chip("C1", 120, 115, 90), hole("H1", 135, 125), track(108, 101, 128, 101)
        )
        == []
    )


@pytest.mark.parametrize(
    "item",
    [
        track(110, 100.3, 130, 100.3),  # 0.3 - 0.125 = 0.175 mm
        '(via (at 110 100.5) (size 0.7) (drill 0.3) (layers "F.Cu" "B.Cu") (net "SIG"))',  # 0.15 mm
        pour([(100.1, 101), (110, 101), (110, 110), (100.1, 110)]),  # 0.1 mm, on an inner layer
        '(gr_poly (pts (xy 105 129) (xy 110 129) (xy 110 129.9)) (width 0) (fill solid) (layer "B.Cu"))',
        chip("R9", 101.2, 110, lib="mine:odd", value="10k"),  # its pad starts at 100.025
    ],
)
def test_copper_nearer_the_edge_than_the_fab_cuts_fails_on_every_layer(item):
    found = judged(item)
    assert ("copper-edge", "fail") in rules(found)
    line = found[0].line
    assert "at least 0.2 mm is asked" in line and "jlcpcb.com" in line and "Fix:" in line


def test_only_a_plated_half_hole_is_excused_at_the_edge():
    pad = (
        '(footprint "mine:x" (layer "F.Cu") (at 100 110) (property "Reference" "U1" (at 0 0 0)) '
        '(pad "1" {} rect (at 0 0) (size 1 1) {} (layers "F.Cu" "B.Cu") (property pad_prop_castellated)))'
    )
    assert "copper-edge" not in [r for r, _ in rules(judged(pad.format("thru_hole", "(drill 0.6)")))]
    assert "copper-edge" in [r for r, _ in rules(judged(pad.format("smd", "")))]


def test_the_named_fab_gives_the_copper_distance(tmp_path):
    item = track(110, 100.4, 130, 100.4)  # 0.275 mm: JLCPCB takes it, OSH Park asks 0.381 mm
    assert judged(item) == []
    assert rules(judged(item, fab="oshpark-2layer")) == [("copper-edge", "fail")]
    own = tmp_path / "mine.kicad_dru"
    own.write_text('(version 1)\n(rule "x" (constraint edge_clearance (min 0.5mm)))\n', encoding="utf-8")
    assert "at least 0.5 mm is asked" in judged(item, fab=str(own))[0].line


def test_copper_at_a_cutout_is_the_hole_checks_and_a_round_board_has_an_edge():
    """A window inside the outline reaches no side of the board: copper at its wall is 1 fault, and
    tools/holes.py names it (`hole cutout`, tests/test_holes.py, fail-holes-slot). A slot drawn of 4 lines
    is a cutout as a circle is. The outline keeps its line beside either."""
    window = '(gr_circle (center 120 115) (end 126 115) (layer "Edge.Cuts"))'
    assert judged(window, track(114.0, 105, 114.0, 125, 0.2)) == []
    side = '(gr_line (start {} {}) (end {} {}) (layer "Edge.Cuts"))'
    corners = [(118, 110), (122, 110), (122, 120), (118, 120)]
    slot = " ".join(side.format(*a, *b) for a, b in zip(corners, corners[1:] + corners[:1], strict=True))
    assert judged(slot, track(117.9, 105, 117.9, 125, 0.2)) == []
    assert rules(judged(slot, track(100.1, 105, 100.1, 125, 0.2))) == [("copper-edge", "fail")]
    round_board = '(gr_circle (center 120 115) (end 140 115) (layer "Edge.Cuts"))'
    assert judged(track(110, 115, 130, 115), chip("C1", 120, 118), outline=round_board) == []
    assert rules(judged(track(130, 115, 139.9, 115), outline=round_board)) == [("copper-edge", "fail")]


def test_copper_at_an_unplated_hole_is_the_hole_checks_and_has_no_line_here():
    """A plane over a hole with no plating is 1 fault, and tools/holes.py names it on its layer
    (tests/test_holes.py, fail-holes-plane). This check has no second line for it."""
    plane = pour([(105, 105), (135, 105), (135, 125), (105, 125)])
    assert judged(plane, hole("H1", 120, 115)) == []
    assert "copper-hole" not in edgeparts.Limits(None).data["limits"]


def test_copper_and_parts_at_a_v_cut():
    assert rules(judged(VCUT, track(139.5, 105, 139.5, 120))) == [("copper-vcut", "fail")]  # 0.375 mm
    assert rules(judged(VCUT, chip("R1", 138.3, 110, lib="Resistor_SMD:R_0603", value="10k"))) == [
        ("part-vcut", "fail")
    ]
    assert judged(VCUT, chip("R1", 138.0, 110, lib="Resistor_SMD:R_0603", value="10k")) == []  # 1.2 mm


def test_a_ceramic_capacitor_at_a_v_cut_by_distance_and_direction():
    assert rules(judged(VCUT, chip("C1", 137, 110))) == [("ceramic-vcut", "fail")]  # 2.2 mm
    along = judged(VCUT, chip("C1", 136, 110, 90))  # 3.6 mm, along the line
    across = judged(VCUT, chip("C1", 135.6, 110))  # 3.6 mm, across it
    assert along == [] and rules(across) == [("ceramic-zone", "fail")]
    assert "stands across" in across[0].line and "vishay.com" in across[0].line
    assert judged(VCUT, chip("C1", 134, 110)) == []  # 5.2 mm


@pytest.mark.parametrize("name", ["V-CUT", "v score", "VCUT", "V-Groove", "User_V-Cut"])
def test_a_v_cut_is_read_from_any_layer_that_says_so(name):
    text = '(gr_line (start 100 110) (end 140 110) (layer "User.1")) '
    text += f'(gr_text "{name}" (at 90 90) (layer "User.1"))'
    assert ("ceramic-vcut", "fail") in rules(judged(text, chip("C1", 120, 112)))


def test_a_v_cut_named_by_its_layer_alone():
    root = kicadgen.parse(
        f'(kicad_pcb (layers (0 "F.Cu" signal) (2 "B.Cu" signal) (39 "User.1" user "V-Cuts") '
        f'(25 "Edge.Cuts" user)) {OUTLINE} '
        f'(gr_line (start 100 110) (end 140 110) (layer "User.1")) {chip("C1", 120, 112)})'
    )
    found = edgeparts.judge(edgeparts.read_board(root), edgeparts.Limits(None))
    assert ("ceramic-vcut", "fail") in rules(found)


def test_a_v_cut_that_stops_short_or_is_not_drawn_fails():
    note = '(gr_text "V-CUT HERE" (at 143 97) (layer "Cmts.User"))'
    assert rules(judged(note)) == [("vcut-line", "fail")]
    assert judged('(gr_text "NO V-CUT, ROUTE ONLY" (at 143 97) (layer "Cmts.User"))') == []
    short = '(gr_line (start 140 105) (end 140 120) (layer "Cmts.User"))'
    found = judged(note, short)
    assert rules(found) == [("vcut-line", "fail")] and "must cross the whole panel" in found[0].line


def test_parts_and_tracks_at_a_break_off_tab():
    tab = bites(100.6, 113)
    assert rules(judged(tab, chip("R1", 104.7, 114.6, lib="Resistor_SMD:R_0603", value="1k"))) == [
        ("part-bite", "fail")
    ]
    assert rules(judged(tab, chip("C1", 106.0, 114.6))) == [("ceramic-bite", "fail")]  # 4.35 mm
    assert judged(tab, chip("C1", 109.0, 114.6)) == []
    assert rules(judged(tab, track(103, 105, 103, 125))) == [("copper-bite", "fail")]
    # A pour by the tab is held to the edge and the hole, not to the assembler's distance for traces.
    assert judged(tab, pour([(102, 105), (110, 105), (110, 125), (102, 125)])) == []


def test_mouse_bites_drawn_as_circles_on_the_edge_layer():
    drawn = "".join(
        f'(gr_circle (center 100.6 {113 + 0.8 * i}) (end 100.85 {113 + 0.8 * i}) (layer "Edge.Cuts"))'
        for i in range(5)
    )
    assert rules(judged(drawn, chip("C1", 106.0, 114.6))) == [("ceramic-bite", "fail")]


def test_2_pegs_and_a_row_far_from_the_edge_are_no_mouse_bite():
    assert judged(bites(100.6, 113, n=2), bites(120, 113), chip("C1", 104, 114, 90)) == []


@pytest.mark.parametrize(
    "ref, lib, value",
    [
        ("C1", "Capacitor_SMD:C_0603_1608Metric", "100n"),
        ("C1", "mine:0603", "whatever"),  # another library
        ("X7", "mine:0603", "4.7uF/16V"),  # another designator too
        ("X7", "Capacitor_SMD:C_0603_1608Metric", "see BOM"),
    ],
)
def test_a_ceramic_capacitor_by_a_screw_is_found_under_any_name(ref, lib, value):
    found = judged(hole("H1", 120, 115), chip(ref, 124, 115, lib=lib, value=value))  # 4 - 0.8 - 1.6 = 1.6 mm
    assert rules(found) == [("ceramic-hole", "fail")]
    assert "1.600 mm from the 3.2 mm hole of H1" in found[0].line and "knowlescapacitors.com" in found[0].line


def test_what_is_no_ceramic_capacitor():
    for lib, value in (
        ("Capacitor_Tantalum_SMD:CP_EIA-3216", "10u"),
        ("Resistor_SMD:R_0603", "10k"),
        ("Inductor_SMD:L_0603", "10uH"),
        ("Inductor_SMD:L_X", "220n"),
    ):
        ref = "C1" if "Tantalum" in lib else "X1"
        assert judged(hole("H1", 120, 115), chip(ref, 124, 115, lib=lib, value=value)) == [], lib


def test_a_part_marked_dnp_or_out_of_the_bom_and_a_part_on_the_back_are_held():
    for extra, side in (
        ("(attr smd dnp)", "F"),
        ("(attr smd exclude_from_bom exclude_from_pos_files)", "F"),
        ("", "B"),
    ):
        found = judged(hole("H1", 120, 115), chip("C1", 124, 115, extra=extra, side=side))
        assert rules(found) == [("ceramic-hole", "fail")]


def test_a_screw_hole_is_known_by_its_shape():
    near = chip("C1", 124, 115)
    circle = '(gr_circle (center 120 115) (end 121.6 115) (layer "Edge.Cuts"))'
    assert rules(judged(circle, near)) == [("ceramic-hole", "fail")]
    assert rules(judged(hole("Z9", 120, 115, lib="mine:thing"), near)) == [("ceramic-hole", "fail")]
    vias = "".join(
        f'(pad "1" thru_hole circle (at {dx} 0) (size 0.6 0.6) (drill 0.3) (layers "*.Cu"))' for dx in (-2, 2)
    )
    ring = hole("H1", 120, 115, lib="MountingHole:MountingHole_3.2mm_M3_Pad_Via", plated=True, more=vias)
    assert rules(judged(ring, near)) == [("ceramic-hole", "fail")]
    # A connector's peg is no screw's: its footprint has contacts of its own.
    pins = "".join(f'(pad "{n}" smd rect (at {n + 2} -4) (size 0.5 1) (layers "F.Cu"))' for n in (1, 2))
    assert judged(hole("J1", 120, 115, lib="Connector_X:Y", more=pins), near) == []


def test_a_plated_hole_with_no_name_is_stated_once():
    pad, near = hole("TP4", 120, 115, 2.2, "mine:pad", plated=True, net="VIN"), chip("C1", 124, 115)
    assert rules(judged(pad, near)) == [("ceramic-hole", "not judged")]
    small = hole("Z1", 120, 115, 1.7, "mine:MountingHole_1.7mm", plated=True)
    assert rules(judged(small, near)) == [("ceramic-hole", "fail")]  # a small hole that says what it is
    assert judged(pad, near, stated={"not_a_screw_hole": {"TP4": "a wire is soldered in it"}}) == []


def test_a_statement_that_lies_fails():
    near = chip("C1", 124, 115, extra='(property "MPN" "CL10B104KB8NNNC" (at 0 0 0))')
    said = {"not_a_screw_hole": {"H1": "a wire is soldered in it"}}
    assert rules(judged(hole("H1", 120, 115), near, stated=said)) == [
        ("ceramic-hole", "fail"),
        ("statement", "fail"),
    ]
    soft = {"soft_termination": {"C1": {"mpn": "GRJ188R71H104KE11", "document": "https://example.com/x.pdf"}}}
    found = judged(hole("H1", 120, 115), near, stated=soft)
    assert rules(found) == [("ceramic-hole", "fail"), ("statement", "fail")]
    soft["soft_termination"]["C1"]["mpn"] = "CL10B104KB8NNNC"
    assert judged(hole("H1", 120, 115), near, stated=soft) == []


def test_a_body_over_the_edge_is_part_clearances_and_its_copper_is_held_here():
    """A part's body over the board's edge is 1 fault with 1 owner: part-clearance's `overhang` and
    `off-board`. This check holds the copper: R1's pad 1 lies on the edge. A part part-clearance has stated
    as hanging over the edge (`at_edge` here) has its lands where its maker put them."""
    r = "Resistor_SMD:R_0603"
    r1 = chip("R1", 100.5, 110, lib=r, value="1k")
    assert rules(judged(r1)) == [("copper-edge", "fail")]
    assert judged(r1, stated={"at_edge": {"R1": {"mm": 0.3, "source": "the maker's drawing"}}}) == []
    assert judged(chip("R1", 90, 110, lib=r, value="1k")) == []  # off the board: part-clearance's

    def big(lib):
        pads = "".join(f'(pad "{n}" smd rect (at 2 {n}) (size 0.3 0.3) (layers "F.Cu"))' for n in (1, 2, 3))
        return (
            f'(footprint "{lib}" (layer "F.Cu") (at 101 110) (property "Reference" "J1" (at 0 0 0)) '
            f'(fp_rect (start -2 -4) (end 4 4) (layer "F.Fab")) {pads})'
        )

    slot = '(gr_rect (start 118 112) (end 122 118) (layer "Edge.Cuts"))'
    around = "".join(
        f'(pad "{n}" smd rect (at {x} 0) (size 1 1) (layers "F.Cu"))' for n, x in ((1, -4), (2, 4), (3, 6))
    )
    seat = (
        f'(footprint "mine:seat" (layer "F.Cu") (at 120 115) (property "Reference" "J5" (at 0 0 0)) {around})'
    )
    assert judged(slot, seat) == []  # its lands stand round a slot: its middle is off the board, it is not
    assert judged(big("Connector_USB:USB_C_Receptacle_X")) == []  # a receptacle's mouth passes the edge
    assert judged(big("Button_Switch_SMD:SW_X")) == []  # and a switch's lever: part-clearance asks why


def test_a_pour_that_is_not_filled_and_a_board_with_no_outline_are_not_judged():
    assert rules(judged('(zone (net "GND") (layer "F.Cu"))')) == [("copper-edge", "not judged")]
    assert rules(judged(outline="")) == [("copper-edge", "not judged")]


def test_a_kikit_preset_with_v_cuts_makes_the_sides_break_lines(tmp_path):
    preset = {"layout": {"rows": 1, "cols": 2}, "cuts": {"type": "vcuts"}, "framing": {"type": "none"}}
    (tmp_path / "panel.json").write_text(json.dumps(preset), encoding="utf-8")
    side, top = chip("C1", 102, 115), chip("C1", 120, 102, 90)
    assert rules(judged(side, folder=tmp_path)) == [("ceramic-vcut", "fail")]
    assert judged(top, folder=tmp_path) == []
    preset["framing"]["type"] = "railstb"
    (tmp_path / "panel.json").write_text(json.dumps(preset), encoding="utf-8")
    assert rules(judged(top, folder=tmp_path)) == [("ceramic-vcut", "fail")]


def test_the_panel_kikit_made_is_held_too(tmp_path):
    """2 boards with the same designators in 1 panel, a V-cut between them: C1 of each is held."""
    pcb = tmp_path / "x-panel.kicad_pcb"
    items = chip("C1", 118, 115) + chip("C1", 138, 115) + hole("H1", 105, 125) + hole("H1", 125, 125)
    cut = VCUT.replace("140 98", "120 98").replace("140 132", "120 132")
    pcb.write_text(f"(kicad_pcb (version 20260206) {LAYERS} {OUTLINE} {cut} {items})", encoding="utf-8")
    lines = edgeparts.panel_lines(pcb, tmp_path, "x")
    assert (
        len(lines) == 1
        and "panel x-panel.kicad_pcb: ceramic capacitor C1" in lines[0]
        and "(118, 115)" in lines[0]
    )


def test_the_gate_counts_strict_and_reads_the_statement(tmp_path):
    pcb = tmp_path / "x.kicad_pcb"
    pad = hole("TP4", 120, 115, 2.2, "mine:pad", plated=True, net="VIN")
    pcb.write_text(
        f"(kicad_pcb {LAYERS} {OUTLINE} {pad} {chip('C1', 124, 115)} {chip('C2', 102, 110)})",
        encoding="utf-8",
    )
    project = SimpleNamespace(dir=tmp_path, name="x", pcb=pcb)
    loose, strict = edgeparts.gate(project, None, False), edgeparts.gate(project, None, True)
    assert (loose["red"], strict["red"]) == (False, True)
    assert loose["summary"] == "edge-hole: 0 fail, 1 not judged" and len(loose["warnings"]) == 1
    assert "1 ceramic capacitors stand within 5 mm of the edge (C2)" in loose["note"]

    def state(part: dict) -> None:
        text = json.dumps({"edge-hole-parts": part})
        (tmp_path / "mechanical.json").write_text(text, encoding="utf-8")

    state({"not_a_screw_hole": {"TP4": "wire"}})
    assert "needs a reason in words" in edgeparts.gate(project, None, False)["failures"][0]
    state({"at_edge": {"C2": "it is fine there"}})
    assert "'at_edge' is not one of" in edgeparts.gate(project, None, False)["failures"][0]
    state({"not_a_screw_hole": {"TP4": "a wire is soldered in it"}})
    held = edgeparts.gate(project, None, True)
    assert not held["red"] and held["summary"] == ""
    # The MPN of a statement is held to parts.csv where the board carries none.
    (tmp_path / "parts.csv").write_text(
        "Value,Footprint,MPN\n100n,Capacitor_SMD:C_0603_1608Metric,CL10B104KB8NNNC\n", encoding="utf-8"
    )
    said = {"C1": {"mpn": "GRJ188R71H104KE11", "document": "its datasheet"}}
    state({"soft_termination": said})
    assert "the board's C1 is CL10B104KB8NNNC" in edgeparts.gate(project, None, False)["failures"][0]
    pcb.write_text("(nonsense)", encoding="utf-8")
    assert "not run" in edgeparts.gate(project, None, False)["failures"][0]


FIXTURES = {
    "pass-edge-hole": [],
    "fail-edge-hole-vcut": ["edge-hole ceramic-vcut: ceramic capacitor C1"],
    "fail-edge-hole-tab": ["edge-hole ceramic-bite: ceramic capacitor C1"],
    "fail-edge-hole-screw": ["edge-hole ceramic-hole: ceramic capacitor C1"],
    "fail-edge-hole-copper": ["edge-hole copper-edge: track of net /SIG"],
}


@needs_kicad
@pytest.mark.parametrize("name", FIXTURES)
def test_the_drc_gate_on_the_fixtures(name, tmp_path):
    proc = subprocess.run(
        [sys.executable, str(CLI), "--json", "drc", str(BOARDS / name), "--out", str(tmp_path)],
        capture_output=True, text=True, check=False, env=os.environ,
    )  # fmt: skip
    record = json.loads(proc.stdout)
    record = record[0] if isinstance(record, list) else record
    lines = record["details"]["failures"]
    wanted = FIXTURES[name]
    assert len(lines) == len(wanted) and all(a.startswith(b) for a, b in zip(lines, wanted, strict=True)), (
        lines
    )
    assert proc.returncode == (1 if wanted else 0), proc.stdout
    # Nothing is left unsaid: this check's own part of --strict holds too.
    assert record["details"]["edge_hole"]["warnings"] == []
    assert record["details"]["edge_hole"]["read"] == {"vcuts": 1, "mouse_bites": 1, "ceramics": 1}
    # KiCad's own DRC passes each but the resistor whose pads hang over the edge.
    errors = sum(c["error"] for c in record["details"]["counts"].values())
    assert (errors > 0) == (name == "fail-edge-hole-over")


@needs_libs
@pytest.mark.parametrize("name", FIXTURES)
def test_the_fixture_is_what_its_design_writes(name, monkeypatch):
    monkeypatch.setattr(sys, "dont_write_bytecode", True)  # a test lists the folders beside edge_hole.py
    monkeypatch.syspath_prepend(str(BOARDS))
    import edge_hole

    variant = name.removeprefix("fail-edge-hole-") if name.startswith("fail") else "pass"
    # `design` fills and stamps nothing here: no pour, so the board file is the design's text.
    built = kicadgen.parse(edge_hole.build(variant).board())
    kept = kicadgen.parse((BOARDS / name / "edge_hole.kicad_pcb").read_text(encoding="utf-8"))
    assert {n[0] for n in built[1:] if isinstance(n, list)} <= {n[0] for n in kept[1:] if isinstance(n, list)}
    a, b = (edgeparts.read_board(r) for r in (built, kept))
    assert [(p.ref, p.body) for p in a.parts] == [(p.ref, p.body) for p in b.parts]
    assert [c.shape for c in a.copper] == [c.shape for c in b.copper] and a.vcuts == b.vcuts
