"""fail-defect-island: the board of `tests/boards/defect_board.py`, variant `island` (copper-defects)."""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import defect_board  # noqa: E402


def build():
    return defect_board.build("island")
