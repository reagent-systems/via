"""tools/antennas.py: an antenna's keep-out, held on the fixture boards of tests/boards/antenna_board.py and
on copies of them with 1 thing changed. The sums, from the ESP32-C6-MINI-1 datasheet's figure 11-1: the
module is 13.2 mm wide and its antenna 5.4 mm deep, so with U1 at (120, 110) the antenna's box is x 113.4
to 126.6 and y 99.0 to 104.4, and 15 mm round it is x 98.4 to 141.6 and y 84.0 to 104.4."""

from __future__ import annotations

import json
import re
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools"))
import antennas  # noqa: E402

BOARDS = ROOT / "tests" / "boards"
CITES = {"espressif-esp32-c3-mini-1": "figure 11-1, the body and pads the ESP32-C6-MINI-1 has too"}
FIXTURES = [
    "pass-antenna-module",
    "fail-antenna-module",
    "fail-antenna-part",
    "pass-antenna-chip",
    "fail-antenna-chip",
    "fail-antenna-feed",
]


def text_of(fixture: str) -> str:
    return next((BOARDS / fixture).glob("*.kicad_pcb")).read_text(encoding="utf-8")


def fifty(_track):
    return 50.0, ""


def lines(text: str, folder: Path, z=fifty) -> list[str]:
    return [f.line for f in antennas.judge(text, "a.kicad_pcb", folder, z)[1]]


def heads(found: list[str]) -> list[str]:
    return [line.split(" U1")[0].split(" AE1")[0].split(" J1")[0] for line in found]


def add(text: str, node: str) -> str:
    """The board with 1 more node before its last bracket."""
    at = text.rstrip().rindex(")")
    return text[:at] + node + "\n)\n"


def put(text: str, old: str, new: str) -> str:
    assert old in text, old
    return text.replace(old, new)


SEGMENT = '(segment (start {} {}) (end {} {}) (width 0.2) (layer "{}") (net 1))'
VIA = '(via (at 130 100) (size 0.6) (drill 0.3) (layers "F.Cu" "B.Cu") (net 1))'
LINE = '(gr_line (start 130 100) (end 132 100) (stroke (width 0.2) (type solid)) (layer "F.Cu"))'
WORDS = '(gr_text "LOGO" (at 130 100 0) (layer "B.Cu") (effects (font (size 1 1) (thickness 0.15))))'


# ---------------------------------------------------------------- the fixtures


@pytest.mark.parametrize("fixture", ["pass-antenna-module", "pass-antenna-chip"])
def test_the_pass_boards_hold(fixture, tmp_path):
    count, found = antennas.judge(text_of(fixture), "a.kicad_pcb", tmp_path, fifty)
    assert count >= 1
    assert found == []


def test_a_module_in_the_board_fails_on_each_pour_and_on_the_board(tmp_path):
    found = lines(text_of("fail-antenna-module"), tmp_path)
    assert heads(found) == ["fail antenna copper", "fail antenna copper", "fail antenna board"]
    assert "pour of GND on F.Cu" in found[0] and "pour of GND on B.Cu" in found[1]
    assert all("over the antenna" in line and "within 15 mm of the antenna" in line for line in found)
    assert all(
        "docs.espressif.com" in line and "figure 11-1, page 44" in line and "; fix: " in line
        for line in found
    )


def test_a_part_beside_the_antenna_fails_alone(tmp_path):
    found = lines(text_of("fail-antenna-part"), tmp_path)
    assert heads(found) == ["fail antenna parts"]
    # J2's courtyard starts at x 132.23: 132.23 - 126.6 = 5.63 mm from the antenna.
    assert "part J2 at (132.23, " in found[0] and "5.63 mm from the antenna" in found[0]


def test_ground_under_a_chip_antenna_fails_alone(tmp_path):
    found = lines(text_of("fail-antenna-chip"), tmp_path)
    assert heads(found) == ["fail antenna copper"]
    assert "6.5 x 6.5 mm" in found[0]


