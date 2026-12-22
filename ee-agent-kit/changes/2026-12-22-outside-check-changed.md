### Changed
- `workcenter ratings` holds each potentiometer of an `assembly` (a joystick) to the pack's row for a variable resistor, at the whole part's greatest temperature where its maker prints none of the element. The row was left out before and the line said so.
- `workcenter ratings` takes no voltage stated for a capacitor, a resistor or a thermistor under what the sources of its 2 nets put across it, as it does for a varistor, a fuse and a switch.
- A connector's facts take `contact.loaded`, the maker's rating of each contact with several carrying at once: `ratings` holds each contact to it once 2 carry, and the SIM gate lets source contacts side by side share a net's current only under it. Before, the gate asked each to state the whole.
