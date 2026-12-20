"""Tests for tools/kicadgen.py: the library-backed design generator.

Library-dependent tests skip loudly when the KiCad libraries are absent;
routing tests skip when FreeRouting is absent. The round trip test builds
a 2-resistor board, routes it, merges the session, and expects DRC clean.
"""

from __future__ import annotations

import json
import math
import os
import re
import shutil
import subprocess
import sys
import uuid
from datetime import datetime
from pathlib import Path

import pytest
from conftest import engine, engine_absent, engine_program, router_absent

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools"))
import kicadgen  # noqa: E402
import wrlgen  # noqa: E402

CLI = ROOT / "tools" / "workcenter"
BOARDS = ROOT / "tests" / "boards"
LIBS = kicadgen.SYMBOL_DIR / "Device.kicad_sym"
JAR = Path("/opt/workcenters/ee/freerouting/freerouting.jar")
# The time at the start of each line of FreeRouting's log.
STAMP = "%Y-%m-%d %H:%M:%S.%f"

needs_libs = pytest.mark.skipif(not LIBS.is_file(), reason="KiCad symbol libraries are not installed")
needs_kicad = engine(pytest.mark.skipif(engine_absent("kicad-cli"), reason="kicad-cli is not installed"))
needs_router = engine(
    pytest.mark.skipif(
        not JAR.is_file() or bool(router_absent()), reason=router_absent() or "FreeRouting is not installed"
    )
)


# ----------------------------------------------------------- S-expressions


def test_parse_and_dump_round_trip_keeps_quoting():
    text = '(a "quoted \\"x\\"" bare 1.5 (b (c "d")))'
    node = kicadgen.parse(text)
    assert node[0] == "a"
    assert isinstance(node[1], kicadgen.Q) and node[1] == 'quoted "x"'
    assert not isinstance(node[2], kicadgen.Q)
    out = kicadgen.dumps(node)
    assert kicadgen.parse(out) == node
    assert '"quoted \\"x\\""' in out


def test_parse_all_reads_every_top_level_form():
    """A rule file is one form per rule; parse_all once returned only the first, and `inspect probe`
    lost Sierra's 13 mil inner drill rule with no error."""
    forms = kicadgen.parse_all('(version 1)\n(rule "a" (layer inner))\n(rule "b")\n')
    assert [f[0] for f in forms] == ["version", "rule", "rule"]
    assert [str(f[1]) for f in forms[1:]] == ["a", "b"]
    assert kicadgen.parse_all("(kicad_symbol_lib (version 1))")[0][0] == "kicad_symbol_lib"


def test_children_and_atoms_helpers():
    node = kicadgen.parse('(pad "1" smd rect (at 1 2 90) (size 3 4))')
    assert kicadgen.atoms(node) == ["1", "smd", "rect"]
    assert kicadgen.atoms(kicadgen.child(node, "at")) == ["1", "2", "90"]
    assert kicadgen.child(node, "missing") is None


# ---------------------------------------------------------------- library


@needs_libs
def test_load_symbol_flattens_extends_and_keeps_child_properties():
    sym = kicadgen.load_symbol("Regulator_Linear:TLV75533PDBV")
    assert sym.lib_id == "Regulator_Linear:TLV75533PDBV"
    assert kicadgen.child(sym.node, "extends") is None
    names = {p.number: p.name for p in sym.pins}
    assert names["1"] == "IN" and names["5"] == "OUT"
    assert sym.pin("4").hidden
    units = [str(kicadgen.atoms(u)[0]) for u in kicadgen.children(sym.node, "symbol")]
    assert all(u.startswith("TLV75533PDBV_") for u in units), units
    values = {
        str(kicadgen.atoms(p)[0]): str(kicadgen.atoms(p)[1]) for p in kicadgen.children(sym.node, "property")
    }
    assert values["Value"] == "TLV75533PDBV"


@needs_libs
def test_load_symbol_strips_kicad10_only_tokens():
    sym = kicadgen.load_symbol("Device:R")
    text = kicadgen.dumps(sym.node)
    for token in kicadgen.DROP_SYMBOL_TOKENS:
        assert f"({token}" not in text


@needs_libs
def test_load_footprint_reads_pads_and_courtyard():
    fp = kicadgen.load_footprint("Package_TO_SOT_SMD:SOT-23")
    assert [p.number for p in fp.pads] == ["1", "2", "3"]
    assert fp.pads[0].kind == "smd"
    assert fp.courtyard is not None and fp.courtyard[0] < 0 < fp.courtyard[2]
    assert kicadgen.child(fp.node, "version") is None


# ----------------------------------------------------------------- design


def rated(project: Path) -> None:
    """The divider's facts and ratings.json beside a generated project: since M373 the SIM gate's thermal
    check asks every part it cannot show small, so J1, R1 and R2 take pass-rc-divider's facts (the
    Vishay CRCW0603 figures by symbol and footprint, the header's pins), and VIN its 5 V, the test's own."""
    shutil.copytree(BOARDS / "pass-rc-divider" / "library", project / "library", dirs_exist_ok=True)
    nets = {
        "VIN": {"volts": [5, 5], "source": "the test's divider at 5 V"},
        "GND": {"volts": [0, 0], "source": "J1 pin 3"},
    }
    # J1 is a Sullins PRPC003SAAN-RC, its facts' number: a connector is held by its own facts and its
    # parts.csv row (M379), each contact at most 5 V over R1 at its least, 9.9 kohm
    (project / "parts.csv").write_text(
        "Value,Footprint,Qty,Manufacturer,MPN,Supplier,SKU,Pack,Breaks\n"
        "IN,Connector_PinHeader_2.54mm:PinHeader_1x03_P2.54mm_Vertical,1,Sullins,PRPC003SAAN-RC,,,,\n",
        encoding="utf-8",
    )
    amps = {f"J1.{n}": {"amps": 0.000505, "source": "5 V over R1 at its least"} for n in "123"}
    (project / "ratings.json").write_text(
        json.dumps({"pack": "nasa-eee-inst-002", "nets": nets, "parts": amps}), encoding="utf-8"
    )


def divider() -> kicadgen.Design:
    d = kicadgen.Design(
        name="gen_divider",
        namespace=uuid.UUID("1b2c3d4e-0000-4000-8000-000000000001"),
        outline=(100.0, 100.0, 112.0, 110.0),
    )
    d.power_nets = {"GND": "GND", "VIN": "VBUS"}
    d.flagged_nets = ["GND", "VIN"]
    # The board's legend: each designator placed by the generator, the name clear of J1's pads.
    d.place_designators = True
    d.text("GEN", 110.0, 108.9)
    r = "Resistor_SMD:R_0603_1608Metric"
    d.add(
        "J1",
        "Connector_Generic:Conn_01x03",
        "IN",
        "Connector_PinHeader_2.54mm:PinHeader_1x03_P2.54mm_Vertical",
        sch_at=(50.8, 50.8),
        pcb_at=(103.0, 102.5),
        nets={"1": "VIN", "2": "OUT", "3": "GND"},
    )
    d.add(
        "R1",
        "Device:R",
        "10k",
        r,
        sch_at=(71.12, 45.72),
        pcb_at=(108.5, 102.5),
        nets={"1": "VIN", "2": "OUT"},
    )
    d.add(
        "R2",
        "Device:R",
        "10k",
        r,
        sch_at=(71.12, 58.42),
        pcb_at=(108.5, 106.5),
        nets={"1": "OUT", "2": "GND"},
    )
    return d


@needs_libs
def test_the_test_boards_print_a_legend_the_drc_gate_holds():
    """The DRC gate holds every text a board prints (tools/legend.py). The library put J1's designator
    0.12 mm over the board's top edge (KiCad's silk_edge_clearance), and the generator's title "GEN" in
    the board's corner on J1's pad 3: the 4 tests here that run the gates on this board were red."""
    import legend

    for d in (divider(), poured_divider(), four_layer_divider()):
        board = legend.read_board(kicadgen.parse(d.board()))
        found = legend.judge(board, legend.limits(None), legend.read_pack())
        assert [f.line for f in found] == [], d.name


@needs_libs
def test_a_titled_schematic_names_via_as_its_company():
    """A design that sets a title gives the schematic a title block whose company is the product, Via
    (docs/STYLE.md, Terms). A design without one writes no title block."""
    titled = kicadgen.Design(name="t", namespace=uuid.UUID(int=8), title="Lark")
    block = kicadgen.child(kicadgen.parse(titled.schematic()), "title_block")
    assert block == ["title_block", ["title", "Lark"], ["company", "Via"]]
    plain = kicadgen.Design(name="p", namespace=uuid.UUID(int=9))
    assert kicadgen.child(kicadgen.parse(plain.schematic()), "title_block") is None


@needs_libs
def test_design_names_open_pins_the_kicad_way():
    d = kicadgen.Design(name="t", namespace=uuid.UUID(int=7))
    d.add(
        "U1",
        "Regulator_Linear:TLV75533PDBV",
        "x",
        "Package_TO_SOT_SMD:SOT-23-5",
        sch_at=(0, 0),
        pcb_at=(105, 105),
        nets={"1": "A", "2": "B", "5": "C"},
    )
    opened = d.unconnected_nets()
    assert opened[("U1", "3")] == "unconnected-(U1-EN-Pad3)"
    assert opened[("U1", "4")] == "unconnected-(U1-NC-Pad4)"
    ids = d.net_ids()
    assert ids["/A"] == 1 and "unconnected-(U1-EN-Pad3)" in ids


@needs_libs
def test_design_dsn_lists_routable_nets_and_classes():
    d = divider()
    d.net_classes = {"Power": {"width": 0.5, "clearance": 0.2, "via": 0.8, "via_drill": 0.4, "nets": ["VIN"]}}
    dsn = d.dsn()
    assert "(resolution um 10)" in dsn
    # A power symbol's Value is the net name; the symbol (VBUS arrow) is only how it is drawn.
    assert '(net "VIN"' in dsn and '(net "/OUT"' in dsn and '(net "GND"' in dsn
    assert "(class Power" in dsn and "(width 5000)" in dsn
    assert "Via[0-1]_800:400_um" in dsn
    # boundary shrunk by edge clearance minus clearance, in 0.1 um
    assert "1001000 -1001000" in dsn


@needs_libs
def test_merge_ses_uses_placement_scale_not_resolution():
    d = divider()
    # FreeRouting-style session: resolution says 10 per um but coordinates are 100 per um.
    ses = """(session gen_divider (placement (resolution um 10)
      (component "Resistor_SMD:R_0603_1608Metric" (place R1 10850000 -10250000 front 0)))
      (routes (resolution um 10) (network_out
        (net "/OUT" (wire (path F.Cu 25000 10932500 -10250000 10767500 -10650000))
                    (via "Via[0-1]_600:300_um" 10800000 -10400000)))))"""
    segs, vias = d.merge_ses(ses)
    assert (segs, vias) == (1, 1)
    net, start, end, width, layer = d.segments[0]
    assert net == "/OUT" and layer == "F.Cu" and abs(width - 0.25) < 1e-9
    assert start == pytest.approx((109.325, 102.5)) and end == pytest.approx((107.675, 106.5))
    assert d.vias[0][1] == pytest.approx((108.0, 104.0)) and d.vias[0][2:] == (0.6, 0.3)


# ------------------------------------------------------------- end to end


def run_cli(*args: object) -> tuple[int, list[dict]]:
    proc = subprocess.run(
        [sys.executable, str(CLI), "--json", *map(str, args)], capture_output=True, text=True, check=False
    )
    return proc.returncode, (json.loads(proc.stdout) if proc.stdout.strip() else [])


@needs_libs
@needs_kicad
def test_generated_divider_passes_erc_and_only_lacks_routing(tmp_path):
    d = divider()
    d.write(tmp_path)
    code, records = run_cli("erc", tmp_path, "--out", tmp_path / "build", "--strict")
    assert code == 0, records
    code, records = run_cli("drc", tmp_path, "--out", tmp_path / "build")
    assert code == 1
    counts = records[0]["details"]["counts"]
    assert counts["violations"]["error"] == 0 and counts["schematic_parity"]["error"] == 0
    assert counts["unconnected_items"]["error"] > 0


@needs_libs
@needs_kicad
@needs_router
def test_route_round_trip_makes_drc_green(tmp_path):
    d = divider()
    summary = kicadgen.route(d, tmp_path / "build" / "route", passes=10, timeout=600)
    assert summary["unrouted"] in (0, None), summary  # 1.9.0 logs no count; the DRC below is the proof
    assert summary["segments"] > 0
    # The router starts at once. Without `-dct 0` it waits 20 s for a click on a dialog nobody sees:
    # 22.5 s lay between these 2 lines of its log on 2026-11-11, and 1.5 s with the flag.
    log = Path(summary["log"]).read_text(encoding="utf-8")
    opened, started = (
        datetime.strptime(re.search(rf"^(\S+ \S+) \[\S+\] INFO  {mark}", log, re.M).group(1), STAMP)
        for mark in ("Opening ", "Starting auto-routing")
    )
    assert (started - opened).total_seconds() < 10, log
    d.write(tmp_path)
    rated(tmp_path)
    code, records = run_cli("gates", tmp_path, "--out", tmp_path / "build")
    assert code == 0, records
    assert {r["gate"]: r["status"] for r in records} == {
        "erc": "pass",
        "drc": "pass",
        "sim": "skip",
        "export": "pass",
    }


# ------------------------------------------------------- pours and hand routes


