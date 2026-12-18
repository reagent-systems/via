"""`workcenter mutate`: each mutation in a project's list, in its own copy of the firmware, must fail
the project's tests (PROCESSES.md P18 step 4).

The firmware is written by each test: a clamp in C with a host test that checks below, above and inside
the range, built by make with -Werror. Its build/ folder holds a stale test binary that always passes:
a copy that kept build/ would run it and let every mutation survive.
"""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
import time
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
CLI = ROOT / "tools" / "workcenter"

pytestmark = pytest.mark.skipif(
    shutil.which("cc") is None or shutil.which("make") is None,
    reason="a C compiler and make are not installed",
)

CLAMP = """#include "clamp.h"

int clamp(int v, int lo, int hi)
{
    if (v < lo)
        return lo;
    if (v > hi)
        return hi;
    return v;
}
"""
TEST = """#include <stdio.h>
#include "clamp.h"

static int failed;

static void check(int got, int want, const char *what)
{
    if (got != want) {
        printf("FAILED %s: %d, not %d\\n", what, got, want);
        failed = 1;
    }
}

int main(void)
{
    check(clamp(-1, 0, 10), 0, "below");
    check(clamp(11, 0, 10), 10, "above");
    check(clamp(5, 0, 10), 5, "inside");
    puts(failed ? "tests: failed" : "tests: passed");
    return failed;
}
"""
MAKEFILE = """.RECIPEPREFIX = >
test: build/test_clamp
> ./build/test_clamp
build/test_clamp: clamp.c clamp.h test_clamp.c
> mkdir -p build
> cc -Wall -Werror -o $@ clamp.c test_clamp.c
"""
MUTATIONS = [
    # caught: clamp(-1, 0, 10) returns -1
    {
        "name": "below not clamped",
        "file": "clamp.c",
        "old": "    if (v < lo)\n        return lo;\n",
        "new": "",
    },
    # survives: 10 is returned either way, and no test sits on the boundary
    {"name": "above from hi on", "file": "clamp.c", "old": "if (v > hi)", "new": "if (v >= hi)"},
    # does not build: proves nothing about the tests
    {"name": "a name not declared", "file": "clamp.c", "old": "return v;", "new": "return w;"},
]


def firmware(tmp_path: Path) -> Path:
    fw = tmp_path / "fw"
    (fw / "build").mkdir(parents=True)
    (fw / "clamp.c").write_text(CLAMP, encoding="utf-8")
    (fw / "clamp.h").write_text("int clamp(int v, int lo, int hi);\n", encoding="utf-8")
    (fw / "test_clamp.c").write_text(TEST, encoding="utf-8")
    (fw / "Makefile").write_text(MAKEFILE, encoding="utf-8")
    stale = fw / "build" / "test_clamp"
    stale.write_text("#!/bin/sh\necho stale\n", encoding="utf-8")
    stale.chmod(0o755)
    later = time.time() + 3600
    os.utime(stale, (later, later))  # newer than every source: make would not rebuild it
    return fw


def mutate(fw: Path, mutations: Path, *extra: object, json_out: bool = True) -> tuple[int, dict, str]:
    cmd = [
        sys.executable,
        str(CLI),
        *(["--json"] if json_out else []),
        "mutate",
        fw,
        "--mutations",
        mutations,
    ]
    proc = subprocess.run([*map(str, cmd), *map(str, extra)], capture_output=True, text=True, check=False)
    data = json.loads(proc.stdout) if json_out and proc.stdout.strip() else {}
    return proc.returncode, data, proc.stdout + proc.stderr


