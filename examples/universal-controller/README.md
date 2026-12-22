# Rosetta: a universal game controller

One controller for a PS4, a PS5, an Xbox, a Switch, or anything over Bluetooth. A 5-position knob picks
the console; the controller drops off the bus while the knob turns and comes back as the chosen
console's own controller.

Each version is its own folder, and each folder is a whole KiCad 10 project: `design.py`, the `.kicad_*`
files `workcenter design` writes from it, its decks, its firmware's decisions with their tests, and its
README. `library/` holds the documents and models the versions read; `library/sources.csv` names each
file's revision and hash.

| Version | What it does | State |
|---|---|---|
| [v0.4](v0.4/README.md) (current) | v0.3 with every part held to its maker's ratings and heat, by the commercial rating pack | in work: the strict gates are RED on 5 lines, the screen's document and the sticks' 4 potentiometers ([v0.4's README](v0.4/README.md), "What is open") |
| [v0.3](v0.3/README.md) | wireless: a screen, a light ring round each stick, turbo from 2 back buttons, a cell charged over USB-C | archived |
| [v0.2](v0.2/README.md) | a controller's own main board: sticks, Hall triggers and bumpers on it | archived |
| [v0.1](v0.1/README.md) | a carrier board: the sticks, triggers and haptics on cables | archived |
