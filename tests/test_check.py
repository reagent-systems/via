"""`workcenter check` (tools/quickloop.py): the fast loop between 2 gate runs. 1 command generates, places,
routes and runs the quick judgments (ERC, DRC with the legend, SIM as written), each stage skipped when
the files it reads are the ones its last pass read. It is no gate: its last line says so, it never
prints a verdict's word, and it leaves build/gates.json alone.

The design step and the gates are stand-ins here: these tests hold what `check` does with their answers.
The 2 engine tests at the end run the real ones on a fixture and skip without them.
"""

from __future__ import annotations

import importlib.machinery
import json
import shutil
import subprocess
import sys
import types
from pathlib import Path

import pytest
from conftest import engine, engine_absent, router_absent

ROOT = Path(__file__).resolve().parents[1]
CLI = ROOT / "tools" / "workcenter"
BOARDS = ROOT / "tests" / "boards"
sys.path.insert(0, str(ROOT / "tools"))

import kicadgen  # noqa: E402
import quickloop  # noqa: E402
import timings  # noqa: E402

needs_engines = engine(
    pytest.mark.skipif(
        engine_absent("kicad-cli")
        or engine_absent("ngspice")
        or bool(router_absent())
        or not (kicadgen.SYMBOL_DIR / "Device.kicad_sym").is_file(),
        reason="kicad-cli, ngspice, FreeRouting or KiCad's libraries are not installed",
    )
)


def load_cli_module():
    loader = importlib.machinery.SourceFileLoader("workcenter_cli", str(CLI))
    module = types.ModuleType("workcenter_cli")
    module.__file__ = str(CLI)
    sys.modules[module.__name__] = module
    loader.exec_module(module)
    return module


class Bench:
    """A project folder with a design file, and stand-ins for the design step and the 3 gates that count
    their calls. `answers` holds what each says next."""

    def __init__(self, tmp_path: Path, monkeypatch):
        self.cli = load_cli_module()
        self.folder = tmp_path / "amp"
        (self.folder / "sim").mkdir(parents=True)
        self.design = self.folder / "design.py"
        self.design.write_text("# a design\n", encoding="utf-8")
        (self.folder / "sim" / "gain.cir").write_text("* gain\n", encoding="utf-8")
        (self.folder / "sim" / "gain.expect.json").write_text("{}\n", encoding="utf-8")
        self.calls: list[str] = []
        self.nominal: list[bool] = []
        self.reuse: list[bool] = []
        self.design_summary: dict = {}
        self.design_code = 0
        self.writes = "1"  # what the design step writes into the board file
        self.answers = {
            "erc": ("pass", "0 errors, 0 warnings", {}),
            "drc": (
                "pass",
                "0 errors, 0 warnings (0 unconnected, 0 parity), legend (least): 0 fail, 0 not judged",
                {"legend": {"red": False, "summary": "legend (least): 0 fail, 0 not judged", "failures": []}},
            ),
            "sim": ("pass", "1 decks, 1 warnings", {"warnings": ["the corners were not run (--nominal)"]}),
        }
        cli = self.cli

        def design_step(args):
            self.calls.append("design")
            self.reuse.append(bool(getattr(args, "reuse", False)))
            assert args.route and args.json and Path(args.design) == self.design
            files = []
            if self.writes is not None:
                for suffix in (".kicad_pro", ".kicad_sch", ".kicad_pcb"):
                    path = self.folder / f"amp{suffix}"
                    path.write_text(f"{suffix} {self.writes}\n", encoding="utf-8")
                    files.append(str(path))
            with timings.stage("load"):
                pass
            with timings.stage("route"):
                pass
            summary = {
                "name": "amp",
                "parts": 12,
                "nets": 9,
                "via_problems": [],
                "part_problems": [],
                "pulls": [],
                "sim_problems": [],
                "route": {"segments": 40, "vias": 3, "unrouted": None, "unconnected": 0, "open_nets": []},
                "files": files,
                "seconds": 0.01,
            }
            summary.update(self.design_summary)
            print(json.dumps(summary))
            return self.design_code

        def gate(name):
            def run(project, out, **kwargs):
                self.calls.append(name)
                if name == "sim":
                    self.nominal.append(kwargs.get("nominal"))
                assert out == self.folder / "build" / "check", out
                status, summary, details = self.answers[name]
                return cli.Result(name, status, summary, dict(details))

            return run

        monkeypatch.setattr(cli, "cmd_design", design_step)
        for name in ("erc", "drc", "sim"):
            monkeypatch.setattr(cli, f"gate_{name}", gate(name))
        monkeypatch.setenv("WORKCENTER_LOCK", "off")

    def check(self, *words: str, capsys=None) -> tuple[int, str]:
        self.calls.clear()
        code = self.cli.main(["check", str(self.folder), *words])
        return code, (capsys.readouterr().out if capsys else "")

    def rows(self, capsys, *words: str) -> tuple[int, dict]:
        capsys.readouterr()  # what earlier runs of the test printed
        code, out = self.check("--json", *words, capsys=capsys)
        data = json.loads(out)
        return code, {row["stage"]: row for row in data["stages"]} | {"": data}


