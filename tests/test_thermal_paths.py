"""The honest ways through the SIM gate's thermal rule for parts it gave none (the owner's brief of
2026-12-18): (c) a part held by its maker's operating ambient where its own rated operation sets its
heat; a connector on any footprint held by its contacts' rated current; copper that is no fitted part;
the ratings lines of a 4-pad shunt, a relay and a 3-pin trimmer. Each dodge the brief names fails here:
a linear regulator with an ambient figure alone, a module whose output is over its rated current, a
storage temperature given as the ambient, a part with junction facts, a footprint out of the bill of
materials and in the placement file, a connector over its contact rating.

Every figure here is made up for the tests and says so where it stands (MADE_UP), but for the block's
test, which reads:
- TLV755P datasheet SBVS320D, section 5.1, page 4: junction 150 C at the most; section 5.4, page 5:
  RthetaJA 231.1 C/W on the 2s2p board (tests/boards/library/facts/ti-tlv755p.json).
- ECSS-Q-ST-30-11C Rev.2, clause 6.21.2, table 6-21, page 57: 110 C or Tjmax - 40 C, the lower.
"""

from __future__ import annotations

import json
import shutil
import sys
from pathlib import Path

import pytest
from conftest import engine, engine_absent
from test_ratings import GND, NASA, READ, circuit, found, library, project
from test_thermal_power import FOOTPRINTS, MADE_UP, SYMBOLS, Board, held, load_cli, pin

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools"))
import ratings  # noqa: E402
import thermal  # noqa: E402

# The documents this file cites, by their ids in rules/references/index.json (`workcenter references rules`).
CITES = {
    "ti-sbvs320": "sections 5.1 and 5.4, pages 4 and 5",
    "ecss-q-st-30-11c-rev2": "clause 6.21.2, table 6-21, page 57",
}

needs_kicad_cli = engine(pytest.mark.skipif(engine_absent("kicad-cli"), reason="kicad-cli is not installed"))

AMBIENT = {"max": 85, "row": "Operating ambient temperature", "page": 3}  # made up for the tests


def fact(where: str, kind: str, **data) -> ratings.Facts:
    return ratings.Facts(where, kind, {"mpn": where, "source": READ, **data, "kind": kind})


def with_(entry: ratings.Facts, **more) -> ratings.Facts:
    return ratings.Facts(entry.where, entry.kind, {**entry.data, **more})


def finding(status: str, part: str, rule: str, text: str = MADE_UP) -> ratings.Finding:
    return ratings.Finding(status, part, rule, text)


def tie(b: Board, *nets: str) -> Board:
    """A header of KiCad's own libraries on these nets, so each reaches another part (exempt itself)."""
    pins = {str(i): (n, "", "passive") for i, n in enumerate(nets, start=1)}
    return b.add("J9", "Connector_Generic:Conn_01x04", pins, footprint="Connector_PinHeader_2.54mm:X")


def rule(b: Board, facts: dict, given: thermal.Held, unfitted=None) -> dict:
    entries = {ref: (ref, facts.get(ref)) for ref in b.net.parts}
    return thermal.asked_parts(b.net, entries, given, FOOTPRINTS, SYMBOLS, unfitted)


# ---------------------------------------------------------------- the facts the paths read


def read_one(tmp_path: Path, raw: dict) -> ratings.Facts:
    return library(tmp_path, raw)[0]


def module_raw(**more) -> dict:
    return {
        "kind": "ic",
        "mpn": "MOD-1",
        "source": READ,
        "family": "digital",
        "pins": [
            {
                "numbers": ["1"],
                "name": "VDD",
                "role": "supply",
                "abs": [-0.3, 3.6],
                "operating": [3.0, 3.6],
                "page": 2,
            },
            {"numbers": ["2"], "name": "GND", "role": "ground"},
            {
                "numbers": ["3"],
                "name": "IO",
                "role": "io",
                "abs": [-0.3, 3.6],
                "swing": ["GND", "VDD"],
                "amps": 0.02,
                "page": 2,
            },
        ],
        **more,
    }


