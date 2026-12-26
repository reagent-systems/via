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
        self.during = None  # what happens while the design step runs: a person saves a file
        self.opens: list[Path] = []  # the files the design step reads outside the project's folder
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
            for path in self.opens:
                path.read_text(encoding="utf-8")
            if self.during:
                self.during()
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


def test_check_routes_with_the_router_it_is_given_and_auto_by_default(bench):
    """M369: a plain `check` routed with FreeRouting alone and wrote its route, 7 connections open, over a
    board Tracewright had routed. Its router is auto when none is named, as `design --route`'s."""
    step, seen = bench.cli.cmd_design, []

    def design_step(args):
        seen.append(args.router)
        return step(args)

    bench.cli.cmd_design = design_step
    bench.check()
    bench.check("--router", "freerouting")
    assert seen == ["auto", "freerouting"]


def test_a_route_design_did_not_keep_fails_the_route_stage_with_both_counts(bench, capsys):
    """M369: design --route kept the board before a route that left more open; the route stage fails,
    names both counts and the route's board, and says which router ran."""
    bench.design_code = 1
    route = {"segments": 2, "vias": 0, "unrouted": None, "unconnected": 7, "open_nets": []}
    route |= {"chosen": "FreeRouting 1.9.0, named by --router freerouting"}
    route["worse"] = {
        "before": 0,
        "after": 7,
        "board": "b.kicad_pcb",
        "attempt": "build/route/rejected/b.kicad_pcb",
    }
    bench.design_summary = {"route": route, "red": ["the route left 7 unconnected where the board held 0"]}
    code, rows = bench.rows(capsys, "--router", "freerouting")
    assert code == 1 and rows["route"]["status"] == "fail"
    assert rows["route"]["summary"] == (
        "not kept: it left 7 unconnected where the board held 0 (router: FreeRouting 1.9.0, named by "
        "--router freerouting)"
    )
    assert rows["route"]["problems"] == ["the route's board: build/route/rejected/b.kicad_pcb"]


def test_another_router_or_another_version_of_it_routes_again(bench, monkeypatch):
    """The route's record is of 1 router at 1 version: a route kept for FreeRouting is not the record
    of a route by Tracewright, nor of another Tracewright."""
    tw = bench.cli.routers().BOARD_ROUTERS["tracewright"]
    monkeypatch.setattr(type(tw), "version", lambda self: "0.1.1")
    bench.check("--router", "tracewright")
    bench.check("--router", "tracewright")
    assert "design" not in bench.calls
    bench.check()
    assert "design" in bench.calls
    bench.check("--router", "tracewright")
    assert "design" in bench.calls
    monkeypatch.setattr(type(tw), "version", lambda self: "0.1.2")
    bench.check("--router", "tracewright")
    assert "design" in bench.calls
    key = quickloop.router_key(bench.cli, "auto")
    assert key.startswith("router freerouting ") and key.endswith(" tracewright 0.1.2")


def test_a_board_routers_own_rule_break_fails_the_route_stage(bench, capsys):
    """design --route's `router rule:` lines make the run red; the route stage fails on them too, and
    says which router ran and why `auto` took it."""
    bench.design_code = 1
    route = {"segments": 40, "vias": 3, "unrouted": 0, "unconnected": 0, "open_nets": []}
    route |= {"router": "tracewright", "auto": "Tracewright 0.1.1: a dense board"}
    route["rule_breaks"] = [
        {"kind": "clearance", "count": 2, "rule": "netclass Power", "nets": ["VBAT"], "file_rule": False}
    ]
    bench.design_summary = {"route": route, "red": ["2 DRC error(s) of the router's copper"]}
    code, rows = bench.rows(capsys, "--router", "auto")
    assert code == 1 and rows["route"]["status"] == "fail"
    assert rows["route"]["problems"] == [
        "router rule: tracewright's copper breaks clearance 2 time(s) (netclass Power)"
    ]
    assert "by tracewright (Tracewright 0.1.1: a dense board)" in rows["route"]["summary"]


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


