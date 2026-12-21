# Hush — board prototype v0.2

> The current version of the [Hush prototype series](../README.md), started as a copy of [`../v0.1/`](../v0.1/). The earlier version is the sibling folder [`../v0.1/`](../v0.1/).

Hush is a speaker that listens to the room and plays the inverse wave. A ring of circuit board sits
on the face of a 40 mm speaker driver. Through the ring's three windows you see the cone; at the
centre, on three spokes, a MEMS microphone listens 4 mm in front of it. Two op-amps turn what the
mic hears into its inverse, a class-D amplifier plays it, and a hum in front of the speaker cancels
in the air: 150 Hz comes out 18.8 dB quieter where the mic listens. Music from a phone plays at the
same time; the loop takes it as its target instead of cancelling it. There is no microcontroller and
no firmware: the inverse is made by analog parts within a few microseconds, which a feedback loop
through 4 mm of air needs.

This folder is a whole KiCad 10 project made with Via: `design.py` is the board, and
the `.kicad_*` files beside it are what `workcenter design` writes from it. The datasheets and
models it reads are in [`../library/`](../library/), the decks that prove the loop in [`sim/`](sim/),
the 3D bodies KiCad has none for in [`models/`](models/), its own 2 footprints in
[`footprints/hush.pretty/`](footprints/hush.pretty/), the pictures in [`docs/`](docs/).

| Item | State |
|---|---|
| Schematic | 1 sheet, wired, in blocks the way the signal flows; ERC 0 errors, 0 warnings; no parity warning in the DRC (P24) |
| Board | A ring 62 mm across round a 33 mm opening, a 9.2 mm hub on 3 spokes, a flat at the west edge where the line-in jack stands; 4 layers, 1.6 mm; 62 parts, all on the front; black mask, white silkscreen, ENIG. 0.2 mm tracks, 0.15 mm clearance, 0.5/0.3 mm vias |
| Gates | `workcenter gates . --strict`: GREEN on 2026-12-20, no warning (see [`docs/gates.md`](docs/gates.md)): ERC 0 errors, 0 warnings; DRC 0 errors, 0 warnings, 0 unconnected, 0 parity, the legend 0 fail and 0 not judged; SIM 11 decks, 1394 corner runs, 0 failures, every fitted part's heat held; EXPORT 7/7 outputs. `workcenter next .`: nothing for the bench |
| Ratings | `workcenter ratings .`: RATINGS HELD, 120 lines hold, 0 not judged (NASA EEE-INST-002) |
| Parts' heat | The SIM gate's thermal rule asks every fitted part and holds each one: see [Parts' heat](#parts-heat) |
| Datasheets and models | The datasheets of the 5 chips, the mic, the LED, the trimmer, the switch, the 2 connectors, Yageo's and KEMET's series sheets, 9 Murata capacitors' reference sheets and the speaker driver, and TI's TLV9062 model, in [`../library/`](../library/) with their revisions and hashes in `sources.csv`. 3 models written here, each held to its source in a deck of its own: the PAM8302A's, a TLV9061 fitted to TI's and an LP5907 fitted to its datasheet. 11 decks, 2 of them for the parts' heat |
| Cancelling | At the mic, nominal and at the worst corner: 7.5 and 3.0 dB at 50 Hz, 14.2 and 8.6 dB at 100 Hz, 20.4 and 16.8 dB at 200 Hz, 16.9 and 12.1 dB at 300 Hz, 11.2 and 6.8 dB at 500 Hz. No frequency louder by more than 2.6 dB, 5.9 dB at the worst corner |
| Verification | Not written yet (P28): see Open items |
| Firmware | None: the loop is analog |
| Built | Not ordered, not built |

v0.1 (the first board, RED under the legend and thermal checks Via added after it was drawn) is
under [`../v0.1/`](../v0.1/); its last commit is `5fdfa79`.

## Images

<img src="docs/assembly-spin.gif" width="616" alt="Hush on its speaker driver, turning: the black ring with the cone showing through its three windows, the mic on the hub, USB-C and the line-in jack at the edge">

| Assembly | From the side |
|---|---|
| <img src="docs/assembly-iso.png" width="400" alt="Hush on the CE40-4 driver, from above and to the side"> | <img src="docs/assembly-side.png" width="400" alt="Hush on the CE40-4 driver, from the side: the ring on the frame's face, the magnet behind"> |

| Front | Back |
|---|---|
| <img src="docs/board-3d-top.png" width="400" alt="The front: the parts on 4 tracks round the ring, the mic on the hub"> | <img src="docs/board-3d-bottom.png" width="400" alt="The back: the noise and its inverse circling the ring in white and shrinking to one line, gold rims round the edge, the windows and the mic's port"> |

| Turning, from above | Turning, from below |
|---|---|
| <img src="docs/board-spin.gif" width="400" alt="The board turning, from above"> | <img src="docs/board-spin-back.gif" width="400" alt="The board turning, from below"> |

| Every layer | The schematic |
|---|---|
| <img src="docs/layers.png" width="400" alt="Every layer of the board on its own"> | <img src="docs/schematic.png" width="400" alt="The schematic, wired, left to right: power, the mic, the error amplifier, the controller, the amplifier"> |

`workcenter pictures .` draws them all from [`pictures.json`](pictures.json): the board's stills,
layers and both turning GIFs in the board's own colours, and [`assembly.py`](assembly.py), the
ring on its driver, on Via's
`tools/scene.py`. The 3D bodies of the mic and the trimmer come from
[`models/make_models.py`](models/make_models.py); every other body is KiCad's own
(`KICAD10_3DMODEL_DIR`). The pictures in `docs/` are still v0.1's board: this machine has no KiCad 3D model library, so a strict `workcenter pictures .` fails on every part whose body is a library one; draw them again where it is (Open items).


## What changed in v0.2: every part's heat held, a legend that reads, ratings with nothing not judged

v0.1 was drawn before Via's newer checks, and its gates were RED under them (its README, Open items;
the run of 2026-12-20 on v0.1: DRC 124 legend failures and 4 silkscreen warnings; SIM 9 failures, all
of the thermal rule, 3 warnings; ratings 6 lines not judged). The owner asked on 2026-12-20 for the
example boards redone to pass the new system. Every change below is a new part, value, net or
placement, so it is a new version (P22); v0.1 is archived as it was.

