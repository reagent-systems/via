### Added
- `Design.net_class(name, nets, width=, clearance=, via=, via_drill=, route="router")`: a net class in 1 line, each value the board's own where not given; `route="hand"` keeps the class from FreeRouting (`-inc`), and the design's own tracks for it stay as drawn.
- `workcenter design --route` prints 1 `open:` line for each net the route left open, with a likely cause the design can change (a class too wide for a pad, a pad walled in, no lane between the ends, a hand class with no copper); `--json` lists each under `route.open_nets`.
- `workcenter design --route` prints a `repeat:` line, the hash of what the router was handed and of the session it wrote.
