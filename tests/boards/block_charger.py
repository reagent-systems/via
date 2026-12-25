"""The board of the charger block's fixtures: 4.75 V to 5.25 V in on J1, the block of
tools/blocks_charger.py, the cell on J2 and the system's supply on J3.

`build(amps)` returns the design with the fast charge current `amps`. pass-block-charger asks 0.08 A, and
the block takes 6.8k for RISET: the SIM gate takes the charger's theta_ja, on no board its datasheet
names, 2 times, and at 0.15 A (3.6k) that gave 160 C at 40 C. refuse-block-charger-2x asks 0.3 A, and the
block refuses it: 1.8k would heat the charger to 160 C at 40 C. tests/test_blocks_charger.py works out
each by hand.
"""

from __future__ import annotations

import uuid
from pathlib import Path

# `workcenter design` puts Via's tools/ on the import path before it loads a design file.
import blocks
import kicadgen

HERE = Path(__file__).resolve().parent
HEADER_2 = "Connector_PinHeader_2.54mm:PinHeader_1x02_P2.54mm_Vertical"
HEADER_3 = "Connector_PinHeader_2.54mm:PinHeader_1x03_P2.54mm_Vertical"
R_0603 = "Resistor_SMD:R_0603_1608Metric"
C_0603 = "Capacitor_SMD:C_0603_1608Metric"
PACK = "ecss-q-st-30-11c-rev2"

# The parts the designer can buy, in the order the block should try them.
STOCK = [
    blocks.Stock("Vishay", "CRCW06031K80FKEA", "1.8k", R_0603),
    blocks.Stock("Vishay", "CRCW06033K60FKEA", "3.6k", R_0603),
    blocks.Stock("Vishay", "CRCW06036K80FKEA", "6.8k", R_0603),
    blocks.Stock("Vishay", "CRCW060310K0FKEA", "10k", R_0603),
    blocks.Stock("Vishay", "CRCW0603330RFKEA", "330", R_0603),
    blocks.Stock("Vishay", "CRCW06032K20FKEA", "2.2k", R_0603),
    blocks.Stock("Samsung", "CL10A106KP8NNN", "10u 10V", C_0603),
    blocks.Stock("Vishay", "VJ0603Y104KXJAC", "100n 16V", C_0603),
    blocks.Stock("Texas Instruments", "CSD17313Q2", "CSD17313Q2", "Package_SON:Texas_DQK"),
]
CELL = blocks.Cell(
    volts=(2.5, 4.3),
    charge_amps=0.5,
    discharge_amps=3.0,
    source="the fixture's cell, made up for tests/boards: 2.5 V to 4.3 V, 0.5 A in charge, 3 A in discharge",
)

# The row of the capacitors' maker's page, as tests/boards/block_buck.py holds it.
SOURCES = (
    "MPN,Kind,URL,File,Member,Revision,Dated,Subckt,Ngspice,SHA256,Checked,Note\n"
    "CL10A106KP8NNN,datasheet,https://weblib.samsungsem.com/mlcc/mlcc-ec-data-sheet.do?partNumber="
    "CL10A106KP8NNN,,,,,,,e7cb912bac00275e53505aa5870ec3543af75375920ac7fbb31cf92ebea3c182,2026-11-17,"
    "\"kept outside the workcenter's repository, whose fixtures hold no maker's file; the page's graph "
    "data (datasheetData) holds the DC bias and temperature curves, and each fetch differs in its session "
    'token and its time stamp"\n'
)


