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
| `edge-hole` | `tools/edgeparts.py` | Copper and parts near the edge, a V-cut or a tab, and a ceramic capacitor near a screw hole. |
| `solderability` | `tools/solderability.py` | Thermal relief, 2 equal pads on a chip, paste, vias in pads. |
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
- Copper too near a hole that joins no net is a `hole` line ("Mounting holes"), and too little solder mask
  between 2 pads is a `copper mask` line. `edge-hole` and `solderability` have no second line for either.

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
| DRC | `hole H1: ...` | "Mounting holes" below. |
| DRC | `isolation ...`, `edge ...`, `shell ...` | "Isolation" below. |
| SIM | bound failed | The circuit misses the spec. Change values in the schematic, then update the deck. |
| SIM | bound failed `at <corner>` | The circuit holds as written and fails at that temperature or tolerance. Change the circuit; the `simulate` skill, "Corners". |
| SIM | `no sim/corners.json` | Write the file: the temperature range and each part's tolerance, each with its source. |
| SIM | `frequency plan: ... no overlap answers it` | A source or its harmonic is on a resonance. Move one of them or damp it; the `simulate` skill, "The frequency plan". |
| SIM | `ngspice exit` | Read `build/sim/<deck>.log` at its first error line. |
| SIM | `not judged: the I2C lines ...` or `not judged: U1 (...) feeds the loads ...` | The board asks for a deck it has not got. Step 6. |
| SIM | `<deck>.cir:<n>: still says fill: ...` | A copied template: write the value line `n` names, then delete the line. |
| ERC | `firmware pins: ...` | The firmware's pin map and the schematic differ. "The firmware's pins". |
| DRC | `return path gap`, `return path via` | A fast net has no whole ground under it. The `highspeed` skill, "The DRC gate's return path lines". |
| DRC | `crystal ...` | A crystal is placed, loaded or guarded against its makers' documents. "A crystal". |
| DRC | `fail antenna ...`, `not judged antenna ...` | Something is in an antenna's keep-out, or its feed is wrong. "An antenna". |
| DRC | `copper ...` | Copper a fab cannot etch cleanly, or that does nothing. "Copper defects". |
| EXPORT | `bom: ...` | The parts list, the placement file and the board disagree. Do what the line's last words say; the `procurement` skill, "The parts list is held by EXPORT". |

## What the gates check that nobody declares

ERC, DRC and EXPORT each run checks that need no declaration: they find the microcontroller, the crystal,
the antenna, the fast nets and the copper themselves. A line they fail on is a fault read from the
project's files, and it fails a plain run. A line that starts `not judged` names what the check could not
read: 1 warning in a plain run, a failure with `--strict`. The answer to `not judged` is the fact the
line asks for, with its document, never a figure written to make the line go away. A board the check has
nothing to say about gets no text on its gate's line.

### The firmware's pins

ERC reads the firmware's pin map and the netlist, and holds each to the other.

1. Write 1 name for each net wired to a GPIO, in `firmware/pins.h`: the net's own name, with PIN before or
   after it. `#define PIN_LED 5` for net LED on GPIO5; `#define LED_Pin GPIO_PIN_5` with
   `#define LED_GPIO_Port GPIOA` for net LED on PA5.
2. Run `workcenter erc <project>` and act on the first line of `firmware pins:`.

| The line says | Do |
|---|---|
| `which carries net X; net Y is on PA5, pin 12` | Decide which is right by the pin plan in the README. Write that pin in the firmware, or move the net in the design file. |
| `2 signals on U1 pin 12` | Give 1 of the 2 names the pin that carries its net. |
| `has no PC6` | The package lacks that GPIO. Read the pin on the schematic. |
| `has no UART1 TX ... is on GPIO4, GPIO8` | Move the net to a pin the line names, in the design file and in the firmware. |
| `is an input only` | Move the net to a pin that can drive. |
| `is an output on net X too` | 2 outputs on 1 net: read the pin, or change over the 2 nets (TX to RX). |
| `the firmware names no signal there` | Add the name to the map. A net the firmware never touches goes under `unused` in `firmware-pins.json`, with the reason. |
| `no net on U1 is called PIN_X` | Check the pin first. Only when the 2 are 1 signal, state it under `nets`. |
| `on the symbol and ... on the TSSOP20 package` | The symbol is wrong. Take the maker's. |
| `not judged: what the firmware does with ...` | Write each pin's use under `use`. |
| `not judged: Via has no table` | Write the part's table from its datasheet, `rules/firmware/README.md`. |
| `not judged: ... is a microcontroller and its firmware ...` | Write the map. `no_firmware` is for a part that ships without firmware of this project's. |

