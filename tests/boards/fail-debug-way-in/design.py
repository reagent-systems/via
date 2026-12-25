"""fail-debug-way-in: the microcontroller's SWCLK reaches a pull-down and no pin of the header."""

from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.dont_write_bytecode = True  # no __pycache__ beside debug_board.py: a test lists the folders there
import debug_board  # noqa: E402


def build():
    return debug_board.build("way-in")
