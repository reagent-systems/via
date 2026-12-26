"""`workcenter review` on the 2 boards of tests/boards/review_board.py, projects with no design file, with
KiCad's engines: `fail-review` gets each of its 5 planted faults named, and `pass-review` none.

The derating of C1 in `fail-review`: 5.25 V on a 6.3 V part is 0.83, over the 0.60 of EEE-INST-002, section
C1, table 4, page 23.
"""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
CLI = ROOT / "tools" / "workcenter"
BOARDS = ROOT / "tests" / "boards"
CITES = {
    "ti-slva680a": "section 1 and figure 1-2, page 2",
    "nasa-eee-inst-002": "section C1, table 4, page 23",
}

pytestmark = [
    pytest.mark.engine,
    pytest.mark.skipif(shutil.which("kicad-cli") is None, reason="kicad-cli is not installed"),
]


def say(lock: Path, *args: object) -> tuple[int, str]:
    proc = subprocess.run(
        [sys.executable, str(CLI), "review", *map(str, args)],
        capture_output=True,
        text=True,
        check=False,
        env=os.environ | {"WORKCENTER_LOCK_DIR": str(lock)},
    )
    return proc.returncode, proc.stdout + proc.stderr


def confirmed(name: str, tmp_path: Path) -> tuple[Path, str]:
    """A copy of the fixture with its proposal filled by hand, as an engineer does, and accepted. The
    first run's text."""
    shutil.copytree(BOARDS / "library", tmp_path / "library")
    project = tmp_path / name
    shutil.copytree(BOARDS / name, project)
    drawn = {f.name for f in project.iterdir()}
    _, first = say(tmp_path / "lock", project)
    now = {f.name for f in project.iterdir() if f.suffix != ".kicad_prl"}  # kicad-cli's own local settings
    assert now == drawn | {"build"}, "a review writes in build/ alone"
    page = project / "build" / "review" / "proposal.json"
    data = json.loads(page.read_text(encoding="utf-8"))
    own = "this fixture's own requirement"
    data["nets"]["+5V"] |= {"volts": [4.75, 5.25], "source": own}
    data["nets"]["SIG"] |= {"volts": [0, 3.3], "source": own}
    data["loads"]["J2.1"] |= {"amps": 0.05, "source": own}
    data["loads"]["J2.2"] |= {"amps": 0, "source": own}
    page.write_text(json.dumps(data), encoding="utf-8")
    code, text = say(tmp_path / "lock", project, "--accept")
    assert code == 0 and (project / "ratings.json").is_file() and (project / "board-rules.json").is_file(), (
        text
    )
    return project, first


