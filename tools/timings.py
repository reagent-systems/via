"""The timing log: 1 JSON line per `workcenter` command, written when the command ends.

A line holds the command, its arguments, the moment it started, its wall seconds, its exit code and the
stages it went through, each with its own seconds: `gates` ERC, DRC, SIM, EXPORT and the read of the
ratings record; `design` load (the design file run), route, write (the files, the pours filled) and
count (the DRC that counts what is open), and inside route each router run (`route: <router>`) and a
board router's fill of the pours of its copy (`route: fill`); `pictures` each render, spin and scene it
drew (boards drawn side by side sum to more than the run's wall seconds); `sim` each deck and each group
of its corners; `mutate` the unmutated run (`build`), the control of a kept build and each mutation
(side by side, so they too sum to more than the wall seconds); `verify`, `docs`, `costs`, `sources`,
`ratings` and `procure` their own (WORKCENTER.md lists them); `check` the hashing of what its stages
read (`hash`), the design step's stages and each judgment it ran (`erc`, `drc`, `sim`); `finish` each
step it started; a long command the wait for the engine lock (`lock`). A line also holds what the
command came to (`result`) and each reason it is not a pass (`why`), when the command says so (`note`).
A command started by another logged command writes into the outer command's line (`INTO`).

The log is `<folder>/build/timings.jsonl`, where the folder is the project the command names (a design
file's folder, a firmware folder's parent board): beside the gates' own reports, in the output folder
the gates already write (AGENTS.md invariant 7). With `--out` the log goes there instead. A command
that names no folder (doctor, fetch, now) is logged only to a file `WORKCENTER_TIMINGS` names; `off`
(or `0`, `no`, `false`) logs nothing. A log that cannot be written loses the line and nothing else: the
command's output and exit code stay what they were.

`workcenter timings <folder>` reads every `build/timings.jsonl` at and under the folder and prints the
runs, total and mean seconds per command and per stage. With `--session` it reads the same logs as
sessions: the machine's seconds against the gaps between commands, which are the time of whoever ran
them, the failed runs by reason, and the time to the first GREEN.

Standard library only, as the CLI is (AGENTS.md invariant 3).
"""

from __future__ import annotations

import contextlib
import datetime
import json
import os
import sys
import tempfile
import time
from pathlib import Path

import clock

ENV = "WORKCENTER_TIMINGS"
OFF = {"0", "off", "no", "false"}
LOG = "timings.jsonl"
# The argument that names a command's folder, in the order they are looked for.
FOLDER_ARGS = ("project", "design", "version", "firmware", "board", "repo")

_stages: list[dict] = []
_notes: dict = {}
# A reason's longest length in the log: 1 line of a report, not a traceback.
WHY_CHARS = 240


def note(result: str | None = None, why: list[str] | None = None, router: str | None = None) -> None:
    """What the running command came to, for its line: `result`, its verdict in a few words (`GREEN`,
    `RED (DRC)`, `2 unconnected`), and `why`, each reason it is not a pass, in the command's own words.
    The session view counts a reason that comes again (`workcenter timings --session`). A later call
    replaces an earlier one's result and adds its reasons. `router`: the line of a route that says which
    router ran and why, as the command printed it; a later call replaces it."""
    try:
        if result is not None:
            _notes["result"] = str(result)[:WHY_CHARS]
        if router is not None:
            _notes["router"] = " ".join(str(router).split())[:WHY_CHARS]
        for reason in why or []:
            _notes.setdefault("why", []).append(" ".join(str(reason).split())[:WHY_CHARS])
    except Exception:  # a note that cannot be kept never fails the command
        pass


@contextlib.contextmanager
def stage(name: str):
    """Time 1 stage of the running command; a stage that raises is timed too."""
    t0 = time.monotonic()
    try:
        yield
    finally:
        _lap[0] = time.monotonic()
        _stages.append({"name": name, "seconds": round(_lap[0] - t0, 3)})


