"""The floating-inputs check of the ERC gate (tools/floating_inputs.py): every input held at all times.

The fixtures are the 5 boards of tests/boards/floating_board.py, run through `workcenter erc`: 1 with each
input held, and 1 for each way of losing the level - the driver in reset, unplugged, off, or the pull not
fitted. The rest hand the module a netlist written here in KiCad's XML form, and start no engine: 1 circuit
for each thing that holds an input, for each thing that only seems to, and for each way tried to fool it.
"""

from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import sys
from pathlib import Path
from types import SimpleNamespace
from xml.sax.saxutils import quoteattr

import pytest
from conftest import engine

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools"))
import floating_inputs as fi  # noqa: E402
import guide  # noqa: E402
import ratings  # noqa: E402

CLI = ROOT / "tools" / "workcenter"
BOARDS = ROOT / "tests" / "boards"
# The documents this file cites, by their ids in rules/references/index.json (`workcenter references rules`).
CITES = {
    "ti-slua618a": "section 3.5, page 21: the resistor between gate and source",
    "ti-scba004e": "section 2, pages 4 and 5: an input held while its driver is high-impedance",
    "ti-sces651": "sections 8.3.5 and 8.4: 10 kohm from each I/O to its supply, and none with OE low",
    "raspberrypi-rp2040": "tables 636 and 639, pages 589 and 590: each pin's reset state",
    "ti-slvsar1e": "the pin table, page 3: the inputs' own pull-downs",
}
needs_kicad = engine(
    pytest.mark.skipif(shutil.which("kicad-cli") is None, reason="kicad-cli is not installed")
)

# ------------------------------------------------------------------ the fixtures


def erc(project: Path, out: Path, *flags: str) -> dict:
    proc = subprocess.run(
        [sys.executable, str(CLI), "erc", str(project), "--json", "--out", str(out), *flags],
        capture_output=True,
        text=True,
        check=False,
        env={**os.environ, "PYTHONDONTWRITEBYTECODE": "1"},
    )
    return json.loads(proc.stdout)[0]


FAILS = {
    "fail-floating-reset": (
        "floating-inputs: Q1 pin 1 (G) on GATE: nothing holds this gate: "
        "U2 pin 24 PB4 is high-impedance in reset [ST DS12992, the note of the pin table's legend, page 35]"
    ),
    "fail-floating-unplugged": (
        "floating-inputs: U3 pin 2 on SENSE: nothing holds it, and its datasheet gives it no pull: "
        "J2 pin 1 Pin_1 is "
        "a connector's, open while nothing is plugged in"
    ),
    "fail-floating-supply": (
        "floating-inputs: U5 pin 2 on FAR: nothing holds it, and its datasheet gives it no pull: "
        "U6, which drives it, "
        "is on +3V3_SW, which U4 can turn off, while U5 has its supply"
    ),
    "fail-floating-unfitted": (
        "floating-inputs: Q1 pin 1 (G) on GATE: nothing holds this gate: "
        "U2 pin 24 PB4 is high-impedance in reset [ST DS12992, the note of the pin table's legend, page 35]; "
        "R2 to GND is valued `100k DNP`"
    ),
}


@needs_kicad
def test_the_board_with_every_input_held_passes_strict(tmp_path):
    """This check's own part holds with --strict. The gate's other checks speak for themselves:
    tests/test_pins_group.py holds every line of every check on this board."""
    own = erc(BOARDS / "pass-floating-inputs", tmp_path, "--strict")["details"]["floating_inputs"]
    assert (own["red"], own["summary"], own["failures"], own["warnings"]) == (False, "", [], [])
    r = erc(BOARDS / "pass-floating-inputs", tmp_path)
    assert r["status"] == "pass" and not [ln for ln in r["details"]["warnings"] if ln.startswith(fi.CHECK)]


@pytest.mark.parametrize("name", FAILS)
@needs_kicad
def test_each_way_to_lose_the_level_fails_on_1_line(name, tmp_path):
    """KiCad's own rules find nothing on any of the 4; the 1 line names the part, the pin and the net,
    the document and the resistor to add."""
    r = erc(BOARDS / name, tmp_path)
    (line,) = r["details"]["failures"]
    assert r["status"] == "fail" and not any(r["details"]["counts"].values()), r["details"]["counts"]
    # The firmware's pins stand before it on the line, for the board's microcontroller (firmwarepins.py).
    assert r["summary"].startswith("0 errors, 0 warnings, ")
    assert ", floating inputs: 1 fail, 0 not judged" in r["summary"]
    assert line.startswith(FAILS[name]), line
    assert "add a resistor" in line and re.search(r"TI S(LUA618A|CBA004E), section [\d.]+, page", line)


@needs_kicad
def test_a_pull_marked_dnp_in_kicad_holds_nothing(tmp_path):
    """The pass board with KiCad's own `Do not populate` set on R2, as an editor sets it."""
    project = tmp_path / "board"
    shutil.copytree(BOARDS / "pass-floating-inputs", project, ignore=shutil.ignore_patterns("build"))
    sch = project / "inputs.kicad_sch"
    text = sch.read_text(encoding="utf-8")
    at = text.index('(property "Reference" "R2"')
    dnp = text.rindex("(dnp no)", 0, at)
    sch.write_text(text[:dnp] + "(dnp yes)" + text[dnp + len("(dnp no)") :], encoding="utf-8")
    (line,) = erc(project, tmp_path / "out")["details"]["failures"]
    assert "Q1 pin 1 (G) on GATE" in line and "R2 to GND is marked not fitted" in line


