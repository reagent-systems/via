"""The power parts of a board (tools/thermal.py, `power_parts`): the owner's decision of 2026-12-16, a power
part with no thermal figure fails the SIM gate. No test here starts an engine: each board is a netlist
written here, its parts' facts are the fixtures' (tests/boards/library/facts), and the CLI's thermal_board
is run only where it stops before kicad-cli.

The numbers are read from these documents:
- TLV62569 datasheet SLVSDG1, section 6, page 3: the DBV pins, EN 1, GND 2, SW 3, VIN 4, FB 5
  (tests/boards/library/facts/ti-tlv62569.json, family regulator.switching, no thermal figure).
- TLV755P datasheet SBVS320D, section 5.1, page 4: junction 150 C at the most; section 5.4, page 5:
  RthetaJA 231.1 C/W (tests/boards/library/facts/ti-tlv755p.json).
- CSD17313Q2 datasheet SLPS260, page 1: gate 3, drain 1, 2, 5, 6 and 8, source 4 and 7.
"""

from __future__ import annotations

import importlib.machinery
import json
import shutil
import sys
import types
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
CLI = ROOT / "tools" / "workcenter"
FACTS = ROOT / "tests" / "boards" / "library" / "facts"
sys.path.insert(0, str(ROOT / "tools"))
import guide  # noqa: E402
import ratings  # noqa: E402
import thermal  # noqa: E402

# The documents this file cites, by their ids in rules/references/index.json (`workcenter references rules`).
CITES = {
    "ti-slvsdg1": "section 6, page 3",
    "ti-sbvs320": "sections 5.1 and 5.4, pages 4 and 5",
    "ti-slps260": "page 1",
}

FACTS_LIST = ratings.read_facts(FACTS)


def entry(number: str) -> ratings.Facts:
    return next(f for f in FACTS_LIST if f.speaks_of(number, "", "") >= 2)


BUCK = entry("TLV62569DBVR")
LDO = entry("TLV75533PDBVR")
LOGIC = entry("TCA9534PWR")
FET = entry("CSD17313Q2")
CHARGER = entry("BQ21040DBVR")
SWITCH = entry("TPS22917DBVR")
AMPLIFIER = entry("INA180A1IDBVR")
KICAD = frozenset({"Regulator_Switching", "Battery_Management", "Device", "Interface_Expansion"})


class Board:
    """A netlist written part by part: each part its symbol, its value and its pins' nets and names."""

    def __init__(self) -> None:
        self.net = ratings.Netlist({}, {})

    def add(self, ref: str, symbol: str, pins: dict[str, tuple[str, str, str]], value: str = "") -> Board:
        part = ratings.Part(ref, value or ref, "", symbol, True)
        for number, (net, name, kind) in pins.items():
            part.pins[number] = net
            self.net.nets.setdefault(net, []).append(ratings.Node(ref, number, name, kind, False))
        self.net.parts[ref] = part
        return self


def buck_board() -> Board:
    """A TLV62569 from +5V to +3V3, with its inductor, its divider and a pull-up from +3V3: a logic IC
    beside it on +3V3."""
    b = Board()
    b.add("U1", "Regulator_Switching:TLV62569DBV", {
        "1": ("+5V", "EN", "input"), "2": ("GND", "GND", "power_in"), "3": ("SW", "SW", "output"),
        "4": ("+5V", "VIN", "power_in"), "5": ("FB", "FB", "input"),
    })  # fmt: skip
    b.add("L1", "Device:L", {"1": ("SW", "", "passive"), "2": ("+3V3", "", "passive")}, "2.2u")
    b.add("R1", "Device:R", {"1": ("+3V3", "", "passive"), "2": ("FB", "", "passive")}, "100k")
    b.add("R2", "Device:R", {"1": ("FB", "", "passive"), "2": ("GND", "", "passive")}, "22k")
    b.add("R3", "Device:R", {"1": ("+3V3", "", "passive"), "2": ("INT", "", "passive")}, "10k")
    b.add("U2", "Interface_Expansion:TCA9534PW", {
        "8": ("GND", "GND", "power_in"), "13": ("INT", "INT", "open_collector"),
        "16": ("+3V3", "VCC", "power_in"),
    })  # fmt: skip
    return b


def entries_of(board: Board, facts: dict[str, ratings.Facts | None]) -> dict:
    return {ref: (facts[ref].name if facts.get(ref) else "", facts.get(ref)) for ref in board.net.parts}


def test_a_buck_with_no_thermal_figure_is_a_power_part_and_fails_on_1_line_with_its_step():
    """U1's facts say regulator.switching and carry no `thermal`: U1 is a power part, and the board fails
    on 1 line that names U1, why it is one and the step. U2, a logic IC, and the pull-up R3 are not."""
    board = buck_board()
    entries = entries_of(board, {"U1": BUCK, "U2": LOGIC})
    power = thermal.power_parts(board.net, entries, (), {}, KICAD)
    assert power == {"U1": "a regulator: its facts give the family regulator.switching"}
    out = thermal.asked(entries, None, power=power)
    assert out["failures"] == [
        "thermal: U1 (TLV62569DBVR) is a power part (a regulator: its facts give the family "
        "regulator.switching) and is not judged: its facts (ti-tlv62569.json) carry no thermal figure: write "
        "`thermal` into them from the datasheet's thermal table (junction_max, theta_ja and the JEDEC board "
        "of each figure, with the pages), then name it in sim/thermal.json with the deck measure that gives "
        'its watts: "U1": {"mpn": "TLV62569DBVR", "watts": "<deck>.<measure>", "source": "<how the deck '
        'gives its power>"}'
    ]
    assert out["unplanned"] == ["U1"] and out["power"] == power
    assert out["line"].endswith("1 power part by the rule: U1, 0 of them judged")
    do, read = guide.hint("sim", out["failures"][0])
    assert "Then write `thermal` into its facts" in do and read.endswith('"A part\'s temperature"'), (
        do,
        read,
    )


