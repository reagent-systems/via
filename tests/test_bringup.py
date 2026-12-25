"""`workcenter bringup`: the first power-on checklist (tools/bringup.py).

The pure tests build a circuit from ratings' own classes, with facts made up for the test, and the pads of
a board from KiCad's text. The command's tests run it on copies of the block fixtures.
"""

from __future__ import annotations

import argparse
import importlib.machinery
import importlib.util
import json
import shutil
import subprocess
import sys
from pathlib import Path

import pytest
from conftest import engine

ROOT = Path(__file__).resolve().parents[1]
CLI = ROOT / "tools" / "workcenter"
BOARDS = ROOT / "tests" / "boards"
sys.path.insert(0, str(ROOT / "tools"))
import bringup  # noqa: E402
import kicadgen  # noqa: E402
import ratings  # noqa: E402

# The documents this file cites, by their ids in rules/references/index.json (`workcenter references rules`).
CITES = {"ti-slva477c": "equation 11: a divider's output; section 2: the efficiency of 0.9"}

needs_kicad = engine(pytest.mark.skipif(shutil.which("kicad-cli") is None, reason="kicad-cli absent"))
SOURCE = {"document": "made up", "read": "2026-12-24", "second_reader": "no"}


# ---------------------------------------------------------------- a circuit of 4 regulated rails
#
# J1 brings VIN in, F1 joins it to VF. U1, a buck, makes +5V from VF; R3 pulls its EN up to VF. Its PG
# holds U2's EN, with R4 up to +5V: U2, an LDO, makes +3V3. U4, a controller on +3V3, drives the EN of U3,
# which makes +1V8 into U5.


def ic(family: str, *pins: dict, **more) -> ratings.Facts:
    return ratings.Facts("t.json", "ic", {"family": family, "pins": list(pins), "source": SOURCE, **more})


def pin(number: str, name: str, role: str, **more) -> dict:
    return {"numbers": [number], "name": name, "role": role, "page": 3, **more}


def passive(kind: str, **more) -> ratings.Facts:
    return ratings.Facts("t.json", kind, {"source": SOURCE, **more})


GROUND = pin("2", "GND", "ground")
LDO = [
    pin("1", "IN", "supply", abs=[-0.3, 6.0], amps=0.001),
    GROUND,
    pin("3", "EN", "input", abs=[-0.3, 6.0]),
]
FACTS = {
    "J1": passive("connector"),
    "F1": passive("fuse", amps=3.0),
    "L1": passive("inductor", tolerance=0.2, amps_saturation=9.0),
    **{r: passive("resistor", tolerance=0.0, watts=0.1, volts=50.0) for r in ("R1", "R2", "R3", "R4")},
    "U1": ic(
        "regulator.switching",
        pin("1", "VIN", "supply", abs=[-0.3, 18.0], operating=[4.5, 16.0], amps=0.002),
        GROUND,
        pin("3", "EN", "input", abs=[-0.3, 18.0]),
        pin("4", "SW", "switched", abs=[-0.3, 18.0], swing=["GND", "VIN"]),
        pin("5", "FB", "feedback", abs=[-0.3, 5.5], volts=[0.8, 0.8], amps=3.0),
        pin("6", "PG", "open_drain", abs=[-0.3, 6.0], swing=["GND"]),
        switching={"topology": "buck", "hertz": [1e6, 1e6], "page": 5},
    ),
    "U2": ic("regulator.linear", *LDO, pin("5", "OUT", "regulated", volts=[3.2, 3.4], amps=0.5)),
    "U3": ic("regulator.linear", *LDO, pin("5", "OUT", "regulated", volts=[1.7, 1.9], amps=0.5)),
    "U4": ic(
        "digital",
        pin("1", "VDD", "supply", abs=[-0.3, 4.0], amps=0.1),
        GROUND,
        pin("3", "PA0", "io", abs=[-0.3, 4.0], swing=["GND", "VDD"]),
    ),
    "U5": ic("digital", pin("1", "VDD", "supply", abs=[-0.3, 2.5], amps=0.2), GROUND),
}
PARTS = {
    "J1": {"1": "VIN", "2": "GND"},
    "F1": {"1": "VIN", "2": "VF"},
    "U1": {"1": "VF", "2": "GND", "3": "U1_EN", "4": "SW", "5": "FB", "6": "PG"},
    "L1": {"1": "SW", "2": "+5V"},
    "R1": {"1": "+5V", "2": "FB"},
    "R2": {"1": "FB", "2": "GND"},
    "R3": {"1": "VF", "2": "U1_EN"},
    "R4": {"1": "+5V", "2": "PG"},
    "U2": {"1": "+5V", "2": "GND", "3": "PG", "5": "+3V3"},
    "U3": {"1": "+5V", "2": "GND", "3": "EN18", "5": "+1V8"},
    "U4": {"1": "+3V3", "2": "GND", "3": "EN18"},
    "U5": {"1": "+1V8", "2": "GND"},
}
VALUES = {"R1": "42k", "R2": "8k", "R3": "100k", "R4": "10k", "L1": "10u"}


