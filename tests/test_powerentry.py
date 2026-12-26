"""The power entry check (tools/powerentry.py, `input-protection`): every place power enters a board has
something against a reversed source, a fuse or a limit, and a clamp where the source can surge.

The circuits here are netlists built in the test, with the symbols and pin types KiCad's library gives; the
last tests run the ERC gate on the fixture boards of tests/boards/power_entry.py.
"""

from __future__ import annotations

import json
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "tools"))
import powerentry as pe  # noqa: E402
import ratings  # noqa: E402

# The documents this file cites, by their ids in rules/references/index.json (`workcenter references rules`).
CITES = {"ti-slva862a": "section 3.8, figure 14(c), page 9", "ti-sluaal8": "section 3, page 4"}

CLI = ROOT / "tools" / "workcenter"
BOARDS = ROOT / "tests" / "boards"
KICAD = shutil.which("kicad-cli")

TERMINAL = ("Connector:Screw_Terminal_01x02", "TerminalBlock_Phoenix:MKDS_1x02")
HEADER = ("Connector_Generic:Conn_01x02", "Connector_PinHeader_2.54mm:PinHeader_1x02_P2.54mm_Vertical")
JST = ("Connector_Generic:Conn_01x02", "Connector_JST:JST_PH_S2B-PH-K_1x02_P2.00mm_Horizontal")
SYMBOLS = {  # kind -> symbol, footprint, description, pins: number -> (name, type)
    "fuse": (
        "Device:Fuse",
        "Fuse:Fuse_1206_3216Metric",
        "Fuse",
        {"1": ("", "passive"), "2": ("", "passive")},
    ),
    "r": (
        "Device:R",
        "Resistor_SMD:R_0603_1608Metric",
        "Resistor",
        {"1": ("", "passive"), "2": ("", "passive")},
    ),
    "c": (
        "Device:C",
        "Capacitor_SMD:C_0603_1608Metric",
        "Capacitor",
        {"1": ("", "passive"), "2": ("", "passive")},
    ),
    "l": (
        "Device:L",
        "Inductor_SMD:L_0603_1608Metric",
        "Inductor",
        {"1": ("1", "passive"), "2": ("2", "passive")},
    ),
    "d": (
        "Device:D_Schottky",
        "Diode_SMD:D_SMA",
        "Schottky diode",
        {"1": ("K", "passive"), "2": ("A", "passive")},
    ),
    "tvs": (
        "Device:D_Zener",
        "Diode_SMD:D_SMA",
        "Zener diode",
        {"1": ("K", "passive"), "2": ("A", "passive")},
    ),
    "bitvs": (
        "Device:D_TVS",
        "Diode_SMD:D_SMA",
        "Bidirectional transient-voltage-suppression diode",
        {"1": ("A1", "passive"), "2": ("A2", "passive")},
    ),
    "pmos": (
        "Transistor_FET:Q_PMOS_GSD",
        "Package_TO_SOT_SMD:SOT-23",
        "P-MOSFET transistor, gate/source/drain",
        {"1": ("G", "input"), "2": ("S", "passive"), "3": ("D", "passive")},
    ),
    "nmos": (
        "Transistor_FET:Q_NMOS_GSD",
        "Package_TO_SOT_SMD:SOT-23",
        "N-MOSFET transistor, gate/source/drain",
        {"1": ("G", "input"), "2": ("S", "passive"), "3": ("D", "passive")},
    ),
    "ldo": (
        "Regulator_Linear:L7805",
        "Package_TO_SOT_SMD:TO-252-2",
        "Positive 1.5A regulator",
        {"1": ("IN", "power_in"), "2": ("GND", "power_in"), "3": ("OUT", "power_out")},
    ),
    "mcu": (
        "MCU:X",
        "Package_QFP:LQFP-32",
        "Microcontroller",
        {"1": ("VDD", "power_in"), "2": ("VSS", "power_in"), "3": ("PA0", "bidirectional")},
    ),
    "usb": (
        "Connector:USB_C_Receptacle_PowerOnly_6P",
        "Connector_USB:USB_C",
        "USB Power-Only Type-C receptacle",
        {"A9": ("VBUS", "passive"), "A5": ("CC1", "bidirectional"), "A12": ("GND", "passive")},
    ),
}


