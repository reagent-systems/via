"""fail-power-up-off: the regulator's EN is on GND, so the board has no 3.3 V."""

from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.dont_write_bytecode = True  # no __pycache__ beside power_up.py: a test lists the folders there
import power_up  # noqa: E402


def build():
    return power_up.build(enable_off=True)