@pytest.fixture
def bench(tmp_path, monkeypatch):
    return Bench(tmp_path, monkeypatch)


# ----------------------------------------------------------- what a run prints


def test_a_first_run_runs_every_stage_and_says_it_is_no_gate(bench, capsys):
    code, out = bench.check(capsys=capsys)
    assert code == 0
    assert sorted(bench.calls) == ["design", "drc", "erc", "sim"] and bench.calls[0] == "design"
    lines = out.splitlines()
    assert lines[0].startswith("check amp")
    stages = [ln.split()[0] for ln in lines[1:-1] if not ln.startswith("    ")]
    assert stages == ["generate", "place", "route", "erc", "drc", "legend", "sim"]
    assert sum(" PASS " in ln for ln in lines) == 6 and " SKIPPED " in lines[2]  # no placement rules
    assert "40 segments, 3 vias, 0 unconnected" in out
    assert lines[-1].startswith("check amp: 0 of 7 stages failed")
    assert "Not a gate" in lines[-1] and "workcenter gates" in lines[-1]


def test_check_never_prints_a_verdicts_word_and_writes_no_gates_report(bench, capsys):
    """GREEN is `gates`' word alone: a summary that carries it is not passed on as one."""
    bench.answers["erc"] = ("pass", "GREEN as grass, 0 errors", {})
    code, out = bench.check(capsys=capsys)
    assert code == 0 and "GREEN" not in out and "RED" not in out
    assert not (bench.folder / "build" / "gates.json").exists()
    assert (bench.folder / "build" / "check" / "state.json").is_file()


def test_sim_runs_as_written_only(bench):
    bench.check()
    assert bench.nominal == [True]


def test_the_design_step_is_asked_to_reuse_a_session_of_the_same_router_input(bench):
    bench.check()
    assert bench.reuse == [True]


# ----------------------------------------------------------- what is skipped


def test_a_second_run_with_nothing_changed_runs_no_stage(bench, capsys):
    bench.check()
    capsys.readouterr()
    code, out = bench.check(capsys=capsys)
    assert code == 0 and bench.calls == []
    assert out.count("SKIPPED-unchanged") == 6
    assert "6 unchanged" in out.splitlines()[-1] and "Not a gate" in out.splitlines()[-1]


def test_a_changed_deck_runs_sim_alone(bench, capsys):
    bench.check()
    (bench.folder / "sim" / "gain.cir").write_text("* gain, changed\n", encoding="utf-8")
    code, rows = bench.rows(capsys)
    assert code == 0 and bench.calls == ["sim"]
    assert rows["sim"]["status"] == "pass" and rows["erc"]["status"] == "unchanged"


def test_a_changed_design_file_generates_again_and_judges_only_what_it_changed(bench, capsys):
    """The design file changed and wrote the same schematic and board: ERC and DRC read what they read."""
    bench.check()
    bench.design.write_text("# a design, a comment more\n", encoding="utf-8")
    _, rows = bench.rows(capsys)
    assert bench.calls == ["design"]
    assert rows["generate"]["status"] == "pass" and rows["drc"]["status"] == "unchanged"
    bench.design.write_text("# a design, a part moved\n", encoding="utf-8")
    bench.writes = "2"
    bench.check()
    assert sorted(bench.calls) == ["design", "drc", "erc", "sim"]


