#!/usr/bin/env python3
"""kicadchild — the board steps that need KiCad's `pcbnew` module, run as a child under KiCad's Python.

`design` stitches a routed board's pours: it finds the pieces of each poured net that the tracks cut
off, and a spot for a via that joins each piece to the main pour. That reads the filled board with
KiCad's own geometry, the `pcbnew` module. On Linux Via's venv sees pcbnew (install.sh makes the venv
with --system-site-packages). On macOS and Windows pcbnew lives only in the Python KiCad bundles, which
cannot hold Via's packages (numpy 2.5.4 needs Python 3.12). So tools/kicadgen.py runs this file as a
child process, under the Python `hostos.kicad_python()` names, on every platform:

    <KiCad's Python> -s kicadchild.py stitch < request.json > answer.json

The request and the answer are JSON objects, each with "contract": CONTRACT. kicadgen sends what the
search needs of the design (the poured nets with their via size and reach, the copper layers, the
keepouts, the other nets' tracks and pads); the answer is the vias found, in order, and the islands
left. kicadgen adds the vias, writes the board, has KiCad fill it, and asks again (stitch_zones).

The DRC gate asks a second step of it, `holes`: the least distance from the wall of each hole that joins
no net, and of each a screw goes through, to the copper of each net, on every copper layer, the filled
pours included (tools/holes.py). And a
third, `copper`: all of the board's copper as polygons, with its edges, its parts' bodies and the copper
bare of solder mask under a metal one (tools/isolation.py). `sheets` gives the shapes of the pictures that
show the hole check (tools/holesheet.py). All 3 take the board's copper from 1 list, `_conductors`.

The child's half is standard library and pcbnew only, and valid Python 3.9: KiCad 10's macOS build
recipe bundles 3.9.13 and its Windows vcpkg.json 3.11.5 (tools/hostos.py, kicad_python). Neither is
confirmed in a run. Only `python()` and `run()`, the parent's half, import Via's own modules.

Exit codes: 0 the answer is on stdout; 2 the request is refused; 3 pcbnew does not import in this
Python. A refusal is 1 line on stderr. KiCad's own messages on loading go to stderr too: stdout holds
the answer alone.
"""

from __future__ import annotations

import json
import math
import os
import re
import subprocess
import sys
from pathlib import Path

CONTRACT = 1
OPS = ("stitch", "holes", "copper", "sheets")
EXIT_REFUSED = 2
EXIT_NO_PCBNEW = 3
# Seconds 1 round may take before `design` stops it in 1 line (a pcbnew that hangs at load, under a
# dialog, would block it with no end). The slowest whole board write measured with stitching, every
# round and fill of the Snapdragon example's 8 vias, took 17.1 s on Linux (2026-11-27); this is 35
# times that.
TIMEOUT = 600
HERE = Path(__file__).resolve().parent
CHILD = Path(__file__).resolve()
# KiCad's Python module writes these to stderr on every load; they say nothing about the board
# (tools/workcenter KICAD_NOISE).
NOT_FOUND = "KiCad's Python (with its pcbnew module) is not found"
KICAD_NOISE = re.compile(r"Debug: Adding duplicate image handler|property\.h\(\d+\): assert")


class Missing(Exception):
    """KiCad's Python is not found, or pcbnew does not import in it: the step cannot run here."""


# ------------------------------------------------------------------ the parent's half (Via's venv)


def python() -> str | None:
    """The Python that imports KiCad's pcbnew: tools/hostos.py kicad_python(). None where no KiCad is
    found (macOS and Windows); on Linux the venv's Python, else this one."""
    if str(HERE) not in sys.path:
        sys.path.insert(0, str(HERE))
    import hostos

    return hostos.kicad_python()


def run(op: str, request: dict) -> dict:
    """Run `op` in the child under KiCad's Python: the request in on stdin, the answer out on stdout.

    Raises Missing (1 line) when KiCad's Python is not found or pcbnew does not import in it, and
    RuntimeError (1 line) when the child fails another way. The child's stderr, less KiCad's noise on
    loading, goes to this process's stderr."""
    py = python()
    if py is None:
        raise Missing(f"{NOT_FOUND}; `workcenter doctor` says where it looks")
    # -s: the user's own site folder stays out; KiCad's Python sees its own packages only.
    try:
        proc = subprocess.run(
            [py, "-s", str(CHILD), op],
            input=json.dumps({**request, "contract": CONTRACT}).encode("ascii"),
            capture_output=True,
            check=False,
            timeout=TIMEOUT,
        )
    except subprocess.TimeoutExpired:
        raise RuntimeError(f"KiCad's Python {py} did not answer {op} in {TIMEOUT} s") from None
    said = [
        ln
        for ln in proc.stderr.decode("utf-8", "replace").splitlines()
        if ln.strip() and not KICAD_NOISE.search(ln)
    ]
    if proc.returncode == EXIT_NO_PCBNEW:
        raise Missing(said[-1] if said else f"pcbnew does not import in {py}")
    if proc.returncode != 0:
        last = said[-1] if said else "no message"
        raise RuntimeError(f"KiCad's Python {py} failed on {op} (exit {proc.returncode}): {last}")
    for ln in said:
        print(ln, file=sys.stderr)
    try:
        answer = json.loads(proc.stdout.decode("ascii"))
    except ValueError:  # UnicodeDecodeError is one
        raise RuntimeError(f"KiCad's Python {py} answered {op} with no JSON: {proc.stdout[:80]!r}") from None
    got = answer.get("contract") if isinstance(answer, dict) else None
    if got != CONTRACT:
        raise RuntimeError(f"KiCad's Python {py} answered contract {got!r}, not {CONTRACT}")
    return answer


# ------------------------------------------------------- the child's half (KiCad's Python, 3.9 on)


def _inside_polygon(x: float, y: float, poly) -> bool:
    """Even-odd point-in-polygon test: kicadgen._inside_polygon, line for line."""
    inside = False
    # No strict=: Python 3.9 has none, and the 2 lists are 1 length.
    for (x1, y1), (x2, y2) in zip(poly, poly[1:] + poly[:1]):  # noqa: B905
        if (y1 > y) != (y2 > y) and x < x1 + (y - y1) * (x2 - x1) / (y2 - y1):
            inside = not inside
    return inside


def _seg_dist(p, a, b) -> float:
    """Distance from point p to segment ab: kicadgen._seg_dist, line for line."""
    (px, py), (ax, ay), (bx, by) = p, a, b
    dx, dy = bx - ax, by - ay
    if dx == dy == 0:
        return math.hypot(px - ax, py - ay)
    u = max(0.0, min(1.0, ((px - ax) * dx + (py - ay) * dy) / (dx * dx + dy * dy)))
    return math.hypot(px - (ax + u * dx), py - (ay + u * dy))


