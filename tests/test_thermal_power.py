"""The parts the SIM gate's thermal check asks, in the reverse form (tools/thermal.py, `asked_parts`): the
owner's decision of 2026-12-17. Nothing is recognised: every fitted part is asked, except one the tool
shows carries no heat that matters (fewer than 2 nets that reach another part; a connector, a switch or a
jumper by its footprint, its symbol and its facts), a passive whose ratings line `workcenter ratings`
holds, and a part the tool bounds from held facts and ratings.json (b). Every other part is held by a row
of sim/thermal.json (a), or fails. No test here starts an engine: each board is a netlist written here,
and the CLI's thermal_board is run only where it stops before kicad-cli.

The numbers are read from these documents:
- TLV62569 datasheet SLVSDG1C, section 6, page 3: the DBV pins, EN 1, GND 2, SW 3, VIN 4, FB 5
  (tests/boards/library/facts/ti-tlv62569.json, family regulator.switching, no thermal figure).
- TLV755P datasheet SBVS320D, section 5.1, page 4: junction 150 C at the most; section 5.4, page 5:
  RthetaJA 231.1 C/W on the 2s2p board (tests/boards/library/facts/ti-tlv755p.json).
- CSD17313Q2 datasheet SLPS260E, page 1: gate 3, drain 1, 2, 5, 6 and 8, source 4 and 7.
- INA180 datasheet SBOS741H, pages 4 and 7: VS 300 uA and OUT 8 mA at the most, junction 150 C,
  RthetaJA 197.1 C/W on no board the facts name (tests/boards/library/facts/battery-blocks.json, part 1).
- TPS22917 datasheet SLVSDW8B, page 5: VOUT 2 A, junction 125 C, RthetaJA 183 C/W
  (tests/boards/library/facts/battery-blocks.json, part 2).
Every other figure is made up for the tests and says so where it stands.
"""

from __future__ import annotations

import importlib.machinery
import json
import re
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
    "ti-sbos741h": "pages 4 and 7",
    "ti-slvsdw8b": "page 5",
    "ti-sllseg9c": "sections 6.3, 6.4 and 6.5, page 4",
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
# KiCad's own libraries as a test's machine lists them: the rule reads them to know a connector's
# footprint and symbol are KiCad's.
FOOTPRINTS = frozenset(
    {
        "Connector_PinHeader_2.54mm", "Connector_JST", "Connector_USB", "MountingHole", "TestPoint",
        "Fiducial",
        "Package_TO_SOT_SMD", "Resistor_SMD", "Capacitor_SMD", "Inductor_SMD", "Crystal", "Jumper",
        "Button_Switch_SMD", "Battery", "LED_SMD", "Diode_SMD",
    }
)  # fmt: skip
SYMBOLS = frozenset({"Connector_Generic", "Connector", "Device", "Jumper", "Switch", "Mechanical"})
MADE_UP = "made up for the tests"
# The SHA256 of a document the tests' library keeps, made up: a connector's facts that name it are from a
# maker's document the library holds (tools/thermal.py, `connector_unheld`).
KEPT = "6d" * 32


def held(
    volts=None, amps=None, ambient=85.0, findings=(), pack=None, why="", inner=None, documents=(KEPT,)
) -> thermal.Held:
    """What ratings.json and ratings' judgement give the rule: an ambient of 85 C, made up. `inner`: the
    board's inner copper layers (None: no board read); `documents`: the SHA256 of the library's files."""
    return thermal.Held(
        volts or {},
        amps or {},
        (ambient, MADE_UP) if ambient is not None else None,
        pack,
        None if findings is None else list(findings),
        why,
        inner,
        frozenset(documents),
    )


def rule(board, facts: dict, given: thermal.Held | None = None, footprints=FOOTPRINTS, symbols=SYMBOLS):
    return thermal.asked_parts(board.net, entries_of(board, facts), given or held(), footprints, symbols)


class Board:
    """A netlist written part by part: each part its symbol, its value and its pins' nets and names."""

    def __init__(self) -> None:
        self.net = ratings.Netlist({}, {})

    def add(
        self,
        ref: str,
        symbol: str,
        pins: dict[str, tuple[str, str, str]],
        value: str = "",
        footprint: str = "",
    ) -> Board:
        part = ratings.Part(ref, value or ref, footprint, symbol, True)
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


def ic_facts(name: str, family: str, pins: list[dict]) -> ratings.Facts:
    return ratings.Facts(f"{name}.json", "ic", {"kind": "ic", "mpn": name, "family": family, "pins": pins})


def pin(number: str, name: str, role: str, **more) -> dict:
    return {"numbers": [number], "name": name, "role": role, **more}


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


def motor_board() -> Board:
    """A 3 A motor M1 from +5V to MOT- on the board, switched by Q2 from MOT- to GND, Q2's gate held up
    from +5V through R2, 10k: the board `c_motorj` of the second review, as a netlist."""
    b = Board()
    b.add("J1", "Connector_Generic:Conn_01x02", {"1": ("+5V", "", "passive"), "2": ("GND", "", "passive")})
    b.add("M1", "Motor:Motor_DC", {"1": ("+5V", "+", "passive"), "2": ("MOT-", "-", "passive")})
    b.add("R2", "Device:R", {"1": ("+5V", "", "passive"), "2": ("GATE", "", "passive")}, "10k")
    return b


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


def fet_facts(**more) -> ratings.Facts:
    """A MOSFET's facts, made up: gate 1, source 2, drain 3, as an SOT-23 AO3400A-like part."""
    data = {
        "kind": "transistor.mosfet", "mpn": "FET-SOT23", "volts_drain_source": 30, "volts_gate_source": 12,
        "transistors": [{"gate": "1", "source": "2", "drain": "3"}], **more,
    }  # fmt: skip
    return ratings.Facts("fet.json", "transistor.mosfet", data)


def heater_board(ohms: str) -> Board:
    """A resistor `ohms` from +12V to HEAT on the board, switched by Q1 from HEAT to GND, Q1's gate from
    a header's PWM pin through 100 ohm."""
    b = Board()
    b.add("J1", "Connector_Generic:Conn_01x03", {
        "1": ("+12V", "", "passive"), "2": ("GND", "", "passive"), "3": ("PWM", "", "passive"),
    })  # fmt: skip
    b.add("R1", "Device:R", {"1": ("+12V", "", "passive"), "2": ("HEAT", "", "passive")}, ohms)
    b.add("R2", "Device:R", {"1": ("PWM", "", "passive"), "2": ("GATE", "", "passive")}, "100")
    b.add("Q1", "Transistor_FET:AO3400A", {
        "1": ("GATE", "G", "input"), "2": ("GND", "S", "passive"), "3": ("HEAT", "D", "passive"),
    })  # fmt: skip
    return b


def tie(board: Board, *nets: str) -> Board:
    """A jumper J99 of KiCad's Jumper libraries, which the rule takes out, on `nets`: a net that reaches
    no other part carries no current, so a test board wires its rails out. A connector would be asked: no
    connector is exempt (M387)."""
    board.add("J99", "Jumper:Jumper_Tie", {str(i): (n, "", "passive") for i, n in enumerate(nets, 1)},
              footprint="Jumper:Tie")  # fmt: skip
    return board


def entries_of(board: Board, facts: dict[str, ratings.Facts | None]) -> dict:
    return {ref: (facts[ref].name if facts.get(ref) else "", facts.get(ref)) for ref in board.net.parts}


def made_up(name: str, raw: dict) -> ratings.Facts:
    """Facts read by the loader, its figures made up for the tests."""
    source = {"document": MADE_UP, "read": "2026-12-17", "second_reader": "no"}
    return ratings._facts(f"{name}.json", {**raw, "source": source})


# ------------------------------------------------------------------ every escape of the 3 reviews


