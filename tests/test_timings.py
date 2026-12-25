"""The timing log (tools/timings.py): 1 line per command, where it goes, the switch that turns it off, the
stages of `gates` and `design`, a log that cannot be written, and `workcenter timings`' summary."""

from __future__ import annotations

import argparse
import importlib.machinery
import json
import os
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

import timings  # noqa: E402

needs_kicad = engine(pytest.mark.skipif(engine_absent("kicad-cli"), reason="kicad-cli is not installed"))


@pytest.fixture
def logging_on(monkeypatch):
    """The session turns the log off (tests/conftest.py); these tests turn it on."""
    monkeypatch.delenv(timings.ENV, raising=False)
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


# ----------------------------------------------------------- where the line goes


def test_the_log_is_in_the_named_projects_build_folder(tmp_path, logging_on):
    folder = board(tmp_path)
    args = argparse.Namespace(command="gates", project=str(folder), out=None)
    assert timings.log_path(args) == folder / "build" / "timings.jsonl"
    # A design file's folder; a firmware folder logs beside the board above it.
    (folder / "design.py").write_text("", encoding="utf-8")
    (folder / "firmware").mkdir()
    design = argparse.Namespace(command="design", design=str(folder / "design.py"), out=None)
    mutate = argparse.Namespace(command="mutate", firmware=str(folder / "firmware"))
    assert timings.log_path(design) == folder / "build" / "timings.jsonl"
    assert timings.log_path(mutate) == folder / "build" / "timings.jsonl"


def test_out_moves_the_log_and_a_command_with_no_folder_logs_nothing(tmp_path, logging_on):
    folder = board(tmp_path)
    out = tmp_path / "o"
    gates = argparse.Namespace(command="gates", project=str(folder), out=str(out))
    design = argparse.Namespace(command="design", design=str(folder / "x.py"), out=str(out))
    assert timings.log_path(gates) == out / "timings.jsonl"
    # `design --out` names the project folder it writes, so its log is in that folder's build/.
    assert timings.log_path(design) == out / "build" / "timings.jsonl"
    assert timings.log_path(argparse.Namespace(command="doctor")) is None
    assert timings.log_path(argparse.Namespace(command="gates", project=str(tmp_path / "none"))) is None


@pytest.mark.parametrize("word", ["off", "0", "no", "false", "OFF"])
def test_the_switch_turns_the_log_off(tmp_path, monkeypatch, word):
    monkeypatch.setenv(timings.ENV, word)
    args = argparse.Namespace(command="gates", project=str(board(tmp_path)))
    assert timings.log_path(args) is None


def test_a_named_file_takes_every_command(tmp_path, monkeypatch):
    named = tmp_path / "all.jsonl"
    monkeypatch.setenv(timings.ENV, str(named))
    assert timings.log_path(argparse.Namespace(command="doctor")) == named


# ----------------------------------------------------------- what the line holds


def test_a_run_writes_its_command_seconds_exit_and_stages(tmp_path, logging_on):
    folder = board(tmp_path)
    args = argparse.Namespace(command="gates", project=str(folder))
    with timings.run(args, ["gates", str(folder)]) as run:
        with timings.stage("erc"):
            pass
        with timings.stage("drc"):
            pass
        run.code = 5
    (line,) = lines(folder / "build" / "timings.jsonl")
    assert line["command"] == "gates"
    assert line["argv"] == ["gates", str(folder)]
    assert line["exit"] == 5
    assert line["seconds"] >= 0
    assert [s["name"] for s in line["stages"]] == ["erc", "drc"]
    assert line["start"][:4].isdigit()


@pytest.mark.parametrize(
    ("raised", "code"),
    [(SystemExit("a refusal"), 1), (SystemExit(3), 3), (SystemExit(None), 0), (RuntimeError("x"), 1)],
)
def test_a_command_that_raises_is_logged_with_pythons_exit_code(tmp_path, logging_on, raised, code):
    folder = board(tmp_path)
    args = argparse.Namespace(command="verify", project=str(folder))
    with pytest.raises(type(raised)):
        with timings.run(args, ["verify", str(folder)]):
            raise raised
    assert lines(folder / "build" / "timings.jsonl")[0]["exit"] == code


def test_a_log_that_cannot_be_written_fails_nothing(tmp_path, logging_on):
    folder = board(tmp_path)
    (folder / "build").write_text("a file where the folder would be\n", encoding="utf-8")
    args = argparse.Namespace(command="gates", project=str(folder))
    with timings.run(args, ["gates"]) as run:
        run.code = 0
    assert (folder / "build").is_file()


def test_lines_append_and_the_timings_command_is_not_logged(tmp_path, logging_on):
    folder = board(tmp_path)
    for cmd in ("gates", "gates", "timings"):
        with timings.run(argparse.Namespace(command=cmd, project=str(folder)), [cmd]) as run:
            run.code = 0
    assert [x["command"] for x in lines(folder / "build" / "timings.jsonl")] == ["gates", "gates"]


