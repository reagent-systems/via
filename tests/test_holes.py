"""The DRC gate's hole check (tools/holes.py), its table (rules/holes.json) and Design.mounting_hole().

A published example board, a fire alarm communicator, said its 4 mounting holes were isolated. Its ground
pours stood 0.25 mm from the holes' walls on 3 layers, under the screws' heads, and every gate was GREEN:
KiCad's `min_hole_clearance` was held, and KiCad knows of no screw. The fixtures of
tests/boards/holes_board.py hold that fault and its relatives; KiCad finds 0 errors on each.
"""

from __future__ import annotations

import json
import math
import re
import shutil
import subprocess
import sys
import uuid
from pathlib import Path

import pytest
from conftest import engine, engine_absent, router_absent

ROOT = Path(__file__).resolve().parents[1]
CLI = ROOT / "tools" / "workcenter"
BOARDS = ROOT / "tests" / "boards"
sys.path.insert(0, str(ROOT / "tools"))
sys.path.insert(0, str(BOARDS))
sys.dont_write_bytecode = True  # no __pycache__ beside holes_board.py: a test lists the folders there
import documents  # noqa: E402
import guide  # noqa: E402
import holes  # noqa: E402
import holes_board  # noqa: E402
import kicadchild  # noqa: E402
import kicadgen  # noqa: E402

needs_libs = pytest.mark.skipif(
    not (kicadgen.SYMBOL_DIR / "Mechanical.kicad_sym").is_file(), reason="KiCad's libraries are not installed"
)
needs_kicad = engine(pytest.mark.skipif(engine_absent("kicad-cli"), reason="kicad-cli is not installed"))
needs_router = engine(
    pytest.mark.skipif(bool(router_absent()), reason=router_absent() or "FreeRouting is not installed")
)
CITES = {  # test_a_source_names_a_document_the_index_or_the_project_holds, as a project would write them
    "iso-7045-1994": "table 1",
    "mil-hdbk-454c": "table 69-I",
    "ti-slvsdg1": "page 3",
}
ISOLATED = holes_board.ISOLATED
FOUR = ["F.Cu", "In1.Cu", "In2.Cu", "B.Cu"]


def say(*args: object) -> tuple[int, str]:
    proc = subprocess.run(
        [sys.executable, str(CLI), *map(str, args)], capture_output=True, text=True, check=False
    )
    return proc.returncode, proc.stdout + proc.stderr


def drc(board: Path, out: Path, *more: str) -> tuple[int, list[str], str]:
    """The DRC gate on a board: its exit code, its failure and warning lines, its whole text."""
    code, text = say("drc", board, "--out", out, *more)
    return code, [ln.strip()[2:] for ln in text.splitlines() if ln.startswith("       - ")], text


# ------------------------------------------------------------------ the table


def test_every_number_of_the_table_is_the_one_its_document_says():
    """A web page's number stands in the index's own words of it; a size in inches is that size in mm."""
    pack = holes.read_pack()
    index = json.loads((ROOT / "rules" / "references" / "index.json").read_text(encoding="utf-8"))
    docs = {d["id"]: d for d in index["documents"]}
    for name, row in pack["fabs"].items():
        says = [v["says"] for v in docs[row["document"]]["values"]]
        for key, cell in row.items():
            if key == "document":
                continue
            if "by_layers" in cell:
                mil = {n: round(mm / 0.0254) for n, mm in cell["by_layers"].items()}
                assert mil == {"4": 7, "6": 8, "8": 9, "10": 10}
                assert all(any(f"{n}L ≥{v}MIL" in s for s in says) for n, v in mil.items())
                continue
            assert any(s.startswith(cell["says"].split(",")[0]) for s in says), (name, key)
            assert re.search(rf"(?<![\d.]){cell['mm']:g}(?!\d)", cell["says"]), (name, key)
    for bearing in pack["bearings"].values():
        assert all(cite["document"] in docs for cite in bearing.values())
    inch = {
        "boltport-asme-b18.6.3-pan": ("pan head", 1),
        "boltport-asme-b18.3-socket": ("socket head", 4),
    }
    for doc, (what, column) in inch.items():
        for value in docs[doc]["values"]:
            size, *numbers = value["says"].replace("(", "").replace(")", "").split()
            row = pack["fasteners"][f"#{size}"]
            assert row[what] == pytest.approx(float(numbers[column - 1]) * 25.4)
            if what == "socket head":
                assert row["screw"] == pytest.approx(float(numbers[0]) * 25.4)
    for name, row in pack["fasteners"].items():
        if name.startswith("M"):
            assert row["screw"] == float(name[1:])


@needs_libs
def test_the_table_s_footprints_are_kicad_s_and_pass_their_screw():
    for name, row in holes.read_pack()["fasteners"].items():
        for tail, kind in (("", "np_thru_hole"), ("_Pad", "thru_hole")):
            pads = kicadgen.load_footprint(f"MountingHole:{row['footprint']}{tail}").pads
            assert [p.kind for p in pads] == [kind] and pads[0].drill > row["screw"], (name, tail)


def test_a_fab_that_publishes_no_distance_is_held_to_the_least_that_is_published():
    named = holes.Fab("jlcpcb-2layer")
    assert named.copper("bare", "F.Cu", 4).mm == 0.2 and named.copper("plated", "In1.Cu", 4).mm == 0.3
    osh = holes.Fab("oshpark-2layer").copper("bare", "F.Cu", 2)
    assert osh.mm == 0.2 and "jlcpcb-2layer; oshpark-2layer publishes none" in osh.why
    assert holes.Fab("sierra-circuits-web").copper("bare", "In1.Cu", 4).mm == 0.3302
    pcbway = holes.Fab("pcbway-standard")
    got = [pcbway.copper("bare", "In1.Cu", n).mm for n in (4, 6, 8, 10, 16)]
    assert got == [0.1778, 0.2032, 0.2286, 0.254, 0.254]


def test_with_no_fab_an_inner_layer_takes_1_fab_s_distance_with_its_own_drill():
    """PCBWay's 0.1778 with OSH Park's 0.0508 would be 0.2286 mm: no fab makes that board."""
    limit = holes.Fab(None).inner("bare", "In1.Cu", 4)
    assert limit.mm == pytest.approx(0.1778 + 0.075) and "pcbway-standard" in limit.why
    assert holes.Fab("jlcpcb-2layer").inner("bare", "In1.Cu", 4).mm == pytest.approx(0.275)


