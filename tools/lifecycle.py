"""lifecycle — no part its maker has ended or warns against for new designs (check part-lifecycle).

`workcenter lifecycle <project>` reads the fitted parts from the schematic, each part's number from the
parts file (or a symbol's MPN field, or an IC's Value), and what the maker says of it from 2 places:

    lifecycle.csv           a reading of the maker's page or notice: 1 row per part number and page, beside
                            the parts file or in a library/ folder at or above the project
    library/sources.csv     the datasheets and pages `workcenter fetch` kept: each file there is read

`workcenter lifecycle <project> --read <MPN> --url <page>` asks the maker's page once under Via's own
name, reads its status, keeps the file and writes the row. `workcenter gates` and `next` read the files
and ask nobody; `--again` asks each row's page once more and judges what it says now.

The maker's own words decide (rules/lifecycle/statuses.json, each class with its document). Obsolete, last
time buy or not recommended for new designs fails, whatever else is said of the part: the worst reading
stands. A part with no reading is not judged, which fails under --strict. A kept file is read again at
each run, so a row that says other than its file does not hide it; a row whose file is not here is taken
at its word, and the line counts it. A datasheet with no such word on its front page is counted by itself.

Standard library only, as the CLI is; `pdftotext` reads a PDF, and without it a PDF judges nothing.
"""

from __future__ import annotations

import contextlib
import csv
import functools
import hashlib
import html
import io
import json
import re
import urllib.parse
from dataclasses import dataclass, field
from pathlib import Path

import clock
import hostos
import kicadgen
import ratings

CHECK = "part-lifecycle"
RULES = Path(__file__).resolve().parents[1] / "rules" / "lifecycle" / "statuses.json"
ROWS = "lifecycle.csv"
HEADER = ("MPN", "Names", "Status", "Words", "URL", "File", "SHA256", "Read")
NONE = "none stated"  # a datasheet whose front page carries no word of a class that fails
MPN_FIELDS = ("MPN", "MANUFACTURERPARTNUMBER", "MANUFACTURERPN", "MFRPN", "MFRPARTNUMBER", "PARTNUMBER")
# The kinds of part that have a maker's number of their own on any board: a Value alone is not enough for
# a resistor, and is the number for these.
NUMBERED_RE = re.compile(r"(?:U|IC|Q|D|K|Y|X|M|PS)\d")
BLOCK_RE = re.compile(r"(?i)</?(?:p|div|br|tr|li|h[1-6]|table|section|dt|dd|title)\b[^>]*>")
DAY_RE = re.compile(r"\d{4}-\d{2}-\d{2}")


def plain(number: str) -> str:
    """A part number for comparing: letters and digits, upper case."""
    return re.sub(r"[^A-Z0-9]", "", number.upper())


# ---------------------------------------------------------------- the words


@functools.cache
def rules() -> dict:
    return json.loads(RULES.read_text(encoding="utf-8"))


def class_of(status: str) -> dict:
    return next((c for c in rules()["classes"] if c["status"] == status), {})


def fails(status: str) -> bool:
    return bool(class_of(status).get("fails"))


def _word_re(word: str) -> str:
    # `End-of-Life Vehicle` is the EU's directive 2000/53/EC, which passives' datasheets name on page 1.
    text = r"[\s-]+".join(re.escape(w) for w in re.split(r"[\s-]+", word))
    text = f"(?-i:{text})" if word.isupper() else text
    return rf"(?<![A-Za-z]){text}s?(?![A-Za-z])(?!\s+vehicle)"


@functools.cache
def _words() -> list[tuple[re.Pattern, str]]:
    """Each word of the rules with its class, the longest first: `pre mass production` is no `mass
    production`, and `to be discontinued` is no `discontinued`."""
    pairs = [(w, c["status"]) for c in rules()["classes"] for w in c["words"]]
    return [(re.compile(_word_re(w), re.I), s) for w, s in sorted(pairs, key=lambda p: -len(p[0]))]


