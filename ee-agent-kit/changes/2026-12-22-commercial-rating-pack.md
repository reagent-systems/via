### Added
- A rating pack for a commercial product, `commercial-rome-toolkit-1993-level-iii`: Derating Level III, the least, of table D1-2 of the Rome Laboratory Reliability Engineer's Toolkit (April 1993). It holds an IC's junction at 125 C or its maker's maximum. What the table does not name stands at the maker's own limit, and the line says that no derating is added. `nasa-eee-inst-002` stays the default.
- `ratings`, `sim`, `gates`, `next`, the gates report and the JSON records print the pack that judged the board, with its document, on a line of its own.
- `workcenter ratings` takes a part of several elements in 1 body (`assembly`, a joystick), a varistor (`varistor`), a fusible resistor (`fusible`) and a part's recommended operating junction (`junction_operating`).
