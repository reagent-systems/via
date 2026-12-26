"""tools/debugaccess.py, the check `debug-access`: a way in to each programmable part, and a place to probe
each rail. The boards here are written by `project` below, a few footprints each; the fixture boards that
KiCad judges are `*-debug-*` under tests/boards, built by debug_board.py."""

from __future__ import annotations

import json
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
BOARDS = ROOT / "tests" / "boards"
sys.path[:0] = [str(ROOT / "tools"), str(BOARDS)]
sys.dont_write_bytecode = True  # no __pycache__ beside debug_board.py: a test lists the folders there
import debug_board  # noqa: E402
import debugaccess  # noqa: E402
import kicadgen  # noqa: E402

# The fixture of each of debug_board.VARIANTS, in its order.
FOLDERS = ("pass-debug-access", *(f"fail-debug-{v}" for v in debug_board.VARIANTS[1:]))
CITES = {
    "st-an4989": "section 4.1, page 40",
    "microchip-avr042": "section 4.1.1, page 8",
    "ti-slau278": "figure 2-2, page 22",
}
QFN = "Package_DFN_QFN:QFN-32"
PADS = "TestPoint:TestPoint_Pad_D1.0mm"
SMD = '"F.Cu" "F.Mask" "F.Paste"'


def part(
    ref,
    symbol,
    pins,
    value="",
    footprint="Lib:Part",
    at=None,
    dnp=False,
    layers=SMD,
    side="F.Cu",
    through=False,
):
    """1 part: `pins` is a list of (pad number, pin name, pin type, net)."""
    return dict(
        ref=ref,
        symbol=symbol,
        pins=pins,
        value=value,
        footprint=footprint,
        at=at,
        dnp=dnp,
        layers=layers,
        side=side,
        through=through,
    )


def two(ref, symbol, a, b, value="", **more):
    return part(ref, symbol, [("1", "", "passive", a), ("2", "", "passive", b)], value, **more)


def header(ref, *nets, **more):
    pins = [(str(i), f"Pin_{i}", "passive", n) for i, n in enumerate(nets, 1)]
    return part(
        ref, "Connector_Generic:Conn_01xNN", pins, "HDR", "Connector_PinHeader_2.54mm:X", through=True, **more
    )


def pad(ref, net, **more):
    return part(
        ref, "Connector:TestPoint", [("1", "1", "passive", net)], net, more.pop("footprint", PADS), **more
    )


def stm(
    ref="U1",
    swdio="SWDIO",
    swclk="SWCLK",
    nrst="NRST",
    symbol="MCU_ST_STM32F1:STM32F103C8Tx",
    value="STM32F103C8T6",
    **more,
):
    pins = [
        ("1", "VDD", "power_in", "+3V3"),
        ("2", "VSS", "power_in", "GND"),
        ("3", "NRST", "input", nrst),
        ("4", "PA13", "bidirectional", swdio),
        ("5", "PA14", "bidirectional", swclk),
        ("6", "PA0", "bidirectional", ""),
    ]
    return part(ref, symbol, pins, value, more.pop("footprint", "Package_QFP:LQFP-48"), **more)


SWD = ("+3V3", "SWDIO", "SWCLK", "NRST", "GND")


def project(folder: Path, *parts: dict, stated: dict | None = None, schematic: bool = True) -> Path:
    """Write the parts as a board and its schematic, or as a board KiCad's editor wrote, each pad with its
    pin's name, and no schematic; each part stands 10 mm from the last."""
    foot, libs, syms = [], [], []
    for i, p in enumerate(parts):
        x, y = p["at"] or (20.0 + 10.0 * i, 20.0)
        pads = "".join(
            f'(pad "{n}" {"thru_hole" if p["through"] else "smd"} rect (at {0.5 * k} 0) (size 0.4 0.4) '
            f"{'(drill 0.2) (layers "*.Cu" "*.Mask")' if p['through'] else '(layers ' + p['layers'] + ')'}"
            + (f' (net "{net}")' if net else "")
            + ("" if schematic else f' (pinfunction "{w}") (pintype "{t}")')
            + ")\n"
            for k, (n, w, t, net) in enumerate(p["pins"])
        )
        foot.append(
            f'(footprint "{p["footprint"]}" (layer "{p["side"]}") (at {x} {y}) '
            f"(attr smd{' exclude_from_bom exclude_from_pos_files dnp' if p['dnp'] else ''})\n"
            f'(property "Reference" "{p["ref"]}" (at 0 0) (layer "F.Fab"))\n'
            f'(property "Value" "{p["value"]}" (at 0 0) (layer "F.Fab"))\n{pads})\n'
        )
        name = f"{p['symbol']}"
        pins = "".join(
            f'(pin {t} line (at 0 0 0) (length 1) (name "{w}") (number "{n}"))' for n, w, t, _ in p["pins"]
        )
        libs.append(f'(symbol "{name}@{i}" (symbol "x_1_1" {pins}))')
        syms.append(
            f'(symbol (lib_name "{name}@{i}") (lib_id "{name}") (dnp {"yes" if p["dnp"] else "no"})'
            f'(property "Reference" "{p["ref"]}") (property "Value" "{p["value"]}"))'
        )
    pcb = folder / "b.kicad_pcb"
    pcb.write_text(f"(kicad_pcb (version 20241229)\n{''.join(foot)})\n", encoding="utf-8")
    if schematic:
        text = f"(kicad_sch (version 20250114) (lib_symbols {''.join(libs)}) {''.join(syms)})"
        (folder / "b.kicad_sch").write_text(text, encoding="utf-8")
    else:
        (folder / "b.kicad_sch").unlink(missing_ok=True)
    if stated is not None:
        (folder / "pins.json").write_text(json.dumps({"debug-access": stated}), encoding="utf-8")
    else:
        (folder / "pins.json").unlink(missing_ok=True)
    return pcb


