# Assemblers

`assemblers.json` holds what 3 assemblers publish about fiducial marks, edge rails and tooling holes, as 4
services. `tools/fiducials.py` holds a board to the service its project names in `mechanical.json`, under
`fiducials-tooling`: in the DRC
gate for the board, in EXPORT for the panel of a `panel.json`. Each limit is an object:

- `value`: the number, `true`, or `null` for a limit a panel does not take over from the board;
- `document`: an id of `documents`, with the page's URL and the day it was read;
- `says`: the page's own words, which `rules/references/index.json` holds too (`workcenter references fetch`
  says when 1 no longer stands on its page);
- `reading`: how the words were read, where they leave a choice.

| Service | Marks a side | Mark | Opening | Clear circle | Copper to edge | Rails | Parts to edge | Size |
|---|---|---|---|---|---|---|---|---|
| `jlcpcb-economic` | not asked | 1 to 3 mm | 2 x the mark | 2 x the mark, no legend | 3.35 mm | not asked | 2.5 mm | 10 x 10 to 470 x 500 mm, 1 side |
| `jlcpcb-standard` | 3, in 3 quarters | the same | the same | the same | 3.35 mm | 5 mm on 2 opposite edges | 2.5 mm | 70 x 70 to 460 x 500 mm |
| `pcbway` | 3, in 3 quarters, 1 size | 1 to 3 mm | 2 x; 1.7 x on a panel | 2 x, no legend; 1.7 x on a panel | 5 mm; not held on a panel | 3 mm | not published | a panel 50 x 50 to 330 x 530 mm |
| `sierra-circuits` | 3, and 2 by each quad package | 1 to 3 mm, no paste | bare copper | 2 x the mark | 3 mm | no width published | not published | not published |

PCBWay asks tooling holes: 1 or more on a board (the page gives no count), 4 on a panel, 2 mm, not plated.
`not_held` in each service names what its pages say and the check does not hold, or do not ask.

JLCPCB's pages do not agree on Economic PCBA: its capabilities table says fiducials are `Not necessary`,
and its after-sales page says fiducial and tooling holes are essential and that it drills its own. The
check takes the table. SMEMA 3.1, the standard of fiducial marks, is sold by IPC: it was not read, and no
number here is from it.

## Your own assembler

A project names its own file: `{"assembler": "house.json"}`. The file has `name`, `documents` and `board`,
and may have `marks`, `panel` and `assembler_adds`, in the form of a service of `assemblers.json`:

```json
{
  "name": "House",
  "documents": {"guide": {"url": "https://example.com/dfm", "read": "2026-12-24"}},
  "marks": {"diameter_min_mm": {"value": 1.0, "document": "guide", "says": "1 mm copper"}},
  "board": {"count": {"value": 2, "document": "guide", "says": "2 marks a side"}}
}
```

`board.count` must stand there. Write `null` with the document's words when the assembler asks for no mark.
