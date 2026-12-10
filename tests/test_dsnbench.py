"""Tests for `workcenter bench --contestants`, several routers on 1 DSN per board (tools/dsnbench.py), and
for reading back a session that has no placement block (`Design.merge_ses`).

The routers here are stand-ins (python programs that write a known session); the end-to-end test needs
KiCad's libraries and kicad-cli and skips without them.
"""

from __future__ import annotations

import ast
import hashlib
import json
import shutil
import subprocess
import sys
import uuid
from pathlib import Path

import pytest
from conftest import engine, posix_only

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools"))
import dsnbench  # noqa: E402
import kicadgen  # noqa: E402

CLI = ROOT / "tools" / "workcenter"
LIBS = kicadgen.SYMBOL_DIR / "Device.kicad_sym"
needs_libs = pytest.mark.skipif(not LIBS.is_file(), reason="KiCad symbol libraries are not installed")
needs_kicad = engine(
    pytest.mark.skipif(shutil.which("kicad-cli") is None, reason="kicad-cli is not installed")
)

# A contestant: copies the DSN's hash into a record, writes the session its plan names, then sleeps or
# exits. On SIGTERM it writes the session first, as fastroute and Tracewright do.
STANDIN = """
import hashlib, json, signal, sys, time
from pathlib import Path
args = dict(zip(sys.argv[1::2], sys.argv[2::2]))
plan = json.loads(Path(args["--plan"]).read_text())
dsn = Path(args["-de"]).read_bytes()
with open(plan["record"], "a") as fh:
    fh.write(hashlib.sha256(dsn).hexdigest() + "\\n")
def write(*_):
    if plan.get("ses") is not None:
        Path(args["-do"]).write_text(plan["ses"])
    sys.exit(0)
signal.signal(signal.SIGTERM, write)
if plan.get("sleep"):
    time.sleep(plan["sleep"])
write()
"""


def run_cli(*args: object) -> tuple[int, str]:
    proc = subprocess.run(
        [sys.executable, str(CLI), *map(str, args)], capture_output=True, text=True, check=False
    )
    return proc.returncode, proc.stdout + proc.stderr


def contestants_file(tmp_path: Path, data: object) -> Path:
    path = tmp_path / "contestants.json"
    path.write_text(json.dumps(data) if not isinstance(data, str) else data, encoding="utf-8")
    return path


def test_a_contestants_file_names_each_router_and_its_command(tmp_path):
    data = [
        {"name": "freerouting-1.9.0", "router": "freerouting"},
        {"name": "fastroute", "command": ["fastroute", "-de", "{dsn}", "-do", "{ses}"]},
    ]
    assert dsnbench.read_contestants(contestants_file(tmp_path, data)) == data


@pytest.mark.parametrize(
    "data, said",
    [
        ("[", "is not JSON"),
        ([], "a list of contestants"),
        ([{"name": "a b", "router": "freerouting"}], "a name of letters"),
        ([{"name": "a", "router": "freerouting"}, {"name": "a", "router": "freerouting"}], "named 2 times"),
        ([{"name": "a"}], "give 'router' or 'command'"),
        ([{"name": "a", "router": "freerouting", "command": ["x"]}], "give 'router' or 'command'"),
        ([{"name": "a", "router": "maze"}], "no router 'maze'"),
        ([{"name": "a", "command": "fastroute -de {dsn} -do {ses}"}], "a list of words"),
        ([{"name": "a", "command": ["fastroute", "-de", "{dsn}"]}], "names no {ses}"),
    ],
)
def test_a_contestants_file_that_cannot_be_run_is_refused_with_its_reason(tmp_path, data, said):
    with pytest.raises(ValueError, match=said.replace("(", r"\(").replace("{", r"\{")):
        dsnbench.read_contestants(contestants_file(tmp_path, data))


def test_a_command_gets_the_runs_dsn_session_and_folder(tmp_path):
    c = {"name": "x", "command": ["prog", "-de", "{dsn}", "-do", "{ses}", "--report={dir}/r.json"]}
    cmd = dsnbench.command_of(c, tmp_path / "a.dsn", tmp_path / "a.ses", tmp_path, 60, 1)
    assert cmd == [
        "prog",
        "-de",
        str(tmp_path / "a.dsn"),
        "-do",
        str(tmp_path / "a.ses"),
        f"--report={tmp_path}/r.json",
    ]