def tree(parts=PARTS, facts=FACTS, stated=None) -> bringup.Tree:
    """The circuit, judged as `ratings` judges it, and its power tree."""
    out, nets = {}, {}
    for ref, pins in parts.items():
        out[ref] = ratings.Part(ref, VALUES.get(ref, ""), "", f"t:{ref}", True, {}, dict(pins))
        for number, name in pins.items():
            nets.setdefault(name, []).append(ratings.Node(ref, number, "", "passive", False))
    for ref, found in facts.items():
        found.data["symbol"] = f"t:{ref}"
    net = ratings.Netlist(out, nets)
    project = ratings.Project("p", None, stated or {"GND": (0.0, 0.0), "VIN": (11.4, 12.6)}, {}, {})
    pack = ratings.read_pack(ROOT / "rules" / "ratings" / "nasa-eee-inst-002.json")
    worked = ratings.judge(net, {}, [f for r, f in facts.items() if r in parts], project, pack).worked
    return bringup.Tree(net, project, worked, {"VIN": "the adapter"})


def pads(*names: str, hidden: tuple[str, ...] = ()) -> dict:
    """A board with 1 pad on each net, of a part R9; the hidden ones under its body."""
    why = "its part's body covers it"
    return {
        n: [
            {"ref": "R9", "pad": str(i), "side": "top", "at": [i, 0], "size": 1.0, "test_point": False}
            | {"why": why if n in hidden else ""}
        ]
        for i, n in enumerate(names, 1)
    }


ALL = ("GND", "VIN", "VF", "+5V", "+3V3", "+1V8", "PG", "EN18", "U1_EN")


def rows(found: dict) -> dict[str, dict]:
    return {r["rail"]: r for step in found["steps"] for r in step["rails"]}


def test_the_rails_rise_in_the_order_their_supplies_and_enables_give():
    found = bringup.plan(tree(), pads(*ALL), [])
    assert [[r["rail"] for r in s["rails"]] for s in found["steps"]] == [
        ["VIN", "VF", "+5V", "+3V3"],
        ["+1V8"],
    ]
    assert found["steps"][0]["supply"]["set"] == 12.0 and found["steps"][0]["supply"]["at"] == ["J1.1"]
    assert found["steps"][1]["turn_on"] == "U4 pin 3 (PA0) must drive EN18 high"
    assert found["unreachable"] == [] and found["not_planned"] == []
    how = {r: [e["how"] for e in row["enables"]] for r, row in rows(found).items()}
    assert how["+5V"] == ["R3 pulls it up to VF"]
    assert how["+3V3"] == ["R4 pulls it up to +5V, and U1 pin 6 (PG) holds it low until released"]


def test_a_steps_current_limit_is_the_sum_of_what_runs_in_it():
    """U2 passes its 100 mA on, and +5V takes that, U2's and U3's 1 mA each: 102 mA at 5 V, over 0.9 of
    11.4 V [TI SLVA477C, section 2], is 49.7 mA; with U1's 2 mA and R1 over R2's 0.1 mA it is under 53 mA. In
    step 2, U3's 200 mA more come to 97.5 mA."""
    found = bringup.plan(tree(), pads(*ALL), [])
    first, second = (s["limits"][0] for s in found["steps"])
    base = 0.002 + 0.102 * 5.0 / (0.9 * 11.4)
    assert first["unknown"] == [] and base <= first["loads_amps"] <= base + 0.003
    assert second["loads_amps"] - first["loads_amps"] == pytest.approx(0.2 * 5.0 / (0.9 * 11.4), rel=1e-6)
    for lim in (first, second):
        assert lim["loads_amps"] <= lim["limit_amps"] <= lim["loads_amps"] * 1.1


