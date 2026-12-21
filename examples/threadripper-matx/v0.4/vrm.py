"""The voltage regulator's 14 phases: an onsemi NCP303160 power stage and a 10 x 10 mm choke each.

10 phases stand in a column left of the memory, 4 in a row above the socket, between the 2 regions
where the memory buses turn up to the slots' top pins. Each phase is drawn from the stage's land
pattern (onsemi NCP303160/D, case 483BF, page 23; footprints/ncp303160_land.csv): the switch node's
strip (pins 10 to 19) to the choke by a short wide track, the choke's output into the plane through 5
vias in its pad, the lower ground pad and the upper one (40) into the ground planes through 7 and 4
vias, the VIN pad into +12V_CPU (supply.py). The bootstrap capacitor sits beside BOOT and PHASE (pins
33, 32), the VCC capacitor beside VCC and PVCC (pins 3, 4), which 1 track joins; AGND (2) and PGND (5)
join the upper ground pad. PWM, DISB#, TMON/FLT, ZCD_EN, IMON and REFIN wait for the phases'
controller.

    column (stage turned 90: the switch node right, VIN up)   row (stage as drawn: the switch node down)
      VIN cap                                                   VIN cap, boot cap
      boot cap [VIN | GND | SW] -> choke -> VDDCR_CPU vias      [stage]  SW down to the choke
           VCC cap                                              VCC cap at its left
"""

from __future__ import annotations

import csv
import math
from pathlib import Path

HERE = Path(__file__).resolve().parent

LEFT = [(37.4, 26.0 + 12.5 * i) for i in range(10)]  # the column's stages (mech.py's frame)
TOP = [(88.5 + 12.5 * i, 8.0) for i in range(4)]  # the row's stages
SOC = (12, 13)  # phase index: the row's last 2 make VDDCR_SOC
CHOKE_DX = 9.1  # column: the choke's centre right of its stage
CHOKE_DV = 13.0  # row: the choke's centre below its stage
CHOKE_PAD = 3.325  # the XAL1010's pads from its centre (KiCad's footprint)

with (HERE / "footprints" / "ncp303160_land.csv").open(encoding="utf-8") as _fh:
    PADS: dict[str, tuple[float, float]] = {}
    for _row in csv.DictReader(_fh):
        PADS.setdefault(_row["pad"], (float(_row["x"]), float(_row["y"])))

ROT = {"left": 90, "top": 0}  # the stage's turn: its switch node toward its choke
# Vias in the stage's own pads, in the footprint's frame: the lower ground pad (7 to 9, 20 to 24), the
# upper ground pad (40), the VIN pad (25 to 30; supply.py)
GND_VIAS = [(x, y) for x in (-0.4, 0.6, 1.6) for y in (0.6, 1.6)] + [(-1.6, 1.5)]
PAD40_VIAS = [(x, y) for x in (-1.3, -0.5) for y in (-1.8, -0.8)]
VIN_VIAS = [(x, y) for x in (0.85, 1.85) for y in (-1.8, -0.75)]


def place(local: tuple[float, float], at: tuple[float, float], rot: float) -> tuple[float, float]:
    """A footprint point in board coordinates, turned the way kicadgen and KiCad turn a footprint."""
    th = math.radians(rot)
    x, y = local
    return (round(at[0] + x * math.cos(th) + y * math.sin(th), 4), round(at[1] - x * math.sin(th) + y * math.cos(th), 4))


def phases() -> list[tuple[int, tuple[float, float], str, str]]:
    """(index, stage position, "left" or "top", output net) for each phase."""
    out = [(n, uv, "left", "VDDCR_CPU") for n, uv in enumerate(LEFT)]
    out += [(len(LEFT) + i, uv, "top", "VDDCR_SOC" if len(LEFT) + i in SOC else "VDDCR_CPU") for i, uv in enumerate(TOP)]
    return out