def test_an_operating_ambient_is_read_with_its_row_and_its_page(tmp_path):
    entry = read_one(tmp_path, module_raw(ambient=AMBIENT))
    assert entry.data["ambient"] == AMBIENT


@pytest.mark.parametrize("row", ["Storage temperature", "Junction temperature", "T_stg", "TJ"])
def test_a_storage_or_junction_temperature_given_as_the_ambient_is_refused(tmp_path, row):
    with pytest.raises(ratings.Refusal, match="storage or a junction temperature, not the operating ambient"):
        read_one(tmp_path, module_raw(ambient={**AMBIENT, "row": row}))


@pytest.mark.parametrize("family", ["regulator.linear", "regulator.switching"])
def test_a_regulator_s_facts_take_no_ambient(tmp_path, family):
    with pytest.raises(ratings.Refusal, match="heat is set by the drop the circuit chooses"):
        read_one(tmp_path, module_raw(family=family, ambient=AMBIENT))


def test_a_derating_curve_with_no_ambient_or_of_no_rated_load_is_refused(tmp_path):
    curve = {"of": "IO", "points": [[25, 1], [85, 0.5]], "figure": "Figure 9", "page": 4}
    with pytest.raises(ratings.Refusal, match="the facts give no `ambient`"):
        read_one(tmp_path, module_raw(derating=curve))
    with pytest.raises(ratings.Refusal, match="of: one of IO is asked"):
        read_one(tmp_path, module_raw(ambient=AMBIENT, derating={**curve, "of": "VDD"}))


# ---------------------------------------------------------------- (c): a part held by its ambient

MODULE = fact(
    "MOD-1",
    "ic",
    family="digital",
    ambient=AMBIENT,
    pins=[
        pin("1", "VDD", "supply", operating=[3.0, 3.6]),
        pin("2", "GND", "ground"),
        pin("3", "IO", "io", amps=0.02),
    ],
)
MCU_IN = fact("MCU-1", "ic", family="digital", pins=[pin("1", "VDD", "supply"), pin("2", "IN", "input")])


def module_board(io_load: bool = False) -> tuple[Board, dict]:
    """A module U1 on +3V3 whose IO drives an MCU's input, or a 1k resistor to ground."""
    b = Board()
    b.add(
        "U1",
        "RF_Module:MOD",
        {
            "1": ("+3V3", "VDD", "power_in"),
            "2": ("GND", "GND", "power_in"),
            "3": ("SIG", "IO", "bidirectional"),
        },
    )
    b.add("U2", "MCU:X", {"1": ("+3V3", "VDD", "power_in"), "2": ("SIG", "IN", "input")})
    facts = {"U1": MODULE, "U2": MCU_IN}
    if io_load:
        b.add("R1", "Device:R", {"1": ("SIG", "", "passive"), "2": ("GND", "", "passive")}, "1k")
        facts["R1"] = fact("R-1", "resistor", tolerance=0.01, watts=0.1, volts=50)
    return b, facts


def module_findings(*more) -> list:
    return [
        finding("hold", "U1.1", "supply.range"),
        finding("hold", "U1.1", "pin.voltage"),
        finding("hold", "U1.3", "pin.voltage"),
        *more,
    ]


def test_a_module_whose_ambient_and_ratings_hold_is_held_by_c():
    b, facts = module_board()
    out = rule(b, facts, held(ambient=85.0, findings=module_findings()))
    assert "U1" in out["ambient"] and "U1" not in out["asked"]
    assert out["ambient"]["U1"]["line"].startswith(
        "thermal U1: held by its operating ambient: the board's greatest ambient 85 C (made up for the "
        "tests) is at or under 85 C (Operating ambient temperature"
    )


def test_a_module_whose_output_is_over_its_rated_current_fails():
    """The IO drives a 1k resistor; ratings.json states 30 mA at its pin, over its 20 mA (made up)."""
    b, facts = module_board(io_load=True)
    out = rule(b, facts, held(amps={"U1.3": 0.03}, findings=module_findings()))
    assert "U1" not in out["ambient"]
    assert "carries 30 mA (ratings.json), over its rated 20 mA" in out["asked"]["U1"]


