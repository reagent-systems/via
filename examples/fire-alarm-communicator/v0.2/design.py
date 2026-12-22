"""Herald v0.2: a fire alarm communicator. It sits beside a fire alarm control panel (FACP), takes
the panel's alarm, supervisory and trouble signals, and sends each one to a monitoring station over
LTE-M, with Wi-Fi as the second path.

The hard parts this board takes on, and where each lives:

- Dialer capture. A panel reports by phone: its dialer (a DACT) seizes a line, dials, waits for the
  station's handshake tone, sends a Contact ID message as DTMF digits and waits for the kissoff tone.
  J2 is that phone line. Q3 and Q4 feed it a current-limited 24 V loop, R22 reads the loop current
  (off-hook), and the ESP32 plays the dial tone, the handshake and the kissoff through R25-R27 and
  hears the DTMF digits through C31 and R28 on an ADC pin. When neither path reaches the station,
  the firmware drops the line (LINE_EN low) and the panel reports its own phone-line trouble.
- 3 supervised inputs (J3) for panels that report by relay: each loop ends in a 4.7k resistor at
  the panel's contact, so the ADC tells a closed contact, a normal loop and a cut wire apart.
  `sim/zone_*.cir` hold each window at every corner.
- A trouble output the panel watches (K1): the relay is held on while the communicator is healthy,
  so a dead board, a crash or a lost supply opens it. Both poles run in parallel.
- 2 paths: a Nordic nRF9151 LTE-M SiP (U3) with its nano SIM (J5) and antenna (J4), and the
  ESP32-S3's own Wi-Fi (U5, antenna on its u.FL). The nRF9151's I/O runs from +3V4, so its UART meets
  the ESP32 with no translator.
- Power from the panel's 24 V auxiliary output: J1, a PTC (F1), a TVS (D1) and a series Schottky
  (D2), then a 3 A buck (U1) to 3.6 V for the modem and a 1 A LDO (U2) to 3.43 V. USB (J6) can feed
  the buck through D3 for set-up on the bench.
- The panel's 0 V must not reach the cabinet: a panel reports an earth fault. The 4 mounting holes
  are bare (no copper), and nothing on the board ties GND to them.

    workcenter design design.py --route     # from this folder

Board: 84.4 x 64 mm, 4 layers (F.Cu signal, In1.Cu GND plane, In2.Cu signal, B.Cu signal and GND),
every part on the front. Red solder mask, white legend, ENIG.
"""

from __future__ import annotations

import math
import uuid
from pathlib import Path

import kicadgen

HERE = Path(__file__).resolve().parent

# ---- the board -----------------------------------------------------------------------------------
X0, Y0, X1, Y1 = 100.0, 100.0, 184.4, 164.0
TERM_Y = Y1 - 5.2  # the terminal blocks' pins: the body's front (wire entry) 3.0 mm from the bottom edge, its pin-1 mark inside it


class HeraldDesign(kicadgen.Design):
    """A Design with a coloured stackup (red mask, white legend, ENIG) and silkscreen art: the mark,
    the words, the rules and boxes this file draws (`art`)."""

    art: list = []

    @staticmethod
    def _stackup(copper: list[str], thickness: float = 1.6) -> list:
        node = kicadgen.Design._stackup(copper, thickness)
        Q = kicadgen.Q
        colors = {"F.Mask": "Red", "B.Mask": "Red", "F.SilkS": "White", "B.SilkS": "White"}
        for item in node[1:]:
            if item[0] == "layer" and item[1] in colors:
                item.insert(3, ["color", Q(colors[item[1]])])
            if item[0] == "copper_finish":
                item[1] = Q("ENIG")
        return node

    def _edge_cuts(self, ns: uuid.UUID) -> list:
        return super()._edge_cuts(ns) + [
            self._art_node(item, ns, i) for i, item in enumerate(self.art)
        ]

    @staticmethod
    def _art_node(item: tuple, ns: uuid.UUID, i: int) -> list:
        fmt, Q = kicadgen.fmt, kicadgen.Q
        kind = item[0]
        stroke = ["stroke", ["width", fmt(item[-1])], ["type", "solid"]]
        if kind == "line":
            _, (ax, ay), (bx, by), layer, _w = item
            return ["gr_line", ["start", fmt(ax), fmt(ay)], ["end", fmt(bx), fmt(by)], stroke,
                    ["layer", Q(layer)], ["uuid", kicadgen.uid(ns, f"art/{i}")]]  # fmt: skip
        if kind == "rect":
            _, (ax, ay), (bx, by), layer, fill, _w = item
            return ["gr_rect", ["start", fmt(ax), fmt(ay)], ["end", fmt(bx), fmt(by)], stroke,
                    ["fill", "yes" if fill else "no"], ["layer", Q(layer)], ["uuid", kicadgen.uid(ns, f"art/{i}")]]  # fmt: skip
        if kind == "poly":
            _, pts, layer, fill, _w = item
            return ["gr_poly", ["pts", *[["xy", fmt(x), fmt(y)] for x, y in pts]], stroke,
                    ["fill", "yes" if fill else "no"], ["layer", Q(layer)], ["uuid", kicadgen.uid(ns, f"art/{i}")]]  # fmt: skip
        if kind == "text":
            _, text, (x, y), layer, size, thick, justify, angle, _w = item
            effects = ["effects", ["font", ["size", fmt(size), fmt(size)], ["thickness", fmt(thick)]]]
            just = ([justify] if justify else []) + (["mirror"] if layer.startswith("B.") else [])
            if just:
                effects.append(["justify", *just])
            return ["gr_text", Q(text), ["at", fmt(x), fmt(y), fmt(angle)], ["layer", Q(layer)],
                    ["uuid", kicadgen.uid(ns, f"art/{i}")], effects]  # fmt: skip
        raise ValueError(kind)


# ---- footprints ----------------------------------------------------------------------------------
R0402 = "Resistor_SMD:R_0402_1005Metric"
C0402 = "Capacitor_SMD:C_0402_1005Metric"
R0603 = "Resistor_SMD:R_0603_1608Metric"
C0603 = "Capacitor_SMD:C_0603_1608Metric"
R0805 = "Resistor_SMD:R_0805_2012Metric"
C0805 = "Capacitor_SMD:C_0805_2012Metric"
C1206 = "Capacitor_SMD:C_1206_3216Metric"
C1210 = "Capacitor_SMD:C_1210_3225Metric"
PTC = "Fuse:Fuse_1812_4532Metric"
R2512 = "Resistor_SMD:R_2512_6332Metric"
SMA = "Diode_SMD:D_SMA"
SOD123 = "Diode_SMD:D_SOD-123"
SOT23 = "Package_TO_SOT_SMD:SOT-23"
SOT23_5 = "Package_TO_SOT_SMD:SOT-23-5"
SOT23_6 = "Package_TO_SOT_SMD:SOT-23-6"
LED0603 = "LED_SMD:LED_0603_1608Metric"
BUTTON = "Button_Switch_SMD:SW_SPST_TL3342"  # E-Switch TL3342F160QG
TP = "TestPoint:TestPoint_Pad_D1.0mm"  # a pad for a pogo pin, out of the BOM by its library footprint


def term(n: int) -> str:
    """A METZ CONNECT RT063 (Type 059) 3.5 mm screw terminal of n ways, black, wire entry toward the
    board's bottom edge: P/N 310591xx, xx the ways (Data sheet 310591, version AK)."""
    return f"TerminalBlock_MetzConnect:TerminalBlock_MetzConnect_Type059_RT063{n:02d}HBWC_1x{n:02d}_P3.50mm_Horizontal"


# ---- where things are ----------------------------------------------------------------------------
MDM = (117.0, 111.0)  # U3, the nRF9151 (LGA, 12.6 x 11.6 mm courtyard), turned 180 degrees
SIM = (139.8, 111.8)  # J5, turned so its contacts face the modem's USIM pins
ESP = (159.4, 112.8)  # U5, the ESP32-S3-MINI-1U
# Pin 1 of each field connector: equal gaps between the bodies, and an equal margin at each end.
J_PWR, J_LINE, J_TAMPER, J_IN, J_OUT = 110.0, 122.6, 135.2, 147.8, 167.4
LABEL_Y = TERM_Y - 4.6  # the terminals' names
LEDS_X = 171.4
LED_Y = [109.6, 112.1, 114.6, 117.1, 119.6]


