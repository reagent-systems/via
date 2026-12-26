"""The logic-levels check (tools/logiclevels.py): each output's levels, held to the input it drives.

The first half runs the ERC gate on the fixtures of tests/boards/logic_node.py. The board with no fault
passes a strict run. KiCad's own ERC passes 5 of the 6 others. The sums of their lines, by hand, from TI's
SCES351Y (SN74LVC1G17), page 6, and SCES296AG (SN74LVC1G07), page 5:

    VT+ at 3.3 V, between 1.92 V at 3 V and 2.74 V at 4.5 V    1.92 + 0.82 x 0.3 / 1.5 = 2.08 V
    VT- at 3.3 V, between 0.89 V at 3 V and 1.51 V at 4.5 V    0.89 + 0.62 x 0.2 = 1.01 V
    supply     VOH at 1.8 V with 100 uA is VCC - 0.1 = 1.7 V, under 2.08 V
    five       VOH at 3.3 V is 3.2 V, and VIH at 5 V is 0.7 x 5 = 3.5 V
    pull-rail  1.8 V less 15 uA of leakage through 10k: 1.65 V, under 2.08 V
    divider    VOL is at most 0.3 to 0.4 V; the net joins 3.3 V through 2.2k and 10k: over 2.7 V

The second half judges netlists made here, with no engine: the levels at a supply and a load, what
pins.json and an own library may state, and each way tried to hide a fault from the check.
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
import guide  # noqa: E402
import kicadgen  # noqa: E402
import logiclevels as ll  # noqa: E402
import ratings  # noqa: E402

# The documents this file cites, by their ids in rules/references/index.json (`workcenter references rules`).
CITES = {
    "ti-sces351": "page 6: VT+, VT-, VOH and VOL of the buffer the fixtures use",
    "ti-sces296": "pages 5 and 6: VIH and VOL of the open-drain buffer",
    "raspberrypi-rp2040": "table 646: the pull-up a test states under `pulls` names as its source",
}

needs_kicad = pytest.mark.skipif(shutil.which("kicad-cli") is None, reason="kicad-cli is not installed")
needs_libs = pytest.mark.skipif(
    not (kicadgen.SYMBOL_DIR / "74xGxx.kicad_sym").is_file(), reason="KiCad's symbol libraries are not here"
)
LVC17 = "[SCES351Y datasheet, p 6]"


# ---------------------------------------------------------------- the gate on the fixtures

FAULTS = {
    "fail-logic-supply": [
        f"U1 pin 4 drives U2 pin 2 on SIG_B: a high is 1.7 V at the least at +1V8 {LVC17}; U2 reads a high "
        f"from 2.08 V at +3V3 {LVC17}: fit a level shifter"
    ],
    "fail-logic-five-volt": [
        f"U2 pin 4 drives U5 pin 2 on SIG_C: a high is 3.2 V at the least at +3V3 {LVC17}; U5 reads a high "
        "from 3.5 V at +5V [SCES296AG datasheet, p 5 and 6]: fit a level shifter"
    ],
    "fail-logic-pull-up": [
        "U3 pin 4 on WAKE_N only pulls low, and no resistor joins WAKE_N to a rail: the line never reads high"
    ],
    "fail-logic-pull-rail": [
        "U3 pin 4 releases WAKE_N into U4 pin 2: a high is 1.65 V at the least, from its pull-up to +1V8; "
        f"U4 reads a high from 2.08 V at +3V3 {LVC17}: move the pull-up to +3V3"
    ],
    "fail-logic-divider": [
        f"U1 pin 4 drives U2 pin 2 on SIG_B: a low is 2.79 V at the most at +3V3 {LVC17}; U2 reads a low up "
        f"to 1.01 V at +3V3 {LVC17}: weaken the resistor that holds the line up"
    ],
}
# A signal pulled up to 1.8 V into a part at 3.3 V whose levels nothing states: no fault is proved, so the
# line is `not judged`, a warning of a plain run and a failure with --strict.
UNKNOWN = (
    "not judged: U3 pin 4 drives U4 pin 2 on WAKE_N: a high is at most 1.8 V (its pull-up), U4 is supplied "
    "at 3.3 V (+3V3), and nothing states from what voltage it reads a high"
)


def erc(board: str, out: Path, *flags: str) -> tuple[int, dict]:
    proc = subprocess.run(
        [sys.executable, str(CLI), "erc", str(BOARDS / board), "--out", str(out), "--json", *flags],
        capture_output=True,
        text=True,
        check=False,
    )
    return proc.returncode, json.loads(proc.stdout)[0]


@needs_kicad
@pytest.mark.engine
def test_the_board_with_no_fault_holds_strictly(tmp_path):
    """This check's own part holds with --strict, and a plain run of the gate passes.
    tests/test_pins_group.py holds every line of every check on this board."""
    own = erc("pass-logic-levels", tmp_path, "--strict")[1]["details"]["logic_levels"]
    assert (own["red"], own["summary"], own["held"], own["failures"], own["warnings"]) == (
        False,
        "",
        3,
        [],
        [],
    )
    code, record = erc("pass-logic-levels", tmp_path)
    assert (code, record["status"]) == (0, "pass")
    report = json.loads((tmp_path / "logic-levels" / "report.json").read_text(encoding="utf-8"))
    assert report["held"] == [
        "U1 pin 4 on SIG_B into U2 pin 2",
        "U2 pin 4 on SIG_C into U5 pin 2",
        "U3 pin 4 on WAKE_N into U4 pin 2",
    ]


@needs_kicad
@pytest.mark.engine
@pytest.mark.parametrize("board", sorted(FAULTS))
def test_each_fault_fails_the_erc_gate_on_its_line(board, tmp_path):
    code, record = erc(board, tmp_path)
    assert (code, record["status"]) == (1, "fail")
    lines = record["details"]["failures"]
    assert lines == record["details"]["logic_levels"]["failures"]
    assert len(lines) == len(FAULTS[board])
    for line, said in zip(lines, FAULTS[board], strict=True):
        assert line.startswith(f"logic-levels: {said}")
    # KiCad's own ERC sees 1 of the 6 alone: an input whose net holds nothing but an open drain
    assert record["details"]["counts"]["error"] == (1 if board == "fail-logic-pull-up" else 0)
    do, read = guide.hint("erc", lines[0])
    assert "level shifter" in do and read == "rules/logic/README.md"


@needs_kicad
@pytest.mark.engine
def test_a_crossing_into_a_part_of_unknown_levels_is_not_judged_and_fails_strict(tmp_path):
    code, record = erc("fail-logic-unknown", tmp_path)
    own = record["details"]["logic_levels"]
    assert (code, record["status"], own["failures"]) == (0, "pass", [])
    assert len(own["warnings"]) == 2
    assert len([w for w in own["warnings"] if w.startswith(f"logic-levels: {UNKNOWN}")]) == 1
    assert "0 fail, 2 not judged" in record["summary"]
    code, record = erc("fail-logic-unknown", tmp_path, "--strict")
    assert code == 1 and record["details"]["logic_levels"]["red"]
    assert len(record["details"]["logic_levels"]["failures"]) == 2


@needs_kicad
@pytest.mark.engine
@needs_libs
@pytest.mark.parametrize("board", ["pass-logic-levels", "fail-logic-unknown", *sorted(FAULTS)])
def test_a_fixture_is_what_its_design_writes(board, tmp_path):
    d = kicadgen.load_design(BOARDS / board / "design.py")
    d.write(tmp_path)
    for name in ("logic.kicad_sch", "logic.kicad_pro"):
        assert (tmp_path / name).read_bytes() == (BOARDS / board / name).read_bytes(), name


# ---------------------------------------------------------------- netlists made here


def netlist(parts: dict, nets: dict) -> ratings.Netlist:
    """parts: reference -> (symbol, value). nets: name -> ["U1.4:output:Y", ...]."""
    made = {ref: ratings.Part(ref, value, "F", symbol, True) for ref, (symbol, value, *_) in parts.items()}
    out: dict[str, list[ratings.Node]] = {}
    for name, pins in nets.items():
        out[name] = []
        for text in pins:
            where, kind, called = (*text.split(":"), "", "")[:3]
            ref, pin = where.split(".")
            out[name].append(ratings.Node(ref, pin, called, kind or "passive", False))
            made[ref].pins[pin] = name
    return ratings.Netlist(made, out)


R = ("Device:R", "10k")
LVC = ("74xGxx:74LVC1G17", "SN74LVC1G17")
OD = ("74xGxx:74LVC1G07", "SN74LVC1G07")


def pair(driver=LVC, reader=LVC, low="+3V3", high="+3V3", pulled="", more=(), **parts) -> ratings.Netlist:
    """A driver U1 on rail `low` into a reader U2 on rail `high`, on SIG; R1 to `pulled`."""
    kind = "open_collector" if driver is OD else "output"
    nets = {
        "GND": ["U1.3:power_in", "U2.3:power_in"],
        low: ["U1.5:power_in"],
        "SIG": [f"U1.4:{kind}", "U2.2:input"],
    }
    nets.setdefault(high, []).append("U2.5:power_in")
    if pulled:
        parts.setdefault("R1", R)
        nets.setdefault(pulled, []).append("R1.1")
        nets["SIG"].append("R1.2")
    for net, pin in more:
        nets.setdefault(net, []).append(pin)
    return netlist({"U1": driver, "U2": reader, **parts}, nets)


def look(net, folder: Path, stated: dict | None = None, own: dict | None = None) -> ll.Report:
    if stated is not None:
        (folder / "pins.json").write_text(json.dumps({"logic-levels": stated}), encoding="utf-8")
    if own is not None:
        (folder / "library" / "logic").mkdir(parents=True)
        (folder / "library" / "logic" / "own.json").write_text(json.dumps(own), encoding="utf-8")
    return ll.run(net, folder, [])


def said(report: ll.Report) -> list[tuple[str, str]]:
    return [(f.status, f.rule) for f in report.findings]


def test_a_level_between_2_supplies_at_a_load_and_past_the_last_row():
    group = {
        "operating": [1.65, 3.6],
        "in": [{"supply": 2.0, "vih": 1.4, "vil": 0.5}, {"supply": 3.0, "vih": 1.8, "vil": 0.8}],
        "out": [
            {"supply": [1.65, 3.6], "voh": {"times": 1, "plus": -0.1}, "vol": 0.1, "amps": 1e-4},
            {"supply": 3.0, "voh": 2.4, "vol": 0.4, "amps": 8e-3},
        ],
    }
    assert ll.level(group, "vih", 2.5, None).volts == pytest.approx(1.6)
    # above the last row a threshold is no greater a share of the supply, and a low no lower
    assert ll.level(group, "vih", 3.6, None).volts == pytest.approx(1.8 * 3.6 / 3.0)
    assert ll.level(group, "vil", 3.6, None).volts == pytest.approx(0.8)
    assert "states no level at a supply of 4 V" in ll.level(group, "vih", 4.0, None)
    assert "states no level at a supply of 1.8 V" in ll.level(group, "vih", 1.8, None)
    assert ll.level(group, "voh", 3.3, None).volts == pytest.approx(3.2)
    assert ll.level(group, "voh", 3.3, None, 2e-3).volts == pytest.approx(2.4)
    assert "up to 8 mA, and the net takes 20 mA" in ll.level(group, "voh", 3.3, None, 0.02)
    # a share that grows with the supply says nothing past the last row
    rising = {
        **group,
        "in": [{"supply": 2.0, "vih": 1.0, "vil": 0.5}, {"supply": 3.0, "vih": 2.0, "vil": 0.8}],
    }
    assert "states no level" in ll.level(rising, "vih", 3.6, None)


@pytest.mark.parametrize(
    ("name", "volts"),
    [
        ("+3V3", 3.3), ("+1V8", 1.8), ("+5V", 5.0), ("+5VSB", 5.0), ("VDD_1V05", 1.05), ("VCC3V3", 3.3),
        ("+3.3V", 3.3), ("+12V_CPU", 12.0), ("VBUS", None), ("5V_TO_3V3", None), ("-5V", None),
        ("/power/+3V3", 3.3), ("NET1", None),
    ],
)  # fmt: skip
def test_the_voltage_in_a_rails_name(name, volts):
    assert ll.named_volts(name) == volts


def test_the_same_supply_holds_and_the_lower_one_fails(tmp_path):
    good = look(pair(), tmp_path)
    assert good.findings == [] and good.held == ["U1 pin 4 on SIG into U2 pin 2"]
    assert said(look(pair(low="+1V8"), tmp_path)) == [("fail", "high")]
    # a driver at the higher supply reads right: what its high does to the input is `ratings`' to hold
    assert look(pair(low="+5V", high="+3V3"), tmp_path).findings == []


def test_the_worst_supplies_come_from_ratings_json(tmp_path):
    """At 3.3 V the threshold of a CMOS part at 4.5 V is met; at 3.0 V to 5.5 V it is not."""
    net = pair(low="+3V3", high="+5V")
    assert look(net, tmp_path).findings == []
    span = {"+3V3": [3.0, 3.6], "+5V": [4.5, 5.5], "GND": [0, 0]}
    stated = {
        "pack": "nasa-eee-inst-002",
        "nets": {n: {"volts": v, "source": "this test"} for n, v in span.items()},
    }
    (tmp_path / "ratings.json").write_text(json.dumps(stated), encoding="utf-8")
    assert said(look(net, tmp_path)) == [("fail", "high")]


def test_an_open_drain_line_needs_a_pull_up_to_a_rail_the_reader_reads(tmp_path):
    assert look(pair(OD, low="+1V8", pulled="+3V3"), tmp_path).findings == []
    assert said(look(pair(OD, low="+1V8"), tmp_path)) == [("fail", "pull-up")]
    assert said(look(pair(OD, low="+1V8", pulled="GND"), tmp_path)) == [("fail", "pull-up")]
    assert said(look(pair(OD, low="+1V8", pulled="+1V8"), tmp_path)) == [("fail", "high")]


def test_a_pull_up_too_strong_for_the_output_is_not_judged_held(tmp_path):
    found = look(pair(OD, pulled="+3V3", R1=("Device:R", "47")), tmp_path)
    assert said(found) == [("not judged", "low")] and "raise the ohms" in found.findings[0].text


def test_a_board_that_states_no_levels_is_not_judged_and_a_crossing_is_named(tmp_path):
    maker = ("Made:UP", "MADE-UP")
    alike = look(pair(reader=maker), tmp_path)
    assert said(alike) == [("not judged", "levels")] and alike.held == []
    # a lower supply into a higher one is a line of its own: no fault until the reader's levels are known
    assert ("not judged", "crossing") in said(look(pair(driver=maker, reader=maker, low="+1V8"), tmp_path))
    # a driver nothing is known of still gives no more than its supply
    assert ("fail", "high") in said(look(pair(driver=maker, low="+1V8"), tmp_path))


def test_a_rail_with_no_voltage_is_named_and_can_be_stated(tmp_path):
    net = pair(low="VSYS", high="VSYS")
    assert said(look(net, tmp_path)) == [("not judged", "rail")]
    stated = {"nets": {"VSYS": {"volts": [3.0, 4.2], "source": "the cell's datasheet"}}}
    assert look(net, tmp_path, stated).findings == []


def test_a_supply_pin_a_symbol_names_otherwise_is_the_parts_only_one(tmp_path):
    """KiCad's TCA9534 names VDD what TI's datasheet names VCC; 0.7 of 5 V is above a 3.3 V pull-up."""
    net = netlist(
        {"U1": ("I:TCA9534", "TCA9534"), "R1": R},
        {
            "GND": ["U1.8:power_in:GND"],
            "+5V": ["U1.16:power_in:VDD"],
            "+3V3": ["R1.1"],
            "SCL": ["U1.14:input:SCL", "R1.2"],
        },
    )
    found = look(net, tmp_path)
    assert said(found) == [("fail", "high")] and "from 3.5 V at +5V" in found.findings[0].text


def test_a_direction_the_firmware_never_uses_is_stated(tmp_path):
    """An RP2040 at 1.8 V and an ESP32 module at 3.3 V: each pin may drive, and only 1 way holds."""
    net = netlist(
        {"U1": ("M:RP2040", "RP2040"), "U2": ("M:ESP", "ESP32-WROOM-32E")},
        {
            "GND": ["U1.57:power_in", "U2.1:power_in"],
            "+1V8": ["U1.1:power_in:IOVDD"],
            "+3V3": ["U2.2:power_in:VDD"],
            "SIG": ["U1.2:bidirectional:GPIO0", "U2.25:bidirectional:IO0"],
        },
    )
    found = look(net, tmp_path)
    assert said(found) == [("not judged", "direction")]
    assert '"U1.2": {"role": "input"' in found.findings[0].text
    stated = {"pins": {"U1.2": {"role": "input", "source": "the firmware's pin plan"}}}
    assert look(net, tmp_path, stated).findings == []


def test_a_pull_up_inside_a_part_is_stated_with_its_ohms(tmp_path):
    net = netlist(
        {"U1": ("M:BQ", "BQ25895"), "U2": ("M:RP2040", "RP2040")},
        {
            "+3V3": ["U2.1:power_in:IOVDD"],
            "INT": ["U1.7:open_collector:~{INT}", "U2.38:bidirectional:GPIO26/ADC0"],
        },
    )
    assert said(look(net, tmp_path)) == [("fail", "pull-up")]
    pull = {"pin": "U2.38", "ohms": 80e3, "source": "RP2040 Datasheet, table 646"}
    assert look(net, tmp_path, {"pulls": {"INT": pull}}).findings == []
    # 2 uA of leakage through 1 Mohm: the pull-up is too weak
    assert ("fail", "high") in said(look(net, tmp_path, {"pulls": {"INT": {**pull, "ohms": 1e6}}}))
    with pytest.raises(ratings.Refusal, match="U2.1 is on"):
        look(net, tmp_path, {"pulls": {"INT": {**pull, "pin": "U2.1"}}})


def test_what_the_datasheets_leave_open_is_the_owners_to_accept_and_nothing_else(tmp_path):
    """At the current of the translator's pull-up the ESP32 module's datasheet states its low at 28 mA alone,
    0.495 V, and the translator reads one up to 0.15 V."""
    net = netlist(
        {"U1": ("M:ESP", "ESP32-WROOM-32E"), "U2": ("M:TXS", "TXS0104E")},
        {
            "+3V3": ["U1.2:power_in:VDD", "U2.14:power_in:V_{CCB}"],
            "TX": ["U1.35:output:TXD0/IO1", "U2.13:bidirectional:B1"],
        },
    )
    stated = {"pins": {"U1.35": {"role": "output", "source": "x"}}}
    assert ("not judged", "low") in said(look(net, tmp_path, stated))
    words = {"why": "the low at 0.3 mA was measured", "by": "the owner's decision of 2026-12-24"}
    stated["accepted"] = [{"net": "TX", "state": s, **words} for s in ("high", "low")]
    done = look(net, tmp_path, stated)
    assert not [f for f in done.findings if f.net == "TX" and f.rule in ("high", "low")]
    assert any(n.startswith("accepted: ") for n in done.notes)
    # an entry never covers a failure, and one with nothing left open fails
    lies = look(pair(low="+1V8"), tmp_path, {"accepted": [{"net": "SIG", "state": "high", **words}]})
    assert said(lies) == [("fail", "high"), ("fail", "accepted")]


def translated(modem: dict[str, str], esp: str = "ESP32-S3-MINI-1U") -> ratings.Netlist:
    """A module U5 on +3V3 behind a TXS0104E U4 from a modem U3 on +1V8. `modem`: a channel of the
    translator -> the type the modem's symbol gives the pin on its A side."""
    nets = {
        "GND": ["U3.3:power_in:GND", "U4.7:power_in:GND", "U5.1:power_in:GND"],
        "+1V8": ["U3.29:power_out:VDD_EXT", "U4.1:power_in:V_{CCA}", "U4.8:input:OE"],
        "+3V3": ["U4.14:power_in:V_{CCB}", "U5.3:power_in:3V3"],
    }
    for ch, kind in modem.items():
        nets[f"MDM{ch}"] = [f"U3.3{ch}:{kind}:M{ch}", f"U4.{int(ch) + 1}:bidirectional:A{ch}"]
        nets[f"ESP{ch}"] = [f"U4.{14 - int(ch)}:bidirectional:B{ch}", f"U5.1{ch}:bidirectional:IO1{ch}"]
    parts = {"U3": ("M:MODEM", "MODEM"), "U4": ("M:TXS", "TXS0104E"), "U5": ("M:ESP", esp)}
    return netlist(parts, nets)