def test_a_board_file_changed_by_hand_is_generated_again(bench):
    bench.check()
    (bench.folder / "amp.kicad_pcb").write_text("edited\n", encoding="utf-8")
    bench.check()
    # The design step wrote the board it wrote before, and DRC has judged those bytes.
    assert bench.calls == ["design"]
    assert (bench.folder / "amp.kicad_pcb").read_text(encoding="utf-8") == ".kicad_pcb 1\n"


def test_a_stage_that_failed_runs_again_though_nothing_changed(bench, capsys):
    bench.answers["erc"] = ("fail", "1 errors, 0 warnings", {})
    assert bench.check()[0] == 1
    code, rows = bench.rows(capsys)
    assert code == 1 and bench.calls == ["erc"]
    assert rows["erc"]["status"] == "fail" and rows["drc"]["status"] == "unchanged"


def test_force_runs_every_stage(bench):
    bench.check()
    bench.check("--force")
    assert sorted(bench.calls) == ["design", "drc", "erc", "sim"]


def test_a_changed_tool_of_via_runs_the_judgments_again(bench, monkeypatch):
    """The record names what judged: a gate's code that changed judges again."""
    bench.check()
    monkeypatch.setattr(quickloop, "via_key", lambda cli: "another build")
    bench.check()
    assert sorted(bench.calls) == ["design", "drc", "erc", "sim"]


def test_a_state_file_that_is_no_record_is_read_as_none(bench):
    bench.check()
    (bench.folder / "build" / "check" / "state.json").write_text("not json", encoding="utf-8")
    assert bench.check()[0] == 0
    assert sorted(bench.calls) == ["design", "drc", "erc", "sim"]


# ----------------------------------------------------------- a failure an agent can act on


def test_a_drc_failure_names_the_rule_the_items_and_the_place(bench, capsys):
    report = {
        "coordinate_units": "mm",
        "violations": [
            {
                "type": "clearance",
                "severity": "error",
                "description": "Clearance violation (netclass 'Default' clearance 0.2000 mm; actual 0.1 mm)",
                "items": [
                    {"description": "Track [VBUS] on F.Cu, length 4.0 mm", "pos": {"x": 102.5, "y": 64.25}},
                    {"description": "Pad 1 [GND] of C4 on F.Cu", "pos": {"x": 103.0, "y": 64.0}},
                ],
            },
            {"type": "silk_overlap", "severity": "warning", "description": "a warning", "items": []},
        ],
        "unconnected_items": [
            {
                "type": "unconnected_items",
                "severity": "error",
                "description": "Missing connection between items",
                "items": [
                    {"description": "Pad 2 [SDA] of R3 on F.Cu", "pos": {"x": 1, "y": 2}},
                    {"description": "Pad 5 [SDA] of U1 on F.Cu", "pos": {"x": 3, "y": 4}},
                ],
            }
        ],
        "schematic_parity": [],
    }

    def drc(project, out, **kwargs):
        bench.calls.append("drc")
        out.mkdir(parents=True, exist_ok=True)
        (out / "drc.json").write_text(json.dumps(report), encoding="utf-8")
        return bench.cli.Result(
            "drc",
            "fail",
            "2 errors, 1 warnings (1 unconnected, 0 parity), legend (least): 1 fail, 0 not judged",
            {
                "failures": ["legend: R7's designator is under C2", "board rules: a gap of 0.1 mm"],
                "legend": {
                    "red": True,
                    "summary": "legend (least): 1 fail, 0 not judged",
                    "failures": ["legend: R7's designator is under C2"],
                },
            },
            [str(out / "drc.json")],
        )

    bench.cli.gate_drc = drc
    code, out = bench.check(capsys=capsys)
    assert code == 1
    lines = out.splitlines()
    at = next(i for i, ln in enumerate(lines) if ln.startswith("drc "))
    assert " FAIL " in lines[at]
    told = lines[at + 1 : at + 4]
    assert told[0].strip() == (
        "- error: clearance: Clearance violation (netclass 'Default' clearance 0.2000 mm; actual 0.1 mm) "
        "at (102.5, 64.25) mm: Track [VBUS] on F.Cu, length 4.0 mm; Pad 1 [GND] of C4 on F.Cu"
    )
    assert "Pad 2 [SDA] of R3" in told[1] and "Pad 5 [SDA] of U1" in told[1]
    assert told[2].strip() == "- board rules: a gap of 0.1 mm"
    assert "a warning" not in out
    legend = next(i for i, ln in enumerate(lines) if ln.startswith("legend "))
    assert " FAIL " in lines[legend] and lines[legend + 1].strip() == "- legend: R7's designator is under C2"
    assert lines[-1].startswith("check amp: 2 of 7 stages failed")


