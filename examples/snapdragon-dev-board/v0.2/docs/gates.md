# Gates report — Wyvern v0.2

The 4 gates on Wyvern v0.2, in their order: ERC on the schematic, DRC on the routed board at PCBWay's
standard limits, every simulation deck at every corner, and the fabrication outputs. `workcenter
gates . --report docs/gates.md` runs them and rewrites the table below; the sections after it say
what each gate held the board to.

## Wyvern

<!-- workcenter gates wyvern -->
| Gate | Status | Summary |
|---|---|---|
| ERC | pass | 0 errors, 0 warnings |
| DRC | pass | 0 errors, 0 warnings (0 unconnected, 0 parity), legend (fab pcbway-standard): 0 fail, 0 not judged |
| SIM | fail | 12 decks, 570 corner runs, 2 failures |
| EXPORT | not run | an earlier gate was red |

rating pack commercial-rome-toolkit-1993-level-iii: Rome Laboratory, Systems Reliability Division, U.S. Air Force Materiel Command, Rome Laboratory Reliability Engineer's Toolkit, April 1993, https://reliabilityanalytics.com/Rome_Laboratory_Reliability_Engineers_Toolkit.pdf

RATINGS not held: 2 fail (workcenter ratings .)

RED on 2026-12-22: `workcenter gates` with KiCad 10.0.8, ngspice 42.
<!-- /workcenter gates wyvern -->

## Simulation

Each deck stands in for its parts with their datasheets' worst numbers and runs at every corner of
the board's 1 % resistors, C30, C31 and C42 at 50 % either way, a cable from 0.5 to 1.5 m, 32 Monte
Carlo draws and 0 and 40 C (`sim/corners.json`). The bounds in `sim/<deck>.expect.json` come from
the datasheets each deck names.

<!-- workcenter decks wyvern -->
| Deck | What it simulates | Bounds | Corner runs | Result |
|---|---|---|---|---|
| `sim/load_step_u4.cir` | +3V3 when its load steps from nothing to the 0.53 A ratings.json and the facts state on it (sim/u4_heat.cir's sum) at 1 A/us, TI's own test (SLVSE95B, figure 24, page 13), and back | 2 | 72 | pass |
| `sim/mcu_control.cir` | The Snapdragon resets the RP2350 and puts it in its bootloader through U7 and U8, 74LVC1G07 open-drain buffers on the module's 1.8 V. Each output low is 0.45 V at most sinking 4 mA at VCC 1.65 V (SN74LVC1G07 datasheet SCES296AG, VOL): 112.5 Ohm | 6 | 70 | pass |
| `sim/som_i2c.cir` | The Snapdragon's I2C on the pins (SOM_I2C_SDA, SOM_I2C_SCL: APPS_I2C on the module's AA16 and AA15, the header's SDA and SCL), pulled up by R40 and R41, 2.2k, to +1V8 (the module's VCC_OUT_IO) | 3 | 42 | pass |
| `sim/sys_rail_high.cir` | +5V at its highest: VREF at its 1.212 V maximum (SLVSH28A, 6.5), and the FB pin sinking its most: 100 nA of leakage (IFB_LKG) and 0.3 uA of the cable-droop current (IFB_CDC; ISP and ISN are tied together, so the CDC current is at its 0 mV figure), which R30 must carry too | 1 | 54 | pass |
| `sim/sys_rail_low.cir` | +5V, the module's supply, at its lowest | 1 | 54 | pass |
| `sim/tlv62569a_model.cir` | The fitted TLV62569A model (models/tlv62569a_fit.lib) against its datasheet's rows (TI SLVSE95B): the output at rest and the load transient of figure 24 (page 13): 5 V in, 1.8 V out by 200k over 100k, 22 uF, 0 to 1 A at 1 A/us | 3 | none: the fitted model at the datasheet figure's own conditions, 25 C and the figure's parts | pass |
| `sim/u3_heat.cir` | U3's heat: the TPS552892 (SLVSH28A) giving the module and U4 their most | 1 | 34 | pass |
| `sim/u4_heat.cir` | U4's heat: the TLV62569A (SLVSE95B) giving +3V3 its most, 0.53 A, at its highest, 3.45 V. +3V3's load, each at its facts' greatest current or ratings.json's: the RP2350's VREG_VIN 200 mA, IOVDD 100 mA, QSPI_IOVDD 20 mA, USB_OTP_VDD 6.05 mA, ADC_AVDD 0.14 mA, VREG_AVDD 0.22 mA; the flash 25 mA; U2's VCC33 0.9 mA; the 3V3 pins 150 mA; D1 3.5 mA, R37, R4 and R8 0.7 mA, R46 with R47 6 uA: 506 mA, taken as 530 mA. Efficiency: 95.9 % at 0.52 A, figure 12 (page 11, 3.3 V out, 5 V in; library/facts/ti-tlv62569a.json says how it was read) | 1 | 34 | pass |
| `sim/u5_heat.cir` | U5's heat: the RP2350A (datasheet f6dffdf503a8) at every limit of its supplies at once, +3V3 at its highest, 3.45 V. Pages are the PDF's | 1 | 33 | pass |
| `sim/vbus_pdn.cir` | VBUS, the converter's input, as U3 draws from it: a USB-C charger behind its cable, C30 and C31 at U3's input, and the damper C42 with R45 | 1 | 69 | pass |
| `sim/vbus_uvlo_high.cir` | Where U3 starts, at the latest: as vbus_uvlo_low.cir, with VUVLO at its 1.26 V maximum (SLVSH28A, 6.5): the highest VBUS it may need before it starts | 1 | 54 | pass |
| `sim/vbus_uvlo_low.cir` | Where U3 starts, at the earliest | 1 | 54 | pass |

