### Fixed
- `workcenter verify` counts a requirement with several traceability rows once, as its worst row says (FAIL, then OPEN, then PASS), so a package `verify --init` made with 2 bounds on 1 requirement can say `REQUIREMENTS MET`; it read `3 of 2 pass` and never could.
