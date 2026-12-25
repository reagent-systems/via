"""boarddiff: 2 states of 1 board compared by meaning, for `workcenter diff` and tools/ci/diffcomment.py.

`workcenter design --check` says that 2 files differ. This says what changed on the board: each part added,
removed, moved (mm and degrees), turned over, or with another value, footprint, field or pad net; each net's
tracks with their length and widths before and after; vias; zones; nets renamed; and every other item of the
file under its own name, so that a change is never dropped. What is no change: a UUID, a net's number, the
order of items, the end a track is drawn from, a straight track cut in pieces, and TOL or less.

It reads the .kicad_pcb with tools/kicadgen.py's parser: standard library only, no engine. The schematic is
not compared; a project file or rule file that differs is named and not read.

The report (`build/diff/diff.json`, `--json`), "format": 1:

    before, after   what was compared: {"board": "<folder>/<file>"} and, for a commit, "commit" and "as"
    same            true when nothing below holds a row
    counts          the rows of each section
    parts           ref, change (added, removed, changed), then only what changed: value, footprint, side,
                    flags [before, after]; at [[x, y, angle], ...] with moved_mm and turned_deg; was (the old
                    reference); fields {name: [before, after]}; pads {number: [net, net]}; details [words];
                    nearest {pad, to, net, mm [before, after]}
    tracks          net, change (added, removed, width, rerouted, settings), length_mm, widths_mm
                    {width: length} and layers [before, after], drawn_mm, taken_out_mm, and the pieces
                    themselves in drawn and taken_out: [layer, width, x, y, x, y], an arc with its middle
    vias            net, count [before, after], added and removed [[x, y]], changed [{at, size_mm, drill_mm}]
    zones           net, layers, name, change, and for a changed one area_mm2 (its outline), settings [names]
    nets            net, change (added, removed, renamed), pads, was
    other           what, added, removed: items of the file, by kind
    refilled        a pour whose outline and settings stand and whose fill has another area: it follows from
                    the copper round it, so it is a note and no change of a zone
    not_judged      what could not be compared, and why

Every row of parts, tracks, vias, zones and nets has "decisions": the ids of the decision log's entries that
name it. The log is `<project>/build/decisions.json` (or `--decisions FILE`): a list of entries, or an object
with that list under "decisions". Of an entry this reads "id" (text), "refs" (references), "nets" (net names,
with or without KiCad's leading "/") and "stage": an entry of stage "placement" is linked to a part added,
removed, moved or turned, 1 of stage "routing" to tracks and vias, any other to every change of what it
names. No log, or an entry without these, links nothing and fails nothing.
"""

from __future__ import annotations

import argparse
import json
import math
import re
import shutil
import subprocess
import sys
from collections import Counter
from collections.abc import Callable, Iterable
from dataclasses import dataclass, field
from pathlib import Path
from xml.sax.saxutils import escape, quoteattr

sys.path.insert(0, str(Path(__file__).resolve().parent))
import hostos  # noqa: E402
from kicadgen import Node, Q, atoms, child, children, dumps, parse  # noqa: E402

FORMAT = 1
TOL = 0.001  # mm: a place, a length or a size this near is the same one
TURN_TOL = 0.01  # degrees
AREA_TOL = 0.01  # mm2, for a fill
SHOWN = 40  # rows of 1 section in the Markdown; diff.json holds them all
TEXT_MAX = 60  # characters of a board's own text in 1 line
SECTIONS = ("parts", "tracks", "vias", "zones", "nets", "other")

# What stands in a file for the program alone: no change of the board.
IDENTITY = {"uuid", "tstamp"}
FILE_HEADS = {"version", "generator", "generator_version", "net", *IDENTITY}
COPPER = {"footprint", "segment", "arc", "via", "zone"}
FLAGS = ("dnp", "exclude_from_bom", "exclude_from_pos_files")
KINDS = {
    "general": "board thickness and general settings",
    "setup": "board setup",
    "pcbplotparams": "plot settings",
    "layers": "the list of layers",
    "paper": "sheet size",
    "title_block": "title block",
}
PADS, TEXTS, ANGLES, DRAWN = "its pads", "the place or look of its texts", "text angles", "its drawings"
BODY, ABOUT = "its 3D body", "its description"
FROM_FOOTPRINT = {PADS, TEXTS, ANGLES, DRAWN, BODY, ABOUT}  # what another footprint brings with it
NUMBER = re.compile(r"[-+]?(\d+\.?\d*|\.\d+)([eE][-+]?\d+)?")


class Unreadable(Exception):
    """A state that cannot be read as a board; the message is 1 line."""


@dataclass
class Pad:
    number: str
    net: str
    at: tuple[float, float]
    size: tuple[float, float]
    angle: float


@dataclass
class Part:
    ref: str
    uuid: str
    footprint: str
    side: str
    at: tuple[float, float, float]
    value: str
    fields: dict[str, str]
    flags: tuple[str, ...]
    pads: list[Pad]
    details: dict[str, Counter]

    def nets(self, names: dict[str, str]) -> dict[str, str]:
        """Each numbered pad's net, by its new name in `names`; 2 pads of 1 number on 2 nets give both."""
        found: dict[str, set[str]] = {}
        for p in self.pads:
            if p.number:
                found.setdefault(p.number, set()).add(names.get(p.net, p.net))
        return {n: ", ".join(sorted(nets - {""})) for n, nets in found.items()}

    def box(self) -> tuple[float, float, float, float]:
        """The rectangle round its pads, or 1 mm round its place where it has none."""
        spots = [(p.at, max(p.size) / 2) for p in self.pads] or [(self.at[:2], 0.5)]
        return (
            min(x - r for (x, _), r in spots),
            min(y - r for (_, y), r in spots),
            max(x + r for (x, _), r in spots),
            max(y + r for (_, y), r in spots),
        )


@dataclass(frozen=True)
class Track:
    net: str
    layer: str
    width: float
    points: tuple[tuple[float, float], ...]  # 2 ends, or an arc's start, middle and end
    extra: str = ""  # its other settings (locked, a mask opening)

    def length(self) -> float:
        return arc_length(*self.points) if len(self.points) == 3 else math.dist(*self.points)

    def row(self) -> list:
        return [self.layer, self.width, *(short(v) for p in self.points for v in p)]


@dataclass(frozen=True)
class Via:
    net: str
    at: tuple[float, float]
    size: float
    drill: float
    extra: str = ""  # its kind, its layers and its other settings


@dataclass
class Zone:
    net: str
    layers: tuple[str, ...]
    name: str
    uuid: str
    outline: list[list[tuple[float, float]]]
    settings: dict[str, str]
    fills: dict[str, float]


@dataclass
class Board:
    version: str
    parts: list[Part]
    tracks: dict[str, list[Track]]
    vias: list[Via]
    zones: list[Zone]
    others: dict[str, Counter]
    outline: list[Node] = field(default_factory=list)

    def net_pads(self) -> dict[str, list[tuple[Part, Pad]]]:
        found: dict[str, list[tuple[Part, Pad]]] = {}
        for part in self.parts:
            for pad in part.pads:
                if pad.net:
                    found.setdefault(pad.net, []).append((part, pad))
        return found


# --------------------------------------------------------------- reading


def short(v: float) -> float:
    return round(v, 4) + 0.0  # + 0.0: no -0.0


def canon(node: Node | str, drop: Iterable[str] = ()) -> Node | str:
    """A node without its identity and the heads of `drop`, each number to 0.1 um: 2 nodes that say the
    same are equal."""
    if isinstance(node, Q):
        return node
    if isinstance(node, str):
        return f"{short(float(node)):g}" if NUMBER.fullmatch(node) else node
    gone = {*IDENTITY, *drop}
    return [canon(c) for c in node if not (isinstance(c, list) and c and c[0] in gone)]


def said(node: Node | str, drop: Iterable[str] = ()) -> str:
    return dumps(canon(node, drop))


