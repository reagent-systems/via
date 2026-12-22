---
name: Simulate
description: Runs ngspice on the project's sim decks and holds every measured value to its bound, as written and at each corner of temperature and part tolerance; checks switching frequencies against measured resonances; writes decks that run on any machine.
---

# Simulate

The SIM gate runs every `sim/*.cir` deck in the project with ngspice in
batch mode and compares printed values against `sim/<deck>.expect.json`.
It runs each deck as written, then at every corner `sim/corners.json`
names. A circuit meets its spec when every bound holds at every corner.

## When

- A circuit has a measurable spec: a voltage, a gain, a cutoff, a
  settling time.
- Before layout, so the values on the schematic are right before they
  become copper.
- A part switches: a regulator, a PWM output, a charge pump, a clock.

## Inputs

1. `sim/<deck>.cir`: an ngspice batch deck. It ends with a `.control`
   block that prints the values under test, then `.endc` and `.end`.
2. `sim/<deck>.expect.json`: `{ "<name>": { "min": <n>, "max": <n> } }`.
   A name is a variable the `.control` block prints as `name = value`,
   in lower case. A bound has `min`, `max` or both, and may carry
   `source`, `warn`, `req` and `"at": "nominal"`. The gate refuses any
   other key, so a misspelt one never passes as a bound.
3. `sim/corners.json`: the ranges every bound must hold over ("Corners").
4. `sim/frequency-plan.json`: what switches and what resonates ("The
   frequency plan").

## Steps

1. Name each deck element after the board part it models: `R7`, `C5`.
   Give every other element a word: `RCELL`, `LSTRIP`. The corners move
   an element named like a board reference by its kind's tolerance.
   `kicad-cli sch export netlist --format spice` gives each R, C and L
   with its nets and its value; copy the values from it. It writes every
   other part as a placeholder, so those lines are written by hand.
2. Write the `.control` block so each value under test is 1 line:
   ```
   .control
   op
   let vout = v(out)
   print vout
   .endc
   .end
   ```
   `print` writes `vout = 2.500000e+00`, which the gate parses. A complex
   value prints no measure: print its magnitude, `let hm = vm(out)`.
3. Write `sim/<deck>.expect.json` with the bounds from the spec, not from
   the first result. A limit that holds "at every moment" is measured over
   the whole run, from its start: `meas tran vmin min v(rail) from=0
   to=12m`. A window that starts later leaves the start-up out; the bound's
   `source` then names the requirement that allows it.
4. Run `workcenter sim <project>`. The record has `decks.<deck>.measures`
   (every printed value), `decks.<deck>.checks` (bound by bound),
   `decks.<deck>.corners` (each value's least and greatest), and
   `failures`.
5. A failed bound means the circuit misses the spec. Change component
   values in the design, change the deck to match, re-run. Do not widen
   the bound to pass.
6. An `errors` list that is not empty means ngspice rejected the deck or
   gave up on an analysis. Read `build/sim/<deck>.log`; the line number
   in the message points at the deck. An analysis that aborts
   (`Timestep too small`) fails the deck even when a later one completes.
7. Run `workcenter next <project>` when a line of the result is not
   clear. It names the fix for the first failure or warning.

## Decks a board asks for

A board can pass every gate with no deck while its schematic holds a
circuit an engineer would simulate. The SIM gate reads the schematic's
netlist and asks for 2 kinds of deck:

| Kind | The schematic holds | Template |
|---|---|---|
| `i2c-rise` | A net named SDA or SCL (a word of the net's name or of a pin's name on it: `I2C1_SDA`, `PB1/SDA`, `SCL2`) with a 2-pin resistor to a rail. A resistor is a `Device:R` symbol (`R_Small`, `R_US`, ...) or a reference `R<n>`. A rail is a net with a power pin on it that is no ground pin, or a name like `+3V3`, `VCC`, `VDD_IO`, `3V3`. A net named GND, VSS, VEE, 0V or COM, or one whose power pins are all ground pins, is ground: a resistor to it pulls down. | `templates/project/sim/i2c_rise.cir` |
| `load-step` | A part of KiCad's `Regulator_Linear` or `Regulator_Switching` library, or a part whose facts are of family `regulator.linear` or `regulator.switching` (a regulator drawn with a project's own symbol), on a board whose `ratings.json` states a load: a part or pin under `parts` with `amps` above 0. A current stated on the regulator's own input net, which its output does not reach by its facts, is no load of it. | `templates/project/sim/load_step.cir` |

The gate reads the root sheet and every sheet it names, in a subfolder or
not.

Not recognized: a line with no pull-up on this board, a bus by another
name, a regulator drawn with a symbol of another library, a load stated
anywhere but `ratings.json`. SPI and UART are not asked for. A resistor
array or network (`Device:R_Pack04`, `RN1`) on an I2C line is not read:
the gate prints `not judged: the I2C line SDA meets RN1 ...`, and no deck
answers it. Draw the pull-ups as 2-pin resistors to have them judged.

A deck answers a need by a line of its own: `* deck: i2c-rise SDA SCL`
names the nets it stands for, `* deck: load-step U1` the regulator. The
gate holds the line to the schematic:

- An I2C deck runs each pull-up of the nets it names by its reference, at
  the schematic's value (`R1 vdd sda 4.7k` for R1 4.7k), or runs another
  pull-up of the same value that stands for it. Otherwise it fails:
  `i2c_rise.cir: R1 is 4.7k in the deck and 47k in the schematic, on SDA`.
  A value the gate reads no number from (`{rp}`) is not judged.
- A load-step deck runs the regulator it names: an element `XU1` for U1.

1. Run `workcenter gates <project>`. A line `not judged: the I2C lines ...
   copy templates/project/sim/i2c_rise.cir` or `not judged: U1 (...) feeds
   the loads ratings.json states ...` is a deck the board asks for. It is a
   warning, and a failure with `--strict`.
2. Run `workcenter next <project>`. Its RUN line, `workcenter new <project>
   --deck <template>`, copies the template's deck and its expect file into
   `sim/`, under a name no file there has. Run it in a Linux or macOS
   shell, or on Windows in PowerShell or Git Bash. cmd.exe keeps the
   single quotes around a Windows path, so it does not run there.
3. Open the copy. Each `* fill:` line names 1 value: write the board's value
   on the line under it, then delete the `* fill:` line. The gate fails a
   deck that still holds 1: `i2c_rise.cir:9: still says fill: ...`.
   - I2C: the nets on the `* deck:` line, VDD, the pull-up by its reference
     and value, CBUS. CBUS is each device pin's capacitance (10 pF at most,
     UM10204 Rev. 7.0, Table 10, page 43), plus the traces, the connector
     and what plugs in: 400 pF at most (Table 11, page 44).
   - Load step: the regulator's maker's model (`.include`, "A vendor's
     model" below), its pins on `XU1`, the input voltage, the capacitors by
     their references, the light load and the stated load.
4. Check each bound in the copied expect file.
   - I2C: `tr` is Fast-mode's, 20 to 300 ns (UM10204 Rev. 7.0, Table 11,
     page 44). For a 100 kHz bus write Standard-mode's row: `max` 1.0e-6
     and no `min`. `isink_share` is 1 at most: the deck divides the current
     the pull-up asks for by the least a device sinks, 3 mA for VDD over
     2 V, 2 mA at 2 V or below (Table 10, page 43). For VDD at 2 V or below
     also set Ron to 0.2 x VDD / 0.002, as the deck's comment says.
   - Load step: each source says `fill:` until it names the regulator's
     datasheet: its load-transient row or figure, revision and page. The
     gate refuses a bound whose source still says `fill:`.
5. Run `workcenter gates <project> --strict`. Read each line:

   | Line | Do |
   |---|---|
   | `<deck>.cir:<n>: still says fill: ...` | Write the value line `n` names, then delete line `n`. |
   | `<deck>.expect.json: <measure>: its source still says fill: ...` | Write the datasheet's document, table or figure and page as the source. |
   | `i2c_rise:tr=4.23654e-07 not in [2e-08, 3e-07] (UM10204 ...)` | The pull-up is too weak for the bus: a smaller resistor, or less capacitance. Never widen the bound. |
   | `i2c_rise:isink_share=... not in [None, 1.0] ...` | The pull-up is too strong: a larger resistor. |
   | `<deck>.cir: R1 is ... in the deck and ... in the schematic ...` or `... has no line in the deck ...` | The deck does not run the board's pull-up. Write each pull-up as the schematic names it, with its value. |
   | `<deck>.cir: says ... load-step U1 and no line runs U1 ...` | Name the regulator's element `XU1`. |
   | `load_step:undershoot=... not in ...` | The regulator dips past its datasheet's load transient: more output capacitance, or another regulator. |
   | `not judged: the I2C lines ...` again | The `* deck:` line does not name the nets the line lists. Write them as the line spells them. |
   | `not judged: the decks the schematic asks for: ...` | kicad-cli wrote no netlist. Run `workcenter erc <project>` and fix what it says. |

