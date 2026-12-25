"""tools/signals.py: signals that cross where they must and do not where they must not.

The rules are judged on netlists written here by hand, each the smallest that shows 1 way to get it
wrong or 1 way to hide it. The fixture boards of tests/boards/signals_board.py go through the ERC gate:
`pass-signals` passes with --strict, and each `fail-signals-*` fails on its own fault alone.

The pull-up limits, worked out by hand from UM10204 Rev. 7.0 (table 10, page 43; table 11, page 44;
section 7.1, page 50):

    least   (3.3 - 0.4) / 3 mA = 966.7 ohm; (5 - 0.4) / 3 mA = 1533 ohm; 1.8 x 0.8 / 2 mA = 720 ohm
    most    2 pins of 10 pF in standard mode: 1000 ns / (0.8473 x 20 pF) = 59011 ohm
"""

from __future__ import annotations

import json
import re
import shutil
import subprocess
import sys
from pathlib import Path

import pytest
from conftest import engine

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools"))

import guide  # noqa: E402
import signals  # noqa: E402

BOARDS = ROOT / "tests" / "boards"
CLI = ROOT / "tools" / "workcenter"
# The documents this file cites, by their ids in rules/references/index.json (`workcenter references rules`).
CITES = {
    "nxp-um10204": "Rev. 7.0, table 10, page 43; table 11, page 44; section 7.1, page 50",
    "raspberrypi-rp2040": "section 1.4.3, table 2, page 13",
    "usb-32": "section 6.4.2, page 70",
}
# A part's pins, as (number, name, KiCad's type).
MCU = [("1", "TXD", "output"), ("2", "RXD", "input"), ("3", "SDA", "bidirectional"), ("4", "SCL", "output"),
       ("5", "MOSI", "output"), ("6", "MISO", "input"), ("7", "SCK", "output"), ("8", "PA8", "bidirectional"),
       ("9", "USB_DP", "bidirectional"), ("10", "USB_DM", "bidirectional"), ("11", "OSC_IN", "input"),
       ("12", "OSC_OUT", "output"), ("13", "OSC32_IN", "input"), ("14", "OSC32_OUT", "output")]  # fmt: skip
GPS = [("1", "TXD", "output"), ("2", "RXD", "input")]
RTC = [("5", "SDA", "bidirectional"), ("6", "SCL", "input")]
FLASH = [("1", "~{CS}", "input"), ("2", "DO/IO_{1}", "bidirectional"), ("5", "DI/IO_{0}", "bidirectional"),
         ("6", "CLK", "input")]  # fmt: skip
TWO = [("1", "", "passive"), ("2", "", "passive")]
HEADER = [("1", "Pin_1", "passive"), ("2", "Pin_2", "passive")]
RP = [(str(n + 2), f"GPIO{n}", "bidirectional") for n in range(12)]
USB = [("2", "D-", "bidirectional"), ("3", "D+", "bidirectional")]
RAIL = [("9", "VDD", "power_in")]


def netlist(parts: dict[str, tuple], nets: dict[str, str]) -> str:
    """KiCad's XML netlist: parts as {ref: (value, lib:symbol, pins[, "dnp"])}, nets as {name: "U1.1
    R1.2"}. A pin no net names stands on a net of its own, as KiCad writes an open pin."""
    on = {node for nodes in nets.values() for node in nodes.split()}
    loose = {f"unconnected-({ref}-Pad{x[0]})": f"{ref}.{x[0]}" for ref, p in parts.items() for x in p[2]
             if f"{ref}.{x[0]}" not in on}  # fmt: skip
    nets = {**nets, **loose}
    props = {"dnp": '<property name="dnp"/>', "bom": '<property name="exclude_from_bom"/>'}
    comps = "".join(
        f'<comp ref="{ref}"><value>{p[0]}</value>'
        f'<libsource lib="{p[1].split(":")[0]}" '
        f'part="{p[1].split(":")[1]}"/>{"".join(props[x] for x in p[3:])}</comp>'
        for ref, p in parts.items()
    )
    body = ""
    for name, on in nets.items():
        body += f'<net name="{name}">'
        for node in on.split():
            ref, pin = node.split(".")
            _, called, kind = next(x for x in parts[ref][2] if x[0] == pin)
            body += f'<node ref="{ref}" pin="{pin}" pinfunction="{called}" pintype="{kind}"/>'
        body += "</net>"
    return f"<export><components>{comps}</components><nets>{body}</nets></export>"


def judged(tmp_path, parts, nets, stated=None, texts=(), elsewhere=lambda say: ""):
    if stated is not None:
        (tmp_path / "pins.json").write_text(json.dumps({"swapped-signals": stated}), encoding="utf-8")
    return signals.judge(netlist(parts, nets), list(texts), tmp_path, elsewhere)


