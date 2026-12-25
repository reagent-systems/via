# Pending documents of check `antenna-keepout`

For the integrator. Each part below goes into the file its heading names; then this file is deleted.
`tools/ci/changes.py check` refuses this file's name until then. The ordinary change file is
`2026-12-24-antenna-keepout.md`.

## MISTAKES.md: 2 entries (give them the next numbers)

### 2026-12-24 — A ground plane under the antenna of a published example, and every gate GREEN

What happened: every version of `examples/ring-mouse` (v0.1 to v0.5) pours GND on In1.Cu under the
antenna of U1, an STM32WB5MMG; v0.1 on B.Cu too. ST's datasheet (DS13252 Rev 8, figure 4, page 11) draws
no copper there. `v0.5/radio/design.py` says "a ground plane cut away under the antenna" and draws a
rule area named `antenna` on 4 layers. The plane is there all the same: the code that cuts the pour's
polygon leaves it whole, and the rule area lets pours through. ERC and DRC passed. The same module's
ANT_IN and RF_OUT (pins 58 and 59) are tied to each other; section 6.1, page 10, asks for GND.
Cost: 5 published versions of a radio board whose antenna stands over a ground plane.
Root cause: 3 things. `Design.keepout()` writes `(copperpour allowed)`, as its docstring says, so KiCad's
DRC never compares a pour with it. `kicadgen._footprint_instance` drops the `(zone ...)` rule areas a
library footprint carries: KiCad's own footprint of this module holds the antenna's area, and the board
file made from it does not. And no gate asked where the copper is: the design file's comment was the
only claim. Now `tools/antennas.py` reads the filled copper of the board file and holds it to the
maker's drawing.
Process: P4 (the new step below)

### 2026-12-24 — The antenna check's code and tests were edited by replace scripts and heredocs

What happened: `tools/antennas.py`, `tests/test_antennas.py`, `tests/boards/antenna_board.py`, the 6
fixtures' `design.py` and the hook in `tools/workcenter` were first written through heredocs, and changed
through `python3 - <<'E'` replace scripts and `sed -i`, against P9 steps 5 and 7, where the hook that
refuses it does not load. Each replace script checked its anchors before it wrote; 2 `sed` edits did not.
Cost: none found; recorded because the rule says every slip is.
Root cause: P9 was not read before the first edit. From the point it was read, edits went through the
Edit and Write tools.
Process: P9

## PROCESSES.md: a step for P4

A claim in a design file's comment about where copper is not ("cut away under", "kept clear of") is
checked on the filled board file, by a gate or a test, before the board is called done. A rule area made
by `Design.keepout()` does not stop a pour: give the pour a polygon that ends there.

## STATUS.md

- `tests/test_antennas.py`: 73 tests; 12 use kicad-cli (the DRC gate on the 6 fixtures, and each fixture
  against its design file). Read the count again when merging.
- Fixtures: `pass-antenna-module`, `fail-antenna-module`, `fail-antenna-part`, `pass-antenna-chip`,
  `fail-antenna-chip`, `fail-antenna-feed`, all from `tests/boards/antenna_board.py`.

- `tests/test_references_pages.py` names every web page of the index: 5 pages of Espressif's guides joined
  it. Another check that adds a page meets this list on the merge: keep both.
- `rules/references/index.json`: 14 entries joined (9 held, 5 web pages) and 1 value of JLCPCB's page.
  `tests/test_references.py` counts the documents the rules name: 91 to 106, in 45 to 46 files. Every
  check that adds a rule file moves this count: work it out again on the merge.
- The ESP32-C6-MINI-1's own datasheet is not in the index: `examples/fan-bulb/library/espressif/` tracks
  the PDF, and `test_the_repository_holds_no_document_the_index_names` refuses a document that is in both.
  The entry cites the ESP32-C3-MINI-1's datasheet, whose figure has the same body and pads. For the owner:
  the index's rule says the makers' terms forbid a copy, and the examples' libraries hold copies.

## rules/references/README.md: rows of the table

