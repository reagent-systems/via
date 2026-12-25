"""The check copper-defects (tools/copperdefects.py): acute notches, stubs, dangling vias, floating copper,
slivers and mask webs, on the fixtures of tests/boards/defect_board.py and on small boards written here.

The numbers are worked out from the drawing. 2 tracks of width w that part at an angle A leave a notch whose
corner stands w/2 / tan(A/2) along either track from the point they part at, and w/2 off its middle: for
0.3 mm and 45 degrees, 0.15 / tan(22.5) = 0.362 mm along, 0.15 mm off.
"""

from __future__ import annotations

import json
import math
import os
import re
import subprocess
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest
from conftest import engine_absent

ROOT = Path(__file__).resolve().parents[1]
BOARDS = ROOT / "tests" / "boards"
CLI = ROOT / "tools" / "workcenter"
sys.path.insert(0, str(ROOT / "tools"))
sys.path.insert(0, str(BOARDS))

import copperdefects as cd  # noqa: E402
import kicadgen  # noqa: E402

LIMIT = {"copper": 0.1, "mask": 0.1}
needs_kicad = pytest.mark.skipif(engine_absent("kicad-cli"), reason="kicad-cli is not installed")
needs_libs = pytest.mark.skipif(
    not (kicadgen.SYMBOL_DIR / "Device.kicad_sym").is_file(),
    reason="KiCad symbol libraries are not installed",
)

# ------------------------------------------------------------------ the fixtures, through the DRC gate

FIXTURES = {
    "acute": r"copper acute: net /SIG, F\.Cu, at \(105\.362, 104\.150\) mm: 2 tracks .* 45\.0 degrees",
    "stub": r"copper stub: net /SIG, F\.Cu, at \(104\.500, 107\.000\) mm: a track 1\.500 mm long ends on",
    "via": r"copper via: net /SIG, via at \(106\.000, 107\.000\) mm joins copper on only F\.Cu",
    "loop": r"copper island: net /SIG, F\.Cu, .* \(track\) that no pad is on",
    "island": r"copper island: net <no net>, F\.Cu, .* \(pour\) that no pad is on",
    "empty": r"copper empty: pour of net GND on F\.Cu, .* fills no copper",
    "sliver": r"copper sliver: net /SIG, F\.Cu, .* a track is 0\.080 mm wide, and the least is 0\.1 mm",
    "mask": r"copper mask: F\.Mask, .* 0\.050 mm of solder mask between the openings of U1\.\d and U1\.\d",
    "silenced": r"copper silenced: defect\.kicad_pro sets KiCad's check track_dangling to ignore",
}


def say(*args: object) -> tuple[int, str]:
    proc = subprocess.run(
        [sys.executable, str(CLI), *map(str, args)],
        capture_output=True,
        text=True,
        check=False,
        env=os.environ,
    )
    return proc.returncode, proc.stdout + proc.stderr


@pytest.mark.engine
@needs_kicad
def test_pass_defect_fails_strict_on_the_missing_part_number_alone(tmp_path):
    """The copper holds with --strict, and so does the gate but for 1 line of another check: U1 is a
    made-up 8-pin part with no part number, and the check footprint-drawing holds no drawing of it."""
    code, text = say("--json", "drc", BOARDS / "pass-defect", "--out", tmp_path)
    assert code == 0, text
    code, text = say("--json", "drc", BOARDS / "pass-defect", "--out", tmp_path, "--strict")
    details = json.loads(text)[0]["details"]
    found = details["copper_defects"]
    assert found["label"] == "no fab named: held to the least of the 4 fabs Via knows"
    assert (found["red"], found["failures"], found["warnings"]) == (False, [], [])
    assert code == 1 and details["failures"] == [
        "footprint-drawing: not judged: U1: no part number: write its row in parts.csv "
        "(Value, Footprint, MPN)"
    ], text


@pytest.mark.engine
@needs_kicad
@pytest.mark.parametrize("variant", sorted(FIXTURES))
def test_each_fail_defect_board_fails_without_strict(tmp_path, variant):
    code, text = say("drc", BOARDS / f"fail-defect-{variant}", "--out", tmp_path)
    assert code == 1, text
    lines = [ln.strip() for ln in text.splitlines() if ln.strip().startswith("- copper ")]
    assert any(re.search(FIXTURES[variant], ln) for ln in lines), text
    rules = {ln.split()[2].rstrip(":") for ln in lines}
    # The stub under the silenced check is found all the same: Via reads the copper, not the severity.
    asked = {"loop": {"island"}, "silenced": {"silenced", "stub"}}
    assert rules == asked.get(variant, {variant}), text
    assert all(re.search(r": [a-z].*$", ln) for ln in lines)