`tests/boards/pass-sim-bus` holds both decks with a board's values;
`tests/boards/fail-sim-i2c-weak` is a 10k pull-up on 50 pF: 423.65 ns.

## Corners

A deck is written at 1 condition: 27 C, every part at its written value.
`sim/corners.json` names the ranges the board meets. The gate runs each
deck at every one. Copy `templates/project/corners.json` and fill it.

```json
{
  "temperature": { "values": [-20, 85], "source": "REQ-ENV-01: -20 to 85 C" },
  "tolerance": { "R": 0.01, "C": 0.2, "parts": { "R12": 0.001 }, "source": "the parts list" },
  "monte_carlo": { "runs": 100, "seed": 1 },
  "decks": { "mosfets": { "skip": "fitted models against their datasheets' 25 C rows" } }
}
```

| Key | What the gate does |
|---|---|
| `temperature.values` | 1 run for each value, with `.options temp=<value>` and the parts as written. |
| `tolerance.R`, `.C`, `.L` | A fraction: 0.01 is 1 %. Each element of that kind named like a board reference moves by it. |
| `tolerance.parts` | The same for 1 name: an R, C or L element, the DC value of a V or I source, or a `.param`. It wins over the kind. |
| `monte_carlo` | `runs` more runs. Each part is drawn evenly inside its tolerance, the temperature inside its range. `seed` fixes the draws. |
| `decks.<deck>.skip` | The deck runs as written only. The text says why. |
| `decks.<deck>.temperature`, `.tolerance`, `.monte_carlo` | `false` with `why`, or a block that replaces the project's for that deck. |
| `source` | Where the range comes from: a requirement, a datasheet, the parts list. The gate refuses a range without one. |

The gate picks the tolerance runs itself. No key asks for them.

| Runs | What |
|---|---|
| Each part alone | At both ends of its tolerance and half-way to each. A measure that peaks between the ends is followed toward its peak, for 5 rounds at most. |
| Every combination of the ends | Each part low or high, at the deck's own temperature and at each named one. The gate runs them when they are 64 runs or fewer. 4 parts over 2 temperatures: 16 x 3 = 48 runs. |
| The worst case | Above 64 runs. For each bound, 1 run with every range at the end that pushed its measure furthest alone. The gate then warns: 2 parts off together can hide a miss, so name `monte_carlo`. |

1. Take the temperature range from the requirement that states it. A
   wider range is a new requirement, not a habit.
2. Take each tolerance from the part's datasheet. Name a part under
   `parts` when it differs from its kind: a 0.1 % divider, a 20 % cell
   resistance. A supply's spread is named there too, by its source:
   `"VBAT": 0.05`.
3. Give each part its temperature behaviour in the deck: a resistor's
   coefficient from its datasheet (`R1 a b 10k tc1=100u`), a model that
   carries temperature. The gate warns when no measure of a deck moves
   with temperature: such a deck proves nothing about heat or cold. A deck
   that `sim/thermal.json` names is not warned: its corners' temperature is
   the ambient its junctions are judged at.
4. A bound holds at every corner. 2 kinds hold as written only: a bound
   with `warn` (a model against its datasheet's row, which is stated at
   the row's own conditions), and a bound that says `"at": "nominal"`.
   The second needs a `source` that says why; the gate refuses it without
   one.
5. 2 parts written from 1 `.param` move apart: each is scaled where it
   stands (`{(rdiv)*1.05}`). A `.param` that `parts` names moves as one,
   and the parts written from it move with it.
6. A value the deck sets again in `.control` moves with its part. The
   corner scales `alter rcoil 0.8`, `alter rcoil = 0.8`,
   `alter @rcoil[resistance] = 0.8` and `alterparam`. Write that value
   as a number: the gate fails on `alter r2 = $&rv`, which it cannot
   scale.
7. A deck that sets its own temperature in `.control` fails its
   temperature corners. So does an element held at its own temperature
   (`temp=` on its line). Remove the setting, or set the deck's
   `temperature` to `false` with `why`.
8. Write 4.7 k as `4.7k`. ngspice reads `4k7` as 4 k and says nothing;
   the gate fails the deck and names the value.
   Likewise 1 parameter to an `altermod` line, as a corner that
   switches a part to its maximum model does: ngspice 42 applies the
   first parameter of `altermod M vto=1.0 kp=550` and drops the rest
   without a word. The gate fails the deck and names what it dropped
   (M172).
9. Print each measure once. A name printed 2 times with 2 values is
   judged on each value.
10. Write a part in the deck, not in a file the deck includes. A corner
    reads the deck's own lines; the gate warns about a part it finds in
    an included file of the project. A part inside a `.subckt` placed
    more than once moves in every copy together, and the gate says so.
11. Read a failure as `<deck>:<measure>=<value> at <corner> (and N more
    corners) not in [min, max]`. The corner names the temperature and
    each part's end.
    `workcenter sim <project> --deck <deck>` prints every value with its
    least and greatest corner and its `margin`: the least distance to a
    limit at the worst corner. It also prints the elements no tolerance
    moved (`at its written value in every run: LCABLE`). An element with
    a word for a name moves only when `parts` names it: name each whose
    value has a spread, a cable, a cell, a contact. A corner ngspice did
    not finish names its first error and its log: `... 1 error lines:
    Error: measure f_lo when(WHEN) : out of interval (log <path>)`.
12. `--nominal` runs the decks as written only, for a quick look. The
    result names the corners as not run; such a run closes nothing.
    `--jobs N` sets how many corners run at once.

What a corner cannot move: a tolerance inside a maker's model. A range
that pushes a measure 1 way across its span has its worst case at an end.
The half-way runs, the combinations and the Monte Carlo draws look for
the rest.

## The frequency plan

2 parts that switch at 1 frequency put their energy on 1 line of the
spectrum. A line that lands on a resonance is amplified by it: a 1 A
load at a third of a filter's resonance swings a 5 V rail by 6.8 V while
the rail's average stays inside its bound (`tests/boards/fail-freq-overlap`).
`sim/frequency-plan.json` names what switches and what resonates. Copy
`templates/project/frequency-plan.json` and fill it.

```json
{
  "sources": [
    { "name": "heater PWM", "hz": 1000, "tolerance": 0.01, "source": "config.h LH_PWM_HZ; HSI 1 %" },
    { "name": "I2C clock", "hz": [100000, 400000], "source": "UM10204 Table 11" }
  ],
  "resonances": [
    { "name": "cell strips with C5", "hz": "pdn.f_peak", "q": "pdn.q_peak", "source": "sim/pdn.cir" }
  ],
  "overlaps": [
    { "between": ["I2C clock", "cell strips with C5"], "evidence": "pdn_ripple.v_pp",
      "stimulus": "ICLK", "why": "the clock's edges at the peak move the rail 4 mV" }
  ]
}
```

1. List every periodic source: each PWM output, each regulator's
   switching frequency, each charge pump, each clock. Give its frequency
   with `tolerance`, or its range, and where the number comes from: the
   firmware's constant, the datasheet's row, the owner's spec in its own
   words. `tolerance` is the oscillator's. A frequency with none stated
   is taken as exact, and the band's `guard` is the margin.
2. Find each resonance with an `.ac` deck. For a supply rail, put a 1 A
   AC current source at the load: the rail's voltage is its impedance in
   ohms.
   ```
   I1 0 rail DC 0 AC 1
   .control
   ac dec 400 10 10Meg
   meas ac z_peak max vm(rail)
   meas ac f_peak max_at vm(rail)
   meas ac z_floor find vm(rail) at=10
   let half = z_floor + (z_peak - z_floor) / sqrt(2)
   meas ac f_lo when vm(rail)=$&half rise=1
   meas ac f_hi when vm(rail)=$&half fall=1
   let q_peak = f_peak / (f_hi - f_lo)
   print z_peak f_peak q_peak
   .endc
   ```
   Name the measures under `resonances`. The gate reads them at every
   corner, so a resonance moves with its parts' tolerances. Give that
   deck its corners: a resonance read from a deck that runs no corner
   fails the plan. Print each measure the plan reads at every corner: one
   that is missing at a corner fails, since its least and its greatest
   are not known. A rail's
   impedance has a floor at low frequency: the resistance of the cable and
   the inductor. The half height is taken above that floor. Taken from
   zero it can lie under the floor: the crossing then does not exist at
   some corner, the `meas` fails there, and the corner fails.
3. Run `workcenter sim <project>`. The gate finds each overlap: a
   source's harmonic (1 to `harmonics`, 10 unless the plan says) inside a
   resonance's band, or 2 sources that can run at 1 frequency. A band
   reaches `guard` (0.1 unless the plan says) or 1/(2 Q), whichever is
   wider, past each end of the resonance.
4. Remove an overlap first: move the frequency, move the resonance, or
   damp it. A changed value is another part: take its series resistance
   and its tolerance from that part's datasheet, not from the part it
   replaces.
5. Answer an overlap that stays. Write a deck that runs the source at the
   resonance and bounds what it does to the rail. Name it under
   `overlaps`: `evidence` is the bounded measure, `stimulus` the deck's
   element that runs each source. The gate checks that the element runs
   at the source's frequency with a harmonic in the band, or that 2
   elements run at 1 frequency. A resonance meets its source between the
   ends of its parts, where no end shows it. So the gate also runs that
   deck with L stepped against C between their ends, 2 % of a value at a
   step.
6. A PULSE with a period, or a SIN, on a V, I or B source in any deck is
   a source the plan names. Write a stimulus that is 1 event without a
   period.
7. Write a stimulus's frequency as a number. The gate reads the deck's
   text. It warns about a source whose frequency is a parameter or an
   expression, a PWL that repeats, an SFFM, an AM or a B source of
   `time`: no plan can place it.

The plan holds each harmonic against each resonance. It does not see an
edge that rings a resonance once: a transient deck with the real edge
shows that.

## A deck on another machine

A deck that includes a maker's model runs right only as the gate runs it.
Bare, the same deck stops with an error or prints another number with
exit code 0 (M105). `workcenter sim <project> --bundle <dir>` writes each
deck as a folder that plain ngspice runs anywhere:

| File | What |
|---|---|
| `run.sp` | The file to run: `ngspice -b run.sp`. It sets the mode the models need, changes to its own folder, then reads the deck. |
| `<deck>.cir` | The deck. Its includes point into `models/`. |
| `models/` | Every file the deck includes, translated where its library row says. |
| Other files | Each other file of the deck's folder, for a deck that reads one beside it (`source print_it.sp`, a file source). |
| `expect.json`, `measures.json` | The bounds, and the values the gate measured. |
| `README.md` | How to run it, the ngspice version, each model's part and revision. |

1. Send the folder, not the deck, to a person who runs it elsewhere.
2. The command runs each folder from a copy in another place and fails
   when a measure differs from the gate's, or when a file the deck
   includes is not there.
3. An earlier bundle in `<dir>/<deck>/` is replaced. A folder of that
   name that holds no `run.sp` is refused: name another folder, or remove
   it.
4. A translated model is a changed copy of its maker's file. Read the
   maker's notice before the folder goes to a third party.

## A deck by hand

Run one deck only through `workcenter sim <project> --deck <deck>`, never
with a bare `ngspice -b`. The command runs the deck the gate's way and
prints every value the deck printed, each beside its bound. A bare run in
`sim/` reads a vendor's model untranslated and in ngspice's own mode: a
PSpice current monitor read 3.0 V there where the gate reads 0.505 V
(M94).

1. `workcenter sim <project> --deck <deck> --keep --out <scratch>` leaves
   the run folder, `<scratch>/sim/run/<deck>/`: the deck with its includes
   made absolute, the translated models, the `.spiceinit` with the mode.
   It prints the command that reruns it: `env -C <run folder> ngspice -b
   <deck>.cir`.
2. Edit the copy in the run folder to probe a node or step a value, and
   rerun with that command. The project's deck stays as it is.
3. A number a writeup or a calculation quotes comes from `workcenter sim`
   or `workcenter verify` on the project's own deck, never from a probe
   run.

## A vendor's model

A part with a published model is simulated with that model, kept in the
project's `library/` and listed in `library/sources.csv` (`PROCESSES.md`
P27; `workcenter sources` checks the rows). Fetch a model the part has no
row for yet with `workcenter fetch <url> --to library/<maker>/<file> --mpn
<MPN> --row` (`--member` for a file inside a zip), then fill the row's
`Revision`, `Dated` and `Ngspice` from the file.

