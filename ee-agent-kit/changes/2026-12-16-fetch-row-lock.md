### Fixed
- `workcenter fetch --row` started several times at once (with `&` in a shell) kept 1 row and lost the others, because each call replaced `sources.csv` with the text it read before its download. The append now holds an exclusive lock on `sources.csv.lock`, reads the rows again under it and writes through its own temporary file; the lock file is removed when it is freed (M350).
