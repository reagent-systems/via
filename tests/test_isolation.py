"""The DRC gate's isolation check (tools/isolation.py): the barriers a project declares, measured on its
copper; and copper at the board's edge and bare under a metal shell. What a README says of isolation is held
by tests/test_claims.py.

A published example said its panel's 0 V was tied to nothing, with every gate GREEN and no check behind the
sentence (M443). The fixtures of tests/boards/barrier_board.py hold a barrier breached on an inner layer, a
bridge nobody named, a plane at the edge and copper bare under a shell; KiCad finds 0 errors on each. The
judgment itself is held on copper drawn here, with no engine.
"""

from __future__ import annotations

import json
import re
import shutil
import subprocess
import sys
import types
from pathlib import Path

import pytest
from conftest import engine, engine_absent

ROOT = Path(__file__).resolve().parents[1]
CLI = ROOT / "tools" / "workcenter"
BOARDS = ROOT / "tests" / "boards"
sys.path.insert(0, str(ROOT / "tools"))
sys.path.insert(0, str(BOARDS))
sys.dont_write_bytecode = True  # no __pycache__ beside barrier_board.py
import barrier_board  # noqa: E402
import guide  # noqa: E402
import holes  # noqa: E402
import isolation  # noqa: E402
import kicadchild  # noqa: E402
import kicadgen  # noqa: E402
import ratings  # noqa: E402

needs_libs = pytest.mark.skipif(
    not (kicadgen.SYMBOL_DIR / "Isolator.kicad_sym").is_file(), reason="KiCad's libraries are not installed"
)
needs_kicad = engine(pytest.mark.skipif(engine_absent("kicad-cli"), reason="kicad-cli is not installed"))
CITES = {"mil-hdbk-454c": "table 69-I"}  # a barrier's source, as a project writes it
SOURCE = "a standard, clause 1, page 2"
TWO = {"mm": 2.0, "source": SOURCE}


def say(*args: object) -> tuple[int, str]:
    proc = subprocess.run(
        [sys.executable, str(CLI), *map(str, args)], capture_output=True, text=True, check=False
    )
    return proc.returncode, proc.stdout + proc.stderr


def project(folder: Path) -> types.SimpleNamespace:
    pcb = next(folder.glob("*.kicad_pcb"))
    return types.SimpleNamespace(pcb=pcb, dir=folder, name=pcb.stem)


# ------------------------------------------------------------------ copper drawn here, no engine


def box(x0: float, y0: float, x1: float, y1: float) -> list:
    return [[round(x * 1e6), round(y * 1e6)] for x, y in ((x0, y0), (x1, y0), (x1, y1), (x0, y1))]


def pour(net: str, layer: str, *rect: float, kind: str = "pour", ref: str = "") -> dict:
    return {"net": net, "what": f"a {kind}", "ref": ref, "kind": kind, "layers": {layer: [box(*rect)]}}


def part(**pads: str) -> dict:
    return {
        "face": "F.Cu",
        "pads": {n[1:]: [net] for n, net in pads.items()},
        "shell": "pSH" in pads,
        "body": box(8, 8, 12, 12),
        "of": "",
    }


def answer(
    items: list, walls: list = (), parts: dict | None = None, layers: tuple = ("F.Cu", "B.Cu")
) -> dict:
    """What the child gives for a board of 20 x 20 mm."""
    edge = {
        "what": "the board's edge",
        "ring": box(0, 0, 20, 20),
        "outline": True,
        "ref": "",
        "plated": False,
    }
    return {
        "copper": list(layers),
        "items": items,
        "walls": [edge, *walls],
        "footprints": parts or {},
        "exposed": [],
        "holes": [],
        "edge": [],
        "unfilled": [],
    }


def held(
    items: list,
    said: dict | None = None,
    entries: dict | None = None,
    cuts=(),
    crossing=(),
    unsaid=(),
    **more,
) -> dict:
    """1 barrier of 2 mm between A and B, held on drawn copper. The board is 1.6 mm thick."""
    row = {"a": {"nets": ["A"]}, "b": {"nets": ["B"]}, "clearance": TWO, **(said or {})}
    root = kicadgen.parse("(kicad_pcb (general (thickness 1.6)))")
    board = isolation.read_board(answer(items, **more), root)
    shells, _ = isolation.shell_nets(board, isolation.Declared(), {})
    read = {ref: holes.read_entry(ref, e) for ref, e in (entries or {}).items()}
    barrier = isolation.read_barrier("x", row)
    metal = isolation.fasteners(board, read, holes.Fab(None))
    metal += isolation.body_things(board, shells, barrier.clearance.mm)
    more = (list(cuts), frozenset(crossing), tuple(unsaid))
    return isolation.judge_barrier(barrier, board, metal, shells, read, *more)


