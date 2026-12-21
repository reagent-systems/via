# Engines

An engine is the external program a gate runs. Via has 3
engines, the openEMS field solver, and 1 planned. Select an engine's binary with its environment
variable (`docs/CONFIGURATION.md`); the gate that uses it is fixed.

## kicad-cli

KiCad 10's command line. Powers the ERC, DRC, and EXPORT gates and the
DSN export step of autoroute. Headless; needs no display. Installed from
the KiCad PPA by `install.sh`, in a machine or in the container image.

```sh
KICAD_CLI=kicad-cli   # default
```

With `KICAD_CLI` unset, Via looks on PATH first, then where KiCad's install puts the program
(`tools/hostos.py`): on macOS `/Applications/KiCad/KiCad.app/Contents/MacOS/kicad-cli`, on Windows
`bin\kicad-cli.exe` under `%ProgramFiles%\KiCad\10.0`, then under `%LOCALAPPDATA%\Programs\KiCad\10.0`.
On Linux it looks on PATH alone, as before. Where it looked in more than 1 place, the `kicad-cli` row of
`workcenter doctor` names the whole path of the program it found; when none is there, the row says
where it looked. Its `kicad-python` row names the Python that imports KiCad's `pcbnew` (on Linux Via's
venv's, on macOS the one in KiCad's bundle, on Windows `bin\python.exe` of the install), and its
`pcbnew` row asks that Python to import it, as a child process. Both rows are advisory: without pcbnew
the row says why, and `design --route` leaves out stitching and pours. The `symbols` row reads the
install's own `symbols` folder, whatever `KICAD_SYMBOL_DIR` says.

On macOS and Windows, KiCad's Python and library folders are looked for in the install that
`KICAD_CLI` names, then in the default install (`/Applications`, `%ProgramFiles%`,
`%LOCALAPPDATA%\Programs`), not beside a kicad-cli found on PATH. With KiCad in another place, set
`KICAD_CLI` to the whole path of its kicad-cli. None of the macOS or Windows paths has been seen in a
run on those systems.

Reports are JSON (`--format json`). Exit code 5 with
`--exit-code-violations` means "ran, found violations"; the CLI parses
the report rather than trusting the code.

## ngspice

Batch SPICE simulator. Powers the SIM gate. Runs `sim/*.cir` decks with
`ngspice -b -o <log>`; the gate parses `name = value` lines that the
deck's `.control` block prints. Installed from the Ubuntu archive.

```sh
NGSPICE=ngspice       # default
```

With `NGSPICE` unset, Via looks on PATH first, then on macOS in Homebrew's `/opt/homebrew/bin` and
`/usr/local/bin`, and on Windows for `ngspice_con`, then `ngspice`, on PATH and in `C:\Spice64\bin`
(`tools/hostos.py`). `workcenter doctor` says where it looked when it finds none.

## FreeRouting

Java autorouter, release 1.9.0. Powers `workcenter design --route` and the
autoroute command: Specctra DSN in, Specctra session out. Needs Java 21.
`install.sh` downloads the pinned release JAR and checks its SHA-256; a
blocked download leaves the engine absent and `doctor` reports
`degraded, without freerouting`. Release 2.1.0 is not used: it checks
GitHub for updates at start and never finishes a job when that call fails,
which it does in every proxied environment. Both commands start the router
with `-de`, `-do`, `-mp` and `-dct 0`. Without `-dct 0` release 1.9.0 waits
20 s before each route, for a click on a dialog. For a hand-drawn board `kicad-cli` 10 cannot
export a DSN, so the autoroute command takes one exported from KiCad
(`<project>/<name>.dsn` or `--dsn`) and skips loudly without it.

```sh
FREEROUTING_JAR=/opt/workcenters/ee/freerouting/freerouting.jar   # default
JAVA=java
```

