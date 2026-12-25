"""The check of a firmware's pin map against the schematic (tools/firmwarepins.py, "firmware-pins").

The rules are judged on netlists written in each test, so no engine runs; the fixture boards
(tests/boards/firmware_node.py) go through `workcenter erc` at the end. The numbers are the makers':

    STM32G030F6P (TSSOP20)  DS12991 Rev 6, table 12 (pages 31 to 34): pin 12 PA5, pin 13 PA6, pin 8 PA1,
                            pin 20 PB3 to PB6, pin 1 PB7 and PB8; table 14 (page 36): PB6 USART1_TX on AF0
    RP2040                  table 2 (pages 13, 14): UART1 TX on GPIO4, 8, 20 and 24; ADC on GPIO26 to 29
    ESP32                   table 6-1 note 2 (page 61): GPIO34 to GPIO39 are input-only
"""

from __future__ import annotations

import json
import shutil
import subprocess
import sys
from pathlib import Path

import pytest
from conftest import engine, engine_absent

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools"))

import firmwarepins as fp  # noqa: E402
import guide  # noqa: E402
import ratings  # noqa: E402

CITES = {
    "st-ds12991": "table 12, pages 31 to 34; table 14, page 36",
    "raspberrypi-rp2040": "table 2, pages 13 and 14",
    "espressif-esp32": "table 6-1 note 2, page 61",
}
CLI = ROOT / "tools" / "workcenter"
BOARDS = ROOT / "tests" / "boards"
needs_kicad = engine(pytest.mark.skipif(engine_absent("kicad-cli"), reason="kicad-cli is not installed"))

# symbol -> pin number -> (name, KiCad's electrical type)
STM = {
    "1": "PB7/PB8", "3": "PC15", "4": "VDD", "5": "VSS", "8": "PA1", "9": "PA2", "12": "PA5", "13": "PA6",
    "18": "PA13", "19": "PA14/PA15", "20": "PB3/PB4/PB5/PB6",
}  # fmt: skip
RP = {**{str(n + 2): f"GPIO{n}" for n in range(8)}, "38": "GPIO26/ADC0", "39": "GPIO27/ADC1", "57": "GND"}
WROOM = {"4": "SENSOR_VP", "6": "IO34", "8": "IO32", "9": "IO33", "10": "IO25", "25": "IO0", "26": "IO4",
         "34": "RXD0/IO3", "35": "TXD0/IO1", "27": "IO16", "28": "IO17", "1": "GND"}  # fmt: skip
SYMBOLS = {
    "MCU_ST_STM32G0:STM32G030F6Px": STM,
    "MCU_RaspberryPi:RP2040": RP,
    "RF_Module:ESP32-WROOM-32E": WROOM,
    "Device:R": {"1": "", "2": ""},
    "Buf:IN": {"1": "A"},
    "Buf:OUT": {"1": "Y"},
    "Device:Crystal": {"1": "", "2": ""},
}
KIND = {"Buf:IN": "input", "Buf:OUT": "output"}


def netlist(parts: dict[str, tuple], nets: dict[str, list[str]], symbols: dict | None = None) -> str:
    """kicad-cli's XML of `parts` (ref -> (symbol, value, *properties)) and `nets` (name -> pins)."""
    symbols = {**SYMBOLS, **(symbols or {})}
    comps, libs = "", ""
    for ref, (symbol, value, *flags) in parts.items():
        lib, name = symbol.split(":")
        fields = "".join(f'<field name="{f[4:].strip()}"/>' for f in flags if f.startswith("MPN:"))
        if fields:
            mpn = next(f[4:] for f in flags if f.startswith("MPN:"))
            fields = f'<fields><field name="MPN">{mpn}</field></fields>'
        props = "".join(f'<property name="{f}"/>' for f in flags if not f.startswith("MPN:"))
        comps += f'<comp ref="{ref}"><value>{value}</value>{fields}'
        comps += f'<libsource lib="{lib}" part="{name}"/>{props}</comp>'
    for symbol in {p[0] for p in parts.values()}:
        lib, name = symbol.split(":")
        pins = "".join(f'<pin num="{n}" name="{x}" type="x"/>' for n, x in symbols[symbol].items())
        libs += f'<libpart lib="{lib}" part="{name}"><pins>{pins}</pins></libpart>'
    lines = ""
    for net, nodes in nets.items():
        lines += f'<net name="{net}">'
        for node in nodes:
            ref, pin = node.split(".")
            called = symbols[parts[ref][0]][pin]
            kind = KIND.get(parts[ref][0], "passive")
            if called in ("VDD", "VSS", "GND"):
                kind = "power_in"
            elif fp.symbol_ids(called, None):
                kind = "bidirectional"
            lines += f'<node ref="{ref}" pin="{pin}" pinfunction="{called}_{pin}" pintype="{kind}"/>'
        lines += "</net>"
    return f"<export><components>{comps}</components><libparts>{libs}</libparts><nets>{lines}</nets></export>"