A = pour("A", "F.Cu", 1, 1, 8, 19)


def hole(ref: str, x: float, y: float, r: float = 1.6, plated: bool = False) -> dict:
    ring = box(x - r, y - r, x + r, y + r)
    return {"what": f"the hole of {ref}", "ring": ring, "outline": False, "ref": ref, "plated": plated}


def test_a_gap_at_its_limit_holds_and_1_under_it_fails_with_its_document():
    assert held([A, pour("B", "F.Cu", 10, 1, 19, 19)])["failures"] == []
    fails = held([A, pour("B", "F.Cu", 9.9, 1, 19, 19)])["failures"]
    assert len(fails) == 1
    assert "F.Cu: A (a pour) is 1.900 mm from B (a pour)" in fails[0]
    assert f"under 2 mm of clearance ({SOURCE})" in fails[0]


def test_creepage_is_asked_beside_the_clearance_and_only_on_a_face():
    more = {"creepage": {"mm": 4.0, "source": SOURCE}}
    b = [pour("B", "F.Cu", 11, 1, 19, 19)]
    fails = held([A, *b], more)["failures"]
    assert len(fails) == 1 and "is 3.000 mm" in fails[0] and "under 4 mm of creepage" in fails[0]
    four = ("F.Cu", "In1.Cu", "In2.Cu", "B.Cu")
    inner = [pour("A", "In1.Cu", 1, 1, 8, 19), pour("B", "In1.Cu", 11, 1, 19, 19)]
    assert held(inner, more, layers=four)["failures"] == []


def test_a_slot_of_the_stated_width_lengthens_the_way_along_the_face():
    import creepage

    slot = creepage.Cut([(9.0, 0.5), (10.0, 0.5), (10.0, 19.5), (9.0, 19.5)], "a slot")
    items = [pour("A", "F.Cu", 1, 9, 8, 11), pour("B", "F.Cu", 11, 9, 19, 11)]
    creep = {"mm": 4.0, "source": SOURCE}
    assert len(held(items, {"creepage": creep}, cuts=[slot])["failures"]) == 1  # no width stated: not counted
    assert held(items, {"creepage": {**creep, "slot_mm": 1.0}}, cuts=[slot])["failures"] == []
    assert len(held(items, {"creepage": {**creep, "slot_mm": 1.5}}, cuts=[slot])["failures"]) == 1


def test_an_inner_layer_takes_the_laminate_s_distance_when_1_is_stated():
    four = ("F.Cu", "In1.Cu", "In2.Cu", "B.Cu")
    items = [pour("A", "In1.Cu", 1, 1, 8, 19), pour("B", "In1.Cu", 9, 1, 19, 19)]
    fails = held(items, layers=four)["failures"]
    assert len(fails) == 1 and "clearance, no laminate distance stated" in fails[0]
    assert held(items, {"laminate": {"mm": 0.4, "source": SOURCE}}, layers=four)["failures"] == []


def test_copper_over_copper_is_held_through_the_board():
    """A on the front over B on the back: 1.6 mm of board between them, whatever each face says alone."""
    items = [A, pour("B", "B.Cu", 1, 1, 8, 19)]
    fails = held(items)["failures"]
    assert any("F.Cu to B.Cu: A (a pour) is 1.600 mm from B (a pour) through the board" in f for f in fails)
    assert held(items, {"clearance": {"mm": 1.5, "source": SOURCE}})["failures"] == []


def test_the_way_round_the_edge_and_through_a_hole_is_held():
    """2 pours on 2 faces, 4 mm apart in the plane. A hole with no plating between them joins the faces: 1
    mm to its wall, 1.6 down it and 1 along the back."""
    items = [pour("A", "F.Cu", 5, 5, 7, 15), pour("B", "B.Cu", 11, 5, 15, 15)]
    said = {"clearance": {"mm": 3.8, "source": SOURCE}}
    assert held(items, said)["failures"] == []
    fails = held(items, said, walls=[hole("X", 9, 10, 1.0)])["failures"]
    assert (
        len(fails) == 1 and "F.Cu to B.Cu by way of the hole of X: A" in fails[0] and "3.600 mm" in fails[0]
    )
    # Both at the board's edge, 0.5 mm in: 0.5 + 1.6 + 0.5.
    items = [pour("A", "F.Cu", 0.5, 2, 6, 8), pour("B", "B.Cu", 0.5, 2, 6, 8)]
    fails = held(
        items, {"clearance": {"mm": 2.7, "source": SOURCE}, "laminate": {"mm": 0.4, "source": SOURCE}}
    )
    assert len(fails["failures"]) == 1 and "by way of the board's edge" in fails["failures"][0]


