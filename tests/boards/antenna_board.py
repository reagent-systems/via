"""The boards of the antenna fixtures: `pass-antenna-module`, `fail-antenna-module`, `fail-antenna-part`,
`pass-antenna-chip`, `fail-antenna-chip` and `fail-antenna-feed`. Each fixture's own `design.py` calls
`module()` or `chip()` with its variant; regenerate with `workcenter design tests/boards/<fixture>/design.py`.

module(): an ESP32-C6-MINI-1 (U1) on a 2-pin header J1 with C1 and EN's pull-up R1, GND poured on both
faces. Its antenna is the 13.2 x 5.4 mm at its top (ESP32-C6-MINI-1 datasheet, figure 11-1, page 44); the
footprint's y = -5.6 is the line it starts at.
  pass    the board's edge is at that line: the antenna hangs in the air.
  middle  the board goes 9 mm further: the antenna is over FR4 and 2 ground pours.
  beside  the board's edge is at that line, and a pin header J2 beside the module sticks its pins out past
          the same edge, 5.63 mm from the antenna.

chip(): a Johanson 2450AT18A100 (AE1) fed from a U.FL connector J1, 4 layers, GND on In1.Cu and B.Cu. The
feed is 0.36 mm wide, 0.2104 mm over In1.Cu.
  pass    C1, L1, C2: a pi network. The planes stop 8 mm short of the board's right edge.
  ground  the planes run on under the antenna.
  feed    no pi network, a feed 0.15 mm wide.
"""

from __future__ import annotations

import json
import sys
import uuid
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "tools"))
import kicadgen  # noqa: E402

# mechanical.json: who places the surface-mount parts, which the DRC gate asks (tools/fiducials.py).
BY_HAND = (
    json.dumps(
        {"fiducials-tooling": {"assembler": "by hand", "why": "a fixture of the gates: nobody builds it"}},
        indent=2,
    )
    + "\n"
)
CITES = {
    "espressif-esp32-c3-mini-1": "figure 11-1, the body and pads the ESP32-C6-MINI-1 has too",
    "johanson-2450at18a100": "pages 1 and 2",
}

C0603 = "Capacitor_SMD:C_0603_1608Metric"
R0603 = "Resistor_SMD:R_0603_1608Metric"
L0603 = "Inductor_SMD:L_0603_1608Metric"
HEADER = "Connector_PinHeader_2.54mm:PinHeader_1x02_P2.54mm"
SPACE = uuid.UUID("5c0a3f52-9a4e-4d0b-8d7a-2f6e1b7c9d10")
X, Y = 120.0, 110.0  # U1
EDGE = Y - 5.6


