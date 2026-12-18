"""Tests for the guard round a route: the hand copper that makes FreeRouting 1.9.0 wait at a dialog
until its time limit is refused before the router starts (`Design.route_problems`), a router that reads
its board with a warning is stopped when it does not go on, and a route with no `--timeout` gets a time
limit from the board's size.

FreeRouting 1.9.0 shows a message dialog after a board read that logged a warning or an error
(`BoardHandling.import_design`, read with `javap -c -p` from the jar install.sh pins: LogEntries'
warning and error counts, then `JOptionPane.showMessageDialog`). Nobody clicks it under xvfb-run. The
engine tests hand the router each such board and skip when it or KiCad's libraries are absent.
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
import time
from pathlib import Path

import pytest
from conftest import engine

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools"))
import kicadgen  # noqa: E402
import routers  # noqa: E402
from test_routers import board, calls, session, standin  # noqa: E402

CLI = ROOT / "tools" / "workcenter"
LIBS = kicadgen.SYMBOL_DIR / "Device.kicad_sym"
FR = routers.ROUTERS["freerouting"]

needs_libs = pytest.mark.skipif(not LIBS.is_file(), reason="KiCad symbol libraries are not installed")
needs_router = engine(
    pytest.mark.skipif(
        not LIBS.is_file() or bool(FR.absent()),
        reason=FR.absent() or "KiCad symbol libraries are not installed",
    )
)

# FreeRouting 1.9.0's own lines, as it logged them on this repository's boards (2026-12-10).
OPENING = "2026-12-10 01:34:37.712 [main] INFO  Opening 'rows.dsn'..."
STARTING = "2026-12-10 01:34:15.682 [Thread-21] INFO  Starting auto-routing..."
NO_NET = "2026-12-10 01:36:25.077 [main] WARN  Wiring.read_via_scope: net with name '/P1' not found at '/P1'"
LATE = "2026-12-10 01:34:16.050 [Thread-21] WARN  FloatLine: Parameter is null"


def ends(d: kicadgen.Design) -> tuple[tuple[float, float], tuple[float, float], float]:
    """Net A's 2 pads and the x halfway between them."""
    a, b = d.pad_at("R1", "2"), d.pad_at("R2", "1")
    return a, b, (a[0] + b[0]) / 2


# ------------------------------------------------------------------ the boards that stop the router


def via_on_no_net() -> kicadgen.Design:
    d = board()
    d.via("WALL", 104.0, 104.0)
    return d


def track_on_no_net() -> kicadgen.Design:
    d = board()
    d.track("WALL", [(102.0, 102.0), (128.0, 102.0)])
    return d


def two_vias_at_a_point() -> kicadgen.Design:
    d = board()
    d.via("A", 115.0, 108.0)
    d.via("A", 115.0000004, 108.0)
    return d


def track_to_the_edge() -> kicadgen.Design:
    d = board()
    d.track("A", [d.pad_at("R1", "2"), (115.0, 100.0)])
    return d


def loop_with_a_stem_at_its_corner() -> kicadgen.Design:
    d = board()
    a, _, mx = ends(d)
    d.track("A", [a, (mx - 1, a[1])])
    d.track("A", [(mx - 1, a[1]), (mx + 1, a[1]), (mx + 1, a[1] + 2), (mx - 1, a[1] + 2), (mx - 1, a[1])])
    return d


def loop_then_a_stem_at_another_corner() -> kicadgen.Design:
    d = board()
    a, _, mx = ends(d)
    y = a[1] + 3
    d.track("A", [(mx - 2, y), (mx, y), (mx, y + 2), (mx - 2, y + 2), (mx - 2, y)])
    d.track("A", [(mx, y + 2), (mx + 2, y + 2)])
    return d


def two_ways_and_a_tail() -> kicadgen.Design:
    d = board()
    a, _, mx = ends(d)
    y = a[1] + 3
    p, q = (mx - 2, y), (mx + 2, y)
    d.track("A", [p, (mx, y - 1), q])
    d.track("A", [p, (mx, y + 1), q])
    d.track("A", [q, (q[0] + 1, y)])
    return d


