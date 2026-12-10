"""pass-block-protect: the protect block on its board, a cell of 2.5 V to 4.3 V into 0.5 A.

Its parts are placed by the block's own rules round the headers (block_battery.by_rules).
"""

from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.dont_write_bytecode = True  # no __pycache__ beside block_battery.py: a test lists the folders there
import block_battery  # noqa: E402


def build():
    return block_battery.by_rules("protect")
