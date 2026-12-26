"""fail-battery-bypass: battery_board.py's board;R9, 0 ohm, goes round the 2 transistors."""

from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.dont_write_bytecode = True  # no __pycache__ beside battery_board.py: a test lists the folders there
import battery_board  # noqa: E402


def build():
    return battery_board.build("bypass")