# Each board, a word of the router's own warning, and what the refusal names.
STOPPERS = {
    "via_on_no_net": (via_on_no_net, "not found", ("/WALL", "via at (104, 104)", "no pad")),
    "two_vias_at_a_point": (two_vias_at_a_point, "Multiple vias", ("/A", "2 vias at (115, 108)")),
    "track_to_the_edge": (track_to_the_edge, "outside board", ("/A", "(115, 100) on F.Cu", "edge")),
    "loop_with_a_stem_at_its_corner": (
        loop_with_a_stem_at_its_corner,
        "normalization",
        ("/A", "3 tracks meet at (114, 105) on F.Cu", "closed loop"),
    ),
    "loop_then_a_stem_at_another_corner": (
        loop_then_a_stem_at_another_corner,
        "normalization",
        ("/A", "3 tracks meet at (115, 110) on F.Cu", "closed loop"),
    ),
    "two_ways_and_a_tail": (
        two_ways_and_a_tail,
        "normalization",
        ("/A", "3 tracks meet at (117, 108) on F.Cu", "closed loop"),
    ),
}

# ------------------------------------------------------------------ the boards the router reads


def loop_alone() -> kicadgen.Design:
    d = board()
    a, _, mx = ends(d)
    d.track(
        "A",
        [(mx - 1, a[1] + 1), (mx + 1, a[1] + 1), (mx + 1, a[1] + 3), (mx - 1, a[1] + 3), (mx - 1, a[1] + 1)],
    )
    return d


def loop_with_a_stem_on_its_side() -> kicadgen.Design:
    d = board()
    a, _, mx = ends(d)
    d.track("A", [a, (mx, a[1])])
    d.track(
        "A",
        [
            (mx - 1, a[1] - 1.5),
            (mx + 1, a[1] - 1.5),
            (mx + 1, a[1] + 1.5),
            (mx - 1, a[1] + 1.5),
            (mx - 1, a[1] - 1.5),
        ],
    )
    return d


def two_ways_between_pads_and_a_tail() -> kicadgen.Design:
    d = board()
    a, b, mx = ends(d)
    d.track("A", [a, (mx, a[1] - 2), b])
    d.track("A", [a, (mx, a[1] + 2), b])
    d.track("A", [b, (b[0], b[1] + 3)])
    return d


def loop_with_a_via_at_the_joint() -> kicadgen.Design:
    d = loop_with_a_stem_at_its_corner()
    a, _, mx = ends(d)
    d.via("A", mx - 1, a[1])
    return d


def loop_with_a_stem_of_another_width() -> kicadgen.Design:
    d = board()
    a, _, mx = ends(d)
    d.track("A", [a, (mx - 1, a[1])], width=0.4)
    d.track("A", [(mx - 1, a[1]), (mx + 1, a[1]), (mx + 1, a[1] + 2), (mx - 1, a[1] + 2), (mx - 1, a[1])])
    return d


def via_on_a_net_of_1_pad() -> kicadgen.Design:
    d = board()
    d.via("P1", 104.0, 104.0)
    return d


def track_on_a_net_of_1_pad() -> kicadgen.Design:
    d = board()
    x, y = d.pad_at("R1", "1")
    d.track("P1", [(x, y), (x - 3, y), (x - 3, y + 4)])
    return d


def track_near_the_edge() -> kicadgen.Design:
    d = board()
    # The copper's edge stands the edge clearance from the outline: the DRC's own limit.
    d.track("A", [d.pad_at("R1", "2"), (115.0, 100.0 + d.edge_clearance + d.track_width / 2)])
    return d


def track_near_the_edge_of_a_board_with_no_edge_rule() -> kicadgen.Design:
    d = board()
    # The board's own rule says 0: KiCad's DRC passes copper up to the outline (run of 2026-12-10: 0.2
    # and 0.125 mm inside pass, 0.05 fails with the track's copper over the edge), and the router
    # read the board and routed it in 3.1 s.
    d.rules = {"min_copper_edge_clearance": 0.0}
    d.track("A", [d.pad_at("R1", "2"), (115.0, 100.2)])
    return d


READ = {
    f.__name__: f
    for f in (
        loop_alone,
        loop_with_a_stem_on_its_side,
        two_ways_between_pads_and_a_tail,
        loop_with_a_via_at_the_joint,
        loop_with_a_stem_of_another_width,
        via_on_a_net_of_1_pad,
        track_on_a_net_of_1_pad,
        track_near_the_edge,
        track_near_the_edge_of_a_board_with_no_edge_rule,
    )
}


# ------------------------------------------------------------------ the refusal


