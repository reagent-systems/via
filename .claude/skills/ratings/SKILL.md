---
name: Ratings
description: Holds a schematic to its parts' ratings - each pin's voltage limits, each capacitor's, resistor's, diode's and transistor's derating by a named standard, each regulator's output, load and support parts - from facts read off the datasheets, each entry with its document and each pin's numbers with their page.
---

# Ratings

An electrical rules check knows a pin's type. It does not know that the pin
dies above 4.6 V, that a 6.3 V capacitor on a 5 V rail is past its derating,
or that an inductor saturates below the current its regulator draws.
`workcenter ratings` judges those before the board is routed. Every line
that holds a stress to a limit names the document the limit comes from:
a pack's limit with its table and page, a pin's limit and a needed
part's with the page of the datasheet. The own rating of a resistor, a
capacitor, an inductor, a diode or a transistor is named with its
datasheet and no page: the facts of those kinds hold none.

## When

- A schematic exists and the board is not routed yet: a part that fails is
  a line to change now, and a respin later.
- A part, a value, a rail's voltage or a load changed.
- A human asks whether the parts are inside their ratings, or for a
  derating review.

## Inputs

| File | Holds | Who writes it |
|---|---|---|
| The schematic | The parts, their Values and their nets. The command exports the netlist with `kicad-cli`. | The design |
| `ratings.json`, beside the schematic | The rule pack, and what the board cannot say of itself: the voltage of each net a source off the board fixes, a load's current, the ambient temperature, a failure the owner accepts. | You, each entry with its source |
| `library/facts/*.json`, in the project's folder or a folder above it | What each part's datasheet says: 1 entry for a part or a family of parts. | You, each entry with its source and each pin's numbers with their page |
| `parts.csv` | The manufacturer part number of each Value and Footprint, as `procure` and `sources` read it. A part with no number is named by its symbol. | The procurement skill |
| `rules/ratings/<pack>.json`, in Via | The limits of a derating standard, each with its table and page. | Via. Never edit one to pass |

The worked example is `tests/boards/pass-ratings-node` with the facts in
`tests/boards/library/facts/`: a buck regulator, 2 logic buffers and their
parts, each entry read from its datasheet.

## Steps

1. Run `workcenter ratings <project> --init`. It writes `ratings.json` with
   the pack `nasa-eee-inst-002` and no net. Choose the pack ("Which pack",
   below) with the owner, and name the same one in `sim/thermal.json`.
2. State each net a source off the board holds, under `nets`: the net's
   name as the schematic has it, `volts` as `[least, greatest]`, and
   `source`, the document or the requirement the 2 numbers come from.
   Ground is `[0, 0]`. A regulator's output is not stated: the command
   works it out.
3. Run `workcenter ratings <project>`. Take the `not judged` lines first,
   top to bottom. Each has 1 cause:

   | The line says | Do |
   |---|---|
   | `no facts for <part number>` | Write the part's facts: step 4. |
   | `<pin> can put a voltage on <net> that nothing states` | A connector's pin. A source stands behind it: state the net in `nets`. A load stands behind it: state its current under `parts`, as `"J2.1": {"amps": 1.1, "source": "..."}`; 0 for a pin that takes none. |
   | `feeds a load nothing states` | The line names what takes a current nothing states. A supply pin: add `amps` to its facts, from the datasheet's supply current. A part with no facts: write them, or state the pin's current under `parts`. A resistor with no number: state its current under `parts`. |
   | `stands there and has no facts` | A part stands where a datasheet asks for a capacitor or an inductor. Write its facts: step 4. |
   | `its divider is ...`, `stands on <net> too` or `nothing sets the output` | The command reads 1 resistor to the output and 1 to a net at 0 V. State the output's net in `nets`, with the sum as its source. |
   | `accepts a failure of ..., and <part> is not judged now` | Give the part what its own `not judged` line asks for. The acceptance then meets its failure again. |
   | `no source holds <net>` | Nothing the command knows drives the net. State it in `nets`, or correct the facts of the part that drives it. For the net behind a sense resistor, state the resistor's current under `parts`: the net then follows the resistor's other net. |
   | `has no data on the value it keeps` | Add `kept` to the capacitor's facts from its maker's DC bias curve, or fit a part that has one. |
   | `its facts hold no voltage rating` or `has no tolerance in its facts` | Add `volts` or `tolerance` to the part's facts from its datasheet (a capacitor's, a fuse's, a switch's). With no datasheet in `library/`, get it first (the `simulate` skill, "A part's file and its row"). |
   | `the pack holds it 10 C under its maker's greatest temperature, and its facts give none` | Add `operating`, `{"max", "row", "page"}`, from the operating or category temperature row of its datasheet: never a storage row, which is refused. |
   | `the 10 V RMS the project states is under that` | The entry in `parts` says less than the 2 nets' own volts put across the part, and the line is judged at theirs. Correct the entry, or the net's `volts` where they are wrong. |
   | `its facts hold no current rating` | `ratings.json` states a current through the part. Add the rating to its facts from its datasheet: `amps_forward` for a diode, `amps_drain` for a transistor, `amps` for a ferrite or a switch. |

