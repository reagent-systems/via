"""The copper of a fixture whose tracks are drawn, not routed: `draw(design, path)` reads its tracks.csv.

The router's tracks of pass-block-buck-2x, pass-block-charger and pass-block-usbc were 0.25 mm everywhere:
0.875 A by rules/copper/current-paths.json, on supplies of 1 A and 1.5 A. Each file holds the same
tracks, those of the supplies and their returns wider. A row is `track,net,layer,width,x1,y1,x2,y2` or
`via,net,,size,x,y,drill,`, in mm, each net by the name the board gives it.
"""

from __future__ import annotations

import csv
from pathlib import Path


def draw(design, path: Path) -> None:
    with path.open(encoding="utf-8", newline="") as fh:
        for kind, net, layer, size, *at in list(csv.reader(fh))[1:]:
            name = net.removeprefix("/")
            if kind == "via":
                design.via(name, float(at[0]), float(at[1]), size=float(size), drill=float(at[2]))
            else:
                x1, y1, x2, y2 = map(float, at)
                design.track(name, [(x1, y1), (x2, y2)], layer, width=float(size))
