"""check and finish: the fast loop between 2 gate runs, and what a finished version needs, 1 command each.

`workcenter check <design.py or project>` generates the KiCad project from its design file (which places
the parts when the design uses tools/placer.py), routes it, and runs the quick judgments: ERC, DRC with
the legend, and SIM as written, with no corner. A stage whose files are the ones its last pass read is
not run again: `<project>/build/check/state.json` holds a hash of what each stage read. The design
step's hash is taken before the step starts, of the folder's files, the modules the design imported and
every file the step opened elsewhere (a facts file of the library a folder above, a model, a KiCad
library); a file of it that changed while the step ran leaves the step without a record. SIM's hash
holds what each deck's text names outside sim/ (tools/simreuse.py); a deck whose files cannot all be
named, or that draws random numbers, runs at every check. It prints 1 line
per stage and, for a failed one, its first problems with the net or the part and the place. It is no
gate: it writes no `gates.json`, its last line says so, and `workcenter gates` stays the only verdict.
Its reports are in `build/check/`, apart from the gates' own.

`workcenter finish <project>` runs, on a board whose gates pass, each command a finished version needs:
`gates --report`, `costs` (or `procure`), `pictures`, then `sources` and `verify`, then `docs`. Each is
the command itself, started as a process of its own, its output kept in
`<project>/build/finish/<step>.log`. A step the project is not set up for is named `not set up` and
fails nothing. What each step writes is listed beside STEPS: the steps of 2 boards run at once, the
steps of 1 board never do.

Standard library only, as the CLI is (AGENTS.md invariant 3). This module starts no engine: the CLI's
gates and commands do.
"""

from __future__ import annotations

import argparse
import contextlib
import hashlib
import io
import json
import os
import re
import shutil
import subprocess
import sys
import time
import traceback
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import clock
import landpattern
import mechfile
import timings

STAGES = ("generate", "place", "route", "erc", "drc", "legend", "sim")
# What a stage's line says for each status. A verdict's word is `gates`' alone.
SAID = {"pass": "PASS", "fail": "FAIL", "unchanged": "SKIPPED-unchanged", "skip": "SKIPPED", "error": "ERROR"}
VERDICT_WORDS = re.compile(r"\b(GREEN|RED)\b")
SHOWN = 5  # the problems a failed stage prints; the rest are counted
STATE_VERSION = 1
# A file over this is told by its size and its time of change: a library's datasheets are not read.
BIG = 1 << 20
# A project's own files that are no text a design reads line by line: bodies, datasheets, pictures.
HEAVY = {".pdf", ".step", ".stp", ".wrl", ".zip", ".png", ".gif", ".jpg"}
_read: dict[tuple, bytes] = {}
# What `design` and the other commands write into a project, and so nothing the design step reads.
WRITTEN_DIRS = {
    "build",
    "docs",
    "sim",
    "verification",
    "datasheets",
    "firmware",
    "__pycache__",
    "node_modules",
}
WRITTEN_SUFFIXES = {
    ".kicad_pcb",
    ".kicad_sch",
    ".kicad_pro",
    ".kicad_prl",
    ".kicad_dru",
    ".lck",
    ".md",
    ".pyc",
}
WRITTEN_NAMES = {"fp-lib-table", "sym-lib-table", "fp-info-cache"}
GENERATED = ("*.kicad_pcb", "*.kicad_sch", "*.kicad_pro", "*.kicad_dru", "fp-lib-table", "sym-lib-table")
# `design --route`'s own defaults (tools/workcenter's parser): check routes as that command does. No
# `timeout` is the time limit for the board's size (routers.sane_seconds), 900 s at most.
ROUTE = {"passes": 60, "timeout": None, "threads": 0, "order": False, "rounds": 4, "seed": None}


# ------------------------------------------------------------------ hashes


def fingerprint(paths, extra: str = "", by_time=()) -> str:
    """1 hash of the files' names and bytes, in the order of their names: a file changed, added or gone
    changes it, a file touched does not. A file of `by_time` that is over BIG counts by its size and
    its time of change: a library's datasheets are not read."""
    h = hashlib.sha256(extra.encode())
    light = {Path(p) for p in by_time}
    for path in sorted({Path(p) for p in paths} | light, key=str):
        h.update(f"\0{path}\0".encode())
        try:
            st = path.stat()
            told = (str(path), st.st_size, st.st_mtime_ns)
            if (path in light or path.suffix in HEAVY) and st.st_size > BIG:
                h.update(f"{st.st_size} {st.st_mtime_ns}".encode())
                continue
            # 1 board file is in 2 stages' hashes: its bytes are read once in a run.
            if told not in _read:
                with open(path, "rb") as fh:
                    _read[told] = hashlib.file_digest(fh, "sha256").digest()
            h.update(_read[told])
        except OSError:
            h.update(b"absent")
    return h.hexdigest()[:24]


def walk(folder: Path, skip_dirs=frozenset()) -> list[Path]:
    found = []
    for d, dirs, files in os.walk(folder):
        dirs[:] = sorted(x for x in dirs if x not in skip_dirs and not x.startswith("."))
        found += [Path(d) / f for f in sorted(files)]
    return found


def design_inputs(folder: Path) -> list[Path]:
    """The files of a project's folder its design file may read: every file but those the commands
    write (the KiCad files, build/, docs/) and those other stages read (sim/, verification/)."""
    return [
        p
        for p in walk(folder, WRITTEN_DIRS)
        if p.suffix not in WRITTEN_SUFFIXES and p.name not in WRITTEN_NAMES and not p.name.startswith(".")
    ]


def generated(folder: Path) -> list[Path]:
    return [p for pattern in GENERATED for p in sorted(folder.glob(pattern))]


