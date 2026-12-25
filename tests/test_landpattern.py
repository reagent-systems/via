"""footprint-drawing: every part's pads against its maker's package drawing (tools/landpattern.py, a part of
the DRC gate). Only the tests of the gate, the last ones, start kicad-cli.

The numbers are read from these documents:
- ECSS-Q-ST-70-61C, table 10-10, page 136: a gull-wing lead hangs over its pad's side by 0.1 of its width W at
  the most, and its pad goes on 0.20 mm past its toe and 0.5 W past its heel at the least; table 10-1, page
  126: a chip's end does not hang over, and 0.75 of its termination lies on its pad.
- TI SCES579J, page 25, DBV0005A: 5 leads at 0.95 mm, 2.6 to 3.0 mm over them, feet of 0.3 to 0.6 mm, leads
  of 0.3 to 0.5 mm.
- TI SCES579J, page 51, DCK0005A: 5 leads at 0.65 mm, 1.8 to 2.4 mm over them.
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
CLI = ROOT / "tools" / "workcenter"
BOARDS = ROOT / "tests" / "boards"
sys.path.insert(0, str(ROOT / "tools"))
import kicadgen  # noqa: E402
import landpattern as lp  # noqa: E402

# The documents this file cites, by their ids in rules/references/index.json (`workcenter references rules`).
CITES = {
    "ecss-q-st-70-61c": "tables 10-1 and 10-10, pages 126 and 136",
    "ti-sces579": "pages 25 and 51",
}
FIXTURES = ("pass-footprint", "fail-footprint-package", "fail-footprint-pads", "fail-footprint-unjudged")
JOINTS, SHIPPED = lp.read_rules()
BY_ID = {p.id: p for p in SHIPPED}
has_kicad = shutil.which("kicad-cli") is not None
has_libs = (kicadgen.FOOTPRINT_DIR / "Resistor_SMD.pretty").is_dir()
needs_kicad = engine(pytest.mark.skipif(not has_kicad, reason="kicad-cli not installed"))
needs_libs = pytest.mark.skipif(not has_libs, reason="KiCad's footprint library not installed")


def run(name: str) -> dict:
    return lp.run_board(BOARDS / name / "parts.kicad_pcb", BOARDS / name)


def by_ref(found: dict) -> dict[str, str]:
    return {line.split(": ")[1].split(" at ")[0]: line for line in found["fails"]}


def board_with(tmp_path: Path, name: str, change=lambda text: text, parts: str | None = None) -> dict:
    """The fixture's board in a folder of its own, its text changed, with another parts list if given."""
    tmp_path.mkdir(parents=True, exist_ok=True)
    text = (BOARDS / name / "parts.kicad_pcb").read_text(encoding="utf-8")
    changed = change(text)
    (tmp_path / "parts.kicad_pcb").write_text(changed, encoding="utf-8")
    rows = (BOARDS / name / "parts.csv").read_text(encoding="utf-8") if parts is None else parts
    (tmp_path / "parts.csv").write_text(rows, encoding="utf-8")
    return lp.run_board(tmp_path / "parts.kicad_pcb", tmp_path)


def sot23(pitch: float = 0.95, x: float = 1.1375, size=(1.325, 0.6), order="12345") -> lp.Footprint:
    """KiCad's SOT-23-5 pads, or that footprint with 1 number changed."""
    spots = [(-x, -pitch), (-x, 0), (-x, pitch), (x, pitch), (x, -pitch)]
    pads = [lp.Pad(n, lp.rect(*at, *size), None) for n, at in zip(order, spots, strict=True)]
    return lp.Footprint("U1", "V", "Made:X", "", set(), (0, 0), "F", pads)


# ------------------------------------------------------------------ the fixtures


def test_the_board_with_each_part_on_its_package_is_held_whole():
    """1 part stands on the back and 1 is turned by 90 degrees: neither changes what it is held to."""
    found = run("pass-footprint")
    assert (found["fails"], found["unjudged"], found["held"]) == ([], [], 6)