@functools.cache
def _warning_re() -> re.Pattern:
    words = sorted((w for c in rules()["classes"] if c["fails"] for w in c["words"]), key=len, reverse=True)
    return re.compile("|".join(map(_word_re, words)), re.I)


def classify(words: str) -> str:
    """The class of a maker's status words, '' when no word of the rules stands in them. Where 2 stand,
    the one that fails counts."""
    left, found = words, []
    for pattern, status in _words():
        if pattern.search(left):
            found.append(status)
            left = pattern.sub(" ", left)
    order = [c["status"] for c in rules()["classes"]]
    return min(found, key=order.index) if found else ""


# ---------------------------------------------------------------- a document


@dataclass
class Said:
    """What 1 document says of 1 part: the class ('' when it judges nothing, and `words` says why)."""

    status: str
    words: str


def _spoken_of(line: str, start: int, number: str) -> bool:
    """Whether a warning on a line is about `number`: a line that names another part of the family
    (`ESP32-S3R8V - End of life`) speaks of that part, and a line that names none of the document."""
    asked = plain(number)
    before, after = [
        [
            plain(t)
            for t in re.findall(r"[A-Za-z0-9][A-Za-z0-9.()/-]{3,}", text)
            if re.search(r"\d", t) and plain(t)[:3] == asked[:3]
        ]
        for text in (line[:start], line[start:])
    ]
    named = before or after[:1]
    return not named or any(asked.startswith(t) for t in named)


def _warnings(text: str, number: str) -> Said | None:
    found = []
    for m in _warning_re().finditer(text):
        start = text.rfind("\n", 0, m.start()) + 1
        end = text.find("\n", m.end())
        line = text[start : end if end >= 0 else len(text)]
        if _spoken_of(line, m.start() - start, number):
            found.append(Said(classify(m.group(0)), " ".join(line.split())[:200]))
    order = [c["status"] for c in rules()["classes"]]
    return min(found, key=lambda s: order.index(s.status)) if found else None


def _pdf_text(cli, path: Path, *args: str) -> str | None:
    if not cli.shutil.which("pdftotext"):
        return None
    proc = cli.run(["pdftotext", "-q", *args, path, "-"], timeout=120)
    return proc.stdout if proc.returncode == 0 else ""


def read_pdf(cli, path: Path, number: str) -> Said:
    """A datasheet or a notice: its table of order numbers where the maker prints one, then its front
    page. No warning there is `none stated`, which is not the maker's word that the part is active."""
    front = _pdf_text(cli, path, "-l", "1")
    if front is None:
        return Said("", "pdftotext is not installed, and it reads a PDF")
    if not front.strip():
        return Said("", "its front page holds no text (a scan): read the maker's product page")
    warned = _warnings(front, number)
    # Texas Instruments ends its datasheets with each order number's status (`BQ21040DBVR  Active`).
    row = re.compile(rf"(?m)^\s*{re.escape(number)}\s+([A-Za-z][A-Za-z -]*?)(?:\s{{2,}}|$)")
    found = [m.group(1) for m in row.finditer(_pdf_text(cli, path, "-layout") or "") if classify(m.group(1))]
    if found and (warned is None or fails(classify(found[0]))):
        return Said(classify(found[0]), f"{number} {found[0]}")
    return warned or Said(NONE, "")