def via_key(cli) -> str:
    """What judges: Via's tools and rules as they are on disk, and each engine's program file."""
    files = [p for p in (cli.SRC_DIR / "tools").iterdir() if p.is_file()] + walk(cli.SRC_DIR / "rules")
    engines = []
    for name in (cli.KICAD_CLI, cli.NGSPICE):
        found = shutil.which(str(name))
        try:
            st = os.stat(found) if found else None
        except OSError:
            st = None
        engines.append(f"{name} {found} {st.st_size} {st.st_mtime_ns}" if st else f"{name} absent")
    return fingerprint(files, " ".join(engines))


def named_packs(folder: Path) -> list[Path]:
    """The rule packs ratings.json and board-rules.json name by a path from the project's folder. A
    pack of Via is named by its name and lies under rules/, which `via_key` holds."""
    found = []
    for name in ("ratings.json", "board-rules.json"):
        try:
            data = json.loads((folder / name).read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        said = [data.get("pack"), *(data.get("layout") or [])] if isinstance(data, dict) else []
        found += [folder / word for word in said if isinstance(word, str) and (folder / word).is_file()]
    return found


def deck_reads(cli, folder: Path) -> list[Path] | None:
    """The files outside sim/ that the decks' texts name, and the files those name: a model made
    absolute, a library a folder above. None when a deck's files cannot all be named or it draws a
    random number (simreuse.named): no hash then says what a run of it would read or print."""
    reuse = cli.simreuse()
    found: list[Path] = []
    for deck in sorted((folder / "sim").glob("*.cir")):
        try:
            outside = reuse.named(deck, deck.parent)
        except (OSError, ValueError):
            return None
        if outside is None:
            return None
        found += [Path(name) for name in outside]
    return found


def judgment_keys(cli, folder: Path, via: str) -> dict[str, str | None]:
    """The hash of what each judgment reads. The schematic is in each: DRC holds the board to it, ERC's
    checks read the parts' facts, the parts file and what the project states beside it, and SIM asks it
    which circuits need a deck. DRC also reads the parts file and the library's facts, for which pin is
    a supply (tools/decoupling.py). SIM also reads the parts file and the library's facts (a
    deck's parts on their makers' curves, the junction temperatures) and whatever a deck's text names;
    its hash is None, and it runs every time, when that cannot be told (`deck_reads`)."""

    def of(*patterns: str) -> list[Path]:
        return [p for pattern in patterns for p in sorted(folder.glob(pattern))]

    library = cli.find_sources(folder)
    packs = named_packs(folder)
    facts = cli.ratings().find_facts(folder)
    sim = walk(folder / "sim") + of("*.kicad_sch", "ratings.json", "parts.csv") + packs
    sim += walk(facts) if facts else []
    shells = cli.ratings().shell_facts(facts)
    shelf = walk(library.parent) if library else []
    named = deck_reads(cli, folder)
    # logic-levels: ERC also reads the parts' logic levels and facts, and the project's own library/logic
    levels = cli.logiclevels().files(folder)
    return {
        "erc": fingerprint(
            of("*.kicad_sch", "*.kicad_pro", "sym-lib-table")
            + of("pins.json", "power.json", "ratings.json", "parts.csv")
            + (walk(facts) if facts else [])
            + levels,
            via,
        ),
        "drc": fingerprint(
            of("*.kicad_pcb", "*.kicad_sch", "*.kicad_pro", "*.kicad_dru", "fp-lib-table")
            + of("board-rules.json", "ratings.json", "mounting.json")
            # The checks of what nobody declares: what the project states, its parts and package drawings.
            + mechfile.files(folder)
            + landpattern.reads(folder)
            + packs
            # The facts that name a metal shell, with the parts file that says which part has them
            # (tools/isolation.py). A README is read by `claims`, which no stage here runs.
            + (shells + of("parts.csv") if shells else [])
            # What a source of mounting.json may name (tools/documents.py).
            + ([library] if library and of("mounting.json") else [])
            # tools/decoupling.py and tools/debugaccess.py; the 3 checks of the supplies read power.json
            + of("pins.json", "power.json", "parts.csv")
            + (walk(facts) if facts else []),
            via,
        ),
        "sim": None if named is None else fingerprint(sim + named, via, by_time=shelf),
    }


def own_modules(cli, folder: Path) -> list[str]:
    """The files of the modules a design file imported from outside its folder, Via's tools and
    Python: a project's shared code a folder above, in Via's own checkout too (an example's shared
    module, a fixture's block). The next run's hash of the design step holds them. Via's tools are in
    `via_key`."""
    outside = []
    stdlib = Path(os.__file__).resolve().parent
    for module in list(sys.modules.values()):
        file = getattr(module, "__file__", None)
        if not file or not file.endswith(".py"):
            continue
        path = Path(file).resolve()
        if any(base in path.parents for base in (folder, cli.SRC_DIR / "tools", stdlib)):
            continue
        if "-packages" in file:
            continue
        outside.append(str(path))
    return sorted(outside)


# The files a design step opens, while one runs: ([for reading], [for writing]). An audit hook cannot be
# taken out again, so 1 is added at the first step and does nothing between steps.
_watch: list[tuple[set, set]] = []
_hooked: list[bool] = []
WRITES = os.O_WRONLY | os.O_RDWR | os.O_CREAT | os.O_TRUNC | os.O_APPEND


def _audit(event: str, args: tuple) -> None:
    if not _watch or event != "open":
        return
    try:
        path, mode, flags = args
        if not isinstance(path, (str, bytes, os.PathLike)):
            return
        name = os.path.abspath(os.fsdecode(path))
        writes = bool(flags & WRITES) if isinstance(flags, int) else any(c in str(mode) for c in "wax+")
        _watch[-1][1 if writes else 0].add(name)
    except Exception:  # what cannot be told of 1 open never fails the step
        pass


@contextlib.contextmanager
def watching():
    """The files this process opens inside the block: what the design step read, by what Python
    itself saw, where a pattern over the design file would miss a path the code builds."""
    if not _hooked:
        sys.addaudithook(_audit)
        _hooked.append(True)
    seen: tuple[set, set] = (set(), set())
    _watch.append(seen)
    try:
        yield seen
    finally:
        _watch.remove(seen)


def outside_reads(cli, folder: Path, seen: tuple[set, set]) -> list[str]:
    """The files the design step read that its hash holds by no other way: a facts file of the library
    a folder above, a model a `d.sim` names, a KiCad library. Left out: what the step itself wrote,
    the project's own files (`design_inputs`) and outputs, Python's and Via's code (`own_modules`,
    `via_key`), the system's own files, and a file that is gone when the step ends (a temporary one).
    Only an open is seen: a file new in a folder the step lists is not."""
    reads, writes = seen
    stdlib = Path(os.__file__).resolve().parent
    apart = [cli.SRC_DIR / "tools", cli.SRC_DIR / "rules", stdlib, *map(Path, ("/proc", "/sys", "/dev"))]
    kept = []
    for name in sorted(reads - writes):
        path = Path(name)
        if path.suffix in (".py", ".pyc") or "-packages" in name or not path.is_file():
            continue
        if any(base in path.parents for base in apart):
            continue
        if folder in path.parents:
            # Of the project's own folder, only what `design_inputs` leaves to other stages.
            top = path.relative_to(folder).parts[0]
            if top not in WRITTEN_DIRS or top in ("build", "__pycache__", "node_modules"):
                continue
            if path.suffix in WRITTEN_SUFFIXES or path.name.startswith("."):
                continue
        kept.append(name)
    return kept


def digests(paths, by_time=()) -> dict[str, str]:
    """Each file's own hash, to tell after a step which of them is no longer what it was."""
    light = {str(p) for p in by_time}
    return {str(p): fingerprint([] if str(p) in light else [p], by_time=[p]) for p in map(Path, paths)}


def read_state(path: Path) -> dict:
    try:
        state = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return state if isinstance(state, dict) and state.get("version") == STATE_VERSION else {}


# ------------------------------------------------------------------ a stage's line


def row(stage: str, status: str, summary: str = "", problems=(), seconds: float = 0.0, **more) -> dict:
    return {
        "stage": stage,
        "status": status,
        "seconds": round(seconds, 2),
        "summary": VERDICT_WORDS.sub(lambda m: m.group(0).lower(), summary),
        "problems": list(problems),
        **more,
    }


def violation_lines(report: Path, groups: tuple[str, ...]) -> list[str]:
    """Each error of a KiCad report as 1 line: its rule, what KiCad says, the place, and the items (a
    track's net, a pad's part) it names."""
    try:
        data = json.loads(report.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return []
    units = data.get("coordinate_units", "mm")
    found = [v for g in groups for v in data.get(g, [])]
    found += [v for sheet in data.get("sheets", []) for v in sheet.get("violations", [])]
    lines = []
    for v in found:
        if str(v.get("severity", "")).lower() != "error":
            continue
        items = v.get("items", [])
        pos = next((i["pos"] for i in items if isinstance(i.get("pos"), dict)), None)
        at = f" at ({pos.get('x', 0):g}, {pos.get('y', 0):g}) {units}" if pos else ""
        named = "; ".join(str(i.get("description", "")) for i in items if i.get("description"))
        lines.append(f"error: {v.get('type')}: {v.get('description')}{at}" + (f": {named}" if named else ""))
    return lines


def design_rows(code: int, summary: dict, took: dict[str, float]) -> list[dict]:
    """The design step's answer as the 3 stages it holds: the files, the placement, the route."""
    red = " ".join(summary.get("red", []))
    problems = [f"file: {p}" for p in summary.get("file_problems", [])]
    problems += [f"via: {p}" for p in summary.get("via_problems", [])]
    problems += [f"part: {p}" for p in summary.get("part_problems", [])]
    problems += [f"sim: {p}" for p in summary.get("sim_problems", [])]
    problems += [f"pull: {p}" for p in summary.get("pulls", [])] if "floating" in red else []
    said = f"{summary.get('parts', '?')} parts, {summary.get('nets', '?')} nets"
    if summary.get("file_problems"):
        said = "the design file did not load; nothing is written"
    spent = took.get("load", 0.0) + took.get("write", 0.0)
    placed = summary.get("placement")
    if placed:
        spent = max(0.0, spent - float(placed.get("seconds", 0.0)))
    rows = [row("generate", "fail" if problems else "pass", said, problems, spent)]
    if placed:
        rows.append(
            row(
                "place",
                "fail" if placed.get("problems") else "pass",
                f"{placed.get('placed')} parts by rules, {placed.get('airwire_mm')} mm of airwire"
                + (", the places read from build/place-cache.json" if placed.get("cached") else ""),
                placed.get("problems", []),
                float(placed.get("seconds", 0.0)),
            )
        )
    else:
        rows.append(row("place", "skip", "the design names no placement rules (tools/placer.py)"))
    r = summary.get("route") or {}
    spent = took.get("route", 0.0) + took.get("count", 0.0)
    # The line that says which router ran and why (design --route's `router:` line), on every route row.
    chosen = f" (router: {r['chosen']})" if r.get("chosen") else ""
    if "skip" in r:
        rows.append(row("route", "skip", r["skip"] + chosen, seconds=spent, engine_missing=True))
    elif "failed" in r:
        rows.append(row("route", "fail", "the route failed" + chosen, [r["failed"]], spent))
    elif r.get("worse"):
        # A route that left the board worse (more connections open, or as many and more DRC errors):
        # design --route kept the board before.
        w = r["worse"]
        errors = (
            (f" and {w['after_errors']} DRC error(s)", f" and {w['before_errors']}")
            if "after_errors" in w
            else ("", "")
        )
        said = (
            f"not kept: it left {w['after']} unconnected{errors[0]} where the board held "
            f"{w['before']}{errors[1]}{chosen}"
        )
        rows.append(row("route", "fail", said, [f"the route's board: {w['attempt']}"], spent))
    elif r.get("not_judged"):
        # No kicad-cli: the route could not be compared with the board before, which design --route kept
        # (M374). An absent engine: skip, never pass.
        rows.append(row("route", "skip", r["before"] + chosen, seconds=spent, engine_missing=True))
    elif "refused" in r:
        # Hand copper the router would wait on to its time limit (Design.route_problems): no router
        # started and no file is written, so the judgments below read the files of the route before.
        said = "the route is refused: no router started, nothing is written" + chosen
        rows.append(row("route", "fail", said, [f"route refused: {p}" for p in r["refused"]], spent))
    elif not r:
        rows.append(row("route", "fail" if code == 1 and not problems else "skip", "not routed"))
    else:
        left = r.get("unconnected")
        lines = [
            f"open: {n['net']} ({n['open']} open, {' to '.join(n.get('ends') or ['?'])}, "
            f"{n.get('mm', 0):g} mm): {n['cause']}"
            for n in r.get("open_nets", [])
        ]
        if r.get("unrouted") and not lines:
            lines = [f"{r['unrouted']} unrouted, by the router's count; its log: {r.get('log')}"]
        # A board router's own copper that broke a rule (design --route's `router rule:` lines) fails
        # the route: the placement is not where the fix is.
        breaks = r.get("rule_breaks") or []
        lines += [
            f"router rule: {r.get('router')}'s copper breaks {b['kind']} {b['count']} time(s) ({b['rule']})"
            for b in breaks
        ]
        counted = "unconnected not counted (no kicad-cli)" if left is None else f"{left} unconnected"
        said = f"{r.get('segments')} segments, {r.get('vias')} vias, {counted}"
        said += f", by {r['router']}" if r.get("router") else ""
        said += f" ({r['chosen']})" if r.get("chosen") else f" ({r['auto']})" if r.get("auto") else ""
        said += ", the routed copper kept for this router input" if r.get("reused") else ""
        failed = left or r.get("unrouted") or breaks
        # Open connections no kicad-cli counted are not judged: skip, never pass (M374).
        status = "fail" if failed else "skip" if left is None else "pass"
        more = {"engine_missing": True} if status == "skip" else {}
        rows.append(row("route", status, said, lines, spent, **more))
    return rows


def router_key(cli, name: str) -> str:
    """The router `check` routes with, as its record's key holds it: the name and each version that
    may run (both of `auto`'s), so a route kept for one router is never the record of another."""
    routers = cli.routers()
    names = [routers.FREEROUTING, "tracewright"] if name == routers.AUTO else [name]
    return "router " + " ".join(f"{n} {routers.find(n).version() or 'absent'}" for n in names)


def run_design(
    cli, design: Path, router: str | None = None, no_cache: bool = False
) -> tuple[int, dict, dict[str, float]]:
    """`workcenter design <design> --route --router <router>`, in this process, its summary read and
    nothing printed. A design file Python itself refuses (a syntax error, a name that is not there) is 1
    `file:` line."""
    args = argparse.Namespace(
        command="design", design=str(design), out=None, route=True, json=True, check=False, **ROUTE
    )
    args.router, args.rules_only, args.reuse = router or cli.routers().DEFAULT, False, True
    args.no_cache = no_cache
    before = len(timings.stages())
    said = io.StringIO()
    try:
        with contextlib.redirect_stdout(said):
            code = cli.cmd_design(args)
        # The summary is the object that starts a line: a design file may print lines of its own before.
        text = said.getvalue()
        summary = json.loads(text[text.index("{") if text.startswith("{") else text.index("\n{") + 1 :])
    except SystemExit as exc:
        code, summary = 1, {"file_problems": [str(exc)]}
    except Exception as exc:  # the design file is the project's code: any error of it is its own
        frames = [f for f in traceback.extract_tb(exc.__traceback__) if Path(f.filename).resolve() == design]
        line = getattr(exc, "lineno", None) if isinstance(exc, SyntaxError) else None
        line = line or (frames[-1].lineno if frames else None)
        where = f"line {line}: " if line else ""
        code, summary = 1, {"file_problems": [f"{where}{type(exc).__name__}: {exc}"]}
    took: dict[str, float] = {}
    for st in timings.stages()[before:]:
        took[st["name"]] = took.get(st["name"], 0.0) + st["seconds"]
    return code, summary, took


def judge(cli, name: str, project, out: Path) -> list[dict]:
    """1 judgment, as its gate runs it, and its line (2 for DRC: the legend is judged with it)."""
    with timings.stage(name):
        if name == "erc":
            result = cli.gate_erc(project, out)
        elif name == "drc":
            result = cli.gate_drc(project, out)
        else:
            result = cli.gate_sim(project, out, nominal=True)
    more = {"engine_missing": True} if result.details.get("engine_missing") else {}
    status = result.status if result.status in ("pass", "fail", "skip") else "error"
    failures = list(result.details.get("failures", []))
    if name == "erc":
        lines = violation_lines(out / "erc.json", ()) + failures if status == "fail" else []
        return [
            row("erc", status, result.summary, lines, result.seconds, report=str(out / "erc.json"), **more)
        ]
    if name == "sim":
        lines = failures or ([result.summary] if status == "error" else [])
        return [row("sim", status, result.summary, lines, result.seconds, report=str(out / "sim"), **more)]
    text = result.details.get("legend") or {}
    if status in ("skip", "error"):
        lines = [str(result.details.get("stderr", "")).strip()[-300:]] if status == "error" else []
        return [
            row("drc", status, result.summary, [ln for ln in lines if ln], result.seconds, **more),
            row("legend", "skip", f"not run: {result.summary}"),
        ]
    inked = list(text.get("failures", []))
    groups = ("violations", "unconnected_items", "schematic_parity")
    lines = violation_lines(out / "drc.json", groups) if status == "fail" else []
    lines += [f for f in failures if f not in inked]
    kicad = result.summary.split(", legend (")[0]
    bored = result.details.get("holes") or {}
    if bored.get("lines") or bored.get("failures"):
        kicad += f", {bored['summary']}"
    apart = result.details.get("isolation") or {}
    if apart.get("lines") or apart.get("failures"):
        kicad += f", {apart['summary']}"
    return [
        row(
            "drc",
            "fail" if status == "fail" and (lines or not text.get("red")) else "pass",
            kicad,
            lines,
            result.seconds,
            report=str(out / "drc.json"),
        ),
        row(
            "legend",
            "fail" if text.get("red") else "pass",
            str(text.get("summary", "")),
            inked,
            report=f"workcenter legend {project.dir}",
        ),
    ]


# ------------------------------------------------------------------ check


def cmd_check(args, cli) -> int:
    t0 = time.monotonic()
    named = Path(args.project).resolve()
    folder = named if named.is_dir() else named.parent
    design = named if named.is_file() and named.suffix == ".py" else folder / "design.py"
    if not design.is_file():
        design = None
        if not folder.is_dir() or not any(folder.glob("*.kicad_*")):
            raise SystemExit(f"check: {named}: no design file and no KiCad project")
    out = folder / "build" / "check"
    state_file = out / "state.json"
    state = {} if args.force else read_state(state_file)
    kept = state.get("stages", {})
    rows: dict[str, dict] = {}

    def unchanged(stage: str, key: str) -> bool:
        """Whether the stage's last run passed on these files: its line is then the record's. A design
        with no placement rules has nothing to place, on these files too."""
        was = kept.get(stage)
        idle = stage == "place" and bool(was) and was.get("status") == "skip"
        if key is None or not was or was.get("key") != key or not (was.get("status") == "pass" or idle):
            return False
        rows[stage] = was["row"] if idle else {**was["row"], "status": "unchanged", "seconds": 0.0}
        return True

    router = getattr(args, "router", None) or cli.routers().DEFAULT
    with timings.stage("hash"):
        # The router and its version are in the design step's key: a route by another router, or by
        # another version of it, is not this one's record.
        via = via_key(cli) + " " + router_key(cli, router)
        modules, reads = state.get("modules", []), state.get("reads", [])
        read_before = [design, *design_inputs(folder), *modules] if design else []
        design_key = fingerprint(read_before, via, by_time=reads) if design else ""
        same_design = (
            design is not None
            and state.get("generated") == fingerprint(generated(folder))
            and all([unchanged(s, design_key) for s in ("generate", "place", "route")])
        )
        keys = judgment_keys(cli, folder, via) if same_design or design is None else {}
    refused = None
    moved: list[str] = []
    if design is None:
        for stage in ("generate", "place", "route"):
            rows[stage] = row(stage, "skip", "no design file: the project is judged as it stands")
    elif not same_design:
        # The files are hashed before the step, 1 by 1: a design file saved while its route runs
        # (30 to 130 s) must not be recorded as the one these stages are of.
        before, started = digests([*read_before, *reads], reads), int(clock.stamp() * 1e9)
        with watching() as seen:
            code, summary, took = run_design(cli, design, router, getattr(args, "no_cache", False))
        for r in design_rows(code, summary, took):
            rows[r["stage"]] = r
        # The record holds the modules the step imported and the files it opened this time. A file it
        # wrote itself (a body it generates) is its own to change.
        modules, reads = own_modules(cli, folder), outside_reads(cli, folder, seen)
        after = digests([*before, *modules, *reads], reads)
        moved = [p for p, sha in before.items() if p not in seen[1] and after[p] != sha]
        for name in (p for p in after if p not in before and Path(p).is_file()):
            if os.stat(name).st_mtime_ns >= started:  # first read in this run, and changed since it began
                moved.append(name)
        design_key = (
            None if moved else fingerprint([design, *design_inputs(folder), *modules], via, by_time=reads)
        )
        if summary.get("file_problems"):
            refused = "not run: the design file did not load"
        keys = judgment_keys(cli, folder, via)
    project = None
    if refused is None:
        try:
            project = cli.find_project(str(folder))
        except SystemExit as exc:
            refused = f"not run: {exc}"
    if project is None:
        for stage in ("route", "erc", "drc", "legend", "sim"):
            rows.setdefault(stage, row(stage, "skip", refused))
    else:
        todo = [name for name in ("erc", "drc", "sim") if not unchanged(name, keys[name])]
        if "drc" not in todo and not unchanged("legend", keys["drc"]):
            todo.append("drc")
        elif "drc" in todo:
            rows.pop("legend", None)
        out.mkdir(parents=True, exist_ok=True)
        # One after the other: each starts kicad-cli on this project (SIM for a netlist), and whether
        # 2 kicad-cli runs on 1 project are safe together is not proven (its .kicad_prl).
        for name in sorted(todo, key=("erc", "drc", "sim").index):
            for r in judge(cli, name, project, out):
                rows[r["stage"]] = r
    ordered = [rows[s] for s in STAGES]
    # The record: each stage's line under the hash of what it read. A stage not run keeps its record.
    of = {"generate": design_key, "place": design_key, "route": design_key, "legend": keys.get("drc")}
    record = {
        "version": STATE_VERSION,
        "generated": fingerprint(generated(folder)),
        "modules": modules,
        "reads": reads,
        "stages": {
            r["stage"]: kept[r["stage"]]
            if r["status"] == "unchanged"
            else {"key": of.get(r["stage"], keys.get(r["stage"])), "status": r["status"], "row": r}
            for r in ordered
        },
    }
    with contextlib.suppress(OSError):
        out.mkdir(parents=True, exist_ok=True)
        state_file.write_text(json.dumps(record, indent=1) + "\n", encoding="utf-8")
    failed = [r for r in ordered if r["status"] in ("fail", "error")]
    absent = [r for r in ordered if r.get("engine_missing")]
    code = 1 if failed else 2 if absent else 0
    seconds = round(time.monotonic() - t0, 2)
    gates = f"workcenter gates {cli.hostos.shell_word(str(args.project if named.is_dir() else folder))}"
    name = project.name if project else folder.name
    note = f"Not a gate: only `{gates}` gives a verdict."
    # The run's line in the timing log says what check came to, not what its design step did; the
    # design step's own reasons (a refused route, an open net) are already in it.
    timings.note(
        result=f"{len(failed)} of {len(ordered)} stages failed",
        why=[
            f"{r['stage']}: {r['summary']}" for r in failed if r["stage"] in ("erc", "drc", "legend", "sim")
        ],
    )
    if args.json:
        print(
            json.dumps(
                {
                    "project": str(folder),
                    "name": name,
                    "stages": ordered,
                    "seconds": seconds,
                    "gate": False,
                    "note": note,
                    "changed_while_running": sorted(moved),
                },
                indent=2,
            )
        )
        return code
    print(f"check {name}  ({design or folder})")
    for r in ordered:
        print(f"{r['stage']:<9} {SAID[r['status']]:<17} {r['seconds']:>6.1f}s  {r['summary']}".rstrip())
        for line in r["problems"][:SHOWN]:
            print(f"    - {line}")
        if len(r["problems"]) > SHOWN:
            where = r.get("report") or f"workcenter design {design} --route"
            print(f"    - {len(r['problems']) - SHOWN} more; the report: {where}")
    same = sum(r["status"] == "unchanged" for r in ordered)
    skipped = sum(r["status"] == "skip" for r in ordered)
    counts = f"{len(failed)} of {len(ordered)} stages failed"
    counts += f", {same} unchanged" if same else ""
    counts += f", {skipped} skipped" if skipped else ""
    for path in sorted(moved):
        print(
            f"check {name}: {path} changed while the design step ran: generate, place and route are of "
            "the file before the change, and the next check runs them again."
        )
    print(f"check {name}: {counts}, in {seconds:.1f} s. {note}")
    return code


# ------------------------------------------------------------------ finish
#
# What each step writes. A board is the project itself or a board 1 folder down (doctools.boards_of).
# Every step but docs starts kicad-cli on a board's project (SIM and verify for a netlist, costs for a
# BOM), and kicad-cli may write that project's .kicad_prl. So no 2 steps run at once on 1 board: the
# waves are the gates, costs, pictures, then sources and verify, then docs, and only in the 4th do
# steps run at once, 1 lane per board, a board's own steps one after the other.
#
#   gates     <board>/build/ (erc.json, drc.json, sim/, fab/, gates.json), and <project>/docs/gates.md
#             between its markers. 1 board after the other: they share the report file.
#   pictures  <board>/build/render/ and build/pictures/, <project>/docs/*.png, *.gif and docs/layers/,
#             and what the project's scene scripts write.
#   costs     <repo>/parts/lists/, each board's build/procure/, and the Markdown files that hold a
#             `workcenter costs` marker (never docs/gates.md's own blocks). `procure`: build/procure/.
#   sources   <board>/build/sources/.
#   verify    <board>/build/verify.json and build/sim/, which the gates wrote before and no later step
#             reads.
#   docs      <project>/CONTENTS.md and datasheets/. It reads costs' lists, pictures.json, docs/ and
#             the verification package, so it runs last.

STEPS = ("gates", "export", "pictures", "costs", "sources", "verify", "docs")
STATUS_WORD = re.compile(r"^(PASS|FAIL|SKIP|ERROR)\s+\S+\s+(.*?)(?:\s+\[[\d.]+s\])?$")


def run_command(cli, words: list[str], log: Path) -> tuple[int, str]:
    """1 `workcenter` command as a process of its own, its output kept in `log`. It runs inside this
    run's turn on the engine lock (tools/enginelock.py): it does not wait for it again."""
    proc = subprocess.run(
        [sys.executable, str(cli.SRC_DIR / "tools" / "workcenter"), *words],
        capture_output=True,
        text=True,
        check=False,
        env={**os.environ, "PYTHONDONTWRITEBYTECODE": "1"},
    )
    text = proc.stdout + proc.stderr
    with contextlib.suppress(OSError):
        log.parent.mkdir(parents=True, exist_ok=True)
        log.write_text(text, encoding="utf-8")
    return proc.returncode, proc.stdout


def said_line(step: str, text: str) -> str:
    """What a command's output says in 1 line: the last line of a command that ends with its verdict,
    else the summary of its status line."""
    lines = [ln.strip() for ln in text.splitlines() if ln.strip()]
    if not lines:
        return "no output"
    if step in ("gates", "verify"):
        return lines[-1]
    for ln in lines:
        found = STATUS_WORD.match(ln)
        if found:
            return found.group(2)
    return lines[-1]


def plan(cli, folder: Path, doctools) -> tuple[list[dict], dict[str, str]]:
    """The steps the project is set up for, each with its command's words, and for each step it is not
    set up for, why. A step with several boards is 1 task per board."""
    boards = doctools.boards_of(folder)
    versioned = bool(doctools.VERSION_RE.match(folder.name))
    repo = folder.parent if versioned else None
    catalog = repo / "parts" / "catalog.csv" if repo else None
    tasks, absent = [], {}

    def task(step: str, wave: int, words: list[str], board=None) -> None:
        label = step if board is None or len(boards) == 1 else f"{step} {board.label}"
        lane = board.id if board is not None else ""
        tasks.append({"step": step, "label": label, "wave": wave, "lane": lane, "words": words})

    report = folder / "docs" / "gates.md"
    for b in boards:
        task("gates", 0, ["gates", str(b.path), "--report", str(report)], b)
    if (folder / doctools.PICTURES_FILE).is_file():
        task("pictures", 2, ["pictures", str(folder)])
    else:
        absent["pictures"] = (
            f"no {doctools.PICTURES_FILE}: `workcenter pictures {cli.hostos.shell_word(str(folder))}` "
            "writes one with the defaults "
            "(PROCESSES.md P23)"
        )
    own_parts = [b for b in boards if (b.path / "parts.csv").is_file()]
    if catalog is not None and catalog.is_file():
        task("costs", 1, ["costs", str(repo)])
    elif own_parts:
        for b in own_parts:
            task("costs", 1, ["procure", str(b.path)], b)
    else:
        absent["costs"] = (
            "no parts/catalog.csv beside the version folders and no parts.csv in the project "
            "(the procurement skill)"
        )
    library = cli.find_sources(folder)
    if library is None:
        absent["sources"] = "no library/sources.csv at or above the project (PROCESSES.md P27)"
    for b in boards if library is not None else []:
        words = ["sources", str(b.path)]
        # A version's parts are the files `costs` prices it with; a project's own parts.csv is the default.
        named = [repo / "parts" / "version" / f"{b.id}.csv", catalog] if catalog is not None else []
        for parts in [p for p in named if p.is_file()]:
            words += ["--parts", str(parts)]
        task("sources", 3, words, b)
    packaged = [b for b in boards if (b.path / "verification").is_dir()]
    for b in packaged:
        task("verify", 3, ["verify", str(b.path), "--strict"], b)
    if not packaged:
        absent["verify"] = (
            "no verification/ folder: `workcenter verify <project> --init` starts one (PROCESSES.md P28)"
        )
    if library is not None and catalog is not None and catalog.is_file():
        task("docs", 4, ["docs", str(folder)])
    else:
        absent["docs"] = (
            "CONTENTS.md and datasheets/ need library/sources.csv and the priced lists of `workcenter costs`"
        )
    return tasks, absent


def export_row(boards, cli) -> dict:
    """EXPORT ran as the gates' last gate: its line comes from each board's gates.json."""
    said, status, seconds = [], "pass", 0.0
    for b in boards:
        try:
            results = json.loads((b.path / "build" / "gates.json").read_text(encoding="utf-8"))
        except (OSError, ValueError):
            results = []
        found = next((r for r in results if r.get("gate") == "export"), None)
        if found is None:
            status = "fail"
            said.append(f"{b.label}: no export in build/gates.json")
            continue
        seconds += float(found.get("seconds", 0.0))
        if found.get("status") != "pass":
            status = "fail" if found.get("status") != "skip" or status == "fail" else "skip"
        said.append(f"in gates: {found.get('summary')} ({b.path / 'build' / 'fab'})")
    return {
        "step": "export",
        "label": "export",
        "status": status,
        "seconds": seconds,
        "what": "; ".join(said),
    }


def cmd_finish(args, cli) -> int:
    t0 = time.monotonic()
    doctools = cli.doctools()
    folder = Path(args.project).resolve()
    if not folder.is_dir():
        raise SystemExit(f"finish: {folder} is not a folder")
    boards = doctools.boards_of(folder)
    if not boards:
        raise SystemExit(f"finish: {folder} holds no KiCad project, and no folder under it does")
    logs = folder / "build" / "finish"
    tasks, absent = plan(cli, folder, doctools)
    done: list[dict] = []

    def run(task: dict) -> dict:
        t = time.monotonic()
        log = logs / (task["label"].replace(" ", "-") + ".log")
        with timings.stage(task["label"]):
            code, text = run_command(cli, task["words"], log)
        status = {0: "pass", 2: "skip"}.get(code, "fail")
        return {
            "step": task["step"],
            "label": task["label"],
            "status": status,
            "seconds": round(time.monotonic() - t, 2),
            "what": said_line(task["step"], text),
            "command": "workcenter " + " ".join(cli.hostos.shell_word(w) for w in task["words"]),
            "log": str(log),
        }

    # The gates first, 1 board after the other. Nothing else runs on a board that is not GREEN.
    for task in [t for t in tasks if t["wave"] == 0]:
        done.append(run(task))
    passed = all(r["status"] == "pass" for r in done)
    if passed:
        done.append(export_row(boards, cli))
        for wave in (1, 2, 3, 4):
            # 1 lane per board: a lane's steps one after the other, the lanes at once.
            lanes: dict[str, list[dict]] = {}
            for t in tasks:
                if t["wave"] == wave:
                    lanes.setdefault(t["lane"], []).append(t)
            with ThreadPoolExecutor(max_workers=max(1, min(args.jobs or 4, len(lanes) or 1))) as pool:
                for ran in pool.map(lambda lane: [run(t) for t in lane], lanes.values()):
                    done += ran
    else:
        why = "not run: the gates are not GREEN"
        done.append({"step": "export", "label": "export", "status": "not run", "seconds": 0.0, "what": why})
        for task in [t for t in tasks if t["wave"] > 0]:
            done.append({**{k: task[k] for k in ("step", "label")}, "status": "not run", "seconds": 0.0})
            done[-1]["what"] = why
    for step, why in absent.items():
        done.append({"step": step, "label": step, "status": "not set up", "seconds": 0.0, "what": why})
    done.sort(key=lambda r: STEPS.index(r["step"]))
    failed = [r for r in done if r["status"] == "fail"]
    skipped = [r for r in done if r["status"] == "skip"]
    code = 1 if failed or (not passed and not skipped) else 2 if skipped else 0
    seconds = round(time.monotonic() - t0, 2)
    ran = [r for r in done if r["status"] in ("pass", "fail", "skip") and r["step"] != "export"]
    # The run's line in the timing log says what finish came to, and each step that did not pass with
    # what its command said: the commands it starts write their stages into this line, not their result.
    timings.note(
        result=f"{len(failed)} of {len(ran)} steps failed",
        why=[f"{r['label']}: {r['what']}" for r in failed + skipped],
    )
    left = person_list(done, folder, passed, cli.hostos.shell_word(str(folder)))
    with contextlib.suppress(OSError):
        logs.mkdir(parents=True, exist_ok=True)
        (folder / "build" / "finish.json").write_text(
            json.dumps({"project": str(folder), "steps": done, "seconds": seconds, "left": left}, indent=2)
            + "\n",
            encoding="utf-8",
        )
    if args.json:
        print(json.dumps({"project": str(folder), "steps": done, "seconds": seconds, "left": left}, indent=2))
        return code
    width = max(len(r["label"]) for r in done)
    print(f"finish {folder.name}")
    print(f"{'step':<{width}}  {'status':<10}  {'seconds':>7}  what")
    for r in done:
        print(f"{r['label']:<{width}}  {r['status'].upper():<10}  {r['seconds']:>7.1f}  {r['what']}")
    print("left for a person:")
    for line in left:
        print(f"  - {line}")
    summed = sum(r["seconds"] for r in ran)
    print(
        f"finish {folder.name}: {len(ran)} ran, {len(failed)} failed, {len(absent)} not set up, in "
        f"{seconds:.1f} s (their own times add up to {summed:.1f} s). The logs: {logs}"
    )
    return code


def person_list(done: list[dict], folder: Path, passed: bool, word: str) -> list[str]:
    """What no command does: each failed step's answer, each step to set up, and the looks, the order
    and the close-out a person owes a finished version. `word` is the folder as a shell takes it."""
    left = []
    if not passed:
        left.append(f"Bring the gates to GREEN first: `workcenter next {word}` names the step.")
    for r in done:
        if r["status"] in ("fail", "skip") and r["step"] != "export":
            left.append(f"{r['label']} did not pass: read {r['log']}, answer it, run `{r['command']}`.")
        elif r["status"] == "not set up" and passed:
            left.append(f"{r['label']} is not set up: {r['what']}.")
    if any(r["step"] == "pictures" and r["status"] == "pass" for r in done):
        left.append(
            f"Look at each picture in {folder / 'docs'}, and at the 4 test frames of each GIF "
            f"(`workcenter pictures {word} --frames 4`); the README shows them (PROCESSES.md P23)."
        )
    if passed:
        left.append(
            "Read the fab's files (build/fab/ of each board) before the order: the fabrication skill. "
            "A person places the order."
        )
        left.append("Commit what the commands wrote and close out the change (PROCESSES.md P14).")
    return left


# ------------------------------------------------------------------ the parser


def register(sub, cli) -> None:
    """Add `check` and `finish` to Via's parser; each sets `run` to its handler."""
    text = (
        "the fast loop between 2 gate runs, and no gate: generate the project from its design file, "
        "route it, and run ERC, DRC with the legend, and SIM as written (no corner), each stage only "
        "when a file it reads changed since its last pass; prints 1 line per stage and a failed stage's "
        "first problems; exit 0 none failed, 1 a stage failed, 2 an engine is absent. Writes the KiCad "
        "files as `design --route` does, and build/check/ (state.json, erc.json, drc.json, sim/); "
        "never build/gates.json"
    )
    p = sub.add_parser("check", help=text, description=text[0].upper() + text[1:] + ".")
    p.add_argument("project", help="the design file, or the project's folder")
    p.add_argument(
        "--force", action="store_true", help="run every stage, whatever the record of the last run says"
    )
    p.add_argument(
        "--router",
        choices=cli.routers().CHOICES,
        default=cli.routers().DEFAULT,
        help="the router of the route stage, as `design --route --router` takes it (default auto); a route "
        "that leaves the board worse (more connections open, or as many and more DRC errors) is not kept",
    )
    p.add_argument(
        "--no-cache",
        action="store_true",
        help="place by the rules again, as `design --no-cache` does, not from build/place-cache.json",
    )
    p.set_defaults(run=lambda a: cmd_check(a, cli))

    text = (
        "what a finished version needs, on a board whose gates pass: `gates --report docs/gates.md`, "
        "then `costs` (or `procure`), `pictures`, `sources` and `verify --strict` (the boards of a "
        "version at once, 1 board's steps one after the other), then `docs`; "
        "a step the project is not set up for is named `not set up`; prints 1 table and what is left "
        "for a person; exit 0 every step passed, 1 a step failed or the gates are not GREEN, 2 a step "
        "was skipped for an absent engine. Writes what those commands write, each one's output in "
        "build/finish/<step>.log, and build/finish.json"
    )
    p = sub.add_parser("finish", help=text, description=text[0].upper() + text[1:] + ".")
    p.add_argument("project", help="the project's folder, or a version folder (v0.3) with its boards")
    p.add_argument(
        "--jobs",
        type=cli.job_count,
        default=0,
        help="boards whose steps run at once after the gates (default 4)",
    )
    p.set_defaults(run=lambda a: cmd_finish(a, cli))
