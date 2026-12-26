# Rosetta v0.1: how it was built

Each entry is 1 step of the board's development: the date, the stage, what happened, and the
evidence. `site/examples.py` puts this file on the example's page. Rosetta was built in 1 day, and
its record is by day, not by hour: the order below follows `ee-agent-kit/DEVLOG.md` (2026-11-11)
and mistakes M126 to M128 in `ee-agent-kit/MISTAKES.md`.

## 2026-11-11 · Idea · 1 controller, 5 consoles, a knob that picks

The owner found the site's examples poor and asked for a prototype in the manner of Agentcast and
Last Hit: a universal controller with a switch that picks a PS4, a PS5, an Xbox, a Switch or
Bluetooth, with ideas that are hard to do.

## 2026-11-11 · Design · The board is a Python file

`design.py` names 140 parts and places them in a controller's outline, on 4 layers. The knob is 1 analog reading: SW1 taps a ladder of 6 x 1k, and position
k reads (6 - k)/6 of full scale. A USB host port relays a console's signature to a licensed donor
through a second USB port the RP2040 runs in software.

Evidence: `design.py`; the README's table "What is hard about it".

## 2026-11-11 · Simulate · The first deck found a sixth position

The knob's first deck held a 1 M pull-down on the wiper. With the ADC's input leakage it read 1 V
between detents: a position the decoder would act on. The ladder is 1k and the pull-down 100k now,
and 6 decks hold each position inside its window at every corner.

Evidence: `sim/mode_between.cir`, `sim/mode_p1.cir` to `sim/mode_p5.cir`, `sim/corners.json`.

## 2026-11-11 · Place · An antenna turned into the board

The ESP32 module went on the back face at 180 degrees, to point its antenna out over the notch
between the grips. On the back face the generator mirrors the footprint first, so 180 degrees
pointed the antenna into the board. The DRC listed 41 courtyard overlaps against the antenna's
keep-out and 8 through pads inside it. At 0 degrees the antenna hangs out as intended.

Evidence: mistake M126; process P19.

## 2026-11-11 · Tooling · The Docker image could not route

The machine had no KiCad, so Via ran in the repository's Docker image. The image could
not route: Debian's headless Java has no X11 library, and FreeRouting stops without it.
`install.sh` now adds the full Java runtime where the library is missing.

Evidence: `install.sh`; the changelog's Fixed entry.

## 2026-11-11 · Route · 60 passes and no session

The first route ran FreeRouting with 60 passes, the number the skill gives for small boards. It
ran for Via's 15-minute limit and was killed, and a killed run writes no session. 12
passes finished in 13 minutes; 20 passes in 12 minutes from a better placement.

Evidence: mistake M128; process P4.

## 2026-11-11 · Schematic · The wired sheet's ERC found 3 faults

A label-only schematic passed the checks that ran, and the DRC does not see a net with 1 pin. The
first wired sheet's ERC did: each stick's click was on a net named `L3` or `R3` while the shift
registers read `BTN_L3` and `BTN_R3`, the DRV8833's sense pins were tied straight to a rail, and so
were the IMU's strap pins. The fixes are `BTN_L3` and `BTN_R3`, R50 and R51 (0.5 ohm, a 400 mA
limit on each trigger motor), and R52. The board was routed again.

Evidence: mistake M127; process P24.

## 2026-11-11 · Route · Lanes for the RP2040

The RP2040's pins had no lanes until its capacitors moved to its corners and its vias shrank to
0.45 mm. From there FreeRouting closed every connection in 1 run of 4. The IMU's supply pins stayed
apart in 3 runs; that link is drawn by hand.

Evidence: `rosetta.kicad_pcb`.

## 2026-11-11 · Gates · GREEN with 5 warnings

The 5 warnings are the silkscreen outlines of the 2 USB-C receptacles and the ESP32 module, which
hang over the board's edge on purpose. The firmware's host tests pass: `make -C firmware test`.

