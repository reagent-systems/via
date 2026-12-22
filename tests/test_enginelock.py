"""The engine lock (`tools/enginelock.py`): long commands take turns on 1 machine, first come first served.

Every test runs real processes against a lock folder of its own (`WORKCENTER_LOCK_DIR`). The engine is a
stand-in that writes `start <tag>` to a log, waits until the file `release-<tag>` exists, then writes
`end <tag>`: a test lets each run go by making its file. No test sleeps longer than 0.8 s; a wait for a
state polls and gives up after 5 s, and a wait for a chain of processes gives up 5 s after the last of
them left its mark (`until_moving`).

The counts the tests expect are worked out by hand:

    3 runs, A holding, B and C waiting: C has 2 runs ahead (A and B), B has 1 (A); doctor counts 2
    waiting (B and C) and names A as the holder
    A holding, waiters B, C, D in the order they came: B, C, D start in that order, 1 after the other
    a run killed with SIGKILL: its ticket stays on disk with no process holding its flock; while a
    process it started (its engine) runs, the ticket still counts; when the last one ends the next survey
    removes it, so the run behind it starts within 1 poll (0.1 s) of that end
    the waiting line every 0.25 s (`WORKCENTER_LOCK_EVERY`): in 0.8 s at least 1 + 2 = 3 lines
"""

from __future__ import annotations

import argparse
import contextlib
import json
import os
import re
import shlex
import shutil
import signal
import subprocess
import sys
import threading
import time
from pathlib import Path

import pytest
from conftest import engine, engine_absent, linux_only, posix_only, stand_in

# The tests piece A ports to Windows: each kills a run by SIGKILL, reads /proc or asks for the user id.
KILLS = posix_only("it kills a run by SIGKILL, which Windows' Python lacks (piece A ports it)")

ROOT = Path(__file__).resolve().parents[1]
LOCK = ROOT / "tools" / "enginelock.py"
CLI = ROOT / "tools" / "workcenter"
BOARDS = ROOT / "tests" / "boards"
PY = sys.executable

ENGINE = """\
import sys, time
from pathlib import Path
tag, folder = sys.argv[1], Path(sys.argv[2])
log = folder / "log"
with log.open("a") as f:
    f.write(f"start {tag}\\n")
end = time.monotonic() + 20
while not (folder / f"release-{tag}").exists() and time.monotonic() < end:
    time.sleep(0.02)
with log.open("a") as f:
    f.write(f"end {tag}\\n")
"""

# The stand-in ngspice of `workcenter sim`: the same engine, its tag from the environment. It prints
# nothing, so the deck fails; the tests judge only when it ran.
NGSPICE = """\
import os, sys, time
from pathlib import Path
tag, folder = os.environ["ENGINE_TAG"], Path(os.environ["ENGINE_DIR"])
with (folder / f"pids-{tag}").open("a") as f:
    f.write(f"{os.getpid()}\\n")
with (folder / "log").open("a") as f:
    f.write(f"start {tag}\\n")
end = time.monotonic() + 20
while not (folder / f"release-{tag}").exists() and time.monotonic() < end:
    time.sleep(0.02)
with (folder / "log").open("a") as f:
    f.write(f"end {tag}\\n")
"""


# `enginelock.py`'s main as it runs on a system this machine is not, 1 of 2 stand-ins:
#   noproc  macOS: /proc is hidden from Python (os.listdir, os.stat, os.open and io.open of a path under
#           /proc raise FileNotFoundError); flock is the kernel's.
#   win32   Windows: /proc hidden as for noproc; `import fcntl` fails; msvcrt is a stand-in whose lock
#           is a byte range of the handle (an open file here, by Linux's open file description locks),
#           is not taken twice through 1 handle, and stops reads of its bytes through any other handle
#           (os.read, io.open); os.O_CLOEXEC, os.pread, os.pwrite, os.getuid and signal.SIGHUP are gone;
#           a file that any process has open (os.open or io.open on the stand-in, each handle marked by a
#           shared lock of byte SHARE_AT) can be neither renamed nor removed (Python's os.open asks
#           Windows for no FILE_SHARE_DELETE); os.rename refuses a target that exists; a handle closed
#           while locked keeps its lock 0.5 s and is noted in `STANDIN_LOG` (LockFileEx frees it "at a
#           time that depends upon available system resources"); `STANDIN_RACE` makes 1 race at the
#           reopen of a new ticket (`race`); sys.platform is "win32". Linux only: it rests on Linux's
#           lock calls.
# The modules the tools import are loaded first, as they would be on that system: subprocess and shutil
# (which argparse imports) read sys.platform at import and stay POSIX's.
STANDIN = """\
import argparse, builtins, contextlib, datetime, errno, io, json, os, shlex, shutil, signal, stat
import struct, subprocess, sys, threading, time, types
from pathlib import Path
import fcntl as real_fcntl

mode, tools, argv = sys.argv[1], sys.argv[2], sys.argv[3:]


def hidden(path):
    try:
        return os.fsdecode(path).startswith("/proc")
    except TypeError:
        return False


def gone(path):
    return FileNotFoundError(errno.ENOENT, "hidden by the stand-in", os.fsdecode(path))


real = {n: getattr(os, n) for n in ("listdir", "stat", "open", "close", "rename", "replace", "unlink")}
real_io_open = io.open


def w_listdir(path="."):
    if hidden(path):
        raise gone(path)
    return real["listdir"](path)


def w_stat(path, *a, **kw):
    if hidden(path):
        raise gone(path)
    return real["stat"](path, *a, **kw)


def w_io_open(file, *a, **kw):
    if hidden(file):
        raise gone(file)
    return real_io_open(file, *a, **kw)


opened, held = {}, {}
LOCK_AT = 1 << 30  # hostos.WIN_LOCK_AT
SHARE_AT = 1 << 40  # a shared lock of this byte marks a handle open with no FILE_SHARE_DELETE


def note(line):
    named = os.environ.get("STANDIN_LOG")
    if named:
        with real_io_open(named, "a", encoding="utf-8") as f:
            f.write(line + "\\n")


def share(fd):
    # Every handle a process opens, in any process, keeps the file from a rename or a remove.
    if stat.S_ISREG(os.fstat(fd).st_mode):
        with contextlib.suppress(OSError):  # a write-only handle takes no shared lock: left unmarked
            ofd(fd, OFD_SETLK, real_fcntl.F_RDLCK, SHARE_AT, 1)


raced = []


def race(path, flags):
    # STANDIN_RACE: what another run does once, at the reopen of a new ticket (enginelock's _own: read
    # and write, no O_CREAT): `gone` removes it first; `probe` holds its lock for 0.3 s from another handle.
    how = os.environ.get("STANDIN_RACE")
    name = os.path.basename(os.fsdecode(path))
    if raced or not how or not name.endswith(".ticket") or flags & os.O_CREAT:
        return
    if flags & os.O_ACCMODE != os.O_RDWR:
        return
    raced.append(name)
    note(f"race {how} {name}")
    if how == "gone":
        real["unlink"](path)
        return
    probe = real["open"](path, os.O_RDWR)
    ofd(probe, OFD_SETLK, real_fcntl.F_WRLCK, LOCK_AT, 1)
    timer = threading.Timer(0.3, real["close"], (probe,))
    timer.daemon = True
    timer.start()


def w_open(path, flags, mode_=0o777, **kw):
    if hidden(path):
        raise gone(path)
    if mode == "win32":
        race(path, flags)
        if flags & os.O_ACCMODE == os.O_RDONLY:
            # Windows locks through a handle opened for reading; Linux's write lock needs a writable file.
            flags |= os.O_RDWR
    fd = real["open"](path, flags, mode_, **kw)
    opened[fd] = os.path.abspath(path)
    if mode == "win32":
        share(fd)
    return fd


def w_close(fd):
    path = opened.pop(fd, None)
    if held.pop(fd, None) is not None:
        # Windows frees the lock of a handle closed while locked only "at a time that depends upon
        # available system resources" (LockFileEx): here 0.5 s later, and the stand-in notes it.
        note(f"closed locked {path}")
        keep = os.dup(fd)
        with contextlib.suppress(OSError):
            ofd(keep, OFD_SETLK, real_fcntl.F_UNLCK, SHARE_AT, 1)
        timer = threading.Timer(0.5, real["close"], (keep,))
        timer.daemon = True
        timer.start()
    real["close"](fd)


def busy(path):
    # Any process's handle refuses a rename or a remove, as Windows does without FILE_SHARE_DELETE.
    try:
        probe = real["open"](path, os.O_RDONLY)
    except OSError:
        return
    try:
        if ofd(probe, OFD_GETLK, real_fcntl.F_WRLCK, SHARE_AT, 1) != real_fcntl.F_UNLCK:
            raise PermissionError(errno.EACCES, "the stand-in: the file is open", os.fsdecode(path))
    finally:
        real["close"](probe)


def w_rename(src, dst, **kw):
    busy(src)
    if os.path.lexists(dst):
        raise FileExistsError(errno.EEXIST, "the stand-in: the target exists", os.fsdecode(dst))
    real["rename"](src, dst, **kw)


def w_replace(src, dst, **kw):
    busy(src)
    busy(dst)
    real["replace"](src, dst, **kw)


def w_unlink(path, **kw):
    busy(path)
    real["unlink"](path, **kw)


# Linux's open file description locks (<fcntl.h>: F_OFD_GETLK 36, F_OFD_SETLK 37) lock a byte range
# per open file, as Windows locks per handle, and are not inherited across exec.
OFD_GETLK, OFD_SETLK = 36, 37
FLOCK = "hhqqi4x"  # struct flock on Linux x86_64 and arm64


def ofd(fd, cmd, kind, start, length):
    arg = struct.pack(FLOCK, kind, os.SEEK_SET, start, length, 0)
    return struct.unpack(FLOCK, real_fcntl.fcntl(fd, cmd, arg))[0]


def locked_by_another(fd, start, length):
    return length > 0 and ofd(fd, OFD_GETLK, real_fcntl.F_RDLCK, start, length) != real_fcntl.F_UNLCK


def locking(fd, how, nbytes):
    pos = os.lseek(fd, 0, os.SEEK_CUR)
    if how == 0:
        if held.get(fd) != (pos, nbytes):
            raise OSError(errno.EACCES, "the stand-in: not locked here")
        ofd(fd, OFD_SETLK, real_fcntl.F_UNLCK, pos, nbytes)
        del held[fd]
        return
    tries = 10 if how in (1, 3) else 1
    for n in range(tries):
        if fd not in held:
            try:
                ofd(fd, OFD_SETLK, real_fcntl.F_WRLCK, pos, nbytes)
                held[fd] = (pos, nbytes)
                return
            except OSError as exc:
                if exc.errno not in (errno.EACCES, errno.EAGAIN):
                    raise
        if n + 1 < tries:
            time.sleep(1)
    raise OSError(errno.EDEADLOCK if tries > 1 else errno.EACCES, "the stand-in: locked")


def w_read(fd, n):
    # Windows refuses a read of bytes another handle has locked (a file's: not a pipe's).
    if stat.S_ISREG(os.fstat(fd).st_mode) and locked_by_another(fd, os.lseek(fd, 0, os.SEEK_CUR), n):
        raise PermissionError(errno.EACCES, "the stand-in: the bytes are locked")
    return real_read(fd, n)


def w_io_open_win(file, *a, **kw):
    f = w_io_open(file, *a, **kw)
    if not isinstance(file, int):
        share(f.fileno())
    if not isinstance(file, int) and "r" in (a[0] if a else kw.get("mode", "r")):
        size = os.fstat(f.fileno()).st_size
        if locked_by_another(f.fileno(), 0, size):
            f.close()
            raise PermissionError(errno.EACCES, "the stand-in: the bytes are locked", os.fsdecode(file))
    return f


real_read = os.read
os.listdir, os.stat, io.open = w_listdir, w_stat, w_io_open
if mode == "win32":
    io.open = w_io_open_win
    os.read = w_read
    msvcrt = types.ModuleType("msvcrt")
    msvcrt.LK_UNLCK, msvcrt.LK_LOCK, msvcrt.LK_NBLCK, msvcrt.LK_RLCK, msvcrt.LK_NBRLCK = 0, 1, 2, 3, 4
    msvcrt.locking = locking
    sys.modules["msvcrt"] = msvcrt
    sys.modules["fcntl"] = None
    os.open, os.close, os.rename, os.replace, os.unlink = w_open, w_close, w_rename, w_replace, w_unlink
    for name in ("O_CLOEXEC", "pread", "pwrite", "getuid", "geteuid"):
        delattr(os, name)
    delattr(signal, "SIGHUP")
    sys.platform = "win32"
else:
    os.open = w_open
sys.path.insert(0, tools)
import enginelock

sys.exit(enginelock.main(argv))
"""


