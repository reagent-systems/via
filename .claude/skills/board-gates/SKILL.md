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
| SIM | bound failed | The circuit misses the spec. Change values in the schematic, then update the deck. |
| SIM | bound failed `at <corner>` | The circuit holds as written and fails at that temperature or tolerance. Change the circuit; the `simulate` skill, "Corners". |
| SIM | `no sim/corners.json` | Write the file: the temperature range and each part's tolerance, each with its source. |
| SIM | `frequency plan: ... no overlap answers it` | A source or its harmonic is on a resonance. Move one of them or damp it; the `simulate` skill, "The frequency plan". |
| SIM | `ngspice exit` | Read `build/sim/<deck>.log` at its first error line. |
| SIM | `not judged: the I2C lines ...` or `not judged: U1 (...) feeds the loads ...` | The board asks for a deck it has not got. Step 6. |
| SIM | `<deck>.cir:<n>: still says fill: ...` | A copied template: write the value line `n` names, then delete the line. |

## What nobody declares

6 checks run on every board with nothing declared: 3 in ERC on the schematic's netlist, 3 in DRC on the
board. Each line starts with the check's id and ends with its step. A line `<id>: not judged: ...` names
1 fact no file of the project holds: a warning, and a failure with `--strict`. A board that holds adds
nothing to the gate's line.

