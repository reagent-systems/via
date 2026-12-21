"""The routers Via can run, behind 1 interface.

ROADMAP item 5, "A routing benchmark and a second router".

A router here is a program that reads the Specctra DSN Via writes and writes a Specctra
session (.ses) Via reads back. Every rule around a route is Via's, not the
router's: the DSN's content (planes, hand copper, seed, stages, grown holes), the passes, the threads,
the time limit, the log, the reading back, the count of open connections and the DRC after. The
autoroute skill lists them; tests/test_routers.py holds each with a stand-in router.

A board router (`BoardRouter`, the routers of `BOARD_ROUTERS`) reads a .kicad_pcb with the .kicad_pro
beside it and writes a routed .kicad_pcb: Via hands it a copy of the board in the route's folder and
reads the copper it added back into the design (`kicadgen.route_board`). The rules around it are the
same ones, held by tests/test_boardrouter.py with a stand-in.

Each router names:
- how its presence is found (`absent()`: "" when it can run, else why not),
- its version (`version()`: the jar's file name and its manifest's build),
- how it is run on Via's DSN (`command()`, `run()`),
- how its output is read back (the session file; `unrouted()` reads its log's count).

Standard library only, as the CLI is.
"""

from __future__ import annotations

import os
import re
import shutil
import subprocess
import sys
import threading
import time
import zipfile
from dataclasses import dataclass, field
from pathlib import Path

import hostos

# The root install.sh uses on Linux; macOS and Windows have their own (hostos.default_root).
WC_ROOT = Path(os.environ.get("WORKCENTER_ROOT", hostos.default_root()))
# FreeRouting 2.5.0's count of what it left open and of its clearance violations, read with `javap -c -p`
# from the jar install.sh pins: FRLogger.formatScore(float, int, int) writes "<score> (<n> unrouted and
# <m> violation[s])"; the headless job logs it after "final score: ", the window's worker after "with the
# score of ". 1 line per stage; the last is the board it writes. FreeRouting 1.9.0 logs no count.
SCORE_RE = re.compile(r"(?:final score: |with the score of )[^()\n]*\((\d+) unrouted and (\d+) violations?\)")
JAVA_VERSION_RE = re.compile(r'version "(\d+)(?:\.(\d+))?')
# A Java exception's line: `java.awt.HeadlessException: ...`, as FreeRouting 1.9.0 logs it on a JVM
# that cannot draw (its log on this machine, with a JVM without lib/libawt_xawt.so).
JAVA_THROWN = re.compile(r"^\s*((?:[a-z_$][\w$]*\.)+[A-Z][\w$]*(?:Exception|Error)\b.*)$", re.MULTILINE)
# The Java FreeRouting 1.9.0 is held to: ee-agent-kit/docs/ENGINES.md, "Needs Java 21". It is the Java
# install.sh installs (openjdk-21-jre-headless and openjdk-21-jre) and records; install.sh's JAVA_MIN is
# the same number.
JAVA_MIN = 21
# FreeRouting 1.9.0 draws a window even when it routes alone (it runs under xvfb-run), so its JVM needs
# AWT's X11 library. Ubuntu's openjdk-21-jre-headless has none (its file list names lib/libawt.so and
# lib/libawt_headless.so); openjdk-21-jre adds lib/libawt_xawt.so. In CI run 44515796762 install.sh
# recorded the headless JVM, and every route there ended in "FreeRouting exited 1". Linux's library;
# each system's is hostos.awt_lib (macOS lib/libawt_lwawt.dylib, Windows bin\awt.dll).
AWT_X11 = Path("lib") / "libawt_xawt.so"
NO_AWT_LINUX = (
    "a headless Java runtime cannot draw FreeRouting 1.9.0's window (openjdk-21-jre adds the library)"
)
# On macOS and Windows every JDK build has AWT; a runtime cut down without it (jlink) has none.
NO_AWT = f"a Java runtime without AWT cannot draw FreeRouting 1.9.0's window (a JDK {JAVA_MIN} has it)"
# Off Linux a java may only start another: Scoop's and asdf's shims, Oracle's javapath without JAVA_HOME,
# Apple's /usr/bin/java with no JDK installed. The folder it leads to holds no `release` file, which a
# JDK's or a Java runtime's top folder holds (release_major reads it). JAVA names a java on every system.
NO_JDK = f"set JAVA to the java of a JDK {JAVA_MIN}"


