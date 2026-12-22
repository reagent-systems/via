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
import re
import shutil
import sys
from pathlib import Path

import pytest
from conftest import engine, engine_absent
from test_ratings import GND, NASA, READ, circuit, found, library, project
from test_thermal_power import FOOTPRINTS, KEPT, MADE_UP, SYMBOLS, Board, held, load_cli, pin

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
    """Facts made up for the tests, from a document the tests' library keeps (`KEPT`)."""
    return ratings.Facts(
        where, kind, {"mpn": where, "source": {**READ, "sha256": KEPT}, **data, "kind": kind}
    )


def with_(entry: ratings.Facts, **more) -> ratings.Facts:
    return ratings.Facts(entry.where, entry.kind, {**entry.data, **more})


def finding(status: str, part: str, rule: str, text: str = MADE_UP) -> ratings.Finding:
    return ratings.Finding(status, part, rule, text)


def tie(b: Board, *nets: str) -> Board:
    """A jumper of KiCad's own libraries on these nets, so each reaches another part (exempt itself; a
    connector is never exempt, M387)."""
    pins = {str(i): (n, "", "passive") for i, n in enumerate(nets, start=1)}
    return b.add("J9", "Jumper:Jumper_Tie", pins, footprint="Jumper:X")


def rule(b: Board, facts: dict, given: thermal.Held, unfitted=None, rows=None) -> dict:
    """The rule on a board whose parts.csv rows give each part with facts the number they name, and each
    other part its reference; `rows` gives a part another number, or none ("")."""
    entries = {ref: (facts[ref].name if facts.get(ref) else ref, facts.get(ref)) for ref in b.net.parts}
    entries |= {ref: (number, facts.get(ref)) for ref, number in (rows or {}).items()}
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


@pytest.mark.parametrize(
    "row",
    [
        "Storage temperature", "Junction temperature", "T_stg", "TJ",
        # a case's, a die's, a board's, a channel's or a shield's row is no ambient either (review 2)
        "Operating case temperature", "TC", "Tcase", "T_CASE", "TJMAX", "Tjmax", "Die temperature",
        "Operating temperature (Tc)", "Channel temperature", "Board temperature", "Shield temperature",
    ],
)  # fmt: skip
def test_a_storage_junction_or_case_temperature_given_as_the_ambient_is_refused(tmp_path, row):
    with pytest.raises(ratings.Refusal, match="not the operating ambient"):
        read_one(tmp_path, module_raw(ambient={**AMBIENT, "row": row}))


def test_an_operating_temperature_that_names_no_ambient_is_refused(tmp_path):
    """ "Operating temperature" alone may be the case's (a SOM's Tcase): the row must name the ambient."""
    with pytest.raises(ratings.Refusal, match="does not name the ambient or the free air"):
        read_one(tmp_path, module_raw(ambient={**AMBIENT, "row": "Operating temperature"}))
    for row in ("Operating free-air temperature, TA", "Ambient operating temperature", "T_A"):
        assert read_one(tmp_path, module_raw(ambient={**AMBIENT, "row": row})).data["ambient"]["row"] == row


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


FEED = fact(
    "FEED-1",
    "connector",
    pins=[{"numbers": ["1"], "outside": "source"}, {"numbers": ["2"], "outside": "nothing"}],
)


def module_board(io_load: bool = False) -> tuple[Board, dict]:
    """A module U1 on +3V3, fed by a header J1, whose IO drives an MCU's input, or a 1k resistor to
    ground."""
    b = Board()
    b.add(
        "J1",
        "Connector_Generic:Conn_01x02",
        {"1": ("+3V3", "", "passive"), "2": ("GND", "", "passive")},
        footprint="Connector_PinHeader_2.54mm:X",
    )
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
    facts = {"J1": FEED, "U1": MODULE, "U2": MCU_IN}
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
    # each pack names the line by its own rule (`led.forward_current` in the commercial one)
    for path in sorted((ROOT / "rules" / "ratings").glob("*.json")):
        pack = ratings.read_pack(path)
        name = named.id if (named := pack.rule("diode.forward_current", "diode.led")) else hold[0].rule
        for status, where in (("hold", "ambient"), ("not judged", "asked")):
            mine = held(amps={"D1": 0.005}, findings=[finding(status, "D1", name)], pack=pack)
            assert "D1" in rule(b, {"D1": led}, mine)[where], (pack.name, status)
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
    "coil": {"pins": ["1", "2"], "volts_max": 6.0, "celsius": 23, "page": 2},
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
    at = project(nets, amps={"K1.3": 1.5}, ambient=23.0)
    report = ratings.judge(net, mpns, library(tmp_path, RELAY), at, NASA)
    assert [f.rule for f in report.findings if f.status == "hold"] == [
        "relay.coil",
        "relay.contact",
        "relay.contact",
    ]
    at = project(nets, amps={"K1.3": 2.5}, ambient=23.0)
    report = ratings.judge(net, mpns, library(tmp_path, RELAY), at, NASA)
    assert any(
        "the project states 2.5 A through it, it is rated 2 A, the limit is 1.00 of the part's own rating: "
        "the pack (EEE-INST-002 (NASA/TP-2003-212242)) names no line of it" in line
        for line in found(report, "fail")
    )


def test_a_relay_coil_over_its_greatest_voltage_fails(tmp_path):
    net, mpns = relay_circuit("+12V")
    nets = {**GND, "+12V": (12.0, 12.0), "LOAD": (0.0, 12.0)}
    at = project(nets, amps={"K1.3": 1.0}, ambient=23.0)
    report = ratings.judge(net, mpns, library(tmp_path, RELAY), at, NASA)
    assert any(
        "coil between +12V and GND: 12 V can stand across it, its greatest is 6 V (rated at 23 C, p 2)"
        in line
        for line in found(report, "fail")
    )


