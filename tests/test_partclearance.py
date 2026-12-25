"""tools/partclearance.py: bodies over the edge, in each other, in a plug's way, and too high for the case.

The boards are tests/boards/clearance_board.py's: 40 x 30 mm, corner at (100, 100). The sums:

    USB4125   its footprint draws the board's edge 3.4 mm from its origin, where its body ends
    edge      121.6 + 3.4 = 125, the board ends at 130: 5 mm past the mouth, 0.45 + 0.2 = 0.65 allowed
    overhang  C1's body is 6.6 mm deep: 101.8 - 3.3 = 98.5, 1.5 mm over the edge at 100
    blocked   J2's body ends 2.58 mm from its origin at x 130; R1 is 0.825 mm deep at 134.7 +- 0.4125 mm
    plugs     2 plugs 12.85 mm wide, 11 mm apart: 1.85 mm on each other
"""

from __future__ import annotations

import json
import re
import shutil
import subprocess
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools"))
import access  # noqa: E402
import guide  # noqa: E402
import kicadgen  # noqa: E402
import legend  # noqa: E402
import partclearance as pc  # noqa: E402

BOARDS = ROOT / "tests" / "boards"
PASS = BOARDS / "pass-part-clearance"
FAILS = {
    "overhang": ("overhang: C1 ", "hangs 1.50 mm over the board's edge"),
    "edge": ("edge: J1 ", "the board goes 5.00 mm past its mouth"),
    "blocked": ("blocked: J2 ", "R1 (Resistor_SMD:R_0603_1608Metric)"),
    "plugs": ("plugs: J1 ", "their plugs overlap by 1.85 mm"),
    "bodies": ("bodies: L1 ", "and R1 (Resistor_SMD:R_0603_1608Metric)"),
    "leads": ("leads: J3 ", "the lead of pad 1 and 3 more"),
    "height": ("height: C1 ", "it is 7.70 mm high"),
    "stated": ("stated: ", "has no plug go into J1, and it is a USB Type-C receptacle"),
}
# The fixtures' documents: USB Type-C, figure 3-3; JST's eSH, page 1; JLCPCB's outline tolerance.


def project(folder: Path) -> SimpleNamespace:
    return SimpleNamespace(
        dir=folder,
        pcb=folder / "clearance.kicad_pcb",
        sch=folder / "clearance.kicad_sch",
        pro=folder / "clearance.kicad_pro",
    )


def gate(folder: Path, strict: bool = True) -> dict:
    return pc.gate(project(folder), None, strict)


def fixture(variant: str) -> Path:
    return PASS if variant == "pass" else BOARDS / f"fail-part-clearance-{variant}"


@pytest.fixture
def copy(tmp_path):
    """A fixture's copy, its board's text changed by `change`, judged with --strict. `statement` changes
    what the copy states under "part-clearance" (False: nothing), `reach` is what it states under
    "connector-access". `copy.folder` is the last copy."""

    def make(variant: str, change=lambda text: text, statement=None, pro=None, reach=None) -> dict:
        folder = tmp_path / variant
        shutil.rmtree(folder, ignore_errors=True)
        shutil.copytree(fixture(variant), folder, ignore=shutil.ignore_patterns("build", "__pycache__"))
        pcb = folder / "clearance.kicad_pcb"
        before = pcb.read_text(encoding="utf-8")
        pcb.write_text(change(before), encoding="utf-8")
        path = folder / "mechanical.json"
        data = json.loads(path.read_text(encoding="utf-8"))
        if statement is not None and statement(data["part-clearance"]) is False:
            del data["part-clearance"]
        if reach is not None:
            data["connector-access"] = reach
        path.write_text(json.dumps(data), encoding="utf-8")
        make.folder = folder
        if pro:
            file = folder / "clearance.kicad_pro"
            data = json.loads(file.read_text(encoding="utf-8"))
            pro(data["board"]["design_settings"])
            file.write_text(json.dumps(data), encoding="utf-8")
        return gate(folder)

    return make


