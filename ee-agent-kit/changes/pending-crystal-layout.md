# Pending documents of the check `crystal-layout`

For the integrator: move each part to its document, then delete this file (`tools/ci/changes.py check`
refuses its name). The change lines are in `2026-12-24-crystal-layout.md` and
`2026-12-24-mcu-block-crystal-near.md`.

## Hook

`tools/workcenter`, `gate_drc`: 3 places marked `crystal-layout`, after the legend's. Nothing else calls
`tools/crystal_layout.py`. On a board with a crystal the gate exports the schematic's netlist once more
(pin names, symbols). `rules/references/index.json` has 9 new documents and 1 new glob, and
`tests/test_references.py` counts 108 documents in 46 files: a merge with another check adds both counts.

## Skill text: `board-gates`, the DRC lines (`crystal ...`)

A crystal needs no declaration. The DRC gate finds it by its library, its symbol, its reference with a
frequency, its facts, or as the part between the 2 oscillator pins of 1 IC. Each line names what to do:

- `Y1.1 /XIN: 22.6 mm of wire to U1.20, limit 10 mm`: move the crystal beside its pins, then route again.
  In a design file place it first, before the decoupling, and draw the 2 wires with `d.track`.
- `no load capacitor to ground`: 1 capacitor from each terminal to ground, fitted, not DNP. If the IC holds
  the load inside, state `internal_load_farads`.
- `its load is A + B of stray = C, and it asks D`: change both capacitors to the value the line names.
- `signals run under it` or `across its wires`: route the named nets round it. `d.keepout` on the other
  layers over the crystal and its capacitors keeps the router out. A layer behind a ground pour is not held.
- `no ground pour lies under it` or `the ground pour under it has a gap`: `d.zone("GND", layers=("B.Cu",))`,
  and no track through it under the crystal.
- `its ground runs through C9.2`: a via to the ground plane at the capacitor's own ground pad.
- `a test point on the crystal's wire`: take it off.
- `no resistor in series`, `a via on`, `its pads stand`: the IC maker's own rule, named in the line.
- `its ESR is`, `times its loaded ESR`, `it needs a gm of`: take a crystal of lower ESR or load.
- `not judged ... no facts of kind crystal`: write the crystal's facts into `library/facts` (`hertz`,
  `ohms_esr`, `farads_load`, `farads_shunt` or `farads_shunt_max`, `watts_drive`, `terminals`) and its part
  number into `parts.csv`.
- `not judged ... state ... in crystals.json`: the figure is in the IC's datasheet, or it is measured. Never
  write a figure to make a line go away: the file's `where` is printed with it.

## Skill text: `blocks`, step 2 of `blocks.mcu`

The block's `stray` is the board's capacitance on each pin. The DRC gate asks what the crystal sees: half of
the pin's plus the board's, (2 pF + `stray`) / 2 on an MSP430FR572x. Write it as `stray_farads` in
`crystals.json`, as `tests/boards/block_mcu.py` does, and pour ground under the crystal.

## CONFIGURATION.md: `crystals.json` (beside a board, for `workcenter drc` and `gates`)

An object: a crystal's reference, then its figures. Each figure is `{"value": <number>, "where": "<text>"}`;
`where` names a section, page, table or figure, or says `measured` or `estimate`. A reference that is no
crystal of the board fails.

| Key | Unit | What it is |
|---|---|---|
| `stray_farads` | F | Cs in CL = C1 x C2 / (C1 + C2) + Cs: the pins and the tracks, as the crystal sees them. Not taken where the IC's maker states another one, unless it is `measured`; refused under what the pins alone hold |
| `internal_load_farads` | F | The load the IC holds inside, as the crystal sees it |
| `esr_most_ohms` | ohm | The greatest ESR the IC's datasheet allows |
| `allowance_ohms` | ohm | The oscillation allowance (negative resistance): 3 times the loaded ESR under 400 kHz, 5 times above |
| `gm_siemens` | A/V | The oscillator's transconductance: 5 times gmcrit |
| `gm_crit_most_siemens` | A/V | The greatest critical transconductance the datasheet allows |
| `drive_watts` | W | The power in the crystal, held to its facts' `watts_drive` |

An IC in `rules/crystal-layout.json` (RP2040, RP2350, MSP430FR572x, ESP32-S3, ESP32-C6, Renesas RX and RA)
needs only what its row lacks.

## MISTAKES.md: 2 entries

### No gate looked at a crystal

What happened: 6 of Via's published example boards carry a crystal, and 5 of them break the makers' layout
rules with no gate to say so: `universal-controller` v0.1 to v0.3 run XOUT over 29 to 58 mm of wire, with
other signals crossing it; `fan-bulb` v0.1's brain runs XTAL_P over 11.2 mm and 2 vias, with no series part;
`snapdragon-dev-board` v0.1 runs SWCLK between the crystal and its capacitors, which its v0.2 does not.
Via's own `pass-block-mcu` ran XIN over 20 mm and 2 vias with no ground under the crystal: `blocks.mcu`
worked the load and the start margin out and placed the crystal on the IC's other side.
Cost: found by the owner's question of what a beginner knows and Via does not check.
Root cause: the crystal's rules were in 1 block's own check, so a design that did not call the block was held
to none, and the block checked its values and not its place.
Process: P4 (Before every route). Step to add: "A crystal stands beside its 2 pins before anything else is
placed: its wires under 10 mm, its capacitors at its pads, ground under it, a keepout over it on the other
layers. `workcenter drc` prints `crystal layout`."

### The check's code, rules and tests went in by heredocs and replace scripts

What happened: `tools/crystal_layout.py`, `rules/crystal-layout.json`, `tests/test_crystal_layout.py`,
`tests/test_crystal_layout_drc.py`, `tests/boards/crystal_board.py`, the 6 fixtures' `design.py` and most of
the edits round them were written by `cat > ... <<'E'` and `python3 - <<'E'`, the slip of M370, M373 and
M375, in a session where the hook does not load. The module was written before its tests.
Cost: none found; recorded because the rule says every slip is.
Root cause: PROCESSES.md P9 was read after the code was written.
Process: P9

## STATUS.md: a row

| A crystal placed, loaded and guarded as the makers' documents say | 🚧 | `workcenter drc` on every board, `tools/crystal_layout.py`, `rules/crystal-layout.json`, `crystals.json`; `tests/test_crystal_layout.py` (48 tests), `tests/test_crystal_layout_drc.py` (10 tests); 6 fixtures `fail-crystal-*`, and `pass-block-mcu` passes. Not held: a guard ring, equal wires (reported, no document gives a number), the drive level where no document states it |

## What the check does not hold

- A guard ring round the crystal: SLAA322D and AN2867 ask for 1, Espressif asks for a keep-out on the
  crystal's layer. The check holds ground under it and signals off it.
- How far the 2 wires differ: no document read gives a number. The run's notes print both lengths.
- The drive level of an MSP430FR572x: no document states it. The notes say to measure it.
- A power track or a power pour under the crystal: the documents speak of signals, and only Renesas's note
  forbids power there.
- The 10 mm is Renesas's figure, written for its RX and RA parts and "as much as possible". It is held on
  every board because no other maker read gives 1.
