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
<img src="docs/board-spin.gif" width="616" alt="Herald v0.2 turning: a red board with the nRF9151 modem's land, the nano SIM, the ESP32-S3 module, the status lights, the USB-C port and the screw terminals' lands along its front edge; most parts are drawn as bare pads">

| Front | Back |
|---|---|
| <img src="docs/board-3d-top.png" width="400" alt="Herald from the front: every part on this face, the flame mark and the name under the ESP32"> | <img src="docs/board-3d-bottom.png" width="400" alt="Herald from the back: the mark, the name, the installer's notes, write-on boxes for the IMEI and the serial number, and what each terminal group is"> |

| Every layer | The schematic, wired, in blocks |
|---|---|
| <img src="docs/layers.png" width="400" alt="Every layer of Herald on its own"> | <img src="docs/schematic.png" width="400" alt="Herald's schematic"> |

From `workcenter render . --strict --views schematic,3d,layers,spin --width 1600 --spin-zoom 1.1`,
with KiCad's 3D bodies in `KICAD10_3DMODEL_DIR` (Via's `site/media/README.md` says how to
fetch them) and the bodies in `models/`. These are v0.2's, drawn on 2026-12-22 by
`workcenter render . --views schematic,layers,3d --width 1600` and `--views spin --spin-zoom 1.1` on a
machine with no KiCad 3D library: 126 parts are drawn as their bare pads, and only the ESP32-S3
module, which has its body in `models/`, stands on the board (What is open).
<!-- pictures:end -->

## What changed in v0.2

v0.2 is v0.1 redone so that every fitted part's ratings and heat are held by its maker's own
figures (Via's SIM gate asks every part for its heat; `workcenter ratings` holds each pin and each
derating). The product and its spec are v0.1's; the parts that printed no figure the rules can use,
or that stood over a limit, were changed. Four changes reach what the product is, and are stated
here:

- **The modem is a Nordic nRF9151, not a Quectel BG95-M1.** Quectel prints no junction limit, no
  thermal resistance and no ambient for the BG95, so the owner's rule (a part whose maker prints no
  usable figure is swapped, not accepted) took it out. The nRF9151 is LTE-M (and NB-IoT, which the
  BG95-M1 was not) with the same nano SIM and U.FL antenna. It is a system-in-package that runs
  firmware of its own: it takes AT commands only once Nordic's Serial LTE Modem application is
  programmed into it, over SWD, through 5 pads (TP1 to TP5) in production. Its I/O runs from +3V4, so
  the UART translator (U4) and the modem's 1.8 V rail are gone. The ESP32 can reset the modem but no
  longer turn it off: the nRF9151's ENABLE must stay high while its VDD_GPIO is up (Hardware Design
  Guidelines, table 3), so PWRKEY's switch (Q1) is gone.
- **The modem's radio time is limited.** Over the long run it is connected 1 ms in 10, counted by the
  firmware (`firmware/src/radio.h`). A report starts with 3 s in hand and gets up to 30 s in 1
  connection; a fire alarm never waits for that and may run on to 97 s; an alarm after those waits up to
  30 s. A report that finds no radio time goes over Wi-Fi, or waits. Without the limit the modem would
  stand over its maker's 85 C ("The modem's heat").
- **The line feed costs the dialer about 1 V more at the panel's least input**: Q7, the switch that
  now cuts the whole feed, stands at up to 1.0 V. At 20 mA from 17 V the dialer has 5.15 V, not 6.06 V
  (sim/loop_feed.cir).
- **On USB alone the board draws up to 0.88 A**, the nRF9151's 1.3 W included; a USB 2.0 port
  promises 0.5 A. D3 is a larger rectifier (SMC) for it.

