# Gates report: hush

## hush

<!-- workcenter gates hush -->
| Gate | Status | Summary |
|---|---|---|
| ERC | pass | 0 errors, 0 warnings |
| DRC | fail | 0 errors, 4 warnings (0 unconnected, 0 parity), legend (no fab named: held to the least of the 4 fabs Via knows (height pcbway-standard, stroke oshpark-2layer)): 124 fail, 0 not judged |
| SIM | not run | an earlier gate was red |
| EXPORT | not run | an earlier gate was red |

RATINGS not held: 6 not judged (workcenter ratings .)

RED on 2026-12-18: `workcenter gates` with KiCad 10.0.8, ngspice 42.
<!-- /workcenter gates hush -->

## Simulation: hush

<!-- workcenter decks hush -->
| Deck | What it simulates | Bounds | Corner runs | Result |
|---|---|---|---|---|
| `sim/anc_hum.cir` | Hush: a 150 Hz hum in time | 4 | none | not run |
| `sim/anc_loop.cir` | Hush: the noise-cancelling loop, closed, at full depth (RV1 at its end) | 8 | none | not run |
| `sim/anc_margin.cir` | Hush: the loop's gain and phase margins at full depth (RV1 at its end) | 5 | none | not run |
| `sim/anc_music.cir` | Hush: music through the loop | 5 | none | not run |
| `sim/heat_off.cir` | Hush: the heat of U4 at its worst, for the SIM gate's thermal row (sim/thermal.json) | 1 | none | not run |
| `sim/heat_on.cir` | Hush: the heat of U2, U3 and U5 at their worst, ANC on, for the SIM gate's thermal rows (sim/thermal.json) | 1 | none | not run |
| `sim/pam_model.cir` | The PAM8302A model (sim/models/pam8302a.lib) against its datasheet (Diodes DS41333 Rev | 3 | none | not run |
| `sim/rail_5v.cir` | Hush: the +5V rail's impedance at U5's VDD pin, for the frequency plan (PROCESSES.md P30) | 1 | none | not run |
| `sim/tlv9061_model.cir` | TI's TLV9062 model (library/ti/tlv9062.lib, Rev | 7 | none | not run |
<!-- /workcenter decks hush -->