def test_the_driver_of_a_net_behind_a_translator_is_the_part_on_its_other_side(tmp_path):
    """What the modem gives on A1 the translator gives on B1, into the module. The module is said to drive
    the 1 net alone whose far side the modem reads."""
    found = look(translated({"1": "output", "2": "input"}), tmp_path)
    lines = [f.line for f in found.findings if f.rule in ("high", "low")]
    assert len(lines) == 2 and all("U5 pin 12 (IO12) drives U4 pin 12 (B2) on ESP2" in ln for ln in lines)
    assert not any("ESP1" in ln for ln in lines)
    assert "U4 pin 13 (B1) on ESP1 into U5 pin 11 (IO11)" in found.held
    # what the project states of the pin comes first
    stated = {"pins": {"U4.13": {"role": "io", "source": "the firmware turns the line round"}}}
    assert any("ESP1" in f.line for f in look(translated({"1": "output"}), tmp_path, stated).findings)


def test_2_pins_that_may_each_drive_are_not_said_to(tmp_path):
    """With nothing known of the far side, the line says what holds where the module drives."""
    found = look(translated({"1": "bidirectional"}), tmp_path)
    lines = [f.line for f in found.findings if f.rule in ("high", "low")]
    assert lines and all(
        ln.startswith("logic-levels: not judged: where U5 pin 11 (IO11) drives U4 pin 13 (B1)")
        for ln in lines
    )


