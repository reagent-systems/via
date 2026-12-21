# Gates report — Lark v0.2

`workcenter gates <board> --strict --report docs/gates.md` for each of the 4 boards, from this
version's folder, on 2026-12-21, with KiCad 10.0.8, ngspice 42, FreeRouting 1.9.0 and Tracewright
0.1.1, under Via's thermal rule that asks every fitted part for its heat. Each board's raw results
are in its `build/gates.json`.

- ear: GREEN with `--strict`, no warning; `workcenter next` names nothing left.
- brain: RED in SIM, on U2 alone: the ESP32-S3R8 is rated 65 C, 85 C only with its PSRAM's ECC on
  (Table 1-1, note 3, page 13), and no firmware of v0.2 runs on the S3 to set it. `workcenter
  ratings brain`: 146 hold, 0 not judged.
- light: RED in SIM, on the 16 LEDs (Bridgelux DS207: no theta_ja, no curve against the ambient)
  and RT1, Murata's NCU15WF104F60RC, which has no facts: its resistance table is in no maker's file
  the library keeps. R1 is covered by its power line. `workcenter ratings light`: 18 hold, 1 not
  judged (README, Datasheets, models and simulation).
- driver: RED in SIM. 32 parts are not held or not covered: the HV9961s and the LNK3205, whose
  junction the pack holds to 85 C at the board's 85 C ambient; US1J, RV1 and F1, with no figure the
  rule takes (RV1's maker, TDK, refuses the fetch, and a varistor is no kind the rule has); and the
  facts and nets `workcenter ratings driver` still leaves not judged (33 lines).
  `hv9961_model` keeps ngspice's "source stepping failed", whose operating point meets every
  datasheet row it is held to.

## driver

<!-- workcenter gates lark_driver -->
| Gate | Status | Summary |
|---|---|---|
| ERC | pass | 0 errors, 0 warnings |
| DRC | pass | 0 errors, 0 warnings (0 unconnected, 0 parity), legend (fab lark_driver): 0 fail, 0 not judged |
| SIM | fail | 7 decks, 202 corner runs, 33 failures |
| EXPORT | not run | an earlier gate was red |

RATINGS not held: 33 not judged (workcenter ratings driver)

RED on 2026-12-21: `workcenter gates` with KiCad 10.0.8, ngspice 42.
<!-- /workcenter gates lark_driver -->

## light

<!-- workcenter gates lark_light -->
| Gate | Status | Summary |
|---|---|---|
| ERC | pass | 0 errors, 0 warnings |
| DRC | pass | 0 errors, 0 warnings (0 unconnected, 0 parity), legend (fab lark_light): 0 fail, 0 not judged |
| SIM | fail | 2 decks, 10 corner runs, 17 failures |
| EXPORT | not run | an earlier gate was red |

RATINGS not held: 1 not judged (workcenter ratings light)

RED on 2026-12-21: `workcenter gates` with KiCad 10.0.8, ngspice 42.
<!-- /workcenter gates lark_light -->

## brain

<!-- workcenter gates lark_brain -->
| Gate | Status | Summary |
|---|---|---|
| ERC | pass | 0 errors, 0 warnings |
| DRC | pass | 0 errors, 0 warnings (0 unconnected, 0 parity), legend (fab lark_brain): 0 fail, 0 not judged |
| SIM | pass | 5 decks, 170 corner runs, 0 failures |
| EXPORT | pass | 8/8 outputs, 24 gerber files, 4 files read back |

RATINGS held: build/ratings/report.json says RATINGS HELD

GREEN on 2026-12-21: `workcenter gates` with KiCad 10.0.8, ngspice 42.
<!-- /workcenter gates lark_brain -->

## ear

<!-- workcenter gates lark_ear -->
| Gate | Status | Summary |
|---|---|---|
| ERC | pass | 0 errors, 0 warnings |
| DRC | pass | 0 errors, 0 warnings (0 unconnected, 0 parity), legend (fab lark_ear): 0 fail, 0 not judged |
| SIM | pass | 2 decks, 38 corner runs, 0 failures |
| EXPORT | pass | 7/7 outputs, 22 gerber files, 3 files read back |

RATINGS held: build/ratings/report.json says RATINGS HELD

GREEN on 2026-12-21: `workcenter gates` with KiCad 10.0.8, ngspice 42.
<!-- /workcenter gates lark_ear -->

## Simulation

Every bound is in its board's `sim/<deck>.expect.json`, with the source of its number beside it, and each deck runs at its board's corners (`sim/corners.json`). The README's Simulation table says what each deck holds.

### driver

<!-- workcenter decks lark_driver -->
| Deck | What it simulates | Bounds | Corner runs | Result |
|---|---|---|---|---|
| `sim/bus_valley.cir` | Lark: the bus through each 120 Hz valley at full power, 120 V rms | 5 | 37 | pass |
| `sim/dim_filter.cir` | Lark: DIM_W through R5, R6 and C7 to the warm controller's LD pin (DIM_C, R7, R8, C8 are the same) | 4 | 0 | pass |
| `sim/hv9961_model.cir` | Lark: the HV9961 model (models/hv9961.lib) against its datasheet's rows (DS20005588B, p.3-4) | 6 | none: the model against its datasheet's rows, stated at 25 C | 1 failure, 1 warning |
| `sim/led_channel.cir` | Lark: one LED channel at full current, the warm string (U1, Q1, D1, L2, R1, C14) | 5 | 127 | pass |
| `sim/mb10s_model.cir` | Lark: the MB10S model (models/mb10s.lib) against onsemi's MB10S rev | 1 | none: the model against its datasheet's row, stated at 25 C | pass |
| `sim/rail_vbus.cir` | Lark: VBUS's impedance where the LED channels draw their switching current (PROCESSES.md P30) | 1 | 38 | pass |
| `sim/vbus_sense.cir` | Lark: VBUS to the brain's ADC through R13, R14 (1 Meg each, 1206: 200 V each) and R15 (15k), filtered by C16 (10 n) | 4 | 0 | pass |

- thermal: no part's junction is judged: sim/thermal.json is not there (the simulate skill, A part's temperature, step 3)
- thermal: 9 parts of the board carry a thermal figure in their facts: BR1, D3, Q1, Q2, U1, U2, U3, U5, U6; sim/thermal.json names 0 of them; 1 more with no part number may: F1; 32 parts asked and not bounded: BR1, C1, C2, C3, C4, C10, C14, C15, C16, D1, D2, D3, D4, F1, L1, L2, L3, L4, Q1, Q2, R1, R3, R9, R13, R14, R15, RV1, U1, U2, U3, U5, U6, 0 of them judged; 0 exempt by nature (fewer than 2 nets, or a switch or a jumper), 18 passives covered by ratings; 6 copper and no fitted part, not asked: J1, J2, J3, J4, J5, J6
<!-- /workcenter decks lark_driver -->

