"""The documents name what exists (PROCESSES.md P5).

Each test holds a document to the code or the tree it describes: the commands, the skills, the tool
files, the fixture boards, the mistakes and processes a file cites, and the repository's own name. A
command added without its line in the README fails here, not in a reader's hands.
"""

from __future__ import annotations

import html
import json
import os
import re
import shutil
import struct
import subprocess
import sys
from pathlib import Path

import pytest
from conftest import router_absent

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools" / "ci"))
import changes  # noqa: E402
import scope  # noqa: E402

CLI = ROOT / "tools" / "workcenter"
SITE = ROOT / "site"


def site_module(name: str):
    """The site's generator `site/<name>.py`, imported for 1 test. The fixture below takes its modules
    and the folders it puts on `sys.path` out again: left there, `site/` stood first on the import path
    and a later test file's `import guide` got `site/guide.py`, not `tools/guide.py` (M296)."""
    import importlib

    sys.path.insert(0, str(SITE))
    return importlib.import_module(name)


def restore_imports(path: list[str], modules: set[str]) -> None:
    """`sys.path` as it was, and no module of the site's folder left in `sys.modules`."""
    sys.path[:] = path
    for name in set(sys.modules) - modules:
        origin = str(getattr(sys.modules[name], "__file__", "") or "")
        if origin.startswith(str(SITE)):
            del sys.modules[name]


@pytest.fixture(autouse=True)
def _site_leaves_no_trace():
    """No test of this file changes what another test file imports."""
    path, modules = list(sys.path), set(sys.modules)
    yield
    restore_imports(path, modules)


def test_a_site_generator_changes_nothing_a_later_import_of_guide_gets():
    """After a site generator is imported and the test's imports restored, an `import guide` with tools/
    on the path finds tools/guide.py: the site's folder is gone from `sys.path`. Without the restore it
    finds site/guide.py, which has no `trouble` (tests/test_legend.py's 6 failures, 2026-11-19).

    The test asks the path search itself (`PathFinder`), not `importlib.util.find_spec`, which answers
    from `sys.modules` first: an earlier test of the same process that imported tools/guide.py made the
    first assertion fail on GitHub (pull request 124's fast job, M300). So it holds in any order, with or
    without `guide` already imported."""
    from importlib.machinery import PathFinder

    def found() -> str:
        return PathFinder.find_spec("guide", sys.path).origin

    path, modules = list(sys.path), set(sys.modules)
    sys.path.insert(0, str(ROOT / "tools"))
    site_module("blog")
    assert found() == str(SITE / "guide.py")  # the trap, as it was
    restore_imports([str(ROOT / "tools"), *path], modules)
    assert str(SITE) not in sys.path
    assert found() == str(ROOT / "tools" / "guide.py")
    assert "blog" not in sys.modules
    restore_imports(path, modules)


README = (ROOT / "README.md").read_text(encoding="utf-8")
CONTRACT = (ROOT / "WORKCENTER.md").read_text(encoding="utf-8")
MISTAKES = (ROOT / "ee-agent-kit" / "MISTAKES.md").read_text(encoding="utf-8")
PROCESSES = (ROOT / "ee-agent-kit" / "PROCESSES.md").read_text(encoding="utf-8")
# The files that cite a mistake as (M12) or a process as P12: the code a reader meets first, and the
# documents a project reads. kicadgen and the 3D tools use M2 and M3 for screws.
CITING = (
    "tools/workcenter",
    "tools/simcorners.py",
    "tools/freqplan.py",
    "tools/guide.py",
    "tools/doctools.py",
    "WORKCENTER.md",
    "ee-agent-kit/AGENTS.md",
    "ee-agent-kit/docs/CONFIGURATION.md",
    *(str(p.relative_to(ROOT)) for p in sorted((ROOT / ".claude" / "skills").glob("*/SKILL.md"))),
)


def commands() -> list[str]:
    """The CLI's subcommands, from its own help."""
    proc = subprocess.run([sys.executable, str(CLI), "--help"], capture_output=True, text=True, check=True)
    return re.search(r"\{([a-z,]+)\}", proc.stdout).group(1).split(",")


def test_every_command_is_in_the_readme_and_in_the_contract():
    found = commands()
    assert len(found) >= 24 and "next" in found and "gates" in found
    assert [c for c in found if f"`{c}`" not in README] == []
    assert f"<summary>The {len(found)} commands</summary>" in README
    assert [c for c in found if not re.search(rf"workcenter {c}\b", CONTRACT)] == []


def help_of(*words: str) -> str:
    proc = subprocess.run(
        [sys.executable, str(CLI), *words, "--help"], capture_output=True, text=True, check=True
    )
    return proc.stdout


def flags_of(command: str) -> set[str]:
    """A command's flags, from its own help and the help of each command under it (`inspect map`)."""
    text = help_of(command)
    under = re.search(r"\{([a-z_,]+)\}", text.split("\n\n")[0])
    for word in under.group(1).split(",") if under else []:
        text += help_of(command, word)
    return set(re.findall(r"(?<![\w-])--[a-z][a-z0-9-]*", text))


def written_commands(text: str) -> list[tuple[str, set[str]]]:
    """Each `workcenter <command> ...` a document writes as code, with the flags it gives the command:
    the lines of a fenced block, and each inline span, which may wrap onto the next line."""
    fences = re.findall(r"^```.*?^```", text, re.S | re.M)
    spans = [line for block in fences for line in block.splitlines()]
    spans += re.findall(r"`([^`]+)`", re.sub(r"^```.*?^```", "", text, flags=re.S | re.M))
    found = []
    for span in spans:
        for part in re.split(r"\bworkcenter (?=[a-z])", " ".join(span.split()))[1:]:
            part = re.split(r" (?:&&|\|\||\||;|>|2>|>>) ", part)[0]
            names = part.split()[0]
            found += [
                (name, set(re.findall(r"(?<![\w-])--[a-z][a-z0-9-]*", part))) for name in names.split("|")
            ]
    return found


def test_a_command_written_ends_where_the_shell_line_goes_on():
    """The `now` skill chains `workcenter now` with `>` and `&& gh issue edit N --body-file ...`: the
    flags after a shell operator are gh's, not the `workcenter` command's."""
    span = (
        "`mkdir -p build && workcenter now . --item 7 > build/now.md"
        " && gh issue edit N --body-file build/now.md`"
    )
    assert written_commands(span) == [("now", {"--item"})]
    assert written_commands("`workcenter gates|sim <project> --json`") == [
        ("gates", {"--json"}),
        ("sim", {"--json"}),
    ]


def as_document(path: Path) -> str:
    """A file's text as these tests read a document (tools/ci/scope.py `document_text`, the reader the
    scope of a change uses too)."""
    return scope.document_text(path.name, path.read_text(encoding="utf-8"))


def test_every_flag_a_document_gives_a_command_is_a_flag_of_that_command():
    """A reader copies a command as it is written. A flag the command does not take ends in a usage
    error with exit code 2, which is also the code of a skipped run."""
    flags = {c: flags_of(c) for c in commands()}
    assert "--bundle" in flags["sim"] and "--box" in flags["inspect"] and "--from" in flags["version"]
    documents = [
        ROOT / "README.md",
        ROOT / "WORKCENTER.md",
        ROOT / "AGENTS.md",
        ROOT / "ee-agent-kit" / "AGENTS.md",
        ROOT / "ee-agent-kit" / "PROCESSES.md",
        ROOT / "ee-agent-kit" / "ROUTING.md",
        ROOT / "ee-agent-kit" / "docs" / "CONFIGURATION.md",
        *sorted((ROOT / ".claude" / "skills").glob("*/SKILL.md")),
        *sorted((ROOT / "templates").rglob("*.md")),
        SITE / "index.html",
        SITE / "media" / "README.md",
        SITE / "media" / "hero.html",
    ]
    assert "`workcenter design design.py --route`" in as_document(SITE / "index.html")
    wrong, checked = [], 0
    for doc in documents:
        for name, given in written_commands(as_document(doc)):
            if name in flags:
                checked += 1
                wrong += [
                    f"{doc.relative_to(ROOT)}: workcenter {name} {f}" for f in sorted(given - flags[name])
                ]
    assert checked > 150, "the documents' commands are no longer found: the pattern is off"
    assert wrong == []


@pytest.mark.engine
def test_json_is_read_on_either_side_of_the_command():
    """The skills write `workcenter gates <project> --json`. argparse alone reads a flag of the whole
    program only before the command, and answers the other order with a usage error. `doctor` asks
    each engine its version: it starts them."""
    for command in commands():
        assert "--json" in help_of(command), command
    runs = [
        subprocess.run([sys.executable, str(CLI), *argv], capture_output=True, text=True, check=False)
        for argv in (["--json", "doctor"], ["doctor", "--json"], ["doctor"])
    ]
    before, after, plain = runs
    assert after.returncode == before.returncode == plain.returncode
    assert after.stdout == before.stdout and after.stdout.lstrip().startswith("{")
    assert not plain.stdout.lstrip().startswith("{")


def test_every_skill_is_in_the_readme_and_in_the_contract():
    skills = sorted(p.name for p in (ROOT / ".claude" / "skills").iterdir() if (p / "SKILL.md").is_file())
    assert len(skills) >= 9
    assert [s for s in skills if f"`{s}`" not in README] == []
    assert [s for s in skills if f"| `{s}` |" not in CONTRACT] == []


