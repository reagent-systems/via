"""tools/returnpaths.py: every fast net over an unbroken ground, declared or not (check `return-paths`).

The 6 fixtures are 1 board, tests/boards/return_paths.py, whose docstring gives each fault's sizes. The
names and the parts are judged on short lists of pins; what a designer might write to get past the check
is written into copies of the fixtures' files.
"""

from __future__ import annotations

import json
import re
import shutil
import subprocess
import sys
import types
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools"))
import guide  # noqa: E402
import returnpaths  # noqa: E402

CLI = ROOT / "tools" / "workcenter"
BOARDS = ROOT / "tests" / "boards"
PASS = BOARDS / "pass-return-paths"
CITES = {
    "ti-spraar7j": "section 2.4, pages 6 and 8",
    "ti-scaa082a": "section 1.6, page 9",
}

needs_kicad = pytest.mark.skipif(shutil.which("kicad-cli") is None, reason="kicad-cli is not installed")


def judged(folder: Path, text: str | None = None) -> tuple[dict, list[str]]:
    pcb = next(folder.glob("*.kicad_pcb"))
    fast, found = returnpaths.judge(text or pcb.read_text(encoding="utf-8"), folder)
    return fast, [f"{f.status}: {f.line}" for f in found]


def fast(*pins: tuple, declared: tuple = ()) -> dict[str, str]:
    """The kinds of the fast nets of a board given as (reference, pin, net, name, type)."""
    listed = [
        returnpaths.Pin(ref, number, net, {name} if name else set(), {kind}, "")
        for ref, number, net, name, kind in pins
    ]
    found = returnpaths.fast_nets(returnpaths.Circuit(listed, returnpaths.rules()), list(declared))
    return {net: kind for net, (kind, _) in found.items()}


# ---------------------------------------------------------------- the fixtures


def test_the_board_with_whole_ground_holds_and_its_clock_is_found_by_its_part_alone():
    found, lines = judged(PASS)
    assert lines == []
    assert found == {"/T1": ("oscillator", "X1.3 is the output of an oscillator")}


@pytest.mark.parametrize(
    ("fault", "says"),
    [
        # Each length is measured in steps of 0.05 mm: a gap reads up to 1 step short, or half a step more.
        (
            "split",
            ["on F.Cu: 0.25 mm of it has no unbroken ground: the GND plane on In1.Cu is open from (124."],
        ),
        (
            "slot",
            ["on F.Cu: 1.15 mm of it has no unbroken ground: the GND plane on In1.Cu is open from (124."],
        ),
        ("power", ["the GND plane on In2.Cu (the pour of +3V3 on In1.Cu lies between them) is open"]),
        ("none", ["no plane of GND lies above or below F.Cu", "no plane of GND lies above or below B.Cu"]),
        (
            "via",
            [
                "at (118.00, 105.50) mm it goes from F.Cu over In1.Cu to B.Cu over In2.Cu with no ground via "
                "beside it that joins the 2 planes: the nearest is 13.48 mm away; limit 5.08 mm [SPRAAR7J, "
                "section 2.4, page 8]"
            ],
        ),
    ],
)
def test_each_fault_fails_on_its_own_lines_with_the_net_the_place_the_document_and_the_fix(fault, says):
    _, lines = judged(BOARDS / f"fail-return-{fault}")
    assert len(lines) == len(says), lines
    for line, said in zip(lines, says, strict=True):
        assert line.startswith("fail: return path "), line
        assert "/T1 (an oscillator's output: X1.3 is the output of an oscillator; on J1.2, X1.3)" in line
        assert said in line, line
        assert "[SCAA082A, " in line or "[SPRAAR7J, " in line
        assert re.search(r"\]\. (Route it over|Pour ground|Put a ground via)", line), line


def test_the_nets_interfaces_json_names_are_judged_too():
    found, lines = judged(BOARDS / "fail-highspeed-plane")
    assert {kind for kind, _ in found.values()} == {"declared"}
    assert len(lines) == 2 and all("0.95 mm of it has no unbroken ground" in ln for ln in lines)
    assert judged(BOARDS / "pass-highspeed")[1] == []


# ---------------------------------------------------------------- the ways past it


