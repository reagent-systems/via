---
name: fabrication
description: Writes the files a fab and an assembler take - Gerbers, drill, placement file, assembly drawing, IPC-2581 and a panel - each read back against the board, and the plan of measurements for the built board, from the project's own sim bounds.
---

# Fabrication files and the plan of measurements

EXPORT writes what a fab and an assembler take, and reads each file back
against the board it came from. `workcenter measure` writes what to probe
on the built board, with which instrument, and the span each reading must
fall in. Ordering, assembling and measuring are the owner's acts: this
skill writes the files and the plan, and claims neither an order nor a
reading.

## What EXPORT writes

All into `<out>/fab/` (`<project>/build/fab/` by default).

| File | From | Read back for |
|---|---|---|
| `gerbers/*` but the drill files | `kicad-cli pcb export gerbers` | made, not read |
| `gerbers/<name>-PTH.drl`, `gerbers/<name>-NPTH.drl` | `kicad-cli pcb export drill --excellon-separate-th`: the plated holes in 1 file, the holes with no plating in the other | each hole of the board in the file of its plating, at its place and size (to 0.002 mm), a slot by its 2 ends; no hole the board has not. A blind via's own file is not read |
| `hole-drawing.pdf` | Via (`tools/holesheet.py`), on a board with a mounting hole or a hole with no plating | a row for each of those holes, `PLATED` or `NOT PLATED` as its drill file has it, and `BONDED to <net>` or `ISOLATED` as `mounting.json` has it |
| `placement.csv` | `kicad-cli pcb export pos --format csv --units mm --side both --exclude-dnp` | each placed part once, on the board's side, at the board's place and rotation (PosX = x, PosY = -y, Rot = rotation, to 0.001); no part the board keeps out; no 2 footprints with 1 reference |
| `assembly-top.pdf`, `assembly-bottom.pdf` | `kicad-cli pcb export pdf` of F.Fab or B.Fab (mirrored) with the outline, DNP parts hidden (`--hide-DNP-footprints-on-fab-layers`); a side with no part has no page | the designator of each part of that side drawn on its page; no designator of a part of the other side or of a DNP part. Read from the drawn text, not from KiCad's property popups, which name each footprint plotted whether its designator is drawn or not |
| `<name>.ipc2581.xml` | `kicad-cli pcb export ipc2581` | well-formed XML; each copper layer a CONDUCTOR layer; each net that has a pad; each placed part a Component on its side |
| `panel/<name>-panel.kicad_pcb`, `panel/gerbers/` | KiKit, when the project holds `panel.json` | the count of boards against the preset's rows x cols; an outline on Edge.Cuts with no open end; a panel at least rows x cols boards in size |

A part not fitted (DNP) is in no placement file and is hidden on the
assembly pages. A part kept out of the placement file alone
(`exclude_from_pos_files`: a hole, a fiducial) is drawn on its page as its
footprint draws it.

Not judged: the panel's exact size against the preset's gaps and rails,
and where on the page a designator is drawn.

## Steps for the fab files

