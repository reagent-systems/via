"""The blocks of a small battery product (tools/blocks_battery.py), each on its fixture board
(tests/boards/block_battery.py): the sums by hand, the refusal of the board with 1 number changed, the
placement by the block's own rules, and the ratings of what it built.

The sums of the fixtures, by hand, with the page each number stands on:

    protect   TI SLUSBU9I: OVP 4.275 V + 20 mV = 4.295 V, under the cell's 4.3 V; UVP 2.8 V - 50 mV =
              2.75 V, over its 2.5 V (pages 3 and 6). 2 CSD17313Q2 of 42 mohm at the most (TI SLPS260E
              page 3): 2 x 0.042 x 0.5 A = 42 mV, under VOCD at the least, 0.1 - 0.015 = 85 mV (pages 3
              and 6, section 9.2.2 on page 19). 1.5 A gives 126 mV and trips it. The discharge trips from
              0.085 / 0.084 = 1.012 A, and by 0.115 / 0.062 = 1.855 A with the typical 31 mohm: the cell's
              3 A is over it.
    shunt     TI SBOS741H: the INA180A4's gain is 200 (page 4); VSP is VS - 0.03 V (page 8), so the
              output's top is the least of the ADC's 3.3 V and 3.135 - 0.03 = 3.105 V. 2 A x 5 mohm x 200 =
              2.0 V (equation 2, page 22); 2^2 x 0.005 = 20 mW (equation 1); 0.2 A x 5 mohm x 200 = 0.2 V,
              over VSN's 5 mV (equation 3); 0.2 A x 5 mohm = 1 mV across the resistor, of which the offset,
              500 uV, is 50 %. 4 A gives 4.0 V, over 3.105 V.
    switch    TI SLVSDW8B: RON at the most is 0.2 ohm at VIN = 1.8 V, the greatest row at or under 3.135 V
              (page 6): 0.5^2 x 0.2 = 50 mW, TJ = 60 + 183 x 0.05 = 69.15 C (page 5; equation 12, page
              20). Slew = 150 mA / 47 uF = 3.191 mV/us (equation 5, page 18); CT = 1900 / 3.191 = 595 pF
              (equation 6; SRON of the 3.6 V row, page 7), the datasheet's own 594 pF; the stock's least
              over it is 1 nF: 47 uF x 1900 / 1000 pF = 89.3 mV/us x uF = 89.3 mA.
    ntc       Vishay 29056, page 1: 10 kohm, B25/85 3435 K. The middle of -20 C to 60 C is 20 C:
              10k x exp(3435 x (1/293.15 - 1/298.15)) = 12.17 kohm; the stock's nearest is 12k. At 25 C the
              code is 4095 x 10 / 22 = 1861. It dissipates 3.465^2 / (4 x 12k) = 250 uW at the most.
    guard     Vishay 28747: IR >= 0.5 / 0.7 = 0.714 A, so 0.75 A (page 1), whose pre-arcing I2t is
              0.0020 A2s (page 4); 22 uF charged to 4.2 V through 0.5 ohm is 22e-6 x 17.64 / 1 =
              0.000388 A2s, 19.4 % of it, under the block's 30 % for a pulse at every plug-in.
              Diodes DS36196: RDS(on) 0.1 ohm at the most at VGS = -2.5 V, the greatest row
              at or under 3.0 V (page 2): 0.5 A x 0.1 = 50 mV. Vishay 85881, page 2: SMF5V0A stands off 5 V
              and clamps at 9.2 V, under 12 V and over 6 V.
    sensor    TI SNOSD82D: ADD0 on ground is 1001000, 0x48 (page 21). The bus is the I2C block's: 2.2k,
              as tests/test_blocks_i2c.py works out for 100 pF.
    display   the switch's sums at 50 mA: 0.05^2 x 0.2 = 0.5 mW, 60.09 C. Slew = 0.1 A / 4.7 uF =
              21.28 mV/us; CT = 1900 / 21.28 = 89.3 pF, under the row's least of 100 pF; the stock's
              least over it is 1 nF.
"""

from __future__ import annotations

import json
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

import pytest
from conftest import engine

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools"))
sys.path.insert(0, str(ROOT / "tests" / "boards"))
sys.dont_write_bytecode = True  # no __pycache__ beside block_battery.py: a test lists the folders there

import blocks  # noqa: E402
import kicadgen  # noqa: E402
import placer  # noqa: E402
import ratings  # noqa: E402

CITES = {
    "ti-sbos741h": "pages 4 and 8; equations 1, 2 and 3, page 22",
    "ti-slvsdw8b": "pages 5, 6 and 7; equations 5 and 6, page 18; equation 12, page 20",
    "ti-slusbu9": "pages 3 and 6; section 9.2.2, page 19",
    "ti-slps260": "page 3",
    "ti-snosd82d": "page 21",
    "ti-slva139": "figure 3, page 2",
    "vishay-28747": "pages 1 and 4",
    "vishay-29056": "page 1",
    "vishay-85881": "page 2",
    "diodes-ds36196": "page 2",
}
CLI = ROOT / "tools" / "workcenter"
BOARDS = ROOT / "tests" / "boards"

needs_libs = pytest.mark.skipif(
    not (kicadgen.SYMBOL_DIR / "Device.kicad_sym").is_file(),
    reason="KiCad symbol libraries are not installed",
)
NAMES = ("protect", "shunt", "switch", "ntc", "guard", "swd", "sensor", "display")


def build(name: str, **kwargs):
    import block_battery

    return block_battery.build(name, **kwargs)


def sums(name: str) -> str:
    return "\n".join(build(name).block.sums)


def refs_of(d) -> dict[str, tuple[str, dict]]:
    return {p.ref: (p.value, p.nets) for p in d.parts}


# What each faulty board is refused with: the start of the 1 line, and a text the line holds.
REFUSALS = {
    "protect": (
        "protect U1: 2 x 42 mohm x 1.5 A = 126 mV, and VOCD is 0.1 V - 0.015 V = 85 mV at the least: the "
        "product's greatest current would trip the protector [TI SLUSBU9I, section 9.2.2, page 19",
        "SLPS260E, section 5.1",
    ),
    "shunt": (
        "shunt U1: no stocked amplifier and resistor read 200 mA to 4 A on 3.105 V: INA180A4IDBVR with "
        "WSKW06125L000FEA: 4 A x 5 mohm x 200 = 4 V, over 3.105 V [TI SBOS741H, equations 1, 2 and 3, "
        "page 22",
        "VSP, MAX, VS - 0.03 V, page 8",
    ),
    "switch": (
        "switch U1: the load of 2.5 A is over 2 A [TI SLVSDW8B, section 7.1, Absolute Maximum Ratings, IMAX, "
        "page 5]",
        "page 5",
    ),
    "ntc": ("ntc TH1: 2 temperatures of (30, 31) read 1 code with 10k on 4 bits", "4 bits"),
    "guard": (
        "guard D1: no stocked clamp stands off 4.2 V and clamps under 6 V: SMF5V0A-E3-08 clamps at 9.2 V, "
        "over the 6 V the parts behind take",
        "9.2 V",
    ),
    "swd": ("swd J1: 5 test pads are asked and refs['pads'] names 2", "names 2"),
    "sensor": (
        "sensor U1: TMP117AIDRVR answers at 0x48, 0x49, 0x4A, 0x4B, not at 0x50 [TI SNOSD82D, section "
        "7.5.3.1.2",
        "page 21",
    ),
    "display": ("display J1: contact '11' is none of 1 to 10", "10 contacts at 0.5 mm"),
}


@needs_libs
@pytest.mark.parametrize("name", NAMES)
def test_the_board_with_1_number_changed_is_refused_on_1_line(name):
    with pytest.raises(blocks.Refused) as exc:
        build(name, fault=True)
    line = str(exc.value)
    start, held = REFUSALS[name]
    assert line.startswith(start), line
    assert held in line and "\n" not in line


