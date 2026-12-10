### Changed
- A router that reads its board with a warning and does not start routing is stopped 5 s after the warning, with the router's own line and what to try, not at the time limit.
- `workcenter design --route` with no `--timeout` stops the router after 120 s and 20 s for each pad-to-pad connection, 900 s at most (it was 900 s for every board), and the line says the board's size and what to try. `--timeout N` is kept as given.
- A net of 1 pad that the design draws copper on goes to the router with its 1 pin: FreeRouting 1.9.0 stopped at a via on such a net.
- A `workcenter` command started by another logged command writes its timing line into the outer command's line, as a stage `<command>` and its stages as `<command>: <stage>`, and no line of its own.
