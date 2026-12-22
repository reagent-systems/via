"""Part kinds of several elements, varistors and fusible resistors, and 2 readings of a switching regulator.

- A part of several elements in 1 body (`assembly`): each element is held by its own rating, as a part of its
  kind is. The facts are ALPS Alpine's RKJXV122400R page (2 potentiometers of 10 kohm, 5 V DC and 0.0125 W,
  and a push switch of 50 mA at 12 V DC, -10 to 70 C), kept in examples/universal-controller/library/alps/.
- A varistor (`varistor`): Vishay's VDRS07H060 (60 V RMS, 85 V DC, 29081, page 2; 0.25 W, 29079, page 3;
  0.5 mA at the most at 85 V DC, 29079, page 4).
- A fusible resistor: Vishay's NFR25H (0.5 W, 350 V, 5 %, 28737, page 1; its fusing curves, page 4).
- A high-side buck whose feedback divider ends on its own floating SOURCE pin: Power Integrations' LNK3205
  (VFB 1.97 to 2.03 V, -0.3 to 7 V on FB), drawn as examples/fan-bulb/v0.2/driver draws it.
- The load-step question: a current stated on a regulator's input is no load on its output.
"""

from __future__ import annotations

import copy
import importlib

import pytest
from test_rating_packs import PACK, thermal
from test_ratings import (
    GND,
    NASA,
    PACKS,
    ROOT,
    ceramic,
    circuit,
    entry,
    found,
    library,
    project,
    ratings,
)

simneeds = importlib.import_module("simneeds")  # test_ratings puts tools/ on the path

CITES = {
    "vishay-29081": "page 2: the 60 V row",
    "vishay-29079": "page 3: the rated dissipation; page 4: the leakage current at 85 VDC",
    "vishay-28737": "page 1: the technical specifications; page 4: the fusing characteristics",
}

STICK = {
    "elements": [
        {
            "name": "X",
            "kind": "resistor",
            "pins": ["A1", "A2", "A3"],
            "ohms": 10000,
            "watts": 0.0125,
            "volts": 5,
            "wiper": {"pin": "A2", "ends": ["A1", "A3"], "page": 1},
        },
        {
            "name": "Y",
            "kind": "resistor",
            "pins": ["B1", "B2", "B3"],
            "ohms": 10000,
            "watts": 0.0125,
            "volts": 5,
            "wiper": {"pin": "B2", "ends": ["B1", "B3"], "page": 1},
        },
        {"name": "push", "kind": "switch", "pins": ["a", "d"], "amps": 0.05, "volts": 12},
    ],
    "operating": {"max": 70, "row": "Operating temperature range", "page": 1},
    "nc": {"numbers": ["MP"], "page": 1},
}
PINS = {
    "A1": "V33", "A2": "X", "A3": "GND", "B1": "V33", "B2": "Y", "B3": "GND",
    "a": "CLICK", "d": "GND", "MP": "GND",
}  # fmt: skip
ADC = entry(
    "ic",
    "ADC-1",
    family="linear",
    pins=[
        {"numbers": ["1"], "name": "VDD", "role": "supply", "abs": [-0.3, 6], "amps": 0.001, "page": 1},
        {"numbers": ["2"], "name": "GND", "role": "ground", "page": 1},
        {"numbers": ["3"], "name": "AIN0", "role": "analog", "abs": [-0.3, 6], "page": 1},
        {"numbers": ["4"], "name": "AIN1", "role": "analog", "abs": [-0.3, 6], "page": 1},
        {"numbers": ["5"], "name": "DIN", "role": "input", "abs": [-0.3, 6], "page": 1},
    ],
)


def stick(tmp_path, rail=(3.0, 3.6), ambient=40.0, pack=NASA, amps=None, pins=PINS, **more):
    net, mpns = circuit(
        SL=("STICK", "RKJXV122400R", pins),
        R1=("10k", "R-0402", {"1": "V33", "2": "CLICK"}),
        U1=("ADC", "ADC-1", {"1": "V33", "2": "GND", "3": "X", "4": "Y", "5": "CLICK"}),
    )
    pull = entry("resistor", "R-0402", tolerance=0.01, watts=0.0625, volts=50)
    facts = library(
        tmp_path, entry("assembly", "RKJXV122400R", **{**copy.deepcopy(STICK), **more}), ADC, pull
    )
    asked = project({"V33": rail, **GND}, ambient=ambient, amps=amps or {"SL.a": 0.00036})
    ratings.check_stated(asked, net, mpns, facts)
    return ratings.judge(net, mpns, facts, asked, pack)


def of(report, part: str) -> dict[str, ratings.Finding]:
    return {f.rule: f for f in report.findings if f.part == part or f.part.startswith(f"{part}.")}