def in_keepout(keepouts: list, x: float, y: float, r: float) -> bool:
    """kicadgen.Design.in_keepout on the request's keepouts: a via of radius `r` at (x, y) touches one.
    An area with "copper": false lets vias through."""
    for k in keepouts:
        if not k.get("copper", True):
            continue
        poly = k["polygon"]
        edges = zip(poly, poly[1:] + poly[:1])  # noqa: B905  (Python 3.9 has no strict=)
        if _inside_polygon(x, y, poly) or min(_seg_dist((x, y), a, b) for a, b in edges) < r:
            return True
    return False


def pour_pieces(pcbnew, pcb: str, net: str) -> dict:
    """How the filled pours of `net` hang together, read with KiCad's own geometry (pcbnew).

    Returns {"pieces": [(layer, polys, index, items)], "components": [set of piece ids]}: one piece per
    filled polygon, `items` the pads and vias of the net it touches, and components joined by the
    through-hole pads and vias shared between layers. Every piece that holds an item should end up in
    one component; the rest are the islands the DRC reports as unconnected zone-to-zone.
    """
    board = pcbnew.LoadBoard(str(pcb))
    code = board.GetNetcodeFromNetname(net)
    pieces: list = []
    for zone in board.Zones():
        if zone.GetNetCode() != code:
            continue
        for layer in zone.GetLayerSet().CuStack():
            polys = zone.GetFilledPolysList(layer)
            for i in range(polys.OutlineCount()):
                pieces.append((pcbnew.LayerName(layer), polys, i, []))
    items = []  # (position, layers, drill)
    copper = {pcbnew.LayerName(ly) for ly in board.GetEnabledLayers().CuStack()}  # a via spans them all
    for fp in board.GetFootprints():
        for pad in fp.Pads():
            if pad.GetNetCode() == code:
                layers = {pcbnew.LayerName(ly) for ly in pad.GetLayerSet().CuStack()}
                items.append((pad.GetPosition(), layers, f"{fp.GetReference()}.{pad.GetNumber()}"))
    for track in board.GetTracks():
        if track.GetClass() == "PCB_VIA" and track.GetNetCode() == code:
            items.append(
                (
                    track.GetPosition(),
                    copper,
                    f"via@{track.GetPosition().x / 1e6:.2f},{track.GetPosition().y / 1e6:.2f}",
                )
            )
    parent = list(range(len(pieces)))

    def find(i: int) -> int:
        while parent[i] != i:
            parent[i] = parent[parent[i]]
            i = parent[i]
        return i

    for pos, layers, name in items:
        touched = [
            k for k, (layer, polys, i, _) in enumerate(pieces) if layer in layers and polys.Contains(pos, i)
        ]
        for k in touched:
            pieces[k][3].append(name)
        for k in touched[1:]:
            parent[find(k)] = find(touched[0])
    groups: dict = {}
    for k in range(len(pieces)):
        groups.setdefault(find(k), set()).add(k)

    def area(group: set) -> float:
        return sum(pieces[k][1].Outline(pieces[k][2]).Area() for k in group)

    return {"pieces": pieces, "components": sorted(groups.values(), key=area, reverse=True)}


def stitch(pcbnew, request: dict) -> dict:
    """1 round of kicadgen.stitch_zones on the filled board `request["pcb"]`: for each poured net in
    turn, each island that holds a pad or a via gets a via into another component of the pour, the
    biggest first, on another layer. Returns {"stitches": [{net, at, layer, to, island}], "left":
    [island]}, in the order found; an island is the sorted names of the pads and vias it holds."""
    pcb = request["pcb"]
    copper = list(request["copper"])
    stitches: list = []
    left: list = []
    for job in request["nets"]:
        net, size, drill = job["net"], job["size"], job["drill"]
        graph = pour_pieces(pcbnew, pcb, net)
        pieces, components = graph["pieces"], graph["components"]
        if not components:
            continue
        holes = _holes(pcbnew, pcb)
        for n, comp in enumerate(components[1:], start=1):
            if not any(pieces[k][3] for k in comp):
                continue  # a bare island: KiCad drops it
            spot = None
            # Land the via in the biggest other component first; any merge is progress.
            for m_comp in components[:n] + components[n + 1 :]:
                for k in comp:
                    layer, polys, i, names = pieces[k]
                    for other in (ly for ly in copper if ly != layer):
                        targets = [pieces[m] for m in m_comp if pieces[m][0] == other]
                        # The via passes every other layer too: there it sits in the net's own
                        # pour or keeps clear of the other nets' copper (P17).
                        rest = [ly for ly in copper if ly not in (layer, other)]
                        spot = _via_spot(
                            pcbnew,
                            polys,
                            i,
                            targets,
                            size / 2,
                            drill / 2,
                            holes,
                            blocked=via_blocker(pcbnew, request, pieces, net, size / 2, rest, job["reach"]),
                        )
                        if spot:
                            break
                    if spot:
                        break
                if spot:
                    break
            island = sorted({n for k in comp for n in pieces[k][3]})
            if spot is None:
                left.append(island)
                continue
            stitches.append({"net": net, "at": list(spot), "layer": layer, "to": other, "island": island})
            holes.append((pcbnew.VECTOR2I_MM(*spot), drill / 2))
    return {"stitches": stitches, "left": left}


def via_blocker(pcbnew, request: dict, pieces: list, net: str, r: float, rest: list, reach: dict):
    """The `blocked` test for a stitching via of `net` and radius `r`: True where a keepout refuses it,
    or where on one of the `rest` layers (those it passes without joining) it is neither inside the
    net's own fill nor clear of the other nets' tracks and pads by `reach[layer]`, the copper clearance
    or the layer's hole clearance, whichever is further (kicadgen.Design.via_reach, M79)."""
    keepouts = request.get("keepouts", [])
    segments = request.get("segments", [])
    boxes = request.get("boxes", [])

    def clear_on(layer: str, x: float, y: float) -> bool:
        if any(_inside_fill(pcbnew, polys, i, x, y, r + 0.05) for ly, polys, i, _ in pieces if ly == layer):
            return True
        far = reach[layer]
        for n, a, b, w, ly in segments:
            if ly == layer and n != net and _seg_dist((x, y), a, b) < far + w / 2:
                return False
        for pad in boxes:
            if pad["layer"] == layer and pad["net"] != net:
                dx = max(pad["x1"] - x, 0.0, x - pad["x2"])
                dy = max(pad["y1"] - y, 0.0, y - pad["y2"])
                if math.hypot(dx, dy) < far:
                    return False
        return True

    def blocked(x: float, y: float) -> bool:
        return in_keepout(keepouts, x, y, r) or not all(clear_on(ly, x, y) for ly in rest)

    return blocked


