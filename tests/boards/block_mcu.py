"""The board of the mcu block's fixtures: 3.3 V in on J1, the block of tools/blocks_mcu.py beside it.

`build(crystals)` returns the design with the crystals stocked in that order. pass-block-mcu stocks
Abracon ABS07-32.768KHZ-6-T and ABS25-32.768KHZ-12-T: the block passes over the first on its shunt
capacitance and takes the second. fail-block-mcu-2x stocks a made-up crystal with twice ABS25's ESR, and
the block refuses it by equation 5 of TI SLAA322D. tests/test_blocks_mcu.py works out both by hand.
"""

from __future__ import annotations

import json
import uuid
from pathlib import Path

# `workcenter design` puts Via's tools/ on the import path before it loads a design file.
import blocks
import kicadgen

CITES = {"ti-slaa322d": "section 3, page 8", "ti-slase35": "section 5.13, note 9, page 22"}
HERE = Path(__file__).resolve().parent
C_0603 = "Capacitor_SMD:C_0603_1608Metric"
C_0805 = "Capacitor_SMD:C_0805_2012Metric"
ABS07 = blocks.Stock(
    "Abracon", "ABS07-32.768KHZ-6-T", "32.768k ABS07", "Crystal:Crystal_SMD_3215-2Pin_3.2x1.5mm"
)
ABS25 = blocks.Stock(
    "Abracon", "ABS25-32.768KHZ-12-T", "32.768k ABS25", "Crystal:Crystal_SMD_Abracon_ABS25-4Pin_8.0x3.8mm"
)
TWICE = blocks.Stock(
    "made up", "FIXTURE-32K768-100K", "32.768k 100k", "Crystal:Crystal_SMD_Abracon_ABS25-4Pin_8.0x3.8mm"
)

# The parts the designer can buy beside the crystals, in the order the block should try them.
OTHERS = [
    blocks.Stock("Vishay", "VJ0603A180JXAAC", "18p", C_0603),
    blocks.Stock("Vishay", "VJ0603A220JXAAC", "22p", C_0603),
    blocks.Stock("Vishay", "VJ0603A270JXAAC", "27p", C_0603),
    blocks.Stock("made up", "FIXTURE-10U-16V", "10u 16V", C_0805),
    blocks.Stock("Vishay", "VJ0603Y104KXJAC", "100n", C_0603),
    blocks.Stock("Vishay", "VJ0805Y474KXJAC", "470n", C_0805),
    blocks.Stock("Vishay", "VJ0603Y102KXJAC", "1n", C_0603),
    blocks.Stock("Vishay", "CRCW060347K0FKEA", "47k", "Resistor_SMD:R_0603_1608Metric"),
]
# The board's own capacitance on each crystal pin: this fixture's estimate of its short traces, 1 pF.
STRAY = 1e-12
# What the crystal sees of it and of the pins: 1 pF and 2 pF on each pin, 2 pins in series.
STRAY_SEEN = {
    "value": 1.5e-12,
    "where": "(2 pF + 1 pF) / 2: SLASE35C section 5.13, note 9, page 22, 2 pF on each pin; the tracks' 1 pF "
    "on each pin is an estimate of this fixture",
}
# The supply: the output a TLV755P of 3.3 V holds, 3.2505 V to 3.3495 V (library/facts/ti-tlv755p.json). The
# programming tool drives RST and TEST at the board's own supply, and `workcenter ratings` judges each net
# at its own worst end: a supply 0.3 V wide or wider would put the top of it on RST beside DVCC at its
# bottom, over the datasheet's DVCC + 0.3 V.
VCC = (3.2505, 3.3495)


