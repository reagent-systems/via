"""tools/solderability.py: whether each pad of a board can be soldered.

6 fixtures of tests/boards/solder_board.py are 1 board, right in `pass-solder` and wrong in 1 way in each
other; the 7th, `pass-solder-split`, is a board of its own. Each test that changes a board changes 1 thing in
the text of a fixture's file, and none starts an engine but the last 3."""

from __future__ import annotations

import importlib.util
import json
import os
import re
import shutil
import subprocess
import sys
import types
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
BOARDS = ROOT / "tests" / "boards"
# The documents this file cites, by their ids in rules/references/index.json (`workcenter references rules`).
CITES = {
    "ecss-q-st-70-12c-rev1": "requirement ECSS-Q-ST-70-12_1200331, page 148",
    "ti-slua271c": "3.4.1, page 7; 4.4, page 11",
}
sys.path.insert(0, str(ROOT / "tools"))
import kicadgen  # noqa: E402
import legend  # noqa: E402
import quickloop  # noqa: E402
import solderability as sold  # noqa: E402

WAYS = ("relief", "tombstone", "paste", "via")
# The board whose solder mask web is too narrow. That fault is the check copper-defects' (`copper mask`).
WEB = "fail-solder-web"
# Another board: a module whose exposed pad is 9 squares with its thermal vias between them.
SPLIT = "pass-solder-split"


def text_of(name: str) -> str:
    return (BOARDS / name / "solder.kicad_pcb").read_text(encoding="utf-8")


def judged(text: str, tmp_path: Path, fab: str | None = None) -> list[sold.Finding]:
    return sold.judge(kicadgen.parse(text), tmp_path, fab)[0]


def heads(found) -> list[tuple[str, str]]:
    """(rule, where) of each failure."""
    return [(f.rule, re.match(r"solderability \w+: (\S+ pad \S+|\S+:)", f.line).group(1)) for f in found]


def footprint(text: str, ref: str) -> tuple[int, int]:
    """Where a part's text starts and ends in the file KiCad wrote: 1 footprint, closed by a tab and `)`."""
    at = text.index(f'(property "Reference" "{ref}"')
    start = text.rindex("\n\t(footprint ", 0, at) + 1
    return start, text.index("\n\t)", at) + 3


def edit(text: str, ref: str, old: str, new: str) -> str:
    a, b = footprint(text, ref)
    assert old in text[a:b], (ref, old)
    return text[:a] + text[a:b].replace(old, new) + text[b:]


# ---------------------------------------------------------------- the fixtures


def test_the_right_board_holds(tmp_path):
    assert judged(text_of("pass-solder"), tmp_path) == []


@pytest.mark.parametrize(
    ("way", "want"),
    [
        ("relief", {("relief", "J1 pad 2"), ("relief", "J2 pad 2")}),
        ("tombstone", {("tombstone", "C1 pad 2")}),
        ("paste", {("paste", "U1 pad 7"), ("paste", "R1 pad 2")}),
        ("via", {("via", "C2 pad 1")}),
    ],
)
def test_each_wrong_board_fails_on_its_own_way_alone(way, want, tmp_path):
    assert set(heads(judged(text_of(f"fail-solder-{way}"), tmp_path))) == want


def test_a_narrow_mask_web_has_no_line_of_this_check(tmp_path):
    """The pins are 0.4 mm wide 0.65 mm apart: 0.25 mm between them, less 2 margins of 0.09 mm. The web of
    0.07 mm is 1 fault, and copper-defects names it (`copper mask`, tools/copperdefects.py): the DRC gate
    prints it 1 time (test_the_mask_web_is_copper_defects_line_in_the_gate)."""
    assert judged(text_of(WEB), tmp_path) == []


