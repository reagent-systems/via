# Pending: what the shared documents need for the check `return-paths`

For the integrator. Put each part in its document, then delete this file. README.md,
tests/boards/README.md and the change line (`2026-12-24-return-paths.md`) are done already.

## .claude/skills/highspeed/SKILL.md (and its copy in ee-agent-kit/skills/)

New section, before "What it does not judge":

> ## The DRC gate's return path lines, on every board
>
> A clock, a clocked data line, a USB or serial pair, an oscillator's output, a switching node and a
> low-side gate each need whole ground under all of their length. The DRC gate finds these nets by the
> pins on them; `interfaces.json` is not needed. Each line names the net, what says it is fast, the
> layer, the place in mm, the limit with its document, and the step.
>
> 1. `return path gap: ... the GND plane on In1.Cu is open from (x, y) to (x, y) mm`: the track crosses a
>    split, or a slot that 3 or more vias in a row cut. Move the track off it, or move the vias apart, or
>    pour the ground on. Do not bridge the split with a capacitor: the check asks copper.
> 2. `... (the pour of +3V3 on In1.Cu lies between them)`: the nearest plane is a supply. Route the net on
>    a layer beside a ground plane, or pour ground there.
> 3. `... no plane of GND lies above or below F.Cu`: add `d.zone("GND", layers=("B.Cu",))`, or the inner
>    layer next to the track, and keep that layer free of tracks under the net.
> 4. `return path via: ...`: the net's via changes planes. Put `d.via("GND", x, y)` within 5.08 mm of it.
> 5. `return path not judged: ... is not filled`: write the board again with `workcenter design`.
> 6. `return path not judged: U1's pins carry no names`: give the symbol the datasheet's pin names.
> 7. No file switches the check off. A net that is not fast and is named as a clock gets its true name.
>
> Done when the DRC line says `return path (N fast nets): 0 fail, 0 not judged`. A board with no fast
> net has no such text on its DRC line; read `return_paths.nets` in the gate's JSON to see what was found.

In its description, add: "and the DRC gate's `return path` lines".

## .claude/skills/board-design/SKILL.md

In the step that places zones:

> A board with a clock, a USB pair, a switching regulator or a flash chip has 1 layer of whole ground
> beside the layer those nets run on: `d.zone("GND", layers=("B.Cu",))` on 2 layers, `In1.Cu` on 4.

## WORKCENTER.md, the DRC gate

> `tools/returnpaths.py` finds the board's fast nets by their pins and by `rules/returns/fast-nets.json`,
> and fails a net that crosses a gap in its ground plane, runs over a supply's pour or over no ground, or
> changes planes with no ground via within 5.08 mm (TI SPRAAR7J section 2.4, pages 6 and 8). With
> `--strict` it also fails on what it could not judge.

`rules/returns/` joins the table of rule folders.

## ee-agent-kit/docs/CONFIGURATION.md

No new flag and no new project file. In the text of `interfaces.json`: "The DRC gate reads its nets too:
each is held to an unbroken ground (`tools/returnpaths.py`)."

## ee-agent-kit/AGENTS.md

Invariant 14: add `tools/returnpaths.py` to the tools that use the standard library only and run no engine.

## ee-agent-kit/STATUS.md

| Return paths (the DRC gate's `return path` lines) | 🚧 | `tools/returnpaths.py`, `rules/returns/fast-nets.json`, 6 fixtures of `tests/boards/return_paths.py`. `tests/test_returnpaths.py` (68 tests, 3 of them with KiCad): each fault fails on its own lines, and a renamed ground, pin names taken off the board, a part not fitted, a net drawn as a pour and a connector lettered X do not get past it. Left: a chip whose pins are named by ports alone on nets whose names say nothing; the gate of a high-side transistor; a net that runs just inside a plane's edge. |

## ee-agent-kit/MISTAKES.md, the next 2 numbers

### Fast nets nobody declared were never held to a ground plane
What happened: `workcenter highspeed` judges a pair's reference plane, and only for the nets a project
writes in `interfaces.json`; `gates` does not run it. A board with a split plane under its clock passed
`workcenter drc --strict` (tests/boards/fail-return-split on the code of 6a2e60e). 4 of Via's own fixtures
(pass-block-buck, pass-block-buck-2x, pass-block-usbc, pass-block-swd) had no ground plane at all, and
examples/snapdragon-dev-board v0.2 moves 2 SuperSpeed pairs between 2 planes with no ground via beside them,
and examples/threadripper-matx v0.3 runs 108 DDR5 nets on In6.Cu between 2 supply pours.
Cost: a class of fault an engineer's first checklist holds, on boards published as passing.
Root cause: the check waited for a declaration, and nothing failed when none was made.
Process: P15 or the process for a new gate; the step below.

### Files of tools/ and tests/ written and edited by scripts
What happened: `tools/returnpaths.py`, `tests/test_returnpaths.py`, `tests/boards/return_paths.py` and the
edits of 3 fixture design files went in through `python3 - <<'E'` scripts, against P9 steps 5 and 7, in a
session where the hook does not load. The slip was seen on reading M375; both files were then read whole
before the last edits, which went through the Edit tool, and `git diff` was read before the commit.
Cost: none found; the reading found 1 fault, a connector lettered X taken for a crystal.
Root cause: the same as M375: P9 was not read before the first edit.
Process: P9

### A fixture board committed before its gate ran on it
What happened: `pass-block-buck` was routed again with its GND pour and committed after a session was
interrupted, on the word of the pour check alone. R1 pin 1 (+3V3) had no copper to L1: 1 unconnected item.
`tests/test_blocks.py` failed on it 1 hour later, and the board was routed again.
Cost: 1 more engine run and 1 more commit.
Root cause: the return path sweep reads fast nets only, and its 0 fail was taken for the DRC gate's.
Process: the one for a fixture written again; step to add: run `workcenter drc <fixture> --strict` on
each board written again before its commit.

## ee-agent-kit/PROCESSES.md

In the process for adding a check or a gate, a step:

> A check that needs a declaration has a second half that finds what should have been declared and was
> not. A project that says nothing gets a fail or a `not judged` line, never silence.

In P3 (before a board is routed), a step:

> Give each fast net a ground plane on the next layer before the route: `workcenter drc` prints
> `return path gap` for one that has none.

## What the check decides without a document

3 decisions are the check's own, and no document gives a number for them:

- An I2C or SMBus clock (`SCL`, `SMCLK`, `I2C_CLK`) is not taken as fast: its rising edge is its pull-up's.
- The hole a plane keeps round 1 via is no gap, though SPRAAR7J section 3.2, page 9, keeps differential
  pairs 1.5 track widths from any void. SZZA009 section 2.1.7, page 6, takes separate holes as far better
  than a slot.
- A gap no longer than the track is wide is no break where the ground lies under 1 of the track's edges,
  or where it is the seam of exactly 2 vias' holes. A longer one fails, and so do 3 holes in a row.

## site/index.html, line 439

`tests/test_docs.py::test_every_run_a_document_shows_is_what_the_command_prints` fails until this is done:
the site shows a run of `workcenter gates examples/fire-alarm-communicator/v0.1`, and its DRC line now ends
with the return path count. Before the time in brackets, `18 fail, 0 not judged` becomes
`18 fail, 0 not judged, return path (5 fast nets): 0 fail, 0 not judged`. The other helpers' checks may add
to the same line: run the test after the merge and copy what the command prints.