def read_page(body: str, url: str, number: str) -> Said:
    """A web page: the maker's own status field where the rules know it, else a `Status` label or a
    warning in the page's text. A page that says none judges nothing: a script may have drawn it."""
    host = (urllib.parse.urlsplit(url).hostname or "").lower()
    known = next((p for p in rules()["pages"] if host == p["host"] or host.endswith("." + p["host"])), None)
    if known:
        # Elsewhere on such a page stand the statuses of the parts the maker offers beside this one.
        part, status = re.search(known["part"], body), re.search(known["status"], body)
        if part and status:
            named = html.unescape(part.group(1)).strip()
            if not plain(named) or not plain(number).startswith(plain(named)):
                return Said("", f"the page is of {named}, not of {number}")
            words = " ".join(html.unescape(status.group(1)).split())
            return Said(classify(words), words)
        return Said("", f"no status stands where {known['host']} writes it: read its datasheet instead")
    text = re.sub(r"(?is)<(script|style)\b.*?</\1>|<!--.*?-->", " ", body)
    text = html.unescape(re.sub(r"<[^>]+>", " ", BLOCK_RE.sub("\n", text)))
    warned = _warnings(text, number)
    if warned:
        return warned
    for label in re.finditer(r"(?i)\bstatus\s*:?\s*", text):
        word = next((m for p, _ in _words() if (m := p.match(text, label.end()))), None)
        if word:
            return Said(classify(word.group(0)), " ".join(word.group(0).split()))
    return Said("", "the page's text names no status: read another page of the maker, or its datasheet")


def names_part(text: str, names: str) -> bool:
    return bool(plain(names)) and plain(names) in plain(text)


def coded_by(url: str, number: str) -> str:
    """The maker's part-number rule (rules/bom/part-numbers.json, which EXPORT reads a number by) whose
    document stands at `url` and which reads `number`: its id, '' when none. A drawing that prints a
    number's coding and no whole number speaks of the numbers that coding makes, and of no other."""
    root = RULES.parents[1]
    index = json.loads((root / "references" / "index.json").read_text(encoding="utf-8"))["documents"]
    here = {d["id"] for d in index if d.get("url") == url}
    for series in json.loads((root / "bom" / "part-numbers.json").read_text(encoding="utf-8"))["series"]:
        if series["document"] in here and re.fullmatch(series["number"], number):
            return series["id"]
    return ""


def read_file(cli, path: Path, url: str, number: str, names: str = "") -> Said:
    """What a kept file says of a part. With `names`, the file must print that text, or be the document
    whose own coding makes the number (coded_by)."""
    head = path.read_bytes()[:5]
    if head == b"%PDF-":
        if names and not names_part(_pdf_text(cli, path) or "", names) and not coded_by(url, number):
            return Said("", f"the document does not print {names}")
        return read_pdf(cli, path, number)
    body = path.read_text(encoding="utf-8", errors="replace")
    if names and not names_part(html.unescape(re.sub(r"<[^>]+>", " ", body)), names):
        return Said("", f"the page does not print {names}")
    return read_page(body, url, number)


# ---------------------------------------------------------------- the rows


@dataclass
class Reading:
    """1 reading of a maker's document for a part number, or for each that starts with it (`*`)."""

    mpn: str
    names: str
    status: str
    words: str
    url: str
    file: str
    sha256: str
    read: str
    where: str  # file:line
    folder: Path

    def of(self, number: str) -> bool:
        if self.mpn.endswith("*"):
            return plain(number).startswith(plain(self.mpn))
        return plain(number) == plain(self.mpn)


def row_wrong(r: Reading) -> str:
    """Why a row is no reading: '' for a sound one."""
    if not plain(r.mpn) or not plain(r.names):
        return "MPN and Names are asked (Names: the text by which the document names the part)"
    if not re.search(r"\d", r.names) and (r.mpn.endswith("*") or plain(r.names) != plain(r.mpn)):
        return f"Names {r.names!r} holds no digit: a name that short stands on many makers' pages"
    if not plain(r.mpn).startswith(plain(r.names)):
        return f"Names {r.names!r} does not start {r.mpn}: the document is of another part"
    parts = urllib.parse.urlsplit(r.url)
    if parts.scheme not in ("http", "https") or not parts.hostname:
        return "no URL of the maker's page"
    host = parts.hostname.lower()
    if any(host == s or host.endswith("." + s) for s in rules()["sellers"]["hosts"]):
        return f"{host} is a seller, and its word is not the maker's: read the maker's own page"
    if not DAY_RE.fullmatch(r.read):
        return "Read is no date (YYYY-MM-DD)"
    if r.status == NONE:
        return ""
    if not class_of(r.status):
        known = ", ".join([c["status"] for c in rules()["classes"]] + [NONE])
        return f"Status {r.status!r} is not 1 of {known}"
    if classify(r.words) != r.status:
        return f"Words {r.words!r} say {classify(r.words) or 'no status'}, and Status says {r.status}"
    return ""


