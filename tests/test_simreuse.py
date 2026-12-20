"""`workcenter verify` takes an ngspice run from the gates' run of the same deck, and only then.

A run is the same when the deck's text, every file of the folder it runs in, every file its text names,
the init files and the ngspice program are what they were (tools/simreuse.py). The engine here is a
stand-in (conftest.stand_in): it reads the RC divider's 2 resistors and the temperature from the deck,
prints the output voltage as ngspice does, and leaves 1 line for each run in the file NGSPICE_RUNS
names, so a test counts the runs a command started. The last 2 tests run ngspice itself and skip
without it.
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path

import pytest
from conftest import engine, engine_absent, engine_program, stand_in

ROOT = Path(__file__).resolve().parents[1]
CLI = ROOT / "tools" / "workcenter"
BOARDS = ROOT / "tests" / "boards"
sys.path.insert(0, str(ROOT / "tools"))
sys.path.insert(0, str(ROOT / "tests"))
import simreuse  # noqa: E402
from test_verify import project_with_package  # noqa: E402

pytestmark = pytest.mark.skipif(sys.platform == "win32", reason="POSIX-only: a stand-in engine's first line")

NGSPICE = """import os, re, sys
args = sys.argv[1:]
log, deck = args[args.index("-o") + 1], args[-1]
text = open(deck).read()
with open(os.environ["NGSPICE_RUNS"], "a") as fh:
    fh.write(os.path.join(os.getcwd(), deck) + "\\n")
SCALE = {"k": 1e3, "u": 1e-6, "n": 1e-9}


def number(word):
    return float(word[:-1]) * SCALE[word[-1]] if word[-1] in SCALE else float(word)


temp = 27.0
for m in re.finditer(r"^\\.options temp=(\\S+)", text, re.M):
    temp = float(m.group(1))
r = {}
for m in re.finditer(r"^(R\\d) \\S+ \\S+ (\\S+) tc1=(\\S+)", text, re.M):
    r[m.group(1)] = number(m.group(2)) * (1 + number(m.group(3)) * (temp - 27))
for m in re.finditer(r"^\\.include (\\S+)", text, re.M):
    r["R2"] *= float(open(m.group(1).strip('"')).read().split()[-1])  # the gate writes the path quoted
with open(log, "w") as fh:
    fh.write(f"Doing analysis at TEMP = {temp:f} and TNOM = 27.000000\\n\\n")
    fh.write(f"vout = {5 * r['R2'] / (r['R1'] + r['R2']):e}\\n")