def test_the_same_regulator_with_its_figure_and_its_row_passes_and_with_the_figure_removed_fails():
    """The LDO's facts carry theta_ja: with its row it is judged by judge(), and the board names no power
    failure. The same facts with `thermal` taken out fail, named or not: removing a figure never turns a
    failing board passing."""
    board = buck_board()
    entries = entries_of(board, {"U1": LDO, "U2": LOGIC})
    power = thermal.power_parts(board.net, entries, (), {}, KICAD)
    assert list(power) == ["U1"]
    named = {"U1": "TLV75533PDBVR"}
    assert thermal.asked(entries, named, power=power)["failures"] == []
    bare = ratings.Facts(LDO.where, LDO.kind, {k: v for k, v in LDO.data.items() if k != "thermal"})
    entries["U1"] = ("TLV75533PDBVR", bare)
    for plan in (named, None):
        failures = thermal.asked(entries, plan, power=power)["failures"]
        assert len(failures) == 1 and "carry no thermal figure" in failures[0], failures
    # Its row taken out of sim/thermal.json, the figure kept: it fails too, with the row to write.
    entries["U1"] = ("TLV75533PDBVR", LDO)
    failures = thermal.asked(entries, {}, power=power)["failures"]
    assert len(failures) == 1 and failures[0].startswith(
        "thermal: U1 (TLV75533PDBVR) is a power part (a regulator: its facts give the family "
        "regulator.linear) and is not judged: its facts (ti-tlv755p.json) carry junction_max 150 C and "
        "theta_ja 231.1 C/W"
    ), failures


def test_a_charger_with_no_facts_is_a_power_part_by_its_library_and_by_its_pins_with_facts():
    """A BQ21040 with no facts entry: KiCad's Battery_Management library draws it, so it is a power part,
    and its line asks for its facts. With its facts it is one by its pin OUT, regulated, on a rail a
    connector takes current from: the facts call it `linear`, and that does not take it out."""
    b = Board()
    b.add("U1", "Battery_Management:BQ21040DBV", {
        "1": ("TS", "TS", "input"), "2": ("+BATT", "OUT", "power_out"), "3": ("CHG", "CHG", "open_collector"),
        "4": ("ISET", "ISET", "input"), "5": ("GND", "GND", "power_in"), "6": ("VBUS", "VIN", "power_in"),
    })  # fmt: skip
    b.add("J1", "Connector_Generic:Conn_01x02", {"1": ("+BATT", "", "passive"), "2": ("GND", "", "passive")})
    b.add("C1", "Device:C", {"1": ("+BATT", "", "passive"), "2": ("GND", "", "passive")})
    entries = entries_of(b, {})
    power = thermal.power_parts(b.net, entries, (), {}, KICAD)
    assert power == {
        "U1": "a battery charger or its protection: its symbol Battery_Management:BQ21040DBV is of KiCad's "
        "Battery_Management library, and it has no facts entry"
    }
    failures = thermal.asked(entries, None, power=power)["failures"]
    assert failures[0].startswith("thermal: U1 (no part number) is a power part (a battery charger") and (
        "write its facts from its datasheet (the ratings skill) with `thermal`" in failures[0]
    )
    entries["U1"] = ("BQ21040DBVR", CHARGER)
    power = thermal.power_parts(b.net, entries, (), {}, KICAD)
    assert power["U1"] == (
        "it holds a rail other parts take current from: its facts call pin OUT regulated, and +BATT "
        "carries J1"
    )


def test_a_part_of_the_project_s_own_library_with_no_facts_cannot_escape_by_having_none():
    """The same charger drawn by a project's own symbol (OBD:BQ24210, as obd-solar-round4 draws it) and no
    facts: the rule cannot tell it is no charger, so it is a power part. An IC of a KiCad library with no
    facts (the logic IC) is not."""
    b = Board()
    b.add("U3", "OBD:BQ24210", {"1": ("VBUS", "VBUS", "power_in"), "5": ("+BATT", "BAT", "power_out")})
    b.add("U2", "Interface_Expansion:TCA9534PW", {"16": ("+3V3", "VCC", "power_in")})
    power = thermal.power_parts(b.net, entries_of(b, {}), (), {}, KICAD)
    assert list(power) == ["U3"] and "of no KiCad library" in power["U3"]
    # Not knowing KiCad's libraries (no KiCad here), the gate asks about no such part.
    assert thermal.power_parts(b.net, entries_of(b, {}), (), {}, None) == {}


def test_transistors_and_diodes_in_a_supply_path_are_power_parts_and_a_level_shifter_and_an_led_are_not():
    """2 CSD17313Q2 in a cell's return path (BATT- to GND through their common drains) and a Schottky
    from VIN to +5V are power parts. A BSS138 between 2 pulled-up lines and an LED behind its resistor
    are not: a resistor stands between each and every supply."""
    b = Board()
    fet = {"3": ("G", "G", "input"), "1": ("MID", "D", "passive"), "4": ("BATT-", "S", "passive")}
    b.add("Q1", "Transistor_FET:CSD17313Q2", fet)
    b.add("Q2", "Transistor_FET:CSD17313Q2", {
        "3": ("G", "G", "input"), "1": ("MID", "D", "passive"), "4": ("GND", "S", "passive"),
    })  # fmt: skip
    b.add(
        "J1", "Connector_Generic:Conn_01x02", {"1": ("+BATT", "", "passive"), "2": ("BATT-", "", "passive")}
    )
    b.add("D1", "Device:D_Schottky", {"1": ("+5V", "K", "passive"), "2": ("VIN", "A", "passive")})
    b.add("J2", "Connector_Generic:Conn_01x02", {"1": ("VIN", "", "passive"), "2": ("GND", "", "passive")})
    b.add("Q3", "Transistor_FET:BSS138", {
        "1": ("+3V3", "G", "input"), "2": ("SDA_A", "S", "passive"), "3": ("SDA_B", "D", "passive"),
    })  # fmt: skip
    b.add("R1", "Device:R", {"1": ("+3V3", "", "passive"), "2": ("SDA_A", "", "passive")}, "10k")
    b.add("R2", "Device:R", {"1": ("+5V", "", "passive"), "2": ("SDA_B", "", "passive")}, "10k")
    b.add("R3", "Device:R", {"1": ("+3V3", "", "passive"), "2": ("LED_A", "", "passive")}, "1k")
    b.add("D2", "Device:LED", {"1": ("GND", "K", "passive"), "2": ("LED_A", "A", "passive")})
    b.add("D3", "Device:D", {"1": ("GND", "K", "passive"), "2": ("LED_A", "A", "passive")})
    entries = entries_of(b, {"Q1": FET, "Q2": FET})
    power = thermal.power_parts(b.net, entries, (), {}, KICAD)
    assert sorted(power) == ["D1", "Q1", "Q2"], power
    assert power["Q1"].startswith("a transistor in a supply or load path: its ends reach ")
    assert (
        power["D1"] == "a diode in a supply or load path: its ends reach +5V and VIN with no resistor between"
    )


