---
name: Autoroute
description: Routes a board headless with --router auto by default (FreeRouting 1.9.0 first and Tracewright after it leaves connections open, Tracewright first on a dense board and FreeRouting only where it fails, and 1 line says which and why), or with 1 router named (freerouting, freerouting2, tracewright); a route that leaves the board of the same design it would write over worse is not kept; generated designs round-trip automatically, a hand-drawn board's .kicad_pcb is read, routed and written in place with autoroute --apply; lists the rules Via keeps around every router.
---

# Autoroute

FreeRouting routes a board from a Specctra DSN file and writes a Specctra
session (`.ses`); Tracewright routes a copy of the board file itself. A
command that routes takes `--router auto` when none is named: FreeRouting
first on a board that asks fewer than 60 connections, Tracewright after it
when KiCad counts a connection left open, Tracewright first from 60 and
FreeRouting only where it fails, and FreeRouting alone where Tracewright is not installed ("Steps, which
router"). Every route prints `router: ...` with which router ran and why.
There are 2 ways in:

- **A kicadgen design** (`design.py`, see the `board-design` skill):
  `workcenter design design.py --route` writes the DSN itself, runs the
  router, and merges the session into the generated board. Fully headless.
- **A hand-drawn board** (a `.kicad_pcb` drawn in KiCad, no `design.py`):
  `workcenter autoroute --apply .` reads the board file itself, writes the
  DSN with the same writer, runs the router, writes the copper into the
  board file and runs the DRC on it. Fully headless (`tools/boardroute.py`).

## When

- `workcenter drc` reports unconnected items on a placed board.
- A generated design is ready for copper.

## Inputs

1. The project directory with a `.kicad_pcb` that has footprints placed
   and nets assigned, or the `design.py` that generates it.
2. `workcenter doctor` shows `freerouting ok`, `java ok` and `tracewright
   ok` with its version. Every installer builds Tracewright (install.sh,
   install-macos.sh, install.ps1); absent, the row is `absent` and degrades
   Via, and its line names the command that installs it (`sudo ./install.sh
   --tracewright` on Linux). `auto` then routes with FreeRouting alone and
   says so; it never fails for that alone.

## Steps, generated design

1. `workcenter drc .` first. Fix courtyard overlaps and pad clearance in
   the placement; the router cannot.
2. `workcenter design design.py --route --passes 60`. The command prints
   the segment and via counts, how many rounds it took, a `stitch:` line
   for each via it dropped through a pour's island (the net, the island's
   layer and pads, the layer the via reaches), and any ground pad left on
   an island of its pour. Output: `build/route/<name>.dsn`, `.ses`,
   `freerouting.log`, and the routed `.kicad_pcb` with its pours filled.
   A 45-part board routes in under a minute; FreeRouting stops on its own
   when it gives up on a connection. The exit code is the verdict: exit 1
   writes every file and ends on a line that says `red` and names each
   failure (M85).
   - `router: auto took FreeRouting 1.9.0 first: 12 connections to make,
     below the 60 of a dense board`, `...; it left 3 connection(s) open;
     then Tracewright`, `router: auto took FreeRouting 1.9.0 alone:
     Tracewright is not installed (...); `sudo <src>/install.sh
     --tracewright` installs it`, or `router: FreeRouting 1.9.0, named by
     --router freerouting`: which router ran and why, on every route (rule
     21). The JSON holds it as `route.chosen`, the timing log as `router`.
   - `route: not kept: it left N unconnected and E DRC error(s) where
     <board> held M and F; the board is as it was, and the route's board is
     build/route/rejected/...`: the route left the board it would write over
     worse, more connections open or as many and more DRC errors (M369,
     M371). The board stays; exit 1. Read the route's board in KiCad (the
     `inspect:` line names it), fix the design (the `open:` lines say
     where), and route again. `route: not compared: the parts are not those
     of the board before (R6 moved), ...`: the earlier route does not apply
     to a board whose parts were added, left out, moved, turned or wired to
     other nets, so the new route is written with its own verdict. `route:
     not compared: the board before was made from another design
     (node.kicad_pro changed since), ...`: a board made under other rules,
     or with another outline, pour or rule area, says nothing of the
     design's route now, and the new route is written with its own verdict. The first route of a board has
     nothing to compare. `route: not compared: kicad-cli is not installed,
     ...`: no board could be counted, so the board stays, the route's board
     is in build/route/rejected/, and the command exits 2 (not judged);
     install KiCad, or set KICAD_CLI to its kicad-cli (M374).
   - A new version of a routed board (a part added or moved, P22): add
     `--seed <previous>/<name>.kicad_pcb`. The previous board's router
     tracks and vias go in held, so FreeRouting keeps the paths that
     still fit and routes only the rest; the `seed:` line counts
     what was left out (hand copper, stitching vias, copper on a pad,
     other copper, a keepout or the edge) and how many seed tracks the
     new route kept. Without `--seed` the router starts from nothing and
     can move nets far from the change (M89).
   - `repeat: input <hash>, session <hash> (the same input gives the same
     session)`: the hash of what the router was handed and of what it gave
     back. FreeRouting 1.9.0's choices are fixed on its command line (see
     "A repeatable route"), so 2 runs with 1 input give 1 session and 1
     board, byte for byte. A changed session with the same input is a bug.
   - `open: <net> (<n> open, <ref.pad> to <ref.pad>, <mm> mm): <cause>`:
     1 line for each net the route left open (12 at most; `--json` lists
     each under `open_nets`), with the likely cause, to be fixed in the
     design, not with typed coordinates:
     - `class <C> is routed by hand: draw it with d.track and d.via`
     - `class <C>'s <w> mm track cannot reach <ref.pad>: <f> mm fits beside
       its neighbours; ...`: narrow the class, or give that net its own.
     - `<ref.pad> is walled in: every way out within 1 mm meets <nets>; ...`:
       move the part or the copper of those nets.
     - `no lane: the line between the ends meets other nets' copper on
       every layer (<nets>); ...`: place the parts nearer, or leave a lane.
     - `the router gave up with room left: ...`: no cause found here. Where
       Tracewright is installed and the route was FreeRouting's alone
       (`--router freerouting`), the line says to route with `--router auto`
       (the default) first. Else it says to route again
       with `--seed` and the routed board of the version before, where there
       is one. If it stays open, give the 2 parts it names room or turn them
       (`rules.margin`, `rules.rotations`, a `near` rule) and place again. A
       `d.track` only for a net of a hand class (PROCESSES.md P4 step 7).
       After a board router, which takes no `--seed`, the line goes
       straight to the placement. `--router auto` uses no seed where
       Tracewright is installed: `seed: not used: ...` says so.
   - `route refused: net <N>: <item>: ... Fix: ...`: the design's hand
     copper holds something FreeRouting 1.9.0 reads with a warning, after
     which it waits at a dialog to its time limit. The route is refused in
     under 1 s, before the router starts; nothing is written; exit 1. Each
     line names the net, the track or via, and the fix:
     - `<item> is on a net no pad carries`: a net name no part has (a
       spelling). Name a net a pad carries, or take the copper out. A net
       of 1 pad is fine: it goes to the router with its 1 pin.
     - `<n> vias at (x, y)`: 2 vias of 1 net at 1 point. Keep 1.
     - `track ... ends at (x, y) ..., nearer the board edge than the edge
       clearance allows`: end it the named distance inside the outline.
     - `<n> tracks meet at (x, y) on <layer>, a corner of a closed loop of
       hand track`: a ring with a track joined at one of its corners. End
       the joining track on the middle of a side of the loop, or open the
       loop. A joint on a pad or with a via there is read.
     A zone of fewer than 3 points is refused when the design file loads.
   - `route failed: FreeRouting 1.9.0 waits at a dialog nobody can click:
     it read the board with `<its warning>` ...; Try: ...`: a warning the
     checks above do not know. The router is stopped 5 s after the warning
     (7 s into the run on Via's fixtures), not at the time limit; the line
     quotes the router's own warning and says what to try.
3. `workcenter drc .` reports what stayed unrouted. Unrouted nets mean a
   track width that cannot enter a pad, a crowded region, or a part
   placed where the net cannot reach it. Change the design, run again.
   Do not lower clearances. A connection the router does not find: route
   again with the default router, `auto` (Tracewright where `workcenter
   doctor` shows it ok), then follow each `open:` line: the placement (room, a turn, a
   near rule) or the class. Draw a net by hand in the design file (`d.track`,
   `d.via`; see `board-design`) only in a class with `route="hand"`, or
   after a placement change both routers still left open, and say so in
   the commit (PROCESSES.md P4 step 7). FreeRouting's result is
   deterministic for one input but shifts with every hand track added,
   even one far from the nets it then drops: find the culprit by routing a
   scratch copy with the new hand copper removed (or cut down to its via).
   A run is kept only when the gates are GREEN on it.
4. `workcenter gates .` must be GREEN before the board is called routed.

## Steps, hand-drawn board

The board file is written in place. Commit it, or work on a copy, first.

1. `git status` in the project. Commit the board as it is, so the route
   can be undone with git.
2. `workcenter drc .` Fix courtyard overlaps and pad clearance in KiCad
   first; the router cannot. Unconnected items are what the route is for.
3. `workcenter autoroute --apply . --passes 20`. It reads the
   `.kicad_pcb` (footprints, pads, outline, nets, tracks and vias) and
   the `.kicad_pro` beside it (the Default net class: track width,
   clearance, via; the other classes by their patterns; the board rules),
   and a `<name>.kicad_dru` beside the board as the fab's rules. Tracks
   and vias already drawn go to the router as fixed wiring. Read each line:
   - `PASS autoroute routed N segments and M vias into <board>; DRC: ...`:
     the board is routed, written, and its DRC has 0 errors and 0
     unconnected items. Go to step 4.
   - `- warning: not handed to the router: zone of <net> on <layer> ...`,
     `... N arc track(s) ...`, `... keepout zone ...`, `... Edge.Cuts drawn
     in footprint <ref> ...`, `... N tracks and vias on no net ...`: this
     first cut does not give these to the router; it routes as if they
     were not there and the DRC judges the result. A zone is filled by
     KiCad, not here: fill it (`kicad-cli pcb drc --refill-zones
     --save-board`) and run `workcenter drc .` again.
   - `- route: N unconnected (KiCad DRC of <board>)`: the router left
     connections open. Read step 3 of the generated-design steps above for
     the reasons; change the placement in KiCad and run again.
   - `- route: the router left N connections open (<log>)`: the same, by
     the router's own count.
   - `SKIP autoroute ...; open connections not judged: <name>.kicad_pro
     sets unconnected_items to ignore ...`: the board is written, but
     KiCad's DRC checks no connection while the project ignores
     unconnected items, and FreeRouting 1.9.0 logs no count. It is no
     pass. In KiCad, Board Setup, Design Rules, Violation Severity, set "Missing
     connection between items" to error, and run again.
   - `ERROR autoroute <board> not read: Edge.Cuts: <what is drawn>: <why>`:
     this first cut routes inside 1 rectangle (a `gr_rect`, or `gr_line`s
     that close one) with nothing cut inside it. `no rectangle` is another
     shape, `they close no rectangle` is lines with a gap or a slant, and
     `a cutout or a second outline` is a second `gr_rect`. Refused; nothing
     is written.
   - `ERROR autoroute <board> not read: <ref> pad <n>: a surface pad on
     ...`: a copper surface pad on the side opposite its footprint.
     Refused. A paste or mask window with no copper is skipped.
   - `ERROR autoroute <board> not read: <name>.kicad_pro: <place>: <value>`:
     the project file holds a value this reader cannot take there (a
     `null` track width, a list where an object belongs). Fix it in KiCad's
     Board Setup and run again.
   - `FAIL autoroute route failed: ...; <board> is as it was`: the router
     failed or ran past `--timeout`. Read `build/route/freerouting.log`.
   - `FAIL autoroute not written: the route left N connection(s) open where
     <board> held M; ...`: a route that took copper out of the board (it
     cut a hand track) and left more open than the board held; the board is
     as it was, and the route's board is `build/route/<name>.attempt.kicad_pcb`
     (M369). A route that only adds copper keeps every connection the board
     had, so it is never counted.
   Each line ends with `(router: ...)`: `autoroute --apply` takes `--router
   auto` by default, as `design --route` does; `--router freerouting`,
   `freerouting2` or `tracewright` names 1.
   - `SKIP autoroute engine missing: ...`: run `workcenter doctor`.
   - `ERROR autoroute <board> is read-only; nothing written`, `... is open
     in KiCad (~<board>.lck beside it) ...`, `... changed while the router
     ran; nothing written`, `... not written (<why>); the board is as it
     was`: the board file is untouched. Close the board in KiCad (or
     remove a lock file KiCad left behind), give the file its write bit,
     or free the disk, and run again.
   The route only adds copper: the tracks and vias already in the board
   stay as they are written, a locked one too. A board that is a link is
   written through to its target, and the file keeps its mode. The board
   before the first route is kept as `build/route/<name>.before.kicad_pcb`;
   each later run keeps its own copy as `<name>.before-2.kicad_pcb`,
   `-3`, ..., and never writes over an earlier one. The DSN, the session
   and the router's log are beside them.
4. `workcenter gates .` must be GREEN before the board is called routed.

`--apply` takes no `--dsn`. Without `--apply`, `workcenter autoroute .
--dsn <file>` runs the router on a DSN exported from KiCad (File, Export,
Specctra DSN) and writes only `build/route/<name>.ses`, which KiCad
imports (File, Import, Specctra Session).

## Steps, a repeatable route and net classes

Route first, draw by hand last. A design states its rules as classes, a
few lines, in place of tracks:

```python
d.net_class("Power", ["VBUS", "VBAT", "GND"], width=0.5, via=0.8, via_drill=0.4)
d.net_class("Sense", ["ISENSE"], width=0.15, clearance=0.15)
d.net_class("RF", ["ANT"], route="hand")  # drawn with d.track, the router leaves it alone
```

1. `Design.net_class(name, nets, width=, clearance=, via=, via_drill=,
   route="router")`. A value not given is the board's own. A net is in 1
   class; a class of 1 net is that net's rule. The DSN hands the router
   the class (`(class <name> ... (circuit (use_via ...)) (rule (width)
   (clearance)))`), and the project file KiCad's DRC the same. The dict
   form `d.net_classes = {...}` still works.
2. `route="hand"`: FreeRouting 1.9.0 is run with `-inc <classes>` and
   routes none of those nets; their `d.track` and `d.via` copper stays as
   drawn, and other nets route round it. A hand net with no copper is an
   `open:` line naming its class. `--router freerouting2` refuses a hand
   class (its option is not proven here). `--router tracewright` is told
   `--skip-net` for each net of a hand class.
3. A `class <C> names <net>, which no part has` line is a misspelt net:
   the router would route it by the board's own rule.
4. A route is repeatable. FreeRouting 1.9.0 reads `freerouting.json` from
   `java.io.tmpdir` (`/tmp`, shared by every run on the machine) before its
   arguments; the file holds its threads, its item order (`random` is an
   unseeded shuffle) and its update strategy. Via runs it with
   `-Djava.io.tmpdir=build/route/freerouting-settings` (emptied before
   each run), `-us greedy -is prioritized`, and `-mt 1` unless `--threads`
   names more. More threads may differ from run to run: 1.9.0's
   multi-threaded optimiser keeps whichever thread ends first, and 1.9.0
   warns that it makes clearance violations.

## Steps, the routing benchmark

`workcenter bench` routes design files with each router and compares the
runs. Run it before a router or a route option becomes a board's default.
It writes only into `--out`.

1. Copy the boards to a scratch folder first. A run writes the board
   into `--out`, never into the project, but a board that other people
   change while it runs gives numbers for no one version.
2. `workcenter bench <copy>/design.py --out <scratch>/bench --time-limit 300 --threads 2 --order`.
   One line per run:
   - `bench <board> <router>: 33.2 s, 54/54 (100.0 %) joined, 0 DRC errors, 2 commands, 2015 bytes read`:
     judged. The share joined is counted on the routed board (each net's
     pads less 1) against the DRC's unconnected items.
   - `stopped at the time limit (300 s); not judged`: the route did not
     end in time. No number of that run is used. Exit code 2.
   - `not run: no router at <jar>`: the jar is not there. Exit code 2.
   - ``error: the route ended with exit code 1 and no `routed:` line``:
     the route raised or was skipped. Read `route.txt`. Exit code 2.
   - `bench <path>/run.json: not judged: <reason>`: a run file in the
     folder that cannot be read. Its row says `unreadable`. Exit code 2.
   - `<board> takes <router>: <why>`: the router the board takes. Another
     router, or `<router>+order`, takes a board only when it joins as
     large a share with no more DRC errors in no more time, and is better
     in 1 of the 3. When the default did not finish, the line says `not
     judged` and the default stays.
3. `--router NAME=JAR` (repeatable) names each FreeRouting jar to run; the
   first is the default. Without it Via's own jar runs.
   `--time-limit`, `--threads` and `--passes` take a whole number above 0.
4. `workcenter bench --out <scratch>/bench` with no design file rebuilds
   `bench.md`, the table of every run in the folder. It exits 2 when a
   run in the table was not judged.
5. Each run's folder `<out>/<board>/<router>/` holds the board, the
   route's output (`route.txt`), the DRC's (`drc.txt`) and `run.json`.
   A run empties its folder first. Read `route.txt` for a run that is not
   judged.
6. A board's name is its folders from the one above the last version
   folder: `ring-mouse/v0.4/cell`, `universal-controller/v0.2`. 2 designs
   with 1 name, or a folder that holds another design's run, are refused
   (exit 1): give another `--out`.

## Steps, a route in a fixed order

`workcenter design design.py --route --order` routes in 4 stages, 1
FreeRouting run each, each on the copper of the stages before it:

1. `pours`: the nets with a `d.zone`, and every net with copper drawn by
   hand (`d.track`, `d.via`). The router is handed a net's copper only
   with the net, so a net with hand copper is routed in this stage.
2. `fan-out`: the nets of each part whose pins stand 0.5 mm apart or
   closer (P4 step 11). A pin is a copper pad whose number no other pad
   has: an exposed pad and its thermal vias, and paste-only pads, are
   left out.
3. `pairs`: 2 nets whose names differ only in an ending `_P`/`_N`,
   `D+`/`D-` or `DP`/`DN`. A rail `V+`/`V-` or `BAT+`/`BAT-` is no pair.
4. `rest`: every other net with 2 pads or more.

A `stage <n> <name>: <nets> nets, <segments> segments, <vias> vias` line
follows the `routed:` line for each stage; `--json` lists each stage's
nets. `--order` takes no `--seed`.
It is not the default: on the 3-part board of `tests/test_routeorder.py`
it took 21.67 s where the plain route took 6.87 s, both with 0 DRC
errors. Bench it with `--order` before a board takes it.

## Steps, a second router

The routers live in `tools/routers.py`, each with a name, how its
presence and version are found, how it is run, and how its count is
read. `freerouting` (FreeRouting 1.9.0) is the router `auto` runs first. `freerouting2`
is FreeRouting 2.6.0, run with the command line the bake-off of
2026-12-10 ran it with. It is not the default: it wrote no session in
600 s on the 2 largest boards, and it has not been run through
`design --route` here, where there is no Java 25.

1. `workcenter doctor`. The `freerouting2` row says `ok` when the jar
   and its Java 25 are there. `absent` with no folder: run
   `sudo ./install.sh --freerouting2` (or `INSTALL_FREEROUTING2=1` with
   the full install). It fetches the Temurin 25 JRE and a jar, each
   checked by its SHA256. `install.sh` still pins the 2.5.0 jar; a jar
   whose file name holds `2.5.` is run with `-da` as before. For 2.6.0,
   point `FREEROUTING2_JAR` at `freerouting-2.6.0-executable.jar`.
2. `workcenter design design.py --route --router freerouting2 --out <scratch>`.
   Read the lines as for the default router. `route skipped: engine
   missing: freerouting2: ...` names what is missing (the jar, the Java,
   or a Java older than 25): exit 2, nothing routed, and nothing written,
   so a routed board in `--out` stays as it was.
3. `workcenter bench <copy>/design.py --out <scratch>/bench --router freerouting --router freerouting2`.
   The first router named is the default the others are held against.
   A board takes `freerouting2` only on the bench's rule.

## Steps, a board router

`--router tracewright` runs Tracewright 0.1.1 (MIT,
github.com/Huckcity/tracewright, commit 46d59d8) on a copy of the board
file. It finished boards FreeRouting 1.9.0 leaves open ("Steps, which
router"). Every installer builds that commit with `cargo build --release
--locked` and checks the commit id: install.sh with Ubuntu's Rust 1.85
(rustc-1.85, cargo-1.85), install-macos.sh and install.ps1 with Rust 1.85.1
from its pinned archives (toolchain/desktop.json). The project's release
binaries are of the tag v0.1.1, 8 commits earlier, with no checksum
published, so none is used. `--no-tracewright` (install.sh,
install-macos.sh) or `-NoTracewright` (install.ps1) leaves it out.

1. `workcenter doctor`: the `tracewright` row says `ok` with its version
   when the program is at `$WORKCENTER_ROOT/tracewright/bin/tracewright`
   or where `TRACEWRIGHT` points. Absent, it degrades Via and names the
   command that installs it; left out by the installer, it is advisory.
2. State the rules as net classes and draw only the few critical nets
   (`d.net_class(..., route="hand")` with `d.track`; "Steps, a repeatable
   route and net classes"). The router keeps every `d.track` and `d.via`
   as drawn and routes the rest.
3. `workcenter design design.py --route --router tracewright`. The lines
   are those of the default router, and:
   - `router: Tracewright 0.1.1 on a copy of the board with N keep-off
     area(s) round holes without copper and M under texts of the legend
     (<path>)`: the copy it was handed,
     in `build/route/tracewright/`, with the routed board, `stats.json`
     and, beside the folder, `tracewright.log`.
   - `routed: ... N unrouted`: the router's own count, from its statistics.
     The verdict is KiCad's count of the written board (`route: N
     unconnected`); where the 2 differ, `route: Tracewright counted N
     connection(s) not joined; the DRC finds M, and the DRC's count is the
     verdict`.
   - `repeat: input <hash>, session <hash> (the same input gives the same
     copper)`: 2 runs with 1 input give 1 board, byte for byte (measured,
     "Steps, which router"). `(the router stopped at its time budget:
     ...)`: it routed until the budget Via gave it (three quarters of
     `--timeout`) and wrote the board it had then; raise `--timeout`. A
     run that is still writing at `--timeout` itself is stopped: `route
     failed: Tracewright stopped at the time limit ...; nothing is read and
     no board is kept`.
   - `route: N DRC error(s) (<kind> <n>, ...)`: Via's own DRC of the board
     it wrote.
   - `router: N class clearance(s) raised from the rule file in its copy
     of the project (<class> <mm> mm, ...)`: a rule of the fab's rule file
     whose condition names a net class (`A.NetClass != 'Default'`, `==
     'HV'`) is handed to the router as that class's clearance, in its copy
     only (never the Default class); the design and the DRC keep theirs.
   - `router rule: Tracewright's copper breaks <kind> <n> time(s)
     (<rule>) on <nets>: a rule of the project's rule file, which
     Tracewright does not read; raise the clearance of the class of each
     net it names to the rule's (d.net_class), or route with --router
     freerouting. It is the router's limit, not the placement's; draw a
     net by hand only in a hand class`. The run is red (exit 1). Do that;
     do not move parts for it.
4. `--order` and `--seed` are refused with it (exit 2): both are a DSN
   router's.
5. `workcenter gates .` must be GREEN before the board is called routed.

## Steps, which router

`workcenter design design.py --route` (no `--router`: `auto`, the
default of every command that routes since 2026-12-21) picks by the board
and prints `router: auto took <router>: <why>`:

- `Design.route_load()` counts the connections the router must make from
  nothing: pads less 1 of each net with 2 or more pads, without the nets
  that have a pour, a hand class, or a track or via already drawn.
- 60 or more (`routers.AUTO_CONNECTIONS`), and Tracewright installed:
  Tracewright first, and FreeRouting only where Tracewright fails (a
  Tracewright that states its version and crashes when it routes still
  leaves FreeRouting's board). `... Tracewright: a dense board (77
  connections to make; dense from 60), FreeRouting 1.9.0 if it fails`.
- Fewer: FreeRouting 1.9.0 first. When it leaves a connection open (or
  fails, or runs past `--timeout`), Tracewright routes the design again
  from its hand copper, and the board with fewer open connections stays,
  then the one with fewer DRC errors. `... it left 19 connection(s)
  open; then Tracewright`, or `...; Tracewright left N open with M DRC
  error(s), no better: the first route stands`. When Tracewright fails
  there, FreeRouting's route stands too, and the line says it failed.
- Tracewright not installed, or `--order` or `--seed` given: FreeRouting
  alone, and the line says so; without Tracewright it also names the
  command that installs it. That route is FreeRouting's, byte for byte, as
  before `auto` was the default.

What `workcenter design --route` measured on Via's own boards on
2026-12-10 on 1 machine (4 CPUs; Tracewright with 4 threads; `--timeout
600`), on the tree that holds both the repeatable FreeRouting route and
the board router. `bare` is the board with every `d.track` and `d.via`
taken out. `To make` is `Design.route_load()`. A cell is unconnected /
DRC errors / vias / track / seconds of the whole command (for `auto`: the
router whose board stayed, unconnected / DRC errors / seconds). Each cell
was run 2 times and wrote the same board both times, byte for byte,
unless it says `1 run`:

| Board | To make | `freerouting` | `tracewright` | `auto` |
|---|---|---|---|---|
| ring-mouse v0.5 motion | 20 | 0 / 0 / 3 / 128 mm / 13.6 s | 0 / 0 / 9 / 90 mm / 5.2 s | FreeRouting: 0 / 0 / 12.9 s |
| ring-mouse v0.5 radio | 12 | 0 / 0 / 18 / 134 mm / 15.2 s | 0 / 0 / 18 / 90 mm / 7.0 s | FreeRouting: 0 / 0 / 15.6 s |
| ring-mouse v0.5 radio, bare | 29 | 19 / 0 / 6 / 124 mm / 18.5 s | 1 / 0 / 16 / 108 mm / 10.7 s | FreeRouting, then Tracewright: 1 / 0 / 26.2 s |
| `placed_boards.node()` | 28 | 0 / 0 / 1 / 229 mm / 10.7 s | 0 / 0 / 10 / 149 mm / 3.6 s | FreeRouting: 0 / 0 / 11.0 s |
| `placed_boards.mcu()` | 27 | 0 / 0 / 6 / 144 mm / 14.0 s | 0 / 0 / 9 / 135 mm / 3.7 s | FreeRouting: 0 / 0 / 13.8 s |
| `placed_boards.radio()` | 33 | 0 / 0 / 14 / 113 mm / 22.7 s | 0 / 0 / 14 / 98 mm / 12.4 s | FreeRouting: 0 / 0 / 22.5 s |
| `placed_boards.driver()` (fan-bulb's driver placed by rules, bare) | 73 | 23 / 0 / 49 / 545 mm / 373.6 s | 0 / 13 / 75 / 657 mm / 18.5 s | Tracewright: 0 / 13 / 21.7 s |
| fan-bulb v0.1 driver | 27 | 0 / 0 / 65 / 826 mm / 104.4 s | 0 / 2 / 72 / 746 mm / 8.8 s | FreeRouting: 0 / 0 / 105.2 s |
| fan-bulb v0.1 driver, bare | 77 | 37 / 0 / 21 / 610 mm / 159.7 s | 0 / 7 / 60 / 770 mm / 9.7 s | Tracewright: 0 / 7 / 9.9 s |
| fan-bulb v0.1 brain, bare (`route_dense.py`) | 72 | 3 / 0 / 63 / 966 mm / 182.2 s | 0 / 0 / 84 / 883 mm / 44.2 s | Tracewright: 0 / 0 / 46.1 s |
| the 8 `pass-block-<name>` boards (`block_battery.by_rules`) | 6 to 18 | 0 / 0 on each, 0 to 2 vias, 5.4 to 8.2 s | 0 / 0 on each, 0 to 7 vias, 2.0 to 4.2 s | FreeRouting on each: 0 / 0, 5.4 to 10.2 s |
| universal-controller v0.3, bare | 333 | no session in 600 s (the bake-off's run) | 0 / 0 / 390 / 5690 mm / 144.8 s (1 run, `--rounds 1`, on the board router's own branch) | not run (333 is above 60: Tracewright alone) |

- The 2, 7 and 13 DRC errors on fan-bulb's driver are its rule file's
  `HV to logic 0.8 mm`, each named in a `router rule:` line. FreeRouting
  is handed that rule by the driver's own `dsn()` (a `class_class` rule
  between LNK and the logic); Tracewright reads no rule file and no such
  rule, so the driver placed by rules was finished by neither router: 23
  open with FreeRouting, 13 errors with Tracewright. Since Via hands the
  rule to Tracewright as the HV and LNK classes' clearance in its copy of
  the project (rule 11), Tracewright leaves it with 1 open and 0 DRC
  errors (1 run, 2026-12-10): a placement to fix, not a rule broken.
- On the bare radio Tracewright counts 3 connections open and KiCad's DRC
  1. Both numbers are printed (`3 unrouted` on the `routed:` line, `route:
  1 unconnected`, and a line that names both), and the DRC's 1 is the
  verdict; why the router's is higher was not looked into.
- The brain board bare is `tests/boards/route_dense.py`, the fixture of
  `tests/test_boardrouter.py`.
- FreeRouting's boards are the ones it wrote before the DSN's padstack
  names changed: 8 routes (ring-mouse's motion, radio and bare radio, the
  3 placed boards, fan-bulb's driver, and the 3 rows of
  `tests/test_routers.py`) gave the same session and the same board, byte
  for byte, with the names of either kind.

`auto` is the default since 2026-12-21 (the owner's word: "make auto the
default and add tracewright to the installers"), after a plain `workcenter
check` wrote FreeRouting's route, 7 connections open, over a board
Tracewright had routed (M369). On the boards above `auto` wrote
FreeRouting's own board on the 14 FreeRouting finished and a board with
fewer open connections on the 4 it did not; on fan-bulb's driver bare and
on its driver placed by rules that board holds 7 and 13 DRC errors where
FreeRouting's holds 0 (and 37 and 23 open connections): each is a `router
rule:` line, and the route is red either way. `--router freerouting`
routes with FreeRouting alone. The brain board bare and the ntc block,
each routed by Tracewright, went through `workcenter gates`: GREEN.

What Tracewright 0.1.1 does not hold, and what Via does about each:

- A hole without copper (an NPTH pad). KiCad's DRC counts it as board
  edge; Tracewright kept only a track's own clearance from it. Via adds a
  rule area round each such hole to the router's copy of the board
  (`Design.router_keepoffs()`), `edge_clearance` (at least 0.25 mm and
  each layer's hole clearance) from the hole. The design's own board
  never holds it.
- A fab's layer rule (Sierra's 13 mil inner drill to copper, M79). It
  reads the project file's `min_hole_clearance` and no `.kicad_dru`. Via
  raises that number in the router's copy of the project to the largest
  any layer asks.
- The legend. No router reads the silkscreen, and the legend check fails
  a text with a via's hole under it. Via hands every router a via-only
  keep-off under each text that stays where it is (rule 13 of "The rules
  around a board router"; FreeRouting gets it as a `via_keepout`). A
  `legend:` line names a text on the way of a connection left open.
- A rule with a condition in the rule file. Via hands over only a
  clearance whose condition names net classes, as those classes'
  clearance in the router's copy (never the Default class), stricter than
  the rule where the rule is narrower (a layer, one side). Any other
  condition is not handed over: the DRC finds each break and the `router
  rule:` line names it.
- A plane layer. On a board as kicadgen writes it, pours unfilled,
  Tracewright drew ground stubs on a plane layer it was told to leave
  alone and then discarded the ground net ("discarded by final DRC": 8
  of 28 connections open on ring-mouse v0.5's motion board). Via fills
  the pours of the router's copy with KiCad first; it then joined 28.
- Memory: the largest process of a run took 3.1 GB on universal-controller
  v0.3 bare (176 parts, 333 connections to make, 145 s) and under 0.5 GB
  on every other board above; FreeRouting 1.9.0 took 0.4 to 0.8 GB.
- It is version 0.1.1 of a young program. Its DSN mode is not used: there
  it reads no keepout and no class-to-class clearance.

## Steps, several routers on 1 DSN

`workcenter bench <copy>/design.py... --out <scratch>/dsnbench --contestants routers.json --repeat 2 --time-limit 600`
hands every router a copy of 1 DSN per board and judges each session the
same way (`tools/dsnbench.py`). Use it to compare a router Via does not
install with the ones it does; it installs nothing.

1. Write `routers.json`, a list of contestants:
   ```json
   [
     {"name": "freerouting-1.9.0", "router": "freerouting"},
     {"name": "fastroute", "command": ["/opt/x/fastroute", "-de", "{dsn}", "-do", "{ses}", "-mp", "60", "--max-time=580"]},
     {"name": "tracewright", "command": ["/opt/x/tracewright", "-de", "{dsn}", "-do", "{ses}", "--time", "580"]}
   ]
   ```
   `router` names a router of `tools/routers.py`, run with Via's own
   command line (`--passes`, `--threads`); `command` is any program that
   reads `-de` and writes `-do`, with `{dsn}`, `{ses}` and `{dir}` (the
   run's folder) replaced. A name of 2 entries, a command without
   `{dsn}` or `{ses}`, or a router Via does not have is refused (exit 1).
2. One line per run: `bench <board> <name> run <n>: <s> s, <u> unconnected,
   <e> DRC errors, <v> vias, <mm> mm of track`. A session is read with
   `merge_ses` into a fresh load of the design, the board is written with
   its pours filled and stitched, and KiCad's DRC counts what it finds.
   `no session` or `error` is a run not judged: exit 2.
3. A run past `--time-limit` is asked to stop (SIGTERM to its group), then
   killed 10 s later. fastroute and Tracewright write their best board on
   that signal, so a stopped run can still be judged; its time cell says
   `(stopped)`. FreeRouting writes its session only at the end.
4. `<out>/dsnbench.md`: 1 row per run (time, peak memory, unconnected,
   DRC errors and their kinds, vias, track length, the session's hash,
   whether run N wrote run 1's session), then the best run of each board.
   Each run's folder `<out>/<board>/<name>/<n>/` holds its DSN copy, the
   session, `router.log`, the board with `drc.json`, and `run.json`.
5. The bench's numbers say which router joins more; a router becomes a
   board's default only by the rule of "Steps, the routing benchmark".

What the bake-off of 2026-12-10 measured on Via's own boards (1 DSN per
board, 600 s limit, each run twice; every pair wrote the same session or
board both times, except fastroute stopped by its own 580 s budget on
universal-controller, 313 and 320 vias, and Tracewright DSN on
snapdragon, 494 and 492 vias, at 518 and 548 s).
Unconnected / DRC errors / time; `bare` is the board with every `d.track`
and `d.via` taken out:

| Board | FreeRouting 1.9.0 | FreeRouting 2.6.0 | fastroute 0.2.0 | Tracewright 0.1.1 DSN | Tracewright 0.1.1 native |
|---|---|---|---|---|---|
| ring-mouse v0.5 motion | 0 / 0 / 8.8 s | 0 / 0 / 7.4 s | 0 / 0 / 0.8 s * | 0 / 0 / 0.4 s | 0 / 0 / 0.4 s |
| ring-mouse v0.5 radio, bare | 19 / 0 / 11.2 s | 2 / 0 / 84.7 s | 18 / 0 / 4.0 s * | 17 / 1 / 2.6 s | 1 / 0 / 5.4 s |
| fan-bulb v0.1 driver, bare | 37 / 0 / 160.6 s | 0 / 0 / 89.5 s | 20 / 0 / 18.2 s * | 0 / 9 / 24.8 s | 0 / 5 / 5.0 s |
| universal-controller v0.3, bare | no session in 600 s | no session in 600 s | 6 / 0 / 580 s * | 6 / 0 / 565 s | 0 / 0 / 375 s |
| snapdragon-dev-board v0.2, bare | no session in 600 s | no session in 600 s | 22 / 59 / 580 s * | 11 / 199 / 518 s | 0 / 199 / 74 s |

`*` fastroute on a copy of the DSN whose padstack names have no `.`:
it ports FreeRouting's `name.replaceAll("\\.\\d+", "")`, so Via's
`Pad_rect_0.625x0.35_SMD` and `Pad_rect_0.35x0.625_SMD` become 1 padstack
and it routes into pads (on Via's DSN as written: 1 / 11, 17 / 8, 20 / 17
on the first 3 boards). Tracewright reads no keepout area and no
`class_class` clearance from a DSN (the driver's 9 errors are its "HV to
logic 0.8 mm" rule); native, it reads the board and its rules. In both
modes it broke the fab's inner hole-to-copper rule on snapdragon (199
errors of Sierra's 13 mil `inner drill to copper`). fastroute's 580 s is
its own `--max-time` budget: it wrote its best board then.
fastroute narrows tracks below the class width to reach pads
(snapdragon: 57 `track_width` errors). Tracewright's native
output is a `.kicad_pcb`, not a session: `design --route --router
tracewright` hands it a copy of the board ("Steps, a board router").
Since that bake-off the DSN's padstack names hold whole micrometres
(`Pad_rect_625x350_um_SMD`), so the `*` copy is no longer needed.
Peak memory: FreeRouting 0.5 to 1.2 GB, Tracewright DSN 7.1 GB on
universal-controller.

## The rules around a route

These are Via's, not the router's. A second router runs inside
all of them; `tests/test_routers.py` holds each with a stand-in router
(a program that writes a known session), so none of them needs a real
router. The number is the test's rule number.

Before the route:
1. The DSN is written from the design in the same command, over any DSN
   left in `build/route` (P4 step 1). A `<board>.rules` beside it is
   removed before the router starts: FreeRouting 2.5.0 reads one when
   none is named and applies its clearances, net classes and vias over
   the DSN's (its `command_line_arguments.md`, the `-de` entry).
2. A session left by an earlier run is removed before the router starts;
   a router that writes none has failed.
3. An absent router skips the route as an absent engine (exit 2), names
   what is missing, and writes no file: a routed board stays as it was.
4. `--order` with `--seed` is refused before the router runs (exit 2).
   Also before the route, and not the router's: via sizes against the
   board's rules and hand vias' places (M46, M40, M41), parts in a
   keep-out or off the board, floating inputs, simulation problems; each
   makes the run red.

What the router is handed (the DSN):
5. A poured net (`d.zone`) is a plane: the router routes no track for it
   (P4 step 12).
6. Hand copper (`d.track`, `d.via`) is fixed wiring, `(type fix)`.
7. The router's echo of hand copper is dropped on the way back, and a T
   onto a hand track is split into 2 proper ends.
8. A seed (`--seed`) goes in held as `(type shove_fixed)`; its loose ends
   unfixed; what is left out is counted (M89, M147).
9. `--order` runs the router once per stage (pours, fan-out, pairs,
   rest), each DSN listing its nets and the ones before.
   Also in the DSN, held by `test_routing.py`: each via's and drilled
   pad's copper grown by the layer's hole clearance (M79), the net
   classes' widths and vias, and the vias reserved beside island pads.

The run:
10. Passes (`--passes`, `-mp`, default 60), threads (`--threads`, `-mt`;
    `-mt 1` for FreeRouting 1.9.0 when none is named), `-dct 0` (no 20 s
    dialog wait), `-us greedy -is prioritized`, the settings folder of the
    route's own and `-inc` for the hand classes are Via's.
11. The time limit (`--timeout`; for `design --route` with none given,
    120 s and 20 s for each pad-to-pad connection, 900 s at most) stops
    the router and every process it started; nothing is read, since a
    session is written only at the end (M128). 1 line, exit 1, no board
    written; with no `--timeout` the line names the board's size and what
    to try. A router that read its board with a warning and does not start
    routing is stopped 5 s after the warning (M335). On Linux and
    macOS the router's process group gets SIGKILL; on Windows
    `taskkill /T /F` ends its tree (held there only by a stand-in so far).
12. FreeRouting 1.9.0 runs under `xvfb-run` where there is no display.
    FreeRouting 2 runs with `--gui.enabled=false` and needs none.
13. The router's output is kept in `build/route/freerouting.log` (a stage's
    in `<name>.<n>-<stage>.log`), and the `routed:` line names it.
14. A router that fails (exit code not 0) is 1 line, `route failed: ...`,
    exit 1; nothing is merged and no board is written.

What is read back:
15. The router's own count is the verdict: above 0, exit 1 and a red
    last line. FreeRouting 2.5.0 and 2.6.0 write it in their score, `(N
    unrouted and M violations)`, after `final score:` (a stage's end) or
    `with the score of` (the window's worker in 2.5.0, an optimizer pass
    in 2.6.0); the last such line counts. Its `M`
    is printed as `router violations: M ...; not judged here`: the DRC
    judges clearances. FreeRouting 1.9.0 writes no count: rules 16 and 17.
16. No count and no copper on any net that needs it: every connection is
    counted open (each net's pads less 1).
17. No count and some copper: the routed line says `DRC decides`, and the
    command claims no count of its own.
18. The DRC decides what stayed open: `workcenter design --route` reads
    KiCad's DRC of the board it wrote and prints `route: N unconnected`,
    exit 1 above 0 (User round 1, C); `workcenter drc` counts the same
    unconnected items on the written board (P4 "Done when").
    Also after the route, held by `test_routing.py` with the real router:
    pours filled, a via dropped through each island, and the route run
    again with vias reserved, up to `--rounds` (default 4); it stops
    early when no island is left or no via can be reserved.

The second router:
19. `--router freerouting2` runs FreeRouting 2.6.0's command line: `-de`,
    `-do`, `-mp`, `-mt 1`, `--gui.enabled=false`,
    `--usage_and_diagnostic_data.disable_analytics=true`, a temporary
    folder of the route's own and its settings folder in
    `build/route/freerouting2`; no `-dct`. 2.6.0 logs `-mp` and `-mt` as
    deprecated in favour of `--router.autorouter.max_passes` and
    `--router.max_threads` and still reads them. A 2.5.0 jar gets `-da`.
    Every other rule is the same code.
20. On a Java older than 25 it is an absent engine: its classes are of
    version 69, which Java 21 (65) cannot read.

The router of a command, and the board it writes over (M369):
21. No `--router` is `auto`, for `design --route`, `check` and `autoroute
    --apply`; `freerouting`, `freerouting2` and `tracewright` each name 1
    router. Without Tracewright `auto` is FreeRouting 1.9.0's route, byte
    for byte, and never fails for that alone. Every route prints `router:`
    and why (`auto took FreeRouting 1.9.0 alone: Tracewright is not
    installed (...); `<installer> --tracewright` installs it`, `FreeRouting
    1.9.0, named by --router freerouting`), also one that was skipped,
    refused or failed; the JSON holds it as `route.chosen` and the timing
    log as `router`. A route that leaves the board it writes over worse,
    more connections open (KiCad's count) or as many and more DRC errors,
    is not kept: the board is written back as it was, the route's board is
    kept in `build/route/rejected/`, exit 1, and `route: not kept: it left
    N unconnected and E DRC error(s) where <board> held M and F` names
    both. The first route of a board, a route of other parts (a part added,
    left out, moved, turned or wired to other nets: `kicadgen.board_parts`),
    and a board made under another project file, rule file or schematic, or
    with another outline, pour or rule area (`kicadgen.board_frame`), are
    not compared: `route: not compared: ...` says why (M371). Without
    kicad-cli (found as doctor finds it) a route of the same design is not
    judged: the board stays, the route's board is kept in
    `build/route/rejected/`, exit 2, and `route: not compared: kicad-cli is
    not installed, ...` says so (M374).

## The rules around a board router

The same rules, for a router that reads the board file (rule 13 holds
for the DSN routers too);
`tests/test_boardrouter.py` holds each with a stand-in
(`tests/routers/boardstandin.py`).

1. The router gets a copy of the board and of the project file in
   `build/route/<router>/`, written by the same command, and writes
   `<name>.routed.kicad_pcb` there. It never touches the project's board.
   The copper it added is read into the design, which writes its own
   board: pours filled, islands stitched, a via reserved and the route
   run again, as for a session.
2. Passes (`--passes`, its `--iters`), threads (`--threads`; 4 when none
   is named, since its own default is the machine's CPU count), a time
   budget of three quarters of `--timeout`, and the routing layers (`--layers`: a plane
   layer takes no track) are Via's. No `--rip-up`.
3. Copper the design holds stays as drawn: each net of a hand class is
   named with `--skip-net`, and a routed board that does not start with
   the copper it was handed fails the route. So does copper the router
   drew on a net of a hand class, a track over a hand track of another
   width, a via that is not through (blind, buried, micro, or not from
   the first copper layer to the last), a pour the design does not hold,
   and a part it moved: the design writes its own pours and places its
   own parts.
4. The copy holds what the router would otherwise not keep: a keep-off
   round each hole without copper, and the largest hole clearance of any
   layer in its project file.
5. An absent router skips the route as an absent engine (exit 2) and
   names `TRACEWRIGHT`; Via fetches nothing.
6. A router that fails, or writes no board, is 1 line, `route failed:
   ...`, exit 1; a routed board an earlier run left is removed first.
   Copper on a net the design lacks fails the same way.
7. The time limit stops the router and every process it started; nothing
   is read.
8. `--order` and `--seed` are refused before the router runs (exit 2).
9. The DRC of the written board is the verdict: it says what stayed
   open. The router's own count is on the `routed:` line; where the 2
   differ, 1 `route:` line names both and says the DRC's decides. Only
   with no DRC (no kicad-cli) is the router's count the verdict.
10. The `repeat:` line hashes what the router was handed and the copper
    it gave back; a run that ended at its budget says so.
11. Via's own DRC judges the board: its errors are counted by kind, and
    each rule the router's own copper broke is a `router rule:` line and
    makes the run red. An error of copper the design drew is counted and
    is not the router's: the DRC gate judges it, as after any route.
    A track is the design's when it lies along a hand track of its net
    and layer (a hand track split where the router joined it stays the
    design's), and the router's otherwise, even where it starts on a hand
    track's end.
12. `--router auto` picks by `Design.route_load()` and says which router
    ran and why; where both ran, the better board stays, by the DRC's
    count of open connections (the router's own only without a DRC),
    then its errors. Where the second router failed, in any round, or
    is no better, the first route's board is written again with its
    islands, so the board on disk is the one the lines describe.
13. No router places a via under a text of the legend: the legend check
    fails a text whose box a via's hole enters, and no router reads the
    silkscreen. Each text's box (`d.text`, the title, a designator or value
    that stays where it is), drawn in by size / (2 sqrt 2) - drill / 2 of
    the via where that is least (so a via that stands off a corner of the
    area keeps its hole's square out of the box too), is a via-only rule
    area in a board router's copy and a `via_keepout` in the DSN
    (`Design.legend_keepoffs()`); tracks pass, and the design's own board
    holds none. Via's own vias keep out of the same areas: a via reserved
    beside an island's pad, and each stitching via (the stitch search is
    handed them as keepouts). A designator the placer lays again after the route
    gets none. Where a connection stays open with such a text on its way,
    1 `legend:` line names the text: move it (`d.text`, `d.designator`).
14. The guard round a route holds before a board router too: hand copper
    `Design.route_problems()` names is a `route refused:` line before any
    file is written or any router starts (exit 1), and `--router auto`
    tries no second router on it. With no `--timeout` the time limit is
    the one for the board's size (`routers.sane_seconds`), the budget three
    quarters of it, and the stop says where the limit came from.
15. A route `workcenter check` asks for keeps the routed board, its
    statistics and its log in `build/route/sessions/<router>/` under the
    hash of all the router was handed, its name and its version among
    them, and reads the kept one again for the same input; a run that
    ended at its budget is not kept. Each router run is a stage of the
    timing log (`route: <router>`), and the fill of the copy's pours too
    (`route: fill`).

## Known behaviour

- FreeRouting 1.9.0 shows a message dialog after a board it read with a
  warning or an error (`BoardHandling.import_design`: its log entries'
  counts, then `JOptionPane.showMessageDialog`), and under `xvfb-run`
  nobody clicks it: the run lasts to its time limit. Seen for a via on a
  net the network lacks (`net with name '/X' not found`), 2 vias at 1
  point (`Multiple vias skipped`), a track end on or past the board edge
  (`wire corner outside board`), a track joined at a corner of a closed
  loop of hand track (`The normalization of net '/X' failed`) and a plane
  of 2 points (`IntPoint: p_x is out of range`). `design --route` refuses
  each before the router starts and stops the router on any other such
  warning (`tests/test_routeguard.py` hands the router each board). A
  warning logged after `Starting auto-routing...` shows no dialog.
- FreeRouting writes session coordinates at 10 times the declared
  resolution. The merge takes the scale from the session's placement
  block, which echoes component positions it knows. Trust the DRC, not
  the resolution token. A session with no placement block (Tracewright
  0.1.1 writes none, with FreeRouting's 10-times numbers) is read at the
  declared scale or 10 times it, whichever puts every point on the board.
- The default engine is FreeRouting 1.9.0. Release 2.1.0 checks GitHub for
  updates and, when that fails, sleeps forever after routing without
  saving the session; `install.sh` pins 1.9.0 for that reason. Pass
  `--passes` to trade time for completion. Releases 2.2.2, 2.4.1 and
  2.5.0 hold class files of version 69 (the header of
  `app/freerouting/Freerouting.class` in each jar); Via's
  Java 21.0.13 reads up to version 65 (`java -XshowSettings:properties
  -version` prints `java.class.version = 65.0`). None of them has been
  benchmarked.
- `-da` (2.5.0) and `--usage_and_diagnostic_data.disable_analytics=true`
  (2.6.0) stop FreeRouting 2's usage data, not its version check. No
  flag or setting stops that: each run asks api.github.com for the latest
  release, under its own User-Agent `Freerouting-Version-Checker`, not
  Via's `ee-workcenter/1.0` (read with `javap` in
  `app.freerouting.Freerouting` and `app.freerouting.util.VersionChecker`
  of the pinned jar). It runs on a daemon thread with a 5 s timeout, so it
  does not hold the route as 2.1.0's did.
- Per-net widths and vias come from `d.net_classes`; FreeRouting honours
  them through DSN classes. The DRC checks them through the project's
  net class patterns.
- A `d.zone` pour is a plane to the router: it routes no track for that
  net and treats its pads as connected. Other nets' tracks cross the
  plane and KiCad fills around them, so a pad can end up on an island.
  After each route the design command reads the filled board with
  KiCad's `pcbnew` module, drops a via through every island it can, and
  for the rest reserves a via beside the pad and routes again (up to
  `--rounds`, default 4). What it still reports as an island needs a
  placement change.
- Hand-routed tracks and vias go to the router as fixed wiring. The
  session echoes them, sometimes cut at another point or extended into a
  pad centre; the merge drops the echoes and splits a track where the
  router joined one onto it, so the DRC sees no dangling ends.
- Seed copper (`--seed`) that connects goes in as `(type shove_fixed)`:
  FreeRouting may push it aside but never rips it up or reworks it. Seed
  copper that hangs from nothing (a moved part's old tracks) goes in with
  no type, unfixed: the router extends it to the part's new pads or
  removes it as a tail. Seeded all unfixed, Last Hit v0.16's display board
  kept 85 of v0.15's 117 router tracks, where an unseeded run kept 116;
  held, it keeps 116 and the base board 76 of 87 (63 unseeded).
- A hole keeps each layer's hole clearance from other nets' copper (a
  fab's `(layer inner)` rule, Sierra's 13 mil). FreeRouting 1.9.0 knows
  copper clearances only: a `via_wire` clearance in the DSN's structure
  changes nothing, and one in a net class covers that class's own vias
  and wires, not a via beside another class's track (measured on a
  fixture). So the DSN grows each via's and drilled pad's copper on the
  layers where the hole rule is the larger one (a 0.6/0.25 mm via is
  0.6104 mm on In2 at a 0.15 mm clearance); the DRC sees the real via
  (M79).

## Checks

- DSN, SES, and the log stay in `build/`, never in the repository.
- A routed board goes through `board-gates` before it is called done.
- The `.kicad_pcb` is regenerated from the design, never patched by hand.
