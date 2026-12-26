# WORKCENTER.md — Via

<!-- This file at the root marks the repository as a workcenter to
     skills/attached-repos. install.sh copies it to
     /opt/workcenters/ee/WORKCENTER.md so an environment without the
     repository attached still finds it. -->

Via turns a KiCad 10 project into fabrication outputs that
passed every gate. "Done" means `workcenter gates <project> --strict`
prints GREEN. For a project with a `ratings.json` beside its schematic,
that GREEN needs its ratings held: `build/ratings/report.json` says
`RATINGS HELD`, and the files that run read are the files there now.
`gates` reads that record and does not run `ratings`.
`workcenter next <project>` says nothing is left only then.
`workcenter next <project>` names the one step that is left at any point.

It also turns a chip project (RTL, benches, timing constraints and
`chip.json`) into a GDSII mask layout on an open process. "Done" there
means `workcenter chip gates <project> --strict` prints GREEN; see "Chip
gates". `workcenter next <project>` names the one step for a chip too.

## Verdicts

The last line of `workcenter gates` is the verdict, also with `--report`.
Its exit code says the same. Every failure and every warning is printed
above it, each on its own line.

| Last line | Meaning | Exit code |
|---|---|---|
| `GREEN` | Every gate that had something to run passed, with no warning. | 0 |
| `GREEN with N warnings` | Every gate passed, and N things were named and not failed on. Each is printed. Ratings that are not held are 1 of them. The project's gates report names each one it keeps, and why. `--strict` fails on all of them. | 0 |
| `GREEN ... (nothing to run for: erc, drc, export)` | As above, for a project that gives some gates nothing to run: decks and no board. The line names those gates. | 0 |
| `RED` | A gate failed, or an engine stopped with an error. | 1 |
| `RED (ratings not held)` | `--strict`: every gate passed, and the project's `ratings.json` is not held by its ratings record. | 1 |
| `RED (stock not held)` | `--strict`: every gate passed, and the project's `stock.json` does not say `STOCK HELD`. A plain run counts it as 1 warning. | 1 |
| `RED (claims not held)` | `--strict`: every gate passed, and `README.md` says something that no check of this run stands behind (`workcenter claims`). A plain run counts it as 1 warning. | 1 |
| `SKIPPED (GATE: engine missing)` | A gate did not run because its engine is absent. A run with an absent engine is never GREEN. | 2 |
| `SKIPPED` | No gate had anything to run. | 2 |

The line above the verdict says the ratings:
`RATINGS held: build/ratings/report.json says RATINGS HELD`,
`RATINGS not held: <why> (workcenter ratings <project>)`, or
`RATINGS not asked for: no ratings.json beside the schematic`. `<why>` is
`no build/ratings/report.json yet`, `<file> changed after the last run`,
`<file> is gone since the last run`, `<file> is new since the last run`,
or the last run's own count (`N not judged`, `N fail`,
`nothing judged (N not judged)`). `<file>` is its path from the project's
folder (`../parts/catalog.csv`). The ratings record names each file its run
read with its SHA256: the schematic, `ratings.json`, the parts files it was
given (`--parts`, else `parts.csv`), the pack `ratings.json` names, and
every facts file. A file touched and not changed is the same file. A
`RATINGS HELD` record that names no file is not held. A file that is no
record of a run is refused in 1 line naming the key
(`build/ratings/report.json: details is no object`). `--report` writes the
same line and verdict into the report. With `--json`, stdout holds the
gates' records alone, as before; the ratings line and the verdict line go
to stderr.

`workcenter review` ends in 1 of 5: `REVIEW CLEAN`, `REVIEW FOUND NO FAULT (N not confirmed, M not
judged)`, `REVIEW FOUND NO ERROR (N warnings, ...)`, `REVIEW FOUND FAULTS (...)`, `REVIEW SKIPPED (...)`.
Only the first says nothing was left aside. None of them is `GREEN`: a board is done by `gates`.

`workcenter doctor` reports each engine as ok, absent or MISSING, or n/a
(the xvfb row off Linux, where renders through Xvfb do not run). Its
`kicad-python` and `pcbnew` rows are advisory: KiCad's own Python, asked
as a child whether it imports pcbnew; `design --route` stitches pours
there (`tools/kicadchild.py`). Off Linux, the `kicad-cli` and `ngspice`
rows name the program found and where doctor looked. A gate
whose engine is absent is skipped with the engine's name. Its first line
reads `ok`, or `degraded` or `fail` with the names of what is absent:
`workcenter ee: degraded, without freerouting`. `fail` is a required
engine. The 2 hook lines are for a Claude Code session (P8 step 1); an
absent hook does not make the line `degraded`.

`workcenter verify` ends with a line of its own. `REQUIREMENTS MET` needs
every requirement PASS, no problem in the package, and the decks run at
their corners. `REQUIREMENTS NOT MET (...)` names what is short. A
requirement whose deck ran no corner is "judged as written only": the
line counts it, the requirements are not met, and `--strict` fails on it.
A requirement's check is judged at the corners whatever its deck's own
bound says about them. The gate's own status, `PASS verify`, says only
that the package agrees with a fresh run: a package that records a FAIL
honestly passes it.

## Tools

