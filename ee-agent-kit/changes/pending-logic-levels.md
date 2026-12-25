# Pending documents: logic-levels

For the integrator: move each part to the file its heading names, then delete this file.

## .claude/skills/board-gates/SKILL.md and ee-agent-kit/skills/board-gates/SKILL.md, "Common violations"

| ERC | `logic-levels: ... a high is ...; U2 reads a high from ...` | The driver's high never reaches the receiver's threshold. Fit a level shifter, a receiver with TTL inputs (VIH 2 V), or supply both from 1 rail. Never state another level to pass. |
| ERC | `logic-levels: ... only pulls low, and no resistor joins ...` | Fit a pull-up to the supply of the part that reads the line. A pull-up the firmware switches on is stated in `logic.json` under `pulls`, with the datasheet's greatest ohms. |
| ERC | `logic-levels: not judged: ...` | Write what the line asks for: a part's levels in `library/logic/<part>.json`, a rail's voltage or a pin's role in `logic.json` (`rules/logic/README.md`). |

## .claude/skills/board-design/SKILL.md, a step after the schematic is wired

Read each signal between 2 chips against both datasheets before the board is routed. From the driver take
VOH at its least and VOL at its greatest, at the least and the greatest supply and at the net's load. From
the receiver take VIH and VIL at its own supply. A 1.8 V output into a 3.3 V CMOS input never reads high,
and a 3.3 V output into a 5 V CMOS input does not either; a part with TTL inputs (74AHCT, 74HCT) reads 3.3 V
at 5 V. A line that only open-drain outputs drive needs a pull-up, to the supply of the part that reads
it. `workcenter erc <project>` judges all of this from the schematic; `rules/logic/README.md` says how a
part's levels are written.

## WORKCENTER.md

The ERC row of the table of gates, "Pass condition": `0 errors in the ERC report, and 0 failures of
logic-levels: each output's levels reach the input it drives (rules/logic/README.md); what nothing states is
a warning, and fails --strict`.

The project's files: `logic.json` (optional, beside the schematic) and `library/logic/*.json` (the levels of
parts Via's table lacks). Output: `build/logic-levels/report.json`, every finding, each link held, the notes.

## Configuration

| File, key | Values | Default |
|---|---|---|
| `logic.json` `nets` | rail: `volts` [least, greatest], `source` | `ratings.json`'s `nets`, the parts' facts, then the voltage in the rail's name |
| `logic.json` `pins` | `REF.PIN` (or `REF.*`): `role` input, output, io, open_drain, analog, unused; `source` | the part's levels, then the symbol's pin type |
| `logic.json` `pulls` | net: `pin`, `ohms` (the greatest), `source` | none |
| `logic.json` `accepted` | `net`, `state`, `why`, `by` (the owner's decision of a date) | none |
| `library/logic/*.json` | the form of `rules/logic/levels.json` | none |

## ee-agent-kit/AGENTS.md

Invariant 14, the list of standard-library tools: add `tools/logiclevels.py`.

Landmine map: | KiCad's symbols name a supply their own way | `Interface_Expansion:TCA9534` calls VDD what TI's
datasheet calls VCC. A pin group whose `supply` the symbol lacks takes the part's only supply. |

## ee-agent-kit/MISTAKES.md

M(next) - 2026-12-24 - No gate read a signal's levels
What happened: Via held each pin to its absolute maximums (`ratings`) and never asked whether an output's
high is a high to the input it drives. On the tree of 6a2e60e, a schematic with a 1.8 V output into a 3.3 V
CMOS input, a 3.3 V output into a 5 V CMOS input, a pull-up on the wrong rail or a divider that holds a low
up passes ERC with 0 errors and 0 warnings (the fixtures `fail-logic-*`: KiCad's own counts are in
`tests/test_logiclevels.py`). `examples/universal-controller/v0.3` counts on pull-ups inside the RP2040 for
CHG_INT and CHG_STAT that neither a project file nor its firmware folder sets.
Cost: 1 example published with 2 lines that no file of it pulls up.
Root cause: Each gate checked what a designer declared, and nobody declares that levels must match.
Process: P16

M(next + 1) - 2026-12-24 - Replace scripts again
What happened: Edits of tools/workcenter, tools/guide.py, tools/quickloop.py and the new files went in
through replace scripts sent in a heredoc, the slip of M370, M373 and M375. Each asserted its anchors.
Cost: none found.
Root cause: as M375.
Process: P9

## ee-agent-kit/PROCESSES.md, P16, a step before "Done when"

6. Hold each signal between 2 chips to both datasheets' DC characteristics: `workcenter erc` prints
   `logic-levels: N held, 0 fail, 0 not judged` with `--strict`. A pin that only reads, and a pull-up the
   firmware switches on, are stated in `logic.json` from the pin plan, and the firmware line that sets the
   pull-up is written before the statement.

"Done when" gains: `and the ERC line of logic-levels has 0 not judged`.

## ee-agent-kit/STATUS.md

| Logic levels (check `logic-levels`, in the ERC gate) | in progress | `tools/logiclevels.py`, `rules/logic/levels.json` (23 parts and families, 23 datasheets, 1 reading each), `library/logic/`, `logic.json`. `tests/test_logiclevels.py` (60 tests): 7 fixtures, `pass-logic-levels` and 6 `fail-logic-*`. No second reader yet; a signal from another board and a transistor between 2 signals are not held. |

## Site and example pages

Pages that show the ERC line of an example gain `, logic-levels: ...`, and
`examples/universal-controller/v0.3` now fails ERC (2 lines). `tests/test_docs.py` holds the printed runs.
