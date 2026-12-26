"""`fail-ground-crossing`: a track across the split away from the tie.

The board of `tests/boards/ground_board.py`, variant `crossing`."""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import ground_board  # noqa: E402


def build():
    return ground_board.build("crossing")