def test_each_mutation_is_caught_survives_or_does_not_build(tmp_path):
    fw = firmware(tmp_path)
    listed = tmp_path / "mutations.json"
    listed.write_text(json.dumps({"test": "make -k test", "mutations": MUTATIONS}), encoding="utf-8")
    sources = {p.name: p.read_bytes() for p in fw.rglob("*") if p.is_file()}
    code, data, text = mutate(fw, listed, "--jobs", "2")
    assert code == 1, text
    states = {m["name"]: m["state"] for m in data["mutations"]}
    assert states == {
        "below not clamped": "caught",
        "above from hi on": "survived",
        "a name not declared": "no build",
    }
    caught = next(m for m in data["mutations"] if m["state"] == "caught")
    assert caught["line"] == "FAILED below: -1, not 0"
    built = next(m for m in data["mutations"] if m["state"] == "no build")
    assert built["build_error"].startswith("clamp.c:9:12: error:") and "undeclared" in built["build_error"]
    assert data["counts"] == {"caught": 1, "survived": 1, "no build": 1}
    assert {
        p.name: p.read_bytes() for p in fw.rglob("*") if p.is_file()
    } == sources  # the tree is not written
    code, _, text = mutate(fw, listed, "--only", "below", json_out=False)
    assert code == 0, text
    assert text.splitlines()[-1].startswith("mutate: 1 mutations, 1 caught, 0 survived, 0 did not build")


def test_a_python_list_is_read_as_literals_and_its_copies_kept_with_work(tmp_path):
    fw = firmware(tmp_path)
    listed = tmp_path / "mutate.py"
    listed.write_text(
        "import sys\n"
        "TEST = 'make test'\n"
        "MUTATIONS = [\n"
        "    ('below not clamped', 'clamp.c', '    if (v < lo)\\n'\n"
        "     '        return lo;\\n', ''),\n"
        "]\n"
        "sys.exit(3)  # never run: the list is read as a literal\n",
        encoding="utf-8",
    )
    code, data, text = mutate(fw, listed, "--work", tmp_path / "work")
    assert code == 0, text
    assert data["test"] == "make test" and data["counts"]["caught"] == 1
    copy = tmp_path / "work" / "m000"
    assert "if (v < lo)" not in (copy / "clamp.c").read_text()
    assert (copy / "build" / "test_clamp").read_bytes()[
        :4
    ] == b"\x7fELF"  # built afresh, not the stale script


def test_a_list_s_copy_holds_only_the_paths_it_names(tmp_path):
    """A tree of 300 MB copied for each of 400 mutations is 120 GB written: COPY names what the tests read."""
    fw = firmware(tmp_path)
    (fw / "notes").mkdir()
    (fw / "notes" / "big.txt").write_text("not read by the tests\n", encoding="utf-8")
    listed = tmp_path / "mutate.py"
    listed.write_text(
        "TEST = 'make test'\n"
        "COPY = ['clamp.c', 'clamp.h', 'test_clamp.c', 'Makefile']\n"
        f"MUTATIONS = [{tuple(MUTATIONS[0].values())!r}]\n",
        encoding="utf-8",
    )
    code, data, text = mutate(fw, listed, "--work", tmp_path / "work")
    assert code == 0 and data["counts"]["caught"] == 1, text
    copy = tmp_path / "work" / "m000"
    assert sorted(p.name for p in copy.iterdir()) == [
        "Makefile",
        "build",
        "clamp.c",
        "clamp.h",
        "test_clamp.c",
    ]
    listed.write_text(
        f"COPY = ['clamp.c', 'gone.h']\nMUTATIONS = [{tuple(MUTATIONS[0].values())!r}]\n", encoding="utf-8"
    )
    code, _, text = mutate(fw, listed, "--work", tmp_path / "work2", json_out=False)
    assert code == 1 and "mutate: copy: gone.h is not there" in text, text
    assert not (tmp_path / "work2").exists()  # nothing ran
    listed.write_text("COPY = 'clamp.c'\nMUTATIONS = []\n", encoding="utf-8")
    code, _, text = mutate(fw, listed, json_out=False)
    assert code == 1 and "COPY is not a list of paths" in text, text


