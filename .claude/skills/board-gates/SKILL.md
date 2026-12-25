---
name: Board Gates
description: Runs ERC, DRC, simulation, and fabrication export on a KiCad 10 project in order, then drives the fix loop until the board is GREEN.
---

# Board Gates

A board is done when `workcenter gates <project> --strict` prints GREEN.
For a project with a `ratings.json`, that GREEN needs its ratings held:
the line above the verdict says `RATINGS held`. This skill runs the gates, reads the reports, and fixes the design until
they pass. The gates are listed in `WORKCENTER.md`; a project may add
gates, never remove one.

`workcenter next <project>` names the one next step at any point: the
command, the reason, the fix for the first failure or warning, and when
the step is done. Run it whenever the next step is not plain.

## When

- A board must be called done.
- A pull request changes a `.kicad_sch` or `.kicad_pcb` file.
- A human asks whether a board passes.

## Inputs

1. The project directory: one `<name>.kicad_pro` with `<name>.kicad_sch`
   and `<name>.kicad_pcb` beside it.
2. `workcenter` on `PATH`. `workcenter doctor` must report `ok` or
   `degraded`.
3. Optional `sim/*.cir` decks with `sim/*.expect.json` bounds.

## Steps

1. Run `workcenter doctor`. `kicad-cli MISSING` means the environment has
   no toolchain. Stop and report that; `install.sh` is the fix, not a
   workaround.
