"""The level each reset, boot-mode, strapping and enable pin takes at power-up (tools/powerup.py).

The unit tests write a netlist as kicad-cli does and read the lines. The numbers are worked out here by hand,
from the pages rules/power-up.json names; every ESP32 threshold is a share of its 3.3 V supply:

    load      IO0's 45 kohm pull-up inside and R2 10k beside it are 8.18 kohm to 3.3 V. An LED and R5 1k to
              ground, the LED taken as a wire, bring it to 1 / (1 + 8.18) = 0.109: under VIL, 0.25
    middle    100k from IO0 to ground against the 45 kohm inside: 100 / 145 = 0.690: between 0.25 and 0.75
    enable    1M over 100k from +5V: 5 x 100 / 1100 = 0.4545 V, over the TLV62569's VIL of 0.4 V and under its
              VIH of 1.2 V; 100k over 100k is 2.5 V, on
    gpio      an RP2040's pin pulls down with 50 to 80 kohm at reset. Against 10k to 3.3 V: 50 / 60 = 0.833 at
              the least, over the ESP32's 0.75; against 47k: 50 / 97 = 0.515, under it

The engine tests run `workcenter erc` on the 7 boards of tests/boards/power_up.py, with 1
fault planted in each of 6.
"""

from __future__ import annotations

import json
import re
import shutil
import subprocess
import sys
from pathlib import Path
from xml.sax.saxutils import escape, quoteattr

import pytest
from conftest import engine, engine_absent

ROOT = Path(__file__).resolve().parents[1]
CLI = ROOT / "tools" / "workcenter"
BOARDS = ROOT / "tests" / "boards"
sys.path.insert(0, str(ROOT / "tools"))
import guide  # noqa: E402
import powerup  # noqa: E402
import ratings  # noqa: E402

# The documents this file cites, by their ids in rules/references/index.json (`workcenter references rules`).
CITES = {
    "ti-slvsdg1": "the pin table, page 3: do not leave EN floating; VIH and VIL, page 4",
    "espressif-esp32": "table 3-1, page 22, and section 3.2, page 24: GPIO12 sets the flash's supply",
}
needs_kicad = engine(pytest.mark.skipif(engine_absent("kicad-cli"), reason="kicad-cli is not installed"))
GND, V33, V5 = "GND", "+3V3", "+5V"
KINDS = {"in": "input", "io": "bidirectional", "p": "power_in", "po": "power_out", "o": "output",
         "oc": "open_collector", "x": "passive"}  # fmt: skip


def netlist(parts: dict[str, tuple], dnp: tuple = (), no_bom: tuple = ()) -> str:
    """kicad-cli's XML of `parts`: reference -> (symbol, value, {pin: (name, kind, net)}[, fields])."""
    comps, nets = [], {}
    for ref, (symbol, value, pins, *more) in parts.items():
        lib, name = symbol.split(":")
        marks = '<property name="dnp"/>' if ref in dnp else ""
        marks += '<property name="exclude_from_bom"/>' if ref in no_bom else ""
        fields = "".join(
            f"<field name={quoteattr(k)}>{escape(v)}</field>" for k, v in (more or [{}])[0].items()
        )
        comps.append(
            f'<comp ref="{ref}"><value>{value}</value><fields>{fields}</fields>'
            f'<libsource lib="{lib}" part="{name}"/>{marks}</comp>'
        )
        for pin, (called, kind, net) in pins.items():
            net = net or f"unconnected-({ref}-{called}-Pad{pin})"
            nets.setdefault(net, []).append(
                f'<node ref="{ref}" pin="{pin}" pinfunction={quoteattr(called)} pintype="{KINDS[kind]}"/>'
            )
    body = "".join(f"<net name={quoteattr(n)}>{''.join(nodes)}</net>" for n, nodes in nets.items())
    return f"<export><components>{''.join(comps)}</components><nets>{body}</nets></export>"


def found(
    parts: dict, project: dict | None = None, volts: dict | None = None, **marks
) -> dict[str, list[str]]:
    text = netlist(parts, **marks)
    entries = powerup.read_project(project) if isinstance(project, Path) else project
    net = ratings.read_netlist(text)
    _, out = powerup.judge(net, entries, None, volts, powerup.absent_on(text))
    return powerup.lines_of(out)


CLEAN = {"fail": [], "warning": [], "not judged": []}


def R(a, b, value="10k", symbol="Device:R"):
    return (symbol, value, {"1": ("", "x", a), "2": ("", "x", b)})


