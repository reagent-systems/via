"""tools/fiducials.py: the fixtures of tests/boards/fiducials_board.py, and boards changed from them in a
test, held to the assemblers of rules/assembly/assemblers.json.

The pass board is 80 x 80 mm with its corner at (100, 100). Its marks are 1 mm of copper in a 2 mm opening,
their centres 6 mm from 2 edges: 6 - 0.5 = 5.5 mm from copper to edge. The clear circle of a 1 mm mark at
2 diameters is 1 mm in radius, so a track 0.3 mm wide whose middle passes 1.1 mm from the centre is 0.95 mm
from it and inside, and one 1.2 mm away is 1.05 mm from it and outside.
"""

from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest
from conftest import engine, engine_absent

ROOT = Path(__file__).resolve().parents[1]
CLI = ROOT / "tools" / "workcenter"
BOARDS = ROOT / "tests" / "boards"
sys.path.insert(0, str(ROOT / "tools"))

import fiducials  # noqa: E402
import guide  # noqa: E402
import hostos  # noqa: E402
import kicadgen  # noqa: E402
import mechfile  # noqa: E402

CITES = {
    "jlcpcb-edge-rails-fiducials": "the count, the opening, the edge distance and the rail's width",
    "jlcpcb-assembly-capabilities": "the services, their sides and sizes",
    "pcbway-assembly-panel": "the 1.7 mm opening of a panel's marks",
}
needs_kicad = engine(pytest.mark.skipif(engine_absent("kicad-cli"), reason="kicad-cli is not installed"))
needs_libs = pytest.mark.skipif(
    not (kicadgen.SYMBOL_DIR / "Device.kicad_sym").is_file(),
    reason="KiCad symbol libraries are not installed",
)
# Each fixture and the rules its lines fail, in order, on a strict run.
FIXTURES = {
    "pass-fiducials": [],
    "pass-fiducials-panel": [],
    "fail-fiducials-none": ["marks"],
    "fail-fiducials-back": ["marks"],
    "fail-fiducials-line": ["marks"],
    "fail-fiducials-mark": ["mark", "mark", "mark", "marks"],
    "fail-fiducials-edge": ["marks", "rails", "edge", "size"],
    "fail-fiducials-blocked": ["rails"],
    "fail-fiducials-sides": ["sides"],
    "fail-fiducials-local": ["local"],
    "fail-fiducials-tooling": ["mark", "tooling"],
    "fail-fiducials-panel": [],  # DRC leaves a panelled board's marks to EXPORT, which fails it
    "fail-fiducials-unstated": ["not judged"],
}


def gate(folder: Path, strict: bool = True) -> dict:
    project = SimpleNamespace(dir=folder, pcb=next(folder.glob("*.kicad_pcb")))
    return fiducials.gate(project, None, strict)


def state(folder: Path, data: object) -> None:
    """What the board states under "fiducials-tooling", and nothing else, in its mechanical.json."""
    (folder / "mechanical.json").write_text(json.dumps({"fiducials-tooling": data}), encoding="utf-8")


def rules(result: dict) -> list[str]:
    return [re.match(r"assembly ([\w ]+):", line).group(1) for line in result["failures"]]


def copy(tmp_path: Path, name: str = "pass-fiducials", **stated) -> Path:
    folder = tmp_path / "board"
    shutil.copytree(BOARDS / name, folder, ignore=shutil.ignore_patterns("build"))
    if stated:
        state(folder, stated)
    return folder


def pad(folder: Path, ref: str, *changes: tuple[str, str]) -> None:
    """Each (old, new) in the pad of footprint `ref`; the test fails when 1 is not there."""
    pcb = folder / "marks.kicad_pcb"
    text = pcb.read_text(encoding="utf-8")
    start = text.index("(pad ", text.index(f'(property "Reference" "{ref}"'))
    end = text.find("(footprint ", start) if "(footprint " in text[start:] else len(text)
    changed = re.sub(r"\s+", " ", text[start:end])
    for old, new in changes:
        assert old in changed, (old, changed)
        changed = changed.replace(old, new, 1)
    pcb.write_text(text[:start] + changed + text[end:], encoding="utf-8")


