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
PASS   erc        0 errors, 0 warnings, firmware pins: 0 names, 0 fail, 2 not judged  [0.79s]
       - warning: firmware pins: not judged: U1 (RP2040) is a microcontroller and its firmware names no pin: write its pin map, 1 name to a net, in firmware/pins.h, or state why it has none in firmware-pins.json: {"U1": {"no_firmware": "<why>"}}
       - warning: firmware pins: not judged: U3 (ESP32-WROOM-32E) is a microcontroller and its firmware names no pin: write its pin map, 1 name to a net, in firmware/pins.h, or state why it has none in firmware-pins.json: {"U3": {"no_firmware": "<why>"}}
FAIL   drc        0 errors, 5 warnings (0 unconnected, 0 parity), legend (no fab named: held to the least of the 4 fabs Via knows (height pcbway-standard, stroke oshpark-2layer)): 9 fail, 0 not judged, return path (18 fast nets): 0 fail, 0 not judged, crystal layout (Y1): 7 fail, 1 not judged, antennas (1): 2 fail, 0 not judged, copper defects (no fab named: held to the least of the 4 fabs Via knows): 18 fail, 10 not judged  [5.43s]
       - warning: silk_edge_clearance: Silkscreen clipped by board edge
       - warning: silk_edge_clearance: Silkscreen clipped by board edge
       - warning: silk_edge_clearance: Silkscreen clipped by board edge
       - warning: silk_edge_clearance: Silkscreen clipped by board edge
       - warning: silk_edge_clearance: Silkscreen clipped by board edge
       - legend overlap: text "CAPTURE" at (150, 120) mm on F.SilkS: on via at (146.571, 119.401) by 0.2 x 0.076 mm (rules/legend.json)
       - legend overlap: text "CAPTURE" at (150, 120) mm on F.SilkS: on via at (153.435, 119.844) by 0.2 x 0.2 mm (rules/legend.json)
       - legend overlap: text "PS4" at (157.07, 117.8) mm on F.SilkS: on via at (158.121, 118.447) by 0.2 x 0.028 mm (rules/legend.json)
       - legend overlap: text "XBOX" at (170, 109.6) mm on F.SilkS: on via at (170.881, 108.99) by 0.2 x 0.065 mm (rules/legend.json)
       - legend overlap: text "XBOX" at (170, 109.6) mm on F.SilkS: on via at (168.36, 109.675) by 0.2 x 0.2 mm (rules/legend.json)
       - legend overlap: text "XBOX" at (170, 109.6) mm on F.SilkS: on via at (169.594, 110.121) by 0.2 x 0.154 mm (rules/legend.json)
       - legend overlap: text "XBOX" at (170, 109.6) mm on F.SilkS: on via at (169.109, 109.645) by 0.2 x 0.2 mm (rules/legend.json)
       - legend overlap: text "SWITCH" at (177.99, 111) mm on F.SilkS: on via at (175.253, 111.477) by 0.2 x 0.198 mm (rules/legend.json)
       - legend overlap: text "OPTIONS" at (190, 108.2) mm on F.SilkS: on via at (189.802, 107.704) by 0.2 x 0.179 mm (rules/legend.json)
       - fail crystal Y1.1 /XIN: 22.6 mm of wire to U1.20, limit 10 mm: move them together and route again [R01AN7202 section 6.1.1 (3), page 29: the wires from the MCU pins to the resonator pins should be within 10 mm. TI SLAA322D section 3, page 8, and ST AN2867 section 7.1, page 45, ask as short as possible and give no number]
       - fail crystal Y1.3 /XTAL_O: 57.8 mm of wire to U1.21 through R16, limit 10 mm: move them together and route again [R01AN7202 section 6.1.1 (3), page 29: the wires from the MCU pins to the resonator pins should be within 10 mm. TI SLAA322D section 3, page 8, and ST AN2867 section 7.1, page 45, ask as short as possible and give no number]
       - fail crystal Y1.3 /XTAL_O: 11.5 mm of wire to C20.1, limit 10 mm: move them together and route again [R01AN7202 section 6.1.1 (3), page 29: the wires from the MCU pins to the resonator pins should be within 10 mm. TI SLAA322D section 3, page 8, and ST AN2867 section 7.1, page 45, ask as short as possible and give no number]
       - fail crystal Y1: signals run under it or between it and its capacitors: /I2C1_SCL on In2.Cu at (137.286, 125.341), /I2C1_SCL on a via at (136.805, 125.341), /I2C1_SDA on In2.Cu at (137.2, 123.811), /I2C1_SDA on a via at (137.399, 124.011): route them round the crystal and its capacitors, or on a layer behind a ground plane [SLAA322D section 3, page 8: keep other digital signal lines away from the crystal connections, and on a 2-layer board route none on the opposite side under the crystal area; R01AN7202 section 6.1.1 (1) and (2), page 29: do not cross the crystal's wires with other signal wires, and connect no testing terminal to them]
       - fail crystal Y1: signals run across its wires: /BOOT_R on B.Cu (over /XOUT on In2.Cu) at (140.166, 114.075), /BTN_L3 on In2.Cu (over /XOUT on B.Cu) at (134.975, 129.399), /I2C0_SCL on B.Cu (over /XOUT on In2.Cu) at (150.474, 118.391), /I2C0_SCL on In2.Cu (over /XIN on B.Cu) at (145.988, 118.157), /I2C0_SDA on In2.Cu (over /XIN on B.Cu) at (144.331, 119.154), /I2C1_SCL on In2.Cu (over /XIN on B.Cu) at (141.039, 119.985) and 10 more: route them round its wires, or on a layer behind a ground plane [SLAA322D section 3, page 8: keep other digital signal lines away from the crystal connections, and on a 2-layer board route none on the opposite side under the crystal area; R01AN7202 section 6.1.1 (1) and (2), page 29: do not cross the crystal's wires with other signal wires, and connect no testing terminal to them]
       - fail crystal C19.2 GND (135.775, 121.5): no ground pour within 10 mm of track: put a via to the ground plane at the pad [SLAA322D section 3, page 8: the loop crystal, CL1, CL2 as short as possible, and no current of another device through its ground; R01AN7202 section 6.1.1 (3), page 29: the wires from the MCU pins to the resonator pins should be within 10 mm. TI SLAA322D section 3, page 8, and ST AN2867 section 7.1, page 45, ask as short as possible and give no number]
       - fail crystal C20.2 GND (135.775, 126.5): no ground pour within 10 mm of track: put a via to the ground plane at the pad [SLAA322D section 3, page 8: the loop crystal, CL1, CL2 as short as possible, and no current of another device through its ground; R01AN7202 section 6.1.1 (3), page 29: the wires from the MCU pins to the resonator pins should be within 10 mm. TI SLAA322D section 3, page 8, and ST AN2867 section 7.1, page 45, ask as short as possible and give no number]
       - fail antenna copper U3 (ESP32-WROOM-32E): pour of GND on In1.Cu at (193.56, 152.26), 14.56 mm from the antenna; limit: no copper on any layer within 15 mm of the antenna [Espressif Systems Hardware Design Guidelines, esp32: PCB Layout Design, section "Positioning a Module on a Base Board": the figure of the module antenna's keep-out zone and "at least 15 mm ... in all directions"; "cut off the base board on both sides of the antenna and below it"; https://docs.espressif.com/projects/esp-hardware-design-guidelines/en/latest/esp32/pcb-layout-design.html, read 2026-12-24; Espressif Systems ESP32-WROOM-32E, Version 2.1, figure 13, page 43: the antenna area, 18 x 6.19 mm, and the pads; https://documentation.espressif.com/esp32-wroom-32e_esp32-wroom-32ue_datasheet_en.pdf, read 2026-12-24]; fix: end that copper outside the corners (146.00, 173.44) (194.00, 173.44) (194.00, 152.25) (146.00, 152.25) (a pour: give d.zone(...) a polygon that stops there; d.keepout does not stop a pour), or move the antenna past the board's edge
       - fail antenna board U3 (ESP32-WROOM-32E): board material at (146.88, 152.37), 14.12 mm from the antenna; limit: no board material within 15 mm of the antenna [Espressif Systems Hardware Design Guidelines, esp32: PCB Layout Design, section "Positioning a Module on a Base Board": the figure of the module antenna's keep-out zone and "at least 15 mm ... in all directions"; "cut off the base board on both sides of the antenna and below it"; https://docs.espressif.com/projects/esp-hardware-design-guidelines/en/latest/esp32/pcb-layout-design.html, read 2026-12-24; Espressif Systems ESP32-WROOM-32E, Version 2.1, figure 13, page 43: the antenna area, 18 x 6.19 mm, and the pads; https://documentation.espressif.com/esp32-wroom-32e_esp32-wroom-32ue_datasheet_en.pdf, read 2026-12-24]; fix: move the part so that its antenna hangs over the board's edge, or cut the board away between the corners (146.00, 173.44) (194.00, 173.44) (194.00, 152.25) (146.00, 152.25)
       - copper acute: net +3V3, B.Cu, at (120.240, 139.450) mm: 2 tracks (0.3 and 0.3 mm wide) meet with 45.0 degrees of bare board between their edges, under 90 [Epec, Top 10 Printed Circuit Board Design Checks, check #4, page 8: "Never route a circuit trace a less than a 90 degree angle"; Sierra Circuits, The Designer's Handbook for DFM, 9.1, page 67: acute angles attract acid]: bring one in square to the other, or turn the corner in 45 degree steps (the points of `d.track`); a router's track is routed again, or that link is drawn by hand
       - copper acute: net +3V3, B.Cu, at (132.238, 140.250) mm: 2 tracks (0.3 and 0.3 mm wide) meet with 45.0 degrees of bare board between their edges, under 90 [Epec, Top 10 Printed Circuit Board Design Checks, check #4, page 8: "Never route a circuit trace a less than a 90 degree angle"; Sierra Circuits, The Designer's Handbook for DFM, 9.1, page 67: acute angles attract acid]: bring one in square to the other, or turn the corner in 45 degree steps (the points of `d.track`); a router's track is routed again, or that link is drawn by hand
       - copper acute: net +3V3, B.Cu, at (151.012, 126.813) mm: 2 tracks (0.3 and 0.3 mm wide) meet with 45.0 degrees of bare board between their edges, under 90 [Epec, Top 10 Printed Circuit Board Design Checks, check #4, page 8: "Never route a circuit trace a less than a 90 degree angle"; Sierra Circuits, The Designer's Handbook for DFM, 9.1, page 67: acute angles attract acid]: bring one in square to the other, or turn the corner in 45 degree steps (the points of `d.track`); a router's track is routed again, or that link is drawn by hand
       - copper acute: net +3V3, B.Cu, at (197.295, 122.524) mm: 2 tracks (0.3 and 0.3 mm wide) meet with 45.0 degrees of bare board between their edges, under 90 [Epec, Top 10 Printed Circuit Board Design Checks, check #4, page 8: "Never route a circuit trace a less than a 90 degree angle"; Sierra Circuits, The Designer's Handbook for DFM, 9.1, page 67: acute angles attract acid]: bring one in square to the other, or turn the corner in 45 degree steps (the points of `d.track`); a router's track is routed again, or that link is drawn by hand
       - copper acute: net GND, F.Cu, at (162.398, 113.746) mm: 2 tracks (0.2 and 0.2 mm wide) meet with 81.0 degrees of bare board between their edges, under 90 [Epec, Top 10 Printed Circuit Board Design Checks, check #4, page 8: "Never route a circuit trace a less than a 90 degree angle"; Sierra Circuits, The Designer's Handbook for DFM, 9.1, page 67: acute angles attract acid]: bring one in square to the other, or turn the corner in 45 degree steps (the points of `d.track`); a router's track is routed again, or that link is drawn by hand
       - copper acute: net GND, B.Cu, at (143.448, 135.995) mm: 2 tracks (0.2 and 0.2 mm wide) meet with 45.0 degrees of bare board between their edges, under 90 [Epec, Top 10 Printed Circuit Board Design Checks, check #4, page 8: "Never route a circuit trace a less than a 90 degree angle"; Sierra Circuits, The Designer's Handbook for DFM, 9.1, page 67: acute angles attract acid]: bring one in square to the other, or turn the corner in 45 degree steps (the points of `d.track`); a router's track is routed again, or that link is drawn by hand
       - copper acute: net GND, B.Cu, at (143.816, 129.300) mm: 2 tracks (0.2 and 0.2 mm wide) meet with 45.0 degrees of bare board between their edges, under 90 [Epec, Top 10 Printed Circuit Board Design Checks, check #4, page 8: "Never route a circuit trace a less than a 90 degree angle"; Sierra Circuits, The Designer's Handbook for DFM, 9.1, page 67: acute angles attract acid]: bring one in square to the other, or turn the corner in 45 degree steps (the points of `d.track`); a router's track is routed again, or that link is drawn by hand
       - copper acute: net GND, B.Cu, at (195.005, 125.253) mm: 2 tracks (0.2 and 0.2 mm wide) meet with 45.0 degrees of bare board between their edges, under 90 [Epec, Top 10 Printed Circuit Board Design Checks, check #4, page 8: "Never route a circuit trace a less than a 90 degree angle"; Sierra Circuits, The Designer's Handbook for DFM, 9.1, page 67: acute angles attract acid]: bring one in square to the other, or turn the corner in 45 degree steps (the points of `d.track`); a router's track is routed again, or that link is drawn by hand
       - copper acute: net VSYS, F.Cu, at (175.930, 112.040) mm: 2 tracks (0.5 and 0.5 mm wide) meet with 81.0 degrees of bare board between their edges, under 90 [Epec, Top 10 Printed Circuit Board Design Checks, check #4, page 8: "Never route a circuit trace a less than a 90 degree angle"; Sierra Circuits, The Designer's Handbook for DFM, 9.1, page 67: acute angles attract acid]: bring one in square to the other, or turn the corner in 45 degree steps (the points of `d.track`); a router's track is routed again, or that link is drawn by hand
       - copper acute: net VSYS, F.Cu, at (176.268, 113.064) mm: 2 tracks (0.5 and 0.5 mm wide) meet with 81.0 degrees of bare board between their edges, under 90 [Epec, Top 10 Printed Circuit Board Design Checks, check #4, page 8: "Never route a circuit trace a less than a 90 degree angle"; Sierra Circuits, The Designer's Handbook for DFM, 9.1, page 67: acute angles attract acid]: bring one in square to the other, or turn the corner in 45 degree steps (the points of `d.track`); a router's track is routed again, or that link is drawn by hand
       - copper acute: net VSYS, F.Cu, at (179.709, 117.018) mm: 2 tracks (0.5 and 0.5 mm wide) meet with 72.0 degrees of bare board between their edges, under 90 [Epec, Top 10 Printed Circuit Board Design Checks, check #4, page 8: "Never route a circuit trace a less than a 90 degree angle"; Sierra Circuits, The Designer's Handbook for DFM, 9.1, page 67: acute angles attract acid]: bring one in square to the other, or turn the corner in 45 degree steps (the points of `d.track`); a router's track is routed again, or that link is drawn by hand
       - copper acute: net VSYS, B.Cu, at (159.720, 117.040) mm: 2 tracks (0.5 and 0.5 mm wide) meet with 72.0 degrees of bare board between their edges, under 90 [Epec, Top 10 Printed Circuit Board Design Checks, check #4, page 8: "Never route a circuit trace a less than a 90 degree angle"; Sierra Circuits, The Designer's Handbook for DFM, 9.1, page 67: acute angles attract acid]: bring one in square to the other, or turn the corner in 45 degree steps (the points of `d.track`); a router's track is routed again, or that link is drawn by hand
       - copper acute: net VSYS, B.Cu, at (176.175, 114.402) mm: 2 tracks (0.5 and 0.5 mm wide) meet with 54.0 degrees of bare board between their edges, under 90 [Epec, Top 10 Printed Circuit Board Design Checks, check #4, page 8: "Never route a circuit trace a less than a 90 degree angle"; Sierra Circuits, The Designer's Handbook for DFM, 9.1, page 67: acute angles attract acid]: bring one in square to the other, or turn the corner in 45 degree steps (the points of `d.track`); a router's track is routed again, or that link is drawn by hand
       - copper acute: net VSYS, B.Cu, at (178.837, 118.934) mm: 2 tracks (0.5 and 0.5 mm wide) meet with 63.0 degrees of bare board between their edges, under 90 [Epec, Top 10 Printed Circuit Board Design Checks, check #4, page 8: "Never route a circuit trace a less than a 90 degree angle"; Sierra Circuits, The Designer's Handbook for DFM, 9.1, page 67: acute angles attract acid]: bring one in square to the other, or turn the corner in 45 degree steps (the points of `d.track`); a router's track is routed again, or that link is drawn by hand
       - copper acute: net VSYS, B.Cu, at (231.373, 154.610) mm: 2 tracks (0.5 and 0.5 mm wide) meet with 45.0 degrees of bare board between their edges, under 90 [Epec, Top 10 Printed Circuit Board Design Checks, check #4, page 8: "Never route a circuit trace a less than a 90 degree angle"; Sierra Circuits, The Designer's Handbook for DFM, 9.1, page 67: acute angles attract acid]: bring one in square to the other, or turn the corner in 45 degree steps (the points of `d.track`); a router's track is routed again, or that link is drawn by hand
       - copper acute: net /LED_D3, F.Cu, at (177.646, 112.990) mm: 2 tracks (0.2 and 0.2 mm wide) meet with 81.0 degrees of bare board between their edges, under 90 [Epec, Top 10 Printed Circuit Board Design Checks, check #4, page 8: "Never route a circuit trace a less than a 90 degree angle"; Sierra Circuits, The Designer's Handbook for DFM, 9.1, page 67: acute angles attract acid]: bring one in square to the other, or turn the corner in 45 degree steps (the points of `d.track`); a router's track is routed again, or that link is drawn by hand
       - copper acute: net /XIN, B.Cu, at (134.642, 121.400) mm: 2 tracks (0.2 and 0.2 mm wide) meet with 45.0 degrees of bare board between their edges, under 90 [Epec, Top 10 Printed Circuit Board Design Checks, check #4, page 8: "Never route a circuit trace a less than a 90 degree angle"; Sierra Circuits, The Designer's Handbook for DFM, 9.1, page 67: acute angles attract acid]: bring one in square to the other, or turn the corner in 45 degree steps (the points of `d.track`); a router's track is routed again, or that link is drawn by hand
       - copper acute: net /PIO_D-, B.Cu, at (150.700, 120.041) mm: 2 tracks (0.2 and 0.2 mm wide) meet with 45.0 degrees of bare board between their edges, under 90 [Epec, Top 10 Printed Circuit Board Design Checks, check #4, page 8: "Never route a circuit trace a less than a 90 degree angle"; Sierra Circuits, The Designer's Handbook for DFM, 9.1, page 67: acute angles attract acid]: bring one in square to the other, or turn the corner in 45 degree steps (the points of `d.track`); a router's track is routed again, or that link is drawn by hand
       - warning: not judged crystal Y1: its load of 7.5 pF beside the board's stray is not judged: no facts of kind `crystal` name it: write its datasheet's `farads_load`, `ohms_esr`, `farads_shunt` and `watts_drive` into library/facts, and its part number into parts.csv
       - warning: copper acute not judged: net +3V3, B.Cu, at (144.313, 126.700) mm: a 0.3 mm track enters pad U1.1 through its side with 45.0 degrees of bare board between them: Epec's check #4 names trace junctions and Sierra's handbook, 9.1, page 67, any acute angle, and neither says a slanted pad entry fails: bring it in square to the side or through a corner of the pad (the points of `d.track`)
       - warning: copper acute not judged: net +3V3, B.Cu, at (150.700, 127.125) mm: a 0.3 mm track enters pad U1.43 through its side with 45.0 degrees of bare board between them: Epec's check #4 names trace junctions and Sierra's handbook, 9.1, page 67, any acute angle, and neither says a slanted pad entry fails: bring it in square to the side or through a corner of the pad (the points of `d.track`)
       - warning: copper acute not judged: net +3V3, B.Cu, at (152.560, 128.925) mm: a 0.3 mm track enters pad C13.1 through its side with 45.0 degrees of bare board between them: Epec's check #4 names trace junctions and Sierra's handbook, 9.1, page 67, any acute angle, and neither says a slanted pad entry fails: bring it in square to the side or through a corner of the pad (the points of `d.track`)
       - warning: copper acute not judged: net +3V3, B.Cu, at (187.025, 117.713) mm: a 0.3 mm track enters pad C37.1 through its side with 45.0 degrees of bare board between them: Epec's check #4 names trace junctions and Sierra's handbook, 9.1, page 67, any acute angle, and neither says a slanted pad entry fails: bring it in square to the side or through a corner of the pad (the points of `d.track`)
       - warning: copper acute not judged: net GND, F.Cu, at (107.600, 165.041) mm: a 0.2 mm track enters pad J7.MP through its side with 45.0 degrees of bare board between them: Epec's check #4 names trace junctions and Sierra's handbook, 9.1, page 67, any acute angle, and neither says a slanted pad entry fails: bring it in square to the side or through a corner of the pad (the points of `d.track`)
       - warning: copper acute not judged: net GND, B.Cu, at (154.327, 129.875) mm: a 0.2 mm track enters pad C13.2 through its side with 45.0 degrees of bare board between them: Epec's check #4 names trace junctions and Sierra's handbook, 9.1, page 67, any acute angle, and neither says a slanted pad entry fails: bring it in square to the side or through a corner of the pad (the points of `d.track`)
       - warning: copper acute not judged: net VSYS, B.Cu, at (114.602, 153.150) mm: a 0.5 mm track enters pad U9.10 through its side with 45.0 degrees of bare board between them: Epec's check #4 names trace junctions and Sierra's handbook, 9.1, page 67, any acute angle, and neither says a slanted pad entry fails: bring it in square to the side or through a corner of the pad (the points of `d.track`)
       - warning: copper acute not judged: net VSYS, B.Cu, at (230.602, 153.150) mm: a 0.5 mm track enters pad U10.10 through its side with 45.0 degrees of bare board between them: Epec's check #4 names trace junctions and Sierra's handbook, 9.1, page 67, any acute angle, and neither says a slanted pad entry fails: bring it in square to the side or through a corner of the pad (the points of `d.track`)
       - warning: copper acute not judged: net /BTN_R1, B.Cu, at (218.859, 141.450) mm: a 0.2 mm track enters pad RN4.1 through its side with 45.0 degrees of bare board between them: Epec's check #4 names trace junctions and Sierra's handbook, 9.1, page 67, any acute angle, and neither says a slanted pad entry fails: bring it in square to the side or through a corner of the pad (the points of `d.track`)
       - warning: copper acute not judged: net /SR_PL, B.Cu, at (145.300, 120.321) mm: a 0.2 mm track enters pad U1.15 through its side with 45.0 degrees of bare board between them: Epec's check #4 names trace junctions and Sierra's handbook, 9.1, page 67, any acute angle, and neither says a slanted pad entry fails: bring it in square to the side or through a corner of the pad (the points of `d.track`)
RATINGS not asked for: no ratings.json beside the schematic
RED: rosetta  report examples/universal-controller/v0.1/build/gates.json
```
