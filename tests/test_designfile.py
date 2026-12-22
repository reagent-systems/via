"""A first design file: the template a reader copies, and the traps a small model met writing one.

`templates/project/design.py` generates, routes and passes ERC and DRC as it stands. A namespace that
is no `uuid.UUID`, a `power_nets` that is no dict, a flagged net `power_nets` does not name, a part
placed from another origin than the outline's and a route that joins nothing each stop with a message
that says what to write. The `pull:` line shows the entry it asks for. A design that passes a UUID
writes what it wrote before the messages: `tests/test_inspect.py` regenerates a fixture to its
committed bytes, and on the day of the change both forms of the schematic, the project and the board
came out equal from the generator before it and the generator after it.
"""

from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import sys
import uuid
from pathlib import Path

import pytest
from conftest import engine, engine_absent, router_absent, stand_in

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools"))
import hostos  # noqa: E402
import kicadgen  # noqa: E402

CLI = ROOT / "tools" / "workcenter"
TEMPLATE = ROOT / "templates" / "project" / "design.py"
FIXTURE = ROOT / "tests" / "boards" / "pass-first-design"
LIBS = kicadgen.SYMBOL_DIR / "Device.kicad_sym"
JAR = Path("/opt/workcenters/ee/freerouting/freerouting.jar")

needs_libs = pytest.mark.skipif(not LIBS.is_file(), reason="KiCad symbol libraries are not installed")
needs_kicad = engine(pytest.mark.skipif(engine_absent("kicad-cli"), reason="kicad-cli is not installed"))
needs_router = engine(
    pytest.mark.skipif(
        not JAR.is_file() or bool(router_absent()), reason=router_absent() or "FreeRouting is not installed"
    )
)

HEADER = "Connector_PinHeader_2.54mm:PinHeader_1x03_P2.54mm_Vertical"
R_0603 = "Resistor_SMD:R_0603_1608Metric"
C_0603 = "Capacitor_SMD:C_0603_1608Metric"


def board(mod=kicadgen, at: tuple[float, float] = (100.0, 100.0), wires: bool = False):
    """The template's circuit on the default outline, (100, 100) to (125, 120), its parts placed from
    `at`: the outline's own corner puts them on the board, (0, 0) is the trap. `mod` is the generator."""
    d = mod.Design(name="t", namespace=uuid.UUID(int=31))
    d.power_nets = {"VCC": "VCC", "GND": "GND"}
    d.flagged_nets = ["VCC", "GND"]
    d.sch_wires = wires
    ox, oy = at
    d.add(
        "J1",
        "Connector_Generic:Conn_01x03",
        "IN",
        HEADER,
        sch_at=(139.7, 83.82),
        pcb_at=(ox + 4.0, oy + 7.5),
        nets={"1": "VCC", "2": "OUT", "3": "GND"},
    )
    passives = [
        ("R1", "Device:R", "10k", R_0603, (101.6, 76.2), 6.0, {"1": "VCC", "2": "OUT"}),
        ("R2", "Device:R", "10k", R_0603, (101.6, 91.44), 10.0, {"1": "OUT", "2": "GND"}),
        ("C1", "Device:C", "100n", C_0603, (114.3, 91.44), 14.0, {"1": "OUT", "2": "GND"}),
    ]
    for ref, symbol, value, footprint, sch_at, y, nets in passives:
        d.add(ref, symbol, value, footprint, sch_at=sch_at, pcb_at=(ox + 10.0, oy + y), nets=nets)
    return d


def design_file(folder: Path, *body: str) -> Path:
    """A design file whose build() makes `d = board()`, runs the lines of `body` and returns `d`."""
    folder.mkdir(parents=True, exist_ok=True)
    lines = [
        "import sys",
        f"sys.path.insert(0, {str(ROOT / 'tools')!r})",
        f"sys.path.insert(0, {str(Path(__file__).resolve().parent)!r})",
        "import kicadgen",
        "from test_designfile import board",
        "",
        "",
        "def build():",
        "    d = board()",
        *(f"    {line}" for line in body),
        "    return d",
    ]
    (folder / "design.py").write_text("\n".join(lines) + "\n", encoding="utf-8")
    return folder / "design.py"