| Finding | What v0.2 does |
|---|---|
| The panel's 24 V follows its batteries, 17 to 28.1 V (NFS-320 manual, B.1), not 18 to 28 V | D2 and D3 SS34 (40 V, over NASA's 70 %) became SS36 (60 V); D3 is now a VS-30BQ060 (below) |
| Vishay prints the SMAJ's leakage at 25 C only, so no clamp's heat could be bounded at 50 C | D1 and D4 are TI TVS3300 (33 V working, 600 nA at 85 C, ambient to 125 C, 70.4 C/W); D1 moved behind D2, so a supply wired backwards never drives it forward past its 500 mA DC limit |
| The line feed's BCP53 took up to 0.76 W into a shorted line, over its 150 C junction | R52 (330 ohm, 2 W) in its collector takes 10 V of the drop: 0.53 W, 139 C (sim/feed_heat.cir), under its own 150 C but over NASA's 110 C for a bipolar, which Via's pack holds since 2026-12-21: R58 shares it now (below) |
| Q3's base drive from the panel's least input passed less than the loop's 20 mA: R19 (22k) gave it 0.63 mA, and the BCP53's least gain, 25 (page 2), 15.9 mA | R19 is 16k: 21.9 mA at least (sim/loop_feed.cir), its 49.9 mW at 28.1 V at NASA's half of its 0.1 W |
| The LMR33630 asks for an inductor that saturates above its 5.05 A current limit | L1 is a Coilcraft XAL6060-103ME (7.6 A) |
| The TLV75733P in SOT-23 ran its junction over NASA's 85 C for a regulator; at +/-1.5 % its 3.25 V least left the ESP32's USB pins (VDD + 0.3 V) under USB's 3.6 V | U2 is the adjustable TLV75901P (WSON) set to 3.43 V by R53/R54: +3V4, 3.32 to 3.54 V. The buck makes 3.6 V, not 3.8 V (+3V6; the nRF9151's VDD takes 3.0 to 5.5 V), so U2's drop and heat stay low: 0.173 W, 77.7 C at 50 C (sim/ldo_heat.cir) |
| The SIM's lines: 22 ohm resistors judged at the whole rail across them | their currents stated from ETSI TS 102 221 (class C, Tables 5.10 to 5.12, 6.4), kept in `../library/etsi/` |
| ESD arrays, PTCs, terminals, lights, switches, capacitors printed no figure or could not be fetched | TI TPD4E05U06 and TPD2E2U06, Bourns MF-MSMF, METZ CONNECT RT063, Kingbright APT1608, E-Switch TL3342, Murata ceramics (C1, C9) |
| Transistors with no gate drive specified at 2.6 V | NTR4003N (specified at VGS 2.5 V) for Q2, Q6; BSS138 for Q5 |
| Quectel prints no current for PWRKEY's pull-up, so Q1's and Q2's could not be stated | R55 and R56 between each drain and the module, while the BG95 was fitted; with the nRF9151, Q1 and R55 are gone and R56 is the 1k Nordic asks in nRESET (3.9): at most 2.83 mA through Q2 |
| Hirose's catalogue refuses this machine, so no U.FL's contact rating could be had | J4 is a Taoglas TXR.1 (RECE.20279.001E.01), U.FL compatible, 1 A per contact (page 4), on the same land (page 8) |
| K1's coil limit at 50 C was taken as unprinted | Omron's page 4 draws it: Ambient Temperature vs. Maximum Coil Voltage, 150 % up to 70 C (read with `workcenter curve`) |
| SW1 hung on GPIO39 straight: a pin that meets a switch's short has its heat set by the circuit | R57 (1k) between GPIO39 and SW1 |
| Legend: 6 texts under 0.8 mm, TIP and RING overlapping, the back's notes over vias | 0.8 mm texts, TIP and RING at 0.8 mm, keep-outs under every line of the back's notes |
| The BG95-M1 (U3): Quectel's Hardware Design V1.3 prints no junction limit, no thermal resistance and an "operating temperature" naming no ambient (Table 37, page 74); its VDD_EXT has no tolerance, so U4's VCCA and the modem's MAIN_RXD failed ratings | U3 is a Nordic nRF9151-LACA-R7: its Hardware Design Guidelines print its greatest heat (1050 mW), RThetaJA (25.5 C/W) and greatest Tj (85 C) (table 6, page 38), its Product Specification v1.1 every pin's limits (tables 61 to 63, pages 525 and 526). VDD from +3V6 (3.0 to 5.5 V), VDD_GPIO from +3V4 (1.7 to 3.6 V): U4, C15/C16 of the 1.8 V side and the modem's +1V8 are gone; ratings holds every pin. Its heat is held by its radio time (below) |
| Q3 at 139 C into a shorted line, over NASA's 110 C for a bipolar | R58 (620 ohm, 2 W) across Q3 takes VEC / 620 of the loop: Q3's heat is at most (31.8 mA)^2 x 620 / 4 = 0.157 W, 76.4 C at its worst corner (sim/feed_heat.cir, every line load from open to shorted). Q7 (MMBT3906) switches the whole feed, R58 included, from Q5, so the firmware still drops the line. The board did not grow: R58 and Q7 stand where U4 and the BG95's capacitors were |
| D3 on USB alone: 0.88 A once the modem's 1.3 W is counted, 0.66 W in the SS36, 123 C | D3 is a Vishay VS-30BQ060-M3 (SMC): 0.58 V at 3 A on 46 C/W, 97.1 C (sim/rectifier_heat.cir) |
| Not 1 ground via stood under the modem, the buck or beside the LDO: their heat had the front's pour alone | 34 ground vias in the gaps of U3's 9 ground pads (Nordic asks for "as many ground vias as possible", Hardware Design Guidelines 3.3, page 17), 4 x 3 under U1's pad (TI's least, SNVSAN3F 10.1, page 34), 4 beside U2 and none under its pad (SBVS352A 10.1, page 22) |
| The modem's heat was taken at Nordic's greatest, 1050 mW, for ever: 103.8 C, over its maker's own 85 C | The firmware holds its radio time to 1 ms in 10: 0.312 W, 65.9 C (sim/mdm_heat.cir) |
| U1's and U2's least heat and U6's clamp could not be worked with +3V6, +3V4 and SIM_VCC unstated | +3V6 and +3V4 are stated in `ratings.json` by their dividers, SIM_VCC, SIM_CLK and SIM_IO by the nRF9151's table 61; L1's peak current (1.58 A) is stated beside them, worked as ratings worked it before, since ratings stops working it once +3V6 is stated. U1, U2 and U6 are held |