def test_a_load_switch_is_a_power_part_by_its_output_on_a_rail_and_an_amplifier_s_output_is_not():
    """TPS22917 (facts: linear, VOUT an output of 2 A) feeds the logic IC's VCC: it passes a supply, so it
    is a power part. The INA180's OUT, an output too, drives an input: it is not."""
    b = Board()
    b.add("U1", "Power_Management:TPS22917DBV", {
        "1": ("+3V3", "VIN", "power_in"), "2": ("GND", "GND", "power_in"), "3": ("ON", "ON", "input"),
        "6": ("+3V3_SW", "VOUT", "power_out"),
    })  # fmt: skip
    b.add("U2", "Interface_Expansion:TCA9534PW", {
        "8": ("GND", "GND", "power_in"), "16": ("+3V3_SW", "VCC", "power_in"), "1": ("SENSE", "A0", "input"),
    })  # fmt: skip
    b.add("U3", "Amplifier_Current:INA180A1", {
        "1": ("SENSE", "OUT", "output"), "2": ("GND", "GND", "power_in"), "5": ("+3V3", "VS", "power_in"),
    })  # fmt: skip
    entries = entries_of(b, {"U1": SWITCH, "U2": LOGIC, "U3": AMPLIFIER})
    power = thermal.power_parts(b.net, entries, (), {}, KICAD)
    assert power == {
        "U1": "it passes a supply to other parts: its facts call pin VOUT an output, and +3V3_SW feeds the "
        "supply pins of U2"
    }


def test_a_part_ratings_json_states_heat_for_is_a_power_part():
    """The logic IC is none by its facts; ratings.json states 0.2 W of heat on its pad 8: it is one."""
    board = buck_board()
    entries = entries_of(board, {"U1": BUCK, "U2": LOGIC})
    power = thermal.power_parts(board.net, entries, (), {"U2.8": 0.2}, KICAD)
    assert power["U2"] == "ratings.json states its heat, 0.2 W"


def load_cli() -> types.ModuleType:
    loader = importlib.machinery.SourceFileLoader("workcenter_cli_thermal_power", str(CLI))
    module = types.ModuleType("workcenter_cli_thermal_power")
    module.__file__ = str(CLI)
    sys.modules[module.__name__] = module
    loader.exec_module(module)
    return module


def test_facts_that_cannot_be_read_fail_the_board_and_do_not_pass_it_as_one_with_no_power_part(tmp_path):
    """A facts file whose `kind` was taken out is refused: which parts are power parts is not known, and
    that is a failure, plain or strict, never a board with none."""
    cli = load_cli()
    project = tmp_path / "board"
    (project / "library" / "facts").mkdir(parents=True)
    shutil.copy(FACTS / "ti-tlv62569.json", project / "library" / "facts")
    raw = json.loads((project / "library" / "facts" / "ti-tlv62569.json").read_text(encoding="utf-8"))
    raw.pop("kind")
    (project / "library" / "facts" / "ti-tlv62569.json").write_text(json.dumps(raw), encoding="utf-8")
    (project / "board.kicad_pro").write_text("{}", encoding="utf-8")
    board, unjudged = cli.thermal_board(cli.find_project(str(project)), tmp_path / "out", None)
    assert unjudged == []
    assert board["failures"][0].startswith(
        "thermal: which parts of the board are power parts is not known, so none is known to be judged: "
        "library/facts: ti-tlv62569.json: kind:"
    )
    assert guide.hint("sim", board["failures"][0])[0].startswith("Correct the facts the line names")


# ------------------------------------------------------------------ round 5 review (M358)
# The parts below have facts written here, as a designer would write them, on the pins the reviewers'
# attack boards drew; each test names the finding it answers. The rule reads roles, families, kinds and
# symbols, so no number here is read from a datasheet, and none is claimed to be.


def ic_facts(name: str, family: str, pins: list[dict]) -> ratings.Facts:
    return ratings.Facts(f"{name}.json", "ic", {"kind": "ic", "mpn": name, "family": family, "pins": pins})


def pin(number: str, name: str, role: str, **more) -> dict:
    return {"numbers": [number], "name": name, "role": role, **more}


ALL_KICAD = frozenset(
    {
        "Regulator_Linear", "Regulator_Switching", "Battery_Management", "Power_Management", "Driver_Motor",
        "Amplifier_Audio", "Transistor_Array", "Power_Protection", "Diode", "Device", "Connector_Generic",
        "Relay", "Transistor_FET", "Interface_Expansion", "Amplifier_Current", "Motor", "Jumper",
        "Transistor_BJT",
    }
)  # fmt: skip


def drivers_board() -> Board:
    """The attack board `drivers`: a DRV8871 drives a motor header J2 from VM, a TPS22917 switches +5V to
    a header J3, and a B340A Schottky in series from VRAW to VM."""
    b = Board()
    b.add("U1", "Driver_Motor:DRV8871DDA", {
        "1": ("GND", "GND", "power_in"), "5": ("VM", "VM", "power_in"), "6": ("M+", "OUT1", "output"),
        "8": ("M-", "OUT2", "output"), "3": ("IN1", "IN1", "input"),
    })  # fmt: skip
    b.add("J2", "Connector_Generic:Conn_01x02", {"1": ("M+", "", "passive"), "2": ("M-", "", "passive")})
    b.add("U2", "Power_Management:TPS22917DBV", {
        "1": ("+5V", "VIN", "power_in"), "2": ("GND", "GND", "power_in"), "6": ("VLOAD", "VOUT", "power_out"),
    })  # fmt: skip
    b.add("J3", "Connector_Generic:Conn_01x02", {"1": ("VLOAD", "", "passive"), "2": ("GND", "", "passive")})
    b.add("D1", "Device:D_Schottky", {"1": ("VM", "K", "passive"), "2": ("VRAW", "A", "passive")})
    b.add("J1", "Connector_Generic:Conn_01x02", {"1": ("VRAW", "", "passive"), "2": ("GND", "", "passive")})
    return b