# Where the last stage or lap ended, or the command began.
_lap = [time.monotonic()]


def lap(name: str) -> None:
    """A stage that ends here and began where the last stage or lap ended (the command's start for the
    first): for a long function whose steps follow each other, with no block to put round each."""
    now = time.monotonic()
    _stages.append({"name": name, "seconds": round(now - _lap[0], 3)})
    _lap[0] = now


# A command a `workcenter` command starts (a test command of `mutate`, a script that runs gates) writes
# no line of its own: the outer command names a file here, the inner one appends its line to it, and the
# outer line takes the inner command as a stage, `<command>`, and each of its stages as `<command>: <stage>`.
INTO = "WORKCENTER_TIMINGS_INTO"


def _inner_stages(path: Path) -> list[dict]:
    """The stages the commands started by this one left in `path`; the file is removed."""
    out: list[dict] = []
    try:
        text = path.read_text(encoding="utf-8", errors="replace")
        path.unlink()
    except OSError:
        return out
    for row in text.splitlines():
        try:
            line = json.loads(row)
            command = str(line["command"])
            out.append({"name": command, "seconds": round(float(line["seconds"]), 3)})
            for st in line.get("stages") or []:
                out.append({"name": f"{command}: {st['name']}", "seconds": round(float(st["seconds"]), 3)})
        except (ValueError, KeyError, TypeError):
            continue
    return out


def stages() -> list[dict]:
    """The stages the running command has timed so far, in the order they ended."""
    return list(_stages)


def _folder(args) -> Path | None:
    """The project folder the command names: a file's folder, and the board above a folder that holds no
    board itself (a firmware folder). None when the command names none that exists."""
    for attr in FOLDER_ARGS:
        value = getattr(args, attr, None)
        if not isinstance(value, str) or not value:
            continue
        p = Path(value).resolve()
        if p.is_file():
            p = p.parent
        if not p.is_dir():
            return None
        if not any(p.glob("*.kicad_pro")) and any(p.parent.glob("*.kicad_pro")):
            return p.parent
        return p
    return None


def log_path(args) -> Path | None:
    """Where this command's line goes, or None when nothing is logged."""
    setting = os.environ.get(ENV, "").strip()
    if setting.lower() in OFF:
        return None
    if setting:
        return Path(setting)
    out = getattr(args, "out", None)
    if isinstance(out, str) and out:
        # `design --out` names the project folder it writes; every other `--out` is the output folder.
        out_dir = Path(out).resolve()
        return out_dir / "build" / LOG if getattr(args, "command", None) == "design" else out_dir / LOG
    folder = _folder(args)
    return folder / "build" / LOG if folder else None


def exit_code(exc: BaseException | None, code: object) -> int:
    """The process's exit code for a command that returned `code` or raised `exc`, as Python sets it."""
    if exc is None:
        return code if isinstance(code, int) else 0
    if isinstance(exc, SystemExit):
        if exc.code is None:
            return 0
        return exc.code if isinstance(exc.code, int) else 1
    return 130 if isinstance(exc, KeyboardInterrupt) else 1


class Run:
    code: object = None