@needs_libs
def test_protect_holds_the_thresholds_to_the_cell_and_the_transistors_to_the_current():
    d = build("protect")
    text = "\n".join(d.block.sums)
    assert "U1: OVP = 4.275 V + 0.02 V = 4.295 V, within the cell's greatest voltage, 4.3 V" in text
    assert "U1: UVP = 2.8 V - 0.05 V = 2.75 V, within the cell's least voltage, 2.5 V" in text
    assert "Q1, Q2: 2 x 42 mohm x 500 mA = 42 mV, and VOCD is 0.1 V - 0.015 V = 85 mV at the least" in text
    assert (
        "the discharge trips from 1.01 A, at 42 mohm a transistor, and by (0.1 V + 0.015 V) / (2 x 31 mohm) "
        "= 1.85 A with the typical, the datasheet's least being unprinted; the cell gives 3 A" in text
    )
    parts = refs_of(d)
    assert parts["R1"] == ("330", {"1": "CELL+", "2": "U1_BAT"})
    assert parts["C1"] == ("100n", {"1": "U1_BAT", "2": "CELL-"})
    assert parts["R2"] == ("2.2k", {"1": "U1_VM", "2": "GND"})
    assert parts["U1"][1] == {"5": "U1_BAT", "4": "CELL-", "6": "U1_VM", "2": "U1_COUT", "3": "U1_DOUT"}
    # back to back: the 2 drains meet, each source on its own side of the minus line
    q1, q2 = parts["Q1"][1], parts["Q2"][1]
    assert q1["3"] == "U1_DOUT" and q2["3"] == "U1_COUT"
    assert (
        {q1[n] for n in ("1", "2", "5", "6", "8")} == {q2[n] for n in ("1", "2", "5", "6", "8")} == {"U1_MID"}
    )
    assert {q1[n] for n in ("4", "7")} == {"CELL-"} and {q2[n] for n in ("4", "7")} == {"GND"}
    assert [(r.value, r.qty) for r in d.block.rows] == [
        ("BQ29700", 1), ("330", 1), ("2.2k", 1), ("100n", 1), ("CSD17313Q2", 2),
    ]  # fmt: skip
    nets = d.block.ratings["nets"]
    assert nets["CELL+"]["volts"] == [2.5, 4.3] and nets["CELL-"]["volts"] == pytest.approx([-0.115, 0.115])


@needs_libs
def test_protect_holds_the_cell_to_the_latest_trip_not_the_earliest():
    """A cell that gives 1.2 A carries up to 1.85 A before the BQ29700 opens 2 typical transistors: the
    block took it while it held the cell to the earliest trip, 1.01 A."""
    import block_battery

    cell = blocks.Cell(volts=(2.5, 4.3), charge_amps=0.5, discharge_amps=1.2, source="a cell of 1.2 A")
    d = block_battery.board("t")
    with pytest.raises(blocks.Refused) as exc:
        blocks.protect(d, cell=cell, amps=0.5, nets=("CELL+", "CELL-", "GND"), stock=block_battery.STOCK,
                       facts=block_battery.FACTS, sch_at=(50.8, 50.8))  # fmt: skip
    assert str(exc.value).startswith(
        "protect U1: the discharge trips from 1.01 A, at 42 mohm a transistor, and by (0.1 V + 0.015 V) / "
        "(2 x 31 mohm) = 1.85 A with the typical, the datasheet's least being unprinted: over the 1.2 A the "
        "cell gives"
    ), str(exc.value)
    fits = blocks.Cell(volts=(2.5, 4.3), charge_amps=0.5, discharge_amps=1.9, source="a cell of 1.9 A")
    blocks.protect(block_battery.board("t"), cell=fits, amps=0.5, nets=("CELL+", "CELL-", "GND"),
                   stock=block_battery.STOCK, facts=block_battery.FACTS, sch_at=(50.8, 50.8))  # fmt: skip


@needs_libs
def test_protect_does_not_judge_the_on_resistance_at_the_gate_a_run_down_cell_gives():
    """The drops are worked out at RDS(on) MAX at VGS = 3 V, and the BQ29700's 3.4 V is at a cell of 3.8 V;
    near UVP, 2.75 V, the gates get about the cell's own voltage: not judged, with the typical's trip."""
    unjudged = build("protect").block.ratings["not_judged"]
    low = unjudged["Q1, Q2: the on-resistance at heat and at a low gate"]
    assert low["parts"] == ["Q1", "Q2"]
    assert low["why"].endswith(
        "U1 drives the gates to 3.4 V at the least only at a cell of 3.8 V, while the cell runs down to "
        "2.75 V"
    )
    assert unjudged["Q1, Q2: the discharge trip"]["why"] == (
        "under the typical 31 mohm, which CSD17313Q2's datasheet does not bound from below, the discharge "
        "trips over 1.85 A"
    )


# CSD17313Q2's curves as `workcenter curve` reads them from SLPS260E (sha256 a833a4cc...), 2026-12-16:
# figure 8, page 6, frame 93.90,547.82,281.37,680.66, x lin:-75:175, y lin:0.6:1.8, path #175 (VGS = 4.5 V);
# figure 7, page 5, frame 344.55,164.10,532.71,297.46, x lin:0:10, y lin:0:80 mohm, path #49 (TC = 25 C).
# RthetaJA 67 C/W at the most and TJ 150 C: section 5.2 and the Absolute Maximum Ratings, page 3 and 1.
HOT = {
    "gate_volts": 4.5,
    "share": [[-55, 0.794], [-25, 0.875], [25, 1.0], [75, 1.218], [125, 1.428], [150, 1.549]],
    "figure": "figure 8, normalized on-state resistance vs temperature, ID = 4 A",
    "page": 6,
}
GATE = {
    "celsius": 25,
    "ohms": [[2.2, 0.0649], [2.4, 0.0447], [2.6, 0.0378], [2.8, 0.0341], [3.0, 0.0314], [3.4, 0.0292],
             [4.0, 0.0271], [4.5, 0.026], [8.0, 0.0241]],
    "figure": "figure 7, on-state resistance vs gate-to-source voltage, TC = 25 C, ID = 4 A",
    "page": 5,
}  # fmt: skip
THERMAL = {"junction_max": 150, "theta_ja": 67, "page": [1, 3]}


def curved_facts(tmp_path: Path, **keys) -> Path:
    """The fixture's facts, CSD17313Q2's with `keys` added."""
    import block_battery

    folder = tmp_path / "facts"
    shutil.copytree(block_battery.FACTS, folder)
    path = folder / "ti-csd17313q2.json"
    path.write_text(json.dumps(json.loads(path.read_text(encoding="utf-8")) | keys), encoding="utf-8")
    return folder


def protect_with(facts: Path, amps: float = 0.5):
    import block_battery

    return blocks.protect(block_battery.board("t"), cell=block_battery.CELL, amps=amps,
                          nets=("CELL+", "CELL-", "GND"), stock=block_battery.STOCK, facts=facts,
                          sch_at=(50.8, 50.8))  # fmt: skip


@needs_libs
def test_protect_judges_the_on_resistance_at_heat_from_the_maker_s_curve(tmp_path):
    """With figure 8 and the part's RthetaJA the block holds the drop at the hottest the BQ29700 runs, 85 C,
    plus the transistor's own heat; the low gate stays not judged, now with the least VGS figure 7 lets the
    drop hold at; the trip has no least RDS(on) to stand on, as before."""
    block = protect_with(curved_facts(tmp_path, rds_on_celsius=HOT, rds_on_gate=GATE, thermal=THERMAL))
    unjudged = block.ratings["not_judged"]
    assert sorted(unjudged) == ["Q1, Q2: the discharge trip", "Q1, Q2: the on-resistance at a low gate"]
    text = "\n".join(block.sums)
    assert (
        "Q1, Q2: at 85 C ambient and 2 x 67 C/W x 13.3 mW of its own, 86.8 C: figure 8 gives 1.27 x" in text
    )
    assert "2 x 42 mohm x 1.27 x 500 mA = 53.2 mV, under VOCD's 85 mV at the least" in text
    assert "page 6" in text
    low = unjudged["Q1, Q2: the on-resistance at a low gate"]["why"]
    said = "the drop at 86.8 C stays under 85 mV down to VGS = 2.4 V on figure 7 (page 5, typical, at 25 C)"
    assert said in low


