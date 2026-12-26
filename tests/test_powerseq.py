"""The order supplies come up in and the charge at switch-on: tools/powerseq.py, on netlists written here
and, with KiCad, on the fixture boards of tests/boards/power_board.py through `workcenter erc`.

The numbers in the lines are worked out here:

    usb       22 uF on VBUS, where USB 2.0 section 7.2.4.1 allows 10 uF
    switch    47 uF x 72 mV/us = 3.38 A, over the 2.5 A the TPS22917 stands; with 1 nF on CT the slew is
              2300 / 1000 = 2.3 mV/us and the current 108 mA
    fuse      4.7 uF x 5.25 V x 5.25 V / (2 x 0.5 ohm) = 1.30e-4 A2s
"""

from __future__ import annotations

import json
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
CLI = ROOT / "tools" / "workcenter"
BOARDS = ROOT / "tests" / "boards"
sys.path.insert(0, str(ROOT / "tools"))
import battery  # noqa: E402
import guide  # noqa: E402
import powerseq  # noqa: E402
import ratings  # noqa: E402

needs_kicad = pytest.mark.skipif(shutil.which("kicad-cli") is None, reason="kicad-cli is not installed")
CITES = {
    "usb-20": "section 7.2.4.1, page 177",
    "ti-slvsdw8b": "section 7.6, page 7; section 7.1, page 5",
}
C, R, L = "Device:C", "Device:R", "Device:L"
CONN = "Connector_Generic:Conn_01x02"
USB = "Connector:USB_C_Receptacle_USB2.0_16P"
LDO = "Regulator_Linear:AP2112K-3.3"
P, I, O, W, G = "passive", "input", "output", "power_in", "power_out"  # noqa: E741


def part(ref, symbol, pins, value="", footprint="", dnp=False, bom=True, words=""):  # noqa: PLR0913
    """A part and its pins: {number: (name, KiCad's type, net)}. `words` is its library's description."""
    return locals()


def cap(ref, net, value="1u", **more):
    return part(ref, C, {"1": ("", P, net), "2": ("", P, "GND")}, value, **more)


def res(ref, a, b, value="10k"):
    return part(ref, R, {"1": ("", P, a), "2": ("", P, b)}, value)


def plug(net="IN", ref="J1", symbol=CONN, name="Pin_1", **more):
    return part(ref, symbol, {"1": (name, P, net), "2": ("Pin_2", P, "GND")}, **more)


def ldo(ref, a, b, enable=None, symbol=LDO, good=None):
    pins = {"1": ("VIN", W, a), "2": ("GND", W, "GND"), "5": ("VOUT", G, b)}
    pins |= {"3": ("EN", I, enable)} if enable else {}
    pins |= {"4": ("PG", "open_collector", good)} if good else {}
    return part(ref, symbol, pins, symbol.split(":")[1])


def chip(ref, supplies, signals=None, value="CHIP", symbol="Lib:CHIP"):
    pins = {str(n): (name, W, net) for n, (name, net) in enumerate(supplies.items(), start=10)}
    return part(ref, symbol, pins | {"2": ("GND", W, "GND")} | (signals or {}), value)


def xml_of(*parts):
    comps, nets = [], {}
    for p in parts:
        flags = '<property name="dnp"/>' if p["dnp"] else ""
        flags += "" if p["bom"] else '<property name="exclude_from_bom"/>'
        lib, name = p["symbol"].split(":")
        comps.append(
            f'<comp ref="{p["ref"]}"><value>{p["value"]}</value><footprint>{p["footprint"]}</footprint>'
            f'<libsource lib="{lib}" part="{name}" description="{p["words"]}"/>{flags}</comp>'
        )
        for number, (called, kind, net) in p["pins"].items():
            nets.setdefault(net, []).append(
                f'<node ref="{p["ref"]}" pin="{number}" pinfunction="{called}" pintype="{kind}"/>'
            )
    body = "".join(f'<net name="{n}">{"".join(nodes)}</net>' for n, nodes in nets.items())
    return f"<export><components>{''.join(comps)}</components><nets>{body}</nets></export>"


def judged(*parts, facts=None, mpns=None, **stated):
    said = {k: stated.get(k, {}) for k in powerseq.KEYS}
    xml = xml_of(*parts)
    net, words = ratings.read_netlist(xml), battery.library_words(xml)
    return powerseq.Judge(net, powerseq.read_rules(), said, mpns, facts, words).run()


