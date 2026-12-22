# Gates report — Lark v0.2

`workcenter gates <board> --strict --report docs/gates.md` for each of the 4 boards, from this
version's folder, on 2026-12-22, with KiCad 10.0.8 and ngspice 42, judged by the rating pack
`commercial-rome-toolkit-1993-level-iii` (README, Rating pack). Each board's raw results are in its
`build/gates.json`. `workcenter ratings` holds every line of all 4 boards, 0 not judged.

- ear: GREEN with `--strict`; `workcenter next` names nothing left.
- brain: GREEN with `--strict`; `workcenter next` names nothing left.
- light: RED in SIM, on the 16 LEDs alone (Bridgelux DS207 prints no theta_ja, no ambient and no curve
  against it; README, Datasheets, models and simulation: Light).
- driver: GREEN with `--strict`; `workcenter next` names nothing left. Its LED decks run the HV9961's
  off-time at +-20 % with the other tolerances, and U1, U2 and U3 are judged since the gate works the
  least heat of a controller and of a high-side buck: 90 C, 90 C and 109 C at 85 C of ambient, of 125 C.

## driver

<!-- workcenter gates lark_driver -->
| Gate | Status | Summary |
|---|---|---|
| ERC | pass | 0 errors, 0 warnings |
| DRC | pass | 0 errors, 0 warnings (0 unconnected, 0 parity), legend (fab lark_driver): 0 fail, 0 not judged |
| SIM | pass | 17 decks, 1107 corner runs, 0 failures |
| EXPORT | pass | 8/8 outputs, 24 gerber files, 4 files read back |

rating pack commercial-rome-toolkit-1993-level-iii: Rome Laboratory, Systems Reliability Division, U.S. Air Force Materiel Command, Rome Laboratory Reliability Engineer's Toolkit, April 1993, https://reliabilityanalytics.com/Rome_Laboratory_Reliability_Engineers_Toolkit.pdf

RATINGS held: build/ratings/report.json says RATINGS HELD

GREEN on 2026-12-22: `workcenter gates` with KiCad 10.0.8, ngspice 42.
<!-- /workcenter gates lark_driver -->

## light

<!-- workcenter gates lark_light -->
| Gate | Status | Summary |
|---|---|---|
| ERC | pass | 0 errors, 0 warnings |
| DRC | pass | 0 errors, 0 warnings (0 unconnected, 0 parity), legend (fab lark_light): 0 fail, 0 not judged |
| SIM | fail | 2 decks, 10 corner runs, 16 failures |
| EXPORT | not run | an earlier gate was red |

rating pack commercial-rome-toolkit-1993-level-iii: Rome Laboratory, Systems Reliability Division, U.S. Air Force Materiel Command, Rome Laboratory Reliability Engineer's Toolkit, April 1993, https://reliabilityanalytics.com/Rome_Laboratory_Reliability_Engineers_Toolkit.pdf

RATINGS held: build/ratings/report.json says RATINGS HELD

RED on 2026-12-22: `workcenter gates` with KiCad 10.0.8, ngspice 42.
<!-- /workcenter gates lark_light -->

## brain

<!-- workcenter gates lark_brain -->
| Gate | Status | Summary |
|---|---|---|
| ERC | pass | 0 errors, 0 warnings |
| DRC | pass | 0 errors, 0 warnings (0 unconnected, 0 parity), legend (fab lark_brain): 0 fail, 0 not judged |
| SIM | pass | 5 decks, 150 corner runs, 0 failures |
| EXPORT | pass | 8/8 outputs, 24 gerber files, 4 files read back |

rating pack commercial-rome-toolkit-1993-level-iii: Rome Laboratory, Systems Reliability Division, U.S. Air Force Materiel Command, Rome Laboratory Reliability Engineer's Toolkit, April 1993, https://reliabilityanalytics.com/Rome_Laboratory_Reliability_Engineers_Toolkit.pdf

RATINGS held: build/ratings/report.json says RATINGS HELD

GREEN on 2026-12-22: `workcenter gates` with KiCad 10.0.8, ngspice 42.
<!-- /workcenter gates lark_brain -->

## ear

