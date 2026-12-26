# PROCESSES.md — the checklists you follow

Every process here exists because a mistake in `MISTAKES.md` cost real
time. They are binding the way `AGENTS.md` is: before you do a thing a
process names, you follow its steps, in order, and you do not call the
thing done until its "Done when" line holds. A process you cannot follow
is a blocker to report, not a step to skip.

`make verify` checks that every mistake names a process that exists, that
every mistake above M443 names what in the repository prevents it (P13),
and that every process says when it is done.

Numbering is permanent. A process is never deleted; one that no longer
applies is marked retired with the date and the reason.

## P1 — Pad geometry before a hand route

When: before `d.track`, `d.via`, `reserve_vias`, or any coordinate that
must clear or land on a pad.

1. Read the footprint with `python3 tools/kicadgen.py footprint Lib:Fp`.
   List every pad, including a connector's unused ones (USB-C D+/D−,
   shield, mounting holes).
2. Generate the unrouted board and run `workcenter drc .`. The report
   names each pad with its board position. Those positions are the only
   source for a coordinate; never a position computed in your head. In a
   design file `d.pad_at(ref, number)` gives the same position, and a
   track written with it moves with its part. A part moved in the same
   change is regenerated and its pads read after the move; tracks typed
   as numbers are never written in the edit that moves it.
3. A part on `B.Cu` is mirrored about the X axis: at rotation 0 its pad 1
   is on the left and its pads' y are flipped. Confirm against the DRC
   report, every time.
4. Track widths come from the pad: the widest track into a pad is pitch
   minus pad width minus 2 x clearance. A sense tap on a heavy net is
   drawn thinner with `width=`.
5. End a track on the pad centre, when the track is no wider than the
   pad. A wider track starts at the pad's edge on the side it leaves by:
   its round end reaches half its width past where it starts (M152). Route one net, run `workcenter drc .`,
   read every clearance line it prints, fix, then the next net.
6. A via is on every copper layer. Before writing `d.via`, look at what
   sits on the other face and the inner layers at that spot; then
   `workcenter design` lists every hand via that hits a pad, a track, a
   via, a keep-out or the edge (and exits 1). Fix those before routing.
7. A slot's or an oval pad's long axis comes from the placed board as
   well: the footprint file draws it at rotation 0. Read the hole's size
   and the footprint's rotation from the generated `.kicad_pcb`, turn the
   slot by that rotation (and mirror it for `B.Cu`), and draw a keep-out
   round it from those ends, never from the footprint file (M57).

Done when: the pre-routed board's DRC shows only unconnected items and
`workcenter design` reports no via problem.

## P2 — CI and install steps

When: writing or changing a workflow, `install.sh`, `environment/setup.sh`,
or any step that downloads, installs, or runs for more than a minute.

1. Output stays visible. Never `>/dev/null` a network or install step;
   print a line per fetched package, downloaded file, or finished stage.
   A filter in a pipe flushes per line (`grep --line-buffered`, `sed -u`,
   `awk` with `fflush()`), and its pattern is tested against the tool's
   real lines with a slow producer, each line arriving as it is printed
   (M86).
2. Non-interactive: `DEBIAN_FRONTEND=noninteractive`, `-y`, explicit
   `Dpkg::Options` for config prompts. Nothing may wait on a terminal.
