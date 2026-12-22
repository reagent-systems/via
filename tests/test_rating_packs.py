"""The rating packs of rules/ratings/: what each holds a part to, and how a project names 1 of them.

The commercial pack's shares are Derating Level III of table D1-2 of the Rome Laboratory Reliability
Engineer's Toolkit, April 1993, pages 38 to 43, the document's own least level (table D1-1, page 37: a
score of 6 or less, of proven designs of standard parts, easily repaired, with a routine safety
program). Where the table names no figure for a kind of part, the pack holds the part to its maker's
own limit and the line says so. The numbers here were read off the pages, not off the pack.
"""

from __future__ import annotations

import json
import shutil
import subprocess
import sys

import pytest
from test_ratings import (
    GND,
    NASA,
    PACKS,
    ROOT,
    board,
    ceramic,
    circuit,
    entry,
    found,
    library,
    project,
    ratings,
)
from test_thermal import ECSS, thermal

CITES = {
    "rome-toolkit-1993": "table D1-1, page 37; table D1-2, pages 38 to 43",
    "rl-tr-92-11": (
        "table 9-2, page 133: the 80 of a chip resistor's greatest temperature is percent of its rated value"
    ),
}

NAME = "commercial-rome-toolkit-1993-level-iii"
PACK = ratings.read_pack(PACKS / f"{NAME}.json")
DOCUMENT = "Rome Laboratory Reliability Engineer's Toolkit, table D1-2"
OWN = "held at the maker's own limit; this pack adds no derating"
RAIL = {"V5": (4.5, 5.5), **GND}


# ---------------------------------------------------------------- what the commercial pack holds


@pytest.mark.parametrize(
    ("stress", "kind", "share", "page"),
    [
        ("capacitor.voltage", "capacitor.ceramic", 0.60, 38),
        ("capacitor.voltage", "capacitor.film", 0.60, 38),
        ("capacitor.voltage", "capacitor.tantalum", 0.60, 38),
        ("capacitor.voltage", "capacitor.electrolytic", 0.80, 38),
        ("connector.current", "connector", 0.70, 38),
        ("diode.reverse", "diode.rectifier", 0.70, 39),
        ("diode.forward_current", "diode.rectifier", 0.75, 39),
        ("diode.forward_current", "diode.led", 0.75, 39),
        ("inductor.heating", "inductor", 0.60, 39),
        ("rail.load", "ic.regulator.linear", 0.80, 40),
        ("rail.load", "ic.digital", 0.80, 40),
        ("fuse.current", "fuse.cartridge", 0.50, 41),
        ("fuse.current", "fuse", 0.50, 41),
        ("relay.contact_current", "relay", 0.40, 42),
        ("resistor.power", "resistor", 0.50, 42),
        ("resistor.voltage", "resistor", 0.75, 42),
        ("thermistor.power", "thermistor", 0.50, 42),
        ("mosfet.drain_source", "transistor.mosfet", 0.75, 42),
        ("bjt.collector_emitter", "transistor.bjt", 0.80, 42),
        ("bjt.collector_current", "transistor.bjt", 0.70, 42),
        ("switch.current", "switch", 0.40, 43),
    ],
)
def test_a_share_is_level_iii_of_the_table_and_names_its_page(stress, kind, share, page):
    rule = PACK.rule(stress, kind)
    assert (rule.max, rule.maker) == (share, False)
    assert "table D1-2" in rule.where and f"page {page}" in rule.where and "Level III" in rule.where


@pytest.mark.parametrize(
    ("kind", "celsius", "page"),
    [
        ("ic.digital", 125, 40),
        ("ic.linear", 125, 40),
        ("ic.regulator.linear", 125, 40),
        ("ic.regulator.switching", 125, 40),
        ("diode.rectifier", 125, 39),
        ("diode.clamp", 125, 39),
        ("diode.led", 125, 39),
        ("transistor.bjt", 135, 42),
        ("transistor.mosfet", 140, 42),
    ],
)
def test_a_junction_s_limit_is_level_iii_of_the_table(kind, celsius, page):
    rule = PACK.junction_rule(kind)
    assert (rule.celsius, rule.share, rule.below) == (celsius, None, None)
    assert f"page {page}" in rule.where


# each stress the command holds, and the kinds of part it is computed for
HELD = {
    "capacitor.voltage": [
        "capacitor.ceramic",
        "capacitor.film",
        "capacitor.tantalum",
        "capacitor.electrolytic",
    ],
    "resistor.voltage": ["resistor"],
    "resistor.power": ["resistor"],
    "resistor.wiper": ["resistor"],
    "resistor.open": ["resistor"],
    "thermistor.voltage": ["thermistor"],
    "thermistor.current": ["thermistor"],
    "thermistor.power": ["thermistor"],
    "varistor.voltage": ["varistor"],
    "varistor.power": ["varistor"],
    "diode.reverse": ["diode.rectifier", "diode.led"],
    "diode.forward_current": ["diode.rectifier", "diode.led"],
    "diode.standoff": ["diode.clamp"],
    "mosfet.drain_source": ["transistor.mosfet"],
    "mosfet.gate_source": ["transistor.mosfet"],
    "mosfet.drain_current": ["transistor.mosfet"],
    "bjt.collector_emitter": ["transistor.bjt"],
    "bjt.collector_current": ["transistor.bjt"],
    "fuse.current": ["fuse", "fuse.cartridge", "fuse.cermet"],
    "fuse.voltage": ["fuse", "fuse.cartridge", "fuse.cermet"],
    "part.temperature": [*ratings.WARM, ratings.VARIABLE],
    "ferrite.current": ["ferrite"],
    "link.current": ["link"],
    "switch.current": ["switch"],
    "switch.voltage": ["switch"],
    "inductor.current": ["inductor"],
    "inductor.heating": ["inductor"],
    "connector.current": ["connector"],
    "relay.coil": ["relay"],
    "relay.contact": ["relay"],
    "relay.contact_current": ["relay"],
    "rail.load": [f"ic.{family}" for family in ratings.FAMILIES],
}


