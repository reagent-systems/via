"""fail-footprint-package: each part on the footprint of a package that looks like its own.

The board is tests/boards/footprint_parts.py."""

from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.dont_write_bytecode = True  # no __pycache__ beside footprint_parts.py: a test lists the folders there
import footprint_parts  # noqa: E402


def build():
    return footprint_parts.build("package")
