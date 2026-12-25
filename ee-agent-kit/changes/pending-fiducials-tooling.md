# Pending documents: fiducials-tooling

For the integrator. Fold each part into its document, then delete this file: `tools/ci/changes.py check`
refuses its name (it is no `<yyyy-mm-dd>-<slug>.md`), so `make kit` is red while it stands.

## Skill: `fabrication` (`.claude/skills/fabrication/SKILL.md` and its copy in `ee-agent-kit/skills/`, if it has one)

Add this section before "## Steps for the plan of measurements", then point the hint marked
`fiducials-tooling` in `tools/guide.py` at `"Steps for marks, rails and tooling holes"` (today it names
"Steps for the fab files", the nearest section that exists). Add "fiducial marks, edge rails and tooling
holes held to the assembler's own page" to the skill's description.

---

## Steps for marks, rails and tooling holes

A pick-and-place machine finds the board by its fiducial marks, and a conveyor grips 2 opposite edges.
Do this before the route: a mark needs room.

1. Ask the owner who assembles the board. Write `assembly.json` beside the board:

   | Who | Write |
   |---|---|
   | JLCPCB, Economic PCBA | `{"assembler": "jlcpcb-economic"}`: 1 side, no mark asked |
   | JLCPCB, Standard PCBA | `{"assembler": "jlcpcb-standard"}` |
   | JLCPCB or PCBWay, who add the rails and the marks on them | add `"rails": "assembler"`, and choose it on the order |
   | PCBWay | `{"assembler": "pcbway"}` |
   | Sierra Circuits | `{"assembler": "sierra-circuits"}` |
   | Another house | `{"assembler": "house.json"}`, its rules in the form of `rules/assembly/README.md` |
   | A person, with no machine | `{"assembler": "by hand", "why": "..."}` |

   Never write `by hand` to pass the gate.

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

4. Run `workcenter drc <project>`, then `workcenter export <project>`:

   | The line says | Do |
   |---|---|
   | `assembly not judged: ... nothing says who places them` | Step 1. |
   | `assembly not judged: ... stands in a pour that holds no copper yet` | Route again: `workcenter design <file> --route` fills the pours. |
   | `assembly stated: ...` | `assembly.json`, or the rules file it names, is wrong as the line says. |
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

Done when: the drc line reads `assembly (<service>): N marks, 0 fail, 0 not judged`, and with a
`panel.json` the export line passes.

---

`board-design` and `board-gates` need 1 line each: "Before the route, state who assembles the board in
`assembly.json` and place its fiducial marks (the `fabrication` skill)."

## CONFIGURATION.md

`--strict` row: add "for gates and drc, a board with surface-mount parts and no `assembly.json`".

New section after `board-rules.json`:

### `assembly.json` (beside a board, for `workcenter drc`, `export` and `gates`)

| Field | Type | Default | Use |
|---|---|---|---|
| `assembler` | name, a `.json` file's name, or `by hand` | none (required) | Who assembles the board: a service of `rules/assembly/assemblers.json` (`jlcpcb-economic`, `jlcpcb-standard`, `pcbway`, `sierra-circuits`), the project's own rules in the same form, or `by hand`. |
| `rails` | `assembler` | none: the board or `panel.json` carries them | The assembler adds the rails and the marks on them. Marks, rails, least size, tooling holes and parts near the edge are then not held; 2 opposite edges must be free of overhanging parts. Refused for a service whose pages do not say it adds them. |
| `why` | text | none; required with `by hand` | Who places the parts, and how many boards. Printed on the drc line. |

`panel.json` row: add "The panel's marks, rails, size and tooling holes are held to `assembly.json`'s assembler."

## WORKCENTER.md

DRC row of the gates table, after "0 legend failures": "0 assembly failures (`assembly.json`'s assembler)".
EXPORT row: "the panel held to the same assembler". Files a project may hold: `assembly.json`, "who
assembles the board; a board with surface-mount parts and none is not judged".

