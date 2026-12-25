"""The crystal layout check (tools/crystal_layout.py) on boards built in memory, no engine.

The board, in mm: an RP2040 U1 at (0, 0) with XIN (pin 20) at (-0.2, -3) and XOUT (pin 21) at (0.2, -3);
the crystal Y1 above it, pad 1 at (-1, -7), pad 3 at (1, -7), its case pads 2 and 4 on GND; C1 at
(-3, -7) and C2 at (3, -7) with their ground pads outward; R1, 1 kohm, in XOUT's wire at (1, -5). GND is
poured on B.Cu. The crystal's facts are ABM8-272-T3's as Hardware design with RP2040 lists them in section
2.3.1, table 1: 10 pF, 50 ohm, 3 pF of shunt, 200 uW. By hand: 15 pF and 15 pF in series are 7.5 pF, and
with the note's 3 pF of stray 10.5 pF, 5 % over 10 pF: the most the rules take.
"""

from __future__ import annotations

import copy
import json
import math
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools"))
import boardrules  # noqa: E402
import crystal_layout as cl  # noqa: E402
import ratings  # noqa: E402
from boardrules import Board, Track, Via, Zone  # noqa: E402

CITES = {
    "renesas-r01an7202": "section 6.1.1 (3), page 29",
    "rpi-rp2040-hardware-design": "section 2.3, page 10; section 2.3.1, table 1",
    "st-an2867": "section 3.4, pages 13 and 14; section 3.5.2, page 16",
    "ti-slase35": "section 5.13, page 22",
    "ti-slaa322d": "equation 1, page 3; equation 5, page 11",
}
F, B = "F.Cu", "B.Cu"
ABM8 = {
    "kind": "crystal", "hertz": 12e6, "ohms_esr": 50, "farads_load": 10e-12, "farads_shunt_max": 3e-12,
    "watts_drive": 200e-6, "source": {"document": "ABM8-272-T3 datasheet"},
}  # fmt: skip


def square(x, y, half):
    return [(x - half, y - half), (x + half, y - half), (x + half, y + half), (x - half, y + half)]


class Bench:
    """A board that passes; a test changes 1 thing."""

    def __init__(self):
        self.board = Board(1.6, [F, B], {F: 35.0, B: 35.0}, True, None, "")
        self.parts: dict[str, cl.Part] = {}
        self.facts = {"Y1": copy.deepcopy(ABM8)}
        self.stated: dict[str, dict] = {}
        self.clearance = 0.2
        ic = [("20", "/XIN", (-0.2, -3.0), "XIN", "input"), ("21", "/XOUT", (0.2, -3.0), "XOUT", "output"),
              ("1", "+3V3", (-3.0, 0.0), "IOVDD", "power_in"),
              ("2", "/GPIO0", (-3.0, 1.0), "GPIO0", "bidirectional"),
              ("57", "GND", (0.0, 0.0), "GND", "power_in")]  # fmt: skip
        self.add("U1", "RP2040", "Package_DFN_QFN:QFN-56", "MCU_RaspberryPi:RP2040", ic, 0.1)
        self.add("Y1", "12MHz", "Crystal:Crystal_SMD_3225-4Pin", "Device:Crystal_GND24",
                 [("1", "/XIN", (-1.0, -7.0), "", "passive"), ("2", "GND", (1.0, -9.0), "", "passive"),
                  ("3", "/XTAL_O", (1.0, -7.0), "", "passive"),
                  ("4", "GND", (-1.0, -9.0), "", "passive")])  # fmt: skip
        self.two("C1", "15p", "Capacitor_SMD:C_0402", "Device:C", "/XIN", (-2.6, -7.0), "GND", (-3.4, -7.0))
        self.two("C2", "15p", "Capacitor_SMD:C_0402", "Device:C", "/XTAL_O", (2.6, -7.0), "GND", (3.4, -7.0))
        self.two("R1", "1k", "Resistor_SMD:R_0402", "Device:R", "/XTAL_O", (1.0, -5.4), "/XOUT", (1.0, -4.6))
        self.track("/XIN", [(-2.6, -7.0), (-1.0, -7.0), (-0.2, -5.0), (-0.2, -3.0)])
        self.track("/XTAL_O", [(2.6, -7.0), (1.0, -7.0), (1.0, -5.4)])
        self.track("/XOUT", [(1.0, -4.6), (0.2, -3.8), (0.2, -3.0)])
        for x in (-3.4, 3.4):
            self.track("GND", [(x, -7.0), (x, -8.0)])
            self.board.vias.append(Via("GND", (x, -8.0), 0.6, 0.3, [F, B]))
        self.board.zones.append(Zone("GND", B, [square(0, 0, 40)]))
        self.board.nets |= {"/XIN", "/XTAL_O", "/XOUT", "GND", "+3V3", "/GPIO0"}

    def add(self, ref, value, footprint, symbol, pins, half=0.2, layer=F):
        part = cl.Part(ref, value, footprint, symbol)
        for number, net, at, name, kind in pins:
            part.lands.append(cl.Land(number, net, at, square(*at, half), [layer], name, kind))
            self.board.pads.append(boardrules.Pad(ref, number, net, at, half, [layer], footprint))
        self.parts[ref] = part
        return part

    def two(self, ref, value, footprint, symbol, a, at_a, b, at_b):
        return self.add(
            ref, value, footprint, symbol, [("1", a, at_a, "", "passive"), ("2", b, at_b, "", "passive")]
        )

    def track(self, net, points, layer=F, width=0.2):
        for a, b in zip(points, points[1:], strict=False):
            self.board.tracks.append(Track(net, layer, width, a, b))
        self.board.nets.add(net)

    def lines(self) -> list[str]:
        self.refs, found, self.notes = cl.judge(
            self.board, self.parts, self.facts, self.stated, clearance=self.clearance
        )
        return [f.line for f in found]

    def only(self) -> str:
        lines = self.lines()
        assert len(lines) == 1, lines
        return lines[0]