def part(text: str, ref: str) -> str:
    """The text of 1 footprint of the board."""
    for block in re.findall(r"\n\t\(footprint .*?\n\t\)", text, re.S):
        if f'"Reference" "{ref}"' in block:
            return block
    raise AssertionError(f"no {ref}")


def rules(got: dict) -> list[str]:
    return [line.removeprefix("part-clearance ").split(": ")[0] for line in got["failures"]]


def test_the_pass_board_passes_strict():
    got = gate(PASS)
    assert got == {
        "red": False,
        "summary": "",
        "counts": "part-clearance: 0 fail, 0 not judged",
        "failures": [],
        "warnings": [],
    }


@pytest.mark.parametrize("variant", FAILS)
def test_each_fail_board_fails_on_its_1_rule(variant):
    got = gate(fixture(variant), strict=False)
    starts, says = FAILS[variant]
    assert got["red"] and set(rules(got)) == {variant}, got
    assert any(f.startswith(f"part-clearance {starts}") and says in f for f in got["failures"])
    assert got["warnings"] == []


def test_a_line_names_the_place_the_limit_and_its_document():
    line = gate(fixture("edge"))["failures"][0]
    assert (
        "J1 (Connector_USB:USB_C_Receptacle_GCT_USB4125-xx-x_6P_TopMnt_Horizontal) at (110.00, 121.60) mm"
        in line
    )
    assert "limit 0.65 mm" in line and "figure 3-3, page 54" in line and "https://www.usb.org/" in line
    assert "Move it 5.00 mm to the bottom" in line
    line = gate(fixture("blocked"))["failures"][0]
    assert "1.71 mm in front of the mouth, which opens to the right" in line
    assert "the plug is 2.0 mm long (JST, SH connector" in line


# ------------------------------------------------------------- ways round it


@pytest.mark.parametrize("variant", ["overhang", "edge", "blocked", "bodies", "leads", "height"])
def test_a_part_marked_dnp_or_left_out_of_the_bom_is_held_too(copy, variant):
    def mark(text):
        return re.sub(r"\(attr (\w+)", r"(attr \1 exclude_from_bom exclude_from_pos_files dnp", text)

    got = copy(variant, mark)
    assert set(rules(got)) == {variant}
    assert "marked DNP: its place is held for it" in got["failures"][0]


def test_another_reference_and_another_library_do_not_hide_a_receptacle(copy):
    def rename(text):
        return text.replace(
            "Connector_USB:USB_C_Receptacle_GCT_USB4125-xx-x_6P_TopMnt_Horizontal", "Mine:Part_7"
        ).replace('"J1"', '"U9"')

    got = copy("edge", rename)
    assert "edge" in rules(got), got
    assert "U9 (Mine:Part_7)" in "".join(got["failures"])


def test_a_receptacle_whose_edge_text_is_gone_is_held_by_its_body(copy):
    got = copy("edge", lambda text: text.replace('"PCB Edge"', '"x"'))
    assert rules(got) == ["edge"]


def test_a_receptacle_that_names_no_plug_is_asked_for_its_makers_figure(copy):
    """J1 with no drawn edge, no name and no description of a plug the rule file holds: no document says how
    far the board may reach under its plug, so `edge` has nothing to hold. Its mouth is still read, from its
    contacts, and connector-access asks for the maker's figure: with --strict the board fails."""

    def strip(text):
        text = text.replace('"PCB Edge"', '"x"').replace(
            "USB_C_Receptacle_GCT_USB4125-xx-x_6P_TopMnt_Horizontal", "Thing"
        )
        return re.sub(r'\((descr|tags) "USB[^"]*"\)', r'(\1 "")', text)

    got = copy("edge", strip)
    assert "edge" not in rules(got)
    (line,) = access.gate(project(copy.folder), None, True)["failures"]
    assert line.startswith("access not judged: USB port J1 (Connector_USB:Thing)")
    assert "faces the bottom edge (read from its contacts" in line
    assert "its mouth stands 5.00 mm behind" in line


