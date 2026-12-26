"""tools/reviewintake.py and tools/review.py with no engine: what the intake proposes from a netlist, what
`--accept` writes and refuses, and how a gate's line becomes a finding with a place."""

from __future__ import annotations

import importlib.machinery
import importlib.util
import json
import re
import shutil
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest

ROOT = Path(__file__).resolve().parents[1]
BOARDS = ROOT / "tests" / "boards"
sys.path.insert(0, str(ROOT / "tools"))
import boardrules  # noqa: E402
import ratings  # noqa: E402
import review  # noqa: E402
import reviewintake  # noqa: E402

CITES = {"ecss-q-st-70-12c-rev1": "table 13-7, page 130", "ti-slva680a": "section 2.3, page 6"}
Node, Part = ratings.Node, ratings.Part


def cli_module():
    loader = importlib.machinery.SourceFileLoader("workcenter_review", str(ROOT / "tools" / "workcenter"))
    spec = importlib.util.spec_from_loader("workcenter_review", loader)
    module = importlib.util.module_from_spec(spec)
    sys.modules["workcenter_review"] = module
    loader.exec_module(module)
    return module


def netlist(*parts: tuple) -> ratings.Netlist:
    """(ref, value, symbol, footprint, {pin: (net, name, type)}) for each part."""
    out: dict[str, Part] = {}
    nets: dict[str, list[Node]] = {}
    for ref, value, symbol, footprint, pins in parts:
        out[ref] = Part(ref, value, footprint, symbol, True, {}, {n: p[0] for n, p in pins.items()})
        for number, (net, name, kind) in pins.items():
            nets.setdefault(net, []).append(Node(ref, number, name, kind, False))
    return ratings.Netlist(out, nets)


def two(ref: str, a: str, b: str, symbol: str = "Device:C", footprint: str = "") -> tuple:
    return (ref, "", symbol, footprint, {"1": (a, "", "passive"), "2": (b, "", "passive")})


def proposed(net: ratings.Netlist, words: dict | None = None) -> dict:
    return reviewintake.propose(net, {}, words or {}, [], {})


# ---------------------------------------------------------------- the intake


def test_a_net_is_ground_or_power_by_its_name_or_by_the_pins_it_joins():
    net = netlist(
        ("U1", "MCU", "MCU:X", "", {
            "1": ("/core/RAIL", "VDD", "power_in"),
            "2": ("COMMON", "VSS", "power_in"),
            "3": ("+3V3", "GND", "power_in"),
            "4": ("DATA", "PA0", "bidirectional"),
        }),
        two("C1", "VBAT", "AGND"),
        two("R1", "VBAT", "VBAT_DIV", "Device:R"),
    )  # fmt: skip
    out = proposed(net)
    assert out["ground"]["AGND"] == {"take": True, "why": ["its name, AGND"]}
    assert out["ground"]["COMMON"] == {"take": True, "why": ["it joins ground pins: U1.2 VSS"]}
    # The name says a supply and the pin says ground: a question, and no answer.
    assert out["ground"]["+3V3"]["take"] is None and "+3V3" not in out["power"]
    assert out["power"]["/core/RAIL"]["why"] == ["it feeds supply pins: U1.1 VDD"]
    assert out["power"]["VBAT"]["why"] == ["its name, VBAT"]
    assert "VBAT_DIV" not in out["power"]
    assert "DATA" not in out["ground"] and "DATA" not in out["power"]


@pytest.mark.parametrize(
    ("name", "volts"),
    [
        ("+5V", 5),
        ("3V3", 3.3),
        ("/a/+3.3V", 3.3),
        ("-12V", -12),
        ("+1V8_IO", 1.8),
        ("VBUS", None),
        ("SIG", None),
    ],
)
def test_the_voltage_a_name_says(name, volts):
    assert reviewintake.named_volts(name) == volts


def test_a_connector_leaves_stays_or_is_asked():
    def j(ref: str, footprint: str, symbol: str = "Connector_Generic:Conn_01x02") -> tuple:
        return two(ref, "A", "B", symbol, footprint)

    out = proposed(
        netlist(
            j("J1", "Connector_USB:USB_C"),
            j("J2", "Connector_PinHeader_2.54mm:PinHeader_1x02"),
            j("J3", "Connector_JST:JST_PH"),
            j("X1", "Crystal:Crystal_SMD", "Device:Crystal"),
            j("R1", "Resistor_SMD:R_0603"),
        )
    )["connectors"]
    assert {ref: c["leaves"] for ref, c in out.items()} == {"J1": True, "J2": False, "J3": None, "X1": False}


