"""fail-decoupling-return: the board of tests/boards/decoupling_board.py;
C1's ground pad reaches the plane by 11 mm of track."""

from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.dont_write_bytecode = True  # no __pycache__ beside decoupling_board.py: a test lists the folders there
import decoupling_board  # noqa: E402


def build():
    return decoupling_board.build("return")
