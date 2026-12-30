"""Gate tests on the fixture boards.

The fixture boards under tests/boards are the real tests of this
workcenter: one passes every gate, the others fail a named gate for a
known reason. KiCad-dependent tests skip loudly when kicad-cli is absent.
"""

from __future__ import annotations

import importlib.machinery
import json
import os
import re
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

needs_kicad = engine(pytest.mark.skipif(engine_absent("kicad-cli"), reason="kicad-cli is not installed"))
needs_ngspice = engine(pytest.mark.skipif(engine_absent("ngspice"), reason="ngspice is not installed"))
# The day every command here writes: 1794960060 s is 2026-11-18 00:01:00 UTC (tests/test_clock.py).
PINNED = {"SOURCE_DATE_EPOCH": "1794960060"}


def load_cli_module():
    loader = importlib.machinery.SourceFileLoader("workcenter_cli", str(CLI))
    module = types.ModuleType("workcenter_cli")
    module.__file__ = str(CLI)
    sys.modules[module.__name__] = module  # dataclasses look the defining module up here
    loader.exec_module(module)
    return module


def run(*args: object) -> tuple[int, list[dict]]:
    proc = subprocess.run(
        [sys.executable, str(CLI), "--json", *map(str, args)],
        capture_output=True,
        text=True,
        check=False,
        env={**os.environ, **PINNED},
    )
    payload = json.loads(proc.stdout) if proc.stdout.strip() else []
    return proc.returncode, payload


def statuses(records: list[dict]) -> dict[str, str]:
    return {r["gate"]: r["status"] for r in records}


# ----------------------------------------------------------- pure logic


def test_find_project_resolves_siblings():
    wc = load_cli_module()
    project = wc.find_project(str(BOARDS / "pass-rc-divider"))
    assert project.name == "rc_divider"
    assert project.sch and project.sch.name == "rc_divider.kicad_sch"
    assert project.pcb and project.pcb.name == "rc_divider.kicad_pcb"


def test_find_project_rejects_empty_dir(tmp_path):
    wc = load_cli_module()
    with pytest.raises(SystemExit):
        wc.find_project(str(tmp_path))


def test_count_severity_buckets():
    wc = load_cli_module()
    counts = wc.count_severity([{"severity": "error"}, {"severity": "warning"}, {"severity": "error"}, {}])
    assert counts == {"error": 2, "warning": 1, "other": 1}


def test_exit_code_fail_beats_skip():
    wc = load_cli_module()
    results = [wc.Result("erc", "skip", ""), wc.Result("drc", "fail", "")]

    class Args:
        json = True

    import contextlib
    import io

    with contextlib.redirect_stdout(io.StringIO()):
        code = wc.emit(results, Args())
    assert code == wc.EXIT_FAIL


# ------------------------------------------------------------ doctor


@pytest.mark.engine
def test_doctor_reports_every_engine():
    code, _ = run("doctor")
    proc = subprocess.run(
        [sys.executable, str(CLI), "--json", "doctor"], capture_output=True, text=True, check=False
    )
    payload = json.loads(proc.stdout)
    assert set(payload["checks"]) >= {
        "kicad-cli",
        "ngspice",
        "python",
        "java",
        "freerouting",
        "manifest",
        "requirements",
    }
    assert payload["checks"]["manifest"]["ok"] is True
    assert code in (0, 1)


@pytest.mark.engine
def test_doctor_names_what_is_absent_and_an_absent_hook_degrades_nothing(tmp_path):
    """A reader ran `sudo ./install.sh`, then `workcenter doctor`, and read `degraded`: 2 hooks of 1
    agent host were absent, which the install does not write (2026-11-11). A hook's line still says
    whether it is there. The first line names what is absent when it reads `degraded` or `fail`."""

    def doctor(**env: str) -> tuple[str, dict]:
        said = []
        for argv in (["doctor"], ["--json", "doctor"]):
            proc = subprocess.run(
                [sys.executable, str(CLI), *argv],
                capture_output=True,
                text=True,
                check=False,
                env={**os.environ, "HOME": str(tmp_path), **env},
            )
            said.append(proc.stdout)
        return said[0].splitlines()[0], json.loads(said[1])

    def first_line(report: dict) -> str:
        named = report["missing_required"] or report["degraded"]
        return f"workcenter ee: {report['status']}{', without ' + ', '.join(named) if named else ''}  (root "

    first, report = doctor()
    hooks = {name: check["ok"] for name, check in report["checks"].items() if name.endswith(" hook")}
    assert hooks == {"no-cd hook": False, "test hook": False}  # the home folder has no settings file
    assert not set(hooks) & set(report["degraded"])
    assert first.startswith(first_line(report))
    if not report["missing_required"] and not report["degraded"]:
        assert first.startswith("workcenter ee: ok  (root ")
    first, report = doctor(FREEROUTING_JAR=str(tmp_path / "absent.jar"))
    assert "freerouting" in report["degraded"] and first.startswith(first_line(report))
    if not report["missing_required"]:
        assert report["status"] == "degraded" and ", without " in first and "freerouting" in first