def escape_boards() -> list[tuple[str, Board, dict, list[str]]]:
    """The boards of the 3 reviews (M378, M379, M380), each with the parts that escaped the recognising
    rule at some point: (name, board, facts, the escapes)."""
    out = []
    b = buck_board()
    out.append(("a buck with no figure", b, {"U1": BUCK, "U2": LOGIC}, ["U1"]))
    out.append(("an LDO with its figure and no row", buck_board(), {"U1": LDO, "U2": LOGIC}, ["U1"]))
    b = Board()
    b.add("U1", "Battery_Management:BQ21040DBV", {
        "1": ("TS", "TS", "input"), "2": ("+BATT", "OUT", "power_out"), "5": ("GND", "GND", "power_in"),
        "6": ("VBUS", "VIN", "power_in"),
    })  # fmt: skip
    b.add("J1", "Connector_Generic:Conn_01x02", {"1": ("+BATT", "", "passive"), "2": ("GND", "", "passive")})
    out.append(("a charger with no facts", b, {}, ["U1"]))
    out.append(("a charger with its facts", b, {"U1": CHARGER}, ["U1"]))
    b = Board()
    b.add("CHG3", "OBD:BQ24210DQC", {"1": ("VBUS", "VBUS", "power_in"), "5": ("+BATT", "BAT", "power_out")})
    b.add("R5", "OBD:BQ24210DQC", {"1": ("VBUS", "VBUS", "power_in"), "5": ("+BATT", "BAT", "power_out")})
    b.add("U3", "OBD:BQ24210", {"1": ("VBUS", "VBUS", "power_in"), "5": ("+BATT", "BAT", "power_out")})
    out.append(("a project library's charger by any reference", b, {}, ["CHG3", "R5", "U3"]))
    b = Board()
    fet = {"3": ("G", "G", "input"), "1": ("MID", "D", "passive"), "4": ("BATT-", "S", "passive")}
    b.add("Q1", "Transistor_FET:CSD17313Q2", fet)
    b.add("Q2", "Transistor_FET:CSD17313Q2", {
        "3": ("G", "G", "input"), "1": ("MID", "D", "passive"), "4": ("GND", "S", "passive"),
    })  # fmt: skip
    b.add("D1", "Device:D_Schottky", {"1": ("+5V", "K", "passive"), "2": ("VIN", "A", "passive")})
    b.add("Q3", "Transistor_FET:BSS138", {
        "1": ("+3V3", "G", "input"), "2": ("SDA_A", "S", "passive"), "3": ("SDA_B", "D", "passive"),
    })  # fmt: skip
    b.add("D2", "Device:LED", {"1": ("GND", "K", "passive"), "2": ("LED_A", "A", "passive")})
    b.add("R3", "Device:R", {"1": ("+3V3", "", "passive"), "2": ("LED_A", "", "passive")}, "1k")
    b.add("R1", "Device:R", {"1": ("+3V3", "", "passive"), "2": ("SDA_A", "", "passive")}, "10k")
    b.add("R2", "Device:R", {"1": ("+5V", "", "passive"), "2": ("SDA_B", "", "passive")}, "10k")
    b.add("J1", "Connector_Generic:Conn_01x02", {"1": ("VIN", "", "passive"), "2": ("GND", "", "passive")})
    out.append(("transistors, a diode, a level shifter and an LED", b, {"Q1": FET, "Q2": FET},
                ["D1", "D2", "Q1", "Q2", "Q3"]))  # fmt: skip
    b = Board()
    b.add("U1", "Power_Management:TPS22917DBV", {
        "1": ("+3V3", "VIN", "power_in"), "2": ("GND", "GND", "power_in"), "6": ("+3V3_SW", "VOUT",
        "power_out"),
    })  # fmt: skip
    b.add("U2", "Interface_Expansion:TCA9534PW", {
        "8": ("GND", "GND", "power_in"), "16": ("+3V3_SW", "VCC", "power_in"), "1": ("SENSE", "A0", "input"),
    })  # fmt: skip
    out.append(("a load switch and a logic IC", b, {"U1": SWITCH, "U2": LOGIC}, ["U1", "U2"]))
    out.append(("a motor driver, a load switch and a series Schottky written as a clamp", drivers_board(),
                {"U1": DRIVER, "U2": LOAD_SWITCH, "D1": CLAMP}, ["D1", "U1", "U2"]))  # fmt: skip
    weak = ic_facts("EMC2305", "digital", [pin("6", "OUT1", "output", amps=0.008)])
    out.append(("an output its facts give 8 mA", drivers_board(), {"U1": weak}, ["U1"]))
    b = buck_board()
    b.net.parts["U1"].symbol = "Regulator_Linear:TLV75533PDBV"
    plain = ratings.Facts(LDO.where, "ic", {**LDO.data, "family": "linear", "pins": [
        {**p, "role": "output", "swing": ["GND", "IN"]} if p["role"] == "regulated" else p
        for p in LDO.data["pins"]
    ]})  # fmt: skip
    out.append(("a regulator whose facts call it linear", b, {"U1": plain}, ["U1"]))
    b = Board()
    b.add("U1", "Battery_Management:MCP73831-2-OT", {
        "3": ("VBAT_IC", "VBAT", "power_out"), "4": ("VBUS", "VDD", "power_in"), "2": ("GND", "VSS",
        "power_in"),
    })  # fmt: skip
    b.add("R2", "Device:R", {"1": ("VBAT_IC", "", "passive"), "2": ("+BATT", "", "passive")}, "0.05")
    b.add("J2", "Connector_Generic:Conn_01x02", {"1": ("+BATT", "", "passive"), "2": ("GND", "", "passive")})
    out.append(("a charger behind a sense resistor", b, {}, ["R2", "U1"]))
    b = Board()
    b.add("U4", "Battery_Management:BQ297xy", {
        "1": ("+BATT", "VDD", "power_in"), "2": ("COUT", "COUT", "output"), "4": ("BATT-", "VSS", "power_in"),
    })  # fmt: skip
    b.add("Q1", "Transistor_FET:CSD17313Q2", {"3": ("COUT", "G", "input"), "1": ("MID", "D", "passive"),
                                               "4": ("BATT-", "S", "passive")})  # fmt: skip
    out.append(("a protector and its transistors", b, {"Q1": FET}, ["Q1", "U4"]))
    b = Board()
    b.add("U1", "Amplifier_Audio:LM1875", {"4": ("OUT", "~", "output"), "5": ("+24V", "V+", "power_in")})
    b.add(
        "U2",
        "Transistor_Array:ULN2003A",
        {"16": ("COIL", "O1", "open_collector"), "8": ("GND", "GND", "power_in")},
    )
    b.add(
        "U3", "Power_Protection:NCP349MN", {"1": ("VBUS", "IN", "power_in"), "6": ("+5V", "OUT", "power_out")}
    )
    b.add("U4", "Power_Protection:NUP2105L", {
        "1": ("CANH", "", "passive"), "2": ("CANL", "", "passive"), "3": ("GND", "", "passive"),
    })  # fmt: skip
    b.add("J1", "Connector_Generic:Conn_01x07", {
        "1": ("OUT", "", "passive"), "2": ("COIL", "", "passive"), "3": ("+5V", "", "passive"),
        "4": ("CANH", "", "passive"), "5": ("CANL", "", "passive"), "6": ("+24V", "", "passive"),
        "7": ("VBUS", "", "passive"),
    })  # fmt: skip
    out.append(("an amplifier, an array, a protector and an ESD array", b, {}, ["U1", "U2", "U3", "U4"]))
    b = Board()
    b.add("D1", "Diode:SMAJ28A", {"1": ("VIN", "K", "passive"), "2": ("GND", "A", "passive")})
    b.add("D6", "Diode:1N4148W", {"1": ("+3V3", "K", "passive"), "2": ("COIL", "A", "passive")})
    b.add("K1", "Relay:G5V-1", {"1": ("+3V3", "", "passive"), "2": ("COIL", "", "passive")})
    b.add("D2", "Diode:B340A", {"1": ("+5V", "K", "passive"), "2": ("VIN", "A", "passive")})
    tie(b, "VIN", "GND", "+5V", "+3V3")
    out.append(("a TVS, a flyback, a relay and a Schottky", b, {}, ["D1", "D2", "D6", "K1"]))
    b = Board()
    b.add("U17", "Battery_Management:BQ27441-G1", {
        "6": ("+BATT", "BAT", "power_in"), "7": ("VDD18", "VDD", "power_out"), "9": ("GND", "VSS",
        "power_in"),
    })  # fmt: skip
    gauge = ic_facts("BQ27441DRZR-G1A", "digital", [
        pin("6", "BAT", "supply"), pin("9", "VSS", "ground"), pin("7", "VDD", "regulated", volts=[1.7, 1.9]),
    ])  # fmt: skip
    tie(b, "+BATT", "GND", "VDD18")
    out.append(("a fuel gauge whose facts feed nothing", b, {"U17": gauge}, ["U17"]))
    b = motor_board()
    b.add("Q2", "Transistor_FET:AO3400A", {
        "1": ("GATE", "G", "input"), "2": ("GND", "S", "passive"), "3": ("MOT-", "D", "passive"),
    })  # fmt: skip
    b.add("Q3", "Transistor_BJT:MMBT3904", {
        "1": ("BASE", "B", "input"), "2": ("GND", "E", "passive"), "3": ("MOT-", "C", "passive"),
    })  # fmt: skip
    b.add("D1", "Device:D_Schottky", {"1": ("+5V", "K", "passive"), "2": ("MOT-", "A", "passive")})
    out.append(("a motor's switches and its flyback", b, {}, ["D1", "M1", "Q2", "Q3"]))
    for symbol in ("Jumper:SolderJumper_2_Bridged", "Device:NetTie_2"):
        b = Board()
        b.add("D2", "Diode:SS34", {"1": ("DOUT", "K", "passive"), "2": ("+5V", "A", "passive")})
        b.add("JP1", symbol, {"1": ("DOUT", "", "passive"), "2": ("LOAD5", "", "passive")})
        b.add(
            "J3", "Connector_Generic:Conn_01x02", {"1": ("LOAD5", "", "passive"), "2": ("+5V", "", "passive")}
        )
        out.append((f"a Schottky behind {symbol}", b, {}, ["D2"]))
    b = Board()
    b.add("D4", "OBD:D_Schottky", {"1": ("VCHG", "K", "passive"), "2": ("VBUS", "A", "passive")})
    b.add("D9", "OBD:D_Clamp", {"1": ("VBUS", "K", "passive"), "2": ("GND", "A", "passive")})
    tie(b, "VBUS", "VCHG", "GND")
    out.append(("a project library's Schottky and clamp", b, {"D4": CLAMP, "D9": CLAMP}, ["D4", "D9"]))
    for bat in (
        {"name": "BAT", "role": "analog"},
        {"name": "BAT", "role": "supply"},
        {"name": "BAT", "role": "io", "amps": 0.8},
        {"name": "BAT", "role": "io", "amps": 0.015},
        {"name": "BAT", "role": "supply", "amps": 0.000005, "operating": [0, 4.3]},
    ):
        b, facts = charger_board(bat)
        out.append((f"a charger whose BAT is {bat}", b, {"U3": facts}, ["U3"]))
    b = Board()
    b.add(
        "U2", "Interface_USB:TPS2500DRC", {"3": ("+5V", "IN", "power_in"), "9": ("VUSB", "USB", "power_out")}
    )
    b.add("U4", "Reference_Voltage:TL431DBZ", {
        "1": ("V2V5", "K", "passive"), "2": ("V2V5", "REF", "passive"), "3": ("GND", "A", "passive"),
    })  # fmt: skip
    tie(b, "+5V", "VUSB", "V2V5", "GND")
    out.append(("a USB switch and a shunt reference", b, {}, ["U2", "U4"]))
    for ohms in ("4R7", "10k"):
        out.append((f"a MOSFET switching {ohms}", heater_board(ohms), {}, ["Q1"]))
    b = heater_board("4R7")
    b.add("Q5", "Transistor_FET:2N7002", {
        "1": ("EN", "G", "input"), "2": ("GND", "S", "passive"), "3": ("GATE", "D", "passive"),
    })  # fmt: skip
    out.append(("a level shifter's transistor", b, {}, ["Q1", "Q5"]))
    b = Board()
    b.add("L1", "Device:L", {"1": ("VIN", "", "passive"), "2": ("SW", "", "passive")}, "10u")
    b.add("D1", "Device:D_Schottky", {"1": ("VLED", "K", "passive"), "2": ("SW", "A", "passive")})
    b.add("D2", "Device:LED", {"1": ("MID", "K", "passive"), "2": ("VLED", "A", "passive")})
    b.add("D3", "Device:LED", {"1": ("FB", "K", "passive"), "2": ("MID", "A", "passive")})
    b.add("R1", "Device:R", {"1": ("FB", "", "passive"), "2": ("GND", "", "passive")}, "1.33")
    b.add("D9", "Device:LED", {"1": ("GND", "K", "passive"), "2": ("IND", "A", "passive")})
    b.add("R9", "Device:R", {"1": ("+3V3", "", "passive"), "2": ("IND", "", "passive")}, "1k")
    tie(b, "VIN", "GND", "+3V3")
    out.append(("an LED string, its rectifier and an indicator", b, {}, ["D1", "D2", "D3", "D9", "L1"]))
    for symbol in ("Simulation_SPICE:D", "Mechanical:Heatsink_Pad_2Pin", "Device:D_TVS"):
        b = Board()
        b.add("D1", symbol, {"1": ("+5V", "K", "passive"), "2": ("VIN", "A", "passive")})
        b.add(
            "J1", "Connector_Generic:Conn_01x02", {"1": ("VIN", "", "passive"), "2": ("+5V", "", "passive")}
        )
        out.append((f"a diode drawn as {symbol}", b, {}, ["D1"]))
    b = motor_board()
    b.add("Q2", "Simulation_SPICE:NMOS", {
        "1": ("MOT-", "D", "passive"), "2": ("GATE", "G", "input"), "3": ("GND", "S", "passive"),
    })  # fmt: skip
    out.append(("a transistor drawn as a simulation model", b, {}, ["Q2"]))
    b, facts = charger_board({"name": "BAT", "role": "supply", "amps": 0.000005})
    b.add("U6", "OBD:TCAN1042V", {
        "3": ("VCHG", "VCC", "power_in"), "2": ("GND", "GND", "power_in"), "5": ("+3V3", "VIO", "power_in"),
    })  # fmt: skip
    can = ic_facts("TCAN1042V", "linear", [
        pin("3", "VCC", "supply", amps=0.08), pin("2", "GND", "ground"), pin("5", "VIO", "supply",
        amps=0.0003),
    ])  # fmt: skip
    out.append(("a charger and a CAN transceiver", b, {"U3": facts, "U6": can}, ["U3", "U6"]))
    b = Board()
    b.add("U1", "Regulator_Linear:LM723_DIP14", {
        "12": ("+12V", "V+", "power_in"), "7": ("GND", "V-", "power_in"), "10": ("BASE", "VOUT", "output"),
    })  # fmt: skip
    b.add("Q1", "Transistor_BJT:BD139", {
        "1": ("+5V", "E", "passive"), "2": ("+12V", "C", "passive"), "3": ("BASE", "B", "input"),
    })  # fmt: skip
    out.append(("a linear controller and its pass transistor", b, {}, ["Q1", "U1"]))
    return out


@pytest.mark.parametrize("case", escape_boards(), ids=lambda c: c[0])
def test_every_escape_of_the_3_reviews_is_asked_and_fails(case):
    """Each part that escaped the recognising rule in the 3 reviews is asked now, with no facts or with the
    facts the review wrote: none of them is exempt, covered or bounded, and each fails on 1 line."""
    _, board, facts, escapes = case
    out = rule(board, facts)
    assert [r for r in escapes if r not in out["asked"]] == [], out
    failures = thermal.asked(entries_of(board, facts), None, power=out["asked"])["failures"]
    for ref in escapes:
        assert any(f.startswith(f"thermal: {ref} (") and " is asked (" in f for f in failures), (
            ref,
            failures,
        )


# ------------------------------------------------------------------ what is not asked


def test_a_mounting_hole_a_test_point_a_fiducial_a_switch_and_a_jumper_are_not_asked_and_a_header_is():
    """Parts whose pins stand on fewer than 2 nets that reach another part (a mounting hole on GND, a test
    point, a fiducial on none) are exempt by nature, and a switch and a jumper on their own footprints. A
    header is a connector, and no connector is exempt (M387): it is asked until its own facts hold it."""
    b = Board()
    b.add("J1", "Connector_Generic:Conn_01x02", {"1": ("+5V", "", "passive"), "2": ("GND", "", "passive")},
          footprint="Connector_PinHeader_2.54mm:PinHeader_1x02_P2.54mm_Vertical")  # fmt: skip
    b.add("H1", "Mechanical:MountingHole_Pad", {"1": ("GND", "", "passive")},
          footprint="MountingHole:MountingHole_3.2mm_M3_Pad")  # fmt: skip
    b.add(
        "TP1",
        "Connector:TestPoint",
        {"1": ("+5V", "", "passive")},
        footprint="TestPoint:TestPoint_Pad_D1.0mm",
    )
    b.add("FID1", "Mechanical:Fiducial", {}, footprint="Fiducial:Fiducial_1mm_Mask2mm")
    b.add("SW1", "Switch:SW_Push", {"1": ("+5V", "", "passive"), "2": ("EN", "", "passive")},
          footprint="Button_Switch_SMD:SW_SPST_B3U-1000P")  # fmt: skip
    b.add("JP1", "Jumper:SolderJumper_2_Open", {"1": ("EN", "", "passive"), "2": ("GND", "", "passive")},
          footprint="Jumper:SolderJumper-2_P1.3mm_Open_RoundedPad1.0x1.5mm")  # fmt: skip
    out = rule(b, {})
    assert sorted(out["exempt"]) == ["FID1", "H1", "JP1", "SW1", "TP1"], out
    assert list(out["asked"]) == ["J1"] and out["bounded"] == {}
    assert out["exempt"]["H1"].startswith("its pins stand on 1 net that reaches another part, GND: ")
    assert out["exempt"]["SW1"].startswith(
        "a switch or a jumper: its footprint Button_Switch_SMD:SW_SPST_B3U-1000P is of KiCad's "
        "Button_Switch_SMD library"
    )
    assert out["asked"]["J1"].startswith("a connector with no facts: no connector is exempt for lacking them")
    # Connector facts with no rated current per contact hold nothing; facts of any other kind ask it as
    # what they say it is.
    header = made_up("header", {"kind": "connector", "mpn": "HDR-2"})
    assert rule(b, {"J1": header})["asked"]["J1"].startswith(
        "a connector whose facts (header.json) give no rated current per contact"
    )
    module = ic_facts("MODULE-ON-HEADERS", "digital", [pin("1", "VIN", "supply", abs=[0, 6])])
    assert "J1" in rule(b, {"J1": module})["asked"]


def test_a_regulator_drawn_as_a_connector_fails_and_a_footprint_kicad_does_not_ship_is_no_connector():
    """Third review, finding 11: an LDO drawn with Connector_Generic:Conn_01x05, with facts of kind
    connector or none, on a SOT-23-5: its footprint is a package of an IC, so it is asked, and its line
    asks for facts of what the package holds, never `thermal` in a connector's facts, which the loader
    refuses. A connector's footprint of a library KiCad does not ship, or a symbol of the project's own
    library, takes no part out."""
    b = Board()
    b.add("U1", "Connector_Generic:Conn_01x05", {
        "1": ("+5V", "", "passive"), "2": ("GND", "", "passive"), "5": ("+3V3", "", "passive"),
    }, footprint="Package_TO_SOT_SMD:SOT-23-5")  # fmt: skip
    b.add("C1", "Device:C", {"1": ("+3V3", "", "passive"), "2": ("GND", "", "passive")}, "1u")
    connector = made_up("lm1117", {"kind": "connector", "mpn": "LM1117MPX-3.3"})
    for facts in ({}, {"U1": connector}):
        out = rule(b, facts)
        assert "U1" in out["asked"], out
        failures = thermal.asked(entries_of(b, facts), None, power=out["asked"])["failures"]
        line = next(f for f in failures if f.startswith("thermal: U1 ("))
        if facts:
            assert line.endswith(
                "its facts (lm1117.json) are of kind connector, which takes no thermal figure: write them as "
                "what its package holds (an ic, a transistor or a diode, the ratings skill)"
            ), line
        assert "write `thermal` with theta_ja into its facts (lm1117.json)" not in line
    with pytest.raises(ratings.Refusal):
        made_up(
            "lm1117",
            {"kind": "connector", "mpn": "X", "thermal": {"junction_max": 1, "theta_ja": 1, "page": 1}},
        )
    # On a header's footprint it is a connector, and no connector is exempt (M387): with no facts (the final
    # check's probe p1d: a TLV75533 named in parts.csv, drawn as a header) or with facts of kind connector
    # that give no rated current per contact, it is asked, on any footprint library.
    b.net.parts["U1"].footprint = "Connector_PinHeader_2.54mm:PinHeader_1x05_P2.54mm_Vertical"
    for footprints in (FOOTPRINTS, FOOTPRINTS - {"Connector_PinHeader_2.54mm"}, None):
        assert rule(b, {"U1": connector}, footprints=footprints)["asked"]["U1"].startswith(
            "a connector whose facts (lm1117.json) give no rated current per contact"
        )
    entries = {"U1": ("TLV75533PDBVR", None), "C1": ("", None)}
    out = thermal.asked_parts(b.net, entries, held(), FOOTPRINTS, SYMBOLS)
    assert out["asked"]["U1"].startswith("a connector with no facts: no connector is exempt for lacking them")
    line = thermal.power_line("U1", "TLV75533PDBVR", out["asked"]["U1"], None, False)
    assert line.startswith(
        "thermal: U1 (TLV75533PDBVR) is asked (every fitted part but one the tool shows small) and is not "
        "held: a connector with no facts"
    ), line
    b.net.parts["U1"].symbol = "OBD:Conn_01x05"
    assert "U1" in rule(b, {"U1": connector})["asked"]


def test_a_part_of_an_unknown_library_with_no_facts_fails():
    """No facts and a library no list names: it is asked, its line asks for its facts with its figure."""
    b = Board()
    b.add("XU1", "Lark:LNK3205D", {"1": ("VIN", "D", "passive"), "2": ("GND", "S", "passive")},
          footprint="Lark:SO-8C")  # fmt: skip
    tie(b, "VIN", "GND")
    out = rule(b, {})
    assert out["asked"] == {"XU1": "it has no facts"}, out
    line = thermal.power_line("XU1", "", out["asked"]["XU1"], None, False)
    assert line.startswith(
        "thermal: XU1 (no part number) is asked (every fitted part but one the tool shows small) and is "
        "neither judged nor bounded: (a) it has no facts; (b) it has no facts: write its facts from its "
        "datasheet"
    ), line
    assert guide.hint("sim", line)[0].startswith("The gate asks every fitted part"), line


