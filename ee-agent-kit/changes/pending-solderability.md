# Pending: what the shared documents need for the check "solderability"

Written for the integrator; delete this file when its texts are in place. The code, the rule file, the
fixtures and the changelog line are in the same branch.

## The hook

`gate_drc` in `tools/workcenter`, under the comment `check id "solderability"`: 1 import, 1 call after the
legend's, `solder["red"]` in `red`, `solder["said"]` in the summary (empty on a board with nothing to say, so
no test's summary line moves), `details["solderability"]`, and its lines in `failures` and `warnings`.
`judgment_keys` in `tools/quickloop.py` holds `solder.json` in the DRC stage's files, so `workcenter check`
runs DRC again when it changes. `README.md` has the module's row.
`workcenter next` names the DRC gate as it does for any DRC failure. The module's own command, without
KiCad: `python3 tools/solderability.py <board.kicad_pcb> [--fab <name>] [--strict]`.

## Skill text: board-design (replaces 2 pieces that teach the fault)

The skill's step 2 says `d.zone("GND", layers=("F.Cu", "B.Cu"), connect="solid")` and "Prefer solid
connections on a dense board", and `d.zone("GND", layers=("In1.Cu",), connect="solid")` for a plane. Every
example copied it, and every through-hole ground pin and nearly every 0402 and 0603 on GND is solid for it.
New text:

> - `d.zone("GND", layers=("F.Cu", "B.Cu"))` for a ground pour on both faces, and
>   `d.zone("GND", layers=("In1.Cu",))` for a plane: thermal relief, the default. The DRC gate fails a
>   through-hole pin joined solid to a plane (its plated hole cannot be soldered) and a chip part with 1 pad
>   solid on a pour and the other on a track (it stands up in reflow).
> - A pad between 2 tracks may get 1 spoke, and KiCad then says `starved_thermal`: narrow the relief
>   (`thermal_gap=0.15, thermal_bridge=0.25`), or put `zone_connect=0` on the part and join the pad with
>   a track of its own and a via.
> - An exposed pad and an IC's pins may be solid: `zone_connect=2` on that part alone.
> - A pin that carries more than 4 spokes do stays solid: state its current in `ratings.json`
>   (`"J2.2": {"amps": 12, "source": ...}`) and the gate works out that the spokes are too narrow.

## Skill text: board-gates (what a failure means and what to do)

> The DRC gate's `solderability` lines:
> - `relief`: a plated pin solid on a zone. `connect="thermal"` on the zone, or `zone_connect=1` on the part.
> - `tombstone`: 1 pad of a chip part solid, the other not. The same.
> - `web`: under the fab's least mask between 2 nets. A smaller `solder_mask_margin`, the maker's land
>   pattern, or another fab.
> - `paste`: no opening of the stencil over a pad, or 1 opening over all of an exposed pad. The maker's
>   stencil drawing; TI's note says 50 % to 70 %.
> - `via`: an open hole in a soldered pad. Move the via off the pad, or order the board's vias filled and
>   capped and say so in `solder.json`. In an exposed pad a hole up to 0.3 mm may stay open.

## Skill text: fabrication

> A DRC line that ends `N vias in pads to order filled and capped` is a line of the order: the Gerbers do
> not say it. Name the vias to the fab (their drill, or a picture), as `solder.json`'s `source` says.

## CONFIGURATION.md rows

