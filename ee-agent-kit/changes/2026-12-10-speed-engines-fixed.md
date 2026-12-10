### Fixed
- `workcenter verify --init` takes the engine lock, as `verify` does: it writes the package and then judges it with every deck and corner (565.83 s of ngspice on fan-bulb v0.1's driver board, with no turn taken before).
- `workcenter pictures` writes `build/pictures/record.json` in the manifest's order; 2 runs that kept every picture wrote the entries in 2 orders, by which board ended first.
- `workcenter finish`'s line in the timing log holds what the run came to (`1 of 6 steps failed`) and each step that did not pass with what its command said.
