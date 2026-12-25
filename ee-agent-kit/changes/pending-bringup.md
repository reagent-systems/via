# Pending: what the shared documents need for `workcenter bringup`

The integrator moves each part to the document it names, then deletes this file.
`python3 tools/ci/changes.py check` refuses the file by its name while it is here, and
3 tests of `tests/test_docs.py` fail until the README and WORKCENTER.md rows are in: the command, the skill
and the tool file.

## README.md

In the table of commands, after `measure`, and 1 more in `<summary>The N commands</summary>`:

| `bringup` | Write the first power-on checklist of a built board: the order its rails rise in, the bench supply's current limit at each step, the pad to probe each rail at, the span to expect, when to stop and what a wrong reading means. |

In the row of `.claude/skills/`: `bringup`, after `board-rules`.

In the table of files, beside `tools/measureplan.py`:

| `tools/bringup.py` | `workcenter bringup`: the first power-on checklist, and the record `gates` adds for a rail no probe can reach. Standard library only. |

## WORKCENTER.md

In the table of skills:

| `bringup` | `workcenter bringup <project>`: the checklist of a board's first power-on, from the netlist, `ratings.json`, the parts' facts, the board's pads and the decks' bounds. |

In the row of EXPORT, or below the gates' table:

After EXPORT, `workcenter gates` asks of a project with a `ratings.json` that every rail has a pad a probe
can reach (`tools/bringup.py`). A rail with none is 1 more record, `bringup`: a warning, and RED with
`--strict`. A project whose rails can all be measured gets no line.

## ee-agent-kit/ROUTING.md

| A built board gets power for the first time; a rail needs a pad to measure at | `../.claude/skills/bringup/SKILL.md` | `workcenter bringup`: the order, the current limits, the pads, the spans and the wrong readings |

## ee-agent-kit/docs/CONFIGURATION.md

| `PROJECT` | bringup | none | The project whose first power-on checklist to write: `<out>/bringup/checklist.md` and `checklist.json`. `--out DIR` names the output folder (default `<project>/build`). Exit 1 when a rail has no pad a probe can reach, 2 for a project with no board or no `ratings.json`. |

In the row of `--strict`: add `bringup` to its commands; "for bringup, a line that is not planned (a supply
with no current limit, a rail with no span, a part with no facts); for gates, a rail with no pad to measure
at". In the engine lock's table: `bringup`, no, "1 netlist from kicad-cli, as `ratings`".

## tests/test_gates.py

`test_every_cli_flag_is_in_the_configuration_table`: add `"tools/bringup.py"` to its list of tools.

## ee-agent-kit/STATUS.md

| Bring-up checklist | done | `workcenter bringup`, `tools/bringup.py`, the `bringup` skill. 35 tests in `tests/test_bringup.py`. |

1 more skill in the row "Skills".

## `workcenter next`

Not changed beyond a hint for a `bringup:` line. Its last answer ("Nothing for the bench") may name
`workcenter bringup <project>`; `tests/test_guide.py` holds that text word for word.

## Beside the test-point check

`tools/bringup.py` reads the board's pads itself (`board_pads`): it asks for any pad a probe reaches, and
prefers a test point. A check that asks for a test point on every rail is another question, and may take
`board_pads` or replace it.

## ee-agent-kit/MISTAKES.md, the next number

What happened: `tools/bringup.py` was written before its tests, against "tests first, seen failing". The
pure tests passed on their first run, so nothing had shown that they can fail. They were then held to 16
single changes of the module: 13 were caught and 3 survived. Tests were added for the 3, and each is caught.
Cost: 1 more round of the tests.
Root cause: the module was written whole after the reading, with no failing test asked for first.
Process: P18
