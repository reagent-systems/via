# Herald v0.2: a fire alarm communicator

> The current version of the fire-alarm-communicator series, started as a copy of [`../v0.1/`](../v0.1/), the archived first version.

Herald sits in a cabinet beside a fire alarm control panel and reports what the panel reports to a
monitoring station: over LTE-M first, over Wi-Fi when the cell path is down. It takes the panel's
signals 2 ways. It answers the panel's own phone dialer as if it were the phone line, and it reads
3 supervised relay contacts. A relay tells the panel when Herald itself is in trouble.

This folder is a whole KiCad 10 project made with Via: `design.py` is the board,
and the `.kicad_*` files beside it are what `workcenter design` writes from it. It is one of
Via's example projects, laid out the way a board repository lays out a version.

<!-- pictures:begin -->
<img src="docs/board-spin.gif" width="616" alt="Herald turning: a red board with the BG95 modem, the nano SIM, the ESP32-S3 module, the relay, the status lights, the USB-C port and the black screw terminals along its front edge">

| Front | Back |
|---|---|
| <img src="docs/board-3d-top.png" width="400" alt="Herald from the front: every part on this face, the flame mark and the name under the ESP32"> | <img src="docs/board-3d-bottom.png" width="400" alt="Herald from the back: the mark, the name, the installer's notes, write-on boxes for the IMEI and the serial number, and what each terminal group is"> |

| Every layer | The schematic, wired, in blocks |
|---|---|
| <img src="docs/layers.png" width="400" alt="Every layer of Herald on its own"> | <img src="docs/schematic.png" width="400" alt="Herald's schematic"> |

From `workcenter render . --strict --views schematic,3d,layers,spin --width 1600 --spin-zoom 1.1`,
with KiCad's 3D bodies in `KICAD10_3DMODEL_DIR` (Via's `site/media/README.md` says how to
fetch them) and the 3 bodies in `models/`.
<!-- pictures:end -->

## What changed in v0.2

v0.2 is v0.1 redone so that every fitted part's ratings and heat are held by its maker's own
figures (Via's SIM gate asks every part for its heat; `workcenter ratings` holds each pin and each
derating). The product, its spec and its circuits are v0.1's; the parts that printed no figure
the rules can use, or that stood over a limit, were changed.

| Finding | What v0.2 does |
|---|---|
| The panel's 24 V follows its batteries, 17 to 28.1 V (NFS-320 manual, B.1), not 18 to 28 V | D1 SMAJ28A (28 V working) became an SMAJ30A; D2 and D3 SS34 (40 V, over NASA's 70 %) became SS36 (60 V) |
| The line feed's BCP53 took up to 0.76 W into a shorted line, over its 150 C junction | R52 (330 ohm, 2 W) in its collector takes 10 V of the drop: 0.53 W, 139 C (sim/feed_heat.cir) |
| The LMR33630 asks for an inductor that saturates above its 5.05 A current limit | L1 is a Coilcraft XAL6060-103ME (7.6 A) |
| The TLV75733P in SOT-23 ran its junction over NASA's 85 C for a regulator | the WSON (DRV) package, 100.2 C/W |
| The SIM's lines: 22 ohm resistors judged at the whole rail across them | their currents stated from ETSI TS 102 221 (class C, Tables 5.10 to 5.12, 6.4), kept in `../library/etsi/` |
| ESD arrays, PTCs, terminals, lights, switches, capacitors printed no figure or could not be fetched | TI TPD4E05U06 and TPD2E2U06, Bourns MF-MSMF, METZ CONNECT RT063, Kingbright APT1608, E-Switch TL3342, Murata ceramics (C1, C9) |
| Transistors with no gate drive specified at 2.6 V | NTR4003N (specified at VGS 2.5 V) for Q1, Q2, Q6; BSS138 for Q5 |
| Legend: 6 texts under 0.8 mm, TIP and RING overlapping, the back's notes over vias | 0.8 mm texts, TIP and RING at 0.8 mm, keep-outs under every line of the back's notes |

