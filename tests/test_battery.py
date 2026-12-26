"""battery-safety (tools/battery.py): every cell held to its hardware protection, charger and polarity.

The netlists here are written by hand, 1 line a part, so that each way of getting a cell wrong is 1 change
to a board that holds. The fixtures tests/boards/*-battery* run the check through KiCad and `workcenter erc`.
"""

from __future__ import annotations

import copy
import importlib.util
import json
import re
import shutil
import subprocess
import sys
from pathlib import Path
from xml.sax.saxutils import quoteattr

import pytest
from conftest import engine

ROOT = Path(__file__).resolve().parents[1]
BOARDS = ROOT / "tests" / "boards"
CLI = ROOT / "tools" / "workcenter"
sys.path.insert(0, str(ROOT / "tools"))

import battery  # noqa: E402
import guide  # noqa: E402
import kicadgen  # noqa: E402
import ratings  # noqa: E402

needs_kicad = engine(
    pytest.mark.skipif(shutil.which("kicad-cli") is None, reason="kicad-cli is not installed")
)
needs_libs = pytest.mark.skipif(
    not (kicadgen.SYMBOL_DIR / "Device.kicad_sym").is_file(),
    reason="KiCad symbol libraries are not installed",
)
CITES = {
    "ti-slusbu9": "section 4, page 3; section 9.2, figure 9-1, page 19",
    "ti-slva139": "figure 3, page 2",
}

SOURCE = {
    "document": "no datasheet: a cell made up for this test",
    "read": "2026-12-24",
    "second_reader": "no",
}
CELL = {
    "volts": [2.5, 4.3],
    "charge_volts": 4.25,
    "charge_amps": 0.5,
    "thermistor": "asked",
    "source": SOURCE,
}
STATED = {"cells": {"J1": CELL}, "outputs": {"J3": "the load"}}
JST = "Connector_JST:JST_PH_B3B-PH-K_1x03_P2.00mm_Vertical"
HEADER = "Connector_PinHeader_2.54mm:PinHeader_1x02_P2.54mm_Vertical"
KIND = {
    "OUT": "power_out",
    "VIN": "power_in",
    "VSS": "power_in",
    "GND": "power_in",
    "VDD": "power_in",
    "DOUT": "output",
    "COUT": "output",
    "BAT": "input",
    "V-": "input",
    "TS": "input",
    "ISET": "input",
    "IO": "bidirectional",
    "VO": "power_out",
    "SW": "passive",
}


def fet(gate: str, drain: str, source: str, sort: str = "N") -> tuple:
    return ("M", "Transistor_FET:X", "", {"G": gate, "D": drain, "S": source}, f"{sort}-Channel MOSFET")


def res(value: str, a: str, b: str) -> tuple:
    return (value, "Device:R", "", {"1": a, "2": b})


def diode(anode: str, cathode: str) -> tuple:
    return ("D", "Device:D_Schottky", "", {"A": anode, "K": cathode})


def good() -> dict:
    """SLUSBU9I figure 9-1 (page 19) behind a BQ21040: each part as (value, symbol, footprint, {pin name:
    net}, the library's words). A pin's name is its number too."""
    return {
        "J1": ("LIPO CELL", "Connector_Generic:Conn_01x03", JST, {"1": "CELL+", "2": "NTC", "3": "CELL-"}),
        "J2": ("5V IN", "Connector_Generic:Conn_01x02", HEADER, {"1": "+5V", "2": "GND"}),
        "J3": ("LOAD", "Connector_Generic:Conn_01x02", HEADER, {"1": "CELL+", "2": "GND"}),
        "U1": (
            "BQ21040",
            "Battery_Management:BQ21040DBV",
            "",
            {"TS": "NTC", "OUT": "CELL+", "ISET": "ISET", "GND": "GND", "VIN": "+5V"},
            "battery charger",
        ),
        "R1": res("2.2k", "ISET", "GND"),
        "U2": (
            "BQ29700",
            "Battery_Management:BQ297xy",
            "",
            {"COUT": "COUT", "DOUT": "DOUT", "VSS": "CELL-", "BAT": "PBAT", "V-": "PSNS"},
            "protection Li-Ion",
        ),
        "R4": res("330", "CELL+", "PBAT"),
        "R5": res("2.2k", "PSNS", "GND"),
        "C3": ("100n", "Device:C", "", {"1": "PBAT", "2": "CELL-"}),
        "Q1": fet("DOUT", "MID", "CELL-"),
        "Q2": fet("COUT", "MID", "GND"),
    }