"""


@pytest.fixture
def engine_runs(tmp_path, monkeypatch):
    """The stand-in ngspice as the engine of every command, and the file its runs are counted in. The SIM
    gate reads the schematic's parts with kicad-cli itself (its thermal check asks every fitted part), so
    a test that runs the gate needs kicad-cli (needs_kicad_cli); its runs are not counted."""
    monkeypatch.setenv("NGSPICE", str(stand_in(tmp_path / "bin" / "ngspice", NGSPICE)))
    monkeypatch.setenv("WORKCENTER_LOCK", "off")
    monkeypatch.setenv("WORKCENTER_TIMINGS", "off")
    runs = tmp_path / "runs.log"
    monkeypatch.setenv("NGSPICE_RUNS", str(runs))
    return runs


def run(*args: object) -> tuple[int, dict]:
    proc = subprocess.run(
        [sys.executable, str(CLI), "--json", *map(str, args)], capture_output=True, text=True, check=False
    )
    assert proc.stdout.strip(), proc.stderr
    return proc.returncode, json.loads(proc.stdout)[0]


def count(runs: Path) -> int:
    """The engine runs since the last count."""
    n = len(runs.read_text(encoding="utf-8").splitlines()) if runs.is_file() else 0
    runs.write_text("", encoding="utf-8")
    return n


def judged(record: dict) -> dict:
    """What a verify run found, without how long it took and what it says of the runs it took."""
    details = {k: v for k, v in record["details"].items() if k != "sim_runs"}
    return {
        "status": record["status"],
        "summary": record["summary"].split("; ngspice:")[0],
        "details": details,
    }


needs_kicad_cli = engine(pytest.mark.skipif(engine_absent("kicad-cli"), reason="kicad-cli is not installed"))


@needs_kicad_cli
def test_verify_takes_the_gates_runs_of_an_unchanged_deck_and_says_so(tmp_path, engine_runs):
    project = project_with_package(tmp_path)
    twin = project_with_package(tmp_path / "twin")
    code, sim = run("sim", project)
    assert code == 0, sim
    ran = count(engine_runs)
    assert ran == sim["details"]["corners"]["runs"] + 1 > 10
    assert "sim_runs" not in sim["details"]  # the gate runs every deck itself, and says nothing new
    logs = {p: p.read_bytes() for p in (project / "build" / "sim").rglob("*.log")}

    code, verify = run("verify", project)
    assert code == 0, verify
    again = count(engine_runs)
    taken = verify["details"]["sim_runs"]["taken"]
    # The check of the traceability table asks for vout's least and greatest, so verify may ask for
    # corners the gate did not run: those run now, and every other run is the gate's.
    assert taken >= ran - 2 and again == verify["details"]["sim_runs"]["run"] <= 4
    assert verify["summary"].endswith(
        f"; ngspice: {taken} of {taken + again} runs taken from an earlier run of the same deck, files "
        "and engine (--fresh runs each again)"
    )
    # Each log is there with the bytes its run wrote.
    assert {p: p.read_bytes() for p in logs} == logs

    # A package checked on a project of its own, with no earlier run: the same record.
    code, alone = run("verify", twin)
    assert code == 0 and count(engine_runs) == taken + again
    assert "sim_runs" not in alone["details"] and "ngspice:" not in alone["summary"]
    text = json.dumps(judged(verify)).replace(str(project), "P")
    assert text == json.dumps(judged(alone)).replace(str(twin), "P")

    # --fresh takes none.
    code, fresh = run("verify", project, "--fresh")
    assert code == 0 and count(engine_runs) == taken + again
    assert "sim_runs" not in fresh["details"] and judged(fresh) == judged(verify)


@needs_kicad_cli
def test_a_run_is_not_taken_when_what_it_read_differs(tmp_path, engine_runs):
    project = project_with_package(tmp_path)
    deck = project / "sim" / "rc_divider.cir"
    model = tmp_path / "library" / "scale.lib"
    model.parent.mkdir()
    model.write_text("* scale 1.0\n", encoding="utf-8")
    deck.write_text(
        deck.read_text(encoding="utf-8").replace(".control", f".include {model}\n.control"), encoding="utf-8"
    )

    def sim_then_verify(change=None) -> tuple[int, dict]:
        """Engine runs verify started after a gate run and a change, and verify's record."""
        code, _ = run("sim", project)
        assert code == 0
        full = count(engine_runs)
        if change:
            change()
        code, record = run("verify", project)
        return full, count(engine_runs), code, record

    full, after, code, record = sim_then_verify()
    assert code == 0 and after <= 4 and record["details"]["sim_runs"]["taken"] > 10

    # The deck's own text: every run of it again, and the new value is the one judged.
    def other_deck() -> None:
        deck.write_text(deck.read_text(encoding="utf-8").replace("R2 out 0 10k", "R2 out 0 12k"))

    full, after, code, record = sim_then_verify(other_deck)
    assert after >= full and code == 1
    assert "sim_runs" not in record["details"]
    assert any("rc_divider:vout=2.72" in f for f in record["details"]["failures"]), record
    deck.write_text(deck.read_text(encoding="utf-8").replace("R2 out 0 12k", "R2 out 0 10k"))

    # A model the deck includes from outside its folder.
    full, after, code, record = sim_then_verify(lambda: model.write_text("* scale 1.2\n", encoding="utf-8"))
    assert after >= full and code == 1 and "sim_runs" not in record["details"]
    model.write_text("* scale 1.0\n", encoding="utf-8")

    # A file beside the deck, which a deck may read by a statement nobody parses.
    beside = project / "sim" / "stimulus.txt"
    full, after, code, record = sim_then_verify(lambda: beside.write_text("0 1\n", encoding="utf-8"))
    assert after >= full and code == 0 and "sim_runs" not in record["details"]

    # The engine: another program at the same path.
    engine = Path(os.environ["NGSPICE"])
    full, after, code, record = sim_then_verify(lambda: stand_in(engine, NGSPICE + "# a newer release\n"))
    assert after >= full and code == 0 and "sim_runs" not in record["details"]

    # With nothing changed the runs are taken again.
    full, after, code, record = sim_then_verify()
    assert code == 0 and after <= 4 and record["details"]["sim_runs"]["taken"] > 10


