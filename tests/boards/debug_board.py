"""The boards of the check `debug-access` (tools/debugaccess.py): `pass-debug-access` and 5 that fail.

pass:      an STM32G030F6P6 with SWDIO, SWCLK, NRST, 3.3 V and ground on a 5-pin header (ST AN5096, figure
           12, page 24).
way-in:    the same board with SWCLK on its pull-down R1 alone: header pin 3 is open.
load:      the same board with C2, 100 nF, from SWCLK to ground.
boot:      an ESP32-C3-WROOM-02 with its UART on a header, and its boot pin IO9 on the pull-up R2 alone.
probe:     a regulator and a sensor, both with their pads under the package, and the 3.3 V between them on
           no other pad.
unstated:  an STM8S003F3P6, which rules/debug-access.json has no family for, and no pins.json.

Each fixture's own `design.py` calls `build()` with its variant; made with
`workcenter design tests/boards/<fixture>/design.py`; the tracks stand in debug_tracks.py.
"""

from __future__ import annotations

import json
import sys
import uuid
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "tools"))
sys.path.insert(0, str(Path(__file__).resolve().parent))
import debug_tracks  # noqa: E402
import kicadgen  # noqa: E402

CITES = {"st-an5096": "figure 12, page 24"}

NAMESPACE = uuid.UUID("5d0c7a41-9b36-4e0f-8a5d-61c2f7e8b900")
R_0603 = "Resistor_SMD:R_0603_1608Metric"
C_0603 = "Capacitor_SMD:C_0603_1608Metric"
TSSOP = "Package_SO:TSSOP-20_4.4x6.5mm_P0.65mm"
WSON = "Package_SON:WSON-6-1EP_2x2mm_P0.65mm_EP1x1.6mm"
HEADER = "Connector_PinHeader_2.54mm:PinHeader_1x{0:02d}_P2.54mm_Vertical"
SMALL = (100.0, 100.0, 125.0, 120.0)
BY_HAND = (
    json.dumps(
        {"fiducials-tooling": {"assembler": "by hand", "why": "a fixture of the gates: nobody builds it"}},
        indent=2,
    )
    + "\n"
)
VARIANTS = ("pass", "way-in", "load", "boot", "probe", "unstated")


def build(variant: str) -> kicadgen.Design:
    if variant not in VARIANTS:
        raise ValueError(f"{variant}: one of {', '.join(VARIANTS)}")
    # The boards with a debug clock have 4 layers, the 2 inside whole ground: SWCLK is a clock to the
    # return path check (tools/returnpaths.py), and the back carries tracks under it.
    planes = variant in ("pass", "way-in", "load")
    d = kicadgen.Design(
        name="debug",
        namespace=uuid.uuid5(NAMESPACE, variant),
        outline=(100.0, 100.0, 140.0, 130.0) if variant == "boot" else SMALL,
        sheet="A4",
        place_designators=True,
        copper_layers=4 if planes else 2,
    )
    # mechanical.json: who places the surface-mount parts, which the DRC gate asks (tools/fiducials.py).
    d.files["mechanical.json"] = BY_HAND
    {"boot": _module, "probe": _leadless}.get(variant, _micro)(d, variant)
    if planes:
        d.zone("GND", layers=("In1.Cu", "In2.Cu"))
    for net, layer, points in debug_tracks.TRACKS[variant]:
        d.track(net, points, layer, width=0.2)
    for net, x, y in debug_tracks.VIAS[variant]:
        d.via(net, x, y)
    return d


def _two(d, ref, symbol, value, footprint, sch, pcb, a, b, rot=0) -> None:
    d.add(ref, symbol, value, footprint, sch_at=sch, pcb_at=pcb, pcb_rot=rot, nets={"1": a, "2": b})


def _header(d, nets: list[str | None], at: tuple[float, float]) -> None:
    n = len(nets)
    d.add(
        "J1",
        f"Connector_Generic:Conn_01x{n:02d}",
        "PROG",
        HEADER.format(n),
        sch_at=(50.8, 76.2),
        pcb_at=at,
        nets={str(i): net for i, net in enumerate(nets, start=1) if net},
    )


