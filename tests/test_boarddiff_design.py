"""A design regenerated after 1 change of its design file, and what `workcenter diff` says of it.

The "Done when" of design diffs: the diff names exactly the parts and the tracks that changed, and nothing
else. What changed is known here without the diff: from the design file for the hand-drawn board, and from
the 2 board files' own segments (kicadgen.board_copper) for the routed one.
"""

from __future__ import annotations

import json
import shutil
import subprocess
import sys
from pathlib import Path

import pytest
from conftest import engine, router_absent

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools"))
import kicadgen  # noqa: E402

CLI = ROOT / "tools" / "workcenter"
FIRST = ROOT / "tests" / "boards" / "pass-first-design" / "design.py"
JAR = Path("/opt/workcenters/ee/freerouting/freerouting.jar")
LIBS = kicadgen.SYMBOL_DIR / "Device.kicad_sym"
needs_libs = pytest.mark.skipif(not LIBS.is_file(), reason="KiCad symbol libraries are not installed")
needs_router = engine(
    pytest.mark.skipif(
        shutil.which("kicad-cli") is None or not JAR.is_file() or bool(router_absent()),
        reason="kicad-cli and FreeRouting are needed",
    )
)

# A divider drawn by hand: each number a test changes is 1 line, and each track end that follows a part
# is worked out from that line.
HAND = """
import uuid
import kicadgen

R2_VALUE = "10k"
R2_X = 116.0
VCC_WIDTH = 0.3
OUT = "OUT"
LINK_VIA = 0.6
R0603 = "Resistor_SMD:R_0603_1608Metric"


def build():
    d = kicadgen.Design(
        name="hand",
        namespace=uuid.UUID("0b8ff1f3-6c5c-4d0e-9d1e-5a6f3f0c7a11"),
        outline=(100.0, 100.0, 125.0, 115.0),
    )
    d.power_nets = {"VCC": "VCC", "GND": "GND"}
    d.flagged_nets = ["VCC", "GND"]
    header = "Connector_PinHeader_2.54mm:PinHeader_1x02_P2.54mm_Vertical"
    d.add("J1", "Connector_Generic:Conn_01x02", "IN", header, sch_at=(50.8, 50.8), pcb_at=(103.0, 104.0),
          nets={"1": "VCC", "2": "GND"})
    d.add("R1", "Device:R", "10k", R0603, sch_at=(71.12, 45.72), pcb_at=(110.0, 104.0),
          nets={"1": "VCC", "2": OUT})
    d.add("R2", "Device:R", R2_VALUE, R0603, sch_at=(71.12, 58.42), pcb_at=(R2_X, 104.0),
          nets={"1": OUT, "2": "GND"})
    d.track("VCC", [(103.0, 104.0), (109.175, 104.0)], "F.Cu", width=VCC_WIDTH)
    d.track(OUT, [(110.825, 104.0), (R2_X - 0.825, 104.0)], "F.Cu")
    d.track("GND", [(R2_X + 0.825, 104.0), (R2_X + 0.825, 110.0)], "F.Cu")
    d.via("GND", R2_X + 0.825, 110.0, size=LINK_VIA, drill=0.3)
    d.track("GND", [(R2_X + 0.825, 110.0), (103.0, 110.0), (103.0, 106.54)], "B.Cu")
    return d
"""


def cli(*words: object) -> subprocess.CompletedProcess:
    return subprocess.run([sys.executable, str(CLI), *map(str, words)], capture_output=True, text=True)


def git(folder: Path, *words: str) -> None:
    who = ["-c", "user.name=Owner", "-c", "user.email=owner@example.com", "-c", "commit.gpgsign=false"]
    subprocess.run(["git", "-C", str(folder), *who, *words], capture_output=True, check=True)


def regenerated(tmp_path: Path, text: str, old: str, new: str, *flags: str) -> tuple[dict, str, Path]:
    """A design committed with its board, then changed in 1 place and built again: what the diff says."""
    project = tmp_path / "project"
    project.mkdir()
    design = project / "design.py"
    design.write_text(text, encoding="utf-8")
    built = cli("design", design, *flags)
    assert built.returncode == 0, built.stdout + built.stderr
    pcb = next(project.glob("*.kicad_pcb"))
    shutil.copy(pcb, tmp_path / "before.kicad_pcb")
    git(project, "init", "-q")
    git(project, "add", "design.py", pcb.name, pcb.with_suffix(".kicad_pro").name)
    git(project, "commit", "-qm", "first")
    assert cli("diff", project, "--exit-code").returncode == 0
    assert text.count(old) == 1
    design.write_text(text.replace(old, new), encoding="utf-8")
    built = cli("design", design, *flags)
    assert built.returncode == 0, built.stdout + built.stderr
    proc = cli("diff", project)
    assert proc.returncode == 0, proc.stderr
    report = json.loads((project / "build" / "diff" / "diff.json").read_text(encoding="utf-8"))
    return report, proc.stdout, pcb