| Finding | The owner's answer | What v0.2 does |
|---|---|---|
| U5 over its junction limit: the PAM8302A (MSOP-8, theta_ja 180 °C/W on no board named, taken 2 times) clipping into the 4-ohm CE40-4 reached 260 °C at the worst run | Redo the board so it passes (2026-12-20) | The same amplifier in its U-DFN3030-8 (PAM8302AAYCR, 47.9 °C/W), and a drive the board bounds: R17 127k into IN+ and the line mix brought down by R22 (820 ohm) keep U5 out of clipping, about 3 V across the speaker at the most. Its junction: 63.9 °C as written, 74.4 °C at its worst of 165 runs, under NASA EEE-INST-002's 85 °C, where v0.1's reached 260 °C. The loop keeps its gain with C17 at 2.2 nF and R16 at 22 Mohm (The loop) |
| C10 to C13 (47 nF and 15 nF C0G) in cases no maker makes | as above | KEMET C0G in the cases KEMET makes them: C0805C473J3GACTU for C10 and C11, C0603C153J3GACTU for C12 and C13 (C1003_C0G, table 1A, page 6) |
| RV1: Bourns prints no wiper current for the TC33X | as above | Nidec's ST-4ETA503, whose catalog rates the 50k wiper at 2.24 mA (page 3); its footprint drawn from Nidec's pad outline |
| SW1: a 3-pin SPDT switch can carry no facts, and C&K's sheet answered 403 | as above | A 1-bit slide switch, Nidec CHS-01TA, 2 pins: closed it ties ANC_OFF to +2V8, open R23 holds it low, as before; rated 6 V 100 mA switching (CHS catalog, page 3) |
| J1, J2, J3 asked by the thermal rule with no part number or contact rating | as above | J1 is GCT's USB4125-GF-A (3.00 A on VBUS, 4.25 A on GND, 1.25 A on CC, drawing page 1); J2 is Same Sky's SJ1-3523N (1 A, page 1); J3, the speaker's solder pads, is copper out of the BOM and the placement file with no body |
| R25: the netlist lets 85.9 mA through the 10-ohm 0402, over its power | as above | 47 ohm in 0603 (1/10 W): 26 mA at the most, 32 mW against 50 mW derated; the RC filter's corner falls from 16 kHz to 3.4 kHz |
| U1 under a load step held by no deck | as above | `load_step`, on a model of the LP5907 fitted to its datasheet's load-transient, output and dropout rows (`lp5907_model`) |
| `tlv9061_model`: ngspice's `singular matrix` and `source stepping failed` on TI's model | as above | The deck's `optran 1 0 0` skips the gmin and source stepping that fail and ramps the supplies to the point; same measures, no warning |
| The legend: lettering set letter by letter round the ring (51 and 55 directions a side), the jack's and the switch's silkscreen over the edge | as above | Every text level, 1 direction a side, each label by the thing it names; the back's 3 lines across the top and the bottom, outside the waves. LEGEND HELD |

### Board

- **U5** stands where it stood, square to the board, now a 3 x 3 mm U-DFN. Its exposed pad is
  soldered to copper of its own: the datasheet draws it and names no connection (page 1).
- **The line-in jack** (J2) is Same Sky's SJ1-3523N, 12 mm wide and 14 mm deep. The ring is 14.5 mm
  wide, so the jack stands on a flat of the edge at 180 degrees, 30.31 mm from the centre: its
  footprint's Edge.Cuts are the board's edge there, with the notch its bushing sits in, and the
  circle meets the flat's 2 ends. The footprint is KiCad's with its silkscreen closed across the body
  short of the edge (`footprints/hush.pretty`). R20 to R22 moved 5 degrees east to clear it.
- **The trimmer** (RV1, ST-4EA, 5 x 4.5 mm) stands at 291 degrees; C15 moved in to 23.4 mm at 280.5
  degrees to clear it and the VREF arc's via.
- **The switch** (SW1, CHS-01TA) stands 2.4 mm inside the edge at 0 degrees, its slider on top.
- **C10 to C13** in their larger cases: C10 at 223.5 degrees, C13 at 213, R13 at 205, R9 at 236,
  R12 at 228 on the error amplifier's tracks.
- **The legend**: the front's labels (HUSH, 5V, LINE IN, ANC, ON, DEPTH, SPEAKER and the speaker's
  + and -) all level, each beside its part; the back's 3 lines (NOISE + ITS INVERSE = SILENCE across
  the top, HUSH v0.2 and DESIGNED IN PYTHON WITH VIA across the bottom) level and mirrored, each a
  via keep-out. The waves now run from 199 degrees round to 160, clear of the jack's pins.
- **Hand copper**: as in v0.1, CT_OUT and VREF on In2.Cu arcs; the VREF arc's east via moved to
  23.55 mm, between the waves' keep-out and the lettering's.
- **Route**: Tracewright 0.1.1 (`--router auto`, a dense board), 1 round: 497 segments and 44 vias round the hand copper, 0 unrouted; the DRC finds 0 errors and 0 warnings.

### Simulation

- `heat_on` drives U5 the hardest the board can: U3's output a 1 kHz square from rail to rail, the
  line input a 2 V peak square on both channels in antiphase with it, +5V at 5.5 V. U5 takes 0.385 W as written (0.67 A rms in the speaker) and 0.48 W at its worst corner; U2 and U3 2.5 and 3.0 mW.
- `load_step`: +2V8 when its load steps from 1 mA to the 9.2 mA `ratings.json` states and back, from
  LDO_IN at its least, 4.29 V. `lp5907_model` holds the fitted LP5907 to its datasheet's rows.
