"""fail-logic-unknown: the board of tests/boards/logic_node.py; no levels are known of U4."""

from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.dont_write_bytecode = True  # no __pycache__ beside logic_node.py: a test lists the folders there
import logic_node  # noqa: E402


def build():
    return logic_node.build("unknown")