@pytest.mark.parametrize("name", ["pass-floating-inputs", *FAILS])
@needs_kicad
def test_the_fixture_is_what_its_design_file_writes(name):
    proc = subprocess.run(
        [sys.executable, str(CLI), "design", str(BOARDS / name / "design.py"), "--check"],
        capture_output=True,
        text=True,
        check=False,
        env={**os.environ, "PYTHONDONTWRITEBYTECODE": "1"},
    )
    assert proc.returncode == 0 and "2 files match design.py" in proc.stdout, proc.stdout + proc.stderr


# ------------------------------------------------------------------ circuits written here

IN, OUT, IO, PWR, SOFT = "input", "output", "bidirectional", "power_in", "passive"


def r(value="10k", **more):
    return dict({"lib": "Device:R", "value": value, "pins": {"1": ("", SOFT), "2": ("", SOFT)}}, **more)


FET = {"lib": "Transistor_FET:2N7002", "pins": {"1": ("G", IN), "2": ("S", SOFT), "3": ("D", SOFT)}}
# A microcontroller whose datasheet is read: ST DS12992, page 35, sets every I/O as an analog input in reset.
MCU = {
    "lib": "MCU_ST_STM32G0:STM32G031G8Ux",
    "value": "STM32G031G8U6",
    "pins": {"1": ("VDD", PWR), "2": ("VSS", PWR), "3": ("PA0", IO), "4": ("PA1", IO)},
}
UNREAD = {"lib": "MCU:M0", "pins": MCU["pins"]}  # 1 whose datasheet nobody read
CONN = {"lib": "Connector_Generic:Conn_01x03", "pins": {str(i): (f"Pin_{i}", SOFT) for i in (1, 2, 3)}}
LOGIC = {"lib": "74xGxx:BUF", "pins": {"1": ("A", IN), "2": ("GND", PWR), "3": ("VCC", PWR), "4": ("Y", OUT)}}
LDO = {
    "lib": "Regulator:LDO",
    "pins": {"1": ("IN", PWR), "2": ("GND", PWR), "3": ("EN", IN), "4": ("OUT", "power_out")},
}


def netlist(parts: dict[str, tuple[dict, dict[str, str]]]) -> str:
    """KiCad's XML of `parts`: a reference -> (what the part is, pin -> net). A pin on no net stands
    alone on one of KiCad's `unconnected-` nets."""
    comps, nets = [], {}
    for ref, (part, on) in parts.items():
        lib, _, name = part["lib"].partition(":")
        marks = "".join(f'<property name="{m}"/>' for m in part.get("marks", ()))
        comps.append(
            f'<comp ref="{ref}"><value>{part.get("value", name)}</value><footprint></footprint>'
            f'<libsource lib="{lib}" part="{name}" description={quoteattr(part.get("about", ""))}/>'
            f"{marks}</comp>"
        )
        for pin, (called, kind) in part["pins"].items():
            net = on.get(pin, f"unconnected-({ref}-Pad{pin})")
            node = f'<node ref="{ref}" pin="{pin}" pinfunction={quoteattr(called)} pintype="{kind}"/>'
            nets.setdefault(net, []).append(node)
    body = "".join(f"<net name={quoteattr(n)}>{''.join(nodes)}</net>" for n, nodes in nets.items())
    return f"<export><components>{''.join(comps)}</components><nets>{body}</nets></export>"


def board(**more) -> dict:
    """A board of 5 V on J1, a 3.3 V regulator U1 and a microcontroller U2, with `more` on it."""
    return {
        "J1": (CONN, {"1": "+5V", "2": "GND"}),
        "U1": (LDO, {"1": "+5V", "2": "GND", "3": "+5V", "4": "+3V3"}),
        "U2": (MCU, {"1": "+3V3", "2": "GND", "3": "CTL", "4": "CTL2"}),
        **more,
    }


def judged(
    tmp_path: Path,
    parts: dict,
    stated: dict | None = None,
    facts: list | None = None,
    strict=False,
    others: dict | None = None,
):
    """`stated` is this check's part of pins.json, `others` the parts of other checks."""
    if stated is not None or others is not None:
        said = {**({"floating-inputs": stated} if stated is not None else {}), **(others or {})}
        (tmp_path / "pins.json").write_text(json.dumps(said), encoding="utf-8")
    if facts:
        (tmp_path / "library" / "facts").mkdir(parents=True, exist_ok=True)
        for i, one in enumerate(facts):
            (tmp_path / "library" / "facts" / f"{i}.json").write_text(json.dumps(one), encoding="utf-8")
    cli = SimpleNamespace(schematic_netlist=lambda project, out: (netlist(parts), ""))
    return fi.gate(SimpleNamespace(dir=tmp_path, sch=tmp_path / "inputs.kicad_sch"), tmp_path, strict, cli)


def words(result: dict) -> tuple[int, int]:
    return len(result["failures"]), len(result["warnings"])


GATE = {"1": "GATE", "2": "GND", "3": "LOAD"}


def gate_board(**more) -> dict:
    """U2's port pin on Q1's gate behind R1."""
    return board(Q1=(FET, GATE), R1=(r("100"), {"1": "CTL", "2": "GATE"}), **more)


HELD = {
    "a resistor to ground": {"R2": (r(), {"1": "GATE", "2": "GND"})},
    "a resistor on the port's side of the series resistor": {"R2": (r(), {"1": "CTL", "2": "GND"})},
    "2 resistors in a row to a rail": {
        "R2": (r(), {"1": "GATE", "2": "MID"}),
        "R3": (r(), {"1": "MID", "2": "+3V3"}),
    },
    "a gate driver's output": {"U3": (LOGIC, {"1": "+3V3", "2": "GND", "3": "+3V3", "4": "GATE"})},
    "1 element of a resistor pack": {
        "RN1": (
            {
                "lib": "Device:R_Pack02",
                "pins": {"1": ("R1.1", SOFT), "2": ("R2.1", SOFT), "3": ("R2.2", SOFT), "4": ("R1.2", SOFT)},
            },
            {"1": "GATE", "4": "GND", "2": "X", "3": "Y"},
        )
    },
}


