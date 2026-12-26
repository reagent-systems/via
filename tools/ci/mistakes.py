#!/usr/bin/env python3
"""mistakes — an entry of MISTAKES.md names what in the repository now prevents the mistake.

A written step did not stop a mistake: several came back in another form (M444). Each entry numbered
above LAST_BEFORE has 1 or more lines

    Prevention: <KIND>: <what now stops it, each path in backticks>

with KIND 1 of KINDS, the strongest first (PROCESSES.md P13). Every path on the line exists in the
repository, and a name after `::` is a function of its file. A kind that a machine holds names its test
or its fixture, a path under tests/. PROCESS ONLY names the file its step is in, and the entry has a line
`Why no check: <the reason>`.

    mistakes.py [--root DIR] check      exit 1 with 1 line a fault, file:line: M<n>: why

A path is a word in backticks that holds a `/` and no space, from the repository's root. Standard
library only: the kit checks run it with the system's python3.
"""

from __future__ import annotations

import argparse
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
LOG = "ee-agent-kit/MISTAKES.md"
# The last entry on `main` on 2026-12-26, when the rule was written: the rule holds from the next one.
LAST_BEFORE = 443
KINDS = ("DEFAULT", "REFUSAL", "GATE", "TEST", "PROCESS ONLY")
HEADING = re.compile(r"^## M(\d+)\b")
LINE = re.compile(r"^Prevention:\s*(?:([^:`]*):)?\s*(.*)$")
PATH = re.compile(r"`([^`\s]*/[^`\s]*)`")
FORM = "PROCESSES.md P13 says the form"


def entries(text: str) -> list[tuple[int, int, list[tuple[int, str]]]]:
    """Each judged entry: its number, its heading's line, and its lines, each with its line number."""
    found: list[tuple[int, int, list[tuple[int, str]]]] = []
    for at, line in enumerate(text.splitlines(), start=1):
        heading = HEADING.match(line)
        if heading:
            found.append((int(heading.group(1)), at, []))
        elif found:
            found[-1][2].append((at, line))
    return [entry for entry in found if entry[0] > LAST_BEFORE]


def named_paths(text: str) -> list[str]:
    """Every path the judged entries' Prevention lines name, with no `::` part."""
    return [
        path.partition("::")[0]
        for _number, _at, body in entries(text)
        for _n, line in body
        if line.startswith("Prevention:")
        for path in PATH.findall(line)
    ]


def path_fault(root: Path, path: str) -> str | None:
    """Why a path does not hold: nothing of that name in the repository, or no such function in it."""
    rel, _, name = path.partition("::")
    if rel.startswith("/") or ".." in rel.split("/") or not (root / rel).exists():
        return f"{rel} does not exist in the repository"
    name = name.partition("[")[0]
    if name:
        file = root / rel
        text = file.read_text(encoding="utf-8") if file.is_file() else ""
        if not re.search(rf"^\s*(?:async )?def {re.escape(name)}\(", text, re.M):
            return f"{rel} has no {name}"
    return None


def line_faults(root: Path, line: str) -> list[str]:
    match = LINE.match(line)
    kind = (match.group(1) or "").strip() if match else ""
    if kind not in KINDS:
        return [f"the Prevention line's kind {kind!r} is not 1 of {', '.join(KINDS)}"]
    paths = PATH.findall(line)
    if not paths:
        return ["the Prevention line names no path in backticks"]
    faults = [why for why in (path_fault(root, p) for p in paths) if why]
    if kind != "PROCESS ONLY" and not any(p.startswith("tests/") for p in paths):
        faults.append(f"the {kind} line names no test or fixture under tests/")
    return faults


def judge(root: Path) -> tuple[int, int, list[str]]:
    """The judged entries' count, their Prevention lines' count, and every fault."""
    judged = entries((root / LOG).read_text(encoding="utf-8"))
    count, faults = 0, []
    for number, at, body in judged:
        lines = [(n, line) for n, line in body if line.startswith("Prevention:")]
        count += len(lines)
        if not lines:
            faults.append(f"{LOG}:{at}: M{number}: no Prevention line")
        for n, line in lines:
            faults += [f"{LOG}:{n}: M{number}: {why}" for why in line_faults(root, line)]
        process_only = [n for n, line in lines if re.match(r"Prevention:\s*PROCESS ONLY\s*:", line)]
        if process_only and not any(re.match(r"Why no check:\s*\S", line) for _n, line in body):
            faults.append(f"{LOG}:{process_only[0]}: M{number}: PROCESS ONLY with no 'Why no check:' line")
    return len(judged), count, faults


def cmd_check(root: Path) -> int:
    judged, lines, faults = judge(root)
    if faults:
        print("\n".join(faults))
        print(f"mistakes: {len(faults)} fault{'' if len(faults) == 1 else 's'} ({FORM})")
        return 1
    print(
        f"mistakes: {judged} {'entry' if judged == 1 else 'entries'} above M{LAST_BEFORE}, "
        f"{lines} Prevention line{'' if lines == 1 else 's'}; ok"
    )
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument("--root", type=Path, default=ROOT, help="the repository (default: this one)")
    sub = parser.add_subparsers(dest="action", required=True)
    sub.add_parser("check", help="every entry since the rule names what prevents its mistake")
    return cmd_check(parser.parse_args(argv).root)


if __name__ == "__main__":
    sys.exit(main())