def test_the_room_under_a_washer_is_the_metal_s_edge_with_the_screw_against_the_wall():
    """The washer lies loose on the screw: its bore, 3.38 mm at the most, lets it slide 0.19 mm further."""
    entry = holes.read_entry("H1", ISOLATED)
    fab = holes.Fab("jlcpcb-2layer")
    slid = (3.38 - 3) / 2
    assert holes.keep_out(entry, "bare", "F.Cu", 4, fab).mm == pytest.approx((7 - 3) / 2 + slid + 0.075)
    # The router that cuts a cutout misses by 0.2 mm where the drill misses by 0.075.
    assert holes.keep_out(entry, "cutout", "F.Cu", 4, fab).mm == pytest.approx((7 - 3) / 2 + slid + 0.2)
    corners = 5.5 / math.cos(math.radians(30))
    assert holes.keep_out(entry, "bare", "B.Cu", 4, fab).mm == pytest.approx((corners - 3) / 2 + 0.075)
    bare = holes.read_entry("H1", {**ISOLATED, "front": "insulated"})
    assert holes.keep_out(bare, "bare", "F.Cu", 4, fab).mm == 0.2


def judged(
    fab: str | None, kind: str = "bare", net: str = "", entry=None, mounting=False, drill=1.6, **near
) -> object:
    """A hole of `drill` mm on a 2-layer board, held to `fab`: `near` is the copper by layer, F and B. 1.6 mm
    lets no screw of the table through."""
    record = {
        "ref": "J1",
        "kind": kind,
        "at": [0.0, 0.0],
        "drill": [drill, drill],
        "net": net,
        "near": {"F.Cu": near.get("F", {}), "B.Cu": near.get("B", {})},
        "own": {},
        "open": [True, True],
    }
    return holes.judge_hole(record, entry, mounting, list(holes.OUTER), holes.Fab(fab), 3.0, "J1")


def test_copper_under_another_fab_s_distance_is_not_judged_on_a_board_whose_own_fab_has_none():
    near = {"F": {"GND": [0.15, "the pour"]}}
    for fab in (None, "jlcpcb-2layer"):
        assert len(judged(fab, **near).failures) == 1, fab
    got = judged("oshpark-2layer", **near)
    assert not got.failures and got.unjudged[0].startswith("hole not judged: J1: F.Cu: copper of GND")
    assert got.line.startswith("hole J1: not judged: ")


def test_a_distance_at_its_limit_holds_and_1_under_it_fails():
    for mm, fails in ((0.2, 0), (0.1995, 0), (0.198, 1), (0.0, 1)):
        assert len(judged("jlcpcb-2layer", F={"/A": [mm, "a track"]}).failures) == fails, mm


def test_a_plated_hole_s_own_net_may_reach_it_until_its_entry_says_isolated():
    near = {"F": {"GND": [0.0, "the pour"], "/V": [2.5, "a track"]}}
    said = judged(None, "plated", "GND", mounting=True, drill=3.2, **near)
    assert len(said.failures) == 1 and "does not say what goes through it" in said.failures[0]
    assert said.unjudged == []
    said = judged(
        None, "plated", "GND", entry=holes.read_entry("J1", ISOLATED), mounting=True, drill=3.2, **near
    ).failures
    assert any("copper of GND" in ln for ln in said) and not any("copper of V" in ln for ln in said)


def test_any_hole_a_screw_passes_is_asked_for_whatever_it_is_called_and_whatever_net_it_is_on():
    """No name is read: the width alone. A hole wider than any metal of the table is held by no fastener."""
    pack = holes.read_pack()
    widths = {1.9: False, 2.0: True, 3.2: True, 13.0: True, 13.1: False}
    assert {w: holes.takes_screw({"drill": [w, w]}, pack) for w in widths} == widths
    assert not holes.takes_screw({"drill": [3.0, 9.0], "passes": 1.5}, pack)  # an L of 1.5 mm
    for kind, net in (("bare", ""), ("plated", ""), ("plated", "GND"), ("cutout", "")):
        got = judged(None, kind, net, drill=3.2)
        assert got.failures == [] and len(got.unjudged) == 1, (kind, net)
        assert "a M3 screw passes it" in got.unjudged[0], (kind, net)
        assert ("its pad is on GND" in got.unjudged[0]) == (net == "GND"), (kind, net)
        assert judged(None, kind, net, drill=1.6).unjudged == [], (kind, net)
    peg = holes.read_entry("J1", {"fastener": "none", "why": "a peg"})
    assert judged(None, "plated", "GND", entry=peg, drill=3.2, F={"GND": [0.0, "the pour"]}).unjudged == []


def test_metal_that_slips_into_its_hole_holds_no_board():
    """A 4 mm head in a 6.4 mm hole. With the screw against 1 side the metal must reach over the other: its
    diameter and the screw's are 2 holes wide at the least."""
    small = {**ISOLATED, "fastener": "M2", "front": "pan head", "back": "pan head"}
    fails = judged(None, entry=holes.read_entry("J1", small), drill=6.4).failures
    assert len(fails) == 2 and "4 mm wide, slips into the 6.4 mm hole with the 2 mm screw" in fails[0]
    for mm, count in ((3.41, 0), (3.39, 1)):  # 2 x 3.2 - 3
        own = {**ISOLATED, "front": {"diameter_mm": mm, "source": "ISO 7045"}}
        assert len(judged(None, entry=holes.read_entry("J1", own), drill=3.2).failures) == count, mm
    for row in holes.read_pack()["fasteners"].values():  # every metal of the table bears on its own hole
        hole, least = holes.clearance_hole(row), min(row[k] for k in ("pan head", "socket head", "washer"))
        assert least + row["screw"] >= 2 * hole


def test_an_entry_says_why_where_no_geometry_can_tell():
    """A screw smaller than its hole takes, and a face with no metal on it."""

    def asked(**more) -> list[str]:
        return judged(None, entry=holes.read_entry("J1", {**ISOLATED, **more}), drill=3.2).unjudged

    assert asked() == [] and asked(fastener="#4") == []  # #4 has KiCad's 3.2 mm hole too
    assert "wider than its own 2.7 mm: name the fastener" in asked(fastener="M2.5")[0]
    assert "front is insulated: say `why`" in asked(front="insulated")[0]
    assert "front and back are insulated" in asked(front="insulated", back="insulated")[0]
    assert asked(front="insulated", why="a nylon washer") == [] == asked(fastener="M2.5", why="the case's")


def test_a_net_of_another_name_is_another_net():
    """GND and /GND: KiCad holds them apart, and so does a screw bonded to 1 of them."""
    bonded = holes.read_entry("J1", {**ISOLATED, "bond": "GND"})
    near = {"F": {"GND": [0.0, "the pour"], "/GND": [1.8, "the pour"]}}
    got = judged(None, "plated", "GND", entry=bonded, drill=3.2, **near).failures
    assert sum("copper of /GND (the pour) is 1.800 mm" in ln for ln in got) == 1
    assert not any("copper of GND" in ln for ln in got)
    # A bond written as a person writes it finds the local label's net where the board has that alone.
    alone = {"F": {"/GND": [0.0, "the pour"]}}
    got = judged(None, "plated", "/GND", entry=bonded, drill=3.2, **alone).failures
    assert not any("copper of" in ln for ln in got)