def test_the_maker_s_own_circuit_holds():
    b = Bench()
    assert b.lines() == []
    assert b.refs == ["Y1"]
    # XIN: (-1, -7) to (-0.2, -5) and to (-0.2, -3); XOUT's 2 legs: 1.6 + (0.8 x 1.414 + 0.8) mm
    assert "Y1.1 /XIN to U1.20" in b.notes[0] and "through R1" in b.notes[0]


def test_a_wire_over_10_mm_fails_with_its_length():
    """Y1.1's wire goes round by (-1, -12) and (-6, -12): 5 + 5 + 9 + 5.8 + ... over 10 mm."""
    b = Bench()
    b.board.tracks = [t for t in b.board.tracks if t.net != "/XIN" or t.start[0] == -2.6]
    way = [(-1.0, -7.0), (-1.0, -5.0), (-7.0, -5.0), (-7.0, -4.0), (-0.2, -4.0), (-0.2, -3.0)]
    b.track("/XIN", way)
    mm = sum(math.dist(p, q) for p, q in zip(way, way[1:], strict=False))
    line = b.only()
    assert mm == pytest.approx(16.8)
    assert line.startswith("fail crystal Y1.1 /XIN: 16.8 mm of wire to U1.20, limit 10 mm")
    assert "R01AN7202 section 6.1.1 (3), page 29" in line


def test_a_wire_not_routed_is_not_judged():
    b = Bench()
    b.board.tracks = [t for t in b.board.tracks if t.net != "/XOUT"]
    assert b.only().startswith("not judged crystal Y1.3 /XTAL_O: no copper joins it to U1.21 through R1")


@pytest.mark.parametrize("how", ["gone", "dnp", "to the supply"])
def test_a_terminal_with_no_load_capacitor_fails(how):
    """No C2; C2 marked DNP; C2 to +3V3, which is no ground."""
    b = Bench()
    if how == "gone":
        del b.parts["C2"]
        b.board.pads = [p for p in b.board.pads if p.ref != "C2"]
    elif how == "dnp":
        b.parts["C2"].fitted = False
    else:
        b.parts["C2"].lands[1].net = "+3V3"
    line = b.only()
    assert line.startswith("fail crystal Y1.3 /XTAL_O: no load capacitor to ground")
    assert ("C2 is marked DNP" in line) == (how == "dnp")


def test_the_ic_s_own_load_is_stated_or_the_capacitors_are_missed():
    b = Bench()
    for ref in ("C1", "C2"):
        del b.parts[ref]
        b.board.pads = [p for p in b.board.pads if p.ref != ref]
    assert len(b.lines()) == 2
    b.stated = {"Y1": {"internal_load_farads": {"value": 7e-12, "where": "the datasheet, page 9"}}}
    assert b.lines() == []  # 7 + 3 = 10 pF


