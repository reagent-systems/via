"""fail-fiducials-panel: the variant `panel` of `tests/boards/fiducials_board.py`."""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import fiducials_board  # noqa: E402


def build():
    return fiducials_board.build("panel", "fail-fiducials-panel")
