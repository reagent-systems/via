"""fail-firmware-function: VSENSE is on PC15, a pin with no ADC input, in both."""

from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.dont_write_bytecode = True  # no __pycache__ beside firmware_node.py: a test lists the folders there
import firmware_node  # noqa: E402


def build():
    return firmware_node.build("function")