### A part's file and its row

The same steps keep a datasheet or a 3D body. Each step is 1 command.

1. `workcenter fetch <url> --to <project>/library/<maker>/<file> --mpn <MPN> --row`
   - `fetch: <url> ok, ... wrote ...`: the file is kept and its row written.
     Fill `Revision` and `Dated` from the `revision?` lines.
     Several of these may run at once (`&` in a shell): each row is
     appended under the library's lock, and none is lost. Never rebuild
     the rows by script.
   - `sources: started <path>`: the project had no `library/sources.csv`;
     this one is new, with the header
     `MPN,Kind,URL,File,Member,Revision,Dated,Subckt,Ngspice,SHA256,Checked,Note`.
     Nothing to do.
   - `fetch: <url> gave an HTML page ...`, `gave an empty file (0 bytes)`,
     `gave a file that starts ..., not %PDF`, `gave N of the M bytes its
     Content-Length names` or `gave N bytes, cut short inside a chunk ...`:
     the site served something that is not the file. Nothing was written.
     Go to step 2.
   - `fetch: <url> refused (HTTP 403) ...`: the site refuses
     Via's name. Never ask again under another name. Go to step 2.
   - `fetch: <url> gone (HTTP 404) ...`: find the maker's current URL and
     run step 1 again.
   - `fetch: <url> error (...)`: the site's answer could not be read.
     Go to step 2.
2. A person downloads the file in a browser, then:
   `workcenter fetch --file <downloaded file> --url <url> --to <project>/library/<maker>/<file> --mpn <MPN> --row`.
   The row records `--url` and the note `downloaded by a person from the
   URL; not fetched by Via` (a row written before 2026-11-19 says `not
   fetched by the workcenter`, and is read the same). For a zip, add `--member <name>`:
   the member is read out and kept, not the zip.
   - `fetch: <file> is an HTML page ...`, `is an empty file (0 bytes)` or
     `is a file that starts ..., not %PDF`: the browser saved something
     that is not the file. Download it again from the maker.
   - `fetch: no member '<name>' in <file>`: list the zip and give the
     member's name as the zip holds it.
   - `fetch: <file> (downloaded from <url>), ...`: done.
3. `workcenter sources <project>` judges every kept file of the board's
   parts. It needs a schematic and a parts file; until both exist it
   judges nothing, and steps 1 and 2 are the only check of the file.
   - `<project>: no KiCad project, schematic, board or sim/ directory found`
     or a `SKIP` line for `sources` that ends `no schematic in project`:
     nothing was judged. Run step 3 again once the board has a schematic.
   - A `SKIP` line for `sources` that ends `no parts file: name one with
     --parts or add <path>`: nothing was judged. Give the parts file with `--parts <file>`.
   - `<MPN> <kind>: <file> is an HTML page ...`, `is an empty file (0 bytes)`
     or `is a file that starts ..., not %PDF`: a row written before fetch
     judged bodies keeps the wrong file. It is the row's only problem; its
     SHA256 is not judged. Delete the file and its row, then run step 1
     again.

A number the deck needs from a datasheet's curve (a fuse's melting time at
a current, a MOSFET's safe operating area) is read from the PDF's vectors
with `workcenter curve <pdf> --page N`: the listing first, for the frame and
the curve's path, then `--frame`, `--x`, `--y` and `--at`. Cite the page and
the figure with the number.

1. Include it by its library path from the deck, as the vendor ships it:
   `.include "../../library/ti/TLV75533P_TRANS.lib"`. The gate runs the deck
   from `build/sim/run/<deck>/` with the model translated where its row's
   `Ngspice` column says (`ps`, `res-model`, `tolerance`, `params`: a
   doubled `PARAMS: PARAMS:` folded into 1); never edit the
   vendor's file.
2. Check the model before trusting it: drive it at its datasheet's own
   test conditions and print each electrical-table value, and bound each
   in the expect file with the table's min and max and a `"warn"` naming
   the row: `{"min": 0.975, "max": 1.025, "warn": "the model against its
   datasheet: IOUT at VSENSE 100 mV"}`. A warn bound outside is reported,
   and fails only `--strict`; a bound without `warn` is the design's.
3. Then drive it as the board does (the board's parts, its load, its
   supply's range) with bounds from the design: a firmware constant, the
   next part's operating range.
4. Where a model is off its datasheet, the datasheet governs: say so in
   the version's README with both values, and keep the warn bound so the
   next model revision shows whether it was fixed.

## A part with no model

A part whose maker publishes no model (a MOSFET, say) is fitted to its
datasheet's table in `sim/models/`, the project's own file, which needs no
library row; the `verification` skill gives the method. Check the fit as a
vendor's model is checked: every table row a `warn` bound, the rows the
fit did not use included.

## A part's value from its maker's data

A 10 uF ceramic capacitor on 3.3 V can keep under half its value, and an
inductor loses inductance with its current. The gate runs each deck
capacitor at its working voltage and temperature, and each inductor at its
current, from the curves in the part's facts (`library/facts/`, the
`ratings` skill). It takes a curve only from facts that name the part's
number in `mpn` or `mpns`, never by a `match` pattern (a series datasheet
covers every value), and whose source's `sha256` is a row of
`library/sources.csv` for that part. A share is above 0 and at most 1.5.
The fixture is `tests/boards/fail-sim-bias`.

| Key | Kind | Pairs |
|---|---|---|
| `kept` | capacitor | `[volts, share of the value kept]`, from the DC bias curve |
| `kept_celsius` | capacitor | `[celsius, share against 25 C]`, from the temperature curve with no bias |
| `kept_celsius_at` | capacitor | `{"volts": V, "kept": [celsius, share against 0 V and 25 C]}`, the maker's temperature curve at 1 bias (Samsung's BiasTCC) |
| `esr` | capacitor | `{"ohms": R, "hz": f}`, the series resistance at the frequency it was read at |
| `esl` | capacitor | `{"henries": L, "hz": f}`, the series inductance, where the maker gives a figure |
| `kept` | inductor | `[amps, share of the value kept]`, from the L vs current curve |