DRIVER = ic_facts("DRV8871DDAR", "linear", [
    pin("5", "VM", "supply"), pin("1", "GND", "ground"), pin("3", "IN1", "input"),
    pin("6", "OUT1", "output"), pin("8", "OUT2", "output"),
])  # fmt: skip
LOAD_SWITCH = ic_facts("TPS22917DBVR", "linear", [
    pin("1", "VIN", "supply"), pin("2", "GND", "ground"), pin("6", "VOUT", "output"),
])  # fmt: skip
CLAMP = ratings.Facts(
    "diodes-b340a.json",
    "diode.clamp",
    {"kind": "diode.clamp", "mpn": "B340A-13-F", "diodes": [{"anode": "2", "cathode": "1"}]},
)


def test_a_motor_driver_and_a_load_switch_to_headers_stay_power_parts_with_their_facts_written():
    """Finding: writing facts (kind ic, family linear, OUT1/OUT2 and VOUT `output`) took both out of the
    rule, as no other part's supply pin stands on their outputs. Their outputs reach a header: each is a
    power part. The Schottky in series from VRAW to VM, written as diode.clamp, is still in its path by its
    symbol."""
    b = drivers_board()
    entries = entries_of(b, {"U1": DRIVER, "U2": LOAD_SWITCH, "D1": CLAMP})
    power = thermal.power_parts(b.net, entries, (), {}, ALL_KICAD)
    assert sorted(power) == ["D1", "U1", "U2"], power
    assert power["U1"] == "it drives a load: its facts call pin OUT1 an output, and M+ reaches J2"
    assert power["U2"] == "it drives a load: its facts call pin VOUT an output, and VLOAD reaches J3"
    assert power["D1"].startswith("a diode in a supply or load path: its ends reach ")


def test_an_output_its_facts_give_under_100_ma_to_a_header_is_a_signal_s():
    """The same driver's facts with OUT1 and OUT2 at 8 mA (a fan controller's PWM pins): no load's
    current, so no power part; at 3.6 A it is one."""
    b = drivers_board()
    weak = ic_facts(
        "EMC2305", "digital", [pin("6", "OUT1", "output", amps=0.008), pin("8", "OUT2", "output", amps=0.008)]
    )
    entries = entries_of(b, {"U1": weak, "U2": LOAD_SWITCH})
    assert "U1" not in thermal.power_parts(b.net, entries, (), {}, ALL_KICAD)
    strong = ic_facts("X", "digital", [pin("6", "OUT1", "output", amps=3.6)])
    b.net.parts["U1"].symbol = "MCU_X:X"  # any library: 3.6 A to a header is a load's
    entries = entries_of(b, {"U1": strong, "U2": LOAD_SWITCH})
    assert "U1" in thermal.power_parts(b.net, entries, (), {}, ALL_KICAD | {"MCU_X"})


def test_a_regulator_of_kicad_s_regulator_library_stays_one_whatever_its_facts_call_it():
    """Finding: the TLV755 with its family written `linear` and OUT `output` left the rule. Its symbol is
    of Regulator_Linear: it is a power part whatever its facts say."""
    b = buck_board()
    b.net.parts["U1"].symbol = "Regulator_Linear:TLV75533PDBV"
    plain = ratings.Facts(LDO.where, "ic", {**LDO.data, "family": "linear", "pins": [
        {**p, "role": "output", "swing": ["GND", "IN"]} if p["role"] == "regulated" else p
        for p in LDO.data["pins"]
    ]})  # fmt: skip
    plain.data.pop("thermal", None)
    power = thermal.power_parts(b.net, entries_of(b, {"U1": plain, "U2": LOGIC}), (), {}, KICAD)
    assert power["U1"] == (
        "a linear regulator: its symbol Regulator_Linear:TLV75533PDBV is of KiCad's Regulator_Linear "
        "library, whatever its facts call it"
    )


def test_a_charger_whose_cell_is_behind_a_sense_resistor_is_a_power_part():
    """Finding: an MCP73831 whose VBAT reaches the cell's header J2 through R2, 0.05 ohm, was no power
    part: the shunt hid the cell. The net is followed through the shunt."""
    b = Board()
    b.add("U1", "Battery_Management:MCP73831-2-OT", {
        "3": ("VBAT_IC", "VBAT", "power_out"), "4": ("VBUS", "VDD", "power_in"),
        "2": ("GND", "VSS", "power_in"),
    })  # fmt: skip
    b.add("R2", "Device:R", {"1": ("VBAT_IC", "", "passive"), "2": ("+BATT", "", "passive")}, "0.05")
    b.add("J2", "Connector_Generic:Conn_01x02", {"1": ("+BATT", "", "passive"), "2": ("GND", "", "passive")})
    b.add("C1", "Device:C", {"1": ("VBAT_IC", "", "passive"), "2": ("GND", "", "passive")}, "4.7u")
    charger = ic_facts("MCP73831T-2ACI/OT", "linear", [
        pin("4", "VDD", "supply"), pin("2", "VSS", "ground"),
        pin("3", "VBAT", "regulated", volts=[4.168, 4.232], amps=0.5),
    ])  # fmt: skip
    power = thermal.power_parts(b.net, entries_of(b, {"U1": charger}), (), {}, ALL_KICAD)
    assert power["U1"] == (
        "it holds a rail other parts take current from: its facts call pin VBAT regulated, and VBAT_IC "
        "carries J2 through R2"
    )


def test_a_protector_s_gate_drive_reaches_no_load_through_its_transistors_gates():
    """The BQ29700's COUT and DOUT, outputs by its facts, drive the gates of Q1 and Q2 in the cell's
    return: a current does not pass a transistor from its gate, so the protector is no power part; its
    2 transistors are."""
    b = Board()
    b.add("U4", "Battery_Management:BQ297xy", {
        "1": ("+BATT", "VDD", "power_in"), "2": ("COUT", "COUT", "output"), "3": ("DOUT", "DOUT", "output"),
        "4": ("BATT-", "VSS", "power_in"),
    })  # fmt: skip
    b.add(
        "Q1",
        "Transistor_FET:CSD17313Q2",
        {"3": ("DOUT", "G", "input"), "1": ("MID", "D", "passive"), "4": ("BATT-", "S", "passive")},
    )
    b.add(
        "Q2",
        "Transistor_FET:CSD17313Q2",
        {"3": ("COUT", "G", "input"), "1": ("MID", "D", "passive"), "4": ("GND", "S", "passive")},
    )
    b.add(
        "J1", "Connector_Generic:Conn_01x02", {"1": ("+BATT", "", "passive"), "2": ("BATT-", "", "passive")}
    )
    b.add("J2", "Connector_Generic:Conn_01x02", {"1": ("+BATT", "", "passive"), "2": ("GND", "", "passive")})
    protector = ic_facts("BQ29700DSER", "linear", [
        pin("1", "VDD", "supply"), pin("4", "VSS", "ground"), pin("2", "COUT", "output"),
        pin("3", "DOUT", "output"),
    ])  # fmt: skip
    power = thermal.power_parts(
        b.net, entries_of(b, {"U4": protector, "Q1": FET, "Q2": FET}), (), {}, ALL_KICAD
    )
    assert sorted(power) == ["Q1", "Q2"], power


