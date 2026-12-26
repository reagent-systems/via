---
name: verification
description: Writes a board version's verification package (PROCESSES.md P28) - requirements from expected and unexpected conditions with sources and inspection clauses, a block diagram with a caption per mode, one writeup per ngspice deck with cited nodal analysis, calculations, and a traceability table that `workcenter verify` checks against a fresh run.
---

# Verification package

A verification package says what a board must do, under which
conditions, and the evidence that it does, so that an engineer can check
every number without trusting the author. `workcenter verify <project>`
checks it: the structure, every requirement's source and row, every
deck's writeup, and every quoted number against a fresh ngspice run.

## When

- The user asks for requirements, a review, an inspection, a "mil-spec"
  or DO-160 style check, or proof that a design meets its parts' ratings.
- Before a version is called ready for anything beyond the bench.
- After a part swap (P20) or a new feature, for the circuits it touches.

## The package

```
<project>/verification/
  README.md                 the index, the verdicts, each FAIL and its fix
  requirements/README.md    profile, conditions, the requirements table, the standards as read
  system/README.md          the block diagram and a caption per mode, the frequencies
  system/block-diagram.svg
  simulations/<name>/README.md   one per circuit; names its sim/<deck>.cir
  calculations/README.md    what no deck measures
  traceability.md           one row per requirement: check, evidence, measured, verdict
```

`workcenter verify <project> --init` writes this skeleton from
`templates/verification/` and a writeup per deck. Every `<!-- fill ... -->`
fails the check until it is written. Run the gates first: `--init` runs
the decks (taking the gates' kept runs) and fills from that run what no
person should type: each writeup's results table (nominal, least and
greatest over the corners with the corner of each, the expect bound, its
source, the verdict) and, in a new package, one requirement and one
traceability row per expect bound (the bound's `"req"`, else
`REQ-<DECK>-NN`). Never write a script that copies numbers out of
`build/gates.json` (M354): `verify` holds every cell of the generated
tables to its own run and to the expect files, and names a row whose
bound changed since. What is left is prose: each requirement's words and
inspection clause, its source where the bound has none, the nodal
analysis and the calculations. Merge or renumber the generated IDs to
your areas as you write them, and keep each row's check.

## Steps

1. **Profile.** Write what the device is for, how it is used, where it
   goes, and what it must never do. Ask the user for what only they know
   (the use, the environment); write the rest from the design.
2. **Conditions.** List every expected condition with its range and
   source, then every unexpected one with what the board must do
   (survive, stop, ignore). Use the checklists below.
3. **Requirements.** One row per limit:
   `| ID | Requirement | Limit | Source | Method | Inspection |`.
   - ID `REQ-<AREA>-<NN>`.
   - Limit is a number with a unit.
   - Source is the datasheet table or figure with its revision, the
     standard's clause, or the firmware's constant. Never "typical
     practice".
   - Method is analysis, simulation, examination, demonstration or test
     (MIL-STD-961E 5.9.1, simulation named apart).
   - Inspection names the clause an inspector would use, or
     "none: functional".
   - The owner's decisions: a requirement the owner restates or adds
     names "the owner's decision of 2026-11-06" in its Source (the date
     year first; `verify` checks it). One the owner withdraws moves to the
     `## Withdrawn` table, `| ID | Date | Decision | By |`, with the
     decision in the owner's terms; its traceability row and every `"req"`
     naming it go. `verify` names the withdrawn IDs, leaves them out of the
     counts, and fails on a row or a bound that still names one. An ID is
     never given again.
4. **Worst case.** Every limit is checked at the datasheets' corners, not
   their typicals: the minimum and maximum rows, the supply's range, the
   temperature range, the tolerance of every resistor that sets a value.
   The SIM gate runs the temperature and the tolerances itself: write
   `sim/corners.json` ("Corners" below) before the first verdict.
