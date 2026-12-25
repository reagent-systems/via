"""fail-bom-left-out: the board of `tests/boards/bom_board.py`, variant `left-out`."""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.dont_write_bytecode = True  # no __pycache__ beside bom_board.py: a test lists the folders there
import bom_board  # noqa: E402


def build():
    return bom_board.build("left-out")