- The loop decks run with R17 127k, C17 2.2 nF, R16 22 Mohm and R22 820 ohm: 50 Hz -7.5 dB, phase margins 76.9 and 80.2 degrees, 19.5 dB of loop gain at 200 Hz, the hum -18.8 dB, each within 0.1 dB and 1 degree of v0.1's.

### Firmware

None.

### Parts and cost

`parts.csv` names every fitted part's maker and number. Not priced: P25 asks for a distributor's live
prices and stock, which this machine cannot ask (Open items).

### Verification summary

No package yet (Open items).

## What changed in v0.1: the first board

| Finding | The owner's answer | What v0.1 does |
|---|---|---|
| The owner's request of 2026-11-11: a noise cancelling speaker that uses a microphone to play the inverse wave, as an example of what people make with Via; a compact board that looks great | The example in its own folder, iterated until it is gorgeous, merged to `main`; laid out like the owner's Last Hit series | This folder: a feedback loop on a ring that sits on the face of a 40 mm driver, the mic on the cone's axis, music through the loop, the back drawn as the idea itself |

### Board

- **The ring.** The driver, a Dayton Audio CE40-4, has a 40 mm frame round a 33 mm cone and
  surround. The board is a ring 62 mm across whose opening matches the surround, with three windows
  between three spokes, so the cone moves air freely and shows through. The spokes carry a 9.2 mm
  hub, and the hub carries the mic with its port on the cone's axis (`MIC1` at `(CX, CY - 0.68)`,
  turned 270 degrees: the footprint's port is 0.68 mm from its origin). The driver's frame rests on
  the back from the opening to 20 mm out; a parts keep-out holds that annulus clear.
- **Placement.** Every part sits on one of 4 tracks round the ring (18.9, 21.3, 24.2 and 27.6 mm),
  turned with it, in blocks the way the signal flows: the error amplifier west of the mic's spoke,
  the controller east of it, power and the ANC switch on the east edge, the amplifier with the
  speaker's pads south-east, the line input west. Within a block the passives stand in radial
  columns 8 degrees apart, so parts on neighbouring tracks line up. U5, the amplifier, stands square
  to the board: FreeRouting 1.9.0 reached none of its 0.65 mm pins with it turned 26 degrees along
  the ring (M142, P4 step 10). The two lower spokes are track keep-outs on F.Cu and In2.Cu: the hub
  and its spoke north carry the mic's lines and nothing else.
- **Layers.** F.Cu carries the parts and most signals; In1.Cu is a whole ground plane; In2.Cu
  carries signals; B.Cu is a whole ground pour that no track crosses, so the back's art and its gold
  rims sit on unbroken copper.
- **Hand copper.** 2 nets cross a quarter of the ring each, and the router made long detours of
  them: CT_OUT, the anti-noise, from the controller to the amplifier, and VREF across the top. Each
  runs as a concentric arc on In2.Cu between 2 vias, every via and chord probed clear with
  `workcenter inspect probe`. The mic's ground pad is a sealing ring that its footprint keeps out of every pour; a 0.3 mm
  track joins it to 2 vias on the hub.
- **The back.** The noise (0.25 mm) and its inverse (0.15 mm) start beside the line-in jack's inner
  peg hole at full height, braid round the ring and shrink together until they meet as one line:
  noise plus its inverse is silence. Their band, and the band under each line of lettering, is a
  via keep-out, so no via stands under the art.
  Gold rims open the mask over the pour round the edge, along each window over the cone and round
  the mic's port; the edge's rim breaks where the USB-C shell's slots and the jack's outer peg
  cross it. The masks are a near-black at 95 % opacity (`#0B0B0CF2`): under KiCad's named "Black"
  the renders show the ground pour brown. The fab's job file reads it as `R11G11B12`: order black.
- **Review.** Each round, a reviewer who had not seen the board read its renders against a fixed
  checklist and named the 3 worst problems. Round 1: the waves ended in the jack's peg hole and ran
  over vias, the rim ran into the jack and USB-C, the speaker had no polarity mark, the schematic's
  text overlapped. Round 2: the polarity marks read as "x" and "/" turned with the ring, the parts
  of the top band almost lined up, labels still touched parts, the music track crossed the spokes,
  the holes' pads crowded the rim. Each is fixed above; the mic's value on the schematic still
  crosses its OUT- wire, where KiCad's symbol puts it.
- **Route.** FreeRouting 1.9.0, 20 passes, 1 round: 426 segments and 12 vias round the hand
  copper, and 6 vias that tie F.Cu ground islands to the plane; the DRC finds 0 unconnected. With
  the waves' band a via keep-out, one route left U2's output pad walled in and needed a hand via;
  after the parts moved into columns the router reached it on F.Cu, and the hand via went.

### Simulation

7 decks in [`sim/`](sim/), each with its bounds in `<deck>.expect.json`, run at every corner of
[`sim/corners.json`](sim/corners.json): 0 and 40 °C, every resistor at 1 %, every capacitor at 10 %
and the C0G ones (C10 to C13, C16, C17) at 5 %, the speaker's Thiele-Small parameters at the
spreads driver makers state, the mic's sensitivity, its distance from the cone, the amplifier's
bandwidth and delay, USB's 4.75 to 5.25 V, and 48 Monte Carlo draws.

