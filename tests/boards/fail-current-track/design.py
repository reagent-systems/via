"""fail-current-track: the board of tests/boards/current_paths.py: the fuse's output
leaves on 0.3 mm of track."""

from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.dont_write_bytecode = True  # no __pycache__ beside current_paths.py: a test lists the folders there
import current_paths  # noqa: E402


def build():
    return current_paths.build("track")
