#!/usr/bin/env python3
"""pinsfile — `pins.json`, the 1 file a project states in what its schematic cannot say of its pins.

The checks of what nobody declares read the schematic and the board and ask for no statement. What neither
file holds (the pull inside a part, what stands behind a connector, the function firmware gives a pin, a
part's address, how a part is programmed) the project states once, in `pins.json` beside the schematic, 1
part of the file for each check, under the check's own id:

    {
      "decoupling": {"pins": {"U3.4": {"none": true, "source": {...}}}},
      "floating-inputs": {"pins": {"U1.7": {"held": "up", ...}}, "connectors": {"J2.3": {...}}},
      "power-up-state": {"pins": {"U3.EN": {"open": "high", "document": "...", "where": "page 3"}}},
      "swapped-signals": {"pins": {...}, "pullups": {...}, "speeds": {...}, "polarity": {...}},
      "bus-addresses": {"parts": {"J2": {"addresses": [], "source": "..."}}, "joined": {...}},
      "logic-levels": {"nets": {...}, "pins": {...}},
      "debug-access": {"pins": {...}, "host": {...}, "not_programmable": {...}, "through": {...}, "probe": []}
    }

Each check's module reads its own part with `section()` and holds every key in it; this file refuses a part
no check reads. What 1 part says is not asked for under another: the pull a pin has inside its part, stated
with its page under "power-up-state" (`open`) or under "floating-inputs" (`held`), is read by both checks
(`pulls`). `netlist()` is the 1 export of the schematic the checks of a gate read. Standard library only.
"""

from __future__ import annotations

import hashlib
from pathlib import Path

import ratings

FILE = "pins.json"
# The checks that read a part of the file, each by its id: the module under tools/ that reads it.
CHECKS = {
    "decoupling": "decoupling",
    "floating-inputs": "floating_inputs",
    "power-up-state": "powerup",
    "swapped-signals": "signals",
    "bus-addresses": "busaddr",
    "logic-levels": "logiclevels",
    "debug-access": "debugaccess",
}


def label(check: str) -> str:
    """The place of a check's part, as a line names it: `pins.json under "bus-addresses"`."""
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


def refused(path: Path) -> str | None:
    """What `read` refuses of the file, on 1 line; None for a file every check can read its part of. The
    gate prints it 1 time, and no check of the gate runs on such a file."""
    try:
        read(path)
    except ValueError as exc:
        return str(exc).splitlines()[0]
    return None


# What each of the 2 checks calls the level a pin takes with nothing outside the part driving it.
_HELD = {"up": "high", "down": "low"}


def pulls(path: Path) -> dict[str, str]:
    """The pull each pin has inside its own part, as either check's part states it with its document:
    {"U3.EN": "high"}, the key as the project wrote it (the reference, then the pin's number or name). A
    pin stated 2 ways that disagree is in neither answer: each check then judges by its own part, and
    floating-inputs fails the pin its part contradicts. A file that is refused states nothing here."""
    try:
        data = read(path)
    except ValueError:
        return {}
    found: dict[str, set[str]] = {}
    for key, entry in ((data.get("power-up-state") or {}).get("pins") or {}).items():
        if isinstance(entry, dict) and entry.get("open") in _HELD.values():
            found.setdefault(key, set()).add(entry["open"])
    for key, entry in ((data.get("floating-inputs") or {}).get("pins") or {}).items():
        if isinstance(entry, dict) and entry.get("held") in _HELD:
            found.setdefault(key, set()).add(_HELD[entry["held"]])
    return {key: next(iter(levels)) for key, levels in found.items() if len(levels) == 1}


_NETLISTS: dict[tuple[str, str], tuple[str | None, str]] = {}


def netlist(project, folder: Path, cli) -> tuple[str | None, str]:
    """The schematic's netlist in KiCad's XML form: (its text, kicad-cli's stderr), the text None when
    kicad-cli wrote none. The checks of 1 run read 1 export: the first asker's `folder` takes the file,
    and a later asker of the same sheets, byte for byte, gets the same text and starts no engine."""
    sheets = [p for p in sorted(project.dir.rglob("*.kicad_sch")) if "build" not in p.parts]
    if not sheets:  # nothing to know the export by: it is made again
        folder.mkdir(parents=True, exist_ok=True)
        return cli.schematic_netlist(project, folder)
    seen = hashlib.sha256()
    for sheet in sheets:
        seen.update(sheet.read_bytes())
    key = (str(project.sch), seen.hexdigest())
    if key not in _NETLISTS:
        folder.mkdir(parents=True, exist_ok=True)
        _NETLISTS[key] = cli.schematic_netlist(project, folder)
    return _NETLISTS[key]