def test_the_commercial_pack_says_of_every_stress_which_of_the_2_it_is():
    """No stress is held at 1.00 without a word: a rule stands for each, a share off the table or the
    maker's own limit, which says what the table does not name."""
    assert set(HELD) == set(ratings.STRESSES)
    for stress, kinds in HELD.items():
        for kind in kinds:
            rule = PACK.rule(stress, kind)
            assert rule is not None, (stress, kind)
            assert rule.maker is (rule.max == 1.0 and not rule.below), (stress, kind)
            assert not rule.maker or "names no" in rule.where, (stress, kind)
    for kind in thermal.THERMAL_KINDS:
        for one in [f"ic.{f}" for f in ratings.FAMILIES] if kind == "ic" else [kind]:
            assert PACK.junction_rule(one) is not None, one


def test_every_shipped_pack_goes_by_its_file_s_name_and_cites_a_document_of_the_index():
    index = json.loads((ROOT / "rules" / "references" / "index.json").read_text(encoding="utf-8"))
    held = {d.get("sha256") for d in index["documents"]}
    files = sorted(PACKS.glob("*.json"))
    assert NAME in [f.stem for f in files]
    for file in files:
        pack = ratings.read_pack(file)
        assert pack.name == file.stem
        assert pack.document["sha256"] in held


# ---------------------------------------------------------------- the lines a board gets


def judge(tmp_path, net, mpns, facts, asked, pack=PACK):
    return ratings.judge(net, mpns, library(tmp_path, *facts), asked, pack)


def test_a_share_of_the_pack_stands_in_the_line_with_its_page(tmp_path):
    net, mpns = circuit(C1=("10u", "C-6V3", {"1": "V5", "2": "GND"}))
    report = judge(tmp_path, net, mpns, [ceramic("C-6V3", 6.3)], project(RAIL))
    (line,) = found(report, "fail")
    assert line.startswith(
        "fail C1 10u between V5 and GND: 5.5 V on 6.3 V rated is 0.87, the limit is 0.60 ["
    )
    assert f"{DOCUMENT}, page 38" in line


@pytest.mark.parametrize(("amps", "status"), [(1.9, "hold"), (2.1, "fail")])
def test_a_part_the_table_does_not_name_is_held_at_the_maker_s_own_limit_and_the_line_says_so(
    tmp_path, amps, status
):
    net, mpns = circuit(
        FB1=("FB", "FB-1", {"1": "V5", "2": "VF"}), C1=("1u", "C-25V", {"1": "VF", "2": "GND"})
    )
    facts = [entry("ferrite", "FB-1", amps=2.0), ceramic("C-25V", 25)]
    report = judge(tmp_path, net, mpns, facts, project(RAIL, amps={"FB1": amps}))
    (line,) = [f.line for f in report.findings if f.part == "FB1"]
    assert line.startswith(f"{status} FB1 FB current, with the {amps:g} A the project states: ")
    assert f"the limit is 1.00, {OWN} [DS-1, rev A: the part's own rating]" in line


def test_a_coil_is_held_to_its_share_of_the_rated_current_and_to_the_whole_of_its_saturation(tmp_path):
    """2 A through a coil rated 3 A (rms) that saturates at 2.1 A: 0.67 of the rated current is over the
    table's 60 %; the saturation current is a limit the table does not name, and 2 A is under it."""
    net, mpns = circuit(
        L1=("2u2", "L-1", {"1": "V5", "2": "VF"}), C1=("1u", "C-25V", {"1": "VF", "2": "GND"})
    )
    coil = entry("inductor", "L-1", tolerance=0.2, amps_saturation=2.1, amps_rms=3.0)
    facts, asked = [coil, ceramic("C-25V", 25)], project(RAIL, amps={"L1": 2.0})
    lines = {f.rule: f.line for f in judge(tmp_path, net, mpns, facts, asked).findings if f.part == "L1"}
    assert lines["inductor.heating"].startswith(
        "fail L1 2u2: the project states 2 A, its rated current is 3 A: the limit is 0.60 of it, 1.8 A ["
    )
    assert f"{DOCUMENT}, page 39" in lines["inductor.heating"]
    assert lines["inductor.current"].startswith("hold ") and OWN in lines["inductor.current"]
    # NASA's pack names no line of a coil, and holds it as it did
    nasa = {f.rule: f.line for f in judge(tmp_path, net, mpns, facts, asked, NASA).findings if f.part == "L1"}
    assert nasa["inductor.heating"] == (
        "hold L1 2u2: the project states 2 A, its rated current is 3 A [DS-1, rev A: the part's own rating]"
    )