def test_the_other_side_of_the_board_is_held_too(copy):
    def flip(text):
        block = part(text, "C1")
        return text.replace(block, block.replace('"F.', '"B.'))

    assert rules(copy("overhang", flip))[0] == "overhang"
    got = copy("height", flip)  # 7.7 mm under a board with 3 mm free
    assert any("space under the board is 3.0 mm" in f for f in got["failures"])


def test_a_part_with_no_body_drawn_is_held_by_its_courtyard(copy):
    def strip(text):
        block = part(text, "C1")
        return text.replace(block, block.replace('(layer "F.Fab")', '(layer "Dwgs.User")'))

    got = copy("overhang", strip)
    assert rules(got) == ["overhang"] and "its courtyard (it draws no body)" in got["failures"][0]


def test_a_part_off_the_board_fails(copy):
    got = copy("pass", lambda text: text.replace("(at 123 108 90)", "(at 160 108 90)", 1))
    assert rules(got) == ["off-board"] and "R1 " in got["failures"][0]


def test_a_part_turned_45_degrees_is_measured_as_turned(copy):
    got = copy("pass", lambda text: text.replace("(at 113 110)", "(at 113 104 45)", 1))
    assert rules(got) == ["overhang"], (
        got
    )  # half its diagonal is over 4 mm; upright at y 104 it is on the board
    assert copy("pass", lambda text: text.replace("(at 113 110)", "(at 113 104)", 1))["failures"] == []


def test_the_courtyard_check_turned_off_fails(copy):
    def off(settings):
        settings.setdefault("rule_severities", {})["courtyards_overlap"] = "ignore"

    got = copy("pass", pro=off)
    assert rules(got) == ["bodies"] and "sets courtyards_overlap to ignore" in got["failures"][0]
    got = copy("pass", pro=lambda s: s.update(drc_exclusions=["courtyards_overlap|1|2|a|b"]))
    assert "excludes 1 courtyards_overlap line" in got["failures"][0]


# ------------------------------------------------------------- mechanical.json


def test_a_mounted_board_that_states_no_enclosure_is_not_judged(copy):
    got = copy("pass", statement=lambda said: said.pop("enclosure") and None)
    assert got["red"] and got["failures"][0].startswith(
        "part-clearance not judged: height: the board has a mounting"
    )
    assert "has a mounting hole (H" in got["failures"][0]
    got = copy("pass", statement=lambda said: False)
    assert len(got["failures"]) == 1


def test_a_part_with_no_height_is_not_judged_under_an_enclosure(copy):
    got = copy("pass", statement=lambda s: s["heights"].pop("Capacitor_SMD:CP_Elec_6.3x7.7") and None)
    assert got["failures"][0].startswith("part-clearance not judged: height: C1: no height of Capacitor_SMD:")


def test_leads_through_a_board_that_lies_flat_fail(copy):
    got = copy("pass", statement=lambda said: said["enclosure"].update(below_mm=0))
    assert set(rules(got)) == {"height"}
    assert {f.split()[2] for f in got["failures"]} == {"J1", "J3"}


def test_an_overhang_is_held_to_what_the_project_states(copy):
    row = {"mm": 1.5, "source": "the maker's drawing"}
    assert copy("overhang", statement=lambda s: s.update(overhang={"C1": row}))["failures"] == []
    got = copy("overhang", statement=lambda s: s.update(overhang={"C1": dict(row, mm=6.0)}))
    assert rules(got) == ["stated"] and "it hangs 1.50 mm" in got["failures"][0]
    got = copy("pass", statement=lambda s: s.update(overhang={"C1": row}))
    assert rules(got) == ["stated"] and "it hangs 0.00 mm" in got["failures"][0]


@pytest.mark.parametrize("faces", ["up", "left"])
def test_a_mating_side_the_footprint_contradicts_does_not_move_the_mouth(copy, faces):
    """The side a plug comes from is stated under "connector-access", 1 time for both checks. J1's footprint
    draws the board's edge at its bottom: connector-access fails the statement, and this check judges the
    drawing, so the board 5 mm past the mouth still fails."""
    got = copy("edge", reach={"faces": {"J1": {"faces": faces, "document": "x"}}})
    assert rules(got) == ["edge"]
    said = access.gate(project(copy.folder), None, True)
    assert [line.split(":")[0] for line in said["failures"]] == ["access stated"]


