# Rosetta v0.4: a wireless universal controller with a screen, light rings, turbo and a fast-charged cell

> The current version of the [universal-controller series](../README.md), started as a copy of [`../v0.3/`](../v0.3/). The earlier versions are the sibling folders, [`../v0.1/`](../v0.1/) to [`../v0.3/`](../v0.3/).

One controller for a PS4, a PS5, an Xbox, a Switch, or anything over Bluetooth. A 5-position
knob where an Xbox 360 pad has its guide button picks the console. The controller drops off the
bus while the knob turns and comes back as the chosen console's own controller.

v0.2 laid the board out as an Xbox 360 controller's main board. v0.3 makes the software run more of
the controller and makes the controller wireless:

- **A screen.** DS1, a 0.91 in 128 x 32 OLED, sits under the dip between the horns. It shows the
  console the knob chose, the cell's charge, and each button's turbo setting.
- **A light ring round each stick.** 8 RGB LEDs circle each Hall stick, and the firmware draws
  patterns round them: the mode's colour, the stick's direction, the charge. Each colour of each
  LED is 1 output of a 24-channel PWM driver (TI TLC5947), 1 driver a ring.
- **Turbo from 2 back buttons.** SW19 and SW20 set any button to repeat in 1 of 4 fixed patterns:
  rapid, staggered, burst or pulsed.
- **A cell, charged over USB-C.** A BQ25895 charges a 1S Li-ion cell at up to 1.5 A, taking up to
  1.46 A from USB. An STC3115 gas gauge counts the charge, and a TPS63000 buck-boost makes 3.46 V
  from the cell down to its end.
- **USB-C data with a flat cell.** The charger's power path runs the controller from the cable
  alone, cell flat or missing, and J1's data lines go to the RP2040. Plugged in, it is a wired
  controller.

This folder is a whole KiCad 10 project made with Via: `design.py` is the board, and the
`.kicad_*` files beside it are what `workcenter design` writes from it.

## What it must do

Rosetta is a game controller played and charged indoors, in rooms from 0 to 40 C: that is the
ambient every part is held to (`ratings.json`, `sim/corners.json`; the designer's decision of
2026-12-20). The cell is a 1S Li-ion of 3000 mAh or more with its own protection board, which opens
at 3.0 V or above, and a 10k NTC (B 3435) on a 3-wire lead.

The rating pack `commercial-rome-toolkit-1993-level-iii` judges the board, because Rosetta is a consumer
product of standard parts that is easy to repair and whose failure hurts nobody; before 2026-12-22 the
default, `nasa-eee-inst-002`, a derating standard for flight hardware, judged it.

## What changed in v0.4

v0.4 holds every fitted part to its maker's ratings and to its heat (`workcenter ratings`, the SIM
gate's thermal rule). The product does what v0.3 did, and drops no function; these parts changed to
get there. A user meets 2 changes. The rumble motors' starting current is cut to 0.29 A typical each, from
v0.3's 0.40 A (R50 and R51, the DRV8833's chop limit), so a motor that draws more than that at its
start spins up more slowly. And the gauge is ST's STC3115 in place of TI's BQ27441, so the
firmware reads the charge from ST's registers (address 0x70) and is told the cell's capacity in ST's
form, not TI's.