def r(value: str = "4.7k", *flags: str) -> tuple:
    return (value, "Device:R", TWO, *flags)


U1 = ("STM32", "MCU_ST:STM32", MCU)
I2C = {"U1": U1, "U2": ("PCF8563", "Timer_RTC:PCF8563T", RTC), "R1": r(), "R2": r()}
I2C_NETS = {"SDA": "U1.3 U2.5 R1.2", "SCL": "U1.4 U2.6 R2.2", "+3V3": "R1.1 R2.1"}


# ---------------------------------------------------------------- UART


def test_tx_on_tx_fails_and_tx_on_rx_holds(tmp_path):
    parts = {"U1": U1, "U2": ("NEO", "RF_GPS:NEO", GPS)}
    right = judged(tmp_path, parts, {"A": "U1.1 U2.2", "B": "U1.2 U2.1"})
    assert (right.fails, right.unjudged, right.judged) == ([], [], 2)
    wrong = judged(tmp_path, parts, {"A": "U1.1 U2.1", "B": "U1.2 U2.2"})
    assert len(wrong.fails) == 2
    assert wrong.fails[0].startswith(
        "UART not crossed: U1.TXD (pin 1) and U2.TXD (pin 1) meet on net A: both drive it and nothing listens"
    )
    assert "U1.RXD (pin 2) and U2.RXD (pin 2) meet on net B: both listen to it" in wrong.fails[1]


@pytest.mark.parametrize("ref", ["D2", "J2", "TP2"])
def test_a_chip_is_judged_whatever_its_reference_says(tmp_path, ref):
    parts = {"U1": U1, ref: ("NEO", "mine:NEO", GPS)}
    assert len(judged(tmp_path, parts, {"A": f"U1.1 {ref}.1", "B": f"U1.2 {ref}.2"}).fails) == 2


@pytest.mark.parametrize("flag", ["dnp", "bom"])
def test_a_part_left_out_of_the_build_is_judged_on_its_pads(tmp_path, flag):
    parts = {"U1": U1, "U2": ("NEO", "RF_GPS:NEO", GPS, flag)}
    assert len(judged(tmp_path, parts, {"A": "U1.1 U2.1", "B": "U1.2 U2.2"}).fails) == 2


@pytest.mark.parametrize(
    ("ref", "between", "far"),
    [
        ("R9", r("33"), "R9.1 R9.2"),
        ("C9", ("1u", "Device:C", TWO), "C9.1 C9.2"),
        ("U9", ("TXS0104E", "Logic_LevelTranslator:TXS0104EPW",
                [("1", "V_{CCA}", "power_in"), ("2", "A1", "bidirectional"), ("13", "B1", "bidirectional")]),
         "U9.2 U9.13"),
        ("U9", ("LVC1G17", "74xGxx:74LVC1G17", [("2", "A", "input"), ("4", "Y", "output")]), "U9.2 U9.4"),
        ("RN9", ("33", "Device:R_Pack02", [("1", "R1.1", "passive"), ("4", "R1.2", "passive")]),
         "RN9.1 RN9.4"),
        ("Q9", ("BSS138", "Transistor_FET:BSS138",
                [("1", "G", "input"), ("2", "S", "passive"), ("3", "D", "passive")]), "Q9.2 Q9.3"),
    ],
    ids=["resistor", "capacitor", "translator", "buffer", "resistor-pack", "transistor"],
)  # fmt: skip
def test_a_crossing_behind_a_part_in_series_is_found(tmp_path, ref, between, far):
    near, other = far.split()
    parts = {"U1": U1, "U2": ("NEO", "RF_GPS:NEO", GPS), ref: between}
    nets = {"A": f"U1.1 {near}", "B": f"U2.1 {other}"}
    if ref == "Q9":
        parts["U3"] = ("x", "a:b", RAIL)
        nets["+3V3"] = "U3.9 Q9.1"
    if between[0] == "TXS0104E":
        nets["+3V3"] = "U9.1"
    (line,) = judged(tmp_path, parts, nets).fails
    assert "meet on net A and B, joined by a series part: both drive it" in line


def test_a_series_part_marked_dnp_joins_nothing(tmp_path):
    parts = {"U1": U1, "U2": ("NEO", "RF_GPS:NEO", GPS), "R9": r("0", "dnp")}
    assert judged(tmp_path, parts, {"A": "U1.1 R9.1", "B": "U2.1 R9.2"}).fails == []