class Bench:
    """A lock folder, the stand-in engine and every process a test starts; all stopped at the end."""

    def __init__(self, tmp: Path):
        self.tmp = tmp
        self.dir = tmp / "lock"
        self.engine = tmp / "engine.py"
        self.engine.write_text(ENGINE, encoding="utf-8")
        self.standin = tmp / "standin.py"
        self.standin.write_text(STANDIN, encoding="utf-8")
        self.ngspice = stand_in(tmp / "ngspice", NGSPICE)
        self.procs: list[subprocess.Popen] = []

    def env(self, **extra: str) -> dict[str, str]:
        env = {k: v for k, v in os.environ.items() if not k.startswith("WORKCENTER_LOCK")}
        env["WORKCENTER_LOCK_DIR"] = str(self.dir)
        env["STANDIN_LOG"] = str(self.tmp / "standin.log")
        env.update(extra)
        return env

    def standin_log(self) -> str:
        """What the stand-ins saw (STANDIN): a race they made, a handle closed while it held a lock."""
        path = self.tmp / "standin.log"
        return path.read_text(encoding="utf-8") if path.is_file() else ""

    def start(self, argv: list[str], tag: str, **extra: str) -> subprocess.Popen:
        err = (self.tmp / f"err-{tag}").open("w")
        proc = subprocess.Popen(argv, env=self.env(**extra), stdout=subprocess.DEVNULL, stderr=err)
        self.procs.append(proc)
        return proc

    def lock(self, system: str | None = None) -> list[str]:
        """The command line of `enginelock.py`, here or on the stand-in for `system` (STANDIN)."""
        if system is None:
            return [PY, str(LOCK)]
        return [PY, str(self.standin), system, str(ROOT / "tools")]

    def hold(self, tag: str, system: str | None = None, **extra: str) -> subprocess.Popen:
        """`enginelock.py hold`, the lock's own command, in front of the stand-in engine."""
        cmd = [
            *self.lock(system),
            "hold",
            "--what",
            f"engine {tag}",
            "--",
            PY,
            str(self.engine),
            tag,
            str(self.tmp),
        ]
        return self.start(cmd, tag, **extra)

    def release(self, tag: str) -> None:
        (self.tmp / f"release-{tag}").touch()

    def log(self) -> list[str]:
        path = self.tmp / "log"
        return path.read_text(encoding="utf-8").split("\n")[:-1] if path.is_file() else []

    def err(self, tag: str) -> str:
        return (self.tmp / f"err-{tag}").read_text(encoding="utf-8")

    def tickets(self) -> list[str]:
        return sorted(p.name for p in self.dir.glob("*.ticket")) if self.dir.is_dir() else []

    def stop(self) -> None:
        for tag in "ABCDEFGHMPQ":
            self.release(tag)
        for proc in self.procs:
            if proc.poll() is None:
                proc.kill()
            proc.wait(5)


def until(what: str, check, timeout: float = 5.0) -> None:
    end = time.monotonic() + timeout
    while not check():
        if time.monotonic() > end:
            raise AssertionError(f"waited {timeout} s for {what}")
        time.sleep(0.02)


def until_moving(what: str, check, steps, evidence, timeout: float = 5.0) -> None:
    """Wait for `check` while a chain of processes moves: `steps()` (their marks, the log) changes at
    each process that starts, and each change starts the 5 s again. It fails when nothing moved for 5 s,
    with the times each step was seen and `evidence()`. A chain is as slow as the machine; a stall, or a
    run the lock queued, moves nothing."""
    start = time.monotonic()
    seen, times = steps(), []
    end = start + timeout
    while not check():
        now = steps()
        if now != seen:
            seen = now
            times.append(time.monotonic() - start)
            end = time.monotonic() + timeout
        elif time.monotonic() > end:
            at = ", ".join(f"{t:.2f} s" for t in times) or "none"
            raise AssertionError(
                f"waited {timeout} s with no step for {what} ({time.monotonic() - start:.1f} s in all;"
                f" steps seen at {at})\n{evidence()}"
            )
        time.sleep(0.02)


def needs_proc(why: str):
    """Skip a test that rests on /proc where it lists no process (macOS, an empty /proc in a container);
    `why` says what the lock does there instead, and which test holds that."""
    return pytest.mark.skipif(not Path("/proc/self/stat").is_file(), reason=f"no /proc: {why}")


@pytest.fixture
def bench(tmp_path):
    b = Bench(tmp_path)
    yield b
    b.stop()
    # Windows frees the lock of a closed handle only "at a time that depends on system resources"
    # (LockFileEx): every run on the Windows stand-in unlocks before it closes.
    assert "closed locked" not in b.standin_log(), b.standin_log()


def started(b: Bench, tag: str) -> bool:
    return f"start {tag}" in b.log()


def holder_pid(b: Bench, proc: subprocess.Popen, what: str) -> int:
    """The process that holds the lock as `what`: the one the test started, on Linux and macOS. On
    Windows a venv's python.exe is a launcher that runs the base Python as its child, and the child
    takes the lock (run 46067841222: Popen's pid 1832, the waiting line's 3332): its pid is its
    ticket's."""
    if sys.platform != "win32" or sys.prefix == sys.base_prefix:
        return proc.pid
    for ticket in b.dir.glob("*.ticket"):
        held = json.loads(ticket.read_text(encoding="utf-8"))
        if held.get("what") == what:
            return held["pid"]
    raise AssertionError(f"no ticket names {what}: {b.tickets()}")


