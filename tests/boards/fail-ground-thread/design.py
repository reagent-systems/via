"""`fail-ground-thread`: a pour under 2 parts that hangs on 1 via.

The board of `tests/boards/ground_board.py`, variant `thread`."""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import ground_board  # noqa: E402


def build():
    return ground_board.build("thread")
