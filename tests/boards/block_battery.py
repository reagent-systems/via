"""The boards of the battery blocks' fixtures (tools/blocks_battery.py): 1 small board for each block,
its parts from the fixtures' stock, and the same board with 1 number changed so that the block refuses it.

`build(name)` writes the board of pass-block-<name>; `build(name, fault=True)` is fail-block-<name>'s.
tests/test_blocks_battery.py works each sum out by hand.

    protect   a cell of 2.5 V to 4.3 V into 0.5 A; the fault draws 1.5 A, which trips the protector
    shunt     0.2 A to 2 A on a 3.3 V ADC; the fault reads 4 A, over the amplifier's swing
    switch    a heater of 0.5 A behind 47 uF with 150 mA of inrush; the fault draws 2.5 A
    ntc       a 10 kohm NTC on a 12 bit ADC from -20 C to 60 C; the fault reads 30 C and 31 C on 4 bits
    guard     a cell's 3.0 V to 4.2 V into 0.5 A in front of parts that take 12 V; the fault's take 6 V
    swd       the debug header with 5 test pads; the fault names 2 pads for 5 signals
    sensor    a TMP117 at 0x48 on a fast-mode bus of 100 pF; the fault asks for 0x50
    display   a 10-contact connector behind a switch; the fault names contact 11
"""

from __future__ import annotations

import uuid
from pathlib import Path

# `workcenter design` puts Via's tools/ on the import path before it loads a design file.
import blocks
import kicadgen

CITES = {"ti-slvsdw8b": "section 10.2.1, page 17: 47 uF and 150 mA, the design example's numbers"}
HERE = Path(__file__).resolve().parent
FACTS = HERE / "library" / "facts"
HEADER_2 = "Connector_PinHeader_2.54mm:PinHeader_1x02_P2.54mm_Vertical"
HEADER_3 = "Connector_PinHeader_2.54mm:PinHeader_1x03_P2.54mm_Vertical"
R_0603 = "Resistor_SMD:R_0603_1608Metric"
C_0603 = "Capacitor_SMD:C_0603_1608Metric"
SOT23_5 = "Package_TO_SOT_SMD:SOT-23-5"
RAIL = (3.135, 3.465)  # 3.3 V less and plus 5 %, the fixtures' supply


def res(value: str, code: str) -> blocks.Stock:
    return blocks.Stock("Vishay", f"CRCW0603{code}FKEA", value, R_0603)


STOCK = [
    res("4.7k", "4K70"), res("2.2k", "2K20"), res("330", "330R"), res("10k", "10K0"), res("12k", "12K0"),
    res("100k", "100K"),
    blocks.Stock("Vishay", "VJ0603Y104KXJCW1BC", "100n", C_0603),
    blocks.Stock("Vishay", "VJ0603Y102KXJCW1BC", "1n", C_0603),
    blocks.Stock("Samsung Electro-Mechanics", "CL10A475KO8NNN", "4.7u", C_0603),
    blocks.Stock("Texas Instruments", "CSD17313Q2", "CSD17313Q2", "Package_SON:Texas_DQK"),
    blocks.Stock("Texas Instruments", "INA180A4IDBVR", "INA180", SOT23_5),
    blocks.Stock("Vishay", "WSKW06125L000FEA", "5m", "Resistor_SMD:R_Shunt_Vishay_WSKW0612"),
    blocks.Stock("Vishay", "MSS1P3L-M3/89A", "MSS1P3L", "Diode_SMD:D_MicroSMP_LargeCathode"),
    blocks.Stock("Vishay", "NTCS0603E3103FLT", "10k", R_0603),
    blocks.Stock("Vishay", "MFU0603FF00750P500", "0.75A", "Fuse:Fuse_0603_1608Metric"),
    blocks.Stock("Vishay", "MFU0603FF01000P500", "1A", "Fuse:Fuse_0603_1608Metric"),
    blocks.Stock("Diodes Incorporated", "DMG2305UX-7", "DMG2305UX", "Package_TO_SOT_SMD:SOT-23"),
    blocks.Stock("Vishay", "SMF5V0A-E3-08", "SMF5V0A", "Diode_SMD:D_SOD-123F"),
]  # fmt: skip
CELL = blocks.Cell(
    volts=(2.5, 4.3),
    charge_amps=0.5,
    discharge_amps=3.0,
    source="the fixture's cell, made up for tests/boards: 2.5 V to 4.3 V, 0.5 A in charge, 3 A in discharge",
)
NAMES = ("protect", "shunt", "switch", "ntc", "guard", "swd", "sensor", "display")
# The symbol of KiCad's power library that draws each flagged net: a PWR_FLAG stands on a power symbol, and
# `workcenter design` refuses a flagged net with none (Design.check_power_nets).
POWER = {"GND": "GND", "+3V3": "+3V3", "CELL+": "+BATT", "CELL-": "-BATT", "BAT": "+BATT", "VIN": "VCC"}


