"""No 2 parts at 1 address, on 1 chip select or on 1 line: tools/busaddr.py, the ERC gate's part of it.

The judgements run on netlists written here. The addresses are worked out by hand from the datasheets:

    TCA9534   0x20 + 4 A2 + 2 A1 + A0 (SCPS197D, table 2, page 19); PCF8574 the same (SCPS068K, page 14)
    TMP102    0x48, 0x49, 0x4A, 0x4B with ADD0 on ground, V+, SDA, SCL (SBOS397I, table 6-4, page 11)
    INA226    0x40 + 4 A1 + A0, each 0 to 3 for ground, VS, SDA, SCL: A1 on VS and A0 on SCL is 0x47
              (SBOS547C, table 6-2, page 18)
    LSM6DSL   0x6A with SA0 low, 0x6B high (DocID028475 Rev 7, page 38); BQ25895 is fixed at 0x6A
              (SLUSC88C, page 32)
    PCA9685   0x40 + its 6 pins, and 0x70 to every PCA9685 at power-up (data sheet Rev. 4, page 8), the
              address of a TCA9548A with its 3 pins low (SCPS207H, table 7-1, page 15)
    EMC2305   10k at ADDR_SEL is 0101_100, 0x2C (DS20006532A, table 5-1, page 21)

The fixtures go through `workcenter erc`: pass-bus holds, and each fail-bus-<fault> fails on its own line.
"""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

import pytest
from conftest import engine_absent

ROOT = Path(__file__).resolve().parents[1]
CLI = ROOT / "tools" / "workcenter"
BOARDS = ROOT / "tests" / "boards"
sys.path.insert(0, str(ROOT / "tools"))
import busaddr  # noqa: E402
import guide  # noqa: E402
import ratings  # noqa: E402

# The documents this file cites, by their ids in rules/references/index.json (`workcenter references rules`).
CITES = {
    "ti-scps197d": "table 2, page 19",
    "ti-scps068": "section 7.3.3, page 14",
    "ti-sbos397": "table 6-4, page 11",
    "ti-sbos547": "table 6-2, page 18",
    "st-lsm6dsl": "section 6.3.1, page 38",
    "ti-slusc88c": "section 8.4, page 32",
    "nxp-pca9685": "sections 7.1.1 and 7.1.2, pages 7 and 8",
    "ti-scps207": "table 7-1, page 15",
    "microchip-ds20006532": "table 5-1, page 21",
    "nxp-um10204": "section 3.1, page 6, and table 4, page 16",
}

