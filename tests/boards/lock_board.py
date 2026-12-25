"""A small board for tests/test_layoutlock.py: a buffer U1 with its capacitor C1, 2 resistors and a second
capacitor C2 on 2 layers, 30 x 20 mm, the header J1 fixed at the left edge.

`typed()` puts every part at a typed place; `placed()` leaves all but J1 to the placer. Each takes the
change a test makes to the design: `extra` adds R3 and R4, `c1` is C1's footprint, `without` leaves a part
out, `r2_at` moves the typed R2, `classes` puts net OUT in a hand class.
"""

from __future__ import annotations

import sys
import uuid
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "tools"))
import kicadgen  # noqa: E402
import placer  # noqa: E402

R0603 = "Resistor_SMD:R_0603_1608Metric"
C0603 = "Capacitor_SMD:C_0603_1608Metric"
C0805 = "Capacitor_SMD:C_0805_2012Metric"
SOT = "Package_TO_SOT_SMD:SOT-23-5"
HEADER = "Connector_PinHeader_2.54mm:PinHeader_1x04_P2.54mm_Vertical"
PLACES = {
    "U1": (112.0, 110.0),
    "C1": (112.0, 106.0),
    "R1": (118.0, 110.0),
    "R2": (118.0, 114.0),
    "C2": (124.0, 106.0),
    "R3": (124.0, 110.0),
    "R4": (124.0, 114.0),
}


def _board(
    at: dict, extra: bool, c1: str, without: tuple[str, ...], hand: bool, c1_nets: dict | None = None
) -> kicadgen.Design:
    d = kicadgen.Design(
        "lockboard", uuid.UUID("5b6f0f0a-7f0b-4a53-9a0e-3d1f5a2c7e11"), outline=(100.0, 100.0, 130.0, 120.0)
    )
    d.power_nets = {"VCC": "VCC", "GND": "GND"}
    d.flagged_nets = ["VCC", "GND"]
    rows = [
        ("J1", "Connector_Generic:Conn_01x04", "IN", HEADER,
         {"1": "VCC", "2": "IN", "3": "OUT", "4": "GND"}),
        ("U1", "74xGxx:74LVC1G17", "SN74LVC1G17", SOT, {"2": "IN", "3": "GND", "4": "DRV", "5": "VCC"}),
        ("C1", "Device:C", "100n", c1, c1_nets or {"1": "VCC", "2": "GND"}),
        ("R1", "Device:R", "33", R0603, {"1": "DRV", "2": "OUT"}),
        ("R2", "Device:R", "100k", R0603, {"1": "OUT", "2": "GND"}),
        ("C2", "Device:C", "1u", C0603, {"1": "VCC", "2": "GND"}),
    ]  # fmt: skip
    if extra:
        rows += [
            ("R3", "Device:R", "10k", R0603, {"1": "IN", "2": "GND"}),
            ("R4", "Device:R", "10k", R0603, {"1": "VCC", "2": "IN"}),
        ]
    for n, (ref, symbol, value, footprint, nets) in enumerate(rows):
        if ref not in without:
            sheet = (30 + 30 * (n % 4), 40 + 40 * (n // 4))
            d.add(ref, symbol, value, footprint, sch_at=sheet, pcb_at=at.get(ref), nets=nets)
    if hand:
        d.net_class("drawn", ["OUT"], route="hand")
    return d


def typed(extra=False, c1=C0603, without=(), r2_at=None, hand=False, c1_nets=None, tracks=False):
    at = {"J1": (102.5, 106.0), **PLACES, **({"R2": r2_at} if r2_at else {})}
    d = _board(at, extra, c1, without, hand, c1_nets)
    if tracks:
        d.track("DRV", [d.pad_at("U1", "4"), d.pad_at("R1", "1")])
    return d


def placed(extra=False, c1=C0603, without=(), hand=False, c1_near=None, spacing=None):
    d = _board({"J1": (102.5, 106.0)}, extra, c1, without, hand)
    rules = placer.Rules(spacing=spacing)
    if c1_near:
        rules.near("C1", "U1", "5", within=c1_near)
    placer.place(d, rules)
    return d