def test_a_module_output_whose_current_nothing_states_fails():
    b, facts = module_board(io_load=True)
    out = rule(b, facts, held(findings=module_findings()))
    assert "drives R1 pin 1, and ratings.json states no current for it" in out["asked"]["U1"]


def test_a_module_under_its_derating_curve_at_the_ambient_fails_when_over_it():
    """The curve keeps 0.5 of the IO's 20 mA at 85 C (made up): 15 mA is over the 10 mA left."""
    b, facts = module_board(io_load=True)
    curve = {"of": "IO", "points": [[25, 1.0], [85, 0.5]], "figure": "Figure 9", "page": 4}
    facts["U1"] = with_(MODULE, derating=curve)
    out = rule(b, facts, held(amps={"U1.3": 0.015}, findings=module_findings()))
    assert "over its rated 10 mA" in out["asked"]["U1"]
    out = rule(b, facts, held(amps={"U1.3": 0.015}, ambient=25.0, findings=module_findings()))
    assert "U1" in out["ambient"]


def test_a_board_with_no_ambient_or_a_hotter_one_fails():
    b, facts = module_board()
    out = rule(b, facts, held(ambient=None, findings=module_findings()))
    assert "ratings.json states no ambient" in out["asked"]["U1"]
    out = rule(b, facts, held(ambient=105.0, findings=module_findings()))
    assert "is over its operating ambient 85 C" in out["asked"]["U1"]


def test_a_line_ratings_fails_or_does_not_judge_fails_c():
    b, facts = module_board()
    out = rule(
        b, facts, held(findings=module_findings(finding("not judged", "U1.3", "pin.voltage", "no span")))
    )
    assert "ratings does not judge its line: no span" in out["asked"]["U1"]
    out = rule(b, facts, held(findings=[finding("fail", "U1.1", "supply.range", "4 V")]))
    assert "ratings fails its line: 4 V" in out["asked"]["U1"]


def test_a_supply_pin_ratings_holds_no_range_of_fails_c():
    b, facts = module_board()
    out = rule(b, facts, held(findings=[finding("hold", "U1.3", "pin.voltage")]))
    assert "ratings holds no supply range of its pin 1 (VDD)" in out["asked"]["U1"]


def test_a_linear_regulator_with_an_ambient_figure_alone_fails():
    """Facts written past the reader (a regulator's facts that take an ambient are refused when read):
    the rule refuses (c) for the family whatever the facts say."""
    b = Board()
    b.add(
        "U1",
        "Regulator_Linear:X",
        {
            "1": ("+5V", "VIN", "power_in"),
            "2": ("GND", "GND", "power_in"),
            "3": ("+3V3", "VOUT", "power_out"),
        },
    )
    tie(b, "+5V", "GND", "+3V3")
    ldo = fact(
        "LDO-1",
        "ic",
        family="regulator.linear",
        ambient=AMBIENT,
        pins=[
            pin("1", "VIN", "supply", operating=[4, 6]),
            pin("2", "GND", "ground"),
            pin("3", "VOUT", "regulated"),
        ],
    )
    out = rule(b, {"U1": ldo}, held(findings=[finding("hold", "U1.1", "supply.range")]))
    assert "U1" not in out["ambient"]
    assert out["asked"]["U1"].startswith("(c) its facts (LDO-1) make it a regulator.linear: the circuit sets")
    assert "choose a part whose maker prints a thermal figure" in out["asked"]["U1"]


def test_a_linear_ic_whose_output_feeds_another_part_s_supply_is_refused_whatever_its_family():
    """A `linear` IC whose output is +3V3, another IC's supply: the netlist makes it a power output."""
    b = Board()
    b.add(
        "U1",
        "X:Y",
        {
            "1": ("+5V", "VIN", "power_in"),
            "2": ("GND", "GND", "power_in"),
            "3": ("+3V3", "OUT", "output"),
        },
    )
    b.add("U2", "MCU:X", {"1": ("+3V3", "VDD", "power_in"), "2": ("GND", "IN", "input")})
    amp = fact(
        "AMP-1",
        "ic",
        family="linear",
        ambient=AMBIENT,
        pins=[
            pin("1", "VIN", "supply", operating=[4, 6]),
            pin("2", "GND", "ground"),
            pin("3", "OUT", "output", amps=1),
        ],
    )
    out = rule(b, {"U1": amp, "U2": MCU_IN}, held(findings=[]))
    assert "its pin OUT on +3V3 feeds the supply pin of U2 pin 1" in out["asked"]["U1"]


