"""Tests for a router that reads the board itself: `workcenter design --route --router tracewright`, and
`--router auto`, which picks between it and FreeRouting.

ROADMAP item 5, "A routing benchmark and a second router".

A board router is handed a copy of the board and its project file and writes a routed board; Via reads
the copper it added back into the design. Every rule around that route is Via's. Each test here runs the
whole `workcenter design --route` with a stand-in (tests/routers/boardstandin.py, called as Tracewright
is) that adds known copper, and holds 1 rule of the list in .claude/skills/autoroute/SKILL.md ("The rules
around a board router"). The tests of Tracewright itself skip with its name where it is absent.
"""

from __future__ import annotations

import copy
import hashlib
import json
import math
import os
import re
import subprocess
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest
from conftest import engine, router_absent, stand_in

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools"))
sys.path.insert(0, str(ROOT / "tests"))
sys.dont_write_bytecode = True  # no __pycache__ beside tests/boards/route_dense.py: a test lists that folder
import kicadgen  # noqa: E402
import routers  # noqa: E402
from test_routers import (  # noqa: E402
    R0603,
    board,
    calls,
    design_file,
    needs_libs,
    route,
    routed_line,
    routes,
    session,
    standin,
)

CLI = ROOT / "tools" / "workcenter"
STANDIN = ROOT / "tests" / "routers" / "boardstandin.py"
TW = routers.BOARD_ROUTERS["tracewright"]
needs_tracewright = pytest.mark.skipif(
    bool(TW.absent()), reason=f"Tracewright is not installed: {TW.absent()}"
)
needs_freerouting = pytest.mark.skipif(bool(router_absent()), reason=router_absent() or "FreeRouting can run")
DENSE = ROOT / "tests" / "boards" / "route_dense.py"


def wires(nets: list[str], d: kicadgen.Design | None = None) -> list[list]:
    """1 straight track per net of test_routers.board(), from the left part's pad 2 to the right part's
    pad 1 on F.Cu, as the stand-in's plan lists a track."""
    d = d or board()
    ends = {"A": ("R1", "R2"), "B": ("R3", "R4"), "C": ("R5", "R6")}
    out = []
    for net in nets:
        a, b = d.pad_at(ends[net][0], "2"), d.pad_at(ends[net][1], "1")
        out.append([d.pcb_net_name(net), "F.Cu", a[0], a[1], b[0], b[1], d.track_width])
    return out


def tracewright(tmp_path: Path, env: dict | None = None, **plan) -> dict[str, str]:
    """The environment that makes Via run the stand-in as Tracewright: TRACEWRIGHT names a program that
    runs boardstandin.py, BOARD_STANDIN_PLAN the plan it follows. `env`: the environment to add it to
    (a FreeRouting stand-in's, for `--router auto`)."""
    exe = stand_in(
        tmp_path / "tw" / "tracewright",
        f"import runpy\nrunpy.run_path({str(STANDIN)!r}, run_name='__main__')\n",
    )
    plan.setdefault("record", str(tmp_path / "board-record.jsonl"))
    plan.setdefault("tracks", wires(["A", "B", "C"]))
    plan_file = tmp_path / "tw" / "plan.json"
    plan_file.write_text(json.dumps(plan), encoding="utf-8")
    return dict(env or os.environ, TRACEWRIGHT=str(exe), BOARD_STANDIN_PLAN=str(plan_file))


def board_calls(tmp_path: Path) -> list[dict]:
    path = tmp_path / "board-record.jsonl"
    if not path.is_file():
        return []
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines()]


def option(argv: list[str], name: str) -> str:
    return argv[argv.index(name) + 1]


# ------------------------------------------------------------------ what the router is handed


@routes
def test_the_router_gets_a_copy_of_the_board_and_its_copper_joins_the_design(tmp_path):
    """Rule 1. The router is handed build/route/tracewright/rows.kicad_pcb with rows.kicad_pro beside
    it, never the project's own board, and writes rows.routed.kicad_pcb there. The 3 tracks it adds are
    the design's: the board Via writes holds them, the routed line counts them, and the router's own
    count of open connections (0 of 3) is on it."""
    env = tracewright(tmp_path)
    code, text = route(tmp_path, env, "--router", "tracewright")
    assert code == 0, text
    [call] = board_calls(tmp_path)
    folder = tmp_path / "out" / "build" / "route" / "tracewright"
    assert call["board_path"] == str(folder / "rows.kicad_pcb") and call["cwd"] == str(folder)
    assert option(call["argv"], "-o") == str(folder / "rows.routed.kicad_pcb")
    assert json.loads(call["project"])["net_settings"]["classes"][0]["name"] == "Default"
    assert routed_line(text).startswith("routed: 3 segments, 0 vias, 0 unrouted, 1 round(s)")
    assert "  router: Tracewright 0.1.1 on a copy of the board with 0 keep-off area(s)" in text
    assert "  route: 0 unconnected" in text and "  route: 0 DRC error(s)" in text
    assert len(kicadgen.board_copper(tmp_path / "out" / "rows.kicad_pcb")["segments"]) == 3


@routes
def test_the_command_names_the_passes_the_threads_a_budget_inside_the_limit_and_the_layers(tmp_path):
    """Rule 2. `--passes` is the router's `--iters`, `--threads` its `--threads` (4 when none is named:
    its own default is the machine's CPU count), `--timeout 200` a `--time` budget of 150 s, so it ends
    by itself before Via stops it, and `--layers` the routing layers. No `--rip-up`: copper stays."""
    env = tracewright(tmp_path)
    code, text = route(tmp_path, env, "--router", "tracewright", "--passes", 7, "--timeout", 200)
    assert code == 0, text
    argv = board_calls(tmp_path)[0]["argv"]
    assert argv[0] == "route" and "--rip-up" not in argv
    assert option(argv, "--iters") == "7" and option(argv, "--time") == "150"
    assert option(argv, "--threads") == "4" and option(argv, "--layers") == "F.Cu,B.Cu"
    code, text = route(tmp_path, env, "--router", "tracewright", "--threads", 2)
    assert option(board_calls(tmp_path)[1]["argv"], "--threads") == "2"


@needs_libs
def test_a_plane_layer_is_not_among_the_layers_the_router_may_draw_on():
    """Rule 2. An inner layer given whole to a pour (`plane_layers`) takes no track: the command's
    `--layers` leaves it out."""
    d = board()
    d.copper_layers, d.plane_layers = 4, ("In1.Cu",)
    cmd = TW.command(Path("b"), Path("o"), Path("s"), 60, 0, 900, tuple(d.routing_layers()))
    assert option(cmd, "--layers") == "F.Cu,In2.Cu,B.Cu"
    assert option(cmd, "--time") == "675"


@needs_libs
def test_a_track_on_a_layer_the_router_was_told_to_leave_alone_fails_the_route(tmp_path):
    """Rule 2. In1.Cu is a plane layer; the stand-in draws net A on it. The route fails in 1 line that
    names the layer and the routing layers, and no board is written."""
    design = tmp_path / "rows" / "design.py"
    design.parent.mkdir(parents=True)
    design.write_text(
        "import sys\n"
        f"sys.path.insert(0, {str(ROOT / 'tests')!r})\n"
        "from test_routers import board\n"
        "def build():\n"
        "    d = board()\n"
        "    d.copper_layers, d.plane_layers = 4, ('In1.Cu',)\n"
        "    return d\n",
        encoding="utf-8",
    )
    plan = wires(["A", "B", "C"])
    plan[0][1] = "In1.Cu"
    env = tracewright(tmp_path, tracks=plan)
    code, text = route(tmp_path, env, "--router", "tracewright", design=design)
    assert code == 1, text
    assert "route failed: Tracewright drew tracks on In1.Cu, which it was told to leave alone" in text
    assert "(the routing layers are F.Cu, In2.Cu, B.Cu)" in text
    assert not (tmp_path / "out" / "rows.kicad_pcb").exists()


@routes
def test_a_hand_class_is_left_alone_and_its_copper_stays_as_drawn(tmp_path):
    """Rule 3. Net A is in a class routed by hand and drawn with d.track: the router is told
    `--skip-net /A`, its copy of the board holds A's track, and the written board holds that track
    first, as drawn, and then the router's 2."""
    design = tmp_path / "rows" / "design.py"
    design.parent.mkdir(parents=True)
    design.write_text(
        "import sys\n"
        f"sys.path.insert(0, {str(ROOT / 'tests')!r})\n"
        "from test_routers import board\n"
        "def build():\n"
        "    d = board(track=True)\n"
        "    d.net_class('Drawn', ['A'], route='hand')\n"
        "    return d\n",
        encoding="utf-8",
    )
    env = tracewright(tmp_path, tracks=wires(["B", "C"]))
    code, text = route(tmp_path, env, "--router", "tracewright", design=design)
    assert code == 0, text
    [call] = board_calls(tmp_path)
    assert option(call["argv"], "--skip-net") == "/A"
    assert call["board"].count("(segment") == 1
    segments = kicadgen.board_copper(tmp_path / "out" / "rows.kicad_pcb")["segments"]
    hand = board(track=True).segments[0]
    assert segments[0] == hand and len(segments) == 3
    assert routed_line(text).startswith("routed: 2 segments, 0 vias, 0 unrouted")


