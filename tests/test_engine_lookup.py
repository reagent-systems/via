"""Every engine Via starts is found by 1 lookup: tools/hostos.py's found_program over the platform's
candidates, the lookup doctor, the gates and autoroute use (M374).

`design --route` counted a route's open connections with kicadgen.drc_report, which asked
shutil.which of the bare name `kicad-cli`: PATH alone. On macOS and Windows KiCad's installer puts
kicad-cli in its bundle or its install folder, off PATH, so CI's desktop legs printed `route:
unconnected not counted: kicad-cli is not installed` on a machine whose doctor said `ok kicad-cli
10.0.8` (desktop smoke, route-default and route-tracewright, head 99cf230). The never-worse guard's
DRC of the board before ran through the same call.

The simulated layouts are tests/test_doctor_platforms.py's: sys.platform set to darwin or win32 in this
process, KiCad's bundle or install under the test's folder, a PATH that holds no kicad-cli. A stand-in
kicad-cli writes a DRC report and records its call. On win32 shutil.which asks `_winapi`, which Linux and
macOS lack; a stand-in answers that the working folder is never searched.
"""

from __future__ import annotations

import functools
import importlib.machinery
import json
import os
import shutil
import sys
import types
from pathlib import Path

import pytest
from conftest import engine, engine_absent, engine_program, linux_only, posix_only, stand_in

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools"))
import hostos  # noqa: E402
import kicadgen  # noqa: E402

CLI = ROOT / "tools" / "workcenter"
needs_libs = pytest.mark.skipif(
    not (kicadgen.SYMBOL_DIR / "Device.kicad_sym").is_file(),
    reason="KiCad symbol libraries are not installed",
)

# A board of no parts, and the same board with 1 track: 1 design (kicadgen.board_parts and board_frame
# are equal), 2 routes of it.
EMPTY = '(kicad_pcb (version 20250114) (generator "pcbnew"))\n'
TRACKED = (
    '(kicad_pcb (version 20250114) (generator "pcbnew")\n'
    '  (segment (start 0 0) (end 1 0) (width 0.2) (layer "F.Cu") (net 0))\n)\n'
)


@functools.cache
def load_cli():
    """tools/workcenter as a module, loaded once, on this system as it is."""
    loader = importlib.machinery.SourceFileLoader("workcenter_cli_engine_lookup", str(CLI))
    module = types.ModuleType(loader.name)
    module.__file__ = str(CLI)
    sys.modules[module.__name__] = module
    loader.exec_module(module)
    return module


def report_source(log: Path, unconnected: int) -> str:
    """A kicad-cli that writes a DRC report of `unconnected` open connections to its --output and
    appends its arguments to `log`."""
    item = {
        "description": "Missing connection between items",
        "items": [
            {"description": "Pad 1 [/A] of R1 on F.Cu", "pos": {"x": 1.0, "y": 2.0}},
            {"description": "Pad 2 [/A] of R2 on F.Cu", "pos": {"x": 3.0, "y": 2.0}},
        ],
    }
    report = {"violations": [], "unconnected_items": [item] * unconnected}
    return (
        "import json, sys\n"
        f"with open({str(log)!r}, 'a', encoding='utf-8') as fh:\n"
        "    fh.write(json.dumps(sys.argv[1:]) + '\\n')\n"
        "out = sys.argv[sys.argv.index('--output') + 1]\n"
        "with open(out, 'w', encoding='utf-8') as fh:\n"
        f"    json.dump({report!r}, fh)\n"
    )


def calls(log: Path) -> list[list[str]]:
    if not log.is_file():
        return []
    return [json.loads(line) for line in log.read_text(encoding="utf-8").splitlines()]


def no_kicad_on_path(tmp_path: Path, monkeypatch) -> None:
    """PATH is 1 empty folder, and no variable names a kicad-cli."""
    (tmp_path / "bin").mkdir(exist_ok=True)
    monkeypatch.setenv("PATH", str(tmp_path / "bin"))
    monkeypatch.delenv("KICAD_CLI", raising=False)


