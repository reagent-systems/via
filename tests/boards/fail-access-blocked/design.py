"""The access fixture `blocked`: tests/boards/access_board.py holds the board."""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import access_board  # noqa: E402


def build():
    return access_board.build("blocked")