def C(a, b=GND, value="1u"):
    return ("Device:C", value, {"1": ("", "x", a), "2": ("", "x", b)})


def LED(anode, cathode):
    return ("Device:LED", "red", {"1": ("K", "x", cathode), "2": ("A", "x", anode)})


def esp32(value="ESP32-WROOM-32E", symbol="RF_Module:ESP32-WROOM-32E", **nets) -> dict:
    """An ESP32 module with its EN circuit, and what the caller puts on each other pin."""
    pins = {"2": ("VDD", "p", V33), "3": ("EN", "in", nets.pop("EN", "EN")), "1": ("GND", "p", GND)}
    pins |= {str(10 + i): (n, "io", nets.get(n)) for i, n in enumerate(("IO0", "IO2", "IO12", "IO15"))}
    return {"U1": (symbol, value, pins), "R1": R(V33, "EN"), "C1": C("EN")}


def buck(en, symbol="Regulator_Switching:TLV62569DBV", value="TLV62569", vin=V5) -> tuple:
    return (symbol, value, {"1": ("EN", "in", en), "2": ("GND", "p", GND), "3": ("SW", "po", "SW"),
                            "4": ("VIN", "p", vin), "5": ("FB", "in", "FB")})  # fmt: skip


def one(lines: dict[str, list[str]], status: str = "fail") -> str:
    assert [k for k, v in lines.items() if v] == [status] and len(lines[status]) == 1, lines
    return lines[status][0]


# ---------------------------------------------------------------- straps


def test_an_esp32_with_its_en_circuit_and_nothing_on_its_straps_is_clean():
    assert found(esp32()) == CLEAN


def test_a_pull_up_on_gpio12_fails_with_the_part_the_level_the_page_and_the_step():
    line = one(found(esp32(IO12="SENSOR_CS") | {"R7": R(V33, "SENSOR_CS", "4k7")}))
    assert line.startswith("power-up-state: U1 pin 12 (IO12) on SENSOR_CS: R7 holds it high")
    assert "it must be low" in line and "1.8 V" in line
    assert "ESP32 Series Datasheet, Version 5.3, table 3-1, page 22" in line
    assert "Take what holds it high off the pin" in line


def test_an_led_on_the_boot_pin_fails_with_its_worst_level():
    parts = esp32(IO0="BOOT") | {"R2": R(V33, "BOOT"), "R5": R("BOOT", "A", "1k"), "D2": LED("A", GND)}
    line = one(found(parts))
    assert (
        "U1 pin 10 (IO0) on BOOT: R2, D2 bring it to 0.36 V, with D2 taken as a wire" in line
    )  # 0.109 x 3.3
    assert "it must be high" in line
    board = powerup.Board(ratings.read_netlist(netlist(parts)))
    level = board.level(board.net.parts["U1"], "10", ("high", 45000, 45000))
    assert level.span[0] / 3.3 == pytest.approx(0.109, abs=0.001) and level.volts


def test_an_led_the_other_way_round_the_pin_pulls_the_way_it_conducts():
    """+3V3, R, LED, pin: the pin sinks the LED. It pulls IO12 up and leaves IO0 high."""
    up = {"R5": R(V33, "A", "1k"), "D2": LED("A", "PIN")}
    assert "it must be low" in one(found(esp32(IO12="PIN") | up))
    assert found(esp32(IO0="PIN") | up) == CLEAN


def test_a_transistor_base_on_the_boot_pin_pulls_it_down_and_a_mosfet_gate_does_not():
    npn = ("Transistor_BJT:MMBT3904", "MMBT3904",
           {"1": ("B", "in", "B"), "2": ("E", "x", GND), "3": ("C", "x", "RELAY")})  # fmt: skip
    nmos = ("Transistor_FET:AO3400A", "AO3400A",
            {"1": ("G", "in", "B"), "2": ("S", "x", GND), "3": ("D", "x", "RELAY")})  # fmt: skip
    board = esp32(IO0="BOOT") | {"R5": R("BOOT", "B", "1k")}
    assert "Q1" in one(found(board | {"Q1": npn}))
    assert found(board | {"Q1": nmos}) == CLEAN


def test_a_weak_pull_against_the_one_inside_leaves_the_pin_between_its_levels():
    line = one(found(esp32(IO0="BOOT") | {"R5": R("BOOT", GND, "100k")}))
    assert "R5 bring it to 2.28 V, and it must be high" in line  # 0.690 x 3.3