def names(report: dict) -> dict[str, list[str]]:
    """What the report names, by section, with every section that is empty left out."""
    said = {s: [r.get("ref") or r.get("net") or r["what"] for r in report[s]] for s in report["counts"]}
    return {s: found for s, found in said.items() if found}


@needs_libs
@pytest.mark.parametrize(
    ("old", "new", "expected"),
    [
        ('R2_VALUE = "10k"', 'R2_VALUE = "22k"', {"parts": ["R2"]}),
        ("VCC_WIDTH = 0.3", "VCC_WIDTH = 0.5", {"tracks": ["VCC"]}),
        # R2 stands elsewhere, and with it the ends of the 2 nets that reach it and its via; VCC does not.
        ("R2_X = 116.0", "R2_X = 118.0", {"parts": ["R2"], "tracks": ["GND", "/OUT"], "vias": ["GND"]}),
        ('OUT = "OUT"', 'OUT = "SENSE"', {"nets": ["/SENSE"]}),
        ("LINK_VIA = 0.6", "LINK_VIA = 0.7", {"vias": ["GND"]}),
        ("pcb_at=(R2_X, 104.0)", "pcb_at=(R2_X, 104.0), pcb_rot=90", {"parts": ["R2"]}),
        ("pcb_at=(R2_X, 104.0)", 'pcb_at=(R2_X, 104.0), pcb_layer="B.Cu"', {"parts": ["R2"]}),
    ],
    ids=["value", "width", "place", "net", "via", "turn", "side"],
)
def test_1_change_of_a_design_file_names_what_it_changed_and_nothing_else(tmp_path, old, new, expected):
    report, said, _ = regenerated(tmp_path, HAND, old, new)
    assert {s: sorted(n) for s, n in names(report).items()} == {s: sorted(n) for s, n in expected.items()}
    assert report["refilled"] == [] and report["not_judged"] == []
    if expected == {"parts": ["R2"]}:  # 1 thing of R2 changed, and 1 is said of it
        assert len(said.split("R2: ")[1].splitlines()[0].split(", ")) == 1, said
    if "parts" in expected and "tracks" in expected:
        (r2,) = report["parts"]
        assert r2["moved_mm"] == 2.0 and r2["turned_deg"] == 0.0
        rows = {r["net"]: r for r in report["tracks"]}
        # OUT: from 110.825 to R2_X - 0.825. GND: 6 mm down, then to x = 103 and 3.46 mm up.
        assert rows["/OUT"]["length_mm"] == pytest.approx([4.35, 6.35], abs=1e-3)
        assert rows["GND"]["length_mm"] == pytest.approx([6 + 13.825 + 3.46, 6 + 15.825 + 3.46], abs=1e-3)
        assert "R2: moved 2.00 mm" in said


def redrawn(before: Path, after: Path) -> dict[str, list[str]]:
    """The nets whose segments, and whose vias, are not the same in the 2 files, each segment with an end
    first or last."""
    states = [kicadgen.board_copper(path) for path in (before, after)]
    sides = {
        "tracks": [{(net, frozenset((a, b)), w, ly) for net, a, b, w, ly in s["segments"]} for s in states],
        "vias": [set(s["vias"]) for s in states],
    }
    found = {kind: sorted({item[0] for item in was ^ now}) for kind, (was, now) in sides.items()}
    return {kind: nets for kind, nets in found.items() if nets}


@needs_libs
@needs_router
@pytest.mark.parametrize(
    ("old", "new", "parts"),
    [
        ('        "100n",', '        "220n",', ["C1"]),
        # 4 mm to the right: clear of the washer of H2 at (120.5, 114.6), where FreeRouting leaves GND open
        # at (116.0, 113.0).
        ("pcb_at=(110.0, 114.0)", "pcb_at=(114.0, 114.0)", ["C1"]),
    ],
    ids=["value", "place"],
)
def test_a_routed_board_names_the_part_and_the_nets_the_router_drew_otherwise(tmp_path, old, new, parts):
    text = FIRST.read_text(encoding="utf-8")
    report, _, pcb = regenerated(tmp_path, text, old, new, "--route", "--router", "freerouting")
    drawn = redrawn(tmp_path / "before.kicad_pcb", pcb)
    assert {s: sorted(n) for s, n in names(report).items()} == {"parts": parts, **drawn}
    # A value alone moves no copper; a part elsewhere is reached by other tracks.
    assert ("tracks" in drawn) == ("pcb_at" in old)