def macos(tmp_path: Path, monkeypatch) -> Path:
    """KiCad's bundle in a made-up /Applications: kicad-cli in Contents/MacOS, where its installer puts
    it (hostos.MAC_APP)."""
    app = tmp_path / "Applications" / "KiCad" / "KiCad.app"
    monkeypatch.setattr(hostos, "MAC_APP", app)
    return app / "Contents" / "MacOS" / "kicad-cli"


def windows(tmp_path: Path, monkeypatch) -> Path:
    """KiCad's machine install under a made-up Program Files: bin\\kicad-cli.exe (hostos._win_installs)."""
    monkeypatch.setenv("ProgramFiles", str(tmp_path / "pf"))
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path / "local"))
    monkeypatch.setenv("PATHEXT", ".EXE")
    monkeypatch.setattr(
        shutil,
        "_winapi",
        types.SimpleNamespace(NeedCurrentDirectoryForExePath=lambda c: False),
        raising=False,
    )
    return tmp_path / "pf" / "KiCad" / "10.0" / "bin" / "kicad-cli.exe"


LAYOUTS = {"darwin": macos, "win32": windows}


def play(platform: str, monkeypatch) -> None:
    """This process reads as `platform` from here on (hostos reads sys.platform when it is called). After
    the stand-in is made: conftest.stand_in makes a Windows one when it reads win32."""
    monkeypatch.setattr(sys, "platform", platform)


# ------------------------------------------------------------------ the 1 lookup


@posix_only("the simulated layouts' stand-in carries a first line, and this process plays darwin or win32")
@pytest.mark.parametrize("platform", sorted(LAYOUTS))
def test_the_drc_of_a_route_finds_kicad_cli_where_doctor_does_not_on_path(tmp_path, monkeypatch, platform):
    """The installer's kicad-cli, off PATH: doctor's lookup finds it, and so does the DRC that counts a
    route's open connections and fills its pours (kicadgen.drc_report, fill_zones)."""
    no_kicad_on_path(tmp_path, monkeypatch)
    log = tmp_path / "calls.jsonl"
    where = LAYOUTS[platform](tmp_path, monkeypatch)
    stand_in(where, report_source(log, 1))
    play(platform, monkeypatch)
    assert shutil.which("kicad-cli", path=os.environ["PATH"]) is None
    assert hostos.found_program(hostos.kicad_cli_candidates()) == str(where)
    assert hostos.kicad_cli() == str(where)
    pcb = tmp_path / "b.kicad_pcb"
    pcb.write_text(EMPTY, encoding="utf-8")
    assert kicadgen.open_connections(kicadgen.drc_report(pcb))[0] == 1
    kicadgen.fill_zones(pcb)
    said = calls(log)
    assert [c[:2] for c in said] == [["pcb", "drc"], ["pcb", "drc"]]
    assert "--refill-zones" in said[1] and said[1][-1] == str(pcb)


def test_kicad_cli_named_by_its_whole_path_off_path_is_the_one_the_drc_runs(tmp_path, monkeypatch):
    """Every system: KICAD_CLI names a kicad-cli in a folder PATH lacks. It is the 1 candidate, as doctor
    takes it, and the DRC runs it (before M374 it looked for `kicad-cli` on PATH and found none)."""
    no_kicad_on_path(tmp_path, monkeypatch)
    log = tmp_path / "calls.jsonl"
    program = stand_in(tmp_path / "kicad" / "kicad-cli", report_source(log, 2))
    monkeypatch.setenv("KICAD_CLI", str(program))
    pcb = tmp_path / "b.kicad_pcb"
    pcb.write_text(EMPTY, encoding="utf-8")
    assert kicadgen.open_connections(kicadgen.drc_report(pcb))[0] == 2
    assert len(calls(log)) == 1