def test_each_element_of_a_joystick_is_held_by_its_own_rating(tmp_path):
    """3.6 V on 5 V is 0.72 of a potentiometer's; 3.6^2 / 10k = 1.3 mW on 12.5 mW is 0.10; the push switch
    stands 3.6 V open of its 12 V and carries its pull-up's 0.36 mA of 50 mA; 40 C is under 70 C."""
    report = stick(tmp_path)
    assert found(report, "fail") == found(report, "not judged") == []
    for name in ("SL/X", "SL/Y"):
        lines = of(report, name)
        assert "3.6 V on 5 V rated is 0.72, the limit is 0.80" in lines["resistor.voltage"].text
        assert "1.3 mW on 12.5 mW rated is 0.10, the limit is 0.50" in lines["resistor.power"].text
        assert "its maker prints no tolerance" in lines["resistor.power"].text
        assert "no steady current: only pins that take none" in lines["resistor.wiper"].text
    push = of(report, "SL/push")
    assert "360 uA on 50 mA rated" in push["switch.current"].text
    assert "3.6 V on 12 V rated is 0.30" in push["switch.voltage"].text
    assert of(report, "SL")["assembly.operating"].text == (
        "SL STICK: the board's greatest ambient is 40 C, its operating temperature is up to 70 C "
        "(Operating temperature range); its elements' own lines hold their heat"
    )
    # the wipers and the click are nets of the board like any other: the ADC's pins on them are judged
    assert {f.part for f in report.findings if f.rule == "pin.voltage"} >= {"U1.3", "U1.4", "U1.5"}


def test_a_joystick_s_potentiometer_is_held_to_the_pack_s_variable_row(tmp_path):
    """The table's row Variable asks 35 C under the greatest temperature. ALPS prints the stick's, 70 C, and
    none of a potentiometer alone: no more than that is known of the element, so 35 C is its limit, and 40 C
    fails. An element whose own temperature the facts give is held by that one."""
    lines = of(stick(tmp_path, pack=PACK), "SL/X")["resistor.variable.temperature"]
    assert lines.status == "fail" and "the limit is 35 C" in lines.text
    assert "the whole part's, and its maker prints none of this element" in lines.text
    cooler = stick(tmp_path, pack=PACK, ambient=35.0)
    assert {of(cooler, f"SL/{n}")["resistor.variable.temperature"].status for n in "XY"} == {"hold"}
    assert of(cooler, "SL")["assembly.operating"].status == "hold"
    own = copy.deepcopy(STICK["elements"])
    own[0]["operating"] = {"max": 85, "row": "Operating temperature", "page": 1}
    line = of(stick(tmp_path, pack=PACK, elements=own), "SL/X")["resistor.variable.temperature"]
    assert line.status == "hold" and "the limit is 50 C" in line.text
    # a pack with no such row holds the stick at its maker's 70 C alone
    assert not any("temperature" in rule for rule in of(stick(tmp_path), "SL/X"))


@pytest.mark.parametrize(
    ("more", "part", "rule"),
    [
        ({"rail": (4.5, 5.5)}, "SL/X", "resistor.voltage"),
        ({"ambient": 71.0}, "SL", "assembly.operating"),
        ({"amps": {"SL.a": 0.06}}, "SL/push", "switch.current"),
    ],
)
def test_an_element_past_its_rating_fails_by_its_own_name(tmp_path, more, part, rule):
    assert of(stick(tmp_path, **more), part)[rule].status == "fail"


def test_an_element_whose_voltage_is_past_its_share_is_held_to_its_power_by_nothing(tmp_path):
    """The power is worked at the 10 kohm the page prints, with no tolerance. It is held only while the
    voltage is inside the rating the maker gives every part it ships: past it, the unprinted tolerance
    decides."""
    line = of(stick(tmp_path, rail=(4.0, 4.5)), "SL/X")["resistor.power"]
    assert line.status == "not judged" and "no tolerance" in line.text


def test_a_wiper_that_carries_a_current_nothing_states_is_not_judged(tmp_path):
    net, mpns = circuit(SL=("STICK", "RKJXV122400R", PINS), J1=("Conn", "", {"1": "X"}))
    facts = library(tmp_path, entry("assembly", "RKJXV122400R", **STICK))
    report = ratings.judge(net, mpns, facts, project({"V33": (3.0, 3.6), **GND}, ambient=40), NASA)
    assert "parts.SL.A2.amps" in of(report, "SL/X")["resistor.wiper"].text


def test_a_push_switch_whose_current_nothing_states_is_not_judged(tmp_path):
    line = of(stick(tmp_path, amps={"SL.A2": 0.0}), "SL/push")["switch.current"]
    assert line.status == "not judged" and "parts.SL.a.amps" in line.text


def test_2_sticks_of_1_number_are_each_judged(tmp_path):
    net, mpns = circuit(SL=("STICK", "RKJXV122400R", PINS), SR=("STICK", "RKJXV122400R", PINS))
    facts = library(tmp_path, entry("assembly", "RKJXV122400R", **STICK))
    report = ratings.judge(net, mpns, facts, project({"V33": (3.0, 3.6), **GND}, ambient=40), NASA)
    assert {"SL/X", "SL/Y", "SR/X", "SR/Y"} <= {f.part for f in report.findings}


