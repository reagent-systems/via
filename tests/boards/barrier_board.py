#!/usr/bin/env python3
"""The boards of the isolation fixtures: `pass-barrier` and the 4 `fail-barrier-*`.

60 x 40 mm, 4 layers. /LINE and PGND on the left, /SIG and GND on the right, a 6 mm strip with no copper
between them on every layer, and an optocoupler across it. 2 M3 holes that join no net, and the enclosure
bears on the left edge. mounting.json states 2 barriers: line to logic, and the line side's 0 V to the
chassis, each with the distances of MIL-HDBK-454C's table 69-I. KiCad's DRC finds 0 errors on each board:
what is wrong is wrong to tools/isolation.py alone, but for `edge`. The 3 boards with holes state in
mechanical.json that they are mounted in nothing. With --strict each board with the optocoupler is red on
3 lines of other checks: KiCad's symbol Isolator:PC817 names no pin (`return path`, `decoupling`), and no
drawing of its package is held (`footprint-drawing`).

pass:   both barriers hold on every layer, and the optocoupler is named as a bridge.
inner:  the PGND plane of In1.Cu alone runs 5 mm into the strip, 1 mm from the GND plane.
bridge: a capacitor joins PGND to GND across the strip, and nothing names it.
edge:   no barrier; a GND plane on In2.Cu that runs to the board's edge: the project's own edge clearance
        is 0. `edge-hole copper-edge` fails it (tools/edgeparts.py); `inspect isolation` prints the distance.
shell:  no barrier; a USB-A socket whose shell is on GND, and a window in the solder mask over a track of
        /SIG under it.

    python3 tests/boards/barrier_board.py            # write the 5 fixtures
    python3 tests/boards/barrier_board.py <variant> <folder>
"""

from __future__ import annotations

import json
import sys
import uuid
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parents[1] / "tools"))
import kicadgen  # noqa: E402

# The document the 2 barriers take their distances from, by its id in rules/references/index.json.
CITES = {
    "mil-hdbk-454c": "guideline 69, table 69-I, page 69-2",
    "sharp-op18002en": "page 4, Isolation voltage and note 2",
}
PIN = "Connector_PinHeader_2.54mm:PinHeader_1x01_P2.54mm_Vertical"
USB = "Connector_USB:USB_A_Molex_67643_Horizontal"
ALL = ("F.Cu", "In1.Cu", "In2.Cu", "B.Cu")
VARIANTS = ("pass", "inner", "bridge", "edge", "shell")
TABLE = "MIL-HDBK-454C, guideline 69, table 69-I, page 69-2"
FUSED = {"mm": 3.0, "source": f"{TABLE}: 150 to 300 V, condition B, enclosure I"}
LIMITED = {"mm": 1.5, "source": f"{TABLE}: 0 to 150 V, condition A, enclosure I"}
BARRIERS = {
    "line to logic": {
        "a": {"nets": ["/LINE", "PGND"]},
        "b": {"nets": ["*"]},
        "clearance": FUSED,
        "creepage": FUSED,
        "bridges": {
            "U1": {
                "why": "carries the line's state to the logic by light",
                "rating": "5000 V RMS for 1 minute",
                "source": "PC817XxNSZ1B Series, OP18002EN, page 4: Viso(rms) 5 kV, AC for 1 minute",
            }
        },
    },
    "0 V to chassis": {
        "a": {"nets": ["/LINE", "PGND"]},
        "b": {"chassis": True, "edges": {"left": 0}},
        "clearance": LIMITED,
        "creepage": LIMITED,
    },
}
# The window in the solder mask of the shell board, over /SIG's track under the socket's body.
WINDOW = (
    '\t(gr_rect (start 129 119.5) (end 131 120.5) (stroke (width 0) (type solid)) (fill yes) (layer "F.Mask")'
    ' (uuid "8e0c2f5a-5b0e-4d52-9a55-0b6d5c1f7e21"))\n'
)


def folder(variant: str) -> Path:
    return HERE / ("pass-barrier" if variant == "pass" else f"fail-barrier-{variant}")


def disc(x: float, y: float, r: float) -> list[tuple[float, float]]:
    return [(x + r, y + r), (x - r, y + r), (x - r, y - r), (x + r, y - r)]


class Unheld(kicadgen.Design):
    """A design as a board drawn by hand is: nothing keeps its pour off the edge (Design.pullbacks)."""

    def pullbacks(self) -> list[dict]:
        return []


