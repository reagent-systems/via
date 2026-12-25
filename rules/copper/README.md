# Copper and board constants

`materials.json` holds the 5 numbers `workcenter copper` takes from documents, each with the document,
its revision, the clause or table and the page. No such number stands in `tools/copper.py`. A project
states its own limits and its air in `copper.json`; it may state its own `h` there, with its source.
The barrels' plating is not a constant of this file: it is the board's own setting, or `copper.json`'s
`plating` with its source (the fab's specification), and the report names which.

| Key | Value | Document | Where |
|---|---|---|---|
| `copper_resistivity` | 1.7241e-8 Ohm m at 20 C | NBS Handbook 100, Copper Wire Tables, issued February 21, 1966 | section 2a, page 3 |
| `copper_temperature_coefficient` | 0.00393 per C from 20 C | the same | section 2b, page 3 |
| `copper_thermal_conductivity` | 400 W/m K | TI SNVA419C (AN-2020), Thermal Design By Insight, Not Hindsight, revised April 2013 | table 1, page 4 |
| `fr4_thermal_conductivity` | 0.23 W/m K | the same | table 1, page 4 |
| `air_natural_convection` | 10 W/m2 K on each face | the same | table 1, page 4: "a first order approximation" for natural convection |

Both documents are free to download; `materials.json` holds each URL and the SHA256 of the file read.
The TI note gives typical values: a laminate's own datasheet, or a measured `h` for the product's
enclosure, is better, and a reading of the built board replaces both.

## current-paths.json

The limits of the DRC gate's current paths (`tools/currentpaths.py`). Each value names its document in the file.

| Key | Value | Document |
|---|---|---|
| `copper` | I = k x 10^0.44 x A^0.725, A in square mils; k is 0.048 on an outer layer and 0.024 on an inner one | PCBWay's trace width calculator, its FORMULA, which fits the curves of IPC-2221, and its common value of 10 C of rise |
| `via` | 0.2, 0.55, 0.81, 0.84 and 1.1 A for a hole of 6, 8, 10, 12 and 16 mil | TI SLVA959B, section 3.1, table 3-1, page 12 |
| `contacts` | 4.3 A for 1 pin of KiCad's 2.54 mm pin headers | Samtec's TSW page, the least of its row for 2 pins powered |
| `volts_unstated` | 500 V, across a resistor on a net whose voltage no file states | ECSS-Q-ST-70-12C Rev.1, 13.8.2l, page 119 |

A hole between 2 rows takes the lower row. A hole over 16 mil carries 1.1 A at the least and in proportion
to its size at the most; a path that needs more than the least is not judged. A header of another maker may
carry less than Samtec's: state it under `contacts` in the project's `power.json`, under "current-paths".

The project's part of `power.json` holds `currents` (a pin or a part: `amps` and `source`), `contacts` (a
connector: what 1 contact carries) and `sources` (a connector a supply comes in by). A way in that the file's
part "input-protection" names under `entries`, and a cell that "battery-safety" names under `cells`, is a
source here too, and an entry's `carries` is its contact's rating: each is stated 1 time. 2 different
numbers for 1 connector are refused.