def first(node: Node, head: str, default: str = "") -> str:
    found = child(node, head)
    words = atoms(found) if found is not None else []
    return str(words[0]) if words else default


def numbers(node: Node | None) -> list[float]:
    return [float(a) for a in atoms(node) if not isinstance(a, Q) and NUMBER.fullmatch(a)] if node else []


def spot(node: Node, head: str) -> tuple[float, float]:
    found = numbers(child(node, head))
    if len(found) < 2:
        raise ValueError(f"a {node[0]} with no {head}")
    return (found[0], found[1])


def points(node: Node | None) -> list[tuple[float, float]]:
    pts = child(node, "pts") if node is not None else None
    return [(p[0], p[1]) for p in (numbers(xy) for xy in children(pts or [""], "xy")) if len(p) > 1]


def area(pts: list[tuple[float, float]]) -> float:
    return abs(sum(a[0] * b[1] - b[0] * a[1] for a, b in zip(pts, pts[1:] + pts[:1], strict=True))) / 2


def turned(x: float, y: float, degrees: float) -> tuple[float, float]:
    """A footprint's own point as KiCad turns it: y grows downward, a positive angle turns to the left."""
    a = math.radians(degrees)
    return (x * math.cos(a) + y * math.sin(a), y * math.cos(a) - x * math.sin(a))


def arc_length(a, m, b) -> float:
    """The length of the arc from a through m to b; 3 points on 1 line are 2 straight pieces."""
    ab, am, mb = math.dist(a, b), math.dist(a, m), math.dist(m, b)
    cross = abs((m[0] - a[0]) * (b[1] - a[1]) - (m[1] - a[1]) * (b[0] - a[0]))
    if cross < 1e-9:
        return am + mb
    radius = am * mb * ab / (2 * cross)
    # Each half's chord gives its angle, up to half a turn.
    return sum(2 * radius * math.asin(min(1.0, chord / (2 * radius))) for chord in (am, mb))


def _part(fp: Node, net_of: Callable[[Node], str]) -> Part:
    props = {str(p[1]): p for p in children(fp, "property") if len(atoms(p)) > 1}
    texts = {name: str(p[2]) for name, p in props.items()}
    at = [*numbers(child(fp, "at")), 0.0, 0.0, 0.0][:3]
    attr = atoms(child(fp, "attr") or ["attr"])
    details: dict[str, Counter] = {}
    pads = []

    def note(kind: str, text: str) -> None:
        details.setdefault(kind, Counter())[text] += 1

    for c in fp[1:]:
        if not isinstance(c, list) or not c:
            continue
        head = c[0]
        if head in ("at", "layer", "path", "sheetname", "sheetfile", *IDENTITY):
            continue
        if head == "pad":
            words = atoms(c)
            here = [*numbers(child(c, "at")), 0.0, 0.0, 0.0][:3]
            size = [*numbers(child(c, "size")), 0.0, 0.0][:2]
            dx, dy = turned(here[0], here[1], at[2])
            net = net_of(c)
            # KiCad's name for a pin on nothing carries the reference: it is no net.
            net = "" if net.startswith("unconnected-(") else net
            pads.append(
                Pad(
                    str(words[0]) if words else "", net, (at[0] + dx, at[1] + dy), (size[0], size[1]), here[2]
                )
            )
            # A pad's angle in the file is the board's: the part's own is taken off.
            place = f"{short(here[0]):g} {short(here[1]):g} {short((here[2] - at[2]) % 360):g}"
            note(PADS, place + said(c, ("at", "net")))
        elif head in ("property", "fp_text"):
            here = [*numbers(child(c, "at")), 0.0, 0.0, 0.0][:3]
            rest = [w for w in c if isinstance(w, list)]
            name = str(c[1])
            note(TEXTS, f"{name} {short(here[0]):g} {short(here[1]):g}" + said(["", *rest], ("at",)))
            note(ANGLES, f"{name} {short(here[2] % 360):g}")
            if head == "fp_text":
                note(TEXTS, f"{name} {atoms(c)[1:]}")
        elif head == "attr":
            note("its attributes", said(["", *(w for w in attr if w not in FLAGS)]))
        elif head == "model":
            note(BODY, said(c))
        elif head in ("descr", "tags"):
            note(ABOUT, said(c))
        else:
            note(DRAWN if head.startswith("fp_") else f"its {head}", said(c))
    return Part(
        ref=texts.get("Reference", ""),
        uuid=first(fp, "uuid") or first(fp, "tstamp"),
        footprint=str(atoms(fp)[0]) if atoms(fp) else "",
        side=first(fp, "layer"),
        at=(short(at[0]), short(at[1]), short(at[2] % 360)),
        value=texts.get("Value", ""),
        fields={n: t for n, t in texts.items() if n not in ("Reference", "Value", "Footprint")},
        flags=tuple(f for f in FLAGS if f in attr),
        pads=pads,
        details=details,
    )


def _zone(z: Node, net_of: Callable[[Node], str]) -> Zone:
    fills: dict[str, float] = {}
    for poly in children(z, "filled_polygon"):
        layer = first(poly, "layer")
        fills[layer] = fills.get(layer, 0.0) + area(points(poly))
    settings: dict[str, str] = {}
    skip = {"net", "net_name", "layer", "layers", "name", "polygon", "filled_polygon", "fill_segments"}
    for c in z[1:]:
        if isinstance(c, list) and c and c[0] not in skip | IDENTITY:
            # `(fill yes ...)` says that the zone has been filled, not how: the areas say that.
            c = [w for w in c if w != "yes"] if c[0] == "fill" else c
            settings[c[0]] = settings.get(c[0], "") + said(c)
    layers = child(z, "layers") or child(z, "layer") or ["layers"]
    return Zone(
        net=net_of(z),
        layers=tuple(str(a) for a in atoms(layers)),
        name=first(z, "name"),
        uuid=first(z, "uuid") or first(z, "tstamp"),
        outline=[points(p) for p in children(z, "polygon")],
        settings=settings,
        fills=fills,
    )


def _kind(item: Node) -> str:
    """What a reader calls an item of the board that is no copper, part or zone."""
    head = str(item[0])
    layer = first(item, "layer")
    if layer == "Edge.Cuts":
        return "the outline"
    if head.startswith("gr_"):
        return ("texts" if head.startswith("gr_text") else "drawings") + (f" on {layer}" if layer else "")
    return KINDS.get(head, head)


def read_board(text: str) -> Board:
    """A .kicad_pcb's text as a Board. Raises Unreadable, 1 line, on a text that is none."""
    if re.search(r"^(<{7}|>{7}) ", text, re.M):
        raise Unreadable("the file holds the marks of a merge conflict")
    try:
        root = parse(text)
        if not root or root[0] != "kicad_pcb":
            raise ValueError(f"it is a {root[0] if root else 'list of nothing'}, not a kicad_pcb")
        return _board(root)
    except (ValueError, IndexError, TypeError, RecursionError) as exc:
        why = " ".join(str(exc).split())[:120]
        raise Unreadable(f"not a board KiCad wrote whole: {why or type(exc).__name__}") from None


