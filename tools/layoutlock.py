"""layoutlock — a reviewed layout kept when the board is generated again.

The lock file stands beside the design file: `design.py` has `design.lock.json`. It holds, for each part a
person or a review accepted, its place on the board, and for each net whose copper they accepted, that
copper; and beside each, what it was accepted against:

    parts   at (x, y in mm), rot (degrees), side; `footprint`, its library name, and `shape`, the hash of
            its pads and courtyard; `value`, `nets` (the hash of the net on each pad) and `typed` (the place
            the design file typed for it, null for a part left to the placer)
    copper  the net's tracks [layer, width, x1, y1, x2, y2] and vias [x, y, size, drill], `whole` for a net
            locked by name (its copper replaces what the design draws on it), and `pads`: where each pad
            the copper ends on stood

`kicadgen.load_design` reads the file for every command that loads a design:

    Design.add      puts a locked part where it was accepted, so a hand track drawn from `pad_at` follows it
    placer.place    holds it as a fixed part, `rules.free` or not, and keeps other parts' pads off locked
                    copper; both are inputs of the placement cache's key (Session.before_place)
    after build()   the accepted copper joins the design's hand copper, which every router keeps

A lock that cannot be kept is never dropped: `NotHonoured` names each one and why (its part is gone, its
footprint changed, a pad moved under the copper, or it now breaks a rule, by KiCad's name for the rule or the
design's own `placer.Rules`), and the command writes nothing. `workcenter unlock` is the way to give one up.

What is judged here, on the parts' true courtyards and pads, for each pair with a locked item in it:
`courtyards_overlap`, `clearance`, `shorting_items`, `hole_clearance`, `copper_edge_clearance` and
`items_not_allowed` (a keep-out). `workcenter lock` runs KiCad's own DRC on the board as the design will write
it before a lock is written, and the DRC gate judges the routed board as ever.

Standard library only.
"""

from __future__ import annotations

import contextlib
import dataclasses
import hashlib
import json
import math
import re
import sys
import tempfile
from pathlib import Path

FORMAT = 1
EPS = 1e-3  # mm: a gap this much under its rule is the rounding of a place, not a break
TOUCH = 1e-4  # mm: courtyards that meet by less than this touch, which KiCad's DRC allows
SIDES = ("F.Cu", "B.Cu")
# KiCad's DRC types a place can break; each other type is the part's own or the router's.
PLACE_KINDS = (
    "clearance",
    "copper_edge_clearance",
    "courtyards_overlap",
    "hole_clearance",
    "hole_to_hole",
    "items_not_allowed",
    "npth_inside_courtyard",
    "pth_inside_courtyard",
    "shorting_items",
    "solder_mask_bridge",
    "tracks_crossing",
)


def natural(name: str) -> tuple:
    """R2 before R10."""
    return tuple((0, int(t), "") if t.isdigit() else (1, 0, t) for t in re.split(r"(\d+)", name) if t)


def _fmt(v: float) -> str:
    return f"{round(v, 3):g}"