def save(path: Path, text: str) -> None:
    """A person's save while a step runs: by another process, as an editor is."""
    subprocess.run(
        [sys.executable, "-c", "import sys; open(sys.argv[1], 'w').write(sys.argv[2])", str(path), text],
        check=True,
    )


def test_a_design_file_saved_while_its_step_runs_is_not_recorded_as_the_one_judged(bench, capsys):
    """A route takes 30 to 130 s, and a person edits meanwhile. The stages are of the file the step
    loaded: the record must not pair them with the hash of the file as it is afterwards."""
    bench.during = lambda: save(bench.design, "# a design, a part moved off the board\n")
    code, out = bench.check(capsys=capsys)
    assert code == 0 and bench.calls[0] == "design"
    assert f"check amp: {bench.design} changed while the design step ran" in out
    bench.during = None
    code, rows = bench.rows(capsys)
    assert bench.calls == ["design"] and rows["generate"]["status"] == "pass"
    assert rows[""]["changed_while_running"] == []
    bench.check()
    assert bench.calls == []
    # the same for a file of the folder the design reads, and for a file it reads elsewhere
    (bench.folder / "pins.json").write_text("{}\n", encoding="utf-8")
    bench.check()
    bench.during = lambda: save(bench.folder / "pins.json", '{"a": 1}\n')
    bench.design.write_text("# a design, changed before the run\n", encoding="utf-8")
    _, rows = bench.rows(capsys)
    assert rows[""]["changed_while_running"] == [str(bench.folder / "pins.json")]
    bench.during = None
    bench.check()
    assert bench.calls == ["design"]


def test_a_file_the_design_step_itself_writes_is_no_change_of_a_person(bench, capsys):
    """A design that writes a body or a table of its own into its folder at each run, with other bytes
    each time: the step's own write is no edit, and the next run finds the folder as the step left it."""
    made = bench.folder / "bodies" / "case.txt"
    made.parent.mkdir()
    count = iter(range(100))
    bench.during = lambda: made.write_text(f"written by the design, run {next(count)}\n", encoding="utf-8")
    bench.check()
    _, rows = bench.rows(capsys, "--force")
    assert rows[""]["changed_while_running"] == []
    bench.check()
    assert bench.calls == []


def test_a_file_the_design_step_opens_outside_its_folder_is_in_its_hash(bench, tmp_path, capsys):
    """A table of the project a folder above, a model 2 folders up: the design step reads them, and
    no walk of the project's folder finds them. A change there generates again. (The library's facts
    folder is in SIM's hash too: the engine test on `pass-block-ldo` below holds that one.)"""
    facts = tmp_path / "shared" / "tables" / "regulator.json"
    facts.parent.mkdir(parents=True)
    facts.write_text('{"operating": [1.45, 5.5]}\n', encoding="utf-8")
    bench.opens = [facts]
    bench.check()
    state = json.loads((bench.folder / "build" / "check" / "state.json").read_text(encoding="utf-8"))
    assert state["reads"] == [str(facts)]
    bench.check()
    assert bench.calls == []
    facts.write_text('{"operating": [1.45, 5.0]}\n', encoding="utf-8")
    bench.check()
    assert bench.calls == ["design"]
    facts.unlink()
    bench.opens = []
    bench.check()
    assert bench.calls == ["design"]
    bench.check()
    assert bench.calls == []


def test_a_module_under_vias_own_checkout_is_in_the_hash_and_vias_tools_are_not(tmp_path, monkeypatch):
    """An example's shared module (`examples/ring-mouse/v0.5/ring.py`) and a fixture's block lie under
    Via's checkout. Only tools/ is held by the hash of Via itself."""
    via = tmp_path / "via"
    folder = via / "examples" / "ring" / "motion"
    for path in (
        via / "examples" / "ring" / "ring_shared_of_the_test.py",
        via / "tools" / "tool_of_the_test.py",
    ):
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text("X = 1\n", encoding="utf-8")
        monkeypatch.syspath_prepend(str(path.parent))
        __import__(path.stem)
        monkeypatch.setitem(sys.modules, path.stem, sys.modules[path.stem])
    folder.mkdir()
    found = quickloop.own_modules(types.SimpleNamespace(SRC_DIR=via), folder)
    assert str(via / "examples" / "ring" / "ring_shared_of_the_test.py") in found
    assert not [name for name in found if name.endswith("tool_of_the_test.py")]