# ------------------------------------------------------------------ the bound (b)


# A header's facts, made up: nothing stands behind its signal pins, so they bring an input no current.
HEADER = made_up("header", {"kind": "connector", "symbol": "Connector_Generic:Conn_01x05", "pins": [
    {"numbers": ["1"], "outside": "source"}, {"numbers": ["2"], "outside": "source"},
    {"numbers": ["3", "4", "5"], "outside": "nothing"},
]})  # fmt: skip


def small_board() -> Board:
    """An INA180 on +3V3, its OUT to a header's pin; the header on KiCad's footprint, its facts `HEADER`."""
    b = Board()
    b.add("U3", "Amplifier_Current:INA180A1", {
        "1": ("SENSE", "OUT", "output"), "2": ("GND", "GND", "power_in"), "5": ("+3V3", "VS", "power_in"),
        "3": ("IN+", "IN+", "input"), "4": ("IN-", "IN-", "input"),
    }, footprint="Package_TO_SOT_SMD:SOT-23-5")  # fmt: skip
    b.add("J1", "Connector_Generic:Conn_01x05", {
        "1": ("+3V3", "", "passive"), "2": ("GND", "", "passive"), "3": ("SENSE", "", "passive"),
        "4": ("IN+", "", "passive"), "5": ("IN-", "", "passive"),
    }, footprint="Connector_PinHeader_2.54mm:PinHeader_1x05_P2.54mm_Vertical")  # fmt: skip
    return b


def test_a_small_ic_with_its_facts_and_figure_is_bounded_with_no_deck_and_with_no_figure_fails():
    """The INA180's facts give VS 300 uA, OUT 8 mA and theta_ja 197.1 C/W on no named board: with +3V3
    stated (3.0 to 3.6 V) its heat is at most 3.6 x 0.0003 + 3.6 x 0.008 = 0.02988 W, and 85 C + 2 x
    197.1 x 0.02988 = 96.78 C, under its 150 C: bounded, no deck, no row, no failure and no warning. The
    same facts with no figure fail, and the step asks for theta_ja."""
    b = small_board()
    given = held({"+3V3": (3.0, 3.6)})
    out = rule(b, {"U3": AMPLIFIER, "J1": HEADER}, given)
    # the header's facts are made up and name it by its symbol: no connector is exempt (M387)
    assert out["asked"].pop("J1").startswith("a connector whose facts (header.json) name")
    assert out["asked"] == {} and list(out["bounded"]) == ["U3"], out
    record = out["bounded"]["U3"]
    assert record["watts"] == pytest.approx(3.6 * 0.0003 + 3.6 * 0.008)
    assert record["junction"] == pytest.approx(85 + 2 * 197.1 * record["watts"]) and record["margin"] == 2
    board = thermal.asked(
        entries_of(b, {"U3": AMPLIFIER, "J1": HEADER}), None, power=out["asked"], bounded=out["bounded"]
    )
    assert board["failures"] == [] and board["not_judged"] == [], board
    assert "1 bounded by their facts: U3" in board["line"]
    assert record["line"].startswith("thermal U3: bounded at 96.78 C, under 150 C, the part's own rating")
    bare = ratings.Facts(AMPLIFIER.where, "ic", {k: v for k, v in AMPLIFIER.data.items() if k != "thermal"})
    out = rule(b, {"U3": bare, "J1": HEADER}, given)
    assert list(out["asked"]) == ["J1", "U3"]
    del out["asked"]["J1"]
    line = thermal.asked(entries_of(b, {"U3": bare}), None, power=out["asked"])["failures"][0]
    assert line.endswith(
        "(b) its facts (battery-blocks.json: part 1) carry no theta_ja: write `thermal` with theta_ja into "
        "its facts (battery-blocks.json: part 1) from the datasheet's thermal table (junction_max, theta_ja "
        f"and the JEDEC board of each figure, with the pages); {thermal.ACCEPT_STEP}"
    ), line


def test_a_made_up_buffer_ic_is_bounded_and_each_thing_its_bound_lacks_is_named():
    """A buffer IC of family linear, its figures made up: VCC 10 uA, Y 32 mA, junction 150 C, theta_ja 200
    C/W on the 2s2p board, taken once on a board of 2 inner planes. Each fact taken out leaves it unbounded
    with its step named: no ambient, no supply current, no output current, no theta_ja. No wattage lets it
    pass: at 1 uW it is still asked with no figure. The same facts of family digital have no bound (review 4):
    a logic part's supply current is static, and its Cpd x V^2 x f rests on a frequency nothing states."""
    b = Board()
    b.add("U5", "74xGxx:74LVC1G17", {
        "2": ("IN", "A", "input"), "3": ("GND", "GND", "power_in"), "4": ("OUT", "Y", "output"),
        "5": ("+3V3", "VCC", "power_in"),
    }, footprint="Package_TO_SOT_SMD:SOT-23-5")  # fmt: skip
    b.add("J1", "Connector_Generic:Conn_01x03", {
        "1": ("IN", "", "passive"), "2": ("OUT", "", "passive"), "3": ("+3V3", "", "passive"),
    }, footprint="Connector_PinHeader_2.54mm:PinHeader_1x03_P2.54mm_Vertical")  # fmt: skip
    pins = [
        pin("5", "VCC", "supply", abs=[-0.5, 6.5], amps=0.00001), pin("3", "GND", "ground"),
        pin("2", "A", "input", abs=[-0.5, 6.5]), pin("4", "Y", "output", abs=[-0.5, 6.5], swing=["GND",
        "VCC"],
                                                      amps=0.032),
    ]  # fmt: skip
    figure = {"junction_max": 150, "theta_ja": 200, "boards": {"theta_ja": "2s2p", "page": 1}, "page": 1}
    logic = ratings.Facts("logic.json", "ic", {"kind": "ic", "mpn": "LOGIC", "family": "linear",
                                                "pins": pins, "thermal": figure})  # fmt: skip
    header = made_up("header3", {"kind": "connector", "symbol": "Connector_Generic:Conn_01x03", "pins": [
        {"numbers": ["1", "2"], "outside": "nothing"}, {"numbers": ["3"], "outside": "source"}]})  # fmt: skip
    given = held({"+3V3": (3.0, 3.6)}, inner=2)
    out = rule(b, {"U5": logic, "J1": header}, given)
    assert list(out["bounded"]) == ["U5"] and out["bounded"]["U5"]["margin"] == 1.0
    assert out["bounded"]["U5"]["junction"] == pytest.approx(85 + 200 * 3.6 * (0.00001 + 0.032))
    # Unstated, the supply spans its own absolute limits, -0.5 V to 6.5 V: 85 + 200 x 7 x 0.03201 = 129.8 C.
    unstated = rule(b, {"U5": logic, "J1": header}, held(inner=2))["bounded"]["U5"]["junction"]
    assert unstated == pytest.approx(85 + 200 * 7.0 * 0.03201)
    digital = ratings.Facts("logic.json", "ic", {**logic.data, "family": "digital"})
    assert rule(b, {"U5": digital, "J1": header}, given)["asked"]["U5"].startswith(
        "no bound is worked for a digital part: the supply current its facts give is static"
    )

    def lacking(facts: ratings.Facts, given: thermal.Held) -> str:
        found = rule(b, {"U5": facts, "J1": header}, given)
        assert list(found["asked"]) == ["J1", "U5"], found  # the made-up header is a connector (M387)
        return found["asked"]["U5"]

    assert lacking(logic, held({"+3V3": (3.0, 3.6)}, ambient=None)).startswith(
        "ratings.json states no ambient"
    )
    no_icc = [{**p, "amps": None} if p["name"] == "VCC" else p for p in pins]
    no_icc = [{k: v for k, v in p.items() if v is not None} for p in no_icc]
    said = lacking(ratings.Facts("logic.json", "ic", {**logic.data, "pins": no_icc}), given)
    assert said.startswith("its facts (logic.json) give its supply pin VCC no `amps`"), said
    no_out = [{k: v for k, v in p.items() if not (p["name"] == "Y" and k == "amps")} for p in pins]
    said = lacking(ratings.Facts("logic.json", "ic", {**logic.data, "pins": no_out}), given)
    assert said.startswith(
        "its facts (logic.json) give its output pin Y no `amps`, and ratings.json states"
    ), said
    # ratings.json's own load on the pin stands in for the facts' greatest current.
    out = rule(b, {"U5": ratings.Facts("logic.json", "ic", {**logic.data, "pins": no_out}), "J1": header},
               held({"+3V3": (3.0, 3.6)}, {"U5.4": 0.002}))  # fmt: skip
    assert out["bounded"]["U5"]["watts"] == pytest.approx(3.6 * 0.00001 + 3.6 * 0.002)
    tiny = ratings.Facts("logic.json", "ic", {**{k: v for k, v in logic.data.items() if k != "thermal"}})
    assert lacking(tiny, given).startswith("its facts (logic.json) carry no theta_ja")


def test_a_bound_over_the_limit_asks_for_a_deck_and_a_mosfet_switching_a_resistor_fails_until_judged():
    """The TPS22917's VOUT is 2 A: 3.6 V x 2 A at 183 C/W is far over its 125 C, so (b) cannot hold it and
    the line asks for a deck's row. A MOSFET switching a 4.7 ohm heater from +12V, its facts made up with a
    figure and its current stated: its rated 30 V x 2.55 A bounds nothing under its limit, so it fails;
    named in sim/thermal.json with its figure it is judged by its row and fails no more."""
    b = Board()
    b.add("U1", "Power_Management:TPS22917DBV", {
        "1": ("+3V3", "VIN", "power_in"), "2": ("GND", "GND", "power_in"), "6": ("VLOAD", "VOUT",
        "power_out"),
    }, footprint="Package_TO_SOT_SMD:SOT-23-6")  # fmt: skip
    b.add("C1", "Device:C", {"1": ("VLOAD", "", "passive"), "2": ("GND", "", "passive")}, "1u")
    b.add("C2", "Device:C", {"1": ("+3V3", "", "passive"), "2": ("GND", "", "passive")}, "1u")
    out = rule(b, {"U1": SWITCH}, held({"+3V3": (3.0, 3.6)}))
    assert out["asked"]["U1"].startswith(
        "its bound is over its limit: 85 C (made up for the tests) + 2 x 183 C/W"
    )
    line = thermal.power_line("U1", "TPS22917DBVR", out["asked"]["U1"], SWITCH, False)
    assert "print its power from a deck at every run and name it in sim/thermal.json" in line, line
    figure = {"junction_max": 150, "theta_ja": 100, "page": 1}
    fet = fet_facts(thermal=figure)
    b = heater_board("4R7")
    given = held({"+12V": (11.4, 12.6)}, {"Q1": 2.55})
    out = rule(b, {"Q1": fet}, given)
    assert out["asked"]["Q1"].startswith("its bound is over its limit"), out
    assert "30 V, its rated VDS, x 2.55 A" in out["asked"]["Q1"]
    entries = entries_of(b, {"Q1": fet})
    assert any(f.startswith("thermal: Q1 (FET-SOT23) is asked") for f in
               thermal.asked(entries, None, power=out["asked"])["failures"])  # fmt: skip
    judged = thermal.asked(entries, {"Q1": "FET-SOT23"}, power=out["asked"])["failures"]
    assert not any(f.startswith("thermal: Q1 (") for f in judged), judged
    # Taking its facts out, or its figure, leaves it failing: nothing is held by omission.
    for facts in ({}, {"Q1": fet_facts()}):
        found = rule(b, facts, given)
        assert "Q1" in found["asked"]
        failures = thermal.asked(entries_of(b, facts), {"Q1": "FET-SOT23"}, power=found["asked"])["failures"]
        assert any(f.startswith("thermal: Q1 (") for f in failures), failures


def switch_board() -> Board:
    """The final check's probe p3c: Q1 switches R3, 1 ohm, from +5V; its gate on a divider's OUT."""
    b = Board()
    b.add("R3", "Device:R", {"1": ("+5V", "", "passive"), "2": ("DRN", "", "passive")}, "1",
          footprint="Resistor_SMD:R_0603_1608Metric")  # fmt: skip
    b.add("Q1", "Transistor_FET:AO3400A", {
        "1": ("OUT", "G", "input"), "2": ("GND", "S", "passive"), "3": ("DRN", "D", "passive"),
    }, footprint="Package_TO_SOT_SMD:SOT-23")  # fmt: skip
    b.add("C3", "Device:C", {"1": ("DRN", "", "passive"), "2": ("GND", "", "passive")}, "100n",
          footprint="Capacitor_SMD:C_0603_1608Metric")  # fmt: skip
    return tie(b, "+5V", "OUT", "GND")


ONE_OHM = made_up("r1", {"kind": "resistor", "mpn": "R-1R", "tolerance": 0.01, "watts": 0.1, "volts": 50})


def test_a_current_the_netlist_fixes_is_worked_and_an_understated_one_is_refused_with_the_figure():
    """The final check's finding 3 (M388): ratings.json stated 1 mA through an AO3400A switching 1 ohm from
    5 V, and its bound passed at 47.5 C. R3 stands between +5V (5 V) and DRN, and Q1's channel between DRN
    and GND (0 V): the chain passes at most (5 - 0) V / (1 ohm x (1 - 1 %)) = 5.0505 A. A stated current
    under it, on the part or on a pin, refuses each part of the chain with the figure; a capacitor on DRN
    takes no steady current and leaves the chain whole."""
    b = switch_board()
    fet = fet_facts(thermal={"junction_max": 150, "theta_ja": 125, "page": 1})
    facts = {"Q1": fet, "R3": ONE_OHM, "C3": PASSIVE_FACTS["C1"]}
    given = held({"+5V": (5.0, 5.0)}, {"Q1": 0.001, "R3": 0.001})
    out = rule(b, facts, given)
    worked = 5.0 / 0.99
    assert ratings.si(worked, "A") == "5.05 A"
    assert out["asked"]["Q1"] == (
        "the netlist fixes up to 5.05 A through it, and ratings.json states 1 mA for Q1: R3, Q1 stand in "
        "series between +5V and GND (ratings.json), whose greatest 5 V across over the least 990 mohm "
        "(R3 1 - 1% (r1.json)) is 5.05 A: state parts.Q1.amps at 5.05 A or more, the greatest the netlist "
        "lets through it"
    ), out["asked"]
    assert out["asked"]["R3"].startswith("the netlist fixes up to 5.05 A through it, and ratings.json states "
                                         "1 mA for R3")  # fmt: skip
    assert "Q1" not in out["bounded"]
    line = thermal.power_line("Q1", "FET-SOT23", out["asked"]["Q1"], fet, True)
    assert line.startswith(
        "thermal: Q1 (FET-SOT23) is asked (every fitted part but one the tool shows small) and is not held: "
        "the netlist fixes up to 5.05 A"
    ), line
    # judged by a row of sim/thermal.json, the understated current still fails
    failures = thermal.asked(entries_of(b, facts), {"Q1": "FET-SOT23"}, power=out["asked"])["failures"]
    assert any(f.startswith("thermal: Q1 (FET-SOT23) is asked") for f in failures), failures
    # on a pin, too
    pinned = rule(b, facts, held({"+5V": (5.0, 5.0)}, {"Q1": 5.1, "R3.1": 0.5}))
    low = {ref for ref, why in pinned["asked"].items() if why.startswith(thermal.UNDERSTATED)}
    assert low == {"R3"} and "states 500 mA for R3.1" in pinned["asked"]["R3"], pinned
    # stated at the worked figure, nothing is refused for it: the bound then judges Q1
    full = rule(b, facts, held({"+5V": (5.0, 5.0)}, {"Q1": 5.06, "R3": 5.06}))
    assert not full["asked"].get("Q1", "").startswith(thermal.UNDERSTATED), full
    assert not full["asked"].get("R3", "").startswith(thermal.UNDERSTATED), full
    # with Q1's facts gone, DRN reaches no stated net through parts the tool reads: no figure is worked
    alone = rule(b, {"R3": ONE_OHM, "C3": PASSIVE_FACTS["C1"]}, given)
    assert not any(why.startswith(thermal.UNDERSTATED) for why in alone["asked"].values()), alone