@needs_libs
def test_a_board_with_no_hand_copper_has_no_route_problem():
    assert board().route_problems() == []
    assert board(track=True, zone=True).route_problems() == []


@needs_libs
@pytest.mark.parametrize("name", sorted(STOPPERS))
def test_copper_that_stops_the_router_is_refused_by_net_item_and_fix(name):
    build, _, named = STOPPERS[name]
    problems = build().route_problems()
    assert len(problems) == 1, problems
    for word in (*named, "Fix: "):
        assert word in problems[0], problems[0]
    assert "\n" not in problems[0]


@needs_libs
@pytest.mark.parametrize("name", sorted(STOPPERS))
def test_the_dsn_of_each_board_the_guard_refuses_is_still_written(name):
    """The engine test below hands each such board's DSN to FreeRouting 1.9.0 itself. The DSN's via
    keep-offs under the legend are read from the board without its copper: a via on a net no pad
    carries raised a KeyError in dsn() once the board router's keep-offs were merged (2026-12-10)."""
    d = STOPPERS[name][0]()
    assert d.dsn().startswith('(pcb "rows.dsn"')
    assert d.legend_keepoffs() == board().legend_keepoffs()


@needs_libs
def test_a_track_on_a_net_no_pad_carries_is_refused_too():
    """The router reads it (4 s, no warning), and the board cannot be written: board() has no such net."""
    (problem,) = track_on_no_net().route_problems()
    assert "/WALL" in problem and "track (102, 102)-(128, 102) on F.Cu" in problem and "no pad" in problem


@needs_libs
@pytest.mark.parametrize("name", sorted(READ))
def test_copper_the_router_reads_is_not_refused(name):
    assert READ[name]().route_problems() == []


@needs_libs
def test_a_track_end_nearer_the_edge_than_the_drc_allows_is_refused_with_the_distance_to_keep():
    d = board()
    d.track("A", [d.pad_at("R1", "2"), (115.0, 100.2)])
    (problem,) = d.route_problems()
    assert "(115, 100.2) on F.Cu" in problem
    # 0.3 mm edge clearance to the copper of a 0.25 mm track: its centre stays 0.425 mm inside.
    assert "0.425 mm" in problem


@needs_libs
def test_the_edge_refusal_takes_its_distance_from_the_boards_own_rule():
    """`d.rules` lays the board's rules over Via's defaults, and KiCad's DRC judges by those. With an
    edge rule of 0.1 mm a 0.25 mm track's centre stays 0.225 mm inside; with 0, its copper stays on
    the board (0.125 mm), and an end on the outline, where the router waits, is refused all the same."""
    cases = ((0.1, 0.3, ""), (0.1, 0.2, "0.225 mm"), (0.0, 0.125, ""), (0.0, 0.05, "0.125 mm"))
    for rule, inside, refused in cases:
        d = board()
        d.rules = {"min_copper_edge_clearance": rule}
        d.track("A", [d.pad_at("R1", "2"), (115.0, 100.0 + inside)])
        problems = d.route_problems()
        assert len(problems) == bool(refused), (rule, inside, problems)
        assert refused in "".join(problems)
    d = track_to_the_edge()
    d.rules = {"min_copper_edge_clearance": 0.0}
    (problem,) = d.route_problems()
    assert "(115, 100) on F.Cu" in problem and "0.125 mm" in problem


@needs_libs
def test_every_problem_of_a_board_is_listed_once():
    d = loop_with_a_stem_at_its_corner()
    d.via("WALL", 104.0, 104.0)
    d.via("WALL", 106.0, 104.0)
    d.track("B", [d.pad_at("R3", "2"), (115.0, 99.0)])
    problems = d.route_problems()
    assert len(problems) == 3, problems
    assert sum("/WALL" in p for p in problems) == 1 and "2 items" in next(p for p in problems if "/WALL" in p)


@needs_libs
def test_a_zone_of_2_points_is_refused_by_the_design():
    """FreeRouting 1.9.0 read such a plane with `IntPoint: p_x is out of range` and waited."""
    d = board()
    with pytest.raises(ValueError, match="3 points"):
        d.zone("C", layers=("F.Cu",), polygon=[(101.0, 101.0), (102.0, 101.0)])
    with pytest.raises(ValueError, match="3 points"):
        d.zone("C", layers=("F.Cu",), polygon=[(101.0, 101.0), (102.0, 101.0), (101.0, 101.0)])