def test_a_router_of_via_runs_with_the_command_line_via_gives_it(tmp_path):
    cmd = dsnbench.command_of(
        {"name": "f", "router": "freerouting"}, tmp_path / "a.dsn", tmp_path / "a.ses", tmp_path, 60, 1
    )
    assert cmd[cmd.index("-de") + 1] == str(tmp_path / "a.dsn") and cmd[cmd.index("-do") + 1] == str(
        tmp_path / "a.ses"
    )
    assert "-dct" in cmd and cmd[cmd.index("-mp") + 1] == "60"


@posix_only("the stop is SIGTERM to the process group")
def test_a_router_past_the_limit_is_asked_to_stop_and_its_session_is_kept(tmp_path):
    """fastroute and Tracewright write their best board on SIGTERM; the run says it was stopped."""
    script = tmp_path / "standin.py"
    script.write_text(STANDIN, encoding="utf-8")
    plan = tmp_path / "plan.json"
    plan.write_text(json.dumps({"ses": "(session s)", "sleep": 60, "record": str(tmp_path / "rec")}))
    (tmp_path / "a.dsn").write_text("(pcb a)")
    cmd = [
        sys.executable,
        str(script),
        "-de",
        str(tmp_path / "a.dsn"),
        "-do",
        str(tmp_path / "a.ses"),
        "--plan",
        str(plan),
    ]
    run = dsnbench.run_limited(cmd, tmp_path, tmp_path / "log", 2)
    assert run["stopped"] == "asked to stop at the time limit" and run["exit"] is None, run
    assert run["seconds"] < 30 and (tmp_path / "a.ses").read_text() == "(session s)"
    assert run["peak_mb"] is not None and run["peak_mb"] > 0


def judged(board, router, rep, sha, **kw) -> dict:
    return {
        "board": board,
        "router": router,
        "run": rep,
        "status": "judged",
        "seconds": 2.0 + rep,
        "peak_mb": 40.0,
        "stopped": "",
        "unconnected": 0,
        "drc_errors": 0,
        "error_kinds": {},
        "vias": 3,
        "track_mm": 12.5,
        "session_sha256": sha,
        **kw,
    }


def test_the_table_names_each_run_and_whether_it_repeated_run_1():
    runs = [
        judged("b/v1", "fast", 1, "a" * 64),
        judged("b/v1", "fast", 2, "a" * 64),
        judged("b/v1", "slow", 1, "c" * 64, unconnected=2, drc_errors=1, error_kinds={"clearance": 1}),
        judged("b/v1", "slow", 2, "d" * 64, stopped="asked to stop at the time limit"),
        {"board": "b/v1", "router": "gone", "run": 1, "status": "not run", "why": "no program gone"},
    ]
    text = dsnbench.table(runs)
    assert "| b/v1 | fast | 2 | 4.0 | 40 | 0 | 0 | - | 3 | 12.5 | aaaaaaaaaaaa | yes |" in text
    assert "| b/v1 | slow | 1 | 3.0 | 40 | 2 | 1 | clearance 1 | 3 | 12.5 | cccccccccccc | - |" in text
    slow2 = next(line for line in text.splitlines() if line.startswith("| b/v1 | slow | 2 |"))
    assert "| 4.0 (stopped) |" in slow2 and slow2.endswith("| dddddddddddd | no |")
    assert "| b/v1 | gone | 1 | - | - | not run: no program gone |" in text
    assert "- b/v1: fast run 1, 0 unconnected, 0 DRC errors, 3.0 s" in text


@needs_libs
def test_a_session_without_placement_at_10_times_its_resolution_lands_on_the_board():
    """Tracewright 0.1.1 writes FreeRouting's numbers, 10 times the declared resolution, and no placement
    block. Read at the declared scale its tracks were 10 times too long and off the board; the scale
    that puts every point on the board is taken."""
    d = kicadgen.Design(name="t", namespace=uuid.UUID(int=11), outline=(100.0, 100.0, 112.0, 110.0))
    d.add(
        "R1",
        "Device:R",
        "1k",
        "Resistor_SMD:R_0603_1608Metric",
        sch_at=(50, 50),
        pcb_at=(105, 105),
        nets={"1": "A", "2": "B"},
    )
    ses = """(session t (routes (resolution um 10) (network_out
        (net "/A" (wire (path F.Cu 25000 10932500 -10250000 10767500 -10650000))
                  (via "Via[0-1]_600:300_um" 10800000 -10400000)))))"""
    assert d.merge_ses(ses) == (1, 1)
    assert d.segments[0][1] == pytest.approx((109.325, 102.5)) and d.segments[0][2] == pytest.approx(
        (107.675, 106.5)
    )
    assert d.vias[0][1] == pytest.approx((108.0, 104.0))