def judged(folder: Path, *parts: dict, **more) -> tuple[list[str], list[str], list[str]]:
    pcb = project(folder, *parts, **more)
    sch = folder / "b.kicad_sch"
    return debugaccess.check(folder, pcb, sch if sch.is_file() else None)


def one(lines: list[str], *words: str) -> None:
    assert len(lines) == 1, lines
    assert all(w in lines[0] for w in words), lines[0]


# ---------------------------------------------------------------- a way in


def test_swd_on_a_header_holds(tmp_path):
    fails, unjudged, ways = judged(tmp_path, stm(), header("J1", *SWD))
    assert (fails, unjudged) == ([], [])
    assert ways == ["U1 by SWD (SWDIO at J1.2, SWCLK at J1.3, reset at J1.4)"]


def test_swd_on_test_pads_of_both_faces_holds(tmp_path):
    back = {"side": "B.Cu", "layers": '"B.Cu" "B.Mask"'}
    pads = [
        pad("TP1", "SWDIO"),
        pad("TP2", "SWCLK", **back),
        pad("TP3", "NRST"),
        pad("TP4", "+3V3"),
        pad("TP5", "GND"),
    ]
    fails, unjudged, ways = judged(tmp_path, stm(), *pads)
    assert (fails, unjudged, len(ways)) == ([], [], 1)


@pytest.mark.parametrize(
    "gone, says",
    [
        (1, "SWDIO, U1 pin 4 (PA13)"),
        (2, "SWCLK, U1 pin 5 (PA14)"),
        (3, "reset, U1 pin 3 (NRST)"),
        (0, "the target's supply, U1 pin 1 (VDD)"),
        (4, "the ground, net GND"),
    ],
)
def test_each_signal_the_tool_needs_is_asked_for(tmp_path, gone, says):
    nets = [n for i, n in enumerate(SWD) if i != gone]
    fails, _, _ = judged(tmp_path, stm(), header("J1", *nets))
    one(
        fails,
        "debug-access: U1 (STM32F103C8T6): SWD: ",
        says,
        "STM32 microcontroller debug toolbox",
        "https://",
        "read 2026-12-24",
        "section 4.1, page 40",
        "Fix: ",
    )


def test_an_open_pin_and_a_tied_pin_and_2_signals_on_1_net_fail(tmp_path):
    fails, _, _ = judged(tmp_path, stm(swdio="", swclk="GND"), header("J1", *SWD))
    assert len(fails) == 2
    assert "SWDIO, U1 pin 4 (PA13) at (21.50, 20.00) mm, is not connected" in fails[0]
    assert "net GND, is tied to the ground: no tool can drive it" in fails[1]
    fails, _, _ = judged(tmp_path, stm(swclk="SWDIO"), header("J1", *SWD))
    one(fails, "SWCLK and SWDIO of U1 are on 1 net, SWDIO")


def test_a_pull_up_is_no_way_to_a_connector(tmp_path):
    """+3V3 stands on the header; SWDIO reaches it through its pull-up and is not on the header for that."""
    fails, _, _ = judged(
        tmp_path,
        stm(),
        two("R1", "Device:R", "SWDIO", "+3V3", "10k"),
        header("J1", "+3V3", "", "SWCLK", "NRST", "GND"),
    )
    one(fails, "SWDIO", "it joins only R1.1, U1.4")


def test_series_parts_are_followed_and_a_dnp_one_is_not(tmp_path):
    line = header("J1", "+3V3", "DIO_J", "SWCLK", "NRST", "GND")
    ok = judged(tmp_path, stm(), two("R1", "Device:R", "SWDIO", "DIO_J", "100"), line)
    assert ok[:2] == ([], [])
    fails, _, _ = judged(tmp_path, stm(), two("R1", "Device:R", "SWDIO", "DIO_J", "100", dnp=True), line)
    one(fails, "SWDIO", "reaches no connector")
    _, unjudged, _ = judged(tmp_path, stm(), two("R1", "Device:R", "SWDIO", "DIO_J", "1M"), line)
    one(unjudged, "not judged", "runs through R1 (1M) to J1", "330 ohm", "section 4.1.1, page 8")
    fails, _, _ = judged(tmp_path, stm(), two("C9", "Device:C", "SWDIO", "DIO_J", "100n"), line)
    one(fails, "SWDIO", "reaches no connector")