@needs_libs
def test_protect_without_the_part_s_heating_leaves_the_heat_not_judged(tmp_path):
    """The curve alone gives no temperature over the ambient: with no RthetaJA the entry stays as before."""
    block = protect_with(curved_facts(tmp_path, rds_on_celsius=HOT, rds_on_gate=GATE))
    unjudged = block.ratings["not_judged"]
    assert sorted(unjudged) == [
        "Q1, Q2: the discharge trip", "Q1, Q2: the on-resistance at heat and at a low gate",
    ]  # fmt: skip
    why = unjudged["Q1, Q2: the on-resistance at heat and at a low gate"]["why"]
    assert why.endswith("page 6) and no thermal theta_ja, so its own heat over the ambient is not known")


@needs_libs
def test_protect_refuses_a_drop_the_hot_on_resistance_pushes_past_the_trip(tmp_path):
    hot = {**HOT, "share": [[25, 1.0], [75, 1.9], [125, 2.4]]}
    with pytest.raises(blocks.Refused) as exc:
        protect_with(curved_facts(tmp_path, rds_on_celsius=hot, rds_on_gate=GATE, thermal=THERMAL))
    said = str(exc.value)
    assert said.startswith("protect U1: Q1, Q2: at 85 C ambient") and "\n" not in said
    assert "would trip the protector" in said and "figure 8, normalized on-state resistance" in said
    assert "page 6" in said


@needs_libs
@pytest.mark.parametrize(
    "share", [[[100, 1.323], [125, 1.428], [150, 1.549]], [[30, 1.02], [75, 1.218], [150, 1.549]]]
)
def test_protect_refuses_a_curve_that_starts_past_25_c_or_the_ambient(tmp_path, share):
    """A curve cut short below (figure 8 from 100 C) once read its first point at 25 C and at the ambient,
    a share of 1.0 at heat: 0.9 A then passed a pair the whole curve trips at 97.1 mV."""
    first = share[0][0]
    hot = {**HOT, "share": share}
    with pytest.raises(blocks.Refused) as exc:
        protect_with(curved_facts(tmp_path, rds_on_celsius=hot, thermal=THERMAL), amps=0.9)
    said = str(exc.value)
    assert f"figure 8, normalized on-state resistance vs temperature, ID = 4 A starts at {first} C" in said
    assert "give its points from 25 C" in said and "\n" not in said
    with pytest.raises(blocks.Refused, match="97.1 mV, over VOCD's 85 mV"):
        protect_with(curved_facts(tmp_path / "whole", rds_on_celsius=HOT, thermal=THERMAL), amps=0.9)


@needs_libs
def test_protect_says_the_curve_s_gate_voltage_where_it_differs_from_the_max_s(tmp_path):
    block = protect_with(curved_facts(tmp_path, rds_on_celsius=HOT, thermal=THERMAL))
    assert "page 6 (drawn at VGS = 4.5 V, its share taken for the MAX at 3 V)" in "\n".join(block.sums)


@needs_libs
def test_protect_marks_the_heat_line_as_the_facts_to_fill_and_the_others_not(tmp_path):
    """The heat line without the curve or theta_ja is bounded by the maker's figure 8 and section 5.2: it
    carries `fill`, so `workcenter ratings` refuses the owner's acceptance of it."""
    unjudged = protect_with(curved_facts(tmp_path)).ratings["not_judged"]
    assert unjudged["Q1, Q2: the on-resistance at heat and at a low gate"]["fill"] == (
        "CSD17313Q2's rds_on_celsius (its normalized RDS(on) against temperature) and thermal theta_ja"
    )
    assert "fill" not in unjudged["Q1, Q2: the discharge trip"]
    judged = protect_with(curved_facts(tmp_path / "hot", rds_on_celsius=HOT, thermal=THERMAL))
    assert all("fill" not in entry for entry in judged.ratings["not_judged"].values())


@needs_libs
def test_protect_refuses_a_cell_its_thresholds_do_not_fit():
    import block_battery

    cell = blocks.Cell(volts=(2.5, 4.2), charge_amps=0.5, discharge_amps=3.0, source="a cell of 4.2 V")
    d = block_battery.board("t")
    with pytest.raises(blocks.Refused) as exc:
        blocks.protect(d, cell=cell, amps=0.5, nets=("CELL+", "CELL-", "GND"), stock=block_battery.STOCK,
                       facts=block_battery.FACTS, sch_at=(50.8, 50.8))  # fmt: skip
    assert str(exc.value).startswith(
        "protect U1: OVP = 4.275 V + 0.02 V = 4.295 V, over the cell's greatest voltage, 4.2 V [TI SLUSBU9I, "
        "section 4, Device Comparison Table, BQ29700, OVP, page 3"
    )


@needs_libs
def test_shunt_takes_the_pair_that_holds_the_3_equations_and_connects_it_by_kelvin():
    d = build("shunt")
    text = "\n".join(d.block.sums)
    assert "U1: VOUT = 2 A x 5 mohm x 200 = 2 V at the greatest current, under 3.105 V" in text
    assert (
        "R1: P = 2 A^2 x 5 mohm = 20 mW, under WSKW06125L000FEA's 1 W [TI SBOS741H, equation 1, page 22"
        in text
    )
    assert "U1: VOUT = 200 mV at the least current, over 5 mV [TI SBOS741H, equation 3, page 22" in text
    assert "that current makes 1 mV across R1, and the offset, 500 uV at the most, is 50 % of that" in text
    assert "the gain's 1 % and the resistor's 1 % make 2 % at the most" in text
    parts = refs_of(d)
    # the current through pads 1 and 4, the amplifier on pads 2 and 3 by nets of their own
    assert parts["R1"] == ("5m", {"1": "BAT", "2": "U1_SP", "3": "U1_SN", "4": "LOAD"})
    assert parts["U1"][1] == {"1": "ISENSE", "2": "GND", "3": "U1_SP", "4": "U1_SN", "5": "+3V3"}
    assert parts["C1"] == ("100n", {"1": "+3V3", "2": "GND"})
    assert d.block.classes == {
        "U1_power": {"nets": ["BAT", "LOAD"]},
        "U1_sense": {"nets": ["U1_SP", "U1_SN"]},
    }
    assert ("near", "U1", "R1", "2", {"within": 3.0}) in d.block.placement
    assert ("near", "C1", "U1", "5", {"within": 1.0}) in d.block.placement
    deck = d.block.files["sim/shunt.cir"]
    # ILOAD sn sp drives 2 A into sp, through R1 from sp to sn: v(sp) - v(sn) = +10 mV
    assert "R1 sp sn 0.005" in deck and "EU1 out 0 sp sn 200" in deck and "ILOAD sn sp DC 2" in deck
    bound = json.loads(d.block.files["sim/shunt.expect.json"])["vout"]
    assert bound["max"] == pytest.approx(3.105)
    assert bound["min"] == pytest.approx(2 * 0.005 * 200 * 0.98)  # the gain's 1 % and the resistor's 1 %


needs_ngspice = engine(pytest.mark.skipif(shutil.which("ngspice") is None, reason="ngspice is not installed"))


