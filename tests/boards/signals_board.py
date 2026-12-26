"""The board of the swapped-signals fixtures: a controller, and 1 part on each bus a beginner can cross.

An RP2040 (U1) takes its 12 MHz crystal Y1 on XIN and XOUT; talks to a USB to UART bridge (U2, FT230XS)
whose USB pair comes from J1 through 27 ohm; reads a BMP280 (U3) over SPI on GPIO8 to GPIO11 and a
PCF8563 clock (U4) with its own 32.768 kHz crystal Y2 over I2C on GPIO4 and GPIO5; sends 1 line over an
LVDS pair (U5 to U6); and holds a second USB port, J2, on GPIO16 and GPIO17, which only its PIO drives.
The RP2040's functions are its datasheet's table 2 (section 1.4.3, page 13).

`build()` returns the board right; `build(fault)` with 1 fault planted. tests/boards/README.md says what
the ERC gate makes of each. Each part has its footprint, so it is in the BOM and on the board; the parts
stand on a grid and nothing is routed: the check reads the schematic.
"""

from __future__ import annotations

import uuid

# `workcenter design` puts Via's tools/ on the import path before it loads a design file.
import kicadgen

CITES = {"raspberrypi-rp2040": "section 1.4.3, table 2, page 13"}
FAULTS = {  # a fixture's fault -> the nets it exchanges, as {(reference, pin): net}
    "uart": {("U2", "1"): "UART_TX", ("U2", "4"): "UART_RX"},
    "spi": {("U3", "3"): "BARO_MISO", ("U3", "5"): "BARO_MOSI"},
    "i2c": {("U4", "5"): "I2C_SCL", ("U4", "6"): "I2C_SDA"},
    "usb": {("J1", "2"): "USB_D+", ("J1", "3"): "USB_D-"},
    "pair": {("U6", "3"): "LVDS_N", ("U6", "4"): "LVDS_P"},
    "crystal": {("U1", "20"): None, ("U1", "21"): None, ("U1", "29"): "XIN", ("U1", "30"): "XOUT"},
    "pullup-none": {},
    "pullup-two": {},
    "pullup-weak": {},
    "unstated": {},
}
PIO_USB = {"software": True, "from": "this fixture's firmware: USB on the RP2040's PIO, D+ on GPIO16"}
FOOTPRINTS = {  # by reference, or by the reference's letter
    "U1": "Package_DFN_QFN:QFN-56-1EP_7x7mm_P0.4mm_EP3.2x3.2mm",
    "U2": "Package_SO:SSOP-16_3.9x4.9mm_P0.635mm",
    "U3": "Package_LGA:Bosch_LGA-8_2x2.5mm_P0.65mm_ClockwisePinNumbering",
    "U4": "Package_SO:MSOP-8_3x3mm_P0.65mm",
    "U5": "Package_TO_SOT_SMD:SOT-23-5",
    "U6": "Package_SO:SOIC-8_3.9x4.9mm_P1.27mm",
    "J1": "Connector_USB:USB_Micro-B_Amphenol_10118194_Horizontal",
    "J2": "Connector_USB:USB_C_Receptacle_GCT_USB4105-xx-A_16P_TopMnt_Horizontal",
    "Y": "Crystal:Crystal_SMD_3215-2Pin_3.2x1.5mm",
    "R": "Resistor_SMD:R_0603_1608Metric",
    "C": "Capacitor_SMD:C_0603_1608Metric",
}