def test_a_protector_is_a_clamp_from_a_connectors_net_to_ground():
    pins = {"1": ("USB_D", "", "passive"), "2": ("GND", "", "passive")}
    inner = {"1": ("INNER", "", "passive"), "2": ("GND", "", "passive")}
    net = netlist(
        ("J1", "", "Connector_Generic:Conn_01x01", "Connector_USB:USB_C", {"1": ("USB_D", "", "passive")}),
        ("D1", "PESD5V0", "Diode:X", "", pins),
        ("D2", "x", "Device:D_TVS", "", pins),
        ("D3", "1N4148", "Diode:1N4148", "", pins),
        ("D4", "x", "Device:D_TVS", "", inner),
        ("U5", "part", "Own:Part", "", pins),
    )
    out = proposed(net, {"U5": "MCU with ESD protection on every pin"})
    assert set(out["protectors"]) == {"D1", "D2"}


def test_a_regulator_with_no_facts_is_named_by_its_library_and_its_range_is_not_invented():
    net = netlist(
        ("U1", "XY1", "Regulator_Switching:XY1", "", {
            "1": ("/VIN", "VIN", "power_in"),
            "2": ("GND", "GND", "power_in"),
            "3": ("SW", "SW", "power_out"),
        }),
        two("L1", "SW", "OUT_A", "Device:L"),
        two("J1", "/VIN", "OUT_A", "Connector_Generic:Conn_01x02"),
    )  # fmt: skip
    out = proposed(net)
    reg = out["regulators"]["U1"]
    assert [(i["net"], "volts" in i) for i in reg["inputs"]] == [("/VIN", False)]
    assert [(o["net"], o["through"]) for o in reg["outputs"]] == [("OUT_A", "L1")]
    assert "no facts entry" in reg["source"]
    assert "SW" not in out["power"], "the switch node swings: it is no supply"
    # Its output is asked no voltage; the pin of J1 on it is asked its load.
    assert out["power"]["OUT_A"]["why"] == ["U1.3 regulates it"]
    assert set(out["nets"]) == {"GND", "/VIN"} and out["nets"]["/VIN"]["volts"] is None
    assert set(out["loads"]) == {"J1.2"} and out["loads"]["J1.2"]["amps"] is None


def test_the_schematics_own_part_numbers_make_a_parts_file():
    net = netlist(
        two("C1", "A", "B"),
        two("C2", "A", "B"),
        two("R1", "A", "B", footprint="R"),
        two("R2", "A", "B", footprint="R"),
    )
    for ref, value, field, mpn in (
        ("C1", "10u", "Mfr. Part #", "CAP-1"),
        ("C2", "100n", "MPN", " ~"),
        ("R1", "1k", "MPN", "RES-1"),
        ("R2", "1k", "MPN", "RES-2"),
    ):
        net.parts[ref].value, net.parts[ref].fields[field] = value, mpn
    mpns, split = reviewintake.part_numbers(net)
    assert mpns == {"C1": "CAP-1"} and split == ["1k R: 2 part numbers in the schematic"]
    columns = cli_module().PARTS_COLUMNS
    text = reviewintake.parts_file(net, mpns, columns)
    assert text.splitlines() == [",".join(columns), "10u,,,,CAP-1,,,,"]


# ---------------------------------------------------------------- accept


@pytest.fixture
def drawn(tmp_path):
    """A copy of pass-review, its nets as the board file alone names them, and a proposal to correct."""
    folder = tmp_path / "p"
    shutil.copytree(BOARDS / "pass-review", folder)
    project = SimpleNamespace(
        dir=folder, name="sensor", sch=folder / "sensor.kicad_sch", pcb=folder / "sensor.kicad_pcb", pro=None
    )
    board = boardrules.read_board(project.pcb.read_text(encoding="utf-8"))
    net = boardrules.netlist(board)
    work = tmp_path / "work"
    work.mkdir()
    body = reviewintake.propose(
        net, {p.ref: p.footprint for p in board.pads}, {}, [], {"D1": "TPD2E2U06DCKR"}
    )
    page = work / "proposal.json"

    def accept(change) -> tuple[dict, list[str]]:
        data = json.loads(reviewintake.proposal_text(project, body))
        change(data)
        page.write_text(json.dumps(data), encoding="utf-8")
        files, lines = reviewintake.accept(
            project, reviewintake.read_proposal(page), net, board, "2026-12-24", work
        )
        return {k: json.loads(v) for k, v in files.items()}, lines

    return project, accept