def test_only_the_first_problems_of_a_stage_are_printed_and_the_rest_counted(bench, capsys):
    bench.answers["sim"] = ("fail", "9 failures", {"failures": [f"gain: bound {n}" for n in range(9)]})
    _, out = bench.check(capsys=capsys)
    assert "- gain: bound 4" in out and "- gain: bound 5" not in out
    assert "4 more; the report: " in out and str(bench.folder / "build" / "check") in out


def test_an_open_net_names_its_ends_and_a_cause(bench, capsys):
    bench.design_code = 1
    bench.design_summary = {
        "route": {
            "segments": 38,
            "vias": 3,
            "unrouted": None,
            "unconnected": 1,
            "open_nets": [
                {
                    "net": "SDA",
                    "open": 1,
                    "ends": ["R3.2", "U1.5"],
                    "mm": 7.5,
                    "cause": "a pad walled in by other nets' copper",
                }
            ],
        }
    }
    code, out = bench.check(capsys=capsys)
    assert code == 1
    assert "- open: SDA (1 open, R3.2 to U1.5, 7.5 mm): a pad walled in by other nets' copper" in out
    # The files are written for inspection, so the judgments still run on them.
    assert sorted(bench.calls) == ["design", "drc", "erc", "sim"]


def test_a_route_the_guard_refuses_fails_the_route_stage_with_each_reason(bench, capsys):
    bench.writes = None
    bench.design_code = 1
    why = "2 vias at (115, 108) on net A: the router reads the board and waits; take 1 out"
    bench.design_summary = {"route": {"refused": [why]}, "files": [], "red": ["the route is refused"]}
    code, rows = bench.rows(capsys)
    assert code == 1 and rows["route"]["status"] == "fail"
    assert rows["route"]["problems"] == [f"route refused: {why}"]
    assert "no router started" in rows["route"]["summary"] and "None" not in rows["route"]["summary"]
    # A refused route is no pass: the design step runs again though nothing changed.
    bench.check()
    assert "design" in bench.calls


def test_check_routes_with_the_time_limit_design_route_takes(bench):
    """`design --route` with no --timeout takes the limit for the board's size; check hands it none."""
    step, seen = bench.cli.cmd_design, []

    def design_step(args):
        seen.append(args.timeout)
        return step(args)

    bench.cli.cmd_design = design_step
    bench.check()
    assert seen == [None]


def test_a_placement_rule_not_held_fails_the_place_stage(bench, capsys):
    bench.design_code = 1
    bench.design_summary = {
        "placement": {"placed": 12, "airwire_mm": 80.5, "seconds": 0.4, "problems": ["C1: 9 mm from U1.3"]}
    }
    code, rows = bench.rows(capsys)
    assert code == 1 and rows["place"]["status"] == "fail"
    assert rows["place"]["problems"] == ["C1: 9 mm from U1.3"]
    assert rows["place"]["summary"] == "12 parts by rules, 80.5 mm of airwire"
    assert rows["generate"]["status"] == "pass"


def test_a_design_file_the_generator_refuses_stops_the_run_there(bench, capsys):
    bench.writes = None

    def refused(args):
        bench.calls.append("design")
        print(json.dumps({"design": str(bench.design), "file_problems": ["line 3: namespace is no UUID"]}))
        return 1

    bench.cli.cmd_design = refused
    code, out = bench.check(capsys=capsys)
    assert code == 1 and bench.calls == ["design"]
    assert "- file: line 3: namespace is no UUID" in out
    assert "the design file did not load; nothing is written" in out
    assert out.count("not run: the design file did not load") == 4


