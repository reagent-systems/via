# Basalt — a microATX board for Threadripper

A workstation motherboard for an AMD Threadripper 7000 or 9000 on the sTR5 socket (the TRX50
platform), on a microATX board: 244 x 244 mm. No microATX TRX50 board has been made; the smallest is
ATX. Basalt fits the platform's 4 memory channels, its 48 PCI Express 5.0 lanes and a 350 W
processor into the smaller form, 2 memory slots each side of the socket.

This folder is a prototype series made with Via, laid out the way a board repository
lays out its versions (`PROCESSES.md` P22). Each version is its own folder and a whole KiCad project:
`design.py` and the modules beside it are the board, the `.kicad_*` files are what
`workcenter design` writes from them, and its README holds the spec, the decisions and what changed.
Each version adds one thing and is GREEN before the next starts.

## Versions

| Version | Board | What changed | Commit |
|---|---|---|---|
| [v0.1](v0.1/) | 244 x 244 mm, 10 layers | the floor plan: every big part where the microATX drawings put it, the processor's 4844 lands, power in, 14 phases of power stages, the planes | `4c25dc0` |
| [v0.2](v0.2/) | as v0.1 | the DDR5 buses: 576 traces from the processor's lands to its 4 slots, drawn by rule | `4cd1d72` |
| [v0.3](v0.3/) | as v0.2 | the ports and headers a modern board carries: SATA, fans and their controller, RGB and the board controller, the CMOS battery, front panel, USB and TPM headers, the BIOS flash | `b8b3a6e` |
| [v0.4](v0.4/) (current) | as v0.3 | every part asked for its heat (Via's reverse thermal rule): makers' facts, `ratings.json`, 7 decks; the front panel's LED resistors, the buttons' contacts and the chokes' value corrected; D5 and U6 replaced by parts whose makers bound what the gate asks; the power stages onsemi NCP303160 (its maker prints the junction's thermal resistance), the EPS headers and SATA plugs named, the CMOS cell's span; then held to the commercial rating pack: the slots' +12 V on a connector of their own (J40), PCI Express, M.2, USB 3 and RGB connectors with a maker's rating, the fan controller TI's FAN31790 with a 5.5 V buffer; not GREEN, see its Open items: what is left rests on AMD's NDA (the socket, the processor's current), Amphenol's DDR5 sheet, a coin cell holder's rating and 1 rule of the SIM gate | in work |

The commit is where that version was finished; its folder holds the files from that commit.

## Working on the boards

From this folder, name the version's folder:

```sh
workcenter design v0.4/design.py                                         # the KiCad project from the design
workcenter gates v0.4                                                    # ERC, DRC, SIM, EXPORT
workcenter pictures v0.4                                                 # the renders into v0.4/docs/
workcenter version new . v0.5                                            # the next version's folder (P22)
```

The renders need KiCad's 3D bodies for the library parts the board names:
`python3 v0.4/models/fetch_library_bodies.py v0.4/basalt.kicad_pcb ~/kicad-bodies`, then
`export KICAD10_3DMODEL_DIR=~/kicad-bodies`.
