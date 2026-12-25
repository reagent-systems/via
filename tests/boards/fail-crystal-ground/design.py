"""fail-crystal-ground: the board of tests/boards/crystal_board.py with no ground under the crystal."""

from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.dont_write_bytecode = True  # no __pycache__ beside crystal_board.py: a test lists the folders there
import crystal_board  # noqa: E402


def build():
    return crystal_board.build("ground")
