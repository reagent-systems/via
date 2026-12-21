# Lark — board prototype v0.2: a ceiling-fan bulb you talk to

> The current version of the [Lark prototype series](../README.md), started as a copy of [`../v0.1/`](../v0.1/). The earlier version is the sibling folder [`../v0.1/`](../v0.1/).

Lark is an A19 light bulb for a ceiling fan's light kit. It screws into the fan's E26 socket, hangs
base-up, and takes 120 V mains like any bulb. Its light is 16 LEDs in 2 strings, warm (2700 K) and
cool (5000 K), each driven with a steady current, so the light shows no 120 Hz ripple and no PWM:
under a fan's turning blades a ripple shows as a strobe. It is built to be talked to: 2 microphones
at the dome's tip face the room, and an ESP32-S3 with 8 MB of PSRAM runs Espressif's ESP-SR wake
word and command models inside the bulb (7.5 MB of the PSRAM is theirs: the S3 holds the dome's 85 C
only with its PSRAM's ECC on, which keeps 1/16 of it, and the ESP-IDF project that sets the ECC has
not been built yet), with no hub, no app and no network. A 3-place slider on the
neck sets what else it joins: Alexa (Zigbee 3.0, to an Echo with a Zigbee hub in it), nothing
(voice only), or Apple Home (HomeKit over Thread, to a HomePod or an Apple TV). An ESP32-C6 module
runs that radio and the light.

This folder is a whole project made with Via: `bulb.py` is the housing, each board's
place in it, the solder joints between the boards and the fit check; each board's `design.py` is its
schematic and layout; the `.kicad_*` files beside each are what `workcenter design` writes from it.
Via supplies the tools and the gates.

| Item | State |
|---|---|
| Bulb | A19, 60 mm across and 108 mm from the base's contact to the dome's tip; E26 base. The boards stand and lie inside the housing's cavities, which `bulb.py` holds as numbers; `fit()` stops a design whose part leaves them or meets another board |
| Driver (`driver/`) | 45.9 mm wide under the disc, 20.0 mm in the base, 57.8 mm tall with its 2 tongues; 4 layers, 1.6 mm FR-4, In1 a ground plane. The mains, 2 LED drivers and the 3.3 V supply; parts on both faces |
| Light (`light/`) | a 45.2 mm disc, 1 copper layer on 1.0 mm aluminum. 16 LEDs on a ring and the disc's NTC; 3 slots for the tongues |
| Brain (`brain/`) | 16.0 x 45.5 mm with its 2 tongues; 4 layers, 1.0 mm FR-4, In1 a ground plane. The ESP32-C6 module, the ESP32-S3 and its flash; parts on both faces |
| Ear (`ear/`) | a 15.0 mm disc; 2 layers, 0.8 mm FR-4. 2 PDM microphones on its underside, their ports through the board |
| Joints | each standing board's tongue passes a slot in a lying board; a row of pads on the tongue's 2 faces meets a pad beside the slot, and a solder fillet joins each pair across the corner, as LED bulbs join a driver to its LED board. 26 joints; the light disc's copper carries the driver's 8 signals to the brain |
| Schematics | each board drawn with wires; ERC 0 errors and 0 warnings on all 4 |
| Gates | under the thermal rule that asks every fitted part for its heat, the ear and the brain are GREEN with `--strict` (the brain's S3 held to 85 C by its PSRAM's ECC, which the S3's firmware sets; that ESP-IDF project has not been built, as no ESP-IDF is on this machine, so the 85 C rests on its configuration file, its guard and 2 host tests); the light and the driver pass ERC and DRC with the legend and fail SIM on parts no figure holds at the 85 C ambient (Verification summary). [`docs/gates.md`](docs/gates.md) holds the 2026-12-21 run |
| Simulation | 16 decks: the driver's 7 (the bus at full power, an LED channel switching, the dimming filter, the bus sense, the bus's impedance, and the 2 fitted models against their datasheets), the light's 2, the brain's 5 (with the buffers' power and the ear's supply), the ear's 2 (the clock buffer's power, MIC_VDD's impedance); each at its corners of temperature and tolerance |
| Datasheets and models | 51 part numbers with their datasheets (35 files) in [`../library/`](../library/) (`library/sources.csv`), the facts `workcenter ratings` reads in `library/facts/`; Infineon's MOSFET model and Diodes' US1J model used as published; 3 models fitted here: the HV9961 (Microchip publishes none for SPICE), the MB10S bridge and the Bridgelux LED |
| Firmware | the light's rules: the mode from the slider, the warm and cool mix inside the power budget, low-line and thermal foldback (`firmware/src/light.c`), 6 host tests; the S3's ESP-IDF project (`firmware/s3/`), which sets its PSRAM's ECC and stops a build without it, with 2 host tests (`make -C firmware test`). The radio and voice firmware is not written; nothing has run on a board |
| Ambient | 0 C to 85 C round every board: 0 C in an unheated porch fan, 85 C inside a closed fan globe, where the brain's NTC folds the light's current back (Firmware). Each board's `sim/corners.json` runs both ends, and its `ratings.json` states 85 C as `ambient.max` |
| Verification | no verification package yet (P28): an open item |

## Images

The bulb as it hangs, base-up, its neck and dome drawn clear (`assembly.py` on Via's
`tools/scene.py`, drawn by `workcenter pictures .` from [`pictures.json`](pictures.json)):

![the bulb turning](docs/assembly-spin.gif)

| From the room | From the side: the driver's back, the slider at the right |
|---|---|
| ![iso](docs/assembly-iso.png) | ![side](docs/assembly-side.png) |

| The dome's tip, as the room sees it | Down the axis from the base: the light disc |
|---|---|
| ![room](docs/assembly-room.png) | ![top](docs/assembly-top.png) |

Each board, turning (`workcenter render --views spin`), and its 2 faces:

| Driver | Light | Brain | Ear |
|---|---|---|---|
| ![driver](docs/driver-spin.gif) | ![light](docs/light-spin.gif) | ![brain](docs/brain-spin.gif) | ![ear](docs/ear-spin.gif) |
| ![driver top](docs/driver-board-3d-top.png) | ![light top](docs/light-board-3d-top.png) | ![brain top](docs/brain-board-3d-top.png) | ![ear top](docs/ear-board-3d-top.png) |
| ![driver bottom](docs/driver-board-3d-bottom.png) | ![light bottom](docs/light-board-3d-bottom.png) | ![brain bottom](docs/brain-board-3d-bottom.png) | ![ear bottom](docs/ear-board-3d-bottom.png) |

Every layer of each board is in [`docs/layers/`](docs/layers/), and each schematic in `docs/`.

## What is hard about it