def test_a_line_names_the_place_the_limit_its_document_and_the_fix(tmp_path):
    line = judged(text_of("fail-solder-relief"), tmp_path)[0].line
    for part in (
        "J2 pad 2 (GND) at (103.00, 108.54) mm",
        "GND zone on B.Cu",
        "a relief's spoke here is 0.4 mm",
        'Fix: give the zone thermal relief: d.zone(..., connect="thermal")',
        "ECSS-Q-ST-70-12C Rev.1: requirement ECSS-Q-ST-70-12_1200331, page 148",
        "read 2026-12-24",
    ):
        assert part in line


# ---------------------------------------------------------------- what a board could say to get past


def test_a_name_or_a_library_does_not_hide_a_solid_pin(tmp_path):
    """A 2-pin header called a mounting hole, out of the parts list and the placement file, has 2 pins."""
    text = text_of("fail-solder-relief")
    text = edit(
        text, "J2", "Connector_PinHeader_2.54mm:PinHeader_1x02_P2.54mm_Vertical", "My:MountingHole_3mm"
    )
    text = edit(text, "J2", "(attr through_hole)", "(attr exclude_from_pos_files exclude_from_bom)")
    text = edit(text, "J2", '"Reference" "J2"', '"Reference" "H2"')
    assert ("relief", "H2 pad 2") in heads(judged(text, tmp_path))


def test_a_mounting_hole_takes_a_screw(tmp_path):
    text = edit(text_of("fail-solder-relief"), "J2", '(pad "1"', '(pad "2"')
    text = edit(
        text,
        "J2",
        "Connector_PinHeader_2.54mm:PinHeader_1x02_P2.54mm_Vertical",
        "MountingHole:MountingHole_3mm_Pad",
    )
    assert ("relief", "J2 pad 2") in heads(judged(text, tmp_path))  # in the parts list: soldered
    text = edit(text, "J2", "(attr through_hole)", "(attr exclude_from_pos_files exclude_from_bom)")
    assert heads(judged(text, tmp_path)) == [("relief", "J1 pad 2")]


@pytest.mark.parametrize(
    "attr", ["smd dnp", "smd exclude_from_bom", "smd exclude_from_pos_files exclude_from_bom dnp"]
)
def test_a_part_left_out_of_the_parts_list_is_judged(attr, tmp_path):
    text = edit(text_of("fail-solder-tombstone"), "C1", "(attr smd)", f"(attr {attr})")
    assert heads(judged(text, tmp_path)) == [("tombstone", "C1 pad 2")]


def test_a_chip_is_told_by_its_drawing_not_its_library(tmp_path):
    text = edit(text_of("fail-solder-tombstone"), "C1", "Capacitor_SMD:C_0603_1608Metric", "Mine:Coil")
    text = edit(text, "C1", '"Reference" "C1"', '"Reference" "X9"')
    assert heads(judged(text, tmp_path)) == [("tombstone", "X9 pad 2")]


def test_a_solder_jumper_has_no_part_to_stand_up(tmp_path):
    """KiCad's own SolderJumper: 2 pads of bare copper, no paste, nothing placed on them."""
    text = edit(text_of("fail-solder-tombstone"), "C1", ' "F.Paste"', "")
    text = edit(text, "C1", "(attr smd)", "(attr exclude_from_pos_files exclude_from_bom)")
    assert judged(text, tmp_path) == []


@pytest.mark.parametrize("way", ["tombstone", "via"])
def test_a_pad_called_an_edge_contact_is_judged_by_its_paste(way, tmp_path):
    """KiCad's `connect` pad is an edge finger, which gets no paste: with paste, or as 1 of the 2 pads of a
    placed part, it is a surface-mount pad under another name."""
    ref = {"tombstone": "C1", "via": "C2"}[way]
    text = re.sub(r'(\(pad "\d") smd ', r"\1 connect ", text_of(f"fail-solder-{way}"))
    assert [h for h in heads(judged(text, tmp_path)) if h[1].startswith(ref)]
    bare = edit(text_of("pass-solder"), ref, ' "F.Paste"', "")
    a, b = footprint(bare, ref)
    bare = bare[:a] + re.sub(r'(\(pad "\d") smd ', r"\1 connect ", bare[a:b]) + bare[b:]
    assert set(heads(judged(bare, tmp_path))) == {("paste", f"{ref} pad 1"), ("paste", f"{ref} pad 2")}


