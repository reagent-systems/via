"""A mistake is closed only when the repository prevents it (tools/ci/mistakes.py, PROCESSES.md P13).

Mistakes were closed with a written step and came back (M444). An entry of MISTAKES.md numbered above
M443 names what in the repository now stops the mistake, on a `Prevention:` line the kit checks read.
Each refusal is shown here on a small repository of the test's own.
"""

from __future__ import annotations

import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "tools" / "ci" / "mistakes.py"
LOG = "ee-agent-kit/MISTAKES.md"
KINDS = ("DEFAULT", "REFUSAL", "GATE", "TEST", "PROCESS ONLY")

# An entry of before the rule: it has no Prevention line and is not judged.
OLD = """\
# MISTAKES.md

```
## M<n> — YYYY-MM-DD — <one line>
Prevention: <KIND>: <the words>
```

## M443 — 2026-12-26 — An old mistake
What happened: x.
Cost: x.
Root cause: x.
Process: P1
"""
HELD = "`tools/a.py`, held by `tests/test_a.py::test_it`"
WHY = "Why no check: the words are said to a person, and no file holds them.\n"


def tree(tmp_path: Path, *tails: str) -> Path:
    """A repository with a tool, its test, a fixture folder, and 1 entry from M444 on for each tail."""
    for rel, text in {
        "tools/a.py": "",
        "tests/test_a.py": "def test_it():\n    pass\n",
        "tests/boards/fail-a/a.kicad_pcb": "",
        "ee-agent-kit/PROCESSES.md": "## P1 — A step\n",
    }.items():
        (tmp_path / rel).parent.mkdir(parents=True, exist_ok=True)
        (tmp_path / rel).write_text(text, encoding="utf-8")
    entries = [
        f"\n## M{n} — 2026-12-26 — A new mistake\nWhat happened: x.\nCost: x.\nRoot cause: x.\n"
        f"Process: P1\n{tail}"
        for n, tail in enumerate(tails, start=444)
    ]
    (tmp_path / LOG).write_text(OLD + "".join(entries), encoding="utf-8")
    return tmp_path


def run(root: Path) -> tuple[int, list[str]]:
    done = subprocess.run(
        [sys.executable, str(SCRIPT), "--root", str(root), "check"], capture_output=True, text=True
    )
    assert done.stderr == ""
    return done.returncode, done.stdout.splitlines()


def refused(root: Path, *words: str) -> None:
    """Exit 1, with 1 fault line that names the entry and holds each of the words."""
    code, lines = run(root)
    assert code == 1, lines
    faults = [line for line in lines if line.startswith(f"{LOG}:")]
    assert len(faults) == 1 and "M444: " in faults[0], lines
    assert [w for w in words if w not in faults[0]] == [], faults


# ---------------------------------------------------------------- what passes


@pytest.mark.parametrize("kind", KINDS)
def test_an_entry_of_each_kind_passes(tmp_path, kind):
    if kind == "PROCESS ONLY":
        tail = f"Prevention: {kind}: step 2 of `ee-agent-kit/PROCESSES.md` P1.\n{WHY}"
    else:
        tail = f"Prevention: {kind}: {HELD}.\n"
    assert run(tree(tmp_path, tail)) == (0, ["mistakes: 1 entry above M443, 1 Prevention line; ok"])


def test_a_board_mistake_names_its_gate_and_its_default_on_2_lines(tmp_path):
    tail = (
        "Prevention: GATE: `tools/a.py` fails `tests/boards/fail-a/`.\n"
        f"Prevention: DEFAULT: the block draws it right: {HELD}.\n"
    )
    assert run(tree(tmp_path, tail)) == (0, ["mistakes: 1 entry above M443, 2 Prevention lines; ok"])


def test_an_entry_of_before_the_rule_is_not_judged(tmp_path):
    assert run(tree(tmp_path)) == (0, ["mistakes: 0 entries above M443, 0 Prevention lines; ok"])


# ---------------------------------------------------------------- what is refused