@pytest.mark.parametrize(
    ("change", "said"),
    [
        (lambda e: e["elements"][0]["pins"].remove("A3"), "element X: its wiper and ends name pin A3"),
        (lambda e: e["elements"].pop(), "has pin a, and the facts name no such pin"),
        (lambda e: e["elements"][2]["pins"].append("A1"), "pin A1 stands in 2 elements"),
        (lambda e: e["elements"][1].update(name="X"), "the name X stands 2 times"),
        (lambda e: e["elements"][1].update(name="A1"), "element 2: name: A1 is a pin's number"),
        (lambda e: e["elements"][0].update(kind="ic"), "element 1: kind: one of resistor, switch is asked"),
        (lambda e: e["elements"][0].pop("watts"), "watts"),
        (lambda e: e["elements"][0].update(pack="x"), "`pack` is no key here"),
        (lambda e: e["elements"][2].pop("amps"), "element push: amps: its rating is asked"),
        (lambda e: e["elements"][2].pop("volts"), "element push: volts: its rating is asked"),
        (lambda e: e.update(elements=[]), "elements: a list of 2 or more is asked"),
        (lambda e: e.pop("operating"), "operating"),
    ],
)
def test_facts_of_elements_that_do_not_name_the_part_whole_are_refused(tmp_path, change, said):
    data = copy.deepcopy(STICK)
    change(data)
    net, mpns = circuit(SL=("STICK", "RKJXV122400R", PINS))
    with pytest.raises(ratings.Refusal, match=said):
        facts = library(tmp_path, entry("assembly", "RKJXV122400R", **data))
        ratings.judge(net, mpns, facts, project({"V33": (3.0, 3.6), **GND}, ambient=40), NASA)


@pytest.mark.parametrize("key", ["SL", "SL.A1", "SL.d", "SL.MP"])
def test_a_current_stated_for_no_element_and_no_wiper_is_refused(tmp_path, key):
    with pytest.raises(ratings.Refusal, match=f"parts: {key}: amps"):
        stick(tmp_path, amps={key: 0.01})


def test_the_thermal_rule_holds_a_joystick_by_its_elements_lines(tmp_path):
    report = stick(tmp_path)
    net, mpns = circuit(
        SL=("STICK", "RKJXV122400R", PINS),
        R1=("10k", "R-0402", {"1": "V33", "2": "CLICK"}),
        U1=("ADC", "ADC-1", {"1": "V33", "2": "GND", "3": "X", "4": "Y", "5": "CLICK"}),
    )
    for part in net.parts.values():
        part.symbol, part.footprint = "Rosetta:THUMBSTICK_HALL", "Rosetta:Thumbstick_ALPS_RKJXV122400R"
    (fact,) = library(tmp_path, entry("assembly", "RKJXV122400R", **STICK))
    net, mpns, facts = ratings.expanded(net, mpns, [fact])
    entries = {
        r: (mpns.get(r, ""), ratings.facts_of(facts, p, mpns.get(r, ""))) for r, p in net.parts.items()
    }
    held = thermal.Held({}, {}, (40.0, "stated"), NASA, report.findings)
    rule = thermal.asked_parts(net, entries, held, None, None)
    assert not [r for r in rule["asked"] if r.startswith("SL")]
    assert set(rule["covered"]) == {"SL/X", "SL/Y", "SL/push"}
    failed = stick(tmp_path, ambient=71.0)
    held = thermal.Held({}, {}, (71.0, "stated"), NASA, failed.findings)
    assert "SL/X" in thermal.asked_parts(net, entries, held, None, None)["asked"]


# ---------------------------------------------------------------- a varistor

VDR = {
    "volts_rms": 60, "volts_dc": 85, "watts": 0.25, "amps_standby": {"amps": 5e-4, "volts": 85, "page": 4},
    "operating": {"max": 85, "row": "Operating temperature", "page": 5},
}  # fmt: skip


def varistor(tmp_path, volts=(0.0, 50.0), pack=NASA, facts=VDR, **more):
    net, mpns = circuit(RV1=("VDR", "VDRS07H060", {"1": "LINE", "2": "GND"}))
    asked = project({"LINE": volts, **GND}, volts=more.get("across", {}), ambient=more.get("ambient", 40))
    asked.rms.update(more.get("rms", {}))
    lib = library(tmp_path, entry("varistor", "VDRS07H060", **facts))
    ratings.check_stated(asked, net, mpns, lib)
    return of(ratings.judge(net, mpns, lib, asked, pack), "RV1")


@pytest.mark.parametrize("pack", [NASA, PACK], ids=lambda p: p.name)
def test_a_varistor_is_held_by_its_greatest_continuous_voltage_and_its_standby_heat(tmp_path, pack):
    """50 V on 85 V DC; 50 V x 0.5 mA, its leakage at 85 V, is 25 mW on 0.25 W."""
    lines = varistor(tmp_path, pack=pack)
    assert {f.status for f in lines.values()} == {"hold"}
    assert "50 V on 85 V rated is 0.59, the limit is 1.00" in lines["varistor.voltage"].text
    assert "25 mW on 250 mW rated is 0.10, the limit is 1.00" in lines["varistor.power"].text
    assert ("adds no derating" in lines["varistor.voltage"].text) is (pack is PACK)


def test_a_varistor_past_its_continuous_voltage_fails_and_its_heat_is_not_worked(tmp_path):
    lines = varistor(tmp_path, volts=(0.0, 90.0))
    assert lines["varistor.voltage"].status == "fail"
    assert lines["varistor.power"].status == "not judged"
    assert "its leakage is given at 85 V" in lines["varistor.power"].text


