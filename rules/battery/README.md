# Battery safety

`limits.json` holds what the check battery-safety (`tools/battery.py`) holds a cell to: the clauses, and the
protectors and chargers whose datasheet was read, each number with its page. The ERC gate runs the check on
every schematic that says a word of a cell. A cell is held to its hardware: firmware is no protection.

| Rule | Fails when | Document |
|---|---|---|
| Cut-off | no protector stands between the cell and the board, or a part goes round its transistors | NASA JSC-20793 Rev D, 4.4 a, page 25; 5.1.2.1 a, page 34 |
| Transistors | an output drives none, a source and drain are changed over, or another part drives a gate | the same |
| Thresholds | a cut-off lies outside the cell's own limits | NASA JSC-20793 Rev D, 5.1.2.1 b, page 34 |
| Short | a cell has no overcurrent cut-off and no fuse in series (a button cell that is not charged is not held to it) | NASA JSC-20793 Rev D, 5.1.3.1 a, page 36 |
| Reverse | a pin header or a terminal takes the cell, and no diode or transistor blocks it | TI SLVA139, pages 1 and 2 |
| Charger | it gives more volts or amps than the cell takes, or its temperature input reaches no thermistor the cell's maker asks for | NASA JSC-20793 Rev D, 5.1.2.1 c and i, page 34; 6.4.2, page 61 |
| Back-feed | a supply reaches the cell with no charger between | NASA JSC-20793 Rev D, 5.1.2.1 d and e, page 34 |
| Parallel | 2 cells stand on the same 2 nets | NASA JSC-20793 Rev D, 6.6.3 i, page 77 |

NASA's document is written for crewed flight. It is free, and its clauses say the property a hand-held board
needs too. No number is taken from it: each number comes from the datasheet of the cell or of the part.

## power.json

What no schematic says stands in `power.json` beside the schematic, under "battery-safety"
(`tools/powerfile.py`). A line `battery-safety: not judged:` names each thing that is missing; it is a
warning, and `--strict` fails on it. The example is this check's part of the file: it stands as the value
of `"battery-safety"`.

A connector that the file's part "input-protection" says a board, an adapter, a vehicle or a cable feeds
is no cell, and is not asked for here. A cell this check judges is not asked for there: this check holds a
reversed cell and a lithium cell's interrupter, and input-protection holds the surge.

```json
{
  "cells": {
    "J1": {
      "chemistry": "lithium-ion",
      "volts": [2.5, 4.3],
      "charge_volts": 4.25,
      "charge_amps": 0.5,
      "thermistor": "asked",
      "protected": {
        "over_charge_volts": 4.28,
        "over_discharge_volts": 2.75,
        "over_current_amps": 2.0,
        "source": {"document": "...", "url": "https://...", "read": "2026-12-24", "second_reader": "no"}
      },
      "joined": {"how": "soldered", "why": "the tabs are soldered at assembly"},
      "source": {"document": "...", "url": "https://...", "read": "2026-12-24", "second_reader": "no"}
    }
  },
  "outputs": {"J3": "the load; it gives no current"},
  "not_cells": {"J4": "why the net VBAT here is no cell"}
}
```

| Key | What it says |
|---|---|
| `cells` | the part each cell is joined at: a connector, a holder, the pad of its plus tab |
| `chemistry` | `lithium-ion`, `lithium primary` (never charged) or `other`; read from the part when left out |
| `series` | the count of cells in series, 1 when left out |
| `positive`, `negative` | the pin of each end, where the nets' names do not tell them; `TP2.1` names a pad of another part |
| `volts` | the least and greatest voltage the cell's maker allows; the cut-offs must lie inside it |
| `charge_volts`, `charge_amps` | the greatest charge voltage, its tolerance added, and the greatest charge current of the cell's datasheet |
| `thermistor` | `asked` or `not asked`: whether the cell's maker asks for the temperature to be sensed in charge |
| `protected` | the pack's own cut-offs, each at its worst tolerance; only where the pack holds a protection board. `over_charge_amps` where it states one |
| `joined` | `keyed` or `soldered` with why, or `blocked` with the part in `by` |
| `protectors`, `chargers` | the numbers of a part `limits.json` does not hold: `over_charge_volts`, `over_discharge_volts`, `over_current` (true or false), `cells`, `switch` (`inside` for a protector with its own transistors), `pins`; `volts`, `amps`, `firmware_volts`, `firmware_amps`. The numbers are for the whole battery |
| `outputs` | a second connector on the cell's net, and what is joined there |
| `not_cells` | a connector whose net is named like a cell's and holds none |

Each entry of `cells`, `protectors` and `chargers` names its document, with a `url` or a `sha256`. A part made
up for a test says `no datasheet`. The check cannot open the document: a reviewer does.