def test_two_long_commands_take_turns(bench):
    """A holds; B comes second and runs only after A's engine ended: start A, end A, start B."""
    a = bench.hold("A")
    until("A to start", lambda: started(bench, "A"))
    bench.hold("B")
    until("B's ticket", lambda: len(bench.tickets()) == 2)
    time.sleep(0.4)
    assert not started(bench, "B")
    bench.release("A")
    until("B to start", lambda: started(bench, "B"))
    assert a.wait(5) == 0
    assert bench.log() == ["start A", "end A", "start B"]


def test_three_waiters_are_served_in_the_order_they_came(bench):
    """A holds; B, C and D come in that order, each after the last one's ticket is on disk."""
    bench.hold("A")
    until("A to start", lambda: started(bench, "A"))
    for n, tag in enumerate("BCD", start=2):
        bench.hold(tag)
        until(f"{tag}'s ticket", lambda n=n: len(bench.tickets()) == n)
    for tag in "ABC":
        bench.release(tag)
        nxt = chr(ord(tag) + 1)
        until(f"{nxt} to start", lambda nxt=nxt: started(bench, nxt))
    bench.release("D")
    until("D to end", lambda: "end D" in bench.log())
    assert bench.log() == ["start A", "end A", "start B", "end B", "start C", "end C", "start D", "end D"]


def test_two_commands_wait_for_a_gate_and_the_first_starts_within_a_second_of_its_end(bench):
    """ROADMAP's Evidence: a gate (`hold --what "make verify"`, engine G) holds; B and C come while it
    runs and wait; G ends and B's engine starts within 1 s: 1 poll of 0.1 s plus the start of B's engine
    process (about 0.1 s here), 0.2 s, under the 1 s bar with room for a busy machine. C starts after B."""
    gate = [PY, str(LOCK), "hold", "--what", "make verify", "--", PY, str(bench.engine), "G", str(bench.tmp)]
    bench.start(gate, "G")
    until("the gate to start", lambda: started(bench, "G"))
    bench.hold("B")
    until("B's ticket", lambda: len(bench.tickets()) == 2)
    bench.hold("C")
    until("C's ticket", lambda: len(bench.tickets()) == 3)
    time.sleep(0.3)
    assert bench.log() == ["start G"]
    assert "held by `make verify`" in bench.err("C")
    bench.release("G")
    until("the gate to end", lambda: "end G" in bench.log())
    ended = time.monotonic()
    until("B to start", lambda: started(bench, "B"))
    assert time.monotonic() - ended < 1.0
    bench.release("B")
    until("C to start", lambda: started(bench, "C"))
    assert bench.log() == ["start G", "end G", "start B", "end B", "start C"]


def test_a_gate_that_comes_while_runs_wait_starts_within_a_second_of_the_last_ones_end(bench):
    """ROADMAP's Evidence, its 2nd half: A runs and B waits; then a gate comes (`hold --what "make
    verify"`, engine G). It takes its turn after A and B, and starts within 1 s of B's end: 1 poll of
    0.1 s plus the start of G's engine process (about 0.1 s here), 0.2 s, under the 1 s bar."""
    bench.hold("A")
    until("A to start", lambda: started(bench, "A"))
    bench.hold("B")
    until("B's ticket", lambda: len(bench.tickets()) == 2)
    gate = [PY, str(LOCK), "hold", "--what", "make verify", "--", PY, str(bench.engine), "G", str(bench.tmp)]
    bench.start(gate, "G")
    until("the gate's ticket", lambda: len(bench.tickets()) == 3)
    until("the gate's waiting line", lambda: "2 runs ahead" in bench.err("G"))
    bench.release("A")
    until("B to start", lambda: started(bench, "B"))
    time.sleep(0.3)
    assert not started(bench, "G")
    bench.release("B")
    until("B to end", lambda: "end B" in bench.log())
    ended = time.monotonic()
    until("the gate to start", lambda: started(bench, "G"))
    assert time.monotonic() - ended < 1.0
    assert bench.log() == ["start A", "end A", "start B", "end B", "start G"]


def test_tickets_taken_at_the_same_moment_get_distinct_numbers(tmp_path, monkeypatch):
    """8 threads take a ticket in 1 folder at the same moment (a barrier). The read of `.seq` (`_read_seq`,
    lseek and read: os.pread is POSIX only) is slowed by
    0.05 s, so without the `.seq` flock each thread reads the counter (empty) and the folder (no ticket)
    before any other writes, and all 8 would take number 0 + 1 = 1. Under the flock they read in turn:
    numbers 1 to 8, 8 ticket files, no error."""
    sys.path.insert(0, str(ROOT / "tools"))
    import enginelock

    real = enginelock._read_seq

    def slow(*a):
        value = real(*a)
        time.sleep(0.05)
        return value

    monkeypatch.setattr(enginelock, "_read_seq", slow)
    folder = tmp_path / "lock"
    barrier = threading.Barrier(8)
    tickets, errors = [], []

    def take():
        barrier.wait()
        try:
            tickets.append(enginelock.Ticket("t", folder))
        except Exception as exc:  # noqa: BLE001 - every failure is the finding
            errors.append(repr(exc))

    threads = [threading.Thread(target=take) for _ in range(8)]
    for t in threads:
        t.start()
    for t in threads:
        t.join(10)
    try:
        assert errors == []
        assert sorted(t.seq for t in tickets) == list(range(1, 9))
        assert len(list(folder.glob("*.ticket"))) == 8
    finally:
        for t in tickets:
            t.release()


@KILLS
@needs_proc(
    "B's line says `still run` from /proc's environ; there the engine keeps the ticket locked through the"
    " inherited descriptor and B's line names A (test_without_proc_a_holder_killed_by_sigkill_keeps_...)"
)
def test_a_holder_killed_with_sigkill_frees_the_lock_when_its_engine_ends(bench):
    """A's lock process dies by SIGKILL; its engine, A's child, runs on. B, waiting behind it, does not
    start beside that engine, and its line (every 0.25 s) says the holder ended and its engine still runs.
    A's engine ends; B starts, and A's ticket is gone: start A, end A, start B."""
    a = bench.hold("A")
    until("A to start", lambda: started(bench, "A"))
    bench.hold("B", WORKCENTER_LOCK_EVERY="0.25")
    until("B's ticket", lambda: len(bench.tickets()) == 2)
    a.send_signal(signal.SIGKILL)
    a.wait(5)
    until("B's line about A's engine", lambda: "still run" in bench.err("B"))
    assert bench.log() == ["start A"]
    bench.release("A")
    until("B to start", lambda: started(bench, "B"))
    assert bench.log() == ["start A", "end A", "start B"]
    assert len(bench.tickets()) == 1


@KILLS
def test_a_waiter_killed_while_waiting_does_not_block_those_behind_it(bench):
    """A holds, B and C wait; B dies by SIGKILL; when A ends, C starts."""
    bench.hold("A")
    until("A to start", lambda: started(bench, "A"))
    b = bench.hold("B")
    until("B's ticket", lambda: len(bench.tickets()) == 2)
    bench.hold("C")
    until("C's ticket", lambda: len(bench.tickets()) == 3)
    b.send_signal(signal.SIGKILL)
    b.wait(5)
    bench.release("A")
    until("C to start", lambda: started(bench, "C"))
    assert "start B" not in bench.log()


def test_the_waiting_line_names_the_holder_and_the_count(bench):
    """A holds, B waits, C waits with a line every 0.25 s: its first line says 2 runs ahead, names
    `engine A` and A's process, and when A took the lock; in 0.8 s it prints at least 3 lines."""
    a = bench.hold("A")
    until("A to start", lambda: started(bench, "A"))
    bench.hold("B")
    until("B's ticket", lambda: len(bench.tickets()) == 2)
    bench.hold("C", WORKCENTER_LOCK_EVERY="0.25")
    until("C's first line", lambda: "waiting" in bench.err("C"))
    time.sleep(0.8)
    lines = bench.err("C").splitlines()
    assert len(lines) >= 3, lines
    first = lines[0]
    assert "waiting on the engine lock: 2 runs ahead" in first, first
    pid = holder_pid(bench, a, "engine A")
    assert "held by `engine A`" in first and f"pid {pid}" in first and "since " in first, first