def circuit(parts: dict, off_bom=()) -> tuple[ratings.Netlist, dict[str, str]]:
    """{ref: (kind or (symbol, footprint), value, {pin: net})} -> the netlist and each part's library text."""
    out, texts, nets = {}, {}, {}
    for ref, (kind, value, pins) in parts.items():
        symbol, footprint, text, types = SYMBOLS[kind] if isinstance(kind, str) else (*kind, "connector", {})
        out[ref] = ratings.Part(ref, value, footprint, symbol, ref not in off_bom, {}, dict(pins))
        texts[ref] = text
        for pin, net in pins.items():
            name, sort = types.get(pin, (f"Pin_{pin}", "passive"))
            nets.setdefault(net, []).append(ratings.Node(ref, pin, name, sort, False))
    return ratings.Netlist(out, nets), texts


# A 12 V source on a terminal: a fuse, a P-channel transistor, a TVS, a regulator.
GOOD = {
    "J1": (TERMINAL, "IN", {"1": "+12V", "2": "GND"}),
    "F1": ("fuse", "500mA", {"1": "+12V", "2": "FUSED"}),
    "Q1": ("pmos", "DMP3099L", {"1": "GATE", "2": "VIN", "3": "FUSED"}),
    "R1": ("r", "10k", {"1": "GATE", "2": "GND"}),
    "D1": ("tvs", "SMAJ15A", {"1": "VIN", "2": "GND"}),
    "U1": ("ldo", "L78M05", {"1": "VIN", "2": "GND", "3": "+5V"}),
    "J2": (HEADER, "OUT", {"1": "+5V", "2": "GND"}),
}
CARRIES = {"amps": 2.0, "document": "a terminal's datasheet", "where": "page 1"}
STATED = pe.Stated(entries={"J1": {"from": "adapter", "why": "a mains adapter", "carries": CARRIES}})


def judged(parts: dict, stated: pe.Stated = STATED, off_bom=(), **more) -> list[pe.Finding]:
    net, texts = circuit(parts, off_bom)
    return pe.judge(net, texts, stated, **more)


def bad(parts: dict, stated: pe.Stated = STATED, off_bom=(), **more) -> list[str]:
    found = judged(parts, stated, off_bom, **more)
    return [f"{f.status}: {f.text}" for f in found if f.status in ("fail", "not judged")]


def without(*refs: str, **changed) -> dict:
    return {k: v for k, v in (GOOD | changed).items() if k not in refs}


def test_a_protected_way_in_holds_each_of_the_3_protections():
    found = judged(GOOD)
    assert [f.text.split(": ")[1] for f in found if f.status == "hold"] == [
        "reverse connection", "over-current", "surge",
    ]  # fmt: skip
    assert not bad(GOOD)
    # the header behind the regulator is a way out, and the report says who drives it
    found = judged(GOOD | {"U2": ("mcu", "MCU", {"1": "+5V", "2": "GND", "3": "IO"})})
    assert any(f.status == "note" and "J2: U1 drives it" in f.text for f in found)


def test_a_bare_way_in_fails_on_each_protection_with_its_place_document_and_step():
    bare = {
        "J1": GOOD["J1"],
        "U1": ("ldo", "L78M05", {"1": "+12V", "2": "GND", "3": "+5V"}),
    }
    lines = bad(bare)
    assert len(lines) == 3 and all(s.startswith("fail: J1 pin 1 (+12V): ") for s in lines)
    assert "a reversed source reaches U1 pin 1 (+12V): fit a diode in series" in lines[0]
    assert "no fuse or current limit stands before U1 pin 1 (+12V): fit a fuse" in lines[1]
    assert "a source of 12 V surges and no clamp stands from its way in to ground: fit a TVS" in lines[2]
    sources = [f.source for f in judged(bare) if f.status == "fail"]
    assert [s.split(",")[0] for s in sources] == ["SLVA139", "SLVA862A", "SLUAAL8"]
    assert all("page" in s for s in sources)


def test_a_transistor_the_wrong_way_round_blocks_nothing():
    turned = GOOD | {"Q1": ("pmos", "DMP3099L", {"1": "GATE", "2": "FUSED", "3": "VIN"}),
                     "D1": ("bitvs", "SMAJ15CA", {"1": "VIN", "2": "GND"})}  # fmt: skip
    (line,) = bad(turned)
    assert "through Q1, whose source stands at the input: turn it, the drain at the input" in line