def _board(root: Node) -> Board:
    names = {str(a[0]): str(a[1]) for a in (atoms(n) for n in children(root, "net")) if len(a) > 1}

    def net_of(node: Node) -> str:
        """The net a node names: by number (kicadgen, KiCad 9) or by name (KiCad 10)."""
        words = atoms(child(node, "net") or ["net"])
        if not words:
            return ""
        last = words[-1]
        return str(last) if isinstance(last, Q) else names.get(str(last), str(last))

    board = Board(first(root, "version"), [], {}, [], [], {})
    ends = ("start", "mid", "end", "width", "layer", "net")
    for item in root[1:]:
        if not isinstance(item, list) or not item:
            raise ValueError(f"{item!r} stands outside every item")
        head = item[0]
        if head == "footprint":
            board.parts.append(_part(item, net_of))
        elif head in ("segment", "arc"):
            places = ("start", "mid", "end") if head == "arc" else ("start", "end")
            width = numbers(child(item, "width"))
            rest = said(["", *(c for c in item[1:] if isinstance(c, list))], ends)
            track = Track(
                net_of(item),
                first(item, "layer"),
                short(width[0]) if width else 0.0,
                tuple(spot(item, p) for p in places),
                "" if rest == "()" else rest,
            )
            board.tracks.setdefault(track.net, []).append(track)
        elif head == "via":
            size, drill = numbers(child(item, "size")), numbers(child(item, "drill"))
            rest = said(["via", *item[1:]], ("at", "size", "drill", "net"))
            board.vias.append(
                Via(
                    net_of(item),
                    spot(item, "at"),
                    short(size[0]) if size else 0.0,
                    short(drill[0]) if drill else 0.0,
                    rest,
                )
            )
        elif head == "zone":
            board.zones.append(_zone(item, net_of))
        elif head not in FILE_HEADS:
            if head == "group":  # its members are named by their UUIDs: their number stays
                count = len(atoms(child(item, "members") or ["members"]))
                item = [c for c in item if not (isinstance(c, list) and c[0] == "members")] + [
                    ["of", str(count)]
                ]
            plot = child(item, "pcbplotparams") if head == "setup" else None
            if plot is not None:
                board.others.setdefault(KINDS["pcbplotparams"], Counter())[said(plot)] += 1
            board.others.setdefault(_kind(item), Counter())[said(item, ("pcbplotparams",))] += 1
            if _kind(item) == "the outline":
                board.outline.append(item)
    return board


# ------------------------------------------------------------- comparing


def match_parts(a: Board, b: Board) -> tuple[list[tuple[Part, Part]], list[Part], list[Part]]:
    """Each part of `a` with the same one of `b`, then those only in `a` and only in `b`. By reference; 2
    parts of 1 reference by UUID, then by place, then in order; what is left by UUID: a part renumbered."""
    pairs: list[tuple[Part, Part]] = []
    left, right = list(a.parts), list(b.parts)

    def take(key: Callable[[Part], object]) -> None:
        there: dict[object, list[Part]] = {}
        for q in right:
            if key(q) is not None:
                there.setdefault(key(q), []).append(q)
        for p in list(left):
            found = there.get(key(p)) if key(p) is not None else None
            if found:
                q = found.pop(0)
                pairs.append((p, q))
                left[:] = [x for x in left if x is not p]
                right[:] = [x for x in right if x is not q]

    many = {r for parts in (a.parts, b.parts) for r, n in Counter(p.ref for p in parts).items() if n > 1}
    take(lambda p: None if p.ref in many else p.ref)
    take(lambda p: (p.ref, p.uuid) if p.uuid else None)
    take(lambda p: (p.ref, p.at, p.value))
    take(lambda p: p.ref if p.ref else None)
    take(lambda p: p.uuid or None)
    return pairs, left, right


def renamed_nets(a: Board, b: Board, pairs: list[tuple[Part, Part]]) -> dict[str, str]:
    """Each net of `a` that `b` holds under another name: a name gone and a name new that share over half
    of the pads of the larger of the 2."""
    ids = {id(p): n for n, pair in enumerate(pairs) for p in pair}

    def pads(board: Board) -> dict[str, set]:
        return {
            net: {(ids.get(id(part), -id(part)), pad.number) for part, pad in found}
            for net, found in board.net_pads().items()
        }

    old, new = pads(a), pads(b)
    gone, come = old.keys() - new.keys(), new.keys() - old.keys()
    tries = []
    for x in gone:
        for y in come:
            shared = len(old[x] & new[y])
            if 2 * shared > max(len(old[x]), len(new[y])):
                tries.append((-shared, x, y))
    found: dict[str, str] = {}
    for _, x, y in sorted(tries):
        if x not in found and y not in found.values():
            found[x] = y
    return found


def _nearest(p: Part, q: Part, before: dict, after: dict) -> dict | None:
    """For a part that moved: how far it is, before and after, from the pin it serves. That is on the net
    it shares with the fewest pads, of the part there with the most: a decoupling capacitor speaks of its
    IC's supply pin, not of ground. `before` and `after` are each net's pads, by the names of now."""
    mine = {pad.net for pad in q.pads if pad.net in before and pad.net}
    choices = [
        (len(after[net]), -len(other.pads), other.ref, net)
        for net in mine
        for other, _ in after[net]
        if other is not q and other.ref and any(o.ref == other.ref for o, _ in before[net])
    ]
    if not choices:
        return None
    _, _, ref, net = min(choices)

    def reach(part: Part, found: list[tuple[Part, Pad]]) -> tuple[float, str, str] | None:
        own = [pad for other, pad in found if other is part]
        pins = [pad for other, pad in found if other is not part and other.ref == ref]
        return min(((math.dist(m.at, o.at), m.number, o.number) for m in own for o in pins), default=None)

    was, now = reach(p, before[net]), reach(q, after[net])
    if was is None or now is None or abs(was[0] - now[0]) < 0.01:
        return None
    return {
        "pad": f"{q.ref}.{now[1]}",
        "to": f"{ref}.{now[2]}",
        "net": net,
        "mm": [round(was[0], 3), round(now[0], 3)],
    }


def part_changes(a: Board, b: Board) -> tuple[dict[str, str], list[tuple[dict, Part | None, Part | None]]]:
    """The nets renamed, and 1 row per part that is not the same, with the part before and after."""
    pairs, gone, new = match_parts(a, b)
    names = renamed_nets(a, b, pairs)
    before = {names.get(net, net): found for net, found in a.net_pads().items()}
    after = b.net_pads()
    rows: list[tuple[dict, Part | None, Part | None]] = []
    for change, parts in (("removed", gone), ("added", new)):
        for p in parts:
            row = {"ref": p.ref, "change": change, "value": p.value, "footprint": p.footprint}
            row.update(side=p.side, at=list(p.at))
            rows.append((row, p, None) if change == "removed" else (row, None, p))
    for p, q in pairs:
        row: dict = {"ref": q.ref, "change": "changed"}
        if p.ref != q.ref:
            row["was"] = p.ref
        if p.value != q.value:
            row["value"] = [p.value, q.value]
        if p.footprint != q.footprint:
            row["footprint"] = [p.footprint, q.footprint]
        flipped = p.side != q.side
        if flipped:
            row["side"] = [p.side, q.side]
        if p.flags != q.flags:
            row["flags"] = [list(p.flags), list(q.flags)]
        distance = math.dist(p.at[:2], q.at[:2])
        turn = (q.at[2] - p.at[2] + 180) % 360 - 180
        turn = 180.0 if turn == -180 else turn
        moved, spun = distance > TOL, abs(turn) > TURN_TOL
        if moved or spun:
            row["at"] = [list(p.at), list(q.at)]
            row["moved_mm"], row["turned_deg"] = short(distance), short(turn)
        if moved and (near := _nearest(p, q, before, after)):
            row["nearest"] = near
        fields = {
            n: [p.fields.get(n, ""), q.fields.get(n, "")]
            for n in sorted(p.fields.keys() | q.fields.keys())
            if p.fields.get(n, "") != q.fields.get(n, "")
        }
        if fields:
            row["fields"] = fields
        was, now = p.nets(names), q.nets({})
        pads = {
            n: [was.get(n, ""), now.get(n, "")]
            for n in sorted(was.keys() | now.keys(), key=natural)
            if (n in was and n in now or p.footprint == q.footprint) and was.get(n, "") != now.get(n, "")
        }
        if pads:
            row["pads"] = pads
        # Another footprint brings its own pads and drawings, and a part turned over is mirrored in the
        # file: neither is a second change.
        other = set() if p.footprint == q.footprint and not flipped else FROM_FOOTPRINT
        details = [
            kind
            for kind in sorted(p.details.keys() | q.details.keys())
            if kind not in other and p.details.get(kind) != q.details.get(kind)
        ]
        if ANGLES in details:  # a turned part's texts turn with it, or stay upright: no change of their own
            details.remove(ANGLES)
            if not spun and TEXTS not in details:
                details.append(TEXTS)
        if details:
            row["details"] = sorted(details)
        if len(row) > 2:
            rows.append((row, p, q))
    rows.sort(key=lambda r: (natural(r[0]["ref"]), r[0]["change"], (r[2] or r[1]).at))
    return names, rows


