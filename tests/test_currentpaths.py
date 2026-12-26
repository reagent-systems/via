"""Every power path held to its current: tools/currentpaths.py on the boards of tests/boards/current_paths.py.

The limits by hand, from rules/copper/current-paths.json. Copper: I = 0.048 x 10^0.44 x A^0.725, A in
square mils, so 2 A asks (2 / 0.13220)^(1 / 0.725) = 42.42 sq mil = 0.027370 mm2: 0.782 mm of 35 um. 0.3 mm
of 35 um is 16.275 sq mil: 0.9988 A. An inner layer has half the k: 2^(1 / 0.725) = 2.6014 times the section.
Vias: a 0.3 mm hole is 11.8 mil, the table's 12 mil row, 0.84 A: 2 A asks 3.
"""

from __future__ import annotations

import importlib.machinery
import importlib.util
import json
import math
import re
import shutil
import subprocess
import sys
import types
from pathlib import Path

import pytest
from conftest import engine_absent

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools"))
import currentpaths  # noqa: E402

BOARDS = ROOT / "tests" / "boards"
CLI = ROOT / "tools" / "workcenter"
# The documents this file cites, by their ids in rules/references/index.json (`workcenter references rules`).
CITES = {
    "pcbway-trace-width": "FORMULA: the constants of the hand sums above",
    "ti-slva959b": "section 3.1, table 3-1, page 12: 0.84 A for a 12 mil via",
}
FAULTS = ["track", "via", "neck", "return", "contact"]
LIMITS = currentpaths.read_limits()


def lines(folder: Path) -> list[str]:
    """The check's lines for a board, no engine started."""
    return [f.line for f in currentpaths.judge(folder, next(folder.glob("*.kicad_pcb")), [])]


def cli():
    """tools/workcenter as a module, for the gate's own reading of a parts file."""
    name = "workcenter_cli_paths"
    if name not in sys.modules:
        loader = importlib.machinery.SourceFileLoader(name, str(CLI))
        sys.modules[name] = importlib.util.module_from_spec(importlib.util.spec_from_loader(name, loader))
        loader.exec_module(sys.modules[name])
    return sys.modules[name]


def copy(name: str, to: Path) -> Path:
    shutil.copytree(BOARDS / name, to / name, ignore=shutil.ignore_patterns("build", "*.kicad_prl"))
    return to / name


def edit(folder: Path, suffix: str, change) -> None:
    path = next(folder.glob(f"*{suffix}"))
    text = path.read_text(encoding="utf-8")
    new = change(text)
    assert new != text
    path.write_text(new, encoding="utf-8")


def state(folder: Path, **changes) -> None:
    path = folder / "power.json"
    data = json.loads(path.read_text(encoding="utf-8"))
    for key, value in changes.items():
        data["current-paths"][key] = value
    path.write_text(json.dumps(data), encoding="utf-8")


def amps(value: float) -> dict:
    return {"amps": value, "source": "a test's own figure"}


# ---------------------------------------------------------------- the limits


def test_the_copper_of_a_current_is_the_pages_formula():
    assert LIMITS.area(2.0) / 0.035 == pytest.approx(0.782, abs=0.001)
    assert LIMITS.amps(0.3 * 0.035) == pytest.approx(0.9988, abs=0.0005)
    assert LIMITS.inner() == pytest.approx(1 / 2.6014, rel=1e-4)


def test_a_via_takes_its_row_and_a_hole_off_the_table_is_a_range():
    assert LIMITS.via(0.3) == (0.84, 0.84)
    assert LIMITS.via(0.2) == (0.55, 0.55)
    assert LIMITS.via(0.35) == (0.84, 0.84)  # 13.8 mil: the 12 mil row
    assert LIMITS.via(0.4) == (1.1, 1.1)
    low, high = LIMITS.via(0.8)
    assert low == 1.1 and high == pytest.approx(1.1 * 0.8 / 0.0254 / 16)
    assert LIMITS.via(0.1) == (0.0, 0.2)


# ---------------------------------------------------------------- the fixtures


def test_the_path_that_carries_its_current_says_nothing():
    assert lines(BOARDS / "pass-current-paths") == []