def test_a_varistor_across_a_sinusoidal_line_is_held_to_its_rms_rating(tmp_path):
    """58 V RMS on 60 V; its crest, 82 V, is under the 85 V its leakage is given at. 61 V RMS fails."""
    span = (-82.0, 82.0)
    lines = varistor(tmp_path, volts=span, rms={"RV1": 58})
    assert "58 V RMS" in lines["varistor.voltage"].text and lines["varistor.voltage"].status == "hold"
    # its standby heat at the crest, 82 V x 0.5 mA
    assert lines["varistor.power"].status == "hold" and "41 mW on 250 mW" in lines["varistor.power"].text
    assert varistor(tmp_path, volts=span, rms={"RV1": 61})["varistor.voltage"].status == "fail"
    # with nothing stated, its nets' extremes are what stands across it
    assert varistor(tmp_path, volts=(-86.0, 86.0))["varistor.voltage"].status == "fail"


@pytest.mark.parametrize("more", [{"rms": {"RV1": 10}}, {"across": {"RV1": 5}}])
def test_a_voltage_stated_for_a_varistor_never_stands_under_the_one_its_nets_put_across_it(tmp_path, more):
    """LINE reaches 400 V and GND stands at 0 V: 400 V stand across it, whatever its own entry says. 10 V
    RMS has a crest of 14 V."""
    line = varistor(tmp_path, volts=(0.0, 400.0), **more)["varistor.voltage"]
    assert line.status == "fail" and "400 V on 85 V rated" in line.text
    assert "the project states is under that" in line.text
    # a stated voltage over the nets' own is taken: the greater of the 2 stands
    assert varistor(tmp_path, volts=(0.0, 5.0), across={"RV1": 90})["varistor.voltage"].status == "fail"


def test_a_stated_voltage_between_2_nets_that_both_swing_names_what_they_could_part_by(tmp_path):
    """2 lines of 1 supply, each from -60 V to 60 V: 120 V if they swung apart. Their own spans leave the
    timing open, so the stated voltage stands, and the line says what the spans alone would give."""
    net, mpns = circuit(RV1=("VDR", "VDRS07H060", {"1": "L", "2": "N"}))
    asked = project({"L": (-60.0, 60.0), "N": (-60.0, 60.0)}, ambient=40)
    asked.rms["RV1"] = 42
    report = ratings.judge(net, mpns, library(tmp_path, entry("varistor", "VDRS07H060", **VDR)), asked, NASA)
    line = of(report, "RV1")["varistor.voltage"]
    assert line.status == "hold" and "(its 2 nets alone could part by 120 V)" in line.text


@pytest.mark.parametrize("pack", [NASA, PACK], ids=lambda p: p.name)
def test_a_varistor_past_its_maker_s_temperature_fails(tmp_path, pack):
    """Vishay 29081, page 5: operating temperature -40 to +85 C, and a curve of the voltage and the
    dissipation from 100 % at 85 C to none at 125 C."""
    assert varistor(tmp_path, pack=pack, ambient=85)["part.temperature"].status == "hold"
    line = varistor(tmp_path, pack=pack, ambient=86)["part.temperature"]
    assert line.status == "fail" and "it is rated up to 85 C (Operating temperature)" in line.text
    assert varistor(tmp_path, pack=pack, ambient=None)["part.temperature"].status == "not judged"
    curve = {"of": "volts", "points": [[85, 1], [125, 0]], "figure": "Derating curve", "page": 5}
    hot = varistor(tmp_path, pack=pack, ambient=105, facts={**VDR, "derating": curve})
    # half of 85 V is 42.5 V, under the 50 V that stand across it; half of 0.25 W is over its 25 mW
    assert "50 V on 85 V rated is 0.59, the limit is 0.50, by its maker's own curve" in (
        hot["varistor.voltage"].text
    )
    assert hot["varistor.voltage"].status == "fail" and hot["varistor.power"].status == "hold"
    assert "the limit is 0.50" in hot["varistor.power"].text
    with pytest.raises(ratings.Refusal, match="`operating` is missing"):
        varistor(tmp_path, facts={k: v for k, v in VDR.items() if k != "operating"})


def test_a_varistor_with_an_rms_rating_alone_takes_a_crest_of_it(tmp_path):
    """Vishay 29079, page 3: the level is the crest voltage x 0.707. 84 V x 0.707 = 59.4 V on 60 V."""
    only = {k: v for k, v in VDR.items() if k != "volts_dc"}
    assert varistor(tmp_path, volts=(0.0, 84.0), facts=only)["varistor.voltage"].status == "hold"
    assert varistor(tmp_path, volts=(0.0, 85.0), facts=only)["varistor.voltage"].status == "fail"


def test_a_leakage_given_at_a_temperature_under_the_board_s_is_not_judged(tmp_path):
    facts = {**VDR, "amps_standby": {**VDR["amps_standby"], "celsius": 25}}
    assert varistor(tmp_path, facts=facts, ambient=25)["varistor.power"].status == "hold"
    line = varistor(tmp_path, facts=facts, ambient=60)["varistor.power"]
    assert line.status == "not judged" and "25 C" in line.text


def test_a_varistor_s_facts_give_its_continuous_voltage(tmp_path):
    with pytest.raises(ratings.Refusal, match="`volts_rms` or `volts_dc`"):
        varistor(tmp_path, facts={k: v for k, v in VDR.items() if not k.startswith("volts")})


