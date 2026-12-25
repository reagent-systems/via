### Added
- The DRC gate holds every switching regulator to its makers' layout notes (`regulator-layout`, `tools/reglayout.py`): the input capacitor and the free-wheel diode at the pins, on the regulator's face and joined there; the ground side on that face or by vias to 1 plane; the feedback clear of the inductor, the diode and the switch node; the divider at its pin; the output sensed at the output capacitor; the switch node's copper within its pads. The regulator is found from the symbols and the copper; a board where that cannot tell is `not judged` until `regulator-layout.json` says.
- `blocks.buck` places its input capacitor over the VIN pin and its divider under the FB pin, and draws the input loop and the sense line itself: before, the capacitor stood 6.26 mm from the pin and R1 took 3.3 V at the inductor.

The 2 lines above are also `2026-12-24-regulator-layout.md`. This file is for the integrator, who takes each
heading below into the document it names and then deletes this file: `tools/ci/changes.py check` refuses its
name, and so `make verify` does until then.

## README.md, the row `rules/`

`rules/regulators/`: what a switching regulator's layout is held to, each rule with its document and page.

## Skill text: `.claude/skills/board-design/SKILL.md` and its copy in `ee-agent-kit/skills/`

A switching regulator (tools/reglayout.py holds it at DRC, with nothing to declare):

1. Place the input capacitor first, on the regulator's face, its input pad at the VIN pin and its ground
   pad towards the ground pin. In a boost it is the output capacitor, in a buck-boost both.
2. Place the free-wheel diode, where there is one, at the switching pin on the same face.
3. Place the inductor at the switching pin, then the output capacitor behind the inductor.
4. Place the feedback divider at the FB pin, on the side away from the inductor.
5. Draw the input loop by hand on that face, with no via. Pour ground there.
6. Draw the sense line from the output capacitor's pad to the divider, round the inductor and the switch
   node. A router takes the output at the nearest pad, which is the inductor's.
7. Run `python3 tools/reglayout.py <project>`: it prints each distance measured, its limit and each fault.

## Skill text: `.claude/skills/board-gates/SKILL.md`, "Common violations"

| Line | What to do |
|---|---|
| `regulator-layout close`, `capacitor`, `diode`, `divider`, `output` | Move or add the part the line names. |
| `regulator-layout loop`, `ground` | Draw or pour the net on the face the line names, between the 2 pads. |
| `regulator-layout under`, `switch-node`, `sense` | Draw the feedback net by hand, away from what the line names. |
| `regulator-layout area` | Cut the switch node's pour back to its pads. |
| `regulator-layout not judged` | Write `regulator-layout.json` (rules/regulators/README.md). |

## CONFIGURATION.md rows

| File | Key | Meaning |
|---|---|---|
| `regulator-layout.json` | `parts` | For a regulator whose symbol does not name its pins: `{"U3": {"switch": [], "input": [], "output": [], "ground": [], "feedback": [], "source": ""}}`, each pin a number or a name. `source` is asked, and each role is optional. |
| `regulator-layout.json` | `not_regulators` | `{"L5": "why"}`: an inductor on a pin nothing names, which is no regulator's. Refused for an inductor on a pin named as switching. |
| `rules/regulators/layout.json` | `rules`, `ics` | Each rule's document and page; each part whose pins have names of their own. |

## WORKCENTER.md

The DRC gate also holds each switching regulator's layout (`regulator-layout` lines). `workcenter next`
names the step for each line.

## MISTAKES.md entries (the integrator gives the numbers)

What happened: `tests/test_reglayout.py`, `tests/boards/regulator_board.py` and most edits of the new module
went in through `python3 - <<'E'` and `cat >` scripts, the slip of M370, M373 and M375. One of them took the
first of 2 functions named `pin` for its anchor and doubled 600 lines of the new module.
Cost: 1 run that failed at once; the file was put back from its own 2 halves.
Process: P9 step 7, as it stands.

And the gap the check closes. What happened: No gate looked at a switching regulator's layout. Via's own `blocks.buck` stood its input
capacitor 6.26 mm from the TLV62569's VIN pin, and the router took the feedback at the inductor's pad.
Both fixtures were GREEN, and so were 4 published examples with faults of the same kind.
Cause: each gate checks what a designer declares or what a fab can make. The makers write `as close as
possible` with no number, so the rule was taken as one no tool can hold.
Process: the step below.

## PROCESSES.md step (P4, before every route)

A switching regulator is placed in the order input capacitor, diode, inductor, output capacitor, divider,
and its input loop and sense line are drawn by hand before the router runs. `python3 tools/reglayout.py
<project>` shows 0 fail before the first route.

## STATUS.md test counts

`tests/test_reglayout.py`: 63 tests, 2 of them on kicad-cli. 12 new fixtures under `tests/boards`:
`pass-regulator` and 11 `fail-regulator-<rule>`. `rules/references/index.json`: 3 new documents; the rule files name 94 in 46 files.

## tests/boards/README.md rows

| Project | Expected | Why |
|---|---|---|
| `pass-regulator` | DRC pass with `--strict` | The board of `regulator_board.py`: a TPS54233 from 12 V to 3.3 V, its diode outside, 2 layers. C1 stands 0.63 mm from VIN. |
| `fail-regulator-<rule>` | DRC fail on 1 line, the rule of the name | The same board with 1 thing changed, as the docstring of `regulator_board.py` lists: `capacitor`, `close`, `loop`, `ground`, `diode`, `output`, `under`, `switch-node`, `sense`, `divider`, `area`. |