def draw(folder: Path, item: str) -> None:
    pcb = next(folder.glob("*.kicad_pcb"))
    text = pcb.read_text(encoding="utf-8").rstrip()
    assert text.endswith(")")
    pcb.write_text(text[:-1] + item + "\n)\n", encoding="utf-8")


# ---------------------------------------------------------------- the fixtures


@pytest.mark.parametrize("name", FIXTURES)
def test_a_fixture_fails_on_its_own_rules_alone(name):
    result = gate(BOARDS / name)
    assert rules(result) == FIXTURES[name], result["failures"]
    assert result["red"] == bool(FIXTURES[name])


def test_every_line_names_what_where_the_limit_its_page_and_the_fix():
    for name in FIXTURES:
        for line in gate(BOARDS / name)["failures"]:
            if line.startswith("assembly not judged"):
                assert 'write mechanical.json beside the board, {"fiducials-tooling": {"assembler": ' in line
                assert "jlcpcb-standard" in line and "by hand" in line
                continue
            assert line.rpartition(": ")[2].strip(), line
            if name != "fail-fiducials-blocked":
                assert re.search(r'\[.+: ".+", https://\S+, read \d{4}-\d{2}-\d{2}\]: ', line), line


def test_the_lines_name_the_parts_and_the_millimetres():
    mark = gate(BOARDS / "fail-fiducials-mark")["failures"]
    assert mark[0].startswith("assembly mark: FID2 at (174, 106) on F.Cu is 0.5 mm across, under 1 mm")
    assert "FID3 at (102, 174) on F.Cu: copper 1.5 mm from the board's edge, under 3.35 mm" in mark[1]
    assert "FID4 at (140, 106) on F.Cu: its mask opening is 1 mm across, under 2 mm" in mark[2]
    assert "(R1, R2) and 1 fiducial marks that hold, of 4 drawn, under 3" in mark[3]
    edge = gate(BOARDS / "fail-fiducials-edge")["failures"]
    assert "J1, J2 stand nearer" in edge[1]
    assert "J1 1.2 mm" in edge[2] and "J2 1.2 mm" in edge[2]
    assert "the board is 40 x 40 mm, under 70 x 70 mm" in edge[3]
    blocked = gate(BOARDS / "fail-fiducials-blocked")["failures"]
    assert "J1 over the left edge; J2 over the top edge" in blocked[0]


@needs_libs
@pytest.mark.parametrize("name", FIXTURES)
def test_a_fixture_is_what_its_design_file_writes(name, tmp_path):
    proc = subprocess.run(
        [sys.executable, str(CLI), "design", str(BOARDS / name / "design.py"), "--check"],
        capture_output=True,
        text=True,
        check=False,
        cwd=tmp_path,
    )
    assert proc.returncode == 0, proc.stdout + proc.stderr


# ---------------------------------------------------------------- who assembles it


def test_a_board_that_states_no_assembler_is_a_warning_and_fails_a_strict_run(tmp_path):
    loose = gate(BOARDS / "fail-fiducials-unstated", strict=False)
    assert not loose["red"] and loose["failures"] == [] and len(loose["warnings"]) == 1
    assert gate(BOARDS / "fail-fiducials-unstated")["red"]


def test_a_board_with_no_surface_mount_part_is_asked_nothing():
    result = gate(BOARDS / "pass-highspeed")
    assert not result["red"] and "no surface-mount part" in result["counts"]


@pytest.mark.parametrize(
    ("data", "said"),
    [
        ({"assembler": "jlc"}, "assembler 'jlc' is not known"),
        ({"assembler": "by hand"}, "asks for `why`"),
        ({"assembler": "by hand", "why": "  "}, "asks for `why`"),
        ({"assembler": "by hand", "why": "2 boards", "rails": "assembler"}, "cannot both hold"),
        ({"assembler": "jlcpcb-standard", "marks": 0}, "no key 'marks'"),
        ({"assembler": "jlcpcb-standard", "rails": "none"}, "rails is 'none'"),
        ({"assembler": "sierra-circuits", "rails": "assembler"}, "do not say it adds rails"),
        ({"assembler": "house.json"}, "house.json"),
        ({}, "assembler None is not known"),
        ([], "an object is asked"),
    ],
)
def test_a_statement_that_says_nothing_true_fails(data, said, tmp_path):
    folder = copy(tmp_path)
    state(folder, data)
    result = gate(folder, strict=False)
    assert result["red"] and rules(result) == ["stated"]
    assert said in result["failures"][0], result["failures"]


