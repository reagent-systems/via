"""The board of the power-sequence fixtures: a USB-C port, a 3.3 V regulator, a load switch and the parts
behind it.

`build(fault)` returns the design with no fault, or with 1 planted. Each fixture's `design.py` names
its own, and ee-agent-kit/changes/pending-power-sequence.md says what each makes `workcenter erc` print.

    ""            every rule holds (pass-power-sequence)
    usb           C1 is 22 uF, where a USB port may charge 10 uF at plug-in
    switch        C3 is left out: the load switch turns on at 72 mV/us into 47 uF, 3.38 A
    order         U3's supplies are swapped: the one it asks for first stands behind the load switch
    order-none    U3's first supply is a second regulator's, and nothing makes the other wait for it
    backfeed      U4 is a microcontroller whose pins take its supply and 0.3 V: U5 drives it while it is off
    fuse          F1 stands between the port and the board, and its power.json states a fuse that melts
    source        the board is fed by a header, and its power.json states a source that gives 1 uF
    undeclared    the same board with no power.json: nothing says what the header's source gives

`build("path")` is no fault (pass-power-path): the port feeds +5V through D1, and a second supply on J3
through Q1, a P-channel transistor with its drain on J3, its source on +5V and its gate on the port. Q1's
body diode conducts from J3 to +5V, so Q1 is no load switch and J3 charges what stands on +5V.

The boards are not routed and not built: the ERC gate reads the schematic.
"""

from __future__ import annotations

import uuid

# `workcenter design` puts Via's tools/ on the import path before it loads a design file.
import kicadgen

FAULTS = ("", "usb", "switch", "order", "order-none", "backfeed", "fuse", "source", "undeclared")

HEADER = "Connector_PinHeader_2.54mm:PinHeader_1x0{}_P2.54mm_Vertical"
USB = "Connector_USB:USB_C_Receptacle_GCT_USB4125-xx-x_6P_TopMnt_Horizontal"
SOT_23 = "Package_TO_SOT_SMD:SOT-23"
SOD_123 = "Diode_SMD:D_SOD-123"
SOT_23_5 = "Package_TO_SOT_SMD:SOT-23-5"
SOT_23_6 = "Package_TO_SOT_SMD:SOT-23-6"
R_0603 = "Resistor_SMD:R_0603_1608Metric"
C_0603 = "Capacitor_SMD:C_0603_1608Metric"
C_1206 = "Capacitor_SMD:C_1206_3216Metric"
FUSE = "Fuse:Fuse_1206_3216Metric"
QFN_24 = "Package_DFN_QFN:VQFN-24-1EP_4x4mm_P0.5mm_EP2.45x2.45mm"

MSP430 = {"1": "SIG", "2": "OUT2", "19": "GND", "20": "+3V3_SW", "23": "GND", "24": "+3V3_SW"}


