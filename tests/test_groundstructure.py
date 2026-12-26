"""ground-structure (tools/groundstructure.py) on the fixtures of tests/boards/ground_board.py, whose
docstring gives each sum, on copies of them changed to get past the check, and through the DRC gate."""

from __future__ import annotations

import json
import re
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
BOARDS = ROOT / "tests" / "boards"
sys.path.insert(0, str(ROOT / "tools"))

import groundstructure  # noqa: E402

CITES = {
    "ti-slyt512": "page 1 and figure 3; page 3",
    "ti-szza009": "section 2.1.1, page 4; section 2.1.7; section 2.2.1",
}
TIED = "pass-ground-tie"
# Each fixture that fails, the start of its 1 line, and words of the rest: the place, the limit, its document.
WRONG = {
    "fail-ground-floating": (
        "fail grounds GND and GNDA: no part joins them; GNDA holds C2.1 (131.05, 103)",
        ("1 net tie or 1 fitted 0 ohm part", "[SLYT512: page 1"),
    ),
    "fail-ground-loop": (
        "fail grounds GND and GNDA: they meet at 2 parts, NT1 (GND and GNDA) at (120, 112), NT2",
        ("limit 1 way between 2 grounds", "[SLYT512: page 3"),
    ),
    "fail-ground-crossing": (
        "fail split GND and GNDA on B.Cu: SIG on F.Cu crosses it at (120, 108.54)",
        ("every track crosses at the joint", "[SLYT512: page 1 and figure 3"),
    ),
    "fail-ground-return": (
        "fail ground GND: U1.3 (108.94, 103) on F.Cu reaches the GND pour only through U2.3 (116.94, 103)",
        ("put a via of GND at U1.3", "[SZZA009: section 2.2.1"),
    ),
    "fail-ground-thread": (
        "fail ground GND on F.Cu: the piece of the pour at (113.33, 103.93) carries the return of C3, U1, U2 "
        "and hangs on the rest of GND by the via at (110, 104.8) alone",
        ("limit: 2 ways", "[SZZA009: section 2.2.1"),
    ),
    "fail-ground-neck": (
        "fail ground GND on B.Cu: the piece of the plane at (110.12, 103.23) with the return of C3, U1 hangs "
        "on the rest by a neck 0.55 mm wide at (119.42, 106.03); limit 0.8 mm",
        ("net class Ground", "[SZZA009: section 2.1.7"),
    ),
    "fail-ground-strip": (
        "fail ground GND on B.Cu: the piece of the plane at (110.16, 103.16) with the return of C3, U1 hangs "
        "on the rest by a neck 0.56 mm wide and 4.19 mm long",
        ("limit 3 to 1 on a board of 2 copper layers", "[SZZA009: section 2.1.1, page 4"),
    ),
    "fail-ground-lie": (
        'fail grounds GND and GNDA: power.json under "ground-structure" says they are kept apart, and NT1 '
        "joins them",
        ("[SLYT512: page 1",),
    ),
}


def project(tmp_path: Path, name: str, *changes: tuple[str, str], grounds: dict | None = None) -> Path:
    """A copy of a fixture with its board and schematic changed: each pattern must stand in the board."""
    folder = tmp_path / name
    shutil.copytree(
        BOARDS / name, folder, ignore=shutil.ignore_patterns("build", "__pycache__", "*.kicad_prl")
    )
    board = folder / "ground.kicad_pcb"
    text = board.read_text(encoding="utf-8")
    for old, new in changes:
        text, n = re.subn(old, new, text, flags=re.DOTALL)
        assert n, old
    board.write_text(text, encoding="utf-8")
    if grounds is not None:
        (folder / "power.json").write_text(json.dumps({"ground-structure": grounds}), encoding="utf-8")
    return folder


def lines(folder: Path) -> list[str]:
    text = (folder / "ground.kicad_pcb").read_text(encoding="utf-8")
    return [f.line for f in groundstructure.judge(groundstructure.read_board(text), folder, "ground")]


def part(ref: str, old: str, new: str) -> tuple[str, str]:
    """A change inside 1 footprint of the board, the one `ref` names."""
    here = r"(?:(?!\n\t\(footprint ).)*?"
    return rf'(\n\t\(footprint {here}"Reference"\s+"{ref}"{here}){old}', rf"\g<1>{new}"