WANT = {
    "track": r"fail current path /FUSED from J1\.1 to J2\.1: 2 A through 1 track \(0\.3 mm\) "
    r"of 35 um on F\.Cu at \(116\.70, 110\.00\), which carries 0\.999 A; "
    r"make it at least 0\.79 mm wide on F\.Cu, .*PCBWay",
    "via": r"fail current path /FUSED from J1\.1 to J2\.1: 2 A through 1 via of 0\.3 mm hole at "
    r"\(120\.00, 110\.00\), which carries 0\.84 A; put 3 such vias there, .*SLVA959B.*page 12",
    "neck": r"fail current path /FUSED from J1\.1 to J2\.1: 2 A through a pour's neck of 0\.4 mm of 35 um on "
    r"B\.Cu at \(13\d\.\d\d, 10[78]\.\d\d\), which carries 1\.23 A; make it at least 0\.79 mm wide on B\.Cu",
    "return": r"fail return path GND from J2\.2 back to J1\.2: 2 A through 1 track \(0\.3 mm\) "
    r"of 35 um on F\.Cu at .*and at 2 more places: .*, which carries 0\.999 A; "
    r"make it at least 0\.79 mm wide",
    "contact": r"fail connector J2 on /FUSED: 2 A on 1 contact, 2 A each, over 1 A; give it 2 contacts",
}


@pytest.mark.parametrize("fault", FAULTS)
def test_each_fault_fails_with_its_place_its_limit_and_its_document(fault):
    found = lines(BOARDS / f"fail-current-{fault}")
    assert found and all(line.startswith("fail ") for line in found), found
    assert re.match(WANT[fault], found[0]), found[0]
    assert len(found) == (2 if fault == "contact" else 1)  # the contact of the return fails too


# ---------------------------------------------------------------- what nobody declared


def test_a_load_no_file_states_is_not_judged_and_never_passed(tmp_path):
    folder = copy("pass-current-paths", tmp_path)
    (folder / "power.json").unlink()
    found = lines(folder)
    assert found and all(line.startswith("not judged current path /VIN") for line in found), found
    assert 'in power.json under "current-paths" as `"sources": {"J1": "what feeds it"}`' in found[0]


def test_a_gate_with_a_line_not_judged_is_red_with_strict_alone(tmp_path):
    folder = copy("pass-current-paths", tmp_path)
    state(folder, contacts={})
    # a footprint no maker's row of the rules names: nothing says what its contact carries
    edit(folder, ".kicad_pcb", lambda t: t.replace("Connector_PinHeader_2.54mm:", "Connector_Wire:"))
    project = types.SimpleNamespace(dir=folder, pcb=folder / "paths.kicad_pcb")
    assert not currentpaths.gate(project, None, False, None)["red"]
    strict = currentpaths.gate(project, None, True, None)
    assert strict["red"] and "what 1 contact carries" in strict["failures"][0]


def test_a_hole_over_the_tables_last_row_is_not_judged_between_its_least_and_its_most(tmp_path):
    """A 0.8 mm hole carries 1.1 A at the least and 2.17 A in proportion: 2 A is between, 2.5 A over both."""
    folder = copy("fail-current-via", tmp_path)
    edit(
        folder,
        ".kicad_pcb",
        lambda t: t.replace("(size 0.7)", "(size 1.2)").replace("(drill 0.3)", "(drill 0.8)"),
    )
    (line,) = lines(folder)
    assert line.startswith("not judged current path /FUSED") and "no row for its hole" in line
    state(folder, currents={"J2.1": amps(2.5)})
    assert any(line.startswith("fail current path /FUSED") and "via" in line for line in lines(folder))


def test_a_header_no_file_rates_is_held_to_its_makers_table(tmp_path):
    """TSW pins carry 4.3 A at the least: 5 A on J2's 1 contact fails with no statement of its rating."""
    folder = copy("pass-current-paths", tmp_path)
    state(folder, contacts={}, currents={"J2.1": amps(5)})
    assert any("over 4.3 A" in line and "Samtec" in line for line in lines(folder) if line.startswith("fail"))


