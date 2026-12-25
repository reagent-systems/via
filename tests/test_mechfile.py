"""tools/mechfile.py: mechanical.json, the 1 file a project states its build in, and what the mechanical
checks of the DRC gate share: 1 parse of the board, 1 reading of a part's body, 1 table of documented plugs.

The bodies below are written here. A footprint at (10, 20) turned by 90 degrees has its own point (2, 0) at
(10, 18) on the board: KiCad turns a footprint against the clock on a page whose y grows downward.
"""

from __future__ import annotations

import importlib
import importlib.machinery
import inspect
import json
import sys
import types
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
CLI = ROOT / "tools" / "workcenter"
sys.path.insert(0, str(ROOT / "tools"))

import guide  # noqa: E402
import kicadgen  # noqa: E402
import mechfile  # noqa: E402
import ratings  # noqa: E402


def state(folder: Path, text: str) -> Path:
    (folder / "mechanical.json").write_text(text, encoding="utf-8")
    return folder


# ---------------------------------------------------------------- the file


def test_a_folder_with_no_file_states_nothing(tmp_path):
    assert mechfile.read(tmp_path) == {}
    assert mechfile.section(tmp_path, "part-clearance") is None
    assert mechfile.files(tmp_path) == []


def test_each_check_reads_its_own_part(tmp_path):
    said = {"fiducials-tooling": {"assembler": "pcbway"}, "solderability": {"filled_vias": {"source": "x"}}}
    state(tmp_path, json.dumps(said))
    assert mechfile.read(tmp_path) == said
    assert mechfile.read(tmp_path / "mechanical.json") == said
    assert mechfile.section(tmp_path, "fiducials-tooling") == {"assembler": "pcbway"}
    assert mechfile.section(tmp_path, "edge-hole-parts") is None


@pytest.mark.parametrize(
    ("text", "says"),
    [
        ("{", "mechanical.json: not JSON"),
        ("[]", "mechanical.json: an object is asked"),
        (
            '{"assembler": "pcbway"}',
            "`assembler` is no key here; the keys are part-clearance, connector-access",
        ),
        ('{"polarity-marks": {}}', "`polarity-marks` is no key here"),
        ('{"solderability": {}, "solderability": {}}', "`solderability` stands 2 times"),
        ('{"part-clearance": []}', 'mechanical.json under "part-clearance": an object is asked'),
    ],
)
def test_a_file_no_check_can_read_is_refused_on_1_line(tmp_path, text, says):
    """A statement at the top of the file, where a check's id belongs, is the first thing a reader writes
    wrong: the line names the keys the file takes."""
    with pytest.raises(ratings.Refusal) as refused:
        mechfile.read(state(tmp_path, text))
    assert says in str(refused.value) and "\n" not in str(refused.value)


def test_the_files_a_changed_statement_asks_the_gates_again_for(tmp_path):
    """mechanical.json, panel.json and the assembler's own rules file: `check` runs DRC again when 1 of them
    changes, and `next` asks for the gates again."""
    state(tmp_path, json.dumps({"fiducials-tooling": {"assembler": "house.json"}}))
    assert mechfile.files(tmp_path) == [tmp_path / "mechanical.json"]
    for name in ("panel.json", "house.json"):
        (tmp_path / name).write_text("{}", encoding="utf-8")
    assert mechfile.files(tmp_path) == [tmp_path / n for n in ("mechanical.json", "panel.json", "house.json")]
    assert set(mechfile.files(tmp_path)) <= set(guide.inputs_of(types.SimpleNamespace(dir=tmp_path)))
    state(tmp_path, "{")  # a file that cannot be read is still an input: its change asks for the gates
    assert mechfile.files(tmp_path) == [tmp_path / "mechanical.json", tmp_path / "panel.json"]


# ---------------------------------------------------------------- the checks that read it


def load_cli():
    loader = importlib.machinery.SourceFileLoader("workcenter_cli_mechfile", str(CLI))
    module = types.ModuleType("workcenter_cli_mechfile")
    module.__file__ = str(CLI)
    sys.modules[module.__name__] = module  # dataclasses look the defining module up here
    loader.exec_module(module)
    return module


@pytest.fixture(scope="module")
def cli():
    return load_cli()