Every part's facts are in `../library/facts/`, each number with its document and page, and every
document is in `../library/` with its row in `../library/sources.csv`. The heat of the switcher,
the regulator, the modem, the feed's transistors, the relay's driver, the lights and the 2
rectifiers comes from `sim/*_heat.cir`, named in `sim/thermal.json`; the clamps, the module, the
relay and the small switches are bounded or held by the gate from their facts and `ratings.json`.

## Which rating pack judges the board

`nasa-eee-inst-002` (NASA EEE-INST-002), named in `ratings.json` and `sim/thermal.json`, judges the
board, because Herald carries a fire alarm and a failure of it can hurt a person. It was also the
default before a project could name its pack; it is a choice now. Herald is a commercial product, and
Via has a pack for those, `commercial-rome-toolkit-1993-level-iii`, but that pack's own document does not
give it to this one: table D1-1 (Rome Laboratory Reliability Engineer's Toolkit, page 37) scores 3 for
"potential jeopardization of life of personnel" and at least 1 for each of its 4 other factors, 7 in
all, and Level III is for 6 or less. No pack holds its Level II. The board was run under both packs on
2026-12-22 and is GREEN under each, so the choice decides no line.

## The modem's heat

Nordic allows 85 C at the module's hottest component and prints 25.5 C/W to the air, measured on its own
6-layer board (Hardware Design Guidelines, table 6, page 38). It names no JEDEC board, so the gate takes
the figure 2 times. At the cabinet's 50 C the module may then turn 0.686 W to heat for good under
Nordic's 85 C, and 0.353 W under the pack's 68 C. Its greatest is 1.05 W. So Herald's duty was set, and
the heat worked from it:

| | |
|---|---|
| Reporting duty | A check-in with the station each 5 minutes (`RADIO_CHECKIN_MS`), and each event as it comes. In good coverage Nordic counts 1.0 s of radio for a short exchange (Product Specification v1.1, page 65, TPSM_TAU): 0.3 % |
| What the firmware allows | 1 ms connected in 10 over the long run, whatever the coverage (`firmware/src/radio.c`, held by `make -C firmware test`) |
| Connected | 435 mA for the whole of it: the greatest Nordic prints for LTE-M at 3.7 V, transmitting without a pause at 23 dBm, at 85 C into a 3:1 mismatch (Hardware Design Guidelines, table 12, page 73) |
| The rest | 45 mA, a connection at 0 dBm (Product Specification v1.1, page 65), more than it takes idle |
| Average, at +3V6's greatest 3.7187 V | 0.312 W, with nothing taken off for what the antenna sends |
| Junction at 50 C | 50 + 2 x 25.5 x 0.312 = 65.9 C, under the pack's 68 C and Nordic's 85 C |
| At the end of an alarm's 97 s | 76.4 C by Nordic's RThetaJB, 8.0 C/W, on top of the average; the board's own rise in those 97 s is not in it (What is open) |

The module also guards itself: it stops its LTE modem at a case of 90 C (Hardware Design Guidelines 2.1,
page 6).

## What is hard about it, and where each part lives

| The problem | The answer on this board |
|---|---|
| A fire panel reports by phone, and there is no phone line | J2 is the panel dialer's line. Q3 (BCP53) and Q4 (MMBT3906) feed it a current-limited loop from the 24 V input: Q4 holds 0.55-0.75 V across R18 (27 ohm), 20 to 28 mA. R22 (47 ohm) in the return reads the loop current, so the ESP32 sees the dialer go off hook. The ESP32 then plays dial tone, the handshake and the kissoff from a PWM pin through 2 RC poles (R25-R27, C26-C28), and hears the dialer's DTMF digits on an ADC pin through C29 and R28 onto a mid-rail bias. `sim/tone_out.cir` and `sim/dtmf_in.cir` hold each level at every corner. |
| DTMF without a DTMF chip | `firmware/src/dtmf.c` runs a Goertzel filter per DTMF frequency over 25.6 ms windows, 12.8 ms apart, at 8 kHz. It takes and refuses what ITU-T Q.24 (Table A-1) says a receiver must: 0 to -25 dBm, the high tone 4 dB over to 8 dB under the low one, 1.5 % off frequency but not 3.5 %, 40 ms digits but not 23 ms ones. The host tests play all 16 keys and a whole Contact ID call through it. |
| A panel that reports by relay | 3 supervised inputs on J3. Each loop ends in a 4.7k resistor across the panel's contact, so the ADC tells a closed contact, a whole loop and a cut wire apart. R32 (4.7k) pulls each loop up, R31 (100) meets the field wiring, U8 clamps it. `sim/zone_*.cir` hold every reading 200 mV or more from the firmware's thresholds at every corner. |
| The panel must know when Herald fails | K1 (Omron G6K-2F-Y) is held on while Herald is healthy. A lost supply opens it, and so does a reset: R46 holds Q6 off until the firmware drives it. The panel sees its supervisory or trouble input change. Both poles run in parallel. |
| 2 paths to the station | U3, a Nordic nRF9151 (LTE-M), with its nano SIM (J5) and antenna connector (J4). The ESP32-S3's own Wi-Fi is the second path; its antenna is on the module's u.FL. The nRF9151's GPIOs run from VDD_GPIO, here +3V4, so its UART, its ready and indicate lines and the ESP32's wake line join the 2 straight. |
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
- The antenna feed from the nRF9151's ANT (pad 35) to J4 is drawn by hand, 0.35 mm: 50 ohm over In1.Cu.
- 34 ground vias stand between the nRF9151's ground pads and 12 under the buck's, to In1.Cu and the
  back's pour. The buck's 12 are in its pad: order them filled and capped.
- TP1 to TP5, in a row under the modem, are the nRF9151's SWD pads (SWDIO, SWDCLK, nRESET, +3V4, GND)
  for the pogo fixture that programs it.

### Power

J1 takes the panel's 24 V auxiliary output, 17 to 28.1 V: it follows the panel's batteries, cut off
at 17 V and charged at up to 28.1 V (Honeywell NFS-320 manual, B.1, page 47). F1 (a PTC) and D2
(SS36) come first: D2 keeps a supply wired backwards off everything, and D1 (TI TVS3300, 33 V
working) then clamps a surge on VIN. U1 (LMR33630, 3 A, 400 kHz) makes +3V6 (3.51 to 3.72 V) for
the modem's VDD (3.0 to 5.5 V); U2 (TLV75901P, 1 A, WSON) makes +3V4 from it, 3.43 V set by R53
and R54 (3.32 to 3.54 V), which the ESP32 (3.0 to 3.6 V), its USB pins (VDD + 0.3 V against USB's
3.6 V), the modem's VDD_GPIO (1.7 to 3.6 V) and the relay's 3 V coil each take. U2 starts from +3V6,
so VDD_GPIO comes up after VDD, as Nordic asks; the 6 ms Nordic asks between them is not kept, which
leaves the modem's GPIOs undefined for those milliseconds (Hardware Design Guidelines 3.4.1): the ESP32
holds the modem in reset meanwhile. USB's 5 V reaches the buck through D3, so the board runs on a
laptop for set-up. R3 and R4 let the ESP32 read the input.

### The ESP32-S3's pins

| GPIO | Net | To |
|---|---|---|
| 0 | IO0 | the boot strap, held high by R14 |
| 1, 2, 4 | ZONE1_ADC, ZONE2_ADC, ZONE3_ADC | the 3 inputs (ADC1 channels 0, 1, 3) |
| 3 | IO3 | a strapping pin with no pull of its own, held low by R17 |
| 5 | LOOP_ADC | the off-hook sense, R23 from RING (ADC1 channel 4) |
| 6 | VSENSE | the 24 V input through R3/R4 (ADC1 channel 5) |
| 7 | DTMF_ADC | the DTMF input (ADC1 channel 6) |
| 8 | MDM_WAKE | the nRF9151's P0.12, the Serial LTE Modem's power (wake) pin |
| 9 | RESET_CTL | Q2, the nRF9151's nRESET through R56 (1k) |
| 10, 11 | ESP_TXD, ESP_RXD | the nRF9151's UART: P0.09 (RXD) and P0.08 (TXD) |
| 12, 13 | MDM_STATUS, MDM_RI | the nRF9151's P0.10 and P0.11, the Serial LTE Modem's ready and indicate lines |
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
| J4 | Taoglas TXR.1 RECE.20279.001E.01, U.FL compatible, 1 A per contact | the nRF9151's LTE antenna (ANT) |
| J5 | Same Sky NSIM-2-C, hinged | the nRF9151's SIM: SIM_1V8, RST, CLK, I/O through 22 ohm (R9-R11) |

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

- **The gates (v0.2).** `workcenter gates . --strict` is GREEN (2026-12-22, `docs/gates.md`), judged by
  the pack `nasa-eee-inst-002`. ERC and DRC: 0 errors, 0 warnings, 0 unconnected, every legend rule
  held. RATINGS: 356 lines hold, 0 fail, 0 not judged, 0 accepted. SIM: 20 decks, 1183 corner runs, 0
  failures, every fitted part judged, bounded or held. EXPORT: 7 of 7 outputs. The route is
  Tracewright's (`--router auto`).
- **The heat, simulated.** `sim/buck_heat.cir` (U1, 0.623 W, 76.7 C at 50 C ambient),
  `sim/ldo_heat.cir` (U2, 0.173 W, 77.7 C), `sim/mdm_heat.cir` (U3, 0.312 W on average at
  its reporting duty, 65.9 C), `sim/feed_heat.cir` (Q3 0.157 W at most over every line
  load from open to shorted at the greatest loop current Q4 allows, 76.4 C; Q4; Q7 33 mW, 87 C),
  `sim/relay_heat.cir` (Q6), `sim/rectifier_heat.cir` (D2 0.20 W, 72 C; D3 0.51 W on USB, 97.1 C)
  and `sim/led_heat.cir` print each part's power; `sim/thermal.json` names each row. Each header sums
  its load from the makers' figures. The rectifiers', the transistors' and the lights' least heat is
  read off the makers' curves (`workcenter curve`, each command in the facts' note). Q2 and Q5 are
  bounded by the gate from their stated currents; D1, D4, U5, U6, U7, U8 and K1 are held by their
  makers' operating ambients.