def test_a_chain_of_resistors_is_worked_end_to_end_and_a_diode_ends_it():
    """2 resistors and a ferrite in series from +12V (11.4 to 12.6 V) to GND: the least is 100 x 0.99 + 47 x
    0.99 = 145.53 ohm, the greatest across 12.6 V, so 86.6 mA; R1 stated 50 mA is refused. An LED in the
    chain stops it: the netlist fixes no junction's drop, so nothing is worked there."""
    b = Board()
    b.add("R1", "Device:R", {"1": ("+12V", "", "passive"), "2": ("A", "", "passive")}, "100",
          footprint="Resistor_SMD:R_0603_1608Metric")  # fmt: skip
    b.add("FB1", "Device:FerriteBead", {"1": ("A", "", "passive"), "2": ("B", "", "passive")}, "FB",
          footprint="Inductor_SMD:L_0603_1608Metric")  # fmt: skip
    b.add("R2", "Device:R", {"1": ("B", "", "passive"), "2": ("GND", "", "passive")}, "47",
          footprint="Resistor_SMD:R_0603_1608Metric")  # fmt: skip
    tie(b, "+12V", "GND")
    r = made_up("r", {"kind": "resistor", "mpn": "R", "tolerance": 0.01, "watts": 0.25, "volts": 50})
    facts = {"R1": r, "R2": r, "FB1": PASSIVE_FACTS["FB1"]}
    out = rule(b, facts, held({"+12V": (11.4, 12.6)}, {"R1": 0.05}))
    assert out["asked"]["R1"].startswith(
        "the netlist fixes up to 86.6 mA through it, and ratings.json states 50 mA for R1: R1, FB1, R2 stand "
        "in series between +12V and GND (ratings.json), whose greatest 12.6 V across over the least 146 ohm "
        "(R1 100 - 1% (r.json); R2 47 - 1% (r.json)) is 86.6 mA"
    ), out["asked"]
    assert 12.6 / (147 * 0.99) == pytest.approx(0.08658, rel=1e-3)
    b.net.parts.pop("FB1")
    b.net.nets["A"] = [n for n in b.net.nets["A"] if n.ref != "FB1"]
    b.net.nets["B"] = [n for n in b.net.nets["B"] if n.ref != "FB1"]
    b.add("D1", "Device:LED", {"2": ("A", "A", "passive"), "1": ("B", "K", "passive")}, "red",
          footprint="LED_SMD:LED_0603_1608Metric")  # fmt: skip
    led = made_up("led", {"kind": "diode.led", "mpn": "LED", "diodes": [{"anode": "2", "cathode": "1"}],
                          "amps_forward": 0.02})  # fmt: skip
    out = rule(b, {"R1": r, "R2": r, "D1": led}, held({"+12V": (11.4, 12.6)}, {"R1": 0.005}))
    assert not any(why.startswith(thermal.UNDERSTATED) for why in out["asked"].values()), out["asked"]


ESD = entry("TPD2E2U06DCKR")


def esd_board() -> Board:
    """The USB-C block's clamp TPD2E2U06 (DCK) on D+ and D- to GND."""
    b = Board()
    b.add("U1", "Power_Protection:TPD2E2U06DCK", {
        "1": ("D+", "IO1", "passive"), "2": ("D-", "IO2", "passive"), "3": ("GND", "GND", "passive"),
    }, footprint="Package_TO_SOT_SMD:SOT-323_SC-70")  # fmt: skip
    return tie(b, "D+", "D-", "GND")


def test_a_clamp_under_its_working_voltage_is_held_by_its_ambient_and_refused_where_it_conducts():
    """The final check's finding 4 (M389): TPD2E2U06 prints no junction maximum (SLLSEG9C), so no board of
    the usbc block could pass. Its section 6.5 holds over the operating free-air range: IIO under 10 uA up
    to VRWM 5.5 V, TA to 125 C (6.3), RthetaJA 308.3 C/W (6.4), all page 4. With D+ and D- at 0 to 3.6 V
    its steady heat is at most 2 x 10 uA x 3.6 V = 72 uW, 2 x 308.3 x 72e-6 = 0.044 C over the air: 85 C
    is held under 125 C. Over 5.5 V, or forward, it conducts and is refused; unstated volts, a reverse
    current under the board's ambient or past its own volts, and facts that lack a key are not held."""
    b = esd_board()
    usb = {"D+": (0.0, 3.6), "D-": (0.0, 3.6)}
    out = rule(b, {"U1": ESD}, held(usb))
    record = out["ambient"]["U1"]
    assert record["line"] == (
        "thermal U1: held by its operating ambient: the board's greatest ambient 85 C (made up for the "
        "tests) is at or under 125 C (TA, Operating Free Air Temperature (6.3, Recommended Operating "
        "Conditions), TPD2E2U06 datasheet, SLLSEG9C, June 2013, revised December 2019, p 4); ratings "
        "holds every line of it: its steady heat is its reverse current, at most 10 uA at 5.5 V (p 4) "
        "times 3.6 V and 3.6 V across its 2 diodes, 72 uW, which lifts its junction 2 x 308.3 C/W x 72 uW "
        "= 0.044 C over the air (RthetaJA, Junction-to-ambient thermal resistance, DCK (6.4, Thermal "
        "Information), p 4); read once: the facts ti-tpd2e2u06.json"
    ), record["line"]
    assert 2 * 308.3 * 2 * 10e-6 * 3.6 == pytest.approx(0.0444, abs=1e-4)
    assert "U1" in rule(b, {"U1": ESD}, held({"D+": (0.0, 5.5), "D-": (0.0, 5.5)}))["ambient"]

    def why(given: thermal.Held, facts: ratings.Facts = ESD) -> str:
        found = rule(b, {"U1": facts}, given)
        assert "U1" not in found["ambient"], found
        return found["asked"]["U1"]

    assert "can stand 6 V (ratings.json), over its working voltage 5.5 V" in why(
        held({**usb, "D+": (0, 6.0)})
    )
    assert "can stand 500 mV forward (ratings.json): it conducts" in why(held({**usb, "D-": (-0.5, 3.6)}))
    assert "ratings.json states no volts for D-" in why(held({"D+": (0.0, 3.6)}))
    assert "is over its operating ambient 125 C" in why(held(usb, ambient=130.0))
    cold = ratings.Facts(ESD.where, ESD.kind, {**ESD.data, "amps_reverse": {**ESD.data["amps_reverse"],
                                                                           "celsius": 25}})  # fmt: skip
    assert "its facts give its reverse current at 25 C (p 4), under the board's greatest ambient 85 C" in why(
        held(usb), cold
    )
    low = ratings.Facts(ESD.where, ESD.kind, {**ESD.data, "amps_reverse": {**ESD.data["amps_reverse"],
                                                                          "volts": 2.5}})  # fmt: skip
    assert "can stand 3.6 V, over the 2.5 V its facts give its reverse current at" in why(held(usb), low)
    for key in ("amps_reverse", "theta_ja", "ambient"):
        bare = ratings.Facts(ESD.where, ESD.kind, {k: v for k, v in ESD.data.items() if k != key})
        assert thermal.CLAMP_KEYS in why(held(usb), bare), key
    # a part whose facts carry `thermal` is judged by its junction, never by its ambient
    with_figure = ratings.Facts(
        ESD.where, ESD.kind, {**ESD.data, "thermal": {"junction_max": 150, "theta_ja": 308.3, "page": 4}}
    )
    assert "U1" not in rule(b, {"U1": with_figure}, held(usb))["ambient"]
    with pytest.raises(ratings.Refusal, match="theta_ja: `page` is missing"):
        made_up("clamp", {**{k: v for k, v in ESD.data.items() if k != "source"},
                          "theta_ja": {"value": 308.3, "row": "RthetaJA"}})  # fmt: skip


def test_a_diode_s_bound_needs_its_stated_current_its_forward_voltage_and_its_reverse_current():
    """An indicator LED at 5 mA, its figures made up: 5 mA x 2.4 V at 20 mA plus its rated 5 V x 10 uA in
    reverse at 100 C, at 300 C/W on no board, 2 times: 85 + 2 x 300 x 0.01205 = 92.2 C, under its 125 C.
    With no stated current, no reverse current, a reverse current at a temperature under the junction (25
    C, review 4) or a forward voltage at a lower current, it is not bounded."""
    b = Board()
    b.add("D9", "Device:LED", {"1": ("GND", "K", "passive"), "2": ("IND", "A", "passive")},
          footprint="LED_SMD:LED_0603_1608Metric")  # fmt: skip
    b.add("R9", "Device:R", {"1": ("+3V3", "", "passive"), "2": ("IND", "", "passive")}, "220")
    tie(b, "+3V3", "GND")
    raw = {
        "kind": "diode.led", "mpn": "LED-0603", "diodes": [{"anode": "2", "cathode": "1"}],
        "amps_forward": 0.02, "volts_reverse": 5,
        "volts_forward": {"volts": 2.4, "amps": 0.02, "page": 1},
        "amps_reverse": {"amps": 0.00001, "volts": 5, "celsius": 100, "page": 1},
        "thermal": {"junction_max": 125, "theta_ja": 300, "page": 1},
    }  # fmt: skip
    led = made_up("led", raw)
    cold = made_up("led", {**raw, "amps_reverse": {**raw["amps_reverse"], "celsius": 25}})
    assert rule(b, {"D9": cold}, held(amps={"D9": 0.005}))["asked"]["D9"].startswith(
        "its facts give amps_reverse at 25 C, under the 92.23 C junction its bound gives"
    )
    out = rule(b, {"D9": led}, held(amps={"D9": 0.005}))
    assert out["bounded"]["D9"]["watts"] == pytest.approx(0.005 * 2.4 + 5 * 0.00001)
    assert out["bounded"]["D9"]["junction"] == pytest.approx(85 + 2 * 300 * (0.005 * 2.4 + 0.00005))
    assert rule(b, {"D9": led})["asked"]["D9"] == (
        "ratings.json states no current through it (parts.D9.amps); or write the maker's curve of its "
        "forward current against the ambient as `derating` with `ambient` (`workcenter curve`), which holds "
        "it by (c)"
    )
    no_back = made_up("led", {k: v for k, v in raw.items() if k != "amps_reverse"})
    assert "give no `amps_reverse`" in rule(b, {"D9": no_back}, held(amps={"D9": 0.005}))["asked"]["D9"]
    low = made_up("led", {**raw, "volts_forward": {"volts": 2.0, "amps": 0.001, "page": 1}})
    said = rule(b, {"D9": low}, held(amps={"D9": 0.005}))["asked"]["D9"]
    assert said.startswith("its facts give volts_forward at 0.001 A, under the 0.005 A ratings.json"), said


# ------------------------------------------------------------------ passives


def passives_board() -> Board:
    b = Board()
    for ref, symbol, footprint, value in (
        ("R1", "Device:R", "Resistor_SMD:R_0603_1608Metric", "10k"),
        ("C1", "Device:C", "Capacitor_SMD:C_0603_1608Metric", "1u"),
        ("L1", "Device:L", "Inductor_SMD:L_1210_3225Metric", "10u"),
        ("FB1", "Device:FerriteBead", "Inductor_SMD:L_0603_1608Metric", "600"),
    ):
        b.add(
            ref,
            symbol,
            {"1": ("+5V", "", "passive"), "2": ("GND", "", "passive")},
            value,
            footprint=footprint,
        )
    b.add("Y1", "Device:Crystal", {"1": ("XIN", "", "passive"), "2": ("XOUT", "", "passive")}, "32k",
          footprint="Crystal:Crystal_SMD_3215-2Pin_3.2x1.5mm")  # fmt: skip
    b.add("U1", "MCU:X", {"1": ("XIN", "XIN", "input"), "2": ("XOUT", "XOUT", "output")})
    return b


PASSIVE_FACTS = {
    "R1": made_up("r", {"kind": "resistor", "mpn": "R", "tolerance": 0.01, "watts": 0.1, "volts": 50}),
    "C1": made_up("c", {"kind": "capacitor.ceramic", "mpn": "C", "volts": 10}),
    "L1": made_up(
        "l", {"kind": "inductor", "mpn": "L", "tolerance": 0.2, "amps_saturation": 2, "amps_rms": 1}
    ),
    "FB1": made_up("fb", {"kind": "ferrite", "mpn": "FB", "amps": 1}),
    "Y1": made_up(
        "y", {"kind": "crystal", "mpn": "Y", "hertz": 32768, "ohms_esr": 70000, "farads_load": 1.25e-11}
    ),
}