def test_each_part_of_the_file_has_a_check_of_the_drc_gate_that_reads_it(cli):
    table = dict(cli.DRC_CHECKS)
    assert set(mechfile.CHECKS.values()) <= set(table)
    for check, module in mechfile.CHECKS.items():
        text = (ROOT / "tools" / f"{module}.py").read_text(encoding="utf-8")
        assert f'ID = "{check}"' in text and "mechfile.section(" in text, module


def test_every_check_of_the_table_answers_the_gate_in_1_form(cli):
    """gate(project, out, strict, cli), and `fab` for a check that holds a fab's published limit."""
    for module, _ in cli.DRC_CHECKS:
        asked = list(inspect.signature(importlib.import_module(module).gate).parameters)
        assert asked[:4] == ["project", "out", "strict", "cli"] and asked[4:] in ([], ["fab"]), (
            module,
            asked,
        )


def mechanical(cli) -> tuple:
    """The 7 mechanical rows of the DRC gate's table. Its other rows are the checks of the layout, which
    have their own tests; 1 of them starts KiCad's pcbnew, and these tests start no engine."""
    modules = {"landpattern", "polarity", *mechfile.CHECKS.values()}
    rows = tuple(row for row in cli.DRC_CHECKS if row[0] in modules)
    assert len(rows) == 7 == len(modules)
    return rows


def test_a_board_that_holds_adds_nothing_and_a_file_that_is_wrong_is_1_failure(cli, tmp_path):
    """A board with an outline and no part: every check runs, none has a word, and each one's own answer
    stands in the gate's details. With a mechanical.json no check can read, the gate fails on its line and
    runs none of them."""
    pcb = tmp_path / "x.kicad_pcb"
    pcb.write_text('(kicad_pcb (gr_rect (start 0 0) (end 20 20) (layer "Edge.Cuts")))', encoding="utf-8")
    project = cli.Project(tmp_path, "x", None, None, pcb)
    found = cli.undeclared_checks(project, tmp_path / "build", True, mechanical(cli))
    assert (found["red"], found["summary"], found["failures"], found["warnings"]) == (False, "", [], [])
    assert list(found["parts"]) == [key for _, key in mechanical(cli)]
    state(tmp_path, '{"assembler": "pcbway"}')
    found = cli.undeclared_checks(project, tmp_path / "build", False, cli.DRC_CHECKS)
    assert found["red"] and found["parts"] == {} and found["summary"] == ", mechanical.json: not read"
    (line,) = found["failures"]
    assert line.startswith("mechanical.json: `assembler` is no key here")
    do, read = guide.hint("drc", line)
    assert do.startswith("Correct mechanical.json as the line says") and "The mechanical checks" in read


def test_a_not_judged_line_counts_in_the_verdicts_warnings(cli, tmp_path):
    """A board with a surface-mount part and no assembler stated: 1 line not judged. Without --strict it
    is a warning, and the verdict's count holds it: GREEN names the warnings beside it."""
    pcb = tmp_path / "x.kicad_pcb"
    part = (
        '(footprint "Resistor_SMD:R_0603_1608Metric" (layer "F.Cu") (at 10 10) '
        '(property "Reference" "R1" (at 0 0) (layer "F.SilkS")) '
        '(pad "1" smd rect (at -0.8 0) (size 0.8 0.9) (layers "F.Cu" "F.Paste" "F.Mask")) '
        '(pad "2" smd rect (at 0.8 0) (size 0.8 0.9) (layers "F.Cu" "F.Paste" "F.Mask")))'
    )
    edge = '(gr_rect (start 0 0) (end 20 20) (layer "Edge.Cuts"))'
    pcb.write_text(f"(kicad_pcb {edge} {part})", encoding="utf-8")
    project = cli.Project(tmp_path, "x", None, None, pcb)
    found = cli.undeclared_checks(project, tmp_path / "build", False, mechanical(cli))
    assert not found["red"] and found["failures"] == []
    (line,) = found["warnings"]
    assert line.startswith("assembly not judged: the front holds 1 surface-mount parts (R1)")
    details = {"counts": {"violations": {"warning": 2}}, "undeclared_warnings": len(found["warnings"])}
    assert cli.warning_count(cli.Result("drc", "pass", "", details)) == 3
    strict = cli.undeclared_checks(project, tmp_path / "build", True, mechanical(cli))
    assert strict["red"] and strict["failures"] == [line] and strict["warnings"] == []


