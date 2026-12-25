# Pending documents of the check `copper-defects`

For the integrator: move each part to its document, then delete this file (`tools/ci/changes.py check`
refuses its name). The change lines are in `2026-12-24-copper-defects.md` and
`2026-12-24-block-links-square.md`.

## Hook

`tools/workcenter`, `gate_drc`: 3 places marked `copper-defects` or named `copper`, after the legend's
(the call, the summary, the details with `failures` and `warnings`). `tools/guide.py` `HINTS`: 1 row marked
`copper-defects`. A clean board adds nothing to the DRC line, so tests that hold that line whole stand; the
JSON record's `details.copper_defects` holds the verdict and the label of the limits on every run. The check
starts KiCad's Python 1 time for a board (`tools/kicadchild.py python()`), beside the DRC's `kicad-cli`.

`rules/references/index.json` has 4 new documents, 5 new values on 3 fab pages and 1 new glob
(`rules/copper-defects.json`). `tests/test_references.py` counts 95 documents in 46 files: a merge with
another check adds both counts (this check adds 4 and 1). `tests/test_references_pages.py` lists the web pages:
this check adds 2.

`tools/blocks.py` `Block.finish` changed: a link between 2 pads turns square inside a pad.
`tests/boards/block_battery.py` (ntc, protect), `block_i2c.py`, `block_charger.py`, `block_buck.py` and
`block_mcu.py` draw 1 or more links by hand, and the boards of pass-block-ntc, -protect, -charger, -i2c,
-i2c-2x, -buck, -buck-2x and -mcu are routed again.
Their schematics keep KiCad 10.0.9's library text (commit 0a47fa0): KiCad 10.0.8 writes 1 line of -charger and
-protect otherwise, and the 2 tests that compare them fail there, as they do on the trunk.

## Skill text: `board-gates`, the DRC lines (`copper ...`)

Nothing is declared. The DRC gate reads the board's copper and mask with KiCad's geometry. Each line names
the net, the layer, the place in mm, the limit with its document, and the step:

- `copper acute`: 2 tracks of a net with less than 90 degrees of bare board between them. Bring one in
  square, or turn the corner in 45 degree steps, in the points of `d.track`. A branch at 45 degrees off a
  straight track is one: leave the track square, then turn. A router's track: route again, or draw that net
  by hand; the router keeps it.
- `copper acute not judged`: a track enters a pad at a slant through its flat side. A warning; `--strict`
  fails on it. Bring it in square to the side, or through a corner of the pad.
- `copper stub`: a track ends on nothing, or runs on past its pad and folds back on itself. End it on a pad, a via or a track, or take it out.
- `copper via`: a via joins copper on 1 layer. Join it on a second, or take it out.
- `copper island`: copper that no pad is on, through every via. Give the pour a net, join it, or take it out.
- `copper island not judged`: a drawn shape on no net that touches nothing. Put a mark on the silkscreen.
- `copper empty`: a pour that fills nothing. Fill the board (`workcenter design`), move the pour or take it out.
- `copper sliver`: a track, a pour's `min_thickness`, a neck or a point under the fab's least track. Widen it.
- `copper mask`: 2 mask openings with a web under the fab's least. Move the pads apart, open the mask less,
  or let the openings run together (`solder_mask_min_width` in KiCad's board setup).
- `copper kicad`: KiCad's own check of one of these, a failure whatever its severity.
- `copper silenced`: a severity `ignore`, an exclusion or a rule turns one of KiCad's checks off. Take it out
  and mend the copper it hid.

## `CONFIGURATION.md`: `rules/copper-defects.json` (for the DRC gate)

| Key | Meaning |
|---|---|
| `acute.degrees` | The least angle of bare board between 2 tracks of a net: 90 (Epec, check #4, page 8). `acute.pad_where` is what a slanted pad entry's line says. |
| `via.layers` | The least count of layers a via joins: 2 (Sierra Circuits, DFM Rules). |
| `stub`, `floating`, `sliver` | The document each line names; each is a property with no number. The least width of copper is the `track_width` of the fab's rule set in `rules/`. |
| `mask_web.<fab>` | The fab's least web of solder mask in mm, `colors` it holds for, and `other_mm` for any other mask colour. The board's colour is its stackup's; none named is green. |

A board that names no fab (`Design.fab`, `--fab`) is held to the least of the fabs Via knows: 0.1 mm of
copper and 0.1 mm of mask web in green (JLCPCB).

## `WORKCENTER.md`

The DRC gate also fails copper that a fab cannot etch cleanly or that does nothing (`copper ...` lines).
Nothing is declared for it.

## `MISTAKES.md` entry

Title: KiCad's warnings on stubs, dangling vias and floating copper passed as GREEN, and nothing looked for acid traps

What happened: `track_dangling`, `via_dangling`, `isolated_copper` and `copper_sliver` have KiCad's default
severity `warning`, and the DRC gate is red on warnings with `--strict` alone. `min_connection` and
`min_track_width` are 0 in the project file Via writes, so with no fab named a 0.08 mm track passed. KiCad
has no check that is on for an acute junction, a mask web, or a pour that fills nothing. A project file with
`"track_dangling": "ignore"` passed `--strict` too. Shipped: 4 dangling vias on snapdragon-dev-board v0.2;
acute track junctions on anc-speaker, fan-bulb's driver and light, snapdragon-dev-board and
universal-controller; on threadripper-matx v0.3 a track of /LED_BOOT that runs 1.7 mm past U2.26 and folds
back, which KiCad takes for joined; mask webs of 0.01 mm on fire-alarm-communicator's J4. The protect block drew its own
links pad middle to pad middle, 72 degrees to the tracks they met.

Cost: published examples a fab's CAM engineer would send back.

Root cause: the gate took KiCad's severities as the list of what matters. A default made for a person who
reads the warnings was read by a program that counts errors.

Process: P3, a new step: for each check an engine has, write down whether it is on, at what severity, and
what the gate does with it; a check the gate relies on is judged from the board, not from the severity.

## `STATUS.md`

`tests/test_copperdefects.py`: 38 tests, 20 of them start KiCad. 11 new fixture boards (`pass-defect`,
`fail-defect-*`). The integrator counts again after the merge.

## Known limits of the check

- A slanted pad entry is a warning, not a failure: routers make them on most boards (the sweep's count is in
  the helper's report), and neither document says one fails. A route step that squares pad entries would let
  the owner make it a failure: a roadmap candidate.
- Notches at round pads, at the rounded corners of pads and along a pour's outline are not looked at.
- Copper text, and drawn copper that touches a net's copper, are not judged as islands.
- A stub that ends in a small ring of track has no loose end and is not found.
- A pad that nothing connects (a test point on no net) makes the copper it stands on count as used.
- A rule set from outside `rules/` (`Design.fab` with a path) is taken at its word for the least track.
- Thin gaps between 2 pieces of 1 net (resist slivers) are not looked at.