def natural(text: str) -> list:
    """R2 before R10."""
    return [(0, int(w), "") if w.isdigit() else (1, 0, w) for w in re.findall(r"\d+|\D+", text, re.ASCII)]


def _covered(s: Track, o: Track) -> tuple[float, float] | None:
    """The stretch of the straight track `s` that `o` lies on, in mm from its start."""
    (ax, ay), (bx, by) = s.points
    long, brief = (o, s) if o.length() > s.length() else (s, o)
    # The ends of the shorter against the line of the longer: a short track's line is known badly.
    size = long.length()
    (px, py), (qx, qy) = long.points
    if size == 0:
        return None
    for x, y in brief.points:
        if abs((x - px) * (qy - py) - (y - py) * (qx - px)) / size > TOL:
            return None
    size = s.length()
    along = sorted(((x - ax) * (bx - ax) + (y - ay) * (by - ay)) / size for x, y in o.points)
    return (along[0], along[1]) if along[1] > -TOL and along[0] < size + TOL else None


def minus(tracks: list[Track], others: list[Track], width: bool = True) -> list[Track]:
    """The copper of `tracks` that `others` do not draw, piece by piece; with `width` off, whatever the
    width and the other settings. A piece of TOL or less is none."""
    exact = {(t.layer, t.points): (t.width, t.extra) for t in others}
    left: list[Track] = []
    for s in tracks:
        if exact.get((s.layer, s.points)) == (s.width, s.extra):
            continue
        same = [
            o
            for o in others
            if o.layer == s.layer and (not width or (o.width, o.extra) == (s.width, s.extra))
        ]
        if len(s.points) == 3:
            near = lambda x, y: all(math.dist(p, q) <= TOL for p, q in zip(x, y, strict=True))  # noqa: E731
            if not any(
                len(o.points) == 3 and (near(o.points, s.points) or near(o.points[::-1], s.points))
                for o in same
            ):
                left.append(s)
            continue
        size = s.length()
        if size <= TOL:
            if not any(_on(s.points[0], o) for o in same):
                left.append(s)
            continue
        held = sorted(c for o in same if len(o.points) == 2 and (c := _covered(s, o)))
        at, gaps = 0.0, []
        for lo, hi in held:
            if lo - at > TOL:
                gaps.append((at, lo))
            at = max(at, hi)
        if size - at > TOL:
            gaps.append((at, size))
        (ax, ay), (bx, by) = s.points
        for lo, hi in gaps:
            ends = tuple((ax + (bx - ax) * t / size, ay + (by - ay) * t / size) for t in (max(lo, 0.0), hi))
            left.append(Track(s.net, s.layer, s.width, ends, s.extra))
    return left


def _on(p: tuple[float, float], o: Track) -> bool:
    if len(o.points) == 3 or o.length() == 0:
        return any(math.dist(p, q) <= TOL for q in o.points)
    (ax, ay), (bx, by) = o.points
    size = o.length()
    t = min(max(((p[0] - ax) * (bx - ax) + (p[1] - ay) * (by - ay)) / size**2, 0.0), 1.0)
    return math.dist(p, (ax + (bx - ax) * t, ay + (by - ay) * t)) <= TOL


def _drawn(tracks: list[Track]) -> tuple[float, dict[str, float]]:
    """The length of a net's tracks, whole and by width, a stretch drawn 2 times counted once."""
    widths: dict[float, list[Track]] = {}
    for t in tracks:
        widths.setdefault(t.width, []).append(t)
    by: dict[str, float] = {}
    for w in sorted(widths):
        plain = [Track(t.net, t.layer, w, t.points) for t in widths[w]]
        total, done = 0.0, []
        for t in plain:
            total += sum(piece.length() for piece in minus([t], done))
            done.append(t)
        by[f"{w:g}"] = round(total, 3)
    return round(sum(by.values()), 3), by


def track_changes(a: Board, b: Board, names: dict[str, str]) -> list[dict]:
    before: dict[str, list[Track]] = {}
    for net, tracks in a.tracks.items():
        before.setdefault(names.get(net, net), []).extend(tracks)
    rows = []
    for net in sorted(before.keys() | b.tracks.keys(), key=natural):
        was, now = before.get(net, []), b.tracks.get(net, [])
        out, new = minus(was, now), minus(now, was)
        if not out and not new:
            continue
        if not was or not now:
            change = "added" if now else "removed"
        elif minus(was, now, width=False) or minus(now, was, width=False):
            change = "rerouted"
        else:
            change = "width" if {t.width for t in out} != {t.width for t in new} else "settings"
        lengths = [_drawn(was), _drawn(now)]
        rows.append(
            {
                "net": net,
                "change": change,
                "length_mm": [n for n, _ in lengths],
                "widths_mm": [w for _, w in lengths],
                "layers": [sorted({t.layer for t in side}) for side in (was, now)],
                "taken_out_mm": round(sum(t.length() for t in out), 3),
                "drawn_mm": round(sum(t.length() for t in new), 3),
                "taken_out": sorted(t.row() for t in out),
                "drawn": sorted(t.row() for t in new),
            }
        )
    return rows


def via_changes(a: Board, b: Board, names: dict[str, str]) -> list[dict]:
    was: dict[str, list[Via]] = {}
    now: dict[str, list[Via]] = {}
    for v in a.vias:
        was.setdefault(names.get(v.net, v.net), []).append(v)
    for v in b.vias:
        now.setdefault(v.net, []).append(v)
    rows = []
    for net in sorted(was.keys() | now.keys(), key=natural):
        gone, new = list(was.get(net, [])), list(now.get(net, []))
        for v in list(gone):  # the 1 that is the same first, so that 2 vias at 1 place do not cross
            same = next(
                (w for w in new if (w.at, w.size, w.drill, w.extra) == (v.at, v.size, v.drill, v.extra)), 0
            )
            if same:
                gone.remove(v)
                new.remove(same)
        changed = []
        for v in list(gone):
            w = next((w for w in new if math.dist(v.at, w.at) <= TOL), None)
            if w is None:
                continue
            gone.remove(v)
            new.remove(w)
            if (v.size, v.drill, v.extra) != (w.size, w.drill, w.extra):
                row = {"at": place(w.at), "size_mm": [v.size, w.size], "drill_mm": [v.drill, w.drill]}
                changed.append(row | ({"settings": True} if v.extra != w.extra else {}))
        if gone or new or changed:
            rows.append(
                {
                    "net": net,
                    "count": [len(was.get(net, [])), len(now.get(net, []))],
                    "added": sorted(place(v.at) for v in new),
                    "removed": sorted(place(v.at) for v in gone),
                    "changed": sorted(changed, key=lambda r: r["at"]),
                }
            )
    return rows


def place(p: tuple[float, float]) -> list[float]:
    return [short(p[0]), short(p[1])]


