"""fail-polarity-wrong-pin: the board of tests/boards/polarity_board.py, with the fault `wrong-pin`."""

from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.dont_write_bytecode = True  # no __pycache__ beside polarity_board.py: a test lists the folders there
import polarity_board  # noqa: E402


def build():
    return polarity_board.build("wrong-pin")