def test_sim_runs_again_when_the_parts_file_the_facts_a_pack_or_a_model_a_deck_names_changes(
    bench, tmp_path, capsys
):
    """SIM reads more than sim/: the parts file and the library's facts for a deck's parts on their
    makers' curves, and whatever a deck's text names, wherever it lies. DRC reads the parts file too: a part's
    number says which package drawing its pads are held to (footprint-drawing). ERC's and DRC's checks of
    the pins read the parts file and the facts too, and pins.json, the file the project states its own in.
    The checks of supplies, cells and currents read power.json in both gates (tools/powerfile.py names the
    5)."""
    model = tmp_path / "models" / "scale.lib"
    facts = tmp_path / "library" / "facts" / "caps.json"
    for path, text in ((model, ".param scale=1.0\n"), (facts, '{"parts": []}\n')):
        path.parent.mkdir(parents=True)
        path.write_text(text, encoding="utf-8")
    (bench.folder / "sim" / "gain.cir").write_text(f"* gain\n.include {model}\n", encoding="utf-8")
    (bench.folder / "parts.csv").write_text("Value,Footprint,MPN\n10u,C_0603,CL10A106KP8NNN\n", "utf-8")
    (bench.folder / "packs").mkdir()
    (bench.folder / "packs" / "own.json").write_text('{"pack": "own"}\n', encoding="utf-8")
    (bench.folder / "board-rules.json").write_text('{"pack": "packs/own.json"}\n', encoding="utf-8")
    bench.check()
    bench.check()
    assert bench.calls == []
    for path, text, ran in (
        (model, ".param scale=1.2\n", ["sim"]),
        # ERC's checks and DRC's `decoupling` read the facts, the parts file and what the project states
        (facts, '{"parts": [1]}\n', ["erc", "drc", "sim"]),
        (
            bench.folder / "parts.csv",
            "Value,Footprint,MPN\n10u,C_0603,OTHER-PART\n",
            ["design", "erc", "drc", "sim"],
        ),
        # pins.json holds what the project states for the checks of both gates (tools/pinsfile.py)
        (bench.folder / "pins.json", '{"floating-inputs": {"pins": {}}}\n', ["design", "erc", "drc"]),
        # power.json holds what it states of its supplies, for both gates too (tools/powerfile.py)
        (bench.folder / "power.json", '{"power-sequence": {"sources": {}}}\n', ["design", "erc", "drc"]),
        (bench.folder / "packs" / "own.json", '{"pack": "own", "more": 1}\n', ["design", "drc", "sim"]),
    ):
        path.write_text(text, encoding="utf-8")
        bench.check()
        assert bench.calls == ran, path
        bench.check()
        assert bench.calls == [], path


def test_drc_runs_again_when_facts_that_name_a_shell_or_a_barrier_changes(bench, tmp_path):
    """The DRC gate reads mounting.json, and the facts and the parts file of a project whose facts name a
    connector's metal shell (tools/isolation.py). A README is not its to read: `claims` holds it."""
    facts = tmp_path / "library" / "facts" / "usb.json"
    facts.parent.mkdir(parents=True)
    facts.write_text('{"parts": []}\n', encoding="utf-8")
    parts = bench.folder / "parts.csv"
    parts.write_text("Value,Footprint,MPN\nUSB,USB_A,X1\n", encoding="utf-8")
    bench.check()
    bench.check()
    assert bench.calls == []
    for path, text in (
        (facts, '{"parts": [{"shell": {"pads": ["5"], "page": 2}}]}\n'),
        (facts, '{"parts": [{"shell": {"pads": ["6"], "page": 2}}]}\n'),
        (parts, "Value,Footprint,MPN\nUSB,USB_A,X2\n"),
        (facts, '{"parts": []}\n'),
        (bench.folder / "mounting.json", '{"barriers": {}}\n'),
    ):
        path.write_text(text, encoding="utf-8")
        bench.check()
        assert "drc" in bench.calls, (path, text)
        bench.check()
        assert bench.calls == [], (path, text)
    (bench.folder / "README.md").write_text("The input is isolated.\n", encoding="utf-8")
    bench.check()
    assert "drc" not in bench.calls


