"""tools/decoupling.py: every supply pin has its capacitor, close to the pin.

The fixtures' boards run through the DRC gate; every other board is written in its test, with its netlist
beside it, so that each distance is read off the numbers here. A part `U` has its supply pin 1 at its
place and its ground pin 2 0.95 mm below; a capacitor has pin 1 at its place and pin 2 1.55 mm to the
right; every pad is 0.6 x 0.6 mm, so 2 pads d apart in x stand d - 0.6 mm from edge to edge.
"""

from __future__ import annotations

import importlib.machinery
import importlib.util
import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
BOARDS = ROOT / "tests" / "boards"
CLI = ROOT / "tools" / "workcenter"
sys.path.insert(0, str(ROOT / "tools"))

import boardrules  # noqa: E402
import decoupling  # noqa: E402
import kicadgen  # noqa: E402
import quickloop  # noqa: E402
import ratings  # noqa: E402

PACK = decoupling.read_pack()
SOURCE = {
    "document": "Made Up MU1",
    "url": "https://example.com/mu1.pdf",
    "where": "section 9, page 31",
    "read": "2026-12-24",
}

# ---------------------------------------------------------------- a board and its netlist, in the test


def pin(number, name, kind, net):
    return (number, name, kind, net)


def ic(ref, x, y, rail="+3V3", ground="GND", symbol="Made:IC", names=("VCC", "GND", "A"), kinds=None):
    kinds = kinds or ("power_in", "power_in", "input")
    pins = [pin(str(i + 1), names[i], kinds[i], (rail, ground, "SIG")[i]) for i in range(3)]
    return {"ref": ref, "symbol": symbol, "value": "IC", "at": (x, y), "pins": pins,
            "pads": {"1": (0, 0), "2": (0, 0.95), "3": (0, 1.9)}}  # fmt: skip


def cap(ref, x, y, value="100n", rail="+3V3", ground="GND", symbol="Device:C", **more):
    pins = [pin("1", "", "passive", rail), pin("2", "", "passive", ground)]
    part = {"ref": ref, "symbol": symbol, "value": value, "at": (x, y), "pins": pins}
    part |= {"footprint": "Capacitor_SMD:C_0603_1608Metric", "pads": {"1": (0, 0), "2": (1.55, 0)}}
    return part | more


def judge(*parts, copper="", stated=None, facts=None):
    """decoupling.judge on the parts, each standing on F.Cu unless it says `layer`."""
    found, nets, feet = {}, {}, []
    for p in parts:
        footprint = p.get("footprint", "Made:IC")
        found[p["ref"]] = ratings.Part(
            p["ref"],
            p["value"],
            footprint,
            p["symbol"],
            p.get("in_bom", True),
            {},
            {number: net for number, _, _, net in p["pins"]},
        )
        for number, name, kind, net in p["pins"]:
            nets.setdefault(net, []).append(ratings.Node(p["ref"], number, name, kind, False))
        layer = p.get("layer", "F.Cu")
        on = {number: net for number, _, _, net in p["pins"]}
        pads = " ".join(
            f'(pad "{n}" smd rect (at {x} {y}) (size 0.6 0.6) (layers "{layer}") (net "{on[n]}"))'
            for n, (x, y) in p["pads"].items()
        )
        feet.append(
            f'(footprint "{footprint}" (layer "{layer}") (at {p["at"][0]} {p["at"][1]}) '
            f"(attr {p.get('attr', 'smd')}) "
            f'(property "Reference" "{p["ref"]}") {pads})'
        )
    text = f'(kicad_pcb (layers (0 "F.Cu" signal) (2 "B.Cu" signal)) {" ".join(feet)} {copper})'
    return decoupling.judge(
        ratings.Netlist(found, nets),
        kicadgen.parse(text),
        boardrules.read_board(text),
        PACK,
        stated or decoupling.Stated(),
        facts or {},
    )