def test_with_no_kicad_cli_anywhere_the_drc_says_it_is_missing(tmp_path, monkeypatch):
    no_kicad_on_path(tmp_path, monkeypatch)
    monkeypatch.setenv("KICAD_CLI", str(tmp_path / "gone" / "kicad-cli"))
    pcb = tmp_path / "b.kicad_pcb"
    pcb.write_text(EMPTY, encoding="utf-8")
    with pytest.raises(FileNotFoundError, match="kicad-cli"):
        kicadgen.drc_report(pcb)


def test_the_cli_and_the_tests_take_the_same_program():
    """tools/workcenter's KICAD_CLI and NGSPICE, the tests' engine_program and hostos.found_program are 1
    lookup: the CLI's find_program asks found_program."""
    wc = load_cli()
    for name, constant, candidates in (
        ("kicad-cli", wc.KICAD_CLI, hostos.kicad_cli_candidates()),
        ("ngspice", wc.NGSPICE, hostos.ngspice_candidates()),
    ):
        assert constant == engine_program(name)
        if len(candidates) > 1 and not engine_absent(name):
            assert constant == hostos.found_program(candidates)


# A lookup of an engine by PATH alone, a start of its bare name, or a bare name as a default program.
# Built from the names, so that tests/test_desktop.py's scan of this file finds no such words in it.
PATH_ONLY = tuple(
    words
    for name in ("kicad-cli", "ngspice")
    for words in (f'shutil.which("{name}")', f'["{name}", "', f'= "{name}")')
)


def test_no_tool_looks_for_kicad_cli_or_ngspice_on_path_alone():
    """Every program under tools/ finds kicad-cli and ngspice by hostos (found_program over the
    candidates, as doctor), never by the bare name: kicadgen.drc_report's default `kicad-cli` and
    scene.py's bare starts were the 2 that did (M374). tests/test_desktop.py holds the test files so."""
    tools = ROOT / "tools"
    files = [p for p in tools.rglob("*.py") if "__pycache__" not in p.parts] + [tools / "workcenter"]
    found = [
        f"{p.relative_to(ROOT).as_posix()}: {words}"
        for p in files
        for words in PATH_ONLY
        if words in p.read_text(encoding="utf-8")
    ]
    assert found == [], found


# ------------------------------------------------------------------ the never-worse guard


def held_board(tmp_path: Path) -> tuple[Path, dict]:
    """A board of 1 design routed before (EMPTY), and the route's board written over it (TRACKED)."""
    out = tmp_path / "out"
    out.mkdir()
    pcb = out / "rows.kicad_pcb"
    pcb.write_text(EMPTY, encoding="utf-8")
    wc = load_cli()
    held = wc.board_before(pcb, out / "build" / "route" / "before")
    pcb.write_text(TRACKED, encoding="utf-8")
    return pcb, held


@posix_only("the simulated layouts' stand-in carries a first line, and this process plays darwin or win32")
@pytest.mark.parametrize("platform", sorted(LAYOUTS))
def test_the_guard_counts_the_board_before_with_the_kicad_cli_doctor_finds(tmp_path, monkeypatch, platform):
    """The guard's DRC of the board before finds the installer's kicad-cli off PATH: the board before
    holds 1 open (the stand-in's count), the route 2, so the route is not kept."""
    no_kicad_on_path(tmp_path, monkeypatch)
    log = tmp_path / "calls.jsonl"
    stand_in(LAYOUTS[platform](tmp_path, monkeypatch), report_source(log, 1))
    play(platform, monkeypatch)
    pcb, held = held_board(tmp_path)
    wc = load_cli()
    route = {"unconnected": 2, "errors": {}}
    assert wc.never_worse(None, route, held, tmp_path / "out") is True
    assert route["before"] == "the board before held 1 unconnected and 0 DRC error(s)"
    assert route["worse"]["before"] == 1 and route["worse"]["after"] == 2
    assert pcb.read_text(encoding="utf-8") == EMPTY
    assert len(calls(log)) == 1