@needs_libs
def test_a_net_of_1_pad_with_hand_copper_is_in_the_dsns_network():
    """FreeRouting 1.9.0 stopped at a via whose net the network lacked (`net with name '/P1' not found`)
    and routed the same board in 3.5 s with the net listed with its 1 pin."""
    plain = board().dsn()
    assert '(net "/P1"' not in plain
    for build in (via_on_a_net_of_1_pad, track_on_a_net_of_1_pad):
        text = build().dsn()
        assert '(net "/P1"\n      (pins R1-1)\n    )' in text
        assert '"/P1"' in text.split("(class kicad_default", 1)[1].split("\n", 1)[0]
        assert '(net "/P2"' not in text
    # A stage of an ordered route lists it as well: the router is handed its copper in every stage.
    assert '(net "/P1"' in via_on_a_net_of_1_pad().dsn(nets={"/A"})


def design_file(tmp_path: Path, builder: str) -> Path:
    path = tmp_path / "rows" / "design.py"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        "import sys\n"
        f"sys.path.insert(0, {str(ROOT / 'tests')!r})\n"
        f"from test_routeguard import {builder} as build\n",
        encoding="utf-8",
    )
    return path


def run_design(tmp_path: Path, env: dict, builder: str, *extra: str) -> subprocess.CompletedProcess:
    return subprocess.run(
        [
            sys.executable,
            str(CLI),
            "design",
            str(design_file(tmp_path, builder)),
            "--route",
            "--out",
            str(tmp_path / "out"),
            *extra,
        ],
        capture_output=True,
        text=True,
        env=env,
        check=False,
        timeout=300,
    )


@needs_libs
def test_design_route_refuses_the_board_before_the_router_starts_and_writes_nothing(tmp_path):
    env = standin(tmp_path, ses=session(["A", "B", "C"]))
    proc = run_design(tmp_path, env, "loop_with_a_stem_at_its_corner")
    assert proc.returncode == 1, proc.stdout + proc.stderr
    assert calls(tmp_path) == []
    (line,) = [ln for ln in proc.stdout.splitlines() if ln.startswith("  route refused: ")]
    assert "/A" in line and "3 tracks meet at (114, 105) on F.Cu" in line and "Fix: " in line
    assert "the route is refused" in proc.stdout.splitlines()[-1]
    assert not (tmp_path / "out" / "rows.kicad_pcb").exists()
    assert not (tmp_path / "out" / "build" / "route").exists()


@needs_libs
def test_the_refusal_starts_no_engine_takes_under_half_a_second_and_is_in_the_json(tmp_path):
    """The refusal comes before any router or KiCad starts, and its own stage is quick. The run's whole
    seconds are not held: they are mostly the board's build from KiCad's libraries (the `load` stage,
    0.36 s alone and 0.74 s beside 4 busy processes here, 1.32 s in all on CI's loaded runner, M365),
    which every design pays and which says nothing about the refusal. The `route` stage is the refusal
    alone, from the route's start to the raise: 0.03 s here, alone or loaded."""
    env = standin(tmp_path, ses=session(["A", "B", "C"]))
    # A kicad-cli that records each start, the only one this run can find (KICAD_CLI and PATH).
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    kicad = bin_dir / "kicad-cli"
    started = tmp_path / "kicad-cli.jsonl"
    kicad.write_text(
        f"#!{sys.executable}\nimport json, sys\n"
        f"open({str(started)!r}, 'a').write(json.dumps(sys.argv[1:]) + '\\n')\nsys.exit(1)\n",
        encoding="utf-8",
    )
    kicad.chmod(0o755)
    log = tmp_path / "timings.jsonl"
    env.update(KICAD_CLI=str(kicad), PATH=f"{bin_dir}{os.pathsep}{env['PATH']}", WORKCENTER_TIMINGS=str(log))
    proc = run_design(tmp_path, env, "two_vias_at_a_point", "--json")
    summary = json.loads(proc.stdout)
    assert proc.returncode == 1
    assert summary["route"]["refused"] and "2 vias at (115, 108)" in summary["route"]["refused"][0]
    # The via check names the 2 vias as well: it says where, the refusal says what the router does.
    assert summary["files"] == [] and summary["red"][-1] == "the route is refused"
    # No router and no KiCad started, and the run went through no stage but the board's build and the
    # route: nothing written, no DRC count.
    assert calls(tmp_path) == []
    assert not started.exists(), started.read_text(encoding="utf-8")
    (line,) = [json.loads(t) for t in log.read_text(encoding="utf-8").splitlines()]
    stages = {s["name"]: s["seconds"] for s in line["stages"]}
    assert set(stages) - {"lock"} == {"load", "route"}, line["stages"]
    assert stages["route"] < 0.5, line["stages"]


