# Gates report: hush

## hush

<!-- workcenter gates hush -->
| Gate | Status | Summary |
|---|---|---|
| ERC | fail | 0 errors, 0 warnings, floating inputs: 0 fail, 2 not judged, power-sequence: 1 fail, 0 not judged |
| DRC | not run | an earlier gate was red |
| SIM | not run | an earlier gate was red |
| EXPORT | not run | an earlier gate was red |

RATINGS not asked for: no ratings.json beside the schematic

RED on 2026-12-26: `workcenter gates` with KiCad 10.0.8, ngspice 42.
<!-- /workcenter gates hush -->

## Simulation: hush

<!-- workcenter decks hush -->
| Deck | What it simulates | Bounds | Corner runs | Result |
|---|---|---|---|---|
| `sim/anc_hum.cir` | Hush: a 150 Hz hum in time | 4 | none | not run |
| `sim/anc_loop.cir` | Hush: the noise-cancelling loop, closed, at full depth (RV1 at its end) | 8 | none | not run |
| `sim/anc_margin.cir` | Hush: the loop's gain and phase margins at full depth (RV1 at its end) | 5 | none | not run |
| `sim/anc_music.cir` | Hush: music through the loop | 5 | none | not run |
| `sim/pam_model.cir` | The PAM8302A model (sim/models/pam8302a.lib) against its datasheet (Diodes DS41333 Rev | 3 | none | not run |
| `sim/rail_5v.cir` | Hush: the +5V rail's impedance at U5's VDD pin, for the frequency plan (PROCESSES.md P30) | 1 | none | not run |
| `sim/tlv9061_model.cir` | TI's TLV9062 model (library/ti/tlv9062.lib, Rev | 7 | none | not run |
<!-- /workcenter decks hush -->