| File | Key | What it says |
|---|---|---|
| `solder.json` | `filled_vias.source` | The board is ordered with its vias filled and capped; the text names the order's line. Any other key is refused. A fab whose rule in `rules/solderability.json` offers no fill, or not that hole, fails the via all the same. |
| `ratings.json` | `parts.<REF.PIN>.amps` | Already there; the DRC gate also reads it to allow a solid pin whose current 4 spokes do not carry (ECSS-Q-ST-70-12C Rev.1's current model, `rules/board/ecss-q-st-70-12c-rev1.json`). |

`--fab` and `--strict` of `tools/solderability.py` are those of `workcenter drc`.

## WORKCENTER.md, the DRC gate's paragraph

> DRC also holds each pad to whether it can be soldered: thermal relief on plated pins, equal copper on a
> chip's 2 pads, the fab's solder mask web, the stencil's openings, and no open via in a soldered pad
> (`rules/solderability.json` names each limit's document). Nothing is declared but `solder.json`, where the
> board's vias are ordered filled.

## MISTAKES.md entry

> ### M??? The skill told every design to join its pins solid to the planes
> What happened: `board-design` step 2 preferred `connect="solid"` because KiCad's `starved_thermal` failed
> relief on dense boards. Every example followed it: 14 projects of the newest versions under
> `examples/` hold solid ground pins or chips with 1 pad on a pour, each GREEN. KiCad has no check for a pad that is too well joined, and nobody
> asked whether the board could be soldered.
> Cost: 1 example read by a stranger for basic faults, and every example to be poured and gated again.
> Root cause: a rule KiCad does check was satisfied by breaking one it does not. The DRC gate now reads the
> filled copper round each pad (`tools/solderability.py`).
> Process: P1

(14 is the count of the sweep below; run it again after the examples are fixed.)

## PROCESSES.md, a step for P1

> A pad on a zone gets thermal relief unless its current in `ratings.json` needs solid copper; a
> `starved_thermal` is answered by a narrower relief or a track, never by `connect="solid"`.

## STATUS.md counts

`tests/test_solderability.py`: 71 tests, 6 of them with kicad-cli. 6 new fixture boards, 5 regenerated
(`pass-layout`, `fail-layout-esd`, `-emi`, `-tee`) or refilled (`pass-block-ldo`, `pass-block-ldo-2x`) with
thermal relief. Index: 4 documents and 7 page values added.

`tests/test_references.py` counts every rule file's documents: this branch moves it from 91 in 45 files to
101 in 46 (10 in `rules/solderability.json`). Add this branch's 10 and 1 to the count of the merged tree.

## The sweep of examples (read-only; each line a true fault by the rule's document)

- `examples/anc-speaker/v0.1`: 4 relief (J1.SH); 16 tombstone (C7, C1, C5, R22, C22, R2, C19, C2, C14 and others).
- `examples/fan-bulb/v0.1/driver`: 3 relief (C4.2, C3.2, C2.2); 1 via (L1.2).
- `examples/fire-alarm-communicator/v0.1`: 11 relief (J1.2, J6.A1, J6.A12, J6.B1, J6.B12, J8.2, J3.4); 42 tombstone (C2, C24, D7, D10, C31, C21, C16, R4, R30 and others); 2 via (C23.2, U7.2).
- `examples/ring-mouse/v0.5/cell`: 8 relief (J2.1, J2.4, J2.6, J2.7, J1.1, J1.4, J1.8).
- `examples/ring-mouse/v0.5/charge`: 11 relief (J2.1, J2.4, J2.8, J1.1, J1.2, J1.3, J1.4).
- `examples/ring-mouse/v0.5/clicks`: 14 relief (J1.1, J1.2, J1.4, J1.6, J2.1, J2.2, J2.3, J2.4).
- `examples/ring-mouse/v0.5/gauge`: 10 relief (J2.1, J2.3, J2.6, J2.7, J1.1, J1.4, J1.6, J1.7).
- `examples/ring-mouse/v0.5/motion`: 6 relief (J1.1, J1.3, J1.6, J1.7, J2.8).
- `examples/ring-mouse/v0.5/radio`: 4 relief (J2.1, J2.2, J2.4, J1.8); 9 via (R1.2, C3.2, U1.84, C4.2, C2.2, C5.2, C6.2, C7.2, C8.2).
  The 9 vias are ordered filled, says the version's README: what lacks is `solder.json` with that line.
- `examples/ring-mouse/v0.5/rail`: 10 relief (J2.1, J2.4, J2.6, J2.7, J1.1, J1.4, J1.6, J1.7).
- `examples/ring-mouse/v0.5/touch`: 9 relief (J2.1, J2.2, J2.4, J2.6, J1.1, J1.2, J1.4).
- `examples/snapdragon-dev-board/v0.2`: 9 relief (J1.SH, J2.1, J2.19, J2.30, J3.1, J3.19, J3.28, J3.30); 40 tombstone (C22, C18, C33, R35, C37, R33, C17, C19, D2 and others).
- `examples/threadripper-matx/v0.3`: 357 relief (J6.A2, J6.A3, J6.A4, J6.A9, J15.4, J15.7, J15.13, J15.16, J11.1 and others); 47 tombstone (C144, C300, C126, C151, C302, C143, C305, R305, C140 and others); 15 paste (Q4.13, Q8.13, Q5.13, Q10.13, Q14.13, Q11.13, Q9.13, Q2.13, Q1.13 and others); 3967 via (C144.1, Q4.7, L13.2, R350.1, C151.1, C143.1, Q8.7, Q5.7, Q10.7 and others).
- `examples/universal-controller/v0.3`: 49 relief (J2.A1, J2.A12, J2.B1, J2.B12, DS1.1, SW11.2, SW10.2, SW1.MP, SR.A3 and others).

Held: `examples/fan-bulb/v0.1/brain`, `ear` and `light`. Of the fixtures only `inspect-four-layer` fails (3:
J1.3, R2, C1 solid on 2 zones); no test gates it, and its inspection numbers are of that copper, so it stays.
Before: `pass-layout`, `fail-layout-*` and `pass-block-ldo*` failed too, and are poured with relief here.

## What can still fool it (candidates for the roadmap)

- `ratings.json` with a current that is not the pin's: the gate takes the number, and the ratings gate asks
  only for its source.
- `solder.json` with a source nobody ordered: it is text, and the fab's rule alone is held against it.
- A pad marked a test point, a fiducial or a press-fit pin that is none.
- Heat sunk by wide tracks or a solid via beside the pad: only filled zones and drawn copper shapes count.
- 2 pads of unlike size, or tracks of unlike width: no free document read gives a number for either.
