# Pending: what the shared documents need for the check "battery-safety"

The integrator moves each part to the document it names, then deletes this file.
`python3 tools/ci/changes.py check` refuses the file by its name while it is here. The change line is in
`2026-12-24-battery-safety.md`.

## Merge notes

- `tools/workcenter`: 1 hook, in `gate_erc`, marked `battery-safety`. Other checks hook into the same lines.
  Each adds its own failures and warnings to `details`: `failures` and `warnings` are lists to join, not to
  overwrite, and `counts["warning"]` grows by each check's warnings.
- `tools/guide.py`: 1 hint (`^erc: battery-safety`) and `battery.json` among the files that make a gates
  report stale.
- `rules/references/index.json`: the glob `rules/battery/*.json` and 3 documents. The count in
  `tests/test_references.py` rises by 8 named and 1 file for this check.
- `tests/boards/pass-block-charger`, `pass-block-protect` and `pass-block-shunt` each got a `battery.json`.
  `verify/shards.csv` gives `tests/test_battery.py` 60 s, an estimate: alone it took 270 s on a machine at a
  load of 70. The next whole run's `testshards.py table` replaces it.

## WORKCENTER.md

In the gates table, the row of ERC, the pass column adds:

`every cell held to its hardware protection (battery-safety): 0 fail`

After the paragraph on ERC:

ERC finds every cell and battery connector of the schematic and holds it to its hardware, whatever the
firmware does. A project with a cell writes `battery.json` beside its schematic: the cell's limits from its
datasheet, and what no schematic says. `rules/battery/README.md` gives each key and each rule's document.

## board-gates SKILL.md, a new section "A cell"

Every line of the check starts with `battery-safety:` and ends with `Fix:`. Do what stands after `Fix:`.
Then `tools/guide.py`'s hint may name this section in place of `rules/battery/README.md`.

| The line says | Do |
|---|---|
| `the cell has no hardware against overcharge` | Add `blocks.protect` to the design file. Where the pack holds a protection board, state its cut-offs in `battery.json`, `protected`, from the pack's own datasheet. |
| `still reaches ... through R9` | Take the part it names off the cell's side. Only the protector, its filter and its transistor stand there. |
| `stands with its source and drain changed over` | Change over the 2 nets of that transistor in the design file. |
| `can hold the transistor on` | Take that pin off the gate's net. A microcontroller never drives a protector's gate. |
| `nothing interrupts a short` | Add a fuse beside the cell, in series with all of its loads. |
| `joined the wrong way round` | Take a keyed connector, or add a P-channel FET, drain to the cell. |
| `feeds the cell` | Break the path it names: a diode that points away from the cell, or a charger. |
| `gives up to 0.59 A and the cell ... takes 0.5 A` | Raise the resistor that sets the current. |
| `reaches no thermistor` | Join the pack's NTC to the charger's temperature input. |
| `not judged: ... states no` | Open the cell's datasheet. Write the number and its source in `battery.json`. |

Never write a limit the datasheet does not give, and never write `protected` for a bare cell.

## board-design SKILL.md, after the step that adds a charger

A board with a cell gets its protector and its `battery.json` in the same step as the connector of the cell.

## docs/CONFIGURATION.md

In the row of `--strict`, add: for erc and gates, a line `battery-safety not judged`.

A new section, `battery.json` (beside a schematic with a cell, for `workcenter erc` and `gates`): the table of
`rules/battery/README.md`, "battery.json".

## MISTAKES.md

What happened: No gate asked whether a lithium cell has a hardware cut-off. In the examples,
`ring-mouse` v0.5's cell and charge boards and `universal-controller` v0.3 join a lithium cell with no
protector on the board. Their READMEs say the pack holds one, the first with `not chosen` beside the pack,
and no file a gate reads said so. ERC passed on each.
Cost: published boards whose cell's safety rested on a sentence no gate read.
Root cause: The gates judged what a design declared, and nobody declares what everybody knows.
Process: P13

What happened: The helper that built battery-safety wrote the first version of `tests/test_battery.py`,
`tests/boards/battery_board.py` and the fixtures' `design.py` and `battery.json` through shell heredocs, and
wrote the check before its tests.
Cost: none found. The files were read whole after, and the later edits went through the Edit tool.
Root cause: P9 step 7 was read after the first files were written.
Process: P9

## PROCESSES.md

P13, a new step before "Say it in the report to the human":

A thing every entry-level engineer knows is checked on every board, with no word in the design file. The
project states only what no file of it says, and a missing statement is `not judged`, never a pass.

## STATUS.md

A new row: Battery safety (`battery-safety`, in ERC). `tools/battery.py`, `rules/battery/limits.json`, 11
fixtures. The count of `tests/test_battery.py`'s tests: copy it from `pytest --collect-only -q` after the merge.

The row's limits: 1 protector family (BQ297xx) and 3 chargers (BQ21040, MCP73831/2, BQ25895) have their
numbers in the rules; every other part's numbers are the project's statement.
