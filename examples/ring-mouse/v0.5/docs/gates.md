# Gates report — Signet v0.5

`workcenter gates <tile> --report docs/gates.md` for each of the 8 tiles, on 2026-12-26, with
KiCad 10.0.8 and ngspice 42. Each tile's raw results are in its `build/gates.json`. Every tile is
RED at DRC, on checks added since the tiles were routed, so SIM and EXPORT did not run.

On 2026-11-17, under the checks of that day, every tile was GREEN, and `--strict` failed on 2
warnings, both on the radio tile: the module's silkscreen outline runs past the tile's fingertip
edge, where its antenna end sits.

## signet_radio

<!-- workcenter gates signet_radio -->
| Gate | Status | Summary |
|---|---|---|
| ERC | pass | 0 errors, 0 warnings, firmware pins: 0 names, 0 fail, 1 not judged, signals: 0 fail, 3 not judged, input-protection: 0 fail, 1 not judged, power-sequence: 0 fail, 1 not judged |
| DRC | fail | 0 errors, 2 warnings (0 unconnected, 0 parity), legend (no fab named: held to the least of the 4 fabs Via knows (height pcbway-standard, stroke oshpark-2layer)): 1 fail, 0 not judged, return path (1 fast nets): 0 fail, 0 not judged, antennas (1): 3 fail, 0 not judged, copper defects (no fab named: held to the least of the 4 fabs Via knows): 0 fail, 1 not judged, packages: 0 held to their part's drawing, 1 to the size their footprint names, 0 fail, 10 not judged, polarity: 2 fail, 0 not judged, solderability: 13 fail, 0 not judged, assembly (no assembler stated): 0 marks, 0 fail, 1 not judged, current-paths: 0 fail, 1 not judged |
| SIM | not run | an earlier gate was red |
| EXPORT | not run | an earlier gate was red |

RATINGS not asked for: no ratings.json beside the schematic

RED on 2026-12-26: `workcenter gates` with KiCad 10.0.8, ngspice 42.
<!-- /workcenter gates signet_radio -->

## signet_touch

<!-- workcenter gates signet_touch -->
| Gate | Status | Summary |
|---|---|---|
| ERC | pass | 0 errors, 0 warnings |
| DRC | fail | 0 errors, 0 warnings (0 unconnected, 0 parity), legend (no fab named: held to the least of the 4 fabs Via knows (height pcbway-standard, stroke oshpark-2layer)): 0 fail, 0 not judged, packages: 0 held to their part's drawing, 3 to the size their footprint names, 0 fail, 2 not judged, polarity: 2 fail, 1 not judged, solderability: 8 fail, 0 not judged, assembly (no assembler stated): 0 marks, 0 fail, 1 not judged |
| SIM | not run | an earlier gate was red |
| EXPORT | not run | an earlier gate was red |

RATINGS not asked for: no ratings.json beside the schematic

RED on 2026-12-26: `workcenter gates` with KiCad 10.0.8, ngspice 42.
<!-- /workcenter gates signet_touch -->

## signet_clicks

<!-- workcenter gates signet_clicks -->
| Gate | Status | Summary |
|---|---|---|
| ERC | pass | 0 errors, 0 warnings |
| DRC | fail | 0 errors, 0 warnings (0 unconnected, 0 parity), legend (no fab named: held to the least of the 4 fabs Via knows (height pcbway-standard, stroke oshpark-2layer)): 1 fail, 0 not judged, packages: 0 held to their part's drawing, 0 to the size their footprint names, 0 fail, 4 not judged, polarity: 1 fail, 0 not judged, solderability: 10 fail, 0 not judged, assembly (no assembler stated): 0 marks, 0 fail, 1 not judged |
| SIM | not run | an earlier gate was red |
| EXPORT | not run | an earlier gate was red |

RATINGS not asked for: no ratings.json beside the schematic

RED on 2026-12-26: `workcenter gates` with KiCad 10.0.8, ngspice 42.
<!-- /workcenter gates signet_clicks -->

## signet_charge

<!-- workcenter gates signet_charge -->
| Gate | Status | Summary |
|---|---|---|
| ERC | pass | 0 errors, 0 warnings, input-protection: 0 fail, 1 not judged, battery-safety: 0 cell(s), 0 fail, 1 not judged, power-sequence: 0 fail, 1 not judged |
| DRC | fail | 0 errors, 0 warnings (0 unconnected, 0 parity), legend (no fab named: held to the least of the 4 fabs Via knows (height pcbway-standard, stroke oshpark-2layer)): 1 fail, 0 not judged, packages: 0 held to their part's drawing, 3 to the size their footprint names, 0 fail, 5 not judged, polarity: 1 fail, 0 not judged, solderability: 8 fail, 0 not judged, assembly (no assembler stated): 0 marks, 0 fail, 1 not judged, current-paths: 0 fail, 2 not judged |
| SIM | not run | an earlier gate was red |
| EXPORT | not run | an earlier gate was red |

RATINGS not asked for: no ratings.json beside the schematic

RED on 2026-12-26: `workcenter gates` with KiCad 10.0.8, ngspice 42.
<!-- /workcenter gates signet_charge -->

## signet_cell

