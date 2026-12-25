"""The boards of the power entry check (tools/powerentry.py, `input-protection`): a 12 V adapter on a
terminal block, a fuse, a P-channel transistor against a reversed supply, a TVS and a 5 V regulator.

`build(name)` returns the design of the fixture folder `name`. Each `fail-` board is the board of
`pass-power-entry` with 1 thing wrong; `tests/boards/README.md` says what the ERC gate makes of each.
The numbers of `STATED` are made up for the fixtures.
"""

from __future__ import annotations

import json
import uuid

# `workcenter design` puts Via's tools/ on the import path before it loads a design file.
import kicadgen

HEADER = "Connector_PinHeader_2.54mm:PinHeader_1x02_P2.54mm_Vertical"
TERMINAL = "TerminalBlock_Phoenix:TerminalBlock_Phoenix_MKDS-1,5-2-5.08_1x02_P5.08mm_Horizontal"
C_0805 = "Capacitor_SMD:C_0805_2012Metric"
R_0603 = "Resistor_SMD:R_0603_1608Metric"
USB = "Connector_USB:USB_C_Receptacle_GCT_USB4125-xx-x_6P_TopMnt_Horizontal"
STATED = {
    "entries": {
        "J1": {
            "from": "adapter",
            "why": "a 12 V mains adapter on a cable",
            "volts": [10.8, 13.2],
            "carries": {"amps": 2.0, "document": "the fixture's terminal, made up", "where": "page 1"},
        }
    }
}


def build(name: str) -> kicadgen.Design:
    d = kicadgen.Design(
        name="entry",
        namespace=uuid.uuid5(uuid.UUID("0d6c9b1e-52f8-4c37-9a1d-7be3f0a4c265"), name),
        outline=(100.0, 100.0, 150.0, 125.0),
        sheet="A4",
    )
    d.place_designators = True
    d.power_nets = {"+5V": "+5V", "GND": "GND"}
    d.files = {}
    if name != "fail-power-entry-header":
        d.files["power.json"] = json.dumps({"input-protection": STATED}, indent=2) + "\n"
    if name == "fail-power-entry-usb":
        return _usb(d)

    bare = name in ("fail-power-entry-bare", "fail-power-entry-header")
    fused = "+12V" if bare or name == "fail-power-entry-fuse" else "FUSED"
    guarded = "+12V" if bare else "VIN"
    if name == "fail-power-entry-header":
        d.add("J1", "Connector_Generic:Conn_01x02", "12V IN", HEADER, sch_at=(38.1, 76.2),
              pcb_at=(105.0, 110.0), nets={"1": "+12V", "2": "GND"})  # fmt: skip
    else:
        d.add("J1", "Connector:Screw_Terminal_01x02", "12V IN", TERMINAL, sch_at=(38.1, 76.2),
              pcb_at=(106.0, 114.0), pcb_rot=90.0, nets={"1": "+12V", "2": "GND"})  # fmt: skip
    if fused != "+12V":
        value = "3A" if name == "fail-power-entry-size" else "500mA"
        d.add("F1", "Device:Fuse", value, "Fuse:Fuse_1206_3216Metric", sch_at=(63.5, 76.2),
              pcb_at=(116.0, 107.0), nets={"1": "+12V", "2": fused})  # fmt: skip
    if not bare:
        turned = name == "fail-power-entry-turned"
        drain, source = (guarded, fused) if turned else (fused, guarded)
        d.add("Q1", "Transistor_FET:Q_PMOS_GSD", "DMP3099L", "Package_TO_SOT_SMD:SOT-23",
              sch_at=(88.9, 76.2), pcb_at=(121.0, 111.0),
              nets={"1": "GATE", "2": source, "3": drain})  # fmt: skip
        d.add("R1", "Device:R", "10k", R_0603, sch_at=(88.9, 101.6), pcb_at=(121.0, 116.0),
              nets={"1": "GATE", "2": "GND"})  # fmt: skip
        if name != "fail-power-entry-clamp":
            d.add("D1", "Device:D_Zener", "SMAJ15A", "Diode_SMD:D_SMA", sch_at=(114.3, 88.9),
                  pcb_at=(128.0, 120.0), nets={"1": guarded, "2": "GND"})  # fmt: skip
    d.add("C1", "Device:C", "330n", C_0805, sch_at=(139.7, 88.9), pcb_at=(127.0, 107.0),
          nets={"1": guarded, "2": "GND"})  # fmt: skip
    d.add("U1", "Regulator_Linear:L7805", "L78M05", "Package_TO_SOT_SMD:TO-252-3_TabPin2",
          sch_at=(165.1, 76.2), pcb_at=(136.0, 111.0),
          nets={"1": guarded, "2": "GND", "3": "+5V"})  # fmt: skip
    d.add("C2", "Device:C", "100n", C_0805, sch_at=(190.5, 88.9), pcb_at=(136.0, 119.0),
          nets={"1": "+5V", "2": "GND"})  # fmt: skip
    d.add("J2", "Connector_Generic:Conn_01x02", "5V OUT", HEADER, sch_at=(215.9, 76.2),
          pcb_at=(146.0, 111.0), nets={"1": "+5V", "2": "GND"})  # fmt: skip
    d.power_nets["+12V"] = "+12V"
    d.flagged_nets = ["+12V", "GND"]
    if guarded == "VIN":
        d.power_nets["VIN"] = "VCC"
        d.flagged_nets.append("VIN")
    if name in ("pass-power-entry", "fail-power-entry-size"):
        # The way in, drawn by hand 0.25 mm wide: it carries 500 mA and not 3 A. The rest is not routed.
        d.track("+12V", [d.pad_at("J1", "1"), d.pad_at("F1", "1")], width=0.25)
    return d


def _usb(d: kicadgen.Design) -> kicadgen.Design:
    """A USB-C sink with no capacitor on VBUS."""
    d.files = {}
    d.power_nets["VBUS"] = "VBUS"
    d.add("J1", "Connector:USB_C_Receptacle_PowerOnly_6P", "USB-C", USB, sch_at=(38.1, 76.2),
          pcb_at=(106.0, 110.0), nets={"A9": "VBUS", "B9": "VBUS", "A5": "CC1", "B5": "CC2", "A12": "GND",
                                       "B12": "GND", "SH": "GND"})  # fmt: skip
    for ref, net, y in (("R1", "CC1", 101.6), ("R2", "CC2", 116.84)):
        d.add(ref, "Device:R", "5.1k", R_0603, sch_at=(76.2, y), pcb_at=(114.0, y + 4.0),
              nets={"1": net, "2": "GND"})  # fmt: skip
    d.add("U1", "Regulator_Linear:AP2127K-3.3", "AP2127K-3.3", "Package_TO_SOT_SMD:SOT-23-5",
          sch_at=(114.3, 76.2), pcb_at=(122.0, 110.0),
          nets={"1": "VBUS", "2": "GND", "3": "VBUS", "5": "+3V3"})  # fmt: skip
    d.add("C2", "Device:C", "1u", C_0805, sch_at=(139.7, 88.9), pcb_at=(128.0, 110.0),
          nets={"1": "+3V3", "2": "GND"})  # fmt: skip
    d.power_nets = {"VBUS": "VBUS", "+3V3": "+3V3", "GND": "GND"}
    d.flagged_nets = ["VBUS", "GND"]
    return d