def test_an_rms_voltage_is_stated_for_a_varistor_alone(tmp_path):
    net, mpns = circuit(C1=("1u", "C-25V", {"1": "LINE", "2": "GND"}))
    asked = project({"LINE": (0.0, 5.0), **GND})
    asked.rms["C1"] = 5.0
    with pytest.raises(ratings.Refusal, match="volts_rms: C1 is of kind capacitor.ceramic: the line"):
        ratings.check_stated(asked, net, mpns, library(tmp_path, ceramic("C-25V", 25)))


def test_the_thermal_rule_covers_a_varistor_only_with_its_3_lines(tmp_path):
    net, mpns = circuit(
        RV1=("VDR", "VDRS07H060", {"1": "LINE", "2": "GND"}), R9=("0", "", {"1": "LINE", "2": "GND"})
    )
    net.parts["RV1"].symbol, net.parts["RV1"].footprint = (
        "Device:Varistor",
        "Varistor:RV_Disc_D7mm_W3.4mm_P5mm",
    )
    (fact,) = library(tmp_path, entry("varistor", "VDRS07H060", **VDR))
    for volts, ambient, where in ((50.0, 40, "covered"), (90.0, 40, "asked"), (50.0, 120, "asked")):
        findings = list(varistor(tmp_path, volts=(0.0, volts), ambient=ambient).values())
        held = thermal.Held({}, {}, (40.0, "stated"), NASA, findings)
        assert "RV1" in thermal.asked_parts(net, {"RV1": ("VDRS07H060", fact)}, held, None, None)[where]
        lone = thermal.Held(
            {}, {}, (40.0, "stated"), NASA, [f for f in findings if f.rule == "varistor.voltage"]
        )
        assert "RV1" in thermal.asked_parts(net, {"RV1": ("VDRS07H060", fact)}, lone, None, None)["asked"]


# ---------------------------------------------------------------- a fusible resistor


def test_a_fusible_resistor_is_held_as_a_resistor_and_never_as_a_fuse(tmp_path):
    """10 ohm, 5 %, 0.2 A: 0.42 W on 0.5 W is 0.84, over 50 % of its power. The report names what its
    fusing is held to: nothing."""
    net, mpns = circuit(
        F1=("10", "NFR25H", {"1": "LINE", "2": "OUT"}), C1=("1u", "C-400V", {"1": "OUT", "2": "GND"})
    )
    nfr = entry(
        "resistor",
        "NFR25H",
        tolerance=0.05,
        watts=0.5,
        volts=350,
        fusible={"figure": "Fusing Characteristics: 1 ohm <= R <= 15 ohm", "page": 4},
    )
    for amps, status in ((0.2, "fail"), (0.1, "hold")):
        asked = project({"LINE": (0.0, 187.0), **GND}, amps={"F1": amps})
        report = ratings.judge(net, mpns, library(tmp_path, nfr, ceramic("C-400V", 400)), asked, PACK)
        lines = of(report, "F1")
        assert lines["resistor.power"].status == status and "fuse.current" not in lines
        (note,) = [n for n in report.notes if n.startswith("F1: a fusible resistor")]
        assert "page 4" in note or "p 4" in note
        assert "the overload that opens it is not judged" in note
        assert "187 V on 350 V rated is 0.53" in lines["resistor.open"].text


@pytest.mark.parametrize("pack", [NASA, PACK], ids=lambda p: p.name)
def test_a_fusible_resistor_over_its_voltage_rating_once_open_fails(tmp_path, pack):
    """Vishay 28737, page 1: 350 V at the most. In its steady state it stands 1 V; once it has opened its
    cold side is at 0 V and the 400 V line stands across it."""
    net, mpns = circuit(
        F1=("10", "NFR25H", {"1": "LINE", "2": "OUT"}), C1=("1u", "C-400V", {"1": "OUT", "2": "GND"})
    )
    term = {"figure": "Fusing Characteristics", "page": 4}
    nfr = entry("resistor", "NFR25H", tolerance=0.05, watts=0.5, volts=350, fusible=term)
    lib = library(tmp_path, nfr, ceramic("C-400V", 1000))
    report = ratings.judge(net, mpns, lib, project({"LINE": (0.0, 400.0), **GND}, amps={"F1": 0.1}), pack)
    lines = of(report, "F1")
    assert lines["resistor.voltage"].status == "hold"
    assert lines["resistor.open"].status == "fail"
    assert "400 V on 350 V rated is 1.14, the limit is 1.00" in lines["resistor.open"].text
    alone = ratings.judge(net, mpns, lib, project(GND, amps={"F1": 0.1}), pack)
    assert of(alone, "F1")["resistor.open"].status == "not judged"


# ---------------------------------------------------------------- a high-side buck's floating divider

LNK = entry(
    "ic",
    "LNK3205D",
    family="regulator.switching",
    switching={"topology": "buck", "hertz": [62000, 70000], "page": 11},
    pins=[
        {
            "numbers": ["1"],
            "name": "BP/M",
            "role": "output",
            "abs": [-0.3, 7],
            "swing": ["S", "D"],
            "page": 11,
        },
        {
            "numbers": ["2"],
            "name": "FB",
            "role": "feedback",
            "abs": [-0.3, 7],
            "volts": [1.97, 2.03],
            "page": 11,
        },
        {"numbers": ["4"], "name": "D", "role": "supply", "abs": [-0.3, 725], "amps": 0.00022, "page": 11},
        {"numbers": ["5", "6"], "name": "S", "role": "ground", "page": 11},
    ],
)
RECTIFIER = entry("diode.rectifier", "US1J", diodes=[{"anode": "2", "cathode": "1"}], volts_reverse=600)


