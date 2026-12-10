"""The session view of the timing log (tools/timings.py, `workcenter timings <folder> --session`): the gaps
between commands, the loops by kind, the failures by reason, the time to the first GREEN, the 5 longest gaps,
and a log that holds lines no session can use."""

from __future__ import annotations

import datetime
import json
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
CLI = ROOT / "tools" / "workcenter"
sys.path.insert(0, str(ROOT / "tools"))

import timings  # noqa: E402

T0 = datetime.datetime(2026, 12, 10, 1, 2, 3, tzinfo=datetime.UTC)


def run(at: float, seconds: float, command: str = "gates", exit: int = 0, **more) -> dict:
    """1 run that starts `at` seconds after T0. `route=True` makes a design run a routed one."""
    argv = [command, "x"]
    if more.pop("route", False):
        argv = ["design", "x/design.py", "--route"]
    start = (T0 + datetime.timedelta(seconds=at)).isoformat(timespec="seconds")
    return {"command": command, "argv": argv, "start": start, "seconds": seconds, "exit": exit, **more}


def write(folder: Path, runs: list[dict], junk: str = "") -> Path:
    log = folder / "build" / "timings.jsonl"
    log.parent.mkdir(parents=True)
    log.write_text("".join(json.dumps(r) + "\n" for r in runs) + junk, encoding="utf-8")
    return log


def a_session() -> list[dict]:
    """14 runs: 2 designs, 5 routed designs of which 4 fail for 1 reason, 4 DRC runs, 3 gates, the last
    GREEN. Each run takes 10 s; the gap after run n is 60 s more than the gap before it."""
    kinds = [
        dict(command="design", exit=1, result="load failed", why=["design.py: U3 has no footprint"]),
        dict(command="design"),
        dict(command="design", route=True, exit=1, result="2 unconnected", why=["2 unconnected"]),
        dict(command="design", route=True, exit=1, result="2 unconnected", why=["2 unconnected"]),
        dict(command="drc", exit=1, result="3 violations", why=["clearance 0.1 mm", "2 unconnected"]),
        dict(command="design", route=True, exit=1, result="2 unconnected", why=["2 unconnected"]),
        dict(command="design", route=True, exit=1, result="2 unconnected", why=["2 unconnected"]),
        dict(command="design", route=True, result="routed"),
        dict(command="drc", exit=1, result="1 violation"),
        dict(command="drc", exit=5),
        dict(command="drc", result="0 violations"),
        dict(command="gates", exit=1, result="RED (DRC)", why=["DRC: 1 violation"]),
        dict(command="gates", exit=1, result="RED (SIM)", why=["SIM: vout 3.41 V above 3.40 V"]),
        dict(command="gates", result="GREEN (0 warnings)"),
    ]
    runs, at = [], 0.0
    for n, kind in enumerate(kinds):
        runs.append(run(at, 10, **kind))
        at += 10 + 60 * (n + 1)
    return runs


# ----------------------------------------------------------- gaps and sessions


def test_a_gap_runs_from_the_end_of_1_run_to_the_start_of_the_next():
    runs = [run(0, 10), run(70, 5), run(100, 20)]
    (session,), unread = timings.sessions(runs, 3600)
    view = timings.session_view(session)
    assert unread == 0
    assert [g["seconds"] for g in view["gaps"]] == [60, 25]
    assert view["agent"] == 85
    assert view["machine"] == 35
    assert view["wall"] == 120
    assert view["runs"] == 3
    assert view["gap_count"] == 2


def test_runs_are_put_in_the_order_of_their_start():
    runs = [run(100, 20), run(0, 10), run(70, 5)]
    (session,), _ = timings.sessions(runs, 3600)
    assert [r["seconds"] for r in session] == [10, 5, 20]
    assert timings.session_view(runs)["agent"] == 85


def test_2_runs_at_once_give_a_gap_of_0_and_never_less():
    # The second run starts inside the first; the third starts 30 s after the first ends.
    runs = [run(0, 100), run(10, 5), run(130, 1)]
    view = timings.session_view(runs)
    assert view["agent"] == 30
    assert [g["seconds"] for g in view["gaps"]] == [30]
    assert view["gap_count"] == 1
    assert view["wall"] == 131


