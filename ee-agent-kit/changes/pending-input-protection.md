# Pending documents of the check `input-protection`

For the integrator: each heading names the document its text goes into. Delete this file afterwards;
`tools/ci/changes.py check` takes no file of this name for a change file.

## What the check is

`tools/powerentry.py`, run by the ERC gate after KiCad's own rules, on every board with a schematic.
Rules: `rules/power/entry.json`. The project's statement: `power-entry.json` beside the board.
Tests: `tests/test_powerentry.py`. Hook: `gate_erc` in `tools/workcenter`, 3 hints in `tools/guide.py`.

It finds each place power enters from the netlist: a connector's net that reaches a part's supply pin,
with no part of the board driving it. It walks from there through the parts in series and fails a way in
with none of these before the first part that takes power:

1. Something against a reversed source.
2. A fuse or a current limit.
3. A clamp, where the source is over 5.5 V or is a vehicle's supply. On a USB port: 1.0 uF on VBUS.

A USB connector, a barrel jack, a battery holder, a terminal block, a wire pad and a cell's connector fail.
A header or another connector is `not judged` until `power-entry.json` says what feeds it: 1 warning, and a
failure with `--strict`.

## .claude/skills/board-gates/SKILL.md and ee-agent-kit/skills/board-gates (the same bytes)

Rows for "Common violations and the fix that addresses them", after `lib_symbol_mismatch`:

| ERC | `power entry <pin>: reverse connection: ...` | Put a diode in series, its anode at the connector, or a P-channel transistor, its drain at the connector and its gate on ground. The `guard` block draws the fuse, the transistor and the clamp in 1 call. |
| ERC | `power entry <pin>: over-current: ...` | Put a fuse behind the connector, rated under what the connector and the track carry. State `carries` in `power-entry.json` from the connector's datasheet. |
| ERC | `power entry <pin>: surge: ...` | Put a TVS from the supply to ground, its cathode on the supply. On a USB port put 1.0 uF or more on VBUS. |
| ERC | `power entry: not judged: ... nothing says what stands behind it` | Write `power-entry.json`: the board, the cell, the adapter, the vehicle or the cable that feeds the connector. |

Section to add, "Where power enters":

`power-entry.json` states what the schematic cannot say. A wrong key, a part the schematic lacks or a
`where` with no page is refused.

```json
{
  "entries": {
    "J1": {"from": "adapter", "why": "the 12 V adapter in the box", "volts": [10.8, 13.2],
           "carries": {"amps": 8, "document": "the terminal's datasheet", "where": "page 2"}},
    "J2": {"from": "board", "why": "the power board", "project": "../power", "connector": "J3"}
  },
  "leaves": {"J4": "the fan"},
  "protects": {"U1": {"gives": ["reverse", "current"], "amps": 2, "document": "the eFuse's datasheet",
                      "where": "table 6.3, page 5"}}
}
```

| Key | Says | Held to |
|---|---|---|
| `entries.<J>.from` | `board`, `cell`, `adapter`, `vehicle` or `cable` | A USB port, a jack, a battery holder and a terminal block are never fed by a `board`. |
| `project`, `connector` | The board that feeds this one | That board is judged too. It fails here when it does not hold, lacks the connector, or names this board back. |
| `volts` | The source's least and greatest voltage | The surge rule. `ratings.json`'s `nets` say it too. |
| `carries` | What the connector is rated for | The fuse is at or under it. |
| `limited` | What the source gives at the most | It stands for a fuse; a fuse over it fails. |
| `one_way` | The plug fits 1 way, by its document | Refused for a pin header, a terminal block and a wire pad. |
| `leaves` | Power leaves at this connector | A part of the board drives the net, or the line fails. |
| `protects` | An IC guards the way in | The IC stands on the way in or on its return. Its facts' least absolute limit denies a false `reverse`. |

A `board` with no `project` is taken at its word, and the finding says so.

## ee-agent-kit/docs/CONFIGURATION.md

| `power-entry.json` | beside the board | What stands behind each connector power enters at. Read by `workcenter erc` and `gates`. Absent: a header that feeds the board is `not judged`. |

## WORKCENTER.md

