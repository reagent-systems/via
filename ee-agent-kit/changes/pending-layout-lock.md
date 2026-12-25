# Pending: what the shared documents need for `layout-lock`

For the integrator. Each part goes into the file its heading names, then this file is deleted. Until then
3 tests of tests/test_docs.py are red on this branch: `test_every_command_is_in_the_readme_and_in_the_contract`,
`test_every_skill_is_in_the_readme_and_in_the_contract` and `test_every_tool_file_is_in_the_readme`.
`python3 tools/ci/changes.py check` may refuse this file's name, as it is no change file.

## README.md

`<summary>The 42 commands</summary>`: add 2 to the count. Rows of the commands table:

| `lock` | Keep the places of parts, and nets' copper, as the board file holds them now, a board edited by hand in KiCad too, in `design.lock.json` beside the design file; every later `design` holds them, or stops and says why. A place that breaks a DRC rule is refused with the rule. |
| `unlock` | Take locks out of `design.lock.json`: the design places those parts again. |

Row of the files table:

| `tools/layoutlock.py` | The layout locks: `workcenter lock` and `unlock`, the hooks in `Design.add`, `kicadgen.load_design` and `placer.place`, and the judge of a lock a design can no longer keep. Standard library only. |

`.claude/skills/` row: add `layout-lock` after `land`.

## WORKCENTER.md

Skills table:

| `layout-lock` | A person moved a part or drew copper in KiCad, or a review accepted a placement, and it must stay when the board is generated again; `design` prints a `lock:` line. |

Beside the paragraphs that are not gates:

Not a gate: `workcenter lock <project> [REF...] [--net NET] [--note TEXT] [--board FILE] [--list]` keeps the
places of parts, and nets' copper, from the board file in `design.lock.json` beside `design.py`. With no name
it takes every part and the tracks and vias locked in KiCad. It loads the design with the new locks and runs
KiCad's DRC on the board the design would write; exit 1 with the rule and nothing written for a place that
breaks one, exit 2 and nothing written with no kicad-cli. `workcenter design` holds every lock. A lock whose
part is gone, whose footprint changed or that breaks a rule stops it: 1 `lock:` line each, exit 1, nothing
written. `workcenter unlock <project> [REF...] [--net NET] [--all]` gives locks up. Commit the lock file.

## ee-agent-kit/docs/CONFIGURATION.md

| `--net NET` | lock, unlock | none | A net whose copper is locked as the board draws it, or unlocked; may be given again. |
| `--board FILE` | lock | the design's board beside it | The `.kicad_pcb` the places and the copper are read from. |
| `--note TEXT` | lock | none | Who accepted the layout or why, kept in the lock. |
| `--list` | lock | off | Print the locks and write nothing. |
| `--all` | unlock | off | Take out every lock; the file goes with the last one. |

Engine lock table: `lock` and `unlock` never take the lock; `lock` runs 1 DRC of an unrouted board, as `drc`.

File row: `design.lock.json` (`<design file's stem>.lock.json`), written by `workcenter lock` alone, committed.

## ee-agent-kit/PROCESSES.md

P4, where a board is generated again after a person edited it:

- Before `workcenter design` runs on a board a person edited in KiCad, lock what they changed
  (`workcenter lock <project> REF...`, `--net NET` for copper). `design` writes the board over, and only a
  lock brings the edit back.

## ee-agent-kit/STATUS.md

| Layout locks (`workcenter lock`, `unlock`) | built | `tools/layoutlock.py`, the `layout-lock` skill, `tests/test_layoutlock.py`. A place or copper a person accepted is held by `design`, the placer, its cache and the routers' hand copper. Not held: pours, arcs, blind, buried and micro vias. |

Count 1 more test file, 2 more commands, 1 more skill.

## ee-agent-kit/MISTAKES.md

### M(next) — 2026-12-24 — The layout locks' code and first tests went in by heredoc and replace scripts
What happened: `tools/layoutlock.py`, `tests/boards/lock_board.py` and the first `tests/test_layoutlock.py`
were written with `cat > ... <<'EOF'`, and the hooks in `tools/kicadgen.py`, `tools/placer.py`,
`tools/workcenter` and `tools/enginelock.py` with a `python3` replace script: the slip of M370, M373 and M375.
The replace script asserted that each anchor stood once, but it wrote file by file, not after every anchor of
every file was checked. `git diff` was read after it, and the later edits went through the Edit and Write tools.
The code was written before its tests; the tests were then run against the tree without the hooks, where
34 of the 35 that start no engine failed.
Cost: none found; recorded because the rule says every slip is.
Root cause: P9 was read after the first edits, not before them.
Process: P9