- **The rails under a load step.** `sim/load_step_u1.cir` and `sim/load_step_u2.cir` step each
  regulator's output from 1 mA to its stated load (0.93 A on +3V6, the
  modem at its 500 mA peak; 0.43 A on +3V4); each deck holds
  its rail over the greatest least supply of the parts on it (3.225 V on +3V6, the ESP32's 3.0 V on
  +3V4). Neither maker publishes a model ngspice takes; each is fitted
  to its datasheet's load-transient figure in `sim/models/` and held to its rows by
  `sim/tlv759_model.cir` and `sim/lmr33630_model.cir`. The LMR33630's figure is a scope capture
  kept as a picture, read by its pixels (`sim/models/lmr33630_fit.lib` says how).
- **The route.** Tracewright joins every net but 3, drawn by hand as in v0.1: K1's C and NO
  contacts run on the front straight down to a via clear of the legend, then on In2.Cu under the
  strip to J7; CC1 runs from R15 straight down and across into J6's A5. A ground via beside 3
  pads (U5.63, C24.2, J5.SH) is placed before the route, so no route walls them off the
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
  supervisory message through the decoder, the kissoff, a bad message that gets none. They hold the
  modem's radio time: a day of connections taken whenever they may be is 1 ms in 10 and the credit, an
  alarm goes at once after a restart, and 288 check-ins of 10 s each find their time.

