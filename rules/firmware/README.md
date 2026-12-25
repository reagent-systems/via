# The makers' pin tables

1 file per microcontroller family, for the check that holds a firmware's pin map to the schematic
(`tools/firmwarepins.py`, a part of `workcenter erc` and `workcenter gates`). Each says what each GPIO can
do, read off the maker's datasheet, with its document, its tables and its pages.

| File | Part | Document | Read from |
|---|---|---|---|
| `esp32.json` | ESP32 | ESP32 Series Datasheet v5.3 | table 2-1 (pages 14, 15), table 6-1 note 2 (page 61: GPIO34 to GPIO39 are input-only), table 4-6 (pages 47, 48) |
| `esp32-s3.json` | ESP32-S3 | ESP32-S3 Series Datasheet v2.2 | table 2-4 (pages 21, 22), table 2-8 (page 24), table 2-9 note 2 (page 28), section 2.3.4 (page 25) |
| `rp2040.json` | RP2040 | RP2040 Datasheet, build date 17/12/2026 | table 2 (pages 13, 14), table 1 (page 12) |
| `stm32g030.json` | STM32G030 | DS12991 Rev 6 | tables 13 to 17 (pages 35 to 37), table 12 (pages 31 to 34), figures 3 to 6 (pages 29, 30) |

## What the check asks

The check finds the map by itself: every name a source under `firmware/`, `fw/` or `src/` gives to a pin
(`#define LED_PIN 5`, STM32's `LED_Pin` with `LED_GPIO_Port`, a constant, an enum, MicroPython's `Pin(5)`, a
devicetree's `gpios` and pin control). It takes the net of the same name, without PIN, GPIO and such at the ends. Give each
name its net's name and nothing else is asked. What no source says stands in `firmware-pins.json`, beside
the schematic, by the microcontroller's reference:

- `map`: the files that hold the map, where the firmware holds more than this board's, or the board more
  than 1 microcontroller.
- `nets`: a name of the map whose net is called otherwise: `{"PIN_STATUS": "LED"}`.
- `use`: what a pin does, where the sources do not say it in a call the check reads: `in`, `out`, `inout`,
  or a function (`"UART1 TX"`, `"I2C SDA"`, `"ADC"`, `"PWM"`).
- `unused`: a wired net the firmware never touches, with the reason.
- `table`: the maker's pin table of a part Via has none of, in the form below.
- `no_firmware`: why a microcontroller has no firmware here. It stands alone.

## A table's keys


- `part`, `matches`: the family's name, and a regular expression of its part numbers. The check looks for
  it in the part's MPN field, its value and its symbol's name.
- `document` (`issuer`, `number`, `title`, `revision`, `url`, `sha256`, `read`) and `where` (the tables and
  the pages). Each document stands in `rules/references/index.json` too.
- `pins`: by GPIO, in 1 spelling (`PA5`, `P0.13`, `GPIO5`). `af`: the maker's function numbers, each with
  its function (`AF0`, `F2`; 2 names of 1 function with a `/`). `functions`: the functions with no number (an ADC
  input). `direction`: `in` for a pin with no output driver. `not_on`: a function some packages lack.
- `any_pin`: the interfaces the maker routes to any GPIO (`UART`, `SPI`, `I2C`, `PWM`, ...).
- `names`: the maker's or the symbol's own names of a pin (`TXD0`, `SENSOR_VP`), each with its GPIO.
- `default`: the functions the chip gives a pin with no line of firmware (the debug port, the USB pair,
  the boot console). A net of that name on that pin need not stand in the firmware's map.
- `packages`: by package, its part numbers (`matches`) and which GPIOs stand on each pin number. The
  symbol of the schematic is held to it.

A part with no file here is `not judged` for its functions. A project writes the file for its own part,
in this form, and names it in `firmware-pins.json` as `{"U1": {"table": "library/pins/<part>.json"}}`.