def test_a_load_nothing_states_gives_no_limit_and_says_so():
    facts = {
        **FACTS,
        "U4": ic("digital", pin("1", "VDD", "supply", abs=[-0.3, 4.0]), GROUND, FACTS["U4"].data["pins"][2]),
    }
    found = bringup.plan(tree(facts=facts), pads(*ALL), [])
    assert found["steps"][0]["limits"][0]["limit_amps"] is None
    assert any("no current limit" in n and "U4 pin 1 (VDD) has no `amps`" in n for n in found["not_planned"])
    assert "**No current limit is worked out for VIN**" in bringup.markdown("b", found)


def test_each_rail_has_its_span_its_stop_and_their_sources():
    got = rows(bringup.plan(tree(), pads(*ALL), []))
    assert (got["VIN"]["min"], got["VIN"]["max"]) == (11.4, 12.6) and "the adapter" in got["VIN"]["source"]
    # 0.8 V x (1 + 42 / 8) = 5.0 V [TI SLVA477C, equation 11]
    assert got["+5V"]["min"] == pytest.approx(5.0) and got["+5V"]["max"] == pytest.approx(5.0)
    assert "R1 over R2" in got["+5V"]["source"]
    assert (got["+3V3"]["min"], got["+3V3"]["max"]) == (3.2, 3.4)
    assert got["+3V3"]["stop_above"]["volts"] == 4.0 and "U4 pin 1 (VDD)" in got["+3V3"]["stop_above"]["why"]
    assert got["VF"]["through"] == ["F1"]


def test_a_rail_is_stopped_at_the_least_rating_on_it():
    parts = {**PARTS, "C1": {"1": "+3V3", "2": "GND"}, "C2": {"1": "+1V8", "2": "GND"}}
    caps = {"C1": passive("capacitor.ceramic", volts=10.0), "C2": passive("capacitor.ceramic", volts=2.2)}
    got = rows(bringup.plan(tree(parts, {**FACTS, **caps}), pads(*ALL), []))
    assert got["+3V3"]["stop_above"]["volts"] == 4.0  # U4's pin, under C1's 10 V
    assert got["+1V8"]["stop_above"] == {"volts": 2.2, "why": "C2, its rating [made up]"}  # under U5's 2.5 V


def test_a_wrong_reading_names_the_part_the_circuit_gives():
    got = rows(bringup.plan(tree(), pads(*ALL), []))
    said = {
        name: "\n".join(f"{w['reading']}: {w['means']}" for w in row["wrong"]) for name, row in got.items()
    }
    assert "U1 has no input: read VF at R9 pad 3" in said["+5V"]
    assert "U1 pin 3 (EN) is low, which turns U1 off" in said["+5V"]
    assert "L1 is open or not soldered" in said["+5V"]
    # R2 open: no current in R1, so the output stands at the 0.8 V of the pin.
    assert "about 0.8 to 0.8 V, the reference itself: R2 is open or R1 is shorted" in said["+5V"]
    # exchanged: 0.8 x (1 + 8 / 42) = 0.952 V
    assert "0.9524 to 0.9524 V: R1 and R2 are fitted in each other's place" in said["+5V"]
    assert "feedback open: R1 is open, R2 is shorted" in said["+5V"]
    assert "F1 is open" in said["VF"]
    assert "swapped" in said["VIN"]


def test_a_power_good_pin_is_read_after_its_rail_and_names_what_it_holds_off():
    got = rows(bringup.plan(tree(), pads(*ALL), []))["+5V"]["power_good"]
    assert [(g["net"], g["pin"]) for g in got] == [("PG", "U1 pin 6 (PG)")]
    assert "+3V3 stays off with it" in got[0]["low"]


def test_a_rail_no_probe_reaches_is_named_with_its_regulator():
    found = bringup.plan(tree(), pads(*ALL, hidden=("+1V8",)), [])
    assert found["unreachable"] == [
        "rail +1V8 (U3): no pad a probe can reach: R9 pad 6: its part's body covers it"
    ]
    assert bringup.verdict(found) == "BRING-UP NOT READY (1 not reachable)"
    gone = bringup.plan(tree(), pads(*(n for n in ALL if n != "+3V3")), [])
    assert gone["unreachable"] == ["rail +3V3 (U2): the board holds no pad on +3V3"]