def test_a_relay_coil_past_the_temperature_its_greatest_voltage_is_rated_at_is_read_on_its_curve(tmp_path):
    """Omron's G5V-1 rates its coil's greatest voltage at 23 C (200 %, page 1) and draws it falling with
    the ambient (page 3, 'Ambient Temperature vs. Maximum Coil Voltage'). Every figure here is made up:
    6 V at 23 C, 0.8 of it at 70 C. A 5.5 V coil at 70 C with no curve is not judged; on the curve it is
    over the 4.8 V left (review 2: the coil was held to its 23 C figure at any ambient)."""
    net, mpns = relay_circuit("+5V5")
    nets = {**GND, "+5V5": (5.5, 5.5), "+12V": (12.0, 12.0), "LOAD": (0.0, 12.0)}
    at = project(nets, amps={"K1.3": 1.0}, ambient=70.0)
    report = ratings.judge(net, mpns, library(tmp_path, RELAY), at, NASA)
    assert any(
        "its greatest coil voltage, 6 V, is rated at 23 C (p 2), and the board's ambient is 70 C: write the "
        "maker's curve" in line
        for line in found(report, "not judged")
    )
    curve = {"points": [[55, 1.0], [70, 0.8]], "figure": "Figure 5", "page": 3}
    bent = {**RELAY, "coil": {**RELAY["coil"], "derating": curve}}
    report = ratings.judge(net, mpns, library(tmp_path, bent), at, NASA)
    assert any(
        "5.5 V can stand across it, its greatest is 4.8 V (0.8 of 6 V at 70 C by its curve" in line
        for line in found(report, "fail")
    )
    report = ratings.judge(net, mpns, library(tmp_path, RELAY), project(nets), NASA)
    assert any("ratings.json states no ambient" in line for line in found(report, "not judged"))


def test_a_relay_whose_coil_names_no_rated_temperature_is_refused(tmp_path):
    coil = {k: v for k, v in RELAY["coil"].items() if k != "celsius"}
    with pytest.raises(ratings.Refusal, match="coil: `celsius` is missing"):
        library(tmp_path, {**RELAY, "coil": coil})


def test_a_relay_contact_whose_current_nothing_states_is_not_judged(tmp_path):
    net, mpns = relay_circuit()
    nets = {**GND, "+5V": (5.0, 5.0), "+12V": (12.0, 12.0), "LOAD": (0.0, 12.0)}
    report = ratings.judge(net, mpns, library(tmp_path, RELAY), project(nets, ambient=23.0), NASA)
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
    assert out["asked"]["J1"].startswith("a connector whose facts (SLOT-1) give no rated current per contact")


def test_a_connector_is_held_only_by_its_own_facts_from_a_document_the_library_keeps():
    """The final check's finding 2 (M387): no connector is exempt for lacking facts. Its facts must be of
    kind connector, name the part number of its parts.csv row, take `contact` from a maker's document the
    library keeps (its SHA256), and every contact a current flows through must be stated and held. Each
    of these taken away asks the part; all of them hold it."""
    hold = [finding("hold", "J1.1", "connector.current"), finding("hold", "J1.2", "connector.current")]
    assert rule(slot_board(), {"J1": SLOT, "U2": MCU_G}, held(findings=hold))["covered"]["J1"].startswith(
        "a connector held by its contacts: ratings holds 2 contact currents under 0.5 A per contact"
    )
    cases = {
        "no parts row": ({"J1": SLOT}, "", "a connector with no parts.csv row: its facts (SLOT-1) cannot be "
                         "shown to be the fitted part's"),
        "another number": ({"J1": SLOT}, "SLOT-2", "a connector whose facts (SLOT-1) name SLOT-1, and its "
                           "parts.csv row SLOT-2"),
        "a document not kept": ({"J1": SLOT}, None, "a connector whose rated current per contact (DS-1, rev "
                                "A) is from no document the library keeps: no file of library/, and no "
                                f"document of Via's references index, has the SHA256 {KEPT[:12]}..."),
    }  # fmt: skip
    for name, (facts, number, says) in cases.items():
        rows = None if number is None else {"J1": number}
        documents = () if name == "a document not kept" else (KEPT,)
        out = rule(slot_board(), {**facts, "U2": MCU_G}, held(findings=hold, documents=documents), rows=rows)
        assert out["asked"]["J1"].startswith(says), (name, out["asked"])
    # with no facts, a slot of the project's own libraries is asked as a part with none
    assert rule(slot_board(), {"U2": MCU_G}, held(findings=hold))["asked"]["J1"] == "it has no facts"
    unsourced = ratings.Facts("SLOT-1", "connector", {**SLOT.data, "source": READ})
    out = rule(slot_board(), {"J1": unsourced, "U2": MCU_G}, held(findings=hold))
    assert out["asked"]["J1"].endswith("they name no sha256: keep the maker's document in library/ "
                                       "(`workcenter fetch`) and write its sha256")  # fmt: skip