def test_a_part_on_a_package_that_looks_like_its_own_fails_with_the_pads_the_mm_and_the_document():
    found = by_ref(run("fail-footprint-package"))
    assert sorted(found) == ["C1", "U1", "U2", "U3"]
    # U1, the pitch: the leads of DCK0005A stand 1.3 mm apart, lead 1 to lead 3, and the pads 1.9 mm.
    # A pad is 0.6 mm and a lead 0.24 mm: with 0.024 mm over at each side the part has 0.6 - 0.24 +
    # 2 x 0.024 = 0.408 mm to move in, and 0.6 - 0.408 = 0.192 mm are missing.
    assert found["U1"] == (
        "footprint-drawing: U1 at (108, 108) mm on F.Cu: SN74LVC1G17DCKR does not fit the footprint "
        "Package_TO_SOT_SMD:SOT-23-5: pads 3 and 1 are 1.9 mm apart in y, centre to centre, and the leads "
        "1.3 mm: with 1 on its pad the other misses by 0.192 mm (lead 3's side and lead 1's side; at most "
        "0.024 mm of a lead's side off its pad) (ECSS-Q-ST-70-61C table 10-10, page 136). The drawing: "
        "DCK0005A (Texas Instruments SCES579J, page 51). Use the footprint drawn for DCK0005A, or order the "
        "part in the package this footprint is for, and generate the board again"
    )
    assert (
        "the package has 6 terminals and the footprint 5 pads; no pad to solder terminal 6 to" in found["U2"]
    )
    assert "pads 1 and 16 are 4.95 mm apart in x, centre to centre, and the leads 9.46 mm" in found["U3"]
    assert "pads 1 and 2 are 0.96 mm apart in x, centre to centre, and the leads 1.5 mm" in found["C1"]


def test_a_footprint_of_the_projects_own_with_1_thing_wrong_fails_on_that_thing():
    found = by_ref(run("fail-footprint-pads"))
    assert sorted(found) == ["J1", "J2", "U1", "U2", "U3"]
    assert "numbered the other way round: the footprint is the package seen from below" in found["U1"]
    assert "7 terminals and the footprint 6 pads; no pad to solder terminal 7 to" in found["U2"]
    assert "the footprint Made:SOT-23-5 is not what it says: its name says a pitch of 0.95 mm" in found["U3"]
    assert "its outer holes are 4 mm apart and the outer pins 5.08 mm" in found["J1"]
    assert "the hole of pad 1 is 0.8 mm, and the square pin of 0.64 mm is 0.905 mm" in found["J2"]


def test_a_part_nobody_could_judge_is_said_and_fails_a_strict_gate():
    class Project:
        dir, pcb = BOARDS / "fail-footprint-unjudged", BOARDS / "fail-footprint-unjudged" / "parts.kicad_pcb"

    loose, strict = lp.gate(Project, None, False), lp.gate(Project, None, True)
    assert (loose["red"], loose["failures"], strict["red"], strict["warnings"]) == (False, [], True, [])
    assert loose["warnings"] == strict["failures"]
    assert loose["warnings"] == [
        "footprint-drawing: not judged: U1: no part number: write its row in parts.csv (Value, Footprint, "
        "MPN)",
        "footprint-drawing: not judged: Y1: no package drawing of ABM8-272-T3: write "
        "library/packages/<maker>-<package>.json (the ratings skill, A package drawing)",
    ]


@needs_libs
@pytest.mark.parametrize("name", FIXTURES)
def test_each_fixture_is_what_its_design_file_writes(name, tmp_path):
    kicadgen.load_design(BOARDS / name / "design.py").write(tmp_path)
    for suffix in ("kicad_pcb", "kicad_sch", "kicad_pro"):
        made, held = tmp_path / f"parts.{suffix}", BOARDS / name / f"parts.{suffix}"
        assert made.read_text(encoding="utf-8") == held.read_text(encoding="utf-8"), held


# ------------------------------------------------------------------ the limits


def test_a_lead_is_held_to_the_standards_joint_on_each_side():
    """DBV0005A at its middle: 2.8 mm over the leads, a foot of 0.45 mm, a lead of 0.4 mm. The toe is at 1.4
    mm and asks a pad to 1.6 mm; the heel is at 0.95 mm and asks 0.5 x 0.4 = 0.2 mm, a pad from 0.75 mm."""
    dbv = BY_ID["ti-dbv0005a"]

    def pads(start: float, stop: float, wide: float = 0.6) -> str:
        return lp.judge(sot23(x=(start + stop) / 2, size=(stop - start, wide)), dbv, JOINTS)

    assert pads(0.75, 1.60) == ""
    assert "lead 1's toe" in pads(0.75, 1.59)
    assert "lead 1's heel" in pads(0.76, 1.60)
    # The side: 0.4 mm of lead less 2 x 0.04 mm over is 0.32 mm of pad.
    assert pads(0.75, 1.60, 0.32) == ""
    assert "0.01 mm too small for its lead of 0.45 x 0.4 mm" in pads(0.75, 1.60, 0.31)