| Problem | What v0.1 does |
|---|---|
| A bulb's inside is a cone, a sphere and a 20 mm tube, and a mains supply, 2 LED drivers, 2 processors and 2 microphones must fit in it | 4 boards in 2 directions: 2 stand at 90 degrees to each other, 2 lie across them, joined by soldered tongues through slots. `bulb.py` holds the housing as numbers and every part's height, and stops a design whose part leaves the housing or meets another board |
| Every node of a non-isolated bulb sits at mains potential | IPC-2221B spacings in [`rules/lark.kicad_dru`](rules/lark.kicad_dru): 0.8 mm between the mains nets and the logic on the outer layers, 0.2 mm inside the board; the housing is the insulation |
| A fan's blades turn any light ripple into a strobe | average-current bucks with analog dimming (no PWM at the LEDs), and 9.9 uF of bulk that holds the bus over the strings' highest voltage through every 120 Hz valley: 117.0 V at the worst corner against the 103.3 V the controllers need |
| A switch on the side of a mains-powered bulb | the slider is a magnet outside the sealed housing over 2 Hall switches inside it: no contact, no hole, no insulation to bridge |
| Voice in the bulb, with no cloud | an ESP32-S3 with 8 MB of PSRAM for ESP-SR's front end, wake word and command models; its own radio is not wired, and it reaches the network only through the C6's UART, which carries commands, never sound |
| The microphones in a hot, closed dome | the ear at the dome's tip, the coolest place in a bulb that hangs base-up; IM67D130A, rated for an ambient of -40 to +105 C from 1.62 to 3.6 V |

## What changed in v0.2: every part asked for its heat

v0.2 answers Via's thermal rule of 2026-12-18, which asks every fitted part for its heat: a
junction judged against a floor, a bound from its held ratings, its maker's operating ambient for a
part whose heat its own operation sets, or a passive held by its ratings. v0.1 passed ERC and DRC
and failed SIM on all 4 boards. The product, its spec and its 0 C to 85 C ambient stay as v0.1 has
them; the pack stays NASA EEE-INST-002.

| Finding | The owner's answer | What v0.2 does |
|---|---|---|
| Knowles prints no operating ambient and no thermal figure for the SPH0641LU4H-1 (rev. B: "Temperature Range -40 to +100 C" among the absolute maximum ratings only) | not asked in this round | the ear's microphones are Infineon IM67D130A, whose functional range prints "Ambient operating temperature, TA, -40 to +105 C" (rev 1.00, table 6, page 10) |
| A signal that arrives from another board is stated as a fixed span (0 to 3.6 V), while the pin it reaches is limited to its own VDD + 0.3 V: the check holds the 2 at their extremes, which never meet | not asked | a buffer on the receiving board's own rail makes each such signal again: the ear's U1 (the PDM clock), the brain's U5 (HALL_A, HALL_B, PDM_DATA) |
| The C6 module and the S3 print no thermal figure, so they are held only by their operating ambient, which the rule refuses for a pin that feeds a load on another board (DIM_W, DIM_C, LED_EN, the NTC divider) or a pin that switches (the S3's VDD_SPI feeding the flash) | not asked | the brain's U4 drives DIM_W, DIM_C and LED_EN from the C6; the NTC divider stands whole on the disc; +3V3 drives the S3's VDD_SPI and the flash directly, as Espressif's guidelines allow |
| v0.1 ran the disc's NTC at 0.19 to 0.28 mA, 6 to 9 times the NCP15WF104F03RC's 0.031 mA maximum operating current (Murata NCP15 spec, page 2) | not asked | R1, 120k, on the disc: at most 30.0 uA; RT1 is now Murata's NCU15WF104F60RC (NCP15 not for new designs); its resistance table is in no maker's file the library keeps, so it is not judged (Open items) |
| v0.1 put up to 5.0 V on the C6's IO1 when a surge stands on the varistor's 395 V clamp, over its 3.3 V limit at the least VDD | not asked | R15 is 15k: 3.00 V at the clamp; the firmware's constant follows |
| The flash stood on VDD_SPI, 14 ohm under +3V3: 2.65 V at +3V3's least and the flash's 25 mA, under its 2.7 V | not asked | the flash stands on +3V3 |
| The legend was judged against no fab: Lark's rule file named none | not asked | `rules/lark.kicad_dru` names PCBWay's legend limits (0.8 mm high, 0.15 mm stroke) |

### Board

- Ear: MK1 and MK2 are IM67D130A on KiCad's Infineon_PG-LLGA-5-1 lands (Infineon's figure 8,
  page 16, draws the same pads and port ring), turned so the package's 4 mm runs round the disc.
  U1, an SN74LVC1G34, drives both microphones' CLOCK from MIC_VDD. The RC filter (R10, C18) and the
  clock's pull-down (R9) moved to the brain, so the ear carries only what its parts need. The ear's
  joints are named `tip-front` and `tip-back`: their nets are MIC_VDD, PDM_CLK, GND and PDM_DATA.
- Brain: U4 and U5, SN74LVC3G34 buffers on +3V3, between the 2 chips and the other boards; R11,
  R12 and R14 hold U4's inputs low while the C6 resets, so LED_EN stays low. VDD_SPI and U3 on
  +3V3. R8 left: the NTC divider is on the disc. The brain's back joint is named `mast-back`.
- Light: R1 (120k, 0.1 %, 0805) from +3V3 to NTC beside the brain slot's +x pads, standing across
  the GND trace as its bridge on a 1-layer board; RT1 beside it to GND; the NTC goes round the slot's
  -y end to the brain's back pads, where v0.1's GND loop went.
- Driver: R15 15k.

### Simulation

- Ear: `clock_buffer` gives U1's power for its junction row (`sim/thermal.json`).
- Brain: `buffers` gives U4's and U5's power; `mic_supply` moved here from the ear with R10 and C18;
  `ntc_divider` reads the disc's new divider and holds RT1 under its 31 uA.
- Driver: `vbus_sense` holds the pin at 3.05 V at the most at the varistor's clamp.

### Firmware

`lark_vbus_v()` takes 2 M over 15k; `lark_disc_temp_dc()` takes RT1 under 120k. The host tests
read the new decks' values.

`firmware/s3/` is the S3's ESP-IDF v6.1.1 project: `sdkconfig.defaults` sets the octal PSRAM and
CONFIG_SPIRAM_ECC_ENABLE, which ESP-IDF leaves off by default, and `main/lark_s3_psram.h` stops a
build without the 3 lines. The ESP32-S3R8 holds an 85 C ambient only with the ECC on (datasheet
v2.2, Table 1-1, note 3, page 13); the ECC keeps 1/16 of the 8 MB, so the voice firmware has 7.5 MB.
`make -C firmware test` makes a `sdkconfig.h` from the defaults as ESP-IDF writes it and compiles
`tests/test_s3_config.c` against the guard, then checks that the defaults without the ECC line stop
the compile on the guard's message. The voice firmware must decimate the 48 kHz PDM stream by 3 for
ESP-SR's 16 kHz, and configure the S3's VDD_SPI as an input (ESP32-S3 datasheet, table 2-11, note
3); neither is written.

### Parts and cost

New parts: Infineon IM67D130A, TI SN74LVC1G34DBVR and SN74LVC3G34DCUR, Yageo RT0805BRD07120KL,
RT0402BRD07100KL and RC0402FR-0715KL, each with its datasheet in `../library/` and its facts in
`../library/facts/`. `workcenter costs` has not run for this version.

### Verification summary

`workcenter gates <board> --strict` on 2026-12-21 ([`docs/gates.md`](docs/gates.md)):