| Deck | What it proves | Nominal | Worst corner | Bound |
|---|---|---|---|---|
| `anc_loop` | the noise left at the mic, closed loop, at full depth | 50 Hz -7.5 dB, 100 Hz -14.2, 200 Hz -20.4, 300 Hz -17.0, 500 Hz -11.3; peak 2.6 dB | -3.0, -8.6, -16.9, -12.2, -6.9; peak 5.9 dB | -3, -8, -12, -12, -6; peak 6 dB |
| `anc_margin` | the loop opened by a voltage injected in series (Middlebrook) | phase margin 76.9° at 1.5 kHz, 79.6° at 25 Hz; loop gain 19.6 dB at 200 Hz | 50.7°, 55.9°; 15.6 dB | 45°, 45°; 14 dB |
| `anc_music` | music through the loop, against its 1 kHz level | 200 Hz to 10 kHz within +1.6 and -2.9 dB; 100 Hz -6.7 dB | 100 Hz -8.0 dB | +4/-6 dB at nominal; 100 Hz -10 dB |
| `anc_hum` | a 150 Hz hum of 0.2 Pa in time, 250 ms | -18.8 dB; the anti-noise 0.90 of the hum | -13.4 dB; 0.85 to 0.94 | -12 dB; 0.8 to 1.2 |
| `rail_5v` | +5V's impedance at U5 for the frequency plan | 0.059 ohm at 250 kHz; its resonance 0.45 ohm at 44.7 kHz | 0.069 ohm; 0.86 ohm, between 20 and 71 kHz | 0.1 ohm at 250 kHz |
| `pam_model` | the PAM8302A model against its datasheet | gain 22.83 dB, 10k in, outputs at 2.5 V | (not cornered) | 23.5 dB ± 1 dB, `warn` |
| `tlv9061_model` | the fitted op-amp against TI's model and the datasheet | 0.52 dB and 0.03° from TI's to 10 kHz; 125.7 dB, 9.16 MHz | (not cornered) | ±1 dB, ±5°, `warn` |
| `heat_on` | the heat of U2, U3 and U5, ANC on: each op-amp's output held to a 1 kHz square across +2V8 into its parts, the line input at 2 V peak, U5 clipping into the speaker | U2 2.5 mW, U3 5.8 mW, U5 0.56 W (0.83 A in the speaker) | U5 0.67 W | VREF only; the heat goes to `sim/thermal.json` |
| `heat_off` | the heat of U4, ANC off: U4 closed carries what U2's square sends into CT_N | 1.4 uW | | VREF only; the heat goes to `sim/thermal.json` |

Every loop deck also holds VREF and U3's output at their DC values (1.36 to 1.44 V at every
corner): a false operating point fails there (M143). The music's flatness is judged at nominal: the
driver's own spread moves it further than the board can correct (Open items). The frequency plan
([`sim/frequency-plan.json`](sim/frequency-plan.json)) holds the amplifier's 200 to 300 kHz and
the test hum's harmonics against the rail's resonance: no overlap.

### Firmware

None.

### Parts and cost

Not priced: P25 asks for a distributor's live prices and stock, and no parts file is kept yet (Open
items). The library holds the datasheet of every chip and of the driver.

### Verification summary

No package yet (Open items).


## What it must do

Each line is a bound in `sim/`, and its source points here.

- At least 3 dB less noise at 50 Hz, 8 dB at 100 Hz, 12 dB from 200 to 300 Hz and 6 dB at 500 Hz,
  at the mic, with the depth trimmer at full depth (`anc_loop`).
- At least 12 dB less noise from 150 to 300 Hz, here a 150 Hz hum in time (`anc_hum`).
- No frequency louder by more than 6 dB. A sensitivity peak Ms of 2 guarantees a gain margin of
  Ms/(Ms-1) = 2 and a phase margin of 2 asin(1/(2 Ms)) = 29 degrees (`anc_loop`).
- 45 degrees of phase margin at each crossing (`anc_margin`).
- 12 dB less noise at 200 Hz needs a loop gain of 14 dB or more there (`anc_margin`).
- Music from 200 Hz to 10 kHz within -6 and +4 dB of its 1 kHz level, for the CE40-4 its sheet
  describes; music at 100 Hz no more than 10 dB under its 1 kHz level; the CE40-4 alone is 11 dB
  under there (`anc_music`).
- The rail at the amplifier's switching frequency: 0.1 ohm or less (`rail_5v`).
- +2V8 under a step of its load: within the LP5907's 40 mV, and never under the mic's 2.3 V
  (`load_step`).
- USB-C power alone: 5 V from any USB port or charger, no data.
- Indoors: 0 to 40 °C of air round the board. The designer's decision of 2026-12-18: Hush is a
  speaker for a desk or a room, and no requirement named its temperature before; the decks run 0
  and 40 °C (`sim/corners.json`), and `ratings.json` takes 40 °C as the greatest ambient.
- Line in: a source of up to 2 V peak on each channel. The music path takes 0.141 of the two
  channels' mean (R20, R21 into R22, 820 ohm) and U5 plays it 5 times over (150k over 10k and R18):
  2 V peak plays 1.4 V peak across the speaker. The designer's decision of 2026-12-20 (v0.2): U5's
  heat bounds the drive (Decisions), and 2 V of line input with the loop's whole swing together stay
  under about 3 V across the speaker.

## Architecture

```
J1 USB-C ── +5V ─────────────────────────────────────────────┬── U5 PAM8302A ── J3 ── speaker
   (R1, R2: 5.1k CC)  └─ R25/C3 ─ U1 LP5907 ─ +2V8 ─ R3/R4 ─ VREF         ▲ IN+ (R17 127k) ▲ IN- (R18 20k)
                                                                            │              │
MIC1 ─ MIC_P/MIC_N ─ C8/C9 ─ U2 error amp ─ EA_OUT ─ C15 ─ RV1 ─ R14 ─┐     │              │
                              ▲ music ref (R12/C12, R13/C13)          U3 integrator ─ CT_OUT ─ C20
J2 line in ─ R20/R21 ─ R22 ─ MUSIC ─┴──────────────────────────────────────────────────── C21
SW1 ─ ANC_OFF ─ U4 across C17 (off: the integrator held at zero), D1 lit while it cancels
```

### Stackup

| Layer | Copper | Use |
|---|---|---|
| F.Cu | 35 µm | the parts, most signals, a ground pour between them |
| In1.Cu | 35 µm | a whole ground plane |
| In2.Cu | 35 µm | signals, the hand arcs of CT_OUT and VREF |
| B.Cu | 35 µm | a whole ground pour, no track; the art's gold rims open on it |