def test_a_design_file_python_refuses_is_1_line_with_its_line_number(bench, capsys):
    """An edit that leaves a name undefined: the design step raises, and `check` says where."""

    def broken(args):
        bench.calls.append("design")
        code = compile("x = 1\ny = undefined_name\n", str(bench.design), "exec")
        exec(code, {})

    bench.cli.cmd_design = broken
    code, out = bench.check(capsys=capsys)
    assert code == 1 and bench.calls == ["design"]
    assert "- file: line 2: NameError: name 'undefined_name' is not defined" in out
    assert "Traceback" not in out


def test_modules_a_design_imports_from_a_folder_above_are_in_its_hash(bench, tmp_path, monkeypatch):
    """A project's shared code beside its boards: a change there generates again, and a first run's
    record already holds it, so the second run runs nothing."""
    shared = tmp_path / "shared_code_of_the_boards.py"
    shared.write_text("WIDTH = 1\n", encoding="utf-8")
    monkeypatch.setattr(quickloop, "own_modules", lambda cli, folder: [str(shared)])
    bench.check()
    bench.check()
    assert bench.calls == []
    shared.write_text("WIDTH = 2\n", encoding="utf-8")
    bench.check()
    assert bench.calls == ["design"]


# ----------------------------------------------------------- exit codes


def test_an_absent_engine_is_a_skip_and_exit_code_2(bench, capsys):
    bench.answers["erc"] = ("skip", "engine missing: kicad-cli", {"engine_missing": "kicad-cli"})
    code, out = bench.check(capsys=capsys)
    assert code == 2
    assert "erc       SKIPPED " in out and "engine missing: kicad-cli" in out
    # A skipped stage is no pass: it runs again.
    bench.check()
    assert bench.calls == ["erc"]


def test_an_absent_router_leaves_the_board_and_exits_2(bench, capsys):
    (bench.folder / "amp.kicad_pcb").write_text("routed before\n", encoding="utf-8")
    bench.writes = None
    bench.design_code = 2
    bench.design_summary = {"route": {"skip": "engine missing: freerouting: no jar"}, "files": []}
    code, rows = bench.rows(capsys)
    assert code == 2 and rows["route"]["status"] == "skip"
    assert "engine missing" in rows["route"]["summary"]
    assert (bench.folder / "amp.kicad_pcb").read_text(encoding="utf-8") == "routed before\n"


def test_a_folder_with_no_design_file_and_no_project_is_refused(tmp_path, monkeypatch):
    monkeypatch.setenv("WORKCENTER_LOCK", "off")
    cli = load_cli_module()
    (tmp_path / "empty").mkdir()
    with pytest.raises(SystemExit) as exc:
        cli.main(["check", str(tmp_path / "empty")])
    assert "no design file and no KiCad project" in str(exc.value)


def test_a_project_drawn_by_hand_is_judged_as_it_stands(bench, capsys):
    bench.design.unlink()
    for suffix in (".kicad_pro", ".kicad_sch", ".kicad_pcb"):
        (bench.folder / f"amp{suffix}").write_text("by hand\n", encoding="utf-8")
    code, rows = bench.rows(capsys)
    assert code == 0 and sorted(bench.calls) == ["drc", "erc", "sim"]
    assert rows["generate"]["status"] == "skip" and "no design file" in rows["generate"]["summary"]


def test_the_design_file_itself_names_the_project(bench):
    bench.calls.clear()
    assert bench.cli.main(["check", str(bench.design)]) == 0
    assert "design" in bench.calls


# ----------------------------------------------------------- the files and the log


def test_json_holds_each_stage_and_says_it_is_no_gate(bench, capsys):
    code, rows = bench.rows(capsys)
    data = rows[""]
    assert code == 0 and data["gate"] is False and "workcenter gates" in data["note"]
    assert [r["stage"] for r in data["stages"]] == list(quickloop.STAGES)
    assert all(set(r) >= {"stage", "status", "seconds", "summary", "problems"} for r in data["stages"])


