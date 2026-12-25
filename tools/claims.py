"""`workcenter claims`: what a project's README says, held to the check behind it.

A README is where a reader meets a board, and no gate read one: a published example said nothing tied
its mounting holes to GND, no check stood behind the sentence, and every gate was GREEN (M377). This
command reads README.md and the documents of docs/ it links, finds each sentence that promises
something (rules/claims.json: words and phrases, each with its reason) and each number with a unit, and
holds each to an entry of claims.json beside the README:

    {"claims": [{"quote": "The output is 2.5 V.", "kind": "number",
                 "evidence": {"deck": "divider", "measure": "vout", "min": 2.45, "max": 2.55}}]}

The evidence is run again, never taken from a record: a gate, a deck's measure at every corner, the
ratings, a datasheet's fact, a mounting hole, a barrier (tools/isolation.py), a requirement of the
verification package, the firmware's own tests. A version of several boards (`v0.1/driver/`) has 1 README
over them, and each entry of the claims.json beside it names its `board`. Every
number of the quote must be a value that evidence holds. A sentence that says a board was built, measured
or certified needs build-record.json, and the first section says the board is a design that has not been
built until there is one.

What it cannot do: it does not understand a sentence. That a deck's measure is the one the sentence
speaks of is the author's to choose and a reviewer's to read; the run prints each sentence beside its
evidence for that. Standard library only, as the CLI is.
"""

from __future__ import annotations

import bisect
import datetime
import hashlib
import html
import json
import os
import re
import shlex
import shutil
import subprocess
import unicodedata
from dataclasses import dataclass, field
from pathlib import Path

import kicadgen

RULES = Path(__file__).resolve().parent.parent / "rules" / "claims.json"
FILE = "claims.json"
RECORD_FILE = "build-record.json"
README = "README.md"
REPORT = "docs/gates.md"  # the one document `gates --report` writes blocks into
NOT_VERIFIED = "none: not verified"
FILL = "fill"
SHOWN = 5  # open lines `gates` prints for a README with no claims.json; `claims` prints every one
EVIDENCE_KEYS = {  # a form's own key -> the other keys it takes
    "gate": {"check", "line"},
    "deck": {"measure", "min", "max"},
    "ratings": set(),
    "net": set(),
    "facts": {"mpn", "at"},
    "stated": {"at"},
    "hole": set(),
    "barrier": set(),
    "part": set(),
    "board": set(),
    "requirement": set(),
    "firmware": {"says"},
    "record": set(),
}
# The words that say copper is kept off a hole, by their ids in rules/claims.json.
APART = {"isolated", "floating", "bare", "no-join", "join-absent", "apart", "gap"}
# KiCad's own rules, and the text on the board: none of them measures what a sentence of isolation says.
# KiCad's hole clearance was held on the board whose README started this check (M377).
NOT_ISOLATION = {"violations", "unconnected_items", "schematic_parity", "legend"}
VERSION_RE = re.compile(r"v\d+(\.\d+)*$")  # a version's folder, whose README speaks for the boards in it
KICAD = ("*.kicad_pro", "*.kicad_sch", "*.kicad_pcb")


class Refusal(ValueError):
    """A file this command does not take, or evidence that does not stand: the line that says why."""


# ---------------------------------------------------------------- the words


def _norm(text: str) -> str:
    """One spelling for the characters that look alike: the units' signs, dashes, quotes, and no
    character of no width."""
    text = unicodedata.normalize("NFKC", text)
    text = re.sub("[\u00ad\u200b-\u200f\u2060\ufeff]", "", text)
    text = re.sub("[\u2010-\u2015\u2212]", "-", text)
    return text.replace("\u2019", "'").replace("\u2018", "'").replace("\u201c", '"').replace("\u201d", '"')


def _load() -> dict:
    rules = json.loads(RULES.read_text(encoding="utf-8"))
    for word in rules["words"]:
        pattern = word["pattern"]
        for name, text in rules["macros"].items():
            pattern = pattern.replace("{" + name + "}", text)
        word["re"] = re.compile(pattern, re.I)
    for name in ("simulated", "not_verified", "conditional", "not_built", "stands_behind", "about_holes"):
        rules[name] = re.compile(rules[name]["pattern"], re.I)
    rules["but"] = re.compile(rules["negated"]["but"], re.I)
    rules["negated"] = re.compile(rules["negated"]["pattern"], re.I)
    units = {_norm(u): s for u, s in rules["units"]["prefixed"].items()}
    scales = {
        "": 1,
        "p": 1e-12,
        "n": 1e-9,
        "u": 1e-6,
        "\u03bc": 1e-6,
        "m": 1e-3,
        "k": 1e3,
        "M": 1e6,
        "G": 1e9,
    }
    every = {p + u: a * b for p, a in scales.items() for u, b in units.items()}
    every |= {_norm(u): s for u, s in (rules["units"]["plain"] | rules["units"]["spelled"]).items()}
    rules["units"] = every
    return rules


PACK = _load()
_FIGURE = r"(?:\d{1,3}(?:,\d{3})+|\d+)(?:\.\d+)?"
_UNIT = "|".join(re.escape(u) for u in sorted(PACK["units"], key=len, reverse=True))
_SERIES = rf"{_FIGURE}(?:\s*(?:x|\u00d7|-|/|\.\.+|to|by|\+/-|\u00b1)\s*[-+]?{_FIGURE})*"
NUMBER_RE = re.compile(rf"(?<![\w.,/-])(?P<n>[-+\u00b1]?{_SERIES})[\s-]?(?P<u>{_UNIT})(?!\w)")
_ONES = (
    "zero one two three four five six seven eight nine ten eleven twelve thirteen fourteen fifteen "
    "sixteen seventeen eighteen nineteen"
).split()
_TENS = "twenty thirty forty fifty sixty seventy eighty ninety".split()
_WORD = "|".join([*_ONES[::-1], *_TENS, "hundred", "thousand"])
# `one day` and `one second` are idioms more often than values, so `one` alone is not read.
SPELLED_RE = re.compile(
    rf"\b(?!one\b[\s-](?!hundred|thousand))(?P<n>(?:{_WORD})(?:[\s-](?:{_WORD}))*)[\s-]"
    rf"(?P<u>{'|'.join(re.escape(u) for u in sorted(PACK['units'], key=len, reverse=True) if len(u) > 2)})\b",
    re.I,
)


def _spelled(text: str) -> float:
    total = part = 0
    for word in re.split(r"[\s-]+", text.lower()):
        if word in _ONES:
            part += _ONES.index(word)
        elif word in _TENS:
            part += 10 * (_TENS.index(word) + 2)
        elif word == "hundred":
            part = (part or 1) * 100
        else:
            total, part = total + (part or 1) * 1000, 0
    return total + part


@dataclass
class Hit:
    """A word or a number of a document that asks for a check."""

    id: str
    kinds: list[str]
    start: int
    end: int
    text: str
    record: str = ""  # what of the build record the word asks for
    value: float = 0.0
    half: float = 0.0  # half a unit of the number's last digit
    unit: str = ""


