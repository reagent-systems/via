"""The board of the polarity fixtures: 1 part of each sort whose way round matters, with or without a fault.

`build(fault)` returns the design with no fault, or with 1 planted in 1 footprint, on a board 30 x 20 mm:

    ""         U1 (SO-8), D1 (a 0603 LED), C1 (a tantalum), J1 (a 1x3 header), Q1 (a SOT-23, which goes in
               1 way only) and R1, each with the KiCad library's footprint
    missing    U1's footprint has no mark of pin 1
    hidden     U1's only mark is a dot under its body
    wrong-pin  D1's silkscreen is closed at pad 2, the anode of KiCad's Device:LED
    zero       U1's footprint is drawn with pin 1 upper right at rotation 0
    levels     U1's footprint is drawn with pin 1 lower left at rotation 0; Q1's has it upper left

The faulty footprints are in tests/boards/library/polarity.pretty. No pin is on a net: the fixtures are for
the marks alone. `workcenter design tests/boards/<fixture>/design.py` writes the KiCad files.
"""

from __future__ import annotations

import uuid
from pathlib import Path

# `workcenter design` puts Via's tools/ on the import path before it loads a design file.
import kicadgen

LIBRARY = Path(__file__).resolve().parent / "library" / "polarity.pretty"
SO_8 = "Package_SO:SOIC-8_3.9x4.9mm_P1.27mm"
LED = "LED_SMD:LED_0603_1608Metric"
FAULTS = {
    "": {},
    "missing": {"U1": "Polarity:SO8_NoMark"},
    "hidden": {"U1": "Polarity:SO8_DotUnder"},
    "wrong-pin": {"D1": "Polarity:LED_0603_BarAtTwo"},
    "zero": {"U1": "Polarity:SO8_PinOneRight"},
    "levels": {"U1": "Polarity:SO8_PinOneBelow"},
}


def build(fault: str = "") -> kicadgen.Design:
    if fault not in FAULTS:
        raise ValueError(f"{fault!r} is no fault of this board: {', '.join(k for k in FAULTS if k)}")
    planted = FAULTS[fault]
    d = kicadgen.Design(
        name="polarity",
        namespace=uuid.UUID("b1c7a2de-60f3-4a58-9d2b-7e41c05f8a36"),
        outline=(100.0, 100.0, 130.0, 120.0),
        sheet="A4",
        place_designators=True,
    )
    if planted:
        d.footprint_dirs = {"Polarity": LIBRARY}
    d.add("U1", "Timer:NE555D", "NE555D", planted.get("U1", SO_8), sch_at=(101.6, 76.2),
          pcb_at=(115.0, 110.0), nets={})  # fmt: skip
    d.add("D1", "Device:LED", "red", planted.get("D1", LED), sch_at=(50.8, 50.8), pcb_at=(123.0, 106.0),
          nets={})  # fmt: skip
    d.add("C1", "Device:C_Polarized", "10u", "Capacitor_Tantalum_SMD:CP_EIA-3528-21_Kemet-B",
          sch_at=(50.8, 76.2), pcb_at=(124.0, 113.0), nets={})  # fmt: skip
    d.add("J1", "Connector_Generic:Conn_01x03", "IO",
          "Connector_PinHeader_2.54mm:PinHeader_1x03_P2.54mm_Vertical", sch_at=(152.4, 76.2),
          pcb_at=(104.0, 107.0), nets={})  # fmt: skip
    d.add("Q1", "Transistor_FET:2N7002", "2N7002", "Package_TO_SOT_SMD:SOT-23", sch_at=(152.4, 50.8),
          pcb_at=(109.0, 104.5), nets={"1": "Q1_OFF", "2": "Q1_OFF"})  # fmt: skip
    # Q1's gate goes to its source: a gate nothing holds is a fault of any board (tools/floating_inputs.py).
    # No other pin of this board is on a net.
    d.track("Q1_OFF", [d.pad_at("Q1", "1"), d.pad_at("Q1", "2")])
    d.add("R1", "Device:R", "1k", "Resistor_SMD:R_0603_1608Metric", sch_at=(50.8, 101.6),
          pcb_at=(108.5, 116.0), nets={})  # fmt: skip
    return d
