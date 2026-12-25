"""Each connector, card slot, button and light where its user can reach it (tools/access.py).

The boards of tests/boards/access_board.py hold 1 fault each, and KiCad finds 0 errors on them. The small
boards written here are 40 x 30 mm, from (0, 0) to (40, 30). Their connector CON is a body 10 mm wide and
8 mm deep, y -2 to 6 in its own frame, with 2 contacts 1 x 1 mm at y = -1: its body reaches 7 mm past
them on one side and 1 mm on the other, so its mouth is its bottom side, 6 mm from its origin.
"""

from __future__ import annotations

import json
import re
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

sys.dont_write_bytecode = True  # no __pycache__ beside access_board.py: a test lists the folders there
ROOT = Path(__file__).resolve().parents[1]
BOARDS = ROOT / "tests" / "boards"
CLI = ROOT / "tools" / "workcenter"
sys.path[:0] = [str(ROOT / "tools"), str(BOARDS)]

import access  # noqa: E402
import access_board  # noqa: E402
import guide  # noqa: E402
import kicadgen  # noqa: E402

CITES = {
    "gct-usb4085": "sheet 2 of 3: the board ends 2.51 mm behind the mouth",
    "usb-typec-r2.5": "section 3.10.3, page 146",
}
RULES = access.read_rules()
LIBRARY = kicadgen.FOOTPRINT_DIR
engine = pytest.mark.skipif(shutil.which("kicad-cli") is None, reason="kicad-cli is not installed")


def rect(x1, y1, x2, y2, layer="F.Fab", kind="fp") -> str:
    return f'({kind}_rect (start {x1} {y1}) (end {x2} {y2}) (layer "{layer}"))'


def part(
    ref, at, name="lib:CON", descr="a header", side="F", extra="", body=(-5, -2, 5, 6), contacts=-1
) -> str:
    x, y, rot = at
    b1, b2, c = (body[1], body[3], contacts) if side == "F" else (-body[3], -body[1], -contacts)
    pads = "".join(
        f'(pad "{n}" smd rect (at {px} {c} {rot}) (size 1 1) (layers "{side}.Cu" "{side}.Paste"))'
        for n, px in ((1, -1), (2, 1))
    )
    return (
        f'(footprint "{name}" (layer "{side}.Cu") (at {x} {y} {rot}) (descr "{descr}") '
        f'(property "Reference" "{ref}" (at 0 0) (layer "{side}.SilkS")) '
        f"{rect(body[0], b1, body[2], b2, f'{side}.Fab')} {pads} {extra})"
    )


def judge(*parts: str, cut: str = "", outline: bool = True, symbols=None, **stated) -> list[str]:
    edge = rect(0, 0, 40, 30, "Edge.Cuts", "gr") if outline else ""
    root = kicadgen.parse(f"(kicad_pcb {edge} {cut} {' '.join(parts)})")
    found, _ = access.judge(root, access.Stated(**stated), RULES, symbols)
    return [f.line for f in found]


def rules_of(lines: list[str]) -> list[str]:
    return [re.match(r"access (not judged|\S+):", line)[1] for line in lines]


# ---------------------------------------------------------------- the fixtures

FAULT = {
    "inward": ("inward: USB port J1", "27.39 mm of board in front of its mouth and 22.61 mm behind it"),
    "buried": ("buried: USB port J1", "the board reaches 1.49 mm past its mouth"),
    "blocked": ("blocked: terminal block J2", "R1 (R_0603_1608Metric) stands in the way"),
    "edge": ("edge: J2: at the bottom edge", 'add "bottom" to "user_edges"'),
    "side": ("side: SW1: on the back", "gives the user the front only"),
    "covered": ("covered: light D1", "the body of BT1 (Battery:Battery_CR1225) stands over it"),
    "mating": (
        "access.json: USB port J1",
        "says it faces left and its footprint draws the board's edge at its",
    ),
    "unsaid": ("not judged: terminal block J2", '"faces": {"TerminalBlock_Phoenix:'),
}