With `kept_celsius_at`, the share at its bias is the maker's combined
figure. Its shares are against the value at 0 V and 25 C, so at 25 C it
keeps about what `kept` keeps at that bias. The gate refuses a curve whose
25 C share is nearer 1 than that, a curve that does not reach 25 C, and
one with no `kept`. Between 0 V and that bias the temperature factor goes
from the 0 V curve's to the bias curve's in a straight line in volts.
That line is the gate's, not the maker's: the run says `not judged` for
it. Past the bias the factor stays the bias curve's. `esr` and `esl` go in series with the
capacitance in the run's copy; the curve reads the voltage across the
capacitance alone. Read `esr` at the deck's switching frequency, and say
in `note` between which points of the maker's graph. Never work out an
ESL from an impedance curve: enter `esl` only from a figure the maker
gives.

1. Fetch the maker's file: `workcenter fetch <url> --to library/<maker>/<file>
   --mpn <MPN> --row`. A maker that publishes the curve as numbers (a data
   page, a CSV) is read point by point. A curve in a PDF is read with
   `workcenter curve <pdf> --page N` from its vectors (P27 step 6). Never
   read a curve by eye.
2. Enter every point the maker gives, in the part's facts, with the file's
   SHA256 in `source.sha256`. Write in `note` which graph, its conditions
   and how each share was worked out.
3. Write the part in the deck by its board reference, at its nominal value:
   `C2 out 0 10u`, `L1 sw out 2.2u`. Write it in the deck's own lines: not
   inside a `.subckt`, not in a file the deck includes, at any depth: the
   gate does not rewrite those, and the part runs ideal. An inductor that a
   K element of the deck's top level couples runs ideal too (a warning, not
   a failure); a K inside a `.subckt` couples only that block's parts. With
   `uic` (on the `.tran` line or a `+` line after it), a capacitor's `ic=`
   goes to a 1 F capacitor whose current drives the part (`bc2_ic`,
   `cc2_ic` in the run's copy); that form carries no `m=`, `tc1=` or other
   parameter of the line, so such a part runs ideal. Without `uic` ngspice
   uses no `ic=`, and the gate takes it off; `m=` and the others stay.
4. Run `workcenter sim <project>`. The record names each part it ran on its
   data under `decks.<deck>.parts`, with its facts and its row.
5. Read each line:

   | The line says | Do |
   |---|---|
   | `<deck>:<measure>=... with the makers' data of C2 and L1; with them ideal it is ...; C2 alone on its data misses it` | The part named misses the bound on its own data. Fit a larger or a higher-rated part, or another dielectric, and enter its data. Never remove the data. |
   | `... with them ideal it misses it too` | The circuit misses the bound with any part. Fix the circuit first. |
   | `<ref> runs as an ideal part while the library holds its maker's data (...): no row of library/sources.csv ...` | Add the maker's file and its row (step 1), or correct `source.sha256` to the file's. |
   | `...: its facts speak of the symbol ...` | Enter the curve under the part number, not the symbol. |
   | `...: its facts name the parts by the pattern ...` | Enter the curve under the part number (`mpn`, or `mpns` for the part numbers of 1 value). |
   | `...: the file sources.csv:N keeps, ..., is not the one its SHA256 names` | Fetch the file again, or correct `source.sha256` and the row to the file's. |
   | `...: it stands inside .subckt ...` | Move the part into the deck's top level. |
   | `...: it stands in <file>, a file the deck includes ...` | Move the part from the included file into the deck. `<file> (from <other>)` is a file that `<other>` includes. |
   | `...: its ic= sets its starting current ...` or `...: its ic=... is no number ...` | The gate moves only a capacitor's `ic=` that is a number. Write the number, or take the `ic=` off and start the deck from its operating point (no `uic`). |
   | `...: its line also holds m=2, which the form the gate writes for an ic= under uic does not carry` | Write the part's whole value (`20u` for `10u m=2`), or start the deck from its operating point (no `uic`). |
   | `...: its kept_celsius_at keeps ... at 25 C, nearer 1 than ...` | Enter the curve's shares against the value at 0 V and 25 C, as the maker's data gives them. |
   | warning `not judged: C2's share at a temperature between 0 V and 5 V: ...` | The maker gives no curve between 0 V and the bias. If the working voltage is far from both, enter the maker's curve at a bias near it, where the maker gives one. |
   | warning `not judged: <deck>: <ref> runs as an ideal part ...: it is coupled by K..., and the gate models no coupled inductor's curve` | The deck runs the part at its written value. Check by hand that the core does not saturate at the deck's current: the coupled part's facts give its saturation current. |
   | `...: its value ... is no number and no expression` | Write the part's value as a number. |
   | warning `<ref>'s curve ends at ... under its rating` | Past the last point the deck holds the last share. Enter the maker's points up to the rating if the maker gives them. |
   | warning `<ref> runs on its maker's data, and whether that is its maker's file is not judged: ... keeps no file` | Keep the maker's file in the library with its row's `File`, when its terms allow. |
   | warning `not judged: C2 and L1 hold their makers' data, and no deck element carries their reference` | Name the deck's parts by their board references (step 3). |
   | warning `not judged: C2 and L1 hold their makers' data, and no deck holds a capacitor or an inductor` | The decks run no capacitor and no inductor. If a deck models one in another way (a subcircuit, a B source), write it as the part, by its reference. |
   | warning `not judged: whether C2 and L1 run on their makers' data: ... the project has no schematic ...` | The schematic gives each part its number. Draw it, or run the decks of a project that has one. |
   | warning `not judged: whether ... : ... kicad-cli ...` | Install KiCad (`sudo ./install.sh`) and run again. |

6. A corner moves the written value by its tolerance, and the curve applies
   on top. A temperature corner moves `kept_celsius` and `kept_celsius_at`
   with it.

What it does not do: an inductor's temperature, its DC resistance and a
coupled inductor's curve; a capacitor's ESR at more than 1 frequency.

## A bound that serves a requirement

In a project with a verification package (P28), a bound names its
requirement: `{"req": "REQ-USB-05", "max": 30.0, "source": "..."}`.
`workcenter verify` checks the name exists. A requirement the design fails
gets no bound: the package's traceability table says FAIL.

## A part's temperature

A part that dissipates power heats its junction above the ambient. The
gate computes the junction at every run it judged, the deck as written
and each corner, and holds it to the derated limit of the project's
rating pack, never above the maker's own maximum (`junction_max`, or
`junction_operating`, the recommended operating junction, where the facts
give it: where they do not, the printed line says so). The line `rating pack ...` names the pack and its document. The
sum is TJ = TA + RthetaJA x power (TI SPRA953D, section
1.1, equation 1, page 2). TA is the run's temperature: the deck's own, or
the corner's. `tests/boards/fail-sim-thermal` is a worked example.

Read what the sum rests on. EIA/JESD51 defines how RthetaJA is measured,
on a test board. SPRA953D, section 1.1, page 2, calls equation 1 a
misapplication on a system board, with erroneous results: the test board
is the heat sink, and RthetaJA changes with the board. Section 1.2, page
3: a JEDEC 2s2p board gives a best case, a 1s board a typical one, and
as much as a 50 % RthetaJA variation comes of that choice alone. So a
part the gate holds is held on the datasheet's board, and the facts name
that board for each figure. The 2s2p figure is SPRA953D's best-case
estimate, not a bound: a part held on it is held with no margin, and its
`thermal` line says so. The 2s2p board carries 2 buried planes, so its
figure is taken once only on a board of 2 inner copper layers or more
(the gate reads them from the `.kicad_pcb`); on a board of fewer, or with
no board to read, it is taken 2 times, as one on no named board is. The 2 boards are `1s0p` (the low-k board of
JESD 51-3) and `2s2p` (the high-k board of JESD 51-7), as SPRA953D names
them (table 3-1, note 11, page 9). Every printed `thermal` line names
the board. JESD51 itself was not read: JEDEC refused Via's client name.

Many datasheets name no board: TI's thermal tables often cite SPRA953
only "for more information about thermal metrics", which names no board
for them. Write no `boards` then, and never delete a figure the datasheet
gives. A maker that prints its thermal figures in another document than
its pins (Nordic's Hardware Design Guidelines beside its Product
Specification) gets `"source"` inside `thermal`, written as the entry's
own, with that document's file and SHA256 and its `library/sources.csv`
row: `page` is then that document's page, and every line cites it. The gate takes a theta_ja whose board the facts do not name 2
times: TJ = TA + 2 x RthetaJA x power. That figure may be the 2s2p best
case, and figure 1-1 of SPRA953D (section 1.2, page 3) counts its 50 %
shift from the 1s figure: SOIC 8 Cu, 216 C/W on 1s against 108 C/W on
2s2p. So the 1s figure can be 2 times the 2s2p one, and the factor is 2,
not 1.5. The part is held only when that junction is under the limit;
over it, the part fails, and its line says `taken 2 times` with the
source. The record names the board `unnamed` and carries `margin`, and
`assumes` says so. This is stricter than a named figure, which is taken
once. Any other figure on no named board (theta_jc, theta_jb, psi_jt,
psi_jb) still holds no part: SPRA953D bounds the board's effect on
RthetaJA alone.

