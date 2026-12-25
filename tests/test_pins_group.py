"""Every line of the 7 checks of what nobody declares, on every fixture board built for 1 of them.

Each check's own test file holds what that check makes of its own fixtures. This file holds the rest: what
the other 6 say of those boards, through the same 2 gates, with every check on. A fixture that plants a
fault fails a plain run on its own check's lines alone, but for the 3 boards named in `ALSO`; a fixture
that holds passes a plain run. A line another check prints is a `not judged` line, a warning: `LEFT`
counts each by gate and check, and a line that comes or goes changes a number here (PROCESSES.md P31 step
21, MISTAKES.md M423).

What stays, and why:

    logic-levels     a real part outside `rules/logic/levels.json` has no levels: BMP280, FT230XS, PCF8563
                     and DS90LV011A on the signals boards, PCF8574 on the bus boards, 1 line a part. On
                     the floating boards the STM32G031's low of 0.4 V at 8 mA meets the TLV755P's EN, which
                     reads a low up to 0.3 V: 2 datasheets that leave the level open, 1 line
    floating-inputs  what a planted fault of another check leaves open (4 signals boards, a regulator's BP
                     pin). The buffers' inputs on a header have a pull-down, and the ESP32's 2 input-only
                     pins go to ground
    power-up-state   an STM8's reset pin, which `rules/power-up.json` has no family for, and an ESP32-C3's
                     GPIO2, which its datasheet advises to pull up
    fail-debug-probe a sensor's I2C lines on a header: the pull-ups, the header's address, an open input
    decoupling       3 of the debug boards stand a capacitor far from its pin, or have none: failures

`pass-debug-access`, `pass-decoupling`, `pass-logic-levels` and `pass-power-up` hold with `--strict` under
all 7. The 7 boards of `ratings_node.py` and `fail-sim-bias` print 1 `floating-inputs` line each, which
tests/test_done.py holds.
"""

from __future__ import annotations

import json
import shutil
import subprocess
import sys
from pathlib import Path

import pytest
from conftest import engine

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools"))
import pinsfile  # noqa: E402

CLI = ROOT / "tools" / "workcenter"
BOARDS = ROOT / "tests" / "boards"
# A fixture's family, by the word after `pass-` or `fail-`, and the check it was built for.
FAMILIES = {
    "decoupling": "decoupling",
    "floating": "floating-inputs",
    "power-up": "power-up-state",
    "signals": "swapped-signals",
    "bus": "bus-addresses",
    "logic": "logic-levels",
    "debug": "debug-access",
}
GATES = ("erc", "drc")
# The lines another check prints on a family's boards that are `not judged`: {family: {(gate, check): n}}.
# A board that differs from its family stands under its own name.
LEFT: dict[str, dict[tuple[str, str], int]] = {
    "bus": {("erc", "logic-levels"): 1},
    "debug": {},
    "fail-debug-boot": {("erc", "power-up-state"): 1},
    "fail-debug-probe": {
        ("erc", "floating-inputs"): 1,
        ("erc", "swapped-signals"): 2,
        ("erc", "bus-addresses"): 1,
    },
    "fail-debug-unstated": {("erc", "power-up-state"): 1},
    "decoupling": {},
    "floating": {("erc", "logic-levels"): 1},
    "logic": {},
    "power-up": {},
    "fail-power-up-unsaid": {("erc", "floating-inputs"): 1},
    "signals": {("erc", "logic-levels"): 4},
    "fail-signals-crystal": {("erc", "floating-inputs"): 1, ("erc", "logic-levels"): 4},
    "fail-signals-pullup-none": {("erc", "floating-inputs"): 1, ("erc", "logic-levels"): 4},
    "fail-signals-uart": {("erc", "floating-inputs"): 1, ("erc", "logic-levels"): 4},
    "fail-signals-unstated": {("erc", "floating-inputs"): 1, ("erc", "logic-levels"): 4},
}
# The fail fixtures another check fails too, each with that check's failures: true faults of those boards.
ALSO: dict[str, dict[tuple[str, str], int]] = {
    "fail-debug-boot": {("drc", "decoupling"): 1},
    "fail-debug-probe": {("drc", "decoupling"): 1},
    "fail-debug-way-in": {("drc", "decoupling"): 1},
}


def fixtures() -> list[str]:
    return sorted(
        p.name
        for p in BOARDS.iterdir()
        if p.is_dir() and p.name.split("-", 1)[0] in ("pass", "fail") and family_of(p.name)
    )


def family_of(name: str) -> str | None:
    rest = name.split("-", 1)[1] if "-" in name else ""
    return next((f for f in FAMILIES if rest == f or rest.startswith(f + "-")), None)


def lines_of(name: str, out: Path) -> tuple[dict[str, str], dict[tuple[str, str, str], int]]:
    """A plain run of both gates on a fixture: each gate's status, and its checks' lines counted by
    (gate, check, `fail` or `not judged`)."""
    status, counts = {}, {}
    for gate in GATES:
        if gate == "drc" and not list((BOARDS / name).glob("*.kicad_pcb")):
            continue
        proc = subprocess.run(
            [sys.executable, str(CLI), gate, str(BOARDS / name), "--json", "--out", str(out / gate)],
            capture_output=True,
            text=True,
            check=False,
        )
        result = json.loads(proc.stdout)[0]
        status[gate] = result["status"]
        for kind, key in (("fail", "failures"), ("not judged", "warnings")):
            for line in result["details"].get(key, []):
                check = next((c for c in pinsfile.CHECKS if line.startswith(f"{c}: ")), None)
                if check:
                    counts[(gate, check, kind)] = counts.get((gate, check, kind), 0) + 1
    return status, counts


def test_every_fixture_of_the_group_has_a_family_and_every_family_a_board_that_holds():
    names = fixtures()
    assert len(names) == 49, names
    for family in FAMILIES:
        mine = [n for n in names if family_of(n) == family]
        assert len([n for n in mine if n.startswith("pass-")]) == 1, family
        assert len([n for n in mine if n.startswith("fail-")]) >= 4, family
    assert set(LEFT) - set(FAMILIES) <= set(names) and set(ALSO) <= set(names)


@engine(pytest.mark.skipif(shutil.which("kicad-cli") is None, reason="kicad-cli is needed"))
@pytest.mark.parametrize("name", fixtures())
def test_a_fixture_fails_on_its_own_check_alone_and_the_other_checks_lines_are_counted(name, tmp_path):
    family = family_of(name)
    own = FAMILIES[family]
    status, counts = lines_of(name, tmp_path)
    others = {key: n for key, n in counts.items() if key[1] != own}
    fails = {(gate, check): n for (gate, check, kind), n in others.items() if kind == "fail"}
    left = {(gate, check): n for (gate, check, kind), n in others.items() if kind == "not judged"}
    assert fails == ALSO.get(name, {}), name
    assert left == LEFT.get(name, LEFT.get(family, {})), name
    mine = sum(n for (gate, check, kind), n in counts.items() if check == own and kind == "fail")
    if name.startswith("pass-") or not mine:
        # a board that holds, or 1 whose own line is `not judged`: no gate is red but by another's failure
        assert {g for g, s in status.items() if s == "fail"} == {g for g, _ in fails}, (name, status)
    else:
        gate = "drc" if own in ("decoupling", "debug-access") else "erc"
        assert status[gate] == "fail", (name, status)