@contextlib.contextmanager
def run(args, argv: list[str]):
    """Log 1 command: the body sets `.code` to what the command returned. Never raises on its own."""
    _stages.clear()
    _notes.clear()
    started = clock.stamp()
    t0 = time.monotonic()
    _lap[0] = t0
    box = Run()
    raised: BaseException | None = None
    logged = getattr(args, "command", None) != "timings"
    outer = os.environ.get(INTO, "")
    inner: Path | None = None
    try:
        # A command that is logged gives the commands it starts a file for their lines.
        if logged and not outer and log_path(args) is not None:
            inner = (
                Path(tempfile.gettempdir()) / f"workcenter-timings-{os.getpid()}-{time.monotonic_ns()}.jsonl"
            )
            os.environ[INTO] = str(inner)
    except Exception:
        inner = None
    try:
        yield box
    except BaseException as exc:
        raised = exc
        raise
    finally:
        try:
            if inner is not None:
                os.environ.pop(INTO, None)
                _stages.extend(_inner_stages(inner))
            path = Path(outer) if outer and log_path(args) is not None else log_path(args)
            if path is not None and logged:
                line = {
                    "command": getattr(args, "command", None),
                    "argv": list(argv),
                    "cwd": os.getcwd(),
                    "start": datetime.datetime.fromtimestamp(started)
                    .astimezone()
                    .isoformat(timespec="seconds"),
                    "seconds": round(time.monotonic() - t0, 3),
                    "exit": exit_code(raised, box.code),
                    "stages": list(_stages),
                    **_notes,
                }
                path.parent.mkdir(parents=True, exist_ok=True)
                with open(path, "a", encoding="utf-8") as fh:
                    fh.write(json.dumps(line) + "\n")
        except Exception:  # a log that cannot be written never fails the command
            pass
        _stages.clear()
        _notes.clear()


# ------------------------------------------------------------ the summary


def logs(folder: Path) -> list[Path]:
    """Every timing log at and under `folder`, in a stable order."""
    return sorted(p for p in folder.glob(f"**/build/{LOG}") if p.is_file())


def read(paths: list[Path]) -> tuple[list[dict], int]:
    """The runs the logs hold, and the count of lines that are no run."""
    runs, bad = [], 0
    for path in paths:
        for text in path.read_text(encoding="utf-8", errors="replace").splitlines():
            if not text.strip():
                continue
            try:
                row = json.loads(text)
                float(row["seconds"])
                str(row["command"])
            except (ValueError, KeyError, TypeError):
                bad += 1
                continue
            runs.append(row)
    return runs, bad


def summary(runs: list[dict]) -> list[dict]:
    """1 row per command and per command's stage: runs, failed runs (commands only), total and mean seconds,
    the longest run. A stage met twice in 1 run (a design's 2 route rounds) is 1, its seconds summed."""
    rows: dict[tuple[str, str], dict] = {}

    def add(command: str, name: str, seconds: float, failed: bool) -> None:
        row = rows.setdefault(
            (command, name),
            {"command": command, "stage": name, "runs": 0, "failed": 0, "total": 0.0, "max": 0.0},
        )
        row["runs"] += 1
        row["failed"] += failed
        row["total"] += seconds
        row["max"] = max(row["max"], seconds)

    for r in runs:
        command = str(r["command"])
        add(command, "", float(r["seconds"]), r.get("exit") not in (0, None))
        per: dict[str, float] = {}
        for st in r.get("stages") or []:
            try:
                per[str(st["name"])] = per.get(str(st["name"]), 0.0) + float(st["seconds"])
            except (KeyError, TypeError, ValueError):
                continue
        for name, seconds in per.items():
            add(command, name, seconds, False)
    out = []
    for row in sorted(rows.values(), key=lambda r: (r["command"], r["stage"] != "", -r["total"])):
        row["total"] = round(row["total"], 2)
        row["mean"] = round(row["total"] / row["runs"], 2)
        row["max"] = round(row["max"], 2)
        out.append(row)
    return out


def table(rows: list[dict]) -> list[str]:
    # The stage column is as wide as its longest name: a picture's stage names its file.
    w = max([len("(whole)"), *(len(r["stage"]) for r in rows)])
    lines = [
        f"{'command':<12} {'stage':<{w}} {'runs':>5} {'failed':>6} {'total s':>9} {'mean s':>8} {'max s':>8}"
    ]
    for r in rows:
        name = r["stage"] or "(whole)"
        failed = str(r["failed"]) if not r["stage"] else ""
        lines.append(
            f"{r['command']:<12} {name:<{w}} {r['runs']:>5} {failed:>6} {r['total']:>9.2f} {r['mean']:>8.2f} "
            f"{r['max']:>8.2f}"
        )
    return lines


# ------------------------------------------------------------ the session view

