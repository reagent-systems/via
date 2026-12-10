### Fixed
- The shunt block's deck drives its current into the sense resistor's plus side (`ILOAD sn sp`): it drove it backwards, ngspice read `vout = -2`, and the deck, bounded by a greatest alone, passed whatever current flowed. Its `shunt.expect.json` now holds a least too, the sum less the gain's and the resistor's error, so a reversed, halved or doubled current fails SIM.