@pytest.mark.parametrize("name", HELD)
def test_what_holds_a_gate(name, tmp_path):
    assert words(judged(tmp_path, gate_board(**HELD[name]))) == (0, 0)


def test_a_gate_held_to_its_own_source_on_a_net_that_is_no_rail(tmp_path):
    parts = gate_board(R2=(r(), {"1": "GATE", "2": "SRC"}))
    parts["Q1"] = (FET, {"1": "GATE", "2": "SRC", "3": "LOAD"})
    assert words(judged(tmp_path, parts)) == (0, 0)
    parts["R2"] = (r(), {"1": "GATE", "2": "LOAD"})  # to the drain: no level
    assert words(judged(tmp_path, parts)) == (1, 0)


NOT_HELD = {
    "nothing": {},
    "a capacitor": {"C1": ({**r("100n"), "lib": "Device:C"}, {"1": "GATE", "2": "GND"})},
    "a capacitor named as a resistor": {"R2": ({**r("100n"), "lib": "Device:C"}, {"1": "GATE", "2": "GND"})},
    "a clamp diode": {
        "D1": (
            {"lib": "Device:D_Zener", "pins": {"1": ("K", SOFT), "2": ("A", SOFT)}},
            {"1": "GATE", "2": "GND"},
        )
    },
    "a push button": {
        "SW1": (
            {"lib": "Switch:SW_Push", "pins": {"1": ("1", SOFT), "2": ("2", SOFT)}},
            {"1": "GATE", "2": "GND"},
        )
    },
    "an open solder jumper": {
        "JP1": (
            {"lib": "Jumper:SolderJumper_2_Open", "pins": {"1": ("A", SOFT), "2": ("B", SOFT)}},
            {"1": "GATE", "2": "GND"},
        )
    },
    "a pull to another port pin": {"R2": (r(), {"1": "GATE", "2": "CTL2"})},
    "a pull marked DNP": {"R2": (r(marks=["dnp"]), {"1": "GATE", "2": "GND"})},
    "a pull left out of the BOM": {"R2": (r(marks=["exclude_from_bom"]), {"1": "GATE", "2": "GND"})},
    "a pull off the board": {"R2": (r(marks=["exclude_from_board"]), {"1": "GATE", "2": "GND"})},
    "a pull valued not fitted": {"R2": (r("10k NF"), {"1": "GATE", "2": "GND"})},
    "a driver marked DNP": {
        "U3": ({**LOGIC, "marks": ["dnp"]}, {"1": "+3V3", "2": "GND", "3": "+3V3", "4": "GATE"})
    },
    "a port pin its symbol calls an output": {
        "U3": (
            {**MCU, "pins": {"1": ("VDD", PWR), "2": ("PB7", OUT)}},
            {"1": "+3V3", "2": "GATE"},
        )
    },
}


@pytest.mark.parametrize("name", NOT_HELD)
def test_what_does_not_hold_a_gate(name, tmp_path):
    found = judged(tmp_path, gate_board(**NOT_HELD[name]))
    assert words(found) == (1, 0), found
    (line,) = found["failures"]
    assert re.search(r"Q1 pin 1 \(G\) on GATE: nothing holds this gate: .*U2 pin 3 PA0 is high-i", line)


@pytest.mark.parametrize("net", ["GND_EN", "VSENSE", "+GATE", "VSS_ON"])
def test_a_net_named_like_a_rail_is_none(net, tmp_path):
    parts = gate_board(J2=(CONN, {"1": "FAN"}))
    parts["Q1"], parts["R1"] = (FET, {**GATE, "1": net}), (r("100"), {"1": "CTL", "2": net})
    assert words(judged(tmp_path, parts)) == (1, 0)


def test_a_transistor_from_another_library(tmp_path):
    """Pins named G, D and S are a transistor whatever the library types them; a Q whose symbol names no
    pin is not judged; an insulated-gate transistor's gate is a gate; a bipolar one's base is not."""
    parts = gate_board()
    parts["Q1"] = ({"lib": "Mine:FET", "pins": {"1": ("G", SOFT), "2": ("S", SOFT), "3": ("D", SOFT)}}, GATE)
    assert words(judged(tmp_path, parts)) == (1, 0)
    parts["Q1"] = ({"lib": "Mine:Q", "pins": {str(i): (str(i), SOFT) for i in (1, 2, 3)}}, GATE)
    assert words(judged(tmp_path, parts)) == (0, 1)
    parts["Q1"] = ({"lib": "Mine:T", "pins": {"1": ("G", IN), "2": ("E", SOFT), "3": ("C", SOFT)}}, GATE)
    assert words(judged(tmp_path, parts)) == (1, 0)
    parts["Q1"] = ({"lib": "Mine:T", "pins": {"1": ("B", IN), "2": ("E", SOFT), "3": ("C", SOFT)}}, GATE)
    assert words(judged(tmp_path, parts)) == (0, 0)


def test_each_gate_of_a_dual_transistor(tmp_path):
    pins = {
        "1": ("S1", SOFT),
        "2": ("G1", IN),
        "3": ("S2", SOFT),
        "4": ("G2", IN),
        "5": ("D2", SOFT),
        "6": ("D1", SOFT),
    }
    dual = ({"lib": "Mine:DUAL", "pins": pins}, {"1": "GND", "2": "CTL", "3": "GND", "4": "CTL2"})
    found = judged(tmp_path, board(Q1=dual, R2=(r(), {"1": "CTL", "2": "GND"})))
    assert words(found) == (1, 0) and "Q1 pin 4 (G2) on CTL2" in found["failures"][0]


