"""No gate ends in a Python traceback, on any board Via holds (M394): `ratings`, `sim` and `gates` run
over every fixture of tests/boards and every project of each example's version in work, and the test
fails on any run whose output holds a traceback, whatever its verdict.

The recheck of the release candidate found the SIM gate raising KeyError 'outside' on an honest board of
the usbc and ldo blocks; no fixture and no example had that shape, so no test ran the code. A board is
run as it stands, with its output in the test's own folder: a red board is no failure here, a crash is.
`sim` runs each deck as written (`--nominal`) and `--strict`, so the paths a strict run alone takes are
run too; `gates` runs every corner.
"""

from __future__ import annotations

import re
import subprocess
import sys
from pathlib import Path

import pytest
from conftest import engine, engine_absent

ROOT = Path(__file__).resolve().parents[1]
CLI = ROOT / "tools" / "workcenter"
BOARDS = ROOT / "tests" / "boards"
EXAMPLES = ROOT / "examples"
TRACEBACK = "Traceback (most recent call last)"

needs_engines = engine(
    pytest.mark.skipif(
        engine_absent("kicad-cli") or engine_absent("ngspice"), reason="kicad-cli or ngspice is not installed"
    )
)


def _version(folder: Path) -> tuple[int, ...]:
    return tuple(int(n) for n in re.findall(r"\d+", folder.name))


def projects() -> list[Path]:
    """Every fixture board, and every project (a folder with a .kicad_pro) of each example's highest
    version folder."""
    found = sorted({p.parent for p in BOARDS.glob("*/*.kicad_pro")})
    for example in sorted(e for e in EXAMPLES.iterdir() if e.is_dir()):
        versions = [v for v in example.glob("v*") if v.is_dir() and re.fullmatch(r"v\d+(\.\d+)*", v.name)]
        if versions:
            work = max(versions, key=_version)
            found += sorted({p.parent for p in work.rglob("*.kicad_pro") if "build" not in p.parts})
    return found


def test_the_boards_run_are_the_fixtures_and_each_example_s_version_in_work():
    names = {p.relative_to(ROOT).as_posix() for p in projects()}
    assert "tests/boards/pass-block-ldo" in names
    assert "examples/ring-mouse/v0.6/motion" in names
    assert not any(n.startswith("examples/ring-mouse/v0.5") for n in names)


RUNS = (("ratings",), ("sim", "--nominal", "--strict"), ("gates",))


@needs_engines
@pytest.mark.parametrize("project", projects(), ids=lambda p: p.relative_to(ROOT).as_posix())
def test_no_command_ends_in_a_traceback(project, tmp_path):
    crashed = []
    for args in RUNS:
        run = subprocess.run(
            [sys.executable, str(CLI), args[0], str(project), *args[1:], "--out", str(tmp_path / args[0])],
            capture_output=True,
            text=True,
            check=False,
        )
        text = run.stdout + run.stderr
        if TRACEBACK in text:
            crashed.append(f"workcenter {' '.join(args)}: {text[text.index(TRACEBACK) :]}")
    assert not crashed, "\n".join(crashed)
