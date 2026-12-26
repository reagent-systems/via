# Fabrication house rule sets

Each file is one fab's published limits as KiCad design rules (`.kicad_dru`, KiCad's own format), with
the page and the words each rule comes from. A project uses one in two ways:

- **For good:** set `fab = "<name>"` in the design file (`kicadgen.Design.fab`). The board's own
  minimums (`board_rules()`) rise to the fab's board-wide limits where they were looser, so the via
  check before routing (M46) refuses a via the fab would. `workcenter design` copies the file's layer
  and condition rules into the project as `<name>.kicad_dru`, which KiCad's DRC, and so
  `workcenter gates`, reads with the project.
- **Once:** `workcenter drc --fab <name> <project>` or `workcenter gates --fab <name> <project>` does the
  same on a copy for that run: the copy's minimums raised, the layer and condition rules after the
  project's own. Nothing in the project changes.

A fab's limits only add floors. In KiCad's DRC a custom rule overrides the board's own constraints and
every net class's, so a board-wide rule here (no layer, no condition) would put a 0.2 mm net class
clearance down to the fab's 4 mil, and a stricter board minimum (a 0.25 mm hole) down to the fab's. Via
therefore never copies a board-wide rule into a project: it carries it as the board's own
minimum, and raises each rule it keeps to the board's own setting where that is stricter
(`kicadgen.fab_project_rules`; M62).

`<name>` is a file name here without `.kicad_dru`, or a path to any `.kicad_dru`.

`ratings/` is another kind of rule set: derating standards as packs for `workcenter ratings`
(`ratings/README.md`). `board/` holds board rule packs from standards: the gap for a net's voltage and
the width and vias for its current, which `workcenter drc` judges when a project names one
(`board/README.md`). `assembly/` holds what 3 assemblers publish about fiducial marks, edge rails and
tooling holes, which `workcenter drc` holds a board to and `export` a panel (`assembly/README.md`).

6 files at this level hold what the other mechanical checks of the DRC gate read, each number with its
document and its place: `footprint-drawing.json` (package drawings and the joint limits of
ECSS-Q-ST-70-61C), `polarity-marks.json`, `part-clearance.json` (a routed edge's tolerance and the plugs
whose size a document gives), `edge-hole-parts.json`, `solderability.json`, and `access.json`, which holds
the words a connector, a button and a light are read by and no limit. What a project states for these
checks is in its `mechanical.json` (`tools/mechfile.py`).