SRC = "the datasheet, page 1"


# ---------------------------------------------------------------- at plug-in


def usb(*more, value="10u", **stated):
    return judged(
        plug("VBUS", symbol=USB, name="VBUS"),
        ldo("U1", "VBUS", "+3V3"),
        cap("C1", "VBUS", value),
        *more,
        **stated,
    )


def test_a_usb_port_charges_10_uf_and_no_more():
    held = usb()
    assert not held.fails and not held.unjudged and "charges 10 uF" in held.held[0]
    (line,) = usb(cap("C2", "VBUS", "100n")).fails
    assert line.startswith(
        "power-sequence: usb: J1 pin 1 (VBUS) charges 10.1 uF at plug-in: C1 10u, C2 100n; the limit is 10 uF"
    )
    assert "section 7.2.4.1, page 177" in line


@pytest.mark.parametrize(
    "way",
    [
        part("F1", "Device:Fuse", {"1": ("", P, "VBUS"), "2": ("", P, "B")}),
        part("FB1", "Device:FerriteBead", {"1": ("", P, "VBUS"), "2": ("", P, "B")}),
        part("L1", L, {"1": ("", P, "VBUS"), "2": ("", P, "B")}, "10u"),
        res("R1", "VBUS", "B", "0R"),
        res("R1", "VBUS", "B", "10"),
        part("D1", "Diode:SS34", {"1": ("K", P, "B"), "2": ("A", P, "VBUS")}),
        part(
            "Q1", "Transistor_FET:AO3401A", {"1": ("G", I, "GND"), "2": ("S", P, "B"), "3": ("D", P, "VBUS")}
        ),
    ],
    ids=["fuse", "ferrite", "coil", "0-ohm", "10-ohm", "diode", "fet-always-on"],
)
def test_what_stands_behind_a_wire_or_a_diode_charges_too(way):
    report = usb(way, chip("U2", {"VCC": "B"}), cap("C2", "B", "22u"))
    assert [x for x in report.fails if "charges 32 uF" in x], report


def test_a_resistor_of_a_unit_load_and_a_regulator_stop_the_charge():
    """44 ohm is the load USB 2.0 puts beside its 10 uF: behind that much the charge is limited to it."""
    assert not usb(res("R1", "VBUS", "B", "47"), chip("U2", {"VCC": "B"}), cap("C2", "B", "22u")).fails
    assert not usb(cap("C2", "+3V3", "47u")).fails


@pytest.mark.parametrize(
    "more",
    [
        {"ref": "X9"},  # another reference
        {"symbol": "Mine:MLCC", "footprint": "Capacitor_SMD:C_0805"},  # another library
        {"bom": False},  # left out of the BOM, still on the board
    ],
    ids=["reference", "library", "bom"],
)
def test_a_renamed_capacitor_still_counts(more):
    c = cap("C2", "VBUS", "22u") | more
    assert usb(c).fails


def test_a_part_marked_dnp_is_not_on_the_board():
    assert not usb(cap("C2", "VBUS", "22u", dnp=True)).fails


def test_a_capacitor_whose_value_is_no_number_is_not_judged():
    (line,) = usb(cap("C2", "VBUS", "bulk")).unjudged
    assert "C2 has no capacitance in its Value" in line


def test_a_capacitor_array_is_not_judged():
    array = part(
        "CN1", "Device:C_Pack02", {str(n): ("", P, "VBUS" if n < 3 else "GND") for n in range(1, 5)}, "10u"
    )
    (line,) = usb(array, value="1u").unjudged
    assert "CN1 has no capacitance in its Value" in line


def test_a_port_drawn_with_another_symbol_or_net_name_is_still_a_port():
    parts = (ldo("U1", "PWR_A", "+3V3"), cap("C1", "PWR_A", "22u"))
    assert judged(plug("PWR_A", symbol="Mine:RECEPTACLE", name="VBUS"), *parts).fails
    named = plug("PWR_A", symbol="Mine:JACK", footprint="Connector_USB:USB_C_Receptacle_GCT")
    assert judged(named, *parts).fails