def test_by_hand_says_why_in_the_summary_and_still_fails_a_mark_under_the_mask(tmp_path):
    folder = copy(tmp_path, assembler="by hand", why="2 boards at the bench")
    assert "by hand: 2 boards at the bench" in gate(folder)["counts"] and not gate(folder)["red"]
    assert gate(folder)["summary"] == ""  # a board that holds adds nothing to the gate's line
    pad(folder, "FID1", ('"F.Cu" "F.Mask"', '"F.Cu"'))
    assert "is under the solder mask" in gate(folder)["failures"][0]


def test_rails_the_assembler_adds_answer_for_marks_rails_size_and_parts_near_the_edge(tmp_path):
    folder = copy(tmp_path, "fail-fiducials-edge", assembler="jlcpcb-standard", rails="assembler")
    assert not gate(folder)["red"], gate(folder)["failures"]


def test_a_project_brings_its_own_assemblers_rules(tmp_path):
    folder = copy(tmp_path, "fail-fiducials-none", assembler="house.json")
    limit = {"value": 2, "document": "guide", "says": "2 marks a side"}
    house = {
        "name": "House",
        "documents": {"guide": {"url": "https://example.com/dfm", "read": "2026-12-24"}},
        "board": {"count": limit},
    }
    write = (folder / "house.json").write_text
    write(json.dumps(house), encoding="utf-8")
    assert rules(gate(folder)) == ["marks"] and "under 2 [House:" in gate(folder)["failures"][0]
    assert folder / "house.json" in mechfile.files(folder)
    for broken, said in (
        ({**house, "board": {}}, "board.count"),
        ({**house, "board": {"count": {**limit, "document": "none"}}}, "is not in `documents`"),
        ({**house, "board": {"count": {**limit, "value": 0}}}, "is not a number over 0"),
        ({**house, "board": {"count": {**limit, "value": True}}}, "is not a number over 0"),
        ({**house, "board": {"count": {**limit, "says": ""}}}, "`says`"),
        ({**house, "board": {"count": limit, "marks": limit}}, "no such limit"),
        ({**house, "documents": {"guide": {"url": "https://example.com/dfm"}}}, "the day it was read"),
    ):
        write(json.dumps(broken), encoding="utf-8")
        assert rules(gate(folder)) == ["stated"] and said in gate(folder)["failures"][0], (said, gate(folder))


# ---------------------------------------------------------------- a mark


def test_a_mark_is_judged_whatever_calls_it_one(tmp_path):
    """Its footprint, its designator and its symbol renamed: KiCad's own property on the pad still says it;
    with that gone, a lone round bare pad on no net still counts."""
    folder = copy(tmp_path)
    pcb = folder / "marks.kicad_pcb"
    text = pcb.read_text(encoding="utf-8")
    text = re.sub(r'"(?:Fiducial:)?Fiducial_1mm_Mask2mm"', '"Mine:DOT"', text)
    text = re.sub(r'"FID(\d)"', r'"Z\1"', text).replace('(tags "fiducial")', "")
    pcb.write_text(text, encoding="utf-8")
    assert not gate(folder)["red"] and "6 marks" in gate(folder)["counts"]
    pcb.write_text(re.sub(r"\(property pad_prop_fiducial_glob\)", "", text), encoding="utf-8")
    assert not gate(folder)["red"] and "6 marks" in gate(folder)["counts"]


@pytest.mark.parametrize(
    ("changes", "said"),
    [
        ([("smd circle", "smd rect")], "is not 1 round pad"),
        ([("smd circle", "thru_hole circle"), ("(size 1 1)", "(size 1 1) (drill 0.5)")], "has a hole in it"),
        ([("(solder_mask_margin 0.5)", "(solder_mask_margin 0.2)")], "opening is 1.4 mm across, under 2 mm"),
        ([("(size 1 1)", "(size 3.2 3.2)")], "is 3.2 mm across, over 3 mm"),
    ],
)
def test_a_mark_no_camera_reads_fails_and_is_not_counted(changes, said, tmp_path):
    folder = copy(tmp_path)
    pad(folder, "FID1", *changes)
    failures = gate(folder)["failures"]
    assert any(said in f for f in failures), failures
    assert any("2 fiducial marks that hold, of 3 drawn, under 3" in f for f in failures), failures