@pytest.mark.engine
@needs_kicad
def test_a_slanted_pad_entry_is_named_and_fails_strict_alone(tmp_path):
    board = BOARDS / "fail-defect-slant"
    code, text = say("drc", board, "--out", tmp_path)
    line = "copper acute not judged: net /SIG, F.Cu, at (108.575, 109.875) mm: a 0.3 mm track enters pad R2.1"
    assert code == 0 and f"- warning: {line}" in text, text
    code, text = say("drc", board, "--out", tmp_path, "--strict")
    assert code == 1 and f"- {line}" in text, text


@needs_libs
@pytest.mark.parametrize("variant", ["pass", "slant", *sorted(FIXTURES)])
def test_the_fixtures_are_what_their_design_writes(variant, monkeypatch):
    # No __pycache__ beside defect_board.py: a test lists the folders there.
    monkeypatch.setattr(sys, "dont_write_bytecode", True)
    import defect_board

    folder = BOARDS / ("pass-defect" if variant == "pass" else f"fail-defect-{variant}")
    design = defect_board.build(variant)
    assert design.project() == (folder / "defect.kicad_pro").read_text(encoding="utf-8")
    assert design.schematic() == (folder / "defect.kicad_sch").read_text(encoding="utf-8")


# ------------------------------------------------------------------ small boards, the measure alone


def board(tmp_path: Path, *items: str, nets=("A", "B"), setup="") -> Path:
    rows = "".join(f'(net {i} "{n}")' for i, n in enumerate(nets, 1))
    path = tmp_path / "b.kicad_pcb"
    path.write_text(
        '(kicad_pcb (version 20241229) (generator "test") (general (thickness 1.6)) (paper "A4") '
        '(layers (0 "F.Cu" signal) (2 "B.Cu" signal) (1 "F.Mask" user) (3 "B.Mask" user) '
        f'(25 "Edge.Cuts" user)) (setup {setup}) (net 0 "") {rows} {" ".join(items)})',
        encoding="utf-8",
    )
    return path


def seg(x1, y1, x2, y2, w=0.3, net=1, layer="F.Cu"):
    return f'(segment (start {x1} {y1}) (end {x2} {y2}) (width {w}) (layer "{layer}") (net {net}))'


def pad(ref, x, y, w=1.0, h=1.0, net=1, kind="smd", shape="rect", rot=0):
    layers = '"F.Cu" "F.Mask"' if kind == "smd" else '"*.Cu" "*.Mask"'
    drill = "" if kind == "smd" else " (drill 0.5)"
    return (
        f'(footprint "T:{ref}" (layer "F.Cu") (at {x} {y}) '
        f'(property "Reference" "{ref}" (at 0 0 0) (layer "F.SilkS")) '
        f'(pad "1" {kind} {shape} (at 0 0 {rot}) (size {w} {h}){drill} (layers {layers}) (net {net} "A")))'
    )


def via(x, y, net=1):
    return f'(via (at {x} {y}) (size 0.6) (drill 0.3) (layers "F.Cu" "B.Cu") (net {net}))'


def measured(path: Path, **limit) -> dict:
    return cd.measure(path, {**LIMIT, **limit})


@pytest.mark.engine
@needs_kicad
def test_tracks_that_cross_and_a_jog_leave_notches_as_an_end_does(tmp_path):
    """An X of 2 tracks at 60 degrees has 2 notches of 60 degrees (and 2 of 120). A corner of 45 degrees
    broken by a jog of 0.05 mm is a notch all the same: no 2 segments of it share an end at 45 degrees."""
    c, s = math.cos(math.radians(30)) * 3, math.sin(math.radians(30)) * 3
    pads = [pad(f"P{i}", 10 + i * c, 10 + j * s) for i in (-1, 1) for j in (-1, 1)]
    cross = [seg(10 - c, 10 - s, 10 + c, 10 + s), seg(10 - c, 10 + s, 10 + c, 10 - s)]
    found = measured(board(tmp_path, *pads, *cross))["acute"]
    assert [round(f["angle"], 1) for f in found if not f["pad"]] == [60.0, 60.0]
    jog = [
        pad("P1", 5, 5, shape="circle"),
        pad("P2", 7, 7, shape="circle"),
        seg(5, 5, 10, 5),
        seg(10, 5, 10, 5.05),
        seg(10, 5.05, 7.95, 7.1),
        seg(7.95, 7.1, 7, 7.1),
    ]
    found = [f for f in measured(board(tmp_path, *jog))["acute"] if not f["pad"]]
    assert [round(f["angle"], 1) for f in found] == [45.0]