def test_a_ground_and_a_supply_are_read_where_no_pin_has_a_power_type():
    """A ground by another name, and a symbol whose VCC is `passive` beside a typed GND."""
    port = part("J1", USB, {"1": ("VBUS", P, "A"), "2": ("GND", P, "N1")})
    c = part("C1", C, {"1": ("", P, "A"), "2": ("", P, "N1")}, "22u")
    chip_ = part("U1", "Mine:CHIP", {"1": ("VCC", P, "A"), "2": ("VSS", W, "N1")})
    assert judged(port, c, chip_).fails
    two = {"1": ("VDDA", P, "A"), "3": ("VDDIO", P, "B"), "2": ("GND", W, "GND")}
    parts = (plug("A"), plug("B", "J2"), part("U1", "Mine:CHIP", two))
    assert "stands on VDDA on A, VDDIO on B" in judged(*parts).unjudged[0]


def test_a_host_port_fed_by_another_connector_is_a_source_line():
    port = plug("+5V", "J2", "Connector:USB_A", "VBUS")
    report = judged(plug("+5V"), port, ldo("U1", "+5V", "+3V3"), cap("C1", "+5V", "120u"))
    assert not report.fails and report.unjudged[0].startswith("power-sequence: source: not judged: ")


def test_a_statement_about_a_usb_port_is_refused():
    (line,) = usb(sources={"VBUS": {"farads_max": 1.0, "source": SRC}}).fails
    assert "states a source for VBUS, which is the USB port J1" in line


HEADER = (plug("IN"), ldo("U1", "IN", "+3V3"), cap("C1", "IN", "10u"))


def test_a_source_nobody_states_is_not_judged():
    (line,) = judged(*HEADER).unjudged
    assert line.startswith(
        "power-sequence: source: not judged: J1 pin 1 (IN) charges 10 uF at switch-on (C1 10u)"
    )
    assert '"sources": {"IN": ' in line


@pytest.mark.parametrize(
    ("said", "good"),
    [
        ({"farads_max": 10e-6}, True),
        ({"farads_max": 4.7e-6}, False),
        ({"limits_itself": True}, True),
        ({"volts": 5, "rise_seconds": 1e-3, "amps_max": 0.05}, True),  # 10 uF x 5 V / 1 ms = 50 mA
        ({"volts": 5, "rise_seconds": 1e-3, "amps_max": 0.049}, False),
        ({"volts": 5, "ohms_min": 0.5, "amps_max": 10}, True),
        ({"volts": 5, "ohms_min": 0.5, "amps_max": 9.9}, False),
    ],
)
def test_a_stated_source_is_held(said, good):
    report = judged(*HEADER, sources={"IN": said | {"source": SRC}})
    assert (not report.fails) == good and not report.unjudged, report


def test_the_charge_through_a_fuse():
    f = part("F1", "Device:Fuse", {"1": ("", P, "IN"), "2": ("", P, "B")})
    parts = (plug("IN"), f, ldo("U1", "B", "+3V3"), cap("C1", "B", "100u"))
    source = {"IN": {"limits_itself": True, "source": SRC}}
    assert (
        "power-sequence: fuse: not judged: F1 charges C1 100u" in judged(*parts, sources=source).unjudged[0]
    )
    said = {"volts": 12, "ohms_min": 0.1, "source": SRC}  # 100 uF x 144 / 0.2 = 0.072 A2s
    assert not judged(*parts, sources=source, fuses={"F1": said | {"melting_a2s": 0.08}}).fails
    (line,) = judged(*parts, sources=source, fuses={"F1": said | {"melting_a2s": 0.07}}).fails
    assert "F1 takes 0.072 A2s while 100 uF charges to 12 V; it melts at 0.07 A2s" in line


# ---------------------------------------------------------------- switches


def switch(ct=None, value="TPS22917", symbol="Power_Management:TPS22917DBV", load="47u", **stated):
    pins = {"1": ("VIN", W, "+3V3"), "2": ("GND", W, "GND"), "3": ("ON", I, "+3V3"), "6": ("VOUT", G, "SW3")}
    parts = [*HEADER, cap("C2", "SW3", load), chip("U3", {"VCC": "SW3"})]
    if ct:
        pins["4"] = ("CT", O, "CT")
        parts.append(part("C3", C, {"1": ("", P, "+3V3"), "2": ("", P, "CT")}, ct))
    parts.append(part("U2", symbol, pins, value))
    stated.setdefault("sources", {"IN": {"limits_itself": True, "source": SRC}})
    return judged(*parts, **stated)


