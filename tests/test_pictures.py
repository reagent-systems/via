"""`workcenter pictures`: boards drawn side by side, and a picture kept when nothing it is drawn from changed.

The engines are stand-ins (conftest.stand_in): a kicad-cli, an rsvg-convert and an ffmpeg that write a
file whose bytes are a hash of what they were asked and of the file they were asked about, and that
leave a line when they start and when they end in the file PICTURES_LOG names. So 2 runs that ask the
engines the same things write the same bytes, and the log says what ran, when, and under which ticket
of the engine lock. The version holds 2 boards, each with 1 part that names a 3D body, and 1 scene.
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
import time
from pathlib import Path

import pytest
from conftest import stand_in

ROOT = Path(__file__).resolve().parents[1]
CLI = ROOT / "tools" / "workcenter"

pytestmark = pytest.mark.skipif(sys.platform == "win32", reason="POSIX-only: a stand-in engine's first line")

ENGINE_HEAD = """import hashlib, os, struct, sys, time
from pathlib import Path

args = sys.argv[1:]


def note(word):
    with open(os.environ["PICTURES_LOG"], "a") as fh:
        ticket = os.environ.get("WORKCENTER_LOCK_TICKET", "-")
        fh.write(f"{word} {os.getpid()} {time.time()} {ticket} {NAME} {Path(args[-1]).parent.name}\\n")


def seed(*files):
    said = " ".join(Path(a).name if os.sep in a else a for a in args)
    h = hashlib.sha256(said.encode())
    for f in files:
        h.update(Path(f).read_bytes())
    return h.hexdigest().encode()


def png(w, h, text):
    head = b"\\x89PNG\\r\\n\\x1a\\n" + struct.pack(">I", 13) + b"IHDR" + struct.pack(">II", w, h)
    return head + b"\\x08\\x02\\x00\\x00\\x00" + text


def value(name):
    return args[args.index(name) + 1]


"""
KICAD = (
    ENGINE_HEAD
    + """NAME = "kicad-cli"
note("start")
source = args[-1]
svg = b"<svg><path d='" + seed(source) + b"'/></svg>"
if args[:3] == ["sch", "export", "svg"]:
    (Path(value("--output")) / (Path(source).stem + ".svg")).write_bytes(svg)
elif args[:3] == ["pcb", "export", "svg"]:
    Path(value("--output")).write_bytes(svg)
elif args[:2] == ["pcb", "render"]:
    time.sleep(float(os.environ.get("PICTURES_SLEEP", "0")))
    Path(value("--output")).write_bytes(png(int(value("--width")), int(value("--height")), seed(source)))
else:
    sys.exit(f"stand-in kicad-cli: not asked before: {args}")
note("end")
"""
)
RSVG = (
    ENGINE_HEAD
    + """NAME = "rsvg-convert"
