"""The decision log (tools/decisions.py): what a `workcenter design` run chose, with its reason and source.

The fixture boards are pass-block-protect, whose parts tools/placer.py places by the block's rules, and
pass-block-buck, whose block picks from a stock and places by its own fixed offsets. The buck's sums are
worked out by hand in tests/test_blocks.py.
"""

from __future__ import annotations

import json
import shutil
import subprocess
import sys
import uuid
from pathlib import Path

import pytest
from conftest import engine

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools"))

import blocks  # noqa: E402
import decisions  # noqa: E402
import kicadgen  # noqa: E402
import placer  # noqa: E402
import routers  # noqa: E402

# The document the buck block's log entries name as their source, held here as the block writes it.
CITES = {"ti-slva477c": "equation 1, page 2; equation 4, page 3"}
CLI = ROOT / "tools" / "workcenter"
BOARDS = ROOT / "tests" / "boards"

needs_libs = pytest.mark.skipif(
    not (kicadgen.SYMBOL_DIR / "Device.kicad_sym").is_file(),
    reason="KiCad symbol libraries are not installed",
)
needs_route = engine(
    pytest.mark.skipif(
        shutil.which("kicad-cli") is None or bool(routers.get(routers.FREEROUTING).absent()),
        reason="kicad-cli or FreeRouting is not installed",
    )
)
# The buck fixtures pour GND under their fast nets (the return path check): `design` fills a pour with
# kicad-cli and reads its pieces with pcbnew, with no route.
needs_fill = engine(
    pytest.mark.skipif(shutil.which("kicad-cli") is None, reason="kicad-cli fills the board's pour")
)


@pytest.fixture(autouse=True)
def no_log_left():
    yield
    decisions.stop()


def run(*argv: str) -> subprocess.CompletedProcess:
    return subprocess.run([sys.executable, str(CLI), *argv], capture_output=True, text=True, check=False)


def design(folder: Path, out: Path, *more: str) -> dict:
    """1 run of `workcenter design` on a fixture's design file, written into `out`: its log."""
    proc = run("design", str(folder / "design.py"), "--out", str(out), "--json", *more)
    assert proc.returncode == 0, proc.stdout + proc.stderr
    said = json.loads(proc.stdout)["decisions"]
    log = json.loads((out / "build" / "decisions.json").read_text(encoding="utf-8"))
    assert said["entries"] == len(log["decisions"]) and said["no_source"] == log["no_source"]
    return log


def by_id(log: dict) -> dict[str, dict]:
    ids = [e["id"] for e in log["decisions"]]
    assert len(ids) == len(set(ids)), "an id stands once"
    return {e["id"]: e for e in log["decisions"]}


def well_formed(log: dict) -> None:
    assert log["schema"] == decisions.SCHEMA
    for e in log["decisions"]:
        assert set(e) == set(decisions.FIELDS), e["id"]
        assert e["stage"] in decisions.STAGES and e["what"] and e["reason"], e
        if e["source"] is not None:
            assert e["source"]["kind"] in decisions.KINDS and e["source"]["text"], e
    assert log["no_source"] == sum(e["source"] is None for e in log["decisions"])


@needs_libs
@needs_route
def test_every_part_and_every_track_of_a_routed_fixture_has_an_entry(tmp_path):
    """The proposal's "Done when", read off the written board and not off the design in memory: each
    footprint and each track of the .kicad_pcb finds its entry. A 2nd run writes the same log and the
    same board, byte for byte."""
    outs = [tmp_path / "a", tmp_path / "b"]
    for out in outs:
        log = design(BOARDS / "pass-block-protect", out, "--route", "--router", "freerouting")
    well_formed(log)
    pcb = outs[0] / "protect.kicad_pcb"
    copper = kicadgen.board_copper(pcb)
    power = {"CELL+", "CELL-", "GND"}
    assert len(copper["segments"]) > 20 and power <= {s[0] for s in copper["segments"]}
    refs = {f[0] for f in copper["footprints"]}
    assert refs == {"J1", "J2", "U1", "R1", "R2", "C1", "Q1", "Q2"}
    for ref in refs:
        found = {e["stage"] for e in log["decisions"] if ref in e["refs"]}
        assert {"part pick", "placement"} <= found, ref
    for net, _, _, width, _ in copper["segments"]:
        assert decisions.of_track(log, net, width), (net, width)
    assert decisions.uncovered(log, copper) == {"parts": [], "tracks": []}
    if copper["vias"]:
        assert any(e["stage"] == "layer change" for e in log["decisions"])
    assert any(e["stage"] == "routing order" for e in log["decisions"])
    for name in ("protect.kicad_pcb", "protect.kicad_sch", "protect.kicad_pro", "build/decisions.json"):
        assert (outs[0] / name).read_bytes() == (outs[1] / name).read_bytes(), name
    listed = run("decisions", str(outs[0]), "--stage", "track width", "--net", "GND")
    assert listed.returncode == 0 and "GND" in listed.stdout
    assert "every part and every track has an entry" in listed.stdout
    # A board changed since says so: the log is not that board's any more.
    pcb.write_text(pcb.read_text(encoding="utf-8") + "\n", encoding="utf-8")
    assert "has changed since" in run("decisions", str(outs[0])).stdout