def test_a_connector_s_contact_current_is_judged_with_its_derating(tmp_path):
    raw = {
        "kind": "connector",
        "mpn": "C-1",
        "source": READ,
        "contact": {"amps": 1.0, "page": 3},
        "derating": {"of": "contact", "points": [[25, 1.0], [85, 0.6]], "figure": "Figure 2", "page": 3},
        "pins": [{"numbers": ["1"], "outside": "source"}, {"numbers": ["2"], "outside": "nothing"}],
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


def test_a_connector_s_pins_its_maker_rates_apart_or_together_are_held_each_to_its_own_rating(tmp_path):
    """GCT's USB4115 (drawing rev B, page 1) rates 5.00 A collectively for the VBUS pins, 1.25 A for A5/B5
    and 0.25 A for each other pin (M389). A pin's stated current is the whole it may carry, so a pin of a
    group rated together is held to the group's rating where the group stands on 1 net; on 2 nets no
    pin's share is known, and it is not judged."""
    raw = {
        "kind": "connector",
        "mpn": "C-4",
        "source": READ,
        "contact": {"amps": 0.25, "page": 1, "groups": [
            {"numbers": ["1", "2"], "amps": 5.0, "together": True},
            {"numbers": ["3"], "amps": 1.25, "together": False},
        ]},
    }  # fmt: skip
    net, mpns = circuit(J1=("C", "C-4", {"1": "+5V", "2": "+5V", "3": "CC", "4": "SIG", "5": "GND"}))
    nets = {**GND, "+5V": (5.0, 5.0), "CC": (0.0, 2.0), "SIG": (0.0, 3.3)}
    amps = {"J1.1": 1.5, "J1.2": 1.5, "J1.3": 0.001, "J1.4": 0.3}
    report = ratings.judge(net, mpns, library(tmp_path, raw), project(nets, amps=amps), NASA)
    lines = {f.part: (f.status, f.text) for f in report.findings if f.rule == "connector.current"}
    assert (
        lines["J1.1"][0] == "hold"
        and "rated 5 A together with pins 1, 2, in parallel on 1 net" in (lines["J1.1"][1])
    ), lines
    assert lines["J1.3"][0] == "hold" and "rated 1.25 A" in lines["J1.3"][1], lines
    assert lines["J1.4"][0] == "fail" and "rated 250 mA" in lines["J1.4"][1], lines
    net, mpns = circuit(J1=("C", "C-4", {"1": "+5V", "2": "VB2", "3": "CC", "4": "SIG", "5": "GND"}))
    report = ratings.judge(net, mpns, library(tmp_path, raw), project({**nets, "VB2": (5.0, 5.0)},
                                                                       amps=amps), NASA)  # fmt: skip
    apart = {f.part: f for f in report.findings if f.rule == "connector.current"}
    assert apart["J1.1"].status == "not judged" and "stand on 2 nets" in apart["J1.1"].text
    with pytest.raises(ratings.Refusal, match="together: true or false is asked"):
        library(tmp_path, {**raw, "contact": {"amps": 1, "page": 1, "groups": [
            {"numbers": ["1"], "amps": 2, "together": "yes"}]}})  # fmt: skip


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
    # a pad the stencil opens takes a part's solder: a hand-placed SOIC kept out of both lists (review 2)
    assert not cli.copper_only(both.replace('"F.Mask"', '"F.Paste" "F.Mask"'))


def rc_copy(tmp_path: Path, board_attr: str, in_bom: str) -> Path:
    """pass-rc-divider with C1 marked on the board and the schematic as the test says."""
    folder = tmp_path / "rc"
    shutil.copytree(ROOT / "tests" / "boards" / "pass-rc-divider", folder)
    pcb = folder / "rc_divider.kicad_pcb"
    text = pcb.read_text(encoding="utf-8")
    start = text.index('(property "Reference" "C1"')
    end = text.index("(attr smd)", start)
    text = text[:end] + f"(attr {board_attr})" + text[end + len("(attr smd)") :]
    close = text.index('(property "Reference"', end) if '(property "Reference"' in text[end:] else len(text)
    # C1's pads without paste: copper the stencil does not open
    text = text[:end] + re.sub(r'\s*"F\.Paste"', "", text[end:close]) + text[close:]
    pcb.write_text(text, encoding="utf-8")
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


# ---------------------------------------------------------------- review 2: what (c), the connectors and
# the copper let through


def test_copper_named_no_fitted_part_with_a_component_s_facts_or_symbol_is_asked():
    """A ULN2003A kept out of both lists on a footprint with no body is a part: its facts are an IC's, its
    symbol of KiCad's Transistor_Array library (review 2, a4b)."""
    b = Board()
    b.add("U1", "Transistor_Array:ULN2003A", {"1": ("A", "I1", "input"), "8": ("GND", "GND", "power_in")})
    tie(b, "A", "GND")
    symbols = SYMBOLS | {"Transistor_Array"}
    entries = {ref: (ref, None) for ref in b.net.parts}
    unfitted = {"U1": "copper and no fitted part"}
    out = thermal.asked_parts(b.net, entries, held(findings=[]), FOOTPRINTS, symbols, unfitted)
    assert "U1" not in out["exempt"] and "U1" in out["asked"]
    entries["U1"] = ("U1", MCU_G)
    b.net.parts["U1"].symbol = "Project:Pads"
    out = thermal.asked_parts(b.net, entries, held(findings=[]), FOOTPRINTS, symbols, unfitted)
    assert "U1" not in out["exempt"]
    entries["U1"] = ("U1", None)
    out = thermal.asked_parts(b.net, entries, held(findings=[]), FOOTPRINTS, symbols, unfitted)
    assert out["exempt"]["U1"] == "copper and no fitted part"


SINKER = fact(
    "SINK-1",
    "ic",
    family="digital",
    ambient=AMBIENT,
    pins=[
        pin("1", "VDD", "supply", operating=[4.5, 5.5]),
        pin("2", "GND", "ground"),
        pin("3", "OUT", "open_drain", amps=0.5),
    ],
)  # made up for the tests: an IC that sinks a load's current


def sinker_board(series: str = "", load: str = "Project:Load") -> Board:
    """U1 sinks OUT from a load J2; `series` puts a part of that symbol between OUT and J2."""
    b = Board()
    b.add(
        "J1",
        "Connector_Generic:Conn_01x02",
        {"1": ("+5V", "", "passive"), "2": ("GND", "", "passive")},
        footprint="Connector_PinHeader_2.54mm:X",
    )
    b.add(
        "U1",
        "Project:Sinker",
        {"1": ("+5V", "VDD", "power_in"), "2": ("GND", "GND", "power_in"), "3": ("OUT", "OUT", "output")},
    )
    end = "OUT"
    if series:
        b.add("FB1", series, {"1": ("OUT", "", "passive"), "2": ("OUTF", "", "passive")})
        end = "OUTF"
    b.add(
        "J2",
        "Connector_Generic:Conn_01x02",
        {"1": (end, "", "passive"), "2": ("+5V", "", "passive")},
        footprint="Connector_PinHeader_2.54mm:X",
    )
    return b


LOAD_PINS = [{"numbers": ["1"], "outside": "load"}, {"numbers": ["2"], "outside": "nothing"}]


def test_c_refuses_an_output_that_feeds_a_load_behind_a_ferrite_or_a_connector_that_says_nothing():
    """Review 2, a1 and a1b: an IC sinking 0.45 A from a load behind J2 came out held by its ambient when
    a ferrite stood between, when J2's facts said nothing of its pins, or when J2 had no facts."""
    loads = fact("TB-1", "connector", pins=LOAD_PINS)
    given = held(amps={"U1.3": 0.45}, findings=[finding("hold", "U1.1", "supply.range")])
    out = rule(sinker_board(), {"J1": FEED, "U1": SINKER, "J2": loads}, given)
    assert "its pin OUT on OUT feeds a load behind J2 pin 1" in out["asked"]["U1"]
    ferrite = fact("FB-1", "ferrite", amps=1.0)
    out = rule(
        sinker_board("Device:FerriteBead_Small"),
        {"J1": FEED, "U1": SINKER, "FB1": ferrite, "J2": loads},
        given,
    )
    assert "its pin OUT on OUT feeds a load behind J2 pin 1" in out["asked"]["U1"]
    assert "or change the netlist so the pin feeds no power" in out["asked"]["U1"]
    out = rule(sinker_board(), {"J1": FEED, "U1": SINKER, "J2": fact("TB-1", "connector")}, given)
    assert "reaches J2 pin 1, a connector's pin its facts (TB-1) give no `outside`" in out["asked"]["U1"]
    assert "the part is not judged" in out["asked"]["U1"]
    out = rule(sinker_board(), {"J1": FEED, "U1": SINKER}, given)
    assert "reaches J2 pin 1, a part with no facts" in out["asked"]["U1"]


def test_c_refuses_a_part_drawn_from_a_library_of_drivers_whatever_its_family():
    b = sinker_board()
    b.net.parts["U1"].symbol = "Transistor_Array:ULN2003A"
    loads = fact("TB-1", "connector", pins=[{"numbers": ["1", "2"], "outside": "nothing"}])
    out = rule(b, {"J1": FEED, "U1": SINKER, "J2": loads}, held(findings=[]))
    assert out["asked"]["U1"].startswith(
        "(c) its symbol Transistor_Array:ULN2003A is of a library of drivers, transistors, regulators"
    )


def power_out_board(role: str, fed: bool) -> tuple[Board, dict]:
    """A module U1 whose pin 3 stands on +3V3, U2's supply; `fed`: a header J1 holds +3V3 up as well."""
    b = Board()
    b.add(
        "U1",
        "RF_Module:MOD",
        {"1": ("+5V", "VIN", "power_in"), "2": ("GND", "GND", "power_in"), "3": ("+3V3", "3V3", "power_out")},
    )
    b.add("U2", "MCU:X", {"1": ("+3V3", "VDD", "power_in"), "2": ("GND", "IN", "input")})
    b.add(
        "J1",
        "Connector_Generic:Conn_01x03",
        {
            "1": ("+5V", "", "passive"),
            "2": ("GND", "", "passive"),
            "3": ("+3V3" if fed else "NC1", "", "passive"),
        },
        footprint="Connector_PinHeader_2.54mm:X",
    )
    feed = fact(
        "FEED-3",
        "connector",
        pins=[{"numbers": ["1", "3"], "outside": "source"}, {"numbers": ["2"], "outside": "nothing"}],
    )
    module = fact(
        "MOD-3",
        "ic",
        family="digital",
        ambient=AMBIENT,
        pins=[
            pin("1", "VIN", "supply", operating=[4.5, 5.5]),
            pin("2", "GND", "ground"),
            pin("3", "3V3", role, **({"operating": [3.0, 3.6]} if role == "supply" else {})),
        ],
    )
    return b, {"U1": module, "U2": MCU_IN, "J1": feed}


@pytest.mark.parametrize("role", ["supply", "analog"])
def test_c_reads_a_pin_of_any_role_that_alone_holds_another_part_s_supply_up(role):
    """Review 2: a module's 3V3 out written as `supply` (or `analog`) fed U2 and took (c). 2 supply pins on
    a net no part's facts hold up: either may feed the other, so it is not judged, and the step names the
    facts to fix, not the part (the final check's finding 5: Lark's flash, fed by its processor's VDD_SPI
    written as a supply, was told to choose a part with a thermal figure; M390)."""
    b, facts = power_out_board(role, fed=False)
    findings = [finding("hold", "U1.1", "supply.range"), finding("hold", "U1.3", "supply.range")]
    out = rule(b, facts, held(findings=findings))
    assert out["asked"]["U1"] == (
        f"(c) its pin 3V3 (role {role}) on +3V3 and the supply pin of U2 pin 1 take power from +3V3, and no "
        "part's facts hold +3V3 up: write the pin that feeds +3V3 in its part's facts by the role its "
        "datasheet gives it (regulated, switched or output); until then the tool cannot tell which feeds "
        "which, and the part is not judged"
    )
    b, facts = power_out_board(role, fed=True)
    out = rule(b, facts, held(findings=findings))
    assert "U1" in out["ambient"], out["asked"].get("U1")


def test_c_takes_a_rail_fed_by_a_part_it_cannot_read_as_not_known_not_as_the_pin_s_own():
    """The module's supply rail held up by a header with no facts: the header may be the source, so the
    module is not judged until its facts say, rather than refused as feeding U2's supply."""
    b, facts = module_board()
    del facts["J1"]
    out = rule(b, facts, held(findings=module_findings()))
    assert out["asked"]["U1"].startswith(
        "(c) its pin VDD (role supply) on +3V3 reaches J1 pin 1, a part with no facts: write its facts; "
        "until then the tool cannot tell"
    )


def led_board(resistor_first: bool) -> tuple[Board, dict]:
    """The module's IO drives an LED D1 with its resistor R1 before it or after it."""
    b, facts = module_board()
    if resistor_first:
        b.add("R1", "Device:R", {"1": ("SIG", "", "passive"), "2": ("LA", "", "passive")}, "330")
        b.add("D1", "Device:LED", {"1": ("GND", "K", "passive"), "2": ("LA", "A", "passive")})
    else:
        b.add("D1", "Device:LED", {"1": ("LK", "K", "passive"), "2": ("SIG", "A", "passive")})
        b.add("R1", "Device:R", {"1": ("LK", "", "passive"), "2": ("GND", "", "passive")}, "330")
    facts["R1"] = fact("R-1", "resistor", tolerance=0.01, watts=0.1, volts=50)
    facts["D1"] = fact("LED-1", "diode.led", diodes=[{"anode": "2", "cathode": "1"}], amps_forward=0.02)
    return b, facts


def test_c_names_the_netlist_fix_for_an_led_on_the_pin_and_holds_one_behind_its_resistor():
    """Review 2, h1c: the line named only a part with a thermal figure; moving the resistor is the fix."""
    b, facts = led_board(resistor_first=False)
    out = rule(b, facts, held(amps={"U1.3": 0.005}, findings=module_findings()))
    said = out["asked"]["U1"]
    assert "its pin IO on SIG feeds the led D1" in said
    assert "an LED through the resistor that sets its current, standing between the pin and the LED" in said
    b, facts = led_board(resistor_first=True)
    out = rule(b, facts, held(amps={"U1.3": 0.005}, findings=module_findings()))
    assert "U1" in out["ambient"], out["asked"].get("U1")


def test_an_io_pin_on_another_ic_s_io_pin_takes_no_current_to_state():
    """Review 2, h3: an SPI line between 2 ICs' io pins asked a stated current and a rated amps the
    makers do not print; the other IC's io pin is its input while this one drives."""
    b, facts = module_board()
    facts["U2"] = fact(
        "MCU-3", "ic", family="digital", pins=[pin("1", "VDD", "supply"), pin("2", "IO", "io", amps=0.01)]
    )
    out = rule(b, facts, held(findings=module_findings()))
    assert "U1" in out["ambient"], out["asked"].get("U1")


def test_an_led_with_a_thermal_figure_its_bound_cannot_use_is_held_by_its_derating_curve():
    """Review 2, h1: an LED's reverse current printed at 25 C only leaves (b) no bound; its maker's curve
    of the forward current against the ambient holds it as (c) does. Every figure made up."""
    b = Board()
    b.add("D1", "Device:LED", {"1": ("A", "K", "passive"), "2": ("+3V3", "A", "passive")})
    tie(b, "A", "+3V3")
    curve = {"of": "amps_forward", "points": [[25, 1.0], [85, 0.5]], "figure": "Figure 3", "page": 2}
    led = fact(
        "LED-2",
        "diode.led",
        diodes=[{"anode": "2", "cathode": "1"}],
        amps_forward=0.02,
        thermal={"junction_max": 125, "theta_ja": 500, "page": 2},
        ambient=AMBIENT,
        derating=curve,
    )
    hold = [finding("hold", "D1", "diode.forward_current")]
    out = rule(b, {"D1": led}, held(amps={"D1": 0.005}, findings=hold))
    assert "D1" in out["ambient"] and "(b) worked no bound" in out["ambient"]["D1"]["line"]
    out = rule(b, {"D1": led}, held(amps={"D1": 0.015}, findings=hold))
    assert "over the 10 mA its curve rates at the ambient" in out["asked"]["D1"]
    bare = fact(
        "LED-2",
        "diode.led",
        diodes=[{"anode": "2", "cathode": "1"}],
        amps_forward=0.02,
        thermal={"junction_max": 125, "theta_ja": 500, "page": 2},
    )
    out = rule(b, {"D1": bare}, held(amps={"D1": 0.005}, findings=hold))
    assert "as `derating` with `ambient` (`workcenter curve`), which holds it by (c)" in out["asked"]["D1"]


def test_facts_of_a_connector_or_a_passive_never_speak_of_a_part_on_kicad_s_ic_symbols():
    """Review 2, a5: a TLV75533 regulator's part with connector facts and `contact`; on KiCad's
    Regulator_Linear symbol the facts are another part's."""
    b = slot_board()
    b.net.parts["J1"].symbol = "Regulator_Linear:TLV75533PDBV"
    symbols = SYMBOLS | {"Regulator_Linear"}
    hold = [finding("hold", "J1.1", "connector.current"), finding("hold", "J1.2", "connector.current")]
    entries = {"J1": ("J1", SLOT), "U2": ("U2", MCU_G)}
    out = thermal.asked_parts(b.net, entries, held(findings=hold), FOOTPRINTS, symbols)
    assert out["asked"]["J1"].startswith(
        "its symbol Regulator_Linear:TLV75533PDBV is of KiCad's Regulator_Linear library, of an IC"
    )


def test_a_kicad_connector_the_project_states_a_current_through_is_held_by_its_contacts():
    """Review 2, a6: a 2.54 mm header stating 5 A was exempt with no contact rating."""
    b = Board()
    b.add(
        "J2",
        "Connector_Generic:Conn_01x02",
        {"1": ("+12V", "", "passive"), "2": ("GND", "", "passive")},
        footprint="Connector_PinHeader_2.54mm:X",
    )
    tie(b, "+12V", "GND")
    out = rule(b, {}, held(amps={"J2.1": 5.0}, findings=[]))
    assert out["asked"]["J2"].startswith("a connector with no facts: no connector is exempt for lacking them")
    assert "J9" in rule(b, {}, held(findings=[]))["exempt"]
    # 0 A stated is no reason either: a header is held by its own facts or asked (M387)
    assert "J2" in rule(b, {}, held(amps={"J2.1": 0.0}, findings=[]))["asked"]


def kcl_board() -> tuple[Board, dict]:
    """J1 on its own footprint alone feeds +12V; J2, a header, takes a heater's current off it."""
    b = Board()
    b.add(
        "J1",
        "Project:B2B",
        {"1": ("+12V", "", "passive"), "2": ("GND", "", "passive")},
        footprint="Project:B2B",
    )
    b.add(
        "J2",
        "Connector_Generic:Conn_01x02",
        {"1": ("+12V", "", "passive"), "2": ("GND", "", "passive")},
        footprint="Connector_PinHeader_2.54mm:X",
    )
    j1 = fact(
        "B2B-2",
        "connector",
        contact={"amps": 1.0, "page": 1},
        pins=[{"numbers": ["1"], "outside": "source"}, {"numbers": ["2"], "outside": "nothing"}],
    )  # made up for the tests
    j2 = fact("HDR-2", "connector", contact={"amps": 3.0, "page": 1}, pins=LOAD_PINS)  # made up
    return b, {"J1": j1, "J2": j2}


def test_a_connector_s_source_pin_is_held_to_the_currents_its_net_states():
    """Review 2, a6: J1 stated 0.1 A while J2 drew 5 A off the net J1 alone feeds."""
    b, facts = kcl_board()
    hold = [
        finding("hold", "J1.1", "connector.current"),
        finding("hold", "J1.2", "connector.current"),
        finding("hold", "J2.1", "connector.current"),
    ]
    amps = {"J1.1": 0.1, "J1.2": 0.1, "J2.1": 2.0}
    out = rule(b, facts, held(amps=amps, findings=hold))
    assert out["asked"]["J1"] == (
        "a connector: its pin 1 alone holds +12V up, and ratings.json states 2 A drawn from it (J2 pin 1 "
        "2 A), over the 100 mA it states through pin 1: state parts.J1.1.amps as what the net draws"
    )
    out = rule(b, facts, held(amps={"J1.1": 0.1, "J1.2": 0.1}, findings=hold[:2]))
    assert "J2 pin 1 there takes a current ratings.json does not state" in out["asked"]["J1"]
    out = rule(b, facts, held(amps={**amps, "J1.1": 2.0}, findings=hold))
    assert "J1" in out["covered"] and "J2" in out["covered"]


def test_contacts_side_by_side_share_a_net_s_current_only_as_their_maker_rates_them():
    """Basalt's J40: 4 contacts of 1 connector feed a rail, and each was asked to state the whole of it.
    Molex rates a Mini-Fit Jr. contact by circuit size (PS-5556-001, table 3): with that row in the facts
    (`loaded`) each contact states its share, the whole over the count. With no such row, or with more
    contacts than it rates, the share is not the maker's word, and the connector is not judged."""
    b = Board()
    b.add(
        "J1",
        "Project:EPS",
        {n: ("+12V", "", "passive") for n in "1234"} | {"5": ("GND", "", "passive")},
        footprint="Project:EPS",
    )
    b.add(
        "J2",
        "Connector_Generic:Conn_01x02",
        {"1": ("+12V", "", "passive"), "2": ("GND", "", "passive")},
        footprint="Connector_PinHeader_2.54mm:X",
    )
    row = {"amps": 6.0, "contacts": 8, "row": "18 AWG, 7 - 10", "page": 8}

    def said(each: float, loaded: dict | None = row) -> dict:
        contact = {"amps": 9.0, "page": 2, **({"loaded": loaded} if loaded else {})}
        j1 = fact(
            "EPS-8",
            "connector",
            contact=contact,
            pins=[{"numbers": list("1234"), "outside": "source"}, {"numbers": ["5"], "outside": "nothing"}],
        )
        facts = {"J1": j1, "J2": fact("HDR-2", "connector", contact={"amps": 20, "page": 1}, pins=LOAD_PINS)}
        amps = {f"J1.{n}": each for n in "1234"} | {"J1.5": 0.0, "J2.1": 16.0}
        hold = [finding("hold", key, "connector.current") for key in amps]
        return rule(b, facts, held(amps=amps, findings=hold))

    assert "J1" in said(4.0)["covered"]
    low = said(3.9)["asked"]["J1"]
    assert "its pins 1, 2, 3, 4 hold +12V up side by side" in low and "4 A each, over the 3.9 A" in low
    for loaded in (None, {**row, "contacts": 3}):
        why = said(4.0, loaded)["asked"]["J1"]
        assert "not judged: its pins 1, 2, 3, 4" in why and "write `loaded` into" in why
    assert "J1" in said(16.0, None)["covered"]  # each states the whole: no share is claimed


def test_a_symbol_entry_that_lists_its_values_speaks_of_those_values_alone(tmp_path):
    """Review 2, a7: the template's Device:R entry took a 0.01 ohm part as a 10k CRCW."""
    raw = {
        "kind": "resistor",
        "symbol": "Device:R",
        "footprint": "Resistor_SMD:R_0603_1608Metric",
        "values": ["10k"],
        "tolerance": 0.01,
        "watts": 0.1,
        "volts": 75,
        "source": READ,
    }  # made up for the tests
    entries = library(tmp_path, raw)
    part = ratings.Part("R1", "10k", "Resistor_SMD:R_0603_1608Metric", "Device:R", True)
    assert ratings.facts_of(entries, part, "") is not None
    part.value = "0.01"
    assert ratings.facts_of(entries, part, "") is None
    with pytest.raises(ratings.Refusal, match="`red` is no value"):
        library(tmp_path, {**raw, "values": ["red"]})


if __name__ == "__main__":  # pragma: no cover
    print(json.dumps(sorted(n for n in dir() if n.startswith("test_"))))


# ---------------------------------------------------------------- (c) through resistors (designers' reports)

SENSOR = fact(
    "SENSOR-1",
    "ic",
    family="digital",
    ambient=AMBIENT,
    pins=[
        pin("1", "VDD", "supply", operating=[1.7, 3.6]),
        pin("2", "GND", "ground"),
        pin("3", "SCL", "input"),
    ],
)
LOAD_BEHIND = fact("JOINT-1", "connector", pins=[{"numbers": ["1", "2"], "outside": "load"}])
CHIP_R = fact("R-1", "resistor", tolerance=0.01, watts=0.1, volts=50)  # made up for the tests


def sensor_board() -> Board:
    """A sensor U1 on +3V3 from J1; its SCL pulled up by R1 to +3V3 and led off the board on J2."""
    b = Board()
    b.add("J1", "Connector_Generic:Conn_01x02", {"1": ("+3V3", "", "passive"), "2": ("GND", "", "passive")},
          footprint="Connector_PinHeader_2.54mm:X")  # fmt: skip
    b.add("U1", "Sensor:X", {"1": ("+3V3", "VDD", "power_in"), "2": ("GND", "GND", "power_in"),
                             "3": ("SCL", "SCL", "input")})  # fmt: skip
    b.add("R1", "Device:R", {"1": ("+3V3", "", "passive"), "2": ("SCL", "", "passive")}, "4.7k")
    b.add("J2", "Connector_Generic:Conn_01x02", {"1": ("SCL", "", "passive"), "2": ("GND", "", "passive")},
          footprint="Connector_PinHeader_2.54mm:X")  # fmt: skip
    return b


SENSOR_FINDINGS = [finding("hold", "U1.1", "supply.range"), finding("hold", "U1.1", "pin.voltage"),
                   finding("hold", "U1.3", "pin.voltage")]  # fmt: skip


def test_an_input_on_a_line_a_pull_up_holds_up_feeds_nothing_behind_a_connector():
    """A designer's report: a BMI160's SCx (role input) on I2C_SCL, pulled up by R1 to +3V3 and led to
    the other board on J2, was refused (c) as feeding "a load behind J2" because "no other part holds
    I2C_SCL up": the pull-up from a rail that a source holds up does. Without the pull-up the line has
    nothing else on it, and the input is still read by what it feeds."""
    facts = {"J1": FEED, "U1": SENSOR, "R1": CHIP_R, "J2": LOAD_BEHIND}
    out = rule(sensor_board(), facts, held(findings=SENSOR_FINDINGS))
    assert "U1" in out["ambient"], out["asked"].get("U1")
    b = sensor_board()
    b.net.nets["SCL"] = [n for n in b.net.nets["SCL"] if n.ref != "R1"]
    b.net.nets["+3V3"] = [n for n in b.net.nets["+3V3"] if n.ref != "R1"]
    del b.net.parts["R1"]
    out = rule(b, {k: v for k, v in facts.items() if k != "R1"}, held(findings=SENSOR_FINDINGS))
    assert out["asked"]["U1"].startswith("(c) its pin SCL on SCL (role input, and no other part holds SCL "
                                         "up) "
                                         "feeds a load behind J2 pin 1"), out["asked"]["U1"]  # fmt: skip


def mic_board(feed: str = "+3V3") -> Board:
    """2 microphones MK1, MK2 on MIC_VDD, fed through a 47 ohm R2 from `feed`; +3V3 from J1."""
    b = Board()
    b.add("J1", "Connector_Generic:Conn_01x02", {"1": ("+3V3", "", "passive"), "2": ("GND", "", "passive")},
          footprint="Connector_PinHeader_2.54mm:X")  # fmt: skip
    b.add("R2", "Device:R", {"1": (feed, "", "passive"), "2": ("MIC_VDD", "", "passive")}, "47")
    for ref in ("MK1", "MK2"):
        b.add(ref, "Sensor_Audio:X", {"1": ("MIC_VDD", "VDD", "power_in"), "2": ("GND", "GND", "power_in")})
    return b


MIC = fact("MIC-1", "ic", family="digital", ambient=AMBIENT,
           pins=[pin("1", "VDD", "supply", operating=[1.6, 3.6]), pin("2", "GND", "ground")])  # fmt: skip


def test_supply_pins_on_a_rail_fed_through_a_resistor_from_a_held_rail_are_held_by_c():
    """A designer's report: 2 microphones on MIC_VDD, an RC filter's 47 ohm from +3V3, were each refused
    (c) as 2 supply pins "and no part's facts hold MIC_VDD up". The resistor from +3V3, which J1 holds up,
    does. A resistor from a net nothing holds up holds nothing: the 2 supply pins stay not judged."""
    facts = {"J1": FEED, "R2": CHIP_R, "MK1": MIC, "MK2": MIC}
    mine = [
        finding("hold", f"{r}.1", rule_) for r in ("MK1", "MK2") for rule_ in ("supply.range", "pin.voltage")
    ]
    out = rule(mic_board(), facts, held(findings=mine))
    assert {"MK1", "MK2"} <= set(out["ambient"]), out["asked"]
    out = rule(mic_board(feed="FLOAT"), facts, held(findings=mine))
    assert "and no part's facts hold MIC_VDD up" in out["asked"]["MK1"], out["asked"]


ESP = fact("ESP-1", "ic", family="digital", ambient=AMBIENT, pins=[
    pin("1", "VDD", "supply", operating=[3.0, 3.6]), pin("2", "GND", "ground"),
    pin("3", "IO1", "io", amps=0.02),
])  # fmt: skip


def adc_board(series: bool = True) -> Board:
    """An ESP U5 whose IO1 reads ZONE1_ADC, which reaches a field loop on J3 through R33 10k and R31 100."""
    b = Board()
    b.add("J1", "Connector_Generic:Conn_01x02", {"1": ("+3V3", "", "passive"), "2": ("GND", "", "passive")},
          footprint="Connector_PinHeader_2.54mm:X")  # fmt: skip
    b.add("U5", "RF_Module:X", {"1": ("+3V3", "VDD", "power_in"), "2": ("GND", "GND", "power_in"),
                                "3": ("ZONE1_ADC" if series else "ZONE1", "IO1", "bidirectional")},
          )  # fmt: skip
    if series:
        b.add("R33", "Device:R", {"1": ("ZONE1_ADC", "", "passive"), "2": ("ZONE1", "", "passive")}, "10k")
        b.add("R31", "Device:R", {"1": ("ZONE1", "", "passive"), "2": ("LOOP", "", "passive")}, "100")
    b.add("J3", "Connector_Generic:Conn_01x02", {"1": ("LOOP" if series else "ZONE1", "", "passive"),
                                                 "2": ("GND", "", "passive")},
          footprint="Connector_PinHeader_2.54mm:X")  # fmt: skip
    return b


def test_a_pin_that_reaches_a_load_only_through_resistors_is_held_by_its_stated_current():
    """A designer's report: an ESP32's IO1 reads a field loop through R33 10k and R31 100, and (c) was
    refused as "feeds a load behind J3 pin 1". The resistors set what the pin can give, as the resistor
    before an LED does: the pin is then held by the current ratings.json states through it against its
    rated current. A pin wired straight to the load is still refused."""
    facts = {"J1": FEED, "U5": ESP, "R33": CHIP_R, "R31": CHIP_R, "J3": LOAD_BEHIND}
    mine = [finding("hold", "U5.1", "supply.range"), finding("hold", "U5.1", "pin.voltage"),
            finding("hold", "U5.3", "pin.voltage")]  # fmt: skip
    out = rule(adc_board(), facts, held(findings=mine))
    assert "drives R33 pin 1, and ratings.json states no current for it" in out["asked"]["U5"], out["asked"]
    out = rule(adc_board(), facts, held(findings=mine, amps={"U5.3": 0.0004}))
    assert "U5" in out["ambient"], out["asked"]
    out = rule(adc_board(series=False), {"J1": FEED, "U5": ESP, "J3": LOAD_BEHIND},
               held(findings=mine, amps={"U5.3": 0.0004}))  # fmt: skip
    assert out["asked"]["U5"].startswith("(c) its pin IO1 on ZONE1 feeds a load behind J3 pin 1"), out[
        "asked"
    ]


def test_an_environmental_operating_temperature_is_the_ambient(tmp_path):
    """A designer's report: Vantron's VOSM6490 prints "Environmental Condition ... Temperature Operating:
    -20 C ~ +60 C", and the row was refused as naming no ambient. The environment's temperature is the
    air the part works in; a row that names the case, the junction or the board is still refused."""
    row = "Environmental Condition, Temperature, Operating"
    assert read_one(tmp_path, module_raw(ambient={**AMBIENT, "row": row})).data["ambient"]["row"] == row
    with pytest.raises(ratings.Refusal, match="not the operating ambient"):
        read_one(
            tmp_path, module_raw(ambient={**AMBIENT, "row": "Environmental condition, case temperature"})
        )


def test_a_thermistor_is_covered_by_the_current_or_the_power_line_ratings_holds():
    """A designer's report: the light disc's NTC could not be covered, its facts having no kind that
    takes what its maker prints. Its thermistor lines from ratings cover it as a resistor's power line
    does; a line ratings fails or leaves unjudged does not."""
    ntc = fact("NTC-1", "thermistor", ohms_hot={"ohms": 5000, "celsius": 85, "page": 2}, volts=5, amps=0.001)
    part = ratings.Part("RT1", "100k", "Resistor_SMD:R_0402_1005Metric", "Device:Thermistor_NTC", True,
                        pins={"1": "V33", "2": "SENSE"})  # fmt: skip
    assert thermal.passive_kind(part, ntc) == "thermistor"
    ok, said = thermal.covered(
        "RT1", "thermistor", ntc, held(findings=[finding("hold", "RT1", "thermistor.current")])
    )
    assert ok and said.startswith("ratings holds its thermistor.current line"), said
    ok, said = thermal.covered(
        "RT1", "thermistor", ntc, held(findings=[finding("not judged", "RT1", "thermistor.current")])
    )
    assert not ok, said
