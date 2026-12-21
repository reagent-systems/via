# Gates report — Signet v0.6

`workcenter gates <tile> --strict --report docs/gates.md` for each of the 8 tiles, from this
version's folder, on 2026-12-21, with KiCad 10.0.8, ngspice 42 and FreeRouting 1.9.0 (Tracewright where
FreeRouting left a connection open). Each tile's raw results are in its `build/gates.json`. Every tile
is GREEN with `--strict`: the SIM gate asks every fitted part for its heat, and each is held (the
version's README, "What changed in v0.6"); `workcenter ratings` holds every tile that has a
`ratings.json` with 0 not judged. The cell and clicks tiles have none: the cell carries only copper,
and the clicks tile's 2 C&K KMR2 switches have no datasheet in the library to rate them from; the
gate takes them as exempt by nature (KiCad's own switch).

## signet_radio

<!-- workcenter gates signet_radio -->
| Gate | Status | Summary |
|---|---|---|
| ERC | pass | 0 errors, 0 warnings |
| DRC | pass | 0 errors, 0 warnings (0 unconnected, 0 parity), legend (no fab named: held to the least of the 4 fabs Via knows (height pcbway-standard, stroke oshpark-2layer)): 0 fail, 0 not judged |
| SIM | pass | 1 decks, 1 corner runs, 0 failures |
| EXPORT | pass | 7/7 outputs, 24 gerber files, 3 files read back |

RATINGS held: build/ratings/report.json says RATINGS HELD

GREEN on 2026-12-21: `workcenter gates` with KiCad 10.0.8, ngspice 42.
<!-- /workcenter gates signet_radio -->

## signet_touch

<!-- workcenter gates signet_touch -->
| Gate | Status | Summary |
|---|---|---|
| ERC | pass | 0 errors, 0 warnings |
| DRC | pass | 0 errors, 0 warnings (0 unconnected, 0 parity), legend (no fab named: held to the least of the 4 fabs Via knows (height pcbway-standard, stroke oshpark-2layer)): 0 fail, 0 not judged |
| SIM | skip | no sim/*.cir in project |
| EXPORT | pass | 7/7 outputs, 24 gerber files, 3 files read back |

RATINGS held: build/ratings/report.json says RATINGS HELD

GREEN (nothing to run for: sim) on 2026-12-21: `workcenter gates` with KiCad 10.0.8, ngspice 42.
<!-- /workcenter gates signet_touch -->

## signet_clicks

<!-- workcenter gates signet_clicks -->
| Gate | Status | Summary |
|---|---|---|
| ERC | pass | 0 errors, 0 warnings |
| DRC | pass | 0 errors, 0 warnings (0 unconnected, 0 parity), legend (no fab named: held to the least of the 4 fabs Via knows (height pcbway-standard, stroke oshpark-2layer)): 0 fail, 0 not judged |
| SIM | skip | no sim/*.cir in project |
| EXPORT | pass | 7/7 outputs, 24 gerber files, 3 files read back |

RATINGS not asked for: no ratings.json beside the schematic

GREEN (nothing to run for: sim) on 2026-12-21: `workcenter gates` with KiCad 10.0.8, ngspice 42.
<!-- /workcenter gates signet_clicks -->

## signet_charge

<!-- workcenter gates signet_charge -->
| Gate | Status | Summary |
|---|---|---|
| ERC | pass | 0 errors, 0 warnings |
| DRC | pass | 0 errors, 0 warnings (0 unconnected, 0 parity), legend (no fab named: held to the least of the 4 fabs Via knows (height pcbway-standard, stroke oshpark-2layer)): 0 fail, 0 not judged |
| SIM | pass | 1 decks, 1 corner runs, 0 failures |
| EXPORT | pass | 7/7 outputs, 24 gerber files, 3 files read back |

RATINGS held: build/ratings/report.json says RATINGS HELD

GREEN on 2026-12-21: `workcenter gates` with KiCad 10.0.8, ngspice 42.
<!-- /workcenter gates signet_charge -->

## signet_cell

<!-- workcenter gates signet_cell -->
| Gate | Status | Summary |
|---|---|---|
| ERC | pass | 0 errors, 0 warnings |
| DRC | pass | 0 errors, 0 warnings (0 unconnected, 0 parity), legend (no fab named: held to the least of the 4 fabs Via knows (height pcbway-standard, stroke oshpark-2layer)): 0 fail, 0 not judged |
| SIM | skip | no sim/*.cir in project |
| EXPORT | pass | 6/6 outputs, 24 gerber files, 2 files read back |

RATINGS not asked for: no ratings.json beside the schematic

GREEN (nothing to run for: sim) on 2026-12-21: `workcenter gates` with KiCad 10.0.8, ngspice 42.
<!-- /workcenter gates signet_cell -->

## signet_rail

<!-- workcenter gates signet_rail -->
| Gate | Status | Summary |
|---|---|---|
| ERC | pass | 0 errors, 0 warnings |
| DRC | pass | 0 errors, 0 warnings (0 unconnected, 0 parity), legend (no fab named: held to the least of the 4 fabs Via knows (height pcbway-standard, stroke oshpark-2layer)): 0 fail, 0 not judged |
| SIM | pass | 2 decks, 20 corner runs, 0 failures |
| EXPORT | pass | 7/7 outputs, 24 gerber files, 3 files read back |

RATINGS held: build/ratings/report.json says RATINGS HELD

GREEN on 2026-12-21: `workcenter gates` with KiCad 10.0.8, ngspice 42.
<!-- /workcenter gates signet_rail -->

## signet_gauge

<!-- workcenter gates signet_gauge -->
| Gate | Status | Summary |
|---|---|---|
| ERC | pass | 0 errors, 0 warnings |
| DRC | pass | 0 errors, 0 warnings (0 unconnected, 0 parity), legend (no fab named: held to the least of the 4 fabs Via knows (height pcbway-standard, stroke oshpark-2layer)): 0 fail, 0 not judged |
| SIM | pass | 1 decks, 52 corner runs, 0 failures |
| EXPORT | pass | 7/7 outputs, 24 gerber files, 3 files read back |

RATINGS held: build/ratings/report.json says RATINGS HELD

GREEN on 2026-12-21: `workcenter gates` with KiCad 10.0.8, ngspice 42.
<!-- /workcenter gates signet_gauge -->

## Simulation: signet_gauge

<!-- workcenter decks signet_gauge -->
| Deck | What it simulates | Bounds | Corner runs | Result |
|---|---|---|---|---|
| `sim/vbat_sense.cir` | The cell's gauge on the gauge tile: R2 (1M) from the cell to VBAT_SENSE, R3 (1M) to ground, C5 (100n) holding the node for the radio's ADC (PC3, ADC1_IN4) | 3 | 52 | pass |

- thermal: no part's junction is judged: sim/thermal.json is not there (the simulate skill, A part's temperature, step 3)
- thermal: no part of the board carries a thermal figure in its facts, so no junction is asked for (5 parts); 0 exempt by nature (fewer than 2 nets, or a switch or a jumper), 3 passives covered by ratings; 2 copper and no fitted part, not asked: J1, J2
<!-- /workcenter decks signet_gauge -->

## signet_motion

<!-- workcenter gates signet_motion -->
| Gate | Status | Summary |
|---|---|---|
| ERC | pass | 0 errors, 0 warnings |
| DRC | pass | 0 errors, 0 warnings (0 unconnected, 0 parity), legend (no fab named: held to the least of the 4 fabs Via knows (height pcbway-standard, stroke oshpark-2layer)): 0 fail, 0 not judged |
| SIM | pass | 1 decks, 20 corner runs, 0 failures |
| EXPORT | pass | 7/7 outputs, 24 gerber files, 3 files read back |

RATINGS held: build/ratings/report.json says RATINGS HELD

GREEN on 2026-12-21: `workcenter gates` with KiCad 10.0.8, ngspice 42.
<!-- /workcenter gates signet_motion -->

## Simulation: signet_radio

<!-- workcenter decks signet_radio -->
| Deck | What it simulates | Bounds | Corner runs | Result |
|---|---|---|---|---|
| `sim/module_power.cir` | Radio tile, U1 (STM32WB5MMGH6) at the most it can draw | 1 | 1 | pass |

- thermal: 1 part of the board carries a thermal figure in its facts: U1; sim/thermal.json names 1 of them; 1 part asked and not bounded: U1, 1 of them judged; 0 exempt by nature (fewer than 2 nets, or a switch or a jumper), 8 passives covered by ratings; 7 copper and no fitted part, not asked: J1, J2, TP1, TP2, TP3, TP4, TP5
- thermal U1: junction 77.57 C as written (45 C), 77.57 C at its worst of 2 runs (as written); limit 84 C; theta_ja 37.36 C/W: its facts name no JEDEC board it was measured on, so the junction takes it 2 times: SPRA953D gives as much as a 50 % RthetaJA variation between the 1s and 2s2p boards, the 2s2p figure half the 1s one at that shift (section 1.2, figure 1-1, page 3: SOIC 8 Cu, 216 and 108 C/W); a board unlike the test board changes it (SPRA953D, section 1.1, page 2); read once: the facts st-stm32wb5mmg.json
<!-- /workcenter decks signet_radio -->

## Simulation: signet_charge

<!-- workcenter decks signet_charge -->
| Deck | What it simulates | Bounds | Corner runs | Result |
|---|---|---|---|---|
| `sim/d2_forward.cir` | Charge tile, D2 (BAT54XV2T1G) while the post charges the cell: D2 carries U1's whole supply, the charge current and U1's own supply current, 36.5 mA at most (ratings.json, D2: IREG = 1000 V / RPROG, DS20001984H section 5.1.2 page 15, with R1 at 33k less 1 % and 13.8 % over; ISS 1.5 mA, page 3) | 1 | 1 | pass |

- thermal U1: bounded at 69.88 C, under 85 C, the least of 85 C and 0.7 x 125 C (nasa-eee-inst-002, section M4, table 4, page 10 of 10, the column Linear/Mixed Signal): 45 C (the greatest ambient ratings.json states) + 230 C/W x 0.1082 W = 69.88 C; its greatest heat V_{DD} 5.5 V x 0.0015 A + STAT 5.5 V x 0.000144 A + V_{BAT} 2.832 V x 0.035 A; theta_ja 230 C/W was measured on the high-k 2s2p board of JESD 51-7 (p 5): a 2s2p board gives a best case and a 1s0p board a typical one (SPRA953D, section 1.2, page 3); a board unlike the test board changes it (section 1.1, page 2); read once: the facts microchip-mcp73831.json
- thermal D1: held by its operating ambient: the board's greatest ambient 45 C (the greatest ambient ratings.json states) is at or under 125 C (Operating free-air temperature, TA, TI TPD1E05U06, TPD4E05U06, TPD6E05U06 datasheet (ti/tpd1e05u06.pdf), SLVSBO7O, December 2012, revised August 2024, p 6); ratings holds every line of it: its steady heat is its reverse current, at most 10 uA at 5.5 V (p 7) times 5.5 V across its 1 diode, 55 uW, which lifts its junction 2 x 772.1 C/W x 55 uW = 0.085 C over the air (RθJA, Junction-to-ambient thermal resistance, DYA (SOD523), p 7); read once: the facts ti-tpd1e05u06.json
- thermal: 2 parts of the board carry a thermal figure in their facts: D2, U1; sim/thermal.json names 1 of them; 1 part asked and not bounded: D2, 1 of them judged; 1 bounded by their facts: U1; 1 held by their operating ambient: D1; 0 exempt by nature (fewer than 2 nets, or a switch or a jumper), 3 passives covered by ratings; 2 copper and no fitted part, not asked: J1, J2
- thermal D2: junction 82.084 C as written (45 C), 82.084 C at its worst of 2 runs (as written); limit 85 C; theta_ja 635 C/W: its facts name no JEDEC board it was measured on, so the junction takes it 2 times: SPRA953D gives as much as a 50 % RthetaJA variation between the 1s and 2s2p boards, the 2s2p figure half the 1s one at that shift (section 1.2, figure 1-1, page 3: SOIC 8 Cu, 216 and 108 C/W); a board unlike the test board changes it (SPRA953D, section 1.1, page 2); read once: the facts onsemi-bat54xv2.json
<!-- /workcenter decks signet_charge -->

## Simulation: signet_motion

<!-- workcenter decks signet_motion -->
| Deck | What it simulates | Bounds | Corner runs | Result |
|---|---|---|---|---|
| `sim/i2c_rise.cir` | Motion tile: the rise time of the ring's I2C bus, I2C1 of the radio (PB8 SCL, PB9 SDA) to the BMI160 | 2 | 20 | pass |

- thermal D1: held by its operating ambient: the board's greatest ambient 45 C (the greatest ambient ratings.json states) is at or under 85 C (Operating temperature range, Tamb, Vishay VLMS150., VLMO1500, VLMY150., VLMG1500, VLMTG150., VLMB150. datasheet, document 82554 (vishay/vlmo1500.pdf), Rev. 1.5, 19-Mar-2021, p 2); ratings holds every line of it: 1.57 mA of 21.3 mA (0.709 of it at 45 C by its derating curve (Fig. 1 - Forward Current vs. Ambient Temperature, the curve of super red, soft orange, yellow, yellow green, p 5)); read once: the facts vishay-vlmy1500.json
- thermal U1: held by its operating ambient: the board's greatest ambient 45 C (the greatest ambient ratings.json states) is at or under 85 C (Operating Temperature, TA, Bosch Sensortec BMI160 data sheet (bosch/bst-bmi160-ds000.pdf), BST-BMI160-DS000-09, revision 1.0, November 2020, p 7); ratings holds every line of it: pin 14 (SDx) on I2C_SDA 721 uA of 3 mA; read once: the facts bosch-bmi160.json
- thermal: no part's junction is judged: sim/thermal.json is not there (the simulate skill, A part's temperature, step 3)
- thermal: no part of the board carries a thermal figure in its facts, so no junction is asked for (11 parts); 2 held by their operating ambient: D1, U1; 0 exempt by nature (fewer than 2 nets, or a switch or a jumper), 7 passives covered by ratings; 2 copper and no fitted part, not asked: J1, J2
<!-- /workcenter decks signet_motion -->

## Simulation: signet_rail

<!-- workcenter decks signet_rail -->
| Deck | What it simulates | Bounds | Corner runs | Result |
|---|---|---|---|---|
| `sim/load_step.cir` | Signet's rail: +3V3 when the ring's load steps from light (1 mA) to the load ratings.json states (U2.1, 132.5 mA: the radio module's 130 mA greatest, the BMI160 and the 2 I2C pull-ups) at 1 ms, and back at 2 ms, each edge at the datasheet's figures' slew, 0.5 A/us (TI SBVS372C, Figures 7-28 and 7-29, page 11) | 2 | 20 | pass |
| `sim/tps7a25_model.cir` | Signet's rail: the fitted TPS7A2533 model (models/tps7a2533_fit.lib) against the figures it was fitted to, each a `warn` bound: Figure 7-28 and 7-29 of TI SBVS372C (page 11), IOUT 1 mA to 0.3 A and back at 0.5 A/us, VIN 4.3 V, CIN = COUT = 1 uF, as the figures' conditions give them; and the dropout at 150 mA (6.5, page 6) | 4 | none: the fitted model against its datasheet's figures, which are typical at TJ 25 C (SBVS372C, Typical Characteristics, page 11) | pass |

- thermal U2: bounded at 64.14 C, under 85 C, the least of 85 C, 0.7 x 125 C and 125 C - 40 C (nasa-eee-inst-002, section M4, table 4, page 10 of 10, the column Linear/Mixed Signal and note 2): 45 C (the greatest ambient ratings.json states) + 2 x 73.3 C/W x 0.1306 W = 64.14 C; its greatest heat IN 4.232 V x 4.5e-06 A + OUT 0.985 V x 0.1325 A + PG 20 V x 0 A + EN 4.232 V x 8.575e-06 A (4.27e-06 A through R1 from VBAT, 4.3e-06 A from U3 pin ~{RESET}); theta_ja 73.3 C/W: its facts name no JEDEC board it was measured on, so the junction takes it 2 times: SPRA953D gives as much as a 50 % RthetaJA variation between the 1s and 2s2p boards, the 2s2p figure half the 1s one at that shift (section 1.2, figure 1-1, page 3: SOIC 8 Cu, 216 and 108 C/W); a board unlike the test board changes it (SPRA953D, section 1.1, page 2); read once: the facts ti-tps7a25.json
- thermal U3: bounded at 45.01 C, under 85 C, the least of 85 C and 0.7 x 125 C (nasa-eee-inst-002, section M4, table 4, page 10 of 10, the column Linear/Mixed Signal): 45 C (the greatest ambient ratings.json states) + 2 x 187.5 C/W x 2.116e-05 W = 45.01 C; its greatest heat VDD 4.232 V x 7e-07 A + ~{RESET} 4.232 V x 4.3e-06 A; theta_ja 187.5 C/W: its facts name no JEDEC board it was measured on, so the junction takes it 2 times: SPRA953D gives as much as a 50 % RthetaJA variation between the 1s and 2s2p boards, the 2s2p figure half the 1s one at that shift (section 1.2, figure 1-1, page 3: SOIC 8 Cu, 216 and 108 C/W); a board unlike the test board changes it (SPRA953D, section 1.1, page 2); read once: the facts ti-tps3840.json
- thermal: no part's junction is judged: sim/thermal.json is not there (the simulate skill, A part's temperature, step 3)
- thermal: 2 parts of the board carry a thermal figure in their facts: U2, U3; sim/thermal.json names 0 of them; 2 bounded by their facts: U2, U3; 0 exempt by nature (fewer than 2 nets, or a switch or a jumper), 3 passives covered by ratings; 2 copper and no fitted part, not asked: J1, J2
<!-- /workcenter decks signet_rail -->