def build(fault: str = "") -> kicadgen.Design:
    if fault and fault not in FAULTS:
        raise ValueError(f"{fault}: the faults are {', '.join(FAULTS)}")
    d = kicadgen.Design(
        name="signals",
        namespace=uuid.UUID("3b7d5a14-90c2-4f0e-9a61-c8e2f4d07b95"),
        outline=(100.0, 100.0, 160.0, 150.0),
        sheet="A3",
    )
    d.power_nets = {"+5V": "+5V", "+3V3": "+3V3", "+1V1": "+1V1", "GND": "GND"}
    d.flagged_nets = ["+3V3"]  # J1's pins drive +5V and GND
    held = "U1's pin sets it after reset; this fixture is judged on where its signals go, not on their level"
    d.defined_nets = dict.fromkeys(
        ("BARO_CS", "BARO_SCK", "BARO_MOSI", "LVDS_IN", "UART_TX", "UART_RX"), held
    )
    d.defined_nets |= dict.fromkeys(("XIN", "RTC_XI"), "the crystal's oscillator drives it")

    def add(ref: str, symbol: str, value: str, at: tuple[float, float], nets: dict[str, str]) -> None:
        for (part, pin), net in FAULTS.get(fault, {}).items():
            if part == ref:
                nets.pop(pin, None)
                if net:
                    nets[pin] = net
        spot = (106.0 + 10.0 * (len(d.parts) % 5), 106.0 + 9.0 * (len(d.parts) // 5))
        d.add(
            ref, symbol, value, FOOTPRINTS.get(ref, FOOTPRINTS.get(ref[0])), sch_at=at, pcb_at=spot, nets=nets
        )

    supplies = dict.fromkeys(("1", "10", "22", "33", "42", "49", "43", "44", "48"), "+3V3")
    core = dict.fromkeys(("45", "23", "50"), "+1V1")
    add("U1", "MCU_RaspberryPi:RP2040", "RP2040", (152.4, 127.0), {
        **supplies, **core, "57": "GND", "19": "GND", "26": "+3V3", "20": "XIN", "21": "XOUT",
        "2": "UART_TX", "3": "UART_RX", "6": "I2C_SDA", "7": "I2C_SCL", "8": "LVDS_IN",
        "11": "BARO_MISO", "12": "BARO_CS", "13": "BARO_SCK", "14": "BARO_MOSI",
        "27": "PIO_D+", "28": "PIO_D-"})  # fmt: skip
    add("Y1", "Device:Crystal", "12MHz", (76.2, 203.2), {"1": "XIN", "2": "XTAL_O"})
    add("R1", "Device:R", "1k", (101.6, 203.2), {"1": "XTAL_O", "2": "XOUT"})
    add("C1", "Device:C", "15p", (63.5, 228.6), {"1": "XIN", "2": "GND"})
    add("C2", "Device:C", "15p", (101.6, 228.6), {"1": "XTAL_O", "2": "GND"})

    add("J1", "Connector:USB_B_Micro", "USB", (38.1, 50.8), {
        "1": "+5V", "2": "USB_D-", "3": "USB_D+", "5": "GND", "SH": "GND"})  # fmt: skip
    # 1.0 uF at the least across VBUS on the device's end of the cable (USB 2.0, section 7.2.4.2, page 178),
    # which the ERC gate's input-protection asks of a USB port.
    add("C3", "Device:C", "1u", (50.8, 76.2), {"1": "+5V", "2": "GND"})
    add("R2", "Device:R", "27", (63.5, 50.8), {"1": "USB_D+", "2": "UART_D+"})
    add("R3", "Device:R", "27", (76.2, 50.8), {"1": "USB_D-", "2": "UART_D-"})
    add("U2", "Interface_USB:FT230XS", "FT230XS", (101.6, 63.5), {
        "1": "UART_RX", "4": "UART_TX", "3": "+3V3", "12": "+5V", "5": "GND", "13": "GND", "6": "GND",
        "8": "UART_D+", "9": "UART_D-", "11": "+3V3"})  # fmt: skip

    add("U3", "Sensor_Pressure:BMP280", "BMP280", (266.7, 63.5), {
        "1": "GND", "7": "GND", "6": "+3V3", "8": "+3V3", "2": "BARO_CS", "3": "BARO_MOSI",
        "4": "BARO_SCK", "5": "BARO_MISO"})  # fmt: skip

    add("U4", "Timer_RTC:PCF8563TS", "PCF8563", (266.7, 127.0), {
        "1": "RTC_XI", "2": "RTC_XO", "4": "GND", "5": "I2C_SDA", "6": "I2C_SCL", "8": "+3V3"})  # fmt: skip
    add("Y2", "Device:Crystal", "32.768kHz", (317.5, 127.0), {"1": "RTC_XI", "2": "RTC_XO"})
    add("R4", "Device:R", "100k" if fault == "pullup-weak" else "4.7k", (215.9, 101.6), {
        "1": "+3V3", "2": "I2C_SDA"})  # fmt: skip
    if fault != "pullup-none":
        add("R5", "Device:R", "4.7k", (228.6, 101.6), {"1": "+3V3", "2": "I2C_SCL"})
    if fault == "pullup-two":
        add("R6", "Device:R", "10k", (241.3, 101.6), {"1": "+3V3", "2": "I2C_SDA"})

    add("U5", "Interface:DS90LV011A", "DS90LV011A", (266.7, 190.5), {
        "1": "+3V3", "2": "GND", "3": "LVDS_N", "4": "LVDS_P", "5": "LVDS_IN"})  # fmt: skip
    add("R7", "Device:R", "100", (304.8, 190.5), {"1": "LVDS_P", "2": "LVDS_N"})
    add("U6", "Interface:DS90C402", "DS90C402", (342.9, 190.5), {
        "1": "+5V", "5": "GND", "3": "LVDS_P", "4": "LVDS_N", "7": "GND", "8": "GND"})  # fmt: skip

    add("J2", "Connector:USB_C_Receptacle_USB2.0_16P", "USB HOST", (38.1, 114.3), {
        **dict.fromkeys(("A1", "A12", "B1", "B12", "SH"), "GND"), "A6": "HOST_D+", "B6": "HOST_D+",
        **dict.fromkeys(("A4", "A9", "B4", "B9"), "+5V"), "A7": "HOST_D-", "B7": "HOST_D-"})  # fmt: skip
    add("R8", "Device:R", "27", (76.2, 101.6), {"1": "HOST_D+", "2": "PIO_D+"})
    add("R9", "Device:R", "27", (88.9, 101.6), {"1": "HOST_D-", "2": "PIO_D-"})
    # What the RP2040 drives is held while it is in reset, its pins inputs: U2's receiver and U3's select
    # idle high, and U5 sends a 0. U3 does not read its clock or its data with its select held off.
    add("R10", "Device:R", "10k", (139.7, 50.8), {"1": "+3V3", "2": "UART_TX"})
    add("R11", "Device:R", "10k", (228.6, 50.8), {"1": "+3V3", "2": "BARO_CS"})
    add("R12", "Device:R", "10k", (228.6, 203.2), {"1": "LVDS_IN", "2": "GND"})
    if fault != "unstated":
        d.files = {"pins.json": stated()}
    return d


def stated() -> str:
    import json

    pins = {"U1.GPIO16": {"as": "USB_D+", **PIO_USB}, "U1.GPIO17": {"as": "USB_D-", **PIO_USB}}
    # SWCLK is left open on this board: the RP2040 pulls it up (the datasheet's table 639, Reset State).
    swclk = {"held": "up", "part": "RP2040", "source": "RP2040 Datasheet, release 14, table 639", "page": 590}
    said = {"swapped-signals": {"pins": pins}, "floating-inputs": {"pins": {"U1.24": swclk}}}
    return json.dumps(said, indent=2) + "\n"