@needs_libs
@pytest.mark.parametrize("name", ["protect", "shunt", "guard", "display"])
def test_the_copper_a_fixture_commits_is_covered(name):
    """The same with no router: the design of a fixture placed by rules, with the routed copper of the
    fixture's own .kicad_pcb read back into it. Every part and every track, the power nets' too, has an
    entry; a track at a width nothing chose is found missing."""
    folder = BOARDS / f"pass-block-{name}"
    decisions.start(folder / "design.py")
    d = kicadgen.load_design(folder / "design.py")
    copper = kicadgen.board_copper(folder / f"{name}.kicad_pcb")
    d.segments, d.vias = list(copper["segments"]), list(copper["vias"])
    log = decisions.compose(d, {"route": {"chosen": "FreeRouting", "router": "freerouting"}})
    well_formed(log)
    by_id(log)
    drawn = {net.removeprefix("/") for net, *_ in copper["segments"]}
    assert len(copper["segments"]) > 10 and drawn & set(d.power_nets), name
    assert {ref for ref, _, _ in copper["footprints"]} == {p.ref for p in d.parts}
    for ref in (p.ref for p in d.parts):
        assert {"part pick", "placement"} <= {e["stage"] for e in decisions.of_part(log, ref)}, ref
    assert decisions.uncovered(log, copper) == {"parts": [], "tracks": []}
    held = {e["nets"][0]: e for e in log["decisions"] if e["stage"] == "layer change"}
    assert set(held) == {net.removeprefix("/") for net, *_ in copper["vias"]}
    net, a, b, width, layer = copper["segments"][0]
    copper["segments"].append((net, a, b, width + 0.01, layer))
    copper["footprints"].append(("X9", (0, 0), ()))
    missing = decisions.uncovered(log, copper)
    assert missing["parts"] == ["X9"] and len(missing["tracks"]) == 1


@needs_libs
def test_a_placed_board_names_the_rule_and_the_measure(tmp_path):
    ids = by_id(design(BOARDS / "pass-block-protect", tmp_path))
    c1 = ids["placement/C1"]
    d = blockbattery().by_rules("protect")
    part = next(p for p in d.parts if p.ref == "C1")
    pin = next(k for k, net in next(p for p in d.parts if p.ref == "U1").nets.items() if net == "U1_BAT")
    gap = placer._gap(  # copper to copper, on the design's own pads
        *((b.x1, b.y1, b.x2, b.y2) for b in (d.pad_box("C1", "1"), d.pad_box("U1", pin)))
    )
    assert c1["what"].startswith(f"C1 placed {gap:.2f} mm from U1 pin {pin} (U1_BAT)")
    assert f"({part.pcb_at[0]:g}, {part.pcb_at[1]:g})" in c1["what"]
    assert f"near C1 to U1 pin {pin} within 1 mm" in c1["reason"]
    assert c1["source"] is None, "the block's reach of 1 mm names no document"
    assert len(c1["alternatives"]) == 3 and all("degrees" in a for a in c1["alternatives"])
    # A header the design file puts there: the line of the file is the source, not a document.
    j1 = ids["placement/J1"]
    assert j1["source"]["kind"] == "design" and "block_battery.py:" in j1["source"]["text"]
    assert j1["alternatives"] == []


def blockbattery():
    sys.path.insert(0, str(BOARDS))
    import block_battery

    return block_battery