def test_the_fill_is_read_and_not_the_setting(tmp_path):
    """A pad that says `zone_connect 1` over a fill that runs along its whole edge is solid."""
    text = text_of("fail-solder-tombstone")
    assert "(zone_connect 2)" in text
    assert heads(judged(text.replace("(zone_connect 2)", "(zone_connect 1)"), tmp_path)) == [
        ("tombstone", "C1 pad 2")
    ]


def test_copper_drawn_as_a_shape_sinks_heat_as_a_zone_does(tmp_path):
    corners = "(xy 118 105) (xy 120 105) (xy 120 107) (xy 118 107)"
    shape = f'\t(gr_poly (pts {corners}) (fill yes) (layer "F.Cu") (net "GND"))\n'
    text = text_of("pass-solder").replace("\t(zone\n", shape + "\t(zone\n", 1)
    assert heads(judged(text, tmp_path)) == [("tombstone", "C1 pad 2")]


@pytest.mark.parametrize("way", ["relief", "tombstone", "via"])
def test_the_back_of_the_board_is_judged_as_the_front_is(way, tmp_path):
    """Every F. layer called B. and every B. layer F.: the same board, turned over."""
    text = text_of(f"fail-solder-{way}")
    turned = re.sub(r'"([FB])\.', lambda m: '"' + "BF"["FB".index(m[1])] + ".", text)
    assert heads(judged(turned, tmp_path)) == heads(judged(text, tmp_path))


def test_a_zone_with_no_fill_is_judged_by_what_kicad_would_fill(tmp_path):
    empty = re.compile(r"\n\t\t\(filled_polygon.*?\n\t\t\)", re.DOTALL)
    assert judged(empty.sub("", text_of("pass-solder")), tmp_path) == []
    found = judged(empty.sub("", text_of("fail-solder-relief")), tmp_path)
    assert set(heads(found)) == {("relief", "J1 pad 2"), ("relief", "J2 pad 2")}
    assert "the zone is not filled, and KiCad fills it solid to this pad" in found[0].line


def test_a_part_whose_body_is_not_drawn_is_told_by_its_pads(tmp_path):
    text = text_of("fail-solder-tombstone")
    a, b = footprint(text, "C1")
    bare = text[:a] + text[a:b].replace('"F.Fab"', '"User.9"') + text[b:]
    assert heads(judged(bare, tmp_path)) == [("tombstone", "C1 pad 2")]


def test_a_thermal_via_drawn_as_a_pad_is_no_pin(tmp_path):
    """KiCad's `..._ThermalVias` footprints draw the vias as plated pads of the exposed pad's number. A hole
    of the same drawing under a small pad takes a lead."""
    text = text_of("fail-solder-relief")
    start, end = footprint(text, "U1")
    hole = '\t\t(pad "{}" thru_hole circle (at {} 0) (size 0.5 0.5) (drill 0.2) (layers "*.Cu") (net "{}"))\n'
    both = {("relief", "J1 pad 2"), ("relief", "J2 pad 2")}
    via = text[: end - 3] + "\n" + hole.format("7", "0.05", "GND") + text[end - 2 :]
    assert set(heads(judged(via, tmp_path))) == both
    lead = text[: end - 3] + "\n" + hole.format("9", "0.05", "GND") + text[end - 2 :]
    assert ("relief", "U1 pad 9") in heads(judged(lead, tmp_path))


def test_the_vias_between_the_squares_of_a_split_exposed_pad_are_no_pins(tmp_path):
    """KiCad's ESP32-WROOM-32E draws the module's ground pad as 9 squares, and its 12 thermal vias in the gaps
    between them. The footprint joins each solid to the zone, as a thermal via is joined."""
    text = text_of(SPLIT)
    pads = [p for p in sold.read_board(kicadgen.parse(text)).parts if p.ref == "U1"][0].numbered["39"]
    assert sorted((p.kind, len(p.drill)) for p in pads) == [("smd", 0)] * 9 + [("thru_hole", 1)] * 12
    assert judged(text, tmp_path) == []


