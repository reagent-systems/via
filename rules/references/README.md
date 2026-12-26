# The reference library

`index.json` names each document a rule of Via cites: the standards of the rating packs
(`rules/ratings/*.json`) and of the board rule pack (`rules/board/*.json`), the documents of the
constants of `workcenter copper` (`rules/copper/*.json`, the copper-defects check's
`rules/copper-defects.json`, a table `documents: {id: {...}}`), the
documents of the supplies' order and inrush (`rules/power/*.json`, the same table), the
documents of the fast interfaces (`rules/interfaces/*.json`, the same table), those of the solderability
rules (`rules/solderability.json`, the same table), the fab pages of the fab
rule files (`rules/*.kicad_dru`), the datasheets of the fixtures' facts (`tests/boards/**/facts/*.json`),
and each document the tools and the tests cite in their code (`tools/*.py`, `tools/workcenter`,
`tests/*.py`, `tests/boards/*.py`, the lead's tools `ee-agent-kit/lead/*.py`). A document served in a zip (usb.org's specifications) is held by the
zip's SHA256: the rule names it as `zip_sha256`, beside the `sha256` of the file inside. The repository
holds the index and the rules, never a document: the makers' and the issuers' terms forbid a copy.

An entry is 1 of 3 sorts:

- **Held** (`standard`, `application note`, `datasheet`, `report`, `user's guide`): the URL and the SHA256 of the copy
  the rule was written from. A report is a held copy that is no standard, note or datasheet: the Qucs
  project's technical papers, a laboratory's report.
- **A web page** (`web page`): a page has no fixed copy. Samsung's part page carries a session token
  and a time stamp, so its bytes differ on every fetch. The entry holds the values read from it on a
  date, each as the text the page says (`says`) and the rule that takes it (`for`).
- **Cited and not held** (`paper`, `book`): no free copy. The entry names the authors, where it was
  published, the edition, where the cited equations stand, and why no copy is held.