def test_a_can_transceivers_txd_is_an_input_and_goes_to_tx(tmp_path):
    can = [("1", "TXD", "input"), ("4", "RXD", "output"), ("6", "CANL", "bidirectional"),
           ("7", "CANH", "bidirectional")]  # fmt: skip
    parts = {"U1": U1, "U2": ("TJA1051", "Interface_CAN_LIN:TJA1051T", can)}
    assert judged(tmp_path, parts, {"A": "U1.1 U2.1", "B": "U1.2 U2.4"}).fails == []
    assert len(judged(tmp_path, parts, {"A": "U1.1 U2.4", "B": "U1.2 U2.1"}).fails) == 2


def test_an_ethernet_macs_txd0_is_no_uart(tmp_path):
    phy = [("17", "TXD0", "input"), ("16", "TXEN", "input"), ("8", "RXD0", "output")]
    parts = {"U1": U1, "U2": ("LAN8720A", "Interface_Ethernet:LAN8720A", phy)}
    assert judged(tmp_path, parts, {"A": "U1.8 U2.17"}).fails == []


# ---------------------------------------------------------------- SPI


def spi(data_in: str, data_out: str, clock: str = "U1.7") -> dict[str, str]:
    return {"X": f"{data_in} U3.5", "Y": f"{data_out} U3.2", "CK": f"{clock} U3.6", "SEL": "U1.8 U3.1"}


def test_a_memorys_di_goes_to_mosi_and_do_to_miso(tmp_path):
    parts = {"U1": U1, "U3": ("W25Q32", "Memory_Flash:W25Q32JVSS", FLASH)}
    assert judged(tmp_path, parts, spi("U1.5", "U1.6")).fails == []
    wrong = judged(tmp_path, parts, spi("U1.6", "U1.5")).fails
    assert len(wrong) == 2 and all(line.startswith("SPI crossed: ") for line in wrong)
    clocked = judged(tmp_path, parts, {"X": "U1.7 U3.5", "Y": "U1.6 U3.2", "CK": "U1.5 U3.6"}).fails
    assert len(clocked) == 2 and "SCK" in clocked[0]


def test_sdo_is_read_from_the_side_of_its_own_part(tmp_path):
    """A controller's SDO is MOSI and a sensor's SDO is MISO: SDO to SDI holds, SDO to SDO does not."""
    port = [("1", "SPI_SDO", "output"), ("2", "SPI_SDI", "input"), ("3", "SPI_SCK", "output")]
    adc = [("4", "SDI", "input"), ("5", "SDO", "output"), ("6", "SCK", "input"), ("7", "CS", "input")]
    parts = {"U1": ("SOM", "som:SOM", port), "U2": ("BMP280", "Sensor_Pressure:BMP280", adc)}
    clock = {"C": "U1.3 U2.6"}
    assert judged(tmp_path, parts, {"A": "U1.1 U2.4", "B": "U1.2 U2.5", **clock}).fails == []
    assert len(judged(tmp_path, parts, {"A": "U1.1 U2.5", "B": "U1.2 U2.4", **clock}).fails) == 2


def test_a_chain_of_peripherals_and_a_shared_miso_hold(tmp_path):
    adc = [("4", "SDI", "input"), ("5", "SDO", "output"), ("6", "SCK", "input"), ("7", "CS", "input")]
    parts = {"U1": U1, "U2": ("ADC", "Analog_ADC:A", adc), "U3": ("ADC", "Analog_ADC:A", adc)}
    clock = {"CK": "U1.7 U2.6 U3.6"}
    chain = {"A": "U1.5 U2.4", "B": "U2.5 U3.4", "C": "U3.5 U1.6", **clock}
    assert judged(tmp_path, parts, chain).fails == []
    shared = {"A": "U1.5 U2.4 U3.4", "B": "U1.6 U2.5 U3.5", **clock}
    assert judged(tmp_path, parts, shared).fails == []


def test_a_memory_whose_clock_reaches_nothing_fails(tmp_path):
    parts = {"U3": ("W25Q32", "Memory_Flash:W25Q32JVSS", FLASH), "R1": r("10k")}
    nets = {"NC1": "U3.6", "NC2": "U3.2", "NC3": "U3.5", "CS": "U3.1 R1.1", "+3V3": "R1.2"}
    (line,) = judged(tmp_path, parts, nets).fails
    assert line.startswith("SPI with no controller: U3.CLK (pin 6)'s clock is on net NC1")


