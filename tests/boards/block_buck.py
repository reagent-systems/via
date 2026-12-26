"""The board of the buck block's fixtures: 5 V in on J1, the block of tools/blocks.py, 3.3 V out on J2.

`build(amps)` returns the design with the load `amps` on J2. pass-block-buck asks 0.5 A, and the block
takes the first stocked inductor, Bourns SRN2010TA-2R2M; pass-block-buck-2x asks 1.0 A, and the block
takes Coilcraft XAL4020-222MEC. tests/test_blocks.py works out both by hand.
"""

from __future__ import annotations

import uuid
from pathlib import Path

# `workcenter design` puts Via's tools/ on the import path before it loads a design file.
import blocks
import kicadgen

HERE = Path(__file__).resolve().parent
HEADER_2 = "Connector_PinHeader_2.54mm:PinHeader_1x02_P2.54mm_Vertical"
R_0603 = "Resistor_SMD:R_0603_1608Metric"
C_0603 = "Capacitor_SMD:C_0603_1608Metric"
C_0805 = "Capacitor_SMD:C_0805_2012Metric"

# The parts the designer can buy, in the order the block should try them.
STOCK = [
    blocks.Stock("Bourns", "SRN2010TA-2R2M", "2.2u SRN2010TA", "Inductor_SMD:L_Wuerth_MAPI-2010"),
    blocks.Stock("Coilcraft", "XAL4020-222MEC", "2.2u XAL4020", "Inductor_SMD:L_Coilcraft_XAL4020-XXX"),
    blocks.Stock("Vishay", "CRCW0603100KFKEA", "100k", R_0603),
    blocks.Stock("Vishay", "CRCW0603453KFKEA", "453k", R_0603),
    blocks.Stock("Vishay", "CRCW0603470KFKEA", "470k", R_0603),
    blocks.Stock("made up", "FIXTURE-10U-16V", "10u 16V", C_0805),
    blocks.Stock("Samsung", "CL10A106KP8NNN", "10u 10V", C_0603),
]

# The row of the output capacitors' maker's page, as tests/boards/fail-sim-bias/library/sources.csv holds
# it: the SIM gate runs C2 and C3 on the curves of their facts only when this row names its SHA256.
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
        namespace=uuid.UUID("5d0e3a7c-2b41-4c8e-9f6a-1e7b3c9d2a58"),
        outline=(100.0, 100.0, 140.0, 125.0),
        sheet="A4",
    )
    d.power_nets = {"+5V": "+5V", "+3V3": "+3V3", "GND": "GND"}
    # +5V and GND arrive on J1, and +3V3 stands behind the inductor: no power-output pin drives them.
    d.flagged_nets = ["+5V", "+3V3", "GND"]
    d.add("J1", "Connector_Generic:Conn_01x02", "5V IN", HEADER_2, sch_at=(50.8, 76.2), pcb_at=(104.0, 112.0),
          nets={"1": "+5V", "2": "GND"})  # fmt: skip
    d.add("J2", "Connector_Generic:Conn_01x02", "LOAD", HEADER_2, sch_at=(203.2, 76.2), pcb_at=(136.0, 112.0),
          nets={"1": "+3V3", "2": "GND"})  # fmt: skip
    block = blocks.buck(
        d,
        ic="TLV62569DBVR",
        vin=(4.75, 5.25),
        vout=3.3,
        amps=amps,
        nets=("+5V", "+3V3", "GND"),
        stock=STOCK,
        facts=HERE / "library" / "facts",
        sch_at=(76.2, 76.2),
        pcb_at=(108.0, 106.0),
    )
    _draw_the_rest(d)
    own = {
        "nets": {"GND": {"volts": [0, 0], "source": "the reference: J1 pin 2"}},
        "parts": {
            "J2.1": {"amps": amps, "source": f"the load on J2: {amps:g} A at the most, this fixture's own"}
        },
    }
    d.files = {
        "ratings.json": blocks.ratings_json("nasa-eee-inst-002", block.ratings, own),
        "parts.csv": blocks.parts_csv(block.rows),
        "library/sources.csv": SOURCES,
        **block.files,
    }
    return d


def _draw_the_rest(d: kicadgen.Design) -> None:
    """What the block leaves to the router, drawn by hand, so that `workcenter design` alone writes the
    whole board: the input, the enable pin's link by B.Cu, the switch node, the feedback and the output.
    GND is poured on both faces."""
    at = d.pad_at
    jack, cap = at("J1", "1"), at("C1", "1")
    d.track("+5V", [jack, (jack[0], cap[1]), cap], width=0.5)
    enable, vin = at("U1", "1"), at("U1", "4")
    # Square out of the enable pad, then aside: the via stands clear of U1's designator.
    down, left = (enable[0] + 0.5, enable[1] + 1.2), (vin[0] - 1.3, vin[1])
    d.track("+5V", [enable, (enable[0], down[1]), down])
    d.via("+5V", *down)
    d.track("+5V", [down, (left[0], down[1]), left], "B.Cu")
    d.via("+5V", *left)
    d.track("+5V", [left, vin])
    d.track("U1_SW", [at("U1", "3"), at("L1", "1")], width=0.4)
    feed, top, bottom = at("U1", "5"), at("R1", "2"), at("R2", "1")
    d.track("U1_FB", [feed, (feed[0], top[1])])
    d.track("U1_FB", [top, bottom])
    coil, first, last, load = at("L1", "2"), at("C2", "1"), at("C3", "1"), at("J2", "1")
    d.track("+3V3", [coil, (first[0], coil[1])], width=0.5)
    d.track("+3V3", [first, last, (last[0], load[1]), load], width=0.5)
    d.zone("GND", layers=("F.Cu", "B.Cu"))
    for ref, number, dx in (("C1", "2", 1.2), ("C2", "2", 1.2), ("C3", "2", 1.2), ("R2", "2", -1.2)):
        x, y = at(ref, number)
        d.track("GND", [(x, y), (x + dx, y)])
        d.via("GND", x + dx, y)