def test_with_no_kicad_cli_the_guard_keeps_the_board_before_and_says_nothing_was_compared(
    tmp_path, monkeypatch
):
    """No kicad-cli anywhere: neither board's open connections are counted, so the route cannot be
    called no worse. As an absent engine is everywhere in Via (not judged, exit 2, never a pass), the
    board before stays, the route's board is kept in build/route/rejected/, and route["not_judged"] says
    why; never_worse returns False, as the route is not judged worse either."""
    no_kicad_on_path(tmp_path, monkeypatch)
    monkeypatch.setenv("KICAD_CLI", str(tmp_path / "gone" / "kicad-cli"))
    pcb, held = held_board(tmp_path)
    wc = load_cli()
    route = {"unconnected": None, "errors": None}
    assert wc.never_worse(None, route, held, tmp_path / "out") is False
    rejected = tmp_path / "out" / "build" / "route" / "rejected" / "rows.kicad_pcb"
    assert pcb.read_text(encoding="utf-8") == EMPTY
    assert rejected.read_text(encoding="utf-8") == TRACKED
    assert route["not_judged"] == "kicad-cli is not installed: the route's open connections are not counted"
    assert route["before"] == (
        "not compared: kicad-cli is not installed, so neither the route's open connections nor the board "
        f"before's are counted; rows.kicad_pcb is as it was, and the route's board is {rejected}"
    )
    assert route["board"] == str(rejected)


def test_with_no_kicad_cli_a_board_of_another_design_is_still_written(tmp_path, monkeypatch):
    """The board before was made from another design (its frame differs): its counts say nothing of the
    route (M370), with or without kicad-cli, so the route is written and nothing is put back."""
    no_kicad_on_path(tmp_path, monkeypatch)
    monkeypatch.setenv("KICAD_CLI", str(tmp_path / "gone" / "kicad-cli"))
    pcb, held = held_board(tmp_path)
    other = TRACKED.replace('(generator "pcbnew")', '(generator "pcbnew") (gr_text "v2" (at 1 1))')
    pcb.write_text(other, encoding="utf-8")
    route = {"unconnected": None, "errors": None}
    assert load_cli().never_worse(None, route, held, tmp_path / "out") is False
    assert pcb.read_text(encoding="utf-8") == other
    assert "not_judged" not in route
    assert route["before"].startswith("not compared: the board before was made from another design")


def test_check_reads_a_route_no_kicad_cli_counted_as_not_judged():
    """`check` reads design --route's summary: a route kept out for want of kicad-cli, and a first route
    whose open connections no kicad-cli counted, are its route row's `skip` of an absent engine (check
    exits 2), never a pass."""
    import quickloop

    summary = {"parts": 6, "nets": 9}
    route = {"segments": 3, "vias": 0, "unconnected": None, "unrouted": None, "router": "freerouting"}
    kept_out = {
        **route,
        "not_judged": "kicad-cli is not installed: the route's open connections are not counted",
        "before": "not compared: kicad-cli is not installed, so ...",
    }
    first = quickloop.design_rows(0, {**summary, "route": route}, {})[-1]
    assert (first["stage"], first["status"], first["engine_missing"]) == ("route", "skip", True)
    assert "unconnected not counted (no kicad-cli)" in first["summary"]
    held = quickloop.design_rows(2, {**summary, "route": kept_out}, {})[-1]
    assert (held["status"], held["engine_missing"]) == ("skip", True)
    assert held["summary"].startswith("not compared: kicad-cli is not installed")
    counted = quickloop.design_rows(0, {**summary, "route": {**route, "unconnected": 0}}, {})[-1]
    assert counted["status"] == "pass" and "engine_missing" not in counted


# ------------------------------------------------------------------ design --route, whole


def real_kicad_cli() -> str | None:
    return hostos.found_program(hostos.kicad_cli_candidates())