def run(*args: object) -> subprocess.CompletedProcess:
    return subprocess.run(
        [sys.executable, str(CLI), *map(str, args)], capture_output=True, text=True, check=False
    )


def off_board(ref: str, x: str, y: str, at: str = "") -> str:
    """The `part:` line of a part at (x, y) off the default outline; `at` is the place it names."""
    hint = f", so a part {x} mm right of it and {y} mm below it is at pcb_at={at}" if at else ""
    return (
        f"{ref} at ({x}, {y}): every pad lies outside the outline, (100, 100) to (125, 120). pcb_at is in "
        f"board coordinates, as the outline is: the board's top left corner is (100, 100){hint}"
    )


# ------------------------------------------------------------ the template


@needs_libs
@needs_kicad
@needs_router
def test_the_template_generates_routes_and_passes_erc_and_drc(tmp_path):
    shutil.copy(TEMPLATE, tmp_path / "design.py")  # the design file alone: a copy in a project's folder
    r = run("design", tmp_path / "design.py", "--route")
    assert r.returncode == 0, r.stdout + r.stderr
    assert re.search(r"^  routed: [1-9]\d* segments, \d+ vias, DRC decides, 1 round", r.stdout, re.M), (
        r.stdout
    )
    assert not re.search(r"^  (part|pull|via|sim|island): ", r.stdout, re.M), r.stdout
    assert (tmp_path / "divider.kicad_sch").is_file() and (tmp_path / "divider.kicad_pcb").is_file()
    # The design file alone passes ERC and DRC. Since M381 the SIM gate's thermal check asks every fitted
    # part it cannot show small: with no facts of its own, R1, R2 and C1 fail SIM, each named, and the
    # header J1, a connector with no facts (no connector is exempt, M387).
    gates = run("--json", "gates", tmp_path, "--strict")
    assert gates.returncode == 1, gates.stdout + gates.stderr
    records = {record["gate"]: record for record in json.loads(gates.stdout)}
    assert [records[gate]["status"] for gate in ("erc", "drc", "sim")] == ["pass", "pass", "fail"]
    asked = records["sim"]["details"]["failures"]
    assert [line.split(" (", 1)[0] for line in asked] == [
        "thermal: C1",
        "thermal: J1",
        "thermal: R1",
        "thermal: R2",
    ], asked
    assert all("is asked" in line for line in asked), asked
    assert ["a connector with no facts" in line or "it has no facts" in line for line in asked] == [True] * 4
    assert "a connector with no facts" in asked[1], asked
    # The README's first board: `workcenter new` writes the template with its parts' facts (Vishay's CRCW
    # and VJ datasheets) and its ratings.json; after the design, the route and `ratings`, the strict
    # gates are GREEN, with no deck yet to run (SIM has nothing to run for, and says so).
    board = tmp_path / "first"
    assert run("new", board).returncode == 0
    assert run("design", board / "design.py", "--route").returncode == 0
    rated = run("ratings", board)
    assert rated.returncode == 0 and "RATINGS HELD" in rated.stdout, rated.stdout + rated.stderr
    first = run("--json", "gates", board, "--strict")
    assert first.returncode == 0, first.stdout + first.stderr
    records = {record["gate"]: record for record in json.loads(first.stdout)}
    assert [records[gate]["status"] for gate in ("erc", "drc", "sim", "export")] == [
        "pass",
        "pass",
        "skip",
        "pass",
    ]
    # its header J1 is a Sullins PRPC003SAAN-RC, its row in parts.csv: held by its contacts (M387)
    assert records["sim"]["details"]["thermal"]["board"]["line"].endswith(
        "0 exempt by nature (fewer than 2 nets, or a switch or a jumper), 3 passives covered by ratings; 1 "
        "connector held by their contacts: J1"
    )
    # The fixture pass-first-design is this design, built: the README's pictures and its first run are
    # of that board. Its design file is the template, and its schematic and project file are what the
    # template writes. The router's tracks may differ between 2 machines, so the board is held by the
    # fixture's own DRC, which compares it with that schematic.
    assert (FIXTURE / "design.py").read_bytes() == TEMPLATE.read_bytes()
    for name in ("divider.kicad_pro", "divider.kicad_sch"):
        assert (tmp_path / name).read_bytes() == (FIXTURE / name).read_bytes(), name
    # The strict gates read the record of a `ratings` run on the project's own files (board-gates.yml and
    # the desktop smoke run it first): a copy of the fixture, so nothing is written into the repository.
    fixture = tmp_path / "pass-first-design"
    shutil.copytree(FIXTURE, fixture, ignore=shutil.ignore_patterns("build"))
    rated = run("ratings", fixture)
    assert rated.returncode == 0 and "RATINGS HELD" in rated.stdout, rated.stdout + rated.stderr
    built = run("--json", "gates", fixture, "--strict", "--out", tmp_path / "fixture")
    assert built.returncode == 0, built.stdout + built.stderr
    records = {record["gate"]: record for record in json.loads(built.stdout)}
    assert [records[gate]["status"] for gate in ("erc", "drc", "sim", "export")] == ["pass"] * 4
    # The DRC gate holds the board's printed text too (tools/legend.py): the template names no fab.
    assert records["drc"]["summary"] == (
        "0 errors, 0 warnings (0 unconnected, 0 parity), legend (no fab named: held to the least of the 4 "
        "fabs Via knows (height pcbway-standard, stroke oshpark-2layer)): 0 fail, 0 not judged"
    )
    assert records["sim"]["summary"] == "1 decks, 46 corner runs, 0 failures"
    # The 2 bounds are the fixture's premise, and its row in tests/boards/README.md gives the span the
    # 46 runs reach. A bound opened wide still reads "0 failures": it fails here, and so does a row
    # whose numbers no run gave.
    checks = records["sim"]["details"]["decks"]["divider"]["checks"]
    assert {name: (c["min"], c["max"]) for name, c in checks.items()} == {
        "vout": (2.45, 2.55),
        "f3": (250, 400),
    }
    runs = json.loads((tmp_path / "fixture" / "sim" / "corners" / "divider" / "runs.json").read_text())
    reach = {name: [run["measures"][name] for run in runs] for name in ("vout", "f3")}
    row = next(
        line
        for line in (ROOT / "tests" / "boards" / "README.md").read_text(encoding="utf-8").splitlines()
        if line.startswith("| `pass-first-design` |")
    )
    assert f"between {min(reach['vout']):.4f} and {max(reach['vout']):.4f} V" in row
    assert f"`f3` between {min(reach['f3']):.1f} and {max(reach['f3']):.1f} Hz" in row


