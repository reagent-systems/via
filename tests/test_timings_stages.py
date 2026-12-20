"""The timing log's stages for the commands that had none (sim, verify, mutate, docs, costs, sources,
ratings, procure), a command started by another logged into the outer command's line, and what a
command came to (`timings.note`), which `workcenter timings --session` reads."""

from __future__ import annotations

import argparse
import importlib.machinery
import json
import os
import shutil
import subprocess
import sys
import time
import types
from pathlib import Path

import pytest
from conftest import engine, engine_absent

ROOT = Path(__file__).resolve().parents[1]
CLI = ROOT / "tools" / "workcenter"
BOARDS = ROOT / "tests" / "boards"
sys.path.insert(0, str(ROOT / "tools"))

import kicadgen  # noqa: E402
import timings  # noqa: E402

needs_ngspice = engine(pytest.mark.skipif(engine_absent("ngspice"), reason="ngspice is not installed"))
# The SIM gate reads the schematic's parts with kicad-cli itself (its thermal check asks every fitted
# part), even where ngspice is a stand-in.
needs_kicad_cli = engine(pytest.mark.skipif(engine_absent("kicad-cli"), reason="kicad-cli is not installed"))
LIBS = kicadgen.SYMBOL_DIR / "Device.kicad_sym"
needs_libs = pytest.mark.skipif(not LIBS.is_file(), reason="KiCad symbol libraries are not installed")


@pytest.fixture
def logging_on(monkeypatch):
    """The session turns the log off (tests/conftest.py); these tests turn it on."""
    monkeypatch.delenv(timings.ENV, raising=False)
    monkeypatch.delenv(timings.INTO, raising=False)
    monkeypatch.setenv("WORKCENTER_LOCK", "off")


def load_cli_module():
    loader = importlib.machinery.SourceFileLoader("workcenter_cli", str(CLI))
    module = types.ModuleType("workcenter_cli")
    module.__file__ = str(CLI)
    sys.modules[module.__name__] = module
    loader.exec_module(module)
    return module


def board(tmp_path: Path, name: str = "b") -> Path:
    folder = tmp_path / name
    folder.mkdir()
    (folder / f"{name}.kicad_pro").write_text("{}\n", encoding="utf-8")
    return folder


def lines(path: Path) -> list[dict]:
    return [json.loads(t) for t in path.read_text(encoding="utf-8").splitlines()]


def names(line: dict) -> list[str]:
    return [s["name"] for s in line["stages"]]


def clean_env() -> dict:
    return {k: v for k, v in os.environ.items() if k not in (timings.ENV, timings.INTO)} | {
        "WORKCENTER_LOCK": "off"
    }


# ----------------------------------------------------------- a lap


def test_a_lap_is_the_time_since_the_last_stage_or_lap(tmp_path, logging_on):
    folder = board(tmp_path)
    args = argparse.Namespace(command="verify", project=str(folder))
    with timings.run(args, ["verify", str(folder)]):
        time.sleep(0.05)
        timings.lap("package")
        with timings.stage("sim"):
            time.sleep(0.05)
        timings.lap("check")
    (line,) = lines(folder / "build" / "timings.jsonl")
    assert names(line) == ["package", "sim", "check"]
    package, sim, check = (s["seconds"] for s in line["stages"])
    assert package >= 0.04 and sim >= 0.04
    # The lap after a stage starts where the stage ended.
    assert check < 0.04


# ----------------------------------------------------------- a command inside another

INNER = (
    "import argparse, sys\n"
    f"sys.path.insert(0, {str(ROOT / 'tools')!r})\n"
    "import timings\n"
    "args = argparse.Namespace(command='gates', project=sys.argv[1])\n"
    "with timings.run(args, ['gates', sys.argv[1]]) as run:\n"
    "    with timings.stage('erc'):\n"
    "        pass\n"
    "    with timings.stage('drc'):\n"
    "        pass\n"
    "    run.code = 5\n"
    "sys.exit(0)\n"
)


