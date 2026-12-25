"""fail-part-clearance-edge: the board of tests/boards/clearance_board.py, J1 5 mm too far in."""

from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.dont_write_bytecode = True  # no __pycache__ beside clearance_board.py: a test lists the folders there
import clearance_board  # noqa: E402


def build():
    return clearance_board.build("edge")
