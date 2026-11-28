#!/usr/bin/env python3
"""scope — what a change needs: `site` when every path is the website's, `fast` when it touches only
what no engine reads, `full` otherwise.

A path is judged by its folder and its kind (`rule_of`). A path under site/ is `site`: a change whose
every path is the site's runs the site's gate alone, `make verify-www`, and none of Via's own tests (the
owner's word, 2026-11-28). The bookkeeping a site change carries keeps it `site` (BOOKKEEPING_FILES,
and a new or changed file of BOOKKEEPING_FOLDER, its README aside; the owner's word, 2026-11-28): the
site's gate runs the checks that read those files too. Bookkeeping alone, with no path of the site, is
`fast`, as before. 1 other path beside the site makes the change `fast` or `full`, as before. A
document is judged by its text too: the runs it shows and the README's quick start are run by
tests/test_docs.py with the engines, so a change inside one makes the change full. `runs_in`,
`document_text` and `quick_start` are the readers that tests/test_docs.py uses; it imports them from
here, so the 2 cannot read a block differently.

    scope.py --base B [--head H]   the diff from commit B to commit H (to the working tree without H)
    scope.py --paths P [P ...]     a list of paths, read from the working tree

Each judged path prints 1 line, `<answer>  <path>: <why>`; the last line is the answer alone, the widest
of the paths' (site, then fast, then full). A path no rule names is full; a diff git cannot read is
full; no path at all is fast. Exit code 0 for each answer, 2 for misuse.
The GitHub workflow and the Makefile both call this script. Standard library only.

It also answers whether the change asks CI's Windows and macOS legs: a path of install or platform code
(DESKTOP_FILES, or a file under DESKTOP_FOLDERS) prints `desktop  <path>: <why>` before the last line,
and so do a run with no base and a diff git cannot read. `--desktop` asks the legs whatever the paths (a
push to main), but for a `site` change: the legs run Via's tests, and the site changes nothing they
judge. With `--github-output` it writes desktop=yes or desktop=no beside scope=.
"""

from __future__ import annotations

import argparse
import html
import os
import re
import subprocess
import sys
from pathlib import Path

SITE, FAST, FULL = "site", "fast", "full"
# The answers from the narrowest to the widest: a change takes the widest of its paths'.
WIDTH = {SITE: 0, FAST: 1, FULL: 2}

# Folders whose documents a command or a gate reads: a fixture's or an example's files, the templates
# `workcenter verify init` copies, the skills `workcenter next` names by heading, vendored skills.
ENGINE_FOLDERS = ("tests", "examples", "templates", "third_party", ".claude")
DOCUMENT_SUFFIXES = (".md", ".html")
UNKNOWN = "no rule names this path, so it needs the full gate"

# The desktop scope: install or platform code, which the Windows and macOS legs prove
# (ee-agent-kit/CI.md, "Windows and macOS"). The installers and their pins, the files a platform
# difference lives in (tools/hostos.py and the files that call it), the test runner's portable parts and
# its table, the test files of the platform layer, the installers and the pcbnew child, the smoke, this
# script and its fixtures, and the 2 workflows that hold the legs.
# tools/workcenter and tools/kicadgen.py are left out: nearly every full change touches them. The cost:
# a break of either on Windows or macOS shows only on the next push to main, after the merge.
DESKTOP_FILES = (
    ".gitattributes",
    ".github/workflows/ci.yml",
    ".github/workflows/nightly.yml",
    "install-macos.sh",
    "install.ps1",
    "install.sh",
    "pyproject.toml",
    "requirements-kicad.txt",
    "requirements.txt",
    "templates/project/gitattributes",
    "tests/conftest.py",
    "tests/test_desktop.py",
    "tests/test_hostos.py",
    "tests/test_install_macos.py",
    "tests/test_install_windows.py",
    "tests/test_kicadchild.py",
    "toolchain/desktop.json",
    "tools/ci/desktop_smoke.py",
    "tools/ci/guard/engine_watch.py",
    "tools/ci/scope.py",
    "tools/enginelock.py",
    "tools/fields.py",
    "tools/guide.py",
    "tools/hostos.py",
    "tools/image.py",
    "tools/kicadchild.py",
    "tools/mcpserver.py",
    "tools/newboard.py",
    "tools/routebench.py",
    "tools/routers.py",
    "verify/desktop.csv",
    "verify/shards.csv",
    "verify/testshards.py",
    "workcenter.cmd",
)
# The fixtures tools/ci/desktop_smoke.py runs.
DESKTOP_FOLDERS = (
    "tests/boards/fail-drc-clearance/",
    "tests/boards/fail-sim-spec/",
    "tests/boards/pass-first-design/",
    "tests/boards/route-me/",
)
DESKTOP = "desktop"
DESKTOP_WHY = "install or platform code, so the Windows and macOS legs run"