For a kicadgen design the whole round trip is headless: `tools/kicadgen.py`
writes the DSN from the design model (0.1 um units, y up, pads as rect or
circle padstacks, a custom pad as the polygon of its shapes' hull (a box
round them covered a mic's other pads, M140), non-plated holes as
unconnected pins, net classes with
their own widths and vias) and merges the session back into the board.
FreeRouting writes session coordinates at 10 times its declared
resolution; the merge takes the scale from the session's placement block.
What 1.9.0 honours, measured by routing a fixture (`tests/test_routing.py`):
a wire or via with `(type fix)` stays; `(type shove_fixed)` may be pushed
aside but is never ripped up or reworked by the optimiser; one with no type
(or `normal`) is unfixed, and the optimiser moves it, rips it up or removes
it as a tail (`design --seed` holds connected seed copper and leaves loose
ends unfixed); any other type is fixed by the user; a typed clearance such as `(clearance N (type via_wire))`
is read but has no effect in the structure, globally or in a layer's
`(rule ...)`, and inside a net class it holds only between that class's own
vias and wires. A hole's clearance per layer therefore reaches it as grown
copper on that layer (M79).
For a hand-drawn `.kicad_pcb` both ends still happen in KiCad. Reading an
arbitrary board file into the DSN writer is
ROADMAP item 15, "Headless autoroute for hand-drawn boards".

## FreeRouting 2 (second router)

Release 2.5.0, opt-in: `sudo ./install.sh --freerouting2` (or `INSTALL_FREEROUTING2=1`) downloads the jar (SHA256 f6f51bb02245e8e717f9359bd260cc9c5c0b1bc0acc8b7cb2cd5b8ffeb5de3c7) and a Temurin JRE 25.0.5+8 (SHA256 6fac98f0c8202efc3135a9e9e42aa61963ec42d1c5cbb40caf231e7b14a24ef6). Its classes are of version 69, so it needs Java 25; on an older Java it is an absent engine. `workcenter design --route --router freerouting2` runs FreeRouting 2.6.0's command line (`-mt 1 --gui.enabled=false --usage_and_diagnostic_data.disable_analytics=true`, as the bake-off of 2026-12-10 ran the 2.6.0 jar on a Temurin JDK 25.0.5.1+2; `install.sh` does not pin that jar yet, and a jar named `2.5.` gets `-da --gui.enabled=false` as before) and its settings in `build/route/freerouting2`, with no xvfb-run. `-da` stops its usage data, not its version check: each run asks api.github.com for the latest release. `workcenter doctor` reports it in the `freerouting2` row. It is not the default: no benchmark of it exists.

```sh
FREEROUTING2_JAR=/opt/workcenters/ee/freerouting2/freerouting.jar   # default
FREEROUTING2_JAVA=/opt/workcenters/ee/java25/bin/java              # default
```

## Tracewright (board router)

Tracewright 0.1.1, MIT, github.com/Huckcity/tracewright at commit 46d59d8: a Rust program that reads a
`.kicad_pcb` with the `.kicad_pro` beside it and writes a routed `.kicad_pcb`. It is the engine of
`workcenter design --route --router tracewright` and the board router of `--router auto`, the
default of every command that routes (`tools/routers.py`, `BOARD_ROUTERS`; `kicadgen.route_board`).

Every installer builds it from that commit with `cargo build --release --locked`, fetches the commit by
its id and checks the id it checked out; Cargo.lock pins each of its crates by version and SHA256, and
cargo checks each download against it. Its project publishes binaries for its tags only (v0.1.1 is 8
commits before 46d59d8), built with an unpinned Rust and with no checksum published, and they could not
be fetched from the machine that pinned this, so none is used.

| System | Rust | Where |
|---|---|---|
| Ubuntu 24.04 (`install.sh`, WSL, the image) | Ubuntu's `rustc-1.85` and `cargo-1.85` (1.85.1), in the apt step's download | `/opt/workcenters/ee/tracewright/bin/tracewright` |
| macOS (`install-macos.sh`) | Rust 1.85.1's `rustc`, `cargo` and `rust-std` archives from static.rust-lang.org, SHA256 pinned in `toolchain/desktop.json`, under the root's `rust-1.85.1` | `~/Library/Application Support/via/tracewright/bin/tracewright` |
| Windows (`install.ps1`) | the same 3 for the GNU target and `rust-mingw`, whose own linker needs no Visual Studio; Git must be on PATH | `%LOCALAPPDATA%\Via\tracewright\bin\tracewright.exe` |