@pytest.mark.parametrize(
    ("change", "old", "new"),
    [
        ("a hole a lead fits, between the squares", "(drill 0.2)", "(drill 0.9)"),
        ("a pin of another number, between the squares", '(pad "39"', '(pad "40"'),
        ("a pin of that number, beside the squares", "(at -2.9 1.76)", "(at 4.5 1.76)"),
        ("a pin of that number, past the corner of the squares", "(at -2.9 1.76)", "(at 1.2 5.2)"),
    ],
)
def test_a_real_pin_solid_on_the_plane_fails_beside_a_split_exposed_pad(change, old, new, tmp_path):
    text = text_of(SPLIT)
    start = text.index('(pad "39" thru_hole circle\n\t\t\t(at -2.9 1.76)')
    end = text.index("\n\t\t)", start)
    assert old in text[start:end] and "(zone_connect 2)" in text[start:end]
    # No fill: the board is judged by what KiCad would fill, and the pad's own word is solid.
    bare = re.sub(
        r"\n\t\t\(filled_polygon.*?\n\t\t\)",
        "",
        text[:start] + text[start:end].replace(old, new) + text[end:],
        flags=re.DOTALL,
    )
    want = "U1 pad 40" if '"40"' in new else "U1 pad 39"
    assert heads(judged(bare, tmp_path)) == [("relief", want)], change


# ---------------------------------------------------------------- the currents and the statement


def ratings(tmp_path: Path, amps: float) -> Path:
    (tmp_path / "ratings.json").write_text(
        json.dumps({"parts": {"J2.2": {"amps": amps, "source": "a test"}}})
    )
    return tmp_path


def test_a_current_4_spokes_do_not_carry_excuses_a_solid_pin(tmp_path):
    text = text_of("fail-solder-relief")
    assert heads(judged(text, ratings(tmp_path, 12))) == [("relief", "J1 pad 2")]
    found = judged(text, ratings(tmp_path, 0.5))
    line = next(f.line for f in found if "J2 pad 2" in f.line)
    assert re.search(
        r"its 0\.5 A in ratings\.json needs 0\.\d+ mm of copper on B\.Cu, and 4 spokes of 0\.4 mm are 1",
        line,
    )


def statement(tmp_path: Path, data: object) -> Path:
    (tmp_path / "mechanical.json").write_text(json.dumps({"solderability": data}), encoding="utf-8")
    return tmp_path


FILLED = {"filled_vias": {"source": "the order: epoxy filled and capped"}}


def test_a_stated_filled_via_holds_where_the_fab_makes_it(tmp_path):
    text = text_of("fail-solder-via")
    root = kicadgen.parse(text)
    project = statement(tmp_path, FILLED)
    found, order = sold.judge(root, project, None)
    assert (found, order) == ([], 3)  # C2's via, and the 2 in U1's exposed pad: the order names them all
    assert sold.judge(root, project, "jlcpcb-2layer")[0] == []
    lie = sold.judge(root, project, "oshpark-2layer")[0]
    assert heads(lie) == [("via", "C2 pad 1")]
    assert "says it is filled, and oshpark-2layer fills no via" in lie[0].line


def test_a_fab_fills_no_hole_out_of_its_range(tmp_path):
    root = kicadgen.parse(text_of("fail-solder-via").replace("(drill 0.3)", "(drill 0.6)"))
    found = sold.judge(root, statement(tmp_path, FILLED), "jlcpcb-2layer")[0]
    assert ("via", "C2 pad 1") in heads(found) and "jlcpcb-2layer fills no hole of 0.6 mm" in found[0].line