def judged(tmp_path: Path, xml: str, files: dict[str, str], stated: dict | None = None):
    """(failures, not judged) of a project with `files` and firmware-pins.json."""
    for name, text in files.items():
        path = tmp_path / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")
    if stated is not None:
        (tmp_path / fp.FILE).write_text(json.dumps(stated), encoding="utf-8")
    fails, notes, _ = fp.check(ratings.read_netlist(xml), xml, tmp_path)
    return fails, notes


def one(lines: list[str], *said: str) -> None:
    """Exactly 1 line, and it says each of `said`."""
    assert len(lines) == 1, "\n".join(lines)
    for text in said:
        assert text in lines[0], lines[0]


STM_PARTS = {
    "U1": ("MCU_ST_STM32G0:STM32G030F6Px", "STM32G030F6P6"),
    "R1": ("Device:R", "1k"),
    "R2": ("Device:R", "1k"),
}
STM_NETS = {"/LED": ["U1.12", "R1.1"], "/BTN": ["U1.13", "R2.1"], "GND": ["U1.5", "R1.2", "R2.2"]}


def stm(**over: str) -> str:
    pins = {"LED": "PA5", "BTN": "PA6"} | over
    lines = [f"#define PIN_{k} {v}" for k, v in pins.items() if v]
    uses = [
        f"void init_{k}(void) {{ pinMode(PIN_{k}, {'INPUT' if k == 'BTN' else 'OUTPUT'}); }}" for k in pins
    ]
    return "\n".join([*lines, *uses]) + "\n"


def test_a_map_that_is_the_schematics_holds(tmp_path):
    assert judged(tmp_path, netlist(STM_PARTS, STM_NETS), {"firmware/main.c": stm()}) == ([], [])


# ---------------------------------------------------------------- each way of getting it wrong


def test_two_names_on_each_others_pins_fail_with_the_pin_that_is_right(tmp_path):
    fails, _ = judged(tmp_path, netlist(STM_PARTS, STM_NETS), {"firmware/main.c": stm(LED="PA6", BTN="PA5")})
    assert len(fails) == 2
    assert (
        "PIN_LED is PA6 (firmware/main.c:1), U1 pin 13, which carries net BTN; net LED is on PA5, pin 12"
        in (fails[0])
    )


def test_two_names_on_one_pin_fail(tmp_path):
    fails, _ = judged(tmp_path, netlist(STM_PARTS, STM_NETS), {"firmware/main.c": stm(BTN="PA5")})
    assert any("2 signals on U1 pin 12" in f for f in fails), fails


def test_two_ports_bonded_to_one_pin_are_one_pin(tmp_path):
    """PB7 and PB8 share pin 1 of the TSSOP20 (table 12)."""
    nets = {"/LED": ["U1.1", "R1.1"], "GND": ["U1.5", "R1.2"]}
    source = "#define PIN_LED PB7\n#define PIN_AUX PB8\npinMode(PIN_LED, OUTPUT);\n"
    fails, _ = judged(tmp_path, netlist(STM_PARTS, nets), {"firmware/main.c": source})
    one(fails, "PIN_AUX is PB8", "PIN_LED is PB7", "2 signals on U1 pin 1")


def test_a_pin_the_package_lacks_fails(tmp_path):
    fails, _ = judged(tmp_path, netlist(STM_PARTS, STM_NETS), {"firmware/main.c": stm(LED="PC6")})
    assert "PIN_LED is PC6" in fails[0] and "U1 (STM32G030F6P6) has no PC6" in fails[0]
    assert "net LED is wired to U1 PA5, pin 12" in fails[1]


def test_a_pin_wired_to_nothing_fails(tmp_path):
    nets = {**STM_NETS, "unconnected-(U1-PA2-Pad9)": ["U1.9"]}
    fails, _ = judged(tmp_path, netlist(STM_PARTS, nets), {"firmware/main.c": stm(LED="PA2")})
    assert "U1 pin 9, which the schematic connects to no other part; net LED is on PA5, pin 12" in fails[0]


