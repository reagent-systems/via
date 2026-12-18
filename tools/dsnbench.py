"""`workcenter bench --contestants <file>`: several routers on 1 DSN per board, each session read back by
Via's own path and judged by KiCad's DRC, in 1 score table.

`workcenter bench` without it routes each board with `design --route` once per router, and each run
writes its own DSN. Here the DSN is written once per board, every contestant is handed a copy of the
same bytes, and only the router differs. A contestant is a FreeRouting-style command line: it reads
`-de <dsn>` and writes `-do <ses>` (FreeRouting, fastroute and Tracewright all take that form). The
contestants file is JSON, a list of:

    {"name": "freerouting-1.9.0", "router": "freerouting"}       a router of tools/routers.py
    {"name": "fastroute", "command": ["/path/fastroute", "-de", "{dsn}", "-do", "{ses}", "-mp", "60"]}

`{dsn}` and `{ses}` are replaced by the run's paths, `{dir}` by its folder. A router is never installed
by this file: the command names a program the user has.

Each run: the session is read with `Design.merge_ses` into a fresh load of the design, the board is
written with `Design.write` (pours filled, islands stitched) and KiCad's DRC judges it. A run past the
time limit is stopped (the whole process group); a session it wrote before the stop is judged and the
row says it was stopped. Standard library only, as the CLI is; the engines run in the commands it
starts.
"""

from __future__ import annotations

import hashlib
import json
import math
import os
import re
import shutil
import subprocess
import sys
import time
from collections import Counter
from pathlib import Path

import hostos
import kicadgen
import routebench
import routers

TABLE_FILE = "dsnbench.md"
RUN_FILE = "run.json"
NAME_RE = re.compile(r"[A-Za-z0-9][A-Za-z0-9._+-]*")
HEADER = (
    "| Board | Router | Run | Time (s) | Peak MB | Unconnected | DRC errors | Error kinds | Vias "
    "| Track (mm) | Session | Same as run 1 |\n|---|---|---|---|---|---|---|---|---|---|---|---|"
)


def read_contestants(path: Path) -> list[dict]:
    """The contestants of a file, each {"name", and "router" or "command"}; ValueError names what is wrong."""
    try:
        data = json.loads(Path(path).read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError) as exc:
        raise ValueError(f"{path} cannot be read: {exc}") from None
    except json.JSONDecodeError as exc:
        raise ValueError(f"{path} is not JSON at line {exc.lineno} column {exc.colno}: {exc.msg}") from None
    if not isinstance(data, list) or not data:
        raise ValueError(f"{path}: a list of contestants, 1 at least")
    seen = set()
    for i, c in enumerate(data, start=1):
        where = f"{path}: contestant {i}"
        if not isinstance(c, dict) or not isinstance(c.get("name"), str) or not NAME_RE.fullmatch(c["name"]):
            raise ValueError(f"{where}: a name of letters, digits, '.', '_', '+' and '-'")
        if c["name"] in seen:
            raise ValueError(f"{where}: {c['name']!r} is named 2 times")
        seen.add(c["name"])
        if ("router" in c) == ("command" in c):
            raise ValueError(f"{where} ({c['name']}): give 'router' or 'command', 1 of them")
        if "router" in c and c["router"] not in routers.ROUTERS:
            raise ValueError(
                f"{where} ({c['name']}): no router {c['router']!r}; 1 of {', '.join(routers.ROUTERS)}"
            )
        if "command" in c:
            cmd = c["command"]
            if not isinstance(cmd, list) or not cmd or not all(isinstance(a, str) for a in cmd):
                raise ValueError(f"{where} ({c['name']}): 'command' is a list of words")
            for key in ("{dsn}", "{ses}"):
                if not any(key in a for a in cmd):
                    raise ValueError(f"{where} ({c['name']}): the command names no {key}")
    return data


def command_of(contestant: dict, dsn: Path, ses: Path, folder: Path, passes: int, threads: int) -> list[str]:
    """The command line of 1 run: a router of tools/routers.py as Via runs it, or the contestant's words."""
    if "router" in contestant:
        return routers.get(contestant["router"]).command(dsn, ses, passes, threads, folder)
    marks = {"{dsn}": str(dsn), "{ses}": str(ses), "{dir}": str(folder)}
    out = []
    for word in contestant["command"]:
        for mark, value in marks.items():
            word = word.replace(mark, value)
        out.append(word)
    return out


def _wait(proc: subprocess.Popen, timeout: float):
    """Wait for `proc` at most `timeout` seconds; its resource usage where the system gives one
    (os.wait4, not on Windows), else None. Raises subprocess.TimeoutExpired."""
    end = time.monotonic() + timeout
    while True:
        if hasattr(os, "wait4"):
            pid, status, usage = os.wait4(proc.pid, os.WNOHANG)
            if pid:
                proc.returncode = os.waitstatus_to_exitcode(status)
                return usage
        elif proc.poll() is not None:
            return None
        if time.monotonic() > end:
            raise subprocess.TimeoutExpired(proc.args, timeout)
        time.sleep(0.1)


