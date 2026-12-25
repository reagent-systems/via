"""tools/bomcheck.py, check id bom-consistency: the parts list, the placement file and the board agree, and
each part can be bought as written. The fixtures are tests/boards/bom_board.py's; a way of getting it wrong
that a design file cannot write (a part marked DNP, 2 footprints of 1 designator) is an edit of a copy."""

import json
import re
import shutil
import subprocess
import sys
from importlib.machinery import SourceFileLoader
from importlib.util import module_from_spec, spec_from_loader
from pathlib import Path

import pytest
from conftest import engine, engine_absent

ROOT = Path(__file__).resolve().parents[1]
CLI = ROOT / "tools" / "workcenter"
BOARDS = ROOT / "tests" / "boards"
sys.path.insert(0, str(ROOT / "tools"))
import bomcheck  # noqa: E402
import guide  # noqa: E402

needs_kicad = engine(pytest.mark.skipif(engine_absent("kicad-cli"), reason="no kicad-cli"))
HEAD = "Value,Footprint,Qty,Manufacturer,MPN,Supplier,SKU,Pack,Breaks\n"
R_0603 = "Resistor_SMD:R_0603_1608Metric"
C_0603 = "Capacitor_SMD:C_0603_1608Metric"
SOT = "Package_TO_SOT_SMD:SOT-23-5"


def load_cli():
    loader = SourceFileLoader("workcenter_bomcheck", str(CLI))
    module = module_from_spec(spec_from_loader(loader.name, loader))
    sys.modules[loader.name] = module
    loader.exec_module(module)
    return module


cli = load_cli()


# ------------------------------------------------------------ a project of texts, with no engine


def land(ref: str, value: str, footprint: str, attr="smd", paste=True, net='(net "N")') -> str:
    layers = '"F.Cu" "F.Mask"' + (' "F.Paste"' if paste else "")
    return (
        f'(footprint "{footprint}" (layer "F.Cu") (at 1 1) (attr {attr})'
        f' (property "Reference" "{ref}") (property "Value" "{value}")'
        f' (pad "1" smd rect (at 0 0) (size 1 1) {net} (layers {layers})))'
    )


def comp(ref: str, value: str, footprint: str, symbol: str, marks: tuple = (), **fields: str) -> str:
    library, _, name = symbol.partition(":")
    return (
        f'<comp ref="{ref}"><value>{value}</value><footprint>{footprint}</footprint><fields>'
        + "".join(f'<field name="{k}">{v}</field>' for k, v in fields.items())
        + f'</fields><libsource lib="{library}" part="{name}"/>'
        + "".join(f'<property name="{m}"/>' for m in marks)
        + "</comp>"
    )


def judged(tmp_path, comps, lands, rows="", stated=None, nets="", placed=None) -> dict:
    """bomcheck.check of a project made of these texts."""
    (tmp_path / "b.kicad_pcb").write_text(f"(kicad_pcb {' '.join(lands)})", encoding="utf-8")
    if rows is not None:
        (tmp_path / "parts.csv").write_text(HEAD + rows, encoding="utf-8")
    if stated is not None:
        (tmp_path / "bom.json").write_text(json.dumps(stated), encoding="utf-8")
    fab = tmp_path / "fab"
    if placed is not None:
        fab.mkdir(exist_ok=True)
        (fab / "placement.csv").write_text("Ref,Side\n" + "".join(f"{r},top\n" for r in placed), "utf-8")
    project = cli.Project(dir=tmp_path, name="b", pro=None, sch=None, pcb=tmp_path / "b.kicad_pcb")
    text = f"<export><components>{''.join(comps)}</components><nets>{nets}</nets></export>"
    return bomcheck.check(project, text, "", fab, cli)


def one(tmp_path, value, footprint, mpn, symbol="Device:R", ref="R1", stated=None, maker="M", **fields):
    """1 part and its row: (failures, not judged)."""
    got = judged(
        tmp_path,
        [comp(ref, value, footprint, symbol, **fields)],
        [land(ref, value, footprint)],
        f"{value},{footprint},1,{maker},{mpn},,,,\n",
        stated,
    )
    return got["failures"], got["warnings"]


