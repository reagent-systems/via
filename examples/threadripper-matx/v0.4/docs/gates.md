# Gates report — Basalt v0.3

`workcenter gates . --report docs/gates.md`, run from this folder on 2026-11-11 with KiCad 10.0.8
and ngspice 42; FreeRouting did not run: the design draws every net, the ports' own with its grid router. The raw results are in
`build/gates.json`, `build/erc.json` and `build/drc.json` after a run. The board is GREEN with no
warning: `--strict` would pass it. SIM has nothing to run; v0.3 has no deck (its README, "Simulation").

## basalt

<!-- workcenter gates basalt -->
| Gate | Status | Summary |
|---|---|---|
| ERC | pass | 0 errors, 0 warnings |
| DRC | pass | 0 errors, 0 warnings (0 unconnected, 0 parity), legend (no fab named: held to the least of the 4 fabs Via knows (height pcbway-standard, stroke oshpark-2layer)): 0 fail, 0 not judged |
| SIM | fail | 4 decks, 138 corner runs, 56 failures |
| EXPORT | not run | an earlier gate was red |

RATINGS not held: 26 not judged (workcenter ratings .)

RED on 2026-12-20: `workcenter gates` with KiCad 10.0.8, ngspice 42.
<!-- /workcenter gates basalt -->

## Simulation

