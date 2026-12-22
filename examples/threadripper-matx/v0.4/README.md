# Basalt — board prototype v0.4

> The current version of the [Basalt prototype series](../README.md), started as a copy of [`../v0.3/`](../v0.3/). The earlier versions are the sibling folders, [`../v0.1/`](../v0.1/) to [`../v0.3/`](../v0.3/).

Basalt is a microATX motherboard for an AMD Threadripper 7000 or 9000 on the sTR5 socket (the TRX50
platform): 4 DDR5 RDIMM slots, 3 PCI Express x16 slots, 2 M.2 sockets, 14 phases of power
stages for a 350 W processor, and the rear I/O, on 244 x 244 mm. No microATX TRX50 board has been
made; the smallest is ATX.

This folder is a whole KiCad 10 project made with Via, which supplies the tools and the
gates: `design.py` and the modules beside it are the board, the `.kicad_*` files are what
`workcenter design` writes from them, and `footprints/`, `symbols/` and `models/` hold what KiCad's
libraries lack, each written by a script from its maker's drawing.

| Item | State |
|---|---|
| Schematic | 1 A0 sheet drawn with wires, the processor as banks; the 576 bus nets as labels at both ends; ERC 0 errors, 0 warnings; no parity warning |
| Board | 244 x 244 mm (9.6 x 9.6 in), microATX; 10 layers, 1.6 mm; black mask, white legend, immersion silver; 185 parts, 680 nets, 5237 vias, 6148 track segments |
| Gates | RED under `--strict`, held to the rating pack `commercial-rome-toolkit-1993-level-iii`, see [`docs/gates.md`](docs/gates.md): ERC 0/0, DRC 0 errors, 0 warnings and 0 unconnected with every legend rule; ratings 22 fail, all on the contacts of the 24-pin and the slots' EPS connector, and 6 not judged (the third pass, under NASA's pack: 18); SIM 7 decks, 222 corner runs, 51 failures (63) on 37 parts; EXPORT not run after a red gate. SIM fails on the parts in "Open items": the socket, the phases and their supply, the memory slots, and 2 power connectors whose contacts carry more than their maker allows with the others carrying too |
| Processor | the sTR5 socket's 4844 lands on a 0.94 x 0.81 mm interstitial array; its ground, VDDCR_CPU and VDDCR_SOC lands each with a via; 576 memory lands joined to their slots; the memory bands' other lands ground |
| Memory | 4 DDR5 RDIMM slots, 1 per channel, each with its 12 V and 3.3 V; the 4 channels' 576 traces drawn by `buses.py`, 144 a layer on F.Cu, In2, In3 and In6, 864 vias |
| Expansion | 3 PCI Express x16 slots and 2 M.2 sockets with their supplies; the lanes come later. The slots fitted from v0.4's fourth pass are Samtec's for PCI Express 3.0: the platform's 5.0 lanes ask a surface-mount slot (Samtec's PCIE-G5 series, 3.2 A a contact, whose land pattern this machine could not fetch) in the version that draws them, so the legend no longer says GEN5 |
| Power | the 24-pin ATX, 2 EPS 8-pin connectors for the processor and, from v0.4's fourth pass, a third EPS 8-pin (J40) that alone feeds the 3 PCI Express slots and SYS_FAN2, so the board needs a supply with 3 EPS cables; 14 phases of onsemi NCP303160 (60 A; TI CSD95490Q5MC, 75 A, until the third pass) and 10 x 10 mm chokes: 12 for VDDCR_CPU, 2 for VDDCR_SOC; every supply in a pour or a drawn track; the phases' controller comes later |
| Rear I/O | 2 gigabit RJ45 jacks with magnetics, 4 stacked pairs of USB 3 Type-A, under a grooved cover; their controllers come later |
| Ports and headers | 4 SATA ports; 5 fan headers (drawn as 4-pin connectors from v0.4; v0.3 drew them with KiCad's fan symbol) (CPU_FAN, CPU_OPT, PUMP, SYS_FAN1, SYS_FAN2) with PWM and speed sense from a TI FAN31790 through a 5.5 V buffer, SN74LVC07A (a Microchip EMC2305 until v0.4's third pass); an addressable RGB header and a 12 V RGB header driven by the board's own controller (an STM32G0B1); a USB 3 front header, a USB 2.0 header, the front panel header, a TPM header; power and reset buttons; 4 status LEDs; the BIOS flash; the CMOS battery and its clear jumper; a 3.3 V standby rail. What reaches the processor joins it with its slow signals later |
| Function changes of the fourth pass | the slots' +12 V comes from J40, not from the 24-pin: with J40 unplugged no card has power; the fans are controlled at SMBus address 0x20 by another chip, start at 100 % duty, and go to full after 30 s without a host transaction (4 s with the EMC2305); an M.2 drive stands 2.2 mm lower |
| Datasheets and models | the makers' drawings named in `footprints/make_footprints.py` and `symbols/make_symbols.py`; the series library's datasheets with their SHA256 (`../library/sources.csv`, `workcenter sources`) and each part's facts (`../library/facts/`); 7 decks in `sim/`, no vendor model |
| Verification | none yet: no requirement is judged until the board carries signals |

v0.2 (the memory buses) is under [`../v0.2/`](../v0.2/); its last commit is `4cd1d72`. v0.1 (the floor plan and
the power) is under [`../v0.1/`](../v0.1/); its last commit is `4c25dc0`.

## Images

`workcenter pictures .` draws every picture below from [`pictures.json`](pictures.json):
`workcenter render` the stills, the layer sheet and the turning GIF (tilt -55, zoom 0.92), and
[`hero.py`](hero.py) the headline views, in the board's own colours on a dark ground.