def test_a_gap_longer_than_the_break_starts_a_new_session():
    runs = [run(0, 10), run(70, 10), run(80 + 3601, 10), run(80 + 3601 + 3611, 10)]
    got, _ = timings.sessions(runs, 3600)
    assert [len(s) for s in got] == [2, 1, 1]
    # A gap as long as the break is still work.
    assert [len(s) for s in timings.sessions([run(0, 10), run(3610, 10)], 3600)[0]] == [2]
    assert [len(s) for s in timings.sessions(runs, 2 * 3600)[0]] == [4]
    assert timings.sessions([], 3600) == ([], 0)


def test_the_time_away_is_in_no_sessions_agent_time():
    runs = [run(0, 10), run(70, 10), run(9000, 10), run(9040, 10)]
    views = [timings.session_view(s) for s in timings.sessions(runs, 3600)[0]]
    assert [v["agent"] for v in views] == [60, 30]


# ----------------------------------------------------------- loops and failures


def test_loops_are_counted_by_kind_with_their_failed_runs():
    view = timings.session_view(a_session())
    assert view["loops"] == {
        "design": {"runs": 2, "failed": 1},
        "route": {"runs": 5, "failed": 4},
        "drc": {"runs": 4, "failed": 3},
        "gates": {"runs": 3, "failed": 2},
    }
    assert view["commands"]["design"] == {"runs": 7, "failed": 5, "seconds": 70.0}
    assert view["commands"]["gates"] == {"runs": 3, "failed": 2, "seconds": 30.0}


def test_a_reason_that_comes_n_times_is_1_row_with_the_count_n_and_comes_first():
    failures = timings.session_view(a_session())["failures"]
    assert failures[0] == {"command": "design --route", "reason": "2 unconnected", "count": 4}
    # The same words from another command are another row.
    assert {"command": "drc", "reason": "2 unconnected", "count": 1} in failures
    assert sum(f["count"] for f in failures if f["command"] == "design --route") == 4
    assert [f["count"] for f in failures] == sorted((f["count"] for f in failures), reverse=True)


def test_the_reason_is_each_why_then_the_result_then_the_exit_code():
    failures = timings.session_view(a_session())["failures"]
    rows = {(f["command"], f["reason"]) for f in failures}
    assert ("drc", "clearance 0.1 mm") in rows
    assert ("drc", "1 violation") in rows
    assert ("drc", "exit 5") in rows
    assert ("design", "design.py: U3 has no footprint") in rows
    # A run that passed gives no row, and a reason's digits stay as they are.
    assert not any(reason in ("routed", "0 violations") for _, reason in rows)
    two = [run(0, 1, "drc", 1, why=["2 unconnected"]), run(9, 1, "drc", 1, why=["3 unconnected"])]
    assert len(timings.session_view(two)["failures"]) == 2


def test_a_reason_twice_in_1_run_counts_once():
    runs = [run(0, 1, "drc", 1, why=["a", "a"]), run(5, 1, "drc", 1, why=["a"])]
    assert timings.session_view(runs)["failures"] == [{"command": "drc", "reason": "a", "count": 2}]


# ----------------------------------------------------------- the first GREEN


def test_the_first_green_is_timed_to_the_end_of_its_gates_run():
    runs = a_session()
    view = timings.session_view(runs)
    # 14 runs of 10 s and the 13 gaps before the last: 60 s, 120 s, ... 780 s.
    assert view["first_green"] == {"seconds": 140 + 60 * sum(range(1, 14)), "run": 14, "before": 13}
    # A later GREEN does not move it.
    more = [*runs, run(20000, 10, result="GREEN")]
    assert timings.session_view(more)["first_green"]["run"] == 14


def test_a_session_with_no_green_gates_run_has_no_first_green():
    assert timings.session_view(a_session()[:-1])["first_green"] is None
    # Only `gates` gives a GREEN, and SKIPPED is none.
    runs = [run(0, 1, "drc", result="GREEN"), run(5, 1, result="SKIPPED (no engine)"), run(9, 1)]
    assert timings.session_view(runs)["first_green"] is None


# ----------------------------------------------------------- the longest gaps