def test_a_conductor_of_neither_group_shortens_the_way():
    """1.2 mm to a strip of copper with no net and 0.6 mm from it: 1.8 of the 2 mm asked, though A and B
    stand 5 mm apart."""
    b = pour("B", "F.Cu", 13, 1, 19, 19)
    strip = pour("", "F.Cu", 9.2, 9, 12.4, 10)
    assert held([A, b])["failures"] == []
    fails = held([A, b, strip])["failures"]
    assert (
        len(fails) == 1
        and "by way of a pour with no net, in neither group" in fails[0]
        and "90 %" in fails[0]
    )
    assert held([A, b, pour("", "F.Cu", 9.2, 9, 11.9, 10)])["failures"] == []  # 1.2 and 1.1


CHASSIS = {"b": {"chassis": True}}
M3 = {"fastener": "M3", "front": "washer", "back": "insulated", "bond": "none"}


def test_a_fastener_is_chassis_out_to_the_metal_s_edge():
    """A washer of 7 mm on a screw of 3 against the wall, slid 0.19 mm on it, the drill 0.0508 off: 2.2408
    past the wall."""
    walls = [hole("H1", 13.6, 10)]  # its wall stands at 12
    near = pour("A", "F.Cu", 1, 1, 8, 19)
    assert (
        held([near], {**CHASSIS, "clearance": {"mm": 1.7, "source": SOURCE}}, {"H1": M3}, walls=walls)[
            "failures"
        ]
        == []
    )
    fails = held([near], CHASSIS, {"H1": M3}, walls=walls)["failures"]
    assert len(fails) == 1 and "is 1.759 mm from the fastener in H1" in fails[0]
    # The same hole with no fastener in it is no metal.
    empty = {"H1": {"fastener": "none", "why": "a peg"}}
    assert held([near], {"b": {"chassis": True, "edges": {"right": 0}}}, empty, walls=walls)["failures"] == []


def test_metal_at_an_edge_reaches_in_over_the_faces():
    said = {"b": {"chassis": True, "edges": {"left": 0}}}
    assert "the metal at the left edge" in held([A], said)["failures"][0]
    in3 = pour("A", "F.Cu", 3, 3, 8, 17)
    assert held([in3], said)["failures"] == []
    said = {"b": {"chassis": True, "edges": {"left": 1.5}}}
    assert "is 1.500 mm from the metal at the left edge" in held([in3], said)["failures"][0]


def test_a_shell_on_no_net_of_the_other_group_is_chassis_and_its_own_pads_are_not_held_to_it():
    pads = [
        pour("A", "F.Cu", 9, 9, 9.5, 9.5, kind="pad", ref="J1"),
        pour("A", "F.Cu", 5, 9, 9.5, 9.2, kind="track"),
    ]
    parts = {"J1": part(p1="A", pSH="SHIELD")}
    assert held(pads, CHASSIS, parts=parts)["failures"] == []
    fails = held([*pads, pour("A", "F.Cu", 1, 1, 7, 7)], CHASSIS, parts=parts)["failures"]
    assert len(fails) == 1 and "the shell of J1" in fails[0]
    # Tied to A it is A's own, until the barrier says it touches the chassis: then it is a bridge.
    parts = {"J1": part(p1="A", pSH="A")}
    said = {"b": {"chassis": True, "edges": {"right": 0}}}
    assert held(pads, said, parts=parts)["failures"] == []
    said["b"]["shells"] = ["J1"]
    fails = held(pads, said, parts=parts)["failures"]
    assert len(fails) == 1 and "J1 ties A (group a) to the chassis through the shell of J1" in fails[0]


def test_a_pin_s_track_is_let_out_from_under_its_shell_and_no_further():
    """The body lies over 8 to 12 mm, its pad 1 mm from the left side. A track straight out is the pin's
    way. 1 that runs on under the body, or along its side, is copper 0 mm from the chassis."""
    pad = pour("A", "F.Cu", 9, 9, 9.5, 9.5, kind="pad", ref="J1")
    parts = {"J1": part(p1="A", pSH="SHIELD")}

    def fails(*rect: float) -> list[str]:
        track = pour("A", "F.Cu", *rect, kind="track")
        got = held([pad, track], CHASSIS, parts=parts)
        assert any("left out as a pin's way out" in ln for ln in got["lines"]) != bool(got["failures"])
        return got["failures"]

    assert fails(5, 9, 9.5, 9.2) == []
    assert "A (a track) is 0.000 mm from the shell of J1" in fails(9, 9, 9.2, 11.9)[0]
    assert "from the shell of J1" in fails(7.5, 1, 7.7, 19)[0]


