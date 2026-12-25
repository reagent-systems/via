"""What a reviewer and a fab see of a board's holes: the isolation sheets of `render`, the holes table of the
gates report, the hole drawing, and the drill files read back (tools/holesheet.py, tools/fabfiles.py).

The boards are the hole fixtures of tests/boards/holes_board.py: `pass-holes` has H1 isolated and not
plated at (106, 106) and H2 bonded to GND and plated at (134, 124), on 4 layers.
"""

from __future__ import annotations

import json
import re
import shutil
import subprocess
import sys
import types
from pathlib import Path

import pytest
from conftest import engine, engine_absent

ROOT = Path(__file__).resolve().parents[1]
CLI = ROOT / "tools" / "workcenter"
BOARDS = ROOT / "tests" / "boards"
sys.path.insert(0, str(ROOT / "tools"))
import doctools  # noqa: E402
import fabfiles  # noqa: E402
import holes  # noqa: E402
import holesheet  # noqa: E402

needs_kicad = engine(pytest.mark.skipif(engine_absent("kicad-cli"), reason="kicad-cli is not installed"))
needs_rsvg = pytest.mark.skipif(shutil.which("rsvg-convert") is None, reason="rsvg-convert is not installed")
FOUR = ["F.Cu", "In1.Cu", "In2.Cu", "B.Cu"]


def project(board: str) -> types.SimpleNamespace:
    folder = BOARDS / board
    return types.SimpleNamespace(pcb=folder / "holes.kicad_pcb", dir=folder, name="holes")


def facts(board: str = "pass-holes") -> dict:
    return fabfiles.board_facts(project(board).pcb.read_text(encoding="utf-8"))


def drill(plated: bool, *lines: str, layers: int = 4) -> str:
    kind = ("Plated", "PTH") if plated else ("NonPlated", "NPTH")
    return "\n".join(
        ["M48", f"; #@! TF.FileFunction,{kind[0]},1,{layers},{kind[1]}", "METRIC", *lines, "M30", ""]
    )


# What kicad-cli 10.0.8 writes for pass-holes, less its comments.
PINS = ("X114.0Y-115.0", "X118.0Y-106.0", "X122.0Y-124.0", "X126.0Y-115.0")
FILES = {
    "holes-NPTH.drl": drill(False, "T1C3.200", "%", "T1", "X106.0Y-106.0"),
    "holes-PTH.drl": drill(True, "T1C1.000", "T2C3.200", "%", "T1", *PINS, "T2", "X134.0Y-124.0"),
}


# ------------------------------------------------------------------ the drill files


def test_the_drill_files_of_the_board_agree_with_it():
    assert fabfiles.check_drill(FILES, facts()) == []


def test_a_bare_hole_in_the_plated_file_and_a_plated_hole_in_the_other_each_fail():
    swapped = {
        "holes-NPTH.drl": FILES["holes-NPTH.drl"].replace("X106.0Y-106.0", "X134.0Y-124.0"),
        "holes-PTH.drl": FILES["holes-PTH.drl"].replace("X134.0Y-124.0", "X106.0Y-106.0"),
    }
    assert fabfiles.check_drill(swapped, facts()) == [
        "holes-PTH.drl: H1 at (106, 106) is drilled plated; the board says it is not plated",
        "holes-NPTH.drl: H2 at (134, 124) is drilled not plated; the board says it is plated",
    ]
    both = {**FILES, "holes-PTH.drl": FILES["holes-PTH.drl"].replace("T2\n", "T2\nX106.0Y-106.0\n")}
    assert fabfiles.check_drill(both, facts()) == [
        "holes-PTH.drl: H1 at (106, 106) is drilled plated; the board says it is not plated"
    ]


@pytest.mark.parametrize(
    ("old", "new", "said"),
    [
        ("X106.0Y-106.0\n", "", "drill: H1 at (106, 106) is in no drill file; the board drills it 3.2 mm"),
        ("T1C3.200", "T1C3.000", "holes-NPTH.drl: H1 at (106, 106) is 3 mm; the board says 3.2 mm"),
        (
            "X106.0Y-106.0\n",
            "X106.0Y-106.0\nX120.0Y-110.0\n",
            "holes-NPTH.drl: a 3.2 mm hole at (120, 110) is no hole of the board",
        ),
        (
            "X106.0Y-106.0\n",
            "X105.0Y-106.0G85X107.0Y-106.0\n",
            "holes-NPTH.drl: H1 at (106, 106) is 3.2 x 5.2 mm; the board says 3.2 mm",
        ),
        (
            "NonPlated,1,4,NPTH",
            "MixedPlating,1,4",
            "holes-NPTH.drl: it does not say that its holes are plated or that they are not",
        ),
        ("METRIC", "INCH", "holes-NPTH.drl: not in mm"),
        (  # drilled a second time, wider: the board gets the wider hole
            "T1\nX106.0Y-106.0\n",
            "T2C4.000\nT1\nX106.0Y-106.0\nT2\nX106.0Y-106.0\n",
            "holes-NPTH.drl: a 4 mm hole at (106, 106) is no hole of the board",
        ),
    ],
)
def test_a_drill_file_that_is_not_the_board_s_fails_on_1_line(old, new, said):
    text = FILES["holes-NPTH.drl"]
    assert old in text
    assert fabfiles.check_drill({**FILES, "holes-NPTH.drl": text.replace(old, new)}, facts()) == [said]
    assert fabfiles.check_drill({}, facts()) == ["drill: no drill file was written"]