def java_major(exe: str) -> int | None:
    """The major version `exe -version` prints, or None when it does not run or prints none."""
    found = shutil.which(exe)
    if found is None:
        return None
    try:
        proc = subprocess.run([found, "-version"], capture_output=True, text=True, timeout=60, check=False)
    except (OSError, subprocess.TimeoutExpired):
        return None
    m = JAVA_VERSION_RE.search((proc.stderr or "") + (proc.stdout or ""))
    if m is None:
        return None
    major = int(m.group(1))
    return int(m.group(2) or 0) if major == 1 else major  # "1.8.0" is Java 8


RELEASE_VERSION_RE = re.compile(r'^JAVA_VERSION="(\d+)(?:\.(\d+))?', re.MULTILINE)


def release_major(jvm: Path) -> int | None:
    """The major version a JVM states in its `release` file (`JAVA_VERSION="21.0.13.0.3"` in Ubuntu's
    /usr/lib/jvm/java-21-openjdk-amd64/release), or None when it has none. Read so that the check
    starts no java: a routing test module asks it when it is imported, also inside `workcenter
    design` for a design file that imports that module, in a test that starts no engine."""
    try:
        m = RELEASE_VERSION_RE.search((jvm / "release").read_text(encoding="utf-8", errors="replace"))
    except OSError:
        return None
    if m is None:
        return None
    major = int(m.group(1))
    return int(m.group(2) or 0) if major == 1 else major


def java_refusal(exe: str) -> str:
    """Why FreeRouting 1.9.0 cannot run on `exe`, or "" when nothing here stops it: the java is there,
    its JVM has this system's AWT library, and it is Java JAVA_MIN or newer. The JVM is the folder above
    the java's bin/, links resolved; on macOS Apple's /usr/bin/java leads to JAVA_HOME or to what
    /usr/libexec/java_home names (hostos.java_home). The library is lib/libawt_xawt.so on Linux,
    lib/libawt_lwawt.dylib on macOS and bin\\awt.dll on Windows (hostos.awt_lib). Doctor's java row
    holds it to the same: the router and doctor never disagree."""
    found = shutil.which(exe)
    if found is None:
        return "no java on PATH" if exe == "java" else f"no java at {exe}"
    home = hostos.java_home(found)
    awt = hostos.awt_lib(home)
    if not awt.is_file():
        if not sys.platform.startswith("linux") and not (home / "release").is_file():
            return f"{Path(found).resolve()} leads to {home}, which is no JDK: {NO_JDK}"
        why = NO_AWT_LINUX if sys.platform.startswith("linux") else NO_AWT
        return f"{awt.parent} has no {awt.name}: {why}"
    # The JVM's release file when it has one; else its java is asked (`-version`).
    major = release_major(home)
    if major is None:
        major = java_major(found)
    if major is None:
        return f"{found} -version names no version"
    if major < JAVA_MIN:
        return f"{found} is Java {major}; FreeRouting 1.9.0 needs Java {JAVA_MIN}"
    return ""


def java_choice(refuse: bool = True) -> tuple[str, str, str]:
    """The java Via runs, where it came from, and why FreeRouting 1.9.0 cannot run on it ("" when it can).
    This is the 1 place that decides it; every java is held to java_refusal.

    1. `JAVA`, when set: a test's stand-in or a user's choice ("set by JAVA"). Nothing replaces it.
    2. Else the JVM install.sh installed, by the path it recorded in <WORKCENTER_ROOT>/java.path, whatever
       java stands first on PATH. On GitHub's runner that is the runner's own Java 17 (CI run
       44444183056: doctor read 17.0.21 after apt had set up openjdk-21-jre-headless 21.0.13.1).
       When the record cannot be read, holds more than 1 line, or names a java that is gone, cannot
       draw or is older than JAVA_MIN, and the first java on PATH passes, that one, named with the
       reason the record was passed over.
    3. Else `java` on PATH: no record, so install.sh installed none here.

    Without `refuse`, the reason is "" wherever the pick does not rest on it (JAVA, no record): a
    command line is built without starting a java."""
    named = os.environ.get("JAVA")

    def refusal(exe: str) -> str:
        return java_refusal(exe) if refuse else ""

    if named:
        return named, "set by JAVA", refusal(named)
    record = Path(os.environ.get("WORKCENTER_ROOT", hostos.default_root())) / "java.path"
    try:
        lines = record.read_text(encoding="utf-8").strip().splitlines()
    except FileNotFoundError:
        lines = []
    except OSError as err:
        # A record that is there but cannot be read (a folder, no permission) is named, not skipped.
        unread = f"{record} cannot be read ({err.strerror or type(err).__name__})"
        return "java", f"the first java on PATH: {unread}", refusal("java")
    if not lines:
        return "java", "the first java on PATH", refusal("java")
    # install.sh writes 1 path. The first line stands for the record in every line Via prints, so that
    # no line of doctor or of a route holds a raw line break.
    recorded = lines[0].strip()
    how = f"recorded by install.sh in {record}"
    many = f"{record} holds {len(lines)} lines; install.sh writes 1 path"
    why = many if len(lines) > 1 else java_refusal(recorded)
    if why and not java_refusal("java"):
        return "java", f"the first java on PATH: the java {how}, {recorded}, cannot run: {why}", ""
    return recorded, how, why