@pytest.mark.parametrize("value, held", [("12p", False), ("13p", True), ("15p", True), ("16p", False)])
def test_the_load_by_hand(value, held):
    """C / 2 + 3 pF within 5 % of 10 pF, 9.5 to 10.5 pF: 12p gives 9 pF, 13p 9.5, 15p 10.5, 16p 11."""
    b = Bench()
    b.parts["C1"].value = b.parts["C2"].value = value
    if held:
        assert b.lines() == []
        return
    got = {"12p": "6 pF + 3 pF of stray = 9 pF", "16p": "8 pF + 3 pF of stray = 11 pF"}[value]
    line = b.only()
    assert got in line and "asks 10 pF" in line and "2 of 14 pF would fit" in line


def test_unequal_capacitors_are_taken_in_series():
    """10 pF and 30 pF in series are 7.5 pF, as 2 of 15 pF."""
    b = Bench()
    b.parts["C1"].value, b.parts["C2"].value = "10p", "30p"
    assert b.lines() == []


def test_a_value_that_is_no_capacitance_is_not_judged():
    b = Bench()
    b.parts["C1"].value = "C_LOAD"
    assert "the Value `C_LOAD` of C1 is no capacitance" in b.only()


def test_no_facts_is_not_judged():
    b = Bench()
    b.facts = {}
    assert b.only().startswith(
        "not judged crystal Y1: its load of 7.5 pF beside the board's stray is not judged"
    )


def test_a_signal_behind_no_plane_fails_and_behind_1_does_not():
    """A track on B.Cu under Y1 on 2 layers; on 4 layers with ground on In1.Cu it is shielded."""
    b = Bench()
    b.track("/GPIO0", [(-6.0, -8.0), (6.0, -8.0)], B)
    line = b.only()
    assert "signals run under it or between it and its capacitors: /GPIO0 on B.Cu at (" in line
    b.board.copper = [F, "In1.Cu", "In2.Cu", B]
    assert len(b.lines()) == 1
    b.board.zones.append(Zone("GND", "In1.Cu", [square(0, 0, 40)]))
    assert b.lines() == []


def test_a_signal_across_a_wire_fails():
    b = Bench()
    b.track("/GPIO0", [(-6.0, -4.0), (6.0, -4.0)], B)
    line = b.only()
    assert "signals run across its wires: /GPIO0 on B.Cu (over /XIN on F.Cu)" in line or "over /XOUT" in line


def test_a_supply_across_a_wire_is_no_signal():
    b = Bench()
    b.track("+3V3", [(-6.0, -4.0), (6.0, -4.0)], B)
    assert b.lines() == []


def test_the_net_that_joins_only_the_crystal_s_case_pads_is_no_signal():
    """A maker that lets the case float: pads 2 and 4 on a net of their own, joined under Y1. The same track
    is a signal as soon as another part stands on its net."""
    b = Bench()
    b.facts["Y1"]["terminals"] = {"pads": ["1", "3"], "where": "page 1"}
    for land in (b.parts["Y1"].lands[1], b.parts["Y1"].lands[3]):
        land.net = "/Y1_CASE"
    for pad in b.board.pads:
        pad.net = "/Y1_CASE" if pad.ref == "Y1" and pad.number in "24" else pad.net
    b.track("/Y1_CASE", [(1.0, -9.0), (-1.0, -9.0)])
    assert [line for line in b.lines() if "signals run" in line] == []
    b.parts["U1"].lands[3].net = "/Y1_CASE"
    assert any("/Y1_CASE on F.Cu" in line for line in b.lines())


def test_a_signal_s_via_beside_the_crystal_fails():
    b = Bench()
    b.board.vias.append(Via("/GPIO0", (0.0, -8.0), 0.6, 0.3, [F, B]))
    assert "/GPIO0 on a via at (0, -8)" in b.only()


def test_no_ground_under_it_fails_and_a_hole_in_it_too():
    b = Bench()
    b.board.zones = []
    assert "no ground pour lies under it" in b.only()
    b.board.zones = [Zone("GND", B, [square(-20.9, 0, 20)])]  # ends at x -0.9
    lines = b.lines()
    assert any("the ground pour under it has a gap" in line for line in lines)


