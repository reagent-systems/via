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
| The panel's 24 V follows its batteries, 17 to 28.1 V (NFS-320 manual, B.1), not 18 to 28 V | D2 and D3 SS34 (40 V, over NASA's 70 %) became SS36 (60 V) |
| Vishay prints the SMAJ's leakage at 25 C only, so no clamp's heat could be bounded at 50 C | D1 and D4 are TI TVS3300 (33 V working, 600 nA at 85 C, ambient to 125 C, 70.4 C/W); D1 moved behind D2, so a supply wired backwards never drives it forward past its 500 mA DC limit |
| The line feed's BCP53 took up to 0.76 W into a shorted line, over its 150 C junction | R52 (330 ohm, 2 W) in its collector takes 10 V of the drop: 0.53 W, 139 C (sim/feed_heat.cir), under its own 150 C but over NASA's 110 C for a bipolar, which Via's pack holds since 2026-12-21 (What is open) |
| Q3's base drive from the panel's least input passed less than the loop's 20 mA: R19 (22k) gave it 0.63 mA, and the BCP53's least gain, 25 (page 2), 15.9 mA | R19 is 16k: 21.9 mA at least (sim/loop_feed.cir), its 49.9 mW at 28.1 V at NASA's half of its 0.1 W |
| The LMR33630 asks for an inductor that saturates above its 5.05 A current limit | L1 is a Coilcraft XAL6060-103ME (7.6 A) |
| The TLV75733P in SOT-23 ran its junction over NASA's 85 C for a regulator; at +/-1.5 % its 3.25 V least left the ESP32's USB pins (VDD + 0.3 V) under USB's 3.6 V | U2 is the adjustable TLV75901P (WSON) set to 3.43 V by R53/R54: +3V4, 3.32 to 3.54 V. The buck makes 3.6 V, not 3.8 V (+3V6, the BG95-M1 takes 2.6 to 4.8 V), so U2's drop and heat stay low: 0.168 W, 77 C at 50 C (sim/ldo_heat.cir) |
| The SIM's lines: 22 ohm resistors judged at the whole rail across them | their currents stated from ETSI TS 102 221 (class C, Tables 5.10 to 5.12, 6.4), kept in `../library/etsi/` |
| ESD arrays, PTCs, terminals, lights, switches, capacitors printed no figure or could not be fetched | TI TPD4E05U06 and TPD2E2U06, Bourns MF-MSMF, METZ CONNECT RT063, Kingbright APT1608, E-Switch TL3342, Murata ceramics (C1, C9) |
| Transistors with no gate drive specified at 2.6 V | NTR4003N (specified at VGS 2.5 V) for Q1, Q2, Q6; BSS138 for Q5 |
| Quectel prints no current for PWRKEY's pull-up, so Q1's and Q2's could not be stated | R55 and R56 (100 ohm, 0603) between each drain and the module: at most 21 mA from the pin's 2.09 V greatest, and the pin still under its 0.45 V VILmax for any pull-up under 4.4 mA |
| Hirose's catalogue refuses this machine, so no U.FL's contact rating could be had | J4 is a Taoglas TXR.1 (RECE.20279.001E.01), U.FL compatible, 1 A per contact (page 4), on the same land (page 8) |
| K1's coil limit at 50 C was taken as unprinted | Omron's page 4 draws it: Ambient Temperature vs. Maximum Coil Voltage, 150 % up to 70 C (read with `workcenter curve`) |
| SW1 hung on GPIO39 straight: a pin that meets a switch's short has its heat set by the circuit | R57 (1k) between GPIO39 and SW1 |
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
| 2 paths to the station | U3, a Quectel BG95-M1 (LTE-M), with its nano SIM (J5) and antenna connector (J4). The ESP32-S3's own Wi-Fi is the second path; its antenna is on the module's u.FL. The BG95's I/O is 1.8 V: U4 (TXS0104E) carries its UART, STATUS and RI to the ESP32's +3V4. |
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
at 17 V and charged at up to 28.1 V (Honeywell NFS-320 manual, B.1, page 47). F1 (a PTC) and D2
(SS36) come first: D2 keeps a supply wired backwards off everything, and D1 (TI TVS3300, 33 V
working) then clamps a surge on VIN. U1 (LMR33630, 3 A, 400 kHz) makes +3V6 (3.51 to 3.72 V) for
the modem; U2 (TLV75901P, 1 A, WSON) makes +3V4 from it, 3.43 V set by R53 and R54 (3.32 to
3.54 V), which the ESP32 (3.0 to 3.6 V), its USB pins (VDD + 0.3 V against USB's 3.6 V) and the
relay's 3 V coil each take. The BG95 makes its own +1V8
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
| 39 | BTN_TEST | SW1, through R57 (1k) |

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
| J4 | Taoglas TXR.1 RECE.20279.001E.01, U.FL compatible, 1 A per contact | the BG95's main antenna |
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
  342 lines hold, 0 not judged, 2 fail: U4's VCCA and the modem's MAIN_RXD on VDD_EXT, which
  Quectel prints at 1.8 V nominal only (What is open). SIM (2026-12-21): 20 decks, 1067 corner
  runs, 6 failures: Q3's heat, twice (its deck's bound and the heat rule: 139.3 C over NASA's
  110 C for a bipolar), U3 (the modem, whose maker prints no figure the rule can use), and U1, U2
  and U6, which the tool cannot judge on this board as it stands (What is open). Every other
  deck's own bound holds. `build/gates.json` holds the whole run.