# A symbol's pins, `number name kind`, and its library and Value.
PARTS = {
    "tca9534": ("Interface_Expansion:TCA9534", "TCA9534", "1 A0 input,2 A1 input,3 A2 input,8 GND power_in,"
                "14 SCL input,15 SDA bidirectional,16 VDD power_in"),
    "tmp102": ("Sensor_Temperature:TMP102xxDRL", "TMP102", "1 SCL input,2 GND power_in,4 ADD0 input,"
               "5 V+ power_in,6 SDA bidirectional"),
    "ina226": ("Sensor_Energy:INA226", "INA226", "1 A1 input,2 A0 input,4 SDA bidirectional,5 SCL input,"
               "6 VS power_in,7 GND power_in"),
    "lsm6dsl": ("Sensor_Motion:LSM6DSL", "LSM6DSL", "1 SDO/SA0 bidirectional,12 CS input,13 SCL input,"
                "14 SDA bidirectional,8 VDD power_in,6 GND power_in"),
    "bq25895": ("Battery_Management:BQ25895RTW", "BQ25895", "5 SCL input,6 SDA bidirectional,"
                "17 PGND power_in"),
    "pca9685": ("Driver_LED:PCA9685PW", "PCA9685", "1 A0 input,2 A1 input,3 A2 input,4 A3 input,5 A4 input,"
                "24 A5 input,26 SCL input,27 SDA bidirectional,14 VSS power_in,28 VDD power_in"),
    "mux": ("Interface_Expansion:TCA9548APWR", "TCA9548A", "1 A0 input,2 A1 input,21 A2 input,22 SCL input,"
            "23 SDA bidirectional,4 SD0 bidirectional,5 SC0 output,6 SD1 bidirectional,7 SC1 output,"
            "12 GND power_in,24 VCC power_in"),
    "emc2305": ("Driver_Motor:EMC2305-x-AP", "EMC2305", "1 SMDATA bidirectional,2 SMCLK input,3 VDD power_in,"
                "4 ADDR_SEL input,17 GND power_in"),
    "oled": ("Mine:Screen", "OLED-1", "1 GND power_in,2 VCC power_in,3 SCL input,4 SDA bidirectional"),
    "mcu": ("MCU_RaspberryPi:RP2040", "RP2040", "1 IOVDD power_in,6 GPIO4 bidirectional,"
            "7 GPIO5 bidirectional,8 GPIO6 bidirectional,57 GND power_in"),
    "level": ("Interface:PCA9306", "PCA9306", "1 GND power_in,2 VREF1 power_in,3 SCL1 bidirectional,"
              "4 SDA1 bidirectional,5 SDA2 bidirectional,6 SCL2 bidirectional,7 VREF2 power_in,8 EN input"),
    "flash": ("Memory_Flash:W25Q128JVS", "W25Q128", "1 ~{CS} input,2 DO/IO1 bidirectional,4 GND power_in,"
              "5 DI/IO0 bidirectional,6 CLK input,8 VCC power_in"),
    "adc": ("Analog_ADC:MCP3201", "MCP3201", "5 ~{CS}/SHDN input,6 Dout output,7 CLK input,8 Vdd power_in,"
            "4 Vss power_in"),
    "dac": ("Analog_DAC:DAC1", "DAC1", "2 ~{CS} input,3 SCLK input,4 DIN input,8 GND power_in"),
    "shift": ("74xx:74HC595", "74HC595", "9 Q7S output,14 SER input,11 SRCLK input,8 GND power_in"),
    "ldo": ("Regulator_Linear:TLV75533PDBV", "TLV75533", "1 IN power_in,2 GND power_in,5 OUT power_out"),
    "own-ldo": ("Mine:LDO", "MYLDO", "1 VIN passive,2 GND power_in,5 VOUT passive"),
    "buck": ("Regulator_Switching:TLV62569DBV", "TLV62569", "1 EN input,2 GND power_in,3 SW output,"
             "4 VIN power_in,5 FB input"),
    "boost": ("Regulator_Switching:TPS61023", "TPS61023", "1 FB input,3 VIN power_in,4 GND power_in,"
              "5 SW input,6 VOUT power_out"),
    "gate": ("74xGxx:74LVC1G04", "74LVC1G04", "2 A input,4 Y output,3 GND power_in,5 VCC power_in"),
    "r": ("Device:R", "10k", "1 ~ passive,2 ~ passive"),
    "l": ("Device:L", "2.2u", "1 ~ passive,2 ~ passive"),
    "bead": ("Device:FerriteBead_Small", "600R", "1 ~ passive,2 ~ passive"),
    "fet": ("Transistor_FET:BSS138", "BSS138", "1 G input,2 S passive,3 D passive"),
    "j": ("Connector_Generic:Conn_01x02", "I2C", "1 Pin_1 passive,2 Pin_2 passive"),
}  # fmt: skip


def netlist(*rows: str) -> ratings.Netlist:
    """`U1 tca9534 1=GND 14=SCL value=X symbol=Lib:Name`: a part a row; a pin no row names is open."""
    parts, nets = {}, {}
    for row in rows:
        ref, kind, *wires = row.split()
        symbol, value, pins = PARTS[kind]
        said = dict(w.split("=", 1) for w in wires)
        part = ratings.Part(ref, said.pop("value", value), "", said.pop("symbol", symbol), True)
        named = dict(w.split("=", 1) for w in [said.pop("rename")]) if "rename" in said else {}
        for pin in pins.split(","):
            number, name, sort = pin.strip().split(" ")
            net = said.pop(number, f"unconnected-({ref}-{name}-Pad{number})")
            part.pins[number] = net
            name = "" if name == "~" else named.get(name, name)
            nets.setdefault(net, []).append(ratings.Node(ref, number, name, sort, False))
        assert not said, f"{ref}: no pins {said}"
        parts[ref] = part
    return ratings.Netlist(parts, nets)


def expander(ref: str, a0: str, *more: str, bus: str = "14=SCL 15=SDA") -> str:
    return " ".join([f"{ref} tca9534 1={a0} 2=GND 3=GND 8=GND 16=+3V3 {bus}", *more])


def sensor(ref: str, add0: str, bus: str = "1=SCL 6=SDA") -> str:
    return f"{ref} tmp102 {bus} 2=GND 4={add0} 5=+3V3"


def judge(*rows: str, mpns=None, stated=None, joined=None) -> busaddr.Report:
    return busaddr.judge(netlist(*rows), mpns, stated, joined)


def held(report: busaddr.Report) -> bool:
    return not report.fails and not report.unjudged


PULLS = ("R1 r 1=+3V3 2=SDA", "R2 r 1=+3V3 2=SCL")

# -- I2C: the address of each part as wired -------------------------------------------------------------