@needs_ngspice
@needs_libs
@pytest.mark.parametrize(
    ("line", "passes"),
    [("ILOAD sn sp DC 2", True), ("ILOAD sp sn DC 2", False), ("ILOAD sn sp DC 4", False),
     ("ILOAD sn sp DC 1", False)],
)  # fmt: skip
def test_shunt_deck_fails_a_current_driven_backwards_or_off_its_value(line, passes, tmp_path):
    """The deck passes the block's own current alone: a source driven backwards read -2 V and passed
    under its 3.105 V top while the deck had no least."""
    files = build("shunt").block.files
    (tmp_path / "sim").mkdir()
    deck = files["sim/shunt.cir"].replace("ILOAD sn sp DC 2", line)
    (tmp_path / "sim" / "shunt.cir").write_text(deck)
    (tmp_path / "sim" / "shunt.expect.json").write_text(files["sim/shunt.expect.json"])
    run = subprocess.run([sys.executable, str(CLI), "sim", str(tmp_path)], capture_output=True, text=True,
                         check=False)  # fmt: skip
    assert run.returncode == (0 if passes else 1), run.stdout + run.stderr


@needs_libs
def test_shunt_refuses_a_least_current_the_offset_hides():
    import block_battery

    d = block_battery.board("t")
    with pytest.raises(blocks.Refused) as exc:
        blocks.shunt(d, amps=(0.01, 2.0), full_scale=3.3, supply=(3.135, 3.465), bus=(3.0, 4.2),
                     nets=("BAT", "LOAD", "ISENSE", "+3V3", "GND"), stock=block_battery.STOCK,
                     facts=block_battery.FACTS, sch_at=(50.8, 50.8))  # fmt: skip
    assert "10 mA x 5 mohm = 50 uV across the resistor, not over the offset, 500 uV" in str(exc.value)
    with pytest.raises(blocks.Refused, match=r"the line, 3 V to 30 V, is outside VCM's -0.2 V to 26 V"):
        blocks.shunt(d, amps=(0.2, 2.0), full_scale=3.3, supply=(3.135, 3.465), bus=(3.0, 30.0),
                     nets=("BAT", "LOAD", "ISENSE", "+3V3", "GND"), stock=block_battery.STOCK,
                     facts=block_battery.FACTS, sch_at=(50.8, 50.8))  # fmt: skip


@needs_libs
def test_a_thermistor_in_the_stock_is_never_taken_as_a_fixed_resistor():
    """NTCS0603E3103FLT's facts are a resistor's: listed before the 10k, it was the divider's own top
    resistor (R1 and TH1 both the NTC), and with only 330 ohm beside it the switch's pull-down."""
    import block_battery

    ntc = next(s for s in block_battery.STOCK if s.mpn == "NTCS0603E3103FLT")
    first = [ntc, *[s for s in block_battery.STOCK if s is not ntc]]
    block = blocks.ntc(block_battery.board("t"), vref=block_battery.RAIL, bits=12, celsius=(0, 25, 50),
                       nets=("+3V3", "TEMP", "GND"), stock=first, facts=block_battery.FACTS,
                       sch_at=(50.8, 50.8))  # fmt: skip
    # 2 rows: the NTC's Value names it, so parts.csv does not buy it as the 10k
    assert [(r.value, r.mpn, r.qty) for r in block.rows] == [
        ("10k", "CRCW060310K0FKEA", 1), ("10k NTC", "NTCS0603E3103FLT", 1),
    ]  # fmt: skip
    few = [ntc, *[s for s in block_battery.STOCK if not s.mpn.startswith("CRCW") or s.value == "330"]]
    with pytest.raises(blocks.Refused) as exc:
        blocks.switch(block_battery.board("t"), vin=block_battery.RAIL, amps=0.5, ambient=60,
                      nets=("+3V3", "HEATER", "HEATER_ON", "GND"), stock=few, facts=block_battery.FACTS,
                      sch_at=(50.8, 50.8))  # fmt: skip
    assert str(exc.value).startswith(
        "switch U1: the stock's nearest fixed resistor to 100 kohm for R1 is CRCW0603330RFKEA, 330, not "
        "within a factor of 2 of it"
    ), str(exc.value)


@needs_libs
def test_switch_sizes_its_slew_capacitor_by_the_inrush():
    d = build("switch")
    text = "\n".join(d.block.sums)
    assert (
        "U1: VIN - VOUT = 500 mA x 200 mohm = 100 mV; PD = 500 mA^2 x 200 mohm = 50 mW; TJ = 60 C + 2 x 183 "
        "C/W x 50 mW = 78.3 C, theta_ja on no board its datasheet names taken 2 times, under 125 C"
    ) in text
    assert (
        "C2: slew = 150 mA / 47 uF = 3.191 mV/us; CT = 1900 / 3.191 = 595.3 pF at the least (the row of VIN "
        "= 3.6 V); with 1n the inrush is 89.3 mA [TI SLVSDW8B, equation 5, page 18; TI SLVSDW8B, equation 6, "
        "page 18"
    ) in text
    parts = refs_of(d)
    assert parts["U1"][1] == {
        "1": "+3V3",
        "2": "GND",
        "3": "HEATER_ON",
        "5": "HEATER",
        "6": "HEATER",
        "4": "U1_CT",
    }
    assert parts["C1"] == ("4.7u", {"1": "+3V3", "2": "GND"})
    assert parts["C2"] == ("1n", {"1": "+3V3", "2": "U1_CT"})
    assert parts["R1"] == ("100k", {"1": "HEATER_ON", "2": "GND"})
    assert "D1" not in parts
    assert ("near", "C1", "U1", "1", {"within": 1.0}) in d.block.placement


@needs_libs
def test_switch_refuses_a_flyback_diode_that_pulls_vout_under_its_least(tmp_path):
    """MSS1P3L gives VF 0.39 V at 0.5 A (25 C, typical, no MAX printed): each turn-off of a motor of 0.5 A
    pulled VOUT to -0.39 V, under the TPS22917's -0.3 V, and the block took it. A diode of 0.25 V there
    is taken, with its VF in the sum."""
    import block_battery

    def motor(rules=None):
        return blocks.switch(block_battery.board("t"), vin=block_battery.RAIL, amps=0.5, ambient=60,
                             nets=("+3V3", "MOTOR", "MOTOR_ON", "GND"), inductive=True,
                             stock=block_battery.STOCK, facts=block_battery.FACTS, sch_at=(50.8, 50.8),
                             rules=rules or blocks_battery_rules())  # fmt: skip

    with pytest.raises(blocks.Refused) as exc:
        motor()
    assert (
        "MSS1P3L-M3/89A: VF is 0.39 V (typical) at 500 mA, so VOUT reaches -0.39 V, under VOUT's -0.3 V"
        in str(exc.value)
    )
    data = json.loads(blocks_battery_rules().read_text(encoding="utf-8"))
    data["switch"]["rectifiers"]["MSS1P3L-M3/89A"]["volts_forward"][0] = [0.5, 0.25, "a planted figure"]
    rules = tmp_path / "battery.json"
    rules.write_text(json.dumps(data), encoding="utf-8")
    block = motor(rules)
    assert (
        "D1: MSS1P3L-M3/89A, 30 V and 1 A, from ground to the output: it carries the load's 500 mA when the "
        "switch opens, and VF, 0.25 V (a planted figure) at 500 mA, holds VOUT over -0.3 V"
        in "\n".join(block.sums)
    )


def blocks_battery_rules() -> Path:
    return ROOT / "rules" / "blocks" / "battery.json"