# The bookkeeping a site change carries, which keeps it `site` (the owner's word, 2026-11-28: "count
# bookkeeping files as site-only"): the 3 logs of state, work and history, and a change's changelog line
# in a file of its own. The changes folder's README states the form, and CHANGELOG.md, MISTAKES.md,
# PROCESSES.md and CI.md are the process and the contract: they are left out. verify/www.txt names the
# tests that read each of these; `verify.sh www` runs the kit checks, which check the change files.
BOOKKEEPING_FILES = ("ee-agent-kit/DEVLOG.md", "ee-agent-kit/ROADMAP.md", "ee-agent-kit/STATUS.md")
BOOKKEEPING_FOLDER = "ee-agent-kit/changes/"
BOOKKEEPING_WHY = "bookkeeping: site beside the site's paths, fast alone"


def is_bookkeeping(path: str) -> bool:
    """Whether a path is bookkeeping: 1 of BOOKKEEPING_FILES, or a file directly in BOOKKEEPING_FOLDER
    but its README."""
    if path in BOOKKEEPING_FILES:
        return True
    name = path.removeprefix(BOOKKEEPING_FOLDER)
    return name != path and "/" not in name and name not in ("", "README.md")


# ---------------------------------------------------------------- the readers test_docs.py uses


def document_text(name: str, text: str) -> str:
    """A file's text as the document tests read it. A page of the site gives each `<code>` span as
    code, with its tags left out and its entities read."""
    if not name.endswith(".html"):
        return text
    return html.unescape(re.sub(r"<[^>]+>", "", re.sub(r"</?code>", "`", text)))


def runs_in(text: str) -> list[tuple[tuple[str, ...], list[str]]]:
    """Each `$ workcenter ...` line of a document, with the lines printed under it up to the next
    blank line or the end of its block."""
    runs: list[tuple[tuple[str, ...], list[str]]] = []
    in_run = False
    for line in text.splitlines():
        if line.startswith("$ workcenter "):
            runs.append((tuple(line.split()[2:]), []))
            in_run = True
        elif not line.strip() or line.startswith("```"):
            in_run = False
        elif in_run:
            runs[-1][1].append(line.rstrip())
    return runs


def quick_start(text: str) -> list[str]:
    """The lines of the `sh` blocks under a document's `## Quick start` heading, up to the next
    heading of that level. A document without the heading has none."""
    if "\n## Quick start\n" not in text:
        return []
    section = text.split("\n## Quick start\n", 1)[1].split("\n## ", 1)[0]
    return [line for block in re.findall(r"```sh\n(.*?)```", section, re.S) for line in block.splitlines()]


# ---------------------------------------------------------------- judging a path


def rule_of(path: str) -> tuple[str, str]:
    """The answer for a path by its folder and kind, before its text is read."""
    top = path.split("/", 1)[0]
    if top == "site":
        return SITE, "the site"
    if path.endswith(".md"):
        if top in ENGINE_FOLDERS and "/" in path:
            return FULL, f"a command reads the files under {top}/"
        return FAST, "a document"
    return FULL, UNKNOWN


def judge(path: str, old: str | None, new: str | None, texts: bool) -> tuple[str, str]:
    """The answer for 1 changed path. With `texts`, `old` and `new` are its text before and after (None
    where the file is absent); without, `new` is the text on disk and nothing is compared."""
    answer, why = rule_of(path)
    if answer == FAST and is_bookkeeping(path) and (new is not None or not texts):
        # A deleted change file is a release's fold, not bookkeeping: it stays a document.
        why = BOOKKEEPING_WHY
    if answer == FULL or not path.endswith(DOCUMENT_SUFFIXES):
        return answer, why
    before = document_text(path, old or "")
    after = document_text(path, new or "")
    if not texts:
        if new is None:
            return (
                FULL,
                "absent from the working tree, so a list of paths cannot show whether it showed a run",
            )
        if runs_in(after) or quick_start(after):
            return FULL, "a list of paths cannot show whether its shown runs changed"
        return answer, why
    was, now = runs_in(before), runs_in(after)
    if was != now:
        changed = [argv for argv, lines in now if (argv, lines) not in was]
        changed += [argv for argv, lines in was if (argv, lines) not in now and argv not in changed]
        return FULL, f"a shown run changed: workcenter {' '.join(changed[0])}"
    if quick_start(before) != quick_start(after):
        return FULL, "the quick start changed: its commands run with the engines"
    return answer, f"{why}; its shown runs are as they were"


# ---------------------------------------------------------------- reading the change from git


def git(repo: Path, *args: str) -> subprocess.CompletedProcess:
    return subprocess.run(["git", "-C", str(repo), *args], capture_output=True, check=False)


def text_at(repo: Path, ref: str | None, path: str) -> str | None:
    """A file's text at a commit, or in the working tree without one; None where it is absent."""
    if ref is None:
        file = repo / path
        return file.read_text(encoding="utf-8", errors="replace") if file.is_file() else None
    shown = git(repo, "show", f"{ref}:{path}")
    return shown.stdout.decode("utf-8", errors="replace") if shown.returncode == 0 else None