def needs_kicad_python() -> None:
    """Skip, by name, where no KiCad Python is found to run the stitching child (tools/kicadchild.py).
    Via's own venv need not import pcbnew: on macOS and Windows it cannot."""
    if kicadgen._kicadchild().python() is None:
        pytest.skip("KiCad's Python (with its pcbnew module) is not found")


@needs_kicad
def test_pcbnew_imports_where_kicad_is_installed():
    """Island stitching reads the board with KiCad's Python module, in a child under the Python
    tools/kicadchild.py names: KiCad's own on macOS and Windows, the venv on Linux (install.sh makes it
    with --system-site-packages). Without it the stitching tests skip in silence (MISTAKES.md M17),
    which this test turns into a red run on every system."""
    py = kicadgen._kicadchild().python()
    assert py is not None, "kicad-cli is installed, but KiCad's Python is not found"
    proc = subprocess.run(
        [py, "-s", "-c", "import pcbnew"], capture_output=True, text=True, timeout=60, check=False
    )
    assert proc.returncode == 0, proc.stderr


def poured_divider() -> kicadgen.Design:
    d = divider()
    d.zone("GND", layers=("F.Cu", "B.Cu"), connect="solid")
    return d


@needs_libs
def test_zone_is_written_to_the_board_and_as_planes_to_the_dsn():
    d = poured_divider()
    board = d.board()
    assert '(net_name "GND")' in board and '(layers "F.Cu" "B.Cu")' in board
    assert "(connect_pads yes" in board  # solid
    dsn = d.dsn()
    assert '(plane "GND" (polygon F.Cu 0 ' in dsn and '(plane "GND" (polygon B.Cu 0 ' in dsn
    d2 = divider()
    d2.zone("NOPE")
    with pytest.raises(KeyError):
        d2.board()


@needs_libs
def test_hand_routed_track_and_via_are_fixed_wiring_for_the_router():
    d = divider()
    d.track("OUT", [(103.0, 105.0), (108.0, 105.0)], "F.Cu")
    d.via("OUT", 105.0, 106.0)
    dsn = d.dsn()
    assert '(wire (path F.Cu 2500 1030000 -1050000 1080000 -1050000) (net "/OUT") (type fix))' in dsn
    assert '(via "Via[0-1]_600:300_um" 1050000 -1060000 (net "/OUT") (type fix))' in dsn
    with pytest.raises(ValueError):
        d.track("OUT", [(0, 0), (1, 1)], "In1.Cu")


@needs_libs
def test_merge_skips_router_echoes_and_splits_t_junctions():
    d = divider()
    d.track("OUT", [(103.0, 105.0), (108.0, 105.0)], "F.Cu")
    d.via("OUT", 105.0, 106.0)
    ses = """(session gen_divider (placement (resolution um 10)
      (component "Resistor_SMD:R_0603_1608Metric" (place R1 10850000 -10250000 front 0)))
      (routes (resolution um 10) (network_out
        (net "/OUT"
          (wire (path F.Cu 25000 10400000 -10500000 10700000 -10500000))
          (wire (path F.Cu 25000 10800000 -10500000 10800500 -10500000))
          (wire (path F.Cu 25000 10500000 -10500000 10500000 -10700000))
          (via "Via[0-1]_600:300_um" 10500000 -10600000)))))"""
    segs, vias = d.merge_ses(ses)
    assert (segs, vias) == (1, 0)  # the echo and the hair are dropped, the fixed via is not doubled
    ends = sorted((s, e) for _, s, e, _, _ in d.segments)
    assert ends == [
        ((103.0, 105.0), (105.0, 105.0)),
        ((105.0, 105.0), (105.0, 107.0)),
        ((105.0, 105.0), (108.0, 105.0)),
    ]


@needs_libs
def test_merge_keeps_one_segment_where_two_wires_of_the_router_share_a_stretch():
    """FreeRouting 1.9.0 writes wires of 1 net that share a stretch: these 3 are GND's in the session
    of the fixture pass-first-design (2026-11-11). Each wire was split at the other's end, and the
    board file held the shared piece, 113.5964 to 113.9115, 2 times."""
    d = divider()
    ses = """(session gen_divider (placement (resolution um 10)
      (component "Resistor_SMD:R_0603_1608Metric" (place R1 10850000 -10250000 front 0)))
      (routes (resolution um 10) (network_out
        (net GND
          (wire (path F.Cu 25000 11077500 -11359640 11077500 -11391150 10988480 -11480170
            10622170 -11480170 10400000 -11258000))
          (wire (path F.Cu 25000 11077500 -11359640 11077500 -11400000))
          (wire (path F.Cu 25000 11082500 -11080170 11077500 -11085170 11077500 -11359640))))))"""
    assert d.merge_ses(ses) == (7, 0)
    f = kicadgen.fmt
    written = sorted(tuple(sorted(((f(s[0]), f(s[1])), (f(e[0]), f(e[1]))))) for _, s, e, _, _ in d.segments)
    assert written == [
        (("104", "112.58"), ("106.2217", "114.8017")),
        (("106.2217", "114.8017"), ("109.8848", "114.8017")),
        (("109.8848", "114.8017"), ("110.775", "113.9115")),
        (("110.775", "110.8517"), ("110.775", "113.5964")),
        (("110.775", "110.8517"), ("110.825", "110.8017")),
        (("110.775", "113.5964"), ("110.775", "113.9115")),
        (("110.775", "113.9115"), ("110.775", "114")),
    ]
    # the same stretch drawn by hand and thinner: 1 segment, at the router's greater width, which is
    # the copper the 2 segments made together
    d = divider()
    d.track("GND", [(110.775, 113.5964), (110.775, 113.9115)], "F.Cu", width=0.15)
    d.merge_ses(ses)
    assert [w for _, s, e, w, _ in d.segments if (f(s[1]), f(e[1])) == ("113.5964", "113.9115")] == [0.25]


@needs_libs
def test_stitch_and_reserve_put_a_via_beside_a_surface_ground_pad():
    d = poured_divider()
    assert d.stitch_pads("GND") == 1  # R2 pad 2; J1 pin 3 is through-hole and needs none
    net, (x, y), size, drill = d.vias[0]
    assert net == "GND" and (size, drill) == (0.6, 0.3)
    assert abs(x - 109.325) < 1.0 and abs(y - 106.5) < 1.5
    d = poured_divider()
    assert d.reserve_vias(["R2.2"]) == 1 and d.reserve_vias(["R2.9", "ZZ.1"]) == 0


@needs_libs
@needs_kicad
def test_write_fills_the_pour_and_stitches_a_walled_off_pad(tmp_path):
    needs_kicad_python()
    d = poured_divider()
    # Hand routes for every net; the OUT net rings R2's ground pad on the top face, cutting it off
    # from the pour there. The bottom pour is whole, so one via should bring it back.
    d.track("VIN", [(103.0, 102.5), (107.675, 102.5)], "F.Cu")
    d.track("OUT", [(103.0, 105.04), (106.5, 105.04), (107.675, 106.5)], "F.Cu")
    d.track("OUT", [(109.325, 102.5), (109.325, 103.8), (110.3, 104.6), (110.3, 105.5)], "F.Cu")
    d.track(
        "OUT",
        [
            (107.675, 106.5),
            (108.4, 106.5),
            (108.4, 105.5),
            (110.3, 105.5),
            (110.3, 107.5),
            (108.4, 107.5),
            (108.4, 106.5),
        ],
        "F.Cu",
    )
    d.write(tmp_path)
    assert d.islands == []
    gnd_vias = [v for v in d.vias if v[0] == "GND"]
    assert len(gnd_vias) == 1
    pcb = (tmp_path / "gen_divider.kicad_pcb").read_text()
    assert "filled_polygon" in pcb
    rated(tmp_path)
    code, records = run_cli("gates", tmp_path, "--out", tmp_path / "build")
    assert code == 0, records
    assert {r["gate"]: r["status"] for r in records} == {
        "erc": "pass",
        "drc": "pass",
        "sim": "skip",
        "export": "pass",
    }


@pytest.mark.parametrize(
    ("command", "blocked"),
    [
        ("cd /home/user/repo && ls", True),
        ("ls; cd build", True),
        ("(cd tools && make)", True),
        ("echo start\ncd /tmp", True),
        ("make -C /home/user/repo verify", False),
        ("git -C /home/user/repo status", False),
        ("ls /tmp/abcd /tmp/cd-rom", False),
    ],
)
def test_hook_refuses_a_bash_command_that_runs_cd(command, blocked):
    """P8 as a machine check (M31): the PreToolUse hook exits 2, which blocks the call."""
    hook = ROOT / "tools" / "hooks" / "no_cd.py"
    call = json.dumps({"tool_name": "Bash", "tool_input": {"command": command}})
    proc = subprocess.run(
        [sys.executable, str(hook)], input=call, capture_output=True, text=True, check=False
    )
    assert proc.returncode == (2 if blocked else 0), (command, proc.stderr)
    other = json.dumps({"tool_name": "Read", "tool_input": {"file_path": "/x"}})
    assert subprocess.run([sys.executable, str(hook)], input=other, text=True, check=False).returncode == 0


@pytest.mark.parametrize(
    ("command", "blocked"),
    [
        ("sed -i 's/a/b/' /home/user/repo/tests/test_x.py", True),
        ("python3 - <<'EOF'\np = Path('/r/tests/test_x.py')\np.write_text(s)\nEOF", True),
        ("cat >> /r/tests/test_x.py <<'EOF'\ndef test_y(): pass\nEOF", True),
        ("echo x | tee /r/tests/conftest.py", True),
        ("perl -pi -e 's/a/b/' tests/test_x.py", True),
        ("python3 -m pytest -q /r/tests/test_x.py -k four", False),
        ("grep -n def /r/tests/test_x.py", False),
        ("sed -n 1,40p /r/tests/test_x.py", False),
        ("python3 - <<'EOF'\nPath('/r/tools/x.py').write_text(s)\nEOF", False),
    ],
)
def test_hook_refuses_a_scripted_edit_to_a_test_file(command, blocked):
    """P9 step 6 as a machine check (M43): writing under tests/ by script is refused, reading and
    running tests are not, and scripted edits elsewhere pass."""
    hook = ROOT / "tools" / "hooks" / "no_script_test_edits.py"
    call = json.dumps({"tool_name": "Bash", "tool_input": {"command": command}})
    proc = subprocess.run(
        [sys.executable, str(hook)], input=call, capture_output=True, text=True, check=False
    )
    assert proc.returncode == (2 if blocked else 0), (command, proc.stderr)


@pytest.mark.engine
def test_hook_installer_merges_once_into_user_settings(tmp_path):
    """The installer puts both hooks in the user settings (M35, M119): the one that refuses `cd` and the
    one that refuses a test edited by a script. Kept settings, each added once, then a no-op."""
    settings = tmp_path / ".claude" / "settings.json"
    settings.parent.mkdir()
    keep = {"model": "x", "hooks": {"SessionStart": [{"matcher": "startup", "hooks": []}]}}
    settings.write_text(json.dumps(keep))
    hook_installer = ROOT / "tools" / "hooks" / "install_hooks.py"
    run = [sys.executable, str(hook_installer), "--settings", str(settings)]
    first = subprocess.run(run, capture_output=True, text=True, check=True).stdout
    second = subprocess.run(run, capture_output=True, text=True, check=True).stdout
    data = json.loads(settings.read_text())
    assert first.splitlines() == [
        f"hooks: no-cd hook added to {settings}",
        f"hooks: test hook added to {settings}",
    ]
    assert second.splitlines() == [
        f"hooks: no-cd hook already in {settings}",
        f"hooks: test hook already in {settings}",
    ]
    assert data["model"] == "x" and data["hooks"]["SessionStart"] == keep["hooks"]["SessionStart"]
    hooks = [h["command"] for e in data["hooks"]["PreToolUse"] for h in e["hooks"]]
    assert len(hooks) == 2 and "no_cd.py" in hooks[0] and "no_script_test_edits.py" in hooks[1], hooks
    # An installed hook is one that runs: the command the settings hold refuses what the hook refuses.
    call = json.dumps({"tool_name": "Bash", "tool_input": {"command": "sed -i s/a/b/ tests/test_x.py"}})
    refused = subprocess.run(hooks[1], shell=True, input=call, capture_output=True, text=True, check=False)
    assert refused.returncode == 2 and "Edit" in refused.stderr

    # The doctor reports each from the user settings ($HOME), and a settings file without them as absent.
    def doctor_sees(name: str) -> bool:
        # Windows' Python reads the home folder from USERPROFILE, not HOME (run 46067841222).
        env = {**os.environ, "HOME": str(tmp_path), "USERPROFILE": str(tmp_path)}
        cmd = [sys.executable, str(ROOT / "tools" / "workcenter"), "--json", "doctor"]
        proc = subprocess.run(cmd, capture_output=True, text=True, env=env, check=False)
        return json.loads(proc.stdout)["checks"][name]["ok"]

    assert doctor_sees("no-cd hook") is True and doctor_sees("test hook") is True
    settings.write_text(json.dumps(keep))
    assert doctor_sees("no-cd hook") is False and doctor_sees("test hook") is False
    # A settings file that holds only the first hook, as one installed before this change does
    settings.write_text(json.dumps(keep))
    subprocess.run(run, capture_output=True, text=True, check=True)
    data = json.loads(settings.read_text())
    data["hooks"]["PreToolUse"] = data["hooks"]["PreToolUse"][:1]
    settings.write_text(json.dumps(data))
    assert doctor_sees("no-cd hook") is True and doctor_sees("test hook") is False
    third = subprocess.run(run, capture_output=True, text=True, check=True).stdout
    assert third.splitlines() == [
        f"hooks: no-cd hook already in {settings}",
        f"hooks: test hook added to {settings}",
    ]