Where the project knows the case, the board or the package top's
temperature (measured, or computed by `workcenter copper`), the gate takes
the junction from it: TJ = T(PCB) + psi_jb x power (SPRA953D, section
5.1, equation 9, page 11), TJ = TC + psi_jt x power (section 3, equation
8, page 8). theta_jc puts all of the power through the case, so the
junction it gives is above the real one (section 2.2, equation 4, page 7).
SPRA953D calls theta_jb useful for a first-pass estimation only, and gives
no bound on the junction it gives (section 4, page 10), so a junction from
theta_jb holds no part. Prefer psi_jb or psi_jt.

Which path a part takes (each named below):

| The part | Its path | What holds it |
|---|---|---|
| Fewer than 2 nets that reach another part; a switch or jumper of KiCad's own libraries | exempt | nothing to hold |
| Copper the board marks out of the BOM and the placement files, no 3D body, copper pads alone with no paste, no facts but a test point's, a mechanical part's or a connector's, no symbol of KiCad's but its mechanical, connector, jumper or net tie libraries | not asked | the EXPORT gate's BOM and placement file both leave it out |
| A resistor (2 pins, a 4-pad shunt's `terminals`, a trimmer's `wiper`), capacitor, inductor, ferrite, fuse, link, switch, crystal, varistor; each element of a part of several (`SL/X`) | covered | its ratings line holds |
| A connector (KiCad's connector symbols or footprints, or facts of kind connector), on any footprint | covered, or asked | its own facts under its `parts.csv` row's number, `contact` from the maker's document its library keeps, and ratings holding each stated contact current (`connector.current`); a source pin that alone feeds its net states no less than the net's stated loads, and source pins side by side each their share, where `contact` gives the maker's `loaded` rating |
| A regulator, charger, load switch, driver, amplifier that drives a load, any transistor, rectifier; a part on KiCad's driver, transistor, regulator or power symbols; any part whose facts give `thermal` | (a) or (b) | a row of `sim/thermal.json`, or the tool's bound |
| An IC that regulates, switches and feeds no power (a module, a memory, a sensor, a microphone, a display), a relay, an LED at a current its curve rates (an LED with `thermal` too, where (b) finds no bound), a clamp (a TVS, an ESD array) whose nets stay under its working voltage | (c) | its facts' `ambient` (a row that names the ambient, the free air or the environment), and ratings holding every line of it; a clamp's reverse current and `theta_ja` too |
| Anything else | fails | its line names the step |

Every fitted part is asked (the owner's decision of 2026-12-17: nothing
is recognised). The gate takes out only what it shows carries no heat
that matters, by what the part is on the board, never by what it is
called:

- Exempt by nature: a part whose pins stand on fewer than 2 nets that
  reach another part (a mounting hole, a fiducial, a test point, a logo:
  every current it passes enters and leaves at 1 potential); a switch or
  a jumper whose footprint is of KiCad's own switch, jumper, net tie or
  battery holder libraries, whose symbol is of KiCad's own switch or
  jumper libraries, and whose facts, if any, call it a switch or a link.
  A part on an IC's, a diode's or a transistor's package is never one, by
  its symbol or its facts. No connector is exempt (M387): a regulator
  drawn with a connector's symbol on a header's footprint, with no facts,
  passed as one.
- A passive, covered by `workcenter ratings`: a resistor, a capacitor,
  an inductor, a ferrite, a fuse, a link or a switch by its facts, on 2
  pins and no IC's,
  diode's or transistor's package, is covered when ratings holds (hold
  or accepted) its line from those facts: `resistor.power`,
  `capacitor.voltage`, `inductor.heating` (the loads of a buck's rail, or
  the current `ratings.json` states, against `amps_rms`),
  `ferrite.current`, `fuse.current`, `link.current` (a 0 ohm part's
  stated current against its `amps`) or `switch.current`. ratings holds no power or current
  line of a capacitor (the packs derate a capacitor by its voltage) and
  no line of a crystal (one on KiCad's Crystal footprints is covered by
  its facts read alone): their ripple's and their drive's heat is held
  by no line, and the gate's line says so. A line not judged leaves the
  part asked, with ratings' own words: state what it lacks (a capacitor
  between 2 nets that move together, as a bootstrap capacitor's, takes
  the volts across it as `parts.<ref>.volts`). A line ratings fails
  covers nothing: the part is over its rating, and SIM fails on it.