# ------------------------------------------------------------ the fixtures


@pytest.mark.parametrize("name", [TIED, "pass-ground-apart"])
def test_a_board_that_holds_every_rule_has_no_finding(name):
    assert lines(BOARDS / name) == []


@pytest.mark.parametrize("name", WRONG)
def test_each_way_of_getting_it_wrong_is_1_line(name):
    found = lines(BOARDS / name)
    start, rest = WRONG[name]
    assert len(found) == 1, found
    assert found[0].startswith(start)
    assert all(word in found[0] for word in rest), found[0]


def test_an_orphan_piece_of_the_pour_fails(tmp_path):
    """KiCad takes an island out of a pour unless the zone says to keep it, and then only warns."""
    square = "".join(f"(xy {x} {y})" for x, y in ((104, 113), (108, 113), (108, 118), (104, 118)))
    zone = (
        '(zone (net 1) (net_name "GND") (layer "F.Cu") (min_thickness 0.25) '
        f"(fill yes (island_removal_mode 1)) (polygon (pts {square})) "
        f'(filled_polygon (layer "F.Cu") (island) (pts {square})))'
    )
    folder = project(tmp_path, TIED)
    board = folder / "ground.kicad_pcb"
    text = board.read_text(encoding="utf-8")
    net = re.search(r'\(net (\d+) "GND"\)', text)
    zone = zone.replace("(net 1)", f"(net {net.group(1)})" if net else '(net "GND")')
    board.write_text(text.rstrip()[:-1] + zone + "\n)\n", encoding="utf-8")
    (found,) = lines(folder)
    assert found.startswith(
        "fail ground GND on F.Cu: a piece of the pour at (105.97, 115.53), 20.00 mm2, touches no"
    )


# ------------------------------------------------------------ what a project states


def test_2_ties_the_project_names_hold(tmp_path):
    said = {"joints": [{"nets": ["GND", "GNDA"], "at": ["NT1", "NT2"], "why": "1 under each converter"}]}
    assert lines(project(tmp_path, "fail-ground-loop", grounds=said)) == []


def test_a_statement_of_ties_that_differs_from_the_board_fails(tmp_path):
    said = {"joints": [{"nets": ["GND", "GNDA"], "at": ["NT1", "R1"], "why": "both"}]}
    (found,) = lines(project(tmp_path, "fail-ground-loop", grounds=said))
    assert "they meet also at NT2, and not at: R1" in found


def test_a_stated_crossing_holds_and_1_that_is_not_there_fails(tmp_path):
    said = {"crosses": {"SIG": "a level that changes once a day"}}
    assert lines(project(tmp_path, "fail-ground-crossing", grounds=said)) == []
    (found,) = lines(project(tmp_path, TIED, grounds=said))
    assert "says SIG crosses a split, and no track of it does" in found


@pytest.mark.parametrize(
    ("said", "why"),
    [
        ({"apart": [{"nets": ["GND", "GNDX"], "why": "x"}]}, "GNDX is no net of the board"),
        ({"apart": [{"nets": ["GND", "SIG"], "why": "x"}]}, "SIG is no ground of the board"),
        ({"apart": [{"nets": ["GND", "GNDA"], "why": ""}]}, "why"),
        ({"apart": [{"nets": ["GND"], "why": "x"}]}, "2 different grounds"),
        ({"joints": [{"nets": ["GND", "GNDA"], "at": ["NT9"], "why": "x"}]}, "NT9 is not on the board"),
        ({"ground": ["GND"]}, "ground"),
    ],
)
def test_a_statement_that_names_what_is_not_there_is_refused(tmp_path, said, why):
    with pytest.raises(groundstructure.Refusal, match='^power.json under "ground-structure": ') as caught:
        lines(project(tmp_path, TIED, grounds=said))
    assert why in str(caught.value)


def test_a_net_named_as_a_ground_cannot_be_stated_away(tmp_path):
    said = {"not_ground": {"GNDA": "it is quiet"}}
    found = lines(project(tmp_path, "fail-ground-floating", grounds=said))
    assert any("says it is no ground, and its name says it is one" in f for f in found)
    assert any("no part joins them" in f for f in found)