def numbers(text: str, at: int = 0) -> list[Hit]:
    """Every number with a unit, in SI (lengths in mm). `18 to 28 V` and `84 x 64 mm` are 2 each."""
    out = []
    for m in NUMBER_RE.finditer(text):
        scale = PACK["units"][m["u"]]
        for i, n in enumerate(re.finditer(_FIGURE, m["n"])):
            before = m["n"][: n.start()]
            # A dash is a sign at the start and after a word (`-40 to -20`), else the dash of a range.
            minus = before.endswith("-") and (
                i == 0 or bool(re.search(r"(?:to|by|/|\.\.|x|\s)\s*-$", before))
            )
            if minus and i and re.search(r"\d\s+-$", before):
                minus = False
            digits = n.group().replace(",", "")
            half = 0.5 * 10.0 ** -len(digits.partition(".")[2]) * scale
            value = float(digits) * scale * (-1 if minus else 1)
            said = f"{'-' if minus else ''}{n.group()} {m['u']}"
            out.append(Hit("number", [], at + m.start(), at + m.end(), said, "", value, half, m["u"]))
    for m in SPELLED_RE.finditer(text):
        unit = next(u for u in PACK["units"] if u.lower() == m["u"].lower())
        scale = PACK["units"][unit]
        value = _spelled(m["n"]) * scale
        out.append(Hit("number", [], at + m.start(), at + m.end(), m.group(), "", value, scale / 2, unit))
    return out


# ---------------------------------------------------------------- a document's text

_DROP_CODE = re.compile(
    r"^(?:\S*/\S*|--?\w\S*|[\w.*<>-]+\.(?:cir|json|py|md|csv|c|h|txt|svg|png|gif|step|lib|pdf|kicad_\w+)|\.\w+"
    r"|(?:workcenter|make|python3?|cd|git|sudo|cp|mkdir)\b.*)$"
)
_COMMAND = re.compile(r"^\s*(?:\$ )?(?:workcenter|make|python3?|cd|git|sudo|cp|mkdir)\b[^#]*")
_BLOCK = re.compile(
    r"^[ \t]*<!-- workcenter (?:gates|decks|holes|claims) [^\n]*?-->.*?^[ \t]*<!-- /workcenter [^\n]*?-->",
    re.S | re.M,
)
LINK_RE = re.compile(r"(?<!!)\[[^\]]*\]\(\s*<?([^)\s>]+)")


def _lines_kept(pattern: str, to, text: str) -> str:
    """`re.sub` over a whole document that leaves every line where it was."""

    def swap(m: re.Match) -> str:
        new = to(m) if callable(to) else to
        return new + "\n" * (m.group().count("\n") - new.count("\n"))

    return re.sub(pattern, swap, text, flags=re.S | re.I)


def _alt(m: re.Match) -> str:
    alt = re.search(r"""\b(?:alt|title)\s*=\s*("([^"]*)"|'([^']*)')""", m.group(), re.I | re.S)
    if alt:
        return f" {alt[2] or alt[3] or ''}. ".replace("\n", " ")
    return " " if re.match(r"</?(?:br|td|th|tr|p|div|li|img|table|h\d)\b", m.group(), re.I) else ""


def inline(text: str) -> str:
    """The words a reader sees: no comment, tag, link target, path, command or emphasis."""
    text = _lines_kept(r"<!--.*?-->", "", text)
    text = _lines_kept(r"!\[([^\]]*)\]\([^)]*\)", lambda m: m[1] + ".", text)
    text = _lines_kept(r"\[([^\]]*)\]\([^)]*\)", lambda m: m[1], text)
    text = _lines_kept(r"\[([^\]]+)\]\[[^\]]*\]", lambda m: m[1], text)
    text = re.sub(r"<?\bhttps?://[^\s)>\"]+>?", "", text)
    text = _lines_kept(r"</?[a-z][^<>]*>", _alt, text)

    def code(m: re.Match) -> str:
        return " " if _DROP_CODE.match(m[2].strip()) else m[2]

    text = _lines_kept(r"(`+)([^`]+?)\1", code, text)
    text = html.unescape(text)
    text = re.sub(r"\\([\\`*_{}\[\]()#+.!|~-])", r"\1", text)
    text = re.sub(r"\*+|~~|(?<!\w)_+(?=\w)|(?<=\w)_+(?!\w)", "", text)
    return _norm(text)


@dataclass
class Page:
    """A document as its reader sees it: its text on 1 line per block, and where each part came from."""

    name: str
    text: str = ""
    starts: list[int] = field(default_factory=list)  # each block's offset in `text`
    lines: list[list[tuple[int, int]]] = field(default_factory=list)  # (offset, line of the file)
    first: list[tuple[int, int]] = field(default_factory=list)  # the first section's blocks
    sentences: list[tuple[int, int]] = field(default_factory=list)
    hits: list[Hit] = field(default_factory=list)
    problems: list[str] = field(default_factory=list)

    def line(self, at: int) -> int:
        marks = self.lines[max(0, bisect.bisect_right(self.starts, at) - 1)]
        return [ln for offset, ln in marks if offset <= at][-1]

    def sentence(self, at: int) -> tuple[int, int]:
        return self.sentences[max(0, bisect.bisect_right([s for s, _ in self.sentences], at) - 1)]

    def where(self, span: tuple[int, int]) -> str:
        return f"{self.name}:{self.line(span[0])}: {self.text[span[0] : span[1]]}"


def _blocks(text: str) -> list[tuple[str, list[tuple[int, str]]]]:
    """The document's blocks: (kind, its lines with their numbers). A paragraph and a list item run over
    their lines; a table's row, a heading and a line of code are each their own."""
    out: list[tuple[str, list[tuple[int, str]]]] = []
    fence, going = "", False
    for n, raw in enumerate(text.splitlines(), 1):
        line = re.sub(r"^\s*(?:>\s?)+", "", raw)
        mark = re.match(r"\s*(```+|~~~+)", line)
        if fence:
            if mark and mark[1].startswith(fence):
                fence = ""
            else:
                out.append(("code", [(n, _COMMAND.sub("", line))]))
            going = False
            continue
        if mark:
            fence, going = mark[1], False
            continue
        bare = line.strip()
        if not bare or re.fullmatch(r"[-*_=\s]{3,}|\|?[\s:|-]+\|[\s:|-]*", bare):
            going = False
            continue
        head = re.match(r"(#{1,6})\s+(.*?)\s*#*$", bare)
        if head:
            out.append((f"h{len(head[1])}", [(n, head[2])]))
            going = False
        elif bare.startswith("|") or bare.count("|") > 1:
            out.append(("row", [(n, bare.strip("|"))]))
            going = False
        elif re.match(r"(?:[-*+]|\d+[.)])\s+", bare):
            out.append(("text", [(n, re.sub(r"^(?:[-*+]|\d+[.)])\s+(?:\[[ xX]\]\s+)?", "", bare))]))
            going = True
        elif going:
            out[-1][1].append((n, bare))
        else:
            out.append(("text", [(n, bare)]))
            going = True
    return out


_END = re.compile(
    r"(?<![A-Z])(?<!\be\.g)(?<!\bi\.e)(?<!\bNo)(?<=[.!?])[\"')\]]*\s+(?=[\"'(\[]?[A-Z0-9])|\s\|\s"
)


