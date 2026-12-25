---
name: bringup
description: Writes the first power-on checklist of a built board - the order its rails rise in, the bench supply's voltage and current limit at each step, the pad to probe each rail at, the span to expect with its source, when to stop and what each wrong reading most likely means - and fails a board with a rail no probe can reach.
---

# First power-on

`workcenter bringup <project>` reads the schematic's netlist, `ratings.json`,
the parts' facts, the board's pads and the decks' bounds. It writes a
checklist that a technician follows with a bench supply and a meter. It
measures nothing and claims no reading.

## When

- The board is GREEN and goes to a fab: read the checklist before the order,
  while a test point is still a line to change.
- A built board arrives and gets power for the first time.
- A rail, a load, an enable or a test point changed.

## Steps

1. Run `workcenter ratings <project>` until it holds. The checklist reads the
   same files, and a part with no facts leaves its rails out of it.
2. Run `workcenter bringup <project>`. It writes
   `<project>/build/bringup/checklist.md` and `checklist.json`. The same
   files in give the same bytes out: no date stands in either.
3. Answer each line:

   | The line says | Do |
   |---|---|
   | `FAIL   rail ...: no pad a probe can reach` | See "A rail with no pad". |
   | `NOT PLANNED ...: no current limit is worked out` | State what the line names: a load's `amps` in `ratings.json`, or a supply pin's `amps` in the part's facts. |
   | `NOT PLANNED ...: no facts, so what its pin ... takes` | Write the part's facts (the `ratings` skill). |
   | `NOT PLANNED ...: no span to hold its reading to` | State the net in `ratings.json`, or bound its steady voltage in a deck. |
   | `NOT PLANNED ...: each waits for another of them` | The enables form a ring, and no rail rises first. Change the circuit. |

4. Read the checklist against the schematic: the order, and what each enable
   waits for. A pin is known as an enable or a power-good pin by its name in
   the facts (`EN`, `CE`, `SHDN`, `PG`, `PGOOD`).
5. Hand `checklist.md` to the person at the bench. The readings are theirs.

The last line is `BRING-UP READY`, `BRING-UP READY, N NOT PLANNED` or
`BRING-UP NOT READY (N not reachable)`. The exit code is 1 when a rail is not
reachable, and with `--strict` when a line is not planned; 2 when the project
has no board or no `ratings.json`.

## A rail with no pad

A rail is a net a regulator makes, a net a supply off the board feeds, or a
net an IC's supply pin stands on. A pad counts when the solder mask is open
over it and its part's body, as the Fab layer draws it, leaves some of it
free. A plated hole is reached from the side away from the body.

`workcenter gates` asks the same of a project with a `ratings.json`, after
EXPORT: a warning, and a failure with `--strict`. Put a test point on the net,
with its mask open and no part over it, and route the board again.

## Where each number comes from

| Number | Source |
|---|---|
| The supply's voltage | The net's `volts` in `ratings.json`; the setting is the middle of the span. |
| The current limit | The loads as `ratings` sums them: the `amps` of `ratings.json` and of the facts, a linear regulator's load passed on, a switching one's as power over its efficiency. The sum is rounded up to 2 digits. |
| A rail's span | The net's `volts` in `ratings.json`; a regulator's output from its facts and its divider; else a deck's bound on the steady voltage. Every deck's bound on the rail is listed below the table. |
| `Stop above` | The least absolute maximum of the IC pins on the rail, or a capacitor's rating, from the facts. |
| A wrong reading's voltage | The divider's equation with 1 resistor open, shorted, or the 2 exchanged. |

## What it does not do

- It does not judge how fast a rail rises, an inrush current or a discharge.
- It takes no resistance to expect: a rail's reading near 0 ohm is a short.
- A limit that follows another pin (`IN + 0.3 V`) is not in `Stop above`.
- A footprint that draws no body on its Fab layer covers no pad.
- It reads whether a pad can be reached, not how large a probe is.

## Done when

`workcenter bringup <project> --strict` exits 0 and the last line is
`BRING-UP READY`.