def high_side(tmp_path, bottom="SW", vfb=None, amps=0.3):
    """The fan-bulb driver's U3: FB between R10 to FBV and R11 to SW, the SOURCE pins' own net. D4
    lifts FBV from the output while D3 freewheels, and C11 holds it over SW."""
    net, mpns = circuit(
        U3=("LNK3205D", "LNK3205D", {"1": "BP", "2": "FB", "4": "VBUS", "5": "SW", "6": "SW"}),
        R10=("1.54k", "R-0402", {"1": "FBV", "2": "FB"}),
        R11=("2.49k", "R-0402", {"1": "FB", "2": bottom}),
        C11=("10u", "C-25V", {"1": "FBV", "2": "SW"}),
        D4=("US1J", "US1J", {"1": "FBV", "2": "V33"}),
        D3=("ES1J", "US1J", {"1": "SW", "2": "GND"}),
        L4=("150u", "L-1", {"1": "SW", "2": "V33"}),
        C12=("47u", "C-25V", {"1": "V33", "2": "GND"}),
    )
    lnk = copy.deepcopy(LNK)
    if vfb:
        lnk["pins"][1]["volts"] = vfb
    chip = entry("resistor", "R-0402", tolerance=0.01, watts=0.0625, volts=50)
    coil = entry("inductor", "L-1", tolerance=0.1, amps_saturation=1.0)
    facts = library(tmp_path, lnk, RECTIFIER, chip, coil, ceramic("C-25V", 25))
    asked = project({"VBUS": (100.0, 200.0), "V33": (3.0, 3.6), **GND}, amps={"L4": amps} if amps else {})
    return ratings.judge(net, mpns, facts, asked, NASA)


def test_a_divider_that_ends_on_the_floating_source_pin_is_read_from_that_pin(tmp_path):
    """The reference times 1 + 1.54k / 2.49k at the corners of 1 %: 1.97 x 1.606 = 3.16 V to 2.03 x 1.631 =
    3.31 V, over the SOURCE pin."""
    report = high_side(tmp_path)
    assert not [f.text for f in report.findings if f.status == "not judged" and f.part.startswith("U3")]
    (note,) = [n for n in report.notes if n.startswith("U3 holds FBV")]
    assert note.startswith(
        "U3 holds FBV at 3.16 to 3.31 V above its pin S on SW: its pin FB at 1.97 to 2.03 V"
    )
    line = next(f for f in report.findings if f.part == "U3.2" and f.rule == "pin.voltage")
    assert line.status == "hold"
    assert (
        "1.97 to 2.03 V can stand on it, its limits are -0.3 V (above pin S on SW, where its divider "
        "holds it)" in line.text
    )


def test_the_inductor_behind_a_floating_divider_asks_for_its_current(tmp_path):
    """The load on the rail is not worked out from the divider, so no line would hold the coil."""
    lines = [f.text for f in high_side(tmp_path, amps=None).findings if f.part == "L4"]
    assert any("state its peak current as ratings.json parts.L4.amps" in text for text in lines)
    assert not [f for f in high_side(tmp_path).findings if f.part == "L4" and f.status == "not judged"]


def test_a_reference_past_the_pin_s_limit_still_fails_on_a_floating_divider(tmp_path):
    line = next(
        f for f in high_side(tmp_path, vfb=[7.1, 7.2]).findings if f.part == "U3.2" and f.status == "fail"
    )
    assert "7.2 V can stand on it, its limit is 7 V (above pin S on SW, where its divider" in line.text


def test_a_divider_that_ends_on_another_floating_net_is_not_read(tmp_path):
    """Its bottom on BP, no pin the reference is measured from: the divider sets nothing the facts give."""
    report = high_side(tmp_path, bottom="BP")
    assert any("its divider is" in f.text for f in report.findings if f.status == "not judged")
    assert not [n for n in report.notes if n.startswith("U3 holds")]


# ---------------------------------------------------------------- a load on a regulator's input


def driver(tmp_path, link_to="LED_A"):
    net, mpns = circuit(
        U3=("LNK3205D", "LNK3205D", {"1": "BP", "2": "FB", "4": "VBUS", "5": "SW", "6": "SW"}),
        R9=("0", "R-0", {"1": "VBUS", "2": link_to}),
        L4=("150u", "L-1", {"1": "SW", "2": "V33"}),
        J2=("Conn", "J-2", {"1": "V33", "2": "GND"}),
    )
    facts = library(
        tmp_path,
        LNK,
        entry("link", "R-0", amps=2),
        entry("inductor", "L-1", tolerance=0.1, amps_saturation=1.0),
        entry(
            "connector",
            "J-2",
            pins=[{"numbers": ["1"], "outside": "load"}, {"numbers": ["2"], "outside": "nothing"}],
        ),
    )
    entries = {r: ratings.facts_of(facts, p, mpns.get(r, "")) for r, p in net.parts.items()}
    return net, entries