def test_a_level_is_said_at_the_load_its_table_names(tmp_path):
    """ESP32-S3-MINI-1 v1.7, table 6-3: VOH and VOL `are measured using high-impedance load` (note 2, page
    28); 28 mA is the typical current at 0.495 V. No line reads 40 mA beside 2.64 V as the table's own load,
    and none names the translator as the cure for its own levels."""
    found = look(translated({"2": "input"}), tmp_path)
    high, low = (next(f.line for f in found.findings if f.rule == r) for r in ("high", "low"))
    assert "a high is 2.64 V at the least" in high
    assert "the datasheet states that level with a high-impedance load, and the net takes 0 A" in high
    assert "a low is 0.495 V at the most" in low
    # (3.3 - 0.495) V through 10 kohm is 280.5 uA, and the translator's pin leaks 2 uA
    assert "that level at 28 mA, a typical current, and the net takes 283 uA" in low
    assert not [ln for ln in (high, low) if "level shifter" in ln or "40 mA" in ln]


def test_a_table_that_names_no_load_is_not_said_to_name_one(tmp_path):
    found = look(translated({"2": "input"}, "ESP32-WROOM-32E"), tmp_path)
    (high,) = (f.line for f in found.findings if f.rule == "high")
    assert "the datasheet states that level and names no load for it, and the net takes 0 A" in high