def test_a_sensors_chip_select_says_whether_its_pins_are_i2c(tmp_path):
    """LSM6DSL's symbol says SCL and SDA. With CS on a line of its own they are SPI's clock and data in."""
    imu = [*RTC, ("12", "CS", "input"), ("1", "SDO/SA0", "bidirectional")]
    parts = {"U1": U1, "U2": ("LSM6DSL", "Sensor_Motion:LSM6DSL", imu), "R1": r(), "R2": r()}
    wired = {"A": "U1.7 U2.6", "B": "U1.5 U2.5", "C": "U1.8 U2.12", "D": "U1.6 U2.1"}
    assert judged(tmp_path, parts, wired).fails == []
    held = {"SDA": "U1.4 U2.5 R1.2", "SCL": "U1.3 U2.6 R2.2", "+3V3": "R1.1 R2.1 U2.12"}
    assert len(judged(tmp_path, parts, held).fails) == 2


# ---------------------------------------------------------------- like to like


def test_sda_on_scl_fails_whatever_the_nets_are_called(tmp_path):
    assert judged(tmp_path, I2C, I2C_NETS).fails == []
    crossed = {"N1": "U1.3 U2.6 R1.2", "N2": "U1.4 U2.5 R2.2", "+3V3": "R1.1 R2.1"}
    fails = judged(tmp_path, I2C, crossed).fails
    assert len(fails) == 2 and all(line.startswith("I2C crossed: ") for line in fails)
    assert "UM10204 Rev. 7.0, section 3.1.1, page 8" in fails[0]


def test_a_net_name_against_the_only_named_pin_fails(tmp_path):
    parts = {"U2": I2C["U2"], "J1": ("BUS", "Connector_Generic:Conn_01x02", HEADER), "R1": r(), "R2": r()}
    nets = {"SDA": "U2.6 J1.1 R1.2", "SCL": "U2.5 J1.2 R2.2", "+3V3": "R1.1 R2.1"}
    fails = judged(tmp_path, parts, nets).fails
    assert len(fails) == 2 and "net SCL says SCL and U2.SDA (pin 5) on it is SDA" in fails[0]


def test_usb_data_lines_go_like_to_like_through_their_resistors(tmp_path):
    parts = {"U1": U1, "J1": ("USB", "Connector:USB_B_Micro", USB), "R1": r("27"), "R2": r("27")}
    right = {"P1": "J1.3 R1.1", "P2": "R1.2 U1.9", "N1": "J1.2 R2.1", "N2": "R2.2 U1.10"}
    assert judged(tmp_path, parts, right).fails == []
    wrong = {"P1": "J1.3 R1.1", "P2": "R1.2 U1.10", "N1": "J1.2 R2.1", "N2": "R2.2 U1.9"}
    fails = judged(tmp_path, parts, wrong).fails
    assert len(fails) == 2 and "table 6-1, page 94" in fails[0]


def test_2_buses_on_1_net_fail(tmp_path):
    parts = {"U1": U1, "U2": I2C["U2"]}
    (line,) = judged(tmp_path, parts, {"A": "U1.5 U2.6"}).fails
    assert line.startswith("2 buses on 1 net: ")


def test_a_pair_with_p_on_n_fails_unless_its_receiver_inverts(tmp_path):
    out = [("3", "OUT-", "output"), ("4", "OUT+", "output")]
    into = [("3", "RI1+", "input"), ("4", "RI1-", "input")]
    parts = {
        "U5": ("a", "Interface:DS90LV011A", out),
        "U6": ("b", "Interface:DS90C402", into),
        "R7": r("100"),
    }
    right = {"P": "U5.4 U6.3 R7.1", "N": "U5.3 U6.4 R7.2"}
    assert judged(tmp_path, parts, right).fails == []
    wrong = {"P": "U5.4 U6.4 R7.1", "N": "U5.3 U6.3 R7.2"}
    (line,) = judged(tmp_path, parts, wrong).fails
    assert line.startswith("pair with P and N exchanged: ")
    stated = {"polarity": {"U6.RI1+": "its datasheet, page 9", "U6.4": "its datasheet, page 9"}}
    found = judged(tmp_path, parts, wrong, stated)
    assert found.fails == [] and len(found.notes) == 1


def test_a_usb3_pair_may_be_inverted_and_its_tx_may_not_meet_an_rx(tmp_path):
    lanes = [("A2", "TX1+", "bidirectional"), ("A3", "TX1-", "bidirectional"),
             ("B11", "RX1+", "bidirectional"), ("B10", "RX1-", "bidirectional")]  # fmt: skip
    mux = [("16", "TX1n", "bidirectional"), ("17", "TX1p", "bidirectional"), ("14", "RX1n", "bidirectional"),
           ("15", "RX1p", "bidirectional")]  # fmt: skip
    parts = {
        "J1": ("C", "Connector:USB_C_Receptacle", lanes),
        "U2": ("HD3SS3220", "Interface_USB:HD3SS3220", mux),
    }
    found = judged(tmp_path, parts, {"P": "J1.A2 U2.16", "N": "J1.A3 U2.17"})
    assert found.fails == [] and "section 6.4.2, page 70" in found.notes[0]
    (line,) = judged(tmp_path, parts, {"P": "J1.A2 U2.15", "N": "J1.A3 U2.14"}).fails
    assert line.startswith("USB SuperSpeed crossed: ") and "table 3-4, page 76" in line