def test_the_5_longest_gaps_name_the_command_before_and_after():
    gaps = timings.session_view(a_session())["gaps"]
    assert [g["seconds"] for g in gaps] == [780, 720, 660, 600, 540]
    assert gaps[0]["before"] == "gates"
    assert gaps[0]["before_result"] == "RED (SIM)"
    assert gaps[0]["after"] == "gates"
    assert (gaps[3]["before"], gaps[3]["before_result"], gaps[3]["after"]) == ("drc", None, "drc")
    assert (gaps[4]["before"], gaps[4]["after"]) == ("drc", "drc")
    # The gap starts when the run before it ends: run 13 starts 130 s + 60 s * 78 after T0.
    started = datetime.datetime.fromisoformat(gaps[0]["start"])
    assert started == T0 + datetime.timedelta(seconds=120 + 60 * sum(range(1, 13)) + 10)
    routed = timings.session_view(a_session()[:4])["gaps"]
    assert (routed[0]["before"], routed[0]["after"]) == ("design --route", "design --route")
    assert routed[0]["before_result"] == "2 unconnected"


# ----------------------------------------------------------- lines no session can use


def test_junk_lines_and_a_start_that_is_no_time_are_unread(tmp_path):
    runs = [run(0, 10), run(70, 10)]
    bad_start = [
        {"command": "gates", "seconds": 1, "exit": 0, "start": "yesterday"},
        {"command": "gates", "seconds": 1, "exit": 0},
        {"command": "gates", "seconds": 1, "exit": 0, "start": 7},
    ]
    junk = 'not json\n{"command": "gates"}\n[1, 2]\n"text"\n\n{"seconds": "x", "command": "a"}\n'
    write(tmp_path, [*runs, *bad_start], junk)
    got, bad = timings.read(timings.logs(tmp_path))
    assert bad == 5
    (session,), unread = timings.sessions(got, 3600)
    assert (len(session), unread) == (2, 3)
    report = timings.session_report(got, 3600)
    assert (len(report["sessions"]), report["unread"]) == (1, 3)


def test_a_run_with_odd_fields_never_raises():
    odd = {
        "command": None,
        "argv": "design --route",
        "start": T0.isoformat(),
        "seconds": 1,
        "exit": "1",
        "why": "a string",
        "result": 4,
        "stages": 3,
    }
    naive = {"command": "drc", "start": "2026-12-10T01:05:00", "seconds": 2, "exit": 1, "why": [None, ""]}
    for runs in ([odd], [naive], [odd, run(50, 1)]):
        for session in timings.sessions(runs, 3600)[0]:
            view = timings.session_view(session)
            assert view["runs"] == len(session)
            assert timings.session_lines(view, 1, 1)


# ----------------------------------------------------------- the text view


def test_the_text_view_states_the_session_in_its_lines():
    view = timings.session_view(a_session())
    text = timings.session_lines(view, 1, 1)
    # 140 s of runs and 5460 s of gaps: 1 h 33 min 20 s on the wall.
    assert text[0] == "session 1 of 1: 2026-12-10 01:02 to 02:35, 1 h 33 min"
    assert text[1] == "  machine  2 min 20 s in 14 runs    agent  1 h 31 min in 13 gaps (98%)"
    assert text[2] == (
        "  loops    design 2 (1 failed)   route 5 (4 failed)   drc 4 (3 failed)   gates 3 (2 failed)"
    )
    assert text[3] == "  first GREEN after 1 h 33 min, at run 14"
    assert text[4] == "  failed, by reason:"
    assert text[5] == "      4x design --route: 2 unconnected"
    at = text.index("  longest gaps:")
    assert len(text) == at + 6
    assert text[at + 1].split() == "13 min 00 s after gates (RED (SIM)), before gates 02:22".split()
    assert "after drc, before drc" in text[at + 4]
    assert not any("—" in line for line in text)


def test_the_text_view_says_when_no_gates_run_was_green():
    text = timings.session_lines(timings.session_view(a_session()[:-1]), 2, 3)
    assert text[0].startswith("session 2 of 3: ")
    assert "  no GREEN in this session" in text
    # 1 run: no gap, no failure, and no heading for either.
    alone = timings.session_lines(timings.session_view([run(0, 4.25)]), 1, 1)
    assert alone[1] == "  machine  4.2 s in 1 runs    agent  0 s in 0 gaps (0%)"
    assert not any("failed, by reason" in line or "longest gaps" in line for line in alone)