def fixture(variant: str) -> tuple[list[access.Finding], int]:
    folder = access_board.folder(variant)
    return access.judge(
        access.legend.read_file(folder / "access.kicad_pcb"),
        access.read_stated(folder),
        RULES,
        access.read_symbols(folder),
    )


def test_the_pass_board_holds_every_rule():
    assert fixture("pass") == ([], 4)


@pytest.mark.parametrize("variant", FAULT)
def test_each_fault_is_1_line_that_names_it(variant):
    found, count = fixture(variant)
    assert count == 4 and len(found) == 1
    assert found[0].line.startswith(f"access {FAULT[variant][0]}") and FAULT[variant][1] in found[0].line
    assert (found[0].status == "fail") == (variant != "unsaid")


def test_the_buried_figure_is_the_drawings():
    """GCT's drawing ends the board at the footprint's y = 6.1 and the mouth stands at y = 8.61. J1 of the
    fixture has its origin at x = 139.9 and the board ends at 150: 150 - 139.9 - 8.61 = 1.49 mm past the
    mouth, and 8.61 - 6.1 = 2.51 mm behind it is the drawn edge."""
    (found,), _ = fixture("buried")
    assert (
        "past its mouth, and its footprint, the maker's layout, ends the board 2.51 mm behind" in found.line
    )


@pytest.mark.parametrize("variant", access_board.VARIANTS)
def test_each_fixture_is_the_board_its_design_file_writes(variant):
    """The router's tracks aside: the parts, their places and access.json are the design's."""
    folder, design = access_board.folder(variant), access_board.build(variant)
    kept = (folder / "access.kicad_pcb").read_text(encoding="utf-8")
    assert kicadgen.board_parts(kept) == kicadgen.board_parts(design.board())
    assert (folder / "access.kicad_sch").read_text(encoding="utf-8") == design.schematic()
    said = folder / "access.json"
    assert (json.loads(said.read_text(encoding="utf-8")) if said.is_file() else None) == access_board.says(
        variant
    )


# ---------------------------------------------------------------- the mating side


@pytest.mark.skipif(not LIBRARY.is_dir(), reason="KiCad's footprint libraries are not installed")
def test_the_contacts_agree_with_every_edge_kicads_library_draws():
    """The rule that reads the mouth from the contacts, against each footprint that draws the board's edge:
    where it decides, it decides the drawn side. That is its whole evidence, so 1 against it fails."""
    decided, against = 0, []
    for lib in sorted(LIBRARY.glob("Connector*.pretty")):
        if lib.stem == "Connector_PCBEdge":  # the board's own fingers: no part stands there
            continue
        for path in sorted(lib.glob("*.kicad_mod")):
            text = path.read_text(encoding="utf-8")
            if not re.search(r'fp_text user "[^"]*edge', text, re.IGNORECASE):
                continue
            item = access.read_item([*kicadgen.parse(text), ["at", "0", "0"]])
            edge, (way, decides) = access.drawn_edge(item, RULES), access.leaning(item, RULES["mount_pads"])
            if edge and decides:
                decided += 1
                against += [path.stem] if edge[0] != way else []
    assert against == [] and decided >= 75  # 82 of 98 with KiCad 10.0.8


def test_the_mouth_is_read_from_the_contacts():
    """At rotation 0 the mouth is at y + 6. Placed at y = 24 it stands on the bottom edge."""
    assert judge(part("J1", (20, 24, 0))) == []
    # Turned by 180 degrees at the same place it looks up the board: 24 - 6 = 18 mm before it, 12 behind.
    (line,) = judge(part("J1", (20, 24, 180)))
    assert (
        "faces the top edge" in line
        and "with 18.00 mm of board in front of its mouth and 12.00 mm behind" in line
    )


