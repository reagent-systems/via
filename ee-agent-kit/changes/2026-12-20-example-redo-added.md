### Added
- `ratings.json` states a net that follows a rail (`"follows": "+3V3"`): it is judged with its rail at the same moment, so a pin whose limit follows that rail never sees the rail's greatest and least at once (M401).
- Facts take what makers print: `abs` as `[null, greatest]`, a pin held to its `operating` range where no absolute limit is printed, a pin's internal `pull`, kind `thermistor` (held at `ohms_hot`), a switch's contact `pairs`, `volts_forward` and `volts_saturation` as rows at several currents, and a connector's `values` (M399, M400).
- The `params` model fix folds PSpice's doubled `PARAMS: PARAMS:` (TI's TPS63000 model) for ngspice (M404).