def test_every_tool_file_is_in_the_readme():
    tools = sorted(p.name for p in (ROOT / "tools").iterdir() if p.is_file())
    assert "workcenter" in tools and "simcorners.py" in tools
    assert [t for t in tools if f"tools/{t}`" not in README] == []


def test_every_fixture_board_has_its_row():
    rows = (ROOT / "tests" / "boards" / "README.md").read_text(encoding="utf-8")
    boards = sorted(p.name for p in (ROOT / "tests" / "boards").iterdir() if p.is_dir())
    assert "pass-rc-divider" in boards and "fail-freq-overlap" in boards
    assert [b for b in boards if f"| `{b}` |" not in rows] == []


def test_every_mistake_and_process_a_file_cites_exists():
    mistakes = {int(n) for n in re.findall(r"^## M(\d+) ", MISTAKES, re.M)}
    processes = {int(n) for n in re.findall(r"^## P(\d+) ", PROCESSES, re.M)}
    assert max(mistakes) >= 115 and max(processes) >= 31
    for rel in CITING:
        text = (ROOT / rel).read_text(encoding="utf-8")
        # a mistake is cited in parentheses, alone or in a list: (M94), (M42, M47)
        groups = re.findall(r"\(((?:M\d{1,3}(?:, )?)+)\)", text)
        cited = {int(n) for group in groups for n in re.findall(r"\d+", group)}
        assert sorted(cited - mistakes) == [], f"{rel} cites a mistake that MISTAKES.md does not hold"
        # a process is cited after the file's name or in parentheses: `PROCESSES.md` P27, (P23)
        cited = {int(n) for n in re.findall(r"(?:PROCESSES\.md`?,? |\()P(\d{1,2})\b", text)}
        assert sorted(cited - processes) == [], f"{rel} cites a process that PROCESSES.md does not hold"


def test_a_count_of_tests_in_the_status_file_is_what_pytest_collects():
    """STATUS.md gives a test file's count beside its name: `tests/test_gates.py` (26 tests). 2 of the
    18 counts were stale on 2026-11-12: 21 for 25, 11 for 13. The count is what pytest collects."""
    status = (ROOT / "ee-agent-kit" / "STATUS.md").read_text(encoding="utf-8")
    stated = {name: int(count) for name, count in re.findall(r"`tests/(test_\w+\.py)` \((\d+)\b", status)}
    assert len(stated) >= 15
    # The collection imports the test files, and some ask whether pcbnew imports: the run keeps its own
    # log of engine starts (tools/ci/engine_marker.py), since collecting is no start of this test's.
    proc = subprocess.run(
        [sys.executable, "-m", "pytest", "--collect-only", "-q", "-p", "no:cacheprovider", "tests"],
        cwd=ROOT,
        capture_output=True,
        text=True,
        check=False,
        env={k: v for k, v in os.environ.items() if k != "WORKCENTER_ENGINE_LOG"},
    )
    collected: dict[str, int] = {}
    for line in proc.stdout.splitlines():
        if line.startswith("tests/") and "::" in line:
            name = line.split("::")[0].removeprefix("tests/")
            collected[name] = collected.get(name, 0) + 1
    assert collected, proc.stdout + proc.stderr
    wrong = {name: (count, collected.get(name)) for name, count in stated.items()}
    assert {name: pair for name, pair in wrong.items() if pair[0] != pair[1]} == {}
    # The same row of counts names the last mistake and the last process: it read M145 while the log
    # held M157.
    last = {
        letter: max(int(n) for n in re.findall(rf"^## {letter}(\d+) ", text, re.M))
        for letter, text in (("M", MISTAKES), ("P", PROCESSES))
    }
    assert f"`MISTAKES.md` M1 to M{last['M']}, `PROCESSES.md` P1 to P{last['P']};" in status


def test_no_test_file_reads_the_clock_when_it_is_loaded():
    """tests/test_doctools.py kept `TODAY = datetime.date.today()` from its load, and a CI run that
    crossed midnight failed on a report the command wrote the next day (2026-11-18). A test that needs
    the day pins it for the command with SOURCE_DATE_EPOCH, or reads what the command wrote."""
    sys.path.insert(0, str(ROOT / "tools"))
    import clock

    found = [
        f"{path.relative_to(ROOT)}:{line}"
        for path in sorted((ROOT / "tests").rglob("*.py"))
        for line in clock.clock_calls(path.read_text(encoding="utf-8"), at_load=True)
    ]
    assert found == []


def test_a_pointer_to_a_roadmap_item_gives_its_number_and_its_title():
    """The queue is renumbered when an item ships. STATUS.md pointed at `ROADMAP item 2` for the
    autoroute work after that item had become item 4 (M160). A pointer carries the item's title, and
    the pair is a heading of the roadmap. ENGINES.md kept 2 bare `ROADMAP item 1` for that work through
    3 renumberings, until the chip item shipped on 2026-11-12: it is read here too. A changelog line
    stands in CHANGELOG.md or in a change file of `ee-agent-kit/changes/` (M279): both are read."""
    roadmap = (ROOT / "ee-agent-kit" / "ROADMAP.md").read_text(encoding="utf-8")
    items = dict(re.findall(r"^### (\d+)\. (.+)$", roadmap, re.M))
    assert len(items) >= 4
    pointers = []
    documents = ("README.md", "WORKCENTER.md", "ee-agent-kit/STATUS.md")
    texts = [(rel, (ROOT / rel).read_text(encoding="utf-8")) for rel in documents]
    texts += changes.unreleased_texts(ROOT)
    for rel in ("ee-agent-kit/docs/USE-CASES.md", "ee-agent-kit/docs/ENGINES.md"):
        texts.append((rel, (ROOT / rel).read_text(encoding="utf-8")))
    assert "ee-agent-kit/CHANGELOG.md" in dict(texts)
    for rel, text in texts:
        pointers += [(rel, n, title) for n, title in re.findall(r'ROADMAP item (\d+)(?:, "([^"]+)")?', text)]
    assert len(pointers) >= 4
    assert [p for p in pointers if items.get(p[1]) != p[2]] == []


def test_no_file_names_the_repository_by_its_old_name():
    """The repository was `workspace-ee-test`. The mistakes log keeps the name where an entry tells
    what happened then; no command, script or document that is read today does."""
    tracked = subprocess.run(
        ["git", "-C", str(ROOT), "ls-files"], capture_output=True, text=True, check=True
    ).stdout.split()
    holders = []
    for rel in tracked:
        if rel.startswith("third_party/") or rel == "ee-agent-kit/MISTAKES.md" or rel == "tests/test_docs.py":
            continue
        path = ROOT / rel
        if path.is_file() and b"workspace-ee-test" in path.read_bytes():
            holders.append(rel)
    assert holders == []


def test_no_file_read_today_links_the_repository_at_its_old_home():
    """The repository moved from `ThyFriendlyFox/via` to `reagent-systems/via` on 2026-11-24. A link,
    a clone, the reusable workflow's address and the image's name point to the new home. History keeps
    the old one where an entry tells what happened then: the changelog's released sections, the
    devlog, the mistakes log, the landed change notes and the roadmap's status lines. The owner's own
    project board and other repositories stay under the owner's name, and this test names the old
    home to look for it."""
    old = re.compile(
        rb"github\.com/ThyFriendlyFox/via(?![\w-])|ThyFriendlyFox/via/\.github|default: ThyFriendlyFox/via"
    )
    history = {
        "ee-agent-kit/CHANGELOG.md",
        "ee-agent-kit/DEVLOG.md",
        "ee-agent-kit/MISTAKES.md",
        "tests/test_docs.py",
    }
    tracked = subprocess.run(
        ["git", "-C", str(ROOT), "ls-files"], capture_output=True, text=True, check=True
    ).stdout.split()
    holders = []
    for rel in tracked:
        if rel.startswith(("third_party/", "ee-agent-kit/changes/")) or rel in history:
            continue
        path = ROOT / rel
        if path.is_file() and old.search(path.read_bytes()):
            holders.append(rel)
    assert holders == []
    assert "https://github.com/reagent-systems/via" in (SITE / "frame.py").read_text(encoding="utf-8")


def test_the_root_instruction_files_are_one_text():
    assert (ROOT / "AGENTS.md").read_bytes() == (ROOT / "CLAUDE.md").read_bytes()
    text = (ROOT / "AGENTS.md").read_text(encoding="utf-8")
    for named in re.findall(r"`((?:ee-agent-kit/)?[A-Z]+\.md|ee-agent-kit/[A-Z]+\.md)`", text):
        assert (ROOT / named).is_file(), named


# Each `$ workcenter ...` line of a document with the lines printed under it. tools/ci/scope.py holds
# the reader: a change inside a shown run needs these tests, and so the full gate.
runs_in = scope.runs_in


def chip_engines_absent() -> list[str]:
    """Each chip engine, and the process kit, that this machine lacks: a chip's run needs them all."""
    sys.path.insert(0, str(ROOT / "tests"))
    from test_chips import EVERY, absent

    return absent(EVERY)


def masked(line: str) -> str:
    """A printed line without what differs between 2 runs of 1 command: the seconds, and the folder
    the checkout is in."""
    line = re.sub(r"\[\d+\.\d+s\]", "[s]", line)
    return re.sub(r"(report )\S*?((?:tests/boards|tests/chips|examples)/)", r"\1\2", line)


