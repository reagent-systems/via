# Hush: a speaker that cancels noise

A round board that sits on the face of a 40 mm speaker. A microphone at its
centre listens a few millimetres in front of the cone; two op-amps turn what
it hears into the inverse wave, a class-D amplifier plays it, and the hum in
front of the speaker cancels in the air. Music from a phone plays at the same
time: the loop takes it as its target instead of cancelling it.

Each version is its own folder, and each folder is a whole KiCad 10 project:
`design.py`, the `.kicad_*` files `workcenter design` writes from it, its 3D
bodies, its ngspice decks, its README with what it must do, the circuit and
the decisions, and its pictures under `docs/`. [`library/`](library/) holds
the datasheets and models every version reads, with `library/sources.csv`
naming each file's revision and hash. Via, this repository,
supplies the tools and the gates.

<img src="v0.2/docs/assembly-spin.gif" width="616" alt="Hush on its speaker driver, turning: the black ring with three windows over the cone, the mic on the hub">

| From above | From below |
|---|---|
| <img src="v0.2/docs/board-spin.gif" width="300" alt="the board turning, from above"> | <img src="v0.2/docs/board-spin-back.gif" width="300" alt="the board turning, from below: the noise and its inverse drawn round the ring in white, gold rims"> |

## Versions

| Version | Board | What it does | State |
|---|---|---|---|
| [v0.2](v0.2/README.md) (current) | 62 mm ring with a flat for the jack, 4 layers, 62 parts | v0.1 with every part's heat held: the amplifier in its U-DFN with a drive the board bounds, makers' parts for the C0G capacitors, the trimmer, the switch and the connectors, level lettering | in work |
| [v0.1](v0.1/README.md) | 62 mm ring, 4 layers, 62 parts | Feedback cancelling from 50 to 500 Hz on the cone's axis, music through the loop, a depth trimmer and an on/off switch | Archived at `5fdfa79`: routed; gates RED under the legend and thermal checks Via added since (its README, Open items); not built |

The board was polished in a Ralph loop: [`LOOP.md`](LOOP.md) holds its prompt, its checklist and
the log of each iteration.