def scan(text: str, name: str = README) -> Page:
    """A Markdown document read for what it promises."""
    page = Page(name)
    if name == REPORT:
        text = _BLOCK.sub(lambda m: "\n" * m.group().count("\n"), text)
    started = False
    for kind, rows in _blocks(inline(text)):
        said, marks, base = "", [], len(page.text)
        for n, row in rows:
            row = " ".join(row.split())
            if row:
                said += " " if said else ""
                marks.append((base + len(said), n))
                said += row
        if kind == "row":
            said = re.sub(r"\s*\|\s*", " | ", said)
        if not said.strip():
            continue
        started = started or (kind[0] == "h" and kind != "h1")
        if not started and kind != "h1":
            page.first.append((base, base + len(said)))
        page.starts.append(base)
        page.lines.append(marks)
        at = 0
        for m in [*_END.finditer(said), None]:
            end = m.start() if m else len(said)
            # The full stop stays with its sentence; the closing quote after it does too.
            stop = end + (len(m.group()) - len(m.group().lstrip("\"')]")) if m else 0)
            if said[at:stop].strip():
                page.sentences.append((base + at, base + stop))
            at = m.end() if m else end
        page.text += said + "\n"
    for start, end in page.sentences:
        _read(page, start, end)
    return page


def _read(page: Page, start: int, end: int) -> None:
    said = page.text[start:end]
    for word in re.findall(r"[^\W\d_]{2,}", said):
        alphabets = {unicodedata.name(c, "").split()[0] for c in word if c not in "\u03bc\u03a9"}
        if len(alphabets & {"LATIN", "CYRILLIC", "GREEK"}) > 1:
            page.problems.append(f"{page.where((start, end))}: {word!r} mixes 2 alphabets: retype it")
    command = re.match(r"(?:never|always) (?:hand-)?(?:edit|commit|run|route) ", said, re.I)
    for word in PACK["words"]:
        for m in word["re"].finditer(said):
            before = said[: m.start()]
            if command and m.start() == 0:
                continue  # an instruction to the reader
            if word.get("negatable") and PACK["negated"].search(before):
                if not PACK["but"].search(said[: m.end()]):
                    continue
            if word.get("record") and PACK["conditional"].search(before):
                continue
            page.hits.append(
                Hit(
                    word["id"],
                    word["kinds"],
                    start + m.start(),
                    start + m.end(),
                    m.group(),
                    word.get("record", ""),
                )
            )
    page.hits += numbers(said, start)


# ---------------------------------------------------------------- the project's files


@dataclass
class Entry:
    quote: str
    kind: str
    evidence: object
    page: str = README
    boards: list[str] = field(default_factory=list)  # the boards of a version whose checks hold it

    @property
    def open(self) -> bool:
        return self.evidence == NOT_VERIFIED


def home(project) -> Path | None:
    """The folder whose README speaks of the board: its own, or the version's over it (`v0.1/` over
    `v0.1/driver/`) when it has none. A version folder that is a board itself holds its README in its own
    run. None when no README speaks of the board."""
    folder, above = project.dir, project.dir.parent
    if (folder / README).is_file() or (folder / FILE).is_file():
        return folder
    if VERSION_RE.match(above.name) and (above / README).is_file():
        if not any(p for pattern in KICAD for p in above.glob(pattern)):
            return above
    return None


def read_file(path: Path) -> tuple[list[str], list[Entry]]:
    """claims.json: the documents it adds and its entries, or a Refusal with 1 line."""
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        raise Refusal(f"{FILE}: {exc}") from exc
    if not isinstance(data, dict):
        raise Refusal(f'{FILE}: not an object: {{"claims": [...]}}')
    for key in data:
        if key not in ("claims", "documents"):
            raise Refusal(f"{FILE}: `{key}` is no key here; the keys are claims, documents")
    documents, rows = data.get("documents", []), data.get("claims", [])
    if not isinstance(documents, list) or not all(isinstance(d, str) for d in documents):
        raise Refusal(f"{FILE}: documents is a list of paths")
    if not isinstance(rows, list):
        raise Refusal(f"{FILE}: claims is a list")
    entries = []
    for i, row in enumerate(rows, 1):
        if not isinstance(row, dict):
            raise Refusal(f"{FILE}: claim {i} is no object")
        for key in ("quote", "kind", "evidence"):
            if key not in row:
                raise Refusal(f"{FILE}: claim {i} has no `{key}`")
        extra = set(row) - {"quote", "kind", "evidence", "in", "why", "board"}
        if extra:
            raise Refusal(f"{FILE}: claim {i}: `{sorted(extra)[0]}` is no key here")
        if row["kind"] not in PACK["kinds"]:
            raise Refusal(
                f"{FILE}: claim {i}: kind {row['kind']!r}; the kinds are {', '.join(PACK['kinds'])}"
            )
        if not isinstance(row["quote"], str) or not isinstance(row.get("in", README), str):
            raise Refusal(f"{FILE}: claim {i}: quote and in are text")
        boards = row.get("board", [])
        boards = [boards] if isinstance(boards, str) else boards
        if not isinstance(boards, list) or not all(isinstance(b, str) and b for b in boards):
            raise Refusal(f"{FILE}: claim {i}: board is the folder of a board, or a list of them")
        quote = " ".join(inline(row["quote"]).split())
        entries.append(Entry(quote, row["kind"], row["evidence"], row.get("in", README), boards))
    return documents, entries


def read_record(path: Path) -> dict | None:
    """build-record.json: when a board was built, how many and by whom, what was measured on it, and
    its certificates. None when there is none."""
    if not path.is_file():
        return None
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        if not isinstance(data, dict):
            raise ValueError("not an object")
        extra = set(data) - {"built", "units", "by", "measurements", "certificates"}
        if extra:
            raise ValueError(f"`{sorted(extra)[0]}` is no key here")
        datetime.date.fromisoformat(str(data.get("built")))
        if not isinstance(data.get("units"), int) or data["units"] < 1:
            raise ValueError("`units` is the count of boards built")
        if not data.get("by"):
            raise ValueError("`by` says who built it")
        for key, asked in (
            ("measurements", ("what", "value", "instrument", "date")),
            ("certificates", ("standard", "body", "number", "date")),
        ):
            for row in data.setdefault(key, []):
                for name in asked:
                    if not isinstance(row, dict) or not str(row.get(name) or "").strip():
                        raise ValueError(f"an entry of `{key}` has no `{name}`")
                datetime.date.fromisoformat(str(row["date"]))
    except (OSError, ValueError, TypeError) as exc:
        raise Refusal(f"{RECORD_FILE}: {exc}") from exc
    return data


def _walk(data, path: str):
    """The value at `pins.VIN.abs` in a JSON file, and every object on the way to it."""
    seen = [data]
    for step in path.split("."):
        if isinstance(data, dict) and step in data:
            data = data[step]
        elif isinstance(data, list):
            named = [
                x for x in data if isinstance(x, dict) and step in (x.get("name"), x.get("mpn"), x.get("ref"))
            ]
            if not named and step.isdigit() and int(step) < len(data):
                named = [data[int(step)]]
            if len(named) != 1:
                raise Refusal(f"nothing at `{path}`")
            data = named[0]
        else:
            raise Refusal(f"nothing at `{path}`")
        seen.append(data)
    return data, [s for s in seen if isinstance(s, dict)]