# ---------------------------------------------------------------- what the chip can do


def test_rp2040s_pins_take_their_functions_from_its_datasheet(tmp_path):
    """GPIO0 is UART0 TX, GPIO4 I2C0 SDA, whatever library the symbol is from: the value names the chip."""
    for symbol in ("MCU_RaspberryPi:RP2040", "mine:CHIP"):
        parts = {"U1": ("RP2040", symbol, RP), "U2": ("NEO", "RF_GPS:NEO", GPS)}
        assert judged(tmp_path, parts, {"A": "U1.2 U2.2", "B": "U1.3 U2.1"}).fails == []
        fails = judged(tmp_path, parts, {"A": "U1.2 U2.1", "B": "U1.3 U2.2"}).fails
        assert len(fails) == 2 and "RP2040 Datasheet, section 1.4.3, table 2, page 13" in fails[0]


def test_an_esp32_routes_a_uart_to_any_pin_but_boots_from_its_named_ones(tmp_path):
    esp = [("34", "RXD0/IO3", "bidirectional"), ("35", "TXD0/IO1", "bidirectional"),
           ("8", "IO32", "bidirectional"), ("6", "IO34", "input")]  # fmt: skip
    parts = {"U1": ("ESP32-WROOM-32E", "RF_Module:ESP32-WROOM-32E", esp), "U2": ("NEO", "RF_GPS:NEO", GPS)}
    assert judged(tmp_path, parts, {"A": "U1.8 U2.1"}).fails == []
    assert judged(tmp_path, parts, {"A": "U1.6 U2.1"}).fails == []  # IO34 listens
    assert "is an input alone" in judged(tmp_path, parts, {"A": "U1.6 U2.2"}).fails[0]
    assert len(judged(tmp_path, parts, {"A": "U1.35 U2.1"}).fails) == 1


def test_an_stm32s_alternates_are_read_from_its_symbol(tmp_path):
    pins = [("30", "PB6", "bidirectional"), ("31", "PB7", "bidirectional")]
    text = """(lib_symbols (symbol "MCU_ST:STM32G0" (symbol "STM32G0_1_1"
      (pin bidirectional line (at 0 0 0) (name "PB6" (effects)) (number "30" (effects))
        (alternate "I2C1_SCL" bidirectional line) (alternate "USART1_TX" bidirectional line))
      (pin bidirectional line (at 0 0 0) (name "PB7" (effects)) (number "31" (effects))
        (alternate "I2C1_SDA" bidirectional line)))))"""
    parts = {**I2C, "U1": ("STM32G0", "MCU_ST:STM32G0", pins)}
    right = {"SDA": "U1.31 U2.5 R1.2", "SCL": "U1.30 U2.6 R2.2", "+3V3": "R1.1 R2.1"}
    found = judged(tmp_path, parts, right, texts=[text])
    assert (found.fails, found.unjudged) == ([], [])
    wrong = {"SDA": "U1.30 U2.5 R1.2", "SCL": "U1.31 U2.6 R2.2", "+3V3": "R1.1 R2.1"}
    fails = judged(tmp_path, parts, wrong, texts=[text]).fails
    assert len(fails) == 2 and "its symbol's alternates" in fails[0]


@pytest.mark.parametrize("name", ["PB8", "", "DATA"])
def test_a_pin_nothing_names_is_not_judged(tmp_path, name):
    parts = {"U1": ("CHIP", "mine:CHIP", [("7", name, "bidirectional")]), "U2": ("NEO", "RF_GPS:NEO", GPS)}
    found = judged(tmp_path, parts, {"A": "U1.7 U2.1"})
    assert found.fails == []
    (line,) = found.unjudged
    assert (
        line.startswith("not judged: nothing names the function of U1's (CHIP) pins ")
        and '"as": "RXD"' in line
    )


# ---------------------------------------------------------------- the project's part of pins.json


