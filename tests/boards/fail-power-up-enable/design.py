"""fail-power-up-enable: nothing holds the power switch's EN before the program runs."""

from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.dont_write_bytecode = True  # no __pycache__ beside power_up.py: a test lists the folders there
import power_up  # noqa: E402


def build():
    return power_up.build(enable_open=True)
