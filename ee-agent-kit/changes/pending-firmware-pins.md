# Pending documents of the check `firmware-pins`

For the integrator. Each part goes into the file its heading names; then this file is deleted.
`tools/ci/changes.py check` refuses this file's name until then. The change line is in
`2026-12-24-firmware-pins.md`.

## Merge notes

- `tools/workcenter`: 1 hook, in `gate_erc`, between `# firmware-pins:` and `# firmware-pins: end`. Other
  checks hook into the same lines. `failures` and `warnings` are lists to join, not to overwrite, and
  `counts["warning"]` grows by each check's warnings.
- `tools/guide.py`: 2 hints (`^erc: firmware pins: `), the `not judged` one first, and 3 lines in `inputs_of`,
  so a changed firmware makes a gates report stale. The hints name `rules/firmware/README.md`, "What the
  check asks"; they may name the board-gates skill once the section below is in it.
- `rules/references/index.json`: the glob `rules/firmware/*.json` and 3 datasheets. The count in
  `tests/test_references.py` rises by 3 named and 3 files for this check.
- A decision for the owner: the ESP32-S3's table was written (commit d143cdd, `rules/firmware/esp32-s3.json`)
  and taken out. Its datasheet, by the same SHA256, is tracked in `examples/fan-bulb/library/espressif/`, and
  `test_the_repository_holds_no_document_the_index_names` refuses an index entry for a document the repository
  holds. Until that file leaves the example, the functions of an ESP32-S3 are `not judged`.
- `tests/boards/pass-block-mcu` got a `firmware-pins.json`, written by `block_mcu.py`.
- `verify/shards.csv` gives `tests/test_firmwarepins.py` 45 s, an estimate: alone it took 419 s of wall time
  and 18 s of processor time of its own, at a load over 70. The next whole run's table replaces it.
- A project that holds a microcontroller and reached `--strict` GREEN before is red now until it has a pin
  map or a `firmware-pins.json`. Of the examples: snapdragon-dev-board, fan-bulb's brain,
  universal-controller, ring-mouse's radio, threadripper-matx and fire-alarm-communicator. Their recorded
  gate reports (`docs/gates.md`) lack the new warning until they are written again.

## board-gates SKILL.md: a section "The firmware's pins", and a row of "Common violations"

| ERC | `firmware pins: ...` | The firmware's pin map and the schematic differ. "The firmware's pins". |

ERC reads the firmware's pin map and the netlist, and holds each to the other.

1. Write 1 name for each net wired to a GPIO, in `firmware/pins.h`: the net's own name, with PIN before or
   after it. `#define PIN_LED 5` for net LED on GPIO5; `#define LED_Pin GPIO_PIN_5` with
   `#define LED_GPIO_Port GPIOA` for net LED on PA5.
2. Run `workcenter erc <project>` and act on the first line of `firmware pins:`.

| The line says | Do |
|---|---|
| `which carries net X; net Y is on PA5, pin 12` | Decide which is right by the pin plan in the README. Write that pin in the firmware, or move the net in the design file. |
| `2 signals on U1 pin 12` | Give 1 of the 2 names the pin that carries its net. |
| `has no PC6` | The package lacks that GPIO. Read the pin on the schematic. |
| `has no UART1 TX ... is on GPIO4, GPIO8` | Move the net to a pin the line names, in the design file and in the firmware. |
| `is an input only` | Move the net to a pin that can drive. |
| `is an output on net X too` | 2 outputs on 1 net: read the pin, or change over the 2 nets (TX to RX). |
| `the firmware names no signal there` | Add the name to the map. A net the firmware never touches goes under `unused` with the reason. |
| `no net on U1 is called PIN_X` | Check the pin first. Only when the 2 are 1 signal, state it under `nets`. |
| `on the symbol and ... on the TSSOP20 package` | The symbol is wrong. Take the maker's. |
| `not judged: what the firmware does with ...` | Write each pin's use under `use`. |
| `not judged: Via has no table` | Write the part's table from its datasheet, `rules/firmware/README.md`. |
| `not judged: ... is a microcontroller and its firmware ...` | Write the map. `no_firmware` is for a part that ships without one of this project's. |

Never state a net under `nets` to silence a line before the pin was read on the schematic.

## board-design SKILL.md, after the step that places the microcontroller

Write `firmware/pins.h` in the same change as the microcontroller's `nets`, 1 name a net. ERC holds the 2
together from then on.

## WORKCENTER.md

In the gates table, the row of ERC, the pass column adds: `the firmware's pin map is the schematic's
(firmware pins): 0 fail`.

After the paragraph on ERC: on a board with a microcontroller, ERC finds the firmware in `firmware/`, `fw/` or
`src/` (else `firmware/` or `fw/` beside the project), reads the pins it names, and fails each difference
from the netlist. The summary adds `firmware pins: N names, M fail, K not judged`, and says nothing on a board
with no microcontroller. Optional: `firmware-pins.json` beside the schematic.