OPAMP = """    d.add(
        "U1",
        "Amplifier_Operational:MCP6001-OT",
        "MCP6001-OT",
        "Package_TO_SOT_SMD:SOT-23-5",
        sch_at=(152.4, 114.3),
        pcb_at=(118.0, 110.0),
        nets={"1": "OUT", "2": "GND", "3": "OUT", "4": "OUT", "5": "VCC"},
    )
    return d
"""


@needs_libs
def test_a_part_added_to_the_template_says_how_it_simulates_or_is_refused(tmp_path):
    """A small model put an op-amp on its first board and proved the circuit with a source of its own
    in the deck: GREEN, and nothing said which part the numbers were of. The template turns
    `check_sim` on, so the part's model, or the reason it has none, is written before a file is."""
    text = TEMPLATE.read_text(encoding="utf-8")
    assert text.count("    return d\n") == 1 and "d.check_sim = True" in text
    (tmp_path / "design.py").write_text(text.replace("    return d\n", OPAMP), encoding="utf-8")
    r = run("design", tmp_path / "design.py")
    assert r.returncode == 1, r.stdout + r.stderr
    assert [ln for ln in r.stdout.splitlines() if ln.startswith("  sim: ")] == [
        "  sim: U1: neither sim() nor no_sim(): say how the part simulates, or leave it out with the reason"
    ]
    # the connector's own line is what keeps the template itself clean
    bare = text.replace(
        '    d.no_sim("J1", "a connector: the header\'s pins are the circuit\'s terminals")\n', ""
    )
    assert bare != text
    (tmp_path / "design.py").write_text(bare, encoding="utf-8")
    r = run("design", tmp_path / "design.py")
    assert r.returncode == 1 and "  sim: J1: neither sim() nor no_sim()" in r.stdout


# ------------------------------------------------------------- the namespace