Never state a net under `nets` to silence a line before the pin was read on the schematic. The check
cannot see a pin set through registers or the project's own functions until `use` states it, and it reads
no Arduino board numbers (D5, A0).

### A crystal

The DRC gate finds a crystal by its library, its symbol, its reference with a frequency, its facts, or
as the part between the 2 oscillator pins of 1 IC.

- `Y1.1 /XIN: 22.6 mm of wire to U1.20, limit 10 mm`: move the crystal beside its pins, then route again.
  In a design file place it first, before the decoupling, and draw the 2 wires with `d.track`.
- `no load capacitor to ground`: 1 capacitor from each terminal to ground, fitted, not DNP. If the IC holds
  the load inside, state `internal_load_farads` in `crystals.json`.
- `its load is A + B of stray = C, and it asks D`: change both capacitors to the value the line names.
- `signals run under it` or `across its wires`: route the named nets round it. `d.keepout` on the other
  layers over the crystal and its capacitors keeps the router out. A layer behind a ground pour is not held.
- `no ground pour lies under it` or `the ground pour under it has a gap`: `d.zone("GND", layers=("B.Cu",))`,
  and no track through it under the crystal.
- `its ground runs through C9.2`: a via to the ground plane at the capacitor's own ground pad.
- `a test point on the crystal's wire`: take it off.
- `no resistor in series`, `a via on`, `its pads stand`: the IC maker's own rule, named in the line.
- `its ESR is`, `times its loaded ESR`, `it needs a gm of`: take a crystal of lower ESR or load.
- `not judged ... no facts of kind crystal`: write the crystal's facts into `library/facts` (`hertz`,
  `ohms_esr`, `farads_load`, `farads_shunt` or `farads_shunt_max`, `watts_drive`, `terminals`) and its part
  number into the parts file.
- `not judged ... state ... in crystals.json`: the figure is in the IC's datasheet, or it is measured. The
  file's `where` is printed with it.

Not held: a guard ring, how far the 2 wires differ in length, a power track under the crystal.

### An antenna

The DRC gate finds a radio module by its value, its footprint's name, its part number or its pads, and a
chip antenna or a coaxial connector by its feed.

| Line | What to do |
|---|---|
| `fail antenna copper` | End that copper outside the 4 corners the line gives. For a pour, give `d.zone(...)` a `polygon` that stops there: `d.keepout(...)` does not stop a pour. |
| `fail antenna board` | Move the module until its antenna hangs over the board's edge, or cut the board away between the corners. |
| `fail antenna parts` | Move the part, the screw or the connector out of the corners. A battery and a metal housing are not on the board file: keep them out by the same distance yourself. |
| `fail antenna pin` | Put the pin on the net the line names. |
| `fail antenna matching` | Add the footprints of a pi network beside the antenna: 1 part in series (0 ohm until tuned), 1 to ground on each side of it. |
| `fail antenna impedance` | Change the track's width the way the line says, and run again. |
| `fail antenna connector` | Cut the plane of the next layer away under the connector's signal pad. |
| `not judged antenna` | Read the maker's keep-out drawing and state it in `antennas.json` with its document and page. |
| `not judged antenna impedance` | Ground is poured beside the feed: name the net in `fields.json` and run `workcenter fields`. |

### Copper defects

The DRC gate reads the board's copper and mask with KiCad's geometry. Each line names the net, the layer,
the place in mm, the limit with its document, and the step.

- `copper acute`: 2 tracks of a net with less than 90 degrees of bare board between them. Bring one in
  square, or turn the corner in 45 degree steps, in the points of `d.track`. A branch at 45 degrees off a
  straight track is one: leave the track square, then turn. A router's track: route again, or draw that net
  by hand; the router keeps it.