@needs_libs
def test_a_router_that_changes_the_copper_it_was_handed_fails_the_route(tmp_path):
    """Rule 3. The stand-in takes the hand track out before it adds its own: the routed board does not
    start with the copper Via handed over, the route fails in 1 line and no board is written."""
    env = tracewright(tmp_path, tracks=wires(["B", "C"]), strip=True)
    code, text = route(tmp_path, env, "--router", "tracewright", design=design_file(tmp_path, track=True))
    assert code == 1, text
    assert "route failed: Tracewright changed copper it was handed" in text
    assert not (tmp_path / "out" / "rows.kicad_pcb").exists()


def hand_drawn() -> kicadgen.Design:
    """The 3 rows with A drawn by hand and in a class routed by hand."""
    d = board(track=True)
    d.net_class("Drawn", ["A"], route="hand")
    return d


@needs_libs
def test_copper_on_a_net_of_a_hand_class_fails_the_route(tmp_path, monkeypatch):
    """Rule 3. The router was told `--skip-net /A` and draws A again on the hand track's own path, 0.6
    mm wide: the route fails in 1 line that names the net and its class, and the design keeps its
    0.25 mm track alone (nothing is merged)."""
    d = hand_drawn()
    net, a, b, width, layer = d.segments[0]
    standin_env(tmp_path, monkeypatch, tracks=wires(["B", "C"]) + [[net, layer, *a, *b, 0.6]])
    with pytest.raises(RuntimeError) as failed:
        kicadgen.route(d, tmp_path / "build", router="tracewright")
    assert "Tracewright drew copper on /A, a net of hand class Drawn it was told to leave alone" in str(
        failed.value
    )
    assert d.segments == [(net, a, b, width, layer)]


@needs_libs
def test_a_router_track_over_a_hand_track_of_another_width_fails_the_route(tmp_path, monkeypatch):
    """Rule 3. A is drawn by hand in no hand class: the router may join to it, not redraw it. A router
    track on the hand track's path at 0.6 mm would widen the 0.25 mm track when the 2 merge: the route
    fails and names the net, both widths and the place."""
    d = board(track=True)
    net, a, b, _width, layer = d.segments[0]
    standin_env(tmp_path, monkeypatch, tracks=wires(["B", "C"]) + [[net, layer, *a, *b, 0.6]])
    with pytest.raises(RuntimeError) as failed:
        kicadgen.route(d, tmp_path / "build", router="tracewright")
    assert "Tracewright drew /A over a track the design holds, 0.6 mm wide on 0.25 mm" in str(failed.value)


@pytest.mark.parametrize("kind", ["blind", "micro"])
@needs_libs
def test_a_via_that_is_not_through_fails_the_route(tmp_path, monkeypatch, kind):
    """Rule 3. A design holds through vias only: a blind or micro via from F.Cu to In1.Cu, read as the
    design reads a via, would be a hole through every layer. The route fails and names it."""
    raw = f'(via {kind} (at 115 116) (size 0.6) (drill 0.3) (layers "F.Cu" "In1.Cu") (net 5))'
    standin_env(tmp_path, monkeypatch, tracks=wires(["B", "C"]), raw=[raw])
    with pytest.raises(RuntimeError) as failed:
        kicadgen.route(board(), tmp_path / "build", router="tracewright")
    assert f"Tracewright drew a {kind} via on /B at (115, 116) from F.Cu to In1.Cu" in str(failed.value)


@needs_libs
def test_a_pour_or_a_moved_part_the_router_wrote_fails_the_route(tmp_path, monkeypatch):
    """Rule 3. The design writes its own pours and places its own parts: a pour the router added, or a
    part it moved, would be lost or would leave its copper beside the pads. Either fails the route."""
    raw = (
        '(zone (net 5) (net_name "/B") (layer "B.Cu") (polygon (pts (xy 101 101) (xy 104 101) (xy 104 104))))'
    )
    standin_env(tmp_path, monkeypatch, tracks=wires(["B", "C"]), raw=[raw])
    with pytest.raises(RuntimeError, match=r"Tracewright drew a pour on /B \(B\.Cu\)"):
        kicadgen.route(board(), tmp_path / "build", router="tracewright")
    standin_env(
        tmp_path, monkeypatch, tracks=wires(["B", "C"]), sub=[["\t\t(at 110 105)\n", "\t\t(at 111 105)\n"]]
    )
    with pytest.raises(RuntimeError, match="Tracewright moved or changed R1, a part the design places"):
        kicadgen.route(board(), tmp_path / "build", router="tracewright")


@needs_libs
def test_copper_on_a_net_the_design_lacks_is_a_failed_route_not_a_crash(tmp_path, monkeypatch):
    """Rule 6. The router writes a track on /ZZ: RuntimeError, so `design --route` prints 1 `route
    failed:` line and `--router auto` can keep its first route."""
    standin_env(tmp_path, monkeypatch, tracks=[["/ZZ", "F.Cu", 101, 101, 102, 101, 0.25]])
    with pytest.raises(
        RuntimeError, match="Tracewright drew copper on net '/ZZ', which is not in the design"
    ):
        kicadgen.route(board(), tmp_path / "build", router="tracewright")


@needs_libs
def test_a_hole_without_copper_gets_a_keep_off_only_in_the_routers_copy():
    """Rule 4. KiCad's DRC counts a hole without copper as board edge: copper keeps `edge_clearance`
    from it. The router's copy of the board holds a rule area round the M2 hole (2.2 mm) that no track
    or via enters, on every copper layer, whose every side stands at least 1.1 + 0.3 mm from the centre;
    the design's own board holds none."""
    d = board()
    d.add("H1", "Mechanical:MountingHole", "M2", "MountingHole:MountingHole_2.2mm_M2",
          sch_at=(20, 90), pcb_at=(115.0, 108.5), nets={})  # fmt: skip
    [area] = d.router_keepoffs()
    assert area["name"] == "router keep-off H1 hole 0" and area["layers"] == ("F.Cu", "B.Cu")
    pts = area["polygon"]
    mids = [((a[0] + b[0]) / 2, (a[1] + b[1]) / 2) for a, b in zip(pts, pts[1:] + pts[:1], strict=True)]
    reach = min(math.hypot(x - 115.0, y - 108.5) for x, y in mids)
    assert 1.4 < reach < 1.42, reach
    handed, _project = d.router_board()
    assert '(name "router keep-off H1 hole 0")' in handed
    assert "router keep-off" not in d.board() and d.keepouts == []
    zone = handed.split('(name "router keep-off H1 hole 0")')[1].split("(polygon")[0]
    assert "(tracks not_allowed)" in zone and "(vias not_allowed)" in zone and "(pads allowed)" in zone


@needs_libs
def test_the_routers_project_file_asks_the_largest_hole_clearance_of_any_layer():
    """Rule 4. A fab's rule file asks 13 mil from a hole to copper on the inner layers (Sierra, M79). A
    board router reads the project file's board-wide number and no rule file, so its copy of the project
    asks 0.3302 mm everywhere; the design's own project keeps 0.25 mm, which the rule file overrides."""
    d = board()
    d.copper_layers, d.fab = 4, "sierra-circuits-web"
    own = json.loads(d.project())["board"]["design_settings"]["rules"]["min_hole_clearance"]
    _board, project = d.router_board()
    handed = json.loads(project)["board"]["design_settings"]["rules"]["min_hole_clearance"]
    assert own == 0.25 and handed == pytest.approx(0.3302)
    other = {k: v for k, v in json.loads(project).items() if k != "board"}
    assert other == {k: v for k, v in json.loads(d.project()).items() if k != "board"}


# ------------------------------------------------------------------ the run


@needs_libs
def test_an_absent_board_router_skips_the_route_and_names_it(tmp_path):
    """Rule 5. No program where TRACEWRIGHT points: the route is skipped as an absent engine, exit 2,
    in 1 line that names the variable; nothing is written. Via fetches no router."""
    env = dict(os.environ, TRACEWRIGHT=str(tmp_path / "none"))
    code, text = route(tmp_path, env, "--router", "tracewright")
    assert code == 2, text
    assert (
        f"route skipped: engine missing: tracewright: no program at {tmp_path / 'none'} (set TRACEWRIGHT"
        in text
    )
    assert not (tmp_path / "out" / "rows.kicad_pcb").exists()


