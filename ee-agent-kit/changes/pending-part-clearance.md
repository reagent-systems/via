# Pending: what the shared documents need for the check `part-clearance`

For the integrator. Delete this file once each part below is in its place: `tools/ci/changes.py check`
takes no file of this name.

## Overlap with other checks of the same day

- `edge-hole-parts` (`tools/edgeparts.py`) has `part-edge`, a body over the board's edge, and `edge-hole.json`
  `at_edge`. This check's `overhang` measures the same thing, reads the side a connector's plug comes from, and
  holds a stated overhang to its length. Keep 1 of the 2 and 1 statement file for it.
- `connector-access` may hold a receptacle to the board's edge too: this check's `edge`.
- The mounting holes' check (`tools/holes.py`, `mounting.json`) gives `pass-first-design` and the project
  template mounting holes. `part-clearance` then asks both for `mechanical.json`
  (`{"enclosure": {"none": "<why>"}}`, or the space and the heights).
- `tools/kicadgen.py` drops the rule areas inside a library footprint (`zone` in `ESP32-WROOM-32E`), so the
  antenna's keep-out is not on the board and this check cannot read it there.

## Skill text: `board-gates`, "Common violations" (and the kit copy)

| Gate | Type | Fix |
|---|---|---|
| DRC | `part-clearance off-board`, `overhang` | Move the part in. A part its maker has hang over: state it under `overhang` in `mechanical.json`, with the drawing. |
| DRC | `part-clearance edge` | Move or turn the connector so that its mouth is at the board's edge. |
| DRC | `part-clearance blocked`, `plugs` | Move the part out of the plug's way, or the 2 connectors apart. |
| DRC | `part-clearance bodies`, `leads` | Move 1 of the 2 parts. Never turn `courtyards_overlap` down. |
| DRC | `part-clearance height` | A lower part, the other face, or a taller enclosure. |
| DRC | `part-clearance stated` | `mechanical.json` and the board or the footprint disagree. The drawing decides. |
| DRC | `part-clearance not judged` | Write the fact the line asks for in `mechanical.json`. |

## Skill text: `board-design`, a step before placing (and the kit copy)

**Say what the board goes into.** Write `mechanical.json` beside the design file before you place a part:

    {"enclosure": {"above_mm": 8.0, "below_mm": 2.5, "source": "<the case's drawing, page>"},
     "heights": {"C12": {"mm": 7.7, "source": "<datasheet, page>"},
                 "Resistor_SMD:R_0603_1608Metric": {"mm": 0.55, "source": "<datasheet, page>"},
                 "J2": {"mm": 8.5, "tail_mm": 1.9, "source": "<drawing, page>"}},
     "overhang": {"U3": {"mm": 6.0, "source": "<the module maker's layout note, page>"}},
     "mates": {"J4": {"to": "left", "length_mm": 6.3, "source": "<drawing, page>"}}}

- No enclosure: `{"enclosure": {"none": "<why no part can touch anything>"}}`.
- A height is given by reference, by value or by footprint, the first that fits in that order.
- `tail_mm`: how far a through-hole part's leads stand out of the other face. `over_mm`: the space under a
  heatsink or a shield that stands over other parts.
- `to`: left, right, top or bottom of the board as drawn, `up`, or `none`. The gate asks for it only where the
  footprint does not show it.
- `edge_mm`: how far the board goes past the edge the connector's footprint draws, where that is meant.
- A connector at the edge: put the footprint's `PCB Edge` line on the board's edge. Leave the way from its
  mouth to the edge free on its side of the board.

## `WORKCENTER.md`, after the paragraph on the legend

Every board's bodies are judged with the DRC (`tools/partclearance.py`): off the board or over its edge, in each
other on 1 side, a lead into a body on the other side, a part in a side-entry plug's way, a plug against the
board or the next plug, and each height against the space `mechanical.json` states. A line starts with
`part-clearance`. What the board does not show and the project does not state is `not judged`, and fails with
`--strict`. A clean board's DRC line says nothing of it; `gates.json` holds its summary under `part_clearance`.

## `docs/CONFIGURATION.md`

No flag and no environment variable. 1 project file:

| File | What it holds | Read by |
|---|---|---|
| `mechanical.json` | `enclosure`, `heights`, `overhang`, `mates` (above), each row with its `source` | the DRC gate, `workcenter check` |
| `rules/part-clearance.json` | A routed edge's tolerance (JLCPCB), the plugs of USB Type-C, Standard-A, Standard-B, JST SH and PH, and the entry side of GCT's USB4115, each with its document and place | `tools/partclearance.py` |

`python3 tools/partclearance.py <board.kicad_pcb>...` runs the check alone, with no engine.

## `MISTAKES.md`: the entry, and its process

- **What happened:** the gates were GREEN on boards where nobody had looked at a part's body. KiCad's DRC compares
  courtyards on 1 side and copper to the edge. It has nothing for a body over the edge, a part in front of a
  connector, a lead under a chip on the other side, or a height. `fail-part-clearance-bodies`, 2 parts in 1
  place, has 0 KiCad errors.
- **Cause:** the gates checked what a designer declared. What everyone knows is declared by nobody.
- **Process:** P4 (Before every route). Step to add: "Put each edge connector's `PCB Edge` line on the board's edge,
  leave its plug's way free, and write `mechanical.json` before the first route."

## `STATUS.md`: the row

| Part clearance (the DRC gate's `part-clearance` lines) | 🚧 | `tools/partclearance.py`, `rules/part-clearance.json`, `mechanical.json`. `tests/test_partclearance.py` (53 tests) on `pass-part-clearance` and 8 `fail-part-clearance-*` boards. Not held: a cable's bend, a finger's room, a height on a board that has no mounting hole and states no enclosure. |

## `DEVLOG.md`: what the sweep of 2026-12-24 found in the newest version of each example

2 failures, both true and small: wyvern v0.2's J2 and J3, the 30-pin headers, hang 0.25 mm over the right edge
(limit 0.2 mm). What is asked and not stated, each fails with `--strict`:

- rosetta v0.3 J1 and J2, herald v0.1 J6: the board goes 1.50 mm past the edge GCT's USB4085 drawing (sheet 2)
  gives. The mouth is still 1.01 mm outside the board, so a plug goes in. Placed as drawn, the library's silkscreen
  is clipped by the edge and KiCad warns, which may be why.
- rosetta v0.3 U3, the ESP32-WROOM-32E: 6.44 mm over the edge, its antenna's end. Likely meant.
- hush v0.1 SW1, a slide switch: 0.57 mm over the edge. Likely meant.
- The side a plug comes from: hush J2 (an audio jack), wyvern J1 and J4, basalt's slots, RJ45 and SATA, and the
  soldered joints of the ring-mouse and fan-bulb boards (`"to": "none"`).
- basalt v0.3 HS1 and HS2: heatsinks over 13 parts, with no height stated for any.
- The enclosure: rosetta, hush, basalt and herald have mounting holes and state none.

## Counts that move when several checks merge

`tests/test_references.py::test_every_document_a_rule_of_the_repository_names_is_in_the_index` holds the count of
the documents the rule files name. This branch wrote the count for its own file alone: run
`workcenter references rules` on the merged tree's rule files and write the sum.