def test_a_stated_pin_is_judged_and_a_lie_is_refused(tmp_path):
    parts = {"U1": ("RP2040", "MCU_RaspberryPi:RP2040", RP), "U2": I2C["U2"], "R1": r(), "R2": r()}
    nets = {"SDA": "U1.7 U2.5 R1.2", "SCL": "U1.6 U2.6 R2.2", "+3V3": "R1.1 R2.1"}  # GPIO5 is SCL
    assert len(judged(tmp_path, parts, nets).fails) == 2

    def said(pin: str, **say) -> dict:
        return {"pins": {pin: say}}

    with pytest.raises(ValueError, match='state "software": true'):
        judged(tmp_path, parts, nets, said("U1.GPIO5", **{"as": "I2C0_SDA", "from": "main.c"}))
    soft = {"as": "I2C0_SDA", "from": "main.c", "software": True}
    clock = {"as": "I2C0_SCL", "from": "main.c", "software": True}
    both = {"pins": {"U1.GPIO5": soft, "U1.GPIO4": clock}}
    assert judged(tmp_path, parts, nets, both).fails == []
    with pytest.raises(ValueError, match="no statement changes it"):
        judged(tmp_path, parts, nets, said("U2.SDA", **{"as": "SCL", "from": "x", "software": True}))
    with pytest.raises(ValueError, match="names no function"):
        judged(tmp_path, parts, nets, said("U1.GPIO5", **{"as": "GPIO", "from": "x"}))
    with pytest.raises(ValueError, match="no such pin"):
        judged(tmp_path, parts, nets, said("U1.GPIO99", **{"as": "SDA", "from": "x"}))
    with pytest.raises(ValueError, match='"from"'):
        judged(tmp_path, parts, nets, said("U1.GPIO5", **{"as": "SDA"}))
    with pytest.raises(ValueError, match="nothing else"):
        judged(tmp_path, parts, nets, {"pin": {}})


# ---------------------------------------------------------------- pull-ups


def test_each_i2c_line_has_1_pull_up(tmp_path):
    parts = {k: v for k, v in I2C.items() if k != "R2"}
    nets = {"SDA": "U1.3 U2.5 R1.2", "SCL": "U1.4 U2.6", "+3V3": "R1.1"}
    (line,) = judged(tmp_path, parts, nets).fails
    assert line.startswith("I2C pull-ups: net SCL (U1.SCL (pin 4), U2.SCL (pin 6)) has no pull-up resistor")
    unfitted = {**I2C, "R2": r("4.7k", "dnp")}
    (line,) = judged(tmp_path, unfitted, I2C_NETS).fails
    assert "R2 is marked DNP" in line
    more = {**I2C, "R3": r("10k")}
    (line,) = judged(
        tmp_path, more, {**I2C_NETS, "SDA": "U1.3 U2.5 R1.2 R3.2", "+3V3": "R1.1 R2.1 R3.1"}
    ).fails
    assert "net SDA has 2: R1 (4.7k), R3 (10k)" in line


def test_a_resistor_to_ground_is_no_pull_up_and_2_supplies_fail(tmp_path):
    down = {"SDA": "U1.3 U2.5 R1.2", "SCL": "U1.4 U2.6 R2.2", "+3V3": "R1.1", "GND": "R2.1"}
    assert "net SCL" in judged(tmp_path, I2C, down).fails[0]
    split = {"SDA": "U1.3 U2.5 R1.2", "SCL": "U1.4 U2.6 R2.2", "+3V3": "R1.1", "+5V": "R2.1"}
    (line,) = judged(tmp_path, I2C, split).fails
    assert "SDA is pulled to +3V3 and SCL to +5V" in line


@pytest.mark.parametrize(
    ("rail", "value", "says"),
    [
        ("+3V3", "1k", None),
        ("+3V3", "910", "from 967 ohm up"),
        ("+5V", "1.5k", "from 1533 ohm up"),
        ("+1V8", "750", None),
        ("+1V8", "680", "from 720 ohm up"),
        ("+3V3", "56k", None),
        ("+3V3", "62k", "up to 59011 ohm"),
    ],
)
def test_a_pull_up_stands_between_um10204s_least_and_most(tmp_path, rail, value, says):
    parts = {**I2C, "R1": r(value)}
    nets = {"SDA": "U1.3 U2.5 R1.2", "SCL": "U1.4 U2.6 R2.2", rail: "R1.1 R2.1"}
    fails = judged(tmp_path, parts, nets).fails
    assert (fails == []) if says is None else (len(fails) == 1 and says in fails[0])


def test_a_strong_pull_up_to_an_unnamed_voltage_is_not_judged_until_it_is_stated(tmp_path):
    parts = {**I2C, "R1": r("1k")}
    nets = {"SDA": "U1.3 U2.5 R1.2", "SCL": "U1.4 U2.6 R2.2", "VDD": "R1.1 R2.1"}
    found = judged(tmp_path, parts, nets)
    assert found.fails == [] and "says no voltage" in found.unjudged[0]
    (tmp_path / "ratings.json").write_text(json.dumps({"nets": {"VDD": {"volts": [4.75, 5.25]}}}))
    assert "too strong: at 5.25 V" in judged(tmp_path, parts, nets).fails[0]