def test_a_session_that_ends_on_another_day_shows_that_day():
    runs = [run(0, 10), run(3000, 10), run(6000, 10), run(23 * 3600, 10)]
    text = timings.session_lines(timings.session_view(runs), 1, 1)
    assert text[0].startswith("session 1 of 1: 2026-12-10 01:02 to 2026-12-11 00:02, ")


def test_a_span_is_written_in_its_2_largest_units():
    assert timings.span(0) == "0 s"
    assert timings.span(4.25) == "4.2 s"
    assert timings.span(45) == "45 s"
    assert timings.span(842) == "14 min 02 s"
    assert timings.span(3599.6) == "1 h 00 min"
    assert timings.span(9480) == "2 h 38 min"


# ----------------------------------------------------------- the command


def test_the_json_view_holds_the_sessions_the_unread_count_and_the_logs(tmp_path):
    away = [run(40000, 10, "drc", 1, result="1 violation")]
    log = write(tmp_path, [*a_session(), *away], "not json\n")
    proc = subprocess.run(
        [sys.executable, str(CLI), "timings", str(tmp_path), "--session", "--json"],
        capture_output=True,
        text=True,
        check=False,
    )
    assert proc.returncode == 0, proc.stderr
    got = json.loads(proc.stdout)
    assert sorted(got) == ["logs", "sessions", "unread"]
    assert got["logs"] == [str(log)]
    assert got["unread"] == 1
    assert [s["runs"] for s in got["sessions"]] == [14, 1]
    first = got["sessions"][0]
    assert sorted(first) == sorted(
        [
            "start",
            "end",
            "wall",
            "machine",
            "agent",
            "runs",
            "gap_count",
            "commands",
            "loops",
            "failures",
            "first_green",
            "gaps",
        ]
    )
    assert first["start"] == T0.isoformat(timespec="seconds")
    assert first["first_green"]["run"] == 14
    assert got["sessions"][1]["first_green"] is None


def test_the_cli_prints_each_session_of_a_written_log(tmp_path):
    write(tmp_path, [*a_session(), run(40000, 10, "drc", 1, result="1 violation")], "not json\n")
    proc = subprocess.run(
        [sys.executable, str(CLI), "timings", str(tmp_path), "--session"],
        capture_output=True,
        text=True,
        check=False,
    )
    assert proc.returncode == 0, proc.stderr
    out = proc.stdout.splitlines()
    assert out[0] == "session 1 of 2: 2026-12-10 01:02 to 02:35, 1 h 33 min"
    assert "      4x design --route: 2 unconnected" in out
    assert "  first GREEN after 1 h 33 min, at run 14" in out
    assert any(line.startswith("session 2 of 2: 2026-12-10 12:08 to 12:08, 10 s") for line in out)
    assert "  no GREEN in this session" in out
    assert out[-1].startswith("15 runs in 2 sessions, from 1 log(s) under ")
    assert out[-1].endswith("; 1 line(s) not read")
    # A break of 12 hours makes it 1 session.
    one = subprocess.run(
        [sys.executable, str(CLI), "timings", str(tmp_path), "--session", "--break", "720"],
        capture_output=True,
        text=True,
        check=False,
    )
    assert one.stdout.splitlines()[0].startswith("session 1 of 1: ")


def test_the_cli_without_the_flag_prints_the_summary_as_before(tmp_path):
    write(tmp_path, a_session())
    proc = subprocess.run(
        [sys.executable, str(CLI), "timings", str(tmp_path)], capture_output=True, text=True, check=False
    )
    assert proc.returncode == 0, proc.stderr
    assert proc.stdout.splitlines()[0].split()[:3] == ["command", "stage", "runs"]
    assert "session" not in proc.stdout
    assert "14 runs, 140.0 s in all, from 1 log(s)" in proc.stdout


def test_the_cli_says_so_when_a_folder_holds_no_run(tmp_path):
    proc = subprocess.run(
        [sys.executable, str(CLI), "timings", str(tmp_path), "--session"],
        capture_output=True,
        text=True,
        check=False,
    )
    assert proc.returncode == 0, proc.stderr
    assert proc.stdout.startswith("timings: no runs logged under ")