<!-- workcenter gates lark_ear -->
| Gate | Status | Summary |
|---|---|---|
| ERC | pass | 0 errors, 0 warnings |
| DRC | pass | 0 errors, 0 warnings (0 unconnected, 0 parity), legend (fab lark_ear): 0 fail, 0 not judged |
| SIM | pass | 2 decks, 38 corner runs, 0 failures |
| EXPORT | pass | 7/7 outputs, 22 gerber files, 3 files read back |

rating pack commercial-rome-toolkit-1993-level-iii: Rome Laboratory, Systems Reliability Division, U.S. Air Force Materiel Command, Rome Laboratory Reliability Engineer's Toolkit, April 1993, https://reliabilityanalytics.com/Rome_Laboratory_Reliability_Engineers_Toolkit.pdf

RATINGS held: build/ratings/report.json says RATINGS HELD

GREEN on 2026-12-22: `workcenter gates` with KiCad 10.0.8, ngspice 42.
<!-- /workcenter gates lark_ear -->

## Simulation

Every bound is in its board's `sim/<deck>.expect.json`, with the source of its number beside it, and each deck runs at its board's corners (`sim/corners.json`). The README's Simulation table says what each deck holds.

### driver

<!-- workcenter decks lark_driver -->
| Deck | What it simulates | Bounds | Corner runs | Result |
|---|---|---|---|---|
| `sim/bus_heat.cir` | Lark: what the mains side carries at the bottom of the line's full-power range, 108 V rms, where the constant power of the load draws the most current | 5 | 75 | pass |
| `sim/bus_valley.cir` | Lark: the bus through each 120 Hz valley at full power, 120 V rms | 5 | 37 | pass |
| `sim/dim_filter.cir` | Lark: DIM_W through R5, R6 and C7 to the warm controller's LD pin (DIM_C, R7, R8, C8 are the same) | 4 | 0 | pass |
| `sim/es1j_model.cir` | Lark: the ES1J model (models/es1j.lib) against onsemi ES1J/D Rev | 3 | none: the model against its datasheet's rows, stated at 25 C | pass |
| `sim/heat_hall.cir` | Lark: the Hall switches' heat, U5 and U6 alike (DRV5033AJQDBZ, TI SLIS152G) | 1 | 8 | pass |
| `sim/heat_u4.cir` | Lark: U4's heat, the LMR50410XF from +12V to +3V3 at the brain's greatest steady current, 0.22 A: the ESP32-S3 with both cores at 240 MHz and its peripherals on, 107.9 mA (ESP32-S3 v2.2, table 5-9), the ESP32-C6 receiving 802.15.4, 73 mA (ESP32-C6-MINI-1 v1.5, table 6-6), the flash's 25 mA, 3.4 mA of the ear, 7.2 mA of the 2 Hall switches and 3 mA of pull-ups | 3 | 8 | pass |
| `sim/hv9961_model.cir` | Lark: the HV9961 model (models/hv9961.lib) against its datasheet's rows (DS20005588B, p.3-4) | 6 | none: the model against its datasheet's rows, stated at 25 C | pass |
| `sim/led_channel.cir` | Lark: one LED channel at full current, the warm string (U1, Q1, D1, L2, R1, C14) | 5 | 196 | pass |
| `sim/led_heat.cir` | Lark: the LED channel's heat and its choke's peak at the top of the line, 198 V of bus (140 V rms), where Q1 switches fastest and stands the most volts | 10 | 199 | pass |
| `sim/led_step.cir` | Lark: the 2 LED channels when the brain moves the light from warm to cool at once, the greatest step its DIM_W and DIM_C make: V(LD) of U1 falls from 1.48 V to 0.2 V and U2's rises, in 1 us and a filter of 1 us, faster than R5 to R8 and C7, C8 let it (sim/dim_filter.cir) | 3 | 161 | pass |
| `sim/load_step_u4.cir` | Lark: +3V3 when the brain's load steps from 0.05 A to 0.40 A in 10 us at 1 ms, and back at 2 ms: the ESP32-C6 goes from its receiver's 73 mA to its transmitter's 305 mA at 19 dBm (ESP32-C6-MINI-1 v1.5, table 6-6, page 27) while the ESP32-S3's 2 cores wake to 107.9 mA (ESP32-S3 v2.2, table 5-9, page 67) | 3 | 94 | pass |
| `sim/mb10s_model.cir` | Lark: the MB10S model (models/mb10s.lib) against onsemi's MB10S rev | 1 | none: the model against its datasheet's row, stated at 25 C | pass |
| `sim/rail_12v.cir` | Lark: the +12V stage at the top of the line, 198 V of bus (140 V rms), where U3 gives the most heat, with its load stepped from the whole to 15 mA at 3 ms and back at 4.5 ms | 6 | 175 | pass |
| `sim/rail_12v_low.cir` | Lark: the +12V stage at the bottom of the bus, 110 V, the lowest valley at which the firmware still asks for full power (README, Firmware), with U3 at its least current limit: does it still carry the brain and the 2 HV9961s, and the step rail_12v.cir puts on it? ILIM 0.261 A: 240 mA at the least at 65 mA/us (LinkSwitch-TN2 rev | 2 | 58 | pass |
| `sim/rail_vbus.cir` | Lark: VBUS's impedance where the LED channels draw their switching current (PROCESSES.md P30) | 1 | 38 | pass |
| `sim/surge.cir` | Lark: the bus in a surge that RV1 clamps | 2 | 58 | pass |
| `sim/vbus_sense.cir` | Lark: VBUS to the brain's ADC through R13, R14 (1 Meg each, 1206: 200 V each) and R15 (15k), filtered by C16 (10 n) | 4 | 0 | pass |

- thermal D4: bounded at 95.49 C, under 125 C, and its facts give no recommended operating junction (`junction_operating`) (commercial-rome-toolkit-1993-level-iii, table D1-2, page 39, Derating Level III, the row Diodes: Max Junction Temp, 125 C in each row of pages 38 and 39): 85 C (the greatest ambient ratings.json states) + 2 x 85 C/W x 0.0617 W = 95.49 C; its greatest heat 1 x (600 V, its rated reverse voltage, x 0.0001 A, its reverse current at 100 C, p 1 + 0.001 A, the current ratings.json states, x 1.7 V, its greatest forward voltage at 1 A, p 1); theta_ja 85 C/W: its facts name no JEDEC board it was measured on, so the junction takes it 2 times: SPRA953D gives as much as a 50 % RthetaJA variation between the 1s and 2s2p boards, the 2s2p figure half the 1s one at that shift (section 1.2, figure 1-1, page 3: SOIC 8 Cu, 216 and 108 C/W); a board unlike the test board changes it (SPRA953D, section 1.1, page 2); read once: the facts onsemi-es1j.json
- thermal: 13 parts of the board carry a thermal figure in their facts: BR1, D1, D2, D3, D4, Q1, Q2, U1, U2, U3, U4, U5, U6; sim/thermal.json names 12 of them; 12 parts asked and not bounded: BR1, D1, D2, D3, Q1, Q2, U1, U2, U3, U4, U5, U6, 12 of them judged; 1 bounded by their facts: D4; 0 exempt by nature (fewer than 2 nets, or a switch or a jumper), 44 passives covered by ratings; 6 copper and no fitted part, not asked: J1, J2, J3, J4, J5, J6
- thermal BR1: junction 45.785 C as written (27 C), 102.58 C at its worst of 76 runs (85 C); limit 125 C, and its facts give no recommended operating junction (`junction_operating`); theta_ja 85 C/W: its facts name no JEDEC board it was measured on, so the junction takes it 2 times: SPRA953D gives as much as a 50 % RthetaJA variation between the 1s and 2s2p boards, the 2s2p figure half the 1s one at that shift (section 1.2, figure 1-1, page 3: SOIC 8 Cu, 216 and 108 C/W); a board unlike the test board changes it (SPRA953D, section 1.1, page 2); read once: the facts onsemi-mb10s.json, commercial-rome-toolkit-1993-level-iii rule junction.diode
- thermal D1: junction 33.785 C as written (27 C), 92.056 C at its worst of 200 runs (85 C, C5 -10 %, co +10 %, ktoff +20 %, lch +10 %, R2 -1 %, rcs -1 %, VLD +2 %); limit 125 C, and its facts give no recommended operating junction (`junction_operating`); theta_ja 85 C/W: its facts name no JEDEC board it was measured on, so the junction takes it 2 times: SPRA953D gives as much as a 50 % RthetaJA variation between the 1s and 2s2p boards, the 2s2p figure half the 1s one at that shift (section 1.2, figure 1-1, page 3: SOIC 8 Cu, 216 and 108 C/W); a board unlike the test board changes it (SPRA953D, section 1.1, page 2); read once: the facts onsemi-es1j.json, commercial-rome-toolkit-1993-level-iii rule junction.diode
- thermal D2: junction 33.785 C as written (27 C), 92.056 C at its worst of 200 runs (85 C, C5 -10 %, co +10 %, ktoff +20 %, lch +10 %, R2 -1 %, rcs -1 %, VLD +2 %); limit 125 C, and its facts give no recommended operating junction (`junction_operating`); theta_ja 85 C/W: its facts name no JEDEC board it was measured on, so the junction takes it 2 times: SPRA953D gives as much as a 50 % RthetaJA variation between the 1s and 2s2p boards, the 2s2p figure half the 1s one at that shift (section 1.2, figure 1-1, page 3: SOIC 8 Cu, 216 and 108 C/W); a board unlike the test board changes it (SPRA953D, section 1.1, page 2); read once: the facts onsemi-es1j.json, commercial-rome-toolkit-1993-level-iii rule junction.diode
- thermal D3: junction 37.777 C as written (27 C), 95.598 C at its worst of 176 runs (85 C); limit 125 C, and its facts give no recommended operating junction (`junction_operating`); theta_ja 85 C/W: its facts name no JEDEC board it was measured on, so the junction takes it 2 times: SPRA953D gives as much as a 50 % RthetaJA variation between the 1s and 2s2p boards, the 2s2p figure half the 1s one at that shift (section 1.2, figure 1-1, page 3: SOIC 8 Cu, 216 and 108 C/W); a board unlike the test board changes it (SPRA953D, section 1.1, page 2); read once: the facts onsemi-es1j.json, commercial-rome-toolkit-1993-level-iii rule junction.diode
- thermal Q1: junction 58.779 C as written (27 C), 138.33 C at its worst of 200 runs (85 C, C5 -10 %, co +10 %, ktoff -20 %, lch +10 %, R2 -1 %, rcs -1 %, VLD +2 %); limit 140 C, and its facts give no recommended operating junction (`junction_operating`); theta_ja 80 C/W: its facts name no JEDEC board it was measured on, so the junction takes it 2 times: SPRA953D gives as much as a 50 % RthetaJA variation between the 1s and 2s2p boards, the 2s2p figure half the 1s one at that shift (section 1.2, figure 1-1, page 3: SOIC 8 Cu, 216 and 108 C/W); a board unlike the test board changes it (SPRA953D, section 1.1, page 2); read once: the facts infineon-iplk60r1k5pfd7.json, commercial-rome-toolkit-1993-level-iii rule junction.mosfet
- thermal Q2: junction 58.779 C as written (27 C), 138.33 C at its worst of 200 runs (85 C, C5 -10 %, co +10 %, ktoff -20 %, lch +10 %, R2 -1 %, rcs -1 %, VLD +2 %); limit 140 C, and its facts give no recommended operating junction (`junction_operating`); theta_ja 80 C/W: its facts name no JEDEC board it was measured on, so the junction takes it 2 times: SPRA953D gives as much as a 50 % RthetaJA variation between the 1s and 2s2p boards, the 2s2p figure half the 1s one at that shift (section 1.2, figure 1-1, page 3: SOIC 8 Cu, 216 and 108 C/W); a board unlike the test board changes it (SPRA953D, section 1.1, page 2); read once: the facts infineon-iplk60r1k5pfd7.json, commercial-rome-toolkit-1993-level-iii rule junction.mosfet
- thermal U1: junction 31.469 C as written (27 C), 89.952 C at its worst of 200 runs (85 C, C5 -10 %, co +10 %, ktoff -20 %, lch +10 %, R2 -1 %, rcs -1 %, VLD +2 %); limit 125 C; theta_ja 101 C/W: its facts name no JEDEC board it was measured on, so the junction takes it 2 times: SPRA953D gives as much as a 50 % RthetaJA variation between the 1s and 2s2p boards, the 2s2p figure half the 1s one at that shift (section 1.2, figure 1-1, page 3: SOIC 8 Cu, 216 and 108 C/W); a board unlike the test board changes it (SPRA953D, section 1.1, page 2); read once: the facts microchip-hv9961.json, commercial-rome-toolkit-1993-level-iii rule junction.ic
- thermal U2: junction 31.469 C as written (27 C), 89.952 C at its worst of 200 runs (85 C, C5 -10 %, co +10 %, ktoff -20 %, lch +10 %, R2 -1 %, rcs -1 %, VLD +2 %); limit 125 C; theta_ja 101 C/W: its facts name no JEDEC board it was measured on, so the junction takes it 2 times: SPRA953D gives as much as a 50 % RthetaJA variation between the 1s and 2s2p boards, the 2s2p figure half the 1s one at that shift (section 1.2, figure 1-1, page 3: SOIC 8 Cu, 216 and 108 C/W); a board unlike the test board changes it (SPRA953D, section 1.1, page 2); read once: the facts microchip-hv9961.json, commercial-rome-toolkit-1993-level-iii rule junction.ic
- thermal U3: junction 50.389 C as written (27 C), 109.04 C at its worst of 176 runs (85 C, C11 -10 %, C12 -10 %, C13 -10 %, L4 +0.1 %, R10 -1 %, R11 -1 %, R12 +1 %); limit 125 C, and its facts give no recommended operating junction (`junction_operating`); theta_ja 100 C/W: its facts name no JEDEC board it was measured on, so the junction takes it 2 times: SPRA953D gives as much as a 50 % RthetaJA variation between the 1s and 2s2p boards, the 2s2p figure half the 1s one at that shift (section 1.2, figure 1-1, page 3: SOIC 8 Cu, 216 and 108 C/W); a board unlike the test board changes it (SPRA953D, section 1.1, page 2); read once: the facts power-integrations-lnk3204.json, commercial-rome-toolkit-1993-level-iii rule junction.ic
- thermal U4: junction 41.623 C as written (27 C), 99.623 C at its worst of 9 runs (85 C); limit 125 C, and its facts give no recommended operating junction (`junction_operating`); held on theta_ja on the high-k 2s2p board of JESD 51-7 with no margin, the board having 2 inner copper layers or more: SPRA953D calls that board a best case, not a bound, and gives as much as a 50 % RthetaJA variation between the 1s and 2s2p boards (section 1.2, page 3); theta_ja 173 C/W was measured on the high-k 2s2p board of JESD 51-7 (p 4): a 2s2p board gives a best case and a 1s0p board a typical one (SPRA953D, section 1.2, page 3); a board unlike the test board changes it (section 1.1, page 2); read once: the facts ti-lmr50410.json, commercial-rome-toolkit-1993-level-iii rule junction.ic
- thermal U5: junction 35.641 C as written (27 C), 93.641 C at its worst of 9 runs (85 C); limit 125 C, and its facts give no recommended operating junction (`junction_operating`); theta_ja 333.2 C/W: its facts name no JEDEC board it was measured on, so the junction takes it 2 times: SPRA953D gives as much as a 50 % RthetaJA variation between the 1s and 2s2p boards, the 2s2p figure half the 1s one at that shift (section 1.2, figure 1-1, page 3: SOIC 8 Cu, 216 and 108 C/W); a board unlike the test board changes it (SPRA953D, section 1.1, page 2); read once: the facts ti-drv5033.json, commercial-rome-toolkit-1993-level-iii rule junction.ic
- thermal U6: junction 35.641 C as written (27 C), 93.641 C at its worst of 9 runs (85 C); limit 125 C, and its facts give no recommended operating junction (`junction_operating`); theta_ja 333.2 C/W: its facts name no JEDEC board it was measured on, so the junction takes it 2 times: SPRA953D gives as much as a 50 % RthetaJA variation between the 1s and 2s2p boards, the 2s2p figure half the 1s one at that shift (section 1.2, figure 1-1, page 3: SOIC 8 Cu, 216 and 108 C/W); a board unlike the test board changes it (SPRA953D, section 1.1, page 2); read once: the facts ti-drv5033.json, commercial-rome-toolkit-1993-level-iii rule junction.ic
<!-- /workcenter decks lark_driver -->

### light

<!-- workcenter decks lark_light -->
| Deck | What it simulates | Bounds | Corner runs | Result |
|---|---|---|---|---|
| `sim/led_model.cir` | Lark: the LED model against its datasheet | 3 | none: the model against its datasheet's rows, which are stated at 25 C and 85 C and swept in the deck | pass |
| `sim/led_string.cir` | Lark: a string of 8 LEDs at 100 mA, the current Bridgelux states their voltage at (DS207, table 3), over the driver's 88 mA at the most, so the string stands no higher than this: the voltage the driver's buck must stay over | 2 | 10 | pass |

- thermal: no part's junction is judged: sim/thermal.json is not there (the simulate skill, A part's temperature, step 3)
- thermal: no part of the board carries a thermal figure in its facts, so no junction is asked for (24 parts); 16 parts asked and not bounded: D1, D2, D3, D4, D5, D6, D7, D8, D9, D10, D11, D12, D13, D14, D15, D16, 0 of them judged; 0 exempt by nature (fewer than 2 nets, or a switch or a jumper), 2 passives covered by ratings; 6 copper and no fitted part, not asked: J1, J2, J3, J4, J5, J6
<!-- /workcenter decks lark_light -->

