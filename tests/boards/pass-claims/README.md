# divider

This board is a design that has not been built. The gates (ERC, DRC, simulation, export) stand behind what
this page says, and `claims.json` names the check of each sentence.

## What it does

R1 and R2, 10 kΩ each, halve the supply: the output is 2.5 V.
The board is 25 x 20 mm with 2 layers.

| Question | Answer |
|---|---|
| The screws | Nothing ties GND to the mounting holes: a screw does not touch the pour. |
| The input | It has no protection against a surge, and what a surge does to it is not verified. |

The output stays within its limits over the temperature range, which is verified in ngspice at each corner.