def test_check_writes_its_stages_to_the_timing_log(bench, monkeypatch):
    monkeypatch.delenv(timings.ENV, raising=False)
    bench.check()
    bench.check()
    first, second = [
        json.loads(t)
        for t in (bench.folder / "build" / "timings.jsonl").read_text(encoding="utf-8").splitlines()
    ]
    assert first["command"] == "check" and first["exit"] == 0
    names = [s["name"] for s in first["stages"]]
    assert names == ["hash", "load", "route", "erc", "drc", "sim"]
    assert [s["name"] for s in second["stages"]] == ["hash"]
    assert first["result"] == "0 of 7 stages failed" and "why" not in first


def test_the_timing_log_says_what_check_came_to_and_why(bench, monkeypatch):
    monkeypatch.delenv(timings.ENV, raising=False)
    bench.answers["erc"] = ("fail", "2 errors, 0 warnings", {})
    bench.check()
    line = json.loads((bench.folder / "build" / "timings.jsonl").read_text(encoding="utf-8"))
    assert line["exit"] == 1 and line["result"] == "1 of 7 stages failed"
    assert line["why"] == ["erc: 2 errors, 0 warnings"]


def test_check_takes_the_engine_lock():
    import enginelock

    assert enginelock.LONG["check"] == "always" and enginelock.LONG["finish"] == "always"


# ----------------------------------------------------------- the hash of what a stage reads


def test_a_fingerprint_follows_bytes_and_names_and_not_the_clock(tmp_path):
    a, b = tmp_path / "a.txt", tmp_path / "b.txt"
    a.write_text("one", encoding="utf-8")
    b.write_text("two", encoding="utf-8")
    first = quickloop.fingerprint([a, b])
    a.touch()
    assert quickloop.fingerprint([b, a]) == first
    a.write_text("ONE", encoding="utf-8")
    assert quickloop.fingerprint([a, b]) != first
    assert quickloop.fingerprint([a]) != quickloop.fingerprint([a, tmp_path / "absent"])


def test_the_design_stage_reads_the_folder_but_not_what_the_commands_write(tmp_path):
    folder = tmp_path / "p"
    for name in ("build/x.json", "docs/top.png", "sim/a.cir", "__pycache__/d.pyc", "symbols/u.kicad_sym"):
        (folder / name).parent.mkdir(parents=True, exist_ok=True)
        (folder / name).write_text("x", encoding="utf-8")
    for name in ("design.py", "ratings.json", "p.kicad_pcb", "p.kicad_sch", "fp-lib-table", "CONTENTS.md"):
        (folder / name).write_text("x", encoding="utf-8")
    found = {p.relative_to(folder).as_posix() for p in quickloop.design_inputs(folder)}
    assert found == {"design.py", "ratings.json", "symbols/u.kicad_sym"}


# ----------------------------------------------------------- a session kept for the same input


class Router:
    name, label = "stand-in", "Stand-in"

    def __init__(self, repeatable=True):
        self.runs = 0
        self._repeatable = repeatable

    def absent(self):
        return ""

    def version(self):
        return "stand-in 1"

    def repeatable(self):
        return self._repeatable

    def run(self, dsn, ses, log, passes, threads, timeout, cwd, ignore=(), sized=""):
        self.runs += 1
        ses.write_text(f"session of {dsn.read_text(encoding='utf-8')}", encoding="utf-8")
        log.write_text("routed\n", encoding="utf-8")
        return "routed\n"

    def unrouted(self, text):
        return 0

    def violations(self, text):
        return None


class Drawn:
    """What `kicadgen.route` asks of a design."""

    name = "amp"

    def __init__(self, text="board 1"):
        self.text = text
        self.merged: list[str] = []

    def hand_classes(self):
        return ()

    def route_problems(self):
        return []

    def dsn(self, seed=None):
        return self.text

    def merge_ses(self, text):
        self.merged.append(text)
        return 4, 1

    def bare_connections(self):
        return 0