def test_a_button_a_jumper_and_a_microcontrollers_pin_leave_a_strap_alone():
    button = ("Switch:SW_Push", "BOOT", {"1": ("1", "x", "BOOT"), "2": ("2", "x", GND)})
    other = (
        "MCU_X:HOST",
        "HOST",
        {"1": ("PA1", "io", "BOOT"), "2": ("VDD", "p", V33), "3": ("VSS", "p", GND)},
    )
    opened = ("Jumper:SolderJumper_2_Open", "", {"1": ("A", "x", "BOOT"), "2": ("B", "x", GND)})
    board = esp32(IO0="BOOT")
    assert found(board | {"SW1": button, "U2": other, "JP1": opened}) == CLEAN
    bridged = ("Jumper:SolderJumper_2_Bridged", "", opened[2])
    assert "it must be high" in one(found(board | {"JP1": bridged}))


def test_an_output_on_a_strap_is_not_judged_until_the_project_says_its_level():
    pins = {"4": ("", "o", "BOOT"), "5": ("VCC", "p", V33), "3": ("GND", "p", GND)}
    gate = ("74xGxx:74LVC1G17", "74LVC1G17", pins)
    board = esp32(IO0="BOOT") | {"U2": gate}
    assert "U2 pin 4 ()" in one(found(board), "not judged")
    entry = {"driven": "U2.4", "level": "high", "why": "its input is held high: R9"}
    assert found(board, {"U1.IO0": entry}) == CLEAN
    assert "it must" not in one(found(board, {"U1.IO0": entry | {"driven": "U2.5"}}))


def test_a_capacitor_on_the_boot_pin_is_warned_of():
    line = one(found(esp32(IO0="BOOT") | {"R2": R(V33, "BOOT"), "C9": C("BOOT")}), "warning")
    assert "C9 holds it low while it charges" in line and "Schematic Checklist" in line


@pytest.mark.parametrize(
    ("value", "pin", "to", "says"),
    [
        ("ESP32-S3-WROOM-1", "IO0", GND, "it must be high"),
        ("ESP32-S3-WROOM-1", "IO45", V33, "it must be low"),
        ("ESP32-S2-MINI-1", "IO45", V33, "it must be low"),
        ("ESP32-C3-MINI-1", "IO9", GND, "it must be high"),
        ("ESP32-C6-MINI-1", "IO9", GND, "it must be high"),
        ("ESP-12E", "GPIO15", V33, "it must be low"),
        ("ESP-12E", "GPIO0", GND, "it must be high"),
        ("ESP-12E", "GPIO2", GND, "it must be high"),
        ("RP2040", "~{QSPI_SS}", GND, "it must be high"),
        ("RP2040", "TESTEN", V33, "it must be low"),
        ("RP2350A", "~{QSPI_SS}", GND, "it must be high"),
        ("STM32F103C8T6", "BOOT0", V33, "it must be low"),
        ("STM32F405RGT6", "BOOT0", V33, "it must be low"),
        ("STM32L431CCT6", "PH3-BOOT0", V33, "it must be low"),
        ("STM32WB5MMG", "PH3-BOOT0", V33, "it must be low"),
    ],
)
def test_each_parts_strap_at_the_wrong_level_fails(value, pin, to, says):
    """Every other pin the pack knows of the part is held as it asks, so the 1 line left is this pin's."""
    pack = powerup.read_pack()
    rules = [r for f in pack["parts"].values() if powerup.speaks_of(f, [value]) for r in f["pins"]]
    pins, parts = {"1": ("VDD", "p", V33), "2": ("GND", "p", GND)}, {}
    done = {powerup.plain(pin)}
    pins["3"] = (pin, "io", "PIN")
    parts["R3"] = R("PIN", to)
    for i, rule in enumerate(rules):
        if done & set(rule["names"]):
            continue
        done |= set(rule["names"])
        net = f"N{i}"
        pins[str(10 + i)] = (rule["names"][0], "io", net)
        parts |= {f"R{10 + i}": R(net, GND if rule.get("want") == "low" else V33)}
        parts |= (
            {f"C{10 + i}": C(net)} if any(a["what"] == "capacitor" for a in rule.get("advised", [])) else {}
        )
    line = one(found({"U1": ("X:PART", value, pins)} | parts))
    assert f"U1 pin 3 ({pin}) on PIN" in line and says in line, line
    right = {"R3": R("PIN", V33 if to == GND else GND)}
    assert found({"U1": ("X:PART", value, pins)} | parts | right) == CLEAN