def _digest(what) -> str:
    text = json.dumps(what, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(text.encode()).hexdigest()[:16]


class NotHonoured(ValueError):
    """Locks the design cannot keep: `problems`, each {"locks": [name], "why": word, "line": text}."""

    def __init__(self, problems: list[dict], file: str):
        self.problems = problems
        super().__init__(
            f"{len(problems)} lock problem(s) in {file}: " + "; ".join(p["line"] for p in problems)
        )


# ------------------------------------------------------------ the file


def file_of(design_path: Path) -> Path:
    return design_path.with_name(f"{design_path.stem}.lock.json")


def _refuse(file: Path, why: str) -> ValueError:
    return ValueError(f"{file.name}: {why}; `workcenter lock` writes this file, git holds the last good one")


def _numbers(row, n: int) -> bool:
    return (
        isinstance(row, list)
        and len(row) == n
        and all(isinstance(v, (int, float)) and not isinstance(v, bool) and math.isfinite(v) for v in row)
    )


def read(file: Path) -> dict:
    """The lock file's locks, {"parts": {...}, "copper": {...}}; a file of another shape is refused whole,
    since a lock read wrong is a lock dropped."""
    if not file.exists():
        return {"parts": {}, "copper": {}}

    def once(pairs):
        # A merge that kept both sides leaves a name twice, and json would keep the last one unsaid.
        out: dict = {}
        for key, value in pairs:
            if key in out:
                raise ValueError(f"{key} is written 2 times")
            out[key] = value
        return out

    try:
        data = json.loads(file.read_text(encoding="utf-8"), object_pairs_hook=once)
    except (OSError, ValueError) as exc:
        raise _refuse(file, f"cannot be read ({exc})") from None
    if not isinstance(data, dict) or data.get("format") != FORMAT:
        raise _refuse(file, f"is not a lock file of format {FORMAT}")
    parts, copper = data.get("parts", {}), data.get("copper", {})
    if not isinstance(parts, dict) or not isinstance(copper, dict):
        raise _refuse(file, "parts and copper are each an object by name")
    for ref, p in parts.items():
        good = (
            isinstance(p, dict)
            and _numbers(p.get("at"), 2)
            and _numbers([p.get("rot")], 1)
            and p.get("side") in SIDES
            and all(isinstance(p.get(k), str) for k in ("footprint", "shape", "value", "nets"))
        )
        if not good:
            raise _refuse(file, f"the lock of {ref} is not whole")
    for net, c in copper.items():
        good = (
            isinstance(c, dict)
            and isinstance(c.get("tracks"), list)
            and isinstance(c.get("vias"), list)
            and isinstance(c.get("pads"), dict)
            and isinstance(c.get("whole"), bool)
            and all(isinstance(t, list) and t and _numbers(t[1:], 5) for t in c["tracks"])
            and all(_numbers(v, 4) for v in c["vias"])
            and all(_numbers(at, 2) for at in c["pads"].values())
        )
        if not good:
            raise _refuse(file, f"the copper lock of {net} is not whole")
    return {"parts": parts, "copper": copper}


def dumps(data: dict) -> str:
    """The file's text: 1 line a part, 1 line a track, by name, so a diff shows what was locked anew."""

    def one(value) -> str:
        return json.dumps(value, ensure_ascii=False)

    def block(rows: list[str], indent: str) -> str:
        return ("\n" + ",\n".join(indent + r for r in rows) + "\n" + indent[1:]) if rows else ""

    parts = [f"{one(ref)}: {one(data['parts'][ref])}" for ref in sorted(data["parts"], key=natural)]
    nets = []
    for net in sorted(data["copper"], key=natural):
        c = data["copper"][net]
        pads = {k: c["pads"][k] for k in sorted(c["pads"], key=natural)}
        fields = [f'"whole": {one(c["whole"])}', f'"pads": {one(pads)}']
        if c.get("note"):
            fields.append(f'"note": {one(c["note"])}')
        fields += [f'"{k}": [{block([one(r) for r in sorted(c[k])], "    ")}]' for k in ("tracks", "vias")]
        nets.append(f"{one(net)}: {{{block(fields, '   ')}}}")
    return (
        f'{{\n "format": {FORMAT},\n "parts": {{{block(parts, "  ")}}},\n'
        f' "copper": {{{block(nets, "  ")}}}\n}}\n'
    )


# ------------------------------------------------------------ geometry


def _on_part(part, fx: float, fy: float) -> tuple[float, float]:
    """A footprint's point on the board, as Design.pad_boxes() turns it."""
    if part.pcb_layer == "B.Cu":
        fy = -fy
    th = math.radians(part.pcb_rot)
    x, y = part.pcb_at
    return x + fx * math.cos(th) + fy * math.sin(th), y - fx * math.sin(th) + fy * math.cos(th)


def _circle(cx: float, cy: float, r: float, n: int = 32) -> list[tuple[float, float]]:
    return [
        (cx + r * math.cos(2 * math.pi * k / n), cy + r * math.sin(2 * math.pi * k / n)) for k in range(n)
    ]


def _arc(s, m, e, n: int = 16) -> list[tuple[float, float]]:
    """Points along the arc from `s` through `m` to `e`."""
    d = 2 * (s[0] * (m[1] - e[1]) + m[0] * (e[1] - s[1]) + e[0] * (s[1] - m[1]))
    if abs(d) < 1e-12:
        return [s, e]
    q = [p[0] ** 2 + p[1] ** 2 for p in (s, m, e)]
    cx = (q[0] * (m[1] - e[1]) + q[1] * (e[1] - s[1]) + q[2] * (s[1] - m[1])) / d
    cy = (q[0] * (e[0] - m[0]) + q[1] * (s[0] - e[0]) + q[2] * (m[0] - s[0])) / d
    a, b, c = (math.atan2(p[1] - cy, p[0] - cx) for p in (s, m, e))
    span, mid = (c - a) % (2 * math.pi), (b - a) % (2 * math.pi)
    if mid > span:
        span -= 2 * math.pi
    r = math.hypot(s[0] - cx, s[1] - cy)
    inner = [(cx + r * math.cos(a + span * k / n), cy + r * math.sin(a + span * k / n)) for k in range(1, n)]
    return [s, *inner, e]


def _courtyard(kg, fp) -> dict[str, list]:
    """A footprint's courtyard as it is drawn, {"F": edges, "B": edges}, each edge 2 local points."""
    out: dict[str, list] = {"F": [], "B": []}

    def pt(node, head):
        x, y = kg.atoms(kg.child(node, head))[:2]
        return kg.num(x), kg.num(y)

    for item in fp.node[1:]:
        if not isinstance(item, list) or not item or not str(item[0]).startswith("fp_"):
            continue
        layer = kg.child(item, "layer")
        name = str(kg.atoms(layer)[0]) if layer and kg.atoms(layer) else ""
        if name not in ("F.CrtYd", "B.CrtYd"):
            continue
        closed = True
        if item[0] == "fp_rect":
            (x1, y1), (x2, y2) = pt(item, "start"), pt(item, "end")
            points = [(x1, y1), (x2, y1), (x2, y2), (x1, y2)]
        elif item[0] == "fp_circle":
            c, e = pt(item, "center"), pt(item, "end")
            points = _circle(*c, math.hypot(e[0] - c[0], e[1] - c[1]))
        elif item[0] == "fp_poly":
            points = [
                (kg.num(kg.atoms(q)[0]), kg.num(kg.atoms(q)[1]))
                for q in kg.children(kg.child(item, "pts"), "xy")
            ]
        elif item[0] == "fp_line":
            points, closed = [pt(item, "start"), pt(item, "end")], False
        elif item[0] == "fp_arc" and kg.child(item, "mid"):
            points, closed = _arc(pt(item, "start"), pt(item, "mid"), pt(item, "end")), False
        else:
            continue
        out[name[0]] += zip(points, points[1:] + points[:1] if closed else points[1:], strict=False)
    return out


def _within(p, edges) -> bool:
    """Whether `p` is inside the area the edges close, by more than TOUCH: the edges need no order."""
    inside = False
    for (x1, y1), (x2, y2) in edges:
        if (y1 > p[1]) != (y2 > p[1]) and p[0] < (x2 - x1) * (p[1] - y1) / (y2 - y1) + x1:
            inside = not inside
    return inside and all(_point_edge(p, a, b) > TOUCH for a, b in edges)


def _point_edge(p, a, b) -> float:
    dx, dy = b[0] - a[0], b[1] - a[1]
    q = dx * dx + dy * dy
    t = 0.0 if q == 0 else max(0.0, min(1.0, ((p[0] - a[0]) * dx + (p[1] - a[1]) * dy) / q))
    return math.hypot(p[0] - a[0] - t * dx, p[1] - a[1] - t * dy)


def _cross(a, b, c, d) -> bool:
    """Whether 2 edges cross with each end more than TOUCH from the other's line."""

    def off(p, q, r) -> float:
        length = math.hypot(q[0] - p[0], q[1] - p[1]) or 1.0
        return ((q[0] - p[0]) * (r[1] - p[1]) - (q[1] - p[1]) * (r[0] - p[0])) / length

    ends = (off(a, b, c), off(a, b, d), off(c, d, a), off(c, d, b))
    return ends[0] * ends[1] < 0 and ends[2] * ends[3] < 0 and min(map(abs, ends)) > TOUCH


def _areas_meet(one, two) -> bool:
    """Whether the areas 2 sets of edges close share more than a border."""
    if not one or not two:
        return False

    def marks(edges):
        xs = [x for e in edges for x, _ in e]
        ys = [y for e in edges for _, y in e]
        middle = ((min(xs) + max(xs)) / 2, (min(ys) + max(ys)) / 2)
        mids = [((a[0] + b[0]) / 2, (a[1] + b[1]) / 2) for a, b in edges]
        return [a for a, _ in edges] + mids, middle

    (p1, m1), (p2, m2) = marks(one), marks(two)
    if any(_within(p, two) for p in p1) or any(_within(p, one) for p in p2):
        return True
    if any(_within(m, one) and _within(m, two) for m in (m1, m2)):
        return True
    return any(_cross(a, b, c, d) for a, b in one for c, d in two)


@dataclasses.dataclass
class Item:
    """1 piece of copper on the board: a core of 1 or more points, grown by `r`."""

    owner: str  # a part's reference, or "net NAME" for locked copper, or "" for the design's hand copper
    what: str
    net: str
    layers: frozenset
    core: list[tuple[float, float]]
    r: float
    hole: float = 0.0  # a hole with no copper: its radius
    box: tuple[float, float, float, float] = (0.0, 0.0, 0.0, 0.0)

    def __post_init__(self) -> None:
        xs, ys = [p[0] for p in self.core], [p[1] for p in self.core]
        self.box = (min(xs) - self.r, min(ys) - self.r, max(xs) + self.r, max(ys) + self.r)


def _pads(kg, d, part, open_nets) -> list[Item]:
    """A placed part's pads by their own shape: a circle, an oval, a rectangle with its corners' radius,
    a custom pad's hull."""
    out = []
    every = frozenset(d.copper_names())
    nodes = kg.children(part.footprint.node, "pad")
    for pad, node in zip(part.footprint.pads, nodes, strict=True):
        bare = pad.kind == "np_thru_hole"
        if not bare and not any(name.endswith(".Cu") for name in pad.layers):
            continue
        w, h = pad.w / 2, pad.h / 2
        if pad.outline:
            core, r = [tuple(p) for p in pad.outline], 0.0
        else:
            r = 0.0
            if pad.shape in ("circle", "oval"):
                r = min(w, h)
            elif pad.shape == "roundrect":
                ratio = kg.child(node, "roundrect_rratio")
                r = min(0.5, kg.num(kg.atoms(ratio)[0]) if ratio else 0.0) * 2 * min(w, h)
            a, b = max(0.0, w - r), max(0.0, h - r)
            core = list(dict.fromkeys([(-a, -b), (a, -b), (a, b), (-a, b)]))
        th = math.radians(pad.angle)
        turned = [
            _on_part(
                part,
                pad.x + u * math.cos(th) + v * math.sin(th),
                pad.y - u * math.sin(th) + v * math.cos(th),
            )
            for u, v in core
        ]
        net = part.nets.get(pad.number)
        name = d.pcb_net_name(net) if net else open_nets.get((part.ref, pad.number), "")
        layers = every if pad.kind != "smd" and pad.kind != "connect" else frozenset({part.pcb_layer})
        shown = f"{part.ref} pad {pad.number}" if pad.number else f"{part.ref}'s hole"
        out.append(Item(part.ref, shown, name, layers, turned, r, max(w, h) if bare else 0.0))
    return out


def _gap(kg, a: Item, b: Item) -> float:
    """Copper edge to copper edge, 0 or less where they meet."""

    def edges(core):
        return [(core[0], core[0])] if len(core) == 1 else list(zip(core, core[1:] + core[:1], strict=True))

    if len(a.core) > 2 and kg._inside_polygon(*b.core[0], a.core):
        return 0.0
    if len(b.core) > 2 and kg._inside_polygon(*a.core[0], b.core):
        return 0.0
    return min(kg._segs_dist(p, q, s, t) for p, q in edges(a.core) for s, t in edges(b.core)) - a.r - b.r


# ------------------------------------------------------------ what a lock is accepted against


def shape_hash(kg, fp) -> str:
    """The hash of a footprint's pads and courtyard: KiCad's patch releases change a footprint's keywords
    and drawings, which move no pad."""
    return _digest([[dataclasses.astuple(p) for p in fp.pads], _courtyard(kg, fp)])


def nets_hash(part) -> str:
    return _digest(sorted(part.nets.items()))


def typed_place(part) -> list | None:
    """The place a design file types for a part, None for a part it leaves to the placer."""
    if part.pcb_at is None:
        return None
    return [round(part.pcb_at[0], 6), round(part.pcb_at[1], 6), part.pcb_rot % 360, part.pcb_layer]


def lock_part(kg, part, at, rot: float, side: str, note: str = "") -> dict:
    lock = {
        "at": [round(at[0], 6), round(at[1], 6)],
        "rot": round(rot % 360, 6) % 360,
        "side": side,
        "footprint": part.footprint.lib_id,
        "shape": shape_hash(kg, part.footprint),
        "value": part.value,
        "nets": nets_hash(part),
    }
    if note:
        lock["note"] = note
    return lock


# ------------------------------------------------------------ the locks on a design


class Session:
    """The locks of 1 design file while its build() runs and after it."""

    def __init__(self, data: dict, file: Path):
        self.parts, self.copper, self.file = data["parts"], data["copper"], file
        self.free: set[str] = set()  # the parts the placer placed
        self.rules = None
        self.typed: dict[str, list | None] = {}  # each part's place as the design file types it

    @classmethod
    def of(cls, design_path: Path) -> Session | None:
        """The locks beside a design file; None with no lock file, and the design loads as ever."""
        file = file_of(design_path)
        return cls(read(file), file) if file.exists() else None

    def _changed(self, kg, part) -> str:
        """Why the part is not the one that was accepted, or ""."""
        lock, fp = self.parts[part.ref], part.footprint
        if fp is None:
            return f"its footprint was {lock['footprint']} and the design gives it none"
        if fp.lib_id != lock["footprint"]:
            return f"its footprint was {lock['footprint']} and is {fp.lib_id} now"
        if shape_hash(kg, fp) != lock["shape"]:
            return f"the pads or the courtyard of {fp.lib_id} changed"
        return ""

    def _put(self, part) -> bool:
        """The part at its accepted place, where it is the part that was accepted."""
        import kicadgen as kg

        lock = self.parts.get(part.ref)
        if lock is None or self._changed(kg, part):
            return False
        part.pcb_at = (float(lock["at"][0]), float(lock["at"][1]))
        part.pcb_rot, part.pcb_layer = lock["rot"], lock["side"]
        return True

    def added(self, part) -> None:
        """Design.add's hook: a pad_at() after it reads the accepted place. The place the design types is
        kept beside it: a later change of it is said, since the lock holds against it."""
        self.typed[part.ref] = typed_place(part)
        self._put(part)

    def before_place(self, d, rules):
        """placer.place's hook: the locked parts fixed at their places, and the locked copper kept clear.
        The rules given back are a copy; a design's own Rules object is not changed."""
        held = {p.ref for p in d.parts if self._put(p)}
        self.free = {
            p.ref
            for p in d.parts
            if p.footprint and p.ref not in held and (p.pcb_at is None or p.ref in rules.freed)
        }
        self.rules = rules
        copper = [
            row
            for net, c in sorted(self.copper.items())
            if net in d.net_names()
            for row in self._rows(d.pcb_net_name(net), c)
        ]
        return dataclasses.replace(
            rules, freed=[r for r in rules.freed if r not in held], copper=[*rules.copper, *copper]
        )

    @staticmethod
    def _rows(net: str, c: dict) -> list:
        """Locked copper as placer.Rules.copper takes it: net, 2 ends, half the width, layer ("" for all)."""
        tracks = [(net, (t[2], t[3]), (t[4], t[5]), t[1] / 2, t[0]) for t in c["tracks"]]
        return tracks + [(net, (v[0], v[1]), (v[0], v[1]), v[2] / 2, "") for v in c["vias"]]

    def finish(self, d) -> None:
        """After build(): the locks held on the design it gave, or NotHonoured with every one that is not."""
        import kicadgen as kg

        problems: list[dict] = []
        notes: list[str] = []
        here = {p.ref: p for p in d.parts}
        held: list[str] = []
        for ref in sorted(self.parts, key=natural):
            part = here.get(ref)
            why = "the design has no such part any more" if part is None else self._changed(kg, part)
            if why:
                word = "removed" if part is None else "footprint"
                problems.append({"locks": [ref], "why": word, "line": f"{ref}: {why}"})
                continue
            self._put(part)
            held.append(ref)
            lock = self.parts[ref]
            if part.value != lock["value"]:
                notes.append(f"{ref} was {lock['value']} when its place was accepted and is {part.value} now")
            if nets_hash(part) != lock["nets"]:
                notes.append(f"{ref} joins other nets than when its place was accepted: look at it again")
            if "typed" in lock and lock["typed"] != self.typed.get(ref):
                notes.append(
                    f"the design file gives {ref} another place than when it was locked, and the lock holds; "
                    f"`workcenter unlock` {ref} to take the design's"
                )
        nets = self._add_copper(kg, d, problems)
        self._judge(kg, d, set(held), nets, problems, notes)
        d.locks = {
            "file": self.file.name,
            "parts": held,
            "copper": sorted(nets, key=natural),
            "notes": notes,
            "tracks": [
                (d.pcb_net_name(n), (t[2], t[3]), (t[4], t[5]), t[0])
                for n in nets
                for t in self.copper[n]["tracks"]
            ],
        }
        if problems:
            raise NotHonoured(problems, self.file.name)

    def _add_copper(self, kg, d, problems: list[dict]) -> list[str]:
        """The accepted copper into the design's hand copper; the nets whose copper was added."""
        taken = []
        names = set(d.net_names())
        placed = {p.ref for p in d.parts if p.footprint and p.pcb_at}
        for net in sorted(self.copper, key=natural):
            c, name = self.copper[net], f"net {net}"
            if net not in names:
                line = f"{name}: the design has no such net any more"
                problems.append({"locks": [name], "why": "removed", "line": line})
                continue
            pcb = d.pcb_net_name(net)
            moved = []
            boxes = [b for b in d.pad_boxes() if b.net == pcb]
            for pad, at in c["pads"].items():
                ref, _, number = pad.rpartition(".")
                spots = [
                    ((b.x1 + b.x2) / 2, (b.y1 + b.y2) / 2)
                    for b in boxes
                    if (b.ref, b.number) == (ref, number)
                ]
                if not any(math.hypot(x - at[0], y - at[1]) < EPS for x, y in spots):
                    there = (
                        f"at ({_fmt(spots[0][0])}, {_fmt(spots[0][1])}) now"
                        if spots
                        else ("on another net now" if ref in placed else "not on the board now")
                    )
                    moved.append(f"{pad} was at ({_fmt(at[0])}, {_fmt(at[1])}) and is {there}")
            layers = {t[0] for t in c["tracks"]} - set(d.routing_layers())
            if layers:
                moved.append(f"the board routes no tracks on {', '.join(sorted(layers))}")
            if moved:
                line = f"{name}: its accepted copper does not fit the pads: {'; '.join(moved)}"
                problems.append({"locks": [name], "why": "pads", "line": line})
                continue
            if c["whole"]:
                d.segments = [s for s in d.segments if s[0] != pcb]
                d.vias = [v for v in d.vias if v[0] != pcb]
            for layer, width, x1, y1, x2, y2 in c["tracks"]:
                a, b = (float(x1), float(y1)), (float(x2), float(y2))
                if not d._has_segment(pcb, a, b, layer):
                    d.segments.append((pcb, a, b, float(width), layer))
            for x, y, size, drill in c["vias"]:
                if not d._has_via(pcb, (x, y)):
                    d.vias.append((pcb, (float(x), float(y)), float(size), float(drill)))
            taken.append(net)
        return taken

    # ---- the rules a lock can break

    def _judge(self, kg, d, held: set[str], nets: list[str], problems: list[dict], notes: list[str]) -> None:
        def broke(owners, rule: str, line: str) -> None:
            names = sorted({o for o in owners if o in held or o in locked_nets}, key=natural)
            text = f"{', '.join(names)}: {rule}: {line}"
            if all(p["line"] != text for p in problems):
                problems.append({"locks": names, "why": "rule", "rule": rule, "line": text})

        locked_nets = {f"net {n}" for n in nets}
        if not (held or locked_nets):
            return
        parts = [p for p in d.parts if p.footprint and p.pcb_at and p.ref not in self.free]
        overlaps = self._courtyards(kg, d, parts, held, broke)
        self._copper(kg, d, parts, held, locked_nets, broke)
        self._placement(d, held, overlaps, broke, notes)
        for line in d.route_problems() if nets else ():
            net = re.match(r"net (\S+): ", line)
            owner = next((n for n in nets if net and d.pcb_net_name(n) == net.group(1)), None)
            if owner:
                broke({f"net {owner}"}, "route", line)

    def _courtyards(self, kg, d, parts, held: set[str], broke) -> set[frozenset]:
        """Courtyards that overlap on 1 face, and courtyards in a keep-out for parts; the pairs found."""
        shapes = {}
        for part in parts:
            back = part.pcb_layer == "B.Cu"
            for face, edges in _courtyard(kg, part.footprint).items():
                if edges:
                    side = {"F": "B", "B": "F"}[face] if back else face
                    lines = [(_on_part(part, *a), _on_part(part, *b)) for a, b in edges]
                    xs = [x for e in lines for x, _ in e]
                    ys = [y for e in lines for _, y in e]
                    shapes[(part.ref, side)] = (lines, (min(xs), min(ys), max(xs), max(ys)))
        found = set()
        for (ref, side), (edges, box) in shapes.items():
            if ref not in held:
                continue
            for (other, oside), (theirs, obox) in shapes.items():
                pair = frozenset((ref, other))
                if other == ref or oside != side or pair in found:
                    continue
                if box[0] < obox[2] and obox[0] < box[2] and box[1] < obox[3] and obox[1] < box[3]:
                    if _areas_meet(edges, theirs):
                        found.add(pair)
                        a, b = sorted(pair, key=natural)
                        said = "" if other in held else f"; the design puts {other} at {self._at(d, other)}"
                        both = f"the courtyards of {a} and {b} overlap on {side}.Cu"
                        broke(pair, "courtyards_overlap", both + said)
            for k in d.keepouts:
                poly = k["polygon"]
                ring = list(zip(poly, poly[1:] + poly[:1], strict=True))
                if k.get("parts") and f"{side}.Cu" in k["layers"] and _areas_meet(edges, ring):
                    broke({ref}, "items_not_allowed", f"its courtyard is in the keep-out {k['name']}")
        return found

    @staticmethod
    def _at(d, ref: str) -> str:
        x, y = next(p.pcb_at for p in d.parts if p.ref == ref)
        return f"({_fmt(x)}, {_fmt(y)})"

    def _copper(self, kg, d, parts, held: set[str], locked_nets: set[str], broke) -> None:
        open_nets = d.unconnected_nets()
        items = [i for p in parts for i in _pads(kg, d, p, open_nets)]
        mine = {d.pcb_net_name(n.removeprefix("net ")): n for n in locked_nets}
        accepted = {row for n, c in self.copper.items() for row in self._rows(d.pcb_net_name(n), c)}
        every = frozenset(d.copper_names())
        for net, a, b, w, layer in d.segments:
            owner = mine.get(net, "") if (net, a, b, w / 2, layer) in accepted else ""
            shown = net.removeprefix("/")
            said = f"the {shown} track ({_fmt(a[0])}, {_fmt(a[1])})-({_fmt(b[0])}, {_fmt(b[1])})"
            items.append(Item(owner, said, net, frozenset({layer}), list(dict.fromkeys([a, b])), w / 2))
        for net, at, size, _ in d.vias:
            owner = mine.get(net, "") if (net, at, at, size / 2, "") in accepted else ""
            said = f"the {net.removeprefix('/')} via ({_fmt(at[0])}, {_fmt(at[1])})"
            items.append(Item(owner, said, net, every, [at], size / 2))
        locked = held | locked_nets
        board = d.board_rules()
        holes = d.hole_clearances()
        clear: dict[str, float] = {}

        def clearance(net: str) -> float:
            if net not in clear:
                own = d.class_of(net)["clearance"] if net else d.clearance
                clear[net] = max(own, board["min_clearance"])
            return clear[net]

        reach = max([clearance(i.net) for i in items] + list(holes.values()), default=0.0)
        items.sort(key=lambda i: i.box[0])
        for n, a in enumerate(items):
            for b in items[n + 1 :]:
                if b.box[0] > a.box[2] + reach:
                    break
                if not ({a.owner, b.owner} & locked) or a.owner == b.owner or (a.net and a.net == b.net):
                    continue
                shared = a.layers & b.layers
                if (
                    (a.hole and b.hole)
                    or not shared
                    or b.box[1] > a.box[3] + reach
                    or a.box[1] > b.box[3] + reach
                ):
                    continue
                gap = _gap(kg, a, b)
                if a.hole or b.hole:
                    rule, need = "hole_clearance", max(holes[x] for x in shared)
                else:
                    rule, need = "clearance", max(clearance(a.net), clearance(b.net))
                    if gap <= 0:
                        rule = "shorting_items"
                if gap < need - EPS:
                    names = [f"{i.what} [{i.net.removeprefix('/') or 'no net'}]" for i in (a, b)]
                    first, second = sorted(names, key=natural)
                    said = f"{_fmt(max(gap, 0.0))} mm from {second}, under {_fmt(need)} mm"
                    broke({a.owner, b.owner}, rule, f"{first} is {said}")
        edge = board["min_copper_edge_clearance"]
        for item in (i for i in items if i.owner in locked and not i.hole):
            if not self._inside(kg, d, item, edge - EPS):
                line = f"{item.what} is under {_fmt(edge)} mm from the board's edge"
                broke({item.owner}, "copper_edge_clearance", line)
            if item.owner in held:
                continue
            for k in d.keepouts:
                poly = k["polygon"]
                if k.get("copper", True) and item.layers & set(k["layers"]):
                    if kg._seg_polygon_dist(item.core[0], item.core[-1], poly) < item.r:
                        broke(
                            {item.owner}, "items_not_allowed", f"{item.what} is in the keep-out {k['name']}"
                        )

    @staticmethod
    def _inside(kg, d, item: Item, margin: float) -> bool:
        """Whether copper keeps `margin` from the outline, the cutouts and the holes a design draws."""
        rings = [[(x1, y1), (x2, y1), (x2, y2), (x1, y2)] for x1, y1, x2, y2 in d.cutouts]
        if type(d).outline_polygon is not kg.Design.outline_polygon:
            outer = d.outline_polygon(0.0, 16)
            rings += [list(h) for h in getattr(d, "hole_polygons", list)()]
            for p in item.core:
                near = min(kg._seg_dist(p, a, b) for a, b in zip(outer, outer[1:] + outer[:1], strict=True))
                if not kg._inside_polygon(*p, outer) or near < margin + item.r:
                    return False
        elif not all(d.inside_outline(x, y, margin + item.r) for x, y in item.core):
            return False
        ends = zip(item.core, item.core[1:] + item.core[:1], strict=True)
        return not any(kg._seg_polygon_dist(a, b, ring) < margin + item.r for a, b in ends for ring in rings)

    def _placement(self, d, held: set[str], overlaps: set[frozenset], broke, notes: list[str]) -> None:
        """The design's own placement rules on a locked part. A line that names a locked part and parts the
        placer did not place is the lock's. The room the placer keeps between courtyards when the design
        states none is its own, for the router: a reviewed place outranks it, and the line is a note."""
        if not d.placement or not d.placement.get("problems"):
            return
        left = []
        everyone = {p.ref for p in d.parts}
        for line in d.placement["problems"]:
            said = re.sub(r"\([^)]*\)", " ", line)
            refs = {w.removesuffix("'s") for w in re.findall(r"[^\s,:]+", said)} & everyone
            if not (refs & held) or refs & self.free:
                left.append(line)
                continue
            rule, _, _ = line.partition(":" if ":" in line.split(" ")[0] else " ")
            stated = self.rules is not None and (
                self.rules.spacing is not None or any(r in self.rules.margins for r in refs)
            )
            if rule in ("courtyards", "holes") and not stated and frozenset(refs) not in overlaps:
                notes.append(f"kept as accepted: {line}")
            elif frozenset(refs) not in overlaps:
                broke(refs, f"the design's rule `{rule}`", line)
        d.placement["problems"] = left


@contextlib.contextmanager
def holding(session: Session | None):
    """`session`'s locks in force while a build() runs (kicadgen.LOCKS), the ones before put back after."""
    import kicadgen as kg

    before, kg.LOCKS = kg.LOCKS, session
    try:
        yield
    finally:
        kg.LOCKS = before


# ------------------------------------------------------------ `workcenter design`


def report(exc: NotHonoured, design_path: Path, as_json: bool) -> int:
    """`design`'s answer to locks it cannot keep: each on its line, exit 1, nothing written."""
    n = len(exc.problems)
    if as_json:
        red = [f"{n} lock(s) not honored"]
        print(json.dumps({"design": str(design_path), "lock_problems": exc.problems, "red": red}, indent=2))
        return 1
    for p in exc.problems:
        print(f"  lock: {p['line']}")
    names = sorted({x for p in exc.problems for x in p["locks"]}, key=natural)
    words = [w for n in names for w in (["--net", n[4:]] if n.startswith("net ") else [n])]
    print(
        f"design {design_path.parent.name} red: {n} lock(s) not honored. Nothing is written: change the "
        f"design, or give the lock up with `workcenter unlock {design_path} {' '.join(words)}`."
    )
    return 1


def lines(d) -> list[str]:
    """What `design` prints of the locks it kept."""
    if not d.locks:
        return []
    nets = d.locks["copper"]
    said = f"locked: {len(d.locks['parts'])} part(s)" + (f", copper of {', '.join(nets)}" if nets else "")
    return [f"{said} kept from {d.locks['file']}", *(f"lock note: {n}" for n in d.locks["notes"])]


def read_back(d, pcb: Path) -> list[str]:
    """Each locked part and each accepted track that the written board does not hold where it was locked."""
    import kicadgen as kg

    if not d.locks or not pcb.is_file():
        return []
    want = {p.ref: p for p in d.parts if p.ref in d.locks["parts"]}
    there = kg.board_parts(pcb.read_text(encoding="utf-8"))
    out = []
    for ref, part in want.items():
        at = (round(part.pcb_at[0], 4), round(part.pcb_at[1], 4), round(part.pcb_rot, 4))
        if ref not in there or there[ref][1:3] != (at, part.pcb_layer):
            out.append(f"{ref}: the written board does not hold it at its locked place")
    held = kg.board_copper(pcb)
    for net, a, b, layer in d.locks.get("tracks", ()):
        on = [s for s in held["segments"] if s[0] == net and s[4] == layer]
        steps = [(a[0] + (b[0] - a[0]) * k / 4, a[1] + (b[1] - a[1]) * k / 4) for k in range(5)]
        if not all(any(kg._seg_dist(p, s[1], s[2]) < 0.03 for s in on) for p in steps):
            out.append(f"net {net.removeprefix('/')}: the written board does not hold its locked track")
    return out


# ------------------------------------------------------------ `workcenter lock` and `unlock`


class Refused(Exception):
    """1 line on what stops the command; nothing is written."""


def _find(project: str) -> Path:
    path = Path(project).resolve()
    design = path / "design.py" if path.is_dir() else path
    if not design.is_file() or design.suffix != ".py":
        raise Refused(f"no design file {design}: name a folder that holds design.py, or the design file")
    return design


def _is_locked(kg, node) -> bool:
    lock = kg.child(node, "locked")
    return "locked" in node[1:] or (lock is not None and str((kg.atoms(lock) or ["yes"])[0]) == "yes")


def _board(kg, text: str) -> tuple[dict, list]:
    """The board file as a person left it: each footprint by reference (library name, place, side, pads as
    (number, x, y) in its own frame), and each track, arc and via with its net and whether KiCad's lock is
    on it."""
    root = kg.parse(text)
    names = {str(a[0]): str(a[1]) for a in (kg.atoms(n) for n in kg.children(root, "net")) if len(a) >= 2}

    def values(node, head):
        found = kg.child(node, head)
        return kg.atoms(found) if found is not None else []

    def net_of(node) -> str:
        v = values(node, "net")
        return "" if not v else str(v[0]) if isinstance(v[0], kg.Q) else names.get(str(v[0]), str(v[0]))

    prints: dict[str, dict] = {}
    for fp in kg.children(root, "footprint"):
        ref = next(
            (str(kg.atoms(p)[1]) for p in kg.children(fp, "property") if kg.atoms(p)[:1] == ["Reference"]), ""
        )
        at = [kg.num(v) for v in values(fp, "at")]
        pads = [
            (str(kg.atoms(p)[0]), *(round(kg.num(v), 3) + 0.0 for v in values(p, "at")[:2]))
            for p in kg.children(fp, "pad")
        ]
        prints[ref] = {
            "lib": str(kg.atoms(fp)[0]),
            "at": (at[0], at[1]),
            "rot": at[2] if len(at) > 2 else 0.0,
            "side": str((values(fp, "layer") or [""])[0]),
            "pads": sorted(pads),
        }
    copper = []
    for head in ("segment", "arc", "via"):
        for node in kg.children(root, head):
            words = [str(a) for a in kg.atoms(node) if str(a) != "locked"]
            row = None
            if head == "segment":
                a, b = (tuple(kg.num(v) for v in values(node, k)) for k in ("start", "end"))
                a, b = sorted((a, b))
                row = [str(values(node, "layer")[0]), kg.num(values(node, "width")[0]), *a, *b]
            elif head == "via" and not words:
                row = [*(kg.num(v) for k in ("at", "size", "drill") for v in values(node, k))]
            copper.append((head, net_of(node), _is_locked(kg, node), row))
    return prints, copper


def _take_part(kg, d, prints: dict, ref: str, note: str) -> dict:
    part = next((p for p in d.parts if p.ref == ref), None)
    if part is None or part.footprint is None:
        raise Refused(f"{ref}: the design has no such part on the board")
    if ref not in prints:
        raise Refused(f"{ref}: the board file has no such part; `workcenter design` writes it there")
    seen = prints[ref]
    if seen["lib"] != part.footprint.lib_id:
        raise Refused(
            f"{ref}: the board's footprint is {seen['lib']} and the design's is {part.footprint.lib_id}: "
            "change the design file, and lock the place after"
        )
    flip = -1 if seen["side"] == "B.Cu" else 1
    pads = sorted((p.number, round(p.x, 3) + 0.0, round(flip * p.y, 3) + 0.0) for p in part.footprint.pads)
    if pads != seen["pads"]:
        raise Refused(f"{ref}: its pads on the board are not those of {part.footprint.lib_id} in the library")
    return lock_part(kg, part, seen["at"], seen["rot"], seen["side"], note)


def _take_net(kg, d, prints: dict, copper: list, net: str, whole: bool, old: dict | None, note: str) -> dict:
    """The copper of `net` on the board: all of it, or what the person locked in KiCad."""
    pcb = d.pcb_net_name(net)
    rows = [c for c in copper if c[1] == pcb and (whole or c[2])]
    if not rows:
        raise Refused(f"net {net}: the board holds no copper of it to lock")
    for head, _, _, row in rows:
        if row is None:
            what = "an arc" if head == "arc" else "a blind, buried or micro via"
            raise Refused(f"net {net}: {what}, which a design file cannot draw: draw it as straight tracks")
    lock = {
        "whole": whole,
        "tracks": [r for h, _, _, r in rows if h == "segment"],
        "vias": [r for h, _, _, r in rows if h == "via"],
    }
    if old and not whole:
        if old["whole"]:
            return old
        for key in ("tracks", "vias"):
            lock[key] += [r for r in old[key] if r not in lock[key]]
    ends = [((t[2], t[3]), t[0]) for t in lock["tracks"]] + [((t[4], t[5]), t[0]) for t in lock["tracks"]]
    ends += [((v[0], v[1]), "") for v in lock["vias"]]
    # The pads the copper ends on, as the board holds them: where they stood when it was accepted.
    placed = []
    for part in d.parts:
        if part.footprint and part.ref in prints and pcb in map(d.pcb_net_name, part.nets.values()):
            seen = prints[part.ref]
            placed.append(
                dataclasses.replace(part, pcb_at=seen["at"], pcb_rot=seen["rot"], pcb_layer=seen["side"])
            )
    pads: dict[str, list[float]] = {}
    for part in placed:
        for item in _pads(kg, d, part, {}):
            if item.net != pcb:
                continue
            number = item.what.removeprefix(f"{part.ref} pad ")
            for p, layer in ends:
                dot = Item("", "", pcb, frozenset(), [p], 0.0)
                if (not layer or layer in item.layers) and _gap(kg, item, dot) <= EPS:
                    boxes = [b for b in d.pad_boxes(only=part) if b.number == number]
                    at = min(
                        (((b.x1 + b.x2) / 2, (b.y1 + b.y2) / 2) for b in boxes),
                        key=lambda c, p=p: math.dist(c, p),
                    )
                    pads.setdefault(f"{part.ref}.{number}", [round(at[0], 6), round(at[1], 6)])
    lock["pads"] = pads
    if note:
        lock["note"] = note
    return lock


def _drc(kg, d, fresh: set[str]) -> list[dict]:
    """KiCad's DRC of the board as the design will write it, before the route: each error of PLACE_KINDS
    between a lock being taken and something else."""
    owners: dict[str, str] = {}

    def note(node, owner: str) -> None:
        for item in node:
            if isinstance(item, list) and item:
                if item[0] == "uuid":
                    owners[str(item[1])] = owner
                else:
                    note(item, owner)

    text = d.board()
    root = kg.parse(text)
    ref_of = {str(kg.uid(d.namespace, f"fp/{p.ref}")): p.ref for p in d.parts}
    for fp in kg.children(root, "footprint"):
        note(fp, ref_of.get(str(kg.atoms(kg.child(fp, "uuid"))[0]), ""))
    nets = {d.pcb_net_name(n): f"net {n}" for n in d.net_names()}
    rows = [("segment", s[0]) for s in d.segments] + [("via", v[0]) for v in d.vias]
    nodes = kg.children(root, "segment") + kg.children(root, "via")
    for (_, net), node in zip(rows, nodes, strict=True):
        note(node, nets.get(net, ""))
    with tempfile.TemporaryDirectory() as tmp:
        pcb = Path(tmp) / f"{d.name}.kicad_pcb"
        pcb.write_text(text, encoding="utf-8", newline="\n")
        pcb.with_suffix(".kicad_pro").write_text(d.project(), encoding="utf-8", newline="\n")
        rules = d.rule_file()
        if rules:
            (Path(tmp) / rules[0]).write_text(rules[1], encoding="utf-8", newline="\n")
        found = kg.drc_report(pcb, fill=bool(d.zones))
    problems = []
    for v in found.get("violations", []):
        if v.get("severity") != "error" or v.get("type") not in PLACE_KINDS:
            continue
        items = v.get("items", [])
        who = {owners.get(i.get("uuid", ""), "the board") for i in items}
        mine = sorted(who & fresh, key=natural)
        if mine and len(who) > 1:
            said = " and ".join(i.get("description", "?") for i in items)
            line = f"{', '.join(mine)}: {v['type']}: {v.get('description', '')}: {said}"
            problems.append({"locks": mine, "why": "rule", "rule": v["type"], "line": line})
    return problems


def _load(path: Path, data: dict) -> tuple:
    """The design with `data` as its locks, its placement read from and kept in the project's cache, and the
    session that held them."""
    import kicadgen as kg
    import placer

    session = Session(data, file_of(path))
    before, placer.CACHE = placer.CACHE, path.parent / "build" / "place-cache.json"
    try:
        return kg.load_design(path, locks=session), session
    finally:
        placer.CACHE = before


def _drift(d, prints: dict, locked) -> list[str]:
    """The parts that are not locked and that the next `design` puts elsewhere than the board has them."""
    out = []
    for p in d.parts:
        seen = prints.get(p.ref)
        if p.ref in locked or not (p.footprint and p.pcb_at and seen):
            continue
        turned = abs((p.pcb_rot - seen["rot"] + 180) % 360 - 180) > EPS
        if math.dist(p.pcb_at, seen["at"]) > EPS or turned or p.pcb_layer != seen["side"]:
            out.append(p.ref)
    return sorted(out, key=natural)


def lock(path: Path, refs: list[str], nets: list[str], board: Path | None, note: str) -> dict:
    """The lock file written from the board as it stands; Refused or NotHonoured, with nothing written, for
    a lock `design` could not keep."""
    import hostos
    import kicadgen as kg

    file = file_of(path)
    data = read(file)
    d, session = _load(
        path, {"parts": {}, "copper": {}}
    )  # the parts as the design has them, no lock in force
    pcb = board or path.parent / f"{d.name}.kicad_pcb"
    if not pcb.is_file():
        raise Refused(f"no board {pcb}: `workcenter design` writes it, or name one with --board")
    prints, copper = _board(kg, pcb.read_text(encoding="utf-8"))
    named = {d.pcb_net_name(n): n for n in d.net_names()}
    unknown = [n for n in nets if n not in named.values()]
    if unknown:
        raise Refused(f"no net {', '.join(unknown)} in the design")
    new = {"parts": dict(data["parts"]), "copper": dict(data["copper"])}
    everything = not refs and not nets
    if everything:
        refs = [p.ref for p in d.parts if p.footprint and p.ref in prints]
    fresh = set(refs)
    for ref in refs:
        new["parts"][ref] = {**_take_part(kg, d, prints, ref, note), "typed": session.typed.get(ref)}
    wanted = [(n, True) for n in nets]
    if everything:  # the copper a person locked in KiCad
        by_hand = {c[1] for c in copper if c[2]}
        stray = sorted(by_hand - set(named))
        if stray:
            raise Refused(f"locked copper on {', '.join(stray)}, a net the design does not have")
        wanted = [(named[n], False) for n in sorted(by_hand)]
    for net, whole in wanted:
        new["copper"][net] = _take_net(kg, d, prints, copper, net, whole, data["copper"].get(net), note)
        fresh.add(f"net {net}")
    held, _ = _load(path, new)  # raises NotHonoured: what `design` would say of the new file
    problems = _drc(kg, held, fresh)
    if problems:
        raise NotHonoured(problems, file.name)
    text = dumps(new)
    changed = not file.exists() or file.read_text(encoding="utf-8") != text
    if changed:
        hostos.write_text(file, text)
    notes = list(held.locks["notes"])
    if (pcb.parent / f"~{pcb.name}.lck").exists():
        notes.append(f"KiCad has {pcb.name} open: what is not saved there is not in the lock")
    return {
        "file": str(file),
        "board": str(pcb),
        "locked": sorted(fresh, key=natural),
        "changed": changed,
        "moves": _drift(held, prints, new["parts"]),
        "notes": notes,
    }


def unlock(path: Path, refs: list[str], nets: list[str], everything: bool) -> dict:
    """The named locks taken out of the file; the file goes with its last lock."""
    import hostos

    file = file_of(path)
    data = read(file)
    gone = [r for r in refs if r not in data["parts"]] + [f"net {n}" for n in nets if n not in data["copper"]]
    if gone:
        raise Refused(f"{', '.join(gone)}: not locked in {file.name}")
    if everything:
        refs, nets = list(data["parts"]), list(data["copper"])
    elif not refs and not nets:
        raise Refused("name what to unlock: REF, --net NET, or --all")
    for ref in set(refs):
        del data["parts"][ref]
    for net in set(nets):
        del data["copper"][net]
    left = len(data["parts"]) + len(data["copper"])
    if left:
        hostos.write_text(file, dumps(data))
    else:
        file.unlink(missing_ok=True)
    names = sorted({*refs, *(f"net {n}" for n in nets)}, key=natural)
    return {"file": str(file), "unlocked": names, "left": left}


def run_lock(args) -> int:
    """0 locked, 1 refused with nothing written, 2 KiCad's DRC could not judge the lock."""
    as_json = bool(getattr(args, "json", False))

    def say(result: dict, text: list[str], code: int) -> int:
        print(json.dumps({**result, "exit": code}, indent=2) if as_json else "\n".join(text))
        return code

    try:
        path = _find(args.project)
        if args.list:
            data = read(file_of(path))
            names = [
                f"{ref}  ({_fmt(p['at'][0])}, {_fmt(p['at'][1])}) {_fmt(p['rot'])} deg {p['side']}  "
                f"{p['footprint']}" + (f"  {p['note']}" if p.get("note") else "")
                for ref, p in sorted(data["parts"].items(), key=lambda kv: natural(kv[0]))
            ] + [
                f"net {n}  {len(c['tracks'])} track(s), {len(c['vias'])} via(s)"
                + (f"  {c['note']}" if c.get("note") else "")
                for n, c in sorted(data["copper"].items(), key=lambda kv: natural(kv[0]))
            ]
            return say(data, names or [f"no locks: there is no {file_of(path).name}"], 0)
        board = Path(args.board).resolve() if args.board else None
        got = lock(path, list(dict.fromkeys(args.refs)), list(dict.fromkeys(args.net)), board, args.note)
    except NotHonoured as exc:
        text = [f"  lock: {p['line']}" for p in exc.problems]
        return say({"problems": exc.problems}, [*text, "lock refused: nothing is written"], 1)
    except (Refused, ValueError) as exc:
        return say({"refused": str(exc)}, [f"lock refused: {exc}; nothing is written"], 1)
    except (FileNotFoundError, RuntimeError) as exc:
        why = f"KiCad's DRC did not judge the lock ({exc})"
        return say({"skip": why}, [f"lock skipped: {why}; nothing is written"], 2)
    text = [f"  lock note: {n}" for n in got["notes"]]
    if got["moves"]:
        many = ", ".join(got["moves"][:12]) + (" ..." if len(got["moves"]) > 12 else "")
        text.append(f"  not locked, and the next `design` moves {len(got['moves'])}: {many}")
    kept = "" if got["changed"] else ", as it was"
    return say(got, [*text, f"locked {', '.join(got['locked'])} in {got['file']}{kept}"], 0)


def run_unlock(args) -> int:
    as_json = bool(getattr(args, "json", False))
    try:
        got = unlock(_find(args.project), args.refs, args.net, args.all)
    except (Refused, ValueError) as exc:
        print(json.dumps({"refused": str(exc), "exit": 1}) if as_json else f"unlock refused: {exc}")
        return 1
    if as_json:
        print(json.dumps({**got, "exit": 0}, indent=2))
    else:
        print(f"unlocked {', '.join(got['unlocked']) or 'nothing'}; {got['left']} lock(s) left")
    return 0


def register(sub, cli) -> None:
    """Add `lock` and `unlock` to Via's parser."""
    p = sub.add_parser(
        "lock",
        help="keep the places of parts, and nets' copper, as the board file holds them now, in "
        "<design>.lock.json: every later `design` honors them or stops and says why",
    )
    p.add_argument("project", help="the folder that holds design.py, or the design file")
    p.add_argument(
        "refs",
        nargs="*",
        metavar="REF",
        help="parts to lock; with no REF and no --net, every part, and the tracks and vias locked in KiCad",
    )
    p.add_argument(
        "--net",
        action="append",
        default=[],
        metavar="NET",
        help="lock all the copper of this net as the board draws it, in place of what the design draws",
    )
    p.add_argument("--board", help="the .kicad_pcb to read (default: the design's, beside it)")
    p.add_argument("--note", default="", help="who accepted it or why, kept in the lock")
    p.add_argument("--list", action="store_true", help="print the locks and write nothing")
    p.set_defaults(run=run_lock)
    p = sub.add_parser("unlock", help="take locks out of <design>.lock.json: the design places them again")
    p.add_argument("project", help="the folder that holds design.py, or the design file")
    p.add_argument("refs", nargs="*", metavar="REF", help="parts to unlock")
    p.add_argument("--net", action="append", default=[], metavar="NET", help="a net's copper to unlock")
    p.add_argument("--all", action="store_true", help="every lock")
    p.set_defaults(run=run_unlock)


if str(Path(__file__).resolve().parent) not in sys.path:
    sys.path.insert(0, str(Path(__file__).resolve().parent))