# ------------------------------------------------------------------ an IC's inputs


def ic(**named) -> dict:
    """An IC on +3V3 with the named pins: name=(type)."""
    pins = {"1": ("VDD", PWR), "2": ("GND", PWR)}
    pins |= {str(i): (name, kind) for i, (name, kind) in enumerate(named.items(), start=3)}
    return {"lib": "Mine:SENSOR", "pins": pins}


ON = {"1": "+3V3", "2": "GND"}


def test_an_input_nothing_holds_is_not_judged_and_fails_strict(tmp_path):
    parts = board(U3=(ic(DIN=IN), {**ON, "3": "CTL"}))
    found = judged(tmp_path, parts)
    (line,) = found["warnings"]
    assert not found["red"] and found["not_judged"] == 1
    assert line.startswith(
        "floating-inputs: U3 pin 3 (DIN) on CTL: not judged: nothing is known to hold it: U2 pin 3 PA0"
    )
    assert "No document read here says what U3 (SENSOR) does with the pin undriven" in line
    assert " TI " not in line  # a general note says nothing of the pin of a part nobody read
    assert '`U3.3` under `pins` of pins.json under "floating-inputs"' in line
    strict = judged(tmp_path, parts, strict=True)
    assert strict["red"] and strict["failures"] == [line] and strict["warnings"] == []


def test_a_control_pin_a_symbol_types_passive_is_an_input(tmp_path):
    """Each is read as an input: a select, an address or a threshold pin is judged here, and a reset, a
    strap or an enable is left to power-up-state (tools/powerup.py), whose line it then is."""
    for name, here in (
        ("EN", False), ("~{RESET}", False), ("nCS", True), ("CS#", True), ("EN/UVLO", True),
        ("BOOT0", False), ("A0", True),
    ):  # fmt: skip
        found = judged(tmp_path, board(U3=(ic(**{name: SOFT}), {**ON, "3": "CTL"})))
        left = [n for n in found["notes"] if "left to power-up-state" in n]
        assert (words(found), len(left)) == (((0, 1), 0) if here else ((0, 0), 1)), name
    quiet = judged(tmp_path, board(U3=(ic(OUT=SOFT), {**ON, "3": "CTL"})))
    assert (words(quiet), quiet["notes"]) == ((0, 0), [])


def test_what_another_checks_part_of_the_file_states_is_not_asked_for_again(tmp_path):
    """1 statement of 1 fact serves each check that needs it (tools/pinsfile.py): the pull inside a part
    that power-up-state's part states, and the pull-up of a net that swapped-signals' or logic-levels'
    part states."""
    parts = board(U3=(ic(DIN=IN), {**ON, "3": "CTL"}))
    assert words(judged(tmp_path, parts, others={})) == (0, 1)
    entry = {"open": "high", "document": "SENSOR datasheet, revision B", "where": "page 4"}
    for key in ("U3.3", "U3.DIN", "U3.din"):
        assert words(judged(tmp_path, parts, others={"power-up-state": {"pins": {key: entry}}})) == (0, 0)
    assert words(judged(tmp_path, parts, others={"power-up-state": {"pins": {"U3.4": entry}}})) == (0, 1)
    for said in (
        {"swapped-signals": {"pullups": {"CTL": {"board": "../main", "net": "CTL"}}}},
        {
            "logic-levels": {
                "pulls": {"CTL": {"pin": "U2.3", "ohms": 50e3, "source": "its datasheet, page 9"}}
            }
        },
    ):
        found = judged(tmp_path, parts, others=said)
        assert words(found) == (0, 0), said
        assert [n for n in found["notes"] if "held by the pull-up pins.json states for CTL" in n], found
    # a pull-up stated for another net holds nothing here
    other = {"swapped-signals": {"pullups": {"CTL2": {"board": "../main", "net": "CTL"}}}}
    assert words(judged(tmp_path, parts, others=other)) == (0, 1)


def test_an_enable_the_projects_file_says_floats_is_still_this_checks_failure(tmp_path):
    """What power-up-state judges is left to it only while no datasheet's word on the pin is known here."""
    parts = board(U3=(ic(EN=IN), {**ON, "3": "CTL"}))
    assert words(judged(tmp_path, parts)) == (0, 0)
    assert words(judged(tmp_path, parts, {"pins": {"U3.3": pin("floats")}})) == (1, 0)


def test_an_ic_whose_symbol_types_no_pin_is_not_judged(tmp_path):
    chip = {"lib": "Mine:CHIP", "pins": {str(i): (str(i), SOFT) for i in range(1, 6)}}
    (line,) = judged(tmp_path, board(U3=(chip, {"1": "+3V3", "2": "GND", "3": "CTL"})))["warnings"]
    assert "U3: not judged: its symbol Mine:CHIP types none of its pins" in line


def test_the_pins_of_a_part_left_open_are_1_line(tmp_path):
    (line,) = judged(tmp_path, board(U3=(ic(A=IN, B=IN), ON)))["warnings"]
    assert "U3 pins 3 (A), 4 (B): not judged: left open, wired to nothing" in line