def test_a_bus_that_leaves_the_board_says_where_its_pull_up_is(tmp_path):
    parts = {"U2": I2C["U2"], "J1": ("BUS", "Connector_Generic:Conn_01x02", HEADER)}
    nets = {"SDA": "U2.5 J1.1", "SCL": "U2.6 J1.2"}
    found = judged(tmp_path, parts, nets)
    assert found.fails == [] and len(found.unjudged) == 2 and "leaves the board at J1" in found.unjudged[0]
    there = {"board": "../motion", "net": "SDA"}
    stated = {"pullups": {"SDA": there, "SCL": {"inside": "U2", "from": "its datasheet, page 4"}}}
    found = judged(tmp_path, parts, nets, stated)
    assert (found.fails, found.unjudged) == ([], [])
    lies = judged(tmp_path, parts, nets, stated, elsewhere=lambda say: "that board has no net SDA").fails
    assert lies == [
        'I2C pull-ups: net SDA: pins.json under "swapped-signals" states ../motion: that board has no net SDA'
    ]


def test_a_pull_up_the_file_states_under_logic_levels_is_not_asked_for_again(tmp_path):
    """1 statement of a pull-up inside a part serves both checks (tools/pinsfile.py)."""
    parts = {"U2": I2C["U2"], "J1": ("BUS", "Connector_Generic:Conn_01x02", HEADER)}
    nets = {"SDA": "U2.5 J1.1", "SCL": "U2.6 J1.2"}
    pull = {"ohms": 4700, "source": "its datasheet, page 4"}
    said = {"logic-levels": {"pulls": {"SDA": {"pin": "U2.5", **pull}, "SCL": {"pin": "U2.6", **pull}}}}
    (tmp_path / "pins.json").write_text(json.dumps(said), encoding="utf-8")
    found = signals.judge(netlist(parts, nets), [], tmp_path)
    assert (found.fails, found.unjudged) == ([], [])
    said["logic-levels"]["pulls"].pop("SCL")
    (tmp_path / "pins.json").write_text(json.dumps(said), encoding="utf-8")
    found = signals.judge(netlist(parts, nets), [], tmp_path)
    assert found.fails == [] and len(found.unjudged) == 1 and "net SCL" in found.unjudged[0]


def test_the_other_boards_pull_up_is_looked_for():
    text = netlist(
        {"R1": r(), "J1": ("x", "Connector:C", HEADER)}, {"SDA": "R1.2 J1.1", "+3V3": "R1.1", "SCL": "J1.2"}
    )
    assert signals.pulled_there(text, "SDA") == ""
    assert "no resistor" in signals.pulled_there(text, "SCL")
    assert "no net" in signals.pulled_there(text, "I2C_SDA")


# ---------------------------------------------------------------- crystals

XTAL = [("1", "1", "passive"), ("2", "2", "passive")]


def crystal(value: str, one: str, two: str) -> tuple[dict, dict]:
    return {"U1": U1, "Y1": (value, "Device:Crystal", XTAL)}, {"A": f"Y1.1 {one}", "B": f"Y1.2 {two}"}


def test_a_crystal_stands_on_the_2_pins_of_its_own_oscillator(tmp_path):
    for value, one, two in (
        ("12MHz", "U1.11", "U1.12"),
        ("12MHz", "U1.12", "U1.11"),
        ("32.768kHz", "U1.13", "U1.14"),
    ):
        assert judged(tmp_path, *crystal(value, one, two)).fails == []
    for value, one, two, says in (
        ("12MHz", "U1.11", "U1.8", "which is no oscillator pin"),
        ("12MHz", "U1.11", "U1.14", "which are 2 oscillators"),
        ("12MHz", "U1.13", "U1.14", "32 kHz oscillator"),
        ("32.768kHz", "U1.11", "U1.12", "main oscillator"),
        ("12MHz", "U1.11", "", "reaches no IC"),
    ):
        (line,) = judged(tmp_path, *crystal(value, one, two)).fails
        assert line.startswith(f"crystal Y1 ({value}): ") and says in line


def test_a_crystals_signal_pin_on_ground_fails(tmp_path):
    four = [("1", "1", "passive"), ("2", "G", "passive"), ("3", "3", "passive"), ("4", "G", "passive")]
    parts = {"U1": U1, "Y1": ("12MHz", "Device:Crystal_GND24", four)}
    assert judged(tmp_path, parts, {"A": "Y1.1 U1.11", "B": "Y1.3 U1.12", "GND": "Y1.2 Y1.4"}).fails == []
    (line,) = judged(tmp_path, parts, {"A": "Y1.1 U1.11", "B": "Y1.2 U1.12", "GND": "Y1.3 Y1.4"}).fails
    assert "its signal pin 3 is on the supply net GND" in line