def test_2_parts_at_1_address_fail_on_1_line_that_names_each_strap_document_and_a_free_address():
    report = judge(expander("U1", "GND"), expander("U2", "GND"), *PULLS)
    assert len(report.fails) == 1 and not report.unjudged
    line = report.fails[0]
    for word in ("U1 (TCA9534)", "U2 (TCA9534)", "on SDA/SCL", "both answer at 0x20", "A0 on GND",
                 "SCPS197D, section 8.6.1, table 2, page 19", "UM10204, section 3.1, page 6",
                 "U2 can take 0x21"):  # fmt: skip
        assert word in line, line


def test_the_same_2_parts_with_1_address_pin_moved_hold():
    report = judge(expander("U1", "GND"), expander("U2", "+3V3"), *PULLS)
    assert held(report) and report.targets == 2


@pytest.mark.parametrize(
    ("row", "want"),
    [
        (sensor("U1", "GND"), 0x48),
        (sensor("U1", "+3V3"), 0x49),
        (sensor("U1", "SDA"), 0x4A),
        (sensor("U1", "SCL"), 0x4B),
        ("U1 ina226 1=+3V3 2=SCL 4=SDA 5=SCL 6=+3V3 7=GND", 0x47),
        ("U1 lsm6dsl 1=GND 12=+3V3 13=SCL 14=SDA 8=+3V3 6=GND", 0x6A),
        ("U1 lsm6dsl 1=+3V3 12=+3V3 13=SCL 14=SDA 8=+3V3 6=GND", 0x6B),
        ("U1 pca9685 1=+3V3 2=GND 3=GND 4=GND 5=GND 24=+3V3 26=SCL 27=SDA 14=GND 28=+3V3", 0x61),
    ],
)
def test_the_address_is_read_from_the_nets_of_the_address_pins(row, want):
    net = netlist(row, *PULLS)
    board = busaddr.Board(net, {}, busaddr.read_rules())
    can, _ = busaddr.wired(board, "U1", board.entry["U1"], (board.line.of("SDA"), board.line.of("SCL")))
    assert can == {want}


@pytest.mark.parametrize(("ohms", "want"), [("10k", {0x2C}), ("33k", {0x4D}), ("12k", None)])
def test_a_pull_ups_value_sets_the_address_where_the_datasheet_says_so(ohms, want):
    """12k is in no row of the table at its 5 %: every address stays possible."""
    net = netlist("U1 emc2305 1=SDA 2=SCL 3=+3V3 4=SEL 17=GND", f"R3 r 1=+3V3 2=SEL value={ohms}", *PULLS)
    board = busaddr.Board(net, {}, busaddr.read_rules())
    can, _ = busaddr.wired(board, "U1", board.entry["U1"], ("SDA", "SCL"))
    assert can == (want or {0x2E, 0x2F, 0x2C, 0x2D, 0x4C, 0x4D})


def test_a_strap_through_a_resistor_holds_as_a_wire_does():
    report = judge(expander("U1", "STRAP"), expander("U2", "+3V3"), "R9 r 1=+3V3 2=STRAP", *PULLS)
    assert "both answer at 0x21" in report.fails[0]


def test_a_charger_and_a_motion_sensor_of_2_makers_collide_at_0x6a():
    imu = "U1 lsm6dsl 1={} 12=+3V3 13=SCL 14=SDA 8=+3V3 6=GND"
    charger = "U2 bq25895 5=SCL 6=SDA 17=GND"
    report = judge(imu.format("GND"), charger, *PULLS)
    assert "both answer at 0x6A" in report.fails[0] and "U1 can take 0x6B" in report.fails[0]
    assert held(judge(imu.format("+3V3"), charger, *PULLS))


@pytest.mark.parametrize("strap", ["unconnected-(U1-A0-Pad1)", "SEL"])
def test_an_open_or_driven_address_pin_is_not_judged_beside_a_part_it_can_meet(strap):
    rows = [expander("U1", strap), expander("U2", "GND"), *PULLS]
    if strap == "SEL":
        rows.append("U9 mcu 1=+3V3 6=SDA 7=SCL 8=SEL 57=GND")
    report = judge(*rows)
    assert not report.fails and len(report.unjudged) == 1
    assert "can both answer at 0x20" in report.unjudged[0]
    assert ("left open" if strap != "SEL" else "which U9 pin 8 can drive") in report.unjudged[0]


def test_an_open_address_pin_beside_a_part_it_can_never_meet_holds():
    assert held(judge(sensor("U1", "NC1"), expander("U2", "GND"), *PULLS))