def _inside_fill(pcbnew, polys, index: int, x: float, y: float, margin: float) -> bool:
    """Is a disc of radius `margin` at (x, y) inside filled polygon `index` of `polys`? Tested at its
    centre and at 16 points round its rim."""
    if not polys.Contains(pcbnew.VECTOR2I_MM(x, y), index):
        return False
    return all(
        polys.Contains(
            pcbnew.VECTOR2I_MM(
                x + margin * math.cos(k * math.pi / 8), y + margin * math.sin(k * math.pi / 8)
            ),
            index,
        )
        for k in range(16)
    )


def _holes(pcbnew, pcb: str) -> list:
    """(position, radius) of every drilled hole on the board: pads, mounting holes, vias."""
    board = pcbnew.LoadBoard(str(pcb))
    holes = []
    for fp in board.GetFootprints():
        for pad in fp.Pads():
            if pad.GetDrillSizeX() > 0:
                holes.append((pad.GetPosition(), max(pad.GetDrillSizeX(), pad.GetDrillSizeY()) / 2e6))
    for track in board.GetTracks():
        if track.GetClass() == "PCB_VIA":
            holes.append((track.GetPosition(), track.GetDrillValue() / 2e6))
    return holes


def _via_spot(
    pcbnew, polys, index: int, targets: list, radius: float, hole: float, holes: list, blocked=None
):
    """A point where a via of `radius` sits inside filled polygon `index` of `polys` and inside one of
    the target polygons on the other layer, clear of every other hole and of every point `blocked`
    refuses (a keepout: the pour may fill one, a via may not sit in it). Scans a 0.1 mm grid from the
    polygon's centre outwards; None when nothing fits."""
    if not targets:
        return None
    bb = polys.Outline(index).BBox()
    cx, cy = (bb.GetLeft() + bb.GetRight()) / 2e6, (bb.GetTop() + bb.GetBottom()) / 2e6
    step = 0.1
    nx = int((bb.GetRight() - bb.GetLeft()) / 1e6 / step) + 1
    ny = int((bb.GetBottom() - bb.GetTop()) / 1e6 / step) + 1
    candidates = [
        (bb.GetLeft() / 1e6 + ix * step, bb.GetTop() / 1e6 + iy * step)
        for ix in range(nx)
        for iy in range(ny)
    ]
    candidates.sort(key=lambda c: (c[0] - cx) ** 2 + (c[1] - cy) ** 2)
    margin = radius + 0.05

    def inside(poly, i, x, y) -> bool:
        return _inside_fill(pcbnew, poly, i, x, y, margin)

    for x, y in candidates:
        if not inside(polys, index, x, y):
            continue
        if not any(inside(tp, ti, x, y) for _, tp, ti, _ in targets):
            continue
        if blocked is not None and blocked(x, y):
            continue
        p = pcbnew.VECTOR2I_MM(x, y)
        if any(math.hypot((p.x - hp.x) / 1e6, (p.y - hp.y) / 1e6) < hole + hr + 0.25 for hp, hr in holes):
            continue
        return (round(x, 3), round(y, 3))
    return None


def gap(a, b, limit: int):
    """The distance from shape `a` to shape `b` in nm when it is under `limit`, else None
    (tools/inspect_board.py gap; to 100 nm here). SWIG maps SHAPE::Collide(const SHAPE*, int) on `a`."""
    if not a.Collide(b, limit):
        return None
    if a.Collide(b, 0):
        return 0
    lo, hi = 0, limit
    while hi - lo > 100:
        mid = (lo + hi) // 2
        if a.Collide(b, mid):
            hi = mid
        else:
            lo = mid
    return hi


def _ring(pad) -> bool:
    """Whether a pad's copper is wider than its drill."""
    drill, size = pad.GetDrillSize(), pad.GetSize()
    return size.x > drill.x or size.y > drill.y


def names_of(board) -> dict:
    """{a footprint's UUID: its name in an answer}: its reference, and its place beside it where another
    footprint has the same one or it has none (`REF**` of parts that are in no schematic), so that no
    footprint stands for another."""
    every = list(board.GetFootprints())
    count: dict = {}
    for fp in every:
        count[fp.GetReference()] = count.get(fp.GetReference(), 0) + 1
    out: dict = {}
    for fp in every:
        ref, at = fp.GetReference(), fp.GetPosition()
        name = ref
        if not ref or count[ref] > 1:
            name = f"{ref or 'a footprint'} at ({at.x / 1e6:g}, {at.y / 1e6:g})"
        while name in out.values():
            name += " again"
        out[fp.m_Uuid.AsString()] = name
    return out


NOTCH_TURN = 165.0  # degrees, below


def notches(ring: list, least: float, widest: float) -> list:
    """The notches of an outline a fastener could stand in, each as its points: the wall of a U slot or a
    half hole open to the board's edge. `ring` is a closed outline [x, y]; `least` and `widest` the width
    of the narrowest and the widest, in its unit.

    A notch holds a fastener from 2 sides: its wall turns through half a circle against the outline's own
    way with no turn back. An arc comes as chords, which leave up to 1 chord's angle out at each end, so
    165 degrees are asked and not 180. The corner of an L turns 90."""
    pts = [p for k, p in enumerate(ring) if p != ring[k - 1]]
    n = len(pts)
    if n < 4:
        return []
    area = sum(a[0] * b[1] - b[0] * a[1] for a, b in zip(pts, pts[1:] + pts[:1]))  # noqa: B905
    way = 1 if area > 0 else -1

    def turn(k: int) -> float:
        (ax, ay), (bx, by), (cx, cy) = pts[k - 1], pts[k], pts[(k + 1) % n]
        ux, uy, vx, vy = bx - ax, by - ay, cx - bx, cy - by
        return way * math.degrees(math.atan2(ux * vy - uy * vx, ux * vx + uy * vy))

    turns = [turn(k) for k in range(n)]
    first = next((k for k in range(n) if turns[k] > 0.5), None)
    if first is None:
        return []
    out, run = [], []
    for step in range(1, n + 1):
        k = (first + step) % n
        if turns[k] <= 0.5:
            run.append(k)
            continue
        while run and turns[run[0]] > -0.5:  # a straight stretch before the first corner is the edge's
            run.pop(0)
        while run and turns[run[-1]] > -0.5:
            run.pop()
        if run and sum(turns[j] for j in run) <= -NOTCH_TURN:
            wide = max(math.hypot(pts[i][0] - pts[j][0], pts[i][1] - pts[j][1]) for i in run for j in run)
            if least <= wide <= widest:
                sides = [run[0] - 1, *run, (run[-1] + 1) % n]
                out.append([pts[j] for j in sides])
        run = []
    return out


