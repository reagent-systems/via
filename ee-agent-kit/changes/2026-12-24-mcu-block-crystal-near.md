### Fixed
- `blocks.mcu` places the crystal 5 mm from XIN and XOUT with its load capacitors beside its pads; it stood 14 mm away on the IC's other side, and `pass-block-mcu` routed XIN over 20 mm and 2 vias with no ground under it.