# -------------------------------------------------------------- SIM gate


@needs_ngspice
def test_sim_gate_fails_on_spec_miss(tmp_path):
    code, records = run("sim", BOARDS / "fail-sim-spec", "--out", tmp_path)
    assert code == 1
    (record,) = records
    assert record["status"] == "fail"
    checks = record["details"]["decks"]["rc_divider"]["checks"]
    assert checks["vout"]["ok"] is False
    assert checks["vout"]["value"] is not None, "ngspice printed no vout; deck or parser broke"


@needs_ngspice
def test_sim_gate_passes_within_bounds(tmp_path):
    code, records = run("sim", BOARDS / "pass-rc-divider", "--out", tmp_path)
    assert code == 0, records
    (record,) = records
    assert record["status"] == "pass"
    vout = record["details"]["decks"]["rc_divider"]["measures"]["vout"]
    assert 2.45 <= vout <= 2.55


# -------------------------------------------------------- KiCad gates


@needs_kicad
@needs_ngspice
def test_pass_board_is_green(tmp_path):
    code, records = run("gates", BOARDS / "pass-rc-divider", "--out", tmp_path)
    assert code == 0, records
    assert statuses(records) == {"erc": "pass", "drc": "pass", "sim": "pass", "export": "pass"}
    assert (tmp_path / "gates.json").is_file()
    assert (tmp_path / "fab" / "bom.csv").is_file()
    assert (tmp_path / "fab" / "schematic.pdf").is_file()
    gerbers = list((tmp_path / "fab" / "gerbers").iterdir())
    assert any(p.suffix.lower() in (".gbr", ".gtl", ".gbl") for p in gerbers), gerbers
    assert any(p.suffix.lower() == ".drl" for p in gerbers), gerbers


@needs_kicad
def test_fail_board_stops_at_drc(tmp_path):
    code, records = run("gates", BOARDS / "fail-drc-clearance", "--out", tmp_path)
    assert code == 1
    assert [r["gate"] for r in records] == ["erc", "drc"], "gates must stop at the first red gate"
    assert records[0]["status"] == "pass"
    assert records[1]["status"] == "fail"
    types = {v["type"] for v in records[1]["details"]["first"]}
    assert "clearance" in types, types
    assert not (tmp_path / "fab").exists(), "export must not run after a red DRC"


@needs_kicad
def test_pass_board_erc_and_drc_are_clean_even_in_strict_mode(tmp_path):
    code, records = run("erc", BOARDS / "pass-rc-divider", "--out", tmp_path, "--strict")
    assert code == 0, records
    assert records[0]["details"]["counts"] == {"error": 0, "warning": 0, "other": 0}
    code, records = run("drc", BOARDS / "pass-rc-divider", "--out", tmp_path, "--strict")
    assert code == 0, records


def test_autoroute_without_dsn_skips_loudly(tmp_path):
    code, records = run("autoroute", BOARDS / "pass-rc-divider", "--out", tmp_path)
    (record,) = records
    assert record["status"] == "skip"
    assert code == 2
    assert "DSN" in record["summary"] or "engine missing" in record["summary"]


FREEROUTING_JAR = Path(
    os.environ.get(
        "FREEROUTING_JAR",
        Path(os.environ.get("WORKCENTER_ROOT", "/opt/workcenters/ee")) / "freerouting" / "freerouting.jar",
    )
)


