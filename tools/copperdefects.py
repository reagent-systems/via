#!/usr/bin/env python3
"""copperdefects — copper a fab cannot etch cleanly, and copper that does nothing, on a filled board.

The DRC gate's part (tools/workcenter) for the check "copper-defects". No project declares anything for it:
the copper is read from the board file with KiCad's own geometry (its `pcbnew` module, in a child process
under KiCad's Python, as tools/kicadchild.py does), so no severity, exclusion or custom rule of the project
changes what is found. 1 line per fault, `copper <rule>: ...`:

    acute     2 tracks of a net that meet with less than 90 degrees of bare board between their edges, at
              an end, on the way (a T) or crossing. The notch is judged where the 2 edges meet: a notch
              under a pad, a via or a pour of the net is copper, no notch, and so is one whose sides run
              less than the fab's least gap. A track that enters a pad at a slant through its flat side
              leaves such a notch too, and the documents name the junctions of traces alone: it is `not
              judged`, a warning that fails a --strict run.
    stub      a track with an end that touches nothing
    via       a via that joins copper on fewer than 2 layers
    island    copper no pad is on, through every via: a pour with no net, a piece of a pour cut off
    empty     a pour that fills nothing on any layer
    sliver    copper narrower than the fab's least track: a track, a pour's least width, a neck between 2
              pieces of 1 net, a point that runs further than that width
    mask      solder mask between 2 openings narrower than the fab's least mask web, on any net. Where
              the board's solder_mask_min_width takes such a web out, no web is left to peel; KiCad's own
              solder_mask_bridge then judges the opening.
    kicad     KiCad's own check of the same faults (KICAD_KINDS), a failure whatever severity it has
    silenced  a project file, a rule file or an exclusion that turns one of those checks off

The limits come from rules/copper-defects.json and the fab rule sets in rules/, each with its page. A board
that names no fab is held to the least of the fabs Via knows, as the legend is (tools/legend.py).

The parent's half is standard library only; the child's half is standard library and pcbnew, valid Python
3.9.
"""

from __future__ import annotations

import json
import math
import re
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
RULES = ROOT / "rules"
PACK = RULES / "copper-defects.json"
CITES = {
    "epec-top-10-checks": "design check #4, page 8",
    "ecss-q-st-70-12c-rev1": "7.7a, page 58; 13.5, page 111",
}
CONTRACT = 1
TIMEOUT = 1800  # seconds: a board of 45 MB takes minutes where other runs hold the processor
NOISE = re.compile(r"Debug: Adding duplicate image handler|property\.h\(\d+\): assert")

# KiCad 10's own checks of these faults (the `type` in kicad-cli's JSON report), and what mends each.
KICAD_KINDS = {
    "track_dangling": "end the track on a pad, a via or a track of its net, or take it out",
    "via_dangling": "join the via on a second layer, or take it out",
    "isolated_copper": "join the island with a via, or let the pour drop islands",
    "copper_sliver": "move the copper that makes the point, or give the pour a larger min_thickness",
    "connection_width": "widen the neck to the least track width",
    "solder_mask_bridge": "move the 2 openings apart, or make them 1 net",
    "starved_thermal": "clear room for the spokes, or connect the pad solid",
    "track_angle": "turn the corner in 45 degree steps",
}
MM = 1e6  # KiCad's units in 1 mm
DRAWN_OPENING = "a drawn opening"  # the name of a mask opening that is a drawing and no pad, via or track


# ---------------------------------------------------------------- the limits


def read_pack(path: Path = PACK) -> dict:
    return json.loads(path.read_text(encoding="utf-8"))


def limits(fab: str | None, mask_color: str = "", pack: dict | None = None) -> dict:
    """{"copper": mm, "copper_source", "mask": mm, "mask_source", "label"}: the named fab's least track
    and mask web, or, with no fab, the least of the fabs Via knows for each. A fab whose page gives no mask
    web, or a rule set from elsewhere, is held to that least too, and the source says so."""
    import kicadgen

    pack = pack or read_pack()
    color = mask_color.strip().lower() or "green"
    webs = {}
    for name, row in pack["mask_web"].items():
        # KiCad's unnamed colour is green; a colour the page does not name takes the page's other value.
        web = row["mm"] if color in row["colors"] else row["other_mm"]
        webs[name] = (web, f"{row['where']} (rules/{PACK.name})")
    tracks = {}
    for dru in sorted(RULES.glob("*.kicad_dru")):
        least = kicadgen.fab_minimums(dru.read_text(encoding="utf-8")).get("min_track_width")
        if least:
            tracks[dru.stem] = (least, f"least track of {dru.stem} (rules/{dru.name})")
    low_web = min(webs.items(), key=lambda kv: (kv[1][0], kv[0]))
    low_track = min(tracks.items(), key=lambda kv: (kv[1][0], kv[0]))
    if not fab:
        return {
            "copper": low_track[1][0],
            "copper_source": low_track[1][1],
            "mask": low_web[1][0],
            "mask_source": low_web[1][1],
            "label": f"no fab named: held to the least of the {len(tracks)} fabs Via knows",
        }
    path = kicadgen.fab_rules(fab)
    own = kicadgen.fab_minimums(path.read_text(encoding="utf-8")).get("min_track_width")
    copper = (own, f"least track of {path.stem} ({path.name})") if own else low_track[1]
    mask = webs.get(path.stem, low_web[1])
    return {
        "copper": copper[0],
        "copper_source": copper[1],
        "mask": mask[0],
        "mask_source": mask[1],
        "label": f"fab {path.stem}",
    }


# ------------------------------------------------------ the parent's half (Via's own Python)


class NotRun(Exception):
    """KiCad's Python is not found, or the child did not answer."""