def test_an_inputs_driver_with_no_type_is_named(tmp_path):
    drv = {"lib": "Mine:DRV", "pins": {"1": ("VDD", PWR), "2": ("GATE", SOFT)}}
    (line,) = judged(tmp_path, board(Q1=(FET, GATE), U3=(drv, {"1": "+3V3", "2": "GATE"})))["warnings"]
    assert "not judged: U3 pin 2 GATE may drive it, and its symbol gives the pin no type" in line
    assert "state `driven`" in line and '`U3.2` under `pins` of pins.json under "floating-inputs"' in line
    parts = board(Q1=(FET, GATE), U3=(drv, {"1": "+3V3", "2": "GATE"}))
    assert words(judged(tmp_path, parts, {"pins": {"U3.2": pin("driven", part="DRV")}})) == (0, 0)
    parts = gate_board()  # a port pin has a type: no word of the project's makes it an output
    found = judged(tmp_path, parts, {"pins": {"U2.3": pin("driven", part=MCU["value"])}})
    assert found["red"] and "`driven` is for a pin whose symbol gives no type" in found["failures"][0]


def test_a_true_word_on_an_input_tied_to_a_rail_is_no_fault(tmp_path):
    parts = board(U3=(ic(EN=IN), {**ON, "3": "+3V3"}))
    assert words(judged(tmp_path, parts, {"pins": {"U3.3": pin("floats")}})) == (0, 0)


BUS = {"CS": IN, "SCK": IN, "SDI": IN}


@pytest.mark.parametrize(("rail", "passed"), [("+3V3", True), ("GND", False), (None, False)])
def test_a_bus_is_passed_only_while_the_chip_select_is_held_off(rail, passed, tmp_path):
    more = {"R2": (r(), {"1": "SEL", "2": rail})} if rail else {}
    mcu = {**MCU, "pins": {**MCU["pins"], "5": ("PA2", IO)}}
    parts = board(U3=(ic(**BUS), {**ON, "3": "SEL", "4": "CTL", "5": "CTL2"}), **more)
    parts["U2"] = (mcu, {"1": "+3V3", "2": "GND", "3": "CTL", "4": "CTL2", "5": "SEL"})
    found = judged(tmp_path, parts)
    assert words(found) == (0, 0 if passed else 3 if rail is None else 2)
    assert len(found["notes"]) == (2 if passed else 0)


def test_converters_and_oscillators_hold_their_own_pins(tmp_path):
    coil = {"lib": "Device:L", "pins": {"1": ("", SOFT), "2": ("", SOFT)}}
    crystal = {"lib": "Device:Crystal", "pins": {"1": ("", SOFT), "2": ("", SOFT)}}
    chip = ic(BOOT=IN, SW=OUT, XIN=IN, XOUT=OUT)
    parts = board(
        U3=(chip, {**ON, "3": "BST", "4": "SW", "5": "XIN", "6": "XOUT"}),
        C1=({**r("100n"), "lib": "Device:C"}, {"1": "BST", "2": "SW"}),
        L1=(coil, {"1": "SW", "2": "VOUT"}),
        Y1=(crystal, {"1": "XIN", "2": "XOUT"}),
    )
    assert words(judged(tmp_path, parts)) == (0, 0)


def test_a_3_state_buffer_with_its_enable_on_a_rail_never_lets_go(tmp_path):
    pins = {"1": ("", IN), "2": ("", IN), "3": ("GND", PWR), "4": ("", "tri_state"), "5": ("VCC", PWR)}
    buf = {"lib": "74xGxx:74AHCT1G125", "pins": pins}
    on = {"1": "GND", "2": "+3V3", "3": "GND", "4": "GATE", "5": "+3V3"}
    parts = board(Q1=(FET, GATE), U3=(buf, on))
    assert words(judged(tmp_path, parts)) == (0, 0)
    parts["U3"] = (buf, {**on, "1": "CTL"})
    parts["R9"] = (r(), {"1": "CTL", "2": "+3V3"})
    (line,) = judged(tmp_path, parts)["failures"]
    assert "U3 pin 4 lets go while it is not enabled" in line


# A TXS0104E by its Value, as rules/logic/levels.json names it: 10 kohm inside from each I/O to its side's
# supply (TI SCES651K, section 8.3.5), and every I/O high-impedance while OE is low (section 8.4).
XLAT = {
    "lib": "Logic_LevelTranslator:TXS0104EPW",
    "value": "TXS0104E",
    "pins": {
        "1": ("V_{CCA}", PWR), "2": ("A1", IO), "7": ("GND", PWR), "8": ("OE", IN), "13": ("B1", IO),
        "14": ("V_{CCB}", PWR),
    },
}  # fmt: skip
XLAT_ON = {"1": "+3V3", "2": "RXD", "7": "GND", "8": "+3V3", "13": "FAR", "14": "+5V"}


def test_a_translators_own_pull_up_holds_its_line_while_it_is_enabled(tmp_path):
    reader = (ic(DIN=IN), {**ON, "3": "RXD"})
    assert words(judged(tmp_path, board(U3=reader, U4=(XLAT, XLAT_ON)))) == (0, 0)
    # behind a series resistor too, as a resistor to the rail would
    series = board(U3=reader, U4=(XLAT, {**XLAT_ON, "2": "NEAR"}), R8=(r("100"), {"1": "NEAR", "2": "RXD"}))
    assert words(judged(tmp_path, series)) == (0, 0)


@pytest.mark.parametrize(
    ("oe", "more"),
    [("CTL", {"R9": (r(), {"1": "CTL", "2": "GND"})}), ("GND", {})],
    ids=["a port pin can take OE low", "OE stands on ground"],
)
def test_a_translator_that_can_be_off_holds_nothing_and_is_not_called_a_port_pin(oe, more, tmp_path):
    """The line says what is known of the pin: it is bidirectional. A port pin's reset is a
    microcontroller's, and SLAU272D is not cited for a translator."""
    parts = board(U3=(ic(DIN=IN), {**ON, "3": "RXD"}), U4=(XLAT, {**XLAT_ON, "8": oe}), **more)
    (line,) = judged(tmp_path, parts)["warnings"]
    assert line.startswith(
        "floating-inputs: U3 pin 3 (DIN) on RXD: not judged: nothing is known to hold it: "
        "U4 pin 2 A1 is bidirectional, and nothing says it drives the line at all times. No document"
    )
    assert "reset" not in line and "SLAU272D" not in line