# ----------------------------------------------------------- the stages of real commands


def test_gates_logs_each_gate_and_the_ratings_read(tmp_path, logging_on):
    cli = load_cli_module()
    folder = tmp_path / "pass-rc-divider"
    shutil.copytree(BOARDS / "pass-rc-divider", folder)

    def fake(gate):
        return lambda project, out, **kw: cli.Result(gate, "pass", "stand-in", seconds=0.0)

    for gate in ("erc", "drc", "sim", "export"):
        setattr(cli, f"gate_{gate}", fake(gate))
    assert cli.main(["gates", str(folder)]) == 0
    (line,) = lines(folder / "build" / "timings.jsonl")
    assert line["exit"] == 0
    # and the read of the parts' lifecycle, which `gates` judges from the project's files after the ratings
    assert [s["name"] for s in line["stages"]] == ["erc", "drc", "sim", "export", "ratings", "lifecycle"]


@needs_kicad
def test_design_logs_its_load_and_its_write(tmp_path, logging_on):
    # A copy: loading the design file writes its __pycache__ beside it.
    shutil.copytree(BOARDS / "pass-first-design", tmp_path / "src")
    out = tmp_path / "made"
    proc = subprocess.run(
        [
            sys.executable,
            str(CLI),
            "design",
            str(tmp_path / "src" / "design.py"),
            "--out",
            str(out),
        ],
        capture_output=True,
        text=True,
        check=False,
        env={k: v for k, v in os.environ.items() if k != timings.ENV},
    )
    (line,) = lines(out / "build" / "timings.jsonl")
    assert line["exit"] == proc.returncode == 0, proc.stdout + proc.stderr
    assert [s["name"] for s in line["stages"]] == ["load", "write"]


def test_the_cli_logs_a_failing_command_with_its_exit_code(tmp_path, logging_on):
    folder = board(tmp_path)
    proc = subprocess.run(
        [sys.executable, str(CLI), "next", str(folder)],
        capture_output=True,
        text=True,
        check=False,
        env={k: v for k, v in os.environ.items() if k != timings.ENV},
    )
    (line,) = lines(folder / "build" / "timings.jsonl")
    assert line["command"] == "next"
    assert line["exit"] == proc.returncode


# ----------------------------------------------------------- the summary


def test_the_summary_totals_each_command_and_stage(tmp_path):
    folder = tmp_path / "v1"
    log = folder / "build" / "timings.jsonl"
    nested = folder / "display" / "build" / "timings.jsonl"
    log.parent.mkdir(parents=True)
    nested.parent.mkdir(parents=True)
    runs = [
        {"command": "gates", "seconds": 10, "exit": 0, "stages": [{"name": "drc", "seconds": 4}]},
        {"command": "gates", "seconds": 20, "exit": 1, "stages": [{"name": "drc", "seconds": 6}]},
        {
            "command": "design",
            "seconds": 9,
            "exit": 0,
            "stages": [
                {"name": "route", "seconds": 3},
                {"name": "route", "seconds": 5},
                {"name": "spin display-board-spin-back.gif", "seconds": 1},
            ],
        },
    ]
    log.write_text("".join(json.dumps(r) + "\n" for r in runs[:2]) + "not json\n", encoding="utf-8")
    nested.write_text(json.dumps(runs[2]) + "\n", encoding="utf-8")
    got, bad = timings.read(timings.logs(folder))
    assert (len(got), bad) == (3, 1)
    rows = {(r["command"], r["stage"]): r for r in timings.summary(got)}
    assert rows[("gates", "")] == {
        "command": "gates",
        "stage": "",
        "runs": 2,
        "failed": 1,
        "total": 30.0,
        "mean": 15.0,
        "max": 20.0,
    }
    assert (rows[("gates", "drc")]["total"], rows[("gates", "drc")]["runs"]) == (10.0, 2)
    # 2 route rounds of 1 run: 1 run of the stage, its seconds summed.
    assert (rows[("design", "route")]["runs"], rows[("design", "route")]["total"]) == (1, 8.0)
    proc = subprocess.run(
        [sys.executable, str(CLI), "timings", str(folder)], capture_output=True, text=True, check=False
    )
    assert proc.returncode == 0, proc.stderr
    assert "3 runs, 39.0 s in all, from 2 log(s)" in proc.stdout
    assert "1 line(s) not read" in proc.stdout
    assert any(line.split()[:3] == ["gates", "drc", "2"] for line in proc.stdout.splitlines())
    # 1 column for every stage, however long its name.
    widths = {len(line) for line in proc.stdout.splitlines()[:-1]}
    assert len(widths) == 1, proc.stdout