SEGMENT = '(segment (start 104 {y}) (end 108 {y}) (width 0.3) (layer "{layer}") (net "MID") (uuid "u"))'


@pytest.mark.parametrize(
    ("item", "said"),
    [
        (SEGMENT.format(y=107.1, layer="F.Cu"), "a track of MID 0.95 mm"),
        (SEGMENT.format(y=107.2, layer="F.Cu"), ""),
        (SEGMENT.format(y=107.1, layer="B.Cu"), "FID4"),  # the back's own mark, at the same place
        (
            '(via (at 107.2 106) (size 0.6) (drill 0.3) (layers "F.Cu" "B.Cu") (net "RET"))',
            "a via of RET 0.9",
        ),
        (
            '(gr_line (start 104 106.9) (end 108 106.9) (stroke (width 0.1) (type solid)) (layer "F.SilkS"))',
            "a legend line 0.85 mm",
        ),
        (
            '(gr_text "AB" (at 106 107) (layer "F.SilkS") (effects (font (size 1 1) (thickness 0.15))))',
            'text "AB" 0.425 mm',
        ),
        (
            '(zone (net "RET") (layer "F.Cu") (polygon (pts (xy 100 100) (xy 120 100) (xy 120 120))) '
            '(filled_polygon (layer "F.Cu") (pts (xy 105.5 100) (xy 120 100) (xy 120 120) (xy 105.5 120))))',
            "the pour of RET 0 mm",
        ),
    ],
)
def test_what_stands_by_a_mark_is_measured_from_its_centre(item, said, tmp_path):
    folder = copy(tmp_path)
    draw(folder, item)
    failures = [f for f in gate(folder)["failures"] if f.startswith("assembly mark:")]
    assert bool(failures) == bool(said), failures
    assert not said or said in failures[0], failures


def test_a_pour_that_is_not_filled_is_not_judged(tmp_path):
    folder = copy(tmp_path)
    corners = "(xy 100 100) (xy 180 100) (xy 180 180) (xy 100 180)"
    draw(folder, f'(zone (net "RET") (layer "F.Cu") (polygon (pts {corners})))')
    result = gate(folder)
    assert (
        rules(result) == ["not judged"] * 3
        and "stands in a pour that holds no copper" in result["failures"][0]
    )


# ---------------------------------------------------------------- the parts


def test_a_part_out_of_the_placement_file_alone_still_asks_for_marks_and_one_not_fitted_does_not(tmp_path):
    folder = copy(tmp_path, "fail-fiducials-back")
    pcb = folder / "marks.kicad_pcb"
    text = pcb.read_text(encoding="utf-8")
    at = text.index("(attr smd", text.index('(property "Reference" "R3"'))
    for words, red in (
        ("smd exclude_from_pos_files", True),
        ("smd exclude_from_bom", True),
        ("board_only", True),  # whatever its attribute says, it has lands with paste
        ("smd dnp", False),
        ("smd exclude_from_pos_files exclude_from_bom", False),
    ):
        end = text.index(")", at)
        pcb.write_text(text[:at] + f"(attr {words}" + text[end:], encoding="utf-8")
        assert gate(folder)["red"] is red, words


def test_a_round_board_has_no_edge_for_a_conveyor(tmp_path):
    folder = copy(tmp_path)
    pcb = folder / "marks.kicad_pcb"
    root = kicadgen.parse(pcb.read_text(encoding="utf-8"))
    root[:] = [n for n in root if not (isinstance(n, list) and str(n[0]).startswith("gr_"))]
    circle = (
        '(gr_circle (center 140 140) (end 180 140) (stroke (width 0.1) (type solid)) (layer "Edge.Cuts"))'
    )
    root.append(kicadgen.parse(circle))
    pcb.write_text(kicadgen.dumps(root), encoding="utf-8")
    failures = gate(folder)["failures"]
    assert any("edge is not straight" in f for f in failures), failures