def test_a_pad_under_the_mask_or_under_a_part_is_no_way_on(tmp_path):
    rest = header("J1", "+3V3", "", "SWCLK", "NRST", "GND")
    fails, _, _ = judged(tmp_path, stm(), rest, pad("TP1", "SWDIO", layers='"F.Cu"'))
    one(fails, "TP1 pad 1 at (40.00, 20.00) mm is no way on: the solder mask covers it")
    big = part("U9", "Lib:Thing", [("1", "A", "passive", "X"), ("9", "B", "passive", "X")], at=(39.8, 20.0))
    fails, _, _ = judged(tmp_path, stm(), rest, pad("TP1", "SWDIO", at=(40.0, 20.0)), big)
    one(fails, "it lies under U9")
    fails, _, _ = judged(tmp_path, stm(), rest, pad("TP1", "SWDIO", at=(40.0, 20.0)), dict(big, dnp=True))
    assert fails == []


# ---------------------------------------------------------------- 5 ways to fool it


def test_a_new_name_and_another_library_do_not_hide_a_part(tmp_path):
    fails, _, _ = judged(
        tmp_path, stm(symbol="Mine:Chip", value="CTRL", footprint="Mine:X"), header("J1", "+3V3", "GND")
    )
    assert len(fails) == 3 and "U1 (CTRL): SWD" in fails[0]
    # with the reference of a connector too
    fails, _, _ = judged(
        tmp_path, stm(ref="J7", symbol="Mine:Chip", value="CTRL"), header("J1", "+3V3", "GND")
    )
    assert len(fails) == 3 and "J7 (CTRL): SWD" in fails[0]


def test_a_board_with_no_schematic_is_read_by_its_pads_pin_names(tmp_path):
    chip = stm(symbol="Mine:Chip", value="CTRL")
    assert judged(tmp_path, chip, header("J1", *SWD), schematic=False)[:2] == ([], [])
    assert len(judged(tmp_path, chip, header("J1", "+3V3", "GND"), schematic=False)[0]) == 3


def test_a_part_marked_dnp_is_judged(tmp_path):
    fails, _, _ = judged(tmp_path, stm(dnp=True), header("J1", "+3V3", "GND"))
    assert len(fails) == 3


def test_a_declaration_that_lies_fails(tmp_path):
    board = (stm(), header("J1", "+3V3", "GND"))
    fails, _, _ = judged(tmp_path, *board, stated={"not_programmable": {"U1": "a sensor"}})
    assert "not_programmable.U1: its name says stm32g" not in fails[0]
    assert (
        "not_programmable.U1: its name says stm32, a part that is programmed" in fails[0] and len(fails) == 4
    )
    pins = [(str(i), f"X{i}", "passive", "") for i in range(1, 6)]
    unknown = part("U1", "MCU_ST_STM8:STM8S003F3P", pins, "STM8S003F3P6")
    fails, _, _ = judged(tmp_path, unknown, stated={"not_programmable": {"U1": "a sensor"}})
    one(fails, "not_programmable.U1: its name has MCU_ST_STM8:, a part that is programmed")
    fails, _, _ = judged(tmp_path, *board, stated={"host": {"U1": {"part": "U2", "why": "x"}}})
    assert "host.U1: U2 is no programmable part of the board" in fails[0] and len(fails) == 4
    fails, _, _ = judged(tmp_path, *board, stated={"not_programmable": {"U8": "a sensor"}})
    assert "the board has no part U8" in fails[0]


@pytest.mark.parametrize(
    "ref, symbol, value",
    [
        ("J2", "Device:R", "10k"),
        ("TP9", "Device:R", "10k"),
        ("P3", "Device:C", "100n"),
        ("X1", "Device:Crystal", "8M"),
    ],
)
def test_a_part_with_the_reference_of_a_connector_is_no_way_on(tmp_path, ref, symbol, value):
    """SWDIO's pull-up called J2, TP9 or P3, or a crystal on it, is no place for the tool's wire."""
    board = (stm(), header("J1", "+3V3", "", "SWCLK", "NRST", "GND"))
    fails, _, _ = judged(tmp_path, *board, two(ref, symbol, "SWDIO", "+3V3", value))
    assert any("SWDIO" in f and "reaches no connector and no bare test pad" in f for f in fails), fails


@pytest.mark.parametrize("ref", ["U1", "C1", "J1"])
def test_through_is_for_a_switch_and_not_for_the_part_itself_or_a_capacitor(tmp_path, ref):
    board = (
        stm(),
        two("C1", "Device:C", "SWDIO", "OTHER", "100n"),
        header("J1", "+3V3", "OTHER", "SWCLK", "NRST", "GND"),
    )
    fails, _, _ = judged(tmp_path, *board, stated={"through": {ref: "closed"}})
    assert len(fails) == 2 and f"through.{ref}: " in fails[0] and "SWDIO" in fails[1], fails


def test_a_switch_is_crossed_only_where_it_is_stated(tmp_path):
    pins = [("1", "COM", "passive", "SWDIO"), ("2", "NC", "passive", "DIO_J"), ("3", "IN", "input", "SEL")]
    board = (
        stm(),
        part("U9", "Analog_Switch:X", pins, "TS5A3166"),
        header("J1", "+3V3", "DIO_J", "SWCLK", "NRST", "GND"),
    )
    one(judged(tmp_path, *board)[0], "SWDIO", "it joins only U1.4, U9.1")
    said = {"through": {"U9": "normally closed, IN low by R9"}}
    assert judged(tmp_path, *board, stated=said)[:2] == ([], [])