def test_a_mutation_of_a_file_no_copy_holds_is_refused_by_its_name(tmp_path):
    """The copy would hold no clamp.c to change: the run ended in a FileNotFoundError traceback."""
    fw = firmware(tmp_path)
    listed = tmp_path / "mutate.py"
    listed.write_text(
        f"COPY = ['Makefile']\nMUTATIONS = [{tuple(MUTATIONS[0].values())!r}]\n", encoding="utf-8"
    )
    code, _, text = mutate(fw, listed, "--work", tmp_path / "work", json_out=False)
    assert code == 1 and "Traceback" not in text, text
    assert "mutate: mutate.py: mutation 1 (below not clamped): clamp.c is under no COPY path" in text, text
    assert not (tmp_path / "work").exists()  # nothing ran


@pytest.mark.parametrize("path", ["../outside.txt", "notes/../../outside.txt", "/etc/hostname"])
def test_a_copy_path_outside_the_tree_is_refused(tmp_path, path):
    """`work / '../x'` lands beside the copy, where its removal does not reach."""
    fw = firmware(tmp_path)
    (tmp_path / "outside.txt").write_text("not the firmware's\n", encoding="utf-8")
    listed = tmp_path / "mutate.py"
    listed.write_text(
        f"COPY = ['clamp.c', {path!r}]\nMUTATIONS = [{tuple(MUTATIONS[0].values())!r}]\n", encoding="utf-8"
    )
    code, _, text = mutate(fw, listed, "--work", tmp_path / "work", json_out=False)
    assert code == 1 and f"mutate: mutate.py: COPY: {path} is not a path inside the tree" in text, text
    assert not (tmp_path / "work").exists()


def test_anchors_are_checked_before_anything_runs(tmp_path):
    fw = firmware(tmp_path)
    listed = tmp_path / "mutations.json"
    twice = {"name": "every return", "file": "clamp.c", "old": "return", "new": "exit"}
    gone = {"name": "a file not there", "file": "nope.c", "old": "x", "new": "y"}
    listed.write_text(json.dumps([MUTATIONS[0], twice, gone]), encoding="utf-8")
    code, _, text = mutate(fw, listed, "--work", tmp_path / "work", json_out=False)
    assert code == 1
    assert "anchor: every return: clamp.c holds the old text 3 times" in text
    assert "anchor: a file not there: nope.c is not there" in text
    assert not (tmp_path / "work").exists()  # nothing ran
    listed.write_text(json.dumps(MUTATIONS[:1]), encoding="utf-8")
    code, _, text = mutate(fw, listed, "--test", "make test && false", json_out=False)
    assert code == 1 and "fails before any mutation" in text
    listed.write_text(json.dumps([{"name": "x", "file": "clamp.c"}]), encoding="utf-8")
    code, _, text = mutate(fw, listed, json_out=False)
    assert code == 1 and "needs name, file, old and new" in text


# ------------------------------------------------------------ the kept build
#
# `--keep-build` (a list's KEEP_BUILD): each copy starts from the unmutated copy with what its test run
# built, so make builds again only what reads the changed file. The firmware here has 2 objects, and
# each compile writes 1 line into the file COMPILE_LOG names: the count of lines is the count of builds.

SPLIT_MAKEFILE = """.RECIPEPREFIX = >
COMPILE_LOG ?= /dev/null
test: build/test_clamp
> ./build/test_clamp
build/test_clamp: build/clamp.o build/test_clamp.o
> cc -o $@ build/clamp.o build/test_clamp.o
build/clamp.o: clamp.c clamp.h
> MKDIR build
> echo clamp.c >> $(COMPILE_LOG)
> cc -Wall -Werror -c -o $@ clamp.c
build/test_clamp.o: test_clamp.c HEADER
> mkdir -p build
> echo test_clamp.c >> $(COMPILE_LOG)
> cc -Wall -Werror -c -o $@ test_clamp.c
"""