def track(net, *points, layer="F.Cu"):
    return " ".join(
        f'(segment (start {a[0]} {a[1]}) (end {b[0]} {b[1]}) (width 0.2) (layer "{layer}") (net "{net}"))'
        for a, b in zip(points, points[1:], strict=False)
    )


def rules(answer, status="fail"):
    return [(f.rule, f.pin) for f in answer[0] if f.status == status]


# ---------------------------------------------------------------- the distance


def test_a_capacitor_by_the_pin_holds():
    assert judge(ic("U1", 10, 10), cap("C1", 12, 10)) == ([], [])


def test_the_limit_is_what_the_note_measured():
    """SCBA007A rings the rail at 0.3 inch: 7.62 mm fails and a hair less holds."""
    assert rules(judge(ic("U1", 10, 10), cap("C1", 10 + 0.6 + 7.61, 10))) == []
    found, _ = judge(ic("U1", 10, 10), cap("C1", 10 + 0.6 + 7.63, 10))
    assert [(f.rule, f.pin) for f in found] == [("far", "U1")]
    line = found[0].line
    assert "U1.1 (VCC) on +3V3 at (10.00, 10.00) on F.Cu" in line
    assert "C1, stands 7.63 mm away, and less than 7.62 mm is asked; Texas Instruments SCBA007A" in line
    assert line.endswith("Put a capacitor by pin 1")


def test_a_track_that_goes_round_counts_as_long_as_it_is():
    """C1 stands 1.4 mm away, and its track 2 x 5 mm + 2 mm: 12 mm, less half of each pad."""
    round_ = track("+3V3", (10, 10), (10, 5), (12, 5), (12, 10))
    found, _ = judge(ic("U1", 10, 10), cap("C1", 12, 10), copper=round_)
    assert rules((found, [])) == [("far", "U1")]
    assert "stands 11.40 mm away along the copper and 1.40 mm in a straight line" in found[0].line
    assert "Shorten the track" in found[0].line
    straight = track("+3V3", (10, 10), (12, 10))
    assert rules(judge(ic("U1", 10, 10), cap("C1", 12, 10), copper=f"{round_} {straight}")) == []


def test_a_pour_joins_a_pad_by_a_spoke_that_leaves_its_middle_out():
    """The pour stops at x = 9.75, inside the 2 pads' left edges (9.7), and holds neither pad's middle:
    the way through it is the straight line, whatever way round the track goes."""
    pour = (
        '(zone (net "+3V3") (filled_polygon (layer "F.Cu") '
        "(pts (xy 5 9) (xy 9.75 9) (xy 9.75 15) (xy 5 15))))"
    )
    round_ = track("+3V3", (10, 10), (20, 10), (20, 14), (10, 14))
    parts = (ic("U1", 10, 10), cap("C1", 10, 14))
    assert rules(judge(*parts, copper=round_)) == [("far", "U1")]
    assert rules(judge(*parts, copper=f"{round_} {pour}")) == []


def test_a_capacitor_on_the_other_side_is_as_far_as_its_via():
    """Under the pin, and joined by a via 10 mm off: the way is the track to the via and back."""
    parts = (ic("U1", 10, 10), cap("C1", 10, 10, layer="B.Cu"))
    far = (
        track("+3V3", (10, 10), (20, 10))
        + '(via (at 20 10) (size 0.6) (drill 0.3) (layers "F.Cu" "B.Cu") (net "+3V3"))'
        + track("+3V3", (20, 10), (10, 10), layer="B.Cu")
    )
    found, _ = judge(*parts, copper=far)
    assert rules((found, [])) == [("far", "U1")] and "C1, on the board's other side" in found[0].line
    near = far.replace("20 10", "11 10")
    assert rules(judge(*parts, copper=near)) == []