- `copper acute not judged`: a track enters a pad at a slant through its flat side. Bring it in square to
  the side, or through a corner of the pad.
- `copper stub`: a track ends on nothing, or runs on past its pad and folds back on itself. End it on a
  pad, a via or a track, or take it out.
- `copper via`: a via joins copper on 1 layer. Join it on a second, or take it out.
- `copper island`: copper that no pad is on, through every via. Give the pour a net, join it, or take it out.
- `copper island not judged`: a drawn shape on no net that touches nothing. Put a mark on the silkscreen.
- `copper empty`: a pour that fills nothing. Fill the board (`workcenter design`), move the pour or take it out.
- `copper sliver`: a track, a pour's `min_thickness`, a neck or a point under the fab's least track. Widen it.
- `copper mask`: 2 mask openings with a web under the fab's least. Move the pads apart, open the mask less,
  or let the openings run together (`solder_mask_min_width` in KiCad's board setup).
- `copper kicad`: KiCad's own check of one of these, a failure whatever its severity.
- `copper silenced`: a severity `ignore`, an exclusion or a rule turns one of KiCad's checks off. Take it out
  and mend the copper it hid.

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
- Each mounting hole: what `mounting.json`, beside the board, says goes
  through it. A mounting hole with no entry fails.

1. In a design file, place the hole with `d.mounting_hole()`
   (`board-design`, step 2). It writes the entry. Go to step 3.
2. A board with no design file: write `mounting.json` with the Write tool,
   1 entry for each hole's reference:

   ```json
   {"holes": {
     "H1": {"fastener": "M3", "front": "washer", "back": "standoff", "bond": "none"},
     "H2": {"fastener": "M3", "front": "pan head", "back": "insulated", "bond": "GND"},
     "H3": {"fastener": "none", "why": "a tooling hole: no part stays in it"}}}
   ```

   - `fastener`: M2, M2.5, M3, M4, M5, M6, #2, #4, #6, #8 or #10.
   - `front` (the F.Cu face) and `back`: the widest metal that touches the
     board there: `pan head`, `socket head`, `washer`, `standoff`, or
     `insulated` for none. Metal the table lacks (a nut, a bracket) is
     `{"diameter_mm": 9.0, "source": "<document, page>"}`.
   - `bond`: `none` for a fastener that touches no net, or the net it is
     tied to. Take it from the requirement, not from the board as drawn.
   - A cutout a fastener goes through is named by its place: `"@112.5,107.5"`.
3. Run `workcenter drc <project>`, or `workcenter inspect holes <project>`
   for the holes alone. Each hole has 1 line: its drill, its fastener,
   its bond, and on each layer the distance to copper beside the least.
4. Act on each failure:

   | Line | What to do |
   |---|---|
   | `... is a mounting hole and the project does not say ...` | Step 1 or 2. |
   | `<layer>: copper of <net> (...) is X mm from the wall, under Y mm (...)` | Keep that copper off: `d.mounting_hole()`, or `d.keepout(..., pours=True)` round a hole that is no mounting hole. The brackets say what Y is made of. |
   | `bond is "none" and its pad is on <net>` | Use the bare hole, or state the bond the requirement asks. |
   | `it is bonded to <net> and is not plated` | Use a plated hole with a pad on that net on both faces. |
   | `its own copper reaches X mm ...` | Take a smaller pad: copper past the metal is copper no one covers. |
   | `a M4 screw, 4 mm, does not pass ...` | Correct the hole or the fastener. |
   | `mounting.json ...` | Correct the entry the line names. |
   | `not judged: the pour ... is not filled` | `workcenter design`, or B in KiCad, then save. |
   | `not judged: ... <fab> publishes none` | Ask the fab, or keep the copper that far off. |

   Never state a smaller fastener, or `insulated` where metal bears, to
   pass.
5. A README that says a hole is isolated, or bonded, says what
   `mounting.json` says: the gate's line is the evidence for the sentence.

## What nobody declares

7 checks run on every board with nothing declared: 5 in ERC on the schematic's netlist, 2 in DRC on the
board. Each line starts with the check's id and ends with its step. A line `<id>: not judged: ...` names
1 fact no file of the project holds: a warning, and a failure with `--strict`. A check with nothing to say
adds nothing to the gate's line.

| Gate | Check | It fails | Rules |
|---|---|---|---|
| ERC | `floating-inputs` | A transistor's gate, or an input whose datasheet gives it no pull, with nothing to hold it while its driver is off, in reset, unplugged or not fitted | `rules/floating-inputs.json` |
| ERC | `power-up-state` | A reset, boot-mode, strapping or enable pin at the wrong level, or open, before any program runs | `rules/power-up.json`, `rules/README.md` |
| ERC | `swapped-signals` | TX on TX, SDA on SCL, MOSI on MISO, D+ on D-, P on N, a crystal off its oscillator's pins, an I2C line with no pull-up or with 2 | `rules/signals/README.md` |
| ERC | `bus-addresses` | 2 I2C parts at 1 address, a reserved address, 2 SPI parts on 1 select, 2 regulators or 2 outputs on 1 net | `rules/buses/addresses.json` |
| ERC | `logic-levels` | An output whose high or low the input it drives does not read, by the 2 datasheets; an open-drain line with no pull-up | `rules/logic/README.md` |
| DRC | `decoupling` | A supply pin with no capacitor to its part's ground, one under 10 nF, one 7.62 mm or more away along the copper, one shared by 2 parts, one with a long way to ground | `rules/decoupling.json` |
| DRC | `debug-access` | A programmable part with no whole way in at a connector or test pads, a load on a debug line, a supply net no probe reaches | `rules/debug-access.json` |

1 fault is 1 line of 1 check. `floating-inputs` leaves a reset, a strap or an enable to `power-up-state`,
and a line only open drains drive to `logic-levels`. A part marked DNP is not on the board. A part left
out of the BOM is taken the way that finds the fault: it holds no level and pulls nothing, and it still
answers at its address and still drives against another output.

For each line, by its start:

| Line | Do |
|---|---|
| `floating-inputs: ... nothing holds this gate` | Add the resistor the line names, from the gate's net to the transistor's source. |
| `floating-inputs: ... its datasheet gives it no pull` | Add a resistor to the rail that gives the pin its safe level. |
| `floating-inputs: ... is marked not fitted`, `is left out of the BOM` | The pull is drawn and not built. Fit it. |
| `floating-inputs: ... which U4 can turn off` | Pull the input to a rail that is on whenever the input's part is, or to ground. |
| `floating-inputs: ... not judged: nothing is known to hold it`, `left open` | Open the datasheet at the pin's row. For a pull, or a pin that may stay open, state it with its page. Where it asks for a level, add the resistor. |
| `floating-inputs: ... not judged: no reset state is read for U2` | Open U2's own datasheet, never another family's, at its pin table. State what the port pin does in reset: `up`, `down` or `floats`, with the page. |
| `power-up-state: ... holds it high ..., and it must be low` | Move that part to another pin, or turn the pull round. |
| `power-up-state: ... nothing holds it while the board powers up` | Add the resistor the line names. A microcontroller's pin holds the line before its program runs only by a pull its datasheet states. |
| `power-up-state: ... keeps the part off` | Tie the enable to the input supply. |
| `power-up-state: not judged: ... this part is not in rules/power-up.json`, `... no word of this pin` | State what the datasheet says the pin does open, with its page. Where it asks for a level, hold the pin with a resistor. |
| `swapped-signals: UART not crossed`, `SPI crossed`, `... on SCL` | Exchange the 2 nets at 1 of the parts. UART crosses: TX to RX. Every other bus goes like to like. |
| `swapped-signals: not judged: nothing names the function of ...` | Read the pin's function in the datasheet's pin table or the firmware. State it under `pins`, or move the net. |
| `swapped-signals: not judged: I2C pull-ups: ... leaves the board` | Fit the pull-up here, or state the board that has it under `pullups`. |
| `bus-addresses: bus address: U1 and U2 ... both answer at 0x20` | Wire 1 address pin to the level the line names, or put 1 part behind an I2C switch. |
| `bus-addresses: bus select: ... share the chip select` | Give each SPI part a select line of its own. |
| `bus-addresses: bus driver: ... is driven by 2 supplies` | Part the outputs, or name both under `joined` with the maker's page that allows it. |
| `bus-addresses: not judged: bus address: J2 ...` | State what is behind the connector under `parts`: its addresses, or `[]` for the controller. |
| `logic-levels: ... a high is ...; U2 reads a high from ...` | Fit a level shifter, a receiver with TTL inputs, or supply both from 1 rail. Never state another level. |
| `logic-levels: ... only pulls low, and no resistor joins ...` | Fit a pull-up to the supply of the part that reads the line. |
| `logic-levels: not judged: ... nothing states the logic levels` | Write the part's levels from its datasheet in `library/logic/<part>.json` (`rules/logic/README.md`). |
| `logic-levels: not judged: ... nothing states from what voltage it reads a high` | A lower supply drives a part on a higher one. Write the reader's levels; where its VIH is above the driver's high, fit a level shifter. |
| `decoupling: missing` | Add the capacitor the part's datasheet asks for from that rail to that ground, by the pin. |
| `decoupling: far: ... along the copper` | Turn the capacitor's rail pad to the pin, or draw the track. Else move the capacitor, or add 1 by the pin. |
| `decoupling: not judged: far: ... the part's own datasheet says` | The maker asks for no capacitor. State `none` with that page, or `within_mm` where the board is held to a distance all the same. |
| `decoupling: shared` | Add a capacitor of the part's own. On a ball grid array, as many as the line says. |
| `decoupling: value`, `return` | Fit the datasheet's value. Put a via, or the pour, at the capacitor's ground pad. |
| `debug-access: ... reaches no connector and no bare test pad` | Bring the signal to a connector or a `Connector:TestPoint`. `blocks.swd` draws the debug header. |
| `debug-access: ... is loaded by` | Take the capacitor or the other output off the debug line. |
| `debug-access: net +3V3 ... has no place a probe reaches` | Add a test pad on the net. |
| `debug-access: ... goes to U1 alone` | Bring the wires to pads, or name under `host` the firmware that hands the program on. |

A socket for a card or a module (a part of a `Connector` library) is held to a capacitor on each rail and
to no distance. A debug line takes no capacitor and no other part's output without a series resistor.

### pins.json

What neither the schematic nor the board says is stated 1 time, in `pins.json` beside the schematic: 1
part for each check, under the check's id (`tools/pinsfile.py`). A key no check reads, a pin or a net the
schematic lacks, and a statement the board contradicts are refused on 1 line. State only what a document
says, with the document. Never state a level, a function or a distance to pass.

```json
{
  "floating-inputs": {
    "pins": {"U3.2": {"held": "up", "part": "SN74LVC1G17", "source": "its datasheet", "page": 5}},
    "connectors": {"J2.4": {"held": "up", "by": "R4, 10k to 3.3 V", "source": "the main board's schematic"}}
  },
  "power-up-state": {
    "pins": {"U3.EN": {"open": "high", "document": "MP2307 datasheet, Rev. 1.9", "where": "page 3"},
             "U5.2": {"driven": "J2.4", "level": "high", "why": "the main board holds it: its R7"}}
  },
  "swapped-signals": {
    "pins": {"U1.GPIO16": {"as": "USB_D+", "software": true, "from": "firmware/usb.c, PIO USB"}},
    "pullups": {"I2C_SDA": {"board": "../motion", "net": "I2C_SDA"}},
    "speeds": {"I2C_SDA": "fast-plus"},
    "polarity": {"U2.RXN": "its datasheet, section 8.3, page 20: the receiver inverts"}
  },
  "bus-addresses": {
    "parts": {"J2": {"addresses": [], "source": "the controller's header: it answers at none"}},
    "joined": {"+3V3": {"parts": ["U1", "U2"], "source": "their datasheet, page 20"}}
  },
  "logic-levels": {
    "nets": {"VSYS": {"volts": [3.0, 4.2], "source": "the cell's datasheet, page 2"}},
    "pins": {"U1.14": {"role": "input", "source": "the firmware's pin plan"}},
    "pulls": {"INT_N": {"pin": "U1.7", "ohms": 80000, "source": "its datasheet, page 9"}}
  },
  "decoupling": {
    "pins": {"U5.1": {"within_mm": 3, "source": {"document": "its datasheet", "url": "https://...",
                                                  "where": "section 10.1, page 36", "read": "2026-12-25"}}}
  },
  "debug-access": {
    "pins": {"U7": {"document": "UM0470, page 10", "signals": {"SWIM": "14", "GND": "3"}}},
    "host": {"U3": {"part": "U1", "why": "firmware/update.c hands the program on"}},
    "not_programmable": {"U4": "a sensor with a fixed function: its datasheet, page 1"},
    "probe": ["SPI_CLK"]
  }
}
```

1 fact is stated 1 time. The pull a pin has inside its part serves `floating-inputs` and
`power-up-state`, stated under either: `held` up or down there, `open` high or low here. A pull-up inside
a part stated under `logic-levels` (`pulls`) serves `swapped-signals` and `floating-inputs` too, and a
pull-up stated under `swapped-signals` (`pullups`) holds the net for `floating-inputs`. A part with facts
takes a pin's pull there, as `"undriven": {"held": "down", "page": 37}` on the pin (the `ratings` skill).

`floating-inputs`: `held` is `up`, `down`, `biased`, `open`, `floats` or `driven`; `part` is the part's
Value, so an entry is refused after a swap. `connectors` counts only for a part fed through that
connector. `power-up-state`: `open` is the level the part gives the pin with nothing on it; `level` with
`why` is the level this project wants, and the net is still measured against it. `bus-addresses`: an
address is the 7-bit one, 0x6A and never 0xD4. `decoupling`: `none: true` for a pin whose datasheet asks
no capacitor; each entry is printed on every run. `debug-access`: a part of a known family cannot be
called `not_programmable`.

## What nobody declares

4 checks of a board's power run on every board with nothing declared: 3 in ERC on the schematic's netlist,
1 in DRC on the board. Each line starts with the check's id and ends with its step. A line `<id>: not judged: ...` names
1 fact no file of the project holds: a warning, and a failure with `--strict`. A board that holds adds
nothing to the gate's line.

| Gate | Check | It fails | Rules |
|---|---|---|---|
| ERC | `input-protection` | A way in for power with nothing against a reversed source, no fuse or limit, or no clamp where the source is over 5.5 V | `rules/power/README.md` |
| ERC | `power-sequence` | More than 10 uF on a USB port's VBUS; a source, a fuse or a load switch charged over its limit at switch-on; a part whose supplies come up in the wrong order; a pin held up while its part is off | `rules/power/README.md` |
| ERC | `battery-safety` | A cell with no hardware cut-off, no interrupter, a connector that takes it reversed, a charger over its limits, a path that charges it with no charger | `rules/battery/README.md` |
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
  "current-paths": {"currents": {"J3.1": {"amps": 2, "source": "the motor's datasheet, page 3"}}}
}
```

| Part | Keys |
|---|---|
| `input-protection` | `entries.<J>`: `from` (`board`, `cell`, `adapter`, `vehicle`, `cable`) and `why`; `volts`; `carries`, `limited` (`amps`, `document`, `where` with its page); `one_way`; `project` and `connector`, the board that feeds this one, which is judged too. `leaves.<J>`: power leaves there. `protects.<U>`: an IC that guards the way in, with `gives` and its document. |
| `power-sequence` | `sources.<net>`, `fuses.<F>`, `switches.<Q>`, `parts.<U>`, `signals.<net>`, each with `source`: `rules/power/README.md`. |
| `battery-safety` | `cells.<J>`, `protectors.<U>`, `chargers.<U>`, `outputs.<J>`, `not_cells.<J>`: `rules/battery/README.md`. |
| `current-paths` | `currents.<U3.1>` and `contacts.<J>` (`amps`, `source`), `sources.<J>`: what feeds it. |

1 fact is stated 1 time. A connector under `entries` with `from` other than `cell` is no cell to
battery-safety. A cell under `cells` is left by input-protection to battery-safety for a reversed cell and
its interrupter. Both are sources to current-paths, and an entry's `carries` is its contact's rating there. A connector
with no `carries` is held by both checks to its footprint's row of `rules/copper/current-paths.json`, where it has one.
Stating a connector as fed by a board and as a cell fails.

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
