"""`workcenter finish` (tools/quickloop.py): what a finished version needs, 1 command. The gates first,
with their report; on GREEN the costs, the pictures, the sources and the verification, the steps of 2
boards at once and the steps of 1 board never; the version's contents last. A step the project is not
set up for is named and fails nothing.

Each step is a `workcenter` command started as a process. Here a stand-in takes its place and records
the command's words and when it ran: these tests hold which commands `finish` starts, in which order,
and what it says of their answers. The last test runs the real commands on a fixture, with kicad-cli
and ngspice, and skips without them.
"""

from __future__ import annotations

import importlib.machinery
import json
import re
import subprocess
import sys
import threading
import time
import types
from pathlib import Path

import pytest
from conftest import engine, engine_absent

ROOT = Path(__file__).resolve().parents[1]
CLI = ROOT / "tools" / "workcenter"
sys.path.insert(0, str(ROOT / "tools"))
sys.path.insert(0, str(ROOT / "tests"))

import quickloop  # noqa: E402
import timings  # noqa: E402
from test_verify import project_with_package  # noqa: E402

GREEN = "PASS   erc  0 errors\nGREEN: {name}  report build/gates.json\n"


def load_cli_module():
    loader = importlib.machinery.SourceFileLoader("workcenter_cli", str(CLI))
    module = types.ModuleType("workcenter_cli")
    module.__file__ = str(CLI)
    sys.modules[module.__name__] = module
    loader.exec_module(module)
    return module


def project(folder: Path, name: str) -> Path:
    folder.mkdir(parents=True, exist_ok=True)
    for suffix in (".kicad_pro", ".kicad_sch", ".kicad_pcb"):
        (folder / f"{name}{suffix}").write_text("x\n", encoding="utf-8")
    return folder


class Bench:
    """A repository with a version folder `v0.3` set up for every step, and the stand-in for the
    commands: `answers` maps a command's name to its exit code and output."""

    def __init__(self, tmp_path: Path, monkeypatch):
        self.cli = load_cli_module()
        self.repo = tmp_path / "board"
        self.version = project(self.repo / "v0.3", "amp")
        (self.version / "pictures.json").write_text("{}\n", encoding="utf-8")
        (self.version / "verification").mkdir()
        (self.repo / "parts" / "version").mkdir(parents=True)
        (self.repo / "parts" / "catalog.csv").write_text("MPN\n", encoding="utf-8")
        (self.repo / "parts" / "version" / "v0.3.csv").write_text("MPN\n", encoding="utf-8")
        (self.repo / "library").mkdir()
        (self.repo / "library" / "sources.csv").write_text("MPN\n", encoding="utf-8")
        self.ran: list[dict] = []
        self.answers: dict[str, tuple[int, str]] = {}
        self.pause = 0.0
        lock = threading.Lock()

        def run_command(cli, words, log):
            start = time.monotonic()
            code, text = self.answers.get(words[0], (0, f"PASS   {words[0]:10} done  [0.1s]\n"))
            if words[0] == "gates" and words[0] not in self.answers:
                text = GREEN.format(name=Path(words[1]).name)
            if words[0] == "gates" and code == 0:
                build = Path(words[1]) / "build"
                build.mkdir(exist_ok=True)
                export = {"gate": "export", "status": "pass", "summary": "14 files", "seconds": 2.5}
                (build / "gates.json").write_text(json.dumps([export]), encoding="utf-8")
            if words[0] != "gates":
                time.sleep(self.pause)
            log.parent.mkdir(parents=True, exist_ok=True)
            log.write_text(text, encoding="utf-8")
            with lock:
                self.ran.append({"words": list(words), "start": start, "end": time.monotonic()})
            return code, text

        monkeypatch.setattr(quickloop, "run_command", run_command)
        monkeypatch.setenv("WORKCENTER_LOCK", "off")

    def finish(self, capsys, *words: str, folder: Path | None = None) -> tuple[int, str]:
        self.ran.clear()
        capsys.readouterr()
        code = self.cli.main(["finish", str(folder or self.version), *words])
        return code, capsys.readouterr().out

    def steps(self, capsys, folder: Path | None = None) -> tuple[int, dict]:
        code, out = self.finish(capsys, "--json", folder=folder)
        data = json.loads(out)
        return code, {s["label"]: s for s in data["steps"]} | {"": data}

    def names(self) -> list[str]:
        return [r["words"][0] for r in self.ran]


@pytest.fixture
def bench(tmp_path, monkeypatch):
    return Bench(tmp_path, monkeypatch)


# ----------------------------------------------------------- which commands, in which order


