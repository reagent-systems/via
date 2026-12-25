"""fail-return-slot: the board of tests/boards/return_paths.py; vias cut a slot into the plane."""

from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.dont_write_bytecode = True  # no __pycache__ beside return_paths.py: a test lists the folders there
import return_paths  # noqa: E402


def build():
    return return_paths.build("slot")