def test_an_entry_with_no_prevention_line_is_refused(tmp_path):
    refused(tree(tmp_path, ""), "no Prevention line")


def test_an_older_heading_does_not_lend_its_line_to_the_next(tmp_path):
    """The last entry is read to the end of the file, and each to the next heading alone."""
    code, lines = run(tree(tmp_path, f"Prevention: TEST: {HELD}.\n", ""))
    assert code == 1 and "M445: no Prevention line" in lines[0], lines


@pytest.mark.parametrize(
    "line", ["REMINDER: `tools/a.py`", "gate: `tools/a.py`", "we take care, `tools/a.py`"]
)
def test_an_unknown_kind_is_refused(tmp_path, line):
    refused(tree(tmp_path, f"Prevention: {line}, `tests/test_a.py`.\n"), "not 1 of", *KINDS)


def test_a_path_that_does_not_exist_is_refused(tmp_path):
    """Also when another path on the line exists."""
    refused(
        tree(tmp_path, f"Prevention: GATE: `tools/gone.py`, {HELD}.\n"), "tools/gone.py", "does not exist"
    )


def test_a_path_outside_the_repository_is_refused(tmp_path):
    root = tree(tmp_path / "repo", f"Prevention: GATE: `../beside.py`, {HELD}.\n")
    (tmp_path / "beside.py").write_text("", encoding="utf-8")
    refused(root, "../beside.py", "does not exist")


def test_a_test_its_file_does_not_hold_is_refused(tmp_path):
    line = "Prevention: TEST: `tests/test_a.py::test_gone`.\n"
    refused(tree(tmp_path, line), "tests/test_a.py", "has no test_gone")


@pytest.mark.parametrize("kind", KINDS)
def test_a_line_that_names_no_path_is_refused(tmp_path, kind):
    refused(tree(tmp_path, f"Prevention: {kind}: `make check` sees it now.\n{WHY}"), "names no path")


@pytest.mark.parametrize("kind", KINDS[:-1])
def test_a_check_with_no_test_or_fixture_is_refused(tmp_path, kind):
    refused(tree(tmp_path, f"Prevention: {kind}: `tools/a.py`.\n"), "names no test or fixture under tests/")


@pytest.mark.parametrize("why", ["", "Why no check:\n"])
def test_process_only_with_no_reason_is_refused(tmp_path, why):
    line = "Prevention: PROCESS ONLY: `ee-agent-kit/PROCESSES.md` P1 step 2.\n"
    refused(tree(tmp_path, line + why), "no 'Why no check:' line")


# ---------------------------------------------------------------- where it runs, and what tells of it


def test_the_kit_checks_run_the_check_and_this_repository_passes():
    code, lines = run(ROOT)
    assert code == 0, lines
    entries = int(lines[-1].split()[1])
    assert entries >= 1, lines
    text = (ROOT / "verify" / "verify.sh").read_text(encoding="utf-8")
    kit = text.split("kit_checks() {", 1)[1].split('echo "kit checks ok"', 1)[0]
    assert "\npython3 tools/ci/mistakes.py check || exit 1\n" in kit


@pytest.mark.parametrize(
    "rel",
    ["CLAUDE.md", "ee-agent-kit/AGENTS.md", "ee-agent-kit/ROUTING.md", "ee-agent-kit/PROCESSES.md", LOG],
)
def test_each_document_that_names_the_mistake_rule_names_the_prevention_line(rel):
    text = " ".join((ROOT / rel).read_text(encoding="utf-8").split())
    assert "closed only when the repository prevents it" in text and "`Prevention:`" in text, rel


@pytest.mark.parametrize("rel", ["ee-agent-kit/AGENTS.md", "ee-agent-kit/PROCESSES.md"])
def test_the_rule_names_the_5_kinds_in_the_order_of_their_strength(rel):
    text = (ROOT / rel).read_text(encoding="utf-8")
    at = [text.index(f"`{kind}`") for kind in KINDS]
    assert at == sorted(at), rel
