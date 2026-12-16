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
