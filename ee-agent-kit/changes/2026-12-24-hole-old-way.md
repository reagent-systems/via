### Changed
- `workcenter design` refuses a design that places a mounting hole with `d.add()`, on 1 line that names `d.mounting_hole()`; nothing is written. `design --check` still compares such a design with its files, and compares `mounting.json` too.
- A board with a mounting hole and no `mounting.json` was GREEN with `--strict` and is RED until each hole has its entry. A plain `workcenter gates` counts 1 warning a hole, and is RED only where copper stands under the least metal that the hole's screw can have.
