"""The ngspice runs a later command may take: 1 run's exit code, output and log, kept under the hash of
everything the run read.

`workcenter verify` judges a package against the same decks `workcenter gates` has just run, and most of
its seconds were those runs a second time. Every ngspice run of the SIM gate is kept in
`<out>/sim/reuse/`; a command that reads the store (`verify`, unless `--fresh`) takes a run from it when
the key is the same, and starts ngspice when it is not. `gates`, `sim` and `measure` never read it: a
gate's verdict comes from engines that gate started.

The key is a SHA256 over:
- the ngspice program: its path, size and time of change (a new release is another file);
- every environment variable ngspice reads its folders from (SPICE*, NGSPICE*), and the init files of
  the folder that stands in for the user's (.spiceinit);
- the deck's name and bytes;
- every file under the folder the deck runs in, by name and bytes: ngspice opens a file there by
  statements nobody parses (`source print.sp`, a model's `file="stim.txt"`), and the folder's own
  .spiceinit;
- every file the deck's text names that lies elsewhere, and every file those name: an include made
  absolute, a maker's model in the library.
A deck that draws random numbers (agauss, sunif, rndseed, a source's trnoise or trrandom) has no key:
ngspice seeds them from its process number, so each run is another answer.

A deck whose files cannot all be named has no key either. ngspice finds a file through folders the text
names elsewhere (`set sourcepath`) and through variables (`source $d/meas.sp`), and nothing here follows
those: a text that sets `sourcepath`, a statement that opens a file (`.include`, `.lib`, `source`,
`load`, `codemodel`, `file=`) by a name with `$` in it, or by a name that is no file of the naming
file's folder, of the folder the deck runs in or by its own whole path, leaves the run without a key.

A run is kept only when it left its folder as it found it, the log aside: a deck that writes a file
(`wrdata`) writes it for a later reader, and a run taken from the store would write nothing.

Standard library only, as the CLI is (AGENTS.md invariants 3 and 14). It runs no engine.
"""

from __future__ import annotations

import hashlib
import json
import os
import re
import shutil
import threading
from pathlib import Path

FOLDER = "reuse"
# A word of a deck that draws a random number, or seeds one.
# `trnoise(` and `trrandom(` are a source's arguments: 3 runs of 1 deck gave 3 maxima (ngspice 42).
RANDOM_RE = re.compile(
    r"\b((a?gauss|a?unif|sgauss|sunif|limit|rnd|trnoise|trrandom)\s*\(|rndseed\b)", re.IGNORECASE
)
# A statement that opens a file by the name that follows it, and an argument that names one.
OPENS_RE = re.compile(r"^\s*(\.inc(?:lude)?|\.lib|source|load|codemodel)\s+(\S.*)$", re.IGNORECASE)
FILE_ARG_RE = re.compile(r"""(?<![\w.])(?:input_file|file)\s*=\s*("[^"]*"|'[^']*'|[^\s,)]+)""", re.IGNORECASE)
SOURCEPATH_RE = re.compile(r"\bsourcepath\b", re.IGNORECASE)
# A word that may name a file: split at blanks, quotes, brackets, commas, semicolons and `=`.
WORD_RE = re.compile(r"""[^\s"'=,;()\[\]{}]+""")
QUOTED_RE = re.compile(r"""["']([^"'\n]+)["']""")
INIT_FILES = (".spiceinit", "spice.rc")
# A file a deck names is read for the files it names in turn only when it is text of this size at most.
SCAN_BYTES = 8 << 20
ENV_PREFIXES = ("SPICE", "NGSPICE")

_lock = threading.Lock()
_sha: dict[tuple, str] = {}
_words: dict[tuple, tuple] = {}


def file_sha(path: Path) -> str:
    """A file's SHA256; read once for 1 size and time of change, since each corner of a deck asks for
    the same siblings."""
    st = path.stat()
    key = (str(path), st.st_size, st.st_mtime_ns)
    with _lock:
        held = _sha.get(key)
    if held is None:
        h = hashlib.sha256()
        with open(path, "rb") as fh:
            for block in iter(lambda: fh.read(1 << 20), b""):
                h.update(block)
        held = h.hexdigest()
        with _lock:
            _sha[key] = held
    return held