def xml(parts: dict, dnp: tuple = (), unbought: tuple = ()) -> str:
    comps, nets = [], {}
    for ref, (value, symbol, footprint, pins, *words) in parts.items():
        lib, _, name = symbol.partition(":")
        flags = ('<property name="dnp"/>' if ref in dnp else "") + (
            '<property name="exclude_from_bom"/>' if ref in unbought else ""
        )
        comps.append(
            f"<comp ref={quoteattr(ref)}><value>{value}</value><footprint>{footprint}</footprint>"
            f"<libsource lib={quoteattr(lib)} part={quoteattr(name)} "
            f"description={quoteattr(''.join(words))}/>{flags}</comp>"
        )
        for pin, net in pins.items():
            nets.setdefault(net, []).append((ref, pin))
    lines = []
    for net, nodes in nets.items():
        named = "".join(
            f"<node ref={quoteattr(r)} pin={quoteattr(p)} pinfunction={quoteattr(f'{p}_{p}')} "
            f"pintype={quoteattr(KIND.get(p, 'passive'))}/>"
            for r, p in nodes
        )
        lines.append(f"<net name={quoteattr(net)}>{named}</net>")
    return f"<export><components>{''.join(comps)}</components><nets>{''.join(lines)}</nets></export>"


def judged(parts: dict, stated: dict | None = None, tmp: Path | None = None, **flags) -> tuple[list, list]:
    """(the fail lines, the not judged lines) of a netlist; the check's part of power.json goes through
    its own reader."""
    text = xml(parts, **flags)
    whole = {"cells": {}, "not_cells": {}, "protectors": {}, "chargers": {}, "outputs": {}}
    if stated is not None:
        path = tmp / "power.json"
        path.write_text(json.dumps({"battery-safety": stated}), encoding="utf-8")
        whole = battery.read_stated(path)
    _, found = battery.judge(ratings.read_netlist(text), battery.library_words(text), {}, whole)
    return [f.text for f in found if f.kind == "fail"], [f.text for f in found if f.kind != "fail"]


def test_the_board_of_the_datasheets_figure_holds(tmp_path):
    assert judged(good(), STATED, tmp_path) == ([], [])


def test_with_nothing_stated_the_circuit_is_judged_and_the_limits_are_not(tmp_path):
    fails, left = judged(good())
    assert fails == []
    assert [re.search(r"`(\w+)`", line)[1] for line in left if re.search(r"`(\w+)`", line)][:3] == [
        "volts",
        "charge_volts",
        "charge_amps",
    ]


# ---- each way of getting it wrong: 1 change, and the 1 line it makes


def without(*refs: str):
    return lambda p: [p.pop(r) for r in refs]


def put(**parts):
    return lambda p: p.update(parts)


def low_ground(p: dict) -> None:
    without("U2", "R4", "R5", "C3", "Q1", "Q2")(p)
    p["J1"][3]["3"] = "GND"