@needs_libs
@needs_kicad
def test_island_stitching_keeps_its_vias_out_of_keepouts(tmp_path):
    """The walled-off pad above with a keepout over its whole island: the only spots for a stitching
    via are forbidden, so the island is left to the DRC instead of a via under a grounded shell (M30)."""
    needs_kicad_python()
    d = poured_divider()
    d.track("VIN", [(103.0, 102.5), (107.675, 102.5)], "F.Cu")
    d.track("OUT", [(103.0, 105.04), (106.5, 105.04), (107.675, 106.5)], "F.Cu")
    d.track("OUT", [(109.325, 102.5), (109.325, 103.8), (110.3, 104.6), (110.3, 105.5)], "F.Cu")
    d.track(
        "OUT",
        [
            (107.675, 106.5),
            (108.4, 106.5),
            (108.4, 105.5),
            (110.3, 105.5),
            (110.3, 107.5),
            (108.4, 107.5),
            (108.4, 106.5),
        ],
        "F.Cu",
    )
    d.keepout(kicadgen.Design.circle(109.35, 106.5, 1.6), layers=("F.Cu",), name="shell")
    d.write(tmp_path)
    gnd_vias = [v for v in d.vias if v[0] == "GND"]
    assert not any(d.in_keepout(x, y, size / 2) for _, (x, y), size, _ in gnd_vias), gnd_vias
    assert d.islands, "the walled-off pad must be reported when no via may land in its island"


@needs_libs
@needs_kicad
@needs_router
def test_design_command_routes_a_poured_board_green(tmp_path):
    needs_kicad_python()
    design = tmp_path / "design.py"
    design.write_text(
        "import sys, uuid\n"
        f"sys.path.insert(0, {str(ROOT / 'tools')!r})\n"
        "import kicadgen\n"
        "def build():\n"
        "    d = kicadgen.Design(name='gen_divider', namespace=uuid.UUID(int=9),\n"
        "                        outline=(100.0, 100.0, 112.0, 110.0))\n"
        "    d.power_nets = {'GND': 'GND', 'VIN': 'VBUS'}\n"
        "    d.flagged_nets = ['GND', 'VIN']\n"
        "    r = 'Resistor_SMD:R_0603_1608Metric'\n"
        "    hdr = 'Connector_PinHeader_2.54mm:PinHeader_1x03_P2.54mm_Vertical'\n"
        "    d.add('J1', 'Connector_Generic:Conn_01x03', 'IN', hdr, sch_at=(50.8, 50.8),\n"
        "          pcb_at=(103.0, 102.5), nets={'1': 'VIN', '2': 'OUT', '3': 'GND'})\n"
        "    d.add('R1', 'Device:R', '10k', r, sch_at=(71.12, 45.72), pcb_at=(108.5, 102.5),\n"
        "          nets={'1': 'VIN', '2': 'OUT'})\n"
        "    d.add('R2', 'Device:R', '10k', r, sch_at=(71.12, 58.42), pcb_at=(108.5, 106.5),\n"
        "          nets={'1': 'OUT', '2': 'GND'})\n"
        "    d.zone('GND', layers=('F.Cu', 'B.Cu'), connect='solid')\n"
        "    d.place_designators = True  # the library puts J1's over the top edge\n"
        "    return d\n",
        encoding="utf-8",
    )
    code, records = run_cli("design", design, "--route", "--passes", "10", "--rounds", "2")
    assert code == 0, records
    assert records["islands"] == []
    rated(tmp_path)
    code, records = run_cli("gates", tmp_path, "--out", tmp_path / "build")
    assert code == 0, records


# ------------------------------------------------ rounded corners and 3D bodies


@needs_libs
def test_rounded_corners_write_arcs_and_a_polygon_boundary():
    d = divider()
    d.corner_radius = 2.0
    board = d.board()
    assert board.count("(gr_arc") == 4 and board.count("(gr_line") == 4 and "(gr_rect" not in board
    x1, y1, x2, y2 = d.outline
    k = 2.0 - 2.0 / math.sqrt(2.0)
    assert f"(mid {kicadgen.fmt(x2 - k)} {kicadgen.fmt(y1 + k)})" in board  # the top-right arc's midpoint
    boundary = d.dsn().split("(boundary")[1].split(")")[0].split()[3:]
    assert len(boundary) == 2 * (4 * 9 + 1)  # four corners of eight segments, closed, as x y pairs
    assert len(d.outline_polygon(d.edge_clearance)) == 36
    e = d.edge_clearance + 0.3
    assert d.inside_outline(x1 + e, (y1 + y2) / 2, e)  # beside a straight edge
    assert not d.inside_outline(x1 + e, y1 + e, e)  # in a corner the arc has cut away
    d.zone("GND", layers=("B.Cu",))
    assert len(d.zones[-1]["polygon"]) == 36  # the default pour follows the corners


@needs_libs
def test_model_is_written_into_the_footprint_instance():
    d = divider()
    d.model("R1", "${KIPRJMOD}/models/stud.wrl", offset=(0, 0, 1.5), rotate=(0, 0, 90))
    d.model("R2", "${KIPRJMOD}/models/other.wrl", replace=True)
    with pytest.raises(KeyError):
        d.model("R9", "x.wrl")
    ids = d.net_ids()
    r1 = kicadgen.dumps(d._footprint_instance(next(p for p in d.parts if p.ref == "R1"), ids))
    r2 = kicadgen.dumps(d._footprint_instance(next(p for p in d.parts if p.ref == "R2"), ids))
    assert r1.count("(model ") == 2  # the library body stays, ours is added
    assert '(model "${KIPRJMOD}/models/stud.wrl"' in r1
    flat = " ".join(r1.split())
    assert (
        "(offset (xyz 0 0 1.5) )" in flat
        and "(rotate (xyz 0 0 90) )" in flat
        and "(scale (xyz 1 1 1) )" in flat
    )
    assert r2.count("(model ") == 1 and "other.wrl" in r2  # replace drops the library body


def test_wrlgen_bodies_are_valid_vrml_in_kicad_units(tmp_path):
    out = tmp_path / "usb.wrl"
    nv, nf = wrlgen.write_wrl(out, wrlgen.usb_c_vertical(height=7.0), "test")
    text = out.read_text()
    assert text.startswith("#VRML V2.0 utf8") and text.count("IndexedFaceSet") == 3 and nv > 100 and nf > 100
    tops = []
    for shape in text.split("Shape {")[1:]:
        pts = shape.split("point [")[1].split("]")[0].split(",")
        idx = [
            int(i)
            for i in shape.split("coordIndex [")[1].split("]")[0].replace(",", " ").split()
            if i != "-1"
        ]
        assert max(idx) < len(pts)  # every index names a vertex
        tops.append(max(float(pt.split()[2]) for pt in pts))
    assert abs(max(tops) - 7.0 / 2.54) < 1e-3  # millimetres went in, KiCad's 0.1 inch units came out
    stud = wrlgen.threaded_stud(major=1.6, pitch=0.35, height=4.0)[0]
    radii = [math.hypot(x, y) for x, y, z in stud.vertices if 0.5 < z < 3.5]
    assert 0.60 < min(radii) < 0.62 and 0.79 < max(radii) < 0.801  # minor and major radius of M1.6 x 0.35
    assert wrlgen.main(["threaded-stud", str(tmp_path / "s.wrl")]) == 0 and (tmp_path / "s.wrl").is_file()


@needs_libs
@needs_kicad
# rounded corners, a stadium (half the 10 mm side), and a half circle at one end with one square corner
@pytest.mark.parametrize("radius", [2.0, 5.0, (5.0, 1.0, 0.0, 5.0)])
def test_rounded_board_passes_drc_except_for_routing(tmp_path, radius):
    d = divider()
    d.corner_radius = radius
    d.write(tmp_path)
    code, gates = run_cli("drc", tmp_path)
    drc = next(g for g in gates if g["gate"] == "drc")
    assert drc["details"]["counts"]["violations"]["error"] == 0, drc  # the arcs close the outline
    assert "invalid_outline" not in json.dumps(drc)


# --------------------------------------------- project footprints and stadiums


@needs_libs
def test_project_footprint_library_is_loaded_and_tabled(tmp_path):
    lib = tmp_path / "fp" / "Mine.pretty"
    lib.mkdir(parents=True)
    src = kicadgen.FOOTPRINT_DIR / "TestPoint.pretty" / "TestPoint_THTPad_D1.5mm_Drill0.7mm.kicad_mod"
    name = "TestPoint_THTPad_D1.5mm_Drill0.7mm"
    (lib / "Wire_Pad.kicad_mod").write_text(src.read_text().replace(f'"{name}"', '"Wire_Pad"', 1))
    d = divider()
    d.footprint_dirs = {"Mine": lib}
    d.add(
        "TP1",
        "Connector:TestPoint",
        "W",
        "Mine:Wire_Pad",
        sch_at=(50.8, 76.2),
        pcb_at=(110.5, 108.5),
        nets={"1": "GND"},
    )
    assert d.fp("Mine:Wire_Pad").courtyard == (-1.25, -1.25, 1.25, 1.25)  # a circle: centre and radius
    out = tmp_path / "proj"
    d.write(out)
    table = (out / "fp-lib-table").read_text()
    assert '(name "Mine")' in table and "Mine.pretty" in table
    assert '(footprint "Mine:Wire_Pad"' in (out / "gen_divider.kicad_pcb").read_text()
    assert kicadgen.main(["footprint", "--lib", f"Mine={lib}", "Mine:Wire_Pad"]) == 0


@needs_libs
@needs_kicad
def test_project_symbol_library_is_loaded_embedded_and_tabled(tmp_path):
    """A part the KiCad library lacks, or draws only in several units, comes from the project's own
    `.kicad_sym` file. Here KiCad's resistor, renamed, stands in for it: the schematic embeds it under
    the project's library name, the project gets a sym-lib-table, and ERC reads it like any other."""
    device = kicadgen.parse(LIBS.read_text(encoding="utf-8"))
    res = next(s for s in kicadgen.children(device, "symbol") if kicadgen.atoms(s)[0] == "R")
    for unit in kicadgen.children(res, "symbol"):
        unit[1] = kicadgen.Q("Res" + kicadgen.atoms(unit)[0][1:])  # R_0_1 -> Res_0_1
    res[1] = kicadgen.Q("Res")
    lib = tmp_path / "sym" / "Mine.kicad_sym"
    lib.parent.mkdir()
    lib.write_text(kicadgen.dumps(["kicad_symbol_lib", ["version", "20241209"], ["generator", "test"], res]))
    d = divider()
    d.symbol_dirs = {"Mine": lib}
    assert sorted(p.number for p in d.symbol("Mine:Res").pins) == ["1", "2"]
    d.add(
        "R3",
        "Mine:Res",
        "22k",
        "Resistor_SMD:R_0603_1608Metric",
        sch_at=(86.36, 58.42),
        pcb_at=(106.0, 108.8),
        nets={"1": "OUT", "2": "GND"},
    )
    out = tmp_path / "proj"
    d.write(out)
    table = (out / "sym-lib-table").read_text()
    assert table.startswith("(sym_lib_table") and '(name "Mine")' in table and "Mine.kicad_sym" in table
    sch = (out / "gen_divider.kicad_sch").read_text()
    assert '(symbol "Mine:Res"' in sch and '(lib_id "Mine:Res")' in sch
    assert kicadgen.main(["pins", "--lib", f"Mine={lib}", "Mine:Res"]) == 0
    code, records = run_cli("erc", out, "--out", out / "build", "--strict")
    assert code == 0, records


@needs_libs
def test_stadium_outline_drops_the_end_lines_and_shared_points():
    d = divider()  # 12 x 10 mm
    d.corner_radius = 5.0
    board = d.board()
    assert board.count("(gr_arc") == 4 and board.count("(gr_line") == 2  # no zero-length ends
    poly = d.outline_polygon()
    assert len(poly) == len(set(poly)) == 4 * 9 - 2  # the arcs meet at both ends; each point once
    assert d.inside_outline(106.0, 105.0, 0.5) and not d.inside_outline(100.6, 100.6, 0.3)
    d.corner_radius = 5.1
    with pytest.raises(ValueError):
        d.outline_polygon()


@needs_libs
def test_a_second_part_under_a_reference_the_design_holds_is_refused_on_1_line():
    """2 blocks with their default refs both added U1 and C1, and the design was written with 2 parts
    under each; only ratings caught it, by a pin on 2 nets (M384). The second `add` is refused."""
    d = divider()
    count = len(d.parts)
    with pytest.raises(ValueError) as refused:
        d.add("R1", "Device:R", "4k7", "Resistor_SMD:R_0603_1608Metric", (60.96, 50.8), {"1": "A", "2": "B"})
    assert str(refused.value) == (
        "R1: the design holds R1 already (10k, Device:R): 2 parts cannot share a reference; give a block's "
        "parts their own with refs="
    )
    assert "\n" not in str(refused.value) and len(d.parts) == count