def test_a_countersink_is_wall_as_wide_as_it_is_at_each_layer():
    """6.3 mm wide at 90 degrees round a 3.2 mm drill: 1.55 mm past the wall at the face, 1.35 at 0.2 mm."""
    sink = {"face": 0, "size": 6.3, "angle": 90.0, "depth": 1.55}
    hole = {"drill": [3.2, 3.2], "sinks": [sink]}
    root = kicadgen.parse(
        '(kicad_pcb (general (thickness 1.6)) (setup (stackup (layer "F.Cu") (layer "dielectric 1" '
        '(thickness 0.2)) (layer "In1.Cu") (layer "dielectric 2" (thickness 1.36)) (layer "B.Cu"))))'
    )
    names = ["F.Cu", "In1.Cu", "B.Cu"]
    got = holes.sunk(hole, holes.depths(root, names))
    assert got == {"F.Cu": pytest.approx(1.55), "In1.Cu": pytest.approx(1.35)}
    behind = holes.sunk({"drill": [3.2, 3.2], "sinks": [{**sink, "face": 1}]}, holes.depths(root, names))
    assert behind == {"B.Cu": pytest.approx(1.55), "In1.Cu": pytest.approx(0.19)}
    # A file with no stackup says nothing of the inner layer's depth: it is taken where the cone is widest.
    bare = holes.depths(kicadgen.parse("(kicad_pcb (general (thickness 1.6)))"), names)
    assert holes.sunk(hole, bare) == {"F.Cu": pytest.approx(1.55), "In1.Cu": pytest.approx(1.55)}
    counterbore = {"drill": [3.2, 3.2], "sinks": [{**sink, "angle": 0.0, "depth": 0.5}]}
    assert holes.sunk(counterbore, holes.depths(root, names)) == dict.fromkeys(names[:2], pytest.approx(1.55))
    fab = holes.Fab("jlcpcb-2layer")
    assert holes.keep_out(None, "bare", "F.Cu", 4, fab, 1.55).mm == pytest.approx(1.75)


def ring(*points: tuple) -> list:
    return [list(p) for p in points]


def arc(x: float, y: float, r: float, start: int, end: int, step: int) -> list:
    return [
        [x + r * math.cos(math.radians(a)), y + r * math.sin(math.radians(a))]
        for a in range(start, end, step)
    ]


def test_a_slot_open_to_the_edge_is_found_by_its_shape():
    """A U slot, a half hole and a square notch hold a screw from 2 sides. The corner of an L, a shallow
    curve and a bay wider than any metal do not."""
    box = ring((25, 0), (25, 40), (0, 40), (0, 0))  # y down, the slot in the top edge

    def found(*wall: list) -> int:
        shape = [*wall, *box]
        both = [kicadchild.notches(r, 2.0, 13.081) for r in (shape, shape[::-1])]
        assert len(both[0]) == len(both[1])  # whichever way the outline runs
        return len(both[0])

    u = arc(10, 8, 1.6, 180, -1, -10)
    assert found([8.4, 0], *u, [11.6, 0]) == 1
    [wall] = kicadchild.notches([[8.4, 0], *u, [11.6, 0], *box], 2.0, 13.081)
    assert [8.4, 0] in wall and [11.6, 0] in wall  # the slot's sides are its wall, to its mouth
    assert found(*arc(10, 0, 1.75, 180, -1, -10)) == 1  # a card's half hole
    assert found([8, 0], [8, 5], [11, 5], [11, 0]) == 1
    assert found([9, 0], [9, 5], [10.5, 5], [10.5, 0]) == 0  # 1.5 mm: no screw passes
    assert found([5, 0], [5, 9], [20, 9], [20, 0]) == 0  # 15 mm: no metal bridges it
    corner = ring((12, 0), (12, 20), (25, 20), (25, 40), (0, 40), (0, 0))
    assert kicadchild.notches(corner, 2.0, 13.081) == []  # the corner of an L
    assert found(*arc(10, -3, 5, 143, 36, -10)) == 0  # a curve of 107 degrees


def test_an_entry_speaks_for_the_holes_of_1_footprint_or_for_1_place():
    pack = holes.read_pack()
    m3 = holes.read_entry("x", ISOLATED)
    peg = holes.read_entry("x", {"fastener": "none", "why": "a peg"})

    def hole(ref: str, of: str, x: float, drill: float, kind: str = "bare") -> dict:
        return {"ref": ref, "of": of, "at": [x, 0.0], "drill": [drill, drill], "kind": kind}

    found = [hole("J1", "J1", 0, 3.2), hole("J1", "J1", 5, 1.0), hole("J1", "J1", 9, 3.2)]
    found += [hole("@20,0", "", 20, 3.2, "cutout"), hole("via at (30.00, 0.00)", "", 30, 3.2)]
    assert holes.assign({"J1": m3}, found, pack) == ({0: "J1", 2: "J1"}, [])  # not its 1 mm pin
    assert holes.assign({"J1": peg}, found, pack)[0] == {0: "J1", 1: "J1", 2: "J1"}
    said = holes.assign({"@9,0": peg, "J1": m3, "@20,0": m3, "@30,0": m3}, found, pack)
    assert said == ({0: "J1", 2: "@9,0", 3: "@20,0", 4: "@30,0"}, [])
    bad = holes.assign({"@9,1": m3, "J9": m3}, found, pack)[1]
    assert [b.split(" names ")[0] for b in bad] == ["hole mounting.json: J9", "hole mounting.json: @9,1"]
    twins = [hole("H1 at (0, 0)", "H1", 0, 3.2), hole("H1 at (7, 0)", "H1", 7, 3.2)]
    keys, bad = holes.assign({"H1": m3}, twins, pack)
    assert keys == {} and "the reference of 2 footprints with a hole" in bad[0] and "@0,0, @7,0" in bad[0]


def test_a_rule_file_of_the_project_s_own_goes_under_the_fabs_only_with_its_document(tmp_path):
    rules = tmp_path / "own.kicad_dru"
    text = '(version 1)\n# {}\n(rule "h"\n\t(constraint hole_clearance (min {}mm)))\n'
    rules.write_text(text.format("https://example.com/caps", 0.01), encoding="utf-8")
    limit = holes.fab_of(str(rules), list(holes.OUTER)).copper("bare", "F.Cu", 2)
    assert limit.mm == 0.2 and limit.known and "own asks 0.01 and names no document" in limit.why
    rules.write_text(text.format("https://example.com/caps", 0.3), encoding="utf-8")
    assert holes.fab_of(str(rules), list(holes.OUTER)).copper("bare", "F.Cu", 2).mm == 0.3
    page = "https://jlcpcb.com/capabilities/pcb-capabilities"
    rules.write_text(text.format(page, 0.15), encoding="utf-8")
    assert holes.fab_of(str(rules), list(holes.OUTER)).copper("bare", "F.Cu", 2).mm == 0.15