# ------------------------------------------------------------ ways past the check


def test_a_renamed_ground_with_a_pour_is_known_by_its_tie(tmp_path):
    found = lines(project(tmp_path, "fail-ground-loop", ("GNDA", "QUIET")))
    assert any("GND and QUIET: they meet at 2 parts" in f for f in found)


def test_a_renamed_ground_is_known_by_the_pins_named_vss(tmp_path):
    """The 1 thing left where neither a name nor a tie says it: asked for, and red with --strict."""
    found = lines(project(tmp_path, "pass-ground-apart", ('"GND"', '"RETURN"'), grounds={}))
    assert found == [f for f in found if f.startswith("not judged ground RETURN: ground pins U1.3 (VSS)")]
    assert len(found) == 1


def test_a_tie_marked_dnp_joins_nothing(tmp_path):
    folder = project(tmp_path, TIED, part("NT1", r"\(attr ", "(attr dnp "))
    assert any("no part joins them (NT1 stands between them and is marked DNP)" in f for f in lines(folder))


def test_a_0_ohm_part_left_out_of_the_bom_joins_nothing(tmp_path):
    zero = [part("NT1", r'"Value"\s+"tie"', '"Value" "0R"'), part("NT1", r"\(net_tie_pad_groups [^)]*\)", "")]
    assert any(
        "NT1 stands between them and is left out of the BOM" in f
        for f in lines(project(tmp_path, TIED, *zero))
    )


def test_a_2nd_joint_named_as_a_capacitor_is_a_joint_by_its_value(tmp_path):
    changes = [
        part("NT2", r"\(net_tie_pad_groups [^)]*\)", ""),
        part("NT2", r"\(attr [^)]*\)", "(attr smd)"),
        part("NT2", r'"Value"\s+"tie"', '"Value" "0R"'),
        ('"Reference"(\\s+)"NT2"', r'"Reference"\g<1>"C9"'),
        ('"NetTie:([^"]*)"(?=(?:(?!footprint).)*"C9")', '"Mine:thing"'),
    ]
    (found,) = lines(project(tmp_path, "fail-ground-loop", *changes))
    assert "C9 (GND and GNDA) at (120, 104)" in found


def test_a_capacitor_between_2_grounds_joins_nothing(tmp_path):
    changes = [
        part("NT1", r"\(net_tie_pad_groups [^)]*\)", ""),
        part("NT1", r"\(attr [^)]*\)", "(attr smd)"),
        part("NT1", r'"Value"\s+"tie"', '"Value" "4.7n"'),
        ('"Reference"(\\s+)"NT1"', r'"Reference"\g<1>"C9"'),
    ]
    assert any("no part joins them;" in f for f in lines(project(tmp_path, TIED, *changes)))


@pytest.mark.parametrize("name", ["fail-ground-crossing", "fail-ground-neck", "fail-ground-return"])
def test_the_other_side_of_the_board_is_held_as_well(tmp_path, name):
    swap = [('"F.Cu"', '"X.Cu"'), ('"B.Cu"', '"F.Cu"'), ('"X.Cu"', '"B.Cu"')]
    folder = project(tmp_path, name)
    before = lines(folder)
    board = folder / "ground.kicad_pcb"
    head, tail = board.read_text(encoding="utf-8").split("\n\t(setup", 1)
    for old, new in swap:
        tail = tail.replace(old, new)
    board.write_text(head + "\n\t(setup" + tail, encoding="utf-8")
    turned = [f.replace("F.Cu", "X.Cu").replace("B.Cu", "F.Cu").replace("X.Cu", "B.Cu") for f in before]
    assert lines(folder) == turned


def test_a_return_through_a_passive_parts_pad_is_a_way_of_its_own(tmp_path):
    """SZZA009 section 2.2.1 speaks of active components in a chain: U1's ground pin taken to its own
    capacitor's pad, whose via carries both, is no chain of 2 of them. U1.3's via is taken out and its
    track ends on C3.1."""
    track = (
        r"\(start 108\.9375 103\)\n\t\t\(end 108\.9375 105\)",
        "(start 108.9375 103)\n\t\t(end 111.0875 103)",
    )
    folder = project(tmp_path, TIED, track, (r"\n\t\(via\n\t\t\(at 108\.9375 105\).*?\n\t\)", ""))
    assert lines(folder) == []