def test_a_part_on_the_back_is_mirrored():
    """On the back KiCad writes the footprint with its y turned over: the same mouth looks to the top edge."""
    assert judge(part("J1", (20, 6, 0), side="B")) == []
    (line,) = judge(part("J1", (20, 24, 0), side="B"))
    assert "faces the top edge" in line and "B.Cu" in line
    # The drawing's words are the library's: its bottom side is its mouth on either face.
    square = {"body": (-4, -4, 4, 4), "contacts": 0, "side": "B"}
    said = {"faces": {"J1": {"faces": "bottom", "document": "d"}}}
    assert judge(part("J1", (20, 4, 0), **square), **said) == []
    assert rules_of(judge(part("J1", (20, 26, 0), **square), **said)) == ["not judged"]


def test_a_body_that_does_not_lean_is_asked_for_and_never_guessed():
    """8 x 8 mm round its contacts: no side is its mouth until access.json says so, by the reference or, 1
    row for all, by the footprint."""
    square = {"body": (-4, -4, 4, 4), "contacts": 0}
    two = [part("J2", (20, 20, 0), **square), part("J10", (30, 20, 0), **square)]
    (line,) = judge(*two)
    assert line.startswith(
        "access not judged: connector J2, J10 (lib:CON): its footprint does not say which side"
    )
    assert judge(*two, faces={"lib:CON": {"faces": "bottom", "document": "drawing 1"}}) == []
    assert rules_of(judge(*two, faces={"J2": {"faces": "up", "document": "drawing 1"}})) == ["not judged"]


def test_a_body_that_leans_2_ways_is_asked_for():
    """An audio jack's contacts stand along 1 side of its barrel: the body leans to the bottom, by 7 - 1 = 6
    mm, and to the right, by 7 - 3 = 4 mm, each more than the 1 mm of a contact."""
    (line,) = judge(part("J1", (20, 24, 0), body=(-4, -2, 8, 6)))
    assert line.startswith("access not judged: ") and "does not lean clearly" in line


def test_a_wrong_side_is_named_as_the_library_draws_it():
    """On the back the file holds the footprint turned over: its edge drawn at y = -4 is its bottom."""
    back = DRAWN.replace("3.5", "-3.5").replace(" 4)", " -4)")
    said = {"faces": {"J1": {"faces": "left", "document": "d"}}}
    (line,) = judge(part("J1", (20, 6, 0), side="B", extra=back, **USB), **said)
    assert "draws the board's edge at its bottom" in line


def test_a_card_slot_and_a_terminal_block_are_not_read_from_their_contacts():
    """The same leaning body, named a card slot or a terminal block: its contacts say nothing of its mouth."""
    for name in ("lib:microSD_X1", "lib:TerminalBlock_X"):
        (line,) = judge(part("J1", (20, 24, 0), name=name))
        assert line.startswith("access not judged: ") and "does not say which side" in line


def test_a_name_that_says_both_is_not_judged():
    (line,) = judge(part("J1", (20, 24, 0), name="lib:CON_Vertical", descr="right-angle"))
    assert "call it upright and right-angle both" in line


# ---------------------------------------------------------------- the rules

USB = {"name": "lib:USB_C_X"}
DRAWN = '(fp_text user "PCB Edge" (at 0 3.5) (layer "Dwgs.User")) '
DRAWN += '(fp_line (start -5 4) (end 5 4) (layer "Dwgs.User"))'


def test_a_port_reaches_its_edge():
    """The body is 8 mm deep. With its mouth 1 mm behind the edge and no drawn edge, nothing says it may:
    not judged, until the maker's figure is stated. 9 mm behind it, it is buried, whatever is stated."""
    assert judge(part("J1", (20, 25, 0), **USB)) == []
    assert rules_of(judge(part("J1", (20, 23, 0), **USB))) == ["not judged"]
    said = {"setback": {"J1": {"mm": 1.0, "document": "d"}}}
    assert judge(part("J1", (20, 23, 0), **USB), **said) == []
    (line,) = judge(part("J1", (20, 22.9, 0), **USB), **said)
    assert (
        line.startswith("access buried: ")
        and "the board reaches 0.10 mm past the 1 mm access.json states" in line
    )
    (line,) = judge(part("J1", (20, 15, 0), **USB), setback={"J1": {"mm": 30.0, "document": "d"}})
    assert (
        line.startswith("access buried: ")
        and "9.00 mm behind it, further than its own body is deep (8.00 mm)" in line
    )