def test_a_load_switch_s_charge_current_is_held_to_its_pulse_rating():
    (line,) = switch().fails
    assert "U2 (TPS22917) charges 47 uF on SW3 at 72 V/ms: 3.38 A" in line and "its limit is 2.5 A" in line
    held = switch(ct="1n")
    assert not held.fails and any("at 2.3 V/ms: 108 mA" in x for x in held.held)
    assert switch(ct="47p").fails  # under the 100 pF the datasheet's slew starts at


def test_a_switch_that_is_not_known_is_not_judged_until_it_is_stated():
    unknown = {"value": "XYZ1", "symbol": "Power_Management:XYZ1"}
    assert "power-sequence: switch: not judged: U2 (XYZ1)" in switch(**unknown).unjudged[0]
    said = {"volts": 3.3, "rise_seconds": 1e-3, "source": SRC}
    assert not switch(**unknown, switches={"U2": said | {"amps_max": 0.2}}).fails
    assert switch(**unknown, switches={"U2": said | {"amps_max": 0.1}}).fails


def test_a_statement_about_a_part_via_knows_is_refused():
    lie = {"U2": {"volts": 3.3, "rise_seconds": 1, "amps_max": 9, "source": SRC}}
    assert any("states U2, which Via knows" in x for x in switch(switches=lie).fails)


def test_a_transistor_that_switches_a_rail_is_asked_for_its_rise():
    q = part(
        "Q1", "Transistor_FET:AO3401A", {"1": ("G", I, "GATE"), "2": ("S", P, "+3V3"), "3": ("D", P, "SW3")}
    )
    drive = part("U9", "Lib:MCU", {"1": ("PA0", O, "GATE"), "2": ("VDD", W, "+3V3"), "3": ("GND", W, "GND")})
    report = judged(*HEADER, q, drive, cap("C2", "SW3", "47u"), chip("U3", {"VCC": "SW3"}))
    assert any(x.startswith("power-sequence: switch: not judged: Q1") for x in report.unjudged)


P_CHANNEL = "-4.0A Id, -30V Vds, P-Channel MOSFET, SOT-23"
N_CHANNEL = "5.7A Id, 30V Vds, N-Channel MOSFET, SOT-23"


def shared(symbol, words, source, drain):
    """A second supply on J3 that reaches SYS through Q1, beside a diode from IN; Q1's gate sits on IN."""
    pins = {"1": ("G", I, "IN"), "2": ("S", P, source), "3": ("D", P, drain)}
    return judged(
        plug("IN"),
        plug("AUX", ref="J3"),
        part("D1", "Device:D_Schottky", {"1": ("K", P, "SYS"), "2": ("A", P, "IN")}, "SS14"),
        part("Q1", symbol, pins, symbol.split(":")[1], words=words),
        res("R1", "IN", "GND", "100k"),
        cap("C2", "SYS", "10u"),
        ldo("U1", "SYS", "+3V3"),
    )


@pytest.mark.parametrize(
    ("symbol", "words", "source", "drain"),
    [
        ("Transistor_FET:AO3401A", P_CHANNEL, "SYS", "AUX"),
        ("Device:Q_PMOS_GSD", "", "SYS", "AUX"),
        ("Transistor_FET:AO3400A", N_CHANNEL, "AUX", "SYS"),
    ],
    ids=["p-channel", "p-channel-by-its-symbol", "n-channel"],
)
def test_a_transistor_whose_body_diode_passes_its_supply_is_no_load_switch(symbol, words, source, drain):
    """The diode inside it conducts from the supply to the load whatever the gate does: the capacitors
    behind it charge with the supply's own, and no gate sets a rate."""
    report = shared(symbol, words, source, drain)
    lines = report.fails + report.unjudged + report.held
    assert not [x for x in lines if ": switch: " in x], lines
    assert any("J3 pin 1 (AUX) charges 10 uF at switch-on (C2 10u)" in x for x in report.unjudged), lines


@pytest.mark.parametrize(
    ("symbol", "words", "source", "drain"),
    [
        ("Transistor_FET:AO3401A", P_CHANNEL, "AUX", "SYS"),
        ("Transistor_FET:AO3400A", N_CHANNEL, "SYS", "AUX"),
        ("Transistor_FET:XYZ", "", "SYS", "AUX"),
    ],
    ids=["p-channel", "n-channel", "a-channel-nothing-names"],
)
def test_a_transistor_whose_body_diode_blocks_is_still_asked_for_its_rise(symbol, words, source, drain):
    report = shared(symbol, words, source, drain)
    assert any(x.startswith("power-sequence: switch: not judged: Q1") for x in report.unjudged), report