def test_a_feed_with_no_network_and_a_thin_track_fails_on_both(tmp_path):
    found = lines(
        text_of("fail-antenna-feed"), tmp_path, lambda t: (75.2, "") if t.width == 0.15 else (50.0, "")
    )
    assert heads(found) == ["fail antenna matching", "fail antenna impedance"]
    assert "0.15 mm wide" in found[1] and "make the track wider" in found[1] and "JLCPCB" in found[1]


@pytest.mark.parametrize(("ohm", "count"), [(45.0, 0), (55.0, 0), (44.9, 1), (55.1, 1)])
def test_the_impedance_holds_to_10_percent(ohm, count, tmp_path):
    found = lines(
        text_of("pass-antenna-chip"), tmp_path, lambda t: (ohm, "") if t.net == "/ANT" else (50.0, "")
    )
    assert len(found) == count


def test_an_impedance_nobody_could_solve_is_not_judged(tmp_path):
    found = lines(text_of("pass-antenna-chip"), tmp_path, lambda t: (None, "no ground"))
    assert found and all(line.startswith("not judged antenna impedance") for line in found)


# ---------------------------------------------------------------- copper of each kind, on each layer


@pytest.mark.parametrize(
    ("node", "says"),
    [
        (SEGMENT.format(130, 100, 132, 100, "B.Cu"), "track"),
        (VIA, "via"),
        (LINE, "copper drawn on the board"),
        (WORDS, "text drawn in copper"),
    ],
)
def test_every_kind_of_copper_in_the_area_fails(node, says, tmp_path):
    found = lines(add(text_of("pass-antenna-module"), node), tmp_path)
    assert found and all(line.startswith("fail antenna copper") and says in line for line in found)


@pytest.mark.parametrize(
    ("x", "fails"), [(98.0, False), (98.25, False), (98.35, True), (141.65, True), (141.75, False)]
)
def test_the_area_ends_15_mm_from_the_antenna(x, fails, tmp_path):
    """The track is 0.2 mm wide: its edge is 0.1 mm nearer than its centre."""
    text = add(text_of("pass-antenna-module"), SEGMENT.format(x, 90, x, 95, "F.Cu"))
    assert bool(lines(text, tmp_path)) == fails


def test_a_pour_with_no_fill_is_not_judged(tmp_path):
    text = text_of("fail-antenna-module")
    root = antennas.kicadgen.parse(text)
    for zone in antennas.children(root, "zone"):
        zone[:] = [n for n in zone if not (isinstance(n, list) and n[0] == "filled_polygon")]
    found = lines(antennas.kicadgen.dumps(root), tmp_path)
    assert heads(found) == ["not judged antenna copper", "not judged antenna copper", "fail antenna board"]


# ---------------------------------------------------------------- names, libraries, places


def test_a_renamed_part_of_another_library_is_known_by_its_pads(tmp_path):
    text = text_of("fail-antenna-module")
    text = put(text, "RF_Module:ESP32-C6-MINI-1", "Mine:CPU").replace("ESP32-C6-MINI-1-N4", "CPU")
    text = re.sub(r'\((descr|tags) "[^"]*"\)', "", text)
    found = lines(text, tmp_path)
    assert heads(found) == ["fail antenna copper", "fail antenna copper", "fail antenna board"]
    assert "by its land pattern ESP32-C" in found[0]


def test_a_part_marked_not_fitted_is_held_all_the_same(tmp_path):
    text = put(
        text_of("fail-antenna-module"), "(attr smd)", "(attr smd exclude_from_bom exclude_from_pos_files dnp)"
    )
    assert len(lines(text, tmp_path)) == 3


def test_the_version_with_a_connector_has_no_keep_out(tmp_path):
    text = text_of("fail-antenna-module").replace("ESP32-C6-MINI-1-N4", "ESP32-C6-MINI-1U-N4")
    text = text.replace("RF_Module:ESP32-C6-MINI-1", "RF_Module:ESP32-C6-MINI-1U")
    assert lines(text, tmp_path) == []