- thermal D1: held by its operating ambient: the board's greatest ambient 40 C (the greatest ambient ratings.json states) is at or under 85 C (Operating temperature range, Tamb (absolute maximum ratings, AlInGaP technology), vishay/vlmo1300.pdf, Rev. 1.6, 30-Mar-2023, p 2); ratings holds every line of it: 3.5 mA of 23.5 mA (0.782 of it at 40 C by its derating curve (Fig. 1 - Forward Current vs. Ambient Temperature, the upper curve (super red, soft orange, yellow, yellow green), p 5)); read once: the facts vishay-vlms1300-vlmg1300.json
- thermal D2: held by its operating ambient: the board's greatest ambient 40 C (the greatest ambient ratings.json states) is at or under 85 C (Operating temperature range, Tamb (absolute maximum ratings, AlInGaP technology), vishay/vlmo1300.pdf, Rev. 1.6, 30-Mar-2023, p 2); ratings holds every line of it: 3.5 mA of 23.5 mA (0.782 of it at 40 C by its derating curve (Fig. 1 - Forward Current vs. Ambient Temperature, the upper curve (super red, soft orange, yellow, yellow green), p 5)); read once: the facts vishay-vlms1300-vlmg1300.json
- thermal D3: held by its operating ambient: the board's greatest ambient 40 C (the greatest ambient ratings.json states) is at or under 80 C (Operating temperature range, Tamb (absolute maximum ratings, InGaN technology), vishay/vlmo1300.pdf, Rev. 1.6, 30-Mar-2023, p 2); ratings holds every line of it: 1.12 mA of 16.2 mA (0.809 of it at 40 C by its derating curve (Fig. 1 - Forward Current vs. Ambient Temperature, the lower curve (true green, blue), p 5)); read once: the facts vishay-vlmb1300.json
- thermal U2: held by its operating ambient: the board's greatest ambient 40 C (the greatest ambient ratings.json states) is at or under 70 C (TA, Operating free-air/ambient temperature (HD3SS3220), ti/hd3ss3220.pdf, SLLSES1E, p 5); ratings holds every line of it: pin 1 (CC2) on USB_CC2 405 uA of 225 mA, pin 2 (CC1) on USB_CC1 405 uA of 225 mA, pin 11 (DIR) on HD_DIR 18 uA of 1.6 mA, pin 26 (SCL/OUT2) on LED_3A 1.12 mA of 1.6 mA; read once: the facts ti-hd3ss3220.json
- thermal U6: held by its operating ambient: the board's greatest ambient 40 C (the greatest ambient ratings.json states) is at or under 85 C (Ambient Temperature, Operating TA, Industrial, winbond/W25Q128JV_RevM.pdf, Revision M, p 61); ratings holds every line of it: 8 lines; read once: the facts winbond-w25q128jvpiq.json
- thermal U9: held by its operating ambient: the board's greatest ambient 40 C (the greatest ambient ratings.json states) is at or under 125 C (TA, Operating Free Air Temperature (6.3, Recommended Operating Conditions), TI TPD2E2U06 datasheet (Via's references index entry ti-sllseg9c, not kept in library/), SLLSEG9C, p 4); ratings holds every line of it: its steady heat is its reverse current, at most 10 uA at 5.5 V (p 4) times 3.6 V and 3.6 V across its 2 diodes, 72 uW, which lifts its junction 2 x 308.3 C/W x 72 uW = 0.044 C over the air (RthetaJA, Junction-to-ambient thermal resistance, DCK (6.4, Thermal Information), p 4); read once: the facts ti-tpd2e2u06.json
- thermal: 5 parts of the board carry a thermal figure in their facts: U3, U4, U5, U7, U8; sim/thermal.json names 5 of them; 6 parts asked and not bounded: U1, U3, U4, U5, U7, U8, 5 of them judged; 6 held by their operating ambient: D1, D2, D3, U2, U6, U9; 5 exempt by nature (fewer than 2 nets, or a switch or a jumper), 77 passives covered by ratings; 2 copper and no fitted part, not asked: TP1, TP2; 4 connectors held by their contacts: J1, J2, J3, J4
- thermal U3: junction 107.71 C as written (27 C), 120.71 C at its worst of 35 runs (40 C); limit 125 C; theta_ja 43.4 C/W: its facts name no JEDEC board it was measured on, so the junction takes it 2 times: SPRA953D gives as much as a 50 % RthetaJA variation between the 1s and 2s2p boards, the 2s2p figure half the 1s one at that shift (section 1.2, figure 1-1, page 3: SOIC 8 Cu, 216 and 108 C/W); a board unlike the test board changes it (SPRA953D, section 1.1, page 2); read once: the facts ti-tps552892.json, commercial-rome-toolkit-1993-level-iii rule junction.ic
- thermal U4: junction 85.024 C as written (27 C), 98.024 C at its worst of 35 runs (40 C); limit 125 C; theta_ja 142.8 C/W: its facts name no JEDEC board it was measured on, so the junction takes it 2 times: SPRA953D gives as much as a 50 % RthetaJA variation between the 1s and 2s2p boards, the 2s2p figure half the 1s one at that shift (section 1.2, figure 1-1, page 3: SOIC 8 Cu, 216 and 108 C/W); a board unlike the test board changes it (SPRA953D, section 1.1, page 2); read once: the facts ti-tlv62569a.json, commercial-rome-toolkit-1993-level-iii rule junction.ic
- thermal U5: junction 96.365 C as written (27 C), 109.36 C at its worst of 34 runs (40 C); limit 125 C, and its facts give no recommended operating junction (`junction_operating`); theta_ja 40.542 C/W: its facts name no JEDEC board it was measured on, so the junction takes it 2 times: SPRA953D gives as much as a 50 % RthetaJA variation between the 1s and 2s2p boards, the 2s2p figure half the 1s one at that shift (section 1.2, figure 1-1, page 3: SOIC 8 Cu, 216 and 108 C/W); a board unlike the test board changes it (SPRA953D, section 1.1, page 2); read once: the facts raspberrypi-rp2350a.json, commercial-rome-toolkit-1993-level-iii rule junction.ic
- thermal U7: junction 27.03 C as written (27 C), 40.031 C at its worst of 71 runs (40 C, R8 -1 %, R4 -1 %, R9 -1 %); limit 125 C, and its facts give no recommended operating junction (`junction_operating`); theta_ja 371 C/W: its facts name no JEDEC board it was measured on, so the junction takes it 2 times: SPRA953D gives as much as a 50 % RthetaJA variation between the 1s and 2s2p boards, the 2s2p figure half the 1s one at that shift (section 1.2, figure 1-1, page 3: SOIC 8 Cu, 216 and 108 C/W); a board unlike the test board changes it (SPRA953D, section 1.1, page 2); read once: the facts ti-sn74lvc1g07.json, commercial-rome-toolkit-1993-level-iii rule junction.ic
- thermal U8: junction 27.027 C as written (27 C), 40.027 C at its worst of 71 runs (40 C, R8 -1 %, R4 -1 %, R9 -1 %); limit 125 C, and its facts give no recommended operating junction (`junction_operating`); theta_ja 371 C/W: its facts name no JEDEC board it was measured on, so the junction takes it 2 times: SPRA953D gives as much as a 50 % RthetaJA variation between the 1s and 2s2p boards, the 2s2p figure half the 1s one at that shift (section 1.2, figure 1-1, page 3: SOIC 8 Cu, 216 and 108 C/W); a board unlike the test board changes it (SPRA953D, section 1.1, page 2); read once: the facts ti-sn74lvc1g07.json, commercial-rome-toolkit-1993-level-iii rule junction.ic
<!-- /workcenter decks wyvern -->