def test_the_capacitors_way_to_the_ground_is_held():
    back = track("GND", (13.55, 10), (30, 10), (30, 10.95), (10, 10.95))
    assert rules(judge(ic("U1", 10, 10), cap("C1", 12, 10), copper=back)) == [("return", "U1")]
    short = track("GND", (13.55, 10), (13.55, 10.95), (10, 10.95))
    assert rules(judge(ic("U1", 10, 10), cap("C1", 12, 10), copper=short)) == []


def test_a_ground_pin_at_the_far_end_of_the_part_is_no_long_way():
    """A long package, its ground 12 mm below its supply: the track straight back to it holds."""
    part = ic("U1", 10, 10) | {"pads": {"1": (0, 0), "2": (0, 12), "3": (0, 1.9)}}
    assert rules(judge(part, cap("C1", 12, 10), copper=track("GND", (13.55, 10), (10, 22)))) == []


def test_an_open_supply_pin_is_the_ercs():
    assert rules(judge(ic("U1", 10, 10, rail="unconnected-(U1-VCC-Pad1)"))) == []


def test_the_way_to_a_pour_is_not_made_shorter_by_the_grounds_pin():
    """9 mm of track to a via in the pour, and the part's ground pin in the same pour 3.67 mm from the
    capacitor's pad: the way is the 9 mm less half a pad, as the pour is reached there and not before."""
    copper = (
        track("GND", (13.55, 10), (22.55, 10))
        + '(via (at 22.55 10) (size 0.6) (drill 0.3) (layers "F.Cu" "B.Cu") (net "GND"))'
        + track("GND", (10, 10.95), (9, 10.95))
        + '(via (at 9 10.95) (size 0.6) (drill 0.3) (layers "F.Cu" "B.Cu") (net "GND"))'
        + '(zone (net "GND") (filled_polygon (layer "B.Cu") (pts (xy 0 0) (xy 40 0) (xy 40 40) (xy 0 40))))'
    )
    found, _ = judge(ic("U1", 10, 10), cap("C1", 12, 10), copper=copper)
    assert rules((found, [])) == [("return", "U1")] and "reaches GND by 8.70 mm of track" in found[0].line


def test_the_nearest_capacitor_is_the_nearest_along_the_copper_in_every_line():
    """C1 stands 1.4 mm away and 30 mm of track off, C2 9.4 mm away and straight on: the nearest is C2, and
    the line names C1 too, as the one that stands by the pin and whose track goes round."""
    round_ = track("+3V3", (10, 10), (10, -5), (12, -5), (12, 10)) + track("+3V3", (10, 10), (10, 20))
    found, _ = judge(ic("U1", 10, 10), cap("C1", 12, 10), cap("C2", 10, 20), copper=round_)
    assert rules((found, [])) == [("far", "U1")]
    line = found[0].line
    assert "its nearest capacitor to GND, C2, stands 9.40 mm away, and less than 7.62 mm is asked" in line
    assert "C1 stands 1.40 mm from the pin in a straight line and 31.40 mm along the copper" in line
    assert line.endswith("Shorten the track from C1 to pin 1, or put a capacitor by pin 1")


# ---------------------------------------------------------------- whose capacitor it is


def test_2_parts_cannot_have_1_capacitor():
    found = judge(ic("U1", 10, 10), ic("U2", 10, 14), cap("C1", 12, 12))
    assert rules(found) == [("shared", "U2")] and "is the capacitor of U1" in found[0][0].line


def test_a_shared_capacitor_is_the_one_of_the_part_it_stands_nearest_to():
    """C1 stands 1.4 mm from U2's pin and 5.58 mm from U1's: it is U2's, and the line asks 1 by U1,
    whichever of the 2 the netlist names first (universal-controller v0.1: C44 between D3 and D4)."""
    for parts in ((ic("U1", 10, 10), ic("U2", 10, 16)), (ic("U2", 10, 16), ic("U1", 10, 10))):
        found = judge(*parts, cap("C1", 12, 16))
        assert rules(found) == [("shared", "U1")]
        line = found[0][0].line
        assert "U1 on +3V3 has no capacitor of its own: C1 within 7.62 mm of its pin is the" in line
        assert "is the capacitor of U2; Texas Instruments SCBA007A" in line and line.endswith("Add 1 by U1")