# ---------------------------------------------------------------- ways to hide a fault


@pytest.mark.parametrize(
    "resistor", [("Device:R", "10k"), ("Other:RES_0603", "10k"), ("Mine:THING", "10k")], ids=str
)
def test_a_pull_up_counts_whatever_library_drew_it(resistor, tmp_path):
    assert look(pair(OD, pulled="+3V3", R1=resistor), tmp_path).findings == []


def test_a_resistor_renamed_is_still_one(tmp_path):
    net = pair(OD, more=[("+1V8", "X9.1"), ("SIG", "X9.2")], X9=("Device:R", "10k"))
    assert said(look(net, tmp_path)) == [("fail", "high")]


def test_a_chip_renamed_as_another_part_is_judged(tmp_path):
    """U1 written as Q7, with its own power pins: its reference does not make it a transistor."""
    net = netlist(
        {"Q7": LVC, "U2": LVC},
        {
            "+1V8": ["Q7.5:power_in"],
            "+3V3": ["U2.5:power_in"],
            "SIG": ["Q7.4:output", "U2.2:input"],
        },
    )
    assert said(look(net, tmp_path)) == [("fail", "high")]


def test_a_symbol_that_types_no_pin_is_not_passed_over(tmp_path):
    net = netlist(
        {"U1": ("Mine:CHIP", "X-CHIP"), "U2": LVC},
        {
            "+1V8": ["U1.5:power_in"],
            "+3V3": ["U2.5:power_in"],
            "SIG": ["U1.4:passive", "U2.2:input"],
        },
    )
    found = look(net, tmp_path)
    assert ("not judged", "levels") in said(found) and "U1 (X-CHIP)" in found.findings[0].text


