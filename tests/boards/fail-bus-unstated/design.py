"""fail-bus-unstated: the board of tests/boards/bus_board.py; no buses.json."""

from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.dont_write_bytecode = True  # no __pycache__ beside bus_board.py: a test lists the folders there
import bus_board  # noqa: E402


def build():
    return bus_board.build("unstated")
