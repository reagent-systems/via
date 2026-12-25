# Pending: what the shared documents need for `workcenter diff`

For the integrator, who folds each part into its document and deletes this file. Until WORKCENTER.md holds
part 1, 2 tests of tests/test_docs.py are red, by design: `test_every_command_is_in_the_readme_and_in_the_contract`
and `test_every_skill_is_in_the_readme_and_in_the_contract`. README.md is edited on the branch: its count of
commands (43) and its list of skills change again when another branch adds one. `tools/ci/changes.py check` names this file as a fault until it is gone.

## 1. WORKCENTER.md

After the gates' section, as `workcenter legend` has it:

> Not a gate: `workcenter diff <project> [--against STATE] [--decisions FILE] [--exit-code]` says what changed
> on the board since the last commit, or from another commit, a build folder or a board file: parts added,
> removed, moved, turned or with another value or footprint, each net's tracks with length and width before
> and after, vias, zones and renamed nets. It reads the board files without KiCad and writes `diff.json`,
> `diff.md` and the picture into `build/diff/`.

In the table of skills, after `copper`:

> | `design-diff` | What changed on a board between 2 states of it: after a design file changed, before the commit, and on a pull request. |

## 2. ee-agent-kit/ROUTING.md

> | What a regeneration changed on a board; a diff for a pull request | `../.claude/skills/design-diff/SKILL.md` | `workcenter diff`; `tools/ci/diffcomment.py` |

## 3. ee-agent-kit/docs/CONFIGURATION.md

Flags:

> | `--against STATE` | diff | `HEAD` | The board before: a `.kicad_pcb`, a folder that holds 1, a build folder (its `route/before/`, the board before the last `design --route`) or a commit. A file or folder with a board comes before a commit of the same name. |
> | `--decisions FILE` | diff | `<project>/build/decisions.json` | The decision log whose entry ids each change carries; an absent log links nothing. |
> | `--exit-code` | diff | off | Exit 1 when the boards differ; without it a comparison made is exit 0. |

`--out` takes `diff` too: the files go into `<out>/diff/`.

The engine lock's table: `diff` takes no turn: it starts no engine. 20.1 s of processor time on the largest
pair of the examples (2 boards of 42 and 45 MB); 0.5 s on a board of 4 parts.

`build/diff/diff.json`: the format is the docstring of `tools/boarddiff.py`, `"format": 1`.

## 4. The interface with the decision log

`tools/boarddiff.py` reads `<project>/build/decisions.json`: a list of entries, or an object with that list
under `decisions`. Of an entry it reads:

| Field | Type | Used for |
|---|---|---|
| `id` | text | What a change is given. An entry without one is passed over. |
| `refs` | list of references | The parts the decision is about. |
| `nets` | list of net names, with or without KiCad's leading `/` | The nets it is about. |
| `stage` | text | `placement`: linked to a part added, removed, moved or turned. `routing`: to tracks and vias. Any other: to every change of what it names. |

Built against a stand-in written in tests/test_boarddiff.py, as no log was on `main`. If the log names these
fields otherwise, `link()` in tools/boarddiff.py is the 1 place to change.

## 5. The board-ci skill

A step after the checkout (`fetch-depth: 0`), for a workflow that shows the diff in the job's summary:

```yaml
      - name: What changed on each board
        env:
          BASE: ${{ github.base_ref }}
        run: |
          python3 .via/tools/ci/diffcomment.py --base "origin/$BASE" --out "$RUNNER_TEMP/diff.md"
          cat "$RUNNER_TEMP/diff.md" >> "$GITHUB_STEP_SUMMARY"
```

Not run in a workflow here. `board-gates.yml` is not changed.

## 6. STATUS.md

tests/test_boarddiff.py: 47 tests, no engine. tests/test_boarddiff_design.py: 9 tests, 7 with the KiCad
libraries alone and 2 with FreeRouting. Neither ran on macOS or Windows.

## 7. Limits to put on the roadmap

- The schematic is not compared; a project file or a rule file that differs is named, not read.
- A board the generator wrote and one KiCad 10 saved are compared in parts, places, tracks and vias only.
- `design` does not run the diff by itself.
