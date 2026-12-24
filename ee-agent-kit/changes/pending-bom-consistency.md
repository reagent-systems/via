### Added
- EXPORT holds the parts list, the placement file, the schematic and the board to each other (`tools/bomcheck.py`, check id bom-consistency). A part number whose maker's document says another package, value, tolerance or voltage than the schematic's fails, as does a number cut short, a part fitted in 1 file and not in another, bare copper in the placement file, a wrong `Qty`, and a part not fitted whose absence leaves an input or a supply pin with no source. A part with no number, and a number nothing reads, is not judged: a warning, which `--strict` fails on. EXPORT writes `fab/parts-list.csv`, the list an assembler takes. `bom.json` names a parts file kept elsewhere and states the package of a number no rule reads.

### Fixed
- The microcontroller block's parts row buys `MSP430FR5720IRGER`: `MSP430FR5720IRGE` is no orderable number (SLASE35C, the package option addendum, page 100).

The rest of this file is for the integrator: it goes into the shared documents, and then this file is
renamed as the change file it is.

## Skill text: `procurement` (and 1 line in `board-gates`, "Common violations")

> **The parts list is held by EXPORT.** `workcenter gates` reads `parts.csv` beside the board and fails a
> line that contradicts the design. Each `bom:` line ends with the step that fixes it.
>
> 1. Give each fitted part 1 row, found by the schematic's Value and Footprint, with the maker's whole
>    part number: `CRCW060310K0FKEA`, not `CRCW060310K0FK`.
> 2. Write the voltage and the tolerance the circuit needs in the Value (`100n 25V`, `10k 1%`). The gate
>    holds the number to them.
> 3. A part not fitted is marked DNP in the schematic and on the board, never by the word `DNP` in its Value.
> 4. Copper that is no part (a wire pad, a joint of 2 boards) has the Supplier `none` or is excluded from
>    the BOM, and its footprint has `exclude_from_pos_files`.
> 5. A parts file outside the project's folder is named in `bom.json`: `{"parts": ["../parts/catalog.csv"]}`.
> 6. `nothing Via holds gives the package of X`: read the maker's document, then state it in `bom.json`:
>    `{"packages": {"X": {"package": "0603", "document": "<number>, page <n>", "value": "100n 16V 10%"}}}`.
>    `package` is a chip's imperial size or words of the footprint's name. `value` is for a resistor, a
>    capacitor or an inductor. A number a rule reads is never overruled by it.
> 7. Hand an assembler `build/fab/parts-list.csv` and `build/fab/placement.csv`. Compare the rotations in
>    the assembler's own preview: KiCad's angle is counter-clockwise, as JLCPCB asks, but no assembler
>    publishes the zero angle of each package, so Via does not judge it.
>
> board-gates row: `export: bom: ...` | the parts list, the placement file and the board disagree | do what the line's last words say

`Qty` in the skill's table is now: "Off the board: how many per unit. On the board: optional; held to the count".

## CONFIGURATION.md rows

| File | Key | Holds |
|---|---|---|
| `bom.json` | `parts` | The parts files, by paths from the project's folder; default `parts.csv` beside the board |
| `bom.json` | `packages.<MPN>` | `package` and `document`, and `value` for a passive part: what a number no rule reads says |
| `rules/bom/part-numbers.json` | `series` | How a maker's number says its package, value, tolerance and voltage, with the document |
| `rules/bom/assembly.json` | `requirements` | What JLCPCB and PCBWay ask of the list and the placement file |

## WORKCENTER.md

EXPORT also writes `build/fab/parts-list.csv` (Designator, Quantity, Comment, Footprint, Manufacturer,
Manufacturer Part Number, Supplier, Supplier Part Number), fitted parts alone, and reads the netlist.
`details.bom` of the gate's record is the check's 1-line count. An input newer than the gates' report now
includes `parts.csv` and `bom.json`.

## MISTAKES.md entry, with its process

**A board could be GREEN with a parts list that does not build it.** `gates` never read `parts.csv`. KiCad's
parity check calls a Value, a DNP mark or a BOM mark that differs between schematic and board a warning, and
says nothing of a fitted part left out of the placement file: a copy of `pass-block-i2c` with
U1 marked `exclude_from_pos_files` gave `0 errors, 0 warnings` on 2026-12-24. `procure`, which no gate
runs, matches rows and never reads the number: a 0402 number on a 0603 footprint passed.
Process: P25 (prices and part numbers), step to add: "Give each fitted part its row in `parts.csv`
before the gates. `gates --strict` fails while 1 part has no number, or a number nothing has read."

## rules/README.md, rules/references/README.md (README.md and tests/boards/README.md have their rows)

- rules/README.md: "`bom/` holds how makers' part numbers are read, and what assemblers ask of a parts list
  (`tools/bomcheck.py`)."
- references table: `sullins-11635` (the same entry as the branch `next` holds: keep 1), `yageo-rc-l`,
  `jlcpcb-bom-file`, `jlcpcb-cpl-file`, `pcbway-assembly-files`, each read on 2026-12-24 but the first. The glob
  `rules/bom/*.json` joined `rules`.
- fixtures, built by `tests/boards/bom_board.py`: `pass-bom` passes `--strict`; `fail-bom-package`, `-value`, `-rating`,
  `-number`, `-quantity`, `-unplaced`, `-unbought` and `-left-out` fail EXPORT, each on 1 line; `fail-bom-unlisted`
  is GREEN with 1 warning and fails `--strict`.
- `pass-rc-divider`, `fail-fab-sierra` and `pass-first-design` have a `parts.csv` now, and `pass-block-i2c`,
  `pass-block-i2c-2x`, `pass-block-ntc` and `pass-block-sensor` a `bom.json` and a `headers.csv`: strict runs of them
  are GREEN only with every part's number.

## Runs shown in documents

Each example shown on the site is GREEN with 1 warning more (no example holds a `parts.csv` or a `bom.json`
beside its board). `tests/test_docs.py` compares the shown runs of `site/` with new ones: write them again.

## STATUS.md

`tests/test_bomcheck.py`: 79 tests, of which 14 start kicad-cli.
tests/test_references.py holds 114 documents in 47 rule files; another branch that adds a rule file moves the count too.