def read_rows(path: Path) -> list[Reading]:
    with path.open(encoding="utf-8", newline="") as fh:
        reader = csv.DictReader(fh)
        missing = [c for c in HEADER if c not in (reader.fieldnames or [])]
        if missing:
            raise ValueError(f"{path}: no column {', '.join(missing)}")
        out = []
        for raw in reader:
            where = f"{path.name}:{reader.line_num}"
            if None in raw or None in raw.values():
                raise ValueError(f"{where}: the row has not the header's {len(reader.fieldnames)} fields")
            cells = [raw[c].strip() for c in HEADER]
            out.append(Reading(*cells, where, path.parent))
        return out


def row_files(start: Path) -> list[Path]:
    """Each lifecycle.csv of a project: its own, then each library's at or above it, to the repository."""
    out = [start / ROWS] if (start / ROWS).is_file() else []
    for d in (start, *start.parents):
        if (d / "library" / ROWS).is_file():
            out.append(d / "library" / ROWS)
        if (d / ".git").exists():
            break
    return out


# ---------------------------------------------------------------- the board's parts


@dataclass
class Fitted:
    ref: str
    value: str
    footprint: str
    fields: list[str]  # the part numbers of the symbol's own fields
    in_bom: bool
    dnp: bool


def _props(symbol: list) -> dict[str, str]:
    return {str(n[1]): str(n[2]) for n in symbol if isinstance(n, list) and n[0] == "property"}


def _flag(symbol: list, name: str, default: bool) -> bool:
    return next((str(n[1]) == "yes" for n in symbol if isinstance(n, list) and n[0] == name), default)


def read_schematic(path: Path, seen: set[Path] | None = None) -> dict[str, Fitted]:
    """The parts of a schematic and its sheets by reference, read from the files: no engine starts. A
    sheet used 2 times gives each symbol a reference per use (its `instances`)."""
    seen = set() if seen is None else seen
    if path.resolve() in seen or not path.is_file():
        return {}
    seen.add(path.resolve())
    out: dict[str, Fitted] = {}
    text = path.read_text(encoding="utf-8")
    for node in kicadgen.parse(text) if text.strip() else []:
        if not isinstance(node, list) or not node:
            continue
        if node[0] == "sheet":
            props = _props(node)
            name = props.get("Sheetfile") or props.get("Sheet file")
            if name:
                out |= read_schematic(path.parent / name, seen)
        elif node[0] == "symbol":
            props = _props(node)
            numbers = [v.strip() for k, v in props.items() if plain(k) in MPN_FIELDS and v.strip(" ~")]
            refs = {props.get("Reference", "")} | set(_instance_refs(node))
            for ref in refs:
                if ref and not ref.startswith("#") and re.search(r"\d", ref):
                    out[ref] = Fitted(
                        ref,
                        props.get("Value", "").strip(),
                        props.get("Footprint", "").strip(),
                        numbers,
                        _flag(node, "in_bom", True),
                        _flag(node, "dnp", False),
                    )
    return out


def _instance_refs(symbol: list):
    for node in symbol:
        if isinstance(node, list) and node and node[0] == "reference":
            yield str(node[1])
        elif isinstance(node, list) and node and node[0] in ("instances", "project", "path"):
            yield from _instance_refs(node)


# ---------------------------------------------------------------- the judgement


