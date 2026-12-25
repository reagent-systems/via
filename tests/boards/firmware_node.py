"""The board of the firmware-pins fixtures: an STM32G030F6P with an LED, a buffered button, a divider on an
ADC input, a UART on a header and its debug port. The drawn board has 4 layers, a faulted one 2.

`build(fault)` returns the design with no fault, or with 1 planted in the schematic; the other faults are
in the fixture's own firmware/ (tests/boards/README.md). The pins, by table 12 of ST's DS12991 Rev 6
(pages 31 to 34), and the functions, by its tables 13 and 14 (pages 35 and 36):

    pin 1   PB7  UART1_RX  USART1_RX on AF0      pin 13  PA6  BTN      from U2's output
    pin 8   PA1  VSENSE    ADC_IN1               pin 18  PA13 SWDIO    the debug port at reset
    pin 12  PA5  LED                             pin 19  PA14 SWCLK    the debug port at reset
    pin 20  PB6  UART1_TX  USART1_TX on AF0

    ""         as above
    function   VSENSE on pin 3, PC15, which has no ADC input; the firmware says PC15 too
"""

from __future__ import annotations

import json
import uuid

# `workcenter design` puts Via's tools/ on the import path before it loads a design file.
import kicadgen

CITES = {"st-ds12991": "table 11, page 30; table 12, pages 31 to 34; tables 13 and 14, pages 35 and 36"}
FAULTS = ("", "function")
C_0603 = "Capacitor_SMD:C_0603_1608Metric"
R_0603 = "Resistor_SMD:R_0603_1608Metric"
HEADER = "Connector_PinHeader_2.54mm:PinHeader_1x{:02}_P2.54mm_Vertical"


def build(fault: str = "") -> kicadgen.Design:
    if fault not in FAULTS:
        raise ValueError(f"{fault!r} is no fault of this board: {', '.join(FAULTS[1:])}")
    d = kicadgen.Design(
        name="fwnode",
        namespace=uuid.UUID("5b1f0c3e-7d24-4a86-9e15-c2a4f8d36b70"),
        outline=(100.0, 100.0, 140.0, 126.0),
        place_designators=True,
        # The drawn board has 2 inner layers, each a whole ground plane: the debug clock leaves U1 under
        # the pads of its own row, where no pour of an outer face is whole. A faulted board has no copper.
        copper_layers=2 if fault else 4,
        plane_layers=() if fault else ("In1.Cu", "In2.Cu"),
    )
    d.power_nets = {"+3V3": "+3V3", "GND": "GND"}
    d.flagged_nets = ["+3V3", "GND"]
    d.defined_nets["NRST"] = "the reset pin's embedded weak pull-up (DS12991 Rev 6, table 11, page 30)"
    sense = "3" if fault == "function" else "8"
    d.add("U1", "MCU_ST_STM32G0:STM32G030F6Px", "STM32G030F6P6", "Package_SO:TSSOP-20_4.4x6.5mm_P0.65mm",
          sch_at=(101.6, 101.6), pcb_at=(119.0, 112.0),
          nets={"1": "UART1_RX", sense: "VSENSE", "4": "+3V3", "5": "GND", "6": "NRST", "12": "LED",
                "13": "BTN", "18": "SWDIO", "19": "SWCLK", "20": "UART1_TX"})  # fmt: skip
    d.add("U2", "74xGxx:74LVC1G17", "SN74LVC1G17DBV", "Package_TO_SOT_SMD:SOT-23-5",
          sch_at=(177.8, 50.8), pcb_at=(128.0, 118.0),
          nets={"2": "BTN_IN", "3": "GND", "4": "BTN", "5": "+3V3"})  # fmt: skip
    d.add("J1", "Connector_Generic:Conn_01x02", "3V3 IN", HEADER.format(2),
          sch_at=(25.4, 38.1), pcb_at=(103.0, 104.0), nets={"1": "+3V3", "2": "GND"})  # fmt: skip
    d.add("J2", "Connector_Generic:Conn_01x05", "IO", HEADER.format(5), sch_at=(228.6, 101.6),
          pcb_at=(137.0, 107.5),
          nets={"1": "UART1_TX", "2": "UART1_RX", "3": "VIN", "4": "BTN_IN", "5": "GND"})  # fmt: skip
    d.add("J3", "Connector_Generic:Conn_01x05", "SWD", HEADER.format(5), sch_at=(228.6, 139.7),
          pcb_at=(103.0, 112.0),
          nets={"1": "+3V3", "2": "SWDIO", "3": "SWCLK", "4": "NRST", "5": "GND"})  # fmt: skip
    for ref, value, footprint, x, at, nets in (
        ("C1", "4.7u", C_0603, 50.8, (111.0, 109.0), ("+3V3", "GND")),
        ("C2", "100n", C_0603, 63.5, (111.0, 112.0), ("+3V3", "GND")),
        ("C3", "100n", C_0603, 76.2, (111.0, 115.0), ("NRST", "GND")),
        ("C4", "100n", C_0603, 88.9, (128.0, 122.0), ("+3V3", "GND")),
    ):
        d.add(ref, "Device:C", value, footprint, sch_at=(x, 38.1), pcb_at=at,
              nets={"1": nets[0], "2": nets[1]})  # fmt: skip
    for ref, value, x, at, nets in (
        ("R1", "1k", 101.6, (114.0, 121.0), ("LED", "LED_A")),
        ("R2", "100k", 114.3, (122.0, 103.0), ("VIN", "VSENSE")),
        ("R3", "33k", 127.0, (116.0, 103.0), ("VSENSE", "GND")),
        ("R4", "100k", 139.7, (133.0, 122.0), ("BTN_IN", "GND")),
    ):
        d.add(ref, "Device:R", value, R_0603, sch_at=(x, 38.1), pcb_at=at,
              nets={"1": nets[0], "2": nets[1]})  # fmt: skip
    d.add("D1", "Device:LED", "green", "LED_SMD:LED_0603_1608Metric", sch_at=(152.4, 38.1),
          pcb_at=(119.0, 121.0), nets={"1": "GND", "2": "LED_A"})  # fmt: skip
    if not fault:
        draw(d)
        # mechanical.json: who places the surface-mount parts, which the DRC gate asks (tools/fiducials.py).
        why = "a fixture of the gates: nobody builds it"
        by_hand = {"fiducials-tooling": {"assembler": "by hand", "why": why}}
        d.files["mechanical.json"] = json.dumps(by_hand, indent=2) + "\n"
    return d


