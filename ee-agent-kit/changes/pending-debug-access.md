# Pending document text of the check `debug-access`

For the integrator: each section below goes into the document its heading names. Delete this file then
(`tools/ci/changes.py check` refuses its name until it is gone).

## `.claude/skills/board-gates/SKILL.md` and its copy in `ee-agent-kit/skills/`

A new section, "Way in and probes (`debug-access`)":

The DRC gate also asks whether the built board can be programmed, debugged and probed
(`tools/debugaccess.py`). A board with no programmable part and no hidden rail gets no line.

1. Give each programmable part 1 whole way in, at a connector or bare test pads
   (`Connector:TestPoint` with a `TestPoint:TestPoint_Pad_*` footprint). `blocks.swd` draws the 10-pin
   debug header with its pads.

   | Part | What must reach the tool |
   |---|---|
   | STM32 | SWDIO (PA13), SWCLK (PA14), NRST, VDD, ground |
   | RP2040, RP2350 | SWDIO, SWCLK, ground; or USB D+, D- and QSPI_SS on a button or a pad |
   | ESP32 | TXD0, RXD0, ground, and the boot pin GPIO0 on a button or a pad |
   | ESP32-S3, -C3, -C6 | the same with their boot pin (GPIO0, GPIO9, GPIO9), or USB D+, D- and the boot pin |
   | SAM D21 | SWDIO (PA31), SWCLK (PA30), RESET, VDD, ground |
   | MSP430 with Spy-Bi-Wire | SBWTDIO, SBWTCK, VCC, ground; at most 2.2 nF on SBWTDIO |
   | PIC | PGD, PGC, MCLR, VDD, ground; no capacitor on the 3, no diode or pull on PGD and PGC |
   | AVR | ISP: MOSI, MISO, SCK, RESET, VCC, ground. UPDI: UPDI, VCC, ground. PDI: PDI_DATA, RESET, VCC, ground |
   | another part with SWDIO and SWCLK, or with TMS, TCK, TDI and TDO | those, its supply, ground, its reset pin |

2. Hang nothing on a debug line: no capacitor, no other part's output without a series resistor.
3. Give each supply rail and the ground a place a probe reaches: a test pad, a connector, a plated hole, a
   2-pin part's pad or a leg of a leaded package. A rail between 2 leadless packages needs a test pad.
4. Read each line `debug-access: ...`: it names the part, the pin, the net, the place in mm, the document
   and the fix. Where the line asks for a statement, write `debug.json` beside the board (CONFIGURATION.md)
   and never one that is not so: a part named for a known family cannot be called `not_programmable`.
5. A line `goes to U1 alone` means another microcontroller holds the only wires. Bring them to pads, or
   write the firmware that hands the program on and name its file in `host`.

Row for "Common violations": `debug-access: ...` | the signal the line names reaches no tool, is loaded, or
a rail has no place to probe | bring the net to a connector or a test pad, take off the load, route again.

`.claude/skills/board-design/SKILL.md`, the step that places parts: "Put a debug header or test pads down
with the microcontroller, before the route."

## `ee-agent-kit/docs/CONFIGURATION.md`

A new section, "`debug.json` (a board's, for the DRC gate's `debug-access`)". The file is asked only where a
line of the gate asks for it. Another key, or a statement with no reason, fails the gate.

| Key | Type | Default | Use |
|---|---|---|---|
| `pins` | `{"U7": {"document": "<document, page>", "signals": {"SWIM": "3", "GND": "2", "VDD": "1"}}}` | none | The programming pins, by pad number, of a part `rules/debug-access.json` has no family for, or the other way in of one it knows by its SWD or JTAG pins alone. The ground and 1 signal at least; each signal is held to a connector or a bare test pad. A signal whose name the symbol gives to another pin, and a ground pin on no ground net, fail. |
| `host` | `{"U3": {"part": "U1", "why": "<firmware file and function>"}}` | none | U1's firmware programs U3. U1 needs a whole way in, and each signal of U3 ends at a tool or at U1. |
| `not_programmable` | `{"U4": "<what it is, and where its document says so>"}` | none | A part whose pins look like ports and that takes no program. Refused for a known family. |
| `through` | `{"U9": "<why its path is closed with no firmware running>"}` | none | A switch or a multiplexer a signal passes. Refused for a programmable part, a connector, a test pad and a capacitor. |
| `probe` | list of net names | `[]` | Signals a first board is probed on: each is held to a connector or a bare test pad. |

A new section, "`rules/debug-access.json` (for the DRC gate's `debug-access`)": `families` (how a part is
found: `names`, `pins`; its `ways`: `signals`, `supply`, `document`, `where`), `series` (the most series
resistance each document shows, by role), `driven`, and `looks_programmable`. Each `document` is an id of
`rules/references/index.json`.

## `WORKCENTER.md`

In what a project gets from the DRC gate: "Each programmable part has a way in for its tool, and each rail a
place to probe (`debug-access`); `debug.json` states what the files cannot say."

## `ee-agent-kit/AGENTS.md`

Invariant 14's list of standard-library tools gains `tools/debugaccess.py`.

## `ee-agent-kit/MISTAKES.md`

Entry 1, "No gate asked how a board is programmed". What happened: the examples were GREEN while
fire-alarm-communicator v0.1's ESP32-S3 (U5) had its boot pin IO0 on the pull-up R14 alone and its UART0
open, and no document named the BG95 modem's way in; fan-bulb v0.1's ESP32-S3 (U2) and universal-controller
v0.3's ESP32 (U3) can be programmed only through another microcontroller, and no firmware there does it.
Cost: a first board of the fire alarm could not be flashed with its boot pin as drawn.
Root cause: the gates held what a design declared; nobody declares that a chip must be programmed. Process:
P16 (a pin plan), with this step added: "Name each programmable part's way in: the interface, its pins, the
boot pin, and the connector or pads each reaches. `workcenter drc` holds it (`debug-access`)."

Entry 2, "The check's code and tests went in by heredocs and replace scripts", the slip of M370, M373 and
M375, in a session where the hook does not load: `tools/debugaccess.py`, `tests/test_debugaccess.py` and the
fixtures' first text. One replace script broke a string in 2, which left the end of each failure line out; a
read of the file found it. Process: P9.

Entry 3, "The check was written before its tests". The tests were written after the first run of the module
on the examples, and failed on 5 faults of it before the fixtures were there. A later round wrote its tests
first, and 8 failed: a resistor called J2, a capacitor called P3 and a crystal called X1 passed for
connectors, `through` on the microcontroller itself joined all its pins, and a stated pin was not held to
its symbol. Process: P18.

## `ee-agent-kit/STATUS.md`

A row "Way in and probes | `tools/debugaccess.py`, `rules/debug-access.json`, the 6 fixtures `*-debug-*` |
`tests/test_debugaccess.py` (73 tests)". The reference library's row: 18 more entries, 11 held by
their SHA256 (4 datasheets, 6 application notes, 1 user's guide) and 7 web pages of Espressif held by their
values. `tests/boards/README.md`, `README.md` and the reference README's table
have their rows already.

`tests/test_references.py` pins the count of documents the rules name: this branch adds 20 (91 to 111) and
1 file (45 to 46). Another check's rule file adds its own; add the numbers up when the branches meet.

## `ee-agent-kit/DEVLOG.md`

"The DRC gate asks how each programmable part is programmed. Read from the board and the schematic with
nothing to declare; found by pin names, so a renamed part does not hide. On the examples: 1 true fault that
fails, 2 parts reached only through another chip, 1 modem and 1 processor module nobody stated."