def recording(tmp_path: Path, log: Path) -> Path:
    """A kicad-cli off PATH that records its call and runs the real one with the same arguments."""
    real = real_kicad_cli()
    source = (
        "import json, subprocess, sys\n"
        f"with open({str(log)!r}, 'a', encoding='utf-8') as fh:\n"
        "    fh.write(json.dumps(sys.argv[1:]) + '\\n')\n"
        f"sys.exit(subprocess.run([{real!r}, *sys.argv[1:]], check=False).returncode)\n"
    )
    return stand_in(tmp_path / "kicad" / "kicad-cli", source)


def path_without_kicad_cli() -> str:
    return os.pathsep.join(
        d
        for d in os.environ.get("PATH", "").split(os.pathsep)
        if d and shutil.which("kicad-cli", path=d) is None
    )


@linux_only("the stand-in router of tests/test_routers.py is FreeRouting 1.9.0's java on Linux")
@engine(pytest.mark.skipif(real_kicad_cli() is None, reason="kicad-cli is not installed"), needs_libs)
def test_design_route_counts_unconnected_with_a_kicad_cli_off_path(tmp_path):
    """`design --route` with kicad-cli named by its whole path in a folder PATH lacks, as on the desktop
    legs: the route's open connections are counted (`route: 0 unconnected`), and a second route that
    leaves more open is judged against the board before, by the same kicad-cli, and not kept."""
    from test_routers import route, session, standin

    log = tmp_path / "calls.jsonl"
    program = recording(tmp_path, log)
    env = standin(tmp_path, ses=session(["A", "B", "C"]))
    env.update(KICAD_CLI=str(program), PATH=path_without_kicad_cli())
    code, text = route(tmp_path, env)
    assert code == 0, text
    assert "  route: 0 unconnected" in text, text
    assert "not counted" not in text
    first = len(calls(log))
    assert first >= 1
    env = standin(tmp_path, ses=session(["A"]))
    env.update(KICAD_CLI=str(program), PATH=path_without_kicad_cli())
    code, text = route(tmp_path, env)
    assert code == 1, text
    assert (
        "  route: not kept: it left 2 unconnected and 0 DRC error(s) where rows.kicad_pcb held 0 and 0"
        in text
    )
    before = str(tmp_path / "out" / "build" / "route" / "before" / "rows.kicad_pcb")
    assert any(c[-1] == before for c in calls(log)[first:]), calls(log)


@linux_only("the stand-in router of tests/test_routers.py is FreeRouting 1.9.0's java on Linux")
# No engine starts, but `design --route` waits on the engine lock, as every route does.
@engine(needs_libs)
def test_design_route_with_no_kicad_cli_keeps_the_board_before_and_exits_2(tmp_path):
    """No kicad-cli anywhere: the first route is written with its count `not counted`; a second route of
    the same design is not judged (exit 2): the board before stays, and 1 line says nothing was compared."""
    from test_routers import route, session, standin

    env = standin(tmp_path, ses=session(["A", "B", "C"]))
    env.update(KICAD_CLI=str(tmp_path / "gone" / "kicad-cli"), PATH=path_without_kicad_cli())
    code, text = route(tmp_path, env)
    assert code == 0, text
    assert "  route: unconnected not counted: kicad-cli is not installed" in text
    board = tmp_path / "out" / "rows.kicad_pcb"
    before = board.read_bytes()
    env = standin(tmp_path, ses=session(["A"]))
    env.update(KICAD_CLI=str(tmp_path / "gone" / "kicad-cli"), PATH=path_without_kicad_cli())
    code, text = route(tmp_path, env)
    assert code == 2, text
    rejected = tmp_path / "out" / "build" / "route" / "rejected" / "rows.kicad_pcb"
    assert (
        "  route: not compared: kicad-cli is not installed, so neither the route's open connections nor "
        f"the board before's are counted; rows.kicad_pcb is as it was, and the route's board is {rejected}"
    ) in text
    assert "design rows not judged: kicad-cli is not installed" in text
    assert board.read_bytes() == before
    assert len(kicadgen.board_copper(rejected)["segments"]) == 1