def test_the_board_files_own_word_for_a_filled_via(tmp_path):
    """KiCad 10 writes `(filling yes)` and `(capping yes)` on a via: both, or the solder still drains."""
    text = text_of("fail-solder-via")
    assert "(filling no)" in text and "(capping no)" in text
    half = text.replace("(filling no)", "(filling yes)")
    assert heads(judged(half, tmp_path)) == [("via", "C2 pad 1")]
    assert judged(half.replace("(capping no)", "(capping yes)"), tmp_path) == []


@pytest.mark.parametrize("data", [{"filled_vias": True}, {"filled_vias": {"source": " "}}, {"via": 1}, []])
def test_a_statement_with_no_source_is_refused(data, tmp_path):
    with pytest.raises(ValueError, match=r'^mechanical\.json under "solderability": '):
        judged(text_of("pass-solder"), statement(tmp_path, data))


def test_check_runs_drc_again_when_the_statement_changes(tmp_path):
    """`workcenter check` skips a judgment whose files are the ones its last pass read."""
    cli = types.SimpleNamespace(
        find_sources=lambda folder: None,
        # DRC's judgment also reads the facts that name a metal shell (tools/isolation.py): none here
        ratings=lambda: types.SimpleNamespace(find_facts=lambda folder: None, shell_facts=lambda facts: []),
        simreuse=lambda: None,
        # ERC's judgment also reads the logic levels' files (tools/logiclevels.py): none in this folder
        logiclevels=lambda: types.SimpleNamespace(files=lambda folder: []),
    )
    keys = [quickloop.judgment_keys(cli, tmp_path, "via")]
    for source in ("the order", "line 2 of the order"):
        statement(tmp_path, {"filled_vias": {"source": source}})
        keys.append(quickloop.judgment_keys(cli, tmp_path, "via"))
    assert len({k["drc"] for k in keys}) == 3
    assert len({k["erc"] for k in keys}) == 1


def test_a_thermal_pads_open_via_is_held_to_the_makers_drill(tmp_path):
    text = text_of("pass-solder").replace("(drill 0.3)", "(drill 0.35)")
    found = judged(text, tmp_path)
    assert heads(found) == [("via", "U1 pad 7")] * 2
    assert "a thermal pad's open via is no more than 0.3 mm" in found[0].line and "SLUA271C" in found[0].line


# ---------------------------------------------------------------- the stencil and the mask


def test_an_exposed_pad_with_no_window_fails(tmp_path):
    root = kicadgen.parse(text_of("pass-solder"))
    for fp in kicadgen.children(root, "footprint"):
        fp[:] = [n for n in fp if not (isinstance(n, list) and n[0] == "pad" and not str(n[1]))]
    found = sold.judge(root, tmp_path, None)[0]
    assert heads(found) == [("paste", "U1 pad 7")]
    assert "should always be soldered to the board" in found[0].line


def test_a_part_with_no_paste_at_all_fails_unless_nobody_places_it(tmp_path):
    text = edit(text_of("pass-solder"), "R1", ' "F.Paste"', "")
    assert set(heads(judged(text, tmp_path))) == {("paste", "R1 pad 1"), ("paste", "R1 pad 2")}
    assert judged(edit(text, "R1", "(attr smd)", "(attr smd dnp)"), tmp_path) == []


def test_each_fab_whose_filled_vias_are_read_is_a_fab_of_the_rules_folder():
    """PCBWay's page says nothing of filled vias, so it has no row: a via in a pad on its board is judged
    by the board file and the project's statement alone."""
    fabs = sold.read_rules()["fabs"]
    assert set(fabs) == {f["name"] for f in legend.known_fabs()} - {"pcbway-standard"}
    assert all(set(row) == {"fill"} for row in fabs.values())


# ---------------------------------------------------------------- the geometry


def pad(at=(0.0, 0.0), shape="circle", w=1.7, h=1.7, turn=0.0) -> sold.Pad:
    node = ["pad", "1", "smd", shape, ["at", str(at[0]), str(at[1]), str(turn)], ["size", str(w), str(h)]]
    if shape == "roundrect":
        node.append(["roundrect_rratio", "0.25"])
    margins = {"solder_mask_margin": 0.0, "solder_paste_margin": 0.0, "solder_paste_margin_ratio": 0.0}
    return sold._pad([*node, ["layers", "F.Cu"]], "X1", lambda p: p, margins, None, {})