def test_a_ground_of_another_name_is_a_ground_by_its_pins():
    """GND renamed to RETURN: X1 pin 2 is still named GND, so the plane counts and a split fails."""
    for folder, count in ((PASS, 0), (BOARDS / "fail-return-split", 1)):
        text = (
            (folder / "clock.kicad_pcb").read_text(encoding="utf-8").replace('(net "GND")', '(net "RETURN")')
        )
        assert '(net "RETURN")' in text
        assert len(judged(folder, text.replace('(net_name "GND")', '(net_name "RETURN")'))[1]) == count


def test_pin_names_taken_off_the_board_are_read_from_the_schematic(tmp_path):
    folder = BOARDS / "fail-return-split"
    text = (folder / "clock.kicad_pcb").read_text(encoding="utf-8")
    text = re.sub(r'\(pin(function|type) "[^"]*"\)', "", text)
    assert "pinfunction" not in text
    assert len(judged(folder, text)[1]) == 1
    assert returnpaths.judge(text, tmp_path)[0] == {}  # with no schematic either, nothing tells


def test_a_chip_whose_pins_carry_no_names_is_not_judged_and_never_a_silent_pass():
    pins = [("U1", str(n), f"/N{n}", f"Pin_{n}", "passive") for n in range(1, 9)]
    listed = [returnpaths.Pin(r, n, net, {name}, {k}, "") for r, n, net, name, k in pins]
    assert returnpaths.Circuit(listed, returnpaths.rules()).unnamed() == ["U1"]
    listed[0].names = {"CLK"}
    assert returnpaths.Circuit(listed, returnpaths.rules()).unnamed() == []


def test_a_chip_with_no_pin_on_a_net_drives_nothing_and_is_not_asked_for_names():
    """pass-defect's U1: 8 pins, each on no net or on KiCad's `unconnected-` net of 1 pad."""
    nets = ["", "", *(f"unconnected-(U1-Pin_{n}-Pad{n})" for n in range(3, 9))]
    listed = [
        returnpaths.Pin("U1", str(n), net, {f"Pin_{n}"}, {"passive"}, "")
        for n, net in enumerate(nets, start=1)
    ]
    assert returnpaths.Circuit(listed, returnpaths.rules()).unnamed() == []
    listed[7].net = "/N8"  # 1 pin wired: what stands on that net is not known
    assert returnpaths.Circuit(listed, returnpaths.rules()).unnamed() == ["U1"]


def test_a_part_not_fitted_and_kept_out_of_the_parts_list_is_judged_like_any_other():
    folder = BOARDS / "fail-return-split"
    text = (folder / "clock.kicad_pcb").read_text(encoding="utf-8")
    marked = text.replace("(attr smd)", "(attr smd exclude_from_bom exclude_from_pos_files dnp)")
    assert marked != text
    assert len(judged(folder, marked)[1]) == 1


def test_a_pour_that_is_not_filled_is_not_judged():
    text = (PASS / "clock.kicad_pcb").read_text(encoding="utf-8")
    root = returnpaths.kicadgen.parse(text)
    empty = text
    while (at := empty.find("(filled_polygon")) >= 0:
        depth, end = 0, at
        while True:
            depth += {"(": 1, ")": -1}.get(empty[end], 0)
            end += 1
            if depth == 0:
                break
        empty = empty[:at] + empty[end:]
    assert len(returnpaths.kicadgen.children(root, "zone")) == 2
    _, lines = judged(PASS, empty)
    assert len(lines) == 1 and lines[0].startswith("not judged: return path not judged: /T1")
    assert "is not filled" in lines[0]


def test_a_fast_net_drawn_as_a_pour_is_judged_as_its_tracks_are():
    """A pour of T1 on F.Cu from (120, 104.5) to (128, 106.5) mm, over the split at x = 124 to 124.3 mm."""
    corners = "(xy 120 104.5) (xy 128 104.5) (xy 128 106.5) (xy 120 106.5)"
    zone = (
        f'(zone (net "/T1") (layer "F.Cu") (polygon (pts {corners})) '
        f'(filled_polygon (layer "F.Cu") (pts {corners})))'
    )
    for folder, count in ((PASS, 0), (BOARDS / "fail-return-split", 2)):
        text = (folder / "clock.kicad_pcb").read_text(encoding="utf-8").rstrip()
        _, lines = judged(folder, text[: text.rindex(")")] + zone + ")\n")
        assert len(lines) == count, lines
    assert "mm2 of its pour" in lines[-1]


