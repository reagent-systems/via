"""fail-block-shunt: the shunt block reading 4 A; 4.0 V is over the amplifier's swing, 3.105 V."""

from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.dont_write_bytecode = True  # no __pycache__ beside block_battery.py: a test lists the folders there
import block_battery  # noqa: E402


def build():
    return block_battery.build("shunt", fault=True)