@needs_libs
def test_switch_with_no_inrush_leaves_ct_open_and_refuses_a_hot_junction():
    import block_battery

    common = {"stock": block_battery.STOCK, "facts": block_battery.FACTS, "sch_at": (50.8, 50.8)}
    d = block_battery.board("t")
    blocks.switch(d, vin=(3.135, 3.465), amps=0.5, ambient=60, nets=("+3V3", "OUT", "ON", "GND"), **common)
    assert "4" not in refs_of(d)["U1"][1] and "C2" not in refs_of(d) and "D1" not in refs_of(d)
    # at 1.0 V the row is 0.39 ohm: 2^2 x 0.39 = 1.56 W; SLVSDW8B names no board for its thetaJA, so the
    # gate takes it 2 times (review 4 of M381), and so does the block: 85 + 2 x 183 x 1.56 = 656 C
    with pytest.raises(
        blocks.Refused, match=r"TJ = 85 C \+ 2 x 183 C/W x 1.56 W = 656 C, theta_ja on no board"
    ):
        blocks.switch(block_battery.board("u"), vin=(1.0, 1.2), amps=2.0, ambient=85,
                      nets=("+3V3", "OUT", "ON", "GND"), **common)  # fmt: skip
    with pytest.raises(blocks.Refused, match="load_farads and inrush are given together"):
        blocks.switch(block_battery.board("v"), vin=(3.135, 3.465), amps=0.5, ambient=60, inrush=0.1,
                      nets=("+3V3", "OUT", "ON", "GND"), **common)  # fmt: skip


@needs_libs
def test_ntc_takes_the_resistor_nearest_the_middle_and_writes_the_table():
    d = build("ntc")
    text = "\n".join(d.block.sums)
    assert "the stock's nearest to 12.1 kohm is 12k" in text
    assert "TH1: it dissipates 250 uW at the most" in text and "which warms it 0.083 K at 3 mW/K" in text
    parts = refs_of(d)
    assert parts["R1"] == ("12k", {"1": "+3V3", "2": "TEMP"})
    assert parts["TH1"] == ("10k NTC", {"1": "TEMP", "2": "GND"})
    assert parts["C1"] == ("100n", {"1": "TEMP", "2": "GND"})
    rows = [line.split(",") for line in d.block.files["ntc.csv"].splitlines()]
    assert rows[0] == ["celsius", "ohms", "share", "code"]
    table = {float(r[0]): (float(r[1]), float(r[2]), int(r[3])) for r in rows[1:]}
    assert table[25.0] == (10000.0, pytest.approx(10 / 22, abs=1e-5), 1861)
    assert [table[c][2] for c in (-20.0, 0.0, 25.0, 45.0, 60.0)] == [3546, 2888, 1861, 1178, 815]
    assert table[0.0][0] == pytest.approx(28704, rel=1e-4)


@needs_libs
def test_guard_holds_the_inrush_to_a_share_of_the_fuses_melting_i2t():
    """100 uF through 0.5 ohm at 4.2 V took 88 % of the 0.75 A fuse's pre-arcing I2t, and 110 uF 97 %,
    and both passed: each plug-in ages a film fuse near its melting I2t."""
    import block_battery

    def guard(inrush, **kw):
        return blocks.guard(block_battery.board("t"), vin=(3.0, 4.2), amps=0.5, withstand=12.0,
                            inrush=inrush, nets=("VIN", "VSYS", "GND"), stock=block_battery.STOCK,
                            facts=block_battery.FACTS, sch_at=(50.8, 50.8), **kw)  # fmt: skip

    for farads in (100e-6, 110e-6):
        with pytest.raises(blocks.Refused, match=r"at or under 30 % of its pre-arcing I2t"):
            guard((farads, 0.5))
    # a share the design states for itself is the design's to name
    assert "88.2 % of the fuse's, at or under the 90 %" in "\n".join(
        guard((100e-6, 0.5), pulse_share=0.9).sums
    )


@needs_libs
def test_guard_takes_the_fuse_the_transistor_and_the_clamp_and_wires_them_in_this_order():
    d = build("guard")
    text = "\n".join(d.block.sums)
    assert (
        "F1: IR >= 0.5 A / 0.7 = 0.7143 A; 0.75 A is the least rating whose pre-arcing I2t, 0.002 A2s, takes "
        "the inrush's 0.0003881 A2s, 19.4 % of it, at or under 30 %: MFU0603FF00750P500 [Vishay MFU, "
        "document 28747, page 1"
    ) in text
    assert "I2t = C x V^2 / (2 x R) = 0.0003881 A2s, 19.4 % of the fuse's, at or under the 30 %" in text
    assert "RDS(on) is 100 mohm at the most at VGS = -2.5 V; it drops 500 mA x 100 mohm = 50 mV" in text
    assert "D1: SMF5V0A-E3-08 stands off 5 V, the input reaches 4.2 V; it clamps at 9.2 V with 21.7 A" in text
    parts = refs_of(d)
    assert parts["F1"] == ("0.75A", {"1": "VIN", "2": "F1_OUT"})
    # the drain to the input, the source to the load, the gate on the return: TI SLVA139, figure 3
    # the gate on its own net: D2 from the gate to the source, R1 from the gate to the return
    assert parts["Q1"] == ("DMG2305UX", {"1": "Q1_G", "3": "F1_OUT", "2": "VSYS"})
    assert parts["D1"] == ("SMF5V0A", {"1": "VSYS", "2": "GND"})
    assert parts["D2"] == ("SMF5V0A", {"1": "VSYS", "2": "Q1_G"})
    assert parts["R1"] == ("10k", {"1": "Q1_G", "2": "GND"})
    assert d.block.ratings["nets"]["VIN"]["volts"] == [3.0, 4.2]


@needs_libs
def test_guard_holds_the_gate_under_its_rating_when_the_clamp_is_over_it(tmp_path):
    """In a surge the source rides on D1's 9.2 V and the gate stays on the return: VGS was -9.2 V on a
    transistor of +-8 V, and the block took it. A gate clamp holds VGS to its breakdown, 7.1 V at 10 mA,
    with 280 uA through 10 kohm; with no gate clamp in the rules the block refuses."""
    text = sums("guard")
    assert (
        "Q1: in a surge the source reaches the clamp's 9.2 V and the gate stays on the return: over "
        "DMG2305UX-7's 8 V from gate to source" in text
    )
    assert (
        "D2: SMF5V0A-E3-08 from the gate to the source, the cathode on the source: it stands off 5 V, the "
        "input reaches 4.2 V; it holds VGS to its breakdown, 7.1 V at the most at 10 mA, under 8 V: R1, 10k "
        "to the return, lets (9.2 V - 6.4 V) / 10 kohm = 280 uA through it at the most" in text
    )
    assert "the least drive is 3 V - 50 mV = 2.95 V" in text
    assert "on at VGS = -2.95 V or more; RDS(on) is 100 mohm at the most at VGS = -2.5 V" in text
    import block_battery

    data = json.loads((ROOT / "rules" / "blocks" / "battery.json").read_text(encoding="utf-8"))
    del data["guard"]["clamp"]["clamps"]["SMF5V0A-E3-08"]["breakdown"]
    rules = tmp_path / "battery.json"
    rules.write_text(json.dumps(data), encoding="utf-8")
    with pytest.raises(blocks.Refused) as exc:
        blocks.guard(block_battery.board("t"), vin=(3.0, 4.2), amps=0.5, withstand=12.0,
                     nets=("VIN", "VSYS", "GND"), stock=block_battery.STOCK, facts=block_battery.FACTS,
                     sch_at=(50.8, 50.8), rules=rules)  # fmt: skip
    assert str(exc.value).startswith(
        "guard Q1: the clamp's 9.2 V reaches the gate from the source in a surge, over DMG2305UX-7's 8 V "
        "from gate to source, and no stocked clamp holds the gate: SMF5V0A-E3-08: the rules hold no breakdown"
    ), str(exc.value)