def test_a_capacitor_has_1_owner_in_every_line():
    """C1 is U2's, as above, and its way to the ground is long: the `return` line is U2's alone, and U1,
    which has no capacitor of its own, is told so once."""
    round_ = ((13.55, 16), (30, 16), (30, 16.95), (10, 16.95), (8, 16.95), (8, 10.95), (10, 10.95))
    back = track("GND", *round_)
    found = judge(ic("U1", 10, 10), ic("U2", 10, 16), cap("C1", 12, 16), copper=back)
    assert rules(found) == [("shared", "U1"), ("return", "U2")]
    assert [f.line for f in found[0] if "the capacitor of U1" in f.line] == []


def led(ref, x, y, value="WS2812B-2020"):
    return ic(ref, x, y, symbol=f"LED:{value}", names=("VDD", "VSS", "DIN")) | {"value": value}


def test_a_part_whose_own_datasheet_asks_for_no_capacitor_is_not_failed_by_a_general_note(tmp_path):
    """Worldsemi's WS2812B-2020, page 1: `All external electronic components including capacitors are not
    required.` 1 line for its parts on a rail, with that sentence; the project's own word comes first."""
    parts = (led("D2", 10, 10), led("D3", 10, 30), cap("C1", 40, 10))
    found, _ = judge(*parts)
    (line,) = (f.line for f in found)
    assert rules((found, []), "not judged") == [("far", "D2")]
    assert line.startswith("decoupling: not judged: far: D2, D3 (WS2812B-2020) on +3V3: ")
    assert "`All external electronic components including capacitors are not required.`" in line
    assert "WS2812B-2020 datasheet, page 1" in line and "Texas Instruments" not in line
    none = stated(tmp_path, {f"{r}.1": {"none": True, "source": SOURCE} for r in ("D2", "D3")})
    assert judge(*parts, stated=none)[0] == []
    within = stated(tmp_path, {f"{r}.1": {"within_mm": 5, "source": SOURCE} for r in ("D2", "D3")})
    assert rules(judge(*parts, stated=within)) == [("far", "D2"), ("far", "D3")]
    # another part of the family has its own document
    assert rules(judge(led("D2", 10, 10, "WS2812B"), cap("C1", 40, 10))) == [("far", "D2")]


def test_the_nearest_part_does_not_cost_another_its_capacitor():
    """C1 stands nearest to U2, and it is the only one in U1's reach; C2 is in U2's reach alone. Each part
    has 1 only when U1 takes C1: the greatest number of parts served comes before the nearest."""
    parts = (ic("U1", 10, 10), ic("U2", 10, 16), cap("C1", 12, 15), cap("C2", 12, 22))
    assert rules(judge(*parts)) == []


def test_a_capacitor_is_dealt_where_it_serves_both():
    """C1 is the nearest of both, and C2 is within U1's reach alone: U1 takes C2."""
    assert rules(judge(ic("U1", 10, 10), ic("U2", 10, 14), cap("C1", 12, 12), cap("C2", 10, 5))) == []


def test_a_capacitor_out_of_reach_is_not_dealt():
    """C2 stands 7.8 mm from each pin: C1 is then the 1 capacitor of 2 parts."""
    parts = (ic("U1", 10, 10), ic("U2", 10, 14), cap("C1", 12, 12))
    assert rules(judge(*parts, cap("C2", 18.4, 12))) == [("shared", "U2")]
    assert rules(judge(*parts, cap("C2", 17, 12))) == []