4. Write 1 part's facts. `workcenter ratings <project> --facts-skeleton U1
   --out library/facts/<maker>-<part>.json` writes the entry to fill (no
   script of your own writes it): the part's number, a kind guessed from
   its reference, every pin of its symbol grouped by name (an ESP32 module's
   24 GND pads are 1 pin), a role guessed from each pin's KiCad type
   (power_in: supply, or ground by its name; power_out and output: output;
   passive and bidirectional: io; input: input; no_connect: nc), the source
   from the part's datasheet row of `library/sources.csv` with its SHA256,
   `second_reader` `no`, and `FILL` in every number, page and date. The
   loader names every file's `FILL`s in 1 refusal, each file's count and
   its first place (`u1.json: 26 `FILL` to read, the first at family`), so
   an unfilled entry cannot pass, and it never writes over a file
   that is there. Without `--out` it prints the entry. Open the datasheet
   the project's `library/` holds (PROCESSES.md P27). Hold each guessed role
   against the datasheet's pin table (a buck's SW pin is `switched`, its FB
   pin `feedback`, an LDO's output `regulated`, with `from` naming its
   supply pin when it has 2), and fill each key from the page it stands on,
   as the tables below say. A key the datasheet gives no number for, an
   `operating` or an `amps`, is deleted, not filled. Rules:
   - A number is the one the datasheet prints, in volts, amps, ohms,
     farads, henries, hertz or watts: `4.7e-6` for 4.7 uF. The command
     takes 0 and numbers from 1e-18 to 1e15, either side of 0.
   - `page` is the page a number stands on; a list when the numbers of 1
     pin stand on 2 pages. A pin, a needed part and `switching` hold a
     `page`. An entry of another kind holds none: write the page of its
     numbers in its `note`.
   - The absolute maximum ratings go in `abs`. The recommended operating
     conditions go in `operating`. Never one in place of the other. A pin
     whose maker prints no absolute limit and prints its working range
     leaves `abs` out and gives `operating`: the pin is then held to its
     working range, and its line says so. A maker who prints only a
     greatest ("Voltage on any pin, Vmax 4 V") is written `[null, 4]`.
   - A number the datasheet does not state is left out. The command then
     says what it could not judge. Never fill a key from memory or from
     another part's datasheet.
   - A pin's number is the symbol's, which is the footprint's pad. Find
     each pin on the datasheet's package drawing by its place, not by its
     number: a datasheet may number a SOT-23 another way than the
     footprint does. Where the 2 differ, the `note` says so.
   - A capacitor whose datasheet cannot be had is entered with its `kind`
     alone, and its `source` says why. The command then knows it passes no
     steady current, and reports the capacitor itself as not judged.
   - What the entry leaves out goes in `note`: the report prints it.
5. Have each entry read a second time, by a reader who did not write it
   and who has the datasheet and the entry and nothing else. The reader
   checks every number against its page and sets `second_reader` to the
   date. Until then the first line of every run counts the entry among the
   `sources not read a second time`.
6. Run the command again. A `fail` line is a fault of the design: fit a
   part with a higher rating, add the capacitor, lower the load, divide
   the signal. Never change a fact, a net's voltage or a pack to pass: the
   pack says what the product is, and only the owner changes it.
   2 kinds of `fail` line are checked before the design is changed:
   - `the 2 number the pins differently`: hold the facts and the symbol to
     the datasheet's package drawing, and correct the one that is wrong.
   - A part between 2 nets that 1 source moves together: the 2 ends of a
     cell, a bootstrap capacitor. The command subtracts the extremes of
     the 2 nets, which never meet. State the part's voltage under `parts`,
     with its source.
7. A failure the owner takes on is written under `accepted` with the
   owner's reason, as `"by": "the owner's decision of 2026-11-17"`; the
   part and the rule to name stand under the failure in
   `build/ratings/report.md`. The line then prints as `accepted`. An entry
   whose failure is gone fails the run until it is taken out. An entry
   accepts 1 failure. Where 2 failures of 1 part stand under 1 rule,
   neither is accepted until each entry says which it means, with words of
   that failure's line: `"line": "pin IN"`. Facts that number the pins
   differently are no stress and cannot be accepted: the page names no
   rule under that failure. A `not judged` line that `ratings.json`'s
   `not_judged` or a block wrote, and that no document can judge, is the
   owner's to accept too: rule `stated`, the part first named under the
   item, and the item's key whole as `line`, as
   `{"part": "Q1", "rule": "stated", "line": "Q1, Q2: the discharge trip",
   "why": "...", "by": "the owner's decision of 2026-12-16"}`. It then
   prints as `accepted: <why>`, never as `hold`, and `--strict` passes it.
   An entry of rule `stated` with no `line`, or whose key no not-judged
   line starts with, fails the run. A not-judged entry with `fill` names
   what the facts lack that the maker publishes (the protect block's heat
   line without `rds_on_celsius` or a theta_ja): accepting it fails the
   run; write the facts and the line is judged.
8. The last line is the verdict: `RATINGS HELD`, `RATINGS HELD, N NOT
   JUDGED`, `NOTHING JUDGED` or `RATINGS NOT HELD`. Run with `--strict` in
   CI once nothing is left not judged: what is not judged then fails.

A file the command does not take stops the run before any judgement. The
run prints `a file is not as the command reads it` and 1 line that names
the file, the place in it and the fault, and exits 1. It prints no
verdict, and `build/ratings/report.md` says that nothing was judged.
Correct the file at that place and run again.

## Which pack

1 pack judges the whole board. The product decides which:

| `pack` | For | What it holds a part to |
|---|---|---|
| `nasa-eee-inst-002` (the default) | Flight hardware, or a product nobody can repair or whose failure can hurt a person | NASA's share of each rating (a capacitor's voltage 0.60, a resistor's power 0.50); a regulator's or an analog IC's junction at 85 C, a digital one's at 95 C, or 0.7 and 0.8 of its maker's maximum, the least |
| `ecss-q-st-30-11c-rev2` | Hardware an ECSS contract covers | ECSS's share of each rating (a capacitor's voltage 0.60, a resistor's power 0.50); a junction at 110 C, or 40 C under its maker's maximum |
| `commercial-rome-toolkit-1993-level-iii` | A commercial product: a proven design of standard parts, easy to repair, with a routine safety program | The least level of the Rome Laboratory's table: 0.40 to 0.80 of each rating the table names; an IC's junction at 125 C or its maker's maximum. What the table does not name stands at the maker's own limit, and its line says that no derating is added |

`rules/ratings/README.md` has each family's limit, its document and its page.
The commercial pack is not looser everywhere: it holds a resistor's voltage
to 0.75 where NASA's has 0.80, and an electrolytic capacitor, a coil, a
connector and a switch to a share where NASA's pack has none. A board that
holds under NASA's pack can fail under it on those parts.

A change of the pack is a change of the project's file, in a commit of its
own that says why. Every output names the pack and its document on a line of
its own (`rating pack ...`), and a record made under another pack is not
held.

## ratings.json

```json
{
  "pack": "nasa-eee-inst-002",
  "ambient": {"max": 60, "source": "the enclosure's limit, requirement R4"},
  "nets": {
    "GND": {"volts": [0, 0], "source": "the reference: J1 pin 2"},
    "+5V": {"volts": [4.75, 5.25], "source": "USB 2.0, table 7-7"},
    "PDM_CLK": {"follows": "+3V3", "source": "driven by the brain's buffer on the shared +3V3"}
  },
  "parts": {
    "J2.1": {"amps": 1.1, "source": "the load's datasheet, page 3"},
    "R7": {"amps": 2.0, "source": "the heater at 4.2 V, sim/heater.cir"},
    "C9": {"volts": 5.5, "source": "the regulator's datasheet, page 4: BOOT to SW"}
  },
  "accepted": []
}
```

- `pack`: the name of a pack of `rules/ratings/`, without `.json` ("Which
  pack"). Without the key the board is held to `nasa-eee-inst-002`, and the
  line that names the pack says `the default`. A path, a file of the
  project's own and an unknown name are refused; no part and no net names a
  pack of its own.
- `nets`: each net with its source off the board, at `volts`, or as
  `follows` a net: a signal that swings from 0 V to the rail its source
  stands on (a line from another board's driver on a shared rail, a
  switch's output to a rail). A follower is judged with its rail at the
  same moment: a pin whose limit follows that rail (VDD + 0.3 V) sees the
  signal and its own limit at 1 corner, never the rail's greatest on the
  signal and its least on the pin. A net follows a net that is itself no
  follower. Never state a regulator's output: its facts give its span,
  and a stated span there is a second source.
- `ambient`: the highest air temperature. A limit that falls with
  temperature is judged there; without it, as under the temperature where
  it starts to fall, and the report says so.
- `parts`: `REF.PIN` with `amps` is the load behind a connector's pin,
  or behind an IC's output, io, open-drain or regulated pin (a
  charger's charge current, which the SIM gate's thermal check reads).
  `REF` with `amps` is the current through a part that the board cannot
  say: a sense resistor's, an inductor's peak, a rectifier diode's, a
  transistor's drain current, a fuse's, a ferrite's, a switch's. State
  the RMS current for a resistor, a transistor, a fuse, a ferrite and a
  switch, the average for a diode and the peak for an inductor: each
  rating is held to that one. `REF` with `volts` is the greatest voltage
  across a capacitor or a resistor whose 2 nets move together: a
  bootstrap capacitor, a capacitor across a cell. `REF` with `volts_rms` is
  the RMS voltage of a sinusoidal line across a varistor, an open fuse or
  an open switch, held to their `volts_rms`. No voltage stated for a part
  stands under what the sources of its 2 nets put between them; the line
  says so, and names what the nets' spans alone could part by.
- The current of a part of several elements is stated on a pin: a switch's
  on the first pin its element names (`SL.a`), a wiper's on the wiper
  (`SL.A2`).
- The command refuses a number in `parts` that it would hold to nothing,
  once the part has facts. `REF` with `amps` is refused for an IC, a
  capacitor, a clamp diode, a link, a test point, a mechanical part and
  a connector named with no pin (`J2` for `J2.1`). `REF.PIN` with `amps`
  is refused for a pin of any part but a connector, an IC, a relay's
  common pin and a trimmer's wiper, and for a pin of an IC that is no
  `output`, `io` or `open_drain` pin. A connector's pin its facts call a
  `source` keeps its source when its current is stated: the current is
  what its contact carries. `REF` with
  `volts` is refused for any part but a capacitor, a resistor, a
  thermistor and a varistor. 1
  current is taken and held to nothing yet: the one behind an `output`,
  `io` or `open_drain` pin of an IC. A note of the report names it.

## A part's facts

Each entry names its parts 1 way: `mpn`, `mpns` (a list), `match` (a part
number with `*` and `?`), or `symbol` (the library symbol, and `footprint`
and `values`, the values the series makes that the entry speaks of, to
narrow it: `"values": ["10k"]`; a part of another value then has no
facts). A symbol's entry speaks only of a part with no part
number. The closest wins: the part number, before a pattern, before
the symbol. A connector's `values` are its schematic Values as text, on
its symbol's entry or its part number's (`mpn`, `mpns`): 2 joints of 1
symbol, or 2 terminals of 1 part number, one on a source and one on a
load, each get the entry their Value names, and an entry that names the
part's Value wins over one of the same part that names none. Each entry has a `source`: `document`, `revision`, `url`,
`sha256`, `read` (the date) and `second_reader` (`no`, or the date). A
date is written `2026-11-17`, a URL whole and a SHA256 as its 64 hex
digits. Another word in their place is refused: any word but `no` would
count as a second reading.

Facts name every pin of the part's symbol (M397): an IC's `pins`, a
diode's and a transistor's units, a relay's coil and contacts, a
connector's `pins` where it gives any, a shunt's or a trimmer's
terminals. A pin the datasheet leaves unconnected is listed as
`"nc": {"numbers": [...], "page"}`. Facts that leave a pin out are
refused, for every kind: a clamp array whose facts left out 1 of its
diodes was held while that pin stood over its working voltage.

| `kind` | Keys | Keys it may hold |
|---|---|---|
| `resistor` | `tolerance` (0.01 for 1 %), `watts`, `volts` | `ohms`; `terminals`: a 4-pad (Kelvin) shunt's `{"force": [2 pins], "sense": [2 pins], "page"}`, its power taken between the force pads; `wiper`: a 3-pin trimmer's `{"pin", "ends": [2 pins], "amps": the wiper's rated current, "page"}`, its power taken across the ends and its wiper's stated current (`parts.<ref>.<wiper>.amps`) held to `amps` (`resistor.wiper`); `fusible`: `{"figure", "page"}`, a fusible resistor's fusing curve: it is held as a resistor, never as a fuse, and once it has opened to its `volts` against its line (`resistor.open`); a note says that the overload that opens it is not judged; `derating`: `{"of": "watts", "points": [[celsius, share of watts]], "figure", "page"}`, the maker's curve of its power against the ambient (`workcenter curve`): write it for a part that reaches zero power under 155 C, a potentiometer for one. The limit is the least of the pack's share and the curve's, and past the curve's end the power is not judged |
| `capacitor.ceramic`, `.tantalum`, `.film`, `.electrolytic` | | `volts`, `tolerance`, `farads`, `dielectric`, `kept`: pairs `[volts, share of the value kept]` from the DC bias curve; `kept_celsius`: pairs `[celsius, share against 25 C]`, which the SIM gate alone reads; `derating` (of `volts`): the maker's curve of its voltage against the ambient, which no pack's share stands above; `operating` |
| `inductor` | `tolerance`, `amps_saturation` | `henries`, `amps_rms`, `kept`: pairs `[amps, share of the value kept]`, which the SIM gate alone reads; `ohms_dc`: the DC resistance at the most, which a buck block's dropout sum reads |
| `diode.rectifier` (rectifier, switching, Schottky) | `diodes`: `[{"anode": "2", "cathode": "1"}]`, `volts_reverse` | `amps_forward`: held to the current the project states for the part; `volts_forward`: `{"volts": the MAX, "amps": the IF it is given at, "page"}`, or a list of such rows at several currents, a row read off the maker's forward curve marked `"typical": true`: the SIM gate's least heat reads the row at the greatest current no greater than the stated one (a typical row serves), its bound the greatest value at the least current no less; `amps_reverse`, as a clamp's; `thermal` |
| `diode.clamp` (zener, TVS) | `diodes`, `volts_standoff` | `amps_reverse`: `{"amps": the MAX leakage, "volts": the VR it is given at, "celsius", "page"}`, which the SIM gate's bound reads; `thermal`; for a clamp whose maker prints no junction maximum, `ambient` (the operating free-air row) and `theta_ja`: `{"value", "row", "page"}`, which hold it by its ambient while its nets stay under its working voltage (the simulate skill, (c) for a clamp) |
| `diode.led` | `diodes`, `amps_forward`: held to the current the project states | `volts_reverse`, held against the part's own rating; `volts_forward`; `amps_reverse`; `thermal`; `ambient` and `derating` (of `amps_forward`), as an IC's |
| `transistor.mosfet` | `transistors`: `[{"gate": "1", "drain": "3", "source": "2"}]`, `volts_drain_source`, `volts_gate_source` | `amps_drain`: a number, or pairs `[celsius, amps]` when the datasheet states it at 2 temperatures; held to the current the project states. `watts`; `ohms_on`: `{"ohms": the RDS(on) MAX, "celsius": 25, "gate_volts", "page"}`, which the SIM gate's thermal check holds a MOSFET's row to |
| `transistor.bjt` | `transistors`: `[{"base": "1", "collector": "2", "emitter": "3"}]`, `volts_collector_emitter` (VCEO), held against the part's own rating | `amps_collector`: held to the current the project states, against the part's own rating. `watts`; `volts_saturation`: `{"volts": the VCE(sat) MAX, "amps": the IC it is given at, "page"}`, which the SIM gate holds a bipolar's row to; `thermal` |
| `connector` | | `pins`: `[{"numbers": ["1"], "outside": "source"}]`, with `source`, `load` or `nothing`; `contact`: `{"amps": the maker's rated current per contact, "page"}`, each pin's current `parts.<ref>.<pin>.amps` states held to it (`connector.current`), with `groups`: `[{"numbers", "amps", "together"}]` for pins the maker rates apart (`together`: pins in parallel rated as 1, as "5.00A collectively for VBUS pins"), and `loaded`: `{"amps", "contacts", "row", "page"}`, the maker's rating of each contact with up to `contacts` of them carrying at once (Molex's table by circuit size): it holds each contact once 2 carry, and it alone lets contacts side by side share a net's current; `derating` (of `contact`). `ordering`: `{"code", "page"}`, the maker's ordering code as its document prints it (`_R_C___S__N-RC`), beside a `match` that keeps its every letter. Write the entry under the part number of its `parts.csv` row (`mpn`, `mpns`, or a `match` with its `ordering`), from a maker's document: a PDF or a kept page a `datasheet` or `page` row of `library/sources.csv` names with its SHA256, or a document of Via's references index (`source.sha256`): the SIM gate holds a connector by nothing else |
| `relay` | `coil`: `{"pins": [2 pins], "volts_max": the greatest coil voltage, "celsius": the temperature the maker rates it at, "page"}`, with `derating`: `{"points": [[celsius, share of volts_max]], "figure", "page"}`, the maker's curve of the greatest coil voltage against the ambient, read with `workcenter curve`; `contacts`: `{"pairs": [[common, contact]], "amps", "volts", "page"}` | `ambient`, `derating` (of `contacts`). ratings holds `relay.coil` (the volts across the coil, against `volts_max` at an ambient up to `celsius`, past it on the coil's curve, and not judged with none) and `relay.contact` (the volts across each open contact, and the current `parts.<ref>.<common>.amps` states through it). A pack that names a share of a contact's current holds that current under `relay.contact_current`. A pack that names no line of either, or of `connector.current`, holds it at 1.00 of the part's own rating, and the line says so |
| `fuse.cartridge`, `fuse.cermet` (metal film on ceramic), `fuse` (any other style) | `amps`: the rated current, held to the current the project states for the part | `volts`: its rated voltage, held to its line, which it stands once it has opened (`fuse.voltage`); `volts_rms`: its rating on a sinusoidal line. With neither it is not judged |
| `ferrite`, `switch` | | `amps`: held to the current the project states. `volts` (or `volts_rms`): a switch stands it open (`switch.voltage`), and with neither it is not judged. A switch of more than 2 pins (a rotary switch) names the pin pairs its contacts join, `"pairs": [["1", "2"], ["1", "3"]]`, and its other pins in `nc` |
| `thermistor` | `ohms_hot`: `{"ohms": the least resistance its maker's table gives at the board's greatest ambient, "celsius": that row's temperature, "page"}`; `watts` or `amps` (its greatest operating current) | `volts`, `tolerance`. ratings holds `thermistor.voltage`, and its current (the voltage across it over `ohms_hot`) against `amps`, its power against `watts` (`thermistor.current`, `thermistor.power`); an ambient over the row's temperature is not judged |
| `link` (a 0 ohm part) | | `amps`: its rated current, held to the current the project states |
| `varistor` | `watts`: its rated average dissipation; `amps_standby`: `{"amps": the greatest leakage, "volts": the voltage it is given at, "page"}`, with `celsius` where the maker prints one; `volts_rms`, `volts_dc` or both: its maximum continuous voltage; `operating` | `derating` (of `volts`): its maker's curve of its voltage and its dissipation. ratings holds `varistor.voltage`: the greatest voltage between its nets against `volts_dc` (else `volts_rms` x 1.414), or the `volts_rms` `ratings.json` states against `volts_rms`; and `varistor.power`: that voltage times the leakage, which grows steeply with voltage and temperature, so a voltage over the leakage's own, or an ambient over its own, is not judged |
| `assembly`: several elements in 1 body, a joystick | `elements`: 2 or more of `{"name", "kind", "pins", ...}`, `kind` `resistor` (a potentiometer: `ohms`, `watts`, `volts`, `wiper`; its `tolerance` only if the maker prints one) or `switch` (`amps` and `volts`); `operating`: `{"max", "row", "page"}`, the greatest operating temperature, an element's too where the maker prints none of its own | Each element is held as a part of its kind and named `SL/X`; the SIM gate asks each. Every pin stands in 1 element or in `nc`. With no tolerance printed, an element's power is worked at the printed ohms, and only while its voltage holds |
| `testpoint`, `mechanical` | | |
| `ic` | `family`: `digital`, `linear`, `regulator.linear` or `regulator.switching`; `pins` | `needs`, `switching`, `thermal`; `ambient`: `{"max", "row", "page"}`, the datasheet's operating ambient maximum and the row's name as printed (refused for a regulator's family, for a storage, junction, case, board, die or channel temperature, and for a row that names none of the ambient, the free air (TA) or the environment: an "Environmental Condition, Temperature, Operating" row is the air round the part); `derating`: `{"of": a pin's name with `amps`, "points": [[celsius, share]], "figure", "page"}`, the maker's curve read with `workcenter curve`. The SIM gate's path (c) reads both (the `simulate` skill) |

The SIM gate asks every fitted part but one it shows small (the
`simulate` skill, A part's temperature). A connector, a switch or a
jumper on KiCad's own footprint and symbol, and a part on fewer than 2
nets, are not asked. A resistor, a capacitor, an inductor, a ferrite, a
fuse, a link or a switch is covered by the line this command holds from
its facts: `resistor.power`, `capacitor.voltage`, `inductor.heating`,
`ferrite.current`, `fuse.current`, `link.current`, `switch.current`; state what such a line lacks (a net's
volts, the current through the part). Every other part is bounded from
its facts: write `thermal` (junction_max, theta_ja and its JEDEC board,
with the page) and every pin's `amps` (a supply's greatest current, an
output's greatest current), a diode's `volts_forward` and `amps_reverse`,
and state the ambient (`"ambient": {"max": C, "source": ...}`) and the
loads here. `--facts-skeleton` asks `thermal` of an IC, and a diode's 2
keys, as `FILL`; delete a key the datasheet gives no number for. Never
change a kind, a family, a pin's role, a footprint or a symbol to take a
part out: the gate decides from what the part is on the board.

A resistor's, a capacitor's or an inductor's value is read from the
schematic's Value: `4k7`, `100n`, `100 nF`, `2.2u XAL4020`. Without a
number there, or with a bare number before a second value (`0402 10k`),
the entry holds `ohms`, `farads` or `henries`.

An end of a diode or a transistor is 1 pin number, or a list when the
package has several pins for it: `"source": ["1", "2", "3"]`. Every pin
of the part stands in 1 end.

Each pin of an `ic` is 1 entry of `pins`: `numbers`, `name`, `role`,
`page`, and the keys of its role. Every pin of the symbol is named. A
pin number stands in 1 entry and a name names 1 entry: pins that share a
name share an entry, as `"numbers": ["2", "5"]`.

| `role` | The pin | Keys | May hold |
|---|---|---|---|
| `supply` | takes the part's current | `abs` | `operating`, `amps` |
| `ground` | the part's reference | | |
| `input`, `analog` | drives nothing | `abs` | `operating`, `pull` |
| `output`, `io` | swings between 2 of the part's pins | `abs`, `swing`: `["GND", "VCC"]` | `amps`, `operating`; an io `pull` |
| `open_drain` | pulls to 1 pin, or lets go: an open drain to ground, a current output from a supply pin | `abs`, `swing`: `["GND"]` | `amps`, `operating`, `pull` |
| `regulated` | a regulator's output, a reference's | `volts`, or `set_by` (its feedback pin) | `abs`, `amps`, `from` |
| `feedback` | the tap of the divider that sets the output | `abs`, `volts` | `amps`, `from` |
| `switched` | a converter's switch node | `abs`, `swing` | |
| `nc` | not connected inside | | |

- `abs` is `[least, greatest]`. Each is a number, or
  `{"pin": "VCC", "plus": 0.5}` for a limit that follows another pin, or a
  list of both when 2 limits apply. The 2 ends written the other way
  round are refused. The least may be `null` where the maker prints only
  a greatest: the pin is held at its part's ground on that end, and a net
  that can stand under the ground is not judged there. A pin whose maker
  prints no absolute limit leaves `abs` out and gives `operating`: it is
  held to that range (`abs` is never the working range). A `regulated` pin that stands in no
  table of limits, as a reference's output may, has no `abs`: a note of
  the report says that nothing holds the pin to a limit.
- `operating` of a supply pin is its working range, 2 numbers:
  `[2.5, 5.5]`. Of a signal pin it is the range the recommended operating
  conditions give its voltage, in the forms `abs` takes:
  `[0, {"pin": "VCC", "plus": 0}]` for "0 to VCC". A pin that holds its
  limits and stands outside this range fails on it.
- `pull`: a resistor inside the part from the pin to another of its pins,
  `{"ohms": [least, greatest], "to": "GND", "page"}`, as the datasheet
  prints it (an input's internal pull-down that the maker's divider is
  drawn with): it is solved with the board's resistors.
- `swing` names pins of this part by their `name`. Where it names 2, they
  are 2 pins: 1 pin written 2 times is refused.
- `volts` of a `regulated` pin is the output's span, `[3.234, 3.366]`. Of
  a `feedback` pin it is the reference's span, `[0.588, 0.612]`.
- A rating is above 0, and so are `farads`, `henries` and the `amps` of a
  `regulated` or `feedback` pin: a stress is divided by its rating, and
  a ripple by its inductance. `ohms` may be 0, for a link.
- `amps` of a `regulated` or `feedback` pin is what the regulator gives.
  `from` names the supply pin that current comes from, when the part has 2.
- `needs` lists the parts the datasheet asks for:
  `{"capacitor": {"from": "VIN", "to": "GND", "farads_min": 4.7e-6}, "page": 10}`,
  with `"effective": true` when the datasheet asks for the capacitance
  that is left under voltage, and
  `{"inductor": {"from": "SW", "to": "FB", "henries": [0.7e-6, 2.64e-6]}, "page": 9}`.
  An inductor's need holds `henries`, the least current it saturates at
  as `amps_saturation_min`, or both.
  An end that names a `feedback` pin is the output's net. `from` and
  `to` are 2 pins, and a need asks for more than 0.
- `switching`, for a switching regulator:
  `{"topology": "buck", "hertz": [1.5e6, 1.5e6], "page": 5}`, and
  `efficiency` when the datasheet states one. The topology is 1 of `buck`,
  `boost`, `buck-boost`, `inverting`, `sepic`, `flyback` or `cuk`: the
  command works out a buck's inductor, and reads every topology's
  `efficiency` (a load's power through it, and the SIM gate's least heat).
  A buck whose datasheet prints no efficiency gives `ohms_on`,
  `{"ohms": 27.6, "page": 14}`, its own switch's greatest RDS(on) at 25 C.
  `node` names the pin its inductor stands on where that is no `switched`
  pin: a high-side switch's SOURCE pins, which are its `ground` too.

`operating`, `{"max", "row", "page"}`, is the greatest temperature the maker rates a
part at, for a resistor, a capacitor, an inductor, a ferrite, a fuse, a
link, a switch, a thermistor and a varistor. The board's greatest ambient
is held to it (`part.temperature`), less the margin the pack names. The
commercial pack names one for a ceramic, a film and an electrolytic
capacitor, a trimmer and a thermistor: without `operating` those are not
judged. Any other part without it stands in a note of the report, since
its ratings are then taken as printed at any ambient.

Recorded and held to nothing yet: `volts` of a ferrite; `amps` of an `output`, `io` and `open_drain` pin; `watts` of a
transistor; a capacitor's `dielectric`. A connector's facts take no
rating.

## How the command reads a circuit

- Each net has 2 spans. The first is every voltage it can stand at, with
  its sources on or off: a rating is held to it, and 0 V is always inside.
  The second is what its sources hold it to while on: a supply pin's
  working range is held to that.
- A part marked DNP in the schematic is not on the board: it stands in no
  line, and a note of the report names it.
- A pin is judged against what every other pin puts on its net, never
  against its own drive. Another pin of its part is another source: a
  regulator's sense pin stands the output its own divider sets. A limit
  that follows a rail is judged with the rail at the end where the limit
  is tightest. A least limit that follows a pin is judged where the pin's
  own sources hold it while on: with every source off, no limit between 2
  pins is broken. Of 2 limits on 1 end, each is judged on its own. A
  signal pin inside its limits is then held to the range its datasheet
  recommends, when its facts state it.
- A datasheet's limits are against the part's ground pin. Where that pin's
  net is not at the board's 0 V, each limit is taken from that pin: a part
  on a negative rail, a part that floats on a cell.
- A net the project states has its source off the board. A resistor to a
  higher rail lifts it when that source is away: a pull-up to 5 V puts 5 V
  on a signal stated at 3.3 V. What its source holds it at stays as stated.
- While its sources are on, a net that 1 resistor alone feeds stands at
  the net behind the resistor, less the drop of what its pins take: a
  supply pin behind its filter resistor is held to its working range.
- A transistor's drain current, a diode's forward current and the
  current through a fuse, a ferrite and a switch are held to the current
  `ratings.json` states for the part. A rating the datasheet gives at 2
  temperatures is read at the project's ambient. Neither pack holds a
  rule for a ferrite or a switch: each is held to its own rating. A fuse
  is held by its style: NASA's pack holds a `fuse.cartridge` to the row of
  its table 4 that lists its rating, ECSS's pack holds a `fuse.cermet` to
  its table 6-17 and grants every other fuse no share (clause 6.17.1a),
  and NASA's pack holds every other fuse to its own rating
  (`rules/ratings/README.md`, "A fuse"). A fuse the pack grants no share,
  as a cartridge fuse whose rating table 4 does not list (6.3 A), fails
  over its own rating; under it, its derating is not judged. A stated
  current whose part has no current rating in its facts is not judged.
- The nets a wire joins are 1 node: a fuse, a ferrite, a link, a 0 ohm
  resistor, an inductor. A part between 2 nets of 1 node has 0 V across
  it, and its line says `2 nets that a wire joins`.
- A resistor whose current or voltage `ratings.json` states holds its 2
  nets within its drop of each other, whichever way the current runs:
  3.8 A through 20 mohm of 1 % is 76.8 mV. Where a source holds 1 of the
  2 nets, the other is held within that drop of it: the pins behind a
  shunt are judged. A part between the 2 nets stands the drop, and a
  limit between 2 pins on the 2 nets is judged with it. Such a line
  names the resistor: `R7 holds the 2 nets within 76.8 mV`.
- A resistor does not move a net a source holds; a released output follows
  its pull-up. A divider's tap is solved at the corners of its tolerances.
- A resistor is judged with the greatest voltage between its 2 nets. In a
  divider or a row of resistors that nothing else loads, that is its
  share, solved with its nets at the corners of the tolerances. 2 kinds
  are judged with their current: one whose current `ratings.json` states,
  and one that alone feeds supply pins, which carries what the facts of
  those pins say they take.
- An entry that gives a pin's name to another number than the symbol does
  fails: every line of the part would be judged on the wrong net.
- A transistor's channel and a switch may conduct: their 2 nets can meet.
  A diode lifts its cathode. A fuse, a ferrite and an inductor are a wire,
  except an inductor behind a `switched` pin: it carries the average,
  which is the regulator's output. A diode that 2 sources hold forward
  fails: nothing limits its current.
- An output a divider sets is the reference times (1 + top / bottom), at
  the 4 corners of the reference and the tolerances. The top resistor ends
  on the output and the bottom one on a net at 0 V, or on one a link joins
  to it. A high-side buck's divider may end on the part's own ground pin on
  the net it switches (LNK3205's S): its output and its feedback pin are
  then read above that pin. State the rail behind its inductor in `nets`,
  and the inductor's peak current under `parts`. Any other divider is not
  judged. The report's notes hold the sum.
- A rail is the nets a current reaches without passing a resistor. A diode
  is passed from its anode to its cathode only. The rail's load is the
  `amps` of each supply pin on it, each current `ratings.json` states for
  a pin there, and each resistor's current as the resistor itself is
  judged. A part with no facts, or a resistor with no number, makes the
  load unknown: the line then fails only when what is known is over the
  limit, as `its loads take at least`. A linear regulator passes its load
  to its input; a switching one passes its load's power, over its
  efficiency (0.9 when its facts state none). A regulator on a net the
  project states shares its loads with that source: a note, and no line.
- A buck's inductor is held to the load plus half the ripple, at the
  greatest input, the least frequency and the least inductance. 2
  inductors side by side carry half the load each.
- A support part stands where the datasheet asks when it joins the 2
  nodes: a fuse, a ferrite, a link or a 0 ohm resistor before it is a
  wire. A part with no facts there is not judged, and is not absent.
- The capacitors between 2 nets are shared: each need takes its own, in
  the order of the parts, and the one that finds too little left fails.

## What it does not judge

Transients, ripple current, a part's temperature, the current in a pin or
a track, a regulator's dropout, the order rails come up in, and anything
of the board: spacing, placement, a capacitor's distance to its pin. A run
that holds says the steady voltages and the stated currents are inside the
ratings the facts hold, and no more.

4 readings are coarser than the circuit, and can fail a part that is
sound. Check such a line by hand before the design changes:

- 2 nets that 1 source moves together are subtracted at their extremes.
  `parts` states the voltage of a part of 2 pins between them.
- A resistor whose network of resistors holds a part that takes a
  current, as a supply pin on a divider's tap does, is judged with the
  greatest voltage between its 2 nets, which may be more than it stands.
  `parts` states its current.
- A part that conducts 1 way or in 1 state is read as able to join its 2
  nets at any time: the transistor of a level shifter, a zener that clamps
  its node, an LED behind its resistor.
- 2 needs on 1 pair of nets take their capacitors in the order of the
  parts' references, each in its own unit.

## Changing the engine

`tools/ratings.py` keeps a mutation list, as a firmware does (PROCESSES.md
P18): `tests/ratings_mutations.py`, single changes that the ratings tests
must each fail on. After any change of `tools/ratings.py`:

1. Run `python -m pytest tests/test_ratings_mutations.py -q`. It runs in
   `make verify`, in about 11 s. A line `the old text stands 0 times`
   names a mutation whose text the change moved: write its `old` and
   `new` again from the engine as it is now, in the same commit. A
   `SyntaxError` names a `new` that no longer compiles: correct it.
2. Run `make mutate-ratings`. It takes minutes and is not in `make verify`:
   run it before a commit that changes `tools/ratings.py`, and in a
   change's review. Each line starts with the mutation's state:
   - `caught`: a test failed on it. Nothing to do.
   - `SURVIVED`: no test failed. Write the test that does, in
     `tests/test_ratings_edges.py`, with the mutation's name in its
     docstring. Then run `PYTHON=<venv python> python3 tools/workcenter
     mutate . --mutations tests/ratings_mutations.py --only <NAME>` and see
     `caught`. A change that no test can catch, since the engine gives the
     same answer for every input, moves to `EQUIVALENT` with the reason.
   - `mutate: anchor:` before any run: step 1 was skipped.
   - `fails before any mutation`: the tests fail on the engine as it is.
     Make them pass first.
3. A new branch of the engine gets mutations of its own in the list,
   named for what they change, and each is caught.

The last line, `mutate: N mutations, N caught, 0 survived, 0 did not
build`, and exit code 0 are the pass.

## Done when

`workcenter ratings <project> --strict` exits 0 and prints `RATINGS HELD`,
every entry of `library/facts/` that the run used has a `second_reader`
date, and each `accepted` entry is the owner's.