- **The heat, simulated.** `sim/buck_heat.cir` (U1, 0.557 W, 74 C at 50 C ambient),
  `sim/ldo_heat.cir` (U2, 0.168 W, 77 C), `sim/txs_heat.cir` (U4), `sim/feed_heat.cir` (Q3 0.53 W
  into a shorted line at the greatest loop current Q4 allows, 139.3 C, over NASA's 110 C; Q4), `sim/relay_heat.cir` (Q6),
  `sim/rectifier_heat.cir` (D2; D3 0.50 W on USB, 105 C under NASA's 110 C) and `sim/led_heat.cir`
  print each part's power; `sim/thermal.json` names each row. Each header sums its load from the
  makers' figures. The rectifiers', the transistors' and the lights' least heat is read off the
  makers' typical curves (`workcenter curve`, each command in the facts' note). Q1, Q2 and Q5 are
  bounded by the gate from their stated currents; D1, D4, U5, U7, U8 and K1 are held by their
  makers' operating ambients.
- **The rails under a load step.** `sim/load_step_u1.cir` and `sim/load_step_u2.cir` step each
  regulator's output from 1 mA to its stated load: +3V6 dips 58 mV, +3V4 61 to 63 mV, to 3.256 V
  at least, over the ESP32's 3.0 V. Neither maker publishes a model ngspice takes; each is fitted
  to its datasheet's load-transient figure in `sim/models/` and held to its rows by
  `sim/tlv759_model.cir` and `sim/lmr33630_model.cir`. The LMR33630's figure is a scope capture
  kept as a picture, read by its pixels (`sim/models/lmr33630_fit.lib` says how).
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
  of 1 %, the end-of-line resistor at 5 %, +3V4 at 3.2 %, and 32 Monte Carlo draws. The worst
  readings: a closed contact 0.157 V, a whole loop 1.612 to 1.871 V, a cut wire 3.303 V (the ADC
  reads it at its 3.1 V full scale); each stays 0.2 V or more from the firmware's thresholds (0.6,
  1.1 to 2.3, 2.7 V).
- **The line feed at the least input, simulated.** `sim/loop_feed.cir`: from the panel's least
  17 V, less D2's 0.75 V, Q3's base current through R19 (16k) is 0.87 mA at least, and the BCP53's
  least gain, 25 at VCE 2 V (BCP53T1/D page 2), carries 21.9 mA, over the loop's 20 mA. At 20 mA,
  with Q3 at that 2 V and R18, R52 and R22 at their greatest, 6.06 V is left across TIP and RING for
  the dialer: a dialer that needs more than about 300 ohm off hook gets less than 20 mA at that
  input. No document read gives a dialer's off-hook voltage (What is open).
- **The hook, simulated.** `sim/loop_offhook.cir` reads 0.776 V at least with the feed's current
  25 % under its 22 mA; `sim/loop_onhook.cir` 0.040 V at most with 0.5 mA of line monitor. The
  firmware's threshold is 0.4 V.