def zone_changes(a: Board, b: Board, names: dict[str, str]) -> tuple[list[dict], list[dict]]:
    """The zones' rows, and the notes on pours that were filled again."""

    def net(z: Zone, old: bool) -> str:
        return names.get(z.net, z.net) if old else z.net

    def shape(z: Zone) -> list:
        return [[place(p) for p in ring] for ring in z.outline]

    left, right = list(a.zones), list(b.zones)
    pairs: list[tuple[Zone, Zone]] = []
    keys: tuple[Callable[[Zone, bool], object], ...] = (
        lambda z, old: (net(z, old), z.layers, z.name, json.dumps(shape(z)), sorted(z.settings.items())),
        lambda z, old: z.uuid or None,
        lambda z, old: (net(z, old), z.layers, z.name),
    )
    for key in keys:
        for z in list(left):
            k = key(z, True)
            y = next((y for y in right if k is not None and key(y, False) == k), None)
            if y is not None:
                pairs.append((z, y))
                left[:] = [x for x in left if x is not z]
                right[:] = [x for x in right if x is not y]
    rows, refilled = [], []

    def head(z: Zone, old: bool, change: str) -> dict:
        kind = "rule area" if "keepout" in z.settings else "pour"
        return {"net": net(z, old), "layers": list(z.layers), "name": z.name, "kind": kind, "change": change}

    def drawn(z: Zone) -> float:
        return round(sum(area(ring) for ring in z.outline), 3)

    for z, change, old in [(z, "removed", True) for z in left] + [(z, "added", False) for z in right]:
        rows.append(head(z, old, change) | {"area_mm2": drawn(z)})
    for z, y in pairs:
        row: dict = {}
        if net(z, True) != y.net:
            row["was_net"] = net(z, True)
        if z.layers != y.layers:
            row["was_layers"] = list(z.layers)
        if z.name != y.name:
            row["was_name"] = z.name
        if shape(z) != shape(y):
            row["area_mm2"] = [drawn(z), drawn(y)]
        differ = {k for k in z.settings.keys() | y.settings.keys() if z.settings.get(k) != y.settings.get(k)}
        if differ:
            row["settings"] = sorted(differ)
        if row:
            rows.append(head(y, False, "changed") | row)
        else:
            for layer in sorted(z.fills.keys() | y.fills.keys()):
                areas = [round(z.fills.get(layer, 0.0), 2), round(y.fills.get(layer, 0.0), 2)]
                if abs(areas[0] - areas[1]) > AREA_TOL:
                    refilled.append({"net": y.net, "layer": layer, "name": y.name, "area_mm2": areas})
    rows.sort(key=lambda r: (natural(r["net"]), r["layers"], r["name"], r["change"], str(r.get("area_mm2"))))
    refilled.sort(key=lambda r: (natural(r["net"]), r["layer"], r["name"], r["area_mm2"]))
    return rows, refilled


def net_changes(a: Board, b: Board, names: dict[str, str]) -> list[dict]:
    old, new = a.net_pads(), b.net_pads()
    rows = [{"net": y, "change": "renamed", "was": x, "pads": len(new[y])} for x, y in names.items()]
    rows += [
        {"net": n, "change": "removed", "pads": len(old[n])}
        for n in old.keys() - new.keys()
        if n not in names
    ]
    rows += [
        {"net": n, "change": "added", "pads": len(new[n])}
        for n in new.keys() - old.keys()
        if n not in names.values()
    ]
    return sorted(rows, key=lambda r: (natural(r["net"]), r["change"]))


def _entries(log: object) -> list[dict]:
    listed = log.get("decisions") if isinstance(log, dict) else log
    good = []
    for e in listed if isinstance(listed, list) else []:
        if isinstance(e, dict) and isinstance(e.get("id"), str) and e["id"]:
            good.append(e)
    return good


def link(report: dict, log: object) -> None:
    """Every row's "decisions": the ids of the entries that name it (the module's docstring)."""
    entries = _entries(log)

    def names(e: dict, key: str) -> set[str]:
        found = e.get(key)
        words = {w for w in found if isinstance(w, str)} if isinstance(found, list) else set()
        return {w.removeprefix("/") for w in words} if key == "nets" else words

    for section in SECTIONS[:-1]:
        for row in report[section]:
            placed = row.get("change") != "changed" or "at" in row
            found = []
            for e in entries:
                stage = str(e.get("stage", "")).lower()
                if section == "parts":
                    if stage == "routing" or (stage == "placement" and not placed):
                        continue
                    named = {row["ref"], row.get("was")} & names(e, "refs")
                else:
                    if stage == "placement" or (stage == "routing" and section not in ("tracks", "vias")):
                        continue
                    nets = {row["net"], row.get("was") or row["net"]}
                    named = {n.removeprefix("/") for n in nets} & names(e, "nets")
                if named and e["id"] not in found:
                    found.append(e["id"])
            row["decisions"] = found


def compare(a: Board, b: Board, decisions: object = None) -> dict:
    """What changed from `a` to `b`: the report of the module's docstring, without the names of the states."""
    not_judged = []
    others = []
    if a.version != b.version:
        # 1 writer's defaults are the other's spelled-out settings: only what both say the same way is held.
        not_judged.append(
            f"the 2 files have 2 formats ({a.version or 'none'} and {b.version or 'none'}): drawings, texts, "
            "board setup, zone settings, via settings and the inside of a footprint are not compared"
        )
        for board in (a, b):
            for p in board.parts:
                p.details = {}
            for z in board.zones:
                z.settings = {k: "" for k in z.settings if k == "keepout"}
            board.vias = [Via(v.net, v.at, v.size, v.drill) for v in board.vias]
            board.tracks = {
                n: [Track(t.net, t.layer, t.width, t.points) for t in ts] for n, ts in board.tracks.items()
            }
    else:
        for what in sorted(a.others.keys() | b.others.keys()):
            was, now = a.others.get(what, Counter()), b.others.get(what, Counter())
            if was != now:
                others.append({"what": what, "added": (now - was).total(), "removed": (was - now).total()})
    names, parts = part_changes(a, b)
    zones, refilled = zone_changes(a, b, names)
    report = {
        "format": FORMAT,
        "parts": [row for row, _, _ in parts],
        "tracks": track_changes(a, b, names),
        "vias": via_changes(a, b, names),
        "zones": zones,
        "nets": net_changes(a, b, names),
        "other": others,
        "refilled": refilled,
        "not_judged": not_judged,
    }
    link(report, decisions)
    report["counts"] = {s: len(report[s]) for s in SECTIONS}
    report["same"] = not any(report["counts"].values()) and not refilled
    return report


# ----------------------------------------------------------------- words


def clean(text: str) -> str:
    """A board's own text on 1 line of a terminal: no control character, TEXT_MAX characters."""
    text = "".join(c if c.isprintable() else " " for c in str(text)).strip()
    return text if len(text) <= TEXT_MAX else text[: TEXT_MAX - 3] + "..."


def code(text: str) -> str:
    """The same in Markdown: a code span, which holds a name, a link and markup as text."""
    return "`" + (clean(text).replace("`", "'") or " ") + "`"


def mm(v: float) -> str:
    return f"{v:.2f}" if v >= 0.01 or v == 0 else f"{v:.4f}"


def plural(n: int, word: str) -> str:
    return f"{n} {word}" if n == 1 else f"{n} {word}s"


Say = Callable[[str], str]


def _part_line(r: dict, q: Say) -> str:
    ref = q(r["ref"] or "(no reference)")
    if r["change"] != "changed":
        x, y, turn = r["at"]
        return f"{ref}: {r['change']}, {q(r['value'])}, {q(r['footprint'])} at ({x:g}, {y:g}), {turn:g} deg"
    bits = []
    if "was" in r:
        bits.append(f"was {q(r['was'] or '(no reference)')}")
    for key in ("value", "footprint", "side"):
        if key in r:
            bits.append(f"{key} {q(r[key][0] or '(none)')} -> {q(r[key][1] or '(none)')}")
    if "flags" in r:
        bits.append("marks " + " -> ".join(q(", ".join(f) or "none") for f in r["flags"]))
    if r.get("moved_mm", 0) > TOL:
        (x0, y0, _), (x1, y1, _) = r["at"]
        bits.append(f"moved {mm(r['moved_mm'])} mm, ({x0:g}, {y0:g}) -> ({x1:g}, {y1:g})")
    if "nearest" in r:
        was, now = r["nearest"]["mm"]
        to, pin = r["nearest"]["to"].rsplit(".", 1)
        way = "closer to" if now < was else "farther from"
        bits.append(f"{mm(abs(now - was))} mm {way} {q(to)} pin {q(pin)} ({q(r['nearest']['net'])})")
    if abs(r.get("turned_deg", 0)) > TURN_TOL:
        bits.append(f"turned {r['turned_deg']:+g} deg")
    for name, (was, now) in r.get("fields", {}).items():
        bits.append(f"field {q(name)} {q(was or '(empty)')} -> {q(now or '(empty)')}")
    for pad, (was, now) in r.get("pads", {}).items():
        bits.append(f"pad {q(pad)} {q(was or '(no net)')} -> {q(now or '(no net)')}")
    if "details" in r:
        bits.append("changed: " + ", ".join(r["details"]))
    return f"{ref}: " + ", ".join(bits)