def test_a_command_run_inside_another_logs_its_stages_into_the_outer_line(tmp_path, logging_on):
    outer_folder, inner_folder = board(tmp_path, "outer"), board(tmp_path, "inner")
    args = argparse.Namespace(command="mutate", firmware=str(outer_folder))
    with timings.run(args, ["mutate", str(outer_folder)]):
        with timings.stage("build"):
            subprocess.run([sys.executable, "-c", INNER, str(inner_folder)], check=True)
    (line,) = lines(outer_folder / "build" / "timings.jsonl")
    assert names(line) == ["build", "gates", "gates: erc", "gates: drc"]
    # The inner command wrote no line of its own, and the file it wrote into is gone.
    assert not (inner_folder / "build").exists()
    assert timings.INTO not in os.environ


def test_a_command_outside_any_other_logs_its_own_line(tmp_path, logging_on):
    folder = board(tmp_path)
    subprocess.run([sys.executable, "-c", INNER, str(folder)], check=True)
    (line,) = lines(folder / "build" / "timings.jsonl")
    assert line["command"] == "gates" and names(line) == ["erc", "drc"]


def test_an_outer_command_that_logs_nothing_leaves_the_inner_one_its_own_line(tmp_path, logging_on):
    inner_folder = board(tmp_path, "inner")
    args = argparse.Namespace(command="doctor")  # names no folder: no line
    with timings.run(args, ["doctor"]):
        subprocess.run([sys.executable, "-c", INNER, str(inner_folder)], check=True)
    (line,) = lines(inner_folder / "build" / "timings.jsonl")
    assert line["command"] == "gates"


def test_an_inner_line_that_cannot_be_written_fails_nothing(tmp_path, logging_on, monkeypatch):
    folder = board(tmp_path)
    (tmp_path / "a-file").write_text("", encoding="utf-8")
    monkeypatch.setenv(timings.INTO, str(tmp_path / "a-file" / "into.jsonl"))
    proc = subprocess.run([sys.executable, "-c", INNER, str(folder)], check=False)
    assert proc.returncode == 0


def test_the_switch_that_turns_the_log_off_keeps_the_inner_line_out_too(tmp_path, monkeypatch):
    monkeypatch.setenv(timings.ENV, "off")
    monkeypatch.setenv(timings.INTO, str(tmp_path / "into.jsonl"))
    subprocess.run([sys.executable, "-c", INNER, str(board(tmp_path))], check=True)
    assert not (tmp_path / "into.jsonl").exists()


def test_a_test_command_of_mutate_that_runs_workcenter_is_in_mutates_line(tmp_path, logging_on):
    project = board(tmp_path, "proj")
    firmware = project / "firmware"
    firmware.mkdir()
    (firmware / "value.txt").write_text("1\n", encoding="utf-8")
    mutations = tmp_path / "mutations.json"
    test = f'{sys.executable} {CLI} next . >/dev/null 2>&1; test "$(cat value.txt)" = 1'
    mutations.write_text(
        json.dumps(
            {"test": test, "mutations": [{"name": "two", "file": "value.txt", "old": "1", "new": "2"}]}
        ),
        encoding="utf-8",
    )
    proc = subprocess.run(
        [sys.executable, str(CLI), "mutate", str(firmware), "--mutations", str(mutations)],
        capture_output=True,
        text=True,
        check=False,
        env=clean_env(),
    )
    assert proc.returncode == 0, proc.stdout + proc.stderr
    (line,) = lines(project / "build" / "timings.jsonl")
    assert line["command"] == "mutate"
    assert names(line)[0] == "build" and "mutation two" in names(line)
    # `workcenter next`, run by the test command 2 times (unmutated, then the mutation).
    assert names(line).count("next") == 2


# ----------------------------------------------------------- each command's stages


def fake_run(deck: Path, log: Path, home: Path) -> dict:
    return {"exit": 0, "errors": [], "unsound": [], "measures": {"vout": 2.5}, "text": "", "early": []}


@needs_kicad_cli
def test_sim_logs_each_deck_and_each_group_of_its_corners(tmp_path, logging_on, monkeypatch):
    cli = load_cli_module()
    folder = tmp_path / "pass-rc-divider"
    shutil.copytree(BOARDS / "pass-rc-divider", folder)
    monkeypatch.setattr(cli, "ngspice_run", fake_run)
    monkeypatch.setattr(cli, "NGSPICE", sys.executable)
    cli.main(["sim", str(folder)])
    (line,) = lines(folder / "build" / "timings.jsonl")
    assert line["command"] == "sim"
    assert names(line)[0] == "deck rc_divider"
    assert "corners rc_divider first" in names(line)
    assert all(n.startswith(("deck ", "corners ")) for n in names(line))
    # What the gate came to is in the line, for the session view.
    assert line["result"].endswith(" sim")