### light

<!-- workcenter decks lark_light -->
| Deck | What it simulates | Bounds | Corner runs | Result |
|---|---|---|---|---|
| `sim/led_model.cir` | Lark: the LED model against its datasheet | 3 | none: the model against its datasheet's rows, which are stated at 25 C and 85 C and swept in the deck | pass |
| `sim/led_string.cir` | Lark: a string of 8 LEDs at full current, the voltage the driver's buck must stay over | 2 | 10 | pass |

- thermal: no part's junction is judged: sim/thermal.json is not there (the simulate skill, A part's temperature, step 3)
- thermal: no part of the board carries a thermal figure in its facts, so no junction is asked for (24 parts; 1 with no facts entry, which `workcenter ratings` names); 17 parts asked and not bounded: D1, D2, D3, D4, D5, D6, D7, D8, D9, D10, D11, D12, D13, D14, D15, D16, RT1, 0 of them judged; 0 exempt by nature (fewer than 2 nets, or a switch or a jumper), 1 passive covered by ratings; 6 copper and no fitted part, not asked: J1, J2, J3, J4, J5, J6
<!-- /workcenter decks lark_light -->

### brain

<!-- workcenter decks lark_brain -->
| Deck | What it simulates | Bounds | Corner runs | Result |
|---|---|---|---|---|
| `sim/buffers.cir` | Lark: U4's and U5's heat (SN74LVC3G34, TI SCES366L) | 2 | 10 | pass |
| `sim/en_delay.cir` | Lark: the 2 chips' enables at power-up | 3 | 40 | pass |
| `sim/mic_supply.cir` | Lark: the ear's supply, MIC_VDD, filtered on the brain | 2 | 20 | pass |
| `sim/ntc_divider.cir` | Lark: the LED disc's temperature at the C6's ADC. On the disc: RT1, a 100k NTC (Murata NCU15WF104F60RC: B25/50 4250 K, +-1 %; R25 +-1 %), from NTC to GND, under the disc's R1 (120k, 0.1 %) from +3V3: 120k keeps RT1 under its 31 uA maximum operating current at its hottest (Murata NCU15 spec JEWB01BR-3800O, page 3; v0.1's 10k put 0.28 mA through it) | 6 | 40 | pass |
| `sim/rail_3v3.cir` | Lark: +3V3's impedance where the brain draws it (PROCESSES.md P30) | 1 | 60 | pass |