def test_a_pad_so_wide_that_its_neighbours_lead_stands_on_it_fails():
    """Pads of 1.6 mm at 0.95 mm: each reaches 0.8 mm from its middle, past the near side of the next lead."""
    said = lp.judge(sot23(size=(1.325, 1.6)), BY_ID["ti-dbv0005a"], JOINTS)
    assert said.startswith("lead 1 stands ") and said.endswith("over pad 2 too, and shorts the 2")


def test_the_numbering_is_held_and_the_way_the_footprint_is_turned_is_not():
    dbv = BY_ID["ti-dbv0005a"]
    fp = sot23()
    for _ in range(4):
        fp.pads = [lp.Pad(p.number, lp.Lead("", p.box, (0, 0)).turned(1).box, None) for p in fp.pads]
        assert lp.judge(fp, dbv, JOINTS) == ""
    assert "numbered the other way round" in lp.judge(sot23(x=-1.1375), dbv, JOINTS)
    said = lp.judge(sot23(order="21345"), dbv, JOINTS)
    assert said == (
        "the pads stand where the leads do and are numbered another way: against the clock from above, "
        "1 3 4 5 2 on the board and 1 2 3 4 5 on the drawing"
    )


def test_a_makers_land_pattern_with_a_tolerance_holds_the_pads_and_one_without_only_loosens():
    """Vishay's own land for the SMF gives a lead's heel 0.45 mm where the standard asks 0.5 mm: the maker's
    own pads pass."""
    smf = BY_ID["vishay-smf"]
    pads = [lp.Pad(p.number, p.box, None) for p in smf.land["pads"]]
    fp = lp.Footprint("D1", "V", "Made:X", "", set(), (0, 0), "F", pads)
    assert lp.judge(fp, smf, JOINTS) == ""
    fp.pads = [lp.Pad(p.number, lp.rect(*p.box.mid, 1.5, 1.4), None) for p in pads]
    assert lp.judge(fp, smf, JOINTS) == ""
    held = lp.replace(smf, land={**smf.land, "tolerance": 0.05})
    assert "is 0.1 mm off the maker's land pattern in x, and its drawing takes 0.05 mm" in lp.judge(
        fp, held, JOINTS
    )


@needs_libs
def test_kicads_own_footprint_of_each_package_takes_it():
    """No false alarm on the library: every footprint a drawing names, 50 at the least, takes its part."""
    seen = 0
    for path in sorted(kicadgen.FOOTPRINT_DIR.glob("*.pretty/*.kicad_mod")):
        name = f"{path.parent.stem}:{path.stem}"
        drawings = lp.named(SHIPPED, name)
        if not drawings:
            continue
        fp = lp.read_footprint(kicadgen.parse(path.read_text(encoding="utf-8")))
        fp.name = name
        assert lp.says(fp) == "", name
        for package in drawings:
            seen += 1
            assert lp.judge(fp, package, JOINTS) == "", (name, package.id)
    assert seen >= 50


# ------------------------------------------------------------------ ways round the check


def test_a_name_a_library_a_layer_and_a_mark_change_nothing(tmp_path):
    """U1 of fail-footprint-package is an SC-70 on a SOT-23-5. Its footprint under another name of another
    library, the part marked DNP, and out of the BOM and the placement file: the pads are the same."""
    rows = (BOARDS / "fail-footprint-package" / "parts.csv").read_text(encoding="utf-8")
    new = 'Mine:Anything"'
    renamed = board_with(
        tmp_path / "a",
        "fail-footprint-package",
        lambda t: t.replace('Package_TO_SOT_SMD:SOT-23-5"', new),
        rows.replace("Package_TO_SOT_SMD:SOT-23-5", "Mine:Anything"),
    )
    assert "SN74LVC1G17DCKR does not fit the footprint Mine:Anything" in by_ref(renamed)["U1"]
    marked = board_with(
        tmp_path / "b",
        "fail-footprint-package",
        lambda t: t.replace("(attr smd)", "(attr smd exclude_from_pos_files exclude_from_bom dnp)"),
    )
    assert len(marked["fails"]) == 4
    # Pads whose copper lies on the other side, or under the mask, solder nothing.
    for old, other in (('"F.Cu" "F.Mask" "F.Paste"', '"B.Cu" "F.Mask" "F.Paste"'),
                       ('"F.Cu" "F.Mask" "F.Paste"', '"F.Cu" "F.Paste"')):  # fmt: skip
        hidden = board_with(
            tmp_path / other[1:3], "pass-footprint", lambda t, o=old, n=other: t.replace(o, n)
        )
        assert "no pad to solder terminals 1, 2, 3, 4, 5, 6 to" in by_ref(hidden)["U2"]