Every part's facts are in `../library/facts/`, each number with its document and page, and every
document is in `../library/` with its row in `../library/sources.csv`. The heat of the switcher,
the translator, the feed's transistors, the relay's driver and the 2 rectifiers comes from
`sim/*_heat.cir`, named in `sim/thermal.json`; the regulators, clamps, lights and small switches
are bounded by the gate from their facts and `ratings.json`.

## What is hard about it, and where each part lives

| The problem | The answer on this board |
|---|---|
| A fire panel reports by phone, and there is no phone line | J2 is the panel dialer's line. Q3 (BCP53) and Q4 (MMBT3906) feed it a current-limited loop from the 24 V input: Q4 holds 0.55-0.75 V across R18 (27 ohm), 20 to 28 mA. R22 (47 ohm) in the return reads the loop current, so the ESP32 sees the dialer go off hook. The ESP32 then plays dial tone, the handshake and the kissoff from a PWM pin through 2 RC poles (R25-R27, C26-C28), and hears the dialer's DTMF digits on an ADC pin through C29 and R28 onto a mid-rail bias. `sim/tone_out.cir` and `sim/dtmf_in.cir` hold each level at every corner. |
| DTMF without a DTMF chip | `firmware/src/dtmf.c` runs a Goertzel filter per DTMF frequency over 25.6 ms windows, 12.8 ms apart, at 8 kHz. It takes and refuses what ITU-T Q.24 (Table A-1) says a receiver must: 0 to -25 dBm, the high tone 4 dB over to 8 dB under the low one, 1.5 % off frequency but not 3.5 %, 40 ms digits but not 23 ms ones. The host tests play all 16 keys and a whole Contact ID call through it. |
| A panel that reports by relay | 3 supervised inputs on J3. Each loop ends in a 4.7k resistor across the panel's contact, so the ADC tells a closed contact, a whole loop and a cut wire apart. R32 (4.7k) pulls each loop up, R31 (100) meets the field wiring, U8 clamps it. `sim/zone_*.cir` hold every reading 200 mV or more from the firmware's thresholds at every corner. |
| The panel must know when Herald fails | K1 (Omron G6K-2F-Y) is held on while Herald is healthy. A lost supply opens it, and so does a reset: R46 holds Q6 off until the firmware drives it. The panel sees its supervisory or trouble input change. Both poles run in parallel. |
| 2 paths to the station | U3, a Quectel BG95-M1 (LTE-M), with its nano SIM (J5) and antenna connector (J4). The ESP32-S3's own Wi-Fi is the second path; its antenna is on the module's u.FL. The BG95's I/O is 1.8 V: U4 (TXS0104E) carries its UART, STATUS and RI to the ESP32's 3.3 V. |
| When neither path works | Q5 (LINE_EN) lets the firmware drop the line feed. The panel then sees no phone line and reports its own communication trouble, the way it would for a cut line. R21 holds the feed off while the ESP32 is in reset. |
| The panel's 0 V must not touch the cabinet | A fire panel watches for an earth fault: any path from its wiring to earth. The 4 mounting holes are bare, and nothing ties GND to them. The back of the board says so. |

## The board

- 84.4 x 64 mm, 4 layers, 1.6 mm: F.Cu signal and a GND pour, In1.Cu a whole GND plane, In2.Cu
  signal, B.Cu signal and a GND pour. Every part is on the front. Order it as 4 layers.
- Red solder mask, white legend, ENIG: `design.py`'s `HeraldDesign` writes the colours into the
  stackup, and `workcenter render` draws the board in them.
- The field wiring enters along the bottom edge: 24 V in, the phone line, the 3 inputs and their
  common, the trouble relay's contacts, and the cabinet's tamper switch. Each terminal block's
  wire entry faces the edge.
- The status lights (power, cell, Wi-Fi, alarm, trouble), the USB-C port for set-up and the TEST
  and RESET buttons sit on the right edge; the LTE antenna connector in the top-left corner.
- The antenna feed from the BG95's pad 60 to J4 is drawn by hand, 0.35 mm: 50 ohm over In1.Cu.

### Power