- `sys_rail_low`, `sys_rail_high`: the TPS552892's feedback divider, R30 over R31, holds +5V inside
  the module's 4.8 to 5.2 V (VOSM6490 datasheet) at the reference's and the FB pin's limits
  (SLVSH28A, 6.5): 4.85 to 5.18 V.
- `vbus_uvlo_low`, `vbus_uvlo_high`: R34 over R35 on EN/UVLO start the converter between 3.50 and
  3.79 V of VBUS, inside the 3.0 to 4.0 V the decks hold: above the converter's own 3.0 V floor
  (SLVSH28A, 6.3), below the 4.0 V the board must start from (a USB-C source's 4.75 V less the drop
  of a cable carrying 3 A).
- `vbus_pdn`: the USB input's peak impedance with a USB-C cable of 0.5 to 1.5 m, C30, C31 and the
  damper (C42 with R45), stays under the converter's input resistance at its most negative, VIN /
  3 A at 4.0 V (1.33 ohm), and gives the frequency plan its resonance and Q.
- `som_i2c`: the Snapdragon's I2C on the pins rises in 300 ns or less with 100 pF on it, and its low
  level and sink current stay inside UM10204's Fast-mode limits for a bus under 2 V.
- `load_step_u4`: +3V3 stays inside 3.135 to 3.6 V, the narrowest supply range of the parts on it (the
  RP2350's USB_OTP_VDD, the HD3SS3220's VCC33), while its whole load steps on and off at 1 A/us.