def test_a_source_names_a_document_the_index_or_the_project_holds(tmp_path):
    for text in ("x", "a standard, clause 1", "the datasheet, page 4", "", "ISO 70455"):
        assert not documents.known(text, tmp_path), text
    for text in ("ISO 7045:1994, table 1", "MIL-HDBK-454C table 69-I", "OP18002EN, page 4", "SLVSDG1C p. 3"):
        assert documents.known(text), text
    (tmp_path / "library").mkdir()
    head = "MPN,Kind,URL,File\nTL4242,datasheet,https://example.com/a.pdf,datasheets/own-washer.pdf\n"
    (tmp_path / "library" / "sources.csv").write_text(head, encoding="utf-8")
    (tmp_path / "v0.1").mkdir()
    assert documents.known("own-washer.pdf, page 2", tmp_path / "v0.1")
    assert documents.known("TL4242's datasheet", tmp_path) and not documents.known("own-washer.pdf")


# ------------------------------------------------------------------ mounting.json


@pytest.mark.parametrize(
    ("change", "said"),
    [
        ({"fastener": "M7"}, "fastener is 'M7'; rules/holes.json holds M2, M2.5"),
        ({"front": "nut"}, "front is 'nut'; write pan head, socket head, washer, standoff, insulated"),
        ({"front": {"diameter_mm": 9.0}}, "needs `source`: the document and its page"),
        ({"front": {"diameter_mm": 2, "source": "x"}}, "a number over the screw's 3 mm, not 2"),
        ({"front": {"diameter_mm": True, "source": "x"}}, "not True"),
        (
            {"front": {"diameter_mm": 9.0, "bore_mm": 9.5, "source": "x"}},
            "bore_mm lies between the screw's 3",
        ),
        (
            {"front": {"diameter_mm": 9.0, "bore": 3.4, "source": "x"}},
            "no key bore; the keys are diameter_mm",
        ),
        ({"fastener": "M5"}, "holds no standoff for M5; write back as"),
        ({"bond": ""}, 'bond is "none" or the name of a net'),
        ({"bonded": "GND"}, "no key bonded; the keys are back, bond, fastener, front, why"),
        ({"fastener": "none"}, "says `why`"),
        ({"fastener": "none", "why": "a peg"}, "has `why` and no other key"),
    ],
)
def test_an_entry_that_says_too_little_is_refused_with_what_to_write(change, said):
    with pytest.raises(holes.Refusal, match=re.escape(said)):
        holes.read_entry("mounting.json H1", {**ISOLATED, **change})


def test_each_missing_key_of_an_entry_is_named():
    with pytest.raises(holes.Refusal, match="says no back, bond"):
        holes.read_entry("mounting.json H1", {"fastener": "M3", "front": "washer"})


def test_a_file_of_another_shape_is_1_line(tmp_path):
    for text in ("[]", '{"H1": {}}', '{"holes": []}', "{"):
        (tmp_path / "mounting.json").write_text(text, encoding="utf-8")
        entries, bad = holes.read_project(tmp_path)
        assert not entries and len(bad) == 1 and bad[0].startswith("mounting.json: "), text


def test_what_is_a_mounting_hole():
    assert holes.is_mounting("MountingHole:MountingHole_3.2mm_M3")
    assert holes.is_mounting("Own:Mounting-Hole_M3")
    assert not holes.is_mounting("MountingHole:ToolingHole_1.152mm")
    assert holes.is_mounting("Own:Standoff", "H3", 3.2) and holes.is_mounting("Own:X", "MH1", 2.2)
    assert not holes.is_mounting("Connector_PinHeader_2.54mm:PinHeader_1x03", "H1", 1.0)
    assert not holes.is_mounting("Connector_USB:USB_C", "J1", 3.2)


# ------------------------------------------------------------------ the fixtures


@needs_kicad
def test_pass_holes_holds_an_isolated_and_a_bonded_hole(tmp_path):
    code, _, text = drc(BOARDS / "pass-holes", tmp_path, "--strict")
    assert code == 0, text
    assert "holes (no fab named): 2 measured, 0 fail, 0 not judged" in text
    lines = [ln.strip() for ln in text.splitlines() if ln.strip().startswith("hole ")]
    assert len(lines) == 2
    assert lines[0].startswith(
        "hole H1: held: 3.2 mm bare hole, M3, washer on the front, standoff on the back, bond none, F.Cu 2.2"
    )
    # The generator's room is the gate's: on each layer the pour stands past the limit, by under 0.1 mm.
    for got, least in re.findall(r"Cu ([\d.]+) to GND \(least ([\d.]+)\)", lines[0]):
        assert float(least) <= float(got) < float(least) + 0.1
    assert "bond GND, ties GND to the fastener" in lines[1]


UNNAMED = (
    "hole SCR1: a M3 screw passes it and the project does not say what goes through it: write the entry SCR1 "
    'in mounting.json, the fastener, or "fastener": "none" with `why`',
    "hole via at (106.00, 124.00): a M3 screw passes it (its pad is on GND) and the project does not say "
    'what goes through it: write the entry @106,124 in mounting.json, the fastener, or "fastener": "none" '
    "with `why`",
)
FAULTS = {
    "plane": "hole H1: In1.Cu: copper of GND (the pour) is 0.001 mm from the wall, under 0.253 mm (0.1778 "
    "hole to copper + 0.075 drill position, the least a fab publishes, pcbway-standard)",
    "washer": "hole H1: F.Cu: copper of GND (the pour) is 0.251 mm from the wall, under 2.241 mm (a 7 mm "
    "washer on a 3 mm screw against the wall, 0.19 mm of play in its bore, + 0.0508 drill position, the "
    "least a fab publishes, oshpark-2layer)",
    "bond": "hole H1: it is bonded to GND and is not plated: nothing joins the fastener to GND",
    "unsaid": "hole H1: In1.Cu: copper of GND (the pour) is 0.251 mm from the wall, under 0.253 mm (0.1778 "
    "hole to copper + 0.075 drill position, the least a fab publishes, pcbway-standard)",
    "slot": "hole cutout @130.75,115: F.Cu: copper of GND (the pour) is 0.001 mm from the wall, under 0.200 "
    "mm (hole to copper, the least a fab publishes, jlcpcb-2layer)",
}


UNSAID = (
    "hole H1: H1 is a mounting hole and the project does not say what goes through it or what it is bonded "
    "to: write its entry in mounting.json"
)


def stripped(tmp_path: Path, board: str) -> Path:
    """A copy of a fixture whose board has no pour and which has no mounting.json."""
    folder = tmp_path / "bare"
    shutil.copytree(BOARDS / board, folder, ignore=shutil.ignore_patterns("build", "mounting.json"))
    pcb = folder / "holes.kicad_pcb"
    root = kicadgen.parse(pcb.read_text(encoding="utf-8"))
    pours = [z for z in kicadgen.children(root, "zone") if kicadgen.child(z, "keepout") is None]
    assert pours
    for zone in pours:
        root.remove(zone)
    pcb.write_text(kicadgen.dumps(root), encoding="utf-8")
    return folder


