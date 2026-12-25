# A switching regulator's layout

`layout.json` holds what the check `regulator-layout` (`tools/reglayout.py`, part of the DRC gate) holds a
switching regulator to: each rule with its document, section and page. Nothing is declared: every board is
read.

**Finding one.** An inductor that stands on a switching pin: a pin the schematic's symbol names SW, LX, PH,
L1 or the like, a pin `ics` names for its part, or OUT, S or D where a rectifier stands beside it. Or a
transistor with a rectifier or a second transistor beside the inductor.

| Rule | Fails when | Document |
|---|---|---|
| `capacitor` | no fitted capacitor of 100 nF or more joins the hot pin's net to its ground, or none on the regulator's face | 60AN066E, pages 1 and 4 |
| `close` | the gap from the pin to the capacitor takes a 2nd part of the smaller one's size, courtyard and all | 60AN066E, pages 1 and 3 |
| `loop` | no copper of the regulator's own face joins the pin to the capacitor | 60AN066E, pages 1 and 4 |
| `ground` | the capacitor's ground and the regulator's are joined neither on that face nor by vias to 1 pour on the 2nd layer | 60AN066E, page 8 |
| `diode` | the free-wheel diode is on the other face, as far as `close`, or joined through a via | 60AN066E, page 3 |
| `output` | no fitted capacitor stands on the output | 60AN066E, page 1 |
| `under` | the feedback net runs under the inductor or the diode, on any layer | 60AN066E, page 7 |
| `switch-node` | the feedback net crosses the switch node with no ground pour on a layer between | 60AN066E, page 7; SNVSAN3F, page 34 |
| `sense` | the divider, or the sense pin, meets the inductor before the output capacitor | 60AN066E, page 7 |
| `divider` | a divider resistor stands nearer the inductor than the feedback pin | SNVSAN3F, page 33 |
| `area` | the switch node has more copper than the area its pads span | 60AN066E, pages 5 and 6 |

The hot pin is the input's in a buck, the output's in a boost, both in a buck-boost. A boost with its
switch inside and its diode outside is judged from the diode.

**The limits.** The notes say `as close as possible` and give no distance. The check gives none either: it
takes its limits from the board's own footprints, as the table says. The line gives the distance measured,
the limit and the loop's area; the area itself has no limit, for no document gives one.

**`power.json`**, beside the board, says once what the netlist cannot, under "regulator-layout". The DRC gate
asks for it with a `not judged` line, which fails under `--strict`. The example is this check's part of the
file: it stands as the value of `"regulator-layout"`:

```json
{
  "parts": {
    "U3": {"switch": ["7"], "input": ["1"], "ground": ["2"], "feedback": ["4"],
           "source": "the maker's datasheet, section and page"}
  },
  "not_regulators": {"L5": "why this inductor is none: a matching inductor at an antenna"}
}
```

A pin is its number or its symbol's name; `output` names a boost's. An inductor on a pin its symbol names
as switching cannot be put under `not_regulators`, and `switch` cannot leave such a pin out.

`python3 tools/reglayout.py <project>` prints what it measured on each regulator, then the findings.
A new part whose pins have other names is 1 row of `ics`, with its document and page.
