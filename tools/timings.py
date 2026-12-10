"""The timing log: 1 JSON line per `workcenter` command, written when the command ends.

A line holds the command, its arguments, the moment it started, its wall seconds, its exit code and the
stages it went through, each with its own seconds: `gates` ERC, DRC, SIM, EXPORT and the read of the
ratings record; `design` load (the design file run), route, write (the files, the pours filled) and
count (the DRC that counts what is open); `pictures` each render, spin and scene; `check` the hashing of
what its stages read (`hash`), the design step's stages and each judgment it ran (`erc`, `drc`, `sim`);
`finish` each step it started; a long command the wait for the engine lock (`lock`).

The log is `<folder>/build/timings.jsonl`, where the folder is the project the command names (a design
file's folder, a firmware folder's parent board): beside the gates' own reports, in the output folder
the gates already write (AGENTS.md invariant 7). With `--out` the log goes there instead. A command
that names no folder (doctor, fetch, now) is logged only to a file `WORKCENTER_TIMINGS` names; `off`
(or `0`, `no`, `false`) logs nothing. A log that cannot be written loses the line and nothing else: the
command's output and exit code stay what they were.

`workcenter timings <folder>` reads every `build/timings.jsonl` at and under the folder and prints the
runs, total and mean seconds per command and per stage.

Standard library only, as the CLI is (AGENTS.md invariant 3).
"""

from __future__ import annotations

import contextlib
import datetime
import json
import os
import sys
import time
from pathlib import Path

import clock

ENV = "WORKCENTER_TIMINGS"
OFF = {"0", "off", "no", "false"}
LOG = "timings.jsonl"
# The argument that names a command's folder, in the order they are looked for.
FOLDER_ARGS = ("project", "design", "version", "firmware", "board", "repo")

_stages: list[dict] = []


@contextlib.contextmanager
def stage(name: str):
    """Time 1 stage of the running command; a stage that raises is timed too."""
    t0 = time.monotonic()
    try:
        yield
    finally:
        _stages.append({"name": name, "seconds": round(time.monotonic() - t0, 3)})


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
    started = clock.stamp()
    t0 = time.monotonic()
    box = Run()
    raised: BaseException | None = None
    try:
        yield box
    except BaseException as exc:
        raised = exc
        raise
    finally:
        try:
            path = log_path(args)
            if path is not None and getattr(args, "command", None) != "timings":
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
                }
                path.parent.mkdir(parents=True, exist_ok=True)
                with open(path, "a", encoding="utf-8") as fh:
                    fh.write(json.dumps(line) + "\n")
        except Exception:  # a log that cannot be written never fails the command
            pass
        _stages.clear()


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


def cmd_timings(args) -> int:
    folder = Path(args.project).resolve()
    if not folder.is_dir():
        print(f"timings: {folder} is not a folder", file=sys.stderr)
        return 1
    paths = logs(folder)
    runs, bad = read(paths)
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
    p.set_defaults(run=cmd_timings)
