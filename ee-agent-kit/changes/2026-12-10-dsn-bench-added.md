### Added
- `workcenter bench --contestants <file> [--repeat N]`: several routers on 1 DSN per board, each a router of Via or a FreeRouting-style command line (`-de {dsn} -do {ses}`); each session is read back by Via, judged by KiCad's DRC and scored in `<out>/dsnbench.md` (time, peak memory, unconnected, DRC errors by kind, vias, track length, whether a run repeats run 1).
