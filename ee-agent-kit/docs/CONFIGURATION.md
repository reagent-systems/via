# Configuration

Via reads environment variables and command-line flags. There
is no configuration file. Defaults apply when a variable is unset; an
unset variable never causes a failure.

| Platform | Path |
|---|---|
| Linux | `/opt/workcenters/ee` (install root), `/opt/workcenters/ee/env.sh` (generated, sourceable) |

## `install.sh`

| Field | Type | Default | Use |
|---|---|---|---|
| `WORKCENTER_ROOT` | path | `/opt/workcenters/ee` | Where the venv, the JAR, the manifest copy, and `env.sh` live. |
| `FREEROUTING_VERSION` | string | `1.9.0` | Release to download. 2.1.0 hangs after routing in a proxied session (landmine map). |
| `FREEROUTING_SHA256` | hex | pinned in the script | Expected JAR checksum. Empty skips the check with a warning. |
| `FREEROUTING_URL` | URL | GitHub release asset for the version | Alternate download location. |
| `REQUIRE_FREEROUTING` | `0`/`1` | `0` | `1` makes a failed JAR download fatal, and a java for Via older than Java 21, or none, fatal too (`step_java`). CI sets `1`. |
| `INSTALL_FREEROUTING2` | `0`/`1` | `0` | `1` also installs FreeRouting 2.5.0 and its Java 25 (as `--freerouting2`). |
| `REQUIRE_FREEROUTING2` | `0`/`1` | `0` | `1` makes a failed second-router step fatal. |
| `INSTALL_TRACEWRIGHT` | `0`/`1` | `1` | `0` (as `--no-tracewright`) leaves out Tracewright, the board router of `--router auto`, and Ubuntu's `rustc-1.85` and `cargo-1.85`; the step writes `$WORKCENTER_ROOT/tracewright/skipped`, and doctor's `tracewright` row is then advisory. `board-gates.yml` sets `0`: the 4 gates route nothing. |
| `REQUIRE_TRACEWRIGHT` | `0`/`1` | `0` | `1` makes a failed Tracewright step fatal (no Rust, a fetch, a commit id that differs, a build, a version). CI and the image build set `1`; else it warns and `--router auto` routes with FreeRouting alone. |
| `TRACEWRIGHT_TIMEOUT` | seconds | empty (no bound) | Seconds the fetch of Tracewright's source and crates and its `cargo build` may take together. CI's full job, the nightly run and the image build set `300`. |
| `TRACEWRIGHT_REPO` | URL | `https://github.com/Huckcity/tracewright` | Where the pinned commit is fetched; the commit id is checked whatever the address. |
| `TRACEWRIGHT_RUST_BIN` | path | `/usr/lib/rust-1.85/bin` | Where Ubuntu's `cargo-1.85` and `rustc-1.85` put cargo and rustc; a test points it into its own folder. |
| `SKIP_APT` | `0`/`1` | `0` | `1` skips the apt step entirely. |
| `REQUIRE_OPENEMS` | `0`/`1` | `0` | `1` makes a failed openEMS step fatal, a wrong checksum among them; else it warns and `workcenter fields` skips. |
| `OPENEMS_POOL` | URL | `https://deb.debian.org/debian/pool/main/o/openems` | Where Debian 12's 4 openEMS packages are fetched; each is checked against the SHA256 pinned in the script. |
| `KICAD_INDEX_TRIES` | integer | `3` | Tries to fetch the index of KiCad 10's package source. |
| `KICAD_INDEX_WAIT` | seconds | `20` | Seconds between 2 tries. |
| `APT_UPDATE_TIMEOUT` | seconds | empty (no bound) | Seconds 1 `apt-get update` of every package source may take. CI's full job, the nightly run and the image build set `120`. A computer that already has KiCad 10 has no bound either way. Under sudo, pass it with env: `sudo env APT_UPDATE_TIMEOUT=300 ./install.sh`. A value that is not a whole number above 0 stops the script. |
| `APT_DOWNLOAD_TIMEOUT` | seconds | empty (no bound) | Seconds the download of the packages may take. It bounds all passes of the download and all waits between them together, not each pass. When the next wait would leave no time for another pass, the script stops after the passes made, says so, and keeps the advice for apt's own line; the advice for a slow line comes only when `timeout` cut a pass. CI's full job, the nightly run and the image build set `570` (281 MB in 570 s is 3.95 Mbit/s). Under sudo, pass it with env: `sudo env APT_DOWNLOAD_TIMEOUT=900 ./install.sh` (sudo drops a variable set before it). |
| `APT_DOWNLOAD_TRIES` | integer | `5` | Passes of the download. A pass is made again only when apt-get ended with 100 and printed an `E: Failed to fetch` line: a source did not serve a file. apt keeps the files it has, so a later pass asks only for the rest. A value that is not a whole number from 1 to 99 stops the script before its first step installs anything. |
| `APT_DOWNLOAD_WAIT` | seconds | `20` | Seconds between 2 passes. A value that is not a whole number from 0 to 999 stops the script before its first step installs anything. |
| `APT_OTHER_TIMEOUT` | seconds | empty (no bound) | Seconds each of the 2 other downloads may take, the boot step's and the openEMS step's: all their passes and the waits between them, as `APT_DOWNLOAD_TIMEOUT` for the main one. CI's full job, the nightly run and the image build set `300`. A value that is not a whole number above 0 stops the script before its first step. |
| `APT_FILE_RETRIES` | integer | `3` | apt's further tries of 1 file on the same host (`Acquire::Retries` on apt's command line, which wins over apt's files). CI sets `0` where it keeps a mirror list, so a failed file goes to the list's next host at once. 0 to 9. |
| `APT_FILE_TIMEOUT` | seconds | `60` | Seconds of silence after which apt gives a file's host up (`Acquire::http::Timeout`, `Acquire::https::Timeout`). CI sets `15` where it keeps a mirror list. 1 to 999. |
| `APT_WATCH_WINDOW` | seconds | `120` | With `APT_DOWNLOAD_TIMEOUT` set, each download pass is watched by the bytes in apt's archives folder and its partial/ (growth only): after this many seconds, a pass whose rate over the last this many seconds, less its longest still stretch up to half of them, would not fetch the rest of what apt said it needs (less what partial/ held when the pass began) within what is left of the bound is ended, and the next pass follows. 120 is 2 x apt's own 60 s on a silent server, so a steady pass with 1 such pause that ends in time is never ended. A value that is not a whole number from 1 to 999 stops the script before its first step installs anything. With no bound, nothing watches. |
| `APT_SLOW_PASS_COMMAND` | command line | empty (none) | Run between 2 passes after a pass that was too slow, with the hosts of that pass as its last words, the most files first; split at blanks. It also runs between 2 tries of the index update after a try `APT_UPDATE_TIMEOUT` ended, with the hosts of the mirror lists whose sources printed no Hit, Get, Ign or Err line, in the list's order; a silent source of 1 host is asked again without it. A failure is a warning, and the next pass runs. CI's install step and the nightly run set `env APT_ARCHIVE_CI=1 bash tools/ci/apt_archive.sh --slow` (empty when `CI_APT_UBUNTU_ARCHIVE` is `0`). |
| `APT_ARCHIVES` | path | `/var/cache/apt/archives` | apt's archives folder (`Dir::Cache::Archives`), which the watch only reads (the tests move it). |
| `KICAD_KEYRING` | path | `/etc/apt/keyrings/kicad-10.0-releases.gpg` | The PPA key's file (the tests move it). |
| `KICAD_SOURCES` | path | `/etc/apt/sources.list.d/kicad-10.0-releases.sources` | The PPA's sources file (the tests move it). A file there that is not what install.sh writes is left alone and stops the script; the script's own is removed on a stop for a second key or a release the PPA does not serve. |
| `WORKCENTER_LINK` | path | `/usr/local/bin/workcenter` | The `workcenter` link (the tests move it). |
| `OS_RELEASE` | path | `/etc/os-release` | Where the Ubuntu codename is read (the tests move it). |
| `JVM_DIR` | path | `/usr/lib/jvm` | Where the JVM of the 21 is looked for: `java-21-openjdk-<arch>/bin/java`, the first in name order whose java runs and whose `lib/libawt_xawt.so` is there. install.sh records its path in `$WORKCENTER_ROOT/java.path`, and installs `openjdk-21-jre` when no such JVM has the library; another JVM's library under this folder does not count (the tests move it). |
| `CA_BUNDLE` | path | `/etc/ssl/certs/ca-certificates.crt` | The certificates the first step looks for; when it is empty or absent, the first step installs `ca-certificates` (the tests move it). |

## `install-macos.sh` (macOS)

Not yet run on a Mac: the first run of CI's macOS leg proves or refutes it.