def test_a_connector_said_to_have_no_plug_while_its_footprint_draws_one_fails(copy):
    got = copy("edge", statement=lambda s: s.update(mates={"J1": {"none": "x"}}))
    assert got["red"] and any("has no plug go into J1, and it is a USB Type-C" in f for f in got["failures"])


def test_the_stated_plug_length_decides(copy):
    """J2 as a connector of no family the rule file holds: R1 stands 1.71 mm in front of it."""

    def said(length):
        rows = {"J2": {"length_mm": length, "source": "x"}} if length else {}
        return copy(
            "blocked",
            lambda text: text.replace("JST_SH_SM04B", "Mine"),
            lambda s: s.update(mates=rows),
        )

    blocked = [f for f in said(None)["failures"] if "blocked" in f]
    assert blocked[0].startswith("part-clearance not judged: blocked: J2")
    assert "nothing says how long J2's plug is" in blocked[0]
    assert "blocked" in rules(said(1.8)) and not any("blocked" in f for f in said(1.6)["failures"])


def test_a_flex_or_a_modules_socket_has_no_plug_that_slides_in(copy):
    """J2 named a flat-flex connector, R1 still 1.71 mm before it: a flex folds over the board, so nothing
    is in its way and nothing asks how long its plug is. An M.2 module lies over the board to its standoff
    in the same way (examples/threadripper-matx/v0.3, J8 and J9)."""
    got = copy(
        "blocked", lambda text: text.replace("Connector_JST:JST_SH_SM04B", "Connector_FFC-FPC:FFC_SM04B")
    )
    assert not any("blocked" in line for line in got["failures"]), got["failures"]


AUDIO_JACK = kicadgen.FOOTPRINT_DIR / "Connector_Audio.pretty" / "Jack_3.5mm_PJ320D_Horizontal.kicad_mod"


@pytest.mark.skipif(not AUDIO_JACK.is_file(), reason="KiCad's library Connector_Audio is not installed")
def test_a_users_connector_whose_side_nothing_says_is_asked_1_time_and_not_failed_over_the_edge():
    """An audio jack's contacts run along its barrel, so they do not say where its mouth is, and its barrel
    passes the board's edge by design (examples/anc-speaker/v0.1, J2). connector-access asks for the side;
    this check asks nothing and fails nothing until it is known."""
    node = kicadgen.parse(AUDIO_JACK.read_text(encoding="utf-8"))
    node[1] = kicadgen.Q("Connector_Audio:Jack_3.5mm_PJ320D_Horizontal")
    node.append(["at", "5", "15"])
    edge = kicadgen.parse('(gr_rect (start 0 0) (end 40 30) (layer "Edge.Cuts"))')
    root = [kicadgen.Q("kicad_pcb"), edge, node]
    over = [p for p in pc.read_items(root)[0].body if p[0] < -0.2]
    assert over  # its body is more than the tolerance over the left edge
    assert pc.judge(root, pc.read_pack(), {}) == []
    asked, _ = access.judge(root, access.Stated(), access.read_rules())
    assert [f.status for f in asked] == ["not judged"] and "audio jack" in asked[0].line
    # Stated, its barrel is over the edge its plug comes from, and that is no overhang.
    said = access.Stated(faces={"REF**": {"faces": "left", "document": "the drawing"}})
    assert pc.judge(root, pc.read_pack(), {}, None, said) == []


def test_a_stated_plug_shorter_than_its_makers_drawing_fails(copy):
    row = {"length_mm": 1.5, "source": "x"}
    got = copy("blocked", statement=lambda s: s.update(mates={"J2": row}))
    assert sorted(rules(got)) == ["blocked", "stated"] and "a JST SH plug's is 2.0" in "".join(
        got["failures"]
    )


