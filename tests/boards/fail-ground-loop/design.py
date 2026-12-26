"""`fail-ground-loop`: 2 grounds that meet at 2 net ties.

The board of `tests/boards/ground_board.py`, variant `loop`."""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import ground_board  # noqa: E402


def build():
    return ground_board.build("loop")