@needs_kicad
@pytest.mark.skipif(not FREEROUTING_JAR.is_file(), reason=f"freerouting: no jar at {FREEROUTING_JAR}")
def test_autoroute_apply_routes_fixture(tmp_path):
    """ROADMAP item 15's Evidence. route-me is a hand-drawn board: 4 parts (R2 on the back, C1 turned 90
    degrees) and VIN drawn by hand. Open before the route: VOUT's 4 pads need 3 connections and GND's
    3 pads need 2, 3 + 2 = 5. `autoroute --apply` reads the board, routes it with FreeRouting, writes the
    copper into the board file, and the DRC of that file (with schematic parity) has 0 errors and 0
    unconnected items. The run works on a copy of the fixture: the board file is written in place."""
    board = tmp_path / "route-me"
    shutil.copytree(BOARDS / "route-me", board)
    code, records = run("drc", board, "--out", tmp_path / "before")
    assert (
        records[0]["details"]["counts"]["unconnected_items"]["error"]
        + records[0]["details"]["counts"]["unconnected_items"]["warning"]
        == 5
    ), records
    code, records = run("autoroute", board, "--apply", "--out", tmp_path / "out")
    (record,) = records
    assert record["status"] == "pass", record
    assert code == 0
    assert record["details"]["drc"]["unconnected"] == 0
    assert record["details"]["drc"]["errors"] == 0
    assert record["details"]["route"]["segments"] > 0
    text = (board / "rc_divider.kicad_pcb").read_text(encoding="utf-8")
    assert text.count("(segment") > 3
    code, records = run("drc", board, "--out", tmp_path / "after", "--strict")
    assert code == 0, records


def test_every_cli_flag_is_in_the_configuration_table():
    """P10 step 4: each flag a command line takes has its row in docs/CONFIGURATION.md (M50).
    argparse flags, and kicadgen's, which it compares by hand (`a == "--lib"`)."""
    doc = (ROOT / "ee-agent-kit" / "docs" / "CONFIGURATION.md").read_text(encoding="utf-8")
    flag = re.compile(r'(?:add_argument\(\s*|\ba == )"(--[a-z0-9-]+)"')
    tools = (
        "tools/workcenter",
        "tools/kicadgen.py",
        "tools/wrlgen.py",
        "tools/hooks/install_hooks.py",
        "tools/stretch.py",
        "tools/doctools.py",  # doctools adds its commands to Via's parser
        "tools/guide.py",  # so does guide
        "tools/ratings.py",  # and ratings
        "tools/references.py",  # and references
        "tools/routebench.py",  # and bench
        "tools/measureplan.py",  # and measure
        "tools/measured.py",  # and measured
        "tools/bringup.py",  # and bringup
        "tools/feasible.py",  # and feasible
        "tools/fields.py",  # and fields
        "tools/highspeed.py",  # and highspeed
        "tools/now.py",  # and now
        "tools/standards.py",  # and standards
        "tools/legend.py",  # and legend
        "tools/quickloop.py",  # and check and finish
        "tools/image.py",  # and image; its own command line: tag, decide, record, check, show
        "tools/enginelock.py",  # the engine lock's own command line: hold --what, state --json
        "tools/board.py",
        "tools/harvest.py",
    )
    for tool in tools:
        flags = set(flag.findall((ROOT / tool).read_text(encoding="utf-8")))
        assert flags, f"{tool}: no flags found; the pattern no longer matches its parser"
        assert sorted(f for f in flags if f"`{f}" not in doc) == [], tool


# ------------------------------------------------------------- render


def test_copper_layers_and_render_views():
    cli = load_cli_module()
    assert cli.copper_layers(BOARDS / "pass-rc-divider" / "rc_divider.kicad_pcb") == ["F.Cu", "B.Cu"]
    assert cli.render_views("layers,spin") == ("layers", "spin")
    assert cli.render_views("all") == cli.RENDER_VIEWS
    assert "spin" not in cli.DEFAULT_VIEWS  # a minute or two of frames: only on request
    with pytest.raises(Exception, match="views are"):
        cli.render_views("layers,photo")


def test_render_refuses_an_unknown_view(tmp_path):
    code, records = run("render", BOARDS / "pass-rc-divider", "--out", tmp_path, "--views", "photo")
    assert code == 2 and records == []