@pytest.mark.parametrize(
    ("mpn", "size", "value", "tolerance", "volts"),
    [
        ("CRCW0603562RFKEA", "0603", 562, 0.01, None),  # Vishay 20035's own example
        ("CRCW06030000Z0EA", "0603", 0, 0.0, None),  # and its jumper
        ("CRCW06036K80FKEA", "0603", 6800, 0.01, None),
        ("RC0402JR-07100KL", "0402", 100e3, 0.05, None),  # YAGEO's own example
        ("RC0402FR-074K7L", "0402", 4700, 0.01, None),
        ("RC0402JR-070RL", "0402", 0, 0.05, None),
        ("VJ0805Y102KXAAT", "0805", 1e-9, 0.10, 50),  # Vishay 45199's own example
        ("VJ0603A1R8CXAAC", "0603", 1.8e-12, None, 50),  # a tolerance in pF is no share
        ("VJ0603Y104KXJCW1BC", "0603", 100e-9, 0.10, 16),
        ("NTCS0603E3103FLT", "0603", 10e3, 0.01, None),
        ("CL10A106KP8NNNC", "0603", 10e-6, 0.10, 10),
    ],
)
def test_a_number_is_read_by_its_makers_rule(mpn, size, value, tolerance, volts):
    got = bomcheck.by_rule(mpn)
    assert (got.size, got.tolerance, got.volts) == (size, tolerance, volts)
    assert got.value == pytest.approx(value)


def test_every_series_reads_its_own_example_and_names_a_document_of_the_index():
    index = json.loads((ROOT / "rules" / "references" / "index.json").read_text(encoding="utf-8"))
    known = {d["id"] for d in index["documents"]}
    for series in bomcheck.rules("part-numbers.json")["series"]:
        assert isinstance(bomcheck.by_rule(series["example"]), bomcheck.Read), series["id"]
        assert series["document"] in known and series["where"], series["id"]
    for asked in bomcheck.rules("assembly.json")["requirements"].values():
        entry = next(d for d in index["documents"] if d["id"] == asked["document"])
        assert asked["says"] in [v["says"] for v in entry["values"]]


@pytest.mark.parametrize(
    "mpn", ["CRCW060310K0FK", "RC0402FR-0710K", "MSP430FR5720IRGE", "TLV62569DBV", "CRCW9999100KFKEA"]
)
def test_a_number_cut_short_is_no_number_to_order(tmp_path, mpn):
    assert "is no number the maker sells: one is written like " in bomcheck.by_rule(mpn)


@pytest.mark.parametrize(
    ("value", "footprint", "mpn", "symbol", "said"),
    [
        ("10k", "R:R_0603_1608Metric", "CRCW040210K0FKEA", "Device:R", "comes in 0402 ["),
        (
            "5.1k",
            "R:R_0201_0603Metric",
            "RC0603FR-075K1L",
            "Device:R",
            "comes in 0603 [",
        ),  # 0603 is its metric
        ("TLV755", SOT, "TLV75533PDRVR", "Reg:TLV755", "comes in WSON (DRV), 6 pins, 2 x 2 mm ["),
        ("SWD", "C:PinHeader_1x04_P2.54mm_Vertical", "PREC003SAAN-RC", "C:J", "comes in a straight header"),
        (
            "USB",
            "C:USB_C_Receptacle_GCT_USB4115-03-C",
            "USB4085-GF-A",
            "C:USB",
            "is drawn for another part than",
        ),
        ("2.2u", "L:L_Coilcraft_XAL4020-XXX", "XAL6030-222MEC", "Device:L", "is drawn for another part than"),
        ("1k", R_0603, "CRCW060310K0FKEA", "Device:R", "is 10 kohm ["),
        ("10n", C_0603, "VJ0603Y104KXJAC", "Device:C", "is 100 nF ["),
        ("100n 25V", C_0603, "VJ0603Y104KXJAC", "Device:C", "is a 16 V part ["),
        ("10k 0.1%", R_0603, "CRCW060310K0FKEA", "Device:R", "is a 1 % part ["),
        ("10k", R_0603, "TBD", "Device:R", "gives the number 'TBD', which nobody can order"),
    ],
)
def test_a_number_that_is_not_the_part_drawn_fails(tmp_path, value, footprint, mpn, symbol, said):
    failures, _ = one(tmp_path, value, footprint, mpn, symbol, {"R": "R1", "L": "L1"}.get(value, "R1"))
    assert len(failures) == 1 and said in failures[0], failures


