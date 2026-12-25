"""`pass-ground-apart`: 2 grounds kept apart, as grounds.json says.

The board of `tests/boards/ground_board.py`, variant `apart`."""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import ground_board  # noqa: E402


def build():
    return ground_board.build("apart")