def _micro(d, variant: str) -> None:
    d.power_nets = {"+3V3": "+3V3", "GND": "GND"}
    d.flagged_nets = ["+3V3", "GND"]
    if variant == "unstated":
        d.add(
            "U1",
            "MCU_ST_STM8:STM8S003F3P",
            "STM8S003F3P6",
            TSSOP,
            sch_at=(152.4, 76.2),
            pcb_at=(115.0, 109.0),
            nets={"4": "NRST", "7": "GND", "8": "VCAP", "9": "+3V3", "18": "SWIM"},
        )
        _header(d, ["+3V3", "SWIM", None, "NRST", "GND"], (103.0, 104.5))
        _two(d, "C2", "Device:C", "1u", C_0603, (101.6, 101.6), (110.0, 116.5), "VCAP", "GND")
    else:
        d.add(
            "U1",
            "MCU_ST_STM32G0:STM32G030F6Px",
            "STM32G030F6P6",
            TSSOP,
            sch_at=(152.4, 76.2),
            pcb_at=(115.0, 109.0),
            nets={"4": "+3V3", "5": "GND", "6": "NRST", "18": "SWDIO", "19": "SWCLK"},
        )
        _header(d, ["+3V3", "SWDIO", None if variant == "way-in" else "SWCLK", "NRST", "GND"], (103.0, 104.5))
        if variant == "way-in":
            _two(d, "R1", "Device:R", "10k", R_0603, (101.6, 101.6), (120.0, 103.0), "SWCLK", "GND")
        if variant == "load":
            _two(d, "C2", "Device:C", "100n", C_0603, (101.6, 101.6), (120.0, 103.0), "SWCLK", "GND")
    _two(d, "C1", "Device:C", "100n", C_0603, (76.2, 101.6), (115.0, 115.0), "+3V3", "GND")


def _module(d, variant: str) -> None:
    d.rules = {"min_through_hole_diameter": 0.2}  # the thermal vias of the module's KiCad footprint
    d.power_nets = {"+3V3": "+3V3", "GND": "GND"}
    d.flagged_nets = ["+3V3", "GND"]
    d.add(
        "U1",
        "RF_Module:ESP32-C3-WROOM-02",
        "ESP32-C3-WROOM-02",
        "RF_Module:ESP32-C3-WROOM-02",
        sch_at=(152.4, 76.2),
        pcb_at=(122.0, 115.0),
        nets={"1": "+3V3", "2": "EN", "8": "IO9", "9": "GND", "11": "RXD", "12": "TXD", "19": "GND"},
    )
    _header(d, ["+3V3", "TXD", "RXD", "GND"], (103.0, 112.0))
    _two(d, "R1", "Device:R", "10k", R_0603, (101.6, 101.6), (108.0, 109.0), "+3V3", "EN")
    _two(d, "R2", "Device:R", "10k", R_0603, (101.6, 121.92), (108.0, 124.0), "+3V3", "IO9")
    _two(d, "C1", "Device:C", "10u", C_0603, (76.2, 101.6), (108.0, 115.0), "+3V3", "GND")
    _two(d, "C2", "Device:C", "1u", C_0603, (76.2, 121.92), (108.0, 112.0), "EN", "GND")


def _leadless(d, variant: str) -> None:
    d.power_nets = {"VIN": "VBUS", "+3V3": "+3V3", "GND": "GND"}
    d.flagged_nets = ["VIN", "GND"]
    d.add(
        "U1",
        "Regulator_Linear:TLV75533PDRV",
        "TLV75533PDRV",
        WSON,
        sch_at=(101.6, 76.2),
        pcb_at=(112.0, 105.0),
        nets={"1": "+3V3", "3": "GND", "4": "VIN", "6": "VIN", "7": "GND"},
    )
    d.add(
        "U2",
        "Sensor_Temperature:TMP117xxDRV",
        "TMP117",
        WSON,
        sch_at=(152.4, 76.2),
        pcb_at=(119.0, 112.0),
        nets={"1": "SCL", "2": "GND", "4": "GND", "5": "+3V3", "6": "SDA"},
    )
    _header(d, ["VIN", "SDA", "SCL", "GND"], (103.0, 106.0))
    _two(d, "C1", "Device:C", "1u", C_0603, (76.2, 101.6), (112.0, 101.5), "VIN", "GND")