def test_a_stated_pin_the_symbol_names_elsewhere_fails(tmp_path):
    pins = [
        ("1", "VDD", "power_in", "+3V3"),
        ("2", "VSS", "power_in", "GND"),
        ("3", "PD1/SWIM", "bidirectional", ""),
        ("4", "NRST", "input", "NRST"),
    ]
    chip = part("U1", "MCU_ST_STM8:STM8S003F3P", pins, "STM8S003F3P6")
    said = {"document": "UM0470, page 10", "signals": {"SWIM": "4", "VDD": "1", "GND": "2"}}
    line = header("J1", "+3V3", "NRST", "GND")
    one(
        judged(tmp_path, chip, line, stated={"pins": {"U1": said}})[0],
        "pins.U1: SWIM is stated as pin 4 (NRST), and the symbol names pin 3 (PD1/SWIM)",
    )
    said["signals"] = {"SWIM": "3", "VDD": "1", "GND": "4"}
    one(
        judged(tmp_path, chip, line, stated={"pins": {"U1": said}})[0],
        "pins.U1: GND is stated as pin 4 (NRST), which is on no ground net",
    )


@pytest.mark.parametrize(
    "stated, says",
    [
        ({"skip": True}, "key 'skip'"),
        ({"not_programmable": {"U1": " "}}, "say why"),
        ([], "an object is asked"),
        ({"pins": {"U1": {"signals": {"SWIM": "1", "GND": "2"}}}}, '"document"'),
        ({"pins": {"U1": {"document": "D, page 1", "signals": {"SWIM": "1"}}}}, "name the ground"),
        ({"host": {"U1": "U2"}}, '"why"'),
        ({"probe": "CLK"}, "a list"),
    ],
)
def test_a_debug_json_of_another_form_is_refused(tmp_path, stated, says):
    with pytest.raises(debugaccess.Refusal, match='pins.json under "debug-access"') as exc:
        judged(tmp_path, stm(), header("J1", *SWD), stated=stated)
    assert says in str(exc.value)


# ---------------------------------------------------------------- loads


def test_a_capacitor_or_another_parts_output_on_a_debug_line_fails(tmp_path):
    fails, _, _ = judged(tmp_path, stm(), header("J1", *SWD), two("C5", "Device:C", "SWCLK", "GND", "100n"))
    one(fails, "SWCLK", "loaded by the capacitor C5 (100n)", "none is allowed", "3-pin Debug Connector")
    assert (
        judged(tmp_path, stm(), header("J1", *SWD), two("C5", "Device:C", "SWCLK", "GND", "100n", dnp=True))[
            0
        ]
        == []
    )
    out = part("U2", "74xGxx:74LVC1G17", [("2", "", "input", "X"), ("4", "Y", "output", "SWDIO")], "BUF")
    fails, _, _ = judged(tmp_path, stm(), header("J1", *SWD), out)
    one(fails, "SWDIO", "is driven by the output U2 pin 4 (Y)", "section 4.1.1, page 8")


def msp(*more):
    pins = [
        ("1", "DVCC", "power_in", "+3V3"),
        ("2", "DVSS", "power_in", "GND"),
        ("3", "RST/NMI/SBWTDIO", "input", "RST"),
        ("4", "TEST/SBWTCK", "input", "TEST"),
    ]
    return (
        part("U1", "MCU_Texas_MSP430:X", pins, "MSP430FR5720"),
        header("J1", "+3V3", "RST", "TEST", "GND"),
        *more,
    )


def test_the_msp430_reset_capacitor_is_held_to_2_2_nf(tmp_path):
    assert judged(tmp_path, *msp(two("C1", "Device:C", "RST", "GND", "2.2n")))[:2] == ([], [])
    fails, _, _ = judged(tmp_path, *msp(two("C1", "Device:C", "RST", "GND", "10n")))
    one(fails, "SBWTDIO", "C1 (10n)", "2.2 nF at the most", "figure 2-2, note B, page 22")
    fails, _, _ = judged(
        tmp_path,
        *msp(two("C1", "Device:C", "RST", "GND", "1.5n"), two("C2", "Device:C", "RST", "GND", "1n5")),
    )
    one(fails, "C2 (1n5)")


def test_a_pic_takes_no_capacitor_diode_or_pull_on_its_programming_pins(tmp_path):
    pins = [
        ("1", "VDD", "power_in", "+5V"),
        ("2", "VSS", "power_in", "GND"),
        ("3", "RA3/~{MCLR}/VPP", "input", "MCLR"),
        ("4", "RA0/ICSPDAT", "bidirectional", "PGD"),
        ("5", "RA1/ICSPCLK", "bidirectional", "PGC"),
    ]
    base = (
        part("U1", "MCU_Microchip_PIC16:X", pins, "PIC16F1455"),
        header("J1", "MCLR", "+5V", "GND", "PGD", "PGC"),
        two("R1", "Device:R", "MCLR", "+5V", "10k"),
    )
    assert judged(tmp_path, *base)[:2] == ([], [])
    fails, _, _ = judged(
        tmp_path,
        *base,
        two("C1", "Device:C", "MCLR", "GND", "100n"),
        two("D1", "Device:D", "PGC", "GND"),
        two("R2", "Device:R", "PGD", "+5V", "10k"),
    )
    assert len(fails) == 3 and all("section 3.2.5, page 14" in f for f in fails), fails


# ---------------------------------------------------------------- bootloaders, hosts and other families