<!-- workcenter gates signet_cell -->
| Gate | Status | Summary |
|---|---|---|
| ERC | pass | 0 errors, 0 warnings, input-protection: 0 fail, 1 not judged, battery-safety: 1 cell(s), 0 fail, 3 not judged |
| DRC | fail | 0 errors, 0 warnings (0 unconnected, 0 parity), legend (no fab named: held to the least of the 4 fabs Via knows (height pcbway-standard, stroke oshpark-2layer)): 3 fail, 0 not judged, packages: 0 held to their part's drawing, 0 to the size their footprint names, 0 fail, 2 not judged, polarity: 2 fail, 0 not judged, solderability: 8 fail, 0 not judged, current-paths: 0 fail, 1 not judged |
| SIM | not run | an earlier gate was red |
| EXPORT | not run | an earlier gate was red |

RATINGS not asked for: no ratings.json beside the schematic

RED on 2026-12-26: `workcenter gates` with KiCad 10.0.8, ngspice 42.
<!-- /workcenter gates signet_cell -->

## signet_rail

<!-- workcenter gates signet_rail -->
| Gate | Status | Summary |
|---|---|---|
| ERC | pass | 0 errors, 0 warnings, input-protection: 0 fail, 1 not judged, battery-safety: 0 cell(s), 0 fail, 2 not judged, power-sequence: 0 fail, 1 not judged |
| DRC | fail | 0 errors, 0 warnings (0 unconnected, 0 parity), legend (no fab named: held to the least of the 4 fabs Via knows (height pcbway-standard, stroke oshpark-2layer)): 1 fail, 0 not judged, copper defects (no fab named: held to the least of the 4 fabs Via knows): 0 fail, 1 not judged, packages: 0 held to their part's drawing, 2 to the size their footprint names, 0 fail, 3 not judged, polarity: 2 fail, 0 not judged, solderability: 10 fail, 0 not judged, assembly (no assembler stated): 0 marks, 0 fail, 1 not judged, current-paths: 0 fail, 2 not judged |
| SIM | not run | an earlier gate was red |
| EXPORT | not run | an earlier gate was red |

RATINGS not asked for: no ratings.json beside the schematic

RED on 2026-12-26: `workcenter gates` with KiCad 10.0.8, ngspice 42.
<!-- /workcenter gates signet_rail -->

## signet_gauge

<!-- workcenter gates signet_gauge -->
| Gate | Status | Summary |
|---|---|---|
| ERC | pass | 0 errors, 0 warnings, battery-safety: 0 cell(s), 0 fail, 1 not judged |
| DRC | fail | 0 errors, 0 warnings (0 unconnected, 0 parity), legend (no fab named: held to the least of the 4 fabs Via knows (height pcbway-standard, stroke oshpark-2layer)): 1 fail, 0 not judged, copper defects (no fab named: held to the least of the 4 fabs Via knows): 0 fail, 2 not judged, packages: 0 held to their part's drawing, 3 to the size their footprint names, 0 fail, 2 not judged, polarity: 2 fail, 0 not judged, solderability: 10 fail, 0 not judged, assembly (no assembler stated): 0 marks, 0 fail, 1 not judged, current-paths: 0 fail, 2 not judged |
| SIM | not run | an earlier gate was red |
| EXPORT | not run | an earlier gate was red |

RATINGS not asked for: no ratings.json beside the schematic

RED on 2026-12-26: `workcenter gates` with KiCad 10.0.8, ngspice 42.
<!-- /workcenter gates signet_gauge -->

## Simulation: signet_gauge

<!-- workcenter decks signet_gauge -->
| Deck | What it simulates | Bounds | Corner runs | Result |
|---|---|---|---|---|
| `sim/vbat_sense.cir` | The cell's gauge on the gauge tile: R2 (1M) from the cell to VBAT_SENSE, R3 (1M) to ground, C5 (100n) holding the node for the radio's ADC (PC3, ADC1_IN4) | 3 | none | not run |
<!-- /workcenter decks signet_gauge -->

## signet_motion

<!-- workcenter gates signet_motion -->
| Gate | Status | Summary |
|---|---|---|
| ERC | pass | 0 errors, 0 warnings, buses: 1 addresses, 0 selects, 0 fail, 1 not judged, input-protection: 0 fail, 1 not judged, power-sequence: 0 fail, 1 not judged |
| DRC | fail | 0 errors, 0 warnings (0 unconnected, 0 parity), legend (no fab named: held to the least of the 4 fabs Via knows (height pcbway-standard, stroke oshpark-2layer)): 1 fail, 0 not judged, copper defects (no fab named: held to the least of the 4 fabs Via knows): 0 fail, 1 not judged, packages: 0 held to their part's drawing, 7 to the size their footprint names, 0 fail, 4 not judged, polarity: 2 fail, 0 not judged, 1 marked on the assembly drawing alone (D1: send build/fab/assembly-*.pdf with the order), solderability: 6 fail, 0 not judged, assembly (no assembler stated): 0 marks, 0 fail, 1 not judged, current-paths: 0 fail, 1 not judged |
| SIM | not run | an earlier gate was red |
| EXPORT | not run | an earlier gate was red |

RATINGS not asked for: no ratings.json beside the schematic

RED on 2026-12-26: `workcenter gates` with KiCad 10.0.8, ngspice 42.
<!-- /workcenter gates signet_motion -->