@pytest.mark.engine
@pytest.mark.skipif(
    shutil.which("kicad-cli") is None or shutil.which("ngspice") is None,
    reason="kicad-cli and ngspice run the gates the documents show",
)
def test_every_run_a_document_shows_is_what_the_command_prints(tmp_path):
    """The README, the site and its example pages show runs on fixture boards, on the example projects
    and on the fixture processor. A gate's summary changes when the gate does: 46 corner runs were 18.
    A run typed once and not run again goes stale. The chip's run is made where the chip engines are
    installed: they install on request, and it takes 4 minutes."""
    documents = {
        "README.md": README,
        "site/index.html": as_document(SITE / "index.html"),
        **{str(p.relative_to(ROOT)): as_document(p) for p in example_pages() if runs_in(as_document(p))},
    }
    shown = {
        (name, argv): lines for name, text in documents.items() for argv, lines in runs_in(text) if lines
    }
    assert len(shown) == 8 and {name for name, _ in shown} == set(documents)
    assert [argv for _, argv in shown if argv[0] == "chip"] == [
        ("chip", "gates", "tests/chips/pass-acc8", "--strict")
    ]
    if chip_engines_absent():
        shown = {key: lines for key, lines in shown.items() if key[1][0] != "chip"}
    kept = ("tests/boards/", "tests/chips/", "examples/")
    boards = {arg for _, argv in shown for arg in argv if arg.startswith(kept)}
    # A board in the repository reads the library beside it (`tests/boards/library`: its facts tell the
    # SIM gate which parts carry a thermal figure); the copy keeps it, as a run in the repository has it.
    libraries = {str(Path(board).parent / "library") for board in boards}
    for folder in sorted(boards | {lib for lib in libraries if (ROOT / lib).is_dir()}):
        shutil.copytree(
            ROOT / folder,
            tmp_path / folder,
            ignore=shutil.ignore_patterns("build", "__pycache__"),
            dirs_exist_ok=True,
        )
    printed: dict[tuple[str, ...], list[str]] = {}
    for _, argv in shown:
        if argv not in printed:
            if argv[0] == "next":
                # `next` reads the last gates report. The page shows it after a run of the gates; before
                # one, its first line is "Run the gates."
                subprocess.run(
                    [sys.executable, str(CLI), "gates", *argv[1:]],
                    cwd=tmp_path,
                    capture_output=True,
                    check=False,
                )
            proc = subprocess.run(
                [sys.executable, str(CLI), *argv], cwd=tmp_path, capture_output=True, text=True, check=False
            )
            printed[argv] = [masked(line.rstrip()) for line in proc.stdout.splitlines() if line.strip()]
    for (name, argv), lines in shown.items():
        assert [masked(line) for line in lines] == printed[argv], f"{name}: workcenter {' '.join(argv)}"


def test_the_words_beside_a_shown_gates_run_name_its_verdict():
    """A run shown again after the gates change can end with another verdict, and the words beside it
    stay. A heading of Rosetta's timeline read "GREEN with 5 warnings" over a run that ends RED (M442).
    A verdict named in a TIMELINE.md heading is the one its run ends with, and the home page's caption
    under the example's run names that run's verdict. A gate the heading names, and the gate the caption
    names in brackets, is the one that failed. Each capacitance in the words is in the run."""
    verdict = re.compile(r"\b(GREEN|RED|SKIPPED)\b")
    gate = r"ERC|DRC|SIM|EXPORT"

    def failed(run: str) -> set[str]:
        return {name.upper() for name in re.findall(r'^(?:<span class="out">)?FAIL +(\w+)', run, re.M)}

    def farads(text: str) -> set[str]:
        return set(re.findall(r"([\d.]+) [uµ]F\b", text))

    judged = 0
    for path in sorted((ROOT / "examples").glob("*/v*/TIMELINE.md")):
        for entry in re.split(r"^## ", path.read_text(encoding="utf-8"), flags=re.M)[1:]:
            run = re.search(r"^\$ workcenter gates .*?^(GREEN|RED|SKIPPED)\b", entry, re.S | re.M)
            if run:
                heading = entry.partition("\n")[0]
                where = f"{path.relative_to(ROOT)}: {heading}"
                assert set(verdict.findall(heading)) <= {run.group(1)}, where
                assert set(re.findall(rf"\b({gate})\b", heading)) <= failed(run.group()), where
                assert farads(entry[: run.start()]) <= farads(run.group()), where
                judged += 1
    assert judged >= 1
    page = (SITE / "index.html").read_text(encoding="utf-8")
    run, caption = re.search(
        r'<pre data-run="example">(.*?)</pre>.*?<figcaption>(.*?)</figcaption>', page, re.S
    ).groups()
    ends = verdict.search(run.partition('<span class="verdict">')[2]).group(1)
    assert set(verdict.findall(caption)) == {ends}, caption
    assert set(re.findall(rf"\(({gate})\)", caption)) == failed(run), caption
    assert farads(caption) <= farads(run), caption


# Each command of the README's quick start, in its order: the exit code it ends with, and the start
# of a line it prints ("^" for its first line). From runs of 2026-11-11 on fresh copies.
QUICK_START = {
    "workcenter doctor": (0, "^workcenter ee: "),
    "workcenter gates tests/boards/pass-first-design": (0, "GREEN: divider  report "),
    "workcenter gates tests/boards/fail-drc-clearance": (1, "RED: rc_divider  report "),
    "workcenter next tests/boards/fail-drc-clearance": (
        1,
        "^NEXT       Move the track or the pad apart; check the net class clearance.",
    ),
    "workcenter sim tests/boards/fail-sim-corner": (
        1,
        "^FAIL   sim        2 decks, 32 corner runs, 2 failures, 1 warnings",
    ),
    "workcenter sim tests/boards/fail-freq-overlap": (1, "       - frequency plan: load's harmonic 3 "),
    "workcenter new ~/divider": (0, "new: 7 files written, 0 kept. Next: edit "),
    "workcenter next ~/divider": (1, "^NEXT       Generate the KiCad project from its design file."),
    "workcenter design ~/divider/design.py --route": (0, "  routed: "),
    # The template names no part number: EXPORT's parts list does not judge its 3 lines, 1 warning. The
    # strict run is GREEN with the part numbers and their makers' readings, which need a parts file and
    # the network: tests/test_designfile.py holds that run with the fixtures' rows.
    "workcenter gates ~/divider": (0, "GREEN with 1 warning (nothing to run for: sim): divider  report "),
}


@pytest.mark.engine
@pytest.mark.skipif(
    shutil.which("kicad-cli") is None
    or shutil.which("ngspice") is None
    or bool(router_absent())
    or not Path("/opt/workcenters/ee/freerouting/freerouting.jar").is_file(),
    reason="kicad-cli, ngspice and FreeRouting run the commands of the quick start",
)
def test_the_quick_start_runs_as_written_and_ends_as_its_comments_say(tmp_path):
    """No test held the quick start: with a fixture's name misspelt in it every test here passed (a
    review of 2026-11-11). Each line of its 2 blocks runs as written and in its order. `workcenter`
    is this tree's CLI, the fixtures and the templates are copies, and `~` is a folder of the test."""
    lines = scope.quick_start(README)
    written = {line.partition("#")[0].strip(): line.partition("#")[2] for line in lines if line.strip()}
    assert list(written) == ["sudo ./install.sh", *QUICK_START]
    for command, (code, _) in QUICK_START.items():
        assert ("GREEN" in written[command]) <= (code == 0), command
        assert ("red" in written[command]) <= (code == 1), command
    work = tmp_path / "checkout"
    words = [word for command in QUICK_START for word in command.split()]
    # With the fixtures' library, as a checkout has it: the gates read each part's facts there.
    for board in {word.split("/")[-1] for word in words if "/boards/" in word} | {"library"}:
        shutil.copytree(
            ROOT / "tests" / "boards" / board,
            work / "tests" / "boards" / board,
            ignore=shutil.ignore_patterns("build", "__pycache__"),
        )
    shutil.copytree(ROOT / "templates", work / "templates")
    shim = tmp_path / "bin" / "workcenter"
    shim.parent.mkdir()
    shim.write_text(f'#!/bin/sh\nexec "{sys.executable}" "{CLI}" "$@"\n', encoding="utf-8")
    shim.chmod(0o755)
    home = tmp_path / "home"
    home.mkdir()
    env = {**os.environ, "PATH": f"{shim.parent}{os.pathsep}{os.environ['PATH']}", "HOME": str(home)}
    for command, (code, said) in QUICK_START.items():
        ran = subprocess.run(
            ["bash", "-c", command], cwd=work, env=env, capture_output=True, text=True, check=False
        )
        printed = ran.stdout.splitlines()
        assert ran.returncode == code, f"{command}: {ran.stdout}{ran.stderr}"
        if said.startswith("^"):
            assert printed[0].startswith(said[1:]), (command, printed[0])
        elif said:
            assert any(line.startswith(said) for line in printed), (command, printed)


def links_of(page: Path) -> list[str]:
    """Each address a page names: its links, its pictures and its scripts, and what a `url()` in its
    markup loads."""
    text = page.read_text(encoding="utf-8")
    return re.findall(r'(?:href|src)="([^"]+)"', text) + re.findall(r"url\(([^)\s]+)\)", text)