def split_firmware(tmp_path: Path, header: str = "clamp.h", mkdir: str = "mkdir -p") -> Path:
    fw = firmware(tmp_path)
    text = SPLIT_MAKEFILE.replace("HEADER", header).replace("MKDIR", mkdir)
    (fw / "Makefile").write_text(text, encoding="utf-8")
    return fw


def compiles(tmp_path: Path, fw: Path, listed: Path, *extra: object) -> tuple[int, dict, list[str]]:
    """A run's exit code and record, and the file each compile of the run named."""
    log = tmp_path / f"compiles-{len(list(tmp_path.glob('compiles-*')))}.log"
    os.environ["COMPILE_LOG"] = str(log)
    try:
        code, data, text = mutate(fw, listed, *extra)
    finally:
        del os.environ["COMPILE_LOG"]
    assert data, text
    return code, data, sorted(log.read_text(encoding="utf-8").split())


def judged(data: dict) -> list[tuple]:
    return [(m["name"], m["state"], m["line"], m["build_error"]) for m in data["mutations"]]


def test_a_kept_build_judges_each_mutation_as_a_clean_copy_does_and_builds_less(tmp_path):
    fw = split_firmware(tmp_path)
    listed = tmp_path / "mutations.json"
    listed.write_text(json.dumps({"mutations": MUTATIONS}), encoding="utf-8")
    code, clean, built = compiles(tmp_path, fw, listed, "--jobs", "2")
    assert code == 1 and clean["build"] == "clean"
    # The unmutated copy and each of 3 mutations build both objects. The mutation that does not
    # build stops at clamp.o, and `make -k` builds test_clamp.o all the same.
    assert built == ["clamp.c"] * 4 + ["test_clamp.c"] * 4
    code, kept, built = compiles(tmp_path, fw, listed, "--jobs", "2", "--keep-build")
    assert code == 1 and kept["build"] == "kept"
    assert judged(kept) == judged(clean)
    assert kept["counts"] == clean["counts"] == {"caught": 1, "survived": 1, "no build": 1}
    # test_clamp.c: the unmutated copy, and the clean copy of the 1 mutation that passed on the kept
    # build. clamp.c: those 2, the control (it touches clamp.c) and each of 3 mutations on the kept build.
    assert built == ["clamp.c"] * 6 + ["test_clamp.c"] * 2
    how = {m["state"]: m["judged"] for m in kept["mutations"]}
    assert how == {"caught": "kept build", "survived": "clean copy", "no build": "kept build"}
    assert {m["judged"] for m in clean["mutations"]} == {"clean copy"}
    # A list turns it on for its project, and the text output says how the copies were made.
    listed.write_text(json.dumps({"keep_build": True, "mutations": MUTATIONS[:1]}), encoding="utf-8")
    code, _, text = mutate(fw, listed, json_out=False)
    assert code == 0, text
    assert "mutate: each copy keeps the unmutated copy's build" in text
    listed = tmp_path / "mutate.py"
    listed.write_text(f"KEEP_BUILD = True\nMUTATIONS = {MUTATIONS[:1]!r}\n", encoding="utf-8")
    code, data, text = mutate(fw, listed)
    assert code == 0 and data["build"] == "kept", text
    listed.write_text(f"KEEP_BUILD = 'yes'\nMUTATIONS = {MUTATIONS[:1]!r}\n", encoding="utf-8")
    code, _, text = mutate(fw, listed, json_out=False)
    assert code == 1 and "KEEP_BUILD is not True or False" in text, text


