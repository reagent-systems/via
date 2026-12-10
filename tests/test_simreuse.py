"""`workcenter verify` takes an ngspice run from the gates' run of the same deck, and only then.

A run is the same when the deck's text, every file of the folder it runs in, every file its text names,
the init files and the ngspice program are what they were (tools/simreuse.py). The engine here is a
stand-in (conftest.stand_in): it reads the RC divider's 2 resistors and the temperature from the deck,
prints the output voltage as ngspice does, and leaves 1 line for each run in the file NGSPICE_RUNS
names, so a test counts the runs a command started.
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path

import pytest
from conftest import stand_in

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
    """The stand-in ngspice as the engine of every command, and the file its runs are counted in."""
    monkeypatch.setenv("NGSPICE", str(stand_in(tmp_path / "bin" / "ngspice", NGSPICE)))
    monkeypatch.setenv("KICAD_CLI", str(tmp_path / "bin" / "no-kicad-cli"))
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