J1 takes the panel's 24 V auxiliary output, 17 to 28.1 V: it follows the panel's batteries, cut off
at 17 V and charged at up to 28.1 V (Honeywell NFS-320 manual, B.1, page 47). F1 (a PTC) and D1
(SMAJ30A) come first: a surge is clamped, and a supply wired backwards drives D1 forward until F1
trips. D2 (SS36) keeps the reversed voltage off everything else. U1 (LMR33630, 3 A, 400 kHz) makes
+3V8 for the modem; U2 (TLV75733P, 1 A, WSON) makes +3V3 from it. The BG95 makes its own +1V8
(VDD_EXT) for its I/O and U4's A side. USB's 5 V reaches the buck through D3, so the board
runs on a laptop for set-up. R3 and R4 let the ESP32 read the input.

### The ESP32-S3's pins

| GPIO | Net | To |
|---|---|---|
| 0 | IO0 | the boot strap, held high by R14 |
| 1, 2, 4 | ZONE1_ADC, ZONE2_ADC, ZONE3_ADC | the 3 inputs (ADC1 channels 0, 1, 3) |
| 3 | IO3 | a strapping pin with no pull of its own, held low by R17 |
| 5 | LOOP_ADC | the off-hook sense, R23 from RING (ADC1 channel 4) |
| 6 | VSENSE | the 24 V input through R3/R4 (ADC1 channel 5) |
| 7 | DTMF_ADC | the DTMF input (ADC1 channel 6) |
| 8, 9 | PWRKEY_CTL, RESET_CTL | Q1 and Q2, the BG95's PWRKEY and RESET_N |
| 10, 11 | ESP_TXD, ESP_RXD | the BG95's UART through U4 |
| 12, 13 | STATUS_3V3, RI_3V3 | the BG95's STATUS and RI through U4 |
| 14 | TONE | the tone path (LEDC PWM) |
| 15 | LINE_EN | Q5: the line feed on |
| 16 | RELAY_DRV | Q6: the trouble relay |
| 17 | TAMPER | J8, the cabinet's tamper switch |
| 19, 20 | USB_DN, USB_DP | J6 through U7 |
| 35-38 | LED_CELL, LED_WIFI, LED_ALARM, LED_TRBL | D8-D11 |
| 39 | BTN_TEST | SW1 |

The checks beside the table (`PROCESSES.md` P16): every analog input is on ADC1, because ADC2 is
shared with Wi-Fi (ESP-IDF, "ADC Oneshot", Hardware Limitations). GPIO26 is the PSRAM's on the
N4R2 variant and is left free (datasheet v1.7, Table 3-1, note b). GPIO45 and GPIO46 are straps and
are left to their internal pull-downs (Table 4-1). GPIO3 must not float (section 4.4): R17.

### Connectors

| Ref | Part | Pins |
|---|---|---|
| J1 | METZ CONNECT RT06303HBWC (31059103), 3.5 mm, 3-way, black | 1 +24V (VFACP), 2 and 3 0V |
| J2 | METZ CONNECT RT06302HBWC (31059102), 3.5 mm, 2-way, black | 1 TIP (through F2), 2 RING |
| J3 | METZ CONNECT RT06304HBWC (31059104), 3.5 mm, 4-way, black | 1 ALM, 2 SUP, 3 TBL, 4 0V: the 3 loops' common |
| J7 | METZ CONNECT RT06303HBWC (31059103), 3.5 mm, 3-way, black | 1 NC, 2 C, 3 NO of K1 (C to NO closed while healthy) |
| J8 | METZ CONNECT RT06302HBWC (31059102), 3.5 mm, 2-way, black | 1 TAMP, 2 0V: the cabinet door's switch, closed while shut |
| J6 | GCT USB4085, through-hole | VBUS through D3 to the buck, D+/D- to the ESP32, CC1/CC2 5.1k to GND (a device) |
| J4 | Hirose U.FL | the BG95's main antenna |
| J5 | Same Sky NSIM-2-C, hinged | the BG95's USIM: VCC, RST, CLK, I/O through 22 ohm (R9-R11) |