def draw(d: kicadgen.Design) -> None:
    """The board's copper: every track drawn, none routed; GND poured on both faces and on both inner
    layers, which carry nothing else."""
    # Thermal relief: the DRC gate fails a plated pin and 1 end of a chip part joined solid to a pour
    # (solderability, tools/solderability.py).
    d.zone("GND", layers=("F.Cu", "In1.Cu", "In2.Cu", "B.Cu"), thermal_gap=0.15, thermal_bridge=0.25)
    d.track("GND", [(126.8625, 118.95), (125.4, 118.95)], "F.Cu")
    d.via("GND", 125.4, 118.95)
    d.track("GND", [(116.1375, 111.675), (118.6, 111.675)], "F.Cu")
    d.via("GND", 118.6, 111.675)
    d.track("GND", [(111.775, 115.0), (113.0, 115.0)], "F.Cu")
    d.via("GND", 113.0, 115.0)
    d.track(
        "LED", [(121.8625, 114.275), (120.5, 114.3), (120.3, 114.5), (119.7, 114.5), (113.175, 121.0)], "F.Cu"
    )
    d.track(
        "+3V3",
        [
            (127.225, 122.0),
            (127.225, 121.175),
            (127.8, 120.6),
            (127.8, 119.7),
            (127.9, 119.6),
            (127.9, 118.2),
            (129.1375, 117.05),
        ],
        "F.Cu",
    )
    d.track("+3V3", [(128.8, 117.3), (127.8, 116.3), (127.2, 116.3), (123.2, 112.3)], "F.Cu")
    d.via("+3V3", 123.2, 112.3)
    d.track("+3V3", [(123.2, 112.3), (120.5, 112.3)], "B.Cu")
    d.via("+3V3", 120.5, 112.3)
    d.track("+3V3", [(120.5, 112.3), (119.2, 111.0), (116.1375, 111.025)], "F.Cu")
    d.track(
        "+3V3",
        [(116.1375, 111.025), (111.1, 111.0), (110.9, 111.2), (110.9, 111.3), (110.225, 112.0)],
        "F.Cu",
    )
    d.track(
        "+3V3", [(111.1, 111.0), (111.1, 110.2), (110.5, 109.6), (110.5, 109.3), (110.225, 109.0)], "F.Cu"
    )
    d.track("+3V3", [(110.225, 112.0), (103.0, 112.0)], "F.Cu")
    d.track("+3V3", [(104.3, 112.0), (104.3, 105.3), (103.0, 104.0)], "F.Cu")
    d.track(
        "LED_A",
        [
            (114.825, 121.0),
            (115.6, 121.0),
            (116.2, 120.4),
            (117.2, 120.4),
            (117.5, 120.1),
            (119.0, 120.1),
            (119.1, 120.2),
            (119.1, 120.3),
            (119.7875, 121.0),
        ],
        "F.Cu",
    )
    # U2's 2 vias stand beside its pads, not in them: an open via in a pad drains its solder (solderability).
    d.track("BTN", [(129.1375, 118.95), (130.4, 118.95)], "F.Cu")
    d.via("BTN", 130.4, 118.95)
    d.track("BTN", [(130.4, 118.95), (128.55, 118.95), (125.8, 116.2)], "B.Cu")
    d.via("BTN", 125.8, 116.2)
    d.track(
        "BTN", [(125.8, 116.2), (125.4, 116.2), (122.9, 113.7), (122.0, 113.7), (121.8625, 113.625)], "F.Cu"
    )
    d.track("UART1_TX", [(121.8625, 109.075), (135.4, 109.1), (137.0, 107.5)], "F.Cu")
    d.track("BTN_IN", [(126.8625, 118.0), (125.6, 118.0)], "F.Cu")
    d.via("BTN_IN", 125.6, 118.0)
    d.track(
        "BTN_IN", [(125.6, 118.0), (126.5, 118.0), (128.0, 119.5), (128.3, 119.5), (128.6, 119.8)], "B.Cu"
    )
    d.via("BTN_IN", 128.6, 119.8)
    d.track("BTN_IN", [(128.6, 119.8), (130.0, 119.8), (132.175, 122.0)], "F.Cu")
    d.track("BTN_IN", [(132.175, 122.0), (132.175, 119.945), (137.0, 115.12)], "F.Cu")
    d.track("VSENSE", [(115.175, 103.0), (116.1, 102.1), (121.9, 102.1), (122.825, 103.0)], "F.Cu")
    d.track(
        "VSENSE",
        [
            (115.175, 103.0),
            (115.175, 104.425),
            (115.0, 104.6),
            (115.0, 106.1),
            (114.9, 106.2),
            (114.9, 110.2),
            (114.8, 110.3),
        ],
        "F.Cu",
    )
    d.via("VSENSE", 114.8, 110.3)
    d.track("VSENSE", [(114.8, 110.3), (114.8, 111.7)], "B.Cu")
    d.via("VSENSE", 114.8, 111.7)
    d.track("VSENSE", [(114.8, 111.7), (114.8, 113.3), (115.1, 113.6), (116.1375, 113.625)], "F.Cu")
    d.track("VIN", [(137.0, 112.58), (132.8, 108.4)], "B.Cu")
    d.via("VIN", 132.8, 108.4)
    d.track("VIN", [(132.8, 108.4), (126.6, 108.4), (121.175, 103.0)], "F.Cu")
    d.track("SWDIO", [(121.8625, 110.375), (117.6, 110.4), (117.5, 110.3)], "F.Cu")
    d.via("SWDIO", 117.5, 110.3)
    d.track(
        "SWDIO",
        [(117.5, 110.3), (115.4, 112.4), (114.6, 112.4), (112.8, 114.2), (103.3, 114.2), (103.0, 114.54)],
        "B.Cu",
    )
    d.track("SWCLK", [(121.8625, 109.725), (119.4, 109.7)], "F.Cu")
    d.via("SWCLK", 119.4, 109.7)
    d.track(
        "SWCLK",
        [
            (119.4, 109.7),
            (118.1, 111.0),
            (118.0, 111.0),
            (117.9, 111.1),
            (117.9, 111.3),
            (113.8, 115.4),
            (113.8, 115.5),
            (113.6, 115.7),
            (104.4, 115.7),
            (103.0, 117.08),
        ],
        "B.Cu",
    )
    d.track("UART1_RX", [(116.1375, 109.075), (118.7, 109.1), (118.8, 109.0), (120.5, 109.0)], "F.Cu")
    d.via("UART1_RX", 120.5, 109.0)
    d.track("UART1_RX", [(120.5, 109.0), (120.8, 109.3), (122.7, 109.3), (123.2, 109.8)], "B.Cu")
    d.via("UART1_RX", 123.2, 109.8)
    d.track("UART1_RX", [(123.2, 109.8), (136.8, 109.8), (137.0, 110.04)], "F.Cu")
    d.track(
        "NRST",
        [
            (116.1375, 112.325),
            (117.1, 112.3),
            (117.3, 112.5),
            (117.3, 115.4),
            (117.2, 115.5),
            (113.8, 115.5),
            (113.6, 115.7),
            (112.7, 115.7),
            (112.5, 115.9),
            (111.0, 115.9),
            (110.9, 115.8),
            (110.9, 115.7),
            (110.225, 115.0),
        ],
        "F.Cu",
    )
    d.track(
        "NRST",
        [
            (110.225, 115.0),
            (109.9, 115.0),
            (108.9, 116.0),
            (107.5, 116.0),
            (107.4, 116.1),
            (106.5, 116.1),
            (103.0, 119.62),
        ],
        "F.Cu",
    )