@needs_libs
def test_a_board_router_that_fails_is_1_line_and_no_board(tmp_path):
    """Rule 6. Exit code 3: `route failed: Tracewright exited 3`, exit 1, nothing merged or written."""
    env = tracewright(tmp_path, exit=3)
    code, text = route(tmp_path, env, "--router", "tracewright")
    assert code == 1, text
    assert f"route failed: Tracewright exited 3 ({env['TRACEWRIGHT']})" in text
    assert routed_line(text) == "" and not (tmp_path / "out" / "rows.kicad_pcb").exists()


@needs_libs
def test_a_board_router_that_writes_no_board_has_failed(tmp_path):
    """Rule 6. Exit code 0 and no routed board: a board an earlier run left is removed before the run,
    so the route fails and nothing is read."""
    env = tracewright(tmp_path, write=False)
    old = tmp_path / "out" / "build" / "route" / "tracewright" / "rows.routed.kicad_pcb"
    old.parent.mkdir(parents=True)
    old.write_text("(kicad_pcb stale)", encoding="utf-8")
    code, text = route(tmp_path, env, "--router", "tracewright")
    assert code == 1, text
    assert "route failed: Tracewright exited 0" in text and not old.exists()


@needs_libs
def test_the_time_limit_stops_a_board_router_and_nothing_is_read(tmp_path):
    """Rule 7. The stand-in sleeps 30 s in a child; `--timeout 2` stops it and its child: 1 line, exit
    1, no board, and the command is back in well under the sleep."""
    import time

    env = tracewright(tmp_path, sleep=30)
    t0 = time.monotonic()
    code, text = route(tmp_path, env, "--router", "tracewright", "--timeout", 2)
    assert code == 1, text
    assert (
        "route failed: Tracewright stopped at the time limit (2 s); nothing is read and no board is kept"
        in text
    )
    assert time.monotonic() - t0 < 20
    assert not (tmp_path / "out" / "rows.kicad_pcb").exists()


@pytest.mark.parametrize("flag", ["--order", "--seed"])
@needs_libs
def test_a_board_router_takes_no_order_and_no_seed(tmp_path, flag):
    """Rule 8. `--order` and `--seed` are a DSN router's: with `--router tracewright` the command
    stops at its arguments, exit 2, and the router is never started."""
    env = tracewright(tmp_path)
    seed = tmp_path / "seed.kicad_pcb"
    seed.write_text("(kicad_pcb)", encoding="utf-8")
    extra = [flag] + ([str(seed)] if flag == "--seed" else [])
    code, text = route(tmp_path, env, "--router", "tracewright", *extra)
    assert code == 2, text
    assert f"design --router tracewright cannot take {flag}: it reads the board, not a DSN" in text
    assert board_calls(tmp_path) == []


# ------------------------------------------------------------------ what is read back


@routes
def test_the_drc_of_the_written_board_is_the_verdict_and_the_routers_count_its_own(tmp_path):
    """Rule 9. The statistics file says 2 of 3 connections made: `1 unrouted` on the routed line, and
    KiCad's DRC of the written board names the open net C: exit 1 and a red last line in the DRC's
    words. The 2 counts agree, so no line sets them side by side."""
    env = tracewright(tmp_path, tracks=wires(["A", "B"]), total=3, routed=2)
    code, text = route(tmp_path, env, "--router", "tracewright")
    assert code == 1, text
    assert routed_line(text).startswith("routed: 2 segments, 0 vias, 1 unrouted")
    assert "  route: 1 unconnected; first C:" in text
    assert "design rows red: 1 unconnected." in text and "counted" not in text


@routes
def test_a_board_router_that_undercounts_what_it_joined_is_judged_by_the_drc(tmp_path):
    """Rule 9. The router draws A, B and C and says it joined 1 of 3. KiCad's DRC of the written board
    finds 0 unconnected: the route passes (exit 0), and 1 line names both counts and which one is the
    verdict, so no screen holds 2 open counts unexplained."""
    env = tracewright(tmp_path, total=3, routed=1)
    code, text = route(tmp_path, env, "--router", "tracewright")
    assert code == 0, text
    assert routed_line(text).startswith("routed: 3 segments, 0 vias, 2 unrouted")
    assert "  route: 0 unconnected" in text and "red" not in text
    assert (
        "  route: Tracewright counted 2 connection(s) not joined; the DRC finds 0, and the DRC's count is "
        "the verdict"
    ) in text


@routes
def test_the_same_input_gives_the_same_hashes_and_other_copper_another(tmp_path):
    """Rule 10. The `repeat:` line hashes what the router was handed (its version, the passes, the
    threads, the budget, the layers, the board and the project) and the copper it gave back. 2 runs of
    1 plan print 1 line; a run that gives other copper keeps the input's hash and changes the other."""
    env = tracewright(tmp_path)
    lines = []
    for plan in (None, None, wires(["A", "B", "C"])[::-1]):
        if plan is not None:
            env = tracewright(tmp_path, tracks=plan)
        code, text = route(tmp_path, env, "--router", "tracewright")
        assert code == 0, text
        lines.append(next(ln.strip() for ln in text.splitlines() if ln.startswith("  repeat: ")))
    assert lines[0] == lines[1] and lines[0].endswith("(the same input gives the same copper)")
    first, other = (re.match(r"repeat: input (\w+), session (\w+)", ln).groups() for ln in lines[1:])
    assert first[0] == other[0] and first[1] != other[1]


@routes
def test_a_run_that_ended_at_its_budget_says_a_second_run_may_differ(tmp_path):
    """Rule 10. `--timeout 200` is a budget of 150 s; statistics that say 150 s say the router was
    stopped by it and wrote its best board: the repeat line says so, and claims no repeat."""
    env = tracewright(tmp_path, seconds=150.0)
    code, text = route(tmp_path, env, "--router", "tracewright", "--timeout", 200)
    assert code == 0, text
    assert (
        "(the router stopped at its time budget: a second run may differ, and more time may join more)"
        in text
    )


@routes
def test_a_rule_the_routers_copper_breaks_is_named_with_its_count(tmp_path):
    """Rule 11. B's track is drawn 0.1 mm under R1's pad 2 of net A, inside the board's 0.2 mm
    clearance. Via's own DRC of the written board counts it: `route: N DRC error(s) (clearance N)`, a
    `router rule:` line that names the rule and the net and says it is the router's limit, exit 1."""
    d = board()
    box = d.pad_box("R1", "2")
    a, b = d.pad_at("R3", "2"), d.pad_at("R4", "1")
    near = (round((box.x1 + box.x2) / 2, 4), round(box.y2 + 0.1 + d.track_width / 2, 4))
    net = d.pcb_net_name("B")
    plan = wires(["A", "C"]) + [
        [net, "F.Cu", a[0], a[1], near[0], near[1], d.track_width],
        [net, "F.Cu", near[0], near[1], b[0], b[1], d.track_width],
    ]
    env = tracewright(tmp_path, tracks=plan, total=3, routed=3)
    code, text = route(tmp_path, env, "--router", "tracewright")
    assert code == 1, text
    assert re.search(r"^  route: \d+ DRC error\(s\) \(clearance \d+", text, re.MULTILINE), text
    line = next(ln for ln in text.splitlines() if ln.startswith("  router rule: "))
    assert re.match(
        r"  router rule: Tracewright's copper breaks clearance \d+ time\(s\) \(.*0\.2000 mm\)", line
    )
    assert "a rule Tracewright was handed; route with --router freerouting" in line and " on B: " in line
    assert "It is the router's limit, not the placement's; draw a net by hand only in a hand class" in line
    assert re.search(r"design rows red: \d+ DRC error\(s\) of the router's copper\.", text)


@routes
def test_an_error_of_the_designs_own_copper_is_counted_and_is_not_the_routers(tmp_path):
    """Rule 11. The same track under R1's pad, drawn by the design with d.track, and the router joins A
    and C cleanly: the DRC's errors are counted on the `route:` line, no `router rule:` line names them,
    and the route is not red for them (exit 0): the DRC gate judges the design's own copper."""
    design = tmp_path / "rows" / "design.py"
    design.parent.mkdir(parents=True)
    design.write_text(
        "import sys\n"
        f"sys.path.insert(0, {str(ROOT / 'tests')!r})\n"
        "from test_routers import board\n"
        "def build():\n"
        "    d = board()\n"
        "    box = d.pad_box('R1', '2')\n"
        "    near = (round((box.x1 + box.x2) / 2, 4), round(box.y2 + 0.1 + d.track_width / 2, 4))\n"
        "    d.track('B', [d.pad_at('R3', '2'), near, d.pad_at('R4', '1')])\n"
        "    return d\n",
        encoding="utf-8",
    )
    env = tracewright(tmp_path, tracks=wires(["A", "C"]), total=2, routed=2)
    code, text = route(tmp_path, env, "--router", "tracewright", design=design)
    assert code == 0, text
    assert re.search(r"^  route: [1-9]\d* DRC error\(s\) \(clearance \d+", text, re.MULTILINE), text
    assert "router rule:" not in text and "red" not in text