1. Run `workcenter gates <project>` (or `workcenter export <project>` on a
   board that passed DRC). Read the `export` line:

   | The line says | Do |
   |---|---|
   | `PASS export N/N outputs, ... K files read back` | The files agree with the board. Go to step 3 if you want a panel. |
   | `FAIL export` with `- placement.csv: R2 is not in the file; the board places it on the bottom` | The file and the board disagree. The board is the design: regenerate it (`workcenter design`), never edit the file. A part that should not be placed gets `exclude_from_pos_files` in the design. |
   | `- <job>: kicad-cli exit N, wrote no <file>` | kicad-cli failed. Run the command of the table above by hand on the board and read its error. |
   | `- b.xml: net X is not named` or `copper layer ... is not a CONDUCTOR layer` | KiCad wrote IPC-2581 without a part of the board. Report it with the board; do not hand the file to a fab. |
   | `- placement.csv: R1 is at (x, y) rotated r; the board puts it at ...` | The file puts the part elsewhere than the board. Report it with the board; do not hand the file to an assembler. |
   | `- placement.csv: the board has 2 footprints called R1; each part needs its own` | The board's fault, not the file's. Give each part its own reference in the design and regenerate. |
   | `- assembly-top.pdf: R24 is not drawn; ..., and its footprint holds no ${REFERENCE} text on a Fab layer` | The footprint draws no designator on its Fab layer, so the assembler cannot find the part on the page. Add a `${REFERENCE}` text on F.Fab (B.Fab for a back part) to the footprint in the project's library, as KiCad's own footprints have, and regenerate. |
   | `- assembly-top.pdf: R2 is not drawn; the board places it on the top` | The footprint has the text and the page does not draw it. Look at the page; report it with the board. |
   | `- assembly-top.pdf: C9 is drawn; the board says not fitted (DNP)` or `R2 is drawn; the board places it on the bottom` | The page shows a part the assembler must not fit on that side. Report it with the board. |
   | `- <name>-PTH.drl: H1 at (x, y) is drilled plated; the board says it is not plated` (or the reverse) | The fab would plate a hole that must be bare, and its copper wall would join each plane it meets to the screw. Do not hand the files out. Report it with the board. |
   | `- drill: H1 at (x, y) is in no drill file`, `... is 3 mm; the board says 3.2 mm` or `... is no hole of the board` | The drill files are not this board's. Run `workcenter export` again; if the line stays, report it with the board. |
   | `- hole-drawing.pdf: ...` | The drawing and the drill files or `mounting.json` disagree. Report it: the drawing is Via's own. |

2. Hand the fab `fab/gerbers/` with `hole-drawing.pdf`, and the assembler `placement.csv`,
   `assembly-*.pdf` and `bom.csv`, or `<name>.ipc2581.xml` alone if they
   take IPC-2581.

3. For a panel, put `panel.json` in the project: a KiKit preset. Start from
   `tests/samples/fab/panel.json` (V-cuts, and kistack's starting values
   for the rest, with their source); read
   `third_party/kistack/skills/panelize/SKILL.md` before you change a
   section. EXPORT holds the panel's parts and copper to their distance
   from its V-cuts and mouse bites (the `edge-hole` lines). The sample
   cuts with V-cuts because tabs with mouse bites ask 3.18 mm of every
   part and track and 6.35 mm of a ceramic capacitor: on the starter
   board, 25 x 20 mm, kistack's tabs stand 2.48 mm from the header and
   5.35 mm from the capacitor. Run `workcenter export <project>` again:

   | The line says | Do |
   |---|---|
   | `..., panel 2 x 2 boards, 52 x 56 mm` | Made and read back. The fab takes `fab/panel/gerbers/`. |
   | `SKIP ... panel not judged: KiKit does not import under <python>` | KiKit is not installed in that Python. `install.sh` puts it in the venv (`requirements.txt`). Elsewhere, set `KIKIT_PYTHON` to a Python that imports `kikit`. Exit code 2: the run is not GREEN. |
   | `- panel...: R1 is on 3 boards; the preset asks for 2 x 2 = 4` | KiKit left a board out. Read its messages in the run's details (`--json`) and fix the preset. |
   | `- panel...: the outline is open at (x, y)` | The panel's Edge.Cuts has an end that meets nothing. Look at the panel in KiCad at that point; usually a tab or a cut the preset asks for. |
   | `panel not judged: a <type> layout has no count of boards to hold` | Only a `grid` layout is checked. Use a grid, or check the panel by eye and say so. |
   | `- panel...: no outline on Edge.Cuts (its box is 0 x 0 mm)` | KiKit wrote no frame or board edge. Read its messages and the preset's `framing` and `cuts`. |
   | `- panel...: the panel is W x H mm; 2 x 2 boards of w x h mm need at least ...` | The panel's outline is smaller than its boards. Look at the panel in KiCad; fix the preset. |

## Steps for marks, rails and tooling holes

A pick-and-place machine finds the board by its fiducial marks, and a conveyor grips 2 opposite edges.
The DRC gate holds the board to what its assembler publishes (`tools/fiducials.py`; its lines start
`assembly`), and EXPORT holds the panel. Do this before the route: a mark needs room.