| Field | Type | Default | Use |
|---|---|---|---|
| `WORKCENTER_ROOT` | path | `~/Library/Application Support/via` | The root: Java 21 (`java21`), `java.path`, FreeRouting, the venv, and `downloads/`, where the KiCad DMG and the Java archive are kept for a run again (and for CI's cache). |
| `WORKCENTER_LINK` | path | `~/.local/bin/workcenter` | The `workcenter` command it writes: a bash file that sets the root, the engines' paths and KiCad's library folders, then runs the venv's Python on `tools/workcenter`. |
| `KICAD_DIR` | path | `/Applications/KiCad` | Where KiCad 10.0.8 is copied. Another KiCad there stops the run; `KICAD_DIR="$HOME/Applications/KiCad"` puts 10 beside it with no sudo. |
| `--dry-run` | flag | off | Print every step and every command; run none, write nothing. |
| `--yes` | flag | off | Answer yes to the questions (sudo, when `/Applications` is not writable). |
| `--check` | flag | off | Run `workcenter doctor` only. |
| `toolchain/desktop.json` | file | in the checkout | The pins: each tool's `macos` entry (KiCad's DMG, Java's archive by machine), `ngspice.macos_formula`, `python.macos_formula`, `homebrew`, `freerouting`. |

## `install.ps1` and `workcenter.cmd` (Windows)

Not yet run on Windows: the first run of CI's Windows leg proves or refutes them.

| Field | Type | Default | Use |
|---|---|---|---|
| `-Root` | parameter of `install.ps1` | `%LOCALAPPDATA%\Via` | The root: Java 21 (`java21`), ngspice, FreeRouting, the venv, `bin\workcenter.cmd`. |
| `-Downloads` | parameter of `install.ps1` | `<Root>\downloads` | Where downloads are kept and used again (CI's cache keeps this folder). |
| `-Yes` | switch of `install.ps1` | off | Answer yes to each question. Without it, a run with nobody to answer stops at the first question with exit 4. |
| `-DryRun`, `-WhatIf` | switch of `install.ps1` | off | Print every step and run none. |
| `toolchain/desktop.json` | file | in the checkout | The pins: each tool's `windows_x64` entry (with the tool's `version` when the entry names none) and `freerouting`. |
| `WORKCENTER_ROOT` | path, read by `workcenter.cmd` | `%LOCALAPPDATA%\Via` | Whose `venv\Scripts\python.exe` runs `tools\workcenter`. |
| `NGSPICE`, `KICAD_CLI` | command, set by `workcenter.cmd` when unset | where install.ps1 or winget put them | The engines, when PATH does not name them. |
| `PYTHONUTF8` | `1`, set by `workcenter.cmd` when unset | `1` | Python's UTF-8 mode, so a text read or written without an encoding is UTF-8 on Windows too. |

## `tools/workcenter`

| Field | Type | Default | Use |
|---|---|---|---|
| `WORKCENTER_ROOT` | path | `/opt/workcenters/ee` on Linux, `~/Library/Application Support/via` on macOS, `%LOCALAPPDATA%\Via` on Windows (`tools/hostos.py` `default_root`) | Locates the venv (`venv/bin/python`, on Windows `venv\Scripts\python.exe`) and the JAR. Doctor's `requirements` row holds the venv `$WORKCENTER_ROOT/venv` to the `requirements.txt` of the checkout the `workcenter` script lives in; the venv's Python is asked for its `sys.path` and marker environment (up to 60 s), and no pip runs. |
| `FREEROUTING_JAR` | path | `$WORKCENTER_ROOT/freerouting/freerouting.jar` | The autoroute engine. |
| `FREEROUTING2_JAR` | path | `$WORKCENTER_ROOT/freerouting2/freerouting.jar` | The jar of `--router freerouting2`: FreeRouting 2.6.0, or the 2.5.0 jar `install.sh` pins (a jar whose file name holds `2.5.` is run with `-da`). |
| `FREEROUTING2_JAVA` | command | `$WORKCENTER_ROOT/java25/bin/java` | The Java that runs it; Java 25 or newer, else the router is absent. |
| `TRACEWRIGHT` | path | `$WORKCENTER_ROOT/tracewright/bin/tracewright` (`tracewright.exe` on Windows) | The program of `--router tracewright` and of `--router auto`'s board router (every command's default). Every installer builds it there. Absent, `--router tracewright` is skipped as an absent engine and `auto` routes with FreeRouting alone and names the command that installs it. Via never fetches it at run time. |
| `KICAD_CLI` | command | `kicad-cli` on PATH; on macOS and Windows then the install's program (`ee-agent-kit/docs/ENGINES.md`) | The KiCad engine. On macOS and Windows it also names the install whose Python (`kicad-python`, `pcbnew` rows; `tools/kicadchild.py`) and library folders Via reads. |
| `NGSPICE` | command | `ngspice` on PATH; on macOS then Homebrew's (`/opt/homebrew/bin`, `/usr/local/bin`); on Windows `ngspice_con`, then `ngspice`, on PATH and in `C:\Spice64\bin` | The simulation engine. |
| `LOCALAPPDATA`, `ProgramFiles` | folder | Windows' own | Windows only: `LOCALAPPDATA` holds the default root and the default lock folder (`%LOCALAPPDATA%\Via`, `%LOCALAPPDATA%\Via\lock`) and KiCad's per-user install (`Programs\KiCad\10.0`); `ProgramFiles` holds KiCad's machine install. |
| `JAVA_HOME` | path | unset | Read on macOS for Apple's `/usr/bin/java` launcher and on Windows for a `javapath` launcher: the JVM the java check holds. Not read on Linux. |
| `JAVA` | command | the path in `$WORKCENTER_ROOT/java.path`; the first java on PATH when there is no record, or when the record cannot be read, holds more than 1 line, or names a java that fails the check below and the one on PATH passes it | Runs the FreeRouting 1.9.0 JAR, for `autoroute` and for `design --route`; doctor reads the same java. Set, it comes before the record and PATH. Every java is held to 1 check: it is there, its JVM (links resolved; on macOS `/usr/bin/java` leads to `JAVA_HOME` or `/usr/libexec/java_home`; on Windows a `javapath` launcher leads to `JAVA_HOME`) has its system's AWT library (`lib/libawt_xawt.so` on Linux, `lib/libawt_lwawt.dylib` on macOS, `bin\awt.dll` on Windows), and it is Java 21 or newer (from the JVM's `release` file, else `-version`). When the picked java fails it, the route and `autoroute` are skipped with the java, where it came from and why, and doctor says absent with the same reason. Off Linux, a java with no JDK behind it (a Scoop or asdf shim, Oracle's javapath, Apple's launcher with no JDK) is refused with a line that names this variable. |
| `KICAD10_3DMODEL_DIR` | path | the install's 3dmodels folder (`/usr/share/kicad/3dmodels` on Linux) | Where `render` looks for the library 3D bodies footprints name, to list the parts drawn without one (`KICAD9_` and `KICAD8_3DMODEL_DIR` likewise). |
| `OPENEMS` | command | `$WORKCENTER_ROOT/openems/bin/openEMS`, else `openEMS` on `PATH` | The field solver `workcenter fields` runs; `doctor` reports it. |
| `KIKIT_PYTHON` | command | the venv's Python (`$WORKCENTER_ROOT/venv/bin/python`) | The Python that imports KiKit; EXPORT runs `tools/panel.py` with it for a project that holds `panel.json`. |
| `KISTACK_DIR` | path | `<checkout>/third_party/kistack` | The kistack copy whose `skills/layout-placement/scripts` `workcenter placement` runs. |
| `SOURCE_DATE_EPOCH` | integer, seconds since 1970-01-01 00:00:00 UTC | unset: the clock, read once at the command's start | Pins the day and the time a command writes into a file: the gates report's `GREEN on <day>`, the ledger's `at` of `references`, the card's `Updated` and `build/verify.json`'s `time`. It does not pin a judgement of now: `procure` and `costs` judge a price's age, and `fetch` writes its `Checked`, on the machine's day of the same run; the engine lock's times are the machine's clock. The pinned day is the moment's day in UTC; unset, the machine's local day. A value that is no integer, or a moment outside years 1 to 9999, ends the command with exit 1 and 1 line (SOURCE_DATE_EPOCH specification, revision 1.1, section SOURCE_DATE_EPOCH). A shell that exports it for other builds pins those days too. |
| `WORKCENTER_LOCK_DIR` | absolute path | `/tmp/workcenter-lock-<uid>` (`/tmp/workcenter-lock-0` for root) on Linux and macOS, whatever TMPDIR says; `%LOCALAPPDATA%\Via\lock` on Windows, with no owner check there | The engine lock's folder: 1 per machine and user, never inside a project. Each run of a long command keeps 1 ticket file there while it waits and runs. A path that is a file, a link, relative or not writable, or (the default only) another user's folder, is refused in 1 line that names the setting, the path and why (exit 2). |
| `WORKCENTER_LOCK` | `off` or empty | empty (on) | `off` (or `0`, `no`, `false`): no command takes the lock or waits on it. |
| `WORKCENTER_LOCK_EVERY` | seconds | `30` | How often a waiting run repeats its line (at least 0.05). |
| `WORKCENTER_LOCK_LOG` | path (absolute) | unset: stderr | Where a waiting run writes its 2 lines (`waiting on the engine lock`, `took the engine lock after`): appended to this file. A test session names 1 (`tests/conftest.py`), so another session's run adds no line to the stderr a test compares. A file that cannot be written loses no line: they go to stderr. Every other line, and the line of a run stopped by a signal, stays on stderr. |
| `WORKCENTER_TIMINGS` | `off`, a path, or empty | empty: `<project>/build/timings.jsonl` (`<out>/timings.jsonl` with `--out`; `design --out DIR`: `DIR/build/timings.jsonl`) | The timing log (`tools/timings.py`): 1 JSON line per command, written when it ends. `off` (or `0`, `no`, `false`) writes none; a path takes every command's line, those of commands that name no project folder (`doctor`, `fetch`) too, which are otherwise not logged. A firmware folder logs beside the board above it. A test session sets `off` (`tests/conftest.py`). A line that cannot be written is lost; the command's output and exit code are not changed. `workcenter timings <folder>` sums the logs. |
| `WORKCENTER_TIMINGS_INTO` | a path | unset | Set by a logged `workcenter` command for the commands it starts (a `mutate` test command that runs `workcenter`): the inner command appends its line to that file and writes none of its own, and the outer line takes it as a stage `<command>` and its stages as `<command>: <stage>`. Not for a person to set. |
| `--session` | timings | off | Read the logs as sessions: the machine's seconds against the gaps between commands (the agent's time), the runs and failed runs of `design`, `design --route`, `drc` and `gates`, each reason of a failed run with its count, the time to the first GREEN `gates`, and the 5 longest gaps with the command before and after each. |
| `--part REF`, `--net NET`, `--stage STAGE`, `--id ID` | decisions | all | Only the entries about this part, this net (with or without KiCad's leading `/`), this stage (`track width` or `track-width`), or the 1 of this id. |
| `--no-source` | decisions | off | Only the entries no document, rule or line of the design file explains. |
| `--out DIR` | decisions | `<project>/build` | The output folder that holds `decisions.json`. |
| `--against STATE` | diff | `HEAD` | The board before: a `.kicad_pcb`, a folder that holds 1, a build folder (its `route/before/`, the board before the last `design --route`) or a commit. A file or folder with a board comes before a commit of the same name. |
| `--decisions FILE` | diff | `<project>/build/decisions.json` | The decision log whose entry ids each change carries; an absent log links nothing. |
| `--exit-code` | diff | off | Exit 1 when the boards differ; without it a comparison made is exit 0. |
| `--out DIR` | diff | `<project>/build` | The files go into `<out>/diff/`: `diff.json` (`"format": 1`, the docstring of `tools/boarddiff.py`), `diff.md` and the picture. |
| `--break MINUTES` | timings --session | `60` | A gap longer than this starts a new session; the time away is in no session. |

| Flag | Commands | Default | Use |
|---|---|---|---|
| `--json` | all | off | Machine-readable output. Read before the command or after it. `gates --json`: stdout holds the gates' records alone; the ratings line and the verdict line go to stderr. |
| `--list` | feasible | off | Print the names the limit tables hold. |
| `--net NET` | lock, unlock | none | A net whose copper is locked as the board draws it, or unlocked; may be given again. |
| `--board FILE` | lock | the design's board beside it | The `.kicad_pcb` the places and the copper are read from. |
| `--note TEXT` | lock | none | Who accepted the layout or why, kept in the lock. |
| `--list` | lock | off | Print the locks and write nothing. |
| `--all` | unlock | off | Take out every lock; the file goes with the last one. `design.lock.json` (`<design file's stem>.lock.json`) is written by `workcenter lock` alone, and committed. |
| `--out DIR` | gates, erc, drc, sim, export, autoroute, render, procure, sources, verify, ratings, copper, fields, highspeed; design; ci | `<project>/build`; design: the design file's folder (with `--check`, a temporary folder); ci: `<repo>/build/ci` | Where reports and artifacts go; for design, where the KiCad project is written; for ci, each step's script, `$GITHUB_ENV` file and log. |
| `--strict` | gates, erc, drc, sim, export, render, procure, sources, verify, ratings, copper, standards, legend, bringup | off | Warnings fail the gate; for erc, drc, export and gates, each `not judged` line of a check nobody declares (`firmware pins: not judged`, `return path not judged`, `crystal ... not judged`, `not judged antenna`, `copper ... not judged`, `bom: not judged`, a line `<id>: not judged` of the 7 checks of the pins, which `pins.json` answers, and a line `<check>: not judged: ...` of the 4 checks that read `power.json`); for gates and drc, what a mechanical check of the DRC gate did not judge (a part with no package drawing, a board with surface-mount parts that states no assembler, a mounted board that states no enclosure, a connector whose mating side nothing says); for gates, ratings that are not held (`RED (ratings not held)`), for a project with a `ratings.json`, and a rail with no pad to measure at; for bringup, a line that is not planned (a supply with no current limit, a rail with no span, a part with no facts); for ratings, a stress that was not judged; for copper, a net with a stated current, or named in `ratings.json`, that `copper.json` does not name, a pin of a judged net with no stated current, a pin of the entry's part that `from` does not name, a part's heat with no pad on the board, or a limit it does not state; for verify, a requirement whose verdict is FAIL or OPEN, and decks that ran without corners; for render, a part the 3D views draw without a body fails it; for procure, a line short of stock or a price older than 90 days; for sim, a model outside a `warn` bound (its datasheet), a project with no `sim/corners.json` or with decks that drive periodic sources and no `sim/frequency-plan.json`, a deck with no bound, a deck whose measures do not move with temperature, a part named like a board reference that no tolerance covers, and an operating point ngspice doubts (`singular matrix`), and a circuit the schematic implies that no deck answers (an I2C line with a pull-up, a regulator with a load stated in ratings.json; tools/simneeds.py); for sources, a datasheet kept as a note only, a file with no SHA256 or revision recorded, a model older than its datasheet, or a load check skipped; for standards, a requirement not held. |
| `--parts FILE` | procure, sources, ratings | `<project>/parts.csv` | A parts CSV, repeatable; the first row whose Value and Footprint match a BOM line prices it (procure) or names its MPN (sources, ratings), and every row with no Footprint is an item off the board. Columns in the `procurement` skill. |
| `--init` | ratings | off | Write `ratings.json` beside the schematic, with the pack `nasa-eee-inst-002` and no net, when there is none; never over a file that exists. Nothing is judged, and no output folder is made. |
| `--strict` (claims) | claims | off | A claim entered as `none: not verified` fails unless its sentence says that it is not verified. For `gates --strict`, any claim that is not held is `RED (claims not held)`. |
| `--text` | claims | off | Read the words and `claims.json` alone: no evidence runs, no lock is taken and nothing is written. |
| `--init` (claims) | claims | off | Add an entry to `claims.json` for each sentence that has none, with the evidence `fill`. The entries that are there stay as they are. |
| `--facts-skeleton REF` (`--facts REF`) | ratings | none | Write an entry of facts to fill for 1 part of the schematic: its part number or its symbol, a kind guessed from its reference, every pin of its symbol grouped by name with a role guessed from its KiCad type, the source (document, URL, revision, SHA256) from the part's datasheet row of `library/sources.csv`, and `FILL` in every number, page and date, which the loader refuses at its place. Printed, or written to `--out FILE.json` (an `--out` ending in `.json`), never over a file that is there. Nothing is judged: the netlist it reads is left in `<out>/ratings/`, with no record and no page of a run. |
| `--index FILE` | references | `rules/references/index.json` | The index of the documents the rules cite. |
| `--to DIR` | references fetch, references check | `$XDG_CACHE_HOME/ee-workcenter/references` when that variable is an absolute path (a relative one is ignored: XDG Base Directory Specification 0.8, section 2), else `~/.cache/ee-workcenter/references` | The folder the copies and `ledger.json` go to. Refused when it lies inside a repository (a `.git` in it or above it) or is a file. |
| `--again ID` | references fetch | none | Ask once more for a document the ledger already holds an answer for; repeatable. |
| `--id ID` | references check | found by the file's SHA256 | The entry the downloaded file should be. |
| `--keep` | references check | off | File a downloaded copy that is the indexed one in `--to`, as `fetch` would have. |
| `ID`, `PATH`, `FILE` | references fetch, references rules, references check | fetch: every id of the index; rules: the globs the index lists under `rules` | fetch: the ids to ask for; rules: the rule files or folders to read; check: the downloaded file. |
| `--sources FILE` | sources, fetch | sources: the nearest `library/sources.csv` at or above the project; fetch: the nearest `sources.csv` at or above `--to` | The library's manifest: one row per datasheet, SPICE model or STEP file, the files beside it (`WORKCENTER.md`, "Project requirements"). The SIM gate finds it the same way. For fetch, a file not there yet is started with the header. |
| `--deck NAME` | sim | every deck | Run only `sim/NAME.cir` (with or without `.cir`), the gate's way: the model rows' translation and mode, the expect bounds, the deck's corners. Prints every value the deck printed, with its bound and its least and greatest value over the corners. The frequency plan is not judged: it needs every deck. An unknown name is an error that lists the decks. |
| `--keep` | sim | off | Run each deck from `<out>/sim/run/<deck>/`, a deck the gate runs in place too (with the deck folder's own `.spiceinit`), leave the folder, and print the one command that reruns it by hand: `env -C <run folder> ngspice -b <deck>.cir` (M94). |
| `PROJECT` | next | none | The project directory. `next` prints the one next step for it: `NEXT` (what to do), `RUN` (the command), `WHY`, `READ` (the section that explains it) and `DONE WHEN`; with `--json`, the same as an object. Exit 0 when nothing is left, 1 when a step is; a finished project gets no `RUN` line. It reads `build/gates.json` and `build/verify.json` and writes nothing. |
| `--trust-design` | next | off | Do not run `design --check` on the project's design file. That check takes a few seconds and needs the KiCad libraries; without it the KiCad files are taken to match the design file. |
| `--empty` | new | off | Make the folder alone and write nothing in it: `next`'s step for a folder that is not there. |
| `--deck TEMPLATE` | new | none | Copy `templates/project/sim/TEMPLATE.cir` and its `.expect.json` into the folder's `sim/`, under a name `sim/` does not hold; a folder that holds a design takes it. `next`'s step for a deck the board asks for. |
| `--as NAME` | new | the template's name, else a free one | With `--deck`: the copy's name, `sim/NAME.cir`. |
| `--nominal` | sim | off | Run each deck as written only. The corners of `sim/corners.json` are left out, and the result names that as a warning, so a quick run is never taken for a full one. |
| `--bundle DIR` | sim | none | Also write each deck into `DIR/<deck>/` as a folder any machine with ngspice runs: `run.sp` (sets the mode the models need, changes to its own folder, then reads the deck), the deck with its includes pointing into `models/`, every included file there (the translated copy where its row lists fixes), the other files of the deck's folder, `expect.json`, `measures.json` and `README.md`. The command then runs each folder from a copy in another place with an empty home folder and fails when a measure differs from the gate's (M105). An earlier bundle in `DIR/<deck>/` is replaced; a folder of that name that holds no `run.sp` is refused. The receiver runs `ngspice -b run.sp`. |
| `URL` | fetch | none; give it or `--file` | The maker's URL for one file. Fetched once under Via's own user agent; a refusal is reported and never retried. A body that is empty, cut short, served as `text/html`, starting as an HTML page, or a `.pdf` that does not start `%PDF` is refused and nothing is written. |
| `--to FILE` | fetch | none (required) | Where the library keeps it, `<library>/<maker>/<file>`. An existing file that differs from the download is refused; the same file is left as it is. |
| `--file FILE` | fetch | none | A file a person downloaded, taken instead of a fetch: judged like a fetched body, copied into `--to`, hashed, and its row's Note says Via did not fetch it. Needs `--url`; refused with a URL argument. With `--member`, the member is read out of the zip and kept. |
| `--url URL` | fetch | none | With `--file`: where the person downloaded it from; it is the row's `URL`. Refused without `--file`. |
| `--mpn MPN` | fetch | none | The part number the row names. Needed for `--row`. |
| `--kind KIND` | fetch | from the file's suffix: `.pdf` datasheet, `.lib` `.mod` `.cir` `.sub` `.spi` `.sp` `.ckt` spice, `.step` `.stp` step | `datasheet`, `spice` or `step`. A spice file that defines one `.SUBCKT` fills the row's `Subckt`. |
| `--member NAME` | fetch | none | The file inside a zip at the URL; the row records it in `Member`. |
| `--row` | fetch | off | Append the row to `sources.csv`, as text after the file's own bytes and in its line ends. Refused, before any request, when the MPN already has a row of that kind. With no `sources.csv` at or above `--to`, and `--to` under a folder named `library`, it starts that folder's `sources.csv` with the header and prints `sources: started <path>`. `Revision` and `Dated` stay empty for the reader to fill from the file. |
| `PDF` | curve | none; give it or `--samsung-page`, not both | The datasheet. |
| `--samsung-page FILE` | curve | none | A Samsung weblib page kept with `fetch --kind page`, taken instead of a PDF: prints 1 JSON line with the file, its SHA256 (the facts' source) and the page's DCBias, TCC and BiasTCC series as `kept`, `kept_celsius` and `kept_celsius_at`. Writes nothing. Exit 1 and 1 line when the page holds no series it can read; a missing file is refused. Given with a PDF, or with neither, exit 1 and 1 line (M352). |
| `--page N` | curve | `1` | The page, counted from 1. |
| `--frame X0,Y0,X1,Y1` | curve | none | The plot's frame in PDF points, y up (the listing names each stroked rectangle as a candidate). Without it, the command lists the page's paths grouped by kind, width, paint and colour, the frames and the numeric labels. |
| `--x SCALE:MIN:MAX` | curve | none | The x axis from `X0` to `X1`: `log:0.1:100` or `lin:0:5`. Goes with `--frame` and `--y`. |
| `--y SCALE:MIN:MAX` | curve | none | The y axis from `Y0` to `Y1`. |
| `--paths IDS` | curve | every path of 4 points or more inside the frame | The path ids (`#N` in the listing) to map, comma-separated. |
| `--at X,...` | curve | none | Print each curve's y at these x values, interpolated in decades on a log axis. |
| `--at-y Y,...` | curve | none | Print each curve's x at these y values. |
| `--check` | design | off | Regenerate into a temporary folder (or `--out`) and compare the `.kicad_pro` and `.kicad_sch` with the design's own, as a board repository's CI does, and the project's `fp-lib-table` and `sym-lib-table` with what the design writes in its own folder. Exit 1 on a difference or on the design step's own exit 1 (M85). Writes nothing in the project. Refuses `--route`. |
| `--rules-only` | design | off | Write the project's copied fab rule file (`<name>.kicad_dru`) again and no other file: never the `.kicad_pcb`, `.kicad_sch` or `.kicad_pro`. Written, atomically, only when the file differs from what the design writes in its header line alone; exit 0 and nothing written when it is already the design's; exit 1, 1 line naming the lines, and nothing written on any other difference, on a design with no `fab`, on an unknown fab, or on a project with no rule file; exit 1 and 1 line when the write itself fails, the file as it was. A rule file that is a link is written where it points, and its mode is kept. Starts no engine and waits for no engine turn. Refuses `--route`, `--check`, `--seed` and `--order`; the router's numbers are ignored. |
| `--no-cache` | design, check | off | Place by the rules again: a design placed by `tools/placer.py` neither reads nor writes `build/place-cache.json` (or `<out>/build/place-cache.json`). Without it the places found before for the same inputs are read back, every rule is checked on them again, and `placed:` ends in `cached`; `design --check` reads the project's cache from a copy and writes nothing in the project. check: passed to its design stage, which runs only when the record says the design changed or with `--force` (M349). |
| `REPO` | ci | `.` | The repository whose `.github/workflows/*.yml` the replay runs, from its root, as the runner's checkout. |
| `--job ID` | ci | every job, each after the jobs it `needs` | Replay only this job (repeatable). |
| `--workflow FILE` | ci | every workflow | One workflow: a file name in `.github/workflows/` or a path. |
| `--skip REGEX` | ci | `(?i)\b(install\|upload)` | Skip the steps whose name matches; `uses:` steps are always skipped. A step whose `${{ }}` the replay cannot read (only `env.*`, `github.workspace`, `runner.temp` and `runner.os` are read) is red until its name is skipped. |
| `FIRMWARE` | mutate | none | The firmware folder the test command runs in; each mutation gets its own copy, without `build/`. |
| `--mutations FILE` | mutate | none (required) | The project's list. JSON: `[{"name", "file", "old", "new"}]` or `{"test": CMD, "mutations": [...]}`. Python: a top-level `MUTATIONS = [(name, file, old, new), ...]` and an optional `TEST = "..."`, read as literals and never run. Every `old` must be in its file exactly once; the command checks each before running any. |
| `COPY` (Python) / `copy` (JSON) | mutate | the whole tree but `build/` | The paths, from the tree's root, each copy holds. A path that is absolute or holds `..`, a path that is not there, and a mutation of a file no `COPY` path holds are refused before anything runs. |
| `--test CMD` | mutate | the list's `test`, else `make -k test` | The test command, run under `bash -c` in each copy. It must pass unmutated. A mutation that fails it is caught; one that a compiler's `file:line: error:` stops did not build, and fails the run as a survivor does. |
| `--only TEXT` | mutate | every mutation | Run only the mutations whose name holds this text (repeatable). |
| `--jobs N` | mutate, sim, pictures, finish | `0`: mutate and pictures 1 for each processor; sim 1 for each processor, 8 at most; finish: `4` | Mutations run at once; for sim, corner runs of one deck at once; for pictures, boards drawn at once, the scenes in turn after them (`1` draws every picture in turn, in the manifest's order); for finish, the boards of a version whose `sources` and `verify` run at once after the gates; the steps of 1 board run one after the other. A whole number, 0 or more: anything else is a usage error, exit 2. |
| `--force` | check | off | Run every stage, whatever `build/check/state.json` says of the last run. For a change the record cannot see: a file new in a folder the design step lists and did not open (a facts file added to the library), a file an engine reads that no text names (a KiCad library a footprint's 3D body comes from), a file a deck reaches in a way `tools/simreuse.py` does not read. The record holds what the design step opened, by Python's own account of each open (`reads` in the state file), the modules it imported (`modules`), and for SIM the parts file, the library's facts and each file a deck's text names. |
| `--keep-build` | mutate | off, or the list's `KEEP_BUILD` | Each copy starts from the unmutated copy with what its test run built. A control run comes first (each file a mutation changes touched, none changed); when it fails every mutation runs from a clean copy. A mutation that passes on the kept build runs again from a clean copy before it is called survived. A mutation of a file another file of the copy includes by name (a line with `include` and the file's name: a header) runs from a clean copy alone, since a Makefile that names it for 1 reader and not the other fails the test for the build's sake. Each line of the text output ends with `[kept build]` or `[clean copy]`. Not for a Makefile where 1 target generates a file from the changed one and another reads it without being named. |
| `KEEP_BUILD` (Python) / `keep_build` (JSON) | mutate | `False` | `True` asks for `--keep-build` on every run of the list. Anything but `True` or `False` is refused. |
| `--work DIR` | mutate | a temporary folder, removed after | Keep the copies here, one folder per mutation. |
| `--fetch` | sources | off | Read each row's URL once more under Via's own user agent into `<out>/sources/fetched/` and report each as same, changed, new, refused, gone or unreachable; a refusal is never retried. The library is not written. |
| `--package DIR` | verify | `<project>/verification` | The verification package (`PROCESSES.md` P28): requirements, system, simulations, calculations, traceability. |
| `--init` | verify | off | Copy `templates/verification/` into the package and a writeup per `sim/*.cir` into `simulations/<deck>/`, never over a file that exists. `BRIEF.md` and `FACTS.md`, the helpers' brief and facts file, stay out. The new files fail the check until each `<!-- fill ... -->` is written. |
| `--fresh` | verify | off | Start ngspice for every run. Without it `verify` takes a run from `<out>/sim/reuse/`, where the SIM gate keeps each of its ngspice runs, when the hash of all the run read is the same (`tools/simreuse.py`: the deck, every file of its folder, every file its text names, the init files, ngspice's environment variables, the ngspice program); the summary says how many it took. No run is kept of a deck whose text, or a file it includes, holds a word that draws a random number (`agauss`, `gauss`, `aunif`, `unif`, `sgauss`, `sunif`, `limit`, `rnd`, `rndseed`, a source's `trnoise` and `trrandom`), in a subcircuit the deck never uses too. Nor of a deck whose files cannot all be named: a text (the deck, a file it names, an init file) that sets `sourcepath`; a statement that opens a file (`.include`, `.inc`, `.lib file entry`, `source`, `load`, `codemodel`, `file=`) by a name with `$` in it, or by a name that is no file of the naming file's folder, of the folder the deck runs in, or by its own whole path. ngspice finds such a file through a folder the key cannot hold: a script found by `sourcepath` changed, and a kept run still said 2.5 V where a fresh one said 3.0 V. ngspice 42 reads a maker's clamp `limit(x, low, high)` in a `.param` or a `.func` as its own `limit(nominal, spread)`: `limit(5, 0, 1)` is 4 in one run and 6 in another, with `set ngbehavior=ps` too. |
| `--boards LIST` | procure, costs | `1,10` | Units to price, comma-separated; each gets its cheapest order and totals per supplier; for costs, a column each in the totals table, the largest also judging stock. |
| `--step` | gates, export | off | Also export a STEP model. |
| `--fab NAME` | gates, drc, legend | none | Also check a fab's limits: a rule set in `rules/` (`sierra-circuits-web`, `jlcpcb-2layer`, `pcbway-standard`, `oshpark-2layer`) or a `.kicad_dru` path, laid over the project's own rules on a copy in `<out>/fab-<name>/`. A design file's `fab` field does the same for good (`rules/README.md`). |
| `--fab FAB`, `--strict`, `--out OUT` | review | none; off; `<project>/build/review` | `--fab`: the review's DRC also checks a fab's limits, as `gates --fab` does. `--strict`: a warning, or a thing not judged or not confirmed, fails. `--out`: the folder of `proposal.json`, `review.md` and `review.json`. |
| `--accept` | review | off | Write what the proposal file holds into `ratings.json` and `board-rules.json`, and run no gate; a value left null is left out, and an entry the project states already is kept. Not with `--propose`. |
| `--propose` | review | off | Write the proposal file new, over the one that is there. Not with `--accept`. |
| `--place OUT` | legend | none | Write a copy of the board to OUT (`.kicad_pcb`), every designator placed round its part; the project is not changed. |
| `--show` | legend | off | Put every hidden designator back on the silkscreen first, where its footprint has it. |
| `--dsn FILE` | autoroute | `<project>/<name>.dsn`, then `build/route/<name>.dsn` | Specctra DSN exported from KiCad. Absent means the command skips, unless `--apply` is given. |
| `--apply` | autoroute | off | Read the project's `.kicad_pcb` and `.kicad_pro`, route the board with FreeRouting, write the copper into the board file in place (the board before the route is kept as `build/route/<name>.before.kicad_pcb`), then run the DRC gate on it. Takes no `--dsn`. Pass: the router counted nothing open, and the DRC has 0 errors and 0 unconnected items. While the project file sets `unconnected_items` to `ignore`, the open connections are not judged: SKIP, exit 2. |
| `--passes N` | autoroute, design, bench | `20` autoroute and bench, `60` design | FreeRouting optimisation passes. bench takes a whole number above 0. |
| `--threads N` | autoroute, design, bench | engine default; bench `2` | FreeRouting thread count (`-mt`). bench takes a whole number above 0 and also holds the JVM to N processors. |
| `--order` | design (with `--route`), bench | off | design: route in 4 stages, 1 FreeRouting run each, each on the copper of the stages before it: poured nets and every net with copper drawn by hand, the nets of each part of 0.5 mm pitch or less, pairs (names that end in `_P`/`_N`, `D+`/`D-` or `DP`/`DN`), the rest. Writes `build/route/<name>.<n>-<stage>.dsn`, `.ses`, `.log`. Refuses `--seed`. bench: also run each router as `<router>+order`. |
| `--router NAME` | design (with `--route`), bench | design: `auto`; bench: Via's FreeRouting | design: the router, `freerouting` (FreeRouting 1.9.0), `freerouting2` (FreeRouting 2.6.0), `tracewright` (Tracewright on a copy of the board file; no `--order`, no `--seed`) or `auto` (FreeRouting first on a board with fewer than 60 connections to make and Tracewright after it left any open; Tracewright first from 60 and FreeRouting only where it fails; FreeRouting alone where Tracewright is absent; 1 `router:` line says which ran and why). bench: a router by name, or `NAME=JAR` for a FreeRouting 1.9.0 jar, repeatable; the first is the default router. |
| `--time-limit S` | bench | `300` | Seconds per route, a whole number above 0; a route past it is stopped and not judged (exit 2). |
| `--contestants FILE` | bench | none | A JSON list of routers to run on 1 DSN per board: `{"name", "router"}` for a router of Via, `{"name", "command"}` for a FreeRouting-style command line with `{dsn}` and `{ses}` (and `{dir}`, the run's folder). Writes `<out>/<board>/<name>/<run>/` and `<out>/dsnbench.md`. Takes no `--router` or `--order`. With it a run past `--time-limit` is asked to stop, then killed, and a session it wrote is judged. |
| `--repeat N` | bench (with `--contestants`) | `1` | Runs of each contestant on each board, a whole number above 0; the table says whether each run's session is run 1's. |
| `--out DIR` | bench (required) | none | The benchmark's folder: `<board>/<router>/` with the board, `route.txt`, `drc.txt` and `run.json`, and `bench.md`. A run empties its own folder first. |
| `--strict` (highspeed) | highspeed | off | A limit not judged fails the run: one the documents do not set, and one they set that the command does not judge (TI's single-ended impedance and stubs, among others). |
| `--verbose` | highspeed | off | Print the rules that held too. |
| `--item` | now | none (required) | A roadmap item's number, whose title is read from `ee-agent-kit/ROADMAP.md`, or 1 line for work with none. The issue's title is `Work card: <it>`. |
| `--status` | now | none (required) | The project board's word: `Todo`, `In progress` or `Done`, in any case. Work that waits on someone stays `In progress`. |
| `--doing` | now | none | 1 line of what is done now; repeatable, 3 at most. |
| `--blocked` | now | `nothing` | Who or what the work waits for. |
| `--left` | now | `nothing` | 1 thing left; repeatable. |
| `--title` | now | off | Print the issue's title, `Work card: <the work>`, and nothing else. |
| `--write` | now | off | A checkout of the `status` branch: the card goes under its title to its `now/<branch>.md`. |
| `ROOT` (positional) | mcp | `.` | The folder the MCP tools may reach. Every path a call names (`project`, `out`, `dsn`, a `fab` given as a path) must resolve inside it, links followed; a call that names another is refused in 1 line. |
| `--spec FILE` | fields | `<project>/fields.json` | The groups of nets, each group's band and its limits, each limit with its `source`. |
| `--model` | fields | off | Write each group's `model.json` and the engine's input under `<out>/fields/<group>/`; run nothing. |
| `--strict` (fields) | fields | off | A limit that is not judged fails the run. Without it the run exits 2 when no limit was held (`no limit stated: nothing judged`). |
| `DESIGN` | bench | none: rebuild `bench.md` from `<out>` | The design files to route. |
| `PROJECT` | measure | none | The project whose plan of measurements to write: `<out>/measure/plan.md` and `plan.json`, from a fresh SIM run. `--out DIR` names the output folder (default `<project>/build`). Exit 1 when a bound is not planned. |
| `PROJECT` | measured | none | The project whose `measurements.csv` to hold to a fresh SIM run. Writes `<project>/measured.json` and `<out>/measure/measured.md`. `--out DIR` names the output folder (default `<project>/build`). |
| `PROJECT` | bringup | none | The project whose first power-on checklist to write: `<out>/bringup/checklist.md` and `checklist.json`. `--out DIR` names the output folder (default `<project>/build`). Exit 1 when a rail has no pad a probe can reach, 2 for a project with no board or no `ratings.json`. |
| `--template` | measured | off | Write `<project>/measurements.csv` to fill, or `<out>/measure/measurements.csv` when the project has one. Starts no engine and does not wait for the engine lock. |
| `--timeout S` | autoroute, design, mutate | `600` autoroute; design: by the board's size, 120 s and 20 s for each pad-to-pad connection, 900 s at most; `600` mutate | Kill the router after S seconds; for mutate, a test run past it counts as caught (the tests did not pass). A `design --route` stopped at the limit of its size says the size and what to try. FreeRouting 1.9.0 is also stopped 5 s after a warning it logged while it read the board, when it has not started routing by then: it waits at a dialog there (`tools/routers.py`, `DIALOG_GRACE`). |
| `--route` | design | off | Export the DSN, run FreeRouting, merge the session before writing. |
| `--rounds N` | design | `4` | Route again, up to N rounds, with a via reserved beside each pad a pour lost. |
| `--seed BOARD` | design (with `--route`) | none | A routed `.kicad_pcb`, read only, usually the previous version's: its router tracks and vias go to FreeRouting held (`shove_fixed`: pushed aside, never ripped up), so the router keeps the paths that still fit and routes only the rest; seed copper that hangs from nothing goes in unfixed. Left out first and counted: the design's own hand copper, nets the design lost, stitching vias, arcs, and copper that now meets another net's pad or copper, a keepout or the board edge. Prints a `seed:` line with the counts and how many tracks the new route kept. |
| `CHECK BOARD ARGS` | placement | none | `CHECK` is one of `pin_sides`, `placement_audit`, `route_check`, `local_search`, `group_search`; `BOARD` a project folder or `.kicad_pcb`; `ARGS` go to the check as kistack documents them (`U1`, `--ic U1`, `--track 0.15 --clear 0.1 --via 0.5 --edge 0.3` for a board with a `.kicad_dru`). |
| `VIEW BOARD` | inspect | none | `VIEW` is one of `map`, `list`, `probe`, `net`, `islands`, `resistance`, `crossed`, `holes` (each hole's distances to copper, as the DRC gate reads them; exit 1 on a failure, 2 when it cannot run); `BOARD` a project folder or `.kicad_pcb`. KiCad's `pcbnew` reads the board under the venv's Python; only `map` writes files. `--json` goes after the view too. |
| `--box X0 X1 Y0 Y1` | inspect map, list, crossed | none (required) | The window in board millimetres, the x range first. |
| `--layers L ...` | inspect map | every copper layer | The copper layers to draw, one PNG each (`F-Cu.png`); a back or inner layer is drawn as seen from the top, and the picture says so. |
| `--scale PX` | inspect map | `60` | Pixels per millimetre; the longest side stays at 6000 px or under. |
| `--out DIR` | inspect map | `<project>/build/inspect` | Where the PNGs go. |
| `--layer L` | inspect list, probe | none | list: one copper layer only; probe: the track's layer. |
| `--net NAME` | inspect list, probe, islands | none; islands `GND` | list: one net only; probe: the new via's or track's net; islands: the poured net. A local label's net is found as `NAME` or `/NAME`. |
| `--via X,Y` | inspect probe | none | A via at X,Y on `--net`, through every copper layer. |
| `--track "X,Y X,Y ..."` | inspect probe | none | A track through the points on `--layer` and `--net`. |
| `--part REF` | inspect probe | none | A part on the board, moved to `--at` for the probe; its own pads and courtyard go with it. A part the board does not have yet needs `--footprint`. |
| `--footprint LIB:NAME` | inspect probe | none | A new part's footprint, from the project's `fp-lib-table` or KiCad's footprint library. |
| `--nets PAD=NET,...` | inspect probe | none | A new part's pad nets; a pad without one is held clear of every net. |
| `--back` | inspect probe | off | A new part on the bottom face. |
| `--at X,Y` | inspect probe | none (required with `--part`) | Where the part's anchor goes. |
| `--rot DEG` | inspect probe | the part's angle | The part's angle, as the board file writes it. |
| `--size MM` | inspect probe | the net class's via diameter (`.kicad_pro`) | The new via's diameter. |
| `--drill MM` | inspect probe | the net class's via drill | The new via's hole. |
| `--width MM` | inspect probe | the net class's track width | The new track's width. |
| `--from REF.PAD` | inspect resistance | none (required) | One end of the path. |
| `--to REF.PAD` | inspect resistance | none (required) | The other end. |
| `--temp C` | inspect resistance | `20` | The copper's temperature: 1.72e-8 Ohm m at 20 °C, 0.393 % more per °C. |
| `--plating MM` | inspect resistance | the board's hole plating (KiCad's default 0.02 mm) | The copper of each via barrel, round a hole the size of the via's drill. |
| `--new BOARD` | inspect crossed | none | The board after the change: which of the nets that crossed the window it no longer connects (exit 1 on one). |
| `--width PX` | render | `1600` | Image width; the schematic PNG is twice that, the GIF's frames at most 640. |
| `--views LIST` | render | `schematic,2d,3d,layers,isolation` | What to draw, comma-separated, from `schematic`, `2d`, `3d`, `layers`, `isolation`, `spin`, or `all`. `layers` writes `render/layers/<layer>.png` for each layer with something on it and `render/layers.png`; `isolation` writes `render/isolation/<layer>.png` for each copper layer of a board with a hole the hole check judges, and `render/isolation.png`; `spin` writes `render/board-spin.gif`. |
| `--spin-frames N` | render | `36` | Frames in the turning GIF, 12 a second. |
| `--spin-tilt DEG` | render | `-55` | The GIF's tilt about the board's x axis (kicad-cli `--rotate x`): `-55` looks down at the top face, `-125` up at the bottom face. |
| `--spin-zoom Z` | render | `1.0` | The GIF's zoom; below 1 keeps long or tall parts in frame end-on. |
| `--spin-pivot X,Y,Z` | render | none | The GIF's pivot, in cm from the board's centre (kicad-cli `--pivot`); raise Z to the middle of a tall assembly. |
| `--report FILE` | gates | none | Also write the gates table and the deck list into FILE (a version's `docs/gates.md`) between `<!-- workcenter gates NAME -->` and `<!-- workcenter decks NAME -->` markers, NAME the project's `.kicad_pro` name; the prose outside them stays. The one file a gate run writes outside `--out`. |
| `--library DIR` | docs | the nearest `library/` at or above the version | The library whose `sources.csv` names each part's datasheet; a `series.csv` beside it (`Pattern,MPN`) names the parts a series sheet covers. |
| `--lists DIR` | docs | `<repo>/parts/lists` | The priced lists `costs` writes, `<id>.csv` and `<id>.md` per board. |
| `--frames N` | pictures | `0`, off | The framing check: each GIF drawn with N frames into `build/pictures/check/` with one sheet of its frames; scene scripts draw no stills; `docs/` is not written. |
| `--force` | pictures | off | Draw every picture again. Without it a picture is kept when nothing it is drawn from changed since the run that drew it, by the hashes in `build/pictures/record.json`: the board's KiCad files and 3D bodies (a scene: every file of the version but `.md`, and its `reads`), its entry in the manifest, Via's tools, the engines, the path variables of KiCad's own settings, and the files it drew. A scene whose entry names no `reads`, and a board that names a body by a variable neither the environment nor KiCad's settings set, are drawn at every run and never recorded; the summary says which and why. |
| `--from VERSION` | version new | the latest version folder | The folder the new version copies. |
| `--out FILE` | diagram | required | The SVG to write. |
| `--png` | diagram | off | Also write `<out>.png` with `rsvg-convert`, at the drawing's width. |

## `workcenter stock` (the sources' keys and the snapshot's age)

No key is needed. With none, `stock` asks the 4 sources that take none
(`tools/stockopen.py`), in this order:

- `pcbparts`: pcbparts.dev's daily list of JLCPCB's parts library, 50
  parts a request. It finds each part's C-number and class. Its stock
  figure is a day old and differed from JLCPCB's own count by more than 2
  times for 1 part read on 2026-12-10, so it judges a line only when no
  live count was read.
- `jlcparts`: the jlcparts index (`yaqwsx.github.io/jlcparts`), 1 file of
  about 10 MB. It is asked only for a part with no C-number yet, when
  pcbparts.dev is down, does not list the part, or is left out. It gives
  the C-number and nothing else: no stock is read from it.
- `jlcpcb`: JLCPCB's own count for 1 C-number, at 1 request a second. On a
  board of 100 lines or fewer it is read for every line with a C-number.
  Above 100 lines it is read only for a line whose listed stock is under
  10 times the need or under 1000. JLCPCB shows 2 counts, in stock and for
  pre-sale: the smaller is judged and both are printed and kept. When its
  JSON gives no answer, the part's page `jlcpcb.com/partdetail/<C-number>`
  is read for the same 2 counts; so is it when the JSON holds an error
  code other than 400 (JLCPCB's word for a C-number it does not know). A
  429 or a 403 ends it for the run, and no page is read in its place. When
  its count fails, a thin line is not judged on the daily list; a deep
  line passes on it with 1 warning that names the failed count.
- `pcbparts-mouser`: Mouser's stock through pcbparts.dev for a part
  JLCPCB lacks, 10 parts a run.

Each line names the part's class at JLCPCB: basic, preferred or extended.
An Extended part JLCPCB has in stock is 1 warning: JLCPCB's page
`jlcpcb.com/parts/basic_parts`, read 2026-12-10, says "All parts in this
category (Basic & Promotional Extended) qualify for $0 Feeder Loading Fees
in Economic PCBA". No page read states the fee's amount, and the warning
names none.

The board's maker part numbers go to pcbparts.dev, a third party's
server, and the run says so before its first request (on stderr with
`--json`, and in the result's `notice`). `--sources jlcpcb` leaves it out: the jlcparts index then finds
each C-number, and a parts row may still name its own in `SKU`. None of
the 4 is an API with a contract: each was read on 2026-12-10, and an
answer of another shape is `bad answer`.

A key is optional. An official API (`tools/stock.py`) is asked first where
its key is set. A key is read from the environment and from nowhere else:
no file of a project or of this repository holds one, and each user
brings their own. A source whose key is not set is left out of the run. A
source named in `--sources` with a key that is not set answers `no key`. So
does a source with a key that holds a line break, a space at an end or a
control character (a key pasted with its line end): the line names the
variable, never its value, and no reason that is printed or kept holds a
key. No call with a key was made when those 4 adapters were written
(2026-12-10): each follows its published schema.

The machine's cache is `$XDG_CACHE_HOME/workcenter/stock/` (`~/.cache`
with none), never a project's folder: 1 file a source. It holds a
`pcbparts` answer, a `pcbparts-mouser` answer and the jlcparts index
24 hours, and a `jlcpcb` count 6 hours, under the C-number it asked. An
entry with no answer, or stamped later than the machine's clock, is asked
again. `stock --fresh` reads none of it.

| Variable | Values | Default | Effect |
|---|---|---|---|
| `DIGIKEY_CLIENT_ID`, `DIGIKEY_CLIENT_SECRET` | text | unset: `no key` | Digi-Key Product Information API v4, with OAuth client credentials. A Digi-Key API organization and a production app give both. Digi-Key's page states no fee. Limits: 120 calls a minute, 1000 a day. |
| `DIGIKEY_ACCOUNT_ID` | text | unset: KeywordSearch is used | With it, `stock` calls ProductDetails and sends it as `X-DIGIKEY-Account-Id`. Digi-Key's FAQ says keyword search may be 24 hours stale and ProductDetails is real time. The run prints which call it used. |
| `DIGIKEY_LOCALE_SITE`, `DIGIKEY_LOCALE_CURRENCY` | a site and a currency Digi-Key names | `US`, `USD` | The site whose stock and prices are read. |
| `MOUSER_API_KEY` | text | unset: `no key` | Mouser Search API, version 1, part number search. Mouser sends the key by email. Limits: 30 calls a minute and 1000 a day, as a search engine quotes Mouser's page; the page itself was not read. |
| `LCSC_API_KEY`, `LCSC_API_SECRET` | text | unset: `no key` | LCSC's API for agents, version 2. LCSC reviews each application (5 to 7 business days) and lists the caller's IP address. Free. Limits: 200 calls a minute, 10000 a day. |
| `NEXAR_CLIENT_ID`, `NEXAR_CLIENT_SECRET` | text | unset: `no key` | Nexar's supply API (Octopart's data), asked last. 100 matched parts are free, once; then a paid plan. |
| `WORKCENTER_STOCK_SOURCES` | source names with commas: `digikey`, `mouser`, `lcsc`, `nexar`, `pcbparts`, `jlcpcb`, `pcbparts-mouser` | those 7 in that order, a keyed one only where its key is set | The sources `stock` asks, in order. `--sources` wins. |
| `WORKCENTER_STOCK_MAX_AGE` | days, above 0 | `7` | A record older than this judges nothing, in `stock`, `gates` and `next`. `stock --max-age` wins. Use `1` before an order. |

A source has 20 s for 1 answer. A redirect is followed only to the same
host: one to another host is `bad answer`, which names that host, and no
header of the request reaches it.

`--seen` hands back what a page showed for a line no source could judge.
It is refused for a part whose site's own source answered (`--at jlcpcb`
after JLCPCB's live count was read): run `stock` again instead. A rate limit or a refused key ends that
source for the run. 3 answers in a row that are a timeout, a network error
or a server error end it too. JLCPCB's API with a key is not used: its
documents open only to an account JLCPCB approved.

### What is kept of a source's answer

`stock` searches live at each run and writes each answer as read into
`<project>/stock.json`: the stock count, price breaks and currency, the
least order and its multiple, the lead time, the lifecycle, the supplier's
part number and page, the time read, and a replacement Mouser suggests.
The record is the user's own, kept on their machine, and each source is
named as the source of its numbers. Each user brings their own key, and
what a key holder may keep is in that source's own API terms. Via ships no
key, no vendor's data and no parts database: the fixtures' numbers are
invented.

`build/stock/report.md` and `build/stock/report.json` hold the same lines.
The timing log (`build/timings.jsonl`, or the file `WORKCENTER_TIMINGS`
names, which many projects may share) takes each line with no count, price
or status word of a source: a short line there names the part and the
sources that answered.

## `tools/enginelock.py` (the engine lock)

A long command waits its turn on the machine's engine lock and holds it to its end. The other
commands never take it and never wait. `tools/enginelock.py` names each command of
`workcenter --help` in `LONG` or in `SHORT`, and `tests/test_enginelock.py` fails on a command
named in neither. A command is long when it ran over 3 s on the largest input measured, or when
the project and not the command sets its length (a deck's transient, a corner list, a mutation
list, a router's time limit).

| Flag | Of | Default | Meaning |
|---|---|---|---|
| `hold -- CMD` | enginelock.py | | Run CMD under the lock. The exit code is CMD's (128 and the signal for a command a signal killed). |
| `--what NAME` | enginelock.py hold | the command | The name the waiting line and `doctor` show for this run. |
| `held` | enginelock.py | | Exit 0 when this process may run a long command without waiting (the lock is off, or the holder is this process or an ancestor), else 1. |
| `state [--json]` | enginelock.py | | Who holds the lock, since when, and how many wait. |

Times measured on 2026-11-18 on this machine (4 processors, other agents running) with
`WORKCENTER_LOCK=off`, on copies of the fixtures under `tests/boards/` and `tests/chips/` and of
Last Hit v0.16: the wall time of 1 run. The Last Hit rows of `sim`, `measure` and `verify` are from
a 2nd copy that keeps `library/` and `parts/` beside `v0.16/`, where all 12 decks ran; each of those
exited 1 on the board's own findings.

The rows of `pictures`, `check` and `finish`, and the second times of `mutate` and `verify`, were
measured on 2026-12-10 on this machine (4 processors) with the lock on, each run alone, on copies of
the fixtures and of the examples `fan-bulb/v0.1` (with its `library/`), `ring-mouse/v0.5` and
`fire-alarm-communicator/v0.1`. KiCad's 3D models are not installed here: a still of a board whose
manifest says `strict` failed on the parts drawn without a body, and a failed picture is drawn again
at each run.

| Command | Takes the lock | Measured | On |
|---|---|---|---|
| `design --route` | yes | 5.25 s | pass-first-design |
| `gates` | yes | 4.01 s; 14.39 s | pass-rc-divider; Last Hit v0.16 |
| `sim` | yes: its length is the decks' and the corners' | 0.43 s; 11.15 s | pass-rc-divider; Last Hit v0.16 (12 decks) |
| `measure` | yes: it runs the project's sim, every deck and corner, as `sim` does | 0.38 s; 11.47 s | pass-rc-divider; Last Hit v0.16 (12 decks) |
| `measured` | yes, except `--template`: it runs the project's sim, every deck and corner, as `measure` does | not measured | |
| `bringup` | no: 1 netlist from kicad-cli, as `ratings` | not measured | |
| `legend` | yes: it starts no engine, but judges every text against every other | 6.14 s; 14.95 s (`--show --place`); 0.26 s | a copy of basalt v0.3 (179 parts); the same; pass-legend-dense |
| `export` | yes | 2.52 s; 4.98 s | pass-rc-divider; Last Hit v0.16 |
| `render` | yes | 38.93 s | pass-rc-divider |
| `pictures` | yes: it runs `render` for each board, the boards side by side under the 1 lock the run holds | 573.84 s (`--force --jobs 1`); 409.51 s (`--force`, 4 boards at once); 0.38 s (nothing changed: 9 of 9 pictures kept); 110.77 s (the 4 boards' stills drawn again, 5 of 9 kept) | fan-bulb v0.1: 4 boards, 9 pictures |
| `check` | yes: it routes, and runs ERC, DRC and SIM as written | 6.78 s; 0.26 s (nothing changed); 6.21 s (1 part moved in `design.py`: generate, route and DRC ran). 14.42 s; 1.24 s; 12.12 s | pass-first-design. ring-mouse v0.5 `motion`, whose legend fails: a failed stage runs again each time |
| `finish` | yes: it holds the turn for `gates`, `pictures`, `verify` and the other commands it starts, which run inside it | 4.58 s; 589.01 s | pass-rc-divider with a verification package (`gates` 3.8 s, `verify --strict` 0.5 s on the gates' 47 runs); fan-bulb v0.1 (the 4 boards' gates: `driver`'s took 571.6 s, 567.0 s of them its 252 corner runs, and are RED, so no later step ran) |
| `copper` | yes | 16.45 s | pass-copper-strip |
| `highspeed` | yes | 10.58 s | pass-highspeed |
| `fields` | yes | 10.22 s | pass-fields-microstrip |
| `inspect map` | yes | 7.00 s | Last Hit v0.16 |
| `chip` (all but `chip init`) | yes | 38.17 s (`chip gates`) | tests/chips/pass-counter |
| `mutate` | yes | 1210.74 s (`--jobs 4`); 1.90 s and 2.08 s (4 at once, the default), 5.86 s and 6.63 s (`--jobs 1`) | Last Hit v0.16 firmware; 16 mutations of the fire-alarm example's firmware |
| `verify` | yes: it runs the decks again, or each run the gates did not keep; `--init` too, which writes the package and then judges it | 11.23 s (every run started, as `--fresh` does now); 0.47 s (47 of 47 runs taken), 0.56 s (`--fresh`); 566.13 s (`--init`, 131 of 259 runs taken) | Last Hit v0.16 (12 decks); pass-rc-divider with a package, after `gates`; fan-bulb v0.1 `driver`, after `gates`: the 128 runs not kept are its `led_channel` deck's, which includes a maker's library that calls `limit(` |
| `autoroute` | yes: FreeRouting, as `design --route` | not measured | |
| `claims` (all but `--text` and `--init`) | yes: it runs each gate its evidence names | not measured | |
| `bench` | yes: it routes each board with each router | not measured | |
| `ci` | yes: it replays a workflow, `make verify` among its steps | not measured | |
| `review` | yes: it runs ERC, DRC, the ratings, SIM and, when none failed, EXPORT | not measured | |
| `design` (no `--route`) | no | 1.51 s | pass-first-design |
| `design --rules-only` | no | not measured | |
| `drc` | no | 0.84 s; 1.21 s | pass-rc-divider; Last Hit v0.16 |
| `erc` | no | 0.49 s; 0.60 s | pass-rc-divider; Last Hit v0.16 |
| `sources` | no | 1.36 s | Last Hit v0.16 |
| `costs` | no | 0.77 s | the Last Hit repository |
| `doctor` | no | 0.69 s | |
| `procure` | no | 0.54 s | Last Hit v0.16 |
| `placement` | no | 0.53 s (`pin_sides`); 0.48 s (`placement_audit`) | Last Hit v0.16 |
| `ratings` | no | 0.47 s | pass-ratings-node |
| `inspect` (all views but `map`) | no | 0.47 s (`list`) | Last Hit v0.16 |
| `now` | no | 0.26 s (it refused: no `--item`) | this tree |
| `standards` | no | 0.24 s | pass-layout with a `product.json` |
| `references` | no | 0.22 s (`check`) | tests/boards/references/pass/pack.json |
| `docs` | no | 0.21 s | Last Hit v0.16 |
| `diagram` | no | 0.21 s | Last Hit v0.16 |
| `decisions` | no: it reads `build/decisions.json` and the board file | not measured | |
| `lock`, `unlock` | no: `lock` runs 1 DRC of an unrouted board, as `drc`; `unlock` starts no engine | not measured | |
| `diff` | no: it reads 2 board files and starts no engine | 20.1 s of processor time; 0.5 s | the largest pair of the examples (2 boards of 42 and 45 MB); a board of 4 parts |
| `feasible` | no | 0.44 s of CPU | tests/feasibility/pack-short |
| `image` | no | 0.22 s | this tree, at HEAD |
| `next` | no | 0.18 s | pass-rc-divider |
| `new` | no | 0.17 s | an empty folder |
| `fetch`, `curve`, `version` | no | not measured | |

A waiting command prints, on stderr, 1 line at once and 1 every 30 s:

    workcenter: waiting on the engine lock: 2 runs ahead; held by `workcenter gates v0.16` (pid 4242) since 10:02:13, 3 min 5 s ago; lock folder /tmp/workcenter-lock-0

and `workcenter: took the engine lock after 4 min 12 s` when it starts. A run that ended while an
engine it started still runs is named `..., which ended; 1 process it started still runs (pid N)
and keeps the lock until it ends`. A run stopped by SIGTERM or SIGHUP prints
`workcenter: stopped by signal 15 (SIGTERM) after waiting ...` (or `after holding the engine lock
for ...`) and frees its place; a holder first passes the signal to the processes it started and
adds `; passed it to 1 process it started`. A run killed by SIGKILL frees its place when the last
process it started ends. `workcenter doctor` prints `engine lock  free (<folder>)`, or
`held by ... since ..., N waiting (<folder>)`, or `not judged: <why>`; `workcenter --json doctor`
carries `engine_lock`.

How to use it:

1. Run the command as it is. No `flock` in front.
2. A line `waiting on the engine lock: N runs ahead` means the command waits its turn. Do not
   start it again. Read the next line in 30 s; `N` falls as the runs ahead end.
3. `workcenter doctor` names the holder and how many wait.
4. A command that is not a `workcenter` command and starts an engine (a bare `kicad-cli`,
   `ngspice`, a `pytest` file of engine tests) runs as
   `python3 tools/enginelock.py hold --what "<name>" -- <command>`.
5. A script that holds the lock and starts a long command through a process that is not its
   child or grandchild (a service, a process reparented to init) waits on itself forever: run
   the command as a child, or with `WORKCENTER_LOCK=off`.

## `power.json` (beside a board, for `workcenter erc`, `drc` and `gates`)

What the schematic and the board cannot say of the board's power, read by the 4 checks that need nothing
declared (`tools/powerfile.py`). The file is optional, and so is each part. A key no check reads, a part or a
net the board lacks, and a statement the board contradicts are refused on 1 line. The board-gates skill,
"What nobody declares", has an example of the whole file.

| Part | Key | Type | Default | Use |
|---|---|---|---|---|
| `input-protection` | `entries` | object, connector: `from`, `why`, and optionally `volts`, `carries`, `limited`, `one_way`, `project` with `connector` | none: a header that feeds the board is `not judged` | What stands behind a connector power enters at. `from` is `board`, `cell`, `adapter`, `vehicle` or `cable`. `carries` and `limited` hold `amps`, `document` and a `where` with its page. A `board` with a `project` is judged too. |
| | `leaves` | object, connector: why | none | Power leaves the board there. A net no part drives fails. |
| | `protects` | object, IC: `gives`, `document`, `where`, `amps` with `current` | none | An IC that guards the way in. |
| `power-sequence` | `sources`, `fuses`, `switches`, `parts`, `signals` | object, each entry with `source` | none: `not judged` where a number is asked | What a source starts into, what a fuse and a switch take, the order a part's supplies come up in, what keeps a pin down. `rules/power/README.md` gives each form. |
| `battery-safety` | `cells`, `protectors`, `chargers`, `outputs`, `not_cells` | object, by the part | none: `not judged` for each limit asked | The cell's limits and how it is joined, a pack's own cut-offs, the numbers of a part the rules do not hold. `rules/battery/README.md` gives each key. |
| `current-paths` | `currents` | object, `U3.1` or a part: `amps`, `source` | none: the path is `not judged` | The most a pin takes. 0 is refused for a supply input, and a number that differs from `ratings.json`'s for the same pin. |
| | `contacts` | object, connector: `amps`, `source` | Samtec's 4.3 A for KiCad's 2.54 mm pin headers | What 1 contact carries. An entry's `carries` under `input-protection` stands for it, and `input-protection` holds a fuse to the default's row where no `carries` is stated. |
| | `sources` | object, connector: what feeds it | the `entries` of `input-protection` and the `cells` of `battery-safety` | A connector a supply comes in by. |

The rules of the 4 checks: `rules/power/entry.json`, `rules/power/power-sequence.json`, `rules/battery/limits.json`,
`rules/copper/current-paths.json`. Each limit names its document and page.

## `ratings.json` (beside a schematic, for `workcenter ratings`)

| Field | Type | Default | Use |
|---|---|---|---|
| `pack` | name or path | none (required) | The rule pack: a file of `rules/ratings/` without `.json` (`nasa-eee-inst-002`, `ecss-q-st-30-11c-rev2`), or the path of a pack from the project's folder. |
| `nets` | object | none (required) | Each net a source off the board holds: `{"volts": [least, greatest], "source": "..."}` under the net's name, with or without its sheet's slash; 1 net named both ways is refused. `[0, 0]` is the reference. |
| `ambient` | object | none | `{"max": C, "source": "..."}`: the highest air temperature. A limit that falls with temperature is judged there. |
| `parts` | object | none | What the board cannot say of a part: `REF.PIN` with `amps` for the load behind a connector's pin, `REF` with `amps` for the current through a part (RMS for a resistor, a transistor, a fuse, a ferrite and a switch, the average for a diode, the peak for an inductor), `REF` with `volts` for the greatest voltage across a capacitor or a resistor whose 2 nets move together; each with a `source`. A number the command would hold to nothing is refused once the part has facts: the `ratings` skill lists them. `REF` or `REF.PIN` with `watts`: the heat a part gives off, W, split over its pads by copper area, or on 1 pad (`U1.2`), the heat that leaves by that pad; not both for 1 part. `workcenter copper` reads it; `ratings` does not judge it. A 2-pin resistor with `amps` (on the part or on a pin) and a numeric Value gives I^2 R itself. |
| `accepted` | list | none | Failures the owner takes on: `{"part", "rule", "why", "by"}`, `by` as `the owner's decision of YYYY-MM-DD`. An entry accepts 1 failure: where 2 of 1 part stand under 1 rule, `line` holds words of the line the entry means. An entry nothing fails under fails the run. |
| `not_judged` | object | none | Items a block or the designer could not judge: under each item's name, `{"parts": [...], "why": "...", "source": "..."}`, `parts` a list of parts of the schematic. Each is printed as `not judged <name>: <why>`; `--strict` fails on it. The charger block writes it. |

A part's facts are 1 entry of a file in `library/facts/`, in the project's
folder or a folder above it; a rule pack is 1 file of `rules/ratings/`. The
`ratings` skill has every key of both.

An inductor's facts may give `ohms_dc`, its DC resistance at the most, in ohms (0 or more); `blocks.buck` reads it in its dropout sum. A pin of role `input`, `io` or `open_drain` may give `farads`, its greatest capacitance, and a pin of role `io` or `open_drain` `sink`, `{"amps", "volts"}`, the current it sinks at that low voltage; `blocks.i2c` reads both. A part of kind `crystal` gives `hertz`, `ohms_esr` and `farads_load`, and may give `farads_shunt` (C0 typical), `farads_shunt_max` (C0 at the most), `watts_drive` and `terminals` (the 2 pads of the crystal and where its datasheet says so); `blocks.mcu` reads them, and `workcenter ratings` judges none of them.

The SIM gate reads these keys of a part's facts, from an entry that names the
part by `mpn` or `mpns` and whose `source.sha256` is a row of
`library/sources.csv`:

| Key | Facts of | Type | Use |
|---|---|---|---|
| `kept` | a capacitor | pairs `[volts, share of the value kept]` | The maker's DC bias curve; the volts rise from pair to pair; each share above 0 and at most 1.5. `workcenter ratings` reads it too. |
| `kept_celsius` | a capacitor | pairs `[celsius, share against 25 C]` | The maker's temperature curve; each share above 0 and at most 1.5. |
| `kept_celsius_at` | a capacitor | `{"volts": V, "kept": [[celsius, share against 0 V and 25 C], ...]}` | The maker's temperature curve at 1 bias; at that bias the share is the maker's. Refused when its 25 C share is nearer 1 than the share `kept` gives at its bias, when it does not reach 25 C, or when the part has no `kept`. |
| `esr` | a capacitor | `{"ohms": R, "hz": f}` | Series resistance at the frequency it was read at; the SIM gate writes it in series. |
| `esl` | a capacitor | `{"henries": L, "hz": f}` | Series inductance from a figure the maker gives; the SIM gate writes it in series. |
| `kept` | an inductor | pairs `[amps, share of the value kept]` | The maker's L vs current curve; each share above 0 and at most 1.5. |

## `interfaces.json` (beside a board, for `workcenter highspeed`)

| Field | Type | Default | Use |
|---|---|---|---|
| `interfaces` | list | none (required) | Each entry: `interface`, a file of `rules/interfaces/` without `.json` (`usb2`, `usb3`, `ti-am57xx-usb2`, `ti-am57xx-usb3`); `nets`, the pair's 2 nets; optional `gap` (mm, above 0). The command measures each pair's gap on the board and fails a `gap` the board does not have. An empty list is refused. |

The DRC gate reads its nets too: each is held to an unbroken ground (`tools/returnpaths.py`), beside the fast nets the gate finds by itself.

## `build/verify.json` (written by `make verify`)

| Field | Type | Default | Use |
|---|---|---|---|
| `--head`, `--dirty`, `--tree` | flags of `python3 tools/now.py record <code> <step>` | `--tree .` | What `verify/verify.sh` runs on exit: the commit the gate started on, whether the tree differed from it then (`yes` or `no`), the repository's root. |
| the file | object | none until a gate has run | Written by `verify/verify.sh` on exit: gate, verdict (GREEN on exit 0, else RED), last step, the commit it started on, branch, dirty (at the start or the end, untracked files included), moved_to (the commit HEAD moved to during the run, or null), UTC time. Ignored by git. `workcenter now` reads it, and refuses a record that does not have this shape. |

## `make scope`, `make verify-site`, `make check` and the `engine` marker

| Field | Type | Default | Use |
|---|---|---|---|
| `SCOPE_BASE` (make) | git ref | `origin/main` | `make scope` compares the working tree with `git merge-base SCOPE_BASE HEAD`. |
| `TESTS` (make) | test files, space-separated | empty | The files `make check` runs after `make lint`, `make kit` and the kit's own tests (`KIT_TESTS`): the test files of what the change touches. Tests marked `engine` are left out and engine starts refused (`WORKCENTER_NO_ENGINES=1`). |
| `KIT_TESTS` (make) | test files | `tests/test_gate_rule.py tests/test_lead_skills.py tests/test_docs.py::test_no_commit_names_an_assistant_as_its_author` | The kit's own tests that `make check` runs before `TESTS`. |
| `WORKCENTER_NO_ENGINES` | `1` or unset | unset | `1` refuses every engine start in a test run (`make verify-site` sets it): the start raises FileNotFoundError, read as an absent engine. |
| `KICAD_SYMBOL_DIR`, `KICAD_FOOTPRINT_DIR` | folder | `/usr/share/kicad/symbols`, `/usr/share/kicad/footprints` | The folders `tools/kicadgen.py` loads KiCad's symbols and footprints from. `make verify-site` sets both to empty folders of its own, as the fast job's runner has no KiCad; a test that loads them carries `needs_libs`. |
| `WORKCENTER_ENGINE_LOG` | path | a temp file per pytest run | Where each engine start of a test run is written; the `engine` marker is held against it. |
| `-p testshards` | pytest option of `make verify-site` | on | Ends the run with its `not judged:` lines and writes `not-judged.txt` into pytest's base folder (`verify/testshards.py`). |
| `TESTSHARDS_HIDES` | environment variable, set by `make verify-site` | `KiCad's symbol and footprint libraries and every engine` | What the lane hides on purpose. With it set, the `not judged:` lines start with what the run hides, and a mark's groups say `in this run`, not `on this machine`. Unset elsewhere. |
| `--repo`, `--base`, `--head`, `--paths`, `--github-output` | `tools/ci/scope.py` flags | repo: here; head: the working tree | The change to judge; an empty `--base` is full; `--github-output` appends `scope=<answer>` and `desktop=yes` or `desktop=no` to `$GITHUB_OUTPUT`. |
| `--desktop` | `tools/ci/scope.py` flag | off | Ask the Windows and macOS legs whatever the paths (the scope step passes it on a push to main). Without it a path of `DESKTOP_FILES` or `DESKTOP_FOLDERS`, no base, or a diff git cannot read asks them. |
| `--repo`, `--workcenter`, `--python`, `--work`, `--only STEP...`, `--list` | `tools/ci/desktop_smoke.py` flags | the checkout, `workcenter` on PATH, this Python, a new folder | The smoke of a Windows or macOS leg: which checkout, which installed command, the Python with pytest, where the fixtures' copies and logs go, the steps to run alone, or the steps' list. A step's bound is 900 s, the tests' 1800 s; a pipe still held after the kill is waited on 30 s. |
| `CI_APT_UBUNTU_ARCHIVE` | repository variable (Settings, Secrets and variables, Actions, Variables) | unset | `0` leaves the runner's apt files as they are on CI's install path and in the nightly run; anything else runs `tools/ci/apt_archive.sh`, which keeps the runner's mirror and Ubuntu's own archive in the mirror list, sets their priorities fastest first by a sample of 1 MiB from each, at most 5 s, and writes `/etc/apt/apt.conf.d/80apt-archive-ci` (a 15 s timeout and no retry on the same host: a file whose host is silent goes to the next host). In `apt-get update` only: install.sh's download sets its own retries and timeout on apt's command line, which win. Anything but `0` also sets install.sh's `APT_SLOW_PASS_COMMAND` to the script's `--slow` mode. |
| `verdict` as a required check | the repository's settings (Settings, Branches, the rule of `main`) | not stated here | When it is required, GitHub refuses to merge a pull request whose `verdict` is not green. It is a setting, not a file; no document says whether it is on, nor whether GitHub's rule that a branch be up to date is on. |
| `APT_ARCHIVE_CI`, `APT_DIR` and the 1 argument | `tools/ci/apt_archive.sh` | the argument, else `APT_DIR`, else /etc/apt | The folder of apt's files to change. The script refuses /etc/apt unless `APT_ARCHIVE_CI=1`, which the workflows set; a test gives it a folder of its own. Exit 0 when it ran, 2 when it refused or found no folder. |
| `APT_ARCHIVE_PROBE` | `tools/ci/apt_archive.sh` | unset: curl | A command the probe runs in place of curl, with the URL; it prints `<HTTP code> <bytes> <seconds>`. The tests set it to a stand-in; on CI sudo drops it. The probe's own values are constants in the script: 1 MiB, 3 s, ended at 4 s. |
| `--outcome`, `--log`, `--issues`, `--run`, `--date`, `--step` | `tools/ci/nightly_issue.py` flags | none; `--step` may be absent | The night's outcome (`success` or `failure`; any other is refused with exit 2), the gate's log (a path that holds no file: no log), GitHub's JSON list of the open `ci-failure` issues, the run's address, the date of the title, and each step's `name=outcome` in the job's order. Its bounds are constants: 20 FAILED lines, 10 `why:` blocks, 15 lines a block, 40 lines of a log with no `why:`, 300 characters a line, 20000 characters a text. |
| `tag`, `--repo`, `--ref`, `--github`, `--dry-run`, `--github-output`, `images <tag>=<sha> ...` | `tools/ci/tag_release.py` | repo: this repository; ref: `origin/main`; github: `GITHUB_REPOSITORY` | `tag` tags and publishes what the gate passed, `images` starts `image.yml` on each tag and waits. `--dry-run` writes nothing; `--github-output` appends `tags=<tag>=<sha> ...` to `$GITHUB_OUTPUT`. The token is read from `GITHUB_TOKEN`. Its bounds are constants: 125000 characters a release text, 30 s between 2 looks at an image's run, 75 minutes for 1 commit's images. |
| `--root`, `check`, `show`, `fold <version> <date>` | `tools/ci/changes.py` | root: this repository | The repository whose `ee-agent-kit/CHANGELOG.md` and `ee-agent-kit/changes/` are read. `fold` takes a version X.Y.Z and a date YYYY-MM-DD; any other is refused with exit 1. No environment variable. |

## `verify/testshards.py` and `verify/shards.csv` (the tests step of `make verify`)

| Field | Type | Default | Use |
|---|---|---|---|
| `verify/shards.csv` | CSV: `file`, `seconds`, `engine`, `alone` | 142 rows and `*` | Each test file's seconds in a shard, whether it starts an engine (its `no` files run first in a shard), and why it must run alone (it runs in the shard `serial`, after the others). `*` is the row for a file not listed (41.9 s). `verify/README.md` says how to keep it true. |
| `--jobs` | flag of `verify/testshards.py run` | the processors (`os.cpu_count()`) | How many shards run side by side. |
| `--work` | flag of `verify/testshards.py run` | a new folder under `$TMPDIR` | Where the shards' logs go. A folder named here is kept, and must be empty or new; a folder of its own is deleted when green, or kept with `not-judged.txt` alone when a test was not judged, and kept whole when red. |
| `--table` | flag of `verify/testshards.py run` and `table` | `verify/shards.csv` | The table the files are split by, or written from. |
| `--only LIST` | flag of `verify/testshards.py run` | unset: every test file | Run only the files a CSV with a `file` column names; with a `runs` column, its `desktop` rows. A name that is not a test file, or a list that names none, exits 2 before the work folder is made. |
| `verify/desktop.csv` | CSV: `file`, `runs`, `reason` | 1 row per test file | Where each test file runs: `desktop` (Linux, macOS and Windows), `posix` (not Windows), `linux` (Linux only). `tests/conftest.py` skips a file at collection where its row leaves the system out, with the row's reason; `tests/test_desktop.py` fails on a test file with no row. |
| `not-judged.txt` | file in the `--work` folder, or in pytest's base folder under `make verify-site` | written only when a test or a file was skipped | Every test the run did not judge for a reason of where it ran: skipped by a mark, inside the test, or with its whole file at collection, by reason. The summary's last `not judged:` line names it. |

## The container image (`Dockerfile`, `.github/workflows/image.yml`, `tools/image.py`)

| Field | Type | Default | Use |
|---|---|---|---|
| `CI_FULL_IN_IMAGE` | repository variable (Settings, Secrets and variables, Actions, Variables) | unset | `0` sends CI's `full` job to install.sh on every run; anything else lets it run in the image of its own toolchain when the registry gives it. |
| `WORKCENTER_TEST_IMAGE_BUILD` | `1` or unset | unset | `1` runs the real build test of `tests/test_image.py` (`docker build` of the repository, then `workcenter gates .` on a fixture in the image as the calling user), where `docker info` answers; any other value skips it, and `docker info` is not asked. Nothing sets it: not CI, not `make verify`, not `make check`, not pyproject.toml or a conftest.py (a test reads them for it). `.github/workflows/image.yml` builds the image on every pull request that touches the toolchain's files and on every push to main. By hand: `WORKCENTER_TEST_IMAGE_BUILD=1 python3 -m pytest tests/test_image.py::test_the_image_builds_and_runs_the_gates_as_the_calling_user`. |
| `TOOLCHAIN_TAG` | `docker build --build-arg` | empty | The content tag the workflow worked out; `image.py record` refuses the build when the files it copied make another. Empty: not compared. |
| `WORKCENTER_REVISION` | `docker build --build-arg` | empty | The commit the image is built from, written into `/opt/workcenters/ee/image.json`. |
| `APT_UPDATE_TIMEOUT`, `APT_DOWNLOAD_TIMEOUT` | `docker build --build-arg` | empty | Handed to install.sh on the Dockerfile's install line. The image workflow passes `120` and `570`, as CI's full job sets them; a build without them has no bound. |
| `HOME` | the image's environment | `/home/workcenter` (mode 1777) | KiCad and the CLI need a home they can write, for any `--user`. |
| `--rev REV` | `workcenter image`, `image.py tag` | `HEAD` | The commit whose `Dockerfile`, `install.sh` and `requirements.txt` make the content tag. |
| `--repo DIR`, `--owner OWNER`, `--json`, `--github-output` | `image.py tag` | repo: Via's checkout | `--owner` also prints the image's name under that owner, in lower case; `--github-output` appends `tag=` (and `image=`) to `$GITHUB_OUTPUT`. |
| `--base REV`, `--head REV`, `--enabled VALUE` | `image.py decide`, with `--repo DIR`, `--owner OWNER` (required) and `--github-output` | base: required (empty: none); head: `HEAD`; repo: the working folder | Where CI's `full` job runs: `where=image` and the image by digest, or `where=install`, with the reason. `--enabled` is the value of `CI_FULL_IN_IMAGE`. |
| `--out FILE`, `--src DIR`, `--expect-tag TAG`, `--revision REV` | `image.py record` (the Dockerfile's last RUN) | out: `/opt/workcenters/ee/image.json`; src: Via's checkout | Writes the image's record, with the tools' versions (kicad, ngspice, java, python, freerouting, openems, node); exit 1 and nothing written on a doctor that does not pass, on an image without node, on an image whose doctor row `requirements` is not ok (a pin missing, at another version, or whose package cannot be read) or could not be checked, or on another tag than `--expect-tag`. |
| `--src DIR`, `--record FILE` | `image.py check` (CI, inside the image) | src: the working folder; record: `/opt/workcenters/ee/image.json` | Exit 1 when a toolchain file of the checkout is not the one the image was built from. |

## The workflow Board (`.github/workflows/board.yml`, `tools/board.py`)

| Field | Type | Default | Use |
|---|---|---|---|
| `BOARD_TOKEN` | repository secret | none | A classic personal access token with the `project` and `repo` scopes; the board is changed with it. Without it the job prints 1 line and ends green. |
| `BOARD_URL` | repository variable | `https://github.com/users/ThyFriendlyFox/projects/2` | The project board the work cards stand on (`https://github.com/users/<login>/projects/<n>` or `https://github.com/orgs/<login>/projects/<n>`). |
| `--event` | flag of `tools/board.py` | 1 of `--event` and `--all` is required | The issues event's JSON file (`GITHUB_EVENT_PATH`): that 1 card. |
| `--all` | flag of `tools/board.py` | off | Every work card of `--repo`, open and closed; the workflow passes it on its schedule and when run by hand. |
| `--repo` | flag of `tools/board.py` | required with `--all` | The repository, `<owner>/<name>` (`GITHUB_REPOSITORY`). |
| `--board` | flag of `tools/board.py` | required | The project's URL. |

## `copper.json` (beside a board, for `workcenter copper`)

| Field | Type | Default | Use |
|---|---|---|---|
| the file | object | none: the command stops with `no copper.json beside <board>` | The limits of `workcenter copper`. The currents and the heat come from `ratings.json`. |
| `air` | object | none (required) | `ambient` C, above -234.5; optional `h` W/m2 K (10, TI SNVA419C table 1, page 4); `source`. A stated assumption. |
| `temperature` | object | none: not judged | `max` C and `source`: the greatest board temperature. |
| `grid` | object | `drop` 0.05, `heat` 0.25 (mm) | `drop` no wider than the narrowest track of a judged net; `heat` a whole number of `drop`. |
| `plating` | object | the board's own setting | `mm` and `source`: the copper in each barrel. |
| `nets` | object | none (required) | For each power net: `from` (`REF.PAD`, the entry, or a list of them), optional `volts` and `amps_per_mm2` (`max`, `source`; `amps_per_mm2` holds the copper and each barrel). |

## `fields.json` (beside a board, for `workcenter fields`)

| Field | Type | Default | Use |
|---|---|---|---|
| `engine` | name | `openems` | The field solver. |
| `reference` | net | `GND` | The net whose pours are the reference planes. |
| `groups` | list | none (required) | Each group: `name`, `nets`, `kind` (`lines`, the default, or `antenna`), `band_ghz` `[low, high]`, optional `ports` (pads that name a net's ends), and `limits`: `{"measure", "net", "min" and/or "max", "source"}`, the measure one of `impedance_ohm`, `return_loss_db`, `insertion_loss_db`, `next_db`, `fext_db`, `resonance_ghz`, `diff_impedance_ohm`, `diff_insertion_loss_db`, `diff_return_loss_db`. A differential limit's `net` is the group's first net and `pair` its second; the group has 2 nets. A limit may take `unstated` (why the document gives no bound) in place of `min`, `max` and `source`; it is printed not judged, and `--strict` fails it. A measure the run made and no limit names is printed not judged. |
| `settings` | object | `copper` `sheet`, `conductivity_s_m` 58e6, `margin_mm` 3, `cells_per_wavelength` 20, `cells_across_width` 3, `cells_per_dielectric` 4, `port_ohm` 50, `frequencies` 201, `end_criteria_db` -40, `absorbing_cells` 8, `max_timesteps` 200000, `timeout_s` 3600 | The model and the run. `cells_across_width` is the cells across a straight track inside its metal; its edges lie a third of a cell inside the outer 2 lines. `cells_across_width`, `cells_per_dielectric`, `absorbing_cells` and `max_timesteps` are whole numbers of 1 or more, `frequencies` 2 or more, `end_criteria_db` below 0: the run ends once the ports' energy has stayed this far under its peak for 5 samples after its last sample above it and the box's energy is this far under its peak. `copper`: `sheet` (a perfect conductor of no thickness), `thick` (of its layer's stack-up thickness) or `lossy` (an openEMS conducting sheet of `conductivity_s_m`, S/m, default 58e6 from NIST Handbook 100, 1966, 1.2a, p. 2); `thick` and `lossy` need the copper layers' thickness in the stack-up. Every dielectric needs a `loss_tangent` of 0 or more. |

## `sim/thermal.json` (for the SIM gate's junction temperatures)

| Field | Type | Default | Use |
|---|---|---|---|
| `pack` | name or path | none (required) | The rating pack whose `junction.temperature` rules give the derated limit: a file of `rules/ratings/` without `.json`, or a path from the project's folder. |
| `parts` | object | none (required) | `{"U1": {"mpn": ..., "watts": "deck.measure", "source": ..., "from": ...}}`: each part's number and the deck measure that prints its power. `from` (optional): `{"figure": "psi_jb", "celsius": {"85": 101.5}, "source": ...}`, the case's (`theta_jc`), the board's (`theta_jb`, `psi_jb`) or the package top's (`psi_jt`) temperature at each ambient of a run, in C, measured or computed; 2 keys within 0.01 C of each other are refused. With `theta_jc` only, `from` may hold `heat_sink`: `{"name": text, "theta_cs": C/W, "theta_sa": C/W, "source": text}`, each resistance above 0 C/W; text alone is refused. No file: no junction is judged, and SIM says so. |

A part's facts take `thermal` on an `ic`, a diode or a MOSFET:
`{"junction_max": C, "page": n or [n, ...]}`, 1 or more of `theta_ja`,
`theta_jc`, `theta_jb`, `psi_jt`, `psi_jb` in C/W, and `boards`:
`{"theta_ja": "2s2p", ..., "page": n}`, the JEDEC board each figure was
measured on, `1s0p` or `2s2p`. A figure with no board holds no part.
`theta_ja` is judged at every run; the others at a run whose ambient
`from` states. Only theta_ja on the 2s2p board bounds a stated
temperature; one at or under its run's ambient, or one nothing bounds,
holds no part. On a heat sink, equation 5 from the ambient is worked at
every run beside equation 4 from a stated case (or theta_ja where none is
stated); the greater judges (SPRA953D, section 2.2, page 7). A pack's rule
of stress `junction.temperature` holds `celsius`, `share` or
`below_rating`, 1 at least, and may hold `second_reader` (a date or `no`;
the document's when absent); the limit is the least of those it names. A
`read` or `second_reader` date after the machine's UTC day plus 1 is
refused.

## `panel.json` (beside a board, for EXPORT)

| Field | Type | Default | Use |
|---|---|---|---|
| the file | KiKit preset, JSON with `//` comments | none: no panel | Asks EXPORT for a panel through KiKit 1.8.1's `doPanelization`, its Gerbers and drill files, and a check of the count of boards against rows x cols and of a closed outline at least their size. Only a `grid` layout is judged. Without KiKit the panel is not judged and EXPORT is SKIPPED, exit 2. `tests/samples/fab/panel.json` holds a panel cut by V-cuts, the rest kistack's starting values with their source; EXPORT also holds the panel's parts and copper to their distance from its V-cuts and mouse bites (`tools/edgeparts.py`). |

## `mechanical.json` (beside a board, for `workcenter drc`, `export`, `gates` and `check`)

What the board cannot say of its build, 1 part for each check under the check's id. `tools/mechfile.py`
reads it and refuses a part no check reads, a key that stands 2 times and a part that is no object; each
check holds every key of its own part. A design file writes it with `d.files["mechanical.json"]`. `check`
runs DRC again when it changes, and `next` asks for the gates again. No flag and no environment variable
belongs to these checks.

| Part | Key | Value | Use |
|---|---|---|---|
| `part-clearance` | `enclosure` | `{"above_mm", "below_mm", "source"}`, or `{"none": "<why>"}` | The space free over each face. A board with a mounting hole and no `enclosure` is not judged. |
| `part-clearance` | `heights` | reference, value or footprint: `{"mm", "source"}`, with `tail_mm` (a through-hole part's leads out of the other face) and `over_mm` (the space under a heat sink or a shield) | Each part's height under a stated enclosure. |
| `part-clearance` | `overhang` | reference: `{"mm", "source"}` | A body its maker has hang over the edge. Held to the length it hangs. `edge-hole` then leaves that part's own pads alone. |
| `part-clearance` | `mates` | reference: `{"length_mm", "width_mm", "edge_mm", "source"}`, or `{"none": "<why>"}` | A plug's size where `rules/part-clearance.json` holds none; `edge_mm`, how far the board goes past the edge the footprint draws, where that is meant; `none` for a connector nothing plugs into. |
| `connector-access` | `user_edges` | `{"right": "<what of the product is there>"}`: right, left, top, bottom | The user's parts face more than 1 edge. A part at another edge then fails. |
| `connector-access` | `user_side` | `{"front": "<why>"}`, `back`, or both | Buttons, lights, displays or upright ports stand on both faces. |
| `connector-access` | `inside` | reference: why no user reaches it | A port used at assembly or service alone. A connector `board-rules.json` lists under `inside` counts too. |
| `connector-access` | `faces` | reference or footprint: `{"faces", "document"}`; the side of the footprint as its library draws it at 0 degrees, or `up` | The mating side, where the footprint does not say it. Read by `part-clearance` too. |
| `connector-access` | `setback` | reference: `{"mm", "document"}` | How far a port may stand behind its edge, the maker's figure. Refused where the footprint draws the board's edge. |
| `connector-access` | `openings` | reference: why its plug has room there | A mouth at a cutout with board past it. |
| `edge-hole-parts` | `not_a_screw_hole` | reference: reason | A plated hole that takes a wire. |
| `edge-hole-parts` | `soft_termination` | reference: `{"mpn", "document"}` | A ceramic capacitor with soft terminations; the MPN is held to the board's or `parts.csv`'s. |
| `solderability` | `filled_vias` | `{"source": "<the order's line>"}` | The board is ordered with its vias filled and capped. A fab whose rule offers no fill, or not that hole, fails the via all the same. |
| `fiducials-tooling` | `assembler` | a service of `rules/assembly/assemblers.json` (`jlcpcb-economic`, `jlcpcb-standard`, `pcbway`, `sierra-circuits`), a `.json` file of the project's own rules, or `by hand` | Who assembles the board. Required for a board with surface-mount parts. |
| `fiducials-tooling` | `rails` | `assembler` | The assembler adds the rails and the marks on them. Refused for a service whose pages do not say it adds them. |
| `fiducials-tooling` | `why` | text; required with `by hand` | Who places the parts, and how many boards. |

The other files these checks read: `parts.csv` beside the board, else the nearest `parts/catalog.csv` above
(the part numbers `footprint-drawing` holds, and a capacitor's MPN); `library/packages/*.json` in the
project's folder or a folder above (the `ratings` skill, "A package drawing"); `ratings.json` (a pin's
`amps` allows a solid pad where 4 spokes do not carry it); `panel.json` (`cuts.type`, `layout` and
`framing.type` say which sides are V-cuts, and EXPORT holds the panel's marks, rails, size and tooling
holes to the stated assembler). The rule files, each limit with its document: `rules/footprint-drawing.json`,
`rules/polarity-marks.json`, `rules/part-clearance.json`, `rules/access.json` (words alone, no limit),
`rules/edge-hole-parts.json`, `rules/solderability.json`, `rules/assembly/assemblers.json`.

## `board-rules.json` (beside a board, for `workcenter drc` and `gates`)

| Field | Type | Default | Use |
|---|---|---|---|
| `pack` | name or path | none; required when there is no `layout` and no `creepage` | The board rule pack the DRC holds the board to: a file of `rules/board/` without `.json` (`ecss-q-st-70-12c-rev1`), or the path of a pack from the project's folder. The volts and amps come from the project's `ratings.json`, which must stand beside the board. No file: no pack. |
| `via_wall` | `{"um": number, "source": text}` | none: no stated wall | The least copper of a via's wall the fab promises, um, with the fab's document, the place and the date read. Under half the least drill of a judged via, or the file is refused. With `hdi` the lesser of it and the pack's 25 um is taken. |
| `hdi` | `{"source": text}` | none: not HDI | The order or document by which the board is built as HDI under ECSS-Q-ST-70-12C Rev.1, 11.6. The pack's 25 um wall then holds its vias (tables 11-1 and 11-2, page 100). A via's KiCad flag never makes a board HDI. |
| `layout` | list of layout pack names | none | The layout packs the DRC gate holds the board to (`rules/board/`, `"kind": "layout"`): `ti-slva680a-esd`, `ti-szza009-emi`. With or without `pack`. |
| `creepage` | `{"pack": name or path, ...conditions}` | none | The creepage pack the DRC holds every pair of nets to (`rules/board/`, `"kind": "creepage"`), with the conditions it asks. `mil-hdbk-454c-g69` asks `condition` (A, B or C) and `enclosure` (I or II); `ti-slup419-creepage` asks `pollution_degree` ("1" or "2") and `material_group` (I, II or III). With or without `pack` and `layout`. The voltages come from `ratings.json` beside the board. |
| `connectors` | object, reference: why | none | The connectors that leave the device; asked by `ti-slva680a-esd`. A part with a reference J, P or X and digits, or a footprint in a `Connector...` or `TerminalBlock...` library or the `Battery` library, must be named here or under `inside`. |
| `inside` | list of references | none | Connectors that stay inside the device; not judged for ESD. |
| `protectors` | object, reference: what | none | The parts that protect against ESD; each needs a pad on a `ground` net. |
| `ground` | list of nets | none | Ground nets: their connector pins need no protector, and they are judged by the 3:1 rule. |
| `power` | list of nets | none | Power nets held to `ti-szza009-emi`'s 3:1. |

## `build/review/proposal.json` (`workcenter review`)

Written once; a later run keeps it, and `--propose` writes it new. No check reads it.

| Key | Holds |
|---|---|
| `format` | 1 |
| `project`, `how` | The project's name, and the steps in words. |
| `made_from` | The SHA256 of each `.kicad_sch` and the `.kicad_pcb`. `--accept` refuses the file when 1 changed. |
| `ground`, `power` | Net: `take` (true, false, or null for a question) and `why`. |
| `connectors` | Reference: `leaves` (true, false or null) and `why`. |
| `protectors` | Reference: `take` and `why`. |
| `regulators` | Reference: `part`, `inputs`, `outputs` (each `pin`, `name`, `net`, and `volts` with `page` where the part's facts state them), `switch_nets` and `source`. For reading. |
| `nets` | Net: `volts` (`[least, greatest]` or null), `source`, `why`. |
| `loads` | Connector pin, as `J2.1`: `amps` (a number or null), `source`, `why`. |
| `packs` | `ratings`: the derating pack. `layout`: the layout packs written into `board-rules.json`; `[]` writes no board rules. |

## `build/review/review.json` (`workcenter review`)

`format`, `project`, `verdict`, `code`, `gates`, `findings`, `unjudged`, `unconfirmed`, `notes`,
`proposal`. A finding holds `gate`, `severity` (`error` or `warning`), `rule`, `text`, `source`, `page`
(`""` for a rule of KiCad's own), `measured`, `limit`, `refs`, `nets`, `layer`, `at` (`[x, y]` in mm, or
null) and `places`, the other places of the same finding.

A check added to a gate needs no change in `tools/review.py`: a line under the gate's `failures` or
`warnings`, as `fail <rule words> <REF.PIN> <net>: <value>, limit <limit> [<document>: <where>, page N]`,
is read into these fields.

## `mounting.json` (beside a board, for `workcenter drc`, `gates` and `inspect holes`)

`{"holes": {"<reference>": {...}}}`, and the keys of the next section. `Design.mounting_hole()` and `Design.no_fastener()` write the file for a design. A key is the reference of a footprint, for each of its holes a fastener goes through, or `@x,y` (mm on the board) for 1 hole by its centre: a cutout on Edge.Cuts, a slot in the edge, a via, 1 hole of several.

| Field | Type | Default | Use |
|---|---|---|---|
| `fastener` | name | none (required) | What goes through the hole: `M2`, `M2.5`, `M3`, `M4`, `M5`, `M6`, `#2`, `#4`, `#6`, `#8`, `#10` (`rules/holes.json`), or `none` for a hole no fastener uses, with `why` and no other field. |
| `front`, `back` | name or object | none (required) | The widest metal that touches the board on the F.Cu and the B.Cu face: `pan head`, `socket head`, `washer`, `standoff`, `insulated` (none, with `why`), or `{"diameter_mm": number, "bore_mm": number, "source": text}`: `bore_mm` for metal loose on the screw, and a source that names a document of the references index or of `library/sources.csv`. No copper of another net may lie under it. |
| `bond` | `none` or a net | none (required) | The net the fastener is tied to. `none`: no net's copper may meet the fastener. A net: the hole is plated, with a pad of it on both faces. A local label's net is found with or without its `/`. |
| `why` | text | none; required with `fastener` `none`; without it a face that is `insulated`, and a screw smaller than its hole takes, are `not judged` | What the hole is for, what insulates the face, or why the screw is that one. |

Every hole a screw passes is asked for, from 2.0 mm to the widest metal of `rules/holes.json`, by its width and not by its name. A hole with no entry is a `not judged:` warning, which fails with `--strict`; round one whose footprint or reference says it is a mounting hole, copper under the least metal of the largest screw that passes it fails without `--strict` too.

## `barriers` and `bodies` in `mounting.json` (for `workcenter drc`, `gates` and `inspect isolation`)

`tools/isolation.py` reads them. `Design.isolation` holds the 2 keys for a design. A distance is `{"mm": number, "source": text, "volts": number or list}`: the document, its table and page, and, when a README names them, the voltages it is for. A source that names no document of `rules/references/index.json` or `library/sources.csv` is `not judged`. The gate invents none.

| Field | Type | Default | Use |
|---|---|---|---|
| `barriers` | object, name: barrier | none | 2 groups that must stay apart. Its name is the evidence of a README's sentence about it (`claims.json`, `{"barrier": "<name>"}`). |
| `a`, `b` | object | none (required) | The 2 groups. `nets`: names and patterns, `*` for every net the other group does not take. `chassis` (true, of 1 group): every fastener of `holes`, every metal shell on no net of the other group, `edges` and `shells`. |
| `edges` | object, `left`, `right`, `top`, `bottom`: mm | none | With `chassis`: the sides where metal bears on the board, and how far in over its faces. |
| `shells` | list of references | none | With `chassis`: connectors whose metal shell touches the enclosure. |
| `clearance` | distance | none (required) | The least distance on a face, and round the edge or through a hole with no plating. |
| `creepage` | distance, and `slot_mm` | none: not asked | The least way along a face; not under the clearance. `slot_mm`: the least width of a slot with 4 corners that lengthens the way; with none a slot counts for nothing. |
| `laminate` | distance | the clearance | The least distance through the board's material: on an inner layer and between 2 layers. |
| `bridges` | object, reference: `why`, `rating`, `source`, and `pads` | none | Each part with a pad in both groups, and each fastener or shell that ties a net of the other group to the chassis. `pads`: the distance its own pads keep; with none, the barrier's. |
| `bodies` | object, reference: `source`, and `pads` | none | A part with a metal body its footprint does not show by a pad `SH` nor its facts by `shell`; `pads` are its shell's. |

Copper to the board's edge is printed by `inspect isolation` beside `cutout` of `rules/holes.json`, or `edge_clearance` of a rule file of the project's own; the DRC gate fails it as `edge-hole copper-edge`.

## `claims.json` (beside a project's README, for `workcenter claims` and `gates`)

`{"claims": [...], "documents": [...]}`, and no other key.

| Field | Type | Default | Use |
|---|---|---|---|
| `documents` | list of paths | none | Documents read beside the README and each document of the project it links (`.md`, `.txt`, `.rst`, `.adoc`). |
| `claims[].quote` | text | none (required) | The words of the document, without their Markdown marks: a whole sentence, or 3 words or more that stand there once. |
| `claims[].kind` | name | none (required) | `isolation`, `protection`, `rating`, `behaviour`, `status` or `number`. The words quoted say which are allowed, and the kind says which evidence (`rules/claims.json`). |
| `claims[].evidence` | object, a list of them, or `none: not verified` | none (required) | The check, by its form: `gate`, `deck`, `ratings`, `net`, `facts`, `stated`, `hole`, `barrier`, `part`, `board`, `requirement`, `firmware` or `record`, with the keys the `verification` skill's table gives. `fill`, which `--init` writes, fails. |
| `claims[].in` | path | the README | The document the quote stands in, or `the board` for a text printed on it. |
| `claims[].board` | folder, or a list of them | none; required under a version's README | The board of a version (`v0.1/driver/`) whose run holds the entry, where 1 README stands over several boards. |
| `claims[].why` | text | none | A note; nothing reads it. |

## `build-record.json` (beside a project's README, for `workcenter claims`)

The one file that lets a README say a board was built, measured or certified. With it, the README's first section says that the board has been built.

| Field | Type | Default | Use |
|---|---|---|---|
| `built` | date | none (required) | The day, `2027-01-10`. |
| `units` | integer, 1 or more | none (required) | How many were built. |
| `by` | text | none (required) | Who built them. |
| `measurements` | list | none | Each reading: `what`, `value` (with its unit), `instrument`, `date`. |
| `certificates` | list | none | Each certificate: `standard`, `body`, `number`, `date`. |

## `rules/claims.json` (for `workcenter claims`)

| Key | Type | Default | Use |
|---|---|---|---|
| `words` | list | 26 | Each word or phrase that asks for a check: `pattern` (a regular expression, with the `macros`), `kinds`, `why`, `examples` (each held by a test), `negatable` (`not isolated` promises nothing) and `record` (what of the build record it asks for). |
| `kinds` | object | 6 | The evidence each kind of claim takes, and why. |
| `units` | object | V, A, mm, ... | The units that make a number a claim, with their scale. |
| the others | pattern and why | | How a sentence says that it is not verified, not built, simulated, or about holes. |

## `pins.json` (beside a schematic, for `workcenter erc`, `drc`, `gates`, `check` and `next`)

What a project states for the 7 checks of what nobody declares (`tools/pinsfile.py`): 1 part for each
check, under the check's id. No file: nothing is stated, and what a check cannot read is `not judged`. A
key no check reads, and a part that is no object, are refused on 1 line and fail the gate; no check of the
gate then runs. The `board-gates` skill, "pins.json", shows the whole file.

| Field | Type | Default | Use |
|---|---|---|---|
| `floating-inputs.pins` | object, `"U3.4"` to an entry | none | What a part's datasheet says of a pin nothing drives: `held` (`up`, `down`, `biased`, `open`, `floats`, or `driven` for a pin whose symbol gives no type), `part` (the part's Value: an entry is refused after a swap), `source` and `page`. A gate takes `up`, `down` and `floats` alone. An entry that names no input fails. |
| `floating-inputs.connectors` | object, `"J2.4"` to an entry | none | What the board behind a connector does to a line at all times: `held` (`up`, `down`, `driven`), `by` and `source`. It counts only for a part whose supply comes through that connector. |
| `power-up-state.pins` | object, `"U1.EN"` to an entry | none | A key is the reference and the pin's number or name. `open` (`high` or `low`) with `document` and `where`: the level the part gives the pin with nothing on it. `level` with `why`: the level this project wants; the net is still measured against it. `driven` (`"J2.4"`) with `level` and `why`: the pin on the same net that holds it. An entry that fits no pin, or that the rule of a known part contradicts, fails. |
| `swapped-signals.pins` | object, `"U1.GPIO16"` to `{"as", "from"}` | none | The function a pin carries that no table gives it, with the document or the firmware file. `"software": true` for a function the firmware makes by itself. A statement against the pin's own name fails. |
| `swapped-signals.pullups` | object, net to an entry | none | Where an I2C line's pull-up is when it is not on this board: `{"board": "../motion", "net": "SDA"}`, read from that board's schematic, or `{"inside": "U1", "from": "<document, page>"}`. |
| `swapped-signals.speeds` | object, net to `standard`, `fast` or `fast-plus` | `standard` | The I2C mode the pull-up's value is held to. |
| `swapped-signals.polarity` | object, `"U2.RXN"` to text | none | The document and page by which a receiver inverts a swapped pair. |
| `bus-addresses.parts` | object, reference to `{"addresses", "source"}` | none | The 7-bit addresses of a connector, of a part in no table, or of a part firmware straps; `[]` for the controller. A part in the table is held to its own wiring. A part outside it names a page or a URL. |
| `bus-addresses.joined` | object, net to `{"parts", "source"}` | none | Regulators whose maker lets their outputs be joined, and SPI parts meant to take 1 write together. |
| `logic-levels.nets` | object, net to `{"volts": [least, greatest], "source"}` | none | A rail's voltage where `ratings.json` and the rail's name give none. A net stated in both with other numbers fails. |
| `logic-levels.pins` | object, `"U1.14"` to `{"role", "source"}` | none | What the firmware or the circuit makes of a pin: `input`, `output`, `io`, `open_drain`, `analog` or `unused`. `"J1.*"` takes `analog` or `unused` alone. |
| `logic-levels.pulls` | object, net to `{"pin", "ohms", "source"}` | none | A pull-up inside a part that the firmware switches on, with the datasheet's greatest ohms. |
| `logic-levels.accepted` | list of `{"net", "state", "why", "by"}` | none | A level the 2 datasheets leave open, taken on by the owner: `by` is `the owner's decision of YYYY-MM-DD`. |
| `decoupling.pins` | object, `"U3.4"` to an entry | none | What a part's own datasheet says of its pin's capacitor: `"none": true`, or `"within_mm": 3`, each with `source` (`document`, `url`, `where`, `read`). Each entry is printed on every run. An entry for a pin that is no supply pin fails. |
| `debug-access.pins` | object, reference to `{"document", "signals"}` | none | The way in of a part of no known family: each signal's name to its pin number, the ground among them. |
| `debug-access.host` | object, reference to `{"part", "why"}` | none | The part on the board that hands the program on, with the firmware file that does it. |
| `debug-access.not_programmable`, `.through` | object, reference to text | none | A part that takes no program; a part whose path is closed with no firmware running. A part of a known family cannot be called not programmable. |
| `debug-access.probe` | list of nets | none | Signals that need a place to probe, beside every supply net and the ground. |

1 fact is stated 1 time: the pull inside a part, stated under `floating-inputs` or `power-up-state`,
serves both; a pull-up stated under `logic-levels` or `swapped-signals` holds its net for
`floating-inputs`, and one under `logic-levels` serves `swapped-signals`. A pull-up a part's logic
levels give a pin (`pull`, a translator's 10 kohm to its side's supply) holds its net for
`floating-inputs` too, while nothing but a rail reaches the part's enable. The rule files the 7 checks
read are `rules/floating-inputs.json`, `rules/power-up.json`, `rules/signals/signals.json`,
`rules/buses/addresses.json`, `rules/logic/levels.json` (and a project's own `library/logic/*.json`, in
the same form), `rules/decoupling.json` and `rules/debug-access.json`. The checks also read
`ratings.json` (a net's volts), `parts.csv` (a part's number) and the parts' facts; none is asked for.

## `product.json` (beside a board, for `workcenter standards`)

| Field | Type | Default | Use |
|---|---|---|---|
| `kind` | a file of `rules/products/` without `.json` | none (required) | The product kind whose requirements `workcenter standards` lists (`vaping-device-lithium-cell`). |
| `tests` | object, requirement: [IDs] | none | The IDs of the verification package whose PASS in `verification/traceability.md` holds a requirement. |

## `feasibility.json` (for `workcenter feasible`)

The keys: `rules/feasibility/README.md`; the JSON Schema: `rules/feasibility/spec.schema.json`.

## `rules/holes.json` (for the DRC gate's hole check and `Design.mounting_hole()`)

Every number is a document's, each named in `rules/references/index.json`. A number a fab does not publish is absent.

| Key | Type | Default | Use |
|---|---|---|---|
| `fabs` | object, a rule set's name: its page's numbers | the 4 fabs of `rules/` | mm from a hole's wall to copper, `outer_` and `inner_` with `bare`, `plated` or `any` (`by_layers`: by the board's count of copper layers), `cutout`, and `position` and `route`, how far off the drill and the router may be. A board that names no fab takes the least; one whose fab publishes no number is `not judged` under the least any fab publishes. |
| `bearings` | object | 4 kinds | The document and the place of each kind's diameters, metric and inch. |
| `fasteners` | object, a size: mm | 11 sizes | `screw`, the greatest diameter of a `pan head`, a `socket head` and a `washer`, `washer_bore`, the greatest bore, `standoff_hex` across flats (the corners bear), and `footprint`, KiCad's clearance hole that `mounting_hole()` takes. |

## The project files of the checks nobody declares

ERC, DRC and EXPORT find what they judge by themselves. Each file below is optional and states only what the
check could not read: a figure from a document, with the place it stands in. A statement that contradicts
what Via holds from the maker is refused, and no file switches a check off. A statement's own key for its
source is `document` (the maker's document and its number) with `where` (section, page, table or figure);
`crystals.json` writes both in 1 `where`.

### `bom.json` (beside a board, for EXPORT and for every check that asks a part's number)

| Key | Holds |
|---|---|
| `parts` | The parts files, by paths from the project's folder. Default: `parts.csv` beside the board, else the repository's `parts/version/<id>.csv` and `parts/catalog.csv`. EXPORT, the crystal's and the antenna's check read the same files (`ratings.parts_files`). |
| `packages.<MPN>` | `package` and `document`, and `value` for a passive part: what a number no rule of `rules/bom/part-numbers.json` reads says. A number a rule reads is never overruled by it. |

`rules/bom/part-numbers.json` (`series`) holds how a maker's number says its package, value, tolerance and
voltage, with the document; `rules/bom/assembly.json` (`requirements`) what JLCPCB and PCBWay ask of the
list and the placement file.

### `crystals.json` (beside a board, for `workcenter drc` and `gates`)

An object: a crystal's reference, then its figures. Each figure is `{"value": <number>, "where": "<text>"}`;
`where` names a section, page, table or figure, or says `measured` or `estimate`. A reference that is no
crystal of the board fails.

| Key | Unit | What it is |
|---|---|---|
| `stray_farads` | F | Cs in CL = C1 x C2 / (C1 + C2) + Cs: the pins and the tracks, as the crystal sees them. Not taken where the IC's maker states another one, unless it is `measured`; refused under what the pins alone hold |
| `internal_load_farads` | F | The load the IC holds inside, as the crystal sees it |
| `esr_most_ohms` | ohm | The greatest ESR the IC's datasheet allows |
| `allowance_ohms` | ohm | The oscillation allowance (negative resistance): 3 times the loaded ESR under 400 kHz, 5 times above |
| `gm_siemens` | A/V | The oscillator's transconductance: 5 times gmcrit |
| `gm_crit_most_siemens` | A/V | The greatest critical transconductance the datasheet allows |
| `drive_watts` | W | The power in the crystal, held to its facts' `watts_drive` |

An IC in `rules/crystal-layout.json` (RP2040, RP2350, MSP430FR572x, ESP32-S3, ESP32-C6, Renesas RX and RA)
needs only what its row lacks.

### `antennas.json` (beside a board, for `workcenter drc` and `gates`)

| Key | What it says |
|---|---|
| `antennas.<reference>.antenna` | the antenna's box `[x1, y1, x2, y2]` in mm, in the footprint's own frame; with `net`, on the board |
| `antennas.<reference>.clear` | the mm the maker keeps clear round it: 1 number, or `left`, `right`, `front`, `back` (front is the y1 side) |
| `antennas.<reference>.keeps_out` | `copper`, and `parts` and `board` where the maker says so |
| `antennas.<reference>.net` | an antenna drawn in copper: its own net, which may be in the area |
| `antennas.<reference>.document`, `.where` | the maker's document, and the figure and page |
| `no_antenna.<reference>.why`, `.document`, `.where` | a radio part that carries no antenna |

An entry of `rules/antennas/parts.json` and a footprint's own rule area are held whatever this file says.

### `firmware-pins.json` (beside a schematic, for `workcenter erc` and `gates`)

An object by the microcontroller's reference; each value an object of these keys.

| Key | Values | Default | Effect |
|---|---|---|---|
| `map` | a list of files | every source of the firmware folder | The files that hold this part's pin map. Needed with 2 microcontrollers. A header no source includes fails. |
| `nets` | `{name: net}` | the net of the same name | A name whose net is called otherwise. Fails where the schematic has a net of the name's own. |
| `use` | `{name: in, out, inout or a function}` | read from the sources' calls and the name | What the pin does. Fails where a call says otherwise. |
| `unused` | `{net: reason}` | none | A wired net the firmware never touches. Fails where the firmware names it. |
| `table` | a file | the tables in `rules/firmware/` | The maker's pin table of a part Via has none of. |
| `no_firmware` | a reason | none | The part has no firmware here. Stands alone; fails where the project's firmware names pins and no other part runs it. |

### `rules/copper-defects.json` (for the DRC gate)

| Key | Meaning |
|---|---|
| `acute.degrees` | The least angle of bare board between 2 tracks of a net: 90 (Epec, check #4, page 8). `acute.pad_where` is what a slanted pad entry's line says. |
| `via.layers` | The least count of layers a via joins: 2 (Sierra Circuits, DFM Rules). |
| `stub`, `floating`, `sliver` | The document each line names; each is a property with no number. The least width of copper is the `track_width` of the fab's rule set in `rules/`. |
| `mask_web.<fab>` | The fab's least web of solder mask in mm, `colors` it holds for, and `other_mm` for any other mask colour. The board's colour is its stackup's; none named is green. |

A board that names no fab (`Design.fab`, `--fab`) is held to the least of the fabs Via knows: 0.1 mm of
copper and 0.1 mm of mask web in green (JLCPCB).

## `rules/legend.json` (for `workcenter legend` and the DRC gate)

Via's own numbers for the legend; none is from a standard. The least height and stroke come from the fab's rule set in `rules/`.

| Key | Type | Default | Use |
|---|---|---|---|
| `designator_reach_mm` | mm | 2.0 | A designator further than this from its own part's courtyard fails `nearest`. |
| `placer_gap_mm` | mm | 0.15 | The gap the placer leaves between a designator and its part's courtyard. |
| `size_step_mm` | mm | 0.1 | The placer's step down in text height, to the fab's least. |
| `directions_per_side` | count | 2 | More directions on 1 side fail `direction`. |

## `rules/references/index.json` (for `workcenter references`)

| Key | Type | Default | Use |
|---|---|---|---|
| `rules` | list of globs from the repository's root | none | The rule files `references rules` reads with no PATH: JSON rules, facts and `.kicad_dru` files. |
| `code` | list of globs from the repository's root | none | The tool code and tests `references rules` reads for citations: `["tools/*.py", "tools/workcenter", "tests/*.py", "tests/boards/*.py", "ee-agent-kit/lead/*.py"]`. |
| `numbers` | list of `{"pattern", "family"}` | none | The families of document numbers looked for in code, fab rule files and JSON rules' texts. A pattern that is not a regular expression is refused. |
| an entry's `kind` | `standard`, `application note`, `datasheet`, `report`, `user's guide`, `web page`, `paper` or `book` | none | The first 5 are held by `sha256`; a web page by its `values`; a paper or a book is cited and not held. |
| an entry's `names` | list of texts | `[]` | The texts code names the document by, e.g. `["SLVA477C"]`. |
| a web page entry's `values` | list of `{"says", "for"}` | none | Each value the rules take from the page: the page's own text and the rule that takes it. |
| a tool's or a test's `CITES` | `{"<index id>": "<where in it>"}` at module level | none | The documents the file cites. |

## `pictures.json` (a version's, for `workcenter pictures`)

| Key | Type | Default | Use |
|---|---|---|---|
| `boards[].path` | path | `.` | The board's project folder, relative to the version. |
| `boards[].name` | string | `base`, or the nested folder's name | The layer images' prefix in `docs/layers/` (`base-F-Cu.png`). |
| `boards[].prefix` | string | empty, or `<name>-` | Put before each still's name in `docs/` (`display-board-top.png`). |
| `boards[].strict` | bool | `true` | A part the 3D views draw without a body fails the board (`render --strict`). |
| `boards[].stills` | list | the five board views and `schematic.png` | The images of `build/render/` copied into `docs/`. |
| `boards[].layers` | file name | `layers-<name>.png` | The layer sheet's name in `docs/`; `null` copies no layers. |
| `boards[].isolation` | file name | `isolation-<name>.png` on a board with a hole the hole check judges, else absent | The isolation sheet's name in `docs/`, with 1 image a copper layer in `docs/isolation/`; absent copies none. |
| `boards[].spins[]` | list | from above; from below too with parts on both faces | Each turning GIF: `as` (its name in `docs/`), `tilt`, `zoom`, `pivot`, `frames` (36). |
| `scenes[].script` | path | each top-level script that imports `scene` | Run with the venv's Python from the version folder. |
| `scenes[].what` | string | the script's docstring | What the script draws; `workcenter docs` lists the script with it. |
| `scenes[].copy` | map | none | Files the script writes, relative to the version, and their names in `docs/`. A scene with no `copy` is drawn on every run. |
| `scenes[].reads` | list of paths | none: the scene is drawn at every run | Files outside the version folder the script reads, relative to the version: a change of one draws the scene again. `[]` says the script reads none, and lets the scene be kept. With no `reads` nothing says what the script reads there, so the scene is drawn at every run and the summary says so. |

## `tools/scene.py`

| Field | Type | Default | Use |
|---|---|---|---|
| `WORKCENTER_SPIN_FRAMES` | integer | the script's `frames` (36) | Frames in each turning GIF; `pictures --frames` sets it. |
| `WORKCENTER_PICTURES_CHECK` | `0`/`1` | unset | Set by `pictures --frames`: `stills` draws nothing, `spin` writes a sheet of its frames and prints `frames: <path>`. |
| `WORKCENTER_SRC` | path | set by `pictures` | Via's checkout, for a script that looks for its tools. |

## `tools/wrlgen.py`

| Preset | Flags | Default | Use |
|---|---|---|---|
| `usb-c-vertical OUT` | `--height H`, `--base W D H`, `--shell W D WALL` | 7.0; 9.9 6.2 1.6; 9.0 3.6 0.25 | Vertical USB-C receptacle body: plastic base, metal shell, tongue. |
| `connector-510 OUT` | `--collar D`, `--height H`, `--tab-radius R` | 9.5; 4.0; 4.0 | PCB-mount 510 battery connector: collar with an M7 x 0.5 internal thread, insulator, spring pin, four tabs. |
| `cartridge-510 OUT` | `--diameter D`, `--length L`, `--fill F` | 10.5; 52; 0.6 | 510 cartridge for assembly renders; z = 0 is the collar top, the thread reaches down into it. |
| `pouch-cell OUT` | `--size W D H` | 25 8 35 | Li-polymer pouch cell standing on its long edge. |
| `display-module OUT` | `--pcb W D T` | 38 12 1.2 | 0.91 in 128 x 32 OLED module lying face up. |
| `leadless OUT` | `--body W D H`, `--pins NX NY`, `--pitch P`, `--terminal L W` | 4 4 0.55; 7 7; 0.5; 0.4 0.25 | QFN, DFN or SON body: moulding, a terminal at the foot of each side (NX per top and bottom edge, NY per left and right edge), a pin 1 dot top left. |
| `gullwing OUT` | `--body W D H`, `--leads LEFT RIGHT`, `--pitch P`, `--span S`, `--lead W T`, `--standoff H` | 0.8 1.6 0.75; 2 1; 1.0; 1.6; 0.22 0.12; 0.05 | SOT-23, SOT-523 or SC-70 body on a standoff, leads bent down to feet `S` apart tip to tip; the defaults are Diodes' SOT523 drawing. |
| `threaded-stud OUT` | `--major D`, `--pitch P`, `--height H`, `--tail D LEN`, `--shoulder D H` | 1.6; 0.35; 4.0; 0.7 1.6; 1.5 0.4 | Threaded contact stud in a through-hole pad; `--tail 0 0 --shoulder 0 0` for a bare threaded barrel. |

Every number is millimetres; the file is written in KiCad's VRML unit (0.1 inch).

## `tools/kicadgen.py`

| Command | Flags | Use |
|---|---|---|
| `pins LIB:SYMBOL...` | | Pin numbers, names, types and positions of library symbols. |
| `footprint LIB:FOOTPRINT...` | `--lib NAME=DIR` (repeatable) | Pads, layers, drills and courtyard; `--lib` reads a project `.pretty` folder. |
| `symbol-add LIB.kicad_sym` | `--from PINS.csv` (required), `--name NAME` (default the CSV's stem), `--reference R` (default `U`), `--footprint LIB:FP`, `--datasheet URL`, `--description TEXT` | A one-unit symbol from a datasheet's pin table, a CSV of `Number,Name,Type,Side` (KiCad's electrical types; `left`, `right`, `top`, `bottom`; an empty name is `~`): each pin on its side in the table's order, 2.54 mm apart, every pin end on the 1.27 mm grid, the body sized round the names. Appended as text before the library's closing parenthesis, so the symbols there keep their bytes; a new library is started. Refuses a name already in the library, an unknown type or side, a pin number twice. Writes only `LIB`. |

## `tools/harvest.py`

What the projects taught Via, read from the repository itself
(`PROCESSES.md` P35). The first 3 listings read git objects; `later` reads
the checkout's files. None writes anything. `--repo DIR` (default this
checkout) and `--json` stand before the listing's name.

| Command | Flags | Use |
|---|---|---|
| `branches` | `--main REF` (default `origin/main`), `--refs PREFIX` (default `refs/remotes/origin`) | Every branch under the prefix: its own commits, and the share of the lines they added to Via itself that main holds. A line counts without the number of a mistake, a process or a step. |
| `scripts` | `--ref REF` (default `HEAD`), `--root DIR` (default `examples`) | The scripts the projects wrote for themselves, by file name: the projects that wrote each, and the functions 2 or more of them define. |
| `mistakes` | `--ref REF` (default `HEAD`) | The mistakes log by process: its entries, and the entries that name an earlier entry of the same process. |
| `later` | none | The candidates under "Later" in the checkout's `ee-agent-kit/ROADMAP.md`, as the file stands: each row's rating against its 6 scores, each score against its anchors, the order, and the evidence (an entry of the mistakes log, a file in backticks, a line that the file has). Exit 1 with 1 line for each row that does not hold. |

## `tools/kicadgen.py`

| Field | Type | Default | Use |
|---|---|---|---|
| `KICAD_SYMBOL_DIR` | path | `/usr/share/kicad/symbols` on Linux; the install's `symbols` folder on macOS and Windows (`tools/hostos.py` `kicad_dirs`) | Symbol libraries to read. |
| `KICAD_FOOTPRINT_DIR` | path | `/usr/share/kicad/footprints` on Linux; the install's `footprints` folder on macOS and Windows | Footprint libraries to read. |
| `KICAD10_SYMBOL_DIR`, `KICAD10_FOOTPRINT_DIR` | folder | the install's | KiCad's own variables for its libraries. Read on macOS and Windows after `KICAD_SYMBOL_DIR` and `KICAD_FOOTPRINT_DIR`; not on Linux, where Via's own variables do that job. |
| `FREEROUTING_JAR` | path | `/opt/workcenters/ee/freerouting/freerouting.jar` | Used by `route()`. |
| `Design.files` | dict | `{}` | Text files `workcenter design` writes beside the project, by path under it: a block's deck, `ratings.json`, `parts.csv`. A path that is absolute, climbs out with `..`, names the project folder, or names a file `write()` makes itself is refused before anything is written. |
| `place_designators` | bool | `False` | `True`: the board is written with every designator placed round its part (tools/legend.py), the same on every run. |
| `designator(ref, x, y, angle)` | method | none | Fixes 1 designator by hand; the placer leaves it, the DRC gate judges it. |
| `mounting_hole(ref, at, fastener=, front=, back=, bond=, sch_at=, footprint=, why=)` | method | none; `footprint` KiCad's hole for the fastener, `why` empty, the rest required | Places a mounting hole, its entry in `mounting.json` (above) and the room round it: a rule area on each copper layer for `bond="none"`, the pad's own clearance for a bonded hole. `workcenter design` refuses a mounting hole placed with `add()` on 1 line. |
| `keepout(..., pours=)` | bool | `False` | `True`: the area keeps filled zones out too. |

## `tools/stretch.py`

| Flag | Default | Use |
|---|---|---|
| `DESIGN` | none | The design file. Python's own parser reads it, so a number in a comment or a string never moves. |
| `--cut X` | none (required) | The x of the cut, mm: every board x-coordinate east of it moves. |
| `--grow G` | none (required) | How far, mm; a negative G moves west. |
| `--outline X0 Y0 X1 Y1` | the file's `outline=(...)` | The board's extent, when the file computes its outline. A pair counts as a point within 5 mm of it. |
| `--out FILE` | the design file | Write here instead. Either way the result goes to a new file first and replaces the target once it is complete. |
| `--dry-run` | off | Print what would move and what stays for a look by hand; write nothing. |

## `tools/hooks/install_hooks.py`

| Flag | Default | Use |
|---|---|---|
| `--settings PATH` | `~/.claude/settings.json` | The Claude Code settings file to add the 2 PreToolUse hooks to: the one that refuses `cd` and the one that refuses a test edited by a script. Existing settings and hooks are kept; each hook is added once, and a second run changes nothing. Writes only that file. Run by hand: writing a user's settings is their decision. |

## `environment/setup.sh`

| Field | Type | Default | Use |
|---|---|---|---|
| `WORKCENTER_REPO` | URL | this repository | Where the cloud environment clones from. |
| `WORKCENTER_REF` | branch or tag | `main` | What it checks out. |


## `ee-agent-kit/lead/gate-and-push.sh` (the gate on a machine with no CI)

| Name | Kind | Default | What it does |
|---|---|---|---|
| `GATE_DIR` | path | none (required) | The folder of the lock (`GATE.lock`) and of the run's files: `verify-<label>.log`, `gate-<label>.status`, `gate-<label>.foreign` and `gate-<label>.look`. |
| `GATE_FOLDERS` | paths, `:` between them | none | More folders whose scripts count as a helper's work. |
| `GATE_QUIET` | command | `quiet.py` beside the script | The program that prints busy processes; nothing means quiet. |
| `GATE_QUIET_SECONDS` | seconds, a number, 0 or more | `15` | Between 2 looks for quiet before the gate; a fraction works. |
| `GATE_QUIET_TRIES` | a whole number above 0 | `3` | Quiet looks in a row before the gate starts. |
| `GATE_QUIET_LIMIT` | whole seconds, 0 or more | `3600` | How long to wait for quiet; then exit 4. The wait counts real seconds. |
| `GATE_SAMPLE_SECONDS` | seconds, a number above 0 | `20` | Between 2 looks for helpers' work during the gate. |
| `GATE_STOP_SECONDS` | whole seconds, 0 or more | `30` | What a stopped make and its process group get to end before SIGKILL. Keep it above what make's tests need to end their own children: testshards' shards run in sessions of their own. |

Any other value of `GATE_QUIET_SECONDS`, `GATE_QUIET_TRIES`, `GATE_QUIET_LIMIT`, `GATE_SAMPLE_SECONDS` or `GATE_STOP_SECONDS` is a bad call: exit 2 with 1 line on stderr, before the lock.

<!-- Rules for these tables:
     · Every shipped option appears here — an undocumented option is a
       defect.
     · New options land in this table in the same PR that adds them.
     · Defaults shown here are the real defaults in code, not intended
       ones. -->