def test_a_fuse_and_a_1_way_clamp_are_reverse_protection_and_a_clamp_alone_is_none():
    """TI SLVA862A, section 3.8, figure 14(c), page 9: the fuse blows through the clamp."""
    crowbar = without("Q1", "R1", F1=("fuse", "500mA", {"1": "+12V", "2": "VIN"}))
    assert not bad(crowbar)
    held = next(f for f in judged(crowbar) if "reverse" in f.text)
    assert "F1 and D1" in held.text
    alone = without("Q1", "R1", "F1", J1=(TERMINAL, "IN", {"1": "VIN", "2": "GND"}))
    assert any("reverse connection" in s for s in bad(alone))
    # a clamp of 2 ways conducts neither way at the source's voltage
    both = crowbar | {"D1": ("bitvs", "SMAJ15CA", {"1": "VIN", "2": "GND"})}
    assert ["reverse connection" in s for s in bad(both)] == [True]


def test_a_series_diode_and_a_transistor_in_the_return_each_block():
    diode = without("R1", Q1=("d", "SS34", {"2": "FUSED", "1": "VIN"}))
    assert not bad(diode)
    backwards = without("R1", Q1=("d", "SS34", {"1": "FUSED", "2": "VIN"}))
    assert bad(backwards), "a diode that blocks the normal current leaves U1 with no way in"
    low = without(
        "Q1",
        J1=(TERMINAL, "IN", {"1": "+12V", "2": "RETURN"}),
        F1=("fuse", "500mA", {"1": "+12V", "2": "VIN"}),
        D1=("bitvs", "SMAJ15CA", {"1": "VIN", "2": "GND"}),
        Q2=("nmos", "X", {"1": "GATE", "2": "GND", "3": "RETURN"}),
        R1=("r", "10k", {"1": "GATE", "2": "VIN"}),
    )
    assert not [s for s in bad(low) if "reverse" in s]


def test_the_clamp_is_asked_over_5v_and_stands_the_right_way():
    assert ["surge" in s for s in bad(without("D1"))] == [True]
    turned = bad(without(D1=("tvs", "SMAJ15A", {"2": "VIN", "1": "GND"})))
    assert ["D1 stands the wrong way round" in s for s in turned] == [True]
    five = {
        k: (a, b, {p: n.replace("+12V", "+5V_IN") for p, n in c.items()}) for k, (a, b, c) in GOOD.items()
    }
    del five["D1"]
    assert not bad(five), "a 5 V source is not over the 5.5 V where SLUAAL8's case starts"
    # its snubber (SLUAAL8, section 3, page 4) holds an adapter's surge and no vehicle's
    snub = without(
        "D1", R2=("r", "2", {"1": "VIN", "2": "SNUB"}), C9=("c", "2.2u", {"1": "SNUB", "2": "GND"})
    )
    assert not bad(snub)
    vehicle = pe.Stated(entries={"J1": STATED.entries["J1"] | {"from": "vehicle"}})
    assert ["a vehicle's supply surges" in s for s in bad(snub, vehicle)] == [True]


def test_a_source_of_no_known_voltage_is_not_judged_for_surge():
    named = {
        k: (a, b, {p: n.replace("+12V", "SUPPLY") for p, n in c.items()}) for k, (a, b, c) in GOOD.items()
    }
    del named["D1"]
    (line,) = bad(named)
    assert line.startswith("not judged: ") and "nothing says the source's voltage" in line
    assert ["a source of 24 V surges" in s for s in bad(named, spans={"SUPPLY": (0.0, 24.0)})] == [True]


@pytest.mark.parametrize(
    ("value", "carries", "says"),
    [
        ("3A", 2.0, "fail: J1 pin 1 (+12V): over-current: F1 is 3 A and the connector carries 2 A"),
        (
            "fuse",
            2.0,
            "not judged: J1 pin 1 (+12V): over-current: F1's Value and facts hold no rated current",
        ),
        ("500mA", None, "not judged: J1 pin 1 (+12V): over-current: F1 is 0.5 A, and nothing says what J1"),
    ],
)
def test_a_fuse_is_held_to_what_the_connector_carries(value, carries, says):
    entry = {"from": "adapter", "why": "a mains adapter"}
    if carries:
        entry["carries"] = CARRIES | {"amps": carries}
    (line,) = bad(without(F1=("fuse", value, GOOD["F1"][2])), pe.Stated(entries={"J1": entry}))
    assert line.startswith(says)


