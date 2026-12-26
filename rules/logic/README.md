# Logic levels

`levels.json` holds what the datasheets of parts say of their logic pins: from what voltage an input reads
a high and up to what voltage a low, and what an output gives for each. The ERC gate holds every output to
the inputs it drives with it (check `logic-levels`, `tools/logiclevels.py`). A project writes the levels of
a part this table lacks in `library/logic/<part>.json`, in its own folder or a folder above it, in the same
form. A part this table holds is read here: a project's own entry for it is not read, and the run's report
(`build/logic-levels/report.json`) says so.

## What the gate asks for, and where it goes

| The line says | Do |
|---|---|
| `nothing states the logic levels of its pin ...` | Write the part's entry in `library/logic/`, below. A pin that carries no logic level (an audio output, a USB pair, a sense input): state it in `pins.json`, under "logic-levels", under `pins` as `analog`. The 2 halves of a differential pair of 1 part (OUT+ beside OUT-) are not asked for. |
| `nothing states the voltage of <rail>` | State the rail under `nets`, or in `ratings.json`'s `nets` where the project has one. |
| `only pulls low, and no resistor joins ... to a rail` | Fit the pull-up. Where the firmware switches on a pull-up inside a part, state it under `pulls` with the greatest ohms of the datasheet. |
| `can each drive, and only 1 way holds` | Where the signal never runs the failing way, state the pin that only reads as `input` under `pins`. |
| `the datasheet states that level at ...` | The 2 datasheets leave the level open. Fit parts whose datasheets meet. Else the owner may accept it under `accepted`. |
| `and nothing states from what voltage it reads a high` | Write the entry of the part that reads: the signal comes from a lower supply. The line is `not judged`, a warning, and fails with `--strict` until then. Where the reader's VIH is above the driver's high, fit a level shifter. |

## pins.json, beside the schematic

What the project states for this check stands under "logic-levels" in `pins.json` (`tools/pinsfile.py`).
Every key may be left out, and most projects need no part.

```json
{"logic-levels": {
  "nets": {"VSYS": {"volts": [3.0, 4.2], "source": "the cell's datasheet, page 4"}},
  "pins": {
    "U4.10": {"role": "input", "source": "the firmware's pin plan, README"},
    "J1.*": {"role": "analog", "source": "a differential memory bus, not logic levels"}
  },
  "pulls": {"CHG_INT": {"pin": "U1.38", "ohms": 80000, "source": "RP2040 Datasheet, table 646"}},
  "accepted": [
    {"net": "TX", "state": "low", "why": "...", "by": "the owner's decision of 2026-12-24"}
  ]
}}
```

- `pins`: `input`, `output`, `io`, `open_drain`, `analog` or `unused`. A statement the part's datasheet
  contradicts (an input-only pin as `analog`) fails. A pattern (`J1.*`) takes `analog` and `unused` alone.
- `accepted`: a `not judged` level alone, never a failure, and an entry nothing needs fails.

## An entry

```json
{"parts": [{
  "mpns": ["SN74LVC1G07*"],
  "source": {"document": "SCES296AG datasheet", "revision": "revised October 2025",
             "url": "https://...", "sha256": "...", "read": "2026-12-24", "second_reader": "no"},
  "pins": [
    {"numbers": ["2"], "role": "input", "supply": "5", "leak": 5e-6, "page": [5, 6],
     "in": [{"supply": [3, 3.6], "vih": 2, "vil": 0.8},
            {"supply": [4.5, 5.5], "vih": {"times": 0.7}, "vil": {"times": 0.3}}]},
    {"numbers": ["4"], "role": "open_drain", "supply": "5", "page": 6,
     "out": [{"supply": 3, "vol": 0.4, "amps": 0.016}]}
  ]
}]}
```

- `mpns` are matched against the part number `parts.csv` or the symbol's `MPN` field gives (`*` stands for
  any ending), `values` against the Value of a part with no number.
- A group names its pins by `names`, as the symbol does without KiCad's markup (`~{CS}` is `CS`, `V_{CCA}`
  is `VCCA`; `GPIO*` takes them all), or by `numbers`. The first group that names a pin wins.
- `supply` is the pin whose net the rows follow, by name or number; `@pull-up` where a threshold is a
  share of the rail the line is pulled up to.
- `vih` is the least voltage read as a high: VIH at its minimum, or VT+ at its maximum. `vil` is the
  greatest read as a low: VIL at its maximum, or VT- at its minimum. `voh` is VOH at its minimum, `vol` is
  VOL at its maximum. Never a typical value where the datasheet gives a limit.
- A level is volts, or `{"times": 0.7, "plus": 0}` for a share of the supply and what is added.
- A row's `supply` is the range it holds over, or 1 voltage. Between 2 voltages the gate takes a line.
  Above the last one, up to `operating`, an output counts as strong as at the last, and a threshold as the
  same share of the supply, where the table's own last 2 rows show that share falling.
- `amps` is the row's load, the one the table states the level at. The gate takes the lightest row at or
  above the net's own load. A level measured with a high-impedance load, or in a table that names no load,
  is a row of `"amps": 0` with `load`, the words the line prints for it: a typical source current beside
  VOH is no test condition of VOH. That current is a row of its own, and its `load` says it is typical. A
  row of no load alone proves no failure: the line is `not judged`.
- `channels` names a bidirectional translator's 2 pins of each signal. An output on 1 side, or inputs alone,
  gives both pins their direction. Between 2 other pins that may each drive, the line says `where U1 ...
  drives U2 ...`.
- `leak` is the pin's greatest input current. `pull` is a pull-up inside the part that is always there
  while the part is enabled. `floating-inputs` counts it as what holds the pin's net, to the rail of the
  pin's `supply`, where nothing but a rail reaches the part's enable (`tools/floating_inputs.py`).
- `page` is the page the datasheet prints.

Every document of `levels.json` is in `rules/references/index.json`, and `workcenter references rules`
checks it. Each entry was read on 2026-12-24 by 1 reader; none has had a second reading yet
(`second_reader`). TI's site served SCES351Y with other bytes than the copy the index names, under the same
revision letter; the numbers of `SN74LVC1G17` were read from the served copy.

The ESP32-S3 chip is not in the table: `examples/fan-bulb` keeps its datasheet, and the index names no document
the repository holds. That project writes the chip's levels in its own `library/logic/`.

## What the check does not hold

- A signal from or to another board: a connector's own levels are not asked for.
- A transistor as a driver or as a level shifter, and a wire that passes through one: the pull-up on each
  side is judged, not the channel between them.
- The tolerance of a resistor, noise margin, edge rates, and a voltage over an input's absolute maximum
  (`workcenter ratings` holds that).
