#!/usr/bin/env python3
"""Lark's 3D bodies for the parts KiCad's 3D library has none for, as VRML in each board's models/.

KiCad's library names a body for ESP32-C6-MINI-1, LED_PLCC_2835, Knowles_LGA-5_3.5x2.65mm and
the Bourns SRN inductors but holds no file for any of them; the project's own footprints (make_footprints.py)
name none. Each body here is the part's size from its datasheet, in the footprint's frame (wrlgen:
X right, Y toward the footprint's top, Z up out of the board), for the renders and the assembly.

    PYTHONPATH=<workcenter>/tools python3 footprints/make_models.py     # from the version's folder

Each design attaches its bodies with `d.model(ref, "${KIPRJMOD}/models/<name>.wrl", replace=True)`.
"""

from __future__ import annotations

import math
from pathlib import Path

import wrlgen as w

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
RESIN = (0.93, 0.93, 0.90)
PHOSPHOR = (0.98, 0.86, 0.35)
FERRITE = (0.16, 0.16, 0.17)
COPPER = (0.72, 0.45, 0.20)
SLEEVE = (0.12, 0.20, 0.45)  # Nichicon ULD's sleeve
CAN_TOP = (0.70, 0.70, 0.72)
OCHRE = (0.72, 0.50, 0.18)  # Vishay 29081, page 1: an ocher epoxy coat
SOLDER = (0.80, 0.80, 0.82)
MODULE_PCB = (0.10, 0.10, 0.12)


def esp32_c6_mini_1() -> list[w.Mesh]:
    """Espressif ESP32-C6-MINI-1: 13.2 x 16.6 x 2.4 mm (datasheet v1.3, Module Dimensions). On
    KiCad's footprint the module spans y -11 to 5.6, the antenna's bare board is y -11 to -5.6, and
    the can covers the rest. In wrlgen's frame y is the footprint's -y."""
    pcb, shield = w.Mesh(MODULE_PCB), w.Mesh(SOLDER)
    w.box(pcb, 0.0, 2.7, 0.0, 13.2, 16.6, 0.8)
    w.box(shield, 0.0, 0.0, 0.8, 12.6, 10.6, 1.6)
    return [pcb, shield]


def led_2835() -> list[w.Mesh]:
    """A 2835 PLCC LED: 3.5 x 2.8 x 0.8 mm, the window 2.6 x 2.2 mm on top."""
    body, window = w.Mesh(RESIN), w.Mesh(PHOSPHOR)
    w.box(body, 0.2, 0.0, 0.0, 3.5, 2.8, 0.78)
    w.box(window, 0.2, 0.0, 0.78, 2.6, 2.2, 0.02)
    return [body, window]


def infineon_llga() -> list[w.Mesh]:
    """Infineon IM67D130A, PG-LLGA-5-4: 4 x 3 x 1.3 mm at the most (datasheet rev 1.00, figure 7,
    page 15), the long side along the footprint's x (KiCad's Infineon_PG-LLGA-5-1); a 0.25 mm laminate
    base under a metal lid."""
    base, lid = w.Mesh((0.30, 0.42, 0.20)), w.Mesh(SOLDER)
    w.box(base, 0.0, 0.0, 0.0, 4.0, 3.0, 0.25)
    w.box(lid, 0.0, 0.0, 0.25, 3.9, 2.9, 1.05)
    return [base, lid]


def srn(length: float, width: float, height: float) -> list[w.Mesh]:
    """A Bourns SRN semi-shielded inductor: a ferrite block on its 2 terminals along the footprint's x."""
    body, ends = w.Mesh(FERRITE), w.Mesh(SOLDER)
    w.box(body, 0.0, 0.0, 0.0, length - 1.0, width, height)
    for x in (-(length - 0.5) / 2, (length - 0.5) / 2):
        w.box(ends, x, 0.0, 0.0, 0.5, width * 0.8, 0.3)
    return [body, ends]


def srn8040ta() -> list[w.Mesh]:
    """Bourns SRN8040TA: 8.0 x 8.0 x 4.2 mm (datasheet REV. 10/25, page 1)."""
    return srn(8.0, 8.0, 4.2)


