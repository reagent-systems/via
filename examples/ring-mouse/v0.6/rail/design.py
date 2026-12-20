"""Signet v0.6, the rail tile: the 3.3 V regulator, 4 layers, 6.83 mm.

U2 (TPS7A2533, TI TPS7A25 datasheet SBVS372C; since v0.6, the TPS7A0533 before) makes +3V3 from
the cell: 2 uA typical ground current, 4.5 uA at most with no load, 1 % over temperature, 340 mV of
dropout at most at 300 mA. Its WSON-6 (2 x 2 mm) pad sinks its heat into In1's ground through 2 vias:
73.3 C/W junction to ambient, against the SOT-23's 267.3, so the drop of the radio's greatest draw
stays under the derating pack's 85 C. NC on ground, as the datasheet advises for thermal
performance when unused; PG, unused, open, which it allows (table 5-1; KiCad's ERC refuses an open-collector pin
on the ground net, which a power output drives). C3 on its input and C4 on its output.

U3 (TPS3840DL35, TI SNVSB03E; since v0.6) holds U2 off while the cell is low: its open-drain RESET,
pulled up to the cell by R1 (1M), drives U2's EN, low below 3.5 V less 1.5 % (3.4475 V) and high again
175 to 225 mV above. So +3V3 is either off or in regulation, never U2 in dropout: at 3.4475 V and the
ring's greatest 132.5 mA, U2 drops at most 180 mV (150 mA, SBVS372C page 6) and holds 3.2675 V, above
its 3.247 V least. The radio never browns out, and the cell keeps its last part, which a cell's
protection board would otherwise take only at its own cut-off. C3, 1 uF, is also
U3's VDD capacitor, which the datasheet asks for as near as it can stand (SNVSB03E 8.4.1, page 28).
The cell comes in on J1 from the cell tile; +3V3 and the cell go on through J2 to the gauge tile,
and the charger's STAT crosses from J1 to J2 on its way to the radio. Until v0.5 the regulator
shared the power tile with the charger and the gauge.

    workcenter design rail/design.py --route     # from the version's folder
"""

from __future__ import annotations

import sys
import uuid
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))

import ring  # noqa: E402
from ring import C0402, R0402, at  # noqa: E402

NAME = "rail"


def build():
    d = ring.tile(NAME, uuid.UUID("b2e7d4c9-5a16-4f83-9e2d-7c1a0b6f4e09"))
    d.power_nets = {"GND": "GND", "VBAT": "+BATT", "+3V3": "+3V3"}
    d.flagged_nets = ["GND", "VBAT"]  # both arrive through J1; +3V3 has the regulator's output pin

    def add(ref, lib, value, fp, nets, dx, dy, rot=0.0):
        return d.add(ref, lib, value, fp, sch_at=(0, 0), pcb_at=at(NAME, dx, dy), pcb_rot=rot, nets=nets)

    # Turned half a turn: IN (6) and EN (4) on the left, toward the cell's 2 pads on J1; OUT (1) on
    # the right, toward J2's +3V3. The exposed pad's 2 vias reach In1's ground.
    add("U2", "Ring:TPS7A2533_DRV", "TPS7A2533", "Package_SON:WSON-6-1EP_2x2mm_P0.65mm_EP1x1.6mm_ThermalVias",
        {"6": "VBAT", "4": "EN_3V3", "1": "+3V3", "2": "GND", "5": "GND", "7": "GND"}, 0, -2.4, 180)  # fmt: skip
    # The supervisor below the capacitors, turned a quarter turn: RESET (1), VDD (2) and GND (3) in a row;
    # MR (4) and CT (5) open, as the datasheet allows (table 5-1): the shortest reset delay.
    add("U3", "Ring:TPS3840DL_DBV", "TPS3840DL35", "Package_TO_SOT_SMD:SOT-23-5",
        {"1": "EN_3V3", "2": "VBAT", "3": "GND"}, 0, 3.6, 90)  # fmt: skip
    add("R1", "Device:R", "1M", R0402, {"1": "VBAT", "2": "EN_3V3"}, 1.0, 1.05)  # RESET's pull-up
    add("C3", "Device:C", "1u", C0402, {"1": "VBAT", "2": "GND"}, -1.0, 0.05)  # its input
    add("C4", "Device:C", "1u", C0402, {"1": "+3V3", "2": "GND"}, 1.0, 0.05)  # its output
    d.defined_nets = {"CHG_STAT": "PC1's internal pull-up on the radio tile; it crosses this tile from J1 to J2"}
    d.check_pulls = True
    ring.finish(d, [("RAIL", *at(NAME, 0, 3.0), "B.SilkS", 0.8)])
    return d