| What | v0.3 | v0.4 | Why |
|---|---|---|---|
| The buttons' pull-ups | RN1-RN4, 4 packs of 4 | R56-R71, 16 single 0603s | A pack of 4 resistors in 1 body has no ratings line that holds its power. |
| The IMU, U5 | ST LSM6DSL | Bosch BMI160, SDO through R52 to GND (0x68) | ST prints its range as "Top" and no thermal figure; Bosch prints the operating ambient, TA -40 to 85 C (BST-BMI160-DS000, page 7). |
| The screen, DS1 | East Rising ER-OLEDM0.91-1 | Midas MDOB128032GV-WI | East Rising refused its data sheet (HTTP 403); Midas's module has the same 4 pins in the same row (its drawing, page 4) and fits KiCad's ER footprint. |
| The light rings, D2-D22 and their drivers | 21 Worldsemi WS2812B-2020 on VSYS, in 1 chain from U14 (74AHCT1G125), a 100 nF capacitor at each knob LED and 1 for 2 stick LEDs (C42-C46, C55-C62) | 21 Vishay VLMRGB1500 (1 x 1 mm, common anode) on VSYS, each colour sunk by 1 output of a TI TLC5947: U14 the knob's 5, U18 the left ring's 8, U19 the right ring's 8; R74-R76 (10k) set 4.9 mA an output; C41-C43 on the drivers' VCC; R49 (10k to +3V3) holds the latch line high in reset | The WS2812B-2020's VDD works from 3.7 to 5.3 V, and VSYS falls to 2.9 V on the cell alone: 21 LEDs out of their supply range. Worldsemi prints no thermal figure and no ambient ("Operation junction temperature, Topt"), and no addressable LED found prints an ambient by name. Vishay prints Tamb -40 to 85 C and a derating curve (document 80510, pages 2 and 4); TI prints the TLC5947's RthetaJA (SBVS114B, page 5); a sink takes the LED's drop at any VSYS. The 3 drivers are 1 chain on the ADC's SPI lines, latched by GPIO15 (v0.3's LED_DATA, now LED_LAT). |
| The buck-boost, U12 | TPS63001 (fixed 3.3 V), 1.5 uH (Coilcraft LPS4018) | TPS63000 with R72 (1M) and R73 (169k), 2.2 uH (Coilcraft XAL4020) | TI prints no accuracy of the TPS63001's output; the TPS63000's feedback is 495 to 505 mV (SLVS520C, page 5). +3V3 is 3.42 to 3.50 V with R72 and R73 of 0.1 % (the row below), so a USB line's 3.6 V stays within IOVDD + 0.3 V of the RP2040. 2.2 uH is TI's typical application's. L2 peaks at 1.07 A, and the pack holds a coil to 0.60 of the current that heats it (table D1-2, page 39): the LPS4018 of 2.2 uH, 1.5 A, was over, the XAL4020, 4.0 A, is not. |
| The motor driver, U6 | DRV8833PW (TSSOP) | DRV8833PWP (PowerPAD) | 2 stalled motors heat it by 0.32 W at v0.3's chop limit, 0.18 W at v0.4's; the PW's RthetaJA is 103.1 C/W, the PWP's 40.5 (SLVSAR1E, page 5). |
| The charger, U11 | 2.96 A in (R12 120 ohm), 2.5 A of charge | 1.46 A in (R12 270 ohm), 1.536 A of charge | The BQ25895's RthetaJA, 31.8 C/W on no named board (taken 2 times), allows 1.34 W to the pack's 125 C at 40 C; 1.46 A in at 91 %, the least efficiency TI prints at 5 V, is 0.72 W, and the BATFET adds 0.28 W while the cell is at its least (`sim/heat.cir`). |
| The system's least voltage on USB, set in U11 | 3.5 V, the chip's default | 3.0 V (`firmware/src/charger.c`, REG03) | While the cell stands under it, U11's BATFET drops the difference at the whole 1.536 A of charge: 1 W more in the chip from 3.65 V to a cell at 2.97 V, which the SIM gate's rule puts at 152 C; 0.28 W from 3.15 V, 104 C. |
| C6, on REGN | 4.7 uF 10 V 0603 | 4.7 uF 25 V 0805 | REGN reaches 6.4 V (SLUSC88C, page 10): 0.64 of 10 V, over the pack's 0.60. |
| The motors' chop limit, R50 and R51 | 0.5 ohm: 0.40 A typical, 0.485 A at most | 0.68 ohm: 0.29 A typical, 0.357 A at most | On the cell alone the system took up to 2.26 A, 0.75 of the 3 A J9's contacts are rated at; the pack holds a contact to 0.70 (table D1-2, page 38). With 0.68 ohm it takes 2.01 A, 0.67. |
| The fuel gauge, U17, and its sense resistor R14 | TI BQ27441-G1, R14 in the cell's return | ST STC3115 (DFN10, `footprints/make_footprints.py` from ST's figure 20), R14 in the cell's return; R53 (10k) holds BATD/CD low, R77 (10k) pulls RSTIO up, C52 1 uF on VCC | TI prints neither the BQ27441's junction limit nor its supply current's maximum (SLUSBH1C, 8.1 and 8.5, pages 5 and 6), and its VDD is a regulator's output, so the SIM gate could neither bound it nor hold it by its ambient; the other TI gauges print the same tables, and ADI's (LTC2942, MAX17048) were not to be had (analog.com closed the connection). ST prints the STC3115's operating free-air range, -40 to 85 C, and ICC 100 uA at most, with no regulator inside (DocID023755 Rev 9, tables 3 and 4, pages 6 and 7). It counts through a sense resistor between its GND and CG, in the cell's return (figure 4, page 10): 2.01 A in R14 makes 20 mV, inside CG's +-40 mV. |
| U12's divider, R72 and R73 | 1M and 169k, 1 % | 1M (0805) and 169k, 0.1 % (Vishay TNPW e3) | +3V3 is 3.42 to 3.50 V, not 3.37 to 3.55 V: a step of its load from 0.2 A to 0.735 A lifts it 79 mV as the load steps back (`sim/load_step_u12.cir`), which took the 1 % divider's greatest to 3.63 V, past the ESP32's 3.6 V. The least still keeps the debug host's 3.63 V and a USB line's 3.6 V within IOVDD + 0.3 V of the RP2040. Vishay's TNPW0603 ends at 332k, so R72 is an 0805 (document 28758, page 1). |
| The cell connector, J9 | JST PH (2 A) | JST XH, S3B-XH-SM4-TB (3 A) | On the cell alone the system takes up to 2.01 A. |
| The small buttons and BOOTSEL | C&K PTS810 | E-Switch TL3305AF160QG | C&K's data sheet could not be had (HTTP 403); E-Switch serves its own. |
| The project's own footprints: the sticks', the LEDs', the gauge's | no designator on F.Fab | `${REFERENCE}` on F.Fab | The EXPORT gate's assembly drawing left SL, SR, the 21 LEDs and U17 out. |
| The bumpers, SW10 and SW11 | C&K PTS645 | Omron B3F-3150, side-operated | As above; the plunger's face stands at the horn's edge as before. The trigger sensors moved 4 mm outward to make room. |