def test_a_bipolar_transistor_is_held_to_its_shares(tmp_path):
    """5.5 V on a VCEO of 6 V is 0.92, over 80 %; 0.6 A on 1 A is under 70 %."""
    net, mpns = circuit(
        Q1=("NPN", "Q-1", {"1": "BASE", "2": "GND", "3": "V5"}), J1=("Conn", "J-1", {"1": "BASE", "2": "GND"})
    )
    bjt = entry(
        "transistor.bjt",
        "Q-1",
        transistors=[{"base": "1", "emitter": "2", "collector": "3"}],
        volts_collector_emitter=6,
        amps_collector=1.0,
    )
    asked = project({**RAIL, "BASE": (0.0, 0.7)}, amps={"Q1": 0.6})
    lines = {f.rule: f for f in judge(tmp_path, net, mpns, [bjt], asked).findings if f.part == "Q1"}
    assert lines["bjt.collector_emitter"].status == "fail"
    assert "the limit is 0.80 of it, 4.8 V" in lines["bjt.collector_emitter"].text
    assert lines["bjt.collector_current"].status == "hold"
    assert "the limit is 0.70 of it, 700 mA" in lines["bjt.collector_current"].text


def test_a_contact_s_current_and_its_open_voltage_are_2_lines_of_the_pack(tmp_path):
    """The table derates a relay's current, 40 % for the load it derates the most (inductive), since the
    facts do not say which load it is; it names no figure for the voltage of an open contact."""
    net, mpns = circuit(
        K1=("RLY", "K-1", {"1": "COIL", "2": "GND", "3": "V5", "4": "OUT"}),
        R1=("100", "R-BIG", {"1": "OUT", "2": "GND"}),
    )
    relay = entry(
        "relay",
        "K-1",
        coil={"pins": ["1", "2"], "volts_max": 6, "celsius": 85, "page": 1},
        contacts={"pairs": [["3", "4"]], "amps": 1.0, "volts": 30, "page": 2},
    )
    big = entry("resistor", "R-BIG", tolerance=0.01, watts=1, volts=200)
    asked = project({**RAIL, "COIL": (0.0, 5.5)}, amps={"K1.3": 0.5}, ambient=25)
    found_ = [f for f in judge(tmp_path, net, mpns, [relay, big], asked).findings if f.part.startswith("K1")]
    lines = {f.rule: f for f in found_}
    assert (
        lines["relay.contact_current"].status == "fail"
        and "the limit is 0.40" in lines["relay.contact_current"].text
    )
    assert lines["relay.contact"].status == "hold" and OWN in lines["relay.contact"].text
    assert lines["relay.coil"].status == "hold" and OWN in lines["relay.coil"].text
    nasa = judge(tmp_path, net, mpns, [relay, big], asked, NASA).findings
    assert {f.rule for f in nasa if f.part.startswith("K1")} == {"relay.coil", "relay.contact"}


def test_a_tantalum_capacitor_past_the_table_s_greatest_temperature_has_no_share_left(tmp_path):
    """The table's row of a solid tantalum: 60 % of the voltage, and 85 C at the most."""
    net, mpns = circuit(C1=("10u", "T-25V", {"1": "V5", "2": "GND"}))
    warm = {"max": 125, "row": "Operating temperature", "page": 1}
    facts = [entry("capacitor.tantalum", "T-25V", tolerance=0.1, volts=25, operating=warm)]
    for ambient, status in ((85, "hold"), (86, "fail")):
        report = judge(tmp_path, net, mpns, facts, project(RAIL, ambient=ambient))
        assert [f.status for f in report.findings] == [status, "hold"], ambient


@pytest.mark.parametrize(
    ("kind", "below", "page"),
    [
        ("capacitor.ceramic", 10, 38),
        ("capacitor.film", 10, 38),
        ("capacitor.electrolytic", 20, 38),
        ("resistor.variable", 35, 42),
        ("thermistor", 20, 42),
    ],
)
def test_a_margin_under_the_greatest_temperature_is_level_iii_of_the_table(kind, below, page):
    rule = PACK.rule("part.temperature", kind)
    assert rule.below == below
    assert f"page {page}" in rule.where and "Temp from Max Limit" in rule.where


@pytest.mark.parametrize(
    ("ambient", "share"), [(25, 0.50), (72.5, 0.50), (93.75, 0.25), (115, 0.0), (116, 0.0)]
)
def test_a_resistor_s_share_falls_so_its_body_stays_40_c_under_its_greatest_temperature(ambient, share):
    """The toolkit's page 42, the row Film: 50 % of the power, 40 C from the maximum limit. A maker's part of
    70 C and 155 C rises 155 - 70 = 85 C at its rated power, so 42.5 C at half of it: 155 - 40 = 115 C is
    reached at 72.5 C of ambient, and at 115 C with no power at all."""
    rule = PACK.rule("resistor.power", "resistor")
    assert ratings.factor(rule, ambient)[0] == pytest.approx(share, abs=1e-12)
    assert "Film" in rule.where and "page 42" in rule.where
    # never over the maker's own curve, a line from 1 at 70 C to 0 at 155 C
    assert share <= min(1.0, max(0.0, (155 - ambient) / 85))


def hot_resistor(tmp_path, ambient, pack=PACK, volts=5.0, **more):
    """The power line of a 1 kohm resistor of 0.1 W across `volts`. Its curve is made up for the test: the
    whole power up to 70 C and none at 100 C, a line that falls faster than a chip resistor's."""
    net, mpns = circuit(R1=("1k", "R-HOT", {"1": "V5", "2": "GND"}))
    curve = {"of": "watts", "points": [[70, 1], [100, 0]], "figure": "figure 1", "page": 2, **more}
    facts = [entry("resistor", "R-HOT", tolerance=0, watts=0.1, volts=50, derating=curve)]
    asked = project({"V5": (volts, volts), **GND}, ambient=ambient)
    report = judge(tmp_path, net, mpns, facts, asked, pack)
    return next(f for f in report.findings if f.part == "R1" and f.rule == "resistor.power")