def test_a_passive_is_covered_only_by_the_ratings_line_its_kind_names():
    """A resistor by resistor.power, a capacitor by capacitor.voltage, an inductor by inductor.heating
    and a ferrite by ferrite.current, each held (hold or accepted) by ratings from its facts; a crystal by
    its facts alone. A line ratings fails covers nothing (review 4: a resistor at 28 times its rating was
    counted covered and the plain gates went GREEN): the part is asked, with ratings' line. A line not
    judged, or none written, leaves the part asked, with ratings' own words and the step. With ratings not
    run, every one but the crystal is asked."""
    b = passives_board()
    worked = [
        ratings.Finding("hold", "R1", "resistor.power", "R1: 2.5 mW on 100 mW rated"),
        ratings.Finding("fail", "C1", "capacitor.voltage", "C1: 5 V on 6.3 V rated"),
        ratings.Finding("accepted", "L1", "inductor.heating", "L1: 1.2 A, its rated current is 1 A"),
        ratings.Finding("hold", "FB1", "ferrite.current", "FB1: 0.2 A on 1 A rated"),
    ]
    out = rule(b, PASSIVE_FACTS, held(findings=worked))
    assert sorted(out["covered"]) == ["FB1", "L1", "R1", "Y1"] and "U1" in out["asked"], out
    assert (
        out["asked"]["C1"] == "a capacitor: ratings fails its capacitor.voltage line: C1: 5 V on 6.3 V rated"
    )
    line = thermal.power_line("C1", "C", out["asked"]["C1"], PASSIVE_FACTS["C1"], False)
    assert line.endswith("the part is over its rating; change the part or the circuit until `workcenter "
                         "ratings` holds the line (an entry of ratings.json's `accepted` is the owner's word "
                         "on it)"), line  # fmt: skip
    worked[1] = ratings.Finding("hold", "C1", "capacitor.voltage", "C1: 5 V on 10 V rated")
    out = rule(b, PASSIVE_FACTS, held(findings=worked))
    assert "its ripple's heat is held by no line" in out["covered"]["C1"]
    loose = [
        ratings.Finding("not judged", "R1", "resistor.power", "R1 between +5V and GND: +5V has no span"),
        ratings.Finding(
            "hold", "L1", "inductor.current", "L1: the project states 0.5 A, it saturates at 2 A"
        ),
    ]
    out = rule(b, PASSIVE_FACTS, held(findings=loose))
    assert out["asked"]["R1"] == (
        "a resistor: ratings does not hold its resistor.power line: R1 between +5V and GND: +5V has no span"
    )
    assert out["asked"]["L1"].startswith("a inductor: ratings does not hold its inductor.heating line")
    assert out["asked"]["FB1"].startswith("a ferrite: ratings does not hold its ferrite.current line")
    line = thermal.power_line("R1", "R", out["asked"]["R1"], PASSIVE_FACTS["R1"], False)
    assert line.endswith(
        "is not covered: a resistor: ratings does not hold its resistor.power line: R1 between +5V and GND: "
        "+5V has no span: make `workcenter ratings` hold that line from its facts (the ratings skill): state "
        "what the line lacks, in ratings.json (a net's span; for a part between 2 nets that move together, "
        "as "
        "a bootstrap capacitor's, the volts across it as parts.R1.volts) or in its facts"
    ), line
    out = rule(b, PASSIVE_FACTS, held(findings=None, why="the project has no ratings.json"))
    assert sorted(out["asked"]) == ["C1", "FB1", "L1", "R1", "U1"] and list(out["covered"]) == ["Y1"]
    assert out["asked"]["R1"].endswith("did not judge the board: the project has no ratings.json")


def test_a_passive_s_facts_on_an_ic_s_package_or_on_3_pins_are_no_passive():
    """Resistor facts on a SOT-23-5, or on 3 pins, and crystal facts off KiCad's Crystal footprints: the
    part is asked as any other, and its line asks for facts of what it holds."""
    b = passives_board()
    worked = [ratings.Finding("hold", "R1", "resistor.power", "R1: 2.5 mW on 100 mW rated")]
    b.net.parts["R1"].footprint = "Package_TO_SOT_SMD:SOT-23-5"
    b.net.parts["Y1"].footprint = "Lark:XTAL"
    out = rule(b, PASSIVE_FACTS, held(findings=worked))
    assert "R1" in out["asked"] and "Y1" in out["asked"], out
    line = thermal.power_line("R1", "R", out["asked"]["R1"], PASSIVE_FACTS["R1"], False)
    assert line.endswith(
        "are of kind resistor, which takes no thermal figure: write them as what its package "
        "holds (an ic, a transistor or a diode, the ratings skill)"
    ), line
    b = passives_board()
    b.net.parts["R1"].pins["3"] = "OUT"
    b.net.nets.setdefault("OUT", []).append(ratings.Node("R1", "3", "", "passive", False))
    b.net.nets["OUT"].append(ratings.Node("U1", "9", "", "output", False))
    assert "R1" in rule(b, PASSIVE_FACTS, held(findings=worked))["asked"]


# ------------------------------------------------------------------ ratings and the facts


def test_ratings_holds_an_inductor_s_heating_at_its_stated_current_and_takes_the_bound_s_facts():
    """An inductor whose current ratings.json states is held to its rated (rms) current too, the line the
    thermal rule reads; the facts take a diode's `amps_reverse` and a bipolar's `volts_saturation`, and
    the skeleton asks an IC's thermal figure."""
    led = made_up("led", {
        "kind": "diode.led", "mpn": "LED", "diodes": [{"anode": "2", "cathode": "1"}], "amps_forward": 0.02,
        "amps_reverse": {"amps": 0.00001, "volts": 5, "celsius": 25, "page": 1},
    })  # fmt: skip
    assert led.data["amps_reverse"]["amps"] == 0.00001
    with pytest.raises(ratings.Refusal, match="amps_reverse"):
        made_up("led", {**led.data, "amps_reverse": {"amps": 0.00001, "page": 1}})
    bjt = made_up("bjt", {
        "kind": "transistor.bjt", "mpn": "BJT", "transistors": [{"base": "1", "emitter": "2",
        "collector": "3"}],
        "volts_collector_emitter": 40, "volts_saturation": {"volts": 0.3, "amps": 0.1, "page": 1},
    })  # fmt: skip
    assert bjt.data["volts_saturation"]["volts"] == 0.3
    b = Board()
    b.add("U1", "MCU:X", {"1": ("+3V3", "VCC", "power_in"), "2": ("GND", "GND", "power_in")})
    b.add("D1", "Device:LED", {"1": ("GND", "K", "passive"), "2": ("+3V3", "A", "passive")})
    skeleton = ratings.skeleton(b.net, "U1", "MCU-X")
    assert skeleton["thermal"] == {
        "junction_max": "FILL", "junction_operating": "FILL", "theta_ja": "FILL",
        "boards": {"theta_ja": "FILL", "page": "FILL"}, "page": "FILL",
    }  # fmt: skip
    diode = ratings.skeleton(b.net, "D1", "LED")
    assert (
        "thermal" in diode
        and diode["amps_reverse"]["amps"] == "FILL"
        and diode["volts_forward"]["volts"] == "FILL"
    )


def test_a_bipolar_s_and_an_led_s_least_heat_is_held_and_one_their_facts_cannot_give_fails():
    """A row of a bipolar is held to its stated current x its VCE(sat) at a current no greater, an LED's
    to its current x its forward voltage; their facts lacking it, the row is not judged."""
    b = Board()
    b.add("Q1", "Transistor_BJT:MMBT3904", {
        "1": ("BASE", "B", "input"), "2": ("GND", "E", "passive"), "3": ("LOAD", "C", "passive"),
    })  # fmt: skip
    b.add("D1", "Device:LED", {"1": ("LOAD", "K", "passive"), "2": ("+5V", "A", "passive")})
    bjt = made_up("bjt", {
        "kind": "transistor.bjt", "mpn": "BJT", "transistors": [{"base": "1", "emitter": "2",
        "collector": "3"}],
        "volts_collector_emitter": 40, "volts_saturation": {"volts": 0.3, "amps": 0.1, "page": 1},
    })  # fmt: skip
    led = made_up("led", {
        "kind": "diode.led", "mpn": "LED", "diodes": [{"anode": "2", "cathode": "1"}], "amps_forward": 0.2,
        "volts_forward": {"volts": 3.2, "amps": 0.1, "page": 1},
    })  # fmt: skip
    floor, unworked = thermal.floors(
        b.net, entries_of(b, {"Q1": bjt, "D1": led}), {}, {"Q1": 0.15, "D1": 0.15}
    )
    assert (
        unworked == {}
        and floor["Q1"][0] == pytest.approx(0.15 * 0.3)
        and floor["D1"][0] == pytest.approx(0.48)
    )
    bare = made_up("bjt", {k: v for k, v in bjt.data.items() if k not in ("volts_saturation", "source")})
    _, unworked = thermal.floors(b.net, entries_of(b, {"Q1": bare}), {}, {"Q1": 0.15})
    assert "state no `volts_saturation`" in unworked["Q1"], unworked
    _, unworked = thermal.floors(b.net, entries_of(b, {"Q1": bjt}), {}, {"Q1": 0.05})
    assert "write `volts_saturation` at a current no greater" in unworked["Q1"], unworked


# ------------------------------------------------------------------ the floors of a row (a), kept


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


def test_an_asked_part_judge_leaves_not_judged_fails_and_a_nominal_run_stays_a_warning():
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
    assert floor == {} and unworked["U3"].startswith("its least heat is at the start of its fast charge")
    volts = {"VCHG": (4.75, 5.5), "BATT+": (3.0, 4.2)}
    floor, unworked = thermal.floors(b.net, entries, volts, {"U3.10": 0.5})
    assert floor["U3"][0] == pytest.approx((5.5 - 3.0) * 0.5) and unworked == {}
    # A switcher: the power its output gives x (1 / its efficiency - 1), or not judged with none.
    board = buck_board()
    entries = entries_of(board, {"U1": BUCK, "U2": LOGIC})
    floor, unworked = thermal.floors(board.net, entries, {"+3V3": (3.2, 3.4)}, {"R3.2": 0.5})
    assert floor == {} and unworked["U1"].startswith("its least heat needs its efficiency")
    term = {**BUCK.data["switching"], "efficiency": 0.9}
    entries["U1"] = ("TLV62569DBVR", ratings.Facts(BUCK.where, BUCK.kind, {**BUCK.data, "switching": term}))
    floor, unworked = thermal.floors(board.net, entries, {"+3V3": (3.2, 3.4)}, {"U2.16": 0.5})
    assert floor["U1"][0] == pytest.approx(3.2 * 0.5 * (1 / 0.9 - 1)) and unworked == {}


def outside_board() -> tuple[Board, dict]:
    """A controller U1 on +12V whose GATE drives Q1's gate through R1; Q1 stands on its CS pin."""
    b = Board()
    b.add("U1", "Project:HV", {
        "1": ("+12V", "VIN", "power_in"), "3": ("GND", "GND", "power_in"), "4": ("GATE", "GATE", "output"),
        "2": ("CS", "CS", "input"), "6": ("VDD", "VDD", "power_out"),
    })  # fmt: skip
    b.add("R1", "Device:R", {"1": ("GATE", "", "passive"), "2": ("G1", "", "passive")}, "10")
    b.add("Q1", "Transistor_FET:X", {
        "1": ("G1", "G", "input"), "2": ("SW", "D", "passive"), "3": ("CS", "S", "passive"),
    })  # fmt: skip
    fet = made_up("fet", {
        "kind": "transistor.mosfet", "mpn": "FET-1", "volts_drain_source": 600, "volts_gate_source": 20,
        "transistors": [{"gate": "1", "drain": "2", "source": "3"}],
    })  # fmt: skip
    controller = ic_facts("HV-1", "regulator.switching", [
        pin("1", "VIN", "supply", amps=0.001), pin("2", "CS", "input"), pin("3", "GND", "ground"),
        pin("4", "GATE", "output"), pin("6", "VDD", "regulated", volts=[7.25, 7.75], **{"from": "VIN"}),
    ])  # fmt: skip
    return b, {"U1": controller, "Q1": fet}


def test_a_controller_s_least_heat_is_its_own_current_s_and_not_the_converter_s():
    """Lark's HV9961: an efficiency would charge it with the loss of a MOSFET, a diode and a choke outside
    it. 13.2 V x 1 mA, its own current, and (13.2 V less VDD's least 7.25 V) x the gate's 1.4 mA: 21.5 mW."""
    b, facts = outside_board()
    entries, volts = entries_of(b, facts), {"+12V": (10.8, 13.2)}
    floor, unworked = thermal.floors(b.net, entries, volts, {"U1.4": 0.0014}, power={"U1": ""})
    assert unworked == {} and floor["U1"][0] == pytest.approx(0.0132 + (13.2 - 7.25) * 0.0014)
    assert "the converter's power passes Q1, a power part of its own" in floor["U1"][1]
    low = thermal.under_floor("U1", {"worst": {"watts": 0.012}}, floor["U1"], "led.p_u1")
    assert low.startswith("thermal: U1: led.p_u1 gives at most 0.012 W")
    # with no gate current stated its own current alone; with no input or no current stated, not worked
    assert thermal.floors(b.net, entries, volts, {}, {"U1": ""})[0]["U1"][0] == pytest.approx(0.0132)
    assert "states no volts on +12V" in thermal.floors(b.net, entries, {}, {}, {"U1": ""})[1]["U1"]
    bare = json.loads(json.dumps(facts["U1"].data))
    del bare["pins"][0]["amps"]
    entries["U1"] = ("HV-1", ratings.Facts("hv.json", "ic", bare))
    assert "write `amps` into that pin" in thermal.floors(b.net, entries, volts, {}, {"U1": ""})[1]["U1"]


def high_side_board(topology: str = "buck") -> tuple[Board, dict]:
    """A high-side buck U3 whose SOURCE pin, its ground, is the node of L4, which feeds +12V."""
    b = Board()
    b.add("U3", "Project:LNK", {"4": ("VBUS", "D", "power_in"), "5": ("SW", "S", "power_in")})
    b.add("L4", "Device:L", {"1": ("SW", "", "passive"), "2": ("+12V", "", "passive")}, "470u")
    b.add("J2", "Connector_Generic:Conn_01x02", {"1": ("+12V", "", "passive"), "2": ("GND", "", "passive")})
    coil = made_up("coil", {"kind": "inductor", "mpn": "L-1", "tolerance": 0.2, "amps_saturation": 1})
    term = {"topology": topology, "hertz": [62000, 70000], "page": 1, "node": "S",
            "ohms_on": {"ohms": 27.6, "page": 1}}  # fmt: skip
    lnk = made_up("LNK-1", {"kind": "ic", "mpn": "LNK-1", "family": "regulator.switching", "switching": term,
        "pins": [pin("4", "D", "supply", abs=[-0.3, 725], amps=0.00018, page=1),
                 pin("5", "S", "ground", page=1)]})  # fmt: skip
    return b, {"U3": lnk, "L4": coil}


def test_a_high_side_buck_s_least_heat_is_its_switch_s_and_its_own_current_s():
    """Lark's LNK3204, whose datasheet prints no efficiency and whose SOURCE pins are its ground: at 198 V
    in and 0.1 A at 10.8 V out its input gives at least 1.08 W / 198 V = 5.45 mA, and 27.6 ohm x 0.1 A x
    5.45 mA = 15.1 mW; 198 V x 0.18 mA = 35.6 mW beside it."""
    b, facts = high_side_board()
    volts = {"VBUS": (103.3, 198.0), "+12V": (10.8, 13.2)}
    floor, unworked = thermal.floors(b.net, entries_of(b, facts), volts, {"J2.1": 0.1}, {"U3": ""})
    assert unworked == {}
    assert floor["U3"][0] == pytest.approx(27.6 * 0.1 * 1.08 / 198 + 198 * 0.00018)
    assert "its switching losses are left out" in floor["U3"][1]
    _, unworked = thermal.floors(b.net, entries_of(b, facts), volts, {}, {"U3": ""})
    assert "states no load" in unworked["U3"]
    # a boost's switch carries more than its load: the buck's product is no bound of it
    b, facts = high_side_board("boost")
    _, unworked = thermal.floors(b.net, entries_of(b, facts), volts, {"J2.1": 0.1}, {"U3": ""})
    assert unworked["U3"].startswith("its least heat needs its efficiency") and "`ohms_on`" in unworked["U3"]