# ---------------------------------------------------------------- order

ORDER = {"U3": {"first_then": [["CORE", "IO"]], "source": SRC}}


def ordered(*regulators, core="+1V1", io="+3V3", said=ORDER):
    parts = (plug("IN"), *regulators, chip("U3", {"CORE": core, "IO": io}))
    return judged(*parts, parts=said)


def test_an_order_is_read_from_what_feeds_and_enables_what():
    good = (
        (ldo("U1", "IN", "+1V1", "IN"), ldo("U2", "IN", "+3V3", "+1V1")),  # enabled by the first
        (ldo("U1", "IN", "+1V1", "IN"), ldo("U2", "+1V1", "+3V3")),  # fed from the first
        (ldo("U1", "IN", "+1V1", good="PG"), res("R1", "IN", "PG"), ldo("U2", "IN", "+3V3", "PG")),
        (ldo("U1", "IN", "+1V1"), res("R1", "+1V1", "E"), cap("C9", "E"), ldo("U2", "IN", "+3V3", "E")),
    )
    for regulators in good:
        report = ordered(*regulators)
        assert not report.fails and not report.unjudged, report
    (line,) = ordered(ldo("U1", "IN", "+1V1", "+3V3"), ldo("U2", "IN", "+3V3", "IN")).fails
    assert "needs CORE (+1V1) up before IO (+3V3), and +1V1 comes up after +3V3: U1 makes it" in line
    (line,) = ordered(ldo("U1", "IN", "+1V1", "IN"), ldo("U2", "IN", "+3V3", "IN")).fails
    assert "nothing makes +3V3 wait: U2 feeds it with no enable from +1V1" in line


def test_a_power_good_with_no_pull_up_makes_no_order():
    (line,) = ordered(ldo("U1", "IN", "+1V1", good="PG"), ldo("U2", "IN", "+3V3", "PG")).fails
    assert "U1's open-drain PG on PG has no pull-up" in line


def test_a_controlled_enable_leaves_the_order_not_judged():
    drive = part("U9", "Lib:MCU", {"1": ("PA0", O, "E"), "2": ("VDD", W, "+1V1"), "3": ("GND", W, "GND")})
    report = ordered(ldo("U1", "IN", "+1V1"), ldo("U2", "IN", "+3V3", "E"), drive)
    assert not report.fails and "U2 waits for E, which the schematic does not time" in report.unjudged[0]


def test_regulators_behind_a_coil_and_with_passive_pins_are_read():
    """A switching regulator's output stands behind its coil; a library may give every pin `passive`."""

    def buck(ref, net, enable):
        pins = {
            "1": ("VIN", P, "IN"),
            "2": ("GND", P, "GND"),
            "3": ("SW", P, f"SW{ref}"),
            "4": ("EN", P, enable),
        }
        return part(ref, "Mine:BUCK", pins), part(
            f"L{ref[1:]}", L, {"1": ("", P, f"SW{ref}"), "2": ("", P, net)}, "2.2u"
        )

    assert not ordered(*buck("U1", "+1V1", "IN"), *buck("U2", "+3V3", "+1V1")).fails
    assert ordered(*buck("U1", "+1V1", "+3V3"), *buck("U2", "+3V3", "IN")).fails


def test_a_part_on_2_supplies_that_nothing_states_is_not_judged():
    regulators = (ldo("U1", "IN", "+1V1"), ldo("U2", "IN", "+3V3"))
    (line,) = ordered(*regulators, said={}).unjudged
    assert "power-sequence: order: not judged: U3 (CHIP) stands on CORE on +1V1, IO on +3V3" in line
    assert not ordered(*regulators, said={"U3": {"any_order": True, "source": SRC}}).unjudged