### The loop

The mic hears the noise and what the speaker plays. U2 is a balanced difference amplifier, gain 5:
the mic's two outputs minus the music reference (R12/C12 into its + leg, R13/C13 the matching leg),
with a lag shelf in each leg (R9/C10, R11/C11 under R8 and R10) that buys phase margin below 50 Hz.
U3 integrates (C17, 2.2 nF, with R16 to hold its DC) behind the depth trimmer RV1 and a lead network
(R14, R15, C16) that gives back the phase the speaker and the air take near 1.5 kHz, where the loop
gain falls through 0 dB. U5 plays the result on IN+, through R17 (127k): 150k/(10k + 127k) = 1.095
times, where v0.1's 20k gave 5; C17 at 2.2 nF where v0.1 had 10 nF gives the integrator the 4.5
times back, so the loop's gain is v0.1's within 0.05 dB. R16 rose with it, from 10 to 22 Mohm, so it
meets C17 at 3.3 Hz, under the loop's band: at 10 Mohm the corner stood at 7 Hz and the worst corner
held 2.8 dB at 50 Hz, under the 3 dB bound. 22 Mohm is made at 5 % only (Yageo RC0402JR), and the
corners take R16 at 5 %.

The plant is the CE40-4 from its Thiele-Small parameters (Re 3.6 ohm, Bl 1.50 Tm, Mms 0.73 g, Cms
0.92 mm/N, Qms 5.00, resonance 194 Hz), and the air between the cone and the mic: a piston 15 mm in
radius, its pressure on the axis at rmic = 4 mm, delayed by 28 µs (rmic/c plus half the path
difference to the piston's edge) plus the class-D amplifier's 2 µs. The loop cancels where its gain
is high, 50 to 500 Hz, and the quiet is largest where the mic listens. The 80 dB hum of `anc_hum`
asks U3 for 30 mV of its 1.43 V swing: the bounded drive leaves the loop 33 dB of headroom.

The music enters twice: at U5's IN-, where it plays, and as U2's reference, so the loop sees the
music it plays as no error and leaves it alone. R22 brings the line mix down before both, so the two
stay matched. With the shelf, the music's bass below the driver's 194 Hz resonance comes up: 100 Hz
is 7.0 dB under 1 kHz, against 11 dB for the driver alone.

The depth trimmer RV1 (50k) sits in series with R14: at its end stop the loop has its full gain, the
way every deck runs it; turned the other way it takes 10.5 dB off the loop's gain at low frequency
and 19 dB near its crossing. SW1 drives U4, an analog switch across C17: closed, the integrator holds
at zero and the speaker plays the music alone. D1 lights while the loop cancels.

### Power

USB-C brings 5 V (R1 and R2 ask any source for its default current). +5V feeds U5 directly, held by
C1 (10 µF) and C2 (1 µF) at its pins. U1, an LP5907, makes +2V8 for the analog side behind an RC
filter (R25, 47 ohm, and C3) that keeps the amplifier's 200 to 300 kHz out: 0.8 mOhm of ripple
impedance at its input at 250 kHz. The mic's maximum supply is 3.0 V; it runs from +2V8 behind R5
and C7. R3 and R4 make VREF, half of +2V8, the op-amps' and the mic's signal ground.

## Datasheets, models and simulation

[`../library/sources.csv`](../library/sources.csv) names every file the library keeps, its
revision as the file prints it, its date and its SHA256:

| Part | File | Revision |
|---|---|---|
| TLV9061 (U2, U3) | `ti/tlv9061.pdf` | SBOS839N, 2026-07 |
| TLV9061 model | `ti/tlv9062.lib` | Rev. D, 2021-06; TI publishes the family's model as the TLV9062, one channel of which is the TLV9061 |
| LP5907-2.8 (U1) | `ti/lp5907.pdf` | SNVS798Q, 2025-07 |
| TS5A3166 (U4) | `ti/ts5a3166.pdf` | SCDS186E, 2018-02 |
| PAM8302AAYCR (U5) | `diodes/PAM8302A.pdf` | DS41333 Rev. 6 - 2, 2021-05 |
| IM73A135V01 (MIC1) | `infineon/IM73A135.pdf` | V 1.20, 2021-07 |
| VLMS1300-GS08 (D1) | `vishay/vlmo1300.pdf` | Rev. 1.6, 2023-03, document 82437 |
| ST-4ETA503 (RV1) | `nidec/st-4.pdf` | no revision printed; the PDF is dated 2024-02 |
| CHS-01TA (SW1) | `nidec/chs.pdf` | no revision printed; the PDF is dated 2026-03 |
| USB4125-GF-A (J1) | `gct/usb4125.pdf` | drawing dated 28th September 2020 |
| SJ1-3523N (J2) | `samesky/sj1-352xn.pdf` | date 09/12/2024 |
| RC0402FR-07, RC0402JR-07 and RC0603FR-07 series (R1 to R25) | `yageo/PYU-RC_GROUP_51_ROHS_L.pdf` | V.14, 2025-11 |
| C0805C473J3GACTU (C10, C11), C0603C153J3GACTU (C12, C13) | `kemet/KEM_C1003_C0G_SMD.pdf` | C1003_C0G, 2/20/2025 |
| 9 Murata capacitors (C1 to C9, C14 to C22) | `murata/<part>-01A.pdf` | each part's reference sheet, 2017-11 and 2026-06 |
| CE40-4 (the driver) | `dayton/CE40-4.pdf` | no revision printed; the PDF is dated 2023-09 |

TI's TLV9062 model is right against its datasheet, but in a closed loop ngspice settled on false
operating points with it (`source stepping failed`, an output at a rail), so the loop decks run
[`sim/models/tlv9061_fit.lib`](sim/models/tlv9061_fit.lib): its open-loop gain, its
gain-bandwidth and a second pole, fitted to TI's, within 0.52 dB and 0.03 degrees of it up to
10 kHz in `tlv9061_model` (M143). That deck runs TI's own model with `optran 1 0 0`: ngspice's gmin
and source stepping end in a singular matrix inside TI's model, and the deck skips them and ramps
the supplies to its operating point. The PAM8302A has no maker's model;
[`sim/models/pam8302a.lib`](sim/models/pam8302a.lib) is its gain, its 10k inputs, its bandwidth
and its delay from the datasheet, held to the Gain row in `pam_model` (M139). TI's LP5907 model is a
PSpice transient model ngspice does not take; [`sim/models/lp5907_fit.lib`](sim/models/lp5907_fit.lib)
is its output, its load transient as a resistance at the datasheet's worst (40 mV for a 249 mA step)
and its quiescent current, held to those rows and the dropout in `lp5907_model`.

| Deck | What it proves | Nominal | Worst corner | Bound |
|---|---|---|---|---|
| `anc_loop` | the noise left at the mic, closed loop, at full depth | 50 Hz -7.5 dB, 100 Hz -14.2, 200 Hz -20.4, 300 Hz -16.9, 500 Hz -11.2; peak 2.6 dB | -3.04, -8.6, -16.8, -12.1, -6.8; peak 5.9 dB | -3, -8, -12, -12, -6; peak 6 dB |
| `anc_margin` | the loop opened by a voltage injected in series (Middlebrook) | phase margin 76.9° at 1.5 kHz, 80.2° at 25 Hz; loop gain 19.5 dB at 200 Hz | 50.4°, 57.2°; 15.4 dB | 45°, 45°; 14 dB |
| `anc_music` | music through the loop, against its 1 kHz level | 200 Hz to 10 kHz within +1.5 and -3.0 dB; 100 Hz -7.0 dB | 100 Hz -8.3 dB | +4/-6 dB at nominal; 100 Hz -10 dB |
| `anc_hum` | a 150 Hz hum of 0.2 Pa in time, 250 ms | -18.8 dB; the anti-noise 0.90 of the hum | -13.3 dB; 0.85 to 0.94 | -12 dB; 0.8 to 1.2 |
| `rail_5v` | +5V's impedance at U5 for the frequency plan | 0.059 ohm at 250 kHz; its resonance 0.47 ohm at 44.7 kHz | 0.069 ohm; 0.92 ohm, between 20 and 71 kHz | 0.1 ohm at 250 kHz |
| `load_step` | +2V8 when U1's load steps from 1 mA to 9.2 mA and back | a 1.3 mV dip, 2.799 V at the least | the same at every capacitor corner | 40 mV; 2.33 V |
| `heat_on` | the heat of U2, U3 and U5, ANC on: each op-amp's output a 1 kHz square across +2V8, the line input a 2 V peak square in antiphase, +5V at 5.5 V | U2 2.5 mW, U3 3.0 mW, U5 0.385 W (0.67 A in the speaker) | U5 0.48 W | VREF only; the heat goes to `sim/thermal.json` |
| `heat_off` | the heat of U4, ANC off: U4 closed carries what U2's square sends into CT_N | 1.4 uW | | VREF only; the heat goes to `sim/thermal.json` |
| `pam_model` | the PAM8302A model against its datasheet | gain 22.83 dB, 10k in, outputs at 2.5 V | (not cornered) | 23.5 dB ± 1 dB, `warn` |
| `tlv9061_model` | the fitted op-amp against TI's model and the datasheet | 0.52 dB and 0.03° from TI's to 10 kHz; 125.7 dB, 9.16 MHz | (not cornered) | ±1 dB, ±5°, `warn` |
| `lp5907_model` | the fitted LP5907 against its datasheet | 2.800 V at 1 mA; a 39.9 mV dip for 1 to 250 mA; 2.76 V at 250 mA from 3.05 V | (not cornered) | ±2 %; 40 mV; 2.7 V, `warn` |

Every loop deck also holds VREF and U3's output at their DC values: a false operating point fails
there (M143). The music's flatness is judged at nominal: the driver's own spread moves it further
than the board can correct (Decisions). The frequency plan
([`sim/frequency-plan.json`](sim/frequency-plan.json)) holds the amplifier's 200 to 300 kHz and the
test hum's harmonics against the rail's resonance: no overlap.

## Verification

Not written yet: P28's package (requirements with their sources, a writeup per deck, the
traceability table) is the first candidate for v0.3.