@needs_kicad
def test_a_mounting_hole_nobody_spoke_for_fails_with_no_copper_near_it(tmp_path):
    """No copper is near it, and the board fails with --strict and without it, as it did before the hole
    was held to its screw's least metal: nothing says what the screw touches."""
    folder = stripped(tmp_path, "fail-holes-unsaid")
    found = holes.check(folder / "holes.kicad_pcb", folder, None)
    assert (found["failures"], found["not_judged"]) == ([UNSAID], [])
    assert "hole H1: FAIL: 3.2 mm bare hole, a mounting hole with no entry" in found["lines"][0]
    project = type("P", (), {"pcb": folder / "holes.kicad_pcb", "dir": folder, "name": "holes"})
    plain, strict = holes.gate(project, False, None), holes.gate(project, True, None)
    assert (plain["red"], plain["failures"], plain["warnings"]) == (True, [UNSAID], [])
    assert (strict["red"], strict["failures"]) == (True, [UNSAID])


@needs_kicad
def test_a_hole_nobody_spoke_for_is_held_to_the_least_metal_of_its_screw(tmp_path):
    """The board with 0.2505 mm of GND round H1 on F.Cu, and no word of what goes through the hole."""
    folder = tmp_path / "b"
    shutil.copytree(
        BOARDS / "fail-holes-washer", folder, ignore=shutil.ignore_patterns("build", "mounting.json")
    )
    found = holes.check(folder / "holes.kicad_pcb", folder, None)
    assert len(found["failures"]) == 2 and found["failures"][0] == UNSAID and found["not_judged"] == []
    assert found["failures"][1].startswith(
        "hole H1: F.Cu: copper of GND (the pour) is 0.251 mm from the wall, under 1.351 mm (a 5.6 mm pan "
        "head on a 3 mm screw against the wall + 0.0508 drill position"
    )


def test_the_least_metal_is_the_smallest_the_table_gives_the_largest_screw_that_passes():
    pack = holes.read_pack()
    got = holes.least_metal(3.2, pack)
    assert (got.fastener, got.front, got.back, got.bond) == ("M3", "pan head", "pan head", "none")
    assert got.bearing == {"F.Cu": 5.6, "B.Cu": 5.6}  # a socket head has 5.68, a standoff 6.35
    assert holes.least_metal(2.9, pack).fastener == "#4"  # 2.8448 mm
    assert holes.least_metal(1.9, pack) is None


@needs_kicad
@pytest.mark.parametrize("variant", sorted(FAULTS))
def test_each_faulty_board_fails_on_its_hole_and_kicad_finds_nothing(variant, tmp_path):
    code, fails, text = drc(BOARDS / f"fail-holes-{variant}", tmp_path)
    assert code == 1, text
    assert "0 errors, 0 warnings (0 unconnected, 0 parity)" in text
    assert fails == [*([UNSAID] if variant == "unsaid" else []), FAULTS[variant]]


@needs_kicad
def test_a_screw_s_hole_no_name_gives_away_is_named_and_fails_strict(tmp_path):
    """The published fault again with another footprint name (SCR1, `Own:Screw_M3`), and a GND via a screw
    passes: both came out GREEN with --strict while the check knew a mounting hole by its name."""
    code, said, text = drc(BOARDS / "fail-holes-unnamed", tmp_path)
    assert code == 0 and said == [f"warning: {ln}" for ln in UNNAMED], text
    code, said, text = drc(BOARDS / "fail-holes-unnamed", tmp_path, "--strict")
    assert code == 1 and said == list(UNNAMED)
    assert "0 errors, 0 warnings (0 unconnected, 0 parity)" in text
    assert "hole SCR1: not judged: 3.2 mm bare hole, a screw's size with no entry, F.Cu 0.251 to GND" in text


@needs_libs
@needs_kicad
def test_the_fixtures_are_what_their_script_writes(tmp_path):
    for variant in holes_board.VARIANTS:
        holes_board.build(variant).write(tmp_path / variant)
        made = {p.name for p in holes_board.folder(variant).iterdir() if p.is_file()}
        assert made == {p.name for p in (tmp_path / variant).iterdir() if p.is_file()}, variant
        for name in made - {"holes.kicad_pcb"}:  # the fill's own points are KiCad's version's
            assert (tmp_path / variant / name).read_bytes() == (
                holes_board.folder(variant) / name
            ).read_bytes(), (variant, name)


def with_entry(tmp_path: Path, board: str, **holes_said: dict) -> Path:
    """A copy of a fixture with another mounting.json."""
    folder = tmp_path / board
    shutil.copytree(BOARDS / board, folder, ignore=shutil.ignore_patterns("build"))
    said = {"holes": {k.replace("at_", "@").replace("_", ","): v for k, v in holes_said.items()}}
    (folder / "mounting.json").write_text(json.dumps(said), encoding="utf-8")
    return folder


@needs_kicad
def test_an_unfilled_pour_is_not_judged_and_fails_strict(tmp_path):
    folder = tmp_path / "b"
    shutil.copytree(BOARDS / "fail-holes-plane", folder, ignore=shutil.ignore_patterns("build"))
    pcb = folder / "holes.kicad_pcb"
    root = kicadgen.parse(pcb.read_text(encoding="utf-8"))
    for zone in kicadgen.children(root, "zone"):
        kicadgen.remove_children(zone, {"filled_polygon"})
    pcb.write_text(kicadgen.dumps(root), encoding="utf-8")
    found = holes.check(pcb, folder, None)
    assert not found["failures"] and len(found["not_judged"]) == 1
    assert found["not_judged"][0].startswith("hole not judged: the pour of GND on In1.Cu is not filled")
    project = type("P", (), {"pcb": pcb, "dir": folder, "name": "holes"})
    assert not holes.gate(project, False, None)["red"] and holes.gate(project, True, None)["red"]


@needs_kicad
def test_a_named_fab_s_own_distance_is_held(tmp_path):
    """0.2505 mm of plane to an isolated M3 hole's wall: under JLCPCB's 0.2 with its drill's 0.075."""
    folder = with_entry(tmp_path, "fail-holes-unsaid", H1=holes_board.NO_METAL)
    found = holes.check(folder / "holes.kicad_pcb", folder, "jlcpcb-2layer")
    assert len(found["failures"]) == 1 and "is 0.251 mm from the wall, under 0.275 mm" in found["failures"][0]
    found = holes.check(folder / "holes.kicad_pcb", folder, "oshpark-2layer")
    assert found["failures"] == []  # the least published, PCBWay's 0.1778, and OSH Park's drill, 0.0508