def test_a_supply_the_part_makes_itself_is_no_second_supply():
    own = part(
        "U3",
        "MCU_RaspberryPi:RP2040",
        {
            "1": ("IOVDD", W, "+3V3"),
            "2": ("DVDD", W, "+1V1"),
            "3": ("VREG_VOUT", G, "+1V1"),
            "4": ("GND", W, "GND"),
        },
    )
    report = judged(plug("IN"), ldo("U1", "IN", "+3V3"), own, cap("C3", "+1V1"))
    assert not report.unjudged and not report.fails
    unsaid = chip("U3", {"VDD": "+3V3", "VDD_SPI": "SPI"})
    parts = (plug("IN"), ldo("U1", "IN", "+3V3"), unsaid, chip("U4", {"VCC": "SPI"}))
    assert judged(*parts).unjudged
    assert not judged(*parts, parts={"U3": {"makes": ["VDD_SPI"], "source": SRC}}).unjudged


def test_the_facts_via_holds_of_a_part():
    """A TXS0104E takes its 2 supplies in any order; an HD3SS3220 asks VDD5 first when 1 of its pins is
    pulled to another supply, and nothing when none is."""
    rails = (plug("IN"), ldo("U1", "IN", "+1V8"), ldo("U2", "IN", "+3V3"))
    assert not judged(*rails, chip("U3", {"V_{CCA}": "+1V8", "V_{CCB}": "+3V3"}, value="TXS0104E")).unjudged
    port = chip("U3", {"VDD5": "+1V8", "VCC33": "+3V3"}, {"1": ("DIR", I, "DIR")}, "HD3SS3220")
    assert not judged(*rails, port, res("R1", "DIR", "+1V8")).fails
    (line,) = judged(*rails, port, res("R1", "DIR", "+3V3")).fails
    assert "needs VDD5 (+1V8) up before VCC33 (+3V3)" in line and "section 6.3.12, page 18" in line
    lie = {"U3": {"any_order": True, "source": SRC}}
    assert any(
        "which Via knows" in x for x in judged(*rails, port, res("R1", "DIR", "+3V3"), parts=lie).fails
    )


# ---------------------------------------------------------------- a pin held up with its part off

FACTS = ratings.read_facts(BOARDS / "library" / "facts")


def fed(value, kind=I, driver=O, mpns=None, on="+3V3", **stated):
    """U4 stands on a rail a connector's pin switches; U5, on the rail before it, drives U4's pin 2."""
    drives = {"4": ("Y", driver, "SIG")}
    pins = {"5": ("VCC", W, "SW3"), "3": ("GND", W, "GND"), "2": ("A", kind, "SIG")}
    if value == "MSP430FR5720IRGE":
        pins = {"20": ("DVCC", W, "SW3"), "19": ("DVSS", W, "GND"), "1": ("P1.0", kind, "SIG")}
    return judged(
        plug("IN"),
        plug("ON", "J2"),
        ldo("U1", "IN", "+3V3"),
        ldo("U2", "+3V3", "SW3", "ON"),
        chip("U5", {"VCC": on}, drives),
        part("U4", "Lib:X", pins, value),
        facts=FACTS,
        mpns=mpns,
        **stated,
    )


def test_a_pin_driven_while_its_part_is_off():
    assert (
        "power-sequence: backfeed: not judged: U4 (X9) pin 2 (A) on SIG: U5 pin 4 on +3V3"
        in fed("X9").unjudged[0]
    )
    (line,) = fed("MSP430FR5720IRGE", "bidirectional", mpns={"U4": "MSP430FR5720IRGE"}).fails
    assert "its limit follows its supply, so the pin powers the part [MSP430FR572x datasheet" in line
    held = fed("SN74LVC1G17", mpns={"U4": "SN74LVC1G17DBVR"})
    assert not held.fails and not held.unjudged and any("the pin takes it" in x for x in held.held)
    assert not fed("X9", on="SW3").unjudged  # the driver falls with it
    assert not fed("X9", signals={"SIG": {"why": "firmware holds it low", "source": SRC}}).unjudged


def test_a_pull_up_to_a_rail_that_stays_up():
    parts = (plug("IN"), plug("ON", "J2"), ldo("U1", "IN", "+3V3"), ldo("U2", "+3V3", "SW3", "ON"))
    sensor = chip("U4", {"VDD": "SW3"}, {"3": ("SDA", "bidirectional", "SDA")})
    (line,) = judged(*parts, sensor, res("R1", "+3V3", "SDA")).unjudged
    assert "R1 on +3V3 can hold it up while SW3 is down (U2 switches SW3 by ON)" in line
    assert not judged(*parts, sensor, res("R1", "SW3", "SDA")).unjudged


