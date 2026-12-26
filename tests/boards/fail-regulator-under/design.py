"""fail-regulator-under: the board of `tests/boards/regulator_board.py` that breaks the rule "
"`under` of tools/reglayout.py."""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import regulator_board  # noqa: E402


def build():
    return regulator_board.build("under")
