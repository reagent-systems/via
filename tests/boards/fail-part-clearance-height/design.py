"""fail-part-clearance-height: the board of tests/boards/clearance_board.py, under an enclosure 6 mm high."""

from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.dont_write_bytecode = True  # no __pycache__ beside clearance_board.py: a test lists the folders there
import clearance_board  # noqa: E402


def build():
    return clearance_board.build("height")