def test_a_ground_no_part_of_the_net_stands_on_carries_no_return():
    """The plane on In1.Cu is of GNDB, a ground of neither X1 nor J1."""
    text = (PASS / "clock.kicad_pcb").read_text(encoding="utf-8")
    zones = [m.start() for m in re.finditer(r"\(zone\b", text)]
    first = next(z for z in zones if '"In1.Cu"' in text[z : z + 400])
    body = text[first:].replace('(net "GND")', '(net "GNDB")', 1)
    _, lines = judged(PASS, text[:first] + body)
    assert len(lines) == 1 and "the pour of GNDB on In1.Cu lies between them" in lines[0]


# ---------------------------------------------------------------- which nets are fast


GND = [("U1", "9", "GND", "GND", "power_in"), ("U2", "9", "GND", "GND", "power_in")]


def test_a_clock_is_fast_by_a_pin_at_either_end_or_by_its_net():
    assert fast(("U1", "1", "/A", "PA5", "bidirectional"), ("U2", "6", "/A", "CLK", "input"), *GND) == {
        "/A": "clock"
    }
    assert fast(("U1", "1", "/SPI1_SCK", "PA5", "bidirectional"), ("U2", "6", "/SPI1_SCK", "6", "input")) == {
        "/SPI1_SCK": "clock"
    }


@pytest.mark.parametrize(
    "name",
    ["CLK_EN", "CLKREQ#", "PA5/SPI1_SCK", "SCL", "SMCLK", "I2C_CLK", "RXD", "CLOCKWISE", "LOCK", "MCO_SEL"],
)
def test_a_pin_that_is_no_clock_or_may_be_something_else_tells_nothing(name):
    assert fast(("U1", "1", "/A", name, "bidirectional"), ("U2", "6", "/A", "IN", "input"), *GND) == {}


@pytest.mark.parametrize(
    "name", ["SCLK", "SPICLK", "SCK", "PDM_CLK", "CLK_P", "SWCLK/TCK", "~{CLK}", "MCLK1", "Clock"]
)
def test_a_pin_named_as_a_clock_is_fast(name):
    assert fast(("U1", "1", "/A", name, "output"), ("U2", "6", "/A", "IN", "input"), *GND) == {"/A": "clock"}


@pytest.mark.parametrize(
    "name", ["MOSI", "SPI_MISO", "QSPI_SD0", "SDIO_CMD", "SD_DAT3", "RGMII_TXD0", "DQ12", "DQS0_T"]
)
def test_a_line_a_clock_times_is_fast(name):
    assert fast(("U1", "1", "/A", name, "bidirectional"), ("U2", "6", "/A", "IN", "input"), *GND) == {
        "/A": "data"
    }


@pytest.mark.parametrize(
    ("plus", "minus", "kind"),
    [
        ("D+", "D-", "usb"),
        ("USB_DP", "USB_DM", "usb"),
        ("USB1_HS_DP", "USB1_HS_DM", "usb"),
        ("TX1+", "TX1-", "serial"),
        ("SSTXP", "SSTXN", "serial"),
        ("PCIE_RXP", "PCIE_RXN", "serial"),
        ("HDMI_DATA2+", "HDMI_DATA2-", "serial"),
    ],
)
def test_a_pair_is_fast_when_both_of_its_sides_are_there(plus, minus, kind):
    pins = [
        ("U1", "1", "/A", plus, "bidirectional"), ("U2", "1", "/A", "IN", "input"),
        ("U1", "2", "/B", minus, "bidirectional"), ("U2", "2", "/B", "IN", "input"), *GND,
    ]  # fmt: skip
    assert fast(*pins) == {"/A": kind, "/B": kind}
    assert fast(*pins[:2], *GND) == {}  # DP alone may be a display's decimal point