def test_a_version_set_up_for_everything_runs_every_command(bench, capsys):
    code, out = bench.finish(capsys)
    assert code == 0, out
    v, repo = str(bench.version), str(bench.repo)
    words = {r["words"][0]: r["words"] for r in bench.ran}
    assert words["gates"] == ["gates", v, "--report", str(bench.version / "docs" / "gates.md")]
    assert words["pictures"] == ["pictures", v]
    assert words["costs"] == ["costs", repo]
    assert words["sources"] == [
        "sources",
        v,
        "--parts",
        str(bench.repo / "parts" / "version" / "v0.3.csv"),
        "--parts",
        str(bench.repo / "parts" / "catalog.csv"),
    ]
    assert words["verify"] == ["verify", v, "--strict"]
    assert words["docs"] == ["docs", v]
    assert len(bench.ran) == 6


def test_the_gates_run_first_and_the_contents_last(bench, capsys):
    """`docs` reads the lists `costs` writes and the pictures in docs/: it starts when every other step
    has ended. Nothing starts before the gates have ended."""
    bench.pause = 0.05
    bench.finish(capsys)
    by = {r["words"][0]: r for r in bench.ran}
    middle = [by[n] for n in ("pictures", "costs", "sources", "verify")]
    assert all(r["start"] >= by["gates"]["end"] for r in middle)
    assert all(by["docs"]["start"] >= r["end"] for r in middle)


def overlap(a: dict, b: dict) -> bool:
    return a["start"] < b["end"] and b["start"] < a["end"]


def test_the_steps_of_1_board_never_run_at_once(bench, capsys):
    """Each starts kicad-cli on the board's project: 2 of them at once is not proven safe."""
    bench.pause = 0.05
    bench.finish(capsys)
    assert [r["words"][0] for r in sorted(bench.ran, key=lambda r: r["start"])] == [
        "gates",
        "costs",
        "pictures",
        "sources",
        "verify",
        "docs",
    ]
    ran = sorted(bench.ran, key=lambda r: r["start"])
    assert not any(overlap(a, b) for a, b in zip(ran, ran[1:], strict=False))


def test_the_steps_of_2_boards_run_at_once_and_jobs_1_runs_them_one_by_one(bench, capsys):
    project(bench.version / "display", "display")
    (bench.version / "display" / "verification").mkdir()
    bench.pause = 0.2
    bench.finish(capsys)

    def lanes() -> tuple[list[dict], list[dict]]:
        own = [r for r in bench.ran if r["words"][0] in ("sources", "verify")]
        base = [r for r in own if r["words"][1] == str(bench.version)]
        display = [r for r in own if r["words"][1] == str(bench.version / "display")]
        return base, display

    base, display = lanes()
    assert len(base) == len(display) == 2
    assert not overlap(*base) and not overlap(*display)
    assert any(overlap(a, b) for a in base for b in display)
    # Pictures and costs work on every board: nothing runs beside them.
    for alone in (r for r in bench.ran if r["words"][0] in ("pictures", "costs")):
        assert not any(overlap(alone, r) for r in bench.ran if r is not alone)
    bench.finish(capsys, "--jobs", "1")
    base, display = lanes()
    assert not any(overlap(a, b) for a in base for b in display)


def test_the_boards_of_a_version_share_1_report_and_their_gates_run_one_after_the_other(bench, capsys):
    project(bench.version / "display", "display")
    (bench.version / "display" / "verification").mkdir()
    code, steps = bench.steps(capsys)
    assert code == 0
    gates = [r for r in bench.ran if r["words"][0] == "gates"]
    assert [Path(r["words"][1]).name for r in gates] == ["v0.3", "display"]
    assert {r["words"][3] for r in gates} == {str(bench.version / "docs" / "gates.md")}
    assert gates[1]["start"] >= gates[0]["end"]
    assert {"gates base", "gates display", "verify base", "verify display", "sources display"} <= set(steps)
    assert ["sources", str(bench.version / "display"), "--parts"] == next(
        r["words"][:3] for r in bench.ran if r["words"][:2] == ["sources", str(bench.version / "display")]
    )
    assert bench.names().count("pictures") == 1 and bench.names().count("docs") == 1


# ----------------------------------------------------------- a step that is not set up


def test_a_plain_project_runs_its_gates_and_names_the_rest_not_set_up(tmp_path, monkeypatch, capsys):
    bench = Bench(tmp_path, monkeypatch)
    plain = project(tmp_path / "plain" / "amp", "amp")
    (tmp_path / "plain" / ".git").mkdir()
    code, out = bench.finish(capsys, folder=plain)
    assert code == 0, out
    assert bench.names() == ["gates"]
    for step in ("pictures", "costs", "sources", "verify", "docs"):
        line = next(ln for ln in out.splitlines() if ln.startswith(step))
        assert "NOT SET UP" in line, line
    assert not (plain / "pictures.json").exists()
    assert "1 ran, 0 failed, 5 not set up" in out.splitlines()[-1]
    told = out[out.index("left for a person:") :]
    assert "pictures is not set up: no pictures.json" in told and "verify is not set up" in told