WRONG = {
    "no protector": (low_ground, r"J1 pin 1 \(CELL\+\): the cell has no hardware against overcharge"),
    "a resistor round the FETs": (
        put(R9=res("0", "CELL-", "GND")),
        r"still reaches J\d pin 2 on GND through R9",
    ),
    "a jumper round the FETs": (
        put(X9=("JP", "Jumper:SolderJumper_2_Bridged", "", {"1": "CELL-", "2": "GND"})),
        r"through X9",
    ),
    "DOUT drives nothing": (
        put(Q1=fet("OTHER", "MID", "CELL-")),
        r"discharge output on DOUT drives no transistor",
    ),
    "COUT drives nothing": (
        put(Q2=fet("OTHER", "MID", "GND")),
        r"charge output on COUT drives no transistor",
    ),
    "1 FET for both": (
        lambda p: (without("Q2")(p), p.update(Q1=fet("DOUT", "GND", "CELL-"))),
        r"charge output on COUT drives no",
    ),
    "the discharge FET's body diode": (
        put(Q1=fet("DOUT", "CELL-", "MID")),
        r"Q1, the discharge .* changed over",
    ),
    "the charge FET's body diode": (put(Q2=fet("COUT", "GND", "MID")), r"Q2, the charge .* changed over"),
    "the microcontroller on the gate": (
        put(U9=("MCU", "MCU:X", "", {"IO": "DOUT", "VDD": "CELL+", "GND": "GND"})),
        r"U9 pin IO is on DOUT",
    ),
    "a pull-up on the gate": (
        put(R8=res("10k", "DOUT", "CELL+")),
        r"a resistor joins the gate .* holds it on",
    ),
    "VSS on the board's ground": (
        lambda p: p["U2"][3].update(VSS="GND"),
        r"its VSS is on GND, which is not the cell's own minus",
    ),
    "BAT off the cell": (
        without("R4"),
        r"its supply pin is on PBAT, which does not come from the cell's plus",
    ),
    "V- on the cell's side": (
        put(R5=res("2.2k", "PSNS", "CELL-")),
        r"its sense pin is on PSNS, the cell's side of the transistors",
    ),
    "a load on the cell's side": (
        put(U9=("LED", "Driver:X", "", {"VDD": "CELL+", "GND": "CELL-", "IO": "X"})),
        r"still reaches U9 pin GND",
    ),
    "a pin header": (
        lambda p: p.update(J1=(*p["J1"][:2], HEADER, p["J1"][3])),
        r"J1 .*wrong way round reaches the board",
    ),
    "a diode from the supply": (
        put(D1=diode("+5V", "CELL+")),
        r"J2 pin 1 \(a supply's connector\) .* through D1",
    ),
    "a resistor from the supply": (
        put(R7=res("100", "+5V", "CELL+")),
        r"J2 pin 1 .* feeds the cell on J1 through R7",
    ),
    "a regulator on the cell": (
        put(U5=("LDO", "Regulator_Linear:X", "", {"VIN": "+5V", "GND": "GND", "VO": "CELL+"})),
        r"U5 pin VO \(LDO's output VO\) on CELL\+ feeds the cell on J1 directly",
    ),
    "a P-FET whose body diode charges": (
        put(Q5=fet("GND", "+5V", "CELL+", "P")),
        r"J2 pin 1 .* feeds the cell on J1 through Q5",
    ),
    "a load switch firmware opens to the supply": (
        put(
            Q5=fet("EN", "CELL+", "+5V", "P"),
            U9=("MCU", "MCU:X", "", {"IO": "EN", "VDD": "+5V", "GND": "GND", "2": "N2"}),
        ),
        r"through Q5",
    ),
    "too much charge current": (
        put(R1=res("1k", "ISET", "GND")),
        r"U1 \(BQ21040\) gives up to 0\.59 A .* takes 0\.5 A",
    ),
    "a 4.35 V charger": (
        put(
            U1=(
                "MCP73831",
                "Battery_Management:MCP73831-3-OT",
                "",
                {"VBAT": "CELL+", "VSS": "GND", "VDD": "+5V", "PROG": "ISET", "STAT": "S"},
                "battery charger",
            )
        ),
        r"gives up to 4\.383 V .* takes 4\.25 V",
    ),
    "a charger with no temperature input": (
        put(
            U1=(
                "MCP73831",
                "Battery_Management:MCP73831-2-OT",
                "",
                {"VBAT": "CELL+", "VSS": "GND", "VDD": "+5V", "PROG": "ISET", "STAT": "S"},
                "battery charger",
            )
        ),
        r"has no temperature input",
    ),
    "a fixed resistor on TS": (
        lambda p: (p["U1"][3].update(TS="TS"), p.update(R3=res("10k", "TS", "GND"))),
        r"TS, which reaches no thermistor",
    ),
    "a protector over the cell's limit": (
        lambda p: p.update(U2=("BQ29703", *p["U2"][1:])),
        r"stops the charge at 4\.445 V .* over the 4\.3 V",
    ),
    "a protector under the cell's limit": (
        lambda p: p.update(U2=("BQ29701", *p["U2"][1:])),
        r"stops the discharge at 2\.25 V .* under the 2\.5 V",
    ),
    "2 cells in parallel": (
        put(J4=("LIPO CELL", "Connector_Generic:Conn_01x02", JST, {"1": "CELL+", "2": "CELL-"})),
        r"2 cells in parallel",
    ),
}