![Basalt from the slots' corner](docs/hero-iso.png)

| From the 24-pin's corner | From above |
|---|---|
| ![from the right](docs/hero-right.png) | ![from above](docs/hero-top.png) |

| Top face | Bottom face (mirrored) |
|---|---|
| ![top](docs/board-top.png) | ![bottom](docs/board-bottom.png) |

| 3D, top | 3D, bottom |
|---|---|
| ![3D top](docs/board-3d-top.png) | ![3D bottom](docs/board-3d-bottom.png) |

| Turning, from above | Every layer |
|---|---|
| ![turning](docs/board-spin.gif) | ![layers](docs/layers.png) |

The sheet: [docs/schematic.png](docs/schematic.png).

## What changed in v0.4: every part asked for its heat

The SIM gate now asks every fitted part for its heat (Via's reverse thermal rule, release 0.2.0),
and `workcenter ratings` asks every part for its facts. v0.3 had no `ratings.json`, no deck and
facts for 15 of its parts; its strict gates were RED on 155 junctions. v0.4 is v0.3 redone to the
rule: the same board, its parts' facts written from their makers' documents, the circuits the
facts found wrong changed, and 4 decks for the parts whose heat a deck must print. It is not GREEN:
"Open items" names each line still red and what would settle it.

| Finding | The owner's answer | What v0.4 does |
|---|---|---|
| The SIM gate asks every fitted part for its heat; v0.3's strict gates were RED on 155 junctions and its ratings refused the board | "redo the example boards to pass the new system" (2026-12-20) | facts, `ratings.json` and `sim/` for every part a maker's document covers ("Board", "Simulation"); the rest in "Open items" |
| R340 and R341, 330 ohm 0402 from +5V to the front panel's LED pins: a pin shorted puts 84.4 mW in a 63 mW part, 1.34 of its rating where the pack allows 0.50 | not asked in this round | 1k: 27.8 mW, 0.44 of the rating; the case LED's current falls from about 9 to about 3 mA |
| SW1 and SW2, silver-contact KSC6 buttons, switch 0.34 mA (the 10k pull-up); C&K gives silver a least current of 1 mA | not asked in this round | KSC623GLFG, the gold contact: 0.1 to 10 mA |
| The chokes drawn as 150 nH; Coilcraft makes no 150 nH XAL1010, and `parts.csv` named the 220 nH part | not asked in this round | the schematic's value is the part's, 220 nH (XAL1010-221MED) |
| The 5 fan headers were drawn with KiCad's fan symbol (Motor:Fan_4pin): the board carries a Molex KK header, not a fan, and the gate read it as a motor | not asked in this round | each header drawn as the 4-pin connector it is (Connector_Generic:Conn_01x04), the same pins and nets |
| D5, Diodes' BAT54C-7-F: its reverse current is printed only at 25 C (DS11005, page 2), so the gate cannot bound its heat at the junction its bound gives (50.3 C) | not asked in this round (second pass) | ST's BAT54CFILM, the same SOT-23 common-cathode pair: IR 100 uA at the most at 30 V and 100 C (DocID5505 Rev 12, table 4, page 2); the gate bounds it |
| U6, Diodes' AP2112K-3.3: the gate asks a regulator's load step, and Diodes gives the AP2112's load transient as a typical figure only | not asked in this round (second pass) | TI's LP5907MFX-3.3, the same SOT-23-5 pins (IN 1, GND 2, EN 3, OUT 5): its load transient is bounded, 40 mV (SNVS798Q 5.5, page 6); `sim/load_step.cir` holds +3V3SB on a model fitted to those rows |
| The fan, ARGB, CLR_CMOS and front panel headers' supply and ground contacts carried currents no file stated, so the gate held none of them | not asked in this round (second pass) | Basalt rates each fan header 1 A and the ARGB header 1.5 A (Specification); `ratings.json` states those and the front panel's and jumper's currents the netlist sets; J19, J31 and J32 are held |
| Q1 to Q14, TI's CSD95490Q5MC: SLPS669A prints no thermal resistance, so the SIM gate could neither judge nor bound a stage | "swap the power stages for ones whose maker prints thermal data" (third pass) | onsemi's NCP303160MNTWG, a 60 A stage in a 5 x 6 mm PQFN39: TJ 150 C at the most (table 2, page 4), theta J-ambient 16 C/W on a 2S2P board (table 3, page 5). Its own land pattern (case 483BF, page 23), pins and parts: VCC and PVCC on +5V with 1 capacitor, the bootstrap capacitor from BOOT to PHASE, no VOS sense pin. The stages' heat is still not judged: see Open items |
| J11 and J12, the EPS headers, had no part number, so no maker's sheet held their contacts | the same (third pass) | Molex 1724470208, the Mini-Fit Jr. 8-circuit vertical header without pegs, 9.0 A a contact (its part data sheet, page 2), on the footprint v0.3 drew (KiCad's 5566-08A). Molex 39299085, whose sheet names 5566-08A2GS, was tried first: its 2 pegs reach the next header and H3 (KiCad's DRC: courtyards, hole clearance) |
| J36 to J39 had no `parts.csv` row: the SATA plugs' maker's sheet was named in a footprint only | the same (third pass) | `parts.csv` names SATA-A-PL-SMT-K; Adam Tech's SATA series pages rate it 1.5 A a contact (page 1) |
| VBAT_CELL had no span, so D5's and R350's lines were not judged | the same (third pass) | the cell is ANSMANN's HyCell CR2032, 3.0 to 3.4 V open circuit new (its specification, page 1); ratings holds D5 and R350 |
| J33, the USB 2.0 header, stated no current | the same (third pass) | 500 mA to each of its 2 ports, USB 2.0's high-power port (section 7.2.1, page 171) |
| The rating pack was NASA EEE-INST-002, a space programme's derating, on a desktop workstation board | "Allow commercial pack" (2026-12-22) | the commercial pack, `commercial-rome-toolkit-1993-level-iii` (Specification); every line judged again under it |
| 3 PCI Express slots at the CEM's 5.5 A each (4.0, Table 5, page 42) are 16.5 A, and v0.3 fed them, the memory, the fans and the RGB header from the 24-pin's 2 +12 V contacts, 9.0 A each: 29 A in all | not asked in this round (fourth pass) | J40, a third EPS 8-pin at the bottom right corner, on a region of In5 of its own, +12V_SLOT: 17.5 A over 4 contacts of 9.0 A; the 24-pin keeps 11.8 A |
| The Molex 87715-9306 slots are rated 1.1 A a contact, and a 75 W slot puts 1.1 A in each +12 V contact: 1.00 of the rating where the pack allows 0.70 | the same | Samtec PCIE-164-02-F-D-TH, 2.4 A a contact, on the same holes; Samtec names it for PCI Express 3.0, so the Gen5 lanes will ask a surface-mount slot when they come |
| J20, the 12 V RGB header: 3 A through pin 1 of a 3 A header, 1.00 where the pack allows 0.70 | the same | Samtec TSW-104-07-L-S, 4.3 A a pin with the least of its mates, on the same holes |
| U3, the EMC2305: Microchip prints no junction limit, so no gate could judge it, and nothing stated what a fan's PWM input does | the same | TI's FAN31790 (junction 130 C, SLVSIZ2, page 5), and U7, an SN74LVC07A, since its pins stand VDD + 0.3 V and a fan pulls its PWM input to 5.25 V; the header's rating is a real fan's (Specification); `sim/fan_ctrl.cir` prints both parts' heat |
| J8, J9 (Foxconn M.2) and J24 (USB 3 header) had no part whose maker's sheet could be had | the same | ATTEND 123A-42M02, a Gen5 M.2 socket rated 1 A a power pin, on the same land pattern; Samtec TMM-110-03-L-D-020, 3.3 A a pin, position 20 left out |
| J15 to J18, Molex 48406-0001, are in none of the Molex documents this machine could fetch | the same | 48406-0003 of the same series, 1.8 A at VBUS and ground (Molex's USB 3.0 family pages, page 2) |
| The flash's WP# and HOLD# are its IO2 and IO3 in quad mode; Winbond rates its outputs at 100 uA (VOL and VOH, section 9.4, page 63), and 10k to +3V3 asked 0.35 mA of them | not asked in this round | R331 and R332 47k: 74.5 uA at the most; CS#'s R330 stays 10k |

### Board

- R340 and R341 1k (were 330 ohm); R331 and R332 47k (were 10k); L1 to L14 valued 220n (were
  150n); J21 to J23, J25 and J34 drawn as 4-pin connectors; nothing moved, the copper is v0.3's.
- Second pass: D5 ST BAT54CFILM (was Diodes BAT54C-7-F) and U6 TI LP5907MFX-3.3 (was Diodes
  AP2112K-3.3), each on the same footprint and pins; the copper is v0.3's.
- Third pass: Q1 to Q14 onsemi NCP303160 (was TI CSD95490Q5MC) on their own land pattern, each phase's
  bootstrap and VCC capacitors and its +5V and ground copper drawn again round it (`vrm.py`,
  `supply.py`): the bootstrap capacitor's nets are PHn_BOOT and PHn_PHASE (were PHn_BOOTR), the VOS
  sense vias are gone; J11 and J12 Molex 1724470208 on v0.3's footprint; `parts.csv`
  names the SATA plugs.
- Fourth pass: J40 and In5's +12V_SLOT region (`supply.py`, below v = 155); U3 FAN31790 on TI's land
  pattern and U7 SN74LVC07A in the field under the flash, their nets joined again by the grid router;
  R363 to R367 and C310 added, R328 and R329 gone; J5 to J9, J15 to J18, J20 and J24 changed part
  with no copper moved.
- `parts.csv` names a part number for the 24-pin ATX (Molex 39281243), the 12 V RGB, CLR_CMOS,
  front panel, USB 2.0 and TPM headers (Samtec TSW-104-07-L-S; Sullins PRPC002SAAN-RC, PRPC005DAAN-RC,
  PRPC007DAAN-RC) and the buttons (C&K KSC623GLFG).

### Simulation

7 decks (`sim/`), each with its bounds, run at +10 and +50 C (`sim/corners.json`):

| Deck | What it holds | The parts it prints the heat of |
|---|---|---|
| `mcu_power.cir` | the board controller's supply and pin power, DS13560 section 6.12 | U2, about 71 mW |
| `argb_buffer.cir` | the ARGB buffer's static, input-shift and switching power at 800 kHz | U5, about 9 mW |
| `rgb_switch.cir` | each 12 V RGB switch at 1 A and its on-resistance at 149.9 C | Q15 to Q17, 82 mW each |
| `fan_ctrl.cir` | the fan controller's supply and open drains, and its buffer's 5 outputs at a fan's 5 mA | U3, about 19 mW; U7, about 12 mW |
| `i2c_rise.cir` | the SMBus's rise time at 4.7k and 50 pF | (UM10204 Table 11) |
| `load_step.cir` | +3V3SB under a load step from 0.1 to 1 mA (U6.5's stated load) in 10 us | (`* deck: load-step U6`) |
| `lp5907_model.cir` | the fitted LP5907-3.3 model (`sim/models/lp5907_fit.lib`) against SNVS798Q's output, load-transient and dropout rows, as `warn` bounds | |

`sim/thermal.json` names the 7 parts the decks print. The gate bounds U6 (LP5907-3.3) and D5
(BAT54CFILM) from their facts and `ratings.json`, and holds the status LEDs D1 to D4 and the flash U4
by their makers' operating ambients.

### Firmware

None.

### Parts and cost

The parts of the fourth pass are in "Bill of materials". R340 and R341 1k in place of 330 ohm; R331 and R332 47k in place of 10k; SW1 and SW2 gold. Not priced.

### Verification summary

No package yet.

## What changed in v0.3: the ports and headers

| Finding | The owner's answer | What v0.3 does |
|---|---|---|
| The board had the processor, memory, slots and power, and few of the ports a desktop board carries | "make it have I/O, m.2, ssd, RGB light controller on there too, fan speed port, basically a bunch of ports that all modern motherboards have. CMOS battery, there's a lot that seems missing" (2026-11-11) | the ports, headers and parts in "Ports and headers" (`ports.py`) |

### Board

- 77 parts in the right column and along the bottom edge, where the microATX outline had room
  ("Ports and headers"); every one placed where a desktop board puts it: the fan headers by the
  processor, the SATA ports on the right edge facing out, the front panel and USB 2.0 headers on the
  bottom edge, the buttons and status LEDs at the top right.
- Their own 51 nets are joined by the project's grid router (`gridroute.py`) on F.Cu and B.Cu: 1071
  track segments (1019 on F.Cu, 52 on B.Cu) and the vias between. A fine-pitch pin leaves its chip
  straight out first, odd pins 0.6 mm and even 1.6 mm past the pad, so 2 neighbours' vias never
  stand side by side.
- Each surface pin of a supply has a via of its own to its plane; +5V reaches the ARGB buffer, the
  front panel's LEDs and both USB headers on In6, from the 24-pin down the right side and along the
  bottom edge.
- Not yet joined, because their other end is the processor: the SATA pairs, the USB headers' data,
  the board controller's USB, the flash's and the TPM's SPI, the buttons' and battery's lines to
  the processor, the drive LED. Each pin is open or on its local net until the processor's slow
  signals come.

### Simulation

No deck.

### Firmware

The board controller's firmware is not written: its pins and their functions are fixed here ("Pin
plan") so the firmware can be.

### Parts and cost

77 parts added; "Bill of materials" lists them. Not priced.

### Verification summary

No package yet.

## What changed in v0.2: the memory buses

| Finding | The owner's answer | What v0.2 does |
|---|---|---|
| v0.1's first open item: the 4 DDR5 channels' buses | the loop's list (`../LOOP.md`), from the owner's request for the board | 576 traces from the processor's memory bands to the 4 slots, drawn by `buses.py` ("The memory buses") |

### Board

- 576 traces, 144 a channel: each channel's data, strobes, check bits, command and address, clocks
  and controls, from the land the stand-in pin map gives it to its slot's pin. Each pin row of a
  slot has a layer of its own: channel A's and C's near rows on F.Cu, their far rows on In2;
  channel B's and D's near rows on In3, their far rows on In6.
- 864 vias: an inner-layer trace has 1 in its land and 1 beside its slot's pin, with an F.Cu stub to
  the pad. Each of the slots' ground pins has a via between the 2 rows, and each land of the
  memory bands no trace takes is ground with a via of its own: 2495 ground vias in all.
- Lengths, from the board's own tracks: channel A 15.8 to 56.6 mm (mean 36.5), B 28.4 to 68.7
  (48.7), C 17.6 to 55.7 (36.6), D 29.4 to 67.7 (48.7). Inside a byte lane (8 data bits and their
  strobe) the spread is 0.5 mm at the median and 12.3 mm at most (channel C, subchannel B, byte 3);
  nothing is tuned yet.
- The router is given none of it: the design builds with its buses in 2.4 s, and the first DRC
  found 0 errors and 0 unconnected.

### Simulation

No deck.

### Firmware

None.

### Parts and cost

No part added: v0.2 is copper.

### Verification summary

No package yet.

## What changed in v0.1: the floor plan and the power

The first version places every part whose position the form factor or another part fixes and
joins what carries power, so that each later version adds one bus to a board that is already GREEN.

| Finding | The owner's answer | What v0.1 does |
|---|---|---|
| No microATX board exists for TRX50 | "an MicroATX motherboard for a thread ripper processor", "a compact board that looks great" (2026-11-11) | the floor plan in "Where everything is", every position from the ATX 2.2 and PCI Express CEM 4.0 drawings |
| AMD's sTR5 pin map and voltage-regulator interface are under NDA | not asked in this round | a stand-in pin map (`pinmap.py`), named as one everywhere |

### Board

- The socket, the 4 memory slots, the 3 expansion slots, the 2 M.2 sockets, the 24-pin and 2 EPS
  connectors, the 9 mounting holes and the rear I/O, each where "Where everything is" says.
- 14 phases (`vrm.py`), drawn from the power stage's land pattern: 10 in a column left of the
  memory, 4 in a row above the socket. Each phase's switch node, bootstrap, sense and driver-supply
  links are drawn; the router is given none of them.
- The supplies (`supply.py`): 3 pours on In5 and In7 and 1 track on In6, with a via for every
  surface pin of a supply. The board needs no router: `workcenter design` writes it whole, in 229 s.
- Placed and moved before v0.1 was GREEN, while the buses of v0.2 and v0.3 were planned: the cooler's
  holes 46 mm apart across the socket (65.2 put 2 in the memory buses' combs), 4 phases on top where
  6 stood on the buses' paths, the M.2 sockets turned to face the lanes' trunk, the memory slots
  0.9 mm up for a row of slot 1's capacitors.

### Simulation

No deck: v0.1 carries no circuit a deck would hold to a bound. The phases' controller (v0.4) brings
the first.

### Firmware

None.

### Parts and cost

Every part is new; "Bill of materials" lists them. Not priced: the socket's and the slots' makers
sell them to board makers, not through a distributor.

### Verification summary

No package yet.

## Specification

What the board's parts are held to (`ratings.json`, `sim/corners.json`):

| Item | Value | Source |
|---|---|---|
| Air round the board | +10 to +50 C | Basalt runs inside a desktop case beside its ATX supply; the hottest air the ATX design guide asks that supply to run in is +50 C (Intel 336521 rev 2.1a, section 7.1, page 71) |
| Supplies | +12V and +12V_CPU 11.2 to 12.6 V, +5V and +5VSB 4.75 to 5.25 V, +3V3 3.135 to 3.465 V | Intel 336521 rev 2.1a, Table 4-2, page 36 |
| Rating pack | `commercial-rome-toolkit-1993-level-iii`: Basalt is a commercial product, a desktop workstation board of standard parts that its owner can repair or replace, which is what Derating Level III is for (Rome Laboratory Reliability Engineer's Toolkit, table D1-1, page 37); until v0.4's third pass the board was held to the default, NASA EEE-INST-002 | `ratings.json`, `sim/thermal.json` |
| 12 V RGB header | 1 A for each colour, 3 A through the common anode | Basalt's own rating (v0.4): the AO3400A's heat at 1 A (`sim/rgb_switch.cir`) and 0.70 of the header's 4.3 A contact, 3.01 A (Samtec TSW catalog page) |
| Fan headers | 1 A from +12V to each of the 5; pin 4 takes a fan whose own pull-up stands at 5.25 V and gives 5 mA at the most | Basalt's own rating (v0.4): the current under 0.70 of the KK 254 header's 2.50 A at its least wire (Molex PS-47053-001, section 4.2, sheet 2), a fan that draws more needs its own supply; the PWM input as ebm-papst prints it for its 8412 N/2GHP (section 3.1, page 5). Sanyo Denki's 9RA fans give 1.0 mA. A fan whose PWM input is pulled up to 12 V (Same Sky's CFM-120 series) must not be plugged in |
| PCI Express slots | 75 W each: 5.5 A from +12V_SLOT, 3.0 A from +3V3 and 0.375 A of standby | PCI Express CEM 4.0, Table 5, page 42 (the PCI-SIG's document, read and not kept) |
| J40, the slots' supply | 17.5 A: the 3 slots and SYS_FAN2 | the ATX guide supports 24 to 32 A on a 2x4 connector (Intel 336521 rev 2.1a, page 20); the pack allows 16.8 A, 0.70 of the 6 A a contact Molex's table gives at 18 AWG with 7 to 10 circuits carrying (Open items) |
| Memory slots | 1.2 A from +12V to each | Basalt's own rating (v0.4): the most Micron prints for its 64 GB DDR5 RDIMM is 0.993 A (MTC40F2046S1RC, page 6); a larger module that draws more does not fit the 24-pin's share |
| M.2 sockets | 3 A from +3V3 to each | Basalt's own rating (v0.4): 0.33 A in each of 9 contacts rated 1 A |
| TPM header | 0.25 A from +3V3 | Basalt's own rating (v0.4) |
| 24-pin budgets | +12V 11.8 A over 2 contacts, +3V3 18 A over 4, +5V 5 A over 5 | the loads above and in `ratings.json`; a contact may carry 4.2 A, 0.70 of the 6 A Molex allows at 18 AWG with 24 circuits carrying (PS-5556-001 rev. H, table 3, sheet 8), so 3 of these budgets are over it (Open items) |
| Front USB 3 ports | 900 mA to each of J24's 2 ports | USB 3.2 rev 1.1, section 11.4.1, page 495, and page 49 (Via's references index, usb-32) |
| ARGB header | 1.5 A from +5V | Basalt's own rating (v0.4): half the header's 3 A contact (Sullins drawing 11635); a strip that draws more needs its own supply |
| Front panel LEDs | 1k from +5V: 5.3 mA into a shorted pin, 27.8 mW in the 0402 resistor | v0.4, Decisions |
| Standby rail | +3V3SB 3.234 to 3.366 V | U6, LP5907-3.3: 3.3 V +/-2 % (TI SNVS798Q, 5.5, page 5) |
| CMOS cell | VBAT_CELL 2.0 to 3.4 V | ANSMANN HyCell CR2032: open circuit 3.0 to 3.4 V new, 2.9 to 3.4 V after a year, capacity rated to 2.0 V (its specification, page 1) (v0.4, third pass) |
| Front USB 2.0 ports | 500 mA from +5V to each of J33's 2 ports | USB 2.0, section 7.2.1, page 171: a high-power port supplies 5 unit loads of 100 mA (Via's references index, usb-20) (v0.4, third pass) |

## Architecture

### Where everything is

Positions are in the board's own frame, millimetres from its top left corner with the rear I/O edge
on the left (`mech.py`). The ATX 2.2 and CEM 4.0 drawings put the rear edge at the top; a drawing's
(x, y) is (y, 243.84 − x) here.

| What | Where | Source |
|---|---|---|
| Mounting holes, 3.96 mm | F (33.02, 6.35), J (165.10, 6.35), M (237.49, 6.35), C (10.16, 163.83), H (165.10, 163.83), L (237.49, 163.83), B (10.16, 209.55), S (165.10, 209.55), R (165.10, 229.87) | ATX 2.2 fig. 2 and 3 |
| Expansion slots | centre lines at v = 162.26 (slot 1), 182.58, 202.90, 223.22; an x16 connector from u = 42.60 to 131.60, its key at u = 57.10 | CEM 4.0 fig. 86 and 87 |
| Rear I/O aperture | 158.75 x 44.45 mm along the left edge, v = −2.44 to 156.31 | ATX 2.2 fig. 4 |
| Processor | the package's centre at (110, 85), its long side along v | the TRX50 boards' orientation |
| Memory | slot centre lines at u = 56.54, 66.70 (channels B, A) and 153.30, 163.46 (C, D), centred at v = 84.1; 10.16 mm apart | estimate: a common desktop pitch |
| PCI Express x16 | slots 1, 3 and 4; slot 1 wears a steel sleeve | slot 2's place holds M.2_1 |
| M.2 | M.2_1 in slot 2's place, its connector at u = 131 and its drive toward the rear edge; M.2_2 right of the slots at (160, 186.7), its drive toward the right edge; 2280 standoffs 78.25 mm out | ATTEND's drawing, the same pattern as v0.3's Foxconn |
| Power | 24-pin ATX on the right edge; 2 EPS 8-pin on the top edge, left of the memory; the slots' EPS 8-pin (J40) at the bottom right corner | |

### Stackup

10 layers, 1.6 mm, from kicadgen's FR4 stackup.

| Layer | Copper | Use |
|---|---|---|
| F.Cu | 35 µm | parts; memory channels A's and C's near pin rows; ground pour |
| In1.Cu | 15 µm | ground plane |
| In2.Cu | 15 µm | memory channels A's and C's far pin rows |
| In3.Cu | 15 µm | memory channels B's and D's near pin rows |
| In4.Cu | 15 µm | ground plane |
| In5.Cu | 15 µm | power: VDDCR_CPU from the phases' chokes, under the left memory, to the socket's middle; +12V_SLOT below v = 155, the slots' region; +12V everywhere else |
| In6.Cu | 15 µm | memory channels B's and D's far pin rows; the +5V track to the power stages |
| In7.Cu | 15 µm | signal; +12V_CPU from the EPS connectors to the stages' inputs, +3V3 everywhere else |
| In8.Cu | 15 µm | ground plane |
| B.Cu | 35 µm | VDDCR_SOC pour from its 2 phases to its lands; ground pour |

### The processor's lands

`pinmap.py` lays out 4844 lands: 89 rows of 57 on a 0.94 x 0.81 mm interstitial array, less a
chamfer at each corner (pin 1's deeper) and a window in the middle, where a package carries land-side
capacitors. AMD's map is under NDA; this one is a stand-in laid out the way a processor's is:

- a band 5 columns deep down each long side for the memory channels, 2 channels a side, the side
  nearest their slots; its 5th column ground;
- a band 8 rows deep along the bottom for the PCI Express lanes, toward the slots;
- a band along the top for the slow signals;
- the middle: VDDCR_CPU and ground on alternate lands, VDDCR_SOC in a band under the slow signals,
  VDD_18, VDD_33 and VDDIO_MEM in solid blocks.

Every land of a supply v0.1 carries has a via in the land to its plane or pour: 1803 ground, 1181
VDDCR_CPU, 305 VDDCR_SOC. The lands of the rails v0.1 does not carry (VDDIO_MEM, VDD_18, VDD_33) are
unnumbered until their regulators come.

### The memory buses

`buses.py` draws every trace of the 4 channels from 4 rules, so no 2 traces of a layer cross and
none needs a router:

1. **Pairing.** On each layer the 72 lands of a band and the 72 pins of a slot's row are paired in
   order along v, the lands chosen nearest the array's middle row.
2. **Escape.** From its land, 45 degrees into the gap below the land's row; every via of the array
   sits on a land, so each gap carries 1 trace on every layer. A land past the outermost column
   takes a via in the land and starts on its own layer.
3. **Comb.** Beside the socket each trace has a column of its own, up or down to its lane: the trace
   that moves furthest takes the column nearest the socket, so a last leg never crosses another
   trace's column.
4. **Lane.** Along the lane to the slot: on F.Cu straight onto the pad; on an inner layer 0.425 mm
   (half the slots' pitch) off its pin's line, which passes between the slots' own vias, then a 45
   degree jog onto the pin's line, a via, and a 0.2 mm stub to the pad.

The slots' ground pins each take a via between the 2 rows, 0.7 mm from the slot's centre line; a signal pin's via stands 3.4 mm
from the slot's centre line, outside its row. The bus nets are labels on the sheet, 1 at the
processor's bank and 1 at the slot, since they cross the whole sheet (P24).

### Supplies

Every supply is drawn by the design (`supply.py`), as a motherboard carries it: in planes and pours,
1 net to a region of a layer. A through-hole pin joins its pour on its own; a surface pin of a supply
gets a via beside it or in it.

| Net | Carried by | From, to |
|---|---|---|
| +12V_CPU | In7, along the top edge and down the phase column | the 2 EPS connectors to the 14 stages' inputs: 3 vias in each input pad, 2 in each input capacitor's |
| VDDCR_CPU | In5, the middle of the board | 12 chokes, 5 vias each, to the socket's core lands |
| VDDCR_SOC | B.Cu, above the socket | 2 chokes to the SoC's band of lands |
| +12V | In5, outside VDDCR_CPU and above v = 155 | the ATX connector to each memory slot (2 vias past its end), 4 fan headers and the RGB header |
| +12V_SLOT | In5, below v = 155 | J40 to each PCI Express slot and SYS_FAN2 |
| +3V3 | In7, all of it outside +12V_CPU | the ATX connector to each memory slot, each PCI Express slot and each M.2 socket (a via for each group of pins) |
| +5V | 1 track on In6, 0.6 mm | the ATX connector along the top edge and down the phase column to the 14 stages' driver supply, 25 mA each |
| GND | In1, In4, In8 and both faces | |

### Power

The 2 EPS 8-pin connectors feed +12V_CPU to 14 phases. Each phase is an onsemi NCP303160 smart power
stage (60 A continuous at 300 kHz, 55 A at 1 MHz; 5 x 6 mm PQFN39) and a Coilcraft XAL1010 choke,
drawn from the stage's land pattern (`vrm.py`, onsemi case 483BF): the switch node's strip to the choke
by a 2.0 mm track (1.5 mm in the row), the choke's output into its plane through 5 vias in its pad,
the stage's lower and upper ground pads into the ground planes through 7 and 4, its VIN pad into
+12V_CPU through 4; the input capacitor above the stage, the bootstrap capacitor beside BOOT and
PHASE, the VCC capacitor beside VCC and PVCC, which 1 track joins to +5V. Until v0.4's third pass the
stage was TI's CSD95490Q5MC (75 A), whose datasheet prints no thermal resistance. 10 phases stand in a column left of the memory and 4 in a row
above the socket, between the 2 regions where the memory buses turn up to the slots' top pins. 12
phases make VDDCR_CPU (12 x 60 A for a 350 W processor at about 1.1 V, near 320 A), the row's last 2
VDDCR_SOC. A heatsink sits over each group; the left one is one piece with the rear I/O cover.

### Ports and headers

| What | Where (u, v) | Parts | Notes |
|---|---|---|---|
| ARGB header | (174, 7), top edge | J19, a 1 x 4 header without pin 3 (`PinHeader_1x04_Key3`) | +5V, DIN, key, GND; the controller's SPI stream through a 74AHCT1G125 to 5 V and 33 ohm |
| 12 V RGB header | (186, 7) | J20; Q15 to Q17 AO3400A | each colour switched to ground; 100 ohm into each gate, 100k holding it off in reset |
| Power and reset buttons | (203, 7.5), (217, 7.5) | SW1, SW2, C&K KSC6 | in parallel with the front panel's; 10k to the standby rail |
| Standby rail | (226, 22) | U6 TI LP5907-3.3 (v0.3: Diodes AP2112K-3.3) | +3V3SB from the 24-pin's +5VSB, alive whenever the supply is plugged in |
| CPU_FAN, CPU_OPT, PUMP | (174, 26), (187, 26), (200, 26) | J21 to J23, 4-pin fan headers | 12 V, ground, speed sense with 10k to 3.3 V, PWM |
| Fan controller | (192, 66), turned 90; the buffer at (181, 68) | U3 FAN31790, U7 SN74LVC07A | 5 PWM channels with speed sense on SMBus at 0x20 (ADD0 and ADD1 on ground); each open-drain PWM output drives a buffer of U7, open drain to 5.5 V, so the fan's own pull-up sets the level; strapped at power-up for 25 kHz, 1 s of spin-up, 100 % duty, and all fans to full after 30 s with no host transaction (SLVSIZ2, sections 6.1.7 and 6.1.8) |
| Slot power | (236, 240.5), bottom edge | J40, EPS 8-pin | +12V_SLOT for the 3 slots and SYS_FAN2 |
| Board controller | (208, 48), turned 180 | U2 STM32G0B1KBT6 | a USB device of the host, the fan controller's SMBus master, the RGB headers' driver and the status LEDs'; SWD on 4 test pads |
| Status LEDs | (202 to 211, 34.5) | D1 to D4 | CPU, DRAM, VGA, BOOT, each through 1k from a controller pin |
| BIOS flash | (177, 46) | U4 W25Q128JVSIQ, 16 MB | CS# held high by 10k, WP# and HOLD# by 47k (the flash drives them in quad mode, 100 uA at the most) |
| SYS_FAN1 | (207, 84) | J25 | |
| USB 3 front header | (224, 122), turned 180 | J24, 2 x 10 at 2.0 mm | Intel's 19-pin pinout; +5V on pins 1 and 19 |
| SATA ports | the right edge at v = 105, 124, 143, 210 | J36 to J39, Adam Tech SATA-A-PL-SMT-K | right angle, the faces flush with the edge (`SATA_7P_RA_SMT`); grounds joined now |
| CMOS battery | (196, 214) | BT1 CR2032 in a Keystone 3034; D5 BAT54CFILM; J31 CLR_CMOS | VBAT from the cell through 1k or from +3V3, whichever is higher; RTC_RST held at VBAT by 20k and 1 uF, the jumper clears it |
| Front panel | (194, 240), bottom edge | J32, 2 x 5 | Intel's front panel I/O pinout; 1k from +5V to each LED's anode (330 ohm in v0.3) |
| USB 2.0 header | (176, 240) | J33, 2 x 5 | 2 ports; +5V on pins 1 and 2 |
| SYS_FAN2 | (210, 239) | J34 | |
| TPM header | (140, 240) | J35, 2 x 7 | an SPI TPM module; +3V3 and ground joined now |

## Pin plan

The board controller, an STM32G0B1KBT6 in LQFP-32. Each function is ST's, from
`STM32_open_pin_data` (`mcu/STM32G0B1K(B-C-E)Tx.xml`); unlisted pins are unused.

| Pin | Port | Signal | Function |
|---|---|---|---|
| 4 | VDD | +3V3 | 100 nF and 4.7 uF |
| 5 | VSS | GND | |
| 6 | PF2-NRST | MCU_NRST | 100 nF; a test pad |
| 9 | PA2 | ARGB_DIN | SPI1_MOSI: the addressable stream, 3 SPI bits a LED bit |
| 13 | PA6 | RGB_G_PWM | TIM3_CH1 |
| 14 | PA7 | RGB_R_PWM | TIM3_CH2 |
| 15 | PB0 | RGB_B_PWM | TIM3_CH3 |
| 16 | PB1 | LED_CPU | GPIO |
| 17 | PB2 | LED_DRAM | GPIO |
| 18 | PA8 | LED_VGA | GPIO |
| 22, 23 | PA11, PA12 | (the host's USB, later) | USB_DM, USB_DP |
| 24 | PA13 | MCU_SWDIO | SYS_SWDIO; a test pad |
| 25 | PA14-BOOT0 | MCU_SWCLK | SYS_SWCLK; a test pad |
| 26 | PA15 | LED_BOOT | GPIO |
| 29 | PB5 | FAN_ALERT | EXTI5, the fan controller's alert; 10k to 3.3 V |
| 30 | PB6 | SMB_SCL | I2C1_SCL; 4.7k to 3.3 V |
| 31 | PB7 | SMB_SDA | I2C1_SDA; 4.7k to 3.3 V |

Shared resources: the 3 RGB colours on 1 timer (TIM3), so their PWM runs together; 1 interrupt input
(EXTI5) and no other on line 5; no analog input; the 5 V parts it meets (the ARGB buffer, the fan
headers) are behind the 74AHCT1G125 and the SN74LVC07A, never on a controller pin.

## Bill of materials

| Ref | Part | Why |
|---|---|---|
| U1 | AMD sTR5 socket (LGA 4844) | Threadripper 7000 and 9000; the footprint's lands from the package size and the land pitch, the housing, frame and cooler holes estimates |
| J1-J4 | Amphenol DDR516112010E | DDR5 RDIMM, 287 contacts; the only DDR5 socket drawing found is SMT, and its pads route from both rows |
| J5-J7 | Samtec PCIE-164-02-F-D-TH | PCI Express x16, through hole; 2.4 A a contact (Samtec's catalog, page 1), named for PCI Express 3.0; Samtec's recommended layout is the hole pattern the footprint draws; the pad size (1.00 mm) is an estimate. Molex 87715-9306 until v0.4's third pass, 1.1 A |
| J8, J9 | ATTEND 123A-42M02 | M.2 Key M, Gen5, 4.2 mm, 1 A a power pin (its drawing, sheet 1), with a 2280 standoff (H10, H11; 2.5 mm high now); Foxconn 2E0BC2x-S64BM until v0.4's third pass, the same land pattern |
| Q1-Q14 | onsemi NCP303160MNTWG | 60 A smart power stage with current and temperature monitors, 5 x 6 mm PQFN39 (v0.4, third pass): onsemi prints its junction maximum (150 C, table 2, page 4) and its theta J-ambient on a 2S2P board (16 C/W, table 3, page 5), which TI's CSD95490Q5MC (75 A, v0.1 to v0.4's second pass) does not; 60 A is still over the README's 27 A a phase, and VIN is rated to 20 V, past +12V_CPU's 12.6 V |
| L1-L14 | Coilcraft XAL1010-221MED, 220 nH | 10 x 10 mm choke in KiCad's library; v0.4 draws the value fitted (the XAL1010 has no 150 nH part, v0.3's value) |
| C100-C113 | 100 nF 0402 | each stage's bootstrap |
| C120-C133 | 1 µF 0402 | each stage's driver supply |
| C140-C153 | 22 µF 1206 | each stage's input |
| J10 | Molex 39281243 (Mini-Fit Jr 5566-24A) | 24-pin ATX; 9.0 A for 1 contact (its part data sheet, page 2), 6 A with 24 carrying (PS-5556-001, table 3) |
| J11, J12 | Molex 1724470208 (Mini-Fit Jr., vertical, 8 circuits, no pegs) | EPS 8-pin, 2 for 350 W; 9.0 A a contact (its part data sheet, page 2), on KiCad's 5566-08A footprint (the same 4.20 mm grid; Molex's drawing is not kept). Until v0.4's third pass a 5566-08A with no part number: Molex's sheet for 39281083 could not be fetched from this machine |
| J40 | Molex 1724470208 | the slots' EPS 8-pin (v0.4, fourth pass), as J11 and J12 |
| J13, J14 | Pulse JK0654219NL | gigabit RJ45 with magnetics and 2 LEDs; KiCad's footprint with its legend cut at the board edge the jack's face stands past |
| J15-J18 | Molex 48406-0003 | 2 USB 3 Type-A stacked; KiCad's footprint is named for 48406-0001, the same series (Molex's drawing is not kept) |
| H1-H9 | ATX mounting holes | 3.96 mm in an 8 mm ground ring |
| HS1, HS2 | the board's own heatsinks | over the 2 groups of phases; the left one merged with the rear I/O cover |
| U2 | ST STM32G0B1KBT6 | the board controller (v0.3); "Pin plan" |
| U3 | TI FAN31790SZFPR | 6-channel PWM fan controller with speed sense, LGA-28 (v0.4, fourth pass; Microchip's EMC2305, v0.3, has no printed junction limit) |
| U7 | TI SN74LVC07APWR | 6 open-drain buffers, outputs to 5.5 V: the fans' PWM lines (v0.4, fourth pass) |
| U4 | Winbond W25Q128JVSIQ | the BIOS flash, 16 MB, SOIC-8 208 mil (v0.3); WP# and HOLD# pulled up by 47k from v0.4 |
| U5 | 74AHCT1G125 | the ARGB stream to 5 V (v0.3) |
| U6 | TI LP5907MFX-3.3/NOPB | the 3.3 V standby rail (v0.3); from v0.4 the LP5907 in place of Diodes' AP2112K-3.3, the same SOT-23-5 pins: TI bounds its load transient (SNVS798Q 5.5, page 6), Diodes gives the AP2112's as a typical figure only |
| Q15-Q17 | AO3400A | the 12 V RGB header's 3 colours (v0.3) |
| D1-D4 | LED 0603 | status: CPU, DRAM, VGA, BOOT (v0.3) |
| D5 | ST BAT54CFILM | VBAT from the cell or the 3.3 V rail (v0.3); from v0.4 ST's part in place of Diodes' BAT54C-7-F: ST prints the reverse current's maximum hot, 100 uA at 30 V and 100 C (DocID5505 Rev 12, table 4, page 2), Diodes only at 25 C |
| BT1 | CR2032 in a Keystone 3034 | the CMOS battery (v0.3); the cell fitted is ANSMANN's HyCell CR2032, open circuit 3.0 to 3.4 V new (its specification, page 1), from v0.4 |
| SW1, SW2 | C&K KSC623GLFG | power and reset (v0.3); gold contacts from v0.4: the pull-up's 0.34 mA is under silver's 1 mA least (C&K KSC catalog, page 1) |
| J19 | 1 x 4 header, pin 3 left out | ARGB (v0.3) |
| J20 | Samtec TSW-104-07-L-S | 12 V RGB (v0.3); 4.3 A a pin with the least of its mates (Samtec's catalog page); Samtec solders it lead-free by a wave only |
| J21-J23, J25, J34 | 4-pin fan headers | CPU_FAN, CPU_OPT, PUMP, SYS_FAN1, SYS_FAN2 (v0.3) |
| J24 | Samtec TMM-110-03-L-D-020 | USB 3 front (v0.3); 2.0 mm, 3.3 A a pin, position 20 left out as the key; no shroud |
| J31 | Sullins PRPC002SAAN-RC | CLR_CMOS (v0.3) |
| J32 | Sullins PRPC005DAAN-RC | front panel (v0.3); 3 A a contact (drawing 11636) |
| J33 | Sullins PRPC005DAAN-RC | USB 2.0 (v0.3) |
| J35 | Sullins PRPC007DAAN-RC | TPM (v0.3) |
| J36-J39 | Adam Tech SATA-A-PL-SMT-K | SATA, right angle (v0.3); 1.5 A a contact (Adam Tech's SATA series pages, page 1), in `parts.csv` from v0.4 |
| R300-R367, C300-C310, TP1-TP4 | 0402 and 0603 passives, test pads | the parts round the above (v0.3) |

KiCad's 3D library has no body for the Mini-Fit Jr headers or the stacked USB receptacle;
`models/make_models.py` draws them with the socket, the slots, the M.2 socket, the power stage and
the heatsinks. What sits in a socket or a slot for the pictures (a processor, 4 memory modules, 2
drives) is drawn with it and is not on the BOM.

## Working on this board

Run the commands from this folder. From the series folder, name `v0.1` instead of `.`.

```sh
workcenter design design.py                                              # the KiCad project; nothing is left to route
workcenter gates . --report docs/gates.md                                # ERC, DRC, SIM, EXPORT
python3 models/fetch_library_bodies.py basalt.kicad_pcb ~/kicad-bodies   # KiCad's bodies the board names
KICAD10_3DMODEL_DIR=~/kicad-bodies workcenter pictures .                 # the pictures, from pictures.json
```

`design.py` writes `footprints/basalt.pretty` and `symbols/basalt.kicad_sym` from their scripts
before it builds the board; `python3 models/make_models.py` writes the 3D bodies.

## Decisions

- **The air at +50 C** (v0.4). The board stands in a desktop case beside its ATX supply; the hottest
  air the ATX design guide asks that supply to run in is the hottest the board's parts are held at
  (Intel 336521 rev 2.1a, section 7.1, page 71). No document the series holds gives a case's inner
  air lower than that.
- **The commercial rating pack** (v0.4, fourth pass). Chosen for what the board is (Specification),
  before any line was judged under it. It is not looser everywhere: it holds a connector's contact
  to 0.70 and a coil's heating current to 0.60 of the maker's figure, which NASA's pack does not, and
  that is what found the RGB header and the slots over their contacts' share.
- **The slots fed by a connector of their own** (v0.4, fourth pass). The alternative, slots held under
  the CEM's 75 W, is no x16 slot for a graphics card.
- **The front panel's LED resistors 1k** (v0.4). The case's LED pins are the user's: a pin shorted
  to ground puts +5V across the resistor. 330 ohm 0402 then takes 1.34 of its rating; 1k takes 0.44
  and still lights a case LED at about 3 mA.
- **Gold-contact buttons** (v0.4). The pull-up passes 0.34 mA, under the silver contact's least
  current (1 mA) and inside the gold's (0.1 mA).
- **The 12 V RGB header rated 1 A a colour** (v0.4). The switches' heat and the header's contacts
  are held at that current; a strip that draws more needs its own supply.

- **The ports' nets routed by the project's own grid router** (v0.3). FreeRouting given only these
  nets finished in 0.3 s with none routed, every time, on this board; it did route
  Via's smaller boards. `gridroute.py` searches F.Cu and B.Cu together and places a via
  where both layers and every inner layer are clear; it joins all 51 nets.
- **A board controller of the board's own** (v0.3). Desktop boards drive their RGB headers from a
  small controller that the host sees as a USB device; Basalt's also masters the fan controller's
  SMBus and drives the status LEDs, so 1 part answers to the host for all of them.
- **A fan controller, not a Super I/O** (v0.3). The controller (an EMC2305 then, a FAN31790 now) holds each fan to a speed by itself on
  SMBus, in 4 x 4 mm both; a Super I/O does that and much else on a bus the processor's map does not
  name yet.
- **A 3.3 V standby rail** (v0.3). The power button must work with the board off; its pull-up and the
  battery's backup take +3V3SB from the 24-pin's +5VSB.

- **The buses drawn, not routed** (v0.2). 576 traces whose order is known from both ends: paired
  in order on each layer, they cannot cross, and each gap of the land array carries 1 trace a
  layer. A router would take minutes for what the rules draw in 2.4 s, and would not leave the
  regular combs the pictures show.
- **1 slot a channel** (v0.2). The platform has 4 channels; 2 slots a side is what microATX leaves
  room for, and 1 slot a channel keeps every trace point to point.
- **A layer for each pin row** (v0.2). Each of a slot's 2 rows is a pairing of its own; 4 layers a
  side carry the 2 slots' 4 rows.

- **Every supply in a pour, none routed** (v0.1). FreeRouting given +12V, +3V3, +12V_CPU and +5V as
  tracks ran 20 minutes without finishing its first pass, twice; its tracks would also have taken the
  paths the memory and PCI Express buses need. `supply.py` draws them, and the DRC finds 0
  unconnected. A plane net goes to a router as 1 pin, so a later version's route keeps clear of its
  vias and connects none of them.
- **Black, opaque mask; immersion silver** (v0.1). A translucent mask over the copper pours rendered
  brown, and gold pads glared yellow on black. Immersion silver is flat enough for the socket's
  0.94 mm lands.
- **The board in 10 layers** (v0.1). 4 ground and power planes and 6 routing layers: the memory needs
  4 routing layers a side (one per pin row), the PCI Express escape 5 more under the socket's bottom
  edge; fewer would not carry the 4844-land array's escape. Real TRX50 boards use 10 to 12.
- **4 phases on top, 10 on the left** (v0.1). 6 on top put the row's outer chokes on the paths the
  memory buses take up to the slots' top pins.
- **The cooler holes 105 x 46 mm** (v0.1). The TR4 family's pattern is reported as 105 by 65.2 and
  46; 65.2 puts 2 holes in the memory buses' combs. The holes are estimates either way.
- **A stand-in pin map** (v0.1). AMD's is under NDA; `pinmap.py` lays out one the way a processor's
  is, and a licensee replaces `assign()` with AMD's table.

## Open items

What keeps v0.4 RED after its fourth pass, each with the document, the decision or the tool change that
would settle it:

- **U1, the sTR5 socket** (1 SIM line, 1 ratings line). No maker publishes an sTR5 (or SP6) socket's
  documents: AMD, Lotes and Foxconn keep them under NDA. Lotes' socket introduction (2023-01-31,
  marked confidential, on a distributor's site) gives its SP6 socket, LGA 4844 and the same 0.94 x
  0.81 mm pitch, 1.4 A max. per pin and -55 to 110 C operating, under no part number; it is not the
  maker's public document. Missing: a public sTR5 or SP6 socket data sheet that names its part
  number, its contact current and its operating temperature.
- **Q1 to Q14 and L1 to L14, the phases, and J11 and J12, their supply** (44 SIM lines: 1 for each of the 30
  parts and, under `--strict`, 1 more for each stage). All ask the
  processor's current. AMD keeps VDDCR_CPU's and VDDCR_SOC's voltages and current limits (TDC, EDC)
  under NDA. The designer's estimate is about 27 A a phase, 350 W at about 1.1 V over 12 phases; no
  document stands behind the voltage, so it is stated in no file and judges nothing. What it would
  mean, if AMD's figures confirmed it: a stage may rise 75 C (125 C, table D1-2, page 40, less the
  50 C air), 75 / 16 C/W = 4.7 W on onsemi's 2S2P board (NCP303160/D, table 3, page 5), where figure 8
  draws close to 3 W by eye; the chokes would fail, since the pack allows 0.60 of the XAL1010-221's
  41.0 A, 24.6 A, so they would need a larger choke or 14 core phases. A stage also asks VCC's
  greatest supply current, and onsemi's table 5 prints it only as typical figures (8 mA not
  switching). Missing: AMD's electrical data for the socket, and onsemi's greatest supply current.
- **J1 to J4, the memory slots** (4 SIM lines, 4 ratings lines). Amphenol's site refuses this machine
  (HTTP 403) and its distributors' copies did not answer, so no sheet of DDR516112010E is kept.
  Molex's 2044731134 is a DDR5 RDIMM socket with a sheet that could be fetched (1.0 A a contact), but
  the sheet has no land pattern, and the slots' 288 pads carry the memory buses. Missing: Amphenol's
  product specification for the DDR516 series, downloaded by hand.
- **J10 and J40, the 24-pin and the slots' EPS connector** (22 ratings lines, 2 SIM lines). Until
  2026-12-22 each contact was held to the 9.0 A of Molex's part data sheet, which is 1 contact's. Molex's
  product specification rates the series by circuit size (PS-5556-001 rev. H, table 3, sheet 8): at 18 AWG,
  6 A a contact with 24 circuits (the brass column: Intel's guide asks an HCS terminal there, page 55)
  and 6 A with 8 (the phosphor bronze column, the least, since the guide names no terminal for this
  plug). The pack allows 0.70 of it, 4.2 A. Over it: the 24-pin's +12V at 5.9 A in each of 2 contacts,
  its +3V3 at 4.5 A in each of 4, its returns at 4.4 A in each of 8, and J40's 8 contacts at 4.4 A. No
  other header of that pin-out has more contacts, so the loads decide. 3 ways, and the choice is the
  owner's: a 12 V input of its own for the memory, the fans and the RGB header, with its own area on In5;
  smaller ratings of Basalt's own, for example 1.0 A a memory slot, 0.7 A a fan and 0.5 A an RGB
  colour (8.3 A on +12V), 2.4 A an M.2 socket (16.8 A on +3V3) and 0.7 A less from J40; or a supply
  whose terminals and wire Molex rates higher, named in this README as a requirement.
- **BT1, the CMOS cell's holder** (1 ratings line). Its facts would be a connector's, whose contact
  current Keystone prints nowhere for the 3034. TE's 1775485-2 has a rating (7 A) and no land pattern
  this machine could fetch. Missing: a CR2032 holder's sheet with both, or a kind of facts for a cell.

Candidates for v0.5, from v0.3's work:

- The PCI Express and M.2 lanes, with the host transmitters' AC capacitors. Tried on a copy of v0.3
  (`../LOOP.md`, pass 12): the grid router joins 151 of the 234; the M.2 lanes need a trunk beside
  the slots drawn by rule, as the memory's combs are, before the slots' lanes fill the way.
- The processor's slow signals: the SATA pairs (lanes in SATA mode), USB 2.0 to the headers and the
  board controller, SPI to the flash and the TPM, the buttons, VBAT and RTC_RST, the drive LED.
- The rear I/O's controllers, on the processor's remaining lanes.
- The board controller's firmware.
- Length tuning inside each memory byte lane (12.3 mm at most).
- The sheet: the ports' parts sit in the shelves one by one, and their wires run long; each port's
  parts belong in a block of their own, as each phase's are (P24 step 4).

On the bench and elsewhere:

- The socket's housing, frame and cooler holes, and the land pitch, against a socket drawing (Lotes,
  Foxconn; NDA).
- AMD's pin map in place of the stand-in.
- The SATA plug's polarity against the part bought (its maker draws left and right variants).
- Not ordered.
