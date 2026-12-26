### Fixed
- The 9 `battery-safety` fixtures that place a CSD17313Q2 hold KiCad 10.0.9's library text for it, so their byte-for-byte tests pass in the image. On a machine with KiCad 10.0.8 these 9 tests differ by that 1 line, as the charger's and the protect block's do.
