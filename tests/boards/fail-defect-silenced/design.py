"""fail-defect-silenced: the board of `tests/boards/defect_board.py`, variant `silenced` (copper-defects)."""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.dont_write_bytecode = True  # no __pycache__ beside defect_board.py: a test lists the folders there
import defect_board  # noqa: E402


def build():
    return defect_board.build("silenced")