def test_a_part_with_junction_facts_is_judged_by_junction_never_by_c():
    """The module's facts carry `thermal` as well: (b) bounds it, and with no amps of its supply it has
    no bound; its ambient rating is never taken in its place."""
    b, facts = module_board()
    term = {"junction_max": 125, "theta_ja": 50, "page": 5}  # made up for the tests
    facts["U1"] = with_(MODULE, thermal=term)
    out = rule(b, facts, held(findings=module_findings()))
    assert "U1" not in out["ambient"] and "U1" in out["asked"]
    assert not out["asked"]["U1"].startswith("(c)")


def test_a_transistor_takes_no_ambient_path():
    out = thermal.ambient_held(
        "Q1",
        ratings.Part("Q1", "", "", "", True),
        fact("Q-1", "transistor.bjt"),
        held(),
        ratings.Netlist({}, {}),
        {},
    )
    assert out[0] is None and out[1].startswith("(c) its facts (Q-1) are of kind transistor.bjt")


def test_an_led_is_held_by_its_ambient_only_at_a_current_its_curve_allows():
    """A 20 mA LED (made up) its curve keeps at 0.5 at 85 C: 5 mA holds, 15 mA fails, no curve fails."""
    b = Board()
    b.add("D1", "Device:LED", {"1": ("A", "K", "passive"), "2": ("+3V3", "A", "passive")})
    tie(b, "A", "+3V3")
    curve = {"of": "amps_forward", "points": [[25, 1.0], [85, 0.5]], "figure": "Figure 3", "page": 2}
    led = fact(
        "LED-1",
        "diode.led",
        diodes=[{"anode": "2", "cathode": "1"}],
        amps_forward=0.02,
        ambient=AMBIENT,
        derating=curve,
    )
    hold = [finding("hold", "D1", "diode.forward_current")]
    out = rule(b, {"D1": led}, held(amps={"D1": 0.005}, findings=hold))
    assert "D1" in out["ambient"]
    out = rule(b, {"D1": led}, held(amps={"D1": 0.015}, findings=hold))
    assert "over the 10 mA its curve rates at the ambient" in out["asked"]["D1"]
    bare = fact(
        "LED-1", "diode.led", diodes=[{"anode": "2", "cathode": "1"}], amps_forward=0.02, ambient=AMBIENT
    )
    out = rule(b, {"D1": bare}, held(amps={"D1": 0.005}, findings=hold))
    assert "its facts give no `derating` of amps_forward" in out["asked"]["D1"]


def test_the_failure_line_of_c_says_what_is_not_held_and_the_step():
    line = thermal.power_line("U1", "MOD-1", thermal.UNHELD_C.format(why="x"), MODULE, False)
    assert line == (
        "thermal: U1 (MOD-1) is asked (every fitted part but one the tool shows small) and is not held: "
        "(c) its operating ambient does not hold it: x"
    )


# ---------------------------------------------------------------- a relay


RELAY = {
    "kind": "relay",
    "mpn": "RLY-1",
    "source": READ,
    "coil": {"pins": ["1", "2"], "volts_max": 6.0, "page": 2},
    "contacts": {"pairs": [["3", "4"]], "amps": 2.0, "volts": 30.0, "page": 2},
    "ambient": AMBIENT,
}  # every figure made up for the tests


def relay_circuit(coil: str = "+5V"):
    return circuit(
        K1=("RLY", "RLY-1", {"1": coil, "2": "GND", "3": "+12V", "4": "LOAD"}),
    )