def measure(pcb: Path, limit: dict) -> dict:
    """The child's findings on `pcb`, in mm."""
    import kicadchild

    py = kicadchild.python()
    if py is None:
        raise NotRun(f"{kicadchild.NOT_FOUND}; `workcenter doctor` says where it looks")
    request = {"contract": CONTRACT, "pcb": str(pcb), "copper": limit["copper"], "mask": limit["mask"]}
    try:
        proc = subprocess.run(
            [py, "-s", str(Path(__file__).resolve()), "measure"],
            input=json.dumps(request).encode("ascii"),
            capture_output=True,
            check=False,
            timeout=TIMEOUT,
        )
    except subprocess.TimeoutExpired:
        raise NotRun(f"KiCad's Python {py} did not answer in {TIMEOUT} s") from None
    said = [
        ln
        for ln in proc.stderr.decode("utf-8", "replace").splitlines()
        if ln.strip() and not NOISE.search(ln)
    ]
    try:
        answer = json.loads(proc.stdout.decode("ascii"))
    except ValueError:
        answer = None
    if proc.returncode != 0 or not isinstance(answer, dict) or answer.get("contract") != CONTRACT:
        last = said[-1] if said else "no message"
        raise NotRun(f"KiCad's Python {py} did not measure the copper (exit {proc.returncode}): {last}")
    return answer


def silenced(project) -> list[str]:
    """The project's own words that turn a check of KICAD_KINDS off: a severity `ignore` or an exclusion in
    the .kicad_pro, a `(severity ignore)` or `(severity exclusion)` on such a rule in the .kicad_dru."""
    out = []
    pro = project.dir / f"{project.name}.kicad_pro"
    if pro.is_file():
        try:
            data = json.loads(pro.read_text(encoding="utf-8"))
            settings = (data.get("board") or {}).get("design_settings") or {}
            severities = settings.get("rule_severities") or {}
            excluded = settings.get("drc_exclusions") or []
        except (ValueError, AttributeError) as exc:
            return [f"copper silenced: {pro.name} is not read ({exc}): write it again from the design file"]
        for kind in KICAD_KINDS:
            if severities.get(kind) == "ignore":
                out.append(
                    f"copper silenced: {pro.name} sets KiCad's check {kind} to ignore: take the line out of "
                    "rule_severities"
                )
        for item in excluded:
            # An exclusion is `<type>|<x>|<y>|<uuid>|...`, alone or first in a list with its comment.
            said = str(item[0] if isinstance(item, list) and item else item)
            kind = said.split("|")[0]
            if kind in KICAD_KINDS:
                at = said.split("|")[1:3]
                where = ""
                if len(at) == 2 and all(re.fullmatch(r"-?\d+", v) for v in at):
                    where = f" at ({int(at[0]) / MM:g}, {int(at[1]) / MM:g}) mm"
                out.append(
                    f"copper silenced: {pro.name} excludes 1 {kind}{where}: take it out of drc_exclusions "
                    f"and {KICAD_KINDS[kind]}"
                )
    dru = project.dir / f"{project.name}.kicad_dru"
    if dru.is_file():
        text = re.sub(r"(?m)^\s*#.*$", "", dru.read_text(encoding="utf-8", errors="replace"))
        for rule in re.split(r"(?=\(rule\b)", text):
            off = re.search(r"\(severity\s+(ignore|exclusion)\s*\)", rule)
            kind = re.search(
                r"\(constraint\s+(track_dangling|via_dangling|connection_width|track_angle|bridged_mask"
                r"|solder_mask_sliver|min_resolved_spokes)\b",
                rule,
            )
            if off and kind:
                title = re.match(r'\(rule\s+("[^"]*"|\S+)', rule)
                out.append(
                    f"copper silenced: {dru.name}, rule {title.group(1) if title else '?'}, sets "
                    f"{kind.group(1)} to {off.group(1)}: take the rule out"
                )
    return out


def at_of(p) -> str:
    return f"({p[0]:.3f}, {p[1]:.3f}) mm"


