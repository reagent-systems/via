"""fail-floating-unplugged: R3 left out: U3's input has no level while J2's cable is out."""

from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.dont_write_bytecode = True  # no __pycache__ beside floating_board.py: a test lists the folders there
import floating_board  # noqa: E402


def build():
    return floating_board.build(line_pull=None)
