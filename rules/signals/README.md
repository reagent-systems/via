# Signals: the data of the swapped-signals check

`signals.json` holds what `tools/signals.py` judges a schematic's signals by, each with its document,
section and page. The ERC gate runs the check.

- `i2c`: the sink currents, rise times and pin capacitance of NXP's UM10204, for a pull-up's least and
  greatest value.
- `usb2`, `superspeed`: the contacts of D+ and D-, the inversion a SuperSpeed receiver does, the
  receptacle's transmit and receive pairs.
- `chips`: the pin functions of chips whose KiCad symbols list none. `by_remainder` gives a pin's
  functions by its GPIO number's remainder (the RP2040's table repeats every 4 pins); `any` says the
  chip routes any UART, I2C or SPI signal to any GPIO; `by_number` names the pins with a fixed function.

To add a chip: put its datasheet in `rules/references/index.json`, add its row under `documents` and
`chips` with the table's page, and a case to `tests/test_signals.py`. No value is typed from memory.