@pytest.mark.parametrize("pack", [PACK, NASA, ECSS], ids=lambda p: p.name)
def test_no_pack_allows_a_resistor_more_than_its_maker_s_own_curve(tmp_path, pack):
    """At 97 C the maker allows 3/30 = 0.10 of 0.1 W. 5 V on 1 kohm is 25 mW, 0.25 of it; 3 V is 9 mW,
    0.09. The least of the pack's share and the maker's is the limit: the 2 are not multiplied."""
    share = ratings.factor(pack.rule("resistor.power", "resistor"), 97)[0]
    assert share > 0.10  # the pack alone would allow more than the maker does
    line = hot_resistor(tmp_path, 97, pack)
    assert line.status == "fail"
    assert "is 0.25, the limit is 0.10, by its maker's own curve (figure 1, p 2)" in line.text
    assert line.source.endswith(": the part's own rating")  # the maker's limit, on its own document
    assert hot_resistor(tmp_path, 97, pack, volts=3.0).status == "hold"


def test_a_resistor_s_curve_above_the_pack_s_share_changes_nothing(tmp_path):
    line = hot_resistor(tmp_path, 60)
    assert line.status == "hold" and line.text.endswith("the limit is 0.50")


@pytest.mark.parametrize("ambient", [None, 101])
def test_a_resistor_whose_curve_cannot_be_read_is_not_judged(tmp_path, ambient):
    line = hot_resistor(tmp_path, ambient)
    assert line.status == "not judged" and "figure 1, p 2" in line.text


def test_a_resistor_s_curve_is_of_its_power(tmp_path):
    with pytest.raises(ratings.Refusal, match="of: one of watts is asked"):
        hot_resistor(tmp_path, 60, of="volts")


# ---------------------------------------------------------------- a part's own greatest temperature


def capacitor(tmp_path, kind, ambient, pack=PACK, volts=5.0, **more):
    """The lines of a 10 V capacitor from V5 to ground, at the board's greatest ambient."""
    net, mpns = circuit(C1=("10u", "C-10V", {"1": "V5", "2": "GND"}))
    facts = [entry(kind, "C-10V", tolerance=0.1, volts=10, **more)]
    asked = project({"V5": (volts, volts), **GND}, ambient=ambient)
    report = judge(tmp_path, net, mpns, facts, asked, pack)
    return report, {f.rule.rpartition(".")[2]: f for f in report.findings}


@pytest.mark.parametrize(
    ("kind", "most"), [("capacitor.ceramic", 75), ("capacitor.film", 75), ("capacitor.electrolytic", 65)]
)
def test_a_capacitor_past_the_table_s_margin_under_its_greatest_temperature_fails(tmp_path, kind, most):
    """Page 38: 10 C under the maximum limit for a ceramic and a film part, 20 C for an electrolytic one; the
    part here is rated to 85 C."""
    warm = {"max": 85, "row": "Category temperature range", "page": 3}
    for ambient, status in ((most, "hold"), (most + 1, "fail"), (200, "fail")):
        line = capacitor(tmp_path, kind, ambient, operating=warm)[1]["temperature"]
        assert line.status == status, (ambient, line.text)
        assert f"the limit is {most} C" in line.text and "table D1-2, page 38" in line.source
    # with no rule of its own in the pack, the maker's limit alone holds it
    for ambient, status in ((85, "hold"), (86, "fail")):
        line = capacitor(tmp_path, kind, ambient, NASA, operating=warm)[1]["temperature"]
        assert line.status == status and line.source == "DS-1, rev A, p 3"


@pytest.mark.parametrize("ambient", [60, None])
def test_a_capacitor_whose_facts_give_no_greatest_temperature_is_not_judged_by_the_table(tmp_path, ambient):
    report, lines = capacitor(tmp_path, "capacitor.ceramic", ambient)
    assert lines["temperature"].status == "not judged" and "write `operating`" in lines["temperature"].text
    assert ratings.verdict(report, strict=True) == ("RATINGS HELD, 1 NOT JUDGED", 1)
    # a pack that names no such margin says that the ambient is held to nothing
    report, lines = capacitor(tmp_path, "capacitor.ceramic", ambient, NASA)
    assert "temperature" not in lines
    said = [n for n in report.notes if n.startswith("C1: their facts give no greatest temperature")]
    assert len(said) == (ambient is not None)


@pytest.mark.parametrize(
    "kind", ["capacitor.ceramic", "capacitor.film", "capacitor.tantalum", "capacitor.electrolytic"]
)
@pytest.mark.parametrize("pack", [PACK, NASA, ECSS], ids=lambda p: p.name)
def test_a_capacitor_is_held_to_its_maker_s_curve_of_its_voltage(tmp_path, kind, pack):
    """At 85 C the curve here allows 0.30 of 10 V, under every pack's share: 4 V fails."""
    curve = {"of": "volts", "points": [[65, 1], [85, 0.3]], "figure": "figure 2", "page": 4}
    line = capacitor(tmp_path, kind, 85, pack, 4.0, derating=curve)[1]["voltage"]
    assert (
        line.status == "fail" and "the limit is 0.30, by its maker's own curve (figure 2, p 4)" in line.text
    )
    assert capacitor(tmp_path, kind, 86, pack, 4.0, derating=curve)[1]["voltage"].status == "not judged"
    with pytest.raises(ratings.Refusal, match="of: one of volts is asked"):
        capacitor(tmp_path, kind, 60, pack, derating={**curve, "of": "farads"})


