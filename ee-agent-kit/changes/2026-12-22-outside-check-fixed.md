### Fixed
- `workcenter fields` gave no result on a lane of more than 16 pieces of copper (`Unused primitive (type: Polygon)`): each polygon of a net has a priority over the one before now, so openEMS keeps the order the model counts by.
- The SIM gate works the least heat of a controller whose MOSFET stands outside it (its own supply current's), and of a buck whose datasheet prints no efficiency, from its switch's RDS(on) (`switching.ohms_on`, with `node` for a high-side switch's SOURCE pins). Both were `not judged` with no step that could clear them.
- The SIM gate no longer follows an open drain's pull-up through a rail into the inductor of the buck that makes the rail.
- `workcenter ratings` failed a supply pin whose maker prints a working range and no absolute limit at the 0 V it stands at while it is off.
- `workcenter sources` finds a revision that a PDF prints with control characters for its gaps.