def test_a_flash_that_runs_at_1v8_is_not_held_to_a_3v3_strap():
    pins = {"1": ("VDD", "p", V33), "2": ("GND", "p", GND), "3": ("GPIO45", "io", V33),
            "4": ("CHIP_PU", "in", "EN"),
            "5": ("GPIO0", "io", None)}  # fmt: skip
    board = {"R1": R(V33, "EN"), "C1": C("EN")}
    assert found(board | {"U1": ("MCU_Espressif:ESP32-S3", "ESP32-S3R16V", pins)}) == CLEAN
    assert "GPIO45" in one(found(board | {"U1": ("MCU_Espressif:ESP32-S3", "ESP32-S3R8", pins)}))


# ---------------------------------------------------------------- resets and enables


def test_an_esp32_en_with_nothing_on_it_fails_and_with_a_wire_alone_is_warned_of():
    bare = esp32()
    del bare["R1"], bare["C1"]
    line = one(found(bare | {"SW1": ("Switch:SW_Push", "", {"1": ("1", "x", "EN"), "2": ("2", "x", GND)})}))
    assert "nothing holds it while the board powers up (SW1 is an open contact)" in line
    assert "do not leave the CHIP_PU pin floating" in line
    tied = one(found(esp32(EN=V33)), "warning")
    assert "no resistor to the supply and capacitor to ground" in tied


def test_a_supervisor_on_the_reset_needs_no_capacitor():
    chip = (
        "Power_Supervisor:APX803",
        "APX803",
        {"1": ("GND", "p", GND), "2": ("~{RESET}", "oc", "EN"), "3": ("VCC", "p", V33)},
    )
    parts = esp32() | {"U9": chip}
    del parts["C1"]
    assert found(parts) == CLEAN


def test_an_enable_on_a_microcontrollers_pin_alone_fails_and_a_pull_either_way_passes():
    host = ("MCU_X:HOST", "HOST", {"1": ("PA1", "io", "EN"), "2": ("VDD", "p", V33), "3": ("VSS", "p", GND)})
    line = one(found({"U1": buck("EN"), "U2": host}))
    # what this part does in reset nobody read, and the line does not say that it is an input
    assert "U2 pin 1 (PA1) is bidirectional, and nothing here says it drives the line at power-up" in line
    assert "SLVSDG1C" in line and "page 3" in line
    for rail in (V5, GND):
        assert found({"U1": buck("EN"), "U2": host, "R1": R("EN", rail)}) == CLEAN


def test_an_enable_held_off_with_nothing_to_turn_it_on_fails():
    plug = ("Connector_Generic:Conn_01x02", "5V", {"1": ("Pin_1", "x", V5), "2": ("Pin_2", "x", GND)})
    for parts in ({"U1": buck(GND)}, {"U1": buck(GND), "J1": plug}, {"U1": buck("EN"), "R1": R("EN", GND)}):
        line = one(found(parts))
        assert "keeps the part off, and nothing on the net can release it" in line
    drain = ("X:SUP", "SUP", {"1": ("OUT", "oc", "EN"), "2": ("VDD", "p", V33), "3": ("VSS", "p", GND)})
    assert "nothing on the net can release it" in one(
        found({"U1": buck("EN"), "R1": R("EN", GND), "U2": drain})
    )


def test_a_part_whose_own_pull_holds_it_off_fails_when_its_pin_is_open():
    ldo = ("Regulator_Linear:AP2112K-3.3", "AP2112K-3.3",
           {"1": ("VIN", "p", V5), "2": ("GND", "p", GND), "3": ("EN", "in", None),
            "5": ("VOUT", "po", V33)})  # fmt: skip
    line = one(found({"U1": ldo}))
    assert "open, it is low, which keeps the part off" in line and "3 Mohm" in line
    step = ("Regulator_Switching:TPS54331D", "TPS54331",
            {"3": ("EN", "in", None), "2": ("VIN", "p", V5), "7": ("GND", "p", GND)})  # fmt: skip
    assert found({"U1": step}) == CLEAN  # its own pull turns it on


def test_an_enable_fed_from_the_parts_own_output_fails():
    coil = ("Device:L", "2.2u", {"1": ("1", "x", "SW"), "2": ("2", "x", V33)})
    out = ("Connector_Generic:Conn_01x02", "OUT", {"1": ("Pin_1", "x", V33), "2": ("Pin_2", "x", GND)})
    line = one(found({"U1": buck("EN"), "L1": coil, "J2": out, "R1": R(V33, "EN")}))
    assert "+3V3 is this part's own output" in line
    assert found({"U1": buck("EN"), "L1": coil, "J2": out, "R1": R(V5, "EN")}) == CLEAN