def test_a_wired_net_the_map_leaves_out_fails_and_a_reason_answers_it(tmp_path):
    files = {"firmware/main.c": "#define PIN_LED PA5\npinMode(PIN_LED, OUTPUT);\n"}
    xml = netlist(STM_PARTS, STM_NETS)
    fails, _ = judged(tmp_path, xml, files)
    one(fails, "net BTN is wired to U1 PA6, pin 13 (and R2.1)", '{"U1": {"unused": {"BTN": "<why>"}}}')
    assert judged(tmp_path, xml, files, {"U1": {"unused": {"BTN": "a spare pad"}}}) == ([], [])


def test_an_output_only_use_on_an_input_only_pin_fails(tmp_path):
    parts = {"U1": ("RF_Module:ESP32-WROOM-32E", "ESP32-WROOM-32E"), "R1": ("Device:R", "1k")}
    nets = {"/LED": ["U1.6", "R1.1"], "GND": ["U1.1", "R1.2"]}
    source = "#define PIN_LED GPIO_NUM_34\ngpio_set_direction(PIN_LED, GPIO_MODE_OUTPUT);\n"
    fails, _ = judged(tmp_path, netlist(parts, nets), {"firmware/main.c": source})
    one(fails, "GPIO34 is an input only and cannot be driven", "table 6-1 note 2, page 61")


@pytest.mark.parametrize(
    ("source", "said"),
    [
        ("#define PIN_AUX 3\nadc_gpio_init(PIN_AUX);\n", "GPIO3 has no ADC"),
        ("#define PIN_AUX 3\ngpio_set_function(PIN_AUX, GPIO_FUNC_UART);\n"
         "uart_set_pin(uart1, PIN_AUX, -1, -1, -1);\n",
         "GPIO3 has no UART1 TX (it has SPI0 TX, UART0 RTS, I2C1 SCL, PWM1 B"),
    ],
)  # fmt: skip
def test_a_function_the_pin_lacks_fails(tmp_path, source, said):
    parts = {"U1": ("MCU_RaspberryPi:RP2040", "RP2040"), "R1": ("Device:R", "1k")}
    nets = {"/AUX": ["U1.5", "R1.1"], "GND": ["U1.57", "R1.2"]}
    fails, _ = judged(tmp_path, netlist(parts, nets), {"firmware/main.c": source})
    one(fails, said, "RP2040 Datasheet, section 1.4.3, table 2, pages 13 and 14")


def test_the_uart_a_name_says_is_held_and_the_line_names_the_pins_that_have_it(tmp_path):
    parts = {"U1": ("MCU_RaspberryPi:RP2040", "RP2040"), "R1": ("Device:R", "1k")}
    xml = netlist(parts, {"/UART1_TX": ["U1.2", "R1.1"], "GND": ["U1.57", "R1.2"]})
    source = "#define PIN_UART1_TX 0\ngpio_set_function(PIN_UART1_TX, GPIO_FUNC_UART);\n"
    fails, _ = judged(tmp_path, xml, {"firmware/main.c": source})
    one(fails, "GPIO0 has no UART1 TX", "UART1 TX is on GPIO4")


def test_an_alternate_function_number_of_another_peripheral_fails(tmp_path):
    """PB6: USART1_TX on AF0, TIM1_CH3 on AF1 (table 14)."""
    nets = {"/TX": ["U1.20", "R1.1"], "GND": ["U1.5", "R1.2"]}
    source = (
        "#define TX_Pin GPIO_PIN_6\n#define TX_GPIO_Port GPIOB\n"
        "g.Pin = TX_Pin; g.Mode = GPIO_MODE_AF_PP; g.Alternate = GPIO_AF{}_USART1;\n"
        "HAL_GPIO_Init(TX_GPIO_Port, &g);\n"
    )
    xml = netlist(STM_PARTS, nets)
    assert judged(tmp_path, xml, {"firmware/main.c": source.format(0)}) == ([], [])
    fails, _ = judged(tmp_path, xml, {"firmware/main.c": source.format(1)})
    one(fails, "AF1 of PB6 is TIM1_CH3, not USART1")


def test_driving_a_net_another_output_drives_fails_and_so_does_a_net_nobody_drives(tmp_path):
    parts = {**STM_PARTS, "U2": ("Buf:OUT", "x"), "U3": ("Buf:IN", "x")}
    nets = {"/LED": ["U1.12", "U2.1"], "/BTN": ["U1.13", "U3.1"], "GND": ["U1.5"]}
    fails, _ = judged(tmp_path, netlist(parts, nets), {"firmware/main.c": stm()})
    assert len(fails) == 2
    assert "the firmware drives it: U2 pin 1 (Y) is an output on net LED too" in fails[0]
    assert "every other pin on net BTN is an input (U3 pin 1, A), so nothing drives it" in fails[1]


