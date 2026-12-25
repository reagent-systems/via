# connector-access: what the shared documents need

For the integrator. Delete this file when its parts are in place. Check id: `connector-access`.
Code: `tools/access.py`, `rules/access.json`, `tests/test_access.py`, `tests/boards/access_board.py`,
`tests/boards/pass-access`, `tests/boards/fail-access-{inward,buried,blocked,edge,side,covered,mating,unsaid}`.
Hooks, each marked `connector-access`: `gate_drc` in `tools/workcenter`, `HINTS` and `inputs_of` in
`tools/guide.py`, the DRC key in `tools/quickloop.py`.

## Skill text: `board-gates`, a section "Connectors, buttons and lights a user reaches"

The DRC gate reads each connector, card slot, terminal block, button, light and display from the board and
prints 1 `access` line for each a user cannot reach. Put a port's mouth over the edge its user reaches, a
terminal block's wire side at an edge, and buttons and lights on 1 face with nothing over them.

The mating side is read in this order: `faces` in `access.json`; the `PCB Edge` line the footprint draws;
"vertical", "top entry" or "hinged" in the footprint's name, description or keywords; the contacts (a
right-angle connector is soldered behind its mouth, so its body leans away from its contacts). The last is
taken only where the body leans by more than a contact pad's size on 1 axis alone, and never for a card slot
or a terminal block. In KiCad 10.0.8's libraries 98 connector footprints draw the board's edge; the contacts
decide 82 of them, each for the drawn side.

| Line | What to do |
|---|---|
| `access inward` | Turn the part by 180 degrees, so that its mouth faces the near edge. |
| `access blocked` | Move the part to the edge it faces, or move the parts the line names out of its way. |
| `access buried` | Move it towards the edge by the distance the line gives. |
| `access edge`, `access side` | Move it to an edge or a side `access.json` gives the user. |
| `access covered` | Move it out from under the part the line names. |
| `access access.json`, `access not run` | Correct the file at the entry the line names. |
| `access not judged` | Read the maker's drawing, or ask what the product is, and state it in `access.json`. |

A cable's connector (JST, Molex, a pin header at a right angle) may belong inside the product. Where its plug
has free board as long as the header is deep, facing inwards is `not judged` until `inside` says so; with
less than that no plug goes in, and it fails. A flat flex, a board-to-board connector and an M.2, NGFF, mini
PCIe or SO-DIMM socket are joined at assembly and are not judged as a user's. A part marked DNP or left out
of the BOM is judged as any other.

`python3 tools/access.py <board.kicad_pcb> [--strict]` runs the check alone, with no engine.

## Skill text: `board-design`, 1 step after placement

State the user's edges and side in `access.json` before placing (`d.files["access.json"]` writes it from the
design file), then place ports, terminal blocks, card slots, buttons and lights first.

## Configuration rows: `access.json`, beside the board (optional)

| Key | Value | When |
|---|---|---|
| `user_edges` | `{"right": "<what of the product is there>"}`; right, left, top, bottom of the board as the editor shows it | The user's parts face more than 1 edge. A part at another edge then fails. |
| `user_side` | `{"front": "<why>"}`, `back`, or both | Buttons, lights, displays or upright ports stand on both faces. |
| `inside` | `{"J9": "<why no user reaches it>"}` | A connector used at assembly or service alone. A connector `board-rules.json` lists under `inside` counts too. |
| `faces` | `{"J2": {"faces": "bottom", "document": "<drawing, page>"}}`; the side of the footprint as its library draws it at 0 degrees, or `up`; the key is a reference or a footprint's name, 1 row for all of it | The footprint does not say its mating side. |
| `setback` | `{"J1": {"mm": 0.5, "document": "<drawing, page>"}}` | A port behind its edge whose footprint draws no board edge. Refused where the footprint draws one. |
| `openings` | `{"J3": "<why its plug has room there>"}` | A mouth at a cutout with board past it. |

An unknown key, a reason left out or a reference the board does not have fails.

## Mistake entry

What happened: nothing in Via looked at where a connector stands. A USB port turned into the middle of a
board passed every gate; `board-loop`'s checklist had the line "Every connector and control is reachable at
the edge", as something no gate reads. `examples/universal-controller/v0.3` was published with J9, the
cell's JST PH header, 4.00 mm from the button its plug would have to pass.
Root cause: the gates judged what a design declares. Nobody declares what everybody knows.
Process: `PROCESSES.md`, the process a board's placement follows: add the step "`access.json` names the
user's edges and side before the first part is placed; the DRC gate's `access` lines are 0".
In `board-loop`'s checklist the Function row no longer needs the reach of connectors.

A second entry, for P9 step 7: some edits of this branch went in through `python3 - <<'E'` replace scripts,
the slip of M370, M373 and M375. Each asserted its anchor; the diff was read before the commit.

## STATUS rows

- "Reach of connectors, buttons and lights (the DRC gate's `access` lines)": `tools/access.py`,
  `rules/access.json`, 9 fixtures, `tests/test_access.py` (58 tests, 2 of them with KiCad).
- `rules/references/index.json` holds 2 more documents: `gct-usb4085`, `jst-ph`.
- For the examples' own agents (`python3 tools/access.py <board>`, 2026-12-24):
  - rosetta v0.3: 1 fail (J9, blocked), 2 not judged (SW10 and SW11's side; which of its 2 faces is the user's).
  - hush v0.1: 2 not judged (J2's mating side; 2 edges). herald v0.1: 3 (the 5 terminal blocks, 3 footprints).
    wyvern v0.2: 1 (J4). basalt v0.3: 2 (the PCIe slots, the DIMM sockets).
  - the 4 boards of fan-bulb v0.1 and the 8 of ring-mouse v0.5: 0 fail, 0 not judged.

## Where the limits come from

- How far the board may reach under a port: the edge its footprint draws, its maker's layout (GCT USB4085,
  sheet 2 of 3: the board ends 2.51 mm behind the mouth, and a mated plug's body stands 2.10 mm off it; read
  2026-12-24, https://gct.co/Files/Drawings/USB4085.pdf), or `setback` with its document. USB Type-C R2.5,
  3.10.3, page 146, says why.
- The free board a cable's plug needs: the header's own depth (JST PH, page 1, side entry type: the housing
  slides whole into the header; read 2026-12-24, https://www.jst-mfg.com/product/pdf/eng/ePH.pdf). The
  copy's text layer is broken, so its figures were not taken: the rule uses the part's own size.
- "Further than its own body is deep" and "more board before it than behind it" are properties of the board
  and the part. No document gives a number, and none was made up.

## What can still fool it

- A connector with no connector's reference, library, words, pin names or schematic symbol.
- A footprint that draws the body or the `PCB Edge` line wrong: the footprint-drawing check's work.
- A reason in `access.json` that is not true. The DRC line counts what is stated, and nothing proves it.
- A button that works from the side and whose footprint does not say so is taken as pressed from above.
- Heights: a low part before a high mouth counts as in the way.
- The board's own edge fingers, coin cell holders, potentiometers and encoders are not judged.