1. Ask the owner who assembles the board. State it in `mechanical.json` beside the board, under
   `fiducials-tooling` (the `board-gates` skill, "The mechanical checks"):

   | Who | Write under `"fiducials-tooling"` |
   |---|---|
   | JLCPCB, Economic PCBA | `{"assembler": "jlcpcb-economic"}`: 1 side, no mark asked |
   | JLCPCB, Standard PCBA | `{"assembler": "jlcpcb-standard"}` |
   | JLCPCB or PCBWay, who add the rails and the marks on them | add `"rails": "assembler"`, and choose it on the order |
   | PCBWay | `{"assembler": "pcbway"}` |
   | Sierra Circuits | `{"assembler": "sierra-circuits"}` |
   | Another house | `{"assembler": "house.json"}`, its rules in the form of `rules/assembly/README.md` |
   | A person, with no machine | `{"assembler": "by hand", "why": "..."}` |

   Never write `by hand` to pass the gate. The template of `workcenter new` states it for its first board:
   change that line when a machine places the parts.

2. Without `"rails": "assembler"` or a panel, add the marks in the design file: symbol
   `Mechanical:Fiducial`, footprint `Fiducial:Fiducial_1mm_Mask2mm`, references FID1 and on. Put 3 on each
   side that has surface-mount parts, near 3 corners, their centres 5.5 mm or more from the edge. That
   holds all 4 services.

3. For a panel, set these in `panel.json` for a 5 mm rail:

   ```json
   "framing": { "type": "railstb", "width": "5mm", "space": "2mm" },
   "tooling": { "type": "4hole", "hoffset": "10mm", "voffset": "2.5mm", "size": "2mm" },
   "fiducials": { "type": "3fid", "hoffset": "3.85mm", "voffset": "3.85mm", "coppersize": "1mm", "opening": "2mm" }
   ```

   A mark's distance is measured from the panel's outermost sides, where the conveyor's clamp is. The
   fixture `pass-fiducials-panel` is this panel, made by KiKit and held by EXPORT.

4. Run `workcenter drc <project>`, then `workcenter export <project>`:

   | The line says | Do |
   |---|---|
   | `assembly not judged: ... nothing says who places them` | Step 1. |
   | `assembly not judged: ... stands in a pour that holds no copper yet` | Route again: `workcenter design <file> --route` fills the pours. |
   | `assembly stated: ...` | The statement, or the rules file it names, is wrong as the line says. |
   | `assembly marks: the back of the board holds ... under 3` | Step 2 for that side, or step 3 when the line comes from the panel. |
   | `assembly marks: ... stand in 2 of its 4 quarters` | Move a mark to a third corner. |
   | `assembly mark: FID3 at (x, y) ...` | That mark is wrong: under the mask, too small, too near the edge, or with a track, a pour, a via, a hole or legend in its circle. Do what the line's end says. A mark that fails is not counted. |
   | `assembly local: U1 ...` | Add 2 marks on opposite corners outside U1. |
   | `assembly sides: ...` | Move the parts named to 1 side, or state a service that places both. |
   | `assembly rails: the board has no 2 opposite edges ...` | Move the parts named, make a panel with a frame, or state `"rails": "assembler"` and choose it on the order. |
   | `assembly rails: ... adds rails on 2 opposite edges, and no 2 opposite edges are free` | Parts hang over edges on both axes. Move 1 inside, or design the panel's frame yourself. |
   | `assembly edge: ...` | Move the bodies named in, or add rails. |
   | `assembly size: ...` | Under the least: make a panel. Over the most: another service. |
   | `assembly tooling: ...` | Add a hole with no plating of 2 mm or more, or `tooling` in `panel.json`. |

5. A DRC line that ends `N vias in pads to order filled and capped` is a line of the order: the Gerbers do
   not say it. Name the vias to the fab, as the `source` under `solderability` in `mechanical.json` says.

Done when: `workcenter drc <project> --strict` prints no `assembly` line, and with a `panel.json` the export
line passes.

## Steps for the plan of measurements

1. Run `workcenter measure <project>`. It runs SIM fresh, then writes
   `<out>/measure/plan.md` and `plan.json`.