def test_a_namespace_that_is_no_uuid_is_refused_with_the_call_to_write(monkeypatch):
    with monkeypatch.context() as patch:
        patch.setattr(kicadgen.uuid, "uuid4", lambda: uuid.UUID(int=7))
        for args, given in ((("filter",), "None"), (("filter", "filter"), "'filter'")):
            with pytest.raises(TypeError) as e:
                kicadgen.Design(*args)
            assert str(e.value) == (
                f"Design('filter'): namespace is {given}, not a uuid.UUID. Write "
                'Design("filter", uuid.UUID("00000000-0000-0000-0000-000000000007")) after `import uuid`. '
                "That UUID is new; keep it, since every UUID in the generated files comes from it."
            )
    # The call the message writes is one the class takes, and each message brings a UUID of its own.
    assert kicadgen.Design("filter", uuid.UUID("00000000-0000-0000-0000-000000000007")).name == "filter"
    offered = []
    for _ in range(2):
        with pytest.raises(TypeError) as e:
            kicadgen.Design("filter")
        offered.append(uuid.UUID(re.search(r'uuid\.UUID\("([0-9a-f-]{36})"\)', str(e.value)).group(1)))
    assert offered[0] != offered[1]


# -------------------------------------------------------------- power nets


@needs_libs
def test_power_nets_that_is_no_dict_is_refused_with_the_dict_to_write(tmp_path):
    tail = ": each power net, then the symbol of KiCad's power library that draws it."
    as_list = 'power_nets is a list, not a dict. Write d.power_nets = {"VCC": "VCC", "GND": "GND"}' + tail
    d = board()
    d.power_nets = ["VCC", "GND"]
    with pytest.raises(TypeError) as e:
        d.schematic()
    assert str(e.value) == as_list
    d.power_nets = {"VCC", "GND"}  # a set has no order: the example lists its names sorted
    with pytest.raises(TypeError) as e:
        d.check_power_nets()
    assert str(e.value) == (
        'power_nets is a set, not a dict. Write d.power_nets = {"GND": "GND", "VCC": "VCC"}' + tail
    )
    # Through the command the design stops when it is loaded: before the route, with nothing written.
    # It is 1 `file:` line and the red line, as every refusal of the step is: no traceback to read.
    r = run("design", design_file(tmp_path, 'd.power_nets = ["VCC", "GND"]'), "--route")
    assert r.returncode == 1 and r.stderr == ""
    red = "the design file is refused. Nothing is written: correct the file first."
    assert r.stdout.splitlines() == [f"  file: {as_list}", f"design {tmp_path.name} red: {red}"]
    assert list(tmp_path.glob("*.kicad_*")) == [] and not (tmp_path / "build").exists()
    # A refusal raised from a line of the design file names that line: the body starts at line 10.
    r = run("design", design_file(tmp_path / "n", 'kicadgen.Design("filter")'), "--json")
    said = json.loads(r.stdout)
    assert r.returncode == 1 and said["red"] == ["the design file is refused"]
    assert len(said["file_problems"]) == 1
    assert said["file_problems"][0].startswith(
        "line 10: Design('filter'): namespace is None, not a uuid.UUID."
    )


@needs_libs
def test_a_finish_kicad_does_not_name_stops_the_design_before_a_file_is_written(tmp_path):
    """KiCad reads any text as a finish and a fab's job file passes it on: `HASL` is no name of its
    list. The command refuses the design when it is loaded, as it refuses power_nets that is a list."""
    r = run("design", design_file(tmp_path, 'd.copper_finish = "HASL"'))
    assert r.returncode == 1 and r.stderr == ""
    names = (
        "None, ENIG, ENEPIG, HAL SnPb, HAL lead-free, Hard gold, Immersion tin, Immersion nickel, "
        "Immersion silver, Immersion gold, HT_OSP, OSP"
    )
    red = "the design file is refused. Nothing is written: correct the file first."
    assert r.stdout.splitlines() == [
        f"  file: copper_finish is 'HASL'. KiCad names {names}.",
        f"design {tmp_path.name} red: {red}",
    ]
    assert list(tmp_path.glob("*.kicad_*")) == []
    r = run(
        "design", design_file(tmp_path / "ok", 'd.copper_finish = "HAL lead-free"', 'd.mask_color = "Blue"')
    )
    assert r.returncode == 0, r.stdout + r.stderr
    text = (tmp_path / "ok" / "t.kicad_pcb").read_text(encoding="utf-8")
    assert '(copper_finish "HAL lead-free")' in text and text.count('(color "Blue")') == 2