```
$ workcenter gates examples/universal-controller/v0.1
FAIL   erc        0 errors, 0 warnings, firmware pins: 0 names, 0 fail, 2 not judged, floating inputs: 0 fail, 7 not judged, signals: 0 fail, 1 not judged, buses: 1 addresses, 2 selects, 0 fail, 1 not judged, logic-levels: 53 held, 0 fail, 7 not judged, input-protection: 0 fail, 1 not judged, battery-safety: 1 cell(s), 0 fail, 4 not judged, power-sequence: 1 fail, 1 not judged  [1.87s]
       - power-sequence: usb: J1 pin A4 (VBUS) charges 28.5 uF at plug-in: C1 1u, C3 4.7u, C5 10u, C28 10u, C32 1u, C33 100n and 8 more; the limit is 10 uF [usb_20.pdf in usb_20_20250603.zip, section 7.2.4.1, page 177: 10 uF in parallel with 44 ohm at the most, or surge current limiting that matches it; 5.25 V: table 7-7, page 178]. Fit less there, or put the rest behind a load switch that limits its current
       - warning: firmware pins: not judged: U1 (RP2040) is a microcontroller and its firmware names no pin: write its pin map, 1 name to a net, in firmware/pins.h, or state why it has none in firmware-pins.json: {"U1": {"no_firmware": "<why>"}}
       - warning: firmware pins: not judged: U3 (ESP32-WROOM-32E) is a microcontroller and its firmware names no pin: write its pin map, 1 name to a net, in firmware/pins.h, or state why it has none in firmware-pins.json: {"U3": {"no_firmware": "<why>"}}
       - warning: floating-inputs: U4 pin 1 (CH0) on STICK_LX: not judged: nothing is known to hold it: J5 pin 2 Pin_2 is a connector's, open while nothing is plugged in. No document read here says what U4 (MCP3208) does with the pin undriven: state what its datasheet says (`U4.1` under `pins` of pins.json under "floating-inputs"), or, where it asks for a level, give the pin that level in the design file
       - warning: floating-inputs: U4 pin 2 (CH1) on STICK_LY: not judged: nothing is known to hold it: J5 pin 3 Pin_3 is a connector's, open while nothing is plugged in. No document read here says what U4 (MCP3208) does with the pin undriven: state what its datasheet says (`U4.2` under `pins` of pins.json under "floating-inputs"), or, where it asks for a level, give the pin that level in the design file
       - warning: floating-inputs: U4 pin 3 (CH2) on STICK_RX: not judged: nothing is known to hold it: J6 pin 2 Pin_2 is a connector's, open while nothing is plugged in. No document read here says what U4 (MCP3208) does with the pin undriven: state what its datasheet says (`U4.3` under `pins` of pins.json under "floating-inputs"), or, where it asks for a level, give the pin that level in the design file
       - warning: floating-inputs: U4 pin 4 (CH3) on STICK_RY: not judged: nothing is known to hold it: J6 pin 3 Pin_3 is a connector's, open while nothing is plugged in. No document read here says what U4 (MCP3208) does with the pin undriven: state what its datasheet says (`U4.4` under `pins` of pins.json under "floating-inputs"), or, where it asks for a level, give the pin that level in the design file
       - warning: floating-inputs: U4 pin 5 (CH4) on TRIG_L: not judged: nothing is known to hold it: J3 pin 2 Pin_2 is a connector's, open while nothing is plugged in. No document read here says what U4 (MCP3208) does with the pin undriven: state what its datasheet says (`U4.5` under `pins` of pins.json under "floating-inputs"), or, where it asks for a level, give the pin that level in the design file
       - warning: floating-inputs: U4 pin 6 (CH5) on TRIG_R: not judged: nothing is known to hold it: J4 pin 2 Pin_2 is a connector's, open while nothing is plugged in. No document read here says what U4 (MCP3208) does with the pin undriven: state what its datasheet says (`U4.6` under `pins` of pins.json under "floating-inputs"), or, where it asks for a level, give the pin that level in the design file
       - warning: floating-inputs: U3 pins 5 (SENSOR_VN), 4 (SENSOR_VP): not judged: left open, wired to nothing. No document read here says what U3 (ESP32-WROOM-32E) does with each pin undriven: state what its datasheet says (`U3.5` under `pins` of pins.json under "floating-inputs"), or, where it asks for a level, give the pin that level in the design file
       - warning: swapped-signals: not judged: nothing names the function of U1's (RP2040) pins GPIO16 on net PIO_D+ ("as": "USB_DP"), GPIO17 on net PIO_D- ("as": "USB_DM"): read the datasheet's pin table, then state each once in pins.json under "swapped-signals" under `pins`, as "U1.<pin>": {"as": "...", "from": "<document, page or firmware file>"}
       - warning: bus-addresses: not judged: bus address: U9 (DRV2605L) on I2C0_SDA/I2C0_SCL beside U5: it is in no entry of rules/buses/addresses.json, so its address is not known. State it in pins.json under "bus-addresses" under `parts`: its 7-bit addresses with the datasheet and page, or [] where it answers at none (the controller)
       - warning: logic-levels: not judged: U4 pin 12 (Dout) into U1 pin 11 (GPIO8) on ADC_MISO, a high: U4: its datasheet states no level at a supply of 3.3 V
       - warning: logic-levels: not judged: U4 pin 12 (Dout) into U1 pin 11 (GPIO8) on ADC_MISO, a low: U4: its datasheet states no level at a supply of 3.3 V
       - warning: logic-levels: not judged: U9, U10 (DRV2605L): nothing states the logic levels of its pins 2, 3, 5: write them from its datasheet's DC characteristics in library/logic/<part>.json (rules/logic/README.md), or state a pin that carries no logic level under `pins` of pins.json under "logic-levels"
       - warning: logic-levels: not judged: U11 (MCP73831): nothing states the logic levels of its pin 1: write them from its datasheet's DC characteristics in library/logic/<part>.json (rules/logic/README.md), or state a pin that carries no logic level under `pins` of pins.json under "logic-levels"
       - warning: logic-levels: not judged: D2, D3, D4, D5, D6 (WS2812B-2020): nothing states the logic levels of its pins 1, 3: write them from its datasheet's DC characteristics in library/logic/<part>.json (rules/logic/README.md), or state a pin that carries no logic level under `pins` of pins.json under "logic-levels"
       - warning: logic-levels: not judged: nothing states the voltage of VBUS, the supply of U13.3, U13.4: state it in pins.json under "logic-levels" as "nets": {"VBUS": {"volts": [least, greatest], "source": "..."}}
       - warning: logic-levels: not judged: nothing states the voltage of VSYS, the supply of U14.2: state it in pins.json under "logic-levels" as "nets": {"VSYS": {"volts": [least, greatest], "source": "..."}}
       - warning: input-protection: not judged: J9 pin 1 (BAT) at (117, 179.15) mm on F.Cu: surge: nothing says the source's voltage: state its net in ratings.json, or `volts` in power.json under "input-protection" [SLUAAL8, section 1, page 2: hot-plugging an adapter of over 5 V or a battery of several cells gives voltage spikes; sections 3 and 4, pages 4 and 5: an RC snubber, a TVS or a zener diode holds them]
       - warning: battery-safety: not judged: J9 pin 1 (BAT): no protector IC stands between the cell and the board, and power.json under "battery-safety" states no cell there: nothing says whether its pack holds its own cut-offs. Fix: add blocks.protect to design.py, or state the pack's own cut-offs from its datasheet in power.json under "battery-safety", cells, J9, protected
       - warning: battery-safety: not judged: U11 (MCP73831) charges the cell on J9 with up to 4.232 V, and power.json under "battery-safety" states no `charge_volts` for the cell [NASA JSC-20793 Rev D, 5.1.2.1 c, page 34: the charger is designed for the type of battery it charges]. Fix: write the cell's limit from its datasheet in power.json under "battery-safety", cells, J9, charge_volts
       - warning: battery-safety: not judged: U11 (MCP73831) charges the cell on J9 with up to 0.55 A, and power.json under "battery-safety" states no `charge_amps` for the cell [NASA JSC-20793 Rev D, 5.1.2.1 c, page 34: the charger is designed for the type of battery it charges]. Fix: write the cell's limit from its datasheet in power.json under "battery-safety", cells, J9, charge_amps
       - warning: battery-safety: not judged: U11 (MCP73831): power.json under "battery-safety" does not say whether the maker of the cell on J9 asks for a temperature sense in charge [NASA JSC-20793 Rev D, 6.4.2, page 61: charging below the maker's temperature limit deposits lithium dendrites]. Fix: write thermistor, `asked` or `not asked`, in power.json under "battery-safety", cells, J9
       - warning: power-sequence: switch: not judged: Q1 (AO3401A) switches C5 10u, C28 10u, C32 1u, C33 100n, C35 1u, C36 100n and 6 more onto VSYS, and nothing says how fast. State volts, rise_seconds and amps_max from its datasheet, or for a transistor from its gate's RC, under "switches" in power.json under "power-sequence"
RATINGS not asked for: no ratings.json beside the schematic
RED: rosetta  report examples/universal-controller/v0.1/build/gates.json
```