def test_a_pour_that_is_not_filled_is_not_judged(tmp_path):
    folder = project(tmp_path, TIED, (r"\n\t\t\(filled_polygon.*?\n\t\t\)", ""))
    found = [f for f in lines(folder) if f.startswith("not judged")]
    assert [f.split(":")[0] for f in found] == [
        "not judged ground GND on B.Cu",
        "not judged ground GNDA on B.Cu",
    ]


def test_a_battery_protectors_vss_behind_its_transistors_is_no_question():
    """pass-block-protect: U1.4 (VSS) stands on CELL-, which the 2 transistors part from GND."""
    path = BOARDS / "pass-block-protect" / "protect.kicad_pcb"
    board = groundstructure.read_board(path.read_text(encoding="utf-8"))
    assert groundstructure.pin_facts(path.parent)[("U1", "4")][0] == "VSS"
    assert groundstructure.judge(board, path.parent, "protect") == []


def test_the_words_of_a_ground():
    words = json.loads(groundstructure.PACK.read_text(encoding="utf-8"))["ground_words"]["value"]
    yes = ("GND", "/GND", "/adc/AGND", "GND_PWR", "PGND1", "VSSA", "AVSS", "0V", "Earth", "CHASSIS_GND")
    no = ("VDD", "unconnected-(U1-GND-Pad3)", "10V", "SIGNAL", "-BATT", "GROW")
    assert [n for n in yes if not groundstructure.is_ground(n, words)] == []
    assert [n for n in no if groundstructure.is_ground(n, words)] == []


# ------------------------------------------------------------ through the gate


def say(*args: object) -> tuple[int, str]:
    command = [sys.executable, str(ROOT / "tools" / "workcenter"), *map(str, args)]
    proc = subprocess.run(command, capture_output=True, text=True, check=False)
    return proc.returncode, proc.stdout + proc.stderr


needs_kicad = pytest.mark.skipif(shutil.which("kicad-cli") is None, reason="kicad-cli is not installed")


@pytest.mark.engine
@needs_kicad
@pytest.mark.parametrize("name", ["pass-ground-tie", "fail-ground-return"])
def test_a_fixture_is_what_its_design_file_writes(tmp_path, name):
    """The net tie keeps its pad groups on the way (kicadgen): without them KiCad calls it a short."""
    folder = tmp_path / "boards" / name
    shutil.copytree(BOARDS / name, folder, ignore=shutil.ignore_patterns("build", "__pycache__", "*.kicad_*"))
    module = (BOARDS / "ground_board.py").read_text(encoding="utf-8")
    tools = 'str(Path(__file__).resolve().parents[2] / "tools")'
    assert tools in module
    text = module.replace(tools, repr(str(ROOT / "tools")))
    (tmp_path / "boards" / "ground_board.py").write_text(text, encoding="utf-8")
    code, said = say("design", folder / "design.py")
    assert code == 0, said
    wrote = (folder / "ground.kicad_pcb").read_text(encoding="utf-8")
    assert '(net_tie_pad_groups "1, 2")' in wrote
    assert lines(folder) == lines(BOARDS / name)


@pytest.mark.engine
@needs_kicad
def test_a_board_whose_grounds_hold_passes_drc_strict(tmp_path):
    code, text = say("drc", BOARDS / TIED, "--out", tmp_path, "--strict")
    assert code == 0, text
    assert "PASS   drc        0 errors, 0 warnings (0 unconnected, 0 parity)" in text


@pytest.mark.engine
@needs_kicad
@pytest.mark.parametrize("name", ["fail-ground-loop", "fail-ground-return", "fail-ground-floating"])
def test_kicad_finds_nothing_and_the_drc_gate_fails(tmp_path, name):
    code, text = say("drc", BOARDS / name, "--out", tmp_path)
    assert code == 1, text
    assert "FAIL   drc        0 errors, 0 warnings (0 unconnected, 0 parity)" in text
    assert "ground-structure: 1 fail, 0 not judged" in text
    assert "- ground-structure: " + WRONG[name][0].removeprefix("fail ") in text