def build(variant: str) -> kicadgen.Design:
    d = (Unheld if variant == "edge" else kicadgen.Design)(
        name="barrier",
        namespace=uuid.uuid5(uuid.UUID("7d0b6a1e-93c4-4f0f-8a52-61b8f0c7d3a9"), variant),
        outline=(100.0, 100.0, 160.0, 140.0),
        copper_layers=4,
    )
    if variant in ("edge", "shell"):
        d.power_nets = {"GND": "GND"}
        d.flagged_nets = ["GND"]
        pins = (
            ("J1", "GND", 110, 110),
            ("J2", "GND", 150, 130),
            ("J3", "SIG", 115, 120),
            ("J4", "SIG", 145, 120),
        )
    else:
        d.power_nets = {"GND": "GND", "PGND": "GNDPWR"}
        d.flagged_nets = ["GND", "PGND"]
        pins = (
            ("J1", "LINE", 112, 118),
            ("J2", "PGND", 112, 128),
            ("J3", "GND", 148, 112),
            ("J4", "SIG", 148, 122),
        )
    for k, (ref, net, x, y) in enumerate(pins):
        at = (50.8 + 25.4 * k, 50.8)
        d.add(ref, "Connector_Generic:Conn_01x01", net, PIN, sch_at=at, pcb_at=(x, y), nets={"1": net})
    if variant == "edge":
        d.rules = {"min_copper_edge_clearance": 0.0}
        d.track("SIG", [(115.0, 120.0), (145.0, 120.0)], layer="F.Cu")
        d.zone("GND", layers=("In2.Cu",), polygon=d.outline_polygon(0.0))
        return d
    if variant == "shell":
        d.add(
            "J5", "Connector:USB_A", "USB", USB, sch_at=(76.2, 101.6), nets={"4": "GND", "SH": "GND"},
            pcb_at=(126.5, 113.0),
        )  # fmt: skip
        d.no_fastener("J5", "the 2 tabs of the socket's own shell")
        d.designator("J5", 130.0, 109.0)
        d.track("SIG", [(115.0, 120.0), (145.0, 120.0)], layer="F.Cu")
        d.zone("GND", layers=("In2.Cu",), polygon=d.outline_polygon(1.0))
        return d
    d.add(
        "U1", "Isolator:PC817", "PC817", "Package_DIP:DIP-4_W7.62mm", sch_at=(76.2, 101.6),
        nets={"1": "LINE", "2": "PGND", "3": "GND", "4": "SIG"}, pcb_at=(126.19, 118.0),
    )  # fmt: skip
    if variant == "bridge":
        d.add(
            "C1", "Device:C", "1nF", "Capacitor_THT:C_Disc_D10.5mm_W5.0mm_P7.50mm", sch_at=(127.0, 101.6),
            nets={"1": "PGND", "2": "GND"}, pcb_at=(126.25, 130.0),
        )  # fmt: skip
    d.track("LINE", [(112.0, 118.0), (126.19, 118.0)], layer="F.Cu")
    d.track("SIG", [(148.0, 122.0), (138.0, 122.0), (138.0, 118.0), (133.81, 118.0)], layer="F.Cu")
    for ref, at in (("H1", (108.0, 108.0)), ("H2", (152.0, 132.0))):
        d.mounting_hole(
            ref, at, fastener="M3", front="washer", back="standoff", bond="none", sch_at=(at[0] + 25, 127.0)
        )
    # The room of the chassis barrier round H1's washer: 1.6 + 2.241 + 1.5 mm from its centre.
    d.keepout(disc(108.0, 108.0, 5.5), layers=ALL, pours=True)
    left = {ly: 127.0 for ly in ALL} | ({"In1.Cu": 132.0} if variant == "inner" else {})
    for layer in ALL:
        x = left[layer]
        d.zone("PGND", layers=(layer,), polygon=[(102.0, 101.0), (x, 101.0), (x, 139.0), (102.0, 139.0)])
        d.zone(
            "GND", layers=(layer,), polygon=[(133.0, 101.0), (159.0, 101.0), (159.0, 139.0), (133.0, 139.0)]
        )
    d.isolation = {"barriers": BARRIERS}
    # A board with a mounting hole is mounted in something: part-clearance asks what space that leaves.
    stated = {"part-clearance": {"enclosure": {"none": "a fixture of the gates: it is mounted in nothing"}}}
    d.files["mechanical.json"] = json.dumps(stated, indent=2) + "\n"
    return d


def write(variant: str, out: Path) -> None:
    d = build(variant)
    d.write(out)
    if variant == "shell":
        pcb = out / "barrier.kicad_pcb"
        text = pcb.read_text(encoding="utf-8").rstrip().removesuffix(")")
        pcb.write_text(text + WINDOW + ")\n", encoding="utf-8")


def main(argv: list[str]) -> int:
    for variant in [argv[1]] if argv[1:] else VARIANTS:
        out = Path(argv[2]) if argv[2:] else folder(variant)
        write(variant, out)
        print(f"wrote {out}")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
