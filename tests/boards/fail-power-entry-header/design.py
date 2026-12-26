"""fail-power-entry-header: a board of tests/boards/power_entry.py."""

from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.dont_write_bytecode = True  # no __pycache__ beside power_entry.py: a test lists the folders there
import power_entry  # noqa: E402


def build():
    return power_entry.build("fail-power-entry-header")
