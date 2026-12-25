"""fail-lifecycle-lies: the board of tests/boards/lifecycle_board.py.

U1's row says active, and the page kept beside it says Obsolete.
"""

from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.dont_write_bytecode = True  # no __pycache__ beside lifecycle_board.py: a test lists the folders there
import lifecycle_board  # noqa: E402


def build():
    return lifecycle_board.build()