def test_driving_a_rail_fails(tmp_path):
    nets = {**STM_NETS, "GND": ["U1.5", "U1.9", "R1.2", "R2.2"]}
    source = stm() + "#define PIN_GND PA2\npinMode(PIN_GND, OUTPUT);\n"
    fails, _ = judged(tmp_path, netlist(STM_PARTS, nets), {"firmware/main.c": source})
    one(fails, "net GND is a rail of U1")


# ---------------------------------------------------------------- what nobody could judge


def test_a_microcontroller_with_no_firmware_is_not_judged_until_the_project_says_why(tmp_path):
    xml = netlist(STM_PARTS, STM_NETS)
    fails, notes = judged(tmp_path, xml, {})
    assert not fails
    one(notes, "U1 (STM32G030F6P6) is a microcontroller and its firmware is not there")
    assert judged(tmp_path, xml, {}, {"U1": {"no_firmware": "a bare board for its owner"}}) == ([], [])


def test_a_firmware_that_names_no_pin_is_not_judged(tmp_path):
    _, notes = judged(tmp_path, netlist(STM_PARTS, STM_NETS), {"firmware/a.c": "int limit = 5;\n"})
    one(notes, "its firmware names no pin")


def test_a_use_the_sources_do_not_say_is_not_judged_until_it_is_stated(tmp_path):
    files = {"firmware/pins.h": "#define PIN_LED PA5\n#define PIN_BTN PA6\n"}
    xml = netlist(STM_PARTS, STM_NETS)
    fails, notes = judged(tmp_path, xml, files)
    assert not fails
    one(notes, "what the firmware does with PIN_LED, PIN_BTN of U1 is not read")
    assert judged(tmp_path, xml, files, {"U1": {"use": {"PIN_LED": "PWM", "PIN_BTN": "in"}}})[1] == []


def test_a_part_with_no_table_is_held_to_its_nets_and_its_functions_are_not_judged(tmp_path):
    symbols = {"MCU_X:ABC123": {str(n): f"PA{n}" for n in range(1, 14)}}
    parts = {**STM_PARTS, "U1": ("MCU_X:ABC123", "ABC123")}
    nets = {"/LED": ["U1.5", "R1.1"], "/BTN": ["U1.6", "R2.1"]}
    xml = netlist(parts, nets, symbols)
    fails, notes = judged(tmp_path, xml, {"firmware/main.c": stm()})
    assert not fails
    one(notes, "Via has no table of the pins of U1 (ABC123)")
    fails, _ = judged(tmp_path, xml, {"firmware/main.c": stm(LED="PA6", BTN="PA5")})
    assert len(fails) == 2


def test_a_net_with_a_word_more_than_the_name_is_its_net_and_two_such_nets_are_not(tmp_path):
    """BTN and BTN_SENSE are 1 signal; with BTN_SENSE and BTN_AUX on the board the name says neither."""
    nets = {"/LED": ["U1.12", "R1.1"], "/BTN_SENSE": ["U1.13", "R2.1"], "GND": ["U1.5"]}
    files = {"firmware/main.c": stm()}
    assert judged(tmp_path, netlist(STM_PARTS, nets), files) == ([], [])
    swapped = {"firmware/main.c": stm(LED="PA6", BTN="PA5")}
    fails, _ = judged(tmp_path, netlist(STM_PARTS, nets), swapped)
    assert "net BTN_SENSE is on PA6, pin 13" in fails[1]
    two = {**nets, "/BTN_AUX": ["U1.9", "R2.2"]}
    stated = {"U1": {"unused": {"BTN_AUX": "a spare pad"}}}
    fails, _ = judged(tmp_path, netlist(STM_PARTS, two), files, stated)
    one(fails, '{"U1": {"nets": {"PIN_BTN": "BTN_SENSE"}}}')


def test_the_reset_and_the_usb_pair_of_a_part_with_no_table_need_no_name(tmp_path):
    symbols = {"MCU_X:ABC123": {str(n): f"PA{n}" for n in range(1, 14)}}
    parts = {**STM_PARTS, "U1": ("MCU_X:ABC123", "ABC123")}
    nets = {"/LED": ["U1.5", "R1.1"], "/BTN": ["U1.6", "R2.1"], "/NRST": ["U1.7", "R1.2"]}
    nets |= {"/USB_DM": ["U1.8", "R2.2"]}
    fails, _ = judged(tmp_path, netlist(parts, nets, symbols), {"firmware/main.c": stm()})
    assert not fails