def test_a_translators_pull_up_to_a_rail_that_can_be_off_gives_no_level(tmp_path):
    parts = switched(U6=(XLAT, {**XLAT_ON, "1": "+3V3_SW", "8": "+3V3_SW", "2": "FAR", "13": "B_SIDE"}))
    del parts["U3"]
    (line,) = judged(tmp_path, parts)["warnings"]
    assert "U5 pin 1 (A) on FAR" in line and "its pull is to +3V3_SW, which U4 can turn off" in line


def test_a_bidirectional_pin_with_no_entry_and_no_ports_name_is_not_called_a_port_pin(tmp_path):
    codec = (ic(SDIO=IO), {**ON, "3": "DATA"})
    (line,) = judged(tmp_path, board(U3=(ic(DIN=IN), {**ON, "3": "DATA"}), U4=codec))["warnings"]
    assert "U4 pin 3 SDIO is bidirectional, and nothing says it drives the line at all times" in line
    assert "reset" not in line
    # a microcontroller's port pin keeps its line, with its own part's document
    (line,) = judged(tmp_path, board(U3=(ic(DIN=IN), {**ON, "3": "CTL"})))["warnings"]
    assert "U2 pin 3 PA0 is high-impedance in reset [ST DS12992, the note of the pin table's legend" in line


# ------------------------------------------------------------------ what the part's own document says


def test_no_reason_is_taken_from_another_familys_guide(tmp_path):
    """A microcontroller nobody read: neither a cause nor a cure, and the line says what is not known. The
    first text of this check gave each port pin TI's guide of the MSP430FR57xx."""
    parts = gate_board()
    parts["U2"] = (UNREAD, parts["U2"][1])
    found = judged(tmp_path, parts)
    (line,) = found["warnings"]
    assert words(found) == (0, 1)
    assert line.startswith(
        "floating-inputs: Q1 pin 1 (G) on GATE: not judged: no reset state is read for U2 (M0), whose port "
        "pin 3 PA0 may hold it: state what its datasheet gives the pin in reset"
    )
    assert "TI " not in line and "add a resistor" not in line and "high-impedance" not in line
    parts = board(U3=(ic(DIN=IN), {**ON, "3": "CTL"}))
    parts["U2"] = (UNREAD, parts["U2"][1])
    (line,) = judged(tmp_path, parts)["warnings"]
    assert "U2 pin 3 PA0 is a port pin, and no reset state is read for U2 (M0)" in line and "TI " not in line


RP2040 = {
    "lib": "MCU_RaspberryPi:RP2040",
    "pins": {
        "1": ("IOVDD", PWR), "57": ("GND", PWR), "24": ("SWCLK", IN), "31": ("GPIO20", IO),
        "38": ("GPIO26/ADC0", IO),
    },
}  # fmt: skip
RP_ON = {"1": "+3V3", "57": "GND", "24": "SWCLK", "31": "CTL", "38": "CTL2"}


def test_a_pull_the_parts_own_pin_table_gives_holds_the_line(tmp_path):
    """RP2040 Datasheet, table 636: each GPIO's reset state is Pull-Down; table 639: SWCLK's is Pull-Up
    (universal-controller v0.1: 5 lines said that nothing held them)."""
    parts = board(U3=(ic(DIN=IN, SDI=IN), {**ON, "3": "CTL", "4": "CTL2"}), Q1=(FET, {**GATE, "1": "CTL"}))
    parts["U2"] = (RP2040, RP_ON)
    parts["J2"] = (CONN, {"1": "SWCLK"})
    found = judged(tmp_path, parts)
    assert words(found) == (0, 0), found
    # the pull lives on the part's own supply: with that off, the line has no level
    parts["U4"] = (LDO, {"1": "+5V", "2": "GND", "3": "EN_SW", "4": "+3V3_SW"})
    parts["J3"] = (CONN, {"1": "EN_SW"})
    parts["U2"] = (RP2040, {**RP_ON, "1": "+3V3_SW"})
    lines = judged(tmp_path, parts)["warnings"]
    assert len(lines) == 2 and all(
        "U2, which drives it, is on +3V3_SW, which U4 can turn off" in x for x in lines
    )


def test_an_input_with_its_makers_own_pull_is_held(tmp_path):
    """DRV8833, SLVSAR1E, page 3: AIN1 to BIN2 `Internal pulldown`."""
    pins = {"1": ("VM", PWR), "2": ("GND", PWR), "16": ("AIN1", IN), "9": ("BIN1", IN)}
    parts = board(U3=({"lib": "Driver_Motor:DRV8833PWP", "pins": pins}, {**ON, "16": "CTL"}))
    parts["U2"] = (UNREAD, parts["U2"][1])
    assert words(judged(tmp_path, parts)) == (0, 0)


def test_a_pin_its_maker_leaves_open_is_not_told_to_be_tied(tmp_path):
    """Quectel's BG95 Hardware Design, table 5: `If unused, keep this pin open` (fire-alarm-communicator
    v0.1: 1 line told the reader to wire 6 of them to a rail)."""
    pins = {"32": ("VBAT_BB", PWR), "3": ("GND", PWR)}
    pins |= {str(i): (name, IN) for i, name in enumerate(("ADC0", "ADC1", "MAIN_DTR", "MAIN_RTS"), 40)}
    pins |= {"96": ("PON_TRIG", IN), "42": ("USIM_DET", IN)}
    modem = ({"lib": "RF_GSM:BG95-M1", "pins": pins}, {"32": "+3V3", "3": "GND"})
    assert words(judged(tmp_path, board(U3=modem))) == (0, 0)