def test_a_route_with_the_same_input_reuses_its_session_when_asked(tmp_path, monkeypatch):
    router = Router()
    monkeypatch.setattr(kicadgen.routers, "get", lambda name: router)
    folder = tmp_path / "route"
    first = kicadgen.route(Drawn(), folder, reuse=True)
    again = Drawn()
    second = kicadgen.route(again, folder, reuse=True)
    assert router.runs == 1 and first["reused"] is False and second["reused"] is True
    assert second["session"] == first["session"] and second["input"] == first["input"]
    assert again.merged == ["session of board 1"] and second["segments"] == 4
    # Another board is another input: the router runs.
    third = kicadgen.route(Drawn("board 2"), folder, reuse=True)
    assert router.runs == 2 and third["reused"] is False
    # And the first board's session is still kept.
    assert kicadgen.route(Drawn(), folder, reuse=True)["reused"] is True and router.runs == 2


def test_a_route_reuses_nothing_unless_asked_and_nothing_of_a_router_that_does_not_repeat(
    tmp_path, monkeypatch
):
    router = Router()
    monkeypatch.setattr(kicadgen.routers, "get", lambda name: router)
    plain = [kicadgen.route(Drawn(), tmp_path / "a") for _ in range(2)]
    assert router.runs == 2 and all("reused" not in r for r in plain)
    assert not (tmp_path / "a" / "sessions").exists()
    loose = Router(repeatable=False)
    monkeypatch.setattr(kicadgen.routers, "get", lambda name: loose)
    for _ in range(2):
        assert kicadgen.route(Drawn(), tmp_path / "b", reuse=True)["reused"] is False
    assert loose.runs == 2


def test_the_kept_sessions_are_the_newest_few(tmp_path, monkeypatch):
    router = Router()
    monkeypatch.setattr(kicadgen.routers, "get", lambda name: router)
    for n in range(kicadgen.SESSIONS_KEPT + 3):
        kicadgen.route(Drawn(f"board {n}"), tmp_path, reuse=True)
    assert len(list((tmp_path / "sessions").glob("*.ses"))) == kicadgen.SESSIONS_KEPT
    assert len(list((tmp_path / "sessions").glob("*.log"))) == kicadgen.SESSIONS_KEPT


# ----------------------------------------------------------- the real engines


def run_check(folder: Path, *words: str) -> tuple[int, dict]:
    proc = subprocess.run(
        [sys.executable, str(CLI), "check", str(folder), "--json", *words],
        capture_output=True,
        text=True,
        check=False,
        timeout=900,
    )
    assert proc.stdout.lstrip().startswith("{"), proc.stdout + proc.stderr
    data = json.loads(proc.stdout)
    return proc.returncode, {row["stage"]: row["status"] for row in data["stages"]}


@needs_engines
def test_the_first_design_checks_then_skips_then_runs_only_what_a_deck_changes(tmp_path):
    folder = tmp_path / "pass-first-design"
    shutil.copytree(BOARDS / "pass-first-design", folder)
    code, first = run_check(folder)
    assert code == 0, first
    assert first == {
        "generate": "pass",
        "place": "skip",
        "route": "pass",
        "erc": "pass",
        "drc": "pass",
        "legend": "pass",
        "sim": "pass",
    }
    code, second = run_check(folder)
    assert code == 0 and {s for name, s in second.items() if name != "place"} == {"unchanged"}, second
    deck = sorted((folder / "sim").glob("*.cir"))[0]
    deck.write_text(deck.read_text(encoding="utf-8") + "* a comment\n", encoding="utf-8")
    code, third = run_check(folder)
    assert code == 0 and third["sim"] == "pass" and third["drc"] == "unchanged", third
    assert not (folder / "build" / "gates.json").exists()


@needs_engines
def test_a_board_that_fails_drc_fails_check_with_the_place(tmp_path):
    folder = tmp_path / "fail-drc-clearance"
    shutil.copytree(BOARDS / "fail-drc-clearance", folder)
    proc = subprocess.run(
        [sys.executable, str(CLI), "check", str(folder)], capture_output=True, text=True, check=False
    )
    assert proc.returncode == 1, proc.stdout + proc.stderr
    assert "drc       FAIL" in proc.stdout and " mm: " in proc.stdout
    assert proc.stdout.splitlines()[-1].count("Not a gate") == 1 and "GREEN" not in proc.stdout
