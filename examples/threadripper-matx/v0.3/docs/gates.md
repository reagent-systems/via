# Gates report — Basalt v0.3

`workcenter gates . --report docs/gates.md`, run on 2026-12-26 with KiCad 10.0.8
and ngspice 42; FreeRouting did not run: the design draws every net, the ports' own with its grid router. The raw results are in
`build/gates.json` and `build/erc.json` after a run. The board is RED at ERC, on checks added since
it was routed, so DRC and EXPORT did not run. On 2026-11-12, under the checks of that day, it was
GREEN with no warning. SIM has nothing to run; v0.3 has no deck (its README, "Simulation").

## basalt

<!-- workcenter gates basalt -->
| Gate | Status | Summary |
|---|---|---|
| ERC | fail | 0 errors, 0 warnings, firmware pins: 0 names, 0 fail, 1 not judged, floating inputs: 0 fail, 14 not judged, power-up (16 pins, 1 failed, 0 warned of or not judged), signals: 1 fail, 0 not judged, logic-levels: 2 held, 0 fail, 6 not judged, input-protection: 0 fail, 5 not judged, power-sequence: 0 fail, 8 not judged |
| DRC | not run | an earlier gate was red |
| SIM | not run | an earlier gate was red |
| EXPORT | not run | an earlier gate was red |

RATINGS not asked for: no ratings.json beside the schematic

RED on 2026-12-26: `workcenter gates` with KiCad 10.0.8, ngspice 42.
<!-- /workcenter gates basalt -->

## Simulation

<!-- workcenter decks basalt -->
<!-- /workcenter decks basalt -->
