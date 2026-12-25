# Pending documents of the check "swapped-signals"

For the integrator. Each heading names the document its text goes to. Delete this file once they are in:
`tools/ci/changes.py check` takes only dated change files in this folder. The changelog line stands in
`2026-12-24-swapped-signals.md`.

## Hooks in shared code

- `tools/workcenter`, `gate_erc`: 5 lines under the comment `swapped-signals`, the summary's third part
  (said only where something fails or is not judged: tests compare the summary whole) and the keys `signals`, `failures` and `warnings` of the details. `warning_count`: ERC's `warnings` list
  is added to its count, so a GREEN run names it. Another check that adds lines to the ERC gate joins its
  `failures` and `warnings` to these lists.
- `tools/guide.py`: 3 hints before the legend's, and `signals.json` among `inputs_of`.
- `tools/quickloop.py`: `signals.json` in the ERC stage's hash, and the gate's failure lines in its row.
- `rules/references/index.json`: 6 datasheets, 1 reference manual and the glob `rules/signals/*.json`. `tests/test_references.py`: the count of
  documents named, 91 in 45 files, is 102 in 46.

## WORKCENTER.md, the gates table, the ERC row, and a paragraph after the legend's

ERC row: `0 errors, 0 swapped signals`.

Every schematic's signals are judged with the ERC (`tools/signals.py`). It fails a UART whose TX meets a
TX, SPI's MOSI on MISO, SDA on SCL, D+ on D-, CANH on CANL, SWDIO on SWCLK, an SD card's lines exchanged,
a differential pair with P on N, a crystal that is not on the 2 pins of its own oscillator, a memory whose
clock reaches no controller, and an I2C line with no pull-up, with 2, or with 1 outside the least and the
greatest value of NXP's UM10204. A net is followed through series parts, level shifters and flow-through
ESD parts. Pin functions come from the pins' names, the alternates in the symbol and the tables of
`rules/signals/signals.json`. What none of them says, a project's `signals.json` states once; until then
the pin is `not judged`: a warning, and a failure with `--strict`.

## docs/CONFIGURATION.md, the project files

| File | Key | Use |
|---|---|---|
| `signals.json` | `pins` | `{"U1.GPIO16": {"as": "USB_DP", "from": "<document, page or firmware file>", "software": true}}`: the function of a pin nothing names. `software` is asked when a table gives the pin another function of that bus and the firmware drives the line itself. A pin whose name is its function takes no other. |
| `signals.json` | `pullups` | `{"I2C_SDA": {"board": "../motion", "net": "I2C_SDA"}}`: the pull-up stands on another board, whose schematic is read to see it; or `{"inside": "U1", "from": "<document, page>"}`. |
| `signals.json` | `speeds` | `{"I2C_SDA": "fast"}`: `standard`, `fast` or `fast-plus`; without it a pull-up is held to standard mode. |
| `signals.json` | `polarity` | `{"U2.RXN": "<document, page>"}`: the receiver inverts a pair whose P and N are exchanged. |

## .claude/skills/board-gates/SKILL.md (and its kit copy), under "Steps", the ERC gate

A line that starts with `swapped-signals:` is a signal on the wrong pin. KiCad's ERC does not see it.

1. Read the 2 pins the line names, with their numbers, and open both datasheets at their pin tables.
2. Where the line is right, exchange the 2 nets at 1 of the parts in `design.py`, then write and route
   again. UART crosses: TX to RX. Every other bus goes like to like.
3. Where a line says `not judged: nothing names the function of ...`, find the pin's function in the
   datasheet's pin table or in the firmware. If it is what the net needs, state it in `signals.json` with
   that document. If it is not, move the net. The `"as"` in the line is what the net needs, not what the
   pin does: never copy it without the datasheet open.
4. Never state a function to make a failure go away. `"software": true` says the firmware drives the line
   by itself (a PIO program, a bit-banged bus): name the firmware file in `from`.
5. An I2C bus has 1 pull-up on each line, on 1 board. `blocks.i2c` works out the value.

## .claude/skills/board-design/SKILL.md, before the first route

Before `design --route`, run `workcenter erc <project>`. It costs seconds and names each crossed signal; a
crossing found after the route is a new route.

## MISTAKES.md, a new entry

M<n> — 2026-12-24 — Every gate was GREEN on a board with its UART not crossed

What happened: After a reader found a ground plane on "isolated" mounting holes of a published example, the
owner asked what else a beginner would not get wrong and Via does not check. A board with TXD on TX, one
with SDA on SCL and one with D+ on D- each passed `workcenter erc --strict` with 0 errors and 0 warnings on
6a2e60e. The sweep then found `examples/threadripper-matx/v0.3`'s BIOS flash U4 with its clock and data
pins connected to nothing, and `examples/snapdragon-dev-board/v0.2`'s USB-C TX1 pair with P and N exchanged
(allowed by USB 3.2, section 6.4.2; its TX2 pair is straight, so nobody chose it).
Cost: the reader's trust in the examples; no board was built.
Root cause: The gates hold what KiCad's ERC knows, a pin's electrical type, and what a designer declared.
Nobody declares that TX goes to RX.
Process: P4, the step below.

## PROCESSES.md, P4, a step before the route

Run `workcenter erc <project> --strict` before the route. Each `swapped-signals` line is answered by the
design or by a statement that names a datasheet's page or a firmware file, never by a statement alone.
A check that reads pins holds a new chip by a table in `rules/signals/signals.json` with its page.

## STATUS.md, the test counts

`tests/test_signals.py` (62 tests): 49 with no engine, 13 that run kicad-cli. Fixtures: `pass-signals` and
10 `fail-signals-*`. Tool: `tools/signals.py`. Rule data: `rules/signals/signals.json`.

## DEVLOG.md

2026-12-24: the ERC gate judges where signals go. Sweep of the 17 boards of the examples' newest versions
and the 50 fixtures with a schematic: 1 failure (threadripper-matx U4, true), 2 boards with pins to state
(ring-mouse radio, with its 2 pull-ups on the motion tile, and universal-controller's PIO USB port, after the tables of the ESP32-C6
and the RP2040 went in), no false alarm left. False alarms met and closed on the way: `SCLK` read as SCL,
an ADC with 8 channels taken for a controller, a level shifter's pins asked for a function, an SD card's
CMD read as SPI alone, and an LVDS termination resistor read as a series part.