@pytest.mark.parametrize(
    ("change", "says"),
    [
        ({"enclosure": {"above_mm": 9.0}}, "enclosure: no below_mm"),
        ({"enclosure": {"none": ""}}, "enclosure: none is empty"),
        ({"enclosure": {"above_mm": -1, "below_mm": 3, "source": "x"}}, "above_mm is -1"),
        ({"mates": {"J1": {"to": "bottom", "source": "x"}}}, "'to' is not 1 of"),
        ({"mates": {"J1": {"source": "x"}}}, "mates J1: it gives no size"),
        ({"overhang": {"C1": {"mm": 1.0}}}, "overhang C1: no source"),
        ({"overhang": {"C9": {"mm": 1.0, "source": "x"}}}, "the board has no C9"),
        ({"accept": {}}, "'accept' is not 1 of"),
    ],
)
def test_a_statement_that_cannot_be_taken_fails(copy, change, says):
    got = copy("pass", statement=lambda said: said.update(change))
    assert any(f.startswith("part-clearance stated: ") and says in f for f in got["failures"]), got


def test_a_height_under_the_parts_own_3d_body_fails(tmp_path, copy):
    body = tmp_path / "tall.wrl"
    body.write_text(
        "#VRML V2.0 utf8\nShape { geometry IndexedFaceSet { coord Coordinate { point [ 0 0 0, 1 0 4 ] } } }\n"
    )

    def attach(text):
        block = part(text, "R1")
        model = f'\n\t\t(model "{body}" (offset (xyz 0 0 0)) (scale (xyz 1 1 1)) (rotate (xyz 0 0 0)))\n\t)'
        return text.replace(
            block, re.sub(r"\n\t\t\(model .*?\n\t\t\)(?=\n)", "", block, flags=re.S)[:-3] + model
        )

    got = copy("pass", attach)  # 4 units of 0.1 inch, KiCad's VRML scale: 10.16 mm
    assert "stated" in rules(got) and "its own 3D body is 10.16 mm high" in "".join(got["failures"])
    assert "height" in rules(got)


# ------------------------------------------------------------- reading


def footprint(lib: str, name: str) -> pc.Item:
    path = kicadgen.FOOTPRINT_DIR / f"{lib}.pretty" / f"{name}.kicad_mod"
    if not path.is_file():
        pytest.skip(f"KiCad's library {lib} is not installed")
    node = kicadgen.parse(path.read_text(encoding="utf-8"))
    node[1] = kicadgen.Q(f"{lib}:{name}")
    node.append(["at", "0", "0"])
    return pc.read_items([kicadgen.Q("kicad_pcb"), node])[0]


@pytest.mark.parametrize(
    ("lib", "name", "way"),
    [
        ("Connector_JST", "JST_PH_S3B-PH-SM4-TB_1x03-1MP_P2.00mm_Horizontal", "bottom"),
        ("Connector_PinHeader_2.54mm", "PinHeader_1x04_P2.54mm_Horizontal", "right"),
        ("Connector_PinSocket_2.54mm", "PinSocket_1x04_P2.54mm_Horizontal", "left"),
        ("Connector_Audio", "Jack_3.5mm_PJ320D_Horizontal", None),  # its pads run along its length
    ],
)
def test_the_mouth_is_read_as_connector_access_reads_it(lib, name, way):
    """1 reading for both checks: tools/access.py's, from the contacts where nothing is drawn or stated."""
    assert mating_side(footprint(lib, name)) == way


def mating_side(item: pc.Item) -> str | None:
    """The side a footprint's plug comes from, as the board's edges are named, or up."""
    rules_ = access.read_rules()
    item.seen = access.read_item(item.node)
    item.use = access.connector(item.seen, rules_)
    face = pc.facing(item, access.Stated(), rules_)
    return face.way if face.way in (None, access.UP) else access.word(item.seen.turned(face.way))


def test_a_thermal_via_is_no_lead():
    assert footprint("RF_Module", "ESP32-WROOM-32E").leads == []
    assert len(footprint("Connector_PinHeader_2.54mm", "PinHeader_1x04_P2.54mm_Vertical").leads) == 4


def test_the_drawn_edge_is_the_long_line_not_the_arrow():
    edge = pc.drawn_edge(footprint("Connector_DIN", "DIN41612_C_3x32_Male_Horizontal_THT"))
    assert edge is not None and edge[:2] == ("top", -5.3)