<!-- workcenter decks basalt -->
| Deck | What it simulates | Bounds | Corner runs | Result |
|---|---|---|---|---|
| `sim/argb_buffer.cir` | Basalt: the ARGB buffer U5's heat (SN74AHCT1G125, TI SCLS378P) | 1 | 22 | pass |
| `sim/i2c_rise.cir` | deck: i2c-rise SMB_SCL SMB_SDA Basalt: the SMBus between the board controller U2 (master) and the fan controller U3; both lines alike: 4.7k to +3V3 (R320, R321), 2 device pins and about 28.5 mm of 0.1 mm track each (the board's own: SMB_SCL 28.1 mm and 2 vias, SMB_SDA 28.5 mm and 2 vias) | 2 | 30 | pass |
| `sim/mcu_power.cir` | Basalt: the board controller U2's heat (STM32G0B1KBT6, ST DS13560 Rev 6) | 1 | 64 | pass |
| `sim/rgb_switch.cir` | Basalt: the 12 V RGB header's 3 switches, Q15 to Q17 (AO3400A), each fully on with its colour's 1 A, the header's rating (README, Specification; ratings.json) | 3 | 22 | pass |

- thermal U6: bounded at 50.89 C, under 85 C, the least of 85 C, 0.7 x 150 C and 150 C - 40 C (nasa-eee-inst-002, section M4, table 4, page 10 of 10, the column Linear/Mixed Signal and note 2): 50 C (the greatest ambient ratings.json states) + 2 x 184 C/W x 0.002419 W = 50.89 C; its greatest heat VIN 5.25 V x 8e-05 A + VOUT 1.999 V x 0.001 A; theta_ja 184 C/W: its facts name no JEDEC board it was measured on, so the junction takes it 2 times: SPRA953D gives as much as a 50 % RthetaJA variation between the 1s and 2s2p boards, the 2s2p figure half the 1s one at that shift (section 1.2, figure 1-1, page 3: SOIC 8 Cu, 216 and 108 C/W); a board unlike the test board changes it (SPRA953D, section 1.1, page 2); read once: the facts diodes-ap2112.json
- thermal D1: held by its operating ambient: the board's greatest ambient 50 C (the greatest ambient ratings.json states) is at or under 85 C (Operating temperature range, Tamb, Vishay VLMS1300, VLMO1300, VLMY130., VLMG1300, VLMTG1300, VLMB13.. datasheet, document 82437 (vishay/vlmo1300.pdf), Rev. 1.6, 30-Mar-2023, p 2); ratings holds every line of it: 3.6 mA of 19.1 mA (0.636 of it at 50 C by its derating curve (Fig. 1 - Forward Current vs. Ambient Temperature, the super red curve, p 5)); read once: the facts vishay-vlms1300.json
- thermal D2: held by its operating ambient: the board's greatest ambient 50 C (the greatest ambient ratings.json states) is at or under 85 C (Operating temperature range, Tamb, Vishay VLMS1300, VLMO1300, VLMY130., VLMG1300, VLMTG1300, VLMB13.. datasheet, document 82437 (vishay/vlmo1300.pdf), Rev. 1.6, 30-Mar-2023, p 2); ratings holds every line of it: 3.6 mA of 19.1 mA (0.636 of it at 50 C by its derating curve (Fig. 1 - Forward Current vs. Ambient Temperature, the super red curve, p 5)); read once: the facts vishay-vlms1300.json
- thermal D3: held by its operating ambient: the board's greatest ambient 50 C (the greatest ambient ratings.json states) is at or under 85 C (Operating temperature range, Tamb, Vishay VLMS1300, VLMO1300, VLMY130., VLMG1300, VLMTG1300, VLMB13.. datasheet, document 82437 (vishay/vlmo1300.pdf), Rev. 1.6, 30-Mar-2023, p 2); ratings holds every line of it: 3.6 mA of 19.1 mA (0.636 of it at 50 C by its derating curve (Fig. 1 - Forward Current vs. Ambient Temperature, the super red curve, p 5)); read once: the facts vishay-vlms1300.json
- thermal D4: held by its operating ambient: the board's greatest ambient 50 C (the greatest ambient ratings.json states) is at or under 85 C (Operating temperature range, Tamb, Vishay VLMS1300, VLMO1300, VLMY130., VLMG1300, VLMTG1300, VLMB13.. datasheet, document 82437 (vishay/vlmo1300.pdf), Rev. 1.6, 30-Mar-2023, p 2); ratings holds every line of it: 3.6 mA of 19.1 mA (0.636 of it at 50 C by its derating curve (Fig. 1 - Forward Current vs. Ambient Temperature, the super red curve, p 5)); read once: the facts vishay-vlms1300.json
- thermal U4: held by its operating ambient: the board's greatest ambient 50 C (the greatest ambient ratings.json states) is at or under 85 C (Ambient Temperature, Operating TA, Industrial, Winbond W25Q128JV datasheet (winbond/w25q128jv.pdf), Revision F, March 27, 2018, p 61); ratings holds every line of it: pin 3 (~{WP}/IO_{2}) on SPI_WP 75 uA of 100 uA, pin 7 (~{HOLD}/~{RESET}/IO_{3}) on SPI_HOLD 75 uA of 100 uA; read once: the facts winbond-w25q128jv.json
- thermal: 7 parts of the board carry a thermal figure in their facts: D5, Q15, Q16, Q17, U2, U5, U6; sim/thermal.json names 5 of them; 2 more with no part number may: J8, J9; 60 parts asked and not bounded: D5, J1, J2, J3, J4, J5, J6, J7, J8, J9, J10, J11, J12, J19, J21, J22, J23, J24, J25, J31, J32, J33, J34, J35, L1, L2, L3, L4, L5, L6, L7, L8, L9, L10, L11, L12, L13, L14, Q1, Q2, Q3, Q4, Q5, Q6, Q7, Q8, Q9, Q10, Q11, Q12, Q13, Q14, Q15, Q16, Q17, R350, U1, U2, U3, U5, 5 of them judged; 1 bounded by their facts: U6; 5 held by their operating ambient: D1, D2, D3, D4, U4; 26 exempt by nature (fewer than 2 nets, or a switch or a jumper), 82 passives covered by ratings; 4 copper and no fitted part, not asked: TP1, TP2, TP3, TP4; 1 connector held by their contacts: J20
- thermal U2: junction 35.43 C as written (27 C), 58.43 C at its worst of 65 runs (50 C); limit 95 C; theta_ja 59 C/W: its facts name no JEDEC board it was measured on, so the junction takes it 2 times: SPRA953D gives as much as a 50 % RthetaJA variation between the 1s and 2s2p boards, the 2s2p figure half the 1s one at that shift (section 1.2, figure 1-1, page 3: SOIC 8 Cu, 216 and 108 C/W); a board unlike the test board changes it (SPRA953D, section 1.1, page 2); read once: the facts st-stm32g0b1kb.json
- thermal U5: junction 32.193 C as written (27 C), 55.193 C at its worst of 23 runs (50 C); limit 95 C; theta_ja 278 C/W: its facts name no JEDEC board it was measured on, so the junction takes it 2 times: SPRA953D gives as much as a 50 % RthetaJA variation between the 1s and 2s2p boards, the 2s2p figure half the 1s one at that shift (section 1.2, figure 1-1, page 3: SOIC 8 Cu, 216 and 108 C/W); a board unlike the test board changes it (SPRA953D, section 1.1, page 2); read once: the facts ti-sn74ahct1g125.json
- thermal Q15: junction 47.55 C as written (27 C), 70.55 C at its worst of 23 runs (50 C); limit 110 C; theta_ja 125 C/W: its facts name no JEDEC board it was measured on, so the junction takes it 2 times: SPRA953D gives as much as a 50 % RthetaJA variation between the 1s and 2s2p boards, the 2s2p figure half the 1s one at that shift (section 1.2, figure 1-1, page 3: SOIC 8 Cu, 216 and 108 C/W); a board unlike the test board changes it (SPRA953D, section 1.1, page 2); read once: the facts aos-ao3400a.json
- thermal Q16: junction 47.55 C as written (27 C), 70.55 C at its worst of 23 runs (50 C); limit 110 C; theta_ja 125 C/W: its facts name no JEDEC board it was measured on, so the junction takes it 2 times: SPRA953D gives as much as a 50 % RthetaJA variation between the 1s and 2s2p boards, the 2s2p figure half the 1s one at that shift (section 1.2, figure 1-1, page 3: SOIC 8 Cu, 216 and 108 C/W); a board unlike the test board changes it (SPRA953D, section 1.1, page 2); read once: the facts aos-ao3400a.json
- thermal Q17: junction 47.55 C as written (27 C), 70.55 C at its worst of 23 runs (50 C); limit 110 C; theta_ja 125 C/W: its facts name no JEDEC board it was measured on, so the junction takes it 2 times: SPRA953D gives as much as a 50 % RthetaJA variation between the 1s and 2s2p boards, the 2s2p figure half the 1s one at that shift (section 1.2, figure 1-1, page 3: SOIC 8 Cu, 216 and 108 C/W); a board unlike the test board changes it (SPRA953D, section 1.1, page 2); read once: the facts aos-ao3400a.json
<!-- /workcenter decks basalt -->