@pytest.mark.parametrize("name", WRONG)
def test_1_change_to_the_board_fails_with_the_line_that_names_it(name, tmp_path):
    change, line = WRONG[name]
    parts = copy.deepcopy(good())
    change(parts)
    fails, _ = judged(parts, STATED, tmp_path)
    assert any(re.search(line, f) for f in fails), fails
    assert all("Fix: " in f and " [" in f for f in fails), fails


# ---- the ways to fool it


@pytest.mark.parametrize("ref", ["U2", "Q1", "Q2"])
def test_a_protector_part_not_fitted_or_not_bought_is_no_protection(ref, tmp_path):
    fails, _ = judged(good(), STATED, tmp_path, dnp=(ref,))
    assert fails and "U2" in fails[0], fails
    fails, _ = judged(good(), STATED, tmp_path, unbought=(ref,))
    assert any(ref in f and "out of the parts list" in f for f in fails), fails


def renamed(parts: dict, nets: dict[str, str]) -> dict:
    return {r: (*v[:3], {p: nets.get(n, n) for p, n in v[3].items()}, *v[4:]) for r, v in parts.items()}


def test_a_transistor_whose_gate_sits_on_the_supply_is_not_firmwares_to_open():
    """The load-sharing circuit of a small charger: the supply reaches the system through a diode, and the
    cell through a P-channel transistor whose gate sits on the supply itself, so that it is off while the
    supply is there. A divider takes the same supply to a microcontroller's pin, to read it. That pin does
    not drive the gate: the supply's connector does. The check called it firmware's transistor and said
    the supply charges the cell through it, 4 lines on a published example (Rosetta v0.1)."""
    parts = good()
    parts["J3"] = (*parts["J3"][:3], {"1": "VSYS", "2": "GND"})
    parts |= {
        "D5": diode("+5V", "VSYS"),
        "Q5": fet("+5V", "CELL+", "VSYS", "P"),
        "R8": res("100k", "+5V", "GND"),
        "R9": res("100k", "+5V", "SENSE"),
        "R10": res("100k", "SENSE", "GND"),
        "U9": ("MCU", "MCU:X", "", {"IO": "SENSE", "VDD": "VSYS", "GND": "GND", "2": "N2"}),
    }
    fails, _ = judged(parts)
    assert not [f for f in fails if "feeds the cell" in f], fails
    # the same transistor with its gate on a pin of the microcontroller alone is firmware's
    parts["Q5"] = fet("SENSE", "CELL+", "VSYS", "P")
    fails, _ = judged(parts)
    assert [f for f in fails if "feeds the cell on J1 through Q5" in f], fails