@needs_libs
def test_an_empty_list_of_power_nets_still_reads_as_none():
    """It never reached the line that fails, so a design that has one keeps writing what it wrote."""
    listed, empty = board(), board()
    listed.power_nets, listed.flagged_nets = [], []
    empty.power_nets, empty.flagged_nets = {}, []
    assert listed.schematic() == empty.schematic()


@needs_libs
def test_a_flagged_net_that_power_nets_does_not_name_is_refused_with_the_entry_to_write():
    d = board()
    d.power_nets = {"GND": "GND"}
    with pytest.raises(ValueError) as e:
        d.schematic()
    assert str(e.value) == (
        "flagged_nets names 'VCC', and power_nets does not. A PWR_FLAG stands on a power symbol: write "
        'd.power_nets["VCC"] = "VCC" (the net, then the symbol of KiCad\'s power library that draws it), '
        "or take the net out of flagged_nets."
    )
    d = board()
    d.flagged_nets = "GND"
    with pytest.raises(TypeError) as e:
        d.schematic()
    assert str(e.value) == "flagged_nets is the str 'GND', not a list. Write d.flagged_nets = [\"GND\"]."


@needs_libs
@pytest.mark.parametrize("wires", [False, True])
def test_a_power_symbol_the_library_lacks_is_refused_with_symbols_it_has(wires):
    d = board(wires=wires)
    d.power_nets = {"VCC": "VIN", "GND": "GND"}
    with pytest.raises(ValueError) as e:
        d.schematic()
    assert str(e.value) == (
        "power_nets['VCC'] is 'VIN', and KiCad's power library has no symbol of that name. Write one it "
        'has, as d.power_nets["VCC"] = "VCC": GND, VCC, VDD, VBUS, +3V3, +5V and +BATT are there, and '
        "`python3 tools/kicadgen.py pins power:VCC` prints a symbol that is."
    )
    for name in ("GND", "VCC", "VDD", "VBUS", "+3V3", "+5V", "+BATT"):  # the message's own list
        assert len(kicadgen.load_symbol(f"power:{name}").pins) == 1


@needs_libs
def test_a_power_symbol_the_library_lacks_stops_the_command_on_1_line(tmp_path):
    """The power symbol was looked up only when the schematic was written: the command printed a
    traceback after the route. It is checked when the design is loaded (M358)."""
    r = run("design", design_file(tmp_path, 'd.power_nets = {"VCC": "VIN", "GND": "GND"}'), "--route")
    assert r.returncode == 1 and r.stderr == "" and "Traceback" not in r.stdout
    red = "the design file is refused. Nothing is written: correct the file first."
    assert r.stdout.splitlines() == [
        "  file: power_nets['VCC'] is 'VIN', and KiCad's power library has no symbol of that name. Write one "
        'it has, as d.power_nets["VCC"] = "VCC": GND, VCC, VDD, VBUS, +3V3, +5V and +BATT are there, and '
        "`python3 tools/kicadgen.py pins power:VCC` prints a symbol that is.",
        f"design {tmp_path.name} red: {red}",
    ]
    assert list(tmp_path.glob("*.kicad_*")) == [] and not (tmp_path / "build").exists()