def test_a_ball_grid_has_1_for_every_2_balls():
    balls = [(f"{row}{n}", (i * 0.8, n * 0.8)) for i, row in enumerate("ABCD") for n in range(1, 5)]
    pins = [
        pin(b, "VDD" if i < 4 else "VSS", "power_in", "+3V3" if i < 4 else "GND")
        for i, (b, _) in enumerate(balls)
    ]
    grid = {
        "ref": "U1",
        "symbol": "Made:BGA",
        "value": "BGA",
        "at": (10, 10),
        "pins": pins,
        "pads": dict(balls),
    }
    found = judge(grid, cap("C1", 7, 10))
    assert rules(found) == [("shared", "U1")] and "2 are asked. Add 1" in found[0][0].line
    assert rules(judge(grid, cap("C1", 7, 10), cap("C2", 7, 12))) == []


# ---------------------------------------------------------------- ways to fool it


def test_no_capacitor():
    found = judge(ic("U1", 10, 10), cap("C1", 12, 10, rail="+5V"))
    assert rules(found) == [("missing", "U1")]
    assert "U1.1 (VCC) on +3V3 has no capacitor to GND" in found[0][0].line


@pytest.mark.parametrize(
    ("more", "why"),
    [
        ({"in_bom": False}, "C1 is excluded from the BOM"),
        ({"attr": "smd dnp"}, "C1 is marked DNP on the board"),
    ],
)
def test_a_capacitor_nobody_fits_is_none(more, why):
    found = judge(ic("U1", 10, 10), cap("C1", 12, 10, **more))
    assert rules(found) == [("missing", "U1")] and why in found[0][0].line


def test_a_resistor_on_a_capacitors_reference_is_none():
    assert rules(judge(ic("U1", 10, 10), cap("C1", 12, 10, symbol="Device:R"))) == [("missing", "U1")]


def test_a_capacitor_of_another_library_counts():
    assert judge(ic("U1", 10, 10), cap("C1", 12, 10, symbol="Mine:MLCC"))[0] == []


def test_a_capacitor_to_another_ground_is_none():
    parts = (
        ic("U1", 10, 10),
        ic("U2", 10, 40, rail="+5V", ground="GND_ISO"),
        cap("C2", 12, 40, rail="+5V", ground="GND_ISO"),
    )
    found = judge(*parts, cap("C1", 12, 10, ground="GND_ISO"))
    assert rules(found) == [("missing", "U1")]


@pytest.mark.parametrize(
    ("value", "want"), [("1p", "value"), ("9n", "value"), ("10n", None), ("0.1uF", None)]
)
def test_the_least_value(value, want):
    assert rules(judge(ic("U1", 10, 10), cap("C1", 12, 10, value=value))) == ([(want, "U1")] if want else [])


@pytest.mark.parametrize("value", ["C", "10k"])
def test_a_value_that_is_no_number_is_not_judged(value):
    found = judge(ic("U1", 10, 10), cap("C1", 12, 10, value=value))
    assert rules(found) == [] and rules(found, "not judged") == [("value", "U1")]


@pytest.mark.parametrize("ref", ["U1", "J1", "A7", "TILE"])
def test_a_part_is_read_by_its_pins_and_not_by_its_reference(ref):
    assert rules(judge(ic(ref, 10, 10), cap("C1", 30, 10))) == [("far", ref)]


@pytest.mark.parametrize(
    "more",
    [
        {"symbol": "Connector:M.2_Key_E"},
        {"footprint": "Connector_PCBEdge:M2"},
        {"symbol": "Basalt:PCIe_x16_SLOT"},
        {"footprint": "Basalt:DDR5_DIMM_288_SMT"},
    ],
)
def test_a_socket_is_held_to_a_capacitor_and_to_no_distance(more):
    """A card's socket, by a Connector library of its symbol or its footprint, or by its name in a
    project's own library under a connector's reference: the card has its own capacitors at its pins, and
    the notes the distance comes from speak of a device's pin."""
    socket = ic("J1", 10, 10) | more
    assert rules(judge(socket, cap("C1", 30, 10))) == []
    assert rules(judge(socket)) == [("missing", "J1")]


