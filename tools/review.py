"""review — a hand-drawn KiCad 10 project held to every gate, with 1 report.

`workcenter review <project>` reads a project with no design file. It proposes the facts the board does
not state (tools/reviewintake.py), runs ERC, DRC with the board's rule packs and the legend, the ratings,
SIM and, on a board with no error, EXPORT, and writes 1 list of findings: each with its rule, the source
of the rule, the value measured, its limit and the place on the board. It writes only its output folder,
`<project>/build/review`. `--accept` writes what the engineer confirmed into `ratings.json` and
`board-rules.json`, and nothing else does.

`gates` stops at its first red gate; a review goes on, since a reader of a finished board wants all of
it at once. EXPORT is still run only on a board that passed the rest (AGENTS.md invariant 4).

It reads every gate through the gate's own Result: the violations of KiCad's reports, and the lines under
`failures` and `warnings`. A check that is added to a gate is in the review with no change here.
Standard library only.
"""

from __future__ import annotations

import argparse
import json
import re
from dataclasses import asdict, dataclass, field
from pathlib import Path

import boardrules
import ratings
import reviewintake

KINDS = {"erc": "electrical rules check", "drc": "design rules check"}
# KiCad's own words for a measured value and its limit: "( clearance 0.2000 mm; actual 0.1000 mm)".
ACTUAL = re.compile(r"([\d.]+) ?(mm|°|%)?; actual (-?[\d.]+) ?(mm|°|%)?")
# Via's: "...: 0.22 mm, limit 0.25 mm at 5 V", "...: 5.25 V on 6.3 V rated is 0.83, the limit is 0.60".
LIMIT = re.compile(r"(?:^|: )(?P<got>[^:]+?),? (?:the |its )?limit (?:is )?(?P<limit>.+)$")
PLACE = re.compile(r"\((-?\d+(?:\.\d+)?), (-?\d+(?:\.\d+)?)\)")
LAYER = re.compile(r"\b([FB]\.\w+|In\d+\.Cu)\b")
PIN = re.compile(r"\b([A-Z]+\d+)\.(\w+)")
KICAD_PIN = re.compile(r"Symbol (\S+) Pin (\S+)")
KICAD_PAD = re.compile(r"(?:Pad|PTH pad|NPTH pad) (\S+) \[.*\] of (\S+)")
KICAD_NET = re.compile(r"\[([^\]<>]+)\]")
WORD = re.compile(r"[^\s,;:()\[\]]+")


@dataclass
class Finding:
    gate: str
    severity: str  # error | warning
    rule: str
    text: str
    source: str
    page: str = ""  # the page of a cited document; "" for a rule of KiCad's, whose limit is the project's
    measured: str = ""
    limit: str = ""
    refs: list[str] = field(default_factory=list)  # parts, or their pads as U1.3
    nets: list[str] = field(default_factory=list)
    layer: str = ""
    at: list[float] | None = None  # x and y on the board, mm
    places: list[list[float]] = field(default_factory=list)  # the same finding's other places

    @property
    def where(self) -> str:
        said = [", ".join(self.refs)] if self.refs else []
        said += [f"net {', '.join(self.nets)}"] if self.nets else []
        said += [self.layer] if self.layer else []
        said += [f"({self.at[0]:g}, {self.at[1]:g}) mm"] if self.at else []
        said += [f"and {len(self.places)} more place{'s' * (len(self.places) != 1)}"] if self.places else []
        return ", ".join(said) or "no place on the board"

    @property
    def line(self) -> str:
        value = f"; measured {self.measured}" if self.measured else ""
        value += f", limit {self.limit}" if self.limit else ""
        return f"{self.severity} {self.gate} {self.rule}: {self.text}{value}; at {self.where} [{self.source}]"


def _is_net(name: str) -> bool:
    """An open pin's pad has a net of its own in KiCad, `unconnected-(U1-EN-Pad3)`: no net to look for."""
    return bool(name) and not name.startswith("unconnected-")


