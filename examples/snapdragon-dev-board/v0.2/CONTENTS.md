# v0.2: contents

What this folder holds, for Wyvern — board prototype v0.2. Made by `workcenter docs v0.2` from the folder itself, the version's parts lists and `library/sources.csv`; run it again after a change.

## Read first

- [README.md](README.md): the version's spec, pin plan, BOM, decisions and open items.
  - [Images](README.md#images)
  - [What changed in v0.2: one flat board](README.md#what-changed-in-v02-one-flat-board)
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
  - [footprints/](footprints/): project footprints, 5 files
  - [symbols/](symbols/): project symbols, 2 files
  - [models/](models/): 3D bodies, 7 files
- [osm_l.py](osm_l.py): The Vantron VOSM6490: a Qualcomm QCS6490 on an OSM Size-L module, 45 x 45 mm, 662 LGA pads.

## Simulation

- [sim/load_step_u4.cir](sim/load_step_u4.cir), bounds in [sim/load_step_u4.expect.json](sim/load_step_u4.expect.json): deck: load-step U4
- [sim/mcu_control.cir](sim/mcu_control.cir), bounds in [sim/mcu_control.expect.json](sim/mcu_control.expect.json): The Snapdragon resets the RP2350 and puts it in its bootloader through U7 and U8, 74LVC1G07 open-drain
- [sim/som_i2c.cir](sim/som_i2c.cir), bounds in [sim/som_i2c.expect.json](sim/som_i2c.expect.json): deck: i2c-rise SOM_I2C_SDA SOM_I2C_SCL SOM_I2C2_SDA SOM_I2C2_SCL
- [sim/sys_rail_high.cir](sim/sys_rail_high.cir), bounds in [sim/sys_rail_high.expect.json](sim/sys_rail_high.expect.json): +5V at its highest: VREF at its 1.212 V maximum (SLVSH28A, 6.5), and the FB pin sinking its most:
- [sim/sys_rail_low.cir](sim/sys_rail_low.cir), bounds in [sim/sys_rail_low.expect.json](sim/sys_rail_low.expect.json): +5V, the module's supply, at its lowest
- [sim/tlv62569a_model.cir](sim/tlv62569a_model.cir), bounds in [sim/tlv62569a_model.expect.json](sim/tlv62569a_model.expect.json): The fitted TLV62569A model (models/tlv62569a_fit.lib) against its datasheet's rows (TI SLVSE95B): the output
- [sim/u3_heat.cir](sim/u3_heat.cir), bounds in [sim/u3_heat.expect.json](sim/u3_heat.expect.json): U3's heat: the TPS552892 (SLVSH28A) giving the module and U4 their most
- [sim/u4_heat.cir](sim/u4_heat.cir), bounds in [sim/u4_heat.expect.json](sim/u4_heat.expect.json): U4's heat: the TLV62569A (SLVSE95B) giving +3V3 its most, 0.53 A, at its highest, 3.45 V
- [sim/u5_heat.cir](sim/u5_heat.cir), bounds in [sim/u5_heat.expect.json](sim/u5_heat.expect.json): U5's heat: the RP2350A (datasheet f6dffdf503a8) at every limit of its supplies at once, +3V3 at its highest,
- [sim/vbus_pdn.cir](sim/vbus_pdn.cir), bounds in [sim/vbus_pdn.expect.json](sim/vbus_pdn.expect.json): VBUS, the converter's input, as U3 draws from it: a USB-C charger behind its cable, C30 and C31 at
- [sim/vbus_uvlo_high.cir](sim/vbus_uvlo_high.cir), bounds in [sim/vbus_uvlo_high.expect.json](sim/vbus_uvlo_high.expect.json): Where U3 starts, at the latest: as vbus_uvlo_low.cir, with VUVLO at its 1.26 V maximum (SLVSH28A,
- [sim/vbus_uvlo_low.cir](sim/vbus_uvlo_low.cir), bounds in [sim/vbus_uvlo_low.expect.json](sim/vbus_uvlo_low.expect.json): Where U3 starts, at the earliest

## Pictures and reports

- [pictures.json](pictures.json): what `workcenter pictures` draws and copies into docs/
- [docs/board-3d-bottom.png](docs/board-3d-bottom.png)
- [docs/board-3d-iso.png](docs/board-3d-iso.png)
- [docs/board-3d-top.png](docs/board-3d-top.png)
- [docs/board-bottom.png](docs/board-bottom.png)
- [docs/board-spin-bottom.gif](docs/board-spin-bottom.gif)
- [docs/board-spin.gif](docs/board-spin.gif)
- [docs/board-top.png](docs/board-top.png)
- [docs/layers.png](docs/layers.png)
- [docs/schematic.png](docs/schematic.png)
- [docs/layers/](docs/layers/): every copper and technical layer, 17 images
- [docs/gates.md](docs/gates.md)

## Parts

- The base board's priced parts list: [../parts/lists/v0.2.md](../parts/lists/v0.2.md)

## Datasheets

Each part's datasheet as its maker publishes it, copied from [`../library/`](../library/) into [`datasheets/`](datasheets/); [`../library/sources.csv`](../library/sources.csv) records where each came from, its revision and its SHA256. A part with no file says why.

| Board | Refs | Part | Datasheet | Revision |
|---|---|---|---|---|
| base | C9-C11,C40 | Murata GRM155R61A475MEAAD | [murata/C02E.pdf](datasheets/murata/C02E.pdf) | C02E.pdf Jan. 18,2021 |
| base | C12-C19,C22,C24,C32,C37-C39,C45-C48 | Murata GRM155R71C104KA88D | [murata/GRM155R71C104KA88-01A.pdf](datasheets/murata/GRM155R71C104KA88-01A.pdf) | GRM155R71C104KA88-01A |
| base | C20,C21 | Murata GRM1555C1H150JA01D | [murata/GRM1555C1H150JA01-01A.pdf](datasheets/murata/GRM1555C1H150JA01-01A.pdf) | GRM1555C1H150JA01-01A |
| base | C23 | Murata GRM188R61A475KE15D | [murata/GRM188R61A475KE15-01.pdf](datasheets/murata/GRM188R61A475KE15-01.pdf) | GRM188R61A475KE15-01 |
| base | C30,C31,C43 | Murata GRM21BR61C106KE15L | [murata/C02E.pdf](datasheets/murata/C02E.pdf) | C02E.pdf Jan. 18,2021 |
| base | C33-C36,C42,C44,C50-C52 | Murata GRM21BR61A226ME51L | [murata/C02E.pdf](datasheets/murata/C02E.pdf) | C02E.pdf Jan. 18,2021 |
| base | C41 | Murata GRM155R71H103KA88D | [murata/GRM155R71H103KA88-01A.pdf](datasheets/murata/GRM155R71H103KA88-01A.pdf) | GRM155R71H103KA88-01A |
| base | C49 | Murata GRM155R61A105KE15D | [murata/GRM155R61A105KE15-01A.pdf](datasheets/murata/GRM155R61A105KE15-01A.pdf) | GRM155R61A105KE15-01A |
| base | C53 | Murata GRM1555C1H100JA01D | [murata/GRM1555C1H100JA01-01A.pdf](datasheets/murata/GRM1555C1H100JA01-01A.pdf) | GRM1555C1H100JA01-01A |
| base | D1 | Vishay VLMS1300-GS08 | [vishay/vlmo1300.pdf](datasheets/vishay/vlmo1300.pdf) | Rev. 1.6 |
| base | D2 | Vishay VLMG1300-GS08 | [vishay/vlmo1300.pdf](datasheets/vishay/vlmo1300.pdf) | Rev. 1.6 |
| base | D3 | Vishay VLMB1300-GS08 | [vishay/vlmo1300.pdf](datasheets/vishay/vlmo1300.pdf) | Rev. 1.6 |
| base | J1 | GCT USB4080-03-A | [gct/usb4080.pdf](datasheets/gct/usb4080.pdf) | A4 |
| base | J2,J3 | Sullins PRPC030SAAN-RC | none kept: the file (SHA256 41696a19c6a386a77cb4cafc3c3b32f7800866476c37c2e98f04f510b1d8bc0a) is Via's references index entry sullins-11635, held outside every repository (rules/references/README.md); drawing 11635, REV E (the revision table's last row, ECO 2828); the 1 x 30 headers; 0.3 MB |  |
| base | J4 | Molex 1040310811 | [molex/1040310811.pdf](datasheets/molex/1040310811.pdf) |  |
| base | L1 | Coilcraft XAL6030-222MEC | [coilcraft/xal60xx.pdf](datasheets/coilcraft/xal60xx.pdf) | Document 887 |
| base | L2 | Abracon AOTA-B201610S3R3-101-T | [abracon/AOTA-B201610S3R3-101-T.pdf](datasheets/abracon/AOTA-B201610S3R3-101-T.pdf) | REVISION A |
| base | L3 | Coilcraft XAL4020-102MEC | none kept: the file (SHA256 b26cf975bd56a807173b05665bddd49ed49323400330eb8f6fa63e24ff6d7d15) is Via's references index entry coilcraft-806, held outside every repository (rules/references/README.md); L3 of v0.2: 1.0 uH |  |
| base | R3 | YAGEO RC0402FR-0733RL | [yageo/PYU-RC_GROUP_51_ROHS_L.pdf](datasheets/yageo/PYU-RC_GROUP_51_ROHS_L.pdf) | V.14 |
| base | R4,R8,R38 | YAGEO RC0402FR-0710KL | [yageo/PYU-RC_GROUP_51_ROHS_L.pdf](datasheets/yageo/PYU-RC_GROUP_51_ROHS_L.pdf) | V.14 |
| base | R5,R9,R12,R44 | YAGEO RC0402FR-071KL | [yageo/PYU-RC_GROUP_51_ROHS_L.pdf](datasheets/yageo/PYU-RC_GROUP_51_ROHS_L.pdf) | V.14 |
| base | R6,R7 | YAGEO RC0402FR-0727RL | [yageo/PYU-RC_GROUP_51_ROHS_L.pdf](datasheets/yageo/PYU-RC_GROUP_51_ROHS_L.pdf) | V.14 |
| base | R10,R11,R30,R34,R47 | YAGEO RC0402FR-07100KL | [yageo/PYU-RC_GROUP_51_ROHS_L.pdf](datasheets/yageo/PYU-RC_GROUP_51_ROHS_L.pdf) | V.14 |
| base | R18-R21 | YAGEO RC0402FR-0747KL | [yageo/PYU-RC_GROUP_51_ROHS_L.pdf](datasheets/yageo/PYU-RC_GROUP_51_ROHS_L.pdf) | V.14 |
| base | R31 | YAGEO RC0402FR-0731K6L | [yageo/PYU-RC_GROUP_51_ROHS_L.pdf](datasheets/yageo/PYU-RC_GROUP_51_ROHS_L.pdf) | V.14 |
| base | R32,R39 | YAGEO RC0402FR-074K7L | [yageo/PYU-RC_GROUP_51_ROHS_L.pdf](datasheets/yageo/PYU-RC_GROUP_51_ROHS_L.pdf) | V.14 |
| base | R33 | YAGEO RC0402FR-0726K1L | [yageo/PYU-RC_GROUP_51_ROHS_L.pdf](datasheets/yageo/PYU-RC_GROUP_51_ROHS_L.pdf) | V.14 |
| base | R35 | YAGEO RC0402FR-0751KL | [yageo/PYU-RC_GROUP_51_ROHS_L.pdf](datasheets/yageo/PYU-RC_GROUP_51_ROHS_L.pdf) | V.14 |
| base | R36 | YAGEO RC0402FR-07910KL | [yageo/PYU-RC_GROUP_51_ROHS_L.pdf](datasheets/yageo/PYU-RC_GROUP_51_ROHS_L.pdf) | V.14 |
| base | R37 | YAGEO RC0402FR-07200KL | [yageo/PYU-RC_GROUP_51_ROHS_L.pdf](datasheets/yageo/PYU-RC_GROUP_51_ROHS_L.pdf) | V.14 |
| base | R40-R43 | YAGEO RC0402FR-072K2L | [yageo/PYU-RC_GROUP_51_ROHS_L.pdf](datasheets/yageo/PYU-RC_GROUP_51_ROHS_L.pdf) | V.14 |
| base | R45 | Panasonic ERJ-2BQFR33X | [panasonic/AOA0000C313.pdf](datasheets/panasonic/AOA0000C313.pdf) | 10-May-24 |
| base | R46 | YAGEO RC0402FR-07453KL | [yageo/PYU-RC_GROUP_51_ROHS_L.pdf](datasheets/yageo/PYU-RC_GROUP_51_ROHS_L.pdf) | V.14 |
| base | R48 | YAGEO RC0402FR-0791KL | [yageo/PYU-RC_GROUP_51_ROHS_L.pdf](datasheets/yageo/PYU-RC_GROUP_51_ROHS_L.pdf) | V.14 |
| base | SW1 | C&K KMR221GLFS | [ck/KMR2.pdf](datasheets/ck/KMR2.pdf) | 8 jun 16 |
| base | SW2 | C&K KMR221GLFS | [ck/KMR2.pdf](datasheets/ck/KMR2.pdf) | 8 jun 16 |
| base | SW3 | C&K KMR221GLFS | [ck/KMR2.pdf](datasheets/ck/KMR2.pdf) | 8 jun 16 |
| base | SW4 | C&K KMR221GLFS | [ck/KMR2.pdf](datasheets/ck/KMR2.pdf) | 8 jun 16 |
| base | SW5 | C&K KMR221GLFS | [ck/KMR2.pdf](datasheets/ck/KMR2.pdf) | 8 jun 16 |
| base | U1 | Vantron VOSM6490 | [vantron/VOSM_6490_System_on_Module_Datasheet_V1_5.pdf](datasheets/vantron/VOSM_6490_System_on_Module_Datasheet_V1_5.pdf) | V1.5 |
| base | U2 | Texas Instruments HD3SS3220RNHR | [ti/hd3ss3220.pdf](datasheets/ti/hd3ss3220.pdf) | SLLSES1E |
| base | U3 | Texas Instruments TPS552892RYQR | [ti/tps552892.pdf](datasheets/ti/tps552892.pdf) | SLVSH28A |
| base | U4 | Texas Instruments TLV62569ADRLR | [ti/tlv62569a.pdf](datasheets/ti/tlv62569a.pdf) | SLVSE95B |
| base | U5 | Raspberry Pi RP2350A | [raspberrypi/rp2350-datasheet.pdf](datasheets/raspberrypi/rp2350-datasheet.pdf) | f6dffdf503a8 |
| base | U6 | Winbond W25Q128JVPIQ | [winbond/W25Q128JV_RevM.pdf](datasheets/winbond/W25Q128JV_RevM.pdf) | Revision M |
| base | U7,U8 | Texas Instruments SN74LVC1G07DCKR | [ti/sn74lvc1g07.pdf](datasheets/ti/sn74lvc1g07.pdf) | SCES296AG |
| base | U9 | Texas Instruments TPD2E2U06DCKR | none kept: the file (SHA256 a133b86ea3d3c3d34667339b92d3b5e98d541d10e9775d63e7cdfa153794f4ed) is Via's references index entry ti-sllseg9c, held outside every repository (rules/references/README.md); U9, the USB 2 pair clamp: pins page 3, 6.3 to 6.5 page 4 |  |
| base | Y1 | Abracon ABM8-272-T3 | [abracon/ABM8-272-T3.pdf](datasheets/abracon/ABM8-272-T3.pdf) | Revision #: B |
| base | Heatsink for the module, 40 x 40 mm, with thermal tape |  | none: no part number chosen yet (the parts list's note says why) |  |