The ERC row of the gates' table: add "each place power enters the board has something against a reversed
source, a fuse or a limit, and a clamp where the source is over 5.5 V (`tools/powerentry.py`); what feeds a
header stands in `power-entry.json` (a warning without it; a failure with --strict)".

## ee-agent-kit/AGENTS.md

Invariant 14 names the tools of the standard library only: add `tools/powerentry.py`.

Landmine rows:

| KiCad's `~` pins | A netlist writes no name for a pin called `~`: the 2 AC pins of `Diode_Bridge:MB6S` read as unnamed. `powerentry` takes a bridge's AC pins as those that are neither `+` nor `-`. |
| A facts folder above the checkout | `ratings.find_facts` climbs to the root: a stray `library/facts` in a folder above the checkout gave examples facts they do not hold. |

## ee-agent-kit/MISTAKES.md (the integrator numbers them)

### No gate asked whether a way in for power is protected
What happened: ERC was GREEN on boards whose cell or adapter reached the first IC with no fuse and nothing
against a reversed connection: universal-controller v0.3's J9 and ring-mouse v0.5's cell tile.
Cost: found by a question from outside, after the boards were published.
Root cause: The gates judge what a design declares. Nobody declares that the input has no fuse, because
everyone is taken to know it needs one.
Process: P6, the step below

### The first edits of this check went in by replace scripts, its test file among them
What happened: `tools/powerentry.py`, `tests/test_powerentry.py`, the fixtures' design file, 16 fixtures'
`power-entry.json` and the rows of 4 tables were written or changed by `python3 -` scripts and heredocs in
Bash. The hook does not load in a session with 2 repositories. P9 was read late.
Cost: none found. The test file was read back whole before its last run.
Root cause: P9 steps 5 and 7 were not read before the first edit.
Process: P9

## ee-agent-kit/PROCESSES.md

P6, a step to add: "A gate that passes a board is also asked what a beginner would see. For each class of
fault nobody declares, 1 fixture gets it wrong and fails."

## ee-agent-kit/STATUS.md

| Power entries (ERC) | 🚧 | `tools/powerentry.py`, `rules/power/entry.json`, `power-entry.json`. `tests/test_powerentry.py` (33 tests, 9 of them on kicad-cli): the 3 protections present, absent and turned round, the fuse against the connector, the source and the track, the statements that lie, renamed parts, parts off the BOM or not fitted, and 8 fixture boards. |

## ee-agent-kit/DEVLOG.md

The sweep of 2026-12-24 over the newest version of each example, read from the netlists:

- universal-controller v0.3, J9, the battery's JST connector: the cell reaches the charger U11 with nothing
  against a reversed cell and no fuse. 2 failures.
- ring-mouse v0.5, the cell tile, TP1: the cell's tab reaches the 2 joints with no fuse and nothing against a
  reversed cell. 2 failures. The README says the pouch has its own protection board: stated as `limited`
  with its document, the over-current line holds.
- threadripper-matx v0.3, J10, J11, J12: no fuse, nothing against reversal and no clamp on the 12 V inputs,
  and `not judged`: a statement with the supply's document is asked.
- fire-alarm-communicator v0.1, J1: F1, D1 and D2 hold. What J1 carries is stated nowhere.
- fan-bulb v0.1, the driver, J1: F1's Value holds no rated current. The brain, the ear and ring-mouse's
  charge, motion, radio and rail tiles are fed by another tile, which no file states.
- anc-speaker v0.1 and snapdragon-dev-board v0.2: held, by their USB ports.

## tests/test_references.py

`test_every_document_a_rule_of_the_repository_names_is_in_the_index` counts the rule files: this check adds
8 documents in 1 file. A merge of several checks adds their counts.

## What it cannot see

- A `board` with no `project`, and a `document` that does not say what the entry claims.
- A connector whose symbol, footprint and reference name no connector, on a net where an IC's signal pin
  stands too.
- A TVS whose symbol names its pins A1 and A2: its direction is not read.
- Whether a clamp stands under what the parts behind it take, and whether a fuse is over the load:
  `workcenter ratings` holds each from the facts.
- A USB port's track is not held to the 5.0 A its host may let through.