def rows_with(tmp_path: Path, *lines: str) -> Path:
    """A design file of the 3 rows with A drawn by hand, and `lines` of Python after it (on `d`)."""
    design = tmp_path / "rows" / "design.py"
    design.parent.mkdir(parents=True)
    body = "".join(f"    {line}\n" for line in lines)
    design.write_text(
        "import sys\n"
        f"sys.path.insert(0, {str(ROOT / 'tests')!r})\n"
        "from test_routers import board\n"
        f"def build():\n    d = board(track=True)\n{body}    return d\n",
        encoding="utf-8",
    )
    return design


@routes
def test_a_hand_track_split_where_the_router_joined_it_is_still_the_designs(tmp_path):
    """Rule 11. A hand track of B runs 0.1 mm from the hand track of A, inside the 0.2 mm clearance: the
    design's own error. The router adds a clean stub that joins A's track in its middle, which splits
    that track in 2, and KiCad names the second piece at the split, a point no hand track ends on. The
    piece lies along A's hand track: the error is counted and is not the router's (no `router rule:`
    line, and the red line names only B's hand track left open)."""
    design = rows_with(tmp_path, "d.track('B', [(112, 105.35), (113, 105.35)])")
    stub = [["/A", "F.Cu", 111.4, 105.0, 111.4, 104.0, 0.25]]
    env = tracewright(tmp_path, tracks=wires(["B", "C"]) + stub, total=2, routed=2)
    code, text = route(tmp_path, env, "--router", "tracewright", design=design)
    assert re.search(r"^  route: [1-9]\d* DRC error\(s\) \(clearance \d+", text, re.MULTILINE), text
    assert "router rule:" not in text and "of the router's copper" not in text, text
    assert code == 1 and "design rows red: 1 unconnected." in text, text


@routes
def test_a_router_track_that_starts_on_a_hand_tracks_end_is_the_routers(tmp_path):
    """Rule 11. B is drawn by hand from R3 to (113, 112); the router goes on from that end, 1 track up
    to 0.05 mm from A's hand track and 1 to R4. KiCad names the router's track at (113, 112), the hand
    track's end: by its length and its path it is the router's, so the error is a `router rule:` line
    and the route is red."""
    design = rows_with(tmp_path, "d.track('B', [d.pad_at('R3', '2'), (113, 112)])")
    mine = [
        ["/B", "F.Cu", 113, 112, 113, 105.3, 0.25],
        ["/B", "F.Cu", 113, 112, 119.175, 112, 0.25],
    ]
    env = tracewright(tmp_path, tracks=wires(["C"]) + mine, total=2, routed=2)
    code, text = route(tmp_path, env, "--router", "tracewright", design=design)
    assert code == 1, text
    assert "  router rule: Tracewright's copper breaks clearance" in text, text
    assert re.search(r"design rows red: .*\d+ DRC error\(s\) of the router's copper", text), text


def test_only_the_routers_own_copper_counts_as_a_rule_it_broke():
    """Rule 11. Of 3 errors in a DRC report, 1 names a track the design drew by hand (same net, same
    place), 1 names no track or via at all (2 pads), and 1 names a via the router added under a rule of
    the rule file: only the last is the router's, with its net, its count and `file_rule`."""

    def item(said: str, x: float, y: float) -> dict:
        return {"description": said, "pos": {"x": x, "y": y}}

    own = "Clearance violation (netclass 'Default' clearance 0.2000 mm; actual 0.1000 mm)"
    fabs = (
        "Hole clearance violation (rule 'fab: inner drill to copper 13 mil' clearance 0.3302 mm; "
        "actual 0.2865 mm)"
    )
    report = {
        "violations": [
            {
                "type": "clearance",
                "severity": "error",
                "description": own,
                "items": [
                    item("Track [/A] on F.Cu, length 8.0000 mm", 110.8, 105.0),
                    item("Pad 1 [/B] of R3 on F.Cu", 110, 112),
                ],
            },
            {
                "type": "clearance",
                "severity": "error",
                "description": own,
                "items": [
                    item("Pad 1 [/B] of R3 on F.Cu", 110, 112),
                    item("Pad 2 [/C] of R5 on F.Cu", 110, 113),
                ],
            },
            {
                "type": "hole_clearance",
                "severity": "error",
                "description": fabs,
                "items": [
                    item("Track [/A] on F.Cu, length 8.0000 mm", 110.8, 105.0),
                    item("Via [/C] on F.Cu - B.Cu", 115.0, 105.4),
                ],
            },
            {"type": "silk_overlap", "severity": "warning", "description": "Silkscreen overlap", "items": []},
        ]
    }
    hand = [("/A", (110.8, 105.0), (118.8, 105.0), 0.25, "F.Cu")]
    assert kicadgen.router_breaks(report, hand, []) == [
        {
            "kind": "hole_clearance",
            "rule": "rule 'fab: inner drill to copper 13 mil' clearance 0.3302 mm",
            "count": 1,
            "nets": ["C"],
            "file_rule": True,
        }
    ]
    assert kicadgen.drc_errors(report) == {"clearance": 2, "hole_clearance": 1}


CLASS_RULES = """(version 1)
# a comment (with brackets)
(rule "hv to logic 0.8 mm"
	(layer outer)
	(constraint clearance (min 0.8mm))
	(condition "A.NetClass != 'Default' && B.NetClass == 'Default'"))
(rule "lnk to lnk 1.1 mm"
	(constraint clearance (min 1.1mm))
	(condition "A.NetClass == 'LNK' && B.NetClass == 'LNK'"))
(rule "pads of 1 part"
	(constraint clearance (min 0.1mm))
	(condition "A.Type == 'Pad' && B.Type == 'Pad'"))
"""


@needs_libs
def test_a_rule_files_class_clearance_reaches_the_routers_copy_of_the_project(tmp_path, monkeypatch):
    """Rule 11. A board router reads the project's net classes and no rule file: a fab rule `A.NetClass
    != 'Default' && B.NetClass == 'Default'` at 0.8 mm was broken 13 times on a driver whose classes
    ask 0.2 mm. The router's copy of the project holds each class a rule's condition names at the rule's
    clearance (HV 0.8 mm; LNK 1.1 mm, the larger of its 2 rules), never the Default class, and the
    design's own project keeps its classes; the summary names each class raised."""
    rules = tmp_path / "lark.kicad_dru"
    rules.write_text(CLASS_RULES, encoding="utf-8")
    d = board()
    d.fab = str(rules)
    d.net_class("HV", ["A"], clearance=0.2)
    d.net_class("LNK", ["B"], clearance=0.3)
    assert d.router_class_clearances() == {
        "HV": (0.8, "hv to logic 0.8 mm"),
        "LNK": (1.1, "lnk to lnk 1.1 mm"),
    }

    def clearances(project: str) -> dict[str, float]:
        return {c["name"]: c["clearance"] for c in json.loads(project)["net_settings"]["classes"]}

    _board, handed = d.router_board()
    assert clearances(handed) == {"Default": d.clearance, "HV": 0.8, "LNK": 1.1}
    assert clearances(d.project()) == {"Default": d.clearance, "HV": 0.2, "LNK": 0.3}
    standin_env(tmp_path, monkeypatch)
    said = kicadgen.route(d, tmp_path / "build", router="tracewright")
    assert said["raised_classes"] == {"HV": 0.8, "LNK": 1.1}
    assert clearances(board_calls(tmp_path)[0]["project"]) == {"Default": d.clearance, "HV": 0.8, "LNK": 1.1}


# ------------------------------------------------------------------ --router auto


def test_auto_picks_by_the_connections_the_router_must_make(tmp_path, monkeypatch):
    """Rule 12. With both routers there: a board that asks fewer than AUTO_CONNECTIONS connections takes
    FreeRouting first and the board router after it; one at the line or above takes the board router
    first and FreeRouting only where it fails. Without the board router, FreeRouting alone; `--order`
    and `--seed` take FreeRouting alone."""
    exe = stand_in(tmp_path / "tracewright", "print('tracewright 0.1.1')\n")
    jar = tmp_path / "freerouting.jar"
    jar.write_text("", encoding="utf-8")
    fr = routers.ROUTERS["freerouting"]
    monkeypatch.setattr(routers.Router, "absent", lambda self: "")
    monkeypatch.setenv("TRACEWRIGHT", str(exe))
    line = routers.AUTO_CONNECTIONS
    assert routers.auto_choice(line - 1)[:2] == ("freerouting", "tracewright")
    assert routers.auto_choice(line)[:2] == ("tracewright", "freerouting")
    assert routers.auto_choice(line)[2] == (
        f"Tracewright: a dense board ({line} connections to make; dense from {line}), {fr.label} if it fails"
    )
    assert routers.auto_choice(line, order=True)[:2] == ("freerouting", "")
    assert routers.auto_choice(line, seed=True)[:2] == ("freerouting", "")
    monkeypatch.setenv("TRACEWRIGHT", str(tmp_path / "none"))
    first, second, why = routers.auto_choice(line)
    assert (first, second) == ("freerouting", "") and why == (
        f"{fr.label} alone: Tracewright is not installed ({line} connections to make); "
        f"`{routers.tracewright_install()}` installs it"
    )