# A gap longer than this many minutes ends a session: the person or the agent went away.
BREAK_MINUTES = 60.0
# The kinds of loop a session counts, in the order they are printed.
LOOPS = ("design", "route", "drc", "gates")
LONGEST_GAPS = 5
# The most reasons the text view prints; the JSON view holds them all.
REASON_ROWS = 10


def _moment(run: dict) -> datetime.datetime | None:
    """The moment a run started, or None for a `start` that is no time."""
    start = run.get("start")
    if not isinstance(start, str):
        return None
    try:
        moment = datetime.datetime.fromisoformat(start)
        moment.timestamp()
    except (ValueError, OverflowError, OSError):
        return None
    return moment


def _seconds(run: dict) -> float:
    """A run's wall seconds; 0 for a value that is no span of time."""
    try:
        seconds = float(run.get("seconds"))
    except (TypeError, ValueError):
        return 0.0
    return seconds if 0 <= seconds < float("inf") else 0.0


def _failed(run: dict) -> bool:
    return run.get("exit") not in (0, None)


def _routed(run: dict) -> bool:
    argv = run.get("argv")
    return str(run.get("command")) == "design" and isinstance(argv, list) and "--route" in argv


def _label(run: dict) -> str:
    """The name a run goes by in the session view: `design --route` for a routed design run."""
    return "design --route" if _routed(run) else str(run.get("command"))


def _result(run: dict) -> str | None:
    result = run.get("result")
    return None if result is None or result == "" else str(result)


def _reasons(run: dict) -> list[str]:
    """Why a failed run failed: each entry of its `why`, else its `result`, else its exit code. A reason
    met twice in 1 run is 1 reason."""
    why = run.get("why")
    reasons = [str(w) for w in why if w not in (None, "")] if isinstance(why, list) else []
    if not reasons:
        reasons = [_result(run) or f"exit {run.get('exit')}"]
    return list(dict.fromkeys(reasons))


def _timed(runs: list[dict]) -> tuple[list[tuple[float, datetime.datetime, dict]], int]:
    """The runs with a start that is a time, in the order they started, and the count of the others."""
    timed, unread = [], 0
    for r in runs:
        moment = _moment(r) if isinstance(r, dict) else None
        if moment is None:
            unread += 1
        else:
            timed.append((moment.timestamp(), moment, r))
    timed.sort(key=lambda t: t[0])
    return timed, unread


def sessions(runs: list[dict], break_seconds: float = BREAK_MINUTES * 60) -> tuple[list[list[dict]], int]:
    """The runs as sessions, and the count of runs whose `start` is no time. A session's runs are in the
    order they started. A gap longer than `break_seconds` between the end of 1 run and the start of the
    next starts a new session: that time is no one's work."""
    timed, unread = _timed(runs)
    out: list[list[dict]] = []
    end = None
    for at, _, r in timed:
        if end is None or at - end > break_seconds:
            out.append([])
        out[-1].append(r)
        end = max(at + _seconds(r), end if end is not None else at)
    return out, unread