- **The tones, simulated.** `sim/tone_out.cir` puts the PWM through its 2 poles onto the line's
  600 ohm load: 191 to 204 mV peak at 350 Hz (about -15 dBm), 132 to 153 mV at 2300 Hz, and the
  78 kHz carrier 47 dB under the 1400 Hz tone at its worst corner. The first values, 10k and 10n,
  read 28 mV: the line's load took the tone. The deck found it; the poles are 1k and 68n now.
- **The DTMF input, simulated.** `sim/dtmf_in.cir`: a gain of 0.700 to 0.708 at 697 and 1633 Hz,
  under 0.01 dB of twist, the bias at 1.564 to 1.702 V (R29 110k over R30 100k, from +3V4).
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
| U2 | TI TLV75901P, DRV (WSON-6) | 1 A, adjustable, +/-1.5 % before its resistors: set to 3.43 V, so +3V4's least (3.32 V) lets the ESP32's USB pins take USB's 3.6 V. Its RthetaJA, 80.3 C/W on a JEDEC board TI does not name, is taken 2 times: 0.168 W at 50 C gives 77 C, under NASA's 85 C (sim/ldo_heat.cir). KiCad's TLV75801PDRV symbol: the 2 share the DRV pinout. |
| U4 | TI TXS0104E | 4 channels, either direction, for a UART between 1.8 V and +3V4. |
| Q3 | onsemi BCP53T1G (PNP, SOT-223) | The line feed's pass transistor. With R52 (330 ohm, 2 W) in its collector it dissipates at most 0.53 W into a shorted line from 28.1 V (sim/feed_heat.cir). |
| Q1, Q2, Q6 | onsemi NTR4003N | Open drains for PWRKEY and RESET_N (through R55, R56), and the relay's driver: RDS(on) specified at VGS 2.5 V, so the ESP32's 2.64 V high turns them on. |
| Q5 | onsemi BSS138 | The line feed's switch: 50 V, for the 28.1 V across it. |
| D1, D4 | TI TVS3300 (DRV) | The input's and the line's clamps: 33 V working, over the panel's 28.1 V high charge (NFS-320 manual, B.1), clamping at 40 V at most at 35 A (8/20 us). TI prints its leakage at 85 C (600 nA) and its ambient (to 125 C), so its heat is bounded; Vishay's SMAJ printed its leakage at 25 C only. TIP's clearance class is 0.2 mm, the gap TI's own package keeps. |
| D2, D3 | Vishay SS36 | 60 V, 3 A Schottky: 28.1 V stands across D3 when both the panel and USB feed the board, over the 70 % NASA's derating allows a 40 V part. |
| D7-D11 | Kingbright APT1608 (SGC, SURCK, SYCK) | Their sheets print the junction's limit and RthJA; the v0.1 lights named no part. |
| K1 | Omron G6K-2F-Y, 3 V coil | A small sealed DPDT relay; 33 mA at 3 V, 1 A at 30 V DC on its contacts. Its coil's 4.5 V greatest holds to 70 C (Engineering Data, page 4, read with `workcenter curve`); +3V4 puts 3.54 V on it at most. |
| U6, U8 | TI TPD4E05U06 (USON-10) | 4 clamps each, 5.5 V working, with an operating free-air range (to 125 C) and RthetaJA; the ESDA6V1-5SC6 of v0.1 prints no thermal resistance. |
| U7 | TI TPD2E2U06 (SC-70) | The USB data lines' clamp, as Via's USB-C block uses it; the USBLC6-2SC6 prints no thermal resistance. |
| J1-J3, J7, J8 | METZ CONNECT RT063xxHBWC (Type 059) | Screw terminals for field wire, 6 A rated per pole, each wire entry facing the board's edge. Phoenix's catalogue refuses this machine, so v0.1's PT 1,5 could not be held by its maker's rating. |
| C1, C2 | Murata GRM32ER71H475KA88L | 4.7 uF 50 V X7R each at the buck's input; no electrolytic, whose maker's sheet could not be fetched. |
| C9 | Murata GRM32ER61A107ME20L | 100 uF 10 V X5R, the modem's bulk at VBAT_RF. |
| F1, F2 | Bourns MF-MSMF075/33X, MF-MSMF010/60X | PTC fuses of 33 V and 60 V; their hold currents at 50 C are 0.56 A and 0.07 A (thermal derating table). |
| SW1, SW2 | E-Switch TL3342F160QG | 50 mA at 12 V, -20 to 70 C. |