def board(name: str) -> kicadgen.Design:
    d = kicadgen.Design(
        name=name,
        namespace=uuid.uuid5(uuid.UUID("5b0f4c1e-93a7-4d2b-8e60-71c2a9d3f4b8"), name),
        outline=(100.0, 100.0, 150.0, 130.0),
        sheet="A4",
    )
    d.power_nets = {"GND": "GND"}
    return d


def flag(d, *nets: str) -> None:
    """A PWR_FLAG on each of `nets`, each drawn by its power symbol (POWER), before the block adds a part."""
    d.flagged_nets = list(nets)
    d.power_nets |= {net: POWER[net] for net in nets}


def header(d, ref: str, value: str, nets: list[str], at: tuple[float, float], y: float) -> None:
    symbol, footprint = {2: ("Conn_01x02", HEADER_2), 3: ("Conn_01x03", HEADER_3)}[len(nets)]
    d.add(ref, f"Connector_Generic:{symbol}", value, footprint, sch_at=(38.1, y), pcb_at=at,
          nets={str(i): net for i, net in enumerate(nets, start=1)})  # fmt: skip


def build(name: str, fault: bool = False, placed: bool = True) -> kicadgen.Design:  # noqa: PLR0912, PLR0915
    """The board of 1 block. `placed=False` gives the block no `pcb_at`: its parts are the placer's."""
    d = board(name)
    common = {
        "stock": STOCK,
        "facts": FACTS,
        "sch_at": (76.2, 76.2),
        "pcb_at": (112.0, 112.0) if placed else None,
    }
    own: dict = {"GND": {"volts": [0, 0], "source": "the reference"}}
    rows: list[blocks.Row] = []
    rail = {
        "volts": list(RAIL),
        "source": "the supply on the header: 3.3 V less and plus 5 %, this fixture's own",
    }
    logic = {
        "volts": [0, RAIL[1]],
        "source": "a signal of the 3.3 V supply's logic, from the header: 0 V to the supply",
    }
    if name == "protect":
        header(d, "J1", "CELL", ["CELL+", "CELL-"], (104.0, 106.0), 76.2)
        header(d, "J2", "PACK", ["CELL+", "GND"], (104.0, 122.0), 101.6)
        flag(d, "CELL+", "CELL-", "GND")
        block = blocks.protect(
            d, cell=CELL, amps=1.5 if fault else 0.5, nets=("CELL+", "CELL-", "GND"), **common
        )
        own["CELL+"] = {"volts": list(CELL.volts), "source": CELL.source}
    elif name == "shunt":
        header(d, "J1", "LINE", ["BAT", "LOAD"], (104.0, 106.0), 76.2)
        header(d, "J2", "ADC", ["+3V3", "ISENSE", "GND"], (104.0, 120.0), 101.6)
        flag(d, "+3V3", "GND", "BAT")
        block = blocks.shunt(
            d, amps=(0.2, 4.0 if fault else 2.0), full_scale=3.3, supply=RAIL, bus=(3.0, 4.2),
            nets=("BAT", "LOAD", "ISENSE", "+3V3", "GND"), **common,
        )  # fmt: skip
        # No span is stated for ISENSE: the amplifier's output follows its own supply, and a span to the
        # supply's greatest would stand over the limit of OUT at the supply's least.
        own |= {"+3V3": rail, "BAT": {"volts": [3.0, 4.2], "source": "the line on J1: 1 lithium cell"}}
    elif name == "switch":
        # A heater, not a motor: the stock's only rectifier, MSS1P3L, gives VF 0.39 V at 0.5 A, under the
        # switch's VOUT of -0.3 V, so the block refuses a motor of 0.5 A with it
        # (test_switch_refuses_a_flyback_diode_that_pulls_vout_under_its_least).
        header(d, "J1", "IN", ["+3V3", "HEATER_ON", "GND"], (104.0, 106.0), 76.2)
        header(d, "J2", "HEATER", ["HEATER", "GND"], (104.0, 122.0), 101.6)
        flag(d, "+3V3", "GND")
        block = blocks.switch(
            d, vin=RAIL, amps=2.5 if fault else 0.5, ambient=60, nets=("+3V3", "HEATER", "HEATER_ON", "GND"),
            load_farads=47e-6, inrush=0.15, **common,
        )  # fmt: skip
        own |= {
            "HEATER_ON": logic,
            "HEATER": {"volts": [0, RAIL[1]], "source": "the switch's output: 0 V to its input"},
        }
    elif name == "ntc":
        header(d, "J1", "ADC", ["+3V3", "TEMP", "GND"], (104.0, 106.0), 76.2)
        flag(d, "+3V3", "GND")
        block = blocks.ntc(
            d, vref=RAIL, bits=4 if fault else 12, celsius=(30, 31) if fault else (-20, 0, 25, 45, 60),
            nets=("+3V3", "TEMP", "GND"), filter_farads=100e-9, **common,
        )  # fmt: skip
        own |= {
            "+3V3": rail,
            "TEMP": {"volts": [0, RAIL[1]], "source": "the divider's tap: 0 V to its reference"},
        }
    elif name == "guard":
        header(d, "J1", "IN", ["VIN", "GND"], (104.0, 106.0), 76.2)
        header(d, "J2", "OUT", ["VSYS", "GND"], (104.0, 122.0), 101.6)
        flag(d, "VIN", "GND")
        block = blocks.guard(
            d, vin=(3.0, 4.2), amps=0.5, withstand=6.0 if fault else 12.0, inrush=(22e-6, 0.5),
            nets=("VIN", "VSYS", "GND"), **common,
        )  # fmt: skip
        own["VSYS"] = {"volts": [0, 4.2], "source": "the guard's output: 0 V to its input's greatest"}
    elif name == "swd":
        header(d, "J2", "TARGET", ["+3V3", "GND"], (104.0, 106.0), 76.2)
        flag(d, "+3V3", "GND")
        block = blocks.swd(
            d, nets=("+3V3", "SWDIO", "SWCLK", "GND"), reset="NRST", sch_at=common["sch_at"],
            pcb_at=common["pcb_at"], refs={"pads": "TP1 TP2"} if fault else None,
        )  # fmt: skip
        d.zone("GND", layers=("B.Cu",))  # whole ground under SWCLK, which the DRC gate asks
        own |= {"+3V3": rail} | dict.fromkeys(("SWDIO", "SWCLK", "NRST"), logic)
    elif name == "sensor":
        header(d, "J1", "3V3 IN", ["+3V3", "GND"], (104.0, 106.0), 76.2)
        header(d, "J2", "I2C", ["SDA", "SCL"], (104.0, 122.0), 101.6)
        flag(d, "+3V3", "GND")
        block = blocks.sensor(
            d, ic="TMP117AIDRVR", address=0x50 if fault else 0x48, volts=RAIL, speed="fast",
            nets=("SDA", "SCL", "+3V3", "GND"), farads=100e-12, **common,
        )  # fmt: skip
        rows.append(blocks.Row("I2C", HEADER_2, 1, "made up", "FIXTURE-HEADER-I2C"))
    elif name == "display":
        header(d, "J2", "IN", ["+3V3", "DISP_ON", "GND"], (104.0, 106.0), 76.2)
        header(d, "J3", "BUS", ["SCL", "SDA", "RES"], (104.0, 122.0), 101.6)
        flag(d, "+3V3", "GND")
        block = blocks.display(
            d, connector="FH12-10S-0.5SH(55)", pins={"1": "GND", "3": "SCL", "4": "SDA", "5": "RES"},
            supply_pins=("11",) if fault else ("2",), vin=RAIL, amps=0.05, ambient=60, inrush=0.1,
            nets=("+3V3", "DISP_ON", "GND"), **common,
        )  # fmt: skip
        own |= dict.fromkeys(("DISP_ON", "SCL", "SDA", "RES"), logic)
    else:
        raise ValueError(f"block_battery: {name!r} is none of {', '.join(NAMES)}")
    d.block = block
    d.files = {
        "ratings.json": blocks.ratings_json("nasa-eee-inst-002", block.ratings, {"nets": own}),
        "parts.csv": blocks.parts_csv(block.rows + rows),
        **block.files,
    }
    return d