### Parts' heat

The SIM gate asks every fitted part how its heat is held (Via's thermal rule, the `simulate`
skill), from the facts in [`../library/facts/`](../library/facts/) and the spans and currents
[`ratings.json`](ratings.json) states, each with its source. The parts take these paths:

| Path | Parts | How |
|---|---|---|
| Exempt by nature | SW1 | a switch on KiCad's own switch symbol and footprint; its facts call it a switch, and ratings holds its 30 uA against its 100 mA |
| Held by its contacts | J1, J2 | facts of kind connector under their part numbers, each contact's rating from the maker's document the library keeps, and every stated contact current held |
| Not a fitted part | J3, H1, H2, H3 | copper out of the BOM and the position files, with no body: the speaker's solder pads and the mounting holes |
| Covered by ratings | R1 to R25, RV1, C1 to C22 | each part's ratings line holds (RV1's wiper too: 0.5 mA of its 2.24 mA) |
| Judged by a deck | U2, U3, U5 (`heat_on`), U4 (`heat_off`) | 41.1, 41.3, 74.4 and 40.0 °C at their worst run, under 85 °C; every theta_ja on no board its datasheet names, taken 2 times |
| Bounded by the tool | U1 | 50.7 °C: 5.5 V x 425 uA plus 2.76 V x 9.2 mA of load, x 2 x 193.4 °C/W, from 40 °C |
| Held by its operating ambient | MIC1 (TA 85 °C, table 5), D1 (Tamb 85 °C; 6.2 mA of the 23.5 mA its curve allows at 40 °C) | the maker rates them by the air, and ratings holds every line of them |