def test_a_net_that_goes_nowhere_or_to_a_pull_alone_is_not_judged_and_a_supply_never():
    pull = [
        ("U1", "1", "/A", "CLK", "input"),
        ("R1", "1", "/A", "", "passive"),
        ("R1", "2", "GND", "", "passive"),
    ]
    assert fast(*pull, *GND) == {}
    assert fast(("U1", "1", "+3V3", "CLK", "input"), ("U2", "1", "+3V3", "VDD", "power_in"), *GND) == {}
    # A signal's net given a supply's name is a signal still: no supply pin stands on it.
    assert fast(("U1", "1", "+CK", "CLK", "output"), ("U2", "1", "+CK", "IN", "input"), *GND) == {
        "+CK": "clock"
    }


@pytest.mark.parametrize("ref", ["R1", "FB1", "C1", "JP1", "RES7", "Z3"])
def test_a_fast_net_goes_on_through_a_series_part_whatever_its_letter(ref):
    pins = [
        ("U1", "1", "/A", "CLK", "output"), (ref, "1", "/A", "", "passive"), (ref, "2", "/B", "", "passive"),
        ("J1", "1", "/B", "Pin_1", "passive"), *GND,
    ]  # fmt: skip
    assert fast(*pins) == {"/A": "clock", "/B": "clock"}
    pins[3] = ("SW1", "1", "/B", "", "passive")  # a button behind a resistor takes no clock
    assert fast(*pins) == {"/A": "clock"}


def test_an_oscillator_is_fast_and_a_bare_crystal_is_not():
    chip = [("U1", "1", "/A", "XIN", "input"), *GND]
    crystal = [("Y1", "1", "/A", "1", "passive"), ("Y1", "2", "/B", "2", "passive")]
    assert fast(*chip, *crystal) == {}
    supply = ("Y1", "4", "+3V3", "Vdd", "power_in")
    assert fast(*chip, ("Y1", "3", "/A", "OUT", "output"), supply) == {"/A": "oscillator"}


def test_a_connector_lettered_x_is_no_crystal_and_hides_no_clock():
    pins = [("U1", "1", "/A", "CLK", "output"), *GND]
    pins += [("X1", str(n), net, f"Pin_{n}", "passive") for n, net in enumerate(("/A", "/B", "/C"), start=1)]
    assert fast(*pins) == {"/A": "clock"}


def buck(gate: str = "/G") -> list[tuple]:
    return [
        ("U1", "1", gate, "DRV", "output"), ("Q1", "1", gate, "G", "input"),
        ("Q1", "2", "/X", "D", "passive"), ("Q1", "3", "GND", "S", "passive"),
        ("L1", "1", "/X", "", "passive"), ("L1", "2", "/OUT", "", "passive"),
        ("C1", "1", "/OUT", "", "passive"), ("C1", "2", "GND", "", "passive"),
    ]  # fmt: skip


def test_a_switching_node_and_its_low_side_gate_are_found_by_the_circuit_with_no_name():
    assert fast(*buck(), *GND) == {"/G": "gate", "/X": "switch"}
    # A gate resistor carries the drive on; a sense resistor under the source is still the ground side.
    split = [
        ("U1", "1", "/H", "DRV", "output"),
        ("R1", "1", "/H", "", "passive"),
        ("R1", "2", "/G", "", "passive"),
    ]
    sensed = [p if p[:2] != ("Q1", "3") else ("Q1", "3", "/CS", "S", "passive") for p in buck()[1:]]
    sensed += [("R2", "1", "/CS", "", "passive"), ("R2", "2", "GND", "", "passive")]
    assert fast(*split, *sensed, *GND) == {"/G": "gate", "/H": "gate", "/X": "switch"}


def test_the_output_side_of_an_inductor_is_no_switching_node():
    """A power stage's SW pin on 1 side of L1; its sense pin on the other, a rail with no capacitor drawn."""
    stage = [
        ("Q1", "6", "/X", "VSW", "power_out"), ("Q1", "5", "/VCORE", "VOS", "input"),
        ("L1", "1", "/X", "", "passive"), ("L1", "2", "/VCORE", "", "passive"),
    ]  # fmt: skip
    assert fast(*stage, *GND) == {"/X": "switch"}


def test_a_high_side_gate_returns_through_its_source_and_a_load_switch_does_not_switch():
    high = [
        ("Q1", "3", "/X", "S", "passive") if p[:2] == ("Q1", "3") else
        ("Q1", "2", "+12V", "D", "passive") if p[:2] == ("Q1", "2") else p for p in buck()
    ]  # fmt: skip
    assert fast(*high, *GND) == {"/X": "switch"}
    load = [p for p in buck() if p[0] != "L1"]
    assert fast(*load, *GND) == {}