def test_a_part_in_no_table_is_not_judged_until_the_project_states_it():
    rows = (expander("U1", "GND"), "U2 oled 1=GND 2=+3V3 3=SCL 4=SDA", *PULLS)
    report = judge(*rows)
    assert not report.fails and len(report.unjudged) == 1
    assert "U2 (OLED-1) on SDA/SCL beside U1" in report.unjudged[0] and "pins.json" in report.unjudged[0]
    assert held(judge(*rows, stated={"U2": [0x3C]}))
    assert "both answer at 0x20" in judge(*rows, stated={"U2": [0x20]}).fails[0]


def test_a_connector_beside_a_target_is_not_judged_until_the_project_says_what_is_behind_it():
    rows = (expander("U1", "GND"), "J2 j 1=SDA 2=SCL", *PULLS)
    assert "J2 (I2C) on SDA/SCL beside U1" in judge(*rows).unjudged[0]
    assert held(judge(*rows, stated={"J2": []}))
    assert "both answer at 0x20" in judge(*rows, stated={"J2": [0x20, 0x21]}).fails[0]


def test_1_target_with_its_controller_alone_asks_for_nothing():
    assert held(judge("U2 oled 1=GND 2=+3V3 3=SCL 4=SDA", "U9 mcu 1=+3V3 6=SDA 7=SCL 57=GND", *PULLS))


def test_a_reserved_address_fails_and_stands_where_the_project_states_it():
    rows = ("U1 pca9685 1=GND 2=GND 3=GND 4=+3V3 5=+3V3 24=+3V3 26=SCL 27=SDA 14=GND 28=+3V3", *PULLS)
    line = judge(*rows).fails[0]
    assert "answers at 0x78" in line and "UM10204, section 3.1.12, table 4, page 16" in line
    assert held(judge(*rows, stated={"U1": [0x78]}))


def test_a_broadcast_address_meets_a_switch_and_not_another_of_its_kind():
    led = "{} pca9685 1={} 2=GND 3=GND 4=GND 5=GND 24=GND 26=SCL 27=SDA 14=GND 28=+3V3"
    mux = "U3 mux 1=GND 2=GND 21=GND 22=SCL 23=SDA 12=GND 24=+3V3"
    report = judge(led.format("U1", "GND"), mux, *PULLS)
    assert len(report.fails) == 1 and "its LED All Call address, on at power-up" in report.fails[0]
    assert held(judge(led.format("U1", "GND"), led.format("U2", "+3V3"), *PULLS))
    own = "U1 pca9685 1=GND 2=GND 3=GND 4=GND 5=+3V3 24=+3V3 26=SCL 27=SDA 14=GND 28=+3V3"
    assert "is wired to 0x70" in judge(own, *PULLS).fails[0]


def test_a_ground_pin_with_a_subscript_is_no_select():
    """KiCad's BQ27441 names its ground V_{SS}: read as V and SS, it was a part in SPI mode."""
    gauge = "{} bq25895 value=BQ27441 symbol=Mine:BQ27441-G1 rename=PGND=V_{{SS}} 5=SCL 6=SDA 17=GND"
    report = judge(gauge.format("U1"), gauge.format("U2"), *PULLS)
    assert "both answer at 0x55" in report.fails[0] and report.targets == 2


# -- I2C: what is 1 bus ---------------------------------------------------------------------------------


def test_2_buses_take_the_same_address():
    other = expander("U2", "GND", bus="14=I2C2_SCL 15=I2C2_SDA")
    assert held(
        judge(expander("U1", "GND"), other, *PULLS, "R3 r 1=+3V3 2=I2C2_SDA", "R4 r 1=+3V3 2=I2C2_SCL")
    )


def test_a_bus_goes_on_through_series_resistors_and_not_through_its_pull_ups():
    far = expander("U2", "GND", bus="14=C2 15=D2")
    series = ("R5 r 1=SDA 2=D2 value=33", "R6 r 1=SCL 2=C2 value=33")
    assert "both answer at 0x20" in judge(expander("U1", "GND"), far, *PULLS, *series).fails[0]
    odd = ("R1 r 1=PWR_SENS 2=SDA", "R2 r 1=PWR_SENS 2=SCL")  # a supply no name and no pin tells
    report = judge(expander("U1", "GND"), expander("U2", "+3V3"), *odd)
    assert held(report) and report.targets == 2