def test_a_regulators_path_is_found_with_no_statement_of_it(tmp_path):
    """The 2x buck's 1 A, on its fixture's tracks narrowed to 0.25 mm: the output from U1 through its
    inductor, by the pins' types and the parts' facts alone. Its return is a pour on both faces, which no
    track's width narrows: the return holds, and fail-current-return is the board whose return fails."""
    module = cli()
    folder = copy("pass-block-buck-2x", tmp_path)
    shutil.copytree(BOARDS / "library", folder / "library", dirs_exist_ok=True)
    project = types.SimpleNamespace(dir=folder, pcb=next(folder.glob("*.kicad_pcb")))
    assert currentpaths.gate(project, None, False, module)["failures"] == []
    edit(folder, ".kicad_pcb", lambda t: re.sub(r"\(width 0\.[3-9]\d*\)", "(width 0.25)", t))
    found = currentpaths.gate(project, None, False, module)["failures"]
    path = r"current-paths: current path .*\+3V3 from U1\.3 .*to J2\.1: 1 A through 1 track"
    assert any(re.match(path, x) for x in found), found
    assert not any(x.startswith("current-paths: return path") for x in found), found


# ---------------------------------------------------------------- 1 way of fooling it a test


@pytest.fixture
def narrow(tmp_path) -> Path:
    return copy("fail-current-track", tmp_path)


def test_renamed_nets_change_nothing(narrow):
    edit(narrow, ".kicad_pcb", lambda t: t.replace("/FUSED", "/DATA7").replace("/VIN", "/RX"))
    assert lines(narrow)[0].startswith("fail current path /DATA7 from J1.1 to J2.1: 2 A")


def test_a_return_by_another_name_is_said_and_not_passed(tmp_path):
    folder = copy("fail-current-return", tmp_path)
    edit(folder, ".kicad_pcb", lambda t: t.replace('"GND"', '"RTN"'))
    found = lines(folder)
    assert len(found) == 1 and found[0].startswith("not judged return path of /VIN"), found


@pytest.mark.parametrize("ref", ["X9", "R7"])
def test_a_fuse_by_another_reference_or_library_still_passes_its_current(narrow, ref):
    edit(
        narrow, ".kicad_pcb", lambda t: t.replace('"F1"', f'"{ref}"').replace("Fuse:Fuse_1206", "Mine:P_1206")
    )
    assert lines(narrow)[0].startswith("fail current path /FUSED")


def test_the_same_track_on_an_inner_layer_is_held_to_the_inner_curve():
    board = types.SimpleNamespace(cu_um={"In1.Cu": 35.0}, copper=["F.Cu", "In1.Cu", "B.Cu"])
    board.outer = lambda layer: layer != "In1.Cu"
    cut = currentpaths.Cut(2.0, 0.5, [("track", "In1.Cu", 0.8, (0, 0), "/A")], [0])
    text, limit, _ = currentpaths.describe(cut, LIMITS, board)
    assert "make it at least 2.04 mm wide on In1.Cu" in limit and "In1.Cu" in text


def test_a_load_marked_not_fitted_still_carries_its_stated_current(narrow):
    edit(
        narrow,
        ".kicad_pcb",
        lambda t: t.replace("(attr through_hole)", "(attr through_hole dnp exclude_from_bom)"),
    )
    assert lines(narrow)[0].startswith("fail current path /FUSED")


def test_a_fuse_marked_not_fitted_leaves_its_load_without_a_source(narrow):
    edit(narrow, ".kicad_pcb", lambda t: t.replace("(attr smd)", "(attr smd dnp)"))
    assert any(line.startswith("not judged current path /FUSED: no source found") for line in lines(narrow))


def test_a_supply_input_stated_at_0_amps_is_refused(tmp_path):
    folder = copy("pass-current-paths", tmp_path)
    edit(folder, ".kicad_pcb", lambda t: t.replace('(pintype "passive")', '(pintype "power_in")'))
    state(folder, currents={"J2.1": amps(0)})
    project = types.SimpleNamespace(dir=folder, pcb=folder / "paths.kicad_pcb")
    got = currentpaths.gate(project, None, False, None)
    assert got["red"] and "0 A, and the pin is a supply input" in got["failures"][0]


