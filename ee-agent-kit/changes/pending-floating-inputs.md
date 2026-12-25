# Pending: what the shared documents need for the check "floating-inputs"

The integrator moves each part to the document it names, then deletes this file.
`python3 tools/ci/changes.py check` refuses the file by its name while it is here.

## WORKCENTER.md

In the gates table, the row of ERC, the pass column becomes:

`0 errors in the ERC report, and no input without a level (floating-inputs): 0 fail`

After the paragraph on `check_pulls`:

ERC holds every input of the schematic at a level while its driver is off, in reset, unplugged or not
fitted (`tools/floating_inputs.py`). It runs on every project with a schematic, a drawn one too, and
reads the netlist, not the design file. `check_pulls` stays the design step's own check: it runs before
the board is routed, and it also asks for a level at a switch and at an I2C line. `defined_nets` is read
by the design step alone: a pull inside a part is stated for ERC in the part's facts or in
`floating-inputs.json`.

## board-gates SKILL.md, a new section "Floating inputs"

Then `tools/guide.py`'s hint for `^erc: floating input: ` names this section in place of "Common violations".

An input pin needs a level at all times. A microcontroller's pin is high-impedance in reset, so it does
not hold what it drives. ERC prints 1 line for each input nothing holds. Read the line, then:

| The line says | Do |
|---|---|
| `nothing holds this gate` | Add the resistor the line names to the design file, from the gate's net to the transistor's source, and regenerate. Size it by TI SLUA618A, equation 20. |
| `nothing holds it, and its datasheet gives it no pull` | Add a resistor to the rail that gives the pin its safe level. |
| `R2 to GND is marked not fitted`, `is left out of the BOM` or `is valued ...` | The pull is drawn and not built. Fit it. |
| `which U4 can turn off` | The driver, or the pull's rail, is off while the input's part has its supply. Add a pull to a rail that is on with the input's part, or to ground. |
| `not judged: nothing on the board holds it` or `left open` | Open the datasheet at the pin's row. It gives the pin a pull, says it may stay open, or says neither. For a pull or an open pin, state it with its page. For neither, add the resistor. |
| `may drive it, and its symbol gives the pin no type` | Take KiCad's own symbol for the part, or state what the pin does. |
| `types none of its pins` | The same: take KiCad's own symbol, or write the part's facts. |
| `holds no input: take the entry out` | `floating-inputs.json` names a pin that is no input now. Delete the entry. |

What a datasheet says of a pin is stated in 1 of 2 places. A part with facts takes it there, on the pin:
`"undriven": {"held": "down", "page": 37}`. Any other part takes it in `floating-inputs.json`, below. Never
state a pull the page does not give.

## ratings SKILL.md, "A part's facts"

In the table of roles, the pins `input`, `analog`, `io` and `open_drain` may also hold `undriven`. Then:

- `undriven` of a signal pin is what the datasheet says of it with nothing driving it:
  `{"held": "up", "page": 12}`. `held` is `up` or `down` (a pull inside the part), `biased` (a bias of its
  own, as an amplifier's input), `open` (the datasheet allows the pin to stay open) or `floats`. ERC reads
  it; `ratings` does not. Of an `io` pin it is the pull the pin has in reset, before firmware runs.

## docs/CONFIGURATION.md

In the row of `--strict`, add: for erc and gates, an input that was not judged.

A new section, `floating-inputs.json` (beside a schematic, for `workcenter erc` and `gates`):

| Field | Type | Default | Use |
|---|---|---|---|
| the file | object | none: only the netlist and the parts' facts are read | What neither can say. An entry that names no input of the schematic, or another part than the one drawn, fails ERC. |
| `pins` | object, `"U3.4"` to an entry | none | What a part's datasheet says of a pin undriven. |
| `pins.<pin>.held` | `up`, `down`, `biased`, `open`, `floats`, `driven` | required | As `undriven` in a part's facts. `driven` is for a pin whose symbol gives no type: an output that never lets its net go. A gate takes `up`, `down` and `floats` alone. |
| `pins.<pin>.part` | string | required | The part's Value on the schematic. After a swap of the part the entry is refused. |
| `pins.<pin>.source`, `.page` | string, page | required | The datasheet and the page. |
| `connectors` | object, `"J2.4"` to an entry | none | What the board behind a connector does to a line. It counts only for a part whose supply comes through that connector: from any other plug the input floats while the plug is out. |
| `connectors.<pin>.held` | `up`, `down`, `driven` | required | The level the other board gives the line at all times. |
| `connectors.<pin>.by`, `.source` | string | required | The part that holds it, and the document that shows it. |

## PROCESSES.md

P16 step 5, at its end:

ERC judges the same on the netlist, with no word in the design file, and it also judges a driver whose
supply is off, a pull that is not fitted and a line from a connector. State a pull inside a part once,
with its page (the `board-gates` skill, "Floating inputs").

P13, a new step before "Say it in the report":

A check that is off until a design asks for it judges only the boards whose author knew of it. When a
check is added that every board needs, it runs in a gate, on every project, and a project states only what
the files cannot say.

## MISTAKES.md, 2 entries

### The check for a floating input was one a design had to ask for
What happened: `Design.undefined_inputs()` has found a gate that only a microcontroller's pin drives since P16
step 5. It printed `pull:` lines and failed only a design that set `check_pulls`, off by default. No gate
read it. A board drawn in KiCad never met it. It took any output pin for a driver, so a driver whose supply is
switched off passed, and it does not read whether a pull is fitted. On 2026-12-24 the 4 `fail-floating-*`
fixtures gave `PASS erc 0 errors, 0 warnings` with `--strict` on the code before the check; the
design step printed a `pull:` line for the net of 2 of them, and none for `fail-floating-supply` and
`fail-floating-unfitted`.
Cost: none measured on a built board.
Root cause: The check was written into the design step and left off so that older boards regenerated as they
were. A thing every board needs was made a choice.
Process: P13

### Edits of tests and tools went in by replace scripts
What happened: While the check was written, most edits of `tools/floating_inputs.py`, the hooks and
`tests/test_floating_inputs.py` went in through `python3 - <<'E'` replace scripts and heredocs, against P9
steps 5 and 7, in a session where the hook does not load. Most scripts asserted their anchors 1 at a time,
some not at all. The tests were run after the edits.
Cost: none found; recorded because the rule says every slip is.
Root cause: P9 was read after the edits. AGENTS.md was read at the start, and the processes it names were not.
Process: P9

## STATUS.md

A row for the check, and the counts:

- `tests/test_floating_inputs.py` (75 tests): the 5 fixtures through `workcenter erc`, 1 with every input held
  under `--strict` and 4 that fail on 1 line each; a pull marked DNP in KiCad; each fixture as its design file
  writes it; and, on netlists written in the test, what holds a gate, what does not, an IC's inputs, a
  driver's supply, the project's statements and the parts' facts.
- `tests/boards/pass-ratings-node` ends `GREEN with 2 warnings`, where it said 1: nothing on the board holds
  U3's input, which comes from the header J3. `tests/test_done.py` holds the new counts.
- Not done: no reader who did not write the check has attacked it (P14 step 6). The new keys `undriven` in
  `tests/boards/library/facts/` (MSP430FR572x TEST, page 37; TPS22917 CT, page 4) have not been read a second
  time.

## What it does not judge

- A pin of type bidirectional or passive with a harmless name: an unused port, a button on a port pin.
- Whether a resistor is small enough: no document gives a value for every input, so the check holds that the
  resistor is there. A divider that holds an input between its 2 thresholds passes.
- Whether the level is the safe one: a pull to the rail that turns the load on passes.
- A bipolar transistor's base. With the base open the transistor is off.