def test_an_open_drain_pulled_up_to_a_buck_s_rail_feeds_no_inductor():
    """Wyvern's U2: its DIR output's pull-up stands on +3V3, and the buck that makes +3V3 stands behind
    L3. The rail is the buck's, held up as by a regulated pin, so DIR's current ends there. The inductor
    of a boost stands on its input, which the boost does not hold up: that one is still followed."""
    pull = made_up("pull", {"kind": "resistor", "mpn": "R-1", "tolerance": 0.01, "watts": 0.1, "volts": 50})
    b, facts = high_side_board()
    b.add("R9", "Device:R", {"1": ("DIR", "", "passive"), "2": ("+12V", "", "passive")}, "200k")
    b.add("U2", "Project:MUX", {"1": ("DIR", "DIR", "output")})
    entries = entries_of(b, {**facts, "R9": pull})
    assert thermal._power_fed(b.net, entries, "DIR", "U2") == ("", "")
    assert thermal._sourced(b.net, entries, "+12V", "U2") == "U3 pin 5 behind L4"
    assert thermal._sourced(b.net, entries, "+12V", "U3") == ""
    b, facts = high_side_board("boost")
    b.add("R9", "Device:R", {"1": ("DIR", "", "passive"), "2": ("+12V", "", "passive")}, "200k")
    b.add("U2", "Project:MUX", {"1": ("DIR", "DIR", "output")})
    assert thermal._power_fed(b.net, entries_of(b, {**facts, "R9": pull}), "DIR", "U2") == (
        "the inductor L4",
        "",
    )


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


def test_a_mosfet_s_and_a_rectifier_s_least_heat_is_held_and_one_their_facts_cannot_give_fails():
    """Third review, finding 3: floors() worked ICs alone, so a MOSFET's row modelled at its typical
    RDS(on) at 25 C passed at 105 C where its greatest RDS(on) at heat gives 134 C. A MOSFET's floor is
    I^2 x its greatest RDS(on) (`ohms_on`), risen by its `rds_on_celsius` share at the junction its row
    gives; a rectifier's is I x its greatest forward voltage. With no current, no `ohms_on`, no curve or
    no `volts_forward` the row fails as not judged."""
    b = heater_board("4R7")
    curve = {"gate_volts": 4.5, "share": [[25, 1.0], [125, 1.5]], "figure": "made up", "page": 1}
    fet = fet_facts(ohms_on={"ohms": 0.05, "celsius": 25, "gate_volts": 4.5, "page": 1}, rds_on_celsius=curve)
    entries = entries_of(b, {"Q1": fet})
    floor, unworked = thermal.floors(b.net, entries, {}, {})
    assert floor == {} and unworked["Q1"].startswith("its least heat needs the current through it")
    floor, unworked = thermal.floors(b.net, entries, {}, {"Q1": 2.027})
    assert (
        unworked == {}
        and floor["Q1"][0] == pytest.approx(2.027**2 * 0.05)
        and floor["Q1"][2] == curve["share"]
    )
    # The deck's 44 mohm at 25 C: 0.18 W, a junction of 105.18 C, where the share is 1.4: under the floor.
    row = {"worst": {"watts": 2.027**2 * 0.044, "junction": 105.18}}
    line = thermal.under_floor("Q1", row, floor["Q1"], "hbridge.p_q1")
    assert line and "x 1.4, its rds_on_celsius share at 105.2 C" in line, line
    honest = {"worst": {"watts": 2.027**2 * 0.05 * 1.6, "junction": 140}}
    assert thermal.under_floor("Q1", honest, floor["Q1"], "hbridge.p_q1") is None
    for facts, said in (
        (fet_facts(), "state no `ohms_on`"),
        (fet_facts(ohms_on=fet.data["ohms_on"]), "state no `rds_on_celsius`"),
    ):
        _, unworked = thermal.floors(b.net, entries_of(b, {"Q1": facts}), {}, {"Q1": 2.0})
        assert said in unworked["Q1"], unworked
    rect = ratings._facts("d.json", {
        "kind": "diode.rectifier", "mpn": "SS34", "diodes": [{"anode": "2", "cathode": "1"}],
        "volts_reverse": 40,
        "volts_forward": {"volts": 0.5, "amps": 3, "page": 2},
        "source": {"document": "made up", "read": "2026-12-16", "second_reader": "no"},
    })  # fmt: skip
    b = Board()
    b.add("J1", "Connector_Generic:Conn_01x02", {"1": ("VIN", "", "passive"), "2": ("GND", "", "passive")})
    b.add("D1", "Diode:SS34", {"1": ("+5V", "K", "passive"), "2": ("VIN", "A", "passive")})
    floor, unworked = thermal.floors(b.net, entries_of(b, {"D1": rect}), {}, {"D1": 3.0})
    assert floor["D1"][0] == pytest.approx(1.5) and unworked == {}
    floor, unworked = thermal.floors(b.net, entries_of(b, {"D1": rect}), {}, {"D1": 1.0})
    assert floor == {} and "write `volts_forward` at a current no greater" in unworked["D1"]


def test_a_charger_s_floor_is_at_the_cell_s_least_and_an_external_pass_controller_s_at_its_drive():
    """Third review, findings 2 and 9: a charger's floor was taken at its regulation voltage, about half
    its heat at the start of fast charge (MCP73831: 0.22 W where 0.49 W at 2.8 V); it is taken at the
    least ratings.json states on the cell. A linear controller whose output drives a transistor's base
    asked for the pass transistor's heat on itself; it asks for the drive current, and names it."""
    b, facts = charger_board({"name": "BAT", "role": "regulated", "volts": [4.168, 4.232], "amps": 0.5})
    entries = entries_of(b, {"U3": facts})
    floor, _ = thermal.floors(b.net, entries, {"VCHG": (4.75, 5.25), "BATT+": (2.8, 4.232)}, {"U3.10": 0.2})
    assert floor["U3"][0] == pytest.approx((5.25 - 2.8) * 0.2), floor
    assert "less 2.8 V, the least ratings.json states on BATT+" in floor["U3"][1]
    b = Board()
    b.add("J1", "Connector_Generic:Conn_01x02", {"1": ("+12V", "", "passive"), "2": ("GND", "", "passive")})
    b.add("U1", "Regulator_Linear:LM723_DIP14", {
        "12": ("+12V", "V+", "power_in"), "7": ("GND", "V-", "power_in"), "10": ("BASE", "VOUT", "output"),
    })  # fmt: skip
    b.add("Q1", "Transistor_BJT:BD139", {
        "1": ("+5V", "E", "passive"), "2": ("+12V", "C", "passive"), "3": ("BASE", "B", "input"),
    })  # fmt: skip
    b.add("J2", "Connector_Generic:Conn_01x02", {"1": ("+5V", "", "passive"), "2": ("GND", "", "passive")})
    lm723 = ic_facts("LM723", "regulator.linear", [
        pin("12", "V+", "supply"), pin("7", "V-", "ground"), pin("10", "VOUT", "regulated", volts=[5.6, 5.8]),
    ])  # fmt: skip
    entries = entries_of(b, {"U1": lm723})
    floor, unworked = thermal.floors(b.net, entries, {"+12V": (11.4, 12.6)}, {"J2.1": 0.5})
    assert floor == {} and "drives into the base or gate of Q1" in unworked["U1"], unworked
    floor, unworked = thermal.floors(b.net, entries, {"+12V": (11.4, 12.6)}, {"U1.10": 0.0125})
    assert (
        floor["U1"][0] == pytest.approx((12.6 - 5.6) * 0.0125) and "the drive into the base" in floor["U1"][1]
    )
    # The pass transistor's facts take a thermal figure: kind transistor.bjt; with no row it is asked.
    bjt = ratings._facts("bd139.json", {
        "kind": "transistor.bjt", "mpn": "BD139",
        "transistors": [{"emitter": "1", "collector": "2", "base": "3"}], "volts_collector_emitter": 80,
        "source": {"document": "made up", "read": "2026-12-16", "second_reader": "no"},
        "thermal": {"junction_max": 150, "theta_ja": 100, "page": 1},
    })  # fmt: skip
    entries = entries_of(b, {"U1": lm723, "Q1": bjt})
    out = thermal.asked_parts(b.net, entries, held({"+12V": (11.4, 12.6)}), FOOTPRINTS, SYMBOLS)
    assert out["asked"]["Q1"] == "ratings.json states no current through it (parts.Q1.amps)" or out["asked"][
        "Q1"
    ].startswith("no bound is worked for a part of kind transistor.bjt"), out


def test_any_switcher_s_topology_takes_its_efficiency_and_its_floor_is_its_loss_over_it():
    """Third review, findings 4 and 8: the facts refused a `switching` term of any topology but buck, so
    a boost or a buck-boost could never be judged; and its floor (1 - eta) x Pout was eta times the loss
    Pout x (1 / eta - 1)."""
    raw = {**BUCK.data, "switching": {**BUCK.data["switching"], "topology": "buck-boost", "efficiency": 0.8}}
    facts = ratings._facts("bb.json", raw)
    assert facts.data["switching"]["topology"] == "buck-boost"
    with pytest.raises(ratings.Refusal, match="topology: one of buck, boost"):
        ratings._facts("bb.json", {**raw, "switching": {**raw["switching"], "topology": "magic"}})
    board = buck_board()
    entries = entries_of(board, {"U1": facts, "U2": LOGIC})
    floor, _ = thermal.floors(board.net, entries, {"+3V3": (3.2, 3.4)}, {"U2.16": 0.5})
    assert floor["U1"][0] == pytest.approx(1.6 * (1 / 0.8 - 1))


def load_cli() -> types.ModuleType:
    loader = importlib.machinery.SourceFileLoader("workcenter_cli_thermal_power", str(CLI))
    module = types.ModuleType("workcenter_cli_thermal_power")
    module.__file__ = str(CLI)
    sys.modules[module.__name__] = module
    loader.exec_module(module)
    return module


def test_facts_that_cannot_be_read_fail_the_board_and_do_not_pass_it_as_one_with_nothing_asked(tmp_path):
    """A facts file whose `kind` was taken out is refused: which parts the rule asks is not known, and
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
        "thermal: which parts of the board the rule asks is not known, so none is known to be judged: "
        "library/facts: ti-tlv62569.json: kind:"
    )
    assert guide.hint("sim", board["failures"][0])[0].startswith(
        "Correct the facts or the schematic the line names"
    )


def test_dnp_on_the_schematic_alone_and_a_schematic_that_cannot_be_read_fail_plain(tmp_path, monkeypatch):
    """Third review, findings 14 and 16: a schematic kicad-cli refuses (2 parts called C1) left the rule
    a warning, and plain gates GREEN; a part the schematic marks DNP and the board places was left out."""
    cli = load_cli()
    project = tmp_path / "board"
    project.mkdir()
    (project / "node.kicad_sch").write_text("(kicad_sch)", encoding="utf-8")
    (project / "node.kicad_pcb").write_text(
        '(kicad_pcb\n\t(footprint "Package_TO_SOT_SMD:SOT-23-5"\n\t\t(property "Reference" "U1")\n'
        "\t\t(attr smd)\n\t)\n"
        '\t(footprint "Device:R"\n\t\t(property "Reference" "R5")\n\t\t(attr smd dnp)\n\t)\n)\n',
        encoding="utf-8",
    )
    found = cli.find_project(str(project))
    assert cli.board_dnp(found, ["U1", "R5"]) == [
        "thermal: U1: the schematic marks it not fitted (DNP) and the board places it, so which parts of the "
        "built board the thermal rule asks is not known: update the board from the schematic (its "
        "DNP), or fit the "
        "part on the schematic"
    ]
    assert cli.board_dnp(found, ["R5"]) == []
    monkeypatch.setattr(cli, "KICAD_CLI", sys.executable)

    def refuse(*_):
        raise ValueError("node.kicad_sch: the schematic holds 2 parts with the reference C1")

    monkeypatch.setattr(ratings, "export_netlist", refuse)
    record, unjudged = cli.thermal_board(found, tmp_path / "out", None)
    assert unjudged == [] and record["failures"] == [
        thermal.UNREAD_BOARD.format(why="node.kicad_sch: the schematic holds 2 parts with the reference C1")
    ]


def test_a_0_ohm_link_and_a_switch_off_their_own_footprints_are_covered_by_their_current_lines():
    """A link (a 0 ohm part) on a resistor's footprint is no jumper by its footprint: it is covered when
    ratings holds its current against its rated `amps` (link.current), else asked with ratings' words.
    The step of a part with no facts names the passive's way as well as `thermal`, never `thermal` alone."""
    b = Board()
    b.add("R7", "Device:R", {"1": ("+5V", "", "passive"), "2": ("VOUT", "", "passive")}, "0",
          footprint="Resistor_SMD:R_0603_1608Metric")  # fmt: skip
    tie(b, "+5V", "VOUT")
    link = made_up("link", {"kind": "link", "mpn": "LINK-0603", "amps": 1})
    held_line = [ratings.Finding("hold", "R7", "link.current", "R7 current: 0.5 A on 1 A rated")]
    assert "R7" in rule(b, {"R7": link}, held(findings=held_line))["covered"]
    out = rule(b, {"R7": link}, held(findings=[]))
    assert (
        out["asked"]["R7"]
        == "a link: ratings does not hold its link.current line: ratings wrote no link.current line of it"
    )
    line = thermal.power_line("R7", "", rule(b, {})["asked"]["R7"], None, False)
    assert (
        "a resistor, a capacitor, an inductor, a ferrite, a fuse, a link or a switch on 2 pins is then "
        in line
    )
    # ratings holds a link's current where ratings.json states it.
    project = ratings.Project("nasa-eee-inst-002", None, {}, {"R7": 0.5}, {})
    pack = ratings.read_pack(ROOT / "rules" / "ratings" / "nasa-eee-inst-002.json")
    report = ratings.judge(b.net, {"R7": "LINK-0603"}, [link], project, pack)
    assert [(f.status, f.rule) for f in report.findings if f.part == "R7"] == [("hold", "link.current")], (
        report
    )


# ------------------------------------------------------------------ review 4 of the reverse form


def made_up_regulator(mpn: str, supply: tuple, regulated: tuple, amps: float, extra=()) -> ratings.Facts:
    """A regulator's facts, its figures made up: a supply pin, a ground on pin 1 and a regulated pin."""
    return made_up(mpn, {"kind": "ic", "mpn": mpn, "family": "regulator.linear",
                         "thermal": {"junction_max": 150, "theta_ja": 50, "page": 1}, "pins": [
        pin(supply[0], supply[1], "supply", abs=supply[2], amps=0.008, page=1),
        pin("1", "GND", "ground"),
        pin(regulated[0], regulated[1], "regulated", volts=regulated[2], amps=amps, page=1,
            **{"from": supply[1]}),
        *extra,
    ]})  # fmt: skip


def negative_board() -> Board:
    """A negative regulator from VNEGIN to VNEG, its rails wired out to a header."""
    b = Board()
    b.add("U1", "Regulator_Linear:L7905", {
        "1": ("GND", "GND", "power_in"), "2": ("VNEGIN", "VI", "power_in"), "3": ("VNEG", "VO", "power_out"),
    }, footprint="Package_TO_SOT_THT:TO-220-3_Vertical")  # fmt: skip
    return tie(b, "VNEGIN", "VNEG", "GND")


