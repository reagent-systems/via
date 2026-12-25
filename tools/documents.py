#!/usr/bin/env python3
"""documents — whether a text names a document Via or the project holds.

A distance, a rating or a diameter a project states for itself carries a `source`. Any text passed for one:
"x" stood behind a washer's diameter and a barrier's clearance. A source names a document when it holds the
number, the URL or the SHA256 of 1 in rules/references/index.json, or the part number, the file or the URL of
a row of the project's library/sources.csv (`workcenter fetch` writes the row). What the document says is a
reader's to check: this module opens none. Standard library only.
"""

from __future__ import annotations

import csv
import functools
import json
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
INDEX = ROOT / "rules" / "references" / "index.json"
SOURCES = Path("library") / "sources.csv"
ASK = (
    "name a document of rules/references/index.json by its number, or 1 of the project's library/sources.csv "
    "by its file or part number (`workcenter fetch` adds the row)"
)


def _named(names: set[str]) -> re.Pattern:
    """Finds 1 of `names` as a whole word, its spaces, dashes and underscores written in any way."""
    parts = [r"[\s_-]*".join(map(re.escape, re.split(r"[\s_-]+", n.strip()))) for n in names if len(n) > 4]
    return re.compile(rf"(?<![0-9a-z])(?:{'|'.join(sorted(parts)) or '(?!)'})(?![0-9a-z])", re.I)


@functools.cache
def _index() -> re.Pattern:
    names = set()
    for doc in json.loads(INDEX.read_text(encoding="utf-8"))["documents"]:
        said = (doc["id"], doc.get("number"), doc.get("title"), doc.get("sha256"), doc.get("url"))
        names |= {str(s) for s in (*said, *doc.get("names", [])) if s}
    return _named(names)


def _rows(start: Path) -> set[str]:
    """The names of the nearest library/sources.csv at or above a folder, up to the repository's root."""
    for folder in (start, *start.parents):
        path = folder / SOURCES
        if path.is_file():
            with path.open(encoding="utf-8", newline="") as fh:
                rows = list(csv.DictReader(fh))
            return {
                Path(r[k]).name if k == "File" else r[k]
                for r in rows
                for k in ("MPN", "File", "URL", "SHA256")
                if r.get(k)
            }
        if (folder / ".git").exists():
            break
    return set()


def known(text: str, folder: Path | None = None) -> bool:
    """Whether `text` names a document of Via's index or, with `folder`, of the project that folder is in."""
    return bool(_index().search(text) or (folder and _named(_rows(folder.resolve())).search(text)))