@dataclass
class Lives:
    """The judgement of 1 project, which `lifecycle`, `gates` and `next` all read."""

    asked: bool
    failures: list[str] = field(default_factory=list)
    unjudged: list[str] = field(default_factory=list)
    risks: list[str] = field(default_factory=list)
    notes: list[str] = field(default_factory=list)
    active: int = 0  # part numbers their maker calls active
    silent: int = 0  # part numbers held by a datasheet that carries no warning, and no more
    on_word: int = 0  # of those, the ones held by rows whose file is not here
    numbers: list[str] = field(default_factory=list)

    @property
    def held(self) -> bool:
        return self.asked and not self.failures and not self.unjudged

    def verdict(self) -> str:
        if self.failures:
            more = f", {len(self.unjudged)} not judged" if self.unjudged else ""
            return f"LIFECYCLE NOT HELD ({len(self.failures)} fail{more})"
        if self.unjudged:
            return f"LIFECYCLE NOT JUDGED ({len(self.unjudged)} not judged)"
        return "LIFECYCLE HELD" if self.asked else "LIFECYCLE NOT ASKED"

    def line(self, project: str) -> str:
        """The line `gates` prints above its verdict."""
        if not self.asked:
            return (
                "LIFECYCLE not asked for: no part has a part number, and no part is an IC or a semiconductor"
            )
        if self.failures:
            more = f" (and {len(self.failures) - 1} more)" if len(self.failures) > 1 else ""
            return f"LIFECYCLE not held: {self.failures[0]}{more} (workcenter lifecycle {project})"
        if self.unjudged:
            return (
                f"LIFECYCLE not judged: {len(self.unjudged)} without their maker's word, the first "
                f"{self.unjudged[0]} (workcenter lifecycle {project})"
            )
        return f"LIFECYCLE held: {self.counts()}"

    def counts(self) -> str:
        said = f"{self.active} active by the maker's word, {self.silent} by a datasheet with no warning"
        if self.on_word:
            said += f"; {self.on_word} by a row whose page is not here"
        return said + (f"; {len(self.risks)} with no second source named" if self.risks else "")


@dataclass
class Evidence:
    said: Said
    url: str
    read: str
    here: bool  # the file was read in this run


def evidence_of(cli, number: str, rows: list[Reading], sources: list, library: Path | None, fetched=None):
    """Every reading that speaks of a part number, and why each other row judges nothing."""
    found: list[Evidence] = []
    why: list[str] = []
    for r in rows:
        if not r.of(number):
            continue
        wrong = row_wrong(r)
        if wrong:
            why.append(f"{r.where}: {wrong}")
            continue
        path = fetched(r) if fetched else (r.folder / r.file if r.file else None)
        if isinstance(path, str):
            why.append(f"{r.where}: {path}")
            continue
        if path is None:
            found.append(Evidence(Said(r.status, r.words), r.url, r.read, False))
            continue
        # The row's own word counts beside its file's where it is the worse of the 2.
        if fails(r.status):
            found.append(Evidence(Said(r.status, r.words), r.url, r.read, False))
        if not path.is_file():
            why.append(f"{r.where}: {r.file} is not here")
            continue
        if not fetched and hashlib.sha256(path.read_bytes()).hexdigest() != r.sha256.lower():
            why.append(f"{r.where}: {r.file} is not the file the row was read from (its SHA256 differs)")
        said = read_file(cli, path, r.url, number, r.names)
        if said.status:
            day = clock.wall_today().isoformat() if fetched else r.read
            found.append(Evidence(said, r.url, day, True))
        else:
            why.append(f"{r.where}: {said.words}")
    silent: list[str] = []
    for s in sources:
        if s.kind not in ("datasheet", "page") or not s.file or plain(s.mpn) != plain(number):
            continue
        path = library / s.file
        if path.is_file():
            said = read_file(cli, path, s.url, number)
            if said.status:
                found.append(Evidence(said, s.url, s.checked, True))
            else:
                silent.append(f"{s.source}: {said.words}")
    # A kept datasheet that judges nothing asks for a row, and speaks against none that is there.
    return found, why or ([] if found else silent)