def test_a_child_and_a_grandchild_of_the_holder_run_at_once(bench):
    """A holds and starts its own long command (`hold` again) as a child, and through a shell as a
    grandchild; both run while A holds. B, a stranger, still waits.

    After the child ends, 2 shells and the grandchild's 2 Pythons start one after the other; on Windows
    (Git's sh, a venv launcher in front of each Python) main's run on ce4499e saw none of it in 5 s, and
    the grandchild started 4 s after the teardown, unqueued (M376). So each process of that chain leaves
    a mark (its name, pid, parent's pid and `WORKCENTER_LOCK_TICKET`, the lock's whole view of it where
    there is no /proc), and the wait fails only when no mark came for 5 s. A run of A's tree that queues
    writes its waiting line to the notice file (`WORKCENTER_LOCK_LOG`): the lock took it for a stranger,
    and the test fails at once, as it does when B starts first."""
    marks, notices = bench.tmp / "marks", bench.tmp / "notices"
    child = [PY, str(LOCK), "hold", "--what", "child", "--", PY, str(bench.engine), "C", str(bench.tmp)]
    # Quoted for sh: on macOS the venv's Python is under "Application Support" (run 46067841222).
    grand = shlex.join(
        [PY, str(LOCK), "hold", "--what", "grandchild", "--", PY, str(bench.engine), "G", str(bench.tmp)]
    )

    def mark(name: str) -> str:
        # printf, since dash's echo reads the `\a` of `D:\a\...` as an escape; `marks` is in the cwd.
        return f'printf \'%s %s %s %s\\n\' {name} "$$" "$PPID" "$WORKCENTER_LOCK_TICKET" >> marks'

    inner = f"{mark('sh2')}; {grand}"
    outer = f"{mark('sh1')}; sh -c {shlex.quote(inner)}"
    script = (
        "import os, subprocess, sys; "
        f"os.chdir({str(bench.tmp)!r}); "
        f"subprocess.run({child!r}, check=True); "
        "open('marks', 'a').write(' '.join(['python', str(os.getpid()), str(os.getppid()),"
        " os.environ.get('WORKCENTER_LOCK_TICKET', '')]) + chr(10)); "
        f"subprocess.run(['sh', '-c', {outer!r}], check=True)"
    )
    cmd = [PY, str(LOCK), "hold", "--what", "engine A", "--", PY, "-c", script]
    bench.start(cmd, "A", WORKCENTER_LOCK_LOG=str(notices))
    until("the child to start", lambda: started(bench, "C"))
    bench.hold("B")
    until("B's ticket", lambda: len(bench.tickets()) == 2)

    def text(path: Path) -> str:
        return path.read_text(encoding="utf-8") if path.is_file() else ""

    def evidence() -> str:
        held = {}
        for name in bench.tickets():
            with contextlib.suppress(OSError):
                held[name] = (bench.dir / name).read_text(encoding="utf-8")
        state = subprocess.run(
            [PY, str(LOCK), "state", "--json"], env=bench.env(), capture_output=True, text=True, timeout=30
        )
        # Each mark's parent is the mark before it: the chain the lock reads where there is a /proc.
        return "\n".join(
            [
                f"log: {bench.log()}",
                f"marks (process, pid, parent, WORKCENTER_LOCK_TICKET): {text(marks)!r}",
                f"the notice file of A's tree: {text(notices)!r}",
                f"stderr of A's tree: {bench.err('A')!r}",
                f"stderr of B: {bench.err('B')!r}",
                f"tickets: {held}",
                f"enginelock.py state: {state.stdout.strip() or state.stderr.strip()}",
            ]
        )

    def grandchild_started() -> bool:
        if "waiting" in text(notices):
            raise AssertionError(f"the lock queued a run of A's tree as a stranger\n{evidence()}")
        if started(bench, "B"):
            raise AssertionError(f"B, a stranger, started before the grandchild\n{evidence()}")
        return started(bench, "G")

    bench.release("C")
    until_moving(
        "the grandchild to start",
        grandchild_started,
        lambda: (tuple(bench.log()), text(marks)),
        evidence,
    )
    assert [line.split()[0] for line in text(marks).splitlines()] == ["python", "sh1", "sh2"]
    assert not started(bench, "B")
    bench.release("G")
    until("B to start", lambda: started(bench, "B"))
    assert bench.log() == ["start C", "end C", "start G", "end G", "start B"]


@linux_only("it reads the holder's variables from /proc, which macOS and Windows lack")
@needs_proc(
    "a run inside the holder is known by WORKCENTER_LOCK_TICKET alone, so a stranger with a copy of it"
    " counts as inside: the weaker guarantee tools/enginelock.py states for macOS and Windows"
)
def test_a_stranger_with_a_copied_variable_waits(bench):
    """A holds and hands its children `WORKCENTER_LOCK_TICKET`; a process that is not A's child but
    carries the same value waits like any other."""
    script = (
        "import os, subprocess, sys; "
        f"open({str(bench.tmp / 'ticket')!r}, 'w').write(os.environ['WORKCENTER_LOCK_TICKET']); "
        f"subprocess.run([sys.executable, {str(bench.engine)!r}, 'A', {str(bench.tmp)!r}])"
    )
    bench.start([PY, str(LOCK), "hold", "--what", "engine A", "--", PY, "-c", script], "A")
    until("A to start", lambda: started(bench, "A"))
    ticket = (bench.tmp / "ticket").read_text(encoding="utf-8")
    assert Path(ticket).parent == bench.dir
    bench.hold("B", WORKCENTER_LOCK_TICKET=ticket)
    until("B's waiting line", lambda: "waiting on the engine lock" in bench.err("B"))
    assert not started(bench, "B")
    bench.release("A")
    until("B to start", lambda: started(bench, "B"))


def test_the_lock_turned_off_never_waits(bench):
    """`WORKCENTER_LOCK=off`: B runs while A holds, takes no ticket and prints nothing."""
    bench.hold("A")
    until("A to start", lambda: started(bench, "A"))
    bench.hold("B", WORKCENTER_LOCK="off")
    until("B to start", lambda: started(bench, "B"))
    assert len(bench.tickets()) == 1
    assert bench.err("B") == ""


def _refused_lint(bench: Bench, env: dict[str, str]) -> subprocess.CompletedProcess:
    """`workcenter chip lint` of a folder with no chip.json: a long command that refuses on stderr and
    starts no engine."""
    argv = [PY, str(CLI), "chip", "lint", str(bench.tmp / "no-chip")]
    return subprocess.run(argv, env=env, capture_output=True, text=True, timeout=60)


def _behind_a_holder(bench: Bench, env: dict[str, str], tag: str) -> subprocess.CompletedProcess:
    """The same command, started while the planted holder `engine <tag>` holds; the holder lets go once
    the command's ticket is on disk and the waiting line was written."""
    bench.hold(tag)
    until(f"{tag} to start", lambda: started(bench, tag))
    done: list[subprocess.CompletedProcess] = []
    run = threading.Thread(target=lambda: done.append(_refused_lint(bench, env)))
    run.start()
    until("the command's ticket", lambda: len(bench.tickets()) == 2)
    time.sleep(0.3)
    bench.release(tag)
    run.join(60)
    return done[0]


NOTICE = re.compile(r"workcenter: (waiting on the engine lock: .*|took the engine lock after .*)")


def test_a_planted_holder_does_not_change_the_stderr_a_test_compares(bench):
    """tests/conftest.py names 1 notice file for the session (`WORKCENTER_LOCK_LOG`), and every process
    a test starts inherits it. A run that waits writes its 2 notice lines there, not to stderr: the stderr
    of a refused long command is the same, byte for byte, with and without a second holder, and the file
    gains the 2 lines that name the holder. The lock is the shared one: the command still waits."""
    log = os.environ.get("WORKCENTER_LOCK_LOG", "")
    assert log and Path(log).is_absolute() and Path(log).is_file(), log
    env = {k: v for k, v in os.environ.items() if k not in ("WORKCENTER_LOCK", "WORKCENTER_LOCK_TICKET")}
    env["WORKCENTER_LOCK_DIR"] = str(bench.dir)
    alone = _refused_lint(bench, env)
    assert alone.returncode != 0 and alone.stderr and not NOTICE.search(alone.stderr), alone.stderr
    before = Path(log).stat().st_size
    waited = _behind_a_holder(bench, env, "A")
    assert (waited.returncode, waited.stdout, waited.stderr) == (alone.returncode, alone.stdout, alone.stderr)
    with open(log, encoding="utf-8") as f:
        f.seek(before)
        lines = f.read().splitlines()
    assert len(lines) == 2 and all(NOTICE.fullmatch(x) for x in lines), lines
    assert "held by `engine A`" in lines[0] and lines[1].startswith("workcenter: took the engine lock"), lines


def test_without_a_notice_file_the_waiting_run_says_so_on_stderr(bench):
    """A person's run names no notice file (the bench takes every `WORKCENTER_LOCK*` out): the 2 lines go
    to stderr, and they are the only lines the holder adds. A notice file that cannot be written (here a
    folder) loses no line: they go to stderr too."""
    alone = _refused_lint(bench, bench.env())
    for tag, extra in (("B", {}), ("C", {"WORKCENTER_LOCK_LOG": str(bench.tmp)})):
        waited = _behind_a_holder(bench, bench.env(**extra), tag)
        lines = waited.stderr.splitlines(keepends=True)
        said = [x for x in lines if NOTICE.fullmatch(x.rstrip("\n"))]
        assert len(said) == 2 and f"held by `engine {tag}`" in said[0], waited.stderr
        assert "".join(x for x in lines if x not in said) == alone.stderr, waited.stderr