@pytest.mark.parametrize(
    ("changes", "words"),
    [
        ({"currents": {"J9.1": {"amps": 1, "source": "x"}}}, "no such part"),
        ({"currents": {"J2.7": {"amps": 1, "source": "x"}}}, "no pin 7"),
        ({"currents": {"J2.1": {"amps": 1}}}, "source"),
        ({"contacts": {"J2": {"amps": 0, "source": "x"}}}, "contacts: J2: amps"),
        ({"loads": {}}, "loads"),
    ],
)
def test_a_statement_that_does_not_fit_the_board_is_refused_by_name(tmp_path, changes, words):
    folder = copy("pass-current-paths", tmp_path)
    state(folder, **changes)
    project = types.SimpleNamespace(dir=folder, pcb=folder / "paths.kicad_pcb")
    got = currentpaths.gate(project, None, False, None)
    assert got["red"] and words in got["failures"][0], got


def test_a_number_stated_otherwise_in_ratings_json_is_refused(tmp_path):
    folder = copy("pass-current-paths", tmp_path)
    rated = {"pack": "nasa-eee-inst-002", "nets": {}, "parts": {"J2.1": {"amps": 1, "source": "a test's"}}}
    (folder / "ratings.json").write_text(json.dumps(rated), encoding="utf-8")
    project = types.SimpleNamespace(dir=folder, pcb=folder / "paths.kicad_pcb")
    assert "state it 1 time" in currentpaths.gate(project, None, False, None)["failures"][0]


# ---------------------------------------------------------------- the flow


def strip(*sizes: float) -> tuple[currentpaths.Flow, list[int]]:
    g = currentpaths.Flow()
    nodes = [g.node() for _ in range(len(sizes) + 1)]
    for i, wide in enumerate(sizes):
        g.link(nodes[i], nodes[i + 1], "copper", wide * 0.035, ("track", "F.Cu", wide, (i, 0), "/A"))
    return g, nodes


def test_2_parallel_tracks_share_and_1_alone_does_not():
    g, nodes = strip(1.0, 0.5, 1.0)
    cuts, whole = currentpaths.judge_flow(g, [nodes[0]], [(nodes[-1], 2.0)], LIMITS)
    assert whole and [c.pieces[0][2] for c in cuts] == [0.5]
    g.link(nodes[1], nodes[2], "copper", 0.5 * 0.035, ("track", "F.Cu", 0.5, (1, 1), "/A"))
    assert currentpaths.judge_flow(g, [nodes[0]], [(nodes[-1], 2.0)], LIMITS) == ([], True)


def test_a_thin_branch_to_a_small_load_holds_and_the_trunk_carries_both():
    """2 A at the end and 0.3 A on a 0.1 mm branch (0.45 A): at the slope of 2.3 A the branch alone would
    fail. The trunk before the branch carries 2.3 A and asks 0.948 mm."""
    g, nodes = strip(0.9, 0.9)
    tap = g.node()
    g.link(nodes[1], tap, "copper", 0.1 * 0.035, ("track", "F.Cu", 0.1, (1, 1), "/A"))
    cuts, _ = currentpaths.judge_flow(g, [nodes[0]], [(nodes[2], 2.0), (tap, 0.3)], LIMITS)
    assert [(c.amps, c.pieces[0][3]) for c in cuts] == [(pytest.approx(2.3), (0, 0))]


def test_a_thin_branch_under_its_own_load_fails_beside_a_great_trunk():
    g, nodes = strip(5.0, 5.0)
    tap = g.node()
    g.link(nodes[1], tap, "copper", 0.1 * 0.035, ("track", "F.Cu", 0.1, (1, 1), "/A"))
    cuts, _ = currentpaths.judge_flow(g, [nodes[0]], [(nodes[2], 4.0), (tap, 0.6)], LIMITS)
    assert [(c.amps, c.lost) for c in cuts] == [(0.6, [1])]