def test_an_ic_of_a_project_library_with_no_facts_is_asked_for_whatever_its_reference():
    """Finding: the round4 charger renamed CHG3 (no facts, OBD:BQ24210DQC) left the rule, which asked
    only U and IC references. Any part of a library KiCad does not ship is asked for, but a passive or a
    connector by its reference with passive pins alone."""
    b = Board()
    b.add("CHG3", "OBD:BQ24210DQC", {"1": ("VBUS", "VBUS", "power_in"), "5": ("+BATT", "BAT", "power_out")})
    b.add("R5", "OBD:BQ24210DQC", {"1": ("VBUS", "VBUS", "power_in"), "5": ("+BATT", "BAT", "power_out")})
    b.add("J9", "OBD:OBD2_Plug", {"1": ("VBUS", "", "passive"), "2": ("GND", "", "passive")})
    power = thermal.power_parts(b.net, entries_of(b, {}), (), {}, KICAD)
    assert sorted(power) == ["CHG3", "R5"], power


def test_power_parts_of_kicad_s_amplifier_transistor_array_and_protection_libraries():
    """Finding: an LM1875 (Amplifier_Audio) and a ULN2003A (Transistor_Array) with no facts were never
    asked for. They are now; an NCP349 (Power_Protection, a power output pin) is, an ESD array of the
    same library (passive pins alone) is not."""
    b = Board()
    b.add(
        "U1",
        "Amplifier_Audio:LM1875",
        {"1": ("IN", "+", "input"), "4": ("OUT", "~", "output"), "5": ("+24V", "V+", "power_in")},
    )
    b.add(
        "U2",
        "Transistor_Array:ULN2003A",
        {"16": ("COIL", "O1", "open_collector"), "8": ("GND", "GND", "power_in")},
    )
    b.add(
        "U3", "Power_Protection:NCP349MN", {"1": ("VBUS", "IN", "power_in"), "6": ("+5V", "OUT", "power_out")}
    )
    b.add(
        "U4",
        "Power_Protection:NUP2105L",
        {"1": ("CANH", "", "passive"), "2": ("CANL", "", "passive"), "3": ("GND", "", "passive")},
    )
    power = thermal.power_parts(b.net, entries_of(b, {}), (), {}, ALL_KICAD)
    assert sorted(power) == ["U1", "U2", "U3"], power
    assert power["U1"].startswith("an audio power amplifier: its symbol Amplifier_Audio:LM1875")


def test_a_tvs_by_its_series_and_a_relay_s_flyback_are_no_power_parts():
    """Finding (false alarms): Diode:SMAJ28A from VIN to GND is a TVS, and a 1N4148W across a relay's
    coil a flyback; a Schottky of the same library from VIN to +5V is in its path."""
    b = Board()
    b.add("D1", "Diode:SMAJ28A", {"1": ("VIN", "K", "passive"), "2": ("GND", "A", "passive")})
    b.add("D6", "Diode:1N4148W", {"1": ("+3V3", "K", "passive"), "2": ("COIL", "A", "passive")})
    b.add(
        "K1",
        "Relay:G5V-1",
        {"1": ("+3V3", "", "passive"), "2": ("COIL", "", "passive"), "3": ("NO", "", "passive")},
    )
    b.add(
        "Q1",
        "Transistor_FET:2N7002",
        {"1": ("DRV", "G", "input"), "3": ("COIL", "D", "passive"), "2": ("GND", "S", "passive")},
    )
    b.add("D2", "Diode:B340A", {"1": ("+5V", "K", "passive"), "2": ("VIN", "A", "passive")})
    b.add("J1", "Connector_Generic:Conn_01x02", {"1": ("VIN", "", "passive"), "2": ("GND", "", "passive")})
    power = thermal.power_parts(b.net, entries_of(b, {}), (), {}, ALL_KICAD)
    assert "D1" not in power and "D6" not in power, power
    assert "D2" in power, power


def test_a_fuel_gauge_whose_facts_feed_nothing_is_no_power_part():
    """Finding (false alarm): a BQ27441 of Battery_Management. With facts whose only regulated pin, VDD,
    carries a capacitor, it feeds no load: no power part. With no facts it is one by its library."""
    b = Board()
    b.add("U17", "Battery_Management:BQ27441-G1", {
        "1": ("SDA", "SDA", "bidirectional"), "6": ("+BATT", "BAT", "power_in"),
        "7": ("VDD18", "VDD", "power_out"),
        "9": ("GND", "VSS", "power_in"),
    })  # fmt: skip
    b.add("C1", "Device:C", {"1": ("VDD18", "", "passive"), "2": ("GND", "", "passive")}, "1u")
    gauge = ic_facts("BQ27441DRZR-G1A", "digital", [
        pin("6", "BAT", "supply"), pin("9", "VSS", "ground"), pin("1", "SDA", "open_drain"),
        pin("7", "VDD", "regulated", volts=[1.7, 1.9]),
    ])  # fmt: skip
    assert thermal.power_parts(b.net, entries_of(b, {"U17": gauge}), (), {}, ALL_KICAD) == {}
    assert list(thermal.power_parts(b.net, entries_of(b, {}), (), {}, ALL_KICAD)) == ["U17"]