def test_a_header_no_file_rates_is_held_to_the_table_current_paths_holds_it_to():
    """1 fact, 1 place: KiCad's 2.54 mm pin header carries what rules/copper/current-paths.json gives it
    (Samtec TSW, page 1: 4.3 A a pin), in this check as in current-paths. A stated `carries` comes first."""
    entry = pe.Stated(entries={"J1": {"from": "adapter", "why": "a mains adapter"}})
    header = {"J1": (HEADER, "IN", GOOD["J1"][2])}
    assert not [s for s in bad(without(**header), entry) if "over-current" in s]
    found = judged(without(F1=("fuse", "5A", GOOD["F1"][2]), **header), entry)
    (line,) = [f.line for f in found if f.status == "fail"]
    start = "input-protection: J1 pin 1 (+12V): over-current: F1 is 5 A and the connector carries 4.3 A"
    assert line.startswith(start) and "Samtec" in line and "page 1" in line


def test_the_sources_own_limit_stands_for_a_fuse_and_holds_one_over_it():
    limited = STATED.entries["J1"] | {"limited": CARRIES | {"amps": 0.4}}
    stated = pe.Stated(entries={"J1": limited})
    assert ["F1 is 0.5 A and the source gives 0.4 A" in s for s in bad(GOOD, stated)] == [True]
    none = without("F1", J1=(TERMINAL, "IN", {"1": "FUSED", "2": "GND"}))
    assert not [s for s in bad(none, stated, spans={"FUSED": (0.0, 12.0)}) if "over-current" in s]


# ---------------------------------------------------------------- what stands behind a connector


BOARD_3V3 = {
    "J1": (HEADER, "HOST", {"1": "+3V3", "2": "GND"}),
    "U1": ("mcu", "MCU", {"1": "+3V3", "2": "GND", "3": "IO"}),
}


def test_a_bare_header_is_not_judged_until_the_project_states_what_feeds_it():
    (line,) = bad(BOARD_3V3, pe.Stated())
    assert line.startswith("not judged: J1 pin 1 (+3V3): nothing says what stands behind it")
    assert '{"entries": {"J1": {"from": "board", "why": "..."}}}' in line
    stated = pe.Stated(entries={"J1": {"from": "board", "why": "the host board"}})
    assert not bad(BOARD_3V3, stated)
    assert any('by power.json under "input-protection" alone' in f.text for f in judged(BOARD_3V3, stated))
    # stated as a cell's connector, the header has a source of its own and fails
    cell = pe.Stated(entries={"J1": {"from": "cell", "why": "a cell's leads"}})
    assert [s.split(":")[0] for s in bad(BOARD_3V3, cell)] == ["fail", "fail"]


def test_a_statement_that_lies_is_caught():
    board = pe.Stated(entries={"J1": {"from": "board", "why": "the host board"}})
    # a battery holder takes a cell: no board of the product
    for sort in (("Device:Battery_Cell", "Battery:BatteryHolder_Keystone_3034_1x20mm"),):
        lines = bad(BOARD_3V3 | {"J1": (sort, "IN", BOARD_3V3["J1"][2])}, board)
        assert len(lines) == 1 and "says a board of the product feeds it, and it is" in lines[0]
    # a terminal block takes wires, and those of another board of the product too: nothing on the board
    # contradicts the statement, so it is taken as stated (tests/boards/pass-review)
    assert not bad(BOARD_3V3 | {"J1": (TERMINAL, "IN", BOARD_3V3["J1"][2])}, board)
    # `leaves` on the net power enters by: then nothing feeds U1
    (line,) = bad(BOARD_3V3, pe.Stated(leaves={"J1": "a fan"}))
    assert "says power leaves there, and no part of the board drives +3V3" in line
    # a plug that fits 1 way, on a pin header
    way = {"document": "a header's datasheet", "where": "page 1"}
    one_way = pe.Stated(entries={"J1": {"from": "cell", "why": "a cell", "one_way": way}})
    assert any("says J1 takes its plug 1 way, and" in s for s in bad(BOARD_3V3, one_way))
    assert not any("reverse" in s for s in bad(BOARD_3V3 | {"J1": (JST, "BAT", BOARD_3V3["J1"][2])}, one_way))
    # an entry where no part takes power
    (line,) = [s for s in bad(GOOD, pe.Stated(entries=STATED.entries | {"R1": {"from": "cell", "why": "x"}}))]
    assert line.startswith('fail: R1: power.json under "input-protection" says power enters there')
    # an IC stated to protect the board, which stands elsewhere, protects nothing
    protects = {"gives": ["reverse", "current"], "amps": 1.0, "document": "d", "where": "page 1"}
    unmoved = pe.Stated(entries=STATED.entries, protects={"U9": protects})
    bare = {"J1": GOOD["J1"], "U1": ("ldo", "x", {"1": "+12V", "2": "GND", "3": "+5V"}),
            "U9": ("mcu", "x", {"1": "+5V", "2": "GND", "3": "IO"})}  # fmt: skip
    assert len(bad(bare, unmoved)) == 4
    assert "U9 stands on no way in" in " ".join(bad(bare, unmoved))


