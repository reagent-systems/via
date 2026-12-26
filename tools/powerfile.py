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
no check reads. What 1 part says is not asked for under another: battery-safety leaves a connector that
input-protection states as fed by a board, input-protection leaves a cell to battery-safety, and
current-paths takes both for its sources. `netlist()` is the 1 export of the schematic the 3 checks of the
ERC gate read. Standard library only.
"""

from __future__ import annotations

import hashlib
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


_NETLISTS: dict[tuple[str, str], tuple[str | None, str]] = {}


def netlist(project, folder: Path, cli) -> tuple[str | None, str]:
    """The schematic's netlist in KiCad's XML form: (its text, kicad-cli's stderr), the text None when
    kicad-cli wrote none. The checks of 1 ERC run read 1 export: the first asker's `folder` takes the file,
    and a later asker of the same sheets, byte for byte, gets the same text and starts no engine."""
    sheets = [p for p in sorted(project.dir.rglob("*.kicad_sch")) if "build" not in p.parts]
    seen = hashlib.sha256()
    for sheet in sheets:
        seen.update(sheet.read_bytes())
    key = (str(project.sch), seen.hexdigest())
    if key not in _NETLISTS:
        folder.mkdir(parents=True, exist_ok=True)
        _NETLISTS[key] = cli.schematic_netlist(project, folder)
    return _NETLISTS[key]
