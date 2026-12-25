"""`fail-ground-return`: a ground pad that returns through the pad of another part with a power pin.

The board of `tests/boards/ground_board.py`, variant `return`."""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import ground_board  # noqa: E402


def build():
    return ground_board.build("return")