def test_a_sockets_name_under_a_chips_reference_is_a_chip():
    assert rules(judge(ic("U1", 10, 10, symbol="Mine:SLOT_DRIVER"), cap("C1", 30, 10))) == [("far", "U1")]


@pytest.mark.parametrize("name", ["VCC", "VDD", "AVDD", "VDDIO", "V_{CCA}", "V+", "DVDD33"])
def test_a_symbol_that_calls_its_supply_passive_is_read_by_the_name(name):
    part = ic("U1", 10, 10, names=(name, "GND", "A"), kinds=("passive", "passive", "passive"))
    assert rules(judge(part, cap("C1", 30, 10))) == [("far", "U1")]


@pytest.mark.parametrize("name", ["VIN", "PVIN", "VBAT", "VIN1", "3V3", "+5V", "3.3V"])
def test_an_input_rail_a_symbol_calls_passive_is_a_supply(name):
    part = ic("U1", 10, 10, names=(name, "GND", "A"), kinds=("passive", "passive", "passive"))
    assert rules(judge(part)) == [("missing", "U1")]


def test_a_header_of_the_projects_own_symbol_is_no_supply():
    """A light strip's header, in a project's library, its pins Passive: basalt's J19."""
    pins = {"names": ("+5V", "GND", "A"), "kinds": ("passive", "passive", "passive")}
    assert judge(ic("J19", 10, 10, **pins)) == ([], [])


def test_a_signal_input_named_vin_is_no_supply():
    """A converter's or a comparator's analog input: the symbol types it Input."""
    part = ic("U1", 10, 10, names=("VIN", "GND", "A"), kinds=("input", "passive", "passive"))
    assert judge(part) == ([], [])


def test_a_symbol_with_no_names_is_not_judged():
    part = ic("U1", 10, 10, names=("1", "2", "3"), kinds=("passive", "passive", "passive"))
    found = judge(part, cap("C1", 12, 10))
    assert rules(found) == [] and rules(found, "not judged") == [("missing", "U1")]


def test_a_board_with_no_ground_by_name_is_not_judged():
    part = ic("U1", 10, 10, names=("VCC", "RTN", "A"), kinds=("power_in", "passive", "input"))
    assert rules(judge(part, cap("C1", 12, 10)), "not judged") == [("missing", "U1")]


def test_a_plain_header_and_a_ground_and_a_source_are_no_supply():
    header = ic("J1", 40, 40, symbol="Connector:Conn_ARM_JTAG_SWD_10", names=("VTref", "GND", "A"))
    switch = ic("U2", 40, 10, rail="SW", names=("S", "BP", "A"), kinds=("power_in", "output", "input"))
    assert rules(judge(ic("U1", 10, 10), cap("C1", 12, 10), header, switch)) == []


def test_the_facts_name_a_supply_the_symbol_does_not():
    part = ic("U1", 10, 10, names=("PWR", "GND", "A"), kinds=("passive", "power_in", "input"))
    assert rules(judge(part)) == []
    facts = ratings.Facts("u.json", "ic", {"pins": [{"name": "PWR", "numbers": ["1"], "role": "supply"}]})
    assert rules(judge(part, facts={"U1": facts})) == [("missing", "U1")]


# ---------------------------------------------------------------- the project's own word


def stated(tmp_path, pins):
    (tmp_path / "pins.json").write_text(json.dumps({"decoupling": {"pins": pins}}), encoding="utf-8")
    return decoupling.read_stated(tmp_path)


def test_a_datasheet_that_asks_no_capacitor_is_stated_and_named_on_every_run(tmp_path):
    word = stated(tmp_path, {"U1.1": {"none": True, "source": SOURCE}})
    found, notes = judge(ic("U1", 10, 10), stated=word)
    assert found == [] and notes == [
        "decoupling: U1.1: no capacitor asked: Made Up MU1, section 9, page 31, as pins.json under "
        '"decoupling" states'
    ]