def lines_of(found: dict, limit: dict, pack: dict) -> tuple[list[tuple[str, str]], list[str]]:
    """([(the item's uuid or "", a failure)], not judged) of the child's findings."""
    fails, unjudged = [], []
    acute = pack["acute"]
    floating = pack["floating"]
    for f in found["acute"]:
        if f["pad"]:
            unjudged.append(
                f"copper acute not judged: net {f['net']}, {f['layer']}, at {at_of(f['at'])}: a "
                f"{f['widths'][0]:g} mm track enters pad {f['pad']} through its side with {f['angle']:.1f} "
                f"degrees of bare board between them: {acute['pad_where']}: bring it in square to the side "
                "or through a corner of the pad (the points of `d.track`)"
            )
            continue
        what = f"2 tracks ({' and '.join(f'{w:g}' for w in f['widths'])} mm wide) meet"
        mend = "bring one in square to the other, or turn the corner in 45 degree steps"
        fails.append(
            (
                "",
                f"copper acute: net {f['net']}, {f['layer']}, at {at_of(f['at'])}: {what} with "
                f"{f['angle']:.1f} degrees of bare board between their edges, under {acute['degrees']} "
                f"[{acute['where']}]: {mend} (the points of `d.track`); a router's track is routed again, or "
                "that link is drawn by hand",
            )
        )
    for f in found["stub"]:
        fails.append(
            (
                f["uuid"],
                f"copper stub: net {f['net']}, {f['layer']}, at {at_of(f['at'])}: a track "
                f"{f['length']:.3f} mm long ends on nothing [{pack['stub']['where']}]: "
                f"{KICAD_KINDS['track_dangling']}",
            )
        )
    for f in found["via"]:
        on = f"only {f['on'][0]}" if f["on"] else "no layer"
        fails.append(
            (
                f["uuid"],
                f"copper via: net {f['net']}, via at {at_of(f['at'])} joins copper on {on}, and a via joins "
                f"2 layers or more [{pack['via']['where']}]: {KICAD_KINDS['via_dangling']}",
            )
        )
    for f in found["island"]:
        line = (
            f"net {f['net']}, {', '.join(f['layers'])}, at {at_of(f['at'])}: {f['area']:.3f} mm2 of copper "
            f"({f['what']}) that no pad is on"
        )
        if f["drawn"]:
            unjudged.append(
                f"copper island not judged: {line}: a drawn shape, which may be a mark; give it a net and a "
                "pad, or draw it on the silkscreen"
            )
        else:
            fails.append(
                (
                    "",
                    f"copper island: {line} [{floating['where']}]: join it to its net with a track or a via, "
                    "give the pour a net, or take the copper out",
                )
            )
    for f in found["empty"]:
        fails.append(
            (
                "",
                f"copper empty: pour of net {f['net']} on {', '.join(f['layers'])}, corner {at_of(f['at'])}: "
                f"it fills no copper [{floating['where']}]: fill the board (`workcenter design` does), "
                "move the pour to where its net has room, or take it out",
            )
        )
    for f in found["sliver"]:
        what = {
            "track": f"a track is {f['width']:.3f} mm wide",
            "pour": f"a pour's least width (min_thickness) is {f['width']:.3f} mm",
            "neck": f"2 pieces of copper join through a neck under {limit['copper']:g} mm wide",
            "point": f"a point of copper under {limit['copper']:g} mm wide runs {f['width']:.3f} mm",
        }[f["kind"]]
        fails.append(
            (
                f.get("uuid", ""),
                f"copper sliver: net {f['net']}, {f['layer']}, at {at_of(f['at'])}: {what}, and the least is "
                f"{limit['copper']:g} mm [{limit['copper_source']}; {pack['sliver']['where']}]: widen the "
                "copper, or move apart what leaves it",
            )
        )
    for f in found["mask"]:
        # The fabs' pages give the web between 2 pads. An opening a footprint draws beside its own pad
        # (KiCad's U.FL connector, 0.01 mm from each pad) is its maker's drawing: no document read holds it.
        if DRAWN_OPENING in (f["a"], f["b"]):
            continue
        fails.append(
            (
                "",
                f"copper mask: {f['layer']}, at {at_of(f['at'])}: {f['gap']:.3f} mm of solder mask between "
                f"the openings of {f['a']} and {f['b']}, and the least web is {limit['mask']:g} mm "
                f"[{limit['mask_source']}]: move the pads apart, make the mask opening smaller, or let the "
                f"openings run together (solder_mask_min_width {limit['mask']:g} in the board setup)",
            )
        )
    return fails, unjudged


def kicad_findings(report: dict, held: set[str]) -> list[str]:
    """KiCad's own violations of KICAD_KINDS as failures whatever their severity, less the items this
    module names itself (`held`, by uuid)."""
    out = []
    for v in report.get("violations", []):
        kind = str(v.get("type"))
        items = v.get("items", [])
        if kind not in KICAD_KINDS or any(it.get("uuid") in held for it in items):
            continue
        pos = next((it["pos"] for it in items if "pos" in it), None)
        at = f" at {at_of((pos['x'], pos['y']))}" if pos else ""
        said = "; ".join(str(it.get("description", "")) for it in items)
        out.append(
            f"copper kicad: {kind}{at}: {v.get('description')}: {said} (KiCad's own check, "
            f"{v.get('severity')} in its report): {KICAD_KINDS[kind]}"
        )
    return out


def mask_color(pcb: Path) -> str:
    """The solder mask's colour the board's stackup names, "" where it names none."""
    text = pcb.read_text(encoding="utf-8", errors="replace")
    m = re.search(r'\(layer "F\.Mask"\s*\(type "[^"]*"\)\s*\(color "([^"]*)"\)', text)
    return m.group(1) if m else ""


def gate(project, out, strict: bool, cli, fab: str | None = None) -> dict:
    """The DRC gate's part, with the arguments every check of tools/workcenter's DRC_CHECKS takes and the
    run's fab: red on any finding, and with --strict on what was not judged. KiCad's own findings are
    read from the report the gate left in `out`."""
    fails: list[str] = []
    unjudged: list[str] = []
    label = "not run"
    try:
        kicad = Path(out) / "drc.json" if out else None
        report = json.loads(kicad.read_text(encoding="utf-8")) if kicad and kicad.is_file() else {}
        import legend

        pack = read_pack()
        limit = limits(fab or legend.fab_named(project.dir, project.name), mask_color(project.pcb), pack)
        label = limit["label"]
        fails = silenced(project)
        held: set[str] = set()
        try:
            found = measure(project.pcb, limit)
            own, unjudged = lines_of(found, limit, pack)
            held = {uuid for uuid, _ in own if uuid}
            held |= {uuid for f in found["island"] for uuid in f.get("uuids", [])}
            fails += [line for _, line in own]
        except NotRun as exc:
            unjudged = [f"copper not judged: {exc}"]
        fails += kicad_findings(report, held)
    except (ValueError, OSError, KeyError) as exc:
        fails.append(f"copper: not run: {exc}")
    return {
        "red": bool(fails) or (strict and bool(unjudged)),
        # A clean board's line stays as it was: the DRC gate's details hold the limits either way.
        "summary": f"copper defects ({label}): {len(fails)} fail, {len(unjudged)} not judged"
        if fails or unjudged
        else "",
        "label": label,
        "failures": fails + (unjudged if strict else []),
        "warnings": [] if strict else unjudged,
    }


# ------------------------------------------------------- the child's half (KiCad's Python, 3.9 on)