def test_a_key_names_everything_a_run_reads(tmp_path, monkeypatch):
    engine = stand_in(tmp_path / "bin" / "ngspice", "pass\n")
    home = tmp_path / "home"
    folder = tmp_path / "run"
    outside = tmp_path / "library" / "part.lib"
    nested = tmp_path / "library" / "inner.lib"
    for p in (home, folder, outside.parent):
        p.mkdir(parents=True)
    nested.write_text("* inner\n", encoding="utf-8")
    outside.write_text(f".include {nested}\n", encoding="utf-8")
    deck = folder / "d.cir"
    deck.write_text(f"* deck\n.include {outside}\n.include beside.sp\n", encoding="utf-8")
    (folder / "beside.sp").write_text("* beside\n", encoding="utf-8")
    key = simreuse.key(deck, home, str(engine))
    assert key and key == simreuse.key(deck, home, str(engine))

    def moved(path: Path, text: str) -> bool:
        before = path.read_text(encoding="utf-8") if path.is_file() else None
        path.write_text(text, encoding="utf-8")
        new = simreuse.key(deck, home, str(engine))
        if before is None:
            path.unlink()
        else:
            path.write_text(before, encoding="utf-8")
        assert simreuse.key(deck, home, str(engine)) == key  # and back
        return new != key

    assert moved(deck, deck.read_text() + "* a comment\n")
    assert moved(folder / "beside.sp", "* other\n")
    assert moved(folder / "new.txt", "a file the deck may read\n")
    assert moved(outside, outside.read_text() + "* more\n")
    assert moved(nested, "* another inner\n")  # a file named by a file the deck names
    spaced = tmp_path / "my library" / "part.lib"
    spaced.parent.mkdir()
    spaced.write_text("* a model\n", encoding="utf-8")
    deck.write_text(deck.read_text() + f'.include "{spaced}"\n', encoding="utf-8")
    key = simreuse.key(deck, home, str(engine))
    assert moved(spaced, "* another model\n")  # a quoted path with a blank in it
    assert moved(folder / ".spiceinit", "set ngbehavior=ps\n")
    assert moved(home / ".spiceinit", "set ngbehavior=ps\n")
    monkeypatch.setenv("SPICE_LIB_DIR", str(tmp_path))
    assert simreuse.key(deck, home, str(engine)) != key
    monkeypatch.delenv("SPICE_LIB_DIR")
    assert simreuse.key(deck, home, str(tmp_path / "bin" / "none")) is None  # no engine, no key
    # A deck that draws random numbers gives another answer at each run: none of its runs is kept.
    for word in ("agauss(1, 0.1, 3)", "sunif(0)", "set rndseed=5"):
        deck.write_text(f"* deck\n.param x = {word}\n", encoding="utf-8")
        assert simreuse.key(deck, home, str(engine)) is None, word


def test_a_run_that_wrote_a_file_of_its_own_is_not_kept(tmp_path):
    """A deck may write a file a later step reads (`wrdata`): a run taken from the store would not
    write it. The store keeps only a run that left its folder as it found it, the log aside."""
    store = simreuse.Store(tmp_path / "store", read=True)
    folder = tmp_path / "run"
    folder.mkdir()
    log = folder / "ngspice.log"
    seen = simreuse.listing(folder, log)
    log.write_text("vout = 1\n", encoding="utf-8")
    assert store.put("a" * 64, log, 0, "out", "err", seen, folder)
    log.unlink()
    assert store.take("a" * 64, log) == (0, "out", "err") and log.read_text() == "vout = 1\n"
    (folder / "data.txt").write_text("1 2\n", encoding="utf-8")
    assert not store.put("b" * 64, log, 0, "", "", seen, folder)
    assert store.take("b" * 64, log) is None
    assert (store.taken, store.run) == (1, 2)
    # A store that is not read keeps runs and hands none out; a run of no key is counted and not kept.
    quiet = simreuse.Store(tmp_path / "store", read=False)
    assert quiet.take("a" * 64, log) is None
    assert not quiet.put(None, log, 0, "", "", simreuse.listing(folder, log), folder)
    # What a full run did not touch goes when it ends.
    store.prune()
    assert sorted(p.name for p in (tmp_path / "store").iterdir()) == ["a" * 64 + ".json", "a" * 64 + ".log"]
    simreuse.Store(tmp_path / "store", read=False).prune()
    assert not list((tmp_path / "store").iterdir())


# ------------------------------------------------------------------ ngspice itself


needs_ngspice = engine(pytest.mark.skipif(engine_absent("ngspice"), reason="ngspice is not installed"))