`holes.json` holds what a fab publishes of a hole and KiCad's rules do not hold: how near its wall copper may
come on each layer, how far off its place the drill may be, and the metal that bears on a board at a
mounting hole. `tools/holes.py` judges every board by it in the DRC gate. PCBWay publishes a distance for
inner layers alone, OSH Park's 2-layer page none, and Sierra no drill position: copper under the least any
fab publishes is `not judged` on their boards, not a failure. Not checked: a slot's own looser tolerance
(JLCPCB's ±0.2 mm for a routed slot is on its size, not its place).

`holes.json` holds what a fab publishes of a hole and KiCad's rules do not hold: how near its wall copper may
come on each layer, how far off its place the drill may be, and the metal that bears on a board at a
mounting hole. `tools/holes.py` judges every board by it in the DRC gate. PCBWay publishes a distance for
inner layers alone, OSH Park's 2-layer page none, and Sierra no drill position: copper under the least any
fab publishes is `not judged` on their boards, not a failure. Not checked: a slot's own looser tolerance
(JLCPCB's ±0.2 mm for a routed slot is on its size, not its place).

`claims.json` is a list of words, not of limits: what `workcenter claims` reads as a promise in a README,
each word with its reason and an example a test holds, the evidence each kind of claim takes, and the units
that make a number a claim. A promise that gets past it is a fault of this file: add the word.

Each fab's page was fetched under Via's own client name, `ee-workcenter/1.0`; each file
names the page's SHA256 as fetched.

| File | Fab and service | Read | Second reader |
|---|---|---|---|
| `sierra-circuits-web.kicad_dru` | Sierra Circuits (Protoexpress), Web PCB: the online order, "Standard PCBs", IPC-6012 Class 2 | 2026-10-29 | no |
| `jlcpcb-2layer.kicad_dru` | JLCPCB, 2-layer FR-4, 1 oz copper | 2026-11-17 | 2026-11-17 |
| `pcbway-standard.kicad_dru` | PCBWay, standard rigid PCB | 2026-11-17 | 2026-11-17 |
| `oshpark-2layer.kicad_dru` | OSH Park, 2 layer prototype service | 2026-11-17 | 2026-11-17 |

A second reader fetches the page again under Via's own client name, compares every number
of the file with it, and writes `# second_reader: <date>, every number compared; the page fetched again
had SHA256 <hash>` under the file's header. A file with a number not compared gets no such line.

## JLCPCB, 2-layer

From https://jlcpcb.com/capabilities/pcb-capabilities. Checked: track and spacing 0.10 mm (1 oz), via
hole 0.15 mm, via ring 0.05 mm ((0.25 - 0.15) / 2 from their 0.15 / 0.25 mm via), plated pad ring
0.18 mm (their absolute minimum; 0.25 mm recommended), hole to hole 0.2 mm (vias) and 0.45 mm (pad
holes), copper to a routed edge 0.2 mm, legend text 0.15 mm stroke and 1.0 mm high.

Not checked: the width of legend lines and arcs, pad to silkscreen 0.15 mm, the 2 oz and multilayer
limits (another file each), and the extra cost of holes under 0.2 mm.

## PCBWay, standard

From https://www.pcbway.com/capabilities.html. Checked: trace and spacing 0.1 mm, drill 0.15 mm (under
0.2 mm costs extra), annular ring 0.15 mm, legend characters 0.15 mm wide and 0.8 mm high.

Not checked: copper to the board's edge and hole to hole, whose rows in the page's second table stand
in columns the text does not name; the width of legend lines.

## OSH Park, 2 layer

From https://docs.oshpark.com/services/two-layer/. Checked: trace width and spacing 6 mil (0.1524 mm),
drill 10 mil (0.254 mm), annular ring 5 mil (0.127 mm), copper 15 mil (0.381 mm) from the edge, legend
text stroke 3 mil (0.0762 mm), their limit for text; 5 mil is their recommendation.

Not checked: the 5 mil they recommend between holes, the 4 mil soldermask web, the width of legend
lines.

## Sierra Circuits, Web PCB

Checked: trace width and air gap 4 mil (0.1016 mm), finished hole 6 mil (0.1524 mm), annular ring 6 mil
(0.1524 mm), inner-layer drill to copper 13 mil (0.3302 mm) for plated and non-plated holes, legend
text stroke 5 mil (0.127 mm).

Sierra publishes these too, and KiCad's rule language cannot check them here: the legend's 5 mil applies
to silkscreen lines and arcs as well (KiCad's own footprints draw silkscreen at 0.12 mm, under it); a
3 to 4 mil solder mask dam for green (5 mil for black and blue); at most 100 holes a square inch; a 20 mil
inside radius and 40 mil width for notches, cutouts and slots; 0.8 mm boards held to ±10 %.

Not found on Sierra's pages, so not checked by this file and left to the board's own rules: copper to a
routed edge, copper to a non-plated hole on the outer layers, hole to hole, silkscreen text height and
clearance to pads, solder mask expansion. Their rigid-PCB "Standard" tier is looser (4 mil hole, 4 mil
ring) and is a different order; the pages also disagree in places (a "2 mil trace/space" card, a 5 mil
"preferred" ring). Ask Sierra before relying on anything looser than this file.

## The power-up check, by part

`power-up.json` here: what each reset, boot-mode, strapping and enable pin needs while a board powers up. The ERC gate reads it
(`tools/powerup.py`). A family names its parts by `match`, a pattern searched in the symbol, the value and
the part number. Each pin holds:

- `role`: `strap` (sampled at reset), `reset` or `enable`; `want` or `active`, the level at which the part runs.
- `open`: the level the part gives the pin with nothing on it, `forbidden` where the document says the pin
  may not float, `unsaid` where it says nothing.
- `pull_ohms`, `high` and `low` (shares of the supply), `high_v` and `low_v` (volts): only where the document
  prints them.
- `says` and `where`: the reason, and the table and page. `advised` names a resistor or a capacitor the
  document advises, `no_capacitor` and `capacitor_max` what it warns of.

To add a part: read its datasheet's pin table, strapping table and electrical table, add the document to
`references/index.json`, and write the family. Where a document gives no number, write none.

A project says of its own pins what no rule here holds, in `pins.json` beside its schematic, under
"power-up-state" (`tools/pinsfile.py`):

```json
{"power-up-state": {"pins": {
  "U3.EN": {"open": "high", "document": "MP2307 datasheet, Rev. 1.9", "where": "page 3"},
  "U1.GPIO0": {"level": "low", "why": "a test board that always starts the download mode"},
  "U5.2": {"driven": "J2.4", "level": "high", "why": "the main board holds it, its R7"}
}}}
```

A key is the reference and the pin's number or name. `open` is the level the part gives the pin with nothing
on it, from its datasheet. `level` is the level the project wants, and the board is still measured against it.
`driven` names the pin on the same net that holds it. An entry that fits no pin, or that the rule of a known
part contradicts, fails the gate. A pull the same file states for the pin under "floating-inputs" (`held`: up
or down, with its page) is read as the pin's `open` level, and an `open` here serves that check.