def test_an_enable_tied_to_0_v_holds_its_rail_off_and_a_ring_is_named():
    found = bringup.plan(tree({**PARTS, "U3": {**PARTS["U3"], "3": "GND"}}), pads(*ALL), [])
    assert found["steps"][1]["turn_on"] == "U3 pin 3 (EN) is tied to 0 V, which holds U3 off"
    # U1 enabled from U2's output, which U1 feeds
    ring = {**PARTS, "R3": {"1": "+3V3", "2": "U1_EN"}}
    found = bringup.plan(tree(ring), pads(*ALL), [])
    assert any("none rises first" in n for n in found["not_planned"])
    assert {"+5V", "+3V3", "+1V8"} <= set(rows(found))  # named, and still on the checklist


def test_a_decks_bound_on_a_rail_is_listed_with_its_source():
    bound = {"min": 3.1, "max": 3.5, "source": "R7"}
    read = {"analysis": "op", "quantity": "voltage", "unit": "V", "nodes": ["+3v3"], "conditions": []}
    decks = [{"name": "ldo", "bounds": {"v": bound}, "measures": {"v": read}}]
    found = bringup.plan(tree(), pads(*ALL), decks)
    assert [(b["min"], b["max"], b["steady"]) for b in rows(found)["+3V3"]["decks"]] == [(3.1, 3.5, True)]
    assert "- +3V3: 3.1 to 3.5 V (sim/ldo.cir, v: R7)" in bringup.markdown("b", found)


def test_a_source_that_also_stands_on_a_rail_the_board_makes_is_left_off():
    """A cell on its charger: the rail is read at what the regulator holds, not at the cell's span."""
    parts = {**PARTS, "J2": {"1": "+3V3", "2": "GND"}}
    stated = {"GND": (0.0, 0.0), "VIN": (11.4, 12.6), "+3V3": (2.5, 4.2)}
    found = bringup.plan(tree(parts, {**FACTS, "J2": passive("connector")}, stated), pads(*ALL), [])
    assert found["leave_off"] == [{"net": "+3V3", "at": ["J2.1"]}]
    assert (rows(found)["+3V3"]["min"], rows(found)["+3V3"]["max"]) == (3.2, 3.4)
    assert found["steps"][0]["limits"][0]["unknown"] == []


@pytest.mark.parametrize(
    ("name", "sense"),
    [("EN", "high"), ("~{EN}", "low"), ("nEN", "low"), ("EN_N", "low"), ("CE", "high"), ("EN/UVLO", "high")]
    + [
        ("SHDN", "low"),
        ("~{SHDN}", "high"),
        ("EN2", "high"),
        ("OUT", ""),
        ("SEN", ""),
        ("GND", ""),
        ("N", ""),
    ],
)
def test_the_sense_of_an_enable_comes_from_its_name(name, sense):
    assert bringup.enable_sense(name) == sense


def test_a_limit_is_rounded_up_and_never_down():
    assert bringup.limit_up(0.4012) == 0.41 and bringup.limit_up(0.41) == 0.41
    assert bringup.limit_up(1.0) == 1.0 and bringup.limit_up(0.0) == 0.0


# ---------------------------------------------------------------- the pads of the board


def part(ref: str, *pads: str, at: str = "10 20", side: str = "F", box: str = "-1 -1 1 1") -> str:
    x1, y1, x2, y2 = box.split()
    fab = f'(fp_rect (start {x1} {y1}) (end {x2} {y2}) (layer "{side}.Fab"))' if box != "0 0 0 0" else ""
    return (
        f'(footprint "L:F" (layer "{side}.Cu") (at {at}) (property "Reference" "{ref}" (at 0 0)) {fab}'
        + " ".join(pads)
        + ")"
    )


def smd(number: str, at: str, size: str, layers: str = '"F.Cu" "F.Mask"', net: str = "/V") -> str:
    return f'(pad "{number}" smd rect (at {at}) (size {size}) (layers {layers}) (net "{net}"))'


def read(*parts: str) -> list[dict]:
    return bringup.board_pads(kicadgen.parse(f"(kicad_pcb {' '.join(parts)})")).get("/V", [])


def test_a_pad_under_its_parts_body_is_not_reached_and_one_that_stands_out_is():
    under, out = read(part("U1", smd("1", "0 0", "1 1"), smd("2", "1 0", "1 0.5")))
    assert under["why"] == "its part's body covers it" and out["why"] == ""
    assert read(part("U1", smd("1", "0 0", "1 1"), box="0 0 0 0"))[0]["why"] == ""


def test_a_pad_with_its_mask_closed_is_not_reached():
    assert read(part("C1", smd("1", "2 0", "1 1", '"F.Cu"')))[0]["why"] == "solder mask covers it"