def test_names_that_disagree_are_not_judged_and_the_area_is_held(tmp_path):
    text = text_of("fail-antenna-module").replace("ESP32-C6-MINI-1-N4", "ESP32-C6-MINI-1U-N4")
    found = lines(text, tmp_path)
    assert found[0].startswith("not judged antenna U1") and "names disagree" in found[0]
    assert len(found) == 4


def test_parts_csv_that_orders_the_antenna_version_is_read(tmp_path):
    text = text_of("fail-antenna-module").replace("ESP32-C6-MINI-1-N4", "ESP32-C6-MINI-1U-N4")
    text = text.replace("RF_Module:ESP32-C6-MINI-1", "RF_Module:ESP32-C6-MINI-1U")
    (tmp_path / "parts.csv").write_text(
        "Value,Footprint,Qty,Manufacturer,MPN,Supplier,SKU,Pack,Breaks\n"
        "ESP32-C6-MINI-1U-N4,RF_Module:ESP32-C6-MINI-1U,1,Espressif,ESP32-C6-MINI-1-N4,,,,\n",
        encoding="utf-8",
    )
    assert "names disagree" in lines(text, tmp_path)[0]


def test_a_land_pattern_that_is_not_the_makers_is_not_judged(tmp_path):
    text = text_of("pass-antenna-module")
    pad = re.search(r'\(pad "11" smd \w+\s+\(at (-?[\d.]+) (-?[\d.]+)', text)
    moved = pad.group(0).replace(
        f"(at {pad.group(1)} {pad.group(2)}", f"(at {pad.group(1)} {float(pad.group(2)) + 0.5:g}"
    )
    found = lines(text.replace(pad.group(0), moved), tmp_path)
    assert len(found) == 1 and "do not stand where the maker's land pattern has them" in found[0]


@pytest.mark.parametrize("turn", [0, 90, 180, 270, 37])
@pytest.mark.parametrize("mirror", [1, -1])
def test_the_frame_is_found_turned_and_on_the_back(turn, mirror):
    entry = antennas.read_pack()["modules"]["ESP32-WROOM-32E"]
    r = antennas.math.radians(turn)
    c, s = antennas.math.cos(r), antennas.math.sin(r)

    def on_board(x, y):
        return (50 + mirror * x * c - y * s, 60 + mirror * x * s + y * c)

    pads = [antennas.Pad(n, "", on_board(*xy), [], [], 0.0) for n, xy in entry["pads"].items()]
    part = antennas.Part("U1", "a:b", "F", (0, 0, 0), [], "", pads, [])
    frame = antennas.land_frame(part, entry["pads"])
    assert frame.board(9, 3) == pytest.approx(on_board(9, 3), abs=1e-6)


# ---------------------------------------------------------------- parts with no entry; what a project states


def unknown(text: str) -> str:
    """The module's board with a radio module the pack does not hold: pad 11 is gone from its land pattern."""
    text = text.replace("ESP32-C6-MINI-1-N4", "ESP32-H2-MINI-1").replace(
        "RF_Module:ESP32-C6-MINI-1", "RF_Module:ESP32-H2-MINI-1"
    )
    return put(text, '(pad "11" smd', '(pad "99" smd')


STATED = {
    "antenna": [-6.6, -11.0, 6.6, -5.6],
    "clear": {"left": 15, "right": 15, "front": 15, "back": 0},
    "keeps_out": ["copper", "parts", "board"],
    "document": "Espressif ESP32-H2-MINI-1 datasheet",
    "where": "figure 7-1, page 30",
}


def state(folder: Path, **data) -> None:
    (folder / "antennas.json").write_text(json.dumps(data), encoding="utf-8")


def test_a_radio_module_with_no_entry_is_not_judged(tmp_path):
    found = lines(unknown(text_of("fail-antenna-module")), tmp_path)
    assert len(found) == 1 and found[0].startswith("not judged antenna U1") and "antennas.json" in found[0]