@pytest.mark.parametrize("row", ["Storage temperature", "Soldering temperature", "Tstg"])
def test_a_greatest_temperature_is_no_storage_and_no_soldering_row(tmp_path, row):
    with pytest.raises(ratings.Refusal, match="operating: row: .* is a storage or a soldering temperature"):
        capacitor(tmp_path, "capacitor.ceramic", 60, operating={"max": 150, "row": row, "page": 1})


def trimmer(tmp_path, ambient, **more):
    net, mpns = circuit(RV1=("10k", "POT-1", {"1": "V5", "2": "GND", "3": "GND"}))
    wiper = {"pin": "2", "ends": ["1", "3"], "page": 1}
    facts = [entry("resistor", "POT-1", tolerance=0.1, watts=0.2, volts=50, wiper=wiper, **more)]
    report = judge(tmp_path, net, mpns, facts, project(RAIL, ambient=ambient))
    return {f.rule: f for f in report.findings if f.part == "RV1"}


def test_a_trimmer_is_held_to_the_row_of_a_variable_resistor(tmp_path):
    """Page 42, Variable: 50 % of the power, 35 C under the maximum limit. A part of 125 C stops at 90 C."""
    warm = {"max": 125, "row": "Operating temperature range", "page": 1}
    for ambient, status in ((90, "hold"), (91, "fail")):
        lines = trimmer(tmp_path, ambient, operating=warm)
        assert lines["resistor.variable.temperature"].status == status
        assert "the row Resistors, Variable" in lines["resistor.variable.power"].source
    assert trimmer(tmp_path, 75)["resistor.variable.temperature"].status == "not judged"


def test_a_resistor_past_the_pack_s_knee_with_no_curve_of_its_maker_s_is_named(tmp_path):
    net, mpns = circuit(R1=("1k", "R-1", {"1": "V5", "2": "GND"}))
    facts = [entry("resistor", "R-1", tolerance=0.01, watts=0.5, volts=50)]
    for ambient, count in ((72, 0), (73, 1)):
        notes = judge(tmp_path, net, mpns, facts, project(RAIL, ambient=ambient)).notes
        assert len([n for n in notes if n.startswith("R1: its facts give no `derating`")]) == count


# ---------------------------------------------------------------- an LED's curve, and an open part's voltage


@pytest.mark.parametrize("pack", [PACK, NASA, ECSS], ids=lambda p: p.name)
def test_an_led_is_held_to_its_maker_s_curve(tmp_path, pack):
    """At 90 C its curve allows 0.13 of 30 mA, 4 mA: 22 mA fails under every pack."""
    net, mpns = circuit(D1=("LED", "LED-1", {"1": "GND", "2": "V5"}))
    curve = {"of": "amps_forward", "points": [[25, 1], [100, 0]], "figure": "figure 3", "page": 2}
    led = entry(
        "diode.led", "LED-1", diodes=[{"anode": "2", "cathode": "1"}], amps_forward=0.03, derating=curve,
        ambient={"max": 100, "row": "Operating ambient temperature", "page": 1},
    )  # fmt: skip
    for amps, status in ((0.022, "fail"), (0.003, "hold")):
        report = judge(tmp_path, net, mpns, [led], project(RAIL, amps={"D1": amps}, ambient=90), pack)
        line = next(f for f in report.findings if f.part == "D1" and f.rule.endswith("forward_current"))
        assert line.status == status and "the limit is 0.13, by its maker's own curve" in line.text


def opened(tmp_path, kind, volts, pack=PACK, stated=(0.0, 60.0), rms=None, **rating):
    """S1 from LINE to OUT, where 1 capacitor stands: nothing but S1 feeds OUT."""
    net, mpns = circuit(
        S1=("S", "S-1", {"1": "LINE", "2": "OUT"}), C1=("1u", "C-1K", {"1": "OUT", "2": "GND"})
    )
    rating = rating or {"volts": volts}
    asked = project({"LINE": stated, **GND}, amps={"S1": 0.1})
    asked.rms.update({"S1": rms} if rms else {})
    lib = library(tmp_path, entry(kind, "S-1", amps=1, **rating), ceramic("C-1K", 1000))
    ratings.check_stated(asked, net, mpns, lib)
    report = ratings.judge(net, mpns, lib, asked, pack)
    return next(f for f in report.findings if f.part == "S1" and f.rule.endswith(".voltage"))


@pytest.mark.parametrize("pack", [PACK, NASA, ECSS], ids=lambda p: p.name)
@pytest.mark.parametrize("kind", ["fuse", "fuse.cartridge", "fuse.cermet", "switch"])
def test_a_fuse_and_a_switch_stand_their_line_open(tmp_path, kind, pack):
    """60 V on a part of 32 V fails and on one of 63 V holds: the net behind it is dead once it is open."""
    line = opened(tmp_path, kind, 32, pack)
    assert line.status == "fail" and "60 V on 32 V rated is 1.88, the limit is 1.00" in line.text
    # a negative supply stands across it as a positive one does
    assert "60 V on 32 V rated" in opened(tmp_path, kind, 32, pack, stated=(-60.0, 0.0)).text
    held = opened(tmp_path, kind, 63, pack)
    assert held.status == "hold" and (OWN in held.text) is (pack is PACK)