def test_a_divider_on_an_enable_is_held_to_the_thresholds():
    low = {"U1": buck("EN"), "R1": R(V5, "EN", "1M"), "R2": R("EN", GND, "100k")}
    assert "bring it to 0.45 V, and that is neither its low nor its high" in one(found(low))
    assert found(low | {"R1": R(V5, "EN", "100k")}) == CLEAN
    raw = {"U1": buck("EN", vin="VBUS"), "R1": R("VBUS", "EN", "100k"), "R2": R("EN", GND, "100k")}
    assert "State the supply's volts" in one(found(raw), "not judged")
    assert found(raw, volts={"VBUS": (4.5, 5.5)}) == CLEAN
    assert "bring it to" in one(found(raw, volts={"VBUS": (1.5, 1.8)}))


def test_the_pull_down_of_an_rp2040s_pin_at_reset_counts():
    chip = {"1": ("IOVDD", "p", V33), "2": ("GND", "p", GND), "3": ("RUN", "in", V33),
            "4": ("~{QSPI_SS}", "o", "CS"),
            "5": ("TESTEN", "in", GND), "6": ("GPIO2", "io", "EN")}  # fmt: skip
    rp = {"U2": ("MCU_RaspberryPi:RP2040", "RP2040", chip)}
    assert found(esp32() | rp) == CLEAN
    assert "U2" in one(found(esp32() | rp | {"R1": R(V33, "EN", "47k")}))
    assert found({"U1": buck("EN")} | rp) == CLEAN  # its pull-down holds the regulator off


def test_an_active_low_enable_is_read_from_its_name():
    def switch(name, net):
        return ("Power_Management:TPS2041C", "TPS2041C",
                {"4": (name, "in", net), "5": ("IN", "p", V5), "2": ("GND", "p", GND)})  # fmt: skip

    assert found({"U1": switch("~{EN}", GND)}) == CLEAN
    assert "keeps the part off" in one(found({"U1": switch("~{EN}", V5)}))
    assert "keeps the part off" in one(found({"U1": switch("EN", GND)}))


def test_an_msp430s_reset_capacitor_is_held_to_its_users_guide():
    def board(value):
        pins = {"1": ("DVCC", "p", V33), "2": ("DVSS", "p", GND), "3": ("~{RST}/NMI/SBWTDIO", "in", "RST")}
        return {"U1": ("X:M", "MSP430FR5720", pins), "R1": R(V33, "RST", "47k"), "C1": C("RST", value=value)}

    assert found(board("1n")) == CLEAN
    assert "100 nF, over 2.2 nF" in one(found(board("100n")), "warning")


# ---------------------------------------------------------------- a part the pack does not know


def test_an_unknown_parts_open_enable_is_not_judged_until_its_datasheet_is_cited():
    part = {"U1": buck(None, "X:MP2307", "MP2307")}
    line = one(found(part), "not judged")
    assert (
        "this part is not in rules/power-up.json" in line and 'pins.json under "power-up-state": U1.1' in line
    )
    entry = {"open": "high", "document": "MP2307 Rev. 1.9", "where": "page 3"}
    assert found(part, {"U1.EN": entry}) == CLEAN and found(part, {"u1.1": entry}) == CLEAN
    assert "keeps the part off" in one(found(part, {"U1.EN": entry | {"open": "low"}}))


def test_a_modem_whose_maker_leaves_its_boot_and_reset_pins_open_is_clean():
    """Quectel's BG95 Hardware Design: USB_BOOT `If unused, keep this pin open` (table 5, page 34), and
    RESET_N stands on PWRKEY inside, 1.5 V until something pulls it low (pages 41 and 45)."""
    pins = {"32": ("VBAT_BB", "p", V33), "3": ("GND", "p", GND), "75": ("USB_BOOT", "in", None),
            "17": ("~{RESET}", "in", "RST")}  # fmt: skip
    modem = {"U1": ("RF_GSM:BG95-M1", "BG95-M1", pins)}
    assert found(modem) == CLEAN
    pins["75"] = ("USB_BOOT", "in", V33)
    assert "emergency download" in one(found(modem))


def test_a_pin_the_pack_lacks_of_a_part_it_holds_is_named_so():
    pins = {"1": ("VDD", "p", V33), "2": ("GND", "p", GND), "U17": ("SYS_RST#", "in", "RST")}
    pins |= {"T17": ("FORCE_RECOVERY#", "in", None), "U19": ("BOOT_SEL0#", "in", GND)}
    pins |= {"R18": ("BOOT_SEL1#", "in", GND)}
    line = one(found({"U1": ("X:VOSM6490", "VOSM6490", pins)}), "not judged")
    assert "rules/power-up.json has the part and no word of this pin" in line
    assert "this part is not in" not in line