def test_what_the_project_states_is_held(tmp_path):
    state(tmp_path, antennas={"U1": STATED})
    assert lines(unknown(text_of("pass-antenna-module")), tmp_path) == []
    found = lines(unknown(text_of("fail-antenna-module")), tmp_path)
    assert heads(found) == ["fail antenna copper", "fail antenna copper", "fail antenna board"]
    assert "figure 7-1, page 30" in found[0]


def test_a_statement_does_not_take_the_place_of_the_makers_drawing(tmp_path):
    state(
        tmp_path,
        antennas={"U1": {**STATED, "antenna": [0, 0, 0.1, 0.1], "clear": 0, "keeps_out": ["copper"]}},
    )
    assert len(lines(text_of("fail-antenna-module"), tmp_path)) == 3


def test_a_statement_that_a_known_module_has_no_antenna_fails(tmp_path):
    state(tmp_path, no_antenna={"U1": {"why": "a lie", "document": "none", "where": "none"}})
    found = lines(text_of("fail-antenna-module"), tmp_path)
    assert found[0].startswith("fail antenna statement U1") and len(found) == 4


def test_no_antenna_answers_a_module_the_pack_does_not_hold(tmp_path):
    state(tmp_path, no_antenna={"U1": {"why": "a u.FL", "document": "a datasheet", "where": "page 2"}})
    assert lines(unknown(text_of("fail-antenna-module")), tmp_path) == []


@pytest.mark.parametrize(
    ("data", "says"),
    [
        ({"antennas": {"U9": STATED}}, "U9 is not on the board"),
        (
            {"antennas": {"U1": {k: v for k, v in STATED.items() if k != "document"}}},
            "document: a text is asked",
        ),
        ({"antennas": {"U1": {**STATED, "antenna": [1, 1, 0, 0]}}}, "x1 under x2"),
        ({"antennas": {"U1": {**STATED, "clear": -1}}}, "clear: the mm"),
        ({"antennas": {"U1": {**STATED, "clear": {"left": 15}}}}, "clear: the mm"),
        ({"antennas": {"U1": {**STATED, "keeps_out": []}}}, "keeps_out: a list with copper"),
        ({"antennas": {"A": {**STATED, "net": "NOPE"}}}, "NOPE is no net of the board"),
        ({"antenna": {}}, "an object with `antennas`"),
    ],
)
def test_a_statement_with_a_fault_is_refused(data, says, tmp_path):
    state(tmp_path, **data)
    with pytest.raises(antennas.Refusal, match=re.escape(says)):
        lines(text_of("pass-antenna-module"), tmp_path)


def test_an_antenna_drawn_in_copper_is_held_but_for_its_own_net(tmp_path):
    text = add(text_of("pass-antenna-chip"), "")
    state(
        tmp_path,
        antennas={
            "PRINTED": {
                **STATED,
                "antenna": [106, 105.5, 109, 106.5],
                "clear": 0.2,
                "keeps_out": ["copper"],
                "net": "RF_IN",
            }
        },
    )
    found = lines(text, tmp_path)
    assert found and all(
        "GND" in line and " PRINTED" in line for line in found
    )  # the planes under it, not RF_IN


def test_a_footprints_own_rule_area_is_held(tmp_path):
    zone = (
        '(zone (net 0) (net_name "") (layers "B.Cu") (name "Antenna") (hatch full 0.5) '
        "(keepout (tracks not_allowed) (vias not_allowed) (pads not_allowed) (copperpour not_allowed) "
        "(footprints allowed)) "
        "(polygon (pts (xy 113.4 96) (xy 126.6 96) (xy 126.6 104) (xy 113.4 104))))"
    )
    text = unknown(text_of("fail-antenna-module"))
    at = text.index('(pad "99" smd')
    found = lines(text[:at] + zone + text[at:], tmp_path)
    assert found[0].startswith("fail antenna copper U1") and "pour of GND on B.Cu" in found[0]
    assert len([x for x in found if x.startswith("fail")]) == 1  # its layer alone
    assert "held to its footprint's own rule area alone" in found[1]