def build() -> kicadgen.Design:
    d = HeraldDesign(
        name="herald",
        namespace=uuid.UUID("69541661-a090-4f85-b7f9-284b36c69012"),
        outline=(X0, Y0, X1, Y1),
        corner_radius=3.0,
        sheet="A1",
        copper_layers=4,
        plane_layers=("In1.Cu",),
        track_width=0.2,
        clearance=0.15,
        via_size=0.5,
        via_drill=0.3,
    )
    d.art = []
    d.power_nets = {
        "GND": "GND",
        "VIN": "+24V",
        "+3V6": "VCC",
        "+3V4": "VDD",
        "VBUS": "VBUS",
    }
    # No power-output pin drives these: GND and VIN come in on J1 (VIN through D2), VBUS on J6, and the
    # buck's inductor makes +3V6. +3V4 is U2's output, a power output.
    d.flagged_nets = ["GND", "VIN", "VBUS", "+3V6"]
    d.net_classes = {
        "power": {
            "width": 0.5,
            "clearance": 0.15,
            "via": 0.6,
            "via_drill": 0.3,
            "nets": ["VFACP", "VIN_F", "VIN", "VBUS", "+3V6", "SW_BUCK"],
        },
        "rail": {"width": 0.3, "clearance": 0.15, "via": 0.5, "via_drill": 0.3, "nets": ["+3V4", "SIM_VCC"]},
        # The phone line and the relay's contacts leave the board: 0.3 mm apart for 30 V and a surge.
        "line": {
            "width": 0.4,
            "clearance": 0.3,
            "via": 0.6,
            "via_drill": 0.3,
            "nets": ["RING", "FEED_E", "TRBL_C", "TRBL_NC", "TRBL_NO"],
        },
        # TIP, before and after F2, is clamped by D4 (TVS3300, at most 40 V at 35 A, SLVSDO2C 7.6): 0.2 mm,
        # the gap TI's own DRV package keeps between D4's TIP pads and its ground pad.
        "clamped": {"width": 0.4, "clearance": 0.2, "via": 0.6, "via_drill": 0.3, "nets": ["TIP_EXT", "TIP"]},
        # 50 ohm microstrip over In1.Cu (0.21 mm of 7628 prepreg, er 4.5): 0.35 mm. 0.15 mm apart: the
        # nRF9151's ANT pad stands 0.2 mm from its ground pads (0.5 mm pitch, 0.3 mm pads, Nordic's land).
        "rf": {"width": 0.35, "clearance": 0.15, "via": 0.5, "via_drill": 0.3, "nets": ["ANT_MAIN"]},
    }
    d.rules = {"min_text_height": 0.7, "min_text_thickness": 0.12}
    # 3 keep-outs: the strip under the terminals' names on F.Cu (`terminal names`), and the mark and the
    # name on B.Cu (`the mark on the back`, `the name on the back`). Each bans tracks on its layer and
    # vias on every layer; a pad inside one is reached from its own face outside it (P3 step 4).
    d.zone("GND", layers=("In1.Cu",), connect="solid")
    d.zone("GND", layers=("F.Cu", "B.Cu"), connect="solid")

    grid = iter(range(10_000))

    def sch() -> tuple[float, float]:
        k = next(grid)
        return (25.4 + 25.4 * (k % 30), 25.4 + 25.4 * (k // 30))

    def add(ref, lib, value, fp, at, nets, rot=0.0):
        return d.add(ref, lib, value, fp, sch_at=sch(), pcb_at=at, pcb_rot=rot, nets=nets)

    def r(ref, value, a, b, at, rot=0.0, fp=R0402):
        return add(ref, "Device:R", value, fp, at, {"1": a, "2": b}, rot)

    def c(ref, value, a, at, rot=0.0, b="GND", fp=C0402):
        return add(ref, "Device:C", value, fp, at, {"1": a, "2": b}, rot)

    def label(text, x, y, size=0.8, justify=None, layer="F.SilkS", thick=0.13, angle=0.0):
        d.art.append(("text", text, (x, y), layer, size, thick, justify, angle, thick))

    def box(ax, ay, bx, by, w=0.15, layer="F.SilkS"):
        d.art.append(("rect", (ax, ay), (bx, by), layer, False, w))

    def line(a, b, w=0.15, layer="F.SilkS"):
        d.art.append(("line", a, b, layer, w))

    def poly(pts, layer="F.SilkS", fill=True, w=0.1):
        d.art.append(("poly", pts, layer, fill, w))

    def flame(cx, cy, h, layer="F.SilkS"):
        """The mark, h tall, centred on (cx, cy): a flame's outline with its inner tongue filled."""
        outer = [(0.0, 0.0), (0.14, 0.02), (0.28, 0.08), (0.38, 0.20), (0.41, 0.36), (0.36, 0.52), (0.26, 0.66),
                 (0.18, 0.78), (0.13, 0.90), (0.10, 1.0), (-0.02, 0.90), (-0.14, 0.80), (-0.27, 0.68),
                 (-0.37, 0.54), (-0.41, 0.38), (-0.38, 0.20), (-0.28, 0.08), (-0.14, 0.02)]  # fmt: skip
        tongue = [(0.0, 0.07), (0.08, 0.09), (0.15, 0.17), (0.17, 0.30), (0.11, 0.44), (0.04, 0.56), (-0.06, 0.44),
                  (-0.15, 0.31), (-0.16, 0.18), (-0.08, 0.09)]  # fmt: skip

        def at(pts):
            return [(round(cx + x * h, 3), round(cy + (0.5 - y) * h, 3)) for x, y in pts]

        poly(at(outer), layer, False, 0.32)
        poly(at(tongue), layer, True, 0.05)

    # ---- power in: J1, F1, D1, D2, then the buck (U1) to +3V6 and the LDO (U2) to +3V4 ----------
    # 3 ways: +24 V and 2 of the panel's 0 V, so a common for the inputs or a shield lands beside the supply.
    add("J1", "Connector_Generic:Conn_01x03", "24V IN", term(3), (J_PWR, TERM_Y), {"1": "VFACP", "2": "GND", "3": "GND"})
    add("F1", "Device:Polyfuse", "0.75A 33V", PTC, (J_PWR, 150.0), {"1": "VFACP", "2": "VIN_F"}, 90)
    # D2 first: it keeps a supply wired backwards off everything, D1 included. D1 (TI TVS3300, 33 V
    # working, a flat clamp near 38 V at 35 A, SLVSDO2C) then clamps a surge on VIN; it never stands
    # forward, so its 500 mA DC forward limit (7.1, page 5) is never asked of it.
    add("D2", "Diode:SS36", "SS36", SMA, (J_PWR, 143.4), {"1": "VIN", "2": "VIN_F"}, 270)
    add("D1", "Power_Protection:TVS3300DRV", "TVS3300", "Package_SON:WSON-6-1EP_2x2mm_P0.65mm_EP1x1.6mm",
        (J_PWR + 4.2, 150.0), {"4": "VIN", "5": "VIN", "6": "VIN", "1": "GND", "2": "GND", "3": "GND", "7": "GND"}, 270)
    # 2 ceramic 4.7u 50V at the buck's input (C1, C2): no electrolytic, whose maker's sheet this
    # machine could not fetch; D1 clamps what the panel's cable brings.
    add("C1", "Device:C", "4.7u 50V", C1210, (104.6, 144.6), {"1": "VIN", "2": "GND"}, 270)
    add("C2", "Device:C", "4.7u 50V", C1210, (111.4, 136.8), {"1": "VIN", "2": "GND"}, 270)
    U1 = (117.0, 137.0)
    # EN tied to VIN: the buck starts at its own 3.8 V minimum, which lets USB's 5 V run it too.
    add("U1", "Regulator_Switching:LMR33630ADDA", "LMR33630A", "Package_SO:HSOP-8-1EP_3.9x4.9mm_P1.27mm_EP2.41x3.1mm",
        U1, {"1": "GND", "2": "VIN", "3": "VIN", "5": "FB", "6": "VCC_BUCK", "7": "BOOT", "8": "SW_BUCK", "9": "GND"})  # fmt: skip
    # 4 x 3 ground vias under its pad to In1.Cu and the back's pour: TI's least (SNVSAN3F, 10.1,
    # page 34, 10 mil vias), and what its 2s2p RthetaJA stands on. Filled and capped,
    # and 0.15 mm below the pad's middle, clear of the back's second note.
    for vx in (-0.9, -0.3, 0.3, 0.9):
        for vy in (-0.85, 0.15, 1.15):
            d.via("GND", round(U1[0] + vx, 3), round(U1[1] + vy, 3), 0.5, 0.3)
    c("C3", "100n", "BOOT", (121.4, 135.8), 90, b="SW_BUCK")
    c("C4", "1u", "VCC_BUCK", (121.4, 138.2), 90)
    # 3.6 V out: FB is 1.0 V (LMR33630 datasheet 7.5), so R1/R2 = 2.61 (100k over 38.3k). The nRF9151
    # takes 3.0 to 5.5 V on VDD (Product Specification v1.1, table 61); 3.6 V keeps U2's drop, and so its
    # heat, low.
    r("R1", "100k", "+3V6", "FB", (118.0, 141.2))
    r("R2", "38.3k", "FB", "GND", (118.0, 142.4))
    add("L1", "Device:L", "10u", "Inductor_SMD:L_Coilcraft_XAL6060-XXX", (126.0, 136.6), {"1": "SW_BUCK", "2": "+3V6"})
    c("C5", "22u", "+3V6", (131.2, 134.8), 90, fp=C0805)
    c("C6", "22u", "+3V6", (131.2, 138.6), 90, fp=C0805)
    # VIN read by the ESP32: 28 V reads 2.55 V.
    r("R3", "100k", "VIN", "VSENSE", (114.0, 141.2))
    r("R4", "10k", "VSENSE", "GND", (114.0, 142.4))
    U2 = (153.0, 137.6)
    # TI TLV75901P (adjustable, 1 A, WSON) set to 3.43 V: VOUT = 0.55 V x (1 + R53 / R54) (SBVS352A,
    # 8.1.1, equation 2). Its +/-1.5 % and the 2 resistors' 1 % keep the rail between 3.32 and 3.54 V,
    # so the ESP32's USB pins (VDD + 0.3 V) take USB's 3.6 V and its VDD stays under 3.6 V. KiCad's
    # TLV75801PDRV symbol: the TLV758P and TLV759P share the DRV pinout (OUT 1, FB 2, GND 3, EN 4,
    # DNC 5, IN 6).
    add("U2", "Regulator_Linear:TLV75801PDRV", "TLV75901P", "Package_SON:WSON-6-1EP_2x2mm_P0.65mm_EP1x1.6mm", U2,
        {"6": "+3V6", "3": "GND", "7": "GND", "4": "+3V6", "1": "+3V4", "2": "FB_LDO"})
    # Ground vias above and below U2, none under its pad: TI asks for them round the DRV package and
    # not beneath it (SBVS352A, 10.1, page 22). Each row stands between 2 lines of the back's notes.
    for vx in (-0.35, 0.35):
        for vy in (-1.375, 2.125):
            d.via("GND", round(U2[0] + vx, 3), round(U2[1] + vy, 3), 0.5, 0.3)
    c("C7", "1u", "+3V6", (U2[0] - 3.0, U2[1]), 90)
    c("C8", "10u", "+3V4", (U2[0] + 3.2, U2[1]), 90, fp=C0603)
    r("R53", "52.3k", "+3V4", "FB_LDO", (U2[0] - 2.4, U2[1] - 2.0))
    r("R54", "10k", "FB_LDO", "GND", (U2[0] - 2.4, U2[1] + 2.0))

    # ---- the modem: Nordic nRF9151 (U3), its supply, its reset, the SIM -------------------------
    # The nRF9151 SiP (LTE-M, nRF9151 Product Specification v1.1) runs Nordic's Serial LTE Modem
    # firmware and takes AT commands over a UART. Its GPIOs run from VDD_GPIO, 1.7 to 3.6 V (table 61,
    # page 525), so VDD_GPIO is +3V4 and the UART meets the ESP32 straight: no translator. VDD takes 3.0
    # to 5.5 V (table 61): +3V6. Turned 180 degrees: ANT (pad 35) faces J4 at the top edge, the SIM pads
    # (16 to 19) and VDD (14) face J5 and the supply on the right.
    gnd = ["1", "7", "13", "15", "20", "25", "30", "34", "36", "38", "39", "40", "41", "43", "46", "51", "55",
           "60", "66", "71", "76", *map(str, range(105, 114))]  # fmt: skip
    add("U3", "MCU_Nordic:nRF9151-LAxx", "nRF9151", "Package_LGA:Nordic_nRF9151-LAxx_LGA-80-33EP_12.1x11.1mm_P0.5mm",
        MDM, {**{p: "GND" for p in gnd}, "14": "+3V6", "65": "+3V4", "10": "MDM_EN", "9": "MDM_RESET",
              "24": "MDM_DEC0", "3": "MDM_SWDCLK", "4": "MDM_SWDIO",
              "67": "ESP_RXD", "68": "ESP_TXD", "69": "MDM_STATUS", "70": "MDM_RI", "72": "MDM_WAKE",
              "19": "SIM_VCC", "16": "SIM_RST_M", "17": "SIM_IO_M", "18": "SIM_CLK_M", "35": "ANT_MAIN"},
        180)  # fmt: skip
    mx, my = MDM
    # Ground vias between the module's big ground pads, to In1.Cu and the back's pour: GND is its "main
    # thermal dissipation path" and Nordic asks for "as many ground vias as possible" (Hardware Design
    # Guidelines 3.3, page 17). They stand in the gaps of the 9 pads, none in a pad's solder.
    for vx in (-1.425, 1.425):
        for k in range(11):
            d.via("GND", round(mx + vx, 3), round(my - 4.1 + 0.82 * k, 3), 0.5, 0.3)
    for vy in (-1.4, 1.4):
        for vx in (-3.3, -2.6, -0.4, 0.4, 2.6, 3.3):
            d.via("GND", round(mx + vx, 3), round(my + vy, 3), 0.5, 0.3)
    # VDD (pad 14): Nordic's input filter (nRF9151 Hardware Design Guidelines, 3.1, table 1): 2 x 1u,
    # a bulk and 10u. The bulk is a 100u 10V X5R ceramic (Murata GRM32ER61A107ME20) on a 1210 land; FB1,
    # the ferrite Nordic draws, is left out: Murata's sheet for it refused this machine (README).
    add("C9", "Device:C", "100u 10V", C1210, (mx + 11.4, my - 6.8), {"1": "+3V6", "2": "GND"}, 90)
    c("C10", "1u", "+3V6", (mx + 7.4, my - 3.6), 90)
    c("C11", "1u", "+3V6", (mx + 8.5, my - 3.6), 90)
    c("C12", "10u", "+3V6", (mx + 7.8, my - 6.4), 90, fp=C0603)
    # ENABLE (pad 10) held high from VDD through R5 with its own capacitor (3.4): the module stays on,
    # since ENABLE low with VDD_GPIO up leaks mA into VDD_GPIO (table 3, page 19); RESET is the control.
    r("R5", "10k", "+3V6", "MDM_EN", (mx + 7.4, my + 0.6), 90)
    c("C33", "100n", "MDM_EN", (mx + 8.5, my + 0.6), 90)
    # VDD_GPIO (pad 65): 4.7u and 100n (table 1, C5 and C6), on the module's lower side.
    c("C13", "4.7u", "+3V4", (mx - 3.6, my + 7.6), 90, fp=C0603)
    c("C14", "100n", "+3V4", (mx - 2.3, my + 7.6), 90)
    # DEC0 (pad 24): the internal PMU's 4.7u (3.8; table 1, C7).
    c("C15", "4.7u", "MDM_DEC0", (mx + 3.25, my - 7.4), 0, fp=C0603)
    # nRESET (pad 9): a 13k pull-up inside to 2.2 V and no pull-up outside allowed (3.9); 1k in series and
    # 100n beside the pad, as 3.9 asks. Q2 (onsemi NTR4003N, specified at VGS 2.5 V) pulls it low from
    # RESET_CTL; R8 holds its gate low in reset.
    r("R56", "1k", "RESET_D", "MDM_RESET", (mx + 8.4, my + 3.6), 0, fp=R0603)
    c("C16", "100n", "MDM_RESET", (mx + 8.4, my + 5.2), 0)
    add("Q2", "Transistor_FET:BSS138", "NTR4003N", SOT23, (mx + 9.0, my + 9.0), {"1": "RESET_B", "2": "GND", "3": "RESET_D"}, 90)
    r("R7", "4.7k", "RESET_CTL", "RESET_B", (mx + 11.8, my + 8.4), 90)
    r("R8", "47k", "RESET_B", "GND", (mx + 13.0, my + 8.4), 90)
    # J4 straight above ANT (pad 35), its centre pin toward the pad: a short 50 ohm feed (the rf class).
    pad_ant = (mx - 2.25, my - 5.125)
    add("J4", "Connector:Conn_Coaxial", "LTE", "Connector_Coaxial:U.FL_Hirose_U.FL-R-SMT-1_Vertical",
        (pad_ant[0], 102.4), {"1": "ANT_MAIN", "2": "GND"}, 90)  # fmt: skip
    d.track("ANT_MAIN", [pad_ant, (pad_ant[0], 102.4 + 1.525)], "F.Cu")
    # SWD for the Serial LTE Modem firmware, programmed once in production: 5 pads for a pogo fixture
    # (3.10): SWDIO, SWDCLK, nRESET, VDD_GPIO and GND.
    for k, (ref, net) in enumerate((("TP1", "MDM_SWDIO"), ("TP2", "MDM_SWDCLK"), ("TP3", "MDM_RESET"),
                                    ("TP4", "+3V4"), ("TP5", "GND"))):  # fmt: skip
        add(ref, "Connector:TestPoint", net, TP, (104.6 + 2.4 * k, 125.4), {"1": net})

    # ---- the nano SIM (J5) on the modem's SIM pins ----------------------------------------------
    add("J5", "Connector:SIM_Card_Shielded", "nano SIM", "Connector_Card:nanoSIM_Hinged_CUI_NSIM-2-C", SIM,
        {"1": "SIM_VCC", "2": "SIM_RST", "3": "SIM_CLK", "5": "GND", "7": "SIM_IO", "SH": "GND"}, 90)  # fmt: skip
    sx, sy = SIM
    for k, (ref, a, b) in enumerate((("R9", "SIM_RST_M", "SIM_RST"), ("R10", "SIM_CLK_M", "SIM_CLK"),
                                     ("R11", "SIM_IO_M", "SIM_IO"))):  # fmt: skip
        r(ref, "22", a, b, (sx - 9.3, sy - 2.0 + 1.2 * k))
    r("R12", "10k", "SIM_IO_M", "SIM_VCC", (sx - 9.3, sy + 1.6))
    c("C17", "100n", "SIM_VCC", (sx - 9.3, sy + 2.8))
    # TI TPD4E05U06 (USON-10): 4 clamps to GND, 5.5 V working, rated over the free air to 125 C; Nordic
    # asks for ESD diodes on the 4 SIM lines with a user's slot (3.11).
    add("U6", "Power_Protection:TPD4E05U06DQA", "TPD4E05U06", "Package_SON:USON-10_2.5x1.0mm_P0.5mm", (143.0, 121.4),
        {"1": "SIM_VCC", "2": "SIM_RST", "4": "SIM_CLK", "5": "SIM_IO", "3": "GND", "8": "GND"})  # fmt: skip
    for k, net in enumerate(("SIM_RST", "SIM_IO", "SIM_CLK")):
        c(f"C{18 + k}", "33p", net, (146.6, 120.2 + 1.2 * k), 0)
    # ---- the ESP32-S3 (U5): Wi-Fi, the CPU, USB --------------------------------------------------
    ex, ey = ESP
    esp = {
        "3": "+3V4", "45": "EN", "4": "IO0", "7": "IO3",
        "5": "ZONE1_ADC", "6": "ZONE2_ADC", "8": "ZONE3_ADC", "9": "LOOP_ADC", "10": "VSENSE", "11": "DTMF_ADC",
        "12": "MDM_WAKE", "13": "RESET_CTL", "14": "ESP_TXD", "15": "ESP_RXD",
        "16": "MDM_STATUS", "17": "MDM_RI", "18": "TONE", "19": "LINE_EN", "20": "RELAY_DRV", "21": "TAMPER",
        "23": "USB_DN", "24": "USB_DP",
        "31": "LED_CELL", "32": "LED_WIFI", "33": "LED_ALARM", "34": "LED_TRBL", "35": "BTN_TEST",
    }  # fmt: skip
    for p in ["1", "2", "42", "43", *map(str, range(46, 66))]:
        esp[p] = "GND"
    add("U5", "RF_Module:ESP32-S3-MINI-1U", "ESP32-S3-MINI-1U", "RF_Module:ESP32-S2-MINI-1U", ESP, esp)
    c("C21", "10u", "+3V4", (ex - 5.0, ey - 9.6), 0, fp=C0603)
    c("C22", "100n", "+3V4", (ex - 7.6, ey - 9.6), 0)
    r("R13", "10k", "EN", "+3V4", (ex + 9.0, ey - 6.2), 90)
    c("C23", "1u", "EN", (ex + 10.2, ey - 6.2), 90)
    r("R14", "10k", "IO0", "+3V4", (ex - 9.0, ey - 3.6), 90)
    # GPIO3 is a strapping pin with no internal pull and must not float (datasheet v1.7, 4.4).
    r("R17", "10k", "IO3", "GND", (ex - 10.2, ey - 3.6), 90)

    # USB-C (J6) on the right edge, for set-up and firmware; D3 lets it run the buck.
    # A through-hole receptacle: an installer's cable gets pulled. Its front line (the footprint's
    # silk) stands at the board's edge, so no legend is clipped by it; its pins are 0.15 mm apart,
    # which sets the power class's clearance.
    J6 = (X1 - 8.85, 131.0)  # the receptacle's front line on its silk at the board's edge
    usb = {"A4": "VBUS", "A9": "VBUS", "B4": "VBUS", "B9": "VBUS", "A1": "GND", "A12": "GND", "B1": "GND",
           "B12": "GND", "SH": "GND", "A5": "CC1", "B5": "CC2", "A6": "USB_DP", "B6": "USB_DP",
           "A7": "USB_DN", "B7": "USB_DN"}  # fmt: skip
    add("J6", "Connector:USB_C_Receptacle_USB2.0_16P", "USB-C",
        "Connector_USB:USB_C_Receptacle_GCT_USB4085", J6, usb, 90)  # fmt: skip
    # R15 (CC1) and R16 (CC2) side by side above the receptacle, clear of its body.
    r("R15", "5.1k", "CC1", "GND", (173.4, 124.2), 90)
    r("R16", "5.1k", "CC2", "GND", (172.2, 124.2), 90)
    # By hand: CC1 straight down from R15 and across into J6.A5, between D+ (A6) above and VBUS (A4)
    # below. Left to the router, D+ walled A5 in (round 6).
    d.track("CC1", [(173.4, 124.71), (173.4, 129.3), (J6[0], 129.3)], "F.Cu")
    # TI TPD2E2U06 (SC-70): D+ and D- each clamped to GND, 5.5 V working.
    add("U7", "Power_Protection:TPD2E2U06DCK", "TPD2E2U06", "Package_TO_SOT_SMD:SOT-323_SC-70", (173.0, 131.6),
        {"1": "USB_DP", "2": "USB_DN", "3": "GND"}, 90)  # fmt: skip
    # Vishay VS-30BQ060-M3 (60 V, 3 A, SMC): the buck takes up to 0.88 A from 4 V on USB alone with the
    # modem at its greatest, and the panel's 28.1 V stands across it the other way, under NASA's 70 % of
    # its 60 V. Its 0.58 V on 46 C/W keeps it at 97 C where the SS36's 0.75 V on 55 C/W reached 123 C.
    add("D3", "Device:D_Schottky", "VS-30BQ060", "Diode_SMD:D_SMC", (166.9, 133.8), {"1": "VIN", "2": "VBUS"}, 0)

    # ---- the phone line: protection, loop sense and AC load, the feed, the switch ---------------
    add("J2", "Connector_Generic:Conn_01x02", "PHONE", term(2), (J_LINE, TERM_Y), {"1": "TIP_EXT", "2": "RING"})
    add("F2", "Device:Polyfuse", "0.1A 60V", PTC, (J_LINE, 150.4), {"1": "TIP_EXT", "2": "TIP"}, 90)
    # RING returns through R22: 24 mA off hook reads 1.1 V.
    r("R22", "47", "RING", "GND", (J_LINE + 3.5, 151.0), 90, fp=R0805)
    # Flat, above the strip kept for the terminals' names, between R22 and R19.
    # TI TVS3300: TIP stands from 0 to the feed's 28.1 V, under its 33 V working voltage; a surge
    # either way is clamped (forward by its body diode, 50 A 8/20 us, SLVSDO2C 7.1, page 5).
    add("D4", "Power_Protection:TVS3300DRV", "TVS3300", "Package_SON:WSON-6-1EP_2x2mm_P0.65mm_EP1x1.6mm",
        (130.6, 149.8), {"4": "TIP", "5": "TIP", "6": "TIP", "1": "GND", "2": "GND", "3": "GND", "7": "GND"}, 0)
    r("R23", "10k", "RING", "LOOP_ADC", (125.4, 146.8), 0)
    c("C24", "10n", "LOOP_ADC", (124.5, 143.4), 0)  # above the serial box's keep-out: its via goes beside it
    # The line's AC load: 620 ohm through 2.2 uF across TIP and RING.
    r("R24", "620", "TIP", "TERM_AC", (121.6, 144.4), 0, fp=R0805)
    add("C25", "Device:C", "2.2u 50V", C1206, (121.6, 141.6), {"1": "TERM_AC", "2": "RING"}, 0)
    # The feed: Q3 passes the loop current, Q4 limits it to ~0.65 V / 27 ohm = 24 mA. Q5 (LINE_EN)
    # turns the line on; R21 holds it off in reset.
    # R52 (330, 2 W) in Q3's collector takes 10.5 V of the drop at 31.8 mA, and R58 (620, 2 W) across
    # Q3 shares the rest: whatever the line's load, Q3 takes at most (31.8 mA)^2 x 620 / 4 = 0.157 W, at
    # half R58's current (sim/feed_heat.cir). Q7 (an MMBT3906, as Q4) switches the whole feed, R58
    # included, from the same FEED_ON: R60 (24k) gives it 0.62 mA of base current from the panel's least
    # input, which its least gain, 60 at 50 mA and VCE 1 V (MMBT3906LT1/D, page 2), turns into 37 mA, over
    # the loop's greatest 31.8 mA: it stands at 1 V or less. R59 holds it off while Q5 is off.
    add("Q3", "Transistor_BJT:BCP53", "BCP53", "Package_TO_SOT_SMD:SOT-223", (131.6, 144.2),
        {"1": "FEED_B", "2": "FEED_C", "3": "FEED_E", "4": "FEED_C"}, 180)  # fmt: skip
    r("R52", "330 2W", "FEED_C", "TIP", (139.2, 137.6), 0, fp=R2512)
    r("R58", "620 2W", "FEED_E", "FEED_C", (137.2, 128.4), 0, fp=R2512)
    r("R18", "27", "FEED_TOP", "FEED_E", (138.4, 141.2), 0, fp=R0805)
    add("Q4", "Transistor_BJT:MMBT3906", "MMBT3906", SOT23, (138.4, 144.2), {"1": "FEED_E", "2": "FEED_TOP", "3": "FEED_B"}, 0)
    r("R42", "47k", "FEED_B", "FEED_TOP", (141.0, 144.2), 90)  # Q3 off while Q5 is off
    add("Q7", "Transistor_BJT:MMBT3906", "MMBT3906", SOT23, (145.0, 139.6), {"1": "FEED_G", "2": "VIN", "3": "FEED_TOP"}, 0)
    r("R59", "47k", "VIN", "FEED_G", (143.6, 143.4), 90)
    r("R60", "24k", "FEED_G", "FEED_ON", (145.2, 143.4), 90, fp=R0805)
    r("R19", "16k", "FEED_B", "FEED_ON", (135.0, 150.0), 90, fp=R0603)  # 49.9 mW at 28.1 V; Q3's drive from 16.25 V (sim/loop_feed.cir)
    add("Q5", "Transistor_FET:BSS138", "BSS138", SOT23, (138.4, 150.0), {"1": "LINE_EN_B", "2": "GND", "3": "FEED_ON"}, 0)
    # R20, R43 and R21, R44 stand in 2 columns beside Q5.
    r("R20", "4.7k", "LINE_EN", "LINE_EN_B", (141.0, 149.4), 90)
    r("R21", "100k", "LINE_EN_B", "GND", (142.2, 149.4), 90)
    # Tones out: the LEDC PWM through 2 RC poles (2.3 kHz each), then onto TIP through C28 and R27.
    # Low impedances: with 10k and 10n the line's load took the tone down to -33 dBm (sim/tone_out.cir).
    r("R25", "1k", "TONE", "TONE_1", (134.6, 131.6), 0)
    c("C26", "68n", "TONE_1", (134.6, 132.8), 0)
    r("R26", "1k", "TONE_1", "TONE_2", (134.6, 134.0), 0)
    c("C27", "68n", "TONE_2", (134.6, 135.2), 0)
    c("C28", "1u 50V", "TONE_2", (137.2, 133.4), 90, b="TONE_AC", fp=C0805)
    r("R27", "470", "TONE_AC", "TIP", (139.4, 133.4), 90, fp=R0603)
    # DTMF in: TIP through C29 and R28 onto a mid-scale bias (R29, R30), clamped by D5.
    c("C29", "100n 50V", "TIP", (141.4, 133.4), 90, b="DTMF_AC", fp=C0603)
    r("R28", "22k", "DTMF_AC", "DTMF_ADC", (143.0, 133.4), 90)
    # R29 110k over R30 100k: the bias at 1.63 V, the middle of the ADC's 0 to 3.1 V, from +3V4's 3.43 V.
    r("R29", "110k", "+3V4", "DTMF_ADC", (144.2, 133.4), 90)
    r("R30", "100k", "DTMF_ADC", "GND", (145.4, 133.4), 90)
    add("D5", "Diode:BAV99", "BAV99", SOT23, (148.6, 133.4), {"1": "GND", "2": "+3V4", "3": "DTMF_ADC"}, 0)

    # ---- the supervised inputs (J3): pull-up, series R, filter; U8 clamps the field wiring -------
    add("J3", "Connector_Generic:Conn_01x04", "INPUTS", term(4), (J_IN, TERM_Y),
        {"1": "Z1_EXT", "2": "Z2_EXT", "3": "Z3_EXT", "4": "GND"})  # fmt: skip
    add("U8", "Power_Protection:TPD4E05U06DQA", "TPD4E05U06", "Package_SON:USON-10_2.5x1.0mm_P0.5mm", (J_IN + 5.2, 151.6),
        {"1": "Z1_EXT", "2": "Z2_EXT", "4": "Z3_EXT", "5": "TAMPER_EXT", "3": "GND", "8": "GND"})  # fmt: skip
    for k in range(3):
        n = k + 1
        x = J_IN + 3.5 * k
        r(f"R{31 + 4 * k}", "100", f"Z{n}_EXT", f"ZONE{n}", (x, 147.6), 90, fp=R0603)
        r(f"R{32 + 4 * k}", "4.7k", "+3V4", f"ZONE{n}", (x - 0.6, 144.0), 90)
        r(f"R{33 + 4 * k}", "10k", f"ZONE{n}", f"ZONE{n}_ADC", (x + 0.6, 144.0), 90)
        c(f"C{30 + k}", "10n", f"ZONE{n}_ADC", (x + 0.6, 141.6), 90)
    # The cabinet's tamper switch (closed while the door is shut) on J8, a screw terminal in the row
    # beside the inputs: the switch arrives on bare wire, and U8 clamps its line too.
    add("J8", "Connector_Generic:Conn_01x02", "TAMPER", term(2), (J_TAMPER, TERM_Y), {"1": "TAMPER_EXT", "2": "GND"})
    r("R43", "1k", "TAMPER_EXT", "TAMPER", (141.0, 152.4), 90)
    r("R44", "10k", "TAMPER", "+3V4", (142.2, 152.4), 90)

    # ---- the trouble relay (K1), held on while healthy -------------------------------------------
    add("J7", "Connector_Generic:Conn_01x03", "TROUBLE", term(3), (J_OUT, TERM_Y),
        {"1": "TRBL_NC", "2": "TRBL_C", "3": "TRBL_NO"})  # fmt: skip
    K1 = (169.0, 143.0)
    add("K1", "Relay:Omron_G6K-2", "G6K-2F-Y 3V", "Relay_SMD:Relay_DPDT_Omron_G6K-2F-Y", K1,
        {"A1": "+3V4", "A2": "RELAY_COIL", "11": "TRBL_C", "21": "TRBL_C", "12": "TRBL_NC", "22": "TRBL_NC",
         "14": "TRBL_NO", "24": "TRBL_NO"}, 90)  # fmt: skip
    # The driver beside the coil: Q6's drain next to A2.
    add("Q6", "Transistor_FET:BSS138", "NTR4003N", SOT23, (161.7, 141.1), {"1": "RELAY_G", "2": "GND", "3": "RELAY_COIL"}, 0)
    r("R45", "100", "RELAY_DRV", "RELAY_G", (158.3, 139.9), 90)
    r("R46", "100k", "RELAY_G", "GND", (158.3, 142.2), 90)
    add("D6", "Diode:1N4148W", "1N4148W", SOD123, (158.2, 136.4), {"1": "+3V4", "2": "RELAY_COIL"}, 90)
    # By hand: K1's C and NO contacts (pads 11 and 14) straight down to J7's pins 2 and 3. The router
    # found no way for NO past the strip under the terminals' names, and took C round the label; each
    # piece was probed clear (`workcenter inspect probe`) on the routed board: the front to a via
    # clear of the legend, then In2.Cu under both faces' words.
    for net, dx, pin in (("TRBL_C", 1.6, 3.5), ("TRBL_NO", 3.8, 7.0)):
        pad, to = (K1[0] + dx, K1[1] + 3.5), (J_OUT + pin, TERM_Y)
        via_at = (pad[0], 149.6)
        d.track(net, [pad, via_at], "F.Cu")
        d.via(net, *via_at)
        d.track(net, [via_at, to], "In2.Cu")

    # ---- the status column, the buttons ---------------------------------------------------------
    # Kingbright APT1608: its sheet prints the junction's limit (110 C) and RthJA (510 C/W).
    leds = [("D7", "POWER", "APT1608SGC", None), ("D8", "CELL", "APT1608SGC", "LED_CELL"),
            ("D9", "WI-FI", "APT1608SGC", "LED_WIFI"), ("D10", "ALARM", "APT1608SURCK", "LED_ALARM"),
            ("D11", "TROUBLE", "APT1608SYCK", "LED_TRBL")]  # fmt: skip
    for k, (ref, name, colour, net) in enumerate(leds):
        y = LED_Y[k]
        a = f"{ref}_A"
        add(ref, "Device:LED", colour, LED0603, (LEDS_X, y), {"1": "GND", "2": a}, 180)
        r(f"R{47 + k}", "1k", net or "+3V4", a, (LEDS_X - 3.0, y), 0)
        # The name on the far side of the light, where no track runs (the keep-out below).
        label(name, LEDS_X + 2.2, y, 1.0, "left", thick=0.15)
    # R57 (1k) between GPIO39 and the button: the pin never meets the switch's short to GND straight.
    add("SW1", "Switch:SW_Push", "TEST", BUTTON, (179.4, 139.8), {"1": "BTN_SW", "2": "GND"})
    r("R57", "1k", "BTN_TEST", "BTN_SW", (175.2, 144.4), 0)
    add("SW2", "Switch:SW_Push", "RESET", BUTTON, (179.4, 148.4), {"1": "EN", "2": "GND"})
    label("TEST", 179.4, 135.6, 1.0, thick=0.15)
    label("RESET", 179.4, 144.2, 1.0, thick=0.15)
    # No copper on the face under the lights' and the buttons' names.
    for x0, y0, x1, y1, what in ((173.2, 108.6, 180.9, 120.6, "the lights' names"),
                                 (177.4, 134.9, 181.4, 136.3, "TEST"), (177.4, 143.5, 181.4, 144.9, "RESET")):  # fmt: skip
        d.keepout([(x0, y0), (x1, y0), (x1, y1), (x0, y1)], layers=("F.Cu",), name=what)

    # ---- the mounting holes: bare, so the panel's 0 V never meets the cabinet; fiducials ----------
    for k, (hx, hy) in enumerate(((X0 + 3.8, Y0 + 3.8), (X1 - 3.8, Y0 + 3.8), (X0 + 3.8, Y1 - 3.8), (X1 - 3.8, Y1 - 3.8))):
        add(f"H{k + 1}", "Mechanical:MountingHole", "M3", "MountingHole:MountingHole_3.2mm_M3", (hx, hy), {})
    # 3 fiducials for the pick and place: the nRF9151's 0.5 mm LGA wants them.
    for k, at in enumerate(((105.0, 109.4), (175.0, 106.6), (177.8, 153.6))):
        add(f"FID{k + 1}", "Mechanical:Fiducial", "Fiducial", "Fiducial:Fiducial_1mm_Mask2mm", at, {})

    # ---- the legend -----------------------------------------------------------------------------
    def terminal_names(x, names, pitch=3.5, size=1.0):
        for k, name in enumerate(names):
            label(name, x + pitch * k, LABEL_Y, size, thick=0.15)

    terminal_names(J_PWR, ["+24V", "0V", "0V"])
    terminal_names(J_LINE, ["TIP", "RING"], size=0.8)  # 2 names of 3 and 4 letters, 3.5 mm apart
    terminal_names(J_TAMPER, ["TAMP", "0V"])
    label("TROUBLE OUT", J_OUT + 3.5, LABEL_Y - 2.0, 0.8, thick=0.13)
    terminal_names(J_IN, ["ALM", "SUP", "TBL", "0V"])
    terminal_names(J_OUT, ["NC", "C", "NO"])
    # No copper on the face under the names: every track to a terminal arrives from the inner layers.
    d.keepout([(J_PWR - 2.4, LABEL_Y - 0.8), (J_OUT + 9.4, LABEL_Y - 0.8), (J_OUT + 9.4, LABEL_Y + 0.8),
               (J_PWR - 2.4, LABEL_Y + 0.8)], layers=("F.Cu",), name="terminal names")  # fmt: skip
    label("LTE", pad_ant[0] - 4.0, 103.4, 1.0, thick=0.15)
    label("NANO SIM", sx, 103.4, 1.0, thick=0.15)
    label("WI-FI", ex + 5.2, 103.4, 1.0, thick=0.15)
    # Above and left of the port, clear of the mark's words, with no copper on the face under it.
    label("USB", 171.0, 121.8, 1.0, thick=0.15)
    d.keepout([(169.4, 121.2), (172.6, 121.2), (172.6, 122.4), (169.4, 122.4)], layers=("F.Cu",), name="USB")
    # The mark, in the clearing under the ESP32: a flame and the name.
    flame(150.0, 126.0, 6.0)
    label("HERALD", 153.8, 125.0, 2.4, "left", thick=0.4)
    label("FIRE ALARM COMMUNICATOR", 153.9, 128.0, 0.8, "left", thick=0.13)
    label("LTE-M + WI-FI   v0.2", 153.9, 129.7, 0.8, "left", thick=0.13)
    # No copper on the face under the mark; the left edge clears C20's pad (M137).
    d.keepout([(147.7, 122.6), (170.3, 122.6), (170.3, 130.5), (147.7, 130.5)], layers=("F.Cu",), name="the mark on the front")

    # ---- the back: the mark, and what an installer needs before the board goes in the cabinet -----
    B_SILK = "B.SilkS"
    cx = (X0 + X1) / 2
    flame(cx, 108.6, 8.0, B_SILK)
    # No track or via under the mark and the name on the back, nor between them.
    for x0, y0, x1, y1, what in ((cx - 3.8, 104.2, cx + 3.8, 113.0, "the mark"), (cx - 9.2, 113.0, cx + 9.2, 119.0, "the name")):
        d.keepout([(x0, y0), (x1, y0), (x1, y1), (x0, y1)], layers=("B.Cu",), name=f"{what} on the back")
    label("HERALD", cx, 117.2, 3.0, None, B_SILK, 0.5)
    line((cx - 30.0, 125.6), (cx + 30.0, 125.6), 0.2, B_SILK)
    # What it is, under the rule: the band above it is the vias between the SIM and the modem.
    label("FIRE ALARM COMMUNICATOR", cx, 129.2, 1.2, None, B_SILK, 0.2)
    label("LTE-M  +  WI-FI    v0.2", cx, 131.2, 1.0, None, B_SILK, 0.16)
    words_notes: list = []
    notes = [
        "NEVER TIE 0 V TO EARTH OR TO THE CABINET:",
        "THE PANEL REPORTS AN EARTH FAULT. THE HOLES ARE BARE.",
        "TIP AND RING ARE THE PANEL DIALER'S PHONE LINE.",
        "LTE ANTENNA ON THE U.FL BESIDE THE MODEM;",
        "WI-FI ANTENNA ON THE ESP32 MODULE'S OWN U.FL.",
    ]
    for k, note in enumerate(notes):
        label(note, cx, 133.6 + 1.75 * k, 0.9, None, B_SILK, 0.15)
        # No via under a line of the notes (the legend rule: no text on a via's opening).
        half = len(note) * 0.9 * 0.92 / 2 + 0.3
        words_notes.append((cx - half, 133.6 + 1.75 * k - 0.6, cx + half, 133.6 + 1.75 * k + 0.6, f"note {k + 1}"))
    # Write-on boxes for the modem's IMEI and the board's serial number.
    # Read from the back, the board's +x is to the left: each name sits at the larger x, its box after
    # it, in 1 row.
    for name, at, x0, x1 in (("IMEI", 170.8, 143.8, 167.8), ("SERIAL", 136.8, 111.8, 132.8)):
        label(name, at, 145.8, 1.0, None, B_SILK, 0.15)
        box(x0, 144.6, x1, 147.0, 0.15, B_SILK)
    label("MADE WITH VIA: DESIGN.PY TO KICAD 10, ERC, DRC, SIM, EXPORT", cx, 150.6, 0.8, None, B_SILK, 0.13)
    words_notes.append((cx - 26.0, 150.0, cx + 26.0, 151.2, "the credit line"))
    groups = [
        (J_PWR + 3.5, "24 V IN", "AUX 18-28 V"),
        (J_LINE + 1.75, "DIALER", "DACT LINE"),
        (J_TAMPER + 1.75, "TAMPER", "CLOSED = SHUT"),
        (J_IN + 5.25, "SUPERVISED INPUTS", "4.7k EOL AT CONTACT"),
        (J_OUT + 3.5, "TROUBLE OUT", "C-NO CLOSED = OK"),
    ]
    # Each group's 2 lines just over its terminal's pins, in the band behind the front's names, where
    # no via goes: the band above is where U8 and the tamper line need theirs.
    for gx, title, what in groups:
        label(title, gx, 154.6, 0.9, None, B_SILK, 0.15)
        label(what, gx, 156.2, 0.8, None, B_SILK, 0.13)
    # No track or via under the back's words: the subtitles, both write-on boxes with their names, and
    # each terminal group's 2 lines (a letter is about 0.92 of its height wide).
    words = [(cx - 12.6, 128.3, cx + 12.6, 131.9, "the subtitles"),
             (143.6, 144.35, 173.0, 147.25, "the IMEI box"), (111.6, 144.35, 139.8, 147.25, "the serial box")]  # fmt: skip
    for gx, title, what in groups:
        half = max(len(title) * 0.9, len(what) * 0.8) * 0.92 / 2 + 0.5
        words.append((gx - half, 153.9, gx + half, 156.8, f"{title.lower()}'s lines"))
    for x0, y0, x1, y1, what in words + words_notes:
        d.keepout([(x0, y0), (x1, y0), (x1, y1), (x0, y1)], layers=("B.Cu",), name=f"{what} on the back")

    # A 3D body for the module KiCad's 3D library has none for (models/make_models.py).
    d.model("U5", "${KIPRJMOD}/models/esp32_s3_mini_1u.wrl", replace=True)

    # Pulls the board does not hold itself, each with what holds it.
    d.defined_nets = {
        "MDM_STATUS": "the nRF9151 drives P0.10, the Serial LTE Modem's ready line, from VDD_GPIO",
        "MDM_RI": "the nRF9151 drives P0.11, the Serial LTE Modem's indicate line, from VDD_GPIO",
        "ESP_RXD": "the nRF9151's UART TXD (P0.08) drives it",
        "ESP_TXD": "the ESP32's UART TXD (GPIO10) drives it",
        "MDM_WAKE": "the ESP32's GPIO8 drives it; the nRF9151's P0.12 takes its pull in firmware",
        "MDM_SWDIO": "the nRF9151's internal pull-up on SWDIO (Hardware Design Guidelines 3.10)",
        "MDM_SWDCLK": "the nRF9151's internal pull-down on SWDCLK (Hardware Design Guidelines 3.10)",
        "TAMPER_EXT": "R44 (10k) to +3V4 through R43",
        "BTN_TEST": "GPIO39's internal pull-up, set in firmware",
        "BTN_SW": "GPIO39's internal pull-up, set in firmware, through R57",
        "RESET_D": "the nRF9151's 13k pull-up to 2.2 V inside nRESET holds it through R56 (Hardware Design Guidelines 3.9); Q2 only pulls it low",
        "FEED_B": "R42 (47k) to FEED_TOP, the feed's top behind Q7, which VIN holds while Q7 is on; Q3 off while Q5 is off",
        "FEED_E": "R18 (27 ohm) to FEED_TOP, the feed's top behind Q7, which VIN holds while Q7 is on",
        "BOOT": "U1 charges C3 from its VCC through its own bootstrap switch each cycle",
        "MDM_RESET": "the nRF9151's 13k pull-up to 2.2 V inside nRESET (Hardware Design Guidelines 3.9); Q2 only pulls it low",
        "SIM_RST": "the nRF9151 drives SIM_RST through R9",
        "SIM_CLK": "the nRF9151 drives SIM_CLK through R10",
    }
    d.check_pulls = True
    # No reference designators on the legend: the board's own words name each connector, light and
    # button, and 120 references at this density print over pads and each other. The fabrication
    # layer and the assembly drawing carry them.
    for part in d.parts:
        part.hide_ref = True
    # A ground via beside each pad a route walled off from the front pour (round 6; R54.2 after the modem's swap), held before routing.
    d.reserve_vias(["U5.63", "C24.2", "J5.SH", "R54.2"])
    lay_out_schematic(d)
    return d


# ---- the schematic: blocks in signal order, each support part beside the pin it serves ------------
#
# Each block: its ICs and connectors in a row at the block's origin (sheet grid units of 2.54 mm),
# then every small part placed next to the pin of a part already placed that shares a net with it,
# turned so the pin it joins faces that pin. A net inside 1 block is a wire; a net that joins 2 blocks
# is a label at each pin. Power nets are drawn with their symbols.
BLOCKS = [
    ("power", (10, 24), ["J1", "U1", "U2", "F1", "D2", "D1", "C1", "C2", "C4", "C3", "L1", "R1", "R2", "C5", "C6",
                        "R3", "R4", "C7", "C8", "R53", "R54"]),
    ("ESP32, USB, status", (130, 24), ["U5", "J6", "U7", "R13", "C23", "SW2", "R14", "R17", "C21", "C22", "R15",
                                       "R16", "D3", "SW1", "R47", "D7", "R48", "D8", "R49", "D9", "R50", "D10",
                                       "R51", "D11", "R57"]),
    ("modem", (10, 84), ["U3", "J4", "J5", "Q2", "R56", "C16", "R7", "R8", "R5", "C33", "C9", "C10", "C11", "C12",
                        "C13", "C14", "C15", "R9", "R10", "R11", "R12", "C17", "U6", "C18", "C19", "C20", "TP1", "TP2", "TP3", "TP4", "TP5"]),
    ("phone line", (150, 96), ["J2", "Q3", "Q5", "Q7", "R58", "R59", "R60", "D5", "F2", "D4", "R22", "R23", "C24", "R24", "C25", "R18", "Q4",
                               "R42", "R52", "R19", "R20", "R21", "R27", "C28", "R26", "C27", "R25", "C26", "C29", "R28",
                               "R29", "R30"]),
    ("inputs, relay", (150, 150), ["J3", "U8", "J8", "K1", "J7", "R31", "R32", "R33", "C30", "R35", "R36", "R37",
                                   "C31", "R39", "R40", "R41", "C32", "R43", "R44", "Q6", "R45", "R46", "D6"]),
    ("holes", (10, 200), ["H1", "H2", "H3", "H4", "FID1", "FID2", "FID3"]),
]


def lay_out_schematic(d: kicadgen.Design) -> None:
    g = 2.54
    parts = {p.ref: p for p in d.parts}
    occupied: dict[str, tuple[float, float, float, float]] = {}
    block_of: dict[str, str] = {}
    skips: dict[str, int] = {}

    def extent(p: kicadgen.Part, margin: float) -> tuple[float, float, float, float]:
        x0, y0, x1, y1 = kicadgen.Design._sheet_box(p.symbol, p.sch_at, p.sch_rot)
        for pin in p.symbol.pins:
            x, y, _, _ = d._pin_point(p, pin)
            x0, y0, x1, y1 = min(x0, x), min(y0, y), max(x1, x), max(y1, y)
        # Room for the reference and value beside the body, and for a power symbol off each pin.
        return (x0 - margin, y0 - 2 * margin, x1 + margin + 4 * g, y1 + 2 * margin)

    def free(b: tuple[float, float, float, float], ref: str) -> bool:
        if b[0] < 15 * g or b[1] < 15 * g or b[2] > 315 * g or b[3] > 220 * g:
            return False  # off the A1 sheet's frame
        return all(b[2] <= o[0] or b[0] >= o[2] or b[3] <= o[1] or b[1] >= o[3] for r, o in occupied.items() if r != ref)

    def anchor_and_pin(p: kicadgen.Part, rails: bool):
        """The placed pin p should sit beside, and p's own pin that joins it: a signal net, or a rail
        once no signal partner is left to wait for; never GND alone."""
        block = block_of[p.ref]
        # Sorted in full: a set's order changes from run to run, and the sheet must not.
        for net in sorted(set(p.nets.values()), key=lambda n: (n in d.power_nets, n == "GND", n)):
            if net == "GND" or (net in d.power_nets and not rails):
                continue
            for q in d.parts:
                if q is p or q.ref not in occupied or block_of.get(q.ref) != block:
                    continue
                for qpin in q.symbol.pins:
                    if q.nets.get(qpin.number) == net:
                        own = next(pin for pin in p.symbol.pins if p.nets.get(pin.number) == net)
                        return q, qpin, own
        return None

    def candidates(p: kicadgen.Part, rails: bool):
        """Where p may go, nearest first: (position, angle)."""
        found = anchor_and_pin(p, rails)
        if found is None:
            return
        q, qpin, own = found
        ax, ay, adx, ady = d._pin_point(q, qpin)
        rail = q.nets.get(qpin.number) in d.power_nets
        lateral = (5, -5, 9, -9, 13, -13, 17, -17) if rail else (0, 3, -3, 6, -6, 9, -9, 12, -12)
        for rot in (0, 90, 180, 270):
            p.sch_rot, p.sch_at = rot, (0.0, 0.0)
            ox, oy, odx, ody = d._pin_point(p, own)
            # A rail is drawn as a symbol off each pin, so a part on a rail stands upright beside the
            # pin; a part on a signal faces the pin it joins.
            if (rail and rot != 0) or (not rail and (odx, ody) != (-adx, -ady)):
                continue
            for k in range(4 if rail else 3, 13):
                for j in lateral:
                    tx = ax + adx * k * g + ady * j * g
                    ty = ay + ady * k * g + adx * j * g
                    yield (round((tx - ox) / g) * g, round((ty - oy) / g) * g), rot

    def place(p: kicadgen.Part, rails: bool) -> bool:
        """The first free spot after the ones refused before (`skips`)."""
        n = skips.get(p.ref, 0)
        for at, rot in candidates(p, rails):
            p.sch_at, p.sch_rot = at, rot
            b = extent(p, g)
            if free(b, p.ref):
                if n == 0:
                    occupied[p.ref] = b
                    return True
                n -= 1
        return False

    order: list[str] = []
    for name, (bx, by), refs in BLOCKS:
        big = [r for r in refs if not (r[0] in "RCDQLF" or r.startswith(("SW", "FID", "H", "TP")))]
        x = bx
        for ref in big:
            p = parts[ref]
            xs = [pin.x for pin in p.symbol.pins] or [0]
            ys = [pin.y for pin in p.symbol.pins] or [0]
            w = (max(xs) - min(xs)) / g + 4
            h = (max(ys) - min(ys)) / g + 4
            p.sch_at, p.sch_rot = ((x + round(w / 2)) * g, (by + round(h / 2)) * g), 0
            occupied[ref] = extent(p, g)
            block_of[ref] = name
            x += round(w) + 14
        small = [r for r in refs if r not in big]
        for ref in small:
            block_of[ref] = name
        for attempt in range(6):
            small = [r for r in small if not place(parts[r], rails=attempt >= 2)]
            if not small:
                break
        # What found no spot beside a pin (a hole, a fiducial, a part whose neighbours are full): the
        # nearest free spot to the block's origin, scanning rows of the sheet downward.
        for ref in small:
            p = parts[ref]
            spots = ((bx + 6 * col, by + 4 * row) for row in range(0, 50) for col in range(0, 50))
            for sx, sy in spots:
                p.sch_at, p.sch_rot = (sx * g, sy * g), 0
                if free(extent(p, g), ref):
                    occupied[ref] = extent(p, g)
                    break
            else:
                raise ValueError(f"{ref}: no free spot on the sheet")
        order += refs
    missing = [r for r in parts if r not in block_of]
    if missing:
        raise ValueError(f"no block for {missing}")
    blocks_of_net: dict[str, set] = {}
    for p in d.parts:
        for net in p.nets.values():
            blocks_of_net.setdefault(net, set()).add(block_of[p.ref])
    d.sch_label_nets = tuple(sorted(n for n, b in blocks_of_net.items() if len(b) > 1 and n not in d.power_nets))
    d.sch_wires = True
    # The sheet's wiring knows what this layout does not (each rail's symbol, each field's text): draw
    # it, and move a part it refuses to that part's next free spot, until it draws.
    for _ in range(200):
        try:
            d.schematic()
            return
        except ValueError as e:
            ref = str(e).split()[0]
            if ref not in parts or ref not in occupied:
                raise
            skips[ref] = skips.get(ref, 0) + 1
            del occupied[ref]
            if not place(parts[ref], rails=True):
                raise
    raise ValueError("the schematic did not draw after 200 moves")
