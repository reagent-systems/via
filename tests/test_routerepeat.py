"""Tests for a route an agent can repeat and act on: FreeRouting 1.9.0's choices fixed on its command
line, so 1 board routes to 1 session; net classes a design states in a few lines (`Design.net_class`),
the router's or drawn by hand; and the list of the nets a route left open, each with a likely cause the
design can change (`Design.why_open`).

The engine tests route small boards with FreeRouting and skip when it or KiCad is absent.
"""

from __future__ import annotations

import json
import shutil
import subprocess
import sys
import uuid
from pathlib import Path

import pytest
from conftest import engine, router_absent

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools"))
import kicadgen  # noqa: E402
import routers  # noqa: E402

CLI = ROOT / "tools" / "workcenter"
LIBS = kicadgen.SYMBOL_DIR / "Device.kicad_sym"
JAR = Path("/opt/workcenters/ee/freerouting/freerouting.jar")

needs_libs = pytest.mark.skipif(not LIBS.is_file(), reason="KiCad symbol libraries are not installed")
needs_kicad = engine(
    pytest.mark.skipif(shutil.which("kicad-cli") is None, reason="kicad-cli is not installed")
)
needs_router = engine(
    pytest.mark.skipif(
        not JAR.is_file() or bool(router_absent()), reason=router_absent() or "FreeRouting is not installed"
    )
)

R0402 = "Resistor_SMD:R_0402_1005Metric"
R0603 = "Resistor_SMD:R_0603_1608Metric"


def run_design(folder: Path, out: Path, *args: object) -> tuple[int, dict]:
    proc = subprocess.run(
        [
            sys.executable,
            str(CLI),
            "--json",
            "design",
            str(folder / "design.py"),
            "--route",
            "--out",
            str(out),
        ]
        + [str(a) for a in args],
        capture_output=True,
        text=True,
        check=False,
    )
    return proc.returncode, (json.loads(proc.stdout) if proc.stdout.strip() else {"stderr": proc.stderr})


def design_file(folder: Path, builder: str) -> None:
    (folder / "design.py").write_text(
        "import sys\n"
        f"sys.path.insert(0, {str(ROOT / 'tests')!r})\n"
        f"from test_routerepeat import {builder} as build\n",
        encoding="utf-8",
    )


# ------------------------------------------------------------------ the router's choices


def test_freerouting_190s_choices_are_on_its_command_line_and_its_settings_are_the_routes_own(
    tmp_path, monkeypatch
):
    """FreeRouting 1.9.0 reads freerouting.json from java.io.tmpdir (/tmp, shared by every run) before
    its arguments: threads, item order and update strategy. The command names each (`-mt 1`,
    `-is prioritized`, `-us greedy`) and points java.io.tmpdir at the route's own folder; `--threads 3`
    is still `-mt 3`."""
    monkeypatch.setenv("FREEROUTING_JAR", str(tmp_path / "freerouting.jar"))
    monkeypatch.setenv("JAVA", "java")
    monkeypatch.setenv("DISPLAY", ":0")
    fr = routers.get("freerouting")
    cmd = fr.command(tmp_path / "b.dsn", tmp_path / "b.ses", 60, 0, tmp_path)
    assert cmd[1] == f"-Djava.io.tmpdir={tmp_path / 'freerouting-settings'}" and cmd[2] == "-jar"
    assert cmd[cmd.index("-mt") + 1] == "1"
    assert cmd[cmd.index("-is") + 1] == "prioritized" and cmd[cmd.index("-us") + 1] == "greedy"
    three = fr.command(tmp_path / "b.dsn", tmp_path / "b.ses", 60, 3, tmp_path)
    assert three[three.index("-mt") + 1] == "3" and three.count("-mt") == 1
    assert fr.repeatable()


def test_a_class_routed_by_hand_is_named_to_the_router_and_a_router_without_the_option_refuses(
    tmp_path, monkeypatch
):
    """`-inc A,B` names the classes FreeRouting 1.9.0 leaves alone (StartupOptions, `-inc`, split at
    commas). FreeRouting 2.5.0 is not given one it has not been shown to read: refused before a run."""
    monkeypatch.setenv("FREEROUTING_JAR", str(tmp_path / "freerouting.jar"))
    monkeypatch.setenv("JAVA", "java")
    monkeypatch.setenv("DISPLAY", ":0")
    cmd = routers.get("freerouting").command(
        tmp_path / "b.dsn", tmp_path / "b.ses", 60, 0, tmp_path, ("A", "B")
    )
    assert cmd[cmd.index("-inc") + 1] == "A,B"
    assert "-inc" not in routers.get("freerouting").command(
        tmp_path / "b.dsn", tmp_path / "b.ses", 60, 0, tmp_path
    )
    with pytest.raises(ValueError, match="cannot leave a net class alone"):
        routers.get("freerouting2").command(tmp_path / "b.dsn", tmp_path / "b.ses", 60, 0, tmp_path, ("A",))
    assert not routers.get("freerouting2").repeatable()