## The call

What the dialer and Herald say to each other, with the firmware's constant for each
(`firmware/src/contactid.h`). The SIA DC-05 text was not read: the values come from 2 open
receivers (spandsp's `ademco_contactid.c`, Asterisk's `app_alarmreceiver.c`), the Zeta ZNDC fire
dialer's manual (5.2-5.3) and DMP's LT-1462, which cites DC-05-1999.09.

| Step | Who | What |
|---|---|---|
| Seize | the dialer | goes off hook: the loop current reads 0.78 V or more on GPIO5 for 20 ms (`LINE_STABLE`) |
| Dial tone | Herald | North America's 350 + 440 Hz, until the first digit |
| Dial | the dialer | the station's number in DTMF; 1.5 s of quiet ends it (`DIAL_GAP_MS`) |
| Handshake | Herald | 1400 Hz 100 ms, silence 100 ms, 2300 Hz 100 ms |
| Message | the dialer | 16 DTMF digits, 50-60 ms on and off: ACCT MT Q XYZ GG CCC S. The values' sum, 0 counted as 10, is a multiple of 15; 11-15 go as `*`, `#`, `A`, `B`, `C` |
| Kissoff | Herald | 1400 Hz for 800 ms after a good message (`KISSOFF_MS`); none after a bad one, so the dialer sends it again |

Fire panels' common event codes: 110 fire alarm, 200 fire supervisory, 300 system trouble, 301 AC
loss, 373 fire trouble, 602 periodic test (Q 1 a new event, 3 a restore).

## What proves it

```sh
workcenter design design.py --route    # the KiCad project, routed: from this folder
workcenter gates . --strict            # ERC, DRC, RATINGS, SIM, EXPORT
make -C firmware test                  # the inputs, the hook, DTMF and Contact ID on the host
```

- **The gates (v0.2).** `workcenter gates . --strict` is RED. ERC 0 errors and 0 warnings; DRC 0
  errors, 0 warnings, 0 unconnected, and every legend rule held (0 fail, 0 not judged). RATINGS:
  309 lines hold; 4 fail (U4's VCCA and the modem's MAIN_RXD on VDD_EXT's unprinted tolerance, the
  ESP32's USB pins at USB's 3.6 V) and 2 are not judged (K1's coil at 50 C; L1, once +3V3 is
  stated). SIM: 14 decks, 813 corner runs, every deck's own bound held, 27 failures, all of the
  heat rule: the parts "What is open" lists, the connectors' last unstated pin currents, and the
  least-heat floors of U1, D2, D3, Q3, Q4 and the lights that the makers' printed figures cannot
  work. `build/gates.json` holds the whole run.
