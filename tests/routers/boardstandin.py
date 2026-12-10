"""A stand-in board router for tests/test_boardrouter.py: it is called as Tracewright is,
`<exe> route <board.kicad_pcb> -o <out.kicad_pcb> --json <stats.json> ...`, and does what its plan says.
The plan is the JSON file BOARD_STANDIN_PLAN names:

    {"tracks": [[net, layer, x1, y1, x2, y2, width], ...], "vias": [[net, x, y, size, drill], ...],
     "total": 3, "routed": 3, "seconds": 0.1, "exit": 0, "sleep": 0, "write": true, "strip": false,
     "version": "0.1.1", "record": "<path>", "log": "<printed>", "raw": ["(via blind ...)", ...],
     "sub": [[old, new], ...], "fail_on_call": 2}

- `record`: a JSON line is appended per call: the arguments, the folder it ran in, the board's and the
  project file's text as handed. A test reads what Via handed the router from it.
- `sleep`: seconds to wait before anything else, in a child process.
- `write`: the routed board is the handed one with the plan's tracks and vias added before its last
  bracket, as Tracewright 0.1.1 adds its own; `strip` first takes out the copper it was handed.
- `raw`: board text added as it is after the tracks and vias (a blind via, a pour); `sub`: each `old`
  text of the handed board replaced once by `new` (a footprint moved) before anything is added.
- `fail_on_call`: from that call on (counted in the `record` file), exit 3 and write nothing, as a
  router that fails in a later round of 1 route.
- the statistics file holds `connections_total`, `connections_routed` and `seconds`, as Tracewright's does.

`<exe> --version` prints `tracewright <version>`. It routes nothing: every output is the plan's.
"""

from __future__ import annotations

import json
import os
import re
import subprocess
import sys
from pathlib import Path


def net_ref(board: str, net: str) -> str:
    """The net as the board file names it in a track: its number in a board kicadgen wrote, its quoted
    name in one KiCad 10 saved."""
    m = re.search(rf'\(net (\d+) "{re.escape(net)}"\)', board)
    return m.group(1) if m else f'"{net}"'


def main(argv: list[str]) -> int:
    plan = json.loads(Path(os.environ["BOARD_STANDIN_PLAN"]).read_text(encoding="utf-8"))
    if argv[:1] == ["--version"]:
        print(f"tracewright {plan.get('version', '0.1.1')}")
        return 0
    if plan.get("sleep"):
        subprocess.run(
            [sys.executable, "-c", f"import time; time.sleep({float(plan['sleep'])})"], check=False
        )
    board = Path(argv[1])
    out = Path(argv[argv.index("-o") + 1])
    stats = Path(argv[argv.index("--json") + 1])
    text = board.read_text(encoding="utf-8")
    if plan.get("record"):
        entry = {
            "argv": argv,
            "cwd": os.getcwd(),
            "board_path": str(board),
            "board": text,
            "project": board.with_suffix(".kicad_pro").read_text(encoding="utf-8"),
        }
        with open(plan["record"], "a", encoding="utf-8") as fh:
            fh.write(json.dumps(entry) + "\n")
    print(plan.get("log", ""))
    if plan.get("fail_on_call") and plan.get("record"):
        made = len(Path(plan["record"]).read_text(encoding="utf-8").splitlines())
        if made >= int(plan["fail_on_call"]):
            return 3
    if plan.get("write", True):
        if plan.get("strip"):
            text = re.sub(r"\n\t\(segment\n(?:\t\t.*\n)*?\t\)", "", text)
        for old, new in plan.get("sub", []):
            text = text.replace(old, new, 1)
        items = []
        for net, layer, x1, y1, x2, y2, width in plan.get("tracks", []):
            items.append(
                f"\t(segment\n\t\t(start {x1} {y1})\n\t\t(end {x2} {y2})\n\t\t(width {width})\n"
                f'\t\t(layer "{layer}")\n\t\t(net {net_ref(text, net)})\n\t)\n'
            )
        for net, x, y, size, drill in plan.get("vias", []):
            items.append(
                f"\t(via\n\t\t(at {x} {y})\n\t\t(size {size})\n\t\t(drill {drill})\n"
                f'\t\t(layers "F.Cu" "B.Cu")\n\t\t(net {net_ref(text, net)})\n\t)\n'
            )
        items.extend(f"\t{raw}\n" for raw in plan.get("raw", []))
        end = text.rstrip().rfind(")")
        out.write_text(text[:end].rstrip("\n") + "\n" + "".join(items) + text[end:], encoding="utf-8")
        said = {
            "connections_total": plan.get("total", len(plan.get("tracks", []))),
            "connections_routed": plan.get("routed", len(plan.get("tracks", []))),
            "seconds": plan.get("seconds", 0.1),
        }
        stats.write_text(json.dumps(said), encoding="utf-8")
    return int(plan.get("exit", 0))


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