def _track_line(r: dict, q: Say) -> str:
    net = q(r["net"] or "(no net)")
    was, now = r["length_mm"]
    widths = ["/".join(w) or "none" for w in r["widths_mm"]]
    if r["change"] in ("added", "removed"):
        side = 1 if r["change"] == "added" else 0
        on = ", ".join(r["layers"][side])
        return f"{net}: tracks {r['change']}, {mm(now or was)} mm, width {widths[side]} mm on {on}"
    if r["change"] == "settings":
        return f"{net}: the same tracks with other settings (a lock, a mask opening), {mm(now)} mm"
    if r["change"] == "width":
        length = f"{mm(now)} mm long" if mm(was) == mm(now) else f"{mm(was)} -> {mm(now)} mm long"
        return f"{net}: width {widths[0]} -> {widths[1]} mm, {length}, {mm(r['drawn_mm'])} mm of it redrawn"
    line = f"{net}: rerouted, {mm(was)} -> {mm(now)} mm, "
    line += f"width {widths[0]} -> {widths[1]} mm" if widths[0] != widths[1] else f"width {widths[1]} mm"
    if r["layers"][0] != r["layers"][1]:
        line += f", layers {', '.join(r['layers'][0])} -> {', '.join(r['layers'][1])}"
    return line + f" ({mm(r['taken_out_mm'])} mm taken out, {mm(r['drawn_mm'])} mm drawn)"


def _via_line(r: dict, q: Say) -> str:
    def at(spots: list) -> str:
        more = f" and {len(spots) - 4} more" if len(spots) > 4 else ""
        return " at " + ", ".join(f"({x:g}, {y:g})" for x, y in spots[:4]) + more

    bits = [f"{plural(len(r[k]), 'via')} {k}{at(r[k])}" for k in ("added", "removed") if r[k]]
    for c in r["changed"][:4]:
        said_ = [
            f"{word} {c[key][0]:g} -> {c[key][1]:g} mm"
            for word, key in (("size", "size_mm"), ("drill", "drill_mm"))
            if c[key][0] != c[key][1]
        ]
        bits.append(f"via at ({c['at'][0]:g}, {c['at'][1]:g}): " + ", ".join(said_ or ["other settings"]))
    if len(r["changed"]) > 4:
        bits.append(f"{len(r['changed']) - 4} more changed")
    return f"{q(r['net'] or '(no net)')}: " + ", ".join(bits)


def _zone_line(r: dict, q: Say) -> str:
    name = f" {q(r['name'])}" if r["name"] else ""
    what = f"{q(r['net'] or '(no net)')} {r['kind']}{name} on {', '.join(q(ly) for ly in r['layers'])}"
    if r["change"] != "changed":
        return f"{what}: {r['change']}, {r['area_mm2']:g} mm2"
    bits = []
    if "was_net" in r:
        bits.append(f"was on {q(r['was_net'] or '(no net)')}")
    if "was_layers" in r:
        bits.append("was on " + ", ".join(q(ly) for ly in r["was_layers"]))
    if "was_name" in r:
        bits.append(f"was named {q(r['was_name'] or '(none)')}")
    if "area_mm2" in r:
        bits.append(f"outline redrawn, {r['area_mm2'][0]:g} -> {r['area_mm2'][1]:g} mm2")
    if "settings" in r:
        bits.append("settings changed: " + ", ".join(r["settings"]))
    return f"{what}: " + ", ".join(bits)


def _net_line(r: dict, q: Say) -> str:
    pads = plural(r["pads"], "pad")
    if r["change"] == "renamed":
        return f"{q(r['was'])} is now {q(r['net'])}, {pads}"
    return f"{q(r['net'])}: {r['change']}, {pads}"


def _other_line(r: dict, q: Say) -> str:
    if r["added"] == r["removed"]:
        return f"{q(r['what'])}: changed" + (f", {r['added']} items" if r["added"] > 1 else "")
    return f"{q(r['what'])}: {r['added']} added, {r['removed']} removed"


LINES = {
    "parts": _part_line,
    "tracks": _track_line,
    "vias": _via_line,
    "zones": _zone_line,
    "nets": _net_line,
    "other": _other_line,
}


def lines(report: dict, section: str, q: Say) -> list[str]:
    found = []
    for r in report[section]:
        tail = "".join(f" [{q(d)}]" for d in r.get("decisions", []))
        found.append(LINES[section](r, q) + tail)
    return found


def notes(report: dict, q: Say) -> list[str]:
    said_ = []
    for r in report["refilled"]:
        name = f" {q(r['name'])}" if r["name"] else ""
        said_.append(
            f"{q(r['net'] or '(no net)')} pour{name} on {q(r['layer'])} filled again round the other copper: "
            f"{r['area_mm2'][0]:g} -> {r['area_mm2'][1]:g} mm2"
        )
    return said_ + [q(n) if q is code else n for n in report["not_judged"]]


def state(which: dict | None, default: str) -> str:
    if not which:
        return default
    commit = which.get("commit")
    return f"{which['as']} ({commit[:10]})" if commit else which["board"]


def text(report: dict) -> str:
    was, now = state(report.get("before"), "before"), state(report.get("after"), "after")
    out = [f"diff: {clean(was)} -> {clean(now)}"]
    for section in SECTIONS:
        if report[section]:
            out.append(f"{section} ({len(report[section])})")
            out += [f"  {ln}" for ln in lines(report, section, clean)]
    if not any(report[s] for s in SECTIONS):
        out.append("no change of a part, a track, a via, a zone, a net or another item of the board")
    return "\n".join(out + [f"note: {n}" for n in notes(report, clean)])


def markdown(report: dict) -> str:
    """The report for a pull request. Every text of the board stands in a code span."""
    board = (report.get("after") or {}).get("board", "the board")
    total = sum(len(report[s]) for s in SECTIONS)
    out = [f"### Board diff: {code(board)}, {plural(total, 'change')}", ""]
    out += [f"Against {code(state(report.get('before'), 'before'))}.", ""]
    for section in SECTIONS:
        found = lines(report, section, code)
        if found:
            out += [f"**{section.capitalize()}** ({len(found)})", "", *(f"- {ln}" for ln in found[:SHOWN])]
            if len(found) > SHOWN:
                out.append(f"- and {len(found) - SHOWN} more")
            out.append("")
    if not total:
        out += ["No change of a part, a track, a via, a zone, a net or another item of the board.", ""]
    out += [f"> {n}\n" for n in notes(report, code)[:SHOWN]]
    return "\n".join(out).rstrip() + "\n"


# --------------------------------------------------------------- picture

BEFORE, AFTER = "#d95f02", "#0068b5"  # orange and blue: read apart without red and green
GRAY = "#c4c4c4"