@needs_libs
def test_guard_refuses_an_input_over_the_gate_and_a_load_no_stocked_fuse_carries():
    import block_battery

    common = {"stock": block_battery.STOCK, "facts": block_battery.FACTS, "sch_at": (50.8, 50.8)}
    with pytest.raises(blocks.Refused) as exc:
        blocks.guard(block_battery.board("t"), vin=(9.0, 12.0), amps=0.5, withstand=30,
                     nets=("VIN", "VSYS", "GND"), **common)  # fmt: skip
    assert (
        "guard Q1: the input reaches 12 V: the gate, on ground, sees it whole, and DMG2305UX-7 takes 8 V"
        in str(exc.value)
    )
    # the stock holds 0.75 A and 1 A: 1 A carries 0.7 A, and 0.9 A asks 1.286 A
    with pytest.raises(blocks.Refused) as exc:
        blocks.guard(block_battery.board("u"), vin=(3.0, 4.2), amps=0.9, withstand=12,
                     nets=("VIN", "VSYS", "GND"), **common)  # fmt: skip
    assert str(exc.value).startswith("guard F1: no rating carries 0.9 A (IR >= 1.286 A)")
    assert "the stock's ratings: 750 mA, 1 A" in str(exc.value)


@needs_libs
def test_swd_wires_the_header_by_the_drawing_and_adds_a_pad_for_each_signal():
    d = build("swd")
    parts = refs_of(d)
    assert parts["J1"][1] == {"1": "+3V3", "2": "SWDIO", "4": "SWCLK", "3": "GND", "5": "GND", "9": "GND",
                              "10": "NRST"}  # fmt: skip
    assert [parts[f"TP{i}"][1]["1"] for i in range(1, 6)] == ["+3V3", "SWDIO", "SWCLK", "GND", "NRST"]
    text = "\n".join(d.block.sums)
    assert "pin 7 is the key and pin 8 is open [ARM Cortex-M Debug Connectors" in text
    assert "J1: SWO open: the design names no net for it" in text
    import block_battery

    bare = block_battery.board("t")
    blocks.swd(bare, nets=("+3V3", "SWDIO", "SWCLK", "GND"), swo="SWO", pads=False, sch_at=(50.8, 50.8))
    assert [p.ref for p in bare.parts] == ["J1"] and bare.parts[0].nets["6"] == "SWO"


@needs_libs
def test_sensor_straps_its_address_and_the_i2c_block_takes_the_pull_ups():
    d = build("sensor")
    parts = refs_of(d)
    assert parts["U1"][1] == {"1": "SCL", "6": "SDA", "5": "+3V3", "2": "GND", "4": "GND"}
    assert parts["C1"] == ("100n", {"1": "+3V3", "2": "GND"})
    assert parts["R1"] == ("2.2k", {"1": "+3V3", "2": "SDA"}) and parts["R2"] == (
        "2.2k",
        {"1": "+3V3", "2": "SCL"},
    )
    text = "\n".join(d.block.sums)
    assert "U1: TMP117AIDRVR at 0x48: ADD0 on GND [TI SNOSD82D, section 7.5.3.1.2" in text
    assert "U1 SDA: RP(min) = (3.465 V - 400 mV) / 3 mA = 1.02 kohm, its sink" in text
    assert "sim/i2c.cir" in d.block.files and d.block.name == "sensor"
    assert ("near", "C1", "U1", "5", {"within": 1.0}) in d.block.placement
    import block_battery

    other = block_battery.board("t")
    block_battery.header(other, "J1", "3V3 IN", ["+3V3", "GND"], (104.0, 106.0), 76.2)
    block = blocks.sensor(other, ic="TMP117AIDRVR", address=0x4B, volts=(3.135, 3.465), speed="fast",
                          nets=("SDA", "SCL", "+3V3", "GND"), pullups=False, stock=block_battery.STOCK,
                          facts=block_battery.FACTS, sch_at=(50.8, 50.8))  # fmt: skip
    assert refs_of(other)["U1"][1]["4"] == "SCL" and "R1" not in refs_of(other) and block.files == {}


@needs_libs
def test_display_puts_the_switched_supply_on_its_contacts_and_a_capacitor_beside_them():
    d = build("display")
    parts = refs_of(d)
    assert parts["J1"][1] == {"1": "GND", "3": "SCL", "4": "SDA", "5": "RES", "2": "J1_VDD", "MP": "GND"}
    assert parts["U1"][1]["6"] == "J1_VDD" and parts["U1"][1]["3"] == "DISP_ON"
    assert parts["C3"] == ("4.7u", {"1": "J1_VDD", "2": "GND"})
    assert parts["C2"] == ("1n", {"1": "+3V3", "2": "U1_CT"})
    text = "\n".join(d.block.sums)
    assert "C2: slew = 100 mA / 4.7 uF = 21.28 mV/us; CT = 1900 / 21.28 = 89.3 pF at the least" in text
    assert "with 1n the inrush is 8.93 mA" in text
    assert ("near", "C3", "J1", "2", {"within": 2.0}) in d.block.placement
    assert [(r.value, r.qty) for r in d.block.rows] == [
        ("TPS22917", 1), ("4.7u", 2), ("100k", 1), ("1n", 1), ("FH12-10S", 1),
    ]  # fmt: skip


@needs_libs
@pytest.mark.parametrize("name", NAMES)
def test_the_blocks_own_rules_place_its_parts_with_no_problem(name):
    """With no `pcb_at` the block's parts are the placer's: its rules, its links and its net classes
    go on, and every rule holds on the placed board."""
    d = build(name, placed=False)
    free = [p.ref for p in d.parts if p.pcb_at is None]
    assert free
    rules = placer.Rules()
    d.block.place(rules)
    got = placer.place(d, rules)
    d.block.finish(d)
    d.block.net_classes(d)
    assert got.problems == []
    assert all(p.pcb_at is not None for p in d.parts)
    assert set(d.net_classes) == set(d.block.classes)
    for kind, *args in d.block.placement:
        if kind == "near":
            ref, to, pin, how = args
            a = d.pad_box(to, pin)
            gaps = [
                max(a.x1 - b.x2, b.x1 - a.x2, a.y1 - b.y2, b.y1 - a.y2, 0.0)
                for b in d.pad_boxes(next(p for p in d.parts if p.ref == ref))
            ]
            assert min(gaps) <= how["within"] + 1e-6, (ref, to, pin, min(gaps))


@needs_libs
@pytest.mark.parametrize("name", NAMES)
def test_every_flagged_net_of_a_board_is_drawn_by_a_power_symbol(name):
    """`workcenter design` refuses a PWR_FLAG on a net no power symbol draws (Design.check_power_nets),
    before it writes a file: each board names a symbol for every net it flags."""
    for placed in (True, False):
        build(name, placed=placed).check_power_nets()


@needs_libs
def test_a_placed_protector_turns_the_drains_of_its_2_transistors_towards_each_other():
    """Q1 turned half round has its drain edge (pads 1, 8, 6 of Texas_DQK) below it, Q2 its own above
    it, and Q2 stands lower: the drains face across the gap, each part with 0.5 mm of room round it.
    Without these rules FreeRouting left 3 connections of pass-block-protect open."""
    d = build("protect", placed=False)
    rules = placer.Rules()
    d.block.place(rules)
    got = placer.place(d, rules)
    assert got.problems == []
    assert rules.angles == {"Q1": (180.0,), "Q2": (0.0,)}
    assert rules.margins == {"Q1": 0.5, "Q2": 0.5}
    by = {p.ref: p for p in d.parts}
    assert (by["Q1"].pcb_rot, by["Q2"].pcb_rot) == (180, 0)
    assert d.pad_box("Q2", "8").y1 > d.pad_box("Q1", "8").y2


@needs_libs
def test_a_placed_protector_draws_the_links_under_its_2_transistors():
    d = build("protect", placed=False)
    rules = placer.Rules()
    d.block.place(rules)
    placer.place(d, rules)
    before = len(d.segments)
    d.block.finish(d)
    assert len(d.segments) - before == 4
    # CELL- carries a PWR_FLAG, so it is a power net and named as GND is, with no sheet path.
    assert {net for net, *_ in d.segments[before:]} == {"/U1_MID", "CELL-", "GND"}
    assert d.block.links == [
        ("Q1", "U1_MID", "8", "6"),
        ("Q1", "CELL-", "7", "4"),
        ("Q2", "U1_MID", "8", "6"),
        ("Q2", "GND", "7", "4"),
    ]