def workcenter_java() -> tuple[str, str]:
    """The java Via runs and where it came from (java_choice, without the reason it cannot run)."""
    exe, how, _ = java_choice(refuse=False)
    return exe, how


class RouterTimeout(RuntimeError):
    """The router ran past the time limit and was stopped with every process it started."""


class RouterStuck(RuntimeError):
    """The router read its board with a warning and then waits at a dialog nobody can click; it was
    stopped with every process it started."""


# FreeRouting 1.9.0 shows a message dialog after a board read that logged a warning or an error:
# BoardHandling.import_design clears LogEntries, reads the DSN, and when getWarningCount() or
# getErrorCount() is above 0 calls JOptionPane.showMessageDialog (read with `javap -c -p`; a thread dump
# of a waiting run shows main in Dialog.show under import_design). Under xvfb-run nobody clicks it, and
# the run lasts to its time limit. On the boards of tests/test_routeguard.py it logged `Opening` 1.1 s
# after its start, the warning 0.4 s later, and `Starting auto-routing...` 1.4 s after `Opening` on a
# board it read clean (2026-12-10).
LOG_LEVEL_RE = re.compile(r"\] (WARN|ERROR)\s+(.*)$")
STARTED = "Starting auto-routing"
# Seconds a router that warned while it read may take to start routing before it is stopped. A warning
# logged before the read began shows no dialog, and that route starts within this.
DIALOG_GRACE = 5.0
# What to try for a line the router logged while it read the board: a word of the line, then the advice.
DIALOG_HINTS = (
    ("read_via_scope: net with name", "a via stands on a net the router was not given: a net no pad carries"),
    (
        "normalization of net",
        "a track of that net ends on a corner of a closed loop of hand track: end it on the middle of a "
        "side of the loop, or open the loop",
    ),
    ("Multiple vias", "2 vias of 1 net stand at 1 point: keep 1"),
    (
        "outside board",
        "a track of that net ends on or past the board edge: end it inside the outline by the edge clearance",
    ),
    ("IntPoint", "a zone or a keepout has a polygon of fewer than 3 points, or a point far off the board"),
)
NO_HINT = (
    "look at the hand copper, the zones and the keepouts the board holds, take the newest out and route again"
)


def dialog_hint(line: str) -> str:
    """What to try for a warning FreeRouting 1.9.0 logged while it read the board."""
    return next((hint for word, hint in DIALOG_HINTS if word in line), NO_HINT)


# The time limit of a route nobody gave one: SANE_FLOOR seconds and SANE_EACH for each connection,
# SANE_MOST at most, which was the limit of every route before. The longest route in the devlog is 97.8 s
# (fan-bulb v0.1 driver, 2026-12-08); a board of 3 connections routes in 4 to 7 s here.
SANE_FLOOR = 120
SANE_EACH = 20
SANE_MOST = 900


def sane_seconds(connections: int) -> int:
    """The time limit of a route of `connections` pad-to-pad connections when none is given."""
    return max(SANE_FLOOR, min(SANE_MOST, SANE_FLOOR + SANE_EACH * max(0, connections)))