ERR = 2000  # the most an arc's chord lies inside it, in nm
SLACK = 5000  # what a width may miss by for the chords and the rounding of coordinates, in nm
INSIDE = 20000  # how far inside a side its copper is asked for, in nm: an arc of 0.25 mm falls 0.02 mm away
CELL = 1000000  # the side of a square of the index of items, in nm
ROUNDING = 1000  # KiCad and Via write a coordinate to 1 um at the coarsest, in nm


class Item:
    """1 piece of copper on 1 layer: what it is, its polygon, and the straight edges of a track or pad."""

    __slots__ = ("kind", "obj", "poly", "edges", "width", "uuid", "box")

    def __init__(self, kind, obj, poly, edges=(), width=0):
        self.kind, self.obj, self.poly, self.edges, self.width = kind, obj, poly, list(edges), width
        self.uuid = obj.m_Uuid.AsString()
        self.box = _bounds(poly.BBox())


def _bounds(box):
    return box.GetLeft(), box.GetTop(), box.GetRight(), box.GetBottom()


def _pt(p):
    return [round(p[0] / MM, 6), round(p[1] / MM, 6)]


def _edge(p, q, inside):
    """(p, q, outward normal, length), the normal away from `inside`; None for a point."""
    dx, dy = q[0] - p[0], q[1] - p[1]
    length = math.hypot(dx, dy)
    if length < 1:
        return None
    n = (dy / length, -dx / length)
    if (p[0] - inside[0]) * n[0] + (p[1] - inside[1]) * n[1] < 0:
        n = (-n[0], -n[1])
    return (p, q, n, length)


def track_edges(points, width):
    """The 2 long sides of each straight piece of a track through `points`."""
    out = []
    for a, b in zip(points, points[1:]):  # noqa: B905  (Python 3.9 has no strict=)
        length = math.hypot(b[0] - a[0], b[1] - a[1])
        if length < 1:
            continue
        ox, oy = -(b[1] - a[1]) / length * width / 2, (b[0] - a[0]) / length * width / 2
        for s in (1, -1):
            e = _edge((a[0] + s * ox, a[1] + s * oy), (b[0] + s * ox, b[1] + s * oy), a)
            if e:
                out.append(e)
    return out


def notch(e, f):
    """(where, degrees, (along e, e's normal), (along f, f's normal)) where the sides e and f cross with less
    than 90 degrees outside both, else None. Each `along` points out of the corner into the notch."""
    (p, q, n, le), (r, s, m, lf) = e, f
    dot = n[0] * m[0] + n[1] * m[1]
    if dot >= 0:
        return None
    u = ((q[0] - p[0]) / le, (q[1] - p[1]) / le)
    v = ((s[0] - r[0]) / lf, (s[1] - r[1]) / lf)
    cross = u[0] * v[1] - u[1] * v[0]
    if abs(cross) < 1e-9:
        return None
    wx, wy = r[0] - p[0], r[1] - p[1]
    t = (wx * v[1] - wy * v[0]) / cross
    k = (wx * u[1] - wy * u[0]) / cross
    if not (-1 <= t <= le + 1 and -1 <= k <= lf + 1):
        return None
    # The notch's 2 sides: along e away from f's copper, and along f away from e's.
    if u[0] * m[0] + u[1] * m[1] < 0:
        u, t = (-u[0], -u[1]), le - t
    if v[0] * n[0] + v[1] * n[1] < 0:
        v, k = (-v[0], -v[1]), lf - k
    degrees = 180 - math.degrees(math.acos(max(-1.0, min(1.0, dot))))
    # Ends rounded to the file's step turn a square corner by this much at the most.
    if degrees >= 90 - math.degrees(2 * ROUNDING / le + 2 * ROUNDING / lf):
        return None
    base = (wx * u[1] - wy * u[0]) / (u[0] * v[1] - u[1] * v[0])
    corner = (r[0] + base * v[0], r[1] + base * v[1])
    return corner, degrees, (u, n), (v, m)


def _box(e):
    return min(e[0][0], e[1][0]), min(e[0][1], e[1][1]), max(e[0][0], e[1][0]), max(e[0][1], e[1][1])


def notches(items):
    """Every (item, item, corner, degrees, into) of the sides of different items, 1 a track at least."""
    rows = sorted(
        ((_box(e), e, i) for i, it in enumerate(items) for e in it.edges), key=lambda row: row[0][0]
    )
    active = []
    for box, e, i in rows:
        active = [row for row in active if row[0][2] >= box[0] - 1]
        for other, f, j in active:
            if i == j or other[3] < box[1] - 1 or other[1] > box[3] + 1:
                continue
            if "track" not in (items[i].kind, items[j].kind):
                continue
            hit = notch(e, f)
            if hit:
                yield (items[i], items[j], *hit)
        active.append((box, e, i))


class Groups:
    def __init__(self):
        self.parent = {}

    def find(self, k):
        self.parent.setdefault(k, k)
        while self.parent[k] != k:
            self.parent[k] = self.parent[self.parent[k]]
            k = self.parent[k]
        return k

    def join(self, a, b):
        self.parent[self.find(a)] = self.find(b)


def _points(chain):
    return [(chain.CPoint(i).x, chain.CPoint(i).y) for i in range(chain.PointCount())]


def _chain_gap(a, b):
    """(distance, where) between 2 closed outlines given as point lists."""
    best = (float("inf"), a[0])
    for one, two in ((a, b), (b, a)):
        for p in one:
            for k in range(len(two)):
                (x1, y1), (x2, y2) = two[k - 1], two[k]
                dx, dy = x2 - x1, y2 - y1
                d2 = dx * dx + dy * dy
                u = max(0.0, min(1.0, ((p[0] - x1) * dx + (p[1] - y1) * dy) / d2)) if d2 else 0.0
                q = (x1 + u * dx, y1 + u * dy)
                d = math.hypot(p[0] - q[0], p[1] - q[1])
                if d < best[0]:
                    best = (d, ((p[0] + q[0]) / 2, (p[1] + q[1]) / 2))
    return best