SLOT = """(kicad_pcb (layers (0 "F.Cu" signal) (2 "B.Cu" signal))
  (footprint "Own:Slot" (layer "F.Cu") (at 110 100 90) (property "Reference" "J1")
    (pad "1" thru_hole oval (at 2 0 90) (size 1.2 2.4) (drill oval 0.6 1.8) (layers "*.Cu") (net "GND"))))
"""


def test_a_slot_of_a_turned_footprint_is_held_to_its_ends():
    """The pad stands 2 mm along a footprint turned 90 degrees: at (110, 98). Its angle on the board is 90,
    so its long side, up the pad's own y, lies along the board's x: 0.6 mm to either side."""
    board = fabfiles.board_facts(SLOT)
    [hole] = board["holes"]
    assert hole["at"] == pytest.approx((110.0, 98.0)) and hole["plated"]
    assert (hole["drill"], hole["long"]) == (0.6, 1.2)
    lie = drill(True, "T1C0.600", "%", "T1", "X109.4Y-98.0G85X110.6Y-98.0", layers=2)
    stand = drill(True, "T1C0.600", "%", "T1", "X110.0Y-97.4G85X110.0Y-98.6", layers=2)
    assert fabfiles.check_drill({"PTH.drl": lie}, board) == []
    [line] = fabfiles.check_drill({"PTH.drl": stand}, board)
    assert line.endswith("is 0.6 x 1.8 mm; the board says 0.6 x 1.8 mm and another way round")


# ------------------------------------------------------------------ the hole drawing


def drawn(board: str = "pass-holes") -> tuple[bytes, dict, dict, list]:
    p = project(board)
    entries, _ = holes.read_project(p.dir)
    f = facts(board)
    root = fabfiles.kicadgen().parse(p.pcb.read_text(encoding="utf-8"))
    hits, _ = fabfiles.drill_hits(FILES, f)
    return holesheet.hole_drawing(root, f, entries, p.name), f, entries, hits


def test_the_drawing_marks_each_mounting_hole_as_plated_or_not_and_bonded_or_isolated():
    data, f, entries, hits = drawn()
    assert holesheet.drawing_rows(data) == [
        ["H1", "106.000", "-106.000", "3.2", "NOT PLATED", "M3, ISOLATED: joins no net"],
        ["H2", "134.000", "-124.000", "3.2", "PLATED", "M3, BONDED to GND"],
    ]
    assert holesheet.check_drawing(data, f, entries, hits, "d.pdf") == []
    [row] = holesheet.drawing_rows(drawn("fail-holes-unsaid")[0])
    assert row[-1] == "NOT STATED in mounting.json"


def test_a_drawing_that_says_another_thing_than_the_drill_file_or_mounting_json_fails():
    data, f, entries, hits = drawn()
    lie = data.replace(b"(NOT PLATED)", b"(PLATED)")
    assert holesheet.check_drawing(lie, f, entries, hits, "d.pdf") == [
        "d.pdf: H1 at (106.000, -106.000) is PLATED; the drill files have it NOT PLATED"
    ]
    lie = data.replace(b"BONDED to GND", b"BONDED to VCC")
    [line] = holesheet.check_drawing(lie, f, entries, hits, "d.pdf")
    assert "says 'M3, BONDED to VCC'; mounting.json says 'M3, BONDED to GND'" in line
    lie = data.replace(b"(H2)", b"(H7)")
    assert holesheet.check_drawing(lie, f, entries, hits, "d.pdf") == [
        "d.pdf: H2 at (134.000, -124.000) has no row",
        "d.pdf: H7 at (134.000, -124.000) is no mounting hole of the board",
    ]
    assert "not a PDF" in holesheet.check_drawing(b"", f, entries, hits, "d.pdf")[0]


