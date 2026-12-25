---
name: Procurement
description: Turns a board's schematic into an orderable parts list - a real part, supplier number, price breaks and stock for every line, items off the board too - and totals the cost for a number of units.
---

# Procurement

A board is not buildable until every line of its BOM names a part someone
can order. This skill finds those parts, records them in a parts file, and
runs `workcenter procure` for the priced list and the totals.

## When

- A human asks what a board costs, for its parts list, or to order parts.
- A new version adds or swaps a part.
- A parts file's prices are older than 90 days (`procure` lists them).

## Inputs

1. The project: a schematic, and the README's notes on each part's ratings.
2. `workcenter procure` (`workcenter doctor` shows `kicad-cli`).
3. A parts file, `parts.csv`, kept with the project. Columns:

| Column | Holds |
|---|---|
| `Value` | The schematic's value, as the BOM groups it |
| `Footprint` | The schematic's footprint, library and name; empty for an item off the board |
| `Qty` | Off the board: how many per unit. On the board: optional; held to the count |
| `Manufacturer`, `MPN` | The part |
| `Supplier`, `SKU` | Where to buy it and its number there; `none` for a line that is copper on the board (a pad), nothing to buy |
| `Pack` | Order in multiples of this (a PCB fab's set of 3); empty is 1 |
| `Breaks` | Price breaks as the page shows them, `1:0.10 10:0.021 100:0.0097`, USD per unit |
| `Stock`, `Checked`, `URL` | Stock on the page (0 when it says out of stock), the date read, the page |
| `Note` | Rating, packaging, backorder date, why this part |
| `Alternates` | Optional: the part numbers of second sources for the line, with a space or `;` between them (`workcenter stock`) |

## Steps

1. Run `workcenter procure <project> --parts parts.csv --boards 1,10`. With an
   empty parts file it lists every BOM line under "Not in the parts files":
   that is the list to fill.
2. For each line, choose the part before looking it up (P25 step 3): one part
   per value and footprint that meets the strictest use on every board that
   names it, read from the design's notes (a 4.7 µF on a 5 V input needs
   10 V; a shunt rated for the heater's current).
3. Look it up the sanctioned way (P25): the supplier's API with the user's
   own credentials, or its product page with the fetch tool where robots.txt
   allows it (Digi-Key allows Claude-User). Find the page by search; confirm
   the manufacturer part number printed on it; read the cut tape or bulk
   packaging's breaks and stock. A plain script that gets a 403 has been
   refused: never retry it disguised.
4. Write the row as the page shows it, with the date and URL. Out of stock
   stays 0, its expected date in the note. A part the supplier does not
   carry gets the supplier that does (LCSC for many Chinese parts), or no
   price and a note saying where it was looked for. Never a part with
   another footprint in place of the designed one.
5. Items off the board are rows with no footprint and a `Qty` per unit: the
   cell, connectors and cartridges the schematic does not carry, the bare
   boards (a fab's published price per area, `Pack` 3 for sets of three),
   tape, vents. Copper the BOM lists (wire pads, joint pads) is `Supplier`
   `none`.
6. Run `procure` again and read `build/procure/parts.md`: the lines, the
   cheapest order per line, the totals per supplier, and the lists "Not
   priced", "Short of stock" and "Prices to check again".
7. Keep `parts.csv` with the project and copy `parts.md` where the project
   keeps its documents; the report names the totals and every line in the
   three lists.

## The parts list is held by EXPORT

`workcenter gates` reads the project's parts files and fails a line that contradicts the design. Each
`bom:` line ends with the step that fixes it.

1. Give each fitted part 1 row, found by the schematic's Value and Footprint, with the maker's whole
   part number: `CRCW060310K0FKEA`, not `CRCW060310K0FK`.
2. Write the voltage and the tolerance the circuit needs in the Value (`100n 25V`, `10k 1%`). The gate
   holds the number to them.
3. A part not fitted is marked DNP in the schematic and on the board, never by the word `DNP` in its Value.
4. Copper that is no part (a wire pad, a joint of 2 boards) has the Supplier `none` or is excluded from
   the BOM, and its footprint has `exclude_from_pos_files`.
5. The parts files are those `bom.json` names (`{"parts": ["../parts/catalog.csv"]}`, paths from the
   project's folder), else `parts.csv` beside the board, else the repository's `parts/version/<id>.csv`
   and `parts/catalog.csv`. Every check that asks a part's number reads the same files: EXPORT,
   `lifecycle`, the crystal's and the antenna's.
6. `nothing Via holds gives the package of X`: read the maker's document, then state it in `bom.json`:
   `{"packages": {"X": {"package": "0603", "document": "<number>, page <n>", "value": "100n 16V 10%"}}}`.
   `package` is a chip's imperial size or words of the footprint's name. `value` is for a resistor, a
   capacitor or an inductor. A number a rule reads is never overruled by it.
7. Hand an assembler `build/fab/parts-list.csv` and `build/fab/placement.csv`. Compare the rotations in
   the assembler's own preview: KiCad's angle is counter-clockwise, as JLCPCB asks, but no assembler
   publishes the zero angle of each package, so Via does not judge it.

A part with no number, and a number nothing reads, is `not judged`: 1 warning, a failure with `--strict`.

## Stock before routing

A part no supplier has costs a line of the design file before the route and
a routed board after it. Read the stock while the part is still cheap to
change.

1. Give each BOM line its part number in `parts.csv`. `stock` asks for
   nothing else of a row.
2. No key is needed. With none, `stock` asks 4 sources: `pcbparts`
   (pcbparts.dev's daily list of JLCPCB's parts library: the C-number and
   the class), `jlcparts` (the jlcparts index, which finds a C-number
   pcbparts.dev did not give), `jlcpcb` (JLCPCB's own count: every line
   with a C-number on a board of 100 lines or fewer, the thin lines above
   that) and `pcbparts-mouser` (Mouser, for a part JLCPCB lacks, 10 a
   run). The board's maker part numbers go to pcbparts.dev; `--sources
   jlcpcb` keeps them back, and the jlcparts index finds the C-numbers. An
   official API is asked first where its key is set in the environment,
   never in a file (`ee-agent-kit/docs/CONFIGURATION.md`, "`workcenter
   stock`"): Digi-Key, Mouser, LCSC, Nexar.
3. Run `workcenter stock <project> --boards <N>`. JLCPCB is the assembler
   unless `--assembler none`. It asks each source in order until one has
   the quantity, and always reads JLCPCB's stock. It prints each line with
   the counts it read and writes `stock.json` in the project: each line,
   each source's
   answer as read (stock, price breaks, least order, lead time, lifecycle,
   supplier number), the time, and the verdict for each line.
4. Read the lines. `short`: a source answered and none has the quantity,
   or the only source that has it calls the part obsolete or not for new
   designs. `not judged`: every source failed; the line names each failure.
   A line that passes names its source, and whether JLCPCB has it (with its
   C-number, its class and both counts JLCPCB shows, in stock and for
   pre-sale) or buys it in. Each `line:` names the class: basic, preferred
   or extended. An Extended part is a warning: JLCPCB waives its feeder
   loading fee for Basic and Promotional Extended parts only, so take one
   of those where it does the job. A warning names a part that 1 source
   calls obsolete while another has it: read it before you keep the part.
   Mouser's `2500 On Order` is no stock. A `suggested:` line names a
   replacement Mouser offers: it is a candidate, and counts only once
   approved (step 6).
5. Take a part the assembler has first. For a short line, choose another
   part and change the design file and the parts row. Or name a second
   source in the row's `Alternates` column and run `stock` again.
6. An alternate counts only when it is approved. Write its facts from its
   datasheet (the `ratings` skill). Both facts entries must state the value
   (`ohms`, `farads`, `henries`, `hertz`) and agree in kind and pins. The
   alternate's `tolerance` must be no wider and its `dielectric` the same.
   Then `ratings` must hold with the alternate what it holds with the primary.
   An alternate with no facts is `not judged` and is never asked for.
   The alternate stands on the primary's row, so the row names 1 footprint
   for both. Via reads no package drawing: check the land pattern yourself.
   A line that passes by an alternate warns of it, and `--strict` fails on
   the warning until the checked alternate is the row's own part.
7. Keep `stock.json` with the project. `workcenter stock <project> --judge`
   and `workcenter gates` read it and ask no source. `--judge --boards N`
   judges the recorded numbers for another count of boards. A record older
   than 7 days judges nothing; before an order run `stock` again and use
   `--max-age 1`.
8. `workcenter gates` prints `STOCK held` or `STOCK not held: <why>` for a
   project with a `stock.json`. A stock that is not held is 1 warning, and
   `RED (stock not held)` with `--strict`. A record that said `STOCK HELD`
   and is only too old is a warning and never RED; one that recorded a
   short or an unjudged line stays RED with `--strict` at any age.
9. The record is the user's own, kept on their machine. Name each source
   as the source of its numbers where you quote them.

### A line no source could judge

The run ends with a work list: a `look up:` line for each such part, with
the pages to read, and 1 `hand back:` line with the command.

1. Take 15 lines at the most in 1 sitting.
2. Read the Digi-Key product page with the fetch tool: Digi-Key's
   robots.txt allows Claude-User. A JLCPCB, LCSC or Mouser page needs a
   real browser with the person's own logins.
3. Stop at a captcha or a login wall. Never disguise the client. Tell the
   person which lines are left.
4. Confirm the maker part number printed on the page. Read the stock count
   and the lifecycle word.
5. Hand it back: `workcenter stock <project> --seen <MPN> --at digikey
   --has <count> --url <URL> --by agent`. `--has yes` or `--has no` when the
   page shows no count. A person's reading is `--by person`.
6. The record keeps the count, the page, who read it and when. It expires
   with the record. A count that does not cover a larger `--boards` is not
   judged again, and the part is back on the work list.

JLCPCB's API with a key is not used: its documents open only to an account
JLCPCB approved. JLCPCB's own count comes from the keyless `jlcpcb` source
(step 2). The buy-in delay the line prints is
JLCPCB's Global Sourcing page's, read on 2026-12-10.

## A part's lifecycle

A part its maker has ended, or warns against for new designs, is not designed in. `stock` reads what a
seller says of its shelf; `workcenter lifecycle` reads what the maker says of the part.

1. Give each BOM line its part number in the parts file. An IC, a diode, a transistor, a relay or a
   crystal with no number is not judged.
2. Run `workcenter lifecycle <project>`. It asks nobody.
3. For each `no page of its maker is read` line, find the part's product page on the maker's own site.
   Run `workcenter lifecycle <project> --read <MPN> --url <page>`. When the page writes a shorter name
   than the order number, add `--names <the name as the page writes it>`. A datasheet's URL works too.
   For a series, `--read 'CRCW0603*' --names CRCW0603` covers each number that starts so.
4. The command asks the page once under Via's own name, reads the status, keeps the file beside
   `lifecycle.csv` and writes the row. A repository that may hold no maker's file takes `--no-keep`.
5. A refused page: a person downloads it, and `--file <page> --url <its address>` reads it. Never
   disguise the client. A seller's page is refused: its word is not the maker's.
6. `its maker says nrnd`, `last buy` or `obsolete`: take another part (PROCESSES.md P20). Change the
   design file and the parts file, then read the new part's page. No option accepts the old one.
7. `none stated` is a datasheet with no warning on its front page. It holds the part, and the line
   counts it apart from `active by the maker's word`. Read the product page where the maker has one.
8. A `risk:` line names the parts with no second source. Name one in `Alternates`, or say in the README
   why the board takes the risk.
9. Before an order run `workcenter lifecycle <project> --again`: it asks each row's page once more.
10. Done: `workcenter lifecycle <project> --strict` ends with `LIFECYCLE HELD`.

## A project kept as version folders

A repository of versions (`v0.1/`, `v0.2/`, ... with nested boards such as
`v0.2/display/`) keeps its parts in `parts/`: `catalog.csv` for every
version, `version/<id>.csv` for a part one version buys differently (read
first, so the archived versions keep theirs), and `offboard/<id>.csv` for
each version's items off the board, `<id>` being `v0.2` or `v0.2-display`.
The bare board's row has an MPN beginning `bare board` (no datasheet is
asked for it). `workcenter costs <repo>` prices every board of every
version, keeps the lists in `parts/lists/`, and writes the totals into every
file marked `<!-- workcenter costs -->` ... `<!-- /workcenter costs -->`:
mark each place the table stands, never copy it by hand (M97).

## A part's datasheet

A part chosen here also needs its datasheet in the project's library
(`PROCESSES.md` P27), before any board names it:

```sh
workcenter fetch <maker's URL> --to library/<maker>/<file> --mpn <MPN> --row
```

It asks the maker's site once under Via's own name, keeps the
file, and appends its `sources.csv` row with the SHA256 and today's date.
Fill `Revision` and `Dated` from the file itself; the command prints the
lines that may carry them. A refusal, or a body that is not the file, is
the site's answer: a person downloads the file and keeps it with
`workcenter fetch --file <file> --url <url> --to ... --mpn <MPN> --row`
(the `simulate` skill, "A part's file and its row", says what to do with
each line).

## Checks

- Every priced row has a URL and a date it was read; no price came from
  memory or a search snippet.
- Every BOM line is matched; `Supplier` `none` only for copper.
- The report says what the totals leave out: shipping, tax, assembly, and
  anything listed under "Not priced".