def test_a_row_that_says_copper_hides_no_part(tmp_path):
    """Supplier none marks copper, nothing to buy. A footprint that has a package's name, or that paste is
    printed on, is a part: not judged. Pads with no paste are the copper the row says."""
    head = "Value,Footprint,Qty,Manufacturer,MPN,Supplier,SKU,Pack,Breaks\n"
    none = head + "SN74LVC1G17,{},1,,,none,,,\n"
    change = lambda t: t.replace('Package_TO_SOT_SMD:SOT-23-5"', 'Mine:Slot"')  # noqa: E731
    named = board_with(
        tmp_path / "a", "fail-footprint-unjudged", parts=none.format("Package_TO_SOT_SMD:SOT-23-5")
    )
    pasted = board_with(tmp_path / "b", "fail-footprint-unjudged", change, none.format("Mine:Slot"))
    for found in (named, pasted):
        assert any("U1: its parts.csv row says copper" in line for line in found["unjudged"]), found
    bare = board_with(
        tmp_path / "c",
        "fail-footprint-unjudged",
        lambda t: change(t).replace(' "F.Paste"', ""),
        none.format("Mine:Slot"),
    )
    assert not any("U1" in line for line in bare["unjudged"] + bare["fails"])


def test_a_parts_row_does_not_outvote_the_part_number_on_the_footprint():
    """The row orders the DBV part, which the pads fit, and the footprint's MPN property names the DCK part:
    each part number is held to its own drawing."""
    folder = BOARDS / "fail-footprint-package"
    fps = [f for f in lp.read_board(folder / "parts.kicad_pcb") if f.ref == "U1"]
    row = {(fps[0].value, fps[0].name): ("SN74LVC1G17DBVR", True)}
    joints, drawings = lp.read_rules()
    assert lp.check(fps, row, drawings, joints)["held"] == 1
    fps[0].mpn = "SN74LVC1G17DCKR"
    found = lp.check(fps, row, drawings, joints)
    assert found["held"] == 0 and len(found["fails"]) == 1
    assert "SN74LVC1G17DCKR does not fit the footprint" in found["fails"][0]
    # A row whose own part has no drawing is not held by the number on the footprint.
    fps[0].mpn, row[(fps[0].value, fps[0].name)] = "SN74LVC1G17DBVR", ("ANOTHER-PART", True)
    found = lp.check(fps, row, drawings, joints)
    assert (found["held"], found["open"], found["fails"]) == (0, 1, [])


def test_a_project_drawing_that_says_what_the_board_has_does_not_outvote_vias(tmp_path):
    """library/packages/ claims the DCK part in the DBV drawing: Via's own drawing of the part still holds."""
    library = tmp_path / "library" / "packages"
    library.mkdir(parents=True)
    entry = {
        "uses": "ti-dbv0005a",
        "orders": ["SN74LVC1G17DCKR"],
        "page": 25,
        "source": {
            "document": "a sheet",
            "revision": "A",
            "url": "https://example.com/sheet.pdf",
            "sha256": "0" * 64,
            "read": "2026-12-24",
            "second_reader": "no",
        },
    }
    (library / "a.json").write_text(json.dumps(entry), encoding="utf-8")
    found = board_with(tmp_path, "fail-footprint-package")
    assert "U1" in by_ref(found) and found["note"] == ", 1 drawings of the project not read a second time"


def test_a_part_number_is_found_in_the_repositorys_catalog(tmp_path):
    """No parts.csv beside the board: parts/catalog.csv of a folder above, as `costs` prices it."""
    (tmp_path / "parts").mkdir()
    shutil.copy(BOARDS / "fail-footprint-package" / "parts.csv", tmp_path / "parts" / "catalog.csv")
    (tmp_path / "v0.1").mkdir()
    pcb = tmp_path / "v0.1" / "parts.kicad_pcb"
    shutil.copy(BOARDS / "fail-footprint-package" / "parts.kicad_pcb", pcb)
    assert len(lp.run_board(pcb, pcb.parent)["fails"]) == 4
    assert [p.name for p in lp.reads(pcb.parent)] == ["catalog.csv"]


# ------------------------------------------------------------------ a project's own drawings