def test_two_runs_that_come_in_the_same_millisecond_get_2_tickets_and_take_turns(bench):
    """P and Q wait on 1 file and then both become the lock's command; 1 of them runs, then the other,
    never both: the log is start X, end X, start Y, end Y."""
    go = bench.tmp / "go"
    for tag in "PQ":
        # Windows' execv passes each argument unquoted, so `engine P` came as 2 words (run 46067841222:
        # "enginelock.py: no command P"): there each is quoted as its C runtime reads it.
        script = (
            "import os, subprocess, sys, time\n"
            f"while not os.path.exists({str(go)!r}): time.sleep(0.001)\n"
            f"argv = [sys.executable, {str(LOCK)!r}, 'hold', '--what', 'engine {tag}', "
            f"'--', sys.executable, {str(bench.engine)!r}, '{tag}', {str(bench.tmp)!r}]\n"
            "if sys.platform == 'win32':\n"
            "    argv = [subprocess.list2cmdline([word]) for word in argv]\n"
            "os.execv(sys.executable, argv)\n"
        )
        bench.start([PY, "-c", script], tag)
    time.sleep(0.3)
    go.touch()
    until("2 tickets", lambda: len(bench.tickets()) == 2 or len(bench.log()) > 0)
    until("1 run to start", lambda: len(bench.log()) == 1)
    first = bench.log()[0].split()[1]
    other = "Q" if first == "P" else "P"
    until("2 tickets", lambda: len(bench.tickets()) == 2)
    time.sleep(0.3)
    assert bench.log() == [f"start {first}"]
    bench.release(first)
    until(f"{other} to start", lambda: started(bench, other))
    bench.release(other)
    until(f"{other} to end", lambda: f"end {other}" in bench.log())
    assert bench.log() == [f"start {first}", f"end {first}", f"start {other}", f"end {other}"]


def test_tickets_left_by_a_restart_block_nothing(bench):
    """A folder as a restart leaves it: ticket 5, whose process is gone, and a counter at 5. The ticket
    names pid 1, which lives, so a pid is not taken as proof; no process holds the ticket's flock, so A
    runs at once, the old ticket is removed, and A's ticket is number 6."""
    bench.dir.mkdir()
    old = {"pid": 1, "what": "engine before the restart", "came": 0}
    (bench.dir / "000000000005.ticket").write_text(json.dumps(old), encoding="utf-8")
    (bench.dir / "000000000005.held").write_text("0", encoding="utf-8")
    (bench.dir / ".seq").write_text("5", encoding="utf-8")
    bench.hold("A")
    until("A to start", lambda: started(bench, "A"))
    assert bench.tickets() == ["000000000006.ticket"]
    assert not (bench.dir / "000000000005.held").exists()
    assert bench.err("A") == ""


@posix_only(
    "Popen.send_signal(SIGTERM) on Windows is TerminateProcess: the waiter ends at once with exit 1 and "
    "writes no last line (run 46067841222: `assert 1 == -<Signals.SIGTERM: 15>`); Windows stops a run "
    "with Ctrl+Break, which hostos.stop_signals names"
)
def test_a_waiter_stopped_by_sigterm_says_so(bench):
    """B waits and gets SIGTERM, as a host's time limit sends it: its last line says it was stopped
    while waiting, after how long and behind how many runs; it exits as a SIGTERM does."""
    bench.hold("A")
    until("A to start", lambda: started(bench, "A"))
    b = bench.hold("B")
    until("B's waiting line", lambda: "waiting" in bench.err("B"))
    b.send_signal(signal.SIGTERM)
    assert b.wait(5) == -signal.SIGTERM
    last = bench.err("B").splitlines()[-1]
    assert "stopped by signal 15 (SIGTERM) after waiting" in last and "1 run ahead" in last, last
    assert len(bench.tickets()) == 1


def test_held_answers_for_a_holders_child_and_for_a_stranger(bench):
    """`enginelock.py held` exits 0 inside a holder's tree and when the lock is off, 1 elsewhere: the
    test `verify/verify.sh` makes before it takes the lock for the whole gate."""
    held = [PY, str(LOCK), "held"]
    assert subprocess.run(held, env=bench.env()).returncode == 1
    assert subprocess.run(held, env=bench.env(WORKCENTER_LOCK="off")).returncode == 0
    script = f"import subprocess, sys; sys.exit(subprocess.run({held!r}).returncode)"
    inner = subprocess.run([PY, str(LOCK), "hold", "--", PY, "-c", script], env=bench.env())
    assert inner.returncode == 0


def test_verify_takes_the_lock_for_the_whole_gate():
    """verify/verify.sh asks `held` and, outside a holder, runs itself again under `hold` before its
    first step, whichever step comes first: the gate runs alone with no lock file of a lead's."""
    text = (ROOT / "verify" / "verify.sh").read_text(encoding="utf-8")
    head = text[: re.search(r'^step "', text, re.M).start()]
    # The lock comes before the step machinery and the trap: the run under `hold` sets them up itself.
    assert head.index("python3 tools/enginelock.py held") < head.index("STEP=") < head.index("trap ")
    assert "python3 tools/enginelock.py held" in head
    # `make verify-site` (verify.sh site) is named by its mode (tests/test_ci_scope.py).
    assert (
        'exec python3 tools/enginelock.py hold --what "make verify${1:+-$1}" -- bash verify/verify.sh "$@"'
        in head
    )


# --- Via's own commands ------------------------------------------------------------------------------


# A sim that runs to its end reads the schematic's parts with kicad-cli (its thermal check asks every fitted
# part) after the stand-in ngspice's runs: a test that lets it end needs kicad-cli. The bench's stop
# releases every holder before it kills, so a sim still waiting when its test ends runs on to it too.
needs_kicad_cli = engine(pytest.mark.skipif(engine_absent("kicad-cli"), reason="kicad-cli is not installed"))


def sim_project(bench: Bench) -> Path:
    project = bench.tmp / "board"
    shutil.copytree(BOARDS / "pass-rc-divider", project)
    return project


def workcenter(bench: Bench, tag: str, *argv: str, **extra: str) -> subprocess.Popen:
    env = {"NGSPICE": str(bench.ngspice), "ENGINE_TAG": tag, "ENGINE_DIR": str(bench.tmp), **extra}
    return bench.start([PY, str(CLI), *argv], tag, **env)


@needs_kicad_cli
def test_two_sim_runs_take_turns_and_the_second_names_the_first(bench):
    """`workcenter sim` takes the lock: a second run waits, names `workcenter sim <project>` as the
    holder, and starts its engine after the first one's ended."""
    project = sim_project(bench)
    a = workcenter(bench, "A", "sim", str(project), "--out", str(bench.tmp / "out-a"))
    until("A's engine", lambda: started(bench, "A"))
    workcenter(bench, "B", "sim", str(project), "--out", str(bench.tmp / "out-b"))
    until("B's waiting line", lambda: "waiting" in bench.err("B"))
    what = f"workcenter sim {project} --out {bench.tmp / 'out-a'}"
    assert f"held by `{what}` (pid {holder_pid(bench, a, what)})" in bench.err("B")
    assert not started(bench, "B")
    bench.release("A")
    until("B's engine", lambda: started(bench, "B"), timeout=20)
    assert bench.log().index("start B") > bench.log().index("start A")
    assert all(line != "start A" for line in bench.log()[bench.log().index("start B") :])


@needs_kicad_cli
def test_a_short_command_returns_while_a_long_one_holds(bench):
    """`workcenter next` and `workcenter design` with no --route never take the lock: each ends while
    `workcenter sim` holds it and 5 more runs wait behind it (6 tickets: A, then B to F), and neither
    prints a waiting line. `next` gives its NEXT line in under 5 s, the bar of user round 1's candidate 3
    (`done_when`: "under 5 s" with 6 routes queued); it took 0.18 s alone on 2026-11-18."""
    project = sim_project(bench)
    workcenter(bench, "A", "sim", str(project), "--out", str(bench.tmp / "out-a"))
    until("A's engine", lambda: started(bench, "A"))
    assert len(bench.tickets()) == 1
    for n, tag in enumerate("BCDEF", start=2):
        bench.hold(tag)
        until(f"{tag}'s ticket", lambda n=n: len(bench.tickets()) == n)
    env = bench.env()
    began = time.monotonic()
    nxt = subprocess.run(
        [PY, str(CLI), "next", str(project)], env=env, capture_output=True, text=True, timeout=10
    )
    assert time.monotonic() - began < 5
    assert "engine lock" not in nxt.stderr
    assert "NEXT" in nxt.stdout or "DONE" in nxt.stdout, nxt.stdout
    first = bench.tmp / "first"
    shutil.copytree(BOARDS / "pass-first-design", first)
    design = subprocess.run(
        [PY, str(CLI), "design", str(first / "design.py"), "--out", str(bench.tmp / "first-out")],
        env=env,
        capture_output=True,
        text=True,
        timeout=60,
    )
    assert "engine lock" not in design.stderr, design.stderr
    assert not started(bench, "B")
    assert bench.log() == ["start A"]


@needs_kicad_cli
def test_a_child_of_a_holder_runs_the_workcenter_at_once(bench):
    """`hold` in front of a shell that runs `workcenter sim`, as `make verify` runs the suite: the sim
    is the holder's grandchild and runs while the holder holds."""
    project = sim_project(bench)
    shell = shlex.join([PY, str(CLI), "sim", str(project), "--out", str(bench.tmp / "out-c")])
    env = {"NGSPICE": str(bench.ngspice), "ENGINE_TAG": "C", "ENGINE_DIR": str(bench.tmp)}
    bench.start([PY, str(LOCK), "hold", "--what", "make verify", "--", "sh", "-c", shell], "H", **env)
    until("the sim's engine", lambda: started(bench, "C"))
    assert "waiting" not in bench.err("H")


