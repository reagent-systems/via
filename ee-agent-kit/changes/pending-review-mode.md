# For the integrator: what the shared documents need for `workcenter review`

Fold each part into its document, then delete this file: `tools/ci/changes.py check` refuses its name.
Until the 2 rows of WORKCENTER.md stand there, 2 tests of `tests/test_docs.py` fail:
`test_every_command_is_in_the_readme_and_in_the_contract` and
`test_every_skill_is_in_the_readme_and_in_the_contract`. The README's count of commands is 43 on this
branch: a merge with another new command makes it 44.

## WORKCENTER.md, "Tools"

| `workcenter review <project> [--fab NAME] [--strict] [--accept] [--propose]` | A KiCad project drawn by hand, with no design file, held to every gate. Writes `build/review/`: `proposal.json` (the facts the board does not state, for the engineer to correct), `review.md` and `review.json` (each finding with its rule, source and page, measured value, limit, part, net, layer, x and y in mm). `--accept` writes the corrected proposal into `ratings.json` and `board-rules.json` and runs no gate. Exit 0 with no error, 1 with an error, 2 with an engine missing. |

## WORKCENTER.md, "Skills"

| `review` | A finished KiCad board with no design file is to be checked: the facts it does not state proposed, confirmed by the engineer and written, then every gate in 1 report. |

## WORKCENTER.md, "Verdicts"

`workcenter review` ends in 1 of 5: `REVIEW CLEAN`, `REVIEW FOUND NO FAULT (N not confirmed, M not
judged)`, `REVIEW FOUND NO ERROR (N warnings, ...)`, `REVIEW FOUND FAULTS (...)`, `REVIEW SKIPPED (...)`.
Only the first says nothing was left aside. None of them is `GREEN`: a board is done by `gates`.

## ee-agent-kit/ROUTING.md

| A KiCad board drawn by hand, or from outside, with no `design.py`, is to be checked | `../.claude/skills/review/SKILL.md` | `workcenter review`: the facts it does not state proposed for the engineer, then every gate in 1 report. |

## ee-agent-kit/AGENTS.md, invariant 4, 1 more sentence

`workcenter review` runs ERC, DRC, the ratings and SIM past a red gate, since its report holds them all;
it runs EXPORT only when none of them failed.

## ee-agent-kit/docs/CONFIGURATION.md, a new section

### `build/review/proposal.json` (`workcenter review`)

Written once; a later run keeps it, and `--propose` writes it new. No check reads it.

| Key | Holds |
|---|---|
| `format` | 1 |
| `project`, `how` | The project's name, and the steps in words. |
| `made_from` | The SHA256 of each `.kicad_sch` and the `.kicad_pcb`. `--accept` refuses the file when 1 changed. |
| `ground`, `power` | Net: `take` (true, false, or null for a question) and `why`. |
| `connectors` | Reference: `leaves` (true, false or null) and `why`. |
| `protectors` | Reference: `take` and `why`. |
| `regulators` | Reference: `part`, `inputs`, `outputs` (each `pin`, `name`, `net`, and `volts` with `page` where the part's facts state them), `switch_nets` and `source`. For reading. |
| `nets` | Net: `volts` (`[least, greatest]` or null), `source`, `why`. |
| `loads` | Connector pin, as `J2.1`: `amps` (a number or null), `source`, `why`. |
| `packs` | `ratings`: the derating pack. `layout`: the layout packs written into `board-rules.json`; `[]` writes no board rules. |

### `build/review/review.json`

`format`, `project`, `verdict`, `code`, `gates`, `findings`, `unjudged`, `unconfirmed`, `notes`,
`proposal`. A finding holds `gate`, `severity` (`error` or `warning`), `rule`, `text`, `source`, `page`
(`""` for a rule of KiCad's own), `measured`, `limit`, `refs`, `nets`, `layer`, `at` (`[x, y]` in mm, or
null) and `places`, the other places of the same finding.

A check added to a gate needs no change in `tools/review.py`: a line under the gate's `failures` or
`warnings`, as `fail <rule words> <REF.PIN> <net>: <value>, limit <limit> [<document>: <where>, page N]`,
is read into these fields.

## ee-agent-kit/STATUS.md

| Review of a hand-drawn board (`workcenter review`) | 🚧 | `tools/review.py`, `tools/reviewintake.py`, the `review` skill. `tests/test_review.py` (31 tests): the intake on made-up netlists, what `--accept` writes and refuses, a gate's line as a finding, the verdicts. `tests/test_review_boards.py` (2 tests, with KiCad): `fail-review` gets its 5 planted faults named with source, value and place; `pass-review` gets no finding. Not yet: a board from outside Via, and the regulator layout checks, which come in through the DRC gate when they land. |
