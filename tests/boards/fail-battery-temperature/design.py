"""fail-battery-temperature: battery_board.py's board;the charger's TS holds a fixed resistor."""

from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.dont_write_bytecode = True  # no __pycache__ beside battery_board.py: a test lists the folders there
import battery_board  # noqa: E402


def build():
    return battery_board.build("temperature")