def dense_design(tmp_path: Path) -> Path:
    """A design that asks routers.AUTO_CONNECTIONS connections: 1 net, N, on pad 1 of that many + 1
    resistors in 4 columns, each pad 2 on a net of its own."""
    path = tmp_path / "dense" / "design.py"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        "import sys, uuid\n"
        f"sys.path.insert(0, {str(ROOT / 'tools')!r})\n"
        f"sys.path.insert(0, {str(ROOT / 'tests')!r})\n"
        "import kicadgen, routers\n"
        "from test_routers import R0603\n"
        "def build():\n"
        "    box = (100.0, 100.0, 160.0, 160.0)\n"
        "    d = kicadgen.Design(name='rows', namespace=uuid.UUID(int=6061), outline=box)\n"
        "    for i in range(routers.AUTO_CONNECTIONS + 1):\n"
        "        x, y = 105.0 + 14.0 * (i % 4), 103.0 + 3.0 * (i // 4)\n"
        "        sch = (30 + 30 * (i % 4), 20 + 10 * (i // 4))\n"
        "        d.add(f'R{i + 1}', 'Device:R', '1k', R0603, sch_at=sch,\n"
        "              pcb_at=(x, y), nets={'1': 'N', '2': f'P{i + 1}'})\n"
        "    return d\n",
        encoding="utf-8",
    )
    return path


@routes
def test_auto_on_a_dense_board_falls_back_to_freerouting_where_the_board_router_fails(tmp_path):
    """Rule 12. A dense board takes the board router first. Where it is present but fails (exit 3, as a
    Tracewright that states its version and crashes when it routes), FreeRouting routes the board, as it
    did before auto was the default: no board router failure leaves a board unrouted that FreeRouting
    would have routed."""
    design = dense_design(tmp_path)
    assert kicadgen.load_design(design).route_load() == routers.AUTO_CONNECTIONS
    env = tracewright(tmp_path, env=standin(tmp_path, ses=session([])), exit=3)
    code, text = route(tmp_path, env, design=design)
    assert (
        f"  router: auto took Tracewright: a dense board ({routers.AUTO_CONNECTIONS} connections to make; "
        f"dense from {routers.AUTO_CONNECTIONS}), FreeRouting 1.9.0 if it fails; it failed (Tracewright "
        "exited 3"
    ) in text
    assert "; then FreeRouting 1.9.0" in text
    assert len(board_calls(tmp_path)) == 1 and len(calls(tmp_path)) == 1
    assert routed_line(text).startswith("routed: "), text
    assert (tmp_path / "out" / "rows.kicad_pcb").is_file()


@routes
def test_auto_on_a_dense_board_does_not_run_freerouting_after_a_board_router_that_routed(tmp_path):
    """Rule 12. The board router routes the dense board and leaves connections open: FreeRouting is its
    fallback only, so it does not run, and the board router's route stands."""
    design = dense_design(tmp_path)
    env = tracewright(tmp_path, env=standin(tmp_path, ses=session([])), tracks=[], total=60, routed=0)
    code, text = route(tmp_path, env, design=design)
    assert code == 1, text
    assert "FreeRouting 1.9.0 if it fails\n" in text or "FreeRouting 1.9.0 if it fails" in text
    assert "then FreeRouting" not in text
    assert len(board_calls(tmp_path)) == 1 and calls(tmp_path) == []


@needs_libs
def test_the_connections_to_make_leave_out_pours_hand_classes_and_drawn_nets():
    """Rule 12. The 3 rows ask 3 connections. A net with a pour, a net of a hand class and a net with a
    track drawn on it are not the router's to make from nothing: each takes 1 off."""
    assert board().route_load() == 3
    assert board(zone=True).route_load() == 2
    assert board(track=True).route_load() == 2
    d = board()
    d.net_class("Drawn", ["B"], route="hand")
    assert d.route_load() == 2


@routes
def test_auto_without_the_board_router_routes_with_freerouting_and_says_so(tmp_path):
    """Rule 12. No Tracewright: `--router auto` is FreeRouting 1.9.0's route, with 1 line that says
    which router ran, why, and the command that installs Tracewright."""
    env = standin(tmp_path, ses=session(["A", "B", "C"]))
    env["TRACEWRIGHT"] = str(tmp_path / "none")
    code, text = route(tmp_path, env, "--router", "auto")
    assert code == 0, text
    assert (
        "  router: auto took FreeRouting 1.9.0 alone: Tracewright is not installed (3 connections to make); "
        f"`{routers.tracewright_install()}` installs it"
    ) in text
    assert routed_line(text).startswith("routed: 3 segments, 0 vias")
    assert len(calls(tmp_path)) == 1


@routes
def test_auto_keeps_freeroutings_route_when_it_left_nothing_open(tmp_path):
    """Rule 12. FreeRouting joins all 3: the board router is never started."""
    env = tracewright(tmp_path, env=standin(tmp_path, ses=session(["A", "B", "C"])))
    code, text = route(tmp_path, env, "--router", "auto")
    assert code == 0, text
    assert "  router: auto took FreeRouting 1.9.0 first: 3 connections to make, below the" in text
    assert len(calls(tmp_path)) == 1 and board_calls(tmp_path) == []


@routes
def test_auto_runs_the_board_router_after_freerouting_left_a_connection_open(tmp_path):
    """Rule 12. FreeRouting's session joins A and B; the DRC counts C open. The board router then routes
    the design from its hand copper alone, not on FreeRouting's tracks, joins all 3, and its board is
    the one written: 0 unconnected, exit 0, and the line says both ran and why."""
    env = tracewright(tmp_path, env=standin(tmp_path, ses=session(["A", "B"])))
    code, text = route(tmp_path, env, "--router", "auto")
    assert code == 0, text
    assert "it left 1 connection(s) open; then Tracewright" in text
    [call] = board_calls(tmp_path)
    assert "(segment" not in call["board"]
    assert "  route: 0 unconnected" in text and "red" not in text
    assert len(kicadgen.board_copper(tmp_path / "out" / "rows.kicad_pcb")["segments"]) == 3


@routes
def test_auto_keeps_the_first_route_when_the_board_router_is_no_better(tmp_path):
    """Rule 12. FreeRouting joins A and B (1 open); the board router joins A alone (2 open). The first
    route stands: its board is written again, with its 2 tracks, and the line says so."""
    env = tracewright(
        tmp_path, env=standin(tmp_path, ses=session(["A", "B"])), tracks=wires(["A"]), total=3, routed=1
    )
    code, text = route(tmp_path, env, "--router", "auto")
    assert code == 1, text
    assert "Tracewright left 2 open with 0 DRC error(s), no better: the first route stands" in text
    assert routed_line(text).startswith("routed: 2 segments, 0 vias")
    assert "  route: 1 unconnected; first C:" in text
    assert len(kicadgen.board_copper(tmp_path / "out" / "rows.kicad_pcb")["segments"]) == 2


@routes
def test_auto_keeps_the_first_route_when_the_board_router_fails(tmp_path):
    """Rule 12. FreeRouting joins A and B (1 open); the board router then exits 3 and writes nothing.
    FreeRouting's board is the one on disk, so its route stands with its own lines and verdict (1
    unconnected, exit 1), and the `router:` line says the second router failed."""
    env = tracewright(tmp_path, env=standin(tmp_path, ses=session(["A", "B"])), exit=3)
    code, text = route(tmp_path, env, "--router", "auto")
    assert code == 1, text
    assert "it left 1 connection(s) open; Tracewright failed (Tracewright exited 3" in text
    assert "): the first route stands" in text and "route failed" not in text
    assert routed_line(text).startswith("routed: 2 segments, 0 vias")
    assert "  route: 1 unconnected; first C:" in text and "design rows red: 1 unconnected." in text
    assert len(kicadgen.board_copper(tmp_path / "out" / "rows.kicad_pcb")["segments"]) == 2


