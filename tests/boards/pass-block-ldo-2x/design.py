"""pass-block-ldo-2x: the linear regulator block of tests/boards/block_ldo.py into 0.1 A, twice the load
of pass-block-ldo; TLV75533PDBVR's junction would pass 85 C, and it takes TLV75533PDRVR. The board has 2
copper layers, so each IC's 2s2p theta_ja is taken 2 times, as the SIM gate takes it (M382): the fixture
asked 0.2 A before."""

from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.dont_write_bytecode = True  # no __pycache__ beside block_ldo.py: a test lists the folders there
import block_ldo  # noqa: E402


def build():
    return block_ldo.build(0.1)