def picture(a: Board, b: Board, report: dict, before: str, after: str) -> str:
    """Both boards in 1 SVG, seen from the top, every copper layer: what stands in both is gray, what is
    gone is orange and dashed, what is new is blue. An item that changed carries its name in data-item."""
    changed = [(p, q) for _, p, q in part_changes(a, b)[1]]
    body: list[str] = []
    xs: list[float] = []
    ys: list[float] = []

    def seen(*pts: tuple[float, float]) -> None:
        for x, y in pts:
            xs.append(x)
            ys.append(y)

    def n(v: float) -> str:
        return f"{short(v):g}"

    def path(pts: list, colour: str, width: float, more: str = "") -> str:
        seen(*pts)
        if len(pts) == 3 and "arc" in more:
            pts, more = _arc_points(*pts), more.replace("arc", "")
        d = "M" + "L".join(f"{n(x)} {n(y)}" for x, y in pts)
        return f'<path d="{d}" stroke="{colour}" stroke-width="{n(max(width, 0.05))}"{more}/>'

    def box(part: Part, colour: str, more: str) -> str:
        x0, y0, x1, y1 = part.box()
        seen((x0, y0), (x1, y1))
        return (
            f'<rect x="{n(x0 - 0.2)}" y="{n(y0 - 0.2)}" width="{n(x1 - x0 + 0.4)}" '
            f'height="{n(y1 - y0 + 0.4)}" stroke="{colour}" stroke-width="0.15"{more}/>'
        )

    def label(x: float, y: float, words: str, colour: str, item: str) -> str:
        # Its halo first, so that it is read over a track of its own colour.
        place_, words = f'<text x="{n(x)}" y="{n(y)}" font-size="1.1"', escape(clean(words))
        return (
            f'{place_} stroke="#ffffff" stroke-width="0.4">{words}</text>'
            f'{place_} fill="{colour}" stroke="none" data-item={quoteattr(clean(item) or "?")}>{words}</text>'
        )

    dash = ' stroke-dasharray="0.5 0.35"'
    for item in b.outline or a.outline:
        for pts in _outline(item):
            body.append(path(pts, "#444444", 0.12))
    for net in sorted(b.tracks):
        for t in b.tracks[net]:
            body.append(path(list(t.points), GRAY, t.width, "arc" if len(t.points) == 3 else ""))
    for part in b.parts:
        for p in part.pads:
            seen(p.at)
            w, h = p.size
            body.append(
                f'<rect x="{n(-w / 2)}" y="{n(-h / 2)}" width="{n(w)}" height="{n(h)}" fill="{GRAY}" '
                f'stroke="none" transform="translate({n(p.at[0])} {n(p.at[1])}) rotate({n(-p.angle)})"/>'
            )
    for v in b.vias:
        seen(v.at)
        body.append(
            f'<circle cx="{n(v.at[0])}" cy="{n(v.at[1])}" r="{n(v.size / 2)}" fill="{GRAY}" stroke="none"/>'
        )
    for r in report["zones"]:
        zones = [(z, BEFORE, dash) for z in a.zones] + [(z, AFTER, "") for z in b.zones]
        for z, colour, more in zones:
            hit = (z.net, list(z.layers), z.name) == (r["net"], r["layers"], r["name"]) or (
                colour == BEFORE and r["change"] == "changed" and z.net == r.get("was_net", r["net"])
            )
            if hit and (r["change"], colour) not in (("added", BEFORE), ("removed", AFTER)):
                for ring in z.outline:
                    mark = f"{more} data-item={quoteattr(clean(r['net']) or '(no net)')}"
                    body.append(path([*ring, *ring[:1]], colour, 0.15, mark))
    for r in report["tracks"]:
        mark = f" data-item={quoteattr(clean(r['net']) or '(no net)')}"
        for pieces, colour, more in ((r["taken_out"], BEFORE, dash), (r["drawn"], AFTER, "")):
            for _, width, *flat in pieces:
                pts = list(zip(flat[::2], flat[1::2], strict=True))
                body.append(path(pts, colour, width, ("arc" if len(pts) == 3 else "") + more + mark))
    for r in report["vias"]:
        mark = f"data-item={quoteattr(clean(r['net']) or '(no net)')}"
        spots = [(v, BEFORE) for v in r["removed"]] + [(v, AFTER) for v in r["added"]]
        for (x, y), colour in spots + [(c["at"], AFTER) for c in r["changed"]]:
            seen((x, y))
            body.append(
                f'<circle cx="{n(x)}" cy="{n(y)}" r="0.45" stroke="{colour}" stroke-width="0.2" {mark}/>'
            )
    for p, q in changed:
        name = (q or p).ref or "(no reference)"
        mark = f" data-item={quoteattr(clean(name))}"
        moved = p and q and (math.dist(p.at[:2], q.at[:2]) > TOL or abs(p.at[2] - q.at[2]) > TURN_TOL)
        if p and (moved or not q):
            body.append(box(p, BEFORE, dash + mark))
        if q:
            body.append(box(q, AFTER, mark))
        if moved:
            body.append(path([p.at[:2], q.at[:2]], AFTER, 0.12, f' marker-end="url(#to)"{mark}'))
        x0, y0, _, _ = (q or p).box()
        body.append(label(x0 - 0.2, y0 - 0.4, name, AFTER if q else BEFORE, name))
    if not xs:
        seen((0.0, 0.0), (10.0, 10.0))
    x0, y0, x1, y1 = min(xs) - 3, min(ys) - 3, max(xs) + 3, max(ys) + 3
    x1 = max(x1, x0 + 40)  # room for the 3 lines of the key
    scale = min(40.0, 1600 / max(x1 - x0, y1 - y0))
    key = []
    said_ = (
        (f"gone, or where it was: {before}", BEFORE),
        (f"new, or where it is: {after}", AFTER),
        ("the same in both", "#777777"),
    )
    for i, (words, colour) in enumerate(said_):
        y = y1 + 1.2 + 1.5 * i
        key.append(
            f'<text x="{n(x0 + 1)}" y="{n(y)}" font-size="1.1" fill="{colour}" stroke="none">'
            f"{escape(clean(words))}</text>"
        )
    y1 += 5.2
    size = f'width="{round((x1 - x0) * scale)}" height="{round((y1 - y0) * scale)}"'
    return "\n".join(
        [
            f'<svg xmlns="http://www.w3.org/2000/svg" {size} '
            f'viewBox="{n(x0)} {n(y0)} {n(x1 - x0)} {n(y1 - y0)}">',
            f'<defs><marker id="to" viewBox="0 0 6 6" refX="6" refY="3" markerWidth="8" markerHeight="8" '
            f'orient="auto"><path d="M0 0L6 3L0 6z" fill="{AFTER}" stroke="none"/></marker></defs>',
            f'<rect x="{n(x0)}" y="{n(y0)}" width="{n(x1 - x0)}" height="{n(y1 - y0)}" fill="#ffffff"/>',
            '<g fill="none" stroke-linecap="round" stroke-linejoin="round" font-family="sans-serif">',
            *body,
            *key,
            "</g>",
            "</svg>",
            "",
        ]
    )


def _arc_points(a, m, b, steps: int = 24) -> list[tuple[float, float]]:
    """An arc through 3 points, as short lines."""
    d = 2 * (a[0] * (m[1] - b[1]) + m[0] * (b[1] - a[1]) + b[0] * (a[1] - m[1]))
    if abs(d) < 1e-9:
        return [a, m, b]
    sq = [p[0] ** 2 + p[1] ** 2 for p in (a, m, b)]
    cx = (sq[0] * (m[1] - b[1]) + sq[1] * (b[1] - a[1]) + sq[2] * (a[1] - m[1])) / d
    cy = (sq[0] * (b[0] - m[0]) + sq[1] * (a[0] - b[0]) + sq[2] * (m[0] - a[0])) / d
    t0, tm, t1 = (math.atan2(p[1] - cy, p[0] - cx) for p in (a, m, b))
    sweep = (t1 - t0) % math.tau
    if (tm - t0) % math.tau > sweep:
        sweep -= math.tau
    r = math.dist(a, (cx, cy))
    turn = [t0 + sweep * i / steps for i in range(steps + 1)]
    return [(cx + r * math.cos(t), cy + r * math.sin(t)) for t in turn]