def test_each_part_across_the_barrier_is_named_or_fails():
    items = [A, pour("B", "F.Cu", 12, 1, 19, 19)]
    parts = {"C1": part(p1="A", p2="B")}
    fails = held(items, parts=parts)["failures"]
    assert len(fails) == 1
    assert "C1 has pads on A (group a) and on B (group b), and `bridges` does not name it" in fails[0]
    named = {"bridges": {"C1": {"why": "noise", "rating": "Y2, 300 V", "source": SOURCE}}}
    got = held(items, named, parts=parts)
    assert got["failures"] == [] and "C1 bridges it: noise, rated Y2, 300 V" in got["line"]
    assert "C1 joins nothing across the barrier" in held(items, named)["failures"][0]


def test_a_fastener_bonded_to_a_net_of_the_other_group_is_a_bridge():
    walls = [hole("H1", 13, 10, plated=True)]
    fails = held([A], CHASSIS, {"H1": {**M3, "bond": "A"}}, walls=walls)["failures"]
    assert len(fails) == 1 and "H1 ties A (group a) to the chassis through the fastener in H1" in fails[0]


def test_a_net_of_neither_group_between_2_parts_is_a_bridge_too():
    parts = {"R1": part(p1="A", p2="MID"), "R2": part(p1="MID", p2="B")}
    fails = held([A, pour("B", "F.Cu", 12, 1, 19, 19)], parts=parts)["failures"]
    assert len(fails) == 1
    assert "MID: in neither group, and joined to group a by R1 and to group b by R2" in fails[0]


def test_a_net_a_part_joins_to_1_group_is_named_until_it_is_in_a_group():
    """After 1 resistor the line is still the line. Its net was in no group, and ran 0.2 mm from the other
    side with the barrier held."""
    items = [A, pour("LX", "F.Cu", 9, 1, 11.8, 19), pour("B", "F.Cu", 12, 1, 19, 19)]
    apart = [A, pour("B", "F.Cu", 12, 1, 19, 19)]
    parts = {"R8": part(p1="A", p2="LX")}
    for copper in (items, apart):
        [line] = held(copper, parts=parts)["not_judged"]
        assert line.startswith("isolation x not judged: LX: in neither group, and R8 joins it to group a")
    assert held(apart, {"a": {"nets": ["A", "LX"]}}, parts=parts)["not_judged"] == []
    # A part some barrier of the project names as its bridge is where a circuit ends.
    assert held(apart, parts=parts, crossing=["R8"])["not_judged"] == []


def test_a_part_whose_pads_have_no_number_is_a_bridge_like_any_other():
    unnumbered = {**part(), "pads": {"": ["A", "B"]}}
    fails = held([A, pour("B", "F.Cu", 12, 1, 19, 19)], parts={"R8": unnumbered})["failures"]
    assert len(fails) == 1 and "R8 has pads on A (group a) and on B (group b)" in fails[0]


def test_a_group_with_no_metal_was_not_measured_and_fails():
    """`chassis` on a board with no fastener, no shell and no edge: the line said held, and nothing was."""
    got = held([A], CHASSIS)
    assert (
        len(got["failures"]) == 1
        and "group b, the chassis, holds no copper and no metal" in got["failures"][0]
    )
    walls = [hole("H1", 16, 10)]
    got = held([A], CHASSIS, {"H1": M3}, walls=walls, unsaid=["SCR1"])
    assert got["failures"] == [] and got["line"].startswith("isolation x: not judged: ")
    assert "whether a screw of the chassis goes through SCR1: write its entry" in got["not_judged"][0]
    assert held([A, pour("B", "F.Cu", 12, 1, 19, 19)], unsaid=["SCR1"])["not_judged"] == []


def test_a_bridge_s_own_pads_are_held_to_the_barrier_or_to_what_is_said_of_them():
    items = [
        pour("A", "F.Cu", 5, 9, 6, 10, kind="pad", ref="C1"),
        pour("B", "F.Cu", 7, 9, 8, 10, kind="pad", ref="C1"),
    ]
    parts = {"C1": part(p1="A", p2="B")}
    row = {"why": "noise", "rating": "Y2", "source": SOURCE}
    assert "is 1.000 mm from B" in held(items, {"bridges": {"C1": row}}, parts=parts)["failures"][0]
    row["pads"] = {"mm": 0.9, "source": SOURCE}
    assert held(items, {"bridges": {"C1": row}}, parts=parts)["failures"] == []
    row["pads"] = {"mm": 1.2, "source": SOURCE}
    fails = held(items, {"bridges": {"C1": row}}, parts=parts)["failures"]
    assert len(fails) == 1 and "under the 1.2 mm its pads are said to keep" in fails[0]


