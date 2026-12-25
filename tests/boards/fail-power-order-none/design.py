"""fail-power-order-none: tests/boards/power_board.py:
nothing makes U3's second supply wait for its first.
"""

from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.dont_write_bytecode = True  # no __pycache__ beside power_board.py: a test lists the folders there
import power_board  # noqa: E402


def build():
    return power_board.build("order-none")