def run_limited(cmd: list[str], cwd: Path, log: Path, limit: float) -> dict:
    """Run 1 router in a process group of its own, its output into `log`. At `limit` seconds the group is
    asked to stop (fastroute and Tracewright then write their best board so far), and killed 10 s
    later. Returns the exit code (None when stopped), the seconds, the peak resident memory in MB of
    the router and what it waited for (None where the system cannot say) and how it was stopped."""
    t0 = time.monotonic()
    usage = None
    with open(log, "wb") as out:
        proc = subprocess.Popen(cmd, cwd=cwd, stdout=out, stderr=subprocess.STDOUT, **hostos.own_group())
        stopped = ""
        try:
            usage = _wait(proc, limit)
        except subprocess.TimeoutExpired:
            stopped = "asked to stop at the time limit"
            try:
                hostos.stop_tree(proc)
            except OSError:
                pass  # the group is gone, or Windows has no console to send the stop to: killed below
            try:
                usage = _wait(proc, 10)
            except subprocess.TimeoutExpired:
                stopped = "killed at the time limit"
                hostos.kill_tree(proc)
                usage = _wait(proc, 60)
    # Linux gives ru_maxrss in KiB, macOS in bytes.
    per_mb = 1024 * 1024 if sys.platform == "darwin" else 1024
    return {
        "exit": None if stopped else proc.returncode,
        "seconds": round(time.monotonic() - t0, 2),
        "peak_mb": round(usage.ru_maxrss / per_mb, 1) if usage is not None else None,
        "stopped": stopped,
    }


def judge(design_path: Path, ses: Path, board_dir: Path) -> dict:
    """Read a session into a fresh load of the design, write the board and count what KiCad's DRC finds."""
    design = kicadgen.load_design(design_path)
    hand_segments, hand_vias = len(design.segments), len(design.vias)
    segments, vias = design.merge_ses(ses.read_text(encoding="utf-8"))
    shutil.rmtree(board_dir, ignore_errors=True)
    design.write(board_dir)
    pcb = board_dir / f"{design.name}.kicad_pcb"
    report = kicadgen.drc_report(pcb)
    (board_dir / "drc.json").write_text(json.dumps(report, indent=1), encoding="utf-8")
    kinds = Counter(v.get("type", "?") for v in report.get("violations", []) if v.get("severity") == "error")
    copper = kicadgen.board_copper(pcb)
    return {
        "status": "judged",
        "hand_segments": hand_segments,
        "hand_vias": hand_vias,
        "router_segments": segments,
        "router_vias": vias,
        "unconnected": len(report.get("unconnected_items", [])),
        "drc_errors": sum(kinds.values()),
        "error_kinds": dict(sorted(kinds.items())),
        "vias": len(copper["vias"]),
        "track_mm": round(sum(math.dist(s[1], s[2]) for s in copper["segments"]), 1),
    }


def bench_board(design: Path, contestants: list[dict], out: Path, args) -> list[dict]:
    """Every contestant on 1 DSN of `design`, `args.repeat` times each."""
    label = routebench.label_of(design)
    folder = out / label.replace("/", "-")
    folder.mkdir(parents=True, exist_ok=True)
    dsn_text = kicadgen.load_design(design).dsn()
    dsn_sha = hashlib.sha256(dsn_text.encode("utf-8")).hexdigest()
    (folder / "input.dsn").write_text(dsn_text, encoding="utf-8")
    runs = []
    for c in contestants:
        for rep in range(1, args.repeat + 1):
            run_dir = folder / c["name"] / str(rep)
            shutil.rmtree(run_dir, ignore_errors=True)
            run_dir.mkdir(parents=True)
            dsn, ses = run_dir / "input.dsn", run_dir / "out.ses"
            dsn.write_text(dsn_text, encoding="utf-8")
            cmd = command_of(c, dsn, ses, run_dir, args.passes, args.threads)
            if "router" in c:
                why = routers.get(c["router"]).absent()
                if routers.get(c["router"]).own_settings:
                    routers.get(c["router"]).settings_dir(run_dir).mkdir(parents=True, exist_ok=True)
            else:
                why = "" if shutil.which(cmd[0]) else f"no program {cmd[0]}"
            run = {
                "board": label,
                "router": c["name"],
                "run": rep,
                "design": str(design),
                "dsn_sha256": dsn_sha,
                "command": cmd,
            }
            if why:
                run.update(status="not run", why=why)
            else:
                run.update(run_limited(cmd, run_dir, run_dir / "router.log", args.time_limit))
                if not ses.is_file() or ses.stat().st_size == 0:
                    run.update(status="no session", why=f"exit {run['exit']}; see {run_dir / 'router.log'}")
                else:
                    run["session_sha256"] = hashlib.sha256(ses.read_bytes()).hexdigest()
                    try:
                        run.update(judge(design, ses, run_dir / "board"))
                    except (ValueError, KeyError, RuntimeError, OSError) as exc:
                        run.update(status="error", why=f"{type(exc).__name__}: {exc}")
            (run_dir / RUN_FILE).write_text(json.dumps(run, indent=2) + "\n", encoding="utf-8")
            print(line_of(run))
            runs.append(run)
    return runs


