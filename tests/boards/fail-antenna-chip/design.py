"""fail-antenna-chip: the board of `tests/boards/antenna_board.py`, chip("ground")."""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import antenna_board  # noqa: E402


def build():
    return antenna_board.chip("ground")