## What is open

- **Q3's heat into a shorted line.** Since 2026-12-21 Via's NASA pack holds a bipolar's junction to
  section S1's transistor table (the type All, note 2): 110 C for the BCP53's 150 C. Into a shorted
  line from 28.1 V at the greatest loop current Q4 allows, 31.8 mA, Q3 takes 0.53 W, 139.3 C on its
  83.3 C/W taken 2 times (`sim/feed_heat.cir`); it needs 0.36 W or less. More resistance in its
  collector cannot do it alone: 0.36 W takes R52 at 560 ohm, which leaves about 1.4 V for the dialer
  at 20 mA from the panel's least 17 V (`sim/loop_feed.cir`'s sum with R52 at 560). The fix is a
  circuit: a pre-regulator that takes the top of a high input (an emitter follower held near 20 V
  by a zener) shares the short's heat between 2 transistors and costs the dialer about 2 V at 17 V,
  but its SOT-223 needs room the phone line's corner does not have; it goes with the board's
  re-layout (the 3 mm of height below). Not fixed in v0.2.
- **The dialer's off-hook voltage.** No document read gives the DC voltage or resistance of a
  dialer off hook (the panel's UDACT manual is not kept, and DC-05 was not read): `sim/loop_feed.cir`
  shows 6.06 V left for it at 20 mA from the panel's least input, and holds only that 20 mA can
  flow. The BCP53 prints its gain at 25 C only (page 2): the deck runs at that temperature, and
  Q3's gain at 0 C is not judged.

- **U3, the BG95-M1: the owner's decision.** Quectel's Hardware Design prints no junction limit,
  no thermal resistance, and an "operating temperature" (-35 to 75 C) that names no ambient (Table
  37, page 74), so the SIM gate can neither judge, bound nor hold the modem by its maker's figures.
  No LTE-M module was found whose maker prints a figure the rule can use on this machine: Nordic's
  nRF9151 prints its RthetaJA (25.5 C/W) and an 85 C limit on its own 6-layer board, not a JEDEC
  one; u-blox's SARA-R5 and R52 sheets and Sierra Wireless's HL7800 specification could not be
  fetched (u-blox's server answers 404, Sierra's wants a login). Settling it takes the owner's
  entry in `sim/thermal.json` `accepted`, or a modem whose maker prints its operating ambient as an
  ambient (then held as U5 is) or a junction limit with a JEDEC RthetaJA.
- **VDD_EXT has no tolerance.** Quectel prints the BG95's VDD_EXT as 1.8 V nominal only (Table 5,
  page 28). U4's A side runs from it (Quectel's own arrangement), and U4 asks for 1.65 to 3.6 V:
  with only the bounds the document implies (1.35 to 2.09 V) ratings fails U4's VCCA and the
  modem's MAIN_RXD (its VIH max 2.0 V). A separate 1.8 V regulator does not help: its own
  +/-1.5 % does not track the modem's I/O. This goes with the modem: a modem whose maker prints its
  I/O rail's tolerance settles it.
- **U1, U2 and U6: the tool cannot judge them as the board stands.** Each needs a regulated rail's
  span stated in `ratings.json` (+3V6 for U1's least heat, the TLV759P's set output for U2's,
  SIM_VCC for U6's clamp on the SIM's supply), and a span stated on a regulated net makes ratings
  read it as a second source and leave L1's peak current not judged. Ratings holds each of those
  rails by the parts' own facts (+3V6 3.51 to 3.72 V, +3V4 3.32 to 3.54 V, SIM_VCC 1.7 to 1.9 V);
  the heat floors and the clamp path read only `ratings.json`. Each deck's measure is above the
  least heat the floor would ask: U1 0.557 W, U2 0.168 W (the drop from 3.719 to 3.319 V at
  0.421 A), and U6's leakage, 10 uA at 5.5 V, is under 20 uW on SIM_VCC's 1.9 V.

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
- **USB alone runs the whole board.** On USB the buck takes up to 0.67 A from 4 V; a USB 2.0 port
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