def line_of(run: dict) -> str:
    head = f"bench {run['board']} {run['router']} run {run['run']}"
    if run.get("status") != "judged":
        return f"{head}: {run.get('status')}: {run.get('why', '')}"
    stopped = f" ({run['stopped']})" if run.get("stopped") else ""
    return (
        f"{head}: {run['seconds']:.1f} s{stopped}, {run['unconnected']} unconnected, {run['drc_errors']} DRC "
        f"errors, {run['vias']} vias, {run['track_mm']} mm of track"
    )


def read_runs(out: Path) -> list[dict]:
    runs = []
    for path in sorted(out.glob(f"*/*/*/{RUN_FILE}")):
        try:
            run = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        if isinstance(run, dict) and {"board", "router", "run", "status"} <= run.keys():
            runs.append(run)
    return runs


def table(runs: list[dict]) -> str:
    """The score table: 1 row per run, then the best run of each board (fewest unconnected, then fewest
    DRC errors, then the least time) among the judged."""
    first = {(r["board"], r["router"]): r.get("session_sha256") for r in runs if r["run"] == 1}
    rows = [HEADER]
    for r in sorted(runs, key=lambda r: (r["board"], r["router"], r["run"])):
        time_cell = f"{r['seconds']:.1f}" if routebench.is_number(r.get("seconds")) else "-"
        if r.get("stopped"):
            time_cell += " (stopped)"
        peak = "-" if r.get("peak_mb") is None else f"{r['peak_mb']:.0f}"
        if r.get("status") == "judged":
            kinds = ", ".join(f"{k} {n}" for k, n in r["error_kinds"].items()) or "-"
            cells = [
                str(r["unconnected"]),
                str(r["drc_errors"]),
                kinds,
                str(r["vias"]),
                f"{r['track_mm']:.1f}",
            ]
        else:
            cells = [f"{r['status']}: {r.get('why', '')}", "-", "-", "-", "-"]
        sha = (r.get("session_sha256") or "")[:12] or "-"
        same = (
            "-"
            if r["run"] == 1 or not r.get("session_sha256")
            else ("yes" if r["session_sha256"] == first.get((r["board"], r["router"])) else "no")
        )
        rows.append(
            f"| {r['board']} | {r['router']} | {r['run']} | {time_cell} | {peak} | "
            + " | ".join(cells)
            + f" | {sha} | {same} |"
        )
    rows += ["", "Best run per board (fewest unconnected, then fewest DRC errors, then time):", ""]
    for board in sorted({r["board"] for r in runs}):
        done = [r for r in runs if r["board"] == board and r.get("status") == "judged"]
        if not done:
            rows.append(f"- {board}: no run was judged")
            continue
        b = min(done, key=lambda r: (r["unconnected"], r["drc_errors"], r["seconds"]))
        rows.append(
            f"- {board}: {b['router']} run {b['run']}, {b['unconnected']} unconnected, {b['drc_errors']} DRC "
            f"errors, {b['seconds']:.1f} s"
        )
    return "\n".join(rows) + "\n"


def cmd(args, cli) -> int:
    out = Path(args.out).resolve()
    try:
        contestants = read_contestants(Path(args.contestants))
    except ValueError as exc:
        print(f"bench: {exc}")
        return cli.EXIT_FAIL
    designs = [Path(d).resolve() for d in args.designs]
    for d in designs:
        if not d.is_file():
            print(f"bench: no design file {d}")
            return cli.EXIT_FAIL
    labels = [routebench.label_of(d) for d in designs]
    if len(set(labels)) != len(labels):
        print("bench: 2 design files have 1 label; bench them into 2 folders")
        return cli.EXIT_FAIL
    out.mkdir(parents=True, exist_ok=True)
    for design in designs:
        bench_board(design, contestants, out, args)
    runs = read_runs(out)
    path = out / TABLE_FILE
    path.write_text(table(runs), encoding="utf-8")
    print(f"wrote {path}")
    return cli.EXIT_SKIP if any(r.get("status") != "judged" for r in runs) else cli.EXIT_PASS