def build(amps: float) -> kicadgen.Design:
    d = kicadgen.Design(
        name="node",
        namespace=uuid.UUID("8b3f6c21-4d7e-4a90-b5c2-7e19d04f3a66"),
        outline=(100.0, 100.0, 140.0, 125.0),
        sheet="A4",
        # The library put R2's designator on a via the route drops, which the DRC gate's legend fails.
        place_designators=True,
    )
    d.power_nets = {"+5V": "+5V", "+BATT": "+BATT", "-BATT": "-BATT", "GND": "GND"}
    # +5V and GND arrive on J1, and -BATT, the cell's negative, on J2: no power-output pin drives them.
    # U1's OUT drives +BATT.
    d.flagged_nets = ["+5V", "GND", "-BATT"]
    d.add("J1", "Connector_Generic:Conn_01x03", "5V IN", HEADER_3, sch_at=(30.48, 66.04),
          pcb_at=(103.0, 110.0), nets={"1": "+5V", "2": "GND", "3": "CHG"})  # fmt: skip
    d.add("J2", "Connector_Generic:Conn_01x02", "CELL", HEADER_2, sch_at=(185.42, 63.5),
          pcb_at=(137.0, 104.0), nets={"1": "+BATT", "2": "-BATT"})  # fmt: skip
    d.add("J3", "Connector_Generic:Conn_01x02", "SYSTEM", HEADER_2, sch_at=(185.42, 88.9),
          pcb_at=(137.0, 116.0), nets={"1": "+BATT", "2": "GND"})  # fmt: skip
    block = blocks.charger(
        d,
        ic="BQ21040DBVR",
        protector="BQ29700DSER",
        vin=(4.75, 5.25),
        amps=amps,
        cell=CELL,
        load=1.0,
        ambient=(0.0, 40.0),
        pack=PACK,
        nets={"in": "+5V", "bat": "+BATT", "gnd": "GND", "cell": "-BATT", "chg": "CHG"},
        stock=STOCK,
        facts=HERE / "library" / "facts",
        sch_at=(50.8, 63.5),
        pcb_at=(108.0, 104.0),
    )
    # The transistors' joined drains by hand, square into each pad: the router met the block's own link at
    # pin 6 of each at 45 degrees, an acid trap (copper-defects, tools/copperdefects.py).
    for x in (121.0, 128.0):
        left, right = x - 0.975, x + 0.975
        turns = [(left, 115.0), (left, 113.9), (right, 113.9), (right, 115.0)]
        d.track("U2_FETS", turns)
    d.track("U2_FETS", [(121.975, 114.35), (127.025, 114.35)])
    # GND from R1 under R2's other pad to R2, square: the router left R1's pad on 2 tracks 45 degrees apart.
    d.track("GND", [(111.825, 109.0), (111.825, 110.0), (114.825, 110.0), (114.825, 109.0)])
    # C1 stands beside VIN and GND (tools/decoupling.py): +5V from U1's pin 6 over to C1's rail pad, and GND
    # from pin 5 under C1 to its other pad, each square into its pad.
    d.track("+5V", [(115.1375, 103.05), (118.225, 103.05), (118.225, 104.0)])
    d.track("GND", [(115.1375, 104.0), (116.6, 104.0), (116.6, 105.1), (119.775, 105.1), (119.775, 104.0)])
    # The ground of R4 on to that of Q2, square: the router left R4's pad at a slant for it.
    d.track("GND", [(121.825, 111.0), (121.825, 112.8), (129.8, 112.8), (129.8, 115.65)])
    # U2's DOUT to Q1's gate by hand, square out of each pad: down to a via, along the back under that
    # ground, and up into the gate from below. The router left U2's pad at a slant.
    d.track("U2_DOUT", [(124.425, 110.5), (124.425, 111.5)])
    d.via("U2_DOUT", 124.425, 111.5)
    d.track("U2_DOUT", [(124.425, 111.5), (124.425, 116.9), (120.025, 116.9)], layer="B.Cu")
    d.via("U2_DOUT", 120.025, 116.9)
    d.track("U2_DOUT", [(120.025, 116.9), (120.025, 115.65)])
    # +BATT from U1's pin 2 straight to C2's rail pad, which faces it.
    d.track("+BATT", [d.pad_at("U1", "2"), d.pad_at("C2", "1")])
    # GND the same way from R2 to R4 and from Q2 to J3.
    d.track("GND", [(114.825, 110.0), (114.825, 111.0), (121.825, 111.0), (121.825, 110.0)])
    d.track("GND", [(128.975, 115.65), (129.8, 115.65), (129.8, 118.54), (137.0, 118.54)])
    own = {
        "nets": {
            "GND": {"volts": [0, 0], "source": "the reference: J1 pin 2"},
            "CHG": {"volts": [0, 5.25], "source": "the host's pull-up on J1 pin 3, to the input at the most"},
        },
        "parts": {
            "J3.1": {"amps": 1.0, "source": "the system's load on J3: 1 A at the most, this fixture's own"}
        },
    }
    d.files = {
        "ratings.json": blocks.ratings_json(PACK, block.ratings, own),
        "parts.csv": blocks.parts_csv(block.rows),
        "library/sources.csv": SOURCES,
        **block.files,
    }
    return d