# ---------------------------------------------------------------- what the checks share


def test_the_checks_of_1_run_read_1_parse_of_the_board(tmp_path):
    pcb = tmp_path / "x.kicad_pcb"
    pcb.write_text('(kicad_pcb (version 1) (generator "a"))', encoding="utf-8")
    first = mechfile.board(pcb)
    assert mechfile.board(pcb) is first
    pcb.write_text('(kicad_pcb (version 1) (generator "b"))', encoding="utf-8")  # the same length
    second = mechfile.board(pcb)
    assert second is not first and second[2][1] == "b"
    with pytest.raises(ValueError, match="none.kicad_pcb"):
        mechfile.board(tmp_path / "none.kicad_pcb")


def footprint(*shapes: str, at: str = "10 20 90", layer: str = "F.Cu") -> list:
    pads = " ".join(
        f'(pad "{n}" smd rect (at {x} 0) (size 1 1) (layers "F.Cu"))' for n, x in ((1, -1), (2, 1))
    )
    return kicadgen.parse(f'(footprint "lib:X" (layer "{layer}") (at {at}) {" ".join(shapes)} {pads})')


def box(points: list) -> tuple:
    xs, ys = [round(p[0], 6) for p in points], [round(p[1], 6) for p in points]
    return (min(xs), min(ys), max(xs), max(ys))


def test_a_body_is_the_fab_drawing_then_the_courtyard_then_the_pads():
    fab = '(fp_rect (start -2 -1) (end 2 1) (layer "F.Fab"))'
    court = '(fp_rect (start -3 -2) (end 3 2) (layer "F.CrtYd"))'
    hull, read = mechfile.body(footprint(fab, court))
    assert read == "body" and box(hull) == (9, 18, 11, 22)  # 4 x 2 mm, turned by 90 degrees about (10, 20)
    hull, read = mechfile.body(footprint(court))
    assert read == "courtyard" and box(hull) == (8, 17, 12, 23)
    hull, read = mechfile.body(footprint())
    assert read == "pads" and box(hull) == (9.5, 18.5, 10.5, 21.5)  # 2 pads of 1 mm, 2 mm apart


def test_a_text_and_a_single_line_are_no_body_and_either_faces_drawing_is_one():
    text = '(fp_text user "body" (at 0 5) (layer "F.Fab"))'
    line = '(fp_line (start -9 0) (end 9 0) (layer "F.Fab"))'
    assert mechfile.body(footprint(text, line))[1] == "pads"
    back = '(fp_rect (start -2 -1) (end 2 1) (layer "B.Fab"))'
    hull, read = mechfile.body(footprint(back, at="10 20", layer="B.Cu"))
    assert read == "body" and box(hull) == (8, 19, 12, 21)


def test_a_plug_is_sized_only_where_a_document_gives_it():
    usb = mechfile.plug("Connector_USB:USB_C_Receptacle_GCT_USB4125-xx-x_6P_TopMnt_Horizontal", "")
    assert (usb["family"], usb["width_mm"], usb["gap_mm"], usb["document"]) == (
        "USB Type-C",
        12.85,
        0.45,
        "usb-typec-r2.5",
    )
    ph = mechfile.plug("Connector_JST:JST_PH_S2B-PH-K_1x02_P2.00mm_Horizontal", "")
    assert (ph["family"], ph["length_mm"], ph["document"]) == ("JST PH", 2.0, "jst-ph")
    assert mechfile.plug("lib:Thing", "USB Type-C receptacle")["family"] == "USB Type-C"  # by its description
    assert mechfile.plug("Connector_BarrelJack:BarrelJack_Horizontal", "DC jack") is None
    index = json.loads((ROOT / "rules" / "references" / "index.json").read_text(encoding="utf-8"))
    held = {d["id"] for d in index["documents"]}
    pack = json.loads(mechfile.PLUGS.read_text(encoding="utf-8"))
    assert {p["document"] for p in pack["plugs"]} <= held