def _flat(value) -> list[float]:
    if isinstance(value, bool):
        return []
    if isinstance(value, int | float):
        return [float(value)]
    if isinstance(value, dict):
        value = list(value.values())
    return [x for v in value for x in _flat(v)] if isinstance(value, list) else []


def _part_values(text: str) -> list[float]:
    """`10k`, `4k7`, `100nF 50V` as numbers."""
    text = _norm(text)
    scales = {
        "p": 1e-12,
        "n": 1e-9,
        "u": 1e-6,
        "\u03bc": 1e-6,
        "m": 1e-3,
        "k": 1e3,
        "K": 1e3,
        "M": 1e6,
        "R": 1,
    }
    out = []
    for whole, prefix, rest in re.findall(r"(\d+(?:\.\d+)?)\s*([pnu\u03bcmkKMR]?)(\d*)", text):
        out.append(float(f"{whole}.{rest}" if rest else whole) * scales.get(prefix, 1))
    return out


# ---------------------------------------------------------------- the evidence


class Runs:
    """The checks a run needs, each started once and only when an entry asks for it. Inside `gates` the 4
    gates are that run's own results; everything else runs here."""

    def __init__(self, project, out: Path, cli, results: list | None = None):
        self.project, self.out, self.cli = project, out, cli
        self.given = None if results is None else {r.gate: r for r in results}
        self.made: dict[str, object] = {}
        self.read: set[Path] = set()

    def _once(self, key: str, start):
        if key not in self.made:
            self.out.mkdir(parents=True, exist_ok=True)
            self.made[key] = start()
        return self.made[key]

    def gate(self, name: str):
        if self.given is not None:
            result = self.given.get(name)
        else:
            fn = getattr(self.cli, f"gate_{name}")
            result = self._once(name, lambda: fn(self.project, self.out))
        if result is None or result.status == "skip":
            raise Refusal(
                f"the {name.upper()} gate did not run: {result.summary if result else 'not started'}"
            )
        return result

    def ratings(self) -> list[dict]:
        def start():
            parts = [p for p in [self.project.dir / "parts.csv"] if p.is_file()]
            return self.cli.ratings().gate_ratings(self.project, self.out / "claims", parts, False, self.cli)

        result = self._once("ratings", start)
        if "findings" not in result.details:
            raise Refusal(f"the ratings did not run: {result.summary}")
        return result.details["findings"]

    def verify(self):
        return self._once(
            "verify", lambda: self.cli.gate_verify(self.project, self.out, None, False, True, False)
        )

    def json(self, relative: str):
        path = (self.project.dir / relative).resolve()
        self.read.add(path)
        try:
            return json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError) as exc:
            raise Refusal(f"{relative}: {exc.strerror if isinstance(exc, OSError) else exc}") from exc


def _names(value) -> list[str]:
    names = [value] if isinstance(value, str) else value
    if not isinstance(names, list) or not names or not all(isinstance(n, str) and n for n in names):
        raise Refusal("its evidence names nothing")
    return names


def _gate(runs: Runs, e: dict, entry: Entry, _page) -> tuple[str, list[float]]:
    name, check = e["gate"], e.get("check")
    if name not in runs.cli.GATE_ORDER:
        raise Refusal(f"no gate {name!r}: the gates are {', '.join(runs.cli.GATE_ORDER)}")
    if entry.kind == "isolation":
        if name != "drc" or not check or check in NOT_ISOLATION:
            raise Refusal(
                f"the {name} gate{f' ({check})' if check else ''} measures no isolation: name a hole of "
                "mounting.json, or a check of the drc gate that does, with its `line`"
            )
        if check == "holes":
            raise Refusal('name the holes themselves: {"hole": ["H1", ...]}')
        if check == "isolation":
            raise Refusal('name the barrier itself: {"barrier": "<its name in mounting.json>"}')
        if not e.get("line"):
            raise Refusal(f"name the `line` of {check} that speaks of it")
    result = runs.gate(name)
    if check is None:
        if result.status != "pass":
            raise Refusal(f"the {name} gate says {result.status}: {result.summary}")
        return f"{name} gate: {result.summary}", []
    counts = (result.details.get("counts") or {}).get(check)
    if isinstance(counts, dict):
        if counts.get("error") or counts.get("warning"):
            raise Refusal(f"{name} {check}: {counts['error']} errors, {counts['warning']} warnings")
        return f"{name} {check}: 0", []
    found = result.details.get(check)
    if not isinstance(found, dict) or "failures" not in found:
        raise Refusal(f"the {name} gate made no check {check!r} on this project")
    bad = list(found["failures"]) + list(found.get("warnings", []))
    if bad or found.get("red"):
        raise Refusal(f"{name} {check} fails: {bad[0] if bad else found.get('summary')}")
    lines = [str(ln) for ln in found.get("lines", [])]
    held = [ln for ln in lines if e["line"] in ln] if e.get("line") else []
    if e.get("line") and not held:
        raise Refusal(f"{name} {check} has no line that names {e['line']!r}")
    return f"{name} {check}: {held[0] if held else found.get('summary', 'held')}", []


def _deck(runs: Runs, e: dict, _entry, _page) -> tuple[str, list[float]]:
    stem, name = str(e["deck"]).removesuffix(".cir"), e.get("measure")
    least, most = e.get("min"), e.get("max")
    if not name or not _flat([least, most]):
        raise Refusal("a deck's evidence names its `measure` and a bound, `min` or `max` or both")
    info = runs.gate("sim").details.get("decks", {}).get(stem)
    if not info:
        raise Refusal(f"the SIM gate ran no deck {stem!r}")
    if name not in info.get("measures", {}):
        raise Refusal(f"{stem}.{name}: the deck prints no such measure")
    value = info["measures"][name]
    corners = info.get("corners", {})
    span = corners.get("envelope", {}).get(name)
    low, high = (span["min"], span["max"]) if span else (value, value)
    if value is None or low is None or high is None:
        raise Refusal(f"{stem}.{name}: no value at every corner")
    said = f"{stem}.{name}: {value:.6g}, {low:.6g} to {high:.6g} over {corners.get('runs', 0)} corners"
    if (least is not None and min(low, value) < least) or (most is not None and max(high, value) > most):
        raise Refusal(
            f"{said}: outside {'' if least is None else f'{least:g}'}..{'' if most is None else f'{most:g}'}"
        )
    if not span:
        said = f"{stem}.{name}: {value:.6g}, as written only"
    return said, [value, low, high, *_flat([least, most])]


def _ratings(runs: Runs, e: dict, _entry, _page) -> tuple[str, list[float]]:
    said, values = [], []
    for ref in _names(e["ratings"]):
        found = [f for f in runs.ratings() if f["part"] == ref]
        if not found:
            raise Refusal(f"the ratings say nothing of {ref}")
        bad = [f for f in found if f["status"] != "hold"]
        if bad:
            raise Refusal(f"ratings: {bad[0]['status']} {bad[0]['text']}")
        said.append(f"ratings of {ref}: {len(found)} hold, first {found[0]['text']}")
        values += [n.value for f in found for n in numbers(_norm(f["text"]))]
    return "; ".join(said), values


def _net(runs: Runs, e: dict, _entry, _page) -> tuple[str, list[float]]:
    said, values = [], []
    nets = runs.json("ratings.json").get("nets", {})
    for name in _names(e["net"]):
        row = nets.get(name)
        if not isinstance(row, dict) or not row.get("source"):
            raise Refusal(f"ratings.json states no net {name} with its source")
        said.append(f"{name} as ratings.json states it: {row['source']}")
        values += _flat(row.get("volts"))
    return "; ".join(said), values


