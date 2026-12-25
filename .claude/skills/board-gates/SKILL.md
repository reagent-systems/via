---
name: Board Gates
description: Runs ERC, DRC, simulation, and fabrication export on a KiCad 10 project in order, then drives the fix loop until the board is GREEN.
---

# Board Gates

A board is done when `workcenter gates <project> --strict` prints GREEN.
For a project with a `ratings.json`, that GREEN needs its ratings held:
the line above the verdict says `RATINGS held`. This skill runs the gates, reads the reports, and fixes the design until
they pass. The gates are listed in `WORKCENTER.md`; a project may add
gates, never remove one.

`workcenter next <project>` names the one next step at any point: the
command, the reason, the fix for the first failure or warning, and when
the step is done. Run it whenever the next step is not plain.

## When

- A board must be called done.
- A pull request changes a `.kicad_sch` or `.kicad_pcb` file.
- A human asks whether a board passes.

## Inputs

1. The project directory: one `<name>.kicad_pro` with `<name>.kicad_sch`
   and `<name>.kicad_pcb` beside it.
2. `workcenter` on `PATH`. `workcenter doctor` must report `ok` or
   `degraded`.
3. Optional `sim/*.cir` decks with `sim/*.expect.json` bounds.

## Steps

1. Run `workcenter doctor`. `kicad-cli MISSING` means the environment has
   no toolchain. Stop and report that; `install.sh` is the fix, not a
   workaround.
