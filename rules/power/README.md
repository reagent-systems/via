# Power rules: where power enters, and the order at switch-on

What a project states for either check stands in `power.json` beside the board, under the check's id
(`tools/powerfile.py`; the board-gates skill, "What nobody declares", gives every key).

## Where power enters (`input-protection`)

`entry.json` holds what a power entry of a board is held to, each rule with its document and page. The ERC
gate reads it through `tools/powerentry.py` (check id `input-protection`).

| Rule | Held to | Document |
|---|---|---|
| `reverse` | A reversed source reaches no part that takes power: a series diode, a P-channel transistor in the supply, an N-channel one in the return, or a fuse ahead of a 1-way clamp | TI SLVA139, pages 1 and 2; SLVAE57B, page 7; SLVA862A, page 9 |
| `current` | A fuse, a PTC or a stated limit stands before the first part that takes power | TI SLVA862A, page 2 |
| `current.usb` | A USB port's host limits its current to 5.0 A at the most, so a sink needs no fuse of its own | USB 2.0, section 7.2.1.2.1, page 173 |
| `surge` | A source over 5.5 V has a TVS, a zener diode, a varistor or an RC snubber; a vehicle's supply has a clamp at any voltage | TI SLUAAL8, pages 2, 4 and 5; SLVAE57B, page 3 |
| `surge.usb` | 1.0 uF at the least stands across VBUS | USB 2.0, section 7.3.2, table 7-7, CRPB, page 179: 1.0 uF at the least; section 7.2.4.2, page 178, recommends it against the cable's flyback |
| `copper` | The track to and from the fuse carries the fuse's rated current at a rise of 100 C at the most | ECSS-Q-ST-70-12C Rev.1, annex D, the pack `ecss-q-st-70-12c-rev1` |

No document gives a number for the fuse over the load's current: `workcenter ratings` holds that share. The
stated `carries` and `limited` of `power.json`, under "input-protection", are the project's own, each with
its document. A cell that battery-safety judges is left to that check for its interrupter and for a reversed
cell (`rules/battery/README.md`); this check holds its surge.

`current.resistor` holds the rated heat of a chip resistor by its size, from Vishay's document 20035,
page 1. The copy read on 2026-12-24 is of the index's revision, 14-Apr-2026, with other bytes.

## The order supplies come up in, and the charge at switch-on (`power-sequence`)

The ERC gate reads the schematic's netlist and holds 6 things (`tools/powerseq.py`). Nothing is
declared for what the netlist says. `power-sequence.json` holds each limit and each part Via knows,
with its document, section and page.

| Line | What fails | The limit |
|---|---|---|
| `power-sequence: usb` | More capacitance on a USB port's VBUS than a port charges at plug-in. What stands behind a fuse, a ferrite, a coil, a diode, a transistor that is always on or a resistor under 44 ohm counts too | 10 uF: USB 2.0, section 7.2.4.1, page 177 |
| `power-sequence: source` | More charge at switch-on than the source behind a connector or a battery gives | What `power.json` states of the source |
| `power-sequence: fuse` | The capacitors behind a fuse melt it: C x V x V / (2 x R), with the fuse's own R | What `power.json` states of the fuse |
| `power-sequence: switch` | A load switch charges the capacitors behind it over its own limit: C x dV/dt (TI SLVA670A, section 1, page 2). A MOSFET whose body diode conducts from the supply to the load (an N-channel's source, a P-channel's drain on the supply) is no load switch: it counts as a diode on the supply's way | The switch's datasheet, here or in `power.json` |
| `power-sequence: order` | A part on 2 supplies or more, whose first supply does not come up first by what feeds and enables each | The part's datasheet, here or in `power.json` |
| `power-sequence: backfeed` | A driver or a pull-up on another supply holds a pin up while the pin's part is off, and the pin's limit follows its supply | The pin's `abs` in the part's facts (the ratings skill) |

A line that says `not judged` is a warning, and fails a `--strict` run. The line names what to state.

### Steps

1. Run `workcenter erc <project>`. Take the lines that say `not judged` last.
2. For a failure, change the design as the end of the line says. Then regenerate and run it again.
3. For a line not judged, open the datasheet the line asks for. Write what it says into `power.json`,
   beside the schematic, under "power-sequence". Write the document and the page as `source`.
4. Run `workcenter erc <project> --strict`. It passes when nothing is left.

### power.json, under "power-sequence"

Every entry holds a `source`. A name the board does not have fails, and so does an entry for a USB port
or for a part `power-sequence.json` knows.

```json
{
  "power-sequence": {
    "sources": {"+12V": {"farads_max": 1e-3, "source": "the supply's datasheet, page 2: capacitive load"}},
    "fuses": {"F1": {"volts": 12.6, "ohms_min": 0.05, "melting_a2s": 0.4, "source": "its datasheet, page 3"}},
    "switches": {"Q1": {"volts": 3.3, "rise_seconds": 0.002, "amps_max": 2, "source": "sim/q1.cir, and page 2"}},
    "parts": {"U3": {"first_then": [["AVDD", "IOVDD"]], "source": "its datasheet, page 14"}},
    "signals": {"SD_CMD": {"why": "the firmware drives it low first", "source": "firmware/main.c, card_off"}}
  }
}
```

| Table | Its key | The forms an entry takes, each with `source` |
|---|---|---|
| `sources` | The net a connector or a battery feeds | `farads_max`: the capacitance the source starts into. `limits_itself`: true, when it limits its current. `volts`, `ohms_min`, `amps_max`: V / R at plug-in. `volts`, `rise_seconds`, `amps_max`: C x V / t |
| `fuses` | The fuse | `volts`, `ohms_min`, `melting_a2s`. For a resettable fuse `melting_a2s` is its trip current squared times its time to trip |
| `switches` | The load switch or the transistor | `volts`, `rise_seconds`, `amps_max` |
| `parts` | The part | `first_then`: pairs of supply pins by their names on the symbol. `any_order`: true. `makes`: the supply pins the part drives itself |
| `signals` | The signal's net | `why`: what keeps the pin down while its part is off |

### The parts it knows

| Part | What its datasheet says | Document |
|---|---|---|
| TXS0104E | Its 2 supplies come up in any order | SCES651K, page 1 and section 8.3.3, page 20 |
| HD3SS3220 | VDD5 before VCC33, when a non-failsafe pin is pulled to another supply | SLLSES1E, section 6.3.12, page 18 |
| TPS22917 | 72 mV/us with CT open, 2300 (mV/us)*pF with CT from 100 pF; 2.5 A pulsed. The 2 slews are typical values at 5 V, the fastest the table holds | SLVSDW8B, section 7.6, page 7; section 7.1, page 5 |
| TPS20xxC | It limits its own current | SLVSAU6I, section 7.3.4, page 15 |

Not read a second time yet: each document was read on 2026-12-24 by 1 reader.

### What it does not judge

- The time between 2 supplies. HD3SS3220's 2 ms between VDD5 and VCC33 is not held: the netlist has no time.
- The order supplies go down in.
- A supply behind an enable that a processor or a connector drives: its order is not judged.
- Which supply a pin of a part with 2 supplies is of. A driver on 1 of the part's supplies gives no line.
- A pin the symbol types `passive`: it is read as no driver and no input.
- A regulator's own inrush: it is taken to raise its output under its own current limit.
