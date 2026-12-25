"""The DRC gate's crystal check on the boards of tests/boards/crystal_board.py and block_mcu.py.

By hand, on ABS25-32.768KHZ-12 (12 pF, 50 kohm, C0 1.35 pF) beside an MSP430FR5720:
pass:  22 pF and 22 pF in series are 11 pF, and crystals.json's stray of (2 + 1) / 2 = 1.5 pF makes 12.5 pF,
       4.2 % over 12 pF, inside the 5 % of rules/crystal-layout.json. The allowance of 300 kohm over
       50 kohm x (1 + 1.35 / 12)^2 = 61.9 kohm is 4.85, over 3.
far:   the crystal's 9 mm more make each wire 14 mm or more, over 10 mm.
load:  33 pF: 16.5 + 1.5 = 18 pF on 12 pF; 2 x (12 - 1.5) = 21 pF would fit.
start: 100 kohm: 300 / 123.8 = 2.42, under 3.
"""

from __future__ import annotations

import json
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
CLI = ROOT / "tools" / "workcenter"
BOARDS = ROOT / "tests" / "boards"

pytestmark = [
    pytest.mark.engine,
    pytest.mark.skipif(shutil.which("kicad-cli") is None, reason="kicad-cli is not installed"),
]


def drc(board: Path, out: Path, *flags: str) -> dict:
    run = subprocess.run(
        [sys.executable, str(CLI), "--json", "drc", str(board), "--out", str(out), *flags],
        capture_output=True,
        text=True,
        check=False,
    )
    record = json.loads(run.stdout)
    return record[0] if isinstance(record, list) else record


def test_the_board_that_passes_passes_strict(tmp_path):
    """pass-block-mcu, whose drive level no document states: the note says so, and what to measure."""
    record = drc(BOARDS / "pass-block-mcu", tmp_path, "--strict")
    assert record["status"] == "pass", record
    assert record["summary"].startswith("0 errors, 0 warnings (0 unconnected, 0 parity)")
    assert record["summary"].endswith("crystal layout (Y1): 0 fail, 0 not judged")
    notes = record["details"]["crystal_layout"]["notes"]
    assert any("the drive level is held by nothing" in n and "1 uW at the most" in n for n in notes)


@pytest.mark.parametrize(
    "variant, said",
    [
        ("far", ["mm of wire to U1.21, limit 10 mm", "mm of wire to U1.22, limit 10 mm"]),
        ("load", ["16.5 pF + 1.5 pF of stray = 18 pF, and it asks 12 pF"]),
        ("nocap", ["Y1.4 /U1_XOUT: no load capacitor to ground"]),
        ("under", ["signals run under it or between it and its capacitors: /U1_RST on B.Cu",
                   "the ground pour under it has a gap"]),
        ("ground", ["no ground pour lies under it"]),
        ("start", ["the oscillation allowance 300 kohm is 2.42 times its loaded ESR of 124 kohm, limit 3"]),
    ],
)  # fmt: skip
def test_each_fault_fails_on_its_own_lines(tmp_path, variant, said):
    record = drc(BOARDS / f"fail-crystal-{variant}", tmp_path)
    assert record["status"] == "fail", record
    assert record["summary"].startswith("0 errors, 0 warnings (0 unconnected, 0 parity)")
    assert f"crystal layout (Y1): {len(said)} fail, 0 not judged" in record["summary"]
    # The board with no ground pour under the crystal has 1 more line, of the check decoupling: with the
    # pour gone, C4's way back to U1's ground is 28 mm of track. No other board has a line of another check.
    also = [line for line in record["details"]["failures"] if line.startswith("decoupling: ")]
    assert [line[:22] for line in also] == (["decoupling: return: C4"] if variant == "ground" else [])
    assert record["summary"].endswith(
        "decoupling: 1 fail, 0 not judged" if also else f"crystal layout (Y1): {len(said)} fail, 0 not judged"
    )
    lines = [line for line in record["details"]["failures"] if line not in also]
    assert len(lines) == len(said), lines
    for line, words in zip(lines, said, strict=True):
        assert words in line and line.endswith("]"), line


def test_a_board_with_no_crystal_says_nothing_of_1(tmp_path):
    record = drc(BOARDS / "pass-rc-divider", tmp_path)
    assert record["status"] == "pass" and "crystal" not in record["summary"]


def test_with_no_crystals_json_the_load_is_not_judged_and_strict_fails(tmp_path):
    shutil.copytree(BOARDS / "pass-block-mcu", tmp_path / "boards" / "b")
    shutil.copytree(BOARDS / "library", tmp_path / "library")
    (tmp_path / "boards" / "b" / "crystals.json").unlink()
    loose = drc(tmp_path / "boards" / "b", tmp_path / "a")
    assert (
        loose["status"] == "pass"
        and "state `stray_farads` in crystals.json" in loose["details"]["warnings"][0]
    )
    assert drc(tmp_path / "boards" / "b", tmp_path / "c", "--strict")["status"] == "fail"


def test_a_file_it_cannot_read_fails_and_names_it(tmp_path):
    shutil.copytree(BOARDS / "pass-block-mcu", tmp_path / "b")
    (tmp_path / "b" / "crystals.json").write_text("{", encoding="utf-8")
    record = drc(tmp_path / "b", tmp_path / "out")
    assert record["status"] == "fail"
    assert any(
        "crystal layout: not run: " in line and "crystals.json" in line
        for line in record["details"]["failures"]
    )
