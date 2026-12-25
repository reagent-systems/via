"""fail-power-up-load: an LED on IO0 pulls the boot pin down."""

from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.dont_write_bytecode = True  # no __pycache__ beside power_up.py: a test lists the folders there
import power_up  # noqa: E402


def build():
    return power_up.build(boot_led=True)