def example_pages() -> list[Path]:
    """The pages site/examples.py writes: the list of examples, and 1 page for each."""
    return [SITE / "examples.html", *sorted((SITE / "examples").glob("*.html"))]


def blog_pages() -> list[Path]:
    """The pages site/blog.py writes: the list of posts, and 1 page for each."""
    return [SITE / "blog.html", *sorted((SITE / "blog").glob("*.html"))]


def guide_pages() -> list[Path]:
    """The pages site/guide.py writes: the guide, and its install pages at /guide/<platform>."""
    return [SITE / "guide.html", *sorted((SITE / "guide").glob("*.html"))]


# The 1 address a page names that the host answers and no file of the repository holds: Vercel's Web
# Analytics script, served by the owner's Vercel project (pull request 62) on each deployment. Neither
# the tree nor the build holds the file; another static host answers it with a 404, and the page works
# without it.
HOSTED = "/_vercel/insights/script.js"
SERVED_BY_HOST = {HOSTED}


def beside_page(page: Path, link: str) -> bool:
    """Whether a link read from the page's own folder names a file: `agents.svg#cursor` is
    agents.svg, `site.css?v=1` is site.css, and a folder is its index.html. A path the host serves
    (`SERVED_BY_HOST`) names a file too."""
    if link in SERVED_BY_HOST:
        return True
    target = page.parent / link.split("#")[0].split("?")[0]
    return target.is_file() or (target / "index.html").is_file()


def test_every_page_a_reader_opens_loads_the_hosts_analytics_script_once():
    """The owner turned Vercel's Web Analytics on (pull request 62): each page a reader opens loads
    the host's script, 1 time, and queues its events until the script is there. The pages that
    `site/examples.py`, `site/blog.py`, `site/forms.py`, `site/guide.py` and `site/made.py` write get
    these lines from `site/frame.py`. A line edited into a written page by hand is gone at the next
    run of its generator, so the frame holds them."""
    queue = "window.va = window.va || function () { (window.vaq = window.vaq || []).push(arguments); };"
    pages = (
        SITE / "index.html",
        SITE / "404.html",
        SITE / "feedback.html",
        *guide_pages(),
        SITE / "made.html",
        *sorted((SITE / "made").glob("*.html")),
        *example_pages(),
        *blog_pages(),
    )
    assert len(pages) >= 15
    for page in pages:
        text = page.read_text(encoding="utf-8")
        assert links_of(page).count(HOSTED) == 1, page.name
        assert text.count(f'<script defer src="{HOSTED}"></script>') == 1, page.name
        assert text.count(queue) == 1, page.name
    tag = f'<script defer src="{HOSTED}"></script>'
    assert (SITE / "frame.py").read_text(encoding="utf-8").count(tag) == 1
    for generator in ("examples.py", "blog.py", "forms.py", "guide.py", "made.py"):
        assert "from frame import" in (SITE / generator).read_text(encoding="utf-8"), generator


def test_every_link_on_the_site_names_what_exists():
    """A link to the repository names a path on `main`: a path the tree does not hold is a 404 after
    the merge. A link into the page names an id, and a link beside the page names a file."""
    blob = "https://github.com/reagent-systems/via/blob/main/"
    missing, to_repo, into_page, beside = [], 0, 0, 0
    for page in (
        SITE / "index.html",
        SITE / "404.html",
        SITE / "og.html",
        SITE / "feedback.html",
        *guide_pages(),
        SITE / "made.html",
        *sorted((SITE / "made").glob("*.html")),
        *example_pages(),
        *blog_pages(),
    ):
        text = page.read_text(encoding="utf-8")
        for link in links_of(page):
            if link.startswith(blob):
                to_repo += 1
                found = (ROOT / link[len(blob) :]).is_file()
            elif link.startswith("#"):
                into_page += 1
                found = f'id="{link[1:]}"' in text
            elif re.match(r"https?://|\./$|%ORIGIN%|%MADE%|/api/|/b/|/$|/#", link):
                # Whole addresses, the gallery's API, its boards' pages (tested by the gallery's own
                # test) and its root.
                continue
            else:
                beside += 1
                found = beside_page(page, link)
            if not found:
                missing.append(f"{page.relative_to(SITE)}: {link}")
    assert to_repo >= 20 and into_page >= 8 and beside >= 70, "the site's links are no longer found"
    assert missing == []


def test_the_guide_is_what_site_guide_writes_and_names_what_exists():
    """The home page's left card leads to the guide, how to use Via step by step (the owner's ask,
    2026-11-19). `site/guide.py` writes it. Each `workcenter` command it shows is a command the tool
    has, and each path under the repository a command names is there: a reader copies them."""
    run = subprocess.run(
        [sys.executable, str(SITE / "guide.py"), "--check"], capture_output=True, text=True, check=False
    )
    assert run.returncode == 0, run.stderr
    assert 'href="guide.html"' in (SITE / "index.html").read_text(encoding="utf-8")
    text = (SITE / "guide.html").read_text(encoding="utf-8")
    lines = [html.unescape(line) for line in re.findall(r'<span class="prompt">\$ </span>([^<\n]*)', text)]
    assert len(lines) >= 9
    tools = "".join(
        p.read_text(encoding="utf-8")
        for p in (ROOT / "tools").iterdir()
        if p.is_file() and p.suffix in ("", ".py")
    )
    used = set()
    for line in lines:
        words = line.split()
        if words[0] != "workcenter":
            continue
        used.add(words[1])
        assert re.search(rf'add_parser\(\s*"{words[1]}"', tools), line
        for word in words[2:]:
            if word.startswith(("tests/", "examples/")):
                assert (ROOT / word).is_dir(), line
    assert used == {"doctor", "gates", "next", "new"}


def test_the_install_guides_are_what_site_guide_writes_from_the_installers():
    """The guide's install pages, /guide/macos and /guide/windows (the owner's ask, 2026-11-28).
    `site/guide.py` writes them from INSTALL.md, README.md, the 2 installers and
    toolchain/desktop.json. Each command a page shows is a line INSTALL.md gives a person or an agent,
    each flag of an installer is one it takes, each `workcenter` command is one the tool has, with its
    paths in the tree. Each page carries README.md's prompt for a coding agent and links INSTALL.md;
    the guide and the home page link both pages."""
    run = subprocess.run(
        [sys.executable, str(SITE / "guide.py"), "--check"], capture_output=True, text=True, check=False
    )
    assert run.returncode == 0, run.stderr
    pages = {page.stem: page.read_text(encoding="utf-8") for page in guide_pages()[1:]}
    assert set(pages) == {"macos", "windows"}
    for linking in (SITE / "guide.html", SITE / "index.html"):
        text = linking.read_text(encoding="utf-8")
        assert 'href="guide/macos.html"' in text and 'href="guide/windows.html"' in text, linking.name
    install = (ROOT / "INSTALL.md").read_text(encoding="utf-8")
    prompt = re.search(r"Paste this to it:\n\n```text\n(.*?)\n```", README, re.S).group(1)
    usage = (ROOT / "install-macos.sh").read_text(encoding="utf-8")
    macos_flags = set(
        re.search(r"Usage: \./install-macos\.sh ([^\"]+)", usage).group(1).strip("[]").split("] [")
    )
    ps1 = (ROOT / "install.ps1").read_text(encoding="utf-8")
    ps1_flags = {f"-{name}" for name in re.findall(r"\[switch\]\$(\w+)", ps1)}
    if "SupportsShouldProcess = $true" in ps1:
        ps1_flags.add("-WhatIf")
    tools = "".join(
        p.read_text(encoding="utf-8")
        for p in (ROOT / "tools").iterdir()
        if p.is_file() and p.suffix in ("", ".py")
    )
    for name, text in pages.items():
        assert f"<pre>{html.escape(prompt, quote=False)}</pre>" in text, name
        assert 'href="https://github.com/reagent-systems/via/blob/main/INSTALL.md"' in text, name
        lines = [
            html.unescape(line)
            for line in re.findall(r'<span class="prompt">(?:\$|PS&gt;) </span>([^<\n]*)', text)
        ]
        assert len(lines) >= 8, name
        for line in lines:
            assert line in install, f"{name}: {line} is not a line of INSTALL.md"
            words = line.replace(";", " ").split()
            if "install-macos.sh" in " ".join(words):
                assert set(w for w in words if w.startswith("--")) <= macos_flags, (name, line)
            if "install.ps1" in words:
                after = words[words.index("install.ps1") + 1 :]
                assert set(after) <= ps1_flags, (name, line)
            if words[0] == "workcenter":
                assert re.search(rf'add_parser\(\s*"{words[1]}"', tools), line
                for word in words[2:]:
                    if word.startswith(("tests/", "examples/")):
                        assert (ROOT / word).is_dir(), line
    assert "<code>-WhatIf</code>" in pages["windows"] and "-DryRun" in pages["windows"]
    assert "--dry-run" in pages["macos"] and "--dry-run" in macos_flags
    # The folders an installer writes, as the installer names them.
    assert "~/Library/Application Support/via" in pages["macos"]
    assert "%LOCALAPPDATA%\\Via" in pages["windows"]