def test_a_negative_regulator_and_a_dual_supply_are_bounded_by_their_rails_magnitudes():
    """Review 4, the critical finding: the bound added signed volts, so an L7905 from -12.6..-11.4 V to
    -5.2..-4.8 V at 1.5 A showed -0.09 W and passed GREEN, and a part on +/-25 V cancelled its rails. The
    power in is the sum of each pin's volts times its current, the same from the part's lowest pin: the
    regulated pin drops |VI| - |VO| on the input's side, (-4.8) - (-12.6) = 7.8 V, x 1.5 A = 11.7 W; the
    supply pin stands 1.2 V over the lowest, -12.6 V. Figures made up for the test, theta_ja 50 C/W."""
    b = negative_board()
    facts = made_up_regulator("NEG-REG", ("2", "VI", [-35, 0.3]), ("3", "VO", [-5.2, -4.8]), 1.5)
    given = held({"VNEGIN": (-12.6, -11.4), "VNEG": (-5.2, -4.8)}, {"U1.3": 1.5})
    lack = rule(b, {"U1": facts}, given)["asked"]["U1"]
    assert lack.startswith("its bound is over its limit: 85 C (made up for the tests) + 2 x 50 C/W x 11.71 W")
    assert "VI 1.2 V over -12.6 V, its lowest pin's least x 0.008 A + VO 7.8 V x 1.5 A" in lack, lack
    # Its floor is the same drop, |VI| - |VO|, never a drop of 0 that skips the part without a word.
    floor, unworked = thermal.floors(b.net, entries_of(b, {"U1": facts}), given.volts, given.amps)
    assert floor["U1"][0] == pytest.approx(7.8 * 1.5) and unworked == {}, (floor, unworked)
    assert floor["U1"][1].startswith("(-4.8 V on VNEG, its greatest, less -12.6 V on VNEGIN, its least)")
    # Spans that give no drop are named, not dropped.
    same = held({"VNEGIN": (-5.0, -5.0), "VNEG": (-5.0, -5.0)}, {"U1.3": 1.5})
    level = made_up_regulator("NEG-REG", ("2", "VI", [-35, 0.3]), ("3", "VO", [-5.0, -5.0]), 1.5)
    floor, unworked = thermal.floors(b.net, entries_of(b, {"U1": level}), same.volts, same.amps)
    assert floor == {} and unworked["U1"].startswith("its least heat needs a drop from VNEGIN"), unworked
    # A part on +/-25 V with 0.1 A on each rail: 50 V x 0.1 A from V+ alone, never 25 - 24.
    d = Board()
    d.add("U2", "Amplifier_Audio:LM1875", {
        "1": ("IN", "IN", "input"), "3": ("VM", "V-", "power_in"), "5": ("VP", "V+", "power_in"),
        "4": ("OUT", "OUT", "output"),
    }, footprint="Package_TO_SOT_THT:TO-220-5_Vertical")  # fmt: skip
    tie(d, "VP", "VM", "OUT")
    d.add("R1", "Device:R", {"1": ("IN", "", "passive"), "2": ("GND", "", "passive")}, "10k")
    amp = made_up("amp", {"kind": "ic", "mpn": "AMP", "family": "linear",
                          "thermal": {"junction_max": 150, "theta_ja": 73, "page": 1}, "pins": [
        pin("5", "V+", "supply", abs=[-0.3, 60], amps=0.1, page=1),
        pin("3", "V-", "supply", abs=[-60, 0.3], amps=0.1, page=1),
        pin("1", "IN", "input", abs=[-30, 30], page=1),
        pin("4", "OUT", "output", abs=[-30, 30], amps=0.001, swing=["V-", "V+"], page=1),
    ]})  # fmt: skip
    resistor = made_up(
        "r10k", {"kind": "resistor", "mpn": "R10K", "tolerance": 0.01, "watts": 0.1, "volts": 50}
    )
    lack = rule(d, {"U2": amp, "R1": resistor}, held({"VP": (24, 25), "VM": (-25, -24)}))["asked"]["U2"]
    assert "V+ 50 V over -25 V, its lowest pin's least x 0.1 A + V- 1 V over -25 V" in lack, lack


def cell_charger_board() -> Board:
    b = Board()
    b.add("U1", "Battery_Management:MCP73831-2-OT", {
        "4": ("VCC", "VDD", "power_in"), "2": ("GND", "VSS", "power_in"), "3": ("VBATT", "VBAT", "power_out"),
    }, footprint="Package_TO_SOT_SMD:SOT-23-5")  # fmt: skip
    return tie(b, "VCC", "VBATT", "GND")


def test_a_regulated_pin_s_net_must_be_stated_for_the_bound():
    """Review 4: a charger's bound took the drop to its regulated pin's set voltage, 4.168 V, when
    ratings.json stated nothing on the cell's net; from a 3.0 V cell the drop is 2.0 V. The bound now asks
    for the net's span, as the floor does; stated at 3.0 to 4.232 V it works the drop from 3.0 V."""
    b = cell_charger_board()
    facts = made_up("chg", {"kind": "ic", "mpn": "CHG", "family": "linear",
                            "thermal": {"junction_max": 150, "theta_ja": 76, "page": 1}, "pins": [
        pin("4", "VDD", "supply", abs=[-0.3, 7], amps=0.0015, page=1), pin("2", "VSS", "ground"),
        pin("3", "VBAT", "regulated", volts=[4.168, 4.232], amps=0.25, page=1, **{"from": "VDD"}),
    ]})  # fmt: skip
    lack = rule(b, {"U1": facts}, held({"VCC": (4.75, 5.0)}, ambient=25))["asked"]["U1"]
    assert lack.startswith("ratings.json states no volts on VBATT, the net its regulated pin VBAT drives"), (
        lack
    )
    out = rule(b, {"U1": facts}, held({"VCC": (4.75, 5.0), "VBATT": (3.0, 4.232)}, ambient=25))
    assert out["bounded"]["U1"]["watts"] == pytest.approx(5.0 * 0.0015 + 2.0 * 0.25), out


def sink_board(outside: str) -> Board:
    b = Board()
    b.add("U1", "Driver_LED:SINK", {
        "1": ("VCC", "V+", "power_in"), "2": ("GND", "GND", "power_in"), "4": ("LEDK", "OUT", "input"),
    }, footprint="Package_TO_SOT_SMD:SOT-23-5")  # fmt: skip
    b.add("J2", "Connector_Generic:Conn_01x03", {
        "1": ("VCC", "", "passive"), "2": ("LEDK", "", "passive"), "3": ("GND", "", "passive"),
    }, footprint="Connector_PinHeader_2.54mm:PinHeader_1x03_P2.54mm_Vertical")  # fmt: skip
    return b


def test_a_current_that_enters_an_input_pin_from_its_net_is_counted_or_the_part_is_not_bounded():
    """Review 4: a sink pin typed `input` by its datasheet took 1 A from an LED string behind a header,
    and the bound counted 0. What the input's net can bring is counted: a connector's pin with a load
    outside brings the amps ratings.json states for it, else the bound names that step; a part on the net
    nothing bounds (no facts, a diode) leaves no bound; a resistor brings its far net's volts over its least
    ohms; a pin tied to a rail (a connector's source, another IC's supply) takes its own input current.
    Figures made up for the test."""
    facts = made_up("sink", {"kind": "ic", "mpn": "SINK", "family": "linear",
                             "thermal": {"junction_max": 150, "theta_ja": 40, "page": 1}, "pins": [
        pin("1", "V+", "supply", abs=[-0.3, 5.5], amps=0.01, page=1), pin("2", "GND", "ground"),
        pin("4", "OUT", "input", abs=[-0.3, 30], page=1),
    ]})  # fmt: skip
    header = made_up("j2", {"kind": "connector", "symbol": "Connector_Generic:Conn_01x03", "pins": [
        {"numbers": ["1", "3"], "outside": "source"}, {"numbers": ["2"], "outside": "load"}]})  # fmt: skip
    b = sink_board("load")
    given = held({"VCC": (4.75, 5.25)}, ambient=50)
    lack = rule(b, {"U1": facts, "J2": header}, given)["asked"]["U1"]
    assert lack.endswith("state J2.2's amps in ratings.json"), lack
    out = rule(b, {"U1": facts, "J2": header}, held({"VCC": (4.75, 5.25)}, {"J2.2": 1.0}, ambient=50))
    assert out["asked"]["U1"].startswith("its bound is over its limit"), out
    assert "OUT 5.25 V x 1 A (1 A from J2.2, a load outside)" in out["asked"]["U1"]
    assert rule(b, {"U1": facts}, given)["asked"]["U1"].startswith(
        "no bound is worked: its input pin OUT stands on LEDK with J2 pin 2 (no facts)"
    )
    # Tied to the header's source pin, the pin is on a rail and takes its own input current.
    b.net.parts["U1"].pins["4"] = "VCC"
    b.net.nets["LEDK"] = [n for n in b.net.nets["LEDK"] if n.ref != "U1"]
    b.net.nets["VCC"].append(ratings.Node("U1", "4", "OUT", "input", False))
    assert "U1" in rule(b, {"U1": facts, "J2": header}, given)["bounded"]


def test_a_clamp_is_bounded_under_its_standoff_only_where_ratings_holds_its_standoff():
    """Review 4: a 5.1 V zener fed from 12 V through 68 ohm, its diode.standoff line failed by ratings,
    was bounded at its standoff times its reverse current and passed. The clamp's bound now stands only
    on a held diode.standoff line. Figures made up for the test."""
    b = Board()
    b.add("D2", "Device:D_Zener", {"1": ("VZ", "K", "passive"), "2": ("GND", "A", "passive")},
          footprint="Diode_SMD:D_SMA")  # fmt: skip
    tie(b, "VZ", "GND")
    zener = made_up("zener", {"kind": "diode.clamp", "mpn": "Z", "diodes": [{"anode": "2", "cathode": "1"}],
                              "volts_standoff": 5.4,
                              "amps_reverse": {"amps": 1e-6, "volts": 5.4, "celsius": 150, "page": 1},
                              "thermal": {"junction_max": 150, "theta_ja": 100, "page": 1}})  # fmt: skip
    failed = [
        ratings.Finding("fail", "D2", "diode.standoff", "D2: 12 V can stand across it, it stands off 5.4 V")
    ]
    lack = rule(b, {"D2": zener}, held(findings=failed))["asked"]["D2"]
    assert lack.startswith("ratings does not hold its diode.standoff line (fail: D2: 12 V can stand"), lack
    assert "D2" in rule(b, {"D2": zener}, held(findings=[]))["asked"]
    holds = [ratings.Finding("hold", "D2", "diode.standoff", "D2: 5 V can stand across it")]
    assert "D2" in rule(b, {"D2": zener}, held(findings=holds))["bounded"]


def test_a_part_no_datasheet_figure_holds_is_accepted_only_by_the_owner_under_its_own_number():
    """Review 4: a part whose datasheet gives no junction_max or theta_ja (BQ29700, ESP32-C3 modules), a
    4-pad shunt and a relay could never pass, and the step asked for another kind. The step names the
    owner's `accepted` entry of sim/thermal.json; an entry under the part's own number holds it to nothing
    and prints its line; one under another number, or for a part the rule does not ask, fails."""
    b = Board()
    b.add("R1", "Device:R_Shunt", {"1": ("VIN", "1", "passive"), "2": ("SP", "2", "passive"),
                                   "3": ("SN", "3", "passive"), "4": ("VLOAD", "4", "passive")}, "5m",
          footprint="Resistor_SMD:R_Shunt_Vishay_WSK2512_6332Metric_T1.19mm")  # fmt: skip
    b.add("K1", "Relay:G5V-1", {"1": ("+5V", "1", "passive"), "10": ("COIL", "10", "passive"),
                                "5": ("COM", "5", "passive"), "2": ("NO", "2", "passive")},
          footprint="Relay_THT:Relay_SPDT_Omron_G5V-1")  # fmt: skip
    tie(b, "VIN", "SP", "SN", "VLOAD", "+5V", "COIL", "COM", "NO")
    shunt = made_up("shunt", {"kind": "resistor", "mpn": "WSK", "tolerance": 0.01, "watts": 1, "volts": 10})
    relay = made_up("relay", {"kind": "switch", "mpn": "G5V-1-DC5", "amps": 1, "volts": 30})
    facts = {"R1": shunt, "K1": relay}
    out = rule(b, facts)
    assert sorted(out["asked"]) == ["K1", "R1"], out
    for ref, number in (("R1", "WSK"), ("K1", "G5V-1-DC5")):
        line = thermal.power_line(ref, number, out["asked"][ref], facts[ref], False)
        assert "the owner may accept it in sim/thermal.json `accepted`" in line, line
        assert "an ic, a transistor or a diode" not in line, line
    entries = entries_of(b, facts)
    word = {"reason": "I^2 x R at 2 A is 20 mW on 1 W (page 1)", "by": "the owner"}
    board = thermal.asked(entries, None, power=out["asked"], accepted={"R1": {"mpn": "WSK", **word}})
    assert not any(f.startswith("thermal: R1 ") for f in board["failures"]), board["failures"]
    assert any(f.startswith("thermal: K1 (") for f in board["failures"])
    assert board["accepted"]["R1"].startswith("thermal R1 (WSK): accepted by the owner and held to nothing")
    assert "1 accepted by the owner: R1" in board["line"]
    assert board["accepted"]["R1"] in thermal.lines({"thermal": {"board": board}})
    wrong = thermal.asked(entries, None, power=out["asked"], accepted={"R1": {"mpn": "OTHER", **word}})
    assert (
        "thermal: R1: sim/thermal.json accepts it, and the board's part is WSK, and the entry names OTHER: "
        "take the entry out" in wrong["failures"]
    )
    assert guide.hint("sim", wrong["failures"][-1])[0].startswith("Take the `accepted` entry out")
    stray = thermal.asked(entries, None, power=out["asked"], accepted={"J99": {"mpn": "X", **word}})
    assert any(f.startswith("thermal: J99: sim/thermal.json accepts it, and the rule does not leave it asked")
               for f in stray["failures"])  # fmt: skip


def test_the_plan_reads_accepted_entries_and_refuses_one_without_its_reason(tmp_path):
    sim = tmp_path / "sim"
    sim.mkdir()
    entry = {"mpn": "WSK", "reason": "20 mW on 1 W", "by": "the owner"}
    (sim / "thermal.json").write_text(json.dumps({"pack": "p", "accepted": {"R1": entry}}), encoding="utf-8")
    plan, problems = thermal.read_plan(sim, ["ldo"])
    assert problems == [] and plan.parts == {} and plan.accepted == {"R1": entry}
    assert thermal.read_accepted(sim) == ({"R1": entry}, [])
    (sim / "thermal.json").write_text(
        json.dumps({"pack": "p", "accepted": {"R1": {"mpn": "WSK", "by": "x"}}}), encoding="utf-8"
    )
    assert thermal.read_accepted(sim)[1][0].startswith("thermal.json: accepted: R1: `reason` is missing")