def _on_board(runs: Runs, mpn: str) -> bool:
    listed = runs.project.dir / "parts.csv"
    rows = runs.cli.read_parts(listed) if listed.is_file() else []
    if any(r.mpn == mpn for r in rows):
        return True
    return any(mpn in p.values() for p in _symbols(runs))


def _facts(runs: Runs, e: dict, _entry, _page) -> tuple[str, list[float]]:
    mpn, at = e.get("mpn"), e.get("at")
    if not mpn or not at:
        data = runs.json(e["facts"])  # a file that is not there is said first
        raise Refusal(f"{e['facts']}: name the part's `mpn` and the fact's place, `at`")
    data = runs.json(e["facts"])
    rows = data.get("parts", [data]) if isinstance(data, dict) else []
    row = next((r for r in rows if mpn == r.get("mpn") or mpn in r.get("mpns", [])), None)
    if row is None:
        raise Refusal(f"{e['facts']} holds no {mpn}")
    if not _on_board(runs, mpn):
        raise Refusal(f"{mpn} is no part of this board: parts.csv does not name it")
    value, way = _walk(row, at)
    document = (row.get("source") or {}).get("document")
    page = next((d["page"] for d in reversed(way) if d.get("page")), None)
    if not document or not page:
        raise Refusal(f"{e['facts']}: {mpn} {at} names no document and page")
    pages = ", ".join(str(p) for p in page) if isinstance(page, list) else page
    return f"{mpn} {at} = {json.dumps(value)}: {document}, page {pages}", _flat(value)


def _stated(runs: Runs, e: dict, _entry, _page) -> tuple[str, list[float]]:
    if not e.get("at"):
        raise Refusal("a stated value names its place in the file, `at`")
    value, way = _walk(runs.json(e["stated"]), e["at"])
    source = next((d["source"] for d in reversed(way) if d.get("source")), None)
    if not source:
        raise Refusal(f"{e['stated']}: {e['at']} has no source")
    return f"{e['stated']} {e['at']} = {json.dumps(value)}: {source}", _flat(value)


def _hole(runs: Runs, e: dict, entry: Entry, page: Page) -> tuple[str, list[float]]:
    asked = _names(e["hole"])
    if not PACK["about_holes"].search(entry.quote):
        raise Refusal("the sentence speaks of no hole, screw or cabinet, and its evidence is a mounting hole")
    # A sentence says the metal is kept off the copper, or that it is tied to it: mounting.json's bond says
    # which is so, and an entry of another kind does not get past it.
    ids = {h.id for h in scan(entry.quote).hits}
    apart = entry.kind == "isolation" or bool(ids & APART)
    tied = not apart and "metal-and-copper" in ids and entry.kind != "number"
    result = runs.gate("drc")
    found = {h["ref"]: h for h in (result.details.get("holes") or {}).get("holes", []) if h["mounting"]}
    named = (
        runs.json("mounting.json").get("holes", {}) if (runs.project.dir / "mounting.json").is_file() else {}
    )
    said, values = [], []
    for ref in asked:
        h = found.get(ref)
        if h is None:
            raise Refusal(f"the drc gate measured no mounting hole {ref}")
        if open_ := h["failures"] + h.get("not_judged", []):
            raise Refusal(f"hole {ref} is not held: {open_[0]}")
        bond = (named.get(ref) or {}).get("bond")
        if apart and bond != "none":
            raise Refusal(
                f"hole {ref} is bonded to {bond or 'nothing mounting.json names'}: it is not isolated"
            )
        if tied and (not bond or bond == "none" or bond.lstrip("/") not in entry.quote):
            raise Refusal(
                f"hole {ref} has the bond {bond} and the sentence does not name that net: a sentence of "
                "copper kept off a hole is a claim of isolation"
            )
        near = {ly: v["least"] for ly, v in h["layers"].items() if v["least"] is not None}
        least = f"nearest copper {min(near.values()):.3f} mm" if near else "no copper near"
        said.append(f"{ref} held, {least}")
        values += [*h["drill"], *near.values(), *(v["limit"] for v in h["layers"].values())]
    # `the mounting holes` means all of them: a hole the entry leaves out is one the check says nothing of.
    if re.search(r"\bholes\b", entry.quote, re.I) and not re.search(r"\b(?:H|MH|MTG|HOLE)\d", entry.quote):
        left = sorted(set(found) - set(asked))
        if left:
            raise Refusal(f"the sentence says holes and its evidence leaves out {', '.join(left)}")
    return "drc holes: " + ", ".join(said), values


def _barrier(runs: Runs, e: dict, _entry, _page) -> tuple[str, list[float]]:
    """A barrier of mounting.json: the DRC gate measured the copper between its 2 groups and it holds."""
    found = runs.gate("drc").details.get("isolation") or {}
    named = {b["name"]: b for b in found.get("barriers", [])}
    said, values = [], []
    for name in _names(e["barrier"]):
        barrier = named.get(name)
        if barrier is None:
            raise Refusal(f"the drc gate measured no barrier {name!r}: mounting.json declares none so called")
        if open_ := [*barrier["failures"], *found.get("warnings", [])]:
            raise Refusal(f"barrier {name} is not held: {open_[0]}")
        said += [ln for ln in found["lines"] if ln.startswith(f"isolation {name}: held")]
        values += barrier["asked"] + [
            v["least"] for v in barrier["layers"].values() if v["least"] is not None
        ]
    return "drc " + "; ".join(said), values


def _symbols(runs: Runs) -> list[dict[str, str]]:
    """Each symbol of the project's sheets as its properties."""

    def start():
        out = []
        for sheet in sorted(runs.project.dir.glob("*.kicad_sch")):
            root = kicadgen.parse(sheet.read_text(encoding="utf-8"))
            for symbol in kicadgen.children(root, "symbol"):
                rows = kicadgen.children(symbol, "property")
                out.append({str(r[1]): str(r[2]) for r in rows if len(r) > 2})
        return out

    return runs._once("symbols", start)


def _part(runs: Runs, e: dict, _entry, _page) -> tuple[str, list[float]]:
    said, values = [], []
    for ref in _names(e["part"]):
        found = next((s["Value"] for s in _symbols(runs) if s.get("Reference") == ref), None)
        if found is None:
            raise Refusal(f"the schematic holds no part {ref}")
        said.append(f"{ref} is {found} on the schematic")
        values += _part_values(found)
    return ", ".join(said), values