def test_the_gallery_is_what_site_made_writes_and_lists_only_green_boards():
    """The boards made with Via are served at made.via.computer (the owner's ask, 2026-11-26; roadmap
    item 18), in Thingiverse's layout and the site's styling, at the owner's word. `site/made.py`
    writes it. It lists a board only when its gates say GREEN, and each card leads to that board's
    page on via.computer. Each order, filter and number a card carries is a fact of its board, which
    `site/made.js` orders and picks by. The host serves the page at the gallery's root, sends
    via.computer/made there, and the build names the gallery's address."""
    run = subprocess.run(
        [sys.executable, str(SITE / "made.py"), "--check"], capture_output=True, text=True, check=False
    )
    assert run.returncode == 0, run.stderr
    text = (SITE / "made.html").read_text(encoding="utf-8")
    led = re.findall(r'<h2><a href="/b/([a-z0-9-]+)">', text)
    # Every example whose gates report says GREEN is listed, and no other: none on 2026-12-26, when
    # each newest version is RED under today's checks, and the page names all 7 as not here yet.
    found = site_module("examples").examples()
    assert led == [ex.slug for ex in found if ex.verdict.startswith("GREEN")]
    later = re.search(r"<p>The first boards here are ours\.(.*?)</p>", text).group(1)
    assert len(found) == 7 and all(ex.name in later for ex in found if ex.slug not in led), later
    # Each card leads to the board's own page here, which made.py writes, and that page to its story.
    for slug in led:
        page = (SITE / "made" / f"{slug}.html").read_text(encoding="utf-8")
        assert f'href="https://via.computer/examples/{slug}"' in page, slug
        assert (SITE / "examples" / f"{slug}.html").is_file(), slug
    state = re.findall(r'<span class="thing-state" title="([^"]*)">v[\d.]+ · <b>(\w+)</b></span>', text)
    assert len(state) == len(led) and all(full.startswith("GREEN") and b == "GREEN" for full, b in state), (
        state
    )
    cards = re.findall(r'<article class="thing" ([^>]*)>', text)
    assert len(cards) == len(led)
    for attrs in cards:
        data = dict(re.findall(r'data-(\w+)="([^"]*)"', attrs))
        assert set(data) == {
            "id",
            "order",
            "text",
            "category",
            "parts",
            "layers",
            "area",
            "boards",
            "likes",
            "fresh",
        }
        assert int(data["parts"]) > 0 and int(data["layers"]) >= 2 and int(data["boards"]) >= 1, data
        assert data["category"] != "Other", data
        # A card's likes come from the API: the page writes none of its own.
        assert data["likes"] == "0" and data["id"].startswith("ex-"), data
    for key in ("likes", "fresh", "parts", "layers", "area"):
        assert f'data-sort="{key}"' in text, key
        # A gallery that lists no board has no card to carry the key.
        assert not cards or f'"{key}"' in json.dumps(re.findall(r"data-(\w+)=", " ".join(cards)))
    for word in ("Sign in", "Upload", "Remove ads", "Become a Supporter"):
        assert word not in text, f"the gallery draws {word}, which it does not have"
    # Log In is a profile icon in the bar (the owner's word, 2026-11-27), shown once the API says.
    assert (
        '<button class="made-login" type="button" data-login aria-label="Log in" title="Log in" hidden><svg'
        in text
    )
    # Log In offers Google, Microsoft and GitHub, in the owner's order, each shown once the API offers it.
    ways = re.findall(
        r'href="/api/auth\?do=login&amp;with=(\w+)" data-with="\1" hidden>.*?Log in with (\w+)</a>', text
    )
    assert ways == [("google", "Google"), ("microsoft", "Microsoft"), ("github", "GitHub")], ways
    # The owner took these lines off the site (2026-11-27): "This doesn't need to be on the website at all".
    for page in (SITE / "made.html", *sorted((SITE / "made").glob("*.html"))):
        said = page.read_text(encoding="utf-8")
        for gone in (
            "built or tested",
            "built it or tested",
            "built this board",
            "You order and pay",
            "after its next run",
        ):
            assert gone not in said, (page.name, gone)
    assert '<link rel="canonical" href="%MADE%/">' in text
    assert '<a class="made-brand" href="https://made.via.computer/"' in text
    assert '<p class="brand"><a href="https://via.computer/"' in text
    assert 'src="made.js"' in text and (SITE / "made.js").is_file()
    host = json.loads((SITE / "vercel.json").read_text(encoding="utf-8"))
    assert host["buildCommand"] == "sh build.sh dist https://via.computer https://made.via.computer"
    # Vercel serves a file before a rewrite of vercel.json, so `/` served index.html at the gallery's
    # address (2026-11-26): Routing Middleware on `/` serves the gallery there, and each board's page
    # at /b/<name>; vercel.json holds no rewrite.
    assert "rewrites" not in host
    middleware = (SITE / "middleware.js").read_text(encoding="utf-8")
    assert 'export const GALLERY = "made.via.computer";' in middleware
    assert 'export const config = { matcher: ["/", "/b/:path*", "/u/:path*"] };' in middleware
    if shutil.which("node") and (SITE / "node_modules" / "@vercel" / "functions").is_dir():
        # An example's page is served only while the gallery lists it.
        hush = "https://made.via.computer/made/hush" if "hush" in led else "next"
        script = (
            "const { default: mw } = await import(process.argv[1]);"
            "const asked = [['made.via.computer', '/'], ['via.computer', '/'], ['MADE.via.computer', '/'],"
            " ['made.via.computer', '/b/hush'], ['made.via.computer', '/b/0a1b2c3d4e5f'],"
            " ['made.via.computer', '/b/..%2Fx'], ['made.via.computer', '/b/Hush'],"
            " ['made.via.computer', '/u/github-123'], ['made.via.computer', '/u/google-1098_x-Y'],"
            " ['made.via.computer', '/u/bob'], ['made.via.computer', '/u/github-..%2Fx']];"
            "for (const [host, path] of asked) {"
            " const r = mw(new Request(`https://${host}${path}`, { headers: { host } }));"
            " console.log(host + path, r.headers.get('x-middleware-rewrite') ?? 'next'); }"
        )
        run = subprocess.run(
            ["node", "--input-type=module", "-e", script, (SITE / "middleware.js").as_uri()],
            capture_output=True,
            text=True,
            check=True,
        )
        assert run.stdout.split("\n")[:11] == [
            "made.via.computer/ https://made.via.computer/made",
            "via.computer/ next",
            "MADE.via.computer/ https://made.via.computer/made",
            f"made.via.computer/b/hush {hush}",
            "made.via.computer/b/0a1b2c3d4e5f https://made.via.computer/made/board",
            "made.via.computer/b/..%2Fx next",
            "made.via.computer/b/Hush next",
            "made.via.computer/u/github-123 https://made.via.computer/made/profile",
            "made.via.computer/u/google-1098_x-Y https://made.via.computer/made/profile",
            "made.via.computer/u/bob next",
            "made.via.computer/u/github-..%2Fx next",
        ], run.stdout
    assert {
        "source": "/made",
        "has": [{"type": "host", "value": "via.computer"}],
        "destination": "https://made.via.computer/",
        "permanent": False,
    } in host["redirects"]
    # made.via.computer is only the gallery (the owner's word, 2026-11-26): every other page path
    # there goes to via.computer. A file the gallery loads has a dot, and the root has no path.
    only = {
        "source": "/:path((?!_vercel/|api/|b/|u/)[^.]+)",
        "has": [{"type": "host", "value": "made.via.computer"}],
        "destination": "https://via.computer/:path*",
        "permanent": False,
    }
    assert only in host["redirects"]
    pattern = re.compile(r"(?!_vercel/|api/|b/|u/)[^.]+")
    for path in ("blog", "examples/hush", "guide", "made", "bob"):
        assert pattern.fullmatch(path), path
    for path in (
        "",
        "site.css",
        "examples/hush/card.png",
        "_vercel/insights/view",
        "fonts/inter-latin-wght-normal.woff2",
        "api/auth",
        "api/made",
        "b/hush",
        "u/github-123",
    ):
        assert not pattern.fullmatch(path), path
    # Every page of the gallery has the bar's 3 dialogs once (logging in, adding a board, "My
    # boards"), and the profile its own page, which made.js fills (the owner's word, 2026-11-27).
    for page in (SITE / "made.html", *sorted((SITE / "made").glob("*.html"))):
        said = page.read_text(encoding="utf-8")
        for dialog in ("made-login", "made-add", "made-mine"):
            assert said.count(f'id="{dialog}"') == 1, (page.name, dialog)
        assert "data-my-profile" in said, page.name
    profile = (SITE / "made" / "profile.html").read_text(encoding="utf-8")
    assert "data-profile hidden" in profile and "<template data-example-cards>" in profile
    assert 'id="made-profile-edit"' in profile and 'name="bio" maxlength="280"' in profile
    # What a page of the gallery loads from its own address has a dot; its other links are the API,
    # a board's page (/b/<name>), the site's root or another address.
    for page in (SITE / "made.html", *sorted((SITE / "made").glob("*.html"))):
        links = [link for link in links_of(page) if not re.match(r"https?://|%MADE%|#|/api/|/b/|/$|/#", link)]
        assert links and all("." in link.split("?")[0] for link in links), (page.name, links)
        for slug in re.findall(r'href="/b/([a-z0-9-]+)"', page.read_text(encoding="utf-8")):
            assert (SITE / "made" / f"{slug}.html").is_file(), (page.name, slug)