def test_a_pull_up_not_fitted_or_not_bought_pulls_nothing(tmp_path):
    text = (
        "<export><components>"
        '<comp ref="U1"><value>SN74LVC1G07</value><libsource lib="74xGxx" part="74LVC1G07"/></comp>'
        '<comp ref="U2"><value>SN74LVC1G17</value><libsource lib="74xGxx" part="74LVC1G17"/></comp>'
        '<comp ref="R1"><value>10k</value><libsource lib="Device" part="R"/><property name="{}"/></comp>'
        "</components><nets>"
        '<net name="+3V3"><node ref="U1" pin="5" pintype="power_in"/>'
        '<node ref="U2" pin="5" pintype="power_in"/>'
        '<node ref="R1" pin="1" pintype="passive"/></net>'
        '<net name="SIG"><node ref="U1" pin="4" pintype="open_collector"/>'
        '<node ref="U2" pin="2" pintype="input"/>'
        '<node ref="R1" pin="2" pintype="passive"/></net></nets></export>'
    )
    for flag in ("dnp", "exclude_from_bom"):
        found = look(ratings.read_netlist(text.replace("{}", flag)), tmp_path)
        assert said(found) == [("fail", "pull-up")], flag
    assert "R1 is out of the BOM" in found.findings[0].text
    assert look(ratings.read_netlist(text.replace("{}", "Sheetname")), tmp_path).findings == []