def test_a_relay_s_coil_and_contact_are_held_to_its_ratings(tmp_path):
    net, mpns = relay_circuit()
    nets = {**GND, "+5V": (5.0, 5.0), "+12V": (12.0, 12.0), "LOAD": (0.0, 12.0)}
    report = ratings.judge(net, mpns, library(tmp_path, RELAY), project(nets, amps={"K1.3": 1.5}), NASA)
    assert [f.rule for f in report.findings if f.status == "hold"] == [
        "relay.coil",
        "relay.contact",
        "relay.contact",
    ]
    report = ratings.judge(net, mpns, library(tmp_path, RELAY), project(nets, amps={"K1.3": 2.5}), NASA)
    assert any(
        "the project states 2.5 A through it, it is rated 2 A" in line for line in found(report, "fail")
    )


def test_a_relay_coil_over_its_greatest_voltage_fails(tmp_path):
    net, mpns = relay_circuit("+12V")
    nets = {**GND, "+12V": (12.0, 12.0), "LOAD": (0.0, 12.0)}
    report = ratings.judge(net, mpns, library(tmp_path, RELAY), project(nets, amps={"K1.3": 1.0}), NASA)
    assert any(
        "coil between +12V and GND: 12 V can stand across it, its greatest is 6 V" in line
        for line in found(report, "fail")
    )


def test_a_relay_contact_whose_current_nothing_states_is_not_judged(tmp_path):
    net, mpns = relay_circuit()
    nets = {**GND, "+5V": (5.0, 5.0), "+12V": (12.0, 12.0), "LOAD": (0.0, 12.0)}
    report = ratings.judge(net, mpns, library(tmp_path, RELAY), project(nets), NASA)
    assert any("state it as ratings.json parts.K1.3.amps" in line for line in found(report, "not judged"))


def test_a_relay_is_held_by_c_once_ratings_holds_its_coil_and_contacts():
    b = Board()
    b.add(
        "K1",
        "Relay:X",
        {
            "1": ("+5V", "", "passive"),
            "2": ("GND", "", "passive"),
            "3": ("+12V", "", "passive"),
            "4": ("LOAD", "", "passive"),
        },
    )
    tie(b, "+5V", "GND", "+12V", "LOAD")
    relay = ratings.Facts("RLY-1", "relay", RELAY)
    hold = [finding("hold", "K1", "relay.coil"), finding("hold", "K1.3", "relay.contact")]
    assert "K1" in rule(b, {"K1": relay}, held(findings=hold))["ambient"]
    out = rule(b, {"K1": relay}, held(findings=hold[:1]))
    assert "ratings holds no relay.coil and relay.contact lines of it" in out["asked"]["K1"]


# ---------------------------------------------------------------- a 4-pad shunt and a trimmer


SHUNT = {
    "kind": "resistor",
    "mpn": "SHUNT-1",
    "source": READ,
    "tolerance": 0.01,
    "watts": 1.0,
    "volts": 10.0,
    "ohms": 0.01,
    "terminals": {"force": ["1", "2"], "sense": ["3", "4"], "page": 1},
}  # every figure made up for the tests


def test_a_4_pad_shunt_s_power_is_taken_between_its_force_pads(tmp_path):
    """5 A through 10 mohm is 0.25 W of its 1 W; 12 A is 1.44 W, over it (made up)."""
    net, mpns = circuit(R1=("10m", "SHUNT-1", {"1": "+5V", "2": "LOAD", "3": "SP", "4": "SN"}))
    nets = {"+5V": (5.0, 5.0)}
    report = ratings.judge(net, mpns, library(tmp_path, SHUNT), project(nets, amps={"R1": 5.0}), NASA)
    power = next(f for f in report.findings if f.rule == "resistor.power")
    assert "between +5V and LOAD, with the 5 A the project states: 253 mW on 1 W" in power.text
    assert power.status == "hold"
    report = ratings.judge(net, mpns, library(tmp_path, SHUNT), project(nets, amps={"R1": 12.0}), NASA)
    assert next(f for f in report.findings if f.rule == "resistor.power").status == "fail"


