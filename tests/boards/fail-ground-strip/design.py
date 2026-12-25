"""`fail-ground-strip`: a plane cut to a strip longer than 3 times its width.

The board of `tests/boards/ground_board.py`, variant `strip`."""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import ground_board  # noqa: E402


def build():
    return ground_board.build("strip")