@pytest.mark.parametrize(
    ("value", "footprint", "mpn", "symbol"),
    [
        ("10k 5%", R_0603, "CRCW060310K0FKEA", "Device:R"),  # better than asked
        ("100n 10V", C_0603, "VJ0603Y104KXJAC", "Device:C"),
        ("5.1k", "Mine:R_0201_0603Metric_Gap0.26", "RC0201FR-075K1L", "Device:R"),  # another library
        ("TLV62569", SOT, "TLV62569DBVR", "Reg:TLV62569"),
        ("USB", "C:USB_C_Receptacle_GCT_USB4115-03-C", "USB4115-03-C", "C:USB"),
        ("SD", "C:microSD_HC_Molex_104031-0811", "1040310811", "C:SD"),
        ("BOOT", "B:SW_Push_1P1T_NO_CK_KMR2", "KMR221GLFS", "S:SW"),
        ("H", "C:PinHeader_1x24_P2.54mm_Vertical", "PRPC024SAAN-RC", "C:J"),
    ],
)
def test_a_number_that_is_the_part_drawn_holds(tmp_path, value, footprint, mpn, symbol):
    assert one(tmp_path, value, footprint, mpn, symbol) == ([], [])


def test_a_number_nothing_reads_is_not_judged_until_bom_json_says_its_package(tmp_path):
    """The statement carries its document, and one that contradicts the footprint fails."""
    args = (tmp_path, "100n 16V", C_0603, "GRM188R71C104KA01D", "Device:C", "C1")
    failures, notes = one(*args)
    assert failures == [] and "gives the package of GRM188R71C104KA01D" in notes[0], notes
    said = {"package": "0603", "document": "Murata's page of the part", "value": "100n 16V 10%"}
    assert one(*args, {"packages": {"GRM188R71C104KA01D": said}}) == ([], [])
    for wrong, line in (
        ({"package": "0402"}, "comes in 0402"),
        ({"package": "1608"}, "comes in 1608"),  # the size is the imperial one, never a digit found anywhere
        ({"package": "Metric"}, "comes in Metric"),  # a word every footprint has
        ({"value": "10n 16V"}, "is 10 nF"),
        ({"value": "100n 10V"}, "is a 10 V part"),
    ):
        failures, _ = one(*args, {"packages": {"GRM188R71C104KA01D": {**said, **wrong}}})
        assert len(failures) == 1 and line in failures[0], failures


def test_bom_json_never_overrules_a_number_a_rule_reads(tmp_path):
    lie = {"packages": {"CRCW040210K0FKEA": {"package": "0603", "document": "mine", "value": "10k"}}}
    failures, _ = one(tmp_path, "10k", R_0603, "CRCW040210K0FKEA", stated=lie)
    assert len(failures) == 1 and "comes in 0402 [Vishay, vishay-20035" in failures[0]


@pytest.mark.parametrize(
    "stated",
    [
        [],
        {"package": {}},
        {"parts": "x.csv"},
        {"packages": {"X": {"package": "0603"}}},
        {"packages": {"X": {"package": "0603", "document": " "}}},
        {"packages": {"X": {"package": "0603", "document": "d", "volts": "1"}}},
        {"parts": ["gone.csv"]},
    ],
)
def test_a_bom_json_the_check_does_not_know_fails(tmp_path, stated):
    failures, _ = one(tmp_path, "10k", R_0603, "CRCW060310K0FKEA", stated=stated)
    assert len(failures) == 1 and ("bom.json: " in failures[0] or "gone.csv" in failures[0]), failures


def test_the_schematics_own_fields_are_held_too(tmp_path):
    failures, _ = one(tmp_path, "10k", R_0603, "CRCW060310K0FKEA", MPN="RC0603FR-0710KL", Tolerance="0.5")
    assert "field MPN says RC0603FR-0710KL and parts.csv:2 buys CRCW060310K0FKEA" in failures[0]
    assert "is a 1 % part" in failures[1] and len(failures) == 2


