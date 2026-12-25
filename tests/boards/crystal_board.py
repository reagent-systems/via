"""The boards of the crystal layout check's fixtures: pass-block-mcu's board with 1 thing wrong in each.

Each fixture's own `design.py` calls `build()` with its variant; regenerate with
`workcenter design tests/boards/<fixture>/design.py --route`. The board that passes is pass-block-mcu:
`block_mcu.oscillator` draws its crystal's wires, its ground and its statement of the stray capacitance.
The sums are in tests/test_crystal_layout_drc.py.

far:    Y1, C1 and C2 stand 9 mm further from U1, on a board 10 mm taller.
load:   C1 and C2 are 33 pF.
nocap:  C2 is not on the board: XOUT has no load capacitor.
under:  U1_RST runs on B.Cu across the crystal, and cuts the ground pour under it.
ground: no ground pour: the crystal stands over bare board.
start:  Y1 is the made-up crystal of twice ABS25's ESR.
"""

from __future__ import annotations

import uuid

import block_mcu
import kicadgen

NAMESPACE = {
    "far": "8f4c2a61-3d7e-4b19-a5c0-6e2d9b7f1b01",
    "load": "8f4c2a61-3d7e-4b19-a5c0-6e2d9b7f1b02",
    "nocap": "8f4c2a61-3d7e-4b19-a5c0-6e2d9b7f1b03",
    "under": "8f4c2a61-3d7e-4b19-a5c0-6e2d9b7f1b04",
    "ground": "8f4c2a61-3d7e-4b19-a5c0-6e2d9b7f1b05",
    "start": "8f4c2a61-3d7e-4b19-a5c0-6e2d9b7f1b06",
}


def build(variant: str) -> kicadgen.Design:
    d = block_mcu.build([block_mcu.ABS25])
    d.namespace = uuid.UUID(NAMESPACE[variant])
    parts = {p.ref: p for p in d.parts}
    # A fixture of the DRC gate asks for no ratings: the block's own fixture, pass-block-mcu, holds them.
    d.files.pop("ratings.json")
    if variant == "far":
        d.outline = (100.0, 90.0, 140.0, 130.0)
        for ref in ("Y1", "C1", "C2"):
            x, y = parts[ref].pcb_at
            parts[ref].pcb_at = (x, y - 9.0)
    if variant == "load":
        parts["C1"].value = parts["C2"].value = "33p"
        d.files["parts.csv"] = (
            d.files["parts.csv"].replace("22p,", "33p,").replace("VJ0603A220", "VJ0603A330")
        )
    if variant == "start":
        parts["Y1"].value = block_mcu.TWICE.value
        d.files["parts.csv"] = (
            d.files["parts.csv"]
            .replace(block_mcu.ABS25.value, block_mcu.TWICE.value)
            .replace(f"Abracon,{block_mcu.ABS25.mpn}", f"made up,{block_mcu.TWICE.mpn}")
        )
    if variant == "nocap":
        d.parts.remove(parts["C2"])
        d.files["parts.csv"] = d.files["parts.csv"].replace(
            "1608Metric,2,Vishay,VJ0603A220", "1608Metric,1,Vishay,VJ0603A220"
        )
    block_mcu.oscillator(d, up=9.0 if variant == "far" else 0.0, second=variant != "nocap")
    if variant == "ground":
        d.zones.clear()  # and the vias that led to it, with their stubs
        d.vias = [v for v in d.vias if v[0] != "GND"]
        d.segments = [s for s in d.segments if s[0] != "GND"]
    if variant == "under":
        d.keepouts.clear()
        d.track("U1_RST", [(109.825, 111.0), (109.0, 110.175), (109.0, 107.0)], "F.Cu")
        d.via("U1_RST", 109.0, 107.0)
        d.track("U1_RST", [(109.0, 107.0), (126.0, 107.0)], "B.Cu")
        d.via("U1_RST", 126.0, 107.0)
        d.track("U1_RST", [(126.0, 107.0), (132.0, 107.0), (133.0, 106.0)], "F.Cu")
    return d