def test_an_ic_stated_to_protect_the_way_in_holds_and_its_facts_can_deny_it():
    parts = {"J1": GOOD["J1"], "U1": ("ldo", "eFuse", {"1": "+12V", "2": "GND", "3": "RAIL"})}
    protects = {"U1": {"gives": ["reverse", "current", "surge"], "amps": 1.0, "document": "a datasheet",
                       "where": "table 1, page 4"}}  # fmt: skip
    stated = pe.Stated(entries=STATED.entries, protects=protects)
    assert not bad(parts, stated)
    pins = [{"numbers": ["1"], "name": "IN", "role": "supply", "abs": [-0.3, 40], "page": 4}]
    facts = {"U1": ratings.Facts("u1.json", "ic", {"pins": pins})}
    (line,) = bad(parts, stated, facts=facts)
    assert "U1 pin 1 takes -0.3 V at the least by its facts" in line
    pins[0]["abs"] = [-60, 60]
    assert not bad(parts, stated, facts=facts)


def test_a_battery_connector_fails_beside_the_charger_that_drives_it():
    parts = {
        "J3": (JST, "BATTERY", {"1": "BAT", "2": "GND"}),
        "U1": ("ldo", "charger", {"1": "VBUS_IN", "2": "GND", "3": "BAT"}),
        "U2": ("mcu", "MCU", {"1": "BAT", "2": "GND", "3": "IO"}),
    }
    lines = [s for s in bad(parts, pe.Stated()) if s.startswith("fail: J3")]
    assert ["reverse connection" in lines[0], "over-current" in lines[1]] == [True, True]


def test_a_usb_port_is_held_by_its_specification_and_asks_for_its_capacitor():
    port = {
        "J1": ("usb", "USB-C", {"A9": "VBUS", "A5": "CC1", "A12": "GND"}),
        "U1": ("mcu", "MCU", {"1": "VBUS", "2": "GND", "3": "IO"}),
        "R1": ("r", "5.1k", {"1": "CC1", "2": "GND"}),
    }
    (line,) = bad(port, pe.Stated())
    assert line.startswith("fail: J1 pin A9 (VBUS): surge: no capacitor stands from VBUS to ground: fit 1 uF")
    assert not bad(port | {"C1": ("c", "4.7u", {"1": "VBUS", "2": "GND"})}, pe.Stated())
    assert "100 nF stands" in bad(port | {"C1": ("c", "100n", {"1": "VBUS", "2": "GND"})}, pe.Stated())[0]
    # a port asked for over 5 V is a hot-plugged adapter
    high = bad(
        port | {"C1": ("c", "4.7u", {"1": "VBUS", "2": "GND"})}, pe.Stated(), spans={"VBUS": (0.0, 21.0)}
    )
    assert ["a source of 21 V surges" in s for s in high] == [True]


# ---------------------------------------------------------------- what is no way in, and what fools it


def test_signals_outputs_and_passives_are_no_way_in():
    pulled = BOARD_3V3 | {
        "J4": (HEADER, "I2C", {"1": "SDA", "2": "GND"}),
        "R1": ("r", "4.7k", {"1": "SDA", "2": "+3V3"}),
    }
    stated = pe.Stated(entries={"J1": {"from": "board", "why": "the host board"}})
    assert not bad(pulled, stated), "a pull-up to a rail is no way in"
    divider = {"J1": (HEADER, "IN", {"1": "VIN", "2": "GND"}), "R1": ("r", "10k", {"1": "VIN", "2": "OUT"}),
               "R2": ("r", "10k", {"1": "OUT", "2": "GND"})}  # fmt: skip
    assert not judged(divider, pe.Stated())
    switched = GOOD | {
        "Q5": ("pmos", "switch", {"1": "ON", "2": "+5V", "3": "FAN"}),
        "R5": ("r", "10k", {"1": "ON", "2": "+5V"}),
        "J5": (HEADER, "FAN", {"1": "FAN", "2": "GND"}),
    }
    assert not bad(switched), "a load switch's output is no way in"