# ---------------------------------------------------------------- pins, feeds, and boards with no radio


def test_the_stm32wb5mmg_ties_its_rf_pins_to_ground():
    pack = antennas.read_pack()
    entry = pack["modules"]["STM32WB5MMG"]
    pads = [
        antennas.Pad(n, net, (0, 0), [], [], 0.0)
        for n, net in (("58", "/RF"), ("59", "GND"), ("85", "unconnected-(U1-Pad85)"))
    ]
    part = antennas.Part("U1", "a:b", "F", (0, 0, 0), ["STM32WB5MMG"], "", pads, [])
    lay = antennas.Layout([part], [], [], antennas.legend.Board(), {p.net: [(part, p)] for p in pads}, [], [])
    found = [f.line for f in antennas.judge_pins(part, entry, pack, lay)]
    assert len(found) == 1 and "pin 58 is on /RF; limit: ground" in found[0]


def test_a_chip_antenna_joined_to_nothing_fails(tmp_path):
    text = text_of("fail-antenna-feed")
    ae1 = text.index('"AE1"')
    text = text[:ae1] + re.sub(r'\(net (\d+ )?"/?RF_IN"\)', "", text[ae1:], count=1)
    assert any("feed pad 1 is joined to nothing" in line for line in lines(text, tmp_path))


def test_a_feed_net_with_no_known_radio_is_not_judged(tmp_path):
    text = (
        text_of("fail-antenna-feed")
        .replace("2450AT18A100E", "XYZ")
        .replace("RF_Antenna:Johanson_2450AT18x100", "Package_QFN:XYZ")
    )
    text = text.replace('"AE1"', '"U7"')
    # The net's name alone gives it away: the connector is no coaxial one either.
    text = text.replace("Connector_Coaxial:U.FL_Hirose_U.FL-R-SMT-1_Vertical", "Mine:CONN")
    text = re.sub(r'\((descr|tags) "[^"]*"\)', "", text)
    found = lines(text, tmp_path)
    assert len(found) == 1 and found[0].startswith("not judged antenna feed RF_IN")
    (tmp_path / "fields.json").write_text('{"groups": [{"nets": ["RF_IN"]}]}', encoding="utf-8")
    assert lines(text, tmp_path) == []


@pytest.mark.parametrize(
    "fixture", ["pass-first-design", "pass-block-buck", "pass-highspeed", "pass-fields-patch"]
)
def test_a_board_with_no_radio_says_nothing(fixture):
    count, found = antennas.judge(text_of(fixture), "a.kicad_pcb", BOARDS / fixture, fifty)
    assert (count, found) == (0, [])


def test_words_that_are_not_radios():
    for ref, footprint, value in (
        ("D1", "Diode_SMD:D_SMA", "SS34"),
        ("R1", "Resistor_SMD:R_0603_1608Metric", "E22"),
        ("U1", "Package_DFN_QFN:QFN-56-1EP_7x7mm_P0.4mm_EP4x4mm", "ESP32-S3R8"),
        ("J1", "Connector_USB:USB_C_Receptacle", "USB"),
    ):
        pad = antennas.Pad("1", "A", (0, 0), [], [], 0.0)
        part = antennas.Part(ref, footprint, "F", (0, 0, 0), [value, footprint.split(":")[1]], "", [pad], [])
        assert antennas.why_antenna(part) == "" and not antennas.is_coax(part), value


# ---------------------------------------------------------------- the data


def test_every_entry_names_its_document_and_the_index_holds_it():
    pack = antennas.read_pack()
    index = {
        d["id"]: d
        for d in json.loads((ROOT / "rules/references/index.json").read_text(encoding="utf-8"))["documents"]
    }
    for group in ("modules", "chip_antennas", "radios"):
        for name, entry in pack[group].items():
            assert entry["where"], name
            for key in ("document", "clear_document"):
                if key in entry:
                    assert index[entry[key]]["url"] == pack["documents"][entry[key]]["url"], name