def test_a_project_with_a_parts_file_of_its_own_is_priced_by_procure(tmp_path, monkeypatch, capsys):
    bench = Bench(tmp_path, monkeypatch)
    plain = project(tmp_path / "plain" / "amp", "amp")
    (tmp_path / "plain" / ".git").mkdir()
    (plain / "parts.csv").write_text("MPN\n", encoding="utf-8")
    code, steps = bench.steps(capsys, folder=plain)
    assert code == 0 and ["procure", str(plain)] in [r["words"] for r in bench.ran]
    assert steps["costs"]["status"] == "pass" and steps["docs"]["status"] == "not set up"


# ----------------------------------------------------------- what it says


def test_the_table_names_each_step_its_seconds_and_what_it_said(bench, capsys):
    bench.answers["verify"] = (0, "PASS   verify  12 requirements\nREQUIREMENTS MET (12 of 12 pass): amp\n")
    bench.answers["costs"] = (0, "PASS   costs      1 of 1 boards priced into parts/lists/  [0.4s]\n")
    code, out = bench.finish(capsys)
    lines = out.splitlines()
    assert lines[0] == "finish v0.3" and lines[1].split() == ["step", "status", "seconds", "what"]
    assert [ln.split()[0] for ln in lines[2:9]] == list(quickloop.STEPS)
    table = {ln.split()[0]: ln for ln in lines[2:9]}
    assert "GREEN: v0.3  report build/gates.json" in table["gates"]
    assert "in gates: 14 files" in table["export"] and str(bench.version / "build" / "fab") in table["export"]
    assert table["verify"].endswith("REQUIREMENTS MET (12 of 12 pass): amp")
    assert table["costs"].endswith("1 of 1 boards priced into parts/lists/")
    assert all(" PASS " in ln for ln in table.values())
    assert lines[9] == "left for a person:"
    assert lines[-1].startswith("finish v0.3: 6 ran, 0 failed, 0 not set up, in ")
    assert str(bench.version / "build" / "finish") in lines[-1]


def test_a_person_is_told_what_no_command_does(bench, capsys):
    _, out = bench.finish(capsys)
    told = out[out.index("left for a person:") :]
    assert f"workcenter pictures {bench.version} --frames 4" in told and "P23" in told
    assert "A person places the order" in told and "P14" in told


def test_a_failed_step_fails_the_run_and_names_its_log_and_its_command(bench, capsys):
    bench.answers["verify"] = (1, "FAIL   verify  REQ-3 fails\nREQUIREMENTS NOT MET (11 of 12 pass): amp\n")
    code, out = bench.finish(capsys)
    assert code == 1
    line = next(ln for ln in out.splitlines() if ln.startswith("verify"))
    assert " FAIL " in line and "REQUIREMENTS NOT MET" in line
    log = bench.version / "build" / "finish" / "verify.log"
    assert log.read_text(encoding="utf-8").startswith("FAIL   verify")
    assert f"verify did not pass: read {log}" in out
    assert f"`workcenter verify {bench.version} --strict`" in out
    # The other steps ran all the same: docs too.
    assert "docs" in bench.names() and "6 ran, 1 failed" in out.splitlines()[-1]


def test_gates_that_are_not_green_stop_the_run(bench, capsys):
    bench.answers["gates"] = (1, "FAIL   drc  2 errors\nRED: amp  report build/gates.json\n")
    code, steps = bench.steps(capsys)
    assert code == 1 and bench.names() == ["gates"]
    assert steps["gates"]["status"] == "fail" and steps["gates"]["what"].startswith("RED: amp")
    for step in ("export", "pictures", "costs", "sources", "verify", "docs"):
        assert steps[step]["status"] == "not run"
        assert steps[step]["what"] == "not run: the gates are not GREEN"
    assert steps[""]["left"][0].startswith("Bring the gates to GREEN first: `workcenter next ")


def test_gates_skipped_for_an_absent_engine_are_exit_code_2(bench, capsys):
    bench.answers["gates"] = (
        2,
        "SKIP   erc  engine missing: kicad-cli\nSKIPPED (ERC: engine missing): amp\n",
    )
    code, steps = bench.steps(capsys)
    assert code == 2 and bench.names() == ["gates"]
    assert steps["gates"]["status"] == "skip" and steps["pictures"]["status"] == "not run"


def test_a_folder_that_holds_no_project_is_refused(tmp_path, monkeypatch):
    monkeypatch.setenv("WORKCENTER_LOCK", "off")
    cli = load_cli_module()
    (tmp_path / "empty").mkdir()
    with pytest.raises(SystemExit) as exc:
        cli.main(["finish", str(tmp_path / "empty")])
    assert "holds no KiCad project" in str(exc.value)
    with pytest.raises(SystemExit) as exc:
        cli.main(["finish", str(tmp_path / "absent")])
    assert "is not a folder" in str(exc.value)