def judge(cli, project, parts: list[Path] | None = None, fetched=None) -> Lives:
    """The project's parts against their makers' words. Raises ValueError for a file that is not as its
    reader asks."""
    if not project.sch:
        return Lives(False)
    fitted = read_schematic(project.sch)
    files = parts if parts is not None else ratings.parts_files(project.dir)
    rows = [r for p in files for r in cli.read_parts(p)]
    readings = [r for p in row_files(project.dir) for r in read_rows(p)]
    sources_csv = cli.find_sources(project.dir)
    sources = cli.read_sources(sources_csv) if sources_csv else []
    library = sources_csv.parent if sources_csv else None

    @functools.cache
    def evidence(number: str):
        return evidence_of(cli, number, readings, sources, library, fetched)

    lives = Lives(False)
    lines: dict[str, list[str]] = {}  # part number -> refs
    second: dict[str, tuple[str, ...]] = {}
    unnumbered: list[str] = []
    nameless: dict[str, list[str]] = {}  # an IC's or a semiconductor's Value that is no number -> refs
    for ref in sorted(fitted, key=_natural):
        part = fitted[ref]
        row = next(
            (r for r in rows if r.footprint and (r.value, r.footprint) == (part.value, part.footprint)), None
        )
        numbers = list(part.fields)
        if row and row.buys and row.mpn:
            numbers.append(row.mpn)
            second[row.mpn] = row.alternates
        elif not numbers and not (row and not row.buys) and NUMBERED_RE.match(ref):
            if re.fullmatch(r"(?!.*\d[kM]?Hz)(?=.*[A-Za-z])(?=.*\d)\S{4,}", part.value):
                numbers.append(part.value)
            elif not part.dnp:
                nameless.setdefault(part.value, []).append(ref)
        # A Value that is itself a number a maker ended counts, whatever number the parts file gives it.
        if part.value and any(fails(e.said.status) for e in evidence(part.value)[0]):
            numbers.append(part.value)
        numbers = list({plain(n): n for n in numbers if plain(n)}.values())
        if part.dnp:
            ended = [n for n in numbers if any(fails(e.said.status) for e in evidence(n)[0])]
            lives.notes += [f"{ref} {n} is not fitted (DNP), and its maker warns against it" for n in ended]
            continue
        if not numbers:
            if not (row and not row.buys) and not NUMBERED_RE.match(ref):
                unnumbered.append(ref)
            continue
        for n in numbers:
            lines.setdefault(n, []).append(ref)
    lives.unjudged += [
        f"{','.join(refs)} {value}: no part number. Name its maker's number in parts.csv (the row's MPN)"
        for value, refs in nameless.items()
    ]
    lives.asked = bool(lines or lives.unjudged)
    lives.numbers = list(lines)
    if unnumbered:
        lives.notes.append(f"no part number, so no maker to ask: {', '.join(unnumbered)}")
    for number, refs in lines.items():
        _judge_number(lives, number, refs, *evidence(number))
        others = second.get(number)
        if others is not None:
            sound = [a for a in others if not any(fails(e.said.status) for e in evidence(a)[0])]
            if not sound:
                gone = f"; {', '.join(others)} is ended by its maker too" if others else ""
                lives.risks.append(f"{','.join(refs)} {number}{gone}")
    return lives


def _judge_number(lives: Lives, number: str, refs: list[str], found: list[Evidence], why: list[str]) -> None:
    label = f"{','.join(refs)} {number}"
    order = [c["status"] for c in rules()["classes"]]
    bad = [e for e in found if fails(e.said.status)]
    if bad:
        worst = min(bad, key=lambda e: order.index(e.said.status))
        rule = class_of(worst.said.status)
        doc = rules()["documents"][rule["of"]]
        lives.failures.append(
            f"{label}: its maker says {worst.said.status}: {worst.said.words!r} ({worst.url}, read "
            f"{worst.read}). A new design takes no such part ({doc['document']}, {doc['url']}: "
            f"{rule['says']!r}). Take a part its maker calls active: change it in the design file and in "
            "parts.csv, then read its page with --read"
        )
        return
    good = [e for e in found if e.said.status in ("active", NONE)]
    # A row or a file that judges nothing is not passed over because another reading holds.
    if good and not why and all(e.said.status in ("active", NONE) for e in found):
        spoken = [e for e in good if e.said.status == "active"]
        if spoken:
            lives.active += 1
        else:
            lives.silent += 1
        lives.on_word += not any(e.here for e in (spoken or good))
        return
    if not why:
        early = [e for e in found if e.said.status == "preview"]
        why = (
            [f"its maker says {early[0].said.words!r}: not in production yet ({early[0].url})"]
            if early
            else []
        )
    if why:
        lives.unjudged.append(f"{label}: {'; '.join(why)}")
    else:
        lives.unjudged.append(
            f"{label}: no page of its maker is read. Find its product page on the maker's own site, then "
            f"--read {hostos.shell_word(number)} --url <page>"
        )