def netlist_of(d: kicadgen.Design) -> ratings.Netlist:
    """The design's parts and nets as kicad-cli's netlist gives them, without KiCad: every pin of every
    part, an open pin on a net of its own."""
    comps = "".join(
        f'<comp ref="{p.ref}"><value>{p.value}</value>'
        f'<libsource lib="{p.symbol.lib}" part="{p.symbol.name}"/></comp>'
        for p in d.parts
    )
    nets: dict[str, list[str]] = {}
    for p in d.parts:
        for pin, net in p.nets.items():
            nets.setdefault(f"/{net}", []).append(f'<node ref="{p.ref}" pin="{pin}" pintype="passive"/>')
    for (ref, pin), name in d.unconnected_nets().items():
        nets[name] = [f'<node ref="{ref}" pin="{pin}" pintype="passive"/>']
    body = "".join(f'<net name="{name}">{"".join(nodes)}</net>' for name, nodes in nets.items())
    return ratings.read_netlist(f"<export><components>{comps}</components><nets>{body}</nets></export>")


# What `ratings.judge` says of each board: its verdict, and the count it holds and does not judge.
RATINGS = {
    "protect": ("RATINGS HELD, 2 NOT JUDGED", 14, 2),
    "shunt": ("RATINGS HELD, 3 NOT JUDGED", 8, 3),
    "switch": ("RATINGS HELD, 1 NOT JUDGED", 11, 1),
    "ntc": ("RATINGS HELD", 8, 0),
    "guard": ("RATINGS HELD", 7, 0),  # with what its fuse stands once it has opened
    "swd": ("RATINGS HELD", 6, 0),
    "sensor": ("RATINGS HELD", 14, 0),
    "display": ("RATINGS HELD, 1 NOT JUDGED", 11, 1),
}


@needs_libs
@pytest.mark.parametrize("name", NAMES)
def test_the_ratings_of_what_the_block_built_hold(name):
    """`workcenter ratings` judges a netlist kicad-cli exports. This is its judgement, ratings.judge, on
    the design's own parts and nets: no pin and no part of a block's board fails its facts. What is not
    judged is the shunt (no facts of a 4-pin resistor, 2 lines), the amplifier's output, whose net goes to a
    header with no span stated, and the switch's CT net, which nothing drives."""
    import block_battery

    d = build(name)
    net = netlist_of(d)
    by_value = {line.split(",")[0]: line.split(",")[4] for line in d.files["parts.csv"].splitlines()[1:]}
    mpns = {p.ref: by_value[p.value] for p in d.parts if p.value in by_value}
    with tempfile.TemporaryDirectory() as folder:
        path = Path(folder) / "ratings.json"
        path.write_text(d.files["ratings.json"], encoding="utf-8")
        project = ratings.read_project(path, net)
    report = ratings.judge(
        net, mpns, ratings.read_facts(block_battery.FACTS), project,
        ratings.read_pack(ROOT / "rules" / "ratings" / f"{project.pack}.json"),
    )  # fmt: skip
    summary = ratings.lines(report)[0]
    verdict, hold, unjudged = RATINGS[name]
    assert ratings.verdict(report)[0] == verdict, ratings.lines(report)
    assert f"0 fail, 0 accepted, {hold} hold, {unjudged} not judged" in summary, ratings.lines(report)


def test_every_number_of_the_rules_names_where_it_stands():
    """Each entry with a `value` or `rows` has a `where` with its page, each equation its page, and each
    document its address and SHA256."""
    data = json.loads((ROOT / "rules" / "blocks" / "battery.json").read_text(encoding="utf-8"))
    seen = []

    def walk(node, path):
        if isinstance(node, dict):
            if "sha256" in node:
                assert len(node["sha256"]) == 64 and node["url"].startswith("https://"), path
                seen.append(path)
            if ("value" in node or "rows" in node) and "where" in node:
                assert "page " in node["where"] or path.startswith(("display", "guard.clamp")), path
            if "page" in node and "says" in node:
                assert isinstance(node["page"], int), path
            for key, value in node.items():
                walk(value, f"{path}.{key}" if path else key)

    walk(data, "")
    assert len(seen) == 6
    assert data["protect"]["rules"] == "charger.json"