def test_two_microcontrollers_ask_which_map_is_whose(tmp_path):
    parts = {**STM_PARTS, "U5": ("MCU_RaspberryPi:RP2040", "RP2040")}
    files = {"firmware/a.h": stm()}
    _, notes = judged(tmp_path, netlist(parts, {**STM_NETS, "GND": ["U1.5", "U5.57"]}), files)
    assert len(notes) == 2 and "state which files hold the pins of U1" in notes[0]


def test_a_part_with_gpios_and_no_known_name_does_not_take_the_map_of_the_microcontroller(tmp_path):
    """A modem of 9 GPIOs or more, with its maker's firmware: its line, and the map stays U1's."""
    symbols = {"RF_GSM:MODEM": {str(n): f"GPIO{n}" for n in range(1, 12)}}
    parts = {**STM_PARTS, "U3": ("RF_GSM:MODEM", "MODEM")}
    xml = netlist(parts, STM_NETS, symbols)
    fails, notes = judged(tmp_path, xml, {"firmware/main.c": stm()})
    assert not fails
    one(notes, "U3 (MODEM) has GPIO pins as a microcontroller has")
    stated = {"U3": {"no_firmware": "its maker's firmware"}}
    assert judged(tmp_path, xml, {"firmware/main.c": stm()}, stated) == ([], [])


# ---------------------------------------------------------------- ways to fool it


def test_another_library_and_another_name_are_the_same_part(tmp_path):
    symbols = {"Mine:CPU": STM}
    parts = {**STM_PARTS, "U1": ("Mine:CPU", "main cpu", "MPN:STM32G030F6P6")}
    fails, _ = judged(
        tmp_path, netlist(parts, STM_NETS, symbols), {"firmware/main.c": stm(LED="PA6", BTN="PA5")}
    )
    assert len(fails) == 2


def test_a_gpio_its_symbol_calls_a_supply_is_no_rail(tmp_path):
    """The map leaves LED out; the net's pin is typed power_in on the symbol, which hides nothing."""
    xml = netlist(STM_PARTS, STM_NETS)
    typed = xml.replace(
        'pin="12" pinfunction="PA5_12" pintype="bidirectional"',
        'pin="12" pinfunction="PA5_12" pintype="power_in"',
    )
    assert typed != xml
    source = "#define PIN_BTN PA6\npinMode(PIN_BTN, INPUT);\n"
    fails, _ = judged(tmp_path, typed, {"firmware/main.c": source})
    one(fails, "net LED is wired to U1 PA5, pin 12")


def test_a_net_whose_other_part_is_not_fitted_holds_on_its_own_pin(tmp_path):
    parts = {**STM_PARTS, "R1": (*STM_PARTS["R1"], "dnp")}
    assert judged(tmp_path, netlist(parts, STM_NETS), {"firmware/main.c": stm()}) == ([], [])


def test_a_symbol_with_its_pins_numbered_wrong_fails_by_the_makers_package(tmp_path):
    symbols = {"Mine:CPU": {**STM, "12": "PA6", "13": "PA5"}}
    parts = {**STM_PARTS, "U1": ("Mine:CPU", "STM32G030F6P6")}
    nets = {"/LED": ["U1.13", "R1.1"], "/BTN": ["U1.12", "R2.1"]}
    fails, _ = judged(tmp_path, netlist(parts, nets, symbols), {"firmware/main.c": stm()})
    assert len(fails) == 2
    assert "U1 pin 12 is PA6 on the symbol and PA5 on the TSSOP20 package (DS12991 Rev 6" in fails[0]


def test_a_value_and_a_symbol_of_two_parts_fail(tmp_path):
    parts = {**STM_PARTS, "U1": ("MCU_ST_STM32G0:STM32G030F6Px", "RP2040")}
    fails, _ = judged(tmp_path, netlist(parts, STM_NETS), {"firmware/main.c": stm()})
    assert "U1 is RP2040 by one field and STM32G030F6Px by another" in fails[0]


def test_a_part_left_out_of_the_bom_is_judged_and_one_not_fitted_has_no_firmware(tmp_path):
    chip = STM_PARTS["U1"]
    files = {"firmware/main.c": stm(LED="PA6", BTN="PA5")}
    out = {**STM_PARTS, "U1": (*chip, "exclude_from_bom")}
    assert len(judged(tmp_path, netlist(out, STM_NETS), files)[0]) == 2
    dnp = {**STM_PARTS, "U1": (*chip, "dnp")}
    fails, _ = judged(tmp_path, netlist(dnp, STM_NETS), files)
    one(fails, "the schematic has no microcontroller it runs on (U1 marked DNP)")