class Atlas:
    """Where a part, a pad or a net of a finding stands on the board."""

    def __init__(self, board: boardrules.Board | None, net: ratings.Netlist | None):
        self.pads = board.pads if board else []
        self.refs = {p.ref for p in self.pads} | set(net.parts if net else ())
        self.nets = set(board.nets if board else ()) | set(net.nets if net else ())

    def _pad(self, name: str):
        ref, _, number = name.partition(".")
        return next((p for p in self.pads if p.ref == ref and p.number == number), None)

    def fill(self, found: Finding) -> Finding:
        """The place of the first pad or part named, when the finding gives none of its own."""
        first = next((p for name in found.refs if (p := self._pad(name))), None)
        if first is None and found.refs:
            pads = [p for p in self.pads if p.ref == found.refs[0].partition(".")[0]]
            if pads:
                found.at = found.at or [round(sum(p.at[i] for p in pads) / len(pads), 3) for i in (0, 1)]
                found.layer = found.layer or (pads[0].layers[0] if pads[0].layers else "")
        if first is not None:
            found.at = found.at or [round(v, 3) for v in first.at]
            found.layer = found.layer or (first.layers[0] if first.layers else "")
            if not found.nets and _is_net(first.net):
                found.nets = [first.net]
        return found

    def read(self, found: Finding, text: str) -> Finding:
        """The pads, parts, nets, layer and place a line of Via's names."""
        pads = [f"{r}.{n}" for r, n in PIN.findall(text) if self._pad(f"{r}.{n}")]
        words = WORD.findall(text)
        refs = [w for w in words if w in self.refs]
        found.refs = list(
            dict.fromkeys([*pads, *(r for r in refs if not any(p.startswith(f"{r}.") for p in pads))])
        )
        found.nets = list(dict.fromkeys(w for w in words if w in self.nets))
        if m := LAYER.search(text):
            found.layer = m[1]
        if m := PLACE.search(text):
            found.at = [float(m[1]), float(m[2])]
        return self.fill(found)


def page_of(source: str) -> str:
    m = re.search(r"\bpages? (\d+(?:(?:, | and |-)\d+)*)", source)
    return m[1] if m else ""


def of_kicad(gate: str, violation: dict, project, version: str, atlas: Atlas) -> Finding:
    """A violation of KiCad's report. Its limit is the project's own: its net classes, its board setup."""
    kind, said = str(violation.get("type")), str(violation.get("description", ""))
    items = violation.get("items", [])
    names = [str(i.get("description", "")) for i in items]
    text = said + (f": {'; '.join(names)}" if names else "")
    pro = project.pro.name if project.pro else "the project"
    source = f"KiCad {version} {KINDS[gate]}, rule {kind}; its limit and severity are {pro}'s"
    found = Finding(gate, str(violation.get("severity")), kind, text, source)
    if m := ACTUAL.search(said):
        found.measured, found.limit = f"{m[3]} {m[4] or ''}".strip(), f"{m[1]} {m[2] or ''}".strip()
    elif kind == "unconnected_items":
        found.measured, found.limit = "no copper between the 2", "1 connection"
    elif kind == "pin_not_connected":
        found.measured, found.limit = "no net on the pin", "a net, or a no-connect mark"
    for name in names:
        for m in KICAD_PIN.finditer(name):
            found.refs.append(f"{m[1]}.{m[2]}")
        for m in KICAD_PAD.finditer(name):
            found.refs.append(f"{m[2]}.{m[1]}")
        if m := re.search(r"(?:Footprint|field of|Symbol) (\S+)", name):
            found.refs += [m[1]] if m[1] not in {r.partition(".")[0] for r in found.refs} else []
        if gate == "drc":
            found.nets += [n for n in KICAD_NET.findall(name) if n not in found.nets and _is_net(n)]
    found.refs = list(dict.fromkeys(found.refs))
    if gate == "drc":  # ERC's places are on the sheet: the board's is the pad's
        spots = [i["pos"] for i in items if "pos" in i]
        found.at = [spots[0]["x"], spots[0]["y"]] if spots else None
        layers = [m[1] for name in names if (m := LAYER.search(name))]
        found.layer = layers[0] if layers else ""
    return atlas.fill(found)


