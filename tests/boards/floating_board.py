"""The board of the floating-inputs fixtures: 4 inputs, each with 1 of the drivers that can let go.

`build(...)` returns the design; each folder's design.py names its case, and `tests/boards/README.md` says
what the ERC gate makes of it. Schematic only: the check reads the netlist.

    Q1   a load's transistor, its gate behind U2's port pin through R1: R2 to GND holds it in reset
    U3   a Schmitt buffer on +3V3, its input on J2, a cable that may be unplugged: R3 to +3V3 holds it
    U5   a buffer on +3V3, its input driven by U6 on +3V3_SW, a rail U4 makes while U2 asks: R4 holds it
    U4   that rail's regulator, its EN on a port pin of U2: R5 to GND holds it off

SN74LVC1G17's inputs have no pull of their own (SCES351Y, page 5: held at VCC or GND), which each folder's
floating-inputs.json states.
"""

from __future__ import annotations

import uuid

# `workcenter design` puts Via's tools/ on the import path before it loads a design file.
import kicadgen

CITES = {"ti-sces351": "page 5: every unused input is held at VCC or GND"}
HEADER_2 = "Connector_PinHeader_2.54mm:PinHeader_1x02_P2.54mm_Vertical"
SOT_23 = "Package_TO_SOT_SMD:SOT-23"
SOT_23_5 = "Package_TO_SOT_SMD:SOT-23-5"
MCU = "Package_DFN_QFN:QFN-28_4x4mm_P0.5mm"
R_0603 = "Resistor_SMD:R_0603_1608Metric"
C_0603 = "Capacitor_SMD:C_0603_1608Metric"


def build(
    gate_pull: str | None = "100k", line_pull: str | None = "10k", off_pull: str | None = "10k"
) -> kicadgen.Design:
    """The board with the value of the resistor that holds the gate, the cable's line and the input whose
    driver is switched off; None leaves the resistor out."""
    d = kicadgen.Design(
        name="inputs",
        namespace=uuid.UUID("b1f0c3d2-7a64-4c19-9e35-2d8f60a4c7e1"),
        outline=(100.0, 100.0, 150.0, 140.0),
        sheet="A3",
    )
    d.power_nets = {"+5V": "+5V", "+3V3": "+3V3", "GND": "GND"}
    d.flagged_nets = ["+5V", "GND"]

    def add(ref, lib, value, footprint, x, y, nets):
        d.add(ref, lib, value, footprint, sch_at=(x, y), pcb_at=(105.0 + x / 10, 105.0 + y / 10), nets=nets)

    def resistor(ref, value, x, y, a, b):
        if value:
            add(ref, "Device:R", value, R_0603, x, y, {"1": a, "2": b})

    header = "Connector_Generic:Conn_01x02"
    ldo = "Regulator_Linear:TLV75533PDBV"
    add("J1", header, "5V IN", HEADER_2, 25.4, 50.8, {"1": "+5V", "2": "GND"})
    add("U1", ldo, "TLV75533", SOT_23_5, 76.2, 50.8, {"1": "+5V", "2": "GND", "3": "+5V", "5": "+3V3"})
    add("C1", "Device:C", "1u", C_0603, 50.8, 63.5, {"1": "+5V", "2": "GND"})
    add("C2", "Device:C", "1u", C_0603, 101.6, 63.5, {"1": "+3V3", "2": "GND"})

    # Port pins of U2: PB4 the gate, PB5 the switched rail. NRST has its own pull-up on the board.
    nets = {"3": "+3V3", "4": "GND", "5": "NRST", "24": "HEAT", "25": "SW_EN"}
    add("U2", "MCU_ST_STM32G0:STM32G031G8Ux", "STM32G031G8U6", MCU, 177.8, 88.9, nets)
    resistor("R6", "10k", 139.7, 63.5, "+3V3", "NRST")
    resistor("R1", "100", 254.0, 63.5, "HEAT", "GATE")
    resistor("R2", gate_pull, 266.7, 88.9, "GATE", "GND")
    add("Q1", "Transistor_FET:2N7002", "2N7002", SOT_23, 292.1, 76.2, {"1": "GATE", "2": "GND", "3": "LOAD"})
    add("J3", header, "LOAD", HEADER_2, 330.2, 50.8, {"1": "+5V", "2": "LOAD"})

    buffer = "74xGxx:74LVC1G17"
    add("J2", header, "SENSE", HEADER_2, 25.4, 165.1, {"1": "SENSE", "2": "GND"})
    resistor("R3", line_pull, 50.8, 152.4, "+3V3", "SENSE")
    add("U3", buffer, "SN74LVC1G17", SOT_23_5, 76.2, 165.1,
        {"2": "SENSE", "3": "GND", "4": "SENSED", "5": "+3V3"})  # fmt: skip
    resistor("R7", "1k", 101.6, 152.4, "SENSED", "TRIP")
    add("U6", buffer, "SN74LVC1G17", SOT_23_5, 139.7, 165.1,
        {"2": "TRIP", "3": "GND", "4": "FAR", "5": "+3V3_SW"})  # fmt: skip
    resistor("R4", off_pull, 165.1, 190.5, "FAR", "GND")
    add("U5", buffer, "SN74LVC1G17", SOT_23_5, 190.5, 165.1,
        {"2": "FAR", "3": "GND", "4": "OUT", "5": "+3V3"})  # fmt: skip
    add("J4", header, "OUT", HEADER_2, 228.6, 165.1, {"1": "OUT", "2": "GND"})

    add("U4", ldo, "TLV75533", SOT_23_5, 292.1, 165.1,
        {"1": "+5V", "2": "GND", "3": "SW_EN", "5": "+3V3_SW"})  # fmt: skip
    resistor("R5", "100k", 266.7, 190.5, "SW_EN", "GND")
    add("C3", "Device:C", "1u", C_0603, 317.5, 177.8, {"1": "+3V3_SW", "2": "GND"})
    return d