def test_the_parts_table_agrees_with_the_power_up_checks():
    """What 2 rule files say of 1 pin of 1 part is the same, and each row names its place in the document."""
    rules = json.loads(fi.RULES.read_text(encoding="utf-8"))
    ups = json.loads((ROOT / "rules" / "power-up.json").read_text(encoding="utf-8"))
    shas = {d.get("sha256") for d in ups["documents"].values()}
    seen = 0
    for part in rules["parts"]:
        assert set(part) <= {"match", "unless", "source", "pins"}
        for row in part["pins"]:
            assert ("undriven" in row) != ("reset" in row) and row["says"] and "page" in row["where"]
            assert row.get("undriven", "open") in ("up", "down", "biased", "open")
            assert row.get("reset", "none") in ("up", "down", "none")
        for family in ups["parts"].values():
            if family["match"] == part["match"] and "gpio_open" in family:
                assert part["source"]["sha256"] in shas
                assert part["pins"][0]["reset"] == {"low": "down", "high": "up"}[family["gpio_open"]["level"]]
                seen += 1
    assert seen == 2  # the RP2040 and the RP2350


# ------------------------------------------------------------------ the driver's supply


def switched(**more) -> dict:
    """U4 makes +3V3_SW while U2 asks; U3 on it drives U5's input on +3V3."""
    return board(
        U4=(LDO, {"1": "+5V", "2": "GND", "3": "CTL", "4": "+3V3_SW"}),
        R9=(r(), {"1": "CTL", "2": "GND"}),
        U3=(LOGIC, {"1": "+3V3_SW", "2": "GND", "3": "+3V3_SW", "4": "FAR"}),
        U5=(LOGIC, {"1": "FAR", "2": "GND", "3": "+3V3", "4": "OUT"}),
        **more,
    )


def test_a_driver_whose_supply_can_be_switched_off(tmp_path):
    (line,) = judged(tmp_path, switched())["warnings"]
    assert "U5 pin 1 (A) on FAR" in line
    assert "U3, which drives it, is on +3V3_SW, which U4 can turn off, while U5 has its supply" in line
    assert words(judged(tmp_path, switched(R2=(r(), {"1": "FAR", "2": "GND"})))) == (0, 0)
    # a pull to the rail that is off with the driver gives no level either
    (line,) = judged(tmp_path, switched(R2=(r(), {"1": "FAR", "2": "+3V3_SW"})))["warnings"]
    assert "can turn off" in line


def test_a_driver_whose_regulator_is_always_on_holds(tmp_path):
    parts = switched()
    parts["U4"] = (LDO, {"1": "+5V", "2": "GND", "3": "+5V", "4": "+3V3_SW"})
    del parts["R9"]
    assert words(judged(tmp_path, parts)) == (0, 0)


def test_a_driver_off_with_the_input_holds(tmp_path):
    parts = switched()
    parts["U5"] = (LOGIC, {"1": "FAR", "2": "GND", "3": "+3V3_SW", "4": "OUT"})
    assert words(judged(tmp_path, parts)) == (0, 0)


def test_a_rail_behind_a_p_channel_transistor_can_be_off(tmp_path):
    parts = switched(R3=(r(), {"1": "CTL2", "2": "+3V3"}))
    del parts["U4"], parts["R9"]
    parts["Q2"] = ({**FET, "about": "P-Channel MOSFET"}, {"1": "CTL2", "2": "+3V3", "3": "+3V3_SW"})
    (line,) = judged(tmp_path, parts)["warnings"]
    assert "is on +3V3_SW, which Q2 can turn off" in line


def test_a_driver_on_another_plug(tmp_path):
    parts = board(
        J2=(CONN, {"1": "VBAT", "2": "GND"}),
        U3=(LOGIC, {"1": "VBAT", "2": "GND", "3": "VBAT", "4": "FAR"}),
        U5=(LOGIC, {"1": "FAR", "2": "GND", "3": "+3V3", "4": "OUT"}),
    )
    (line,) = judged(tmp_path, parts)["warnings"]
    assert "U3, which drives it, is on VBAT, from J2, while U5 has its supply" in line


# ------------------------------------------------------------------ what the project states


def pin(held="up", part="SENSOR", **more) -> dict:
    return {"held": held, "part": part, "source": "SENSOR datasheet, revision B", "page": 4, **more}


def line_of(held="up") -> dict:
    return {"held": held, "by": "R4, 10k to 3.3 V", "source": "the display board's schematic"}


def test_a_stated_pull_holds_and_a_stated_float_fails(tmp_path):
    parts = board(U3=(ic(EN=IN), {**ON, "3": "CTL"}))
    for held, want in (("up", (0, 0)), ("biased", (0, 0)), ("open", (0, 0)), ("floats", (1, 0))):
        assert words(judged(tmp_path, parts, {"pins": {"U3.3": pin(held)}})) == want, held


@pytest.mark.parametrize(
    ("stated", "said"),
    [
        ({"pins": {"U3.3": pin(part="OTHER")}}, "part: `OTHER` is stated, and U3 is a SENSOR now"),
        ({"pins": {"U3.3": {**pin(), "page": 0}}}, "pins: U3.3"),
        ({"pins": {"U3.3": {k: v for k, v in pin().items() if k != "source"}}}, "`source`"),
        ({"pins": {"U3.9": pin()}}, "no such pin on the schematic"),
        ({"pins": {"U3.3": pin("high")}}, "held: one of up, down, biased, open, floats, driven is asked"),
        ({"pins": {"U3.1": pin()}}, "pins: U3.1 holds no input: take the entry out"),
        ({"connectors": {"J1.3": line_of()}}, "connectors: J1.3 holds no input: take the entry out"),
        ({"nets": {}}, "nets"),
    ],
)
def test_a_statement_the_schematic_does_not_bear_out_fails(stated, said, tmp_path):
    found = judged(tmp_path, board(U3=(ic(EN=IN), {**ON, "3": "CTL"})), stated)
    assert found["red"] and any(said in line for line in found["failures"]), found


