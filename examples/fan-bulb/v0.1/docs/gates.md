# Gates report — Lark v0.1

`workcenter gates <board> --report docs/gates.md` for each of the 4 boards, on 2026-12-26, with
KiCad 10.0.8 and ngspice 42. Each board's raw results are in its `build/gates.json`. Every board is
RED at DRC, on checks added since the boards were routed, so SIM and EXPORT did not run.

On 2026-11-17, under the checks of that day, every board was GREEN, and `--strict` failed on 12
warnings:

- DRC, 3: the silkscreen past the board's edge. On the brain, the C6 module's outline (2) round its
  antenna, which stands past the mast's edge by design; on the driver, L2's outline at the neck's
  edge.
- SIM, 9: 7 decks whose parts are resistors and capacitors with no temperature term (`dim_filter`,
  `rail_vbus` and `vbus_sense` on the driver; `en_delay`, `ntc_divider` and `rail_3v3` on the brain;
  `mic_supply` on the ear), so no measure moves between 0 and 85 C; the ear's frequency plan, which
  names no resonance, since its supply is an RC filter with none; and ngspice's "source stepping
  failed" in `hv9961_model`, whose operating point then meets every datasheet row it is held to.

## driver

<!-- workcenter gates lark_driver -->
| Gate | Status | Summary |
|---|---|---|
| ERC | pass | 0 errors, 0 warnings, floating inputs: 0 fail, 2 not judged, input-protection: 0 fail, 1 not judged, power-sequence: 0 fail, 1 not judged |
| DRC | fail | 0 errors, 1 warnings (0 unconnected, 0 parity), legend (fab lark_driver): 0 fail, 0 not judged, holes (fab lark_driver): 1 measured, 0 fail, 1 not judged, return path (5 fast nets): 0 fail, 0 not judged, copper defects (fab lark_driver): 7 fail, 13 not judged, packages: 0 held to their part's drawing, 29 to the size their footprint names, 0 fail, 25 not judged, polarity: 0 fail, 0 not judged, 3 marked on the assembly drawing alone (C2, C3, C4: send build/fab/assembly-*.pdf with the order), solderability: 4 fail, 0 not judged, assembly (no assembler stated): 0 marks, 0 fail, 1 not judged, current-paths: 0 fail, 2 not judged |
| SIM | not run | an earlier gate was red |
| EXPORT | not run | an earlier gate was red |

RATINGS not asked for: no ratings.json beside the schematic

RED on 2026-12-26: `workcenter gates` with KiCad 10.0.8, ngspice 42.
<!-- /workcenter gates lark_driver -->

## light

<!-- workcenter gates lark_light -->
| Gate | Status | Summary |
|---|---|---|
| ERC | pass | 0 errors, 0 warnings |
| DRC | fail | 0 errors, 0 warnings (0 unconnected, 0 parity), legend (fab lark_light): 0 fail, 0 not judged, holes (fab lark_light): 3 measured, 0 fail, 0 not judged, copper defects (fab lark_light): 16 fail, 32 not judged, packages: 0 held to their part's drawing, 1 to the size their footprint names, 0 fail, 22 not judged, assembly (no assembler stated): 0 marks, 0 fail, 1 not judged, current-paths: 0 fail, 1 not judged |
| SIM | not run | an earlier gate was red |
| EXPORT | not run | an earlier gate was red |

RATINGS not asked for: no ratings.json beside the schematic

RED on 2026-12-26: `workcenter gates` with KiCad 10.0.8, ngspice 42.
<!-- /workcenter gates lark_light -->

## brain

<!-- workcenter gates lark_brain -->
| Gate | Status | Summary |
|---|---|---|
| ERC | pass | 0 errors, 0 warnings, firmware pins: 0 names, 0 fail, 2 not judged, logic-levels: 1 held, 0 fail, 2 not judged, input-protection: 0 fail, 1 not judged, power-sequence: 0 fail, 3 not judged |
| DRC | fail | 0 errors, 2 warnings (0 unconnected, 0 parity), legend (fab lark_brain): 0 fail, 0 not judged, return path (7 fast nets): 0 fail, 0 not judged, crystal layout (Y1): 9 fail, 1 not judged, antennas (1): 0 fail, 0 not judged, copper defects (fab lark_brain): 0 fail, 2 not judged, packages: 0 held to their part's drawing, 25 to the size their footprint names, 0 fail, 8 not judged, assembly (no assembler stated): 0 marks, 0 fail, 1 not judged, decoupling: 2 fail, 0 not judged, debug-access: 0 fail, 1 not judged, 1 with a way in, current-paths: 0 fail, 2 not judged |
| SIM | not run | an earlier gate was red |
| EXPORT | not run | an earlier gate was red |

RATINGS not asked for: no ratings.json beside the schematic

RED on 2026-12-26: `workcenter gates` with KiCad 10.0.8, ngspice 42.
<!-- /workcenter gates lark_brain -->

## ear

<!-- workcenter gates lark_ear -->
| Gate | Status | Summary |
|---|---|---|
| ERC | pass | 0 errors, 0 warnings, input-protection: 0 fail, 1 not judged |
| DRC | fail | 0 errors, 0 warnings (0 unconnected, 0 parity), legend (fab lark_ear): 0 fail, 2 not judged, holes (fab lark_ear): 3 measured, 0 fail, 0 not judged, return path (2 fast nets): 3 fail, 0 not judged, packages: 0 held to their part's drawing, 6 to the size their footprint names, 0 fail, 4 not judged, assembly (no assembler stated): 0 marks, 0 fail, 1 not judged, current-paths: 0 fail, 1 not judged |
| SIM | not run | an earlier gate was red |
| EXPORT | not run | an earlier gate was red |