| Id | Kind | Number | Revision |
|---|---|---|---|
| `espressif-esp32-wroom-32e` | datasheet | ESP32-WROOM-32E | Version 2.1 |
| `espressif-esp32-s3-wroom-1` | datasheet | ESP32-S3-WROOM-1 | Version 1.8 |
| `espressif-esp32-c3-wroom-02` | datasheet | ESP32-C3-WROOM-02 | Version 1.7 |
| `espressif-esp32-c3-mini-1` | datasheet | ESP32-C3-MINI-1 | Version 2.3 |
| `espressif-esp32-s2-mini-1` | datasheet | ESP32-S2-MINI-1 | Version 1.6 |
| `espressif-esp32-s3-mini-1` | datasheet | ESP32-S3-MINI-1 | Version 1.7 |
| `st-ds13252` | datasheet | DS13252 (STM32WB5MMG) | Rev 8, June 2025 |
| `quectel-bg95-hardware-design` | user's guide | BG95 Series Hardware Design | Version 1.3, 2021-01-08 |
| `johanson-2450at18a100` | datasheet | 2450AT18A100E-AEC | 12/22/2017, Ver 1.0 |
| `espressif-guide-esp32`, `-esp32s2`, `-esp32s3`, `-esp32c3`, `-esp32c6` | web page | Hardware Design Guidelines, PCB Layout Design | 2 values read on 2026-12-24 |

## WORKCENTER.md: the DRC gate, after the paragraph on the legend

Every antenna on the board is judged with the DRC (`tools/antennas.py`). `rules/antennas/parts.json` holds
what each maker draws: the room kept clear of copper on every layer, of parts and holes and, where the
maker says so, of board material; the pins it wants at ground or open; the feed's impedance and its
matching network. The summary ends `antennas (<count>): N fail, M not judged` on a board that has one, and
says nothing on a board that has none. A radio part with no entry is not judged, and with `--strict` that
fails the gate: the project states it in `antennas.json`.

## CONFIGURATION.md: a project file

| File | Key | What it says |
|---|---|---|
| `antennas.json` | `antennas.<reference>.antenna` | the antenna's box `[x1, y1, x2, y2]` in mm, in the footprint's own frame; with `net`, on the board |
| | `.clear` | the mm the maker keeps clear round it: 1 number, or `left`, `right`, `front`, `back` (front is the y1 side) |
| | `.keeps_out` | `copper`, and `parts` and `board` where the maker says so |
| | `.net` | an antenna drawn in copper: its own net, which may be in the area |
| | `.document`, `.where` | the maker's document, and the figure and page |
| | `no_antenna.<reference>.why`, `.document`, `.where` | a radio part that carries no antenna |

An entry of `rules/antennas/parts.json` and a footprint's own rule area are held whatever this file says.

## Skill `board-gates` (both copies): the DRC gate's rows

| Line | What to do |
|---|---|
| `fail antenna copper` | End that copper outside the 4 corners the line gives. For a pour, give `d.zone(...)` a `polygon` that stops there: `d.keepout(...)` does not stop a pour. |
| `fail antenna board` | Move the module until its antenna hangs over the board's edge, or cut the board away between the corners. |
| `fail antenna parts` | Move the part, the screw or the connector out of the corners. A battery and a metal housing are not on the board file: keep them out by the same distance yourself. |
| `fail antenna pin` | Put the pin on the net the line names. |
| `fail antenna matching` | Add the footprints of a pi network beside the antenna: 1 part in series (0 ohm until tuned), 1 to ground on each side of it. |
| `fail antenna impedance` | Change the track's width the way the line says, and run again. |
| `fail antenna connector` | Cut the plane of the next layer away under the connector's signal pad. |
| `not judged antenna` | Read the maker's keep-out drawing and state it in `antennas.json` with its document and page. |
| `not judged antenna impedance` | Ground is poured beside the feed: name the net in `fields.json` and run `workcenter fields`. |

## Skill `board-design` (both copies): placing a radio module

Place a module with an antenna first. Its antenna goes past the board's edge, near a corner, with no
board, copper, part or screw within the maker's distance (15 mm for Espressif's modules, in all
directions). The generator does not write the rule areas a library footprint carries, so the library's
own keep-out does not reach the board file. KiCad warns `silk_edge_clearance` where the module's outline
crosses the board's edge: the maker's placement gives that warning, and `--strict` fails on it.

## ROADMAP.md: candidates this work found

- `kicadgen` writes a footprint's own rule areas, and `Design.keepout()` takes `pours=True`. It changes
  the bytes of every generated board that has such a footprint, so it was left out here.
- `--strict` fails a module placed as its maker asks, on KiCad's `silk_edge_clearance` warning.
- Entries for more modules: each is a row of `rules/antennas/parts.json` from the datasheet's land pattern.