def test_each_board_has_a_page_with_an_order_menu_from_the_fabs_own_pages():
    """Each board has its own page, Thingiverse's page of a thing (the owner's word, 2026-11-26): its
    pictures, a like and a share button, its details, files and checks, and the Order menu. OSH Park
    takes the .kicad_pcb as it is from a link (docs.oshpark.com/tips+tricks/api/ and
    /design-tools/kicad/), so its button names the board file on GitHub, which must exist and hold
    every copper zone's fill (OSH Park does not fill zones). JLCPCB and PCBWay take a zip of the
    Gerbers on their own upload page, which the check workflow makes."""
    from urllib.parse import parse_qs, urlparse

    raw = "https://raw.githubusercontent.com/reagent-systems/via/main/"
    # Each example's page: not the 1 page of the boards people add, nor the 1 page of a profile.
    pages = sorted(p for p in (SITE / "made").glob("*.html") if p.name not in ("board.html", "profile.html"))
    # 1 page for each example the gallery lists, and none for an example whose gates say RED.
    green = {ex.slug for ex in site_module("examples").examples() if ex.verdict.startswith("GREEN")}
    assert {p.stem for p in pages} == green
    for page in pages:
        text = page.read_text(encoding="utf-8")
        slug = page.stem
        assert f'data-thing="ex-{slug}"' in text and f'<link rel="canonical" href="%MADE%/b/{slug}">' in text
        assert f'data-like="ex-{slug}"' in text and f'data-share="https://made.via.computer/b/{slug}"' in text
        for tab in ("details", "files", "checks"):
            assert f'id="tab-{tab}"' in text and f'id="panel-{tab}"' in text, (slug, tab)
        osh = [html.unescape(u) for u in re.findall(r'href="(https://oshpark\.com/import\?url=[^"]+)"', text)]
        assert osh, slug
        for link in osh:
            board = parse_qs(urlparse(link).query)["url"][0]
            assert board.startswith(raw) and board.endswith(".kicad_pcb"), board
            pcb = (ROOT / board[len(raw) :]).read_text(encoding="utf-8")
            for zone in re.split(r"\n\s*\(zone\b", pcb)[1:]:
                head = zone.split("(polygon", 1)[0]
                assert "(keepout" in head or "(filled_polygon" in zone, f"{board}: a copper zone with no fill"
        for fab, upload in (
            ("JLCPCB", "https://cart.jlcpcb.com/quote"),
            ("PCBWay", "https://www.pcbway.com/QuickOrderOnline.aspx"),
        ):
            assert f'href="{upload}" target="_blank" rel="noopener">Open {fab}' in text, (slug, fab)
        assert f'href="/api/made?do=file&amp;id=ex-{slug}&amp;kind=gerbers" data-gerbers hidden' in text, slug
        assert "Aisler" not in text, "no fab's button is drawn before its own pages are read"
        for link in re.findall(
            r'href="(https://raw\.githubusercontent\.com/reagent-systems/via/main/[^"]+)"', text
        ):
            assert (ROOT / link[len(raw) :]).is_file(), link
    added = (SITE / "made" / "board.html").read_text(encoding="utf-8")
    assert "data-added hidden" in added and "data-missing hidden" in added


def test_the_site_builds_for_an_address_and_without_one(tmp_path):
    """`site/build.sh` writes what a host serves. A page that names a file the script does not copy
    breaks only after the deploy, so each link of a built page is looked up in the built folder."""

    def build(*args: object) -> subprocess.CompletedProcess:
        command = ["sh", str(SITE / "build.sh"), *map(str, args)]
        return subprocess.run(command, capture_output=True, text=True, check=False)

    served = tmp_path / "served"
    assert build(served, "https://example.org/via/", "https://made.example.org/").returncode == 0
    page = (served / "index.html").read_text(encoding="utf-8")
    assert '<link rel="canonical" href="https://example.org/via/">' in page
    # The gallery is served at an address of its own, which the third argument names.
    gallery = (served / "made.html").read_text(encoding="utf-8")
    assert '<link rel="canonical" href="https://made.example.org/">' in gallery
    # X and Discord keep a link's picture by its address: the image is named with its checksum, and X
    # is given it and its words as well as the Open Graph tags.
    og = subprocess.run(["cksum"], input=(SITE / "og.png").read_bytes(), capture_output=True, check=True)
    image = f"https://example.org/via/og.png?v={og.stdout.split()[0].decode()}"
    assert f'<meta property="og:image" content="{image}">' in page
    assert f'<meta name="twitter:image" content="{image}">' in page
    assert '<meta name="twitter:card" content="summary_large_image">' in page
    alts = re.findall(r'<meta (?:property="og|name="twitter):image:alt" content="([^"]+)">', page)
    assert len(alts) == 2 and alts[0] == alts[1] and "Herald" in alts[0]
    assert '<base href="https://example.org/via/">' in (served / "404.html").read_text(encoding="utf-8")
    assert (served / "og.png").is_file() and (served / "fonts" / "LICENSE").is_file()
    pages = [
        "index.html",
        "404.html",
        "feedback.html",
        *(str(p.relative_to(SITE)) for p in guide_pages()),
        "made.html",
        *(str(p.relative_to(SITE)) for p in sorted((SITE / "made").glob("*.html"))),
        *(str(p.relative_to(SITE)) for p in (*example_pages(), *blog_pages())),
    ]
    # A post is served at /blog/<slug> with its share card, and the feed with whole addresses.
    post = next((SITE / "blog").glob("*.html")).stem
    built_post = (served / "blog" / f"{post}.html").read_text(encoding="utf-8")
    assert f'<link rel="canonical" href="https://example.org/via/blog/{post}">' in built_post
    assert f'<meta property="og:url" content="https://example.org/via/blog/{post}">' in built_post
    assert f"<link>https://example.org/via/blog/{post}</link>" in (served / "blog" / "feed.xml").read_text(
        encoding="utf-8"
    )
    assert (served / "blog" / "news.json").read_bytes() == (SITE / "blog" / "news.json").read_bytes()
    example = (served / "examples" / "rosetta.html").read_text(encoding="utf-8")
    assert '<link rel="canonical" href="https://example.org/via/examples/rosetta">' in example
    # A host may keep a stylesheet or a script for hours while it asks again for the page (M157): the
    # built page names each with its checksum, so a new page never runs with the last build's. An
    # example's page names them from its folder, as ../site.css.
    for built, names in (
        (page, ("site.css", "site.js", "effects.js")),
        (example, ("site.css", "example.js")),
    ):
        for name in names:
            named = re.findall(rf'"(?:\.\./)*{re.escape(name)}\?v=(\d+)"', built)
            cksum = subprocess.run(
                ["cksum"], input=(SITE / name).read_bytes(), capture_output=True, check=True
            )
            assert named == [cksum.stdout.split()[0].decode()], f"the built page names {name} with no version"
    looked_up = 0
    for name in pages:
        assert "%ORIGIN%" not in (served / name).read_text(encoding="utf-8")
        assert "%MADE%" not in (served / name).read_text(encoding="utf-8")
        for link in links_of(served / name):
            if not re.match(r"https?://|#|\./$|/api/|/b/|/$|/#", link):
                looked_up += 1
                assert beside_page(served / name, link), f"{name} names {link}, and build.sh does not copy it"
    assert looked_up >= 60
    # A part's label names the first page of its datasheet in the page's JSON, not in an attribute,
    # so each is looked up here, with the size the label reserves for it.
    parts = re.search(r'<script type="application/json" id="herald-parts">(.*?)</script>', page, re.S)
    sheets = {tuple(entry) for entry in re.findall(r'"dp":\["([^"]+)",(\d+),(\d+)\]', parts.group(1))}
    assert len(sheets) >= 5, "the labels no longer show their datasheets' first pages"
    for path, width, height in sheets:
        assert (served / path).is_file(), f"a label names {path}, and build.sh does not copy it"
        assert png_size(served / path) == (int(width), int(height)), path

    plain = tmp_path / "plain"
    assert build(plain).returncode == 0
    for name in pages:
        text = (plain / name).read_text(encoding="utf-8")
        for absent in ("%ORIGIN%", "%MADE%", "og:image", "og:url", 'rel="canonical"', "<base"):
            assert absent not in text, f"{name} keeps {absent} with no address to write into it"
    # A build for the site's address with no gallery address leaves out only the gallery's own line.
    alone = tmp_path / "alone"
    assert build(alone, "https://example.org").returncode == 0
    text = (alone / "made.html").read_text(encoding="utf-8")
    assert "%MADE%" not in text and 'rel="canonical"' not in text

    again = build(plain)
    assert again.returncode == 2 and "is not empty" in again.stderr
    for bad in ("ftp://example.org", "https://", "example.org", "https://example.org/a|b"):
        refused = build(tmp_path / "refused", bad)
        assert refused.returncode == 2 and bad in refused.stderr, bad
        assert not (tmp_path / "refused").exists(), bad
        refused = build(tmp_path / "refused", "https://example.org", bad)
        assert refused.returncode == 2 and "GALLERY" in refused.stderr and bad in refused.stderr, bad
        assert not (tmp_path / "refused").exists(), bad


def png_size(path: Path) -> tuple[int, int]:
    """A PNG's width and height, from its header."""
    data = path.read_bytes()
    assert data[:8] == b"\x89PNG\r\n\x1a\n", path.name
    return struct.unpack(">II", data[16:24])