def _passes(pcbnew, piece, most: float) -> int:
    """The widest round thing that goes through a cutout, in nm, to `most`: twice how far its outline can
    be drawn in before nothing of it is left."""
    lo, hi = 0, int(most / 2)
    while hi - lo > 1000:
        mid = (lo + hi) // 2
        less = pcbnew.SHAPE_POLY_SET(piece)
        less.Inflate(-mid, pcbnew.CORNER_STRATEGY_ROUND_ALL_CORNERS, 1000)
        if less.OutlineCount():
            lo = mid
        else:
            hi = mid
    return 2 * lo


def _sinks(pcbnew, pad) -> list:
    """The countersinks and counterbores the board asks at a pad's hole: {face (0 the front), size, angle,
    depth}, in mm and degrees; an angle of 0 is a counterbore, a depth of 0 is not stated."""
    out = []
    modes = {
        pcbnew.PAD_DRILL_POST_MACHINING_MODE_COUNTERSINK: True,
        pcbnew.PAD_DRILL_POST_MACHINING_MODE_COUNTERBORE: False,
    }
    for face, side in enumerate(("Front", "Back")):
        mode = getattr(pad, f"Get{side}PostMachiningMode")()
        if mode not in modes:
            continue
        said = [getattr(pad, f"Get{side}PostMachining{what}")() for what in ("Size", "Angle", "Depth")]
        angle = said[1] / 10 if modes[mode] else 0.0
        out.append({"face": face, "size": said[0] / 1e6, "angle": angle, "depth": said[2] / 1e6})
    return out


def _find_holes(pcbnew, board, request: dict) -> list:
    """(the answer's record, the hole's shape, the owners of its own copper, its own pads) of each hole
    `holes` measures, in the board's order: a hole with no plating, one that joins no net, one of a
    footprint in `request["refs"]`, and any hole, cutout or notch in the outline a fastener goes through:
    from `request["screw"]` mm wide, whatever its footprint is called and whatever net it is on."""
    found: list = []
    refs, screw = set(request.get("refs", [])), request.get("screw", math.inf) * 1e6
    widest_metal = request.get("metal", 0.0) * 1e6
    names = names_of(board)

    def record(ref, number, kind, at, drill, net, opened, **more) -> dict:
        return {
            "ref": ref,
            "of": ref,
            "pad": number,
            "kind": kind,
            "at": [round(at.x / 1e6, 4), round(at.y / 1e6, 4)],
            "drill": [round(v / 1e6, 4) for v in drill],
            "passes": round(min(drill) / 1e6, 4),
            "net": net,
            "open": opened,
            "sinks": [],
            **more,
        }

    for fp in board.GetFootprints():
        ref, uid = fp.GetReference(), fp.m_Uuid.AsString()
        pads = list(fp.Pads())
        drills = [min(p.GetDrillSize().x, p.GetDrillSize().y) if p.HasHole() else 0 for p in pads]
        widest = max(drills, default=0)
        for i, pad in enumerate(pads):
            if not pad.HasHole():
                continue
            bare = pad.GetAttribute() == pcbnew.PAD_ATTRIB_NPTH
            drill = pad.GetDrillSize()
            wide = drills[i] >= screw
            main = ref in refs and drills[i] == widest
            if not (main or wide or bare or not pad.GetNetname()):
                continue
            shape = pad.GetEffectiveHoleShape()
            # The hole's own copper: its pad, the pads of its number (KiCad's _TopBottom and _Via mounting
            # holes have more than 1) and any pad whose drill or centre lies in the hole.
            mine = [
                k
                for k, other in enumerate(pads)
                if k == i
                or (pad.GetNumber() and other.GetNumber() == pad.GetNumber())
                or other.GetEffectiveHoleShape().Collide(shape, 0)
            ]
            # The small vias round a mounting hole are its pad's, not holes of their own.
            if not wide and any(drills[k] >= screw for k in mine):
                continue
            # A pad on a net round a hole with no plating is copper at its wall like any other.
            own = {(uid, k) for k in mine if not (bare and pads[k].GetNetname())}
            opened = [any(pads[k].IsOnLayer(m) for k in mine) for m in (pcbnew.F_Mask, pcbnew.B_Mask)]
            kind = "bare" if bare else "plated"
            size, more = (drill.x, drill.y), {"of": ref, "sinks": _sinks(pcbnew, pad)}
            at, net = pad.GetPosition(), pad.GetNetname()
            rec = record(names[uid], pad.GetNumber(), kind, at, size, net, opened, **more)
            found.append((rec, shape, own, [pads[k] for k in mine]))
    for t in board.GetTracks():
        if t.GetClass() != "PCB_VIA":
            continue
        d = t.GetDrillValue()
        if t.GetNetname() and not (d >= screw and t.GetViaType() == pcbnew.VIATYPE_THROUGH):
            continue
        at = t.GetPosition()
        name = f"via at ({at.x / 1e6:.2f}, {at.y / 1e6:.2f})"
        opened = [not t.IsTented(m) for m in (pcbnew.F_Mask, pcbnew.B_Mask)]
        rec = record(name, "", "plated", at, (d, d), t.GetNetname(), opened, of="")
        found.append((rec, t.GetEffectiveHoleShape(), {(name, 0)}, [t]))
    outline = pcbnew.SHAPE_POLY_SET()
    board.GetBoardPolygonOutlines(outline, False)

    def cut(chain, **more) -> None:
        box = chain.BBox()
        piece = pcbnew.SHAPE_POLY_SET()
        piece.AddOutline(chain)
        at, size = box.Centre(), (box.GetWidth(), box.GetHeight())
        name = f"@{at.x / 1e6:g},{at.y / 1e6:g}"
        more = {"passes": round(_passes(pcbnew, piece, 2 * widest_metal) / 1e6, 4), **more}
        rec = record(name, "", "cutout", at, size, "", [False, False], of="", **more)
        found.append((rec, piece, set(), []))

    for o in range(outline.OutlineCount()):
        for h in range(outline.HoleCount(o)):
            cut(outline.Hole(o, h))
        ring = outline.Outline(o)
        points = [[p.x, p.y] for p in (ring.CPoint(n) for n in range(ring.PointCount()))]
        for wall in notches(points, screw, widest_metal):
            chain = pcbnew.SHAPE_LINE_CHAIN()
            for x, y in wall:
                chain.Append(int(x), int(y))
            chain.SetClosed(True)
            across = max(math.hypot(a[0] - b[0], a[1] - b[1]) for a in wall[1:-1] for b in wall[1:-1])
            cut(chain, notch=True, passes=round(across / 1e6, 4))
    return found


