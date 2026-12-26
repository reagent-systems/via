# Via

[![CI](https://github.com/reagent-systems/via/actions/workflows/ci.yml/badge.svg?branch=main)](https://github.com/reagent-systems/via/actions/workflows/ci.yml)
[![License: MIT](https://img.shields.io/badge/license-MIT-1e49b7)](LICENSE)

[Website](https://via.computer) · [Contract](WORKCENTER.md) · [Status](ee-agent-kit/STATUS.md) · [Roadmap](ee-agent-kit/ROADMAP.md)

Via is a workcenter: a set of tools, skills and gates
that an agent steps into to do one kind of work well. Via does
electronics: it turns a KiCad 10 project into fabrication outputs that
passed every gate.

A new board starts with 2 commands. `workcenter new <dir>` writes the
project: a design file to edit, from the template. `workcenter next <dir>`
then names each step, 1 at a time, until the board is GREEN.

<a href="https://via.computer">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="site/media/hero-dark.png">
    <img alt="3 cards: lines of a design file, the schematic of a voltage divider, and the routed board in 3D" src="site/media/hero.png">
  </picture>
</a>

The fixture board `tests/boards/pass-first-design`: lines of its design
file, then the schematic and the routed board that `workcenter design`
writes from the file. The middle card shows the circuit's part of the
sheet.

2 runs of the gates, as the terminal printed them: that board, and a
fixture board with a clearance error on purpose.

```text
$ workcenter gates tests/boards/pass-first-design
PASS   erc        0 errors, 0 warnings  [0.3s]
PASS   drc        0 errors, 0 warnings (0 unconnected, 0 parity), legend (no fab named: held to the least of the 4 fabs Via knows (height pcbway-standard, stroke oshpark-2layer)): 0 fail, 0 not judged, holes (no fab named): 2 measured, 0 fail, 0 not judged  [1.02s]
       hole H1: held: 3.2 mm bare hole, M3, washer on the front, standoff on the back, bond none, F.Cu nothing within 3.4 (least 2.241), B.Cu nothing within 3.4 (least 1.726)
       hole H2: held: 3.2 mm bare hole, M3, washer on the front, standoff on the back, bond none, F.Cu nothing within 3.4 (least 2.241), B.Cu nothing within 3.4 (least 1.726)
PASS   sim        1 decks, 46 corner runs, 0 failures  [0.83s]
PASS   export     8/8 outputs, 23 gerber files, 6 files read back  [2.1s]
thermal: no part's junction is judged: sim/thermal.json is not there (the simulate skill, A part's temperature, step 3)
thermal: no part of the board carries a thermal figure in its facts, so no junction is asked for (6 parts; 3 with no facts entry, which `workcenter ratings` names)
RATINGS not asked for: no ratings.json beside the schematic
GREEN: divider  report /home/user/via/tests/boards/pass-first-design/build/gates.json

$ workcenter gates tests/boards/fail-drc-clearance
PASS   erc        0 errors, 0 warnings  [0.28s]
FAIL   drc        1 errors, 1 warnings (0 unconnected, 0 parity), legend (no fab named: held to the least of the 4 fabs Via knows (height pcbway-standard, stroke oshpark-2layer)): 0 fail, 0 not judged, copper defects (no fab named: held to the least of the 4 fabs Via knows): 1 fail, 0 not judged  [1.0s]
       - error: clearance: Clearance violation ( clearance 0.2000 mm; actual 0.0500 mm)
       - warning: track_dangling: Track has unconnected end
       - copper stub: net /GND, F.Cu, at (116.500, 112.650) mm: a track 2.500 mm long ends on nothing [Sierra Circuits, The Designer's Handbook for DFM, page 67: "Stubs in copper layers", connected on 1 side and unterminated on the other]: end the track on a pad, a via or a track of its net, or take it out
RATINGS not asked for: no ratings.json beside the schematic
RED: rc_divider  report /home/user/via/tests/boards/fail-drc-clearance/build/gates.json
```

<table>
  <tr>
    <td width="50%"><img alt="The routed board with its parts, turning through a full circle" src="site/media/board-spin.gif"></td>
    <td width="50%"><img alt="9 panels, 1 for each layer of the board that holds something: copper, silkscreen, mask, paste, fabrication, courtyard, edge" src="site/media/layers.png"></td>
  </tr>
  <tr>
    <td>The same board, turned. <code>workcenter render</code> draws it with <code>--views spin</code>.</td>
    <td>Each layer that holds something. <code>workcenter render</code> draws 1 picture for each and this sheet.</td>
  </tr>
</table>

The 3D views show the part bodies of KiCad's own library. `install.sh`
installs none of them, and without them the same command draws the bare
board. [site/media/README.md](site/media/README.md) has each picture, how
to fetch the 3 bodies, and the whole command that draws it.

## An example: Herald, a fire alarm communicator

<a href="examples/fire-alarm-communicator/v0.1/README.md"><img alt="Herald in 3D from above and to the side: a red board with an LTE-M module, a nano SIM, an ESP32-S3 module, a relay, a column of status lights, a USB-C port and black screw terminals along its front edge" src="examples/fire-alarm-communicator/v0.1/docs/board-3d-iso.png"></a>

[`examples/fire-alarm-communicator/v0.1`](examples/fire-alarm-communicator/v0.1/README.md) sits
beside a fire alarm panel and reports to a monitoring station over LTE-M, with Wi-Fi as the second
path. 84.4 x 64 mm, 4 layers, every part on the front, red with a white legend and black terminals.
It answers the panel's own phone dialer as if it were the line: a current-limited loop feed, dial
tone and the handshake from a PWM pin, and the panel's DTMF digits decoded in firmware with a
Goertzel filter. 3 supervised inputs read a closed contact, a whole loop and a cut wire apart at
every corner, and a fail-safe relay tells the panel when Herald itself fails.

## An example: Rosetta, a universal controller

<a href="examples/universal-controller/v0.3/README.md"><img alt="Rosetta v0.3 in 3D: an Xbox 360-style controller board with 2 thumbsticks in rings of LEDs, an OLED screen under the dip, a D-pad, face buttons, a 5-position knob with a ring of LEDs and 2 USB-C ports" src="site/showcase/rosetta-iso.png"></a>

[`examples/universal-controller/v0.3`](examples/universal-controller/v0.3/README.md) is a wireless game
controller made with Via: a 5-position knob picks a PS4, a PS5, an Xbox, a Switch or
Bluetooth. Its board is laid out like an Xbox 360 controller's, 148 x 82 mm, 6 layers, routed
and GREEN: thumbsticks soldered on (the footprint written from ALPS's drawing), each in a ring of 8
RGB LEDs; Hall-effect triggers on the shoulder horns; an OLED screen under the dip; 2 back buttons
that set any button to rapid, staggered, burst or pulsed turbo; a cell charged at up to 2.5 A from
USB-C, with a fuel gauge, a buck-boost to 3.3 V, and a power path that runs it as a wired controller
when the cell is flat. An RP2040 runs a second USB port in software to relay a console's signature
to a licensed donor, an ESP32's antenna hangs past the dip between the horns, and 6 decks prove the
knob's 5 positions never meet.

## An example: Signet, a mouse worn as a ring

<a href="examples/ring-mouse/README.md"><img alt="Signet turning: eight black boards with gold edge pads in an octagonal ring, soldered edge to edge, the radio module on top and a foil cell at the bottom" src="examples/ring-mouse/v0.5/docs/assembly-spin.gif" width="560"></a>

[`examples/ring-mouse`](examples/ring-mouse/README.md) is a mouse you wear on the index finger, made
with Via as a series of prototypes, a version per pass of a loop. Eight 4-layer boards,
12 mm along the finger, sit on the faces of an octagonal prism round it, each soldered to the next by
8 plated edge pads. The ring turns with the hand and the cursor follows its gyroscope; the thumb slides
along a 3-channel strip to scroll and presses the side to click. A Bluetooth LE module, a charger,
a 3.3 V rail and a 20 mAh cell ride on the other tiles, and every tile is GREEN.

## An example: Hush, a speaker that cancels noise

<table>
  <tr>
    <td width="50%"><a href="examples/anc-speaker/v0.1/README.md"><img alt="Hush from the front: a black ring with three windows, a microphone on the hub, the parts on arcs round the ring, USB-C and a line-in jack at the edge" src="examples/anc-speaker/v0.1/docs/board-3d-top.png"></a></td>
    <td width="50%"><a href="examples/anc-speaker/v0.1/README.md"><img alt="Hush from the back: a noise wave and its inverse braided round the ring in white, shrinking to one line, gold rims round the edge and the windows" src="examples/anc-speaker/v0.1/docs/board-3d-bottom.png"></a></td>
  </tr>
</table>

[`examples/anc-speaker/v0.1`](examples/anc-speaker/v0.1/README.md) is a ring 62 mm across that
sits on the face of a 40 mm speaker. A microphone on its hub listens 4 mm in front of the cone, and
an analog feedback loop plays the inverse of what it hears: 7 decks hold 3 dB less noise at 50 Hz
and 12 dB from 200 to 300 Hz at every one of 986 corner runs, and take a 150 Hz hum 18.8 dB down
(13.4 dB at the worst corner). Music from a phone plays through the loop as its target. The back
draws the idea: the noise and its inverse, meeting as one line.

## An example: Wyvern, a Snapdragon development board

<a href="examples/snapdragon-dev-board/README.md"><img alt="Wyvern v0.2 in 3D: one flat black board with 2 rows of 30 pins, a USB-C port at one end and the QCS6490 module soldered on its top" src="site/showcase/wyvern-iso.png"></a>

[`examples/snapdragon-dev-board`](examples/snapdragon-dev-board/README.md) is a development board
with a Snapdragon on it, laid out like a Teensy and kept as version folders. v0.2 is one flat board,
76.2 x 53.34 mm, 6 layers, 2 rows of 30 pins: a Qualcomm QCS6490 on Vantron's VOSM6490 is soldered
straight on by its 662 pads, a land pattern generated from SGET's OSM standard. An RP2350 beside it
drives the pins at 3.3 V, and Linux flashes it over USB. A buck-boost holds the module's 5.0 V from
any USB-C cable, and an HD3SS3220 switches its USB 3 lane to the side the plug is on; the lane and
the converter's 0.25 mm power pads are drawn by hand in the design file.

## An example: Basalt, a microATX Threadripper board

<a href="examples/threadripper-matx/README.md"><img alt="Basalt in 3D from the slots' corner: a black microATX board with an sTR5 socket, 4 DDR5 slots, 3 PCI Express x16 slots, 2 M.2 drives, heatsinks over 14 power stages, and fan, RGB, SATA and front panel headers along its right and bottom edges" src="examples/threadripper-matx/v0.3/docs/hero-iso.png"></a>

[`examples/threadripper-matx`](examples/threadripper-matx/README.md) is a workstation motherboard
for an AMD Threadripper on sTR5, on a microATX board (244 x 244 mm), which no maker has built. It is
a prototype series built in a loop logged in its [`LOOP.md`](examples/threadripper-matx/LOOP.md),
one version a feature, each GREEN: v0.1 the floor plan, a 4844-land socket and 14 phases with every
supply in a pour; v0.2 the 4 DDR5 channels, 576 traces drawn by rule with 0 DRC errors on the first
run; v0.3 the ports and headers a desktop board carries, routed by the project's own grid router.
10 layers, black and silver.

## A chip: acc8, an 8-bit processor

Via also takes a chip from RTL to a GDSII mask layout: the drawing a
foundry etches from. The project is Verilog, benches, timing constraints
and `chip.json`. 10 gates run in order on open engines and the open
SkyWater 130 nm process, and stop at the first that does not pass.

<table>
  <tr>
    <td width="50%"><img alt="The mask layout of the processor: rows of cells between supply rails, wires on 4 metal layers, supply stripes from top to bottom" src="site/media/chip.png"></td>
    <td width="50%"><img alt="The wires of the second metal layer alone: vertical runs between the cells' rows" src="site/media/chip-met2.png"></td>
  </tr>
  <tr>
    <td>The layout of <code>tests/chips/pass-acc8</code>, every layer: 760 cells on a die of 152.38 um by 152.38 um. <code>workcenter chip render</code> draws it.</td>
    <td>The second metal layer alone. The command draws 1 picture for each routing layer.</td>
  </tr>
</table>

acc8 is an accumulator processor with 16 opcodes and 4 programs in its
ROM. 5 benches make 1098 checks on the RTL, 4 of them again on the
routed netlist. The run, as the terminal printed it:

```text
$ workcenter chip gates tests/chips/pass-acc8 --strict
PASS   lint       4 RTL files, top acc8, 0 failures  [0.19s]
PASS   sim        5 benches, 1098 checks, 18 of 18 changes of the RTL caught, 0 failures  [0.74s]
PASS   synth      760 cells, 132 flops, 8530.7 um2, the mapping removed 24 flops that nothing reads (--json names each), 0 failures  [1.84s]
PASS   layout     8379.29 um2 of cells, utilisation 0.493, 0 failures  [194.64s]
PASS   sta        15 corners, least setup slack 25.1717 ns at max_ss_n40C_1v60, least hold slack 0.2974 ns at min_ff_n40C_1v95, 0 failures  [4.56s]
PASS   glsim      4 benches on the final netlist, 1 on the RTL only, 0 failures  [0.51s]
PASS   drc        2 decks: magic 0, klayout-mr 0, 0 failures  [15.16s]
PASS   antenna    the routed database, 0 failures  [0.31s]
PASS   lvs        the layout against the netlist with its supply pins: 792 devices against 792, 0 failures  [2.82s]
PASS   export     22 files, 20 reports and manifest.json in chip/tapeout, 0 failures  [0.37s]
scope: open engines, sky130A 1.0.470-0-g6d4d117, decks: magic (community), klayout-mr (community), corners: max_ss_n40C_1v60, max_ss_100C_1v60, max_ff_n40C_1v95, max_ff_100C_1v95, max_tt_025C_1v80, min_ss_n40C_1v60, min_ss_100C_1v60, min_ff_n40C_1v95, min_ff_100C_1v95, min_tt_025C_1v80, nom_ss_n40C_1v60, nom_ss_100C_1v60, nom_ff_n40C_1v95, nom_ff_100C_1v95, nom_tt_025C_1v80; no foundry deck ran; no shuttle's limits were checked
GREEN: pass-acc8  report /home/user/via/tests/chips/pass-acc8/build/gates.json
```

| Gate | What it holds |
|---|---|
| LINT, SIM | The RTL reads the same to a simulator and to a synthesizer. Every bench passes, and every listed change of the RTL fails a bench: a bench that passes on a wrong design proves nothing. |
| SYNTH, LAYOUT | The RTL maps onto the library's cells, with a reset on every flop. The cells are placed and routed with no violation. |
| STA, GLSIM | Timing holds at every corner of temperature and supply the project names, with the routed wires. The benches pass again on the routed netlist. |
| DRC, ANTENNA, LVS | The layout breaks no rule of 2 decks, no wire collects too much charge, and the layout is the netlist, device by device. |
| EXPORT | The layout is handed out only when each of the 9 gates passed on the files as they are now. |

The line before the verdict is the scope of the run. GREEN says that the
open engines found no fault in these files. It does not say that a foundry
accepts the layout or that the silicon works: no foundry deck runs here.

The engines install on request: `sudo ./install.sh --chip`.
`workcenter chip init <dir> --top <module>` starts a project, and
`workcenter next <dir>` names each step from there.
[`.claude/skills/chip-design/SKILL.md`](.claude/skills/chip-design/SKILL.md)
has the procedure, and [`tests/chips/README.md`](tests/chips/README.md)
the 9 fixture chips.

## What it does

| Part | In short |
|---|---|
| **Engines** | KiCad 10 (`kicad-cli`), ngspice, FreeRouting. |
| **Gates** | ERC, DRC, SIM, EXPORT, in that order. A board is done when `workcenter gates <project> --strict` prints GREEN; with a `ratings.json`, that needs its ratings held, and the line above the verdict says whether they are. |
| **Design as code** | `workcenter design design.py --route` builds a schematic and a routed board from a Python file that names parts from the KiCad libraries. No GUI at any step. |
| **A schematic that simulates** | The design file says how each part simulates (`d.sim`, `d.no_sim`), and the schematic KiCad opens exports a netlist ngspice runs. A pin map KiCad would complete by position is refused first. |
| **Decks** | The SIM gate runs the decks under `sim/` and holds each measured value to its bound. A deck is a file of its own. Nothing holds a deck typed by hand to the schematic's parts yet: the roadmap names that gap. |
| **Corners** | The SIM gate runs every deck at each temperature the project names and with each part at each end of its tolerance. It runs every combination of those ends up to 64 runs, and a worst case for each bound above that. It also runs the Monte Carlo draws the project names. A bound holds at every corner or it does not hold. |
| **Frequency plan** | The SIM gate holds every switching frequency and its harmonics against every resonance a deck measured. |
| **The next step** | `workcenter next <project>` names the one step that is left, its command, and the fix for the first failure. A person or an agent of any size follows the same path. |
| **Skills** | Procedures for each kind of step, as Markdown files. |
| **Fixture boards** | The tests. Each passes everything or fails 1 named gate. |

## How it works

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="site/media/diagram-dark.png">
  <img alt="design.py, then workcenter design, then a KiCad project, then workcenter gates, then the 4 gates ERC, DRC, SIM and EXPORT, then GREEN, then build/fab. Below: the engines KiCad 10, ngspice and FreeRouting." src="site/media/diagram.png">
</picture>

A design file becomes a KiCad project. The 4 gates judge the project in
order and stop at the first red. The last line of a run is the verdict:
GREEN, RED or SKIPPED. The fabrication outputs of a GREEN board are in
`build/fab/`.

## Install

You can hand Via's install to your coding agent: Claude Code, Codex, Cursor, Copilot, Gemini CLI or
any other. Paste this to it:

```text
Set up Via on this computer for me.
Read https://raw.githubusercontent.com/reagent-systems/via/main/INSTALL.md and follow it step by step.
If you cannot fetch it, clone https://github.com/reagent-systems/via and read INSTALL.md there.
Ask me before any command that needs sudo, an administrator, a restart, or a large download.
Stop when its "Done when" holds, and show me the last lines of each check.
If a step fails twice, stop and tell me what it printed.
```

By hand, [INSTALL.md](INSTALL.md) has every step, its check, and what to do when it fails. Each
installer runs from a clone of Via (`git clone https://github.com/reagent-systems/via`):

| Computer | Command | State |
|---|---|---|
| Linux, Ubuntu 24.04 | `sudo ./install.sh` | Proven on GitHub's runners (ubuntu-24.04). |
| macOS, Apple Silicon | `./install-macos.sh` | Proven on GitHub's runners (macos-latest, arm64) by run 46084159219 (2026-11-27): it installed, and the smoke passed all 8 steps, 868 of its 950 tests passed and none failed, and again by run 46089464718 (2026-11-28): 878 of 960 passed, none failed (`ee-agent-kit/CI.md`, "Windows and macOS"). On macOS 12 to 14, Homebrew is not supported and builds Python and ngspice from source, which is slow and may fail. |
| macOS, Intel | `./install-macos.sh` | Best effort: no CI job runs on an Intel Mac. It needs a Homebrew already installed: Homebrew's installer refuses an Intel Mac. On macOS 12 to 14, Homebrew is not supported and builds Python and ngspice from source, which is slow and may fail. |
| Windows 10 or 11, native (x64) | `powershell -NoProfile -ExecutionPolicy Bypass -File install.ps1` | Proven on GitHub's runners (windows-latest) by run 46093588252 (2026-11-28): install.ps1 installed, and the smoke passed all 8 steps through the installed `workcenter.cmd`, 788 of its 963 tests passed and none failed (`ee-agent-kit/CI.md`, "Windows and macOS"). That run left 99 tests that need kicad-cli or ngspice not judged, by marks that looked on `PATH` alone; the marks now ask where Via finds them. The next run, 46105129254, judged them: 8 of its 968 tests failed on Windows (and 1 on macOS), on causes fixed since and not yet run there. Its 3 earlier runs (46067841222, 46084159219, 46089464718) failed 84, 12 and 1 tests, on causes fixed since. |
| Windows 10 or 11, WSL2 | `wsl --install -d Ubuntu-24.04` as an administrator, a restart, then the Ubuntu row inside Ubuntu | Proven on GitHub's runners (an experimental leg on windows-latest) by run 46084159219 (2026-11-27): `wsl --install` worked with no restart, install.sh ran, and the smoke passed all 8 steps, 947 of its 950 tests passed and none failed; again by run 46089464718 (2026-11-28): 957 of 960 passed, none failed. |
| Docker, on any of them | `docker run --rm ghcr.io/reagent-systems/via:main` | Not proven, and no GitHub runner can prove it on macOS or Windows (Docker Desktop). The image build runs the gates in it on Linux, amd64 and arm64. Today ghcr.io refuses an anonymous pull of it; `ghcr.io/thyfriendlyfox/via:main`, older, answers one. |

Install is done when `workcenter doctor` says `ok`, the gates say GREEN on
`tests/boards/pass-first-design`, and RED on `tests/boards/fail-drc-clearance`: lines 2 to 4 of
the quick start below.

## Quick start

```sh
sudo ./install.sh     # Ubuntu 24.04: KiCad 10, ngspice, Java 21, FreeRouting, Tracewright
workcenter doctor     # each engine's status; ok when nothing is absent
workcenter gates tests/boards/pass-first-design     # GREEN
workcenter gates tests/boards/fail-drc-clearance    # red at DRC, on purpose
workcenter next tests/boards/fail-drc-clearance     # the one next step: the fix
workcenter sim tests/boards/fail-sim-corner         # red at its corners, on purpose
workcenter sim tests/boards/fail-freq-overlap       # red on the frequency plan
```

On your own computer the install has no time limit: a slow line finishes, and apt gives up a stalled file by itself; to set one, pass it through sudo with env (`sudo env APT_DOWNLOAD_TIMEOUT=900 ./install.sh`). CI sets `APT_UPDATE_TIMEOUT=120 APT_DOWNLOAD_TIMEOUT=570`, so a stall ends with apt's own line before the job's limit. Run the script as a file, not through a pipe or `bash <(...)`.

Output goes to `<project>/build/`: `erc.json`, `drc.json`, `sim/`,
`fab/` (gerbers, drill, BOM, schematic PDF), `gates.json`.

A first board starts in a folder of its own outside this checkout:

```sh
workcenter new ~/divider                         # design.py from the template, .gitignore, .gitattributes, README.md, claims.json, parts.csv, library/sources.csv
workcenter next ~/divider                        # the one next step: here, the design
workcenter design ~/divider/design.py --route    # the KiCad project, routed (router: auto took FreeRouting 1.9.0 first: ...)
workcenter gates ~/divider                       # GREEN with 1 warning: no part has its maker's number yet, and SIM has no deck to run
```

`workcenter next ~/divider` then names each step to `gates --strict` GREEN: a row in `parts.csv` for each
line of the parts list, with the maker's part number (the `procurement` skill).

The router is `auto` unless `--router` names one: FreeRouting first, Tracewright where FreeRouting leaves
a connection open or the board is dense, and its `router:` line says which ran and why. A route that
leaves the board it would write over worse (more connections open, or as many and more DRC errors) is not
kept.

[`.claude/skills/board-design/SKILL.md`](.claude/skills/board-design/SKILL.md)
has the procedure from a spec to a GREEN board.

## Commands

`workcenter --help` describes each command, and
`workcenter <command> --help` lists its flags.
[`ee-agent-kit/docs/CONFIGURATION.md`](ee-agent-kit/docs/CONFIGURATION.md)
has every flag.

<details>
<summary>The 51 commands</summary>

| Command | What |
|---|---|
| `doctor` | Report each engine's status. |
| `next` | Name the one next step for a project. |
| `new` | Start a board project in a folder: the template's design file under the folder's name, `.gitignore`, `.gitattributes` (`* -text`), a `README.md` that says the board has not been built, `claims.json`, `parts.csv` and `library/sources.csv` with their headers. Refuses a folder that holds a design. `--empty` makes the folder alone; `--deck <template>` copies a template deck and its bounds into `sim/`. |
| `chip` | A chip project, from RTL to a GDSII layout: `chip init`, `chip gates`, 1 command for each of its 10 gates, and `chip render` for a picture of the layout. Tests hold all 10 gates. The acceptance design, an 8-bit processor of 760 cells on the sky130A process, is GREEN with `--strict` in under 4 minutes. |
| `design` | Build a design file into a KiCad project; `--route` routes it (`--router auto`, the default, picks the router by the board and says why, and a route that leaves the board worse than it was is not kept); `--check` compares; `--rules-only` writes the copied fab rule file again and nothing else. |
| `lock` | Keep the places of parts, and nets' copper, as the board file holds them now, a board edited by hand in KiCad too, in `design.lock.json` beside the design file; every later `design` holds them, or stops and says why. A place that breaks a DRC rule is refused with the rule. |
| `unlock` | Take locks out of `design.lock.json`: the design places those parts again. |
| `diff` | What changed on a board since a commit, or from another board file (`--against`): parts, values, places, each net's tracks with length and width before and after, vias, zones, renamed nets. Text, JSON, Markdown and a picture with the changes marked. No gate. |
| `erc`, `drc`, `sim`, `export` | One gate, alone. |
| `gates` | The 4 gates in order; the last line is the verdict. |
| `review` | A KiCad project drawn by hand, with no design file, held to every gate. It proposes the facts the board does not state in `build/review/proposal.json`; `--accept` writes what you corrected into `ratings.json` and `board-rules.json`. 1 report of findings, each with its rule, source, measured value and place on the board. |
| `check` | The quick loop between 2 gate runs, and no gate: generate the project from its design file, route it, and run ERC, DRC with the legend, and SIM as written with no corner. A stage runs only when a file it reads changed since its last pass. 1 line per stage, and a failed stage's first problems with the net or the part and the place. Its last line says that only `gates` gives a verdict. |
| `finish` | What a finished version needs, on a board whose gates pass: `gates --report`, `costs`, `pictures`, `sources`, `verify`, then `docs`, the steps of 2 boards at once and the steps of 1 board one after the other. 1 table of what ran, its seconds and what failed, and a list of what a person must still do. A step the project is not set up for is named `not set up`. |
| `verify` | Check a verification package against a fresh run; say whether the requirements are met. |
| `claims` | Hold what a project's README says to a check: each sentence that promises something (isolated, protected, tested) and each number with a unit needs an entry of `claims.json`, whose evidence runs again. `gates --strict` is red while 1 is open. |
| `ratings` | Hold a schematic to its parts' ratings: each pin's voltage limits, each part's derating by a named standard, each regulator's output, load and support parts. Every limit names its document, and a pack's rule and a pin's limit their page. |
| `references` | The index of the standards, notes, datasheets, reports, web pages, papers and books the rules and the code cite, each held by the SHA256 of its copy, a web page by the values read from it: `fetch` gets each once under Via's own name into a folder outside the repository, `check` judges a file a person downloaded, `rules` fails a rule or a tool's `CITES` whose document the index lacks. |
| `measure` | Write the plan of measurements for a built board: for each sim bound the pad to probe, the reference pad, the instrument, the span the reading must fall in and the predicted value, as written and over the corners. |
| `measured` | Hold a built board's bench readings (`measurements.csv`, which `--template` writes for a person to fill) to a fresh SIM run: each reading inside the corners' envelope, inside the bound with the model off, or outside the bound. Writes `measured.json` and `build/measure/measured.md`; with no reading it says nothing was measured. |
| `bringup` | Write the first power-on checklist of a built board: the order its rails rise in, the bench supply's current limit at each step, the pad to probe each rail at, the span to expect, when to stop and what a wrong reading means. |
| `now` | The work card of 1 piece of work in progress: its `**Status:**` line for the project board (Todo, In progress or Done), its branch and last commit, what is done now, the last health gate, what it waits for and what is left. 1 issue's body per piece of work, titled `Work card: ...` and rewritten in place; `--write` puts it on the `status` branch for a host without GitHub. |
| `standards` | List each requirement of the product kind `product.json` names, from free documents, as held by a gate, held by a named test of the verification package, or not held, with the document and clause. A list, not a certificate. |
| `feasible` | Say whether a product can exist before any design work: its power, runtime, size, data rates and temperatures against limits that each name their document and page. INFEASIBLE comes with the shortfall and ranked relaxations. |
| `decisions` | List what the last `workcenter design` chose (parts, block values, places, the router, track widths, vias, rules set aside), each with its reason, its source and what it did not take, from `build/decisions.json`; `--part`, `--net`, `--stage`, `--id` and `--no-source` filter. A choice with no source is marked and counted. |
| `timings` | Print each command's and each stage's runs, failed runs, total, mean and longest seconds from the timing logs (`build/timings.jsonl`, 1 line per command) at and under a folder. `WORKCENTER_TIMINGS=off` writes no log. |
| `image` | The content tag of the toolchain's files (`Dockerfile`, `install.sh`, `requirements.txt`) at a commit, the name of the image of that tag, and in the image the record of its build: tag, commit, machine, the tools' versions. Runs no engine. |
| `mcp` | An MCP server on stdio (revision 2025-11-25) for a host that is not Claude Code: `doctor`, `gates`, `erc`, `drc`, `sim`, `export` and `autoroute` as tools, each running its command and answering its lines and exit code. Every path a call names must lie inside the folder the server was given. Writes only MCP messages to stdout. |
| `legend` | Hold every text printed on a board to its fab's least height and stroke and to no overlap, no hidden or stray designator and 2 directions a side, from the board file; `--place OUT` writes a copy with each designator placed. |
| `highspeed` | Hold the fast pairs that `interfaces.json` names to their interface's document: the width a cross-section solver gives for its impedance on the board's stackup at the gap the tracks have, the gap, the length, the skew within a pair, the vias, and an unbroken ground plane above and below; write the same limits as KiCad rules. |
| `copper` | Hold a routed board's power nets to a greatest voltage drop and current density on their own copper and in each via's barrel, and the board to a greatest temperature from its parts' heat; draw each as a picture. Every constant names its document; every limit is the project's. |
| `fields` | Simulate the critical nets `fields.json` names with openEMS, from the board file, and hold impedance, loss and coupling to their limits. |
| `bench` | Route design files with each router and compare: time, share joined, DRC errors, commands, bytes read. |
| `autoroute` | Route a hand-drawn board headless with `--apply`: the `.kicad_pcb` is read, routed by FreeRouting and written in place, then checked by DRC. Without `--apply`, write FreeRouting's session file for a DSN exported from KiCad. |
| `inspect` | Read a routed board: `map`, `list`, `probe`, `net`, `islands`, `resistance`, `crossed`, `holes`, `isolation`. |
| `placement` | Run a kistack placement check on a board. |
| `render`, `pictures` | Images of the schematic, the board, every layer; turning GIFs; assembly scenes. |
| `procure`, `costs` | Price a board's parts; price every board of every version. |
| `stock` | Search each parts line's stock, price breaks and lifecycle live, before routing, with no key needed: an official API where its key is set, and JLCPCB's parts library with none. `stock.json` keeps each answer and the verdicts on the user's machine, and `--judge` reads it with no network. An approved alternate counts. |
| `sources`, `fetch`, `curve` | Check each part's datasheet and model; fetch one, or keep one a person downloaded, and refuse a web page saved as a PDF; read a curve from a PDF. |
| `mutate` | Prove a firmware's host tests can fail. |
| `ci` | Replay a repository's GitHub workflow here. |
| `docs`, `version`, `diagram` | A version's contents page and datasheets; a new version folder; a block diagram. |

</details>

## Where it runs

**A Claude Code cloud environment.** The environment carries the
software; the project's repository carries the board. Create an environment
whose setup script is the 3 lines in
[`environment/setup.sh`](environment/setup.sh), with the network hosts from
[`environment/README.md`](environment/README.md). Open any project's
repository in it. Attach this repository as a second repository when its
skills should load.

**Another agent host.** `AGENTS.md` at the root is the entry for a host
that does not read `CLAUDE.md`; the 2 files are the same text. Every
procedure is a Markdown file under `.claude/skills/`, and every check is a
command. `workcenter next <project>` gives the step, and `make verify`
the repository's health.

**A Docker image.** With Docker instead of installing (amd64 or arm64; no openEMS on arm64):
`docker run --rm --user "$(id -u):$(id -g)" -v "$PWD":/work ghcr.io/reagent-systems/via:main workcenter gates .`.
The files the gates write belong to you. The image holds the toolchain install.sh installs and Via, without the example boards and the site; `.github/workflows/image.yml` builds it on Ubuntu 24.04 and publishes it from `main`, a release's tag, each Monday and by hand. Pin a toolchain by its digest from the `Image` workflow's summary. The package is named `via`. The repository moved to `reagent-systems` on 2026-11-24, and the image moves with it: `ghcr.io/reagent-systems/via` is made by the first image build from the moved repository, and is public once the owner makes it so (`ee-agent-kit/CI.md`). Until then, `ghcr.io/thyfriendlyfox/via:main` holds the last image built before the move. The images built before the first release went to an older package, `ee-workcenter`, which is no longer updated.

### Run Via from its container

The image built from `main` has the tag `main`. A release's image gets the release's tag when that tag
is pushed; none has been pushed yet. Today ghcr.io refuses an anonymous pull of
`ghcr.io/reagent-systems/via`; `ghcr.io/thyfriendlyfox/via:main`, older, answers one.
It mounts your project on `/work`, its working folder.

Pull the image:

```sh
docker pull ghcr.io/reagent-systems/via:main
```

Run the gates on the project in the current folder, on Linux or macOS in a POSIX shell:

```sh
docker run --rm --user "$(id -u):$(id -g)" -v "$PWD":/work ghcr.io/reagent-systems/via:main workcenter gates .
```

On Windows, in PowerShell:

```powershell
docker run --rm -v "${PWD}:/work" ghcr.io/reagent-systems/via:main workcenter gates .
```

On Windows, in cmd.exe:

```bat
docker run --rm -v "%cd%:/work" ghcr.io/reagent-systems/via:main workcenter gates .
```

- On Linux, `--user` makes the files the gates write yours; the image's build checks this with the same command.
- With no command, the image runs `workcenter doctor`.
- Once the owner makes the package public, a pull needs no login.
- On arm64 (an Apple Silicon Mac, a Windows on Arm PC) the image has no openEMS; `--platform linux/amd64` runs the amd64 image, with openEMS, under emulation.
- Docker Desktop on Windows and macOS runs Linux containers, and this image is a Linux image (Ubuntu 24.04).
- The chip engines are not in the image; `sudo ./install.sh --chip` installs them on Ubuntu 24.04.
- The image build runs the Linux command on Linux, on amd64 and arm64. No GitHub runner runs Docker Desktop, so on Windows and macOS these commands are proven only by a person's run; none is recorded yet.

A board repository gets the gates on every pull request from 1 workflow that calls `reagent-systems/via/.github/workflows/board-gates.yml@main`: 1 job per project folder, the gates table in the job's summary, a red check on RED, SKIPPED, or a project with no board to judge. It runs in Via's public image, and installs with install.sh where the registry holds no image of that toolchain. The `board-ci` skill holds the caller.

## The website

`site/` is the project's website: a home page with real runs of the
commands, drawings of what each gate catches and the board above, and a
page for each example, written by `site/examples.py` from the example's
README, its `TIMELINE.md` and its board. It is live at <https://via.computer>.
`python3 -m http.server 8000 --directory site` serves it at
http://localhost:8000. Vercel deploys a push that changes `site/`: `main`
to production, any other branch to a preview.
The guide's install pages, `/guide/macos` and `/guide/windows`, are written by
`site/guide.py` from `INSTALL.md`, the installers and `toolchain/desktop.json`.
[`site/README.md`](site/README.md) has the commands, the files and how the
images are drawn.

## Repository map

<details>
<summary>Each path and what it holds</summary>

| Path | What |
|---|---|
| `install.sh` | The only source of the toolchain on Linux (Ubuntu 24.04, and the image). |
| `install-macos.sh`, `install.ps1`, `workcenter.cmd`, `toolchain/desktop.json` | The toolchain on macOS (`install-macos.sh`) and on Windows (`install.ps1`, which puts `workcenter.cmd` on the user's PATH), for 1 user each; `toolchain/desktop.json` pins every download of both by its SHA256. Neither has run on its system yet. |
| `INSTALL.md` | The install on every computer, step by step with a check each, for a person and their coding agent. |
| `.gitattributes` | `* -text`: Git converts no line end, so a Windows checkout holds a Linux checkout's bytes. |
| `Makefile`, `verify/` | `make verify`: the repository's health gate, one command, run by CI's `full` job; `make check`: the fast checks before a push to a work branch, with `make kit`, the gate's kit checks alone; `verify/testshards.py` runs its tests in shards side by side by `verify/shards.csv` (`verify/README.md`). |
| `tools/workcenter` | The CLI and the gates. Standard library only. |
| `tools/kicadgen.py` | Design a board in Python from the KiCad libraries; writes the KiCad project and routes it headless. |
| `tools/kicadchild.py` | The pour stitching of `design`, run as a child process under KiCad's own Python (`hostos.kicad_python()`), with a JSON request in and a JSON answer out: on macOS and Windows only that Python imports pcbnew. The child's half is standard library and pcbnew only, valid Python 3.9. |
| `tools/busaddr.py` | No 2 parts at 1 I2C address, on 1 chip select or driving 1 net, from the schematic's netlist and the address tables of `rules/buses/`. Read by the ERC gate. |
| `tools/simcorners.py`, `tools/freqplan.py`, `tools/thermal.py`, `tools/simneeds.py` | The corners a deck runs at; the frequency plan; each part's junction temperature at every run; the decks the schematic asks for. Read by the SIM gate. |
| `tools/signals.py` | Signals that cross where they must and do not where they must not: UART, SPI, I2C with its pull-ups, USB, pairs, crystals. Read by the ERC gate; what no file says, a project's `pins.json` states under "swapped-signals". Rule data in `rules/signals/`. Standard library only. |
| `tools/logiclevels.py` | Each output's high and low, held to what the input it drives reads, from the levels of `rules/logic/levels.json` and a project's own `library/logic/`: the ERC gate's `logic-levels` lines. Standard library only. |
| `tools/pinsfile.py` | `pins.json`, the 1 file a project states in what its schematic cannot say of its pins: 1 part for each of the 7 checks of what nobody declares, and the 1 export of the netlist they read. Standard library only. |
| `tools/partdata.py` | The makers' data of a deck's capacitors and inductors: picks each curve from the part's facts when its maker's file has its row in `library/sources.csv`, and rewrites the deck's part as ngspice's behavioural element on it. Standard library only; the SIM gate runs it. |
| `tools/guide.py` | `workcenter next`: the one next step and the fix for each kind of failure. |
| `tools/newboard.py` | `workcenter new`: a board project from `templates/project/`, with the headers of the parts file and of `library/sources.csv`; `--empty` and `--deck`, the steps `next` names. Standard library only. |
| `tools/enginelock.py` | The engine lock: long `workcenter` commands take turns on 1 machine in the order they came, and `make verify` holds it for the whole gate; `hold`, `held` and `state` on its own command line. Standard library only. |
| `tools/clock.py` | The day and the time a command runs at: 1 reading at its start, pinned by `SOURCE_DATE_EPOCH`; the machine's day for a price's age and the machine's clock for the engine lock; and the reader of a file's calls of the clock that 2 tests hold the tools and the test files to. Standard library only. |
| `tools/hostos.py` | What differs between Linux, macOS and Windows: the root and lock folders, the venv's and KiCad's Python, the kicad-cli and ngspice to try, KiCad's library folders, Java's AWT library, ending a process tree, the stop signals, and writes with LF line ends. On Linux each is today's value. The CLI, the engine lock, the routers, the MCP server, the generator's writes, `next` and the test runner use it; the macOS and Windows values are not confirmed in a run. Standard library only. |
| `tools/ratings.py` | `workcenter ratings`: the voltage span of each net, the facts of each part, and each stress against its limit. Standard library only. |
| `tools/stockopen.py` | `workcenter stock`'s sources that need no key (pcbparts.dev's list of JLCPCB's parts library, the jlcparts index, JLCPCB's own count, Mouser through pcbparts.dev) and the machine's cache of them. Standard library only. |
| `tools/stock.py` | `workcenter stock`: the sources (Digi-Key, Mouser, LCSC, Nexar), the live search, the record `stock.json`, an alternate's approval and the judgement `gates` and `next` read. Standard library only. |
| `tools/blocks.py` | Circuit blocks a design file adds in 1 call, each written from its maker's note: `blocks.buck`, a buck regulator by TI SLVA477C, and the entry points of the other blocks; their numbers in `rules/blocks/`. |
| `tools/blocks_usbc.py` | `blocks.usbc`: a USB Type-C receptacle as a sink, by USB Type-C R2.5 and USB 2.0. |
| `tools/blocks_i2c.py` | `blocks.i2c`: the 2 pull-ups of an I2C bus by TI SLVA689A, each device on the bus held to its facts. |
| `tools/blocks_charger.py` | `blocks.charger`: a BQ21040 charger for 1 lithium cell with a BQ29700 protector, by their datasheets. |
| `tools/blocks_mcu.py` | `blocks.mcu`: an MSP430FR5720 with its crystal and decoupling, by TI SLAA322D. |
| `tools/blocks_battery.py` | The blocks of a small battery product: `blocks.protect`, `blocks.shunt`, `blocks.switch`, `blocks.ntc`, `blocks.guard`, `blocks.swd`, `blocks.sensor` and `blocks.display`, each with its placement rules and net classes; their numbers in `rules/blocks/battery.json`. |
| `tools/blockcalc.py` | The sums a block makes, as plain functions: a divider, a shunt, an LDO's dropout and junction, a capacitor, a buck's output capacitor, a fuse, an NTC's table, an RC corner, a pull-up; each returns the standard value, its error and the formula's source. |
| `tools/blocks_ldo.py` | `blocks.ldo`: a fixed-output linear regulator and its 2 capacitors, by TI SLVA079 and the TLV755P datasheet. |
| `tools/fabfiles.py`, `tools/panel.py` | EXPORT's files read back against the board: the placement file, the assembly pages, IPC-2581 and the panel. `panel.py` runs KiKit's panelization under `KIKIT_PYTHON`. |
| `tools/bomcheck.py` | EXPORT's parts list held to the schematic, the board and the placement file, each part number read by its maker's own rule (`rules/bom/`). Standard library only. |
| `tools/measureplan.py` | `workcenter measure`: the plan of measurements from the decks' bounds and the board's nets. Standard library only. |
| `tools/measured.py` | `workcenter measured`: a built board's bench readings (`measurements.csv`, from `--template`) held to the decks' corners and bounds, and the record of both, `measured.json`. Standard library only. |
| `tools/bringup.py` | `workcenter bringup`: the first power-on checklist, and the record `gates` adds for a rail no probe can reach. Standard library only. |
| `tools/now.py` | `workcenter now`: the work card of 1 piece of work, and `record`, which `verify/verify.sh` runs on exit to leave the gate's verdict in `build/verify.json`. Standard library only. |
| `tools/board.py`, `.github/workflows/board.yml` | The workflow Board: each issue titled `Work card: ...` stands on the owner's project board in the column its `**Status:**` line names, and a closed card is Done. Once a day and by hand (`--all`) it walks every card and puts right the ones that stand wrong. Standard library only; it needs the repository secret `BOARD_TOKEN`. |
| `tools/firmwarepins.py` | A part of the ERC gate: the firmware's pin map against the netlist, and each pin's function against the maker's table in `rules/firmware/`. Standard library only. |
| `tools/highspeed.py` | `workcenter highspeed`: the board's stackup, its fast pairs' widths, gaps, lengths, skew, vias and planes against `rules/interfaces/`, and the KiCad rules file. Standard library only. |
| `tools/returnpaths.py` | The return path check of the DRC gate: finds the fast nets (clocks, clocked data, USB and serial pairs, oscillator outputs, switching nodes, low-side gates) by their pins and holds each to an unbroken ground plane and to a ground via where it changes planes, by `rules/returns/fast-nets.json`. Standard library only. |
| `tools/copperdefects.py` | The check copper-defects of the DRC gate: acute track junctions, stubs, dangling vias, floating copper, empty pours, slivers and mask webs, read from the board file with KiCad's `pcbnew` in a child process. |
| `tools/antennas.py` | The antenna check of the DRC gate: each radio module's, chip antenna's and coaxial connector's keep-out of copper, parts and board, its pins and its feed, held to the maker's drawing in `rules/antennas/parts.json` or to the project's `antennas.json`. Standard library only. |
| `tools/floating_inputs.py` | The ERC gate's check that every input has a level while its driver is off, in reset, unplugged or not fitted. Standard library only. |
| `tools/powerup.py` | The level each reset, boot-mode, strapping and enable pin takes while the board powers up, from the netlist, held to its part's document (`rules/power-up.json`): the ERC gate's `power-up-state` lines. Standard library only. |
| `tools/legend.py` | The legend check and the designator placer: `workcenter legend`, the DRC gate's legend lines, `Design.place_designators`. Standard library only. |
| `tools/boarddiff.py` | `workcenter diff`: 2 states of a board compared by meaning, from the board files alone, and the picture of what changed. Standard library only. |
| `tools/holes.py` | The hole check: the DRC gate's `hole` lines and `workcenter inspect holes`, every hole's distance to copper on each layer against `rules/holes.json`, and each hole a screw goes through against the project's `mounting.json`. Standard library only; `tools/kicadchild.py` reads the board. |
| `tools/edgeparts.py` | The DRC gate's `edge-hole` lines, and EXPORT's of the panel: copper and parts too near the board's edge, a V-cut or a mouse bite, and a ceramic capacitor near a screw hole, by the limits of `rules/edge-hole-parts.json`. A body over the edge is `tools/partclearance.py`'s. Standard library only. |
| `tools/solderability.py` | Whether each pad can be soldered: thermal relief on plated pins, equal copper on a chip's 2 pads, the stencil's openings, no open via in a soldered pad. Read by the DRC gate. Rule data in `rules/solderability.json`. Standard library only. |
| `tools/partclearance.py` | The DRC gate's `part-clearance` lines: a body over the edge, in another body or in a plug's way, a lead under a part on the other side, and heights against the space `mechanical.json` states. It reads a connector and its mating side as `tools/access.py` does. Standard library only. |
| `tools/access.py` | The DRC gate's `access` lines: each port, card slot, terminal block, button, light and display where its user reaches it, and the 1 reading of what a connector is and which side its plug comes from (`rules/access.json`: words, no limit). Standard library only. |
| `tools/mechfile.py` | `mechanical.json`, the 1 file a project states in what its board cannot say of its build, 1 part for each mechanical check of the DRC gate under the check's id; the 1 parse of the board those checks share, the 1 reading of a part's body and the 1 table of documented plugs. Standard library only. |
| `tools/polarity.py` | The orientation marks: every part that fits its pads 2 ways round shows pin 1, its + or its cathode on the silkscreen or the assembly drawing, at the right pad, and its rotation 0 is one an assembler states. The DRC gate's `polarity` lines; alone, `python3 tools/polarity.py <project>`. Standard library only. |
| `tools/fiducials.py` | The DRC gate's and EXPORT's assembly lines: the fiducial marks, edge rails and tooling holes of a board or its panel, held to what the assembler named in `mechanical.json` publishes (`rules/assembly/`). Standard library only. |
| `tools/documents.py` | Whether a `source` names a document of `rules/references/index.json` or of the project's `library/sources.csv`: asked by the hole check, the isolation check and `workcenter claims`. Standard library only. |
| `tools/isolation.py` | The isolation check: the DRC gate's `isolation` and `shell` lines and `workcenter inspect isolation`. The barriers of `mounting.json` measured on every copper layer and each part across them named; copper bare under a metal shell. Standard library only; `tools/kicadchild.py` reads the board. |
| `tools/holesheet.py` | A board's holes drawn: the isolation sheets of `render` and `pictures`, and `fab/hole-drawing.pdf`, which EXPORT writes and reads back. Standard library only; `tools/kicadchild.py` gives the shapes. |
| `tools/claims.py` | `workcenter claims`: the sentences and numbers of a project's README and linked documents, found by the words of `rules/claims.json`, each held to the evidence `claims.json` names. Standard library only. |
| `tools/placer.py` | Parts placed by rules in a design file (`placer.place(d, rules)`): fixed parts, edges, sides, groups, `near` and decoupling rules, parts keep-outs; no courtyard overlap, the shortest airwire, the same board on every run, and 1 `place:` line from `workcenter design` for each rule that does not hold. Standard library only. |
| `tools/layoutlock.py` | The layout locks: `workcenter lock` and `unlock`, the hooks in `Design.add`, `kicadgen.load_design` and `placer.place`, and the judge of a lock a design can no longer keep. Standard library only. |
| `tools/image.py` | `workcenter image` and the image's own command line: the content tag of the toolchain's files, where CI's `full` job runs (`decide`), the record the Dockerfile writes (`record`), the check inside CI (`check`). Standard library only. |
| `tools/mcpserver.py` | `workcenter mcp`: the MCP server on stdio. Each tool call runs `tools/workcenter` as a child; the reader answers `ping` and a cancel while a gate runs. Standard library only. |
| `tools/xsection.py` | The cross-section solver: a track's or a pair's impedance and eps_eff on a layer stack, and the width for a target. Needs numpy; `workcenter highspeed` runs it under the venv. |
| `tools/copper.py` | `workcenter copper`: the board's copper on a grid, each cell weighted by its copper, the drop and the heat by conjugate gradients, the pictures and the report. Runs under the venv's Python (numpy, pcbnew, Pillow). |
| `tools/fields.py` | `workcenter fields`: the model of a board's critical nets from its board file, the mesh, the ports, openEMS run as its own program, and the limits held. Standard library only. |
| `tools/routebench.py` | `workcenter bench`: the routing benchmark and the router each board takes. Standard library only. |
| `tools/dsnbench.py` | `workcenter bench --contestants`: several routers on 1 DSN per board, each session read back and judged by KiCad's DRC into `dsnbench.md`. Standard library and `tools/kicadgen.py`. |
| `tools/routers.py` | The routers behind `workcenter design --route` and `bench`: FreeRouting 1.9.0 and 2.6.0, which route a Specctra DSN, and Tracewright, which routes a copy of the board file; each with its presence, version and command line, and `--router auto`'s choice between them, every command's default. Standard library only. |
| `tools/boardroute.py` | `workcenter autoroute --apply`: a hand-drawn `.kicad_pcb` and its `.kicad_pro` read into kicadgen's DSN writer, the route written back into the board file in place (a kept track or via byte for byte). Standard library and `tools/kicadgen.py`. |
| `tools/boardrules.py` | `workcenter drc` with a `board-rules.json`: a board held to a standard's rule pack, each gap to its nets' voltage and each track's width to its net's current; each net's vias to its current, against the wall `board-rules.json` states (`via_wall` or `hdi`). Standard library only. |
| `tools/landpattern.py` | The check `footprint-drawing` of the DRC gate: every part's pads held to its maker's package drawing (`rules/footprint-drawing.json`, the project's `library/packages/*.json`) by the joints of ECSS-Q-ST-70-61C. Standard library only. |
| `tools/layoutrules.py` | `workcenter drc` with layout packs under `layout` in `board-rules.json`: ESD at each connector that leaves the device (TI SLVA680A) and power and ground traces at most 3:1 on a 2-layer board (TI SZZA009), measured along the copper. Standard library only. |
| `tools/crystal_layout.py` | `workcenter drc`, on every board: a crystal's wires, load capacitors, ground, start margin and drive level, held to the makers' documents in `rules/crystal-layout.json`; what no file says stands in the project's `crystals.json`. Standard library only. |
| `tools/creepage.py` | `workcenter drc` with `creepage` in `board-rules.json`: clearance and creepage between each pair of nets on F.Cu and B.Cu, held to the voltage between them by a creepage pack (MIL-HDBK-454C table 69-I, TI SLUP419). Standard library only. |
| `tools/review.py` | `workcenter review`: every gate on a hand-drawn project, each violation and each line of a gate as 1 finding with its rule, source, measured value and place. Standard library only. |
| `tools/reviewintake.py` | The intake of `workcenter review`: ground and power nets, connectors, ESD protectors and regulators proposed from the netlist, the board and the facts files, and the 2 files `--accept` writes. Standard library only. |
| `tools/decoupling.py` | The DRC gate's `decoupling` lines: every supply pin has its own capacitor to its part's ground, near it along the copper (TI SCBA007A, SZZA009, SPRABV2). Standard library only. |
| `tools/debugaccess.py` | `workcenter drc` on every board, the check `debug-access`: each programmable part has a whole way in (SWD, a bootloader, ICSP, ISP, UPDI, Spy-Bi-Wire, JTAG) at a connector or bare test pads, with no load its maker's document rules out, and each supply rail has a place a probe reaches; `pins.json`, under "debug-access", states what the files cannot say. Standard library only. |
| `tools/powerfile.py` | `power.json`, the 1 file a project states in what its board cannot say of its power, 1 part for each of the 4 checks below under the check's id; and the 1 netlist export the 3 of them in ERC read. Standard library only. |
| `tools/powerentry.py` | `workcenter erc`, `input-protection`: each place power enters the board, found from the netlist, held to `rules/power/entry.json`: something against a reversed source, a fuse or a limit, and a clamp where the source is over 5.5 V. Standard library only. |
| `tools/powerseq.py` | `workcenter erc`, `power-sequence`: the order the supplies come up in and the charge a source, a fuse and a load switch meet at switch-on, held to `rules/power/power-sequence.json`. Standard library only. |
| `tools/battery.py` | `workcenter erc`, `battery-safety`: every cell held to a hardware cut-off, an interrupter, its polarity and its charger's limits, by `rules/battery/limits.json`. Standard library only. |
| `tools/currentpaths.py` | `workcenter drc`, `current-paths`: every supply's path found from the board, its tracks, vias, pours and connector contacts held to the current of the loads beyond them (`rules/copper/current-paths.json`). Standard library only. |
| `tools/standards.py` | `workcenter standards`: each requirement of the product kind `product.json` names, from `rules/products/`, as held by a gate, held by a named test, or not held. Standard library only. |
| `tools/feasible.py` | `workcenter feasible`: a spec against `rules/feasibility/limits.json`, and the relaxations of `rules/feasibility/relaxations.json`, each judged again before it is offered. Standard library only. |
| `tools/quickloop.py` | `workcenter check`, the quick loop that runs only the stages whose files changed (`build/check/state.json` holds the hashes), and `workcenter finish`, which starts each command a finished version needs and prints 1 table. Standard library only. |
| `tools/simreuse.py` | The ngspice runs the SIM gate keeps (`build/sim/reuse/`, each under the hash of all it read) and `workcenter verify` takes in place of a second run. Standard library only. |
| `tools/decisions.py` | The decision log a `workcenter design` run writes (`build/decisions.json`), the 1-line notes the blocks, the placer and the generator leave in it, and `workcenter decisions`. Standard library only. |
| `tools/timings.py` | The timing log every command writes when it ends (`build/timings.jsonl`: arguments, start, wall seconds, exit code, stages) and `workcenter timings`, its summary. Standard library only. |
| `tools/references.py` | `workcenter references`: the index of the documents the rules cite, the fetch that asks each URL once, and the check of a downloaded file and of the rules. Standard library only. |
| `tools/chipflow.py` | `workcenter chip`: what the chip gates share. It reads `chip.json`, the constraints and a process table, selects the timing corners, starts the engines and drives the gates to a verdict. |
| `tools/chipfront.py`, `tools/chipback.py`, `tools/chipscripts/` | The chip gates LINT, SIM, SYNTH and GLSIM; the chip gates LAYOUT, STA, DRC, ANTENNA, LVS and EXPORT; the engine scripts the chip gates run. |
| `tools/chipguide.py` | `workcenter next` for a chip project: the one next step, from `chip.json` to a GREEN layout. |
| `tools/inspect_board.py`, `tools/stretch.py` | Read a routed board with KiCad's geometry; grow a design at a cut. |
| `tools/doctools.py`, `tools/scene.py`, `tools/wrlgen.py` | Document commands; assembly scenes; 3D bodies. |
| `tools/pdfcurve.py`, `tools/kistack_board.py` | A PDF page's vector paths; the board reader kistack's checks run on. |
| `tools/harvest.py` | What the projects taught Via, read from the repository: each branch's work that main lacks, the scripts projects wrote for themselves, the mistakes made again; and the roadmap's rated candidates held to their scores. |
| `tools/hooks/` | Claude Code hooks: no `cd` in a command, no test written by a script. |
| `tools/ci/` | `scope.py`: what a change needs, `site`, `fast` or `full`; `diffcomment.py`: the diff of every board a branch changed, as Markdown; the `engine` marker's plugin and its guard; `nightly_issue.py`: what the nightly run does with its `ci-failure` issue. `make scope`, `make verify-site`. |
| `WORKCENTER.md` | The contract a project gets from this workcenter. |
| `AGENTS.md`, `CLAUDE.md` | Where an agent starts. The same text. |
| `.claude/skills/` | `attached-repos`, `autoroute`, `blocks`, `blog-post`, `board-ci`, `board-design`, `board-gates`, `board-loop`, `board-rules`, `bringup`, `charger-block`, `chip-design`, `chip-gates`, `copper`, `design-diff`, `fabrication`, `feasible`, `fields`, `highspeed`, `kistack`, `land`, `layout-lock`, `lead`, `legend`, `mcp`, `now`, `procurement`, `ratings`, `references`, `review`, `simulate`, `standards`, `user-round`, `verification`. |
| `templates/` | A first design file, a version's README and gates report, `corners.json`, `frequency-plan.json`, the verification package. |
| `rules/` | Fabrication houses' limits as KiCad design rules: Sierra Circuits, JLCPCB, PCBWay, OSH Park. `rules/ratings/`: 2 derating standards as packs for `workcenter ratings`, each limit with its table and page. `rules/board/`: ECSS-Q-ST-70-12C Rev.1 as a board rule pack for `workcenter drc`, each limit with its clause, table and page. `rules/copper/`: the 5 constants of `workcenter copper`, each with its document and page. `rules/interfaces/`: the fast interfaces `workcenter highspeed` holds a pair to, each limit with its document, clause and page. `rules/feasibility/`: the limits of USB ports, connectors, cells, data rates and 2 topologies, each with its document and page, the relaxations, and the spec's JSON Schema. `rules/references/`: the index of the 18 documents the rules cite (7 standards, 2 application notes, 9 datasheets), each with its URL and SHA256; no document itself. |
| `tests/` | The tests of the tools. `tests/boards/` holds the fixture boards and what each proves. |
| `examples/` | Example projects made with Via, each in version folders with its own README. |
| `third_party/kistack/` | The vendored kistack skills. |
| `environment/` | Cloud environment setup script and hosts. |
| `Dockerfile`, `.github/workflows/` | The image. `image.yml` builds it for amd64 and arm64. CI on each pull request and push to `main`, a nightly run, the release, stale issues, and Board: each `Work card: ...` issue in the column of the project board its `**Status:**` line names. |
| `requirements.txt`, `pyproject.toml` | The venv's packages for tests and lint; the settings of ruff and pytest. |
| `site/` | The website: 1 static page, its stylesheet, the Open Graph image. `site/media/` holds this file's pictures. |
| `ee-agent-kit/` | How work on this repository is run. Start at `ee-agent-kit/ROUTING.md`. `ee-agent-kit/lead/` holds the lead's tools: `landed.py`, `gate-and-push.sh`, `quiet.py` and 3 example workflow scripts (`ee-agent-kit/lead/README.md`). |

</details>

## Working on this repository

`main` takes no commit that its gate did not pass on that exact commit. The gate is `make verify` for a change `make scope` calls `full`, and `make verify-site` for one it calls `fast`; on GitHub it is the `verdict` check. A pull request merges only when `verdict` is green on its head and the branch holds `main`'s tip, by `gh pr merge <number> --merge --match-head-commit <sha>` (with no CI, run `make verify` on the machine). A push to a work branch needs only `make check`. A change `make scope` calls `fast` may be pushed straight to `main` on `make verify-site`. A change whose every path is under `site/`, which `make scope` calls `site`, passes `make verify-www`: the site's pages, its build and its tests, and none of Via's own tests (the owner's word, 2026-11-28). [`ee-agent-kit/CI.md`](ee-agent-kit/CI.md#where-the-health-gate-runs) shows what runs where.
[`ee-agent-kit/AGENTS.md`](ee-agent-kit/AGENTS.md) is binding;
[`ee-agent-kit/ROADMAP.md`](ee-agent-kit/ROADMAP.md) decides what gets built.
[`ee-agent-kit/CONTRIBUTING.md`](ee-agent-kit/CONTRIBUTING.md) has the rules
for a pull request. [`ee-agent-kit/SECURITY.md`](ee-agent-kit/SECURITY.md)
says how to report a vulnerability.

## Where things stand

[`ee-agent-kit/STATUS.md`](ee-agent-kit/STATUS.md) has each area's state
with its evidence. In short: the gates, the corners, the frequency plan and `workcenter next`
run on the fixture boards in `make verify`. Via's first release is v0.1.0, of 2026-11-19. The
cloud setup script has not run yet. The Docker image is built on GitHub,
and its package is public.

## License

MIT; see [LICENSE](LICENSE). KiCad, ngspice, FreeRouting and Tracewright
(MIT, built from github.com/Huckcity/tracewright by the installers) keep
their own licenses. Inter, the website's font, is under the SIL Open Font
License: [site/fonts/LICENSE](site/fonts/LICENSE).