def test_a_drawn_edge_is_the_limit():
    """The drawn edge is at y = 4 and the mouth at y = 6. Board up to the mouth is held, 0.5 mm past it is
    not. An edge-mount part's board ends at the line itself."""
    assert judge(part("J1", (20, 24, 0), extra=DRAWN, **USB)) == []
    assert rules_of(judge(part("J1", (20, 23.5, 0), extra=DRAWN, **USB))) == ["buried"]
    (line,) = judge(part("J1", (20, 24, 0), extra=DRAWN, name="lib:SMA_EdgeMount"))
    assert (
        line.startswith("access buried: coaxial port") and "reaches 2.00 mm past the board edge its" in line
    )
    assert judge(part("J1", (20, 26, 0), extra=DRAWN, name="lib:SMA_EdgeMount")) == []


def test_a_stated_setback_does_not_stand_over_a_drawn_edge():
    """5 mm stated for a part whose footprint draws its edge: the drawing is the maker's figure."""
    said = {"setback": {"J1": {"mm": 5.0, "document": "d"}}}
    (line,) = judge(part("J1", (20, 20, 0), extra=DRAWN, **USB), **said)
    assert line.startswith("access access.json: ") and "take the setback out" in line


def test_a_drawn_edge_decides_against_the_contacts():
    """A body that leans to the bottom and an edge drawn over its top: the drawing is the maker's."""
    top = DRAWN.replace("3.5", "-3.5").replace(" 4)", " -4)")
    (line,) = judge(part("J1", (20, 24, 0), extra=top, **USB))
    assert "faces the top edge (read from the board edge its footprint draws)" in line


def test_a_cable_with_room_for_its_plug_is_a_question():
    """J1 looks up the board from y = 24 - 6 = 18. A part 8 mm before the mouth leaves the plug the 8 mm its
    header is deep: who uses it is asked. 7.9 mm before it, no plug goes in: a fault. A port is a fault
    either way."""
    stop = {"body": (-1, -1, 1, 1), "contacts": 0, "name": "lib:R", "descr": "a resistor"}
    asked = judge(part("J1", (20, 24, 180)), part("R1", (20, 9, 0), **stop))
    assert rules_of(asked) == ["not judged"] and "R1 (R) stands in the way, the nearest 8.00 mm" in asked[0]
    assert rules_of(judge(part("J1", (20, 24, 180)), part("R1", (20, 9.1, 0), **stop))) == ["blocked"]
    assert rules_of(judge(part("J1", (20, 24, 180), **USB), part("R1", (20, 9, 0), **stop))) == ["blocked"]
    # The back's parts, a part beside the strip and bare copper are in no plug's way.
    bare = part("TP1", (20, 9.1, 0)).replace(' "F.Paste"', "").replace('"F.Fab"', '"F.CrtYd"')
    for free in (part("R1", (20, 9, 0), side="B", **stop), part("R1", (26.1, 9, 0), **stop), bare):
        assert "faces into the board" in judge(part("J1", (20, 24, 180)), free)[0]


def test_an_opening_is_not_taken_for_the_edge():
    """A cutout from y = 20 to 24, and 6 mm of board after it: J1's mouth stands at it, at y = 20."""
    hole = rect(10, 20, 30, 24, "Edge.Cuts", "gr")
    (line,) = judge(part("J1", (20, 14, 0)), cut=hole)
    assert line.startswith("access not judged: ") and "board begins again past it" in line
    assert judge(part("J1", (20, 14, 0)), cut=hole, openings={"J1": "a flat plug from below"}) == []