def _natural(ref: str) -> tuple:
    return tuple((0, int(p), "") if p.isdigit() else (1, 0, p) for p in re.findall(r"\d+|\D+", ref))


def state(cli, project) -> Lives:
    """The judgement for `gates` and `next`. A file that does not read is not judged, with its reason."""
    try:
        return judge(cli, project)
    except (OSError, ValueError, IndexError) as exc:
        return Lives(True, unjudged=[" ".join(str(exc).split())])


# ---------------------------------------------------------------- the command


def keep_reading(args, cli, project) -> str:
    """`--read`: the maker's document asked for once (or the file a person downloaded), read, kept and
    written as a row. Returns why not, '' when the row is written."""
    number = args.read.strip()
    if not args.url:
        return "--read needs --url: the maker's product page, datasheet or change notice"
    names = (args.names or number).strip()
    found = row_files(project.dir)
    target = found[0] if found else project.dir / ROWS
    draft = Reading(
        number, names, NONE, "", args.url, "", "", clock.wall_today().isoformat(), "", target.parent
    )
    if wrong := row_wrong(draft):
        return wrong
    if args.file:
        try:
            body = Path(args.file).read_bytes()
        except OSError as exc:
            return f"{args.file}: {exc.strerror}"
    else:
        status, body, detail = cli.fetch_url(args.url, judge=False)
        if body is None:
            if status == "unreachable":
                return f"{args.url} unreachable ({detail}): ask again later"
            return (
                f"{args.url} {status} ({detail}). A refusal is the site's answer: a person downloads the "
                "page, and --file <page> --url <its address> reads it"
            )
    digest = hashlib.sha256(body).hexdigest()
    suffix = ".pdf" if body[:5] == b"%PDF-" else ".html"
    path = target.parent / "lifecycle" / f"{re.sub(r'[^A-Za-z0-9-]+', '-', names)}-{digest[:8]}{suffix}"
    fresh = not path.exists()
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(body)
    said = read_file(cli, path, args.url, number.rstrip("*"), names)
    if not said.status or args.no_keep:
        if fresh:
            path.unlink()
            with contextlib.suppress(OSError):
                path.parent.rmdir()
        if not said.status:
            return f"{args.url} judges nothing of {number}: {said.words}"
    kept = "" if args.no_keep else path.relative_to(target.parent).as_posix()
    row = (number, names, said.status, said.words, args.url, kept, digest, draft.read)
    with cli.library_lock(target):
        rows = [HEADER]
        if target.is_file():
            old = read_rows(target)
            # A second reading of the same page takes the first one's place.
            rows += [
                (r.mpn, r.names, r.status, r.words, r.url, r.file, r.sha256, r.read)
                for r in old
                if (r.mpn, r.url) != (number, args.url)
            ]
        text = io.StringIO()
        csv.writer(text, lineterminator="\n").writerows([*rows, row])
        part = target.with_name(target.name + ".part")
        part.write_text(text.getvalue(), encoding="utf-8", newline="")
        part.replace(target)
    said_words = f"{said.status}: {said.words}" if said.words else said.status
    args.heard = f"read {number}: {said_words}; row in {target}" + (f", page {path}" if kept else "")
    return ""