def test_a_statement_that_lies_fails(tmp_path):
    xml = netlist(STM_PARTS, STM_NETS)
    swapped = {"firmware/main.c": stm(LED="PA6", BTN="PA5")}
    lie = {"U1": {"nets": {"PIN_LED": "BTN", "PIN_BTN": "LED"}}}
    fails, _ = judged(tmp_path, xml, swapped, lie)
    assert "firmware-pins.json: U1.nets.PIN_LED says BTN, and the schematic has the net LED" in fails[0]
    fails, _ = judged(tmp_path, xml, swapped, {"U1": {"no_firmware": "none"}})
    one(fails, "the firmware names 2 pins")
    good = {"firmware/main.c": stm()}
    fails, _ = judged(tmp_path, xml, good, {"U1": {"use": {"PIN_LED": "in"}}})
    one(fails, "U1.use.PIN_LED says in, and the firmware sets it as out")
    fails, _ = judged(tmp_path, xml, good, {"U1": {"unused": {"LED": "spare"}}})
    one(fails, "U1.unused.LED: the firmware names it, PIN_LED")
    fails, _ = judged(tmp_path, xml, good, {"U1": {"nets": {"PIN_OLD": "LED"}}})
    one(fails, "the firmware's map has no PIN_OLD")


def test_a_map_no_source_includes_fails(tmp_path):
    files = {
        "firmware/clean.h": stm(),
        "firmware/pins.h": stm(LED="PA6", BTN="PA5"),
        "firmware/main.c": '#include "pins.h"\n',
    }
    fails, _ = judged(tmp_path, netlist(STM_PARTS, STM_NETS), files, {"U1": {"map": ["firmware/clean.h"]}})
    assert "no source of the firmware includes clean.h" in fails[0]
    assert "PIN_LED is PA5 in the map (firmware/clean.h:1) and PA6 in firmware/pins.h:1" in fails[1]


def test_a_name_kept_in_a_comment_or_an_if_0_is_no_pin(tmp_path):
    source = "// #define PIN_LED PA6\n/* #define PIN_LED PA6 */\n#if 0\n#define PIN_LED PA6\n#endif\n" + stm()
    assert judged(tmp_path, netlist(STM_PARTS, STM_NETS), {"firmware/main.c": source}) == ([], [])


def test_a_name_defined_twice_is_not_judged(tmp_path):
    source = "#ifdef REV_A\n#define PIN_LED PA6\n#else\n#define PIN_LED PA5\n#endif\n" + stm(LED="")
    _, notes = judged(tmp_path, netlist(STM_PARTS, STM_NETS), {"firmware/main.c": source})
    assert "PIN_LED is defined twice, as PA6 (firmware/main.c:2) and PA5 (firmware/main.c:4)" in notes[0]


@pytest.mark.parametrize(
    ("stated", "said"),
    [
        ({"U9": {"no_firmware": "x"}}, "U9 is no microcontroller of the schematic"),
        ({"U1": {"pins": {}}}, "no key 'pins'"),
        ({"U1": {"no_firmware": ""}}, "an empty value"),
        ({"U1": {"no_firmware": "x", "map": ["a.h"]}}, "no_firmware stands alone"),
        ({"U1": {"use": {"PIN_LED": "blinks"}}}, "'blinks' is no use"),
        ({"U1": {"map": ["firmware/none.h"]}}, "no file firmware/none.h"),
        ({"U1": {"table": "none.json"}}, "U1.table"),
    ],
)
def test_a_statement_the_check_cannot_take_fails(tmp_path, stated, said):
    fails, _ = judged(tmp_path, netlist(STM_PARTS, STM_NETS), {"firmware/main.c": stm()}, stated)
    assert said in fails[0], fails


# ---------------------------------------------------------------- the sources it reads