def holes(pcbnew, request: dict) -> dict:
    """Each hole of the board `request["pcb"]` that _find_holes names, with the least distance in mm from
    its wall to the copper of each net on every copper layer, within `request["reach"]` mm; the names of
    the board's nets; and the pours that hold no fill, which nothing can be measured to.

    A hole: {ref, of, pad, kind (bare, plated, cutout), at, drill [x, y], passes, net, near: {layer: {net:
    [mm, what]}}, own: {layer: {net, out}}, open: [F, B], sinks}. `ref` names 1 hole's footprint, `of` is its
    reference as written; `passes` the widest round thing that goes through; `own` the copper of the hole's
    own pads, `out` how far it stands from the centre at the most; `open` whether its pad is bare of solder
    mask on each face; `sinks` as _sinks gives them; `notch` is there for a cutout open to the edge."""
    board = pcbnew.LoadBoard(str(request["pcb"]))
    reach = int(request["reach"] * 1e6)
    copper = [pcbnew.LayerName(ly) for ly in board.GetEnabledLayers().CuStack()]
    conductors = _conductors(pcbnew, board, {name: board.GetLayerID(name) for name in copper})
    found = _find_holes(pcbnew, board, request)
    for rec, shape, own, pads in found:
        hx, hy = rec["at"][0] * 1e6, rec["at"][1] * 1e6
        far = reach + max(rec["drill"]) * 1e6 / 2
        near: dict = {ly: {} for ly in copper}
        for c in conductors:
            if c["owner"] in own or not _near_box(c["box"], (hx, hy, hx, hy), far):
                continue
            net = c["net"]
            for ly, copper_shape in c["shape"].items():
                told = near[ly].get(net)
                d = gap(copper_shape(), shape, reach if told is None else int(told[0] * 1e6))
                if d is not None:
                    near[ly][net] = [round(d / 1e6, 4), c["what"]]
        rec["near"] = near
        rec["own"] = {}
        for pad in pads:
            via = pad.GetClass() == "PCB_VIA"
            if not via and pad.GetAttribute() == pcbnew.PAD_ATTRIB_NPTH and not _ring(pad):
                continue
            for ly in copper:
                lid = board.GetLayerID(ly)
                if not pad.IsOnLayer(lid) or not pad.FlashLayer(lid):
                    continue
                poly = pcbnew.SHAPE_POLY_SET()
                pad.TransformShapeToPolygon(poly, lid, 0, 1000, pcbnew.ERROR_INSIDE)
                rim = [poly.Outline(k).CPoint(n) for k in range(poly.OutlineCount())
                       for n in range(poly.Outline(k).PointCount())]  # fmt: skip
                out = max((math.hypot(p.x - hx, p.y - hy) for p in rim), default=0.0) / 1e6
                was = rec["own"].get(ly)
                if was is None or out > was["out"]:
                    rec["own"][ly] = {
                        "net": pad.GetNetname() or (was or {}).get("net", ""),
                        "out": round(out, 4),
                    }
    return {
        "copper": copper,
        "holes": [rec for rec, _, _, _ in found],
        "nets": sorted(str(name) for name in board.GetNetsByName() if str(name)),
        "unfilled": _unfilled(pcbnew, board),
    }


ROUGH = 1000  # nm: how far outside its true edge a curve drawn as a polygon may stand


def _rings(polys) -> list:
    """The outlines of a KiCad polygon set, each as its points [x, y] in nm, a hole cut into its outline."""
    if any(polys.HoleCount(k) for k in range(polys.OutlineCount())):
        polys.Fracture()
    out = []
    for k in range(polys.OutlineCount()):
        ring = polys.Outline(k)
        out.append([[p.x, p.y] for p in (ring.CPoint(n) for n in range(ring.PointCount()))])
    return out


def _hull(points: list) -> list:
    """The convex hull of points [x, y], in order round it."""
    pts = sorted({(x, y) for x, y in points})
    if len(pts) < 3:
        return []

    def half(run: list) -> list:
        side: list = []
        for p in run:
            while (
                len(side) >= 2
                and (side[-1][0] - side[-2][0]) * (p[1] - side[-2][1])
                - (side[-1][1] - side[-2][1]) * (p[0] - side[-2][0])
                <= 0
            ):
                side.pop()
            side.append(p)
        return side[:-1]

    return [list(p) for p in half(pts) + half(pts[::-1])]


def _drawn(pcbnew, obj, layer: int, room: int = 0, inside: bool = False):
    """An object on 1 layer as a polygon set, never inside its true edge, or never outside it."""
    polys = pcbnew.SHAPE_POLY_SET()
    side = pcbnew.ERROR_INSIDE if inside else pcbnew.ERROR_OUTSIDE
    obj.TransformShapeToPolygon(polys, layer, room, ROUGH, side)
    return polys