| Tool | Version | Command | Installed by |
|---|---|---|---|
| KiCad | 10.0 | `kicad-cli` | `install.sh` (PPA kicad/kicad-10.0-releases) |
| ngspice | 42 | `ngspice` | `install.sh` (Ubuntu 24.04 archive) |
| FreeRouting | 1.9.0 | `workcenter design <design.py> --route [--seed <previous .kicad_pcb>\|--order] [--threads N]` (generated boards, headless); `workcenter bench <design.py>... --out <dir>` (the routing benchmark; `--contestants <file>` runs several routers on 1 DSN); `workcenter autoroute --apply <project>` (hand-drawn boards, headless: the board file is read, routed and written in place) or `workcenter autoroute <project> --dsn <file>` (a DSN exported from KiCad, session only) | `install.sh` (GitHub release, SHA-256 pinned; 2.1.0 hangs after routing when its GitHub version check cannot succeed) |
| FreeRouting 2 | 2.6.0 (its command line; `install.sh` still pins the 2.5.0 jar, which is run with the flag it had) | `workcenter design <design.py> --route --router freerouting2`; `workcenter bench <design.py>... --out <dir> --router freerouting2` | `install.sh --freerouting2` (GitHub release, SHA-256 pinned, with a Temurin 25.0.5+8 JRE, SHA-256 pinned); opt-in. `FREEROUTING2_JAR` names another jar. `--router auto`, the default, never runs it. |
| Tracewright | 0.1.1 (commit 46d59d8, MIT) | `workcenter design <design.py> --route --router tracewright` (it routes a copy of the board file; Via reads its copper back, runs its own DRC and names each rule the router broke); `--router auto`, the default of every command that routes, takes it for a board with 60 connections or more to make, and after FreeRouting left connections open, and says which router ran and why | every installer, built from that commit with `cargo build --release --locked`, the commit id checked: `install.sh` with Ubuntu's Rust 1.85 (`rustc-1.85`, `cargo-1.85`; `install.sh --tracewright` alone, `--no-tracewright` or `INSTALL_TRACEWRIGHT=0` leaves it out), `install-macos.sh` and `install.ps1` with Rust 1.85.1 from its archives, each SHA-256 pinned in `toolchain/desktop.json`. The program is at `$WORKCENTER_ROOT/tracewright/bin/tracewright`, or where `TRACEWRIGHT` points. `workcenter doctor`'s `tracewright` row is ok with its version; absent it degrades Via and names the command that installs it, advisory only where the installer was told to leave it out. |
| openEMS | 0.0.35 (Debian 12's `0.0.35+git20190103.6a75e98+dfsg.1-3.2`) | `workcenter fields <project>`, as its own program on an XML file the command writes; `OPENEMS` overrides the path | `install.sh` and `install.sh --openems` (Debian 12's 4 packages from `deb.debian.org`, each SHA-256 pinned; Ubuntu 24.04 has no package) |
| KiKit | 1.8.1 | `tools/panel.py` under `KIKIT_PYTHON` (EXPORT's panel, for a project with `panel.json`); its `doPanelization`, not the `kikit` command, which imports wxPython | `install.sh` (PyPI, `requirements.txt`) |
| kicad-python (kipy) | 0.8 | `/opt/workcenters/ee/venv/bin/python` | `install.sh` (PyPI) |
| librsvg | 2.58 | `rsvg-convert` (SVG to PNG for `workcenter render`) | `install.sh` (Ubuntu 24.04 archive) |
| FFmpeg | 6.1 | `ffmpeg` (the turning GIF of `workcenter render --views spin`) | `install.sh` (Ubuntu 24.04 archive) |
| kicadgen | this repo | `workcenter design <design.py> [--route [--seed <board>]\|--check\|--rules-only]`; `python3 tools/kicadgen.py pins\|footprint\|symbol-add` | `install.sh` (part of the checkout) |
| Placer | this repo | `tools/placer.py`: `placer.place(d, rules)` in a design file places every part added without `pcb_at` by its rules, inside the design's outline (a polygon too), with fan-out room in front of each fine-pitch pin row and each net class's clearance between pads; `workcenter design` prints `placed:` and 1 `place:` line for each rule that does not hold, and exits 1 on one. The places of 1 input are kept in `<project>/build/place-cache.json` (with `--out`, in that folder) under the hash of everything the placer reads; on a hit they are read back, `placed:` ends in `cached`, and every rule is checked on them again. `design --check` reads the project's cache from a copy and writes nothing in the project; `--no-cache` places again | the checkout |
| pdfminer.six, PyYAML | 20260107, 6.0.3 | `workcenter curve` (a PDF page's vector paths), `workcenter ci` (a GitHub workflow), each run under the venv | `install.sh` (PyPI) |
| workcenter CLI | this repo | `workcenter` | `install.sh` (symlink to `tools/workcenter`) |
| Container image | this repo | `workcenter image [--rev REV] [--json]`; `docker run --rm --user "$(id -u):$(id -g)" -v "$PWD":/work ghcr.io/<owner>/via:<tag> workcenter gates .` | `.github/workflows/image.yml` (the Dockerfile runs `install.sh`) |
| Engine lock | this repo | `tools/enginelock.py`: a long command (`design --route`, `gates`, `sim`, `measure`, `export`, `render`, `copper`, `highspeed`, `fields`, `mutate` and the others of docs/CONFIGURATION.md's table) waits its turn on the machine's engine lock and prints where it stands every 30 s; the others never wait. `make verify` holds it for the whole gate, and `make verify-site` for the whole fast gate. `WORKCENTER_LOCK=off` turns it off; `workcenter doctor` shows it; `python3 tools/enginelock.py hold -- <command>` puts any other command under it | the checkout |
| Timing log | this repo | `tools/timings.py`: every `workcenter` command appends 1 JSON line to `<project>/build/timings.jsonl` when it ends (with `--out`, to that folder): the command, its arguments, start, wall seconds, exit code and its stages (`gates`: `erc`, `drc`, `sim`, `export`, `ratings`, `report`; `design`: `load`, `route`, `write`, `count`; `pictures`: each `render`, `spin` and `scene` it drew; `sim`: `deck <name>` and `corners <name> <group>` for each group of corners; `verify`: `package`, `sim`, `check`; `mutate`: `build` (the unmutated run), `control` (of a kept build) and `mutation <name>`; `docs`: `read`, `write`; `costs`: `board <id>`, `tables`; `sources`: `bom`, `check`; `ratings`: `netlist`, `judge`, `report`; `procure`: `bom`, `price`; `check`: `hash`, the design step's stages and each of `erc`, `drc` and `sim` it ran; `finish`: each step it started; a long command's `lock` wait), and what it came to (`result`, and `why`: each reason it is not a pass). A command run inside another (a gate inside `gates`, a `workcenter` command a `mutate` test starts) logs its stages into the outer command's line. `workcenter timings <folder>` prints the runs, failed runs, total, mean and longest seconds of each command and stage from every log at and under the folder; `workcenter timings <folder> --session` reads the same logs as sessions: machine seconds against the gaps between commands, the runs and failed runs of `design`, `design --route`, `drc` and `gates`, each reason of a failed run with its count, the time to the first GREEN, and the 5 longest gaps (`--break MINUTES`, default 60, splits sessions). `WORKCENTER_TIMINGS=off` turns it off; a log that cannot be written fails nothing | the checkout |
| Decision log | this repo | `tools/decisions.py`: every `workcenter design` run whose board is kept writes `<project>/build/decisions.json` (with `--out DIR`, `DIR/build/`): 1 entry for each decision, with its reason, its source and what was not taken. `workcenter decisions <project>` lists it. It judges nothing and sends nothing. | the checkout |
| Review | this repo | `workcenter review <project> [--fab NAME] [--strict] [--accept] [--propose]` (`tools/review.py`, `tools/reviewintake.py`): a KiCad project drawn by hand, with no design file, held to every gate. Writes `build/review/`: `proposal.json` (the facts the board does not state, for the engineer to correct), `review.md` and `review.json` (each finding with its rule, source and page, measured value, limit, part, net, layer, x and y in mm). `--accept` writes the corrected proposal into `ratings.json` and `board-rules.json` and runs no gate. Exit 0 with no error, 1 with an error, 2 with an engine missing. | the checkout |
| scene | this repo | `tools/scene.py`: assembly scenes a project's script builds, run by `workcenter pictures` | the checkout; KiCad's `pcbnew` and FFmpeg by `install.sh` |
| kistack | `641ade9` | `.claude/skills/kistack/SKILL.md` routes to `third_party/kistack/skills/`; `workcenter placement <check> <board> [args]` runs its placement checks | the checkout (vendored, `third_party/kistack/VENDORED.md`); shapely, numpy and pygerber by `install.sh` (PyPI) |
| Board inspection | this repo | `workcenter inspect <view> <board> ...`, the views `map`, `list`, `probe`, `net`, `islands`, `resistance`, `crossed`, `holes`, `isolation` (KiCad's `pcbnew` and Pillow under the venv); `python3 tools/stretch.py <design.py> --cut X --grow G` | `install.sh` (part of the checkout; Pillow from PyPI) |
| Corners, frequency plan and junctions | this repo | `sim/corners.json`, `sim/frequency-plan.json` and `sim/thermal.json`, read by `workcenter sim` (`tools/simcorners.py`, `tools/freqplan.py`, `tools/thermal.py`); `workcenter sim --bundle <dir>` for a deck that runs on any machine | the checkout; ngspice by `install.sh` |
| Next step | this repo | `workcenter next <project>` (`tools/guide.py`; `tools/chipguide.py` for a chip project) | the checkout |
| Chip projects | this repo | `workcenter chip init <dir> --top NAME`, `workcenter chip gates <project>` (`tools/chipflow.py`, `tools/chipfront.py`, `tools/chipback.py`, a process table in `pdks/`); all 10 gates run and tests hold each; the acceptance processor (760 cells, a 40 ns clock, the sky130A process) is GREEN with `--strict` | the checkout; the engines in `<root>/chip` (`sudo ./install.sh --chip`) |

On your own computer the install has no time limit: a slow line finishes, and apt gives up a stalled file by itself; to set one, pass it through sudo with env (`sudo env APT_DOWNLOAD_TIMEOUT=900 ./install.sh`). CI sets `APT_UPDATE_TIMEOUT=120 APT_DOWNLOAD_TIMEOUT=570`, so a stall ends with apt's own line before the job's limit. Run the script as a file, not through a pipe or `bash <(...)`.

The table is the toolchain of Linux (Ubuntu 24.04) and the image. macOS and Windows have installers
of their own, for 1 user each, proven on GitHub's runners (macos-latest, windows-latest) by the desktop
legs (`INSTALL.md`, `ee-agent-kit/CI.md` "Windows and macOS").
`install-macos.sh` installs Homebrew's Python 3.12 and ngspice, KiCad 10.0.8 from its pinned DMG into
`/Applications/KiCad`, Temurin 21, the FreeRouting 1.9.0 jar and the venv under
`~/Library/Application Support/via`, and a `workcenter` command in `~/.local/bin`. `install.ps1` installs
KiCad 10.0.8 and Python 3.12 by winget for the user, Temurin 21, ngspice 47 (`ngspice_con.exe`), the
jar and the venv under `%LOCALAPPDATA%\Via`, and puts `workcenter.cmd` on the user's PATH. Both check
every download by its SHA256 from `toolchain/desktop.json`. Off Linux, openEMS, the chip flow, renders
through Xvfb, and the tools that need pcbnew in the venv (`placement`, `inspect`, `copper`, the
assembly pictures, the legend's ink rule) do not run; ngspice is 47 there, 42 on Ubuntu 24.04.

## Skills

A skill is a Markdown procedure at `.claude/skills/<name>/SKILL.md`. A
host that loads skills offers each by name. Any other reader opens the
file: it needs nothing else.

| Skill | Use when |
|---|---|
| `attached-repos` | The session holds more than 1 repository. Run first. |
| `board-design` | A board is designed from a spec, as a Python design file built from the KiCad libraries. |
| `board-gates` | A board must pass ERC, DRC, simulation, and export. The fix loop. |
| `board-ci` | A board repository is to run the gates on every pull request: 1 workflow that calls Via's reusable `board-gates.yml`, 1 job per project folder, the gates table in the job's summary, a red check on a red gate. |
| `board-loop` | A board that passes its gates is to become compact, correct and good to look at: 1 prompt run again and again, with a reviewer who has not seen the earlier rounds. The project's `LOOP.md` holds the prompt, the checklist and the log. |
| `chip-design` | A chip is designed from a spec: `chip.json`, the RTL, the benches, the constraints, the list of changes the benches must catch. |
| `chip-gates` | A chip must pass the 10 chip gates to its GDSII layout. The fix loop, gate by gate. |
| `autoroute` | A board has unrouted nets and the router should route them (`--router auto` by default: FreeRouting, Tracewright where it leaves connections open or the board is dense). Headless for generated designs (`design --route`) and for hand-drawn boards (`autoroute --apply`). |
| `simulate` | A circuit must meet a measurable spec before layout; a part switches; a deck must run on another machine. Corners, the frequency plan, bundles. |
| `blog-post` | A human asks for a public write-up of recent work. |
| `procurement` | A human asks what a board costs, for its parts list, or to order its parts. |
| `ratings` | A schematic is to be held to its parts' ratings before layout: each part's facts from its datasheet, with the page of each pin's and each needed part's numbers, the voltages and currents the board cannot say, and `workcenter ratings` until every stress holds. |
| `blocks` | A design needs a buck regulator, a linear regulator, a USB-C sink port, an I2C bus's pull-ups or a microcontroller's crystal and decoupling: `blocks.buck`, `blocks.ldo`, `blocks.usbc`, `blocks.i2c` or `blocks.mcu`; or a cell's protector, a current sense, a load switch, an NTC, an input's fuse, a debug header, an I2C sensor or a display's connector (`blocks.protect`, `blocks.shunt`, `blocks.switch`, `blocks.ntc`, `blocks.guard`, `blocks.swd`, `blocks.sensor`, `blocks.display`); or 1 value by `tools/blockcalc.py` in the design file works out each value by its maker's note, takes each part from your stock, and writes its `ratings.json` entries, its `parts.csv` rows and its deck. |
| `charger-block` | A board charges 1 lithium cell from a 5 V input: the cell's limits from its datasheet, the charge current, the load and the ambient, and `blocks.charger` until the design writes; then `workcenter ratings`, whose `not judged` lines go into the version's README, and the gates. |
| `board-rules` | A routed board is to be held to a standard: each gap to the voltage between its nets and each track's width to its net's current, from `ratings.json`, with `board-rules.json` naming the pack; or to a fab's published limits. |
| `bringup` | `workcenter bringup <project>`: the checklist of a board's first power-on, from the netlist, `ratings.json`, the parts' facts, the board's pads and the decks' bounds. |
| `standards` | A board is near release and someone asks what its product must meet: `product.json` names the kind, and `workcenter standards` lists each requirement of the kind's free documents as held by a gate, held by a named test, or not held. |
| `feasible` | A new product, before any design work, or `workcenter next` names `feasibility.json`: `workcenter feasible` says FEASIBLE, or INFEASIBLE with what is required, what is available, the shortfall as a factor and ranked relaxations with their costs. |
| `references` | A rule cites a standard or a datasheet: get the copy it was written from with `workcenter references fetch`, judge a file a person downloaded with `workcenter references check`, and keep `workcenter references rules` passing. |
| `legend` | A board's labels must be legible and not overlap: each designator placed by the generator, every text held by the DRC gate to the fab's least size and the legend's rules. |
| `now` | Several agents work at once and a maintainer follows them on the project board: 1 work card per piece of work with `workcenter now`, its `**Status:**` line Todo, In progress or Done, in 1 GitHub issue's body rewritten at each landing, block and health gate, or on the `status` branch with `--write`. |
| `mcp` | A host that is not Claude Code is to run the gates: `workcenter mcp <project>` serves `doctor`, `gates`, `erc`, `drc`, `sim`, `export` and `autoroute` as MCP tools over stdio, each answering its command's lines and exit code. |
| `lead` | Roadmap work is to be done by helpers: a worktree and a brief per piece, a build, an attack and a fix, a second attack for a piece called not sound, and `ee-agent-kit/lead/landed.py` to see which pieces have finished. |
| `land` | Finished pieces are to go onto the work branch, and later onto the default branch: commits in a straight line, docs files applied, a push on `make check`, CI's `verdict` green on the pushed commit before anything builds on it, a merge that names its head (`ee-agent-kit/lead/gate-and-push.sh` where there is no CI), a merge commit only at the owner's word. |
| `layout-lock` | A person moved a part or drew copper in KiCad, or a review accepted a placement, and it must stay when the board is generated again; `design` prints a `lock:` line. |
| `user-round` | The roadmap is to be checked against the goal: 3 users of different sizes, 1 board spec, their logs checked and ranked into roadmap candidates, each with what the small user does after the change. |
| `highspeed` | A board carries a fast interface (USB 2.0, USB 3.x): `interfaces.json` names each pair, and `workcenter highspeed` until every width, gap, length, skew, via count and ground plane holds; then `workcenter drc --fab build/highspeed/highspeed.kicad_dru`. |
| `copper` | A routed board carries a stated current or a part's stated heat: each power net's drop and current density, in its copper and in each barrel, and the board's temperature, against the limits of `copper.json`, with a picture of each and `workcenter copper` until every limit holds. |
| `design-diff` | What changed on a board between 2 states of it: after a design file changed, before the commit, and on a pull request. |
| `fields` | A fast interface or an antenna on a routed board: a track's impedance, loss or crosstalk, held by `workcenter fields` to the limits `fields.json` states, each with its source. |
| `fabrication` | The files a fab and an assembler take, each read back against the board, a panel from `panel.json`, and `workcenter measure`: the plan of measurements for the built board, from the project's own sim bounds. |
| `kistack` | Placing parts, reviewing a schematic, a layout or the Gerbers, choosing a part's derating, a footprint or symbol, or a panel: it names the kistack skill for the step, and where this workcenter's rules win. |
| `verification` | A human asks for requirements, a review, an inspection, or proof that a design meets its parts' ratings: the verification package of P28, checked by `workcenter verify`. |
| `review` | A finished KiCad board with no design file is to be checked: the facts it does not state proposed, confirmed by the engineer and written, then every gate in 1 report. |

## Gates

| Gate | Command | Pass condition | Runs before |
|---|---|---|---|
| ERC | `workcenter erc <project>` | 0 errors in the ERC report, and 0 failures of the 8 checks of what nobody declares on the schematic: `floating-inputs`, `power-up-state`, `swapped-signals`, `bus-addresses`, `logic-levels`, `input-protection`, `battery-safety`, `power-sequence` | layout |
| DRC | `workcenter drc <project>` | 0 errors, 0 unconnected items, 0 parity errors, 0 legend failures, 0 hole failures (every hole's distance to copper on every layer, and each mounting hole held to its entry in `mounting.json`), 0 isolation and shell failures, 0 failures of the 7 mechanical checks, 0 failures of the 2 checks of the pins on the board (`decoupling`, `debug-access`), 0 failures of the check of the supplies on the board (`current-paths`); with the project's fab rules (`<name>.kicad_dru`) when its design names a fab | export |
| SIM | `workcenter sim <project>` | every `sim/*.cir` runs clean with no analysis aborted, every `*.expect.json` bound holds as written and at every corner of `sim/corners.json`, every overlap `sim/frequency-plan.json` shows is answered, every part `sim/thermal.json` names keeps its junction under its pack's derated limit at every run, every part of the board whose facts carry a thermal figure is named in `sim/thermal.json` (a warning; a failure with --strict), and every library model a deck includes is unchanged since its `sources.csv` row, and every I2C line with a pull-up and every regulator with a load stated in ratings.json has a deck that names it (a warning; a failure with --strict) | export |
| EXPORT | `workcenter export <project>` | gerbers, drill, BOM, schematic PDF, placement file (each part at its place and rotation), an assembly page per side that holds a part (DNP parts hidden; each designator of that side drawn, read from the page's text), IPC-2581 and, for a board with a mounting hole or a bare hole, a hole drawing produced, and the drill files (plated and unplated holes apart) and each from the placement file on read back against the board; with `panel.json`, a KiKit panel of rows x cols boards in a closed outline at least their size, and its Gerbers | hand-off to fabrication |
| ALL | `workcenter gates <project>` | the 4 gates above in order, none red, none skipped for a missing engine | a board is called done |

`workcenter design` also lists every control input that can float while the
MCU is in reset (a gate, a logic input, a switch or an I2C line that no output
drives and no resistor holds), as `pull:` lines; a design that sets
`check_pulls` fails on one, and `defined_nets` names the nets held elsewhere
with the reason (`PROCESSES.md` P16).

A design may say how each part simulates: `d.sim` binds a part to a `.subckt`
or a `.model` in a file with a map from every pin to a node, or gives it a
value of its own; `d.no_sim` leaves a part out with the reason;
`d.sim_directives` puts SPICE lines on the sheet. `workcenter design` then
writes KiCad's Sim fields on the symbols, and hidden on their footprints so
the DRC's parity check finds the same fields on both (M141), so the
schematic runs in KiCad's simulator and `kicad-cli sch export netlist --format spice` writes a netlist
ngspice reads. It prints each problem as a `sim:` line and exits 1 on any: a
map that leaves a pin or a node out (KiCad would bind it by position and say
nothing), a file or a name that is not there, a node the model does not have.
With `check_sim` every part needs a `sim` or a `no_sim`, a plain R, C or L
excepted. The project raises KiCad's `simulation_model_issue` to an error, so
the ERC gate reports a model KiCad cannot load. A design that says nothing
about simulation regenerates byte for byte as before (the `board-design`
skill).

Its verdict is its exit code. It writes every file even when it exits 1.
The causes of exit 1: a hand via its check refuses; a part in a keep-out or
with every pad outside the outline; a floating input with `check_pulls`; a
`sim:` problem; an unrouted connection the router counts; a route that left
every connection without copper; an unconnected item in KiCad's DRC of
the board the route wrote. On exit 1 its last line says `red`, names
each failure, and says the files are for inspection only: a CI regenerate
check fails on that exit code (M85). The generator refuses some design
files when it loads them: a namespace that is no UUID, `power_nets` that is
no dict or names a symbol the power library lacks, a footprint or a symbol
no library holds, a second part under a reference the design holds. That refusal is 1 `file:` line with the file's line number and
what to write. Its exit code is 1, and nothing is written. A first design
file starts from a copy of `templates/project/design.py`, a divider that
generates, routes and passes ERC and DRC as it stands. Each via it drops through a pour's island
after routing is printed as a `stitch:` line with the net, the island's layer,
the pads the island holds and the layer the via reaches, so a via that moved
between two runs can be traced to its pads.

The router of `workcenter design --route`, `workcenter check` and
`workcenter autoroute --apply` is `auto` when none is named: FreeRouting
1.9.0 first on a board that asks fewer than 60 connections, Tracewright
after it where KiCad counts a connection left open (the route with fewer
open connections stays), Tracewright first from 60 and FreeRouting only
where Tracewright fails, FreeRouting alone where Tracewright is not
installed or `--order` or `--seed` is given.
`--router freerouting`, `freerouting2` and `tracewright` each name 1
router. Every route prints 1 line that says which router ran and why
(`router: auto took FreeRouting 1.9.0 alone: Tracewright is not installed
(3 connections to make); `<installer> --tracewright` installs it`,
`router: FreeRouting 1.9.0, named by --router freerouting`), also for a
route that was skipped, refused or failed; the `--json` summary holds it as
`route.chosen`, the timing log as `router`.

A route that leaves the board it would write over worse is not kept: more
connections open (KiCad's count of each), or as many and more DRC errors,
the order `auto` chooses between 2 routes by. The board file is written
back as it was, the route's board is kept in `build/route/rejected/` with
its project file, the command exits 1, and `route: not kept: it left N
unconnected and E DRC error(s) where <board> held M and F` names both
counts (`route.worse` in `--json`); the `inspect:` line names the rejected
board. Only a board of the same design is compared. The first route of a
board has nothing to compare; a board whose parts differ from the one
before (a part added, left out, moved, turned, on the other side, or a pad
on another net: `kicadgen.board_parts`) is not compared, since the old
route does not apply to it; nor is a board made under other rules or
another frame: its `.kicad_pro`, `.kicad_dru` or `.kicad_sch` changed
since, or its outline, pours, rule areas or setup
(`kicadgen.board_frame`), since its counts are not under the design's
rules now. `route: not compared: ...` says why (`route.before` in `--json`
says what was compared). Without kicad-cli no board can be counted, so a
route of the same design is not judged: the board stays as it was, the
route's board goes to `build/route/rejected/`, `route: not compared:
kicad-cli is not installed, ...` says so, and the command exits 2, as an
absent engine does in the gates (`route.not_judged` in `--json`, M374).
A route that failed after a round wrote the board writes the board and
these project files back as they were. `autoroute --apply`
writes no route that took copper out of the board and left more open than
the board held (`not written: ...`); a route that only adds copper is never
worse.

After a route, `workcenter design --route` reads KiCad's DRC of the board
it wrote (the zone fill's report when the board has a pour, else 1 DRC run)
and prints `route: N unconnected; first <net>: <end> to <end>` and
`inspect: workcenter inspect net <board> <net>`, and exits 1; with none it
prints `route: 0 unconnected`. The `--json` summary's `route` holds
`unconnected`, `open` and `board`. The kicad-cli is the one doctor finds
(on `PATH`, then in KiCad's bundle on macOS or its install folder on
Windows, or the file `KICAD_CLI` names). Without kicad-cli the first route
of a board stands, its exit code is its own, and the line reads
`route: unconnected not counted: kicad-cli is not installed`.
Each net left open then gets 1 line, `open: <net> (<n> open, <ref.pad> to
<ref.pad>, <mm> mm): <cause>` (12 at most; `route.open_nets` in `--json`
lists each), with a likely cause the design can change: a class routed by
hand, a pad walled in by other nets' copper, no lane between the ends on any
layer, or a class too wide for a pad. A `repeat: input <hash>, session
<hash>` line hashes what the router was handed and what it wrote: FreeRouting
1.9.0's choices are named on its command line (`-mt 1` unless `--threads`,
`-us greedy`, `-is prioritized`) and its settings file is the route's own
(`build/route/freerouting-settings`), so 1 input routes to 1 board.
`Design.net_class(name, nets, width=, clearance=, via=, via_drill=,
route="router"|"hand")` states a class in 1 line; a hand class goes to
FreeRouting with `-inc` and is not routed by it.

`workcenter design --route --seed <board>` starts the router from a previous
routed board, usually the version the design was copied from: its router
tracks and vias go to FreeRouting held (pushed aside if need be, never
ripped up), so the paths that still fit stay and only the rest are routed;
seed copper that hangs from nothing goes in unfixed, for the router to reuse
or remove. The design's own hand copper, stitching
vias, nets the design lost, and copper that now meets another net's pad or
copper, a keepout or the board edge are left out first and counted on a
`seed:` line, with how many seed tracks the new route kept. The seed board is
only read.

`workcenter design --route` refuses a board whose hand copper FreeRouting
1.9.0 would wait on to its time limit, before the router starts and in under
1 s: a track or via on a net no pad carries, 2 vias of 1 net at 1 point, a
track end nearer the board edge than the board's own edge rule allows
(`min_copper_edge_clearance`: the design's `edge_clearance`, or what its
`rules` lay over it), and a track
joined at a corner of a closed loop of hand track. Each `route refused:` line
names the net, the item and the fix; nothing is written; exit 1. A net of 1
pad with hand copper goes to the router with its 1 pin. A router that reads
its board with another warning is stopped 5 s after it, with the router's
line and what to try. With no `--timeout`, the time limit is 120 s and 20 s
for each pad-to-pad connection, 900 s at most.

`workcenter design --route --order` routes in 4 stages, 1 FreeRouting run
each, each on the copper of the stages before it: the poured nets and every
net with hand copper, the nets of each part of 0.5 mm pitch or less, pairs
(names that end in `_P`/`_N`, `D+`/`D-` or `DP`/`DN`), then the rest. It is
not the default: on ring-mouse v0.4's power board it joined 32 of 34
connections where the plain route joined all 34.

Not a gate: `workcenter bench <design.py>... --out <dir>` routes each
design with each router it is given (`--router NAME=JAR`, the first the
default) and runs `workcenter drc` on each result. It records the time, the
share of connections joined, the DRC's errors, the 2 commands and the bytes
of their output in `<dir>/<board>/<router>/run.json`, and writes
`<dir>/bench.md`. Each run empties its own folder first. A route past
`--time-limit` (default 300 s) is stopped and not judged, exit 2. A router,
or `--order`, becomes a board's default only when the table shows it joins
as many connections with no more DRC errors in no more time.

`workcenter bench <design.py>... --out <dir> --contestants <file> [--repeat N]`
runs several routers on 1 DSN per board instead (`tools/dsnbench.py`). The
file is a JSON list; each entry names a router of Via (`{"name", "router":
"freerouting"}`) or a FreeRouting-style command line that reads `-de {dsn}`
and writes `-do {ses}` (`{"name", "command": [...]}`). Each contestant gets a
copy of the same DSN bytes; each session is read back with `merge_ses` into
a fresh load of the design, written with its pours filled and stitched, and
judged by KiCad's DRC. `<dir>/dsnbench.md` holds 1 row per run: time, peak
memory, unconnected items, DRC errors and their kinds, vias, track length,
the session's hash and whether it repeats run 1; then the best run of each
board. A run past `--time-limit` is asked to stop (SIGTERM), then killed;
a session it wrote by then is judged and its row says it was stopped. A
run not judged makes the exit code 2. No router is installed by it.

A board made for a particular fab checks that fab's published limits in the
DRC: `rules/` holds them as KiCad design rules (`sierra-circuits-web` for
Sierra Circuits' Web PCB: 4 mil trace and gap, 6 mil hole and ring, 13 mil
inner drill to copper, 5 mil legend; `jlcpcb-2layer`, `pcbway-standard`
and `oshpark-2layer` for those fabs' services). A design file's `fab = "<name>"`
writes the set into the project for good, and the router and the generator's
own via checks keep each layer's hole-to-copper rule (the 13 mil on the inner
layers, M79); `workcenter drc|gates --fab
<name> <project>` checks any project against one once, on a copy
(`rules/README.md` says what each set cannot check). A fab's limits only
add floors: its board-wide limits raise the board's own minimums, and only
its layer and condition rules go into the project's `.kicad_dru`, raised to
the board's own where those are stricter. A board-wide custom rule would
override every net class's clearance in KiCad's DRC.

A project that holds `board-rules.json` (`{"pack": "<name>"}`) beside its
board is held to that board rule pack too, after KiCad's own rules:
`rules/board/<name>.json` (`ecss-q-st-70-12c-rev1`), or a pack of the
project's own by its path from the project's folder. The voltage of each
net and the current on it come from `ratings.json`; without that file the
DRC is red with 1 line. Each gap is held to the voltage between its 2 nets
and each track's width to its net's current. Each net's vias are held to
its current against the wall `board-rules.json` states: `via_wall` from the
fab, or `hdi` for a board built as HDI (25 um); with neither, the vias are
not judged.
KiCad measures the pack's gaps on a copy in `build/board-rules/`, with 1
witness rule per net that shows KiCad read the rule file; the project's
files do not change. The DRC line ends `board rules <pack>: N fail, M not
judged`, and each failure names its document, clause, table and page. A
net whose name a KiCad rule cannot hold is not judged. With `--strict`, a
line not judged fails the gate. The `board-rules` skill is the procedure.

Every board's legend is judged with the DRC (`tools/legend.py`): a text under the fab's least height or stroke, one on another text, a pad's mask opening, a hole or the edge, a designator under a part or by the wrong part, more than 2 directions a side. KiCad's own legend checks are failures whatever their severity. The least height and stroke are the fab's, from its rule set in `rules/`; a board that names no fab is held to the least of them (0.8 mm high, 0.0762 mm stroke). The summary ends `legend (<fab>): N fail, M not judged`; with `--strict`, a line not judged fails the gate. The `legend` skill is the procedure.

Every board's holes are judged with the DRC too (`tools/holes.py`): each bare
hole, plated hole on no net and cutout, by the least distance from its wall to
copper of any net on every copper layer, the filled pours included, against
the fab's published hole to copper (`rules/holes.json`; the least of the 4 fabs
for a board that names none). A countersink is wall as wide as it is at each
layer. Any hole a screw passes, from 2.0 mm, a pad's on any net, a via, a cutout
or a slot open to the edge, needs an entry in `mounting.json` beside the board,
whatever its footprint is called: the fastener, the metal that bears on each
face, and the net it is bonded to or `none`; or that no fastener goes through
it, with why. No copper of another net may lie under that metal with the screw
pushed against the hole's wall, a washer slid on the screw and the drill as far
off as the fab allows; the solder mask is not counted as insulation. A hole with
no entry is not judged, a warning that fails with `--strict`; one whose
footprint says it is a mounting hole fails with no entry, and so does copper
that the least metal of the largest screw that passes it would stand on. The gate prints 1 line a hole, and the summary ends `holes
(<fab>): N measured, M fail, K not judged` on a board that has one;
`workcenter inspect holes <project>` prints the same without the gate. A design
places a mounting hole with `d.mounting_hole()`, which writes the entry and the
keep-outs, and says with `d.no_fastener()` which other holes take none;
`workcenter design` refuses a mounting hole placed with `d.add()`. The
`board-gates` skill, "Mounting holes", is the procedure.

Isolation is judged with the DRC as well (`tools/isolation.py`). A project
that must keep 2 groups of nets apart, or a group from the chassis, states it
under `barriers` in `mounting.json`, each distance with its document. The gate
measures the copper between them on every layer, through the laminate, round
the edge and through the holes, and fails a part that joins them and is not
named, and a group with no metal in it. A net of neither group that a part joins
to 1, and a `source` that names no document of `rules/references/index.json` or
of the project's `library/sources.csv`, is not judged. On every board it
fails copper of another net bare of solder mask under a metal shell; copper at
the board's edge is `edge-hole copper-edge`'s to fail, below. A README's
sentence of isolation names its barrier in `claims.json` (`workcenter claims`).
`workcenter inspect isolation <project>` prints the same without the gate. The
`board-gates` skill, "Isolation", is the procedure.

The generator holds the distances to a hole and to the edge without being
asked: where a project's own KiCad rules would let a pour, a track or a via
nearer a hole, a cutout or the edge, `workcenter design` writes a rule area
there, and both routers and the placer are handed it. `workcenter render --views isolation` draws what the
check measured, 1 sheet a copper layer, with short copper in red;
`gates --report` writes it as a table; EXPORT writes `fab/hole-drawing.pdf` and
fails when a hole is in the drill file of the other plating.

Every board is judged with the DRC for what its build asks, by 7 mechanical checks that read the board, the schematic and `parts.csv` and start no engine. `footprint-drawing` (`tools/landpattern.py`) holds each part's pads to its maker's package drawing. `polarity` (`tools/polarity.py`) holds each part that fits 2 ways round to a mark of pin 1, the + or the cathode, seen on the built board or on the assembly drawing, at the pad the symbol names. `part-clearance` (`tools/partclearance.py`) holds each body: off the board or over its edge, in another body, a lead into a body on the other side, a part in a plug's way, a plug against the board or the next plug, a height against the stated space. `access` (`tools/access.py`) holds each port, card slot, terminal block, button, light and display to where its user reaches it. `edge-hole` (`tools/edgeparts.py`) holds copper and parts to the fab's distance from the edge, a V-cut and a mouse bite (copper to a hole is the hole check's, above), and ceramic capacitors to the makers' distance from a break line and a screw hole. `solderability` (`tools/solderability.py`) holds thermal relief on plated pins (a thermal via in an exposed pad, or between its lands, is no pin), equal copper on a chip's 2 pads, the stencil's openings and no open via in a soldered pad (the solder mask's web is `copper mask`, of the copper-defects check). `assembly` (`tools/fiducials.py`) holds fiducial marks, free edges, the size and tooling holes to what the stated assembler publishes; EXPORT holds a panel to the same. Each limit names its document (`rules/footprint-drawing.json`, `rules/polarity-marks.json`, `rules/part-clearance.json`, `rules/edge-hole-parts.json`, `rules/solderability.json`, `rules/assembly/assemblers.json`); a rule with no document holds a property and no number. 1 fault has 1 line: a body over the edge is `part-clearance`'s, and the side a plug comes from is read 1 way for every check. A line starts with the check's word. A board that holds adds nothing to the DRC line; `gates.json` holds each check's counts under `footprint_drawing`, `polarity`, `part_clearance`, `access`, `edge_hole`, `solderability` and `assembly`. What the board does not show and the project does not state is `not judged`: a warning that counts in `GREEN with N warnings`, and a failure with `--strict`. What a project states goes into `mechanical.json` beside the board, 1 part for each check under its id (`tools/mechfile.py`; the `board-gates` skill, "The mechanical checks"). A new project from `workcenter new` states who assembles its board and reaches `gates --strict` GREEN with the 7 checks on.

ERC and DRC also run 4 checks of a board's power that need nothing declared (`tools/powerfile.py` names them): where power enters is protected against a reversed source, an over-current and a surge (`tools/powerentry.py`); the supplies come up in an order their parts allow and the charge at switch-on stays within what the source, a fuse and a load switch give (`tools/powerseq.py`); every cell has a hardware cut-off, an interrupter, a keyed or blocked way in and a charger inside its limits (`tools/battery.py`); every supply's copper, vias and contacts carry the current of the loads beyond them (`tools/currentpaths.py`). Each line starts with the check's id. A fault the files show fails the gate. A fact no file holds is `not judged`: 1 warning that GREEN counts, and a failure with `--strict`. The project states such a fact 1 time in `power.json` beside the board, 1 part for each check under its id; a `power.json` that is not read is 1 failure of each gate. The board-gates skill, "What nobody declares", gives each line's step and every key. The 3 checks of ERC read 1 netlist, `build/power/netlist.xml`.

Not a gate: `workcenter legend <project> [--fab NAME] [--place OUT] [--show] [--strict]` runs the same check from the board file, without KiCad. `--place OUT` writes a copy with every designator placed; the project is not changed. A design sets `place_designators = True` for `workcenter design` to place them on every write.

### What the gates check that nobody declares

ERC, DRC and EXPORT each run checks that need no declaration; `tools/workcenter` names them in `ERC_CHECKS` and `DRC_CHECKS`, and each module's `gate(project, out, strict, cli)` answers `{red, summary, failures, warnings}`. A fault read from the project's files fails a plain run. What a check could not read is a `not judged` line: 1 warning of the verdict in a plain run, a failure with `--strict`. A board a check has nothing to say about gets no text on its gate's line. The `board-gates` skill, "What the gates check that nobody declares", is the procedure.

| Gate | Check | It fails | Project file |
|---|---|---|---|
| ERC | `tools/firmwarepins.py`, `rules/firmware/` | A name of the firmware's pin map on a pin that carries another net, 2 names on 1 pin, a pin or a function the part lacks, a pin driven against another output, a wired net with no name. The summary adds `firmware pins: N names, M fail, K not judged`. The firmware is found in `firmware/`, `fw/` or `src/`. | `firmware-pins.json` |
| DRC | `tools/returnpaths.py`, `rules/returns/fast-nets.json` | A fast net, found by its pins (a clock, clocked data, a USB or serial pair, an oscillator's output, a switching node, a low-side gate) or named in `interfaces.json`, that crosses a gap in its ground plane, runs over a supply's pour or over no ground, or changes planes with no ground via within 5.08 mm (TI SPRAAR7J section 2.4, pages 6 and 8). `return path (N fast nets): N fail, M not judged`. | none |
| DRC | `tools/crystal_layout.py`, `rules/crystal-layout.json` | A crystal whose wires are over 10 mm (Renesas R01AN7202 section 6.1.1), with a signal across its wires or under it, no ground under it, a load that is not what it asks, or a start margin under its IC maker's. `crystal layout (N): N fail, M not judged`. | `crystals.json` |
| DRC | `tools/antennas.py`, `rules/antennas/parts.json` | Copper on any layer, a part, a hole or, where the maker says so, board material in the room the maker keeps clear round an antenna; a pin the maker wants at ground or open; a feed with no matching network or off its impedance; a plane under a coaxial connector's signal pad. `antennas (N): N fail, M not judged`. A radio part with no entry is not judged. | `antennas.json` |
| DRC | `tools/copperdefects.py`, `rules/copper-defects.json` | An acute junction of 2 tracks, a stub, a via on 1 layer, copper no pad is on, a pour that fills nothing, copper under the fab's least track, a mask web under the fab's least, and KiCad's own finding of one of these whatever its severity. `copper defects (<fab>): N fail, M not judged`. | none |
| EXPORT | `tools/bomcheck.py`, `rules/bom/` | A part number whose maker's rule gives another package, value, tolerance or voltage than the schematic; a number cut short; a part fitted, bought or placed in 1 file and not another; bare copper in the placement file; a wrong `Qty`; a part not fitted whose absence leaves an input or a supply pin with no source. EXPORT writes `build/fab/parts-list.csv` (Designator, Quantity, Comment, Footprint, Manufacturer, Manufacturer Part Number, Supplier, Supplier Part Number), fitted parts alone; `details.bom` of the gate's record is the check's 1-line count. | `bom.json` |

Every check that asks a part's number reads the project's parts files from 1 place (`ratings.parts_files`): those `bom.json` names under `parts`, else `parts.csv` beside the board, else the repository's `parts/version/<id>.csv` and `parts/catalog.csv`. An input newer than the gates' report includes `parts.csv`, `bom.json` and the firmware's sources.

ERC and DRC also run 7 checks of the pins that need nothing declared (`tools/pinsfile.py` names them). On the schematic: every input is held at a level while its driver is off, in reset, unplugged or not fitted (`tools/floating_inputs.py`); each reset, boot-mode, strapping and enable pin stands at the level its part's document asks before any program runs (`tools/powerup.py`); each signal goes to the pin of its function, a UART crossed and every other bus like to like, with 1 pull-up on each I2C line (`tools/signals.py`); no 2 parts answer at 1 I2C address or 1 chip select, and no 2 outputs or regulators drive 1 net (`tools/busaddr.py`); each output's high and low are read by the input it drives, by the 2 datasheets (`tools/logiclevels.py`). On the board: every supply pin has its capacitor, close along the copper (`tools/decoupling.py`); every programmable part has a whole way in and every supply net a place to probe (`tools/debugaccess.py`). Each line starts with its check's id, names the part, the pin and the net, cites its document with the page, and ends with the step. What no file of the project holds is a line `<id>: not judged: ...`: a warning the verdict counts, and a failure with `--strict`. A project states such a fact 1 time in `pins.json` beside its schematic, under the check's id; CONFIGURATION.md lists the keys. A board that was GREEN can be RED, or RED with `--strict`, until each such line is answered. The `board-gates` skill, "What nobody declares", is the procedure.

`board-rules.json` also takes `layout`, a list of layout packs, with or
without `pack` (`rules/board/README.md`, "Layout packs"):
`ti-slva680a-esd` (TI SLVA680A: a TVS at each line of a connector that
leaves the device) and `ti-szza009-emi` (TI SZZA009: power and ground
traces at most 3:1 on a 2-layer board). The project states what the board
file cannot: `connectors`, `inside`, `protectors`, `ground`, `power`.

`board-rules.json` also takes `creepage`, 1 creepage pack and its conditions
(`rules/board/README.md`, "Creepage packs"): `mil-hdbk-454c-g69`
(MIL-HDBK-454C table 69-I: clearance and creepage) or
`ti-slup419-creepage` (TI SLUP419: creepage by pollution degree and
material group, and the least width of a slot). The DRC gate holds each
pair of nets with a voltage between them on F.Cu and on B.Cu, between
bare copper. A slot between 2 nets lengthens the way. A plated hole or
via with no net joins the 2 faces. Between the 2 faces, through the
laminate and on inner layers the check prints `not judged`, and so does
a pack with no clearance table.

Not a gate, but part of every hand-off: `workcenter render <project>` writes
the schematic, board top and bottom, and 3D images into `build/render/`, and
every layer that has something on it into `build/render/layers/` (one PNG per
layer with the outline, bottom layers seen from below) with an overview sheet,
`build/render/layers.png`. `--views spin` adds `build/render/board-spin.gif`,
the 3D board turning once round (`--spin-frames`, `--spin-tilt`, `--spin-zoom`,
`--spin-pivot`;
a minute or two of frames). `--views` takes any of schematic, 2d, 3d, layers,
isolation, spin, or all. The 3D views and the GIF are drawn in the board stackup's
colours (its masks, silkscreens and finish). Its summary names every part the 3D views draw without a body
(a footprint naming a model that is not on disk); `--strict` fails on one.
A finished board version shows its layer sheets and a turning
GIF of every board and its assembly in its README (`PROCESSES.md` P23), and
a wired schematic someone has read (`sch_wires`, P24).

Not a gate either: `workcenter procure <project> --parts parts.csv` prices the
schematic's BOM from a parts file (supplier, supplier number, price breaks,
stock, date and URL per part, items off the board too) and writes
`build/procure/bom.csv`, `parts.csv` and `parts.md`: the orderable list with
the cheapest order per line and totals per supplier for each `--boards`
count. It fails on a line with no part or no price; `--strict` also on a
line short of stock or a price older than 90 days (`PROCESSES.md` P25).

Not a gate: `workcenter stock <project>` reads the stock of every line of
the parts list before the board is routed. It takes the lines from the
schematic and each line's part number from the parts file. It needs no
key. An official API is asked first where its key is set in the
environment: Digi-Key, Mouser, LCSC, Nexar. Then 4 sources that take none:
`pcbparts` (pcbparts.dev's daily list of JLCPCB's parts library, which
finds each part's C-number), `jlcparts` (the jlcparts index, the finder
when pcbparts.dev gave no C-number), `jlcpcb` (JLCPCB's own count, read
for every line with a C-number on a board of 100 lines or fewer, and for
the thin lines above that) and `pcbparts-mouser`
(`ee-agent-kit/docs/CONFIGURATION.md`). Each line names its class at
JLCPCB (basic, preferred, extended) and both counts JLCPCB shows, and an
Extended part is 1 warning. The run says first what it asks and
that the maker part numbers go to pcbparts.dev. JLCPCB is the assembler
unless `--assembler none`, and its stock is its own parts library's, never
LCSC's shop stock. A run ends with a work list of the lines no source
judged; `--seen <MPN> --at <site> --has <count> --url <URL> --by
agent|person` hands back what a page showed. The search is live at every run. It prints each line and writes
`stock.json` in the project: for each line and source the answer as read
(stock, price breaks, least order, lead time, lifecycle, the supplier's
number and page, the time), each alternate's approval, and the verdict for
each line. The record is the user's own, kept on their machine, and each
source is named as the source of its numbers. `--boards N`
sets the quantity. `--all` asks every source. `--fresh` reads no answer
from the machine's cache.

A line is short when a source answered and none has the quantity, or when
the only source that has it calls the part obsolete, at its end of life or
not for new designs. A line is not judged, never a pass, when every source
failed. Mouser's `Availability` text counts as stock only when it says
`In Stock`; `2500 On Order` is 0. A least order above the need, a line with
no approved alternate, a part that 1 source calls obsolete while another has
the quantity, and a line that passes by an alternate (its land pattern is a
person's check) are warnings; `--strict` fails on them.

`workcenter stock <project> --judge` and `workcenter gates` read the record
and ask nobody. They judge the recorded numbers again; `--judge --boards N`
judges them for another count of boards. Nothing is judged when the
record is older than `--max-age` days (7 by default,
`WORKCENTER_STOCK_MAX_AGE` for `gates`), or when the schematic or a parts
file changed after it. A record that said `STOCK HELD` and is only too old
is 1 warning for `gates` and never RED. A record that was not held stays
`RED (stock not held)` for `gates --strict` at any age, and `next` still
names its short line. The last line is
`STOCK HELD`, `STOCK HELD, N NOT JUDGED`, `STOCK NOT HELD (N short)` or
`NOTHING JUDGED (<why>)`. The exit code is 1 on a short line and on nothing
judged, and with `--strict` on a line not judged. For a project with a
`stock.json`, `gates` prints `STOCK held: ...` or `STOCK not held: <why>
(workcenter stock <project>)` above the ratings line. A parts row may name
second sources in an `Alternates` column. An alternate counts only when the
ratings facts approve it: kind, pins and value as the primary's, a tolerance
no wider, the same dielectric, and `ratings` holding with it (the
`procurement` skill, "Stock before routing"). A record names a rule pack of
Via by its name (`pack:<name>`), so it judges the same in another checkout.
It writes `netlist.xml`, `report.md` and `report.json` into `build/stock/`.
Its line of the timing log names no count, price or status word of a
source; `stock.json` and the 2 reports hold them. A key with a line break,
a space at an end or a control character is `no key`, named by its
variable; no output and no file holds a key's value.

Not a gate: `workcenter placement <check> <board> [args]` runs one of
kistack's layout-placement checks on the board file (`pin_sides`,
`placement_audit`, `route_check`, `local_search`, `group_search`) with KiCad's
Python module reading the board, where kistack itself needs a KiCad server.
Run `placement_audit` and `route_check` on each IC whose parts moved, before
routing (the `kistack` skill). `move` is refused: a generated board changes in
its design file.

Not a gate: `workcenter inspect <view> <board>` reads a routed board with
KiCad's own geometry, for a change made on it (`PROCESSES.md` P29). `map
--box X0 X1 Y0 Y1` draws one PNG per copper layer of the window into
`build/inspect/` (or `--out`): courtyards, pads with their names and nets,
tracks with their nets, vias, keep-outs, pours, a 1 mm grid, back and inner
layers as seen from the top. `list --box` prints what lies in the window,
or `--json`. `probe` places a via (`--via X,Y --net N`), a track (`--track
"X,Y X,Y" --layer L --net N`) or a part (`--part REF --at X,Y`) and lists
every conflict the DRC would report: copper clearance by net class, hole to
copper with the project's `.kicad_dru` (Sierra's 13 mil on inner layers),
hole to hole, the board edge, courtyard overlaps, and each keep-out by name;
exit 1 on a conflict. `net N` prints the net's connected groups and the
pads each holds; `islands [--net GND]` the pour's pieces per layer, what
each holds, and each island no via reaches; both exit 1 on a group cut off.
`resistance N --from R.P --to R.P` gives the copper path's resistance: each
track from its layer's thickness in the board's stackup, each via barrel
from its drill and plating, copper at 20 °C (`--temp`). `crossed <old
board> --box ... --new <board>` names the nets whose copper crossed the
window and which of them the new board no longer connects (exit 1).

`python3 tools/stretch.py design.py --cut X --grow G` grows a design at a
cut: every board x-coordinate east of X in the file's code moves G mm east.
It lists what it moved and every number it left that a person should check.

`d.keepout(polygon, layers, name, parts=True)` keeps footprints out of an
area: the board's mechanical neighbours (a strip standing on it, a spacer,
a body above it) go in the design. KiCad gets a rule area with footprints
disallowed, and `workcenter design` lists each part whose courtyard enters
one as a `part:` line and exits 1. `copper=False` lets tracks and vias
through the area.

Not a gate: `workcenter sources <project> --parts parts.csv` checks every
part on the schematic against the nearest `library/sources.csv` at or above
the project: a datasheet row for each part, a spice row (a model file, or a
note why there is none) for each U, Q and D, each kept file present and
unchanged since its SHA256 was recorded, printing the revision its row
records, each model defining its `.SUBCKT` and loading in ngspice with its
sub-models, and a model older than its datasheet named. `--fetch` reads each
row's URL once more, under Via's own name, and says which files
differ from the library's (a refusal is recorded, never retried). It writes
`build/sources/sources.md` and `sources.json` and never writes the library
(`PROCESSES.md` P27).

The SIM gate runs a deck that includes a listed vendor model from
`build/sim/run/<deck>/`: the includes made absolute, the model translated
into a copy where its row's `Ngspice` column lists fixes (`res-model` folds a
PSpice RES model into its resistors, `tolerance` drops LOT and DEV), and a
`.spiceinit` setting the row's mode (`ps`, `lt`). The library's file stays as
the vendor published it. An expect bound with `"warn"` holds a model to its
own datasheet rather than the design to its spec: outside it, the deck is
named in the warnings, and only `--strict` fails.

A deck is run by hand only through `workcenter sim <project> --deck NAME`:
one deck, the gate's way, with every value it printed beside its bound.
`--keep` runs it from `build/sim/run/<deck>/` (a deck the gate runs in
place is copied there too, with the deck folder's own `.spiceinit`), leaves
the folder, and prints the one command that reruns it:
`env -C <run folder> ngspice -b <deck>.cir`. A bare `ngspice -b` in `sim/`
reads a vendor model untranslated and in ngspice's own mode (M94).

The SIM gate runs every deck at its corners (`tools/simcorners.py`, the
`simulate` skill's "Corners"). `sim/corners.json` names the temperature
range, each part's tolerance and a count of Monte Carlo runs, each range
with its source. The gate runs a deck once for each temperature. It runs
each part alone at both ends of its tolerance and half-way to each, and
follows a measure that peaks between the ends toward its peak. It runs
every combination of the ends when that is 64 runs or fewer; above that
it runs 1 worst case for each bound and warns that 2 parts off together
can hide a miss. It runs once for each Monte Carlo draw. Each run has its
own folder under `build/sim/corners/<deck>/`. A tolerance moves R, C and L
elements, the DC value of a V or I source, and a `.param`; 2 parts written
from 1 parameter move apart. A bound holds when it holds at
every corner; a failure names the worst corner and how many more miss:
`divider:vout=2.625 at R1 -5 %, R2 +5 % (and 9 more corners) not in [2.45,
2.55]`, from `tests/boards/fail-sim-corner`. A bound with `"warn"` or `"at": "nominal"` is judged as
written only; the second needs a `source` that says why. A project with
decks and no `sim/corners.json` gets a warning, as does a deck whose
measures do not move with temperature (not one that `sim/thermal.json`
names: its corners' temperature is the ambient its junctions are judged
at) and a part named like a board
reference that no tolerance covers. `--nominal` leaves the corners out and
says so.

The SIM gate judges the project's frequency plan (`tools/freqplan.py`, the
`simulate` skill's "The frequency plan"). `sim/frequency-plan.json` names
every periodic source with its frequency and every resonance an `.ac`
deck measured. The gate fails on a source whose harmonic lies in a
resonance's band, and on 2 sources that can run at 1 frequency, unless the
plan answers the overlap with a bounded measure of a deck that drives it.
It fails on a periodic stimulus in a deck that the plan does not name. A
project whose decks drive periodic sources and that has no plan gets a
warning. A deck that answers an overlap is also run with L stepped
against C between their ends: a resonance meets its source there, where no
end shows it. A resonance read from a deck that runs no corner fails the
plan, as does a measure of the plan that some corner does not print. A
source whose frequency the deck gives as no number is named in a warning.

The SIM gate asks for the decks a schematic implies (`tools/simneeds.py`, the
`simulate` skill, "Decks a board asks for"). It exports the netlist of a
schematic whose sheets name SDA, SCL or a regulator library, and prints 1
`not judged:` line for each I2C line with a resistor to a rail, and each
part of `Regulator_Linear` or `Regulator_Switching` on a board whose
`ratings.json` states a load, that no deck answers with a
`* deck: i2c-rise <nets>` or `* deck: load-step <ref>` line. The line is a
warning, and a failure with `--strict`. A deck that says it answers is held
to the schematic: an I2C deck runs each pull-up by its reference at the
schematic's value, or one of the same value; a load-step deck runs the
regulator. `templates/project/sim/` holds both decks; the gate fails a deck
that still holds a `* fill:` line and refuses a bound whose source starts
with `fill:`.

The SIM gate runs each deck capacitor and inductor named like a board
reference on its maker's data (`tools/partdata.py`, the `simulate`
skill). It does so when the project's `library/facts/` holds a curve for
the part's number (`kept`, `kept_celsius`) in an entry that names that
number (`mpn` or `mpns`), and `library/sources.csv` has the row of the
maker's file with the SHA256 the facts name. A capacitor takes its value
at its working voltage and at the run's temperature, the 2 curves
multiplied, or at its bias on the maker's curve at that bias
(`kept_celsius_at`); an inductor takes its value at its current. The gate needs
the schematic and `parts.csv` to know each part's number. A part whose
data the gate cannot apply fails the deck with the reason: no row, an
entry that names the part by a pattern or a symbol, a place inside a
`.subckt` or in a file the deck includes, at any depth, an inductor's `ic=` under
`uic`, a capacitor's `ic=` under `uic` with `m=` or `tc1=` on its line,
or a value that is no number. A capacitor's `ic=` under `uic` runs on
its data through a 1 F capacitor; without `uic` it is taken off. A K
element that couples an inductor leaves it ideal with a `not judged`
warning. A bound that fails on the data
names the parts that miss it alone, and the value with every part ideal:
`tests/boards/fail-sim-bias` gives 6.851 mV of ripple on its 5 mV bound,
3.04 mV with ideal parts, and names C2. A row that keeps no file leaves
the SHA256 not judged, with a warning. A deck that holds a C or L under a
name that is no board reference, while board parts hold data, gets a
warning. So do decks with no C or L while parts hold data, a project with no
schematic, and a machine with no kicad-cli. `esr` and `esl` go in series
with the capacitor. A bundle carries the rewritten deck.

The SIM gate holds the junction of each part `sim/thermal.json` names
(`tools/thermal.py`, the `simulate` skill). At every run it judges, the
deck as written and each corner, TJ = TA + RthetaJA x P, with the run's
temperature as TA and the power the named deck measure prints (TI SPRA953D,
section 1.1, equation 1). Where the file states the part's case, board or
package top's temperature at a run's ambient (`from`, measured or
computed; a project copies `workcenter copper`'s number in with its
source), TJ there is that temperature + theta_jc, theta_jb, psi_jt or
psi_jb x P (SPRA953D, equations 4, 8 and 9), and the line names the
temperature's source. Only theta_ja on the 2s2p board bounds a stated
temperature, and SPRA953D calls that board a best case, not a bound
(section 1.2, page 3): a stated temperature at or under its run's ambient,
or one nothing bounds, holds no part. A case on a heat sink is stated with
the sink's Rtheta(CS) and Rtheta(SA); at every run the greater of equation
4 from the case and equation 5 from the ambient judges (section 2.2,
page 7). The figures, the JEDEC board each was measured on (`1s0p` or
`2s2p`) and the greatest junction temperature come from the part's facts
(`thermal`), and the derated limit from the pack's `junction.temperature`
rules. A part past its limit fails on 1 line with the part, the ambient,
the junction, the sum, the board of the figure, the limit and the worst
run. Every printed junction names the JEDEC board of its figure, and a
part held on theta_ja on the 2s2p board says it is held with no margin. A
theta_ja whose board the facts do not name is taken 2 times (SPRA953D,
section 1.2, figure 1-1, page 3: the 1s figure is as much as 2 times the
2s2p one), and the record names the board `unnamed` with its `margin`; any
other figure whose board the facts do not name holds no part. A part with no
figure the gate can use, or no facts, is not judged: a warning, a failure
with `--strict`. So is a part whose deck's corners were not all run (a
`skip`, `temperature: false`, a deck block that leaves out a temperature of
the file, `--nominal`), and a run whose temperature is not known; such a
part is never held. A deck block that leaves out a temperature of the file
is itself a warning. SIM asks for every part of the board whose facts
carry a thermal figure. It reads the schematic's parts with kicad-cli and
each part's number from `parts.csv` beside the schematic only. A part
`sim/thermal.json` does not name is not judged (a warning, a failure with
`--strict`); so is a part with no number whose pins fit an entry with a
figure, which a number in `parts.csv` clears. A row must name the board
part's own number: one that names another fails. A row under a reference
the board does not fit is named and not judged. With no schematic, the
gate asks for the facts entries with a figure whose part number a deck
names. With decks and no `sim/thermal.json`, SIM prints that no junction
is judged; that line is no warning, and the board's line follows it.
`workcenter gates` prints
each part's thermal line, and its `--report` writes them under the deck
table.

The gate reads what it is given strictly. An expect file with a key it does
not know, a bound with neither `min` nor `max`, a bound that is no finite
number, or text that is not JSON fails the gate with the line that is
wrong. An analysis ngspice gave up on fails its deck even when a later
analysis completes. A complex value is no measure. A name printed 2 times
with 2 values is judged on each. A value ngspice reads as another number
than it looks (`4k7` is 4 k) fails its deck, and so does an `altermod`
line with more than 1 parameter: ngspice 42 applies the first and drops
the rest. The user's own `~/.spiceinit`
does not reach a deck or a corner. A node that floats (`singular matrix`)
is a warning.

`workcenter sim <project> --bundle <dir>` writes each deck as a folder
that plain ngspice runs on any machine: `run.sp` (the file to run),
the deck with its includes pointing into `models/`, every included file
there (translated where its row says), the other files of the deck's
folder, `expect.json`, `measures.json` and a README. The command runs each
folder from a copy in another place and fails when a measure differs from
the gate's. It replaces an earlier bundle and refuses a folder of that
name that holds no `run.sp`. Send the folder, not the deck, to a person
who runs it elsewhere: the deck alone stops with an error or prints
another number (M105).

Not a gate: `workcenter fields <project> [--strict] [--model] [--spec
FILE] [--out DIR]` reads `<project>/fields.json` and the `.kicad_pcb`. For
each group of nets it builds a model from the board file with no
hand-written mesh: the copper, the reference pour under each track, the
dielectrics, a 50 ohm port at each end. It runs openEMS as its own
program and holds impedance, return loss, insertion loss, NEXT and FEXT,
a pair's differential impedance, return loss and insertion loss, and an
antenna's resonance to the limits, each with its source; a limit marked
`unstated` and a measure no limit names are printed not judged. It writes
`build/fields/<group>/model.json`, the solver's input under
`build/fields/<group>/openems/`, and `build/fields/report.md` and
`report.json`. It refuses a track with no reference pour under it, a pour
of another net between a track and its plane, a via through a plane, an
open end as a port and a port on another net's pad. The impedance is
judged only on a net of 2 ports, 1 width, 1 layer and no branch. Copper
is a sheet by default; `settings` makes it `thick` (its stack-up
thickness) or `lossy` (its conductor loss), not both. A dielectric's loss
tangent is held over the band by Debye terms. The command ends a run once
its ports have settled, not by openEMS's clock. Exit 0 when every
limit holds, 1 on a failure, a solver fault or a file it does not take, 2
when openEMS is absent, there is no `fields.json`, or no limit was held.
The `fields` skill is the procedure.

Not a gate: `workcenter measure <project>` runs SIM and writes
`build/measure/plan.md` and `plan.json`. For each bound of each deck it
names the pad of the net the deck's node names (a test point first, then a
connector pin), the reference pad, the instrument, the span the reading
must fall in, the predicted value as written and over the corners, and the
`alter` lines in force. `v(a) - v(b)` is probed at a against b. A bound it
cannot place to a pad is listed as NOT PLANNED with the reason, and the run
exits 1. Ordering, assembling and measuring the board are the owner's acts;
the plan's Reading column is theirs to fill. The `fabrication` skill is the
procedure.

Not a gate: `workcenter measured <project>` holds a built board's bench readings to SIM.
`--template` writes `measurements.csv` for a person to fill. The command runs SIM, compares each reading
with the corners' envelope and the bound, and writes `measured.json` beside it and
`build/measure/measured.md`. It fills in no reading: with none, it says nothing was measured and exits 2.
The `fabrication` skill is the procedure; `tools/measured.py`'s docstring is the record's format.

After EXPORT, `workcenter gates` asks of a project with a `ratings.json` that every rail has a pad a probe
can reach (`tools/bringup.py`). A rail with none is 1 more record, `bringup`: a warning, and RED with
`--strict`. A project whose rails can all be measured gets no line. `workcenter bringup <project>` writes
the first power-on checklist, `build/bringup/checklist.md` and `checklist.json`; the `bringup` skill is the
procedure.

Not a gate: `workcenter diff <project> [--against STATE] [--decisions FILE] [--exit-code]` says what changed
on the board since the last commit, or from another commit, a build folder or a board file: parts added,
removed, moved, turned or with another value or footprint, each net's tracks with length and width before
and after, vias, zones and renamed nets. It reads the board files without KiCad and writes `diff.json`,
`diff.md` and the picture into `build/diff/`.

Not a gate: `workcenter lock <project> [REF...] [--net NET] [--note TEXT] [--board FILE] [--list]` keeps the
places of parts, and nets' copper, from the board file in `design.lock.json` beside `design.py`. With no name
it takes every part and the tracks and vias locked in KiCad. It loads the design with the new locks and runs
KiCad's DRC on the board the design would write; exit 1 with the rule and nothing written for a place that
breaks one, exit 2 and nothing written with no kicad-cli. `workcenter design` holds every lock. A lock whose
part is gone, whose footprint changed or that breaks a rule stops it: 1 `lock:` line each, exit 1, nothing
written. `workcenter unlock <project> [REF...] [--net NET] [--all]` gives locks up. Commit the lock file.

Not a gate: `workcenter new <dir>` starts a board project
(`tools/newboard.py`). It writes `design.py` from
`templates/project/design.py` under the folder's name with a namespace of
its own, `.gitignore`, `.gitattributes` (`* -text`, so Git converts no
line end of the project), a `README.md` whose first section says that the
board is a design that has not been built, `claims.json` with no entry yet
(`workcenter claims`), `parts.csv` with the header `procure` reads, and
`library/sources.csv` with the header `fetch --row` appends to; a
`library/sources.csv` above, found as `fetch --row` finds it (it stops
at the project's own `.git`), serves instead. A file that is there is
kept. A folder that holds `design.py`, `chip.json` or a KiCad project
file is refused in 1 line, and so are an empty name and a path that
cannot be written; every path is judged before the first write, so
nothing is written. It runs no engine. `workcenter next` names it on a
folder with no design. `--empty` makes the folder alone; `--deck
<template>` copies `templates/project/sim/<template>.cir` and its
`.expect.json` into the project's `sim/` under a free name (`--as`
names it): the 2 steps `next` names, so no step needs `mkdir -p` or `cp`.

Not a gate: `workcenter check <design.py or project>` is the quick loop
between 2 gate runs (`tools/quickloop.py`). It runs `design --route` on
the design file, which places the parts of a design that uses
`tools/placer.py`, then ERC, DRC with the legend, and SIM as written,
with no corner, one after the other. It prints 1 line per stage:
`generate`, `place`, `route`, `erc`, `drc`, `legend`, `sim`, each `PASS`,
`FAIL`, `SKIPPED-unchanged` or `SKIPPED` with its seconds. A failed stage
prints its first 5 problems: a DRC error with its rule, its place and the
items KiCad names (a track's net, a pad's part), an open net with its
ends and a likely cause, a refused route with each `route refused:` line
of `design --route`. The route's time limit is the one `design --route`
takes with no `--timeout`, by the board's size. A stage is `SKIPPED-unchanged` when its last run
passed and every file the record knows it reads has the same bytes:
`build/check/state.json` holds a hash for each stage. The design step's
is of the design file, the folder's other files, the modules the design
imported from outside its folder (a shared module beside the boards, in
Via's own checkout too) and every file the step opened elsewhere, by
Python's own account of each open: a facts file of the library a folder
above, a model, a KiCad library. It is taken before the step starts; a
file of it that changed while the step ran (a design file saved during
the route) leaves the step without a record, the run says which file,
and the next check runs the step again. ERC's hash is of the schematic;
DRC's of the board, the schematic, the rule files and a rule pack the
project names by a path; SIM's of `sim/`, the schematic, the parts file,
the library and its facts, and each file a deck's text names outside
`sim/`, each with Via's own tools and rules. A deck that draws random
numbers, or whose files cannot all be named (`verify`'s rule below),
runs at every check. A stage that failed, or was skipped for an absent
engine, runs again. `--force` runs every stage, for what the record
cannot see: a file new in a folder the design lists and did not open. A route whose router input is the same
as an earlier one reads that session from `build/route/sessions/` and
does not start FreeRouting 1.9.0, which routes 1 input to 1 session.
`--router` names the router as `design --route` takes it (`auto` by
default, `freerouting`, `freerouting2`, `tracewright`), and a route that
leaves the board worse than it was is not kept, as there; the router's name and version are in
the design step's hash, and a board router's routed board is kept and
read again the same way (`build/route/sessions/<router>/`), unless the
run ended at its time budget. A `router rule:` line of the board
router's own copper fails the route stage. Its
reports are in `build/check/` (`erc.json`, `drc.json`, `sim/`); it never
writes `build/gates.json`, so `next` and `gates` see no verdict of it.
Its last line names the count of failed stages and says `Not a gate`:
only `workcenter gates` gives a verdict, and the corners, the frequency
plan and EXPORT are the gates' alone. Exit 0 when no stage failed, 1 when
one did, 2 when an engine is absent. A project with no design file is
judged as it stands.

Not a gate: `workcenter finish <project>` runs what a finished version
needs, on a board whose gates pass (`tools/quickloop.py`). The project is
a project's folder or a version folder with its boards. It starts each
command as a process of its own: first `gates <board> --report
docs/gates.md`, 1 board after the other; then `costs <repo>` (`procure`
for a project with a `parts.csv` of its own); then `pictures`; then
`sources` and `verify --strict` for each board; then `docs`, which reads
what the others wrote. Each step but `docs` starts kicad-cli on a board's
project, so the steps of 1 board run one after the other; `sources` and
`verify` of 2 boards of a version run at once. Nothing runs after gates
that are not GREEN. A
step the project is not set up for is named `not set up` with the file
that is absent (`pictures.json`, `parts/catalog.csv`,
`library/sources.csv`, `verification/`), and fails nothing: `finish`
writes no `pictures.json`. It prints 1 table (step, status, seconds, what
the command said) with EXPORT's line from the gates' report, then what is
left for a person: each failed step with its log and its command, each
step to set up, the look at the pictures (`PROCESSES.md` P23), the order,
and the close-out. Each command's output is in
`build/finish/<step>.log`, and the table in `build/finish.json`. `--jobs`
names how many boards' steps run at once (default 4). Exit 0 when every step
passed, 1 when one failed or the gates are not GREEN, 2 when a step was
skipped for an absent engine.

Not a gate: `workcenter next <project>` names the one next step
(`tools/guide.py`): what to do, the command, why, what to read, and when
the step is done. It reads `build/gates.json`, `build/verify.json` and
`build/ratings/report.json`, asks for a new run when an input is newer
than a report, and answers the first failure or warning with the fix for
its kind; a design file that `workcenter design` refuses is answered with
its first problem. A project with a `ratings.json` is held to its parts'
ratings in 2 places: a stress that fails, or a file `ratings` does not
take, comes before the gates, since a part that changes takes its routes
with it; what is left not judged comes after them, and the project is not
done until its ratings are held, as `gates` says it. A board generated without
`--route` is told to route before the gates: the answer counts the pads
on nets with no track, via or pour, and their connections as
`design --route` counts them
(`9 pads on 3 nets have no track, via or pour, 6 unconnected`); the step
is done when the route prints `route: 0 unconnected`. It exits 0 when nothing is left and 1
when a step is named; exit 1 is no error, it means do the step. A finished
project gets no `RUN`
line. It writes nothing. For a chip project (`tools/chipguide.py`) the
order is `chip.json`, the engines and the process kit, the RTL, a bench,
a file that is still the example `chip init` wrote, the chip gates'
report, its first failure, its first warning, and a `README.md` that
still says `fill:`.

Not a gate: `workcenter fetch <url> --to <library>/<maker>/<file>` fetches
one datasheet, model or body once under Via's own name (a
refusal is reported, never retried), keeps it, and prints its
`sources.csv` row: the URL, the file, its SHA256, today as `Checked`, a
model's `.SUBCKT`, and lines of the file that may carry its revision.
`Revision` and `Dated` are left for the reader to fill from the file.
A body that is empty, cut short, served as `text/html`, starting as an
HTML page, or a `.pdf` that does not start `%PDF` is refused in 1 line
and nothing is written. A maker's web page that is itself the source (a
Samsung weblib page, whose graph data holds a capacitor's DC bias and
temperature curves) is kept with `--kind page` under a `.html` or `.htm`
name: its bytes as fetched, its SHA256 in the row. A page goes under no
other name and a `.html` name holds nothing but a page, so an HTML body
under a `.pdf`, `.lib` or `.step` name is still refused. A page's session
token makes each fetch a new file; the row and the facts name the one kept.
`--file <path> --url <url>` keeps a file a person downloaded instead: it is
judged the same way, copied, hashed, and its row's Note says Via
did not fetch it. `--row` with `--mpn` appends the row and refuses a second
row of one kind for one part. The append holds an exclusive lock on
`sources.csv.lock` beside the file (removed when it is freed), reads the
rows again under it and writes through its own `sources.csv.<pid>.part`, so
several `fetch --row` calls started at once each keep their row. With no `sources.csv` at or above `--to`,
and `--to` under a folder named `library`, it starts that folder's
`sources.csv` with its header and prints `sources: started <path>`. For a
part before any board names it; `workcenter sources` then checks the row
like any other, and fails a kept file that is empty, an HTML page, or a
`.pdf` without `%PDF` (`PROCESSES.md` P27).

Not a gate: `workcenter curve <pdf> --page N` lists the page's vector
paths grouped by kind, stroke width, paint and colour, with the stroked
rectangles as candidate frames and the numeric labels where they stand.
With `--frame x0,y0,x1,y1 --x log|lin:MIN:MAX --y log|lin:MIN:MAX` it maps
each curve inside the frame onto the plot's axes and prints it; `--at`
gives each curve's y at the x values named, `--at-y` the x at the y values.
A line drawn as a filled outline of its two edges is reduced to its middle.
pdfminer reads the PDF under the venv. Use it for a curve the decks or the
calculations take a number from (a fuse's time-current curve, a safe
operating area), instead of reading the picture by eye.
`workcenter curve --samsung-page <file>` reads a Samsung weblib page kept
with `fetch --kind page` and prints its DCBias, TCC and BiasTCC series as
the facts' `kept`, `kept_celsius` and `kept_celsius_at` (each share 1 plus
the page's DeltaC in percent over 100), with the file's SHA256.

Not a gate: `workcenter design <design.py> --check` regenerates the design
into a temporary folder and compares the `.kicad_pro`, the `.kicad_sch` and
`mounting.json` with the design's own, the step a board repository's CI runs. It holds the
project's library tables (`fp-lib-table`, `sym-lib-table`) to what the
design writes in its own folder: each project library named from that
folder, never by an absolute path. It exits 1 on a difference, and on the
design step's own exit 1 even when every file is the same (M85). A file
that differs only in CRLF line ends is named `line ends`, with the fix:
`* -text` in the project's `.gitattributes`, which `workcenter new`
writes.

Not a gate: `workcenter design <design.py> --rules-only` writes the
project's copied fab rule file (`<name>.kicad_dru`) again, and no other
file: a routed board keeps its copper. It writes only when the file
differs from what the design writes in its header line alone, as a rule
file made before 2026-11-19 does (`Copied by the workcenter from`). Any
other difference is refused with 1 line that names the lines, exit 1,
and nothing written: a rule changed by hand, or a fab's source that moved
since, could change the gates, so run `workcenter design` and the gates
instead. A file that is already the design's is left as it is. `--check`
does not compare the rule file.

### The decision log

`build/decisions.json` holds `schema` (1), `runs` (for `design`: the design file, the board's file and
its SHA256, the schematic's SHA256), `no_source` (a count) and `decisions`, a list. Of an entry:

| Field | What it is |
|---|---|
| `id` | The stage and what the decision is about: `placement/C3`, `track-width/%2B5V`, `block-value/U1/D`. Names are percent-encoded. It holds when the value changes: link to it |
| `stage` | `part pick`, `block value`, `placement`, `routing order`, `track width`, `layer change` or `rule override` |
| `command` | `design` or `stock`: each command replaces its own entries |
| `what`, `reason` | 1 line each |
| `source` | `{"kind", "text"}`; `kind` is `document`, `rule`, `design` (a line of the design file) or `command` (a flag); `null` where nothing states why |
| `alternatives` | What was not taken, each with why; empty where the code knows none |
| `refs`, `nets` | The parts and the nets it is about, nets with no leading `/` |
| `widths_mm` | Of a track width: the widths it covers |

A track of the board finds its entry by its net and width, a via by its net, a part by its reference. The
file holds no time and no path of the machine, so 1 input writes 1 file. A route whose board was not kept
writes none: the log of the board that stays is left. `source: null` is where Via guessed. It is no
failure: `workcenter design` prints the count and its exit code does not change.

`workcenter decisions <project>` prints the entries (`--part`, `--net`, `--stage`, `--id`, `--no-source`;
`--json`), the counts per stage, and whether every part and track of the board has an entry. Exit 2: no
log. Exit 1: a file that is no decision log.

Not a gate: `workcenter ci [repo]` replays a repository's GitHub workflow
here: every `run` step in order under `bash -e`, from the repository root,
`$GITHUB_ENV` and `$GITHUB_PATH` carried between steps, `${{ env.X }}`
read, steps whose name matches `--skip` (install and upload by default)
and `uses:` steps skipped. It prints `CI REPLAY GREEN` only when every step
it ran exited 0, and writes each step's script and log in `build/ci/`. Run
it before a board repository's push (`PROCESSES.md` P14); the steps write
what the workflow writes, so run it on a copy where the repository is
read-only.

Not a gate: `workcenter mutate <firmware> --mutations <file>` proves a
firmware's host tests can fail (`PROCESSES.md` P18): each mutation in the
project's list (JSON, or a Python file's `MUTATIONS` read as a literal) is
applied to its own copy of the firmware without `build/`, and the test
command (`make -k test` unless the list or `--test` names another) must
fail on it. Every mutation's text must be in its file exactly once, checked
before anything runs, and the tests must pass unmutated. A mutation that
survives, or that a compiler stops, fails the run. The project's tree is
never written. A list may name `COPY`, the paths each copy holds.
Mutations run 1 for each processor unless `--jobs` says another count.
With `--keep-build` (or the list's `KEEP_BUILD = True`) each copy starts
from the unmutated copy with what its test run built, so make builds
again only what reads the changed file. A mutation that passes there
runs again from a clean copy before it is called survived, and a control
run comes first: the kept build with each file a mutation changes touched
and none changed. When the control fails, every mutation runs from a
clean copy and the run says so. A mutation of a file that another file
includes (a header) runs from a clean copy alone: a Makefile that names
the header for 1 of its readers builds 2 halves that disagree, the test
fails for that, and a clean copy lets the mutation survive. A mutation of
any other file that fails on the kept build is caught there. Each line of
the text output ends with the build that judged it (`[kept build]`,
`[clean copy]`). A file one target generates from the changed file is not
seen: leave the kept build off for such a Makefile.
`make mutate-ratings` runs the ratings engine's list.

Not a gate: `workcenter ratings <project>` holds the schematic to its parts'
ratings, for a project with a `ratings.json` beside its schematic (`--init`
writes the first one; without the file the command skips, exit 2). It
exports the netlist with `kicad-cli`, takes each part's manufacturer part
number from the parts files (`--parts`, default `<project>/parts.csv`) and
each part's facts from `library/facts/*.json` in the project's folder or a
folder above it, and works out the voltage span of every net from the nets
`ratings.json` states and from what each part's facts say the part does.
Then it holds every stress to a limit: a pin's voltage to its absolute
maximum; a supply pin to its working range; a capacitor's, a resistor's, a
diode's and a transistor's voltage and a resistor's power to the share of
the rating that the rule pack allows (`rules/ratings/nasa-eee-inst-002.json`,
`ecss-q-st-30-11c-rev2.json`, or a pack of the project's own); a
regulator's load to what it gives; an output a divider sets to that
divider's sum; a buck converter's inductor to its peak current; and the
capacitors and the inductor a datasheet asks for to what stands in the
schematic. A fuse's facts name its style: `fuse.cartridge` (NASA
EEE-INST-002 F3 table 4), `fuse.cermet` (ECSS table 6-17), or `fuse`. A
fuse no row covers, or that ECSS grants no share (clause 6.17.1a), fails
over its own rating, and at or under it its derating is not judged. An
entry of facts that gives a pin's name to another number
than the schematic's symbol does fails too. A line is `fail`, `accepted`,
`not judged` or `hold`. An `accepted` entry with rule `stated` and a
not-judged item's key as `line` accepts that not-judged line, by the
owner's dated decision; a key no not-judged line starts with fails.
A `transistor.mosfet` entry may give `rds_on_celsius` and `rds_on_gate`,
the maker's RDS(on) curves with their figure and page; `blocks.protect`
reads them. A line that holds a stress to a limit names the
limit's document; a pack's rule, a pin's limit and a needed part name
the page too. The last line is `RATINGS HELD`,
`RATINGS HELD, N NOT JUDGED`, `NOTHING JUDGED` or `RATINGS NOT HELD`.
`workcenter gates` reads this record (see the Verdicts); a record of other
files than the ones there now is not held. Exit
1 on a failure, on a run that judged nothing, on a file the command does
not take, and with `--strict` on what was not judged. `--facts-skeleton REF`
(`--facts REF`) writes an entry of facts to fill for 1 part: every pin of
its symbol grouped by name, a role guessed from each pin's KiCad type, the
source from its datasheet row of `library/sources.csv`, and `FILL` in every
number, which the loader refuses by its place; printed, or written to
`--out FILE.json`, never over a file that is there. It writes `build/ratings/netlist.xml`,
`report.md` (every line, the holds too) and `report.json`. It judges steady
voltages and stated currents: no transient, no temperature, nothing of the
board. `ratings.json` may state a part's heat, `"U1": {"watts": 0.4,
"source": ...}`, or the heat that leaves by 1 pad, `"U1.2"` (not both);
`ratings` does not judge it, and `workcenter copper` spreads it through the
board. The `ratings` skill is the procedure and holds both file formats.

Not a gate: `workcenter now [TREE] --item N --status Todo|"In progress"|Done
[--doing LINE]... [--blocked WHO] [--left LINE]... [--title] [--write
CHECKOUT]` prints the work card of 1 piece of work in progress. Its first
line is `**Status:**` and the project board's own word; then 6 sections:
Branch, Doing now, Health gate, Blocked on, Left, Updated. Work that waits
on someone stays In progress and says so in Blocked on. The work is the
issue's title, `Work card: <the work>`, which `--title` prints; the card
repeats nothing else the board shows. It reads the branch, the last commit
and the roadmap item's title from the tree, and the last `make verify`
verdict from `build/verify.json`, which `verify/verify.sh` writes on exit
with the commit the gate started on. It refuses, in 1 line, a card with no
status or another word, more than 3 `--doing` lines, a value with a line
break or a `**Status:**` line of its own, `--item` or `--blocked` that
starts with `#`, or a value, branch or commit subject that names an
assistant, a model or a session. `--write` writes the card under its title
to `now/<branch>.md` in a checkout of the `status` branch and prints the
git commands to commit and push it; it runs none. The workflow Board
(`.github/workflows/board.yml`, `tools/board.py`) puts each issue titled
`Work card: ...` in the column its `**Status:**` line names, and a closed
card in Done: on the card's own event, and once a day and by hand for every
card (`--all`), so a missed run is put right; it needs the repository secret
`BOARD_TOKEN`.

Not a gate: `workcenter mcp [ROOT]` is an MCP server on stdio, revision
2025-11-25, for a host that is not Claude Code. Its 7 tools are `doctor`,
`gates`, `erc`, `drc`, `sim`, `export` and `autoroute`. Each runs
`workcenter <tool>` as a child process and answers the lines it printed,
stdout and stderr in order, then `exit code N`; `structuredContent` holds
`exitCode` and the command line, and `isError` is true when the code is
not 0. Every path a call names (`project`, `out`, `dsn`, a `fab` given as a
path) must lie inside ROOT, links followed; any other is refused in 1 line
and nothing runs. With no `out`, the server names `<project>/build` itself
and holds it inside ROOT too. The server refuses `/` and the home folder as
ROOT. It runs 4 commands at once; a further call waits its turn, and 1
beyond 36 held is refused. A long tool waits its turn on the engine lock as its
command does, and the server answers `ping` and other calls meanwhile;
`notifications/cancelled` stops the command and its engines, and a
`progressToken` gets each printed line as a progress notification. Closing
stdin lets running calls finish; SIGTERM or Ctrl-C stops them, and on Linux
so does a SIGKILL to the server. On Windows (not yet run there) Ctrl-C and
Ctrl-Break stop them; a server ended by force leaves its commands running,
and it says so in 1 line: a host stops it by closing stdin. stdio only: no HTTP, no authentication.
The `mcp` skill is the procedure.

Not a gate: `workcenter highspeed <project> [--strict] [--verbose] [--out
DIR]` holds the fast pairs `interfaces.json` names to their interface's
file in `rules/interfaces/`, each limit with its document, clause and page.
It reads the stackup from the `.kicad_pcb`, sublayer by sublayer, and
measures each pair's gap on the board. A 2-D cross-section solver
(`tools/xsection.py`, under the venv) gives the width band for the
interface's impedance at that gap. It judges each segment's width, every
run's gap, the stretches with no partner, the length (or delay), the skew
within the pair, the vias, and every point over the ground pour that
bounds the track above and below; under the TI files also the 30 mil to
other signals' tracks and a ground via beside a via that changes the
planes. A width beside ground on the track's own layer, a half-routed
net's length, skew and plane, and a limit the documents set that the
command does not judge are printed as not judged; with `--strict` they
fail. It writes KiCad's rules (`track_width`, `diff_pair_gap`, `length`,
`skew`) into `build/highspeed/highspeed.kicad_dru`, which `workcenter drc
--fab` reads; KiCad's `diff_pair_gap` reads only nets named `_P`/`_N` or
`+`/`-`. The last line is `HIGHSPEED HELD: N held, M not judged` or
`HIGHSPEED FAIL: ...`. The `highspeed` skill is the procedure.

Not a gate: `workcenter copper <project>` solves the board's own copper for
a project with a `.kicad_pcb`, a `ratings.json` and a `copper.json` beside
it. It reads the copper with KiCad's `pcbnew` module (pads, tracks, arcs,
vias, filled pours) onto a grid of square cells, 0.05 mm by default; each
cell holds the part of its area that is copper, so a straight track along
x or y of any width reads R = rho L / (w t). Copper at an angle reads high,
on the safe side: at 45 degrees a 0.127 mm track reads 23 % high on the
drop, and the skill gives the figures. A `grid.drop` wider than the
narrowest track of a judged net, and a `grid.heat` that is not a whole
number of it, are refused. For each power net `copper.json` names, the
net's entry pins (`from`, 1 pin or a list for a supply on several
contacts) are held at 0 V and each other pin with a current in
`ratings.json` draws it. A pin of the net with no stated current is taken
as 0 A and printed as not judged, and so is a pin of the entry's part that
`from` does not name. The drop and the heat are solved in turn, each
cell's copper at its own temperature, until the drops settle. A via or a
plated hole joins its layers through the ring of cells round its drill.
The greatest drop of a drawing pin, the greatest current density in the
copper, and the greatest current density in a barrel, pi ((r + plating)^2
- r^2), are held to the net's `volts` and `amps_per_mm2`. The plating is
`copper.json`'s `plating` with its source, or the board's own setting, and
the report names which. The board's temperature is a steady state on a
grid of 0.25 mm: each layer's copper and its share of the FR-4, the layers
joined through the laminate and the barrels, `h` on the 2 faces to air at
the stated ambient. The heat comes from each part's `watts` in
`ratings.json` (on the part, split over its pads by copper area, or on 1
pad), or a stated current through a resistor's Value, entering at its pads
on the board, and from each net's own I^2 R. A part's heat with no pad on
the board is not judged. The hottest cell is held to `temperature`. The
constants are `rules/copper/materials.json`'s, each with its document and
page; `h` is 10 W/m2 K (TI SNVA419C, table 1, page 4) unless `copper.json`
states its own. An ambient at or below -234.5 C, where copper's
resistivity by NBS Handbook 100's linear coefficient reaches 0, is
refused. A net that carries a stated current, or that `ratings.json`
names, and is not in `copper.json`, and a limit not stated, are `not
judged`. The last line is `COPPER HELD`, `COPPER HELD, N NOT JUDGED`,
`NOTHING JUDGED` or `COPPER NOT HELD`. Exit 1 on a failure, on a run that
judged nothing, on a file refused, and with `--strict` on what was not
judged; exit 2 when numpy, pcbnew or Pillow is missing. It writes
`build/copper/report.md`, `report.json` and a PNG of each net's drop and
density on each layer it has copper on, and of the temperature on each
layer. The report states its assumptions: a steady state, no enclosure and
no air flow, a part's heat leaving by the board alone. The `copper` skill
is the procedure and holds `copper.json`'s format.

Not a gate: `workcenter references` keeps the index of the documents the
rules cite, `rules/references/index.json`: each standard and datasheet
with its maker or issuer, number, title, revision, URL and the SHA256 of
the copy the rule was written from. The repository holds the index, never
a document. `workcenter references fetch [ID ...] [--to DIR]` asks each
URL once under Via's own name. It keeps each answer in DIR
(default `~/.cache/ee-workcenter/references`, never inside a repository)
with a `ledger.json`, and a later run asks again for none (`--again ID`
asks once more). Each document is `kept` (the indexed copy), `changed`
(another SHA256; the copy is kept for a reader), `refused` (401 or 403;
never asked under another name), `gone` (404 or 410), `not given` (429 or
a 5xx: no copy and no verdict) or `not reached` (no answer). `not given`
and `not reached` are not recorded and are asked again. Exit 1 on a
`changed`, `refused` or `gone` document, else exit 2 on a `not given` or
`not reached` one. A ledger of another shape is refused on 1 line.
`workcenter references check FILE [--id ID] [--keep]` says whether a file
a person downloaded is the copy an entry names. `workcenter references
rules [PATH ...]` fails each document a rule file names under `document`
or `source`, or in a table `documents: {id: {...}}`, that the index lacks,
names at another URL, or names without both a URL and a SHA256. Only a
source whose `document` is `no datasheet: <why>` or `no document: <why>`
is not judged. A document served in a zip names the zip's SHA256 as
`zip_sha256`, and the index holds the zip. It reads the names in a
`.kicad_dru` file and in a JSON rule's texts, and each URL of a
`.kicad_dru` file. It reads tool code and tests: a file declares each
document it cites in a module-level `CITES = {"<id>": "<where>"}`, and a
name with a section, table, page, clause or equation beside it fails when
the index or `CITES` lacks it. A web page is held by the values read from
it, not by a SHA256: `fetch` says `kept` when each stands on the page,
`moved` when 1 is gone. A paper or a book is cited and not held.
`make verify` runs it on the globs the index lists under `rules` and `code`
through `tests/test_references.py` and `tests/test_references_code.py`.
The `references` skill is the procedure.

Not a gate: `workcenter standards <project> [--strict]` reads
`product.json` (`kind`, `tests`), `verification/traceability.md` and
`board-rules.json`, and prints 1 line for each requirement of the kind in
`rules/products/`: `held by a gate`, `held by a test` or `not held`, with
the document and clause. A gate holds a requirement only when every board
of the project, nested ones too, runs its layout pack with 0 fail and 0
not judged. Exit 1 with `--strict` when any is not held. It writes
nothing. The `standards` skill is the procedure.

Not a gate: `workcenter feasible <spec> [--list] [--json]` reads `feasibility.json` (the file, or the
folder that holds it) and checks the product's power, runtime, voltages, temperatures, size and data
rates against `rules/feasibility/limits.json`, where each limit names its document and page. Exit 0
FEASIBLE, 1 INFEASIBLE, 2 when the spec cannot be judged. The same spec prints the same bytes. It runs
no engine and writes nothing. `workcenter next` stops at a spec that is INFEASIBLE or cannot be judged.
The `feasible` skill is the procedure.

Not a gate: `workcenter verify <project>` checks the project's verification
package (`PROCESSES.md` P28, the `verification` skill) in
`<project>/verification/`: the files it must hold, a requirements table
whose every row has a source, a method and an inspection clause, a writeup
with every section for each circuit that names its `sim/<deck>.cir`, a
writeup for every deck, links that lead somewhere, and a traceability row
for every requirement. It runs the SIM gate and compares every number
quoted beside a `deck.meas` in a table with the run, to half a unit of the
quoted digit, and recomputes each traceability check (`deck.meas <= 30 V`)
against the stated verdict, at the least and the greatest value its measure
takes over the deck's corners: a row that says PASS while a corner fails is
a problem. A FAIL verdict is a finding, not a problem;
`--strict` fails on a FAIL or an OPEN requirement too, and on decks that
ran without corners. `--init` copies
`templates/verification/` into the package, a writeup per deck, never over
a file that exists, then fills what its own run knows into the files it
made: each deck writeup's results table, `| Measure | Nominal | Least |
Least at | Greatest | Greatest at | Bound | Source | Verdict |`, a row per
measure the deck prints; and, when it made both the requirements and the
traceability table, a requirement (`"req"` of the bound, else
`REQ-<DECK>-NN`, method simulation) and a traceability row per expect
bound, the check the bound itself and the verdict the one `verify`
computes. The requirement's words, its inspection clause and the prose
keep their fill markers. A results table in that form is held cell by
cell: each number and corner to the run, the bound and its source to the
expect file as it is now, the verdict to the bound at the value as written
and, unless the bound is judged as written only, at both ends of the
corners. Every measure such a table names is searched both ways, at
`--init` too. It writes `build/verify.json` and the decks' logs.

`verify` does not start ngspice for a run the gates have made already.
The SIM gate keeps each ngspice run in `build/sim/reuse/` under the hash
of all the run read (`tools/simreuse.py`): the deck's text, every file of
the folder it ran in, every file its text names and the files those name,
the init files, ngspice's environment variables and the ngspice program.
`verify` takes a run whose hash is the same, with its log, and starts
ngspice for every other; its summary and `sim_runs` in its record say how
many it took. A deck that draws random numbers, and a run that wrote a
file of its own, are never kept. A deck draws one when its text, or a file
it includes, holds such a word (`agauss`, `limit`, `rndseed`, a source's
`trnoise` or `trrandom`, ...): ngspice
reads a maker's `limit(x, low, high)` as a draw too. Nor is a run kept
whose files cannot all be named: a text that sets `sourcepath`, or a
statement that opens a file (`.include`, `.lib`, `source`, `load`,
`codemodel`, `file=`) by a name with `$` in it or by a name that is no
file of the naming file's folder or of the folder the deck runs in. `verify --fresh`
starts ngspice for every run. `gates`, `sim` and `measure` never take a run: they keep theirs.

Not a gate: `workcenter claims <project> [--strict] [--text | --init]`
holds what the README (by any spelling, in the project's folder, `.github/` or
`docs/`), each document of the project it links and the texts on the board say
to a check (`tools/claims.py`). Each sentence with a word of `rules/claims.json`
(isolated, protected, cannot, tested, an absent connection however it is
said, ...) and each number with a unit needs an entry of `claims.json`: the
quote, its kind, and its evidence, which runs again now. It fails on a
sentence with no entry, a quote the document no longer says, evidence that
is not there or does not hold, a number of the quote that its evidence does
not hold, a word such as built, measured or certified with no
`build-record.json`, a sentence in another language than English, and a first section that does not say the board is a
design that has not been built and what stands behind its claims. A claim
entered as `none: not verified` is printed at every run; with `--strict` it
fails unless its sentence says that it is not verified. `gates` judges the
same against its own results once its 4 gates pass: the line `CLAIMS held:
...` or `CLAIMS not held: N open` stands above the ratings line, 1 warning of
a plain run and `RED (claims not held)` with `--strict`; `--report` writes the
claims no check stands behind under `## Said and not verified: <name>`, then each
other sentence beside its check and what that said, and the documents not read.
A
README with no `claims.json` beside it is 1 line that says so, with the first
5 sentences. The README of a version folder speaks for each board under it
(`v0.1/driver/`), and each entry then names its `board`. A project with no
README is not asked, and `gates --strict` prints `CLAIMS not asked: ...`. It writes
`build/claims.json`, which
`next` reads; `--text` reads the words alone and `--init` adds an entry to
fill for each sentence that has none, and neither starts an engine. The
command does not understand a sentence: that the evidence is about what the
sentence says is for its author and a reviewer. The `verification` skill,
"What the README says", is the procedure.

The owner's decisions are part of the package. A requirement the owner
withdrew moves to the requirements' Withdrawn table (`| ID | Date |
Decision | By |`): `verify` names each withdrawn ID in its summary, leaves
it out of the counts, and fails on a traceability row or an expect bound
that still names it, or on a withdrawn ID still in a requirements table. A
requirement the owner restated or added names "the owner's decision of
2026-11-06" in its Source, and `verify` checks that the date is one.
`templates/verification/BRIEF.md` and `FACTS.md` are the lead's brief and
facts file for helpers who write parts of one package at the same time
(the `verification` skill's "Helpers"); `--init` leaves them out.

A project kept as version folders (`PROCESSES.md` P22) lays out each
version's README as `templates/project/README-version.md` and its gates
report, `docs/gates.md`, as `templates/project/gates.md`, whose marker
comments `workcenter gates <project> --report` fills. A project that is
improved in a review loop keeps the loop's prompt, its checklist and its
log in `LOOP.md` beside the version folders, from
`templates/project/LOOP.md` (the `board-loop` skill).

A model under the deck's own folder (`sim/models/`) is the project's own,
fitted to a datasheet when the maker publishes none: the SIM gate needs no
library row for it. An expect bound may name the requirement it serves:
`"req": "REQ-USB-05"`.

The documents a version carries come from commands too, so no copy goes
stale (`tools/doctools.py`):

- `workcenter gates <project> --report docs/gates.md` also writes the gates
  table between `<!-- workcenter gates NAME -->` and
  `<!-- /workcenter gates NAME -->`, and the deck list (each `sim/*.cir`, what
  it simulates, its bounds and its result) between `<!-- workcenter decks
  NAME -->` and `<!-- /workcenter decks NAME -->`, NAME being the project's
  `.kicad_pro` name. A missing block is added at the end, a new file gets a
  title; the prose round the blocks stays as written. The exit code is the
  gates'.
- `workcenter docs <version>` writes the version's `CONTENTS.md` (its
  README's sections, design and KiCad files, scene scripts, decks, the
  verification package, firmware, pictures, parts lists) and copies each
  part's datasheet from the library into `<version>/datasheets/` by
  `sources.csv`, with its revision, or says why there is none. It reads the
  priced lists `costs` writes; a part whose datasheet is a series sheet
  kept under another part number is named in `library/series.csv`
  (`Pattern,MPN`). A copy of a library file no part names any more is
  removed; with a board's list missing it copies and removes nothing and
  exits 1.
- `workcenter costs <repo>` runs `procure` on every board of every version
  with `parts/version/<id>.csv` ahead of `parts/catalog.csv` and
  `parts/offboard/<id>.csv`, `<id>` being the version (`v0.16`) or the
  version and a nested board's folder (`v0.16-display`). It keeps the
  lists in `parts/lists/<id>.csv` and `.md`, and writes the totals table
  into every Markdown file holding `<!-- workcenter costs -->` ...
  `<!-- /workcenter costs -->`, and the links to the lists into every
  `<!-- workcenter costs lists -->` block (M97). A marker counts only alone
  on its line, as the command writes it: one named in a sentence is prose
  (M176).
- `workcenter pictures <version>` is `PROCESSES.md` P23 in one command,
  from the version's `pictures.json` (written with the defaults when
  absent): each board's `render --strict` stills and layers, its turning
  GIFs, the scene scripts, then the copies into `docs/` and `docs/layers/`.
  `--frames 4` is the framing check: one sheet of frames per GIF under
  `build/pictures/check/`, `docs/` untouched.
  The boards are drawn side by side, 1 for each processor; a board's own
  pictures are drawn in turn, the scenes in turn after every board, so no
  2 engines have 1 KiCad project open at once. The run holds the engine
  lock once for all of them. `--jobs 1` draws every picture in
  turn, in the manifest's order. The files are the same bytes either way.
  A picture is kept, not drawn again, when nothing it is drawn from
  changed since the run that drew it: the board's KiCad files, the 3D
  bodies it names, the picture's entry in the manifest, Via's tools, the
  engines, and the picture's files in `build/`
  (`build/pictures/record.json`). A body named by a path variable is
  read where KiCad reads it: the environment, then KiCad's own settings
  (`kicad_common.json`, `environment.vars`); a board with a body whose
  variable neither sets is drawn at every run. A scene is drawn from
  every file of the version folder but its `.md` files, and from the files
  its entry's `reads` names. A scene whose entry names no `reads` is drawn
  at every run: only the entry says what the script reads outside the
  version folder, and `"reads": []` says nothing. The summary says how
  many were kept and names each picture drawn at every run with the
  reason; `--force` draws all.
- `tools/scene.py` is the general part of an assembly: it loads a routed
  board with KiCad's `pcbnew`, makes bodies (`cylinder`, `box`, a `wrlgen`
  preset, another board through kicad-cli's VRML export), places each at
  board coordinates, renders named views and turns the scene into a GIF.
  A project's scene script holds only its placements; `pictures` runs it
  with `tools/` on `PYTHONPATH`.
- `workcenter version new <repo> <vNEXT>` does `PROCESSES.md` P22's
  mechanical steps: the latest folder copied without `build/`, the new
  README's banner naming where it came from, the previous README's banner
  archived with its last commit, the root README's table row (`(current)`,
  `in work`) and the previous row's commit, `CLAUDE.md`'s version
  references moved, the parts files copied. It prints what stays by hand.
- `workcenter diagram <spec.json> --out <file.svg> [--png]` draws a block
  diagram from a spec: blocks, rails as bars, arrows coloured by what flows
  in them (power, load, logic, sense, return, data), boards as dashed
  groups, a legend of the styles used. `templates/verification/system/
  block-diagram.json` is the starter `verify --init` copies.

`SOURCE_DATE_EPOCH`, when set, is the day and the time every command
writes into a file (the gates report's day among them), in UTC: a build
that pins it gets the same report from the same files on any day. It
never sets the day a price's age is judged on, the `Checked` day `fetch`
writes, or the engine lock's times: those are the machine's clock.

A project may add gates. It may not remove these.

### Chip gates

A chip project is a folder that holds `chip.json`. Its gates run in this
order and stop at the first that does not pass. Every one is required: a
gate that did not run is the verdict, `SKIPPED (GATE: reason)`, however
many passed.

| Gate | Command | Pass condition |
|---|---|---|
| LINT | `workcenter chip lint <project>` | Verilator names no construct that a simulator and a synthesizer read differently, and no line of the RTL speaks to 1 engine alone (a `lint_off` comment, an `` `ifdef `` on an engine's own macro, `translate_off`, `$readmemh`); `chip.json` is sound, with a source for each number; the constraints name 1 clock, a delay for setup and for hold on each bit of each port, each option 1 time, and no margin that gives time away |
| SIM | `workcenter chip sim <project>` | every bench in `tb/` ends at `$finish` with `errors = 0`, 1 check at least and `x_outputs = 0`, holds the bounds of its expect file, and reads no file while it runs; every change of `rtl/mutations.json`, each made in a file the RTL alone reads, fails a bench |
| SYNTH | `workcenter chip synth <project>` | Yosys maps the RTL onto the library's cells with 0 problems: no latch, no loop, no net with 2 drivers, a reset on every flop or an answer in `chip.json` |
| LAYOUT | `workcenter chip layout <project>` | OpenROAD places and routes with 0 violations and no open pin, each supply net's grid connected, within the utilisation limit; Magic writes the GDS with the top cell alone |
| STA | `workcenter chip sta <project>` | at every corner the project's ranges select: setup and hold slack 0 or more, no pin over a slew, capacitance or fanout limit, the skew within its limit, every net with its extracted parasitics |
| GLSIM | `workcenter chip glsim <project>` | the benches pass on the routed netlist with the library's cell models, with the count of checks they made on the RTL; no bench asks for a name the gate defines for this run alone |
| DRC | `workcenter chip drc <project>` | 0 items in each deck of the process table: Magic's and KLayout's |
| ANTENNA | `workcenter chip antenna <project>` | no net and no pin over its antenna ratio on the routed database |
| LVS | `workcenter chip lvs <project>` | Netgen matches the extracted layout and the netlist with its supply pins, every comparison uniquely |
| EXPORT | `workcenter chip export <project>` | each of the 9 gates holds a record of its pass on the files as they are now; the layout, the netlists, the parasitics and 1 SDF file for each corner are copied to `build/chip/tapeout/` with `manifest.json` |
| ALL | `workcenter chip gates <project>` | the 10 gates above in order; `--strict` makes each warning a failure |

The last line is the verdict with the project's name and the report:
`GREEN: uart  report <project>/build/gates.json`. The words and the exit
codes are those of "Verdicts". The line above it is the scope of the run:
the engines are open, the process kit and its version, each rule deck
with its origin, the corners. GREEN says that these engines found no
fault in these files. It does not say that a foundry accepts the layout
or that the silicon works: no foundry deck runs here, and no shuttle's
limits are held.

The process is a table in `pdks/` (`pdks/README.md`): `sky130A` with the
library `sky130_fd_sc_hd`. The first flow takes 1 clock, no memory macro
and no analog block. The engines install on request:
`sudo ./install.sh --chip`.

## The container image

`ghcr.io/<owner>/via` holds the toolchain install.sh installs and Via at the commit it was built from, without the example boards (`examples/`) and the site (`site/`), at `/opt/workcenters/ee`, with `workcenter` on PATH and `/work` for a mounted project. `docker run --rm --user "$(id -u):$(id -g)" -v "$PWD":/work <image> workcenter gates .`: the files written belong to that user. That user id has no name in the image: GNU `id -un` prints its number and ends with 1. Via's tools ask for HOME, which the image sets, and never for a user name. Tags: `tc-<16 hex digits>` (the content of `Dockerfile`, `install.sh` and `requirements.txt`; `workcenter image` prints it; it moves to a new build on each push to main and each week), `tc-<16 hex digits>-<YYYYMMDD>`, `tc-<16 hex digits>-amd64` and `-arm64` (1 machine's), `main`, a release's `vX.Y.Z`; a digest never moves. `/opt/workcenters/ee/image.json` names its tag, commit and tools' versions (`python3 /opt/workcenters/ee/src/tools/image.py show`). It is not: a desktop (no window, no KiCad editor), a place to keep work (mount the project), or openEMS on arm64. Every image passed `workcenter doctor` in its build and ran the gates on a fixture as a user without root; no other is published. Its build bounds install.sh's apt step as CI does (`--build-arg APT_UPDATE_TIMEOUT=120 --build-arg APT_DOWNLOAD_TIMEOUT=570`); a build without them has no bound.

Not a gate: `workcenter image [--rev REV] [--json]` prints the content tag of the toolchain's files at a commit and the name of the image of that tag; inside the image it also prints the record of its build. It runs no engine.

## Paths

| Purpose | Path |
|---|---|
| Install root | `/opt/workcenters/ee` on Linux and in the image; `~/Library/Application Support/via` on macOS; `%LOCALAPPDATA%\Via` on Windows (`WORKCENTER_ROOT`, `tools/hostos.py`) |
| Engine environment | `/opt/workcenters/ee/env.sh` |
| Tool cache | the session scratchpad; the engines write nothing outside the output directory |
| Project output | `<project>/build/` (reports, `timings.jsonl`, `decisions.json`, `fab/`, `sim/`, `route/`, `render/`, `ratings/`, `board-rules/`, `measure/`, `fields/`, `copper/`, `highspeed/`) |
| Chip project output | `<project>/build/gates.json`, the report, and `<project>/build/chip/`: 1 folder for each gate that ran, and `hashes.json` with the hash of each file a gate wrote or judged. `<gate>/passed.json` is there when that gate passed: the hash of each file it read, taken before its engines started and held to the same bytes after, and of each file it hands on. The files of the project in it are those the gate finds by the text and those its engine says it read (Verilator's XML, the list Icarus Verilog writes, the rule Yosys writes): a header is in the record however the RTL names it. A file of the project is named from the project's folder (`rtl/top.v`, and `./chip/notes.v` for one under a folder `chip`) and a file the gates wrote from the output folder (`chip/layout/top.gds`), wherever `--out` points. EXPORT asks each of the 9 gates before it for that record and holds every file to it: the RTL and each header it includes, the benches and their bounds, the constraints, `chip.json`, the mapped netlist the layout was built from, and the layout's own files. A file of the project that came after a gate passed is refused too. `workcenter next` holds the files to the same records before it reads the report. `tapeout/` holds the files EXPORT hands out, `manifest.json` and the judging gates' reports; a gate that is asked to run takes it away, with the record of its own earlier pass. `render/` holds the pictures of `workcenter chip render`. The gates empty the folders under `<out>/chip`, and only in a folder they made: `--out` is refused when that folder is the project's, holds a file of it, or is there with files and without `hashes.json`. A path with white space is refused too. |

## Project requirements

- `.gitignore` entries: `build/`, `*.kicad_prl`
- Files: one `<name>.kicad_pro` with `<name>.kicad_sch` and `<name>.kicad_pcb` beside it
- Optional: `design.py` exposing `build() -> kicadgen.Design`, the source the KiCad files are generated from
- Optional: `sim/<deck>.cir` with `sim/<deck>.expect.json` for the SIM gate; `sim/models/` for the project's own fitted models; a deck that answers a circuit the schematic implies says so on a line of its own, `* deck: i2c-rise <nets>` or `* deck: load-step <ref>`
- With decks: `sim/corners.json`, the temperature range and the parts' tolerances every bound must hold over (start from `templates/project/corners.json`); the gate warns without it
- With decks that drive periodic sources: `sim/frequency-plan.json`, the sources and the measured resonances (start from `templates/project/frequency-plan.json`); the gate warns without it
- With parts that dissipate power: `sim/thermal.json`, the rating pack and, for each part, its number and the deck measure that prints its power; the part's facts give `thermal` (the `simulate` skill, "A part's temperature")
- Optional: `verification/` for `workcenter verify` (P28)
- Optional: `stock.json` beside the schematic, written by `workcenter
  stock` and kept with the project: each source's answer and the verdicts;
  `gates` and `next` read it
- Optional: `ratings.json` beside the schematic, and `library/facts/*.json`
  in the project's folder or a folder above it, for `workcenter ratings`;
  the `ratings` skill has both formats
- Optional: `interfaces.json` beside the board, `{"interfaces":
  [{"interface": "<file in rules/interfaces/>", "nets": ["<P>", "<N>"],
  "gap": <mm>}]}`, for `workcenter highspeed`; `gap` is optional and is
  held to the gap the tracks have
- Optional: `copper.json` beside the board, each power net's entry and
  limits for `workcenter copper`; it needs `ratings.json`
- Optional: `fields.json` beside the board, the critical nets and their
  limits for `workcenter fields`
- Optional: `panel.json` beside the board, a KiKit preset; it asks EXPORT
  for a panel
- Optional: `mechanical.json` beside the board, what the board cannot say
  of its build, 1 part for each mechanical check of the DRC gate under the
  check's id: `part-clearance`, `connector-access`, `edge-hole-parts`,
  `solderability`, `fiducials-tooling`. A board with surface-mount parts
  that does not state its assembler there is not judged
- Optional: `library/packages/*.json` in the project's folder or a folder
  above, the package drawings of parts Via holds no drawing of
- Optional: `board-rules.json` beside the board, `{"pack": "<name>"}` or
  `{"layout": [...]}`, for the board rule pack the DRC holds the board to; a
  `pack` needs `ratings.json`
- With a mounting hole: `mounting.json` beside the board, `{"holes": {"H1":
  {"fastener": "M3", "front": "washer", "back": "standoff", "bond":
  "none"}}}`; a mounting hole with no entry fails, and any other hole from
  2.0 mm with none fails `--strict`.
  `d.mounting_hole()` and `d.no_fastener()` write it for a design
- With a `README.md`: `claims.json` beside it, `{"claims": [{"quote": "...",
  "kind": "...", "evidence": {...}}]}`, for `workcenter claims`; and, once a
  board was built, `build-record.json`
- Optional: `product.json` beside the board, `{"kind": "<kind>"}`, for
  `workcenter standards`
- Optional, a project kept as version folders (`v0.1/`, `v0.2/`, ... at the
  repository's root, a nested board one folder down): `parts/catalog.csv`,
  `parts/version/<id>.csv` and `parts/offboard/<id>.csv` for `workcenter
  costs`, which writes `parts/lists/`; `<version>/pictures.json` for
  `workcenter pictures`; `library/series.csv` for `workcenter docs`
- Optional: `library/sources.csv` at or above the project, with the files it
  names beside it, for `workcenter sources` and the vendor models a deck
  includes. Columns: `MPN,Kind,URL,File,Member,Revision,Dated,Subckt,Ngspice,SHA256,Checked,Note`;
  `Kind` is `datasheet`, `spice`, `step` or `page` (a maker's web page kept
  under a `.html` name); a row with no `File` needs a `Note`;
  `workcenter fetch --row` adds one, and starts the file with this header when the project has none
- Optional: a firmware mutation list (JSON, or a Python file with `MUTATIONS`)
  kept with the firmware, for `workcenter mutate`
- A chip project (`workcenter chip init <dir> --top <module>` writes its
  first files): `chip.json`, the constraints (`constraints.sdc`), the RTL
  (`rtl/*.v`, `rtl/*.sv`) and 1 bench at least (`tb/tb_<name>.v`);
  `.gitignore` entry `build/`. With benches: `rtl/mutations.json`, the
  changes of the RTL that the benches must catch (the SIM gate warns
  without it). Optional: `tb/<bench>.expect.json`, bounds on what a bench
  prints