def of_line(gate: str, line: str, severity: str, atlas: Atlas, rule: str = "", source: str = "") -> Finding:
    """A finding from 1 line of a gate: `fail TEXT [SOURCE]`, or the legend's `legend RULE: TEXT (SOURCE)`."""
    text = line.removeprefix("fail ").removeprefix("accepted ")
    if not source and (m := re.search(r" \[(.+)\]$", text)):
        text, source = text[: m.start()], m[1]
    elif (
        not source
        and (m := re.search(r" \(([^()]*(?:\([^()]*\)[^()]*)*)\)$", text))
        and text.startswith("legend ")
    ):
        text, source = text[: m.start()], m[1]
    if not rule:  # the words before the first name of a part, a pin or a net
        head = []
        for word in text.split(":")[0].split():
            if (
                word in atlas.nets
                or word.partition(".")[0] in atlas.refs
                or word in ("on", "from", "between")
            ):
                break
            head.append(word)
        rule = " ".join(head[:4]) or gate
    found = Finding(gate, severity, rule, text, source or f"the gate's own line: `workcenter {gate}`")
    found.page = page_of(found.source)
    if m := LIMIT.search(text):
        found.measured, found.limit = m["got"].strip(), m["limit"].strip()
    else:
        found.measured = text.rsplit(": ", 1)[-1] if ": " in text else ""
    return atlas.read(found, text)


def merged(findings: list[Finding]) -> list[Finding]:
    """1 finding for each fault: KiCad reports a pad's gap to each piece of 1 track. The others' places
    stay on it."""
    out: dict[tuple, Finding] = {}
    for f in findings:
        key = (f.gate, f.severity, f.rule, f.measured, f.limit, frozenset(f.refs), frozenset(f.nets))
        if f.measured and f.refs + f.nets and key in out:
            out[key].places += [f.at] if f.at else []
        else:
            out[key if key not in out else (*key, len(out))] = f
    return sorted(out.values(), key=lambda f: f.severity != "error")


# ---------------------------------------------------------------- the run


@dataclass
class Review:
    project: str
    verdict: str
    code: int
    gates: list[dict]
    findings: list[Finding]
    unjudged: list[str]  # what a check could not judge, in its own words
    unconfirmed: list[str]  # what the proposal names and no project file states
    notes: list[str]


def _violations(gate: str, report: Path) -> list[dict]:
    if not report.is_file():
        return []
    data = json.loads(report.read_text(encoding="utf-8"))
    if gate == "erc":
        return [v for sheet in data.get("sheets", []) for v in sheet.get("violations", [])]
    return [v for k in ("violations", "unconnected_items", "schematic_parity") for v in data.get(k, [])]


def _said_by_legend(violation: dict, lines: list[str]) -> bool:
    """The legend judges KiCad's checks of printed text again, as failures: 1 finding is enough."""
    head = f"KiCad {violation.get('type')}"
    names = [str(i.get("description", "")) for i in violation.get("items", [])]
    return any(head in line and all(n in line for n in names) for line in lines)


