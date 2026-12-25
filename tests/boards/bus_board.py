"""The board of the bus fixtures (tools/busaddr.py): 2 I/O expanders on an I2C bus, 2 flash
memories on an SPI bus, and 2 buck regulators.

`build()` is the board as it should be; each word of `fault` gets 1 thing wrong, and the fixture of that
name holds it. tests/boards/README.md says what the ERC gate makes of each.

    address   U2 is a PCF8574 with A0 on ground, like U1, a TCA9534: 2 makers, both at 0x20
    reserved  U3, a PCA9685, has A5 to A3 high: 0x78, of the group UM10204 reserves for 10-bit addresses
    select    U5's chip select is on CS_A, U4's: both drive MISO
    supply    U7's inductor ends on +1V8, U6's output: KiCad's pin types stop at the inductor
    unstated  no pins.json says what is behind J2

The board is not routed: the ERC gate reads the schematic.
"""

from __future__ import annotations

import uuid

# `workcenter design` puts Via's tools/ on the import path before it loads a design file.
import kicadgen

CITES = {
    "ti-scps197d": "section 8.6.1, table 2, page 19: 0x20 with A2 to A0 low",
    "nxp-um10204": "section 3.1.12, table 4, page 16: the reserved addresses",
}
HEADER = "Connector_PinHeader_2.54mm:PinHeader_1x{:02d}_P2.54mm_Vertical"
R_0603 = "Resistor_SMD:R_0603_1608Metric"
C_0603 = "Capacitor_SMD:C_0603_1608Metric"
SOIC8 = "Package_SO:SOIC-8_5.3x5.3mm_P1.27mm"


def build(fault: str = "") -> kicadgen.Design:
    d = kicadgen.Design(
        name="bus",
        namespace=uuid.UUID("0d9a3c52-77f4-4b0e-9d1e-52c7a8e6b410"),
        outline=(100.0, 95.0, 235.0, 180.0),
        sheet="A2",
    )
    d.power_nets = {"+3V3": "+3V3", "GND": "GND", "+1V8": "+1V8", "+1V2": "+1V2"}
    if fault == "supply":  # U7 feeds +1V8 then, and nothing stands on +1V2
        del d.power_nets["+1V2"]
    d.defined_nets["SCK"] = "the controller behind J3 drives it"
    d.flagged_nets = list(d.power_nets)

    def add(ref, symbol, value, footprint, row, column, nets):
        d.add(ref, symbol, value, footprint, sch_at=(50.8 + 63.5 * column, 76.2 + 76.2 * row),
              pcb_at=(108.0 + 14.0 * column, 110.0 + 20.0 * row), nets=nets)  # fmt: skip

    def header(ref, value, names, row, column):
        add(ref, f"Connector_Generic:Conn_01x{len(names):02d}", value, HEADER.format(len(names)), row, column,
            {str(n): name for n, name in enumerate(names, 1)})  # fmt: skip

    header("J1", "3V3 IN", ["+3V3", "GND"], 0, 0)
    header("J2", "I2C", ["SDA", "SCL"], 0, 1)
    add("U1", "Interface_Expansion:TCA9534", "TCA9534", "Package_SO:SOIC-16W_7.5x10.3mm_P1.27mm", 0, 2,
        {"1": "GND", "2": "GND", "3": "GND", "8": "GND", "14": "SCL", "15": "SDA", "16": "+3V3"})  # fmt: skip
    add("U2", "Interface_Expansion:PCF8574TS", "PCF8574", "Package_SO:SSOP-20_4.4x6.5mm_P0.65mm", 0, 3,
        {"2": "SCL", "4": "SDA", "5": "+3V3", "6": "GND" if fault == "address" else "+3V3", "7": "GND",
         "9": "GND", "15": "GND"})  # fmt: skip
    high = "+3V3" if fault == "reserved" else "GND"
    add("U3", "Driver_LED:PCA9685PW", "PCA9685", "Package_SO:TSSOP-28_4.4x9.7mm_P0.65mm", 0, 4,
        {"1": "GND", "2": "GND", "3": "GND", "4": high, "5": high, "24": high, "14": "GND", "23": "GND",
         "25": "GND", "26": "SCL", "27": "SDA", "28": "+3V3"})  # fmt: skip
    add("R1", "Device:R", "2.2k", R_0603, 0, 5, {"1": "+3V3", "2": "SDA"})
    add("R2", "Device:R", "2.2k", R_0603, 0, 6, {"1": "+3V3", "2": "SCL"})

    header("J3", "SPI", ["SCK", "MOSI", "MISO", "CS_A", "CS_B", "GND"], 1, 0)
    for ref, column, select in (("U4", 1, "CS_A"), ("U5", 2, "CS_A" if fault == "select" else "CS_B")):
        add(ref, "Memory_Flash:W25Q128JVS", "W25Q128JVS", SOIC8, 1, column,
            {"1": select, "2": "MISO", "3": "IO_HIGH", "4": "GND", "5": "MOSI", "6": "SCK", "7": "IO_HIGH",
             "8": "+3V3"})  # fmt: skip

    # The flashes' write protect and hold are held high, and a select while the controller is off. 47k on
    # the 2 flashes' 4 pins: 70 uA, under the 100 uA their datasheet states its output's low at.
    for n, name in enumerate(("IO_HIGH", "CS_A", "CS_B")):
        value = "47k" if n == 0 else "10k"
        add(f"R{n + 7}", "Device:R", value, R_0603, 1, 3 if n == 0 else 7 + n, {"1": "+3V3", "2": name})

    for n, (ref, out) in enumerate((("U6", "+1V8"), ("U7", "+1V8" if fault == "supply" else "+1V2"))):
        add(ref, "Regulator_Switching:TLV62569DBV", "TLV62569", "Package_TO_SOT_SMD:SOT-23-5", 2, 3 * n,
            {"1": "+3V3", "2": "GND", "3": f"SW{n + 1}", "4": "+3V3", "5": f"FB{n + 1}"})  # fmt: skip
        add(f"L{n + 1}", "Device:L", "2.2u", "Inductor_SMD:L_1210_3225Metric", 2, 3 * n + 1,
            {"1": f"SW{n + 1}", "2": out})  # fmt: skip
        add(f"R{n + 3}", "Device:R", "200k", R_0603, 2, 3 * n + 2, {"1": out, "2": f"FB{n + 1}"})
        add(f"R{n + 5}", "Device:R", "100k", R_0603, 1, 4 + n, {"1": f"FB{n + 1}", "2": "GND"})
        add(f"C{n + 1}", "Device:C", "10u", C_0603, 2, 6 + n, {"1": out, "2": "GND"})
    return d