def test_a_current_on_a_regulator_s_input_is_no_load_on_its_output(tmp_path):
    """The fan-bulb driver's R9, the link from VBUS to the LEDs, carries their 0.216 A: U3, fed from
    VBUS, gives 3.3 V to another load, and the question names that one alone."""
    net, entries = driver(tmp_path)
    assert simneeds.needs(net, ["R9 0.216 A"], {}, {"U3"}, entries) == []
    (need,) = simneeds.needs(net, ["R9 0.216 A", "J2.1 0.1 A"], {}, {"U3"}, entries)
    assert "(J2.1 0.1 A)" in need.line


def test_a_link_that_reaches_the_output_is_still_a_load(tmp_path):
    net, entries = driver(tmp_path, link_to="V33")
    assert len(simneeds.needs(net, ["R9 0.216 A"], {}, {"U3"}, entries)) == 1


def test_a_driver_s_output_is_followed_through_its_transistor(tmp_path):
    """The driver's U1 regulates the LEDs' current by Q1's gate: Q1's drain, the freewheel diode to LED_A, and
    so R9, which carries that current. It stays a load of U1's."""
    net, mpns = circuit(
        U1=("HV", "HV-1", {"1": "VBUS", "2": "GATE", "3": "GND"}),
        R9=("0", "R-0", {"1": "VBUS", "2": "LED_A"}),
        Q1=("FET", "FET-1", {"1": "GATE", "2": "GND", "3": "DRAIN"}),
        D1=("US1J", "US1J", {"1": "LED_A", "2": "DRAIN"}),
    )
    driver_ = entry(
        "ic",
        "HV-1",
        family="regulator.switching",
        pins=[
            {"numbers": ["1"], "name": "VIN", "role": "supply", "abs": [-0.5, 470], "page": 1},
            {
                "numbers": ["2"],
                "name": "GATE",
                "role": "output",
                "abs": [-0.3, 9],
                "swing": ["GND", "VIN"],
                "page": 1,
            },
            {"numbers": ["3"], "name": "GND", "role": "ground", "page": 1},
        ],
    )
    fet = entry(
        "transistor.mosfet",
        "FET-1",
        transistors=[{"gate": "1", "drain": "3", "source": "2"}],
        volts_drain_source=600,
        volts_gate_source=20,
    )
    facts = library(tmp_path, driver_, fet, RECTIFIER, entry("link", "R-0", amps=2))
    entries = simneeds.entries_of(net, mpns, facts)
    assert len(simneeds.needs(net, ["R9 0.216 A"], {}, {"U1"}, entries)) == 1
    # with no diode the current has no way from the transistor to R9
    without = {r: p for r, p in net.parts.items() if r != "D1"}
    bare = ratings.Netlist(without, {n: [x for x in v if x.ref != "D1"] for n, v in net.nets.items()})
    entries.pop("D1")
    assert simneeds.needs(bare, ["R9 0.216 A"], {}, {"U1"}, entries) == []


def test_a_regulator_with_no_facts_keeps_every_stated_load(tmp_path):
    net, entries = driver(tmp_path)
    assert len(simneeds.needs(net, ["R9 0.216 A"], {}, {"U3"}, {**entries, "U3": None})) == 1
    assert len(simneeds.needs(net, ["R9 0.216 A"], {}, {"U3"})) == 1


def test_the_joystick_s_numbers_are_those_of_the_kept_page():
    page = (ROOT / "examples/universal-controller/library/alps/rkjxv122400r-page.html").read_text(
        encoding="utf-8"
    )
    for text in ("0.0125W", "50mA 12V DC", "5V DC", "10k"):
        assert text in page
    assert PACKS.is_dir()


# ---------------------------------------------------------------- a voltage stated for a passive part

CAP = {"tolerance": 0.1, "volts": 50, "farads": 1e-7, "dielectric": "X7R"}
PULL = {"tolerance": 0.01, "volts": 50, "watts": 0.5}
NTC = {"volts": 50, "watts": 0.1, "ohms_hot": {"ohms": 1e6, "celsius": 85, "page": 1}}


@pytest.mark.parametrize(
    ("kind", "data", "value"),
    [("capacitor.ceramic", CAP, "100n"), ("resistor", PULL, "1M"), ("thermistor", NTC, "100k")],
)
def test_a_voltage_stated_for_a_passive_part_never_stands_under_its_nets(tmp_path, kind, data, value):
    """LINE reaches 400 V and GND stands at 0 V: 400 V stand across the part, whatever its own entry says.
    Over what the nets give, the stated voltage stands. Of 2 nets that move together, as a bootstrap
    capacitor's do, the spans leave the timing open: the stated voltage stands there, and the line names
    what the spans alone would give."""

    def line(nets, across):
        net, mpns = circuit(X1=(value, "PART-1", dict(zip("12", nets, strict=True))))
        asked = project(nets, volts={"X1": across}, ambient=40)
        lib = library(tmp_path, entry(kind, "PART-1", **data))
        lines = of(ratings.judge(net, mpns, lib, asked, NASA), "X1")
        return next(f for rule, f in lines.items() if rule.endswith("voltage"))

    dead = line({"LINE": (0.0, 400.0), "GND": (0.0, 0.0)}, 5)
    assert dead.status == "fail" and "400 V on 50 V rated" in dead.text
    assert "which its 2 nets part by 400 V: the 5 V the project states is under that" in dead.text
    under = line({"LINE": (-400.0, 0.0), "GND": (0.0, 0.0)}, 5)  # a rail under the ground parts them too
    assert under.status == "fail" and "400 V on 50 V rated" in under.text
    assert "90 V on 50 V rated" in line({"LINE": (0.0, 5.0), "GND": (0.0, 0.0)}, 90).text
    rides = line({"SW": (-1.0, 198.0), "BOOT": (-1.0, 203.5)}, 5.5)
    assert rides.status == "hold" and "5.5 V on 50 V rated" in rides.text
    if kind != "resistor":  # a resistor's nets are solved with the drop stated across it
        assert "its 2 nets alone could part by 204 V" in rides.text


