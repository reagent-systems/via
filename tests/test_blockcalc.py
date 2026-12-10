"""The value calculators (tools/blockcalc.py): each sum by hand, the standard value it takes, its error
and the source it names.

    series      E24 holds 24 values, E96 96; E96 by 10^(i/96) at 3 digits: 1.00, 1.02, 1.05 ... 9.76;
                E192 holds 9.20 where the formula gives 9.19
    divider     4.2 V to 1.2 V: R1 / R2 = 4.2 / 1.2 - 1 = 2.5; with R2 = 10k, R1 = 25k, and E96 holds 24.9k:
                4.2 x 10 / 34.9 = 1.2034 V, +0.287 %; the search finds a pair that is nearer
    shunt       2 A on 3.3 V behind a gain of 200: 3.3 / (2 x 200) = 8.25 mohm, E24's next under is 8.2 mohm:
                2 x 0.0082 x 200 = 3.28 V, P = 4 x 0.0082 = 32.8 mW
    ldo         3.3 V from 3.6 V to 5.25 V at 0.1 A, VDO 0.238 V at 0.5 A, 100.2 C/W, 60 C:
                VDO = 0.1 x 0.238 / 0.5 = 0.0476 V; PD = 1.95 x 0.1 = 0.195 W; TJ = 60 + 19.539 = 79.539 C
    capacitor   1 uF effective, 10 % and 0.6 kept: 1 / (0.9 x 0.6) = 1.852 uF, E6's next over is 2.2 uF
    buck        5 V to 3.3 V, 1.5 MHz, 2.2 uH, 10 mV: dIL = 1.7 x 0.66 / 3.3 = 0.34 A;
                COUT = 0.34 / (8 x 1.5e6 x 0.01) = 2.833 uF, E6's next over is 3.3 uF
    fuse        0.5 A of load: IR >= 0.5 / 0.7 = 0.714 A, MFU0603's next is 0.75 A (0.0020 A2s);
                a 100 uF capacitor charged to 5 V through 0.5 ohm: 100e-6 x 25 / 1 = 0.0025 A2s, over
                0.0020 and 0.0023, so 1.0 A (0.0028 A2s)
    ntc         10 kohm, B 3435 K: at 0 C, 10k x exp(3435 x (1/273.15 - 1/298.15)) = 28.704 kohm; at 25 C
                10 kohm; with 10k fixed on a 12 bit ADC, 25 C reads 4095 / 2 = 2048 (2047.5 rounded to even)
    rc          1 kHz with 10 kohm: 1 / (2 pi x 1e3 x 1e4) = 15.92 nF, E24's nearest is 16 nF: 994.7 Hz
    pullup      3.3 V, 100 pF, fast mode: RP(min) = 2.9 / 0.003 = 966.7 ohm; RP(max) = 300e-9 /
                (0.8473 x 100e-12) = 3540.7 ohm; at 1 %, 3540.7 / 1.01 = 3505.6: E24's next under is 3.3k
"""

from __future__ import annotations

import math
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools"))

import blockcalc  # noqa: E402

CITES = {
    "ti-slva689a": "equations 1 and 6 and table 2-1, page 3",
    "ti-slva079": "equation 1, page 2; equations 10 and 11, page 11",
    "ti-slva477c": "equation 2, page 3; equation 12, page 5",
    "ti-sbos741h": "section 9.1.2, equations 1, 2 and 3, page 22",
    "vishay-28747": "pages 1 and 4",
    "vishay-28372": "page 1",
    "vishay-29056": "page 1",
}


def test_the_series_hold_the_values_of_the_standard():
    assert len(blockcalc.series("E24")) == 24 and len(blockcalc.series("E96")) == 96
    assert blockcalc.series("E12") == (1.0, 1.2, 1.5, 1.8, 2.2, 2.7, 3.3, 3.9, 4.7, 5.6, 6.8, 8.2)
    assert blockcalc.series("E6") == (1.0, 1.5, 2.2, 3.3, 4.7, 6.8)
    e96 = blockcalc.series("E96")
    assert e96[:6] == (1.0, 1.02, 1.05, 1.07, 1.1, 1.13) and e96[-1] == 9.76
    assert 2.49 in e96 and 4.99 in e96 and 3.32 in e96
    e192 = blockcalc.series("E192")
    assert 9.2 in e192 and 9.19 not in e192 and len(e192) == 192
    with pytest.raises(blockcalc.Unfit, match="one of E6, E12, E24, E48, E96, E192"):
        blockcalc.series("E7")