### brain

<!-- workcenter decks lark_brain -->
| Deck | What it simulates | Bounds | Corner runs | Result |
|---|---|---|---|---|
| `sim/buffers.cir` | Lark: U4's and U5's heat (SN74LVC3G34, TI SCES366L) | 2 | 10 | pass |
| `sim/en_delay.cir` | Lark: the 2 chips' enables at power-up | 3 | 40 | pass |
| `sim/mic_supply.cir` | Lark: the ear's supply, MIC_VDD, filtered on the brain | 2 | 20 | pass |
| `sim/ntc_divider.cir` | Lark: the LED disc's temperature at the C6's ADC. On the disc: RT1, a 100k NTC (Vishay NTCS0402E3104FXT: B25/85 4311 K, +-1 %; R25 +-1 %), from NTC to GND, under the disc's R1 (120k, 0.1 %) from +3V3: 120k keeps RT1 at zero power, under 0.7 mW, 1 % of its 70 mW (Vishay 29003, page 1), so it does not warm itself | 6 | 40 | pass |
| `sim/rail_3v3.cir` | Lark: +3V3's impedance where the brain draws it (PROCESSES.md P30) | 1 | 40 | pass |

- thermal U1: held by its operating ambient: the board's greatest ambient 85 C (the greatest ambient ratings.json states) is at or under 105 C (TA, Operating ambient temperature, 105 °C version, espressif/esp32-c6-mini-1_mini-1u_datasheet_en.pdf, Version 1.5, p 26); ratings holds every line of it: pin 5 (IO2) on C6_DIM_W 37 uA of 28 mA, pin 6 (IO3) on C6_DIM_C 37 uA of 28 mA, pin 9 (IO4) on C6_LED_EN 37 uA of 28 mA, pin 10 (IO5) on C6_HALL_A 0 A of 28 mA, pin 12 (IO0) on NTC 1.43 mA of 28 mA, pin 13 (IO1) on VBUS_SENSE 250 uA of 28 mA, pin 15 (IO6) on C6_HALL_B 0 A of 28 mA, pin 16 (IO7) on S3_EN 360 uA of 28 mA, pin 22 (IO8) on C6_IO8 360 uA of 28 mA; read once: the facts espressif-esp32-c6-mini-1.json
- thermal U2: held by its operating ambient: the board's greatest ambient 85 C (the greatest ambient ratings.json states) is at or under 85 C (Ambient Temp., ESP32-S3R8 (Table 1-1), note 3: the PSRAM ECC function enabled, espressif/esp32-s3_datasheet_en.pdf, Version 2.2, p 13); ratings holds every line of it: pin 8 (GPIO3) on S3_IO3 360 uA of 28 mA, pin 9 (GPIO4) on PDM_CLK 37 uA of 28 mA, pin 10 (GPIO5) on S3_PDM_DATA 0 A of 28 mA, pin 32 (SPICS0) on FL_CS 360 uA of 28 mA, pin 53 (XTAL_N) on XTAL_N 28 mA of 28 mA; read once: the facts espressif-esp32-s3r8.json
- thermal U3: held by its operating ambient: the board's greatest ambient 85 C (the greatest ambient ratings.json states) is at or under 105 C (Ambient Temperature, Operating TA, Industrial Plus, winbond/w25q128jv.pdf, Revision F, March 27, 2018, p 61); ratings holds every line of it: 14 lines; read once: the facts winbond-w25q128jv.json
- thermal: 2 parts of the board carry a thermal figure in their facts: U4, U5; sim/thermal.json names 2 of them; 2 parts asked and not bounded: U4, U5, 2 of them judged; 3 held by their operating ambient: U1, U2, U3; 0 exempt by nature (fewer than 2 nets, or a switch or a jumper), 33 passives covered by ratings; 14 copper and no fitted part, not asked: J1, J2, J3, J4, TP1, TP2, TP3, TP4, TP5, TP6, TP7, TP8, TP9, TP10
- thermal U4: junction 27.022 C as written (27 C), 85.022 C at its worst of 11 runs (85 C); limit 125 C, and its facts give no recommended operating junction (`junction_operating`); theta_ja 227 C/W: its facts name no JEDEC board it was measured on, so the junction takes it 2 times: SPRA953D gives as much as a 50 % RthetaJA variation between the 1s and 2s2p boards, the 2s2p figure half the 1s one at that shift (section 1.2, figure 1-1, page 3: SOIC 8 Cu, 216 and 108 C/W); a board unlike the test board changes it (SPRA953D, section 1.1, page 2); read once: the facts ti-sn74lvc3g34.json, commercial-rome-toolkit-1993-level-iii rule junction.ic
- thermal U5: junction 27.64 C as written (27 C), 85.64 C at its worst of 11 runs (85 C); limit 125 C, and its facts give no recommended operating junction (`junction_operating`); theta_ja 227 C/W: its facts name no JEDEC board it was measured on, so the junction takes it 2 times: SPRA953D gives as much as a 50 % RthetaJA variation between the 1s and 2s2p boards, the 2s2p figure half the 1s one at that shift (section 1.2, figure 1-1, page 3: SOIC 8 Cu, 216 and 108 C/W); a board unlike the test board changes it (SPRA953D, section 1.1, page 2); read once: the facts ti-sn74lvc3g34.json, commercial-rome-toolkit-1993-level-iii rule junction.ic
<!-- /workcenter decks lark_brain -->