def test_a_shunt_s_facts_that_leave_a_pad_unnamed_are_refused(tmp_path):
    net, mpns = circuit(R1=("10m", "SHUNT-1", {"1": "+5V", "2": "LOAD", "3": "SP", "4": "SN", "5": "X"}))
    with pytest.raises(ratings.Refusal, match="has pins 1, 2, 3, 4, 5, and the facts name 1, 2, 3, 4"):
        ratings.judge(net, mpns, library(tmp_path, SHUNT), project(GND), NASA)


TRIMMER = {
    "kind": "resistor",
    "mpn": "TRIM-1",
    "source": READ,
    "tolerance": 0.2,
    "watts": 0.1,
    "volts": 50.0,
    "ohms": 10000,
    "wiper": {"pin": "2", "ends": ["1", "3"], "amps": 0.001, "page": 1},
}  # every figure made up for the tests


def test_a_trimmer_is_held_across_its_ends_and_its_wiper_to_its_rating(tmp_path):
    net, mpns = circuit(RV1=("10k", "TRIM-1", {"1": "+5V", "2": "W", "3": "GND"}))
    nets = {**GND, "+5V": (5.0, 5.0)}
    report = ratings.judge(net, mpns, library(tmp_path, TRIMMER), project(nets), NASA)
    assert any(f.rule == "resistor.wiper" and f.status == "hold" for f in report.findings)
    report = ratings.judge(net, mpns, library(tmp_path, TRIMMER), project(nets, amps={"RV1.2": 0.002}), NASA)
    assert any("its wiper is rated 1 mA" in line for line in found(report, "fail"))


def test_a_shunt_and_a_trimmer_are_passives_ratings_covers():
    b = Board()
    b.add(
        "R1",
        "Device:R_Shunt",
        {
            "1": ("+5V", "", "passive"),
            "2": ("LOAD", "", "passive"),
            "3": ("SP", "", "passive"),
            "4": ("SN", "", "passive"),
        },
    )
    b.add(
        "RV1",
        "Device:R_Pot",
        {"1": ("+5V", "", "passive"), "2": ("W", "", "passive"), "3": ("GND", "", "passive")},
    )
    tie(b, "+5V", "LOAD", "W", "GND")
    shunt, trim = ratings.Facts("s", "resistor", SHUNT), ratings.Facts("t", "resistor", TRIMMER)
    hold = [
        finding("hold", "R1", "resistor.power"),
        finding("hold", "RV1", "resistor.power"),
        finding("hold", "RV1.2", "resistor.wiper"),
    ]
    out = rule(b, {"R1": shunt, "RV1": trim}, held(findings=hold))
    assert set(out["covered"]) == {"R1", "RV1"}
    out = rule(
        b, {"R1": shunt, "RV1": trim}, held(findings=[*hold[:2], finding("fail", "RV1.2", "resistor.wiper")])
    )
    assert "RV1" in out["asked"]


# ---------------------------------------------------------------- a connector held by its contacts


SLOT = fact("SLOT-1", "connector", contact={"amps": 0.5, "page": 7})  # made up for the tests


def slot_board() -> Board:
    """A slot J1 on a project's own footprint, feeding +3V3 to a module and a signal to an input."""
    b = Board()
    b.add(
        "J1",
        "Project:Slot",
        {"1": ("+3V3", "", "passive"), "2": ("GND", "", "passive"), "3": ("SIG", "", "passive")},
        footprint="Project:DDR5_SLOT",
    )
    b.add(
        "U2",
        "MCU:X",
        {"1": ("+3V3", "VDD", "power_in"), "2": ("SIG", "IN", "input"), "3": ("GND", "GND", "power_in")},
    )
    return b


MCU_G = fact(
    "MCU-2",
    "ic",
    family="digital",
    pins=[pin("1", "VDD", "supply"), pin("2", "IN", "input"), pin("3", "GND", "ground")],
)


def test_a_connector_on_its_own_footprint_is_held_by_its_stated_contact_currents():
    hold = [finding("hold", "J1.1", "connector.current"), finding("hold", "J1.2", "connector.current")]
    out = rule(slot_board(), {"J1": SLOT, "U2": MCU_G}, held(findings=hold))
    assert out["covered"]["J1"].startswith("a connector held by its contacts")