def test_plain_net_names_and_a_house_library_hide_no_cell():
    """J1 is `POWER` on N1 and N2, and every symbol is the house's own: the charger still has a cell. No
    file states that cell, so the line is not judged, and it names no clause of a standard: the charger
    alone says no more of the cell than that there is one."""
    parts = renamed(good(), {"CELL+": "N1", "CELL-": "N2", "NTC": "N3"})
    low = {
        r: (v[0], "House:" + r, *v[2:4])
        for r, v in parts.items()
        if r not in ("U2", "R4", "R5", "Q1", "Q2", "C3")
    }
    low["J1"] = ("POWER", *low["J1"][1:])
    fails, left = judged(low)
    said = "U1 (BQ21040) charges a cell on N1, on J1, J3"
    asked = [f for f in left if said in f and "no part is named" in f]
    assert len(asked) == 1 and "JSC-20793" not in asked[0], left
    assert not [f for f in fails if "no part is named" in f], fails


def test_a_cell_by_its_nets_name_alone_is_asked_for_and_never_passed_over():
    parts = {
        "J1": ("PWR", "Connector_Generic:Conn_01x02", JST, {"1": "VBAT", "2": "GND"}),
        "U9": ("MCU", "MCU:X", "", {"VDD": "VBAT", "GND": "GND", "IO": "X"}),
    }
    fails, left = judged(parts)
    assert fails == [] and len(left) == 1
    assert left[0].startswith("J1 carries VBAT, a cell's net by its name")


def test_a_joint_of_8_pins_named_cell_is_asked_for_and_1_of_2_pins_is_a_cell():
    """The rail tile of examples/ring-mouse v0.5: J1, 8 pins, `CELL`, comes from the cell's tile."""
    joint = {"1": "VBAT", "2": "GND", **{str(n): f"N{n}" for n in range(3, 9)}}
    parts = {
        "J1": ("CELL", "Connector_Generic:Conn_01x08", "Ring:Joint", joint),
        "U9": ("LDO", "Regulator_Linear:X", "", {"VIN": "VBAT", "GND": "GND", "VO": "+3V3"}),
    }
    fails, left = judged(parts)
    assert fails == [] and len(left) == 1 and left[0].startswith("J1 carries VBAT")
    parts["J1"] = ("CELL", "Connector_Generic:Conn_01x02", "Ring:Joint", {"1": "VBAT", "2": "GND"})
    fails, left = judged(parts)
    # nobody stated the cell: that no protector stands on the board is asked about, with no standard cited
    asked = [f for f in left if "no protector IC stands between the cell and the board" in f]
    assert len(asked) == 1 and "JSC-20793" not in asked[0], left
    assert not [f for f in fails if "no hardware against overcharge" in f], fails


def test_a_cell_on_wire_pads_or_excused_as_an_output_alone_is_asked_for(tmp_path):
    parts = {
        "TP1": ("VBAT", "Connector:TestPoint", "TestPoint:TestPoint_Pad_D2.0mm", {"1": "VBAT"}),
        "TP2": ("GND", "Connector:TestPoint", "TestPoint:TestPoint_Pad_D2.0mm", {"1": "GND"}),
        "U9": ("MCU", "MCU:X", "", {"VDD": "VBAT", "GND": "GND", "IO": "X"}),
    }
    fails, left = judged(parts)
    assert fails == [] and len(left) == 1 and left[0].startswith("TP1 carries VBAT")
    parts["J1"] = ("PWR", "Connector_Generic:Conn_01x02", JST, {"1": "VBAT", "2": "GND"})
    fails, left = judged(parts, {"outputs": {"J1": "a lamp"}}, tmp_path)
    assert fails == [] and len(left) == 1 and left[0].startswith("J1 carries VBAT")
    assert judged(parts, {"not_cells": {"J1": "a 3.3 V rail of the main board"}}, tmp_path) == ([], [])