@needs_libs
def test_corner_radii_round_one_end_and_square_the_other():
    d = divider()  # 12 x 10 mm
    d.corner_radius = (5.0, 1.0, 1.0, 5.0)  # top-left, top-right, bottom-right, bottom-left
    board = d.board()
    assert board.count("(gr_arc") == 4 and board.count("(gr_line") == 3  # the left end is all arc
    poly = d.outline_polygon()
    assert len(poly) == len(set(poly)) == 4 * 9 - 1  # the two left arcs share one point
    assert d.inside_outline(111.4, 100.6, 0.3)  # inside the small top-right arc
    assert not d.inside_outline(111.8, 100.2, 0.0)  # outside it, though inside the rectangle
    assert not d.inside_outline(100.6, 100.6, 0.3)  # the left end's arc has cut this away
    d.corner_radius = (5.0, 0.0, 0.0, 5.0)  # square on the right
    board = d.board()
    assert board.count("(gr_arc") == 2 and board.count("(gr_line") == 3
    poly = d.outline_polygon()
    assert (112.0, 100.0) in poly and (112.0, 110.0) in poly  # a square corner is one point
    assert len(poly) == len(set(poly)) == 2 + 2 * 9 - 1
    assert d.inside_outline(111.7, 109.7, 0.3) and not d.inside_outline(100.6, 109.4, 0.3)
    for bad in ((6.0, 6.5, 0.0, 0.0), (-1.0, 0.0, 0.0, 0.0), (1.0, 1.0, 1.0)):
        d.corner_radius = bad  # the top side too short for both; a negative radius; three radii
        with pytest.raises(ValueError):
            d.outline_polygon()


@needs_libs
def test_thickness_writes_a_two_layer_stackup_and_the_default_does_not():
    d = divider()
    tree = kicadgen.parse(d.board())
    assert kicadgen.atoms(kicadgen.child(kicadgen.child(tree, "general"), "thickness")) == ["1.6"]
    assert kicadgen.child(kicadgen.child(tree, "setup"), "stackup") is None  # as every board before
    d.thickness = 0.8
    tree = kicadgen.parse(d.board())
    assert kicadgen.atoms(kicadgen.child(kicadgen.child(tree, "general"), "thickness")) == ["0.8"]
    stack = kicadgen.child(kicadgen.child(tree, "setup"), "stackup")
    kinds = [kicadgen.atoms(kicadgen.child(ly, "type"))[0] for ly in kicadgen.children(stack, "layer")]
    assert kinds.count("copper") == 2 and kinds.count("core") == 1 and "prepreg" not in kinds
    thick = [
        float(kicadgen.atoms(kicadgen.child(ly, "thickness"))[0])
        for ly in kicadgen.children(stack, "layer")
        if kicadgen.child(ly, "thickness") is not None
    ]
    assert sum(thick) == pytest.approx(0.8 + 0.02, abs=0.005)  # 0.8 mm board plus both masks
    d.thickness = 0.06
    with pytest.raises(ValueError):
        d.board()  # thinner than its own copper


@needs_libs
def test_one_pads_place_comes_from_the_design_not_from_a_scan_or_a_sum():
    """3 projects wrote `next(b for b in d.pad_boxes() if ...)` before each hand track, 15 times in 7
    files, and 1 redid the generator's rotation from a table. P1 step 2: a coordinate is never
    worked out by hand."""
    d = divider()
    assert d.pad_at("R1", "1") == (107.675, 102.5) and d.pad_at("R1", "2") == (109.325, 102.5)
    box = d.pad_box("R1", "1")
    assert (box.layer, box.net) == ("F.Cu", "VIN")
    assert (round(box.x2 - box.x1, 4), round(box.y2 - box.y1, 4)) == (0.8, 0.95)
    # a through-hole pad is on every copper layer; a number as an int is taken as its text
    assert d.pad_at("J1", "2") == d.pad_at("J1", "2", layer="B.Cu") == d.pad_at("J1", 2) == (103.0, 105.04)
    # a part on the back, turned: what pad_boxes() gives, mirrored and turned by the generator
    r2 = next(p for p in d.parts if p.ref == "R2")
    r2.pcb_layer, r2.pcb_rot = "B.Cu", 90
    assert d.pad_at("R2", "1") == (108.5, 107.325) and d.pad_at("R2", "2") == (108.5, 105.675)
    assert d.pad_box("R2", "1").layer == "B.Cu"
    every = {(b.ref, b.number, b.layer): b for b in d.pad_boxes()}
    assert d.pad_box("R2", "1") == every[("R2", "1", "B.Cu")]
    # a miss says what is there
    for call, said in (
        (lambda: d.pad_at("R9", "1"), "pad_box: no part 'R9' in the design"),
        (lambda: d.pad_at("R1", "3"), "pad_box: R1 has no pad '3'; its pads are 1, 2"),
        (lambda: d.pad_at("R1", "1", layer="B.Cu"), "pad_box: R1 pad 1 has no copper on B.Cu; it is on F.Cu"),
        (lambda: d.pad_at("R1", "1", which=1), "pad_box: R1 has 1 pad numbered 1 on F.Cu; which=1"),
    ):
        with pytest.raises(ValueError) as refused:
            call()
        assert str(refused.value) == said


def stackup_of(board: Path) -> tuple[kicadgen.Node, str]:
    """A board file's stackup and its thickness, cut out of the file's head: a board can be 45 MB."""
    with board.open(encoding="utf-8") as handle:
        head = handle.read(20000)
    start = head.index("(stackup")
    depth = 0
    for end in range(start, len(head)):
        depth += {"(": 1, ")": -1}.get(head[end], 0)
        if depth == 0:
            break
    return kicadgen.parse(head[start : end + 1]), re.search(r"\(thickness ([\d.]+)\)", head).group(1)


def look_of(stack: kicadgen.Node) -> dict[str, str]:
    """Each colour a stackup names, by layer, and its finish."""
    found = {"finish": kicadgen.atoms(kicadgen.child(stack, "copper_finish"))[0]}
    for layer in kicadgen.children(stack, "layer"):
        if kicadgen.child(layer, "color") is not None:
            found[kicadgen.atoms(layer)[0]] = kicadgen.atoms(kicadgen.child(layer, "color"))[0]
    return found


@needs_libs
def test_a_design_names_its_mask_colour_its_legend_colour_and_its_finish():
    """5 of the 6 example projects wrote these 3 values by overriding the private `_stackup`."""
    d = divider()
    d.mask_color, d.silk_color, d.copper_finish = "#0B0C0EFF", "White", "Immersion silver"
    text = d.board()
    # A two-layer board at 1.6 mm has no stackup of its own; a colour or a finish writes one.
    stack = kicadgen.child(kicadgen.child(kicadgen.parse(text), "setup"), "stackup")
    assert look_of(stack) == {
        "finish": "Immersion silver",
        "F.SilkS": "White",
        "F.Mask": "#0B0C0EFF",
        "B.Mask": "#0B0C0EFF",
        "B.SilkS": "White",
    }
    # KiCad writes a layer's colour after its type and before its thickness.
    mask = next(ly for ly in kicadgen.children(stack, "layer") if kicadgen.atoms(ly)[0] == "F.Mask")
    assert [c[0] for c in mask[2:]] == ["type", "color", "thickness"]
    assert '(color "#0B0C0EFF")' in text and '(copper_finish "Immersion silver")' in text
    # 1 of the 3 alone writes the stackup too, and leaves the other 2 as they were.
    d = divider()
    d.copper_finish = "ENIG"
    stack = kicadgen.child(kicadgen.child(kicadgen.parse(d.board()), "setup"), "stackup")
    assert look_of(stack) == {"finish": "ENIG"}
    d = divider()
    d.mask_color = "Red"
    stack = kicadgen.child(kicadgen.child(kicadgen.parse(d.board()), "setup"), "stackup")
    assert look_of(stack) == {"finish": "None", "F.Mask": "Red", "B.Mask": "Red"}
    # A design that names none writes the stackup it wrote before.
    stack = kicadgen.child(kicadgen.child(kicadgen.parse(four_layer_divider().board()), "setup"), "stackup")
    assert look_of(stack) == {"finish": "None"}


@pytest.mark.parametrize(
    "name, value, said",
    [
        (
            "mask_color",
            "black",
            "mask_color is 'black'. KiCad names Green, Red, Blue, Purple, Black, White, Yellow.",
        ),
        ("silk_color", "#FFF", 'Any other colour is "#RRGGBBAA"'),
        (
            "copper_finish",
            "HASL",
            "copper_finish is 'HASL'. KiCad names None, ENIG, ENEPIG, HAL SnPb, HAL lead-free,",
        ),
    ],
)
@needs_libs
def test_a_colour_or_a_finish_kicad_does_not_name_is_refused(name, value, said):
    d = divider()
    setattr(d, name, value)
    with pytest.raises(ValueError) as refused:
        d.board()
    assert said in str(refused.value)


EXAMPLE_BOARDS = (
    "anc-speaker/v0.1/hush.kicad_pcb",
    "fire-alarm-communicator/v0.1/herald.kicad_pcb",
    "ring-mouse/v0.4/power/signet_power.kicad_pcb",
    "snapdragon-dev-board/v0.2/wyvern.kicad_pcb",
    "threadripper-matx/v0.3/basalt.kicad_pcb",
)


@pytest.mark.parametrize("board", EXAMPLE_BOARDS)
def test_the_3_fields_write_the_stackup_an_example_board_carries(board):
    """Each of these boards got its colours from an override of `_stackup` in its design file. The 3
    fields, set to the values the committed board names, write the same stackup byte for byte."""
    kept, thickness = stackup_of(ROOT / "examples" / board)
    look = look_of(kept)
    assert look["F.Mask"] == look["B.Mask"] and look["F.SilkS"] == look["B.SilkS"]
    copper = [ly for ly in kicadgen.children(kept, "layer") if kicadgen.atoms(ly)[0].endswith(".Cu")]
    d = kicadgen.Design(
        name="look",
        namespace=uuid.UUID(int=41),
        copper_layers=len(copper),
        thickness=float(thickness),
        mask_color=look["F.Mask"],
        silk_color=look["F.SilkS"],
        copper_finish=look["finish"],
    )
    written = kicadgen.child(kicadgen.child(kicadgen.parse(d.board()), "setup"), "stackup")
    assert kicadgen.dumps(written) == kicadgen.dumps(kept)


def test_wrlgen_510_presets_have_an_internal_thread_and_glass(tmp_path):
    collar = wrlgen.connector_510()[0]
    bore = [math.hypot(x, y) for x, y, z in collar.vertices if 0.7 < z < 3.9 and math.hypot(x, y) < 4.0]
    assert 3.22 < min(bore) < 3.24 and 3.49 < max(bore) < 3.51  # M7 x 0.5: crests at the minor radius
    out = tmp_path / "cart.wrl"
    wrlgen.write_wrl(out, wrlgen.cartridge_510(), "test")
    assert "transparency 0.60" in out.read_text()  # the glass tank shows the oil
    for preset in ("connector-510", "cartridge-510", "pouch-cell", "display-module"):
        assert wrlgen.main([preset, str(tmp_path / f"{preset}.wrl")]) == 0


@needs_libs
def test_via_check_treats_a_non_plated_hole_as_board_edge():
    """A stitching via beside a USB-C receptacle's plastic peg: the DRC wants edge clearance from the
    peg's hole (M26), not just hole-to-hole spacing."""
    d = divider()
    d.add(
        "J5",
        "Connector:USB_C_Receptacle_USB2.0_16P",
        "USB-C",
        "Connector_USB:USB_C_Receptacle_G-Switch_GT-USB-7051x",
        sch_at=(50.8, 76.2),
        pcb_at=(105.0, 105.0),
        pcb_rot=90,
        pcb_layer="B.Cu",
        nets={"A1": "GND", "B1": "GND", "A12": "GND", "B12": "GND", "SH": "GND"},
    )
    boxes = d.pad_boxes()
    peg = next(b for b in boxes if b.ref == "J5" and b.kind == "np_thru_hole" and b.y2 < 105.0)
    cy = (peg.y1 + peg.y2) / 2
    near = peg.x2 + 0.3 + 0.2  # the via's copper 0.2 mm from the hole: inside the 0.3 mm edge clearance
    clear = peg.x2 + 0.3 + 0.35
    assert not d._via_fits(near, cy, 0.3, 0.3, "GND", boxes, tracks=False)
    assert d._via_fits(clear, cy, 0.3, 0.3, "GND", boxes, tracks=False)


@needs_libs
def test_router_keeps_edge_clearance_from_a_non_plated_hole():
    """The router sees a non-plated hole grown to the board-edge clearance the DRC applies to it (M33):
    the receptacle's 0.66 mm peg hole becomes a 0.66 + 2 x (0.3 - 0.2) mm obstacle, not 0.76."""
    d = divider()
    d.add(
        "J5",
        "Connector:USB_C_Receptacle_USB2.0_16P",
        "USB-C",
        "Connector_USB:USB_C_Receptacle_G-Switch_GT-USB-7051x",
        sch_at=(50.8, 76.2),
        pcb_at=(105.0, 105.0),
        pcb_rot=90,
        pcb_layer="B.Cu",
        nets={"A1": "GND", "B1": "GND", "A12": "GND", "B12": "GND", "SH": "GND"},
    )
    assert d.edge_clearance == 0.3 and d.clearance == 0.2
    dsn = d.dsn()
    assert 'Pad_circle_860x860_um_TH "NPTH0"' in dsn, [ln for ln in dsn.splitlines() if "NPTH" in ln]
    assert "Pad_circle_760x760_um_TH" not in dsn


