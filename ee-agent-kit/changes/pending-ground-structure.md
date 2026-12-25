# Pending documents of check `ground-structure`

For the integrator. Each part goes into the file its heading names; then this file is deleted. The ordinary
change file is `2026-12-24-ground-structure.md`.

## Hooks, for the merge

- `tools/workcenter`, `gate_drc`: 5 lines after the legend's, marked `ground-structure`, and 3 in its
  result. The gate's line names the check only when it has something to say, so no test's text changed.
- `tools/kicadgen.py`, the footprint writer: 4 lines, marked `ground-structure`: `net_tie_pad_groups` is kept.
- `rules/references/index.json`: 1 entry, `ti-slyt512`.
- Each check that reads the board parses the .kicad_pcb again. On `examples/threadripper-matx/v0.3` (45 MB)
  1 read and this check together took 12.7 s of processor time. 1 parsed tree shared by the checks of a DRC
  run would save the read for each.

## WORKCENTER.md: the DRC gate

The DRC gate reads the board's grounds (`ground-structure`). A project of 1 ground states nothing. A project
of 2 or more joins them at 1 part, or states in `grounds.json` why not.

## docs/CONFIGURATION.md: `grounds.json` (in the project, optional)

What the board file cannot say of the grounds. Each `why` is asked. A net is written with or without its
sheet path. A statement that names a part or net the board lacks, or that the board contradicts, fails.

| Key | Type | Default | Use |
|---|---|---|---|
| `apart` | list of `{"nets": [a, b], "why"}` | none | 2 grounds no part joins, on purpose (an isolated side). |
| `joints` | list of `{"nets": [a, b], "at": [references], "why"}` | none | Every part 2 grounds meet at, where they are more than 1. |
| `crosses` | object, net: why | none | A net whose track crosses a split away from the joint. |
| `not_ground` | object, net: why | none | A net that holds a pin named GND or VSS and is no ground. |

## docs/CONFIGURATION.md: `rules/ground-structure.json` (for the DRC gate)

| Key | Type | Default | Use |
|---|---|---|---|
| `ground_words` | list | GND, VSS, 0V, EARTH, CHASSIS | A net or pin whose name holds one is a ground. |
| `documents` | object | SLYT512, SZZA009 | Each with its URL and SHA256. |
| `rules` | object, rule: `in`, `where` | SLYT512, SZZA009 | The document and page each failure names. |
| `rules.neck_ratio.most` | ratio | 3 | Length to width of a neck, on a board of `copper_layers` (2). SZZA009 section 2.1.1, page 4. |
| `rules.neck_ratio.looked_at_mm` | list of mm | 0.5, 1.0 | The widths a neck is looked for under. Via's choice, and no limit. |

## The `board-gates` skill, "Common violations"

| Line | Do |
|---|---|
| `grounds A and B: no part joins them` | Place 1 net tie (`Device:NetTie_2`, footprint `NetTie:NetTie-2_SMD_Pad0.5mm`) or 1 fitted 0 ohm part. If the 2 were meant as 1 net, name them the same. If they are isolated, state it under `apart`. |
| `they meet at N parts` | Take out all but 1. A second one makes a loop. |
| `split A and B ...: NET crosses it` | Route the track between the joint's pads, or pour 1 ground under it. |
| `reaches the GND pour only through` | `d.via("GND", x, y)` beside that pad, with a track to it. |
| `hangs on the rest of GND by the via` | A second via in that piece. |
| `hangs on the rest by a neck` | Move the track on the plane's layer to another layer, or the vias of the row apart. |
| `an orphan island` | A via in it, or remove the island. |

## tools/guide.py: the row for `workcenter next`, beside the legend's

`(r"^drc: grounds? |^drc: split ", "Do what the line's last words say: 1 joint between 2 grounds, a via of its own at the pad it names, the track past the joint.", f'{GATES}, "Common violations"')`

## STATUS.md

Ground structure (the DRC gate's `ground` lines): `tools/groundstructure.py`, `rules/ground-structure.json`,
`tests/test_groundstructure.py` (39 tests, 6 of them with KiCad), 10 fixtures of `tests/boards/ground_board.py`.

Not held:
- A slot or a row of vias in 1 ground plane under a signal. `workcenter highspeed` holds it for the nets of
  `interfaces.json`; other nets belong to the check of return paths.
- A neck wider than the net's class width, on a board of more than 2 copper layers. Where the class width is
  no more than the pour's least thickness, no neck fails.
- Passive parts that share a ground via among themselves (SZZA009 asks a ground of its own for each active
  component).

## MISTAKES.md: 2 entries (give them the next numbers)

### 2026-12-24 — Every net tie a design file placed was a short to KiCad

What happened: `kicadgen` wrote a NetTie footprint without its `(net_tie_pad_groups ...)`. KiCad's DRC gave
`shorting_items` and `clearance` errors on the tie's own copper. No design had placed one, so nothing said so.
Cost: none found; 1 round of the ground fixtures.
Root cause: the footprint writer copies the parts of a library footprint it knows, and drops the rest without
a word. Now it keeps the groups, and a test regenerates a board with a tie.
Process: P19 (new step: "A library footprint's top-level parts that the generator does not write are listed
against KiCad's own file when a new kind of footprint is first used; run DRC on a board that holds 1.")

### 2026-12-24 — The ground check went in by replace scripts and heredocs

What happened: `tools/groundstructure.py`, `tests/test_groundstructure.py`, the fixtures' design files, and
the edits of `tools/workcenter`, `tools/kicadgen.py`, the index and the CSV files were written through
`cat <<` and `python3 - <<` in a session where the hook does not load: the slip of M370, M373 and M375.
Later scripts asserted their anchors; the first ones did not.
Cost: none found.
Root cause: PROCESSES.md P9 was read after the code was written, not before the first edit.
Process: P9

## PROCESSES.md, P4 (before every route): the step to add

A board with 2 grounds has 1 joint, placed before the route, and every track that crosses the split is drawn
between its pads. Each IC's and connector's ground pad has a via of its own where the pour is on another
layer. The DRC gate's `ground` lines name each that does not.