@pytest.mark.parametrize(("held", "want"), [("down", (0, 0)), ("floats", (1, 0))])
def test_a_port_pins_own_pull_in_reset_holds_the_gate(held, want, tmp_path):
    """Some microcontrollers pull each port pin down in reset: the line of 1 nobody read says where to
    state it, and what is stated then holds the gate or fails it."""
    parts = gate_board()
    parts["U2"] = (UNREAD, parts["U2"][1])
    (line,) = judged(tmp_path, parts)["warnings"]
    assert "state what its datasheet gives the pin in reset (`up`, `down` or `floats`), as `U2.3`" in line
    stated = {"pins": {"U2.3": pin(held, part="M0")}}
    assert words(judged(tmp_path, parts, stated)) == want


@pytest.mark.parametrize("held", ["open", "biased"])
def test_no_statement_lets_a_gate_stand_open(held, tmp_path):
    stated = {"pins": {"Q1.1": pin(held, part="2N7002")}}
    assert words(judged(tmp_path, gate_board(), stated)) == (1, 0)


def test_a_line_from_the_board_that_feeds_this_one(tmp_path):
    """A connector's stated line holds an input only where the input's part is fed through it: with the
    plug out, neither has a supply. From another plug the statement changes nothing."""
    parts = board(U3=(ic(DIN=IN), {**ON, "3": "FAR_EN"}))
    parts["J1"] = (CONN, {"1": "+5V", "2": "GND", "3": "FAR_EN"})
    (line,) = judged(tmp_path, parts)["warnings"]
    assert (
        'or state what holds J1.3 on the other board, under `connectors` of pins.json under "floating-inputs"'
        in line
    )
    assert words(judged(tmp_path, parts, {"connectors": {"J1.3": line_of()}})) == (0, 0)
    parts["J1"], parts["J2"] = (CONN, {"1": "+5V", "2": "GND"}), (CONN, {"1": "FAR_EN", "2": "GND"})
    (line,) = judged(tmp_path, parts, {"connectors": {"J2.1": line_of()}})["warnings"]
    assert "states J2.1, and U3 is fed from J1 with J2 open" in line


# ------------------------------------------------------------------ the parts' facts

SOURCE = {"document": "SENSOR datasheet", "read": "2026-12-24", "second_reader": "no"}


def facts(**en) -> dict:
    limits = {"abs": [-0.3, 4.6], "page": 4}
    pins = [
        {"numbers": ["1"], "name": "VDD", "role": "supply", **limits},
        {"numbers": ["2"], "name": "GND", "role": "ground"},
        {"numbers": ["3"], "name": "EN", "role": "input", **limits, **en},
    ]
    return {"kind": "ic", "family": "digital", "symbol": "Mine:SENSOR", "source": SOURCE, "pins": pins}


def test_the_facts_say_which_pin_is_an_input_and_what_holds_it(tmp_path):
    parts = board(U3=(ic(FOO=SOFT), {**ON, "3": "CTL"}))
    (line,) = judged(tmp_path, parts, facts=[facts()])["warnings"]
    assert "`undriven` of pin 3 in 0.json" in line
    assert words(judged(tmp_path, parts, facts=[facts(undriven={"held": "down", "page": 5})])) == (0, 0)
    assert words(judged(tmp_path, parts, facts=[facts(undriven={"held": "floats", "page": 5})])) == (1, 0)


def test_the_projects_file_and_the_facts_that_disagree_are_refused(tmp_path):
    parts = board(U3=(ic(EN=IN), {**ON, "3": "CTL"}))
    found = judged(
        tmp_path, parts, {"pins": {"U3.3": pin("up")}}, [facts(undriven={"held": "floats", "page": 5})]
    )
    assert found["red"] and "facts say `floats`" in found["failures"][0]


@pytest.mark.parametrize(
    "wrong", [{"held": "maybe", "page": 5}, {"held": "up"}, {"held": "up", "page": 0}, "up"]
)
def test_the_facts_loader_refuses_another_undriven(wrong, tmp_path):
    (tmp_path / "a.json").write_text(json.dumps(facts(undriven=wrong)), encoding="utf-8")
    with pytest.raises(ratings.Refusal, match="undriven"):
        ratings.read_facts(tmp_path)


def test_facts_that_cannot_be_read_leave_the_symbols_word(tmp_path):
    """An unfilled skeleton is 1 line not judged, and the gate of Q1 is judged all the same."""
    found = judged(tmp_path, gate_board(), facts=[{**facts(), "family": "FILL"}])
    assert words(found) == (1, 1)
    assert "not judged with the parts' facts" in found["warnings"][0] and "`FILL`" in found["warnings"][0]


# ------------------------------------------------------------------ the gate, and the step it names


def test_every_document_the_check_cites_is_quoted_in_its_rule_file():
    rules = json.loads(fi.RULES.read_text(encoding="utf-8"))
    assert {d["id"] for d in rules["documents"].values()} == set(fi.CITES)
    assert all(d["says"] and d["cite"] for d in rules["documents"].values())


def test_next_names_the_step_for_a_floating_input():
    step, _ = guide.hint("erc", FAILS["fail-floating-reset"])
    assert step.startswith("Hold the input: add the resistor the line names")