def read_gate(
    result, out: Path, project, version: str, atlas: Atlas
) -> tuple[list[Finding], list[str], list[str]]:
    """What 1 gate found: its findings, what it did not judge, and notes."""
    gate, details = result.gate, result.details
    found: list[Finding] = []
    unjudged: list[str] = []
    notes: list[str] = []
    failures = [str(x) for x in details.get("failures", [])]
    warnings = [str(x) for x in details.get("warnings", [])]
    if gate == "ratings" and "findings" in details:
        for f in details["findings"]:
            line = f"{f['text']} [{f['source']}]" if f["source"] else f["text"]
            if f["status"] == "fail":
                found.append(of_line(gate, line, "error", atlas, f["rule"]))
            elif f["status"] == "not judged":
                unjudged.append(f"ratings: {line}")
            elif f["status"] == "accepted":
                notes.append(f"ratings, accepted by the owner: {line}")
        return found, unjudged, notes
    if gate in KINDS and result.status in ("pass", "fail"):
        for v in _violations(gate, out / f"{gate}.json"):
            if v.get("severity") not in ("error", "warning"):
                notes.append(f"{gate}: {v.get('type')} is excluded in the project: {v.get('description')}")
            elif not _said_by_legend(v, failures + warnings):
                found.append(of_kicad(gate, v, project, version, atlas))
    for severity, lines in (("error", failures), ("warning", warnings)):
        for line in lines:
            if severity == "warning" and "not judged" in line and not line.startswith("fail "):
                unjudged.append(f"{gate}: {re.sub(r'^(legend )?not judged:? ', '', line)}")
            else:
                found.append(of_line(gate, line, severity, atlas))
    if result.status in ("fail", "error") and not any(f.severity == "error" for f in found):
        text = f"{result.summary} {str(details.get('stderr', '')).strip()[-300:]}".strip()
        found.append(
            Finding(gate, "error", f"{gate} did not pass", text, f"`workcenter {gate}`'s own result")
        )
    return found, unjudged, notes


def verdict(findings: list[Finding], results: list, unjudged: list, unconfirmed: list, strict: bool):
    """The last line and the exit code: never stronger than the run (AGENTS.md invariant 13)."""
    errors = sum(f.severity == "error" for f in findings)
    warnings = len(findings) - errors
    rest = [f"{len(unconfirmed)} not confirmed"] if unconfirmed else []
    rest += [f"{len(unjudged)} not judged"] if unjudged else []
    if errors:
        counts = [f"{errors} error{'s' * (errors != 1)}", f"{warnings} warning{'s' * (warnings != 1)}", *rest]
        return f"REVIEW FOUND FAULTS ({', '.join(counts)})", 1
    absent = [r.gate.upper() for r in results if r.status == "skip" and r.details.get("engine_missing")]
    if absent:
        return f"REVIEW SKIPPED ({', '.join(absent)}: engine missing)", 2
    if not any(r.status == "pass" for r in results):
        return "REVIEW SKIPPED (no gate had anything to run)", 2
    said = [f"{warnings} warning{'s' * (warnings != 1)}"] if warnings else []
    if not said + rest:
        return "REVIEW CLEAN", 0
    head = "REVIEW FOUND NO ERROR" if warnings else "REVIEW FOUND NO FAULT"
    return f"{head} ({', '.join(said + rest)})", 1 if strict else 0


def markdown(review: Review) -> str:
    out = [f"# Review of {review.project}", "", f"{review.verdict}.", ""]
    out += [f"## Findings: {len(review.findings)}", ""]
    for i, f in enumerate(review.findings, start=1):
        out += [f"{i}. **{f.severity}, {f.gate}, {f.rule}**: {f.text}"]
        out += (
            [f"   - measured: {f.measured}" + (f"; limit: {f.limit}" if f.limit else "")]
            if f.measured
            else []
        )
        out += [f"   - place: {f.where}"]
        out += [f"   - source: {f.source}"]
    out += [""] if review.findings else []
    out += ["## Gates", "", "| Gate | Result | Summary |", "|---|---|---|"]
    out += [f"| {g['gate']} | {g['status']} | {g['summary'].replace('|', '/')} |" for g in review.gates] + [
        ""
    ]
    for title, lines in (
        ("Proposed and not confirmed", review.unconfirmed),
        ("Not judged", review.unjudged),
        ("Notes", review.notes),
    ):
        if lines:
            out += [f"## {title}: {len(lines)}", "", *(f"- {line}" for line in lines), ""]
    return "\n".join(out)


