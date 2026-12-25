---
name: Review
description: Holds a finished KiCad 10 project that has no design file to every gate with `workcenter review` - it proposes the facts a hand-drawn board does not state (ground and power nets, the connectors that leave the device, the ESD protectors, each regulator's nets and input range) for the engineer to confirm, then writes 1 report of findings, each with its rule, source and page, measured value and place on the board.
---

# Review

A board a person drew in KiCad states its parts, its nets and its copper. It does not state which
connector a cable enters, what voltage arrives there or which diode protects the line. Without those,
`workcenter ratings` and the ESD rules of `workcenter drc` judge nothing. `workcenter review` proposes
them from the board, the engineer confirms them, and 1 report holds what every gate found.

## When

- A person asks for a check of a KiCad project that has no `design.py`.
- A board came from outside: a contractor, an open hardware repository, an older product.
- Use the `board-gates` skill instead on a board that Via generates: its design file states these facts.

## Inputs

| File | Holds |
|---|---|
| The project's `.kicad_sch`, `.kicad_pcb` and `.kicad_pro` | The board. A review writes none of them. |
| `parts.csv`, or a field `MPN`, `Mfr. Part #` or `Manufacturer Part Number` on the symbols | Each part's number, which finds its facts. |
| `library/facts/*.json`, in the project's folder or one above | What each part's datasheet says (the `ratings` skill, step 4). A part with no entry is reported as not judged. |

## Steps

1. Run `workcenter review <project>`. It writes `build/review/`: `review.md`, `review.json` with the
   same findings, and `proposal.json`. Exit code 1 is a board with an error, 2 a run with an engine
   missing.
2. Open `proposal.json`. Each entry has its reasons under `why`. Nothing in it is used by a check yet.
   Show the entries to the engineer, and change each one the engineer corrects:
   - `ground`, `power`, `protectors`: `take` to `false` for one that is wrong; add one that is missing.
     A `take` of `null` is a question: the net's name says a supply, and a ground pin stands on it.
   - `connectors`: `leaves` is `true` for one a cable or a user reaches, `false` for one inside. `null`
     is a question: nothing on the board says it.
   - `nets`: `volts` as `[least, greatest]` and `source`, the document or the requirement they come from.
     The voltage in a net's name and a regulator's input range stand under `why` as hints, not values.
   - `loads`: `amps` behind that connector pin and its `source`; 0 for a pin that takes none.
   - `regulators` is for reading. A wrong net there is a wrong facts entry or a wrong drawing.
   Never fill a value the engineer or a document did not give. Leave it `null`.
3. Run `workcenter review <project> --accept`. It writes `ratings.json` and `board-rules.json`, says what
   it left out, and keeps every entry those files held before. A refusal names the place in the file.
4. Run `workcenter review <project>` again. Read the last line:

   | The line says | It means |
   |---|---|
   | `REVIEW CLEAN` | Every gate that had something to run passed, and nothing was left aside. |
   | `REVIEW FOUND NO FAULT (N not confirmed, M not judged)` | No finding, and N facts and M checks are still open. The report lists each. This is no pass of the board. |
   | `REVIEW FOUND NO ERROR (N warnings ...)` | Warnings alone. |
   | `REVIEW FOUND FAULTS (...)` | At least 1 error. No fabrication file is written. |
   | `REVIEW SKIPPED (...)` | An engine is missing, or no gate had anything to run. |

5. Report each finding with its place and its source. A person corrects the board in KiCad: a review
   changes no drawing. `ratings`, `board-rules` and `legend` say what each of their lines asks for.
6. After the drawing changes, run step 4 again. The confirmed facts stay in the 2 project files. If parts
   or nets changed, run `workcenter review <project> --propose`: it writes the proposal new.

`--fab <name>` also holds the board to a fab's limits. `--strict` fails on a warning, on a fact not
confirmed and on a check not judged.

## What a review does not say

- The proposal is a rule on names, pin types and footprint libraries. A net with a name that says nothing
  and no supply pin on it is not proposed.
- The source of a rule of KiCad's own (clearance, an open pin) is the rule's name: its limit is the
  project's net class or board setup, which no document page backs.
- A design with no `sim/` decks has no simulated circuit, and each regulator's junction is not judged.
- Fast pairs, copper heating and fields are judged by `workcenter highspeed`, `copper` and `fields`, each
  from its own file.

## Done when

`workcenter review <project>` exits 0, no fact is left not confirmed, and the engineer has read each line
under `Not judged`.
