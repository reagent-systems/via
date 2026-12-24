"""fail-antenna-module: the board of `tests/boards/antenna_board.py`, module("middle")."""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import antenna_board  # noqa: E402


def build():
    return antenna_board.module("middle")