def test_a_plated_hole_is_reached_from_the_side_away_from_the_body():
    hole = '(pad "1" thru_hole circle (at 0 0) (size 1.7 1.7) (drill 1) (layers "*.Cu" "*.Mask") (net "/V"))'
    (got,) = read(part("J1", hole))
    assert (got["side"], got["why"]) == ("bottom", "")


def test_a_turned_parts_pad_stands_where_kicad_puts_it():
    """At 90 degrees, KiCad puts a pad 2 mm to the right of its part's origin 2 mm above it; the pad's own
    angle holds the part's, so in the part's axes it is not turned."""
    (got,) = read(part("C1", smd("1", "2 0 90", "1 3"), at="10 20 90", box="-1.4 -1 1.4 1"))
    assert got["at"] == [10, 18] and got["why"] == ""
    # a pad drawn square to the board on a turned part lies across the part: 3 mm along it, 1 mm across it
    (got,) = read(part("C1", smd("1", "0 0", "1 3"), at="10 20 90", box="-2 -0.6 2 0.6"))
    assert got["why"] == "its part's body covers it"
    # 1 mm along the part and 3 mm across it: under a body that reaches 2 mm across it, it is covered
    (got,) = read(part("C1", smd("1", "0 0 90", "1 3"), at="10 20 90", box="-0.6 -2 0.6 2"))
    assert got["why"] == "its part's body covers it"


def test_a_test_point_is_probed_before_a_connector_and_that_before_a_part():
    pad = smd("1", "2 0", "1 1")
    names = [part("C1", smd("1", "3 0", "2 2")), part("J1", pad), part("TP1", pad)]
    board = {"/V": read(*names)}
    assert bringup.probe_at("V", board)[0]["ref"] == "TP1"
    assert bringup.probe_at("V", {"/V": read(*names[:2])})[0]["ref"] == "J1"
    assert bringup.probe_at("W", board) == (None, "the board holds no pad on W")


# ---------------------------------------------------------------- the command


def run(*words: object) -> tuple[int, str]:
    proc = subprocess.run(
        [sys.executable, str(CLI), *map(str, words)], capture_output=True, text=True, check=False
    )
    return proc.returncode, proc.stdout + proc.stderr


def copy(tmp_path: Path, name: str) -> Path:
    """A fixture in a folder of its own, with the facts it finds above it."""
    shutil.copytree(BOARDS / "library", tmp_path / "library", dirs_exist_ok=True)
    return Path(shutil.copytree(BOARDS / name, tmp_path / name, ignore=shutil.ignore_patterns("build")))


def closed(folder: Path, net: str) -> None:
    """The mask closed over every pad of a net: the board of a rail nothing can be put on."""
    pcb = next(folder.glob("*.kicad_pcb"))
    root = kicadgen.parse(pcb.read_text(encoding="utf-8"))
    count = 0
    for footprint in (n for n in root if isinstance(n, list) and n[0] == "footprint"):
        for pad in (n for n in footprint if isinstance(n, list) and n[0] == "pad"):
            kids = {k[0]: k for k in pad if isinstance(k, list)}
            if "net" in kids and str(kids["net"][-1]).removeprefix("/") == net:
                kids["layers"][:] = [x for x in kids["layers"] if not str(x).endswith(".Mask")]
                count += 1
    assert count
    pcb.write_text(kicadgen.dumps(root) + "\n", encoding="utf-8")


@needs_kicad
def test_the_buck_fixtures_checklist_twice_the_same(tmp_path):
    """0.5 A at 3.44 V over 0.9 of 4.75 V [TI SLVA477C, section 2], with 41 uA of the board's own: 402 mA."""
    folder = copy(tmp_path, "pass-block-buck")
    code, said = run("bringup", folder, "--strict", "--out", tmp_path / "a")
    assert code == 0, said
    assert "STEP 1 supply +5V: current limit 410 mA" in said and "BRING-UP READY: node" in said
    run("bringup", folder, "--out", tmp_path / "b")
    for name in ("checklist.md", "checklist.json"):
        first = (tmp_path / "a" / "bringup" / name).read_bytes()
        assert first == (tmp_path / "b" / "bringup" / name).read_bytes()
        assert str(tmp_path).encode() not in first
    data = json.loads((tmp_path / "a" / "bringup" / "checklist.json").read_text(encoding="utf-8"))
    assert [r["rail"] for r in data["steps"][0]["rails"]] == ["+5V", "+3V3"]
    assert not (folder / "build").exists()