def test_a_pull_the_file_states_under_floating_inputs_is_read_as_the_pins_open_level(tmp_path):
    """1 statement of the pull inside a part serves both checks (tools/pinsfile.py)."""
    part = {"U1": buck(None, "X:MP2307", "MP2307")}
    text = netlist(part)
    net = ratings.read_netlist(text)

    def judged(held: str) -> dict[str, list[str]]:
        said = {"held": held, "part": "MP2307", "source": "MP2307 Rev. 1.9", "page": 3}
        (tmp_path / "pins.json").write_text(json.dumps({"floating-inputs": {"pins": {"U1.1": said}}}))
        _, out = powerup.judge(
            net, {}, None, None, powerup.absent_on(text), elsewhere=powerup.borrowed(tmp_path)
        )
        return powerup.lines_of(out)

    assert judged("up") == CLEAN
    assert "keeps the part off" in one(judged("down")) and "MP2307 Rev. 1.9, page 3" in one(judged("down"))
    # `floats` is no pull: the pin is still this check's to ask about
    assert "this part is not in rules/power-up.json" in one(judged("floats"), "not judged")


@pytest.mark.parametrize(
    ("name", "kind", "net", "status"),
    [
        ("~{RESET}", "in", GND, "fail"),
        ("nRESET", "in", GND, "fail"),
        ("~{SHDN}", "in", GND, "fail"),
        ("~{SHDN}", "in", V33, ""),
        ("SHDN", "in", GND, ""),  # drawn both ways: SHDN with no overbar may be off when high
        ("EN/UVLO", "in", None, "not judged"),
        ("BOOTSEL", "in", None, "not judged"),
        ("SYS_RST#", "x", None, "not judged"),
        ("USB_A_EN", "x", None, ""),  # a module's output has such a name too
        ("EN", "o", None, ""),
        ("FB", "in", None, ""),
    ],
)
def test_the_pins_of_an_unknown_part_are_read_by_name(name, kind, net, status):
    pins = {"1": ("VDD", "p", V33), "2": ("GND", "p", GND), "3": (name, kind, net)}
    lines = found({"U1": ("X:THING", "THING", pins)})
    assert [k for k, v in lines.items() if v] == ([status] if status else []), lines


def test_a_bootstrap_pin_is_no_strap():
    pins = {"1": ("VIN", "p", V5), "2": ("GND", "p", GND), "3": ("BOOT1", "x", "B1"), "4": ("SW1", "x", "SW")}
    assert found({"U1": ("X:BB", "BB", pins), "C1": C("B1", "SW", "100n")}) == CLEAN
    assert "BOOT1" in one(found({"U1": ("X:BB", "BB", pins), "C1": C("B1", GND, "100n")}), "not judged")


# ---------------------------------------------------------------- what tries to fool it


def test_a_pull_marked_dnp_or_left_out_of_the_bom_holds_nothing():
    parts = {"U1": buck("EN"), "R1": R(V5, "EN")}
    assert found(parts) == CLEAN
    assert "(R1 is marked DNP)" in one(found(parts, dnp=("R1",)))
    assert "R1 is left out of the BOM" in one(found(parts, no_bom=("R1",)))


def test_a_net_named_as_a_supply_that_nothing_feeds_is_no_supply():
    assert "nothing holds it" in one(found({"U1": buck("EN"), "R1": R("+3V3_X", "EN")}))
    plug = ("Connector_Generic:Conn_01x01", "", {"1": ("Pin_1", "x", "VBUS_EN")})
    assert "J1 may be unplugged" in one(found({"U1": buck("VBUS_EN"), "J1": plug}))


def test_a_part_renamed_or_drawn_from_another_library_is_still_known():
    strap = {"R7": R(V33, "CS")}
    assert "IO12" in one(found(esp32("WIFI", "My_Parts:ESP32_WROOM_32E", IO12="CS") | strap))
    parts = esp32("WIFI", "My_Parts:RADIO", IO12="CS") | strap
    symbol, value, pins = parts["U1"]
    parts["U1"] = (symbol, value, pins, {"MPN": "ESP32-WROOM-32E-N4"})
    assert "IO12" in one(found(parts))