`--no-tracewright` (install.sh, install-macos.sh) or `-NoTracewright` (install.ps1) leaves it out, and
the installer records that in `tracewright/skipped`. `workcenter doctor` reports it in the
`tracewright` row with the version `tracewright --version` prints; absent it degrades Via and names the
command that installs it (`sudo ./install.sh --tracewright` on Linux), advisory only where the
installer recorded that it was told to leave it out. A build of 46d59d8 with Rust 1.85.1 took 52 s on
4 cores of a Linux machine (2026-12-21). What it reads and what it does not, and what Via does about
each, is in the autoroute skill ("Steps, which router").

```sh
TRACEWRIGHT=/opt/workcenters/ee/tracewright/bin/tracewright   # default
```

Fixtures: `tests/test_boardrouter.py` holds the rules around it with a stand-in
(`tests/routers/boardstandin.py`); its 3 engine tests skip by name where the program is absent, which on CI is a red install, not a skip (`REQUIRE_TRACEWRIGHT=1`).

## kicadgen

`tools/kicadgen.py` is not an engine but the way designs reach the
engines without a GUI. It parses the KiCad symbol and footprint libraries
(`KICAD_SYMBOL_DIR`, `KICAD_FOOTPRINT_DIR`; on macOS and Windows then KiCad's own
`KICAD10_SYMBOL_DIR`, `KICAD10_FOOTPRINT_DIR`; then the install's folders, `/usr/share/kicad` on
Linux, through `tools/hostos.py`), flattens derived symbols,
strips the KiCad 10 library tokens the 9.0 file formats do not know, and
writes the schematic (stub wires and labels, power symbols, PWR_FLAG
pairs, no-connects with KiCad's `unconnected-(...)` pad nets), the board
(footprint instances with rotation, nets, outline, segments, vias), and
the project file (net classes, severities for the embedded-library
warnings). `workcenter design <design.py> [--route]` drives it.

## librsvg

`rsvg-convert` turns the SVGs that `kicad-cli` exports into PNGs for
`workcenter render`. Absent, the render command keeps the SVGs and says
which PNGs it skipped. It also flattens the layer overview sheet, an SVG
that places the per-layer PNGs in a grid.

## FFmpeg

`ffmpeg` joins the 3D frames that `kicad-cli pcb render` draws into the
turning GIF of `workcenter render --views spin`, with a palette made from
the frames themselves. Absent, the GIF is skipped with the reason; nothing
else needs it, and the CLI stays standard-library Python.

## kistack placement checks

Not an engine of its own: kistack's layout-placement scripts
(`third_party/kistack/skills/layout-placement/scripts`), run by
`workcenter placement` in the venv with shapely and numpy. kistack reads the
board through the IPC API, which needs a KiCad server with the board open;
KiCad 10.0's `kicad-cli` has no API server, so `tools/kistack_board.py`
answers the same `ipc_board.load()` from the board file with pcbnew: pads as
KiCad's own polygons, courtyards, the outline, netted copper shapes, and the
net classes and clearance overrides kistack's rules module asks for. The
scripts themselves are unchanged. Absent shapely or pcbnew, the command
skips (exit 2) and says which.

```sh
KISTACK_DIR=<checkout>/third_party/kistack   # default
```

## pygerber

`pygerber raster-2d <layer> -o <png> -d 1000 -s copper_alpha` draws one
Gerber layer as an image, for kistack's Gerber review. Release 2.4.3, from
PyPI into the venv. kistack's skill names the 3.x command
(`pygerber gerber convert png`); 2.4.3 is the newest stable release and has
`raster-2d` instead. No gate runs it yet.

## pdfminer.six

Reads one PDF page's vector paths and text lines for `workcenter curve`:
`tools/pdfcurve.py` runs under the venv and prints them as JSON; the CLI
maps them onto a plot's axes with the standard library. Release 20260107,
from PyPI into the venv. pdfminer keeps a path's end points only, drops
Bezier control points, splits a path at each moveto, and repeats the first
point of a path closed with `h`. Absent, the command skips (exit 2) and
says so.

## PyYAML

Reads a GitHub workflow for `workcenter ci`: the venv turns the YAML into
JSON, and the CLI runs the steps. Release 6.0.3, from PyPI into the venv.
YAML 1.1 reads the key `on:` as true; the replay never reads it. The venv
runs without `-s`, so it imports the copy pip reports: Ubuntu's
python3-yaml 6.0.1 in the system packages comes second. Absent, the
command skips (exit 2) and says so.

## openEMS

The field solver of `workcenter fields`: finite differences in time on a
rectilinear mesh, lumped ports, S-parameters from each port's voltage and
current. Version 0.0.35 (`0.0.35+git20190103.6a75e98+dfsg.1-3.2`, Debian 12).
Ubuntu 24.04 has no package: `install.sh` fetches Debian's `openems`,
`libopenems0`, `libcsxcad0` and `libnf2ff0` from `deb.debian.org`, checks
each against the SHA256 in Debian's bookworm index, unpacks them under
`/opt/workcenters/ee/openems/root` and writes `bin/openEMS`, which sets the
library path. 5 Ubuntu packages carry the rest (`libfparser4`,
`libtinyxml2.6.2v5`, `libboost-thread1.74.0`, `libvtk9.1t64`,
`libhdf5-hl-100t64`). `sudo ./install.sh --openems` runs this step alone. A
failed step warns, and `fields` skips (exit 2), unless `REQUIRE_OPENEMS=1`.

openEMS is GPL. It runs as its own process on an XML file the command
writes; none of its code is in this repository.

```sh
OPENEMS=/opt/workcenters/ee/openems/bin/openEMS   # default; else openEMS on PATH
```

Traps, each met on the fixtures:

- A sheet that lies on no mesh line is dropped with `Unused primitive` and
  exit 0; so is a sheet whose every cell another primitive of the same
  property already fills. `mesh_lines` holds each fixed line to the digit
  (a sum of cells put the plane at 1.5e-15 and openEMS dropped it), the
  model leaves out an octagon at a joint the rectangles cover, and the run
  counts the warning as a fault.
- With first-order absorbing walls (`MUR`) around a microstrip the energy
  stayed at -15 dB after 200000 steps. With 8 cells of PML outside the box
  on every side, the dielectric and the plane running into them, the same
  line fell to -44.85 dB in 2650 steps (148596 cells, before the mesh grew
  its cells by 1.5).
- A slanted track's corners put mesh lines 0.0002 mm apart; the time step
  fell to 4.4e-16 s, and the Gaussian pulse alone wanted 1309644 steps:
  openEMS cut it to the step limit (`Cutting to max number of timesteps`)
  and ran with 0 energy in the box. `mesh_lines` drops a line closer than
  half a cell across the narrowest track, and the run counts that line as a
  fault.
- That merge first kept a corner's line at 109.245011 and dropped 109.25,
  where a port stood: openEMS dropped the excitation sheet and ran 200000
  steps with 0 energy. A port's bounds and each layer's height are kept
  lines, and the run reads the log every 2 s and stops at a stated fault.
- A run that reaches `NumberOfTimesteps` before its end criterion prints
  a warning and exits 0. The run counts it as a fault.
- A sheet's edge on a mesh line is wider to the solver than to the board:
  the 0.36 mm line over 0.2 mm of 4.5 read 43.14 ohm against Hammerstad
  and Jensen's 51.34. With lines a third of a cell inside each edge and two
  thirds outside (openEMS 0.0.35, Tutorials/MSL_NotchFilter.m, lines 36 to
  39) it reads 50.88.
- Of 2 primitives of 1 property and 1 priority the later wins a point, and
  a point on a primitive's own edge is not its own: on Wyvern's USB 3 pair a
  piece 0.0586 mm long under the octagons at its ends was dropped with
  `Unused primitive`. The model leaves out a polygon that holds, strictly
  inside, no mesh node or edge centre a later polygon of its net does not.
- A line longer than the pulse leaves every port quiet while the wave
  crosses it. The spectra end 5 quiet samples after the ports' last loud
  sample, not after the first 5 quiet ones.

## kipy (planned)

`kicad-python`, the official IPC API client, is installed in the venv
but no gate uses it yet. It needs a running KiCad, which under Xvfb is
possible in the cloud environment (`xvfb` is installed). First use:
session import (ROADMAP item 15, "Headless autoroute for hand-drawn boards").

## The chip engines

The engines that take RTL to a GDSII layout. A board needs none of them,
so they install on request: `sudo INSTALL_CHIP=1 ./install.sh`, or
`sudo ./install.sh --chip` for this step alone. The step takes 32 s and
1.9 GB on the machine where Via is developed. A second run downloads nothing.

| Engine | Version | From | Where |
|---|---|---|---|
| Verilator | 5.020 | Ubuntu's archive | `PATH` |
| Icarus Verilog (`iverilog`, `vvp`) | 12.0 | Ubuntu's archive | `PATH` |
| Yosys | 0.33 | Ubuntu's archive | `PATH` |
| KLayout | 0.28.16 | Ubuntu's archive | `PATH` |
| OpenROAD | commit `f12e2f47`, a build of 2022-03-17 | conda, channel litex-hub | `<root>/chip/bin/openroad` |
| OpenSTA | 2.3.1 | inside the OpenROAD package | `<root>/chip/bin/sta` |
| Magic | 8.3.465 | conda, channel litex-hub | `<root>/chip/bin/magic` |
| Netgen | 1.5.272 | conda, channel litex-hub | `<root>/chip/bin/netgen` |
| The sky130A process kit, library `sky130_fd_sc_hd` | open_pdks commit `6d4d117` | ciel 3.2.0 | `<root>/chip/pdk/sky130A` |

`<root>` is `WORKCENTER_ROOT`, `/opt/workcenters/ee` unless set.
`WORKCENTER_CHIP_TOOLS` names another folder that holds `bin/` and `pdk/`.

Every download is pinned: micromamba by its SHA256, each conda package by
its URL and MD5 (`environment/chip/openroad.explicit.txt`,
`layout.explicit.txt`), ciel and each package under it by version
(`ciel.requirements.txt`), the process kit by its commit. On 2026-11-11
these engines took an 8-bit counter from RTL to a layout on this machine:
the router's last count 0, Magic's DRC count 0, 0 items in the KLayout
deck, Netgen's "Circuits match uniquely.", 54 timing corners met.

The traps found here:

| Trap | What happens | What Via does |
|---|---|---|
| Magic and Netgen read standard input | Started from a terminal with no input, each waits. An install stood still for 10 minutes on Netgen's version line. | Every call gets `< /dev/null`. |
| The process kit is pinned to the Magic | The kit's technology file states the Magic it needs: `requires magic-8.3.411` for commit `6d4d117`. The newest kit asks for 8.3.693. With an older Magic the file loads with errors and `def read` never returns. | The kit's commit and the Magic's version change together, and every engine call has a time limit. |
| Ubuntu's Magic is too old | `apt install magic` gives 8.3.105, which refuses the kit: `Magic version 8.3.411 is required by this techfile`. | The step takes Magic from conda. Ubuntu's package is not installed. |
| The OpenROAD is a build of 2022 | It is the newest litex-hub build that conda-forge's packages can feed. Later builds ask for a `libboost` that only Anaconda's `main` channel has, and that channel has other terms of service. Its help lacks `check_antennas -net` and the scan commands of the current documents. | The lock names this build. A newer one is a roadmap item. |
| micromamba makes a folder in the home it is given | `~/.mamba/pkgs` appears in the user's home. | The step gives it a home inside `<root>/chip/mamba`. |
| OpenROAD-flow-scripts' own flow | Its first step stops with Yosys 0.33: it asks for Yosys 0.58 with the slang plugin. | Via runs the engines with its own scripts. |

## Writing a new engine

A new engine PR includes all of these:

1. The install step in `install.sh`, idempotent, with a pinned version
   and a checksum where the source allows one.
2. A `doctor` check in `tools/workcenter` with `required` set honestly.
3. A `gate_<name>` function returning a `Result`, with `skip` when the
   engine is absent and `error` when it crashes.
4. 2 fixture boards under `tests/boards`: 1 that the gate passes, 1 that
   it fails for a named reason, and the tests that assert both.
5. Its row here, its variables in `docs/CONFIGURATION.md`, its gate in
   `WORKCENTER.md`, and the skill that tells the agent when to run it.
