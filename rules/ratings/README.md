# Rating rule packs

A pack is 1 derating standard as data for `workcenter ratings`: the share of a part's rating that each
stress may reach, with the clause, the table and the page the number stands on. A project names its
pack in `ratings.json`, by its name; one that names none is held to `nasa-eee-inst-002`. No limit stands in the command's code, and a pack is never edited to pass.

| File | Document | Revision | Read | Second reader |
|---|---|---|---|---|
| `nasa-eee-inst-002.json` | NASA Goddard, EEE-INST-002 (NASA/TP-2003-212242), "Instructions for EEE Parts Selection, Screening, Qualification, and Derating" | May 2003, with Addendum 1 of April 2008 | 2026-11-17 | 2026-11-17 |
| `ecss-q-st-30-11c-rev2.json` | ECSS-Q-ST-30-11C Rev.2, "Space product assurance - Derating - EEE components" | 23 June 2021 | 2026-11-17 | 2026-11-17 |
| `commercial-rome-toolkit-1993-level-iii.json` | Rome Laboratory Reliability Engineer's Toolkit, table D1-2, Derating Level III | April 1993 | 2026-12-22 | no |

Each document is free to download. NASA's is written for parts on its Goddard flight projects, ECSS's for
parts approved for space. The toolkit is an engineer's guide of the U.S. Air Force's laboratory; its
least level is the one the commercial pack holds ("The commercial pack", below). Each pack's `document` holds the URL and the SHA256 of the file that was read.

## What a pack holds

```json
{
  "id": "capacitor.tantalum.voltage",
  "stress": "capacitor.voltage",
  "kinds": ["capacitor.tantalum"],
  "max": 0.50,
  "above": {"temperature": "ambient", "celsius": 70, "falls_to": 0.30, "at": 110},
  "where": "section C1, table 4, page 23 of 23, the row Tantalum, Solid, ..."
}
```