def test_a_slot_is_no_edge_of_the_board(tmp_path):
    """A slot at x 109: FID1's copper ends at 106.5, 2.5 mm from it and under JLCPCB's 3.35 mm from an edge.
    No conveyor touches a slot, so the mark holds."""
    folder = copy(tmp_path)
    line = '(stroke (width 0.1) (type solid)) (layer "Edge.Cuts")'
    draw(folder, f"(gr_rect (start 109 104) (end 110 145) {line})")
    assert not gate(folder)["red"], gate(folder)["failures"]


def test_2_marks_on_a_diagonal_answer_for_a_quad_package_on_a_panelled_board(tmp_path):
    """U1 stands at (140, 120). With FID1 moved to its lower left at (130, 130), FID1 and FID2 stand on a
    diagonal of it. A board alone asks 3 marks more; a board with a panel.json gets those from its panel."""
    folder = copy(tmp_path, "fail-fiducials-local")
    pcb = folder / "marks.kicad_pcb"
    text = pcb.read_text(encoding="utf-8")
    at = text.index("(at 106 106")
    pcb.write_text(text[:at] + "(at 130 130" + text[at + len("(at 106 106") :], encoding="utf-8")
    assert rules(gate(folder)) == ["local"]
    (folder / "panel.json").write_text("{}", encoding="utf-8")
    assert rules(gate(folder)) == []


def test_the_4_lands_of_a_crystal_are_no_quad_package_and_a_ball_grid_is():
    ring = [(x, y) for x in (0, 1, 2, 3) for y in (0, 1, 2, 3)]
    assert fiducials.quad(ring)
    assert not fiducials.quad([(0, 0), (2, 0), (0, 1), (2, 1)])
    assert not fiducials.quad([(x, y) for x in (0, 5) for y in range(8)])


# ---------------------------------------------------------------- the hooks


@needs_kicad
def test_the_drc_gate_fails_a_board_with_no_mark_that_kicad_passes(tmp_path):
    """KiCad's own DRC finds 0 errors on the board: the gate is red for the marks alone."""
    proc = subprocess.run(
        [sys.executable, str(CLI), "drc", str(BOARDS / "fail-fiducials-none"), "--out", str(tmp_path)],
        capture_output=True,
        text=True,
        check=False,
    )
    assert proc.returncode == 1, proc.stdout + proc.stderr
    assert "FAIL   drc        0 errors, 0 warnings" in proc.stdout
    assert "- assembly marks: the front of the board holds surface-mount parts (R1, R2)" in proc.stdout


@needs_kicad
def test_the_pass_board_passes_the_drc_gate_strict(tmp_path):
    proc = subprocess.run(
        [sys.executable, str(CLI), "drc", str(BOARDS / "pass-fiducials"), "--out", str(tmp_path), "--strict"],
        capture_output=True,
        text=True,
        check=False,
    )
    assert proc.returncode == 0, proc.stdout + proc.stderr
    assert "PASS   drc" in proc.stdout and "assembly" not in proc.stdout  # a board that holds says nothing
    assert (
        gate(BOARDS / "pass-fiducials")["counts"]
        == "assembly (jlcpcb-standard): 6 marks, 0 fail, 0 not judged"
    )


def test_a_panel_is_held_to_the_assemblers_limits_for_a_panel(tmp_path):
    """The boards of the fixtures read as panels, so no KiKit is asked. PCBWay takes a 1.7 mm opening on a
    panel's marks, 1 + 2 x 0.35, where a board alone is asked 2 mm, and 4 holes where a board is asked 1."""

    def lines(folder: Path) -> list[str]:
        return fiducials.panel_gate(folder, folder / "marks.kicad_pcb")

    assert lines(BOARDS / "pass-fiducials") == []
    none = lines(BOARDS / "fail-fiducials-none")
    assert len(none) == 1 and "the front of the panel holds" in none[0] and "panel.json: type 3fid" in none[0]
    assert lines(BOARDS / "fail-fiducials-unstated") == []  # DRC says that nothing is stated
    folder = copy(tmp_path, assembler="pcbway")
    for ref in ("FID1", "FID2", "FID3", "FID4", "FID5", "FID6"):
        pad(folder, ref, ("(solder_mask_margin 0.5)", "(solder_mask_margin 0.35)"))
    assert [re.search(r"assembly (\w+):", line).group(1) for line in lines(folder)] == ["tooling"]
    assert "has 0 round holes with no plating of 2 mm or more, under 4" in lines(folder)[0]
    assert "its mask opening is 1.7 mm across, under 2 mm" in gate(folder)["failures"][0]
    hole = 'np_thru_hole circle (at 0 0) (size 2 2) (drill 2) (layers "*.Cu" "*.Mask")'
    for x, y in ((102, 120), (102, 160), (178, 120), (178, 160)):
        draw(folder, f'(footprint "H" (layer "F.Cu") (at {x} {y}) (pad "" {hole}))')
    assert lines(folder) == []