@needs_kicad_cli
def test_measure_waits_behind_a_sim(bench):
    """`workcenter measure` runs the project's sim, every deck and corner, as `sim` does: it waits while
    `workcenter sim` holds the lock, names it, and starts its engine only after the holder's ended."""
    project = sim_project(bench)
    workcenter(bench, "A", "sim", str(project), "--out", str(bench.tmp / "out-a"))
    until("A's engine", lambda: started(bench, "A"))
    workcenter(bench, "M", "measure", str(project), "--out", str(bench.tmp / "out-m"))
    until("measure's waiting line", lambda: "waiting on the engine lock" in bench.err("M"))
    assert "held by `workcenter sim" in bench.err("M")
    assert not started(bench, "M")
    bench.release("A")
    until("measure's engine", lambda: started(bench, "M"), timeout=20)
    log = bench.log()
    assert all(line != "start A" for line in log[log.index("start M") :])


def alive(pid: int) -> bool:
    """True while the process runs; a zombie (state Z) has ended."""
    try:
        stat = Path(f"/proc/{pid}/stat").read_text(encoding="utf-8")
    except OSError:
        return False
    return stat.rsplit(")", 1)[1].split()[0] != "Z"


@needs_kicad_cli
@linux_only("it reads /proc for the engines left (piece A ports it)")
@needs_proc(
    "no list of the processes a run started, so SIGTERM is not passed on, and `workcenter sim` hands its"
    " ngspice no descriptor yet (test_without_proc_a_holder_stopped_by_sigterm_keeps_... holds `hold`)"
)
def test_a_holder_stopped_by_sigterm_stops_its_engine_before_the_next_run_starts(bench):
    """A host's time limit sends SIGTERM to a holding `workcenter sim`. It passes the signal to the
    engine it started, says so in its last line, and B's engine starts only when no engine of A's runs."""
    project = sim_project(bench)
    a = workcenter(bench, "A", "sim", str(project), "--out", str(bench.tmp / "out-a"))
    until("A's engine", lambda: started(bench, "A"))
    workcenter(bench, "B", "sim", str(project), "--out", str(bench.tmp / "out-b"))
    until("B's waiting line", lambda: "waiting" in bench.err("B"))
    a.send_signal(signal.SIGTERM)
    assert a.wait(5) == -signal.SIGTERM
    until("B's engine", lambda: started(bench, "B"), timeout=10)
    pids = [int(p) for p in (bench.tmp / "pids-A").read_text(encoding="utf-8").split()]
    assert pids and not any(alive(p) for p in pids), pids
    last = bench.err("A").splitlines()[-1]
    assert "stopped by signal 15 (SIGTERM) after holding the engine lock" in last, last
    assert "passed it to 1 process it started" in last, last


def test_a_lock_folder_that_is_a_file_is_refused_in_1_line(bench):
    """`WORKCENTER_LOCK_DIR` names a file: `hold`, `held`, `state` and `workcenter sim` each refuse in 1
    line that names the variable, the path and why, exit 2, and print no traceback; the sim's engine never
    starts."""
    afile = bench.tmp / "afile"
    afile.write_text("", encoding="utf-8")
    env = {"WORKCENTER_LOCK_DIR": str(afile)}
    project = sim_project(bench)
    runs = {
        "hold": [PY, str(LOCK), "hold", "--", "true"],
        "held": [PY, str(LOCK), "held"],
        "state": [PY, str(LOCK), "state"],
        "sim": [PY, str(CLI), "sim", str(project), "--out", str(bench.tmp / "out-s")],
    }
    for name, argv in runs.items():
        extra = {"NGSPICE": str(bench.ngspice), "ENGINE_TAG": "S", "ENGINE_DIR": str(bench.tmp), **env}
        done = subprocess.run(argv, env=bench.env(**extra), capture_output=True, text=True, timeout=60)
        lines = done.stderr.splitlines()
        assert done.returncode == 2, (name, done.returncode, done.stderr)
        assert len(lines) == 1 and "Traceback" not in done.stderr, (name, done.stderr)
        assert f"WORKCENTER_LOCK_DIR={afile}" in lines[0] and "is not a folder" in lines[0], lines[0]
    assert not started(bench, "S")


# doctor asks every engine for its version: the 2 doctor tests start them (tools/ci/engine_marker.py).
@pytest.mark.engine
def test_doctor_with_a_lock_folder_that_is_a_file_says_not_judged(bench):
    """doctor is the diagnostic command: with `WORKCENTER_LOCK_DIR` naming a file it prints its tool
    table, the lock as not judged with the reason, and no traceback; `--json` carries the reason."""
    afile = bench.tmp / "afile"
    afile.write_text("", encoding="utf-8")
    env = bench.env(WORKCENTER_LOCK_DIR=str(afile))
    done = subprocess.run([PY, str(CLI), "doctor"], env=env, capture_output=True, text=True, timeout=120)
    assert "Traceback" not in done.stderr, done.stderr
    assert "ngspice" in done.stdout, done.stdout
    line = next(ln for ln in done.stdout.splitlines() if "engine lock" in ln)
    assert "not judged" in line and "is not a folder" in line, line
    data = json.loads(
        subprocess.run([PY, str(CLI), "--json", "doctor"], env=env, capture_output=True, text=True).stdout
    )
    assert "is not a folder" in data["engine_lock"]["not_judged"]


@posix_only("the folder's name holds os.getuid(), which Windows lacks; test_hostos holds Windows' folder")
def test_the_lock_folder_does_not_follow_tmpdir(bench):
    """2 runs of 1 user whose TMPDIR differ share 1 lock: with no `WORKCENTER_LOCK_DIR`, the folder is
    /tmp/workcenter-lock-<uid> whatever TMPDIR says."""
    tools = str(ROOT / "tools")
    code = f"import sys; sys.path.insert(0, {tools!r}); import enginelock; print(enginelock.lock_dir())"
    env = {k: v for k, v in bench.env().items() if k != "WORKCENTER_LOCK_DIR"}
    seen = set()
    for tmp in ("tA", "tB"):
        (bench.tmp / tmp).mkdir()
        env["TMPDIR"] = str(bench.tmp / tmp)
        seen.add(subprocess.run([PY, "-c", code], env=env, capture_output=True, text=True).stdout.strip())
    assert seen == {f"/tmp/workcenter-lock-{os.getuid()}"}


@pytest.mark.engine
def test_doctor_prints_the_state_of_the_lock(bench):
    """Free, `workcenter doctor` says so with the folder. With A holding and B waiting it names A,
    since when, and 1 waiting; `--json` carries the same."""
    env = bench.env()
    free = subprocess.run([PY, str(CLI), "doctor"], env=env, capture_output=True, text=True, timeout=120)
    assert f"engine lock  free ({bench.dir})" in free.stdout, free.stdout
    a = bench.hold("A")
    until("A to start", lambda: started(bench, "A"))
    bench.hold("B")
    until("B's ticket", lambda: len(bench.tickets()) == 2)
    held = subprocess.run([PY, str(CLI), "doctor"], env=env, capture_output=True, text=True, timeout=120)
    line = next(ln for ln in held.stdout.splitlines() if "engine lock" in ln)
    pid = holder_pid(bench, a, "engine A")
    assert f"held by `engine A` (pid {pid}) since " in line and "1 waiting" in line, line
    data = json.loads(
        subprocess.run(
            [PY, str(CLI), "--json", "doctor"], env=env, capture_output=True, text=True, timeout=120
        ).stdout
    )
    lock = data["engine_lock"]
    assert lock["holder"]["what"] == "engine A" and lock["holder"]["pid"] == pid
    assert lock["waiting"] == 1 and lock["dir"] == str(bench.dir)


# --- which commands are long -------------------------------------------------------------------------


def ns(command: str, **kw) -> argparse.Namespace:
    return argparse.Namespace(command=command, **kw)


def test_the_long_commands_are_the_measured_ones():
    """The table of docs/CONFIGURATION.md: these take the lock, and only these. Measured on 2026-11-18 with
    the lock off: `copper` 16.45 s on pass-copper-strip, `highspeed` 10.58 s on pass-highspeed, `export`
    4.98 s on Last Hit v0.16, each over the 3 s line; `erc` 0.60 s and `drc` 1.21 s on the same board, and
    `design` without --route 1.51 s, stay under it."""
    sys.path.insert(0, str(ROOT / "tools"))
    import enginelock

    long_ = ["gates", "sim", "mutate", "bench", "fields", "autoroute", "render", "pictures", "chip", "ci"]
    long_ += ["copper", "highspeed", "export"]
    # `measure` runs the project's whole sim, every deck and corner (tools/measureplan.py, gate_sim).
    long_ += ["measure"]
    for name in long_:
        assert enginelock.is_long(ns(name)), name
    assert enginelock.is_long(ns("design", route=True))
    assert not enginelock.is_long(ns("design", route=False))
    # `design --rules-only --route` is refused at once; it waited its turn first (2026-11-19, 12 min).
    assert not enginelock.is_long(ns("design", route=True, rules_only=True))
    # `verify --init` writes the package and then judges it as `verify` does, every deck and corner:
    # 565.83 s of ngspice on a copy of fan-bulb v0.1's driver board (2026-12-10), with no turn taken.
    assert enginelock.is_long(ns("verify", init=False))
    assert enginelock.is_long(ns("verify", init=True))
    # `inspect map` drew Last Hit v0.16 in 7.00 s; `inspect list` read it in 0.47 s.
    assert enginelock.is_long(ns("inspect", view="map"))
    assert not enginelock.is_long(ns("inspect", view="list"))
    short = ["next", "ratings", "fetch", "doctor", "now", "references", "curve", "procure"]
    short += ["erc", "drc", "placement", "inspect", "sources", "docs", "costs", "version", "diagram"]
    for name in short:
        assert not enginelock.is_long(ns(name)), name


