### Fixed
- `workcenter measure` plans `let vneg = -v(out)` with the probe on ground and the reference on `/OUT`. It planned the 2 the other way round, so a right board read the opposite of its span.