def test_a_connector_over_its_contact_rating_fails():
    bad = [
        finding("fail", "J1.1", "connector.current", "0.8 A"),
        finding("hold", "J1.2", "connector.current"),
    ]
    out = rule(slot_board(), {"J1": SLOT, "U2": MCU_G}, held(findings=bad))
    assert out["asked"]["J1"] == "a connector: ratings fails its connector.current line: 0.8 A"


def test_a_connector_with_no_stated_pin_currents_is_not_held():
    out = rule(slot_board(), {"J1": SLOT, "U2": MCU_G}, held(findings=[]))
    assert "its pin 1 on +3V3 carries a current (through U2 pin 1)" in out["asked"]["J1"]


def test_a_connector_on_its_own_footprint_with_no_contact_rating_is_asked():
    out = rule(slot_board(), {"J1": fact("SLOT-1", "connector"), "U2": MCU_G}, held(findings=[]))
    assert out["asked"]["J1"].startswith("a connector on its own footprint")


def test_a_connector_s_contact_current_is_judged_with_its_derating(tmp_path):
    raw = {
        "kind": "connector",
        "mpn": "C-1",
        "source": READ,
        "contact": {"amps": 1.0, "page": 3},
        "derating": {"of": "contact", "points": [[25, 1.0], [85, 0.6]], "figure": "Figure 2", "page": 3},
        "pins": [{"numbers": ["1"], "outside": "source"}],
    }
    net, mpns = circuit(J1=("C", "C-1", {"1": "+5V", "2": "GND"}))
    nets = {**GND, "+5V": (5.0, 5.0)}
    at = project(nets, amps={"J1.1": 0.8}, ambient=85.0)
    report = ratings.judge(net, mpns, library(tmp_path, raw), at, NASA)
    assert any("rated 600 mA (0.6 of it at 85 C" in line for line in found(report, "fail"))
    report = ratings.judge(
        net, mpns, library(tmp_path, raw), project(nets, amps={"J1.1": 0.8}, ambient=25.0), NASA
    )
    assert any(f.rule == "connector.current" and f.status == "hold" for f in report.findings)


# ---------------------------------------------------------------- copper that is no fitted part


def test_copper_out_of_both_lists_with_no_body_is_no_part_and_any_other_is():
    cli = load_cli()
    pads = '(pad "1" smd rect (at 0 0) (layers "F.Cu" "F.Mask"))'
    both = f'(footprint "X" (attr smd exclude_from_pos_files exclude_from_bom) {pads})'
    assert cli.copper_only(both)
    assert not cli.copper_only(f'(footprint "X" (attr smd exclude_from_bom) {pads})')
    assert not cli.copper_only(both.replace(pads, pads + ' (model "x.wrl")'))
    assert not cli.copper_only(
        both.replace("smd rect", "np_thru_hole circle").replace('"F.Cu" ', '"*.Mask" ')
    )


def rc_copy(tmp_path: Path, board_attr: str, in_bom: str) -> Path:
    """pass-rc-divider with C1 marked on the board and the schematic as the test says."""
    folder = tmp_path / "rc"
    shutil.copytree(ROOT / "tests" / "boards" / "pass-rc-divider", folder)
    pcb = folder / "rc_divider.kicad_pcb"
    text = pcb.read_text(encoding="utf-8")
    start = text.index('(property "Reference" "C1"')
    end = text.index("(attr smd)", start)
    pcb.write_text(text[:end] + f"(attr {board_attr})" + text[end + len("(attr smd)") :], encoding="utf-8")
    sch = folder / "rc_divider.kicad_sch"
    text = sch.read_text(encoding="utf-8")
    start = text.index('(lib_id "Device:C")')
    end = text.index("(in_bom yes)", start)
    sch.write_text(text[:end] + f"(in_bom {in_bom})" + text[end + len("(in_bom yes)") :], encoding="utf-8")
    return folder