5. **Decks.** One deck per circuit question, in `sim/`. Each bound in
   `sim/<deck>.expect.json` that holds carries `"req": "<ID>"`. A
   requirement the design fails gets no bound (the gate stays the
   definition of done); its row in the traceability table says FAIL. A
   proposed fix may run beside the as-built circuit in the same deck, as
   its own instance, so the package measures the fix too.
6. **Models.** A vendor's model is used as P27 says. A part whose maker
   publishes none is fitted (below) and checked row by row.
7. **Writeups.** One `simulations/<name>/README.md` per circuit with the
   headings Purpose, Circuit, Inputs, Outputs, Expected, Results, "Why it
   is required, and what is not", Nodal analysis, Sources, Re-run.
8. **Calculations.** Everything no deck measures: the charge current and
   time, each part's temperature, the standby budget, the energy per use,
   environmental effects. The same rules: numbered equations, each with
   its source.
9. **System.** Draw the block diagram (SVG; every net by its design name;
   colour the charge path, the load path, logic, sensing, return) from a
   spec: `workcenter diagram system/block-diagram.json --out
   system/block-diagram.svg --png`, starting from the spec `--init`
   copies, so the next version changes the spec, not a drawing. Write
   one caption per mode: where the charge comes from, which path it takes,
   which parts conduct, which are off, what ends the mode. List every
   frequency on the board with its source, and write the same list as
   `sim/frequency-plan.json` (the `simulate` skill, "The frequency
   plan"): the gate holds each source and its harmonics against every
   resonance a deck measured.
10. **Traceability.** One row per requirement:
    `| ID | Check | Evidence | Measured | Verdict |`. Check is
    `deck.meas <= 30 V` or `3.0 V <= deck.meas <= 3.6 V`; `verify`
    recomputes it and the verdict must agree. PASS, FAIL or OPEN (no
    evidence yet).
11. **Run** `workcenter verify <project>` until it reports no problems.
    A FAIL is a finding, not a problem: report it with its size and the
    proposed fix; a fix that changes the board is a new version (P22).
    The last line says whether the requirements are met: `REQUIREMENTS
    MET` needs every requirement PASS, no problem, and the corners run.
    `REQUIREMENTS NOT MET (...)` names what is short, as `1 of 2 pass; 1
    open; 1 judged as written only`.

## Corners

A requirement holds when its check holds at every corner its deck ran at,
not only as the deck is written.

1. Write `sim/corners.json` (the `simulate` skill, "Corners"): the
   temperature range from the requirement that states it, each tolerance
   from its part's datasheet.
2. `verify` looks for the least and the greatest value of every measure a
   traceability check names, and judges the check at both. It does so
   whatever the deck's own bound says: `warn` and `"at": "nominal"` are
   about that bound, not about the requirement.
3. A row that says PASS while a corner fails is a problem: `REQ-HTR-08
   says PASS, ... is FAIL at 85 C, R16 -1 %, R7 -1 % (1.07626)`. Change
   the design, or write FAIL in the row with its size and a proposed fix.
4. The Measured cell quotes the value of the deck as written. Give the
   worst corner's value in the writeup's Results beside it.
5. A corner moves what the deck and its models carry. A model that says
   it has no temperature in it answers every temperature the same: the
   gate names such a deck, and the requirement then rests on the
   datasheet's own range, cited in a calculation.
6. `verify --strict` fails a package whose decks ran without corners.
7. A deck skipped in `sim/corners.json` runs once. A requirement that
   rests on it is "judged as written only": the summary counts it, the
   requirements are not met, and `--strict` fails with `REQ-OUT-01: judged
   as written only: its deck rc_divider ran no corner (<the reason>)`.
   Give the deck its corners, or prove the requirement another way.

## What the README says

A README promises more than a requirements table holds: "isolated",
"protected", "tested", a voltage. `workcenter claims <project>` holds each
such sentence of the README, of each document of the project it links, and
of the texts printed on the board, to a check that runs again now. It names
each document it did not read. It reads English alone. `gates` runs it too, and `gates --strict` is `RED
(claims not held)` while 1 is open. A project needs no package for it.

1. Write the status paragraph first, above the first `##` heading: "This
   board is a design that has not been built", and what stands behind the
   page (the gates, simulation, datasheets). `workcenter new` writes it.
2. Run `workcenter claims <project> --init`. It adds an entry to
   `claims.json` for each sentence that has none, with `"evidence":
   "fill"`. `--text` reads the words alone, in under 1 second.
3. For each entry, take the sentence out, or name the check that shows it:

   ```json
   {"claims": [
     {"quote": "The output is 2.5 V.", "kind": "number",
      "evidence": {"deck": "divider", "measure": "vout", "min": 2.45, "max": 2.55}},
     {"quote": "Nothing ties GND to the mounting holes.", "kind": "isolation",
      "evidence": {"hole": ["H1", "H2"]}},
     {"quote": "What a surge does to it is not verified.", "kind": "protection",
      "evidence": "none: not verified"}]}
   ```

   | Evidence | Held when |
   |---|---|
   | `{"deck", "measure", "min", "max"}` | The measure lies in the bound as written and at every corner. A bound holds a number of the sentence only when the deck's `.expect.json` has the same, and never what the board withstands. |
   | `{"hole": ["H1", ...]}` | The DRC gate holds each hole, and `mounting.json` bonds it to `none`. The entry names each hole the sentence speaks of: "the holes", "the screws" and "any screw" mean all of them, and a count is the board's. A sentence that ties a hole to a net on purpose is a `status`, names the net, and `mounting.json` bonds the hole to it. |
   | `{"barrier": "<name>"}` | The DRC gate measured the barrier `mounting.json` declares under that name, and it holds (the `board-gates` skill, "Isolation"). Each net the sentence names is in 1 of its groups, and it has the chassis when the sentence speaks of a screw or a cabinet. Its `volts` hold a voltage. |
   | `{"gate", "check", "line"}` | The gate passes. With `check`, that part of it (`board_rules`, or any part that keeps a record) has no failure, and `line` is text of 1 of its lines. |
   | `{"ratings": "R1"}` | Every finding on the part is `hold`. |
   | `{"facts", "mpn", "at"}` | `library/facts/<file>` holds the value at `pins.VIN.abs` with its document and page, the index or `library/sources.csv` holds that document, and `parts.csv` names the part. A sentence of isolation names the part. |
   | `{"net": "VIN"}` | `ratings.json` states the net's voltage with its source, and no part of the ratings fails. |
   | `{"part": ["R1"]}`, `{"board": ["width", "height", "thickness", "layers"]}` | The schematic or the board has that value. |
   | `{"stated": "<file>.json", "at": "<place>"}` | The file holds the value with a `source`, and a check of Via reads that file (`sim/corners.json`, `ratings.json`, ...). |
   | `{"requirement": "REQ-OUT-01"}` | `verify` runs and the requirement is PASS. |
   | `{"firmware": "<folder>", "says": "<text>"}` | `make -k test` passes in a copy of the folder and prints the text. |
   | `{"record": "built"}`, or a reading's `what`, or a certificate's `standard` | `build-record.json` holds it. |

   A list of these holds when each does. Every number of the quote must be
   a value its evidence holds. A clean ERC shows no isolation: each kind
   takes its own evidence (`rules/claims.json`), and a sentence that keeps
   copper off a screw, a cabinet or a ground takes a hole or a barrier
   whatever kind its entry gives. A text on the board is quoted with `"in":
   "the board"`.

   A version of several boards (`v0.1/driver/`, `v0.1/brain/`) has 1
   README over them, with `claims.json` beside it. Each entry there names
   the `board` whose run holds it: `"board": "driver"`, or a list. The
   run of each board reads the whole README and runs its own entries. A
   project with no README makes no claim, and is not asked.
4. Ask of each entry: does this check fail when the sentence is false? The
   command cannot ask it for you. If no check does, the sentence says "not
   verified" of that claim, not of another thing in the same sentence, and
   its evidence is `"none: not verified"`. Such sentences are printed at
   every run and stand under a heading of their own in `docs/gates.md`,
   above a table of every other sentence beside its check. Read that table:
   no program judged that the 2 speak of the same thing.
5. "Built", "measured", "tested on the bench" and "certified" need
   `build-record.json` beside the README. Never write one for a board
   nobody built. A check you ran is named in the sentence ("verified in
   ngspice").

   ```json
   {"built": "2027-01-10", "units": 2, "by": "<who>",
    "measurements": [{"what": "vout", "value": "2.51 V", "instrument": "<which>", "date": "2027-01-11"}],
    "certificates": [{"standard": "<which>", "body": "<who>", "number": "<no.>", "date": "2027-03-01"}]}
   ```

6. Run `workcenter claims <project> --strict` until it says `CLAIMS HELD`.
   Never reword a sentence to get past the word list: a promise in other
   words is the same promise. A word the list lacks is a fault of
   `rules/claims.json`; add it there with its reason and an example.

## Citation rules

- Each equation names its source next to it: "(SLUSCE2D 7.5, KISET)",
  "(DS14693 Rev 2 Table 21 note 3)", "(KCL at HS)", "(the series RLC step
  response)", "(Grover, a rectangular conductor's inductance)",
  "(IPC-2141 microstrip)", "(UM10204 Rev. 7.0 7.1, equation 1)".
- A datasheet is cited by its document number and revision, and the
  table, figure or section. Read the section number from the PDF's text
  (`pdftotext -layout`), never from memory.
- A standard is cited by edition and clause, and the package says where
  it was read. A standard the publisher sells is read through a public
  source that reproduces the clause (an application note, a regulator's
  advisory circular), and the package names that source.
- A value with no published source (a cell with no datasheet, a cable) is
  an assumption: say so where it is used, and give a corner.
- A number in a Results table is quoted to the digits the run supports:
  `verify` compares it to half a unit of its last digit, with SI prefixes
  (`4.7 mV`, `125 ns`, `22.19 mOhm`, `7.22 nC`).

## Nodal analysis

- Draw the circuit as the deck models it, then solve it by hand: the DC
  operating point by KCL and KVL; switching as RC, RLC and gate-charge
  intervals; transients as step responses with their damping ratio and
  overshoot.
- For a MOSFET, use its square law where it matters:
  `Id = Kp/2 (Vgs - Vth)^2` in saturation, `gm = sqrt(2 Kp Id)`, the
  Miller plateau `|Vgs| = |Vth| + sqrt(2 Id / Kp)`; a gate current through
  a resistor sets how long the plateau lasts (`Qgd / Ig`), and so the
  di/dt and the inductive spike.
- Compare every hand result with the deck's and explain the difference.
  A difference of more than a few percent is a finding about the model or
  the algebra.

## Conditions to walk through

- **Power in**: each source class the port can meet (for USB: USB-C
  without PD, with PD, BC1.2, a computer's port before and after
  configuration, a low-power port), at its range's ends, through a long
  and a short cable; a live plug; a faulty source up to the next
  standard voltage (20 V for USB PD) and up to the input part's rating.
- **Every pin a source reaches**: the ADC divider, the capacitor's rating,
  the data lines; an MCU's 5 V-tolerant pin may take no positive
  injection and less in analog mode.
- **Loads**: each load's range and its fault (short, open, partial);
  the switch's edges, the supply's ring, the sense path's settling at the
  ADC's sample.
- **The cell**: its range, its protection's thresholds at their worst,
  warm; charging outside its temperature range.
- **Standby**: every part's current in the sleep mode the firmware uses,
  from its datasheet table, against the shelf time the user expects.
- **Environment**: temperature, pressure changes (a sensor that reads
  pressure sees a decompression), ESD, drop, vibration, emissions.
- **Firmware**: a hang, a reset, the limits the hardware relies on.

## Fitting a model to a datasheet

When the maker publishes no SPICE model (a MOSFET, say):

1. Use an ngspice VDMOS model in `sim/models/`, the project's own file;
   the SIM gate needs no library row for a model under the deck's folder.
2. Fit from two table rows: the on-resistance is
   `Rd + Rs + 1 / (Kp (|Vgs| - |Vto|))`, so two RDS(on) rows give Kp and
   Rd + Rs; Vto is the datasheet's VGS(th). Set `Ksubthres` near 0.02 V:
   ngspice's default of 0.1 V moves the 250 µA threshold point by about
   0.3 V.
3. Fit the capacitances to Ciss, Coss, Crss at the test voltage and to
   the gate-charge figure: Cgs about Ciss - Crss, Cgdmax from the slope of
   the gate-charge curve after its plateau. Three numbers and three
   parameters: sweep them in ngspice.
4. Make a maximum-column model the same way, and check it stays at or
   under the maximum at the rows' own currents. Away from those currents
   it is no maximum: a worst case takes the nearest maximum row as flat
   (M83).
5. Check every row in a deck (`sim/mosfets.cir` style) with warn bounds,
   including rows the fit did not use. Say what the fit leaves out
   (temperature, avalanche, gate ESD diodes) and use the datasheet's
   rows where those matter.

## Standards map

DO-160G is written for airborne equipment; for a device carried on board
its clauses serve as the inspection pattern, by analogy. Clauses as read
for the first package (Last Hit v0.14, `verification/requirements/`):

| Concern | DO-160G | MIL-STD-461G / 810H | Other |
|---|---|---|---|
| Supply input range, abnormal input | 16 Power Input | — | USB 2.0 Table 7-7 (+2014 ECN: 5.50 V); USB PD 3.0 Table 7-24 (vSafe5V) |
| Transients, a live plug | 17 Voltage Spike | 461G CS116 | — |
| Electrostatic discharge | 25 Electrostatic Discharge | 461G CS118 | IEC 61000-4-2 (levels, 150 pF / 330 Ohm); JS-001 HBM |
| Temperature, altitude, decompression | 4 (4.6.2), 5 | 810H 500.6, 501.7, 502.7, 503.7 | — |
| Humidity | 6 | 810H 507.6 | — |
| Shock, drop, vibration | 7, 8 | 810H 516.8, 514.8 | — |
| Emissions | 21 | 461G CE102, RE102 | — |
| Derating | — | — | NASA EEE-INST-002: ceramic capacitors 60 % of rated voltage (C1 Table 4); power MOSFETs VDS 75 %, VGS 60 %, Tj 125 °C or 40 °C under the maximum (S1 Table 4) |
| Lithium cells, vaping devices | — | — | IEC 62133-2; UL 8139 |
| I2C | — | — | UM10204 Rev. 7.0 Table 10 (VOL, Ci), Table 11 (tr, Cb), 7.1 |

Newer editions exist for several (IEC 61000-4-2 Ed. 3.0, MIL-STD-461H,
UL 8139:2024, DO-160H planned); name the edition read.

## Helpers

A package with many writeups can be split among helpers who work at the
same time. The lead keeps the facts in one place and asks questions; the
helpers read the runs (P28 step 8).

1. Copy `templates/verification/BRIEF.md` and `FACTS.md` into one folder of
   the session's scratchpad, never into the project. `verify --init`
   leaves both out of a package.
2. Fill BRIEF.md: each helper's files and decks, the questions, the paths
   (absolute, in backticks). Fill FACTS.md: each fact with its value and
   its home, the file in the project that holds it. A deck's numbers stay
   in the runs; the brief copies no fact (M98).
3. Write a question where you have an expectation: "how much current do C5
   and C15 deliver through F1 at the edge?", never "C5 barely takes part"
   (M95). A behaviour goes into FACTS.md only with the measure that shows
   it.
4. Name a document where it is today, never where it will be filed (M96).
5. Delete each file's top comment, then run both checks; each prints
   nothing when the files are ready:

   ```sh
   # every placeholder replaced and every "fill" written
   grep -nE '\{(board|version|previous|task|repo|workcenter|scratch)\}|<!-- fill' /abs/folder/BRIEF.md /abs/folder/FACTS.md
   # every absolute path in backticks names a file that exists
   grep -ohE '`/[^`[:space:]<>]+`' /abs/folder/BRIEF.md /abs/folder/FACTS.md | tr -d '`' | sort -u \
     | while read -r p; do [ -e "$p" ] || echo "no such file: $p"; done
   ```

6. When a fact changes during the work, change its home first, then its
   row and the change log in FACTS.md, then send every helper one line
   naming the row (M98).
7. Read each report against its format: the files, every number old → new
   with its measure, the answers with the vectors read, what looks wrong
   elsewhere, and the `verify` lines naming the helper's files (none).

## Traps found so far

- A part swap changes figures far from the swapped part: the STM32G031's
  few µA of Stop became the C071's 85.5 µA, and the README kept "50 µA".
  Recompute every budget the part enters (P20).
- "Typical" is not a limit: the charger's 0.4 W was at 5.0 V and a
  3.0 V cell; the corner (5.5 V, 2.8 V, the ISET tolerance) is 0.6 W.
- A vendor model can be wrong where it matters (TI's TLV75533P drops a
  fixed 123 mV where the datasheet says 12.9 mV at 30 mA). Bound the
  model against its datasheet and let the datasheet govern.
- A hard short's current is set by the cell's own resistance, not the
  coil: it may not reach the protection's short-circuit threshold.
- ngspice: a `.control` `meas` cannot take `v(a,b)` or `par()`; compute
  a vector with `let` first. A step into a capacitor through a switch
  can stop the trapezoidal rule at the first step: `.options
  method=gear`. Run a deck that includes a PSpice model through the gate,
  which sets its mode before parsing. `let` takes no SI suffix (`37e-3`,
  not `37m`). Each analysis starts a new plot, and a `meas` result lives
  in the plot it was measured in: compute what needs it right after the
  `meas`, before the next `tran` (M78).
- A corner named in a bound's `source` is built into the circuit the bound
  reads: its own source, its own part values (M80).
- A stand-in model that clamps at a part's absolute maximum hides the
  violation it should show: an open drain emptying a 10 nF hold capacitor
  asked 70 mA of a 10 mA pin. Measure every output's peak current into
  what it drives and bound it with the rating (M81).
- A limit computed from parts' values takes their tolerances, as the
  design's own numbers do (M82).
- A reading moved behind a series part sees every current through it, in
  both directions. v0.16's cell divider behind its fuse saw the charge
  current lift it 28.9 mV and the rail's 30 mA lower it 5.8 mV; counting
  only the first set the panel's window top 0.01 V too high (M92).
- A track's resistance comes from the board, not from habit: 10 mm of
  0.2 mm track on a 15 µm inner layer is 57.6 mOhm, not the 10 mOhm of
  outer copper. `workcenter inspect resistance` reads the stackup (M93).
- One deck by hand only through `workcenter sim <project> --deck <name>
  --keep`. A bare `ngspice -b` skipped a vendor model's `res-model`
  translation and PSpice mode: the current monitor read 3.0 V where the
  gate gives 0.505 V (M94).
- A fuse takes charge at every edge, not only at the event that put it
  there: the heater's edge drew 1.91 A from C5 and C15 through F1, 1 to
  2.5 µA²s each time, which a calculation of the assembly surge alone left
  out. And a brief that expects a behaviour ("C5 barely takes part") before
  the deck shows it is a guess the helper may copy (M95).
- A brief names files that exist. A path promised for a datasheet not yet
  filed reached a writeup and was wrong (M96).
- A fact copied into a brief goes stale when it changes: three helpers
  kept the panel window's old top after the lead moved it, and two
  reported the mismatch. Facts live in FACTS.md with their homes (M98).

## Done when

`workcenter verify <project>` reports no problems with the decks run at
their corners, every FAIL has its size and a proposed fix in the
package's README, and the report to the user names the counts of PASS,
FAIL and OPEN and the command's last line.