| Id | Kind | Number | Revision |
|---|---|---|---|
| `nasa-eee-inst-002` | standard | EEE-INST-002 (NASA/TP-2003-212242) | May 2003, with Addendum 1 of April 2008 |
| `ecss-q-st-30-11c-rev2` | standard | ECSS-Q-ST-30-11C Rev.2 | 23 June 2021 |
| `ecss-q-st-70-12c-rev1` | standard | ECSS-Q-ST-70-12C Rev.1 | 30 April 2025 |
| `ti-spraar7j` | application note | SPRAAR7J | J, November 2018, revised February 2023 |
| `usb-20` | standard | usb_20.pdf in usb_20_20250603.zip | 2.0, April 27, 2000, as the zip of 2025-06-03 holds it |
| `usb-31-legacy-cable` | standard | USB 3.1 Legacy Cable and Connector Revision 1.0.pdf | 1.0, September 22, 2017 |
| `usb-32` | standard | USB 3.2 Revision 1.1.pdf in usb_32_202206_1.zip | 1.1, June 2022 |
| `ti-slvsdg1` | datasheet | SLVSDG1C (TLV62569) | December 2016, revised October 2017 |
| `ti-sces579` | datasheet | SCES579J (SN74AUP1G17) | June 2004, revised September 2017 |
| `ti-sces351` | datasheet | SCES351Y (SN74LVC1G17) | July 2001, revised October 2025 |
| `vishay-20035` | datasheet | 20035 (D/CRCW e3) | 14-Apr-2026 |
| `vishay-45199` | datasheet | 45199 (VJ Commercial Series) | 08-May-2026 |
| `samsung-cl10a106kp8nnn` | web page | CL10A106KP8NNN | 5 values read on 2026-11-17 |
| `coilcraft-806` | datasheet | 806 (XAL40xx) | Revised 02/25/26 |
| `bourns-srn2010ta` | datasheet | SRN2010TA | REV. 06/25 |
| `ti-slusce2` | datasheet | SLUSCE2D (bq21040, the charger block's charger) | April 2016, revised January 2019 |
| `ti-slusbu9` | datasheet | SLUSBU9I (BQ297xx, the charger block's protector) | March 2014, revised August 2024 |
| `ti-slps260` | datasheet | SLPS260E (CSD17313Q2, the charger block's transistors) | March 2010, revised September 2015 |
| `usb-typec-r2.5` | standard | USB Type-C Cable and Connector Specification (a zip) | Release 2.5, March 2026 |
| `ti-sllseg9c` | datasheet | SLLSEG9C (TPD2E2U06) | June 2013, revised December 2019 |
| `gct-usb4085` | datasheet | USB4085 (a drawing) | revision B, 28/02/23 |
| `gct-usb4115` | datasheet | USB4115 (a drawing) | revision B, 17/12/25 |
| `samsung-cl10a475ko8nnn` | datasheet | CL10A475KO8NNN (the maker's page) | the page as fetched on 2026-11-17 |
| `ti-slva689a` | application note | SLVA689A (I2C pull-ups) | February 2015, revised October 2026 |
| `ti-scps197d` | datasheet | SCPS197D (TCA9534) | September 2014, revised October 2017 |
| `ti-slaa322d` | application note | SLAA322D (MSP430 32-kHz crystal oscillators) | August 2006, revised July 2017 |
| `ti-slase35` | datasheet | SLASE35C (MSP430FR572x) | May 2014, revised December 2017 |
| `rpi-debug-connector` | application note | RP-003139-SP (Raspberry Pi 3-pin Debug Connector Specification) | 4 |
| `st-an4989` | application note | AN4989 (STM32 microcontroller debug toolbox) | Rev 4, February 2026 |
| `st-an5096` | application note | AN5096 (Getting started with STM32G0 MCUs hardware development) | Rev 4, December 2025 |
| `microchip-ds50002751f` | user's guide | DS50002751F (MPLAB PICkit 4 In-Circuit Debugger User's Guide) | F, 2020 |
| `microchip-ds40001882l` | datasheet | DS40001882L (SAM D21/DA1 Family Data Sheet) | L, 2026 |
| `atmel-2586q` | datasheet | 2586Q-AVR-08/2013 (ATtiny25/V, ATtiny45/V, ATtiny85/V Datasheet) | Q, August 2013 |
| `microchip-ds40002204a` | datasheet | DS40002204A (ATtiny1614/1616/1617 tinyAVR 1-series Data Sheet) | A, 2020 |
| `espressif-esp32-download` | web page | ESP Hardware Design Guidelines, ESP32: Download Guidelines | 3 values read on 2026-12-24 |
| `espressif-esp32s3-download` | web page | ESP Hardware Design Guidelines, ESP32-S3: Download Guidelines | 4 values read on 2026-12-24 |
| `espressif-esp32c3-download` | web page | ESP Hardware Design Guidelines, ESP32-C3: Download Guidelines | 4 values read on 2026-12-24 |
| `espressif-esp32c3-schematic` | web page | ESP Hardware Design Guidelines, ESP32-C3: Schematic Checklist | 1 value read on 2026-12-24 |
| `espressif-esp32c6-download` | web page | ESP Hardware Design Guidelines, ESP32-C6: Download Guidelines | 4 values read on 2026-12-24 |
| `ti-slau278` | user's guide | SLAU278AH (MSP430 hardware tools) | May 2009, revised March 2021 |
| `ti-slau272d` | user's guide | SLAU272D (MSP430FR57xx family) | May 2011, revised March 2018 |
| `abracon-abs25` | datasheet | ABS25 | REVISED: 09-30-19 |
| `abracon-abs07` | datasheet | ABS07 | REVISED: 08-10-22 |
| `ti-sbvs320` | datasheet | SBVS320D (TLV755P) | November 2017, revised September 2024 |
| `ti-slva477c` | application note | SLVA477C | December 2011, revised September 2026 |
| `ti-spra953d` | application note | SPRA953D | December 2003, revised March 2024 |
| `ti-snva419c` | application note | SNVA419C (AN-2020) | April 2010, revised April 2013 |
| `nbs-hb100` | standard | NBS Handbook 100 | issued February 21, 1966 |
| `ietf-rfc6585` | standard | RFC 6585 | April 2012 |
| `ietf-rfc9110` | standard | RFC 9110 (STD 97) | June 2022 |
| `freedesktop-basedir-0.8` | standard | XDG Base Directory Specification 0.8 | Version 0.8, 08th May 2021 |
| `bipm-si-brochure-9` | standard | SI Brochure, 9th edition | 2019, V4.01 of June 2026 |
| `hammerstad-jensen-1980` | paper | IEEE MTT-S Int. Microwave Symp. Digest 1980 | pp. 407-409 |
| `incropera-heat-and-mass-transfer` | book | Fundamentals of Heat and Mass Transfer | edition not named where cited |
| `pozar-microwave-engineering-4` | book | Microwave Engineering | 4th edition |
| `sierra-web-pcb-order` | web page | Sierra Circuits, Online PCB Fab Capabilities | 6 values read on 2026-11-17 |
| `sierra-web-pcb-specs` | web page | Sierra Circuits, Web PCB specs | 4 values read on 2026-11-17, 1 on 2026-12-24 |
| `sierra-dfm-handbook` | application note | The Designer's Handbook for DFM (Sierra Circuits) | 2019 |
| `epec-top-10-checks` | application note | Top 10 Printed Circuit Board Design Checks (Epec) | January 2021 |
| `sierra-dfm-rules` | web page | Sierra Circuits, DFM Rules | 1 value read on 2026-12-24 |
| `sierra-dfm-issues` | web page | Sierra Circuits, DFM Issues to Check Before PCB Manufacturing | 1 value read on 2026-12-24 |
| `jlcpcb-pcb-capabilities` | web page | JLCPCB, PCB Capabilities | 19 values read on 2026-12-24 and 2026-12-25 |
| `jlcpcb-panelization` | web page | JLCPCB help, PCB Panelization | 2 values read on 2026-12-24 |
| `jlcpcb-depaneling` | web page | JLCPCB, Achieving Clean PCB Separation | 1 value read on 2026-12-24 |
| `mcl-component-edge` | web page | Millennium Circuits, PCB Component-to-Edge Clearance | 4 values read on 2026-12-24 |
| `vishay-49088` | application note | 49088 | no revision printed; printed from the web 2011-03-11 |
| `knowles-board-flex` | application note | Technical Article 5mm Board Flex (002) | no revision printed |
| `pcbway-capabilities` | web page | PCBWay, PCB Manufacturing Capabilities | 15 values read on 2026-12-24 and 2026-12-25 |
| `oshpark-two-layer` | web page | OSH Park, 2 Layer Prototype Service | 9 values read on 2026-12-24 |
| `nist-codata-2022-z0` | web page | NIST, CODATA Value: characteristic impedance of vacuum | 2 values read on 2026-11-17 |
| `nist-codata-2022-c` | web page | NIST, CODATA Value: speed of light in vacuum | 2 values read on 2026-11-17 |
| `nist-dlmf-19.8` | web page | NIST DLMF, section 19.8 | 1 value read on 2026-11-17 |
| `qucs-technical-papers` | report | Qucs Technical Papers | the PDF of 2014-10-18 |
| `matthaei-ad0402852` | report | DTIC AD0402852 (Matthaei, Young, Jones, Volume I) | January 1963 |
| `nxp-um10204` | standard | UM10204 | Rev. 7.0, 1 October 2021 |
| `ti-sbos741h` | datasheet | SBOS741H (INA180, the shunt block's amplifier) | April 2017, revised July 2022 |
| `ti-slvsdw8b` | datasheet | SLVSDW8B (TPS22917, the switch block) | September 2017, revised December 2021 |
| `ti-snosd82d` | datasheet | SNOSD82D (TMP117, the sensor block) | June 2018, revised September 2022 |
| `ti-slva139` | application note | SLVA139 (reverse current and battery protection) | June 2003 |
| `ti-slva862a` | application note | SLVA862A (the power entry rules: eFuses) | December 2016, revised April 2018 |
| `ti-slvae57b` | application note | SLVAE57B (the power entry rules: reverse polarity) | February 2021, revised October 2021 |
| `ti-slvae37` | application note | SLVAE37 (the power entry rules: a surge diode's choice) | January 2019 |
| `ti-sluaal8` | application note | SLUAAL8 (the power entry rules: hot plugging) | May 2023 |
| `vishay-28747` | datasheet | 28747 (MFU thin film chip fuses) | 11-Mar-13 |
| `vishay-28372` | datasheet | 28372 (the values of E3 to E192) | 22-Aug-12 |
| `vishay-29056` | datasheet | 29056 (NTCS0603E3 NTC thermistors) | 29-Sep-2026 |
| `vishay-30332` | datasheet | 30332 (WSKW0612, a 4-terminal sense resistor) | 04-Apr-2024 |
| `vishay-85881` | datasheet | 85881 (SMF5V0A to SMF58A) | Rev. 2.4, 04-Jul-2023 |
| `vishay-89020` | datasheet | 89020 (MSS1P2L, MSS1P3L) | 03-Aug-2020 |
| `diodes-ds36196` | datasheet | DS36196 Rev. 8-2 (DMG2305UX) | July 2021 |
| `arm-cortex-m-debug-connectors` | application note | no number (Cortex-M Debug Connectors) | the copy of 2011-02-09 |
| `usb-pd-r3.3` | standard | USB_PD_R3.3_V1.0_2026_10_16.pdf in USB_PD_R3.3_V1.0.zip | Release 3.3, Version 1.0, October 16, 2026 |
| `gct-usb4105-spec` | datasheet | USB4105 product specification | Rev A3, 27/02/23 |
| `jst-ph` | datasheet | ePH (PH connector) | the file of 2026-01-27 |
| `jst-xh` | datasheet | eXH (XH connector) | the file of 2025-07-30 |
| `jst-vh` | datasheet | eVH (VH connector) | the file of 2026-01-09 |
| `molicel-p45b` | datasheet | INR-21700-P45B (80109) | Version 1.2 |
| `molicel-p28a` | datasheet | INR-18650-P28A (80093) | V2 |
| `onsemi-smpsrm` | application note | SMPSRM/D (Switch-Mode Power Supply Reference Manual) | Rev. 4, Apr-2014 |
| `iso-7045-1994` | standard | ISO 7045:1994 (pan head screws) | second edition, 1994-04-01, iTeh's free preview |
| `westfield-iso-7089` | datasheet | ISO 7089 product specification (plain washers) | the copy of 2026-12-24 |
| `boltport-iso-4762` | web page | Boltport Fasteners, ISO 4762 socket head cap screws | 6 values read on 2026-12-24 |
| `boltport-asme-b18.6.3-pan` | web page | Boltport Fasteners, ASME B18.6.3 pan head machine screws | 5 values read on 2026-12-24 |
| `boltport-asme-b18.3-socket` | web page | Boltport Fasteners, ASME B18.3 socket head cap screws | 5 values read on 2026-12-24 |
| `brighton-best-sae-washers` | datasheet | SAE Flat Washers (ASME B18.21.1 type A narrow) | published 2020 |
| `keystone-m65-p75` | datasheet | Catalog M65, page 75 (inch standoffs) | M65, the PDF of 2015-06-26 |
| `keystone-m65-p76` | datasheet | Catalog M65, page 76 (metric standoffs) | M65, the page as fetched on 2026-12-24 |
| `st-an2867` | application note | AN2867 | Rev 25, 13-Oct-2026 |
| `renesas-r01an7202` | application note | R01AN7202EJ0102 | Rev.1.02, Dec.23.25 |
| `rpi-rp2350-hardware-design` | application note | RP-008280-DS | Release 3, build date 20/08/2026 |
| `rpi-rp2040-hardware-design` | application note | RP-008279-DS | Release 2 |
| `microchip-avr042` | application note | AVR042 | 2521R, 09/2016 |
| `espressif-guide-esp32s3` | web page | Hardware Design Guidelines, esp32s3: PCB Layout Design (the crystal's and the antenna's rules) | 4 values read on 2026-12-24 |
| `espressif-esp32s3-schematic` | web page | ESP32-S3 Hardware Design Guidelines, Schematic Checklist | 7 values read on 2026-12-24 |
| `espressif-guide-esp32c6` | web page | Hardware Design Guidelines, esp32c6: PCB Layout Design (the crystal's and the antenna's rules) | 4 values read on 2026-12-24 |
| `espressif-esp32c6-schematic` | web page | ESP32-C6 Hardware Design Guidelines, Schematic Checklist | 5 values read on 2026-12-24 |
| `ti-scaa082a` | application note | SCAA082A | November 2006, revised August 2017 |
| `ti-slua618a` | application note | SLUA618A | March 2017, revised October 2018 |
| `ti-snva638a` | application note | SNVA638A | April 2012, revised April 2013 |
| `espressif-esp32-wroom-32e` | datasheet | ESP32-WROOM-32E | Version 2.1 |
| `espressif-esp32-s3-wroom-1` | datasheet | ESP32-S3-WROOM-1 | Version 1.8 |
| `espressif-esp32-c3-wroom-02` | datasheet | ESP32-C3-WROOM-02 | Version 1.7 |
| `espressif-esp32-c3-mini-1` | datasheet | ESP32-C3-MINI-1 | Version 2.3 |
| `espressif-esp32-s2-mini-1` | datasheet | ESP32-S2-MINI-1 | Version 1.6 |
| `espressif-esp32-s3-mini-1` | datasheet | ESP32-S3-MINI-1 | Version 1.7 |
| `st-ds13252` | datasheet | DS13252 (STM32WB5MMG) | Rev 8, June 2025 |
| `quectel-bg95-hardware-design` | user's guide | BG95 Series Hardware Design | Version 1.3, 2021-01-08 |
| `johanson-2450at18a100` | datasheet | 2450AT18A100E-AEC | 12/22/2017, Ver 1.0 |
| `espressif-guide-esp32` | web page | Hardware Design Guidelines, esp32: PCB Layout Design | 2 values read on 2026-12-24 |
| `espressif-guide-esp32s2` | web page | Hardware Design Guidelines, esp32s2: PCB Layout Design | 2 values read on 2026-12-24 |
| `espressif-guide-esp32c3` | web page | Hardware Design Guidelines, esp32c3: PCB Layout Design | 2 values read on 2026-12-24 |
| `raspberrypi-rp2040` | datasheet | RP2040 Datasheet | build date 17/12/2026 |
| `st-ds12991` | datasheet | DS12991 Rev 6 (STM32G030) | Rev 6, June 2025 |
| `espressif-esp32` | datasheet | ESP32 Series Datasheet v5.3 | v5.3 |
| `sullins-11635` | datasheet | 11635 (a straight male header, 2.54 mm) | E, 04/09/2015 |
| `yageo-rc-l` | datasheet | PYu-RC_Group_51_RoHS_L | V.14, November 14, 2025 |
| `jlcpcb-bom-file` | web page | Bill of Materials (BOM) File for PCB Assembly | 4 values read on 2026-12-24 |
| `jlcpcb-cpl-file` | web page | Pick & Place File for PCB Assembly | 2 values read on 2026-12-24 |
| `pcbway-assembly-files` | web page | PCB Assembly File Requirements | 2 values read on 2026-12-24 |
| `jst-esh` | datasheet | eSH (JST's SH connector) | the copy of 2021 |
| `kicad-klc-f5.3` | web page | KiCad Library Conventions, F5.3 | 1 value read on 2026-12-24 |
| `klc-f5.1` | standard | KLC F5.1 | commit 6e8cbad9, 2026-10-04 |
| `klc-f5.2` | standard | KLC F5.2 | commit 6e8cbad9, 2026-10-04 |
| `klc-f4.2` | standard | KLC F4.2 | commit 6e8cbad9, 2026-10-04 |
| `klc-s6.1-refdes` | standard | KLC S6.1 | commit 6e8cbad9, 2026-10-04 |
| `bittele-dfa` | application note | Rigid PCB Design For Assembly Guide | Updated: February 24, 2025 |
| `pcbway-smt-ordering` | web page | PCBWay, The Necessary Files & Info for Assembly Orders | 3 values read on 2026-12-24 |
| `jlcpcb-polarity` | web page | JLCPCB, Component Polarity & Orientation Identification Guide | 2 values read on 2026-12-24 |
| `jlcpcb-assembly-capabilities` | web page | JLCPCB, PCB Assembly Capabilities | 5 values read on 2026-12-24 |
| `jlcpcb-edge-rails-fiducials` | web page | JLCPCB, How to Add Edge Rails and Fiducials for PCB Assembly Orders | 4 values read on 2026-12-24 |
| `jlcpcb-assembly-terms` | web page | JLCPCB, Terms and Conditions of JLCPCB Assembly Service | 2 values read on 2026-12-24 |
| `jlcpcb-pcba-issues` | web page | JLCPCB, Common PCBA After-Sales Issues and FAQ | 2 values read on 2026-12-24 |
| `jlcpcb-fiducial-marks` | web page | JLCPCB, Fiducial Marks in PCB and SMT Assembly | 3 values read on 2026-12-24 |
| `jlcpcb-pcb-fiducials` | web page | JLCPCB, How Fiducial Markers Guarantee Perfect Alignment in Professional PCB Fabrication | 1 value read on 2026-12-24 |
| `pcbway-rails-fiducials` | web page | PCBWay, PCB Panelization, Breakaway Rails, Fiducial Marks, Tooling Holes | 10 values read on 2026-12-24 |
| `pcbway-assembly-panel` | web page | PCBWay, Panel Requirements for Assembly | 5 values read on 2026-12-24 |
| `sierra-assembly-panel` | web page | Sierra Circuits, Panel requirements for PCB assembly | 5 values read on 2026-12-24 |
| `sierra-dfa-checklist` | web page | Sierra Circuits, PCB Design for Assembly Checklist | 1 value read on 2026-12-24 |
| `ti-slua271c` | application note | SLUA271C (QFN and SON PCB attachment) | June 2002, revised December 2023 |
| `fct-tombstone-2021` | report | SMTA International 2021 (What Do You Want on Your Tombstone?) | 2021 |
| `eurocircuits-tombstoning` | web page | Eurocircuits, PCB Assembly Guidelines, Tombstoning | 1 value read on 2026-12-24 |
| `eurocircuits-solder-escape` | web page | Eurocircuits, PCB Assembly Guidelines, Solder Escape/Wick | 1 value read on 2026-12-24 |
| `ti-scba004e` | application note | SCBA004E (floating CMOS inputs) | July 1994, revised July 2021 |
| `ti-scls378p` | datasheet | SCLS378P (SN74AHCT1G125) | August 1997, revised March 2024 |
| `ti-sces223u` | datasheet | SCES223U (SN74LVC1G125) | April 1999, revised August 2026 |
| `espressif-esp8266-hdg` | application note | ESP8266 Hardware Design Guidelines | Version 2.8 |
| `st-ds13560` | datasheet | DS13560 (STM32G0B1xB/xC/xE) | Rev 6, February 2026 |
| `st-an2586` | application note | AN2586 | Rev 8 |
| `st-an4488` | application note | AN4488 | Rev 7, October 2018 |
| `st-an2606` | application note | AN2606 | Rev 71 |
| `microchip-atmega328p` | datasheet | Atmel-7810 | 7810D-AVR-01/15 |
| `ti-sbvs322c` | datasheet | SBVS322C | October 2017, revised March 2024 |
| `diodes-ds39724` | datasheet | DS39724 | Rev. 2 - 2, June 2017 |
| `ti-snvsa34e` | datasheet | SNVSA34E (LP5907-Q1) | September 2014, revised December 2019 |
| `ti-snvsan3f` | datasheet | SNVSAN3F | August 2017, revised November 2020 |
| `ti-slvsh28a` | datasheet | SLVSH28A | December 2022, revised April 2023 |
| `ti-slvs520c` | datasheet | SLVS520C | March 2006, revised October 2015 |
| `ti-slvsau6i` | datasheet | SLVSAU6I | June 2011, revised May 2026 |
| `ti-slvsar1e` | datasheet | SLVSAR1E | January 2011, revised July 2015 |
| `ti-slusc88c` | datasheet | SLUSC88C | March 2015, revised October 2022 |
| `ti-slps669a` | datasheet | SLPS669A | March 2017, revised January 2018 |
| `ti-slvs839h` | datasheet | SLVS839H | July 2008, revised October 2023 |
| `ti-slvs632l` | datasheet | SLVS632L | January 2006, revised April 2026 |
| `ti-slvsag7f` | datasheet | SLVSAG7F | November 2011, revised November 2021 |
| `vantron-vosm6490` | datasheet | VOSM6490 Product Brief | V1.5 |
| `espressif-esp32-schematic` | web page | no number (ESP32 Hardware Design Guidelines: Schematic Checklist) | read 2026-12-24 |
| `espressif-esp32-s2-schematic` | web page | no number (ESP32-S2 Hardware Design Guidelines: Schematic Checklist) | read 2026-12-24 |
| `espressif-esptool-esp8266-boot` | web page | no number (esptool documentation: Boot Mode Selection - ESP8266) | read 2026-12-24 |
| `raspberrypi-rp2350` | datasheet | RP2350 Datasheet | Release 9, build 19/11/2026 |
| `espressif-esp32-s2` | datasheet | ESP32-S2 Series Datasheet | Version 1.9 |
| `espressif-esp32-s3-trm` | user's guide | ESP32-S3 Technical Reference Manual | Version 1.8 |
| `espressif-esp32-c3` | datasheet | ESP32-C3 Series Datasheet | Version 2.5 |
| `espressif-esp32-c6` | datasheet | ESP32-C6 Series Datasheet | Version 1.6 |
| `ti-slusbh1` | datasheet | SLUSBH1C (bq27441-G1) | November 2013, revised December 2014 |
| `ti-sbos397` | datasheet | SBOS397I (TMP102) | August 2007, revised June 2024 |
| `ti-sbas444` | datasheet | SBAS444E (ADS111x) | May 2009, revised December 2024 |
| `ti-scps207` | datasheet | SCPS207H (TCA9548A) | May 2012, revised September 2024 |
| `ti-sbos448` | datasheet | SBOS448G (INA219) | August 2008, revised December 2015 |
| `ti-sbos547` | datasheet | SBOS547C (INA226) | June 2011, revised August 2026 |
| `ti-slys021` | datasheet | SLYS021A (INA228) | January 2021, revised May 2022 |
| `ti-scps068` | datasheet | SCPS068K (PCF8574) | July 2001, revised September 2024 |
| `st-lsm6dsl` | datasheet | DocID028475 (LSM6DSL) | Rev 7, September 2017 |
| `nxp-pca9685` | datasheet | PCA9685 product data sheet | Rev. 4, 16 April 2015 |
| `microchip-ds20006532` | datasheet | DS20006532A (EMC2301/2/3/5) | A, 2021 |
| `microchip-ds20001952` | datasheet | DS20001952C (MCP23017/MCP23S17) | C, 2016 |
| `bosch-bme280` | datasheet | BST-BME280-DS001-24 | 1.24, February 2024 |
| `ti-sces296` | datasheet | SCES296AG (SN74LVC1G07, the logic levels) | February 2000, revised October 2025 |
| `ti-scls116` | datasheet | SCLS116H (SNx4HC165 8-Bit Parallel-Load Shift Registers, the logic levels) | December 1982, revised December 2015 |
| `ti-sces651` | datasheet | SCES651K (TXS0104E 4-Bit Bidirectional Voltage-Level Translator for Open-Drain and Push-Pull Applications, the logic levels) | June 2006, revised October 2023 |
| `ti-sbas640` | datasheet | SBAS640C (DRV5055 Ratiometric Linear Hall-Effect Sensor, the logic levels) | January 2018, revised June 2026 |
| `ti-sllses1` | datasheet | SLLSES1E (HD3SS3220 USB Type-C DRP Port Controller with SuperSpeed 2, the logic levels) | December 2015, revised July 2025 |
| `microchip-ds21298` | datasheet | DS21298E (MCP3204/3208 2.7V 4-Channel/8-Channel 12-Bit A/D Converters with SPI Serial Interface, the logic levels) | E, 2008 |
| `worldsemi-ws2812b-2020` | datasheet | WS2812B-2020 (the addressable LED, no external capacitor asked; Adafruit's copy of the maker's PDF) | V1.3, 2020-06-30 |
| `winbond-w25q128jv` | datasheet | W25Q128JV (W25Q128JV 3V 128M-bit Serial Flash Memory with Dual/Quad SPI, the logic levels) | Revision M, December 24, 2024 |
| `ti-slva670a` | application note | SLVA670A (Managing Inrush Current) | August 2014, revised May 2015 |
| `nasa-jsc-20793d` | standard | JSC-20793 Rev D (crewed space vehicle battery safety) | Revision D, March 2017 |
| `microchip-ds20001984h` | datasheet | DS20001984H (MCP73831/2) | H, 2020 |
| `pcbway-trace-width` | web page | PCBWay, PCB Trace Width Calculator | 3 values read on 2026-12-24 |
| `ti-slva959b` | application note | SLVA959B (the current of a via) | November 2018, revised October 2021 |
| `samtec-tsw` | datasheet | TSW/HTSW catalog page (2.54 mm pin headers) | the PDF of November 2025 |
| `sharp-op18002en` | datasheet | OP18002EN (PC817XxNSZ1B, a photocoupler) | Jan.15.2018 |

The last entry joined on 2026-12-25: the bridge of the fixture `pass-barrier` takes its rating from page 4,
Viso(rms) 5 kV, AC for 1 minute. The same day the washers' bores were read from the 2 washer tables, and the
2 fabs' tolerance of a routed edge from their pages. Würth Elektronik's datasheets of its steel spacers
answered Via's name with 403, so the standoff's hex is Keystone's alone.

The 8 entries from `iso-7045-1994` to `keystone-m65-p76` joined on 2026-12-24 with `rules/holes.json`, the
diameters of the metal round a mounting hole; each copy was fetched that day under Via's own name, and
`workcenter references check` called each `same`. ISO 7045's table was read from the page itself. ISO 4762,
ISO 7089 and the 3 ASME standards are sold: their numbers stand here as a maker's or a seller's free table
gives them, and no copy of the standard was read. The 3 fab pages of the same day gave every value they
gave on 2026-11-17, and the new ones.

The last 5 entries joined on 2026-11-17 when the index's check met the high-speed pieces:
`rules/interfaces/constants.json` takes its 2 constants from NIST's 2 pages, and
`tests/test_xsection.py` holds the cross-section solver to the 2 reports and to DLMF 19.8.5. Each copy
was fetched that day under Via's own name. `workcenter references check` called each copy
`same`: the 2 reports by the SHA256 their citing file gives in part, the 3 pages by their values.

The last entry joined on 2026-11-18: `tools/freqplan.py` and `tests/test_freqplan.py` give NXP's I2C-bus
specification as the source of an I2C clock, and no family read NXP's numbers. Its copy was fetched that
day, and `workcenter references check` called it `same`. Rev. 7.0 gives the SCL clock frequency in
table 11, page 44; the 2 files said table 10, the I/O stages, and now say table 11.

On 2026-11-17 `workcenter references fetch` asked for the 25 held documents and web pages of the index
as it stood before the documents of `rules/interfaces/` joined it, under Via's own name:
`24 kept, 1 changed, 0 moved, 0 refused, 0 gone, 0 not given, 0 not reached, 3 not held`. The title,
number and revision of each held entry were read from the first page of its copy. The 1 changed is
`ti-sbvs320`: TI's copy of that day prints the same revision, SBVS320D of September 2024, with other
bytes than the copy of 2026-10-29 the index names. Its rule's numbers were not read again from the new
copy, so the index keeps the old SHA256. `ti-spraar7j`, `usb-20`, `usb-31-legacy-cable` and `usb-32`,
the documents of `rules/interfaces/`, were fetched together the same day: `4 kept, 0 changed, 0
refused`; usb.org gave each specification as the zip the index names.

The values of each web page were read on 2026-11-17 from the page as fetched that day. Each fab page's
values carry the numbers its `.kicad_dru` file takes; some fab files quote a page with other punctuation
than the page has today, so an entry's `says` is the page's own text. Samsung's 5 values are its
part table and 4 points of its graph data: DC bias -71.71164046920306 % at 5 V and -88.79327416302891 %
at 10 V; temperature +2.279548422744333 % at -55 C and -14.72482795860936 % at 85 C. The facts of
`tests/boards/fail-sim-bias` take each as 1 + its value / 100. On 2026-11-17, 3 fetches each of
Samsung's, JLCPCB's and OSH Park's pages gave 3 SHA256s for each page. Every value stood on the first
copy and on the third; the second was not read for its values.

`ti-slusce2`, `ti-slusbu9` and `ti-slps260`, the datasheets of the charger block
(`rules/blocks/charger.json`) and of its parts' facts, were downloaded on 2026-11-17 under
Via's name. Their number, title and revision are those of their first page; the SHA256 is that
of each copy, and `workcenter references fetch` has not asked for them yet.

The 4 entries of the USB-C block (`rules/blocks/usbc.json`) were downloaded on 2026-11-17 under
Via's name. The USB Type-C specification is a zip: the SHA256 is the zip's, and the block's rules
name each PDF inside with its own SHA256. The block's USB 2.0 zip is the index's `usb-20`, by the same
SHA256. `samsung-cl10a475ko8nnn` is a page like `samsung-cl10a106kp8nnn`: a new fetch differs in its
session token and its time stamp. ST's USBLC6-2 datasheet, asked first for the clamp, gave no answer to
Via's name; TI's TPD2E2U06 was taken instead.

`ti-slva689a`, the note of the I2C block (`rules/blocks/i2c.json`), and `ti-scps197d`, the datasheet of
its fixtures' TCA9534, were downloaded on 2026-11-17 under Via's name; the number, title and
revision of each are those of its first page. The block takes table 2-1 from SLVA689A, which quotes
NXP's UM10204; the index holds UM10204 (`nxp-um10204`, fetched on 2026-11-18 for another piece), and the
block does not read it yet.

The 6 entries of the microcontroller block (`rules/blocks/mcu.json`,
`tests/boards/library/facts/mcu-block.json`) were downloaded on 2026-11-17 under Via's name.
`ti-slau278` and `ti-slau272d` are TI's user's guides, held by their SHA256 as a datasheet is.

The 9 entries of the crystal layout check (`rules/crystal-layout.json`) were downloaded on 2026-12-24
under Via's name. Renesas's link ends in `rev101` and serves Rev.1.02. Espressif's PDFs are built again
with every change of their site, so its 4 pages are held as web pages by their values.

The 35 documents of `rules/power-up.json` were downloaded on 2026-12-24 and 25 under a generic client name. The
number, title and revision of each are those of its first pages, and the SHA256 is that copy's. TI, Raspberry Pi
and Espressif write a file again at the same URL, so `workcenter references fetch` can say `changed` for a
copy whose pages say the same. The 5 schematic checklists and the esptool page are held by the text read.

The 19 datasheets of `rules/logic/levels.json` that joined on 2026-12-24 were downloaded that day, each from its
maker's site; the title and the revision of each are those of its first pages, and the SHA256 is that copy's.
Microchip's site refused EMC2305's datasheet (HTTP 403), and its levels are not in the table.

## The 3 commands

- `workcenter references fetch [ID ...] [--to DIR]` asks each URL once and keeps what it gets in DIR,
  by default `$XDG_CACHE_HOME/ee-workcenter/references` or `~/.cache/ee-workcenter/references`. A
  relative `XDG_CACHE_HOME` is ignored (XDG Base Directory Specification 0.8, section 2). DIR may not
  lie inside a repository, and may not be a file. `DIR/ledger.json` holds each answer, and a later run
  reads it and asks again for none. `--again ID` asks once more. A ledger of another shape is refused on
  1 line that names the file and the key.
- `fetch` judges a held copy by its SHA256 (`kept` or `changed`) and a web page by its values: `kept`
  when every value stands on the page, `moved` when 1 is gone. A value stands when its text, split at
  ` ... `, is found in order in the page's text: tags dropped, entities read, white space collapsed. A
  part that starts or ends with a digit stands only at the bounds of the page's number: `0.2` does not
  stand in `0.25`. ` ... ` skips 200 characters at most, and skips no text where the next part's first
  word stands: a later row that says the old number does not hold a row whose number moved. On
  2026-11-17 the 5 split values of the index skipped 9 to 161 characters on the pages fetched that day.
  A page whose token moved is `kept`; a page whose number moved is `moved`. A paper or a book is printed
  `not held`, with why, and nothing is fetched for it.
- `fetch` files 3 answers in the ledger: a copy, a refusal (HTTP 401 or 403) and a file gone (HTTP 404
  or 410). It files nothing for an answer that gives no copy and no verdict: HTTP 429 (RFC 6585,
  section 4, p 3: too many requests) or a 5xx (RFC 9110, section 15.6: the server erred) is `not given`,
  and no answer at all is `not reached`. Both are asked again on the next run, and exit with 2.
- `workcenter references check FILE [--id ID] [--keep]` says whether a file a person downloaded is the
  copy an entry names, or, for a web page, whether every value stands in it. `--keep` files it in DIR,
  as `fetch` would have, with the same refusals of DIR.
- `workcenter references rules [PATH ...]` reads each document a rule file names, under a key `document`
  or `source` or in a `documents` object of documents by id, and fails 1 line for each one the index
  lacks or names at another URL, or that has no URL and no SHA256. A source whose URL is a web page's is
  held by that URL. It reads each URL of a `.kicad_dru` file, to white space or a quote, and fails 1 the
  index has no entry for. It reads tool code and tests (next section). It reads the text of a
  `.kicad_dru` file and every other text of a JSON rule file for documents' names as it reads code's,
  with no `CITES`: a citation of an entry's name is held, a citation of any other name fails, and a name
  with no place beside it is printed `not judged`. With no PATH it reads the files the globs under
  `rules` and `code` in `index.json` find. `make verify` runs it (`tests/test_references.py`,
  `tests/test_references_code.py`).
- A source with no document to pin says so in its `document`: `no datasheet: <why>` or
  `no document: <why>`. Only such a source is printed as `not judged`, with its reason. A source that
  names a datasheet by name alone fails, as does a `source` or `document` that is a text other than an
  index id or an id of the file's own `documents` object.

## A document cited in code

A tool or a test names the documents it cites in 1 declared way, a module-level `CITES`:

```python
# The documents this file cites, by their ids in rules/references/index.json (`workcenter references rules`).
CITES = {"ti-slva477c": "section 2, the efficiency; equations 1, 2, 4 and 11"}
```

`references rules` reads `CITES` without running the file. It fails an id the index lacks, a place
that is not a text, and a `CITES` that is no dict of texts. Then it finds each document's name in the
file: each entry's `names`, and each number of a family under `numbers` in `index.json` (TI's
literature numbers, RFCs, ECSS, EEE-INST, JESD, J-STD, IPC and its test methods, IEC, MIL, IEEE,
Analog Devices' notes, NBS handbooks, NXP's user manuals and notes). A family's number names an entry when it is the entry's name
with spaces and hyphens set aside: `RFC6585` is `RFC 6585`. The text of a URL is no name. A name with a
section, table, page, clause, equation, annex, figure or chapter within 200 characters after it is a
citation. The place is read in any case and abbreviated: `Table 6-1`, `Fig. 3`, `p. 12`, `pp. 407`,
`eq. 4`, `§2.1`. A citation fails unless it is an entry's name and `CITES` names that entry. A name
with none of them beside it is a mention, printed as `not judged` with that reason, unless `CITES`
names it.

A revision or an edition written between an entry's name and its place must be the entry's:
`Rev.1`, `2nd edition` or a version such as `0.6` right after the name. Another one fails, though
`CITES` names the entry: the index holds 1 copy, and Rev.1 is another document.

## An entry

```json
{
  "id": "ti-slvsdg1",
  "kind": "datasheet",
  "maker": "Texas Instruments",
  "number": "SLVSDG1C",
  "names": ["SLVSDG1C"],
  "title": "TLV62569 2-A High Efficiency Synchronous Buck Converter in SOT Package",
  "revision": "December 2016, revised October 2017",
  "url": "https://www.ti.com/lit/ds/symlink/tlv62569.pdf",
  "sha256": "1ba6f55dfe678d06d563acd6632f1f950a497d812270806021097b55cd81d3c4",
  "read": "2026-11-17"
}
```

A held entry has every field above but `names`. A standard names its `issuer`, a note or a datasheet
its `maker`. `read` is the date the copy was read. `names` lists the texts code names it by; give it
only a text no other thing is called.

A web page has `id`, `kind`, `maker` or `issuer`, `title`, `url`, `read` and `values`, and no `sha256`:

```json
"values": [{"says": "Minimum Trace and Space 4 mil (0.004 in/0.1016 mm)", "for": "sierra-web: trace width 4 mil"}]
```

A paper or a book has `id`, `kind`, `authors`, `title`, `published`, `edition`, `cited` and `no_copy`,
and no `url` or `sha256`.

The command refuses an entry with a field of its sort left out, a SHA256 that is not 64 lower-case hex
digits, a URL that is not whole, a web page with a SHA256 or with no values, a value with no text but
` ... `, or an id or a SHA256 that another entry has. It refuses an index whose `rules` or `code` is not a list of globs from the
repository's root, and a `numbers` pattern that is not a regular expression.

## What the index does not cover

- A document cited in code by a name that is no entry's `names` and no family's number, such as
  CODATA 2018 in `tools/fields.py`, is not found. A family covers the numbers of its pattern only:
  a TI number written in lower case (`slva477c`) or a maker's note of a family the index does not list
  is not found either.
- A revision is read only when it is written between the name and its place, as `Rev.N`, `Nth
  edition` or a version right after the name. A revision written another way (a date, `revised 2019`)
  is not judged.
- 3 mentions of IPC-2581 (the file format of `workcenter fabfiles`), 1 of JESD51 in
  `tools/thermal.py` and 1 of IPC-6012 (the class of Sierra's order, `rules/sierra-circuits-web.kicad_dru`)
  have no place beside them and are printed `not judged`.
- The edition of Incropera is not named where `tests/test_copper.py` cites it, and the 3 cited works
  were not read on 2026-11-17: their places are those the citing files give.
