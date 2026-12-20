"""Lark v0.2, the ear: a 15 mm disc under the dome's tip with the 2 microphones.

The bulb hangs base-up in a fan's light kit, so the dome's tip is the part of it that faces the
room. The ear lies flat just under the tip (bulb.py: EAR_Z), its top face 2 mm from the dome, and a
silicone gasket ring joins each microphone's port to its hole in the dome: sound reaches each
MEMS membrane through 2.8 mm of sealed channel, not through the dome's 24 cm3 of air, whose
Helmholtz resonance near 400 Hz would take the top of the speech band away.

MK1 and MK2, Infineon IM67D130A PDM microphones, sit on the underside with their bottom ports
through the board, 10.4 mm apart. They share 1 clock and 1 data line: MK1 answers on 1 clock edge
(LR low), MK2 on the other (LR high), and the brain's ESP32-S3 reads both in its PDM receiver at
3.072 MHz, 64 times 48 kHz, the part's high performance mode (2.9 to 3.3 MHz; its datasheet rev 1.00,
table 6, page 10, leaves 1.9 to 2.1 MHz to no mode, so ESP-SR's 16 kHz is taken by decimating
48 kHz by 3 in the firmware). Both are rated for an ambient of -40 to +105 C from 1.62 to 3.6 V
(table 6, page 10), -36 dBFS and 67 dB(A) SNR. Their supply, MIC_VDD, comes filtered from the
brain (its R10 and C18 take the LinkSwitch's 66 kHz ripple off +3V3: brain/sim/mic_supply.cir);
the dome's tip is the coolest place in a bulb that hangs base-up.

The brain's top tongue passes the ear's slot and solders to J1 and J2 on the underside.

    workcenter design ear/design.py --route      # from the version's folder
"""

from __future__ import annotations

import sys
import uuid
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))

import bulb  # noqa: E402
from bulb import X0, Y0  # noqa: E402

C0402 = "Resistor_SMD:R_0402_1005Metric".replace("Resistor", "Capacitor").replace("R_", "C_")
R0402 = "Resistor_SMD:R_0402_1005Metric"
MIC_FP = "Lark:Infineon_PG-LLGA-5-4_Port0.66"  # KiCad's PG-LLGA-5-1 lands, the port 0.66 mm (footprints/make_footprints.py)
B = "B.Cu"
MIC_X = 5.2  # each microphone's middle, either side of the slot: 10.4 mm apart


class EarDesign(bulb.BulbDesign):
    pass


