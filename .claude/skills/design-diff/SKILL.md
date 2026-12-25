---
name: Design diff
description: Says what changed on a board between 2 states of it, by meaning and not by text - each part added, removed, moved, turned or with another value or footprint, each net's tracks with their length and width before and after, vias, zones and renamed nets - from a commit, a build folder or another board file, with a picture that marks the changes and a Markdown file for a pull request.
---

# Design diff

A regenerated `.kicad_pcb` differs in text where nothing changed, and hides 1 moved capacitor among
thousands of lines. `workcenter diff` reads both boards and names what changed. It is no gate: it says
what is different, never whether it is good.

## When

- A design file changed and the board was written again: before the commit, read what the change did.
- `workcenter design --check` says a file differs, and the reader must know what.
- A pull request changes a board.

## Steps

1. Commit the board. Change `design.py`. Run `workcenter design design.py --route`.
2. `workcenter diff <project>` compares the board with the last commit. `--against` takes another state:

   | `--against` | The board before |
   |---|---|
   | nothing | The last commit, `HEAD`. |
   | `HEAD~3`, a branch, a tag, a commit | The same file at that commit. |
   | `build` (a build folder) | The board before the last `design --route`, in `build/route/before/`. |
   | a folder, or a `.kicad_pcb` | That board: an older version of the project, a variant. |

   A file or a folder with a board comes before a commit of the same name.
3. Read each line. A part or a net the change was not to touch is the finding: fix the design file and
   build again. A value change that names a track means the router drew the net otherwise.
4. Look at `<project>/build/diff/diff.png` (`diff.svg` where `rsvg-convert` is not installed): gray is the same in both,
   orange and dashed is gone, blue is new.
5. Put the lines into the commit's message or the pull request; `build/diff/diff.md` is Markdown.

## What it reads

- The board file alone, without KiCad. It does not compare the schematic. A `.kicad_pro` or `.kicad_dru`
  that differs is named in a `note:` line, and its rules are not compared.
- No change: a UUID, a net's number, the order of items, a track drawn from its other end or cut in
  pieces, and 0.001 mm or less.
- `note: ... filled again`: a pour whose outline and settings stand has another area, because the copper
  round it moved. It is counted in no section.
- `note: the 2 files have 2 formats`: 1 board was written by the generator and 1 saved by KiCad 10 (a
  board with a pour is). Parts, places, values, tracks and vias are compared; drawings, setup and settings
  are not. Fill and save both with the same KiCad to compare all of it.

Exit code 0: compared, whatever it found; with `--exit-code`, 1 when the boards differ. 2: a state is not
there, or is no whole board, with 1 line that says which.

## The decision log

Where `<project>/build/decisions.json` is there (or `--decisions FILE`), each line ends with the ids of the
entries that name its part or its net: `C3: moved 4.20 mm, ... [D12]`. Of an entry the diff reads `id`,
`refs` (references), `nets` and `stage` (`placement`, `routing` or another). No log, no ids; nothing fails.

## On a pull request

`tools/ci/diffcomment.py` writes 1 Markdown file for every board the branch changed. It posts nothing.

```sh
python3 .via/tools/ci/diffcomment.py --base origin/main --out diff.md --pictures diff-pictures
```

The checkout needs the branch's history (`fetch-depth: 0`). The file's first line,
`<!-- workcenter diff -->`, lets the workflow find its own comment and rewrite it. A net's name and a value
stand in code spans, so a board's text is no markup and no mention.