@pytest.mark.parametrize(
    ("name", "text", "pins"),
    [
        ("a.h", "#define LED_PIN 5u /* status */", {"LED_PIN": "GPIO5"}),
        ("a.h", "#define PIN_LED GPIO_NUM_5\n#define PIN_AUX PIN_LED",
         {"PIN_LED": "GPIO5", "PIN_AUX": "GPIO5"}),
        ("a.h", "#define LED_GPIO GPIOB\n#define LED_PIN 7u", {"LED_PIN": "PB7"}),
        ("a.h", "#define LED_Pin GPIO_PIN_13\n#define LED_GPIO_Port GPIOC", {"LED_Pin": "PC13"}),
        ("a.cpp", "static constexpr uint8_t kPinLed = 5;", {"kPinLed": "GPIO5"}),
        ("a.c", "enum { PIN_LED = 5, PIN_BTN = 6 };", {"PIN_LED": "GPIO5", "PIN_BTN": "GPIO6"}),
        ("a.h", "#define PIN_LED NRF_GPIO_PIN_MAP(0, 13)", {"PIN_LED": "P0.13"}),
        ("a.py", "led = Pin(5, Pin.OUT)", {"led": "GPIO5"}),
        ("a.h", "#define PIN_COUNT 12\n#define LED_PIN_MASK 3\n#define ADC_CH_TS 4u", {}),
        ("a.overlay", "led0: led_0 { gpios = <&gpioa 5 GPIO_ACTIVE_LOW>; };", {"led0": "PA5"}),
        ("a.overlay", "&usart1 { pinctrl-0 = <&usart1_tx_pb6 &usart1_rx_pb7>; };",
         {"USART1_TX": "PB6", "USART1_RX": "PB7"}),
        ("a.overlay", "pinmux = <UART0_TX_P0>;", {"UART0_TX": "GPIO0"}),
        ("a.overlay", "psels = <NRF_PSEL(UART_TX, 0, 6)>;", {"UART_TX": "P0.6"}),
    ],
)  # fmt: skip
def test_the_forms_of_a_pin_map(tmp_path, name, text, pins):
    path = tmp_path / name
    path.write_text(text + "\n", encoding="utf-8")
    signals, problems = fp.read_map(fp.read_sources([path]), tmp_path, {"GPIO0"}, set())
    assert {s.name: s.pin for s in signals} == pins and not problems


def test_every_table_is_whole_and_cited():
    index = json.loads((ROOT / "rules/references/index.json").read_text(encoding="utf-8"))["documents"]
    held = {d.get("sha256"): d for d in index}
    for table in fp.tables():
        assert held[table["document"]["sha256"]]["url"] == table["document"]["url"]
        for pin, entry in table["pins"].items():
            assert fp.pin_id(pin) == pin and set(entry) <= {"af", "functions", "direction", "not_on"}
        for package in table.get("packages", {}).values():
            assert all(p in table["pins"] for ids in package["pins"].values() for p in ids)


def test_the_tables_hold_the_makers_numbers():
    stm32, rp, esp = (fp.read_table(fp.TABLES / f"{n}.json") for n in ("stm32g030", "rp2040", "esp32"))
    assert stm32["pins"]["PB6"]["af"]["AF0"] == "USART1_TX"
    assert stm32["packages"]["TSSOP20"]["pins"]["12"] == ["PA5"]
    assert [p for p, e in rp["pins"].items() if "UART1 TX" in e["af"].values()] == [
        "GPIO4", "GPIO8", "GPIO20", "GPIO24"
    ]  # fmt: skip
    assert [p for p, e in rp["pins"].items() if "functions" in e] == ["GPIO26", "GPIO27", "GPIO28", "GPIO29"]
    assert [p for p, e in esp["pins"].items() if e.get("direction") == "in"] == [
        f"GPIO{n}" for n in range(34, 40)
    ]


def test_a_changed_firmware_makes_the_gates_report_stale_and_its_line_has_a_step(tmp_path):
    class Project:
        dir = tmp_path

    (tmp_path / "firmware" / "tests").mkdir(parents=True)
    for name in ("firmware/pins.h", "firmware/tests/test_pins.c", fp.FILE):
        (tmp_path / name).write_text("{}\n", encoding="utf-8")
    assert guide.inputs_of(Project) == [tmp_path / "firmware/pins.h", tmp_path / fp.FILE]
    for line in ("firmware pins: LED_Pin is PA6", "firmware pins: not judged: U1 is a microcontroller"):
        assert guide.hint("erc", line)[1] == 'rules/firmware/README.md, "What the check asks"'


# ---------------------------------------------------------------- the fixture boards, by the ERC gate


def erc(project: Path, out: Path, *flags: str) -> tuple[int, dict]:
    proc = subprocess.run(
        [sys.executable, str(CLI), "erc", str(project), "--out", str(out), "--json", *flags],
        capture_output=True, text=True, timeout=600,
    )  # fmt: skip
    return proc.returncode, json.loads(proc.stdout)[0]