@pytest.mark.parametrize("kind", ["fuse", "switch"])
def test_a_fuse_or_a_switch_on_a_sinusoidal_line_is_held_to_its_rms_rating(tmp_path, kind):
    """230 V RMS has a crest of 325 V: over 250 V as a direct voltage, under it as an RMS one."""
    line, swing = {"volts_rms": 250}, (-325.0, 325.0)
    assert opened(tmp_path, kind, 0, stated=swing, rms=230, **line).status == "hold"
    assert opened(tmp_path, kind, 0, stated=(-368.0, 368.0), rms=260, **line).status == "fail"
    assert opened(tmp_path, kind, 250, stated=swing).status == "fail"
    assert opened(tmp_path, kind, 250, stated=swing, rms=230).status == "not judged"  # no RMS rating given
    assert opened(tmp_path, kind, 0, stated=(-600.0, 600.0), rms=230, **line).status == "fail"


def test_a_fuse_with_no_voltage_rating_is_not_judged(tmp_path):
    net, mpns = circuit(F1=("F", "F-1", {"1": "V5", "2": "GND"}))
    report = judge(tmp_path, net, mpns, [entry("fuse", "F-1", amps=1)], project(RAIL))
    assert found(report, "not judged") == [
        "not judged F1 F open between V5 and GND: its facts hold no voltage rating"
    ]


def test_a_switch_between_2_supplies_of_opposite_sign_stands_both(tmp_path):
    net, mpns = circuit(S1=("S", "S-1", {"1": "P", "2": "N"}))
    facts = [entry("switch", "S-1", amps=1, volts=20)]
    report = judge(tmp_path, net, mpns, facts, project({"P": (12.0, 12.0), "N": (-12.0, -12.0)}))
    assert "24 V on 20 V rated is 1.20" in found(report, "fail")[0]


def test_a_drain_current_rated_at_1_temperature_is_named(tmp_path):
    net, mpns = circuit(Q1=("FET", "Q-1", {"1": "G", "2": "GND", "3": "V5"}))
    fet = {"transistors": [{"gate": "1", "drain": "3", "source": "2"}], "volts_drain_source": 20,
           "volts_gate_source": 8}  # fmt: skip
    asked = project({**RAIL, "G": (0.0, 3.3)}, amps={"Q1": 1}, ambient=60)
    for amps, count in ((4, 1), ([[25, 4], [70, 3]], 0)):
        facts = [entry("transistor.mosfet", "Q-1", amps_drain=amps, **fet)]
        notes = judge(tmp_path, net, mpns, facts, asked).notes
        assert len([n for n in notes if n.startswith("Q1: its drain current is rated at 1 temp")]) == count


# ---------------------------------------------------------------- never above a maker's own maximum


@pytest.mark.parametrize("pack", [PACK, NASA, ECSS], ids=lambda p: p.name)
@pytest.mark.parametrize("rated", [70.0, 85.0, 105.0, 125.0, 150.0, 175.0])
def test_no_pack_s_junction_limit_is_above_the_maker_s_own_maximum(pack, rated):
    for rule in pack.junction:
        assert thermal.limit(rule, rated)[0] <= rated, rule.id


def test_a_junction_is_held_to_the_maker_s_maximum_where_the_table_s_is_above_it():
    rule = PACK.junction_rule("ic.linear")
    assert thermal.limit(rule, 150, 150) == (125, "125 C")
    assert thermal.limit(rule, 105, 105) == (105, "105 C, the maker's own greatest, under 125 C")


def test_a_junction_is_held_to_the_maker_s_operating_maximum_where_the_facts_give_one():
    """An absolute maximum of 150 C and a recommended operating junction of 115 C: the part is outside its
    recommended conditions at 120 C, whatever the table allows."""
    rule = PACK.junction_rule("ic.regulator.linear")
    most, how = thermal.limit(rule, 150, 115)
    assert most == 115 and how == "115 C, the maker's own greatest, under 125 C"
    said = thermal.limit(rule, 150)[1]
    assert said == "125 C, and its facts give no recommended operating junction (`junction_operating`)"
    # a pack that already stands under the maker's maximum by a share or a margin reads as it did
    nasa = NASA.junction_rule("ic.regulator.linear")
    assert thermal.limit(nasa, 150)[1] == "85 C, the least of 85 C, 0.7 x 150 C and 150 C - 40 C"
    assert thermal.limit(nasa, 150, 80)[0] == 80


def test_the_facts_take_a_recommended_operating_junction_no_greater_than_the_absolute_one(tmp_path):
    term = {"junction_max": 150, "junction_operating": 125, "theta_ja": 60, "page": 4}
    diode = {"diodes": [{"anode": "2", "cathode": "1"}], "volts_reverse": 40}
    (fact,) = library(tmp_path, entry("diode.rectifier", "D-1", thermal=term, **diode))
    assert fact.data["thermal"]["junction_operating"] == 125
    with pytest.raises(ratings.Refusal, match="junction_operating: 160 is above junction_max, 150"):
        library(
            tmp_path, entry("diode.rectifier", "D-1", thermal={**term, "junction_operating": 160}, **diode)
        )