def picture_size(path: Path) -> tuple[int, int]:
    """A PNG's or a GIF's width and height, from its header."""
    data = path.read_bytes()
    if data[:6] in (b"GIF87a", b"GIF89a"):
        return struct.unpack("<HH", data[6:10])
    return png_size(path)


def test_the_open_graph_image_has_the_size_the_page_states():
    """GitHub asks 1280 x 640 and under 1 MB of a social preview. The page states the size to a
    crawler, so the file and the page say 1 size."""
    page = (SITE / "index.html").read_text(encoding="utf-8")
    stated = tuple(
        int(re.search(rf'og:image:{side}" content="(\d+)"', page).group(1)) for side in ("width", "height")
    )
    assert stated == (1280, 640)
    assert png_size(SITE / "og.png") == stated
    assert (SITE / "og.png").stat().st_size < 1_000_000


def local_links(path: Path) -> list[str]:
    """Each file a Markdown document links to or shows, as the document writes it: `](path)`, and the
    `src`, `srcset` and `href` of its HTML. A link to a place inside a file names the file: the part
    from `#` on is left out. An address on the web is left out."""
    found = re.findall(
        r'\]\(([^)#\s]+)(?:#[^)\s]*)?\)|(?:src|srcset|href)="([^"#]+)(?:#[^"]*)?"',
        path.read_text(encoding="utf-8"),
    )
    return [a or b for a, b in found if not (a or b).startswith(("http://", "https://"))]


def test_every_picture_and_link_in_a_readme_names_a_file():
    """GitHub draws a missing picture as a broken image, and a missing link is a 404. A path is read
    from the document's own folder, as GitHub reads it. The 2 documents are the root's README and the
    README of `site/media/`: the front page and the page of its pictures. The test holds that a
    picture is a file of a size, not what the picture shows."""
    media = SITE / "media"
    shown = {
        ROOT / "README.md": {
            "LICENSE",
            "site/fonts/LICENSE",
            "site/media/README.md",
            "site/media/hero.png",
            "site/media/hero-dark.png",
            "site/media/board-spin.gif",
            "site/media/layers.png",
            "site/media/diagram.png",
            "site/media/diagram-dark.png",
            "site/media/chip.png",
            "site/media/chip-met2.png",
        },
        media / "README.md": {
            "hero.png",
            "hero-dark.png",
            "schematic.png",
            "board.png",
            "board-spin.gif",
            "layers.png",
            "diagram.png",
            "diagram-dark.png",
            "chip.png",
            "chip-met1.png",
            "chip-met2.png",
            "chip-met3.png",
            "chip-met4.png",
        },
    }
    for document, expected in shown.items():
        local = local_links(document)
        assert expected <= set(local), document.relative_to(ROOT)
        assert [target for target in local if not (document.parent / target).is_file()] == []
    # Every picture in the folder is shown by its README, and a picture and its dark twin have 1 size.
    pictures = {p.name for p in media.iterdir() if p.suffix in (".png", ".gif")}
    assert pictures == set(local_links(media / "README.md")) == shown[media / "README.md"]
    for name in ("hero", "diagram"):
        assert png_size(media / f"{name}.png") == png_size(media / f"{name}-dark.png"), name
    assert all((media / name).stat().st_size < 2_000_000 for name in pictures)


def test_the_code_a_page_shows_is_a_run_of_lines_of_its_file():
    """The site's page shows lines of its example's design file, and `site/media/hero.html`, the page
    the README's first picture is a capture of, lines of the fixture's. A `<pre data-file>` names its
    file, and its lines are a run of that file's lines, so a page shows no call the file does not
    make. Each page's 2 pictures, the schematic and the board, are files at the path the page gives."""
    shows = {
        SITE / "index.html": (
            "examples/fire-alarm-communicator/v0.1/design.py",
            7,
            ["showcase/herald-schematic.png", "showcase/herald-top.png"],
        ),
        SITE / "media" / "hero.html": (
            "tests/boards/pass-first-design/design.py",
            12,
            ["schematic.png", "board.png"],
        ),
    }
    for page, (file, count, drawn) in shows.items():
        text = page.read_text(encoding="utf-8")
        shown = re.findall(r'<pre data-file="([^"]+)">(.*?)</pre>', text, re.S)
        assert [name for name, _ in shown] == [file], page.name
        code = html.unescape(re.sub(r"<[^>]+>", "", shown[0][1]))
        lines = [line.strip() for line in code.splitlines()]
        source = [line.strip() for line in (ROOT / file).read_text(encoding="utf-8").splitlines()]
        assert len(lines) == count, page.name
        starts = [i for i in range(len(source)) if source[i : i + len(lines)] == lines]
        assert len(starts) == 1, f"{page.name}: the code is no run of lines of {file}"
        links = links_of(page)
        assert all(picture in links for picture in drawn), page.name
        for link in links:
            if not re.match(r"https?://|#|\./$|%ORIGIN%", link):
                assert beside_page(page, link), f"{page.name}: {link}"
    # Each page states each picture's size, so the cards keep their place while a picture loads.
    for page in (SITE / "index.html", *example_pages()):
        text = page.read_text(encoding="utf-8")
        pictures = re.findall(r'<img [^>]*?src="([^"]+\.(?:png|gif))"', text)
        stated = {
            src: (int(width), int(height))
            for src, width, height in re.findall(
                r'<img [^>]*?src="([^"]+\.(?:png|gif))" width="(\d+)" height="(\d+)"', text
            )
        }
        assert sorted(stated) == sorted(set(pictures)), page.name
        assert stated == {name: picture_size(page.parent / name) for name in stated}, page.name
        if page.name == "index.html":
            herald = {"examples/herald/card.png", "showcase/herald-schematic.png", "showcase/herald-top.png"}
            assert herald <= set(stated)


def test_the_blog_is_what_site_blog_writes():
    """A post in blog/ is a page at /blog/<slug>, the list of posts and the feed name it, and the
    page leads back into the site. A page edited by hand, or a post changed and the blog not written
    again, differs from what the script writes; a post that links to nothing stops the script."""
    proc = subprocess.run(
        [sys.executable, str(SITE / "blog.py"), "--check"], capture_output=True, text=True, check=False
    )
    assert proc.returncode == 0, proc.stderr
    blog = site_module("blog")

    found = blog.posts()
    assert found and {p.slug for p in found} == {p.stem for p in (SITE / "blog").glob("*.html")}
    listed = (SITE / "blog.html").read_text(encoding="utf-8")
    feed = (SITE / "blog" / "feed.xml").read_text(encoding="utf-8")
    assert 'suggestions <a class="link" href="feedback.html">here</a>!' in listed
    # The news bar along the bottom of each page runs the newest posts, each to its own page, with the
    # owner's lines between them.
    news = json.loads((SITE / "blog" / "news.json").read_text(encoding="utf-8"))["items"]
    shown = [item for item in news if item["text"].startswith("New post: ")]
    assert [item["href"] for item in shown] == [f"/blog/{post.slug}" for post in found[: blog.NEWS]]
    assert [item["text"] for item in shown] == [f"New post: {post.title}" for post in found[: blog.NEWS]]
    quoted = [item for item in news if item not in shown]
    assert [item["text"] for item in quoted] == [words for words, _ in blog.QUIPS]
    assert news[0] in shown and news[1] in quoted, "a post leads, and a line follows each post"
    for post in found:
        page = (SITE / "blog" / f"{post.slug}.html").read_text(encoding="utf-8")
        assert f'href="blog/{post.slug}.html"' in listed and f"%ORIGIN%/blog/{post.slug}</link>" in feed
        # Its way back into the site: the home page, the boards, the checks and every post. The owner's
        # message: "here" to the subscribe form under it, and "here" to the feedback page.
        for back in (
            'href="../"',
            'href="../examples.html"',
            'href="../index.html#gates"',
            'href="../blog.html"',
            'Subscribe <a class="link" href="#subscribe">here</a>',
            'suggestions <a class="link" href="../feedback.html">here</a>!',
        ):
            assert back in page, (post.slug, back)
        # Its share card and its record, on the 1 line build.sh fills with the site's address.
        (line,) = [line for line in page.splitlines() if "og:title" in line]
        assert "%ORIGIN%" in line and '"@type":"BlogPosting"' in line and "twitter:card" in line
    # A link in a post names a page of the site, or a file in the repository, or it stops the script.
    assert blog.href("/examples/herald", "../") == "../examples/herald.html"
    assert blog.href("ee-agent-kit/DEVLOG.md", "../").endswith("/blob/main/ee-agent-kit/DEVLOG.md")
    for nowhere in ("/no-such-page", "no/such/file.md"):
        with pytest.raises(blog.PostError):
            blog.href(nowhere, "../")


