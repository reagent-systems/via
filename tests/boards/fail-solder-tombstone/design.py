"""fail-solder-tombstone: the board of `tests/boards/solder_board.py`, `tombstone`."""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.dont_write_bytecode = True  # no __pycache__ beside solder_board.py: a test lists the folders there
import solder_board  # noqa: E402


def build():
    return solder_board.build("tombstone")