def test_a_group_takes_names_patterns_and_the_rest():
    items = [
        A,
        pour("/L_1", "F.Cu", 1, 1, 8, 19),
        pour("B", "F.Cu", 12, 1, 19, 19),
        pour("/C", "B.Cu", 12, 1, 19, 19),
    ]
    got = held(items, {"a": {"nets": ["A", "L_*"]}, "b": {"nets": ["*"]}})
    assert got["failures"] == [] and "A, L_1 against B, C" in got["line"]
    assert "`GONE` is no net of the board" in held(items, {"a": {"nets": ["GONE"]}})["failures"][0]
    assert "A: in both groups" in held(items, {"b": {"nets": ["A"]}})["failures"][0]
    # GND is a net of its own beside /GND, and a board may hold 1 on each side.
    items = [pour("GND", "F.Cu", 1, 1, 8, 19), pour("/GND", "F.Cu", 12, 1, 19, 19)]
    got = held(items, {"a": {"nets": ["GND"]}, "b": {"nets": ["/GND"]}})
    assert got["failures"] == [] and got["layers"]["F.Cu"]["least"] is None


# ------------------------------------------------------------------ mounting.json


@pytest.mark.parametrize(
    ("change", "said"),
    [
        ({"clearance": {"mm": 2}}, "clearance: says no source"),
        ({"clearance": {"mm": 2, "source": " "}}, "clearance: source: a text is asked"),
        ({"clearance": {"mm": 0, "source": "x"}}, "a barrier of 0 mm keeps nothing apart"),
        ({"clearance": {"mm": True, "source": "x"}}, "a number of mm is asked, not True"),
        ({"creepage": {"mm": 1, "source": "x"}}, "1 mm is under the clearance, 2 mm"),
        ({"clearance": {**TWO, "volts": "300"}}, "volts: a number of volts, or a list of them, is asked"),
        ({"creep": TWO}, "no key creep; the keys are a, b, clearance, creepage, laminate, bridges"),
        ({"a": {}}, 'names no nets and is no chassis: write "nets"'),
        ({"a": {"nets": []}}, "a list of 1 name or more is asked"),
        ({"b": {"nets": ["B"], "edges": {"left": 1}}}, 'write "chassis": true beside them'),
        ({"b": {"chassis": True, "edges": {"north": 1}}}, "edges: no side north"),
        ({"a": {"chassis": True}, "b": {"chassis": True}}, "both groups are the chassis"),
        ({"bridges": {"C1": {"why": "noise"}}}, "bridges: C1: says no rating, source"),
    ],
)
def test_a_barrier_that_says_too_little_is_refused_with_what_to_write(change, said):
    row = {"a": {"nets": ["A"]}, "b": {"nets": ["B"]}, "clearance": TWO, **change}
    with pytest.raises(isolation.Refusal, match=re.escape(said)):
        isolation.read_barrier("x", row)


def test_the_hole_check_reads_the_same_file_and_refuses_a_key_of_neither(tmp_path):
    file = tmp_path / "mounting.json"
    file.write_text(json.dumps({"barriers": {}}), encoding="utf-8")
    assert holes.read_project(tmp_path) == ({}, [])
    file.write_text(json.dumps({"holes": {}, "barrier": {}}), encoding="utf-8")
    assert "no key barrier; the keys are holes, barriers, bodies" in holes.read_project(tmp_path)[1][0]


def test_a_shell_in_a_connector_s_facts_names_its_pads_and_its_page():
    source = {
        "document": "d", "url": "https://example.com/d.pdf", "sha256": "0" * 64, "read": "2026-12-24",
        "second_reader": "no",
    }  # fmt: skip
    row = {"kind": "connector", "source": source, "mpn": "X1", "shell": {"pads": ["5"], "page": 2}}
    assert ratings._facts("f", row).data["shell"]["pads"] == ["5"]
    with pytest.raises(ratings.Refusal, match="shell"):
        ratings._facts("f", {**row, "shell": {"pads": ["5"]}})


# ------------------------------------------------------------------ the edge


def test_copper_at_the_edge_is_measured_on_every_layer_beside_the_fab_s_distance_and_not_judged_here():
    """The failure for copper at the outline is `edge-hole copper-edge`'s: 1 fault prints 1 line."""
    names = ["F.Cu", "In1.Cu", "In2.Cu", "B.Cu"]
    rows = [{"layer": "In1.Cu", "net": "GND", "what": "the pour", "mm": 0.19, "at": [0, 0]}]
    for fab, mm in ((None, 0.2), ("jlcpcb-2layer", 0.2), ("pcbway-standard", 0.25)):
        assert isolation.edge_least(rows, names, holes.Fab(fab)) == {
            "In1.Cu": {"least": 0.19, "net": "GND", "limit": mm}
        }, fab


def test_a_pad_that_belongs_at_the_edge_is_left_out_of_the_least():
    row = {"net": "GND", "what": "pad TP8.1", "mm": 0.0, "at": [0, 0], "rim": True}
    rows = [
        {**row, "layer": "F.Cu"},
        {**row, "layer": "B.Cu"},
        {**row, "layer": "F.Cu", "what": "pad J1.2", "mm": 0.5, "rim": False},
    ]
    assert isolation.edge_least(rows, ["F.Cu", "B.Cu"], holes.Fab(None)) == {
        "F.Cu": {"least": 0.5, "net": "GND", "limit": 0.2}
    }