@needs_kicad
def test_the_load_of_a_checklist_is_the_load_ratings_judges(tmp_path):
    folder = copy(tmp_path, "pass-block-buck")
    run("bringup", folder, "--out", tmp_path / "o")
    run("ratings", folder, "--out", tmp_path / "o")
    data = json.loads((tmp_path / "o" / "bringup" / "checklist.json").read_text(encoding="utf-8"))
    said = json.loads((tmp_path / "o" / "ratings" / "report.json").read_text(encoding="utf-8"))
    judged = next(f["text"] for f in said["details"]["findings"] if "its loads take" in f["text"])
    amps = data["steps"][0]["rails"][1]["load_amps"]
    assert f"its loads take {ratings.si(amps, 'A')}" in judged


def load_cli():
    """The CLI as a module, as test_gates.py loads it."""
    loader = importlib.machinery.SourceFileLoader("workcenter_cli_bringup", str(CLI))
    cli = importlib.util.module_from_spec(importlib.util.spec_from_loader(loader.name, loader))
    sys.modules[loader.name] = cli
    loader.exec_module(cli)
    return cli


@needs_kicad
def test_a_board_with_a_rail_under_its_mask_fails_the_command(tmp_path):
    folder = copy(tmp_path, "pass-block-ldo")
    closed(folder, "+3V3")
    code, said = run("bringup", folder, "--out", tmp_path / "o")
    assert code == 1 and "FAIL   rail +3V3 (U1): no pad a probe can reach" in said, said
    assert "BRING-UP NOT READY (1 not reachable)" in said


@needs_kicad
def test_gates_adds_a_record_for_a_rail_with_no_pad_and_none_for_a_sound_board(tmp_path, monkeypatch, capsys):
    """`gates` with its 4 gates stood in for by passes: the record this module adds after them is what is
    judged, and the 4 have their own tests."""
    cli = load_cli()
    for gate in cli.GATE_ORDER:
        monkeypatch.setattr(cli, f"gate_{gate}", lambda *_, gate=gate, **__: cli.Result(gate, "pass", "stub"))
    sound, shut = copy(tmp_path, "pass-block-ldo"), tmp_path / "shut"
    shutil.copytree(sound, shut)
    closed(shut, "+3V3")
    asked = argparse.Namespace(step=False, fab=None, report=None, json=False)

    def gates(folder: Path, strict: bool) -> tuple[int, list[dict], str]:
        code = cli.cmd_gates(argparse.Namespace(**vars(asked), project=str(folder), strict=strict, out=None))
        return (
            code,
            json.loads((folder / "build" / "gates.json").read_text(encoding="utf-8")),
            capsys.readouterr().out,
        )

    code, records, _ = gates(sound, False)
    assert code == 0 and [r["gate"] for r in records] == ["erc", "drc", "sim", "export"]
    code, records, said = gates(shut, False)
    assert code == 0 and records[-1]["gate"] == "bringup" and records[-1]["status"] == "pass"
    assert "warning: rail +3V3 (U1): no pad a probe can reach" in said
    code, records, said = gates(shut, True)
    assert code == 1 and records[-1]["status"] == "fail" and "RED: node" in said
    do, read = cli.guide().hint("bringup", records[-1]["details"]["failures"][0])
    assert do.startswith("Put a test point on the net") and "bringup/SKILL.md" in read


def test_gates_does_not_ask_for_the_record_of_a_project_with_no_ratings_json(tmp_path, monkeypatch):
    """A project with no ratings.json gives the record nothing to judge: `gates` does not call it, so it
    starts no engine there and logs no stage (tests/test_timings.py holds the stages of such a run)."""
    cli = load_cli()
    for gate in cli.GATE_ORDER:
        monkeypatch.setattr(cli, f"gate_{gate}", lambda *_, gate=gate, **__: cli.Result(gate, "pass", "stub"))
    asked = []
    monkeypatch.setattr(bringup, "gate", lambda *a, **k: asked.append(a))
    folder = Path(shutil.copytree(BOARDS / "pass-rc-divider", tmp_path / "plain"))
    assert not (folder / "ratings.json").exists()
    args = argparse.Namespace(step=False, fab=None, report=None, json=False, strict=True, out=None)
    assert cli.cmd_gates(argparse.Namespace(**vars(args), project=str(folder))) == 0
    assert asked == []


@needs_kicad
def test_a_project_with_no_ratings_json_is_a_skip(tmp_path):
    code, said = run("bringup", BOARDS / "pass-rc-divider", "--out", tmp_path / "o")
    assert code == 2 and "no ratings.json beside the schematic" in said