@pytest.mark.parametrize("share", [1.01, 2])
def test_a_pack_with_a_share_above_the_part_s_rating_is_refused(tmp_path, share):
    data = json.loads((PACKS / f"{NAME}.json").read_text(encoding="utf-8"))
    data["rules"][0]["max"] = share
    (tmp_path / "p.json").write_text(json.dumps(data), encoding="utf-8")
    with pytest.raises(ratings.Refusal, match="rule 1: max"):
        ratings.read_pack(tmp_path / "p.json")


@pytest.mark.parametrize(
    ("change", "said"),
    [
        ({"max": 0.5}, "`max` is no key here"),
        ({"maker_limit": True}, "`below_rating` and `maker_limit`: a rule holds 1 of them"),
        ({"below_rating": 0}, "below_rating: 0 is not above 0"),
        ({"below_rating": -5}, "below_rating: -5 is not above 0"),
        ({"stress": "capacitor.voltage"}, "`below_rating` is no key here"),
    ],
)
def test_a_rule_of_a_temperature_takes_a_margin_and_no_share(tmp_path, change, said):
    data = json.loads((PACKS / f"{NAME}.json").read_text(encoding="utf-8"))
    rule = next(r for r in data["rules"] if r["stress"] == "part.temperature")
    (tmp_path / "p.json").write_text(json.dumps({**data, "rules": [{**rule, **change}]}), encoding="utf-8")
    with pytest.raises(ratings.Refusal, match=said):
        ratings.read_pack(tmp_path / "p.json")


def test_a_rule_that_holds_the_maker_s_own_limit_takes_no_share_beside_it(tmp_path):
    data = json.loads((PACKS / f"{NAME}.json").read_text(encoding="utf-8"))
    rule = next(r for r in data["rules"] if "maker_limit" in r)
    for change, said in (
        ({"max": 0.5}, "a rule holds 1 of them"),
        ({"maker_limit": 1}, "maker_limit: true is asked"),
        ({"above": {"temperature": "ambient", "celsius": 70, "falls_to": 0, "at": 100}}, "above"),
    ):
        broken = {**data, "rules": [{**rule, **change}]}
        (tmp_path / "p.json").write_text(json.dumps(broken), encoding="utf-8")
        with pytest.raises(ratings.Refusal, match=said):
            ratings.read_pack(tmp_path / "p.json")


# ---------------------------------------------------------------- how a project names its pack


def stated(tmp_path, data: dict):
    (tmp_path / "ratings.json").write_text(json.dumps(data), encoding="utf-8")
    net = board(C1={"1": "V5", "2": "GND"})
    return ratings.read_project(tmp_path / "ratings.json", net)


def test_a_project_that_names_no_pack_keeps_the_default_and_the_line_says_so(tmp_path):
    asked = stated(tmp_path, {"nets": {}})
    assert asked.pack == ratings.DEFAULT_PACK == "nasa-eee-inst-002" == ratings.FIRST["pack"]
    assert ratings.pack_line_of(tmp_path, PACKS) == (
        "rating pack nasa-eee-inst-002, the default (ratings.json names none): NASA Goddard Space "
        "Flight Center, "
        "EEE-INST-002 (NASA/TP-2003-212242), May 2003, with Addendum 1 of April 2008, "
        "https://nepp.nasa.gov/docuploads/FFB52B88-36AE-4378-A05B2C084B5EE2CC/EEE-INST-002_add1.pdf"
    )


def test_the_pack_s_line_names_it_and_its_document(tmp_path):
    stated(tmp_path, {"pack": NAME, "nets": {}})
    line = ratings.pack_line_of(tmp_path, PACKS)
    assert line.startswith(f"rating pack {NAME}: Rome Laboratory") and PACK.document["url"] in line
    (tmp_path / "ratings.json").unlink()
    assert ratings.pack_line_of(tmp_path, PACKS) == ""


def test_with_no_ratings_json_the_pack_of_the_junctions_is_the_one_named(tmp_path):
    (tmp_path / "sim").mkdir()
    for text, count in ((json.dumps({"pack": NAME}), 1), ("{}", 0), ("[]", 0), ("{", 0)):
        (tmp_path / "sim" / "thermal.json").write_text(text, encoding="utf-8")
        assert ratings.pack_line_of(tmp_path, PACKS).count(f"rating pack {NAME}: ") == count, text
    (tmp_path / "sim" / "thermal.json").write_text(json.dumps({"pack": NAME}), encoding="utf-8")
    (tmp_path / "ratings.json").write_text("{", encoding="utf-8")  # a file that is no JSON names none
    assert ratings.pack_line_of(tmp_path, PACKS) == ""


@pytest.mark.parametrize(
    "name", ["house.json", "./house.json", "house", "mil-hdbk", "", "../ratings/nasa-eee-inst-002", "README"]
)
def test_a_pack_that_is_none_of_via_s_is_refused_a_file_of_the_project_too(tmp_path, name):
    shutil.copy(PACKS / "nasa-eee-inst-002.json", tmp_path / "house.json")
    shutil.copy(PACKS / "nasa-eee-inst-002.json", tmp_path / "house")
    with pytest.raises(ratings.Refusal) as caught:
        ratings.find_pack(name, PACKS)
    assert str(caught.value) == (
        f"ratings.json: pack: `{name}` is no pack; Via holds {NAME}, ecss-q-st-30-11c-rev2, "
        "nasa-eee-inst-002, and takes no pack file of a project"
    )


def test_a_pack_s_own_path_is_no_name_of_it():
    with pytest.raises(ratings.Refusal, match="is no pack"):
        ratings.find_pack(str(PACKS / "nasa-eee-inst-002.json"), PACKS)