def test_a_board_with_no_outline_is_not_judged():
    (line,) = judge(part("J1", (20, 24, 0)), outline=False)
    assert line.startswith("access not judged: ") and "no outline" in line


def test_2_edges_and_2_sides_are_stated_once():
    """A port at the bottom and 1 at the right; a button on each face."""
    ports = [part("J1", (20, 24, 0), **USB), part("J2", (34, 10, 90), **USB)]
    (line,) = judge(*ports)
    assert line.startswith("access not judged: the user's parts face 2 edges (bottom: J1; right: J2)")
    assert judge(*ports, user_edges={"bottom": "a", "right": "b"}) == []
    assert rules_of(judge(*ports, user_edges={"bottom": "a"})) == ["edge"]
    keys = [part("SW1", (10, 10, 0)), part("SW2", (10, 10, 0), side="B")]
    (line,) = judge(*keys)
    assert line.startswith("access not judged: buttons") and "(back: SW2; front: SW1)" in line
    assert judge(*keys, user_side={"front": "a", "back": "b"}) == []
    assert judge(*keys, user_side={"front": "a"}, inside={"SW2": "a service key"}) == []


# ---------------------------------------------------------------- the ways round it


def test_a_part_under_another_name_is_still_found():
    """A USB receptacle as U9 of a library `x`: its description says what it is; without one, its symbol in
    the schematic does, and its pins' names in a board KiCad updated from the schematic."""
    bad = (20, 24, 180)
    assert judge(part("U9", bad, name="x:A1", descr="")) == []
    assert rules_of(judge(part("U9", bad, name="x:A1", descr="USB Type C Receptacle"))) == ["inward"]
    assert rules_of(judge(part("U9", bad, name="x:A1", descr=""), symbols={"U9": "Connector:USB_C"})) == [
        "inward"
    ]
    pins = part("U9", bad, name="x:A1", descr="").replace("(size 1 1)", '(size 1 1) (pinfunction "SHIELD")')
    assert rules_of(judge(pins)) == ["not judged"]


def test_a_part_left_out_of_the_bom_or_not_fitted_is_judged():
    for attr in ("(attr smd exclude_from_bom exclude_from_pos_files)", "(attr smd dnp)"):
        assert rules_of(judge(part("J1", (20, 24, 180), extra=attr, **USB))) == ["inward"]


def test_a_body_drawn_on_no_layer_kicad_names_is_not_judged():
    lost = part("J1", (20, 24, 180), **USB).replace('"F.Fab"', '"User.1"')
    assert rules_of(judge(lost)) == ["not judged"]


def test_a_link_in_the_description_names_no_kind():
    """`104031_sd.pdf` is a file's name, not a card slot."""
    (line,) = judge(part("J1", (20, 24, 180), descr="header (https://maker.example/usb/104031_sd.pdf)"))
    assert "connector J1" in line


def test_a_chips_package_takes_no_plug():
    """pass-legend-dense draws its SOIC-8 with a connector's symbol."""
    chip = part("U1", (20, 24, 180), name="Package_SO:SOIC-8", descr="SOIC")
    assert judge(chip, symbols={"U1": "Connector_Generic:Conn_01x08"}) == []


def test_a_crystal_and_a_flat_flex_are_no_users_parts():
    assert judge(part("X1", (20, 24, 180), name="Crystal:X", descr="Crystal")) == []
    assert judge(part("J1", (20, 24, 180), name="Connector_FFC-FPC:FH12", descr="FFC connector")) == []