@needs_ngspice
def test_sim_with_ngspice_logs_the_deck_and_its_corners(tmp_path, logging_on):
    folder = tmp_path / "pass-rc-divider"
    shutil.copytree(BOARDS / "pass-rc-divider", folder)
    proc = subprocess.run(
        [sys.executable, str(CLI), "sim", str(folder)],
        capture_output=True,
        text=True,
        check=False,
        env=clean_env(),
    )
    (line,) = lines(folder / "build" / "timings.jsonl")
    assert line["exit"] == proc.returncode == 0, proc.stdout + proc.stderr
    assert names(line)[0] == "deck rc_divider" and "corners rc_divider first" in names(line)
    assert line["result"] == "PASS sim"


@needs_kicad_cli
def test_gates_holds_the_sim_gates_own_stages_in_its_line(tmp_path, logging_on, monkeypatch):
    cli = load_cli_module()
    folder = tmp_path / "pass-rc-divider"
    shutil.copytree(BOARDS / "pass-rc-divider", folder)
    for gate in ("erc", "drc", "export"):
        monkeypatch.setattr(
            cli, f"gate_{gate}", lambda project, out, gate=gate, **kw: cli.Result(gate, "pass", "stand-in")
        )
    monkeypatch.setattr(cli, "ngspice_run", fake_run)
    monkeypatch.setattr(cli, "NGSPICE", sys.executable)
    cli.main(["gates", str(folder)])
    (line,) = lines(folder / "build" / "timings.jsonl")
    got = names(line)
    # The deck's stage ends inside the gate's, so it is written before it.
    assert got.index("drc") < got.index("deck rc_divider") < got.index("sim")


def test_procure_and_sources_log_the_bom_and_the_rest(tmp_path, logging_on, monkeypatch):
    cli = load_cli_module()
    folder = tmp_path / "pass-rc-divider"
    shutil.copytree(BOARDS / "pass-rc-divider", folder)
    (folder / "parts.csv").write_text(
        "MPN,Value,Footprint,Supplier,SKU,Stock,MOQ,Price breaks,Checked\n", encoding="utf-8"
    )
    monkeypatch.setattr(cli, "schematic_bom", lambda project, bom_csv: ([], ""))
    monkeypatch.setattr(cli, "read_parts", lambda path: [])
    cli.main(["procure", str(folder)])
    (line,) = lines(folder / "build" / "timings.jsonl")
    assert line["command"] == "procure" and names(line) == ["bom", "price"]


def test_ratings_logs_its_netlist_export(tmp_path, logging_on, monkeypatch):
    cli = load_cli_module()
    import ratings

    folder = tmp_path / "pass-ratings-node"
    shutil.copytree(BOARDS / "pass-ratings-node", folder)
    monkeypatch.setattr(ratings, "export_netlist", lambda project, folder, cli: (None, "stand-in"))
    cli.main(["ratings", str(folder)])
    (line,) = lines(folder / "build" / "timings.jsonl")
    assert line["command"] == "ratings" and names(line) == ["netlist"]
    assert line["why"] == ["ratings: kicad-cli wrote no netlist"]


def test_mutate_logs_the_unmutated_build_and_each_mutation(tmp_path, logging_on):
    project = board(tmp_path, "proj")
    firmware = project / "firmware"
    firmware.mkdir()
    (firmware / "value.txt").write_text("1\n", encoding="utf-8")
    mutations = tmp_path / "mutations.json"
    mutations.write_text(
        json.dumps(
            {
                "test": 'test "$(cat value.txt)" = 1',
                "mutations": [
                    {"name": "two", "file": "value.txt", "old": "1", "new": "2"},
                    {"name": "three", "file": "value.txt", "old": "1", "new": "3"},
                ],
            }
        ),
        encoding="utf-8",
    )
    proc = subprocess.run(
        [sys.executable, str(CLI), "mutate", str(firmware), "--mutations", str(mutations), "--jobs", "1"],
        capture_output=True,
        text=True,
        check=False,
        env=clean_env(),
    )
    assert proc.returncode == 0, proc.stdout + proc.stderr
    (line,) = lines(project / "build" / "timings.jsonl")
    assert names(line) == ["build", "mutation two", "mutation three"]