@pytest.mark.parametrize(
    "line", ["V1 in 0 DC 5 trnoise(0.5 1n 0 0)", ".include nowhere.lib", "source $d/meas.sp"]
)
def test_a_deck_whose_run_no_hash_can_speak_for_runs_at_every_check(bench, capsys, line):
    (bench.folder / "sim" / "gain.cir").write_text(f"* gain\n{line}\n", encoding="utf-8")
    bench.check()
    for _ in range(2):
        _, rows = bench.rows(capsys)
        assert bench.calls == ["sim"] and rows["sim"]["status"] == "pass"
        assert rows["erc"]["status"] == "unchanged"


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


@needs_engines
def test_a_facts_file_a_block_reads_from_the_library_above_generates_again(tmp_path):
    """`pass-block-ldo` takes its regulator from the facts of the library a folder above, by the block
    module beside it. The regulator's input range is cut to 5 V where the board gives 5.25 V: check
    generates again and fails as `workcenter design` does, where it said SKIPPED-unchanged."""
    boards = tmp_path / "boards"
    shutil.copytree(BOARDS / "pass-block-ldo", boards / "pass-block-ldo")
    shutil.copytree(BOARDS / "library", boards / "library")
    shutil.copy(BOARDS / "block_ldo.py", boards)
    folder = boards / "pass-block-ldo"
    code, first = run_check(folder)
    assert code == 0, first
    code, second = run_check(folder)
    assert code == 0 and {s for name, s in second.items() if name != "place"} == {"unchanged"}, second
    state = json.loads((folder / "build" / "check" / "state.json").read_text(encoding="utf-8"))
    assert str(boards / "block_ldo.py") in state["modules"]
    assert str(boards / "library" / "facts" / "ti-tlv755p.json") in state["reads"]
    for name in ("ti-tlv755p.json", "ti-tlv755p-drv.json"):
        facts = boards / "library" / "facts" / name
        text = facts.read_text(encoding="utf-8")
        assert '"operating": [1.45, 5.5]' in text
        facts.write_text(text.replace('"operating": [1.45, 5.5]', '"operating": [1.45, 5.0]'), "utf-8")
    proc = subprocess.run(
        [sys.executable, str(CLI), "check", str(folder)], capture_output=True, text=True, check=False
    )
    assert proc.returncode == 1 and "generate  FAIL" in proc.stdout, proc.stdout + proc.stderr
    assert "no stocked IC holds the spec" in proc.stdout
    # a change of the block module beside the board generates again too
    for name in ("ti-tlv755p.json", "ti-tlv755p-drv.json"):
        shutil.copy(BOARDS / "library" / "facts" / name, boards / "library" / "facts" / name)
    code, again = run_check(folder)
    assert code == 0 and again["generate"] == "pass", again
    with (boards / "block_ldo.py").open("a", encoding="utf-8") as fh:
        fh.write("# a comment\n")
    code, last = run_check(folder)
    assert code == 0 and last["generate"] == "pass" and last["drc"] == "unchanged", last


@needs_engines
def test_a_changed_row_of_the_parts_file_runs_sim_again(tmp_path):
    """`fail-sim-bias` fails SIM on the maker's curve of the capacitor its parts file names. With the
    row gone the deck passes on the written value; with the row back, SIM runs again and fails."""
    folder = tmp_path / "fail-sim-bias"
    shutil.copytree(BOARDS / "fail-sim-bias", folder)
    (folder / "design.py").unlink()
    listed = (folder / "parts.csv").read_text(encoding="utf-8")
    rows = [row for row in listed.splitlines() if "CL10A106KP8NNN" not in row]
    assert len(rows) == len(listed.splitlines()) - 1
    (folder / "parts.csv").write_text("\n".join(rows) + "\n", encoding="utf-8")
    code, first = run_check(folder)
    assert first["sim"] == "pass", first
    (folder / "parts.csv").write_text(listed, encoding="utf-8")
    code, second = run_check(folder)
    assert code == 1 and second["sim"] == "fail", second