def test_a_mutation_that_passes_on_a_kept_build_is_judged_on_a_clean_copy(tmp_path):
    """The Makefile does not say that clamp.o reads clamp.c: on the kept build a changed clamp.c
    builds nothing again, and the old object passes. Only a clean copy calls a mutation survived, and
    this one it catches."""
    fw = split_firmware(tmp_path)
    text = (fw / "Makefile").read_text(encoding="utf-8")
    assert "build/clamp.o: clamp.c clamp.h" in text
    (fw / "Makefile").write_text(
        text.replace("build/clamp.o: clamp.c clamp.h", "build/clamp.o: clamp.h"), "utf-8"
    )
    listed = tmp_path / "mutations.json"
    listed.write_text(json.dumps({"mutations": MUTATIONS[:1]}), encoding="utf-8")
    code, data, built = compiles(tmp_path, fw, listed, "--keep-build")
    assert code == 0, data
    (caught,) = data["mutations"]
    assert (caught["state"], caught["judged"]) == ("caught", "clean copy")
    assert caught["line"] == "FAILED below: -1, not 0"
    # Each file: the unmutated copy and the clean copy. The control and the kept build built nothing.
    assert built == ["clamp.c"] * 2 + ["test_clamp.c"] * 2


def test_a_header_whose_reader_the_makefile_does_not_name_is_judged_on_a_clean_copy(tmp_path):
    """The Makefile does not say that test_clamp.o reads clamp.h. clamp.c and test_clamp.c include
    the header, so its mutation takes no kept build at all: the clean copy catches it."""
    fw = split_firmware(tmp_path, header="")
    (fw / "clamp.h").write_text("#define TOP 10\nint clamp(int v, int lo, int hi);\n", encoding="utf-8")
    test = (fw / "test_clamp.c").read_text(encoding="utf-8")
    (fw / "test_clamp.c").write_text(test.replace("clamp(11, 0, 10)", "clamp(11, 0, TOP)"), encoding="utf-8")
    listed = tmp_path / "mutations.json"
    mutation = {"name": "a lower top", "file": "clamp.h", "old": "TOP 10", "new": "TOP 9"}
    listed.write_text(json.dumps({"mutations": [mutation]}), encoding="utf-8")
    code, data, built = compiles(tmp_path, fw, listed, "--keep-build")
    assert code == 0, data
    (caught,) = data["mutations"]
    assert (caught["state"], caught["judged"]) == ("caught", "clean copy")
    assert caught["line"] == "FAILED above: 9, not 10"
    # clamp.c: the unmutated copy, the control, the clean copy. test_clamp.c: the unmutated copy and
    # the clean copy.
    assert built == ["clamp.c"] * 3 + ["test_clamp.c"] * 2


SLOTS_MAKEFILE = """.RECIPEPREFIX = >
test: build/test
> ./build/test
build/test: build/lib.o build/test.o
> cc -o $@ build/lib.o build/test.o
build/lib.o: lib.c config.h
> mkdir -p build
> cc -Wall -Werror -c -o $@ lib.c
build/test.o: test.c
> mkdir -p build
> cc -Wall -Werror -c -o $@ test.c
"""
SLOTS_TEST = """#include <stdio.h>
#include "config.h"
int slots(void);
int main(void)
{
    if (slots() != SLOTS) {
        printf("FAIL slots %d, header says %d\\n", slots(), SLOTS);
        return 1;
    }
    return 0;
}
"""