@routes
def test_auto_takes_the_board_the_drc_finds_joined_over_the_routers_own_count(tmp_path):
    """Rule 12. FreeRouting joins A and B (the DRC finds C open); the board router draws all 3 and says
    it joined 1 of 3. The choice reads KiCad's count, 0, not the router's 2: the board router's board
    is written and the route passes."""
    env = tracewright(tmp_path, env=standin(tmp_path, ses=session(["A", "B"])), total=3, routed=1)
    code, text = route(tmp_path, env, "--router", "auto")
    assert code == 0, text
    assert "it left 1 connection(s) open; then Tracewright" in text and "no better" not in text
    assert "  route: 0 unconnected" in text
    assert len(kicadgen.board_copper(tmp_path / "out" / "rows.kicad_pcb")["segments"]) == 3


@routes
def test_auto_writes_the_first_route_again_when_the_board_router_fails_in_a_later_round(tmp_path):
    """Rule 12. FreeRouting joins A and B (1 open). The board router's first round joins all 3, the
    write finds an island (a design that says so), a via is reserved, and its second round fails. The
    first route stands, and the board on disk is the first route's, as the lines and the verdict say:
    2 tracks, C open, no island."""
    design = tmp_path / "rows" / "design.py"
    design.parent.mkdir(parents=True)
    design.write_text(
        "import sys\n"
        f"sys.path.insert(0, {str(ROOT / 'tests')!r})\n"
        "from test_routers import board\n"
        "def build():\n"
        "    d = board()\n"
        "    own, seen = d.write, []\n"
        "    def write(out_dir):\n"
        "        files = own(out_dir)\n"
        "        if len({s[0] for s in d.segments}) == 3 and not seen:\n"
        "            seen.append(1)\n"
        "            d.islands = [['R1.2']]\n"
        "        return files\n"
        "    d.write = write\n"
        "    d.reserve_vias = lambda pads, *a, **k: 1\n"
        "    return d\n",
        encoding="utf-8",
    )
    env = tracewright(tmp_path, env=standin(tmp_path, ses=session(["A", "B"])), fail_on_call=2)
    code, text = route(tmp_path, env, "--router", "auto", design=design)
    assert code == 1, text
    assert len(board_calls(tmp_path)) == 2
    assert "Tracewright failed (Tracewright exited 3" in text and "): the first route stands" in text
    assert routed_line(text).startswith("routed: 2 segments, 0 vias")
    assert "  route: 1 unconnected; first C:" in text and "island:" not in text
    assert len(kicadgen.board_copper(tmp_path / "out" / "rows.kicad_pcb")["segments"]) == 2


@routes
def test_auto_hands_no_seed_where_the_board_router_is_here_and_says_so(tmp_path):
    """Rule 12. `--router auto --seed <board>` routed a copied board with FreeRouting alone, held to its
    seed, and left 2 open where the same design without the seed routed to 0 (review of 2026-12-10).
    Where Tracewright is here, auto uses no seed: 1 `seed: not used:` line says why and how to route
    from one, FreeRouting is handed a DSN with no seeded wiring, and auto picks as without a seed."""
    env = standin(tmp_path, ses=session(["A", "B", "C"]))
    env["TRACEWRIGHT"] = str(tmp_path / "none")
    code, text = route(tmp_path, env, "--router", "freerouting")
    assert code == 0, text
    seed = tmp_path / "seed.kicad_pcb"
    seed.write_bytes((tmp_path / "out" / "rows.kicad_pcb").read_bytes())
    env = tracewright(tmp_path, env=standin(tmp_path, ses=session(["A", "B", "C"])))
    code, text = route(tmp_path, env, "--router", "auto", "--seed", seed)
    assert code == 0, text
    assert (
        "  seed: not used: --router auto hands no router a seed: Tracewright reads the board and repeats "
        "itself; route with --router freerouting to route from it"
    ) in text
    assert "  router: auto took FreeRouting 1.9.0 first: 3 connections to make" in text
    assert "(wire" not in calls(tmp_path)[-1]["dsn"] and "  seed: 3 tracks" not in text


def test_the_budget_leaves_a_quarter_of_the_limit_for_the_routers_closing_steps():
    """Rule 2. The router is told three quarters of the time limit, and 10 s less on a short one: with
    95 s of 100 s Tracewright was still writing a 176-part board when Via stopped it."""
    assert [TW.budget(t) for t in (900, 600, 100, 30, 5)] == [675, 450, 75, 20, 1]


# ------------------------------------------------------------------ doctor


@pytest.mark.engine  # doctor asks every engine for its version (tools/ci/engine_marker.py)
def test_doctor_degrades_without_tracewright_unless_the_installer_left_it_out(tmp_path):
    """`workcenter doctor` names tracewright with where it is looked for. Every installer puts it there,
    so absent it degrades Via, as an absent FreeRouting does, and its line names the command that
    installs it; where the installer recorded that it was told to leave it out, the row is advisory.
    Present, the row is ok with the version it states."""
    env = dict(os.environ, WORKCENTER_ROOT=str(tmp_path))
    env.pop("TRACEWRIGHT", None)

    def doctor() -> dict:
        proc = subprocess.run(
            [sys.executable, str(CLI), "--json", "doctor"],
            capture_output=True,
            text=True,
            env=env,
            check=False,
        )
        return json.loads(proc.stdout)

    said = doctor()
    row = said["checks"]["tracewright"]
    assert row["ok"] is False and "advisory" not in row, row
    assert row["path"] == str(tmp_path / "tracewright" / "bin" / "tracewright")
    assert "tracewright" in said["degraded"]
    assert row["line"].endswith(f"; `{routers.tracewright_install()}` installs it")
    (tmp_path / "tracewright").mkdir()
    (tmp_path / "tracewright" / "skipped").write_text("INSTALL_TRACEWRIGHT=0\n", encoding="utf-8")
    said = doctor()
    row = said["checks"]["tracewright"]
    assert row["ok"] is False and row["advisory"] is True and "tracewright" not in said["degraded"], row
    assert "the installer was told to leave it out" in row["why"]
    env = tracewright(tmp_path, env=env, version="0.1.1")
    row = doctor()["checks"]["tracewright"]
    assert row["ok"] is True and row["version"] == "0.1.1" and row["path"] == env["TRACEWRIGHT"], row


# ------------------------------------------------------------------ padstack names


@needs_libs
def test_no_padstack_name_holds_a_decimal_point_and_2_sizes_keep_2_padstacks():
    """FreeRouting's DSN reader drops `\\.\\d+` from a padstack's name, and fastroute 0.2.0, which ports
    it, keys its padstacks by what is left: Via's `Pad_roundrect_0.54x0.64_SMD` (an 0402's pad) and
    `Pad_roundrect_0.8x0.95_SMD` (an 0603's) were 1 padstack to it, and it routed into pads. The names
    hold whole micrometres: an 0402 and an 0603 keep 2 padstacks, also after that rule."""
    d = board()
    d.add("R9", "Device:R", "1k", "Resistor_SMD:R_0402_1005Metric", sch_at=(30, 100), pcb_at=(115.0, 122.5),
          nets={"1": "A", "2": "B"})  # fmt: skip
    names = re.findall(r'\(padstack "([^"]+)"', d.dsn())
    pads = [n for n in names if n.startswith("Pad_")]
    assert len(pads) == 2 and all("." not in n for n in names), names
    assert len({re.sub(r"\.\d+", "", n) for n in names}) == len(names)
    assert {n.rsplit("_", 1)[0] for n in pads} == {"Pad_rect_540x640_um", "Pad_rect_800x950_um"}, pads


@needs_libs
def test_2_pads_that_differ_below_a_micrometre_keep_2_padstacks():
    """A second 0603 whose pads are 0.0004 mm wider rounds to the same name; its shape differs (0.1 um
    units in the DSN), so it takes the name with `_2` and the first pad's shape is not written over."""
    d = board()
    d.add("R9", "Device:R", "1k", R0603, sch_at=(30, 100), pcb_at=(115.0, 122.5), nets={"1": "A", "2": "B"})
    part = next(p for p in d.parts if p.ref == "R9")
    part.footprint = copy.deepcopy(part.footprint)
    part.footprint.name += "_wide"
    for pad in part.footprint.pads:
        pad.w += 0.0004
    dsn = d.dsn()
    names = re.findall(r'\(padstack "(Pad_[^"]+)"', dsn)
    assert names == ["Pad_rect_800x950_um_SMD", "Pad_rect_800x950_um_SMD_2"], names
    bodies = [dsn.split(f'(padstack "{n}"')[1].split("(attach")[0] for n in names]
    assert "-4000 -4750 4000 4750" in bodies[0] and "-4002 -4750 4002 4750" in bodies[1]


# ------------------------------------------------------------------ Tracewright itself


def cli(design: Path, out: Path, router: str, *extra: object) -> tuple[int, dict]:
    proc = subprocess.run(
        [sys.executable, str(CLI), "--json", "design", str(design), "--route", "--router", router,
         "--out", str(out), *map(str, extra)],
        capture_output=True, text=True, check=False, timeout=900,
        env={**os.environ, "PYTHONDONTWRITEBYTECODE": "1"},
    )  # fmt: skip
    return proc.returncode, json.loads(proc.stdout)