def test_the_rows_of_the_parts_file(tmp_path):
    """A line with no row or no number, 2 rows for 1 line, a wrong count, a row nothing takes, and a row
    that says a soldered part is nothing to buy."""
    comps = [comp("R1", "10k", R_0603, "Device:R"), comp("R2", "10k", R_0603, "Device:R")]
    lands = [land("R1", "10k", R_0603), land("R2", "10k", R_0603)]
    good = f"10k,{R_0603},2,Vishay,CRCW060310K0FKEA,,,,\n"
    assert judged(tmp_path, comps, lands, good)["failures"] == []
    listed = (tmp_path / "fab" / "parts-list.csv").read_text(encoding="utf-8").splitlines()
    assert listed[1] == f'"R1,R2",2,10k,{R_0603},Vishay,CRCW060310K0FKEA,,'
    for rows in ("", f"10k,{R_0603},2,,,,,,\n"):
        got = judged(tmp_path, comps, lands, rows)
        assert got["failures"] == [] and got["warnings"][0].startswith(
            "1 line of the parts list with no part"
        )
    assert judged(tmp_path, comps, lands, good.replace(",2,", ",1,"))["failures"][0].startswith(
        "R1, R2 (10k): parts.csv:2 says 1 a board and the schematic fits 2"
    )
    twice = good + good.replace("CRCW060310K0FKEA", "RC0603FR-0710KL")
    assert "2 rows for 1 line" in judged(tmp_path, comps, lands, twice)["failures"][0]
    stray = good + f"1k,{R_0603},1,Vishay,CRCW06031K00FKEA,,,,\n"
    assert "the schematic has no such part" in judged(tmp_path, comps, lands, stray)["warnings"][0]
    none = good.replace("Vishay,CRCW060310K0FKEA,", ",,none")
    assert "the placement file places a part there" in judged(tmp_path, comps, lands, none)["failures"][0]
    joint = [land(r, "10k", R_0603, "smd exclude_from_pos_files") for r in ("R1", "R2")]
    got = judged(tmp_path, comps, joint, none)  # Last Hit's board-to-board joint: paste, and no part
    assert got["failures"] == [] and "leave the paste off" in got["warnings"][0]


def test_1_number_for_footprints_of_2_sizes_fails(tmp_path):
    big = "Capacitor_SMD:C_0805_2012Metric"
    got = judged(
        tmp_path,
        [comp("C1", "1u", C_0603, "Device:C"), comp("C2", "1u", big, "Device:C")],
        [land("C1", "1u", C_0603), land("C2", "1u", big)],
        f"1u,{C_0603},1,Murata,GRM1,,,,\n1u,{big},1,Murata,GRM1,,,,\n",
    )
    assert got["failures"] == [
        "GRM1 is bought for footprints of 2 sizes, 0603 (C1) and 0805 (C2): 1 number has 1 package"
    ]


@pytest.mark.parametrize(
    ("marks", "attr", "value", "said"),
    [
        (("dnp",), "smd", "10k", "not fitted (DNP) in the schematic and not in the board"),
        ((), "smd dnp", "10k", "not fitted (DNP) in the board and not in the schematic"),
        ((), "smd exclude_from_bom", "10k", "excluded from the BOM in the board and not in the schematic"),
        ((), "smd exclude_from_pos_files", "10k", "the placement file does not place it"),
        (("exclude_from_bom",), "smd exclude_from_bom", "10k", "so nobody buys it"),
        (("exclude_from_bom",), "smd exclude_from_bom exclude_from_pos_files", "10k", "take solder paste"),
        ((), "smd", "10k DNP", "says the part is not fitted"),
        ((), "smd", "do not fit", "says the part is not fitted"),
    ],
)
def test_a_part_is_fitted_in_every_file_or_in_none(tmp_path, marks, attr, value, said):
    row = f"{value},{R_0603},1,Vishay,CRCW060310K0FKEA,,,,\n"
    got = judged(
        tmp_path, [comp("R1", value, R_0603, "Device:R", marks)], [land("R1", value, R_0603, attr)], row
    )
    assert len(got["failures"]) == 1 and said in got["failures"][0], got["failures"]


def test_a_part_not_fitted_everywhere_is_right_and_in_no_list(tmp_path):
    got = judged(
        tmp_path,
        [comp("R1", "10k", R_0603, "Device:R", ("dnp",))],
        [land("R1", "10k", R_0603, "smd dnp")],
        f"10k,{R_0603},,Vishay,CRCW060310K0FKEA,,,,\n",
        placed=[],
    )
    assert (got["failures"], got["warnings"], got["lines"]) == ([], [], 0)