- `tlv62569a_model`: U4's fitted model against TI's figure 24, at the figure's own parts.
- `u3_heat`, `u4_heat`, `u5_heat`: each part's greatest power, which the SIM gate turns into a junction.
- `mcu_control`: the Snapdragon's buffers (and BOOT) pull the RP2350's RUN and QSPI_SS below its
  0.8 V input low (RP2350 datasheet, Table 1683) against its pull-ups at their strongest.

Each resistor of a deck drifts with temperature by its maker's most (YAGEO's 100 ppm/C, Panasonic's 250), the 2
of a divider apart. The buck-boost's loop (R32, C41) is not simulated: TI publishes no model of the TPS552892.

## Schematics

One sheet (A0), drawn with wires in blocks the way the signal flows (`lay_out_schematic` in
`design.py`): each IC or connector with its own parts, a label for a net that joins 2 blocks. The
module's 662 pins are drawn as 13 banks, one for each interface, named from the OSM standard and,
for the 64 the board uses, from Vantron's datasheet (`symbols/make_symbols.py`, `osm_l_pins.csv`).

## DRC warnings

None. The 2 dangling vias of the earlier passes (QSPI_SD0's and GP25's escapes beside the RP2350) are gone:
`core_rail` leaves those 2 pins to the router.

## Pull check

`check_pulls` is on (Via's PROCESSES.md P16 step 5). Every control input has a resistor to a
rail or a driver, or is named in `defined_nets` with what holds it: the module's power, reset and
recovery keys and its SD command and card-detect lines (each pulled up on the module, PU 10K in
Vantron's pin table); the RP2350's own pull-ups on RUN, QSPI_SS, SWCLK and SWDIO; the converter's
EN/UVLO divider from VBUS; the HD3SS3220's VBUS_DET through R36; the Snapdragon's SD clock; and each
GPIO on the pins (firmware or Linux sets it).

## Fabrication outputs

`workcenter export .` writes `build/fab/`: the Gerbers of all 6 copper layers, masks, pastes,
silkscreens and the outline; the drill files; the positions; the BOM. The board file carries the 6
layer, 1.6 mm stackup (`kicadgen`'s 7628 prepregs, 35 um outer and 15 um inner copper; black masks,
white legends and ENIG, from `WyvernDesign` in `design.py`) and PCBWay's standard limits as
`wyvern.kicad_dru` (`rules/pcbway-standard.kicad_dru`): 0.1 mm track and gap, 0.15 mm hole and
ring, legend 0.8 mm high and 0.15 mm stroke; the board keeps 0.127 mm tracks, 0.11 mm gaps and
0.2 mm from copper to a hole. The vias under the module are tented: an open via
beside an LGA pad draws its solder away.

## Routing

`workcenter design design.py --route --router freerouting --passes 40 --timeout 3000`: FreeRouting 1.9.0, 2 rounds,
901 segments and 66 vias of its own in 20 minutes, on top of the copper `design.py` draws by hand (the
input's 3 A and the 5V pin in `vbus_input`; the buck-boost's and the buck's power pads in `power_stage` and
`buck_stage`; the SuperSpeed lane, the receptacle's B row and the mux's control vias in `usb_lane`; v0.1's RP2350
copper, turned, and the debug pads in `core_rail`; the module's 178 vias in `module_fanout`; the 5 V plane's lines
in `five_volt_spine`). 0 unconnected, 0 DRC errors, 0 warnings; the 5 V plane on In3 is 1 piece.

The default router, `auto`, stops FreeRouting at 900 s, before it ends here, and hands the board to Tracewright,
which joined every net but ran VBUS on 0.1 mm tracks and cut the 5 V plane in 2 (2026-12-22): VBUS and the plane's
lines are now drawn by hand, and FreeRouting is given its time.