@engine(needs_libs, needs_tracewright)
def test_tracewright_routes_the_3_rows_and_the_drc_finds_nothing(tmp_path):
    """The 3 rows with Tracewright itself: it joins the 3 connections, its statistics count 0 open, and
    KiCad's DRC of the board Via writes has 0 unconnected items and 0 errors."""
    code, said = cli(design_file(tmp_path), tmp_path / "out", "tracewright")
    assert code == 0, said
    r = said["route"]
    assert (r["unrouted"], r["unconnected"], r["errors"], r["rule_breaks"]) == (0, 0, {}, [])
    assert r["router"] == "tracewright" and r["version"]


@engine(needs_libs, needs_tracewright, needs_freerouting)
def test_the_dense_board_is_left_open_by_freerouting_and_finished_by_tracewright(tmp_path):
    """tests/boards/route_dense.py (fan-bulb v0.1's brain board without its hand copper, 72 connections
    to make): FreeRouting 1.9.0 leaves connections of it open; Tracewright joins every one with 0 DRC
    errors. `--router auto` takes Tracewright for it without running FreeRouting first, says why, and
    writes the same board as `--router tracewright`, byte for byte: a second run repeats the first."""
    assert kicadgen.load_design(DENSE).route_load() == 72
    code, said = cli(DENSE, tmp_path / "fr", "freerouting", "--timeout", 600)
    assert code == 1 and said["route"]["unconnected"] > 0, said["route"]
    boards = []
    for router in ("tracewright", "auto"):
        code, said = cli(DENSE, tmp_path / router, router)
        r = said["route"]
        assert code == 0, r
        assert (r["router"], r["unrouted"], r["unconnected"], r["errors"]) == ("tracewright", 0, 0, {}), r
        assert r["budget"] is False and r["rule_breaks"] == []
        boards.append(hashlib.sha256(Path(r["board"]).read_bytes()).hexdigest())
    assert boards[0] == boards[1]
    assert (
        r["auto"]
        == "Tracewright: a dense board (72 connections to make; dense from 60), FreeRouting 1.9.0 if it fails"
    )


# ------------------------------------------------------------------ no via under the legend


def under_legend(keep: bool = True) -> kicadgen.Design:
    """A front resistor and a back resistor 10 mm apart, joined by net A, which needs 1 via, under a text
    6 mm high that covers both parts and everything between them; the board is free below the text.
    `keep=False`: the design as it was routed before the keep-off (no area is handed to the router)."""
    import uuid

    d = kicadgen.Design(name="legend", namespace=uuid.UUID(int=7171), outline=(100.0, 100.0, 130.0, 125.0))
    d.add("R1", "Device:R", "1k", R0603, sch_at=(30, 30), pcb_at=(110.0, 106.0), nets={"1": "P1", "2": "A"})
    d.add("R2", "Device:R", "1k", R0603, sch_at=(60, 30), pcb_at=(120.0, 106.0), nets={"1": "A", "2": "P2"},
          pcb_layer="B.Cu")  # fmt: skip
    d.place_designators = True  # each designator is laid again after the route: none gets an area
    d.text("VIAVIA", 115.0, 106.0, size=6.0, thickness=0.5)
    if not keep:
        d.legend_keepoffs = lambda: []
    return d


def under_legend_file(tmp_path: Path, keep: bool) -> Path:
    path = tmp_path / f"legend-{keep}" / "design.py"
    path.parent.mkdir(parents=True)
    path.write_text(
        "import sys\n"
        f"sys.path.insert(0, {str(ROOT / 'tests')!r})\n"
        "from test_boardrouter import under_legend\n"
        f"def build():\n    return under_legend({keep!r})\n",
        encoding="utf-8",
    )
    return path


def holes_under_the_text(pcb: Path) -> list[tuple[float, float]]:
    """The vias of a written board whose hole enters the box of the text, as the legend check holds it
    (tools/legend.py `overlap`: a text's box against the square round a via's drill)."""
    [area] = under_legend().legend_keepoffs()
    x1, y1, x2, y2 = area["box"]
    return [
        at
        for _net, at, _size, drill in kicadgen.board_copper(pcb)["vias"]
        if at[0] + drill / 2 > x1
        and at[0] - drill / 2 < x2
        and at[1] + drill / 2 > y1
        and at[1] - drill / 2 < y2
    ]


@needs_libs
def test_a_router_is_handed_a_via_keep_off_under_each_text_and_the_board_holds_none():
    """Rule 13. The legend check fails a text whose box a via's hole enters. The text's box, drawn in by
    0.6 / (2 sqrt 2) - 0.3 / 2 = 0.0621 mm for the default via, is a rule area with vias forbidden and
    tracks allowed in the board router's copy, and a `via_keepout` in the DSN; the design's own board
    has neither. The 2 designators get none: the placer lays them again after the route."""
    d = under_legend()
    [area] = d.legend_keepoffs()
    assert area["what"] == 'text "VIAVIA"' and area["vias_only"] is True
    x1, y1, x2, y2 = area["box"]
    assert x1 < 109.0 and x2 > 121.0 and y1 < 103.5 and y2 > 108.5  # both parts and the way between
    (ax1, ay1), (ax2, _), (_, ay2), _ = area["polygon"]
    for drawn_in in (ax1 - x1, ay1 - y1, x2 - ax2, y2 - ay2):
        assert 0.0619 < round(drawn_in, 6) <= 0.0621, drawn_in
    handed, _project = d.router_board()
    zone = handed.split('(name "legend keep-off 1")')[1].split("(polygon")[0]
    assert "(tracks allowed)" in zone and "(vias not_allowed)" in zone
    [line] = [ln for ln in d.dsn().splitlines() if "via_keepout" in ln]
    u = 10000
    corner = f"{round(ax1 * u)} {round(-ay1 * u)}"
    assert line.startswith(f'    (via_keepout "legend keep-off 1" (polygon F.Cu 0 {corner} ')
    assert "legend keep-off" not in d.board() and d.keepouts == []
    assert "via_keepout" not in under_legend(keep=False).dsn()


@needs_libs
def test_a_designator_that_stays_where_it_is_gets_an_area_and_a_narrow_box_keeps_its_middle():
    """Rule 13. Without the placer every designator on the silkscreen stays where the library puts it:
    each gets an area. A board whose every via has a 0.6 mm ring would draw a 1.15 mm high box in to
    nothing: its middle stays, 0.01 mm high, so no via's centre stands on the text."""
    d = board()
    assert [k["what"] for k in d.legend_keepoffs()] == [f"designator R{n}" for n in range(1, 7)]
    d.via_size, d.via_drill = 3.0, 0.3
    area = d.legend_keepoffs()[0]
    (px1, py1), _, (px2, py2), _ = area["polygon"]
    assert 0.01 <= round(py2 - py1, 4) <= 0.0102 and px2 - px1 > 0.2
    d.place_designators = True
    assert d.legend_keepoffs() == []


@needs_libs
def test_a_via_clear_of_the_area_at_a_corner_is_clear_of_the_text():
    """Rule 13. A router keeps a via's copper out of the area; the legend check keeps the square round
    its hole out of the text's box. A via that stands off a corner of the area diagonally, its copper
    0.005 mm clear of it (0.6 / 0.3 mm at (116.7484, 117.9157) beside a 1.5 mm text "V2" at (115, 117)),
    put its hole 0.084 mm into the box of an area drawn in by the ring. Now that via touches the area,
    and every via whose copper clears the area, at each corner and each edge, clears the text."""
    import legend

    d = under_legend()
    d.text("V2", 115.0, 117.0, size=1.5, thickness=0.2)
    area = next(k for k in d.legend_keepoffs() if k["what"] == 'text "V2"')
    poly, box = area["polygon"], area["box"]
    size, drill = d.via_size, d.via_drill

    def keeps_out(x: float, y: float) -> bool:
        # Design.keepout_at, the test every via Via places passes, on this area alone.
        return kicadgen.Design.keepout_at(SimpleNamespace(keepouts=[area]), x, y, size / 2) is not None

    def hole(x: float, y: float) -> tuple[float, float, float, float]:
        return (x - drill / 2, y - drill / 2, x + drill / 2, y + drill / 2)

    assert keeps_out(116.7484, 117.9157)
    assert legend.overlap(box, hole(116.7484, 117.9157)) is not None
    (x1, y1), (x2, _), (_, y2), _ = poly
    reach = size / 2 + 0.0005
    for cx, cy, sx, sy in ((x1, y1, -1, -1), (x2, y1, 1, -1), (x2, y2, 1, 1), (x1, y2, -1, 1)):
        for step in range(91):
            th = math.radians(step)
            x, y = cx + sx * reach * math.cos(th), cy + sy * reach * math.sin(th)
            assert not keeps_out(x, y), (x, y)
            assert legend.overlap(box, hole(x, y)) is None, (x, y, step)
    for x, y in (((x1 + x2) / 2, y1 - reach), ((x1 + x2) / 2, y2 + reach), (x1 - reach, (y1 + y2) / 2)):
        assert not keeps_out(x, y) and legend.overlap(box, hole(x, y)) is None


