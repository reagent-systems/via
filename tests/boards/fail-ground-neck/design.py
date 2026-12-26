"""`fail-ground-neck`: a plane cut to less than its net class's track.

The board of `tests/boards/ground_board.py`, variant `neck`."""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import ground_board  # noqa: E402


def build():
    return ground_board.build("neck")