@needs_kicad
# render finds rsvg-convert on PATH (tools/workcenter's gate_render), which install.sh installs and
# install.ps1 and install-macos.sh do not: run 46105129254 said `rsvg-convert missing` for every layer on
# windows-latest and macos-latest, and the gate SKIPPED (INSTALL.md: neither installer installs it).
@pytest.mark.skipif(shutil.which("rsvg-convert") is None, reason="rsvg-convert is not installed")
def test_render_draws_each_layer_that_has_something_on_it(tmp_path):
    code, records = run("render", BOARDS / "pass-rc-divider", "--out", tmp_path, "--views", "layers")
    assert code == 0, records
    layers = tmp_path / "render" / "layers"
    names = sorted(p.name for p in layers.iterdir())
    # Two copper layers; the fixture has nothing on its back silkscreen, paste, fab or courtyard.
    drawn = ["F-Cu", "B-Cu", "F-Silkscreen", "F-Mask", "B-Mask", "F-Paste", "F-Fab", "F-Courtyard"]
    assert names == sorted(f"{n}.png" for n in [*drawn, "Edge-Cuts"]), names
    sheet = tmp_path / "render" / "layers.png"
    assert sheet.read_bytes()[:8] == b"\x89PNG\r\n\x1a\n"
    assert not list((tmp_path / "render").glob("*.svg")), "the sheet's SVG is not left behind"


@needs_kicad
@pytest.mark.skipif(shutil.which("ffmpeg") is None, reason="ffmpeg is not installed")
def test_render_spin_writes_a_looping_gif(tmp_path):
    args = ("--views", "spin", "--spin-frames", "3", "--width", "160")
    code, records = run("render", BOARDS / "pass-rc-divider", "--out", tmp_path, *args)
    assert code == 0, records
    gif = (tmp_path / "render" / "board-spin.gif").read_bytes()
    assert gif[:6] == b"GIF89a"
    assert b"NETSCAPE2.0" in gif  # loops
    assert gif.count(b"\x21\xf9\x04") == 3  # one graphic control block per frame
    assert not (tmp_path / "render" / "spin-frames").exists()


def test_render_draws_each_3d_view_in_the_boards_own_stackup_colours(tmp_path, monkeypatch):
    # kicad-cli draws a board in its preset's colours (green mask) unless asked for the stackup's: a
    # board whose stackup names a black mask and ENIG came out green in every still.
    cli = load_cli_module()
    calls: list[list[str]] = []

    def fake_run(cmd, cwd=None, timeout=900, env=None):
        calls.append([str(c) for c in cmd])
        return subprocess.CompletedProcess(cmd, 1, "", "")

    monkeypatch.setattr(cli, "run", fake_run)
    project = cli.find_project(str(BOARDS / "pass-rc-divider"))
    cli.gate_render(project, tmp_path, views=("3d",))
    renders = [c for c in calls if "render" in c and "pcb" in c]
    assert len(renders) == 3, calls
    assert all("--use-board-stackup-colors" in c for c in renders), renders


def test_render_spin_without_ffmpeg_skips_with_the_reason(tmp_path, monkeypatch):
    cli = load_cli_module()
    which = shutil.which
    monkeypatch.setattr(cli.shutil, "which", lambda name: None if name == "ffmpeg" else which(name))
    project = cli.find_project(str(BOARDS / "pass-rc-divider"))
    result = cli.gate_render(project, tmp_path, views=("spin",))
    assert result.status == "skip"
    assert result.details["skipped"] == ["board-spin.gif: ffmpeg missing"]


def test_footprint_blocks_skip_brackets_inside_quotes():
    cli = load_cli_module()
    text = '(kicad_pcb (version 1) (footprint "A:B" (property "Value" "a)b(") (at 1 2)) (footprint "C:D"))'
    blocks = cli.footprint_blocks(text)
    assert blocks == ['(footprint "A:B" (property "Value" "a)b(") (at 1 2))', '(footprint "C:D")']


def with_models(tmp_path: Path, monkeypatch) -> Path:
    """A copy of the passing fixture whose footprints name 3D models: R1 a library body that exists,
    R2 one that does not, C1 a missing library body and a project body that exists, J1 none."""
    project = tmp_path / "board"
    shutil.copytree(BOARDS / "pass-rc-divider", project)
    lib = tmp_path / "3dmodels"
    (lib / "Resistor_SMD.3dshapes").mkdir(parents=True)
    (lib / "Resistor_SMD.3dshapes" / "R_0603_1608Metric.step").write_text("x", encoding="utf-8")
    (project / "models").mkdir()
    (project / "models" / "c.wrl").write_text("#VRML V2.0 utf8\n", encoding="utf-8")
    for var in ("KICAD10_3DMODEL_DIR", "KICAD9_3DMODEL_DIR", "KICAD8_3DMODEL_DIR"):
        monkeypatch.setenv(var, str(lib))
    models = {
        "R1": ["${KICAD10_3DMODEL_DIR}/Resistor_SMD.3dshapes/R_0603_1608Metric.step"],
        "R2": ["${KICAD10_3DMODEL_DIR}/Resistor_SMD.3dshapes/R_0603_gone.step"],
        "C1": [
            "${KICAD10_3DMODEL_DIR}/Capacitor_SMD.3dshapes/C_0603_1608Metric.step",
            "${KIPRJMOD}/models/c.wrl",
        ],
    }
    pcb = project / "rc_divider.kicad_pcb"
    text = pcb.read_text(encoding="utf-8")
    cli = load_cli_module()
    for block in cli.footprint_blocks(text):
        ref = re.search(r'\(property "Reference" "([^"]+)"', block).group(1)
        if ref in models:
            lines = "".join(f'\n\t\t(model "{m}")' for m in models[ref])
            text = text.replace(block, block[:-1] + lines + "\n\t)")
    pcb.write_text(text, encoding="utf-8")
    return project


