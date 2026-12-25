"""fail-signals-unstated: the board of tests/boards/signals_board.py with no signals.json: nothing
says what GPIO16 and GPIO17 do.
"""

from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.dont_write_bytecode = True  # no __pycache__ beside signals_board.py: a test lists the folders there
import signals_board  # noqa: E402


def build():
    return signals_board.build("unstated")