def test_a_barrier_s_source_and_its_bridge_s_name_a_document():
    """`x` stood behind a clearance, and a rating of 5000 V had `no datasheet` for its source."""
    known = "MIL-HDBK-454C, table 69-I"
    row = {"a": {"nets": ["A"]}, "b": {"nets": ["B"]}, "clearance": {"mm": 2.0, "source": known}}
    declared = isolation.Declared([isolation.read_barrier("x", row)])
    assert isolation.unsourced(declared, ROOT) == []
    row["bridges"] = {"U1": {"why": "light", "rating": "5000 V", "source": "no datasheet stands behind it"}}
    row["creepage"] = {"mm": 3.0, "source": "x"}
    declared = isolation.Declared([isolation.read_barrier("x", row)], {"J1": {"source": "a drawing"}})
    lines = isolation.unsourced(declared, ROOT)
    assert [ln.split(" not judged")[0] for ln in lines] == ["x: creepage", "x: bridges: U1", "bodies: J1"]
    assert "rules/references/index.json" in lines[0]


def test_a_rule_file_of_the_project_s_own_gives_its_own_distance(tmp_path):
    rules = tmp_path / "own.kicad_dru"
    rules.write_text(
        '(version 1)\n(rule "edge"\n\t(constraint edge_clearance (min 0.4mm))\n)\n', encoding="utf-8"
    )
    fab = holes.fab_of(str(rules), ["F.Cu", "B.Cu"])
    limit = fab.edge("F.Cu", 2)
    assert (limit.mm, limit.known) == (0.4, True)


# ------------------------------------------------------------------ the fixtures

FAULTS = {
    "inner": [
        "isolation line to logic: In1.Cu: PGND (the pour) is 1.000 mm from GND (the pour) at (132.00, ",
        "isolation 0 V to chassis: by way of GND, in neither group, the gaps from LINE, PGND to the chassis "
        "add up to 67 % of the 1.5 mm asked",
    ],
    "bridge": [
        "isolation line to logic: C1 has pads on PGND (group a) and on GND (group b), and `bridges` does not "
        "name it",
        "warning: isolation 0 V to chassis not judged: GND: in neither group, and C1 joins it to group a",
    ],
    # Copper at the outline is edge-hole's to fail (tools/edgeparts.py): the isolation check adds no line.
    "edge": ["edge-hole copper-edge: pour of net GND on In2.Cu near "],
    "shell": [
        "shell J5: F.Cu: copper of SIG (track at (115.00, 120.00)) is bare of solder mask at (130.00, "
        "120.00), under the metal body of J5, which is on GND"
    ],
}


def test_the_fixtures_distances_are_the_table_s():
    pack = json.loads((ROOT / "rules" / "board" / "mil-hdbk-454c-g69.json").read_text(encoding="utf-8"))
    for said, volts, key in ((barrier_board.FUSED, 300, "B"), (barrier_board.LIMITED, 150, "A")):
        for table, row in (("clearance", key), ("creepage", f"{key} I")):
            rows = {r["volts"][1]: r["mm"] for r in pack[table]["rows"]}
            assert said["mm"] == rows[volts][row], (table, key)


@needs_kicad
def test_pass_barrier_holds_both_barriers(tmp_path):
    code, text = say("drc", BOARDS / "pass-barrier", "--out", tmp_path)
    assert code == 0, text
    assert "isolation: 2 barriers, 0 fail, 0 not judged" in text
    # With --strict the board is red on 3 lines of other checks, each about U1: KiCad's Isolator:PC817
    # names no pin, and no drawing of the package is held. None is a line of the isolation check.
    warned = [ln.strip()[2:] for ln in text.splitlines() if ln.startswith("       - ")]
    heads = ("warning: return path not judged: ", "warning: footprint-drawing: ", "warning: decoupling: ")
    assert len(warned) == 3, warned
    assert all(w.startswith(h) and "U1" in w for w, h in zip(warned, heads, strict=True)), warned
    lines = [ln.strip() for ln in text.splitlines() if ln.strip().startswith("isolation ")]
    assert lines[0].startswith("isolation line to logic: held: LINE, PGND against GND, SIG: F.Cu ")
    chassis = next(ln for ln in lines if ln.startswith("isolation 0 V to chassis: held"))
    assert all(float(got) >= 1.5 for got in re.findall(r"Cu ([\d.]+) \(least 1\.5\)", chassis))
    assert len(re.findall(r"\(least 1\.5\)", chassis)) == 4