### ear

<!-- workcenter decks lark_ear -->
| Deck | What it simulates | Bounds | Corner runs | Result |
|---|---|---|---|---|
| `sim/clock_buffer.cir` | Lark: U1's heat | 2 | 10 | pass |
| `sim/mic_vdd_z.cir` | Lark: MIC_VDD's impedance at the ear (PROCESSES.md P30), where U1 switches at 3.072 MHz and the LinkSwitch's 66 kHz arrives | 3 | 28 | pass |

- thermal MK1: held by its operating ambient: the board's greatest ambient 85 C (the greatest ambient ratings.json states) is at or under 105 C (Ambient operating temperature, TA, infineon/infineon-im67d130a-datasheet-en.pdf, Rev 1.00, p 10); ratings holds every line of it: pin 1 (DATA) on PDM_DATA 36.4 uA of 2 mA; read once: the facts infineon-im67d130a.json
- thermal MK2: held by its operating ambient: the board's greatest ambient 85 C (the greatest ambient ratings.json states) is at or under 105 C (Ambient operating temperature, TA, infineon/infineon-im67d130a-datasheet-en.pdf, Rev 1.00, p 10); ratings holds every line of it: pin 1 (DATA) on PDM_DATA 36.4 uA of 2 mA; read once: the facts infineon-im67d130a.json
- thermal: 1 part of the board carries a thermal figure in its facts: U1; sim/thermal.json names 1 of them; 1 part asked and not bounded: U1, 1 of them judged; 2 held by their operating ambient: MK1, MK2; 0 exempt by nature (fewer than 2 nets, or a switch or a jumper), 4 passives covered by ratings; 2 copper and no fitted part, not asked: J1, J2
- thermal U1: junction 28.92 C as written (27 C), 86.92 C at its worst of 11 runs (85 C); limit 125 C, and its facts give no recommended operating junction (`junction_operating`); theta_ja 357.1 C/W: its facts name no JEDEC board it was measured on, so the junction takes it 2 times: SPRA953D gives as much as a 50 % RthetaJA variation between the 1s and 2s2p boards, the 2s2p figure half the 1s one at that shift (section 1.2, figure 1-1, page 3: SOIC 8 Cu, 216 and 108 C/W); a board unlike the test board changes it (SPRA953D, section 1.1, page 2); read once: the facts ti-sn74lvc1g34.json, commercial-rome-toolkit-1993-level-iii rule junction.ic
<!-- /workcenter decks lark_ear -->