3. A timeout on every long step (`timeout-minutes`, `curl --max-time`,
   `--connect-timeout`, `--retry`, apt's `Acquire::http::Timeout`).
4. Assume nothing about the host: not the default `python3`, not that
   `add-apt-repository` works, not that a keyserver answers quickly.
5. The verdict steps (gates, verify) come before convenience steps
   (artifact upload, render for humans). A convenience step is
   `continue-on-error: true` with a short retention; it must not turn a
   green verdict red.
6. After pushing a CI change, watch its run to the end. A run that
   looks stuck is read, not waited out: fetch the job log and find the
   last line printed.
7. A step that loops over versions, folders or boards grows with each
   one: run each item as a matrix job under its own limit, not all of
   them in 1 step. A green run is read for its time too: a step that
   used more than half its limit is split or given room before a merge
   rests on it (M180).
8. A test of a workflow step runs the step's own text with a stand-in
   for every command whose answer depends on the machine (`docker`,
   `find`, `id`, the user's name, the network), so that the test holds
   the step's logic and never the machine it runs on: the same on a
   runner, in the image, as a user id with no name. Each such command's
   failure is a case. A command whose failure must stop the step runs on
   its own line (`me=$(id -un)`): inside another command's arguments its
   exit status is lost under `bash -e` (M269).
9. A step that changes where a download comes from keeps the old source
   as a fallback: it orders the sources, and does not replace one by
   another. Where the tool has a fallback (apt's mirror list), read how
   long it waits on a silent source before it moves on: per try, per
   file, and for every file that queues on that source in turn. Bound
   that sum within the step's own bound, with a test that computes it
   from the step's constants (M285).
10. A workflow's own job is not repeated inside the health gate's test
    run. A test that does that job (a whole image build) runs only when a
    variable asks for it by name, its skip names the workflow and the 1
    command that runs it, and the workflow checks every thing the test
    checked, with no `continue-on-error` on the job or those steps (M287).
11. A check that a program can do its job looks where that program loads
    from (the JVM Via records, not any folder under /usr/lib/jvm). A claim
    about a package's files names its file list
    (`/var/lib/dpkg/info/<package>.list`) or packages.ubuntu.com. A change
    that moves which program a tool runs gets, before its first run on a
    CI runner, a test with a stand-in that runs but cannot do the job (a
    JVM without `lib/libawt_xawt.so`) and a test of the check with what the
    runner carries beside it (another vendor's JDK under `JVM_DIR`); its
    tests skip on the product's own pick, never on whatever stands first
    on PATH. Every command that runs the program, and doctor, read that 1
    check (a second reader found `workcenter autoroute`, the router and
    doctor judging the java in 3 ways) (M289).
12. A host chosen by a sample is a first guess. A transfer that has a
    bound watches its own progress, and ends a pass that cannot finish in
    the time left at the rate it gets, so that the next pass, or the next
    host, has time. A setting written for a step is checked in that
    step's own log: a later command line can override it (M301).
13. Every transfer of a step gets the same bound, retries and watch as
    the one that failed: list the step's downloads by name before the fix,
    and the job's worst-case test sums each of them, with the figures of
    the newest passing log (M303).
14. A bounded try keeps its evidence: when the bound ends it, it prints
    the program's own last lines and what had not answered. A red CI run
    uploads the gate's kept folder as an artifact, bounded in size and
    days (M304).
15. A test of an order runs on an input whose orders differ: the order
    the list is written in, and the order the program that reads it uses
    (apt asks a mirror list's hosts by priority, not by line). When 1
    program hands a list to another (a hook, a command named in a
    variable), 1 test runs the real callee on the caller's real list and
    checks what it did, not the arguments it got (M308).
16. A download is checked with the request the installer sends: its
    user agent and its headers. A server can answer a browser's or a
    shell's agent with a page, so a check with curl's own says nothing of
    PowerShell's (M320).
17. A step that ends in a write to GitHub (a tag, a release, an image) is
    a workflow's, with the least permission that does it, never a line
    that hands it to a person or a session: name who does it and with
    which right, and look at the result (`git ls-remote --tags origin`)
    before the step is called done. A write made with a workflow's token
    starts no other workflow by a push: the workflow does itself what the
    others would have done (M389).

Done when: the run is green, its log shows progress lines in every long
step, no step used more than half its limit, and no step depended on a
terminal; each test of a step stands in for every command that reads the
machine, and makes each fail.

## P3 — Design rules before geometry

When: starting a board, or changing clearances, text sizes, or net
classes.

1. Set `d.rules`, `d.net_classes`, `track_width`, `clearance`,
   `edge_clearance`, via sizes first, with the fab's limits in the README.
2. Silkscreen text is at least the fab's least height and stroke (0.8 mm
   and 0.0762 mm when the design names no fab): the DRC gate fails a
   smaller one whatever `d.rules` says. Set `d.place_designators = True`
   so the generator places each designator (the `legend` skill).
3. Generate and run `workcenter erc .` and `workcenter drc .` on the
   unrouted board. Every error except unconnected items is a placement or
   rule mistake; fix it here, not after routing.
4. List the area rules before placing: each keep-out, what it forbids
   (tracks, vias, pours) and on which layers. A keep-out that forbids
   vias forbids them on every layer, since a via passes them all. Mark the
   via-free areas; a part placed in one is wired out on its own face to a
   via outside, so give it a path there. A keep-out added to a placed
   board gets the same check: list every pad inside its polygon with
   `workcenter inspect list . --box X0 X1 Y0 Y1` and give each a path
   out before the route (M137). List it with no `--layer`: a keep-out on
   one face that bans vias holds the other face's pads too, and a pad of
   a poured net counts, since it reaches the pour through a via beside it
   (M138). A pad outside a keep-out whose way out passes it needs a
   track's room there (2 clearances and a width), and a small part in a
   packed row needs room for its ground via, or a filled via in its pad:
   the courtyards and the unrouted DRC see neither (M213).
5. Via sizes are rules too. The default via, each net class's and each
   hand via must meet the board's minimum hole (0.3 mm), minimum via
   (0.5 mm) and annular ring (0.1 mm), as `Design.board_rules()` gives
   them with `d.rules` laid over. The router places most vias, so the
   unrouted DRC of step 3 cannot see them; `workcenter design` checks the
   sizes (`Design.check_via_rules()`) and exits 1 before routing. A
   smaller via needs the fab's limit in the README and `d.rules` set to it
   (M46).
6. A rule file only adds floors. In KiCad a custom rule in a `.kicad_dru`
   overrides the board's own constraints and every net class's, so a
   rule with no layer and no condition replaces them all, looser or not.
   A fab's board-wide limit goes into the board's minimums
   (`Design.board_rules()`), never into the rule file; a rule that stays
   is at least as strict as the board setting it shadows. To prove it,
   take the rule file away from a copy of the board and run its DRC: no
   new error may appear (M62).
7. A hole is a place for metal, and KiCad does not know it. Before the
   placement, state for each mounting hole the fastener, the metal on each
   face and the bond, from the requirement (an enclosure on earth, a
   panel's 0 V that must not meet it), and place it with
   `d.mounting_hole()`. Run `workcenter inspect holes .` once the pours are
   filled, and read each hole's distance on every layer, the inner ones
   too. A sentence of a README that says something is isolated, bonded,
   kept apart or protected names the gate, the deck or the test that
   holds it. Where nothing does, add the check, or write that nothing
   holds it. A default a KiCad rule is happy with is not evidence for the
   sentence (M430).
8. Give each fast net (a clock, a USB or serial pair, a switching node, a
   flash chip's lines) a ground plane on the next layer before the route:
   `workcenter drc` prints `return path gap` for one that has none (M391).
9. For each check of an engine that a gate relies on, write down whether
   it is on, at what severity, and what the gate does with it. A check
   the gate relies on is judged from the board, not from the engine's
   severity: KiCad's warnings on stubs, dangling vias and floating copper
   are failures of the DRC gate's `copper` lines (M395).
10. A check that needs a declaration has a second half that finds what
    should have been declared and was not. A project that says nothing
    gets a fail or a `not judged` line, never silence (M391).

Done when: ERC 0/0 and DRC shows only unconnected items before the first
route, `workcenter design` reports no via problem, the via-free areas
are named in a comment in the design file, and `workcenter inspect holes`
fails no hole.

## P4 — Before every route

When: about to run `workcenter design --route` or `workcenter autoroute`.

1. Regenerate from the design file in the same command. A DSN from an
   earlier generation routes against parts that have moved and ships
   shorts that look like the router's fault.
   A design placed by rules reads its places from
   `build/place-cache.json` when nothing the placer reads changed (a
   value or a schematic place is not read) and checks every rule on them
   again; `placed: ... cached` says so, and `--no-cache` places again
   (M349).
2. P3's "Done when" holds on this exact design.
3. One route per design change. Its verdict is the exit code: `workcenter
   design` exits 1 on a hand via its own check refuses (a `via:` line)
   even though it writes every file (M85). Read the printed summary:
   segments, vias, rounds, islands. Then `workcenter drc .` for what
   stayed open.
4. kistack's placement checks before the route run at the board's own
   limits or stricter (`--track --clear --via --edge` for a board with a
   `.kicad_dru`). `--rules-override` is used only when the user asks for
   it (kistack's layout-placement skill); a result it produced is
   discarded (M66). Before a grid router or FreeRouting runs on new
   parts, every new courtyard is checked against every other: a
   router's failures near 2 parts on each other read as routing
   problems (M155).
5. A route run only to evaluate (an archived version, a what-if) writes
   with `--out` to the scratchpad: without it `workcenter design` rewrites
   the project's KiCad files in place (M67).
6. A board of more than about 50 parts routes with `--passes 12` to 20
   and a `--timeout` of an hour, in the background. FreeRouting writes its
   session only when it ends, so a run the timeout stops leaves nothing:
   60 passes on 140 parts ran past the 15-minute default (M128). A route
   seeded from a previous one can lose connections its seed had; it is no
   way to finish a board (M147). A board of 60 connections or more to make
   goes to the board router first under the default router, `auto`, where
   `workcenter doctor` shows `tracewright ok`: it finished every dense board
   FreeRouting 1.9.0 left open. FreeRouting routes it only where the board
   router fails (M371). Name no `--router` unless the step needs 1
   router: a plain `check` with FreeRouting alone wrote 7 open connections
   over a board Tracewright had routed (M369).
7. A route that leaves a link open: read `AGENTS.md`'s landmine row "FreeRouting
   gives up" before routing again. More passes give the same board. Route
   with the default router, `auto` (Tracewright where doctor says ok); then follow each
   `open:` line (a hand class, a walled pad, no lane, the placement). Draw by
   hand only a net of a `route="hand"` class, or one both routers left open
   after a placement change, and name that in the commit (M132).
8. On a shaped outline, render the unrouted board once and look before the
   first route. The generator's part check and the DRC read the outline's
   bounding box, so a part off a notch or a grip says nothing (M135).
9. When 2 routes leave connections open at the same chip, add room before
   drawing links: inner layers, narrower classes for the nets that enter its
   pins, its decoupling moved off the pin rows, then route with `auto`. A
   link is drawn by hand only as step 7 says (M136).
10. A part of 0.65 mm pitch or finer stands at a multiple of 90 degrees.
    FreeRouting 1.9.0 reached none of an MSOP's pins at 26 degrees and all
    of them at 0 (M142). A board that turns its parts with a curve turns
    its passives and leaves its fine-pitch parts square.
11. A fine-pitch part (0.5 mm pitch or less) gets a way out for each of
    its supply pins before the first route: past the pad's outer end, or
    inward to a via inside the ring of pads, with no pad of another net
    across it closer than a via and its clearance. Its capacitors sit
    beside those ways out with their supply pads toward the pins, and its
    crystal clear of the pin rows. Read the pads with `workcenter inspect
    list --box` round the part (M146).
12. A net that spans the board and carries a supply (a 12 V or 3.3 V
    rail to slots and connectors far apart, a regulator's input across a
    row of stages) is a pour on a layer the design gives it, drawn by the
    design, and goes to the router as a plane net: 1 pin, its vias
    obstacles. A motherboard's 4 supply nets as tracks ran 20 minutes
    without finishing a pass, twice (M150). A plane layer in
    `plane_layers` is not in the router's file at all: its net goes to
    the router as tracks unless the design's `dsn()` says otherwise (M207).
13. A net cut to 1 pin leaves its other pads out of every net class: the
    router keeps only its default clearance from them, and a class-pair
    rule (`class_class`) that keeps a switch node 0.8 mm from the logic
    stops reaching the plane net's pads. Where such a rule names the plane
    net's class, give the router the plane layer as a `power` layer with
    the net's `plane` on it instead, every through-hole shape on that layer
    too: its pads keep their class and it has nothing to route (M208).
14. Run the checkout's own tools: `python3 tools/workcenter` from the
    repository, or the installed `workcenter` only after `workcenter doctor`
    names the checkout as its source. A container image holds the copy of
    the tools it was built from. Read step 6 as the file says it now, not
    as an earlier session remembered it (M215).
15. A parser of a tool's output is tested on a line in the tool's own
    format, quoted with its source (a class or a document) and the tool's
    version, never on a line the test's author wrote (M234).
16. A route that prints nothing for 30 s on a board of a few parts is not
    routing. Stop it and read `build/route/freerouting.log`: a `WARN` or
    `ERROR` line before `Starting auto-routing...` means FreeRouting 1.9.0
    waits at a dialog. Do not raise `--timeout` and do not run it again
    unchanged. `design --route` refuses the hand copper known to do this
    (`route refused:` names the net, the item and the fix) and stops the
    router 5 s after any other such warning; a new warning it stops on gets
    its fixture in `tests/test_routeguard.py` and its check in
    `Design.route_problems()` in the same change (M335).
17. Before a router's numbers from outside `design --route` are used (a
    bake-off's native run, a router's own command line, another tool's
    report), hold its output to each rule of the autoroute skill's "The
    rules around a route" that KiCad's DRC does not judge: no track on a
    plane layer, hand copper as drawn, the layers it was told. A DRC
    report of 0 unconnected and 0 errors is not that check (M344).
18. A new choice in a block, the placer or the generator leaves its note
    at the point it is made: a sum with its source in square brackets,
    `decisions.pick(refs, where, missed)` for a part taken from a stock
    (`tools/decisions.py`).
19. Before `workcenter design` runs on a board a person edited in KiCad,
    lock what they changed (`workcenter lock <project> REF...`, `--net
    NET` for copper). `design` writes the board over, and only a lock
    brings the edit back.
20. A crystal stands beside its 2 pins before anything else is placed:
    its wires under 10 mm, its capacitors at its pads, ground under it, a
    keepout over it on the other layers. `workcenter drc` prints `crystal
    layout` (M392).
21. A claim in a design file's comment about where copper is not ("cut
    away under", "kept clear of") is checked on the filled board file, by
    a gate or a test, before the board is called done. A rule area made by
    `Design.keepout()` does not stop a pour: give the pour a polygon that
    ends there (M393).
22. Run `workcenter drc <fixture> --strict` on each fixture board written
    again, before its commit: 0 fail of 1 check's own sweep is not the DRC
    gate's (M397), and a board routed before its design file's last change
    is another board (M421). Run it before any test reads that board too: a test
    run that waits behind a route starts only when `design` exited 0 and
    that `drc` passed (M401).
23. Before the first part is placed, state in `mechanical.json` what the
    board goes into: the space its enclosure leaves, or that it has none;
    the edges and the side its user reaches; who assembles it (the
    `board-gates` skill, "The mechanical checks"). Put each edge
    connector's drawn `PCB Edge` line on the board's edge, its mouth
    outwards, and leave its plug's way free. Leave room for 3 fiducial
    marks a side where a machine places the parts (M404, M407).
24. A zone keeps its thermal relief. KiCad's `starved_thermal` is answered
    by a narrower relief or by a track of the pad's own, never by
    `connect="solid"`. A pin that needs solid copper has its current in
    `ratings.json` (M409).
25. Copper keeps the fab's published distance from the edge and from a
    hole with no plating, whatever the project's own minimum is. A ceramic
    capacitor stands 5 mm from a screw hole and from a break line, or lies
    along the line (M408).
26. A fixture is written again by the command its generator's first
    lines give, 1 fixture at a time or by a list of names, never by a
    loop over every folder a pattern matches. `git status --short
    tests/boards` after the run shows no file a fixture did not hold
    before (M416). A list of names is read against `git ls-files` first:
    a fixture that holds a schematic and no board is written with its
    board, which is then taken out by name before anything is staged
    (M425).
27. Before the route, run `workcenter erc <project>`: it costs seconds
    and names each crossed signal, each input nothing holds and each pin
    with no state at power-up. A crossing found after the route is a new
    route (M419).
28. Before the route, each supply pin has its own capacitor beside it: the
    same rail, the part's own ground, the rail pad turned to the pin, a
    via or the pour at the ground pad. A debug header or test pads go
    down with the microcontroller. After the route, read the DRC gate's
    `decoupling` and `debug-access` lines: a capacitor beside its pin can
    be 50 mm of track from it, because the router joins a net and does
    not know which pin a capacitor is for. Turn or move the capacitor, or
    draw the track with `d.track`, and route again (M419, M421).
29. A switching regulator is placed in this order: input capacitor at the
    input pin, on the regulator's face; diode; inductor; output capacitor
    behind the inductor; feedback divider at its pin, away from the
    inductor. Its input loop and its sense line, from the output
    capacitor's pad, are drawn by hand before the router runs (M431).
30. Each net that carries a load has a net class whose width carries it
    (`rules/copper/README.md`: 1 A asks 0.31 mm of 35 um on an outer
    layer and 0.79 mm on an inner one), and each load's current stands
    in its part's facts or in `power.json` under "current-paths" with its
    datasheet's page. The router draws every other net at the board's
    default (M431).
31. A board with 2 grounds has 1 joint, placed before the route, and every
    track that crosses the split is drawn between the joint's pads. Each
    IC's and connector's ground pad has a via of its own where the pour
    is on another layer (M430).
32. Before a fixture written on this machine is committed, a new one too,
    compare `kicad-cli version` here with the `kicad-cli` line of doctor
    in CI's last `full` job. Where the 2 differ, look up each symbol and
    footprint the fixture embeds in what the libraries changed between
    the 2 releases (P6 step 4), and give the changed lines the image's
    text. A byte test that passes here compares this machine's libraries
    with themselves and shows nothing of the image's. Name each test that
    now fails here in the row "KiCad's libraries in a fixture" of
    `AGENTS.md` (M441).

Done when: the DRC after the route lists 0 errors, or every remaining
error is named in the next design change.

## P5 — Docs name what exists

When: writing a tag, commit, branch, URL, run link, or path into a
README, devlog, status line, or PR body.

1. Confirm it on the remote first: `git ls-remote --heads --tags origin`,
   the run's page, the file in the merged tree.
2. A push that is refused (tags are refused by the session's git proxy
   with HTTP 403) changes the document, not the claim: name the commit
   hash instead of the tag.
3. Numbers in a document (segments, vias, warnings) are copied from the
   gate report of the committed board, not from an earlier run.
4. A sentence about what a command prints or writes is checked against
   that command's own output on the day it is written: the help of the
   command named, not of the one above it (M160).
5. A pointer to a roadmap item gives the item's number and its title in
   quotes: `ROADMAP item 4, "Headless autoroute for hand-drawn boards"`.
   The queue is renumbered when an item ships; `tests/test_docs.py` holds
   each pair to the roadmap's headings (M160).
6. A fact about a board (a part's face, its position, what stands beside
   it) is read from the board with `workcenter inspect list <board> --box
   X0 X1 Y0 Y1` before it goes into a document, never written from memory
   (M179).
7. A claim about an outside service's state (a package public or
   private, a setting on or off) is read from that service
   first: its page, its API or a fetch. The sentence carries the date it
   was read. A state no one has read is not written as a fact: write
   that it is not read yet, and what will show it (M280).
8. When a shown run is replaced, read the heading over it, the caption
   under it and the text beside it against the new run, in the same
   commit. Each count, verdict and cause they name is in the run. A
   sentence that needs the owner's word before it changes is named in
   the report (M442).

Done when: every name in the document resolves on the remote at the time
of the push, and the words beside each replaced run say what that run
says.

## P6 — Pinning or changing an engine version

When: changing the version of kicad-cli, ngspice, FreeRouting, Java, or a
Python package in `requirements.txt`.

1. Reproduce the fault or the gain with the exact version, in the
   environment that showed it (proxied cloud session, GitHub runner).
2. Pin with the reason in `install.sh` (a comment with the symptom), a
   row in the landmine map, a change file under `ee-agent-kit/changes/`, `docs/ENGINES.md`, and
   every table that repeats the default (`docs/CONFIGURATION.md`):
   `grep -rn` the old version string across the kit before the commit.
3. Keep a check that fails when the pin is lost: a doctor line, a test,
   or a checksum.
4. KiCad's patch version is not pinned: the PPA gives the image the
   latest 10.0.x, and its symbol and footprint libraries move with it.
   When CI's KiCad is not the one the fixtures were written with, list
   what the libraries changed between the 2 tags (GitLab's compare of
   `kicad-symbols`, `kicad-footprints` and `kicad-packages3D`) and look
   up each changed symbol and footprint in every committed `.kicad_sch`
   and `.kicad_pcb`. A fixture a test compares byte for byte takes the
   image's text, the changed lines only; a byte test is never made to
   ignore a field. Name in the change what a machine on the older KiCad
   will see differ (M364).

Done when: `make verify` is green with the new version and the landmine
map says why it is that version.

## P7 — Parsing another tool's output

When: reading a version string, a report, a session file, a log, or any
file another program wrote; or handing another tool a value whose sign or
axis it defines (a 3D model's rotation or offset, an export's origin).

1. Anchor the pattern on a token the tool guarantees (`version "`, a
   section header), never on free text that a proxy or a locale can
   change. A marker a command writes into a document is matched as the
   command writes it, alone on its line: a person's sentence that names
   the marker is prose, not a block (M176).
2. Derive scales and units from data the file contains (the placement
   block of a session), not from a declaration the writer may not honour.
3. Keep a real sample of the output in `tests/` and parse it there, one
   for every shape the format allows (a courtyard can be a rectangle,
   lines, a polygon or a circle).
4. A sign convention (which way a rotation turns, which axis is up) is
   read from the tool, never assumed: render or export once with an
   asymmetric body and look at the result before building on it. Write
   the convention down where its next use will read it (the skill for
   that tool), and use the written one instead of working it out again.
   KiCad 10's is in the `board-design` skill (M42, M47).
5. Keep a sample of what the tool prints when it fails, one for every way
   it fails: an error, a run it gave up on part of the way, a result it
   doubts. An exit code of 0 is not a verdict: ngspice exits 0 when one
   analysis aborts and a later one completes (M103).
6. A file a person writes for a tool to read (an expect file,
   `corners.json`, `frequency-plan.json`) is read against the keys it may
   hold. A key the reader does not know, a value of the wrong kind, and
   text that is not the format are each a problem named with its line,
   never passed over and never a traceback (M104).
7. A format with many spellings is read the way its tool reads it. List
   the spellings from the tool's manual before the reader is written: for
   a SPICE value a scale suffix, a continuation line, `r=`, an expression
   in braces, and `4k7`. Run each through the tool once and keep each as
   a test. Where the tool reads a spelling as another number and says
   nothing, the gate fails on that spelling (M117).
8. A number a gate prints about a file is counted in that file. A tool
   run writes several files, and a later pass can remove what an earlier
   file holds: a count from the earlier file is printed under that file's
   name (`flops_before_mapping`), never as the later file's. Where the
   next engine counts the same thing (the sinks of a clock tree for the
   flops of a netlist), read the 2 numbers against each other once, on a
   design where they can differ (M167).
9. Where the tool can say what it read or took, the gate asks the tool.
   Verilator lists each file in its XML, Icarus Verilog writes them with
   `-M` and Yosys with `-E`. A pattern over the tool's input finds the
   spellings its author knew: it is a first look, never the record. Where
   the tool cannot say (a file a simulation opens while it runs), the gate
   refuses what it cannot follow. A flag that changes what a command is
   for (`-min`, `-max`, a missing `-clock`) is a spelling too: read each
   flag the tool takes on that command before the command counts (M169).
10. A term a standard defines is judged by the definition, never by the
    word a tool's file uses for it (KiCad's `micro` is no microvia). A
    property of how a board is built (HDI) is stated by the project with
    a source, never read from 1 item of the file. A geometric test takes
    the file's grain as its tolerance (1 nm in a `.kicad_pcb`), and a
    case outside it that the check cannot judge gets its own not-judged
    line (M221, M222).
11. A check that reads command lines from `ps` asks for unlimited width
    (`ps -ww`). Without it `ps` cuts each line to the COLUMNS variable or a
    terminal's width, and what stood at the end of a long line is gone
    with no error. A test of such a check runs it once under a narrow
    COLUMNS, with a command line longer than that width (M281).
12. A program that reads a stranger's input (a server's stdin, a file a
    person sends) bounds every way the reader can be made to stop: the
    nesting depth, the length of a line, the size of a number, how many
    requests run or wait. A test sends each one past its bound and holds
    that the program answers and goes on (M297).
13. A new reading of a tool's own output (a version, a count, a path)
    gets, before it lands, a test with an output it does not expect: no
    version, an empty line, another language. The reading then says what
    it could not read, in the row or line it fills, and never ends the
    command (M302).

Done when: a test parses a real sample of each shape, failures among them,
and the parser's assumptions are written next to it.

## P8 — Shell discipline

When: every shell command.

1. Absolute paths, and no `cd`. Parallel tool calls share one shell, so a
   `cd` in one command is undone by the next without an error: a
   `cd X && ...` chain stops or runs in the wrong repository. Use
   `make -C`, `git -C`, `python3 /abs/script.py`, and absolute paths in
   every heredoc. In this repository a PreToolUse hook
   (`tools/hooks/no_cd.py`) refuses a Bash command that runs `cd`. A
   session opened outside this repository does not load it: check
   `workcenter doctor` for the "no-cd hook" and "test hook" lines, and
   where one is absent, ask the human whether to install both user-wide
   (`python3 tools/hooks/install_hooks.py`); never write their settings
   unasked.
2. `--help` before a flag you have not used in this session. `--json`
   is read before the command or after it (M114).
3. `pkill -x name`, never `pkill -f` with a pattern that matches the
   shell running it. The same holds for `pgrep -f` in a wait loop: the
   loop's own command line holds the pattern (M75). Wait on a file the job
   writes last, or on the PID it printed.
4. Long jobs run in the background with a log file; foreground commands
   stay under the tool's timeout. A health gate goes to the background by
   the tool's own background run, never by `&` inside a command: a shell
   with no job control starts a `&` command with SIGINT ignored, and the
   tests that send SIGINT to a script then fail (M417).
5. A helper given a worktree writes only under it. A path is built from the
   worktree, never from its parent; before the report, `git -C <worktree>
   status` and a listing of the parent show nothing of the helper's outside
   it (M102).
6. Commands that depend on each other are joined with `&&`. `set -e` at
   the start of a tool call is no gate until a test shows it:
   `set -e; false; echo went on` must print nothing. Where it prints
   `went on`, join with `&&`, or run the lines in a child shell
   (`bash -e -c '...'`). A hash goes into a command from `git rev-parse`,
   never from the keyboard (M159). A pipe between the check and the `&&`
   breaks the join: `make lint | tail -1 && git commit` commits on
   `tail`'s exit code. Send the check's output to a file, and join on
   the check itself (M438).
7. In a repository that is read-only for the task, read with
   `git --no-optional-locks`: a plain `git status` rewrites that
   repository's index file (M161).
8. A scratch script writes to absolute paths in the session's scratchpad.
   Under `python3 - <<EOF`, `__file__` is no file and a path built from it
   is the working directory, which may be a repository (M175).
9. Run a `workcenter` command as it is, with no `flock` in front: a long
   command waits its turn on the machine's engine lock by itself, and a
   short one never waits (docs/CONFIGURATION.md, `tools/enginelock.py`,
   names which is which). A waiting command prints 1 line at once and 1
   every 30 seconds; read it, do not start the command again. Give a
   background run a time limit longer than the wait it may meet: the runs
   ahead of it, as its line counts them, times their usual length, and 2
   hours where that cannot be counted. A command that is not a
   `workcenter` command and starts an engine (a bare `kicad-cli`, a
   `pytest` file of engine tests) runs under
   `python3 tools/enginelock.py hold -- <command>` (M231). So does a
   `pytest` run of tests not marked `engine`, over more than the files a
   change touches: some start a long command with a stand-in for the
   engine, and that command waits in the line. The whole folder is
   `make verify-site`, which holds the lock for them (M399). 1 touched
   file can hold such a test (tests/test_guide.py starts `gates`): a
   bare `pytest` of any size runs under `timeout`, and when it stands
   still, `python3 tools/enginelock.py state` is read before anything
   else (M415).
10. A gate run on a fixture board where it lies leaves kicad-cli's
    `.kicad_prl` beside it, whatever `--out` says. Before the tests run,
    `git status --short --ignored tests/boards` shows what such runs
    left, and `git clean -X -d -f tests/boards` takes out the ignored
    files alone (M400).

Done when: the command ran where and how you meant, and the paths it
printed are the ones you expected.

## P9 — Scripted edits

When: changing a file with a script (python replace, sed) instead of the
Edit tool.

1. Run the formatter first (`ruff format`), so the anchors you copy are
   the text that is on disk.
2. Copy every anchor from the current file, not from memory or from an
   earlier version of this conversation.
3. Check every anchor before writing anything; a script that writes the
   first half and fails on the second leaves a file nobody has read. A
   file rewritten whole (a CSV through `csv.DictWriter`) is written to a
   new file first and moved over the old one only when the write ended
   (M76). The new file takes the old one's mode first (`shutil.copymode`),
   and `git diff --summary` after the run shows no `mode change`: a
   resolved `tools/workcenter` lost its executable bit so (M385). A check
   and the commit it guards are joined by `&&`, never by `;`.
4. A range in a script (every x between two values) comes from the file
   it edits: read the outline or the coordinates' own extent, and after
   the run count what it moved against what lay in the range (M77).
5. A change of a few lines goes through the Edit tool after a Read: 1
   place or 5, in 1 file or in 5. Count the lines that change, not the
   files they are in. A script is for a change the Edit tool cannot
   hold: a range, a table, the same change in 20 places (M156, M165,
   M168, M182). Read each Bash command for a write before it is sent:
   `>`, `tee`, `sed -i`, `printf` into a file, `write_text`, `open(`
   with `w`. When the path is in the repository and the text is your
   own, not a command's of Via, the write is the Edit or the
   Write tool's, with a hook loaded or without one (M183). Where a
   brief asks for the Edit tool alone, a table goes in by hand too, or
   the exception is asked for before the script runs (M426). The same
   statement for 99 boards is still 99 files of the repository: where
   nobody can be asked, the report says which files a script or `cp`
   wrote, before anything else (M439). Read the
   brief's rules for edits again before the first write of a round
   (M428).
6. Inside a quoted heredoc (`<<'EOF'`) the shell passes text through as
   written. Write no backslash escapes in it at all: `chr(10)` for a line
   break, real line breaks inside a triple-quoted string.
7. Tests are written with the Write or Edit tool, not appended by a
   script, and read back before they run: every assertion must be able
   to fail. A fixture's hand-written files are tests too: its design
   file, its parts file, its `ratings.json` (M183). The `no_script_test_edits.py` hook refuses a Bash command
   that writes under `tests/` (M43). The hook does not load in a session
   with two repositories; the step holds there all the same (M61). There
   `workcenter doctor` shows the "test hook" line as absent: say so to the
   human at the start, with the command that installs it (P8 step 1,
   M119).
8. A test's geometric expectation (inside or outside, how far, which
   side) is computed before it is written: one `python3 -c` with the
   distance printed, not a judgement by eye (M45). A timing expectation
   (the tick an event lands on) likewise, counted from the code's own
   start: a debounce's first sample, a timer's first period (M60).
9. Rows added to a data file (a CSV, a table) go in as text inside the
   file's own bytes, keeping its line ends and quoting; a round trip
   through a reader and a writer rewrites every line. After the edit,
   `git diff --stat` shows only the rows meant (M59).
10. A count in a commit message or a document is copied from the output
    of the command that gives it: tests passed, corner runs, findings.
    Run that command first, on the tree the text describes. Never type a
    count from memory, and never carry one over from an earlier run
    (M112, M118). A threshold in a test and a version in a document are
    counts too: read each from a run or from the file that states it.
11. A run a document shows is captured on a fresh copy of its project,
    or the text beside it names what ran before. A command that reads
    the last report prints something else on a fresh copy (M121).
12. The old text and the new text of an edit each end on a visible
    character: take the next word into both. A new text that ended on a
    space was written without the space once (M158). After a restore,
    compare the file's hash with the hash taken before the change.
13. A script whose text holds shell lines or a heredoc goes into a file
    made with the Write tool, and runs from there. A heredoc ends at the
    first line that is its end word: read every line of the text for that
    word before the command is sent, or the shell runs the rest of the
    text as commands (M161).

Done when: the script reported every anchor found, and the formatter and
linter pass on the result.

## P10 — Adding or changing a CLI command

When: touching `tools/workcenter` or `tools/kicadgen.py`'s command line.

1. Write down every file the command creates, overwrites, or deletes. A
   partial run (one gate) never rewrites a whole-run report
   (`gates.json`).
2. The `--help` text says what the command writes and where.
3. One test per exit code and one per written file.
4. `docs/CONFIGURATION.md` gets the new flag in the same PR, in its
   command's table; `test_every_cli_flag_is_in_the_configuration_table`
   fails the PR when a flag has no row (M50).
5. A reader copies a command as a document writes it. A flag of the
   whole program is read on either side of the command, and
   `tests/test_docs.py` holds each flag a document gives a command to
   that command's own `--help` (M114). A rule that tells the reader to
   reorder a command is not a fix.
6. A command reads the day and the time through `tools/clock.py`, never
   through `date.today`, `datetime.now` or `time.time`: `clock.today()`
   or `clock.moment()` for what it writes, `clock.wall_today()` for a
   judgement of age, `clock.stamp()` for a time other processes compare.
   `tools/workcenter`'s `main` takes the 1 reading of the run, so a run
   that crosses midnight writes 1 day; `tests/test_clock.py` fails on
   any other reader (M233).
7. A test that needs the day pins it for the command with
   `SOURCE_DATE_EPOCH`, or reads the day from what the command wrote. No
   test file reads the clock when it is loaded: `tests/test_docs.py`
   holds it (M233).
8. A verdict that 2 commands print is 1 function they both call:
   `guide.ratings_state` is read by `gates` and `next`, and
   `tests/test_done.py` holds every kind of record to it (M251).
9. A command that starts Python in or on a folder it does not own (a
   board's, a project's) starts it isolated (`python3 -I`), so that a
   module planted there (`kikit/`, `pcbnew.py`, `yaml.py`,
   `sitecustomize.py`) is never imported; a probe that asks "is module X
   there" is such a start too. A file the command hands to another tool is
   refused when it names code for that tool to run. A test plants such a
   module in the folder and holds that it was not imported (M295).
10. A check on the paths a call names also holds the paths the command
    will write by default: a default (`<project>/build`) is named by the
    command and checked as a named one, and a test gives the default a
    link out of the allowed folder (M298).
11. Code that runs at import or at a command's start asks the machine
    for nothing a container or a service may not have: a home folder
    (`Path.home()`, `~`), a user name, a terminal. Each is asked where it
    is used, through 1 function that says when there is none
    (`home_folder()` in `tools/workcenter`), and the caller goes on or
    refuses in 1 line that says what to set. A test starts the command
    with no HOME and a user id /etc/passwd does not name
    (`tests/conftest.py`'s `no_home`) and holds that it does its work
    with no traceback (M299).
12. A command line a command prints for a person to run (`next`'s RUN
    lines, a hint, an install line) runs as printed in each shell its
    systems offer: a POSIX shell, and on Windows PowerShell and Git Bash.
    It holds no `mkdir -p`, `cp`, `&&` or `sudo` where a `workcenter`
    command or the system's own installer line does the job
    (`hostos.installer_command`), and a test reads every printed line for
    them (M319).
13. A command that keeps a record to skip work later (a hash of what a
    stage read, a kept run, a kept picture) holds 4 things. The hash is
    taken before the work starts, and a file of it that changed while the
    work ran leaves no record. What the work reads comes from what read
    it where that can be asked (Python's own account of each open, an
    engine's list), never from a list of globs written from 1 fixture.
    Where a file can be reached in a way the record cannot follow (a
    folder an engine searches, a variable, a script with no stated
    reads), the work has no record and runs every time, and the run says
    so. And 1 test changes each kind of file the stage reads, 1 at a
    time, and holds that the work runs again; where an engine exists, 1
    test runs it on the case (M336).
14. Before a command's words reach a file, list every file they reach:
    its own reports, and the timing log, which `emit` writes for every
    command. A command whose printed words no file may hold (a vendor's
    numbers, a key) notes its own line from the texts a file may hold,
    and a test runs it through `main` and reads every file under the
    project for the words. An exception's own words are never printed
    or kept where they may quote a secret: a key is named by its
    variable (M336).

Done when: `make verify` is green, the configuration table names the
flag, and every document that writes the command writes one the parser
takes.

## P11 — Changing what the router sees

When: changing the DSN writer, net classes, fixed wiring, planes, via
reservations, or part spacing in a design to help the router.

1. One change at a time.
2. Measure before and after on the same design: unconnected items from
   `workcenter drc .`, pour islands, segments, vias. The scratchpad
   variant script runs the alternatives side by side.
3. Adopt only what reduces the open items; revert the rest even when it
   looked right.
4. Record the numbers in the commit message.
5. A hand-routed track is a wall on its layer. Before drawing one longer
   than three pad pitches, list the pads on each side of it whose nets
   must cross it. If one of them cannot cross on the other layer, move a
   part instead of drawing the lane.
6. A part turned so its pins face their partners: generate, read the
   turned part's pads with `workcenter inspect list <board> --box` and its
   partners' pads beside them, and route only when each pin faces where it
   goes. A pin side worked out from the footprint's rotation in the head
   was wrong for a SOT-223 and cost a route that left 30 links open
   against 20 (M209).
7. A new piece of the DSN writer runs on every fixture of the route
   guard (`STOPPERS` in `tests/test_routeguard.py`): the engine tests
   hand those DSNs to FreeRouting 1.9.0 with copper on a net no pad
   carries, which the board file cannot hold. Read what the piece needs
   from the board without the hand copper (M346).

Done when: the commit says what was measured and the number went down.

## P12 — Optional engines in tests

When: a test depends on FreeRouting, `pcbnew`, ngspice, or any engine
that may be absent.

1. The skip is explicit and named: a marker with a reason.
2. Where the engine is expected (CI, the cloud environment), the skip is
   a failure: a test asserts the engine is importable or on `PATH`.
3. `make verify` runs the tests with the same Python the CLI uses; the
   venv is created with `--system-site-packages` so it sees `pcbnew`.
4. Read the test summary for skips before calling a run green.
5. A gate has 2 kinds of skip, and they are told apart: nothing to run
   (no deck, no board), and an engine that is absent. The second carries
   the engine's name, and a run that holds one is SKIPPED with exit code
   2, never GREEN, however many other gates passed (M106).
6. An engine that CI does not install is absent on CI. Before a branch
   with tests of such an engine lands, run its test files once with the
   engine off the path: a folder of links to `/usr/bin` without it, and
   the engines' own folder set to one that is not there. A test that
   names the engine as present carries no mark, and fails only there
   (M170).
7. A test that starts an engine carries `@pytest.mark.engine` (or a file's
   `needs_*` mark built with `engine(...)` from `tests/conftest.py`). A
   test without it that starts one fails in every run
   (`tools/ci/engine_marker.py`); `make verify-site` finds such a test.
8. A test that sources or imports a script which acts when it is loaded
   (install.sh, a setup script) first gives the script its guard
   (`if [[ "${BASH_SOURCE[0]}" == "$0" ]]`), with a test that sourcing runs
   nothing and leaves the caller's shell options. Every path the script
   writes or reads outside its folder is an environment variable the test
   points into its own folder, and the folder is the working directory.
   PATH holds only the test's stand-ins and programs that cannot write; a
   program that can write when told to (`sed -i`, `awk` with `>`,
   `find -delete`, `tee`, `mktemp`) is fenced like a writer, and every path
   is compared after `..` is resolved. The fence has a test of its own that
   tries each write outside the folder. A shell redirection, and a program
   called by a path, pass no fence: a scan of the script's code allows them
   only under a variable the test moves (relative paths, `..`, the checkout
   and paths built from pieces refused), the scan's own test tries each of
   those forms, and the harness asserts the scan before it runs the script.
   The machine may run as root, so a test never relies on a permission
   error to stay safe (M261).
9. A new test file gets its row in `verify/shards.csv` in the same commit:
   its seconds from a run, `engine` yes when a test of it carries the
   `engine` mark (`verify/README.md`, "Keeping the table true"). A file
   with no row takes the `*` row's seconds, and no check fails on it.
10. A test that loads KiCad's symbol or footprint libraries (`tools/kicadgen.py`
    `SYMBOL_DIR`, `FOOTPRINT_DIR`; `workcenter design` on a fixture loads them)
    carries its file's `needs_libs` skip on `kicadgen.SYMBOL_DIR`, never a
    path written out. It carries it even when it already skips on an
    engine's presence, such as kicad-cli. CI's `fast` job, which has no
    KiCad, runs on every change, and `make verify-site` sets both folders
    to empty ones; on a machine with KiCad it keeps the engines on PATH and
    runs a test that skips on them, so a test without the skip fails there
    (M282).
11. A test session shares the machine's engine lock with every other run:
    its long commands wait while another session's run holds it. A waiting
    run writes its 2 lines to the file `WORKCENTER_LOCK_LOG` names, and
    `tests/conftest.py` names 1 for the session, so a test that compares
    stderr is not broken by them. A test that starts a long command keeps
    that variable in the environment it passes (start from `os.environ`);
    a test of the lock itself takes it out. To see a test hold its
    comparison under a wait, run it while a loop holds the lock in a folder
    of its own (`WORKCENTER_LOCK_DIR`) with
    `python3 tools/enginelock.py hold -- sleep 2` (M283).
12. A test changes nothing another test imports: a folder it puts on
    `sys.path` and the modules it imports from there leave when it ends (a
    fixture restores both), and a test holds that a later `import` of a
    name 2 folders hold gets the module the code means (M296). Such a
    test asks the path search (`importlib.machinery.PathFinder`), never
    `importlib.util.find_spec` or an `import`, which answer from
    `sys.modules` first; it runs once alone and once after a test that
    imported the name, and fails in both when the restore is taken out
    (M300).
13. A change of behaviour lands only after the tests that held the old
    behaviour are found and run where they do not skip. Before such a
    landing, the fixer and then the keeper grep `tests/` for the old
    behaviour's words (its message, the name of what it raised, its exit
    code) and run each test that names them. A test GitHub skips for who
    or where it runs (CI.md, "What GitHub does not judge": root, setpriv,
    a writable `/proc` file, the chip folder; the run names each of them
    in its `not judged:` lines, and `tests/test_ci_notjudged.py` fails
    when a new one holds on GitHub or moves to another group, so CI.md's
    section changes in the same change) runs on a machine where it
    does not skip, behind the engine lock, whenever the touched code is
    what it holds; the landing's report names that run. GitHub's green
    says nothing about it (M307).
14. A stand-in for another system (Windows, macOS on Linux) models every
    rule the code relies on as that system keeps it, across processes
    too: a rule of the form "an open file cannot be removed" holds for a
    handle any process opened, so the stand-in marks opens where every
    process sees them. A part of the system the code asks for is asked
    for by what it must do: `/proc/self/stat`, not that `/proc` is a
    folder (a container can mount an empty one). A test of each case
    runs against the stand-in and is seen to fail on the code before the
    fix (M317).
15. A test of a value another program reads runs that program: a
    Makefile's variable through real `make`, a script's line through
    the shell that reads it. A test that holds new code to old values
    writes the old side as literal values, never through the new code
    (M318).
16. A test that starts its own pytest, or any program that reads the
    runner's variables, gives it an environment without the outer run's
    own (`TESTSHARDS_*`), so its records go to its own log (M321).
17. A test that runs on macOS or Windows (`verify/desktop.csv` names its
    file `desktop`) holds what the tool writes on that system: a path
    joined with Path and matched whole (a home folder or "Application
    Support" holds a space), a command quoted with `hostos.shell_word`
    or `shlex` before a shell reads it, file names that differ by more
    than case, text written with `newline="\n"` where the bytes are
    compared, `USERPROFILE` beside `HOME`, and an engine's own count or
    wording read as that engine gives it. Before it lands it runs once
    under a venv linked at a path with a space and with `--basetemp`
    outside the temporary folder, as the desktop legs run it (M325).
18. A test that runs a line a tool printed for a person splits it with
    `hostos.split_line`, the system's own rules, never `shlex.split`
    alone; a test of another system's line (a platform set by the test)
    builds the path it expects for that system (`PurePosixPath` for
    Linux and macOS), and a path a tool prints relative to a folder is
    expected with the host's separator (`Path(...)`) (M326).
19. A line a tool prints for a person names a path as 1 word:
    `hostos.shell_word` of the whole path joined with Path, never a
    quoted folder with `/name` after it, so every line that names a
    file names it the same way. A test of such a line names a folder
    with a space: on Linux it shows the split that Windows shows with
    `\` (M327).
20. A mark that skips a test for an absent kicad-cli or ngspice asks
    where Via finds it, `conftest.engine_absent(name)` (tools/hostos.py's
    candidates, as the CLI takes them), never `shutil.which` of the name:
    the installers of macOS and Windows put neither on `PATH`. A test
    that runs the engine itself starts `conftest.engine_program(name)`,
    the program the gates run, never the bare name: Windows' bare
    `ngspice` is the windowed one and prints nothing (M332).
    `tests/test_desktop.py` fails on a `desktop` file that looks the
    name up on `PATH` alone or starts it bare. Before a run off Linux
    is called proven, its `not judged:` lines are read for an engine the
    same run's gates used (M328). The same holds for the tools: a
    program under `tools/` that starts kicad-cli or ngspice outside
    tools/workcenter's KICAD_CLI and NGSPICE asks `hostos.kicad_cli()` or
    `hostos.found_program` over the candidates, never `shutil.which` of
    the bare name, a bare start or a bare name as a default argument;
    `tests/test_engine_lookup.py` fails on one (M374).
21. Before a change makes tests run on a system they skipped on, each
    of them is read for Linux's ways, as step 17 lists them, and for a
    bare engine start, a path compared by its case (`os.path.normcase`
    on both sides) and a second engine it needs that the system's
    installer does not install (its own mark, as `rsvg-convert` and
    `ffmpeg` have) (M332).
22. A gate that keeps a user's files out of an engine's run takes the
    list of places the engine reads them from the engine's source or
    manual, on every system (ngspice: the deck's folder,
    `SPICE_USERINIT_DIR`, the working directory, `HOME`, `USERPROFILE`),
    and its test plants the file in each place in turn. An optional
    engine's program that does not start leaves its own part not
    judged, never the gate's whole verdict (M330, M331).

Done when: the summary shows no unexpected skips, the engine test is
green on the runner, and a run with an engine taken away is not GREEN.
For an engine CI does not install: the test files pass with it off the
path.

## P13 — Recording a mistake

When: you did something wrong, a step surprised you, a run was red for a
reason you caused, or you had to redo work.

1. Add an entry to `MISTAKES.md` in the same PR as the fix, in the entry
   shape: what happened, what it cost, the root cause, `Process: P<n>`.
2. Point at the process that prevents it. If none does, add one here or
   extend one, with a "Done when" line. Walk a new or changed process
   through the case that caused it, step by step, before the PR: each step
   must be one that case can follow and each check one it passes. Two
   steps that cannot both hold are a mistake in the process.
3. A mistake is closed only when the repository prevents it. Ask of each
   kind below, in this order, whether it can stop the mistake, and take
   the first that can. Build it in the same pull request, its test first,
   and see the test fail without the fix (M444):
   - `DEFAULT`: the tool no longer makes the mistake. A default, a block,
     the template or the generator changed, and a test holds it.
   - `REFUSAL`: a command refuses it before the costly step (a check at
     design time, before a push, in `make check`), and a test holds it.
   - `GATE`: a gate or a kit check fails it, with the fixture or the test
     that fails without the fix.
   - `TEST`: a test fails if it returns.
   - `PROCESS ONLY`: a written step, and nothing else. Allowed only with
     a line `Why no check:` that says why none of the 4 above can hold
     it. "No time" and "it is rare" are no such reason.
   Then write under `Process:` the line `Prevention: <KIND>: <what now
   stops it>`. It names the file that changed and its test or fixture,
   each path in backticks from the repository's root, a test as
   `tests/test_x.py::test_name`. A second thing that stops it is a
   second `Prevention:` line. `python3 tools/ci/mistakes.py check` reads
   the lines, in `make kit`: a kind that is none of the 5, a path that
   does not exist or a missing reason fails.
   A mistake that names an earlier entry is one its step did not stop:
   take a stronger kind than that entry has. A mistake found in a board
   follows P39 as well.
4. If the cause is the environment (a tool, a proxy, a runner), add a row
   to the landmine map in `AGENTS.md` too.
5. Say it in the report to the human: the mistake, the cost, the process,
   and what in the repository now prevents it.
6. When the mistake is a fault a gate passed, ask what an entry-level
   engineer would have seen on the board. A thing everybody knows is
   checked on every board with no word in the design file, in a gate: a
   check that is off until a design asks for it judges only the boards
   whose author knew of it. 1 fixture gets the thing wrong and fails. The
   project states only what no file of it holds, 1 time, and a missing
   statement is `not judged`, never a pass and never a failure of a plain
   run (M419, M420, M430).
7. At the end of a piece of work, before its close-out (P14), read again
   the mistakes it recorded: `grep -n -B5 -A1 "^Prevention: PROCESS ONLY"
   ee-agent-kit/MISTAKES.md`. Ask of each whether a check has since
   become possible, now that the work is built. Where one has, build it
   and add a `Prevention:` line of its kind under the first; the first
   line and its reason stay.

Done when: `make verify` is green with the entry, the process it names
has a "Done when" line, and each `PROCESS ONLY` entry of the work has
been read again at its end.

## P14 — Closing out a change

When: a change is about to be called done.

1. Before each push to a work branch of Via, run the fast
   checks, `make check`: `make -C /path check TESTS="<the test files of what the change
   touches>"`. It runs `make lint`, the gate's kit checks (`make kit`) and the kit's own tests, starts no
   engine, takes no lock, and does not need the machine alone. The whole
   health gate, `make verify`, runs on GitHub (step 4). For a board,
   `workcenter gates .` GREEN and the project's own CI checks run locally
   the way CI runs them (a board repository regenerates every project with
   `workcenter design <p>/design.py --out <scratch>` and needs exit 0, M85;
   `workcenter design <p>/design.py --check` is that step for one project,
   and `workcenter ci <repo>` replays the whole workflow and prints
   `CI REPLAY GREEN`). Run them with an absolute path, never behind a `cd`.
   Whoever lands a piece also runs, after each landing, the whole of
   `tests/test_docs.py` with `-m "not engine"` (never a `-k` choice), and
   the test files the landing touched the way CI's `fast` job runs them
   (`verify/verify.sh site`: `KICAD_SYMBOL_DIR` and `KICAD_FOOTPRINT_DIR`
   pointed at empty folders, `WORKCENTER_NO_ENGINES=1`, `-m "not
   engine"`), and looks for processes those tests left running (a test
   that starts a holder of a command ends the holder's whole group) (M293).
   The tests of a function a piece hooked into are the files that call
   it, not the files named after it: `grep -l cmd_gates tests/*.py` for
   a hook in `gates` (M386). The tests of a fixture board a piece
   changes, a file added to its folder included, are the files that name
   the board: `grep -l pass-rc-divider tests/*.py`. Their engine tests
   run too, under the engine lock (P8 step 9): `make check` and the fast
   lane leave them out (M403). A repair of a red CI run is pushed when
   every job of that run has reported, so that 1 head answers them all
   (M387).
   A landing that adds, renames or deletes a file runs the whole fast
   lane before its push (`make -C /path verify-site`, its output kept in
   a file, its last line read for `0 failed`), not only the test files it
   touched: a test anywhere may scan a whole folder, every workflow or
   every document, and meets a new file only in a whole run (M316).
   A change that adds or removes a test sets that file's count in
   `STATUS.md` to what pytest collects and runs
   `tests/test_docs.py::test_a_count_of_tests_in_the_status_file_is_what_pytest_collects`,
   also when the owner's word leaves Via's package tests out: that word
   covers a change `make scope` calls `site`, and a change to `tests/` is
   not one (M333).
2. Chain the push behind the verdict itself, never behind a look at the
   log: `make -C /path check TESTS="..." && git push ...`. A `tail`
   succeeds whatever the log says. Every check you run before a push is in
   the chain (`make -C /path check TESTS="..." && git push ...`); a check whose
   result only prints is not a gate.
3. Push, then confirm the remote holds it: `git ls-remote`.
4. `main` takes no commit that its gate did not pass on that exact
   commit: `make verify` for a change `make scope` calls `full`, and
   `make verify-site` for one it calls `fast`. On GitHub that is CI's
   `fast` job, and its `full` job for a full change: the pull request's
   `verdict` check green on its head commit. A work branch with no pull request asks for
   a run by hand: `gh workflow run ci.yml --ref <branch>`, which is always
   `full`. Watch CI to the end; red CI is work now, not later. Until
   `verdict` is green on a commit, nobody merges it, releases from it, or
   starts other work from it. A red `verdict` is answered with a new
   commit; pushed history is not rewritten. A rebase, a merge of `main` or
   a renumbering of log entries makes a new commit: it waits for its own
   `verdict`, force-push included (M166). Merge only a head that holds
   `main`'s tip, with `gh pr merge <number> --merge --match-head-commit
   <sha>`: then the tree CI tested is the tree that lands. Where there is
   no CI (a fork without Actions, an offline machine), run `make verify`
   on the machine, alone (P31 step 6), in the background with a log, and
   chain the push behind it: `grep -q 'VERIFY GREEN' log && git push ...`
   (`ee-agent-kit/lead/gate-and-push.sh` does this).
5. The report names the commit, the run link, and the numbers from the
   gate report; a skipped or blocked part is named as such. A board
   version's report carries its pictures (P23). It gives each verdict as
   the command printed it, the whole line: `GREEN with 7 warnings`,
   `REQUIREMENTS NOT MET (56 of 64 pass; 2 fail: ...; 6 open)`. Never a
   shorter word for it: `PASS verify` says the package agrees with the
   run, not that the requirements are met (M109).
6. A change to what a gate judges is attacked before it is called done. A
   reader who did not write it builds cases the gate must fail. For a
   search over corners: a measure that peaks inside a range, parts that
   act only together, 2 values written from 1 parameter. Each case that
   the gate passes is a defect, and each case becomes a test. The
   author's own cases show only what the method was built to find
   (M116). For a rule from a document, 1 case is written from the
   requirement's own sentence, not from the code's restatement of it; for
   a check over copper, 1 case for each kind of copper item reaching each
   other kind (track, arc, via, pad, pour); for a check of a project, 1
   case with a nested board (M224 to M228). For a circuit block: each
   value a chosen part gives is held to the spec, each spec limit to the
   datasheet's own equation for it, and each item the block cannot judge
   goes where a command prints it (M238 to M243, M245 to M247). A check
   that refuses a number its document gives (a figure on no named test
   board) names the sourced way it can be judged, with a margin read from
   the document itself, never only a line no true fact can clear: such a
   dead end rewards deleting the true fact (M351).

7. A branch put on `main` without a pull request (a board repository's
   version, on the owner's word) goes by a fast-forward push, never by
   switching the working checkout: `git merge-base --is-ancestor
   origin/main origin/<branch> && git push origin
   origin/<branch>:refs/heads/main`. A switch stopped half-way leaves a
   tree on neither branch (M177).

8. When 2 reviews in a row of a check that prints a passing verdict each
   find a new input of the same kind that passes, the next review stops
   writing cases by hand. It writes a reference model of the rule from
   the document, each rule with its section and page, never from the
   check's code; generates cases over the whole input space with a fixed
   seed, the inputs the check refuses included; runs each through the
   check's own entry point and through the model; and explains every
   disagreement. The model and a generator stay in the repository as a
   test that runs in under 20 s and prints the smallest disagreeing case
   (`tests/test_thermal_model.py`, M263).

9. Before a lap that ends in a merge to `main` (a release's pull
   request), ask the owner to hold other sessions' pushes to `main` until
   the merge, and say what each move of `main` costs: a merge of `main`,
   a new health gate, a push and CI, about 40 minutes here. A push to
   `main` that adds a changelog line makes the pull request conflict, and
   GitHub runs no checks on a pull request that conflicts (M279). A
   change writes its changelog line into a file of its own under
   `ee-agent-kit/changes/`, never into CHANGELOG.md, so it moves no
   shared line; a branch that still holds lines under `## [Unreleased]`
   moves them into change files before it merges `main`
   (`ee-agent-kit/changes/README.md`).
10. Before a tool writes a person's file in place, it refuses a file that
    is read-only, open in its editor (its lock file), or changed since the
    tool read it, by name and with the file left as it was; it writes
    through a link to its target and keeps the file's mode; it changes
    only what it adds; and it never writes over an earlier backup. Each
    of these has a test (M294).
11. A change that widens what a check asks of a program (a java, an
    engine) finds every test that gives that program a stand-in (`grep`
    the tests for the variable or the name), in every branch about to
    meet it, and runs them all after the merge, not only the files the
    pick touched (M305).
12. A new test file runs once the way CI runs it, `make verify-site`,
    before it lands, not by pytest alone: a test that starts make, or
    reads a variable an outer program sets, meets that program only
    there (M324).
13. Before each commit, grep its diff (message included) for every figure
    that came from a private board's run: its counts, seconds, sizes and
    names. Such a figure goes in no tracked file, comment or message; a
    figure removed after a commit was built on is still in that history
    (M345).

Done when: the remote has the commit, its CI run is green, and the report
has been sent. For a gate's method: the attack's cases are tests; after 2
reviews in a row found the same kind of hole, a reference model of the
rule runs generated cases through the check's entry point as a test.

## P15 — A question that reveals a mismatch

When: a human asks whether the work is a certain way (an orientation, a
size, a part, a behaviour) and the honest answer is that it is not.

1. Answer the question in one sentence.
2. Name the mismatch as a decision: what the design does now, what the
   question assumed, what changing it costs and touches.
3. If the change is reversible and inside the task's scope (a board
   revision, a document, a tool default), do it in the same turn and say
   so. Ask first only when it widens the scope or spends real money.
4. Never close with "that would be a vN change" and no owner. The reply
   carries either the change or an explicit question.

Done when: the reply holds the answer and either the finished change or a
direct question, and nothing is left as a note for later.

## P16 — A pin plan

When: choosing or changing which MCU pin carries which signal.

1. Read the alternate-function table from the vendor's data: ST's open
   pin data (`STM32_open_pin_data`, the MCU and GPIO-modes XML) or the
   datasheet. Never from memory. A table a script pulls out of a PDF's
   text is a draft: a cell that wraps onto a second line or a name with a
   slash lands in another row without an error. Read every pin the board
   uses from the page itself before a net takes its name (M163).
2. Write the plan as a table: pin, port, and the exact function each
   signal uses (AF number and timer channel, ADC channel, EXTI line, I2C
   or UART instance).
3. Check the shared resources: no two interrupt or wake inputs on one EXTI
   line (same pin number, different port); PWM channels that must run
   together on one timer; analog inputs on ADC channels; no pin in analog
   mode at reset sees a voltage above VDD; multi-bonded pins (several
   ports on one package pin) keep the unused ones as inputs.
   Every pin a source off the board can reach (a divider from VBUS, a
   monitor's output) is held to the datasheet's absolute maximum for that
   pin's type and mode, read from the table, not assumed: an STM32 FT pin
   takes no positive injection, and in analog mode at most 4 V (DS14693
   Table 21 note 3). No clamp diode is assumed that the datasheet does not
   draw (M68).
4. Write the firmware's pin map from the same table, 1 name to a net, and
   build it. Run `workcenter erc`: its `firmware pins` lines hold the map
   to the netlist and each function to the maker's table. A part with no
   table in `rules/firmware/` gets one from its datasheet first (M394).
5. Give every control input a level while the MCU is in reset: a gate, an
   enable, a switch, an I2C line that only an MCU pin drives floats until
   firmware sets that pin. Set `check_pulls = True` in the design file;
   `workcenter design` then fails on each net with no output driving it and
   no resistor to a rail (or, for a gate, to its own source). Add the pull,
   or name the net in `defined_nets` with the reason: the datasheet line
   for an internal pull and the firmware line that sets it, or the part on
   the other board of a joint. ERC judges the same on the netlist with no
   word in the design file (`floating-inputs`), and also a driver whose
   supply is off, a pull that is not fitted and a line from a connector.
   A pull inside a part is stated 1 time, with its page, in `pins.json`.
6. Before a part's nets are drawn, read its datasheet's strapping table,
   its enable pin and its reset pin. Each such pin has a level with no
   program running: a strap at the level that starts the program, an
   enable tied or pulled, a reset as the datasheet draws it. A part
   `rules/power-up.json` lacks gets a family there, with the page (M419).
7. Give each I2C part an address of its own by its address pins, and each
   SPI part a select of its own. Read each signal between 2 chips against
   both datasheets: the driver's VOH at its least and VOL at its greatest,
   at its supply and the net's load, and the receiver's VIH and VIL at
   its own supply. A 1.8 V output into a 3.3 V CMOS input never reads
   high. An open-drain line takes a pull-up to the supply of the part
   that reads it (M419).
8. For each part on 2 supplies or more, read the power-up section of its
   datasheet and write which supply comes first. For each connector that
   feeds the board, add up the capacitance that charges at plug-in: a USB
   port takes 10 uF at the most. Run `workcenter erc <project> --strict`
   before the layout, and state in `power.json` only what a document says
   (M430).

Done when: the README's pin table names the function of every used pin,
the shared-resource checks are written next to it, the firmware that
configures those pins compiles, `workcenter design` reports no
`pull:` line for a design with `check_pulls`, and `workcenter erc
--strict` prints `0 fail, 0 not judged` for `firmware pins`.

## P17 — Copper the tools add

When: changing code in Via that places copper on its own
(stitching vias, reserved vias, generated tracks or pours).

1. List every code path that places that copper: grep the generator for
   every place a via or track is appended (stitching and reserved vias
   before routing, island stitching after it, generated tracks), and the
   obstacles the DSN gives the router, whose tracks are copper the tool
   chain adds too.
2. List every DRC rule that applies to that copper: copper to copper by
   net, hole to hole, copper to board edge, non-plated holes, which the
   DRC treats as board edge, and keepouts.
3. Each rule is one check, with the same numbers the board's design rules
   use, read from the `Design`, not typed again; every path from step 1
   calls it.
4. One test per rule and per path: place the copper just inside and just
   outside each kind of obstacle and expect refused and accepted.
5. Test with two of everything the code loops over: two zones of one net,
   more than two copper layers, a via that passes layers it does not join.
   A loop written against one of each double-counts or skips the second
   (M37).

Done when: every rule on the list has a test, and a routed board with the
change passes the DRC with no item placed by the tool.

## P18 — Firmware that drives power

When: writing or changing firmware that switches a heater, a motor, a
charger, or any other load from a battery.

1. For every safety cut-off, write down the worst-case time from the fault
   to the cut, and test it against a fake timer on the host.
2. Every retry has a limit and a give-up state; a dead peripheral must not
   keep the MCU awake or the load on.
3. Every elapsed-time comparison is wrap-safe (subtract, then compare),
   and a test runs the counter across its wrap.
4. Prove the tests can fail: break each safety behaviour once (a mutation
   list kept with the firmware, run by `workcenter mutate <firmware>
   --mutations <list>`) and see a named test fail.
5. Every output that drives a load is off at reset, in every fault
   handler, and when the loop that commands it stops (a deadman).
6. After any firmware change, `workcenter mutate <firmware> --mutations
   <list>` runs again. A mutation whose anchor no longer matches is fixed
   in the same commit as the edit that moved it, never left to count as a
   survivor (M101).
7. A test that checks the mutation list against the source (its anchors)
   fails in every mutant's copy by design: the list's TEST deselects it,
   and that test asserts the deselect. Before a mutation count is
   reported, 1 mutant is seen to survive a run with the test that should
   catch it removed. A stop's advice line, and its side effects on files
   beside the script's own (a bystander file that must survive), each have
   a mutant. The list copies every file its tests read (M261).
8. A stand-in that sits on the reading end of a pipe reads all its input
   before it ends, as the real program does, whatever it answers: one
   that ends unread makes its writer die of SIGPIPE when it ends first,
   and under `pipefail` the test's answer then rests on which process
   ended first (M270). A test that rests on an order of 2 processes
   chooses that order (one waits for the other's mark), or its margin is
   measured and written beside it. A mutation count goes into a document
   only after the whole list has run 3 times with the same count; a
   mutant caught on some runs and not others is not caught: find the
   order its test rests on and fix the test before the count is written.
   A script that ends a background child ends it without a signal by pid
   where it can: the child waits on a pipe whose write end only the parent
   holds, so the parent's close or its death ends it. A signal goes only to
   a child the script has not reaped, and to a process group only while the
   group has members. A signal that comes while a job starts, or while a
   lock is made, is noted and taken once the pid or the lock is kept, in the
   script's own shell, never in a subshell; every exit ignores further
   signals and broken pipes before it runs the cleanup, and every wait in
   the cleanup has a bound. Every setting the script reads is checked
   before it acts. Its test holds the script at each such point (a
   BASH_ENV hook with a DEBUG trap, or a stand-in that waits for a mark)
   and sends the kill there, to the pid and to the process group, so the
   order is chosen and the test fails every time on the fault, not 1 time
   in 100; and one test runs the real program the script stops, not only a
   stand-in (M272). A process that
   stops on a signal ignores a later stop until its clean-up is done: a
   parent that passes a signal on (`enginelock.py hold`) sends a second
   one to a child that already got it from its group. A test of a stop
   never waits a guessed time for children to go: it asserts the state
   the stopped process must leave once it has exited (every child reaped,
   its stop line printed), and reads `/proc` only where a read that fails
   with ESRCH counts as gone. Whether a grandchild is still in `/proc`
   depends on who reaps orphans, so the wait for each child is also
   tested where the test is the only parent. A loop that signals or polls
   a process has a deadline and fails with a message that names what it
   waited for (M288). A wait for a chain of processes that start one
   after another (a shell that starts a shell that starts a run) is not
   1 deadline for the whole chain: each process leaves a mark, the
   deadline runs from the last mark, and a failure prints the marks with
   the time each came, each run's stderr and notices, and the lock's or
   the tool's own state, so the next red run says whether the chain
   stalled or the tool judged it wrong. A wrong judgement that leaves a
   trace (a waiting line) fails at once (M376). A count of what a
   process printed is waited for, with a limit, and never read after a
   fixed sleep (M388). Where the code under test judges by a clock (a
   watch's window, a rate), a test that it lets a healthy run pass drives
   that clock and waits after each step until the code has read it: beside
   the real clock a late machine is a true stall, and the code is right to
   cut it. After a repair of this kind, read the test file for every
   fixed sleep and repair the ones of the same shape in the same PR
   (M443).

Done when: the host tests cover steps 1, 2, 3 and 5, the mutation run
catches every mutation after the last firmware change, and the cut-off
times are in the firmware README.

## P19 — Footprint geometry the generator transforms

When: changing how the generator copies, flips or rotates a footprint, or
placing a footprint with a pad shape no board here has used (custom pads,
chamfered rectangles, paste-only apertures).

1. List the footprint's pad shapes and, for a custom pad, its primitive
   kinds (polygon, line, rectangle, circle, arc).
2. Place it on the face and at the rotation the board uses, generate the
   unrouted board and run `workcenter drc .`. A clearance between two pads
   of one footprint is the generator's bug, never the board's.
3. Add a test that places the new shape on the bottom face and runs the
   DRC, and one that reads its pad size as the copper, not the anchor.
4. A part on the back face whose direction matters (an antenna, a
   connector's opening, a keep-out in its courtyard): generate the unrouted
   board and read 2 of its named pads from `pad_boxes()` or `workcenter
   inspect list` before anything else is placed round it. On the back face
   the footprint is mirrored before it is turned (M126).
5. A custom pad also reaches the router: read its padstack in
   `build/route/<name>.dsn` (`Pad_custom_...`, a polygon) and check that
   no other pad of the footprint lies inside it. The KiCad DRC reads the
   real shapes and cannot see what the router file made of them (M140).
6. The first time a kind of library footprint is used (a net tie, a
   solder jumper, an antenna), list the top-level items of its
   `.kicad_mod` against what the generator writes, and run DRC on a board
   that holds 1: the generator drops what it does not know without a
   word (M432).

Done when: the unrouted board's DRC shows no clearance inside any
footprint, no custom pad's padstack covers another pad, and the tests for
the shape are in the suite.

## P20 — Swapping a part

When: replacing a part with another (a cell, a connector, a regulator, a
switch) or changing its rating.

1. List every value on the board chosen from the old part's ratings:
   charge current, current limits and sense ranges, cut-off voltages,
   fuse ratings, thermal budget, pull values that assume its thresholds.
2. Recompute each from the new part's datasheet and write the value and
   the rating it comes from in the project README's BOM or decisions.
3. List what the old part did besides its ratings: protection it carried
   (a cell's protection circuit, a fuse, a thermistor), how it was held,
   and how it was connected (a plug, tabs, a holder). For each, read the
   new part's datasheet or listing: either it does the same, or the job
   moves to the board or the assembly with a part chosen for it, in this
   change (M56). A pad for a part not yet chosen is an open item in the
   README, never a contact, and the README never claims a function no
   chosen part performs.
4. Recompute every budget the part enters, not only its own ratings: the
   standby current (the MCU's Stop or Standby current from its own
   table), the power and thermal budgets, the input and output ranges of
   the parts beside it. A figure carried over from the old part is
   struck from the README until it is recomputed (M69).

Done when: every value on the list cites the new part's rating in the
README, every function on the step 3 list names the part that does
it now, and every budget the part enters is recomputed.

## P21 — Moving files in a project

When: moving or renaming files or folders in a project: a version into
its own folder, a script into a subfolder, a library to a new path.

1. Before the move, list every path a moved file computes from its own
   location and every reference to a moved file from elsewhere:
   `grep -rn -E '__file__|\.parent|parents\[|\.\./|KIPRJMOD'` over the
   moved files, and a grep for each moved name over READMEs, CI and
   library tables. Read every hit in full; a line that uses a path is not
   the line that builds it.
2. After the move, run every command the moved files' READMEs name from
   the new location, not only the ones CI runs. A script CI never runs
   breaks without a red check.
3. Diff each moved or restored folder against the commit it came from
   (`git archive <commit> | tar -x` into the scratchpad, then
   `diff -rq`). The only differences are the ones the commit message
   names.

Done when: every command the READMEs name ran from the new location, and
the diff against each source commit shows only the named edits.

## P22 — Versions of a project

When: changing a project kept as version folders (`v0.1/`, `v0.2/`, ...),
before the first edit of a request.

1. A new feature is a new version. A feature is anything the boards or the
   firmware do or carry that the latest version does not: a part, a pad, a
   net, a connection, a board, a dimension, a firmware behaviour. Copy the
   latest folder to the next number first and make every edit in the copy.
   When unsure whether a change is a feature, it is one.
   `workcenter version new <repo> <vNEXT>` makes the copy (`--from <vPREV>`
   names another source): the folder without its `build/` folders, the new
   README's banner naming where it came from, the previous README's banner
   archived with its last commit, the root README's new row
   (`(current) ... in work`) and the previous row's commit, CLAUDE.md's
   version references, and the version's parts files. It prints what stays
   by hand (the labels in `design.py`, the README's "What changed"): do each.
2. The latest version takes only what finishes the request it was made
   for: gate fixes, renders, documents, what its own CI asks for. Once it is
   pushed and a new feature is asked for, it is finished: its README banner
   says archived, with its last commit.
3. In the new folder, the README banner names the version it came from; the
   series index gets a row; the project's CLAUDE.md names the new version
   as the one in work. Read each after `version new`.
4. The version's README keeps the layout of
   `templates/project/README-version.md`: the status table under the
   title; "What changed in vX" above the older versions' sections, opening
   with the findings, the owner's answers and what the version does (one
   table), then Board, Simulation, Firmware, Parts and cost, Verification
   summary; the standing sections, which describe the board as it is now;
   Decisions, newest first, each with its version; Open items as
   "Candidates for vNEXT" and "On the bench". The gates report,
   `docs/gates.md`, keeps the layout of `templates/project/gates.md`.
5. A generated table is never edited by hand, and every copy of it carries
   its markers. The cost totals, in the root README and in
   `parts/README.md`, sit between `<!-- workcenter costs -->` and
   `<!-- /workcenter costs -->`, and `workcenter costs <repo>` writes every
   marked copy (M97); a copy without markers gets them or goes. The gates
   tables come from `workcenter gates <project> --report docs/gates.md`, once
   per board. The version's `CONTENTS.md` and `datasheets/` come from
   `workcenter docs <version dir>`, after any change to the version's parts,
   files or a datasheet. A library 2 versions share is a part of both: after
   a change to it, run `workcenter docs` on every version that reads it,
   and last, after the README's last edit (M306).
6. `git diff --stat <its last commit> -- <previous version>/` shows one
   file, its README, with one line changed: the banner of step 2.
7. Before the first version of a board whose later versions add buses
   (a processor's memory and expansion lanes), plan each bus's path: which
   layers, where it turns, where its vias stand. Then place what lies in
   those paths. Placed from the mechanical drawings alone, the first
   version of a motherboard moved 4 groups of parts while its buses were planned
   (M153).

Done when: the request's edits sit only in the new folder, the previous
folder matches its commit but for the banner, the index and CLAUDE.md name
the new version, the README keeps the template's layout, and `workcenter
costs` and `workcenter docs` run last leave `git status` unchanged.

## P23 — Pictures of a finished board version

When: a board version's gates are GREEN and P14's close-out is next; again
after any change to what the boards look like in that version.

1. The version's `pictures.json` says what is drawn: every board (its
   stills, its layer sheet, each turning GIF with its tilt, zoom and
   pivot), every scene script (an assembly, a close-up) and the name each
   file takes in `docs/`. `workcenter pictures <version>` writes one with
   the defaults when there is none: each board seen from the face that
   carries the parts, from below too (tilt `-125`) when it has parts on
   both faces, and each script at the version's top that imports `scene`.
   An assembly is a scene script on `tools/scene.py`, so it is redrawn
   with the stills; the script holds only its placements.
2. Check the framing before any GIF is kept: `workcenter pictures
   <version> --frames 4` (under two minutes for a version of two boards
   and an assembly) writes one sheet per GIF with the frames at 0, 90, 180
   and 270 degrees, and leaves `docs/` alone. The end-on frames crop first:
   lower `zoom`, and raise the pivot's z to the middle of a tall assembly,
   in the manifest, until all four are whole. Run it for every version,
   not only the first: a version copies its manifest and its scenes with
   their zoom. For an example in `examples/`, `python3 site/examples.py
   --pictures` names a turning render that cuts the thing off ("cuts it
   off at frame N"); the version is not done while it names one (M214).
3. `workcenter pictures <version>`: every board's stills and every layer
   (`render --strict`: a part the 3D views draw without a body fails its
   board, and nothing of that board is copied; give the part its body,
   M52), the GIFs, the scenes, then the copies into `docs/` and
   `docs/layers/`. A strict board with such a part fails the run before
   any engine starts, in under a second, and the line names the folder
   each body was looked for in; `workcenter doctor`'s `3dmodels` row says
   ahead when the 3D library holds no body (M348). It exits 1 on any
   failure. A still shows the board's own stackup colours: kicad-cli
   draws its preset's green unless it is given
   `--use-board-stackup-colors`, which Via passes (M134).
4. The README shows the GIFs beside the stills and the layer sheets, and
   names `workcenter pictures <version>` and its `pictures.json`, which
   the next version copies with the folder and so draws the same way.
5. Send the GIFs and the layer sheets with the report.
6. An assembly scene draws every body its boards name. Build it with
   `tools/scene.py`, which copies each 3D model the board names and reports
   one it cannot find; then look at the bottom face in a still. A path
   rewrite on a footprint's models changes a copy and draws nothing (M99).
7. Before an assembly places a second body, place 1 board's body beside
   its own board and render it from the side: `scene.place` measures a
   height from the scene board's outer face, a `board_body` has its origin
   at its mid-plane, and KiCad turns a model the other way from the
   right-hand rule (the `board-design` skill). A picture that looks wrong
   is fixed by measuring 1 body, never by moving the scene until it looks
   right: 2 errors can show as 1 (M131). Each body takes a name of its
   own: `tools/scene.py` stops on a second body under a name the scene
   wrote, which would replace the first on disk (M212).
8. Pictures of a large board take a while: a 244 mm motherboard's took 17
   minutes, most of it the turning GIF. Run them as a background job with
   a limit over the sum of every step the job holds (M154).

Done when: `workcenter pictures <version>` exits 0, the version's `docs/`
holds a layer sheet and a turning GIF for every board and for the
assembly, all four test frames of each GIF are whole, the README shows
them and names the command, and the report carried them.

## P24 — A schematic someone reads

When: writing or changing a board's schematic, and before a board version's
close-out.

1. The design sets `sch_wires = True` and keeps its layout in one table of
   positions and angles (`SCHEMATIC`), in blocks the way the signal flows:
   power left to right along the top, each support part beside the pin it
   serves, connectors facing the circuit they feed.
   A position computed from a symbol's size reads `kicadgen.symbol_box`,
   which is in the library's frame, y up; the sheet's y runs down (M151).
2. Labels only for nets that cross the whole sheet (`sch_label_nets`), each
   named in a comment; every other net is a wire.
3. Check the drawing against the design: ERC 0 errors and 0 warnings, and
   the DRC shows no parity warning, so every wired net carries the board's
   name. Do it before the first route: a net named on 1 pin joins nothing,
   the DRC does not see it, and the wired sheet's ERC names it as an
   isolated label (M127).
4. Plot the sheet (`workcenter render . --views schematic`) and read it:
   follow each signal in the README's pin table from its MCU pin to its part.
   Move a part when a wire wanders round the sheet or text lands on a part,
   and plot again.

Done when: ERC is 0/0, the DRC shows no parity warning, and the plot in the
README is the one that was read.

## P25 — Prices and part numbers from a distributor

When: looking up a part, its price or its stock at a distributor, or
writing a parts file (the `procurement` skill).

1. Reach the supplier the sanctioned way: its API with the user's own
   credentials, or its pages with the fetch tool where its robots.txt allows
   (Digi-Key's allows Claude-User). A script that gets a 403 has been
   refused; never retry it with a browser's user agent or any other disguise
   (M55).
2. Find the product page by search, never by a URL from memory, and confirm
   the manufacturer part number printed on the page before reading a price
   (M54).
3. One part per value and footprint, meeting the strictest use on every
   board that names it (voltage, dielectric, power), read from the design's
   notes.
4. Record what the page shows: the supplier number of the cut tape or bulk
   packaging, every price break, the stock (0 when out of stock, the expected
   date in the note), the date read and the URL. No price from memory or a
   search snippet.
5. A part the supplier does not carry gets the supplier that does, or no
   price and a note saying where it was looked for; never a part with
   another footprint without a design change.
6. Give each fitted part its row in the parts file, with the maker's whole
   part number, before the gates. `gates --strict` fails while 1 part has
   no number, or a number no rule reads (M396).
7. `workcenter procure` prices the BOM; its "Not priced", "Short of stock"
   and "Prices to check again" lists go into the report.

Done when: every priced row in the parts file has the URL it was read from
and the date, and the report carries `procure`'s totals and its three lists.

## P26 — A feature the user reaches

When: adding or changing a way the user reaches a feature on the device:
a button gesture, a port, a mode, a firmware update.

1. Write the user's steps on the device as assembled, from the state it
   sits in: what powers it, whether it is ever off, when the MCU resets,
   and what is running at that moment (a watchdog, timers, a load, the
   display).
2. Every step must work in that state. A step that needs a reset, a
   removed cell, a debugger or a jumper is not a user's step; it may stay
   as a bench path, named as one in the README.
3. A hand-over to other code (a ROM bootloader, an updater, a second
   image) lists what the hand-over leaves running and what the other code
   expects at entry, each from its documentation, cited. What would not
   survive the hand-over is stopped or reset before it (M58).
4. Whatever the user keeps across it (a schedule, a calibration) is saved
   before the hand-over, and a host test drives the user's steps through
   the app: the hand-over happens only in the intended state, after the
   save.

Done when: the version's README gives the user's steps, each hand-over's
entry conditions cite their source, and a host test runs the steps.

## P27 — A part's datasheet, SPICE model and 3D model

When: a part enters a BOM, a simulation uses a vendor's model or one
written for the project, or a 3D body comes from a vendor.

1. Every part on the schematic gets rows in the project's
   `library/sources.csv`: a datasheet for each, a spice row for each U, Q
   and D (a model file, or a note saying why there is none), a step row
   where the vendor publishes a body. Its header is
   `MPN,Kind,URL,File,Member,Revision,Dated,Subckt,Ngspice,SHA256,Checked,Note`;
   the first `workcenter fetch ... --row` in a project with none writes it.
   Fetch the sanctioned way (P25 step 1): `workcenter sources --fetch` asks
   once under its own name and records a refusal, and `workcenter fetch
   <url> --to <project>/library/<maker>/<file> --mpn <MPN> --row` does the
   same for a file the library does not hold yet. A body that is empty, cut
   short, a web page, or a `.pdf` that does not start `%PDF` is refused and
   nothing is written. A file no site will serve is downloaded by a person
   and kept with `workcenter fetch --file <file> --url <url> --to ... --mpn
   <MPN> --row`; its row says Via did not fetch it. A maker whose only
   source of a curve is a web page (Samsung's weblib page) is kept as that
   page: `--kind page` to a `.html` name, never a row with no file, which
   leaves the curve not judged (M352). Several `fetch --row`
   calls may run at once: each appends under the library's lock and
   reads the rows again under it, so no row is lost (M350). The part's
   value on the schematic names the part those rows are for, copied from
   `sources.csv`, never typed from memory: a 2835 LED named after another
   maker's family sat on a board whose datasheet and model were
   Bridgelux's (M211). A part's facts for `workcenter ratings` start from
   `workcenter ratings <project> --facts-skeleton <REF> --out
   library/facts/<part>.json`, which takes every pin from the symbol and
   the source's SHA256 from this row and leaves `FILL` where the
   datasheet's numbers go; no script of one's own writes them (M355).
2. Keep each file as the vendor publishes it, its notice intact; a model
   that ngspice reads differently is translated into a copy in `build/`,
   never in the library. The row records what the file itself prints: the
   revision string as printed, its date, its SHA256, the day it was checked;
   a model's row also its `.SUBCKT` and the fixes ngspice needs (`ps`,
   `res-model`, `tolerance`).
3. A model older than its datasheet: read the datasheet's revision history
   for every change after the model's date (curves, a new manufacturing
   flow, a changed limit) and write down what it touches.
4. Before a model serves a design deck, run it at its datasheet's own test
   conditions in a deck whose expect file holds each table row's min and
   max as a `warn` bound. A model off its datasheet is named in the
   version's README with the datasheet value the design trusts there, and
   the design's own bounds come from the design (the firmware's constants,
   the parts' operating ranges), never from the model's first result.
5. A reference's whole letter prefix says what it is: D1 is a diode, DS1 a
   display, and a check that reads one letter takes one for the other (M63).
6. A value read from a datasheet's curve comes from `workcenter curve` on
   the PDF's vectors, the middle of the drawn line, with the figure and
   page named beside the value. A hand reading or a script of one's own is
   checked against a curve of known values first (M100).
7. A deck that goes to a person outside the project goes as a bundle:
   `workcenter sim <project> --bundle <dir>` writes each deck with its
   models, translated as the gate reads them, and the file that sets the
   mode, and proves the folder prints the gate's numbers from another
   place. The deck alone stops with an error or prints another number
   with exit code 0 (M105). A translated model is a changed copy of its
   maker's file: read the maker's notice before the folder goes to a
   third party.
8. Step 4 holds for a model written for the project too (a behavioural
   amplifier, a model fitted to a maker's): its own deck runs before any
   design deck includes it (M139).
9. A deck with a feedback loop runs each model alone first, and holds
   its operating point with bounds: the mid-rail, each amplifier's output
   at its DC value. ngspice's `source stepping failed` can end on a point
   with an output at a rail whose AC numbers pass (M143). A maker's model
   that will not settle in the loop is replaced there by one fitted to it,
   which step 4 holds to the maker's within its own deck.
10. A deck that stalls (a transient's step falls to nanoseconds, a corner
    never ends) is fixed in its step control, not skipped: `.options
    method=gear` with `reltol`, `vntol` and `chgtol` loosened, its answer
    checked against the other integration method. A deck is left out of
    the corners only with a reason no option fixes (M144).
11. A deck's load or stimulus is written as a sum in its header from the
    parts and the firmware constants it names (each string's watts, each
    efficiency), and a firmware limit the sum depends on exists in the
    firmware's code with a host test, before the deck's bounds are judged.
    A bus deck said "both strings at full current" over a load that was 1
    string's, and no firmware held the 2 strings to it (M210).
12. Before a part is placed, hold its footprint to the package drawing of
    its datasheet: its row in `parts.csv` carries its MPN, and `workcenter
    drc` prints no `footprint-drawing` line for it. A footprint is never
    chosen by the name of its size. A part Via holds no drawing of gets
    its drawing in `library/packages/` (the `ratings` skill, "A package
    drawing") (M405).
13. A footprint of the project's own is drawn with pin 1 upper left at
    rotation 0, and with a mark of pin 1, the + or the cathode on the
    silkscreen outside the body and on the Fab layer (M406).

Done when: `workcenter sources` passes for every board of the version, each
model a deck uses has its datasheet rows as `warn` bounds, each loop deck
bounds its operating point, no deck is skipped at the corners for a stall,
the README
names each model that is off its datasheet and what the design trusts
instead, and what left the project for another machine left as a bundle.

## P28 — A board's verification package

When: the user asks for requirements, a review, an inspection, or proof
that a design meets its parts' ratings; before a version is called ready
for anything beyond the bench; after a part swap or a feature, for the
circuits it touches. The `verification` skill is the how-to.

1. `workcenter verify <project> --init` writes the skeleton:
   `verification/` with the requirements, the system, a writeup per deck,
   the calculations and the traceability table, and fills from its run
   each writeup's results table and a requirement and a traceability row
   per expect bound (M354). A requirement with several rows is counted
   once, as its worst row says (M357). No script copies a run's numbers
   into it.
2. Write the operating profile and the conditions, expected and
   unexpected: every source class the power input can meet at its range's
   ends, a live plug, a faulty source up to the next standard voltage and
   the input part's rating; every load and its faults; storage, shutdown,
   the environment. Ask the user for what only they know.
3. One requirement per limit, each with its source (a datasheet table or
   figure and its revision, a standard's clause and edition, a firmware
   constant), its method, and the clause it would be inspected under.
   Read every section, table and figure number from the document's text,
   never from memory (M72), in the package and in any code comment that
   cites a standard or datasheet (M84). A tool or a test that cites a
   document declares it in a module-level
   `CITES = {"<index id>": "<where in it>"}`, and the document has an entry in
   `rules/references/index.json`; `workcenter references rules` fails the
   citation otherwise (M223). A limit computed from parts'
   values carries the tolerances its source names (M82). A requirement the
   owner restates or adds names "the owner's decision of <date>" in its
   Source; one the owner withdraws moves to the requirements' Withdrawn
   table (ID, date, decision, by), and its traceability row and every
   `"req"` naming it go.
4. Judge every limit at its corners: the datasheets' minimum and maximum
   rows, the source's range, each setting resistor's tolerance, the
   temperature. The SIM gate runs the temperature and the tolerances:
   write `sim/corners.json` first, the temperature range from the
   requirement that states it and each tolerance from its part's
   datasheet, each with its source (the `simulate` skill, "Corners").
   `verify` then judges each check at its measure's least and greatest
   corner (M107). A corner moves only what the deck and its models
   carry: give each resistor its coefficient, and where a model says it
   has no temperature in it, rest the requirement on the datasheet's own
   range in a calculation. A typical value is a check of the model, never
   a verdict (M70). A fitted model's value at a condition the datasheet does not
   tabulate is no maximum: take the nearest maximum row as flat, unless a
   figure read from the datasheet says otherwise (M83). Write the limit
   before the number it is compared with, then compare (M71).
   - The gate moves an element only when it is named like a board
     reference: name each part the corners should move as the board does
     (R34, not R34A). A deck that needs 2 copies of a part is 2 decks;
     read the deck's "varied" list in the gate's JSON once (M164).
   - A measurement behind a series part (a fuse, a shunt, a switch, a
     track) lists every current through that part, in both directions: the
     charge current, each rail's load, each load's edge. Each takes its
     corner (M92).
   - A fuse, or any series part, is checked at every event that moves
     charge through it: each load edge, the surge at assembly, a plug-in, a
     fault. Not only the event that put it there (M95).
5. One deck per circuit question; each bound that holds carries
   `"req": "<ID>"`. A requirement the design fails gets no bound and a
   FAIL in the traceability table, with its size and a proposed fix; a fix
   that changes the board is a new version (P22). A part with no maker's
   model is fitted to its datasheet and checked row by row; a stand-in
   never clamps at an absolute maximum, which is a bound on a measure
   instead. Every output that drives a capacitor gets its peak current
   measured and bounded by the pin's rating (M81).
   - Every track resistance a deck uses comes from `workcenter inspect
     resistance <board> <NET> --from <REF.PAD> --to <REF.PAD>`, which reads
     each layer's copper thickness from the stackup; the deck's comment
     names the command and its result (M93).
   - One deck run by hand runs only through `workcenter sim <project>
     --deck <name> --keep`, which prepares it as the gate does (the vendor
     models' translation, the PSpice mode). Never a bare `ngspice -b` on a
     deck that includes a vendor model (M94, M171).
   - A deck that switches a part to another model (a case at the part's
     maximum) writes 1 `altermod` line for each parameter, and prints a
     measure that shows the switch took: the part's resistance or
     threshold in that case, beside the hand value. ngspice 42 applies the
     first parameter of a line and drops the rest; the SIM gate fails a
     deck that has several on 1 line (M172).
   - A model value fitted from a transient (a gate charge, a delay) is
     fitted at the step of the deck that checks it, and the fit runs again
     at half that step: the 2 agree within 1 % before the model is written
     (M173).
6. One writeup per circuit with the template's sections; the nodal
   analysis solves the circuit by hand, cites each equation, and is
   compared with the deck.
7. Several runs at once on one project write to their own `--out`: runs
   sharing `build/` mix their reports (M73).
8. Helpers who write parts of one package at the same time work from
   `templates/verification/BRIEF.md` and `FACTS.md`, filled in a folder of
   the session's scratchpad (the `verification` skill's "Helpers"). A
   number pasted into a brief instead goes out stale or 2 ways (M174):
   - Each helper owns named files and edits nothing else.
   - Every fact is in FACTS.md with its home in the project; the brief
     points at FACTS.md and copies no fact (M98). A fact that changes is
     changed in its home, then in its FACTS.md row and change log, and
     every helper is told which row moved.
   - Every path in either file is a file that exists when the brief is
     sent; a document still to be filed is named where it is (M96).
   - The brief asks questions and states no behaviour that a run has not
     shown (M95).
   - The skill's two checks print nothing before the brief is sent.
9. `workcenter verify <project>` until it reports no problems.

Done when: `workcenter verify <project>` reports no problems with the decks
run at their corners, the package's README lists each FAIL with its size
and its proposed fix, each track resistance in a deck names the `workcenter
inspect resistance` run it came from, and the report to the user gives the
command's last line, the counts of PASS, FAIL and OPEN, and each withdrawn
requirement.

## P29 — Placing a part on a routed board

When: before a part goes onto a board that has been routed, or moves on
one: a fuse into a feed, a part shifted to make room. A spot is chosen
from what the board holds on every layer, never from courtyards alone.

1. The board's mechanical neighbours are in the design. Each strip,
   spacer, cell, shell or body that stands on or over the board is a
   `d.keepout(polygon, layers, name, parts=True)`, with `copper=False`
   where tracks and vias may pass under it. An assembly script is not the
   design: `workcenter design` and the DRC know only what `build()` holds
   (M87).
2. `workcenter inspect map <board> --box X0 X1 Y0 Y1` round the spot, and
   read every layer: pads, tracks, vias, pours, keep-outs, courtyards.
3. `workcenter inspect crossed <board> --box ...` on the spot lists the
   nets the router ran through it. Write a path for each before the part
   goes in: round the part, on another layer, or a hand route. A net with
   no path means another spot (M89).
4. `workcenter inspect islands <board>` (and `--net` for each other pour):
   which piece of the pour holds the spot, what that piece holds, and how
   many vias join it to the plane. A part that cuts the only path or via
   of a piece's pads makes an island; check that the inner layers there
   leave room for a new via, with `inspect probe --via` (M88).
5. `workcenter inspect probe <board> --part REF --at X,Y [--rot DEG]`, with
   `--footprint LIB:NAME --nets 1=NET,2=NET` for a part the board does not
   have yet: its courtyard against the others, its pads against the copper
   round them, and the keep-outs by name. A spot is taken only when the
   probe says `clear` (M90). The part's body is judged at its package
   drawing's largest dimensions, not its nominal ones: a body that clears a
   neighbour's pad at nominal and meets it at its maximum is no spot
   (M178).
6. Every hand via and track the change needs goes through `workcenter
   inspect probe --via X,Y --net N` or `--track "X,Y X,Y" --layer L --net
   N` before it is written into `design.py`: the probe knows the keep-outs
   and the project's inner-layer drill rule, which a check of copper and
   holes alone misses (M91).
7. Write the position and the hand copper into `design.py`. Route once
   with `workcenter design design.py --route`, then run `workcenter
   inspect islands` again and `workcenter inspect crossed <old board>
   --box ... --new <board>`. A net it reports open gets the path step 3
   wrote, not a second guess.
8. `workcenter gates <project>`.

Done when: `workcenter design` prints no `part:`, `via:` or `island:` line,
`inspect crossed --new` reports no net open, and `workcenter gates` is
GREEN after one route.

## P30 — A frequency plan

When: a board has a part that switches or a clock (a PWM output, a
switching regulator, a charge pump, a bus), before its SIM gate is called
done; again after a change of a frequency, or of an inductor or a
capacitor on a supply rail.

1. List every periodic source with its frequency, or its range, and where
   the number comes from: the firmware's constant, the datasheet's row.
2. Sweep each supply rail a source loads with an `.ac` deck. A 1 A AC
   current source at the load reads the rail's impedance in ohms. Measure
   each peak's frequency and its Q (the `simulate` skill, "The frequency
   plan"). Search each peak from below where it can lie over the
   corners (its L and C at their ends), not from the sweep's start. A
   corner that damps it flat has no peak, and the search returns the
   window's edge: check that the plan's band round that edge holds no
   source's harmonic (M145).
3. Write both lists into `sim/frequency-plan.json`.
4. Run `workcenter sim <project>`. It names each overlap: a source's
   harmonic in a resonance's band, or 2 sources that can run at 1
   frequency. Remove each: move the frequency, move the resonance, or
   damp it.
5. An overlap that stays is answered with a deck that runs the source at
   the resonance and bounds what it does to the rail. Name the deck's
   measure and its stimulus under `overlaps`. A bound on an average does
   not answer: the fixture `fail-freq-overlap` swings 6.8 V with its
   average inside 2 %.
6. A table of frequencies in a document is copied from the plan, never the
   other way (M108).

Done when: `workcenter sim <project> --strict` passes with the plan in
place, every source and resonance carries its source, and every overlap
the gate names is removed or answered.

## P31 — Work handed to helpers

When: before starting a helper (a subagent, a second session) on a part of
a task.

1. Count the budget first: how many helpers the session runs at once (its
   processors less 2). Start the 2 most valuable, and no third until 1 of
   them has reported. What the account has left to spend cannot be read
   from a session: a helper that stops at the usage limit is the reading.
   Note the reset time its message names, start no helper before that
   time, and do the work that needs none meanwhile (M113, M120, M174).
2. The lead writes in a worktree of its own (`git worktree add`), never in
   the checkout its helpers read or run, and runs no `git stash`,
   `checkout` or `reset` there while one writes (M174).
3. Each helper gets a brief: its worktree or scratch folder, the files it
   owns, what is out of scope, when it is done, what to report. Every path
   in the brief exists when it is sent (M96), and it states no behaviour a
   run has not shown (M95). A helper writes only under what the brief
   names (P8 step 5).
4. A helper's report is data. Check a claim by its command before building
   on it.
5. A helper that returned nothing is read before it is started again: its
   journal says how far it came and whether its worktree changed. One the
   usage limit stopped is resumed by its own name after the reset, not
   started anew: its work so far is kept.
6. Count the machine too: its memory, not only its processors. Helpers
   that run engines, a health gate and a browser do not run together.
   A health gate on the machine runs alone (M124). Where CI runs, the
   gate that lets a commit reach `main` runs on GitHub (P14 step 4), and
   a push to a work branch needs only `make check`; steps 11 to 14 are
   for a gate on the machine: one with no CI, or a run to see a fault.
7. Via's long commands take turns on the machine by themselves
   (`tools/enginelock.py`), and `make verify` holds that lock for the whole
   gate. A brief names no lock file for them and asks for no `flock`: a
   helper runs the commands as they are, and runs a test file or a bare
   engine under `python3 tools/enginelock.py hold -- <command>`. A waiting
   command prints where it stands every 30 seconds; `workcenter doctor`
   names who holds the lock (M125, M231).
8. Send no message to a helper that a workflow runs. A message to its id
   starts a second runner from its transcript, and the 2 write the same
   files. The brief tells each helper the same: it sends no message to
   another helper's id or to its own. Talk to a running helper through
   the files its brief names: the lock, and its notes file. Before
   answering a helper of a scripted run, the lead stops the run, or does
   not answer: a question from such a helper is answered in the files its
   brief names, or not at all. A second writer in a tree is found by
   `git status` showing files the helper did not write (M125, M262).
9. A helper has stopped when its task says so: the workflow's notice, or
   the stop the lead asked for. A quiet transcript is no stop. Change no
   file a helper owns before that (M125).
10. When a landing is accepted, the lead removes that piece's worktree
    (`git worktree remove`, which refuses a tree with changes) and the
    folders of copies its reviews and its landing prep made. Before a
    health gate and before sending helpers, the lead reads `df -h` on the
    scratch folder; with less than 5 GB free, it clears the copies of
    landed pieces first. The 5 GB is the lead's choice: here a whole
    checkout with its build folders took about 410 MB, and a review's
    copies up to 2440 MB (M271).
11. The brief keeps each run short. A helper's test command takes at
    most about 5 minutes; a longer list is split into parts. Before each
    part, and before each run of a loop, the helper looks for the gate's
    lock (`GATE.lock` in the folder `gate-and-push.sh` takes as
    `GATE_DIR`) and waits while it exists. It waits in a sleep with
    nothing else running (`sleep`, or `time.sleep` in a script):
    `ee-agent-kit/lead/quiet.py` counts that as quiet. A run over 1 minute
    goes behind the engine lock (step 7). The lead does not end a helper's
    process to free the machine: the session may refuse it, and the brief
    is the place to keep runs short (M274, M275, M277).
12. The health gate runs in the background with a time limit longer than
    its longest wait plus its run: 2 hours here, where the run took 919 s
    and 1 wait for the engine lock and quiet took 50 minutes (P8 step 9,
    M273).
13. A tool that a running gate calls (the quiet check, the gate script)
    is not edited in place. Write the new version beside it and move it
    into place in 1 step (`mv`), or stop the gate first (M278).
14. A cleaning of the disk names only folders that no running process
    uses: look first (`pgrep -a pytest`, and `ps -ww -eo pid,args` for each
    folder's name, P7 step 11). Never remove pytest's temp root (`/tmp/pytest-of-<user>`)
    while a pytest runs; a helper's own run takes `--basetemp` under its
    own folder (M276).
15. A piece whose independent check is still running does not merge.
    If the lead merges it anyway, it says so in the pull request and in
    STATUS ("the check had not reported"), and the check's findings are
    read against `main`, not the branch: each finding that holds on `main`
    is a defect of `main`, and its fix is the next landing, before any
    other piece on the same files (M309).
16. A brief states another program's behaviour only as read in that
    program's source or documentation, or as seen in a run, and names
    which. A claim the design's safety rests on is checked that way before
    the design rests on it; a helper who finds it false says so first,
    and the documents carry the correction (M310).
17. A brief that keeps a program off the machine names every program of
    its family by name (apt, apt-get, apt-cache, apt-config, dpkg,
    dpkg-query, pip, docker) and says "start none of them, with any
    argument, `--version` and other queries included". What such a
    program would say is read in its source or documentation, or the
    helper asks the lead. A brief that asks for the engine lock says that
    a test file whose tests start an engine runs whole only behind the
    lock, or with `-m "not engine"` without it, and that the helper reads
    the file's marks before it runs the file (M311).
18. Pieces built side by side from 1 base name, in the plan, each file
    more than 1 of them writes (its shape, its keys), each name more than
    1 of them adds to a shared module, and each rule 1 of them adds that
    the others' files must keep (a scan of every test file, a list of
    paths, a mark of readiness). The merge of the round runs the whole
    fast lane and every scanning test, not the files the merges touched:
    a clean textual merge says nothing of 2 names for 1 thing (M322).
19. A helper keeps the brief's own rules as it keeps the product's:
    repository files through the editor, no `cd`, nothing written under
    the shared clone but through its own worktree's git (no stash, which
    writes a ref there), and every number in a commit message or a note
    counted from the run. A break is written in the helper's notes, and
    the lead names it in the round's MISTAKES entry (M323).
20. A helper stops a run by the process id it started it with, never by a
    pattern (`pkill -f <a board's name>`): on a shared machine the pattern
    matches the other helpers' runs of the same fixture (M411).
21. Checks built apart are joined before they land. Every fixture of each
    runs through `erc` and `drc` with all of them on: a fail fixture
    fails on its own check's lines, and each line another check prints on
    a fixture is read until its cause is the board's or the check's. A
    line that stays is written, word for word by its check, in the test
    that holds every line of the group (`tests/test_pins_group.py`). 1
    fact has 1 place in the project's files, 1 fault is 1 line, a
    document has 1 entry in the index, and a board that holds adds
    nothing to a gate's line. A fixture whose statement is the thing
    under test (a line that must stay `not judged`) is named before any
    statement is added to the fixtures (M423, M434, M435).
22. A helper's check is read again with its documents open before its
    sweep is reported. For each kind of failing line, read the cited
    page against 1 board that fails: the sentence must say that this
    board is wrong, not only stand on the page. A line the sentence does
    not cover is a false alarm: the rule is narrowed to what the sentence
    says, or the line becomes `not judged`. A board that must pass and
    prints a warning is read until the cause is the board's or the
    check's; it is never recorded as left (M424, M436).

Done when: every report is read, each helper's changes are merged or
removed, and `git worktree list` shows only what is still in use.

## P32 — A deploy to an outside host

When: creating a project on a host that serves pages (Vercel, GitHub
Pages), sending it a first deployment, or changing a file a site serves.

1. Before the first call, read what the host does with a project's first
   deployment. Vercel makes it the production deployment, whatever branch
   it comes from (M122).
2. A page that describes work on a branch goes to a preview. Where the
   host cannot give a new project a preview first, say so to the owner
   before the call, and name what production will show.
3. After the deploy, fetch each address the site answers at, the one its
   canonical link names included: the status code, the canonical link,
   and each file the page names with its `Cache-Control` (M157).
4. Write an address into a document only after that fetch (P5), with the
   deployment's target as the host reports it.
5. A stylesheet or a script the page names gets a new address when its
   content changes: `site/build.sh` names each with its checksum. A cache
   that keeps it longer than the page then fetches the new one (M157).
6. The site's address is written in `site/vercel.json`. A new production
   domain changes that file. Vercel's `VERCEL_PROJECT_PRODUCTION_URL` kept
   the older domain after a new one was added (M205).

Done when: the address answers with the page of the commit the document
names, and the document names the target the host reports.

## P33 — Rewriting a history

When: the owner asks for commits to change that are already pushed: an
author, a message line, a file that must leave every commit.

1. Give the owner the old history first, as 1 bundle of every ref
   (`git bundle create <file> --all`).
2. Rewrite in a fresh clone, never in a work tree. Change only what was
   asked: a message that loses no line keeps every byte (M123).
3. A commit that a file cites gets its new name in that file too, in the
   same rewrite: rewrite once to learn the name, then again with it.
4. Before the push, have the result rebuilt from the old commits by a
   check that is not yours: each new commit object from its old one and
   the rules, hashed, equal to the new id. Fix what it finds and have it
   checked again.
5. Let the gate pass the exact commits that will be pushed. Push them
   first to a new work branch, ask CI for a run by hand
   (`gh workflow run ci.yml --ref <that branch>`), and go on only when
   its `verdict` is green on each branch's head. Where there is no CI,
   run `make verify` on each tree.
6. Name what follows the default branch before it moves: CI, a deploy,
   another repository that clones it. Replay that repository's checks
   with the old tree and with the new one.
7. Push every rewritten branch in 1 atomic push, with a lease on each
   branch at its full old hash.
8. Afterwards move each work tree to its new commit. Tell the owner what
   the push cannot change: the commits a pull request page keeps, a
   branch this session cannot delete, a clone that holds the old history.

Done when: the remote's branches are the checked commits, the gate
passed them (CI's `verdict` green, or `VERIFY GREEN` where there is no
CI), and the owner holds the old history and the list of step 8.

## P34 — The form of a new product

When: a request names a thing to make and its form is not written yet:
where it sits, how it is held or worn, how many boards and how each lies.
Again before boards that join into a solid are laid out.

0. Write `feasibility.json` and run `workcenter feasible` (the `feasible`
   skill) before a part is chosen. INFEASIBLE goes to the owner with its
   relaxations. A new limit is a row in `rules/feasibility/limits.json`
   with a document of the index and its page; a paid standard's number is
   left out.
1. Before the first design file, write the form in 2 sentences: what the
   thing is, where it sits on or by its user and how it is held or worn;
   how many boards, and how each lies (flat, round a finger, folded,
   stacked). Take the form from how the thing is used, never from the
   request's word for the board.
2. Say those sentences in the first message to the owner, with the first
   board's size, and go on working. A wrong reading then costs a reply,
   not a design (M129).
3. When the owner has a project of the same kind (a prototype series),
   read it before the first version and keep its layout (P22).
4. Boards that join into a solid: compute each board's corners in the
   solid's frame, and check in the project's own code, each time it loads,
   that every 2 boards that join share their corners. Angles that sum to a
   turn are not enough: faces round a circle that all touch it close only
   when their alternate faces add up equally (M130). A render is not the
   check.

Done when: the form's sentences are in the first message and in the
version's README, and the project's code refuses a solid whose joints
miss.

## P35 — Harvesting what the projects found

When: a project's version has landed, a branch is about to be deleted, or
the owner asks what the projects taught Via.

Every project leaves findings in 4 places: commits on a branch that never
reached `main`, scripts it wrote because Via had no tool, the
mistakes log, and its own notes (`LOOP.md`, each version's README). A
finding is a gap in Via, never a board's own fault.

1. Fetch every branch: `git fetch origin
   '+refs/heads/*:refs/remotes/origin/*'`. Run `python3 tools/harvest.py
   branches`. A branch at 100 % has landed, whatever its commits are
   called on `main`. For a branch under 100 %, read the lines the listing
   names. Each is on `main` in other words, or is a finding.
2. Work that `main` lacks belongs to its branch. List the open pull
   requests, and fetch the branch again right before any change that
   builds on it: its own session can be at work (M181).
   - A branch with an open pull request lands by its own commits. Start
     the harvest's branch on its head, change nothing of it, and say in
     the report that it waits for its merge.
   - A branch with no pull request and no commit for a day is copied:
     `git diff <base> <tip>` applied with `git apply --3way`, its mistakes
     at the next free numbers first, in its entries and in every added
     line that cites one. Then read each log the copy touched: a 3-way
     apply puts an entry where its context matched, which can be the
     middle of the log. See each of its tests fail on `main`'s code.
   Before the merge, the whole suite passes on the merged commit (CI's
   `verdict` on its pull request, or `make verify` where there is no CI),
   not only the tests of the files the merge touched: a branch older than a
   check of `main` fails it with no conflict in the check's file. 22
   library tables of 2 branches named this machine's paths, and `main`
   went red (M217).
   The work has landed when the listing shows the branch at 100 %.
3. Run `python3 tools/harvest.py scripts`. A script that 2 or more
   projects wrote is a tool Via lacks. Read the newest file of
   each project, and write the finding with the calls they share.
4. Run `python3 tools/harvest.py mistakes`. An entry that names an
   earlier entry of its own process is a step that did not hold. A step
   broken 2 times gets a machine check (P13 step 3): a hook, a test, a
   tool's refusal. The finding names the check.
5. Read each project's `LOOP.md` and its versions' READMEs since the last
   harvest. What the project did by hand, or worked round, is a finding.
   With helpers (P31), 1 reader takes 1 or 2 projects, 1 the mistakes
   log, 1 the projects' own scripts, each with a limit of 10 findings.
   A reader also reports what it left out for the limit: read that list
   too. 2 of the first harvest's findings stood only there.
6. Write each finding with its evidence: a path with its line, or an
   entry's number, and the words as they stand there. Look for the thing
   in `tools/` and `.claude/skills/` first, and write what the search
   found. Much has landed already. Hold every quote to its file with a
   script before anything rests on it. 2 findings of the same gap are 1
   candidate with the evidence of both: the same gap found by 2 readers
   from 2 projects is the strongest evidence a harvest gives.
7. Give each finding 6 whole numbers:
   - `frequency`: 1 = met once; 2 = met in 2 projects, or 2 times; 3 = 3
     or more.
   - `cost`: 1 = minutes; 2 = an hour, or a route, a render or a version
     done again; 3 = several hours, or a wrong result that reached a
     committed file, a fabrication output or the owner.
   - `leverage`: 0 = cosmetic; 1 = saves an expert time; 2 = turns a step
     done by hand into 1 command; 3 = turns a judgement, or an error
     nothing reported, into a gate's failure or a tool's refusal.
   - `generality`: 1 = this board only; 2 = a class of boards; 3 = every
     project.
   - `effort`: 1 = half a day with its tests; 2 = 1 or 2 days; 3 = a week,
     or a new subsystem.
   - `risk`: 1 = adds beside what is there; 2 = changes what a tool
     writes; 3 = changes what a gate judges.
   `value` is the sum of the first 4, `price` the sum of the last 2, and
   the rating is `value` less `price`.
8. A reader who did not write a finding tries to refute it before it is
   rated (P31 for a helper): each quote at its place, the thing missing
   from the tools, each score against its anchor. A finding the reader
   cannot stand behind is dropped, and the reader's scores stand where
   they differ: of the first harvest's best 15, none was dropped and 10
   changed. What the reader notes about the way to build it goes into
   the brief of whoever builds it.
9. Each finding is 1 row of the table under "Later" in ROADMAP.md: its
   rating, its words under a title in bold, its evidence, the 6 scores,
   and the day its reader checked it. A row that no second reader has
   read carries `no`, even when a script held its quotes to their files:
   22 rows of the first table's draft had a day they had not earned. In a
   row, a line number stays only with a file under `examples/`; a file of
   Via's own code is named with its function, since its lines
   move with every commit. The rows stand in order of rating, the highest
   first. `python3 tools/harvest.py later` holds each rating to its
   scores, each score to its anchors, the rows to their order and the
   evidence to the files; `make verify` runs it. A candidate met during
   other work enters the same way, with `no`.
10. The queue's next item comes from the top of the table unless the
    owner names another. A candidate that ships leaves the table for
    "Shipped", with its evidence.

Done when: every branch is at 100 % or its row of the listing has an
answer; `python3 tools/harvest.py later` prints no problem; every finding
of this harvest has the day its reader checked it.

## P36 — A work card for each piece of work

When: before the first edit of a piece of work on a branch; again at each
landing, at each block and when `make verify` ends; and when the work
lands or is dropped.

1. Before the first edit, print the card: `workcenter now . --item <N or
   1 line> --status Todo --left "<step>"`, or `--status "In progress"
   --doing "<first step>"` when the work starts at once. Follow
   `.claude/skills/now/SKILL.md` steps 1 to 4: 1 issue titled with what
   `--title` prints, the card as its body and the label `enhancement`, or
   `--write` to a checkout of the `status` branch.
2. Rewrite the card, never comment on it: after each commit that lands a
   step, at each block, and after each `make verify`, whose verdict the
   card reads from `build/verify.json`. Work that waits on someone stays
   `In progress`, with `--blocked "<who or what>"`; the label `question`
   when it waits for the owner's decision, `help wanted` when it needs
   something from outside.
3. Close it: landed with `--status Done --doing "Landed on main as <short
   hash>"` and the issue closed as completed; dropped with `--status Done
   --doing "Dropped: <reason>"` and the issue closed as not planned.
4. The card names the branch, never an assistant, a model or a session,
   and repeats nothing else the project board shows.
5. When the board shows a card in a column its `**Status:**` line does not
   name, or not at all, run the workflow Board by hand (`gh workflow run
   board.yml`) and read its lines (the `now` skill, steps 15 and 16). Never
   drag a card.

Done when: every branch with work in progress has 1 card whose Updated
line is no older than the branch's last commit, and every landed or
dropped card's issue is closed.

## P37 — Words a reader reads

P35 on main until the merge of 2026-11-17.

When: writing a post for the site's blog, the blog's own words, or a
message to the owner.

1. On the website and its blog, write by `docs/WEBSITE-WRITING.md`, the
   owner's rules of 2026-11-18: contractions, 1 idea in a sentence, and
   none of its ban list. Read the file before the first sentence.
2. In a message to the owner, write in American Simplified Technical
   English by `TONE.md`'s rules, and leave out the patterns its rule 10
   names: personification, an intensifier, a list of 3 for rhythm, an em
   dash, an opener that judges or announces, a closing offer (M206).
3. Read the draft against the checklist at the end of
   `WEBSITE-WRITING.md` (or `TONE.md` rule 10 for a message) before it is
   shown, then run the docs tests: they hold each post to the limits a
   machine can count.

Done when: the docs tests pass on every post in `blog/`, the page passes
`WEBSITE-WRITING.md`'s checklist, and a message has none of `TONE.md`
rule 10's patterns.

## P38 — A check of what nobody declares

When: adding, changing or merging a check that reads a board or a
schematic for a fault no project declares (a row of `DRC_CHECKS` or
`ERC_CHECKS` in `tools/workcenter`).

1. Name the 1 owner of each fault before the code. Run the other checks
   of the gate on the new check's fail fixtures: a fault 2 checks see has
   1 line, the other check leaves it, and its docstring says to whom
   (M412). Before a group of checks is merged into a branch that holds
   other checks, run the gate of the merged tree on every fail fixture
   of both sides, and read each fixture's lines for 2 that name 1 fault
   (M414). A group joined on a branch cut before other checks landed is
   not joined yet: merge the default branch into it first and sweep
   there, so that each side's boards meet the other side's checks
   before the group is handed on (M437).
2. A fact 2 checks need is read by 1 function: what a connector is and
   which side its plug comes from (`tools/access.py`), where a part's body
   is and which plugs a document sizes (`tools/mechfile.py`). A fact a
   project states stands in 1 key of `mechanical.json`, under the id of
   the check that owns it. No check gets a statement file of its own
   (M412).
3. Every number comes from a document of the references index, with its
   place. Open the document (`workcenter references fetch --to <folder>
   <id>`) and read the number before the rule is kept. Where no document
   gives a number, the rule holds a property, or it does not judge and
   asks for the maker's figure. A comparison with the part's own size is
   a number too. 1 document has 1 entry of the index (M412).
4. Each line names the part, the place, the measure, the limit with its
   document, and the step. `tools/guide.py` has a hint for the start of
   every line, and the hint's heading exists in a skill. A line that asks
   for a statement shows the whole of what to write. A reason or a
   number on a line comes from a document that speaks of that kind of
   part: read the sentence, and where it speaks of another kind (a
   microcontroller's reset for a translator's pin, a logic device's VCC
   pin for a potentiometer's end) the line says only what the files show,
   or it is `not judged`. Before a default reason is kept, read the
   part's own entry in the tables the other checks hold (M427). Kind is
   not enough: 1 family's guide says nothing of another family (an
   MSP430's reset for an RP2040). What a part does is looked up in a table
   by the part, each row with its own document and page. A part with no
   row prints that no word of it is read, with no cause and no cure. A
   test hands the check a made-up part of the same kind and asserts that
   its line names no document (M429).
5. A declaration the project lacks is `not judged`: a warning, and a
   failure with `--strict`. A fault read from the files alone fails
   without it. A board that holds adds nothing to the gate's line.
6. Sweep every fixture under `tests/boards` and each example's newest
   version with every check of the gate, not with the new one alone. A
   pass fixture has no line of any check, and a fail fixture has its own
   check's lines alone, or its row in `tests/boards/README.md` says which
   other lines it has and why. Each false alarm gets a test (M412).
   A `not judged` line is read against the board as a failing line is:
   it asks the board's owner for a statement, so ask first whether the
   part can do what the line says of it. A transistor whose body diode
   passes its supply switches nothing, and no rise time answers the
   line (M440).
   A rule that reads pads or holes also runs over every footprint of
   KiCad's libraries (`/usr/share/kicad/footprints`), before its
   release: read each footprint it fails, and put the rule right with a
   fixture, or name the footprints left in `STATUS.md` (M418).
7. Run every path 1 time with its engine before the merge: the gate
   through `workcenter drc`, EXPORT's part on a panel KiKit made, the
   module's own command, and a new project from `workcenter new` to
   `gates --strict`. A test that waited on a lock and never ran is no
   evidence (M413).

Done when: the sweep's table has no false alarm, each engine test of the
check has passed 1 time on the merged tree, and a new project is GREEN on
`gates --strict`.

## P39 — A fault found in a board

When: a fault is found in a board Via made, an example's or a user's, by a
reader, a reviewer, a fab or a measurement, and no gate had failed it. A
board task with this repository read-only reports the fault, and the
steps are a task on Via itself.

1. The fault is a mistake of Via: it gets an entry (P13), also when the
   board is put right the same day.
2. Add the gate first. Draw the fault as a fixture under `tests/boards`,
   see the gates pass it, write the check (P38), and see it fail the
   fixture. The entry's line is `Prevention: GATE: ...` with the check's
   file and the fixture.
3. Then ask what let the fault be drawn, of each in turn:
   - the generator (`tools/kicadgen.py`) and its defaults;
   - the block that drew the part of the board (`tools/blocks.py` and the
     files beside it);
   - the template a new project starts from (`templates/project/`);
   - the skill the design followed (`.claude/skills/`);
   - what `workcenter next` said at that step (`tools/guide.py`).
   Change each that led to it. Where the generator or a block drew the
   fault, a new board must not have it: change the default, or refuse
   the fault at design time, with a test that draws the same circuit
   again. The entry has a second line for it, `Prevention: DEFAULT: ...`
   or `Prevention: REFUSAL: ...`.
4. Run the new gate on every example's newest version (P38 step 6). The
   same fault on another board is the same entry; each board's repair is
   a version of its own (P22).

Done when: the fixture fails on the new check's line, the entry names the
gate, and the entry names the default or the refusal too, or says that
neither the generator nor a block drew the fault.