@dataclass(frozen=True)
class Router:
    """1 router: a jar run by a Java of at least `java_min` (None: the Java's version is not checked).

    `jar_env` and `java_env` name the environment variables that point at another jar or Java (a test's
    stand-in, a jar the benchmark compares). `display`: the router draws a window even when it routes
    alone, so it runs under xvfb-run where there is no display. `args` follow the common ones."""

    name: str
    label: str
    jar_env: str
    jar_default: Path
    java_env: str
    java_default: str
    java_min: int | None
    display: bool
    args: tuple[str, ...] = field(default=())
    user_data: bool = False
    # What fixes the router's own choices, so 1 DSN gives 1 session (`repeatable()`): its threads when Via
    # names none (`threads_default`), the arguments that name each choice its settings file would
    # otherwise make (`pinned`), and a settings folder of the route's own (`own_settings`).
    threads_default: int = 0
    pinned: tuple[str, ...] = field(default=())
    own_settings: bool = False
    # The option that names net classes the router leaves alone (a class routed by hand), "" for none.
    ignore_flag: str = ""
    # The router shows a dialog after a board it read with a warning, and waits for a click (RouterStuck).
    read_dialog: bool = False
    # `-dct 0`: the router asks for a click before it starts and waits for it (FreeRouting 1.9.0).
    dialog: bool = True
    # Arguments for a jar whose file name holds the key, in place of `args`: an older release of the
    # same router that install.sh still pins.
    args_by_jar: tuple[tuple[str, tuple[str, ...]], ...] = field(default=())

    def jar(self) -> Path:
        return Path(os.environ.get(self.jar_env) or self.jar_default)

    def java(self) -> str:
        """The router's own Java when it names one; else Via's (`workcenter_java`)."""
        return os.environ.get(self.java_env) or self.java_default or workcenter_java()[0]

    def java_major(self) -> int | None:
        """The major version `java -version` prints, or None when it does not run or prints none."""
        return java_major(self.java())

    def absent(self) -> str:
        """Why the router cannot run here, or "" when it can. FreeRouting 1.9.0 is held to its jar and to
        Via's java (java_choice), JAVA's too: a java that is not there, cannot draw its window or is
        older than JAVA_MIN is named with where it came from and why (CI run 44515796762). A java the
        router names of its own (FreeRouting 2.5.0's) is held to `java_min`."""
        jar = self.jar()
        if not jar.is_file():
            return f"{self.name}: no jar at {jar}"
        if not self.java_env and not self.java_default:
            exe, how, why = java_choice()
            if why:
                return f"{self.name}: {exe} ({how}) cannot run {self.label}: {why}"
        if self.java_min is not None:
            major = self.java_major()
            if major is None:
                return f"{self.name}: no Java at {self.java()}"
            if major < self.java_min:
                return f"{self.name}: needs Java {self.java_min}; {self.java()} is Java {major}"
        return ""

    def version(self) -> str:
        """The jar's file name (a link resolved) and its manifest's Build-Revision, for the record."""
        jar = self.jar()
        build = ""
        try:
            with zipfile.ZipFile(jar) as z:
                text = z.read("META-INF/MANIFEST.MF").decode("utf-8", "replace")
            build = next(
                (ln.split(":", 1)[1].strip() for ln in text.splitlines() if ln.startswith("Build-Revision:")),
                "",
            )
        except (OSError, KeyError, zipfile.BadZipFile):
            pass
        return jar.resolve().stem + (f" ({build})" if build else "")

    def repeatable(self) -> bool:
        """Whether every choice the router would read from its settings is fixed here: then 1 DSN routes
        to 1 session, byte for byte (tests/test_routerepeat.py)."""
        return self.own_settings and bool(self.pinned) and self.threads_default == 1

    def settings_dir(self, workdir: Path) -> Path:
        """The folder of the router's settings file when the route keeps its own (`own_settings`)."""
        return workdir / f"{self.name}-settings"

    def command(
        self, dsn: Path, ses: Path, passes: int, threads: int, workdir: Path, ignore: tuple[str, ...] = ()
    ) -> list[str]:
        """The command line that routes `dsn` into `ses`; `ignore` names the net classes it leaves alone."""
        # FreeRouting 1.9.0 reads freerouting.json from java.io.tmpdir (/tmp, shared by every run on the
        # machine) before its arguments, and it holds the threads, the item order and the update
        # strategy (StartupOptions.load, read with `javap -c -p`). A folder of the route's own holds the
        # file it writes with its defaults, and `pinned` names each choice on the command line.
        jvm = [f"-Djava.io.tmpdir={self.settings_dir(workdir)}"] if self.own_settings else []
        # -de, -do and -mp are FreeRouting's from 1.9.0 to 2.6.0. Without `-dct 0` 1.9.0 waits 20 s for
        # a click on a dialog that asks to confirm the start, and nobody sees a dialog here.
        stem = self.jar().resolve().stem
        args = next((own for key, own in self.args_by_jar if key in stem), self.args)
        cmd = [
            self.java(),
            *jvm,
            "-jar",
            str(self.jar()),
            "-de",
            str(dsn),
            "-do",
            str(ses),
            "-mp",
            str(passes),
        ]
        cmd += [*(["-dct", "0"] if self.dialog else []), *args, *self.pinned]
        if self.user_data:
            # Its settings file and its log in the route's own folder, not in the home folder.
            cmd.append(f"--user_data_path={workdir / self.name}")
        threads = threads if threads > 0 else self.threads_default
        if threads > 0:
            cmd += ["-mt", str(threads)]
        if ignore:
            if not self.ignore_flag:
                raise ValueError(
                    f"{self.label} cannot leave a net class alone; route the class by the router"
                )
            cmd += [self.ignore_flag, ",".join(ignore)]
        if self.display and not os.environ.get("DISPLAY") and shutil.which("xvfb-run"):
            cmd = ["xvfb-run", "-a", *cmd]
        return cmd

    def run(
        self,
        dsn: Path,
        ses: Path,
        log: Path,
        passes: int,
        threads: int,
        timeout: int,
        cwd: Path,
        ignore: tuple[str, ...] = (),
        sized: str = "",
    ) -> str:
        """Route `dsn` into `ses`; the router's output goes to `log` and is returned. A session left by an
        earlier run is removed first, so it is never read as this run's. Raises FileNotFoundError when the
        router is absent, RouterTimeout past `timeout` seconds (the router and every process it started
        are stopped: a session is written only at the end, so nothing is read), RouterStuck when a router
        with `read_dialog` logged a warning or an error before it started routing and did not start
        within DIALOG_GRACE seconds after it, RuntimeError when it fails or writes no session. `sized`
        says where a time limit nobody gave came from; it ends the RouterTimeout's line."""
        why = self.absent()
        if why:
            raise FileNotFoundError(why)
        ses.unlink(missing_ok=True)
        # FreeRouting 2.5.0 reads a <board>.rules beside the DSN when none is named, and applies its
        # clearances, net classes and vias over the DSN's (its command_line_arguments.md, `-de`): the DSN
        # alone carries the rules.
        dsn.with_suffix(".rules").unlink(missing_ok=True)
        if self.own_settings:
            # An empty folder each run: the settings file is written from the router's defaults.
            shutil.rmtree(self.settings_dir(cwd), ignore_errors=True)
            self.settings_dir(cwd).mkdir(parents=True)
        cmd = self.command(dsn, ses, passes, threads, cwd, ignore)
        # A group of its own: a new session on Linux and macOS, CREATE_NEW_PROCESS_GROUP on Windows.
        proc = subprocess.Popen(
            cmd,
            cwd=cwd,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
            **hostos.own_group(),
        )
        # The output is read as it comes: a warning in the read is seen when it is logged, not at the end.
        got: dict[str, list[str]] = {"out": [], "err": []}

        def drain(stream, lines: list[str]) -> None:
            for line in stream:
                lines.append(line)

        readers = [
            threading.Thread(target=drain, args=(proc.stdout, got["out"]), daemon=True),
            threading.Thread(target=drain, args=(proc.stderr, got["err"]), daemon=True),
        ]
        for reader in readers:
            reader.start()

        def stop() -> None:
            # xvfb-run starts Java as its child: stopping xvfb-run alone left Java running and holding
            # the output, and the route waited for it. The whole tree goes: SIGKILL to the process group
            # on Linux and macOS, `taskkill /T /F` on Windows (hostos.kill_tree).
            hostos.kill_tree(proc)
            proc.wait()
            for reader in readers:
                reader.join(timeout=10)
            log.write_text("".join(got["out"]) + "\n" + "".join(got["err"]), encoding="utf-8")

        t0 = time.monotonic()
        seen, warned, warned_at, started = 0, "", 0.0, False
        while proc.poll() is None:
            now = time.monotonic()
            if self.read_dialog and not started:
                lines = got["out"]
                for line in lines[seen:]:
                    if STARTED in line:
                        started = True
                        break
                    found = LOG_LEVEL_RE.search(line)
                    if found and not warned:
                        warned, warned_at = f"{found.group(1)} {found.group(2).strip()}", now
                seen = len(lines)
                if warned and not started and now - warned_at > DIALOG_GRACE:
                    stop()
                    raise RouterStuck(
                        f"{self.label} waits at a dialog nobody can click: it read the board with "
                        f"`{warned}` and did not start routing; stopped after {now - t0:.0f} s, where it "
                        f"would have waited to the time limit ({timeout} s). Try: {dialog_hint(warned)}; "
                        f"see {log}"
                    )
            if now - t0 > timeout:
                stop()
                phase = "it had started routing" if started else "it had not started routing"
                tail = f"; {phase}. {sized}" if sized else ""
                raise RouterTimeout(
                    f"{self.label} stopped at the time limit ({timeout} s); it writes its session only when "
                    f"it ends, so nothing is read{tail}; see {log}"
                )
            time.sleep(0.05)
        for reader in readers:
            reader.join(timeout=10)
        out, err = "".join(got["out"]), "".join(got["err"])
        text = (out or "") + "\n" + (err or "")
        log.write_text(text, encoding="utf-8")
        if proc.returncode != 0 or not ses.is_file():
            # The first words stay "FreeRouting exited N", as before this interface. Then the java that
            # ran and what the router threw (its first Java exception line, which FreeRouting 1.9.0
            # logs on stdout), else its last line on stderr: the reports of CI run 44515796762 showed
            # only the exit code, and the log they named stayed on GitHub's runner.
            thrown = JAVA_THROWN.search(text)
            last = next((ln.strip() for ln in reversed((err or "").splitlines()) if ln.strip()), "")
            said = thrown.group(1).strip() if thrown else last
            said = f"; it said: {said}" if said else ""
            raise RuntimeError(f"FreeRouting exited {proc.returncode} (java {self.java()}){said}; see {log}")
        return text

    def score(self, text: str) -> tuple[int, int] | None:
        """The router's own count of open connections and of clearance violations, from the last score
        line of its log, or None when the log has none."""
        found = SCORE_RE.findall(text)
        return (int(found[-1][0]), int(found[-1][1])) if found else None

    def unrouted(self, text: str) -> int | None:
        """The router's own count of open connections from its log, or None when the log has none."""
        score = self.score(text)
        return score[0] if score else None

    def violations(self, text: str) -> int | None:
        """The router's own count of clearance violations from its log, or None when the log has none."""
        score = self.score(text)
        return score[1] if score else None