def build() -> EarDesign:
    r = bulb.EAR_R
    d = EarDesign(
        name="lark_ear",
        namespace=uuid.UUID("8e6d2b40-51c9-4a7e-a3f2-9d0c4b17e6a5"),
        outline=(X0 - r, Y0 - r, X0 + r, Y0 + r),
        sheet="A4",
        thickness=bulb.EAR_T,
        track_width=0.2,
        clearance=0.15,
        via_size=0.45,
        via_drill=0.2,
    )
    d.circle = (X0, Y0, r)
    d.holes = []
    for x0, y0, x1, y1 in bulb.ear_slots():
        a, b = bulb.disc_xy(x0, y1), bulb.disc_xy(x1, y0)
        d.holes.append(bulb.box_corners(a[0], a[1], b[0], b[1], bulb.SLOT_R))
        e = bulb.EDGE_PAD
        d.keepout([(a[0] - e, a[1] - e), (b[0] + e, a[1] - e), (b[0] + e, b[1] + e), (a[0] - e, b[1] + e)],
                  layers=("F.Cu", "B.Cu"), name="slot")  # fmt: skip
    d.colours = {"F.Mask": "White", "B.Mask": "White", "F.SilkS": "Black", "B.SilkS": "Black"}
    d.footprint_dirs = {"Lark": bulb.FOOTPRINTS}
    d.symbol_dirs = {"Lark": bulb.SYMBOLS}
    d.fab = str(bulb.HERE / "rules" / "lark.kicad_dru")
    d.rules = {"min_through_hole_diameter": 0.2, "min_via_diameter": 0.45}
    d.power_nets = {"GND": "GND", "MIC_VDD": "VDD"}
    d.flagged_nets = ["GND", "MIC_VDD"]  # from the brain through J1 and J2
    d.sch_wires = True
    d.check_sim = True
    d.check_pulls = True
    d.zone("GND", layers=("F.Cu",), connect="solid")

    def add(ref, lib, value, fp, nets, pos, rot=0.0, layer=B):
        return d.add(ref, lib, value, fp, sch_at=(0, 0), pcb_at=pos, pcb_rot=rot, pcb_layer=layer, nets=nets)

    for k, j in enumerate(j for j in bulb.JOINTS if j.slot == "ear"):
        add(f"J{k + 1}", "Connector_Generic:Conn_01x02", j.name.upper(), f"Lark:SlotPads_{j.name}",
            {str(i + 1): net for i, net in enumerate(j.nets)}, (X0, Y0))  # fmt: skip
        d.no_sim(f"J{k + 1}", "solder joints to the brain's top tongue")

    # The microphones: pins from Infineon's IM67D130A datasheet rev 1.00 (table 2, page 6). The
    # project's symbol (symbols/im67d130a.csv) marks DATA tri-state: each microphone lets go of it for
    # the half clock that is the other's, so 2 on 1 line is the design, not 2 outputs fighting.
    # Turned 90 degrees: the package's 4 mm along the disc's y, its port toward +y.
    for ref, x, lr in (("MK1", -MIC_X, "GND"), ("MK2", MIC_X, "MIC_VDD")):
        add(ref, "Lark:IM67D130A", "IM67D130A", MIC_FP,
            {"1": "PDM_DATA", "2": "MIC_VDD", "3": "MIC_CLK", "4": lr, "5": "GND"}, bulb.disc_xy(x, 0.0), 90.0)  # fmt: skip
        d.no_sim(ref, "a PDM microphone: its output is a bit stream; the deck holds its supply")
    for ref, x in (("C3", -MIC_X), ("C4", MIC_X)):
        add(ref, "Device:C", "100n", C0402, {"1": "MIC_VDD", "2": "GND"}, bulb.disc_xy(x, -3.0), 0.0)
    # Between the 2 microphones' turns on the data line nothing drives it: 100k holds it low.
    add("R1", "Device:R", "100k", R0402, {"1": "PDM_DATA", "2": "GND"}, bulb.disc_xy(0.0, -4.9), 90.0)
    # The clock is made again on the ear: U1, a buffer on MIC_VDD, drives both microphones' CLOCK
    # pins, so the clock they see swings to the supply they stand on (VIH at most VDD + 0.3 V,
    # IM67D130A rev 1.00, table 6, page 10), whatever the brain's +3V3 stands at. Its input takes up
    # to 5.5 V whatever its VCC (SN74LVC1G34 SCES519O, section 5.3, page 5). The brain holds PDM_CLK
    # low while its S3 resets (its R9), and with no clock the microphones sleep.
    add("U1", "74xGxx:74LVC1G34", "SN74LVC1G34DBVR", "Package_TO_SOT_SMD:SOT-23-5",
        {"2": "PDM_CLK", "3": "GND", "4": "MIC_CLK", "5": "MIC_VDD"}, bulb.disc_xy(0.0, 5.4), 0.0)  # fmt: skip
    d.no_sim("U1", "a logic buffer: sim/clock_buffer.cir holds its power")
    d.defined_nets["PDM_CLK"] = "the brain's S3 GPIO4 drives it, and the brain's R9, 100k to GND, holds it low in reset"
    add("C2", "Device:C", "100n", C0402, {"1": "MIC_VDD", "2": "GND"}, bulb.disc_xy(2.6, 5.4), 90.0)
    # Each microphone's ring (pad 5, GND) to the F.Cu ground pour: a short track up from the ring,
    # away from the 4 signal pads, to a via. The ring stands 0.68 mm from the part's middle toward
    # -y on the sheet (KiCad's Infineon_PG-LLGA-5-1, turned 90 degrees on B.Cu).
    for x in (-MIC_X, MIC_X):
        cx, cy = bulb.disc_xy(x, 0.0)
        ring = cy - 0.68
        d.track("GND", [(cx, ring - 0.85), (cx, ring - 1.75)], B, width=0.25)
        d.via("GND", cx, ring - 1.75)
    # And each microphone's capacitor (C3, C4) to the pour by its own via, under it on the sheet.
    for ref in ("C3", "C4"):
        gx, gy = pad_at(d, ref, "2")
        d.track("GND", [(gx, gy), (gx, gy + 0.9)], B, width=0.25)
        d.via("GND", gx, gy + 0.9)

    for part in d.parts:
        part.hide_ref = True
    d.text("LARK", X0, Y0 - 5.0, "F.SilkS", 1.0, 0.15)
    for ref in ("MK1", "MK2"):
        d.model(ref, "${KIPRJMOD}/models/im67d130a.wrl", replace=True)  # footprints/make_models.py
    lay_out_schematic(d)
    bulb.fit(d, "ear")
    return d


def pad_at(d, ref: str, number: str) -> tuple[float, float]:
    box = next(b for b in d.pad_boxes() if b.ref == ref and b.number == number)
    return (round((box.x1 + box.x2) / 2, 4), round((box.y1 + box.y2) / 2, 4))


def lay_out_schematic(d) -> None:
    g = 2.54
    table = {"J1": (20, 30, 180), "J2": (20, 40, 180),
             "MK1": (68, 30, 0), "MK2": (68, 46, 0), "C3": (56, 30, 0), "C4": (56, 46, 0), "R1": (84, 40, 0),
             "U1": (40, 50, 0), "C2": (52, 56, 0)}  # fmt: skip
    for part in d.parts:
        x, y, rot = table[part.ref]
        part.sch_at, part.sch_rot = (x * g, y * g), rot