@needs_kicad
def test_a_bonded_hole_s_net_is_its_own_and_another_net_is_not(tmp_path):
    """H2 of the pass board stands in GND. Said to be isolated, or bonded to SIG, it fails."""
    folder = with_entry(tmp_path, "pass-holes", H1=ISOLATED, H2=ISOLATED)
    found = holes.check(folder / "holes.kicad_pcb", folder, None)["failures"]
    assert any('H2: bond is "none" and its pad is on GND' in ln for ln in found)
    assert sum("H2: " in ln and "copper of GND (the pour)" in ln for ln in found) == 4
    folder = with_entry(tmp_path / "2", "pass-holes", H1=ISOLATED, H2={**ISOLATED, "bond": "SIG"})
    found = holes.check(folder / "holes.kicad_pcb", folder, None)["failures"]
    assert "hole H2: it is bonded to SIG and has a pad on GND on F.Cu" in found


@needs_kicad
def test_a_screw_wider_than_its_hole_and_an_entry_of_no_hole_fail(tmp_path):
    big = {**ISOLATED, "fastener": "M4"}
    folder = with_entry(tmp_path, "pass-holes", H1=big, H2={**ISOLATED, "bond": "GND"}, H9=ISOLATED)
    found = holes.check(folder / "holes.kicad_pcb", folder, None)["failures"]
    assert "hole H1: a M4 screw, 4 mm, does not pass a 3.2 mm hole" in found
    assert "hole mounting.json: H9 names no hole of the board" in found


@needs_kicad
def test_a_cutout_a_fastener_goes_through_is_named_by_its_place(tmp_path):
    said = {"fastener": "none", "why": "a slot for a strap"}
    folder = with_entry(tmp_path, "fail-holes-slot", **{"at_130.75_115": said})
    found = holes.check(folder / "holes.kicad_pcb", folder, None)
    assert len(found["failures"]) == 1 and "no fastener (a slot for a strap)" in found["lines"][0]
    folder = with_entry(tmp_path / "2", "fail-holes-slot", **{"at_130.75_115": ISOLATED})
    found = holes.check(folder / "holes.kicad_pcb", folder, None)["failures"]
    assert any("a M3 screw, 3 mm, does not pass a 1.5 mm hole" in ln for ln in found)


@needs_kicad
def test_a_hole_check_that_does_not_run_is_red(monkeypatch):
    def gone(*_):
        raise kicadchild.Missing("KiCad's Python is not found")

    monkeypatch.setattr(kicadchild, "run", gone)
    folder = BOARDS / "pass-holes"
    project = type("P", (), {"pcb": folder / "holes.kicad_pcb", "dir": folder, "name": "holes"})
    said = holes.gate(project, False, None)
    assert said["red"] and said["failures"] == ["hole check not run: KiCad's Python is not found"]


def test_a_board_with_no_hole_starts_no_kicad(monkeypatch):
    monkeypatch.setattr(kicadchild, "run", None)
    folder = BOARDS / "pass-rc-divider"
    assert holes.check(next(folder.glob("*.kicad_pcb")), folder, None)["summary"] == "holes: none to judge"


@needs_kicad
def test_inspect_holes_prints_the_same_lines(tmp_path):
    code, text = say("inspect", "holes", BOARDS / "fail-holes-washer")
    assert code == 1 and FAULTS["washer"] in text
    code, text = say("inspect", "holes", BOARDS / "pass-holes", "--json")
    assert code == 0 and [h["ref"] for h in json.loads(text)["holes"]] == ["H1", "H2"]


# ------------------------------------------------------------------ the generator


def design(**more) -> kicadgen.Design:
    d = kicadgen.Design(name="t", namespace=uuid.UUID(int=77), copper_layers=4, **more)
    d.power_nets = {"GND": "GND"}
    d.flagged_nets = ["GND"]
    return d


@needs_libs
def test_mounting_hole_writes_its_entry_and_an_area_no_pour_enters():
    d = design(fab="jlcpcb-2layer")
    d.mounting_hole("H1", (110.0, 110.0), **ISOLATED, sch_at=(50.8, 50.8))
    assert d.mounting == {"H1": ISOLATED}
    by_layer = {layer: k for k in d.keepouts for layer in k["layers"]}
    assert sorted(by_layer) == sorted(FOUR) and all(k["pours"] for k in d.keepouts)
    for layer, least in (("F.Cu", 2.265), ("In1.Cu", 0.3), ("B.Cu", 1.7504)):
        # Each side of the polygon stands outside the circle the gate asks.
        poly = by_layer[layer]["polygon"]
        sides = zip(poly, poly[1:] + poly[:1], strict=True)
        near = min(kicadgen._seg_dist((110.0, 110.0), a, b) for a, b in sides)
        assert 1.6 + least <= near < 1.6 + least + 0.02, layer
    assert d.board().count("(copperpour not_allowed)") == 3


@needs_libs
def test_a_bonded_hole_s_pad_keeps_other_nets_off_and_lets_its_own_in():
    d = design()
    part = d.mounting_hole("H1", (110.0, 110.0), **{**ISOLATED, "bond": "GND"}, sch_at=(50.8, 50.8))
    assert part.nets == {"1": "GND"} and not d.keepouts
    # The washer's room, 2.2408 from the wall, less the ring of the 6.4 mm pad: (6.4 - 3.2) / 2.
    assert part.pad_room == pytest.approx(2.2408 - 1.6)
    assert "(clearance 0.6408)" in d.board()
    assert f'(image "{part.footprint.lib_id}#H1"' in d.dsn()


@needs_libs
@needs_kicad
@needs_router
def test_a_route_past_an_isolated_and_a_bonded_hole_holds(tmp_path):
    """SIG's 2 pins lie on a straight line through both holes: the router goes round each, the GND pour
    fills round H1 and joins H2, and KiCad and the hole check find nothing."""
    d = design()
    pins = (("J1", "SIG", 103), ("J2", "SIG", 137), ("J3", "GND", 120))
    d.outline = (100.0, 100.0, 140.0, 120.0)
    for k, (ref, net, x) in enumerate(pins):
        at = (50.8 + 25.4 * k, 50.8)
        y = 110 if net == "SIG" else 103
        d.add(ref, "Connector_Generic:Conn_01x01", net, holes_board.PIN, at, {"1": net}, pcb_at=(x, y))
    d.mounting_hole("H1", (112.0, 110.0), **ISOLATED, sch_at=(50.8, 101.6))
    d.mounting_hole("H2", (127.0, 110.0), **{**ISOLATED, "bond": "GND"}, sch_at=(76.2, 101.6))
    d.zone("GND", layers=("F.Cu", "B.Cu"))
    kicadgen.route(d, tmp_path / "route", passes=10, timeout=600)
    d.write(tmp_path)
    assert d.segments and not kicadgen.drc_errors(d.filled) and kicadgen.open_connections(d.filled)[0] == 0
    found = holes.check(tmp_path / "t.kicad_pcb", tmp_path, None)
    assert found["failures"] == [] and [h["ref"] for h in found["holes"]] == ["H1", "H2"]
    h2 = found["holes"][1]["layers"]["F.Cu"]
    assert h2["net"] in ("SIG", "") and "ties GND to the fastener" in found["lines"][1]