- thermal U1: held by its operating ambient: the board's greatest ambient 85 C (the greatest ambient ratings.json states) is at or under 105 C (TA, Operating ambient temperature, 105 °C version, espressif/esp32-c6-mini-1_mini-1u_datasheet_en.pdf, Version 1.5, p 26); ratings holds every line of it: pin 5 (IO2) on C6_DIM_W 37 uA of 28 mA, pin 6 (IO3) on C6_DIM_C 37 uA of 28 mA, pin 9 (IO4) on C6_LED_EN 37 uA of 28 mA, pin 10 (IO5) on C6_HALL_A 0 A of 28 mA, pin 12 (IO0) on NTC 1.36 mA of 28 mA, pin 13 (IO1) on VBUS_SENSE 250 uA of 28 mA, pin 15 (IO6) on C6_HALL_B 0 A of 28 mA, pin 16 (IO7) on S3_EN 360 uA of 28 mA, pin 22 (IO8) on C6_IO8 360 uA of 28 mA; read once: the facts espressif-esp32-c6-mini-1.json
- thermal U2: held by its operating ambient: the board's greatest ambient 85 C (the greatest ambient ratings.json states) is at or under 85 C (Ambient Temp., ESP32-S3R8 (Table 1-1), note 3: the PSRAM ECC function enabled, espressif/esp32-s3_datasheet_en.pdf, Version 2.2, p 13); ratings holds every line of it: pin 8 (GPIO3) on S3_IO3 360 uA of 28 mA, pin 9 (GPIO4) on PDM_CLK 37 uA of 28 mA, pin 10 (GPIO5) on S3_PDM_DATA 0 A of 28 mA, pin 32 (SPICS0) on FL_CS 360 uA of 28 mA, pin 53 (XTAL_N) on XTAL_N 28 mA of 28 mA; read once: the facts espressif-esp32-s3r8.json
- thermal U3: held by its operating ambient: the board's greatest ambient 85 C (the greatest ambient ratings.json states) is at or under 105 C (Ambient Temperature, Operating TA, Industrial Plus, winbond/w25q128jv.pdf, Revision F, March 27, 2018, p 61); ratings holds every line of it: 14 lines; read once: the facts winbond-w25q128jv.json
- thermal: 2 parts of the board carry a thermal figure in their facts: U4, U5; sim/thermal.json names 2 of them; 2 parts asked and not bounded: U4, U5, 2 of them judged; 3 held by their operating ambient: U1, U2, U3; 0 exempt by nature (fewer than 2 nets, or a switch or a jumper), 33 passives covered by ratings; 14 copper and no fitted part, not asked: J1, J2, J3, J4, TP1, TP2, TP3, TP4, TP5, TP6, TP7, TP8, TP9, TP10
- thermal U4: junction 27.022 C as written (27 C), 85.022 C at its worst of 11 runs (85 C); limit 95 C; theta_ja 227 C/W: its facts name no JEDEC board it was measured on, so the junction takes it 2 times: SPRA953D gives as much as a 50 % RthetaJA variation between the 1s and 2s2p boards, the 2s2p figure half the 1s one at that shift (section 1.2, figure 1-1, page 3: SOIC 8 Cu, 216 and 108 C/W); a board unlike the test board changes it (SPRA953D, section 1.1, page 2); read once: the facts ti-sn74lvc3g34.json
- thermal U5: junction 27.64 C as written (27 C), 85.64 C at its worst of 11 runs (85 C); limit 95 C; theta_ja 227 C/W: its facts name no JEDEC board it was measured on, so the junction takes it 2 times: SPRA953D gives as much as a 50 % RthetaJA variation between the 1s and 2s2p boards, the 2s2p figure half the 1s one at that shift (section 1.2, figure 1-1, page 3: SOIC 8 Cu, 216 and 108 C/W); a board unlike the test board changes it (SPRA953D, section 1.1, page 2); read once: the facts ti-sn74lvc3g34.json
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
- thermal U1: junction 28.92 C as written (27 C), 86.92 C at its worst of 11 runs (85 C); limit 95 C; theta_ja 357.1 C/W: its facts name no JEDEC board it was measured on, so the junction takes it 2 times: SPRA953D gives as much as a 50 % RthetaJA variation between the 1s and 2s2p boards, the 2s2p figure half the 1s one at that shift (section 1.2, figure 1-1, page 3: SOIC 8 Cu, 216 and 108 C/W); a board unlike the test board changes it (SPRA953D, section 1.1, page 2); read once: the facts ti-sn74lvc1g34.json
<!-- /workcenter decks lark_ear -->
