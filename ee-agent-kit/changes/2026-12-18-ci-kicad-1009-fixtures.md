### Fixed
- The charger and protect fixtures hold KiCad 10.0.9's library text for the CSD17313Q2 transistor (its keywords changed in 10.0.9), so their byte-for-byte tests pass in the image; on a machine with KiCad 10.0.8 these 2 tests differ by that 1 line.
- The route guard's test holds the refusal to what it promises (no router and no KiCad started, the refusal's own stage under 0.5 s) instead of the whole design run's seconds, which a busy machine stretches.
- The gate script's held test no longer misses its hold when the stand-in make's signal lands while the test's hook is checking a command.