def test_a_known_part_whose_symbol_renames_its_straps_is_not_judged():
    parts = esp32()
    symbol, value, pins = parts["U1"]
    parts["U1"] = (
        symbol,
        value,
        {k: ("P" + v[0], *v[1:]) if v[0].startswith("IO") else v for k, v in pins.items()},
    )
    lines = found(parts)
    assert len(lines["not judged"]) == 2 and "has no pin named GPIO0 or IO0" in lines["not judged"][0], lines


def test_a_resistor_array_and_an_unreadable_value_are_read_for_what_they_are():
    pack = ("Device:R_Pack02", "10k", {"1": ("R1.1", "x", "CS"), "4": ("R1.2", "x", V33),
                                       "2": ("R2.1", "x", None),
                                       "3": ("R2.2", "x", None)})  # fmt: skip
    assert "RN1 holds it high" in one(found(esp32(IO12="CS") | {"RN1": pack}))
    odd = found(esp32(IO0="BOOT") | {"R5": R("BOOT", GND, "see note")})
    assert "R5 has a value that is no number" in one(odd, "not judged")


def test_a_pull_through_a_second_resistor_and_a_ferrite_is_found():
    bead = ("Device:FerriteBead_Small", "600R", {"1": ("", "x", "M"), "2": ("", "x", "N")})
    parts = esp32(IO12="CS") | {"R7": R("CS", "M", "1k"), "FB1": bead, "R8": R("N", V33, "1k")}
    assert "holds it high" in one(found(parts))


def test_a_changeover_switch_holds_a_pin_in_both_positions_and_only_from_its_middle():
    def switch(one_side, common, other):
        return (
            "Switch:SW_SPDT",
            "",
            {"1": ("A", "x", one_side), "2": ("B", "x", common), "3": ("C", "x", other)},
        )

    assert found({"U1": buck("EN"), "SW1": switch(V5, "EN", GND)}) == CLEAN
    assert "nothing holds it" in one(found({"U1": buck("EN"), "SW1": switch("EN", V5, GND)}))
    assert "nothing holds it" in one(found({"U1": buck("EN"), "SW1": switch(V5, "EN", None)}))


@pytest.mark.parametrize(
    ("entries", "says"),
    [
        ({"U1.EN": {"open": "high", "document": "d", "where": "p"}}, "its document says otherwise"),
        (
            {"U1.EN": {"driven": "J9.1", "level": "high", "why": "w"}},
            "no such pin of another part is on the net",
        ),
        (
            {"U1.EN": {"driven": "U1.4", "level": "high", "why": "w"}},
            "no such pin of another part is on the net",
        ),
        ({"U7.EN": {"level": "high", "why": "w"}}, "no reset, strap or enable pin"),
    ],
)
def test_a_declaration_that_lies_fails(entries, says):
    lines = found({"U1": buck("EN")}, entries)
    assert any(says in line for line in lines["fail"]), lines


def test_a_wanted_level_is_still_measured_against_the_board():
    want = {"U1.IO0": {"level": "low", "why": "this fixture always starts the download mode"}}
    low = esp32(IO0="BOOT") | {"R5": R("BOOT", GND, "1k")}
    assert found(low, want) == CLEAN
    assert "this project wants low" in one(found(esp32(), want))


@pytest.mark.parametrize(
    ("text", "says"),
    [
        ("{", "not JSON"),
        ('{"pins": {}, "x": 1}', "and nothing else"),
        ('{"pins": {"U1.EN": {"opne": "high"}}}', "no such key: opne"),
        ('{"pins": {"U1.EN": {"open": "high"}}}', "open needs `document` and `where`"),
        ('{"pins": {"U1.EN": {"level": "on", "why": "w"}}}', "level is high or low"),
        ('{"pins": {"U1.EN": {"level": "low"}}}', "need `why`"),
        ('{"pins": {"U1.EN": {"level": "low", "why": " "}}}', "every value is a text"),
        ('{"pins": {"U1.EN": {"driven": "J1.1", "why": "w"}}}', "driven needs `level`"),
        ('{"pins": {"U1.EN": {"why": "w"}}}', "says neither open nor level"),
    ],
)
def test_a_file_that_says_nothing_is_refused_with_its_place(tmp_path, text, says):
    path = tmp_path / "pins.json"
    path.write_text(f'{{"power-up-state": {text}}}', encoding="utf-8")
    with pytest.raises(powerup.Refusal, match=re.escape(says)):
        powerup.read_project(path)


# ---------------------------------------------------------------- the pack and the hint