@pytest.mark.parametrize(
    "bridge",
    [
        ("U5 level 1=GND 2=+3V3 3=SCL 4=SDA 5=D2 6=C2 7=+5V 8=+5V",),
        ("Q1 fet 1=+3V3 2=SDA 3=SDA_5V", "Q2 fet 1=+3V3 2=SCL 3=SCL_5V"),
        ("U5 level symbol=Mine:Shifter value=X 1=GND 2=+3V3 3=SCL 4=SDA 5=D2 6=C2 7=+5V 8=+5V",),
    ],
)
def test_a_level_translator_does_not_part_a_bus(bridge):
    far = "14=SCL_5V 15=SDA_5V" if bridge[0].startswith("Q") else "14=C2 15=D2"
    report = judge(expander("U1", "GND"), expander("U2", "GND", bus=far), *bridge, *PULLS)
    assert [f for f in report.fails if "both answer at 0x20" in f], report


def test_a_switchs_channels_do_not_meet_each_other_and_meet_the_bus_above():
    mux = "U3 mux 1=GND 2=GND 21=GND 22=SCL 23=SDA 4=D0 5=C0 6=D1 7=C1 12=GND 24=+3V3"
    on0, on1 = expander("U1", "GND", bus="14=C0 15=D0"), expander("U2", "GND", bus="14=C1 15=D1")
    assert held(judge(mux, on0, on1, *PULLS))
    report = judge(mux, on0, expander("U2", "GND"), *PULLS)
    assert len(report.fails) == 1 and "joined by a switch" in report.fails[0]


def test_a_sensor_wired_for_spi_is_on_no_i2c_bus():
    spi = "{} lsm6dsl 1=MISO 12={} 13=SCK 14=MOSI 8=+3V3 6=GND"
    report = judge(spi.format("U1", "CS1"), spi.format("U2", "CS2"))
    assert held(report) and (report.targets, report.devices) == (0, 2)
    assert "share the chip select CS1" in judge(spi.format("U1", "CS1"), spi.format("U2", "CS1")).fails[0]


# -- the 5 ways to fool it ------------------------------------------------------------------------------


def test_a_bus_with_other_names_is_found_by_its_parts_pins():
    names = "14=NET_7 15=NET_8"
    report = judge(expander("U1", "GND", bus=names), expander("U2", "GND", bus=names))
    assert "both answer at 0x20" in report.fails[0] and "NET_8/NET_7" in report.fails[0]


def test_a_ground_with_another_name_is_found_by_its_power_pins():
    rows = [expander(ref, "MASSE").replace("GND", "MASSE") for ref in ("U1", "U2")]
    assert "both answer at 0x20" in judge(*rows, *PULLS).fails[0]


def test_a_symbol_of_another_library_is_read_by_its_value_or_its_order_number():
    mine = expander("U2", "GND", "symbol=Mine:Expander")
    assert "both answer at 0x20" in judge(expander("U1", "GND"), mine, *PULLS).fails[0]
    blank = expander("U2", "GND", "symbol=Mine:Expander", "value=IO")
    assert (
        "both answer at 0x20"
        in judge(expander("U1", "GND"), blank, *PULLS, mpns={"U2": "TCA9534PWR"}).fails[0]
    )
    assert "it is in no entry" in judge(expander("U1", "GND"), blank, *PULLS).unjudged[0]


def test_an_order_for_another_part_than_the_symbol_draws_is_not_judged():
    """TCA9534A is TI's part at another address group: the drawn TCA9534's table does not speak of it."""
    rows = (expander("U1", "GND"), expander("U2", "+3V3"), *PULLS)
    report = judge(*rows, mpns={"U2": "TCA9534APWR"})
    assert "its names speak of 2 parts, TCA9534APWR and TCA9534" in report.unjudged[0]


def test_a_symbol_with_no_sda_pin_is_not_judged():
    row = expander("U2", "GND").replace(" 14=", " rename=SDA=P7 14=")
    assert "its symbol names no SDA pin" in judge(expander("U1", "GND"), row, *PULLS).unjudged[0]


def test_a_part_with_its_2_lines_swapped_is_named_and_not_passed():
    swapped = expander("U2", "GND", bus="14=SDA 15=SCL")
    report = judge(expander("U1", "GND"), swapped, expander("U3", "+3V3"), *PULLS)
    assert [u[:37] for u in report.unjudged] == ["bus address: U2 (TCA9534) has its SDA"], report