def test_a_clamp_is_no_way_for_a_supply():
    """A Zener or a TVS conducts in a fault alone: the gate resistor behind the guard's clamp D2 is no
    load of the supply, and the board whose copper carries its 0.5 A says nothing."""
    folder = BOARDS / "pass-block-guard"
    project = types.SimpleNamespace(dir=folder, pcb=folder / "guard.kicad_pcb")
    found = currentpaths.gate(project, None, False, cli())
    assert found["failures"] + found["warnings"] == []
    q = types.SimpleNamespace(number="1", name="K", net="/VSYS")
    r = types.SimpleNamespace(number="2", name="A", net="/G")
    clamp = types.SimpleNamespace(
        dnp=False,
        facts=None,
        ref="D2",
        symbol="Device:D_Zener",
        footprint="",
        pins=[q, r],
        nets=lambda: ["/VSYS", "/G"],
    )
    assert currentpaths.passes(clamp) == []
    clamp.symbol = "Device:D_Schottky"
    assert currentpaths.passes(clamp) == [("/G", "/VSYS", True)]


def test_copper_that_joins_nothing_is_said_not_to_join():
    g, nodes = strip(1.0)
    assert currentpaths.judge_flow(g, [nodes[0]], [(g.node(), 1.0)], LIMITS)[1] is False


def test_a_pours_neck_is_measured_exact_and_a_slant_one_never_too_narrow():
    neck = [
        (0, 0),
        (10, 0),
        (10, 4),
        (12, 4),
        (12, 0),
        (22, 0),
        (22, 10),
        (12, 10),
        (12, 5),
        (10, 5),
        (10, 10),
        (0, 10),
    ]
    for turn, least, most in ((0, 0.999, 1.001), (90, 0.999, 1.001), (45, 1.0, math.sqrt(2) * 1.1)):
        r = math.radians(turn)
        poly = [(x * math.cos(r) - y * math.sin(r), x * math.sin(r) + y * math.cos(r)) for x, y in neck]
        g = currentpaths.Flow()
        pour = currentpaths.Pour(g, "/A", "F.Cu", [poly], 0.035)

        def at(x, y, r=r, pour=pour):
            p = x * math.cos(r) - y * math.sin(r), x * math.sin(r) + y * math.cos(r)
            return pour.under((p[0] - 2, p[1] - 2, p[0] + 2, p[1] + 2), lambda *_: True)

        root, end = g.node(), g.node()
        for cell in at(3, 5):
            g.link(root, cell, "join")
        for cell in at(19, 5):
            g.link(cell, end, "join")
        cuts, whole = currentpaths.judge_flow(g, [root], [(end, 20.0)], LIMITS)
        assert whole and least <= sum(w[2] for w in cuts[0].pieces) <= most, turn


def test_a_supply_copper_json_names_is_left_to_the_copper_check(tmp_path):
    """1 fault prints 1 line. fail-copper-neck carries 1 A through 0.3 mm of track for 4 mm, and its
    copper.json names +5V: `workcenter copper` owns that neck (`+5V current density`), and this check says
    nothing of the net. The same board with no copper.json has nobody else to hold the neck: it fails here."""
    board = BOARDS / "fail-copper-neck"
    assert "+5V" in json.loads((board / "copper.json").read_text(encoding="utf-8"))["nets"]
    assert not [line for line in lines(board) if "+5V" in line]
    alone = tmp_path / "strip"
    shutil.copytree(board, alone, ignore=shutil.ignore_patterns("copper.json", "build"))
    found = [line for line in lines(alone) if "+5V" in line]
    assert len(found) == 1, found
    assert found[0].startswith("fail current path +5V from J1.1 to J2.1: 1 A through 1 track")


# ---------------------------------------------------------------- the gate itself


@pytest.mark.engine
@pytest.mark.skipif(engine_absent("kicad-cli"), reason="kicad-cli is not installed")
@pytest.mark.parametrize("name", ["pass-current-paths", *(f"fail-current-{f}" for f in FAULTS)])
def test_the_drc_gate_is_red_for_the_planted_fault_alone(name, tmp_path):
    proc = subprocess.run(
        [sys.executable, str(CLI), "drc", str(BOARDS / name), "--out", str(tmp_path), "--strict"],
        capture_output=True,
        text=True,
        check=False,
    )
    good = name.startswith("pass")
    assert proc.returncode == (0 if good else 1), proc.stdout + proc.stderr
    assert "0 errors, 0 warnings (0 unconnected, 0 parity)" in proc.stdout, proc.stdout
    assert ("current-paths: " in proc.stdout) is not good, proc.stdout