# ------------------------------------------------------------------ net classes


def classed() -> kicadgen.Design:
    d = kicadgen.Design(name="classed", namespace=uuid.UUID(int=4242), outline=(100.0, 100.0, 120.0, 110.0))
    d.add(
        "R1", "Device:R", "1k", R0603, sch_at=(30, 30), pcb_at=(105.0, 105.0), nets={"1": "VIN", "2": "SIG"}
    )
    d.add(
        "R2", "Device:R", "1k", R0603, sch_at=(40, 30), pcb_at=(115.0, 105.0), nets={"1": "VIN", "2": "SIG"}
    )
    return d


@needs_libs
def test_a_net_class_takes_the_boards_own_values_where_it_names_none():
    d = classed()
    d.net_class("Power", ["VIN"], width=0.5)
    assert d.net_classes["Power"] == {
        "width": 0.5,
        "clearance": d.clearance,
        "via": d.via_size,
        "via_drill": d.via_drill,
        "nets": ["VIN"],
    }
    d.net_class("Probe", ["SIG"], route="hand")
    assert d.net_classes["Probe"]["route"] == "hand" and d.hand_classes() == ("Probe",)
    assert d.class_of("/SIG")["name"] == "Probe"


@needs_libs
@pytest.mark.parametrize(
    ("args", "said"),
    [
        (("Default", ["VIN"]), "not Default"),
        (("Two words", ["VIN"]), "letters, digits"),
        (("Power", "VIN"), "list of net names"),
        (("Power", ["VIN"], {"route": "maybe"}), "route='hand'"),
        (("Power", ["VIN"], {"width": 0}), "width 0 is not above 0"),
        (("Power", ["VIN"], {"via": 0.4, "via_drill": 0.4}), "not below via"),
    ],
)
def test_a_net_class_the_router_could_not_take_is_refused(args, said):
    d = classed()
    name, nets, *kw = args
    with pytest.raises(ValueError, match=said):
        d.net_class(name, nets, **(kw[0] if kw else {}))


@needs_libs
def test_a_net_is_in_1_class_and_a_class_naming_no_net_a_part_has_is_said():
    d = classed()
    d.net_class("Power", ["VIN"], width=0.5)
    with pytest.raises(ValueError, match="VIN already in class Power"):
        d.net_class("Wide", ["VIN"], width=0.8)
    d.net_class("Probe", ["SGI"], route="hand")
    assert d.class_notes() == ["class Probe names SGI, which no part has"]


@needs_libs
def test_each_class_reaches_the_dsn_with_its_rule_and_its_via_and_the_project_with_its_pattern():
    """Classes of 10 lines in place of tracks: the DSN's network holds 1 class per net_class with its
    width, clearance and via (0.1 um units), and the project file the same class for KiCad's DRC."""
    d = classed()
    d.net_class("Power", ["VIN"], width=0.5, clearance=0.25, via=0.8, via_drill=0.4)
    d.net_class("Probe", ["SIG"], route="hand")
    dsn = d.dsn()
    assert '(class Power "/VIN"\n      (circuit (use_via "Via[0-1]_800:400_um"))\n' in dsn
    assert "(rule (width 5000) (clearance 2500))" in dsn
    assert '(class Probe "/SIG"' in dsn and '(class kicad_default "" \n' in dsn
    assert '(padstack "Via[0-1]_800:400_um"' in dsn
    project = json.loads(d.project())
    classes = {c["name"]: c for c in project["net_settings"]["classes"]}
    assert classes["Power"]["track_width"] == 0.5 and classes["Power"]["via_diameter"] == 0.8
    patterns = {p["pattern"]: p["netclass"] for p in project["net_settings"]["netclass_patterns"]}
    assert patterns == {"/VIN": "Power", "/SIG": "Probe"}


# ------------------------------------------------------------------ why a net stayed open


def drc_open(*pairs: tuple[str, tuple[str, str, float, float], tuple[str, str, float, float]]) -> dict:
    """A DRC report's unconnected items as kicad-cli writes them: each end `Pad N [NET] of REF on F.Cu`."""
    items = []
    for net, *ends in pairs:
        items.append(
            {
                "items": [
                    {"description": f"Pad {pad} [{net}] of {ref} on F.Cu", "pos": {"x": x, "y": y}}
                    for ref, pad, x, y in ends
                ]
            }
        )
    return {"unconnected_items": items}