## Parts and why

| Ref | Part | Why |
|---|---|---|
| U3 | Nordic nRF9151-LACA-R7 | LTE-M and NB-IoT in a 12.1 x 11.1 mm LGA SiP, in KiCad's library. Chosen over the BG95-M1, whose maker prints no figure the heat rule can use: Nordic prints its greatest heat, RThetaJA and greatest Tj (Hardware Design Guidelines, table 6), and every pin's limits (Product Specification v1.1). Its I/O runs from +3V4, so no translator; it needs Nordic's Serial LTE Modem firmware, programmed over SWD. Its heat is held by its radio time ("The modem's heat"). u-blox's SARA-R5 and LEXI-R52 sheets and Sierra Wireless's HL7800 could not be fetched (an earlier pass); Quectel's other LTE-M modules print as little as the BG95. |
| U5 | Espressif ESP32-S3-MINI-1U | The CPU, the Wi-Fi path and USB in 1 certified module, with a u.FL for an antenna outside a metal cabinet. Operating ambient -40 to 85 C (Table 6-2). |
| U1 | TI LMR33630A | 3.8 to 36 V in, 3 A, synchronous, internal compensation: 7 parts round it. RthetaJA 42.9 C/W on JEDEC's 2s2p board. |
| L1 | Coilcraft XAL6060-103ME | 10 uH, Isat 7.6 A: the LMR33630 asks for a saturation current no less than its high-side limit, 5.05 A (9.2.2.4); v0.1's SRN6045TA-100M saturates at 4.6 A. |
| U2 | TI TLV75901P, DRV (WSON-6) | 1 A, adjustable, +/-1.5 % before its resistors: set to 3.43 V, so +3V4's least (3.32 V) lets the ESP32's USB pins take USB's 3.6 V. Its RthetaJA, 80.3 C/W on a JEDEC board TI does not name, is taken 2 times: 0.168 W at 50 C gives 77 C, under NASA's 85 C (sim/ldo_heat.cir). KiCad's TLV75801PDRV symbol: the 2 share the DRV pinout. |
| Q3 | onsemi BCP53T1G (PNP, SOT-223) | The line feed's pass transistor. With R52 (330 ohm, 2 W) in its collector and R58 (620 ohm, 2 W) across it, it dissipates at most 0.157 W whatever the line's load, from 28.1 V (sim/feed_heat.cir). |
| Q7 | onsemi MMBT3906LT1G | The feed's switch, Q4's part: R60's base current and its least gain (60 at 50 mA, page 2) hold it at 1.0 V or less, 33 mW, 87 C on its 556 C/W taken 2 times. A P-channel MOSFET was tried first; ratings holds a gate by its nets' spans alone, and a gate held 0.41 x VIN under its source by a divider reads as 28.1 V against a 20 V rating. |
| Q2, Q6 | onsemi NTR4003N | The open drain for the nRF9151's nRESET (through R56, 1k, as Nordic asks, 3.9), and the relay's driver: RDS(on) specified at VGS 2.5 V, so the ESP32's 2.64 V high turns them on. |
| Q5 | onsemi BSS138 | The line feed's switch: 50 V, for the 28.1 V across it. |
| D1, D4 | TI TVS3300 (DRV) | The input's and the line's clamps: 33 V working, over the panel's 28.1 V high charge (NFS-320 manual, B.1), clamping at 40 V at most at 35 A (8/20 us). TI prints its leakage at 85 C (600 nA) and its ambient (to 125 C), so its heat is bounded; Vishay's SMAJ printed its leakage at 25 C only. TIP's clearance class is 0.2 mm, the gap TI's own package keeps. |
| D2 | Vishay SS36 | 60 V, 3 A Schottky: 0.27 A from the panel's least input, 72 C. |
| D3 | Vishay VS-30BQ060-M3 (SMC) | 60 V, 3 A Schottky: 28.1 V stands across it when the panel feeds the board, over the 70 % NASA's derating allows a 40 V part; 0.88 A on USB alone at 0.58 V on 46 C/W, 97 C. |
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