def session_view(runs: list[dict]) -> dict:
    """1 session's measure. `machine` is the seconds the commands ran and `agent` the seconds between
    them: the thinking and the editing. A gap runs from the latest end of the runs so far to the next
    start, so 2 runs at once give 0. `gaps` holds the 5 longest."""
    timed, _ = _timed(runs)
    commands: dict[str, dict] = {}
    loops = {kind: {"runs": 0, "failed": 0} for kind in LOOPS}
    counts: dict[tuple[str, str], int] = {}
    gaps: list[dict] = []
    first_green = None
    machine = agent = 0.0
    gap_count = 0
    start = end = last = None  # `last` is the run that ended latest: (end, its start, its seconds, run)
    for n, (at, moment, r) in enumerate(timed, 1):
        seconds, failed, command = _seconds(r), _failed(r), str(r.get("command"))
        if last is None:
            start = at
        elif at > last[0]:
            gap = at - last[0]
            agent += gap
            gap_count += 1
            gaps.append(
                {
                    "seconds": round(gap, 3),
                    "start": (last[1] + datetime.timedelta(seconds=last[2])).isoformat(timespec="seconds"),
                    "before": _label(last[3]),
                    "before_result": _result(last[3]),
                    "after": _label(r),
                }
            )
        if last is None or at + seconds >= last[0]:
            last = (at + seconds, moment, seconds, r)
        end = last[0]
        machine += seconds
        row = commands.setdefault(command, {"runs": 0, "failed": 0, "seconds": 0.0})
        row["runs"] += 1
        row["failed"] += failed
        row["seconds"] += seconds
        kind = "route" if _routed(r) else command
        if kind in loops:
            loops[kind]["runs"] += 1
            loops[kind]["failed"] += failed
        if failed:
            for reason in _reasons(r):
                counts[(_label(r), reason)] = counts.get((_label(r), reason), 0) + 1
        if first_green is None and command == "gates" and (_result(r) or "").startswith("GREEN"):
            first_green = {"seconds": round(at + seconds - start, 3), "run": n, "before": n - 1}
    for row in commands.values():
        row["seconds"] = round(row["seconds"], 3)
    # The most frequent reason first; reasons as frequent stay in the order they were first met.
    failures = [
        {"command": command, "reason": reason, "count": count}
        for (command, reason), count in sorted(counts.items(), key=lambda item: -item[1])
    ]
    gaps.sort(key=lambda g: -g["seconds"])
    return {
        "start": timed[0][2].get("start") if timed else None,
        "end": (last[1] + datetime.timedelta(seconds=last[2])).isoformat(timespec="seconds")
        if last
        else None,
        "wall": round(end - start, 3) if last else 0.0,
        "machine": round(machine, 3),
        "agent": round(agent, 3),
        "runs": len(timed),
        "gap_count": gap_count,
        "commands": commands,
        "loops": loops,
        "failures": failures,
        "first_green": first_green,
        "gaps": gaps[:LONGEST_GAPS],
    }


def session_report(runs: list[dict], break_seconds: float = BREAK_MINUTES * 60) -> dict:
    """Every session's view, and the count of runs no session holds."""
    groups, unread = sessions(runs, break_seconds)
    return {"sessions": [session_view(group) for group in groups], "unread": unread}


def span(seconds: float) -> str:
    """A span of time in its 2 largest units: `2 h 38 min`, `14 min 02 s`, `45 s`, `4.2 s`."""
    if seconds < 9.95:
        return f"{seconds:.1f} s" if round(seconds, 1) else "0 s"
    whole = round(seconds)
    if whole < 60:
        return f"{whole} s"
    if whole < 3600:
        return f"{whole // 60} min {whole % 60:02d} s"
    return f"{whole // 3600} h {whole % 3600 // 60:02d} min"


def session_lines(view: dict, number: int, of: int) -> list[str]:
    """1 session as text: its span, machine time against agent time, the loops, the first GREEN, the
    failures by reason and the longest gaps."""
    try:
        start = datetime.datetime.fromisoformat(view["start"])
        end = datetime.datetime.fromisoformat(view["end"])
    except (TypeError, ValueError):
        return [f"session {number} of {of}: no run with a start time"]
    until = f"{end:%H:%M}" if end.date() == start.date() else f"{end:%Y-%m-%d %H:%M}"
    share = 100 * view["agent"] / view["wall"] if view["wall"] else 0
    loops = "   ".join(
        f"{kind} {view['loops'][kind]['runs']} ({view['loops'][kind]['failed']} failed)" for kind in LOOPS
    )
    lines = [
        f"session {number} of {of}: {start:%Y-%m-%d %H:%M} to {until}, {span(view['wall'])}",
        f"  machine  {span(view['machine'])} in {view['runs']} runs    "
        f"agent  {span(view['agent'])} in {view['gap_count']} gaps ({share:.0f}%)",
        f"  loops    {loops}",
    ]
    green = view["first_green"]
    if green:
        lines.append(f"  first GREEN after {span(green['seconds'])}, at run {green['run']}")
    else:
        lines.append("  no GREEN in this session")
    if view["failures"]:
        lines.append("  failed, by reason:")
        for f in view["failures"][:REASON_ROWS]:
            lines.append(f"    {f['count']:>3}x {f['command']}: {f['reason']}")
        more = len(view["failures"]) - REASON_ROWS
        if more > 0:
            lines.append(f"         and {more} more reason(s), each in --json")
    if view["gaps"]:
        lines.append("  longest gaps:")
        for g in view["gaps"]:
            result = f" ({g['before_result']})" if g["before_result"] else ""
            at = datetime.datetime.fromisoformat(g["start"])
            lines.append(
                f"    {span(g['seconds']):>11}  after {g['before']}{result}, before {g['after']}   {at:%H:%M}"
            )
    return lines