def test_a_part_marked_dnp_answers_nowhere_and_one_left_out_of_the_bom_answers():
    def xml(mark: str) -> str:
        parts = "".join(
            f'<comp ref="{r}"><value>BQ25895</value><libsource lib="Battery_Management" part="BQ25895RTW"/>'
            f"{mark if r == 'U2' else ''}</comp>"
            for r in ("U1", "U2")
        )
        nets = "".join(
            f'<net name="{n}">'
            + "".join(f'<node ref="{r}" pin="{p}" pinfunction="{n}" pintype="input"/>' for r in ("U1", "U2"))
            + "</net>"
            for n, p in (("SCL", 5), ("SDA", 6))
        )
        return f"<export><components>{parts}</components><nets>{nets}</nets></export>"

    def fails(mark: str) -> int:
        return len(busaddr.judge(ratings.read_netlist(xml(mark))).fails)

    assert fails("") == 1
    assert fails('<property name="exclude_from_bom"/>') == 1
    assert fails('<property name="dnp"/>') == 0


def test_a_statement_that_lies_about_a_part_of_the_table_fails():
    rows = (expander("U1", "GND"), expander("U2", "GND"), *PULLS)
    for said in ([0x21], []):
        report = judge(*rows, stated={"U2": said})
        assert "it answers at 0x20 as wired" in report.fails[0]
        assert "both answer at 0x20" in report.fails[1], "the wiring is judged, not the statement"


def test_a_statement_settles_only_what_the_wiring_leaves_open():
    rows = (expander("U1", "OPEN"), expander("U2", "GND"), *PULLS)
    assert held(judge(*rows, stated={"U1": [0x21]}))
    assert "it answers at 0x20, 0x21" in judge(*rows, stated={"U1": [0x27]}).fails[0]


@pytest.mark.parametrize(
    ("data", "fault"),
    [
        ("{", "not JSON"),
        ({"devices": {}}, "no other key"),
        ({"parts": {"U9": {"addresses": [], "source": "x"}}}, "no fitted part U9"),
        ({"parts": {"U1": {"addresses": ["0xD4"], "source": "page 3"}}}, "without the read/write bit"),
        ({"parts": {"U1": {"addresses": [32], "source": "page 3"}}}, 'write a 7-bit address as "0x20"'),
        (
            {"parts": {"U1": {"addresses": ["0x20"], "source": "the datasheet"}}},
            "the page the address stands on",
        ),
        ({"parts": {"U1": {"addresses": ["0x20"], "source": " "}}}, "say where this comes from"),
        ({"parts": {"U1": {"addresses": ["0x20"]}}}, "`addresses` and `source` are asked"),
        ({"joined": {"+9V": {"parts": ["U1", "U2"], "source": "x"}}}, "no net of the schematic"),
        ({"joined": {"SDA": {"parts": ["U1"], "source": "x"}}}, "2 fitted parts"),
    ],
)
def test_a_buses_json_that_is_not_as_asked_is_refused_by_its_place(tmp_path, data, fault):
    path = tmp_path / "pins.json"
    text = data if isinstance(data, str) else json.dumps(data)
    path.write_text(f'{{"bus-addresses": {text}}}', encoding="utf-8")
    with pytest.raises(busaddr.Refused, match=r"^pins\.json") as said:
        busaddr.read_stated(path, netlist(expander("U1", "GND"), expander("U2", "GND")))
    assert fault in str(said.value)


def test_a_statement_nothing_needs_fails():
    assert "stands on no I2C bus" in judge("U1 ldo 1=+5V 2=GND 5=+3V3", stated={"U1": []}).fails[0]
    report = judge("U1 ldo 1=+5V 2=GND 5=+3V3", "U2 ldo 1=+5V 2=GND 5=+1V8", joined={"+3V3": {"U1", "U2"}})
    assert "where no 2 of them drive" in report.fails[0]


# -- SPI selects ----------------------------------------------------------------------------------------


def flash(ref: str, select: str, miso: str = "MISO", mosi: str = "MOSI") -> str:
    return f"{ref} flash 1={select} 2={miso} 4=GND 5={mosi} 6=SCK 8=+3V3"


def test_2_spi_parts_on_1_select_fail_and_on_2_hold():
    line = judge(flash("U1", "CS"), flash("U2", "CS")).fails[0]
    assert "U1 (W25Q128) pin 1 and U2 (W25Q128) pin 1 share the chip select CS: both drive MISO" in line
    report = judge(flash("U1", "CS_A"), flash("U2", "CS_B"))
    assert held(report) and report.devices == 2


def test_1_select_through_2_series_resistors_is_1_select():
    rows = ("R1 r 1=CS 2=CS_1 value=33", "R2 r 1=CS 2=CS_2 value=33")
    assert "share the chip select" in judge(flash("U1", "CS_1"), flash("U2", "CS_2"), *rows).fails[0]


def test_a_select_tied_low_beside_another_part_fails():
    assert "the select of U2 is held low" in judge(flash("U1", "CS"), flash("U2", "GND")).fails[0]
    assert held(judge(flash("U1", "CS"), flash("U2", "+3V3"))), "never selected"


