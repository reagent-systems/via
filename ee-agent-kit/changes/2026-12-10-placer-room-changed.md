### Changed
- The placer (`tools/placer.py`) leaves the router room at a fine-pitch chip: a row of 4 pads or more that no track passes between gets fan-out room in front of it, by its pitch and its pins on nets (1.8 mm for a QFN's 6 pins at 0.5 mm), and a pad of another net that would stand in front of a pin goes to the end of its `near` rule's reach or beside the row. `rules.escape(ref, mm)` sets another depth, and a `near` rule outranks the room.
- The placer holds the clearance between 2 parts' pads that a net class asks over the board's own, and `rules.apart(*nets, mm=)` states one the board's rule file holds; a pair too near is 1 `place:` line.
- The placer reads an outline a design draws itself (`outline_polygon`, `hole_polygons`), and a part with pins through the board takes the other face only at its drilled pads.
- A part and the parts its `near` rules hold move as 1 piece where that shortens the airwire by 2 mm or more.