2. Run `workcenter gates <project> --json`. The output is 1 record per
   gate with `status`, `summary`, `details`, `artifacts`. The same data
   lands in `<project>/build/gates.json`. The run stops at the first red
   gate. Without `--json` the last line is the verdict, and every
   failure and warning is printed above it:

   | Last line | Meaning | Exit code |
   |---|---|---|
   | `GREEN` | Every gate that had something to run passed, with no warning. | 0 |
   | `GREEN with N warnings` | The gates passed and named N things they did not fail on. Each is printed. Not done. | 0 |
   | `GREEN ... (nothing to run for: erc, drc, export)` | The same, for a project with decks and no board. The line names the gates that had nothing to run. | 0 |
   | `RED` | A gate failed or an engine stopped with an error. | 1 |
   | `RED (ratings not held)` | `--strict`: every gate passed, and the project's ratings are not held. | 1 |
   | `SKIPPED (SIM: engine missing)` | A gate did not run because its engine is absent. Never GREEN. | 2 |

   The line above the verdict is about the ratings. `gates` does not run
   `ratings`; it reads `build/ratings/report.json`:

   | Line | What to do |
   |---|---|
   | `RATINGS not asked for: no ratings.json beside the schematic` | Nothing here. The verdict is the gates' alone. |
   | `RATINGS held: ...` | Nothing. The record says `RATINGS HELD` and no input of it changed since. |
   | `RATINGS not held: <why> (workcenter ratings <project>)` | Run the command in brackets and follow the `ratings` skill until it prints `RATINGS HELD`. Then run the gates again. Without `--strict` the run counts this as 1 warning. |

   `<why>` is `no build/ratings/report.json yet`, a stale record, a record
   that is no record of a run (`build/ratings/report.json: details is no
   object`), or the last run's count: `N not judged`, `N fail`, `nothing
   judged (N not judged)`. The record names each file its run read with its
   SHA256: the schematic, `ratings.json`, the parts files it was given
   (`--parts`, else `parts.csv`), the pack and every facts file. It is stale
   when one of them is `changed after the last run`, `is gone since the last
   run`, or a file the next run would read `is new since the last run`. A
   file touched and not changed is the same file.

   With `--json`, stdout holds the gates' records alone, and these 2 lines go
   to stderr.
3. For a red gate, read its report before touching the design:
   - ERC: `build/erc.json`, `sheets[].violations[]`.
   - DRC: `build/drc.json`, `violations[]`, `unconnected_items[]`,
     `schematic_parity[]`. A rule named `sierra-web: ...` (or another fab's)
     is the fab's published limit, from `rules/`: the board moves to meet it,
     the rule does not. `--fab <name>` checks a fab's limits on a board whose
     design does not name one.
   - SIM: `build/sim/<deck>.log` and the `checks` block in the gate
     record.
   Each violation has `type`, `severity`, `description`, and
   `items[].pos` in millimetres.
4. Fix the design, not the rules. Edit the schematic or the board so the
   violation goes away. Changing a rule's severity or a design rule to
   silence an error needs the human's yes and 1 line in the commit
   message that names the rule and the reason.
5. Re-run from step 2. 1 fix, 1 commit, with the gate's summary line as
   evidence in the message. Loop until GREEN.
6. Give each circuit the board asks a deck for its deck. The SIM gate
   prints `not judged: the I2C lines ...` for an I2C line with a pull-up and
   no rise-time deck, and `not judged: U1 (...) feeds the loads ratings.json
   states ...` for a regulator with a stated load and no load-step deck: a
   warning, a failure with `--strict`. A board with such a line is not done,
   even when every deck it has passes. Run `workcenter next <project>`: its
   RUN line copies the deck from `templates/project/sim/`. Fill it as the
   `simulate` skill, "Decks a board asks for", says, then go back to step 2.
7. GREEN: fabrication outputs are in `build/fab/` (gerbers, drill, BOM,
   schematic PDF). Run `workcenter render <project>` for the schematic,
   board, 3D and per-layer images in `build/render/`, and the turning GIFs
   (`--views spin`) that `PROCESSES.md` P23 asks of a finished version. Report the gates table, the
   counts, and the artifact paths. `build/` stays out of the repository;
   images the README shows are copied into the project's `docs/`. In a
   project kept as version folders, `workcenter gates <board> --report
   <version>/docs/gates.md` writes each board's table and deck list into
   the report between its markers, and `workcenter pictures <version>`
   draws and copies every picture P23 asks for. A strict board with a part
   that has no 3D body fails it before any engine starts, on 1 line that
   names the part and the folder its body was looked for in; `workcenter
   doctor`'s `3dmodels` row says when the 3D library holds no body.
8. A generated design (`design.py`, see `board-design`) is fixed in the
   Python and regenerated with `workcenter design design.py --route`,
   never by editing the `.kicad_*` files. Its router is `auto` (the
   `router:` line says which ran), and a route that leaves the board worse
   (more connections open, or as many and more DRC errors) is not written
   over it (M369): an
   `unconnected_items` failure is answered in the design, then routed again.

## The loop

The gates are the verdict, and a gate run is the slow step. Between 2
gate runs use the quick loop: `check`, `check`, `check`, `gates`,
`finish`.

1. `workcenter check <project>` after each fix. It generates and routes a
   project that has a design file, then runs ERC, DRC with the legend, and
   SIM as written. It runs only the stages whose files changed since their
   last pass, and prints a failed stage's first problems.
2. `check` is no gate: no corner, no frequency plan, no export, no
   `build/gates.json`. Its last line says so. Never report a board as
   done on it.
3. When no stage fails, go to step 2 of "Steps": `workcenter gates
   <project> --strict`.
4. On GREEN, `workcenter finish <project>` does step 7's commands in 1
   run: the gates with their report, `pictures`, `costs`, `sources`,
   `verify` and `docs`. A step the project is not set up for reads `NOT
   SET UP`. Its last lines list what a person must still do: read them
   into the report.

## Common violations and the fix that addresses them

| Gate | Type | Fix |
|---|---|---|
| ERC | `pin_not_connected` | Wire the pin or place a no-connect flag on it. |
| ERC | `power_pin_not_driven` | Add a `PWR_FLAG` symbol to the net. |
| ERC | `lib_symbol_mismatch` | Update the symbol from its library. |
| DRC | `clearance` | Move the track or pad; check the net class clearance. |
| DRC | `track_width` | Widen the track to the net class minimum. |
| DRC | `unconnected_items` | Route the net or mark it with a no-connect in the schematic. |
| DRC | `schematic_parity` | Footprint or net differs from the schematic. Update the board from the schematic in KiCad, then re-run. |
| DRC | `courtyards_overlap` | Move the footprint. |
| DRC | `silk_over_copper` | Move the silkscreen text. |
| DRC | `hole H1: ...` | "Mounting holes" below. |
| DRC | `isolation ...`, `edge ...`, `shell ...` | "Isolation" below. |
| SIM | bound failed | The circuit misses the spec. Change values in the schematic, then update the deck. |
| SIM | bound failed `at <corner>` | The circuit holds as written and fails at that temperature or tolerance. Change the circuit; the `simulate` skill, "Corners". |
| SIM | `no sim/corners.json` | Write the file: the temperature range and each part's tolerance, each with its source. |
| SIM | `frequency plan: ... no overlap answers it` | A source or its harmonic is on a resonance. Move one of them or damp it; the `simulate` skill, "The frequency plan". |
| SIM | `ngspice exit` | Read `build/sim/<deck>.log` at its first error line. |
| SIM | `not judged: the I2C lines ...` or `not judged: U1 (...) feeds the loads ...` | The board asks for a deck it has not got. Step 6. |
| SIM | `<deck>.cir:<n>: still says fill: ...` | A copied template: write the value line `n` names, then delete the line. |

## Mounting holes

KiCad's DRC holds copper off a hole by the board's hole clearance alone,
0.25 mm in a generated board. It does not know that a screw goes through
the hole. A pour that far from an M3 hole lies under the screw's head,
with the solder mask between, and a scratch in the mask ties the net to
the enclosure. The DRC gate (`tools/holes.py`) judges what KiCad does not:

- Each bare hole, each plated hole on no net and each cutout inside the
  outline: the least distance from its wall to copper of any net, on
  every copper layer, filled pours and inner planes included. The limit
  is the fab's own (`rules/holes.json`); with no fab named, the least of
  the 4 fabs.
- Each hole a screw goes through: any hole from 2.0 mm, a pad's, a via, a
  cutout or a slot open to the board's edge, whatever its footprint is
  called and whatever net it is on. `mounting.json`, beside the board, says
  what goes through it, or that no fastener does. A hole with no entry is
  `not judged`: see "A project from before these checks", below.

1. In a design file, place the hole with `d.mounting_hole()`
   (`board-design`, step 2). It writes the entry. For a connector's pegs or
   shell tabs, a window or a tooling hole, call `d.no_fastener("J4", "the
   socket's own pegs")`, or `d.no_fastener("@112.5,107.5", "<why>")` for 1
   hole by its centre. Go to step 3.
2. A board with no design file: write `mounting.json` with the Write tool,
   1 entry for each hole's reference:

   ```json
   {"holes": {
     "H1": {"fastener": "M3", "front": "washer", "back": "standoff", "bond": "none"},
     "H2": {"fastener": "M3", "front": "pan head", "back": "insulated", "bond": "GND",
            "why": "a nylon spacer under the board"},
     "J4": {"fastener": "none", "why": "the socket's own pegs"}}}
   ```

   - `fastener`: M2, M2.5, M3, M4, M5, M6, #2, #4, #6, #8 or #10.
   - `front` (the F.Cu face) and `back`: the widest metal that touches the
     board there: `pan head`, `socket head`, `washer`, `standoff`, or
     `insulated` for none, with `why`. Metal the table lacks (a nut, a
     bracket) is `{"diameter_mm": 9.0, "source": "<document, page>"}`, with
     `bore_mm` when it lies loose on the screw. The source names a document
     of `rules/references/index.json` or of the project's
     `library/sources.csv` (`workcenter fetch` adds the row).
   - `bond`: `none` for a fastener that touches no net, or the net it is
     tied to. Take it from the requirement, not from the board as drawn.
   - A reference speaks for each hole of its footprint. 1 hole is named by
     its centre, `"@112.5,107.5"`: a cutout, a via, a slot in the edge, 1 of
     several holes, or a hole of 1 of 2 footprints with the same reference.
3. Run `workcenter drc <project>`, or `workcenter inspect holes <project>`
   for the holes alone. Each hole has 1 line: its drill, its fastener,
   its bond, and on each layer the distance to copper beside the least.
4. Act on each failure:

   | Line | What to do |
   |---|---|
   | `... is a mounting hole and the project does not say ...` | Step 1 or 2. |
   | `a M3 screw passes it and the project does not say what goes through it` | Step 1 or 2: the fastener, or `none` with what the hole is for. |
   | `<layer>: copper of <net> (...) is X mm from the wall, under Y mm (...)` | Keep that copper off: `d.mounting_hole()`, or `d.keepout(..., pours=True)` round a hole that is no mounting hole. The brackets say what Y is made of. |
   | `bond is "none" and its pad is on <net>` | Use the bare hole, or state the bond the requirement asks. |
   | `it is bonded to <net> and is not plated` | Use a plated hole with a pad on that net on both faces. |
   | `its own copper reaches X mm ...` | Take a smaller pad: copper past the metal is copper no one covers. |
   | `a M4 screw, 4 mm, does not pass ...`, `the metal there ... slips into ...` | Correct the hole or the fastener. |
   | `... wider than its own ...`, `... is insulated: say why ...` | Name the fastener that is used, or write `why` in the entry. |
   | `the source ... names no document` | Name the document the number was read from. |
   | `mounting.json ...` | Correct the entry the line names. |
   | `not judged: the pour ... is not filled` | `workcenter design`, or B in KiCad, then save. |
   | `not judged: ... <fab> publishes none` | Ask the fab, or keep the copper that far off. |

   Never state a smaller fastener, or `insulated` where metal bears, to
   pass.
5. A README that says a hole is isolated, or bonded, says what
   `mounting.json` says: the gate's line is the evidence for the sentence.
   Its entry in `claims.json` is `{"hole": ["H1", ...]}`, with each hole the
   sentence speaks of: "the screws" are all of them.
6. Look at what the gate measured: `workcenter render <project> --views
   isolation` writes `render/isolation/<layer>.png` for each copper layer
   and `render/isolation.png`. The dashed circle is the metal that bears
   on the board, the full one the distance copper keeps, and copper of
   another net inside it is red. `gates --report` writes the same numbers
   as a table under "Holes".

A generated board keeps the distance by itself: the generator adds a rule
area at each bare hole, plated hole on no net, cutout and edge where the
project's own KiCad rules would let copper nearer than the check allows.
A lower `d.rules` value does not take it away.

## Isolation

KiCad's DRC holds 1 clearance between any 2 nets. It does not know which
nets must stay apart: mains and logic, a panel's 0 V and the cabinet, a
battery pack and a connector a hand touches. A project says so under
`barriers` in `mounting.json`, and the DRC gate (`tools/isolation.py`)
measures it. 2 more checks need no declaration: copper at the board's
edge, and copper bare of solder mask under a metal shell.

1. Before the placement, take each barrier from the requirement: the 2
   groups, the voltage between them, the standard and its table. Read the
   distances from that document. Never take one from memory or from the
   board as drawn. A standard you cannot open is a question for the owner.
2. Write the barrier. In a design file: `d.isolation = {"barriers":
   {...}}`. On a board with no design file: in `mounting.json`, beside
   `holes`, with the Write tool:

   ```json
   {"holes": {"...": {}},
    "barriers": {
      "0 V to chassis": {
        "a": {"nets": ["GND", "/LOOP_*"]},
        "b": {"chassis": true, "edges": {"left": 3.0}, "shells": ["J2"]},
        "clearance": {"mm": 1.5, "source": "<document, table, page>"},
        "creepage": {"mm": 1.5, "source": "<document, table, page>"},
        "bridges": {"C9": {"why": "<reason>", "rating": "<rating>",
                           "source": "<datasheet, page>"}}}}}
   ```

   - `nets`: names or patterns; `*` is every net the other group does not
     take. Put every net in a group: one in neither is a stepping stone, and
     1 a part joins to a group is `not judged` until it is in one. A name the
     board has is that net alone: `GND` is not `/GND`.
   - `chassis`: every fastener of `holes`, every metal shell on no net of
     the other group, and the sides under `edges`, where a rail or the
     enclosure bears on the board that many mm in. `shells` are the
     connectors whose shell touches the enclosure. A chassis with none of
     these fails: nothing was measured.
   - Each `source` names a document of `rules/references/index.json` or of
     the project's `library/sources.csv`. `volts`, beside `mm`, are the
     voltages the distance is for: a README may then name them.
   - `creepage` takes `slot_mm`, the least width of a slot the document
     lets count. Without it a slot lengthens nothing.
   - `laminate`: the least distance through the board's own material, on an
     inner layer and between layers. Without it the clearance is asked.
   - `bridges`: each part that crosses on purpose. `pads` (mm and source)
     is the distance its own pads keep, when that is less.
3. Keep the strip bare on every layer: 1 zone for each group, and
   `d.keepout(<strip>, layers=<every copper layer>, pours=True)`.
4. Run `workcenter drc <project>`, or `workcenter inspect isolation
   <project>`. Each barrier has 1 line: the least distance on each layer
   beside the limit, and its bridges. Act on each failure:

   | Line | What to do |
   |---|---|
   | `isolation <barrier>: <layer>: A (...) is X mm from B (...), under Y mm ...` | Move that copper back. Read the inner layers too: a plane is drawn once and forgotten. |
   | `... <layer> to <layer> ... through the board` | 2 groups lie over each other. Pull 1 back. |
   | `... by way of the board's edge` or `the hole of ...` | The way round from 1 face to the other. Move the copper from the edge or the hole. |
   | `... by way of <net>, in neither group` | Copper between the groups. Take it out, or put its net in a group. |
   | `... <part> has pads on ..., and bridges does not name it` | Take the part off the barrier, or name it. A rating comes from its datasheet. |
   | `... ties <net> to the chassis through ...` | A bonded fastener or shell. Isolate it, or name it. |
   | `not judged: <net>: in neither group, and <part> joins it to group a` | After 1 resistor the line is still the line. Put the net in the group. |
   | `group <x> ... holds no copper and no metal` | Name the fasteners, the `edges` or the `shells` that are the chassis. |
   | `left out as a pin's way out from under its own metal shell` | No failure: the tracks the shell's own pins need. A track that runs on under the shell fails; take it to another layer. |
   | `edge <layer>: copper of <net> ...` | Draw the pour further in: `d.outline_polygon(<mm>)`. |
   | `shell <part>: ... bare of solder mask ...` | Close the mask there, or move the copper. |
   | `edge: pad ... stands ... not held to the fab's distance` | No failure: a pad whose type is an edge connector's. Read that it is 1. |
   | `not judged: ...` | Fill the zones, or do what the line says. |

   Never state a smaller distance, and never name a bridge, to pass.
5. A README's sentence that says isolated, floating, creepage, clearance,
   SELV, mains, reinforced and the like has an entry in `claims.json` whose
   evidence is `{"barrier": "<its name>"}`: the gate's line of the barrier.
   With no barrier to name, take the sentence out, or name the check that
   does show it (a fab's spacing is `{"gate": "drc"}` with the kind
   `status`).
6. A metal body the board does not show: a footprint with a pad `SH` is
   read as one. Name another in its facts (`shell`, the `ratings` skill) or
   under `bodies`: `{"J7": {"pads": ["2"], "source": "<drawing, page>"}}`.

A held barrier is copper measured against the distances the project
states. It is no safety approval: the choice of the standard, the working
voltage, the parts' ratings and the enclosure stay with an engineer and a
test laboratory.

## A project from before these checks

A board drawn before 2026-12-25 has no `mounting.json` and no
`claims.json`. What it is not said to be is never silent, and what is
known to be wrong is red at once:

| The project | `gates` | `gates --strict` |
|---|---|---|
| A mounting hole with no entry, and no copper near it; any other hole from 2.0 mm with none | 1 warning a footprint, by name | RED |
| A mounting hole with no entry, and copper under the least metal its screw can have | RED | RED |
| A README with a sentence that no check is named for | 1 warning, the missing file and the first 5 sentences | RED |
| A mounting hole with an entry it breaks; a barrier crossed; copper at the edge or bare under a shell | RED | RED |

The least metal: the largest screw of `rules/holes.json` that passes the
hole, under the smallest head, washer or standoff the table has for it. No
owner's answer is less, short of a hole nothing metal goes through, and
that answer is an entry too (`"fastener": "none"` with why, or
`insulated`). Why it is so: a missing file is not a fault of the copper, so
it does not turn an old board's plain run red, but a board is called done
on `--strict` alone. Copper under any screw that fits is a fault whoever
wrote the file.

To bring such a project up to date: `workcenter inspect holes <project>`
and "Mounting holes" above; then `workcenter claims <project> --init` and
the `verification` skill, "What the README says".

## The README's claims

`gates` holds each sentence of `README.md` that promises something, and
each number with a unit, to the check `claims.json` names (`workcenter
claims`). It prints each sentence beside its check, and each document it did
not read. The line `CLAIMS not held: N open` counts what is left: 1 warning,
and `RED (claims not held)` with `--strict`. The `verification` skill, "What
the README says", is the procedure.

## Checks

- A gate with status `skip` on ERC or DRC never counts as done. Report
  why it skipped.
- A run whose engine is absent prints SKIPPED and exits 2. It never
  counts as GREEN.
- A board is called done only on `--strict`, so warnings fail too. A
  plain run that prints `GREEN with N warnings` has N things left.
- The commit that fixes a violation names the violation type.
- No `build/` directory is committed.