def _conductors(pcbnew, board, lid: dict) -> list:
    """Each piece of copper: {net, what, ref, kind, owner, at_edge, box, shape, draw}. `shape` {layer: a
    function that gives KiCad's own shape, to measure from}, `draw` {layer: the same as a polygon set};
    `owner` is a pad's (its footprint's UUID, pad's index) and a via's (what, 0), as _find_holes names a
    hole's own copper. A plated hole's wall is copper on the layers where it has no ring. A footprint's
    fields, its Reference and its Value, are copper when they are shown on a copper layer."""
    out: list = []
    names = names_of(board)

    def add(net: str, what: str, ref: str, kind: str, obj, on: dict, owner=(), at_edge: bool = False) -> None:
        if on:
            b = obj.GetBoundingBox()
            out.append(
                {
                    "net": net,
                    "what": what,
                    "ref": ref,
                    "kind": kind,
                    "owner": owner,
                    "at_edge": at_edge,
                    "box": (b.GetLeft(), b.GetTop(), b.GetRight(), b.GetBottom()),
                    "shape": {ly: shape for ly, (shape, _) in on.items()},
                    "draw": {ly: draw for ly, (_, draw) in on.items()},
                }
            )

    # Each gives (its shape, its polygon set) as 2 functions: most copper of a board is near no hole.
    def shown(obj, layer: int) -> tuple:
        return lambda: obj.GetEffectiveShape(layer), lambda: _drawn(pcbnew, obj, layer)

    def drawing(d, ref: str) -> None:
        name = pcbnew.LayerName(d.GetLayer())
        if name in lid:
            net = d.GetNetname() if hasattr(d, "GetNetname") else ""
            what = f"a drawing or a text of {ref}" if ref else "a drawing or a text"
            add(net, what, ref, "drawing", d, {name: shown(d, lid[name])})

    def pad_wall(pad) -> tuple:
        def draw():
            polys = pcbnew.SHAPE_POLY_SET()
            pad.TransformHoleToPolygon(polys, 0, ROUGH, pcbnew.ERROR_OUTSIDE)
            return polys

        return pad.GetEffectiveHoleShape, draw

    def via_wall(via) -> tuple:
        def draw():
            at, r = via.GetPosition(), via.GetDrillValue() / 2 / math.cos(math.pi / 48)
            polys = pcbnew.SHAPE_POLY_SET()
            polys.NewOutline()
            for k in range(48):
                turn = k * math.pi / 24
                polys.Append(round(at.x + r * math.cos(turn)), round(at.y + r * math.sin(turn)))
            return polys

        return via.GetEffectiveHoleShape, draw

    def fill(zone, layer: int) -> tuple:
        return (
            lambda: zone.GetFilledPolysList(layer),
            lambda: pcbnew.SHAPE_POLY_SET(zone.GetFilledPolysList(layer)),
        )

    for fp in board.GetFootprints():
        uid = fp.m_Uuid.AsString()
        ref = names[uid]
        for i, pad in enumerate(fp.Pads()):
            kind = pad.GetAttribute()
            on = {}
            for ly, k in lid.items():
                # A bare hole whose pad is no larger than its drill leaves no copper.
                if (kind != pcbnew.PAD_ATTRIB_NPTH or _ring(pad)) and pad.IsOnLayer(k) and pad.FlashLayer(k):
                    on[ly] = shown(pad, k)
                elif kind == pcbnew.PAD_ATTRIB_PTH:
                    on[ly] = pad_wall(pad)
            rim = pad.GetProperty() == pcbnew.PAD_PROP_CASTELLATED or kind == pcbnew.PAD_ATTRIB_CONN
            what = f"pad {ref}.{pad.GetNumber()}" if pad.GetNumber() else f"a pad of {ref}"
            add(pad.GetNetname(), what, ref, "pad", pad, on, (uid, i), rim)
        for d in [*fp.GraphicalItems(), *(f for f in fp.GetFields() if f.IsVisible())]:
            drawing(d, ref)
    for t in board.GetTracks():
        at, via = t.GetPosition(), t.GetClass() == "PCB_VIA"
        kind = "via" if via else "track"
        what = f"{kind} at ({at.x / 1e6:.2f}, {at.y / 1e6:.2f})"
        on = {
            ly: via_wall(t) if via and not t.FlashLayer(k) else shown(t, k)
            for ly, k in lid.items()
            if t.IsOnLayer(k)
        }
        add(t.GetNetname(), what, "", kind, t, on, (what, 0) if via else ())
    for d in board.GetDrawings():
        drawing(d, "")
    for zone in _pours(board):
        cu = {pcbnew.LayerName(k): k for k in zone.GetLayerSet().CuStack()}
        on = {ly: fill(zone, k) for ly, k in cu.items() if zone.GetFilledPolysList(k).OutlineCount()}
        add(zone.GetNetname(), "the pour", "", "pour", zone, on)
    return out


def _pours(board) -> list:
    """The zones that hold copper: the board's and the footprints', less the rule areas."""
    zones = [*board.Zones(), *(z for fp in board.GetFootprints() for z in fp.Zones())]
    return [z for z in zones if not z.GetIsRuleArea()]


def _unfilled(pcbnew, board) -> list:
    """The pours that hold no fill on a layer where KiCad fills them: {net, layers}. A pour with no pad to
    reach on a layer is empty there however often it is filled, so a board with an empty layer is filled
    again, in memory alone, and the 2 are compared. The last thing asked of a loaded board."""

    def empty() -> dict:
        return {
            (k, ly): zone
            for k, zone in enumerate(_pours(board))
            for ly in zone.GetLayerSet().CuStack()
            if not zone.GetFilledPolysList(ly).OutlineCount()
        }

    before = empty()
    if not before:
        return []
    board.BuildConnectivity()
    pcbnew.ZONE_FILLER(board).Fill(board.Zones())
    after, out = empty(), {}
    for (k, ly), zone in before.items():
        if (k, ly) not in after:
            row = out.setdefault(k, {"net": zone.GetNetname(), "layers": []})
            row["layers"].append(pcbnew.LayerName(ly))
    return list(out.values())


def _near_box(a: tuple, b: tuple, reach: float) -> bool:
    return a[0] - reach <= b[2] and b[0] - reach <= a[2] and a[1] - reach <= b[3] and b[1] - reach <= a[3]


def _at_edge(pcbnew, conductors: list, rings: list, reach: int) -> list:
    """The copper of each net nearest to the board's outline on each layer, within `reach` nm: [{layer, net,
    what, mm, at}]. A pad that belongs at the edge (castellated, a card edge's) has a row of its own on
    each layer, with `rim`, and its net's copper inside it is left out."""
    sides = []
    for ring in rings:
        for a, b in zip(ring, ring[1:] + ring[:1]):  # noqa: B905  (Python 3.9 has no strict=)
            if a != b:
                box = (min(a[0], b[0]), min(a[1], b[1]), max(a[0], b[0]), max(a[1], b[1]))
                sides.append((a, b, box))
    rims = [c for c in conductors if c["at_edge"]]
    best: dict = {}
    for c in conductors:
        close = [s for s in sides if _near_box(c["box"], s[2], reach)]
        for layer, draw in c["draw"].items() if close else ():
            polys, key = draw(), (layer, c["net"], c["what"] if c["at_edge"] else "")
            for a, b, _ in close:
                p = pcbnew.VECTOR2I(0, 0)
                side = pcbnew.SEG(pcbnew.VECTOR2I(*a), pcbnew.VECTOR2I(*b))
                d = math.sqrt(polys.SquaredDistanceToSeg(side, p))
                told = best.get(key)
                if d >= (reach if told is None else told["mm"] * 1e6):
                    continue
                spot = (p.x, p.y, p.x, p.y)
                if not c["at_edge"] and any(
                    r["net"] == c["net"] and layer in r["draw"] and _near_box(r["box"], spot, 0) for r in rims
                ):
                    continue
                at = [round(p.x / 1e6, 3), round(p.y / 1e6, 3)]
                row = {"layer": layer, "net": c["net"], "what": c["what"], "mm": round(d / 1e6, 4), "at": at}
                best[key] = {**row, "rim": True} if c["at_edge"] else row
    return sorted(best.values(), key=lambda r: (r["layer"], r["mm"], r["net"]))