@needs_libs
@needs_kicad
def test_keepout_reaches_kicad_the_router_and_the_via_check(tmp_path):
    d = divider()
    area = kicadgen.Design.circle(106.0, 108.5, 1.2)
    d.keepout(area, layers=("F.Cu",), name="shell")
    board = d.board()
    assert '(name "shell")' in board and "(tracks not_allowed)" in board and "(copperpour allowed)" in board
    assert '(keepout "shell" (polygon F.Cu 0 ' in d.dsn()
    boxes = d.pad_boxes()
    assert not d._via_fits(106.0, 108.5, 0.3, 0.3, "GND", boxes, tracks=False)  # inside
    assert not d._via_fits(
        106.0, 108.5 - 1.2 - 0.2, 0.3, 0.3, "GND", boxes, tracks=False
    )  # copper over the edge
    assert d._via_fits(106.0, 108.5 - 1.2 - 0.4, 0.3, 0.3, "GND", boxes, tracks=False)  # clear of it
    with pytest.raises(ValueError):
        d.keepout(area, layers=("F.SilkS",))
    d.track("OUT", [(104.0, 108.5), (108.0, 108.5)], "F.Cu")  # straight through the area
    d.write(tmp_path)
    code, gates = run_cli("drc", tmp_path)
    drc = next(g for g in gates if g["gate"] == "drc")
    report = json.loads((tmp_path / "build" / "drc.json").read_text())
    kinds = {v["type"] for v in report["violations"]}
    assert "items_not_allowed" in kinds, (drc, kinds)  # KiCad read the zone as a keepout


# ------------------------------------------------------------- four layers


def four_layer_divider() -> kicadgen.Design:
    """The divider on four layers: a ground plane on In1.Cu, In2.Cu free for routing."""
    d = divider()
    d.copper_layers = 4
    d.plane_layers = ("In1.Cu",)
    d.zone("GND", layers=("In1.Cu",), connect="solid")
    return d


def walled_off_ground_pad(d: kicadgen.Design) -> None:
    """Hand routes for every net; OUT rings R2's ground pad on the top face, an island there."""
    d.track("VIN", [(103.0, 102.5), (107.675, 102.5)], "F.Cu")
    d.track("OUT", [(103.0, 105.04), (106.5, 105.04), (107.675, 106.5)], "F.Cu")
    d.track("OUT", [(109.325, 102.5), (109.325, 103.8), (110.3, 104.6), (110.3, 105.5)], "F.Cu")
    ring = [(107.675, 106.5), (108.4, 106.5), (108.4, 105.5), (110.3, 105.5), (110.3, 107.5)]
    d.track("OUT", [*ring, (108.4, 107.5), (108.4, 106.5)], "F.Cu")


@needs_libs
def test_four_layer_board_writes_inner_layers_and_hides_the_plane_from_the_router():
    d = four_layer_divider()
    board = d.board()
    assert '(4 "In1.Cu" signal)' in board and '(6 "In2.Cu" signal)' in board
    assert '(layers "In1.Cu")' in board  # the plane's zone
    stack = kicadgen.child(kicadgen.child(kicadgen.parse(board), "setup"), "stackup")
    thick = [
        float(kicadgen.atoms(kicadgen.child(ly, "thickness"))[0])
        for ly in kicadgen.children(stack, "layer")
        if kicadgen.child(ly, "thickness") is not None
    ]
    assert sum(thick) == pytest.approx(1.6 + 0.02, abs=0.005)  # 1.6 mm board plus both masks
    dsn = d.dsn()
    assert "In1.Cu" not in dsn  # the router never sees the plane
    assert "(layer In2.Cu (type signal) (property (index 1)))" in dsn
    assert "(layer B.Cu (type signal) (property (index 2)))" in dsn
    assert '(padstack "Via[0-2]_600:300_um"' in dsn
    via = dsn.split('(padstack "Via[0-2]_600:300_um"')[1].split("(attach")[0]
    assert via.count("(shape (circle") == 3  # copper on every layer the router routes
    through = [ps for ps in dsn.split("(padstack ")[1:] if ps.split()[0].endswith('_TH"')]
    assert through and all(" In2.Cu " in ps.split("(attach")[0] for ps in through)  # pads too
    d.track("OUT", [(104.0, 108.5), (108.0, 108.5)], "In2.Cu")
    assert any(s[4] == "In2.Cu" for s in d.segments)
    with pytest.raises(ValueError, match="In1.Cu"):
        d.track("OUT", [(104.0, 108.5), (108.0, 108.5)], "In1.Cu")  # a plane takes no track
    d.plane_layers = ("F.Cu",)
    with pytest.raises(ValueError, match="inner layer"):
        d.board()
    d.plane_layers = ()
    d.copper_layers = 3
    with pytest.raises(ValueError, match="even"):
        d.board()


@needs_libs
@needs_kicad
@needs_router
def test_four_layer_board_routes_green_around_its_plane(tmp_path):
    """FreeRouting on the three routing layers; KiCad fills the plane round the router's vias."""
    needs_kicad_python()
    d = four_layer_divider()
    summary = kicadgen.route(d, tmp_path / "build" / "route", passes=10, timeout=600)
    assert summary["segments"] > 0, summary
    assert all(s[4] != "In1.Cu" for s in d.segments)
    d.write(tmp_path)
    rated(tmp_path)
    code, records = run_cli("gates", tmp_path, "--out", tmp_path / "build")
    assert code == 0, records


@needs_libs
@needs_kicad
def test_island_stitching_drops_a_via_to_an_inner_plane_and_passes_the_gates(tmp_path):
    """The walled-off top pad with only the inner plane under it: the via lands on In1.Cu, and the
    four-layer board passes every gate with gerbers for both inner layers."""
    needs_kicad_python()
    d = four_layer_divider()
    d.zone("GND", layers=("F.Cu",), connect="solid")
    walled_off_ground_pad(d)
    d.write(tmp_path)
    assert d.islands == []
    assert len([v for v in d.vias if v[0] == "GND"]) == 1
    rated(tmp_path)
    code, records = run_cli("gates", tmp_path, "--out", tmp_path / "build")
    assert code == 0, records
    assert {r["gate"]: r["status"] for r in records}["drc"] == "pass"
    gerbers = " ".join(next(r for r in records if r["gate"] == "export")["details"]["gerber_files"])
    assert "In1_Cu" in gerbers and "In2_Cu" in gerbers, gerbers


@needs_libs
@needs_kicad
def test_island_stitching_keeps_clear_of_tracks_on_the_layers_a_via_passes(tmp_path):
    """The same island with an In2.Cu track of another net under all of it: a via there would short
    to the track, so none is placed and the island is reported (P17)."""
    needs_kicad_python()
    d = four_layer_divider()
    d.zone("GND", layers=("F.Cu",), connect="solid")
    walled_off_ground_pad(d)
    d.track("OUT", [(108.6, 106.5), (110.1, 106.5)], "In2.Cu")
    d.write(tmp_path)
    near = [
        (x, y)
        for net, (x, y), size, _ in d.vias
        if net == "GND"
        and kicadgen._seg_dist((x, y), (108.6, 106.5), (110.1, 106.5)) < size / 2 + 0.125 + 0.2
    ]
    assert near == [] and d.islands, (near, d.islands)


# ------------------------------------------------------------- custom pads

QFN28 = "Package_DFN_QFN:QFN-28_4x4mm_P0.5mm"  # corner pads are chamfered custom shapes


@needs_libs
def test_custom_pad_is_sized_from_its_primitives():
    """A custom pad's `size` is its anchor only; the via checks need the copper (M38)."""
    pads = {p.number: p for p in kicadgen.load_footprint(QFN28).pads}
    corner, side = pads["1"], pads["2"]
    assert corner.shape == "custom" and side.shape == "roundrect"
    # A 0.665 x 0.16 polygon drawn with a 0.09 stroke: 0.755 x 0.25, the side pads' width.
    assert (corner.w, corner.h) == pytest.approx((0.755, 0.25), abs=1e-6)


MIC = "Sensor_Audio:Infineon_PG-LLGA-5-2"  # pad 5 is a ring round the port, off its anchor


def _inside(poly: list[tuple[float, float]], x: float, y: float) -> bool:
    inside = False
    for (ax, ay), (bx, by) in zip(poly, poly[1:] + poly[:1], strict=True):
        if (ay > y) != (by > y) and x < ax + (y - ay) * (bx - ax) / (by - ay):
            inside = not inside
    return inside


@needs_libs
def test_a_custom_pad_reaches_the_router_as_its_outline_not_a_box_round_its_anchor():
    """The mic's ground pad is a ring 0.81 mm round its port, its anchor 0.81 mm off the ring's centre.
    A box centred on the anchor that covers the ring (3.7 x 2.08 mm) covered the mic's 4 other pads,
    and the router connected none of them (Hush v0.1). The DSN gives the router the pad's outline."""
    pads = {p.number: p for p in kicadgen.load_footprint(MIC).pads}
    ring = pads["5"]
    assert ring.shape == "custom" and ring.outline
    # The outline in the footprint's frame: turned by the pad's angle about its anchor.
    a = math.radians(ring.angle)
    outline = [(ring.x + u * math.cos(a) + v * math.sin(a), ring.y - u * math.sin(a) + v * math.cos(a))
               for u, v in ring.outline]  # fmt: skip
    assert _inside(outline, 0.68, 0.0)  # the port's centre, inside the ring
    for n in ("1", "2", "3", "4"):
        assert not _inside(outline, pads[n].x, pads[n].y), n
    # The router gets that polygon, and every other pad keeps its rectangle.
    d = kicadgen.Design(name="mic", namespace=uuid.UUID(int=129), outline=(100.0, 100.0, 110.0, 110.0))
    d.add("MIC1", "Sensor_Audio:IM73A135V01", "IM73A135V01", MIC, sch_at=(50.8, 50.8), pcb_at=(105.0, 105.0),
          nets={"1": "OUTP", "2": "VDD", "3": "OUTN", "4": "GND", "5": "GND"})  # fmt: skip
    dsn = d.dsn()
    pin5 = next(ln for ln in dsn.splitlines() if ln.strip().startswith("(pin") and '"5"' in ln)
    name = pin5.split()[1]
    stack = dsn.split(f'(padstack "{name}"')[1].split("(attach off)")[0]
    assert "(shape (polygon F.Cu 0 " in stack and "(rect" not in stack
    nums = [int(v) / 10000 for v in stack.split("(polygon F.Cu 0 ")[1].split(")")[0].split()]
    poly = [(x + ring.x, -y + ring.y) for x, y in zip(nums[::2], nums[1::2], strict=True)]
    for n in ("1", "2", "3", "4"):
        assert not _inside(poly, pads[n].x, pads[n].y), n


@needs_libs
@needs_kicad
def test_back_face_custom_pads_mirror_their_shapes_and_keep_clearance(tmp_path):
    """A QFN on the bottom face: each corner pad's chamfer must face its neighbour round the corner,
    as on the top face; unmirrored shapes left 0.03 mm between corner pads (M38)."""
    d = kicadgen.Design(name="qfn_back", namespace=uuid.UUID(int=38), outline=(100.0, 100.0, 110.0, 110.0))
    d.add(
        "U1",
        "MCU_ST_STM32G0:STM32G031G8Ux",
        "STM32G031G8U6",
        QFN28,
        sch_at=(50.8, 50.8),
        pcb_at=(105.0, 105.0),
        pcb_layer="B.Cu",
        nets={"3": "VDD", "4": "GND"},
    )
    board = kicadgen.parse(d.board())
    fp = kicadgen.child(board, "footprint")
    pad1 = next(p for p in kicadgen.children(fp, "pad") if p[1] == "1")
    poly = kicadgen.child(kicadgen.child(pad1, "primitives"), "gr_poly")
    ys = [float(kicadgen.atoms(xy)[1]) for xy in kicadgen.children(kicadgen.child(poly, "pts"), "xy")]
    lib = kicadgen.load_footprint(QFN28).node
    lib_pad1 = next(p for p in kicadgen.children(lib, "pad") if p[1] == "1")
    lib_poly = kicadgen.child(kicadgen.child(lib_pad1, "primitives"), "gr_poly")
    lib_ys = [float(kicadgen.atoms(xy)[1]) for xy in kicadgen.children(kicadgen.child(lib_poly, "pts"), "xy")]
    assert ys == [-y for y in lib_ys]
    d.write(tmp_path)
    run_cli("drc", tmp_path)
    report = json.loads((tmp_path / "build" / "drc.json").read_text())
    clearance = [v for v in report["violations"] if v["type"] == "clearance"]
    assert clearance == [], clearance


# ------------------------------------------------------------- hand vias


@needs_libs
def test_check_vias_names_what_a_hand_via_hits():
    """A via passes every layer: one in a keepout or on another net's pad on either face is
    reported with what it hits, before any routing (M40, M41)."""
    d = divider()
    d.keepout(kicadgen.Design.circle(110.0, 108.5, 1.0), layers=("F.Cu",), name="shell")
    d.via("OUT", 110.0, 108.5)  # in the keepout
    d.via("VIN", 109.325, 106.5)  # on R2's ground pad, a top-face pad
    d.via("VIN", 104.0, 108.58)  # diagonal to J1's round ground pad: clear as a circle, not as its box
    d.via("GND", 101.2, 101.2)  # clear
    problems = d.check_vias()
    assert any("(110, 108.5): in keepout 'shell'" in p for p in problems), problems
    assert any("(109.325, 106.5): on R2.2 (GND, F.Cu)" in p for p in problems), problems
    assert not any("(104, 108.58)" in p for p in problems), problems
    assert not any("(101.2, 101.2)" in p for p in problems), problems
    # Two vias of one net may sit closer than two copper clearances; only their holes are held apart.
    d2 = divider()
    d2.via("GND", 106.0, 109.0, 0.8, 0.4)
    d2.via("GND", 106.8, 109.0, 0.8, 0.4)
    assert d2.check_vias() == []
    d2.via("GND", 106.4, 109.0, 0.8, 0.4)  # holes 0.0 mm apart
    assert any("on the GND via" in p for p in d2.check_vias())