ROUTERS = {
    "freerouting": Router(
        name="freerouting",
        label="FreeRouting 1.9.0",
        jar_env="FREEROUTING_JAR",
        jar_default=WC_ROOT / "freerouting" / "freerouting.jar",
        # No Java of its own: Via's, which `JAVA` overrides (workcenter_java).
        java_env="",
        java_default="",
        java_min=None,  # held to its jar alone, as before this interface
        display=True,
        # 1 thread: its multi-threaded optimiser commits whichever thread ends first, and 1.9.0 itself
        # warns that it makes clearance violations. Greedy updates and prioritized items are its own
        # defaults; `-is random` shuffles with an unseeded Collections.shuffle (BatchOptRoute).
        threads_default=1,
        pinned=("-us", "greedy", "-is", "prioritized"),
        own_settings=True,
        ignore_flag="-inc",
        read_dialog=True,
    ),
    # FreeRouting 2.6.0: its classes are of version 69, which Java 25 reads and Java 21 (65) does not.
    # The command line is the one the bake-off of 2026-12-10 ran: `--gui.enabled=false` routes with no
    # window, so it needs no display and no `-dct`; `--usage_and_diagnostic_data.disable_analytics=true`
    # sends no usage data; `-mt 1` as for 1.9.0. 2.6.0 logs `-mp` and `-mt` as deprecated in favour of
    # `--router.autorouter.max_passes` and `--router.max_threads`, and still reads them. No flag stops
    # its version check: each run asks api.github.com for the latest release, under its own User-Agent
    # "Freerouting-Version-Checker", on a daemon thread that does not hold the route. A 2.5.0 jar (the
    # one install.sh pins) takes `-da` in place of the analytics setting.
    "freerouting2": Router(
        name="freerouting2",
        label="FreeRouting 2.6.0",
        jar_env="FREEROUTING2_JAR",
        jar_default=WC_ROOT / "freerouting2" / "freerouting.jar",
        java_env="FREEROUTING2_JAVA",
        java_default=str(WC_ROOT / "java25" / "bin" / "java"),
        java_min=25,
        display=False,
        args=("--gui.enabled=false", "--usage_and_diagnostic_data.disable_analytics=true"),
        args_by_jar=(("2.5.", ("-da", "--gui.enabled=false")),),
        user_data=True,
        threads_default=1,
        own_settings=True,
        dialog=False,
    ),
}
# The DSN router: the one `--router auto` runs first on a board below AUTO_CONNECTIONS, and the 1 router
# `kicadgen.route()` runs when its caller names none. No command takes it unless it is named.
FREEROUTING = "freerouting"