def esp(ref="U1", boot="BOOT", tx="TX", rx="RX", dp="", dm=""):
    pins = [
        ("1", "3V3", "power_in", "+3V3"),
        ("2", "GND", "power_in", "GND"),
        ("3", "IO9", "bidirectional", boot),
        ("4", "IO20/RXD", "bidirectional", rx),
        ("5", "IO21/TXD", "bidirectional", tx),
        ("6", "IO18", "bidirectional", dm),
        ("7", "IO19", "bidirectional", dp),
    ]
    return part(ref, "RF_Module:ESP32-C3-WROOM-02", pins, "ESP32-C3-WROOM-02", "RF_Module:ESP32-C3-WROOM-02")


def test_a_bootloader_needs_its_boot_pin_within_reach(tmp_path):
    pull = two("R1", "Device:R", "BOOT", "+3V3", "10k")
    line = header("J1", "+3V3", "TX", "RX", "GND")
    fails, _, _ = judged(tmp_path, esp(), line, pull)
    one(
        fails,
        "UART bootloader: boot, U1 pin 3 (IO9)",
        "it joins only R1.1, U1.3",
        "ESP32-C3: Download Guidelines",
    )
    button = two("SW1", "Switch:SW_Push", "BOOT", "GND")
    assert judged(tmp_path, esp(), line, pull, button)[2] == [
        "U1 by UART bootloader (TXD at J1.2, RXD at J1.3, boot at SW1.1)"
    ]
    usb = header("J2", "", "DP", "DM", "GND")
    assert "USB bootloader" in judged(tmp_path, esp(tx="", rx="", dp="DP", dm="DM"), usb, button)[2][0]


def test_a_part_programmed_by_another_is_stated_and_the_statement_is_checked(tmp_path):
    host = part(
        "U1",
        "MCU_ST_STM32F1:X",
        [
            *stm()["pins"],
            ("7", "PA9", "bidirectional", "TX"),
            ("8", "PA10", "bidirectional", "RX"),
            ("9", "PA8", "bidirectional", "BOOT"),
        ],
        "STM32F103C8T6",
    )
    board = (host, header("J1", *SWD), esp("U2"))
    fails, unjudged, _ = judged(tmp_path, *board)
    assert fails == [] and len(unjudged) == 3 and all("goes to U1 alone" in u for u in unjudged)
    said = {"host": {"U2": {"part": "U1", "why": "firmware/src/bridge.c"}}}
    fails, unjudged, ways = judged(tmp_path, *board, stated=said)
    assert (fails, unjudged) == ([], []) and "TXD from U1" in ways[1]
    fails, _, _ = judged(tmp_path, host, header("J1", *SWD), esp("U2", boot="LONE"), stated=said)
    one(fails, "U2", "boot", "LONE")


def test_an_unknown_programmable_part_is_not_judged_until_its_pins_are_stated(tmp_path):
    pins = [
        ("1", "VDD", "power_in", "+3V3"),
        ("2", "VSS", "power_in", "GND"),
        ("3", "PD1", "bidirectional", "SWIM"),
        ("4", "NRST", "input", "NRST"),
        ("5", "PA1", "input", ""),
        ("6", "PA2", "input", ""),
        ("7", "PA3", "input", ""),
    ]
    chip = part("U1", "MCU_ST_STM8:STM8S003F3P", pins, "STM8S003F3P6")
    line = header("J1", "+3V3", "SWIM", "NRST", "GND")
    _, unjudged, _ = judged(tmp_path, chip, line)
    one(
        unjudged,
        "U1",
        "looks programmable: its name has MCU_ST_STM8:",
        'pins.json under "debug-access" (`pins`)',
    )
    _, unjudged, _ = judged(tmp_path, dict(chip, symbol="Mine:Y", value="Y"), line)
    one(unjudged, "4 of its pins are named like a port")
    said = {
        "pins": {
            "U1": {
                "document": "UM0470, page 10",
                "signals": {"SWIM": "3", "NRST": "4", "VDD": "1", "GND": "2"},
            }
        }
    }
    assert judged(tmp_path, chip, line, stated=said)[2] == [
        "U1 by its stated pins (SWIM at J1.2, NRST at J1.3)"
    ]
    fails, _, _ = judged(tmp_path, chip, header("J1", "+3V3", "NRST", "GND"), stated=said)
    one(fails, "SWIM", 'pins.json under "debug-access": UM0470, page 10')
    said["pins"]["U1"]["signals"]["SWIM"] = "33"
    one(judged(tmp_path, chip, line, stated=said)[0], "U1 has no pin 33")


