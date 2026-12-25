# Pending text of the check `edge-hole-parts`

For the integrator. Each heading names the document its text goes into. Delete this file when they hold it.
The change line itself is in `2026-12-24-edge-hole-parts.md`.

## `.claude/skills/board-gates/SKILL.md` and its copy in `ee-agent-kit/skills/`, "Common violations"

- `drc: edge-hole ...`: copper or a part too near the board's edge, a V-cut, a tab or a hole. The line names the
  part or the net, the layer, the place, the distance, the limit with its document, and what to do after `Fix:`.

| Rule | What it holds | Limit | Document |
|---|---|---|---|
| `copper-edge` | copper on any layer to Edge.Cuts, cutouts included | 0.2 mm, or the named fab's own | JLCPCB; OSH Park 0.381 mm |
| `copper-vcut` | copper to a V-cut line | 0.4 mm | JLCPCB |
| `copper-hole` | copper to the wall of a hole with no plating | 0.2 mm | JLCPCB |
| `copper-bite` | a track or a via to a mouse bite | 3.18 mm | Millennium Circuits |
| `part-vcut` | a part's body to a V-cut | 1.0 mm | JLCPCB; Millennium Circuits 1.27 mm |
| `part-bite` | a part's body to a mouse bite | 3.18 mm | Millennium Circuits |
| `part-edge` | a part over the edge or off the board | a property, no number | none |
| `ceramic-vcut` | a ceramic capacitor to a V-cut | 3.18 mm | Millennium Circuits |
| `ceramic-zone` | a ceramic capacitor across a V-cut, not along it | inside 5 mm | Vishay 49088, page 2 |
| `ceramic-bite` | a ceramic capacitor to a mouse bite | 6.35 mm | Millennium Circuits |
| `ceramic-hole` | a ceramic capacitor to a screw hole | 5 mm | Knowles, page 3, figure 3 |
| `vcut-line` | a V-cut that is said and not drawn from side to side | a property | JLCPCB help, V-cut item 4 |

How to draw what the check reads:

- A V-cut: 1 level or upright line from side to side of the board on a user layer, with the text `V-CUT` on that
  layer. Or `panel.json` with `"cuts": {"type": "vcuts"}`: the sides that meet another board or the frame are held.
- A tab: its mouse bites as holes with no plating, 3 or more in a row by the edge.
- A screw hole: a footprint of KiCad's `MountingHole` library.

What the board cannot say goes in `edge-hole.json` beside the `.kicad_pcb`, 1 reason each. A statement that the
board contradicts fails:

```json
{
  "at_edge": {"SW1": "slide switch, its lever passes the edge"},
  "not_a_screw_hole": {"TP4": "a wire is soldered in it"},
  "soft_termination": {"C7": {"mpn": "the MPN on the board or in parts.csv", "document": "its datasheet's URL"}}
}
```

Ceramic capacitors within 5 mm of a plain routed edge are no failure. The record's `edge_hole.note` names them: a
panel that the fab or the assembler draws is in no file the gate reads.

`tools/guide.py`'s hint for `drc: edge-hole` points at "Common violations". Point it at the heading this text gets.

## `ee-agent-kit/ROUTING.md`

| A part, a track or a pour near the board's edge, a V-cut, a tab or a screw hole | `../.claude/skills/board-gates/SKILL.md` | The DRC gate prints each `edge-hole` line; `rules/edge-hole-parts.json` holds the limits; `edge-hole.json` states what the board cannot say. |

## Configuration (the files a project may hold)

| File | Read by | Keys |
|---|---|---|
| `edge-hole.json` | the DRC gate and EXPORT's panel check | `at_edge`: designator to reason; `not_a_screw_hole`: designator to reason; `soft_termination`: designator to `mpn` and `document` |
| `panel.json` | EXPORT, and now DRC | DRC reads `cuts.type`, `layout.rows`, `layout.cols`, `layout.rotation` and `framing.type` |

## `ee-agent-kit/STATUS.md`

| Copper and parts near an edge, a V-cut, a tab or a hole | 🚧 | `tools/edgeparts.py`, `rules/edge-hole-parts.json`, `tests/test_edgeparts.py` (49 tests), fixtures `pass-edge-hole` and 5 `fail-edge-hole-*`. Not run here: a panel made by KiKit, which this machine lacks; the panel check is tested on a hand-written panel board. |

## `ee-agent-kit/MISTAKES.md`, 2 entries

What happened: Via's DRC gate took the project's own least distances. A design with `edge_clearance` 0.1 mm and no fab
named passed with a track 0.125 mm from the edge, and nothing read a V-cut, a tab, or a capacitor beside a screw.
Cost: `examples/anc-speaker/v0.1` and `examples/universal-controller/v0.3` were published GREEN with ceramic
capacitors in a screw's stress zone, the first also with its ground pour 0.18 mm from 5 holes with no plating.
Root cause: the gates check what a designer declares, and nobody declares what everyone knows.
Process: P3, new step: before the outline is fixed, say how the board leaves its panel, draw the V-cut or the tab in the
board file or in `panel.json`, and keep the ceramic capacitors out of the 5 mm round each screw hole.

What happened: While building this check, edits of `tools/`, `rules/` and `tests/`, the test file and the fixtures' design
files among them, went in by heredocs and `python3 -` replace scripts, in a session where the hook does not load. 1 of the
replaces met its anchor inside a longer name (`CERAMIC_RE =` in `NOT_CERAMIC_RE =`) and broke the module; 26 tests failed
on it. The files were then read back whole, and later edits went through the Edit and Write tools.
Cost: 1 broken module, found by its tests 1 run later.
Root cause: P9 was read after the edits, not before the first.
Process: P9, steps 5 and 7.

## For the integrator

- The DRC summary gains `, edge-hole: N fail, M not judged` only when N or M is over 0, so the tests that hold the whole
  summary of a clean board stand unchanged.
- `legend.gate` and `edgeparts.gate` each parse the board. On `examples/threadripper-matx/v0.3` (45 MB) that parse is most
  of the check's time. If several of the new checks parse it too, give them 1 parsed board.
- `python3 tools/ci/changes.py check`, and so `make verify`, refuses this file's name. It passes once this file is gone.
- `rules/references/index.json`: 5 new entries, 3 values more for `jlcpcb-pcb-capabilities`, and
  `rules/edge-hole-parts.json` in the `rules` globs.