def test_a_declaration_adds_a_net_and_takes_none_away():
    pins = [("U1", "1", "/A", "CLK", "output"), ("U2", "6", "/A", "IN", "input"),
            ("U1", "2", "/B", "ALERT", "output"), ("U2", "7", "/B", "IN", "input"), *GND]  # fmt: skip
    assert fast(*pins, declared=("B",)) == {"/A": "clock", "/B": "declared"}


# ---------------------------------------------------------------- the rule file, the gate, the guide


def test_each_kind_and_each_limit_names_a_document_of_the_index_and_its_page():
    data = json.loads(returnpaths.RULES.read_text(encoding="utf-8"))
    index = json.loads((ROOT / "rules" / "references" / "index.json").read_text(encoding="utf-8"))
    held = {d["id"]: d for d in index["documents"]}
    for doc_id, doc in data["documents"].items():
        assert doc["sha256"] == held[doc_id]["sha256"] and doc["url"] == held[doc_id]["url"]
    places = [*data["limits"].values(), *(k["basis"] for k in data["kinds"].values())]
    for place in places:
        assert place["document"] in data["documents"]
        assert re.search(r"\bpages? \d", place["where"]), place
    assert data["limits"]["stitch"]["max"] == pytest.approx(200 * 0.0254)


def test_the_gate_is_red_on_a_failure_and_on_a_file_it_cannot_read(tmp_path):
    def project(folder: Path):
        return types.SimpleNamespace(dir=folder, pcb=next(folder.glob("*.kicad_pcb")))

    held = returnpaths.gate(project(PASS), None, True, None)
    assert not held["red"] and held["summary"] == "return path (1 fast nets): 0 fail, 0 not judged"
    failed = returnpaths.gate(project(BOARDS / "fail-return-via"), None, False, None)
    assert failed["red"] and len(failed["failures"]) == 1
    quiet = returnpaths.gate(project(BOARDS / "pass-rc-divider"), None, True, None)
    assert not quiet["red"] and quiet["summary"] == ""
    (tmp_path / "x.kicad_pcb").write_text("(kicad_pcb", encoding="utf-8")
    broken = returnpaths.gate(project(tmp_path), None, False, None)
    assert broken["red"] and broken["failures"][0].startswith("return path not run: ")


def test_next_answers_each_line_with_its_own_step():
    for fault in ("split", "via"):
        line = judged(BOARDS / f"fail-return-{fault}")[1][0].removeprefix("fail: ")
        answer = next(h for h in guide.HINTS if re.search(h[0], f"drc: {line}"))
        assert "return path" in answer[0] and answer[2].startswith(guide.HIGHSPEED)


@pytest.mark.engine
@needs_kicad
@pytest.mark.parametrize("name", ["pass-return-paths", "fail-return-split", "fail-return-via"])
def test_the_drc_gate_prints_it_beside_kicads_own(name, tmp_path):
    """Without --strict the gate's exit is the return path's. With it, 1 line of another check stands on
    every board of the fixture: the oscillator X1 has no part number, and the check footprint-drawing
    holds no drawing of it."""
    fails = 0 if name.startswith("pass") else 1
    for strict in ((), ("--strict",)):
        run = subprocess.run(
            [sys.executable, str(CLI), "drc", str(BOARDS / name), "--out", str(tmp_path), *strict],
            capture_output=True,
            text=True,
            check=False,
        )
        said = run.stdout + run.stderr
        assert run.returncode == (1 if strict else fails), said
        assert "0 errors, 0 warnings (0 unconnected, 0 parity)" in said
        assert f"return path (1 fast nets): {fails} fail, 0 not judged" in said
        assert said.count("- return path ") == fails
        lines = [line.strip() for line in said.splitlines() if line.strip().startswith("- ")]
        other = [line for line in lines if not line.startswith("- return path ")]
        assert other == [
            f"- {'' if strict else 'warning: '}footprint-drawing: not judged: X1: no part number: write "
            "its row in parts.csv (Value, Footprint, MPN)"
        ], said
