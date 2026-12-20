"""3D bodies for the 2 parts KiCad's 3D library has none for, for the renders and the STEP export.

    python3 models/make_models.py      # from the board's folder; writes the 2 .wrl files here

Each body is sized from its footprint's fab outline and the maker's drawing, in the footprint's own
frame: origin at the footprint's origin, X right, Y toward the footprint's top, Z out of the board
(tools/wrlgen.py's convention).
"""

from __future__ import annotations

import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parents[3] / "tools"))

import wrlgen  # noqa: E402
from wrlgen import Mesh, box, circle, cylinder, write_wrl  # noqa: E402

LID = (0.60, 0.61, 0.64)  # a steel lid; a brighter grey renders white under KiCad's lights
SUBSTRATE = (0.20, 0.42, 0.28)
DARK = (0.10, 0.10, 0.11)
CERMET = (0.12, 0.12, 0.13)
ROTOR = (0.93, 0.93, 0.91)


def mic() -> None:
    """Infineon IM73A135V01: a 4.0 x 3.0 x 1.2 mm LGA, a laminate base under a metal lid (datasheet,
    package drawing). The sound port is in the base, over the board's hole."""
    base, lid = Mesh(SUBSTRATE), Mesh(LID)
    box(base, 0.0, 0.0, 0.0, 4.0, 3.0, 0.3)
    box(lid, 0.0, 0.0, 0.3, 3.9, 2.9, 0.9)
    write_wrl(HERE / "im73a135.wrl", [base, lid], "Infineon IM73A135V01, 4 x 3 x 1.2 mm")


def trimmer() -> None:
    """Nidec ST-4EA: a 5.0 x 4.5 mm body 2.3 mm tall, the white rotor 3.6 mm across with its slot on top
    (ST-4 catalog, outline dimensions, page 4)."""
    base, rotor, slot = Mesh(CERMET), Mesh(ROTOR), Mesh(DARK)
    box(base, 0.0, 0.0, 0.0, 5.0, 4.5, 2.0)
    cylinder(rotor, 0.0, 0.0, 2.0, 1.8, 0.3, 48)
    box(slot, 0.0, 0.0, 2.3, 3.0, 0.6, 0.06)
    write_wrl(HERE / "trimmer_st4.wrl", [base, rotor, slot], "Nidec ST-4EA trimmer, 5.0 x 4.5 x 2.3 mm")


if __name__ == "__main__":
    mic()
    trimmer()
    print(f"wrote 2 bodies into {HERE}, with {wrlgen.__name__}")