def test_ground_that_runs_through_another_part_fails():
    """C1.2 reaches the pour only by C9's ground pad, whose current then flows beside the crystal's."""
    b = Bench()
    b.board.vias = [v for v in b.board.vias if v.at[0] > 0]
    b.board.tracks = [t for t in b.board.tracks if not (t.net == "GND" and t.start[0] < 0)]
    b.two("C9", "100n", "Capacitor_SMD:C_0402", "Device:C", "+3V3", (-6.0, -6.0), "GND", (-6.0, -7.0))
    b.track("GND", [(-3.4, -7.0), (-6.0, -7.0), (-7.0, -7.0)])
    b.board.vias.append(Via("GND", (-7.0, -7.0), 0.6, 0.3, [F, B]))
    assert "C1.2 GND (-3.4, -7): its ground runs through C9.2" in b.only()
    b.board.vias.append(Via("GND", (-4.0, -7.0), 0.6, 0.3, [F, B]))
    assert b.lines() == []


def test_ground_with_no_via_near_fails():
    b = Bench()
    b.board.vias = [v for v in b.board.vias if v.at[0] > 0]
    assert "C1.2 GND (-3.4, -7): no ground pour within 10 mm" in b.only()


def test_a_test_point_on_the_wire_fails():
    b = Bench()
    b.add(
        "TP1",
        "XIN",
        "TestPoint:TestPoint_Pad_D1.0mm",
        "Connector:TestPoint",
        [("1", "/XIN", (-1.0, -5.0), "", "passive")],
    )
    assert b.only().startswith("fail crystal TP1.1 /XIN (-1, -5): a test point on the crystal's wire")


def test_the_series_resistor_of_the_rp2040():
    """470 ohm where the note asks 1 kohm; then none, the wire straight to XOUT."""
    b = Bench()
    b.parts["R1"].value = "470"
    assert b.only().startswith("fail crystal R1 is 470 ohm, and XOUT asks 1 kohm")
    b.stated = {"Y1": {"drive_watts": {"value": 100e-6, "where": "measured on 3 boards"}}}
    assert b.lines() == []
    b.stated["Y1"]["drive_watts"]["value"] = 300e-6
    assert "driven with 300 uW, limit 200 uW" in b.only()
    b = Bench()
    del b.parts["R1"]
    b.board.pads = [p for p in b.board.pads if p.ref != "R1"]
    for thing in [*b.board.pads, *b.board.tracks, *(p for x in b.parts.values() for p in x.lands)]:
        thing.net = "/XTAL_O" if thing.net == "/XOUT" else thing.net
    b.track("/XTAL_O", [(1.0, -5.4), (1.0, -4.6)])
    assert "no resistor in series between U1.21 XOUT and Y1.3: put 1 kohm there" in b.only()


def test_an_esr_over_the_maker_s_fails():
    b = Bench()
    b.facts["Y1"]["ohms_esr"] = 80
    assert "its ESR is 80 ohm, limit 50 ohm" in b.only()


# ---------------------------------------------------------------- an IC the rules do not hold


def other_ic(**figures):
    b = Bench()
    b.parts["U1"].value, b.parts["U1"].symbol = "STM32F103", "MCU_ST_STM32F1:STM32F103"
    b.facts["Y1"] = {**ABM8, "hertz": 8e6, "ohms_esr": 80, "farads_shunt_max": 7e-12}
    b.parts["R1"].value = "0"
    where = {"stray_farads": 3e-12, "drive_watts": 1e-4, **figures}
    b.stated = {"Y1": {k: {"value": v, "where": "DS5319, page 57"} for k, v in where.items() if v}}
    return b


def test_the_gain_margin_of_an2867_s_own_example():
    """AN2867 section 3.4, page 14: 8 MHz, C0 7 pF, CL 10 pF, ESR 80 ohm: gmcrit 0.23 mA/V, and 25 mA/V is
    107 times that. At 1 mA/V it is 4.28 times, under 5."""
    needed = 4 * 80 * (2 * math.pi * 8e6) ** 2 * (17e-12) ** 2
    assert needed == pytest.approx(0.2337e-3, rel=1e-3)
    assert other_ic(gm_siemens=25e-3).lines() == []
    line = other_ic(gm_siemens=1e-3).only()
    assert "is 4.28 times that, limit 5" in line and "AN2867 section 3.4" in line
    assert other_ic(gm_crit_most_siemens=1.5e-3).lines() == []
    assert "limit 1" in other_ic(gm_crit_most_siemens=0.2e-3).only()


def test_the_oscillation_allowance():
    """SLAA322D equations 1 and 5: 80 x (1 + 7 / 10)^2 = 231.2 ohm; 5 times that is 1156 ohm at 8 MHz."""
    assert other_ic(allowance_ohms=1157).lines() == []
    line = other_ic(allowance_ohms=1154).only()
    assert "is 4.99 times its loaded ESR of 231 ohm, limit 5" in line