def test_a_standard_value_is_the_nearest_or_the_next_on_1_side():
    assert blockcalc.standard(25e3, "E96") == 24.9e3
    assert blockcalc.standard(25e3, "E96", "up") == 25.5e3
    assert blockcalc.standard(8.25e-3, "E24", "down") == pytest.approx(8.2e-3)
    assert blockcalc.standard(8.1e-3, "E24", "down") == pytest.approx(7.5e-3)
    assert blockcalc.standard(9.9, "E24", "up") == 10.0
    assert blockcalc.standard(1.0, "E24", "down") == 1.0
    assert blockcalc.standard(4700, "E24") == 4700
    with pytest.raises(blockcalc.Unfit):
        blockcalc.standard(0, "E24")


def test_a_value_is_written_as_a_schematic_writes_it():
    assert [blockcalc.text(x) for x in (24.9e3, 330, 4.7e-6, 1e-7, 0.005, 1e6, 680e-12)] == [
        "24.9k", "330", "4.7u", "100n", "5m", "1M", "680p",
    ]  # fmt: skip
    with pytest.raises(blockcalc.Unfit):
        blockcalc.text(1e-13)


def test_the_template_of_a_new_board_works_its_divider_out():
    """templates/project/design.py takes its 2 resistors from blockcalc.divider: 5 V to 2.5 V with about
    20 kohm in all is 10k and 10k, the values the template's board has always had."""
    got = blockcalc.divider(5.0, 2.5, total=20e3)
    assert [blockcalc.text(ohms) for ohms in got.value] == ["10k", "10k"] and got.error == 0
    template = (ROOT / "templates" / "project" / "design.py").read_text(encoding="utf-8")
    assert "DIVIDER = blockcalc.divider(5.0, 2.5, total=20e3)" in template
    assert "block = blocks.ldo(d, " in template


def test_the_divider_takes_the_pair_with_the_least_error_and_gives_its_span():
    got = blockcalc.divider(4.2, 1.2)
    r1, r2 = got.value
    assert blockcalc.standard(r1, "E96") == r1 and blockcalc.standard(r2, "E96") == r2
    out = 4.2 * r2 / (r1 + r2)
    assert got.more["vout"] == pytest.approx(out)
    assert got.error == pytest.approx((out - 1.2) / 1.2)
    # R2 = 10k and R1 = 24.9k give +0.287 %: the search does no worse
    assert abs(got.error) <= 0.00287
    low, high = got.more["span"]
    assert low == pytest.approx(4.2 * r2 * 0.99 / (r1 * 1.01 + r2 * 0.99))
    assert high == pytest.approx(4.2 * r2 * 1.01 / (r1 * 0.99 + r2 * 1.01))
    assert low < out < high
    assert "VOUT = VIN x R2 / (R1 + R2)" in got.source and "document 28372, page 1" in got.source
    assert 10e3 <= r2 <= 100e3


def test_a_divider_with_a_load_counts_the_load_beside_r2():
    got = blockcalc.divider(5.0, 2.5, "E24", total=20e3, load=100e3)
    r1, r2 = got.value
    below = r2 * 100e3 / (r2 + 100e3)
    assert got.more["vout"] == pytest.approx(5.0 * below / (r1 + below))
    with pytest.raises(blockcalc.Unfit, match="not between 0 V and VIN"):
        blockcalc.divider(3.3, 3.3)


def test_the_shunt_is_the_next_value_under_the_full_scale():
    got = blockcalc.shunt(2.0, 3.3, gain=200)
    assert got.value == pytest.approx(8.2e-3)
    assert got.more["volts_max"] == pytest.approx(3.28) and got.more["watts"] == pytest.approx(0.0328)
    assert got.error == pytest.approx((3.28 - 3.3) / 3.3)
    assert got.source == "TI SBOS741H, section 9.1.2, equations 1, 2 and 3, page 22"
    assert "3.3 V / (2 A x 200) = 0.00825 ohm" in got.sum


