"""The board of the battery-safety fixtures: 1 lithium cell on a keyed connector, a charger, a protector.

    J1  the cell, a JST PH connector: + (CELL+), its NTC, - (CELL-)
    J2  5 V in; J3 the load
    U1  a BQ21040 charger, 0.27 A at the most
    U2  a BQ29700 protector with Q1 (discharge) and Q2 (charge)

`build(fault)` plants 1 fault; each fixture's design.py names its own, and `tests/boards/README.md` says
what line it makes ERC print. The boards are not routed: battery-safety reads the schematic.

    ""             every rule holds, with the cell's limits and the use of J3 in battery.json
    unprotected    U2, Q1 and Q2 are left out: CELL- is GND
    bypass         R9, 0 ohm, joins CELL- to GND round the 2 transistors
    swapped        Q1 stands with source and drain changed over
    firmware       U3's output reaches Q1's gate through R9, 100 ohm
    reverse        J1 is a pin header
    backfeed       D1 leads from +5V to CELL+
    overcharge     RISET is 1k: 0.59 A into a cell that takes 0.5 A
    temperature    TS holds a fixed 10k, and the cell's maker asks for a temperature sense
    short          an ER14505 primary cell on J1 feeds J3 with no fuse, and nothing else is on the board
    primary        J1 is a CR2032 holder: the charger charges a primary cell
"""

from __future__ import annotations

import uuid

# `workcenter design` puts Via's tools/ on the import path before it loads a design file.
import kicadgen

FAULTS = (
    "",
    "unprotected",
    "bypass",
    "swapped",
    "firmware",
    "reverse",
    "backfeed",
    "overcharge",
    "temperature",
    "primary",
    "short",
)
HEADER_2 = "Connector_PinHeader_2.54mm:PinHeader_1x02_P2.54mm_Vertical"
HEADER_3 = "Connector_PinHeader_2.54mm:PinHeader_1x03_P2.54mm_Vertical"
KEYED = "Connector_JST:JST_PH_B3B-PH-K_1x03_P2.00mm_Vertical"
R_0603 = "Resistor_SMD:R_0603_1608Metric"
C_0603 = "Capacitor_SMD:C_0603_1608Metric"
FET = "Package_SON:Texas_DQK"