def test_bare_copper_is_bought_by_nobody_and_placed_by_nobody(tmp_path):
    out = ("exclude_from_bom",)
    pad = "TestPoint:TestPoint_Pad_D1.0mm"
    hole = land("H1", "M3", "MountingHole:M3", "exclude_from_pos_files exclude_from_bom", paste=False)
    held = judged(
        tmp_path,
        [comp("TP1", "TP", pad, "Connector:TestPoint", out)],
        [land("TP1", "TP", pad, "exclude_from_pos_files exclude_from_bom", paste=False), hole],
    )
    assert (held["failures"], held["warnings"]) == ([], [])
    placed = judged(
        tmp_path,
        [comp("TP1", "TP", pad, "Connector:TestPoint", out)],
        [land("TP1", "TP", pad, "exclude_from_bom", paste=False)],
    )
    assert len(placed["failures"]) == 1 and "places a footprint of bare copper" in placed["failures"][0]
    # KiCad's fiducial is in the placement file and on no net: the machine reads its place there.
    mark = land("FID1", "Fiducial", "Fiducial:F", "smd exclude_from_bom", paste=False, net="")
    assert judged(tmp_path, [comp("FID1", "Fiducial", "Fiducial:F", "M:F", out)], [mark])["failures"] == []
    comps = [comp("TP1", "TP", pad, "Connector:TestPoint")]
    lands = [land("TP1", "TP", pad, "exclude_from_pos_files", paste=False)]
    bought = judged(tmp_path, comps, lands)
    assert len(bought["failures"]) == 1 and "its footprint is bare copper" in bought["failures"][0]
    row = judged(tmp_path, comps, lands, f"TP,{pad},,,,none,,,\n")
    assert (row["failures"], row["warnings"]) == ([], [])


def test_the_schematic_and_the_board_hold_the_same_parts_and_designators(tmp_path):
    r1, r2 = comp("R1", "10k", R_0603, "Device:R"), comp("r1", "10k", R_0603, "Device:R")
    row = f"10k,{R_0603},,Vishay,CRCW060310K0FKEA,,,,\n"

    def lines(comps, lands, placed=None):
        return judged(tmp_path, comps, lands, row, placed=placed)["failures"]

    a, b = land("R1", "10k", R_0603), land("r1", "10k", R_0603)
    assert lines([r1], [a]) == []
    assert "differ in the case of a letter" in lines([r1, r2], [a, b])[0]
    assert lines([r1], [a, a]) == [
        "R1: 2 footprints of the board have this designator: give each part its own"
    ]
    assert "the board has no footprint for it" in lines([r1], [])[0]
    assert "the board has the part and the schematic does not" in lines([r1], [a, land("X1", "x", "L:F")])[0]
    assert (
        "its Value is '10k' in the schematic and '1k' on the board"
        in lines([r1], [land("R1", "1k", R_0603)])[0]
    )
    assert "the schematic's footprint is" in lines([r1], [land("R1", "10k", "Mine:R_0603_1608Metric")])[0]
    kept_out = land("R1", "10k", R_0603, "smd exclude_from_pos_files")
    assert "the placement file does not place it" in lines([r1], [kept_out])[0]
    # The written file is held to the board by EXPORT's own reading of it (fabfiles.check_placement): a
    # row it lost or gained is that check's 1 line, and this check, which reads the board's marks, adds none.
    assert lines([r1], [a], placed=[]) == [] and lines([r1], [a], placed=["R1", "R9"]) == []
    assert (
        "annotate the schematic"
        in lines([comp("R?", "10k", R_0603, "Device:R")], [land("R?", "10k", R_0603)])[0]
    )


NET = '<net name="/EN"><node ref="U1" pin="3" pinfunction="EN_3" pintype="input"/>{}</net>'