@needs_kicad
@pytest.mark.parametrize("variant", sorted(FAULTS))
def test_each_faulty_board_fails_and_kicad_finds_nothing(variant, tmp_path):
    code, text = say("drc", BOARDS / f"fail-barrier-{variant}", "--out", tmp_path)
    assert code == 1, text
    assert "0 errors, 0 warnings (0 unconnected, 0 parity)" in text
    # The lines of the isolation check, and edge-hole's for copper at the outline. The checks that ask for
    # a part number or a pin's name (footprint-drawing, return path, decoupling) warn of U1 and J5 too.
    own = ("isolation ", "shell ", "warning: isolation ", "warning: shell ", "edge-hole copper-edge")
    fails = [ln.strip()[2:] for ln in text.splitlines() if ln.startswith("       - ")]
    fails = [ln for ln in fails if ln.startswith(own)]
    assert len(fails) == len(FAULTS[variant]), fails
    for got, asked in zip(fails, FAULTS[variant], strict=True):
        assert got.startswith(asked)


@needs_libs
@needs_kicad
def test_the_fixtures_are_what_their_script_writes(tmp_path):
    for variant in barrier_board.VARIANTS:
        barrier_board.write(variant, tmp_path / variant)
        made = {p.name for p in barrier_board.folder(variant).iterdir() if p.is_file()}
        assert made == {p.name for p in (tmp_path / variant).iterdir() if p.is_file()}, variant
        for name in made - {"barrier.kicad_pcb"}:  # the fill's own points are KiCad's version's
            kept = (barrier_board.folder(variant) / name).read_bytes()
            assert (tmp_path / variant / name).read_bytes() == kept, (variant, name)


@needs_kicad
def test_an_unfilled_pour_reaches_the_gate_and_fails_strict(tmp_path):
    folder = tmp_path / "b"
    shutil.copytree(BOARDS / "pass-barrier", folder, ignore=shutil.ignore_patterns("build"))
    pcb = folder / "barrier.kicad_pcb"
    root = kicadgen.parse(pcb.read_text(encoding="utf-8"))
    for zone in kicadgen.children(root, "zone"):
        kicadgen.remove_children(zone, {"filled_polygon"})
    pcb.write_text(kicadgen.dumps(root), encoding="utf-8")
    got = isolation.gate(project(folder), False, None)
    unfilled = [w for w in got["warnings"] if "is not filled, so its distance to a barrier is not known" in w]
    assert len(unfilled) == 8, got["warnings"]  # PGND and GND, each on 4 layers
    assert isolation.gate(project(folder), True, None)["red"]
    # A board with no barrier has nothing the fill could change here: copper at its edge is edge-hole's.
    bare = tmp_path / "e"
    shutil.copytree(BOARDS / "fail-barrier-edge", bare, ignore=shutil.ignore_patterns("build"))
    pcb = bare / "barrier.kicad_pcb"
    root = kicadgen.parse(pcb.read_text(encoding="utf-8"))
    for zone in kicadgen.children(root, "zone"):
        kicadgen.remove_children(zone, {"filled_polygon"})
    pcb.write_text(kicadgen.dumps(root), encoding="utf-8")
    assert isolation.gate(project(bare), True, None)["warnings"] == []


@needs_kicad
def test_a_body_the_project_names_is_metal_and_a_wrong_pad_is_told(tmp_path):
    """J5 with its shell on a pad its footprint lacks, and a body of a part the board lacks."""
    folder = tmp_path / "b"
    shutil.copytree(BOARDS / "fail-barrier-shell", folder, ignore=shutil.ignore_patterns("build"))
    said = {
        "bodies": {
            "J3": {"source": SOURCE},
            "J5": {"pads": ["S9"], "source": SOURCE},
            "J9": {"source": SOURCE},
        }
    }
    (folder / "mounting.json").write_text(json.dumps(said), encoding="utf-8")
    fails = isolation.check(project(folder), None)["failures"]
    assert "shell J5: pad S9, said to be its shell's, is no pad of its footprint" in fails
    assert "shell mounting.json bodies: J9 is no part of the board" in fails


