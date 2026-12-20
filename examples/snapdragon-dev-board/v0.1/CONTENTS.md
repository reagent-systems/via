# v0.1: contents

What this folder holds, for Wyvern — board prototype v0.1. Made by `workcenter docs v0.1` from the folder itself, the version's parts lists and `library/sources.csv`; run it again after a change.

## Read first

- [README.md](README.md): the version's spec, pin plan, BOM, decisions and open items.
  - [Images](README.md#images)
  - [What changed in v0.1: the first board](README.md#what-changed-in-v01-the-first-board)
  - [Architecture](README.md#architecture)
  - [The Snapdragon module](README.md#the-snapdragon-module)
  - [Power](README.md#power)
  - [USB-C](README.md#usb-c)
  - [The RP2350](README.md#the-rp2350)
  - [Pin plan](README.md#pin-plan)
  - [Datasheets, models and simulation](README.md#datasheets-models-and-simulation)
  - [Bill of materials](README.md#bill-of-materials)
  - [Working on this board](README.md#working-on-this-board)
  - [Decisions](README.md#decisions)
  - [Open items](README.md#open-items)
- [docs/gates.md](docs/gates.md): the gates report: ERC, DRC, simulation, export.

## Design

- The base board:
  - [design.py](design.py): the source of truth; the KiCad files are generated from it
  - [fp-lib-table](fp-lib-table): footprint libraries
  - [sym-lib-table](sym-lib-table): symbol libraries
  - [wyvern.kicad_dru](wyvern.kicad_dru): custom design rules (the fab's)
  - [wyvern.kicad_pcb](wyvern.kicad_pcb): board
  - [wyvern.kicad_pro](wyvern.kicad_pro): KiCad project
  - [wyvern.kicad_sch](wyvern.kicad_sch): schematic
  - [footprints/](footprints/): project footprints, 3 files
  - [symbols/](symbols/): project symbols, 2 files
  - [models/](models/): 3D bodies, 6 files
- [assembly.py](assembly.py): the assembly: the Snapdragon module on its 3 sockets.
- [open_q_845.py](open_q_845.py): The Lantronix Open-Q 845 uSOM: its 3 board-to-board connectors and where they sit.

## Simulation

- [sim/mcu_control.cir](sim/mcu_control.cir), bounds in [sim/mcu_control.expect.json](sim/mcu_control.expect.json): The Snapdragon resets the RP2350 and puts it in its bootloader through U6 and U7, 74LVC1G07 open-drain
- [sim/som_i2c.cir](sim/som_i2c.cir), bounds in [sim/som_i2c.expect.json](sim/som_i2c.expect.json): The Snapdragon's I2C on the pins (SOM_I2C_SDA, SOM_I2C_SCL: QUP10 on JT2 pins 68 and 70, the header's
- [sim/sys_rail_high.cir](sim/sys_rail_high.cir), bounds in [sim/sys_rail_high.expect.json](sim/sys_rail_high.expect.json): SOM_SYS at its highest: the TPS62130's reference at 822.4 mV (SLVSAG7F, 6.5) and 100 nA drawn into
- [sim/sys_rail_low.cir](sim/sys_rail_low.cir), bounds in [sim/sys_rail_low.expect.json](sim/sys_rail_low.expect.json): SOM_SYS, the Snapdragon module's supply (SOM_SYS_PWR on JT2), from the TPS62130 (U2) set by R1 374k
- [sim/vbus_pdn.cir](sim/vbus_pdn.cir), bounds in [sim/vbus_pdn.expect.json](sim/vbus_pdn.expect.json): VBUS, the 5 V input, as the TPS62130 (U2) draws from it: a USB-C charger behind its cable, and C1
- [sim/vbus_psm.cir](sim/vbus_psm.cir), bounds in [sim/vbus_psm.expect.json](sim/vbus_psm.expect.json): The TPS62130 (U2) in power save, its pulses at the resonance of the USB cable with C1 and C2

## Pictures and reports

- [pictures.json](pictures.json): what `workcenter pictures` draws and copies into docs/
- [docs/assembly-bottom.png](docs/assembly-bottom.png)
- [docs/assembly-end.png](docs/assembly-end.png)
- [docs/assembly-iso.png](docs/assembly-iso.png)
- [docs/assembly-spin.gif](docs/assembly-spin.gif)
- [docs/assembly-top.png](docs/assembly-top.png)
- [docs/board-3d-bottom.png](docs/board-3d-bottom.png)
- [docs/board-3d-iso.png](docs/board-3d-iso.png)
- [docs/board-3d-top.png](docs/board-3d-top.png)
- [docs/board-bottom.png](docs/board-bottom.png)
- [docs/board-spin-bottom.gif](docs/board-spin-bottom.gif)
- [docs/board-spin.gif](docs/board-spin.gif)
- [docs/board-top.png](docs/board-top.png)
- [docs/layers.png](docs/layers.png)
- [docs/schematic.png](docs/schematic.png)
- [docs/gates.md](docs/gates.md)

## Parts

- The base board's priced parts list: [../parts/lists/v0.1.md](../parts/lists/v0.1.md)

## Datasheets

Each part's datasheet as its maker publishes it, copied from [`../library/`](../library/) into [`datasheets/`](datasheets/); [`../library/sources.csv`](../library/sources.csv) records where each came from, its revision and its SHA256. A part with no file says why.

| Board | Refs | Part | Datasheet | Revision |
|---|---|---|---|---|
| base | C1,C2 | Murata GRM21BR61C106KE15L | [murata/C02E.pdf](datasheets/murata/C02E.pdf) | C02E.pdf Jan. 18,2021 |
| base | C3-C5 | Murata GRM21BR61A226ME51L | [murata/C02E.pdf](datasheets/murata/C02E.pdf) | C02E.pdf Jan. 18,2021 |
| base | C6 | Murata GRM155R71H332KA01D | [murata/GRM155R71H332KA01-01A.pdf](datasheets/murata/GRM155R71H332KA01-01A.pdf) | GRM155R71H332KA01-01A |
| base | C7,C8 | Murata GRM155R61A105KE15D | [murata/GRM155R61A105KE15-01A.pdf](datasheets/murata/GRM155R61A105KE15-01A.pdf) | GRM155R61A105KE15-01A |
| base | C9-C11 | Murata GRM155R61A475MEAAD | [murata/C02E.pdf](datasheets/murata/C02E.pdf) | C02E.pdf Jan. 18,2021 |
| base | C12-C19,C22,C24 | Murata GRM155R71C104KA88D | [murata/GRM155R71C104KA88-01A.pdf](datasheets/murata/GRM155R71C104KA88-01A.pdf) | GRM155R71C104KA88-01A |
| base | C20,C21 | Murata GRM1555C1H150JA01D | [murata/GRM1555C1H150JA01-01A.pdf](datasheets/murata/GRM1555C1H150JA01-01A.pdf) | GRM1555C1H150JA01-01A |
| base | C23 | Murata GRM188R61A475KE15D | [murata/GRM188R61A475KE15-01.pdf](datasheets/murata/GRM188R61A475KE15-01.pdf) | GRM188R61A475KE15-01 |
| base | D1 | Lite-On LTST-C191KRKT | [liteon/LTST-C191KRKT.pdf](datasheets/liteon/LTST-C191KRKT.pdf) | Revision: F |
| base | D2,D4 | Lite-On LTST-C191KGKT | [liteon/LTST-C191KGKT.pdf](datasheets/liteon/LTST-C191KGKT.pdf) | Revision: H |
| base | D3 | Lite-On LTST-C191TBKT | [liteon/LTST-C191TBKT.pdf](datasheets/liteon/LTST-C191TBKT.pdf) | Revision: I |
| base | J1-J3 | Hirose DF40HC(3.0)-100DS-0.4V(51) | none kept: Not kept: Hirose's DF40 catalog D31649 is mirrored at this Mouser URL and at farnell.com/datasheets/1824826.pdf; both hosts closed the connection to the fetch tool on 2026-12-17. Download it by hand and give it with fetch --file |  |
| base | J4 | Amphenol ICC 12401610E4#2A | [amphenol/usb-type-c-cut-sheet.pdf](datasheets/amphenol/usb-type-c-cut-sheet.pdf) |  |
| base | J5,J6 | Sullins PRPC024SAAN-RC | none kept: the file (SHA256 41696a19c6a386a77cb4cafc3c3b32f7800866476c37c2e98f04f510b1d8bc0a) is Via's references index entry sullins-11635, held outside every repository (rules/references/README.md); the same Sullins drawing as PRPC030SAAN-RC: it covers the series by its part number coding (_R_C___S__N-RC); v0.1's 1 x 24 headers |  |
| base | J7 | Molex 1040310811 | [molex/1040310811.pdf](datasheets/molex/1040310811.pdf) |  |
| base | L1 | Coilcraft XAL4020-222MEB | none kept: the file (SHA256 b26cf975bd56a807173b05665bddd49ed49323400330eb8f6fa63e24ff6d7d15) is Via's references index entry coilcraft-806, held outside every repository (rules/references/README.md); revised 02/25/26; L1 of v0.1: 2.2 uH |  |
| base | L2 | Abracon AOTA-B201610S3R3-101-T | [abracon/AOTA-B201610S3R3-101-T.pdf](datasheets/abracon/AOTA-B201610S3R3-101-T.pdf) | REVISION A |
| base | R1 | YAGEO RC0402FR-07374KL | [yageo/PYU-RC_GROUP_51_ROHS_L.pdf](datasheets/yageo/PYU-RC_GROUP_51_ROHS_L.pdf) | V.14 |
| base | R2,R10,R11,R14,R23 | YAGEO RC0402FR-07100KL | [yageo/PYU-RC_GROUP_51_ROHS_L.pdf](datasheets/yageo/PYU-RC_GROUP_51_ROHS_L.pdf) | V.14 |
| base | R3 | YAGEO RC0402FR-0733RL | [yageo/PYU-RC_GROUP_51_ROHS_L.pdf](datasheets/yageo/PYU-RC_GROUP_51_ROHS_L.pdf) | V.14 |
| base | R4,R8 | YAGEO RC0402FR-0710KL | [yageo/PYU-RC_GROUP_51_ROHS_L.pdf](datasheets/yageo/PYU-RC_GROUP_51_ROHS_L.pdf) | V.14 |
| base | R5,R9,R12,R13 | YAGEO RC0402FR-071KL | [yageo/PYU-RC_GROUP_51_ROHS_L.pdf](datasheets/yageo/PYU-RC_GROUP_51_ROHS_L.pdf) | V.14 |
| base | R6,R7 | YAGEO RC0402FR-0727RL | [yageo/PYU-RC_GROUP_51_ROHS_L.pdf](datasheets/yageo/PYU-RC_GROUP_51_ROHS_L.pdf) | V.14 |
| base | R15 | YAGEO RC0402JR-070RL | [yageo/PYU-RC_GROUP_51_ROHS_L.pdf](datasheets/yageo/PYU-RC_GROUP_51_ROHS_L.pdf) | V.14 |
| base | R16,R17 | YAGEO RC0402FR-072K2L | [yageo/PYU-RC_GROUP_51_ROHS_L.pdf](datasheets/yageo/PYU-RC_GROUP_51_ROHS_L.pdf) | V.14 |
| base | R18-R22 | YAGEO RC0402FR-0747KL | [yageo/PYU-RC_GROUP_51_ROHS_L.pdf](datasheets/yageo/PYU-RC_GROUP_51_ROHS_L.pdf) | V.14 |
| base | SW1 | C&K KMR221GLFS | [ck/KMR2.pdf](datasheets/ck/KMR2.pdf) | 8 jun 16 |
| base | SW2 | C&K KMR221GLFS | [ck/KMR2.pdf](datasheets/ck/KMR2.pdf) | 8 jun 16 |
| base | SW3 | C&K KMR221GLFS | [ck/KMR2.pdf](datasheets/ck/KMR2.pdf) | 8 jun 16 |
| base | SW4 | C&K KMR221GLFS | [ck/KMR2.pdf](datasheets/ck/KMR2.pdf) | 8 jun 16 |
| base | SW5 | C&K KMR221GLFS | [ck/KMR2.pdf](datasheets/ck/KMR2.pdf) | 8 jun 16 |
| base | TH1 | Murata NCP15WF104F03RC | [murata/SPEC_NCP15.pdf](datasheets/murata/SPEC_NCP15.pdf) | JEWB01BR-2900H |
| base | U1 | STMicroelectronics USBLC6-2SC6 | [st/usblc6-2.pdf](datasheets/st/usblc6-2.pdf) | Doc ID 11265 Rev 5 |
| base | U2 | Texas Instruments TPS62130RGTR | [ti/tps62130.pdf](datasheets/ti/tps62130.pdf) | SLVSAG7F |
| base | U3 | Diodes AP2112K-3.3TRG1 | [diodes/AP2112.pdf](datasheets/diodes/AP2112.pdf) | DS39724 Rev. 2 - 2 |
| base | U4 | Raspberry Pi RP2350A | [raspberrypi/rp2350-datasheet.pdf](datasheets/raspberrypi/rp2350-datasheet.pdf) | f6dffdf503a8 |
| base | U5 | Winbond W25Q128JVPIQ | [winbond/W25Q128JV_RevM.pdf](datasheets/winbond/W25Q128JV_RevM.pdf) | Revision M |
| base | U6,U7 | Texas Instruments SN74LVC1G07DCKR | [ti/sn74lvc1g07.pdf](datasheets/ti/sn74lvc1g07.pdf) | SCES296AG |
| base | Y1 | Abracon ABM8-272-T3 | [abracon/ABM8-272-T3.pdf](datasheets/abracon/ABM8-272-T3.pdf) | Revision #: B |
| base | Lantronix Open-Q 845 uSOM, 4 GB / 32 GB | Lantronix QC-DB-P10004 | [lantronix/PDS-0007c-Open-Q-845-uSOM-HW-Datasheet.pdf](datasheets/lantronix/PDS-0007c-Open-Q-845-uSOM-HW-Datasheet.pdf) | PDS-0007 Rev C |
| base | Wi-Fi and Bluetooth antennas, U.FL, 2.4 and 5 GHz |  | none: no part number chosen yet (the parts list's note says why) |  |