@pytest.mark.engine
@needs_kicad
def test_a_track_in_short_pieces_or_an_arc_hides_no_notch(tmp_path):
    """45 degrees at (5, 5) on B.Cu, bare: the branch in 40 pieces of 0.05 x sqrt(2) = 0.071 mm, each
    shorter than the 0.1 mm a notch must run. Then a branch that leaves on an arc of radius 1 mm whose
    chords are 0.087 mm: it starts at 45 degrees to the track."""
    ends = [
        pad("P1", 2, 5, kind="thru_hole", shape="circle"),
        pad("P2", 10, 5, kind="thru_hole", shape="circle"),
    ]
    run = [seg(2, 5, 10, 5, layer="B.Cu"), pad("P3", 7, 7, kind="thru_hole", shape="circle")]
    bits = [
        seg(5 + i * 0.05, 5 + i * 0.05, 5.05 + i * 0.05, 5.05 + i * 0.05, layer="B.Cu") for i in range(40)
    ]
    found = measured(board(tmp_path, *ends, *run, *bits))["acute"]
    assert [round(f["angle"]) for f in found] == [45]
    c = math.sqrt(0.5)  # centre (5 - c, 5 + c): the arc leaves (5, 5) along (1, 1) and turns to (0, 1)
    middle = (5 - c + math.cos(math.radians(-22.5)), 5 + c + math.sin(math.radians(-22.5)))
    arc = (
        f"(arc (start 5 5) (mid {middle[0]:.6f} {middle[1]:.6f}) (end {6 - c:.6f} {5 + c:.6f}) (width 0.3) "
        '(layer "B.Cu") (net 1))'
    )
    rest = seg(round(6 - c, 6), round(5 + c, 6), round(6 - c, 6), 7, layer="B.Cu")
    last = seg(round(6 - c, 6), 7, 7, 7, layer="B.Cu")
    found = measured(board(tmp_path, *ends, *run, arc, rest, last))["acute"]
    assert len(found) == 1 and 45 <= found[0]["angle"] < 75


@pytest.mark.engine
@needs_kicad
def test_a_notch_under_a_pad_or_a_via_is_copper(tmp_path):
    """45 degrees at the middle of a round pad 2 mm across: the corner stands 0.392 mm away, inside it."""
    items = [pad("P1", 5, 5, 2, 2, shape="circle"), pad("P2", 10, 5, 1, 1, shape="circle")]
    items += [pad("P3", 9, 9, 1, 1, shape="circle"), seg(5, 5, 10, 5), seg(5, 5, 9, 9)]
    assert measured(board(tmp_path, *items))["acute"] == []


@pytest.mark.engine
@needs_kicad
def test_a_square_turn_and_a_square_t_are_no_notch(tmp_path):
    items = [
        pad("P1", 5, 5, shape="circle"),
        pad("P2", 10, 8, shape="circle"),
        pad("P3", 7, 9, shape="circle"),
    ]
    items += [seg(5, 5, 10, 5), seg(10, 5, 10, 8), seg(7, 5, 7, 9)]
    found = measured(board(tmp_path, *items))
    assert all(not found[k] for k in found if k != "contract"), found


@pytest.mark.engine
@needs_kicad
def test_a_neck_between_2_tracks_and_a_thin_point_are_slivers(tmp_path):
    """2 ends of 0.3 mm tracks 0.29 mm apart: 2 circles of radius 0.15 whose common chord is
    2 x sqrt(0.15^2 - 0.145^2) = 0.077 mm. A triangle 0.2 mm wide and 2 mm long runs to a point: it is
    under 0.1 mm over its last 1 mm."""
    items = [pad("P1", 5, 5), pad("P2", 10, 5), seg(5, 5, 7, 5), seg(7.29, 5, 10, 5)]
    assert [f["kind"] for f in measured(board(tmp_path, *items))["sliver"]] == ["neck"]
    wedge = (
        "(gr_poly (pts (xy 5 4.9) (xy 5 5.1) (xy 7.5 5)) (stroke (width 0) (type solid)) (fill yes) "
        '(layer "F.Cu") (net 1))'
    )
    found = measured(board(tmp_path, pad("P1", 5, 5), wedge))["sliver"]
    assert [f["kind"] for f in found] == ["point"]
    assert found[0]["at"] == pytest.approx([7.5, 5.0], abs=0.01)