def _outline(item: Node) -> list[list[tuple[float, float]]]:
    """The lines of an Edge.Cuts item, for the picture alone."""
    head = item[0]
    if head == "gr_line":
        return [[spot(item, "start"), spot(item, "end")]]
    if head == "gr_rect":
        (x0, y0), (x1, y1) = spot(item, "start"), spot(item, "end")
        return [[(x0, y0), (x1, y0), (x1, y1), (x0, y1), (x0, y0)]]
    if head == "gr_arc" and child(item, "mid"):
        return [_arc_points(spot(item, "start"), spot(item, "mid"), spot(item, "end"))]
    if head == "gr_circle":
        c, e = spot(item, "center"), spot(item, "end")
        r = math.dist(c, e)
        turn = [math.tau * i / 48 for i in range(49)]
        return [[(c[0] + r * math.cos(t), c[1] + r * math.sin(t)) for t in turn]]
    pts = points(item)
    return [[*pts, *(pts[:1] if head == "gr_poly" else [])]] if pts else []


# --------------------------------------------------------------- command


def git(folder: Path, *words: str) -> bytes | None:
    """What a git command that only reads prints; None when it fails or git is not there."""
    try:
        proc = subprocess.run(["git", "-C", str(folder), *words], capture_output=True, check=False)
    except OSError:
        return None
    return proc.stdout if proc.returncode == 0 else None


def commit_of(folder: Path, name: str) -> str | None:
    found = git(folder, "rev-parse", "--verify", "--quiet", "--end-of-options", f"{name}^{{commit}}")
    return found.decode().strip() if found else None


def named(path: Path) -> str:
    """A board as its folder and file, never with this machine's own path."""
    return f"{path.parent.name}/{path.name}"


def board_text(raw: bytes) -> str:
    try:
        return raw.decode("utf-8")
    except UnicodeDecodeError:
        raise Unreadable("not a board KiCad wrote whole: it is not UTF-8") from None


def board_in(folder: Path, name: str) -> Path | None:
    """The board of a folder: `name` in it or in a build folder's route/before/, else its only 1."""
    for place_ in (folder, folder / "route" / "before", folder / "build" / "route" / "before"):
        if (place_ / name).is_file():
            return place_ / name
    boards = sorted(folder.glob("*.kicad_pcb"))
    return boards[0] if len(boards) == 1 else None


def other_state(pcb: Path, against: str) -> tuple[dict, bytes, dict[str, bytes | None]]:
    """The state `--against` names: what to call it, the board's bytes, and those of the project file and
    the rule file beside it (None: not there). A board file or folder first, then a commit."""
    rules = [pcb.with_suffix(s).name for s in (".kicad_pro", ".kicad_dru")]
    if against:
        for path in (Path(against), pcb.parent / against):
            found = path if path.is_file() else board_in(path, pcb.name) if path.is_dir() else None
            if found:
                found = found.resolve()
                beside = {n: found.parent / Path(n).with_stem(found.stem).name for n in rules}
                held = {n: f.read_bytes() for n, f in beside.items() if f.is_file()}
                return {"board": named(found)}, found.read_bytes(), held
    sha = commit_of(pcb.parent, against) if against else None
    if sha is None:
        inside = git(pcb.parent, "rev-parse", "--is-inside-work-tree")
        if against == "HEAD" and not inside:
            raise Unreadable(
                f"{named(pcb)} is in no git repository: name the other board with --against <board or folder>"
            )
        if against == "HEAD":
            raise Unreadable(
                "the repository has no commit yet: name the other board with --against <board file>"
            )
        raise Unreadable(f"--against {against!r} is no board file, no folder with 1 and no commit here")
    raw = git(pcb.parent, "cat-file", "blob", f"{sha}:./{pcb.name}")
    if raw is None:
        raise Unreadable(
            f"{against} ({sha[:10]}) holds no {named(pcb)}: the board is new since, or was renamed"
        )
    held = {n: git(pcb.parent, "cat-file", "blob", f"{sha}:./{n}") for n in rules}
    return {"board": named(pcb), "commit": sha, "as": against}, raw, held


def read_log(path: Path, report_notes: list[str]) -> object:
    """The decision log, or None: an absent one is silent, 1 that is no JSON is a note."""
    if not path.is_file():
        return None
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError, RecursionError):
        report_notes.append(f"{named(path)} is not JSON: no change is linked to a decision")
        return None


def make(pcb: Path, against: str, decisions: Path | None = None) -> tuple[dict, str]:
    """The report on the board file `pcb` against another state of it, and the picture."""
    before, raw, held = other_state(pcb, against)
    try:
        a = read_board(board_text(raw))
    except Unreadable as exc:
        raise Unreadable(f"{state(before, '')}: {exc}") from None
    try:
        b = read_board(board_text(pcb.read_bytes()))
    except (OSError, Unreadable) as exc:
        raise Unreadable(f"{named(pcb)}: {exc}") from None
    said_: list[str] = []
    log = read_log(decisions or pcb.parent / "build" / "decisions.json", said_)
    report = compare(a, b, log)
    for name, was in held.items():
        here = pcb.parent / name
        if (here.read_bytes() if here.is_file() else None) != was:
            said_.append(f"{name} differs too: the project's rules, which this diff does not compare")
    report["not_judged"] += said_
    after = {"board": named(pcb)}
    report = {"format": report.pop("format"), "before": before, "after": after, **report}
    return report, picture(a, b, report, state(before, "before"), state(after, "after"))


def register(sub, cli) -> None:
    """Add `diff` to Via's parser."""
    about = (
        "what changed on a board since a commit, or from another board file, by meaning: parts, values, "
        "places, each net's tracks, vias, zones and nets; starts no gate. Writes diff.json, diff.md, "
        "diff.svg (and diff.png where rsvg-convert is) into <out>/diff/"
    )
    p = sub.add_parser("diff", help=about, description=about[0].upper() + about[1:] + ".")
    p.add_argument("project", help="project directory or a .kicad_pro/.kicad_sch/.kicad_pcb file")
    p.add_argument(
        "--against",
        default="HEAD",
        metavar="STATE",
        help="the board before: a .kicad_pcb, a folder that holds 1, a build folder (its route/before/, the "
        "board before the last `design --route`) or a commit (default HEAD, the last commit)",
    )
    p.add_argument("--out", help="output directory (default <project>/build)")
    p.add_argument(
        "--decisions", metavar="FILE", help="the decision log (default <project>/build/decisions.json)"
    )
    p.add_argument("--exit-code", action="store_true", help="exit 1 when the boards differ, as git diff does")
    p.set_defaults(run=lambda args: run(args, cli))


def run(args: argparse.Namespace, cli) -> int:
    """0 compared, 1 they differ (with --exit-code), 2 a state that is not there or is no board."""
    project = cli.find_project(args.project)
    if project.pcb is None:
        print(f"diff: {project.dir.name} has no .kicad_pcb", file=sys.stderr)
        return 2
    try:
        report, svg = make(project.pcb, args.against, Path(args.decisions) if args.decisions else None)
    except Unreadable as exc:
        print(f"diff: {exc}", file=sys.stderr)
        return 2
    out = cli.out_dir_for(project, args.out) / "diff"
    out.mkdir(parents=True, exist_ok=True)
    written = json.dumps(report, indent=2, ensure_ascii=False)
    hostos.write_text(out / "diff.json", written + "\n")
    hostos.write_text(out / "diff.md", markdown(report))
    hostos.write_text(out / "diff.svg", svg)
    png = out / "diff.png"
    png.unlink(missing_ok=True)
    rsvg = shutil.which("rsvg-convert")  # as `render` draws an SVG
    if rsvg:
        subprocess.run([rsvg, "-o", str(png), str(out / "diff.svg")], capture_output=True, check=False)
    if getattr(args, "json", False):
        print(written)
    else:
        print(text(report))
        print(f"wrote {', '.join(f.name for f in sorted(out.glob('diff.*')))} in {out}")
    return 1 if args.exit_code and not report["same"] else 0