# ----------------------------------------------------------- the files and the log


def test_finish_writes_its_record_and_a_log_for_each_step(bench, capsys):
    bench.finish(capsys)
    record = json.loads((bench.version / "build" / "finish.json").read_text(encoding="utf-8"))
    assert [s["step"] for s in record["steps"]] == list(quickloop.STEPS)
    assert record["left"] and record["seconds"] >= 0
    logs = sorted(p.name for p in (bench.version / "build" / "finish").iterdir())
    assert logs == ["costs.log", "docs.log", "gates.log", "pictures.log", "sources.log", "verify.log"]


def test_finish_writes_each_step_to_the_timing_log(bench, capsys, monkeypatch):
    monkeypatch.delenv(timings.ENV, raising=False)
    bench.finish(capsys)
    (line,) = [
        json.loads(t)
        for t in (bench.version / "build" / "timings.jsonl").read_text(encoding="utf-8").splitlines()
    ]
    assert line["command"] == "finish" and line["exit"] == 0
    names = [s["name"] for s in line["stages"]]
    assert names[0] == "gates" and names[-1] == "docs"
    assert sorted(names[1:-1]) == ["costs", "pictures", "sources", "verify"]
    assert line["result"] == "0 of 6 steps failed" and "why" not in line


def test_the_timing_logs_line_says_what_finish_came_to_and_each_step_that_did_not_pass(
    bench, capsys, monkeypatch
):
    monkeypatch.delenv(timings.ENV, raising=False)
    bench.answers["verify"] = (1, "FAIL   verify  REQ-3 fails\nREQUIREMENTS NOT MET (11 of 12 pass): amp\n")
    code, _ = bench.finish(capsys)
    text = (bench.version / "build" / "timings.jsonl").read_text(encoding="utf-8")
    line = json.loads(text.splitlines()[-1])
    assert code == 1 and line["exit"] == 1 and line["result"] == "1 of 6 steps failed"
    assert line["why"] == ["verify: REQUIREMENTS NOT MET (11 of 12 pass): amp"]


def test_a_command_is_started_as_a_process_with_its_output_kept(tmp_path):
    """The real starter, on a command that starts no engine: `workcenter timings`."""
    cli = load_cli_module()
    log = tmp_path / "logs" / "timings.log"
    code, text = quickloop.run_command(cli, ["timings", str(tmp_path)], log)
    assert code == 0 and text.startswith("timings: no runs logged under")
    assert log.read_text(encoding="utf-8") == text


# ----------------------------------------------------------- the real commands


@engine(
    pytest.mark.skipif(
        engine_absent("kicad-cli") or engine_absent("ngspice"), reason="kicad-cli or ngspice is not installed"
    )
)
def test_on_the_real_engines_verify_takes_the_runs_the_gates_of_the_same_finish_kept(tmp_path):
    """`finish` starts `gates` and then `verify --strict` on 1 board, both into its build/: the SIM
    gate keeps each ngspice run there, and the package is judged on those runs, none started again."""
    project = project_with_package(tmp_path)
    # The fixture's second requirement is open, which `--strict` fails: this package holds the first.
    for name in ("requirements/README.md", "traceability.md"):
        path = project / "verification" / name
        kept = [ln for ln in path.read_text(encoding="utf-8").splitlines() if "REQ-OUT-02" not in ln]
        path.write_text("\n".join(kept) + "\n", encoding="utf-8")
    proc = subprocess.run(
        [sys.executable, str(CLI), "finish", str(project), "--json"],
        capture_output=True,
        text=True,
        check=False,
        timeout=600,
    )
    assert proc.stdout.lstrip().startswith("{"), proc.stdout + proc.stderr
    steps = {s["step"]: s for s in json.loads(proc.stdout)["steps"]}
    # The fixture's parts.csv names its header (M387), so `finish` prices it with `procure`, which fails:
    # the file holds no price. Every other step is as before.
    assert proc.returncode == 1, steps
    assert {name: s["status"] for name, s in steps.items()} == {
        "gates": "pass",
        "export": "pass",
        "pictures": "not set up",
        "costs": "fail",
        "sources": "not set up",
        "verify": "pass",
        "docs": "not set up",
    }
    # the fixture's ratings.json (M381): `finish` runs no `ratings`, so its record is the gates' 1 warning
    assert steps["gates"]["what"].startswith("GREEN with 1 warning: rc_divider")
    assert steps["verify"]["what"].startswith("REQUIREMENTS MET (1 of 1 pass)")
    said = (project / "build" / "finish" / "verify.log").read_text(encoding="utf-8")
    taken, of = map(int, re.search(r"ngspice: (\d+) of (\d+) runs taken from an earlier run", said).groups())
    assert taken == of > 10, said