@needs_libs
def test_via_s_own_vias_keep_out_from_under_a_text_too():
    """Rule 13. A via Via places itself is a via to the legend check too. C is poured; a via reserved
    beside R5's pad 2 (an island's pad) goes to its first free spot, 0.1 mm below the pad, unless a
    text lies there: with a text over that spot it takes another spot clear of the text's area. The
    stitch search (tools/kicadchild.py) is handed each text's area among its keepouts."""
    free = board(zone=True)
    assert free.reserve_vias(["R5.2"]) == 1
    first = free.vias[-1][1]
    d = board(zone=True)
    d.place_designators = True
    d.text("ST", first[0], first[1], size=1.0, thickness=0.15)
    [area] = d.legend_keepoffs()
    assert kicadgen._area_at([area], *first, d.via_size / 2) is not None
    assert d.reserve_vias(["R5.2"]) == 1
    net, at, size, _drill = d.vias[-1]
    assert net == d.pcb_net_name("C") and at != first
    assert kicadgen._area_at([area], *at, size / 2) is None
    keepouts = kicadgen._stitch_request(d, Path("x"))["keepouts"]
    assert [k["name"] for k in keepouts] == ["legend keep-off 1"]
    assert keepouts[0]["polygon"] == [list(p) for p in area["polygon"]]


@routes
def test_an_open_connection_names_the_text_in_its_way_and_the_other_fix(tmp_path):
    """Rule 13. The router joins nothing: A stays open, and its 2 ends lie under the text. 1 `legend:`
    line names the text and says it can be moved."""
    env = tracewright(tmp_path, tracks=[], total=1, routed=0)
    code, text = route(tmp_path, env, "--router", "tracewright", design=under_legend_file(tmp_path, True))
    assert code == 1, text
    assert (
        '  legend: the router places no via under a text of the legend, and text "VIAVIA" lie(s) on the '
        "way of an open connection: move the text (d.text, d.designator) if no placement joins it"
    ) in text
    assert "0 keep-off area(s) round holes without copper and 1 under texts of the legend" in text
    # Its `open:` line says nothing of --seed, which a board router does not take.
    assert "  open: A " in text and "--seed" not in text, text


@pytest.mark.parametrize(
    "router",
    [
        pytest.param("freerouting", marks=engine(needs_libs, needs_freerouting)),
        pytest.param("tracewright", marks=engine(needs_libs, needs_tracewright)),
    ],
)
def test_the_route_puts_a_via_under_the_text_without_the_keep_off_and_none_with_it(tmp_path, router):
    """Rule 13. Net A needs 1 via and both its pads lie under the text. Without the keep-off the router
    drops the via under the text, which the legend check fails; with it the via stands clear of the
    text's box, the connection is made, and the board Via writes holds no keep-off area."""
    code, said = cli(under_legend_file(tmp_path, False), tmp_path / "without", router)
    assert code == 0 and said["route"]["unconnected"] == 0, said["route"]
    assert holes_under_the_text(Path(said["route"]["board"])) != []
    code, said = cli(under_legend_file(tmp_path, True), tmp_path / "with", router)
    assert code == 0 and said["route"]["unconnected"] == 0, said["route"]
    pcb = Path(said["route"]["board"])
    assert kicadgen.board_copper(pcb)["vias"] != [] and holes_under_the_text(pcb) == []
    assert "legend keep-off" not in pcb.read_text(encoding="utf-8")


# ------------------------------------------------------------------ the guard, the limit, the kept route


def standin_env(tmp_path: Path, monkeypatch, **plan) -> None:
    """The stand-in as Tracewright for a kicadgen.route() call in this process."""
    for key, value in tracewright(tmp_path, {}, **plan).items():
        monkeypatch.setenv(key, value)


@needs_libs
def test_hand_copper_the_guard_names_is_refused_before_a_board_router_starts(tmp_path, monkeypatch):
    """Rule 14. A via on a net no pad carries is refused for Tracewright as for FreeRouting: RouteRefused
    before any file is written in build/route/tracewright/, and the router is never called."""
    standin_env(tmp_path, monkeypatch)
    d = board()
    d.vias.append(("NOPAD", (115.0, 103.0), 0.6, 0.3))
    with pytest.raises(kicadgen.RouteRefused) as refused:
        kicadgen.route(d, tmp_path / "build", router="tracewright")
    assert "net NOPAD: via at (115, 103) is on a net no pad carries" in refused.value.problems[0]
    assert board_calls(tmp_path) == [] and not (tmp_path / "build" / "tracewright").exists()


@needs_libs
def test_with_no_timeout_a_board_router_gets_the_limit_for_the_boards_size(tmp_path, monkeypatch):
    """Rule 14. `timeout=None` (design --route with no --timeout) is the limit routers.sane_seconds
    gives the board's connections, and the router's budget is three quarters of it, as with a limit
    given; a stop at it says where the limit came from."""
    standin_env(tmp_path, monkeypatch)
    d = board()
    kicadgen.route(d, tmp_path / "build", router="tracewright", timeout=None)
    limit = routers.sane_seconds(d.connections())
    assert option(board_calls(tmp_path)[0]["argv"], "--time") == str(TW.budget(limit))
    standin_env(tmp_path, monkeypatch, sleep=5)
    monkeypatch.setattr(routers, "sane_seconds", lambda n: 2)
    with pytest.raises(routers.RouterTimeout) as stopped:
        kicadgen.route(board(), tmp_path / "build", router="tracewright", timeout=None)
    assert "The limit is the one for a board of 3 connections" in str(stopped.value)


@needs_libs
def test_a_kept_board_route_is_read_again_only_for_the_same_router_input(tmp_path, monkeypatch):
    """Rule 15. With `reuse` the routed board is kept under the hash of what the router was handed: a
    second route of the same board reads it and calls no router, with the same copper and `reused`; a
    route with other threads, or by another version of the router, runs it again. Each run is a
    `route: tracewright` stage of the timing log."""
    import timings

    standin_env(tmp_path, monkeypatch)
    build = tmp_path / "build"
    before = len(timings.stages())
    first = kicadgen.route(board(), build, router="tracewright", reuse=True)
    again = kicadgen.route(board(), build, router="tracewright", reuse=True)
    assert len(board_calls(tmp_path)) == 1
    assert (first["reused"], again["reused"]) == (False, True)
    assert again["segments"] == first["segments"] == 3 and again["session"] == first["session"]
    assert [st["name"] for st in timings.stages()[before:]] == ["route: tracewright"]
    kicadgen.route(board(), build, router="tracewright", reuse=True, threads=2)
    assert len(board_calls(tmp_path)) == 2
    standin_env(tmp_path, monkeypatch, version="0.1.2")
    newer = kicadgen.route(board(), build, router="tracewright", reuse=True)
    assert newer["reused"] is False and newer["input"] != first["input"]
    assert len(board_calls(tmp_path)) == 3
    assert len(list((build / "sessions" / "tracewright").glob("*.kicad_pcb"))) == 3


@needs_libs
def test_a_route_that_ended_at_its_budget_is_not_kept(tmp_path, monkeypatch):
    """Rule 15. A run whose statistics say it used its whole budget may stop elsewhere next time: it is
    not kept, and the next route runs the router again."""
    standin_env(tmp_path, monkeypatch, seconds=10_000.0)
    for _ in range(2):
        said = kicadgen.route(board(), tmp_path / "build", router="tracewright", reuse=True)
        assert said["budget"] is True and said["reused"] is False
    assert len(board_calls(tmp_path)) == 2


def test_every_rule_around_a_board_router_has_its_test_here():
    """The autoroute skill's "The rules around a board router" numbers 15 rules; each must be held by a
    test of this file whose docstring starts `Rule N.`, as tests/test_routers.py holds the 20 rules
    around a DSN route."""
    skill = (ROOT / ".claude" / "skills" / "autoroute" / "SKILL.md").read_text(encoding="utf-8")
    section = skill.split("## The rules around a board router", 1)[1].split("\n## ", 1)[0]
    rules = {int(n) for n in re.findall(r"^(\d+)\. ", section, re.M)}
    assert rules == set(range(1, 16))
    held = set()
    for name, test in globals().items():
        if name.startswith("test_") and callable(test):
            match = re.match(r"Rule (\d+)\.", (test.__doc__ or "").strip())
            if match:
                held.add(int(match.group(1)))
    assert sorted(rules - held) == []
