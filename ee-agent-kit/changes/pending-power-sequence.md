# Pending: power-sequence

For the integrator: each part below goes to the document its heading names. Then this file goes:
`tools/ci/changes.py check` takes no file of this name. The changelog line is in
`2026-12-24-power-sequence.md` already.

## WORKCENTER.md, the gates

ERC: KiCad's rules check, then the supplies (`rules/power/README.md`). It writes `build/power/netlist.xml`,
and its record holds `power_sequence`: `failures`, `warnings` and `held`. The line reads
`0 errors, 0 warnings, power: 0 fail, 0 not judged, 4 held`; a board with nothing to judge keeps KiCad's 2
counts alone. A line not judged is a warning that GREEN counts.

## CONFIGURATION.md, the project files

| File | Holds | Read by |
|---|---|---|
| `power.json` | What no file of the board can say of its supplies: `sources`, `fuses`, `switches`, `parts`, `signals`, each entry with its `source`. Absent: nothing stated | ERC |
| `rules/power/power-sequence.json` | USB's limit, and the supplies and switches of the parts Via knows | ERC |

## .claude/skills/board-gates/SKILL.md, "Common violations"

| Line | Fix |
|---|---|
| `erc: power usb` | Fit 10 uF at the most from VBUS to ground, counting what stands behind a diode, a fuse or a ferrite. Put the rest behind a load switch that limits its current |
| `erc: power source`, `power fuse` | Fit less capacitance, or a part that limits the charge. Never raise a stated number to pass |
| `erc: power switch` | Slow the load switch: its CT capacitor, or the RC at its gate |
| `erc: power order` | Tie the second supply's enable to the first supply, or to the power-good pin of the first supply's source, with its pull-up |
| `erc: power backfeed` | Put the driver or the pull-up on the supply of the part it drives, or fit a buffer with a partial power-down rating |
| `erc: power ...: not judged` | Read the value from the datasheet and state it in `power.json` (`rules/power/README.md`) |

## .claude/skills/board-design/SKILL.md, before the schematic

Write each supply's source, its enable and what must come up before it. For a part on 2 supplies or more,
read the power-up section of its datasheet. For each connector that feeds the board, add up the
capacitance that charges at plug-in.

## .claude/skills/ratings/SKILL.md, "What it does not judge"

Take out `the order rails come up in`: the ERC gate holds it. The pin's `abs` in a part's facts now
also decides `power backfeed`: a greatest voltage that follows the part's supply fails when another
supply holds the pin up.

## tests/boards/README.md, the table

| Board | Expected | What it is |
|---|---|---|
| `pass-power-sequence` | ERC pass with `--strict`: `power: 0 fail, 0 not judged` | The board of `power_board.py`, schematic only: USB-C, 4.7 uF, a 3.3 V regulator, a TPS22917 with 1 nF on CT into 47 uF, a level translator that asks VCCA first, 2 buffers. `power.json` states the translator's order |
| `fail-power-usb` | ERC fail on 1 line, `power usb` | C1 is 22 uF |
| `fail-power-switch` | ERC fail on 1 line, `power switch` | CT is open: 47 uF x 72 mV/us = 3.38 A, over 2.5 A |
| `fail-power-order` | ERC fail on 1 line, `power order` | The supply asked for first stands behind the load switch |
| `fail-power-order-none` | ERC fail on 1 line, `power order` | 2 regulators start together, and nothing makes 1 wait |
| `fail-power-backfeed` | ERC fail on 1 line, `power backfeed` | A buffer on +3V3 drives an MSP430 whose supply a load switch holds off |
| `fail-power-fuse` | ERC fail on 1 line, `power fuse` | 4.7 uF x 5.25 V x 5.25 V / (2 x 0.5 ohm) = 1.3e-4 A2s, over the stated 1e-5 |
| `fail-power-source` | ERC fail on 1 line, `power source` | `power.json` states a source that starts into 1 uF |
| `fail-power-undeclared` | ERC pass with 1 warning; fail with `--strict` | A header feeds the board, and no file says what stands behind it |

19 other fixtures gained a `power.json` that states the supply on their header.

## MISTAKES.md, the entry

M<n> - 2026-12-24 - No gate asked what order the supplies come up in, or what the source gives at switch-on
What happened: 3 published examples put more on USB VBUS than USB 2.0's 10 uF (anc-speaker v0.1 12 uF, fire-alarm-communicator v0.1 51.7 uF, snapdragon-dev-board v0.2 20.1 uF), and every gate was GREEN. The ratings skill said the order of the rails is not judged, and nothing else said who judges it.
Cost: 3 example boards to correct.
Root cause: the gates held what a design declared; a rule everyone knows was declared by nobody.
Process: P20 and P16, the step below

## PROCESSES.md, the step to add

To P16 (a pin plan) and P20 (swapping a part): read the power-up section of the datasheet of each part on 2
supplies or more. Add up the capacitance on each net a connector feeds. Run `workcenter erc <project>
--strict` before the layout, and state in `power.json` only what a document says.

## STATUS.md, the test counts

`tests/test_powerseq.py`: 64 tests, 10 of them start kicad-cli. 9 fixture boards. 4 documents joined the index. `tests/test_references.py` counts 97 documents in 46 files (91 in 45 before): each check that adds a rule file changes that line, so work the count out again after the merge.

## Not done

- The 4 new documents had 1 reader. A second reader compares each number.
- 5 examples need a `power.json` before their gates pass `--strict`: the lines are in the branch's report.
