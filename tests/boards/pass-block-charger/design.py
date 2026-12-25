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
    drawn_tracks.draw(d, Path(__file__).with_name("tracks.csv"))
    return d
