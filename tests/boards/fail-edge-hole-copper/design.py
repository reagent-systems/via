"""fail-edge-hole-copper: the board of `tests/boards/edge_hole.py`, a track 0.125 mm from the edge."""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.dont_write_bytecode = True  # no __pycache__ beside edge_hole.py: a test lists the folders there
import edge_hole  # noqa: E402


def build():
    return edge_hole.build("copper")