@needs_libs
def test_why_open_names_a_class_routed_by_hand():
    d = classed()
    d.net_class("Probe", ["SIG"], route="hand")
    rows = d.why_open(drc_open(("/SIG", ("R1", "2", 105.8, 105.0), ("R2", "2", 115.8, 105.0))))
    assert rows == [
        {
            "net": "SIG",
            "open": 1,
            "ends": ["R1.2", "R2.2"],
            "mm": 10.0,
            "cause": "class Probe is routed by hand: draw it with d.track and d.via",
        }
    ]


@needs_libs
def test_why_open_names_a_class_too_wide_for_the_pad_with_the_width_that_fits():
    """R_0402: pads 0.54 mm wide, 1.02 mm apart. A 2 mm track keeps 0.2 mm from the other pad nowhere
    on the pad: the farthest spot is 1.02 mm from it, and 2 x (1.02 - 0.2) = 1.64 mm fits."""
    d = classed()
    d.add(
        "R3", "Device:R", "1k", R0402, sch_at=(50, 30), pcb_at=(110.0, 108.0), nets={"1": "WIDE", "2": "NA"}
    )
    d.add(
        "R4", "Device:R", "1k", R0402, sch_at=(60, 30), pcb_at=(114.0, 108.0), nets={"1": "WIDE", "2": "NB"}
    )
    d.net_class("Fat", ["WIDE"], width=2.0)
    a, b = d.pad_at("R3", "1"), d.pad_at("R4", "1")
    [row] = d.why_open(drc_open(("/WIDE", ("R3", "1", *a), ("R4", "1", *b))))
    assert row["cause"] == (
        "class Fat's 2 mm track does not fit at R3.1: 1.64 mm fits beside its neighbours; narrow the class "
        "or give the pad its own"
    )


@needs_libs
def test_why_open_names_the_copper_that_walls_a_pad_in_and_the_nets_across_the_only_lanes():
    d = classed()
    ring = [(103.6, 103.9), (106.4, 103.9), (106.4, 106.1), (103.6, 106.1), (103.6, 103.9)]
    d.track("GUARD", ring, "F.Cu")
    d.track("GUARD", ring, "B.Cu")
    rows = d.why_open(
        drc_open(("/VIN", ("R1", "1", *d.pad_at("R1", "1")), ("R2", "1", *d.pad_at("R2", "1"))))
    )
    assert rows[0]["cause"].startswith("R1.1 is walled in: every way out within 1 mm meets GUARD, SIG; ")
    d = classed()
    for layer in ("F.Cu", "B.Cu"):
        d.track("WALL", [(110.0, 100.2), (110.0, 109.8)], layer)
    [row] = d.why_open(
        drc_open(("/VIN", ("R1", "1", *d.pad_at("R1", "1")), ("R2", "1", *d.pad_at("R2", "1"))))
    )
    assert row["cause"] == (
        "no lane: the line between the ends meets other nets' copper on every layer (WALL); place the "
        "parts nearer or leave a lane"
    )
    d = classed()
    d.track("WALL", [(110.0, 100.2), (110.0, 109.8)], "F.Cu")
    [row] = d.why_open(
        drc_open(("/VIN", ("R1", "1", *d.pad_at("R1", "1")), ("R2", "1", *d.pad_at("R2", "1"))))
    )
    # Placement first: the tool's own words lead back to rules, not to a hand track.
    # A seed is the version before's routed board: the words say so, since a first route has none.
    assert row["cause"] == (
        "the router gave up with room left: route again with --seed <the version before's routed board>, "
        "where there is one; if it stays open, give R1 and R2 room or turn them (rules.margin, "
        "rules.rotations, a near rule) and place again; draw it with d.track only where no placement "
        "holds it"
    )
    # FreeRouting's route where Tracewright is installed: --router auto first, which hands the board to
    # it after FreeRouting, and no seed (auto hands none).
    [row] = d.why_open(
        drc_open(("/VIN", ("R1", "1", *d.pad_at("R1", "1")), ("R2", "1", *d.pad_at("R2", "1")))),
        auto=True,
    )
    assert row["cause"].startswith(
        "the router gave up with room left: route with --router auto; if it stays open, give R1 and R2 "
        "room or turn them"
    )
    # A board router takes no --seed (design refuses it): its words go straight to the placement.
    [row] = d.why_open(
        drc_open(("/VIN", ("R1", "1", *d.pad_at("R1", "1")), ("R2", "1", *d.pad_at("R2", "1")))),
        seed=False,
    )
    assert row["cause"] == (
        "the router gave up with room left: give R1 and R2 room or turn them (rules.margin, "
        "rules.rotations, a near rule) and place again; draw it with d.track only where no placement "
        "holds it"
    )