@needs_libs
@pytest.mark.parametrize(
    ("symbol", "footprint", "said"),
    [
        (
            "Device:R",
            "Resistor_SMD:R_0603_NOPE",
            "R9: no footprint R_0603_NOPE in {fp}; "
            "`python3 tools/kicadgen.py footprint Resistor_SMD:<name>` reads one that is there",
        ),
        (
            "Device:R_NOPE",
            R_0603,
            "R9: Device.kicad_sym has no symbol R_NOPE; "
            "`python3 tools/kicadgen.py pins Device:<name>` reads one that is there",
        ),
        (
            "Nope:R",
            R_0603,
            "R9: no symbol library Nope ({sym}); a project's own library is named in d.symbol_dirs",
        ),
    ],
)
def test_a_footprint_or_symbol_the_libraries_lack_is_1_line_with_the_design_file_s_line(
    tmp_path, symbol, footprint, said
):
    """A footprint or a symbol no library holds stopped the command with a Python traceback (M358)."""
    line = f'd.add("R9", "{symbol}", "1k", "{footprint}", (127.0, 76.2), {{"1": "VCC", "2": "GND"}})'
    r = run("design", design_file(tmp_path, line))
    assert r.returncode == 1 and r.stderr == "" and "Traceback" not in r.stdout
    # The paths as the system writes them, joined with Path: a backslash on Windows (P17, M362).
    fp = hostos.shell_word(str(kicadgen.FOOTPRINT_DIR / "Resistor_SMD.pretty"))
    said = said.format(fp=fp, sym=hostos.shell_word(str(kicadgen.SYMBOL_DIR / "Nope.kicad_sym")))
    red = "the design file is refused. Nothing is written: correct the file first."
    assert r.stdout.splitlines() == [f"  file: line 10: {said}", f"design {tmp_path.name} red: {red}"]


@needs_libs
@pytest.mark.parametrize("kind", ["footprint", "symbol"])
def test_a_project_library_in_a_folder_with_a_space_is_named_as_1_word(tmp_path, kind):
    """A project library the design names and the disk lacks is named as 1 word a shell takes whole,
    as Windows' "Program Files" and macOS's "Application Support" need (P19, M362)."""
    libs = tmp_path / "my libs"
    if kind == "footprint":
        lib = libs / "Mine.pretty"
        lines = [f"d.footprint_dirs['Mine'] = {str(lib)!r}"]
        add = 'd.add("R9", "Device:R", "1k", "Mine:R_X", (127.0, 76.2), {"1": "VCC", "2": "GND"})'
        said = f"R9: no footprint R_X in {hostos.shell_word(str(lib))}; "
        said += "`python3 tools/kicadgen.py footprint Mine:<name>` reads one that is there"
    else:
        lib = libs / "Mine.kicad_sym"
        lines = [f"d.symbol_dirs['Mine'] = {str(lib)!r}"]
        add = f'd.add("R9", "Mine:R", "1k", "{R_0603}", (127.0, 76.2), {{"1": "VCC", "2": "GND"}})'
        said = f"R9: no symbol library Mine ({hostos.shell_word(str(lib))}); "
        said += "a project's own library is named in d.symbol_dirs"
    r = run("design", design_file(tmp_path / "board", *lines, add))
    assert r.returncode == 1 and r.stderr == "" and "Traceback" not in r.stdout
    red = "the design file is refused. Nothing is written: correct the file first."
    assert r.stdout.splitlines() == [f"  file: line 11: {said}", f"design board red: {red}"]


@needs_libs
def test_a_second_part_under_a_reference_the_design_holds_is_refused_on_1_line(tmp_path):
    """2 blocks with their default references both added U1 and C1, and the design was written with 2
    parts under each (M359). The second `add` is refused, and the command says so on 1 line."""
    d = board()
    count = len(d.parts)
    with pytest.raises(ValueError) as refused:
        d.add("R1", "Device:R", "4k7", R_0603, (127.0, 76.2), {"1": "VCC", "2": "GND"})
    said = (
        "R1: the design holds R1 already (10k, Device:R): 2 parts cannot share a reference; give a "
        "block's parts their own with refs="
    )
    assert str(refused.value) == said and len(d.parts) == count
    line = f'd.add("R1", "Device:R", "4k7", "{R_0603}", (127.0, 76.2), {{"1": "VCC", "2": "GND"}})'
    r = run("design", design_file(tmp_path, line))
    assert r.returncode == 1 and r.stderr == ""
    red = "the design file is refused. Nothing is written: correct the file first."
    assert r.stdout.splitlines() == [f"  file: line 10: {said}", f"design {tmp_path.name} red: {red}"]
    assert list(tmp_path.glob("*.kicad_*")) == []


# ---------------------------------------------------------- parts off the board