@needs_ngspice
def test_with_ngspice_itself_verify_takes_the_gates_runs_and_judges_as_a_fresh_run_does(tmp_path):
    """The stand-in above prints what this file wrote for it. Here ngspice runs the divider's deck and
    its corners, the store keeps what ngspice itself printed and logged, and a package judged on the
    kept runs is the package judged on runs started again: the record differs only in its seconds and
    in what it says of the runs it took."""
    project = project_with_package(tmp_path)
    code, sim = run("sim", project)
    assert code == 0, sim
    kept = len(list((project / "build" / "sim" / simreuse.FOLDER).glob("*.json")))
    assert kept == sim["details"]["corners"]["runs"] + 1 > 10
    store = project / "build" / "sim" / simreuse.FOLDER
    logs = {p: p.read_bytes() for p in (project / "build" / "sim").rglob("*.log") if store not in p.parents}
    assert logs

    code, verify = run("verify", project)
    assert code == 0, verify
    runs = verify["details"]["sim_runs"]
    assert runs["taken"] >= kept - 2 and runs["run"] <= 4, runs
    assert "runs taken from an earlier run of the same deck, files and engine" in verify["summary"]
    assert {p: p.read_bytes() for p in logs} == logs

    code, fresh = run("verify", project, "--fresh")
    assert code == 0, fresh
    assert "sim_runs" not in fresh["details"] and "ngspice:" not in fresh["summary"]
    assert judged(fresh) == judged(verify)


LIMIT = """* a maker's clamp, as ngspice reads it
.param x = limit(5, 0, 1)
v1 a 0 {x}
r1 a 0 1k
.control
op
print v(a)
.endc
.end
"""


@needs_ngspice
def test_ngspice_itself_draws_a_number_for_a_limit_of_3_arguments_so_such_a_deck_has_no_key(tmp_path):
    """A maker's model written for PSpice clamps with `limit(x, low, high)`. ngspice has 1 `limit`,
    of a nominal value and a spread, and reads the 3 arguments as that: `limit(5, 0, 1)` is 4 in one
    run and 6 in another, with `set ngbehavior=ps` too (ngspice 42, 2026-12-10). So the word alone,
    whatever its arguments, leaves a deck without a key: no run of it is taken for another."""
    for folder, init in ((tmp_path / "plain", ""), (tmp_path / "ps", "set ngbehavior=ps\n")):
        folder.mkdir()
        (folder / "limit.cir").write_text(LIMIT, encoding="utf-8")
        if init:
            (folder / ".spiceinit").write_text(init, encoding="utf-8")
        env = {**os.environ, "HOME": str(folder), "USERPROFILE": str(folder)}
        seen = set()
        for _ in range(24):
            proc = subprocess.run(
                [engine_program("ngspice"), "-b", "limit.cir"],
                cwd=folder,
                env=env,
                capture_output=True,
                text=True,
                check=False,
            )
            (line,) = [ln for ln in proc.stdout.splitlines() if ln.startswith("v(a) = ")]
            seen.add(float(line.split("=")[1]))
        assert seen == {4.0, 6.0}, (folder.name, seen)
        assert simreuse.key(folder / "limit.cir", folder, engine_program("ngspice")) is None


# ------------------------------------------------------------------ files ngspice finds by a folder's name


def keyed(tmp_path: Path, deck_text: str, **files: str) -> str | None:
    """The key of a deck in a folder of its own with the files given beside it, and an empty home."""
    engine_file = stand_in(tmp_path / "bin" / "ngspice", "pass\n")
    home, folder = tmp_path / "home", tmp_path / "run"
    for p in (home, folder):
        p.mkdir(exist_ok=True)
    for name, text in files.items():
        (home / name[5:] if name.startswith("home/") else folder / name).write_text(text, encoding="utf-8")
    (folder / "d.cir").write_text(deck_text, encoding="utf-8")
    return simreuse.key(folder / "d.cir", home, str(engine_file))