def changed_paths(repo: Path, base: str, head: str | None) -> tuple[list[str] | None, str]:
    """The paths that differ between the 2 commits (or base and the working tree with the files git does
    not track yet), each rename as its 2 paths; None and git's message where git cannot read them."""
    diff = git(repo, "diff", "--name-only", "--no-renames", "-z", base, *([head] if head else []))
    if diff.returncode != 0:
        said = diff.stderr.decode("utf-8", errors="replace").strip().splitlines()
        return None, said[0] if said else f"git diff exit code {diff.returncode}"
    # A name that is not UTF-8 keeps its bytes (os.fsdecode), so git finds it again; shown() escapes them.
    paths = [p for p in os.fsdecode(diff.stdout).split("\0") if p]
    if head is None:
        new = git(repo, "ls-files", "--others", "--exclude-standard", "-z")
        paths += [p for p in os.fsdecode(new.stdout).split("\0") if p]
    return sorted(set(paths)), ""


def shown(path: str) -> str:
    """A path as printable text: a byte of its name that is not UTF-8 shows as `\\xe9`."""
    return os.fsencode(path).decode("utf-8", errors="backslashreplace")


def is_desktop(path: str) -> bool:
    """Whether a path is install or platform code, which the Windows and macOS legs prove."""
    return path in DESKTOP_FILES or path.startswith(DESKTOP_FOLDERS)


def decide(
    repo: Path, base: str | None, head: str | None, paths: list[str] | None, desktop: bool = False
) -> list[tuple[str, str]]:
    """The judged lines as (answer, `<path>: <why>`), in the order of answer and path, then the desktop
    lines as ("desktop", `<path>: <why>`), the widest answer last on its own. `desktop`: the run asks
    the Windows and macOS legs whatever its paths."""
    lines: list[tuple[str, str, str]] = []
    asks: list[tuple[str, str]] = []
    if paths is not None:
        lines = [(*judge(p, None, text_at(repo, None, p), texts=False), p) for p in paths]
        asks = [(p, DESKTOP_WHY) for p in sorted(set(paths)) if is_desktop(p)]
    elif not base:
        lines = [(FULL, "no base to compare with", "(no base)")]
        asks = [("(no base)", "no base to compare with")]
    else:
        found, said = changed_paths(repo, base, head)
        if found is None:
            lines = [(FULL, f"git cannot read the change from {base}: {said}", "(diff)")]
            asks = [("(diff)", f"git cannot read the change from {base}: {said}")]
        elif not found:
            lines = [(FAST, "the 2 commits hold the same files", "(no path)")]
        else:
            ref = head or None
            lines = [(*judge(p, text_at(repo, base, p), text_at(repo, ref, p), texts=True), p) for p in found]
            asks = [(p, DESKTOP_WHY) for p in found if is_desktop(p)]
    answer = max((a for a, _, _ in lines), key=WIDTH.__getitem__)
    fast = [why for a, why, _ in lines if a == FAST]
    if answer == FAST and len(fast) < len(lines) and all(why.startswith(BOOKKEEPING_WHY) for why in fast):
        # The site's paths and their bookkeeping alone: the site's gate judges both.
        answer = SITE
        lines = [(SITE, why, p) for _, why, p in lines]
    if desktop and not asks and answer != SITE:
        asks = [("(asked)", "the run asks the Windows and macOS legs whatever its paths")]
    judged = [
        (a, f"{shown(path)}: {why}") for a, why, path in sorted(lines, key=lambda x: (WIDTH[x[0]], x[2]))
    ]
    return [*judged, *((DESKTOP, f"{shown(p)}: {why}") for p, why in asks), (answer, "")]


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="scope.py", description=__doc__.split("\n\n")[0])
    parser.add_argument("--repo", type=Path, default=Path.cwd(), help="the checkout (default: here)")
    parser.add_argument("--base", help="the commit the change starts from; empty: no base, so full")
    parser.add_argument("--head", help="the commit the change ends at (default: the working tree)")
    parser.add_argument("--paths", nargs="+", help="judge these paths by their rules, without a diff")
    parser.add_argument(
        "--desktop",
        action="store_true",
        help="ask the Windows and macOS legs whatever the paths (a push to main)",
    )
    parser.add_argument(
        "--github-output",
        action="store_true",
        help="also append scope=site|fast|full and desktop=yes|no to $GITHUB_OUTPUT",
    )
    args = parser.parse_args(argv)
    if (args.base is None) == (args.paths is None):
        parser.error("give --base (with or without --head) or --paths")
    output = os.environ.get("GITHUB_OUTPUT", "")
    if args.github_output and not output:
        print("scope.py: --github-output needs $GITHUB_OUTPUT, the file GitHub reads", file=sys.stderr)
        return 2
    lines = decide(args.repo, args.base, args.head, args.paths, args.desktop)
    for answer, line in lines[:-1]:
        print(f"{answer}  {line}")
    answer = lines[-1][0]
    print(answer)
    asked = "yes" if any(a == DESKTOP for a, _ in lines) else "no"
    if args.github_output:
        with open(output, "a", encoding="utf-8") as out:
            out.write(f"scope={answer}\ndesktop={asked}\n")
    return 0


if __name__ == "__main__":
    sys.exit(main())