def test_neither_a_name_nor_a_library_nor_the_bom_hides_a_bare_way_in():
    bare = {"J1": GOOD["J1"], "U1": ("ldo", "L78M05", {"1": "+12V", "2": "GND", "3": "+5V"})}
    # the nets and the connector's reference renamed, a symbol and a footprint of another library
    renamed = {
        "K7": (("Mine:TERMINAL_BLOCK_2", "Mine:TerminalBlock_2"), "x", {"1": "N1", "2": "N0"}),
        "U1": ("ldo", "L78M05", {"1": "N1", "2": "N0", "3": "N2"}),
    }
    assert [x.split(":")[0] for x in bad(renamed, pe.Stated())] == ["fail", "fail", "not judged"]
    renamed["K7"] = (("Mine:THING", "Mine:Thing"), "x", renamed["K7"][2])
    (line,) = bad(renamed, pe.Stated())
    assert "U1 pin 1 (N1): no part drives it and no connector feeds it" in line
    # a resistor called F1 is no fuse, and a fuse of 0 ohm is a link
    for fake in (("r", "0", GOOD["F1"][2]), ("fuse", "0R", GOOD["F1"][2]), ("r", "10m", GOOD["F1"][2])):
        lines = bad(without(F1=fake))
        assert any("no fuse or current limit stands" in s for s in lines), fake
    # excluded from the BOM: nobody buys it
    assert any("F1 on the way to U1 is excluded from the BOM" in s for s in bad(GOOD, off_bom=("F1",)))
    assert any("Q1 that would block it is excluded from the BOM" in s for s in bad(GOOD, off_bom=("Q1",)))
    assert any("D1 is excluded from the BOM" in s for s in bad(GOOD, off_bom=("D1",)))
    # marked as not fitted in its Value
    assert any("no clamp stands" in s for s in bad(without(D1=("tvs", "SMAJ15A DNP", GOOD["D1"][2]))))
    # a fuse that is not fitted leaves U1 with no way in, which is never silent
    net, texts = circuit({k: v for k, v in GOOD.items() if k != "F1"})
    net.absent.append("F1")
    lines = [f.text for f in pe.judge(net, texts, pe.Stated()) if f.status == "not judged"]
    assert any("no part drives it and no connector feeds it (F1 marked DNP)" in s for s in lines)
    assert len(bad(bare)) == 3


def test_a_test_points_facts_do_not_hide_the_pad_a_wire_is_soldered_to():
    """ring-mouse v0.5 solders its cell to 2 pads drawn as test points, and fan-bulb its mains wires: a
    facts entry of kind `testpoint` that spoke of the symbol took both ways in out of the check."""
    pad = (("Connector:TestPoint", "Ring:CellTab_1x1.4mm"), "BAT+", {"1": "VBAT"})
    parts = {"TP1": pad, "U1": ("mcu", "MCU", {"1": "VBAT", "2": "GND", "3": "IO"})}
    facts = {"TP1": ratings.Facts("made-up.json", "testpoint", {})}
    for known in ({}, facts):
        lines = [s for s in bad(parts, pe.Stated(), facts=known) if s.startswith("fail: TP1 pin 1 (VBAT)")]
        assert ["reverse connection" in lines[0], "over-current" in lines[1]] == [True, True]


def test_a_board_that_only_passes_power_on_has_its_fuse_there_or_nowhere():
    """A terminal that feeds 2 headers and no part of its own: each protection is missing, by the net's name
    alone. A motor's terminal, whose net no name calls a supply, is none."""
    strip = {"J1": GOOD["J1"], "J2": (HEADER, "OUT", {"1": "+12V", "2": "GND"})}
    lines = bad(strip)
    assert len(lines) == 3 and "a reversed source reaches J2 pin 1 (+12V)" in lines[0]
    fused = strip | {"F1": GOOD["F1"], "J2": (HEADER, "OUT", {"1": "FUSED", "2": "GND"})}
    assert ["reverse connection" in s or "surge" in s for s in bad(fused)] == [True, True]
    motor = {
        "J1": (TERMINAL, "MOTOR", {"1": "PHASE_A", "2": "PHASE_B"}),
        "J2": (HEADER, "PROBE", {"1": "PHASE_A", "2": "GND"}),
    }
    assert not bad(motor, pe.Stated())