def test_every_command_of_the_cli_is_named_long_or_short():
    """A command added to `tools/workcenter` after the lock was built (`new` and `standards` came so)
    would be short by default and never measured. Each command `workcenter --help` lists is a key of
    `LONG` or a name in `SHORT`, never both. `new` wrote a project in 0.17 s and `standards` judged
    pass-layout in 0.24 s on 2026-11-18, with the lock off."""
    sys.path.insert(0, str(ROOT / "tools"))
    import enginelock

    usage = subprocess.run([PY, str(CLI), "--help"], capture_output=True, text=True, timeout=60).stdout
    commands = set(usage[usage.index("{") + 1 : usage.index("}")].split(","))
    short = set(getattr(enginelock, "SHORT", ()))
    assert not set(enginelock.LONG) & short, set(enginelock.LONG) & short
    assert commands - set(enginelock.LONG) - short == set(), "not named long or short"
    assert set(enginelock.LONG) | short <= commands, "named but not a command"


# --- macOS and Windows, on the stand-ins of STANDIN ---------------------------------------------------
# Nothing here ran on macOS or Windows: each test runs the lock's real code on this machine with the
# other system's differences stood in for. GitHub's macOS and Windows runners run this file as it is;
# the stand-ins need fcntl (POSIX), and the Windows one Linux's lock calls.
ON_LINUX = linux_only("the Windows stand-in is Linux's")
ON_POSIX = posix_only("the stand-ins need fcntl and SIGKILL")


@ON_LINUX
def test_on_windows_the_lock_imports_and_names_its_folder_under_localappdata(bench):
    """With no fcntl, no SIGHUP, no os.getuid, no O_CLOEXEC, pread or pwrite, `state --json` answers:
    the lock is free and its folder is %LOCALAPPDATA%\\Via\\lock (hostos.lock_dir)."""
    env = {k: v for k, v in bench.env().items() if k != "WORKCENTER_LOCK_DIR"}
    env["LOCALAPPDATA"] = str(bench.tmp / "appdata")
    done = subprocess.run(
        [*bench.lock("win32"), "state", "--json"], env=env, capture_output=True, text=True, timeout=60
    )
    assert done.returncode == 0, done.stderr
    st = json.loads(done.stdout)
    assert st["dir"] == str(bench.tmp / "appdata" / "Via" / "lock") and st["holder"] is None, st


@ON_LINUX
def test_on_windows_a_run_takes_the_lock_and_leaves_no_file_behind(bench):
    """`hold` writes its ticket, closes it, renames it and then locks it, as Windows needs: a file Python
    opened cannot be renamed while it is open. The run ends with exit 0 and no ticket, `.held` or `.new-`
    file is left; `.seq` says 1."""
    done = subprocess.run(
        [*bench.lock("win32"), "hold", "--", PY, "-c", "pass"],
        env=bench.env(),
        capture_output=True,
        text=True,
        timeout=60,
    )
    assert done.returncode == 0, done.stderr
    assert sorted(p.name for p in bench.dir.iterdir()) == [".seq"]
    assert (bench.dir / ".seq").read_text(encoding="utf-8") == "1"


@ON_LINUX
def test_on_windows_two_holders_take_turns(bench):
    """As test_two_long_commands_take_turns, both runs on the Windows stand-in: start A, end A, start B.
    B's waiting line names A and its pid: B reads A's ticket while A holds its lock, which Windows would
    refuse if the locked byte were in the ticket's text."""
    a = bench.hold("A", "win32")
    until("A to start", lambda: started(bench, "A"))
    bench.hold("B", "win32")
    until("B's ticket", lambda: len(bench.tickets()) == 2)
    until("B's line", lambda: f"held by `engine A` (pid {a.pid})" in bench.err("B"))
    time.sleep(0.4)
    assert not started(bench, "B")
    bench.release("A")
    until("B to start", lambda: started(bench, "B"))
    assert a.wait(5) == 0
    assert bench.log() == ["start A", "end A", "start B"]


@ON_LINUX
def test_on_windows_three_waiters_are_served_in_the_order_they_came(bench):
    """A holds on the Windows stand-in; B, C and D come in that order: B, C, D start in that order."""
    bench.hold("A", "win32")
    until("A to start", lambda: started(bench, "A"))
    for n, tag in enumerate("BCD", start=2):
        bench.hold(tag, "win32")
        until(f"{tag}'s ticket", lambda n=n: len(bench.tickets()) == n)
    for tag in "ABC":
        bench.release(tag)
        nxt = chr(ord(tag) + 1)
        until(f"{nxt} to start", lambda nxt=nxt: started(bench, nxt))
    bench.release("D")
    until("D to end", lambda: "end D" in bench.log())
    assert bench.log() == ["start A", "end A", "start B", "end B", "start C", "end C", "start D", "end D"]


@ON_LINUX
def test_on_windows_a_holder_killed_frees_the_lock_even_while_its_engine_runs(bench):
    """The weaker guarantee on Windows: a lock of msvcrt.locking belongs to the holder's own handle and
    no engine inherits it, and there is no /proc to find the engines by. A holder killed outright frees
    the lock at once, and B starts beside A's engine: start A, start B. Its ticket is gone."""
    a = bench.hold("A", "win32")
    until("A to start", lambda: started(bench, "A"))
    bench.hold("B", "win32")
    until("B's ticket", lambda: len(bench.tickets()) == 2)
    a.send_signal(signal.SIGKILL)
    a.wait(5)
    until("B to start", lambda: started(bench, "B"))
    assert bench.log() == ["start A", "start B"]
    assert len(bench.tickets()) == 1


@ON_POSIX
def test_without_proc_a_holder_killed_by_sigkill_keeps_the_lock_until_its_engine_ends(bench):
    """macOS has no /proc. A's engine inherits the ticket's descriptor (pass_fds), and a flock belongs to
    the open file, which the engine still holds: A dies by SIGKILL, B waits until A's engine ends."""
    a = bench.hold("A", "noproc")
    until("A to start", lambda: started(bench, "A"))
    bench.hold("B", "noproc")
    until("B's ticket", lambda: len(bench.tickets()) == 2)
    a.send_signal(signal.SIGKILL)
    a.wait(5)
    time.sleep(0.5)
    assert bench.log() == ["start A"]
    bench.release("A")
    until("B to start", lambda: started(bench, "B"))
    assert bench.log() == ["start A", "end A", "start B"]
    assert len(bench.tickets()) == 1


@ON_POSIX
def test_without_proc_a_holder_stopped_by_sigterm_keeps_the_lock_until_its_engine_ends(bench):
    """Without /proc a holder cannot find the engines it started to pass SIGTERM on: it says so in its
    last line by naming none, and leaves its ticket, which A's engine keeps locked. B starts after A's
    engine ends: start A, end A, start B."""
    a = bench.hold("A", "noproc")
    until("A to start", lambda: started(bench, "A"))
    bench.hold("B", "noproc")
    until("B's ticket", lambda: len(bench.tickets()) == 2)
    a.send_signal(signal.SIGTERM)
    assert a.wait(5) == -signal.SIGTERM
    last = bench.err("A").splitlines()[-1]
    assert "stopped by signal 15 (SIGTERM) after holding the engine lock" in last, last
    assert "passed it" not in last, last
    time.sleep(0.5)
    assert bench.log() == ["start A"]
    bench.release("A")
    until("B to start", lambda: started(bench, "B"))
    assert bench.log() == ["start A", "end A", "start B"]


@pytest.fixture
def lock_here(tmp_path, monkeypatch):
    """enginelock in this process, on a lock folder of the test's own."""
    sys.path.insert(0, str(ROOT / "tools"))
    import enginelock

    for name in ("WORKCENTER_LOCK", "WORKCENTER_LOCK_TICKET"):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setenv("WORKCENTER_LOCK_DIR", str(tmp_path / "lock"))
    return enginelock