@needs_kicad
def test_copper_drawn_as_a_line_or_a_text_counts_and_so_does_a_track(tmp_path):
    """A drawing and a text on F.Cu at H1 have no net, and lie under the washer all the same."""
    folder = with_entry(tmp_path, "pass-holes", H1=ISOLATED, H2={**ISOLATED, "bond": "GND"})
    pcb = folder / "holes.kicad_pcb"
    drawn = {
        "a line": "(gr_line (start 104 103.5) (end 108 103.5) (stroke (width 0.2) (type solid)) "
        '(layer "F.Cu"))',
        "a text": '(gr_text "M3" (at 106 103.6 0) (layer "F.Cu") '
        "(effects (font (size 1 1) (thickness 0.15))))",
        "a track": '(segment (start 104 103.5) (end 108 103.5) (width 0.2) (layer "F.Cu") (net "SIG"))',
    }
    whole = pcb.read_text(encoding="utf-8")
    for what, node in drawn.items():
        pcb.write_text(whole.rstrip().removesuffix(")") + f"\t{node}\n)\n", encoding="utf-8")
        found = holes.check(pcb, folder, None)["failures"]
        assert len(found) == 1 and found[0].startswith("hole H1: F.Cu: copper of "), (what, found)


@needs_kicad
def test_the_wall_of_a_via_with_no_ring_is_copper_on_an_inner_layer(tmp_path):
    """A via whose unused rings are taken away still carries its plated wall through every layer: 0.1 mm
    from the hole's wall, computed from the places, where the ring alone would be `nothing within`."""
    folder = stripped(tmp_path, "fail-holes-unsaid")
    pcb = folder / "holes.kicad_pcb"
    whole = pcb.read_text(encoding="utf-8")
    at = next(
        kicadgen.atoms(kicadgen.child(fp, "at"))
        for fp in kicadgen.children(kicadgen.parse(whole), "footprint")
        if "MountingHole" in str(fp[1])
    )
    x = float(at[0]) + 3.2 / 2 + 0.1 + 0.3 / 2
    via = (
        f'(via (at {x:g} {at[1]}) (size 0.5) (drill 0.3) (layers "F.Cu" "B.Cu") (remove_unused_layers yes) '
        '(keep_end_layers yes) (net "GND"))'
    )
    pcb.write_text(whole.rstrip().removesuffix(")") + f"\t{via}\n)\n", encoding="utf-8")
    [hole] = holes.check(pcb, folder, None)["holes"]
    assert hole["layers"]["In1.Cu"]["least"] == pytest.approx(0.1, abs=0.002)
    assert hole["layers"]["F.Cu"]["least"] < 0.001  # its ring is 0.1 mm wide


def drawn(tmp_path: Path, *nodes: str, swap: tuple = (), **holes_said: dict) -> dict:
    """What the check finds on a copy of the pass board with nodes added, each (old, new) of `swap` written
    in, and other entries beside its own."""
    said = {"H1": ISOLATED, "H2": {**ISOLATED, "bond": "GND"}, **holes_said}
    folder = with_entry(tmp_path, "pass-holes", **said)
    pcb = folder / "holes.kicad_pcb"
    whole = pcb.read_text(encoding="utf-8")
    for old, new in swap:
        assert whole.count(old) == 1, old
        whole = whole.replace(old, new)
    more = "".join(f"\t{node}\n" for node in nodes)
    pcb.write_text(whole.rstrip().removesuffix(")") + more + ")\n", encoding="utf-8")
    return holes.check(pcb, folder, None)


def footprint(ref: str, at: str, *nodes: str) -> str:
    return (
        f'(footprint "Own:Part" (layer "F.Cu") (uuid "{uuid.uuid5(uuid.NAMESPACE_URL, ref + at)}") (at {at}) '
        f'(property "Reference" "{ref}" (at 0 0 0) (layer "F.Fab") (effects (font (size 1 1)))) '
        f"{' '.join(nodes)})"
    )


@needs_kicad
def test_a_footprint_s_value_on_copper_lies_under_the_washer_like_any_text(tmp_path):
    """KiCad keeps a footprint's Reference and Value apart from its other drawings, and plots them."""
    old = '(property "Value" "M3"\n\t\t\t(at 0 4.15 0)\n\t\t\t(layer "F.Fab")\n\t\t\t(uuid "1a65ddf9'
    new = old.replace("0 4.15 0", "0 2.4 0").replace("F.Fab", "F.Cu")
    [fail] = drawn(tmp_path, swap=[(old, new)])["failures"]
    assert fail.startswith("hole H1: F.Cu: copper of no net (a drawing or a text of H1)")
    hidden = new.replace("(uuid", "(hide yes)\n\t\t\t(uuid")
    assert drawn(tmp_path / "2", swap=[(old, hidden)])["failures"] == []


@needs_kicad
def test_a_footprint_of_the_same_reference_does_not_lend_its_copper_to_a_hole(tmp_path):
    """A second H1 with a pad 0.3 mm from the first one's hole: its pad 0 was taken for the hole's own."""
    pad = '(pad "1" smd rect (at 0 0) (size 2 1) (layers "F.Cu" "F.Mask") (net "SIG"))'
    found = drawn(tmp_path, footprint("H1", f"{106 + 1.6 + 0.3 + 1} 106", pad))
    assert len(found["failures"]) == 1
    assert found["failures"][0].startswith("hole H1 at (106, 106): F.Cu: copper of SIG")
    assert "is 0.300 mm from the wall" in found["failures"][0]


@needs_kicad
def test_the_ring_of_an_unplated_hole_on_a_net_is_copper_at_its_wall(tmp_path):
    pad = '(pad "1" np_thru_hole circle (at 0 0) (size 5 5) (drill 3.2) (layers "*.Cu" "*.Mask") (net "SIG"))'
    peg = {"fastener": "none", "why": "a tooling hole"}
    found = drawn(tmp_path, footprint("X1", "120 118", pad), X1=peg)["failures"]
    assert sum("hole X1: " in ln and "copper of SIG (a pad of X1) is 0.000 mm" in ln for ln in found) == 4