@needs_libs
def test_check_vias_holds_each_pair_of_nets_to_their_classes_clearance():
    """Between two nets the clearance is the larger of their net classes', as in KiCad's DRC, not the
    board's default: a via 0.17 mm from a track is clear when both nets' classes allow 0.15 mm, and
    held to 0.2 mm when one of them has no class. A gap of exactly the clearance is clear."""
    d = divider()
    d.track("OUT", [(105.0, 109.2), (107.0, 109.2)], "F.Cu", width=0.2)
    d.via("VIN", 106.0, 109.2 - 0.3 - 0.1 - 0.17)  # 0.17 mm from the track's edge
    assert any("on a /OUT track" in p for p in d.check_vias())  # the board's 0.2 mm
    d.net_classes = {
        "Tight": {"width": 0.2, "clearance": 0.15, "via": 0.6, "via_drill": 0.3, "nets": ["OUT", "VIN"]}
    }
    assert d.check_vias() == []
    d.net_classes["Tight"]["nets"] = ["OUT"]  # VIN in no class: 0.2 mm
    assert any("on a /OUT track" in p for p in d.check_vias())
    d.net_classes = {}
    d.vias[-1] = ("VIN", (106.0, 109.2 - 0.3 - 0.1 - 0.2), *d.vias[-1][2:])  # exactly 0.2 mm
    assert d.check_vias() == []


@needs_libs
def test_check_vias_finds_across_its_grid_what_holding_each_via_to_everything_finds():
    """Each via is held only to the items filed in its own cell of a grid, every item filed within its
    reach. A track whose ends are far from a via, 2 vias on either side of a cell's edge and a via near
    a drilled pad are found as before, in the same order: the check compared every via with every item
    and took a minute on a socket's 7000 vias."""
    d = divider()
    d.track("OUT", [(101.0, 102.0), (111.0, 102.0)], "B.Cu", width=0.2)  # its ends 5 mm from the via
    d.via("VIN", 106.0, 102.4)
    # The grid's cells are under 2 mm here, so a row of vias 0.5 mm apart over 2 mm crosses an edge.
    for x in (101.0, 101.5, 102.0, 102.5, 103.0):
        d.via("GND" if x % 1 else "VIN", x, 104.6)
    for x, y in ((104.0, 108.0), (104.1, 107.6), (110.0, 109.0)):
        d.via("VIN", x, y)
    boxes = d.pad_boxes()
    everything = [
        f"{net} via at ({kicadgen.fmt(x)}, {kicadgen.fmt(y)}): {problem}"
        for i, (net, (x, y), size, drill) in enumerate(d.vias)
        for problem in d._via_problems(x, y, size / 2, drill, net, boxes, skip_via=i, same_net_vias=False)
    ]
    assert any("(106, 102.4): on a /OUT track" in p for p in everything), everything
    assert any("on the GND via" in p for p in everything), everything
    assert d.check_vias() == everything


@needs_libs
def test_design_command_reports_a_hand_via_problem_and_fails(tmp_path):
    design = tmp_path / "design.py"
    design.write_text(
        "import sys, uuid\n"
        f"sys.path.insert(0, {str(ROOT / 'tools')!r})\n"
        "import kicadgen\n"
        "def build():\n"
        "    d = kicadgen.Design(name='gen_divider', namespace=uuid.UUID(int=9),\n"
        "                        outline=(100.0, 100.0, 112.0, 110.0))\n"
        "    d.power_nets = {'GND': 'GND', 'VIN': 'VBUS'}\n"
        "    d.flagged_nets = ['GND', 'VIN']\n"
        "    r = 'Resistor_SMD:R_0603_1608Metric'\n"
        "    hdr = 'Connector_PinHeader_2.54mm:PinHeader_1x03_P2.54mm_Vertical'\n"
        "    d.add('J1', 'Connector_Generic:Conn_01x03', 'IN', hdr, sch_at=(50.8, 50.8),\n"
        "          pcb_at=(103.0, 102.5), nets={'1': 'VIN', '2': 'OUT', '3': 'GND'})\n"
        "    d.add('R1', 'Device:R', '10k', r, sch_at=(71.12, 45.72), pcb_at=(108.5, 102.5),\n"
        "          nets={'1': 'VIN', '2': 'OUT'})\n"
        "    d.add('R2', 'Device:R', '10k', r, sch_at=(71.12, 58.42), pcb_at=(108.5, 106.5),\n"
        "          nets={'1': 'OUT', '2': 'GND'})\n"
        "    d.via('VIN', 109.325, 106.5)\n"
        "    return d\n",
        encoding="utf-8",
    )
    code, records = run_cli("design", design, "--out", tmp_path / "out")
    assert code == 1, records
    assert records["via_problems"] == ["VIN via at (109.325, 106.5): on R2.2 (GND, F.Cu)"], records
    assert (tmp_path / "out" / "gen_divider.kicad_pcb").is_file()  # still written, for the DRC


# ------------------------------------------------------------- parts keep-outs (M87)

# Over R2's east half: R2 (0603 at 108.5, 106.5) has its courtyard at x 107.02..109.98, y 105.77..107.23.
STRIP = [(109.0, 105.0), (111.0, 105.0), (111.0, 108.0), (109.0, 108.0)]


@needs_libs
def test_parts_keepout_keeps_footprints_out_and_lets_copper_through():
    """A mechanical neighbour (a strip standing on the face) as a design keep-out: KiCad gets a rule
    area with footprints disallowed, the router nothing, and the via check lets vias through."""
    d = divider()
    d.keepout(STRIP, layers=("F.Cu",), name="strip", parts=True, copper=False)
    block = d.board().split('(name "strip")')[1].split("(polygon")[0]
    assert "(footprints not_allowed)" in block, block
    assert "(tracks allowed)" in block and "(vias allowed)" in block, block
    assert '"strip"' not in d.dsn()  # FreeRouting moves no part
    assert d.check_parts() == ["R2 (courtyard 107.02..109.98, 105.77..107.23) in keepout 'strip'"]
    assert d.keepout_at(110.0, 106.5, 0.3) is None and d.check_vias() == []
    r2 = next(p for p in d.parts if p.ref == "R2")
    r2.pcb_layer = "B.Cu"  # under the board, not under the strip
    assert d.check_parts() == []
    d.keepout(STRIP, layers=("F.Cu",), name="shell", parts=True)  # copper too: vias stay out
    assert d.keepout_at(110.0, 106.5, 0.3) == "shell"
    with pytest.raises(ValueError, match="parts=True"):
        d.keepout(STRIP, copper=False)


@needs_libs
@needs_kicad
def test_kicad_drc_reports_a_part_in_a_parts_keepout(tmp_path):
    d = divider()
    d.keepout(STRIP, layers=("F.Cu",), name="strip", parts=True, copper=False)
    d.write(tmp_path)
    run_cli("drc", tmp_path)
    report = json.loads((tmp_path / "build" / "drc.json").read_text())
    hits = [v for v in report["violations"] if v["type"] == "items_not_allowed"]
    assert [i["description"] for v in hits for i in v["items"]] == ["Footprint R2"], hits
    assert "strip" in hits[0]["description"]


@needs_libs
def test_design_command_fails_on_a_part_in_a_parts_keepout(tmp_path):
    design = tmp_path / "design.py"
    design.write_text(
        "import sys, uuid\n"
        f"sys.path.insert(0, {str(ROOT / 'tools')!r})\n"
        "import kicadgen\n"
        "def build():\n"
        "    d = kicadgen.Design(name='gen_divider', namespace=uuid.UUID(int=9),\n"
        "                        outline=(100.0, 100.0, 112.0, 110.0))\n"
        "    r = 'Resistor_SMD:R_0603_1608Metric'\n"
        "    d.add('R2', 'Device:R', '10k', r, sch_at=(71.12, 58.42), pcb_at=(108.5, 106.5),\n"
        "          nets={'1': 'OUT', '2': 'GND'})\n"
        f"    d.keepout({STRIP!r}, name='strip', parts=True, copper=False)\n"
        "    return d\n",
        encoding="utf-8",
    )
    code, records = run_cli("design", design, "--out", tmp_path / "out")
    assert code == 1, records
    assert records["part_problems"] == ["R2 (courtyard 107.02..109.98, 105.77..107.23) in keepout 'strip'"]
    assert (tmp_path / "out" / "gen_divider.kicad_pcb").is_file()  # still written, for the DRC


# ------------------------------------------------------------- via sizes against the rules


@needs_libs
def test_check_via_rules_names_every_via_size_the_board_refuses():
    """The router places the default and net class vias, so the DRC of an unrouted board never
    sees them: their sizes are checked against the board's own rules before routing (M46)."""
    d = divider()
    assert d.check_via_rules() == []  # 0.6 / 0.3, the defaults
    d.via_size, d.via_drill = 0.5, 0.25  # the hole only: 0.25 < 0.3; 0.5 is the minimum via; ring 0.125
    d.net_classes = {
        "Power": {"width": 0.4, "clearance": 0.2, "via": 0.45, "via_drill": 0.3, "nets": ["VIN"]}
    }
    d.via("GND", 101.2, 101.2, 0.6, 0.2)  # the hole only: ring 0.2
    assert d.check_via_rules() == [
        "default via: drill 0.25 is below the board's minimum hole 0.3",
        "net class Power via: diameter 0.45 is below the board's minimum via 0.5",
        "net class Power via: annular ring 0.075 is below the board's minimum 0.1",
        "GND via at (101.2, 101.2): drill 0.2 is below the board's minimum hole 0.3",
    ]
    # A fab that drills 0.2 mm: the rule is lowered in `rules`, and the project file carries it.
    d.rules = {"min_through_hole_diameter": 0.2}
    assert d.check_via_rules() == [
        "net class Power via: diameter 0.45 is below the board's minimum via 0.5",
        "net class Power via: annular ring 0.075 is below the board's minimum 0.1",
    ]
    rules = json.loads(d.project())["board"]["design_settings"]["rules"]
    assert rules["min_through_hole_diameter"] == 0.2
    assert rules["min_via_diameter"] == 0.5


@needs_libs
def test_design_command_refuses_a_router_via_below_the_minimum_hole(tmp_path):
    design = tmp_path / "design.py"
    design.write_text(
        "import sys, uuid\n"
        f"sys.path.insert(0, {str(ROOT / 'tools')!r})\n"
        "import kicadgen\n"
        "def build():\n"
        "    d = kicadgen.Design(name='gen_divider', namespace=uuid.UUID(int=9),\n"
        "                        outline=(100.0, 100.0, 112.0, 110.0), via_size=0.5, via_drill=0.25)\n"
        "    d.power_nets = {'GND': 'GND', 'VIN': 'VBUS'}\n"
        "    d.flagged_nets = ['GND', 'VIN']\n"
        "    r = 'Resistor_SMD:R_0603_1608Metric'\n"
        "    hdr = 'Connector_PinHeader_2.54mm:PinHeader_1x03_P2.54mm_Vertical'\n"
        "    d.add('J1', 'Connector_Generic:Conn_01x03', 'IN', hdr, sch_at=(50.8, 50.8),\n"
        "          pcb_at=(103.0, 102.5), nets={'1': 'VIN', '2': 'OUT', '3': 'GND'})\n"
        "    d.add('R1', 'Device:R', '10k', r, sch_at=(71.12, 45.72), pcb_at=(108.5, 102.5),\n"
        "          nets={'1': 'VIN', '2': 'OUT'})\n"
        "    d.add('R2', 'Device:R', '10k', r, sch_at=(71.12, 58.42), pcb_at=(108.5, 106.5),\n"
        "          nets={'1': 'OUT', '2': 'GND'})\n"
        "    return d\n",
        encoding="utf-8",
    )
    code, records = run_cli("design", design, "--out", tmp_path / "out")
    assert code == 1, records
    assert records["via_problems"] == ["default via: drill 0.25 is below the board's minimum hole 0.3"], (
        records
    )


# ------------------------------------------------------- wired schematics


@needs_libs
@pytest.mark.parametrize(
    "rot, pin1, pin2",
    [
        (0, (50.8, 46.99), (50.8, 54.61)),
        (90, (46.99, 50.8), (54.61, 50.8)),
        (180, (50.8, 54.61), (50.8, 46.99)),
        (270, (54.61, 50.8), (46.99, 50.8)),
    ],
)
def test_turned_symbol_pins_are_where_kicad_puts_them(rot, pin1, pin2):
    """The pin positions KiCad's ERC reported for a Device:R at (50.8, 50.8) at each angle."""
    d = kicadgen.Design(name="r", namespace=uuid.UUID(int=11))
    part = d.add("R1", "Device:R", "1k", None, sch_at=(50.8, 50.8), nets={}, sch_rot=rot)
    pins = {p.number: p for p in part.symbol.pins}
    assert d._pin_point(part, pins["1"])[:2] == pytest.approx(pin1)
    assert d._pin_point(part, pins["2"])[:2] == pytest.approx(pin2)


@needs_libs
def test_sch_rot_takes_quarter_turns_only():
    d = kicadgen.Design(name="r", namespace=uuid.UUID(int=12))
    with pytest.raises(ValueError, match="sch_rot"):
        d.add("R1", "Device:R", "1k", None, sch_at=(50.8, 50.8), nets={}, sch_rot=45)