def kikit_python() -> str | None:
    venv = hostos.venv_python(Path(os.environ.get("WORKCENTER_ROOT", hostos.default_root())))
    for py in (os.environ.get("KIKIT_PYTHON"), str(venv)):
        if py and Path(py).exists():
            probe = [py, "-I", "-c", "import kikit.panelize_ui"]
            if subprocess.run(probe, capture_output=True, check=False, cwd=ROOT).returncode == 0:
                return py
    return None


@needs_kicad
@pytest.mark.parametrize(
    ("name", "found"), [("pass-fiducials-panel", []), ("fail-fiducials-panel", ["marks", "size"])]
)
def test_export_holds_the_panel_to_the_assembler(name, found, tmp_path):
    """The pass panel is 4 x 4 boards of 20 mm, 2 mm apart: 4 x 20 + 3 x 2 = 86 mm wide, and with 2 rails of
    5 mm 2 mm away 100 mm high. The fail panel is 2 x 2: 42 x 56 mm, under 70 x 70 mm, and has no mark."""
    py = kikit_python()
    if py is None:
        pytest.skip("no Python here imports KiKit")
    proc = subprocess.run(
        [sys.executable, str(CLI), "--json", "export", str(BOARDS / name), "--out", str(tmp_path)],
        capture_output=True,
        text=True,
        check=False,
        env={**os.environ, "KIKIT_PYTHON": py},
    )
    result = json.loads(proc.stdout)[0]
    lines = result["details"]["failures"]
    assert [re.search(r"assembly (\w+):", line).group(1) for line in lines] == found, lines
    assert proc.returncode == bool(found), result
    if found:
        assert lines[0].startswith("marks-panel.kicad_pcb: assembly marks: the front of the panel holds")
        assert "the panel is 42 x 56 mm, under 70 x 70 mm" in lines[1]


def test_next_answers_each_line_and_a_new_statement_makes_the_gates_run_again(tmp_path):
    for name in FIXTURES:
        for line in gate(BOARDS / name)["failures"]:
            do, read = guide.hint("drc", line)
            if line.startswith("assembly not judged"):
                assert do.startswith("Write the fact the line asks for in mechanical.json"), line
            else:
                assert "mechanical.json states who assembles" in do and "fabrication" in read, line
    folder = copy(tmp_path)
    project = type("P", (), {"dir": folder})
    assert folder / "mechanical.json" in guide.inputs_of(project)
    assert folder / "mechanical.json" in mechfile.files(folder)  # the key of `check`'s DRC stage holds it


def test_every_limit_names_a_document_of_the_reference_index():
    data = json.loads(fiducials.PACK.read_text(encoding="utf-8"))
    index = json.loads((ROOT / "rules" / "references" / "index.json").read_text(encoding="utf-8"))
    says = {d["id"]: {v["says"] for v in d.get("values", [])} for d in index["documents"]}
    urls = {d["id"]: (d.get("url"), d.get("read")) for d in index["documents"]}
    for key, doc in data["documents"].items():
        assert urls[key] == (doc["url"], doc["read"])
    count = 0
    for service in data["assemblers"].values():
        groups = [service.get(k, {}) for k in ("marks", "board", "panel")]
        limits = [v for g in groups for v in g.values()] + [service.get("assembler_adds")]
        for limit in filter(None, limits):
            assert limit["says"] in says[limit["document"]], limit
            count += 1
    assert count > 40
