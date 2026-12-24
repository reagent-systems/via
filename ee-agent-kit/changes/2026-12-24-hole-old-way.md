### Changed
- `workcenter design` refuses a design that places a mounting hole with `d.add()`, on 1 line that names `d.mounting_hole()`; nothing is written. `design --check` still compares such a design with its files, and compares `mounting.json` too.
- A board with a mounting hole and no `mounting.json` was GREEN and is RED until each hole has its entry.