@needs_libs
@needs_fill
def test_the_buck_blocks_sums_picks_and_fixed_places(tmp_path):
    log = design(BOARDS / "pass-block-buck-2x", tmp_path)
    well_formed(log)
    ids = by_id(log)
    duty = ids["block-value/U1/D"]
    assert duty["what"] == "U1: D = 3.3 V / (5.25 V x 0.9) = 0.6984"
    assert duty["source"] == {"kind": "document", "text": "TI SLVA477C, equation 1, page 2"}
    assert duty["refs"] == ["U1"]
    coil = ids["part-pick/L1"]
    assert "Coilcraft XAL4020-222MEC" in coil["what"]
    assert coil["source"]["kind"] == "document" and "SLVA477C, equation 4, page 3" in coil["source"]["text"]
    # At 1.0 A the first stocked inductor saturates too low (1.593 A with the margin, over its 1.26 A).
    assert coil["alternatives"] == ["SRN2010TA-2R2M saturates at 1.26 A"]
    assert ids["part-pick/J1"]["source"]["kind"] == "design"
    # The block puts its parts at offsets of its own: no document, so the log flags each.
    for ref in ("U1", "L1", "C1", "C2"):
        assert ids[f"placement/{ref}"]["source"] is None, ref
        assert "offset" in ids[f"placement/{ref}"]["reason"]


@needs_libs
def test_the_log_changes_no_choice(tmp_path):
    """The same design built with the recorder on and off: the same files, byte for byte."""
    texts = []
    for on in (False, True):
        if on:
            decisions.start(BOARDS / "pass-block-protect" / "design.py")
        d = kicadgen.load_design(BOARDS / "pass-block-protect" / "design.py")
        texts.append((d.board(), d.schematic(), d.project(), json.dumps(d.files)))
        if on:
            assert decisions.compose(d, {})["decisions"]
    assert texts[0] == texts[1]
    assert decisions.LOG is not None
    decisions.stop()
    assert decisions.LOG is None


def small(**kwargs) -> kicadgen.Design:
    d = kicadgen.Design("t", uuid.UUID(int=7), outline=(100.0, 100.0, 130.0, 120.0), **kwargs)
    d.power_nets = {"+5V": "+5V", "GND": "GND"}
    r = "Resistor_SMD:R_0603_1608Metric"
    d.add("R1", "Device:R", "1k", r, (50.8, 50.8), {"1": "+5V", "2": "MID"}, pcb_at=(105.0, 110.0))
    d.add("R2", "Device:R", "1k", r, (76.2, 50.8), {"1": "MID", "2": "GND"}, pcb_at=(115.0, 110.0),
          datasheet="https://example.org/r.pdf")  # fmt: skip
    return d


@needs_libs
def test_widths_say_who_set_them():
    decisions.start(Path(__file__))
    d = small()
    d.net_class("POWER", ["+5V"], width=0.6)
    d.track("+5V", [(101.0, 110.0), (104.0, 110.0)])
    d.track("+5V", [(101.0, 112.0), (104.0, 112.0)], width=0.4)
    d.track("MID", [(106.0, 110.0), (114.0, 110.0)])
    d.via("MID", 110.0, 115.0)
    log = decisions.compose(d, {})
    ids = by_id(log)
    wide = ids["track-width/%2B5V"]
    assert wide["what"] == "+5V: 0.6 mm wide, 1 track of 3 mm on F.Cu"
    assert wide["source"]["kind"] == "design" and "test_decisions.py:" in wide["source"]["text"]
    other = ids["track-width/%2B5V/other"]
    assert "0.4 mm" in other["what"] and other["alternatives"] == ["0.6 mm, the width of class POWER"]
    assert other["source"]["kind"] == "design"
    # Via's own default width, which no document sets: a guess, and flagged as one.
    assert ids["track-width/MID"]["source"] is None
    assert "default" in ids["track-width/MID"]["reason"]
    assert ids["layer-change/MID/hand"]["source"]["kind"] == "design"
    assert ids["part-pick/R2"]["source"] == {"kind": "document", "text": "https://example.org/r.pdf"}
    assert decisions.of_track(log, "/MID", 0.25) and not decisions.of_track(log, "/MID", 0.3)


