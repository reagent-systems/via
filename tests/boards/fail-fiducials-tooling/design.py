"""fail-fiducials-tooling: the variant `tooling` of `tests/boards/fiducials_board.py`."""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.dont_write_bytecode = True  # no __pycache__ beside fiducials_board.py: a test lists the folders there
import fiducials_board  # noqa: E402


def build():
    return fiducials_board.build("tooling", "fail-fiducials-tooling")