## docs/CONFIGURATION.md: a section `firmware-pins.json` (beside a schematic, for `workcenter erc` and `gates`)

An object by the microcontroller's reference; each value an object of these keys.

| Key | Values | Default | Effect |
|---|---|---|---|
| `map` | a list of files | every source of the firmware folder | The files that hold this part's pin map. Needed with 2 microcontrollers. A header no source includes fails. |
| `nets` | `{name: net}` | the net of the same name | A name whose net is called otherwise. Fails where the schematic has a net of the name's own. |
| `use` | `{name: in, out, inout or a function}` | read from the sources' calls and the name | What the pin does. Fails where a call says otherwise. |
| `unused` | `{net: reason}` | none | A wired net the firmware never touches. Fails where the firmware names it. |
| `table` | a file | the tables in `rules/firmware/` | The maker's pin table of a part Via has none of. |
| `no_firmware` | a reason | none | The part has no firmware here. Stands alone; fails where the project's firmware names pins and no other part runs it. |

In the row of `--strict`: for erc and gates, a line `firmware pins: not judged`.

## ARCHITECTURE.md

`tools/firmwarepins.py`: the firmware's pin map against the netlist, a part of the ERC gate. Standard library
only. AGENTS.md invariant 14 may name it beside the others.

## MISTAKES.md: 2 entries (give them the next numbers)

### 2026-12-24 — A pin plan was a table in a README, and nothing held the firmware to the board

What happened: Via read the schematic, the board and the decks, and never the firmware. P16 asks for a pin
plan and for "the firmware's pin set-up from the same table"; no command compared them. A board whose
firmware had the LED and the button on each other's pin was GREEN with `--strict`, ERC with 0 errors and 0
warnings: `tests/boards/fail-firmware-net` and 5 more, run with the tools of 6a2e60e. In no example with a
microcontroller does the firmware name 1 pin.
Cost: none known; no such board was ordered.
Root cause: the gates check what a designer declared, and P16 was a step a person reads. Now
`tools/firmwarepins.py` compares the 2 in the ERC gate.
Process: P16 (the step below)

### 2026-12-24 — The check's tests and fixtures went in through heredocs and replace scripts

What happened: `tests/test_firmwarepins.py`, `tests/boards/firmware_node.py`, the 8 fixtures' design files and
their firmware were written through heredocs and then changed through `python3 - <<'E'` replace scripts and
`sed -i`, against P9 steps 5 and 7. The hook that refuses it does not load in a session with several
repositories. The scripts checked their anchors; the `sed` edits did not.
Cost: none found; recorded because the rule says every slip is.
Root cause: P9 was read after the first edits, not before. From then on tests went through the Edit tool.
Process: P9

## PROCESSES.md: P16, step 4, in place of "Write the firmware's pin set-up from the same table and build it."

4. Write the firmware's pin map from the same table, 1 name to a net, and build it. Run `workcenter erc`: its
   `firmware pins` lines hold the map to the netlist and each function to the maker's table. A part with
   no table in `rules/firmware/` gets one from its datasheet first.

P16's "Done when" adds: `workcenter erc --strict` prints `0 fail, 0 not judged` for `firmware pins`.

## STATUS.md

- A row: The firmware's pins (`workcenter erc`): `tools/firmwarepins.py`, `rules/firmware/` (3 parts).
  `tests/test_firmwarepins.py`: 64 tests, 9 of them with kicad-cli. Read the count again when merging.
- Fixtures: `pass-firmware-pins`, `fail-firmware-net`, `fail-firmware-twice`, `fail-firmware-package`,
  `fail-firmware-function`, `fail-firmware-drive`, `fail-firmware-unnamed`, `fail-firmware-none`, all from
  `tests/boards/firmware_node.py`.

## What the check cannot see (for the skill, or ROADMAP.md)

- A pin set by its registers or by a function of the project's own is `not judged` until `use` states it,
  and that statement is then taken as true: only a call of the Pico SDK, ESP-IDF, Arduino, STM32's HAL or
  MicroPython can contradict it.
- 2 names that are both stated to be 1 net are taken as 1 signal.
- `unused` and `no_firmware` take their reason as written.
- A part drawn on a symbol of its own with fewer than 9 GPIO names, and whose value, symbol and MPN name no
  part of `rules/firmware/`, is not known as a microcontroller. A firmware folder that names pins still
  fails there: "the schematic has no microcontroller it runs on".
- An Arduino board's own numbers (D5, A0, 13 on an ATmega) are not read: `not judged`.
- The package's pin numbers are held for the STM32G030 alone. The RP2040's pinout is a figure of its
  datasheet, and the ESP32s are mostly used as modules, whose numbers are in the modules' datasheets.
- 2 functions that need 1 shared resource (an EXTI line, a timer) are P16 step 3's, not this check's.
