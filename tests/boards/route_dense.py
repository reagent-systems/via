"""A dense board for tests/test_boardrouter.py: fan-bulb v0.1's brain board with every hand track and via
taken out, so that the router makes every connection.

    brain  examples/fan-bulb/v0.1/brain/design.py: 43 parts on 4 layers, as its own design file builds
           it; then `segments` and `vias` are emptied

FreeRouting 1.9.0 leaves connections of it open; Tracewright 0.1.1 joins every one with 0 DRC errors
(the autoroute skill, "Steps, which router").

    workcenter design tests/boards/route_dense.py --route --router tracewright --out <scratch>
"""

from __future__ import annotations

import importlib.util
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
sys.path.insert(0, str(ROOT / "tools"))
sys.dont_write_bytecode = True  # no __pycache__ beside the fixtures: a test lists the folders there

BRAIN = ROOT / "examples" / "fan-bulb" / "v0.1" / "brain" / "design.py"


def build():
    spec = importlib.util.spec_from_file_location("fan_bulb_brain_v01", BRAIN)
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    sys.path.insert(0, str(BRAIN.parent))
    spec.loader.exec_module(module)
    d = module.build()
    d.segments, d.vias = [], []
    return d