def test_a_linear_regulator_s_row_under_its_drop_times_its_stated_load_fails():
    """Finding (pre-existing): a row's watts named `ldo.p_q`, 0.2 mW, held the hot LDO at 30 C. The
    floor (5.25 V, the greatest input, less 3.2505 V, the least its facts give OUT) x 0.1 A stated on J2.1
    = 0.1999 W fails it; the deck's p_u1, 0.68 W, passes."""
    b = Board()
    b.add("U1", "Regulator_Linear:TLV75533PDBV", {
        "1": ("+5V", "IN", "power_in"), "2": ("GND", "GND", "power_in"), "5": ("+3V3", "OUT", "power_out"),
    })  # fmt: skip
    b.add("J2", "Connector_Generic:Conn_01x02", {"1": ("+3V3", "", "passive"), "2": ("GND", "", "passive")})
    b.add("C1", "Device:C", {"1": ("+3V3", "", "passive"), "2": ("GND", "", "passive")}, "1u")
    entries = entries_of(b, {"U1": LDO})
    floor, unworked = thermal.floors(b.net, entries, {"+5V": (4.75, 5.25)}, {"J2.1": 0.1})
    assert unworked == {} and floor["U1"][0] == pytest.approx((5.25 - 3.2505) * 0.1)
    low = thermal.under_floor("U1", {"worst": {"watts": 0.00021}}, floor["U1"], "ldo.p_q")
    assert low.startswith("thermal: U1: ldo.p_q gives at most 0.00021 W, under the 0.1999 W it dissipates")
    assert thermal.under_floor("U1", {"worst": {"watts": 0.68}}, floor["U1"], "ldo.p_u1") is None


def test_a_power_part_judge_leaves_not_judged_fails_and_a_nominal_run_stays_a_warning():
    """Finding: a power part whose facts carry `thermal` with no theta_ja, and a row, counted as judged;
    judge() left it not judged, and the plain gate was GREEN. Now its not judged line fails; one left out
    by --nominal alone stays a warning, and a part judge() held is not touched."""
    cli = load_cli()
    no_ja = "thermal: U3 (BQ24210DQCR) not judged: its facts give theta_jc, and no theta_ja: write theta_ja"
    nominal = (
        "thermal: U5 (TLV75533PDRVR) not judged at the corners of sim/corners.json: they were not run "
        "(--nominal)"
    )
    warned = [no_ja, nominal, "frequency plan: something else"]
    parts = {"U5": {"held": None}, "U2": {"held": True}}
    power = {"U2": "a regulator", "U3": "a charger", "U5": "a regulator"}
    assert cli.power_unjudged(power, parts, warned) == [no_ja]


def motor_board() -> Board:
    """A 3 A motor M1 from +5V to MOT- on the board, switched by Q2 from MOT- to GND, Q2's gate held up
    from +5V through R2, 10k: the board `c_motorj` of the second review, as a netlist."""
    b = Board()
    b.add("J1", "Connector_Generic:Conn_01x02", {"1": ("+5V", "", "passive"), "2": ("GND", "", "passive")})
    b.add("M1", "Motor:Motor_DC", {"1": ("+5V", "+", "passive"), "2": ("MOT-", "-", "passive")})
    b.add("R2", "Device:R", {"1": ("+5V", "", "passive"), "2": ("GATE", "", "passive")}, "10k")
    return b


def test_a_transistor_with_no_facts_whose_gate_or_base_goes_through_a_resistor_is_in_its_path():
    """Second review, finding 1: power_parts gave _ends_of the whole board's pin names, so a gate pin
    was never dropped, and a gate behind 10k reached no supply: an AO3400A with no facts switching a
    header's motor, and a BJT whose base an MCU pin drives through 1k, were no power parts."""
    b = motor_board()
    b.add("J2", "Connector_Generic:Conn_01x02", {"1": ("+5V", "", "passive"), "2": ("MOT-", "", "passive")})
    b.add("Q2", "Transistor_FET:AO3400A", {
        "1": ("GATE", "G", "input"), "2": ("GND", "S", "passive"), "3": ("MOT-", "D", "passive"),
    })  # fmt: skip
    b.add("R3", "Device:R", {"1": ("IO5", "", "passive"), "2": ("BASE", "", "passive")}, "1k")
    b.add("Q3", "Transistor_BJT:MMBT3904", {
        "1": ("BASE", "B", "input"), "2": ("GND", "E", "passive"), "3": ("MOT-", "C", "passive"),
    })  # fmt: skip
    power = thermal.power_parts(b.net, entries_of(b, {}), (), {}, ALL_KICAD)
    assert power["Q2"].startswith("a transistor in a supply or load path: its ends reach GND and MOT-"), power
    assert power["Q3"].startswith("a transistor in a supply or load path"), power


def test_a_transistor_that_switches_a_load_on_the_board_is_in_its_path_and_its_flyback_is_not():
    """Second review, finding 4: only a connector made a load's end a supply, so a CSD17313Q2 with its
    facts switching a motor drawn on the board was no power part. The motor's flyback diode, across the
    winding alone, stays out."""
    b = motor_board()
    b.add("Q2", "Device:Q_NMOS", {
        "1": ("MOT-", "D", "passive"), "3": ("GATE", "G", "input"), "4": ("GND", "S", "passive"),
    })  # fmt: skip
    b.add("D1", "Device:D_Schottky", {"1": ("+5V", "K", "passive"), "2": ("MOT-", "A", "passive")})
    power = thermal.power_parts(b.net, entries_of(b, {"Q2": FET}), (), {}, ALL_KICAD)
    assert sorted(power) == ["Q2"], power
    assert power["Q2"].startswith("a transistor in a supply or load path: its ends reach MOT- and GND")


def test_a_relay_s_contacts_across_a_series_diode_do_not_take_it_out():
    """Second review, finding 8: any relay with pins on both of a series diode's nets took the diode
    out as a flyback. A diode whose 2 ends stand on supplies (+5V and a header) is in series; one across
    the coil alone stays a flyback."""
    b = Board()
    b.add("J1", "Connector_Generic:Conn_01x02", {"1": ("+5V", "", "passive"), "2": ("GND", "", "passive")})
    b.add("D2", "Diode:SS34", {"1": ("VSW", "K", "passive"), "2": ("+5V", "A", "passive")})
    b.add("J3", "Connector_Generic:Conn_01x02", {"1": ("VSW", "", "passive"), "2": ("GND", "", "passive")})
    b.add("K1", "Relay:G5V-1", {
        "1": ("+5V", "", "passive"), "2": ("COIL", "", "passive"), "5": ("+5V", "", "passive"),
        "10": ("VSW", "", "passive"),
    })  # fmt: skip
    b.add("D6", "Diode:1N4148W", {"1": ("+5V", "K", "passive"), "2": ("COIL", "A", "passive")})
    power = thermal.power_parts(b.net, entries_of(b, {}), (), {}, ALL_KICAD)
    assert "D2" in power and "D6" not in power, power