def cmd_session(folder: Path, paths: list[Path], runs: list[dict], bad: int, args) -> int:
    """`workcenter timings <folder> --session`: where the time between the commands went."""
    try:
        minutes = float(getattr(args, "break_minutes", BREAK_MINUTES))
    except (TypeError, ValueError):
        minutes = BREAK_MINUTES
    report = session_report(runs, minutes * 60)
    unread = bad + report["unread"]
    views = report["sessions"]
    if getattr(args, "json", False):
        print(json.dumps({"sessions": views, "unread": unread, "logs": [str(p) for p in paths]}, indent=2))
        return 0
    if not views:
        print(f"timings: no runs logged under {folder} (build/{LOG}; {ENV}={os.environ.get(ENV, '')!s})")
        return 0
    for number, view in enumerate(views, 1):
        for line in session_lines(view, number, len(views)):
            print(line)
    count = sum(view["runs"] for view in views)
    tail = f"; {unread} line(s) not read" if unread else ""
    print(f"{count} runs in {len(views)} sessions, from {len(paths)} log(s) under {folder}{tail}")
    return 0


def cmd_timings(args) -> int:
    folder = Path(args.project).resolve()
    if not folder.is_dir():
        print(f"timings: {folder} is not a folder", file=sys.stderr)
        return 1
    paths = logs(folder)
    runs, bad = read(paths)
    if getattr(args, "session", False):
        return cmd_session(folder, paths, runs, bad, args)
    rows = summary(runs)
    if getattr(args, "json", False):
        print(
            json.dumps(
                {"logs": [str(p) for p in paths], "runs": len(runs), "unread": bad, "rows": rows}, indent=2
            )
        )
        return 0
    if not runs:
        print(f"timings: no runs logged under {folder} (build/{LOG}; {ENV}={os.environ.get(ENV, '')!s})")
        return 0
    for line in table(rows):
        print(line)
    total = sum(float(r["seconds"]) for r in runs)
    unread = f"; {bad} line(s) not read" if bad else ""
    print(f"{len(runs)} runs, {total:.1f} s in all, from {len(paths)} log(s) under {folder}{unread}")
    return 0


def register(sub, cli) -> None:
    """Add `timings` to Via's parser."""
    p = sub.add_parser(
        "timings",
        help="each command's and each stage's runs, total and mean seconds, from the timing logs "
        "(build/timings.jsonl) at and under a folder",
    )
    p.add_argument("project", help="the folder whose logs are read, its nested projects' too")
    p.add_argument(
        "--session",
        action="store_true",
        help="read the log as sessions: the time between the commands, the loops and the ones that "
        "failed with their reasons, the time to the first GREEN, the 5 longest gaps",
    )
    p.add_argument(
        "--break",
        dest="break_minutes",
        type=float,
        default=BREAK_MINUTES,
        metavar="MINUTES",
        help="with --session: a gap longer than this starts a new session (default: 60)",
    )
    p.set_defaults(run=cmd_timings)