def test_parts_read_side_by_side_or_in_a_chain_share_a_select_by_design():
    assert held(judge(flash("U1", "CS", "D0"), flash("U2", "CS", "D1")))
    assert held(judge(flash("U1", "CS", "LINK"), flash("U2", "CS", "MISO", "LINK")))


def test_2_write_only_parts_on_1_select_are_not_judged_until_stated():
    rows = [f"{r} dac 2=CS 3=SCK 4=MOSI 8=GND" for r in ("U1", "U2")]
    assert "both take every write" in judge(*rows).unjudged[0]
    assert held(judge(*rows, joined={"CS": {"U1", "U2"}}))


# -- 2 drivers ------------------------------------------------------------------------------------------


def test_2_outputs_on_1_line_fail_and_a_selected_output_does_not_count():
    line = judge("U1 gate 2=A 4=Y 3=GND 5=+3V3", "U2 gate 2=B 4=Y 3=GND 5=+3V3").fails[0]
    assert "Y is driven by 2 outputs: U1 (74LVC1G04) pin 4, U2 (74LVC1G04) pin 4" in line
    adc = "{} adc 5={} 6=MISO 7=SCK 8=+3V3 4=GND"
    assert held(judge(adc.format("U1", "CS_A"), adc.format("U2", "CS_B")))
    always = judge(
        adc.format("U1", "CS_A"), "U3 shift 9=MISO 14=X 11=SCK 8=GND", "U4 gate 2=A 4=MISO 3=GND 5=+3V3"
    )
    assert "MISO is driven by 2 outputs" in always.fails[0]


@pytest.mark.parametrize("link", ["B1 bead 1=+3V3 2=+3V3_A", "R9 r 1=+3V3 2=+3V3_A value=0"])
def test_2_regulators_joined_by_a_bead_or_a_0_ohm_link_fail(link):
    rows = ("U1 ldo 1=+5V 2=GND 5=+3V3", "U2 ldo 1=+5V 2=GND 5=+3V3_A")
    assert held(judge(*rows))
    report = judge(*rows, link.replace("B1", "FB1"))
    assert "+3V3 and +3V3_A is driven by 2 supplies" in report.fails[0]
    assert held(judge(*rows, link.replace("B1", "FB1"), joined={"+3V3": {"U1", "U2"}}))


def test_2_buck_regulators_joined_past_their_inductors_fail_and_2_boosts_on_1_input_hold():
    buck = "{0} buck 1=+5V 2=GND 3=SW_{0} 4=+5V 5=FB_{0}"
    rows = (buck.format("U1"), buck.format("U2"), "L1 l 1=SW_U1 2=+1V8")
    assert "+1V8 is driven by 2 supplies" in judge(*rows, "L2 l 1=+1V8 2=SW_U2").fails[0]
    assert held(judge(*rows, "L2 l 1=+1V2 2=SW_U2"))
    boost = "{0} boost 1=FB_{0} 3=VBAT 4=GND 5=SW_{0} 6=OUT_{0}"
    assert held(judge(boost.format("U1"), boost.format("U2"), "L1 l 1=VBAT 2=SW_U1", "L2 l 1=VBAT 2=SW_U2"))


def test_2_supplies_whose_symbols_type_no_output_are_not_judged():
    rows = [f"{r} own-ldo 1=+5V 2=GND 5=+3V3" for r in ("U1", "U2")]
    report = judge(*rows)
    assert not report.fails and "+3V3 looks driven by 2 supplies" in report.unjudged[0]


# -- the table ------------------------------------------------------------------------------------------


def test_each_entry_of_the_table_is_whole_and_names_an_indexed_document():
    rules = busaddr.read_rules()
    index = json.loads((ROOT / "rules" / "references" / "index.json").read_text(encoding="utf-8"))
    ids = {d["id"]: d["sha256"] for d in index["documents"] if "sha256" in d}
    for key, doc in rules["documents"].items():
        assert ids[key] == doc["sha256"], key
    for entry in rules["devices"]:
        assert entry["doc"] in rules["documents"] and "page" in entry["where"], entry["name"]
        assert sum(k in entry for k in ("fixed", "pins", "pull_up")) == 1, entry["name"]
        every = busaddr.every_address(entry)
        if "pins" in entry:
            assert len(every) == len(entry["levels"]) ** len(entry["pins"]), "each strapping is an address"
        assert all(0 <= a <= 0x7F for a in every)


def test_each_failure_line_has_its_hint():
    for word in ("address", "select", "driver", "file"):
        do, read = guide.hint("erc", f"bus-addresses: not judged: bus {word}: U1")
        assert "pins.json" in do and "board-gates" in read