def copper(pcbnew, request: dict) -> dict:
    """The copper of the board `request["pcb"]` for tools/isolation.py:

    edge        the copper nearest to the board's outline, by layer and net, within `request["reach"]` mm.
    exposed     the copper of another part or net bare of solder mask under the body of a footprint with a
                shell, or of one of `request["bodies"]`, on its face: {ref, layer, net, what, at}.
    items       with `request["polygons"]`: each pad, via, track, drawing and pour as polygons in nm, never
                inside its true edge: {net, what, ref, kind, layers: {layer: [polygon]}}.
    walls       each edge of the laminate: the board's own (`outline`), a cutout's, and each pad's hole:
                {what, ring, outline, ref, plated}. `through` marks a wall that only a fastener is asked
                of: a via's, and a notch's, which is a part of the outline already.
    footprints  {name: {of, face, pads {number: [net]}, shell (a pad called SH), body}}, by names_of;
                `body` is the hull of its drawing on the Fab layer, else of its courtyard. The pads that
                have no number are 1 entry, "".
    holes       the records of _find_holes, as `holes` gives them but for the copper.
    unfilled    the pours that hold no fill."""
    board = pcbnew.LoadBoard(str(request["pcb"]))
    names = [pcbnew.LayerName(ly) for ly in board.GetEnabledLayers().CuStack()]
    lid = {name: board.GetLayerID(name) for name in names}
    conductors = _conductors(pcbnew, board, lid)
    walls: list = []
    footprints: dict = {}
    names_by = names_of(board)
    for fp in board.GetFootprints():
        ref = names_by[fp.m_Uuid.AsString()]
        pads: dict = {}
        for pad in fp.Pads():
            number = pad.GetNumber()
            if pad.GetNetname() not in pads.setdefault(number, []):
                pads[number].append(pad.GetNetname())
            if pad.HasHole():
                hole, at = pcbnew.SHAPE_POLY_SET(), pad.GetPosition()
                pad.TransformHoleToPolygon(hole, 0, ROUGH, pcbnew.ERROR_OUTSIDE)
                what = f"the hole of {ref} at ({at.x / 1e6:.2f}, {at.y / 1e6:.2f})"
                plated = pad.GetAttribute() != pcbnew.PAD_ATTRIB_NPTH
                walls += [
                    {"what": what, "ring": r, "outline": False, "ref": ref, "plated": plated}
                    for r in _rings(hole)
                ]
        shape: list = []
        fab = pcbnew.B_Fab if fp.IsFlipped() else pcbnew.F_Fab
        for d in fp.GraphicalItems():
            if d.GetLayer() == fab and d.GetClass() == "PCB_SHAPE":
                shape += [p for r in _rings(_drawn(pcbnew, d, fab)) for p in r]
        if not shape:
            yard = fp.GetCourtyard(pcbnew.B_CrtYd if fp.IsFlipped() else pcbnew.F_CrtYd)
            shape = [p for r in _rings(pcbnew.SHAPE_POLY_SET(yard)) for p in r]
        footprints[ref] = {
            "of": fp.GetReference(),
            "face": names[-1] if fp.IsFlipped() else names[0],
            "pads": pads,
            "shell": any(number.upper() == "SH" for number in pads),
            "body": _hull(shape),
        }
    outline = pcbnew.SHAPE_POLY_SET()
    board.GetBoardPolygonOutlines(outline, False)
    for o in range(outline.OutlineCount()):
        for h in range(-1, outline.HoleCount(o)):
            ring = outline.Outline(o) if h < 0 else outline.Hole(o, h)
            points = [[p.x, p.y] for p in (ring.CPoint(n) for n in range(ring.PointCount()))]
            box = ring.BBox().Centre()
            what = "the board's edge" if h < 0 else f"the cutout @{box.x / 1e6:g},{box.y / 1e6:g}"
            walls.append({"what": what, "ring": points, "outline": h < 0, "ref": "", "plated": False})
    bored = _find_holes(pcbnew, board, request)
    for rec, shape, _, _ in bored:
        if rec["kind"] == "plated" and not rec["of"]:  # a via
            at, r = rec["at"], rec["drill"][0] / 2
            turns = [k * math.pi / 24 for k in range(48)]
            points = [
                [round((at[0] + r * math.cos(a)) * 1e6), round((at[1] + r * math.sin(a)) * 1e6)]
                for a in turns
            ]
        elif rec.get("notch"):
            points = _rings(pcbnew.SHAPE_POLY_SET(shape))[0]
        else:
            continue
        wall = {"what": f"the hole {rec['ref']}", "ring": points, "outline": False, "ref": rec["ref"]}
        walls.append({**wall, "plated": True, "through": True})
    metal = {ref for ref, f in footprints.items() if f["shell"]} | set(request.get("bodies", []))
    exposed: list = []
    for ref in sorted(metal & set(footprints)):
        if footprints[ref]["body"]:
            exposed += _bare_under(pcbnew, board, ref, names_by, footprints[ref], names[0], conductors)
    items = [
        {
            **{k: c[k] for k in ("net", "what", "ref", "kind")},
            "layers": {ly: _rings(draw()) for ly, draw in c["draw"].items()},
        }
        for c in (conductors if request.get("polygons") else [])
    ]
    rings = [w["ring"] for w in walls if w["outline"]]
    return {
        "copper": names,
        "edge": _at_edge(pcbnew, conductors, rings, int(request["reach"] * 1e6)),
        "exposed": exposed,
        "items": items,
        "walls": walls,
        "holes": [rec for rec, _, _, _ in bored],
        "footprints": footprints,
        "unfilled": _unfilled(pcbnew, board),
    }


def _bare_under(pcbnew, board, ref: str, names: dict, part: dict, front: str, conductors: list) -> list:
    """The copper bare of solder mask under the body of part `ref` (its name by `names`, names_of), its
    own pads apart: a pad's opening, a via that is not tented, and what is drawn on the mask's layer. The
    openings of the part's own pads are left out: another net's copper in one of those is KiCad's own
    `solder_mask_bridge`."""
    layer, body = part["face"], part["body"]
    mask = pcbnew.F_Mask if layer == front else pcbnew.B_Mask
    xs, ys = [p[0] for p in body], [p[1] for p in body]
    box = (min(xs), min(ys), max(xs), max(ys))
    open_ = pcbnew.SHAPE_POLY_SET()

    def opened(obj, room: int = 0) -> None:
        b = obj.GetBoundingBox()
        if obj.IsOnLayer(mask) and _near_box(
            box, (b.GetLeft(), b.GetTop(), b.GetRight(), b.GetBottom()), room
        ):
            open_.Append(_drawn(pcbnew, obj, mask, room, inside=True))

    for fp in board.GetFootprints():
        for pad in fp.Pads() if names[fp.m_Uuid.AsString()] != ref else ():
            opened(pad, max(0, pad.GetSolderMaskExpansion(mask)))
        for d in [*fp.GraphicalItems(), *(f for f in fp.GetFields() if f.IsVisible())]:
            opened(d)
    for t in board.GetTracks():
        opened(t, max(0, t.GetSolderMaskExpansion()))
    for d in board.GetDrawings():
        opened(d)
    for zone in _pours(board):
        if zone.IsOnLayer(mask):
            open_.Append(pcbnew.SHAPE_POLY_SET(zone.GetFilledPolysList(mask)))
    under = pcbnew.SHAPE_POLY_SET()
    under.NewOutline()
    for x, y in body:
        under.Append(int(x), int(y))
    under.BooleanIntersection(open_)
    out: list = []
    for c in conductors if under.OutlineCount() else ():
        if c["ref"] == ref or layer not in c["draw"] or not _near_box(box, c["box"], 0):
            continue
        bare = pcbnew.SHAPE_POLY_SET(under)
        bare.BooleanIntersection(c["draw"][layer]())
        # A sliver is KiCad's rounding of 2 shapes that touch, not copper: under 0.01 mm squared.
        if bare.OutlineCount() and bare.Area() > 1e8:
            at = bare.Outline(0).BBox().Centre()
            spot = [round(at.x / 1e6, 3), round(at.y / 1e6, 3)]
            out.append({"ref": ref, "layer": layer, "net": c["net"], "what": c["what"], "at": spot})
    return out


