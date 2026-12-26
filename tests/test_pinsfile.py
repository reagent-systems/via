"""`pins.json` (tools/pinsfile.py): the 1 file a project states in what its schematic cannot say of its pins.

Each of the 7 checks of what nobody declares reads its own part of the file, under its own id. This file
holds the reader: what it refuses, that 1 statement of a pull serves the 2 checks that ask for it, and
that the checks of 1 gate run share 1 export of the schematic. What each check makes of its own part is in
that check's tests.
"""

from __future__ import annotations

import importlib.machinery
import importlib.util
import json
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools"))
import guide  # noqa: E402
import pinsfile  # noqa: E402
import ratings  # noqa: E402

CLI = ROOT / "tools" / "workcenter"


def write(folder: Path, said: object) -> Path:
    path = folder / "pins.json"
    path.write_text(said if isinstance(said, str) else json.dumps(said), encoding="utf-8")
    return path


def test_every_check_of_the_file_is_a_module_of_the_gates_tables():
    """The ids of the file are 7 of the checks ERC and DRC run, each by its module (tools/workcenter): the
    2 tables also hold the checks of the layout and the mechanical ones, which read other files."""
    loader = importlib.machinery.SourceFileLoader("workcenter_cli_pinsfile", str(CLI))
    cli = importlib.util.module_from_spec(importlib.util.spec_from_loader(loader.name, loader))
    sys.modules[loader.name] = cli  # its dataclasses look their module up
    loader.exec_module(cli)
    run = [module for module, _ in (*cli.ERC_CHECKS, *cli.DRC_CHECKS)]
    assert len(run) == len(set(run)) and len(pinsfile.CHECKS) == 7
    assert sorted(set(pinsfile.CHECKS.values()) & set(run)) == sorted(pinsfile.CHECKS.values())
    for check, module in pinsfile.CHECKS.items():
        assert (ROOT / "tools" / f"{module}.py").is_file(), check


def test_no_file_states_nothing_and_a_part_is_read_by_its_checks_id(tmp_path):
    assert pinsfile.read(tmp_path) == {} and pinsfile.section(tmp_path, "decoupling") is None
    assert pinsfile.refused(tmp_path) is None
    path = write(tmp_path, {"bus-addresses": {"parts": {}}})
    for where in (tmp_path, path):  # the folder or the file
        assert pinsfile.section(where, "bus-addresses") == {"parts": {}}
        assert pinsfile.section(where, "logic-levels") is None
    assert pinsfile.label("bus-addresses") == 'pins.json under "bus-addresses"'


@pytest.mark.parametrize(
    "said, says",
    [
        ("{", "pins.json"),
        ('{"decoupling": {}, "decoupling": {}}', "`decoupling` stands 2 times"),
        ({"buses": {}}, "`buses` is no key here"),
        ({"pins": {"U1.1": {}}}, "`pins` is no key here"),
        ({"debug-access": []}, 'pins.json under "debug-access": an object is asked'),
        ([], "an object is asked"),
    ],
)
def test_a_file_no_check_can_read_its_part_of_is_refused_on_1_line(tmp_path, said, says):
    """A part under a name no check reads would be a statement nobody holds the board to."""
    write(tmp_path, said)
    with pytest.raises(ratings.Refusal, match=says):
        pinsfile.read(tmp_path)
    line = pinsfile.refused(tmp_path)
    assert line and says in line and "\n" not in line


def test_the_refusal_has_its_step(tmp_path):
    for gate in ("erc", "drc"):
        do, read = guide.hint(gate, "pins.json: `buses` is no key here; the keys are decoupling, ...")
        assert do.startswith("Correct pins.json at the place the line names") and "board-gates" in read


def test_a_pull_inside_a_part_is_1_statement_for_the_2_checks_that_ask(tmp_path):
    opened = {"open": "high", "document": "D", "where": "page 3"}
    held = {"held": "down", "part": "X", "source": "D", "page": 4}
    write(
        tmp_path,
        {
            "power-up-state": {"pins": {"U3.EN": opened, "U4.1": {"level": "low", "why": "w"}}},
            "floating-inputs": {"pins": {"U5.2": held, "U6.2": held | {"held": "floats"}}},
        },
    )
    # a wanted level and a pin that floats are no pull
    assert pinsfile.pulls(tmp_path) == {"U3.EN": "high", "U5.2": "low"}