RATINGS not asked for: no ratings.json beside the schematic

RED on 2026-12-26: `workcenter gates` with KiCad 10.0.8, ngspice 42.
<!-- /workcenter gates lark_ear -->

## Simulation

Every bound is in its board's `sim/<deck>.expect.json`, with the source of its number beside it, and each deck runs at its board's corners (`sim/corners.json`). The README's Simulation table says what each deck holds.

### driver

<!-- workcenter decks lark_driver -->
| Deck | What it simulates | Bounds | Corner runs | Result |
|---|---|---|---|---|
| `sim/bus_valley.cir` | Lark: the bus through each 120 Hz valley at full power, 120 V rms | 5 | none | not run |
| `sim/dim_filter.cir` | Lark: DIM_W through R5, R6 and C7 to the warm controller's LD pin (DIM_C, R7, R8, C8 are the same) | 4 | none | not run |
| `sim/hv9961_model.cir` | Lark: the HV9961 model (models/hv9961.lib) against its datasheet's rows (DS20005588B, p.3-4) | 6 | none | not run |
| `sim/led_channel.cir` | Lark: one LED channel at full current, the warm string (U1, Q1, D1, L2, R1, C14) | 5 | none | not run |
| `sim/mb10s_model.cir` | Lark: the MB10S model (models/mb10s.lib) against onsemi's MB10S rev | 1 | none | not run |
| `sim/rail_vbus.cir` | Lark: VBUS's impedance where the LED channels draw their switching current (PROCESSES.md P30) | 1 | none | not run |
| `sim/vbus_sense.cir` | Lark: VBUS to the brain's ADC through R13, R14 (1 Meg each, 1206: 200 V each) and R15 (24.9k), filtered by C16 (10 n) | 4 | none | not run |
<!-- /workcenter decks lark_driver -->

### light

<!-- workcenter decks lark_light -->
| Deck | What it simulates | Bounds | Corner runs | Result |
|---|---|---|---|---|
| `sim/led_model.cir` | Lark: the LED model against its datasheet | 3 | none | not run |
| `sim/led_string.cir` | Lark: a string of 8 LEDs at full current, the voltage the driver's buck must stay over | 2 | none | not run |
<!-- /workcenter decks lark_light -->

### brain

<!-- workcenter decks lark_brain -->
| Deck | What it simulates | Bounds | Corner runs | Result |
|---|---|---|---|---|
| `sim/en_delay.cir` | Lark: the 2 chips' enables at power-up | 3 | none | not run |
| `sim/ntc_divider.cir` | Lark: the LED disc's temperature at the C6's ADC. RT1 on the disc, a 100k NTC (Murata NCP15WF104F03RC: B25/50 4250 K, +-1 %; R25 +-1 %), from NTC to GND; R8 (10k, 0.1 %) up to +3V3; C16 (100 n) at the pin | 4 | none | not run |
| `sim/rail_3v3.cir` | Lark: +3V3's impedance where the brain draws it (PROCESSES.md P30) | 1 | none | not run |
<!-- /workcenter decks lark_brain -->

### ear

<!-- workcenter decks lark_ear -->
| Deck | What it simulates | Bounds | Corner runs | Result |
|---|---|---|---|---|
| `sim/mic_supply.cir` | Lark: the microphones' supply | 2 | none | not run |
<!-- /workcenter decks lark_ear -->

## Holes: lark_driver

<!-- workcenter holes lark_driver -->
| Hole | Drill, mm | What goes through it | Copper to the wall by layer, mm (least) | Result |
|---|---|---|---|---|
| @99.8,99.25 | 8 x 3.5, cutout | not said in mounting.json | F.Cu: 0.350 (0.200); In1.Cu: 0.298 (0.200); In2.Cu: 0.720 (0.200); B.Cu: 0.350 (0.200) | not judged |
<!-- /workcenter holes lark_driver -->

## Holes: lark_light

<!-- workcenter holes lark_light -->
| Hole | Drill, mm | What goes through it | Copper to the wall by layer, mm (least) | Result |
|---|---|---|---|---|
| @92.9,100 | 6.1 x 1.9, cutout | no fastener said | F.Cu: 0.300 (0.200); B.Cu: none near (0.200) | held |
| @100,100 | 1.3 x 14.3, cutout | no fastener said | F.Cu: 0.300 (0.200); B.Cu: none near (0.200) | held |
| @107.2,100 | 7.1 x 1.9, cutout | no fastener said | F.Cu: 0.300 (0.200); B.Cu: none near (0.200) | held |
<!-- /workcenter holes lark_light -->

## Holes: lark_ear

<!-- workcenter holes lark_ear -->
| Hole | Drill, mm | What goes through it | Copper to the wall by layer, mm (least) | Result |
|---|---|---|---|---|
| @100,100 | 1.3 x 6.3, cutout | no fastener said | F.Cu: 0.298 (0.200); B.Cu: 0.300 (0.200) | held |
| MK1 | 0.5, bare | no fastener said | F.Cu: 0.251 (0.200); B.Cu: 0.263 (0.200) | held |
| MK2 | 0.5, bare | no fastener said | F.Cu: 0.251 (0.200); B.Cu: 0.263 (0.200) | held |
<!-- /workcenter holes lark_ear -->
