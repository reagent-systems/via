### Fixed
- `workcenter design` names a footprint or a symbol library it cannot find as 1 word a shell takes whole, in the system's own form (a backslash on Windows, quotes round a folder with a space); the test of that line expected `/` and would have failed on Windows.
- `workcenter stock` prints JLCPCB's 2 counts on a short line, as it did on a passing one: a line it failed with 371 in stock and 0 for pre-sale said only `jlcpcb has 0`.
- The SIM gate's thermal line for a project with no `library/facts` beside a `sim/thermal.json` names the parts the plan holds as not judged; it said none was asked for, under a warning that asked for one.
