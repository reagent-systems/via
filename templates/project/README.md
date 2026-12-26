# {name}

This board is a design that has not been built. What this page says of it rests on Via's gates (ERC, DRC,
simulation and the fabrication export) and on its parts' datasheets.

<!-- `workcenter claims .` holds each sentence that promises something, and each number with a unit, to the
     check claims.json names for it (.claude/skills/verification/SKILL.md, "What the README says"). -->

## What it is

<!-- fill: what the board does, for a reader who has never seen it. -->

## Working on it

`design.py` is the source; the `.kicad_*` files are written from it.

```sh
workcenter next .                     # the one next step
workcenter design design.py --route   # write the KiCad project from the design file
workcenter gates . --strict           # ERC, DRC, simulation, export, and this page's claims
workcenter claims . --init            # an entry to fill for each sentence that has none
```
