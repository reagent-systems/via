# Pending: current-paths

For the integrator. Each heading names the document its text goes into. Delete this file when it is folded in.

## Before the merge

- `ee-agent-kit/changes/README.md` asks a dated name for each change file, and this file has none:
  `python3 tools/ci/changes.py check` names it until it is deleted.
- The DRC line of every board ends with `, current paths: N fail, M not judged`. The 6 tests that hold
  the whole line (`test_designfile.py`, `test_blocks.py`, `test_blocks_charger.py`, `test_blocks_i2c.py`,
  `test_blocks_ldo.py`, `test_blocks_usbc.py`) and the 2 lines of the root `README.md` have this check's end;
  with the other checks merged they take every end, in the gate's order.
- `tests/test_references.py` counts 95 documents in 46 files with this branch alone: count again after the merge.

## .claude/skills/board-gates and ee-agent-kit/skills (the same text)

### Current paths

The DRC gate finds every supply's path itself: no net is named by hand. A path starts at a source (a
regulator's output, a USB receptacle, a battery, the 1 connector nothing says a current of), goes through
fuses, ferrites, inductors, diodes, transistors and resistors under 1 ohm to each load, and comes back over
the ground. Each track, via, pour and connector contact on it carries the current of the loads beyond it.

For each line, by its start:

- `fail current path NET from A to B: 2 A through 1 track (0.3 mm) of 35 um on F.Cu at (x, y) ...`: widen that
  copper to the width the line gives, in `design.py`: `d.net_class("power", nets=[...], width=...)` for a
  whole net, or a pour, `d.zone(NET, ...)`. Route again and run the gate again.
- `... through 1 via of 0.3 mm hole ...`: put the count of vias the line gives at that place.
- `... through a pour's neck of 0.4 mm ...`: move what cuts the pour there, or join its 2 halves on another layer.
- `fail return path GND from B back to A ...`: the same for the ground: a pour on 1 layer, with vias at the pads.
- `fail connector J2 on NET: ...`: give the net the count of contacts the line gives, or take another connector.
- `not judged current path NET from A: no file states the current of U3.1 ...`: read the part's supply current,
  at the most, off its datasheet. Write it into the part's facts (`amps` of its supply pin), or into
  `current-paths.json` as the line shows. Never write a number with no source.
- `not judged current path NET: J1.1, J2.1 all stand on it, and no file says which feeds it`: name the source
  under `sources`, and each other connector's current under `currents`.
- `not judged connectors J1 ...: no file states what 1 contact carries`: the connector's datasheet, `contacts`.
- `not judged return path of NET ...`: the ground net has no name and no pin that says it is one: name it GND.
- `not judged current path NET: the board's copper does not join A to every load`: route the board whole.
- `not judged ... the table has no row for its hole`: use a hole of 0.15 to 0.4 mm, or more vias.

`workcenter copper` stays the check of the voltage drop and the heat; the ECSS pack stays the check of a
board built to that standard. Neither finds a net nobody named.

## ee-agent-kit/docs/CONFIGURATION.md

| File | Key | Holds |
|---|---|---|
| `current-paths.json` | `currents` | `"U3.1": {"amps": 0.3, "source": "..."}`, the most a pin takes, or a whole part (`"R5"`). 0 is refused for a supply input. A number that differs from `ratings.json`'s for the same pin is refused. |
| | `contacts` | `"J1": {"amps": 3, "source": "..."}`: what 1 contact of a connector carries. KiCad's 2.54 mm pin headers need none (Samtec TSW, 4.3 A). |
| | `sources` | `"J1": "the bench supply"`: a connector a supply comes in by, where the board has more than 1 candidate. |

The file is optional. It needs no `ratings.json`, and reads the currents of one where it is there.

## WORKCENTER.md

The DRC gate holds every supply's path, its return and its connectors' contacts to their current
(`current-paths.json`, optional).

## ee-agent-kit/MISTAKES.md

### M<next> — 2026-12-25 — 3 of Via's own passing boards fed 1 A and 1.5 A through the router's 0.25 mm

What happened: No gate found a power path by itself: `workcenter copper` and the ECSS pack judge only the nets
a project names, and neither was named on the fixtures. `pass-block-buck-2x` (1 A), `pass-block-charger` (1 A)
and `pass-block-usbc` (1.5 A) were GREEN with every track 0.25 mm wide, 0.875 A for 10 C of rise. The newest
versions of 3 examples have the same fault by the currents their own READMEs state (the sweep below).
Cost: 3 fixtures drawn again; the examples stand as they are until their next version.
Root cause: a block's fixture asked a load and gave no net class for it, and no gate read the load from the facts.
Process: P4

### M<next> — 2026-12-25 — The current-path check and its tests were first written by heredocs and replace scripts

What happened: `tools/currentpaths.py`, `tests/test_currentpaths.py` and the fixtures' first files went in through
`cat > ... <<'E'` and `python3 - <<'E'` scripts, the slip of M370, M373 and M375. Each script asserted its anchors;
the later edits went through the Edit and Write tools.
Cost: none found; recorded because the rule says every slip is.
Root cause: P9 was read after the first edits, not before them.
Process: P9

## ee-agent-kit/PROCESSES.md

P4, a new step: before the route, each net that carries a load has a net class whose width carries it
(`rules/copper/current-paths.json`; 1 A asks 0.31 mm of 35 um on an outer layer and 0.79 mm on an inner one).
The router draws every other net at the board's default.

P18 or P28, a new step: the current of each load stands in its part's facts or in `current-paths.json`, with
its datasheet's page, before the board is called done.

## ee-agent-kit/STATUS.md

| Current paths (in `workcenter drc`) | `tools/currentpaths.py`, `rules/copper/current-paths.json`. `tests/test_currentpaths.py`: run `pytest --collect-only -q` on it for the count. Not yet: no lower-bound proof of a hold on a pour (a neck at 45 degrees reads up to 1.41 times its width), no pulse or duty cycle, no temperature. |

## The sweep of 2026-12-24

Nothing in `examples/` states a current, so on the boards as they are the check prints `not judged` lines and no
`fail`. With the currents of their own READMEs in a scratch copy, 3 fail, and each is a true fault:

- `universal-controller/v0.3`: J1's VBUS to the charger U11, 2.96 A (R12's limit), on 0.4 mm of 15.2 um inner
  copper (0.34 A) and 1 via of 0.3 mm (0.84 A). The 4 motor nets, 0.4 A (`design.py` line 307), on 0.3 mm of
  In3.Cu (0.27 A).
- `snapdragon-dev-board/v0.2`: +5V to the module, 3 A, on 0.6 mm of F.Cu (1.65 A) and 3 vias of 0.3 mm (2.52 A).
- `fire-alarm-communicator/v0.1`: +3V8 to the modem, 2 A bursts, on 0.5 mm of F.Cu (1.45 A). A burst is short,
  and the table is for a steady current: the fault is certain only for a steady 2 A.