def test_a_datasheets_own_distance_comes_before_the_notes(tmp_path):
    parts = (ic("U1", 10, 10), cap("C1", 15, 10))
    close = stated(tmp_path, {"U1.1": {"within_mm": 3, "source": SOURCE}})
    found, _ = judge(*parts, stated=close)
    assert (
        rules((found, [])) == [("far", "U1")] and "less than 3.00 mm is asked; Made Up MU1" in found[0].line
    )


def stick(ref="SL", symbol="Mine:THUMBSTICK_HALL"):
    """A thumbstick's axis as a project's own symbol draws it: the ends of a potentiometer's track, or
    the supply and the ground of a Hall sensor that drops into the same pads, typed Power input."""
    return ic(ref, 10, 10, symbol=symbol, names=("Y_VCC", "Y_GND", "Y_OUT"),
              kinds=("power_in", "power_in", "output"))  # fmt: skip


@pytest.mark.parametrize("symbol", ["Mine:THUMBSTICK_HALL", "Mine:Joystick_2Axis", "Mine:POT_SLIDE_10K"])
def test_a_hand_controls_end_named_as_a_supply_is_not_judged(symbol):
    """universal-controller v0.3, SL.B1 (Y_VCC): SCBA007A speaks of a logic device's VCC pin, and nothing
    on the board says whether this pin is a sensor's supply or a resistor's end. 1 line a rail, with or
    without a capacitor on it, and no failure."""
    for more in ((cap("C1", 30, 10),), (cap("C1", 12, 10),), ()):
        found = judge(stick(symbol=symbol), *more)
        assert rules(found) == [] and rules(found, "not judged") == [("missing", "SL")]
    line = found[0][0].line
    assert line.startswith(
        f"decoupling: not judged: missing: SL.1 (Y_VCC) on +3V3: the symbol {symbol} of SL names a hand "
        "control (a stick, a potentiometer), whose pin is a sensor's supply or the end of a resistor's track"
    )
    assert line.endswith(
        '`none` for a resistor\'s end, or `within_mm`, under `pins` of pins.json under "decoupling"'
    )


def test_a_hand_controls_pin_is_judged_by_what_the_project_states(tmp_path):
    none = stated(tmp_path, {"SL.1": {"none": True, "source": SOURCE}})
    found, notes = judge(stick(), stated=none)
    assert found == [] and notes[0].startswith("decoupling: SL.1: no capacitor asked: Made Up MU1")
    within = stated(tmp_path, {"SL.1": {"within_mm": 10, "source": SOURCE}})
    assert rules(judge(stick(), cap("C1", 30, 10), stated=within)) == [("far", "SL")]
    assert rules(judge(stick(), cap("C1", 15, 10), stated=within)) == []


def test_a_hand_controls_name_under_a_chips_reference_is_a_chip():
    assert rules(judge(stick("U1"), cap("C1", 30, 10))) == [("far", "U1")]


def test_an_entry_for_no_supply_pin_fails(tmp_path):
    word = stated(tmp_path, {"U9.1": {"none": True, "source": SOURCE}})
    assert rules(judge(ic("U1", 10, 10), cap("C1", 12, 10), stated=word)) == [("missing", "U9.1")]


@pytest.mark.parametrize(
    ("entry", "why"),
    [
        ({"none": True}, "the keys none, source are asked"),
        ({"none": False, "source": SOURCE}, "none: true is asked"),
        ({"within_mm": 0, "source": SOURCE}, "within_mm"),
        ({"none": True, "source": SOURCE | {"where": "somewhere"}}, "name the page"),
        ({"none": True, "source": SOURCE | {"url": "the internet"}}, "https address"),
        ({"none": True, "source": SOURCE | {"read": "once"}}, "read"),
    ],
)
def test_a_word_with_no_document_is_refused(tmp_path, entry, why):
    with pytest.raises(ratings.Refusal, match=why):
        stated(tmp_path, {"U1.1": entry})