@dataclass(frozen=True)
class BoardRouter:
    """1 router that reads a .kicad_pcb (and the .kicad_pro beside it) and writes a routed .kicad_pcb.

    `exe_env` names the environment variable that points at another program (a test's stand-in, a build
    of another commit); `exe_default` is where an install puts it under the workcenter root. Via never
    fetches the program: absent, the route is skipped as an absent engine."""

    name: str
    label: str
    exe_env: str
    exe_default: Path
    version_re: str = r"(\d+(?:\.\d+)+)"
    # Threads when Via names none. Tracewright's default is the machine's CPU count, so 1 board would
    # route with another count on another machine; a fixed count is part of a repeatable route.
    threads_default: int = 4
    kind: str = "board"

    def exe(self) -> Path:
        return Path(os.environ.get(self.exe_env) or self.exe_default)

    def absent(self) -> str:
        """Why the router cannot run here, or "" when it can."""
        exe = self.exe()
        if not exe.is_file():
            return f"{self.name}: no program at {exe} (set {self.exe_env}, or put it there)"
        if not os.access(exe, os.X_OK):
            return f"{self.name}: {exe} cannot be executed"
        return ""

    def version(self) -> str:
        """What `<exe> --version` prints as a version ("0.1.1"), "" when it does not run or prints none."""
        try:
            proc = subprocess.run(
                [str(self.exe()), "--version"], capture_output=True, text=True, timeout=60, check=False
            )
        except (OSError, subprocess.TimeoutExpired):
            return ""
        m = re.search(self.version_re, (proc.stdout or "") + (proc.stderr or ""))
        return m.group(1) if m else ""

    def repeatable(self) -> bool:
        """1 board, 1 count of threads and a run that ends before its time budget give 1 routed board
        (tests/test_boardrouter.py, with Tracewright 0.1.1). A run its budget stopped is said in the
        summary (`budget`)."""
        return True

    def budget(self, timeout: int) -> int:
        """The seconds the router is told it has: three quarters of Via's time limit (10 s less on a
        short one). At its budget Tracewright stops routing and then still writes its board, and those
        closing steps took more than 5 s on a 176-part board: with a budget of 95 s inside a limit of
        100 s Via stopped it and nothing was kept."""
        return max(1, timeout - max(10, timeout // 4))

    def command(
        self,
        board: Path,
        out: Path,
        stats: Path,
        passes: int,
        threads: int,
        timeout: int,
        layers: tuple[str, ...] = (),
        skip: tuple[str, ...] = (),
    ) -> list[str]:
        """The command line that routes `board` into `out`: Tracewright 0.1.1's `route` (its USAGE in
        src/main.rs). `layers` are the copper layers it may draw tracks on, `skip` the nets it leaves
        alone (a hand class's nets). Copper already in the board stays as it is: no `--rip-up`."""
        threads = threads if threads > 0 else self.threads_default
        cmd = [
            str(self.exe()),
            "route",
            str(board),
            "-o",
            str(out),
            "--iters",
            str(passes),
            "--time",
            str(self.budget(timeout)),
            "--threads",
            str(threads),
            "--json",
            str(stats),
        ]
        if layers:
            cmd += ["--layers", ",".join(layers)]
        for net in skip:
            cmd += ["--skip-net", net]
        return cmd

    def run(
        self,
        board: Path,
        out: Path,
        stats: Path,
        log: Path,
        passes: int,
        threads: int,
        timeout: int,
        cwd: Path,
        layers: tuple[str, ...] = (),
        skip: tuple[str, ...] = (),
        sized: str = "",
    ) -> str:
        """Route `board` into `out`; the router's output goes to `log` and is returned. A routed board
        and a statistics file left by an earlier run are removed first. Raises FileNotFoundError when the
        router is absent, RouterTimeout past `timeout` seconds (the router and every process it started
        are stopped, and nothing is read), RuntimeError when it fails or writes no board. `sized` says
        where a time limit nobody gave came from (the board's size); it ends the RouterTimeout's line."""
        why = self.absent()
        if why:
            raise FileNotFoundError(why)
        out.unlink(missing_ok=True)
        stats.unlink(missing_ok=True)
        cmd = self.command(board, out, stats, passes, threads, timeout, layers, skip)
        proc = subprocess.Popen(
            cmd,
            cwd=cwd,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
            encoding="utf-8",
            errors="replace",
            **hostos.own_group(),
        )
        try:
            said, err = proc.communicate(timeout=timeout)
        except subprocess.TimeoutExpired:
            hostos.kill_tree(proc)
            said, err = proc.communicate()
            log.write_text((said or "") + "\n" + (err or ""), encoding="utf-8")
            tail = f". {sized}" if sized else ": raise --timeout"
            raise RouterTimeout(
                f"{self.label} stopped at the time limit ({timeout} s); nothing is read and no board is "
                f"kept{tail}; see {log}"
            ) from None
        text = (said or "") + "\n" + (err or "")
        log.write_text(text, encoding="utf-8")
        if proc.returncode != 0 or not out.is_file():
            last = next((ln.strip() for ln in reversed((err or "").splitlines()) if ln.strip()), "")
            last = f"; it said: {last}" if last else ""
            raise RuntimeError(f"{self.label} exited {proc.returncode} ({self.exe()}){last}; see {log}")
        return text


BOARD_ROUTERS = {
    # Tracewright 0.1.1 (MIT, github.com/Huckcity/tracewright, commit 46d59d8): reads the board's rule
    # areas, the project file's net classes (by pattern) and board minimums, keeps the copper it
    # finds, and appends its own tracks and vias. It does not read <name>.kicad_dru (a fab's layer
    # rules, a rule with a condition). Its DSN mode is not used: there it reads no keepout and no
    # class-to-class clearance (the bake-off of 2026-12-10, autoroute skill).
    "tracewright": BoardRouter(
        name="tracewright",
        label="Tracewright",
        exe_env="TRACEWRIGHT",
        exe_default=WC_ROOT
        / "tracewright"
        / "bin"
        / ("tracewright.exe" if os.name == "nt" else "tracewright"),
    ),
}
# `design --route --router auto` picks by `Design.route_load()`, the connections the router must make
# from nothing. Routes of 2026-12-10 on Via's boards: FreeRouting 1.9.0 joined every connection of 5
# boards that ask 12 to 33; it left 1 of 27 open (placed_boards.mcu), 19 of 29 (ring-mouse v0.5 radio
# without its hand copper), 3 of 72 in 182 s (fan-bulb v0.1 brain, the same) and 37 of 77 in 155 s (its
# driver, the same). Tracewright joined all 72 in 47 s and all 77 in 9 s. Below the line FreeRouting
# runs first, as the default does, and the board router only after it left connections open; from the
# line on the board router runs alone, since a FreeRouting run there costs minutes and ends open. The
# line is drawn at 60, between the 33 FreeRouting finished and the 72 it did not.
AUTO = "auto"
AUTO_CONNECTIONS = 60
# The router of every command that routes when none is named (`design --route`, `check`, `autoroute
# --apply`, the route step of `next`): the owner's decision of 2026-12-21, after a plain `check` wrote
# FreeRouting's route with 7 connections open over a board Tracewright had routed. `--router freerouting`,
# `freerouting2` and `tracewright` each name exactly 1 router.
DEFAULT = AUTO
# The choices of a command's --router, in the order its help names them.
CHOICES = (AUTO, *ROUTERS, *BOARD_ROUTERS)
# The checkout this file is part of: the installer that adds Tracewright lies at its root.
SRC = Path(__file__).resolve().parents[1]


def tracewright_install() -> str:
    """The command that installs Tracewright on this system: install.sh's Tracewright step alone on
    Linux, the whole installer elsewhere (install-macos.sh and install.ps1 keep each step already done,
    and their Tracewright step builds the pinned commit)."""
    if sys.platform.startswith("linux"):
        return f"{hostos.installer_command(SRC)} --tracewright"
    return hostos.installer_command(SRC)


def named(name: str) -> str:
    """The line that says which router a route named on the command line ran with, and why."""
    return f"{find(name).label}, named by --router {name}"


def auto_choice(connections: int, order: bool = False, seed: bool = False) -> tuple[str, str, str]:
    """`--router auto` for a board that asks that many connections of the router: the router that
    runs first, the one that runs after it ("" for none), and the reason as the output prints it. After
    FreeRouting the board router runs when FreeRouting failed or left connections open; on a dense board
    the board router runs first and FreeRouting only when it failed, so a board router that is present
    but broken still leaves FreeRouting's route, as before auto was the default."""
    fr, board = ROUTERS[FREEROUTING], BOARD_ROUTERS["tracewright"]
    load = f"{connections} connections to make"
    if order or seed:
        return fr.name, "", f"{fr.label}: --order and --seed are a DSN router's"
    if board.absent():
        # Never a failure for this alone: the route is FreeRouting's, as it was before auto was the default.
        return (
            fr.name,
            "",
            f"{fr.label} alone: {board.label} is not installed ({load}); "
            f"`{tracewright_install()}` installs it",
        )
    if fr.absent():
        return board.name, "", f"{board.label}: {fr.label} cannot run here ({load})"
    if connections >= AUTO_CONNECTIONS:
        return (
            board.name,
            fr.name,
            f"{board.label}: a dense board ({load}; dense from {AUTO_CONNECTIONS}), {fr.label} if it fails",
        )
    return fr.name, board.name, f"{fr.label} first: {load}, below the {AUTO_CONNECTIONS} of a dense board"


def get(name: str) -> Router:
    """The DSN router of that name; KeyError names the routers there are."""
    try:
        return ROUTERS[name]
    except KeyError:
        raise KeyError(f"no router {name!r}; the routers are {', '.join(ROUTERS)}") from None


def find(name: str) -> Router | BoardRouter:
    """The router of that name, of either kind; KeyError names the routers there are."""
    if name in BOARD_ROUTERS:
        return BOARD_ROUTERS[name]
    try:
        return ROUTERS[name]
    except KeyError:
        raise KeyError(
            f"no router {name!r}; the routers are {', '.join((*ROUTERS, *BOARD_ROUTERS))}"
        ) from None