@needs_libs
def test_a_part_placed_from_another_origin_is_a_part_line_and_exit_1(tmp_path):
    lines = [
        off_board("J1", "4", "7.5", "(104, 107.5)"),
        off_board("R1", "10", "6", "(110, 106)"),
        off_board("R2", "10", "10", "(110, 110)"),
        off_board("C1", "10", "14", "(110, 114)"),
    ]
    assert board(at=(0.0, 0.0)).check_parts() == lines
    assert board().check_parts() == []
    r = run("design", design_file(tmp_path, "d = board(at=(0.0, 0.0))"))
    assert r.returncode == 1, r.stdout + r.stderr
    assert [ln for ln in r.stdout.splitlines() if ln.startswith("  part: ")] == [
        f"  part: {ln}" for ln in lines
    ]


@needs_libs
def test_a_part_off_the_board_for_another_reason_gets_no_place_to_write():
    """The place is named only where the part's own numbers, read from the corner, land on the board."""
    d = board()
    d.parts[1].pcb_at = (130.0, 106.0)  # 5 mm past the right edge: (230, 206) is no better
    d.parts[2].pcb_at = (-3.0, 4.0)
    assert d.check_parts() == [off_board("R1", "130", "106"), off_board("R2", "-3", "4")]


@needs_libs
def test_a_part_that_overhangs_the_edge_is_not_refused(tmp_path):
    # The header 2.5 mm above the top edge at y = 100: pad 1 spans y 96.65..98.35 off the board, pad 2
    # 99.19..100.89 across the edge, pad 3 is on the board.
    over = board()
    over.parts[0].pcb_at = (104.0, 97.5)
    assert over.check_parts() == []
    r = run("design", design_file(tmp_path, "d.parts[0].pcb_at = (104.0, 97.5)"))
    assert r.returncode == 0 and "part:" not in r.stdout, r.stdout + r.stderr
    # R1's pad 2 spans x 99.225..100.025 at x = 98.8, 0.025 mm onto the board past the left edge at
    # x = 100, and 99.175..99.975 at x = 98.75, 0.025 mm short of it.
    edge = board()
    edge.parts[1].pcb_at = (98.8, 106.0)
    assert edge.check_parts() == []
    edge.parts[1].pcb_at = (98.75, 106.0)
    assert edge.check_parts() == [off_board("R1", "98.75", "106")]


# ------------------------------------------------------------------ the route


@needs_libs
def test_the_connections_of_a_board_with_no_copper_are_counted():
    assert board().bare_connections() == 6  # VCC joins 2 pins, OUT 4, GND 3
    poured = board()
    poured.zone("GND", layers=("F.Cu", "B.Cu"), connect="solid")
    assert poured.bare_connections() == 4  # the pour carries GND
    tracked = board()
    tracked.track("OUT", [(104.0, 110.04), (109.175, 110.0)])
    assert tracked.bare_connections() == 0  # copper on 1 net: the DRC decides
    alone = board()
    del alone.parts[1:]
    assert alone.bare_connections() == 0  # 3 nets of 1 pin each: nothing to route


@needs_libs
@needs_router
def test_a_route_that_joins_nothing_is_exit_1_and_a_board_with_nothing_to_route_is_exit_0(tmp_path):
    # A keep-out over both faces of the whole board: every part is on it, and no track may leave a pad.
    wall = 'd.keepout([(100, 100), (125, 100), (125, 120), (100, 120)], layers=("F.Cu", "B.Cu"), name="wall")'
    r = run("design", design_file(tmp_path / "walled", wall), "--route", "--json")
    summary = json.loads(r.stdout)
    assert r.returncode == 1, r.stdout + r.stderr
    route = summary["route"]
    # A route that failed or was skipped says why (CI run 44515796762 ended here in KeyError: 'segments').
    assert "failed" not in route and "skip" not in route, route
    assert (route["segments"], route["vias"], route["unrouted"]) == (0, 0, 6)
    assert summary["part_problems"] == [] and summary["red"] == ["6 unrouted"]
    r = run("design", design_file(tmp_path / "alone", "del d.parts[1:]"), "--route")
    assert r.returncode == 0, r.stdout + r.stderr
    assert "  routed: 0 segments, 0 vias, DRC decides, 1 round(s)" in r.stdout