@needs_libs
@pytest.mark.parametrize("name", NAMES)
def test_each_fixture_folder_builds_its_board_or_is_refused(name, tmp_path):
    """pass-block-<name>/design.py builds the board and its files; fail-block-<name>/design.py is refused
    by `workcenter design` on 1 line, and nothing is written."""
    import importlib.util

    spec = importlib.util.spec_from_file_location(f"pass_{name}", BOARDS / f"pass-block-{name}" / "design.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    d = module.build()
    assert {"ratings.json", "parts.csv"} <= set(d.files) and d.parts
    out = tmp_path / "out"
    out.mkdir()
    run = subprocess.run(
        [
            sys.executable,
            str(CLI),
            "design",
            str(BOARDS / f"fail-block-{name}" / "design.py"),
            "--out",
            str(out),
        ],
        capture_output=True,
        text=True,
        check=False,
    )
    assert run.returncode != 0
    assert REFUSALS[name][0] in run.stdout + run.stderr, run.stdout + run.stderr
    assert list(out.iterdir()) == []


needs_kicad = engine(
    pytest.mark.skipif(shutil.which("kicad-cli") is None, reason="kicad-cli is not installed")
)
# Each fixture's files beside its design.py, as `workcenter design` writes them; its .kicad_pcb is the
# routed board, which a run without --route does not write.
WRITTEN = {
    "protect": (),
    "shunt": ("sim/shunt.cir", "sim/shunt.expect.json"),
    "switch": (),
    "ntc": ("ntc.csv",),
    "guard": (),
    "swd": (),
    "sensor": ("sim/i2c.cir", "sim/i2c.expect.json", "sim/corners.json"),
    "display": (),
}
# `workcenter ratings` of each fixture: its exit code, its verdict, and its exit code with --strict. The
# items not judged are the README's: the 4-pad resistor's facts, ISENSE and U1_CT with no span; the
# debug header and its pads hold nothing to judge, and a run that judges nothing exits 1.
RATED = {
    "protect": (0, "RATINGS HELD, 2 NOT JUDGED: protect", 1),
    "shunt": (0, "RATINGS HELD, 3 NOT JUDGED: shunt", 1),
    "switch": (0, "RATINGS HELD, 1 NOT JUDGED: switch", 1),
    "ntc": (0, "RATINGS HELD: ntc", 0),
    "guard": (0, "RATINGS HELD: guard", 0),
    "swd": (0, "RATINGS HELD: swd", 0),
    "sensor": (0, "RATINGS HELD: sensor", 0),
    "display": (0, "RATINGS HELD, 1 NOT JUDGED: display", 1),
}


@needs_kicad
@needs_libs
@pytest.mark.parametrize("name", NAMES)
def test_each_fixture_is_what_its_design_file_writes_and_its_ratings_are_judged(name, tmp_path):
    """`workcenter design` writes the committed schematic, project, ratings.json, parts.csv and the
    block's own files, and `workcenter ratings` of the fixture says what RATED says."""
    out = tmp_path / name
    made = subprocess.run(
        [
            sys.executable,
            str(CLI),
            "design",
            str(BOARDS / f"pass-block-{name}" / "design.py"),
            "--out",
            str(out),
        ],
        capture_output=True,
        text=True,
        check=False,
    )
    assert made.returncode == 0, made.stdout + made.stderr
    for rel in (f"{name}.kicad_sch", f"{name}.kicad_pro", "ratings.json", "parts.csv", *WRITTEN[name]):
        assert (out / rel).read_bytes() == (BOARDS / f"pass-block-{name}" / rel).read_bytes(), rel
    code, verdict, strict = RATED[name]
    for flag, want in (([], code), (["--strict"], strict)):
        run = subprocess.run(
            [sys.executable, str(CLI), "ratings", str(BOARDS / f"pass-block-{name}"), "--out",
             str(tmp_path / f"r{len(flag)}"), *flag],
            capture_output=True,
            text=True,
            check=False,
        )  # fmt: skip
        assert run.returncode == want, run.stdout + run.stderr
        assert verdict in run.stdout + run.stderr, run.stdout + run.stderr


# Each fixture's gates once a `ratings` run holds its record: ERC's status, the verdict's first word, and
# the exit code with --strict. The switch's QOD, tied to VOUT as SLVSDW8B section 9.3.3 (page 15) allows,
# is an open collector on KiCad's power output: KiCad's ERC calls that pin pair an error, and Via has no
# way to accept 1 ERC item, so the 2 boards with the switch stay RED. The --strict REDs: the shunt's deck
# has no corners.json and no thermal row for U1, the guard no deck for Q1's junction, the swd board
# nothing judged by `ratings`, the protector its 2 items not judged (the on-resistance at a run-down
# cell's gate drive, the trip under the typical); the switch and the display stay RED on ERC. Since M378
# the protector (Q1 and Q2, power parts whose facts carry no thermal figure) and the guard (Q1, a power
# part with a figure and no deck to give its watts) are RED on SIM plain as well: no deck judges them.
# Since M381 the SIM gate's thermal check asks every part it cannot show small: the protector's U1 too,
# the shunt's U1 (its facts' figure, and no ambient in ratings.json to bound it from) and R1 (a 4-pad
# shunt, no 2-pin passive), the sensor's U1 (no thermal figure in its facts), and the guard's D1, D2 (no
# figure) and F1 (no current stated for its fuse.current line). Each is RED on SIM, plain.
GATED = {
    "protect": ("pass", "RED", 1),
    "shunt": ("pass", "RED", 1),
    "switch": ("fail", "RED", 1),
    "ntc": ("pass", "GREEN", 0),
    "guard": ("pass", "RED", 1),
    "swd": ("pass", "GREEN", 0),
    "sensor": ("pass", "RED", 1),
    "display": ("fail", "RED", 1),
}
# The parts each RED fixture's SIM asks and no fact holds, in the order its lines come. Since M387 no
# connector is exempt: the fixtures' made-up headers (named by their symbol, no parts.csv row) and the
# SWD header whose facts gave no rated current per contact were asked too. Since M398 each header is a
# Sullins PRPC with its parts.csv row, the SWD header's facts give Samtec's FTSH rating (samtec-ftsh-smt),
# and the ntc and swd boards state their contacts' currents: held by their contacts, both are GREEN,
# --strict too.
ASKED = {
    "protect": ["J1", "J2", "Q1", "Q2", "U1"],
    "shunt": ["J1", "J2", "R1", "U1"],
    "guard": ["D1", "D2", "F1", "J1", "J2", "Q1"],
    "sensor": ["J1", "J2", "U1"],
}


@needs_kicad
@pytest.mark.parametrize("name", NAMES)
def test_each_fixture_is_routed_whole_and_its_gates_say_what_gated_says(name, tmp_path):
    """The committed board is routed whole: DRC passes with 0 errors and 0 unconnected. ERC, the verdict
    and the strict run are GATED's; a deck the block writes passes SIM."""
    boards = tmp_path / "boards"
    boards.mkdir()
    (boards / "library").symlink_to(BOARDS / "library")
    proj = boards / name
    shutil.copytree(BOARDS / f"pass-block-{name}", proj, ignore=shutil.ignore_patterns("build"))
    rated = subprocess.run(
        [sys.executable, str(CLI), "ratings", str(proj)], capture_output=True, text=True, check=False
    )
    assert rated.returncode == RATED[name][0], rated.stdout + rated.stderr
    erc, verdict, strict = GATED[name]
    run = subprocess.run(
        [sys.executable, str(CLI), "--json", "gates", str(proj), "--out", str(tmp_path / "g")],
        capture_output=True,
        text=True,
        check=False,
    )
    assert run.returncode == (0 if verdict == "GREEN" else 1), run.stdout + run.stderr
    assert any(line.startswith(f"{verdict}") for line in run.stderr.splitlines()), run.stderr
    records = {r["gate"]: r for r in json.loads(run.stdout)}
    assert records["erc"]["status"] == erc
    if erc == "fail":
        assert records["erc"]["summary"] == "1 errors, 0 warnings"
        assert "Pins of type Open collector and Power output are connected" in json.dumps(records["erc"])
    else:
        assert records["drc"]["status"] == "pass"
        assert records["drc"]["summary"].startswith("0 errors, 0 warnings (0 unconnected, 0 parity)")
        decks = any(rel.startswith("sim/") for rel in WRITTEN[name])
        if verdict == "RED":  # SIM fails on the parts no fact holds, and the gates stop there
            assert records["sim"]["status"] == "fail"
            failures = records["sim"]["details"]["failures"]
            assert [f.split(" (")[0].removeprefix("thermal: ") for f in failures] == ASKED[name], failures
            assert all(" is asked (every fitted part" in f for f in failures), failures
            assert "export" not in records
        else:
            assert records["export"]["status"] == "pass"
            assert records["sim"]["status"] == ("pass" if decks else "skip")
    again = subprocess.run(
        [sys.executable, str(CLI), "gates", str(proj), "--out", str(tmp_path / "s"), "--strict"],
        capture_output=True,
        text=True,
        check=False,
    )
    assert again.returncode == strict, again.stdout + again.stderr


@needs_libs
def test_the_board_design_skills_example_builds_as_written():
    """The example of the board-design skill's step 3, run as its text stands: the guard and the shunt
    both class VSYS, and the second net_classes raised `VSYS already in class F1_power`."""
    import re

    import block_battery

    text = (ROOT / ".claude" / "skills" / "board-design" / "SKILL.md").read_text(encoding="utf-8")
    code = re.search(r"3\. Place by rules\..*?```python\n(.*?)```", text, re.S).group(1)
    assert "block.finish(d)" in code and "block.net_classes(d)" in code
    d = block_battery.board("skill")
    common = {"stock": block_battery.STOCK, "facts": BOARDS / "library" / "facts", "sch_at": (50.8, 50.8)}
    exec(code, {"d": d, "blocks": blocks, "placer": placer, "common": common})  # noqa: S102
    classes = {name: c["nets"] for name, c in d.net_classes.items()}
    assert classes == {
        "F1_power": ["VBAT", "F1_OUT", "VSYS"],
        "U2_power": ["VLOAD"],
        "U2_sense": ["U2_SP", "U2_SN"],
    }
    assert not [p.ref for p in d.parts if p.pcb_at is None]


def test_a_net_2_blocks_class_stays_in_the_first_class_at_the_wider_width():
    import block_battery

    d = block_battery.board("t")
    blocks.Block(
        "a", [], {"nets": {}}, [], classes={"A_power": {"nets": ["X", "Y"], "width": 0.3}}
    ).net_classes(d)
    blocks.Block(
        "b", [], {"nets": {}}, [], classes={"B_power": {"nets": ["Y", "Z"], "width": 0.5}}
    ).net_classes(d)
    blocks.Block("c", [], {"nets": {}}, [], classes={"C_power": {"nets": ["X"], "width": 0.2}}).net_classes(d)
    assert {k: (c["nets"], c["width"]) for k, c in d.net_classes.items()} == {
        "A_power": (["X", "Y"], 0.5), "B_power": (["Z"], 0.5),
    }  # fmt: skip
