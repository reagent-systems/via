"""fail-block-protect: the protect block into 1.5 A; 126 mV across the 2 transistors trips the protector."""

from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.dont_write_bytecode = True  # no __pycache__ beside block_battery.py: a test lists the folders there
import block_battery  # noqa: E402


def build():
    return block_battery.build("protect", fault=True)
