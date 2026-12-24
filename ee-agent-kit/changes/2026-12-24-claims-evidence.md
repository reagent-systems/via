### Added
- `workcenter claims <project>` holds what a README says to a check. Each sentence of `README.md`, and of each `docs/*.md` it links, that promises something (isolated, protected, cannot, tested, an absent connection however it is said) and each number with a unit needs an entry in `claims.json`, whose evidence runs again: a deck's measure at every corner, a mounting hole, a gate, the ratings, a datasheet's fact with its page, a requirement, the firmware's tests (`tools/claims.py`, `rules/claims.json`; M379).
- A README that says a board was built, measured or certified needs `build-record.json`. Without one its first section says that the board is a design that has not been built, and what stands behind its claims.
- `workcenter claims --init` writes an entry to fill for each sentence that has none, and `--text` reads the words without running anything.
- `gates --report` writes the claims that no check stands behind under a heading of their own.