def test_each_planted_fault_is_named_with_its_rule_source_value_and_place(tmp_path):
    project, first = confirmed("fail-review", tmp_path)
    # Before the engineer confirms a fact, the 2 faults that need one are not judged, and the run says so.
    # 3 of the lines not judged are the DRC gate's, of a folder that states nothing of its build: no part
    # number for the terminal block, the side its wires go in from, and who places the parts.
    assert "ratings.json beside the schematic" in first and "esd" not in first
    # The ERC gate's checks of the pins add 1 error and 1 line not judged: U1's open EN is the power-up
    # check's too, and U2's input comes from J1, open while nothing is plugged in.
    # The DRC gate's current-paths adds 1 line not judged: it cannot follow +3V3, the net the board's
    # copper leaves open, to its loads (KiCad's `unconnected_items` is the failure of that fault).
    assert "REVIEW FOUND FAULTS (5 errors, 0 warnings, 11 not confirmed, 6 not judged)" in first
    code, text = say(tmp_path / "lock", project)
    assert code == 1 and "REVIEW FOUND FAULTS (7 errors, 0 warnings, 7 not judged)" in text, text
    record = json.loads((project / "build" / "review" / "review.json").read_text(encoding="utf-8"))
    found = {f["rule"]: f for f in record["findings"]}
    assert set(found) == {
        # 1 fault: KiCad's 2 rules on U1's open EN, and the power-up check, which names the level it needs
        *("pin_not_connected", "pin_not_driven", "power-up-state"),
        *("clearance", "unconnected_items", "esd"),
        "capacitor.ceramic.voltage",
    }
    assert len(record["findings"]) == 7

    def place(rule: str) -> tuple:
        f = found[rule]
        return f["refs"], f["nets"], f["layer"], f["at"]

    assert place("pin_not_connected") == (["U1.3"], [], "F.Cu", [118.862, 105.95])
    refs, nets, layer, at = place("clearance")
    assert (refs, nets, layer) == (["U2.1"], ["/SIG_R"], "F.Cu")
    assert 119.8 < at[0] < 123 and 111 < at[1] < 111.6
    assert (found["clearance"]["measured"], found["clearance"]["limit"]) == ("0.1000 mm", "0.2000 mm")
    refs, nets, layer, _ = place("unconnected_items")
    # KiCad names either end of the gap by a pad or by the track on it, not the same one on each run.
    assert nets == ["+3V3"] and layer == "F.Cu" and set(refs) <= {"C2.1", "C3.1", "U1.5", "U2.5"}
    esd = found["esd"]
    assert (esd["refs"], esd["nets"], esd["at"]) == (["J1.2"], ["/SIG"], [103.0, 108.54])
    assert esd["page"] == "2" and "SLVA680A" in esd["source"]
    assert esd["measured"] == "no protector on the net"
    cap = found["capacitor.ceramic.voltage"]
    assert cap["refs"] == ["C1"] and cap["nets"] == ["+5V", "GND"] and cap["at"] == [115.5, 105.0]
    assert cap["measured"].endswith("5.25 V on 6.3 V rated is 0.83") and cap["limit"] == "0.60"
    assert cap["page"] == "23" and "EEE-INST-002" in cap["source"]
    # No Gerber is written for a board with an error, and the report holds each finding.
    assert not (project / "build" / "review" / "fab").exists()
    page = (project / "build" / "review" / "review.md").read_text(encoding="utf-8")
    assert all(f["source"] in page and f["text"] in page for f in record["findings"])


def test_the_clean_board_has_no_finding(tmp_path):
    project, first = confirmed("pass-review", tmp_path)
    # Not judged before the facts are confirmed: the regulator's circuit, which has no deck, 3 lines of
    # EXPORT's parts list (the 2 connectors have no part number, and no rule reads the 2 made-up numbers),
    # and 3 lines of the DRC gate's mechanical checks, for what a folder with no mechanical.json and no
    # part number for its terminal block does not say.
    # 1 more since the ERC gate's checks of the pins: U2's input comes from J1, open while nothing is
    # plugged in.
    assert "REVIEW FOUND NO FAULT (11 not confirmed, 8 not judged)" in first
    code, text = say(tmp_path / "lock", project)
    record = json.loads((project / "build" / "review" / "review.json").read_text(encoding="utf-8"))
    assert code == 0 and record["findings"] == [] and record["unconfirmed"] == [], text
    assert "REVIEW FOUND NO FAULT (9 not judged)" in text
    # What is left is said: the terminal block's package drawing, the side its wires go in from and who
    # assembles the board; the regulator's circuit has no deck, and its junction only a deck can give;
    # and the parts list's 3 lines, which a person who buys the parts must settle.
    assert [line.split(" (")[0].split(": nothing is known")[0] for line in record["unjudged"]] == [
        "erc: floating-inputs: U2 pin 2 on SIG_R: not judged",
        "drc: footprint-drawing: not judged: J1: no part number: write its row in parts.csv",
        "drc: access not judged: terminal block J1",
        "drc: assembly not judged: the front holds 7 surface-mount parts",
        "sim: U1",
        "sim: thermal: U1",
        "export: bom: not judged: 2 lines of the parts list with no part number, so nobody can buy the part",
        "export: bom: not judged: C1",
        "export: bom: not judged: C2",
    ]
    assert {g["gate"]: g["status"] for g in record["gates"]} == {
        "erc": "pass",
        "drc": "pass",
        "ratings": "pass",
        "sim": "skip",
        "export": "pass",
    }
    assert "board rules ti-slva680a-esd: 0 fail, 0 not judged" in text and "REVIEW CLEAN" not in text