def build(crystals: list[blocks.Stock]) -> kicadgen.Design:
    d = kicadgen.Design(
        name="node",
        namespace=uuid.UUID("8f4c2a61-3d7e-4b19-a5c0-6e2d9b7f1a34"),
        outline=(100.0, 100.0, 140.0, 130.0),
        sheet="A4",
        # The library put U1's designator on a via the route drops, which the DRC gate's legend fails.
        place_designators=True,
    )
    d.power_nets = {"+3V3": "+3V3", "GND": "GND"}
    # +3V3 and GND arrive on J1: no power-output pin drives them.
    d.flagged_nets = ["+3V3", "GND"]
    header = "Connector_PinHeader_2.54mm:PinHeader_1x02_P2.54mm_Vertical"
    d.add("J1", "Connector_Generic:Conn_01x02", "3V3 IN", header,
          sch_at=(25.4, 63.5), pcb_at=(104.0, 126.0), nets={"1": "+3V3", "2": "GND"})  # fmt: skip
    block = blocks.mcu(
        d,
        ic="MSP430FR5720IRGE",
        vcc=VCC,
        stray=STRAY,
        nets=("+3V3", "GND"),
        stock=[*crystals, *OTHERS],
        facts=HERE / "library" / "facts",
        sch_at=(50.8, 63.5),
        pcb_at=(105.0, 102.0),
    )
    # +3V3 by hand, all of it: on 1 board of this file or another the router joined 2 of its tracks at 45
    # degrees (copper-defects, tools/copperdefects.py). C3 to R1, C4 and U1's pin 24; J2 to C5; U1's pin
    # 20 to C5's run, square; and J1 on the back, between 2 vias.
    d.track(
        "+3V3",
        [(106.05, 104.0), (106.4, 104.7), (106.4, 109.05), (107.9, 110.55), (108.175, 111.0),
         (108.55, 111.35), (109.9, 112.7), (112.5, 112.7), (112.95, 113.15), (113.375, 113.5),
         (113.8, 113.85), (114.45, 114.5), (115.5, 114.5), (115.65, 114.65), (115.75, 115.0625)],
    )  # fmt: skip
    d.track("+3V3", [(115.5, 114.5), (115.45, 114.55)])
    d.track(
        "+3V3",
        [(135.54, 108.54), (134.8, 108.95), (134.0, 109.75), (129.9, 109.75), (129.25, 110.4), (123.8, 110.4),
         (121.05, 113.15), (120.625, 113.5), (120.625, 114.3)],
    )  # fmt: skip
    d.track("+3V3", [(117.75, 115.0625), (117.75, 114.3), (121.25, 114.3), (121.25, 115.15)])
    d.via("+3V3", 121.25, 115.15)
    d.via("+3V3", 115.45, 114.55)
    d.track(
        "+3V3", [(104.0, 126.0), (104.8, 125.2), (115.45, 114.55), (116.05, 115.15), (121.25, 115.15)], "B.Cu"
    )
    own = {"nets": {"GND": {"volts": [0, 0], "source": "the reference: J1 pin 2"}}}
    d.files = {
        "ratings.json": blocks.ratings_json("nasa-eee-inst-002", block.ratings, own),
        "parts.csv": blocks.parts_csv(block.rows),
        # firmware-pins: the ERC gate asks for the firmware's pin map of every microcontroller
        "firmware-pins.json": '{"U1": {"no_firmware": "a fixture of the mcu block: none is written"}}\n',
    }
    return d


def oscillator(d: kicadgen.Design, up: float = 0.0, second: bool = True) -> kicadgen.Design:
    """The crystal guarded as TI SLAA322D section 3, page 8, says: ground on the back under it, its 2 wires
    drawn short and alike on the front with a capacitor at each end, no other track behind them; and the
    stray capacitance the crystal's load is judged with, in crystals.json. For the fixtures of
    crystal_board.py the crystal stands `up` mm further, or XOUT has no capacitor (`second` false)."""
    d.zone("GND", layers=("B.Cu",))
    for side in (1, -1) if second else (1,):  # each capacitor's own via to the ground pour, beside its pad
        x, y = 117.0 + side * 7.0, 109.75 - up
        d.track("GND", [(117.0 + side * 5.775, y), (x, y)], "F.Cu", width=0.3)
        d.via("GND", x, y)
    # AVSS (pin 23) stands between XOUT's wire and AVCC's: its own via, 1 mm up
    d.track("GND", [(116.25, 115.0), (116.25, 114.2), (116.05, 114.0)], "F.Cu", width=0.2)
    d.via("GND", 116.05, 114.0)
    for net, side in (("U1_XIN", 1), ("U1_XOUT", -1)):
        points = [(4.225, 109.75 - up), (1.6, 109.75 - up), (1.6, 112.0), (0.25, 113.35), (0.25, 115.0)]
        points = points if second or side > 0 else points[1:]
        d.track(net, [(round(117.0 + side * x, 4), y) for x, y in points], "F.Cu", width=0.2)
    d.keepout([(110.5, 102.0 - up), (123.5, 102.0 - up), (123.5, 114.8), (116.5, 114.8), (116.5, 113.4),
               (110.5, 113.4)], layers=("B.Cu",), name="crystal")  # fmt: skip
    for x1, x2 in ((110.0, 114.3), (119.7, 124.0)):  # and none on the front between it and its capacitors
        d.keepout([(x1, 102.0 - up), (x2, 102.0 - up), (x2, 108.9 - up), (x1, 108.9 - up)], name="crystal")
    d.files["crystals.json"] = json.dumps({"Y1": {"stray_farads": STRAY_SEEN}}, indent=2) + "\n"
    return d