def test_a_processor_module_with_a_recovery_pin_states_the_way_in_it_uses(tmp_path):
    """The Snapdragon module of examples/snapdragon-dev-board: JTAG open, flashed over USB in recovery."""
    pins = [
        ("1", "VCC_IN_5V", "power_in", "+5V"),
        ("2", "GND", "power_in", "GND"),
        ("3", "JTAG_TMS(SWDIO)", "bidirectional", ""),
        ("4", "JTAG_TCK(SWCLK)", "input", ""),
        ("5", "FORCE_RECOVERY#", "input", "REC"),
        ("6", "USB0_DP", "bidirectional", "DP"),
        ("7", "USB0_DM", "bidirectional", "DM"),
    ]
    module = part("U1", "Mine:SOM", pins, "SOM")
    line = header("J1", "+5V", "GND", "DP", "DM", "REC")
    _, unjudged, _ = judged(tmp_path, module, line)
    one(
        unjudged,
        "its debug port is not connected, and U1 pin 5 (FORCE_RECOVERY#)",
        'pins.json under "debug-access" (`pins`)',
    )
    way = {"D+": "6", "D-": "7", "RECOVERY": "5", "GND": "2"}
    said = {"pins": {"U1": {"document": "the module's data sheet, page 9", "signals": way}}}
    assert judged(tmp_path, module, line, stated=said)[2][0].startswith("U1 by its stated pins (")
    fails, _, _ = judged(tmp_path, module, header("J1", "+5V", "GND", "DP", "DM"), stated=said)
    assert any("RECOVERY, U1 pin 5" in f for f in fails), fails
    # with no such pin, an open debug port is a failure
    bare = dict(module, pins=[p for p in pins if p[0] != "5"])
    assert len(judged(tmp_path, bare, line)[0]) == 2
    # and a part Via has a family for keeps its family's way in
    said = {"pins": {"U1": {"document": "a lie", "signals": {"PA0": "6", "GND": "2"}}}}
    fails, _, _ = judged(tmp_path, stm(), header("J1", "+3V3", "GND"), stated=said)
    assert "is of the family stm32" in fails[0] and len(fails) == 4


def test_a_part_with_port_names_that_takes_no_program_is_stated_or_known(tmp_path):
    """An I/O expander Via knows needs no word; a chip whose pins alone look like ports needs 1."""
    pins = [("1", "VCC", "power_in", "+3V3"), ("2", "GND", "power_in", "GND")]
    pins += [(str(i), f"GPIO{i}", "bidirectional", "") for i in range(3, 8)]
    line = header("J1", "+3V3", "GND")
    assert judged(tmp_path, part("U1", "Interface_Expansion:TCA9534", pins, "TCA9534"), line)[:2] == ([], [])
    chip = part("U1", "Mine:PMIC", pins, "PMIC")
    one(judged(tmp_path, chip, line)[1], "5 of its pins are named like a port (GPIO3, GPIO4, GPIO5, GPIO6)")
    said = {"not_programmable": {"U1": "a power supply set by its straps, datasheet page 1"}}
    assert judged(tmp_path, chip, line, stated=said)[:2] == ([], [])
    jtag = [*pins, *((str(i), n, "passive", "") for i, n in enumerate(("TMS", "TCK", "TDI", "TDO"), 8))]
    assert len(judged(tmp_path, dict(chip, pins=jtag), line)[0]) == 4
    assert judged(tmp_path, dict(chip, pins=jtag), line, stated=said)[:2] == ([], [])


def test_firmware_with_no_part_to_take_it_is_not_judged(tmp_path):
    (tmp_path / "firmware").mkdir()
    (tmp_path / "firmware" / "main.c").write_text("int main(void) { return 0; }\n", encoding="utf-8")
    chip = part("U1", "Mine:Y", [("1", "A", "input", "+3V3"), ("2", "B", "input", "GND")], "Y")
    one(judged(tmp_path, chip, header("J1", "+3V3", "GND"))[1], "has a folder firmware/ and no part")


@pytest.mark.parametrize(
    "name, pins, nets, way",
    [
        ("RP2040", ["SWDIO", "SWCLK", "~{QSPI_SS}", "RUN"], ["D", "C"], "SWD"),
        ("nRF52840", ["SWDIO", "SWDCLK", "P0.18/~{RESET}"], ["D", "C"], "SWD"),
        ("ATmega328P-A", ["PB3", "PB4", "PB5", "~{RESET}/PC6"], ["A", "B", "C", "R"], "ISP"),
        ("ATtiny1614-SS", ["~{RESET}/PA0"], ["U"], "UPDI"),
        ("ATSAMD21G18A", ["PA31", "PA30", "~{RESET}"], ["D", "C", "R"], "SWD"),
        ("MYSTERY", ["PGED2", "PGEC2", "~{MCLR}"], ["D", "C", "M"], "ICSP pair 2"),
        ("LFE5U", ["TMS", "TCK", "TDI", "TDO"], ["A", "B", "C", "D"], "JTAG"),
    ],
)
def test_each_family_is_found_and_its_way_in_held(tmp_path, name, pins, nets, way):
    rows = [("1", "VDD", "power_in", "+3V3"), ("2", "VSS", "power_in", "GND")]
    rows += [
        (str(i), p, "bidirectional", nets[i - 3] if i - 3 < len(nets) else "") for i, p in enumerate(pins, 3)
    ]
    fails, unjudged, ways = judged(
        tmp_path, part("U1", "Mine:X", rows, name), header("J1", "+3V3", "GND", *nets)
    )
    assert (fails, unjudged) == ([], []) and ways[0].startswith(f"U1 by {way} ("), (fails, unjudged, ways)
    fails, _, _ = judged(tmp_path, part("U1", "Mine:X", rows, name), header("J1", "+3V3", "GND", *nets[1:]))
    one(fails, f"U1 ({name}): {way}: ")


