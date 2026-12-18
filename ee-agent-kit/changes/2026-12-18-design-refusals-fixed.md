### Fixed
- `workcenter design` refuses a footprint or a symbol no library holds, and a power symbol the power library lacks, on 1 `file:` line with exit 1 and nothing written; each ended in a Python traceback, the power symbol only after the route.
- `Design.add` refuses a second part under a reference the design holds, on 1 line that names the part already there and `refs=`; 2 blocks with their default references wrote 2 parts under each.
- `blocks.usbc` places its 2 clamps 0.3 mm apart; they stood 0.1 mm apart, under the placer's default spacing.
