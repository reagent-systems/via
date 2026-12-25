# Pending: what the shared documents need for the check `footprint-drawing`

For the integrator. Each heading names a document; delete this file once its text stands there.

## .claude/skills/ratings/SKILL.md and ee-agent-kit/skills/ratings/SKILL.md: a new section "A package drawing"

The gate's `not judged` line names this section by its title.

The DRC gate holds each part's pads to its maker's package drawing (`tools/landpattern.py`; ids of lines:
`footprint-drawing`). For each line:

| The line says | Do |
|---|---|
| `<part number> does not fit the footprint <name>` | Open the drawing the line names. Give the part the footprint drawn for that package, or order the part in the package the footprint is for. Never edit the pads by hand. Generate the board again. |
| `the footprint <name> is not what it says` | The pads are not those of the package in the name. Take KiCad's own footprint, or rename yours to what it is. |
| `no part number` | Write the part's row in `parts.csv`: Value, Footprint, MPN. |
| `no package drawing of <part number>` | Write `library/packages/<maker>-<package>.json`, below. |
| `its parts.csv row says copper` | Supplier `none` is for copper alone. Write the part number. |

An entry whose datasheet names a package Via holds (the ids in `rules/footprint-drawing.json`):

```json
{"uses": "ti-dbv0005a", "orders": ["TLV9061IDBV?"], "page": "<page>",
 "source": {"document": "TLV9061 datasheet, SBOS839N", "revision": "July 2026",
            "url": "https://www.ti.com/lit/ds/symlink/tlv9061.pdf", "sha256": "<64 hex digits>",
            "read": "<date>", "second_reader": "no"}}
```

`page` is the page of the ordering table that gives the part number its package. For another package, in place
of `uses`: `drawing` (its name), `page`, `style`, and 1 shape, every size in mm as the drawing prints it, 1
number or `[least, greatest]`, seen from above with x to the right and y down:

- `two`: `length`, `width`, `terminal` (left out where the sheet gives none).
- `dual`: `left` and `right` (lead numbers from the top down, `null` for a gap), `pitch`, `span` (over the
  leads), `foot`, `width`.
- `quad`: `count`, `pitch`, `span`, `foot`, `width`. Lead 1 is the top one on the left; they run against the clock.
- `leads`: each lead's `number`, `at`, `size`, and `out`, its direction away from the body.
- `row`: `pitch`, `pin` and `rows` of a header, with style `through-hole`; `#` in an order stands for its pins a row.

`under` lists the exposed pads: `number` (the symbol's), `size`, `at`. Many drawings show the bottom: turn them
over first. `style` is the joint of ECSS-Q-ST-70-61C: `chip`, `bottom`, `l-inward`, `plane`, `flat-lead`,
`no-lead`, `gull-wing`. `land` is the maker's own land pattern (`page`, `pads`), with `tolerance` only where the
drawing states one: the pads are then held to it. Have the entry read a second time, as a part's facts.

## ee-agent-kit/docs/CONFIGURATION.md

- `parts.csv`, else the nearest `parts/catalog.csv` above, is now read by `drc`, `gates` and `check` too.
- `library/packages/*.json`, in the project's folder or a folder above: the keys in the section above.
- `rules/footprint-drawing.json`: `joints` (the standard's limits, each with table and page) and `packages`.

## WORKCENTER.md and AGENTS.md

- WORKCENTER.md, the DRC gate: "and holds every part's pads to its maker's package drawing (`footprint-drawing`)".
- AGENTS.md invariant 14, the list of modules with the standard library only: `tools/landpattern.py`.
- rules/README.md: `footprint-drawing.json` holds package drawings and the joint limits.

## .claude/skills/procurement/SKILL.md

"Via reads no package drawing: check the land pattern yourself" stays true for `Alternates` alone: the gate
judges the row's own part number.

## ee-agent-kit/MISTAKES.md and PROCESSES.md

Entry: "Parts stood on footprints of another package with every gate GREEN". What happened: the block fixtures put
Bourns SRN2010TA on `L_0805_2012Metric` (a comment called it the nearest KiCad has) and Vishay SMF5V0A on
`D_SOD-123F`; KiCad's library holds `L_Wuerth_MAPI-2010` and `D_SMF`, which fit. Root cause: a footprint was chosen by
the name of its size, and nothing held it to the drawing. Step to add where parts are chosen (P27): before a part is
placed, hold its footprint to the package drawing of its datasheet; the DRC gate's `packages` counts say it was done.

Entry: "A `pkill -f` by a board's name stopped other helpers' runs". What happened: this check's builder stopped its
own route by a pattern that also matched other helpers' routes of the same fixture. Step to add for helpers on 1
machine: stop a run by the pid it was started with, never by a pattern.

## ee-agent-kit/STATUS.md

New row, "Pads held to the maker's package drawing": `tests/test_landpattern.py` (32 tests), 4 fixtures.
Open: ball grid arrays, 2-sided odd bodies and most connectors have no drawing in Via and are `not judged`.

`tests/test_references.py` pins the count of documents the rules name. This check alone adds 29 documents in 1
file (91 in 45 to 120 in 46). When another branch adds a rule file too, add both, and hold the sum to what
`workcenter references rules` prints.

## site/index.html

`tests/test_docs.py::test_every_run_a_document_shows_is_what_the_command_prints` is red on this branch until the
run of `workcenter gates examples/fire-alarm-communicator/v0.1` on the page shows the DRC gate's new last line,
before `RATINGS not asked for`. This branch was not to touch `site/`:

```
       - warning: footprint-drawing: not judged: C1, C9, D1, D2, D3, D4, D5, D6 and 31 more: no part number: write its row in parts.csv (Value, Footprint, MPN)
```

## What stays by hand

`tests/boards/ratings_node.py` still names `L_0805_2012Metric` for SRN2010TA. Its fixtures are schematics with no
board, so no gate judges it. Its comment is wrong.