- **The modem's 65.9 C rests on firmware.** `radio.c` counts and is tested; the main loop that feeds it
  the modem's +CSCON line and lets the connection go when it says so is not written,
  and the document of that command, 3GPP TS 27.007, was not read here.
  Nordic's currents are typical values, the greatest of them taken. The board's rise during an alarm's
  97 s is not judged: no document read gives its heat capacity. Read `AT%XTEMP` on the first board at
  50 C, after an hour at 1 ms in 10 and at the end of a 97 s connection.
- **The capacitors' maker and this use.** Murata's sheets for the ceramics fitted say they are not for
  equipment whose function protects human life, and list "Disaster prevention/security equipment" among
  the uses it does not warrant without its own agreement (GRM155R71C104KA88-01A, page 10, "Limitation of
  Applications", item 8). Their ratings hold; a product for sale needs Murata's agreement, or a series
  whose sheet names this use.
- **Q5 is bounded at 107.6 C** of its 110 C: 28.1 V across it (FEED_ON's span) times R19's and R60's
  2.93 mA, on 350 C/W taken 2 times. Its channel carries that current at a few millivolts; BSS138's
  facts give no RDS(on) curve against temperature, so a deck's row could not be held to its floor.
- **The dialer's off-hook voltage.** No document read gives the DC voltage or resistance of a
  dialer off hook (the panel's UDACT manual is not kept, and DC-05 was not read): `sim/loop_feed.cir`
  shows 5.15 V left for it at 20 mA from the panel's least input (6.06 V before Q7 stood in the
  feed), and holds only that 20 mA can flow. The BCP53 prints its gain at 25 C only (page 2): the
  deck runs at that temperature, and Q3's gain at 0 C is not judged.
- **The modem's firmware and production.** The nRF9151 needs Nordic's Serial LTE Modem application
  (nRF Connect SDK) built for this board's pins (UART on P0.08 and P0.09, ready P0.10, indicate P0.11,
  power pin P0.12) and programmed through TP1 to TP5 before the board can call. Its AT commands are
  3GPP's and Nordic's (`%XTEMP`, `#X...`), not Quectel's. Neither is written.
- **No ferrite in VDD.** Nordic's schematic puts a 22 ohm ferrite (Murata BLM18SD220SN1) in VDD
  (Hardware Design Guidelines 3.1, table 1); Murata's sheet for it refused this machine, so it is
  not fitted and VDD takes +3V6 straight, with Nordic's 2 x 1u, 10u and the 100u bulk.
- **VDD_GPIO's 6 ms.** Nordic asks for VDD_GPIO at least 6 ms after VDD and ENABLE (3.4.1); +3V4
  follows +3V6 by U2's start-up only. Nordic allows it where the GPIOs' undefined states are
  tolerated: the ESP32 holds the modem in reset and its own UART lines idle meanwhile.
- **Firmware.** The zone classifier, the hook, the DTMF decoder and the Contact ID call are
  written and tested on the host. The tone sequencer, the ESP32's ADC sampling, the modem's AT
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
- **The modem's peak current.** The supply is sized for 2 A bursts (U1 is a 3 A buck, C9 100 uF);
  Nordic asks for "approximately 500 mA at 3.7 V" (Hardware Design Guidelines 5.1, page 40), and
  `sim/load_step_u1.cir` steps +3V6 by that and U2's 0.432 A, 0.93 A.
- **The relay's coil polarity** follows KiCad's G6K symbol (A1 positive). The G6K is a
  polarised relay; check A1 against Omron's drawing (pin 1, coil +) before ordering.
- **USB alone runs the whole board.** On USB the buck takes up to 0.88 A from 4 V with the modem at
  its greatest; a USB 2.0 port promises 0.5 A. Set-up on a laptop works with the modem held in reset or
  on a port that gives 1.5 A.
- **The schematic** is wired, ERC 0 errors and 0 warnings, and laid out by `design.py`'s
  `lay_out_schematic()`: each support part beside the pin it serves. It is not arranged by hand:
  a few wires in the modem and phone-line blocks run long.
- **Not ordered.** No board has been made and no part has been priced.
- **The pictures.** `docs/` holds v0.2's own renders, but 126 of its parts are drawn as bare pads:
  v0.2's METZ CONNECT RT063 terminals and its passives take KiCad's own bodies, which this machine
  does not have, and the nRF9151 has no body in `models/`. Draw them again with KiCad's 3D library in
  `KICAD10_3DMODEL_DIR` and a body for the nRF9151.
- **3 mm of height.** The last review found the board could be 61 mm tall, not 64: the LDO
  beside the buck, the inputs, the power entry, the phone line's parts and the relay each up
  into the gaps of the lower band. It moves about 25 parts and was left for v0.2.
- **The back's notes.** Keep-outs hold copper off the mark, the name, the subtitles, the boxes
  and the terminal groups' lines. The 5 lines of notes have none: the band under them holds the
  front's ground pads, each with a via beside it (M138), and a few vias and 2 tracks cross them.