def srn6045ta() -> list[w.Mesh]:
    """Bourns SRN6045TA: 6.0 x 6.0 x 4.25 mm (datasheet REV. 06/24, page 1)."""
    return srn(6.0, 6.0, 4.25)


def along_y(m: w.Mesh, r: float, y0: float, y1: float, z: float, n: int = 40) -> None:
    """A closed cylinder of radius r on an axis along y, from y0 to y1, its axis z above the board."""
    ring0 = [m.vertex(r * math.cos(2 * math.pi * k / n), y0, z + r * math.sin(2 * math.pi * k / n)) for k in range(n)]
    ring1 = [m.vertex(r * math.cos(2 * math.pi * k / n), y1, z + r * math.sin(2 * math.pi * k / n)) for k in range(n)]
    for k in range(n):
        j = (k + 1) % n
        m.face(ring0[k], ring0[j], ring1[j], ring1[k])
    m.face(*reversed(ring0))
    m.face(*ring1)


def cap_lying(d: float = 8.0, length: float = 11.5, pitch: float = 3.5) -> list[w.Mesh]:
    """Nichicon ULD 8 x 11.5 mm laid on the board (make_footprints.lying_cap): its leads rise from
    the holes to the can's axis, the can lies along the footprint's +y (wrlgen's -y) from 1.0 mm."""
    can, top, lead = w.Mesh(SLEEVE), w.Mesh(CAN_TOP), w.Mesh(SOLDER)
    r = d / 2
    along_y(can, r, -1.0, -(1.0 + length), r)
    along_y(top, r - 0.4, -(1.0 + length), -(1.5 + length), r)  # the vent end, past the sleeve
    for x in (-pitch / 2, pitch / 2):
        w.cylinder(lead, x, 0.0, 0.0, 0.3, r)
        w.box(lead, x, -0.5, r - 0.3, 0.6, 1.0, 0.6)
    return [can, top, lead]


def varistor_vdrs05() -> list[w.Mesh]:
    """Vishay VDRS05C150 laid on the board (make_footprints.lying_varistor): a 7.0 mm disc 4.4 mm thick,
    flat on the board along the footprint's +y (wrlgen's -y), its leads bent into the holes."""
    body, lead = w.Mesh(OCHRE), w.Mesh(SOLDER)
    w.cylinder(body, 0.0, -5.5, 0.0, 3.5, 4.4)
    for x in (-2.5, 2.5):
        w.cylinder(lead, x, 0.0, 0.0, 0.3, 2.2)
        w.box(lead, x, -1.6, 1.9, 0.6, 3.2, 0.6)
    return [body, lead]


BODIES = {
    "brain/models/esp32_c6_mini_1.wrl": (esp32_c6_mini_1, "ESP32-C6-MINI-1, 13.2 x 16.6 x 2.4 mm"),
    "light/models/led_2835.wrl": (led_2835, "2835 PLCC LED, 3.5 x 2.8 x 0.8 mm"),
    "ear/models/im67d130a.wrl": (infineon_llga, "Infineon IM67D130A, 4 x 3 x 1.3 mm"),
    "driver/models/srn8040ta.wrl": (srn8040ta, "Bourns SRN8040TA, 8.0 x 8.0 x 4.2 mm"),
    "driver/models/srn6045ta.wrl": (srn6045ta, "Bourns SRN6045TA, 6.0 x 6.0 x 4.25 mm"),
    "driver/models/cap_lying_d8_l11.5.wrl": (cap_lying, "Nichicon ULD 8 x 11.5 mm, lying"),
    "driver/models/vdrs05_lying.wrl": (varistor_vdrs05, "Vishay VDRS05C150, lying, 7.0 x 9.0 x 4.4 mm"),
}


def main() -> None:
    for rel, (make, what) in BODIES.items():
        path = ROOT / rel
        nv, nf = w.write_wrl(path, make(), what)
        print(f"wrote {path.relative_to(ROOT)}: {nv} vertices, {nf} faces")


if __name__ == "__main__":
    main()
