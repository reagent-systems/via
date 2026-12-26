"""`workcenter claims`: what a project's README says, held to the check behind it.

A README is where a reader meets a board, and no gate read one: a published example said nothing tied
its mounting holes to GND, no check stood behind the sentence, and every gate was GREEN (M377). This
command reads the README, however its name is written (README.md, readme.txt, .github/README.md), each
document of the project it links and the texts printed on the board, finds each sentence that promises
something (rules/claims.json: words and phrases, each with its reason) and each number with a unit, and
holds each to an entry of claims.json beside the README. It names each document of the project it did not
read:

    {"claims": [{"quote": "The output is 2.5 V.", "kind": "number",
                 "evidence": {"deck": "divider", "measure": "vout", "min": 2.45, "max": 2.55}}]}

The evidence is run again, never taken from a record: a gate, a deck's measure at every corner, the
ratings, a datasheet's fact, a mounting hole, a barrier (tools/isolation.py), a requirement of the
verification package, the firmware's own tests. A version of several boards (`v0.1/driver/`) has 1 README
over them, and each entry of the claims.json beside it names its `board`. Every
number of the quote must be a value that evidence holds: a length for a length, and a bound of the entry's
own only when the deck's .expect.json holds the same. A sentence that keeps copper off a screw, a cabinet
or a net takes the check that measured it, whatever kind the entry gives itself: each hole it names, or
all of them, and a barrier of the nets it names. A sentence that says a board was built, measured or
certified needs build-record.json, and the first section says the board is a design that has not been
built until there is one.

What it cannot do: it does not understand a sentence. That a deck's measure is the one the sentence
speaks of is the author's to choose and a reviewer's to read; `gates` and its report print each sentence
beside its evidence for that. It reads English alone, and says so of a sentence in another language.
Standard library only, as the CLI is.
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

import documents
import kicadgen

RULES = Path(__file__).resolve().parent.parent / "rules" / "claims.json"
FILE = "claims.json"
RECORD_FILE = "build-record.json"
README = "README.md"
# A README by any spelling, in the folders a host shows one from; the first is the project's own.
README_RE = re.compile(r"readme(?:\.[\w-]+)*$", re.I)
README_FOLDERS = ("", ".github", "docs")
TEXTS = (".md", ".markdown", ".mdown", ".txt", ".rst", ".adoc", ".asciidoc")
# What another command writes or holds: `docs` the contents, `verify` the verification package.
NOT_OURS = ("build", "library", "node_modules", "__pycache__")
BOARD_PAGE = "the board"  # the texts drawn on the board and its title block, as a document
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
# The words that say 2 things are apart, or how metal and copper stand to each other: an entry of any kind
# takes evidence that measured it.
STANDS_APART = {"no-join", "join-absent", "apart", "metal-and-copper"}
# The files of a project a check of Via reads its numbers from: a value stated in another is nobody's.
STATED = ("ratings.json", "copper.json", "mounting.json", "board-rules.json", "stock.json", "product.json",
          "panel.json", "interfaces.json", "fields.json", "sim/corners.json", "sim/thermal.json",
          "sim/frequency-plan.json")  # fmt: skip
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
    for name in (
        "simulated", "not_verified", "conditional", "not_built", "stands_behind", "about_holes",
        "about_copper", "absent", "every_hole", "pronoun", "rail_name", "limit", "english", "foreign",
    ):  # fmt: skip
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
    # 60 VDC and 5 kVrms are volts. `ADC` and `AAC` are no amperes.
    tails = rules["units"]["suffixes"]
    units |= {u + t: units[u] for u in ("V", "A") for t in tails if u == "V" or t.upper() not in ("DC", "AC")}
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


SPELLED_SHORT_RE = re.compile(  # five kV: the sign in its own case, since `ten ma` is no unit
    rf"\b(?!(?i:one)\b)(?P<n>(?i:{_WORD})(?:[\s-](?i:{_WORD}))*)[\s-]"
    rf"(?P<u>{'|'.join(re.escape(u) for u in sorted(PACK['units'], key=len, reverse=True) if len(u) == 2)})\b"
)
PARTS = {"half": 0.5, "third": 1 / 3, "quarter": 0.25, "tenth": 0.1, "hundredth": 0.01}
PART_RE = re.compile(  # half a millimetre, a quarter of an inch
    rf"\b(?P<n>{'|'.join(PARTS)}) (?:of )?(?:an? |1 )?"
    rf"(?P<u>{'|'.join(re.escape(u) for u in sorted(PACK['units'], key=len, reverse=True) if len(u) > 1)})\b"
)
# An inch is `in` or a quote mark, which are words of their own: read after a decimal alone.
INCH_RE = re.compile(
    r"(?<![\w.,/-])(?P<n>\d*\.\d+)(?:\"|[ -]?in\b(?=\.?$|[,;.)]| (?:wide|thick|long|high|deep|round|of|"
    r"across|apart|clear|gap|ring|square|from|between)))"
)
LENGTHS = {
    "mm",
    "cm",
    "m",
    "um",
    "\u03bcm",
    "nm",
    "mil",
    "mils",
    "inch",
    "inches",
    "micron",
    "microns",
    "thou",
}
LENGTHS |= {"metres", "meters", "millimetre", "millimeter", "millimetres", "millimeters"}
MM, VOLT, CIRCUIT = "mm", "V", "circuit"  # what a value is of; CIRCUIT is a deck's: anything but a length


def dimension(unit: str) -> str:
    """What a unit measures, as far as a value of 1 sort can be mistaken for another."""
    if unit in LENGTHS:
        return MM
    if unit in ("layer", "layers"):
        return "layer"
    return VOLT if re.match(r"(?:[pnum\u03bckMG]?V|(?:milli|kilo)?volts?$)", unit) else "other"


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
    for m in [*SPELLED_RE.finditer(text), *SPELLED_SHORT_RE.finditer(text), *PART_RE.finditer(text)]:
        unit = m["u"] if m["u"] in PACK["units"] else ""
        unit = unit or next(u for u in PACK["units"] if u.lower() == m["u"].lower())
        scale = PACK["units"][unit]
        value = (PARTS[m["n"]] if m["n"] in PARTS else _spelled(m["n"])) * scale
        half = (value if m["n"] in PARTS else scale) / 2
        out.append(Hit("number", [], at + m.start(), at + m.end(), m.group(), "", value, half, unit))
    for m in INCH_RE.finditer(text):
        half = 0.5 * 10.0 ** -len(m["n"].partition(".")[2]) * 25.4
        value = float(m["n"]) * 25.4
        out.append(Hit("number", [], at + m.start(), at + m.end(), m.group(), "", value, half, "inch"))
    # A net's name is no value: 0 V, the 5 V rail.
    return [
        h
        for h in out
        if dimension(h.unit) != VOLT or (h.value and not PACK["rail_name"].search(text[h.end - at :]))
    ]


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
# A link's target, however Markdown or HTML writes it.
LINK_RE = re.compile(
    r"\]\(\s*<?([^)\s>]+)|^ {0,3}\[[^\]]+\]:\s*<?([^\s>]+)|\bhref\s*=\s*[\"']([^\"']+)", re.M | re.I
)
_TITLE = r"""\([^()"']*(?:"([^"]*)"|'([^']*)')\s*\)|\([^)]*\)"""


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

    def titled(m: re.Match) -> str:  # a link's title shows when it is pointed at
        title = m[2] or m[3] or ""
        return m[1] + (f". {title}." if title else "")

    text = _lines_kept(rf"!\[([^\]]*)\](?:{_TITLE})", lambda m: titled(m) + ".", text)
    text = _lines_kept(rf"\[([^\]]*)\](?:{_TITLE})", titled, text)
    text = _lines_kept(r"\[([^\]]+)\]\[[^\]]*\]", lambda m: m[1], text)
    text = re.sub(r"<?\bhttps?://[^\s)>\"]+>?", "", text)
    text = _lines_kept(r"</?[a-z][^<>]*>", _alt, text)

    def code(m: re.Match) -> str:
        said = m[2].strip()
        prose = " " in said and PACK["english"].search(said)
        return " " if _DROP_CODE.match(said) and not prose else m[2]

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
    titles: set[int] = field(default_factory=set)  # where a heading that promises nothing starts
    english: bool = True

    def line(self, at: int) -> int:
        marks = self.lines[max(0, bisect.bisect_right(self.starts, at) - 1)]
        return [ln for offset, ln in marks if offset <= at][-1]

    def sentence(self, at: int) -> tuple[int, int]:
        return self.sentences[max(0, bisect.bisect_right([s for s, _ in self.sentences], at) - 1)]

    def place(self, at: int) -> str:
        return self.name if self.name == BOARD_PAGE else f"{self.name}:{self.line(at)}"

    def where(self, span: tuple[int, int]) -> str:
        return f"{self.place(span[0])}: {self.text[span[0] : span[1]]}"

    def context(self, span: tuple[int, int]) -> str:
        """The sentence of a span, with the 1 before it when it starts with a pronoun: `They are bare.`"""
        whole = self.sentence(span[0])
        k = self.sentences.index(whole)
        text = self.text[whole[0] : whole[1]]
        if k and PACK["pronoun"].search(text):
            text = self.text[slice(*self.sentences[k - 1])] + " " + text
        return text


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
                prose = PACK["english"].search(line.partition("#")[0])
                out.append(("code", [(n, line if prose else _COMMAND.sub("", line))]))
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


def scan(text: str, name: str = README, project: str = "") -> Page:
    """A Markdown document read for what it promises. A heading that is `project`'s name, or 1 word, is a
    title and promises nothing."""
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
        title = kind[0] == "h" and (len(said.split()) == 1 or said.strip().lower() == project.lower())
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
                if title:
                    page.titles.add(base + at)
            at = m.end() if m else end
        page.text += said + "\n"
    for start, end in page.sentences:
        if start not in page.titles:
            _read(page, start, end)
    strange = [s for s in page.sentences if _strange(page.text[slice(*s)])]
    if len(strange) > len(page.sentences) / 2:
        page.english = False
        page.hits.clear()
        page.problems = [f"{name}: most of it is not in English, and this check reads English alone"]
    else:
        page.problems += [
            f"{page.where(s)}: this sentence is not in English, and this check reads English alone: say it "
            "in English"
            for s in strange
        ]
    return page


def _strange(said: str) -> bool:
    """Whether a sentence is in another language: 2 words or more in letters of another script, or 2 of
    another language's small words and no English one."""
    other = [c for c in said if c.isalpha() and unicodedata.name(c, "").split()[0] not in ("LATIN", "GREEK")]
    if len([c for c in other if not unicodedata.name(c, "").startswith(("OHM", "MICRO", "FEMININE"))]) > 5:
        return True
    # `no`, `a` and their like are words of both.
    english = {w.lower() for w in PACK["english"].findall(said)} - {"no", "a", "an", "in", "as", "on", "or"}
    return len(PACK["foreign"].findall(said)) > 1 and not english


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
            if len(said.split()) < word.get("min_words", 0):
                continue
            if word["id"] in ("isolated", "gap", "insulation-class") and PACK["absent"].search(before):
                continue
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
    # What a sentence of metal says is asked by its own word where it has 1.
    spoken = [
        h for h in page.hits if start <= h.start < end and h.id != "metal-named" and "isolation" in h.kinds
    ]
    if spoken:
        page.hits = [h for h in page.hits if h.start < start or h.id != "metal-named"]
    page.hits += numbers(said, start)


# ---------------------------------------------------------------- the project's files


@dataclass
class Entry:
    quote: str
    kind: str
    evidence: object
    page: str = README
    boards: list[str] = field(default_factory=list)  # the boards of a version whose checks hold it
    context: str = ""  # the quote's sentence, and the 1 before it where it is a pronoun's (Page.context)

    @property
    def about(self) -> str:
        return self.context or self.quote

    @property
    def metal(self) -> bool:
        """Whether it speaks of a hole, a screw or the metal round the board."""
        return bool(PACK["about_holes"].search(self.about))

    @property
    def open(self) -> bool:
        return self.evidence == NOT_VERIFIED


def home(project) -> Path | None:
    """The folder whose README speaks of the board: its own, or the version's over it (`v0.1/` over
    `v0.1/driver/`) when it has none. A version folder that is a board itself holds its README in its own
    run. None when no README speaks of the board."""
    folder, above = project.dir, project.dir.parent
    if readmes(folder) or (folder / FILE).is_file():
        return folder
    if VERSION_RE.match(above.name) and readmes(above):
        if not any(p for pattern in KICAD for p in above.glob(pattern)):
            return above
    return None


def readmes(folder: Path) -> list[str]:
    """The READMEs of a folder by their paths, the project's own first."""
    found = []
    for sub in README_FOLDERS:
        here = folder / sub
        names = sorted(p.name for p in here.iterdir() if p.is_file()) if here.is_dir() else []
        names = [n for n in names if README_RE.match(n) and Path(n).suffix.lower() in ("", *TEXTS)]
        names.sort(key=lambda n: (n != README, n.lower() != README.lower(), n))
        found += [f"{sub}/{n}" if sub else n for n in names]
    return found


def not_asked(project) -> str:
    """The 1 line for a project whose README is not there, and the README over it that is not read."""
    line = f"CLAIMS not asked: no README in {project.dir}"
    for folder in project.dir.parents:
        if found := readmes(folder):
            return f"{line}; {folder / found[0]} stands over it and is not read"
        if (folder / ".git").exists():
            break
    return line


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


def _of(values, dim: str) -> list[tuple[float, str]]:
    """Values with what they are of (dimension)."""
    return [(v, dim) for v in values]


def _said(text: str) -> list[tuple[float, str]]:
    """The numbers with a unit in a line another check printed."""
    return [(n.value, dimension(n.unit)) for n in numbers(_norm(text))]


def _tokens(text: str) -> set[str]:
    """The words of a text, a name such as PORT_A cut at its underscores, singular and in 1 case."""
    return {w.lower().removesuffix("s") for w in re.findall(r"[A-Za-z0-9]+", text) if len(w) > 1}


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
        if not str(e.get("line") or "").strip():
            raise Refusal(f"name the `line` of {check} that speaks of it")
        if not _tokens(str(e["line"])) & _tokens(entry.about):
            raise Refusal(f"the sentence names nothing of the line {e['line']!r}")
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


def _deck(runs: Runs, e: dict, entry: Entry, _page) -> tuple[str, list[float]]:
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
    # What the author typed as a bound is no value of the deck. The deck's own bound is 1, but not for a
    # sentence of what the board stands: the deck says that it stays under the bound, not that it bears it.
    own = (info.get("checks") or {}).get(name) or {}
    bounds = [b for b in _flat([least, most]) if b in (own.get("min"), own.get("max"))]
    fault = {h.id for h in scan(entry.about).hits} & {"fault", "protects", "survives", "rated"}
    if entry.kind in ("protection", "rating") or fault:
        bounds = []
    return said, _of([value, low, high, *bounds], CIRCUIT)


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
        values += [v for f in found for v in _said(f["text"])]
    return "; ".join(said), values


def _net(runs: Runs, e: dict, _entry, _page) -> tuple[str, list[float]]:
    said, values = [], []
    nets = runs.json("ratings.json").get("nets", {})
    for name in _names(e["net"]):
        row = nets.get(name)
        if not isinstance(row, dict) or not row.get("source"):
            raise Refusal(f"ratings.json states no net {name} with its source")
        said.append(f"{name} as ratings.json states it: {row['source']}")
        values += _of(_flat(row.get("volts")), VOLT)
    # The voltage is a statement until the parts are held to it.
    if bad := [f for f in runs.ratings() if f["status"] == "fail"]:
        raise Refusal(f"ratings.json states it and the parts do not stand it: {bad[0]['text']}")
    return "; ".join(said), values


def _on_board(runs: Runs, mpn: str) -> bool:
    listed = runs.project.dir / "parts.csv"
    rows = runs.cli.read_parts(listed) if listed.is_file() else []
    if any(r.mpn == mpn for r in rows):
        return True
    return any(mpn in p.values() for p in _symbols(runs))


def _facts(runs: Runs, e: dict, entry: Entry, _page) -> tuple[str, list[float]]:
    mpn, at = e.get("mpn"), e.get("at")
    import ratings  # tools/ratings.py: where a project's facts stand

    path, folder = (runs.project.dir / str(e["facts"])).resolve(), ratings.find_facts(runs.project.dir)
    if folder is None or path.parent != folder.resolve():
        raise Refusal(f"{e['facts']} is no file of library/facts, where `workcenter ratings` reads the facts")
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
    if not documents.known(" ".join(str(v) for v in row["source"].values()), runs.project.dir):
        raise Refusal(f"{e['facts']}: {mpn}: the source {document!r} is not held: {documents.ASK}")
    if entry.kind == "isolation":
        refs = [s.get("Reference", "") for s in _symbols(runs) if mpn in s.values()]
        if not any(re.search(rf"(?<!\w){re.escape(n)}(?!\w)", entry.about) for n in (mpn, *refs) if n):
            raise Refusal(
                f"the sentence names neither {mpn} nor its reference, and its evidence is that part"
            )
    pages = ", ".join(str(p) for p in page) if isinstance(page, list) else page
    return f"{mpn} {at} = {json.dumps(value)}: {document}, page {pages}", _flat(value)


def _stated(runs: Runs, e: dict, _entry, _page) -> tuple[str, list[float]]:
    if not e.get("at"):
        raise Refusal("a stated value names its place in the file, `at`")
    if os.path.normpath(str(e["stated"])).replace(os.sep, "/") not in STATED:
        raise Refusal(f"no check of Via reads {e['stated']}: a stated value stands in {', '.join(STATED)}")
    value, way = _walk(runs.json(e["stated"]), e["at"])
    source = next((d["source"] for d in reversed(way) if d.get("source")), None)
    if not source:
        raise Refusal(f"{e['stated']}: {e['at']} has no source")
    return f"{e['stated']} {e['at']} = {json.dumps(value)}: {source}", _flat(value)


HOLE_REF_RE = re.compile(
    r"(?<![\w@])((?:H|MH|MTG|HOLE)\d+)(?:\s*(?:-|to|through|\.\.+)\s*((?:H|MH|MTG|HOLE)?\d+))?"
)


def _refs_said(text: str, known: list[str]) -> set[str]:
    """The holes a sentence names: H1, each of `H1 to H4`, and any other reference the board has a hole of."""
    out = {r for r in known if re.search(rf"(?<!\w){re.escape(r)}(?!\w)", text)}
    for m in HOLE_REF_RE.finditer(text):
        out.add(m[1])
        if m[2]:
            head, first = re.match(r"(\D+)(\d+)", m[1]).groups()
            out |= {f"{head}{k}" for k in range(int(first), int(re.sub(r"\D", "", m[2])) + 1)}
    return out


def _holes_asked(about: str, found: dict[str, dict]) -> set[str]:
    """The holes a sentence speaks of, or a Refusal when it counts another number of them. A plural, `any
    screw` and `no screw` mean every hole a screw goes through."""
    named = _refs_said(about, list(found))
    every = set(found) if PACK["every_hole"].search(about) else set()
    counted = re.search(
        rf"(?<![\w.])(\d+|{_WORD})\s+(?:(?!mm\b|mil\b|of\b)[\w-]+ ){{0,3}}?"
        r"(?:holes|screws|standoffs|bolts|fasteners)\b",
        about,
        re.I,
    )
    if counted:
        count = int(counted[1]) if counted[1].isdigit() else int(_spelled(counted[1]))
        if count != len(named or found):
            raise Refusal(
                f"the sentence says {counted[0]!r} and the drc gate measured {len(named or found)}: "
                f"{', '.join(sorted(named or found)) or 'none'}"
            )
    return named | every


def _hole(runs: Runs, e: dict, entry: Entry, page: Page) -> tuple[str, list[float]]:
    asked = _names(e["hole"])
    if not entry.metal:
        raise Refusal("the sentence speaks of no hole, screw or cabinet, and its evidence is a mounting hole")
    # A sentence says the metal is kept off the copper, or that it is tied to it: mounting.json's bond says
    # which is so, and an entry of another kind does not get past it.
    ids = {h.id for h in scan(entry.about).hits}
    apart = entry.kind == "isolation" or bool(ids & APART)
    tied = not apart and "metal-and-copper" in ids and entry.kind != "number"
    result = runs.gate("drc")
    found = {h["ref"]: h for h in (result.details.get("holes") or {}).get("holes", []) if h["mounting"]}
    if left := sorted(_holes_asked(entry.about, found) - set(asked)):
        raise Refusal(f"the sentence speaks of {', '.join(left)}, which its evidence leaves out")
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
        bond = h.get("bond") or (named.get(h.get("key") or ref) or {}).get("bond")
        if apart and bond != "none":
            raise Refusal(
                f"hole {ref} is bonded to {bond or 'nothing mounting.json names'}: it is not isolated"
            )
        if tied and (not bond or bond == "none" or bond.lstrip("/") not in entry.about):
            raise Refusal(
                f"hole {ref} has the bond {bond} and the sentence does not name that net: a sentence of "
                "copper kept off a hole is a claim of isolation"
            )
        near = {ly: v["least"] for ly, v in h["layers"].items() if v["least"] is not None}
        least = f"nearest copper {min(near.values()):.3f} mm" if near else "no copper near"
        said.append(f"{ref} held, {least}" + (f", bonded to {bond}" if bond and bond != "none" else ""))
        values += [*h["drill"], *near.values(), *(v["limit"] for v in h["layers"].values())]
        values += (h.get("bearing") or {}).values()
    return "drc holes: " + ", ".join(said), _of(values, MM)


def _speaks_of(barrier: dict, name: str, entry: Entry, nets: list[str]) -> str:
    """Why a barrier is not the 1 a sentence speaks of, or "": it has the chassis when the sentence names
    metal, every net the sentence names is in 1 of its groups, and the 2 share a word at least."""
    if entry.metal and not barrier.get("chassis"):
        return "the sentence speaks of a hole, a screw or the metal round the board, and it has no chassis"
    groups = {n for side in (barrier.get("nets") or {}).values() for n in side}
    outside = [
        n
        for n in nets
        if len(n) > 1 and n not in groups and re.search(rf"(?<!\w){re.escape(n)}(?!\w)", entry.about)
    ]
    if outside:
        return f"the sentence names {', '.join(outside)}, which is in neither of its groups"
    words = _tokens(entry.about)
    if words & {"main", "line", "live"}:  # 1 thing by 3 names
        words |= {"main", "line", "live"}
    if re.search(r"\b(?:0 ?V|grounds?)\b", entry.about, re.I):
        if any("GND" in n.upper() for n in groups):
            return ""
        if groups:
            return "the sentence speaks of a 0 V or a ground, and neither of its groups holds a net called so"
    if entry.metal:
        return ""  # the chassis
    parts = {*groups, *barrier.get("bridges", [])}
    if not words & (_tokens(name) | {t for p in parts for t in _tokens(p)}):
        return "the sentence names none of its nets, its parts or the words of its name"
    return ""


def _barrier(runs: Runs, e: dict, entry: Entry, _page) -> tuple[str, list[float]]:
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
        if why := _speaks_of(barrier, name, entry, found.get("nets", [])):
            raise Refusal(f"barrier {name!r} is not what the sentence speaks of: {why}")
        said += [ln for ln in found["lines"] if ln.startswith(f"isolation {name}: held")]
        values += _of(barrier["asked"], MM) + _of(barrier.get("volts", []), VOLT)
        values += _of([v["least"] for v in barrier["layers"].values() if v["least"] is not None], MM)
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
    values = [(have[n], "layer" if n == "layers" else MM) for n in names]
    return "the board: " + ", ".join(f"{n} {have[n]:g}" for n in names), values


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
        values += _said(inline(row))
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
    return f"{e['firmware']} tests: {line}", _said(line)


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
        values += _said(str(row.get("value", "")))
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


def measured_apart(entry: Entry, forms: list[str]) -> None:
    """A Refusal when an entry holds a sentence of isolation by a check that measured none. The author picks
    the kind, so the sentence's own words decide: that copper and metal, or a ground, stand apart."""
    ids = {h.id for h in scan(entry.about).hits}
    if entry.kind != "isolation" and not (ids & STANDS_APART):
        return
    if entry.metal:
        takes, what = ["hole", "barrier", "record"], "a hole, a screw or the metal round the board"
    elif PACK["about_copper"].search(entry.about) or entry.kind == "isolation":
        takes, what = PACK["kinds"]["isolation"]["evidence"], "copper kept off something"
    else:
        return
    if not set(forms) & set(takes):
        raise Refusal(
            f"the sentence speaks of {what}, and {', '.join(forms)} measured none: name 1 of "
            f"{', '.join(takes)}"
        )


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
    main: str = README  # the README's own name
    unread: list[str] = field(default_factory=list)  # the documents of the project nothing here read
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


def _held_elsewhere(path: str) -> bool:
    """A document another command writes or holds: the contents `docs` writes, the verification package."""
    parts = Path(path).parts
    return path == "CONTENTS.md" or parts[0] == "verification" or bool(set(parts) & set(NOT_OURS))


def _pages(folder: Path, documents: list[str], project: str) -> tuple[list[Page], list[str], list[str]]:
    """(the README, each other README and document of the project it links, and each document claims.json
    names; the lines of what is not there; the documents of the project that were not read)."""
    main, *others = readmes(folder)
    text = (folder / main).read_text(encoding="utf-8")
    linked = []
    for found in LINK_RE.findall(re.sub(r"<!--.*?-->", "", text, flags=re.S)):
        target = html.unescape(next(t for t in found if t)).split("#")[0].split("?")[0]
        path = os.path.normpath(os.path.join(os.path.dirname(main), target)).replace(os.sep, "/")
        inside = target and "://" not in target and not path.startswith(("..", "/"))
        if inside and Path(path).suffix.lower() in TEXTS and (folder / path).is_file():
            if not _held_elsewhere(path):
                linked.append(path)
    pages, problems = [scan(text, main, project)], []
    for name in dict.fromkeys([*others, *linked, *documents]):
        if name == main:
            continue
        if (folder / name).is_file():
            page = scan((folder / name).read_text(encoding="utf-8"), name, project)
            # A README's translation is no text this check can hold: it is named, as a document not read.
            if page.english or name in documents:
                pages.append(page)
        else:
            problems.append(f"{FILE}: documents names {name}, which is not there")
    read, unread = {p.name for p in pages}, []
    for here, below, files in os.walk(folder):
        below[:] = sorted(d for d in below if d not in NOT_OURS and (d == ".github" or not d.startswith(".")))
        for name in sorted(files):
            path = os.path.relpath(os.path.join(here, name), folder).replace(os.sep, "/")
            if Path(name).suffix.lower() in TEXTS and path not in read | {REPORT}:
                unread.append(path)
    return pages, problems, sorted(unread)


def board_page(project) -> Page | None:
    """What is printed on the board, and its title block, as a document: 1 sentence a text. A number is
    taken for a net's name (`5V` by a pin) but where a word of the text makes a limit of it."""
    if not project.pcb:
        return None
    root = kicadgen.parse(project.pcb.read_text(encoding="utf-8"))
    said = [str(n[1]) for n in kicadgen.children(root, "gr_text") if len(n) > 1]
    said += [str(n[1]) for n in kicadgen.children(root, "gr_text_box") if len(n) > 1]
    for fp in kicadgen.children(root, "footprint"):
        said += [str(n[2]) for n in kicadgen.children(fp, "fp_text") if len(n) > 2 and n[1] == "user"]
    block = kicadgen.child(root, "title_block")
    for row in block[1:] if block is not None else ():
        if isinstance(row, list) and row[0] in ("title", "company", "comment"):
            said.append(str(row[-1]))
    page = Page(BOARD_PAGE)
    for n, text in enumerate(dict.fromkeys(" ".join(_norm(t).split()) for t in said if "${" not in t), 1):
        if not text or text.lower() == project.name.lower():
            continue
        start = len(page.text)
        page.starts.append(start)
        page.lines.append([(start, n)])
        page.sentences.append((start, start + len(text)))
        page.text += text + "\n"
        _read(page, start, start + len(text))
        words = [h for h in page.hits if h.start >= start and h.id != "number"]
        if not words and not PACK["limit"].search(text):
            page.hits = [h for h in page.hits if h.start < start]
    return page


def _value_held(hit: Hit, values: list) -> bool:
    room = hit.half * 1.0001 + 1e-15
    scale = 100 if hit.unit in ("%", "percent") else 1
    dim = dimension(hit.unit)
    asked = [hit.value, hit.value * 1000] if hit.unit == "K" else [hit.value]  # 10 K is a resistor too
    for held in values:
        value, of = held if isinstance(held, tuple) else (held, "")
        if of and of != dim and not (of == CIRCUIT and dim not in (MM, "layer")):
            continue
        if any(abs(value - a) <= room or abs(value * scale - a) <= room for a in asked):
            return True
    return False


CLAUSE_RE = re.compile(r"[,;:()]| - |\b(?:but|though|although|while|whereas|however)\b", re.I)
OF_IT_RE = re.compile(
    r"^\W*(?:and |but )?(?:which|this|that|it|these|those|they|all of (?:this|it|them)|both)?\W*"
    r"(?:is|are|was|were|has|have)?\W*$",
    re.I,
)


def _says_unverified(page: Page, span: tuple[int, int], hits: list[Hit]) -> bool:
    """Whether a sentence says of its own claim that nothing verified it: in the clause that makes the
    claim, or in 1 that points back at it (`..., which is not verified`). `The paint is not checked` in
    another clause says nothing of the claim."""
    said = page.text[span[0] : span[1]]
    cuts = [0, *(m.start() for m in CLAUSE_RE.finditer(said)), len(said)]
    clauses = list(zip(cuts, cuts[1:], strict=False))
    marks = [m for m in PACK["not_verified"].finditer(said)]
    for m in marks:
        a, b = next((a, b) for a, b in clauses if a <= m.start() < b)
        # The words themselves (`verified`) are a hit, and make no claim.
        inside = [
            h for h in hits if a <= h.start - span[0] < b and not m.start() <= h.start - span[0] < m.end()
        ]
        if inside or OF_IT_RE.match(CLAUSE_RE.sub("", said[a : m.start()], count=1)):
            return True
    return False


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
        if not readmes(folder):
            raise Refusal(f"{FILE} is there and no {README}: nothing says what it quotes")
        got.main = readmes(folder)[0]
        added, entries = read_file(folder / FILE) if (folder / FILE).is_file() else ([], [])
        pages, problems, got.unread = _pages(folder, added, project.name)
        record = read_record(folder / RECORD_FILE)
        if drawn := board_page(project):
            runs.read.add(project.pcb)
            pages.append(drawn)
    except (Refusal, OSError, UnicodeDecodeError) as exc:
        got.failures.append(str(exc))
        _note(got, project.dir, pages, runs)
        return got
    got.failures += _status(pages[0], record) + problems + [p for page in pages for p in page.problems]
    by_name = {README: pages[0], **{p.name: p for p in pages}}
    placed: list[tuple[Entry, Page, list[tuple[int, int]]]] = []
    for i, entry in enumerate(entries, 1):
        page = by_name.get(entry.page)
        try:
            if page is None:
                raise Refusal(f"{entry.page} is no document of the project: link it, or name it in documents")
            if page.name == BOARD_PAGE and board and entry.boards and board not in entry.boards:
                continue  # a text of another board of the version
            spans = _spans(page, entry.quote)
            entry.context = page.context(spans[0])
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
                if not _says_unverified(page, s, [h for h in page.hits if s[0] <= h.start < s[1]])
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
            measured_apart(entry, forms)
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
            f"no {FILE} beside {os.path.relpath(folder / got.main, project.dir).replace(os.sep, '/')}: "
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
        for row in got.claims:  # a check that ran shows no bench: the sentence is open, whatever it said
            if row["in"] in (page.name, README) and row["quote"] in page.text[span[0] : span[1]]:
                row["held"] = False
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
        got.failures.append(f"{page.place(span[0])}: {words} {why}: {page.text[span[0] : span[1]]}")
        left = hits
        while left:
            kind = next((k for k in left[0].kinds), "number")
            row = {"quote": page.text[span[0] : span[1]], "kind": kind, "evidence": FILL}
            row |= {} if page.name == got.main else {"in": page.name}
            if row not in got.init:
                got.init.append(row)
            left = [h for h in left if h.kinds and kind not in h.kinds]


def _sha(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest() if path.is_file() else ""


def _note(got: Verdict, folder: Path, pages: list[Page], runs: Runs) -> None:
    """The files the verdict rests on by hash, "" for one that is not there: `next` reads them. Each path is
    from the board's `folder`."""
    assert got.home
    names = [p.name for p in pages if p.name != BOARD_PAGE]
    files = [got.home / n for n in dict.fromkeys((got.main, FILE, RECORD_FILE, *names))]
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
    """The block of docs/gates.md: every sentence no check stands behind, then each other sentence beside
    the check its author named and what that said, and the documents nothing read."""

    def cell(text: object) -> str:
        return " ".join(str(text).split()).replace("|", "\\|")

    out = [f"- {line}" for line in got.not_verified] or ["No sentence is entered as not verified."]
    rows = [row for row in got.claims if row["held"]]
    if rows:
        out += [
            "",
            "Each other sentence that promises something, beside the check its author named for it and what "
            "that check said. That the 2 speak of the same thing is for a reader to judge: no program did.",
            "",
            "| Sentence | Check | What it said |",
            "|---|---|---|",
            *(
                f"| {cell(r['quote'])} | `{cell(json.dumps(r['evidence']))}` | {cell(r['said'])} |"
                for r in rows
            ),
        ]
    if got.unread:
        out += ["", f"Not read: {', '.join(got.unread)}."]
    return "\n".join(out)


def pairs(got: Verdict) -> list[str]:
    """Each sentence a check was taken for, beside what the check said, as `gates` prints them, and the
    documents nothing read."""
    out = [f"{' '.join(row['quote'].split())} = {row['said']}" for row in got.claims if row["held"]]
    if got.unread:
        more = f" and {len(got.unread) - 8} more" if got.unread[8:] else ""
        out.append(f"not read: {', '.join(got.unread[:8])}{more}: link a document, or name it in `documents`")
    return out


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
        if got.unread:
            print(pairs(got)[-1])
    if not got.asked:
        print(not_asked(project))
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