def folder_files(folder: Path) -> list[Path]:
    """Every file under a folder, through links to files; a link to a folder is not followed."""
    out = []
    for root, dirs, files in os.walk(folder):
        dirs.sort()
        out += [Path(root) / name for name in sorted(files)]
    return out


def listing(folder: Path, log: Path) -> dict[str, tuple[int, int]]:
    """What a folder holds, the log aside: each file's size and time of change."""
    out = {}
    for p in folder_files(folder):
        if p == log:
            continue
        try:
            st = p.stat()
        except OSError:
            continue
        out[str(p)] = (st.st_size, st.st_mtime_ns)
    return out


def opened(line: str) -> list[str]:
    """The names 1 line opens a file by. `.lib name` with nothing after it starts a section of the
    file it stands in, and opens none."""
    out = []
    found = OPENS_RE.match(line)
    if found:
        rest = found.group(2).strip()
        if rest[0] in "\"'" and rest.find(rest[0], 1) > 0:
            end = rest.find(rest[0], 1)
            first, more = rest[1:end], rest[end + 1 :].split()
        else:
            first, *more = rest.split()
        if more or found.group(1).lower() != ".lib":
            out.append(first.strip("\"'"))
    return out + [word.strip("\"'") for word in FILE_ARG_RE.findall(line)]


def words_of(path: Path) -> tuple[list[Path], list[str], bool, list[str]]:
    """What a deck's or a model's text names: the files its words name by a whole path or from its own
    folder; the words that may name a file of the folder the deck runs in, where ngspice looks too;
    whether a run of it cannot be keyed (a line draws a random number, or sets `sourcepath`); and the
    names its statements open a file by. Read once for 1 size and time of change: a maker's model is
    named by every corner of a deck. A file too large, or no text, names nothing."""
    st = path.stat()
    key = (str(path), st.st_size, st.st_mtime_ns)
    with _lock:
        held = _words.get(key)
    if held is not None:
        return held
    found: list[Path] = []
    beside: list[str] = []
    asked: list[str] = []
    random = False
    text = path.read_text(encoding="utf-8", errors="replace") if st.st_size <= SCAN_BYTES else ""
    if "\0" not in text:
        lines = [ln for ln in text.splitlines() if not ln.lstrip().startswith("*")]
        random = any(RANDOM_RE.search(ln) or SOURCEPATH_RE.search(ln) for ln in lines)
        asked = [name for ln in lines for name in opened(ln)]
        # A quoted path may hold a blank: the text between 2 quotes is a word too.
        for word in sorted({*WORD_RE.findall(text), *QUOTED_RE.findall(text)}):
            if "/" not in word and "\\" not in word and "." not in word:
                continue
            try:
                p = Path(word) if os.path.isabs(word) else path.parent / word
                if p.is_file():
                    found.append(p.resolve())
            except (OSError, ValueError):
                pass
            if not os.path.isabs(word):
                beside.append(word)
    held = (sorted(set(found)), beside, random, asked)
    with _lock:
        _words[key] = held
    return held


def named(deck: Path, folder: Path, also: tuple[Path, ...] = ()) -> dict[str, str] | None:
    """The files outside `folder` that a run of `deck` in it reads, each with its SHA256: what the
    deck's text names, what those files name, and the same for each file of `also` (an init file).
    None when the files cannot all be named: a text draws a random number or sets `sourcepath`, or a
    statement opens a file by a variable or by a name that is no file here. Raises OSError for a file
    that cannot be read."""
    inside = folder_files(folder)
    # One inside the folder is hashed by its reader already, and is still read for the files it names.
    held = {p.resolve() for p in inside}
    names = {str(p.relative_to(folder)) for p in inside}
    read, todo, outside = set(), [deck.resolve(), *(p.resolve() for p in also)], {}
    while todo:
        path = todo.pop()
        if path in read:
            continue
        read.add(path)
        if path not in held:
            outside[str(path)] = file_sha(path)
        found, beside, unkeyed, asked = words_of(path)
        if unkeyed:
            return None
        for word in asked:
            if "$" in word:
                return None
            whole = os.path.isabs(word)
            here = Path(word) if whole else path.parent / word
            if not here.is_file() and (whole or os.path.normpath(word) not in names):
                return None
        todo += found
        todo += [(folder / w).resolve() for w in beside if os.path.normpath(w) in names]
    return dict(sorted(outside.items()))