def test_what_nobody_states_is_not_judged():
    b = other_ic(stray_farads=None, drive_watts=None)
    lines = b.lines()
    assert len(lines) == 3 and all(line.startswith("not judged crystal Y1: ") for line in lines)
    assert (
        "state `stray_farads` in crystals.json (its capacitors give 7.5 pF of 10 pF, so 2.5 pF would fit)"
        in lines[0]
    )
    assert "`gm_siemens`" in lines[1] and "`drive_watts`" in lines[2]


def test_capacitors_over_the_load_fail_with_no_stray_stated():
    b = other_ic(stray_farads=None, gm_siemens=25e-3)
    b.parts["C1"].value = b.parts["C2"].value = "22p"
    assert "its capacitors alone load it with 11 pF, over its 10 pF" in b.only()


# ---------------------------------------------------------------- Espressif's rows


def test_the_esp32_s3_s_own_rules():
    b = Bench()
    b.parts["U1"].value, b.parts["U1"].symbol = "ESP32-S3", "MCU_Espressif:ESP32-S3"
    b.parts["U1"].lands[0].name, b.parts["U1"].lands[1].name = "XTAL_N", "XTAL_P"
    b.facts["Y1"]["hertz"] = 40e6
    b.stated = {"Y1": {k: {"value": v, "where": "the datasheet, page 60"}
                       for k, v in (("stray_farads", 3e-12), ("esr_most_ohms", 60),
                                    ("drive_watts", 1e-4))}}  # fmt: skip
    assert b.lines() == []
    b.board.vias.append(Via("/XIN", (-0.2, -5.0), 0.45, 0.2, [F, B]))
    assert b.only().startswith("fail crystal Y1: a via on /XIN at (-0.2, -5): route it on 1 layer")
    b.board.vias.pop()
    # U1.20's pad moved up to y -5.2: its edge at -5.3, Y1.1's lower edge at -6.8
    b.parts["U1"].lands[0].corners = square(-1.0, -5.2, 0.1)
    assert "its pads stand 1.5 mm from U1.20, limit 2 mm" in b.only()
    b = Bench()
    b.parts["U1"].value, b.parts["U1"].symbol = "ESP32-S3-WROOM-1", "RF_Module:ESP32-S3-WROOM-1"
    assert not any("ESP32-S3 Hardware" in line for line in b.lines())


# ---------------------------------------------------------------- finding the crystal: the ways to hide 1


def test_a_crystal_renamed_and_from_another_library_is_found_by_the_pins_it_joins():
    b = Bench()
    y = b.parts.pop("Y1")
    y.ref, y.footprint, y.symbol, y.value = "U7", "Mine:SMD4", "Mine:PART", "ABC"
    b.parts["U7"] = y
    for p in b.board.pads:
        p.ref = "U7" if p.ref == "Y1" else p.ref
    b.facts = {}
    assert "crystal U7: its load" in b.only() and b.refs == ["U7"]


def test_a_crystal_whose_symbol_claims_a_supply_pin_is_found():
    b = Bench()
    b.parts["Y1"].lands[3].name, b.parts["Y1"].lands[3].kind = "VDD", "power_in"
    b.lines()
    assert b.refs == ["Y1"]


def test_a_signal_named_like_a_ground_is_a_signal():
    b = Bench()
    b.track("/GND_SENSE", [(-6.0, -8.0), (6.0, -8.0)], B)
    assert "/GND_SENSE on B.Cu" in b.only()


def test_an_oscillator_module_is_no_crystal_and_a_connector_x1_is_none():
    """A module's output on XIN alone, its enable pin open, its supply on pad 4."""
    b = Bench()
    b.parts["Y1"].lands[2].net = "unconnected-(Y1-EN-Pad3)"
    b.parts["Y1"].lands[3].name, b.parts["Y1"].lands[3].kind = "VDD", "power_in"
    b.add(
        "X1",
        "10 kHz IN",
        "Connector_JST:JST",
        "Connector:Conn_01x02",
        [("1", "/A", (20.0, 0.0), "", "passive")],
    )
    assert b.lines() == [] and b.refs == []


def test_a_crystal_in_an_oscillator_s_footprint_is_found():
    b = Bench()
    b.parts["Y1"].footprint, b.parts["Y1"].symbol = "Oscillator:Osc_3225", "Oscillator:ASE"
    b.lines()
    assert b.refs == ["Y1"]