def test_accept_writes_what_was_confirmed_and_names_what_was_left_out(drawn):
    project, accept = drawn

    def change(data):
        data["nets"]["+5V"] |= {"volts": [4.75, 5.25], "source": "requirement R1"}

    files, lines = accept(change)
    by = "confirmed with `workcenter review --accept` on 2026-12-24: "
    assert files["ratings.json"]["pack"] == "nasa-eee-inst-002"
    assert files["ratings.json"]["nets"]["+5V"] == {"volts": [4.75, 5.25], "source": by + "requirement R1"}
    assert "/SIG" not in files["ratings.json"]["nets"] and "/SIG: no volts written: left out" in lines
    rules = files["board-rules.json"]
    assert (rules["ground"], rules["inside"]) == (["GND"], ["J2"])
    assert list(rules["connectors"]) == ["J1"] and list(rules["protectors"]) == ["D1"]
    # the folder's own power.json, what it states of its supply, is the only JSON file there: accept wrote none
    assert sorted(f.name for f in project.dir.iterdir() if f.suffix == ".json") == ["power.json"]


def test_a_false_is_left_out_and_an_entry_of_the_project_is_kept(drawn):
    project, accept = drawn
    kept = {"pack": "ecss-q-st-30-11c-rev2", "nets": {"GND": {"volts": [0, 0], "source": "mine"}}}
    (project.dir / "ratings.json").write_text(json.dumps(kept), encoding="utf-8")
    (project.dir / "board-rules.json").write_text('{"pack": "ecss-q-st-70-12c-rev1"}', encoding="utf-8")

    def change(data):
        data["protectors"]["D1"]["take"] = False
        data["power"]["+3V3"]["take"] = False

    files, lines = accept(change)
    assert files["ratings.json"] == kept
    assert "GND: ratings.json states it already: kept as it is" in lines
    assert files["board-rules.json"]["pack"] == "ecss-q-st-70-12c-rev1"
    assert files["board-rules.json"]["protectors"] == {} and files["board-rules.json"]["power"] == ["+5V"]


def test_no_connector_that_leaves_writes_no_board_rules(drawn):
    _, accept = drawn
    files, lines = accept(lambda data: data["connectors"]["J1"].update(leaves=False))
    assert set(files) == {"ratings.json"}
    assert "no connector leaves the device: board-rules.json is not written" in lines


@pytest.mark.parametrize(
    ("change", "said"),
    [
        (lambda d: d["nets"]["+5V"].update(volts=[4.75, 5.25]), "`source` is blank"),
        (lambda d: d["nets"]["+5V"].update(volts="5", source="x"), "nets: +5V: volts"),
        (lambda d: d["loads"].update({"J9.1": {"amps": 1, "source": "x"}}), "no such part"),
        (lambda d: d["ground"]["GND"].update(take="yes"), "is not true, false or null"),
        (lambda d: d["ground"].update({"EARTH": {"take": True}}), "is no net of the board"),
        (lambda d: d["made_from"].update({"sensor.kicad_pcb": "0"}), "sensor.kicad_pcb changed"),
        (lambda d: d.pop("nets"), "nets"),
    ],
)
def test_accept_refuses_and_names_the_place(drawn, change, said):
    _, accept = drawn
    with pytest.raises(ratings.Refusal, match=re.escape(said)):
        accept(change)


def test_a_fact_is_open_until_the_project_states_it_or_the_engineer_says_no(drawn):
    project, accept = drawn
    page = project.dir.parent / "work" / "proposal.json"
    files, _ = accept(lambda data: data["power"]["+3V3"].update(take=False))
    data = reviewintake.read_proposal(page)
    before = reviewintake.open_items(project, data)
    assert any(x.startswith("connector J1 leaves the device") for x in before)
    assert any(x.startswith("power net +5V") for x in before) and not any("net +3V3" in x for x in before)
    for name, value in files.items():
        (project.dir / name).write_text(json.dumps(value), encoding="utf-8")
    left = [x.split(":")[0] for x in reviewintake.open_items(project, data)]
    # What has no value yet is still open: the 3 nets the board alone cannot say are driven.
    assert left and all(x.startswith(("voltage of", "load on")) for x in left)


# ---------------------------------------------------------------- findings


@pytest.fixture
def atlas():
    text = (BOARDS / "pass-review" / "sensor.kicad_pcb").read_text(encoding="utf-8")
    return review.Atlas(boardrules.read_board(text), None)