def test_2_sources_that_come_and_go_apart():
    """A gauge on the cell and a processor on USB: with no cell the bus stands on a part with no supply."""
    parts = (plug("VBUS", symbol=USB, name="VBUS"), plug("BAT", "J2"), ldo("U1", "VBUS", "+3V3"))
    gauge = chip("U4", {"BAT": "BAT"}, {"3": ("SDA", "bidirectional", "SDA")})
    (line,) = judged(*parts, gauge, res("R1", "+3V3", "SDA")).unjudged
    assert "VBUS feeds +3V3 and not BAT" in line


# ---------------------------------------------------------------- power.json


@pytest.mark.parametrize(
    ("data", "said"),
    [
        ("[]", 'power.json under "power-sequence": an object is asked'),
        ('{"source": {}}', "an object with sources"),
        ('{"sources": {"IN": {"farads_max": 1e-5}}}', "`source` names the document"),
        ('{"sources": {"IN": {"farads_max": -1, "source": "page 1"}}}', "a number above 0"),
        ('{"sources": {"IN": {"farads_max": NaN, "source": "page 1"}}}', "a number above 0"),
        ('{"sources": {"IN": {"farads": 1, "source": "page 1"}}}', "`source` and farads_max or"),
        ('{"parts": {"U3": {"any_order": false, "source": "page 1"}}}', "only true is taken"),
        ('{"parts": {"U3": {"first_then": ["A", "B"], "source": "page 1"}}}', "pairs of 2 supply pins"),
        ("{", "power.json: not JSON"),
    ],
)
def test_a_file_that_is_not_as_the_gate_reads_it_is_refused(tmp_path, data, said):
    """`data` stands as the check's part of the file; the last one leaves the file no JSON."""
    (tmp_path / "power.json").write_text('{"power-sequence": ' + data + "}")
    with pytest.raises(ValueError, match="power.json") as refused:
        powerseq.read_stated(tmp_path / "power.json")
    assert said in str(refused.value)


def test_an_entry_that_nothing_asks_for_fails():
    entry = {"farads_max": 1.0, "source": SRC}
    (line,) = usb(sources={"+12V": entry}).fails
    head = 'power-sequence: stated: power.json under "power-sequence": sources: +12V: '
    assert line.startswith(head + "the board has nothing by that name")
    assert usb(parts={"U77": {"any_order": True, "source": SRC}}).fails
    wrong = {"U3": {"first_then": [["CORE", "VDDIO"]], "source": SRC}}
    assert (
        "has no supply pin VDDIO"
        in ordered(ldo("U1", "IN", "+1V1"), ldo("U2", "IN", "+3V3"), said=wrong).fails[0]
    )


def test_every_line_has_its_hint():
    """`workcenter next` answers a line of this check with the check's own page, and never with the last,
    general hint."""
    lines = usb(value="22u").fails + judged(*HEADER).unjudged + ["power-sequence: not run: power.json: x"]
    for line in lines:
        assert guide.hint("erc", line)[1] == "rules/power/README.md"


# ---------------------------------------------------------------- the fixture boards

FAULTS = {
    "usb": "power-sequence: usb: J1 pin A9 (+5V) charges 22 uF at plug-in: C1 22u; the limit is 10 uF",
    "switch": "power-sequence: switch: U2 (TPS22917DBV) charges 47 uF on +3V3_SW at 72 V/ms: 3.38 A",
    "order": "power-sequence: order: U3 (SN74LVC1T45DBV) needs VCCA (+3V3_SW) up before VCCB (+3V3)",
    "order-none": "power-sequence: order: U3 (SN74LVC1T45DBV) needs VCCA (+1V8) up before VCCB (+3V3), and "
    "nothing",
    "backfeed": "power-sequence: backfeed: U4 (MSP430FR5720IRGE) pin 1 (",
    "fuse": "power-sequence: fuse: F1 takes 0.00013 A2s while 4.7 uF charges to 5.25 V; it melts at 1e-05 "
    "A2s",
    "source": "power-sequence: source: J1 pin 1 (+5V) charges 4.7 uF at switch-on; its source gives 1 uF",
}


def erc(board: Path, out: Path, *flags: str) -> tuple[int, dict]:
    said = subprocess.run(
        [sys.executable, str(CLI), "--json", "erc", str(board), "--out", str(out), *flags],
        capture_output=True,
        text=True,
        check=False,
    )
    return said.returncode, json.loads(said.stdout)[0]