def module(variant: str) -> kicadgen.Design:
    top = EDGE - (9.0 if variant == "middle" else 0.0)
    right = X + 24.0 if variant == "beside" else X + 10.0
    d = kicadgen.Design(
        name="module",
        namespace=uuid.uuid5(SPACE, f"module/{variant}"),
        outline=(X - 10.0, top, right, Y + 16.0),
        copper_layers=2,
        track_width=0.25,
        clearance=0.2,
    )
    d.power_nets = {"GND": "GND", "+3V3": "+3V3"}
    d.flagged_nets = ["GND", "+3V3"]
    d.add(
        "J1", "Connector_Generic:Conn_01x02", "3V3", f"{HEADER}_Vertical", sch_at=(50.8, 50.8),
        pcb_at=(X - 6.0, Y + 11.0), nets={"1": "+3V3", "2": "GND"},
    )  # fmt: skip
    pins = {str(n): "GND" for n in (1, 2, 11, 14, *range(36, 54))} | {"3": "+3V3", "8": "EN"}
    pins |= {"31": "TXD0", "30": "RXD0", "23": "BOOT"}  # the UART bootloader's lines, each to a bare pad
    d.add(
        "U1", "RF_Module:ESP32-C6-MINI-1", "ESP32-C6-MINI-1-N4", "RF_Module:ESP32-C6-MINI-1",
        sch_at=(127.0, 76.2), pcb_at=(X, Y), nets=pins, zone_connect=2,
    )  # fmt: skip
    d.add(
        "C1",
        "Device:C",
        "10u",
        C0603,
        sch_at=(76.2, 50.8),
        pcb_at=(X - 1.0, Y + 9.0),
        nets={"1": "+3V3", "2": "GND"},
    )
    d.add(
        "R1",
        "Device:R",
        "10k",
        R0603,
        sch_at=(88.9, 50.8),
        pcb_at=(X - 1.0, Y + 11.5),
        nets={"1": "+3V3", "2": "EN"},
    )
    if variant == "beside":
        d.add(
            "J2", "Connector_Generic:Conn_01x02", "3V3 OUT", f"{HEADER}_Horizontal",
            sch_at=(50.8, 88.9), pcb_at=(X + 14.0, EDGE + 3.0), pcb_rot=90, nets={"1": "GND", "2": "GND"},
        )  # fmt: skip
    # Thermal relief: the DRC gate fails a plated pin and 1 end of a chip part joined solid to a pour
    # (solderability, tools/solderability.py). The module's own pins may be solid: zone_connect on U1.
    d.zone("GND", layers=("F.Cu", "B.Cu"), thermal_gap=0.15, thermal_bridge=0.25)
    d.files["mechanical.json"] = BY_HAND
    # What the checks of the pins ask of any ESP32 board (tools/decoupling.py, powerup.py, debugaccess.py):
    # C2 on the supply pin's own track, C3 from EN to ground, the delay of the module's reset, and a bare
    # pad on each line of the UART bootloader, all below the antenna's clear room.
    d.add("C2", "Device:C", "100n", C0603, sch_at=(63.5, 50.8), pcb_at=(X - 7.7, Y - 1.625), pcb_rot=270,
          nets={"1": "+3V3", "2": "GND"})  # fmt: skip
    d.add("C3", "Device:C", "1u", C0603, sch_at=(101.6, 50.8), pcb_at=(X + 3.2, Y + 11.5),
          nets={"1": "EN", "2": "GND"})  # fmt: skip
    d.track("EN", [(X + 1.5, Y + 11.5), (X + 2.425, Y + 11.5)], "F.Cu")
    pads = (
        ("TP1", "TXD0", (X + 8.4, Y + 11.8)),
        ("TP2", "RXD0", (X + 7.4, Y + 9.0)),
        ("TP3", "BOOT", (X + 4.0, Y + 8.5)),
    )
    for k, (ref, net, at) in enumerate(pads):
        d.add(ref, "Connector:TestPoint", net, "TestPoint:TestPoint_Pad_D1.0mm",
              sch_at=(177.8, 63.5 + 12.7 * k), pcb_at=at, nets={"1": net})  # fmt: skip
    # The 3 pads stand below the module, where a probe reaches them: the 2 UART lines run down its right side.
    d.track("TXD0", [(X + 5.9, Y - 0.8), (X + 8.4, Y - 0.8), (X + 8.4, Y + 11.8)], "F.Cu")
    d.track("RXD0", [(X + 5.9, Y), (X + 7.4, Y), (X + 7.4, Y + 9.0)], "F.Cu")
    d.track("BOOT", [(X + 4.0, Y + 4.9), (X + 4.0, Y + 8.5)], "F.Cu")
    supply = (X - 5.9, Y - 2.4)
    d.track("+3V3", [supply, (X - 9.0, Y - 2.4), (X - 9.0, Y + 8.0), (X - 6.0, Y + 11.0)], "F.Cu", width=0.4)
    d.track("+3V3", [(X - 6.0, Y + 11.0), (X - 4.0, Y + 9.0), (X - 1.775, Y + 9.0)], "F.Cu", width=0.4)
    d.track("+3V3", [(X - 1.775, Y + 9.0), (X - 1.825, Y + 9.05), (X - 1.825, Y + 11.5)], "F.Cu", width=0.4)
    en = (X - 5.9, Y + 1.6)
    d.track(
        "EN",
        [
            en,
            (X - 7.2, Y + 1.6),
            (X - 7.2, Y + 6.5),
            (X + 1.5, Y + 6.5),
            (X + 1.5, Y + 11.5),
            (X - 0.175, Y + 11.5),
        ],
        "F.Cu",
    )
    for part in d.parts:  # the fixture is about copper: no designator to place
        part.hide_ref = True
    return d