@pytest.mark.parametrize("name", ["pins.json", "parts.csv", "library/facts/u.json"])
def test_check_runs_the_drc_again_when_a_file_the_judgement_reads_changes(name, tmp_path):
    """`workcenter check` skips a stage whose files are as its last pass read them."""
    loader = importlib.machinery.SourceFileLoader("workcenter_cli_decoupling", str(CLI))
    cli = importlib.util.module_from_spec(importlib.util.spec_from_loader(loader.name, loader))
    sys.modules[loader.name] = cli  # its dataclasses look their module up
    loader.exec_module(cli)
    (tmp_path / "library" / "facts").mkdir(parents=True)
    before = quickloop.judgment_keys(cli, tmp_path, "")["drc"]
    (tmp_path / name).write_text("{}", encoding="utf-8")
    assert quickloop.judgment_keys(cli, tmp_path, "")["drc"] != before


# ---------------------------------------------------------------- the fixtures, through the gate

FAULTS = {
    "missing": [
        "decoupling: missing: U1.5 (VCC) on +3V3 has no capacitor to GND; ",
        "decoupling: missing: U2.5 (VCC) on +3V3 has no capacitor to GND; ",
    ],
    "far": [
        "decoupling: far: U1.5 (VCC) on +3V3 at (113.14, 109.05) on F.Cu: its nearest capacitor to GND, "
    ],
    "long": [
        "decoupling: far: U1.5 (VCC) on +3V3 at (113.14, 109.05) on F.Cu: its nearest capacitor to GND, "
    ],
    "shared": ["decoupling: shared: U2 on +3V3 has no capacitor of its own: C1 "],
    "value": [
        "decoupling: value: U1.5 (VCC) on +3V3: its capacitors to GND are C1 (1p), C2 (1p), each under 10 nF",
        "decoupling: value: U2.5 (VCC) on +3V3: its capacitors to GND are C1 (1p), C2 (1p), each under 10 nF",
    ],
    "return": ["decoupling: return: C1, the capacitor of U1.5 (VCC) on +3V3, reaches GND by "],
}


def drc(board: str, out: Path, *flags: str) -> tuple[int, dict]:
    command = [sys.executable, CLI, "drc", BOARDS / board, "--json", "--out", out]
    proc = subprocess.run([*command, *flags], capture_output=True, text=True)
    return proc.returncode, json.loads(proc.stdout)[0]


needs_kicad = pytest.mark.skipif(
    shutil.which(os.environ.get("KICAD_CLI", "kicad-cli")) is None, reason="kicad-cli is not installed"
)


@pytest.mark.engine
@needs_kicad
def test_the_sound_board_passes_strict(tmp_path):
    code, result = drc("pass-decoupling", tmp_path, "--strict")
    assert (code, result["status"], result["details"]["failures"]) == (0, "pass", [])
    own = result["details"]["decoupling"]
    assert (own["red"], own["summary"], own["failures"], own["warnings"]) == (False, "", [], [])


@pytest.mark.engine
@needs_kicad
@pytest.mark.parametrize("fault", FAULTS)
def test_each_planted_fault_fails_the_drc_gate_alone(fault, tmp_path):
    code, result = drc(f"fail-decoupling-{fault}", tmp_path)
    failures = result["details"]["failures"]
    assert code == 1 and result["status"] == "fail"
    assert result["summary"].startswith("0 errors, 0 warnings (0 unconnected, 0 parity)"), result
    assert len(failures) == len(FAULTS[fault]), failures
    assert all(line.startswith(want) for line, want in zip(failures, FAULTS[fault], strict=True)), failures