D1 is a Vishay VLMS1300-GS08: the parts list named no maker for the red LED, and Vishay prints the
operating ambient and the curve of forward current against it that hold it.

## Pin plan

No microcontroller: nothing to plan.

## Bill of materials

All parts on the front face.

| Ref | Value | Package | Part |
|---|---|---|---|
| U1 | LP5907-2.8 | SOT-23-5 | TI LP5907MFX-2.8 |
| U2, U3 | TLV9061 | SOT-23-5 | TI TLV9061IDBVR |
| U4 | TS5A3166 | SC-70-5 | TI TS5A3166DCKR |
| U5 | PAM8302A | U-DFN3030-8 (Type E) | Diodes PAM8302AAYCR |
| MIC1 | IM73A135V01 | PG-LLGA-5-2 | Infineon IM73A135V01 |
| J1 | USB-C 5V | USB4125 | GCT USB4125-GF-A, power only |
| J2 | LINE IN | SJ1-3523N | Same Sky SJ1-3523N, 3.5 mm stereo jack |
| J3 | SPEAKER | 2 wire pads, 4.2 mm | the CE40-4's wires, soldered; no part |
| SW1 | ANC | CHS-01A | Nidec Components CHS-01TA, 1-bit slide switch |
| RV1 | 50k DEPTH | ST-4EA | Nidec Components ST-4ETA503 trimmer |
| D1 | red | 0603 | Vishay VLMS1300-GS08 LED |
| C1 | 10u | 0805 | X5R 25 V, Murata GRM21BR61E106KA73L |
| C2, C3, C4, C7 | 1u | 0402 | X5R 10 V, Murata GRM155R61A105KE15D |
| C5, C6, C15 | 10u | 0603 | X5R 25 V, Murata GRM188R61E106KA73D |
| C8, C9, C20, C21 | 2.2u | 0402 | X5R 16 V, Murata GRM155R61C225KE11D |
| C10, C11 | 47n | 0805 | C0G 25 V, 5 %, KEMET C0805C473J3GACTU |
| C12, C13 | 15n | 0603 | C0G 25 V, 5 %, KEMET C0603C153J3GACTU |
| C14, C18, C19 | 100n | 0402 | X7R 16 V, Murata GRM155R71C104KA88D |
| C16 | 1.2n | 0402 | C0G 50 V, 5 %, Murata GRM1555C1H122JA01D |
| C17 | 2.2n | 0402 | C0G 50 V, 5 %, Murata GRM1555C1H222JA01D |
| C22 | 470n | 0402 | X5R 10 V, Murata GRM155R61A474KE15D |
| R1, R2 | 5.1k | 0402 | 1 %, Yageo RC0402FR-07 |
| R3, R4, R19, R23 | 100k | 0402 | 1 %, Yageo RC0402FR-07 |
| R5 | 100 | 0402 | 1 %, Yageo RC0402FR-07 |
| R6, R7 | 30k | 0402 | 1 %, Yageo RC0402FR-07 |
| R8, R10 | 2.2M | 0402 | 1 %, Yageo RC0402FR-07 |
| R9, R11 | 150k | 0402 | 1 %, Yageo RC0402FR-07 |
| R12, R13 | 56k | 0402 | 1 %, Yageo RC0402FR-07 |
| R14 | 6.2k | 0402 | 1 %, Yageo RC0402FR-07 |
| R15 | 15k | 0402 | 1 %, Yageo RC0402FR-07 |
| R16 | 22M | 0402 | 5 %, Yageo RC0402JR-07 |
| R17 | 127k | 0402 | 1 %, Yageo RC0402FR-07 |
| R18 | 20k | 0402 | 1 %, Yageo RC0402FR-07 |
| R20, R21 | 10k | 0402 | 1 %, Yageo RC0402FR-07 |
| R22 | 820 | 0402 | 1 %, Yageo RC0402FR-07 |
| R24 | 470 | 0402 | 1 %, Yageo RC0402FR-07 |
| R25 | 47 | 0603 | 1 %, Yageo RC0603FR-07 |
| H1, H2, H3 | M2 | 2.2 mm, plated, 3.5 mm pad | mounting holes on the spokes' axes, for button-head screws (ISO 7380) |

Off the board: the Dayton Audio CE40-4 driver, and 3 M2 button-head screws that fix the ring, with
the driver behind it, to a baffle or a bracket; the holes stand outside the driver's 40 mm frame.

## Working on this board

Run the commands from this folder. From the repository root, name the folder instead.

```sh
workcenter design design.py --route --router auto   # regenerate the KiCad project and route it
workcenter gates . --strict                         # ERC, DRC, simulation, export; GREEN means done
workcenter ratings .                                # each part against its datasheet's ratings
workcenter sim .                                    # the sim/ decks alone; one deck: --deck NAME --keep
workcenter pictures .                               # the renders, turning GIFs and the assembly (P23)
python3 models/make_models.py                       # the 2 bodies in models/
```

`assembly.py` is run by `workcenter pictures`; by hand, `PYTHONPATH=<workcenter>/tools python3
assembly.py`.

## Decisions