def sheets(pcbnew, request: dict) -> dict:
    """The shapes of the isolation sheets (tools/holesheet.py) of the board `request["pcb"]`, in mm.

    `request["marks"]` is what the hole check judged, 1 for each hole `holes` answered for the same request:
    {ref, at, joined (a net's whole name), rooms: {layer: mm}, short: [layer]}. The answer: `copper`, each
    layer's copper as polygons, each a list of rings, the outer one first; `outline` the same way; and for
    each mark `wall`, the hole's own ring, `rooms`, the ring that far from the wall on each layer, and
    `inside`, the polygons of other nets' copper within that ring on each layer of `short`."""
    board = pcbnew.LoadBoard(str(request["pcb"]))
    copper = [pcbnew.LayerName(ly) for ly in board.GetEnabledLayers().CuStack()]
    error = 5000  # nm an arc's chords may stand off it: finer than a pixel of the sheets

    def ring(chain) -> list:
        points = (chain.CPoint(n) for n in range(chain.PointCount()))
        return [[round(p.x / 1e6, 3), round(p.y / 1e6, 3)] for p in points]

    def rings(poly) -> list:
        return [
            [ring(poly.Outline(o)), *(ring(poly.Hole(o, h)) for h in range(poly.HoleCount(o)))]
            for o in range(poly.OutlineCount())
        ]

    lid = {name: board.GetLayerID(name) for name in copper}
    items = [
        (c["net"], c["owner"], {ly: draw() for ly, draw in c["draw"].items()})
        for c in _conductors(pcbnew, board, lid)
    ]

    def grown(shape, mm: float):
        """The hole's shape and `mm` round it, as a polygon set."""
        poly = pcbnew.SHAPE_POLY_SET()
        if isinstance(shape, pcbnew.SHAPE_POLY_SET):
            poly.Append(shape)
            if mm:
                poly.Inflate(int(mm * 1e6), pcbnew.CORNER_STRATEGY_ROUND_ALL_CORNERS, error)
            return poly
        a, b, r = shape.GetSeg().A, shape.GetSeg().B, shape.GetWidth() / 2 + mm * 1e6
        turn = math.atan2(b.y - a.y, b.x - a.x)
        poly.NewOutline()
        for end, start in ((b, turn - math.pi / 2), (a, turn + math.pi / 2)):
            for k in range(33):
                t = start + math.pi * k / 32
                poly.Append(int(end.x + r * math.cos(t)), int(end.y + r * math.sin(t)))
        return poly

    marks = {(m["ref"], tuple(m["at"])): m for m in request["marks"]}
    out = []
    for rec, shape, own, _ in _find_holes(pcbnew, board, request):
        mark = marks.get((rec["ref"], tuple(rec["at"])))
        if mark is None:
            continue
        rooms = {ly: grown(shape, mm) for ly, mm in mark["rooms"].items()}
        inside: dict = {}
        for ly in mark["short"]:
            box = rooms[ly].BBox()
            for net, owner, shapes in items:
                joined = mark["joined"] and net == mark["joined"]
                if ly not in shapes or owner in own or joined or not shapes[ly].BBox().Intersects(box):
                    continue
                part = pcbnew.SHAPE_POLY_SET()
                part.BooleanIntersection(shapes[ly], rooms[ly])
                inside.setdefault(ly, []).extend(rings(part))
        out.append(
            {
                "ref": rec["ref"],
                "at": rec["at"],
                "wall": rings(grown(shape, 0.0))[0][0],
                "rooms": {ly: rings(poly)[0][0] for ly, poly in rooms.items()},
                "inside": inside,
            }
        )
    outline = pcbnew.SHAPE_POLY_SET()
    board.GetBoardPolygonOutlines(outline, False)
    return {
        "copper": {
            ly: [p for _, _, shapes in items if ly in shapes for p in rings(shapes[ly])] for ly in copper
        },
        "outline": rings(outline),
        "marks": out,
    }


def answer(op: str, request: dict, pcbnew=None) -> dict:
    """The answer to `op`, with pcbnew imported here unless given. The child's main calls it; a test
    calls it in the parent's process to hold the 2 to the same bytes."""
    if pcbnew is None:
        import pcbnew  # KiCad's own Python module
    if op == "stitch":
        return {**stitch(pcbnew, request), "contract": CONTRACT}
    if op == "holes":
        return {**holes(pcbnew, request), "contract": CONTRACT}
    if op == "copper":
        return {**copper(pcbnew, request), "contract": CONTRACT}
    if op == "sheets":
        return {**sheets(pcbnew, request), "contract": CONTRACT}
    raise ValueError(f"no op {op!r}")


def refuse(code: int, line: str) -> int:
    print(f"kicadchild: {line}", file=sys.stderr)
    return code


def main(argv: list) -> int:
    if len(argv) != 2 or argv[1] not in OPS:
        return refuse(EXIT_REFUSED, f"usage: kicadchild.py {{{','.join(OPS)}}} < request.json")
    try:
        request = json.loads(sys.stdin.buffer.read().decode("utf-8"))
    except ValueError as exc:
        return refuse(EXIT_REFUSED, f"the request is not JSON: {exc}")
    if not isinstance(request, dict) or request.get("contract") != CONTRACT:
        got = request.get("contract") if isinstance(request, dict) else None
        return refuse(EXIT_REFUSED, f"the request's contract is {got!r}; this child answers {CONTRACT}")
    # stdout carries the answer alone: whatever KiCad's libraries print while they load goes to stderr.
    out = os.fdopen(os.dup(1), "wb")
    os.dup2(2, 1)
    try:
        import pcbnew  # KiCad's own Python module
    except ImportError as exc:
        version = ".".join(map(str, sys.version_info[:3]))
        return refuse(EXIT_NO_PCBNEW, f"pcbnew does not import in {sys.executable} (Python {version}): {exc}")
    said = answer(argv[1], request, pcbnew)
    out.write(json.dumps(said).encode("ascii"))
    out.close()
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
