# Power entry rules

`entry.json` holds what a power entry of a board is held to, each rule with its document and page. The ERC
gate reads it through `tools/powerentry.py` (check id `input-protection`).

| Rule | Held to | Document |
|---|---|---|
| `reverse` | A reversed source reaches no part that takes power: a series diode, a P-channel transistor in the supply, an N-channel one in the return, or a fuse ahead of a 1-way clamp | TI SLVA139, pages 1 and 2; SLVAE57B, page 7; SLVA862A, page 9 |
| `current` | A fuse, a PTC or a stated limit stands before the first part that takes power | TI SLVA862A, page 2 |
| `current.usb` | A USB port's host limits its current to 5.0 A at the most, so a sink needs no fuse of its own | USB 2.0, section 7.2.1.2.1, page 173 |
| `surge` | A source over 5.5 V has a TVS, a zener diode, a varistor or an RC snubber; a vehicle's supply has a clamp at any voltage | TI SLUAAL8, pages 2, 4 and 5; SLVAE57B, page 3 |
| `surge.usb` | 1.0 uF at the least stands across VBUS | USB 2.0, section 7.2.4.2, page 178 |
| `copper` | The track to and from the fuse carries the fuse's rated current at a rise of 100 C at the most | ECSS-Q-ST-70-12C Rev.1, annex D, the pack `ecss-q-st-70-12c-rev1` |

No document gives a number for the fuse over the load's current: `workcenter ratings` holds that share. The
stated `carries` and `limited` of `power-entry.json` are the project's own, each with its document.

`current.resistor` holds the rated heat of a chip resistor by its size, from Vishay's document 20035,
page 1. The copy read on 2026-12-24 is of the index's revision, 14-Apr-2026, with other bytes.