def test_a_cutout_is_not_the_boards_edge():
    square = lambda x, y, s: [["gr_rect", ["start", str(x), str(y)], ["end", str(x + s), str(y + s)],  # noqa: E731
                               ["layer", "Edge.Cuts"]]]  # fmt: skip
    edges = pc.outline(["kicad_pcb", *square(0, 0, 20), *square(5, 5, 4)])
    assert legend.inside(legend.Board(edges=edges), (7, 7)) and len(edges) == 4


def test_shared_is_the_least_shift_that_parts_2_shapes():
    box = lambda x, y, w, h: [(x, y), (x + w, y), (x + w, y + h), (x, y + h)]  # noqa: E731
    assert pc.shared(box(0, 0, 10, 10), box(9, 2, 5, 5)) == pytest.approx(1)
    assert pc.shared(box(0, 0, 10, 10), box(10, 0, 5, 5)) == 0
    assert pc.shared(box(0, 0, 10, 10), box(4, 4, 1, 1)) == pytest.approx(5)


# ------------------------------------------------------------- the gate and the next step


def test_next_answers_each_rule_and_the_drc_gate_reads_the_statement():
    for rule in ("off-board", *FAILS):
        line = f"drc: part-clearance {rule}: x"
        do = next(do for pattern, do, _ in guide.HINTS if re.search(pattern, line))
        assert "mechanical.json" in do or "part" in do, (rule, do)
    text = (ROOT / "tools" / "quickloop.py").read_text(encoding="utf-8")
    assert "+ mechfile.files(folder)" in text  # `check` judges the DRC again when the statement changes


def test_every_number_of_the_rule_file_names_a_document_of_the_index():
    pack = pc.read_pack()
    index = json.loads((ROOT / "rules/references/index.json").read_text(encoding="utf-8"))
    held = {d["id"]: d for d in index["documents"]}
    assert "rules/part-clearance.json" in index["rules"]
    for row in [pack["outline_tolerance_mm"], *pack["plugs"]]:
        assert row["where"] and pack["documents"][row["document"]]["url"] == held[row["document"]]["url"]


@pytest.mark.engine
@pytest.mark.skipif(shutil.which("kicad-cli") is None, reason="kicad-cli is not installed")
def test_kicads_own_drc_passes_the_board_and_the_gate_fails_it(tmp_path):
    """KiCad has nothing to say about any of the fail boards; 1 goes through the gate, and the pass board.
    With --strict the pass board fails on 1 line of another check: no drawing holds C1, J1 and J2 to their
    footprints (footprint-drawing), which is a warning without it."""

    def drc(name: str, *more: str) -> subprocess.CompletedProcess:
        asked = ["drc", BOARDS / name, "--out", tmp_path / "-".join((name, *more)), *more]
        return subprocess.run(
            [sys.executable, ROOT / "tools/workcenter", *asked], capture_output=True, text=True, check=False
        )

    for name, code in (("pass-part-clearance", 0), ("fail-part-clearance-bodies", 1)):
        run = drc(name)
        assert run.returncode == code, run.stdout + run.stderr
        assert "0 errors, 0 warnings (0 unconnected, 0 parity)" in run.stdout
        assert ("part-clearance bodies: L1" in run.stdout) == bool(code)
        assert ("part-clearance" in run.stdout) == bool(code)
    strict = drc("pass-part-clearance", "--strict")
    named = [line.strip() for line in strict.stdout.splitlines() if line.strip().startswith("- ")]
    assert strict.returncode == 1 and len(named) == 1, strict.stdout
    assert named[0].startswith("- footprint-drawing: not judged: C1, J1, J2: no part number")


def test_a_fixture_with_a_vertical_receptacle_says_nothing():
    """GCT's USB4115 of the USB-C block: the library's description says `VERT RCPT`, a plug from above."""
    item = footprint("Connector_USB", "USB_C_Receptacle_GCT_USB4115-03-C")
    assert mating_side(item) == access.UP