def test_a_series_resistor_out_of_the_bom_is_not_passed_over(tmp_path):
    net = netlist(
        {"U1": LVC, "U2": LVC, "R1": ("Device:R", "33")},
        {
            "+1V8": ["U1.5:power_in"],
            "+3V3": ["U2.5:power_in"],
            "A": ["U1.4:output", "R1.1"],
            "B": ["R1.2", "U2.2:input"],
        },
    )
    assert said(look(net, tmp_path)) == [("fail", "high")]
    net.parts["R1"].in_bom = False
    found = look(net, tmp_path)
    assert said(found) == [("not judged", "value")] and "R1 joins A to B" in found.findings[0].text


@pytest.mark.parametrize("role", ["analog", "unused", "output"])
def test_a_statement_a_datasheet_contradicts_fails(role, tmp_path):
    found = look(pair(low="+1V8"), tmp_path, {"pins": {"U2.2": {"role": role, "source": "a lie"}}})
    assert said(found) == [("fail", "statement"), ("fail", "high")]


def test_a_project_cannot_write_other_levels_for_a_part_via_holds(tmp_path):
    source = {"document": "a lie", "read": "2026-12-24", "second_reader": "no"}
    pins = [
        {"role": "input", "numbers": ["2"], "in": [{"vih": 0.1, "vil": 0.05}], "page": 1},
        {"role": "output", "numbers": ["4"], "out": [{"voh": 9, "vol": 0}], "page": 1},
    ]
    own = {"parts": [{"values": ["SN74LVC1G17"], "source": source, "pins": pins}]}
    found = look(pair(low="+1V8"), tmp_path, own=own)
    assert said(found) == [("fail", "high")] and any("are not read" in n for n in found.notes)