@needs_libs
def test_rule_overrides_are_entries_with_what_they_replace():
    decisions.start(Path(__file__))
    d = small(fab="jlcpcb-2layer")
    d.rules = {"min_hole_clearance": 0.2}
    d.defined_nets = {"EN": "an internal pull-down, the datasheet's page 3"}
    ids = by_id(decisions.compose(d, {}))
    hole = ids["rule-override/min_hole_clearance"]
    assert hole["what"] == "min_hole_clearance is 0.2 in place of 0.25"
    assert hole["source"]["kind"] == "design" and hole["alternatives"] == ["0.25"]
    fab = ids["rule-override/fab/min_track_width"]
    assert fab["what"] == "min_track_width is 0.1 in place of 0"
    assert fab["source"]["kind"] == "document"
    assert "rules/jlcpcb-2layer.kicad_dru" in fab["source"]["text"]
    assert "https://jlcpcb.com/capabilities/pcb-capabilities, read 2026-11-17" in fab["source"]["text"]
    assert "internal pull-down" in ids["rule-override/held/EN"]["reason"]


@needs_libs
def test_ids_outlive_a_change_of_value():
    def ids(value: str, x: float) -> set[str]:
        decisions.start(Path(__file__))
        d = small()
        d.parts[0].value, d.parts[0].pcb_at = value, (x, 110.0)
        return set(by_id(decisions.compose(d, {})))

    assert ids("1k", 105.0) == ids("2k", 106.0)


def test_a_sum_gives_its_text_its_sources_and_its_parts():
    line = "C2, C3: 10 uF [TI X, table 4, page 9]; 20 uF, within 47 uF [TI X, page 10 [note 2]; Y, page 1]"
    assert decisions.read_sum(line) == (
        ["C2", "C3"],
        "C2, C3: 10 uF; 20 uF, within 47 uF",
        "TI X, table 4, page 9; TI X, page 10 [note 2]; Y, page 1",
    )
    assert decisions.read_sum("not judged: heat: no figure") == ([], "not judged: heat: no figure", "")
    assert decisions.read_sum("U1: a [cut short") == (["U1"], "U1: a [cut short", "")


def test_two_blocks_equal_sums_and_repeated_quantities_keep_ids_apart():
    decisions.start(Path(__file__))
    one = blocks.Block("a", ["U1: X = 1 [D, page 1]", "U1: X = 2 [D, page 2]"], {}, [])
    blocks.join("all", one)  # the joined block repeats its parts' sums: they stand once
    d = kicadgen.Design("t", uuid.UUID(int=7))
    assert [e["id"] for e in decisions.compose(d, {})["decisions"]] == [
        "block-value/U1/X",
        "block-value/U1/X/2",
    ]


def test_the_router_entry_says_who_chose_and_what_was_passed_over():
    decisions.start(Path(__file__))
    d = kicadgen.Design("t", uuid.UUID(int=7))
    route = {
        "chosen": "auto took FreeRouting 1.9.0 first: 7 connections, below the 60",
        "router": "freerouting",
    }
    auto = by_id(decisions.compose(d, {"route": route}))["routing-order/router"]
    assert auto["source"]["kind"] == "rule" and "AUTO_CONNECTIONS" in auto["source"]["text"]
    assert auto["alternatives"] == ["Tracewright"]
    route["chosen"] = "FreeRouting 1.9.0, named by --router freerouting"
    named = by_id(decisions.compose(d, {"route": route}))["routing-order/router"]
    assert named["source"]["kind"] == "command"


def record(tmp_path: Path) -> Path:
    entries = [
        decisions.entry("part pick", "R1", "R1 is 1k", "the design states it", None, refs=["R1"]),
        decisions.entry(
            "track width", "+5V", "+5V: 0.5 mm", "class P", ("rule", "row 1"), nets=["+5V"], widths=[0.5]
        ),
    ]
    decisions.save(tmp_path / "build", {"design": {"name": "t"}}, entries)
    return tmp_path


def test_the_command_lists_and_filters(tmp_path):
    record(tmp_path)
    full = run("decisions", str(tmp_path))
    assert full.returncode == 0, full.stderr
    assert "R1 is 1k" in full.stdout and "NO SOURCE" in full.stdout and "row 1" in full.stdout
    assert "2 decisions, 1 with no source" in full.stdout
    for flags, kept in (
        (("--part", "R1"), ["part-pick/R1"]),
        (("--net", "/+5V"), ["track-width/%2B5V"]),
        (("--stage", "part pick"), ["part-pick/R1"]),
        (("--no-source",), ["part-pick/R1"]),
        (("--id", "track-width/%2B5V"), ["track-width/%2B5V"]),
        (("--part", "R9"), []),
    ):
        proc = run("decisions", str(tmp_path), *flags, "--json")
        assert proc.returncode == 0, proc.stderr
        assert [e["id"] for e in json.loads(proc.stdout)["decisions"]] == kept, flags