def test_docs_and_costs_name_their_stages():
    """Both need a version folder with a parts library: the stages are held to the source here, and
    run in the projects' own repositories."""
    text = (ROOT / "tools" / "doctools.py").read_text(encoding="utf-8")
    docs = text[text.index("def cmd_docs") : text.index("def cmd_costs")]
    costs = text[text.index("def cmd_costs") : text.index("def gates_report")]
    assert 'timings.lap("read")' in docs and 'timings.lap("write")' in docs
    assert 'timings.stage(f"board {b.id}")' in costs and 'timings.lap("tables")' in costs


def test_verify_names_its_stages():
    text = CLI.read_text(encoding="utf-8")
    verify = text[text.index("def gate_verify") : text.index("def cmd_verify")]
    assert verify.index('timings.lap("package")') < verify.index('timings.stage("sim")')
    assert verify.index('timings.stage("sim")') < verify.index('timings.lap("check")')


# ----------------------------------------------------------- what a command came to


def test_a_note_is_in_the_commands_line(tmp_path, logging_on):
    folder = board(tmp_path)
    args = argparse.Namespace(command="gates", project=str(folder))
    with timings.run(args, ["gates", str(folder)]) as run:
        timings.note(result="RED (DRC)", why=["drc: clearance\n  0.15 mm", "x" * 1000])
        run.code = 1
    (line,) = lines(folder / "build" / "timings.jsonl")
    assert line["result"] == "RED (DRC)"
    assert line["why"][0] == "drc: clearance 0.15 mm" and len(line["why"][1]) == timings.WHY_CHARS


def test_a_run_with_no_note_has_none_and_one_runs_note_is_not_the_nexts(tmp_path, logging_on):
    folder = board(tmp_path)
    args = argparse.Namespace(command="gates", project=str(folder))
    with timings.run(args, ["gates", str(folder)]):
        timings.note(result="GREEN")
    with timings.run(args, ["gates", str(folder)]):
        pass
    first, second = lines(folder / "build" / "timings.jsonl")
    assert first["result"] == "GREEN" and "result" not in second and "why" not in second


def test_a_note_that_cannot_be_kept_fails_nothing():
    class Bad:
        def __str__(self):
            raise RuntimeError("no words")

    timings.note(result=Bad(), why=[Bad()])


def test_gates_notes_its_verdict_and_each_reason(tmp_path, logging_on, monkeypatch):
    cli = load_cli_module()
    folder = tmp_path / "pass-rc-divider"
    shutil.copytree(BOARDS / "pass-rc-divider", folder)
    monkeypatch.setattr(cli, "gate_erc", lambda project, out, **kw: cli.Result("erc", "pass", "stand-in"))
    monkeypatch.setattr(
        cli,
        "gate_drc",
        lambda project, out, **kw: cli.Result(
            "drc",
            "fail",
            "2 violations",
            {"first": [{"severity": "error", "type": "clearance", "description": "0.15 mm, needs 0.2 mm"}]},
        ),
    )
    assert cli.main(["gates", str(folder)]) == 1
    (line,) = lines(folder / "build" / "timings.jsonl")
    assert line["result"].startswith("RED")
    assert line["why"] == ["drc: clearance: 0.15 mm, needs 0.2 mm"]


@needs_libs
def test_design_notes_a_refused_route_with_its_reason(tmp_path, logging_on):
    from test_routers import session, standin

    design = tmp_path / "rows" / "design.py"
    design.parent.mkdir()
    design.write_text(
        "import sys\n"
        f"sys.path.insert(0, {str(ROOT / 'tests')!r})\n"
        "from test_routeguard import two_vias_at_a_point as build\n",
        encoding="utf-8",
    )
    env = {**standin(tmp_path, ses=session(["A"])), "WORKCENTER_LOCK": "off"}
    env.pop(timings.ENV, None)
    env.pop(timings.INTO, None)
    out = tmp_path / "out"
    proc = subprocess.run(
        [sys.executable, str(CLI), "design", str(design), "--route", "--out", str(out)],
        capture_output=True,
        text=True,
        check=False,
        env=env,
    )
    assert proc.returncode == 1, proc.stdout + proc.stderr
    (line,) = lines(out / "build" / "timings.jsonl")
    assert line["result"].endswith("the route is refused")
    assert any(w.startswith("route refused: net /A: 2 vias at (115, 108)") for w in line["why"])