def test_a_closed_jumper_or_a_net_tie_in_the_path_does_not_hide_a_series_diode():
    """Second review, finding 6: a supply's current passes a bridged solder jumper and a net tie whole,
    so a Schottky behind either to a header is in its path."""
    for symbol in ("Jumper:SolderJumper_2_Bridged", "Device:NetTie_2"):
        b = Board()
        b.add(
            "J1", "Connector_Generic:Conn_01x02", {"1": ("+5V", "", "passive"), "2": ("GND", "", "passive")}
        )
        b.add("D2", "Diode:SS34", {"1": ("DOUT", "K", "passive"), "2": ("+5V", "A", "passive")})
        b.add("JP1", symbol, {"1": ("DOUT", "", "passive"), "2": ("LOAD5", "", "passive")})
        b.add(
            "J3", "Connector_Generic:Conn_01x02", {"1": ("LOAD5", "", "passive"), "2": ("GND", "", "passive")}
        )
        power = thermal.power_parts(b.net, entries_of(b, {}), (), {}, ALL_KICAD)
        assert "D2" in power, (symbol, power)


def test_a_project_library_schottky_written_as_a_clamp_in_series_is_in_its_path_and_its_tvs_is_not():
    """Second review, finding 7: a Schottky of the project's library whose facts say diode.clamp left
    the rule, as only a KiCad symbol put a clamp in a path. Now a diode its facts name is judged by its
    ends: in series from VBUS to VCHG it is in its path; a clamp of the same library to GND is not."""
    b = Board()
    b.add("J1", "Connector_Generic:Conn_01x02", {"1": ("VBUS", "", "passive"), "2": ("GND", "", "passive")})
    b.add("D4", "OBD:D_Schottky", {"1": ("VCHG", "K", "passive"), "2": ("VBUS", "A", "passive")})
    b.add("J2", "Connector_Generic:Conn_01x02", {"1": ("VCHG", "", "passive"), "2": ("GND", "", "passive")})
    b.add("D9", "OBD:D_Clamp", {"1": ("VBUS", "K", "passive"), "2": ("GND", "A", "passive")})
    power = thermal.power_parts(b.net, entries_of(b, {"D4": CLAMP, "D9": CLAMP}), (), {}, ALL_KICAD)
    assert "D4" in power and "D9" not in power, power


def charger_board(bat: dict) -> tuple[Board, dict]:
    """A project-library charger U3 from VCHG to the cell's connector J3, its BAT pin as `bat` says."""
    b = Board()
    b.add("J1", "Connector_Generic:Conn_01x02", {"1": ("VCHG", "", "passive"), "2": ("GND", "", "passive")})
    b.add("U3", "OBD:BQ24210DQC", {
        "1": ("VCHG", "VBUS", "power_in"), "3": ("GND", "VSS", "power_in"), "10": ("BATT+", "BAT", "passive"),
    })  # fmt: skip
    b.add("J3", "Connector_Generic:Conn_01x02", {"1": ("BATT+", "", "passive"), "2": ("GND", "", "passive")})
    facts = ic_facts("BQ24210DQCR", "linear", [
        pin("1", "VBUS", "supply", amps=0.0012), pin("3", "VSS", "ground"), {"numbers": ["10"], **bat},
    ])  # fmt: skip
    return b, facts


def test_a_project_library_charger_whose_cell_pin_is_called_analog_supply_or_io_stays_a_power_part():
    """Second review, finding 3: one word in a project library's facts, BAT `regulated` written
    `analog`, `supply` or `io`, took the charger out of the rule, and RATINGS still held. A pin with no
    current or 100 mA or more to a cell's connector, with its supply on another rail, keeps it in."""
    for bat in (
        {"name": "BAT", "role": "analog"},
        {"name": "BAT", "role": "supply"},
        {"name": "BAT", "role": "io", "amps": 0.8},
    ):
        b, facts = charger_board(bat)
        power = thermal.power_parts(b.net, entries_of(b, {"U3": facts}), (), {}, ALL_KICAD)
        assert list(power) == ["U3"], (bat, power)
        assert power["U3"].startswith(f"it carries a load's current: its facts call pin BAT {bat['role']}")
    # An io pin its facts give 15 mA is a signal's.
    b, facts = charger_board({"name": "BAT", "role": "io", "amps": 0.015})
    assert thermal.power_parts(b.net, entries_of(b, {"U3": facts}), (), {}, ALL_KICAD) == {}


def test_a_power_ic_of_an_unlisted_kicad_library_is_asked_for_by_its_power_output_or_as_a_shunt():
    """Second review, finding 5: a TPS2500 (Interface_USB) with no facts, its USB pin a power output to a
    header, and a TL431 (Reference_Voltage, passive pins alone) with no facts were never asked for; with
    facts that call USB an output and give no current, the TPS2500 was not either, as Interface_USB is no
    power library. A USB socket's power pin is a connector's, not a supply."""
    b = Board()
    b.add("U2", "Interface_USB:TPS2500DRC", {
        "3": ("+5V", "IN", "power_in"), "5": ("GND", "GND", "power_in"), "9": ("VUSB", "USB", "power_out"),
    })  # fmt: skip
    b.add("J3", "Connector_Generic:Conn_01x02", {"1": ("VUSB", "", "passive"), "2": ("GND", "", "passive")})
    b.add("U4", "Reference_Voltage:TL431DBZ", {
        "1": ("V2V5", "K", "passive"), "2": ("V2V5", "REF", "passive"), "3": ("GND", "A", "passive"),
    })  # fmt: skip
    b.add(
        "J4", "Connector:USB_B_Micro", {"1": ("VBUS", "VBUS", "power_out"), "5": ("GND", "GND", "power_in")}
    )
    b.add("U5", "Interface_Expansion:TCA9534PW", {
        "8": ("GND", "GND", "power_in"), "16": ("VBUS", "VCC", "power_in"),
    })  # fmt: skip
    kicad = ALL_KICAD | {"Interface_USB", "Reference_Voltage", "Connector"}
    power = thermal.power_parts(b.net, entries_of(b, {}), (), {}, kicad)
    assert sorted(power) == ["U2", "U4"], power
    assert power["U2"].startswith("it passes a supply: its symbol Interface_USB:TPS2500DRC draws pin 9")
    facts = ic_facts("TPS2500DRCR", "linear", [
        pin("3", "IN", "supply", amps=0.001), pin("5", "GND", "ground"), pin("9", "USB", "output"),
    ])  # fmt: skip
    power = thermal.power_parts(b.net, entries_of(b, {"U2": facts}), (), {}, kicad)
    assert power["U2"] == "it drives a load: its facts call pin USB an output, and VUSB reaches J3", power