After the legend's paragraph: Every board with surface-mount parts is judged for its assembler with the
DRC (`tools/fiducials.py`): fiducial marks on each side that has parts, 2 opposite edges free for the
conveyor, bodies clear of the edge, the size the service takes, tooling holes, and local marks by a quad
flat package where the assembler asks. A board with `panel.json` has its marks judged on the panel, in
EXPORT. KiCad's own DRC finds none of these missing.

## Mistake entry

(Give each the next number at the merge, and cite it.)

### No gate asked for fiducial marks, edge rails or tooling holes

What happened: a board with surface-mount parts and no fiducial mark, or parts to its edges on all 4 sides,
passed every gate GREEN. The router's code knew a fiducial as a drawing to skip; nothing asked for 1. Of
the 7 examples' newest versions (17 boards) 16 have surface-mount parts and state no assembler, and 1
(`fire-alarm-communicator` v0.1) has marks.
Cost: none known; no example was assembled.
Root cause: the gates check what a design declares, and nobody declares what everybody knows. Now
`tools/fiducials.py` reads the parts, the marks and the edge from the board file and asks the 1 thing no
file says, who assembles it, in `assembly.json`; silence is not judged and fails `--strict`.
Process: P3

### The first edits of the fiducials check went in by scripts and heredocs, its tests among them

What happened: `tools/fiducials.py`, the hooks in `tools/workcenter`, `tools/guide.py` and
`tools/quickloop.py`, `tests/test_fiducials.py`, `tests/boards/fiducials_board.py`, the fixtures' design
files and `rules/assembly/assemblers.json` were written with `cat <<'E'` and `python3 -` replace scripts,
the slip of M370, M373 and M375, in a session where the hook does not load. 1 replace lost its indent and
the file did not parse until the next edit.
Cost: 1 broken parse, seen at once by the formatter.
Root cause: P9 was read after the first edits, not before them.
Process: P9

## PROCESSES.md: the step to add

P3 (Design rules before geometry), a new last step:

> Before the parts are placed, write who assembles the board in `assembly.json` (the `fabrication` skill,
> "Steps for marks, rails and tooling holes"), and place the marks its assembler asks on each side that has
> surface-mount parts, or give the panel's frame to `panel.json`. A connector may hang over 1 edge or 2
> opposite ones: the conveyor needs the other 2.

Its "Done when" gains: the drc line reads `assembly (<service>): ... 0 fail, 0 not judged`.

## STATUS.md

New row: Assembly: marks, rails, tooling holes | 🚧 | `tools/fiducials.py`, `rules/assembly/`,
`assembly.json`; 13 fixtures `*-fiducials*`; `tests/test_fiducials.py` (68 tests). Not proved: no board
was sent to an assembler; the pages are the assemblers' own and move without notice (`workcenter
references fetch` says when).

Other counts of tests do not change: no test was added to another file. `tests/test_references.py` holds a
count of documents and files (101 in 46 with this piece; 10 and 1 are its own): add the pieces up at the
merge.

## Examples: what each must state (reported, not fixed)

Every newest example but `ring-mouse/v0.5/cell` now prints 1 `assembly not judged` warning, and
`gates --strict` fails on it until its `assembly.json` stands. Their READMEs' counts of warnings and
`docs/gates.md` go stale by that 1 warning at their next run.

## Not run yet: run these before the merge

The engine lock did not come round in the hours this piece waited, so no run that takes it has been seen:
`tests/test_fiducials.py::test_export_holds_the_panel_to_the_assembler` (2 cases: KiKit makes the 2 panels),
and the locked tests of `test_gates.py`, `test_fab.py`, `test_fabexport.py`, `test_check.py`,
`test_done.py`, `test_guide.py`, `test_blocks*.py`, `test_designfile.py`, `test_highspeed_drc.py`,
`test_inspect.py`, `test_finish.py`, `test_mcp.py` and `test_board_gates_workflow.py`. The 2 `panel.json`
files of the fixtures are therefore unproved: if the pass panel fails, its numbers are the first suspect.
In `test_new.py` 1 test failed on its time bound under a load of about 60 on 4 cores; run it again.
`verify/shards.csv` gives `tests/test_fiducials.py` an estimated 60 s, not a measured time.
