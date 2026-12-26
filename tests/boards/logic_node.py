"""The board of the logic-levels fixtures: buffers on 3 supplies, each one's output into the next's input.

`build(fault)` returns the design with no fault, or with 1 planted. Each fixture's `design.py` names its
own, and `tests/boards/README.md` says what each makes the ERC gate print.

    ""          every level holds: 3.3 V into a 5 V part with TTL inputs, a 1.8 V part's open drain with
                its pull-up to 3.3 V, 33 ohm in series on the way
    supply      U1 stands on +1V8: its high is 1.8 V at the most, and U2 at 3.3 V reads one from 2.08 V
    five        U5 at 5 V is a part with CMOS inputs, which read a high from 3.5 V: U2 gives 3.3 V
    pull-up     R2 is left out: nothing pulls the open-drain line up
    pull-rail   R2 goes to +1V8: the line's high is 1.8 V
    divider     R1 is 10k and R3, 2.2k, pulls U2's input up: U1's low is 2.7 V there
    unknown     U4 at 3.3 V is a part no levels are known of, and the 1.8 V part's pull-up goes to +1V8

The boards are not routed and not built: the ERC gate reads the schematic.
"""

from __future__ import annotations

import uuid

# `workcenter design` puts Via's tools/ on the import path before it loads a design file.
import kicadgen

FAULTS = ("", "supply", "five", "pull-up", "pull-rail", "divider", "unknown")

HEADER_4 = "Connector_PinHeader_2.54mm:PinHeader_1x04_P2.54mm_Vertical"
SOT_23_5 = "Package_TO_SOT_SMD:SOT-23-5"
R_0603 = "Resistor_SMD:R_0603_1608Metric"


def build(fault: str = "") -> kicadgen.Design:
    if fault not in FAULTS:
        raise ValueError(f"{fault!r} is no fault of this board: {', '.join(FAULTS[1:])}")
    d = kicadgen.Design(
        name="logic",
        namespace=uuid.UUID("5a0f2b7c-3d4e-4f6a-8b91-7c2d3e4f5a6b"),
        outline=(100.0, 100.0, 140.0, 130.0),
        sheet="A4",
    )
    d.power_nets = {"+5V": "+5V", "+3V3": "+3V3", "+1V8": "+1V8", "GND": "GND"}
    d.flagged_nets = ["+5V", "+3V3", "+1V8", "GND"]  # they arrive on J1
    d.defined_nets = {"IN": "the source on J2 pin 1 drives it", "WAKE": "the source on J2 pin 2 drives it"}
    d.defined_nets["SIG_B"] = "U1 drives it through R1"

    d.add("J1", "Connector_Generic:Conn_01x04", "SUPPLIES", HEADER_4, sch_at=(38.1, 50.8),
          pcb_at=(104.0, 104.0), nets={"1": "+5V", "2": "+3V3", "3": "+1V8", "4": "GND"})  # fmt: skip
    d.add("J2", "Connector_Generic:Conn_01x04", "SIGNALS", HEADER_4, sch_at=(38.1, 101.6),
          pcb_at=(104.0, 117.0), nets={"1": "IN", "2": "WAKE", "3": "OUT5", "4": "OUT3"})  # fmt: skip

    # Each input that comes from J2 has a pull-down: with nothing plugged in it still has a level
    # (tools/floating_inputs.py).
    for ref, net, y in (("R8", "IN", 63.5), ("R9", "WAKE", 114.3)):
        d.add(ref, "Device:R", "100k", R_0603, sch_at=(63.5, y), pcb_at=(108.0, 96.0 + y / 6.35),
              nets={"1": net, "2": "GND"})  # fmt: skip

    def buffer(ref: str, symbol: str, value: str, at: tuple, on: tuple, a: str, y: str, rail: str) -> None:
        d.add(ref, f"74xGxx:{symbol}", value, SOT_23_5, sch_at=at, pcb_at=on,
              nets={"2": a, "3": "GND", "4": y, "5": rail})  # fmt: skip

    buffer("U1", "74LVC1G17", "SN74LVC1G17", (88.9, 50.8), (112.0, 104.0), "IN", "SIG_A",
           "+1V8" if fault == "supply" else "+3V3")  # fmt: skip
    d.add("R1", "Device:R", "10k" if fault == "divider" else "33", R_0603, sch_at=(114.3, 50.8),
          pcb_at=(118.0, 104.0), nets={"1": "SIG_A", "2": "SIG_B"})  # fmt: skip
    if fault == "divider":
        d.add("R3", "Device:R", "2k2", R_0603, sch_at=(127.0, 38.1), pcb_at=(121.0, 101.5),
              nets={"1": "+3V3", "2": "SIG_B"})  # fmt: skip
    buffer("U2", "74LVC1G17", "SN74LVC1G17", (152.4, 50.8), (124.0, 104.0), "SIG_B", "SIG_C", "+3V3")

    # 3.3 V into a part at 5 V: TTL inputs read a high from 2 V, CMOS inputs from 3.5 V
    if fault == "five":
        buffer("U5", "74LVC1G07", "SN74LVC1G07", (203.2, 50.8), (132.0, 104.0), "SIG_C", "OUT5", "+5V")
        d.add("R4", "Device:R", "10k", R_0603, sch_at=(228.6, 38.1), pcb_at=(136.0, 104.0),
              nets={"1": "+5V", "2": "OUT5"})  # fmt: skip
    else:
        d.add("U5", "74xGxx:74AHCT1G125", "SN74AHCT1G125", SOT_23_5, sch_at=(203.2, 50.8),
              pcb_at=(132.0, 104.0),
              nets={"1": "GND", "2": "SIG_C", "3": "GND", "4": "OUT5", "5": "+5V"})  # fmt: skip

    # an open drain on 1.8 V into a part at 3.3 V: the pull-up's rail is the line's high
    buffer("U3", "74LVC1G07", "SN74LVC1G07", (88.9, 101.6), (112.0, 117.0), "WAKE", "WAKE_N", "+1V8")
    if fault != "pull-up":
        d.add("R2", "Device:R", "10k", R_0603, sch_at=(114.3, 88.9), pcb_at=(118.0, 117.0),
              nets={"1": "+1V8" if fault in ("pull-rail", "unknown") else "+3V3", "2": "WAKE_N"})  # fmt: skip
    if fault == "unknown":
        buffer("U4", "74LVC1G17", "MADE-UP-BUFFER", (152.4, 101.6), (124.0, 117.0), "WAKE_N", "OUT3", "+3V3")
    else:
        buffer("U4", "74LVC1G17", "SN74LVC1G17", (152.4, 101.6), (124.0, 117.0), "WAKE_N", "OUT3", "+3V3")
    return d
