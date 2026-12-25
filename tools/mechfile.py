#!/usr/bin/env python3
"""mechfile — `mechanical.json`, the 1 file a project states in what its board cannot say of its build.

The checks of what nobody declares read the board, the schematic and the parts file and ask for no
statement. What none of them holds (the space over the board, which edge a user reaches, who assembles the
board, a switch whose lever is meant to pass the edge, vias ordered filled) the project states once, in
`mechanical.json` beside the board, 1 part of the file for each check, under the check's own id:

    {
      "part-clearance": {"enclosure": {"above_mm": 8.0, "below_mm": 2.5, "source": "..."},
                         "heights": {"C12": {"mm": 7.7, "source": "..."}},
                         "overhang": {"SW1": {"mm": 0.6, "source": "..."}},
                         "mates": {"J4": {"length_mm": 6.3, "source": "..."}}},
      "connector-access": {"user_edges": {"right": "the case's port"}, "user_side": {"front": "the lid"},
                           "inside": {"J7": "the cell's lead, joined once"},
                           "faces": {"J4": {"faces": "left", "document": "<drawing, page>"}},
                           "setback": {...}, "openings": {...}},
      "edge-hole-parts": {"not_a_screw_hole": {"TP4": "a wire is soldered in it"},
                          "soft_termination": {"C7": {"mpn": "...", "document": "..."}}},
      "solderability": {"filled_vias": {"source": "the order: epoxy filled and capped"}},
      "fiducials-tooling": {"assembler": "jlcpcb-standard", "rails": "assembler"}
    }

Each check's module reads its own part with `section()` and holds every key in it; this file refuses a part
no check reads. What 1 part says is not asked for under another: the side a connector's plug comes from is
`faces` under "connector-access", and part-clearance takes it from there; a body that passes the board's
edge is `overhang` under "part-clearance", and edge-hole-parts and fiducials-tooling take the edge as that
check leaves it. footprint-drawing reads the project's own package drawings (`library/packages/`), and
polarity-marks asks for no statement.

`board()` is the 1 parse of a .kicad_pcb the checks of 1 gate run share, `body()` the 1 reading of where a
part's body is, and `plug()` the 1 table of the plugs whose size a document gives. What a connector is and
which side its plug comes from are tools/access.py's (`connector`, `facing`). Standard library only.
"""

from __future__ import annotations

import hashlib
import json
import re
from pathlib import Path

import legend
import ratings
from kicadgen import atoms, child, children

Point = tuple[float, float]

FILE = "mechanical.json"
PLUGS = Path(__file__).resolve().parent.parent / "rules" / "part-clearance.json"
# The checks that read a part of the file, each by its id: the module under tools/ that reads it.
CHECKS = {
    "part-clearance": "partclearance",
    "connector-access": "access",
    "edge-hole-parts": "edgeparts",
    "solderability": "solderability",
    "fiducials-tooling": "fiducials",
}


def label(check: str) -> str:
    """The place of a check's part, as a line names it: `mechanical.json under "part-clearance"`."""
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


def files(folder: Path) -> list[Path]:
    """The project's files the checks read beside the board, the schematic and the parts file: `check`
    runs DRC again, and a gates report is stale, when 1 of them changed."""
    found = [folder / FILE, folder / "panel.json"]
    try:
        own = (section(folder, "fiducials-tooling") or {}).get("assembler")
    except ValueError:
        own = None
    if isinstance(own, str) and own.endswith(".json"):
        found.append(folder / own)
    return [p for p in found if p.is_file()]


def plug(name: str, text: str, pack: dict | None = None) -> dict | None:
    """The row of rules/part-clearance.json for the plug a connector takes, by its footprint's name and
    description: the plug's documented size. None for a connector whose plug no document of the file gives.
    connector-access leaves the room in front of such a connector's mouth to part-clearance."""
    if pack is None:
        pack = json.loads(PLUGS.read_text(encoding="utf-8"))
    said = f"{name.split(':')[-1]} {text}"
    return next((p for p in pack["plugs"] if re.search(p["footprint"], said, re.IGNORECASE)), None)


def body(node: list) -> tuple[list[Point], str]:
    """Where a part's body is on the board, and what says so: the convex hull of its Fab drawing (`body`), of
    its courtyard where it draws no body (`courtyard`), of its pads where it draws neither (`pads`). Either
    face's layer counts, a text is no drawing, and 2 points or 1 line are no body."""
    at = [float(a) for a in atoms(child(node, "at") or ["at", "0", "0"])]
    origin = (at[0], at[1], at[2] if len(at) > 2 else 0.0)
    drawn: dict[str, list[Point]] = {"Fab": [], "CrtYd": []}
    for shape in node[1:]:
        if not isinstance(shape, list) or not str(shape[0]).startswith("fp_"):
            continue
        key = legend._layer(shape).rpartition(".")[2]
        if key in drawn and not str(shape[0]).startswith("fp_text"):
            drawn[key] += [legend.to_board(*origin, *p) for p in legend._path(shape)]
    for key, what in (("Fab", "body"), ("CrtYd", "courtyard")):
        hull = legend._hull(drawn[key])
        if len(hull) > 2:
            return hull, what
    corners: list[Point] = []
    for pad in children(node, "pad"):
        pat = [float(a) for a in atoms(child(pad, "at") or ["at", "0", "0"])]
        w, h = legend._xy(child(pad, "size") or ["size", "0", "0"])
        cx, cy = legend.to_board(*origin, pat[0], pat[1])
        corners += legend._pad_corners(cx, cy, w, h, pat[2] if len(pat) > 2 else 0.0)
    return legend._hull(corners), "pads"


_BOARDS: dict[str, tuple[str, list]] = {}


def board(pcb: Path) -> list:
    """A .kicad_pcb parsed, as legend.read_file gives it. The checks of 1 gate run read 1 parse: a second
    asker of the same bytes gets the same tree, which no check changes. 1 board is kept, the last."""
    try:
        seen = hashlib.sha256(Path(pcb).read_bytes()).hexdigest()
    except OSError as exc:
        raise legend.Refusal(f"{pcb}: {exc}") from exc
    kept = _BOARDS.get("last")
    if kept is None or kept[0] != seen:
        kept = (seen, legend.read_file(pcb))
        _BOARDS["last"] = kept
    return kept[1]