def test_no_log_is_a_skip_and_a_broken_one_a_failure(tmp_path):
    none = run("decisions", str(tmp_path))
    assert none.returncode == 2 and "workcenter design" in none.stdout
    (tmp_path / "build").mkdir()
    for text in (
        "{",
        "[]",
        '{"schema": 99, "decisions": []}',
        '{"schema": 1, "runs": {}, "decisions": [{}]}',
    ):
        (tmp_path / "build" / "decisions.json").write_text(text, encoding="utf-8")
        broken = run("decisions", str(tmp_path))
        assert broken.returncode == 1 and "Traceback" not in broken.stderr, text
        assert "decisions.json" in broken.stdout


def test_a_run_replaces_its_own_entries_and_keeps_the_other_commands(tmp_path):
    record(tmp_path)
    pick = decisions.entry(
        "part pick", "stock/R1", "R1: B stands in for A", "A is out", None, refs=["R1"], command="stock"
    )
    decisions.save(tmp_path / "build", {"stock": {}}, [pick])
    ids = [e["id"] for e in decisions.load(tmp_path / "build")["decisions"]]
    assert ids == ["part-pick/R1", "part-pick/stock/R1", "track-width/%2B5V"]


def test_the_stocks_picks_name_no_count_of_a_supplier(tmp_path):
    """An approved alternate that stands in is a pick; a supplier's terms let no count of its stock be kept
    outside its own record, so the entry carries the text the timing log takes."""
    import stock

    def part(mpn: str, role: str, n: int) -> dict:
        got = {"state": "ok", "stock": n, "offers": [], "read": "2026-12-24"}
        return {"mpn": mpn, "role": role, "approved": "yes", "why": "", "answers": {"mouser": got}}

    line = {"refs": ["R1", "R2"], "value": "1k", "footprint": "R", "qty": 2,
            "parts": [part("AAA", "primary", 0), part("BBB", "alternate", 98765)]}  # fmt: skip
    snapshot = {"order": ["mouser"], "boards": 1, "lines": [line], "read": "2026-12-24", "assembler": ""}
    decisions.stock_picks(None, tmp_path, snapshot, stock.judge_live(snapshot))
    log = decisions.load(tmp_path)
    (e,) = log["decisions"]
    assert e["id"] == "part-pick/stock/R1" and e["refs"] == ["R1", "R2"] and e["command"] == "stock"
    assert "BBB" in e["what"] and e["alternatives"] and "AAA" in e["alternatives"][0]
    assert e["source"]["kind"] == "rule" and "98765" not in json.dumps(log)


def test_a_fault_of_the_log_is_a_line_and_not_the_designs(tmp_path):
    """A note that fails lets the call it stands in go on; the run says so and leaves no log."""
    record(tmp_path)
    decisions.start(tmp_path / "design.py")
    decisions.net_class([], None)  # a list is no name to keep a class by
    d = kicadgen.Design("t", uuid.UUID(int=7))
    said = decisions.finish(d, {"files": ["x"]}, tmp_path)
    assert "net_class: TypeError" in said["failed"] and "net_class" in decisions.said(said)
    assert not (tmp_path / "build" / "decisions.json").exists()


@needs_libs
def test_a_second_design_with_the_same_references_lends_nothing():
    """A design file that builds another design first: each part's line is its own."""
    decisions.start(Path(__file__))
    one, two = small(), small()
    assert one.parts[0].ref == two.parts[0].ref
    one.parts[0].pcb_at = (106.0, 110.0)
    moved = by_id(decisions.compose(one, {}))["placement/R1"]
    assert "moved it after" in moved["reason"]
    assert "fixes it there" in by_id(decisions.compose(two, {}))["placement/R1"]["reason"]


def test_a_route_not_kept_leaves_the_log_of_the_board_that_stays(tmp_path):
    record(tmp_path)
    before = (tmp_path / "build" / "decisions.json").read_bytes()
    decisions.start(tmp_path / "design.py")
    d = kicadgen.Design("t", uuid.UUID(int=7))
    for route in ({"worse": {}}, {"not_judged": "x"}, {"failed": "x"}, {"skip": "x"}, {"refused": ["x"]}):
        said = decisions.finish(d, {"route": route, "files": ["x"]}, tmp_path)
        assert said["kept"], route
    assert (tmp_path / "build" / "decisions.json").read_bytes() == before