def intake(
    project, out: Path, cli
) -> tuple[ratings.Netlist, boardrules.Board | None, dict, list[Path], list[str]]:
    """The netlist, the board, a fresh proposal, the parts files of the ratings run, and notes."""
    notes: list[str] = []
    board, net, words = None, None, {}
    if project.pcb:
        text = project.pcb.read_text(encoding="utf-8")
        boardrules.check_board(text, project.pcb.name)
        board = boardrules.read_board(text)
    if project.sch:
        net, stderr = ratings.export_netlist(project, out, cli)
        if net is None:
            notes.append(f"kicad-cli wrote no netlist of the schematic: {stderr.strip()[-300:]}")
        else:
            words = reviewintake.descriptions((out / "netlist.xml").read_text(encoding="utf-8"))
    if net is None and board is not None:
        net = boardrules.netlist(board)
        notes.append("the intake read the board alone: pin names and types stand only in a schematic")
    if net is None:
        raise ratings.Refusal(f"{project.dir}: no schematic and no board to review")
    listed = project.dir / "parts.csv"
    parts = [listed] if listed.is_file() else []
    if not parts:
        mpns, split = reviewintake.part_numbers(net)
        if mpns:
            parts = [out / "parts.csv"]
            parts[0].write_text(reviewintake.parts_file(net, mpns, cli.PARTS_COLUMNS), encoding="utf-8")
            notes.append(f"{len(mpns)} part numbers read from the schematic's own fields: {parts[0]}")
        notes += [f"no part number taken for {line}" for line in split]
    mpns = ratings.part_numbers(net, ratings.parts_rows(parts, cli))
    library = ratings.find_facts(project.dir)
    try:
        facts = ratings.read_facts(library) if library else []
    except ValueError as exc:
        facts = []
        notes.append(f"the intake used no facts file: {exc}")
    footprints = {p.ref: p.footprint for p in board.pads} if board else {}
    return net, board, reviewintake.propose(net, footprints, words, facts, mpns), parts, notes


def run_review(
    project, out: Path, cli, strict: bool = False, fab: str | None = None, anew: bool = False
) -> Review:
    """The intake and every gate. A proposal that is there already is the engineer's: it is kept, and is
    written new only with `anew`."""
    out.mkdir(parents=True, exist_ok=True)
    net, board, body, parts, notes = intake(project, out, cli)
    page = out / "proposal.json"
    if anew or not page.is_file():
        page.write_text(reviewintake.proposal_text(project, body), encoding="utf-8")
    kept = reviewintake.read_proposal(page)
    if kept["made_from"] != reviewintake.made_from(project):
        notes.append(f"{page} was made from an earlier state of the drawing: `--propose` makes a new one")
    atlas = Atlas(board, net)
    version = cli.tool_version([cli.KICAD_CLI, "version"]) or ""
    results, findings, unjudged = [], [], []

    def take(result) -> None:
        results.append(result)
        got, left, said = read_gate(result, out, project, version, atlas)
        findings.extend(got)
        unjudged.extend(left)
        notes.extend(said)

    with cli.timings.stage("erc"):
        take(cli.gate_erc(project, out))
    with cli.timings.stage("drc"):
        take(cli.gate_drc(project, out, fab=fab))
    with cli.timings.stage("ratings"):

        def gate_ratings():
            return ratings.gate_ratings(project, out, parts, False, cli)

        take(cli.timed(gate_ratings)())
    with cli.timings.stage("sim"):
        take(cli.gate_sim(project, out))
    if any(r.status in ("fail", "error") for r in results):
        said = "not run: no fabrication file is written for a board with an error"
        results.append(cli.Result("export", "skip", said))
    else:
        with cli.timings.stage("export"):
            take(cli.gate_export(project, out))
    for name, command in (
        ("interfaces.json", "highspeed"),
        ("copper.json", "copper"),
        ("fields.json", "fields"),
    ):
        if (project.dir / name).is_file():
            notes.append(f"{name} stands beside the board: `workcenter {command} {project.dir}` judges it")
    findings = merged(findings)
    unconfirmed = reviewintake.open_items(project, kept)
    said, code = verdict(findings, results, unjudged, unconfirmed, strict)
    gates = [
        {"gate": r.gate, "status": r.status, "summary": r.summary, "seconds": r.seconds} for r in results
    ]
    review = Review(project.name, said, code, gates, findings, unjudged, unconfirmed, notes)
    record = asdict(review) | {"format": 1, "proposal": str(page)}
    (out / "review.json").write_text(
        json.dumps(record, indent=2, ensure_ascii=False) + "\n", encoding="utf-8"
    )
    (out / "review.md").write_text(markdown(review), encoding="utf-8")
    return review