def by_rules(name: str, spacing: float | None = None) -> kicadgen.Design:
    """The board of 1 block, its parts placed by the block's own rules (tools/placer.py) round the
    headers, its own tracks drawn and its net classes on: what pass-block-<name> builds and routes."""
    import placer

    d = build(name, placed=False)
    d.place_designators = True
    rules = placer.Rules(spacing=spacing)
    d.block.place(rules)
    placer.place(d, rules)
    d.block.finish(d)
    d.block.net_classes(d)

    # Links by hand, square into each pad: the router left tracks 45 degrees apart on 2 nets, an acid trap,
    # and brought 4 more into the flat side of a pad at 45 degrees (copper-defects, tools/copperdefects.py).
    def middle(ref: str, pad: str) -> tuple[float, float]:
        box = d.pad_box(ref, pad)
        return (box.x1 + box.x2) / 2, (box.y1 + box.y2) / 2

    if name == "protect":  # the joined drains, on 1 line between the 2 transistors
        line = 110.35
        for ref in ("Q1", "Q2"):
            for near, far in (("1", "2"), ("6", "5")):
                x, y = middle(ref, far)
                d.track("U1_MID", [(x, y), (x, middle(ref, near)[1]), (x, line)])
        d.track("U1_MID", [(middle("Q1", "6")[0], line), (middle("Q2", "6")[0], line)])
        # R1 up into C1's pad, where the track turns, and across into U1
        r1, u1 = middle("R1", "2"), middle("U1", "5")
        d.track("U1_BAT", [r1, (r1[0], u1[1]), u1])
    elif name == "ntc":  # from R1 down to C1 and on into J1
        c1 = middle("C1", "1")
        d.track("TEMP", [middle("R1", "2"), c1, (middle("J1", "2")[0], c1[1])])
    elif name == "display":  # U1's 2 output pins: up into the gap between its 2 rows, across, and down
        a, b = middle("U1", "5"), middle("U1", "6")
        lane = (d.pad_box("U1", "1").y2 + d.pad_box("U1", "6").y1) / 2
        d.track("J1_VDD", [a, (a[0], lane), (b[0], lane), b])
        # U1's input out through the middle of the gap to R1, down to C1's height and into C1
        u1, c1 = middle("U1", "1"), middle("C1", "1")
        gap = (d.pad_box("U1", "1").x2 + d.pad_box("R1", "1").x1) / 2
        d.track("+3V3", [u1, (gap, u1[1]), (gap, c1[1]), c1])
    elif name == "shunt":  # J2 up to C1's height, through C1 and up into U1
        j2, c1, u1 = middle("J2", "1"), middle("C1", "1"), middle("U1", "5")
        d.track("+3V3", [j2, (j2[0], c1[1]), c1, (u1[0], c1[1]), u1])
    elif name == "switch":  # U1 across to C1, and from the middle of the gap between them down into C2
        u1, c1, c2 = middle("U1", "1"), middle("C1", "1"), middle("C2", "1")
        gap = (d.pad_box("U1", "1").x2 + d.pad_box("C1", "1").x1) / 2
        d.track("+3V3", [(u1[0], c1[1]), c1])
        d.track("+3V3", [(gap, c1[1]), (gap, c2[1])])
    return d