def test_a_drawing_of_more_holes_than_a_page_holds_goes_on_to_another():
    root = fabfiles.kicadgen().parse(project("pass-holes").pcb.read_text(encoding="utf-8"))
    one = next(h for h in facts()["holes"] if h["ref"] == "H1")
    many = {"holes": [{**one, "ref": f"H{i}", "at": (100.0 + i / 2, 110.0)} for i in range(60)]}
    entries = {"H3": holes.Entry(holes.NONE, why="a peg (steel) \\ 2")}
    data = holesheet.hole_drawing(root, many, entries, "many")
    rows = holesheet.drawing_rows(data)
    assert [r[0] for r in rows] == [f"H{i}" for i in range(60)]
    assert rows[3][-1] == "no fastener: a peg (steel) \\ 2"
    assert data.count(b"/Type /Page ") == 3
    assert holesheet.check_drawing(data, many, entries, [], "d.pdf") == []
    # Each entry of the cross-reference table is the place of its object.
    at = int(data.rsplit(b"startxref\n", 1)[1].split()[0])
    table = data[at:].splitlines()
    assert table[0] == b"xref"
    for number, row in enumerate(table[3 : 3 + int(table[1].split()[1]) - 1], 1):
        assert data[int(row.split()[0]) :].startswith(f"{number} 0 obj".encode())


# ------------------------------------------------------------------ the export gate


def export(folder: Path, out: Path) -> tuple[int, dict]:
    proc = subprocess.run(
        [sys.executable, str(CLI), "--json", "export", str(folder), "--out", str(out)],
        capture_output=True,
        text=True,
        check=False,
    )
    return proc.returncode, json.loads(proc.stdout)[0]


@needs_kicad
def test_export_writes_2_drill_files_and_the_drawing_and_reads_each_back(tmp_path):
    gerbers = tmp_path / "fab" / "gerbers"
    gerbers.mkdir(parents=True)
    (gerbers / "holes.drl").write_text("an earlier run's merged file", encoding="utf-8")
    code, result = export(BOARDS / "pass-holes", tmp_path)
    assert code == 0, result
    assert sorted(p.name for p in gerbers.glob("*.drl")) == ["holes-NPTH.drl", "holes-PTH.drl"]
    drawing = tmp_path / "fab" / "hole-drawing.pdf"
    assert str(drawing) in result["artifacts"] and len(holesheet.drawing_rows(drawing.read_bytes())) == 2
    if shutil.which("pdftotext"):
        said = subprocess.run(
            ["pdftotext", "-layout", drawing, "-"], capture_output=True, text=True, check=True
        )
        assert re.search(r"H1 +106\.000 +-106\.000 +3\.2 +NOT PLATED +M3, ISOLATED", said.stdout)
    code, result = export(BOARDS / "pass-rc-divider", tmp_path / "2")
    assert code == 0 and not (tmp_path / "2" / "fab" / "hole-drawing.pdf").exists(), result


@needs_kicad
def test_export_fails_when_the_drill_file_plates_a_hole_the_board_does_not(tmp_path):
    """The same board exported by a kicad-cli that writes H1 into the plated file."""
    import hostos

    real = hostos.kicad_cli()
    fake = tmp_path / "kicad-cli"
    fake.write_text(
        f"#!{sys.executable}\n"
        "import subprocess, sys\nfrom pathlib import Path\n"
        f"code = subprocess.run([{str(real)!r}, *sys.argv[1:]]).returncode\n"
        "if 'drill' in sys.argv:\n"
        "    out = Path(sys.argv[sys.argv.index('--output') + 1])\n"
        "    bare, plated = out / 'holes-NPTH.drl', out / 'holes-PTH.drl'\n"
        "    bare.write_text(bare.read_text().replace('X106.0Y-106.0\\n', ''))\n"
        "    plated.write_text(plated.read_text().replace('T2\\nX', 'T2\\nX106.0Y-106.0\\nX'))\n"
        "sys.exit(code)\n",
        encoding="utf-8",
    )
    fake.chmod(0o755)
    proc = subprocess.run(
        [sys.executable, str(CLI), "export", str(BOARDS / "pass-holes"), "--out", str(tmp_path / "out")],
        capture_output=True,
        text=True,
        check=False,
        env={**__import__("os").environ, "KICAD_CLI": str(fake)},
    )
    assert proc.returncode == 1, proc.stdout + proc.stderr
    assert "holes-PTH.drl: H1 at (106, 106) is drilled plated; the board says it is not plated" in proc.stdout


# ------------------------------------------------------------------ the isolation sheets


@needs_kicad
def test_a_sheet_shows_each_hole_s_metal_and_room_and_colours_only_short_copper():
    sheets, why = holesheet.isolation(project("pass-holes"))
    assert list(sheets) == FOUR and why == ""
    for layer, svg in sheets.items():
        assert svg.count('class="room"') == 2 and svg.count('class="wall"') == 2, layer
        assert svg.count('class="metal"') == (2 if layer in holes.OUTER else 0), layer
        assert 'class="short"' not in svg and 'class="copper"' in svg, layer
    assert 'r="3.500"' in sheets["F.Cu"]  # the 7 mm washer
    assert re.search(r">H1: 2\.2\d\d / 2\.241<", sheets["F.Cu"])
    # The back is drawn from below: H1, 6 mm from the left edge, stands 6 mm from the right one.
    assert 'cx="106.000"' in sheets["F.Cu"] and 'cx="134.000"' in sheets["B.Cu"]