def gate_lifecycle(args, cli, project, out: Path):
    args.heard = ""
    if args.read:
        refusal = keep_reading(args, cli, project)
        if refusal:
            return cli.Result("lifecycle", "fail", "nothing written", {"failures": [refusal]})
    elif args.url or args.file or args.names or args.no_keep:
        why = "--url, --file, --names and --no-keep go with --read <MPN>"
        return cli.Result("lifecycle", "fail", "nothing read", {"failures": [why]})
    folder = out / "lifecycle"
    folder.mkdir(parents=True, exist_ok=True)

    @functools.cache
    def again(url: str) -> Path | str:
        status, body, detail = cli.fetch_url(url, judge=False)
        if body is None:
            return f"{url} {status} ({detail})"
        path = folder / f"again-{hashlib.sha256(url.encode()).hexdigest()[:12]}"
        path.write_bytes(body)
        return path

    try:
        parts = [Path(p) for p in args.parts] if args.parts else None
        lives = judge(cli, project, parts, (lambda r: again(r.url)) if args.again else None)
    except (OSError, ValueError, IndexError) as exc:
        return cli.Result("lifecycle", "error", " ".join(str(exc).split()))
    verdict = lives.verdict()
    details = {
        "check": CHECK,
        "verdict": verdict,
        "failures": lives.failures + (lives.unjudged if args.strict else []),
        "warnings": lives.unjudged,
        "risks": lives.risks,
        "notes": lives.notes,
    }
    status = "skip" if not lives.asked else "fail" if details["failures"] else "pass"
    summary = lives.counts() if lives.asked else lives.line("")
    report = folder / "report.json"
    result = cli.Result("lifecycle", status, summary, details, [str(report)])
    report.write_text(json.dumps(vars(result), indent=2), encoding="utf-8")
    return result


def cmd_lifecycle(args, cli) -> int:
    project = cli.find_project(args.project)
    out = cli.out_dir_for(project, args.out)
    result = cli.timed(gate_lifecycle)(args, cli, project, out)
    code = cli.emit([result], args, None)
    if not args.json and "verdict" in result.details:
        if args.heard:
            print(args.heard)
        risks = result.details["risks"]
        if risks:
            print(
                f"risk: {len(risks)} part numbers have 1 maker and no second source in parts.csv's "
                f"Alternates: {'; '.join(risks)}"
            )
        for note in result.details["notes"]:
            print(f"note: {note}")
        print(f"{result.details['verdict']}: {project.name}  report {result.artifacts[0]}")
    return code


def register(sub, cli) -> None:
    """Add `lifecycle` to Via's parser; it sets `run` to its handler."""
    p = sub.add_parser(
        "lifecycle",
        help="hold each fitted part to its maker's word: obsolete, last time buy or not recommended for new "
        "designs fails, a part with no reading of its maker's page is not judged; --read asks a page once, "
        "keeps it and writes its row in lifecycle.csv; writes report.json into <out>/lifecycle/",
    )
    p.add_argument("project", help="project directory or a .kicad_pro/.kicad_sch/.kicad_pcb file")
    p.add_argument("--out", help="output directory (default <project>/build)")
    p.add_argument("--strict", action="store_true", help="what is not judged fails the run")
    p.add_argument(
        "--parts",
        action="append",
        metavar="FILE",
        help="a parts CSV naming each line's MPN (repeatable); default <project>/parts.csv, else the "
        "repository's parts/catalog.csv",
    )
    p.add_argument(
        "--again", action="store_true", help="ask each row's page again and judge what it says now"
    )
    p.add_argument(
        "--read", metavar="MPN", help="read the maker's word for a part (MPN* is each that starts so)"
    )
    p.add_argument("--url", help="with --read: the maker's product page, datasheet or change notice")
    p.add_argument("--file", help="with --read: the page a person downloaded from --url")
    p.add_argument("--names", help="with --read: the text the page names the part by (default the MPN)")
    p.add_argument("--no-keep", action="store_true", help="with --read: write the row and keep no file")
    p.set_defaults(run=lambda a: cmd_lifecycle(a, cli))