def test_each_post_follows_the_website_writing_rules():
    """A post follows the owner's rules for the website (docs/WEBSITE-WRITING.md, P37), as far as a
    machine can count them: 1 idea in a sentence (32 words at most), American spelling, no em dash,
    none of the ban list's tells or jargon glosses ("engineers call this"), no colon label, and
    contractions, not "does not" and "it is" throughout."""
    banned = re.compile(
        r"—|\b(colour|centre|grey|behaviour|organis|realis|metre|litre|labelled|modelled)\w*"
        r"|\b(load-bearing|seams?|smoking gun|honest take|the honest answer|the real question|quietly"
        r"|unpack|sit with|actually|worth noting|a couple of things|one thing to keep in mind|happy to"
        r"|feel free|just say the word|circling back|bottom line|in plain english|and that matters"
        r"|here's where it gets interesting|confirmed)\b"
        r"|\b(engineers|scientists|physicists|designers|players|people|we|they) calls? (this|that|it|them)\b"
        r"|\b(is|are) called\b",
        re.IGNORECASE,
    )
    label = re.compile(
        r"^(the (fix|catch|point|trick|upshot|result|answer|problem|gap|rule|bet|lesson|takeaway)"
        r"|in short|one thing worth doing|honest assessment|the non-negotiable)\s*:",
        re.IGNORECASE,
    )
    uncontracted = re.compile(
        r"\b(do not|does not|did not|is not|are not|was not|were not|cannot|can not|will not|would not"
        r"|has not|have not|had not|should not|could not|it is|that is|there is|we are|they are)\b",
        re.IGNORECASE,
    )
    posts = sorted(p for p in (ROOT / "blog").glob("*.md") if p.name != "README.md")
    assert posts
    for post in posts:
        body = post.read_text(encoding="utf-8").split("\n---\n", 1)[1]
        body = re.sub(r"```.*?```", "", body, flags=re.S)
        body = re.sub(r"!\[[^\]]*\]\([^)]*\)", "", body)
        body = re.sub(r"\[([^\]]+)\]\([^)]+\)", r"\1", body)
        assert len(uncontracted.findall(body)) <= 3, (post.name, uncontracted.findall(body))
        for line in body.splitlines():
            for sentence in re.split(r"(?<=[.:;?!])\s+(?=[A-Z`\"])", line.strip("-# ").strip()):
                assert len(sentence.split()) <= 32, (post.name, sentence)
                assert not banned.search(sentence), (post.name, banned.search(sentence).group(0), sentence)
                assert not label.search(sentence), (post.name, sentence)


def test_the_example_pages_are_what_site_examples_writes():
    """An example's page is written from its README, its versions' TIMELINE.md or "What changed"
    sections, and its board. A page edited by hand, or an example changed and its page not written
    again, differs from what the script writes."""
    proc = subprocess.run(
        [sys.executable, str(SITE / "examples.py"), "--check"], capture_output=True, text=True, check=False
    )
    assert proc.returncode == 0, proc.stderr
    examples = site_module("examples")

    found = {ex.slug: ex for ex in examples.examples()}
    assert set(found) == {p.stem for p in (SITE / "examples").glob("*.html")}
    # Rosetta shows v0.3, its board and its card's numbers, and v0.1's steps from v0.1's TIMELINE.md.
    rosetta = found["rosetta"]
    board = examples.draw_board(rosetta.board)
    page = examples.example_page(rosetta, board, {"spin.webp", "top.png", "bottom.png"})
    assert rosetta.version == "v0.3" and (board.layers, board.parts) == (6, 176)
    assert len(rosetta.timeline) >= 8 and {entry.version for entry in rosetta.timeline} == {"v0.1"}
    assert f"{board.segments:,} track segments" in page
    # Wyvern's steps are its README's "What changed" sections, oldest first; its verdict is its report's.
    wyvern = found["wyvern"]
    assert [entry.stage for entry in wyvern.timeline] == ["v0.1", "v0.2"]
    # RED at ERC on 2026-12-26: the report's rows of the 3 gates that did not run are not on the page.
    assert wyvern.verdict == "RED"
    assert [(gate, status) for gate, status, _ in wyvern.checks] == [("ERC", "fail")]
    # Signet is 8 boards since v0.5: 1 verdict each, and no board drawing.
    signet = found["signet"]
    assert signet.board is None and len(signet.per_board) == 8 and signet.verdict == "RED on 8 of 8 boards"
    # The page follows its sources: a step's title, changed, changes the page.
    rosetta.timeline[0].title = "A title no step has"
    assert "A title no step has" in examples.example_page(rosetta, board, set())


def numbers(text: str) -> list[str]:
    """The numbers with a decimal point in a text, as written: 0.4216, 15.9."""
    return re.findall(r"(?<![\w.])\d+\.\d+(?![\w.]*\d)", text)


def test_the_gates_drawings_hold_numbers_their_boards_give():
    """Each drawing of the gates on the home page names the board it shows under it. A value it marks
    (0.4216 V, 15.9 kHz) is a number of that board's files, of the fixtures' README, or of a run the
    page shows, to the places the drawing gives: a drawing does not make up a reading."""
    text = (SITE / "index.html").read_text(encoding="utf-8")
    runs = " ".join(re.findall(r"<pre data-run[^>]*>(.*?)</pre>", text, re.S))
    drawings = re.findall(r'<article class="draw[^"]*">(.*?)</article>', text, re.S)
    assert len(drawings) == 7
    checked = 0
    for drawing in drawings:
        svg = re.search(r"<svg.*?</svg>", drawing, re.S)
        if not svg:
            continue
        name = re.search(r'<p class="fname">([^<]+)</p>', drawing).group(1)
        project = ROOT / Path(*Path(name).parts[:3])  # tests/boards/<board>, examples/<name>/<version>
        sources = [p for p in project.rglob("*") if p.suffix in (".cir", ".json", ".md", ".py")]
        corpus = runs + (ROOT / "tests" / "boards" / "README.md").read_text(encoding="utf-8")
        corpus += " ".join(p.read_text(encoding="utf-8") for p in sources)
        known = [float(n) for n in numbers(corpus)]
        # An axis's tick is a place on the paper, not a reading: it is marked `tick`.
        for attrs, label in re.findall(r"<text([^>]*)>(.*?)</text>", svg.group(0)):
            if "tick" in attrs:
                continue
            for shown in numbers(html.unescape(label)):
                places = len(shown.split(".")[1])
                checked += 1
                found = any(round(n, places) == float(shown) for n in known)
                assert found, f"{name}: {shown} is in no source"
    assert checked >= 12


LOG_FORMAT = "--format=%H%x00%an <%ae>%x00%cn <%ce>%x00%B%x01"
ASSISTANT = re.compile(r"claude|anthropic", re.I)
CREDIT = re.compile(
    r"^[ \t]*(co-authored-by:.*(?:claude|anthropic).*|claude-session:.*|.*generated with \[claude code\].*)$",
    re.I | re.M,
)


def credits(log: str) -> list[str]:
    """Each place where a `git log` in LOG_FORMAT names an assistant as a commit's author or committer,
    or where a message credits one, as `<subject>: <what>`. A message may name a file or a product:
    `CLAUDE.md` and `Claude Code` are no credit."""
    found = []
    for entry in log.split("\x01"):
        if not entry.strip():
            continue
        _, author, committer, message = entry.strip("\n").split("\x00")
        subject = message.split("\n")[0]
        found += [f"{subject}: author {author}"] if ASSISTANT.search(author) else []
        found += [f"{subject}: committer {committer}"] if ASSISTANT.search(committer) else []
        found += [f"{subject}: {line.group(0).strip()}" for line in CREDIT.finditer(message)]
    return found


def test_no_commit_names_an_assistant_as_its_author(tmp_path):
    """The owner's decision of 2026-11-11: a commit names the repository's owner as its author, and no
    message credits an assistant. The check reads the history of the checked-out branch, not the
    remote's other branches; CI's shallow clone holds the newest commit. It is proven first on a
    history made here."""

    def git(repo: Path, *args: str, name: str = "Owner", email: str = "owner@example.org") -> str:
        identity = ["-c", f"user.name={name}", "-c", f"user.email={email}", "-c", "commit.gpgsign=false"]
        ran = subprocess.run(["git", "-C", str(repo), *identity, *args], capture_output=True, text=True)
        assert ran.returncode == 0, ran.stderr
        return ran.stdout

    made = tmp_path / "made"
    made.mkdir()
    git(made, "init", "-q")
    git(made, "commit", "-q", "--allow-empty", "-m", "Rule: CLAUDE.md and Claude Code hooks are files")
    git(
        made,
        "commit",
        "-q",
        "--allow-empty",
        "-m",
        "By the tool",
        name="Claude",
        email="noreply@anthropic.com",
    )
    git(
        made,
        "commit",
        "-q",
        "--allow-empty",
        "-m",
        "Credited\n\nCo-Authored-By: Claude <noreply@anthropic.com>",
    )
    git(
        made,
        "commit",
        "-q",
        "--allow-empty",
        "-m",
        "Session\n\nBody.\n\nClaude-Session: https://example.org/s",
    )
    git(made, "commit", "-q", "--allow-empty", "-m", "With a person\n\nCo-authored-by: Ada <ada@example.org>")
    assert credits(git(made, "log", "--reverse", LOG_FORMAT)) == [
        "By the tool: author Claude <noreply@anthropic.com>",
        "By the tool: committer Claude <noreply@anthropic.com>",
        "Credited: Co-Authored-By: Claude <noreply@anthropic.com>",
        "Session: Claude-Session: https://example.org/s",
    ]

    here = subprocess.run(["git", "-C", str(ROOT), "log", LOG_FORMAT], capture_output=True, text=True)
    if here.returncode != 0:
        pytest.skip("this checkout is no git repository")
    assert credits(here.stdout) == []
