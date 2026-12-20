# Gates report: hush

## hush

<!-- workcenter gates hush -->
| Gate | Status | Summary |
|---|---|---|
| ERC | pass | 0 errors, 0 warnings |
| DRC | pass | 0 errors, 0 warnings (0 unconnected, 0 parity), legend (no fab named: held to the least of the 4 fabs Via knows (height pcbway-standard, stroke oshpark-2layer)): 0 fail, 0 not judged |
| SIM | pass | 11 decks, 1394 corner runs, 0 failures |
| EXPORT | pass | 7/7 outputs, 24 gerber files, 3 files read back |

RATINGS held: build/ratings/report.json says RATINGS HELD

GREEN on 2026-12-20: `workcenter gates` with KiCad 10.0.8, ngspice 42.
<!-- /workcenter gates hush -->

## Simulation: hush

<!-- workcenter decks hush -->
| Deck | What it simulates | Bounds | Corner runs | Result |
|---|---|---|---|---|
| `sim/anc_hum.cir` | Hush: a 150 Hz hum in time | 4 | 227 | pass |
| `sim/anc_loop.cir` | Hush: the noise-cancelling loop, closed, at full depth (RV1 at its end) | 8 | 230 | pass |
| `sim/anc_margin.cir` | Hush: the loop's gain and phase margins at full depth (RV1 at its end) | 5 | 227 | pass |
| `sim/anc_music.cir` | Hush: music through the loop | 5 | 225 | pass |
| `sim/heat_off.cir` | Hush: the heat of U4 at its worst, for the SIM gate's thermal row (sim/thermal.json) | 1 | 108 | pass |
| `sim/heat_on.cir` | Hush: the heat of U2, U3 and U5 at their worst, ANC on, for the SIM gate's thermal rows (sim/thermal.json) | 1 | 164 | pass |
| `sim/load_step.cir` | deck: load-step U1 Hush: +2V8 when its load steps from light to the load ratings.json states (U1.5, 9.2 mA) at 1 ms, and back at 2 ms, each step in 10 us, the datasheet's load-transient edge (TI SNVS798Q, 5.5, page 6) | 3 | 136 | pass |
| `sim/lp5907_model.cir` | Hush: the fitted LP5907 model (models/lp5907_fit.lib) against its datasheet's rows (TI SNVS798Q, July 2025), each a `warn` bound: the output at 1 mA, the load transient of 5.5 (1 mA to 250 mA in 10 us, page 6) and the dropout at 250 mA (page 5) | 4 | none: the fitted model against its datasheet's rows, which hold over the junction range, -40 to 125 C (SNVS798Q, 5.5, note 2) | pass |
| `sim/pam_model.cir` | The PAM8302A model (sim/models/pam8302a.lib) against its datasheet (Diodes DS41333 Rev | 3 | none: the fitted model against its datasheet's rows, which are stated at 25 C | pass |
| `sim/rail_5v.cir` | Hush: the +5V rail's impedance at U5's VDD pin, for the frequency plan (PROCESSES.md P30) | 1 | 77 | pass |
| `sim/tlv9061_model.cir` | TI's TLV9062 model (library/ti/tlv9062.lib, Rev | 7 | none: TI's model against its datasheet's rows, which are stated at 25 C | pass |

- thermal U1: bounded at 50.71 C, under 85 C, the least of 85 C, 0.7 x 150 C and 150 C - 40 C (nasa-eee-inst-002, section M4, table 4, page 10 of 10, the column Linear/Mixed Signal and note 2): 40 C (the greatest ambient ratings.json states) + 2 x 193.4 C/W x 0.02769 W = 50.71 C; its greatest heat IN 5.5 V x 0.000425 A + OUT 2.756 V x 0.0092 A; theta_ja 193.4 C/W: its facts name no JEDEC board it was measured on, so the junction takes it 2 times: SPRA953D gives as much as a 50 % RthetaJA variation between the 1s and 2s2p boards, the 2s2p figure half the 1s one at that shift (section 1.2, figure 1-1, page 3: SOIC 8 Cu, 216 and 108 C/W); a board unlike the test board changes it (SPRA953D, section 1.1, page 2); read once: the facts ti-lp5907.json
- thermal D1: held by its operating ambient: the board's greatest ambient 40 C (the greatest ambient ratings.json states) is at or under 85 C (Operating temperature range, Tamb, Vishay VLMS1300, VLMO1300, VLMY130., VLMG1300, VLMTG1300, VLMB13.. datasheet, document 82437 (vishay/vlmo1300.pdf), Rev. 1.6, 30-Mar-2023, p 2); ratings holds every line of it: 6.2 mA of 23.5 mA (0.782 of it at 40 C by its derating curve (Fig. 1 - Forward Current vs. Ambient Temperature, the super red curve, p 5)); read once: the facts vishay-vlms1300.json
- thermal MIC1: held by its operating ambient: the board's greatest ambient 40 C (the greatest ambient ratings.json states) is at or under 85 C (Operating temperature, TA, Infineon IM73A135V01 datasheet (infineon/IM73A135.pdf), V 1.20, 2021-07-07, p 8); ratings holds every line of it: 2 lines; read once: the facts infineon-im73a135.json
- thermal: 5 parts of the board carry a thermal figure in their facts: U1, U2, U3, U4, U5; sim/thermal.json names 4 of them; 4 parts asked and not bounded: U2, U3, U4, U5, 4 of them judged; 1 bounded by their facts: U1; 2 held by their operating ambient: D1, MIC1; 1 exempt by nature (fewer than 2 nets, or a switch or a jumper), 48 passives covered by ratings; 4 copper and no fitted part, not asked: H1, H2, H3, J3; 2 connectors held by their contacts: J1, J2
- thermal U2: junction 28.119 C as written (27 C), 41.119 C at its worst of 165 runs (40 C); limit 85 C; theta_ja 221.7 C/W: its facts name no JEDEC board it was measured on, so the junction takes it 2 times: SPRA953D gives as much as a 50 % RthetaJA variation between the 1s and 2s2p boards, the 2s2p figure half the 1s one at that shift (section 1.2, figure 1-1, page 3: SOIC 8 Cu, 216 and 108 C/W); a board unlike the test board changes it (SPRA953D, section 1.1, page 2); read once: the facts ti-tlv9061.json
- thermal U3: junction 28.338 C as written (27 C), 41.338 C at its worst of 165 runs (40 C); limit 85 C; theta_ja 221.7 C/W: its facts name no JEDEC board it was measured on, so the junction takes it 2 times: SPRA953D gives as much as a 50 % RthetaJA variation between the 1s and 2s2p boards, the 2s2p figure half the 1s one at that shift (section 1.2, figure 1-1, page 3: SOIC 8 Cu, 216 and 108 C/W); a board unlike the test board changes it (SPRA953D, section 1.1, page 2); read once: the facts ti-tlv9061.json
- thermal U4: junction 27.001 C as written (27 C), 40.001 C at its worst of 109 runs (40 C); limit 85 C; theta_ja 252 C/W: its facts name no JEDEC board it was measured on, so the junction takes it 2 times: SPRA953D gives as much as a 50 % RthetaJA variation between the 1s and 2s2p boards, the 2s2p figure half the 1s one at that shift (section 1.2, figure 1-1, page 3: SOIC 8 Cu, 216 and 108 C/W); a board unlike the test board changes it (SPRA953D, section 1.1, page 2); read once: the facts ti-ts5a3166.json
- thermal U5: junction 63.858 C as written (27 C), 74.38 C at its worst of 165 runs (Monte Carlo run 20); limit 85 C; theta_ja 47.9 C/W: its facts name no JEDEC board it was measured on, so the junction takes it 2 times: SPRA953D gives as much as a 50 % RthetaJA variation between the 1s and 2s2p boards, the 2s2p figure half the 1s one at that shift (section 1.2, figure 1-1, page 3: SOIC 8 Cu, 216 and 108 C/W); a board unlike the test board changes it (SPRA953D, section 1.1, page 2); read once: the facts diodes-pam8302aay.json
<!-- /workcenter decks hush -->