@needs_libs
def test_why_open_takes_a_pad_with_no_neighbour_on_its_part():
    """A part of 1 pad (a test point, a header of 1 pin) has no neighbour to measure the room to: the
    width that fits is any (a ValueError on fan-bulb's driver, 2026-12-08)."""
    d = classed()
    d.add("TP1", "Device:R", "tp", "Connector_PinHeader_2.54mm:PinHeader_1x01_P2.54mm_Vertical",
          sch_at=(50, 30), pcb_at=(110.0, 105.0), nets={"1": "VIN"})  # fmt: skip
    [row] = d.why_open(drc_open(("/VIN", ("TP1", "1", 110.0, 105.0), ("R2", "1", *d.pad_at("R2", "1")))))
    assert row["cause"].startswith("the router gave up with room left")


def test_open_items_read_kicads_pad_ends_and_a_tracks_end():
    report = {
        "unconnected_items": [
            {
                "items": [
                    {"description": "Pad 1 [/A] of R1 on F.Cu", "pos": {"x": 1, "y": 2}},
                    {"description": "Track [/A] on B.Cu, length 1.2000 mm", "pos": {"x": 3, "y": 4}},
                ]
            }
        ]
    }
    [item] = kicadgen.open_items(report)
    assert item["net"] == "/A"
    assert [(e["ref"], e["pad"], e["at"]) for e in item["ends"]] == [
        ("R1", "1", (1.0, 2.0)),
        ("", "", (3.0, 4.0)),
    ]


# ------------------------------------------------------------------ engine: 1 board, 1 route


def crossing() -> kicadgen.Design:
    """8 nets between 2 columns of 0603s, each to the row the other way up: the router has to cross
    them, with vias, and choose an order."""
    d = kicadgen.Design(name="crossing", namespace=uuid.UUID(int=4343), outline=(100.0, 100.0, 125.0, 122.0))
    for i in range(8):
        y = 103.0 + 2.2 * i
        d.add(
            f"R{i + 1}",
            "Device:R",
            "1k",
            R0603,
            sch_at=(30, 10 + 5 * i),
            pcb_at=(105.0, y),
            nets={"1": f"N{i}", "2": f"M{i}"},
        )
        d.add(
            f"R{i + 11}",
            "Device:R",
            "1k",
            R0603,
            sch_at=(60, 10 + 5 * i),
            pcb_at=(120.0, y),
            nets={"1": f"N{7 - i}", "2": f"M{(i + 3) % 8}"},
        )
    d.net_class("Power", ["N0", "N7"], width=0.4)
    return d


@needs_libs
@needs_kicad
@needs_router
def test_the_same_board_routes_twice_to_the_same_session_and_the_same_board(tmp_path):
    """2 routes of 1 design, each into a folder of its own: the session files are equal byte for byte,
    and so are the boards written from them; the `repeat` hashes say so."""
    design_file(tmp_path, "crossing")
    runs = [run_design(tmp_path, tmp_path / f"out{i}") for i in (1, 2)]
    for code, summary in runs:
        assert code == 0, summary
        assert summary["route"]["repeatable"] and summary["route"]["unconnected"] == 0
    (_, first), (_, second) = runs
    assert first["route"]["input"] == second["route"]["input"]
    assert first["route"]["session"] == second["route"]["session"]
    ses = [Path(s["route"]["ses"]).read_bytes() for _, s in runs]
    assert ses[0] == ses[1]
    boards = [(tmp_path / f"out{i}" / "crossing.kicad_pcb").read_bytes() for i in (1, 2)]
    assert boards[0] == boards[1]


# ------------------------------------------------------------------ engine: a board made to fail