def _board(runs: Runs, e: dict, _entry, _page) -> tuple[str, list[float]]:
    if not runs.project.pcb:
        raise Refusal("the project holds no board")
    root = kicadgen.parse(runs.project.pcb.read_text(encoding="utf-8"))
    xs: list[float] = []
    ys: list[float] = []
    for node in root[1:]:
        if not isinstance(node, list) or not str(node[0]).startswith("gr_"):
            continue
        layer = kicadgen.child(node, "layer")
        if not layer or str(layer[1]) != "Edge.Cuts":
            continue
        points = [kicadgen.child(node, k) for k in ("start", "mid", "end", "center")]
        poly = kicadgen.child(node, "pts")
        points += kicadgen.children(poly, "xy") if poly else []
        points = [(float(p[1]), float(p[2])) for p in points if p]
        if node[0] == "gr_circle":
            (x2, y2), (x, y) = points  # a point on the circle (`end`), then its centre
            r = ((x - x2) ** 2 + (y - y2) ** 2) ** 0.5
            points = [(x + r, y + r), (x - r, y - r)]
        xs += [p[0] for p in points]
        ys += [p[1] for p in points]
    general = kicadgen.child(root, "general")
    thick = kicadgen.child(general, "thickness") if general else None
    copper = [row for row in kicadgen.child(root, "layers")[1:] if str(row[1]).endswith(".Cu")]
    have = {
        "width": round(max(xs) - min(xs), 4) if xs else None,
        "height": round(max(ys) - min(ys), 4) if ys else None,
        "thickness": float(thick[1]) if thick else None,
        "layers": float(len(copper)),
    }
    for name in _names(e["board"]):
        if have.get(name) is None:
            raise Refusal(f"the board gives no {name}: width, height, thickness and layers are read")
    names = _names(e["board"])
    return "the board: " + ", ".join(f"{n} {have[n]:g}" for n in names), [have[n] for n in names]


def _requirement(runs: Runs, e: dict, _entry, _page) -> tuple[str, list[float]]:
    result = runs.verify()
    if result.status != "pass":
        why = (result.details.get("failures") or [result.summary])[0]
        raise Refusal(f"the verification package does not hold: {why}")
    passed = result.details.get("verdicts", {}).get("PASS", [])
    table = runs.project.dir / "verification" / "traceability.md"
    runs.read.add(table)
    said, values = [], []
    for name in _names(e["requirement"]):
        if name not in passed:
            raise Refusal(f"{name} is not PASS in the verification package")
        row = next((ln for ln in table.read_text(encoding="utf-8").splitlines() if name in ln), "")
        said.append(f"{name} PASS")
        values += [n.value for n in numbers(inline(row))]
    return ", ".join(said), values


def _firmware(runs: Runs, e: dict, _entry, _page) -> tuple[str, list[float]]:
    folder = runs.project.dir / str(e["firmware"])
    if not e.get("says"):
        raise Refusal("a firmware's evidence names what its tests print, `says`")
    if not folder.is_dir():
        raise Refusal(f"no folder {e['firmware']}")

    def start():
        copy = runs.out / "claims" / "firmware" / hashlib.sha256(str(folder).encode()).hexdigest()[:12]
        shutil.rmtree(copy, ignore_errors=True)
        shutil.copytree(folder, copy, ignore=shutil.ignore_patterns("build", ".git"))
        try:
            return subprocess.run(
                shlex.split(runs.cli.MUTATE_TEST),
                cwd=copy,
                capture_output=True,
                text=True,
                errors="replace",
                check=False,
                timeout=600,
            )
        except (OSError, subprocess.TimeoutExpired) as exc:
            raise Refusal(f"the firmware's tests did not run: {exc}") from exc

    ran = runs._once(f"firmware {folder}", start)
    if ran.returncode:
        raise Refusal(f"the firmware's tests exit {ran.returncode} in {e['firmware']}")
    line = next((ln.strip() for ln in ran.stdout.splitlines() if e["says"] in ln), None)
    if line is None:
        raise Refusal(f"the firmware's tests print no {e['says']!r}")
    return f"{e['firmware']} tests: {line}", [n.value for n in numbers(_norm(line))]


def _record(runs: Runs, e: dict, _entry, _page) -> tuple[str, list[float]]:
    record = read_record(runs.project.dir / RECORD_FILE)
    if record is None:
        raise Refusal(f"the project holds no {RECORD_FILE}")
    said, values = [], []
    for name in _names(e["record"]):
        if name == "built":
            said.append(f"{record['units']} built on {record['built']} by {record['by']}")
            continue
        rows = [r for r in record["measurements"] if r["what"] == name]
        rows += [r for r in record["certificates"] if r["standard"] == name]
        if not rows:
            raise Refusal(f"{RECORD_FILE} holds no measurement or certificate {name!r}")
        row = rows[-1]
        by = row.get("instrument") or f"{row['body']}, number {row['number']}"
        said.append(f"{name}: {row.get('value', 'certified')}, {by}, {row['date']}")
        values += [n.value for n in numbers(_norm(str(row.get("value", ""))))]
    return "; ".join(said), values


FORMS = {
    "gate": _gate,
    "deck": _deck,
    "ratings": _ratings,
    "net": _net,
    "facts": _facts,
    "stated": _stated,
    "hole": _hole,
    "barrier": _barrier,
    "part": _part,
    "board": _board,
    "requirement": _requirement,
    "firmware": _firmware,
    "record": _record,
}


def form_of(evidence, kind: str) -> str:
    """The form of 1 piece of evidence, or a Refusal: a kind takes only what can show it."""
    if evidence == FILL:
        raise Refusal('its evidence is still "fill"')
    if not isinstance(evidence, dict):
        raise Refusal(f'its evidence {json.dumps(evidence)} is no check: an object, or "{NOT_VERIFIED}"')
    forms = [k for k in evidence if k in FORMS]
    if len(forms) != 1:
        raise Refusal(f"its evidence names {'no check' if not forms else 'several'}: 1 of {', '.join(FORMS)}")
    extra = set(evidence) - EVIDENCE_KEYS[forms[0]] - {forms[0]}
    if extra:
        raise Refusal(f"`{sorted(extra)[0]}` is no key of {forms[0]} evidence")
    takes = PACK["kinds"][kind]
    if forms[0] not in takes["evidence"]:
        raise Refusal(
            f"a claim of {kind} takes {', '.join(takes['evidence'])}, not {forms[0]} "
            f"({json.dumps(evidence)}): {takes['why']}"
        )
    return forms[0]


# ---------------------------------------------------------------- the judgment


@dataclass
class Verdict:
    asked: bool
    failures: list[str] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)
    not_verified: list[str] = field(default_factory=list)
    claims: list[dict] = field(default_factory=list)
    inputs: dict[str, str] = field(default_factory=dict)
    init: list[dict] = field(default_factory=list)  # the entries `--init` would add
    home: Path | None = None  # the folder of the README
    undeclared: str = ""  # the 1 line for a README with no claims.json beside it

    @property
    def lines(self) -> list[str]:
        """What `gates` prints: every open line, or, for a README nobody wrote a claims.json for, that file's
        absence and the first of them."""
        every = [*self.failures, *self.warnings]
        if not self.undeclared:
            return every
        more = len(every) - SHOWN
        return [self.undeclared, *every[:SHOWN], *([f"and {more} more"] if more > 0 else [])]

    @property
    def held(self) -> bool:
        return self.asked and not self.failures and not self.warnings

    @property
    def said(self) -> str:
        open_ = len(self.failures) + len(self.warnings)
        if open_:
            return f"{open_} open"
        backed = sum(1 for c in self.claims if c["held"])
        return f"{backed} backed by a check, {len(self.not_verified)} said to be not verified"


def _covers(entry_spans: list[tuple[int, int]], hit: Hit) -> bool:
    return any(a <= hit.start and hit.end <= b for a, b in entry_spans)


