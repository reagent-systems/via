"""pass-block-swd: the swd block on its board, the 10-pin debug header and 5 test pads.

Its parts are placed by the block's own rules round the headers (block_battery.by_rules).
"""

from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.dont_write_bytecode = True  # no __pycache__ beside block_battery.py: a test lists the folders there
import block_battery  # noqa: E402


def build():
    return block_battery.by_rules("swd")