def test_a_copy_of_a_fixture_leaves_kicads_lock_files_out(tmp_path, monkeypatch):
    """Another shard's kicad-cli makes and removes `~rc_divider.kicad_pro.lck` in the fixture's folder."""
    import conftest

    monkeypatch.setattr(conftest, "FIXTURE_BOARDS", tmp_path / "boards")
    board = tmp_path / "boards" / "b"
    board.mkdir(parents=True)
    for name in ("b.kicad_pcb", "~b.kicad_pro.lck", "notes.txt"):
        (board / name).write_text("x", encoding="utf-8")
    shutil.copytree(board, tmp_path / "all")
    assert sorted(p.name for p in (tmp_path / "all").iterdir()) == ["b.kicad_pcb", "notes.txt"]
    shutil.copytree(board, tmp_path / "some", ignore=shutil.ignore_patterns("*.txt"))
    assert [p.name for p in (tmp_path / "some").iterdir()] == ["b.kicad_pcb"]


def test_parts_without_body_names_only_the_parts_drawn_bare(tmp_path, monkeypatch):
    cli = load_cli_module()
    project = cli.find_project(str(with_models(tmp_path, monkeypatch)))
    bare = cli.parts_without_body(project)
    assert [(b["ref"], b["footprint"]) for b in bare] == [("R2", "Resistor_SMD:R_0603_1608Metric")]
    assert bare[0]["models"] == ["${KICAD10_3DMODEL_DIR}/Resistor_SMD.3dshapes/R_0603_gone.step"]


@needs_kicad
def test_render_names_a_bare_part_and_strict_fails_on_it(tmp_path, monkeypatch):
    project = with_models(tmp_path, monkeypatch)
    code, records = run("render", project, "--out", tmp_path / "out", "--views", "3d", "--width", "320")
    assert code == 0, records
    assert records[0]["summary"].endswith("1 parts drawn without a 3D body: R2")
    assert [b["ref"] for b in records[0]["details"]["no_body"]] == ["R2"]
    code, records = run(
        "render", project, "--out", tmp_path / "out", "--views", "3d", "--width", "320", "--strict"
    )
    assert code == 1 and records[0]["status"] == "fail"
    code, records = run("render", project, "--out", tmp_path / "out", "--views", "2d")
    assert code == 0 and records[0]["details"]["no_body"] == []  # 2D views draw no bodies


# ------------------------------------------------------------ procure

PARTS = "\n".join(
    [
        "Value,Footprint,Qty,Manufacturer,MPN,Supplier,SKU,Pack,Breaks,Stock,Checked,URL,Note",
        "100n,Capacitor_SMD:C_0603_1608Metric,,Samsung,CL10B104KB8NNNC,Digi-Key,1276-1000-1-ND,,"
        "1:0.10 10:0.032 50:0.0216,0,{today},,",
        "Conn_01x03,Connector_PinHeader_2.54mm:PinHeader_1x03_P2.54mm_Vertical,,Sullins,PREC003SAAN-RC,"
        "Digi-Key,35-PREC003SAAN-RC-ND,,1:0.10 10:0.04,40331,{today},,",
        "10k,Resistor_SMD:R_0603_1608Metric,,Yageo,RC0603FR-0710KL,Digi-Key,311-10.0KHRCT-ND,,"
        "1:0.10 10:0.025 25:0.0188,0,{today},,",
        "PCB,,1,,,OSH Park,,3,3:2.00,,{today},,sets of 3",
        "",
    ]
)