`stress` is 1 of the 32 the command computes (`STRESSES` in `tools/ratings.py`). The first 12 are
`capacitor.voltage`, `resistor.voltage`, `resistor.power`,
`diode.reverse`, `diode.forward_current`, `mosfet.drain_source`, `mosfet.gate_source`,
`mosfet.drain_current`, `fuse.current`, `ferrite.current`, `switch.current` and `rail.load` (a
regulator's output current). The current of a diode, a transistor, a fuse, a ferrite and a switch is
judged when the project states the current through the part.

`kinds` are the part kinds of the facts the rule covers: `capacitor` covers `capacitor.ceramic`. For
`rail.load` the kind is `ic.` and the part's family, so `ic.regulator` covers both kinds of regulator
and `ic` every part. The first rule of the file that covers a part is the one that holds it. A kind
that is no kind of the facts and no start of one is refused: its rule would hold nothing, and its parts
would be held to their own ratings.

`max` is the share of the rating. `above` makes the share fall in a line from `celsius` to `falls_to`
at `at`; past `at` the share is 0, since the document allows the part no further. The temperature is
the project's ambient. ECSS states its temperatures at the part's case: the command judges them at the
ambient all the same, the part's own heating not counted, and the report's notes say so. With no
ambient stated a rule is judged as under its `celsius`, and the notes say that too.

A stress with no rule in the pack is held to the part's own rating, and its line says so.

A share that depends on the part's own rating stands in `by_rating`, in place of `max`:

```json
{
  "id": "fuse.cartridge.current",
  "stress": "fuse.current",
  "kinds": ["fuse.cartridge"],
  "by_rating": [
    {"rated": [1, 1.5], "max": 0.45, "above": {"temperature": "case", "celsius": 25, "falls_to": 0.0, "at": 250}}
  ],
  "where": "section F3, table 4, page 6 of 7, ..."
}
```

Each row names the ratings it covers in `rated`, each above 0, in the stress's unit, its share in
`max`, and its own `above`, or the rule's. The rule's `above` is held to its form even when every row
has its own. A rating stands in 1 row; 2 ratings within 1e-9 of each other are 1 rating. A part whose
rating no row names is held to its own rating, 1.00: over it, the line fails; under it, the derating
is not judged, and the line says the pack names no share for that rating. A table that lists ratings
says nothing of the ratings between them.

A document that grants a kind no share, and asks the user to justify one, is a rule with
`"no_share": true` and no `above`. A part of that kind fails over its own rating; under it, the line
says the document grants no share for the kind, and is not judged.

A stress the document names no figure for may stand in the pack all the same, as a rule with
`"maker_limit": true` and no `above`. The part is then held at its maker's own limit, and its line says
`held at the maker's own limit; this pack adds no derating`. Its `where` names the pages that have no row
for it.

A rule holds 1 of `max`, `by_rating`, `no_share` and `maker_limit`. No share is above 1.

A rule of stress `part.temperature` holds no share. It holds `below_rating`, how many C under the greatest
temperature its maker rates the part at (`operating` in the facts) the board's greatest ambient may stand, or
`maker_limit`. The part's own heating above the ambient is not counted. Under a rule with a margin, a part whose
facts give no `operating` is not judged; a pack with no margin for it holds it to `operating` where the facts
give it, and the report's notes name the parts whose facts do not.

A resistor whose facts name a `wiper` is of the kind `resistor.variable`: a rule for it stands before the
rule for `resistor`.

A pack may hold `basis`: for whom it is, and which level or column of its document it takes.

## How each pack reads its document

NASA's document is written for hermetic parts of military styles, and Via's parts are
plastic and commercial. Where the document has a row for such parts the pack holds that row:

- A regulator's output current: table 4 of section M4, for plastic parts: 0.7 for a linear or
  mixed-signal part and 0.8 for a digital one. Section M3, for hermetic parts, has 0.8 for both.
- A resistor's power: the row "Others" of section R2's table 4, 0.5, for a part of no military style.
  Its note 4 takes the 2 temperatures from the maker and puts zero power half-way between them. The
  pack holds them for a chip resistor rated at 70 C that reaches zero power at 155 C: 112.5 C. The pack
  reads a part of other temperatures the same way, and a part whose power falls faster gives its maker's
  curve as `derating` in its facts: under every pack the limit is the least of the pack's share and the curve's.
- A diode and a transistor: table 4 of section S1. The section says it does not cover plastic parts,
  and the document has no other row for them.
- A tantalum capacitor: the row of the solid kind, 0.50 up to 70 C and 0.30 at 110 C, for every
  tantalum kind, with a line between the 2 points as note 3 draws it for the wet-slug row.

Not held from NASA's capacitor table: its greatest ambient temperatures for ceramic (110 C) and
film (85 C) parts, and its note 2, which asks military ceramic styles on under 10 V for a 100 V rating.

In the ECSS pack the 2 resistor rules are the chip table (6-30) of 8 resistor tables, and the film
capacitor rule is table 6-4 for a part rated above 100 C. Where a table adds "or the SEE safe
operating area, whichever is lower", the pack holds the factor alone.

## A junction's temperature

A rule of stress `junction.temperature` is read by the SIM gate, not by `workcenter ratings`
(`sim/thermal.json`, the `simulate` skill). It holds no share. It holds up to 3 limits, and the
junction may reach the least of them:

```json
{
  "id": "junction.ic.regulator",
  "stress": "junction.temperature",
  "kinds": ["ic.regulator"],
  "share": 0.70,
  "celsius": 85,
  "below_rating": 40,
  "where": "section M4, table 4, page 10 of 10, the column Linear/Mixed Signal and note 2"
}
```

`celsius` is a temperature, `share` a share of the part's greatest junction temperature in C, and
`below_rating` a margin under it. The part's greatest junction temperature is `junction_max` of its
facts: the absolute maximum rating, which ECSS names Tjmax (clause 3.3, page 14). A rule names 1 of the
3 at least. A part whose kind has no junction rule is held to its own `junction_max`, and its line says
so.

No limit stands above the maker's own. Facts may give `junction_operating`, the greatest junction of the
recommended operating conditions, beside `junction_max`: the part is held to the least of the rule, that
figure and `junction_max`. A rule of a temperature alone (the commercial pack's) on facts with no
`junction_operating` says that they give none, in the line `sim` and `gates` print.

A junction rule may carry `second_reader`: the date a second reader compared each of its numbers with
its page, or `no`. A rule without it takes the document's `second_reader`. Each of the 10 rules below
carries 2026-11-18: its limits, clause, table and page were compared with ECSS-Q-ST-30-11C Rev.2
(SHA256 10cf7066...) and NASA EEE-INST-002 with Addendum 1 (SHA256 4bd84c11...). A part judged on a rule
read once says so in its `read_once`.

| Pack | Kinds | Limit | Where |
|---|---|---|---|
| NASA | `ic.regulator` | 0.7 x Tjmax, 85 C, Tjmax - 40 C | M4 table 4, p 10 of 10, Linear/Mixed Signal, note 2 |
| NASA | `ic.linear` | 0.7 x Tjmax, 85 C | M4 table 4, p 10 of 10, Linear/Mixed Signal |
| NASA | `ic.digital` | 0.8 x Tjmax, 95 C | M4 table 4, p 10 of 10, Digital |
| NASA | `diode` | 0.8 x Tjmax, 125 C, Tjmax - 40 C | S1 table 4 of diodes, note 1, p 12 of 13 |
| NASA | `transistor.mosfet` | 0.8 x Tjmax, 125 C, Tjmax - 40 C | S1 table 4 of transistors, note 2, p 13 of 13 |
| NASA | `transistor.bjt` | 0.8 x Tjmax, 125 C, Tjmax - 40 C | S1 table 4 of transistors, type All, note 2, p 13 of 13 (read once) |
| ECSS | `ic.linear`, `ic.regulator` | 110 C, Tjmax - 40 C | clause 6.21.2, table 6-21, p 57 |
| ECSS | `ic.digital` | 110 C, Tjmax - 40 C | clause 6.19.2, table 6-19, p 52 |
| ECSS | `diode.rectifier` | 110 C, Tjmax - 40 C | clause 6.14.2.1, table 6-13, p 43 |
| ECSS | `diode.clamp` | 110 C, Tjmax - 40 C | clause 6.14.2.2, table 6-14, p 44 |
| ECSS | `transistor.mosfet` | 110 C, Tjmax - 40 C | clause 6.29.2, table 6-36, p 76 |

How each pack reads its document:

- NASA's note 2 of section M4 holds "power devices" to 110 C or 40 C below the maker's rating. The
  document does not say whether the note replaces the column or adds to it. The pack takes it for a
  regulator and adds it to the column: the lower limit holds. For a part of 125 C or more the column's
  85 C is the lower.
- NASA's table of diodes has a junction row without note 1 for a bidirectional suppressor. The pack
  holds every `diode` to note 1 all the same, since a clamp's facts do not say which kind it is.
- Each ECSS table allows 125 C as an exception when the maker's Tjmax is 150 C or more and ESCC
  evaluation reports are at hand. The pack does not hold the exception.
- The plastic parts of NASA's section M4 are Via's parts, as for a regulator's output
  current. Section M3, for hermetic parts, has 0.8 and 0.75 with note 2: 110 C or 40 C under.

## The commercial pack

`commercial-rome-toolkit-1993-level-iii` is for a commercial product: parts used inside their makers' ratings, with a stated margin.
The document does not use the word commercial. Its table D1-1 (page 37) scores a product on 5 factors
from 1 to 3, and a sum of 6 or less asks for Derating Level III, the least of 3: a proven design of standard
parts, easily and economically repaired, with a routine safety program. A product whose failure can hurt a
person, or that nobody can repair, scores higher: hold it to `nasa-eee-inst-002`.

Every family, and which of 2 kinds its rule is:

| Family | Limit | Where in table D1-2 |
|---|---|---|
| Ceramic, film capacitor | 60 % of the voltage; 10 C under the greatest temperature | page 38 |
| Tantalum capacitor (solid) | 60 % of the voltage, up to 85 C | page 38 |
| Aluminum electrolytic capacitor | 80 % of the voltage; 20 C under the greatest temperature | page 38 |
| Resistor | 50 % of the power, 75 % of the voltage; its body 40 C under its greatest temperature | page 42, Film and Thick/Thin Film; its temperature below |
| Variable resistor (`wiper`) | 50 % of the power, 75 % of the voltage; 35 C under the greatest temperature | page 42, Variable; the voltage from Thick/Thin Film, since Variable names none |
| Thermistor | 50 % of the power; 20 C under the greatest temperature | page 42 |
| Rectifier, switching or Schottky diode | 70 % of the reverse voltage, 75 % of the forward current | page 39 |
| LED | 75 % of the forward current | page 39 |
| MOSFET | 75 % of VDS | page 42 |
| Bipolar transistor | 80 % of VCE, 70 % of IC | page 42 |
| Inductor | 60 % of the rated (heating) current | page 39, Coils |
| Fuse | 50 % of the current | page 41 |
| Connector | 70 % of the contact's current | page 38 |
| Switch, relay contact | 40 % of the current | pages 43 and 42, the inductive load's row |
| A regulator's or an IC's output current | 80 % | page 40 |
| Junction: IC and diode, MOSFET, bipolar | 125 C, 140 C, 135 C | pages 40 and 39, 42, 42 |
| A MOSFET's gate voltage and drain current; an inductor's saturation current; a clamp's working voltage; an LED's reverse voltage; an open switch's, an opened fuse's and an open contact's voltage; a fusible resistor's voltage once it has opened; a relay's coil; a thermistor's voltage and current; a trimmer's wiper; a varistor; a ferrite; a 0 ohm link; the greatest temperature of any part above with no margin named | the maker's own limit, no added derating | no row |

An IC's pins are held as under every pack: its supply to the recommended operating range, each pin to its
absolute maximum.

How the pack reads the document:

- **A resistor's temperature.** The facts do not say whether a fixed resistor is a chip or a leaded film part, so
  the pack takes the row Film's figure for both: 40 C under the maximum limit. A part of 70 C and 155 C may reach
  115 C at its body. It rises 85 C at its rated power (its maker's own line from 70 C to 155 C), so 42.5 C at half
  of it: 50 % up to 72.5 C of ambient, then a line to nothing at 115 C. That stays under the maker's line of such a
  part; a part that reaches zero power sooner gives its own as `derating`, and past 72.5 C the notes name each
  part whose facts give none.
  **The page prints more for a chip part.** The row Thick/Thin Film has "Max Operating Temp 80 C". RL-TR-92-11
  (Rome Laboratory, February 1992), table 9-2, page 133, prints the same row, 50 and 75, with the 80 in percent
  of the rated value: 124 C for that part. The pack holds neither 80 C nor 124 C. Read as 80 C, the row would
  leave a resistor no power above 80 C.
- **A joystick's potentiometers.** Its maker prints the greatest temperature of the whole stick and none of a
  potentiometer alone. The element is held to the row Variable at the whole stick's figure, since no more than
  that is known of it: a stick of 70 C holds up to 35 C of ambient. An element whose facts give its own
  `operating` is held by that one. Until 2026-12-22 the row was left out there, and the line said so.
- **A contact's load.** The table gives 75 % for a resistive or a capacitive load and 40 % for an inductive one.
  A switch's and a relay's facts do not say which load they switch, so the pack holds the least.
- **Not held**, since the command does not compute the stress: every power dissipation of a transistor or a
  diode (pages 38, 39 and 42), a transient suppressor's average current (75 %, page 39), a bipolar transistor's
  breakdown voltage (90 %, page 42: its facts give VCEO alone, held at 80 %), a connector's voltage and insert
  temperature (page 38), a coil's insulation and hot spot (page 39), an IC's supply of +/-5 %, input voltage,
  frequency and fan-out (page 40), a relay's temperature (20 C under its limit, page 42), and the contact power
  of a relay and a switch (50 %, pages 42 and 43). A contact at 40 % of its current and at or under its rated
  voltage stays under half of the product of its 2 ratings; a maker that rates less power than that product is
  not held to it. The rows of a wirewound and a composition resistor (page 42) are not held apart: such a part is
  held as a film one.
- The table's text limits its microcircuit rows to 60,000 gates and 10,000 transistors, the parts of 1993. The
  pack holds a larger part to the same 125 C, or to its maker's own maximum where that is lower.

## What the packs leave out

Limits the 2 space documents state and the command does not compute, among others: every power
dissipation, a diode's surge current, a zener's and a suppressor's power, a
connector's voltage and current, a derated share of a switch's voltage, a tantalum capacitor's surge current, reverse
voltage and ripple, the insulation voltage of an inductor, and a regulator's input less its output.
Both documents derate the sum of a capacitor's steady voltage and its ripple; the command judges
the steady voltage.

NASA's and ECSS's packs have no rule for the other stresses the command computes: the current through a
ferrite, a link and a switch, an open fuse's and an open switch's voltage, a part's greatest temperature, an inductor, a bipolar transistor, a thermistor, a varistor, a clamp's working
voltage, a relay and a connector. Each is held to the part's own rating.

## A fuse

A fuse's facts name its style by its kind. Each pack holds the fuses its document covers:

| Kind | NASA | ECSS |
|---|---|---|
| `fuse.cartridge` | section F3, table 4, page 6 of 7: its rating's row | no share: clause 6.17.1a, page 48 |
| `fuse.cermet` (metal film on ceramic) | its own rating: table 4 is for the cartridge style | clause 6.17.2, table 6-17, page 49 |
| `fuse` (a chip fuse, a polymer fuse, a style not named) | its own rating | no share: clause 6.17.1a, page 48 |

- NASA's table 4 has 6 rows: 50 % for 2, 2-1/2, 3, 4, 5, 7, 10 and 15 A; 45 % for 1 and 1-1/2 A;
  40 % for 3/4 and 1/2 A; 35 % for 3/8 A; 30 % for 1/4 A; 25 % for 1/8 A. A rating the table does not
  list, 6.3 A or 0.6 A, is held to its own rating, and its derating is not judged.
- ECSS's clause 6.17.1a, page 48, says the deratings of 6.17.2 apply to cermet fuses only, and that
  those of other fuse technologies shall be justified. The pack's rule `fuse.other.current` grants
  them no share: such a fuse fails over its own rating, and under it its derating is not judged.
- Its column Temperature Derating Factor adds "0.2%/C for an increase in the temperature of fuse body
  above 25 C". The pack reads it as 0.2 % of the rated current taken off the share for each C: the
  share falls in a line from its value at 25 C to 0 at 25 C + share / 0.002, so 0.50 reaches 0 at
  25 + 250 = 275 C, 0.45 at 250 C, 0.40 at 225 C, 0.35 at 200 C, 0.30 at 175 C and 0.25 at 150 C. The
  other reading, 0.2 % of the derated current, falls slower: the pack holds the lower limit. The
  temperature is the fuse body's: the command judges it at the ambient, and the report's notes say so.
- Not held from NASA's section F3: note 5, which asks a fuse rated 125 V to stand 50 V or less (the
  command holds an opened fuse to its own rated voltage); the column Remarks, the project office's approval of a
  fuse of 1/2 A or less in flight; note 6, the pulses a fuse withstands.
- ECSS's table 6-17 is a figure with no numbers in the text: 65 % up to a case of 85 C, in a line to
  50 % at 110 C, and nothing past 110 C. The pack holds it as the other `above` rules, with `case`.

An integrated circuit's supply and input voltage are held another way. Table 4 of NASA's section M3
derates a hermetic part's to 0.90 (digital) and 0.80 (linear) of the maximum, and its note 1.1 sends
a device under 5 V to the maker's recommended operating conditions; section M4 holds a plastic part's
supply between its nominal and its maximum rating. ECSS table 6-19 holds a logic device's supply to
the maker's maximum recommended value, and table 6-21 a linear device's to 90 % of the maximum
rated value. The command applies none of these factors. It holds every supply pin to the recommended
operating range its facts state, every signal pin to the range its facts recommend, and every pin
to its absolute maximum.

NASA's note 2 on resistors also caps the voltage at the square root of the derated power times the
resistance, which the command covers by judging the power.

## A project has no pack of its own

A project names 1 pack, by its file's name here without `.json`. A path, a file in the project and an unknown
name are refused, and so is a pack for 1 part or 1 net: a pack a project writes could hold its board to
nothing. `ratings.json` and `sim/thermal.json` name the same pack, or the SIM gate fails and judges no
junction. A new pack is a change of Via, with its document in `rules/references/index.json`.

`ratings`, `sim`, `gates`, `next`, the gates report and each JSON record name the pack that judged the board on
a line of its own, with its document: `rating pack nasa-eee-inst-002: NASA Goddard ...`. With no `ratings.json` it is the pack `sim/thermal.json` names. A ratings record made under
another pack than the one the project names now is not held.

The reader refuses a pack with an unknown stress, a rule with no `where`, a share above 1, a share that rises
with the temperature (`falls_to` above `max`), or a document with no URL, SHA256 and date read. A URL is
written whole, as `https://example.com/file.pdf`, a SHA256 as 64 hex digits and a date as `2026-11-17`;
`second_reader` is `no` or the date. A date still to come is refused: no one has read on it yet. A reader
writes the day of their own zone, which is at most 1 day ahead of UTC (UTC+14), so the date is compared in
UTC: it is refused when it is after the machine's day in UTC plus 1 (`tools/clock.py`, `wall_utc_today`, the
run's 1 reading of the machine's clock, whatever `SOURCE_DATE_EPOCH` pins).