@pytest.mark.parametrize(
    ("shape", "w", "h", "edge"),
    [
        ("circle", 2, 2, 6.2832),
        ("rect", 2, 1, 6.0),
        ("oval", 3, 1, 4 + 3.1416),
        ("roundrect", 2, 1, 6 - 8 * 0.25 + 2 * 3.1416 * 0.25),
    ],
)
@pytest.mark.parametrize("turn", [0, 26])
def test_the_edge_of_each_pad_is_walked_once(shape, w, h, edge, turn):
    p = pad((5, 5), shape, w, h, turn)
    pour = sold.Pour()
    pour.add([(0, 0), (10, 0), (10, 10), (0, 10)])
    run, whole = sold.contact(p, pour)
    assert whole == pytest.approx(edge, abs=0.01) and run == pytest.approx(whole, abs=1e-6)


def test_a_gap_narrower_than_any_fabs_spacing_is_no_gap():
    for gap, solid in ((0.05, True), (0.12, False)):
        pour = sold.Pour()
        half = 1 + gap  # 4 pieces round a 2 mm square, `gap` off it
        for x0, y0, x1, y1 in (
            (-5, -5, 5, -half),
            (-5, half, 5, 5),
            (-5, -half, -half, half),
            (half, -half, 5, half),
        ):
            pour.add([(x0, y0), (x1, y0), (x1, y1), (x0, y1)])
        run, _ = sold.contact(pad(shape="rect", w=2, h=2), pour)
        assert (run > 1.9) is solid, gap


def test_the_same_fault_on_many_pads_of_a_part_is_told_once():
    found = [
        sold.Finding("fail", "via", f"solderability via: U1 pad {i}", "U1", str(i)) for i in range(1, 31)
    ]
    lines = [f.line for f in sold.told([*found, sold.Finding("fail", "via", "another", "C1", "1")])]
    assert lines[:4] == [f.line for f in found[:4]]
    assert lines[4].startswith("solderability via: 26 more on U1 the same way, pads 5, 6, 7, ")
    assert lines[4].endswith("24 and 6 others. Fix: as above.")
    assert lines[5:] == ["another"]


# ---------------------------------------------------------------- the rules file and the gate


def test_each_rule_names_a_document_of_the_file_and_its_words():
    rules = sold.read_rules()

    def cites(node):
        if isinstance(node, dict):
            if "cite" in node:
                yield node
            for v in node.values():
                yield from cites(v)
        elif isinstance(node, list):
            for v in node:
                yield from cites(v)

    found = list(cites(rules))
    assert len(found) == 10  # 19 with the 9 rows of the mask's web, which rules/copper-defects.json holds
    for rule in found:
        assert rule["cite"] in rules["documents"] and rule["where"] and rule["says"]


def test_the_references_index_holds_each_document():
    run = subprocess.run(
        [sys.executable, str(ROOT / "tools" / "workcenter"), "references", "rules", str(sold.RULES)],
        capture_output=True,
        text=True,
        check=False,
    )
    assert run.returncode == 0, run.stdout
    assert "8 documents named in 1 files, 8 in the index" in run.stdout


