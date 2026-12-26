### Changed
- A README's sentence that says isolated, galvanic, earth fault, floating, creepage, clearance, SELV, mains, reinforced and the like needs an entry in `claims.json`, and a barrier of `mounting.json` is evidence for it: `{"barrier": "<its name>"}` holds while the DRC gate holds the barrier.
- `workcenter claims` reads the README of a version folder (`v0.1/README.md`) for each board under it (`v0.1/driver/`); each entry of the `claims.json` beside it names its `board`.
- `workcenter ratings` lists KiCad's mounting hole symbols in a note and no longer as parts not judged, so a board with a mounting hole and a `ratings.json` can be GREEN with `--strict`.