def test_a_switched_or_feedback_pin_s_step_names_ratings_json_only_where_ratings_takes_its_load():
    """Review 4: the line told the designer to state a switched pin's load in ratings.json, which ratings
    refused. ratings now takes a switched pin's load; a feedback pin's it does not, and its line asks for
    the facts' current alone."""
    assert "switched" in ratings.LOAD_ROLES and "feedback" not in ratings.LOAD_ROLES
    b = Board()
    b.add("U1", "Regulator_Switching:X", {"1": ("VIN", "VIN", "power_in"), "2": ("GND", "GND", "power_in"),
                                          "3": ("SW", "SW", "output"), "4": ("FB", "FB", "input")},
          footprint="Package_TO_SOT_SMD:SOT-23-5")  # fmt: skip
    tie(b, "VIN", "SW", "FB")
    base = [pin("1", "VIN", "supply", abs=[-0.3, 6], amps=0.001, page=1), pin("2", "GND", "ground")]
    more = {"switched": {"swing": ["GND", "VIN"]}, "feedback": {"volts": [0.79, 0.81]}}
    steps = {"switched": ": state the pin's load in ratings.json",
             "feedback": ": write the datasheet's greatest current of the pin, with its page"}  # fmt: skip
    for role, step in steps.items():
        facts = made_up(
            "sw",
            {
                "kind": "ic",
                "mpn": "SW",
                "family": "linear",
                "thermal": {"junction_max": 150, "theta_ja": 100, "page": 1},
                "pins": [*base, pin("3", "P", role, abs=[-0.3, 6], page=1, **more[role])],
            },
        )
        lack = rule(b, {"U1": facts}, held({"VIN": (4, 5)}))["asked"]["U1"]
        assert lack.endswith(step), lack
        assert ("ratings.json states none" in lack) == (role == "switched")


def test_a_bound_over_its_limit_names_what_it_took_from_the_facts_limits():
    """Review 4: a buffer bounded on its supply pin's absolute limit and its output's facts current went
    over its limit, and the line offered only a deck; stating the rail and the load in ratings.json bounds
    it. The line names both, and the step offers them first."""
    b = Board()
    b.add("U2", "Buffer:X", {"1": ("+3V3", "VCC", "power_in"), "2": ("GND", "GND", "power_in"),
                             "4": ("Y", "Y", "output")}, footprint="Package_TO_SOT_SMD:SOT-23-5")  # fmt: skip
    tie(b, "+3V3", "Y")
    facts = made_up("buf", {"kind": "ic", "mpn": "BUF", "family": "linear",
                            "thermal": {"junction_max": 150, "theta_ja": 320, "page": 1}, "pins": [
        pin("1", "VCC", "supply", abs=[-0.5, 6.5], amps=1e-5, page=1), pin("2", "GND", "ground"),
        pin("4", "Y", "output", abs=[-0.5, 6.5], amps=0.05, swing=["GND", "VCC"], page=1),
    ]})  # fmt: skip
    lack = rule(b, {"U2": facts}, held(ambient=60))["asked"]["U2"]
    assert lack.endswith("; it took +3V3's volts, U2.4's load from the facts' limits: state them in "
                         "ratings.json to narrow the bound"), lack  # fmt: skip
    line = thermal.power_line("U2", "BUF", lack, facts, False)
    assert "state what the bound took in ratings.json, or print its power from a deck" in line
    out = rule(b, {"U2": facts}, held({"+3V3": (3.25, 3.35)}, {"U2.4": 0.00136}, ambient=60))
    assert "U2" in out["bounded"], out


def test_a_footprint_the_board_places_off_the_schematic_with_pads_on_2_nets_fails(tmp_path):
    """Review 4: R9 marked `board_only` across VCC and GND was placed by the assembler and seen by neither
    the thermal rule nor ratings. A footprint not DNP, with pads on 2 nets or more, that the netlist does
    not carry fails; a logo with no pads on nets, a footprint marked DNP and one the netlist carries do
    not."""
    cli = load_cli()
    project = tmp_path / "board"
    project.mkdir()
    (project / "node.kicad_sch").write_text("(kicad_sch)", encoding="utf-8")

    def footprint(ref: str, attr: str, nets: tuple[str, ...]) -> str:
        pads = "".join(f'\t\t(pad "{i}" smd rect (net {i} "{n}"))\n' for i, n in enumerate(nets, 1))
        return f'\t(footprint "R"\n\t\t(property "Reference" "{ref}")\n\t\t(attr {attr})\n{pads}\t)\n'

    (project / "node.kicad_pcb").write_text(
        '(kicad_pcb\n\t(layers\n\t\t(0 "F.Cu" signal)\n\t\t(2 "B.Cu" signal)\n\t)\n'
        + footprint("R9", "smd board_only", ("VCC", "GND"))
        + footprint("R8", "smd", ("VCC", "GND"))
        + footprint("R7", "smd board_only dnp", ("VCC", "GND"))
        + footprint("G1", "board_only", ())
        + footprint("R1", "smd", ("VCC", "OUT"))
        + ")\n",
        encoding="utf-8",
    )
    found = cli.find_project(str(project))
    net = ratings.Netlist({"R1": ratings.Part("R1", "10k", "", "Device:R", True)}, {})
    lines = cli.board_only(found, net)
    assert [line.split(":")[1].strip() for line in lines] == ["R8", "R9"], lines
    assert lines[1].startswith("thermal: R9: the board places it with pads on 2 nets (GND, VCC), and the "
                               "schematic's netlist does not carry it")  # fmt: skip
    assert cli.board_inner(found) == 0
    assert guide.hint("sim", lines[1])[0].startswith("Put the footprint on the schematic")


def test_a_digital_ic_s_core_regulator_is_worked_as_a_linear_regulator_not_as_a_charger():
    """A designer's report: an RP2040's VREG_VOUT (role regulated, amps 0.1, figures made up here) was
    taken as a charger's BAT pin: the line asked for a "charge current" and the span of "the cell" on
    +1V1. A digital IC's regulated pin is its own core regulator: its least heat is the drop from its
    supply to the volts its facts give, at the current ratings.json states on that pin."""
    b, facts = charger_board(
        {"name": "VREG_VOUT", "role": "regulated", "volts": [1.05, 1.15], "amps": 0.1, "from": "VBUS"}
    )
    core = ratings.Facts(facts.where, facts.kind, {**facts.data, "family": "digital"})
    entries = entries_of(b, {"U3": core})
    floor, unworked = thermal.floors(b.net, entries, {"VCHG": (3.0, 3.6)}, {})
    assert floor == {} and "charge" not in unworked["U3"] and "cell" not in unworked["U3"], unworked
    floor, unworked = thermal.floors(b.net, entries, {"VCHG": (3.0, 3.6)}, {"U3.10": 0.05})
    assert floor["U3"][0] == pytest.approx((3.6 - 1.05) * 0.05) and unworked == {}, (floor, unworked)


def test_a_forward_voltage_at_2_currents_serves_the_floor_and_the_bound_each_from_its_own_row():
    """A designer's report: a rectifier's 1 forward voltage (its greatest at 3 A, its rated current) left
    the least-heat floor at 0.2232 A not judged, and a figure at a lower current would have left (b)'s
    bound unworked. `volts_forward` takes a list of the datasheet's rows: the floor reads the row at the
    greatest current no greater than the stated one, which may be a typical value read off the forward
    curve (a worst-case deck stands above it), and the bound the row at the least current no less, of
    the greatest values alone. Every figure here is made up."""
    rows = [
        {"volts": 0.5, "amps": 3, "page": 2},
        {"volts": 0.36, "amps": 0.2, "page": 3, "typical": True},
    ]
    rect = ratings._facts("d.json", {
        "kind": "diode.rectifier", "mpn": "SS34", "diodes": [{"anode": "2", "cathode": "1"}],
        "volts_reverse": 40, "volts_forward": rows,
        "source": {"document": "made up", "read": "2026-12-16", "second_reader": "no"},
    })  # fmt: skip
    b = Board()
    b.add("J1", "Connector_Generic:Conn_01x02", {"1": ("VIN", "", "passive"), "2": ("GND", "", "passive")})
    b.add("D1", "Diode:SS34", {"1": ("+5V", "K", "passive"), "2": ("VIN", "A", "passive")})
    floor, unworked = thermal.floors(b.net, entries_of(b, {"D1": rect}), {}, {"D1": 0.2232})
    assert unworked == {} and floor["D1"][0] == pytest.approx(0.2232 * 0.36), (floor, unworked)
    assert "its typical forward voltage at 0.2 A" in floor["D1"][1], floor["D1"][1]
    floor, unworked = thermal.floors(b.net, entries_of(b, {"D1": rect}), {}, {"D1": 0.1})
    assert floor == {} and "write `volts_forward` at a current no greater" in unworked["D1"]
    for bad, said in (
        ([], "volts_forward: 1 row or a list of rows is asked"),
        (
            [{"volts": 0.36, "amps": 0.2, "page": 3, "typical": "yes"}],
            "volts_forward 1: typical: true or false",
        ),
    ):
        with pytest.raises(ratings.Refusal, match=re.escape(said)):
            ratings._facts("d.json", {**rect.data, "volts_forward": bad})


def test_a_switcher_s_floor_counts_no_current_a_source_pin_beyond_its_output_gives():
    """A designer's report: a charger's floor counted J9.1's 2.6 A, the cell's discharge into the system
    stated for the connector's contact check, as a load its output gives: 24.55 W where the charger can
    draw about 8 W. A connector's pin whose facts say a source stands behind it feeds the net; what
    ratings.json states through it is no load of the regulator."""
    board = buck_board()
    board.add(
        "J9", "Connector_Generic:Conn_01x02", {"1": ("+3V3", "", "passive"), "2": ("GND", "", "passive")}
    )
    cell = ratings.Facts("cell.json", "connector", {
        "mpn": "CELL-1",
        "pins": [{"numbers": ["1"], "outside": "source"}, {"numbers": ["2"], "outside": "nothing"}],
    })  # fmt: skip
    term = {**BUCK.data["switching"], "efficiency": 0.9}
    entries = entries_of(board, {"U1": BUCK, "U2": LOGIC, "J9": cell})
    entries["U1"] = ("TLV62569DBVR", ratings.Facts(BUCK.where, BUCK.kind, {**BUCK.data, "switching": term}))
    floor, unworked = thermal.floors(board.net, entries, {"+3V3": (3.2, 3.4)}, {"U2.16": 0.5, "J9.1": 2.6})
    assert floor["U1"][0] == pytest.approx(3.2 * 0.5 * (1 / 0.9 - 1)) and unworked == {}, (floor, unworked)


def test_a_rectifier_whose_cathode_stands_on_the_rail_passes_no_load_of_the_rail_back():
    """A designer's report: a regulator's loads counted a current stated through a rectifier D3 whose
    cathode stands on its output, and another rail's loads past it: an OR-ing diode feeds the rail, and
    no current of the rail leaves through it. A rectifier passes a load from its anode to its cathode
    only; its stated current, and what stands past it, count on the rail at its anode."""
    board = buck_board()
    board.add("D3", "Diode:X", {"1": ("+3V3", "K", "passive"), "2": ("VBAT", "A", "passive")})
    board.add(
        "J3", "Connector_Generic:Conn_01x02", {"1": ("VBAT", "", "passive"), "2": ("GND", "", "passive")}
    )
    rect = ratings._facts("d.json", {
        "kind": "diode.rectifier", "mpn": "D-1", "diodes": [{"anode": "2", "cathode": "1"}],
        "volts_reverse": 40,
        "source": {"document": "made up", "read": "2026-12-20", "second_reader": "no"},
    })  # fmt: skip
    entries = entries_of(board, {"U1": BUCK, "U2": LOGIC, "D3": rect})
    loads = thermal._load_on(board.net, entries, "U1", "+3V3", {"U2.16": 0.5, "D3": 0.7, "J3.1": 0.7})
    assert loads == [("+3V3", 0.5)], loads
    turned = ratings._facts("d.json", {**rect.data, "diodes": [{"anode": "1", "cathode": "2"}]})
    entries["D3"] = ("D-1", turned)
    loads = thermal._load_on(board.net, entries, "U1", "+3V3", {"U2.16": 0.5, "J3.1": 0.7})
    assert sorted(loads) == [("+3V3", 0.5), ("VBAT", 0.7)], loads


def test_an_adjustable_regulator_s_floor_takes_its_output_from_the_span_ratings_json_states_on_it():
    """A designer's report (an example's TLV759P): an adjustable LDO's output pin is written with `set_by`
    its feedback pin, as the ratings skill asks, and no `volts`, so its floor could not be worked and the
    SIM gate left it not judged. The output stands where the divider sets it, which ratings.json states on
    the rail: the floor takes that span's least, and asks for it when it is not stated."""
    b = Board()
    b.add("U1", "Regulator_Linear:TLV75901PDRV", {
        "6": ("+5V", "IN", "power_in"), "3": ("GND", "GND", "power_in"), "1": ("+3V3", "OUT", "power_out"),
        "2": ("FB", "FB", "input"),
    })  # fmt: skip
    b.add("J2", "Connector_Generic:Conn_01x02", {"1": ("+3V3", "", "passive"), "2": ("GND", "", "passive")})
    adjustable = ic_facts("TLV75901", "regulator.linear", [
        pin("6", "IN", "supply"), pin("3", "GND", "ground"), pin("1", "OUT", "regulated", set_by="FB"),
        pin("2", "FB", "feedback", volts=[0.54175, 0.55825]),
    ])  # fmt: skip
    entries = entries_of(b, {"U1": adjustable})
    floor, unworked = thermal.floors(b.net, entries, {"+5V": (4.75, 5.25)}, {"U1.1": 0.2})
    assert floor == {} and "set by the divider on its pin FB" in unworked["U1"], unworked
    floor, unworked = thermal.floors(b.net, entries, {"+5V": (4.75, 5.25), "+3V3": (3.2, 3.4)}, {"U1.1": 0.2})
    assert unworked == {} and floor["U1"][0] == pytest.approx((5.25 - 3.2) * 0.2), (floor, unworked)
    assert "the least ratings.json states on +3V3, where the divider on its pin FB sets it" in floor["U1"][1]


def test_a_regulator_s_floor_reads_an_input_ratings_holds_by_the_upstream_regulator_s_facts():
    """A designer's report: a linear regulator fed by a buck asked for its input's volts in ratings.json,
    and ratings took the stated net as a second source of the buck's rail (its inductor not judged). The
    floor reads an input ratings.json does not state where ratings holds it (`spans`, its report's
    `held`: the buck's output by its facts); a span ratings.json states wins."""
    b = Board()
    b.add("U1", "Regulator_Linear:TLV75533PDBV", {
        "1": ("+5V", "IN", "power_in"), "2": ("GND", "GND", "power_in"), "5": ("+3V3", "OUT", "power_out"),
    })  # fmt: skip
    b.add("J2", "Connector_Generic:Conn_01x02", {"1": ("+3V3", "", "passive"), "2": ("GND", "", "passive")})
    entries = entries_of(b, {"U1": LDO})
    floor, unworked = thermal.floors(b.net, entries, {}, {"J2.1": 0.1})
    assert floor == {} and "states no volts on +5V" in unworked["U1"], unworked
    floor, unworked = thermal.floors(b.net, entries, {}, {"J2.1": 0.1}, None, {"+5V": (4.75, 5.25)})
    assert unworked == {} and floor["U1"][0] == pytest.approx((5.25 - 3.2505) * 0.1), (floor, unworked)
    floor, _ = thermal.floors(b.net, entries, {"+5V": (4.5, 5.5)}, {"J2.1": 0.1}, None, {"+5V": (4.75, 5.25)})
    assert floor["U1"][0] == pytest.approx((5.5 - 3.2505) * 0.1)
