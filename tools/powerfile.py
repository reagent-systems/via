#!/usr/bin/env python3
"""powerfile — `power.json`, the 1 file a project states in what its board cannot say of its power.

The checks of what nobody declares read the schematic and the board and ask for no statement. What neither
file holds (what feeds a header, a cell's limits, a load's current, 2 grounds kept apart on purpose) the
project states once, in `power.json` beside the board, 1 part of the file for each check, under the check's
own id:

    {
      "input-protection": {"entries": {"J1": {"from": "board", "why": "..."}}},
      "power-sequence": {"sources": {"+12V": {"farads_max": 1e-3, "source": "..."}}},
      "battery-safety": {"cells": {"J2": {...}}},
      "ground-structure": {"apart": [...]},
      "regulator-layout": {"not_regulators": {"L3": "..."}},
      "current-paths": {"currents": {"J3.1": {"amps": 2, "source": "..."}}}
    }

Each check's module reads its own part with `section()` and holds every key in it; this file refuses a part
no check reads. `NAMES` also says which names the reports and the fast loop watch. Standard library only.
"""

from __future__ import annotations

from pathlib import Path

import ratings

FILE = "power.json"
# The checks that read a part of the file, each by its id: the module under tools/ that reads it.
CHECKS = {
    "input-protection": "powerentry",
    "power-sequence": "powerseq",
    "battery-safety": "battery",
    "ground-structure": "groundstructure",
    "regulator-layout": "reglayout",
    "current-paths": "currentpaths",
}
# The files of a project's folder that these checks read beside the schematic and the board: a gates report
# older than one is stale (guide.inputs_of), and the fast loop runs ERC and DRC again (quickloop).
NAMES = (FILE,)


def label(check: str) -> str:
    """The place of a check's part, as a line names it: `power.json under "battery-safety"`."""
    return f'{FILE} under "{check}"'


def read(path: Path) -> dict:
    """The whole file as {check: its part}, {} when there is none. `path` is the file or its folder.
    Refuses, on 1 line, what is not JSON, a key that stands 2 times, a part no check reads and a part that
    is no object."""
    path = path / FILE if path.is_dir() else path
    if not path.is_file():
        return {}
    data = ratings._keys(FILE, ratings._json(path), (), tuple(CHECKS))
    for check, part in data.items():
        if not isinstance(part, dict):
            raise ratings.Refusal(f"{label(check)}: an object is asked")
    return data


def section(path: Path, check: str) -> dict | None:
    """A check's part of the file, None when the file or the part is absent."""
    assert check in CHECKS, check
    return read(path).get(check)