def test_2_statements_of_1_pin_that_disagree_are_no_pull_for_the_other_check(tmp_path):
    opened = {"open": "high", "document": "D", "where": "page 3"}
    held = {"held": "down", "part": "X", "source": "D", "page": 4}
    write(
        tmp_path, {"power-up-state": {"pins": {"U3.3": opened}}, "floating-inputs": {"pins": {"U3.3": held}}}
    )
    assert pinsfile.pulls(tmp_path) == {}
    write(
        tmp_path,
        {
            "power-up-state": {"pins": {"U3.3": opened}},
            "floating-inputs": {"pins": {"U3.3": held | {"held": "up"}}},
        },
    )
    assert pinsfile.pulls(tmp_path) == {"U3.3": "high"}
    write(tmp_path, {"nobody": {}})  # a file that is refused states nothing
    assert pinsfile.pulls(tmp_path) == {}


def project_of(folder: Path, sheets: dict[str, str]) -> SimpleNamespace:
    for name, text in sheets.items():
        (folder / name).write_text(text, encoding="utf-8")
    return SimpleNamespace(dir=folder, sch=folder / "board.kicad_sch")


def test_the_checks_of_1_run_read_1_export_of_the_schematic(tmp_path):
    """The first asker's folder takes the file; the same sheets, byte for byte, are exported 1 time."""
    calls = []

    def export(project, folder):
        calls.append(folder)
        return f"<export n='{len(calls)}'/>", ""

    cli = SimpleNamespace(schematic_netlist=export)
    project = project_of(tmp_path, {"board.kicad_sch": "(kicad_sch 1)", "sub.kicad_sch": "(kicad_sch a)"})
    first = pinsfile.netlist(project, tmp_path / "build" / "erc" / "pins", cli)
    assert pinsfile.netlist(project, tmp_path / "build" / "other", cli) == first
    assert calls == [tmp_path / "build" / "erc" / "pins"] and calls[0].is_dir()
    (tmp_path / "sub.kicad_sch").write_text("(kicad_sch b)", encoding="utf-8")  # a sheet changed
    assert pinsfile.netlist(project, tmp_path / "build" / "erc" / "pins", cli) != first
    assert len(calls) == 2
    # a sheet under build/ is a gate's own copy: it changes nothing
    (tmp_path / "build" / "copy.kicad_sch").write_text("(kicad_sch c)", encoding="utf-8")
    pinsfile.netlist(project, tmp_path / "build" / "erc" / "pins", cli)
    assert len(calls) == 2


def test_a_project_with_no_sheet_to_know_the_export_by_is_exported_each_time(tmp_path):
    calls = []
    cli = SimpleNamespace(schematic_netlist=lambda project, folder: (calls.append(1), ("<export/>", ""))[1])
    project = SimpleNamespace(dir=tmp_path, sch=tmp_path / "board.kicad_sch")
    pinsfile.netlist(project, tmp_path / "out", cli)
    pinsfile.netlist(project, tmp_path / "out", cli)
    assert len(calls) == 2


def test_a_refused_file_is_1_failure_of_the_gate_and_no_check_runs_on_it(tmp_path):
    loader = importlib.machinery.SourceFileLoader("workcenter_cli_pinsfile_gate", str(CLI))
    cli = importlib.util.module_from_spec(importlib.util.spec_from_loader(loader.name, loader))
    sys.modules[loader.name] = cli
    loader.exec_module(cli)
    write(tmp_path, {"signals": {}})
    project = SimpleNamespace(dir=tmp_path, sch=tmp_path / "x.kicad_sch", pcb=None)
    for table in (cli.ERC_CHECKS, cli.DRC_CHECKS):
        found = cli.undeclared_checks(project, tmp_path / "out", False, table)
        assert found["red"] and found["parts"] == {} and found["warnings"] == []
        assert found["summary"] == ", pins.json: not read"
        (line,) = found["failures"]
        assert line.startswith(
            "pins.json: `signals` is no key here; the keys are decoupling, floating-inputs"
        )