@pytest.mark.parametrize(
    ("where", "data"),
    [
        ("nets: V5", {"nets": {"V5": {"volts": [0, 5], "source": "x", "pack": NAME}}}),
        ("parts: C1", {"nets": {}, "parts": {"C1": {"volts": 5, "source": "x", "pack": NAME}}}),
        ("ambient", {"nets": {}, "ambient": {"max": 60, "source": "x", "pack": NAME}}),
        ("pack: text is asked", {"nets": {}, "pack": {"default": NAME, "C1": "nasa-eee-inst-002"}}),
        ("pack: text is asked", {"nets": {}, "pack": [NAME, "nasa-eee-inst-002"]}),
    ],
)
def test_no_part_and_no_net_names_a_pack_of_its_own(tmp_path, where, data):
    with pytest.raises(ratings.Refusal, match=f"^ratings.json: {where}"):
        stated(tmp_path, {"pack": "nasa-eee-inst-002", **data})


# ---------------------------------------------------------------- 1 pack in 1 run

BOARDS = ROOT / "tests" / "boards"
CLI = ROOT / "tools" / "workcenter"


def say(*args) -> tuple[int, str]:
    proc = subprocess.run(
        [sys.executable, str(CLI), *map(str, args)], capture_output=True, text=True, check=False
    )
    return proc.returncode, proc.stdout + proc.stderr


def thermal_board(tmp_path, pack: str | None):
    """pass-sim-thermal, whose sim/thermal.json names the ECSS pack, beside a ratings.json that names "
    "`pack`."""
    target = tmp_path / "board"
    shutil.copytree(
        BOARDS / "pass-sim-thermal", target, ignore=shutil.ignore_patterns("build", "*.kicad_prl")
    )
    if not (tmp_path / "library").exists() and (BOARDS / "library").is_dir():
        shutil.copytree(BOARDS / "library", tmp_path / "library")
    if pack is not None:
        (target / "ratings.json").write_text(json.dumps({"pack": pack, "nets": {}}), encoding="utf-8")
    return target


@pytest.mark.engine
@pytest.mark.skipif(shutil.which("ngspice") is None, reason="ngspice is not installed")
def test_a_board_whose_2_files_name_2_packs_is_judged_by_neither(tmp_path):
    folder = thermal_board(tmp_path, NAME)
    code, text = say("sim", folder)
    assert code == 1
    assert (
        f"thermal: sim/thermal.json names the rating pack ecss-q-st-30-11c-rev2 and ratings.json "
        f"{NAME}: 1 board is "
        "judged by 1 pack: name the same pack in both files"
    ) in text
    assert "junction " not in text.split("1 pack: name")[1]


@pytest.mark.engine
@pytest.mark.skipif(shutil.which("ngspice") is None, reason="ngspice is not installed")
def test_sim_names_the_pack_that_judged_the_junctions_on_a_line_of_its_own(tmp_path):
    folder = thermal_board(tmp_path, None)
    code, text = say("sim", folder)
    assert code == 0, text
    (line,) = [row for row in text.splitlines() if row.startswith("rating pack ")]
    assert line.startswith("rating pack ecss-q-st-30-11c-rev2: European Cooperation")
    record = json.loads(say("sim", folder, "--json")[1])
    assert record[0]["details"]["thermal"]["pack_line"] == line
    assert json.loads(say("next", folder, "--json")[1])["pack"] == line


@pytest.mark.engine
@pytest.mark.skipif(shutil.which("kicad-cli") is None, reason="kicad-cli is not installed")
def test_ratings_gates_next_the_report_and_the_json_all_name_the_pack(tmp_path):
    shutil.copytree(
        BOARDS / "pass-ratings-node", tmp_path / "node", ignore=shutil.ignore_patterns("build", "*.kicad_prl")
    )
    shutil.copytree(BOARDS / "library", tmp_path / "library")
    folder = tmp_path / "node"
    data = json.loads((folder / "ratings.json").read_text(encoding="utf-8"))
    (folder / "ratings.json").write_text(json.dumps({**data, "pack": NAME}), encoding="utf-8")
    line = ratings.pack_line_of(folder, PACKS)
    code, text = say("ratings", folder)
    assert code == 0 and text.splitlines().count(line) == 1, text
    record = json.loads((folder / "build" / "ratings" / "report.json").read_text(encoding="utf-8"))
    assert record["details"]["pack"] == NAME and record["details"]["pack_line"] == line
    assert line in (folder / "build" / "ratings" / "report.md").read_text(encoding="utf-8").splitlines()
    page = tmp_path / "gates.md"
    text = say("gates", folder, "--report", page)[1]
    assert text.splitlines().count(line) == 1, text
    assert line in page.read_text(encoding="utf-8").splitlines()
    gates = json.loads((folder / "build" / "gates.json").read_text(encoding="utf-8"))
    assert all(r["details"]["rating_pack"] == line for r in gates)
    assert any(line in row for row in say("next", folder)[1].splitlines())
    assert json.loads(say("next", folder, "--json")[1])["pack"] == line
    # the same board under another pack: the record of the first is not held
    (folder / "ratings.json").write_text(json.dumps({**data, "pack": "nasa-eee-inst-002"}), encoding="utf-8")
    said = say("gates", folder)[1]
    assert (
        f"RATINGS not held: the last run judged by the pack {NAME}, and ratings.json names nasa-eee-inst-002"
        in said
    )