def pad_name(pad):
    return f"{pad.GetParentFootprint().GetReference()}.{pad.GetNumber() or 'hole'}"


def _name(net):
    return net or "<no net>"


class Copper:
    """The board's copper as pcbnew draws it, by net and layer."""

    def __init__(self, pcbnew, pcb):
        self.k = pcbnew
        self.board = pcbnew.LoadBoard(pcb)
        if self.board is None:
            raise ValueError(f"KiCad does not read {pcb}")
        self.layers = list(self.board.GetEnabledLayers().CuStack())
        self.items = {}  # (netcode, layer) -> [Item]
        self.merged = {}  # (netcode, layer) -> SHAPE_POLY_SET
        self.boxes = {}  # (netcode, layer) -> the box of each outline of its merged copper
        self.cells = {}  # (netcode, layer) -> the items of each square of CELL, for `near`
        self.shapes = []  # (shape, layer, poly) drawn copper on no net
        self.empty = []
        self._read()

    def layer(self, ly):
        return self.board.GetLayerName(ly)

    def net(self, code):
        net = self.board.FindNet(code)
        return _name(net.GetNetname() if net and code > 0 else "")

    def poly(self):
        return self.k.SHAPE_POLY_SET()

    def _add(self, code, ly, item):
        self.items.setdefault((max(code, 0), ly), []).append(item)

    def _drawn(self, obj, ly, grow=0):
        p = self.poly()
        obj.TransformShapeToPolygon(p, ly, grow, ERR, self.k.ERROR_INSIDE)
        p.Simplify()
        return p

    def pads(self):
        for fp in self.board.GetFootprints():
            for pad in fp.Pads():
                yield fp, pad

    def _pad_edges(self, pad, ly, p):
        """The flat sides of a pad: the outline's sides that are no chord of a rounded corner."""
        out = []
        if pad.GetShape(ly) in (self.k.PAD_SHAPE_CIRCLE,):
            return out
        middle = pad.ShapePos(ly)
        for i in range(p.OutlineCount()):
            pts = _points(p.Outline(i))
            for a, b in zip(pts, pts[1:] + pts[:1]):  # noqa: B905
                if math.hypot(b[0] - a[0], b[1] - a[1]) >= 0.1 * MM:
                    e = _edge(a, b, (middle.x, middle.y))
                    if e:
                        out.append(e)
        return out

    def _read(self):
        k = self.k
        for _, pad in self.pads():
            hole = pad.GetDrillSize()
            for ly in self.layers:
                if not pad.IsOnLayer(ly) or not pad.FlashLayer(ly):
                    continue
                size = pad.GetSize(ly)
                if pad.GetAttribute() == k.PAD_ATTRIB_NPTH and size.x <= hole.x and size.y <= hole.y:
                    continue  # a hole with no copper
                p = self._drawn(pad, ly)
                self._add(pad.GetNetCode(), ly, Item("pad", pad, p, self._pad_edges(pad, ly, p)))
        for t in self.board.GetTracks():
            code = t.GetNetCode()
            if t.Type() == k.PCB_VIA_T:
                for ly in self.layers:
                    if t.IsOnLayer(ly) and t.FlashLayer(ly):
                        self._add(code, ly, Item("via", t, self._drawn(t, ly)))
                continue
            points = [(t.GetStart().x, t.GetStart().y), (t.GetEnd().x, t.GetEnd().y)]
            if t.Type() == k.PCB_ARC_T:
                points = arc_points(points[0], (t.GetMid().x, t.GetMid().y), points[1])
            item = Item(
                "track", t, self._drawn(t, t.GetLayer()), track_edges(points, t.GetWidth()), t.GetWidth()
            )
            self._add(code, t.GetLayer(), item)
        zones = [z for z in self.board.Zones() if not z.GetIsRuleArea()]
        zones += [z for fp in self.board.GetFootprints() for z in fp.Zones() if not z.GetIsRuleArea()]
        for z in zones:
            on = [ly for ly in self.layers if z.IsOnLayer(ly)]
            filled = 0
            for ly in on:
                if not z.HasFilledPolysForLayer(ly):
                    continue
                p = k.SHAPE_POLY_SET(z.GetFilledPolysList(ly))
                filled += p.OutlineCount()
                if p.OutlineCount():
                    self._add(z.GetNetCode(), ly, Item("pour", z, p))
            if on and not filled:
                self.empty.append((z, on))
        drawn = list(self.board.GetDrawings())
        drawn += [g for fp in self.board.GetFootprints() for g in fp.GraphicalItems()]
        for g in drawn:
            if g.Type() != k.PCB_SHAPE_T:
                continue  # a text of copper is a mark
            for ly in self.layers:
                if g.IsOnLayer(ly):
                    p = self._drawn(g, ly)
                    if g.GetNetCode() > 0:
                        self._add(g.GetNetCode(), ly, Item("shape", g, p))
                    else:
                        self.shapes.append((g, ly, p))
        for key, items in self.items.items():
            total = self.poly()
            for it in items:
                total.Append(it.poly)
            total.Simplify()
            self.merged[key] = total
            self.boxes[key] = [_bounds(total.Outline(i).BBox()) for i in range(total.OutlineCount())]

    # ------------------------------------------------------------ the findings

    def acute(self, least):
        deep = least * MM
        out = []
        for (code, ly), items in sorted(self.items.items()):
            merged = self.merged[(code, ly)]
            seen = set()
            for a, b, at, degrees, one, two in notches(items):
                if not self._open(merged, at, one, two, deep):
                    continue
                key = (round(at[0] / 1e4), round(at[1] / 1e4))
                if key in seen:
                    continue
                seen.add(key)
                pad = next((it.obj for it in (a, b) if it.kind == "pad"), None)
                out.append(
                    {
                        "net": self.net(code),
                        "layer": self.layer(ly),
                        "at": _pt(at),
                        "angle": degrees,
                        "widths": sorted(it.width / MM for it in (a, b) if it.kind == "track"),
                        "pad": pad_name(pad) if pad is not None else "",
                    }
                )
        return out

    def _open(self, merged, at, one, two, deep):
        """Whether a notch at `at` is `deep` along each side: there the net's copper stands just inside
        each side and none in the middle between them. The copper is asked, not the length of the piece
        of track the side belongs to: a track cut into short pieces, or an arc, is the same copper. A
        smaller hole is no notch a fab etches, and one under a pad, a via or a pour is copper."""

        def copper(x, y):
            return merged.Contains(self.k.VECTOR2I(int(x), int(y)))

        u, v = one[0], two[0]
        for along, normal in (one, two):
            x, y = at[0] + along[0] * deep, at[1] + along[1] * deep
            if not copper(x - normal[0] * INSIDE, y - normal[1] * INSIDE):
                return False
        return not copper(at[0] + (u[0] + v[0]) / 2 * deep, at[1] + (u[1] + v[1]) / 2 * deep)

    def stubs(self):
        self.board.BuildConnectivity()
        joined = self.board.GetConnectivity()
        out = []
        for t in self.board.GetTracks():
            if t.Type() == self.k.PCB_VIA_T:
                continue
            at = self.k.VECTOR2I()
            loose = joined.TestTrackEndpointDangling(t, False, at)
            if not loose:
                at = self._folded(t)
            if loose or at is not None:
                out.append(
                    {
                        "net": self.net(t.GetNetCode()),
                        "layer": self.layer(t.GetLayer()),
                        "at": _pt((at.x, at.y)),
                        "length": t.GetLength() / MM,
                        "uuid": t.m_Uuid.AsString(),
                    }
                )
        return out

    def _folded(self, t):
        """The end of the track `t` that only copper lying on `t` itself touches, else None. KiCad takes
        a stub drawn 2 times, one on the other, for joined at both ends."""
        key, half = (max(t.GetNetCode(), 0), t.GetLayer()), t.GetWidth() // 2
        grown = None
        for at in (t.GetStart(), t.GetEnd()):
            for it in self.near(key, at, half):
                if it.uuid == t.m_Uuid.AsString() or not it.poly.Contains(at, -1, half):
                    continue
                if it.kind != "track":
                    break  # a pad, a via or a pour
                grown = grown or self._drawn(t, t.GetLayer(), SLACK)
                past = self.k.SHAPE_POLY_SET(it.poly)
                past.BooleanSubtract(grown)
                if past.OutlineCount():
                    break  # a track that goes on
            else:
                return at
        return None

    def vias(self):
        out = []
        for t in self.board.GetTracks():
            if t.Type() != self.k.PCB_VIA_T:
                continue
            on = []
            for ly in self.layers:
                if not t.IsOnLayer(ly) or not t.FlashLayer(ly):
                    continue
                at, reach = t.GetPosition(), t.GetWidth(ly) // 2
                for it in self.near((max(t.GetNetCode(), 0), ly), at, reach):
                    # The via's round face touches the outline, or its middle is inside it.
                    if it.uuid != t.m_Uuid.AsString() and it.poly.Contains(at, -1, reach):
                        on.append(ly)
                        break
            if len(on) < 2:
                out.append(
                    {
                        "net": self.net(t.GetNetCode()),
                        "at": _pt((t.GetPosition().x, t.GetPosition().y)),
                        "on": [self.layer(ly) for ly in on],
                        "uuid": t.m_Uuid.AsString(),
                    }
                )
        return out

    def near(self, key, at, reach):
        """The items of `key` whose box is within `reach` of the point `at`."""
        cells = self.cells.get(key)
        if cells is None:
            cells = self.cells[key] = {}
            for it in self.items.get(key, ()):
                x1, y1, x2, y2 = it.box
                if (x2 - x1) * (y2 - y1) > 400 * CELL * CELL:
                    cells.setdefault(None, []).append(it)
                    continue
                for i in range(x1 // CELL, x2 // CELL + 1):
                    for j in range(y1 // CELL, y2 // CELL + 1):
                        cells.setdefault((i, j), []).append(it)
        x, y, seen = at.x, at.y, set()
        spots = [
            (i, j)
            for i in range((x - reach) // CELL, (x + reach) // CELL + 1)
            for j in range((y - reach) // CELL, (y + reach) // CELL + 1)
        ]
        for spot in [*spots, None]:
            for it in cells.get(spot, ()):
                x1, y1, x2, y2 = it.box
                if id(it) in seen or x + reach < x1 or x - reach > x2 or y + reach < y1 or y - reach > y2:
                    continue
                seen.add(id(it))
                yield it

    def piece(self, code, ly, p):
        """The index of the merged outline of (code, ly) that the polygon `p` is part of."""
        merged, boxes = self.merged[(code, ly)], self.boxes[(code, ly)]
        if len(boxes) == 1:
            return 0
        for q in (self._within(p), p.Outline(0).CPoint(0), p.Outline(0).CPoint(1)):
            for i, (x1, y1, x2, y2) in enumerate(boxes):
                if q is not None and x1 <= q.x <= x2 and y1 <= q.y <= y2 and merged.Contains(q, i, ERR):
                    return i
        return 0

    def _within(self, p):
        """A point inside the polygon `p`, or None: beside the middle of its first side long enough."""
        pts = _points(p.Outline(0))
        for a, b in zip(pts, pts[1:] + pts[:1]):  # noqa: B905
            length = math.hypot(b[0] - a[0], b[1] - a[1])
            if length < 10000:
                continue
            for s in (1, -1):
                q = self.k.VECTOR2I(
                    int((a[0] + b[0]) / 2 - s * (b[1] - a[1]) / length * 3000),
                    int((a[1] + b[1]) / 2 + s * (b[0] - a[0]) / length * 3000),
                )
                if p.Contains(q):
                    return q
        return None

    def islands(self):
        joined, member = Groups(), {}
        through = {}
        for (code, ly), items in self.items.items():
            for it in items:
                for n in range(it.poly.OutlineCount()):
                    piece = self.poly()
                    piece.AddOutline(it.poly.Outline(n))
                    k = (code, ly, self.piece(code, ly, piece))
                    joined.find(k)
                    member.setdefault(k, []).append(it)
                    if it.kind in ("via", "pad"):
                        through.setdefault(it.uuid, []).append(k)
        for keys in through.values():
            for k in keys[1:]:
                joined.join(keys[0], k)
        groups = {}
        for k in member:
            groups.setdefault(joined.find(k), []).append(k)
        out = []
        for keys in groups.values():
            kinds = {it.kind for k in keys for it in member[k]}
            if "pad" in kinds:
                continue
            area = sum(abs(self.merged[k[:2]].Outline(k[2]).Area()) for k in keys)
            corner = min(_points(self.merged[keys[0][:2]].Outline(keys[0][2])))
            out.append(
                {
                    "net": self.net(keys[0][0]),
                    "layers": sorted({self.layer(k[1]) for k in keys}),
                    "at": _pt(corner),
                    "area": area / MM / MM,
                    "what": " + ".join(sorted(kinds)),
                    "drawn": False,
                    "uuids": sorted({it.uuid for k in keys for it in member[k]}),
                }
            )
        for _, ly, p in self.shapes:
            on = [m for (_, other), m in self.merged.items() if other == ly]
            if not p.OutlineCount() or any(m.OutlineCount() and m.Collide(p, 0) for m in on):
                continue
            out.append(
                {
                    "net": "<no net>",
                    "layers": [self.layer(ly)],
                    "at": _pt(min(_points(p.Outline(0)))),
                    "area": p.Area() / MM / MM,
                    "what": "drawn shape",
                    "drawn": True,
                }
            )
        return sorted(out, key=lambda f: (f["net"], f["at"]))

    def empties(self):
        return [
            {
                "net": self.net(z.GetNetCode()),
                "layers": [self.layer(ly) for ly in on],
                "at": _pt((z.GetPosition().x, z.GetPosition().y)),
            }
            for z, on in self.empty
        ]

    def slivers(self, least):
        k, out = self.k, []
        least_nm = int(least * MM)
        thin = set()
        for (code, ly), items in sorted(self.items.items()):
            for it in items:
                if it.kind == "track" and it.width < least_nm - 1:
                    thin.add((code, ly))
                    out.append(self._thin("track", code, ly, it.obj.GetStart(), it.width, it.obj))
                if it.kind == "pour" and it.obj.GetMinThickness() < least_nm - 1:
                    thin.add((code, ly))
                    at = it.obj.GetPosition()
                    out.append(self._thin("pour", code, ly, at, it.obj.GetMinThickness(), it.obj))
        shrink = least_nm // 2 - SLACK
        for (code, ly), merged in sorted(self.merged.items()):
            if (code, ly) in thin:
                continue
            core = k.SHAPE_POLY_SET(merged)
            core.Deflate(shrink, k.CORNER_STRATEGY_ROUND_ALL_CORNERS, ERR)
            opened = k.SHAPE_POLY_SET(core)
            opened.Inflate(shrink + ERR, k.CORNER_STRATEGY_ROUND_ALL_CORNERS, ERR)
            left = k.SHAPE_POLY_SET(merged)
            left.BooleanSubtract(opened)
            necks = self._necks(core, merged) if core.OutlineCount() > merged.OutlineCount() else {}
            for at in necks.values():
                out.append(self._thin("neck", code, ly, k.VECTOR2I(*at), 0, None))
            for i in range(left.OutlineCount()):
                x1, y1, x2, y2 = _bounds(left.Outline(i).BBox())
                if max(x2 - x1, y2 - y1) < least_nm:
                    continue  # the corner of a pad, which a round tool never fills
                bit = self._one(left, i)
                if self.piece(code, ly, bit) in {piece for piece, _ in necks}:
                    continue  # the neck itself
                far = max(
                    (math.sqrt(opened.SquaredDistance(k.VECTOR2I(*p), False)), p)
                    for p in _points(bit.Outline(0))
                )
                if far[0] >= least_nm:
                    out.append(self._thin("point", code, ly, k.VECTOR2I(*far[1]), far[0], None))
        return out

    def _necks(self, core, merged):
        """{(the merged outline, n): where} of each neck: `core` is `merged` made smaller all round by half
        the least width, so an outline that falls into 2 or more pieces was held together by less."""
        pieces = {}
        for i in range(core.OutlineCount()):
            q = core.Outline(i).CPoint(0)
            for n in range(merged.OutlineCount()):
                if merged.Contains(q, n, 0):
                    pieces.setdefault(n, []).append(i)
                    break
        out = {}
        for n, parts in pieces.items():
            parts.sort(key=lambda i: core.Outline(i).PointCount())
            for m, i in enumerate(parts[:-1]):  # the largest is what the others hang on
                rest = self.poly()
                for j in parts[m + 1 :]:
                    rest.AddOutline(core.Outline(j))
                near = min(
                    (rest.SquaredDistance(self.k.VECTOR2I(*p), False), p) for p in _points(core.Outline(i))
                )
                out[(n, m)] = near[1]
        return out

    def _one(self, polys, i):
        p = self.poly()
        p.AddOutline(polys.Outline(i))
        for h in range(polys.HoleCount(i)):
            p.AddHole(polys.Hole(i, h))
        return p

    def _thin(self, kind, code, ly, at, width, obj):
        return {
            "kind": kind,
            "net": self.net(code),
            "layer": self.layer(ly),
            "at": _pt((at.x, at.y)),
            "width": width / MM,
            "uuid": obj.m_Uuid.AsString() if obj is not None else "",
        }

    def mask(self, least):
        k, out = self.k, []
        for ly in (k.F_Mask, k.B_Mask):
            total, names = self.poly(), []
            for _, pad in self.pads():
                if pad.IsOnLayer(ly):
                    p = self._drawn(pad, ly, pad.GetSolderMaskExpansion(ly))
                    names.append((p, pad_name(pad)))
            for t in self.board.GetTracks():
                if t.IsOnLayer(ly):
                    what = "via" if t.Type() == k.PCB_VIA_T else "track"
                    at = _pt((t.GetPosition().x, t.GetPosition().y))
                    names.append(
                        (
                            self._drawn(t, ly, t.GetSolderMaskExpansion()),
                            f"the {what} at ({at[0]:g}, {at[1]:g})",
                        )
                    )
            shapes = list(self.board.GetDrawings())
            shapes += [g for fp in self.board.GetFootprints() for g in fp.GraphicalItems()]
            for g in shapes:
                if g.Type() == k.PCB_SHAPE_T and g.IsOnLayer(ly):
                    names.append((self._drawn(g, ly), DRAWN_OPENING))
            for p, _ in names:
                total.Append(p)
            total.Simplify()
            closed = self.board.GetDesignSettings().m_SolderMaskMinWidth
            if closed > 0:
                total.Inflate(closed // 2, k.CORNER_STRATEGY_ROUND_ALL_CORNERS, ERR)
                total.Deflate(closed // 2, k.CORNER_STRATEGY_ROUND_ALL_CORNERS, ERR)
            count = total.OutlineCount()
            rows = sorted(
                (
                    (total.Outline(i).BBox().GetLeft(), total.Outline(i).BBox(), _points(total.Outline(i)), i)
                    for i in range(count)
                ),
                key=lambda row: (row[0], row[3]),
            )
            reach = int(least * MM) - SLACK
            for a in range(len(rows)):
                for b in range(a + 1, len(rows)):
                    if rows[b][0] > rows[a][1].GetRight() + reach:
                        break
                    if (
                        rows[b][1].GetTop() > rows[a][1].GetBottom() + reach
                        or rows[a][1].GetTop() > rows[b][1].GetBottom() + reach
                    ):
                        continue
                    gap, at = _chain_gap(rows[a][2], rows[b][2])
                    if gap < reach:
                        out.append(
                            {
                                "layer": self.layer(ly),
                                "at": _pt(at),
                                "gap": gap / MM,
                                "a": self._opening(names, at),
                                "b": self._opening(names, at, 1),
                            }
                        )
        return out

    def _opening(self, names, at, nth=0):
        """The name of the opening nearest to `at`, or of the next one."""
        p = self.k.VECTOR2I(int(at[0]), int(at[1]))
        near = sorted((q.SquaredDistance(p, False), name) for q, name in names if q.OutlineCount())
        return near[min(nth, len(near) - 1)][1]


def arc_points(a, m, b):
    """Points along the arc through a, m and b, 5 degrees apart at the most."""
    d = 2 * (a[0] * (m[1] - b[1]) + m[0] * (b[1] - a[1]) + b[0] * (a[1] - m[1]))
    if abs(d) < 1:
        return [a, b]
    sa, sm, sb = (p[0] ** 2 + p[1] ** 2 for p in (a, m, b))
    cx = (sa * (m[1] - b[1]) + sm * (b[1] - a[1]) + sb * (a[1] - m[1])) / d
    cy = (sa * (b[0] - m[0]) + sm * (a[0] - b[0]) + sb * (m[0] - a[0])) / d
    r = math.hypot(a[0] - cx, a[1] - cy)
    t0, tm, t1 = (math.atan2(p[1] - cy, p[0] - cx) for p in (a, m, b))
    turn = (t1 - t0) % (2 * math.pi)
    if (tm - t0) % (2 * math.pi) > turn:
        turn -= 2 * math.pi
    steps = max(1, math.ceil(abs(turn) / math.radians(5)))
    middle = [
        (cx + r * math.cos(t0 + turn * i / steps), cy + r * math.sin(t0 + turn * i / steps))
        for i in range(1, steps)
    ]
    return [a, *middle, b]


def child(stdin, stdout) -> int:
    request = json.load(stdin)
    if request.get("contract") != CONTRACT:
        print(f"contract {request.get('contract')!r}, not {CONTRACT}", file=sys.stderr)
        return 2
    try:
        import pcbnew
    except ImportError as exc:
        print(f"pcbnew does not import: {exc}", file=sys.stderr)
        return 3
    copper = Copper(pcbnew, request["pcb"])
    answer = {
        "contract": CONTRACT,
        "acute": copper.acute(request["copper"]),
        "stub": copper.stubs(),
        "via": copper.vias(),
        "island": copper.islands(),
        "empty": copper.empties(),
        "sliver": copper.slivers(request["copper"]),
        "mask": copper.mask(request["mask"]),
    }
    json.dump(answer, stdout)
    return 0


if __name__ == "__main__":
    if sys.argv[1:] != ["measure"]:
        raise SystemExit("copperdefects.py measure < request.json")
    raise SystemExit(child(sys.stdin, sys.stdout))
