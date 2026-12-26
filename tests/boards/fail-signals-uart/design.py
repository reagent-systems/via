"""fail-signals-uart: the board of tests/boards/signals_board.py with TXD on TX and RXD on RX."""

from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.dont_write_bytecode = True  # no __pycache__ beside signals_board.py: a test lists the folders there
import signals_board  # noqa: E402


def build():
    return signals_board.build("uart")