@pytest.mark.parametrize(
    ("line", "rule", "measured", "limit", "nets", "at", "page"),
    [
        (
            "fail clearance +5V to GND on B.Cu at (103.5, 104.2): 0.22 mm, limit 0.25 mm at 5.25 V "
            "[ECSS-Q-ST-70-12C: table 13-7, page 130]",
            *("clearance", "0.22 mm", "0.25 mm at 5.25 V", ["+5V", "GND"], [103.5, 104.2], "130"),
        ),
        (
            "fail esd J1.2 /SIG: joined to D1.2 through a via [SLVA680A: section 2.3, page 6]",
            *("esd", "joined to D1.2 through a via", "", ["/SIG"], [103.0, 108.54], "6"),
        ),
        (
            "legend size: text 'REV A' at (110, 118) mm on F.SilkS: height 0.5 mm, under the least 0.8 mm of "
            "a fab (rules/x.kicad_dru)",
            *("legend size", "height 0.5 mm, under the least 0.8 mm of a fab", "", [], [110.0, 118.0], ""),
        ),
    ],
)
def test_a_line_of_a_gate_becomes_a_finding_with_its_place(
    atlas, line, rule, measured, limit, nets, at, page
):
    f = review.of_line("drc", line, "error", atlas)
    assert (f.rule, f.measured, f.limit, f.nets, f.at, f.page) == (rule, measured, limit, nets, at, page)
    assert f.source in line and f.source != ""


def test_a_part_alone_stands_at_the_middle_of_its_pads(atlas):
    f = review.of_line("ratings", "C1 between +5V and GND: too much [a sheet, page 4]", "error", atlas, "x")
    assert (f.refs, f.at, f.layer, f.page) == (["C1"], [115.5, 105.0], "F.Cu", "4")


def result(gate: str, status: str, **details):
    return SimpleNamespace(gate=gate, status=status, summary="said", details=details)


def test_a_gate_that_fails_with_nothing_named_is_a_finding(atlas, tmp_path):
    project = SimpleNamespace(pro=None)
    found, _, _ = review.read_gate(result("sim", "error"), tmp_path, project, "", atlas)
    assert [(f.severity, f.rule) for f in found] == [("error", "sim did not pass")]


def test_what_was_not_judged_and_what_the_project_excludes_are_no_findings(atlas, tmp_path):
    held = {"type": "clearance", "severity": "exclusion", "description": "Clearance", "items": []}
    (tmp_path / "drc.json").write_text(json.dumps({"violations": [held]}), encoding="utf-8")
    lines = ["not judged esd J2: nothing says", "legend not judged: a text: its font"]
    found, unjudged, notes = review.read_gate(
        result("drc", "pass", warnings=lines), tmp_path, SimpleNamespace(pro=None), "", atlas
    )
    assert found == []
    assert unjudged == ["drc: esd J2: nothing says", "drc: a text: its font"]
    assert notes == ["drc: clearance is excluded in the project: Clearance"]


def test_a_check_of_kicads_that_the_legend_judges_again_is_1_finding(atlas, tmp_path):
    item = {"description": "Reference field of C3", "pos": {"x": 1, "y": 2}}
    v = {"type": "silk_overlap", "severity": "warning", "description": "Silkscreen overlap", "items": [item]}
    (tmp_path / "drc.json").write_text(json.dumps({"violations": [v]}), encoding="utf-8")
    line = (
        "legend overlap: KiCad silk_overlap at (1, 2) mm: Silkscreen overlap: Reference field of C3 (KiCad)"
    )
    found, _, _ = review.read_gate(
        result("drc", "fail", failures=[line]), tmp_path, SimpleNamespace(pro=None), "", atlas
    )
    assert [(f.severity, f.rule) for f in found] == [("error", "legend overlap")]


def test_the_verdict_is_never_stronger_than_the_run():
    held, idle = result("erc", "pass"), result("sim", "skip")
    absent = result("drc", "skip", engine_missing="kicad-cli")
    error, warning = (review.Finding("drc", s, "r", "t", "s") for s in ("error", "warning"))

    def say(found, results, unjudged=(), open_=(), strict=False):
        return review.verdict(found, results, list(unjudged), list(open_), strict)

    assert say([], [held, idle]) == ("REVIEW CLEAN", 0)
    assert say([], [held], ["x"], ["y"]) == ("REVIEW FOUND NO FAULT (1 not confirmed, 1 not judged)", 0)
    assert say([], [held], ["x"], strict=True)[1] == 1
    assert say([warning], [held]) == ("REVIEW FOUND NO ERROR (1 warning)", 0)
    assert say([warning], [held], strict=True)[1] == 1
    assert say([error], [absent]) == ("REVIEW FOUND FAULTS (1 error, 0 warnings)", 1)
    assert say([], [held, absent]) == ("REVIEW SKIPPED (DRC: engine missing)", 2)
    assert say([], [idle]) == ("REVIEW SKIPPED (no gate had anything to run)", 2)