def test_a_deck_whose_files_cannot_all_be_named_has_no_key(tmp_path):
    """ngspice finds `source meas.sp` through `sourcepath`, and `$d/meas.sp` through a variable: the
    key cannot hold a file it cannot name, so such a run is never taken for another."""
    lib = tmp_path / "lib"
    lib.mkdir()
    (lib / "meas.sp").write_text("*ng_script\nop\n", encoding="utf-8")
    plain = "* deck\nv1 a 0 1\n.control\nsource meas.sp\n.endc\n.end\n"
    n = iter(range(100))

    def case(deck_text: str, **files: str) -> str | None:
        return keyed(tmp_path / str(next(n)), deck_text, **files)

    assert case(plain, **{"meas.sp": "op\n"})  # beside the deck: named, and in the key
    assert case(plain) is None  # found by a folder nobody named here
    assert case(plain, **{".spiceinit": f"set sourcepath = ( {lib} )\n", "meas.sp": "op\n"}) is None
    assert case(plain, **{"home/.spiceinit": f"set sourcepath = ( {lib} )\n", "meas.sp": "op\n"}) is None
    assert case(f"* deck\n.control\nset d = {lib}\nsource $d/meas.sp\n.endc\n.end\n") is None
    assert case(f"* deck\n.control\nsource {lib / 'meas.sp'}\n.endc\n.end\n")  # by its whole path
    assert case("* deck\n.include scale.lib\n.end\n") is None
    assert case("* deck\n.inc 'scale.lib'\n.end\n", **{"scale.lib": ".param s=1\n"})
    # `.lib name` alone starts a section; `.lib file name` opens a file
    assert case("* deck\n.lib typical\n.param s=1\n.endl\n.end\n")
    assert case("* deck\n.lib models.lib typical\n.end\n") is None
    assert case("* deck\n.lib models.lib typical\n.end\n", **{"models.lib": ".lib typical\n.endl\n"})
    assert case('* deck\n.model stim filesource (file="stim.txt")\n.end\n') is None
    assert case('* deck\n.model stim filesource (file="stim.txt")\n.end\n', **{"stim.txt": "0 0\n"})
    assert case("* deck\n* source nowhere.sp, in a comment\n.end\n")
    for word in ("trnoise(0.5 1n 0 0)", "TRRANDOM (2 1n 0 1 0)"):
        assert case(f"* deck\nV1 in 0 DC 5 {word}\n.end\n") is None, word


def measured(project: Path) -> str:
    log = (project / "build" / "sim" / "rc_divider.log").read_text(encoding="utf-8")
    return next(ln for ln in log.splitlines() if ln.startswith("vout"))


@needs_ngspice
@pytest.mark.parametrize("how", ["sourcepath", "variable"])
def test_with_ngspice_itself_a_script_found_by_a_folders_name_is_run_again_and_judged_as_fresh(tmp_path, how):
    """The measuring script lies outside sim/, and ngspice finds it by `sourcepath` or by a variable
    of the deck. The script changes after `sim`: verify starts ngspice again and fails as `--fresh`
    does, where a kept run said the old 2.5 V."""
    project = project_with_package(tmp_path)
    lib = tmp_path / "lib"
    lib.mkdir()
    (lib / "meas.sp").write_text("*ng_script\nop\nlet vout = v(out)\nprint vout\n", encoding="utf-8")
    deck = project / "sim" / "rc_divider.cir"
    control = "op\nlet vout = v(out)\nprint vout\n"
    text = deck.read_text(encoding="utf-8")
    assert control in text
    if how == "sourcepath":
        deck.write_text(text.replace(control, "source meas.sp\n"), encoding="utf-8")
        (project / "sim" / ".spiceinit").write_text(f"set sourcepath = ( {lib} )\n", encoding="utf-8")
    else:
        deck.write_text(text.replace(control, f"set d = {lib}\nsource $d/meas.sp\n"), encoding="utf-8")
    code, sim = run("sim", project)
    assert code == 0, sim
    assert measured(project).split()[-1] == "2.500000e+00"
    (lib / "meas.sp").write_text("*ng_script\nop\nlet vout = v(out)*1.2\nprint vout\n", encoding="utf-8")
    code, verify = run("verify", project)
    code_fresh, fresh = run("verify", project, "--fresh")
    assert (code, code_fresh) == (1, 1), verify
    assert verify["details"].get("sim_runs", {}).get("taken", 0) == 0
    assert judged(verify) == judged(fresh)
    assert any("rc_divider:vout=3.0 not in [2.45, 2.55]" in f for f in verify["details"]["failures"])


TRNOISE = """* a source with noise in the time domain
V1 in 0 DC 5 trnoise(0.5 1n 0 0)
R1 in out 10k
R2 out 0 10k
.control
tran 1n 20n
meas tran vmax max v(in)
.endc
.end
"""


@needs_ngspice
def test_ngspice_itself_draws_a_new_trnoise_at_each_run_so_such_a_deck_has_no_key(tmp_path):
    (tmp_path / "noise.cir").write_text(TRNOISE, encoding="utf-8")
    env = {**os.environ, "HOME": str(tmp_path), "USERPROFILE": str(tmp_path)}
    seen = set()
    for _ in range(4):
        proc = subprocess.run(
            [engine_program("ngspice"), "-b", "noise.cir"],
            cwd=tmp_path,
            env=env,
            capture_output=True,
            text=True,
            check=False,
        )
        (line,) = [ln for ln in proc.stdout.splitlines() if ln.startswith("vmax")]
        seen.add(line.split()[2])
    assert len(seen) > 1, seen
    assert simreuse.key(tmp_path / "noise.cir", tmp_path, engine_program("ngspice")) is None