@ON_POSIX
def test_engines_inherit_the_ticket_only_where_proc_is_missing(lock_here, monkeypatch, tmp_path):
    """`pass_fds()` is what a run hands the processes it starts. On Linux, with /proc, it is empty: the
    lock finds engines there as it always did, and nothing changes. Without /proc it is the ticket's
    descriptor on POSIX, and empty on Windows, where a child shares no lock of msvcrt's. Out of a run,
    always empty."""
    enginelock = lock_here
    assert enginelock.pass_fds() == ()
    proc = tmp_path / "proc"
    (proc / "self").mkdir(parents=True)
    (proc / "self" / "stat").write_text("1 (python) S 0", encoding="utf-8")
    with enginelock.take("t") as ticket:
        monkeypatch.setattr(enginelock, "PROC", proc)  # /proc as Linux has it
        assert ticket is not None and enginelock.pass_fds() == ()
        # A /proc that lists no process (a container's empty mount) is no /proc.
        (proc / "self" / "stat").unlink()
        assert enginelock.pass_fds() == (ticket.fd,)
        monkeypatch.setattr(enginelock, "PROC", tmp_path / "no-proc")
        assert enginelock.pass_fds() == (ticket.fd,)
        monkeypatch.setattr(sys, "platform", "win32")
        assert enginelock.pass_fds() == ()
        monkeypatch.setattr(sys, "platform", "darwin")
        assert enginelock.pass_fds() == (ticket.fd,)
    assert enginelock.pass_fds() == ()


@ON_POSIX
def test_the_owner_check_needs_no_uid_on_windows(lock_here, monkeypatch, tmp_path):
    """On POSIX a default lock folder of another user is refused (the folder's st_uid against getuid).
    Windows has no getuid; %LOCALAPPDATA% is the user's own, so the check is left out there."""
    enginelock = lock_here
    monkeypatch.delenv("WORKCENTER_LOCK_DIR")
    folder = tmp_path / "folder"
    folder.mkdir()
    uid = os.getuid()
    monkeypatch.setattr(os, "getuid", lambda: uid + 1)
    with pytest.raises(enginelock.Refused, match="belongs to user"):
        enginelock.check(folder)
    monkeypatch.setattr(sys, "platform", "win32")
    monkeypatch.delattr(os, "getuid")
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path / "appdata"))
    assert enginelock.lock_dir() == tmp_path / "appdata" / "Via" / "lock"
    enginelock.check(folder)


@ON_POSIX
def test_a_named_lock_folder_of_another_user_is_taken(lock_here, monkeypatch, tmp_path):
    """`WORKCENTER_LOCK_DIR` names a folder on purpose, a shared one too: its owner is not checked."""
    folder = tmp_path / "shared"
    folder.mkdir()
    monkeypatch.setenv("WORKCENTER_LOCK_DIR", str(folder))
    uid = os.getuid()
    monkeypatch.setattr(os, "getuid", lambda: uid + 1)
    lock_here.check(folder)


@pytest.mark.skipif(not sys.platform.startswith("linux"), reason="O_CLOEXEC and no O_BINARY: Linux's")
def test_every_open_on_linux_closes_on_exec(lock_here):
    """On Linux every os.open of the lock takes O_CLOEXEC, as before, and nothing else: an engine never
    inherits a ticket or `.seq` unless it is handed one (`pass_fds`)."""
    assert lock_here.OPEN == os.O_CLOEXEC


def test_a_run_holds_1_ticket_at_most(lock_here):
    """A take inside a take of the same process is inside the holder (`inside`): it takes no second
    ticket, so `pass_fds()` has 1 descriptor to hand on, the first ticket's."""
    enginelock = lock_here
    with enginelock.take("outer") as outer:
        with enginelock.take("inner") as inner:
            assert inner is None
            assert enginelock._HELD == [outer.fd]
    assert enginelock._HELD == []


@ON_POSIX
@pytest.mark.parametrize("system", ["noproc", pytest.param("win32", marks=ON_LINUX)])
def test_without_proc_a_waiter_stopped_by_sigterm_leaves_no_ticket(bench, system):
    """As test_a_waiter_stopped_by_sigterm_says_so, on the macOS and Windows stand-ins: B waits behind A
    and gets SIGTERM. A waiting run has started no process that could hold its ticket, so it removes its
    ticket: 1 ticket is left, A's."""
    bench.hold("A", system)
    until("A to start", lambda: started(bench, "A"))
    b = bench.hold("B", system)
    until("B's waiting line", lambda: "waiting" in bench.err("B"))
    b.send_signal(signal.SIGTERM)
    assert b.wait(5) == -signal.SIGTERM
    last = bench.err("B").splitlines()[-1]
    assert "stopped by signal 15 (SIGTERM) after waiting" in last and "1 run ahead" in last, last
    assert len(bench.tickets()) == 1


def hold_showing_the_ticket(bench: Bench, system: str | None) -> subprocess.CompletedProcess:
    """`hold` of a command that prints the name of the ticket it runs under."""
    show = [PY, "-c", "import os; print(os.path.basename(os.environ['WORKCENTER_LOCK_TICKET']))"]
    argv = [*bench.lock(system), "hold", "--", *show]
    return subprocess.run(argv, env=bench.env(), capture_output=True, text=True, timeout=60)


@ON_POSIX
@pytest.mark.parametrize("system", [None, pytest.param("win32", marks=ON_LINUX)])
def test_the_counter_counts_on_after_every_ticket_is_gone(bench, system):
    """`.seq` holds the last number given. 3 runs, 1 after the other, leave it exactly `3`, no byte
    before or after, and no ticket; the 4th run then takes number 4 from `.seq` alone."""
    names = []
    for n in range(4):
        done = hold_showing_the_ticket(bench, system)
        assert done.returncode == 0, done.stderr
        names.append(done.stdout.strip())
        if n == 2:
            assert (bench.dir / ".seq").read_bytes() == b"3"
            assert bench.tickets() == []
    assert names == [f"{n:012d}.ticket" for n in range(1, 5)]


# A process that holds a file open as Windows' Python does (no FILE_SHARE_DELETE), marked as STANDIN
# marks every handle it opens: a shared lock of 1 byte at SHARE_AT, by Linux's open file description
# locks (F_OFD_SETLK 37). The stand-in then refuses to rename or remove the file, in every process.
OPEN_ELSEWHERE = """\
import fcntl, os, struct, sys, time
path, ready, go = sys.argv[1:4]
fd = os.open(path, os.O_RDONLY)
fcntl.fcntl(fd, 37, struct.pack("hhqqi4x", fcntl.F_RDLCK, os.SEEK_SET, 1 << 40, 1, 0))
open(ready, "w").close()
while not os.path.exists(go):
    time.sleep(0.02)
"""


@ON_LINUX
def test_on_windows_a_dead_ticket_another_process_has_open_is_removed_later(bench):
    """On Windows a file another process has open cannot be removed. Dead ticket 1 is held open by a
    process that is not a run, as another run's survey holds it while it reads: `state` answers, no
    holder, and the file stays; `hold` runs at once with ticket 2. Once that process has closed the
    file, the next `state` removes it."""
    bench.dir.mkdir()
    dead = bench.dir / "000000000001.ticket"
    dead.write_text(json.dumps({"pid": 1, "what": "a run that died", "came": 0}), encoding="utf-8")
    (bench.dir / ".seq").write_text("1", encoding="utf-8")
    ready, go = bench.tmp / "ready", bench.tmp / "go"
    bench.procs.append(subprocess.Popen([PY, "-c", OPEN_ELSEWHERE, str(dead), str(ready), str(go)]))
    until("the file to be open", ready.exists)
    state = [*bench.lock("win32"), "state", "--json"]
    done = subprocess.run(state, env=bench.env(), capture_output=True, text=True, timeout=60)
    assert done.returncode == 0 and json.loads(done.stdout)["holder"] is None, done.stderr
    assert bench.tickets() == [dead.name]
    done = hold_showing_the_ticket(bench, "win32")
    assert done.returncode == 0 and done.stdout.strip() == "000000000002.ticket", (done.stdout, done.stderr)
    assert bench.tickets() == [dead.name]
    go.touch()
    bench.procs[-1].wait(5)
    done = subprocess.run(state, env=bench.env(), capture_output=True, text=True, timeout=60)
    assert done.returncode == 0, done.stderr
    assert bench.tickets() == []


@ON_LINUX
@pytest.mark.parametrize("race", ["gone", "probe"])
def test_on_windows_a_race_at_the_reopen_of_a_new_ticket_still_ends_locked(bench, race):
    """Windows: a new ticket is renamed, opened again and locked (`_own`); in between another run may
    act (STANDIN's `STANDIN_RACE`). `gone`: its survey found the ticket unlocked and removed it before
    the reopen; the run writes it again under the same number. `probe`: its survey holds the ticket's
    lock for 0.3 s at the reopen; the run waits it out. Either way ticket 1 is locked, A holds it and no
    one waits."""
    a = bench.hold("A", "win32", STANDIN_RACE=race)
    until("A to start", lambda: started(bench, "A"))
    assert f"race {race} 000000000001.ticket" in bench.standin_log(), bench.standin_log()
    state = [*bench.lock("win32"), "state", "--json"]
    done = subprocess.run(state, env=bench.env(), capture_output=True, text=True, timeout=60)
    st = json.loads(done.stdout)
    assert st["holder"] and st["holder"]["seq"] == 1 and st["holder"]["pid"] == a.pid, st
    assert st["waiting"] == 0 and bench.tickets() == ["000000000001.ticket"], st
    bench.release("A")
    assert a.wait(5) == 0