# ---------------------------------------------------------------- the gate

ALONE = {
    "crystal": ["crystal Y1 (12MHz): "],
    "i2c": ["I2C crossed: ", "I2C crossed: "],
    "pair": ["pair with P and N exchanged: "],
    "pullup-none": ["I2C pull-ups: net I2C_SCL "],
    "pullup-two": ["I2C pull-ups: net I2C_SDA has 2: R4 (4.7k), R6 (10k)"],
    "pullup-weak": ["I2C pull-ups: R4 (100k) from net I2C_SDA to +3V3: too weak"],
    "spi": ["SPI crossed: ", "SPI crossed: "],
    "uart": ["UART not crossed: ", "UART not crossed: "],
    "unstated": ["not judged: nothing names the function of U1's (RP2040) pins GPIO16 on net PIO_D+"],
    "usb": ["USB crossed: ", "USB crossed: "],
}


def erc(project: Path, out: Path, *flags: str) -> tuple[int, dict]:
    proc = subprocess.run(
        [sys.executable, str(CLI), "--json", "erc", str(project), "--out", str(out), *flags],
        capture_output=True,
        text=True,
        check=False,
    )
    assert proc.stdout, proc.stderr
    return proc.returncode, json.loads(proc.stdout)[0]


def kicad(fn):
    marks = engine(pytest.mark.skipif(shutil.which("kicad-cli") is None, reason="kicad-cli is needed"))
    for mark in marks:
        fn = mark(fn)
    return fn


def test_every_fixture_has_its_fault():
    assert sorted(p.name for p in BOARDS.glob("fail-signals-*")) == [
        f"fail-signals-{k}" for k in sorted(ALONE)
    ]


@kicad
def test_the_board_with_every_signal_in_its_place_passes_strict(tmp_path):
    """This check's own part holds with --strict, and a plain run of the gate passes.
    tests/test_pins_group.py holds every line of every check on this board."""
    held = erc(BOARDS / "pass-signals", tmp_path, "--strict")[1]["details"]["signals"]
    # 2 UART lines, 4 of SPI, 2 of I2C, 2 USB pairs, the 2 lines of the LVDS pair, 2 crystals
    assert held["judged"] == 2 + 4 + 2 + 4 + 2 + 2 and held["failures"] == held["warnings"] == []
    assert (held["red"], held["summary"]) == (False, "")
    code, result = erc(BOARDS / "pass-signals", tmp_path)
    assert (code, result["status"]) == (0, "pass")


@kicad
@pytest.mark.parametrize("fault", sorted(ALONE))
def test_each_planted_fault_fails_the_erc_gate_alone(tmp_path, fault):
    code, result = erc(BOARDS / f"fail-signals-{fault}", tmp_path, "--strict")
    assert (code, result["status"]) == (1, "fail")
    assert sum(result["details"]["counts"].values()) == 0
    lines = result["details"]["signals"]["failures"]
    assert len(lines) == len(ALONE[fault])
    for line, says in zip(lines, ALONE[fault], strict=True):
        assert line.startswith(f"swapped-signals: {says}"), line


@kicad
def test_what_nobody_can_judge_is_a_warning_of_a_run_that_is_not_strict(tmp_path):
    code, result = erc(BOARDS / "fail-signals-unstated", tmp_path)
    assert (code, result["status"]) == (0, "pass")
    own = result["details"]["signals"]
    assert len(own["warnings"]) == 1 and result["details"]["failures"] == []


@kicad
def test_the_fixtures_are_what_the_generator_writes(tmp_path):
    for name in ("pass-signals", "fail-signals-uart"):
        out = tmp_path / name
        subprocess.run(
            [sys.executable, str(CLI), "design", str(BOARDS / name / "design.py"), "--out", str(out)],
            check=True,
            capture_output=True,
        )
        for file in ("signals.kicad_sch", "signals.kicad_pro", "pins.json"):
            assert (out / file).read_bytes() == (BOARDS / name / file).read_bytes(), (name, file)


def test_next_answers_each_kind_of_line_with_its_step():
    for line, starts in (
        ("swapped-signals: UART not crossed: x", "Correct the nets"),
        ("swapped-signals: not judged: nothing names", "Read the pin's function"),
        (
            'swapped-signals: pins.json under "swapped-signals": pins: U1.9: the schematic has no such pin',
            "Correct the entry",
        ),
    ):
        do, _ = guide.hint("erc", line)
        assert do.startswith(starts)
        assert all(len(re.findall(r"\S+", s)) <= 20 for s in re.split(r"(?<=[.:])\s", do))