@needs_libs
def test_a_session_without_placement_at_its_declared_resolution_is_read_as_declared():
    """Via's stand-in routers write the declared scale (tests/test_routers.py `session`): it stays."""
    d = kicadgen.Design(name="t", namespace=uuid.UUID(int=11), outline=(100.0, 100.0, 112.0, 110.0))
    d.add(
        "R1",
        "Device:R",
        "1k",
        "Resistor_SMD:R_0603_1608Metric",
        sch_at=(50, 50),
        pcb_at=(105, 105),
        nets={"1": "A", "2": "B"},
    )
    wire = "(wire (path F.Cu 2500 1093250 -1025000 1076750 -1065000))"
    ses = f'(session t (routes (resolution um 10) (network_out (net "/A" {wire}))))'
    assert d.merge_ses(ses) == (1, 0)
    assert d.segments[0][1] == pytest.approx((109.325, 102.5))


def test_bench_refuses_contestants_with_router_or_without_a_design(tmp_path):
    path = contestants_file(tmp_path, [{"name": "a", "router": "freerouting"}])
    code, out = run_cli("bench", "--out", tmp_path / "o", "--contestants", path)
    assert code == 1 and "name 1 at least" in out, out
    code, out = run_cli(
        "bench", tmp_path / "d.py", "--out", tmp_path / "o", "--contestants", path, "--router", "freerouting"
    )
    assert code == 1 and "takes no --router" in out, out


@needs_libs
@needs_kicad
@posix_only("the stand-in's stop is SIGTERM")
def test_every_contestant_gets_the_same_dsn_and_each_session_is_judged(tmp_path):
    """2 stand-ins, 2 runs each, on 1 board: each is handed the bytes of the 1 DSN the bench wrote, the
    session of 1 is judged by the DRC (its empty network leaves every connection open), the other wrote
    none and is not judged (exit 2). Run 2 repeats run 1's session."""
    sys.path.insert(0, str(ROOT / "tests"))
    from test_routebench import bus_design

    folder = tmp_path / "bus" / "v1"
    folder.mkdir(parents=True)
    (folder / "design.py").write_text(bus_design(), encoding="utf-8")
    script = tmp_path / "standin.py"
    script.write_text(STANDIN, encoding="utf-8")
    record = tmp_path / "record"
    empty = tmp_path / "empty.json"
    empty.write_text(
        json.dumps({"ses": "(session bus (routes (resolution um 10) (network_out)))", "record": str(record)})
    )
    none = tmp_path / "none.json"
    none.write_text(json.dumps({"ses": None, "record": str(record)}))
    words = [sys.executable, str(script), "-de", "{dsn}", "-do", "{ses}", "--plan"]
    path = contestants_file(
        tmp_path,
        [
            {"name": "empty", "command": [*words, str(empty)]},
            {"name": "none", "command": [*words, str(none)]},
        ],
    )
    out = tmp_path / "bench"
    code, text = run_cli(
        "bench", folder / "design.py", "--out", out, "--contestants", path, "--repeat", 2, "--time-limit", 60
    )
    assert code == 2, text
    dsn = (out / "bus-v1" / "input.dsn").read_bytes()
    assert record.read_text().split() == [hashlib.sha256(dsn).hexdigest()] * 4
    run = json.loads((out / "bus-v1" / "empty" / "1" / "run.json").read_text())
    assert run["status"] == "judged" and run["unconnected"] == 8 and run["vias"] == 0, run
    assert run["dsn_sha256"] == hashlib.sha256(dsn).hexdigest()
    table = (out / "dsnbench.md").read_text()
    assert "| bus/v1 | empty | 2 |" in table and "| yes |" in table
    assert "| bus/v1 | none | 1 |" in table and "no session" in table
    assert "bench bus/v1 none run 1: no session" in text


def test_the_cli_names_the_contestants_option():
    code, out = run_cli("bench", "--help")
    assert code == 0 and "--contestants" in out and "--repeat" in out


def test_dsnbench_imports_only_the_standard_library_and_vias_own_tools():
    tree = ast.parse((ROOT / "tools" / "dsnbench.py").read_text(encoding="utf-8"))
    names = {a.name.split(".")[0] for n in ast.walk(tree) if isinstance(n, ast.Import) for a in n.names}
    names |= {n.module.split(".")[0] for n in ast.walk(tree) if isinstance(n, ast.ImportFrom) and n.module}
    own = {p.stem for p in (ROOT / "tools").glob("*.py")}
    assert names <= set(sys.stdlib_module_names) | {"__future__"} | own, names