def chip(variant: str) -> kicadgen.Design:
    d = kicadgen.Design(
        name="chip",
        namespace=uuid.uuid5(SPACE, f"chip/{variant}"),
        outline=(100.0, 100.0, 126.0, 112.0),
        copper_layers=4,
        track_width=0.2,
        clearance=0.2,
    )
    d.power_nets = {"GND": "GND"}
    d.flagged_nets = ["GND"]
    d.defined_nets = {"ANT": "a radio signal: no level to hold", "RF_IN": "a radio signal: no level to hold"}
    d.add(
        "J1", "Connector:Conn_Coaxial", "2.4GHz", "Connector_Coaxial:U.FL_Hirose_U.FL-R-SMT-1_Vertical",
        sch_at=(50.8, 50.8), pcb_at=(104.0, 106.0), pcb_rot=180, nets={"1": "RF_IN", "2": "GND"},
    )  # fmt: skip
    fed = "RF_IN" if variant == "feed" else "ANT"
    d.add(
        "AE1", "Device:Antenna_Chip", "2450AT18A100E", "RF_Antenna:Johanson_2450AT18x100",
        sch_at=(152.4, 50.8), pcb_at=(122.5, 106.0), nets={"1": fed},
    )  # fmt: skip
    wide = 0.15 if variant == "feed" else 0.36
    end = 122.5 - 1.45
    if variant == "feed":
        d.track("RF_IN", [(105.525, 106.0), (end, 106.0)], "F.Cu", width=wide)
    else:
        d.add("L1", "Device:L", "3.9n", L0603, sch_at=(101.6, 50.8), pcb_at=(113.0, 106.0),
              nets={"1": "RF_IN", "2": "ANT"})  # fmt: skip
        for ref, net, x, sx in (("C1", "RF_IN", 109.0, 88.9), ("C2", "ANT", 117.0, 114.3)):
            d.add(ref, "Device:C", "1p", C0603, sch_at=(sx, 63.5), pcb_at=(x, 107.775), pcb_rot=270,
 nets={"1": net, "2": "GND"})  # fmt: skip
        d.track("RF_IN", [(105.525, 106.0), (109.0, 106.0), (112.2125, 106.0)], "F.Cu", width=wide)
        d.track("RF_IN", [(109.0, 106.0), (109.0, 107.0)], "F.Cu", width=wide)
        d.track("ANT", [(113.7875, 106.0), (117.0, 106.0), (end, 106.0)], "F.Cu", width=wide)
        d.track("ANT", [(117.0, 106.0), (117.0, 107.0)], "F.Cu", width=wide)
        for x in (109.0, 117.0):
            d.track("GND", [(x, 108.55), (x, 110.0)], "F.Cu", width=wide)
            d.via("GND", x, 110.0)
    for y in (104.525, 107.475):
        d.track("GND", [(104.0, y), (102.0, y)], "F.Cu", width=0.36)
        d.via("GND", 102.0, y)
    stop = 125.5 if variant == "ground" else 118.0
    plane = [(100.5, 100.5), (stop, 100.5), (stop, 111.5), (100.5, 111.5)]
    d.zone("GND", layers=("In1.Cu", "B.Cu"), polygon=plane, connect="solid")
    d.files["mechanical.json"] = BY_HAND
    for part in d.parts:  # the fixture is about copper: no designator to place
        part.hide_ref = True
    return d