def test_router_crosses_another_net_straight_through():
    r = kicadgen.SchRouter(40, 40, 0)
    r.add_path("A", [(x, 10) for x in range(2, 30)])
    path = r.route("B", {(15, 2): None}, (20, 20), None)
    assert path[0] == (15, 2) and path[-1] == (20, 20)
    r.add_path("B", path)
    (i,) = [k for k, c in enumerate(path) if c[1] == 10]
    assert path[i - 1][0] == path[i][0] == path[i + 1][0]  # vertical through A's row, no bend there
    assert r.node.get(path[i]) is None  # neither net has an end or a bend at the crossing


def test_router_keeps_off_another_nets_end_and_out_of_its_line():
    r = kicadgen.SchRouter(30, 30, 0)
    r.add_path("A", [(5, y) for y in range(5, 21)])  # A ends at (5, 5) and (5, 20)
    across = r.route("B", {(2, 5): None}, (8, 5), None)  # the straight line runs into A's end
    assert across is not None and (5, 5) not in across
    along = r.route("C", {(5, 0): None}, (5, 25), None)  # the straight line runs down A's wire
    assert along is not None and not [c for c in along if c[0] == 5 and 5 <= c[1] <= 20]


def netlist_groups(sch: Path, out: Path) -> set[tuple[tuple[str, str], ...]]:
    """The pin groups of every net of two or more pins in KiCad's netlist of a schematic."""
    net = out / "net.net"
    subprocess.run(
        [engine_program("kicad-cli"), "sch", "export", "netlist", "-o", str(net), str(sch)], check=True
    )
    root = kicadgen.parse(net.read_text(encoding="utf-8"))
    groups = set()
    for n in kicadgen.children(kicadgen.child(root, "nets"), "net"):
        nodes = kicadgen.children(n, "node")
        pins = sorted(
            (kicadgen.atoms(kicadgen.child(x, "ref"))[0], kicadgen.atoms(kicadgen.child(x, "pin"))[0])
            for x in nodes
        )
        if len(pins) > 1:
            groups.add(tuple(pins))
    return groups


def wired_divider() -> kicadgen.Design:
    """The divider with a turned resistor into a capacitor beside it, wired."""
    d = divider()
    d.sch_wires = True
    d.add("R3", "Device:R", "1k", None, sch_at=(88.9, 52.07), nets={"1": "OUT", "2": "TAP"}, sch_rot=90)
    d.add("C1", "Device:C", "1n", None, sch_at=(99.06, 58.42), nets={"1": "TAP", "2": "GND"})
    return d


@needs_libs
@needs_kicad
def test_wired_divider_passes_erc_with_the_netlist_it_declares(tmp_path):
    d = wired_divider()
    d.write(tmp_path)
    code, records = run_cli("erc", tmp_path, "--out", tmp_path / "build", "--strict")
    assert code == 0, records
    sch = tmp_path / "gen_divider.kicad_sch"
    assert netlist_groups(sch, tmp_path) == {
        (("J1", "1"), ("R1", "1")),
        (("J1", "2"), ("R1", "2"), ("R2", "1"), ("R3", "1")),
        (("C1", "2"), ("J1", "3"), ("R2", "2")),
        (("C1", "1"), ("R3", "2")),
    }
    text = sch.read_text(encoding="utf-8")
    assert sorted(re.findall(r'\(label "([^"]+)"', text)) == ["OUT", "TAP"]  # each wired net named once
    assert len(re.findall(r"\(junction\b", text)) >= 1  # OUT tees off to R3
    assert "(at 88.9 52.07 90)" in text  # R3 stands turned


@needs_libs
@needs_kicad
def test_wired_schematic_keeps_the_boards_net_names(tmp_path):
    """A wired net is named by its label, not after a pin, so the board and the schematic agree."""
    d = divider()
    d.sch_wires = True
    d.write(tmp_path)
    code, records = run_cli("drc", tmp_path, "--out", tmp_path / "build")
    parity = records[0]["details"]["counts"]["schematic_parity"]
    assert parity["error"] == 0 and parity["warning"] == 0, records[0]["details"].get("first")


@needs_libs
def test_wired_schematic_labels_the_nets_it_is_told_to():
    d = divider()
    d.sch_wires = True
    d.sch_label_nets = ("OUT",)
    labels = re.findall(r'\(label "([^"]+)"', d.schematic())
    assert labels == ["OUT", "OUT", "OUT"]  # one on each of J1 pin 2, R1 pin 2, R2 pin 1


BANKED = """(kicad_symbol_lib (version 20241209) (generator "test")
  (symbol "TWO_BANKS" (pin_names (offset 0.762)) (exclude_from_sim no) (in_bom yes) (on_board yes)
    (property "Reference" "U" (at 0 5.08 0) (effects (font (size 1.27 1.27))))
    (property "Value" "TWO_BANKS" (at 0 7.62 0) (effects (font (size 1.27 1.27))))
    (property "Footprint" "" (at 0 0 0) (effects (font (size 1.27 1.27)) (hide yes)))
    (property "Datasheet" "" (at 0 0 0) (effects (font (size 1.27 1.27)) (hide yes)))
    (property "Description" "" (at 0 0 0) (effects (font (size 1.27 1.27)) (hide yes)))
    (symbol "TWO_BANKS_0_1"
      (rectangle (start -5.08 2.54) (end 5.08 -2.54)
        (stroke (width 0.254) (type default)) (fill (type background)))
      (rectangle (start 20.32 2.54) (end 30.48 -2.54)
        (stroke (width 0.254) (type default)) (fill (type background)))
      (text "BANK B" (at 25.4 3.81 0) (effects (font (size 1.27 1.27)))))
    (symbol "TWO_BANKS_1_1"
      (pin bidirectional line (at -7.62 0 0) (length 2.54)
        (name "A1" (effects (font (size 1.27 1.27)))) (number "1" (effects (font (size 1.27 1.27)))))
      (pin bidirectional line (at 7.62 0 180) (length 2.54)
        (name "A2" (effects (font (size 1.27 1.27)))) (number "2" (effects (font (size 1.27 1.27)))))
      (pin bidirectional line (at 17.78 0 0) (length 2.54)
        (name "B1" (effects (font (size 1.27 1.27)))) (number "3" (effects (font (size 1.27 1.27)))))
      (pin bidirectional line (at 33.02 0 180) (length 2.54)
        (name "B2" (effects (font (size 1.27 1.27)))) (number "4" (effects (font (size 1.27 1.27))))))
    (embedded_fonts no)))
"""


@needs_libs
def test_a_symbol_drawn_as_banks_is_wired_between_its_banks(tmp_path):
    """A part of a thousand pins is drawn as banks side by side, each with pins left and right. The
    banks' bounding box covers the pins between 2 banks, and the wiring refused them; each bank is
    blocked on its own now. A library symbol keeps its one body: a connector's pin rectangles sit
    inside its outline."""
    lib = tmp_path / "banked.kicad_sym"
    lib.write_text(BANKED, encoding="utf-8")
    d = divider()
    d.sch_wires = True
    d.symbol_dirs = {"T": lib}
    d.add("U1", "T:TWO_BANKS", "TWO_BANKS", None, sch_at=(101.6, 50.8), nets={"2": "BUS", "3": "BUS"})
    banks = kicadgen.symbol_banks(d.parts[-1].symbol)
    assert banks == [(-5.08, -2.54, 5.08, 2.54), (20.32, -2.54, 30.48, 2.54)]
    text = d.schematic()  # pins 2 and 3 face each other between the banks; before, it raised
    wires = re.findall(r"\(wire\s*\(pts\s*\(xy ([\d.]+) ([\d.]+)\)\s*\(xy ([\d.]+) ([\d.]+)\)", text)
    between = sorted(
        (min(float(a), float(c)), max(float(a), float(c)))
        for a, b, c, e in wires
        if b == e == "50.8" and 109.22 <= min(float(a), float(c)) and max(float(a), float(c)) <= 119.38
    )
    assert between and between[0][0] == 109.22 and between[-1][1] == 119.38  # pin 2's end to pin 3's
    assert all(p[1] == q[0] for p, q in zip(between, between[1:], strict=False))  # 1 unbroken run
    conn = kicadgen.load_symbol("Connector_Generic:Conn_02x04_Odd_Even")
    assert kicadgen.symbol_banks(conn) == [kicadgen.symbol_box(conn)]


@needs_libs
def test_a_sheet_of_a0_is_written_and_wired_across_its_width():
    """A processor of a thousand pins and its memory slots need a sheet past A1; the wiring grid takes
    the sheet's size, so a part at the far edge of A0 is wired, and a size with no paper is refused."""
    d = divider()
    d.sch_wires = True
    d.sheet = "A0"
    d.parts[0].sch_at = (1061.72, 50.8)  # past A1's 841 mm
    text = d.schematic()
    assert '(paper "A0")' in text
    assert "(at 1061.72 50.8" in text
    d.sheet = "B0"
    with pytest.raises(ValueError, match="A0"):
        d.schematic()


@needs_libs
def test_wiring_refuses_a_pin_off_the_grid():
    d = divider()
    d.sch_wires = True
    d.parts[1].sch_at = (71.0, 45.72)
    with pytest.raises(ValueError, match="off the 1.27 mm grid"):
        d.schematic()


@needs_libs
def test_unwired_schematic_is_still_stubs_and_labels():
    text = divider().schematic()
    assert re.findall(r'\(label "([^"]+)"', text) == ["OUT", "OUT", "OUT"] and not re.search(
        r"\(junction\b", text
    )


def test_wrlgen_package_bodies_put_pin_one_top_left(tmp_path):
    mould, metal, dot = wrlgen.leadless((4.0, 4.0, 0.55), (7, 7), 0.5, (0.4, 0.25))
    assert len(metal.vertices) == 28 * 8  # a box per terminal
    assert max(x for x, _, _ in dot.vertices) < 0 < min(y for _, y, _ in dot.vertices)  # by pin 1
    assert max(z for _, _, z in mould.vertices) == pytest.approx(0.55)
    mould, metal, dot = wrlgen.gullwing()  # Diodes' SOT523: body 0.8 x 1.6 x 0.75 on 0.05, tips 1.6 apart
    assert len(metal.vertices) == 3 * 3 * 8  # three leads of three pieces
    assert min(x for x, _, _ in metal.vertices) == pytest.approx(-0.8)
    assert max(x for x, _, _ in metal.vertices) == pytest.approx(0.8)
    assert max(z for _, _, z in mould.vertices) == pytest.approx(0.8)
    assert max(x for x, _, _ in dot.vertices) < 0 < min(y for _, y, _ in dot.vertices)
    for preset in ("leadless", "gullwing"):
        assert wrlgen.main([preset, str(tmp_path / f"{preset}.wrl")]) == 0
        assert (tmp_path / f"{preset}.wrl").read_text().startswith("#VRML V2.0 utf8")


# ------------------------------------------------- design --check (a board repository's CI)

DIVIDER_PY = (
    "import sys, uuid\n"
    f"sys.path.insert(0, {str(ROOT / 'tools')!r})\n"
    "import kicadgen\n"
    "def build():\n"
    "    d = kicadgen.Design(name='gen_divider', namespace=uuid.UUID(int=9),\n"
    "                        outline=(100.0, 100.0, 112.0, 110.0))\n"
    "    d.power_nets = {'GND': 'GND', 'VIN': 'VBUS'}\n"
    "    d.flagged_nets = ['GND', 'VIN']\n"
    "    r = 'Resistor_SMD:R_0603_1608Metric'\n"
    "    hdr = 'Connector_PinHeader_2.54mm:PinHeader_1x03_P2.54mm_Vertical'\n"
    "    d.add('J1', 'Connector_Generic:Conn_01x03', 'IN', hdr, sch_at=(50.8, 50.8),\n"
    "          pcb_at=(103.0, 102.5), nets={'1': 'VIN', '2': 'OUT', '3': 'GND'})\n"
    "    d.add('R1', 'Device:R', '10k', r, sch_at=(71.12, 45.72), pcb_at=(108.5, 102.5),\n"
    "          nets={'1': 'VIN', '2': 'OUT'})\n"
    "    d.add('R2', 'Device:R', '10k', r, sch_at=(71.12, 58.42), pcb_at=(108.5, 106.5),\n"
    "          nets={'1': 'OUT', '2': 'GND'})\n"
    "    return d\n"
)


def check(design: Path, *extra: object) -> tuple[int, dict]:
    proc = subprocess.run(
        [sys.executable, str(CLI), "--json", "design", str(design), "--check", *map(str, extra)],
        capture_output=True,
        text=True,
        check=False,
    )
    return proc.returncode, (json.loads(proc.stdout) if proc.stdout.strip() else {"stderr": proc.stderr})


