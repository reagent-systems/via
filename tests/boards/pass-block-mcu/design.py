"""pass-block-mcu: the mcu block of tests/boards/block_mcu.py; it passes over ABS07 and takes ABS25.
Its crystal is guarded by `block_mcu.oscillator`, which the DRC gate's crystal layout check judges."""

from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.dont_write_bytecode = True  # no __pycache__ beside block_mcu.py: a test lists the folders there
import block_mcu  # noqa: E402


def build():
    return block_mcu.oscillator(block_mcu.build([block_mcu.ABS07, block_mcu.ABS25]))
