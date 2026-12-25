# Pending documents of check `decoupling`

For the integrator. Each part below goes into the file its heading names;
then this file is deleted. `tools/ci/changes.py check` refuses this file's
name until then. The ordinary change file is
`2026-12-24-decoupling.md`.

## MISTAKES.md: an entry (give it the next number)

### 2026-12-24 — No gate asked whether a supply pin has its capacitor, or how far it stands

What happened: `workcenter ratings` failed a missing support capacitor only
where a part's facts state the need, from the schematic alone, outside
`gates`; its skill says it judges nothing of a capacitor's distance to its
pin. So a board with no decoupling at all passed ERC and DRC: the fixture
`fail-decoupling-missing` is that board. Run over the examples, the new
check found real cases on boards already published: supply pins 8 mm to
56 mm of track from their capacitor, 2 gates with 1 capacitor between them,
card slots with none. 6 of Via's own block fixtures had it too:
`pass-block-mcu` reached AVCC's capacitor by 50.80 mm of track, because the
capacitor's rail pad was turned away from the pin and nothing measured the
way.
Cost: published examples with weak decoupling under a GREEN verdict; 3
blocks' placement corrected and 6 fixtures routed again.
Root cause: The gates held what a designer declared. What every beginner is
taught was held by nobody, since nobody declares it. The blocks' placement
was judged by its schematic and by the router's finish, never by the length
of the track.
Process: P4 (the new step below)

### 2026-12-24 — The check's first edits, its tests' fixtures among them, went in by scripts

What happened: tools/decoupling.py's rework, the hook in tools/workcenter,
the blocks' placement, the index's entries, the fixtures' design files, their
README rows and tests/test_decoupling.py went in through heredocs and
`python3 - <<'E'` replace scripts, against P9 steps 5 and 7, in a session
with several repositories, where the hook does not load.
Cost: none found; recorded because the rule says every slip is. The
replacements asserted or were read back, and the fixtures were built and
judged after.
Root cause: M375's again.
Process: P9

### 2026-12-25 — 4 regenerated fixtures were older than their design files

What happened: `connect="solid"` went into the design files of
`pass-block-buck`, `-buck-2x`, `-charger` and `-switch` after their boards
were routed, and the session stopped there. The boards held starved thermals,
and a sweep of the new check alone said 0 fail.
Cost: 1 more turn at the engine lock, 1 h 24 min.
Root cause: The sweep ran 1 check and not the whole DRC gate on the changed
boards.
Process: P4 (run `workcenter drc --strict` on every board a change
regenerates, not the new check alone)

## PROCESSES.md: a step for P4, "Before every route"

Before the route, each supply pin has its own capacitor beside it: the same
rail, the part's own ground, the rail pad turned to the pin, a via or a pour
at the ground pad. After the route, read the DRC gate's `decoupling` lines.
A capacitor beside its pin can still be 50 mm of track from it: the router
joins a net, and does not know which pin a capacitor is for. Move or turn the
capacitor, or draw the track with `d.track`, and route again.

## Skill `board-gates`: the lines of the DRC gate

The DRC gate holds every supply pin to its decoupling capacitor
(`tools/decoupling.py`, limits in `rules/decoupling.json`). Nothing is
declared: a supply pin is one the symbol types Power input, or names VCC, VDD
or V+, or types Passive and names VIN, VBAT or a
voltage (3V3, +5V) on a part that is no connector, or the part's facts call
`supply`; a ground is a net a pin named GND,
VSS or EP stands on.

| Line | What to do |
|---|---|
| `decoupling missing: U1.5 (VCC) on +3V3 has no capacitor to GND` | Add the capacitor the part's datasheet asks for from that rail to that ground, by the pin. A capacitor out of the BOM or marked DNP does not count. |
| `decoupling far: ... stands 9.34 mm away along the copper` | `along the copper`: the capacitor is near and its track goes round. Turn its rail pad to the pin, or draw the track. Else move the capacitor, or add 1 by the pin. |
| `decoupling shared: U2 ... has no capacitor of its own` | 1 capacitor stands within reach of 2 parts. Add 1. On a ball grid array: add as many as the line says. |
| `decoupling value` | The capacitors there are under 10 nF. Fit the datasheet's value. |
| `decoupling return` | The capacitor's ground pad reaches the ground by a long track. Put a via, or the pour, at that pad. |
| `... (not judged)` | The symbol names no supply or ground pin, or a Value is no number. Correct the symbol or the Value. It fails `--strict`. |

Where a part's own datasheet says otherwise, state it in `decoupling.json`
beside the board, with the page. Never state it to silence a line: read the
page first. Each entry is printed as a warning on every run.

```json
{"pins": {
  "U3.4": {"none": true,
           "source": {"document": "...", "url": "https://...", "where": "section 9.3, page 31", "read": "2026-12-24"}},
  "U5.1": {"within_mm": 3,
           "source": {"document": "...", "url": "https://...", "where": "section 10.1, page 36", "read": "2026-12-24"}}
}}
```

## Skill `board-design`: beside the placement rules

`rules.decouple("U2", "C4", within=1.0)` places the capacitor; the DRC gate
judges it on the routed copper, under 7.62 mm of track.

## Skill `blocks`: how the blocks hold the check

A block stands each capacitor on the side of its pin with the rail pad turned
to it: `blocks.buck` under VIN, `blocks.ldo` on the side its package has IN
and OUT, `blocks.mcu` on each side of the part. Give a board that takes a
block a ground pour, `d.zone("GND", layers=("F.Cu", "B.Cu"), connect="solid")`:
without it a capacitor's way back to its part can be long, and `decoupling
return` says so. Draw the buck's input track, `d.track("+5V",
[d.pad_at("C1", "1"), d.pad_at("U1", "4")])`: the router joined
`pass-block-buck`'s C1 at the header's end, 11.51 mm round from VIN.

## CONFIGURATION.md: a row for a project's files

| File | Key | Meaning |
|---|---|---|
| `decoupling.json`, beside the board | `pins`: `REF.PIN` to `{"none": true, "source": {...}}` or `{"within_mm": mm, "source": {...}}` | What a part's datasheet says of that supply pin's capacitor, in place of `rules/decoupling.json`. `source` holds `document`, `url` (https), `where` with its page, and `read`, all 4. An entry for a pin that is no supply pin of the board fails. |

## WORKCENTER.md: the contract's DRC line

`workcenter drc` also fails a supply pin with no capacitor of its own within
7.62 mm of track (TI SCBA007A).

## STATUS.md: a row

| Decoupling (`workcenter drc`'s `decoupling` lines) | 🚧 | `tools/decoupling.py`, `rules/decoupling.json`, 7 fixtures of `tests/boards/decoupling_board.py`, `tests/test_decoupling.py` (69 tests). Not held: a capacitor's kind (a ceramic or an electrolytic), a regulator's output pins (`workcenter ratings` holds those whose facts state the need), a part's own count and value where its facts state none. A pour is crossed in a straight line, so a slot in it is not seen. |

## Notes for the integrator

- `pass-block-charger/node.kicad_sch` stays as `main` has it. A regeneration
  on KiCad 10.0.8 writes that release's library text into it, and CI has
  10.0.9.
- `tests/test_check.py`: a change of `parts.csv` or of a part's facts now
  runs DRC again too, since DRC reads both.

## AGENTS.md: invariant 14

Add `tools/decoupling.py` to the list of modules that use the standard
library only.