@needs_kicad
def test_2_footprints_of_1_reference_and_text_on_copper_do_not_hide_a_bridge(tmp_path):
    """A resistor REF** across the strip and a fiducial REF** after it in the file: the table of parts was
    keyed by the reference, and the last took the first one's place. And a part's Value on copper in the
    strip, which KiCad keeps apart from its drawings."""
    folder = tmp_path / "b"
    shutil.copytree(BOARDS / "pass-barrier", folder, ignore=shutil.ignore_patterns("build"))
    pcb = folder / "barrier.kicad_pcb"
    whole = pcb.read_text(encoding="utf-8").rstrip().removesuffix(")")

    def footprint(k: int, at: str, *nodes: str, layer: str = "F.Fab") -> str:
        effects = "(effects (font (size 1 1) (thickness 0.15)))"
        return (
            f'(footprint "Own:R" (layer "F.Cu") (uuid "00000000-0000-4000-8000-00000000000{k}") (at {at}) '
            f'(property "Reference" "REF**" (at 0 0 0) (layer "F.Fab") {effects}) '
            f'(property "Value" "LINE IN" (at 0 0 0) (layer "{layer}") {effects}) {" ".join(nodes)})\n'
        )

    pads = [
        f'(pad "{n}" smd rect (at {x} 0) (size 1 1) (layers "F.Cu" "F.Mask") (net "{net}"))'
        for n, x, net in ((1, -4, "PGND"), (2, 4, "GND"))
    ]
    pcb.write_text(whole + footprint(1, "130 134", *pads) + footprint(2, "150 104") + ")\n", encoding="utf-8")
    fails = isolation.check(project(folder), None)["failures"]
    assert any("REF** at (130, 134) has pads on PGND (group a) and on GND (group b)" in ln for ln in fails)
    pcb.write_text(whole + footprint(1, "130 134", layer="F.Cu") + ")\n", encoding="utf-8")
    fails = isolation.check(project(folder), None)["failures"]
    assert any("by way of a drawing or a text of REF** with no net" in ln for ln in fails), fails


@needs_kicad
def test_a_shell_with_no_body_drawn_is_not_judged(tmp_path):
    folder = tmp_path / "b"
    shutil.copytree(BOARDS / "fail-barrier-edge", folder, ignore=shutil.ignore_patterns("build"))
    pcb = folder / "barrier.kicad_pcb"
    can = (
        '(footprint "Own:Can" (layer "F.Cu") (uuid "00000000-0000-4000-8000-000000000009") (at 130 110) '
        '(property "Reference" "J8" (at 0 0 0) (layer "F.Fab") (effects (font (size 1 1)))) '
        '(pad "SH" smd rect (at 0 0) (size 2 2) (layers "F.Cu" "F.Mask")))\n'
    )
    pcb.write_text(pcb.read_text(encoding="utf-8").rstrip().removesuffix(")") + can + ")\n", encoding="utf-8")
    found = isolation.check(project(folder), None)["not_judged"]
    assert len(found) == 1 and found[0].startswith("shell not judged: J8 has a metal body and its footprint")
    assert "Fab layer" in guide.hint("drc", found[0])[0]


@needs_kicad
def test_an_isolation_check_that_does_not_run_is_red(monkeypatch):
    def gone(*_):
        raise kicadchild.Missing("KiCad's Python is not found")

    monkeypatch.setattr(kicadchild, "run", gone)
    said = isolation.gate(project(BOARDS / "pass-barrier"), False, None)
    assert said["red"] and said["failures"] == ["isolation check not run: KiCad's Python is not found"]


@needs_kicad
def test_inspect_isolation_prints_the_same_lines():
    code, text = say("inspect", "isolation", BOARDS / "fail-barrier-edge")
    assert code == 0 and "edge: In2.Cu 0.0" in text and "isolation: 0 barriers, 0 fail" in text
    code, text = say("inspect", "isolation", BOARDS / "pass-barrier", "--json")
    assert code == 0 and [b["name"] for b in json.loads(text)["barriers"]] == list(barrier_board.BARRIERS)


def test_next_answers_each_line_of_the_check():
    for variant, lines in FAULTS.items():
        for line in lines if variant != "edge" else ():
            assert '"Isolation"' in guide.hint("drc", line.removeprefix("warning: "))[1], line
    assert "`bridges`" in guide.hint("drc", FAULTS["bridge"][0])[0]
    assert "put a net" in guide.hint("drc", FAULTS["bridge"][1].removeprefix("warning: "))[0].lower()
    assert (
        "the entry of each screw"
        in guide.hint(
            "drc", "isolation x: group b, the chassis, holds no copper and no metal, so nothing was measured"
        )[0]
    )
    assert (
        "workcenter fetch"
        in guide.hint("drc", "isolation x: clearance not judged: the source 'x' names no document")[0]
    )
    assert "Fill the zones" in guide.hint("drc", "isolation not judged: the pour of GND")[0]


@needs_libs
def test_a_design_writes_its_barriers_beside_its_holes(tmp_path):
    d = kicadgen.Design(name="t", namespace=barrier_board.uuid.UUID(int=9))
    d.isolation = {"holes": {}}
    with pytest.raises(ValueError, match="`holes` is what mounting_hole\\(\\) writes"):
        d.write(tmp_path)
    d.isolation = {"barriers": {"x": {}}}
    d.write(tmp_path)
    assert json.loads((tmp_path / "mounting.json").read_text(encoding="utf-8")) == {"barriers": {"x": {}}}