@pytest.mark.parametrize(
    ("node", "symbol", "marks", "fails"),
    [
        ('<node ref="R1" pin="1" pintype="passive"/>', "Device:R", ("dnp",), True),
        ('<node ref="R1" pin="1" pintype="passive"/>', "Device:R", (), False),
        (
            '<node ref="R1" pin="1" pintype="passive"/><node ref="C1" pin="1" pintype="passive"/>',
            "Device:R",
            ("dnp",),
            True,  # a capacitor holds no level
        ),
        (
            '<node ref="R1" pin="1" pintype="passive"/><node ref="J1" pin="1" pintype="passive"/>',
            "Device:R",
            ("dnp",),
            False,
        ),
    ],
)
def test_the_circuit_stands_without_the_part_not_fitted(tmp_path, node, symbol, marks, fails):
    parts, nets = bomcheck.read_netlist(
        "<export><components>"
        + comp("U1", "X", SOT, "Reg:X")
        + comp("R1", "10k", R_0603, symbol, marks)
        + comp("C1", "1u", C_0603, "Device:C")
        + comp("J1", "J", "C:J", "Connector:J")
        + f"</components><nets>{NET.format(node)}</nets></export>"
    )
    lines = bomcheck.judge_absent(parts, nets)
    assert bool(lines) == fails
    if fails:
        assert lines[0].startswith(
            "R1: not fitted, and without it input U1 pin 3 (EN_3) on net /EN has no source"
        )


def test_a_board_with_no_schematic_is_not_judged(tmp_path):
    (tmp_path / "b.kicad_pcb").write_text(f"(kicad_pcb {land('R1', '10k', R_0603)})", encoding="utf-8")
    project = cli.Project(dir=tmp_path, name="b", pro=None, sch=None, pcb=tmp_path / "b.kicad_pcb")
    plain, strict = (bomcheck.gate(project, tmp_path / "out", s, cli) for s in (False, True))
    line = "bom: not judged: the parts list is not held to the board: the project has no schematic"
    assert (plain["failures"], plain["warnings"]) == ([], [line])
    assert (strict["failures"], strict["warnings"]) == ([line], [])


def test_next_says_what_to_do_about_each_kind_of_line():
    said = {
        "bom: not judged: 1 line of the parts list with no part number, so": "Choose a part for each line",
        "bom: not judged: C1 (1u): nothing Via holds gives the package of X": "in bom.json, under",
        "bom: C1: 2 footprints of the board": "Do what the line's last words say",
    }
    for line, words in said.items():
        assert words in guide.hint("export", line)[0]


@pytest.mark.parametrize("strict", [False, True])
def test_the_export_gate_carries_the_lines_of_the_check(tmp_path, monkeypatch, strict):
    """gate_export with every engine run stood in for and its read-back switched off: a board whose C1 has no
    number and whose R1 is a 0402 number fails on R1; C1 is a warning, and a failure with --strict."""
    project = cli.Project(
        dir=tmp_path, name="b", pro=None, sch=tmp_path / "b.kicad_sch", pcb=tmp_path / "b.kicad_pcb"
    )
    lands = land("R1", "10k", R_0603) + land("C1", "1u", C_0603)
    project.pcb.write_text(f"(kicad_pcb {lands})", encoding="utf-8")
    (tmp_path / "parts.csv").write_text(HEAD + f"10k,{R_0603},1,V,CRCW040210K0FKEA,,,,\n", encoding="utf-8")
    parts = comp("R1", "10k", R_0603, "Device:R") + comp("C1", "1u", C_0603, "Device:C")
    net = f"<export><components>{parts}</components><nets/></export>"

    def stood_in(cmd, **_):
        target = Path(cmd[cmd.index("--output") + 1])
        if target.suffix:
            target.write_text("Ref,Side\nR1,top\nC1,top\n", encoding="utf-8")
        else:
            (target / "b.gbr").write_text("", encoding="utf-8")
        return subprocess.CompletedProcess(cmd, 0, "", "")

    monkeypatch.setattr(cli, "run", stood_in)
    monkeypatch.setattr(cli, "read_back", lambda *_: [])
    monkeypatch.setattr(cli, "schematic_netlist", lambda *_: (net, ""))
    got = cli.gate_export(project, tmp_path / "out", strict=strict)
    said = got.details["failures"] + got.details["warnings"]
    assert got.status == "fail" and len(got.details["failures"]) == (2 if strict else 1), said
    assert said[0].startswith("bom: R1 (10k): CRCW040210K0FKEA comes in 0402"), said
    assert said[1].startswith("bom: not judged: 1 line of the parts list with no part number"), said
    assert got.summary.endswith("bom: 1 lines bought, 1 fail, 1 not judged"), got.summary