# A java whose JVM has no lib/libawt_xawt.so, as Ubuntu's openjdk-21-jre-headless alone: FreeRouting 1.9.0
# draws a window under xvfb-run, and the JVM stops. The words are the stand-in's, after a real one. A
# Python program (conftest.stand_in), so no shell runs it.
HEADLESS_JAVA = """import sys
if sys.argv[1:2] == ["-version"]:
    print('openjdk version "21.0.13" 2025-10-21', file=sys.stderr)
    sys.exit(0)
print('Exception in thread "main" java.lang.UnsatisfiedLinkError: no awt_xawt', file=sys.stderr)
sys.exit(1)
"""


@needs_libs
def test_a_route_whose_only_java_cannot_draw_says_which_java_and_why(tmp_path):
    """CI run 44515796762: install.sh recorded the JVM of openjdk-21-jre-headless, and every route ended
    in `FreeRouting exited 1` with nothing of why; a test then read a summary without `segments`. Here
    the record names such a JVM and PATH has no java: `design --route --json` exits 2 with a summary whose
    route names the java, the record and the missing library, and runs no router."""
    java = stand_in(tmp_path / "jvm" / "java-21-openjdk-amd64" / "bin" / "java", HEADLESS_JAVA)
    # A Java runtime's top folder holds `release`: off Linux the check then names the missing library,
    # not "no JDK" (tools/routers.py java_refusal). Linux's words do not read it.
    (java.parent.parent / "release").write_text('JAVA_VERSION="21.0.13"\n', encoding="utf-8")
    root = tmp_path / "root"
    root.mkdir()
    (root / "java.path").write_text(f"{java}\n", encoding="utf-8")
    jar = tmp_path / "freerouting.jar"
    jar.write_text("", encoding="utf-8")
    empty = tmp_path / "path"
    empty.mkdir()
    # Nothing of the caller's routers: no JAVA, and no TRACEWRIGHT, so that the router of `auto` is the
    # FreeRouting of this made-up root, as it is on a machine whose root holds no Tracewright.
    env = {k: v for k, v in os.environ.items() if k not in ("JAVA", "TRACEWRIGHT")}
    env.update(
        WORKCENTER_ROOT=str(root), FREEROUTING_JAR=str(jar), PATH=str(empty), DISPLAY=":0", HOME=str(tmp_path)
    )
    env["WORKCENTER_LOCK_DIR"] = str(tmp_path / "lock")
    r = subprocess.run(
        [sys.executable, str(CLI), "design", str(design_file(tmp_path / "b")), "--route", "--json"],
        capture_output=True,
        text=True,
        env=env,
        check=False,
    )
    summary = json.loads(r.stdout)
    assert r.returncode == 2, r.stdout + r.stderr
    said = summary["route"]["skip"]
    assert f"{java} (recorded by install.sh in {root / 'java.path'}) cannot run FreeRouting 1.9.0" in said
    # This system's AWT library (tools/hostos.py awt_lib).
    awt = {"darwin": "libawt_lwawt.dylib", "win32": "awt.dll"}.get(sys.platform, "libawt_xawt.so")
    assert awt in said, said


# ------------------------------------------------------------------ the pull


@needs_libs
def test_the_pull_line_ends_with_the_entry_it_asks_for():
    d = kicadgen.Design(name="pulls", namespace=uuid.UUID(int=21))
    d.power_nets = {"GND": "GND", "+3V3": "+3V3"}
    mcu = {"24": "GATE", "3": "+3V3", "4": "GND"}
    d.add("U1", "MCU_ST_STM32G0:STM32G031G8Ux", "MCU", None, sch_at=(50.8, 50.8), nets=mcu)
    fet = {"1": "GATE", "2": "GND", "3": "OUT"}
    d.add("Q1", "Transistor_FET:DMG1012T", "Q", None, sch_at=(101.6, 50.8), nets=fet)
    assert d.undefined_inputs() == [
        "GATE: Q1.1 (G, input), driven only by U1.24 (high-impedance in reset), and no resistor to a rail "
        "holds it: add a pull, or name the net in defined_nets with the reason, as "
        'd.defined_nets["GATE"] = "a 10k resistor to a rail on the other board, R4"'
    ]
    d.defined_nets["GATE"] = "100k to GND on the driver board, R4"  # the entry, as the line writes it
    assert d.undefined_inputs() == []