Path(value("-o")).write_bytes(png(int(value("-w")), int(value("-w")) // 2, seed(args[-1])))
"""
)
FFMPEG = (
    ENGINE_HEAD
    + """NAME = "ffmpeg"
source = Path(value("-i"))
frames = sorted(source.parent.glob("*.png")) if "%" in source.name else [source]
head = b"GIF89a" if args[-1].endswith(".gif") else png(4, 2, b"")
Path(args[-1]).write_bytes(head + seed(*frames))
"""
)
SCENE = """import os, time
from pathlib import Path
with open(os.environ["PICTURES_LOG"], "a") as fh:
    fh.write(f"start {os.getpid()} {time.time()} - scene .\\n")
out = Path("build/assembly")
out.mkdir(parents=True, exist_ok=True)
(out / "assembly.txt").write_text("drawn from " + Path("notes.txt").read_text())
"""
BOARD = """(kicad_pcb
  (layers (0 "F.Cu" signal) (2 "B.Cu" signal))
  (footprint "Resistor:R_0603" (layer "F.Cu")
    (property "Reference" "R1")
    (model "${KIPRJMOD}/models/r.wrl"))
)
"""
SPIN = {"tilt": -55, "zoom": 0.9, "frames": 3}


def write(path: Path, text: str) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")
    return path


def version(root: Path) -> Path:
    """A version folder with 2 boards and 1 scene, and its pictures.json."""
    v = root / "v0.1"
    boards = []
    for name in ("base", "display"):
        write(v / name / f"{name}.kicad_pro", "{}\n")
        write(v / name / f"{name}.kicad_sch", f"(kicad_sch {name})\n")
        write(v / name / f"{name}.kicad_pcb", BOARD)
        write(v / name / "models" / "r.wrl", "#VRML V2.0 utf8\n")
        boards.append(
            {
                "path": name,
                "name": name,
                "prefix": f"{name}-",
                "strict": True,
                "stills": ["board-top.png", "board-3d-iso.png", "schematic.png"],
                "layers": f"layers-{name}.png",
                "spins": [{"as": f"{name}-spin.gif", **SPIN}],
            }
        )
    write(v / "assembly.py", SCENE)
    write(v / "notes.txt", "the first notes\n")
    # `reads` is named, and empty: the scene reads no file outside the version folder
    scenes = [{"script": "assembly.py", "copy": {"build/assembly/assembly.txt": "assembly.txt"}, "reads": []}]
    write(v / "pictures.json", json.dumps({"boards": boards, "scenes": scenes}, indent=2))
    return v


@pytest.fixture
def engines(tmp_path, monkeypatch):
    """The stand-in engines on PATH and a display named, so no run starts a real engine or Xvfb.
    Returns the log the engines write."""
    bin_dir = tmp_path / "bin"
    monkeypatch.setenv("KICAD_CLI", str(stand_in(bin_dir / "kicad-cli", KICAD)))
    stand_in(bin_dir / "rsvg-convert", RSVG)
    stand_in(bin_dir / "ffmpeg", FFMPEG)
    monkeypatch.setenv("PATH", str(bin_dir) + os.pathsep + os.environ["PATH"])
    monkeypatch.setenv("DISPLAY", ":99")
    monkeypatch.setenv("WORKCENTER_LOCK", "off")
    monkeypatch.setenv("WORKCENTER_TIMINGS", "off")
    log = tmp_path / "engines.log"
    monkeypatch.setenv("PICTURES_LOG", str(log))
    return log


def pictures(v: Path, *extra: str) -> tuple[int, dict, str]:
    proc = subprocess.run(
        [sys.executable, str(CLI), "--json", "pictures", str(v), *extra],
        capture_output=True,
        text=True,
        check=False,
    )
    records = json.loads(proc.stdout) if proc.stdout.strip() else [{}]
    return proc.returncode, records[0], proc.stdout + proc.stderr


def calls(log: Path) -> list[list[str]]:
    """The log's lines, word by word, and the log emptied for the next run."""
    lines = [ln.split() for ln in log.read_text(encoding="utf-8").splitlines()] if log.is_file() else []
    log.write_text("", encoding="utf-8")
    return lines


def tree(folder: Path) -> dict[str, bytes]:
    return {str(p.relative_to(folder)): p.read_bytes() for p in sorted(folder.rglob("*")) if p.is_file()}


def drawn(log: Path) -> set[str]:
    """What a run started an engine for: the folder of each board an engine was asked about, and `scene`."""
    return {"scene" if ln[4] == "scene" else ln[5] for ln in calls(log) if ln[0] == "start"}


def test_boards_drawn_side_by_side_give_the_bytes_of_boards_drawn_in_turn(tmp_path, engines, monkeypatch):
    monkeypatch.setenv("PICTURES_SLEEP", "0.05")
    one, four = version(tmp_path / "one"), version(tmp_path / "four")
    code, serial, text = pictures(one, "--jobs", "1")
    assert code == 0, text
    in_turn = [ln for ln in calls(engines) if ln[4] in ("kicad-cli", "scene")]
    code, side, text = pictures(four, "--jobs", "4")
    assert code == 0, text
    at_once = [ln for ln in calls(engines) if ln[4] in ("kicad-cli", "scene")]
    # docs/ holds the same files with the same bytes, copied in the same order, and so does build/.
    assert tree(four / "docs") == tree(one / "docs")
    assert side["details"]["copied"] == serial["details"]["copied"]
    # For each board 3 stills, the sheet of layers, 14 layers and 1 GIF; and the scene's file.
    assert side["summary"] == serial["summary"] == "37 files into v0.1/docs/"
    for name in ("base", "display"):
        assert tree(four / name / "build" / "render") == tree(one / name / "build" / "render")
    assert (one / "docs" / "base-spin.gif").read_bytes()[:6] == b"GIF89a"
    assert (one / "docs" / "assembly.txt").read_text() == "drawn from the first notes\n"

    # The record names the pictures in the manifest's order, whichever board's lane ended first: 2
    # runs that kept every picture write the same bytes (on fan-bulb v0.1, 4 boards, 2 such runs wrote
    # 2 orders).
    def recorded(v: Path) -> list[str]:
        record = json.loads((v / "build" / "pictures" / "record.json").read_text(encoding="utf-8"))
        return list(record["pictures"])

    manifest = json.loads((one / "pictures.json").read_text(encoding="utf-8"))
    names = []
    for b in manifest["boards"]:
        names += [f"render {b['name']}", *(f"spin {s['as']}" for s in b["spins"])]
    names += [f"scene {s['script']}" for s in manifest["scenes"]]
    assert recorded(one) == names and recorded(four) == names

    def spans(lines: list[list[str]]) -> list[tuple[float, float]]:
        began = {ln[1]: float(ln[2]) for ln in lines if ln[0] == "start" and ln[4] == "kicad-cli"}
        return sorted((began[ln[1]], float(ln[2])) for ln in lines if ln[0] == "end")

    def most_at_once(lines: list[list[str]]) -> int:
        marks = sorted([(a, 1) for a, _ in spans(lines)] + [(b, -1) for _, b in spans(lines)])
        level = best = 0
        for _, step in marks:
            level += step
            best = max(best, level)
        return best

    # With --jobs 1 no 2 engines run at once, and the order is the manifest's: each board's stills,
    # then its spin, then the scene. With --jobs 4 the 2 boards are drawn at once.
    assert most_at_once(in_turn) == 1
    order = [ln[4] if ln[4] == "scene" else ln[5] for ln in in_turn if ln[0] == "start"]
    assert order == sorted(order) and set(order) == {"base", "display", "scene"}
    assert most_at_once(at_once) >= 2
    # No 2 engines have 1 project open at once: the scene, which reads both boards, starts after the
    # last engine of a board has ended.
    scene_start = next(float(ln[2]) for ln in at_once if ln[4] == "scene")
    assert scene_start >= max(end for _, end in spans(at_once))
    # The same engine calls either way: a call is its engine, its words and the board it names.
    assert len(at_once) == len(in_turn)


def test_a_run_side_by_side_holds_the_engine_lock_once_and_every_engine_runs_under_it(
    tmp_path, engines, monkeypatch
):
    lock = tmp_path / "lock"
    lock.mkdir(mode=0o700)
    monkeypatch.setenv("WORKCENTER_LOCK", "on")
    monkeypatch.setenv("WORKCENTER_LOCK_DIR", str(lock))
    monkeypatch.setenv("PICTURES_SLEEP", "0.05")
    v = version(tmp_path)
    code, _, text = pictures(v, "--jobs", "4")
    assert code == 0, text
    tickets = {ln[3] for ln in calls(engines) if ln[4] == "kicad-cli"}
    # 1 ticket for the whole run, handed to every engine it starts, and gone when the run ends.
    assert len(tickets) == 1 and tickets != {"-"}
    (ticket,) = tickets
    assert Path(ticket).parent == lock and Path(ticket).name.endswith(".ticket")
    assert not list(lock.glob("*.ticket"))


def test_a_picture_is_drawn_again_only_when_what_it_is_drawn_from_changed(tmp_path, engines):
    v = version(tmp_path)
    code, first, text = pictures(v)
    assert code == 0, text
    assert drawn(engines) == {"base", "display", "scene"}
    docs = tree(v / "docs")
    assert first["details"]["kept"] == [] and len(first["details"]["drawn"]) == 5

    # Nothing changed: no engine starts, docs/ is written again with the same bytes, and the run says so.
    for p in (v / "docs").rglob("*"):
        if p.is_file():
            p.unlink()
    code, again, text = pictures(v)
    assert code == 0, text
    assert drawn(engines) == set()
    assert tree(v / "docs") == docs
    assert again["details"]["copied"] == first["details"]["copied"]
    assert again["details"]["drawn"] == []
    assert again["details"]["kept"] == [
        "render base",
        "spin base-spin.gif",
        "render display",
        "spin display-spin.gif",
        "scene assembly.py",
    ]
    assert again["summary"] == (
        "37 files into v0.1/docs/; 5 of 5 pictures kept as drawn: nothing they are drawn from changed "
        "(--force draws them again)"
    )

    def after(change, *extra: str) -> list[str]:
        change()
        code, record, text = pictures(v, *extra)
        assert code == 0, text
        calls(engines)
        return record["details"]["drawn"]

    base = v / "base"
    # A board's file: that board's pictures, and the scene, which may read any file of the version.
    edit = lambda: write(base / "base.kicad_pcb", BOARD + "(gr_line)\n")  # noqa: E731
    assert after(edit) == ["render base", "spin base-spin.gif", "scene assembly.py"]
    # A 3D body a board names.
    body = lambda: write(v / "display" / "models" / "r.wrl", "#VRML V2.0 utf8\n# taller\n")  # noqa: E731
    assert after(body) == ["render display", "spin display-spin.gif", "scene assembly.py"]
    # A file only the scene reads.
    assert after(lambda: write(v / "notes.txt", "other notes\n")) == ["scene assembly.py"]
    assert (v / "docs" / "assembly.txt").read_text() == "drawn from other notes\n"

    # The manifest's entry of 1 picture: that picture alone.
    def zoom() -> None:
        manifest = json.loads((v / "pictures.json").read_text())
        manifest["boards"][0]["spins"][0]["zoom"] = 0.5
        write(v / "pictures.json", json.dumps(manifest))

    assert after(zoom) == ["spin base-spin.gif"]

    # A picture that was drawn and is gone, or is not the file the run drew, is drawn again.
    def lose() -> None:
        (base / "build" / "render" / "board-top.png").unlink()
        (
            v / "display" / "build" / "pictures" / "spin" / "display-spin" / "render" / "board-spin.gif"
        ).write_bytes(b"x")

    assert after(lose) == ["render base", "spin display-spin.gif"]
    assert tree(v / "docs").keys() == docs.keys()
    # The tools: another engine at the same path draws everything again.
    tool = lambda: stand_in(Path(os.environ["KICAD_CLI"]), KICAD + "# a newer release\n")  # noqa: E731
    assert len(after(tool)) == 5
    # --force draws all 5 with nothing changed; a run after it keeps all 5.
    assert len(after(lambda: None, "--force")) == 5
    assert after(lambda: None) == []


def test_a_picture_that_failed_is_not_kept(tmp_path, engines):
    """A board whose part has no 3D body fails its strict render, before any engine starts, at every
    run: nothing of it is kept. A failed scene is run again too."""
    v = version(tmp_path)
    (v / "base" / "models" / "r.wrl").unlink()
    write(v / "assembly.py", "import sys\nsys.exit('the scene fell over')\n")
    for _ in range(2):
        code, record, text = pictures(v)
        assert code == 1, text
        assert drawn(engines) == set()
        assert record["details"]["failures"][0].startswith("base: render fail: ")
        assert "render base" not in record["details"].get("kept", [])
    write(v / "base" / "models" / "r.wrl", "#VRML V2.0 utf8\n")
    for _ in range(2):
        code, record, text = pictures(v)
        assert code == 1, text
        assert record["details"]["failures"] == ["assembly.py: exit 1: the scene fell over"]
    assert "scene assembly.py" not in record["details"]["kept"]


def test_a_strict_board_without_a_body_fails_at_once_and_draws_nothing(tmp_path, engines):
    """The 3D views of a strict board draw a part whose body is absent bare, and the render failed on it
    after drawing the board's every picture (fan-bulb v0.1: 110.77 s of stills, STATUS.md). The same
    verdict comes before any engine starts, naming the folder the body was looked for in."""
    v = version(tmp_path)
    (v / "base" / "models" / "r.wrl").unlink()
    t0 = time.monotonic()
    code, record, text = pictures(v)
    took = time.monotonic() - t0
    assert code == 1, text
    assert took < 2, took
    line = record["details"]["failures"][0]
    assert line.startswith("base: render fail: 1 parts drawn without a 3D body: R1"), line
    assert str(v / "base" / "models") in line, line
    assert calls(engines) == []
    assert not (v / "base" / "build" / "render").exists()
    assert not (v / "display" / "build" / "render").exists()
    assert not (v / "docs").exists()
    # not strict: drawn as before, the bare part named and not failed on
    edit_manifest(v, lambda m: m["boards"][0].update(strict=False))
    code, record, text = pictures(v)
    assert code == 0, text
    assert drawn(engines) == {"base", "display", "scene"}
    # the framing check draws no stills, and its turns were never strict: drawn as before
    edit_manifest(v, lambda m: m["boards"][0].update(strict=True))
    code, record, text = pictures(v, "--frames", "2")
    assert code == 0, text
    # the body back: the strict run draws as before
    write(v / "base" / "models" / "r.wrl", "#VRML V2.0 utf8\n")
    code, record, text = pictures(v)
    assert code == 0, text
    assert "render base" in record["details"]["drawn"]


def render(board: Path, *extra: str) -> tuple[int, dict, str]:
    proc = subprocess.run(
        [sys.executable, str(CLI), "--json", "render", str(board), *extra],
        capture_output=True,
        text=True,
        check=False,
    )
    records = json.loads(proc.stdout) if proc.stdout.strip() else [{}]
    return proc.returncode, records[0], proc.stdout + proc.stderr


def test_render_strict_fails_before_any_engine_and_names_the_library_folder(tmp_path, engines, monkeypatch):
    """`render --strict` of the 3D views: a part whose library body is absent fails the gate before
    kicad-cli starts, and the line names where ${KICAD10_3DMODEL_DIR} pointed."""
    board = version(tmp_path) / "base"
    pcb = board / "base.kicad_pcb"
    pcb.write_text(BOARD.replace("${KIPRJMOD}/models/r.wrl", "${KICAD10_3DMODEL_DIR}/R.3dshapes/r.step"))
    lib = tmp_path / "lib"
    monkeypatch.setenv("KICAD10_3DMODEL_DIR", str(lib))
    out = tmp_path / "out"
    code, record, text = render(board, "--out", str(out), "--views", "3d", "--strict")
    assert code == 1 and record["status"] == "fail", text
    assert record["summary"].startswith("1 parts drawn without a 3D body: R1"), record["summary"]
    assert f"${{KICAD10_3DMODEL_DIR}} = {lib}" in record["summary"], record["summary"]
    assert calls(engines) == [] and not (out / "render").exists()
    # not strict: rendered as before, the part named
    code, record, text = render(board, "--out", str(out), "--views", "3d")
    assert code == 0, text
    assert record["summary"].endswith("1 parts drawn without a 3D body: R1"), record["summary"]
    # the body in the library: the strict run renders
    write(lib / "R.3dshapes" / "r.step", "x")
    code, record, text = render(board, "--out", str(out), "--views", "3d", "--strict")
    assert code == 0, text
    assert {ln[0] for ln in calls(engines)} == {"start", "end"}


def test_doctor_names_a_3d_library_that_holds_no_body(tmp_path, monkeypatch):
    """The folder ${KICAD10_3DMODEL_DIR} names (the installed library when unset) with no body in it:
    every part whose footprint names a library body is drawn bare, so the row degrades Via."""
    import importlib.machinery
    import types

    loader = importlib.machinery.SourceFileLoader("workcenter_cli", str(CLI))
    cli = types.ModuleType("workcenter_cli")
    cli.__file__ = str(CLI)
    sys.modules[cli.__name__] = cli
    loader.exec_module(cli)
    lib = tmp_path / "3dmodels"
    monkeypatch.setenv("KICAD10_3DMODEL_DIR", str(lib))
    row = cli.bodies_row()
    assert not row["ok"] and not row["required"] and not row.get("advisory")
    assert str(lib) in row["line"] and "KICAD10_3DMODEL_DIR" in row["line"]
    assert cli.doctor_checks_degraded({"3dmodels": row}) == ["3dmodels"]
    write(lib / "Resistor_SMD.3dshapes" / "R_0603_1608Metric.step", "x")
    row = cli.bodies_row()
    assert row["ok"] and str(lib) in row["line"]
    monkeypatch.delenv("KICAD10_3DMODEL_DIR")
    assert cli.DEFAULT_3DMODEL_DIR in cli.bodies_row()["line"]


def test_the_framing_check_keeps_nothing_and_records_nothing(tmp_path, engines):
    v = version(tmp_path)
    for _ in range(2):
        code, record, text = pictures(v, "--frames", "2")
        assert code == 0, text
        assert drawn(engines) == {"base", "display", "scene"}
    assert not (v / "docs").exists() and not (v / "build" / "pictures" / "record.json").exists()


def edit_manifest(v: Path, change) -> None:
    manifest = json.loads((v / "pictures.json").read_text(encoding="utf-8"))
    change(manifest)
    write(v / "pictures.json", json.dumps(manifest, indent=2))


def test_a_scene_whose_entry_names_no_reads_is_drawn_at_every_run_and_the_run_says_so(tmp_path, engines):
    """A scene script may read a file outside the version folder (a shared library of bodies, a module
    of the project), and nothing but its entry's `reads` says which. A manifest written before
    pictures were kept has none: its scenes are drawn at every run, as they were, until it does."""
    v = version(tmp_path)
    write(tmp_path / "shared.txt", "first shared\n")
    write(v / "assembly.py", SCENE.replace('Path("notes.txt")', 'Path("../shared.txt")'))
    edit_manifest(v, lambda m: m["scenes"][0].pop("reads"))
    why = (
        "scene assembly.py is drawn at every run: its entry in pictures.json names no `reads` (the "
        "files outside the version folder the script reads; [] for none)"
    )
    for text in ("first shared\n", "second shared\n", "second shared\n"):
        write(tmp_path / "shared.txt", text)
        code, record, said = pictures(v)
        assert code == 0, said
        assert "scene" in drawn(engines)
        assert (v / "docs" / "assembly.txt").read_text() == "drawn from " + text
        assert "scene assembly.py" in record["details"]["drawn"]
        assert why in record["details"]["notes"] and why in record["summary"]
    kept = json.loads((v / "build" / "pictures" / "record.json").read_text(encoding="utf-8"))["pictures"]
    assert "scene assembly.py" not in kept and "render base" in kept
    # with the file named, the scene is kept, and drawn again when the file changes
    edit_manifest(v, lambda m: m["scenes"][0].update(reads=["../shared.txt"]))
    code, record, said = pictures(v)
    assert record["details"]["drawn"] == ["scene assembly.py"] and record["details"]["notes"] == []
    code, record, said = pictures(v)
    assert record["details"]["drawn"] == [], said
    write(tmp_path / "shared.txt", "third shared\n")
    code, record, said = pictures(v)
    assert record["details"]["drawn"] == ["scene assembly.py"]
    assert (v / "docs" / "assembly.txt").read_text() == "drawn from third shared\n"


def test_a_body_named_by_a_variable_of_kicads_settings_is_read_where_kicad_reads_it(
    tmp_path, engines, monkeypatch
):
    """`${MYLIB}/r.wrl`, with MYLIB set in KiCad's own settings (kicad_common.json, `environment.vars`)
    and not in the environment: KiCad loads the body from there, so its change draws the board again.
    A variable nobody sets leaves the body unknown: the board is drawn at every run, and the run says so."""
    v = version(tmp_path)
    board = v / "base" / "base.kicad_pcb"
    write(board, board.read_text(encoding="utf-8").replace("${KIPRJMOD}/models/r.wrl", "${MYLIB}/r.wrl"))
    # not strict: `render --strict` looks for a body by the environment alone, and calls this one absent
    edit_manifest(v, lambda m: m["boards"][0].update(strict=False))
    lib = tmp_path / "mylib"
    write(lib / "r.wrl", "#VRML V2.0 utf8\n# 0.2 mm\n")
    config = tmp_path / "kicad-config"
    settings = write(
        config / "10.0" / "kicad_common.json", json.dumps({"environment": {"vars": {"MYLIB": str(lib)}}})
    )
    monkeypatch.setenv("KICAD_CONFIG_HOME", str(config))
    monkeypatch.delenv("MYLIB", raising=False)
    code, record, said = pictures(v)
    assert code == 0 and record["details"]["notes"] == [], said
    code, record, said = pictures(v)
    assert record["details"]["drawn"] == [], said
    calls(engines)
    write(lib / "r.wrl", "#VRML V2.0 utf8\n# 1.5 mm\n")
    code, record, said = pictures(v)
    assert record["details"]["drawn"] == ["render base", "spin base-spin.gif", "scene assembly.py"], said
    # the settings name another folder: the same
    other = tmp_path / "otherlib"
    write(other / "r.wrl", "#VRML V2.0 utf8\n# 3 mm\n")
    write(settings, json.dumps({"environment": {"vars": {"MYLIB": str(other)}}}))
    code, record, said = pictures(v)
    assert "render base" in record["details"]["drawn"], said
    # the environment wins over the settings, as in KiCad
    monkeypatch.setenv("MYLIB", str(lib))
    code, record, said = pictures(v)
    assert "render base" in record["details"]["drawn"], said
    code, record, said = pictures(v)
    assert record["details"]["drawn"] == [], said
    # set nowhere: drawn at every run
    monkeypatch.delenv("MYLIB")
    write(settings, json.dumps({"environment": {"vars": {}}}))
    why = (
        "render base is drawn at every run: the board names the body ${MYLIB}/r.wrl by a variable "
        "that neither the environment nor KiCad's settings set"
    )
    for _ in range(2):
        code, record, said = pictures(v)
        assert code == 0, said
        assert {"render base", "spin base-spin.gif", "scene assembly.py"} <= set(record["details"]["drawn"])
        assert why in record["details"]["notes"]
    # the first of the 2 runs drew every picture (the settings changed); the second kept the other board's
    assert record["details"]["kept"] == ["render display", "spin display-spin.gif"]