# The stand-in router answers, and the design step then counts what is open with kicad-cli.
@engine(needs_libs)
def test_a_board_the_router_reads_is_routed_as_before(tmp_path):
    env = standin(tmp_path, ses=session(["A", "B", "C"]))
    proc = run_design(tmp_path, env, "loop_with_a_stem_on_its_side")
    assert "route refused" not in proc.stdout
    assert len(calls(tmp_path)) == 1


# ------------------------------------------------------------------ a router that waits at its dialog


def run_standin(tmp_path: Path, monkeypatch, timeout: int = 60, **plan) -> str:
    env = standin(tmp_path, **plan)
    for key in ("JAVA", "FREEROUTING_JAR", "DISPLAY"):
        monkeypatch.setenv(key, env[key])
    dsn = tmp_path / "rows.dsn"
    dsn.write_text("(pcb rows)\n", encoding="utf-8")
    return FR.run(dsn, tmp_path / "rows.ses", tmp_path / "rows.log", 60, 0, timeout, tmp_path)


def test_a_warning_while_the_router_reads_its_board_stops_it_long_before_the_time_limit(
    tmp_path, monkeypatch
):
    monkeypatch.setattr(routers, "DIALOG_GRACE", 0.5)
    t0 = time.monotonic()
    with pytest.raises(routers.RouterStuck) as stuck:
        run_standin(tmp_path, monkeypatch, timeout=60, log=f"{OPENING}\n{NO_NET}", wait=40, ses="late")
    assert time.monotonic() - t0 < 15
    text = str(stuck.value)
    assert "FreeRouting 1.9.0 waits at a dialog" in text
    assert "Wiring.read_via_scope: net with name '/P1' not found at '/P1'" in text
    assert "a via" in text and "60 s" in text and str(tmp_path / "rows.log") in text
    # What it printed is kept, and nothing it would have written later is read.
    assert NO_NET in (tmp_path / "rows.log").read_text(encoding="utf-8")
    time.sleep(1.0)
    assert not (tmp_path / "rows.ses").exists()


def test_a_stuck_router_is_a_failed_route_to_every_caller():
    assert issubclass(routers.RouterStuck, RuntimeError)
    assert not issubclass(routers.RouterStuck, routers.RouterTimeout)


@pytest.mark.parametrize(
    "warning, hint",
    [
        ("WARN  Wiring.read_via_scope: net with name '/P1' not found at '/P1'", "a via"),
        ("WARN  The normalization of net '/A' failed.", "closed loop"),
        ("WARN  Multiple vias skipped at (1150000, -1080000)", "2 vias"),
        ("WARN  Wiring.read_wire_scope: wire corner outside board at '/A'", "edge"),
        ("WARN  IntPoint: p_x is out of range", "zone"),
        ("ERROR Something this version never said", "hand copper"),
    ],
)
def test_the_stop_says_what_to_try_for_the_routers_line(warning, hint):
    assert hint in routers.dialog_hint(warning)


def test_a_warning_after_the_route_started_stops_nothing(tmp_path, monkeypatch):
    monkeypatch.setattr(routers, "DIALOG_GRACE", 0.3)
    text = run_standin(tmp_path, monkeypatch, log=f"{OPENING}\n{STARTING}\n{LATE}", wait=1.5, ses="done")
    assert LATE in text
    assert (tmp_path / "rows.ses").read_text(encoding="utf-8") == "done"


def test_a_warning_before_a_route_that_starts_in_time_stops_nothing(tmp_path, monkeypatch):
    monkeypatch.setattr(routers, "DIALOG_GRACE", 30.0)
    text = run_standin(tmp_path, monkeypatch, log=f"{OPENING}\n{NO_NET}", wait=1.0, ses="done")
    assert NO_NET in text


def test_freerouting_2_has_no_dialog_and_is_not_watched():
    assert FR.read_dialog and not routers.ROUTERS["freerouting2"].read_dialog