@needs_kicad
def test_the_pass_board_holds_strict(tmp_path):
    code, result = erc(BOARDS / "pass-firmware-pins", tmp_path, "--strict")
    assert (code, result["status"]) == (0, "pass"), result
    assert "firmware pins: 5 names, 0 fail, 0 not judged" in result["summary"]


@needs_kicad
def test_the_pass_boards_copper_holds_the_drc_gate_strict(tmp_path):
    """/SWCLK is a clock by its name, and the DRC gate holds its return path. On 2 layers it left U1 on
    B.Cu under the pads of its own row and under 10 tracks of F.Cu: 1 `return path gap`. The drawn board
    has 2 inner layers of whole ground, and 2 tracks that met a pad at 88.2 and 89.0 degrees meet it
    square. Its ground pins and chip parts stand on thermal relief, and U2's 2 vias beside its pads: no
    line of solderability. With --strict 1 line is left, of the check footprint-drawing: D1, U1 and U2
    have no part number."""

    def drc(*more: str) -> tuple[int, dict]:
        proc = subprocess.run(
            [sys.executable, str(CLI), "drc", str(BOARDS / "pass-firmware-pins"), "--out", str(tmp_path),
             "--json", *more],
            capture_output=True, text=True, timeout=600,
        )  # fmt: skip
        return proc.returncode, json.loads(proc.stdout)[0]

    code, result = drc()
    assert (code, result["status"]) == (0, "pass"), result
    assert "return path (1 fast nets): 0 fail, 0 not judged" in result["summary"]
    assert "copper defects" not in result["summary"] and "solderability" not in result["summary"]
    assert result["details"]["failures"] == []
    code, result = drc("--strict")
    assert (code, result["status"]) == (1, "fail"), result
    assert result["details"]["failures"] == [
        "footprint-drawing: not judged: D1, U1, U2: no part number: write its row in parts.csv "
        "(Value, Footprint, MPN)"
    ]


@needs_kicad
@pytest.mark.parametrize(
    ("fixture", "said"),
    [
        ("fail-firmware-net", ["LED_Pin is PA6", "BTN_Pin is PA5"]),
        ("fail-firmware-twice", ["2 signals on U1 pin 12", "net BTN is wired to U1 PA6, pin 13"]),
        ("fail-firmware-package", ["has no PC6", "net LED is wired to U1 PA5"]),
        ("fail-firmware-function", ["PC15 has no ADC"]),
        ("fail-firmware-drive", ["U2 pin 4 (unnamed) is an output on net BTN too"]),
        ("fail-firmware-unnamed", ["net LED is wired to U1 PA5, pin 12"]),
    ],
)
def test_each_fail_board_fails_on_its_own_lines(tmp_path, fixture, said):
    code, result = erc(BOARDS / fixture, tmp_path)
    assert (code, result["status"]) == (1, "fail"), result
    assert not result["details"]["first"], "KiCad's own ERC finds nothing"
    failures = result["details"]["failures"]
    assert len(failures) == len(said), failures
    for line, text in zip(failures, said, strict=True):
        assert line.startswith("firmware pins: ") and text in line


@needs_kicad
def test_a_board_that_states_nothing_warns_and_fails_strict(tmp_path):
    code, result = erc(BOARDS / "fail-firmware-none", tmp_path)
    # KiCad's own count stays KiCad's; the check's line is 1 of the gate's warnings, which the verdict counts.
    details = result["details"]
    assert (code, details["counts"]["warning"], len(details["warnings"])) == (0, 0, 1), result
    code, result = erc(BOARDS / "fail-firmware-none", tmp_path, "--strict")
    assert code == 1
    one(
        result["details"]["failures"], "U1 (STM32G030F6P6) is a microcontroller and its firmware is not there"
    )


@needs_kicad
def test_the_boards_are_what_their_design_files_write(tmp_path):
    for name in ("pass-firmware-pins", "fail-firmware-function"):
        shutil.copy(BOARDS / name / "design.py", tmp_path / "design.py")
        text = (tmp_path / "design.py").read_text(encoding="utf-8")
        text = text.replace("Path(__file__).resolve().parents[1]", repr(str(BOARDS)))
        (tmp_path / "design.py").write_text(text, encoding="utf-8")
        out = tmp_path / name
        proc = subprocess.run(
            [sys.executable, str(CLI), "design", str(tmp_path / "design.py"), "--out", str(out)],
            capture_output=True, text=True, timeout=600,
        )  # fmt: skip
        assert (out / "fwnode.kicad_sch").is_file(), proc.stdout + proc.stderr
        assert (out / "fwnode.kicad_sch").read_bytes() == (BOARDS / name / "fwnode.kicad_sch").read_bytes()