@needs_kicad
def test_copper_under_the_washer_is_red_on_its_layer_alone():
    sheets, _ = holesheet.isolation(project("fail-holes-washer"))
    assert 'class="short"' in sheets["F.Cu"] and holesheet.SHORT in sheets["F.Cu"]
    assert ">H1: 0.251 / 2.241 SHORT<" in sheets["F.Cu"]
    assert all('class="short"' not in sheets[ly] for ly in FOUR[1:])
    # The red copper lies between the pour's edge and the washer's room, none of it nearer the wall.
    red = re.findall(r'<path d="([^"]*)" fill-rule="evenodd" class="short"', sheets["F.Cu"])
    far = [
        ((float(x) - 106) ** 2 + (float(y) - 106) ** 2) ** 0.5
        for d in red
        for x, y in re.findall(r"(-?[\d.]+) (-?[\d.]+)", d)
    ]
    assert 1.6 + 0.24 < min(far) and max(far) < 1.6 + 2.25


@needs_kicad
@needs_rsvg
def test_render_draws_a_sheet_for_each_copper_layer(tmp_path):
    args = [sys.executable, str(CLI), "render", "--views", "isolation", "--out", str(tmp_path)]
    proc = subprocess.run([*args, BOARDS / "pass-holes"], capture_output=True, text=True, check=False)
    assert proc.returncode == 0, proc.stdout + proc.stderr
    made = sorted(p.name for p in (tmp_path / "render" / "isolation").iterdir())
    assert made == ["B-Cu.png", "F-Cu.png", "In1-Cu.png", "In2-Cu.png"]
    assert (tmp_path / "render" / "isolation.png").read_bytes()[:4] == b"\x89PNG"
    # A board with no hole to judge has no sheet, and an earlier one is taken away.
    subprocess.run([*args, BOARDS / "pass-rc-divider"], capture_output=True, check=False)
    assert not (tmp_path / "render" / "isolation.png").exists()


def test_pictures_names_the_sheets_of_a_board_with_holes(tmp_path):
    for name, board in (("a", "pass-holes"), ("b", "pass-rc-divider")):
        shutil.copytree(BOARDS / board, tmp_path / name, ignore=shutil.ignore_patterns("build"))
    said = {b["path"]: b.get("isolation") for b in doctools.default_manifest(tmp_path)["boards"]}
    assert said == {"a": "isolation-a.png", "b": None}


# ------------------------------------------------------------------ the gates report


def test_the_gates_report_has_a_table_of_the_holes(tmp_path, monkeypatch):
    monkeypatch.setenv("SOURCE_DATE_EPOCH", "1790000000")
    cli = types.SimpleNamespace(
        gates_verdict=lambda results: ("RED", 1),
        tool_version=lambda *a: "10",
        KICAD_CLI="kicad-cli",
        NGSPICE="ngspice",
        GATE_ORDER=("erc", "drc"),
    )
    layer = {"least": 0.2505, "net": "GND", "what": "the pour", "limit": 2.0508, "why": "", "short": True}
    hole = {
        "ref": "H1",
        "kind": "bare",
        "drill": [3.2, 3.2],
        "says": "M3, washer on the front",
        "mounting": True,
        "layers": {"F.Cu": layer, "B.Cu": {"least": None, "net": "", "limit": 1.7264}},
        "failures": ["hole H1: ..."],
    }
    drc = types.SimpleNamespace(gate="drc", status="fail", summary="1", details={"holes": {"holes": [hole]}})
    where = types.SimpleNamespace(name="b", dir=tmp_path)
    report = tmp_path / "gates.md"
    assert doctools.gates_report(report, where, [drc], cli) == ["gates b", "holes b"]
    text = report.read_text(encoding="utf-8")
    assert "\n## Holes: b\n\n<!-- workcenter holes b -->\n" in text
    row = next(ln for ln in text.splitlines() if ln.startswith("| H1 |"))
    near = "F.Cu: 0.251 (2.051) GND; B.Cu: none near (1.726)"
    assert row == f"| H1 | 3.2, bare | M3, washer on the front | {near} | FAIL |"
    # The holes are gone from the board: the table does not go on saying what they were.
    drc.details = {}
    doctools.gates_report(report, where, [drc], cli)
    text = report.read_text(encoding="utf-8")
    assert "| H1 |" not in text and "No hole to judge." in text