def run_accept(project, out: Path, cli) -> list[str]:
    """Write the confirmed facts into the project's 2 files; what was written and what was left out."""
    page = out / "proposal.json"
    if not page.is_file():
        raise ratings.Refusal(f"no proposal at {page}: run `workcenter review {project.dir}` first")
    data = reviewintake.read_proposal(page)
    net, board, *_ = intake(project, out, cli)
    work = out / "accept"
    work.mkdir(exist_ok=True)
    files, lines = reviewintake.accept(project, data, net, board, cli.clock().today().isoformat(), work)
    for name, text in files.items():
        (project.dir / name).write_text(text, encoding="utf-8")
        lines.append(f"wrote {project.dir / name}")
    return lines


def cmd_review(args, cli) -> int:
    project = cli.find_project(args.project)
    out = Path(args.out).resolve() if args.out else project.dir / "build" / "review"
    out.mkdir(parents=True, exist_ok=True)
    try:
        if args.accept:
            lines = run_accept(project, out, cli)
            print(json.dumps(lines, indent=2) if args.json else "\n".join(lines))
            return 0
        review = run_review(project, out, cli, args.strict, args.fab, args.propose)
    except FileNotFoundError as exc:  # kicad-cli itself: a file of the project's is a Refusal
        print(f"REVIEW SKIPPED (engine missing: {exc.filename}): {project.name}")
        return 2
    except (ValueError, OSError) as exc:
        print(f"review: {exc}")
        return 1
    cli.timings.note(result=review.verdict, why=[f.line for f in review.findings][: cli.NOTED_REASONS])
    if args.json:
        print((out / "review.json").read_text(encoding="utf-8"), end="")
        return review.code
    for g in review.gates:
        print(f"{g['status'].upper():6} {g['gate']:10} {g['summary']}  [{g['seconds']}s]")
    for f in review.findings:
        print(f"  - {f.line}")
    if review.unconfirmed:
        again = f"workcenter review {cli.hostos.shell_word(str(args.project))} --accept"
        print(f"{len(review.unconfirmed)} facts are proposed and not confirmed.")
        print(f"Correct {out / 'proposal.json'},")
        print(f"then run `{again}`")
    print(f"{review.verdict}: {project.name}  report {out / 'review.md'}")
    return review.code


def register(sub, cli) -> None:
    """Add `review` to Via's parser."""
    p = sub.add_parser(
        "review",
        help="a hand-drawn KiCad project, with no design file, held to every gate: proposes the facts the "
        "board does not state in build/review/proposal.json, and writes 1 report of findings, each with its "
        "rule, source, measured value and place",
        formatter_class=argparse.HelpFormatter,
    )
    p.add_argument("project", help="project directory or a .kicad_pro/.kicad_sch/.kicad_pcb file")
    p.add_argument("--out", help="output directory (default <project>/build/review)")
    p.add_argument(
        "--fab", help="the DRC also checks a fab's limits: a rule set in rules/ or a .kicad_dru path"
    )
    p.add_argument(
        "--strict", action="store_true", help="a warning, or a thing not judged or not confirmed, fails"
    )
    which = p.add_mutually_exclusive_group()
    which.add_argument(
        "--accept",
        action="store_true",
        help="write what the proposal file holds into ratings.json and board-rules.json, and run no gate; "
        "a value left null is left out, and an entry the project states already is kept",
    )
    which.add_argument(
        "--propose", action="store_true", help="write the proposal file new, over the one that is there"
    )
    p.set_defaults(run=lambda args: cmd_review(args, cli))