- **The heat, simulated.** `sim/buck_heat.cir` (U1, 0.58 W, 75 C at 50 C ambient),
  `sim/txs_heat.cir` (U4), `sim/feed_heat.cir` (Q3 0.53 W into a shorted line, 143 C under its
  150 C; Q4), `sim/relay_heat.cir` (Q6), `sim/rectifier_heat.cir` (D2; D3 0.52 W on USB, 108 C
  under NASA's 110 C) and `sim/led_heat.cir` print each part's power; `sim/thermal.json` names
  each row. Each header sums its load from the makers' figures.
- **The route.** Tracewright joins every net but 3, drawn by hand as in v0.1: K1's C and NO
  contacts run on the front straight down to a via clear of the legend, then on In2.Cu under the
  strip to J7; CC1 runs from R15 straight down and across into J6's A5. A ground via beside 4
  pads (U5.63, C24.2, J5.SH, C13.2) is placed before the route, so no route walls them off the
  front pour. Keep-outs hold copper off every word: the front's under the mark, the terminals',
  the lights', the buttons' and the port's names; the back's under the mark, the name, the
  subtitles, the write-on boxes, each terminal group's 2 lines, each line of the installer's
  notes and the credit line.
- **The supervised inputs, simulated.** `sim/zone_short.cir`, `sim/zone_normal.cir`,
  `sim/zone_normal_wire.cir` and `sim/zone_open.cir` put a closed contact, a whole loop with and
  without 100 ohm of wire, and a cut wire on zone 1, each with 1 uA of leakage pushing toward the
  nearest threshold. The corners (`sim/corners.json`) run 0 and 50 C, every resistor at both ends
  of 1 %, the end-of-line resistor at 5 %, +3V3 at 3 %, and 32 Monte Carlo draws. The worst
  readings: a closed contact 0.151 V, a whole loop 1.555 to 1.798 V, a cut wire 3.186 V; each
  stays 0.2 V or more from the firmware's thresholds (0.6, 1.1 to 2.3, 2.7 V).
- **The hook, simulated.** `sim/loop_offhook.cir` reads 0.776 V at least with the feed's current
  25 % under its 22 mA; `sim/loop_onhook.cir` 0.040 V at most with 0.5 mA of line monitor. The
  firmware's threshold is 0.4 V.
- **The tones, simulated.** `sim/tone_out.cir` puts the PWM through its 2 poles onto the line's
  600 ohm load: 191 to 204 mV peak at 350 Hz (about -15 dBm), 132 to 153 mV at 2300 Hz, and the
  78 kHz carrier 47 dB under the 1400 Hz tone at its worst corner. The first values, 10k and 10n,
  read 28 mV: the line's load took the tone. The deck found it; the poles are 1k and 68n now.
- **The DTMF input, simulated.** `sim/dtmf_in.cir`: a gain of 0.690 to 0.699 at 697 and 1633 Hz,
  under 0.01 dB of twist, the bias at 1.584 to 1.717 V.
- **The firmware.** The host tests hold each zone and hook reading the decks measured to its
  state, play all 16 DTMF keys through the decoder, and check what ITU-T Q.24 (Table A-1) says a
  receiver takes and refuses: 0 to -25 dBm, the high tone 4 dB over and 7.5 dB under the low,
  1.5 % off frequency, 40 ms digits, noise; the high tone 6 dB over or 10 dB under, 3.5 % off,
  -40 dBm, and 23 ms bursts at every phase against the windows, refused. They parse Contact ID
  with hex checksums, and play a whole call: off hook, dial tone, the number, the handshake, a
  supervisory message through the decoder, the kissoff, a bad message that gets none.

## Parts and why

| Ref | Part | Why |
|---|---|---|
| U3 | Quectel BG95-M1 | LTE Cat M1 in an LGA module, in KiCad's library. Its document prints no junction limit, no thermal resistance and no operating ambient (only an "operating temperature"): see What is open. |
| U5 | Espressif ESP32-S3-MINI-1U | The CPU, the Wi-Fi path and USB in 1 certified module, with a u.FL for an antenna outside a metal cabinet. Operating ambient -40 to 85 C (Table 6-2). |
| U1 | TI LMR33630A | 3.8 to 36 V in, 3 A, synchronous, internal compensation: 7 parts round it. RthetaJA 42.9 C/W on JEDEC's 2s2p board. |
| L1 | Coilcraft XAL6060-103ME | 10 uH, Isat 7.6 A: the LMR33630 asks for a saturation current no less than its high-side limit, 5.05 A (9.2.2.4); v0.1's SRN6045TA-100M saturates at 4.6 A. |
| U2 | TI TLV75733P, DRV (WSON-6) | 1 A, 3.3 V. The WSON's 100.2 C/W (JEDEC 2s2p) against the SOT-23's 231.1 keeps the 0.67 V drop at 0.417 A at 78 C. |
| U4 | TI TXS0104E | 4 channels, either direction, for a UART between 1.8 V and 3.3 V. |
| Q3 | onsemi BCP53T1G (PNP, SOT-223) | The line feed's pass transistor. With R52 (330 ohm, 2 W) in its collector it dissipates at most 0.53 W into a shorted line from 28.1 V (sim/feed_heat.cir). |
| Q1, Q2, Q6 | onsemi NTR4003N | Open drains for PWRKEY and RESET_N, and the relay's driver: RDS(on) specified at VGS 2.5 V, so the ESP32's 2.64 V high turns them on. |
| Q5 | onsemi BSS138 | The line feed's switch: 50 V, for the 28.1 V across it. |
| D1 | Vishay SMAJ30A | The input's clamp: 30 V working, over the panel's 28.1 V high charge (NFS-320 manual, B.1); v0.1's SMAJ28A stood at 28 V. |
| D2, D3 | Vishay SS36 | 60 V, 3 A Schottky: 28.1 V stands across D3 when both the panel and USB feed the board, over the 70 % NASA's derating allows a 40 V part. |
| D7-D11 | Kingbright APT1608 (SGC, SURCK, SYCK) | Their sheets print the junction's limit and RthJA; the v0.1 lights named no part. |
| K1 | Omron G6K-2F-Y, 3 V coil | A small sealed DPDT relay; 33 mA at 3 V, 1 A at 30 V DC on its contacts. Its sheet prints the coil's maximum voltage at 23 C only: see What is open. |
| U6, U8 | TI TPD4E05U06 (USON-10) | 4 clamps each, 5.5 V working, with an operating free-air range (to 125 C) and RthetaJA; the ESDA6V1-5SC6 of v0.1 prints no thermal resistance. |
| U7 | TI TPD2E2U06 (SC-70) | The USB data lines' clamp, as Via's USB-C block uses it; the USBLC6-2SC6 prints no thermal resistance. |
| J1-J3, J7, J8 | METZ CONNECT RT063xxHBWC (Type 059) | Screw terminals for field wire, 6 A rated per pole, each wire entry facing the board's edge. Phoenix's catalogue refuses this machine, so v0.1's PT 1,5 could not be held by its maker's rating. |
| C1, C2 | Murata GRM32ER71H475KA88L | 4.7 uF 50 V X7R each at the buck's input; no electrolytic, whose maker's sheet could not be fetched. |
| C9 | Murata GRM32ER61A107ME20L | 100 uF 10 V X5R, the modem's bulk at VBAT_RF. |
| F1, F2 | Bourns MF-MSMF075/33X, MF-MSMF010/60X | PTC fuses of 33 V and 60 V; their hold currents at 50 C are 0.56 A and 0.07 A (thermal derating table). |
| SW1, SW2 | E-Switch TL3342F160QG | 50 mA at 12 V, -20 to 70 C. |

## What is open

- **The SIM gate's heat rule is not met by 4 parts (v0.2).** Every other fitted part is held by
  its maker's figures: see "What changed in v0.2". These are not, and no document this machine
  could fetch holds them:
  - **U3, the BG95-M1.** Quectel's Hardware Design prints no junction limit, no thermal resistance,
    and an "operating temperature" (-35 to 75 C) that names no ambient (Table 37, page 74). Its
    antenna port also feeds a load behind J4, and its SIM supply a load behind J5, so the rule's
    path for a part held by its ambient refuses it whatever row it printed. A cellular module whose
    maker prints a junction limit and RthetaJA that the radio's 1 W of heat stays under at 50 C was
    not found (Nordic's nRF9151 prints 25.5 C/W and an 85 C junction on its own 6-layer board;
    u-blox's SARA-R5 a module-to-ambient characterisation figure with no junction limit).
  - **J4, the U.FL.** No maker's document on this machine prints a rated current for its contacts
    (Hirose's catalogue was refused).
  - **Q1 and Q2.** They pull the BG95's PWRKEY and RESET_N low; Quectel prints the pin's 1.5 V
    but not the current its internal pull-up passes, so no current can be stated for them.
  - **U5, the ESP32-S3 module.** It is held by its operating ambient only while no driving pin
    reaches a load; its ADC pins reach the field loops on J3 and the line on J2 through their
    series resistors, and the rule reads an I/O pin as driving whatever the firmware sets.
- **VDD_EXT has no tolerance.** Quectel prints the BG95's VDD_EXT as 1.8 V nominal only (Table 5,
  page 28). U4's A side runs from it (Quectel's own arrangement), and U4 asks for 1.65 to 3.6 V:
  with only the bounds the document implies (1.35 to 2.09 V) ratings fails U4's VCCA and the
  modem's MAIN_RXD (its VIH max 2.0 V). A separate 1.8 V regulator was tried and taken out: its
  own +/-1.5 % does not track the modem's I/O, which then can stand over U4's VCCA.
- **USB's D+ and D-.** USB 2.0 lets a full-speed driver stand at up to 3.6 V (table 7-7); the
  ESP32-S3 module prints its pins' input range as VDD + 0.3 V (Table 6-3), 3.55 V at +3V3's least.
  Espressif prints no figure of its own for the USB pins; ratings fails the 2 pins by 50 mV.
- **The heat floors of D2, D3, Q3, Q4.** Their decks give their heat from the greatest forward and
  saturation voltages the makers print, at 3 A, 0.5 A and 10 mA; the gate asks for the voltage at
  the stated current or less to work each part's least heat, which the makers draw only as typical
  curves. These rows stay not judged.
- **D1 and D4.** Vishay prints the SMAJ's reverse current at 25 C only; the gate bounds a clamp's
  heat with its current at the junction's temperature. A clamp whose maker prints its leakage hot
  (or its operating free-air range) is the change.
- **K1's coil at 50 C.** Omron prints the G6K's maximum coil voltage (150 %) at 23 C and no curve
  against the ambient, so its coil line is not judged at the cabinet's 50 C. Omron's G6A prints
  the curve, but it is through-hole and 2 times the G6K's area, which the board's right edge and
  the back's legend do not have room for in this version.

- **Firmware.** The zone classifier, the hook, the DTMF decoder and the Contact ID call are
  written and tested on the host. The tone sequencer, the ESP32's ADC sampling, the BG95's AT
  commands, the station's protocol over LTE-M and Wi-Fi, the trouble relay's watchdog and the
  status lights are not written. Nothing has run on a board.
- **No station protocol is chosen.** Monitoring stations take events over IP in SIA DC-09 or a
  receiver's own format; which one, and its encryption, is the next decision.
- **Listings.** A communicator that a fire alarm system relies on is listed to UL 864 (or the
  local equivalent) as part of that system. This board has been through none of it: no surge
  test, no supervision timing check, no listing.
- **The line feed's on-hook voltage** is the 24 V input, about 23 V. Some dialers want more
  before they call a line good; read the panel's manual. A converter to 48 V would cover every
  dialer, and is the change for v0.2 if a panel asks for it.
- **The BG95's peak current.** The supply is sized for 2 A bursts (U1 is a 3 A buck, C9 100 uF);
  Table 38 gives the M1's peak per band, 571.8 mA at most (page 75).
- **The relay's coil polarity** follows KiCad's G6K symbol (A1 positive). The G6K is a
  polarised relay; check A1 against Omron's drawing (pin 1, coil +) before ordering.
- **USB alone runs the whole board.** On USB the buck takes up to 0.7 A from 4 V; a USB 2.0 port
  promises 0.5 A. Set-up on a laptop works with the modem off or on a port that gives 1.5 A.
- **The schematic** is wired, ERC 0 errors and 0 warnings, and laid out by `design.py`'s
  `lay_out_schematic()`: each support part beside the pin it serves. It is not arranged by hand:
  a few wires in the modem and phone-line blocks run long.
- **Not ordered.** No board has been made and no part has been priced.
- **The terminals' 3D bodies.** v0.2's METZ CONNECT RT063 terminals are drawn with KiCad's own
  bodies; this machine has no KiCad 3D library, so the pictures in `docs/` are still v0.1's.
- **3 mm of height.** The last review found the board could be 61 mm tall, not 64: the LDO
  beside the buck, the inputs, the power entry, the phone line's parts and the relay each up
  into the gaps of the lower band. It moves about 25 parts and was left for v0.2.
- **The back's notes.** Keep-outs hold copper off the mark, the name, the subtitles, the boxes
  and the terminal groups' lines. The 5 lines of notes have none: the band under them holds the
  front's ground pads, each with a via beside it (M138), and a few vias and 2 tracks cross them.