| Gate | Check | It fails | Rules |
|---|---|---|---|
| ERC | `input-protection` | A way in for power with nothing against a reversed source, no fuse or limit, or no clamp where the source is over 5.5 V | `rules/power/README.md` |
| ERC | `power-sequence` | More than 10 uF on a USB port's VBUS; a source, a fuse or a load switch charged over its limit at switch-on; a part whose supplies come up in the wrong order; a pin held up while its part is off | `rules/power/README.md` |
| ERC | `battery-safety` | A cell with no hardware cut-off, no interrupter, a connector that takes it reversed, a charger over its limits, a path that charges it with no charger | `rules/battery/README.md` |
| DRC | `ground-structure` | 2 grounds no part joins or that meet at 2 parts, a track across the split, an orphan pour, a ground pad of a part with a power pin that returns through the pad of another such part (a capacitor's pad on the way is no fault), a plane piece behind a neck | `rules/ground-structure.json` |
| DRC | `regulator-layout` | A switching regulator's input capacitor or diode away from its pin or behind a via, its feedback under the inductor or taken at the inductor, its switch node's copper past its pads | `rules/regulators/README.md` |
| DRC | `current-paths` | A track, a via, a pour's neck or a connector's contact on a supply's path or its return that carries less than the loads beyond it | `rules/copper/README.md` |

For each line, by its start:

| Line | Do |
|---|---|
| `input-protection: <pin>: reverse connection` | Put a diode in series, its anode at the connector, or a P-channel transistor, its drain at the connector and its gate on ground. `blocks.guard` draws the fuse, the transistor and the clamp in 1 call. |
| `input-protection: <pin>: over-current` | Put a fuse behind the connector, rated under what the connector and its track carry. |
| `input-protection: <pin>: surge` | Put a TVS from the supply to ground, its cathode on the supply. On a USB port put 1.0 uF or more on VBUS. |
| `input-protection: not judged: ... nothing says what stands behind it` | State what feeds the connector under `entries`: the line writes the entry. |
| `power-sequence: usb` | Fit 10 uF at the most from VBUS to ground, counting what stands behind a diode, a fuse or a ferrite. Put the rest behind a load switch that limits its current. |
| `power-sequence: source`, `fuse` | Fit less capacitance, or a part that limits the charge. Never raise a stated number to pass. |
| `power-sequence: switch` | Slow the load switch: its CT capacitor, or the RC at its gate. |
| `power-sequence: order` | Tie the second supply's enable to the first supply, or to the power-good pin of its source. |
| `power-sequence: backfeed` | Put the driver or the pull-up on the supply of the part it drives. |
| `battery-safety: ...` | Do what stands after `Fix:`. A cell gets its protector (`blocks.protect`), and a pack with its own protection board gets its cut-offs stated under `cells`, `protected`, from the pack's datasheet. Never write `protected` for a bare cell. |
| `ground-structure: grounds A and B: no part joins them` | Place 1 net tie (`Device:NetTie_2`) or 1 fitted 0 ohm part; or state them under `apart` with why. |
| `ground-structure: ... they meet at N parts` | Take out all but 1. |
| `ground-structure: split ...: NET crosses it` | Route the track between the joint's pads. |
| `ground-structure: ... reaches the GND pour only through` | `d.via("GND", x, y)` beside that pad, with a track to it. |
| `regulator-layout: close`, `capacitor`, `diode`, `divider`, `output` | Move or add the part the line names. |
| `regulator-layout: loop`, `ground` | Draw or pour the net on the face the line names, between the 2 pads. |
| `regulator-layout: under`, `switch-node`, `sense` | Draw the feedback net by hand, away from what the line names. |
| `regulator-layout: area` | Cut the switch node's pour back to its pads. |
| `current-paths: current path NET from A to B: 2 A through 1 track ...` | Widen that copper to the width the line gives: `d.net_class("power", nets=[...], width=...)` or `d.zone(NET, ...)`. For a via, put the count the line gives. Route again. |
| `current-paths: return path GND ...` | The same for the ground: a pour on 1 layer, with vias at the pads. |
| `current-paths: connector J2 ...` | Give the net the count of contacts the line gives, or take another connector. |
| `current-paths: not judged: ... no file states the current of U3.1` | Read the part's supply current off its datasheet. Write it in the part's facts, or under `currents` as the line shows. |

### power.json

What neither the schematic nor the board says is stated 1 time, in `power.json` beside the board: 1 part
for each check, under the check's id (`tools/powerfile.py`). A key no check reads, a part or net the board
lacks, and a statement the board contradicts are refused on 1 line. State only what a document says, with
the document.

```json
{
  "input-protection": {
    "entries": {"J1": {"from": "adapter", "why": "the 12 V adapter in the box", "volts": [10.8, 13.2],
                       "carries": {"amps": 8, "document": "the terminal's datasheet", "where": "page 2"}}},
    "leaves": {"J4": "the fan"}
  },
  "power-sequence": {
    "sources": {"+12V": {"farads_max": 1e-3, "source": "the adapter's datasheet, page 2"}},
    "parts": {"U3": {"first_then": [["AVDD", "IOVDD"]], "source": "its datasheet, page 14"}}
  },
  "battery-safety": {
    "cells": {"J2": {"volts": [2.5, 4.3], "charge_volts": 4.25, "charge_amps": 0.5, "thermistor": "asked",
                     "source": {"document": "the cell's datasheet", "url": "https://...",
                                "read": "2026-12-24", "second_reader": "no"}}}
  },
  "ground-structure": {"apart": [{"nets": ["GND", "GND_ISO"], "why": "the isolated side"}]},
  "regulator-layout": {"not_regulators": {"L5": "a matching inductor at the antenna"}},
  "current-paths": {"currents": {"J3.1": {"amps": 2, "source": "the motor's datasheet, page 3"}}}
}
```

| Part | Keys |
|---|---|
| `input-protection` | `entries.<J>`: `from` (`board`, `cell`, `adapter`, `vehicle`, `cable`) and `why`; `volts`; `carries`, `limited` (`amps`, `document`, `where` with its page); `one_way`; `project` and `connector`, the board that feeds this one, which is judged too. `leaves.<J>`: power leaves there. `protects.<U>`: an IC that guards the way in, with `gives` and its document. |
| `power-sequence` | `sources.<net>`, `fuses.<F>`, `switches.<Q>`, `parts.<U>`, `signals.<net>`, each with `source`: `rules/power/README.md`. |
| `battery-safety` | `cells.<J>`, `protectors.<U>`, `chargers.<U>`, `outputs.<J>`, `not_cells.<J>`: `rules/battery/README.md`. |
| `ground-structure` | `apart` and `joints` (lists of `nets`, `why`; `joints` with `at`), `crosses` and `not_ground` (net: why). |
| `regulator-layout` | `parts.<U>` (`switch`, `input`, `output`, `ground`, `feedback`, `source`), `not_regulators.<L>`: why. |
| `current-paths` | `currents.<U3.1>` and `contacts.<J>` (`amps`, `source`), `sources.<J>`: what feeds it. |

1 fact is stated 1 time. A connector under `entries` with `from` other than `cell` is no cell to
battery-safety. A cell under `cells` is left by input-protection to battery-safety for a reversed cell and
its interrupter. Both are sources to current-paths, and an entry's `carries` is its contact's rating there. A connector
with no `carries` is held by both checks to its footprint's row of `rules/copper/current-paths.json`, where it has one.
Stating a connector as fed by a board and as a cell fails.

## Checks

- A gate with status `skip` on ERC or DRC never counts as done. Report
  why it skipped.
- A run whose engine is absent prints SKIPPED and exits 2. It never
  counts as GREEN.
- A board is called done only on `--strict`, so warnings fail too. A
  plain run that prints `GREEN with N warnings` has N things left.
- The commit that fixes a violation names the violation type.
- No `build/` directory is committed.