# ------------------------------------------------------------ the fixtures, on kicad-cli's netlist

FIXTURES = {
    "pass-bom": (0, ""),
    "fail-bom-package": (1, r"R1, R2 \(10k 1%\): CRCW040210K0FKEA comes in 0402 \[Vishay, vishay-20035"),
    "fail-bom-value": (1, r"C1 \(100n 16V\): VJ0603Y103KXJAC is 10 nF .* asks for 100 nF"),
    "fail-bom-rating": (1, r"C1 \(100n 25V\): VJ0603Y104KXJAC is a 16 V part .* asks for 25 V"),
    "fail-bom-number": (1, r"R1, R2 \(10k 1%\): CRCW060310K0FK is no number the maker sells"),
    "fail-bom-quantity": (1, r"R1, R2 \(10k 1%\): parts\.csv:3 says 1 a board and the schematic fits 2"),
    "fail-bom-unlisted": (0, r"1 line of the parts list with no part number.*: C1 \(100n 16V\)$"),
    "fail-bom-unplaced": (
        1,
        r"C1 \(100n 16V\): the parts list buys the part and the placement file does not",
    ),
    "fail-bom-unbought": (1, r"C1 \(100n 16V\): the placement file places it and the schematic excludes"),
    "fail-bom-left-out": (1, r"C1: its Value '100n 16V DNP' says the part is not fitted"),
}


def test_every_fixture_of_the_check_is_judged_here():
    assert sorted(FIXTURES) == sorted(p.name for p in BOARDS.glob("*-bom*") if p.is_dir())


@needs_kicad
@pytest.mark.parametrize("name", FIXTURES)
def test_each_fixture_fails_for_its_1_reason(name, tmp_path):
    red, pattern = FIXTURES[name]
    project = cli.find_project(str(BOARDS / name))
    got = bomcheck.gate(project, tmp_path, False, cli)
    lines = got["failures"] + got["warnings"]
    assert len(got["failures"]) == red and len(lines) == (1 if pattern else 0), lines
    assert not pattern or re.search(pattern, lines[0]), lines
    assert bool(bomcheck.gate(project, tmp_path, True, cli)["failures"]) == bool(pattern)


@needs_kicad
@pytest.mark.parametrize("name", ["pass-bom", "fail-bom-unplaced"])
def test_each_fixture_is_what_its_design_file_writes(name):
    ran = subprocess.run(
        [sys.executable, str(CLI), "design", str(BOARDS / name / "design.py"), "--check"],
        capture_output=True,
        text=True,
        check=False,
    )
    assert ran.returncode == 0, ran.stdout + ran.stderr


@needs_kicad
def test_export_holds_the_board_and_hands_out_the_list(tmp_path):
    """The real EXPORT on the board that passes, with the placement file it wrote, then on a copy whose C1
    is marked DNP on the board alone."""

    def export(folder):
        ran = subprocess.run(
            [sys.executable, str(CLI), "--json", "export", str(folder), "--out", str(tmp_path / "out")],
            capture_output=True,
            text=True,
            check=False,
        )
        return ran.returncode, json.loads(ran.stdout)[0]

    code, result = export(BOARDS / "pass-bom")
    assert code == 0 and result["details"]["bom"] == "bom: 3 lines bought, 0 fail, 0 not judged", result
    assert result["details"]["warnings"] == []
    listed = Path(next(a for a in result["artifacts"] if a.endswith("parts-list.csv")))
    assert '"R1,R2",2,10k 1%,' in listed.read_text(encoding="utf-8")
    copy = tmp_path / "copy"
    shutil.copytree(BOARDS / "pass-bom", copy, ignore=shutil.ignore_patterns("build"))
    head, tail = (copy / "bom.kicad_pcb").read_text(encoding="utf-8").split('"Reference" "C1"', 1)
    text = head + '"Reference" "C1"' + tail.replace("(attr smd)", "(attr smd dnp)", 1)
    (copy / "bom.kicad_pcb").write_text(text, encoding="utf-8")
    code, result = export(copy)
    assert code == 1 and result["details"]["failures"] == [
        "bom: C1 (100n 16V): not fitted (DNP) in the board and not in the schematic: set it in both, from "
        "the design file"
    ], result