def test_every_rule_of_the_pack_names_a_document_of_it_and_a_place():
    pack = powerup.read_pack()
    for name, family in pack["parts"].items():
        re.compile(family["match"])
        for rule in family["pins"]:
            assert rule.get("document", family["document"]) in pack["documents"], name
            assert rule["role"] in ("strap", "reset", "enable") and rule["says"] and rule["where"], name
            assert rule["open"] in ("high", "low", "forbidden", "unsaid"), name
            assert rule["names"] == [n.upper() for n in rule["names"]], name


def test_next_says_what_to_do_about_each_line():
    unknown = one(found({"U1": buck(None, "X:MP2307", "MP2307")}), "not judged")
    for line, word in ((unknown, "with the page"), (one(found({"U1": buck(GND)})), "last sentence")):
        do, read = guide.hint("erc", line)
        assert word in do and read == 'rules/README.md, "The power-up check, by part"'
    assert "\n## The power-up check, by part\n" in (ROOT / "rules" / "README.md").read_text(encoding="utf-8")


# ---------------------------------------------------------------- the gate on the fixtures

WANTED = {
    "pass-power-up": (0, 0, ""),
    "fail-power-up-strap": (1, 1, "U1 pin 14 (IO12) on IO12: R5 holds it high"),
    "fail-power-up-load": (1, 1, "U1 pin 25 (IO0) on BOOT: "),
    "fail-power-up-reset": (1, 1, "U1 pin 3 (EN) on ESP_EN: nothing holds it while the board powers up "
                            "(C3 is a capacitor)"),
    "fail-power-up-enable": (1, 1, "U3 pin 4 (EN) on VBUS_ON: nothing holds it"),
    "fail-power-up-off": (1, 1, "U2 pin 3 (EN) on GND: GND holds it low, which keeps the part off"),
    "fail-power-up-unsaid": (0, 1, "not judged: U2 pin 3 (EN)"),
}  # fmt: skip


@needs_kicad
@pytest.mark.parametrize("name", WANTED)
def test_the_erc_gate_judges_each_fixture(tmp_path, name):
    """This check's own part of the gate, plain and with --strict; a plain run fails on no other check's
    line. tests/test_pins_group.py holds every line of every check on these boards."""
    plain, strict, says = WANTED[name]
    for flags, code in (([], plain), (["--strict"], strict)):
        run = subprocess.run(
            [sys.executable, str(CLI), "erc", str(BOARDS / name), "--out", str(tmp_path), "--json", *flags],
            capture_output=True, text=True, check=False,
        )  # fmt: skip
        record = json.loads(run.stdout)[0]
        own = record["details"]["power_up"]
        lines = own["failures"] or own["warnings"]
        assert own["red"] == bool(code), (flags, record)
        assert flags or run.returncode == code, record
        assert all(line.startswith("power-up-state: ") for line in lines), lines
        assert [says in line for line in lines] == ([True] if says else []), lines
        counts = record["details"]["counts"]
        assert counts["error"] == counts["warning"] == 0, "KiCad's own ERC sees none of the 6 faults"


@needs_kicad
def test_the_fixtures_are_what_their_design_files_write(tmp_path):
    for name in ("pass-power-up", "fail-power-up-load"):
        folder = tmp_path / "boards" / name
        shutil.copytree(BOARDS / name, folder)
        shutil.copy2(BOARDS / "power_up.py", folder.parent)
        run = subprocess.run(
            [sys.executable, str(CLI), "design", str(folder / "design.py"), "--check"],
            capture_output=True, text=True, check=False,
        )  # fmt: skip
        assert run.returncode == 0 and "2 files match design.py" in run.stdout, run.stdout + run.stderr


@needs_kicad
def test_a_schematic_marked_dnp_in_kicad_fails(tmp_path):
    """The attribute as KiCad writes it on R4, the power switch's pull-down."""
    folder = tmp_path / "board"
    shutil.copytree(BOARDS / "pass-power-up", folder, ignore=shutil.ignore_patterns("design.py", "build"))
    sch = folder / "power_up.kicad_sch"
    text = sch.read_text(encoding="utf-8")
    at = text.index('(property "Reference" "R4"')
    start = text.rindex("(dnp no)", 0, at)
    sch.write_text(text[:start] + "(dnp yes)" + text[start + len("(dnp no)") :], encoding="utf-8")
    run = subprocess.run(
        [sys.executable, str(CLI), "erc", str(folder)], capture_output=True, text=True, check=False
    )
    assert run.returncode == 1 and "R4 is marked DNP" in run.stdout, run.stdout
