# Signals: the data of the swapped-signals check

`signals.json` here holds what `tools/signals.py` judges a schematic's signals by, each with its document,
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

## What a project states

`pins.json` stands beside the schematic. Under "swapped-signals" it says once what no file of the project
can say (`tools/pinsfile.py`):

    {"swapped-signals": {
       "pins": {"U1.GPIO16": {"as": "USB_DP", "software": true, "from": "firmware/usb.c, PIO USB"}},
       "pullups": {"I2C_SDA": {"board": "../motion", "net": "I2C_SDA"},
                   "SOM_SDA": {"inside": "U1", "from": "module datasheet, section 5, page 21"}},
       "speeds": {"I2C_SDA": "fast-plus"},
       "polarity": {"U2.RXN": "datasheet, section 8.3, page 20: the receiver inverts"}}}

- `pins`: the function of a pin nothing names, with the datasheet's page or the firmware file. A pin is
  its reference, a dot, and its number or its name. `software` is asked where a table gives the pin
  another function of the same bus and the firmware drives the line itself. A pin whose own name is its
  function takes no other.
- `pullups`: where an I2C line's pull-up is, when it is not a resistor on this board. Another board's
  schematic is read to see it. A pull-up inside a part that the file states under "logic-levels"
  (`pulls`) is read here too.
- `speeds`: `standard`, `fast` or `fast-plus`. A line with none is held to standard mode.
- `polarity`: the document that lets a pair stand with P and N exchanged.

An unknown key, a pin that is not there and a statement with no source are refused.