@needs_kicad
@pytest.mark.engine
def test_the_board_with_no_fault_passes_strict(tmp_path):
    code, record = erc(BOARDS / "pass-power-sequence", tmp_path, "--strict")
    assert code == 0, record
    assert record["summary"] == "0 errors, 0 warnings", "a board that holds adds nothing to the line"
    held = record["details"]["power_sequence"]["held"]
    assert any(line.startswith("power-sequence: usb: ") for line in held), held


@needs_kicad
@pytest.mark.engine
def test_a_supply_behind_a_body_diode_passes_strict_and_names_no_switch(tmp_path):
    """Q1's drain is on J3, its source on +5V and its gate on the port: J3 charges C1 through its diode."""
    code, record = erc(BOARDS / "pass-power-path", tmp_path, "--strict")
    assert code == 0, record
    assert record["summary"] == "0 errors, 0 warnings"
    held = record["details"]["power_sequence"]["held"]
    assert not [line for line in held if "Q1" in line], held
    assert any(line.startswith("power-sequence: source: J3 pin 1 (AUX) charges 4.7 uF") for line in held)
    assert any(line.startswith("power-sequence: usb: J1 pin A9 (VBUS) charges 5.7 uF") for line in held)


@needs_kicad
@pytest.mark.engine
@pytest.mark.parametrize("fault", FAULTS)
def test_each_planted_fault_fails_on_its_own_line(fault, tmp_path):
    code, record = erc(BOARDS / f"fail-power-{fault}", tmp_path)
    assert code == 1 and record["details"]["counts"]["error"] == 0
    (line,) = record["details"]["failures"]
    assert line.startswith(FAULTS[fault])


@needs_kicad
@pytest.mark.engine
def test_an_undeclared_source_is_a_warning_and_fails_strict(tmp_path):
    board = BOARDS / "fail-power-undeclared"
    code, record = erc(board, tmp_path)
    assert code == 0 and record["details"]["warnings"][0].startswith(
        "power-sequence: source: not judged: J1 pin 1 (+5V)"
    )
    code, record = erc(board, tmp_path, "--strict")
    assert code == 1 and len(record["details"]["failures"]) == 1


@needs_kicad
@pytest.mark.engine
def test_a_file_the_gate_refuses_fails_the_gate(tmp_path):
    shutil.copytree(BOARDS / "pass-power-sequence", tmp_path / "b")
    (tmp_path / "b" / "power.json").write_text('{"power-sequence": {"sources": {"+5V": {}}}}')
    code, record = erc(tmp_path / "b", tmp_path / "out")
    assert code == 1 and record["details"]["failures"] == [
        'power-sequence: not run: power.json under "power-sequence": sources: +5V: `source` and farads_max '
        "or limits_itself or amps_max+ohms_min+volts or amps_max+rise_seconds+volts are asked, and no other "
        "key"
    ]
    # a file that is no JSON is 1 line of the gate, and none of its 3 checks runs
    (tmp_path / "b" / "power.json").write_text("{")
    code, record = erc(tmp_path / "b", tmp_path / "out")
    assert code == 1 and len(record["details"]["failures"]) == 1
    assert record["details"]["failures"][0].startswith("power.json: not JSON: ")
    assert record["summary"] == "0 errors, 0 warnings, power.json: not read"


def test_the_fixtures_are_what_their_design_files_write():
    sys.path.insert(0, str(BOARDS))
    sys.dont_write_bytecode = True  # no __pycache__ beside power_board.py: a test lists the folders there
    import kicadgen
    import power_board

    if not (kicadgen.SYMBOL_DIR / "Connector_Generic.kicad_sym").is_file():
        pytest.skip("KiCad symbol libraries are not installed")
    for fault in (*power_board.FAULTS, "path"):
        passing = {"": "pass-power-sequence", "path": "pass-power-path"}
        folder = BOARDS / passing.get(fault, f"fail-power-{fault}")
        built = power_board.build(fault)
        assert (folder / "power.kicad_pro").read_text(encoding="utf-8") == built.project()
        # KiCad's own library text moves between patch releases (AGENTS.md, landmines): the parts are held
        text = (folder / "power.kicad_sch").read_text(encoding="utf-8")
        for one in built.parts:
            assert f'"{one.ref}"' in text and f'"{one.value}"' in text