@pytest.mark.engine
@needs_kicad
def test_a_stub_drawn_twice_is_a_stub(tmp_path):
    items = [pad("P1", 5, 5), pad("P2", 10, 5), seg(5, 5, 10, 5)]
    twice = [seg(7, 5, 7, 8), seg(7, 8, 7, 5)]
    assert {tuple(f["at"]) for f in measured(board(tmp_path, *items, *twice))["stub"]} == {(7.0, 8.0)}
    assert measured(board(tmp_path, *items))["stub"] == []


@pytest.mark.engine
@needs_kicad
def test_a_via_joins_2_layers_or_dangles(tmp_path):
    """2 tracks on 1 layer make no second layer; a track on each layer does; a plated pad under it does."""
    ends = [pad("P1", 5, 5), pad("P2", 10, 5), seg(5, 5, 7, 5), seg(7, 5, 10, 5), via(7, 5)]
    found = measured(board(tmp_path, *ends))["via"]
    assert [(f["at"], f["on"]) for f in found] == [([7.0, 5.0], ["F.Cu"])]
    both = [pad("P1", 5, 5), pad("P2", 7, 9, kind="thru_hole"), seg(5, 5, 7, 5), via(7, 5)]
    both += [seg(7, 5, 7, 9, layer="B.Cu")]
    assert measured(board(tmp_path, *both))["via"] == []


@pytest.mark.engine
@needs_kicad
def test_drawn_copper_on_no_net_is_not_judged_and_a_text_is_a_mark(tmp_path):
    shape = '(gr_rect (start 1 1) (end 3 3) (stroke (width 0.2) (type solid)) (fill yes) (layer "F.Cu"))'
    text = '(gr_text "TOP" (at 8 8) (layer "F.Cu") (effects (font (size 1 1) (thickness 0.15))))'
    found = measured(board(tmp_path, pad("P1", 5, 5), shape, text))
    assert [f["drawn"] for f in found["island"]] == [True]
    fails, unjudged = cd.lines_of(found, cd.limits(None), cd.read_pack())
    assert fails == [] and len(unjudged) == 1 and unjudged[0].startswith("copper island not judged: ")


@pytest.mark.engine
@needs_kicad
def test_a_mask_web_the_board_setup_takes_out_is_no_sliver(tmp_path):
    """Pads 1 mm wide, 1.06 mm apart: 0.06 mm of mask. With solder_mask_min_width 0.1 KiCad plots none."""
    pads = [pad("P1", 5, 5), pad("P2", 6.06, 5)]
    found = measured(board(tmp_path, *pads))["mask"]
    assert [(f["gap"], {f["a"], f["b"]}) for f in found] == [(pytest.approx(0.06), {"P1.1", "P2.1"})]
    assert measured(board(tmp_path, *pads, setup="(solder_mask_min_width 0.1)"))["mask"] == []
    assert measured(board(tmp_path, pad("P1", 5, 5), pad("P2", 6.1, 5)))["mask"] == []


# ------------------------------------------------------------------ the parent's half, no engine


def test_a_mask_web_is_held_between_2_pads_and_not_beside_a_footprints_own_drawing():
    """The fabs' pages give the web between pads (JLCPCB: "pads 0.13 mm apart"; "soldermask bridge").
    KiCad's own U.FL footprint draws a mask opening 0.01 mm from its pads: no line for it."""
    found = {kind: [] for kind in ("acute", "stub", "via", "island", "empty", "sliver")}
    web = {"layer": "F.Mask", "at": [1.0, 2.0], "gap": 0.01}
    found["mask"] = [{**web, "a": "J1.2", "b": "a drawn opening"}, {**web, "a": "U1.1", "b": "U1.2"}]
    fails, unjudged = cd.lines_of(found, cd.limits(None), cd.read_pack())
    assert unjudged == [] and len(fails) == 1
    assert "between the openings of U1.1 and U1.2" in fails[0][1]


def project(tmp_path: Path, pro: dict | None = None, dru: str = "") -> SimpleNamespace:
    (tmp_path / "p.kicad_pcb").write_text("(kicad_pcb)", encoding="utf-8")
    if pro is not None:
        (tmp_path / "p.kicad_pro").write_text(json.dumps(pro), encoding="utf-8")
    if dru:
        (tmp_path / "p.kicad_dru").write_text(dru, encoding="utf-8")
    return SimpleNamespace(dir=tmp_path, name="p", pcb=tmp_path / "p.kicad_pcb")