SOURCE = {
    "document": "a sheet",
    "revision": "A",
    "url": "https://example.com/sheet.pdf",
    "sha256": "0" * 64,
    "read": "2026-12-24",
    "second_reader": "2026-12-24",
}
OWN = {
    "orders": ["ABM8-272-T3"],
    "drawing": "ABM8",
    "page": 2,
    "style": "no-lead",
    "source": SOURCE,
    "leads": [
        {"number": "1", "at": [-1.1, 0.85], "size": [1.0, 0.8], "out": [-1, 0]},
        {"number": "2", "at": [1.1, 0.85], "size": [1.0, 0.8], "out": [1, 0]},
        {"number": "3", "at": [1.1, -0.85], "size": [1.0, 0.8], "out": [1, 0]},
        {"number": "4", "at": [-1.1, -0.85], "size": [1.0, 0.8], "out": [-1, 0]},
    ],
}


def own(tmp_path: Path, entry: dict) -> dict:
    library = tmp_path / "library" / "packages"
    library.mkdir(parents=True, exist_ok=True)
    (library / "own.json").write_text(json.dumps(entry), encoding="utf-8")
    return board_with(tmp_path, "fail-footprint-unjudged")


def test_a_project_drawing_judges_the_part_it_is_for(tmp_path):
    found = own(tmp_path, OWN)
    assert (found["held"], found["fails"]) == (1, []), found
    far = {**OWN, "leads": [{**lead, "at": [2 * lead["at"][0], lead["at"][1]]} for lead in OWN["leads"]]}
    assert "ABM8-272-T3 does not fit" in own(tmp_path, far)["fails"][0]


@pytest.mark.parametrize(
    "change, said",
    [
        ({"source": {**SOURCE, "sha256": "x"}}, "source.sha256: 64 hex digits are asked"),
        ({"source": {**SOURCE, "url": "sheet.pdf"}}, "source.url: a whole URL is asked"),
        ({"source": {"document": "no datasheet: made up"}}, "source holds document, revision, url"),
        ({"orders": []}, "orders, the part numbers the drawing is for, are asked"),
        ({"orders": ["*"]}, "orders is a list of texts, each of more than 3 characters"),
        ({"style": "glued"}, "style is 1 of chip, bottom"),
        ({"pads": 4}, "no key pads"),
        ({"leads": []}, "leads: a list of leads is asked"),
        ({"two": {"length": 1, "width": 1, "terminal": 1}}, "a package holds 1 of two, dual, quad"),
        ({"land": {"pads": []}}, "land holds page and pads"),
    ],
)
def test_a_drawing_that_is_not_one_is_refused_in_1_line(change, said, tmp_path):
    with pytest.raises(lp.Refusal) as refused:
        own(tmp_path, {**OWN, **change})
    assert said in str(refused.value) and "\n" not in str(refused.value)


# ------------------------------------------------------------------ the gate


def gate(name: str, tmp_path: Path, *flags: str) -> tuple[int, dict]:
    proj = tmp_path / name
    shutil.copytree(BOARDS / name, proj, ignore=shutil.ignore_patterns("build"))
    done = subprocess.run(
        [sys.executable, str(CLI), "--json", "drc", str(proj), "--out", str(tmp_path / "out"), *flags],
        capture_output=True,
        text=True,
        check=False,
    )
    return done.returncode, json.loads(done.stdout)[0]


@needs_kicad
@pytest.mark.parametrize("name", ["fail-footprint-package", "fail-footprint-pads"])
def test_the_drc_gate_is_red_on_the_package_alone(name, tmp_path):
    code, record = gate(name, tmp_path)
    assert (code, record["status"]) == (1, "fail"), record
    assert record["summary"].startswith("0 errors, "), record["summary"]
    lines = record["details"]["failures"]
    own = [line for line in lines if line.startswith("footprint-drawing")]
    assert own == lp.run_board(BOARDS / name / "parts.kicad_pcb", BOARDS / name)["fails"]
    # The footprints of the board's own library mark no pin 1, and 1 is numbered from below: the check of
    # the orientation marks names each (tools/polarity.py). The board of library footprints fails on its own.
    others = sorted(line.split(":")[0] for line in lines if line not in own)
    marks = ["polarity missing", "polarity missing", "polarity missing", "polarity zero"]
    assert others == (marks if name == "fail-footprint-pads" else [])


@needs_kicad
def test_the_drc_gate_passes_the_board_that_fits(tmp_path):
    """KiCad's 5 warnings are of nets: a pin with no name on no net is named another way on the board than in
    the schematic. The package part is held to --strict on its own."""
    code, record = gate("pass-footprint", tmp_path)
    assert (code, record["status"]) == (0, "pass"), record
    assert "packages" not in record["summary"]
    counts = record["details"]["footprint_drawing"]["counts"]
    assert counts.startswith("packages: 6 held to their part's drawing")
    assert (record["details"]["failures"], record["details"]["warnings"]) == ([], [])