2. Read each line:

   | The line says | Do |
   |---|---|
   | `PLAN <deck> <measure>: <instrument> at <pad> to <pad>; span ...; predicted ...` | Planned. Nothing to do. |
   | `NOT PLANNED ... deck node X names no net of the board` | The deck's node has another name than the board's net, or the deck models a part alone. Rename the node in the deck to the net's name (`out` meets `/OUT`; `0` meets `GND`), or leave the bound unplanned and say why in the README. |
   | `NOT PLANNED ... it reads i(...), a current` | A current is measured in series. Add a sense resistor or a jumper to the design, or leave it unplanned. |
   | `NOT PLANNED ... the deck computes no measure called X` | The expect file holds a bound the deck never computes. Fix the name in the expect file or the deck. |
   | `NOT PLANNED ... the plan cannot read <expression>` | The plan reads 1 vector (`v(out)`, `-v(out)`), 1 difference (`v(a) - v(b)`, probed at a against b), 1 measure, or 1 of these times or plus constants. A product, a ratio of 2 measures, a function (`db()`, `abs()`) or 2 vectors otherwise is no reading of 1 probe. Add a `meas` of the vector it is worked from, with its own bound, or say how to measure it in the README. |
   | `NOT PLANNED ... it is a meas over the let vector X, and ...` | The `meas` reads a `let` vector the plan cannot read; the rest of the line says why. As above. |
   | `NOT PLANNED ... no instrument is named for ...` | The plan knows op, dc, tran and ac with voltages, levels, times and frequencies. Say how to measure it in the README. |

3. The last line counts what is planned. The run exits 0 only when every
   bound is planned.
4. Read the Conditions column of `plan.md`. A deck that measures after
   `alter` lines (a higher supply, another cable, another capacitor) names
   them there, in force when that bound was measured. Set the bench to
   them, or write in the README that the board cannot be set so (a
   capacitor's value at a corner) and the reading is taken as stated.

### Steps for the readings of a built board

1. Run `workcenter measured <project> --template` on the design the board was built from, before the
   next change to it. It writes `<project>/measurements.csv` and starts no engine: a row for each deck
   measure a probe can read, and a row for each test point no deck reads. A file that is there is kept,
   and the new template goes to `<out>/measure/measurements.csv`.
2. A person at the bench fills `serial`, `date` (yyyy-mm-dd), `ambient_c`, `condition` (the supply and
   load as set), `value` and `instrument` (make and model). An agent never fills these columns. Copy a
   row for a second board or condition. Leave `design` as written: it names the board file.
3. To record a current, or a value the template leaves out, add a row with the deck, the measure, the
   place in `node`, the design and the unit.
4. Run `workcenter measured <project>`. Read each line:

   | The line says | Do |
   |---|---|
   | `IN ENVELOPE` | The corners predicted it. Nothing to do. |
   | `MODEL OFF ... is X below the predicted ...` | The board holds its bound and the deck is wrong. Find the part, load or parasitic the deck lacks; fix the deck from a document, never by fitting it to the reading. The record keeps the first prediction (`first compared: model off`). |
   | `BOARD FAILS ... is X above the bound` | The board is outside its requirement. Check the bench against `condition` and `set`, read again as a new row, then change the design. Never widen the bound to the reading. |
   | `NO ENVELOPE` | The deck ran no corners. Add it to `sim/corners.json`. |
   | `NOT JUDGED` | The line says why: an ambient outside the corners' temperatures, or a bound held as written only. |
   | `NOT PREDICTED` | No deck reads that point. The reading is recorded. |
   | `OTHER DESIGN` | The board file changed since the reading. It proves nothing of this one. |
   | `NOT TAKEN ... line N: ...` | The row lacks what the line names. Whoever measured completes it. |
   | `CHANGED`, `REMOVED` | A reading on the record is not as it was in the file. Say why in the commit. |
   | `nothing was measured` | No file, or no value in it. Write no "measured" in the README. |

5. Commit `measurements.csv` and `measured.json` together. A README says "measured" only of a value
   that is in that record.

Exit codes: 0 when every judged reading is inside its envelope; 1 on a reading outside the envelope or
the bound, a row not taken or a red SIM; 2 when nothing was measured or judged.

## Done when

- `workcenter export` (or `gates`) prints PASS on the export line, with a
  panel line if the project holds `panel.json`.
- `workcenter measure` printed a PLAN line for each bound that the built
  board can be probed for, and each NOT PLANNED line is fixed or named in
  the README.