- **A drive the board bounds** (v0.2). Clipping into the 4-ohm CE40-4, the PAM8302A's bridge loses
  0.56 to 0.67 W (v0.1's `heat_on`), and no small class-D amplifier whose maker prints the figures
  the thermal rule needs takes that: the PAM8302A prints the greatest RDS(on) and theta_ja, but on
  no board, so its U-DFN's 47.9 °C/W counts 2 times; TI's TPA2005D1 takes no load under 6.4 ohm above
  4.2 V (SLOS369G, page 4); the TPA2012D2 and TPA2013D1, on JEDEC boards, print only typical RDS(on);
  Diodes' PAM8304 prints no thermal figure at all. So v0.2 keeps U5 out of clipping: R17 (127k) and
  R22 (820 ohm) let U3's whole swing and 2 V of line input together put about 3 V across the speaker,
  and C17 with R16 give the loop its gain back. Music plays at most 1.4 V peak across the speaker, 0.25 W
  into 4 ohm, where v0.1 clipped at 5 V; the loop keeps 33 dB of headroom over an 80 dB hum. Chosen
  over an amplifier whose heat no document bounds, over a series resistor that would burn the heat
  itself and change the driver's Re in every deck, and over a quieter source than USB's 5 V.
- **The jack on a flat of the edge** (v0.2). The SJ1-3523N is 14 mm deep, as deep as the ring is
  wide; on a flat 30.31 mm from the centre its body clears the window over the cone, its pins the
  driver's frame, and its mouth meets the edge with the notch the bushing needs. Chosen over a
  shorter jack whose maker prints no contact rating, and over Lumberg's 1503 02 (rated 1 A, but for
  manual soldering only).
- **Level text** (v0.2). Via's legend check allows 2 directions a side; lettering set round the ring
  letter by letter reads in 50. Every text is level, on both sides.
- **Music flatness judged at nominal** (v0.1). The music's response from 200 Hz to 10 kHz holds
  -6/+4 dB for the driver its sheet describes. With the driver's Cms and Qms 20 % low and its Le 30 %
  high together it reaches +8.0 and -7.8 dB, and 48 Monte Carlo draws reach +4.8 and -5.6 dB. That
  spread is the driver's, which the loop cannot correct outside its band; the bound says so in its
  source. Chosen over loosening the bound or narrowing the driver's spreads below what makers state.
- **A fitted op-amp model in the loop decks** (v0.1). TI's model settles on false operating points
  in the closed loop; the fitted one is held to it within 0.52 dB in its own deck (M143).
- **Black mask as a custom colour** (v0.1). KiCad's named "Black" renders the ground pour brown
  through the mask; `#0B0B0CF2` renders black. The fab's job file then names an RGB value, not
  "Black".
- **The back as the idea** (v0.1). The back faces the driver, and from behind it shows what the
  board does: the noise and its inverse meeting as one line. Gold rims frame the windows over the
  cone. The ground pour stays whole under it, so the routing uses 3 copper layers.
- **Analog feedback, no microcontroller** (v0.1). The air between the cone and the mic delays the
  sound 28 µs; a feedback loop that cancels to 500 Hz and crosses at 1.5 kHz has little delay left
  for itself, and an ADC, a DSP and a DAC take tens of microseconds more. Chosen over a DSP's
  adaptive feedforward, which needs a second mic and firmware.
- **A ring on the driver's face** (v0.1). The cone moves air through the windows, the mic sits on
  its axis 4 mm away, and the board is the speaker's front; chosen over a board in an enclosure
  with a mic on a cable, whose distance to the cone would vary from one build to the next.
- **The CE40-4** (v0.1). A 40 mm frame, 4 ohm, 10 W RMS (AES), its Thiele-Small parameters
  published; the PAM8302A drives 4 ohm from 5 V.
- **A differential analog mic** (v0.1). The IM73A135's two outputs reject what the amplifier's
  switching couples into both; its low-frequency cut-off at 20 Hz (Table 3) sits well under the
  loop's band.

## Open items

Candidates for v0.3, from v0.2's work:

- The pictures: `workcenter pictures .` on a machine with KiCad's 3D model library (P23); `docs/` still
  shows v0.1's board, its lettering round the ring and its MSOP amplifier.
- The verification package (P28): requirements with their sources, a writeup per deck, the
  traceability table.
- Louder music: an amplifier whose maker prints its greatest RDS(on) and a theta_ja on a named JEDEC
  board would let U5 clip again; or a driver of 8 ohm, with the decks run on its own parameters.
- U5's exposed pad: Diodes' datasheet draws it and names no connection (page 1); v0.2 solders it to
  copper of its own. Ask Diodes whether it may meet GND, and give it the ground plane's copper.
- The DEPTH label stands by U3, 10 mm from the trimmer: no level text fits between RV1, H1 and the
  edge.
- SW1's footprint is KiCad's CHS-01A, whose pads are 0.76 mm wide where Nidec's 1-bit pad outline
  draws 1 mm (CHS catalog, page 10): check the joint on the first board.
- Distributor prices and stock (P25): `parts.csv` names each part's maker and number, and the
  library holds each one's datasheet; then `workcenter costs` and `workcenter docs` write the
  version's priced list, `CONTENTS.md` and `datasheets/`.
- rmic, the distance from the cone's centre to the mic's port: 4 mm is an estimate from the CE40-4's
  drawing. The corners take it from 3 to 5 mm; measure it on the first board.
- The driver's spread: the music's flatness moves with the CE40-4's own Cms, Qms and Le (Decisions).
  A driver measured for its parameters, or a shelf the trimmer also moves, would hold it.
- The driver in free air: the decks model the cone's front in free air. A box behind it adds its
  air spring to Cms and moves the resonance up: run the decks again with the box's volume.

On the bench and elsewhere:

- The quiet is largest at the mic. The hum's 18.8 dB at 150 Hz is the pressure where the mic
  listens; the quiet zone round it is a fraction of a wavelength (2.3 m at 150 Hz), so an ear close
  to the cone hears most of it. Measure it with a second mic beside the first.
- First power-on with DEPTH turned down; then up while listening for a whistle near 1.5 kHz, the
  loop's crossing. The speaker's polarity matters: + to + (J3's silkscreen); the other way round the
  loop's feedback turns positive and it whistles at once.
- SW1 closed turns the cancelling off, and D1 lights while it cancels: the switch's own ON marks the
  slider's closed side, so ON on the switch is the loop off. Mark the ring's ANC label by it.
- The amplifier's switching near the mic's lines: the differential mic and U2's balanced input
  reject it on paper; listen for it with no music and the loop on.