def build(fault: str = "") -> kicadgen.Design:
    if fault not in FAULTS:
        raise ValueError(f"{fault!r} is no fault of this board: {', '.join(FAULTS[1:])}")
    d = kicadgen.Design(
        name="cell",
        namespace=uuid.uuid5(uuid.UUID("6f0a2f0e-5d0b-4c55-9f0e-3f3f1a0c7d21"), fault or "pass"),
        outline=(100.0, 100.0, 150.0, 140.0),
        sheet="A3",
    )
    low = "GND" if fault in ("unprotected", "short") else "CELL-"
    if fault not in ("primary", "temperature", "short"):
        d.defined_nets = {"NTC": "the pack's thermistor on J1 pin 2, to the cell's minus"}
    d.power_nets = {"+5V": "+5V", "GND": "GND", "CELL+": "+BATT"}
    d.flagged_nets = ["+5V", "GND"]
    if fault == "short":
        d.power_nets.pop("+5V")
        d.flagged_nets = ["CELL+", "GND"]
    if low == "CELL-":
        d.power_nets["CELL-"] = "-BATT"
        d.flagged_nets.append("CELL-")

    def two(ref, symbol, value, footprint, a, b, x, y):
        d.add(
            ref,
            symbol,
            value,
            footprint,
            sch_at=(x, y),
            pcb_at=(100 + x / 8, 100 + y / 8),
            nets={"1": a, "2": b},
        )

    if fault == "primary":
        two(
            "BT1",
            "Device:Battery_Cell",
            "CR2032",
            "Battery:BatteryHolder_Keystone_3034_1x20mm",
            "CELL+",
            low,
            30.48,
            63.5,
        )
    elif fault in ("short", "temperature"):
        two(
            "J1",
            "Connector_Generic:Conn_01x02",
            "ER14505" if fault == "short" else "LIPO CELL",
            "Connector_JST:JST_PH_B2B-PH-K_1x02_P2.00mm_Vertical",
            "CELL+",
            low,
            30.48,
            63.5,
        )
    else:
        d.add(
            "J1",
            "Connector_Generic:Conn_01x03",
            "LIPO CELL",
            HEADER_3 if fault == "reverse" else KEYED,
            sch_at=(30.48, 63.5),
            pcb_at=(104.0, 108.0),
            nets={"1": "CELL+", "2": "NTC", "3": low},
        )
    if fault != "short":
        two("J2", "Connector_Generic:Conn_01x02", "5V IN", HEADER_2, "+5V", "GND", 30.48, 101.6)
    two("J3", "Connector_Generic:Conn_01x02", "LOAD", HEADER_2, "CELL+", "GND", 30.48, 139.7)
    if fault == "short":
        return d
    fixed = fault in ("temperature", "primary")
    d.add(
        "U1",
        "Battery_Management:BQ21040DBV",
        "BQ21040",
        "Package_TO_SOT_SMD:SOT-23-6",
        sch_at=(101.6, 63.5),
        pcb_at=(114.0, 108.0),
        nets={"1": "TS" if fixed else "NTC", "2": "CELL+", "4": "ISET", "5": "GND", "6": "+5V"},
    )
    if fixed:
        two("R3", "Device:R", "10k", R_0603, "TS", "GND", 101.6, 101.6)
    two("R1", "Device:R", "1k" if fault == "overcharge" else "2.2k", R_0603, "ISET", "GND", 127.0, 101.6)
    two("C1", "Device:C", "1u", C_0603, "+5V", "GND", 152.4, 101.6)
    two("C2", "Device:C", "1u", C_0603, "CELL+", "GND", 177.8, 101.6)
    if fault == "backfeed":
        # pin 1 is the cathode of Device:D_Schottky
        two("D1", "Device:D_Schottky", "MSS1P3L", "Diode_SMD:D_SOD-123", "CELL+", "+5V", 203.2, 101.6)
    if fault != "unprotected":
        d.add(
            "U2",
            "Battery_Management:BQ297xy",
            "BQ29700",
            "Package_SON:WSON-6_1.5x1.5mm_P0.5mm",
            sch_at=(203.2, 63.5),
            pcb_at=(130.0, 108.0),
            nets={"2": "COUT", "3": "DOUT", "4": "CELL-", "5": "PBAT", "6": "PSNS"},
        )
        two("R4", "Device:R", "330", R_0603, "CELL+", "PBAT", 203.2, 139.7)
        two("R5", "Device:R", "2.2k", R_0603, "PSNS", "GND", 228.6, 139.7)
        two("C3", "Device:C", "100n", C_0603, "PBAT", "CELL-", 254.0, 139.7)
        for ref, gate, source, x in (("Q1", "DOUT", "CELL-", 254.0), ("Q2", "COUT", "GND", 304.8)):
            drain = "MID"
            if ref == "Q1" and fault == "swapped":
                source, drain = "MID", "CELL-"
            d.add(
                ref,
                "Transistor_FET:CSD17313Q2",
                "CSD17313Q2",
                FET,
                sch_at=(x, 63.5),
                pcb_at=(100 + x / 8, 118.0),
                nets={"3": gate, "4": source, "7": source, **dict.fromkeys("12568", drain)},
            )
        if fault == "bypass":
            two("R9", "Device:R", "0", R_0603, "CELL-", "GND", 279.4, 139.7)
        if fault == "firmware":
            d.add(
                "U3",
                "74xGxx:74LVC1G17",
                "SN74LVC1G17",
                "Package_TO_SOT_SMD:SOT-23-5",
                sch_at=(304.8, 139.7),
                pcb_at=(140.0, 130.0),
                nets={"2": "+5V", "3": "GND", "4": "HOLD", "5": "+5V"},
            )
            two("R9", "Device:R", "100", R_0603, "HOLD", "DOUT", 279.4, 139.7)
    return d