def test_a_shunt_over_its_rating_or_under_the_low_swing_is_refused():
    with pytest.raises(blockcalc.Unfit, match="over the resistor's 0.02 W"):
        blockcalc.shunt(2.0, 3.3, gain=200, watts_max=0.02)
    # 1 mA x 8.2 mohm x 200 = 1.64 mV, under the amplifier's 5 mV
    with pytest.raises(blockcalc.Unfit, match="at IMIN, 0.001 A, VOUT = 0.00164 V, not over 0.005 V"):
        blockcalc.shunt(2.0, 3.3, gain=200, amps_min=1e-3, volts_low=5e-3)
    got = blockcalc.shunt(2.0, 3.3, gain=200, amps_min=0.01, volts_low=5e-3)
    assert got.more["volts_min"] == pytest.approx(0.0164)


def test_the_ldo_check_gives_the_dropout_the_dissipation_and_the_junction():
    got = blockcalc.ldo((3.6, 5.25), 3.3, 0.1, (0.238, 0.5), 100.2, 60, 125)
    assert got.more["dropout"] == pytest.approx(0.0476)
    assert got.more["vin_min"] == pytest.approx(3.3476)
    assert got.more["watts"] == pytest.approx(0.195)
    assert got.value == pytest.approx(79.539)
    assert got.error == pytest.approx((125 - 79.539) / 65)
    assert got.source == "TI SLVA079, equation 1, page 2; equations 10 and 11, page 11"


def test_an_ldo_in_dropout_or_too_hot_is_refused_with_its_sum():
    with pytest.raises(blockcalc.Unfit, match=r"VOUT \+ VDO = 3.348 V, not under the least input, 3.34 V"):
        blockcalc.ldo((3.34, 5.25), 3.3, 0.1, (0.238, 0.5), 100.2, 60, 125)
    with pytest.raises(blockcalc.Unfit, match="TJ = 60 C .* = 138.2 C, over 125 C"):
        blockcalc.ldo((3.6, 5.25), 3.3, 0.4, (0.238, 0.5), 100.2, 60, 125)


def test_the_capacitor_is_the_next_value_over_what_the_tolerance_and_the_bias_leave():
    got = blockcalc.capacitor(1e-6, tolerance=0.1, kept=0.6)
    assert got.value == pytest.approx(2.2e-6)
    assert got.more["effective"] == pytest.approx(2.2e-6 * 0.9 * 0.6)
    assert got.error == pytest.approx(0.188, abs=1e-3)


def test_the_buck_output_capacitor_by_the_ripple():
    got = blockcalc.buck_output(5.0, 3.3, 1.5e6, 2.2e-6, 0.01)
    assert got.more["ripple_amps"] == pytest.approx(0.34)
    assert got.more["farads_min"] == pytest.approx(2.8333e-6, rel=1e-4)
    assert got.value == pytest.approx(3.3e-6)
    assert got.source == "TI SLVA477C, equation 2, page 3; equation 12, page 5"


def test_the_fuse_carries_the_load_at_0_7_of_its_rating_and_lets_the_inrush_pass():
    got = blockcalc.fuse(0.5)
    assert got.value == 0.75 and got.more["i2t"] == 0.0020
    assert got.error == pytest.approx((0.525 - 0.5) / 0.525)
    surge = blockcalc.inrush_i2t(100e-6, 5.0, 0.5)
    assert surge == pytest.approx(0.0025)
    # at or under 30 % of the pre-arcing I2t: 0.0025 / 0.3 = 0.00833 A2s, so 2.0 A (0.0101 A2s)
    got = blockcalc.fuse(0.5, surge)
    assert got.value == 2.0 and got.more["i2t_share"] == pytest.approx(0.0025 / 0.0101)
    assert "30 % of the pre-arcing I2t" in got.source
    got = blockcalc.fuse(0.5, surge, pulse=0.9)
    assert got.value == 1.0 and got.more["i2t_share"] == pytest.approx(0.0025 / 0.0028)
    with pytest.raises(blockcalc.Unfit, match=r"at or under 30 % of its pre-arcing I2t"):
        blockcalc.fuse(0.5, 0.25)
    assert "document 28747, page 1" in got.source
    with pytest.raises(blockcalc.Unfit, match="no rating carries 4 A"):
        blockcalc.fuse(4.0)