# -- the gate, on the fixtures ---------------------------------------------------------------------------

LINES = {
    "pass-bus": "",
    "fail-bus-address": (
        "bus-addresses: bus address: U1 (TCA9534) and U2 (PCF8574) on SDA/SCL both answer at 0x20"
    ),
    "fail-bus-reserved": "bus-addresses: bus address: U3 (PCA9685) on SDA/SCL answers at 0x78",
    "fail-bus-select": "bus-addresses: bus select: U4 (W25Q128JVS) pin 1 and U5 (W25Q128JVS) pin 1 share",
    "fail-bus-supply": (
        "bus-addresses: bus driver: +1V8 is driven by 2 supplies: U6 (TLV62569) pin 3, U7 (TLV62569) pin 3"
    ),
    "fail-bus-unstated": "bus-addresses: not judged: bus address: J2 (I2C) on SDA/SCL beside U1, U2, U3",
}
needs_kicad = [
    pytest.mark.engine,
    pytest.mark.skipif(engine_absent("kicad-cli"), reason="kicad-cli is not installed"),
]


def erc(project: Path, out: Path, *flags: str) -> tuple[int, dict, str]:
    proc = subprocess.run(
        [sys.executable, str(CLI), "erc", str(project), "--out", str(out), "--json", *flags],
        capture_output=True,
        text=True,
        check=False,
        env=os.environ,
    )
    return proc.returncode, json.loads(proc.stdout)[0], proc.stderr


@pytest.mark.parametrize("name", LINES, ids=LINES)
@pytest.mark.parametrize("mark", [pytest.param("", marks=needs_kicad)], ids=["erc"])
def test_each_fixture_holds_or_fails_on_its_own_line(name, mark, tmp_path):
    """This check's own part of the gate. tests/test_pins_group.py holds every line of every check on
    these boards."""
    code, result, err = erc(BOARDS / name, tmp_path, *(["--strict"] if name == "fail-bus-unstated" else []))
    own = result["details"]["bus_addresses"]
    failures = own["failures"]
    # KiCad's own check finds none of the 5: the board passed before this one.
    assert result["details"]["counts"]["error"] == 0, err
    if not LINES[name]:
        assert (code, failures, own["warnings"], own["summary"]) == (0, [], [], "")
        assert (own["addresses"], own["selects"]) == (3, 2)
    else:
        assert code == 1 and len(failures) == 1 and failures[0].startswith(LINES[name]), failures


@pytest.mark.parametrize("mark", [pytest.param("", marks=needs_kicad)], ids=["erc"])
def test_what_is_not_judged_is_a_warning_the_verdict_counts(mark, tmp_path):
    """The line stands among the gate's warnings, which the verdict counts (warning_count)."""
    code, result, _ = erc(BOARDS / "fail-bus-unstated", tmp_path)
    own = result["details"]["bus_addresses"]["warnings"]
    assert code == 0 and len(own) == 1 and own[0].startswith(LINES["fail-bus-unstated"])
    assert own[0] in result["details"]["warnings"] and result["details"]["counts"]["warning"] == 0


@pytest.mark.parametrize("mark", [pytest.param("", marks=needs_kicad)], ids=["erc"])
def test_a_project_that_lowers_kicads_pin_conflicts_still_fails_on_2_supplies(mark, tmp_path):
    """The severity `ignore` in the project file silences KiCad's own check; this one takes none."""
    board = tmp_path / "board"
    shutil.copytree(BOARDS / "fail-bus-supply", board)
    pro = board / "bus.kicad_pro"
    data = json.loads(pro.read_text(encoding="utf-8"))
    data.setdefault("erc", {}).setdefault("rule_severities", {})["pin_to_pin"] = "ignore"
    pro.write_text(json.dumps(data), encoding="utf-8")
    code, result, _ = erc(board, tmp_path / "out")
    assert code == 1 and result["details"]["failures"][0].startswith(LINES["fail-bus-supply"])


@pytest.mark.parametrize("mark", [pytest.param("", marks=needs_kicad)], ids=["erc"])
def test_a_fixture_is_what_its_design_file_writes(mark, tmp_path):
    out = tmp_path / "bus"
    proc = subprocess.run(
        [sys.executable, str(CLI), "design", str(BOARDS / "pass-bus" / "design.py"), "--out", str(out)],
        capture_output=True,
        text=True,
        check=False,
    )
    assert proc.returncode == 0, proc.stdout + proc.stderr
    assert (out / "bus.kicad_sch").read_bytes() == (BOARDS / "pass-bus" / "bus.kicad_sch").read_bytes()
