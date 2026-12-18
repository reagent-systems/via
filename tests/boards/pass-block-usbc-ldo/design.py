"""pass-block-usbc-ldo: the USB-C block feeding the linear regulator block, as the blocks skill joins 2
blocks: blocks.usbc's VBUS (4.75 to 5.5 V, USB 2.0's range the block states) into blocks.ldo's 3.3 V at
0.05 A on J2. J1's VBUS pins are its facts' source, and they alone hold VBUS up; U5's IN, a supply pin of
an IC whose facts give each pin a role, stands on it. The SIM gate raised KeyError 'outside' on this
shape (M374): the release candidate's recheck built it, and no fixture had it."""

from __future__ import annotations

import json
import uuid
from pathlib import Path

import blocks
import kicadgen

HERE = Path(__file__).resolve().parent
FACTS = HERE.parent / "library" / "facts"
R_0603 = "Resistor_SMD:R_0603_1608Metric"
C_0603 = "Capacitor_SMD:C_0603_1608Metric"
C_0805 = "Capacitor_SMD:C_0805_2012Metric"
HEADER = "Connector_PinHeader_2.54mm:PinHeader_1x0{}_P2.54mm_Vertical"
HEADERS = [
    (blocks.Stock("Sullins", "PRPC002SAAN-RC", "LOAD", HEADER.format(2)), 1),
    (blocks.Stock("Sullins", "PRPC003SAAN-RC", "DATA", HEADER.format(3)), 1),
    (blocks.Stock("Sullins", "PRPC002SAAN-RC", "CC", HEADER.format(2)), 1),
]
STOCK = [
    blocks.Stock("Vishay", "CRCW06035K10FKEA", "5.1k", R_0603),
    blocks.Stock("Texas Instruments", "TLV75533PDBVR", "TLV75533P", "Package_TO_SOT_SMD:SOT-23-5"),
    blocks.Stock(
        "Texas Instruments", "TLV75533PDRVR", "TLV75533P", "Package_SON:WSON-6-1EP_2x2mm_P0.65mm_EP1x1.6mm"
    ),
    blocks.Stock("Samsung", "CL10A106KP8NNN", "10u 10V", C_0603),
    blocks.Stock("Samsung", "CL10A475KO8NNN", "4.7u 16V", C_0603),
]
AMPS = 0.05
GROUND = 40e-6


def build() -> kicadgen.Design:
    d = kicadgen.Design(
        name="node",
        namespace=uuid.UUID("3d0f6a52-8f11-4b8e-9a43-0c7e2b9d5e61"),
        outline=(100.0, 100.0, 160.0, 135.0),
        sheet="A4",
        place_designators=True,
    )
    d.power_nets = {"VBUS": "VBUS", "+3V3": "+3V3", "GND": "GND"}
    d.flagged_nets = ["VBUS", "GND"]
    d.add("J2", "Connector_Generic:Conn_01x02", "LOAD", HEADER.format(2), sch_at=(203.2, 63.5),
          pcb_at=(155.0, 105.0), nets={"1": "+3V3", "2": "GND"})  # fmt: skip
    d.add("J3", "Connector_Generic:Conn_01x03", "DATA", HEADER.format(3), sch_at=(152.4, 88.9),
          pcb_at=(135.0, 105.0), nets={"1": "D+", "2": "D-", "3": "GND"})  # fmt: skip
    d.add("J4", "Connector_Generic:Conn_01x02", "CC", HEADER.format(2), sch_at=(152.4, 114.3),
          pcb_at=(112.0, 104.0), nets={"1": "CC1", "2": "CC2"})  # fmt: skip
    usb = blocks.usbc(d, amps=AMPS + GROUND, detects="1.5A", nets=("VBUS", "GND", "D+", "D-", "CC1", "CC2"),
                      stock=STOCK, facts=FACTS, sch_at=(50.8, 88.9), pcb_at=(120.0, 121.0))  # fmt: skip
    ldo = blocks.ldo(d, vin=(4.75, 5.5), vout=3.3, amps=AMPS, ambient=(0, 30), pack="nasa-eee-inst-002",
                     nets=("VBUS", "+3V3", "GND"), stock=STOCK, facts=FACTS,
                     sch_at=(127.0, 63.5), pcb_at=(140.0, 122.0),
                     refs={"ic": "U5", "input": "C5", "output": "C6"})  # fmt: skip
    d.zone("GND", layers=("F.Cu", "B.Cu"), connect="solid")
    own = {
        "nets": {"GND": {"volts": [0, 0], "source": "the reference: J1's GND pins and its shell"}},
        "parts": {
            "J2.1": {"amps": AMPS, "source": "the load on J2"},
            "J2.2": {"amps": AMPS, "source": "the load's return on J2"},
            **{f"J3.{p}": {"amps": 0, "source": "the data lines carry no steady current"} for p in "123"},
            **{
                f"J4.{p}": {"amps": 0, "source": "the part that reads CC takes no steady current"}
                for p in "12"
            },
        },
    }
    d.files = {
        "ratings.json": blocks.ratings_json("nasa-eee-inst-002", usb.ratings, ldo.ratings, own),
        "parts.csv": blocks.parts_csv(usb.rows + ldo.rows + blocks.rows_of(HEADERS)),
        **usb.files,
        **ldo.files,
        # the 2 blocks both write sim/corners.json: merged by hand, as the blocks skill says
        "sim/corners.json": json.dumps(
            {**json.loads(usb.files["sim/corners.json"]), **json.loads(ldo.files["sim/corners.json"])},
            indent=2,
        )
        + "\n",
    }
    return d