# ------------------------------------------------------------------ the time limit by the board's size


def test_the_time_limit_follows_the_count_of_connections():
    assert routers.sane_seconds(0) == 120
    assert routers.sane_seconds(3) == 180
    assert routers.sane_seconds(39) == 900
    assert routers.sane_seconds(5000) == 900


@needs_libs
def test_a_route_past_the_time_for_its_size_is_stopped_and_says_what_to_try(tmp_path, monkeypatch):
    env = standin(tmp_path, sleep=30, ses=session(["A", "B", "C"]))
    for key in ("JAVA", "FREEROUTING_JAR", "DISPLAY"):
        monkeypatch.setenv(key, env[key])
    monkeypatch.setattr(routers, "SANE_FLOOR", 1)
    monkeypatch.setattr(routers, "SANE_EACH", 0)
    t0 = time.monotonic()
    with pytest.raises(routers.RouterTimeout) as stopped:
        kicadgen.route(board(), tmp_path / "route", timeout=None)
    assert time.monotonic() - t0 < 15
    text = str(stopped.value)
    assert "stopped at the time limit (1 s)" in text
    assert "3 connections" in text and "--timeout" in text and "Try: " in text


@needs_libs
def test_a_time_limit_given_is_the_one_kept(tmp_path, monkeypatch):
    env = standin(tmp_path, sleep=30, ses=session(["A", "B", "C"]))
    for key in ("JAVA", "FREEROUTING_JAR", "DISPLAY"):
        monkeypatch.setenv(key, env[key])
    with pytest.raises(routers.RouterTimeout) as stopped:
        kicadgen.route(board(), tmp_path / "route", timeout=2)
    assert "stopped at the time limit (2 s)" in str(stopped.value)
    assert "connections" not in str(stopped.value)


def test_design_route_takes_the_boards_time_limit_unless_one_is_given():
    text = subprocess.run(
        [sys.executable, str(CLI), "design", "--help"], capture_output=True, text=True, check=True
    ).stdout
    assert "--timeout" in text and "120 s and 20 s for each connection, 900 s at most" in " ".join(
        text.split()
    )


@needs_libs
def test_route_refuses_before_it_writes_a_file(tmp_path, monkeypatch):
    env = standin(tmp_path, ses=session(["A", "B", "C"]))
    for key in ("JAVA", "FREEROUTING_JAR", "DISPLAY"):
        monkeypatch.setenv(key, env[key])
    with pytest.raises(kicadgen.RouteRefused) as refused:
        kicadgen.route(via_on_no_net(), tmp_path / "route")
    assert refused.value.problems == via_on_no_net().route_problems()
    assert not (tmp_path / "route").exists() and calls(tmp_path) == []


# ------------------------------------------------------------------ FreeRouting 1.9.0 itself


def hand_to_router(tmp_path: Path, d: kicadgen.Design, timeout: int = 120) -> str:
    """The design's DSN to FreeRouting 1.9.0 with no check before it, as a route was before the guard."""
    dsn = tmp_path / "rows.dsn"
    dsn.write_text(d.dsn(), encoding="utf-8")
    return FR.run(
        dsn, tmp_path / "rows.ses", tmp_path / "rows.log", 60, 0, timeout, tmp_path, d.hand_classes()
    )


@needs_router
@pytest.mark.parametrize("name", sorted(STOPPERS))
def test_freerouting_190_waits_at_its_dialog_on_each_board_the_guard_refuses(tmp_path, name):
    """The fixture of each refusal: the router logs its warning while it reads the board and never
    starts routing. Without the guard each of these ran to its time limit (45 s of 45 s on 2026-12-10)."""
    build, said, _ = STOPPERS[name]
    t0 = time.monotonic()
    with pytest.raises(routers.RouterStuck) as stuck:
        hand_to_router(tmp_path, build())
    assert said in str(stuck.value)
    assert time.monotonic() - t0 < 60
    assert not (tmp_path / "rows.ses").exists()


@needs_router
@pytest.mark.parametrize("name", sorted(READ))
def test_freerouting_190_routes_each_board_the_guard_lets_through(tmp_path, name):
    text = hand_to_router(tmp_path, READ[name]())
    assert "Starting auto-routing" in text
    assert (tmp_path / "rows.ses").is_file()