@pytest.mark.parametrize(
    ("change", "said"),
    [
        (
            lambda s: s["not_cells"].update(J1="it is a lamp"),
            "U1 (BQ21040) charges a cell on CELL+, on J1, J3",
        ),
        (
            lambda s: s["cells"]["J1"].update(source={**SOURCE, "document": "our firmware"}),
            "firmware is no protection",
        ),
        (
            lambda s: s["cells"]["J1"].update(source={**SOURCE, "document": "a datasheet"}),
            "`url` or `sha256`",
        ),
        (lambda s: s["cells"]["J1"].update(source={**SOURCE, "read": "2999-01-01"}), "after today"),
        (lambda s: s["cells"].update(J7=CELL), "names J7, which is no fitted part"),
        (lambda s: s["cells"]["J1"].update(volts=[4.3, 2.5]), "is above its second"),
        (lambda s: s["cells"]["J1"].update(charge_volts=4.6), "charge_volts is over the greatest of volts"),
        (lambda s: s["cells"]["J1"].update(limit=1), "`limit` is no key here"),
        (
            lambda s: s["cells"]["J1"].update(chemistry="other"),
            'lithium-ion, and power.json under "battery-safety" says other',
        ),
    ],
)
def test_a_statement_that_lies_or_names_no_document_is_refused(change, said, tmp_path):
    stated = {**copy.deepcopy(STATED), "not_cells": {}}
    change(stated)
    if stated["not_cells"]:
        stated["cells"] = {}
    try:
        fails, _ = judged(good(), stated, tmp_path)
    except ratings.Refusal as exc:
        fails = [str(exc)]
    assert any(said in f for f in fails), fails


def test_a_holder_said_to_be_no_cell_and_a_header_said_to_be_keyed_are_refused(tmp_path):
    parts = {
        "BT1": (
            "X",
            "Device:Battery_Cell",
            "Battery:BatteryHolder_Keystone_1042_1x18650",
            {"+": "A", "-": "GND"},
        )
    }
    fails, _ = judged(parts, {"not_cells": {"BT1": "a buzzer"}}, tmp_path)
    assert any('a cell, and power.json under "battery-safety" says it is none' in f for f in fails), fails
    parts = good()
    parts["J1"] = (*parts["J1"][:2], HEADER, parts["J1"][3])
    stated = copy.deepcopy(STATED)
    stated["cells"]["J1"]["joined"] = {"how": "keyed", "why": "it is"}
    fails, _ = judged(parts, stated, tmp_path)
    assert any("mates both ways" in f for f in fails), fails


# ---- circuits that are right, and must not fail


PACK = {
    "over_charge_volts": 4.28,
    "over_discharge_volts": 2.75,
    "over_current_amps": 2.0,
    "source": {**SOURCE, "document": "no datasheet: a pack made up for this test"},
}


def pack_board() -> dict:
    parts = good()
    low_ground(parts)
    return parts


def test_a_pack_with_its_own_cut_offs_holds_and_a_loose_one_does_not(tmp_path):
    stated = copy.deepcopy(STATED)
    stated["cells"]["J1"]["protected"] = PACK
    assert judged(pack_board(), stated, tmp_path) == ([], [])
    stated["cells"]["J1"]["protected"] = {**PACK, "over_charge_volts": 4.5}
    fails, _ = judged(pack_board(), stated, tmp_path)
    assert len(fails) == 1 and "the pack on J1 stops the charge at 4.5 V" in fails[0]


def test_load_sharing_with_a_diode_and_a_p_fet_is_no_back_feed(tmp_path):
    """VBUS runs the system through D5 while Q5, its drain at the cell, is held off by VBUS."""
    parts = good()
    parts |= {
        "D5": diode("+5V", "VSYS"),
        "Q5": fet("+5V", "CELL+", "VSYS", "P"),
        "R6": res("100k", "+5V", "GND"),
    }
    assert judged(parts, STATED, tmp_path) == ([], [])