@needs_libs
def test_design_check_compares_what_the_design_writes_with_the_project(tmp_path):
    proj = tmp_path / "proj"
    proj.mkdir()
    design = proj / "design.py"
    design.write_text(DIVIDER_PY, encoding="utf-8")
    code, _ = run_cli("design", design)
    assert code == 0
    committed = {p.name: p.read_bytes() for p in proj.iterdir() if p.is_file()}
    code, report = check(design)
    assert code == 0, report
    assert report["files"] == [
        {"file": "gen_divider.kicad_pro", "state": "same"},
        {"file": "gen_divider.kicad_sch", "state": "same"},
    ]
    assert {p.name: p.read_bytes() for p in proj.iterdir() if p.is_file()} == committed  # nothing written
    # the design changes and the committed schematic is now behind it
    design.write_text(
        DIVIDER_PY.replace("'R2', 'Device:R', '10k'", "'R2', 'Device:R', '22k'"), encoding="utf-8"
    )
    code, report = check(design)
    assert code == 1
    sch = next(f for f in report["files"] if f["file"] == "gen_divider.kicad_sch")
    assert sch["state"] == "differs" and '"22k"' in sch["design"] and '"10k"' in sch["project"], sch
    assert next(f for f in report["files"] if f["file"] == "gen_divider.kicad_pro")["state"] == "same"
    # --out keeps the regenerated project; --route is refused, since CI regenerates without routing
    code, report = check(design, "--out", tmp_path / "regen")
    assert code == 1 and (tmp_path / "regen" / "gen_divider.kicad_sch").is_file()
    code, report = check(design, "--route")
    assert code == 1 and "leave out --route" in report["stderr"]


SHARED_LIB_PY = DIVIDER_PY.replace(
    "    return d\n",
    "    from pathlib import Path\n"
    "    d.footprint_dirs = {'Mine': Path(__file__).resolve().parents[1] / 'footprints' / 'Mine.pretty'}\n"
    "    d.add('TP1', 'Connector:TestPoint', 'W', 'Mine:Wire_Pad', sch_at=(50.8, 76.2),\n"
    "          pcb_at=(110.5, 108.5), nets={'1': 'GND'})\n"
    "    return d\n",
)


def test_a_table_written_where_no_relative_path_reached_the_library_reads_as_the_projects(
    tmp_path, monkeypatch
):
    """`design --check` writes into a scratch folder under %TEMP%, on drive C: of GitHub's Windows
    runner, while the project and its library sat on D: (run 46067841222: the check exited 1). From C:
    no relative path reaches D:, so the scratch table names the library by its absolute path; the
    project's table, written in the project, names it from ${KIPRJMOD}. The check reads the scratch
    table as the project's: the absolute path is named from the project as well."""
    lib = tmp_path / "footprints" / "Mine.pretty"
    scratch, project = tmp_path / "scratch", tmp_path / "board"
    real_relpath = os.path.relpath

    def other_drive(path, start=os.curdir):
        if Path(start) == scratch.resolve():
            raise ValueError(f"path is on mount 'D:', start on mount 'C:': {path}, {start}")
        return real_relpath(path, start)

    monkeypatch.setattr(kicadgen.os.path, "relpath", other_drive)
    written = kicadgen.lib_uri(lib, scratch)
    assert written == lib.resolve().as_posix()  # no relative path from the scratch folder
    text = f'(fp_lib_table\n  (lib (name "Mine")(type "KiCad")(uri "{written}")(options "")(descr ""))\n)\n'
    said = kicadgen.lib_table_at(text, scratch, project)
    assert '(uri "${KIPRJMOD}/../footprints/Mine.pretty")' in said, said
    # A table entry that is no path of a library stays as written.
    kept = '(lib (name "K")(type "KiCad")(uri "${KICAD10_FOOTPRINT_DIR}/K.pretty")(options "")(descr ""))'
    assert kicadgen.lib_table_at(kept, scratch, project) == kept


@needs_libs
def test_a_library_table_names_a_project_library_from_the_project_not_from_the_machine(tmp_path):
    """51 of the 61 library tables under examples/ held a path that began /home/user/via: a library
    outside the output folder (a footprint library that 6 boards of 1 version share, a board
    generated into a scratch folder) was written by its absolute path. 4 tables of Signet v0.4 named
    v0.3's libraries that way, copied with the version's folder, and no check said so: the DRC reads
    the footprints the board embeds, with or without a table."""
    assert SHARED_LIB_PY != DIVIDER_PY
    lib = tmp_path / "footprints" / "Mine.pretty"
    lib.mkdir(parents=True)
    src = kicadgen.FOOTPRINT_DIR / "TestPoint.pretty" / "TestPoint_THTPad_D1.5mm_Drill0.7mm.kicad_mod"
    name = "TestPoint_THTPad_D1.5mm_Drill0.7mm"
    (lib / "Wire_Pad.kicad_mod").write_text(src.read_text().replace(f'"{name}"', '"Wire_Pad"', 1))
    board = tmp_path / "board"
    board.mkdir()
    design = board / "design.py"
    design.write_text(SHARED_LIB_PY, encoding="utf-8")
    code, _ = run_cli("design", design)
    assert code == 0
    table = (board / "fp-lib-table").read_text(encoding="utf-8")
    uri = '(uri "${KIPRJMOD}/../footprints/Mine.pretty")'
    assert table.splitlines()[2] == f'  (lib (name "Mine")(type "KiCad"){uri}(options "")(descr ""))'
    assert str(tmp_path) not in table
    # `design --check` regenerates into a scratch folder, where the same library has another way
    # from the table; it holds the project's table to what the design writes in the project
    code, report = check(design)
    assert code == 0, report
    assert [f["file"] for f in report["files"]][-1] == "fp-lib-table"
    assert all(f["state"] == "same" for f in report["files"]), report["files"]
    # a table copied in from a board generated elsewhere names the library from that other folder
    code, _ = run_cli("design", design, "--out", tmp_path / "elsewhere" / "deep")
    assert code == 0
    shutil.copy(tmp_path / "elsewhere" / "deep" / "fp-lib-table", board / "fp-lib-table")
    code, report = check(design)
    assert code == 1
    stale = next(f for f in report["files"] if f["file"] == "fp-lib-table")
    assert stale["state"] == "differs" and stale["line"] == 3
    assert '(uri "${KIPRJMOD}/../../footprints/Mine.pretty")' in stale["project"]
    assert '(uri "${KIPRJMOD}/../footprints/Mine.pretty")' in stale["design"]


def test_no_committed_library_table_names_the_machine_that_wrote_it():
    """Every `fp-lib-table` and `sym-lib-table` in the repository names each library from its own
    folder, and the library is there."""
    tables = [
        path
        for folder in ("examples", "tests", "templates")
        for name in ("fp-lib-table", "sym-lib-table")
        for path in (ROOT / folder).rglob(name)
        if "build" not in path.parts
    ]
    assert len(tables) >= 61
    wrong = []
    for table in tables:
        for uri in kicadgen.URI_RE.findall(table.read_text(encoding="utf-8")):
            lib = table.parent / uri.removeprefix(kicadgen.KIPRJMOD)
            if not (uri.startswith(kicadgen.KIPRJMOD) and lib.exists()):
                wrong.append(f"{table.relative_to(ROOT)}: {uri}")
    assert wrong == []


@needs_libs
def test_design_check_fails_on_the_design_steps_own_failure(tmp_path):
    """M85: `workcenter design` exits 1 on a hand via it refuses, though it writes every file; CI's
    regenerate step fails on that exit, so the check does too, even with every file the same."""
    proj = tmp_path / "proj"
    proj.mkdir()
    design = proj / "design.py"
    design.write_text(
        DIVIDER_PY.replace("    return d\n", "    d.via('VIN', 109.325, 106.5)\n    return d\n")
    )
    code, _ = run_cli("design", design)
    assert code == 1
    code, report = check(design)
    assert code == 1
    assert report["design_exit"] == 1
    assert {f["state"] for f in report["files"]} == {"same"}
    assert report["design"]["via_problems"] == ["VIN via at (109.325, 106.5): on R2.2 (GND, F.Cu)"]


# ------------------------------------------------- symbol-add (a symbol from a datasheet's pin table)

COMPARATOR_PINS = (
    "Number,Name,Type,Side\n1,OUT,open_collector,right\n2,V-,power_in,bottom\n3,IN+,input,left\n"
)
COMPARATOR_PINS += "4,IN-,input,left\n5,REF,output,right\n6,V+,power_in,top\n"


def test_symbol_add_places_each_pin_on_its_side_on_the_grid(tmp_path):
    table = tmp_path / "TLV3011.csv"
    table.write_text(COMPARATOR_PINS, encoding="utf-8")
    lib = tmp_path / "sym" / "Mine.kicad_sym"
    args = ["symbol-add", str(lib), "--from", str(table), "--footprint", "Package_TO_SOT_SMD:SOT-363_SC-70-6"]
    assert kicadgen.main([*args, "--datasheet", "https://www.ti.com/lit/ds/symlink/tlv3011.pdf"]) == 0
    sym = kicadgen.load_symbol("Mine:TLV3011", {"Mine": lib})
    pins = {p.number: (p.name, p.etype, p.x, p.y, p.angle, p.length) for p in sym.pins}
    # Body 10.16 wide: the side names fit with room. 15.24 tall: the upright V+ and V- end before the
    # side rows at y = +-1.27 begin.
    assert pins == {
        "3": ("IN+", "input", -7.62, 1.27, 0, 2.54),
        "4": ("IN-", "input", -7.62, -1.27, 0, 2.54),
        "1": ("OUT", "open_collector", 7.62, 1.27, 180, 2.54),
        "5": ("REF", "output", 7.62, -1.27, 180, 2.54),
        "6": ("V+", "power_in", 0, 10.16, 270, 2.54),
        "2": ("V-", "power_in", 0, -10.16, 90, 2.54),
    }
    assert all(
        abs(v / kicadgen.SCH_GRID - round(v / kicadgen.SCH_GRID)) < 1e-9 for p in sym.pins for v in (p.x, p.y)
    )
    props = {kicadgen.atoms(c)[0]: kicadgen.atoms(c)[1] for c in kicadgen.children(sym.node, "property")}
    assert props["Reference"] == "U" and props["Footprint"] == "Package_TO_SOT_SMD:SOT-363_SC-70-6"
    assert props["Datasheet"].endswith("tlv3011.pdf")
    # a second symbol goes in after the first, whose bytes stay; a name already there is refused
    before = lib.read_bytes()
    (tmp_path / "TWO.csv").write_text("Number,Name,Type,Side\n1,A,passive,left\n2,B,passive,right\n")
    assert kicadgen.main(["symbol-add", str(lib), "--from", str(tmp_path / "TWO.csv")]) == 0
    after = lib.read_bytes()
    assert after[: len(before.rstrip(b")\n"))] == before.rstrip(b")\n")
    assert [kicadgen.atoms(s)[0] for s in kicadgen.children(kicadgen.parse(after.decode()), "symbol")] == [
        "TLV3011",
        "TWO",
    ]
    assert kicadgen.main(["symbol-add", str(lib), "--from", str(table)]) == 1
    assert lib.read_bytes() == after
    (tmp_path / "BAD.csv").write_text("Number,Name,Type,Side\n1,A,analog,left\n")
    assert kicadgen.main(["symbol-add", str(lib), "--from", str(tmp_path / "BAD.csv")]) == 1
    (tmp_path / "TWICE.csv").write_text("Number,Name,Type,Side\n1,A,passive,left\n1,B,passive,right\n")
    assert kicadgen.main(["symbol-add", str(lib), "--from", str(tmp_path / "TWICE.csv")]) == 1
    assert lib.read_bytes() == after


@needs_libs
@needs_kicad
def test_a_symbol_from_a_pin_table_plots_and_passes_erc_in_a_design(tmp_path):
    lib = tmp_path / "sym" / "Mine.kicad_sym"
    table = tmp_path / "Fuse2.csv"
    table.write_text("Number,Name,Type,Side\n1,~,passive,left\n2,~,passive,right\n", encoding="utf-8")
    assert kicadgen.main(["symbol-add", str(lib), "--from", str(table), "--reference", "F"]) == 0
    proc = subprocess.run(
        [
            engine_program("kicad-cli"),
            "sym",
            "export",
            "svg",
            str(lib),
            "--symbol",
            "Fuse2",
            "-o",
            str(tmp_path / "svg"),
        ],
        capture_output=True,
        text=True,
        check=False,
    )
    assert proc.returncode == 0, proc.stderr
    assert (tmp_path / "svg" / "Fuse2_unit1.svg").is_file()
    d = divider()
    d.symbol_dirs = {"Mine": lib}
    d.add(
        "F1",
        "Mine:Fuse2",
        "1A",
        "Resistor_SMD:R_0603_1608Metric",
        sch_at=(86.36, 58.42),
        pcb_at=(106.0, 108.8),
        nets={"1": "OUT", "2": "GND"},
    )
    out = tmp_path / "proj"
    d.write(out)
    code, records = run_cli("erc", out, "--out", out / "build", "--strict")
    assert code == 0, records


def test_pins_and_footprint_name_a_missing_symbol_or_library_on_1_line(tmp_path, capsys):
    """A designer's report: `kicadgen.py pins Power_Supervisor:TPS3840DL` ended in a traceback in
    _find_symbol. A symbol a library lacks, a library that is not there and a footprint that is not
    there each give 1 line on stderr and exit 1."""
    lib = tmp_path / "Mine.kicad_sym"
    lib.write_text('(kicad_symbol_lib (version 20231120) (generator "test"))\n')
    cases = [
        (["pins", "--lib", f"Mine={lib}", "Mine:TPS3840DL"], "Mine:TPS3840DL: no symbol TPS3840DL in"),
        (["pins", "--lib", f"Mine={tmp_path / 'none.kicad_sym'}", "Mine:X"], "Mine:X: no such library file"),
        (["footprint", "--lib", f"Pads={tmp_path}", "Pads:Nothing"], "Pads:Nothing: no such footprint file"),
    ]
    for args, said in cases:
        assert kicadgen.main(args) == 1, args
        err = capsys.readouterr().err
        assert said in err and "Traceback" not in err and len(err.strip().splitlines()) == 1, err
