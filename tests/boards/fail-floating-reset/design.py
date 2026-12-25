"""fail-floating-reset: R2 left out: Q1's gate has no level until U2's firmware sets the pin."""

from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.dont_write_bytecode = True  # no __pycache__ beside floating_board.py: a test lists the folders there
import floating_board  # noqa: E402


def build():
    return floating_board.build(gate_pull=None)
