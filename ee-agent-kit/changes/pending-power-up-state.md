# Pending documents of the power-up check (check id: power-up-state)

The integrator moves each part to its document and deletes this file: `tools/ci/changes.py check` refuses its
name while it stands here.

## .claude/skills/board-gates/SKILL.md and its copy: a section "Power-up states"

Then point `POWER_UP` in `tools/guide.py` at it and change the 1 assertion of
`tests/test_powerup.py::test_next_says_what_to_do_about_each_line`. It names `rules/README.md` until then.

> ### Power-up states
>
> KiCad's ERC knows whether a pin is connected. The ERC gate also works out the level each reset,
> boot-mode, strapping and enable pin takes before any program runs (`tools/powerup.py`), and holds it to
> the part's datasheet (`rules/power-up.json`). Do this when you place a part, before you draw its nets:
>
> 1. Open the datasheet's strapping table. Name each strapping pin and the level that starts the program.
>    Give an LED, a pull-up or a transistor's base another pin.
> 2. Give each enable a state with no program running: tie it to the input supply, or put a resistor from
>    it to the supply (on) or to ground (off). A microcontroller's pin holds nothing until its program runs.
> 3. Give each reset what its datasheet asks: an ESP32's EN takes a resistor to 3.3 V and a capacitor to
>    ground.
>
> | Line | Do |
> |---|---|
> | `R7 holds it high ..., and it must be low` | Move that part to another pin, or turn the pull round. |
> | `nothing holds it while the board powers up` | Add the resistor the line names. |
> | `keeps the part off, and nothing on the net can release it` | Tie the enable to the input supply. |
> | `is this part's own output` | Take the enable from the part's input, not its output. |
> | `divide a supply whose voltage nothing states` | State the net's volts in `ratings.json`. |
> | `not judged: ... this part is not in rules/power-up.json` | Read the datasheet. Hold the pin with a resistor, or write what it does open, with its page, in `power-up.json`. |
>
> Never write a level in `power-up.json` to pass. The board is measured against it all the same.

Row for "Common violations": `| ERC | power-up: ... | See "Power-up states". |`

## .claude/skills/board-design/SKILL.md and its copy, "Steps", 1 line

> Before you draw a microcontroller's or a regulator's nets, read board-gates, "Power-up states".

## ee-agent-kit/docs/CONFIGURATION.md: the project files

> | `power-up.json` | erc, gates, check, next | none | `{"pins": {"U1.EN": {...}}}`. `open` (`high` or `low`) with `document` and `where`: the level the part gives the pin with nothing on it. `level` with `why`: the level this project wants. `driven` (`J2.4`) with `level` and `why`: the pin on the same net that holds it. An entry that fits no pin fails the gate. |

`rules/power-up.json` joins the list of rule files. The ERC gate also reads `ratings.json` (the volts of a
net) and `parts.csv` (a part's number); neither is asked for.

## WORKCENTER.md: the ERC gate's row

> ERC also holds each reset, boot-mode, strapping and enable pin to the level its part's datasheet asks at
> power-up. A board that was GREEN can be RED, or RED under `--strict`, until each such pin has a state.

## ee-agent-kit/AGENTS.md (and CLAUDE.md): invariant 14 names the modules that use the standard library only

Add `tools/powerup.py`.

## ee-agent-kit/MISTAKES.md: 2 entries (take the next numbers)

> ## M<n> — 2026-12-24 — No gate asked what a pin stands at before the program runs
> What happened: A board with 10k from an ESP32's GPIO12 to 3.3 V, an LED on its boot pin, no resistor at its
> EN, a power switch's enable on a bare GPIO, or its regulator's EN on ground was GREEN at ERC: 0 errors, 0
> warnings on each of the 5 (`tests/boards/fail-power-up-*`). KiCad's ERC reads a pin's type. `ratings`
> holds a pin to its voltage limits, and each of these is inside them. In the published examples, the 14 power
> stages of threadripper-matx v0.3 have EN/FCCM open, which their datasheet says holds both FETs off.
> Cost: a published board that cannot start its power stages, found by a sweep and not by a gate.
> Root cause: The gates checked what a design declares; a strapping table is something nobody declares.
> Process: P2

> ## M<n+1> — 2026-12-24 — A replace script and heredocs wrote code and tests again
> What happened: Building the power-up check, tools/powerup.py, tests/test_powerup.py, tests/boards/power_up.py
> and the hooks in tools/workcenter, tools/guide.py and tools/quickloop.py went in through heredocs and replace
> scripts, the slip of M370, M373 and M375. 1 script stopped at an anchor the formatter had changed, before it
> wrote. The first run of the test file left its 9 engine tests out: `@engine` was written with no call, which
> pytest names in a warning alone.
> Cost: 2 runs more.
> Root cause: AGENTS.md's P9 was read after the first edit.
> Process: P9

## ee-agent-kit/PROCESSES.md: P2, 1 step

> A new part on a board: before its nets are drawn, its datasheet's strapping table, enable pin and reset pin
> are read, and each such pin has a level with no program running. A part `rules/power-up.json` lacks gets a
> family there, or an entry in the project's `power-up.json`, with the page.

## ee-agent-kit/STATUS.md: a row

> | Power-up states of reset, strap and enable pins | ✅ | `tools/powerup.py`, `rules/power-up.json` (33 families, 39 documents), hooked into the ERC gate. `tests/test_powerup.py` (80 tests, 9 with KiCad): the 7 `*-power-up*` fixtures, 1 fault in each of 6. |

The row of gates: `ERC` includes the power-up lines. `tests/test_references.py` counts 130 documents in 46
files with this pack alone; add this pack's 39 documents and 1 file to whatever the other checks bring. The same
for the set of web pages in `tests/test_references_pages.py` (6 pages).

`tests/test_references.py::test_the_repository_holds_no_document_the_index_names` fails when an example's
`library/` holds a PDF the index names by its SHA256. The examples hold their parts' datasheets (P27), so any
check that indexes 1 of them meets this. This pack met it twice (the LP5907 and ESP32-S3 datasheets) and cites
the LP5907-Q1 and ESP32-S3-WROOM-1 datasheets in their place. A new example's PDF can meet it again: the owner
decides whether the guard passes over `examples/*/library/`.

## ee-agent-kit/DEVLOG.md

> The ERC gate asks what each reset, strap and enable pin stands at before the program runs. The sweep of
> the examples' newest versions found 1 fault, in threadripper-matx v0.3, and 6 pins nothing judges.

## Examples the owner should look at (not changed here)

| Project | Line | Verdict |
|---|---|---|
| threadripper-matx v0.3 | Q1 to Q14 pin 11 (EN/FCCM) open: an internal resistor pulls it low, and both FETs are held off (SLPS669A, page 3) | true fault: RED at ERC now. The phases' controller is said to come later; until then the board does not start |
| snapdragon-dev-board v0.2 | U1 BOOT_SEL0#, BOOT_SEL1# open: the module's document states no pull, and the pins choose eMMC or UFS | not judged; true gap, ask the maker |
| snapdragon-dev-board v0.2 | U1 SYS_RST#: a button and a header, no pull | not judged; the document states no pull |
| snapdragon-dev-board v0.2 | U3 EN/UVLO: R34 and R35 from VBUS | not judged until `ratings.json` states VBUS |
| fire-alarm-communicator v0.1 | U3 (BG95-M1) RESET and USB_BOOT open | not judged; Quectel's hardware design was not reachable |