@needs_kicad_cli
def test_copper_both_outputs_leave_out_is_not_asked_and_a_part_either_lists_is(tmp_path):
    cli = load_cli()
    net = ratings.Netlist({"C1": ratings.Part("C1", "", "", "", True)}, {})
    folder = rc_copy(tmp_path / "a", "smd exclude_from_pos_files exclude_from_bom", "no")
    found_, problems = cli.unfitted_copper(cli.find_project(str(folder)), tmp_path / "out-a", net)
    assert list(found_) == ["C1"] and problems == []
    assert "placement (placement.csv) and bom (bom.csv) leave it out" in found_["C1"]
    # out of the BOM on the board alone: the schematic's BOM still lists it, so it is asked
    folder = rc_copy(tmp_path / "b", "smd exclude_from_pos_files exclude_from_bom", "yes")
    assert cli.unfitted_copper(cli.find_project(str(folder)), tmp_path / "out-b", net) == ({}, [])
    # out of the BOM and in the placement file: the assembler places it, so it is asked
    folder = rc_copy(tmp_path / "c", "smd exclude_from_bom", "no")
    assert cli.unfitted_copper(cli.find_project(str(folder)), tmp_path / "out-c", net) == ({}, [])


def test_a_board_only_footprint_still_fails_unless_it_is_no_fitted_part(tmp_path):
    """The earlier finding stands: a board-only footprint with pads on 2 nets fails, unless the
    assembler's files leave it out (`unfitted_copper` named it)."""
    cli = load_cli()
    folder = tmp_path / "p"
    folder.mkdir()
    pcb = folder / "p.kicad_pcb"
    pcb.write_text(
        '(kicad_pcb (footprint "X" (property "Reference" "E1") (attr smd board_only)'
        ' (pad "1" smd rect (net 1 "A")) (pad "2" smd rect (net 2 "B"))))',
        encoding="utf-8",
    )
    project_ = cli.Project(folder, "p", None, None, pcb)
    net = ratings.Netlist({}, {})
    assert cli.board_only(project_, net)[0].startswith("thermal: E1: the board places it")
    assert cli.board_only(project_, net, {"E1": "no fitted part"}) == []
    assert thermal.asked_parts(net, {}, held(), FOOTPRINTS, SYMBOLS, {"E1": "x"})["exempt"] == {}


def test_a_part_named_no_fitted_part_is_exempt_with_why():
    b = Board()
    b.add("E1", "Project:Touch", {"1": ("T1", "", "passive"), "2": ("T2", "", "passive")})
    b.add("U2", "MCU:X", {"1": ("T1", "A", "input"), "2": ("T2", "B", "input")})
    out = rule(b, {}, held(findings=[]), {"E1": "copper and no fitted part"})
    assert out["exempt"]["E1"] == "copper and no fitted part"


# ---------------------------------------------------------------- a block judged as the gate judges


TLV = next(
    f
    for f in ratings.read_facts(ROOT / "tests" / "boards" / "library" / "facts")
    if f.data.get("mpn") == "TLV75533PDBVR"
)
ECSS = ratings.read_pack(ROOT / "rules" / "ratings" / "ecss-q-st-30-11c-rev2.json")


def test_a_block_s_part_is_judged_as_the_gate_judges_its_row():
    """TLV755P: theta_ja 231.1 C/W on the 2s2p board and junction_max 150 C (SBVS320D, pages 4 and 5);
    ECSS's limit is 110 C. At 25 C, 0.1 W gives 48.1 C on a board of 2 inner layers and 71.2 C, 2 times,
    on one of none: both under; 0.2 W on none gives 117.4 C, over, which the block must refuse."""
    assert thermal.block_judge("U1", "TLV75533PDBVR", TLV, ECSS, 0.1, [25.0], 2) == []
    assert thermal.block_judge("U1", "TLV75533PDBVR", TLV, ECSS, 0.1, [25.0], 0) == []
    over = thermal.block_judge("U1", "TLV75533PDBVR", TLV, ECSS, 0.2, [25.0], 0)
    assert over and "junction 117.44 C, over 110 C" in over[0]
    assert thermal.block_judge("U1", "TLV75533PDBVR", TLV, ECSS, 0.2, [25.0], 2) == []


if __name__ == "__main__":  # pragma: no cover
    print(json.dumps(sorted(n for n in dir() if n.startswith("test_"))))