What v0.4 could not finish is under "What is open".

<!-- pictures:begin -->
The pictures below are v0.3's, copied with the folder: on the machine that made v0.4, `workcenter
pictures v0.4` stopped on its strict render, "159 parts drawn without a 3D body", for want of
KiCad's 3D library (`KICAD10_3DMODEL_DIR`). v0.4 moved and changed the parts "What changed in v0.4"
names; draw them again where the library is.

| Turning, the front up | Turning, the back up |
|---|---|
| <img src="docs/board-spin.gif" width="400" alt="Rosetta v0.3 turning with its front up: 2 thumbsticks in their LED rings, the OLED under the dip, the D-pad, A/B/X/Y and the knob"> | <img src="docs/board-spin-bottom.gif" width="400" alt="Rosetta v0.3 turning with its back up: the RP2040, the ESP32, the charger, the gauge, the turbo buttons by the grips"> |

| Front | Back |
|---|---|
| <img src="docs/board-3d-top.png" width="400" alt="Rosetta v0.3 from the front in 3D"> | <img src="docs/board-3d-bottom.png" width="400" alt="Rosetta v0.3 from the back in 3D: the electronics, the turbo buttons by the grips, the battery connector"> |
| <img src="docs/board-top.png" width="400" alt="Rosetta v0.3's front, flat: its copper, pads and silkscreen"> | <img src="docs/board-bottom.png" width="400" alt="Rosetta v0.3's back, flat: its copper, pads and silkscreen"> |

<img src="docs/board-3d-iso.png" width="616" alt="Rosetta v0.3 from above at an angle">

### The 6 copper layers, from the front down

| | |
|---|---|
| <img src="docs/layers/rosetta-F-Cu.png" width="400" alt="Rosetta v0.3, F.Cu, the front: the sticks' rings, the buttons, the knob's ring, the USB ports' pins"><br>F.Cu | <img src="docs/layers/rosetta-In1-Cu.png" width="400" alt="Rosetta v0.3, In1.Cu, a whole GND plane: only the holes and the vias that pass through it"><br>In1.Cu |
| <img src="docs/layers/rosetta-In2-Cu.png" width="400" alt="Rosetta v0.3, In2.Cu, signal: the RP2040's buses fanning out, the RP2040's 1.1 V core supply"><br>In2.Cu | <img src="docs/layers/rosetta-In3-Cu.png" width="400" alt="Rosetta v0.3, In3.Cu, signal: the long runs from grip to grip, and the right ring's link under its stick"><br>In3.Cu |
| <img src="docs/layers/rosetta-In4-Cu.png" width="400" alt="Rosetta v0.3, In4.Cu, signal: runs from the horns down to the tab, across In3's"><br>In4.Cu | <img src="docs/layers/rosetta-B-Cu.png" width="400" alt="Rosetta v0.3, B.Cu, the back: the RP2040, the ESP32, the charger, the gauge, the buck-boost and their power tracks"><br>B.Cu |

### The other layers

| | |
|---|---|
| <img src="docs/layers/rosetta-F-Silkscreen.png" width="400" alt="Rosetta v0.3, F.Silkscreen: the buttons' names, the modes round the knob"><br>F.Silkscreen | <img src="docs/layers/rosetta-B-Silkscreen.png" width="400" alt="Rosetta v0.3, B.Silkscreen: the back's part outlines"><br>B.Silkscreen |
| <img src="docs/layers/rosetta-F-Mask.png" width="400" alt="Rosetta v0.3, F.Mask: the openings over the front's pads"><br>F.Mask | <img src="docs/layers/rosetta-B-Mask.png" width="400" alt="Rosetta v0.3, B.Mask: the openings over the back's pads"><br>B.Mask |
| <img src="docs/layers/rosetta-F-Paste.png" width="400" alt="Rosetta v0.3, F.Paste: the stencil for the front's SMD pads"><br>F.Paste | <img src="docs/layers/rosetta-B-Paste.png" width="400" alt="Rosetta v0.3, B.Paste: the stencil for the back's SMD pads"><br>B.Paste |
| <img src="docs/layers/rosetta-F-Courtyard.png" width="400" alt="Rosetta v0.3, F.Courtyard: the room each front part keeps"><br>F.Courtyard | <img src="docs/layers/rosetta-B-Courtyard.png" width="400" alt="Rosetta v0.3, B.Courtyard: the room each back part keeps"><br>B.Courtyard |
| <img src="docs/layers/rosetta-F-Fab.png" width="400" alt="Rosetta v0.3, F.Fab: the front parts' bodies as their makers draw them"><br>F.Fab | <img src="docs/layers/rosetta-B-Fab.png" width="400" alt="Rosetta v0.3, B.Fab: the back parts' bodies"><br>B.Fab |
| <img src="docs/layers/rosetta-Edge-Cuts.png" width="400" alt="Rosetta v0.3, Edge.Cuts: the outline, its horns, dip, grips and tab"><br>Edge.Cuts | |

| Every layer on 1 sheet | The schematic, wired, in blocks |
|---|---|
| <img src="docs/layers.png" width="400" alt="Every layer of Rosetta v0.3 on 1 sheet"> | <img src="docs/schematic.png" width="400" alt="Rosetta v0.3's schematic"> |

From `workcenter pictures v0.3` (from `examples/universal-controller/`), which draws what
`pictures.json` names: the stills, every layer into `docs/layers/`, and the 2 turning GIFs.
`workcenter pictures v0.3 --frames 4` checked each GIF's framing first. It needs KiCad's 3D
bodies in `KICAD10_3DMODEL_DIR` (Via's `site/media/README.md` says how to fetch them)
and the bodies in `models/`.
<!-- pictures:end -->

## What is hard about it, and where each part lives

| The problem | The answer on this board |
|---|---|
| Thumbsticks on the board, with no drift | SL and SR take ALPS RKJXV122400R sticks, the stick of PlayStation and Xbox pads, or a Hall-effect drop-in in the same holes. KiCad has no footprint for it: `footprints/make_footprints.py` writes one from the catalog's mounting-hole drawing, and the drawing's "prohibited wiring area" under each stick is a keep-out on the front. |
| A ring of light round a stick whose body is a rectangle | Each ring is 8 VLMRGB1500s on a 15 mm circle, the first at 22.5 degrees, so each LED sits between the stick's 4 directions, where the stick's 20 x 23 mm body leaves room. The right stick moved 3 mm down from v0.2's place so its ring clears Home and Capture. Each ring has its own TLC5947 on the back beside it (U18 left, U19 right, U14 the knob's); the 3 share ADC_MOSI and ADC_SCK with the MCP3208, which ignores them while ADC_CS is high, and 1 pulse on LED_LAT latches all 63 colours at once (XLAT) and restarts the PWM (BLANK). |
| A screen in a board with no spare face | DS1's module lies under the dip with its 4 pins in a column at its right end. Its I2C shares I2C0 with the IMU, the charger and the gauge: 0x3C, 0x68, 0x6A and 0x70. The BMI160's SDO goes to GND through R52 for 0x68. |
| Turbo that a console sees | The firmware's `turbo.c` repeats a held button at 5, 8, 10 or 20 presses a second. Every console polls its controller at least every 8 ms; the fastest press is 25 ms down and 25 ms up, so each one is seen. The timing is fixed and regular, so the same hold gives the same presses every time. |
| Charging from USB-C at only 5 V, cool enough | U11 (BQ25895) takes up to 1.45 A (the firmware's IINLIM), capped at 1.46 A by R12 (270 ohms on ILIM, KILIM's greatest over R12's least), and its input current optimizer finds what the source can give without its voltage sagging. 1.46 A at 91 % is 0.72 W of heat, and its BATFET's drop to a cell at 2.97 V 0.28 W more: 1.00 W of the 1.34 W its RthetaJA allows at 40 C to the pack's 125 C. Its high-voltage modes (HVDCP and MaxCharge) stay off: VBUS also feeds the auth donor on J2, which takes 5 V only. D+ and D- are not wired to the charger, and the firmware clears both enables at boot. |
| A cell that may be flat | U11's power path holds VSYS at 3.5 V or more from VBUS whatever the cell does, so the RP2040 starts on the cable alone and enumerates on J1 as a wired controller while the cell charges. |
| 3.3 V from a cell that ends below 3.3 V | U12 (TPS63000, set to 3.46 V by R72 and R73) bucks or boosts as the cell needs, from 4.42 V down to the cell's end. v0.2's linear regulator dropped out near the end of the cell. |
| Knowing the charge | U17 (ST STC3115) counts the current through R14 (10 milliohms, in the cell's return, between the cell's negative and GND), measures the cell's voltage on its VIN, and reports the charge in percent over I2C (ST's OptimGauge: the voltage and the count together). J9 brings the cell's thermistor to U11's TS pin, so the charger stops outside 0-60 C. |
| A PS4, a PS5 and an Xbox talk only to a licensed controller | J2 is a USB host port for a licensed donor. The RP2040 runs a second USB port in software (PIO-USB, GPIO16 and GPIO17) and relays the console's challenge to the donor. U13 switches the donor's 5 V. |
| Bluetooth Classic and BLE | U3, an ESP32-WROOM-32E on the RP2040's UART, on the back. Its antenna hangs past the dip between the shoulder horns. |
| Triggers, rumble, gyro, 16 buttons, 2 paddles | DRV5055 Hall sensors under the triggers, a DRV8833 (PowerPAD) for 2 motors, a BMI160, 2 74HC165s with a 10k pull-up on each input. |

## The board

- Outline: the 360's main-board silhouette, 148 x 82 mm, as v0.2's: 2 shoulder horns, a dip
  between them, the shoulders, the grips and a tab at the bottom that both USB-C ports open
  through.
- 6 layers, 1.6 mm: F.Cu signal, In1.Cu a whole GND plane, In2.Cu to In4.Cu signal, B.Cu signal.
- 4 M2.5 holes for the shell (H1-H4).
- The front: the sticks and their rings, the screen, the D-pad, A/B/X/Y, the knob and its ring,
  View, Menu, Home, Capture, the bumpers, the trigger sensors, the USB ports, the rumble
  connectors. The back: the RP2040, its flash, the ESP32, the ADC, the IMU, the shift registers,
  the motor driver, the charger, the gauge, the buck-boost, the battery connector, the 2 paddles
  and the 2 turbo buttons.

### Power

J1's VBUS feeds U11 (BQ25895), a switch-mode charger with a power path: L1 (1 uH) is its
inductor, VSYS its output. VSYS feeds the rumble driver, the 21 LEDs' anodes (their 63 cathodes sink
into U14, U18 and U19, 4.9 mA each),
and U12 (TPS63000, with L2, 2.2 uH, and its divider R72 and R73), which makes +3V3 for everything
else. U11 charges the cell on J9 from its BAT pins; the cell's return runs through R14 to GND. R13
and R15 bias the cell's 10k NTC on TS as TI's BQ2589x EVM does for a 103AT. U17 measures the cell's
current across R14 (CG on the cell's side, CELL_N) and its voltage on BAT. R54 and R55 halve VSYS for
the ADC.

### The RP2040's pins

| GPIO | Net | To |
|---|---|---|
| 0, 1 | ESP_RXD, ESP_TXD | U3 UART0 |
| 2, 3 | ESP_EN, ESP_IO0 | U3 reset and boot strap (R20, R21) |
| 4, 5 | I2C0 | U5, U11, U17, DS1 (R26, R27, 2.2k: 100 kHz, Standard-mode, up to 400 pF, sim/i2c_rise.cir) |
| 6, 7 | TURBO_A, TURBO_B | SW19, SW20 on the back |
| 8-11 | ADC_MISO, ADC_CS, ADC_SCK, ADC_MOSI | U4 (SPI1); R22 holds CS high in reset. SCK and MOSI also clock the LED drivers' chain, U14, U18, U19 (SIN, SCLK) |
| 12, 13, 14 | SR_PL, SR_CLK, SR_Q | U7, U8 (R47, R48) |
| 15 | LED_LAT | XLAT and BLANK of U14, U18 and U19: a pulse latches the 864 bits shifted in and restarts the PWM; R49 (10k to +3V3) keeps the rings dark until the firmware has written them (SBVS114B, page 16) |
| 16, 17 | PIO_D+, PIO_D- | J2 (R7-R10) |
| 18, 19 | HOST_EN, FAULT_N | U13 enable (R11); U13's and U6's faults (R24) |
| 20-23 | RUMBLE_L_A/B, RUMBLE_R_A/B | U6 inputs, PWM slices 2 and 3 |
| 24 | MOT_SLEEP | U6 nSLEEP (R23) |
| 25 | IMU_INT | U5 INT1 |
| 26 | CHG_INT | U11 INT, open-drain |
| 27, 28 | PADDLE_L, PADDLE_R | SW15, SW16 |
| 29 | CHG_STAT | U11 STAT, open-drain |

The ADC's channels: 0-3 the sticks' X and Y, 4 and 5 the triggers, 6 the knob, 7 VSYS halved.

### What plugs in

| Ref | Part | Pins |
|---|---|---|
| SL, SR | ALPS RKJXV122400R or a Hall drop-in | A1 +3V3, A2 X, A3 GND; B1 +3V3, B2 Y, B3 GND; a the click, d GND |
| J1 | USB-C (GCT USB4085) to the console or a charger | a device: CC1/CC2 5.1k to GND |
| J2 | USB-C to the auth donor | a source: CC1/CC2 56k to VBUS_HOST |
| J7, J8 | JST SH 2-way, the rumble motors | 1 MOT+, 2 MOT- |
| J9 | JST XH 3-way (S3B-XH-SM4-TB), on the back, a 1S Li-ion cell with a 10k (103AT) thermistor | 1 the cell's +, 2 the thermistor, 3 the cell's - |
| J10 | JST SH 3-way, on the back, Raspberry Pi's debug connector | SWCLK, GND, SWDIO |

The cell: 1S Li-ion, 3000 mAh or more (the firmware charges at 1.536 A), with its own protection
board, which opens at 3.0 V or above, and a 10k NTC, B 3435 (a 103AT), on a 3-wire XH lead.

## The firmware

`firmware/` holds the parts of the firmware that decide things, each with host tests
(`make -C firmware test`):

| File | What it decides |
|---|---|
| `src/mode.c` | The knob: an ADC reading to a console, and when to drop off the bus and come back. v0.1's, unchanged. |
| `src/turbo.c` | Turbo: whether a held button reads pressed at a given millisecond, in each pattern. The back buttons step a button's pattern (TURBO_A held) and its rate (TURBO_B held). |
| `src/charger.c` | The BQ25895's setup at boot: the watchdog off (else it goes back to its defaults, HVDCP on, 40 s after the last write), HVDCP and MaxCharge off, the input current optimizer on, 1.45 A asked for at the input, 3.0 V the system's least voltage and 1.536 A of charge. Its comments name each field's place in TI's register map. |

The turbo patterns:

| Pattern | While the button is held |
|---|---|
| RAPID | pressed for half a period, released for half, from the moment of the press |
| STAGGER | RAPID, half a period late: on 2 buttons, 1 RAPID and 1 STAGGER take turns |
| BURST | a group of presses (3 unless set), then released until the button is let go |
| PULSE | a group of presses, a gap (250 ms unless set), and again |

Letting go of a button reads released at once in every pattern. The patterns are fixed and
regular by design; this board makes no attempt to hide turbo from a game or a console.

## What proves it

```sh
workcenter design design.py --route --router auto    # from this folder
python3 footprints/make_footprints.py       # the stick's, the LED's and the STC3115's footprints, and KiCad's 2 with their edge silk out
workcenter ratings .
workcenter gates . --strict
make -C firmware test
python3 models/make_models.py               # the bodies KiCad's 3D library lacks
```

### The load steps of U11 and U12

The SIM gate asks a load-step deck of each regulator. Neither runs on its maker's model:

- **U12, TPS63000.** TI's TPS63000_TRANS (SLIM104, kept in `library/ti/`) loads in ngspice only with
  gear integration and a 20 ns step; a 3 ms load step from 2.9 V ran more than 10 minutes and still
  stopped on others (timestep too small), so no corner of a deck that includes it would finish.
  `sim/models/tps63000_fit.lib` is the project's own model, fitted to SLVS520C: its feedback held at
  VFB (495 to 505 mV, page 5) by an integrator, so the output is VFB x (1 + R72 / R73) at rest, and
  an output resistance of 0.16 ohm read from Figure 15 (page 14: 64 mV for 200 to 600 mA at 3 V in),
  whose scope capture was read by its pixels (the library file says how). `sim/tps63000_model.cir`
  holds the fit to the figure with `warn` bounds; `sim/load_step_u12.cir` steps +3V3 from 0.2 A to
  its 0.735 A and holds it between the ESP32's 3.0 V and 3.6 V at every corner of VFB and the
  divider: 3.34 V to 3.58 V.
- **U11, BQ25895.** TI publishes no model. With the system past what the input gives, or on the
  cell alone, SYS stands on BAT through the BATFET, whose gate is driven to full conduction as the
  current grows (Supplement Mode, 8.2.6.3, page 20): `sim/models/bq25895_fit.lib` is that path,
  RON(BATFET) 19 mOhm at most (page 8). `sim/load_step_u11.cir` steps VSYS from 50 mA to the system's
  2.01 A on the cell at its least, 2.97 V, and holds it over the DRV8833's 2.7 V.

<!-- gates:begin -->
`workcenter gates . --strict` prints **RED** (2026-12-22), on 5 lines, DS1's and the 4 of the sticks' potentiometers; EXPORT does not run after a
failed SIM. Run alone, `workcenter export .` passes: 8 of 8 outputs, 4 files read back.
[`docs/gates.md`](docs/gates.md) holds the tables the command wrote.

| Gate | Verdict |
|---|---|
| ERC | PASS, 0 errors, 0 warnings |
| DRC | PASS, 0 errors, 0 warnings, 0 unconnected, 0 parity; legend 0 fail, 0 not judged |
| SIM | FAIL: 11 decks, 608 corner runs, 5 failures: DS1 (the screen) and SL/X, SL/Y, SR/X, SR/Y (the sticks), the lines of "What keeps v0.4 from GREEN" |
| RATINGS | `workcenter ratings . --strict`: RATINGS NOT HELD, 4 fail (the sticks' potentiometers), 0 accepted, 828 hold, 0 not judged |

Both judge the board by the rating pack `commercial-rome-toolkit-1993-level-iii` (Rome Laboratory Reliability
Engineer's Toolkit, April 1993, table D1-2, Derating Level III), which holds an IC's junction to 125 C.

What the SIM gate holds: U1 91.3 C, U6 54.5 C, U11 103.5 C, U12 93.8 C, U13 57.5 C, U14 64.5 C, U18 and
U19 72.9 C by `sim/heat.cir` at 40 C; U15 and U16 bounded at 46.0 C by their facts; the 21 LEDs
(D2-D22), U2, U3, U4, U5, U7, U8 and U17 by their makers' operating ambient, the LEDs' 5.5 mA under the
16.2 mA their curve keeps at 40 C; the passives and the sticks' push switches by their ratings lines; the 6 connectors by their contact
ratings; the switches and holes exempt. Each RthetaJA is taken 2 times: no maker names its JEDEC board.
The load steps: VSYS 2.93 V at its least on the cell (`sim/load_step_u11.cir`), +3V3 3.34 V to 3.58 V
(`sim/load_step_u12.cir`).

Routed by Tracewright (`--router auto`), 0 unconnected. Hand-drawn links in `design.py`, each
probed clear on the unrouted board with `workcenter inspect probe` before it went in:

- v0.2's 5: J1's CC1 and CC2 and J2's CC2, the RP2040's 1.1 V core supply on In2, the knob's pin 5.
- Necks out of the 0.5 mm pins of U11 and U12, where the power class's 0.4 mm does not fit:
  BAT's 2 pins to a bar and 2 vias, PMID to C4, VSYS's 2 pins joined, U12's VIN, VINA and EN to
  C50, U12's 3 ground pins in to its pad.
- The RP2040's IOVDD pins 48 and 49 joined at their pads.
<!-- gates:end -->

## Parts and why

| Ref | Part | Why |
|---|---|---|
| U11 | TI BQ25895 | A 5 A switch-mode charger with a power path, an input current optimizer and an I2C ADC. Its power path runs the controller from USB with a flat cell. Held to 1.46 A in by R12 for its heat. |
| U17 | ST STC3115 | A gas gauge that counts through a low-side sense resistor and reports a percentage from the count and the cell's voltage, with no regulator inside; ST prints its operating free-air range and its supply current's maximum. |
| R72, R73 | Vishay TNPW e3, 0.1 % | U12's divider, tight enough that +3V3 stays between the debug host's and the RP2040's limits and the ESP32's 3.6 V through a load step. |
| U12 | TI TPS63000 | A 1.8 A buck-boost, set by R72 and R73: its feedback's 495 to 505 mV is printed, the fixed TPS63001's accuracy is not. |
| L1 | Coilcraft XAL4020-102 | 1 uH, 4 x 4 mm, saturating at 8.7 A, 6.7 A rms, over the charger's 3.5 A peak with its input capped at 1.46 A. |
| L2 | Coilcraft XAL4020-222 | 2.2 uH, TI's typical application's value, 4 x 4 mm; 5.6 A saturation, 4.0 A rms for a 20 C rise, over its 1.07 A peak. |
| U5 | Bosch BMI160 | A 6-axis IMU whose maker prints its operating ambient; KiCad has its symbol and footprint. |
| U6 | TI DRV8833PWP | The DRV8833 in its PowerPAD package, for its RthetaJA. |
| U14, U18, U19 | TI TLC5947 (DAP, HTSSOP-32) | 24 constant-current sinks with 12-bit PWM, from 3.0 V: each LED's drop is its own at any VSYS, and the driver takes the rest. 1 a ring. |
| DS1 | Midas MDOB128032GV-WI | A 0.91 in 128 x 32 SSD1306 OLED module on I2C, on KiCad's ER-OLEDM0.91 footprint (the same pins and row). |
| D2-D22 | Vishay VLMRGB1500-GS08 | 1 x 1 mm RGB LEDs, common anode, whose maker prints the operating ambient and the derating curve. KiCad has no footprint for it: `footprints/make_footprints.py` writes one from page 5. |
| J9 | JST S3B-XH-SM4-TB | A 3-way XH header lying down, 3 A a contact: the cell's +, its thermistor and its -. |
| SW2-SW9, SW15, SW16, SW19, SW20 | E-Switch TL3342F160QG | v0.2's tactile switch; 19 and 20 on the back where the middle fingers rest. |
| SW12-SW14, SW17, SW18 | E-Switch TL3305AF160QG | A 4.5 mm tactile switch whose maker serves its data sheet. |
| SW10, SW11 | Omron B3F-3150 | A side-operated tactile switch for the bumpers. |
| SW1 | NKK NR01105ANG13 | The knob: a 5-position rotary switch whose facts name its 5 contacts (C to 1 to 5), 0.1 A at 28 V (NKK CN-0313, page 2), so its ladder's nets are judged. |

The rest is v0.2's (its README's "Parts and why").

## What is open

- **The gas gauge's settings.** The STC3115 must be told the sense resistor and the cell: REG_CC_CNF
  = Rsense x Cnom / 49.556 and REG_VM_CNF = Ri x Cnom / 977.78 (DocID023755 Rev 9, equations 1 and 2,
  pages 14 and 15), with the cell's capacity and internal resistance from its own datasheet. The
  firmware does not write them yet.
- **The thermistor's divider** is TI's EVM values for a 103AT (R13 5.23k, R15 30.1k). A cell with
  another thermistor needs them worked out again against the BQ25895's TS thresholds.
- **What keeps v0.4 from GREEN** (each line is the gates' own; none is waived):
  - **The screen, DS1: 1 document, or the owner's decision.** Midas prints "Operating Temperature, TOP
    -40 to +80 C" (page 6), a row that names neither the ambient nor the free air, and no thermal
    figure; the gate refuses such a row, as it may be the case's. Midas's note 3 to it says the limit
    "was verified according to the test conditions of reliability test", and those are an "Environmental
    Test", High Temperature Operation, 80 C for 240 hours (page 12): the air of a test chamber, but no
    row that says so. Every small OLED module's sheet that was read prints the bare row: Crystalfontz,
    ICBanq, DFRobot, Xiamen Amotec, Vishay, East Rising (ER-OLEDM0.91-1), Display Visions (EA W128032)
    and others. The makers found that do name the ambient make another product: Display Visions'
    [EA TFT015-22AI](https://www.lcd-module.de/fileadmin/eng/pdf/grafik/TFT015-22AI.pdf) ("Ambient Temperature", operating, -20 to 70 C, page 6) is a 1.54 in,
    32 x 35 mm colour TFT on a 39-way flat cable, where the dip has room for 36 x 12 mm and the RP2040
    has no GPIO left for its select and data lines, and its sheet prints no supply current; Broadcom's
    [HCMS-29xx](https://docs.broadcom.com/doc/HCMS-29xx-Series-High-Performance-CMOS-5-x-7-Alphanumeric-Displays) ("Free Air Operating Temperature Range") shows characters, no picture. 1 of 2 settles
    it: a statement from Midas (or another maker of a 0.91 in I2C module) that its operating temperature
    is the ambient's, or the owner's `accepted` entry for DS1 in `sim/thermal.json`.
  - **The sticks' potentiometers, SL and SR: 4 lines.** The pack holds a variable resistor 35 C under its
    greatest temperature (table D1-2, page 42, the row Resistors, Variable). ALPS rates the whole stick
    to 70 C and prints no more for its potentiometers, so 35 C is the limit, and Rosetta's rooms reach
    40 C. Until 2026-12-22 the command left the row out for a part of a stick and said so. The current,
    the voltage and the power of each hold (0.10 of its watts at most). No stick with a maker's document
    that rates it to 75 C was found: 1 of 3 settles it: such a stick, a Hall stick with a maker's data
    sheet (it has no potentiometer), or a greatest ambient of 35 C, which is the owner's to set.
- **The light rings at the cell's end.** A blue or green chip drops up to 3.2 V at 5 mA (Vishay 80510,
  page 2) and the TLC5947 sinks its current only with some volts left across it: with VSYS near its
  least, 2.9 V on a nearly flat cell, those colours dim or go out. On USB, VSYS follows the cell above 3.0 V
  and stands at 3.15 V under it (REG03), so the rings dim there too while a flat cell charges.
  The firmware can read VSYS (the ADC's channel 7) and say so; it does not yet.
- **The buck-boost's feedforward capacitor.** TI recommends one across R72 (2.2 us / R1, 2.2 pF,
  SLVS520C, section 8.2.2.1); v0.4 fits none.
- **The screen's drawing, the rings' patterns and the back buttons' menu** are not written; the
  firmware has the decisions (`turbo.c`), not the drivers.
- Everything v0.2 lists as open: the stick's switch pins, the triggers' magnets and pivots, the
  auth relay against a real console.