def test_on_the_back_the_same_holds():
    b = Bench()
    swap = {F: B, B: F}
    for part in b.parts.values():
        for land in part.lands:
            land.layers = [swap[ly] for ly in land.layers]
    for pad in b.board.pads:
        pad.layers = [swap[ly] for ly in pad.layers]
    for thing in [*b.board.tracks, *b.board.zones]:
        thing.layer = swap[thing.layer]
    assert b.lines() == []
    b.track("/GPIO0", [(-6.0, -8.0), (6.0, -8.0)], F)
    assert "/GPIO0 on F.Cu" in b.only()


def test_the_terminals_its_maker_names():
    """M247: a 4-pad crystal on pads 1 and 2 whose facts say 1 and 3."""
    b = Bench()
    b.facts["Y1"]["terminals"] = {"pads": ["1", "2"], "where": "page 2"}
    assert b.only().startswith(
        "fail crystal Y1.2 is a terminal of the crystal and carries GND: put the 2 clock nets"
    )


def test_a_terminal_that_reaches_no_ic_fails():
    b = Bench()
    b.parts["U1"].lands[0].net = "unconnected-(U1-XIN-Pad20)"
    next(p for p in b.board.pads if (p.ref, p.number) == ("U1", "20")).net = "unconnected-(U1-XIN-Pad20)"
    assert "Y1.1 /XIN: reaches no pin of an IC" in b.only()


# ---------------------------------------------------------------- crystals.json


def test_a_stray_that_is_not_the_maker_s_is_refused_unless_measured():
    """20 pF capacitors give 10 pF; a stray of 0.2 pF would make them fit."""
    b = Bench()
    b.parts["C1"].value = b.parts["C2"].value = "20p"
    b.stated = {"Y1": {"stray_farads": {"value": 0.2e-12, "where": "an estimate"}}}
    lines = b.lines()
    assert len(lines) == 2 and "states 0.2 pF of stray and the maker 3 pF" in lines[0]
    assert "10 pF + 3 pF of stray = 13 pF" in lines[1]
    b.stated["Y1"]["stray_farads"]["where"] = "measured with an LCR meter on the bare board"
    assert b.lines() == [] and any("as crystals.json states: measured" in n for n in b.notes)


def test_a_stray_under_the_pins_own_is_refused():
    """SLASE35C section 5.13, page 22: 2 pF on each pin, 1 pF for both in series."""
    b = Bench()
    b.parts["U1"].value, b.parts["U1"].symbol = "MSP430FR5720", "MCU_Texas_MSP430:MSP430FR5720IRGE"
    b.facts["Y1"] |= {"hertz": 32768, "ohms_esr": 30000, "farads_load": 12e-12, "farads_shunt_max": 1.2e-12}
    b.parts["C1"].value = b.parts["C2"].value = "22p"
    b.stated = {"Y1": {"stray_farads": {"value": 0.5e-12, "where": "an estimate"}}}
    assert "states 0.5 pF of stray, and the pins alone hold 1 pF" in b.only()


def test_a_name_that_is_no_crystal_fails():
    b = Bench()
    b.stated = {"Y9": {}}
    assert b.only() == "fail crystal Y9: crystals.json names it, and it is no crystal of the board"


@pytest.mark.parametrize(
    "text, why",
    [
        ('{"Y1": {"stray": 3e-12}}', "stray"),
        ('{"Y1": {"stray_farads": {"value": 3e-12}}}', "where"),
        ('{"Y1": {"stray_farads": {"value": 3e-12, "where": "trust me"}}}', "name the document"),
        ('{"Y1": {"stray_farads": {"value": -1, "where": "page 3"}}}', "value"),
        ('{"Y1": {"gm_siemens": {"value": 0, "where": "page 3"}}}', "above 0"),
        ("[]", "an object"),
    ],
)
def test_a_file_the_check_does_not_take_is_refused(tmp_path, text, why):
    (tmp_path / "crystals.json").write_text(text, encoding="utf-8")
    with pytest.raises(ratings.Refusal, match=why):
        cl.read_stated(tmp_path)


def test_every_rule_names_a_document_of_the_index_and_its_place():
    ids = {
        d["id"] for d in json.loads((ROOT / "rules/references/index.json").read_text("utf-8"))["documents"]
    }

    def walk(node):
        if isinstance(node, dict):
            if "document" in node:
                assert node["document"] in ids, node
            if "value" in node:
                assert node["where"], node
            for value in node.values():
                walk(value)
        elif isinstance(node, list):
            for value in node:
                walk(value)

    walk(cl.read_rules())