@pytest.mark.skipif(
    not (kicadgen.SYMBOL_DIR / "Device.kicad_sym").is_file(), reason="KiCad's libraries are not installed"
)
@pytest.mark.parametrize("name", ["pass-solder", *(f"fail-solder-{w}" for w in WAYS), WEB, SPLIT])
def test_a_fixture_is_the_board_its_design_writes(name):
    """The parts, tracks, vias and zone settings of the committed board are those of `design.py`; the fill is
    KiCad's."""
    spec = importlib.util.spec_from_file_location("solder_fixture", BOARDS / name / "design.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    made = sold.read_board(kicadgen.parse(module.build().board()))
    kept = sold.read_board(kicadgen.parse(text_of(name)))

    def told(board):
        pads = [
            (p.ref, q.number, q.net, q.connect, q.mask, sorted(q.layers), [round(v, 3) for v in q.at])
            for p in board.parts
            for q in p.pads
        ]
        vias = [(v.net, [round(c, 3) for c in v.at], v.drill) for v in board.vias]
        return (
            sorted(pads, key=str),
            sorted(vias, key=str),
            sorted((z.net, z.layers, z.mode, z.bridge) for z in board.zones),
        )

    assert told(kept) == told(made)


def test_the_gate_says_nothing_of_a_board_that_holds(tmp_path):
    class Project:
        def __init__(self, name):
            self.dir, self.name = BOARDS / name, "solder"
            self.pcb = self.dir / "solder.kicad_pcb"

    held = sold.gate(Project("pass-solder"), None, True)
    assert (held["red"], held["summary"], held["failures"]) == (False, "", [])
    assert held["counts"] == "solderability: 0 fail, 0 not judged"
    red = sold.gate(Project("fail-solder-via"), None, False)
    assert red["red"] and red["summary"] == "solderability: 1 fail, 0 not judged"


def drc_strict(name: str, out: Path) -> subprocess.CompletedProcess:
    return subprocess.run(
        [
            sys.executable,
            str(ROOT / "tools" / "workcenter"),
            "drc",
            "--strict",
            "--out",
            str(out),
            str(BOARDS / name),
        ],
        capture_output=True,
        text=True,
        check=False,
        env=os.environ,
    )


@pytest.mark.engine
@pytest.mark.skipif(shutil.which("kicad-cli") is None, reason="kicad-cli is not installed")
@pytest.mark.parametrize("way", ["pass", *WAYS])
def test_the_drc_gate_fails_what_kicad_passes(way, tmp_path):
    run = drc_strict("pass-solder" if way == "pass" else f"fail-solder-{way}", tmp_path)
    assert "0 errors, 0 warnings (0 unconnected, 0 parity)" in run.stdout, run.stdout  # KiCad finds nothing
    assert run.returncode == (0 if way == "pass" else 1), run.stdout
    assert (f"- solderability {way}: " in run.stdout) is (way != "pass")


@pytest.mark.engine
@pytest.mark.skipif(shutil.which("kicad-cli") is None, reason="kicad-cli is not installed")
def test_the_gate_has_no_line_on_a_split_exposed_pad(tmp_path):
    """The board has 2 warnings of other checks, which its row in tests/boards/README.md names."""
    run = drc_strict(SPLIT, tmp_path)
    assert "0 errors, 1 warnings (0 unconnected, 0 parity)" in run.stdout, run.stdout
    assert "solderability" not in run.stdout, run.stdout
    lines = [line.strip() for line in run.stdout.splitlines() if line.strip().startswith("- ")]
    assert len(lines) == 2, run.stdout
    assert any("silk_edge_clearance" in line for line in lines), run.stdout
    assert any("footprint-drawing: not judged: U1: no part number" in line for line in lines), run.stdout


@pytest.mark.engine
@pytest.mark.skipif(shutil.which("kicad-cli") is None, reason="kicad-cli is not installed")
def test_the_mask_web_is_copper_defects_line_in_the_gate(tmp_path):
    """1 fault, 1 line: the web between U1's pins fails the gate by `copper mask`, and no line of this
    check stands beside it."""
    run = drc_strict(WEB, tmp_path)
    assert run.returncode == 1, run.stdout
    assert "0 errors, 0 warnings (0 unconnected, 0 parity)" in run.stdout, run.stdout
    fails = [line.strip() for line in run.stdout.splitlines() if line.strip().startswith("- ")]
    assert fails and all(line.startswith("- copper mask: ") for line in fails), run.stdout
    assert any("0.070 mm of solder mask between the openings of" in line for line in fails), run.stdout