def test_a_series_p_fet_or_diode_blocks_a_reversed_cell(tmp_path):
    """TI SLVA139: figure 1, page 1, and figure 3, page 2, the body diode in the current's direction."""
    stated = copy.deepcopy(STATED)
    stated["cells"]["J1"]["protected"] = PACK
    for block, holds in (
        (fet("GND", "RAW", "CELL+", "P"), True),
        (diode("RAW", "CELL+"), True),
        (fet("GND", "CELL+", "RAW", "P"), False),
        (diode("CELL+", "RAW"), False),
    ):
        parts = pack_board()
        parts.pop("U1"), parts.pop("R1"), parts.pop("J2")
        parts["J1"] = ("LIPO CELL", "C:X", HEADER, {"1": "RAW", "3": "GND"})
        parts["X1"] = block
        fails, _ = judged(parts, stated, tmp_path)
        assert any("wrong way round" in f for f in fails) is not holds, (block, fails)


def test_a_backup_coin_cell_behind_a_diode_holds_and_one_without_is_charged(tmp_path):
    parts = {
        "BT1": (
            "CR2032",
            "Device:Battery_Cell",
            "Battery:BatteryHolder_Keystone_3034_1x20mm",
            {"+": "COIN", "-": "GND"},
        ),
        "D5": (
            "BAT54C",
            "Diode:BAT54C",
            "",
            {"1": "COIN_R", "2": "+3V3", "3": "VRTC"},
            "schottky, common cathode",
        ),
        "R1": res("1k", "COIN", "COIN_R"),
        "U5": ("LDO", "Regulator_Linear:X", "", {"VIN": "+5V", "GND": "GND", "VO": "+3V3"}),
        "U9": ("MCU", "MCU:X", "", {"VDD": "VRTC", "GND": "GND", "IO": "X"}),
    }
    assert judged(parts) == ([], [])
    parts["D5"] = res("0", "COIN_R", "VRTC")
    parts["D6"] = diode("+3V3", "VRTC")
    fails, _ = judged(parts)
    assert len(fails) == 1 and "U5 pin VO" in fails[0] and "through R1, D5, D6" in fails[0]


def test_2_cells_in_series_ask_for_a_protector_of_2(tmp_path):
    parts = good()
    parts["J1"] = ("X", "Device:Battery_Cell", JST, {"+": "CELL+", "-": "HALF"})
    parts["BT2"] = ("X", "Device:Battery_Cell", JST, {"+": "HALF", "-": "CELL-"})
    fails, _ = judged(parts, STATED, tmp_path)
    assert any("watches 1 cell(s), and J1 is 2 in series" in f for f in fails), fails


def test_firmware_that_can_set_a_charger_over_the_cell_needs_hardware_above_it(tmp_path):
    parts = pack_board()
    parts["U1"] = (
        "BQ25895",
        "Battery_Management:BQ25895RTW",
        "",
        {"TS": "NTC", "BAT": "CELL+", "GND": "GND", "VIN": "+5V", "IO": "SCL"},
        "charger",
    )
    stated = copy.deepcopy(STATED)
    stated["cells"]["J1"] |= {"charge_amps": 3.0}
    fails, _ = judged(parts, stated, tmp_path)
    assert any("firmware can set U1 (BQ25895) to 4.631 V" in f for f in fails), fails
    stated["cells"]["J1"]["protected"] = PACK
    fails, left = judged(parts, stated, tmp_path)
    assert fails == [] and len(left) == 1 and "firmware can set U1 (BQ25895) to 5.562 A" in left[0]
    stated["cells"]["J1"]["protected"] = {**PACK, "over_charge_amps": 3.0}
    assert judged(parts, stated, tmp_path) == ([], [])


def test_a_board_with_no_cell_is_not_asked(tmp_path):
    class Project:
        dir = tmp_path

    (tmp_path / "a.kicad_sch").write_text('(property "Value" "BAT54C") (label "SENSOR")', encoding="utf-8")
    assert battery.gate(Project, tmp_path, True, None)["summary"] == ""