def parts_file(tmp_path: Path, text: str = PARTS) -> Path:
    """Prices checked the day before the machine's day, read when the file is written: `procure` judges
    their age on the machine's day, not the pinned one, and finds 1 day, or 2 when midnight falls before
    the command; STALE_DAYS is 90, so none of them is old."""
    import datetime

    checked = datetime.date.today() - datetime.timedelta(days=1)
    path = tmp_path / "parts.csv"
    path.write_text(text.format(today=checked.isoformat()), encoding="utf-8")
    return path


def test_order_takes_the_cheaper_break_and_whole_packs():
    cli = load_cli_module()
    breaks = cli.parse_breaks("1:0.10 10:0.021")
    assert cli.order_for(breaks, 1, 7) == (10, cli.Decimal("0.210"))  # 10 for $0.21 beats 7 for $0.70
    assert cli.order_for(breaks, 1, 1) == (1, cli.Decimal("0.10"))
    assert cli.order_for(cli.parse_breaks("3:2.00"), 3, 10) == (12, cli.Decimal("24.00"))
    for bad in ("1-0.10", "10:0.1 5:0.2", "1:x"):
        with pytest.raises(ValueError):
            cli.parse_breaks(bad)


@needs_kicad
def test_procure_prices_the_fixture_from_its_parts_file(tmp_path):
    code, records = run(
        "procure", BOARDS / "pass-rc-divider", "--out", tmp_path / "out", "--parts", parts_file(tmp_path)
    )
    assert code == 0, records
    (record,) = records
    # 1 unit: 0.10 + 0.10 + 2 x 0.10 at Digi-Key, a set of 3 boards at 2.00; 10 units: 10 x 0.032,
    # 10 x 0.04, 25 x 0.0188 (cheaper than 20 x 0.025), 12 boards at 2.00.
    assert record["details"]["totals"] == {
        "1": {"Digi-Key": "0.40", "OSH Park": "6.00"},
        "10": {"Digi-Key": "1.19", "OSH Park": "24.00"},
    }
    assert record["details"]["short"] == [
        "C1: 0 in stock at Digi-Key, 10 needed for 10",
        "R1,R2: 0 in stock at Digi-Key, 20 needed for 10",
    ]
    procure = tmp_path / "out" / "procure"
    assert (
        (procure / "bom.csv").read_text(encoding="utf-8").startswith('"Refs","Value","Footprint","Qty","DNP"')
    )
    rows = (procure / "parts.csv").read_text(encoding="utf-8").splitlines()
    assert rows[0].endswith("Order for 1,Cost for 1,Order for 10,Cost for 10") and len(rows) == 5
    assert "| 10 | $1.19 | $24.00 | $25.19 | $2.52 |" in (procure / "parts.md").read_text(encoding="utf-8")
    code, records = run(
        "procure",
        BOARDS / "pass-rc-divider",
        "--out",
        tmp_path / "out",
        "--parts",
        parts_file(tmp_path),
        "--strict",
    )
    assert code == 1 and records[0]["status"] == "fail"  # short of stock fails a strict run


@needs_kicad
def test_procure_fails_on_a_line_with_no_part_or_no_price(tmp_path):
    text = "\n".join(line for line in PARTS.splitlines() if not line.startswith("Conn_01x03"))
    text = text.replace("1:0.10 10:0.025 25:0.0188", "") + "\n"
    code, records = run(
        "procure",
        BOARDS / "pass-rc-divider",
        "--out",
        tmp_path / "out",
        "--parts",
        parts_file(tmp_path, text),
    )
    assert code == 1
    details = records[0]["details"]
    assert details["unmatched"] == [
        "J1 Conn_01x03 Connector_PinHeader_2.54mm:PinHeader_1x03_P2.54mm_Vertical"
    ]
    assert details["unpriced"] == ["R1,R2: RC0603FR-0710KL, at Digi-Key"]


def test_procure_without_a_schematic_or_parts_file_skips(tmp_path):
    code, records = run("procure", BOARDS / "fail-sim-spec", "--out", tmp_path / "out")
    assert code == 2 and records[0]["summary"] == "no schematic in project"
    # The divider with no parts file: pass-rc-divider has one since EXPORT holds the parts list.
    code, records = run("procure", BOARDS / "fail-drc-clearance", "--out", tmp_path / "out")
    assert code == 2 and records[0]["summary"].startswith("no parts file")


def test_fixtures_match_generator():
    proc = subprocess.run(
        [sys.executable, str(BOARDS / "generate.py"), "--check"], capture_output=True, text=True, check=False
    )
    assert proc.returncode == 0, f"fixtures drifted from generate.py:\n{proc.stdout}"