def test_a_net_no_source_holds_is_not_taken_to_stay_inside_its_span(tmp_path):
    """Lark's C14 stands across an LED string: LINE is its anode, and K, its cathode, is pulled down by a
    transistor alone, so the command works -1 V to 0 V for it. The string on the other board lifts K, and
    nothing here says so: 198 V across the capacitor is no fact, and the stated 77.5 V stands. A net a
    transistor lifts to a held rail does reach it: there the stated voltage is too low."""

    def line(above, drain, source):
        net, mpns = circuit(
            C1=("470n", "CAP-1", {"1": above, "2": "K" if above == "LINE" else "GND"}),
            Q1=("Q", "FET-1", {"1": "G", "2": drain, "3": source}),
        )
        fet = entry("transistor.mosfet", "FET-1", volts_drain_source=600, volts_gate_source=20,
                    transistors=[{"gate": "1", "drain": "2", "source": "3"}])  # fmt: skip
        cap = entry("capacitor.ceramic", "CAP-1", **{**CAP, "volts": 250})
        nets = {"LINE": (100.0, 198.0), "LOW": (-1.0, 0.0), "G": (0.0, 10.0), "GND": (0.0, 0.0)}
        asked = project({n: v for n, v in nets.items() if n in net.nets}, volts={"C1": 77.5}, ambient=40)
        lines = of(ratings.judge(net, mpns, library(tmp_path, cap, fet), asked, NASA), "C1")
        return next(f for rule, f in lines.items() if rule.endswith("voltage"))

    lifted = line("K", "LINE", "K")
    assert lifted.status == "fail" and "part by 198 V" in lifted.text
    across = line("LINE", "K", "LOW")
    assert across.status == "hold" and "77.5 V on 250 V rated" in across.text
    assert "its 2 nets alone could part by 199 V" in across.text


# ---------------------------------------------------------------- contacts that carry at once

PLUG = {
    "contact": {
        "amps": 9.0, "page": 2, "loaded": {"amps": 6.0, "contacts": 4, "row": "18 AWG, 4 - 6", "page": 8},
    },
    "pins": [{"numbers": ["1", "2", "3", "4", "5"], "outside": "load"}],
}  # fmt: skip


def plug(tmp_path, amps, facts=PLUG):
    net, mpns = circuit(
        J1=("Conn", "PLUG-5", dict.fromkeys("12345", "V12")), C1=("1u", "C", {"1": "V12", "2": "GND"})
    )
    lib = library(tmp_path, entry("connector", "PLUG-5", **facts))
    return ratings.judge(net, mpns, lib, project({"V12": (11.4, 12.6), **GND}, ambient=40, amps=amps), PACK)


def test_a_contact_is_held_to_its_rating_with_as_many_contacts_carrying(tmp_path):
    """Made up on Molex's form: 9 A for 1 contact, 6 A with up to 4 carrying at once. The pack takes 0.70:
    6.3 A alone, 4.2 A beside others. A contact at 0 A carries nothing; past 4 the maker rates none."""
    alone = of(plug(tmp_path, {"J1.1": 6.0, "J1.2": 0.0}), "J1.1")["connector.current"]
    assert alone.status == "hold" and "rated 9 A" in alone.text
    beside = plug(tmp_path, {"J1.1": 4.3, "J1.2": 4.1})
    assert of(beside, "J1.1")["connector.current"].status == "fail"
    assert of(beside, "J1.2")["connector.current"].status == "hold"
    said = of(beside, "J1.1")["connector.current"].text
    assert "rated 6 A with up to 4 contacts carrying at once (18 AWG, 4 - 6)" in said
    many = of(plug(tmp_path, {f"J1.{n}": 1.0 for n in "12345"}), "J1.1")["connector.current"]
    assert many.status == "not judged" and "4 contacts carrying at once, and 5 do" in many.text


@pytest.mark.parametrize(
    ("loaded", "said"),
    [({"amps": 9.5}, "over the 9 A of 1 contact"), ({"contacts": 1}, "2 or more, is asked")],
)
def test_a_loaded_rating_that_says_nothing_is_refused(tmp_path, loaded, said):
    facts = copy.deepcopy(PLUG)
    facts["contact"]["loaded"].update(loaded)
    with pytest.raises(ratings.Refusal, match=said):
        plug(tmp_path, {"J1.1": 1.0}, facts)