def test_a_resistor_that_stands_the_whole_input_is_a_limit():
    """12 V over 10k is 14 mW, under the 0.125 W of a 0603 (Vishay's table); over 100 ohm it is 1.44 W."""
    for value, held in (("10k", True), ("100", False)):
        parts = {
            "J1": GOOD["J1"], "R9": ("r", value, {"1": "+12V", "2": "VDD"}),
            "D9": ("tvs", "x", {"1": "VDD", "2": "GND"}),
            "U1": ("mcu", "MCU", {"1": "VDD", "2": "GND", "3": "IO"}),
        }  # fmt: skip
        assert (not any("over-current" in s for s in bad(parts))) is held, value


def test_2_poles_of_1_bridge_share_a_fuse():
    pins = {"1": ("", "passive"), "2": ("", "passive"), "3": ("+", "passive"), "4": ("-", "passive")}
    bridge = ("Diode_Bridge:MB6S", "Package_TO_SOT_SMD:TO-269AA", "Miniature bridge rectifier", pins)
    SYMBOLS["bridge"] = bridge
    mains = {
        "J1": (TERMINAL, "AC", {"1": "AC_L", "2": "AC_N"}),
        "F1": ("fuse", "500mA", {"1": "AC_L", "2": "AC_F"}),
        "RV1": (("Device:Varistor", "Varistor:RV"), "14D471K", {"1": "AC_F", "2": "AC_N"}),
        "BR1": ("bridge", "MB6S", {"1": "AC_F", "2": "AC_N", "3": "RECT", "4": "GND"}),
        "U1": ("ldo", "x", {"1": "RECT", "2": "GND", "3": "+5V"}),
    }
    assert not bad(mains)
    del mains["F1"], mains["RV1"]
    mains["J1"] = (TERMINAL, "AC", {"1": "AC_F", "2": "AC_N"})
    assert any("over-current" in s for s in bad(mains))


def test_the_file_is_refused_on_a_part_a_word_or_a_page_it_lacks(tmp_path):
    net, _ = circuit(GOOD)
    path = tmp_path / "power.json"
    entry = {"from": "adapter", "why": "x"}
    for data, says in (
        ({"entries": {"J9": entry}}, "entries: J9: the schematic fits no such part"),
        ({"entries": {"J1": entry | {"from": "somewhere"}}}, "is none of board, cell"),
        ({"entries": {"J1": {"from": "cell"}}}, "`why` is missing"),
        (
            {"entries": {"J1": entry | {"limited": {"amps": 1, "document": "d", "where": "somewhere"}}}},
            "name the page",
        ),
        ({"entries": {"J1": entry | {"connector": "J2"}}}, "`project` and `connector` stand together"),
        ({"entries": {"J1": entry}, "leaves": {"J1": "a fan"}}, "`entries` says power enters there"),
        (
            {"protects": {"U1": {"gives": ["current"], "document": "d", "where": "page 1"}}},
            "amps: the limit goes",
        ),
        ({"trust": "me"}, "`trust` is no key here"),
    ):
        path.write_text(json.dumps({"input-protection": data}), encoding="utf-8")
        with pytest.raises(ratings.Refusal, match='^power.json under "input-protection": ') as got:
            pe.read_stated(path, net)
        assert says in str(got.value), data
    # a part of the file that no check reads, and another check's part where this check's is asked
    path.write_text(json.dumps({"entries": {"J1": entry}}), encoding="utf-8")
    with pytest.raises(ratings.Refusal, match="power.json: `entries` is no key here; the keys are input-pro"):
        pe.read_stated(path, net)
    path.write_text(json.dumps({"battery-safety": {"cells": {}}}), encoding="utf-8")
    assert pe.read_stated(path, net) == pe.Stated()