def key(deck: Path, home: Path, ngspice: str) -> str | None:
    """The hash of everything a run of `deck` reads, or None when the run cannot be kept: no engine,
    a file that cannot be read, a deck that draws random numbers, or one whose files cannot all be
    named (`named`)."""
    program = shutil.which(ngspice)
    if not program:
        return None
    try:
        st = Path(program).stat()
        said: dict = {
            "ngspice": [str(Path(program).resolve()), st.st_size, st.st_mtime_ns],
            "environment": {k: v for k, v in sorted(os.environ.items()) if k.startswith(ENV_PREFIXES)},
            "home": {n: file_sha(home / n) for n in INIT_FILES if (home / n).is_file()},
            "deck": deck.name,
        }
        folder = deck.parent
        said["folder"] = {str(p.relative_to(folder)): file_sha(p) for p in folder_files(folder)}
        # The files named from the deck outward, and from the init files ngspice reads before it.
        inits = [d / n for d in (home, folder) for n in INIT_FILES if (d / n).is_file()]
        outside = named(deck, folder, tuple(inits))
        if outside is None:
            return None
        said["named"] = outside
    except (OSError, ValueError):  # a file gone or unreadable, a name no path can hold: not kept
        return None
    return hashlib.sha256(json.dumps(said, sort_keys=True).encode()).hexdigest()


class Store:
    """The runs kept in 1 folder, and the count of what 1 command took from it and ran itself."""

    def __init__(self, folder: Path, read: bool):
        self.folder, self.read = folder, read
        self.taken = self.run = 0
        self.touched: set[str] = set()

    def take(self, run_key: str | None, log: Path) -> tuple[int, str, str] | None:
        """A kept run's exit code, stdout and stderr, with its log written where the run would have
        written it; None when the store is not read or holds no such run."""
        if not self.read or run_key is None:
            return None
        record, kept_log = self.folder / f"{run_key}.json", self.folder / f"{run_key}.log"
        try:
            data = json.loads(record.read_text(encoding="utf-8"))
            if data["log"]:
                shutil.copyfile(kept_log, log)
            else:
                log.unlink(missing_ok=True)
            out = (int(data["exit"]), str(data["stdout"]), str(data["stderr"]))
        except (OSError, ValueError, KeyError, TypeError):
            return None
        with _lock:
            self.taken += 1
            self.touched.add(run_key)
        return out

    def put(
        self, run_key: str | None, log: Path, code: int, stdout: str, stderr: str, before: dict, folder: Path
    ) -> bool:
        """Keep a run that just ended, when it has a key and wrote no file but its log. Counts the run."""
        with _lock:
            self.run += 1
        if run_key is None or listing(folder, log) != before:
            return False
        try:
            self.folder.mkdir(parents=True, exist_ok=True)
            if log.is_file():
                shutil.copyfile(log, self.folder / f"{run_key}.log")
            fresh = self.folder / f"{run_key}.json.new"
            fresh.write_text(
                json.dumps({"exit": code, "stdout": stdout, "stderr": stderr, "log": log.is_file()}),
                encoding="utf-8",
            )
            fresh.replace(self.folder / f"{run_key}.json")
        except OSError:
            return False
        with _lock:
            self.touched.add(run_key)
        return True

    def prune(self) -> None:
        """Remove every kept run this command neither took nor ran: the store holds 1 full run's
        runs, not every run since the folder was made."""
        if not self.folder.is_dir():
            return
        for p in self.folder.iterdir():
            if p.name.split(".", 1)[0] not in self.touched:
                p.unlink(missing_ok=True)