def test_a_debug_header_of_the_projects_own_library_is_no_programmable_part(tmp_path):
    pins = [
        ("1", "VTref", "passive", "+3V3"),
        ("2", "SWDIO", "passive", "SWDIO"),
        ("3", "SWCLK", "passive", "SWCLK"),
        ("4", "NRST", "passive", "NRST"),
        ("5", "GND", "passive", "GND"),
    ]
    fails, unjudged, ways = judged(tmp_path, stm(), part("J1", "Mine:SWD", pins, "SWD", "Mine:SWD"))
    assert (fails, unjudged, len(ways)) == ([], [], 1)


# ---------------------------------------------------------------- rails


def ldo(out="+1V8", **more):
    pins = [
        ("1", "IN", "power_in", "VIN"),
        ("2", "GND", "power_in", "GND"),
        ("3", "OUT", "power_out", out),
        ("4", "SW", "power_out", "SWN"),
    ]
    return part("U1", "Mine:LDO", pins, "LDO", "Package_SON:WSON-6", **more)


def test_a_rail_with_no_bare_pad_fails_and_a_switch_node_is_no_rail(tmp_path):
    load = part(
        "U2",
        "Mine:S",
        [("1", "V+", "power_in", "+1V8"), ("2", "GND", "power_in", "GND")]
        + [(str(i), "", "input", "") for i in range(3, 6)],
        "S",
        QFN,
    )
    line = header("J1", "VIN", "GND")
    fails, unjudged, _ = judged(tmp_path, ldo(), load, line)
    one(
        fails,
        "net +1V8 (U1 pin 3 (OUT)) has no place a probe reaches",
        "U1.3 at (21.00, 20.00) mm",
        "Connector:TestPoint on +1V8",
    )
    assert unjudged == []
    for more in (
        pad("TP1", "+1V8"),
        two("C1", "Device:C", "+1V8", "GND", "1u"),
        dict(load, ref="U3", footprint="Package_SO:SOIC-8"),
    ):
        assert judged(tmp_path, ldo(), load, line, more)[0] == []


def test_a_net_stated_to_be_probed_needs_a_place(tmp_path):
    board = (stm(), header("J1", *SWD), two("R1", "Device:R", "CLK", "X", "1k"))
    one(
        judged(tmp_path, *board, stated={"probe": ["CLK"]})[0],
        'net CLK, stated in pins.json under "debug-access"',
    )
    one(judged(tmp_path, *board, stated={"probe": ["NONE"]})[0], "the board has no net NONE")
    assert judged(tmp_path, *board, pad("TP1", "CLK"), stated={"probe": ["CLK"]})[0] == []


# ---------------------------------------------------------------- the files it reads


def test_values_are_read_as_written():
    assert [
        debugaccess.ohms(v) for v in ("27", "27R", "4k7", "0R", "1M", "330 1%", "100 ohm", "100n", "")
    ] == [27, 27, 4700, 0, 1e6, 330, 100, None, None]
    assert [debugaccess.farads(v) for v in ("100n", "2.2nF", "1n5", "10u 16V", "10k")] == [
        pytest.approx(1e-7),
        pytest.approx(2.2e-9),
        pytest.approx(1.5e-9),
        pytest.approx(1e-5),
        None,
    ]


def test_the_words_of_a_pins_name():
    assert debugaccess.words("PA13-JTMS_SWDIO") == ["PA13", "JTMS_SWDIO"]
    assert debugaccess.words("~{RESET}/PC6") == ["RESET", "PC6"]
    assert debugaccess.words("USB_D-") == ["USB_D-"]
    assert debugaccess.words("V_{CC}") == ["VCC"]
    assert debugaccess.words("JTAG_TMS(SWDIO)") == ["JTAG_TMS", "SWDIO"]


def test_a_part_on_a_sheet_below_is_read(tmp_path):
    project(tmp_path, stm(), header("J1", "+3V3", "GND"))
    (tmp_path / "b.kicad_sch").rename(tmp_path / "low.kicad_sch")
    (tmp_path / "b.kicad_sch").write_text(
        '(kicad_sch (version 20250114) (sheet (property "Sheetname" "a") '
        '(property "Sheetfile" "low.kicad_sch")))',
        encoding="utf-8",
    )
    fails, _, _ = debugaccess.check(tmp_path, tmp_path / "b.kicad_pcb", tmp_path / "b.kicad_sch")
    assert len(fails) == 3


def test_every_document_of_the_rules_is_in_the_index_and_every_pattern_compiles():
    rules = debugaccess.read_rules()
    for fam in rules["families"]:
        assert fam["names"] or fam["pins"], fam["id"]
        for way in fam["ways"]:
            assert way["document"] in rules["cite"] and way["where"]
            assert way.get("pins_from", way)["document"] in rules["cite"]
            for sig in way["signals"].values():
                debugaccess.re.compile(sig["pins"])
                assert sig.get("capacitor", way)["document"] in rules["cite"]
                assert sig.get("bare", way)["document"] in rules["cite"]
    assert all(s["document"] in rules["cite"] for s in rules["series"].values())


# ---------------------------------------------------------------- the fixture boards

