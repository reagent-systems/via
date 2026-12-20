"""Signet v0.6, the motion tile: the IMU and the light, 4 layers, 10.02 mm.

U1, a Bosch BMI160 (since v0.6; ST's LSM6DSL before, whose datasheet names no ambient), a 6-axis
accelerometer and gyroscope on I2C1 of the radio, address 0x68 (SDO held low by R3, CSB to VDDIO
for I2C, BST-BMI160-DS000-09 table 25, page 89). Its secondary interface's 4 pins and INT2 are left
open, as its pin table allows (table 30, page 101). The gyro's turn rates are the cursor's motion;
INT1 wakes the radio when the hand moves.
R1 and R2 are the bus's pull-ups. D1, the amber light, sits by the name, where the wearer sees it on
the side of the hand; the radio drives it from PA1 through J2 and R4, its 1k, beside it. C3, 4.7u,
is the radio's bulk capacitor on +3V3, 4 mm from the radio's supply pins across J2. R4 and C3 stood
on the radio tile until v0.5, which leaves it no room for them. The tile sits on the side of the
finger, its axes turned from the radio's by the angle between their faces; the firmware turns them
back (firmware/src/air.c).

J1 joins the gauge tile, J2 the radio tile; +3V3, the cell's gauge and the charger's STAT cross this
tile from J1 to J2 at the heights both joints give them.

    workcenter design motion/design.py --route     # from the version's folder
"""

from __future__ import annotations

import sys
import uuid
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))

import ring  # noqa: E402
from ring import C0402, R0402, at  # noqa: E402

NAME = "motion"


def build():
    d = ring.tile(NAME, uuid.UUID("1d6e3f49-0a2b-4c37-8d8f-4a5b1e2f3a06"))
    d.power_nets = {"GND": "GND", "+3V3": "+3V3"}
    d.flagged_nets = ["GND", "+3V3"]  # both arrive through J1 from the gauge tile

    def add(ref, lib, value, fp, nets, dx, dy, rot=0.0):
        return d.add(ref, lib, value, fp, sch_at=(0, 0), pcb_at=at(NAME, dx, dy), pcb_rot=rot, nets=nets)

    # Turned so SDA and SCL face J2 and leave straight for it, INT1 on the top side.
    add("U1", "Sensor_Motion:BMI160", "BMI160", "Package_LGA:Bosch_LGA-14_3x2.5mm_P0.5mm",
        {"1": "IMU_SDO", "4": "IMU_INT", "5": "+3V3", "6": "GND", "7": "GND", "8": "+3V3", "12": "+3V3",
         "13": "I2C_SCL", "14": "I2C_SDA"}, 0.6, 2.6, -90)  # fmt: skip
    for ref, value, a, b, dx, dy in (
        ("C1", "100n", "+3V3", "GND", -0.4, 5.0),  # VDD (8), on the bottom side, 100 nF as table 25 draws
        ("C2", "100n", "+3V3", "GND", -2.0, 2.0),  # VDDIO (5), on the left side
        ("C3", "4.7u", "+3V3", "GND", -2.0, -0.3),  # the radio's bulk capacitor on +3V3
    ):
        add(ref, "Device:C", value, C0402, {"1": a, "2": b}, dx, dy)
    for ref, value, a, b, dx, dy, rot in (
        ("R1", "4.7k", "I2C_SCL", "+3V3", -2.0, -1.3, 0),
        ("R2", "4.7k", "I2C_SDA", "+3V3", -2.0, -2.3, 0),
        ("R3", "10k", "IMU_SDO", "GND", 2.9, 0.4, 90),  # SDO low: address 0x68 (KiCad's ERC refuses SDO, an I/O, on ground's power flag)
        ("R4", "1k", "LED", "LED_A", 2.45, -3.55, 180),  # PA1 (radio pin 2) through J2's pad 1; under the light
    ):
        add(ref, "Device:R", value, R0402, {"1": a, "2": b}, dx, dy, rot)
    d.defined_nets = {
        "IMU_INT": "the BMI160 drives INT1, push-pull as the firmware sets it",
        "CHG_STAT": "PC1's internal pull-up on the radio tile, through J2",
    }
    add("D1", "Device:LED", "AMBER", "LED_SMD:LED_0402_1005Metric", {"1": "GND", "2": "LED_A"}, 2.45, -4.55, 180)
    d.check_pulls = True
    ring.finish(d, [("MOTION", *at(NAME, 0, 0), "B.SilkS", 0.8), ("SIGNET", *at(NAME, -1.0, -4.6), "F.SilkS", 0.8)])
    return d