2. Run `workcenter gates <project> --json`. The output is 1 record per
   gate with `status`, `summary`, `details`, `artifacts`. The same data
   lands in `<project>/build/gates.json`. The run stops at the first red
   gate. Without `--json` the last line is the verdict, and every
   failure and warning is printed above it:

   | Last line | Meaning | Exit code |
   |---|---|---|
   | `GREEN` | Every gate that had something to run passed, with no warning. | 0 |
   | `GREEN with N warnings` | The gates passed and named N things they did not fail on. Each is printed. Not done. | 0 |
   | `GREEN ... (nothing to run for: erc, drc, export)` | The same, for a project with decks and no board. The line names the gates that had nothing to run. | 0 |
   | `RED` | A gate failed or an engine stopped with an error. | 1 |
   | `RED (ratings not held)` | `--strict`: every gate passed, and the project's ratings are not held. | 1 |
   | `SKIPPED (SIM: engine missing)` | A gate did not run because its engine is absent. Never GREEN. | 2 |

   The line above the verdict is about the ratings. `gates` does not run
   `ratings`; it reads `build/ratings/report.json`:

   | Line | What to do |
   |---|---|
   | `RATINGS not asked for: no ratings.json beside the schematic` | Nothing here. The verdict is the gates' alone. |
   | `RATINGS held: ...` | Nothing. The record says `RATINGS HELD` and no input of it changed since. |
   | `RATINGS not held: <why> (workcenter ratings <project>)` | Run the command in brackets and follow the `ratings` skill until it prints `RATINGS HELD`. Then run the gates again. Without `--strict` the run counts this as 1 warning. |

   `<why>` is `no build/ratings/report.json yet`, a stale record, a record
   that is no record of a run (`build/ratings/report.json: details is no
   object`), or the last run's count: `N not judged`, `N fail`, `nothing
   judged (N not judged)`. The record names each file its run read with its
   SHA256: the schematic, `ratings.json`, the parts files it was given
   (`--parts`, else `parts.csv`), the pack and every facts file. It is stale
   when one of them is `changed after the last run`, `is gone since the last
   run`, or a file the next run would read `is new since the last run`. A
   file touched and not changed is the same file.

   With `--json`, stdout holds the gates' records alone, and these 2 lines go
   to stderr.
3. For a red gate, read its report before touching the design:
   - ERC: `build/erc.json`, `sheets[].violations[]`.
   - DRC: `build/drc.json`, `violations[]`, `unconnected_items[]`,
     `schematic_parity[]`. A rule named `sierra-web: ...` (or another fab's)
     is the fab's published limit, from `rules/`: the board moves to meet it,
     the rule does not. `--fab <name>` checks a fab's limits on a board whose
     design does not name one.
   - SIM: `build/sim/<deck>.log` and the `checks` block in the gate
     record.
   Each violation has `type`, `severity`, `description`, and
   `items[].pos` in millimetres.
4. Fix the design, not the rules. Edit the schematic or the board so the
   violation goes away. Changing a rule's severity or a design rule to
   silence an error needs the human's yes and 1 line in the commit
   message that names the rule and the reason.
5. Re-run from step 2. 1 fix, 1 commit, with the gate's summary line as
   evidence in the message. Loop until GREEN.
6. Give each circuit the board asks a deck for its deck. The SIM gate
   prints `not judged: the I2C lines ...` for an I2C line with a pull-up and
   no rise-time deck, and `not judged: U1 (...) feeds the loads ratings.json
   states ...` for a regulator with a stated load and no load-step deck: a
   warning, a failure with `--strict`. A board with such a line is not done,
   even when every deck it has passes. Run `workcenter next <project>`: its
   RUN line copies the deck from `templates/project/sim/`. Fill it as the
   `simulate` skill, "Decks a board asks for", says, then go back to step 2.
7. GREEN: fabrication outputs are in `build/fab/` (gerbers, drill, BOM,
   schematic PDF). Run `workcenter render <project>` for the schematic,
   board, 3D and per-layer images in `build/render/`, and the turning GIFs
   (`--views spin`) that `PROCESSES.md` P23 asks of a finished version. Report the gates table, the
   counts, and the artifact paths. `build/` stays out of the repository;
   images the README shows are copied into the project's `docs/`. In a
   project kept as version folders, `workcenter gates <board> --report
   <version>/docs/gates.md` writes each board's table and deck list into
   the report between its markers, and `workcenter pictures <version>`
   draws and copies every picture P23 asks for. A strict board with a part
   that has no 3D body fails it before any engine starts, on 1 line that
   names the part and the folder its body was looked for in; `workcenter
   doctor`'s `3dmodels` row says when the 3D library holds no body.
8. A generated design (`design.py`, see `board-design`) is fixed in the
   Python and regenerated with `workcenter design design.py --route`,
   never by editing the `.kicad_*` files. Its router is `auto` (the
   `router:` line says which ran), and a route that leaves the board worse
   (more connections open, or as many and more DRC errors) is not written
   over it (M369): an
   `unconnected_items` failure is answered in the design, then routed again.

## The loop

The gates are the verdict, and a gate run is the slow step. Between 2
gate runs use the quick loop: `check`, `check`, `check`, `gates`,
`finish`.

1. `workcenter check <project>` after each fix. It generates and routes a
   project that has a design file, then runs ERC, DRC with the legend, and
   SIM as written. It runs only the stages whose files changed since their
   last pass, and prints a failed stage's first problems.
2. `check` is no gate: no corner, no frequency plan, no export, no
   `build/gates.json`. Its last line says so. Never report a board as
   done on it.
3. When no stage fails, go to step 2 of "Steps": `workcenter gates
   <project> --strict`.
4. On GREEN, `workcenter finish <project>` does step 7's commands in 1
   run: the gates with their report, `pictures`, `costs`, `sources`,
   `verify` and `docs`. A step the project is not set up for reads `NOT
   SET UP`. Its last lines list what a person must still do: read them
   into the report.

## Common violations and the fix that addresses them

| Gate | Type | Fix |
|---|---|---|
| ERC | `pin_not_connected` | Wire the pin or place a no-connect flag on it. |
| ERC | `power_pin_not_driven` | Add a `PWR_FLAG` symbol to the net. |
| ERC | `lib_symbol_mismatch` | Update the symbol from its library. |
| DRC | `clearance` | Move the track or pad; check the net class clearance. |
| DRC | `track_width` | Widen the track to the net class minimum. |
| DRC | `unconnected_items` | Route the net or mark it with a no-connect in the schematic. |
| DRC | `schematic_parity` | Footprint or net differs from the schematic. Update the board from the schematic in KiCad, then re-run. |
| DRC | `courtyards_overlap` | Move the footprint. |
| DRC | `silk_over_copper` | Move the silkscreen text. |
| SIM | bound failed | The circuit misses the spec. Change values in the schematic, then update the deck. |
| SIM | bound failed `at <corner>` | The circuit holds as written and fails at that temperature or tolerance. Change the circuit; the `simulate` skill, "Corners". |
| SIM | `no sim/corners.json` | Write the file: the temperature range and each part's tolerance, each with its source. |
| SIM | `frequency plan: ... no overlap answers it` | A source or its harmonic is on a resonance. Move one of them or damp it; the `simulate` skill, "The frequency plan". |
| SIM | `ngspice exit` | Read `build/sim/<deck>.log` at its first error line. |
| SIM | `not judged: the I2C lines ...` or `not judged: U1 (...) feeds the loads ...` | The board asks for a deck it has not got. Step 6. |
| SIM | `<deck>.cir:<n>: still says fill: ...` | A copied template: write the value line `n` names, then delete the line. |

## What nobody declares

7 checks run on every board with nothing declared: 5 in ERC on the schematic's netlist, 2 in DRC on the
board. Each line starts with the check's id and ends with its step. A line `<id>: not judged: ...` names
1 fact no file of the project holds: a warning, and a failure with `--strict`. A check with nothing to say
adds nothing to the gate's line.

| Gate | Check | It fails | Rules |
|---|---|---|---|
| ERC | `floating-inputs` | A transistor's gate, or an input whose datasheet gives it no pull, with nothing to hold it while its driver is off, in reset, unplugged or not fitted | `rules/floating-inputs.json` |
| ERC | `power-up-state` | A reset, boot-mode, strapping or enable pin at the wrong level, or open, before any program runs | `rules/power-up.json`, `rules/README.md` |
| ERC | `swapped-signals` | TX on TX, SDA on SCL, MOSI on MISO, D+ on D-, P on N, a crystal off its oscillator's pins, an I2C line with no pull-up or with 2 | `rules/signals/README.md` |
| ERC | `bus-addresses` | 2 I2C parts at 1 address, a reserved address, 2 SPI parts on 1 select, 2 regulators or 2 outputs on 1 net | `rules/buses/addresses.json` |
| ERC | `logic-levels` | An output whose high or low the input it drives does not read, by the 2 datasheets; an open-drain line with no pull-up | `rules/logic/README.md` |
| DRC | `decoupling` | A supply pin with no capacitor to its part's ground, one under 10 nF, one 7.62 mm or more away along the copper, one shared by 2 parts, one with a long way to ground | `rules/decoupling.json` |
| DRC | `debug-access` | A programmable part with no whole way in at a connector or test pads, a load on a debug line, a supply net no probe reaches | `rules/debug-access.json` |

1 fault is 1 line of 1 check. `floating-inputs` leaves a reset, a strap or an enable to `power-up-state`,
and a line only open drains drive to `logic-levels`. A part marked DNP is not on the board. A part left
out of the BOM is taken the way that finds the fault: it holds no level and pulls nothing, and it still
answers at its address and still drives against another output.

For each line, by its start:

| Line | Do |
|---|---|
| `floating-inputs: ... nothing holds this gate` | Add the resistor the line names, from the gate's net to the transistor's source. |
| `floating-inputs: ... its datasheet gives it no pull` | Add a resistor to the rail that gives the pin its safe level. |
| `floating-inputs: ... is marked not fitted`, `is left out of the BOM` | The pull is drawn and not built. Fit it. |
| `floating-inputs: ... which U4 can turn off` | Pull the input to a rail that is on whenever the input's part is, or to ground. |
| `floating-inputs: ... not judged: nothing on the board holds it`, `left open` | Open the datasheet at the pin's row. For a pull, or a pin that may stay open, state it with its page. Else add the resistor. |
| `power-up-state: ... holds it high ..., and it must be low` | Move that part to another pin, or turn the pull round. |
| `power-up-state: ... nothing holds it while the board powers up` | Add the resistor the line names. A microcontroller's pin holds nothing until its program runs. |
| `power-up-state: ... keeps the part off` | Tie the enable to the input supply. |
| `power-up-state: not judged: ... this part is not in rules/power-up.json` | Hold the pin with a resistor, or state what the datasheet says it does open, with its page. |
| `swapped-signals: UART not crossed`, `SPI crossed`, `... on SCL` | Exchange the 2 nets at 1 of the parts. UART crosses: TX to RX. Every other bus goes like to like. |
| `swapped-signals: not judged: nothing names the function of ...` | Read the pin's function in the datasheet's pin table or the firmware. State it under `pins`, or move the net. |
| `swapped-signals: not judged: I2C pull-ups: ... leaves the board` | Fit the pull-up here, or state the board that has it under `pullups`. |
| `bus-addresses: bus address: U1 and U2 ... both answer at 0x20` | Wire 1 address pin to the level the line names, or put 1 part behind an I2C switch. |
| `bus-addresses: bus select: ... share the chip select` | Give each SPI part a select line of its own. |
| `bus-addresses: bus driver: ... is driven by 2 supplies` | Part the outputs, or name both under `joined` with the maker's page that allows it. |
| `bus-addresses: not judged: bus address: J2 ...` | State what is behind the connector under `parts`: its addresses, or `[]` for the controller. |
| `logic-levels: ... a high is ...; U2 reads a high from ...` | Fit a level shifter, a receiver with TTL inputs, or supply both from 1 rail. Never state another level. |
| `logic-levels: ... only pulls low, and no resistor joins ...` | Fit a pull-up to the supply of the part that reads the line. |
| `logic-levels: not judged: ... nothing states the logic levels` | Write the part's levels from its datasheet in `library/logic/<part>.json` (`rules/logic/README.md`). |
| `logic-levels: not judged: ... nothing states from what voltage it reads a high` | A lower supply drives a part on a higher one. Write the reader's levels; where its VIH is above the driver's high, fit a level shifter. |
| `decoupling: missing` | Add the capacitor the part's datasheet asks for from that rail to that ground, by the pin. |
| `decoupling: far: ... along the copper` | Turn the capacitor's rail pad to the pin, or draw the track. Else move the capacitor, or add 1 by the pin. |
| `decoupling: shared` | Add a capacitor of the part's own. On a ball grid array, as many as the line says. |
| `decoupling: value`, `return` | Fit the datasheet's value. Put a via, or the pour, at the capacitor's ground pad. |
| `debug-access: ... reaches no connector and no bare test pad` | Bring the signal to a connector or a `Connector:TestPoint`. `blocks.swd` draws the debug header. |
| `debug-access: ... is loaded by` | Take the capacitor or the other output off the debug line. |
| `debug-access: net +3V3 ... has no place a probe reaches` | Add a test pad on the net. |
| `debug-access: ... goes to U1 alone` | Bring the wires to pads, or name under `host` the firmware that hands the program on. |

A socket for a card or a module (a part of a `Connector` library) is held to a capacitor on each rail and
to no distance. A debug line takes no capacitor and no other part's output without a series resistor.

### pins.json

What neither the schematic nor the board says is stated 1 time, in `pins.json` beside the schematic: 1
part for each check, under the check's id (`tools/pinsfile.py`). A key no check reads, a pin or a net the
schematic lacks, and a statement the board contradicts are refused on 1 line. State only what a document
says, with the document. Never state a level, a function or a distance to pass.

```json
{
  "floating-inputs": {
    "pins": {"U3.2": {"held": "up", "part": "SN74LVC1G17", "source": "its datasheet", "page": 5}},
    "connectors": {"J2.4": {"held": "up", "by": "R4, 10k to 3.3 V", "source": "the main board's schematic"}}
  },
  "power-up-state": {
    "pins": {"U3.EN": {"open": "high", "document": "MP2307 datasheet, Rev. 1.9", "where": "page 3"},
             "U5.2": {"driven": "J2.4", "level": "high", "why": "the main board holds it: its R7"}}
  },
  "swapped-signals": {
    "pins": {"U1.GPIO16": {"as": "USB_D+", "software": true, "from": "firmware/usb.c, PIO USB"}},
    "pullups": {"I2C_SDA": {"board": "../motion", "net": "I2C_SDA"}},
    "speeds": {"I2C_SDA": "fast-plus"},
    "polarity": {"U2.RXN": "its datasheet, section 8.3, page 20: the receiver inverts"}
  },
  "bus-addresses": {
    "parts": {"J2": {"addresses": [], "source": "the controller's header: it answers at none"}},
    "joined": {"+3V3": {"parts": ["U1", "U2"], "source": "their datasheet, page 20"}}
  },
  "logic-levels": {
    "nets": {"VSYS": {"volts": [3.0, 4.2], "source": "the cell's datasheet, page 2"}},
    "pins": {"U1.14": {"role": "input", "source": "the firmware's pin plan"}},
    "pulls": {"INT_N": {"pin": "U1.7", "ohms": 80000, "source": "its datasheet, page 9"}}
  },
  "decoupling": {
    "pins": {"U5.1": {"within_mm": 3, "source": {"document": "its datasheet", "url": "https://...",
                                                  "where": "section 10.1, page 36", "read": "2026-12-25"}}}
  },
  "debug-access": {
    "pins": {"U7": {"document": "UM0470, page 10", "signals": {"SWIM": "14", "GND": "3"}}},
    "host": {"U3": {"part": "U1", "why": "firmware/update.c hands the program on"}},
    "not_programmable": {"U4": "a sensor with a fixed function: its datasheet, page 1"},
    "probe": ["SPI_CLK"]
  }
}
```

1 fact is stated 1 time. The pull a pin has inside its part serves `floating-inputs` and
`power-up-state`, stated under either: `held` up or down there, `open` high or low here. A pull-up inside
a part stated under `logic-levels` (`pulls`) serves `swapped-signals` and `floating-inputs` too, and a
pull-up stated under `swapped-signals` (`pullups`) holds the net for `floating-inputs`. A part with facts
takes a pin's pull there, as `"undriven": {"held": "down", "page": 37}` on the pin (the `ratings` skill).

`floating-inputs`: `held` is `up`, `down`, `biased`, `open`, `floats` or `driven`; `part` is the part's
Value, so an entry is refused after a swap. `connectors` counts only for a part fed through that
connector. `power-up-state`: `open` is the level the part gives the pin with nothing on it; `level` with
`why` is the level this project wants, and the net is still measured against it. `bus-addresses`: an
address is the 7-bit one, 0x6A and never 0xD4. `decoupling`: `none: true` for a pin whose datasheet asks
no capacitor; each entry is printed on every run. `debug-access`: a part of a known family cannot be
called `not_programmable`.

## Checks

- A gate with status `skip` on ERC or DRC never counts as done. Report
  why it skipped.
- A run whose engine is absent prints SKIPPED and exits 2. It never
  counts as GREEN.
- A board is called done only on `--strict`, so warnings fail too. A
  plain run that prints `GREEN with N warnings` has N things left.
- The commit that fixes a violation names the violation type.
- No `build/` directory is committed.
