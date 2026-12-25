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

## The mechanical checks

The DRC gate also judges what nobody declares, with no engine: 7 checks read the board, the schematic and
`parts.csv`. Each prints 1 line for each fault. A board that holds adds nothing to the gate's line. What a
check cannot read it does not judge: that line is a warning, and a failure with `--strict`.

| Line starts | The check | It holds |
|---|---|---|
| `footprint-drawing:` | `tools/landpattern.py` | Each part's pads to its maker's package drawing. |
| `polarity` | `tools/polarity.py` | A mark of pin 1, the + or the cathode on each part that fits 2 ways round. |
| `part-clearance` | `tools/partclearance.py` | Bodies: over the edge, in each other, in a plug's way, too high. |
| `access` | `tools/access.py` | Each port, card slot, button and light where its user reaches it. |
| `edge-hole` | `tools/edgeparts.py` | Copper and parts near the edge, a V-cut, a tab or a hole. |
| `solderability` | `tools/solderability.py` | Thermal relief, 2 equal pads on a chip, mask webs, paste, vias in pads. |
| `assembly` | `tools/fiducials.py` | Fiducial marks, free edges and tooling holes, as the assembler asks. |

Each line names the part, the place, the distance, the limit with its document, and what to do. Do that in
the design file, then generate and route the board again. Never turn a KiCad check down to pass.

What the board cannot say goes into 1 file, `mechanical.json` beside the board. Each check reads its own
part of it, under its own id. Write only the part a line asks for:

```json
{
  "part-clearance": {
    "enclosure": {"above_mm": 8.0, "below_mm": 2.5, "source": "<the case's drawing, page>"},
    "heights": {"C12": {"mm": 7.7, "source": "<datasheet, page>"}},
    "overhang": {"SW1": {"mm": 0.6, "source": "<drawing, page: the lever passes the edge>"}},
    "mates": {"J4": {"length_mm": 6.3, "source": "<the plug's drawing, page>"}}
  },
  "connector-access": {
    "user_edges": {"right": "the case's port", "left": "the wire opening"},
    "user_side": {"front": "the lid has the button and the light"},
    "inside": {"J7": "the cell's lead, joined once at assembly"},
    "faces": {"J2": {"faces": "bottom", "document": "<drawing, page>"}}
  },
  "edge-hole-parts": {"not_a_screw_hole": {"TP4": "a wire is soldered in it"}},
  "solderability": {"filled_vias": {"source": "<the order's line: filled and capped>"}},
  "fiducials-tooling": {"assembler": "jlcpcb-standard"}
}
```

A design file writes it: `d.files["mechanical.json"] = json.dumps({...}, indent=2) + "\n"`. Take each number
and each side from the maker's drawing. A statement the board contradicts fails. 1 fact is stated 1 time:

- The side a plug comes from is `faces` under `connector-access`. `part-clearance` takes it from there.
- A body that its maker has hang over the edge is `overhang` under `part-clearance`. `edge-hole` then leaves
  that part's own pads alone.
- `footprint-drawing` asks for a part number in `parts.csv`, and for a drawing in `library/packages/` where Via
  holds none (the `ratings` skill, "A package drawing"). `polarity` asks for no statement.

| Line | Do |
|---|---|
| `footprint-drawing: <ref> ...: <part> does not fit the footprint` | Take the footprint drawn for that package, or order the part in this footprint's package. |
| `footprint-drawing: not judged: ...` | Write the part's row in `parts.csv` with its MPN, or its package drawing. |
| `polarity missing`, `hidden` | Take the KiCad library's footprint, or print the mark with `d.text("1", x, y)` beside the pad, clear of every part. |
| `polarity wrong pin` | Open the datasheet. Correct the symbol's pin numbers or the footprint. Never move the mark to pass. |
| `polarity zero` | Turn the project's own footprint in its library until pin 1 is upper left. |
| `part-clearance off-board`, `overhang`, `bodies`, `leads` | Move the part by the distance the line gives. |
| `part-clearance edge` | Put the connector's drawn `PCB Edge` line on the board's edge, its mouth outwards. |
| `part-clearance blocked`, `plugs` | Move the part out of the plug's way, or the 2 connectors apart. |
| `part-clearance height` | A lower part, the other face, or more space in the enclosure. |
| `access inward`, `blocked` | Turn the port to its edge. Move what stands before its mouth. |
| `access edge`, `side` | Move the part to an edge or a side the user has, or state that edge or side. |
| `access covered` | Move the button or the light out from under the shield, the lid or the heat sink. |
| `access buried` | Move the mouth to the edge, or state the maker's figure under `setback`. |
| `edge-hole copper-...` | Pull the copper back: raise the design's edge clearance, then route and fill again. |
| `edge-hole part-...`, `ceramic-...` | Move the part away from the V-cut, the tab or the screw hole. Lay a ceramic capacitor along a break line. |
| `solderability relief`, `tombstone` | Leave the zone's thermal relief on: `d.zone("GND", ...)` with no `connect="solid"`. |
| `solderability web` | A smaller mask margin, the maker's land pattern, or another fab. |
| `solderability paste` | The maker's stencil drawing for the exposed pad. |
| `solderability via` | Move the via off the pad, or order the vias filled and capped and state it. |
| `assembly ...` | The `fabrication` skill, "Steps for marks, rails and tooling holes". |
| `... not judged: ...`, `... stated: ...` | Write or correct the part of `mechanical.json` the line names. Never state a thing to pass. |

Notes that save a round:

- A cable's connector inside the product (a JST header) has no user. `access` asks nothing of it.
  `part-clearance` holds its plug's way by the plug's length, from the maker's drawing.
- A flat flex, a board-to-board joint and an M.2 socket are joined over the board. No plug's way is held.
- A board with a mounting hole is mounted in something. State `enclosure`, or `{"none": "<why>"}`.
- A V-cut is 1 straight line from side to side on a user layer, with the text `V-CUT` on that layer. Or
  `panel.json` with `"cuts": {"type": "vcuts"}`. A tab is a row of 3 or more holes with no plating.
- A part marked on the Fab layer alone passes `polarity`. Send `fab/assembly-top.pdf` with the order.
- The gate does not know an assembler's own turn of each part. Check the assembler's preview before you pay.
- 5 of the checks run alone, with no engine: `python3 tools/<module>.py <board.kicad_pcb>` for
  `landpattern`, `polarity`, `partclearance`, `access` and `solderability`.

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

## Checks

- A gate with status `skip` on ERC or DRC never counts as done. Report
  why it skipped.
- A run whose engine is absent prints SKIPPED and exits 2. It never
  counts as GREEN.
- A board is called done only on `--strict`, so warnings fail too. A
  plain run that prints `GREEN with N warnings` has N things left.
- The commit that fixes a violation names the violation type.
- No `build/` directory is committed.