def blocked() -> kicadgen.Design:
    """3 nets the router cannot finish, each for its own reason, and 2 it can:
    WIDE, a 2 mm class into 0402 pads, which the router necks down at the pads; TRAP, R3's pad 1
    inside a loop of GUARD; HAND, a class routed by hand with no copper drawn; FAR, across a WALL from
    edge to edge on both faces; OK, beside the others."""
    d = kicadgen.Design(name="blocked", namespace=uuid.UUID(int=4444), outline=(100.0, 100.0, 140.0, 120.0))

    def r(ref, fp, x, y, a, b):
        d.add(
            ref,
            "Device:R",
            "1k",
            fp,
            sch_at=(10 + 5 * len(d.parts), 30),
            pcb_at=(x, y),
            nets={"1": a, "2": b},
        )

    r("R1", R0402, 104.0, 104.0, "WIDE", "NA")
    r("R2", R0402, 112.0, 104.0, "WIDE", "NB")
    r("R3", R0603, 104.0, 110.0, "TRAP", "GUARD")
    r("R4", R0603, 112.0, 110.0, "TRAP", "GUARD")
    r("R5", R0603, 104.0, 116.0, "HAND", "ND")
    r("R6", R0603, 112.0, 116.0, "HAND", "NE")
    r("R7", R0603, 116.0, 106.0, "FAR", "WALL")
    r("R8", R0603, 134.0, 106.0, "FAR", "NF")
    r("R9", R0603, 116.0, 114.0, "OK", "WALL")
    r("R10", R0603, 121.0, 114.0, "OK", "NH")
    d.net_class("Fat", ["WIDE"], width=2.0)
    d.net_class("Manual", ["HAND"], route="hand")
    # A loop of GUARD from R3's pad 2 round its pad 1 and back: pad 1 has no way out on F.Cu and no
    # room for a via. It starts and ends on pad 2's centre: FreeRouting 1.9.0 stopped reading a ring
    # tied on by a T ("The normalization of net '/GUARD' failed") and never routed.
    px, py = d.pad_at("R3", "2")
    x1, y1, y2 = 102.4, 109.15, 110.85
    d.track("GUARD", [(px, py), (px, y1), (x1, y1), (x1, y2), (px, y2), (px, py)], "F.Cu")
    # The wall: x = 125 from edge to edge on both faces, each half ending at a via level with R7's
    # pad 2, which a track ties on. Every piece ends where another does: no T for the router to read.
    # Its copper stands the edge clearance from the outline, the DRC's own limit, so no track passes
    # between it and the edge: an end 0.25 mm from the edge, as this wall had, breaks that clearance,
    # and `design --route` refuses such a board before the router starts (Design.route_problems).
    y = d.pad_at("R7", "2")[1]
    inset = d.edge_clearance + d.track_width / 2
    for layer in ("F.Cu", "B.Cu"):
        d.track("WALL", [(125.0, 100.0 + inset), (125.0, y)], layer)
        d.track("WALL", [(125.0, y), (125.0, 120.0 - inset)], layer)
    d.via("WALL", 125.0, y)
    d.track("WALL", [d.pad_at("R7", "2"), (125.0, y)], "F.Cu")
    return d


@needs_libs
@needs_kicad
@needs_router
def test_a_route_that_leaves_nets_open_names_each_with_its_likely_cause(tmp_path):
    design_file(tmp_path, "blocked")
    # FreeRouting's route, named: `auto`, the default, hands what it leaves open to Tracewright where that
    # is installed, which joins TRAP; the causes here are of a route FreeRouting left open.
    code, summary = run_design(tmp_path, tmp_path / "out", "--router", "freerouting")
    assert code == 1, summary
    rows = {row["net"]: row for row in summary["route"]["open_nets"]}
    # WIDE is joined: FreeRouting 1.9.0 necks its 2 mm track down to 0.54 mm at the 0402 pads.
    assert set(rows) == {"TRAP", "HAND", "FAR"}, rows
    assert rows["TRAP"]["cause"].startswith("R3.1 is walled in: every way out within 1 mm meets GUARD")
    assert rows["HAND"]["cause"] == "class Manual is routed by hand: draw it with d.track and d.via"
    assert rows["FAR"]["cause"].startswith("no lane: the line between the ends meets other nets' copper on ")
    assert "(WALL)" in rows["FAR"]["cause"]
    board = (tmp_path / "out" / "blocked.kicad_pcb").read_text(encoding="utf-8")
    hand_net = next(line for line in board.splitlines() if '"/HAND"' in line and "(net " in line)
    number = hand_net.split("(net ")[1].split()[0]
    assert f"(net {number})" not in board.split("(segment", 1)[-1], "the router drew HAND"
    text = subprocess.run(
        [
            sys.executable,
            str(CLI),
            "design",
            str(tmp_path / "design.py"),
            "--route",
            "--router",
            "freerouting",
            "--out",
            str(tmp_path / "o2"),
        ],
        capture_output=True,
        text=True,
        check=False,
    ).stdout
    assert "  open: HAND (1 open, R5.1 to R6.1, 8 mm): class Manual is routed by hand" in text, text