def build(d, at, add, cap, c0402: str, c1206: str, choke: str) -> None:
    """Every phase: its parts, and the copper a router must not be left to draw."""
    for n, (u, v), side, out in phases():
        # PHASE (pin 32) is the switch node inside the package (NCP303160/D, figure 2): on the board it is
        # the bootstrap capacitor's other end only (figure 1).
        sw, boot, phase = f"PH{n + 1}_SW", f"PH{n + 1}_BOOT", f"PH{n + 1}_PHASE"
        stage = {"2": "GND", "3": "+5V", "4": "+5V", "5": "GND", "32": phase, "33": boot, "40": "GND"}
        stage |= {str(p): "GND" for p in (7, 8, 9, 20, 21, 22, 23, 24)}
        stage |= {str(p): sw for p in range(10, 20)}
        stage |= {str(p): "+12V_CPU" for p in range(25, 31)}
        rot = ROT[side]
        here = at(u, v)

        def pt(local: tuple[float, float]) -> tuple[float, float]:
            return place(local, here, rot)

        add(f"Q{n + 1}", "Basalt:NCP303160", "NCP303160", "Basalt:NCP303160_PQFN39", (u, v), stage, rot)
        # AGND (2) and PGND (5) into the upper ground pad (40), between the pins' inner ends and it
        for pin in ("2", "5"):
            x, y = PADS[pin]
            d.track("GND", [pt((x + 0.2, y)), pt((-1.6, y))], "F.Cu", 0.15)
        # VIN's own pin (30) into the VIN pad beside it
        d.track("+12V_CPU", [pt(PADS["30"]), pt((PADS["30"][0], -2.0))], "F.Cu", 0.15)
        # VCC (3) and PVCC (4) joined past their outer ends
        (x3, y3), (x4, y4) = PADS["3"], PADS["4"]
        d.track("+5V", [pt((x3, y3)), pt((-3.0, y3)), pt((-3.0, y4)), pt((x4, y4))], "F.Cu", 0.15)
        if side == "left":
            cu = (u + CHOKE_DX, v)
            add(f"L{n + 1}", "Device:L", "220n", choke, cu, {"1": sw, "2": out})
            choke_in = at(cu[0] - CHOKE_PAD, v)
            outs = [at(cu[0] + CHOKE_PAD, v + dv) for dv in (-3.6, -1.8, 0.0, 1.8, 3.6)]
            # From the strip's outer edge: a round end at its centre would reach the ground pad.
            d.track(sw, [at(u + 3.6, v), choke_in], "F.Cu", 2.0)
            cap(f"C{140 + n}", "22u", "+12V_CPU", (u - 1.0, v - 5.2), 0, fp=c1206)
            # The bootstrap capacitor left of BOOT (pin 33) and PHASE (pin 32), turned 90: pad 1 below.
            cap(f"C{100 + n}", "100n", boot, (u - 4.2, v - 0.93), 90, b=phase)
            d.track(boot, [pt(PADS["33"]), at(u - 3.7, v - 0.705), at(u - 4.2, v - 0.45)], "F.Cu", 0.15)
            d.track(phase, [pt(PADS["32"]), at(u - 3.7, v - 1.155), at(u - 4.2, v - 1.41)], "F.Cu", 0.15)
            # The VCC capacitor below VCC and PVCC; its +5V pad to the In6 spine through a via (supply.py).
            cap(f"C{120 + n}", "1u", "+5V", (u - 1.15, v + 4.3), 0)
            d.track("+5V", [pt((-3.0, y3)), at(u - 1.63, v + 3.6), at(u - 1.63, v + 4.3), at(u - 2.45, v + 4.3)],
                    "F.Cu", 0.15)
        else:
            cu = (u, v + CHOKE_DV)
            add(f"L{n + 1}", "Device:L", "220n", choke, cu, {"1": sw, "2": out})
            choke_in = at(cu[0] - CHOKE_PAD, cu[1])
            outs = [at(cu[0] + CHOKE_PAD, cu[1] + dv) for dv in (-3.6, -1.8, 0.0, 1.8, 3.6)]
            d.track(sw, [at(u - 1.0, v + 3.6), at(u - 1.0, v + 5.65), (choke_in[0], choke_in[1] - 3.5)], "F.Cu", 1.5)
            cap(f"C{140 + n}", "22u", "+12V_CPU", (u + 0.5, v - 6.0), 180, fp=c1206)
            cap(f"C{100 + n}", "100n", boot, (u + 0.93, v - 4.2), 0, b=phase)
            d.track(boot, [pt(PADS["33"]), at(u + 0.705, v - 3.6), at(u + 0.45, v - 4.2)], "F.Cu", 0.15)
            d.track(phase, [pt(PADS["32"]), at(u + 1.155, v - 3.6), at(u + 1.41, v - 4.2)], "F.Cu", 0.15)
            cap(f"C{120 + n}", "1u", "+5V", (u - 4.3, v - 1.15), 90)
            d.track("+5V", [pt((-3.0, y4)), at(u - 3.6, v - 0.67), at(u - 4.3, v - 0.67), at(u - 4.3, v + 0.3)],
                    "F.Cu", 0.15)
        for x, y in outs:
            d.via(out, x, y, 0.6, 0.3)
        for local in GND_VIAS + PAD40_VIAS:
            d.via("GND", *pt(local), 0.4, 0.2)