def test_a_rule_names_a_document_of_its_table_and_a_page():
    rules = pe.Rules()

    def walk(at: object):
        if isinstance(at, dict):
            if "doc" in at:
                yield at
            for value in at.values():
                yield from walk(value)

    named = list(walk(rules.data))
    assert len(named) >= 10
    for at in named:
        assert at["doc"] in rules.data["documents"] and pe.PAGE_RE.search(at["where"]), at


# ---------------------------------------------------------------- the ERC gate on the fixtures


def erc(name: str, out: Path, *flags: str) -> tuple[int, dict]:
    proc = subprocess.run(
        [sys.executable, str(CLI), "--json", "erc", str(BOARDS / name), "--out", str(out), *flags],
        capture_output=True, text=True, check=False,
    )  # fmt: skip
    (record,) = json.loads(proc.stdout)
    return proc.returncode, record


@pytest.mark.engine
@pytest.mark.skipif(KICAD is None, reason="kicad-cli is not installed")
@pytest.mark.parametrize(
    ("name", "says"),
    [
        ("pass-power-entry", []),
        ("fail-power-entry-bare", ["a reversed source reaches U1 pin 1", "no fuse or current limit stands",
                                   "no clamp stands"]),
        ("fail-power-entry-turned", ["through Q1, whose source stands at the input"]),
        ("fail-power-entry-fuse", ["no fuse or current limit stands before U1 pin 1"]),
        ("fail-power-entry-clamp", ["a source of 13.2 V surges and no clamp stands"]),
        ("fail-power-entry-size", ["F1 is 3 A and the connector carries 2 A", "mm wide, carries"]),
        ("fail-power-entry-usb", ["no capacitor stands from VBUS to ground"]),
    ],
)  # fmt: skip
def test_the_erc_gate_on_each_fixture(name, says, tmp_path):
    code, record = erc(name, tmp_path, "--strict")
    lines = [s for s in record["details"]["failures"] if s.startswith("input-protection: ")]
    assert record["details"]["counts"] == {"error": 0, "warning": 0, "other": 0}, record
    assert (code, len(lines)) == (1 if says else 0, len(says)), lines
    for text, line in zip(says, lines, strict=True):
        assert text in line and "page" in line, line


@pytest.mark.engine
@pytest.mark.skipif(KICAD is None, reason="kicad-cli is not installed")
def test_an_unstated_header_warns_and_fails_strict(tmp_path):
    code, record = erc("fail-power-entry-header", tmp_path)
    assert (code, record["summary"]) == (0, "0 errors, 0 warnings, input-protection: 0 fail, 1 not judged")
    # `counts` is KiCad's own; `gates` counts each line of `warnings` beside GREEN (warning_count)
    assert record["details"]["counts"]["warning"] == 0 and len(record["details"]["warnings"]) == 1
    code, record = erc("fail-power-entry-header", tmp_path, "--strict")
    assert code == 1 and "nothing says what stands behind it" in record["details"]["failures"][0]


@pytest.mark.engine
@pytest.mark.skipif(KICAD is None, reason="kicad-cli is not installed")
def test_the_board_a_statement_names_is_judged_too(tmp_path):
    """The header's board fed by another project: it holds where that board holds, and fails where the board
    lacks the connector, has a bare way in or names this board back."""
    for name in ("pass-power-entry", "fail-power-entry-bare", "fail-power-entry-header"):
        shutil.copytree(BOARDS / name, tmp_path / name)
    file = tmp_path / "fail-power-entry-header" / "power.json"
    rest = json.loads(file.read_text(encoding="utf-8"))  # what the other checks ask of the same board
    assert "input-protection" not in rest

    def lines(project: str, connector: str) -> str:
        entry = {"from": "board", "why": "the supply board", "project": project, "connector": connector}
        file.write_text(json.dumps(rest | {"input-protection": {"entries": {"J1": entry}}}), encoding="utf-8")
        _, record = erc(str(tmp_path / "fail-power-entry-header"), tmp_path / "out", "--strict")
        return " ".join(record["details"]["failures"])

    assert lines("../pass-power-entry", "J2") == ""
    assert "which has no J7" in lines("../pass-power-entry", "J7")
    assert "where power enters at J1 too" in lines("../pass-power-entry", "J1")
    assert "which does not hold: J1 pin 1" in lines("../fail-power-entry-bare", "J2")
    assert "names this board as its own source" in lines("../fail-power-entry-header", "J2")
    assert "which is no project" in lines("../nowhere", "J2")