# ---------------------------------------------------------------- the DRC gate

ENGINE = [
    pytest.mark.engine,
    pytest.mark.skipif(shutil.which("kicad-cli") is None, reason="kicad-cli is not installed"),
]


@pytest.mark.parametrize(
    ("fixture", "summary"),
    [
        pytest.param("pass-antenna-module", "antennas (1): 0 fail, 0 not judged", marks=ENGINE),
        pytest.param("fail-antenna-module", "antennas (1): 3 fail, 0 not judged", marks=ENGINE),
        pytest.param("fail-antenna-part", "antennas (1): 1 fail, 0 not judged", marks=ENGINE),
        pytest.param("pass-antenna-chip", "antennas (2): 0 fail, 0 not judged", marks=ENGINE),
        pytest.param("fail-antenna-chip", "antennas (2): 1 fail, 0 not judged", marks=ENGINE),
        pytest.param("fail-antenna-feed", "antennas (2): 2 fail, 0 not judged", marks=ENGINE),
    ],
)
def test_the_drc_gate(fixture, summary, tmp_path):
    """The gate is red on the antenna's lines alone. KiCad's own DRC finds 1 error on 1 of the 6: U1's library
    footprint draws its courtyard round the antenna's room, and J2 stands in it."""
    cmd = [
        sys.executable,
        str(ROOT / "tools" / "workcenter"),
        "drc",
        str(BOARDS / fixture),
        "--out",
        str(tmp_path),
    ]
    proc = subprocess.run(cmd, capture_output=True, text=True, check=False)
    text = proc.stdout + proc.stderr
    assert summary in text, text
    assert (
        f"{int(fixture == 'fail-antenna-part')} errors, " in text and "(0 unconnected, 0 parity)" in text
    ), text
    assert proc.returncode == (0 if fixture.startswith("pass") else 1), text


@pytest.mark.engine
@pytest.mark.skipif(shutil.which("kicad-cli") is None, reason="kicad-cli is not installed")
@pytest.mark.parametrize("fixture", FIXTURES)
def test_the_fixture_is_what_its_design_file_makes(fixture, tmp_path):
    (tmp_path / "boards").mkdir()
    shutil.copy(BOARDS / "antenna_board.py", tmp_path / "boards")
    copy = tmp_path / "boards" / fixture
    copy.mkdir()
    source = (BOARDS / fixture / "design.py").read_text(encoding="utf-8")
    (copy / "design.py").write_text(source, encoding="utf-8")
    made = tmp_path / "boards" / "antenna_board.py"
    made.write_text(
        made.read_text(encoding="utf-8").replace(
            'Path(__file__).resolve().parents[2] / "tools"', f"Path({str(ROOT / 'tools')!r})"
        ),
        encoding="utf-8",
    )
    proc = subprocess.run(
        [sys.executable, str(ROOT / "tools" / "workcenter"), "design", str(copy / "design.py")],
        capture_output=True,
        text=True,
        check=False,
    )
    assert proc.returncode == 0, proc.stdout + proc.stderr
    for kept in (BOARDS / fixture).glob("*.kicad_sch"):
        assert (copy / kept.name).read_text(encoding="utf-8") == kept.read_text(encoding="utf-8")
    board = next((BOARDS / fixture).glob("*.kicad_pcb"))

    def unfilled(path: Path) -> list:  # the fill's points are KiCad's, and move with its version
        root = antennas.kicadgen.parse(path.read_text(encoding="utf-8"))
        for zone in antennas.children(root, "zone"):
            zone[:] = [n for n in zone if not (isinstance(n, list) and n[0] == "filled_polygon")]
        return root

    assert unfilled(copy / board.name) == unfilled(board)