SAID = [
    ({"inside": {"J1": ""}}, "access.json: inside.J1 gives no reason"),
    ({"inside": ["J1"]}, "`inside` is not an object"),
    ({"insides": {}}, "`insides` is no key of it"),
    ({"user_edges": {"east": "x"}}, "user_edges.east is no edge"),
    ({"user_side": {"up": "x"}}, "user_side.up is no side"),
    ({"faces": {"J1": {"faces": "left"}}}, "faces.J1.document gives no reason"),
    ({"faces": {"J1": {"faces": "in", "document": "d"}}}, "faces.J1.faces is 'in'"),
    ({"setback": {"J1": {"mm": True, "document": "d"}}}, "setback.J1.mm is True"),
    ({"setback": {"J1": {"mm": 1, "document": "d", "by": 1}}}, "setback.J1: `by` is no key"),
]


@pytest.mark.parametrize(("data", "words"), SAID)
def test_access_json_is_refused_where_it_says_nothing(tmp_path, data, words):
    (tmp_path / "access.json").write_text(json.dumps(data), encoding="utf-8")
    with pytest.raises(access.Refusal, match=re.escape(words)):
        access.read_stated(tmp_path)


def test_a_statement_for_a_part_that_is_gone_fails():
    (line,) = judge(part("J1", (20, 24, 0)), inside={"J7": "why"})
    assert line.startswith("access access.json: access.json names J7 under `inside`, and the board has no J7")


def test_a_connector_board_rules_json_keeps_inside_is_not_asked_for_again(tmp_path):
    (tmp_path / "board-rules.json").write_text('{"inside": ["J1"]}', encoding="utf-8")
    assert set(access.read_stated(tmp_path).inside) == {"J1"}


# ---------------------------------------------------------------- the gate


class Project:
    def __init__(self, folder: Path):
        self.dir, self.name, self.pcb = folder, "access", folder / "access.kicad_pcb"


def test_what_is_not_judged_is_a_warning_and_fails_strict():
    project = Project(access_board.folder("unsaid"))
    loose, strict = access.gate(project, False), access.gate(project, True)
    assert (loose["red"], len(loose["failures"]), len(loose["warnings"])) == (False, 0, 1)
    assert (strict["red"], len(strict["failures"]), len(strict["warnings"])) == (True, 1, 0)
    assert strict["summary"] == "access (4 user parts): 0 fail, 1 not judged"


def test_a_board_nobody_touches_says_nothing(tmp_path):
    (tmp_path / "access.kicad_pcb").write_text("(kicad_pcb)", encoding="utf-8")
    assert access.gate(Project(tmp_path), True) == {
        "red": False,
        "summary": "",
        "failures": [],
        "warnings": [],
    }


def test_an_access_json_the_tool_cannot_read_is_red(tmp_path):
    (tmp_path / "access.kicad_pcb").write_text("(kicad_pcb)", encoding="utf-8")
    (tmp_path / "access.json").write_text("{", encoding="utf-8")
    said = access.gate(Project(tmp_path), False)
    assert said["red"] and said["failures"][0].startswith("access not run: access.json: not JSON")


def test_next_has_a_step_for_every_line():
    for variant in FAULT:
        line = f"drc: {fixture(variant)[0][0].line}"
        hint = next(h for h in guide.HINTS if re.search(h[0], line))
        stated = variant in ("mating", "unsaid")
        assert hint[1].startswith("Write in access.json" if stated else "In the design file, move or turn"), (
            line
        )


@engine
@pytest.mark.engine
@pytest.mark.parametrize("variant", ["pass", "inward"])
def test_the_drc_gate_runs_it(tmp_path, variant):
    """KiCad's DRC finds 0 errors on both boards."""
    proc = subprocess.run(
        [
            sys.executable,
            str(CLI),
            "drc",
            str(access_board.folder(variant)),
            "--out",
            str(tmp_path),
            "--strict",
        ],
        capture_output=True,
        text=True,
        check=False,
    )
    assert (proc.returncode == 0) == (variant == "pass"), proc.stdout + proc.stderr
    assert "0 errors, 0 warnings" in proc.stdout
    assert ("access inward: USB port J1" in proc.stdout) == (variant == "inward")
    n = int(variant != "pass")
    assert f"access (4 user parts, 4 stated): {n} fail, 0 not judged" in proc.stdout
