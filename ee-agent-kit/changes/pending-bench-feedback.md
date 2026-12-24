# Pending documents: bench-feedback (`workcenter measured`)

For the integrator. Move each part to its document, then delete this file: `tools/ci/changes.py check`
refuses its name while it is here.

## `.claude/skills/fabrication/SKILL.md` (and its kit copy, if it has one)

Replace step 5 of "Steps for the plan of measurements" with this section after it:

### Steps for the readings of a built board

1. Run `workcenter measured <project> --template` on the design the board was built from, before the
   next change to it. It writes `<project>/measurements.csv` and starts no engine: a row for each deck
   measure a probe can read, and a row for each test point no deck reads. A file that is there is kept,
   and the new template goes to `<out>/measure/measurements.csv`.
2. A person at the bench fills `serial`, `date` (yyyy-mm-dd), `ambient_c`, `condition` (the supply and
   load as set), `value` and `instrument` (make and model). An agent never fills these columns. Copy a
   row for a second board or condition. Leave `design` as written: it names the board file.
3. To record a current, or a value the template leaves out, add a row with the deck, the measure, the
   place in `node`, the design and the unit.
4. Run `workcenter measured <project>`. Read each line:

   | The line says | Do |
   |---|---|
   | `IN ENVELOPE` | The corners predicted it. Nothing to do. |
   | `MODEL OFF ... is X below the predicted ...` | The board holds its bound and the deck is wrong. Find the part, load or parasitic the deck lacks; fix the deck from a document, never by fitting it to the reading. The record keeps the first prediction (`first compared: model off`). |
   | `BOARD FAILS ... is X above the bound` | The board is outside its requirement. Check the bench against `condition` and `set`, read again as a new row, then change the design. Never widen the bound to the reading. |
   | `NO ENVELOPE` | The deck ran no corners. Add it to `sim/corners.json`. |
   | `NOT JUDGED` | The line says why: an ambient outside the corners' temperatures, or a bound held as written only. |
   | `NOT PREDICTED` | No deck reads that point. The reading is recorded. |
   | `OTHER DESIGN` | The board file changed since the reading. It proves nothing of this one. |
   | `NOT TAKEN ... line N: ...` | The row lacks what the line names. Whoever measured completes it. |
   | `CHANGED`, `REMOVED` | A reading on the record is not as it was in the file. Say why in the commit. |
   | `nothing was measured` | No file, or no value in it. Write no "measured" in the README. |

5. Commit `measurements.csv` and `measured.json` together. A README says "measured" only of a value
   that is in that record.

Exit codes: 0 when every judged reading is inside its envelope; 1 on a reading outside the envelope or
the bound, a row not taken or a red SIM; 2 when nothing was measured or judged.

## `WORKCENTER.md`, after the paragraph on `workcenter measure`

Not a gate: `workcenter measured <project>` holds a built board's bench readings to SIM.
`--template` writes `measurements.csv` for a person to fill. The command runs SIM, compares each reading
with the corners' envelope and the bound, and writes `measured.json` beside it and
`build/measure/measured.md`. It fills in no reading: with none, it says nothing was measured and exits 2.
The `fabrication` skill is the procedure; `tools/measured.py`'s docstring is the record's format.

## `ee-agent-kit/docs/CONFIGURATION.md`

In the table of `tools/workcenter`'s flags:

| `PROJECT` | measured | none | The project whose `measurements.csv` to hold to a fresh SIM run. Writes `<project>/measured.json` and `<out>/measure/measured.md`. `--out DIR` names the output folder (default `<project>/build`). |
| `--template` | measured | off | Write `<project>/measurements.csv` to fill, or `<out>/measure/measurements.csv` when the project has one. Starts no engine and does not wait for the engine lock. |

In the engine lock's table:

| `measured` | yes, except `--template`: it runs the project's sim, every deck and corner, as `measure` does | not measured | |

Then add `"tools/measured.py",  # and measured` to the list in
`tests/test_gates.py::test_every_cli_flag_is_in_the_configuration_table`.

## `ee-agent-kit/STATUS.md`

| Bench readings against predictions | 🚧 | `workcenter measured`, `tools/measured.py`, `tests/test_measured.py`. No board has been built and measured with it: every reading in the tests is made up and marked TEST DATA. |

## `ee-agent-kit/MISTAKES.md` (the integrator numbers it)

## M<n> — 2026-12-24 — The plan of measurements put the probes the wrong way round for a negated measure
What happened: `workcenter measure` planned `let vneg = -v(out)` with the probe at /OUT and the reference at ground, beside a span and a prediction of the opposite sign. A right board would have read as a failed one. Found by reading `_read_let` while writing `workcenter measured`; `tests/test_measured.py::test_the_plan_of_measurements_swaps_them_too` failed on the old code.
Cost: none known; no board was measured from such a plan.
Root cause: `_shape` calls `-X` and `X` both "plain", and the sign was dropped with no test on a negated voltage. Now `measured.turned` swaps the 2 probes.
Process: P18

## For the claims checker

`import measured; readings, why = measured.evidence(project_dir, "divider", "vout")`

- `readings` is the list of current readings of that measure; `why` is "" when there are any.
  With none, `readings` is empty and `why` is the line to print. Leave out the 2 names for every reading.
- It starts no engine. It refuses a record marked TEST DATA, one whose board file, `sim/` files or
  `measurements.csv` changed since, and one whose values or verdicts do not hold.
- Each reading has `what`, `value`, `instrument` and `date`, the 4 keys `build-record.json` asks of a
  measurement, with `serial`, `unit`, `condition`, `verdict`, `off`, `envelope`, `bound` and `history`.
- "Measured 2.49 V" needs a reading. "Measured to meet its bound" needs a verdict other than
  `outside-bound`, `not-judged` or `not-predicted`. "Measured as predicted" needs `inside-envelope`
  and an empty `history`: a later prediction is a fit.
- Not seen without a run: a maker's model changed outside `sim/`, an envelope edited by hand.