def _spans(page: Page, quote: str) -> list[tuple[int, int]]:
    """Where a quote stands. It names 1 place, or the same whole sentence each time it is said."""
    if not quote:
        raise Refusal("its quote is empty")
    text = page.text.replace("\n", " ")
    found = [(m.start(), m.end()) for m in re.finditer(rf"(?<!\w){re.escape(quote)}(?!\w)", text)]
    if not found:
        raise Refusal(f'{page.name} does not say "{quote}"')
    whole = all(span in page.sentences for span in found)
    if len(found) > 1 and not whole:
        raise Refusal(f'{page.name} says "{quote}" {len(found)} times: quote the whole sentence')
    if len(quote.split()) < 3 and not whole:
        raise Refusal(f'"{quote}" is under 3 words: quote the sentence, or the clause')
    return found


def _status(page: Page, record: dict | None) -> list[str]:
    """The first section says what the board is: a design, or a board that was built."""
    blocks = [page.text[a:b] for a, b in page.first]
    unbuilt = [b for b in blocks if PACK["not_built"].search(b)]
    if record is not None:
        if unbuilt:
            return [
                f"{page.name}: its first section says the board has not been built, and {RECORD_FILE} says "
                f"it was on {record['built']}"
            ]
        ids = {h.id for h in page.hits if any(a <= h.start < b for a, b in page.first)}
        if "built" in ids:
            return []
        return [
            f"{page.name}: its first section does not say that the board has been built, "
            f"as {RECORD_FILE} does"
        ]
    if any(re.search(r"\bdesign\b", b, re.I) and PACK["stands_behind"].search(b) for b in unbuilt):
        return []
    return [
        f"{page.name}: its first section does not say, in 1 paragraph, that the board is a design that has "
        "not been built and what stands behind its claims (the gates, simulation, datasheets)"
    ]


def _pages(folder: Path, documents: list[str]) -> tuple[list[Page], list[str]]:
    """README.md, each .md of docs/ it links, and each document claims.json names."""
    text = (folder / README).read_text(encoding="utf-8")
    linked = []
    for target in LINK_RE.findall(re.sub(r"<!--.*?-->", "", text, flags=re.S)):
        path = os.path.normpath(target.split("#")[0].split("?")[0]).replace(os.sep, "/")
        if path.startswith("docs/") and path.endswith(".md") and (folder / path).is_file():
            linked.append(path)
    pages, problems = [scan(text, README)], []
    for name in dict.fromkeys([*linked, *documents]):
        if (folder / name).is_file():
            pages.append(scan((folder / name).read_text(encoding="utf-8"), name))
        else:
            problems.append(f"{FILE}: documents names {name}, which is not there")
    return pages, problems


def _value_held(hit: Hit, values: list[float]) -> bool:
    room = hit.half * 1.0001 + 1e-15
    scale = 100 if hit.unit in ("%", "percent") else 1
    return any(abs(v - hit.value) <= room or abs(v * scale - hit.value) <= room for v in values)


def judge(  # noqa: PLR0912, PLR0915
    project, out: Path, cli, strict: bool, results: list | None = None, run: bool = True
) -> Verdict:
    """The project's README held to claims.json. `run` False reads the words alone: no evidence runs."""
    folder = home(project)
    got = Verdict(folder is not None, home=folder)
    if folder is None:
        return got
    board = "" if folder == project.dir else project.dir.name  # of a version of several boards
    runs = Runs(project, out, cli, results)
    pages: list[Page] = []
    record = None
    try:
        if not (folder / README).is_file():
            raise Refusal(f"{FILE} is there and no {README}: nothing says what it quotes")
        documents, entries = read_file(folder / FILE) if (folder / FILE).is_file() else ([], [])
        pages, problems = _pages(folder, documents)
        record = read_record(folder / RECORD_FILE)
    except (Refusal, OSError, UnicodeDecodeError) as exc:
        got.failures.append(str(exc))
        _note(got, project.dir, pages, runs)
        return got
    got.failures += _status(pages[0], record) + problems + [p for page in pages for p in page.problems]
    by_name = {p.name: p for p in pages}
    placed: list[tuple[Entry, Page, list[tuple[int, int]]]] = []
    for i, entry in enumerate(entries, 1):
        page = by_name.get(entry.page)
        try:
            if page is None:
                raise Refusal(f"{entry.page} is no document of the project: link it, or name it in documents")
            spans = _spans(page, entry.quote)
            if board and not entry.boards:
                raise Refusal(f'the README speaks of several boards: name the `board` of "{entry.quote}"')
            for name in entry.boards:
                if not board or not any(p for pattern in KICAD for p in (folder / name).glob(pattern)):
                    raise Refusal(f"board {name!r} is no board under the README")
        except Refusal as exc:
            got.failures.append(f"claim {i}: {exc}")
            continue
        placed.append((entry, page, spans))
        row = {"quote": entry.quote, "in": entry.page, "kind": entry.kind, "evidence": entry.evidence}
        row |= {"held": False, "said": ""}
        got.claims.append(row)
        if board and board not in entry.boards:
            row["said"] = f"held by the run of {', '.join(entry.boards)}"
            continue
        if entry.open:
            row["said"] = NOT_VERIFIED
            for span in spans:
                got.not_verified.append(page.where(span))
            silent = [
                page.where(s)
                for s in dict.fromkeys(page.sentence(h.start) for h in page.hits if _covers(spans, h))
                if not PACK["not_verified"].search(page.text[s[0] : s[1]])
            ]
            (got.failures if strict else got.warnings).extend(
                f"claim {i}: not verified, and the sentence does not say so: {line}" for line in silent
            )
            continue
        try:
            pieces = entry.evidence if isinstance(entry.evidence, list) else [entry.evidence]
            if not pieces:
                raise Refusal("its evidence names no check")
            forms = [form_of(piece, entry.kind) for piece in pieces]
            if not run:
                row["said"] = "not run"
                continue
            said, values = [], []
            for form, piece in zip(forms, pieces, strict=True):
                line, held = FORMS[form](runs, piece, entry, page)
                said.append(line)
                values += held
            row["said"] = "; ".join(said)
            wrong = [
                h for h in page.hits if h.id == "number" and _covers(spans, h) and not _value_held(h, values)
            ]
            if wrong:
                left = ", ".join(dict.fromkeys(h.text for h in wrong))
                raise Refusal(f"its evidence does not hold {left}: {row['said']}")
            row["held"] = True
        except (Refusal, ValueError, OSError, KeyError, TypeError, AttributeError) as exc:
            why = (
                str(exc) if isinstance(exc, ValueError | OSError) else f"its evidence cannot be read: {exc!r}"
            )
            got.failures.append(f'claim {i}: {why} ("{entry.quote}")')
    for page in pages:
        _words(got, page, [(e, s) for e, p, s in placed if p is page], record)
    if board:
        for row in got.init:
            row["board"] = board
    if got.failures and not (folder / FILE).is_file():
        got.undeclared = (
            f"no {FILE} beside {os.path.relpath(folder / README, project.dir).replace(os.sep, '/')}: "
            f"{len(got.failures)} open in it, and no check is named for a sentence that promises something "
            "or gives a number; `workcenter claims <project> --init` writes an entry to fill for each"
        )
    _note(got, project.dir, pages, runs)
    return got