def test_a_regulator_s_least_heat_is_worked_at_its_greatest_input_and_one_it_cannot_work_fails():
    """Second review, finding 2: the floor was worked at the least input, and with no load stated it was
    none, so a row at a mild input or a measure of nothing held. Now it is (the greatest input less the
    least output) x the load; with no load, a charger with no charge current stated and a switcher with
    no efficiency in its facts, it cannot be worked, and the gate fails the row as not judged."""
    b = Board()
    b.add("U1", "Regulator_Linear:TLV75533PDBV", {
        "1": ("+5V", "IN", "power_in"), "2": ("GND", "GND", "power_in"), "5": ("+3V3", "OUT", "power_out"),
    })  # fmt: skip
    b.add("J2", "Connector_Generic:Conn_01x02", {"1": ("+3V3", "", "passive"), "2": ("GND", "", "passive")})
    entries = entries_of(b, {"U1": LDO})
    floor, unworked = thermal.floors(b.net, entries, {"+5V": (4.0, 5.5)}, {"J2.1": 0.2})
    assert floor["U1"][0] == pytest.approx((5.5 - 3.2505) * 0.2) and unworked == {}
    floor, unworked = thermal.floors(b.net, entries, {"+5V": (4.0, 5.5)}, {})
    assert floor == {} and unworked == {
        "U1": "its least heat needs its load, and ratings.json states none on +3V3"
    }
    line = thermal.unworked_line("U1", unworked["U1"], "ldo.p_q")
    assert line.startswith("thermal: U1: not judged: ldo.p_q cannot be held to the least heat U1 gives")
    # A charger: the drop at the charge current ratings.json states on its BAT pin, not the cell's loads.
    b, facts = charger_board(
        {"name": "BAT", "role": "regulated", "volts": [4.16, 4.23], "amps": 0.8, "from": "VBUS"}
    )
    entries = entries_of(b, {"U3": facts})
    floor, unworked = thermal.floors(b.net, entries, {"VCHG": (4.75, 5.5)}, {"J3.1": 1.0})
    assert floor == {} and unworked["U3"].startswith("its least heat needs its charge current")
    floor, unworked = thermal.floors(b.net, entries, {"VCHG": (4.75, 5.5)}, {"U3.10": 0.5})
    assert floor["U3"][0] == pytest.approx((5.5 - 4.16) * 0.5) and unworked == {}
    # A switcher: (1 - its efficiency) x the power its output gives, or not judged with none.
    board = buck_board()
    entries = entries_of(board, {"U1": BUCK, "U2": LOGIC})
    floor, unworked = thermal.floors(board.net, entries, {"+3V3": (3.2, 3.4)}, {"R3.2": 0.5})
    assert floor == {} and unworked["U1"].startswith("its least heat needs its efficiency")
    term = {**BUCK.data["switching"], "efficiency": 0.9}
    entries["U1"] = ("TLV62569DBVR", ratings.Facts(BUCK.where, BUCK.kind, {**BUCK.data, "switching": term}))
    floor, unworked = thermal.floors(board.net, entries, {"+3V3": (3.2, 3.4)}, {"U2.16": 0.5})
    assert floor["U1"][0] == pytest.approx(0.1 * 3.2 * 0.5) and unworked == {}


def test_a_row_s_measure_must_be_a_power_the_deck_computes():
    """Second review, finding 2 (a, b): a back-feed current in A and a constant were taken as a part's
    watts. A measure is a power when what defines it multiplies a voltage or a current (a drop times a
    worked-out load, as round4's decks write it); `v(in) * 40u` is one, and the floor holds it."""
    deck = "\n".join([
        ".control", "op",
        "let p_u1 = -v(in) * i(vin) - v(out) * i(vu1)", "let p_q = v(in) * 40u", "let p_x = 0.01",
        "let back = i(vcar)", "let pin = v(in) * i(vin)", "let p_net = pin - 0.1",
        "meas tran p_avg avg par('v(sw)*i(l1)')", "let p_dev = @q1[p]",
        ".endc",
    ])  # fmt: skip
    yes = ("p_u1", "pin", "p_net", "p_avg", "p_dev", "p_q", "p_drop")
    deck += "\nmeas tran vb_avg find v(vbata) at=2.5m\nlet p_drop = (vb_avg - 3.3) * 0.134\nlet vin = v(in)"
    assert [m for m in yes if not thermal.computes_power(deck, m)] == []
    assert [m for m in ("p_x", "back", "vin", "missing") if thermal.computes_power(deck, m)] == []
    line = thermal.not_a_power("U3", "charge.back")
    assert line.startswith("thermal: U3: not judged: charge.back is no power the deck computes")
    for said in (line, thermal.unworked_line("U3", "its least heat needs its load", "charge.p_u3")):
        do, _ = guide.hint("sim", said)
        assert do.startswith("The row's measure is not shown to be the part's heat"), (said, do)


def test_a_part_named_for_lack_of_facts_alone_says_facts_can_take_it_out():
    """Second review, finding 9: a part named a power part for its library alone (an EMC2305 of
    Driver_Motor with no facts) is told that facts whose pins pass no supply's current take it out; a
    diode in a path is not."""
    line = thermal.power_line(
        "U3", "EMC2305",
        "a motor driver: its symbol Driver_Motor:EMC2305 is of KiCad's Driver_Motor library, "
        "and it has no facts entry", None, False,
    )  # fmt: skip
    assert line.endswith("take it out of the rule"), line
    line = thermal.power_line(
        "D2", "SS34", "a diode in a supply or load path: its ends reach A and B", None, False
    )
    assert "take it out of the rule" not in line