EXPECT = {
    "pass-debug-access": (0, 0, 1, []),
    "fail-debug-way-in": (
        1,
        0,
        0,
        ["SWCLK, U1 pin 19 (PA14/PA15)", "it joins only R1.1, U1.19", "figure 12, page 24"],
    ),
    "fail-debug-load": (1, 0, 0, ["SWCLK", "loaded by the capacitor C2 (100n)", "none is allowed"]),
    "fail-debug-boot": (1, 0, 0, ["UART bootloader: boot, U1 pin 8 (IO9)", "it joins only R2.2, U1.8"]),
    "fail-debug-probe": (1, 0, 0, ["net +3V3 (U1 pin 1 (OUT)) has no place a probe reaches"]),
    "fail-debug-unstated": (0, 1, 0, ["not judged: U1 (STM8S003F3P6) looks programmable"]),
}


@pytest.mark.parametrize("name", EXPECT)
def test_a_fixture_board_is_judged_as_its_name_says(name):
    pcb = BOARDS / name / "debug.kicad_pcb"
    got = debugaccess.check(pcb.parent, pcb, pcb.with_suffix(".kicad_sch"))
    fails, unjudged, ways, says = EXPECT[name]
    assert tuple(map(len, got)) == (fails, unjudged, ways), got
    assert all(w in "\n".join(got[0] + got[1]) for w in says), got


@pytest.mark.skipif(
    not (kicadgen.SYMBOL_DIR / "MCU_ST_STM32G0.kicad_sym").is_file(),
    reason="KiCad's symbol libraries are not here",
)
@pytest.mark.parametrize("variant, name", list(zip(debug_board.VARIANTS, FOLDERS, strict=True)))
def test_a_fixture_board_is_what_its_design_writes(variant, name):
    """The part of the board this check reads; KiCad's own libraries write the rest (AGENTS.md, landmines).
    The 3 boards with a debug clock hold 2 ground planes, which KiCad fills and then saves in its own
    order, with each net by its number: the copper is compared as a set, each net by its name."""
    made = kicadgen.parse(debug_board.build(variant).board())
    held = kicadgen.parse((BOARDS / name / "debug.kicad_pcb").read_text(encoding="utf-8"))

    def named(root, item):
        """An item's net by its name, whichever way the file writes it: the name, or its number."""
        names = {n[1]: n[2] for n in kicadgen.children(root, "net") if len(n) > 2}
        net = kicadgen.child(item, "net")
        return names.get(net[1], net[-1]) if net else None

    def copper(root):
        tracks = [
            (*(tuple(kicadgen.child(s, end)[1:]) for end in ("start", "end")), kicadgen.child(s, "layer")[1])
            for s in kicadgen.children(root, "segment")
        ]
        vias = [tuple(kicadgen.child(v, "at")[1:]) for v in kicadgen.children(root, "via")]
        nets = [named(root, item) for head in ("segment", "via") for item in kicadgen.children(root, head)]
        return sorted(tracks), sorted(vias), sorted(nets)

    assert copper(held) == copper(made)
    assert len(kicadgen.children(held, "segment")) > 10

    def placed(root):
        return sorted(
            (
                f[1],
                str(kicadgen.child(f, "at")),
                sorted(str(named(root, p)) for p in kicadgen.children(f, "pad")),
            )
            for f in kicadgen.children(root, "footprint")
        )

    assert placed(held) == placed(made)


def test_the_command_alone_exits_by_its_verdict(capsys):
    assert debugaccess.main([str(BOARDS / "pass-debug-access" / "debug.kicad_pcb"), "--strict"]) == 0
    unstated = str(BOARDS / "fail-debug-unstated" / "debug.kicad_pcb")
    assert (debugaccess.main([unstated]), debugaccess.main([unstated, "--strict"])) == (0, 1)
    assert debugaccess.main([str(BOARDS / "none.kicad_pcb")]) == 2
    assert "0 fail, 1 not judged, 0 with a way in" in capsys.readouterr().out


@pytest.mark.engine
@pytest.mark.skipif(shutil.which("kicad-cli") is None, reason="kicad-cli is not installed")
@pytest.mark.parametrize("name", EXPECT)
def test_the_drc_gate_holds_the_check(name, tmp_path):
    """KiCad finds nothing on any of the 6 boards, and this check fails the 4 it should. On 3 of them
    (way-in, boot, probe) the decoupling check also finds the board's capacitor far or missing:
    tests/test_pins_group.py holds those lines."""
    proc = subprocess.run(
        [
            sys.executable,
            str(ROOT / "tools" / "workcenter"),
            "drc",
            str(BOARDS / name),
            "--strict",
            "--out",
            str(tmp_path),
        ],
        capture_output=True,
        text=True,
        check=False,
    )
    fails, unjudged, ways, says = EXPECT[name]
    # With --strict the board that holds is left with 1 line, of the check footprint-drawing: its folder
    # names no part number for U1, and Via holds no package drawing of a TSSOP-20 (tests/boards/README.md).
    assert proc.returncode == 1, proc.stdout + proc.stderr
    lines = [line.strip() for line in proc.stdout.splitlines() if line.startswith("       - ")]
    if name.startswith("pass-"):
        assert lines == [
            "- footprint-drawing: not judged: U1: no part number: write its row in parts.csv "
            "(Value, Footprint, MPN)"
        ], proc.stdout
    assert "0 errors, 0 warnings (0 unconnected, 0 parity)" in proc.stdout
    if fails or unjudged:
        assert f"debug-access: {fails} fail, {unjudged} not judged" in proc.stdout
    else:  # a board that holds adds nothing to the gate's line
        assert "debug-access" not in proc.stdout
    assert all(w in proc.stdout for w in says), proc.stdout