- Every other part (an IC, a module, any diode, an LED, any transistor,
  a relay, anything unknown) is held by (a), (b) or (c), or fails, plain
  or `--strict`:
  - (a) judged: a thermal figure in its facts and a row in
    `sim/thermal.json` whose measure the gate judges at every run, held
    to the floor below wherever one can be worked.
  - (b) bounded by the gate itself, from held facts and `ratings.json`
    alone, with no deck: its greatest heat times its facts' `theta_ja`
    (2 times on no board its facts name, as a row's), from the greatest
    ambient `ratings.json` (`ambient.max`) or `sim/corners.json` states,
    under its limit. An IC's greatest heat is taken from its lowest pin
    (its ground, or a negative supply's least volts): each supply pin's
    greatest volts above that (its net's in `ratings.json`, else its own
    `abs`) times its `amps`, plus each output, io, open drain, switched or
    feedback pin's current (`ratings.json`'s on the pin, else its facts'
    `amps`) times the part's whole span, and each regulated pin's current
    times the most it drops from its supply on either side (a negative
    regulator's |VI| - |VO|), from its net's span, which `ratings.json`
    must state (a charger's cell stands under its set voltage); an input
    or analog pin, what its net can bring into it: a datasheet types a
    sink pin as an input as often as not, so a resistor on its net brings
    its far net's volts over its least ohms, a connector's pin with a load
    outside the amps `ratings.json` states for it, another IC's driving
    pin its current; a pin tied to a rail takes its own input current, and
    a part on its net nothing bounds leaves no bound. A digital part has
    no bound: its supply current is static, and its switching power (Cpd
    x V^2 x f) rests on a frequency no held fact states. A diode's or an
    LED's: the current `ratings.json` states through it times its
    `volts_forward` at a current no less, plus its rated reverse voltage
    times its `amps_reverse`, per unit, the reverse current at a
    temperature no lower than the junction the bound gives (write the
    datasheet's hottest row: a Schottky's grows many times with its
    junction); a clamp's, where ratings holds its `diode.standoff` line:
    its standoff times its `amps_reverse`. A MOSFET's: its rated VDS (or
    the most its 2 nets' spans put across it) times its stated current. A
    bipolar, and any other kind, has no bound: a row holds it. A bound
    over its limit names what it took from the facts' limits (a rail's
    `abs`, a pin's facts current): state those in `ratings.json` first.

- (c) held by its maker's operating ambient (the owner's brief of
  2026-12-18), for a part whose heat its own rated operation sets, not a
  drop the circuit chooses: its facts carry `ambient`, {"max", "row",
  "page"}, the datasheet's operating ambient maximum with the row's name
  as printed; the part passes when the greatest ambient `ratings.json`
  states is at or under it and ratings holds every line of the part with
  none failed or not judged: each supply pin inside its `operating`
  range (`supply.range`), each output, io or open-drain pin that drives
  a current with that current stated as `parts.<ref>.<pin>.amps` and
  under its facts' `amps`, an LED's stated current under what its
  `derating` curve keeps at the ambient, a relay's `relay.coil` (its
  coil's greatest voltage at the temperature the maker rates it at, past
  that on its `coil.derating` curve) and `relay.contact` lines. Where the
  maker gives a derating curve, it governs: `derating`, {"of", "points":
  [[celsius, share]], "figure", "page"}, read with `workcenter curve`.
  The row must name the ambient, the free air (TA) or the environment
  ("Environmental Condition, Temperature, Operating"); a storage, a
  junction, a case, a board's, a die's or a channel's row, and an
  "operating temperature" that names none of them, is refused when the
  facts are read. (c) is refused, whatever the facts say, for a part
  whose heat the circuit sets: an IC of family `regulator.linear` or
  `regulator.switching` or with a `switching` term, a symbol of KiCad's
  driver, transistor, regulator or power libraries, a pin of role
  regulated, switched or feedback; a driving pin that reaches, on its net
  or past a link, a fuse, a ferrite, a switch, a shunt or a resistor in
  series (up to a net another part holds up), another IC's supply pin, a
  connector's pin with a load behind it and no resistor before it, an LED
  with no resistor before it, an inductor, a relay's coil or a
  transistor's channel; a pin of any other role that alone holds such a
  net up (a module's power out written as `supply`); any transistor or
  rectifier. A load behind a resistor takes what the resistor lets
  through, as an LED does: the pin is held by the current `ratings.json`
  states through it (an ADC input that reads a field loop through its
  series resistors). A resistor from a net another part holds up (a
  pull-up, an RC filter's resistor from a rail) holds a net up too: an
  input on a pulled-up line, and 2 supply pins on a filtered rail, are
  read by their roles. 2 supply pins on a net no
  part's facts hold up (a flash fed by its processor's VDD_SPI written
  as a supply) are not judged: either may feed the other, so write the
  pin that feeds the net by the role its datasheet gives it (regulated,
  switched or output) in its part's facts (M390). Such a part needs its
  junction: choose one whose maker prints a thermal figure, or change the
  netlist (an LED's resistor between the pin and the LED, a supply from a
  rail). A part with no facts, or a connector's pin whose facts give no
  `outside`, on such a path is not known, and the part is not judged
  until its facts say. A part whose facts give `thermal` is judged by
  junction, never by (c), but an LED (b) finds no bound for whose maker's
  forward-current curve stands in its facts.
- (c) for a clamp (a TVS, an ESD array; facts of kind `diode.clamp`),
  M389: below its working voltage (VRWM) a clamp conducts only its
  reverse current, so its steady heat is at most that current times the
  volts across it, for each of its diodes; surges, which its rating is
  for, are no steady heat. Its facts give `ambient` (the operating
  free-air row), `amps_reverse` (the greatest reverse current at a
  voltage and a temperature: write the row that holds over the operating
  range) and `theta_ja` ({"value", "row", "page"}); it is held when
  ratings holds its `diode.standoff` lines, no diode's nets reach past
  `amps_reverse`'s volts or its working voltage or stand forward, the
  reverse current's temperature is no lower than the board's greatest
  ambient, and that ambient plus 2 x `theta_ja` x the heat is at or
  under its operating ambient. Over its working voltage, or forward, it
  conducts and the circuit sets its heat: refused. TI's TPD2E2U06
  (SLLSEG9C, page 4) prints no junction maximum; its section 6.5 holds
  over the operating free-air range: IIO under 10 uA at VRWM 5.5 V, TA to
  125 C, RthetaJA 308.3 C/W (DCK): on USB's D+ and D- at 3.6 V, 72 uW and
  0.044 C of rise. Its only power rating, PPP 75 W for 8/20 us (page 3),
  is a surge's.
- A connector held by its contacts, on any footprint (a header, a USB
  receptacle, a DDR5 or PCIe slot, a board-to-board joint), and only so
  (M387): a part on a symbol of KiCad's connector libraries or a
  footprint of its connector or terminal block libraries, or with facts
  of kind connector, is held only by facts of kind connector that name
  the part number of its `parts.csv` row in `mpn` or `mpns` (a `match`
  pattern holds it only as the maker's ordering code: `ordering`
  {"code", "page"} gives the code as the document prints it, a `_` for
  each place the buyer picks, and the pattern keeps every letter of it,
  M395: "*" and "TLV*" held a regulator drawn as a header), whose
  `contact`, {"amps", "page"}, the maker's rated current per contact
  (and `derating` where the maker prints one), comes from a maker's
  document (M396): a PDF or a kept maker's page that a `datasheet` or
  `page` row of `library/sources.csv` names with the file's SHA256 as
  `workcenter fetch` keeps it, or a document of Via's references index;
  no other file of `library/` is one, `sources.csv` itself and a junk
  file included. Each pin on a net through which a
  current flows stated as `parts.<ref>.<pin>.amps` and held by ratings
  (`connector.current`). A connector with no facts, no `parts.csv` row,
  facts that name another number, no `contact` or a document the
  library does not keep is asked and fails. A maker who rates some pins
  apart is written as `contact.groups`, each {"numbers", "amps",
  "together"}: `together` for pins in parallel rated as 1 (GCT's "5.00A
  collectively for VBUS pins"), each pin's stated current then held to
  the group's rating where the group stands on 1 net, and not judged on
  several. A source pin that alone holds its net up states no less than
  every current `ratings.json` states drawn from that net, an IC's
  supply pin there counted at its facts' `amps` and a linear regulator's
  with the loads stated beyond its output (M394), and another
  connector's pin there must state its own. Several source pins of 1
  connector on the net each state the whole over their count, only where
  the facts' `contact` gives `loaded`, the maker's rating of each contact
  with that many carrying at once; ratings then holds each to it. With no
  such rating the share is not the maker's word, and the connector is not
  judged (M414). Facts of a connector, a relay
  or a passive never speak of a part on KiCad's IC, transistor or diode
  symbols. The tool cannot know a part's identity beyond its `parts.csv`
  row: facts copied from another part under the fitted part's number,
  or a rectifier written as a clamp, is the designer's word against the
  part fitted.
- A current the netlist fixes (M388): a resistor, or resistors in series
  (with links, fuses, ferrites, inductors and a MOSFET's channel, each
  taken as 0 ohm) between 2 nets whose volts `ratings.json` states
  passes at most the greatest volts across over the least resistance its
  facts give (value x (1 - tolerance)). A net between 2 parts of the
  chain holds no other pin that may take a steady current (a capacitor,
  an IC's input, a MOSFET's gate leave it whole); a diode or a bipolar
  transistor ends the chain, as the netlist fixes no junction's drop. A
  current `ratings.json` states under that figure, for a part of the
  chain or a pin of it, fails the part with the worked figure, whatever
  else holds it: the bound, the floors and a row read the stated current.
  State the greatest the netlist lets through.
- Copper that is no fitted part: a footprint the board marks out of the
  bill of materials and out of the position files, with no 3D body and
  copper pads alone, none of them with paste (a solder joint between
  tiles, a touch electrode, an edge pad), with no facts but a test
  point's, a mechanical part's or a connector's and no symbol of KiCad's
  but its mechanical, connector, jumper or net tie libraries, is not
  asked once the EXPORT gate's own `bom.csv` and
  `placement.csv`, written by its commands, both leave it out. A part
  either names is asked; a board-only footprint the assembler places
  still fails.

A part with no facts, no figure, or a pin with no current fails, on 1
line that names the part, what (a) and (b) each lack, and the step; no
step asks for a key the facts' kind refuses (a connector's facts on an
IC's package are rewritten as what the package holds). No wattage
decides it: no document Via holds gives a dissipation under which a
part's heat does not matter. A small analog part (an ESD array, a
sensor, a transceiver, an LED at its stated current) needs no deck: its
facts' `thermal`, each pin's `amps` (the `ratings --facts-skeleton`
asks both) and the ambient and loads in `ratings.json` bound it. A
digital part (a logic IC, a microcontroller, a flash, facts' `family`
`digital`) has no such bound, as (b) says: it needs a deck that prints
its power and a row in `sim/thermal.json`. A part
judged by (a) is judged when the gate worked its junction at every run
and held or failed it; one that is not (no `theta_ja` and no stated
temperature to start from, corners the file skips or runs at no
temperature) fails, plain or `--strict`. Only a run you leave out
yourself (`--deck`, `--nominal`) stays a warning. Facts the gate cannot
read fail it, as does a schematic it cannot read (no kicad-cli, 2 parts
of 1 reference), a part 2 facts entries speak of as closely, and a part
the schematic marks not fitted (DNP) that the board places, and a
footprint the board places off the schematic (`board_only`, or left on
the board), not DNP, with pads on 2 nets or more.

A part the tool cannot hold because its datasheet gives no figure the rule
needs (no `junction_max`, no `theta_ja`), or because its kind takes none (a
resistor or a switch of more than 2 pads, a relay), fails until the owner
accepts it. Only the owner writes the entry, in `sim/thermal.json`:
`"accepted": {"R1": {"mpn": "WSKW0612L5000FEA", "reason": "<what its
datasheet gives instead, with the page>", "by": "<the owner>"}}`. The gate
holds the part to nothing and prints the entry on its own line beside the
board's thermal lines; an entry under another part number, or for a part
the rule does not leave asked, fails. Never write one to turn a board
GREEN: write the figure where the datasheet gives it.
A row's measure must be a power the deck
computes: its `let` or `meas`, and those it reads, multiply a voltage or
a current (by a current, or by a load you worked out) or read a device's
power (`@q1[p]`); a constant, a current alone or a voltage alone fails as
not judged. A regulator's, a charger's, a MOSFET's, a bipolar's, a rectifier's or an
LED's row is held to the least heat it gives at its worst input, from its
facts and `ratings.json`: a linear regulator's (its greatest input less
its least output; an adjustable one's output pin is written with
`set_by` its feedback pin and its least is the least `ratings.json` states
on that output's net) times the load stated on its output (TI SLVA079,
equation 11, page 11), or, for a controller whose output drives a pass
transistor's base or gate, times the drive current stated on that pin
(the pass transistor is asked on its own), and a digital IC's own core
regulator (a `regulated` pin of 100 mA or more, an RP2040's VREG_VOUT)
as a linear regulator's; a charger's (an analog IC
with a `regulated` pin of 100 mA or more) its greatest input less the
least volts `ratings.json` states on the cell's net, times the charge
current stated on that pin (`"U3.10": {"amps": 0.5, ...}`, from the
datasheet's equation that sets it): the fast charge starts with the
cell at its least, above the precharge threshold, with the whole
current, so run the deck with the cell there, not at its regulation
voltage, and state the cell's span from that threshold; a switcher's,
of any topology, the power its output gives its stated loads times (1 /
the `efficiency` of its facts' `switching` term - 1), the efficiency
the greatest the datasheet gives at the load (TI SLVA477C, section 2:
its input power is its output power over its efficiency); a buck's whose
datasheet prints no efficiency and whose facts give `ohms_on` in that
term, that RDS(on) times its load squared times its output's volts over
its greatest input, and its own supply current times that input (its
switching losses left out); a controller's whose MOSFET stands outside
it, its own supply current times its greatest input and the gate's
stated current times the drop to the pin it regulates (the MOSFET, the
rectifier and the choke are parts of their own); a current a
connector's source pin feeds in (a cell's discharge) and a load past a
rectifier's cathode counted as no load of its output; a regulator's
input `ratings.json` does not state stands where ratings holds it (the
upstream regulator's output by its facts), so a rail between 2
regulators is never stated as a second source; a MOSFET's
the square of the current `ratings.json` states through it
(`parts.<ref>.amps`) times its greatest RDS(on) (`ohms_on`), risen by
its `rds_on_celsius` share at the junction its row gives; a rectifier's
that current times its forward voltage at the greatest current no
greater (`volts_forward`, a row of a list where the datasheet prints
several; a typical row read off the forward curve serves, since a deck
at the greatest stands above it, while (b)'s bound reads only the
greatest values at a current no less). A measure under it at every run is not the part's
heat, and fails; so run the deck at the greatest input, the greatest
RDS(on) and the greatest forward voltage. With no load, no charge
current, no cell span, no efficiency, no current, no `ohms_on`, no
`rds_on_celsius` or no `volts_forward` stated the least heat cannot be
worked, and the row fails as not judged unless (b) holds the part: each is a number only a document
gives. A bipolar's row is held to its stated current times its
`volts_saturation` at a current no greater, an LED's to its current
times its `volts_forward`. Taking out a figure, a row, a facts file, a
deck or the kind never turns such a board GREEN. Never change a part's
kind, family, pins, reference, footprint or symbol to take it out of the
rule. The gate has no way to accept a part it can neither judge nor
bound: a part whose datasheet prints no thermal figure keeps the board
RED until the part is changed for one whose datasheet does, or its maker
gives the figure; say so to the owner.

1. Give the part its thermal facts, in the facts file `workcenter
   ratings` reads (`library/facts/`, the `ratings` skill). Copy the
   figures from the datasheet's thermal table, in C/W, the absolute
   maximum junction temperature, and the JEDEC board of each figure
   (the table's footnote), with the pages:
   ```json
   "thermal": {"junction_max": 150, "theta_ja": 231.1, "psi_jb": 63.8, "page": [4, 5],
               "boards": {"theta_ja": "2s2p", "psi_jb": "2s2p", "page": 5}}
   ```
   The figures are `theta_ja`, `theta_jc`, `theta_jb`, `psi_jt` and
   `psi_jb`. Take the column of the part's package. Where the table
   gives a figure on a JEDEC board and another on the maker's evaluation
   module (an EVM row), take the JEDEC one and leave the EVM row out.
   Where the datasheet's only theta_ja is measured on the maker's own pad
   or board (`mounted on FR4 with 1 inch2 of copper`, a 6 x 6 mm pad), it
   is the figure to take: write it with no `boards`, and the gate takes it
   2 times, as for any theta_ja on no named board.
   `thermal` stands on an `ic`, a diode or a MOSFET. A second reader
   compares every number with the datasheet and sets `second_reader`.
2. Print the part's power from a deck, once per run: its input power
   less its output power.
   ```
   let p_u1 = -v(in) * i(vin) - v(out) * i(vu1)
   print p_u1
   ```
3. Name the part in `sim/thermal.json`, with the pack the project holds
   its parts to, by its name in `rules/ratings/` (the ratings skill, "Which
   pack"). It is the pack `ratings.json` names, or its default: with 2
   packs the gate fails and judges no junction:
   ```json
   {"pack": "ecss-q-st-30-11c-rev2",
    "parts": {"U1": {"mpn": "TLV75533PDBVR", "watts": "ldo.p_u1",
                     "source": "the deck's input power less its output power"}}}
   ```
   When the board's, the case's or the top's temperature is known at an
   ambient, add `from` to the part: the figure, the temperature at each
   ambient of a run (the deck as written or a corner), and its source:
   ```json
   "from": {"figure": "psi_jb", "celsius": {"85": 101.5},
            "source": "workcenter copper, build/copper/report.json, hottest near U1, air 85 C"}
   ```
   A run within 0.01 C of an ambient `from` names is judged from that
   temperature; the other runs from theta_ja. A temperature at or under its
   own ambient is set aside, and the part is not held: the part's heat
   flows from its junction through its case and board to the air
   (SPRA953D, section 4, figure 4-1, page 10). So is a `from` whose figure
   the facts do not give: theta_ja judges every run. A junction from a
   stated temperature under the one theta_ja gives on a 2s2p board, which
   SPRA953D calls a best case (section 1.2, page 3), holds no part. That
   best case is no bound, but it is the only floor the gate holds a stated
   temperature to: when the facts give theta_ja on the 1s0p board, on no
   board, or no theta_ja, the stated temperature is checked against no
   board, and the part is not held (a warning, a failure with `--strict`).
   A case on a heat sink is what theta_jc was devised for (SPRA953D,
   section 2, page 6): with theta_jc, name the sink in `heat_sink` with
   the interface's Rtheta(CS) and the sink's Rtheta(SA), in C/W, and
   their source:
   ```json
   "heat_sink": {"name": "the sink on U1", "theta_cs": 0.5, "theta_sa": 20,
                 "source": "the sink's datasheet, page 2; the pad's datasheet, page 1"}
   ```
   Equation 5, TA + (RthetaJC + Rtheta(CS) + Rtheta(SA)) x power
   (section 2.2, page 7), needs only the run's ambient and the sink's 2
   resistances, so the gate works it at every run: the junction is the
   greater of equation 5 and equation 4 from the stated case (in place of
   the 2s2p floor), or theta_ja at a run whose ambient states no case. A
   junction over the limit by equation 5 fails, whatever else is set
   aside; the record's `equation` and the line name the equation that gave
   the worst junction, with its section and page. Equation 5 gives a
   junction no lower than equation 6, and equation 6 is not taken:
   SPRA953D calls it more accurate only if RthetaJA is known for the
   system configuration (section 2.2, page 7), and the facts' RthetaJA is
   the test board's, a misapplication on a system board (section 1.1,
   page 2) and on 2s2p a best case (section 1.2, page 3). The line gives
   the part's RthetaJC / RthetaJA. `heat_sink` is refused with any other
   figure (psi_jt is not used with a heat sink, section 3.2, page 10), as
   text alone, and with a theta_cs or theta_sa of 0 (a sink with no
   resistance to the air is not a part). 2 keys within 0.01 C of each
   other are refused. The part's `thermal` line names the stated
   temperature and its source when its worst run used it, and, when the
   facts give theta_ja, the junction theta_ja gives at those runs and its
   board, so the owner sees how far the statement moves the verdict.
   The gate finds the parts that can get hot by itself: every part of
   the board whose facts carry `thermal`. It reads the schematic's parts
   with kicad-cli and each part's number from `parts.csv` beside the
   schematic. It reads no other parts file: `workcenter ratings --parts`
   does, `sim` and `gates` do not. A part of them that the file does not
   name is not judged, on 1 line that gives the row to write (a warning, a
   failure with `--strict`). A row whose `mpn` is not the board part's
   number fails: the gate would judge the part on another part's facts. A
   part with no number and no facts entry, whose pins are the pins of an
   entry with a thermal figure, may be that part: it is not judged. A
   project with no deck is asked for its parts all the same. No power
   decides it: a part is asked for because its facts carry a thermal
   figure, and every part the rule above asks, figure or not. A board with no such part says so in 1
   line and passes. A row's `mpn` is how the gate finds the facts, so a
   part whose facts entry names it by its symbol alone cannot be judged:
   give it a number in `parts.csv` and an entry that names the number. A
   part with no number whose row names an entry it could be is judged on
   that entry, and the board's line says the number is the row's. A row
   under a reference the board does not fit (another reference, a part
   marked not fitted) is named, a warning, and is not judged: its
   junction holds nothing and fails nothing. A project with no schematic
   names no part of a board: an entry with a thermal figure whose part
   number a deck names (a word of the deck's text, a comment too) is
   asked for, and one the file does not name is not judged; with no such
   number only the file's parts are judged, and 1 line says so. Without
   `sim/thermal.json` the gate judges no junction and prints 1 line that
   says so. `workcenter gates` prints the same `thermal` lines, and
   `--report` writes them under the deck table.
4. Run `workcenter sim <project>`. Read each line that starts with
   `thermal:`, and each line that starts with `corners.json: decks.`:

   | Line | What to do |
   |---|---|
   | `thermal: U1 (MPN) at 85 C ambient: junction 124.97 C, over 110 C (...)` | The part runs too hot at that corner. Take power off it (a lower input voltage, a switching regulator, a lighter load), or choose a package with a lower figure. Never widen the corner. |
   | `thermal: U2 (MPN) is asked (every fitted part but one the tool shows small) and is neither judged nor bounded: (a) its facts (...) carry no thermal figure; (b) ...: write `thermal` with theta_ja ...` | Write `thermal` from the datasheet's thermal table into the facts the line names; the gate then bounds the part from its facts and `ratings.json` (b), or names what the bound still lacks. A failure, plain or strict. |
   | `thermal: U2 (MPN) is asked ... (b) its bound is over its limit: ...; (a) ...: print its power from a deck ...` | Print the part's power from a deck (step 2) and write the row the line gives (step 3). |
   | `thermal: U3 (no part number) is asked ... (a) it has no facts; (b) it has no facts: write its facts ...` | Write the part's facts with `thermal` (the `ratings` skill, `--facts-skeleton`). |
   | `thermal: R5 (MPN) is asked ... and is not covered: a resistor: ratings does not hold its resistor.power line: ...` | Make `workcenter ratings` hold the line: state what ratings' words say it lacks (a net's volts, a current) in `ratings.json`, or the rating in its facts. |
   | `thermal: which parts of the board the rule asks is not known ...` | Correct the facts or the schematic the line names, or run where kicad-cli is; a failure until they are read. |
   | `thermal: U1: the schematic marks it not fitted (DNP) and the board places it ...` | Update the board from the schematic (or regenerate it), or fit the part on the schematic. A failure. |
   | `thermal: U1 (MPN) not judged: no facts entry names ...` | Write the part's facts from its datasheet (the `ratings` skill). |
   | `... not judged: its facts give no thermal figure` | Add `thermal` from the datasheet's thermal table. |
   | `thermal: U1 (MPN) at 60 C ambient: junction 111.01 C, over 110 C (...): board 100 C at 60 C ambient (source) + ...` | The stated temperature puts the part too hot. Take power off it, or cool the board where the part stands. |
   | `... not judged: its facts give theta_jc ..., and no theta_ja` | The figure needs the case's, the board's or the top's temperature. State it in `from` with its source, or find RthetaJA in the datasheet. |
   | `... not judged: sim/thermal.json names psi_jb in from, and its facts ... give no psi_jb` | Name a figure the facts give, or add the figure from the datasheet. |
   | `... not judged as written: sim/thermal.json states its board temperature at 85 C ambient only, ...` | State the temperature at that run's ambient too, or add theta_ja to the facts. |
   | `thermal: U1 (MPN): sim/thermal.json states its board temperature at 70 C ambient, where no run of ldo stands` | The ambient matches no run: write the run's temperature (the deck's own or a corner's). |
   | `thermal: U1 (MPN) not held: its facts (...) name no JEDEC board for theta_ja` | Write `boards` from the thermal table's footnote. A figure on no JEDEC board holds no part. |
   | `... not held at 85 C: its stated board 85.001 C, which gives a junction of 96.035 C, was checked against no board: ...` | No 2s2p floor checks the stated temperature. Judge the part on theta_ja (take `from` out), or, for a case on a heat sink, state theta_jc with `heat_sink` and its 2 resistances. |
   | `thermal U1: junction ... at its worst of 11 runs (...), the case on a heat sink, ..., the worst junction by SPRA953D, section 2.2, equation 5, page 7` | Equation 5 from the ambient gave more than the stated case or theta_ja: the sink, not the case, sets the junction. A hotter part needs a better sink (a lower Rtheta(SA)) or less power. |
   | `thermal: no part's junction is judged: sim/thermal.json is not there ...` | Name each part that dissipates power in `sim/thermal.json` (step 3). The lines below it name the parts whose facts carry a thermal figure. |
   | `thermal: U1 (MPN) not judged: its facts (...) carry junction_max ... and sim/thermal.json names no row for it: write its row ...` | Write the row the line gives under `parts` in `sim/thermal.json`: the deck's measure that prints the part's power (step 2), and where that power comes from. Never take `thermal` out of the facts to quiet the line. |
   | `thermal: U1 (MPN) is judged on facts that are not its own: its row in sim/thermal.json names ...` | Write the board part's number in the row, as `parts.csv` gives it. If the board should carry the other part, change the schematic and `parts.csv`, never the row alone. |
   | `thermal: U1 not judged: the project has no parts.csv to give its part number ...` | Put `parts.csv` beside the schematic with the part's row (Value, Footprint, MPN), so the gate reads its number. |
   | `thermal: U1 (Symbol) not judged: its facts (...) carry ... and name it by its symbol, which no row of sim/thermal.json can name ...` | Give the part its number in `parts.csv` and a facts entry that names that number (the `ratings` skill), then write its row. The same line follows a row that names the symbol. |
   | `thermal: U2 of sim/thermal.json is no fitted part of the board ...` | Write the row under the reference the board gives the part, or take it out. If it is the only row, delete sim/thermal.json. |
   | `thermal: MPN (named by ldo.cir) not judged: its facts (...) carry ...` | The project has no schematic and the deck names the part. Write its row under the reference the part will have. |
   | `thermal: which parts of the board carry a thermal figure is not judged: ...` | Do what the reason asks: install kicad-cli, correct the schematic, the facts or `parts.csv`. |
   | `thermal: U1 not judged: ... both speak of U1 ...` | 2 facts entries name the part as closely. Keep 1 (the `ratings` skill). |
   | `thermal: 2 parts of the board carry a thermal figure in their facts: U1, U2; sim/thermal.json names 2 of them` | Nothing: every part that can get hot is named. |
   | `thermal: no part of the board carries a thermal figure in its facts ...` or `thermal: no facts entry of library/facts carries a thermal figure ...` | Nothing to do here. A part with no facts entry is named by `workcenter ratings`; write its facts there. |
   | `thermal: the project has no schematic, so it names no part of a board ...` | The gate judges the file's parts and the part numbers the decks name. Name each part's number in the deck that gives its power, or write the schematic, and the gate asks for the rest. |
   | `corners.json: decks.ldo.temperature runs -20 C and 60 C, so 85 C of the file's -20 C and 85 C is not run for ldo` | The deck's own block leaves out a temperature of the file, an end or an inner one. Add it to the deck's block, or take the block out so the deck runs the file's. |
   | `... not judged: its deck ... did not run to its end` | Fix the deck first; its errors are in the same result. |
   | `... not judged at the corners of sim/corners.json: the file skips deck ...` | The deck's `skip`, `--nominal`, `temperature: false` or a narrower `temperature` block left the corners out. Run the part's power in a deck the corners run. |
   | `... not judged as written: the deck ran at 25 C and 85 C, ...` | The deck sets more than 1 temperature, so the run that printed the power is not known. Run 1 temperature per deck; put the others in `sim/corners.json`. |
   | `thermal: U1: ldo.p_u1 is not printed at ...` | Print the measure in every analysis the corners run. |
   | `thermal: U1: ldo.p_u1 is -0.17 W ...` | The deck's sum has a sign wrong: a part's dissipation is not under 0. |
   | `thermal.json: ...` | The file is wrong in the place the line names. |

   A not judged line is a warning, and fails `--strict`; an asked part's
   line, and a not judged line of an asked part, is a failure either way,
   but for a run `--deck` or `--nominal` left out. A part with a
   run or a corner not judged is not held, even when the runs judged are
   under the limit.
5. `--json` holds each part under `details.thermal.parts`: the figures
   used and their boards, the limit and its source, `assumes` (the board
   and the method of each figure), `read_once` (the facts or the rule no
   second reader compared), the run as written and the worst run, each
   with its ambient, its power, its figure, the stated temperature when
   there is one (`from`) and its junction. `held` is true, false, or null
   when a run or a corner was not judged or a figure has no board. A run
   that equation 5 judged names `theta_jc` as its figure, with
   `equation` `5`; what theta_ja or the stated case gave there stands
   under `beside`. `details.thermal.board` holds the board's line, the
   parts whose facts carry a thermal figure (`asked`), those the file
   leaves out (`unplanned`), each asked part neither bound nor covered
   with what it lacks (`power`), each part the bound holds with its sum
   (`bounded`), and those exempt (`exempt`) and covered by ratings
   (`covered`) with why.

## Checks

- Every bound in an expect file traces to a line in the spec or the
  schematic notes.
- A deck with no expect file still has to run clean; it proves nothing
  about the spec, and the gate names it as a warning.
- Every range in `sim/corners.json` and every frequency in
  `sim/frequency-plan.json` has its `source`.
- `workcenter sim <project> --strict` passes before a board is called
  done: no deck without corners, no source without a plan.
- `build/sim/` is not committed.