def build(fault: str = "") -> kicadgen.Design:
    if fault not in (*FAULTS, "path"):
        raise ValueError(f"{fault!r} is no fault of this board: {', '.join(FAULTS[1:])}")
    d = kicadgen.Design(
        name="power",
        namespace=uuid.UUID("7c1f7e52-52c5-4f3c-9d0e-0a4b5f8d9e21"),
        outline=(100.0, 100.0, 160.0, 150.0),
        sheet="A3",
    )
    d.power_nets = {"+5V": "+5V", "+3V3": "+3V3", "GND": "GND"}
    d.flagged_nets = ["+5V", "GND"]
    d.defined_nets = {
        "SW_ON": "the board that J2 plugs into drives it",
        "SIG_IN": "the source on J2 pin 2 drives it",
    }
    first, last = "+3V3", "+3V3_SW"
    if fault == "order":
        first, last = last, first
    if fault == "order-none":
        first, last = "+1V8", "+3V3"

    plug = "VBUS" if fault in ("fuse", "path") else "+5V"
    if fault in ("fuse", "path"):
        d.power_nets["VBUS"] = "VBUS"
        d.flagged_nets.append("VBUS")
    if fault == "fuse":
        d.add("F1", "Device:Fuse", "250mA", FUSE, sch_at=(76.2, 63.5), pcb_at=(112.0, 104.0),
              nets={"1": "VBUS", "2": "+5V"})  # fmt: skip
    if fault == "path":
        d.add("D1", "Device:D_Schottky", "SS14", SOD_123, sch_at=(76.2, 63.5), pcb_at=(112.0, 104.0),
              nets={"1": "+5V", "2": "VBUS"})  # fmt: skip
        d.add("C6", "Device:C", "1u", C_0603, sch_at=(63.5, 50.8), pcb_at=(108.0, 104.0),
              nets={"1": "VBUS", "2": "GND"})  # fmt: skip
        d.add("R5", "Device:R", "100k", R_0603, sch_at=(76.2, 127.0), pcb_at=(116.0, 124.0),
              nets={"1": "VBUS", "2": "GND"})  # fmt: skip
        d.add("J3", "Connector_Generic:Conn_01x02", "AUX IN", HEADER.format(2), sch_at=(50.8, 25.4),
              pcb_at=(104.0, 144.0), nets={"1": "AUX", "2": "GND"})  # fmt: skip
        d.add("Q1", "Transistor_FET:AO3401A", "AO3401A", SOT_23, sch_at=(101.6, 25.4), pcb_at=(112.0, 144.0),
              nets={"1": "VBUS", "2": "+5V", "3": "AUX"})  # fmt: skip
    if fault in ("source", "undeclared"):
        d.add("J1", "Connector_Generic:Conn_01x02", "5V IN", HEADER.format(2), sch_at=(50.8, 76.2),
              pcb_at=(104.0, 108.0), nets={"1": plug, "2": "GND"})  # fmt: skip
    else:
        d.add("J1", "Connector:USB_C_Receptacle_PowerOnly_6P", "5V IN", USB, sch_at=(50.8, 76.2),
              pcb_at=(104.0, 110.0),
              nets={"A5": "CC1", "B5": "CC2", "A9": plug, "B9": plug, "A12": "GND", "B12": "GND",
                    "SH": "GND"})  # fmt: skip
        for n, ref in ((1, "R1"), (2, "R2")):
            d.add(ref, "Device:R", "5.1k", R_0603, sch_at=(63.5 + 12.7 * n, 101.6),
                  pcb_at=(108.0 + 4 * n, 118.0), nets={"1": f"CC{n}", "2": "GND"})  # fmt: skip
    d.add("C1", "Device:C", "22u" if fault == "usb" else "4.7u", C_1206, sch_at=(101.6, 83.82),
          pcb_at=(118.0, 108.0), nets={"1": "+5V", "2": "GND"})  # fmt: skip

    d.add("U1", "Regulator_Linear:TLV75533PDBV", "TLV75533PDBV", SOT_23_5, sch_at=(127.0, 76.2),
          pcb_at=(124.0, 108.0), nets={"1": "+5V", "2": "GND", "3": "+5V", "5": "+3V3"})  # fmt: skip
    d.add("C2", "Device:C", "2.2u", C_0603, sch_at=(152.4, 83.82), pcb_at=(130.0, 108.0),
          nets={"1": "+3V3", "2": "GND"})  # fmt: skip
    if fault == "order-none":
        d.add("U6", "Regulator_Linear:TLV75518PDBV", "TLV75518PDBV", SOT_23_5, sch_at=(127.0, 50.8),
              pcb_at=(124.0, 102.0), nets={"1": "+5V", "2": "GND", "3": "+5V", "5": "+1V8"})  # fmt: skip
        d.add("C5", "Device:C", "2.2u", C_0603, sch_at=(152.4, 50.8), pcb_at=(130.0, 102.0),
              nets={"1": "+1V8", "2": "GND"})  # fmt: skip

    d.add("U2", "Power_Management:TPS22917DBV", "TPS22917DBV", SOT_23_6, sch_at=(190.5, 76.2),
          pcb_at=(138.0, 108.0),
          nets={"1": "+3V3", "2": "GND", "3": "SW_ON", "6": "+3V3_SW"}
          | ({} if fault == "switch" else {"4": "U2_CT"}))  # fmt: skip
    if fault != "switch":
        d.add("C3", "Device:C", "1n", C_0603, sch_at=(177.8, 101.6), pcb_at=(138.0, 114.0),
              nets={"1": "+3V3", "2": "U2_CT"})  # fmt: skip
    d.add("C4", "Device:C", "47u", C_1206, sch_at=(215.9, 83.82), pcb_at=(146.0, 108.0),
          nets={"1": "+3V3_SW", "2": "GND"})  # fmt: skip

    d.add("U3", "Logic_LevelTranslator:SN74LVC1T45DBV", "SN74LVC1T45DBV", SOT_23_6, sch_at=(127.0, 152.4),
          pcb_at=(120.0, 130.0),
          nets={"1": first, "2": "GND", "3": "SIG", "4": "OUT", "5": first, "6": last})  # fmt: skip
    d.add("U5", "74xGxx:74LVC1G17", "SN74LVC1G17", SOT_23_5, sch_at=(76.2, 152.4), pcb_at=(110.0, 130.0),
          nets={"2": "SIG_IN", "3": "GND", "4": "SIG", "5": "+3V3"})  # fmt: skip
    if fault == "backfeed":
        d.add("U4", "MCU_Texas_MSP430:MSP430FR5720IRGE", "MSP430FR5720IRGE", QFN_24, sch_at=(254.0, 152.4),
              pcb_at=(140.0, 135.0), nets=MSP430)  # fmt: skip
    else:
        d.add("U4", "74xGxx:74LVC1G17", "SN74LVC1G17", SOT_23_5, sch_at=(215.9, 152.4), pcb_at=(140.0, 130.0),
              nets={"2": "SIG", "3": "GND", "4": "OUT2", "5": "+3V3_SW"})  # fmt: skip
    d.add("J2", "Connector_Generic:Conn_01x05", "SIGNALS", HEADER.format(5), sch_at=(50.8, 177.8),
          pcb_at=(104.0, 130.0),
          nets={"1": "SW_ON", "2": "SIG_IN", "3": "OUT", "4": "OUT2", "5": "GND"})  # fmt: skip
    # With J2 unplugged nothing drives its 2 inputs: each is held low, the switch off and the buffer's input
    # at a level (the power-up-state and floating-inputs checks of ERC).
    for ref, net, at, place in (("R3", "SW_ON", (203.2, 101.6), (134.0, 114.0)),
                                ("R4", "SIG_IN", (101.6, 177.8), (108.0, 136.0))):  # fmt: skip
        d.add(ref, "Device:R", "100k", R_0603, sch_at=at, pcb_at=place, nets={"1": net, "2": "GND"})
    return d