def test_the_limits_are_the_named_fabs_or_the_least_of_all():
    """Least track: 0.1 mm (JLCPCB, PCBWay). Least web in green: JLCPCB's 0.10 mm; Sierra's is 4 mil in
    green and 5 mil in black."""
    free = cd.limits(None)
    assert (free["copper"], free["mask"]) == (0.1, 0.1)
    osh = cd.limits("oshpark-2layer")
    assert (osh["copper"], osh["mask"]) == (0.1524, 0.1016)
    assert cd.limits("sierra-circuits-web")["mask"] == 0.1016
    assert cd.limits("sierra-circuits-web", "Black")["mask"] == 0.127
    assert "protoexpress.com" in cd.limits("sierra-circuits-web")["mask_source"]


def test_every_fab_rule_set_has_a_mask_web():
    assert set(cd.read_pack()["mask_web"]) == {p.stem for p in (ROOT / "rules").glob("*.kicad_dru")}


def test_a_severity_an_exclusion_and_a_rule_that_silence_a_check_fail(tmp_path):
    settings = {
        "rule_severities": {"via_dangling": "ignore", "track_dangling": "warning", "text_height": "ignore"},
        "drc_exclusions": [
            "copper_sliver|105000000|104500000|11111111-1111-1111-1111-111111111111|0",
            ["isolated_copper|1000000|2000000|22222222-2222-2222-2222-222222222222|0", "on purpose"],
            "silk_overlap|1|2|3|4",
        ],
    }
    dru = (
        '(version 1)\n# (rule "c" (constraint via_dangling) (severity ignore))\n'
        '(rule "mine" (constraint connection_width (min 0.1mm)) (severity ignore))\n'
        '(rule "other" (constraint clearance (min 0.1mm)) (severity ignore))\n'
    )
    lines = cd.silenced(project(tmp_path, {"board": {"design_settings": settings}}, dru))
    assert [ln.split(":")[1] + ":" for ln in lines] == [
        " p.kicad_pro sets KiCad's check via_dangling to ignore:",
        " p.kicad_pro excludes 1 copper_sliver at (105, 104.5) mm:",
        " p.kicad_pro excludes 1 isolated_copper at (1, 2) mm:",
        ' p.kicad_dru, rule "mine", sets connection_width to ignore:',
    ]


def test_kicads_warning_of_a_held_kind_is_a_failure_once(tmp_path):
    def row(kind, uuid):
        item = {"description": "Track [A]", "uuid": uuid, "pos": {"x": 1.0, "y": 2.0}}
        return {"type": kind, "severity": "warning", "description": "said", "items": [item]}

    report = {
        "violations": [row("copper_sliver", "u1"), row("track_dangling", "u2"), row("text_height", "u3")]
    }
    lines = cd.kicad_findings(report, held={"u2"})
    assert len(lines) == 1 and lines[0].startswith("copper kicad: copper_sliver at (1.000, 2.000) mm: said")


def test_a_board_that_could_not_be_measured_is_not_judged_and_fails_strict(tmp_path, monkeypatch):
    def absent(pcb, limit):
        raise cd.NotRun("KiCad's Python is not found")

    monkeypatch.setattr(cd, "measure", absent)
    loose = cd.gate(project(tmp_path), None, False, None)
    assert not loose["red"] and loose["warnings"] == ["copper not judged: KiCad's Python is not found"]
    strict = cd.gate(project(tmp_path), None, True, None)
    assert strict["red"] and strict["failures"] == loose["warnings"]


def test_the_notch_of_2_edges():
    """The upper side of a track along x and the lower side of one that leaves (0, 0) at 45 degrees."""
    along = cd.track_edges([(0, 0), (5e6, 0)], 300000)
    slant = cd.track_edges([(0, 0), (4e6, 4e6)], 300000)
    hits = [h for e in along for f in slant if (h := cd.notch(e, f))]
    assert len(hits) == 1
    corner, degrees, *_ = hits[0]
    assert degrees == pytest.approx(45)
    assert corner == pytest.approx((150000 / math.tan(math.radians(22.5)), 150000), rel=1e-6)


def test_the_guide_answers_a_copper_line():
    import guide

    rows = [row for row in guide.HINTS if re.search(row[0], "drc: copper stub: net /SIG, F.Cu")]
    assert "d.track" in rows[0][1]  # the first pattern that matches answers