def _words(got: Verdict, page: Page, entries: list[tuple[Entry, list[tuple[int, int]]]], record) -> None:
    """Each word and number that asks for a check, held to the entries that quote it: 1 line a sentence."""
    lacking: dict[tuple[int, int], list[Hit]] = {}
    built: dict[tuple[int, int], list[str]] = {}
    for hit in sorted(page.hits, key=lambda h: (h.start, h.end)):
        span = page.sentence(hit.start)
        said = page.text[span[0] : span[1]]
        if hit.record and not (hit.id == "checked" and PACK["simulated"].search(said)):
            if record is None or (hit.record != "built" and not record[hit.record]):
                built.setdefault(span, []).append(hit.text)
                continue
        around = [e for e, spans in entries if _covers(spans, hit)]
        if not any(hit.id == "number" or e.kind in hit.kinds for e in around):
            lacking.setdefault(span, []).append(hit)
    for span, words in built.items():
        got.failures.append(
            f'{page.where(span)}: "{words[0]}" says a board was built, measured or certified, and '
            f"{RECORD_FILE} {'holds no such entry' if record else 'is not there'}: name the check that was "
            "run, or write the record"
        )
    for span, hits in lacking.items():
        words = ", ".join(f'"{w}"' for w in dict.fromkeys(h.text for h in hits))
        kinds = list(dict.fromkeys(k for h in hits for k in h.kinds))
        near = [e for e, spans in entries if any(_covers(spans, h) for h in hits)]
        if near:
            why = f"has an entry of kind {near[0].kind} and asks for {' or '.join(kinds)}"
        else:
            why = f"has no entry in {FILE}"
        got.failures.append(
            f"{page.name}:{page.line(span[0])}: {words} {why}: {page.text[span[0] : span[1]]}"
        )
        left = hits
        while left:
            kind = next((k for k in left[0].kinds), "number")
            row = {"quote": page.text[span[0] : span[1]], "kind": kind, "evidence": FILL}
            row |= {} if page.name == README else {"in": page.name}
            if row not in got.init:
                got.init.append(row)
            left = [h for h in left if h.kinds and kind not in h.kinds]


def _sha(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest() if path.is_file() else ""


def _note(got: Verdict, folder: Path, pages: list[Page], runs: Runs) -> None:
    """The files the verdict rests on by hash, "" for one that is not there: `next` reads them. Each path is
    from the board's `folder`."""
    assert got.home
    files = [got.home / n for n in (README, FILE, RECORD_FILE, *(p.name for p in pages))]
    # docs/gates.md is written after the claims are judged, by the same command.
    files = [f for f in (*files, *runs.read) if f != got.home / REPORT]
    got.inputs = {os.path.relpath(f, folder).replace(os.sep, "/"): _sha(f) for f in files}


# ---------------------------------------------------------------- the commands


def write(got: Verdict, out: Path) -> Path:
    """build/claims.json: the verdict with each sentence and what its evidence said."""
    path = out / FILE
    keep = ("failures", "warnings", "not_verified", "claims", "inputs")
    path.write_text(
        json.dumps({"held": got.held, **{k: getattr(got, k) for k in keep}}, indent=2), encoding="utf-8"
    )
    return path


def state(project) -> tuple[str, str]:
    """What `next` asks: ("", "") when nothing is left, ("rerun", why) when no record speaks of the files
    there now, ("open", the first line) when the last run left one."""
    folder = project.dir
    if home(project) is None:
        return "", ""
    path = folder / "build" / FILE
    if not path.is_file():
        return "rerun", f"no build/{FILE} yet"
    try:
        record = json.loads(path.read_text(encoding="utf-8"))
        changed = next((n for n, sha in record["inputs"].items() if _sha(folder / n) != sha), None)
        lines = [*record["failures"], *record["warnings"]]
    except (OSError, ValueError, KeyError, TypeError, AttributeError) as exc:
        return "rerun", f"build/{FILE} is no record of a run: {exc}"
    if changed:
        return "rerun", f"{changed} changed after the last run"
    return ("open", str(lines[0])) if lines else ("", "")


def report(got: Verdict) -> str:
    """The block of docs/gates.md: every sentence no check stands behind, under a heading of its own."""
    return "\n".join(
        [f"- {line}" for line in got.not_verified] or ["Nothing: a check stands behind each claim."]
    )


def cmd_claims(args, cli) -> int:
    project = cli.find_project(args.project)
    if args.init or args.text:
        got = judge(project, project.dir, cli, args.strict, run=False)
        if args.init and got.home:
            return _init(got.home, got)
    else:
        out = cli.out_dir_for(project, args.out)
        got = judge(project, out, cli, args.strict)
        if got.asked:
            write(got, out)
    cli.timings.note(result="held" if got.held else "not held", why=[*got.failures, *got.warnings][:5])
    if args.json:
        kept = {k: v for k, v in vars(got).items() if k not in ("init", "home")}
        print(json.dumps({"held": got.held, **kept}, indent=2))
    else:
        for row in got.claims:
            if row["held"]:
                print(f"{row['kind']}: {row['quote']}\n    {row['said']}")
        for line in got.not_verified:
            print(f"not verified: {line}")
        for line in got.failures:
            print(f"  - {line}")
        for line in got.warnings:
            print(f"  - warning: {line}")
    if not got.asked:
        print(f"CLAIMS not asked for: no {README} in {project.dir}")
        return 2
    if args.text:
        left = len(got.failures) + len(got.warnings)
        print(f"CLAIMS NOT JUDGED ({left} open in the words alone): {project.name}  the evidence was not run")
    else:
        print(
            f"CLAIMS {'HELD' if got.held else 'NOT HELD'} ({got.said}): {project.name}  report {out / FILE}"
        )
    return 1 if got.failures else 0


def _init(folder: Path, got: Verdict) -> int:
    path = folder / FILE
    try:
        read_file(path) if path.is_file() else None
    except Refusal as exc:
        print(f"claims: {exc}; nothing written")
        return 1
    data = json.loads(path.read_text(encoding="utf-8")) if path.is_file() else {"claims": []}
    data.setdefault("claims", []).extend(got.init)
    path.write_text(json.dumps(data, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    print(f'claims: {len(got.init)} entries added to {path}, each with the evidence "{FILL}" to write')
    return 0


def register(sub, cli) -> None:
    """Add `claims` to Via's parser."""
    p = sub.add_parser(
        "claims",
        help="hold each sentence of README.md, and of the docs/*.md it links, that promises something or "
        "gives a number with a unit to the check claims.json names for it, run again now; writes "
        "<out>/claims.json",
    )
    p.add_argument("project", help="project directory or a .kicad_pro/.kicad_sch/.kicad_pcb file")
    p.add_argument("--out", help="output directory (default <project>/build)")
    p.add_argument(
        "--strict",
        action="store_true",
        help="a claim entered as `none: not verified` fails unless its sentence says that it is not verified",
    )
    only = p.add_mutually_exclusive_group()
    only.add_argument(
        "--text",
        action="store_true",
        help="read the words and claims.json alone: run no evidence, write nothing",
    )
    only.add_argument(
        "--init",
        action="store_true",
        help='add an entry to claims.json for each sentence that has none, its evidence "fill"; runs nothing',
    )
    p.set_defaults(run=lambda a: cmd_claims(a, cli))