def test_a_header_another_file_includes_is_judged_on_a_clean_copy_alone(tmp_path):
    """config.h is read by lib.c and by test.c, and the Makefile names it for lib.o alone. On the
    kept build a changed header builds lib.o again and leaves the old test.o: the 2 disagree, the
    test fails, and the mutation looks caught. From a clean copy both read the new header and the
    mutation survives. The control cannot see it: a touched header builds lib.o to the same code. So a
    file that another file includes is never judged on the kept build."""
    fw = tmp_path / "fw"
    fw.mkdir()
    (fw / "config.h").write_text("#define SLOTS 4\n", encoding="utf-8")
    (fw / "lib.c").write_text('#include "config.h"\nint slots(void) { return SLOTS; }\n', encoding="utf-8")
    (fw / "test.c").write_text(SLOTS_TEST, encoding="utf-8")
    (fw / "Makefile").write_text(SLOTS_MAKEFILE, encoding="utf-8")
    listed = tmp_path / "mutations.py"
    mutations = [
        ("five slots", "config.h", "SLOTS 4", "SLOTS 5"),
        ("six slots in the library", "lib.c", "return SLOTS;", "return SLOTS + 2;"),
    ]
    listed.write_text(f'TEST = "make -s test"\nMUTATIONS = {mutations!r}\n', encoding="utf-8")
    code, clean, text = mutate(fw, listed, "--jobs", "1")
    assert code == 1, text
    assert [(m["state"], m["judged"]) for m in clean["mutations"]] == [
        ("survived", "clean copy"),
        ("caught", "clean copy"),
    ]
    code, kept, text = mutate(fw, listed, "--jobs", "1", "--keep-build")
    assert code == 1 and kept["build"] == "kept", text
    assert judged(kept) == judged(clean)
    # lib.c is included by no file: its mutation keeps the fast path
    assert [(m["state"], m["judged"]) for m in kept["mutations"]] == [
        ("survived", "clean copy"),
        ("caught", "kept build"),
    ]
    code, _, text = mutate(fw, listed, "--jobs", "1", "--keep-build", json_out=False)
    assert code == 1, text
    assert "SURVIVED five slots:   [clean copy]" in text
    assert "caught   six slots in the library: FAIL slots 6, header says 4  [kept build]" in text
    assert "a file another file includes runs from a clean copy alone" in text
    assert "2 mutations, 1 caught, 1 survived" in text


def test_a_kept_build_that_fails_with_no_mutation_is_not_used(tmp_path):
    """`mkdir build` fails where build/ is there already: a copy that keeps the build fails for the
    Makefile's sake, and every mutation of clamp.c would be called caught. The control run, the kept
    build with each file a mutation changes touched and none changed, fails first."""
    fw = split_firmware(tmp_path, mkdir="mkdir")
    listed = tmp_path / "mutations.json"
    listed.write_text(json.dumps({"mutations": MUTATIONS}), encoding="utf-8")
    code, data, text = mutate(fw, listed, "--keep-build")
    assert code == 1, text
    assert data["build"] == "clean"
    assert data["build_note"].startswith("the kept build fails with no mutation")
    assert {m["name"]: (m["state"], m["judged"]) for m in data["mutations"]} == {
        "below not clamped": ("caught", "clean copy"),
        "above from hi on": ("survived", "clean copy"),
        "a name not declared": ("no build", "clean copy"),
    }
    code, _, text = mutate(fw, listed, "--keep-build", "--only", "below", json_out=False)
    assert code == 0, text
    assert "mutate: the kept build fails with no mutation" in text
    assert "every mutation runs from a clean copy" in text


@pytest.mark.skipif((os.cpu_count() or 1) < 2, reason="1 processor: no 2 mutations run at once")
def test_mutations_run_one_for_each_processor_unless_jobs_says(tmp_path):
    fw = firmware(tmp_path)
    stamps = tmp_path / "stamps"
    stamps.mkdir()
    # Each test run leaves the moments it started and ended, whatever make then says.
    test = f'S=$(date +%s.%N); sleep 0.6; echo "$S $(date +%s.%N)" > {stamps}/$$; make test'
    listed = tmp_path / "mutations.json"
    same = [{**MUTATIONS[0], "name": f"below {i}"} for i in range(2)]
    listed.write_text(json.dumps({"test": test, "mutations": same}), encoding="utf-8")

    def at_once(*extra: str) -> bool:
        for p in stamps.iterdir():
            p.unlink()
        code, data, text = mutate(fw, listed, *extra)
        assert code == 0 and data["counts"]["caught"] == 2, text
        spans = sorted(tuple(map(float, p.read_text().split())) for p in stamps.iterdir())
        assert len(spans) == 3  # the unmutated run, then 2 mutations
        return spans[2][0] < spans[1][1]

    assert at_once()
    assert not at_once("--jobs", "1")