| Board | Ratings | Strict gates | What holds it back |
|---|---|---|---|
| ear | 22 hold, 0 not judged | GREEN; `workcenter next ear`: nothing left | |
| brain | 146 hold, 0 not judged | GREEN; `workcenter next brain`: nothing left | U2, the ESP32-S3R8, is held at 85 C by Table 1-1's note 3 (page 13): the S3's firmware sets CONFIG_SPIRAM_ECC_ENABLE and a build without it stops (Firmware) |
| light | 18 hold, 1 not judged | RED: SIM, 17 failures: the 16 LEDs and RT1 not held | the 16 LEDs: no LED maker read prints both a row that names the ambient and a curve of the current against it for a part that can make the bulb's light (the search, Datasheets, models and simulation: Light); RT1 (Murata's NCU15WF104F60RC): no facts, as no maker's R-T table for it, or for a current 0402 NTC, could be fetched; R1 is covered (Open items) |
| driver | 78 hold, 3 fail, 4 not judged | RED: SIM, 25 failures, and `hv9961_model`'s "source stepping failed" | decisive: the HV9961s and the LNK3205, whose junction the pack holds to 85 C at the board's 85 C ambient (no regulating IC can pass there, with any part); RV1 (no varistor kind in Via's facts, and TDK refuses the fetch); F1 (no part number). Behind them: C1, C14 and C15 over their derating once the spans are stated, and the thermal rows of Q1, Q2, BR1, D1 to D4, L1 to L4, U5 and U6 (Datasheets, models and simulation: Driver; Open items) |

No verification package yet (P28). The firmware's 6 host tests pass (`make -C firmware test`).
The pictures are v0.1's: `workcenter render ear --strict` stops on 5 parts drawn without a 3D body
(C2, C3, C4, R1, U1), whose bodies KiCad's 3D library holds and this machine does not have; they are
to be drawn again where it is installed (Open items).

## What changed in v0.1: the first bulb

The owner asked for a bulb for a ceiling fan that takes mains power, joins Alexa or Apple's home
with a switch on its side, and takes voice in the bulb itself as the main way to work it, because
their Matter devices did not work well. Then: make it as compact as it can be to fit the bulb, and
grow it, or stack boards in more than 1 direction, where it cannot fit. [`../LOOP.md`](../LOOP.md)
has each pass.

| Finding | The owner's answer | What v0.1 does |
|---|---|---|
| A DIP switch through the housing of a non-isolated bulb puts mains-connected contacts under a finger | not asked in this round | a magnetic slider over 2 Hall switches, 3 places: Alexa, voice only, Apple (Decisions) |
| Matter is the one standard both Alexa and Apple read, and it is the one the owner's devices failed at | not asked in this round | each system's own local protocol: Zigbee 3.0 to an Echo's hub, HomeKit over Thread to an Apple home hub; voice works with neither (Decisions) |
| The driver did not fit in an A15 | "expand the design as well if it cannot fit, or use multiple dimensions of stacked boards" | A19, and 4 boards in 2 directions |

### Board

The driver stands on the bulb's axis in the XZ plane, from 5 mm over the base's eyelet to 1 mm under
the disc. The tall parts stand on the axis, where the cavity is deepest: the 3 bulk capacitors lie
in a column on the back, and the 2 LED chokes stand on the front in the neck's widest part. The
mains parts are surface-mount in the base, where a lead through the board would stand under a part
on the other face. In1 is a ground plane; each surface GND pad has its own via to it.

The driver took the most work to route ([`../LOOP.md`](../LOOP.md), passes 6, 7 and 9). The router's
file gets In1 back as a power layer holding the GND plane, so the router has no GND to join, and a
class-pair rule that keeps the LinkSwitch's nets 0.8 mm from the logic while they stay 0.2 mm from
each other (`DriverDesign.dsn`). Inside the board the mains nets keep IPC-2221B's 0.2 mm for
internal conductors, outside 0.8 mm. The router cannot start a track from the HV tongue's pads,
which stand 0.35 mm from the tongue's top edge, under the HV class's 0.8 mm; it also left each
controller's links at the cone's narrow edge open. `hand_routes()` in `driver/design.py` draws
those: the 3 string nets from the tongue, the LV tongue's 4 back pads in a bundle past C4's and L3's
leads, each controller's VIN, CS and GATE, U2's VDD, LD and RT, HALL_A, HALL_B and the +3V3 for U6
through the 2.4 mm between L3's leads, LED_A under R9, and DIM_C: 94 track segments and 23 vias
on 20 nets, each coordinate read from the board's pads. With the 25 ground vias and their tracks,
FreeRouting routed the rest in 1 round: 252 segments and 17 vias, 0 links open.

The light disc lies on the neck's ledge. Its 16 LEDs stand on 17 places round a ring, the 17th the
gap where the warm string's ends cross; each color's 8 LEDs alternate round the whole ring. Every
track on the disc is drawn in `light/design.py`: the router is not used.

The brain stands on the disc in the YZ plane, 90 degrees round from the driver, and reaches the ear.
The C6 module's antenna stands past the mast's edge into the dome, clear of every copper layer. The
brain routed with 602 segments and 68 vias.

The ear lies under the dome's tip, its top face 2.4 mm under it; a gasket ring joins each
microphone's port to its own hole in the dome. It routed with 88 segments and 11 vias.

### Simulation

Every deck is in its board's `sim/`; `workcenter sim <board>` runs each at its corners
(`sim/corners.json`: the temperatures and each part's tolerance, with their sources).

| Board | Deck | What it holds |
|---|---|---|
| driver | `bus_valley` | the bus through each 120 Hz valley at 8.3 W and 120 V rms: its lowest point over the strings' 103.3 V, its peak under 320 V, the inrush under the bridge's rating, each bulk capacitor's ripple under its 47 mA |
| driver | `led_channel` | 1 string at full current through the HV9961 model, Infineon's MOSFET model and Diodes' US1J: 100 mA, the switching frequency, the ripple at the LEDs, the drain's peak and the duty under 0.75 |
| driver | `dim_filter` | DIM_W's 20 kHz PWM through R5, R6 and C7 to a steady LD voltage |
| driver | `vbus_sense` | the bus's divider into the C6's ADC |
| driver | `rail_vbus` | the bus's impedance from 1 to 50 kHz, where the pi filter would ring: the frequency plan's resonance |
| driver | `hv9961_model`, `mb10s_model` | the 2 fitted models against their datasheets' rows |
| light | `led_model`, `led_string` | the LED model against Bridgelux DS207; each string's voltage over its bins and temperatures |
| brain | `rail_3v3` | the 3.3 V rail's impedance at the brain, through L4, the driver's and the brain's capacitors and the disc's traces: its peak under 3.0 ohm, and the frequency plan's resonance |
| brain | `ntc_divider` | the disc's NTC at the C6's ADC: 1.58 V at 85 C, 1.085 V at 105 C |
| brain | `en_delay` | each chip's enable after the rail: 13 ms |
| ear | `mic_supply` | the LinkSwitch's ripple through R2 and C1 to the microphones: under 3 mV |

### Firmware

`firmware/src/light.c` holds the rules the boards depend on, free of ESP-IDF so that the host tests
run them (`make -C firmware test`, 6 tests):

- `lark_mode_from_hall()`: the slider's place from HALL_A and HALL_B. Both low is no place the
  slider has, and the bulb stays in voice mode.
- `lark_mix()`: a level and a color temperature into the 2 strings' shares, on the mired scale,
  with warm and cool together at most `LARK_BUDGET`, 90 % of one string's full current. A share
  under 13.5 % rounds to 0 or 13.5 %: under it the HV9961's LD voltage stops the controller.
- `lark_foldback_line()`: the budget falls in a line from 110 V to half at 103 V of the bus's
  valley, the strings' 77.5 V over the controller's duty limit of 0.75.
- `lark_foldback_temp()`: from the disc's NTC, the whole budget to 85 C, a fifth at 105 C, off
  over 110 C.

Not written: the voice front end on the S3 (ESP-SR's AFE, WakeNet and MultiNet), the UART
protocol between the 2 chips, Zigbee and HomeKit on the C6, and the firmware updates the C6 gives
the S3 through its CHIP_PU and GPIO0.

### Parts and cost

Every part is in the bill of materials below. `workcenter costs` has not run for this version: an
open item.

## The bulb

The bulb's frame: z along the axis from the base's contact (z = 0) to the dome's tip, x and y
across. The driver stands in the XZ plane with its front toward -y; the brain in the YZ plane with
its front toward +x; the light disc and the ear lie in the XY plane, their fronts toward the tip.

| Board | Where | z | Joints |
|---|---|---|---|
| driver | the neck and the base | 5.0 to 59.0, the tongues to 62.8 | 2 tongues through the light disc: LV (8 signals) at +x, HV (the 2 strings) at -x |
| light | across the neck's top | 60.0 to 61.0 | 3 slots: the driver's 2 tongues and the brain's |
| brain | up the dome | 59.5 to 105.0 | its bottom tongue through the light disc (10 pads), its top tongue through the ear (4 pads) |
| ear | under the dome's tip | 104.2 to 105.0 | 1 slot: the brain's top tongue |

### Driver (`driver/`)

Mains: J1 (the base's eyelet, L) and J2 (its shell, N). F1, a 10 ohm fusible resistor, limits the
inrush and opens on a fault; RV1 (150 V rms) clamps a surge; BR1 rectifies. C2, L1 and C3 with C4
are a pi filter: 9.9 uF of 400 V electrolytic.

LEDs: 2 average-current bucks, U1 (warm) and U2 (cool), each an HV9961 with an IPN60R1K5PFD7S
MOSFET, a US1J diode and a 2.2 mH choke. The strings' anodes sit on the bus (LED_A); each string's
cathode returns through its choke to its MOSFET. The current is 0.185 x V(LD) / R_CS (Microchip
DS20005588B): the brain's 20 kHz PWM on DIM_W and DIM_C, filtered to a steady LD voltage by R5 to R8
and C7, C8, sets each string's current from 13.5 % to 100 % of 100 mA. LED_EN holds both off until
the brain runs.

3.3 V: U3, a LinkSwitch-TN2 LNK3205 as a high-side buck from the bus straight to 3.3 V for the
brain and the ear, always on: the bulb listens with the light off.

The mode slider: U5 and U6, DRV5033 Hall switches at the neck's +x edge, 19 mm apart along it,
under the slider's magnet track.

VBUS_SENSE: 2 M over 15k into the C6's ADC, for the firmware's low-line foldback: 1.47 V at 198 V,
3.00 V at most at the varistor's 395 V clamp.

### Light (`light/`)

16 Bridgelux 2835 LEDs, 9 V each (BXEN-27G-13H-9C, 2700 K, and BXEN-50G-13H-9C, 5000 K), 8 in each
string. RT1, a 100k NTC, under R1 (120k) from +3V3, reads the disc's temperature for the brain: the
divider stands whole on the disc, and its 120k keeps RT1 under its 0.031 mA maximum operating
current. The disc's 6 pad rows (J1 to J6) take the driver's 2 tongues and the brain's tongue; its
tracks carry the 2 strings and the 8 signals between the driver and the brain.

### Brain (`brain/`)

U1, an ESP32-C6-MINI-1-H4 (rated to 105 C), is the bulb's network and its light: Zigbee 3.0 or
HomeKit over Thread by the slider, and the 2 LED currents. U2, an ESP32-S3R8 (65 C; 85 C with its
PSRAM's ECC on, which its firmware sets), hears: its 8 MB of octal PSRAM, 7.5 MB of it usable with the ECC on, holds ESP-SR's front end, wake word and command models. Its
own radio is not wired; the only path out of it is U1's UART, which carries commands, never sound.
U1 holds U2's CHIP_PU and GPIO0, so U1 can update U2's firmware. U3, a W25Q128JVPJQ (105 C), is U2's
16 MB flash; +3V3 drives it and U2's VDD_SPI directly. U4 and U5, SN74LVC3G34 buffers on +3V3,
stand between the 2 chips and the other boards: U4 drives DIM_W, DIM_C and LED_EN from U1, U5 takes
HALL_A, HALL_B and the ear's PDM_DATA in. R10 (47 ohm) and C18 (2.2 uF) take the LinkSwitch's 66 kHz
ripple off the ear's supply, MIC_VDD; R9 holds PDM_CLK low while U2 resets, and with no clock the
microphones sleep. Test pads on the back (TP1 to TP10) give a pogo jig both chips' USB, U1's console
and its boot strap.

### Ear (`ear/`)

MK1 and MK2, Infineon IM67D130A PDM microphones, 10.4 mm apart, share 1 clock and 1 data line:
MK1 answers on 1 clock edge (LR low), MK2 on the other (LR high), and U2 reads both in its PDM
receiver at 3.072 MHz, 64 times 48 kHz, the microphones' high performance mode (2.9 to 3.3 MHz;
rev 1.00, table 6, page 10, leaves 1.9 to 2.1 MHz to no mode): the firmware decimates 48 kHz by 3
for ESP-SR's 16 kHz. Both are -36 dBFS and 67 dB(A) SNR, rated for an ambient of -40 to +105 C.
U1, an SN74LVC1G34 on MIC_VDD, makes the S3's clock again for their CLOCK pins, so the clock they
see swings to their own supply. MIC_VDD comes filtered from the brain.

### Stackup

| Board | Layers | Copper | Use |
|---|---|---|---|
| driver | 4, 1.6 mm FR-4 | 35 um outer, 35 um inner | F.Cu and B.Cu parts and tracks; In1 the ground plane; In2 tracks |
| light | 1 on 1.0 mm aluminum | 35 um | the LEDs and every track; the aluminum carries the heat to the housing. B.Cu stands for the aluminum in the generated files and is empty |
| brain | 4, 1.0 mm FR-4 | 35 um | F.Cu and B.Cu parts and tracks; In1 the ground plane; In2 tracks |
| ear | 2, 0.8 mm FR-4 | 35 um | parts on B.Cu, facing the dome's tip; a ground pour on F.Cu |

## Datasheets, models and simulation

The library is [`../library/`](../library/), listed in `library/sources.csv` with each file's
revision and SHA256 (`workcenter sources`). The makers' models used as published: Infineon's
CoolMOS PFD7 models (its L0 level: the L1 level's package inductances stall ngspice at each
turn-off) and Diodes' US1J. Fitted here, each with its own deck against its datasheet:

- `driver/sim/models/hv9961.lib`: the HV9961's average-current loop, off-time timer, blanking and
  VDD regulator, against DS20005588B's rows (VDD 7.5 V, the off-times, the 250 ns blanking, VCST,
  the LD gain). Microchip publishes a SIMetrix/SIMPLIS model only.
- `driver/sim/models/mb10s.lib`: the bridge's forward drop, against onsemi's MB10S rev. 3.
- `light/sim/models/led_2835_9v.lib`: 3 dies in series, against Bridgelux DS207's forward voltages
  at 25 C and 85 C. Bridgelux publishes no SPICE model.

Power Integrations publishes no SPICE model for the LNK3205 (PI Expert only), and none of the
decks puts it in a loop: the 3.3 V rail's decks take its output as a source with its ripple.

Every board has `parts.csv` with each line's part number (no distributor yet) and `ratings.json`.
The SIM gate's thermal rule asks every fitted part for its heat. Passives and the brain's crystal are
covered by `workcenter ratings` from their datasheets (`../library/facts/`); the soldered joints
(J, `lark-joints.json`: what stands behind each pad) and the test pads are copper, no fitted part, and
not asked. How each board's other parts are held in v0.2:

- Ear: MK1 and MK2 (Infineon IM67D130A rev 1.00) by their operating ambient, TA to +105 C (table 6,
  page 10), over the board's 85 C; U1 (SN74LVC1G34) by its junction, from TI's thetaJA 357.1 C/W
  taken 2 times on no named board and the power `sim/clock_buffer.cir` prints.
- Brain: held. U1 (ESP32-C6-MINI-1-H4, 105 C) and U3 (W25Q128JVPJQ, 105 C) are held
  by their operating ambients: no pin of theirs feeds a load on another board,
  and each pin that drives a resistor states its current in `ratings.json`. U4 and U5 (SN74LVC3G34) by
  their junctions from TI's 227 C/W, taken 2 times, and the power `sim/buffers.cir` prints. U2, the
  ESP32-S3R8, is rated -40 to 65 C (Table 1-1, page 13); note 3 raises that to 85 C "if the PSRAM
  ECC function is enabled", with the PSRAM's usable size reduced by 1/16. The S3's firmware
  (`firmware/s3/`) sets CONFIG_SPIRAM_ECC_ENABLE (ESP-IDF v6.1.1, Configuration Options Reference,
  kept in `../library/espressif/`), `lark_s3_psram.h` stops a build without it, and `make -C
  firmware test` stops on a defaults file without it, so its facts give note 3's 85 C and U2 is held
  by its operating ambient.
- Light: not held. The LEDs (Bridgelux DS207 rev. G) give R j-sp 12 C/W typ and a 105 C solder
  point (pages 6, 7), no theta_ja and no curve of the current against the ambient, so neither a junction
  nor an ambient holds them; and a junction would not: the pack holds a diode's junction to 85 C at
  the most (NASA EEE-INST-002, section S1, table 4 and its note 1: 125 C - 40 C), which an LED at the
  board's 85 C ambient meets only with no heat at all. RT1 (Murata NCU15WF104F60RC) is not judged:
  its spec (JEWB01BR-3800O) gives its 0.031 mA maximum operating current (page 3), which R1 keeps it
  under (30.0 uA at the most, 3.6 V over R1's least, 119.88k), and no resistance table; the table is
  in Murata's catalog R44E, which murata.com no longer serves, and a third party's copy is no maker's
  file, so the library keeps no facts for it. R1 is covered by its power line. `workcenter ratings
  light`: 18 hold, 1 not judged.

  The swaps looked for on 2026-12-21, none found. An LED is held by its ambient only with a row that
  names the ambient (or TA) and the maker's curve of its current against that ambient. Of the white
  mid-power LEDs read: Cree LED's J Series 2835 6 V to 18 V sheet (downloads.cree-led.com) prints
  the curve, against "Ambient Temperature" for a system Rj-a of 40 and 60 C/W, but its row is
  "Operating temperature -40 105", which names no ambient; ams OSRAM's DURIS E 2835 sheets draw the
  permissible current against the solder point (TS); Seoul's 2835 sheets print "Operating
  Temperature Topr"; Bridgelux's DS207 and DS546 rate the solder point; Samsung's LM28x sheets, whose
  row reads "Ambient / Operating Temperature Ta", are on a host that now answers with
  semiconductor.samsung.com's home page; Nichia's 757 specifications are on no maker's host this
  machine reaches; Vishay's PLCC white LEDs print both (Tamb and "Forward Current vs. Ambient
  Temperature") at 20 to 50 mA and about 3 V, a tenth of a 2835's power: 8 W of light would take
  over a hundred of them on a 45 mm disc. A thermistor whose maker's R-T table and ratings can be
  fetched: Murata's NCU15 spec prints no table and its product page is served by a script; Panasonic's
  ERTJ sheet prints the table and 66 mW but heads every page "Not recommended for new design";
  Vishay's NTCS0402E3 sheet sends the table to an online calculator; TDK, Kyocera AVX, Stackpole and
  Littelfuse refuse the fetch (HTTP 403 or 406). RT1 and the LEDs stay as they are (Open items).
- Driver: not held. The pack holds a linear, mixed-signal or regulating IC's junction to 85 C at the
  most (NASA EEE-INST-002, section M4, table 4: 0.7 x 150 C, 85 C and 150 C - 40 C, the least), the
  same as the board's 85 C ambient: the HV9961s (thetaJA 101 C/W, DS20005588B page 4) and the LNK3205
  (thetaJA 100 C/W on its own copper, page 11) have no heat to spare at all: the limit is the least of
  0.7 x 150 = 105 C, 85 C and 150 - 40 = 110 C, so 85 C, and TJ = 85 C + 101 C/W x P (taken 2 times
  on no named board) is over it for any P above 0. The board's 85 C is no figure to lower for the
  driver: the bulb hangs base-up, the driver stands in the neck and the base, at the top of a closed
  globe where its air collects, and the README's own choice puts the ear at the dome's tip as the
  coolest place; the driver's air is the globe's at the least, plus its own heat. So under
  NASA EEE-INST-002 no LED controller and no 3.3 V regulator can pass on this board, with any part.
  US1J (Diodes DS16008) gives R thetaJT only, no theta_ja; the varistor's datasheet (TDK) refused the
  fetch, and Via's facts have no kind for a varistor; F1 has no part number.

  `ratings.json` now states AC_LF (AC_L through F1, which has no facts to pass it) and VBUS while
  the mains are on (103.3 V in the valley, `sim/bus_valley.expect.json`, to RV1's 395 V clamp), the
  volts across C10 (VBP(SHUNT) 5.5 V, LinkSwitch-TN2 page 12) and across C14 and C15 (77.5 V, the
  highest string), and R9's 216 mA. `workcenter ratings driver` then judges what the missing span
  hid: 3 fail, 4 not judged (F1, RV1, and U3's FB, whose divider ends on the floating SOURCE of a
  high-side buck, which ratings reads with no 0 V end). The 3 fails are faults of the design, not of
  the statements: C1 (630 V) stands RV1's 396 V, 0.63 of its rating, over the pack's 0.60; C14 and
  C15 (100 V) stand the string's 77.5 V, 0.78. They need a 1 kV 1812 capacitor and 2.2 uF of 130 V
  or more, whose maker's sheets this machine could not fetch (Murata's per-part pages answer 403;
  C1's present sheet is a third party's copy), and a 2.2 uF part over 100 V is larger than 1206: a
  change of the layout (Open items). R13 and R14 are now Yageo HV1206FR-071ML (1,000 V, 1/3 W, HV
  series V.3, Table 2, page 4): each stands up to 199 V of RV1's clamp, 0.99 of the RC1206's 200 V
  where the pack allows 0.80; the footprint and the value stay.

## Pin plan

U1, the ESP32-C6-MINI-1-H4 (Espressif datasheet v1.5, Table 3-1; straps Tables 4-1 and 4-3):

| Pin | Port | Signal | Function |
|---|---|---|---|
| 3 | 3V3 | +3V3 | supply |
| 8 | EN | C6_EN | enable, 10k and 1 uF from the rail |
| 12 | IO0 | NTC | ADC1 channel 0: the disc's temperature |
| 13 | IO1 | VBUS_SENSE | ADC1 channel 1: the bus |
| 5 | IO2 | C6_DIM_W | LEDC, 20 kHz: the warm string's level, through U4 to DIM_W |
| 6 | IO3 | C6_DIM_C | LEDC, 20 kHz: the cool string's level, through U4 to DIM_C |
| 9 | IO4 | C6_LED_EN | both HV9961s' PWMD, through U4 to LED_EN |
| 10 | IO5 | C6_HALL_A | input: the slider over the driver's U5 (Alexa), through the brain's U5 |
| 15 | IO6 | C6_HALL_B | input: the slider over the driver's U6 (Apple), through the brain's U5 |
| 16 | IO7 | S3_EN | U2's CHIP_PU |
| 24 | IO18 | S3_BOOT | U2's GPIO0 |
| 28 | IO22 | S3_RXD | UART1 TX to U2 |
| 29 | IO23 | S3_TXD | UART1 RX from U2 |
| 22 | IO8 | C6_IO8 | strap, 10k up |
| 23 | IO9 | C6_BOOT | strap, test pad |
| 17, 18 | IO12, IO13 | C6_DN, C6_DP | USB Serial/JTAG, test pads |
| 30, 31 | RXD0, TXD0 | C6_RX0, C6_TX0 | the console, test pads |

U2, the ESP32-S3R8 (Espressif datasheet v2.2, Tables 2-1 and 2-11):

| Pin | Port | Signal | Function |
|---|---|---|---|
| 4 | CHIP_PU | S3_EN | enable, from U1 |
| 5 | GPIO0 | S3_BOOT | boot strap, from U1 |
| 8 | GPIO3 | S3_IO3 | JTAG strap, 10k down |
| 9 | GPIO4 | PDM_CLK | I2S0 PDM clock to the ear, 3.072 MHz; R9 holds it low in reset |
| 10 | GPIO5 | S3_PDM_DATA | I2S0 PDM data from the ear, through U5 |
| 25, 26 | GPIO19, GPIO20 | S3_DN, S3_DP | USB, test pads |
| 49 | U0TXD | S3_TXD | to U1 |
| 50 | U0RXD | S3_RXD | from U1 |
| 53, 54 | XTAL_N, XTAL_P | XTAL_N, XTAL_P | 40 MHz crystal |
| 29 | VDD_SPI | +3V3 | driven from the rail as an input (Table 2-11, note 3: the firmware configures it) |
| 30 to 35 | SPI pins | FL_IO0 to FL_IO3, FL_CLK, FL_CS | U3, quad SPI |

## Bill of materials

| Ref | Value | Package | Face | Part |
|---|---|---|---|---|
| **driver** | | | | |
| J1, J2 | L (eyelet), N (shell) | 2.0 mm pad, 1.0 mm hole | front | the base's leads |
| F1 | 10 ohm, fusible | MELF 0207 | front | fusible resistor |
| RV1 | 150 V rms | 8.0 x 6.3 mm | back | TDK B72650M0151K072 (CU3225K150G2) |
| BR1 | 1000 V, 0.8 A | TO-269AA | front | onsemi MB10S |
| C1 | 100 nF, 630 V | 1812 | front | X7R |
| C2, C3, C4 | 3.3 uF, 400 V | 8 x 11.5 mm, lying | back | Nichicon ULD2G3R3MPD |
| L1 | 470 uH | 5.8 mm | back | Bourns SDR0604-471KL |
| U1, U2 | HV9961LG-G | SOIC-8 | front | Microchip |
| Q1, Q2 | 600 V, 1.5 ohm | SOT-223 | front | Infineon IPN60R1K5PFD7S |
| D1, D2, D4 | US1J | SMA | front | Diodes US1J-13-F |
| D3 | ES1J | SMA | front | Diodes ES1J-13-F |
| L2, L3 | 2.2 mH | 9.5 mm radial | front | Fastron 07HVP-222K-51 |
| C14, C15 | 2.2 uF, 100 V | 1206 | front | X7R |
| R1, R3 | 2.74 ohm, 1 % | 1206 | back | current sense |
| R2, R4 | 54.9k, 1 % | 0402 | back | off-time |
| R5, R7 | 12.1k, 1 % | 0402 | back | LD divider |
| R6, R8 | 10k, 1 % | 0402 | back | LD divider |
| C5, C6, C7, C8 | 1 uF | 0402 | back | VDD, LD |
| R9 | 0 ohm | 1206 | front | LED_A to the bus |
| U3 | LNK3205D | SO-8C | front | Power Integrations |
| L4 | 150 uH | 5.8 mm | front | Bourns SDR0604-151KL |
| C10 | 100 nF | 0603 | front | BP |
| C11 | 10 uF | 0805 | front | feedback |
| R10, R11 | 1.54k, 2.49k, 1 % | 0402 | front | feedback divider |
| C12, C13 | 47 uF | 1206 | front | the 3.3 V rail |
| R12 | 1k | 0603 | front | minimum load |
| R13, R14 | 1 M, 1 % | 1206 | back | bus sense, Yageo HV1206FR-071ML (1,000 V) |
| R15 | 15k, 1 % | 0402 | back | bus sense, Yageo RC0402FR-0715KL |
| C16 | 10 nF | 0402 | back | bus sense |
| U5, U6 | DRV5033AJQDBZ | SOT-23 | U5 front, U6 back | TI Hall switch |
| C17, C18 | 100 nF | 0402 | as U5, U6 | |
| J3 to J6 | tongues | | front and back | solder joints to the light disc |
| **light** | | | | |
| D1 to D8 | 2700 K, 9 V | 2835 | front | Bridgelux BXEN-27G-13H-9C |
| D9 to D16 | 5000 K, 9 V | 2835 | front | Bridgelux BXEN-50G-13H-9C |
| RT1 | 100k, B 4250 K | 0402 | front | Murata NCU15WF104F60RC |
| R1 | 120k, 0.1 % | 0805 | front | the NTC's divider, across the GND trace; Yageo RT0805BRD07120KL |
| J1 to J6 | slot pads | | front | solder joints to the tongues |
| **brain** | | | | |
| U1 | ESP32-C6-MINI-1-H4 | module | front | Espressif |
| U2 | ESP32-S3R8 | QFN-56 7 x 7 mm | front | Espressif |
| U3 | W25Q128JVPJQ | WSON-8 6 x 5 mm | back | Winbond |
| Y1 | 40 MHz, 10 pF | 2016 | front | TXC 8Y-40.000MEHQ-T |
| C14, C15 | 12 pF, 50 V, C0G | 0402 | front | crystal load, Murata GRM1555C1H120JA01D |
| C1, C4 | 10 uF, 25 V, X5R | 0603 | back, front | Murata GRM188R61E106KA73D |
| C3, C5, C9, C11, C13 | 1 uF, 16 V, X5R | 0402 | both | Murata GRM155R61C105KA12D |
| C2, C6, C7, C8, C12, C16, C19, C20 | 100 nF, 16 V, X7R | 0402 | both | Murata GRM155R71C104KA88D |
| C10 | 10 nF, 50 V, X7R | 0402 | front | Murata GRM155R71H103KA88D |
| C17 | 47 uF, 16 V, X5R | 1206 | front | the rail's bulk at the brain, Murata GRM31CR61C476ME44L |
| R1 to R7 | 10k, 0.1 % | 0402 | both | enables, straps, pull-ups; Yageo RT0402BRD0710KL |
| R9, R11, R12, R14 | 100k, 0.1 % | 0402 | back | PDM_CLK and U4's inputs held low; Yageo RT0402BRD07100KL |
| R10 | 47 ohm, 1 % | 0402 | back | MIC_VDD's filter, Yageo RC0402FR-0747RL |
| C18 | 2.2 uF, 16 V, X5R | 0402 | back | MIC_VDD's filter, Murata GRM155R61C225KE11D |
| U4, U5 | SN74LVC3G34DCUR | VSSOP-8 2.3 x 2.0 mm | front | TI, 3 buffers each |
| TP1 to TP10 | test pads | 1.0 mm | back | |
| J1 to J4 | tongues | | front and back | solder joints to the light disc and the ear |
| **ear** | | | | |
| MK1, MK2 | IM67D130A | LGA 4 x 3 mm (PG-LLGA-5-4) | back | Infineon |
| U1 | SN74LVC1G34DBVR | SOT-23-5 | back | TI, the clock's buffer on MIC_VDD |
| C2, C3, C4 | 100 nF, 16 V, X7R | 0402 | back | at U1 and each microphone, Murata GRM155R71C104KA88D |
| R1 | 100k, 1 % | 0402 | back | PDM_DATA held low, Yageo RC0402FR-07100KL |
| J1, J2 | slot pads | | back | solder joints to the brain's top tongue |

## Regulation and safety

- **Mains.** The bulb is not isolated: every node is at mains potential to earth, and the housing is
  the insulation. The boards' spacings follow IPC-2221B Table 6-1 for 151 to 250 V: 0.8 mm between
  the mains nets and the logic on the outer layers (A6, a coated lead or termination), 0.2 mm inside
  the board (B1). A lamp sold in the US is listed to UL 1993 with its driver to UL 8750; neither
  listing is started.
- **The switch.** The slider's magnet sits outside the sealed housing and the Hall switches inside:
  no conductive part of the switch reaches the outside.
- **Standby power.** The bulb listens with the light off. Its logic takes about 0.6 W, about 0.9 W
  from the mains through the LinkSwitch (the bus deck's share). California's Title 20 holds a
  state-regulated LED lamp's standby to 0.2 W: v0.1 does not meet it (Open items).
- **Radio.** The C6 module carries its own FCC and IC grants (Espressif); the bulb needs its own
  unintentional-radiator testing (FCC Part 15 Subpart B) with its LED drivers running.
- **HomeKit.** A HomeKit accessory sold to the public needs Apple's MFi program; Apple's open HomeKit
  ADK is for development only.

## Working on this board

Run the commands from this folder (`examples/fan-bulb/v0.1`). Each board is a nested project.

```sh
PYTHONPATH=<workcenter>/tools python3 footprints/make_footprints.py   # footprints/Lark.pretty
PYTHONPATH=<workcenter>/tools python3 footprints/make_models.py       # each board's models/
workcenter design driver/design.py --route   # regenerate one board's KiCad project; likewise light, brain, ear
workcenter gates driver                      # ERC, DRC, simulation, export; GREEN means done
workcenter sim driver                        # the sim/ decks alone; one deck: --deck NAME --keep
workcenter sources driver                    # the board's parts against ../library/sources.csv
make -C firmware test                        # the light's rules, on the host
workcenter pictures .                        # the renders, turning GIFs and the assembly into docs/ (P23)
```

The light disc's tracks are all drawn in `light/design.py`: `workcenter design light/design.py`,
without `--route`, writes the whole board. The driver routes with FreeRouting, seeded with v0.1's
board (`--route --seed ../v0.1/driver/lark_driver.kicad_pcb`); the ear and the brain with
`--route --router auto`, which takes Tracewright after FreeRouting on the ear (FreeRouting alone
leaves the microphones' ground rings open) and Tracewright alone on the brain.

## Decisions

- **Infineon IM67D130A for the microphones** (v0.2). Via's thermal rule holds a microphone, which
  prints no thermal figure, only by its maker's operating ambient, and Knowles prints none for the
  SPH0641LU4H-1. Of the PDM microphones read (Infineon IM69D130, IM69D127, IM69D128S, IM70D122,
  IM72D128, IM73D122, IM66D130A, IM67D130A; ST MP23DB02MM, MP34DT05-A; Knowles; Vesper VM3011),
  the IM67D130A is the one whose maker prints both an operating ambient in its functional range
  (TA to +105 C) and a voltage limit for every pin (Vmax 4 V, "Voltage on any Pin"); its least is not
  printed and is written as 0 V, the ground (its facts' note). It is -36 dBFS, 10 dB less sensitive
  than the SPH0641's -26 dBFS that ESP-SR's microphone guide names, with 67 dB(A) SNR against 64.3:
  the firmware's gain makes up the 10 dB (Open items). My call.
- **Buffers between the chips and the other boards** (v0.2). The C6 and the S3 print no thermal
  figure; their operating ambient holds them only while no pin of theirs feeds another board's load
  and every signal they read swings to their own rail. U4 and U5 on the brain and U1 on the ear make
  that so, and each is judged by its junction from its maker's thermal figure. My call.
- **The NTC's divider on the disc, 120k** (v0.2). Murata rates the NCP15WF104F03RC to 0.031 mA;
  v0.1's 10k ran it at up to 0.28 mA. My call.
- **RT1 an NCU15WF104F60RC** (v0.2). Distributors list the NCP15WF104F03RC as not for new designs;
  Murata's NCU15WF104F60RC is the same 0402, 100k +-1 %, B25/50 4250 K +-1 % and 0.031 mA (NCU15
  spec, page 3), in production. The disc's footprint and the brain's ntc_divider deck stay.

- **A magnetic slider, not a DIP switch** (v0.1). The owner asked for a DIP switch on the side. In a
  non-isolated bulb a switch's contacts are at mains potential, and a switch through the housing
  needs reinforced insulation between its lever and its contacts. A magnet in a slider outside the
  sealed housing over 2 Hall switches inside gives the same 3 places with no opening. My call; the
  owner can still ask for a switch.
- **Zigbee 3.0 for Alexa, HomeKit over Thread for Apple, not Matter** (v0.1). The owner's Matter
  devices did not work well. Each system's own local protocol is the one it has supported longest:
  an Echo with a Zigbee hub in it pairs a Zigbee 3.0 light directly, and an Apple home hub (a HomePod
  mini, a HomePod or an Apple TV 4K) is a Thread border router for HomeKit. The ESP32-C6 runs either;
  the slider chooses, so 1 bulb never joins 2 systems at once. Matter stays possible on the same
  radio. My call.
- **2 chips, not 1** (v0.1). The C6 has the 802.15.4 radio Zigbee and Thread need, and no room for
  ESP-SR's models; the S3 runs ESP-SR with its 8 MB of PSRAM and has no 802.15.4 radio. The S3's
  own radio is left unwired, so sound never leaves the bulb. My call.
- **A19, not A15** (v0.1). The A15 was tried first; its driver's parts each fit but not together.
  The owner's answer covered it: "expand the design as well if it cannot fit".
- **Analog dimming, a 90 % power budget** (v0.1). PWM at the LEDs strobes under a fan's blades. At
  the bulk capacitors' corners, warm and cool both at full current would carry 48.4 mA against their
  47 mA rating: the firmware holds the 2 together to 90 % of one string. My call.
- **The ear at the dome's tip** (v0.1). The microphones face the room through the dome, each through
  a sealed gasket, at the coolest place of a bulb that hangs base-up. Their 10.4 mm spacing is far
  under the 4 to 6.5 cm ESP-SR's 2-microphone front end is tuned for (Open items). My call.

## Open items

Candidates for v0.3, from v0.2's work:

- U2's firmware: `firmware/s3/` is the configuration and the guard, not the voice front end; it has
  not been built here (no ESP-IDF on this machine). Build it with ESP-IDF v6.1.1 and read the PSRAM
  size its log prints on a board.
- The S3's facts are the series' (`../library/facts/espressif-esp32-s3r8.json`): their 85 C holds
  every board that fits the ESP32-S3R8, and v0.1's brain, archived, fits it with no S3 firmware and
  no ECC, so a run of v0.1's brain holds its S3 at 85 C where its datasheet gives 65 C. The facts
  cannot name the firmware a figure rests on; for the owner: facts per version, or a condition
  in the facts that the gate checks.
- RT1's resistance table: Murata's catalog R44E (or the part's own R-T data) kept from a maker's
  host, then facts for the NCU15WF104F60RC with `ohms_hot` from it.

- The driver and the light do not pass the thermal rule (Verification summary): an owner's decision
  on the rating pack for a mains lamp, or on the ambient from a measured bulb, settles both. The
  README's own use case gives the driver no lower air than the globe's (Datasheets, models and
  simulation: Driver). Under
  NASA EEE-INST-002 the junction of any linear, mixed-signal or regulating IC is held to 85 C at the
  most (section M4, table 4), so at an 85 C ambient no LED controller and no 3.3 V regulator can
  pass: the only way through without that decision is a supply and 2 LED drivers built of no IC.
  The LEDs need a maker's curve of the current against the ambient whose condition the disc can
  show (Cree's J Series 2835 9 V curves are for a system Rj-a of 60 or 40 C/W), or a path for an LED
  held by its solder point's temperature (Bridgelux rates DS207's to 105 C) from a measured disc.
- The varistor: TDK refuses Via's fetch of the SIOV CU sheet (2 hosts, HTTP 403), so RV1's 395 V
  clamp, which the mains' spans in the driver's, the light's and the brain's `ratings.json` cite,
  is read from no kept document. A varistor from a maker whose sheet can be fetched, and a kind for
  a varistor in Via's facts (none exists: only a diode clamp with a theta_ja), are both needed.
- The microphones' gain: -36 dBFS against the -26 dBFS ESP-SR's guide names; 10 dB of digital gain
  in the PDM path, and a test of the wake word at the distances the owner speaks from.
- The driver's 3 ratings fails (C1 at 0.63, C14 and C15 at 0.78) and its 4 not judged (F1, RV1,
  U3's FB on a floating SOURCE); then the thermal rows its parts still ask for: Q1 and Q2 (a row
  from `led_channel` and their RDS(on) against the junction), BR1 (its reverse current's unit, which
  the text of MB10S rev. 3 loses), D3 (its average current), L1 to L4 (their peak currents: L4's is
  LNK3205's ILIMIT, 502 mA at the most, page 12, over the SDR0604-151KL's 0.40 A Irms), R1 and R3
  (their RMS current), U5 and U6 (a deck of their power), and its varistor from a maker whose datasheet can be fetched
  (TDK refused), a part number for F1 whose maker prints its power and its voltage (TT's FMW gives no
  voltage), and US1J for a diode whose maker prints a theta_ja (Diodes' ES1J, RthetaJA 90 C/W, has no
  SPICE model the library could fetch).
- The pictures, drawn again with `workcenter pictures .` where KiCad's 3D library is installed: the
  ear's microphones and buffer and the brain's 2 buffers are new in v0.2.

Candidates from v0.1's work, still open:

- Standby power: about 0.9 W from the mains with the voice front end running, over Title 20's 0.2 W.
  A wake-word chip that listens at a few mW, waking the S3, is the candidate.
- The microphones' spacing: 10.4 mm, against the 4 to 6.5 cm ESP-SR's 2-microphone front end is
  tuned for. Its beamforming gains little at 10.4 mm; a single-microphone front end, or the 2
  microphones across the dome's width, is the choice to make.
- A wake word of the bulb's own: ESP-SR ships "Hi ESP", "Computer" and others; "Alexa" is one, and
  would wake the owner's Echo too. Espressif trains a custom word as a service.
- A parts catalog with each line's distributor number (`parts.csv`), then `workcenter sources` per
  board and `workcenter costs` for 1 bulb and 10; and the verification package (P28).
- The fan's own control: many fan light kits dim with a triac or switch the light from a remote's
  receiver. v0.1 expects a steady 120 V at the socket; a phase-cut input is not handled.
- 230 V mains: the bus, the LinkSwitch's ratings and the spacings are for 120 V rms.

On the bench and elsewhere:

- The firmware: ESP-SR on the S3, the UART protocol, Zigbee and HomeKit on the C6.
- The housing: the neck's ribs that hold the driver, the disc's ledge, the gasket rings at the
  microphones' holes, and the slider's track, drawn from `bulb.py`'s numbers.
- Every gate's numbers on a built bulb: the bus's valley, the LED current, the disc's temperature in
  a closed fan globe, and what the microphones hear through the dome.
