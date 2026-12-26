"""pass-block-charger: the charger block of tests/boards/block_charger.py at 0.08 A; RISET is 6.8k."""

from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.dont_write_bytecode = True  # no __pycache__ beside block_charger.py: a test lists the folders there
import block_charger  # noqa: E402
import drawn_tracks  # noqa: E402


def build():
    d = block_charger.build(0.08)
    # The system's 1 A from the cell on J2 to J3, on the back: 0.31 mm carries it on an outer layer
    # (rules/copper/current-paths.json), and at x + 1.25 the track clears J2's other pad by 0.245 mm.
    cell, load = d.pad_at("J2", "1"), d.pad_at("J3", "1")
    aside = cell[0] + 1.25
    d.track("+BATT", [cell, (aside, cell[1]), (aside, load[1]), load], "B.Cu", width=0.31)
    drawn_tracks.draw(d, Path(__file__).with_name("tracks.csv"))
    return d
