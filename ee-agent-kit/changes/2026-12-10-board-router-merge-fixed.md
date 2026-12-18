### Fixed
- `design --route` writes the DSN of a design whose hand copper names a net no pad carries again: the legend's via keep-outs are read from the board without its tracks and vias. The route guard's own fixture raised a KeyError in `dsn()` once the board router was merged.
- After a board router (`--router tracewright`, or `auto` when it ran Tracewright), the route's `open:` line for a router that gave up with room left no longer says to route again with `--seed`, which a board router refuses: it goes straight to the placement.