def test_the_ntc_table_holds_the_resistance_the_voltage_and_the_code():
    assert blockcalc.ntc_ohms(10e3, 3435, 25) == pytest.approx(10e3)
    assert blockcalc.ntc_ohms(10e3, 3435, 0) == pytest.approx(
        10e3 * math.exp(3435 * (1 / 273.15 - 1 / 298.15))
    )
    assert blockcalc.ntc_ohms(10e3, 3435, 0) == pytest.approx(28704, rel=1e-4)
    got = blockcalc.ntc(10e3, 3435, 3.3, 12, celsius=(0, 25, 50), fixed=10e3)
    table = {c: (ohms, volts, code) for c, ohms, volts, code in got.more["table"]}
    assert table[25][1] == pytest.approx(1.65) and table[25][2] == 2048
    assert table[0][2] == round(4095 * 28704 / 38704)
    assert table[0][2] > table[25][2] > table[50][2]
    assert "document 29056, page 1" in got.source


def test_the_ntc_resistor_is_the_series_nearest_at_the_middle_of_the_span():
    got = blockcalc.ntc(10e3, 3435, 3.3, 12, celsius=(-20, 60))
    middle = blockcalc.ntc_ohms(10e3, 3435, 20)
    assert got.value == blockcalc.standard(middle, "E96")
    assert got.error == pytest.approx((got.value - middle) / middle)


def test_the_rc_corner():
    got = blockcalc.rc(1e3, ohms=10e3)
    assert got.value == pytest.approx(16e-9)
    assert got.more["hertz"] == pytest.approx(994.7, rel=1e-4)
    assert got.error == pytest.approx(-0.00528, abs=1e-4)
    back = blockcalc.rc(1e3, farads=16e-9)
    assert back.value == pytest.approx(10e3)
    with pytest.raises(blockcalc.Unfit, match="1 of the 2"):
        blockcalc.rc(1e3)


def test_the_pullup_is_the_greatest_value_between_the_2_bounds():
    got = blockcalc.pullup(3.3, 100e-12)
    assert got.more["min"] == pytest.approx(966.67, rel=1e-4)
    assert got.more["max"] == pytest.approx(3540.66, rel=1e-5)
    assert got.value == 3300
    assert got.more["rise"] == pytest.approx(0.8473 * 3300 * 1.01 * 100e-12)
    assert got.source == "TI SLVA689A, equations 1 and 6 and table 2-1, page 3"
    # 400 pF at 3.3 V: RP(max) = 885 ohm, under RP(min)
    with pytest.raises(blockcalc.Unfit, match="no value of E24 lies between them"):
        blockcalc.pullup(3.3, 400e-12)


@pytest.mark.parametrize(
    "name", ["divider", "shunt", "ldo", "capacitor", "buck_output", "fuse", "ntc", "rc", "pullup"]
)
def test_each_calculator_names_its_source_and_writes_its_sum(name):
    calls = {
        "divider": lambda: blockcalc.divider(4.2, 1.2),
        "shunt": lambda: blockcalc.shunt(2.0, 3.3, gain=200),
        "ldo": lambda: blockcalc.ldo((3.6, 5.25), 3.3, 0.1, (0.238, 0.5), 100.2, 60, 125),
        "capacitor": lambda: blockcalc.capacitor(1e-6),
        "buck_output": lambda: blockcalc.buck_output(5.0, 3.3, 1.5e6, 2.2e-6, 0.01),
        "fuse": lambda: blockcalc.fuse(0.5),
        "ntc": lambda: blockcalc.ntc(10e3, 3435, 3.3, 12),
        "rc": lambda: blockcalc.rc(1e3, ohms=10e3),
        "pullup": lambda: blockcalc.pullup(3.3, 100e-12),
    }
    got = calls[name]()
    assert isinstance(got, blockcalc.Calc)
    assert got.source and got.sum and math.isfinite(got.error)