def test_the_rules_thresholds_are_the_datasheets(tmp_path):
    """SLUSBU9I, section 4, page 3: 18 parts, each threshold in the family's range, 3.85 V to 4.6 V and
    2.0 V to 2.8 V."""
    rules = json.loads(battery.RULES.read_text(encoding="utf-8"))
    table = rules["protectors"][0]["thresholds"]
    assert len(table) == 18 and table["BQ29700"] == [4.275, 2.8]
    assert all(3.85 <= over <= 4.6 and 2.0 <= under <= 2.8 for over, under in table.values())


def test_next_answers_a_line_of_the_check():
    line = "battery-safety: J1 pin 1 (CELL+): the cell has no hardware against overcharge. Fix: add it"
    do = next(do for pattern, do, _ in guide.HINTS if re.search(pattern, f"erc: {line}"))
    assert "after `Fix:`" in do


# ---- through KiCad

FIXTURES = {
    "pass-battery": None,
    "fail-battery-unprotected": "no hardware against overcharge",
    "fail-battery-short": "nothing interrupts a short",
    "fail-battery-bypass": "through R9",
    "fail-battery-swapped": "changed over",
    "fail-battery-firmware": "U3 pin 4 is on HOLD",
    "fail-battery-reverse": "wrong way round",
    "fail-battery-backfeed": "through D1",
    "fail-battery-overcharge": "0.59 A",
    "fail-battery-temperature": "reaches no thermistor",
    "fail-battery-primary": "primary cell",
}


@needs_kicad
@pytest.mark.parametrize("name", FIXTURES)
def test_each_fixture_fails_erc_on_its_own_line_alone(name, tmp_path):
    run = subprocess.run(
        [sys.executable, str(CLI), "--json", "erc", str(BOARDS / name), "--out", str(tmp_path), "--strict"],
        capture_output=True,
        text=True,
        check=False,
    )
    record = json.loads(run.stdout)[0]
    assert record["details"]["counts"]["error"] == 0, run.stdout
    if FIXTURES[name] is None:
        assert run.returncode == 0 and record["status"] == "pass", run.stdout
        assert record["summary"] == "0 errors, 0 warnings", "a board that holds adds nothing to the line"
        assert record["details"]["battery"]["cells"] == ["J1"]
    else:
        assert run.returncode == 1 and record["status"] == "fail"
        assert len(record["details"]["failures"]) == 1
        assert FIXTURES[name] in record["details"]["failures"][0]


@needs_kicad
def test_a_board_that_states_nothing_passes_with_warnings_and_fails_strict(tmp_path):
    proj = tmp_path / "p"
    shutil.copytree(BOARDS / "pass-battery", proj, ignore=shutil.ignore_patterns("build", "power.json"))
    for strict in (False, True):
        run = subprocess.run(
            [sys.executable, str(CLI), "erc", str(proj), "--out", str(tmp_path / "o")]
            + ["--strict"] * strict,
            capture_output=True,
            text=True,
            check=False,
        )
        assert run.returncode == int(strict), run.stdout
        said = 'battery-safety: not judged: J1 pin 1 (CELL+): power.json under "battery-safety" states no '
        assert said + "`volts`" in run.stdout


@needs_libs
@pytest.mark.parametrize("name", FIXTURES)
def test_each_fixtures_schematic_is_the_one_its_design_file_writes(name):
    """The files hold the text of the image's KiCad, 10.0.9. With 10.0.8's libraries the 9 fixtures that
    place CSD17313Q2 differ by its `ki_keywords` line and nothing else (AGENTS.md, M441)."""
    spec = importlib.util.spec_from_file_location("battery_fixture", BOARDS / name / "design.py")
    module = importlib.util.module_from_spec(spec)
    sys.dont_write_bytecode = True  # no __pycache__ beside battery_board.py: a test lists the folders there
    spec.loader.exec_module(module)
    d = module.build()
    assert (BOARDS / name / "cell.kicad_sch").read_text(encoding="utf-8") == d.schematic()
