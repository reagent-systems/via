"""The board of the power-up fixtures: an ESP32-WROOM-32D, its 3.3 V regulator and a USB power switch.

`build()` returns the board that powers up as its parts' datasheets ask:

    EN      R1 to +3V3 and C3 to GND: the RC delay circuit Espressif advises
    IO0     R2 to +3V3, and the push button SW1 to GND, open at reset: the program in flash starts
    IO12    open: its pull-down inside sets the flash to 3.3 V
    IO2     an LED to GND through R3: the pin may be at any level when IO0 is high
    U2.EN   on +5V, the regulator's input
    U3.EN   driven by IO25, with R4 to GND: off until the program runs

Each keyword plants 1 fault, and each `fail-power-up-*/design.py` names its own. The board is not routed:
the ERC gate reads the schematic. The pages are in rules/power-up.json.
"""

from __future__ import annotations

import uuid

# `workcenter design` puts Via's tools/ on the import path before it loads a design file.
import kicadgen

HEADER_2 = "Connector_PinHeader_2.54mm:PinHeader_1x02_P2.54mm_Vertical"
SOT_23_5 = "Package_TO_SOT_SMD:SOT-23-5"
R_0603 = "Resistor_SMD:R_0603_1608Metric"
C_0603 = "Capacitor_SMD:C_0603_1608Metric"
LED_0603 = "LED_SMD:LED_0603_1608Metric"
BUTTON = "Button_Switch_SMD:SW_SPST_B3U-1000P"


def build(
    flash_pull_up: bool = False,
    boot_led: bool = False,
    reset_open: bool = False,
    enable_open: bool = False,
    enable_off: bool = False,
    unknown_open: bool = False,
) -> kicadgen.Design:
    """flash_pull_up: R5 from IO12 to +3V3. boot_led: an LED and R5 from IO0 to GND. reset_open: no R1.
    enable_open: no R4. enable_off: U2's EN on GND. unknown_open: U2 is a regulator rules/power-up.json does
    not hold, with nothing on its EN."""
    d = kicadgen.Design(
        name="power_up",
        namespace=uuid.UUID("3f6b8d12-94ac-4e57-8b1d-6a2c0f7e5d49"),
        outline=(100.0, 100.0, 160.0, 140.0),
        sheet="A4",
    )
    d.power_nets = {"+5V": "+5V", "+3V3": "+3V3", "GND": "GND"}
    d.flagged_nets = ["+5V", "GND"]

    def r(ref: str, value: str, at: tuple, pcb: tuple, a: str, b: str) -> None:
        d.add(ref, "Device:R", value, R_0603, sch_at=at, pcb_at=pcb, nets={"1": a, "2": b})

    def c(ref: str, value: str, at: tuple, pcb: tuple, a: str) -> None:
        d.add(ref, "Device:C", value, C_0603, sch_at=at, pcb_at=pcb, nets={"1": a, "2": "GND"})

    d.add("J1", "Connector_Generic:Conn_01x02", "5V IN", HEADER_2, sch_at=(25.4, 50.8), pcb_at=(104.0, 106.0),
          nets={"1": "+5V", "2": "GND"})  # fmt: skip
    regulator, enable = ("Regulator_Linear:AP2112K-3.3", "AP2112K-3.3"), "GND" if enable_off else "+5V"
    if unknown_open:
        regulator, enable = ("Regulator_Linear:MIC5219-3.3YM5", "MIC5219-3.3"), None
    d.add("U2", *regulator, SOT_23_5, sch_at=(63.5, 50.8), pcb_at=(112.0, 106.0),
          nets={"1": "+5V", "2": "GND", "5": "+3V3"} | ({"3": enable} if enable else {}))  # fmt: skip
    c("C1", "1u", (43.18, 63.5), (108.0, 112.0), "+5V")
    c("C2", "1u", (86.36, 63.5), (116.0, 112.0), "+3V3")

    # SENSOR_VP and SENSOR_VN, pins 4 and 5, are inputs with no pull inside: unused, they go to ground
    # (tools/floating_inputs.py).
    module = {"1": "GND", "2": "+3V3", "3": "ESP_EN", "4": "GND", "5": "GND", "15": "GND", "24": "LED_K",
              "25": "BOOT", "38": "GND", "39": "GND", "10": "VBUS_ON"}  # fmt: skip
    module |= {"14": "IO12"} if flash_pull_up else {}
    d.add("U1", "RF_Module:ESP32-WROOM-32D", "ESP32-WROOM-32D", "RF_Module:ESP32-WROOM-32D",
          sch_at=(139.7, 101.6), pcb_at=(140.0, 118.0), nets=module)  # fmt: skip
    if not reset_open:
        r("R1", "10k", (99.06, 81.28), (122.0, 112.0), "+3V3", "ESP_EN")
    c("C3", "1u", (99.06, 101.6), (122.0, 116.0), "ESP_EN")
    r("R2", "10k", (185.42, 81.28), (122.0, 120.0), "+3V3", "BOOT")
    d.add("SW1", "Switch:SW_Push", "BOOT", BUTTON, sch_at=(210.82, 88.9), pcb_at=(108.0, 124.0),
          nets={"1": "BOOT", "2": "GND"})  # fmt: skip
    r("R3", "1k", (198.12, 106.68), (122.0, 124.0), "LED_K", "LED_A")
    d.add("D1", "Device:LED", "red", LED_0603, sch_at=(218.44, 116.84), pcb_at=(122.0, 128.0),
          nets={"2": "LED_A", "1": "GND"})  # fmt: skip
    if flash_pull_up:
        r("R5", "10k", (185.42, 127.0), (116.0, 128.0), "+3V3", "IO12")
    if boot_led:
        r("R5", "1k", (185.42, 127.0), (116.0, 128.0), "BOOT", "BOOT_A")
        d.add("D2", "Device:LED", "red", LED_0603, sch_at=(208.28, 137.16), pcb_at=(116.0, 132.0),
              nets={"2": "BOOT_A", "1": "GND"})  # fmt: skip

    d.add("U3", "Power_Management:TPS2051CDBV", "TPS2051C", SOT_23_5, sch_at=(63.5, 137.16),
          pcb_at=(112.0, 134.0), nets={"5": "+5V", "2": "GND", "4": "VBUS_ON", "1": "VBUS_OUT"})  # fmt: skip
    if not enable_open:
        r("R4", "100k", (40.64, 149.86), (106.0, 134.0), "VBUS_ON", "GND")
    c("C4", "1u", (86.36, 149.86), (118.0, 136.0), "VBUS_OUT")
    d.add("J2", "Connector_Generic:Conn_01x02", "USB OUT", HEADER_2, sch_at=(109.22, 137.16),
          pcb_at=(104.0, 134.0), nets={"1": "VBUS_OUT", "2": "GND"})  # fmt: skip
    return d