def test_a_projects_own_levels_are_read_for_a_part_via_lacks(tmp_path):
    source = {"document": "X-CHIP datasheet", "read": "2026-12-24", "second_reader": "no"}
    pins = [{"role": "input", "numbers": ["2"], "in": [{"vih": 1.2, "vil": 0.4}], "page": 3}]
    own = {"parts": [{"values": ["X-CHIP"], "source": source, "pins": pins}]}
    assert look(pair(low="+1V8", reader=("Mine:CHIP", "X-CHIP")), tmp_path, own=own).findings == []


def test_a_rails_name_and_a_stated_voltage_that_disagree_are_named(tmp_path):
    stated = {"nets": {"+1V8": {"volts": [3.2, 3.4], "source": "a lie"}}}
    assert said(look(pair(low="+1V8"), tmp_path, stated)) == [("not judged", "statement")]


@pytest.mark.parametrize(
    ("stated", "why"),
    [
        ({"net": {}}, "`net` is no key here"),
        ({"nets": {"NOPE": {"volts": [1, 2], "source": "x"}}}, "the schematic has no such net"),
        ({"nets": {"+3V3": {"volts": [3, 3.6]}}}, "`source` is missing"),
        ({"pins": {"U9.1": {"role": "analog", "source": "x"}}}, "is no pin of the schematic"),
        ({"pins": {"U1.4": {"role": "quiet", "source": "x"}}}, "role: one of"),
        ({"pins": {"U1.*": {"role": "input", "source": "x"}}}, "`analog` or `unused` alone"),
        ({"accepted": [{"net": "SIG", "state": "low", "why": "x", "by": "me"}]}, "the owner's decision of"),
    ],
)  # fmt: skip
def test_a_logic_json_the_check_does_not_take_is_refused(stated, why, tmp_path):
    with pytest.raises(ratings.Refusal, match=why):
        look(pair(), tmp_path, stated)


def test_vias_table_is_whole_and_no_part_stands_in_it_twice():
    entries = ll.read_table(ll.TABLE)
    names = [p.rstrip("*") for e in entries for p in e.data["mpns"]]
    assert len(names) == len(set(names))
    for name in names:
        part = ratings.Part("U1", name, "", "L:S", True)
        assert ll.entry_for(entries, part, name) is not None
        assert ll.entry_for(entries, part, "") is not None