@needs_kicad
def test_a_round_cutout_and_a_slot_open_to_the_edge_are_named_by_their_places(tmp_path):
    circle = (
        '(gr_circle (center 120 112) (end 121.6 112) (stroke (width 0.1) (type default)) (layer "Edge.Cuts"))'
    )
    found = drawn(tmp_path, circle)
    assert [ln.split(":")[0] for ln in found["not_judged"]] == ["hole cutout @120.001,112"]
    found = drawn(tmp_path / "2", circle, at_120_112=ISOLATED)
    assert any("cutout @120.001,112: F.Cu: copper of GND" in ln for ln in found["failures"])
    assert not any("mounting.json" in ln for ln in found["failures"] + found["not_judged"])
    rect = "(gr_rect\n\t\t(start 100 100)\n\t\t(end 140 130)"
    whole = (BOARDS / "pass-holes" / "holes.kicad_pcb").read_text(encoding="utf-8")
    old = whole[whole.index(rect) : whole.index("\n\t)", whole.index(rect)) + 3]
    style = '(stroke (width 0.1) (type default)) (layer "Edge.Cuts"))'
    ends = ("118.4 130", "100 130", "100 100", "140 100", "140 130", "121.6 130", "121.6 124")
    lines = [f"(gr_line (start {a}) (end {b}) {style}" for a, b in zip(ends, ends[1:], strict=False)]
    lines += [f"(gr_line (start 118.4 124) (end 118.4 130) {style}"]
    bend = f"(gr_arc (start 121.6 124) (mid 120 122.4) (end 118.4 124) {style}"
    found = drawn(tmp_path / "3", bend, swap=[(old, "\n\t".join(lines))])
    [slot] = [h for h in found["holes"] if h["kind"] == "cutout"]
    assert slot["at"] == pytest.approx([120, 126.2], abs=0.01) and slot["mounting"]
    assert [ln for ln in found["not_judged"] if "a M3 screw passes it" in ln and "@120,126.2" in ln]


@needs_kicad
def test_a_pour_with_1_layer_left_unfilled_is_named_and_1_that_stays_empty_is_not(tmp_path):
    """The fill of In1.Cu is gone from the file: the next refill brings it back. A pour under a rule area as
    large as itself has no fill on that layer and never will."""
    whole = (BOARDS / "pass-holes" / "holes.kicad_pcb").read_text(encoding="utf-8")
    start = whole.index('\t\t(filled_polygon\n\t\t\t(layer "In1.Cu")')
    old = whole[start : whole.index("\n\t\t)\n", start) + 5]
    found = drawn(tmp_path, swap=[(old, "")])
    [line] = [ln for ln in found["not_judged"] if "is not filled" in ln]
    assert line.startswith("hole not judged: the pour of GND on In1.Cu is not filled")
    area = (
        '(zone (layers "In1.Cu") (uuid "0f4dd3b1-15a5-4b70-9d0c-0cf1f6f3a001") (name "none") '
        "(hatch edge 0.5) (keepout (tracks allowed) (vias allowed) (pads allowed) "
        "(copperpour not_allowed) (footprints allowed)) "
        "(polygon (pts (xy 99 99) (xy 141 99) (xy 141 131) (xy 99 131))))"
    )
    assert drawn(tmp_path / "2", area, swap=[(old, "")])["not_judged"] == []


@needs_libs
def test_a_design_says_which_holes_take_no_fastener():
    d = design()
    d.add("J1", "Connector_Generic:Conn_01x01", "x", holes_board.PIN, (50.8, 50.8), {}, pcb_at=(110, 110))
    d.no_fastener("J1", "the socket's pegs")
    d.no_fastener("@112.5,107.5", "a window")
    assert (
        d.mounting["J1"] == {"fastener": "none", "why": "the socket's pegs"} and "@112.5,107.5" in d.mounting
    )
    with pytest.raises(ValueError, match="no part of the design"):
        d.no_fastener("J9", "a peg")
    with pytest.raises(ValueError, match="says `why`"):
        d.no_fastener("J1", " ")


@needs_libs
def test_mounting_hole_refuses_a_hole_that_cannot_be_what_it_says():
    d = design()
    said = {**ISOLATED, "sch_at": (50.8, 50.8)}
    with pytest.raises(ValueError, match="a M4 screw, 4 mm, does not pass the 3.2 mm hole"):
        d.mounting_hole(
            "H1", (110, 110), **{**said, "fastener": "M4"}, footprint="MountingHole:MountingHole_3.2mm_M3"
        )
    with pytest.raises(ValueError, match="has no plated hole, and bond GND needs one"):
        d.mounting_hole(
            "H1", (110, 110), **{**said, "bond": "GND"}, footprint="Resistor_SMD:R_0603_1608Metric"
        )
    with pytest.raises(ValueError, match="mounting_hole H1: front is 'nut'"):
        d.mounting_hole("H1", (110, 110), **{**said, "front": "nut"})
    assert not d.parts and not d.mounting


@needs_libs
def test_a_design_that_places_a_mounting_hole_the_old_way_is_refused(tmp_path):
    (tmp_path / "design.py").write_text(
        "import uuid\nimport kicadgen\n\n\ndef build():\n"
        "    d = kicadgen.Design(name='t', namespace=uuid.UUID(int=5))\n"
        "    for k in (1, 2):\n"
        "        d.add(f'H{k}', 'Mechanical:MountingHole', 'M3', 'MountingHole:MountingHole_3.2mm_M3',\n"
        "              sch_at=(50.8 * k, 50.8), nets={}, pcb_at=(100 + 5 * k, 105))\n"
        "    return d\n",
        encoding="utf-8",
    )
    code, text = say("design", tmp_path / "design.py")
    assert code == 1
    assert re.search(
        r'^  file: H1, H2: placed with d\.add\(\).*write d\.mounting_hole\("H1", at=', text, re.M
    )
    assert [p.name for p in tmp_path.iterdir() if p.suffix.startswith(".kicad")] == []
    # An archived version is not edited: a repository's CI still compares it with its files.
    code, text = say("design", tmp_path / "design.py", "--check")
    assert code == 1 and "check: missing  t.kicad_pro" in text and "file: H1" not in text


@needs_libs
def test_a_mounting_json_edited_by_hand_beside_its_design_fails_the_check(tmp_path):
    shutil.copy(ROOT / "templates" / "project" / "design.py", tmp_path / "design.py")
    assert say("design", tmp_path / "design.py")[0] == 0
    assert say("design", tmp_path / "design.py", "--check")[0] == 0
    file = tmp_path / "mounting.json"
    file.write_text(file.read_text(encoding="utf-8").replace('"washer"', '"insulated"'), encoding="utf-8")
    code, text = say("design", tmp_path / "design.py", "--check")
    assert code == 1 and "mounting.json" in text and '"front": "insulated"' in text, text


def test_next_answers_each_line_of_the_check():
    for variant, line in FAULTS.items():
        do, read = guide.hint("drc", line)
        assert "Mounting holes" in read, variant
        assert "mounting_hole()" in do
    assert "it writes the entry" in guide.hint("drc", UNSAID)[0]
    assert all("d.no_fastener(" in guide.hint("drc", line)[0] for line in UNNAMED)
    why = "hole H1: front is insulated: say `why` in its entry, what keeps the screw's metal off the board"
    assert "`why`" in guide.hint("drc", why)[0]
    unfilled = "hole not judged: the pour of GND on In1.Cu is not filled, so its distance to a hole"
    assert "Fill the zones" in guide.hint("drc", unfilled)[0]
    assert "at the entry" in guide.hint("drc", "hole mounting.json H1: says no bond")[0]
