#!/usr/bin/env python3
"""access - every connector, card slot, button and indicator light of a board, judged for whether its user
can reach it.

The mating side of a part is read from its footprint, never assumed. In this order:

    access.json     the side the maker's drawing gives, stated once with the document (`faces`)
    a drawn edge    the footprint's own `PCB Edge` line, its maker's layout: the plug comes from over it
    the name        "vertical", "top entry" or "hinged" in the name, description or keywords: from above
    the contacts    a right-angle connector is soldered behind its mouth, so its body reaches further
                    past its contacts on the mouth's side. Taken only where the body leans by more than a
                    contact pad's own size on 1 axis and on no other. Every one of the KiCad library's
                    connectors with a drawn edge agrees with it (tests/test_access.py)

A part none of the 4 decides is not judged, and --strict fails on it. The rules:

    blocked    another part's body stands between the mouth and the edge the mouth faces
    inward     more board lies in front of the mouth than behind it: the connector faces into the board
    buried     a port, a card slot or a side button further from its edge than its own body is deep, or
               further than the maker's figure the project states (`setback`)
    edge       a part that faces an edge access.json does not name as the user's
    side       a button, a light, a display or an upright port on the side that is not the user's
    covered    a button, a light, a display or an upright port under a cover: a heat sink, a shield, a
               lid. 2 bodies in 1 place that are no cover are part-clearance's `bodies`

A connector a cable stays in (a cell's header, a board-to-board joint) has no user: nothing is asked of
it here. The room a plug's own body needs is the check part-clearance's (tools/partclearance.py): where a
footprint draws the board's edge, or a document gives the plug's size, how far the board may reach under
the plug is judged there, and there alone. That check takes each connector's mating side from `facing`.

mechanical.json, under "connector-access" (tools/mechfile.py), says what no board file holds, each with its
reason: `user_edges` where user parts face more than 1 edge, `user_side` where they stand on both sides,
`inside` for a part no user reaches, `faces`, `setback` and `openings`. A statement that names no part of
the board, or gives no reason, fails.

A part marked "do not populate" or left out of the BOM is judged as any other: the board still has it.
Nothing here is a number of Via's: a distance is held to the footprint's drawn edge, to the part's own
size, or to the maker's document. Standard library only; no engine.
"""

from __future__ import annotations

import argparse
import json
import math
import re
import sys
from dataclasses import dataclass, field
from pathlib import Path

import legend
import mechfile
from kicadgen import atoms, child, children

ROOT = Path(__file__).resolve().parent.parent
RULES = ROOT / "rules" / "access.json"
ID = "connector-access"
STATED = mechfile.label(ID)
# The documents this file cites, by their ids in rules/references/index.json (`workcenter references rules`).
CITES = {
    "gct-usb4085": "sheet 2 of 3: the board's edge in the recommended layout, and the mated plug's body",
    "usb-typec-r2.5": "section 3.10.3, page 146: what decides whether a plug seats",
    "jst-ph": "page 1, assembly layout, side entry type: the plug's housing slides whole into the header",
}
NEAR = 1e-3  # KiCad writes nanometres; 2 lines closer than this are 1 line
SIDES = {"F": "front", "B": "back"}
# A side of a footprint as its library draws it, and an edge of the board as the editor shows it.
WORDS = {"right": (1.0, 0.0), "left": (-1.0, 0.0), "bottom": (0.0, 1.0), "top": (0.0, -1.0)}
UP = "up"
SEATS = " (USB Type-C R2.5, 3.10.3, page 146)"
# A part that stands over others by design, on posts or on their tops (tools/partclearance.py reads it too).
COVER_RE = re.compile(r"heat[-_ ]?sink|shield(?![a-z])|cover(?![a-z])|(?:^|[_:])lid(?![a-z])", re.I)
USERS = ("panel", "card", "wire")  # the classes a user reaches; a `cable` may stay in the product
ELSEWHERE = "board-rules.json names it under `inside`"
KEYS = {
    "user_edges": "an edge",
    "user_side": "a side",
    "inside": "a part",
    "faces": "a part",
    "setback": "a part",
    "openings": "a part",
}

Point = tuple[float, float]


class Refusal(ValueError):
    """access.json, or the rules, say something the tool does not take."""


# ---------------------------------------------------------------- what is stated


@dataclass
class Stated:
    user_edges: dict[str, str] = field(default_factory=dict)
    user_side: dict[str, str] = field(default_factory=dict)
    inside: dict[str, str] = field(default_factory=dict)
    faces: dict[str, dict] = field(default_factory=dict)
    setback: dict[str, dict] = field(default_factory=dict)
    openings: dict[str, str] = field(default_factory=dict)

    def of(self, key: str, item: Item) -> dict | None:
        """What `faces` or `setback` says of a part: by its reference, or by its footprint, 1 row for all."""
        rows = getattr(self, key)
        return rows.get(item.ref) or rows.get(item.name)

    def count(self) -> int:
        return sum(len(getattr(self, k)) for k in KEYS)


def _said(where: str, value: object) -> str:
    if not isinstance(value, str) or not value.strip():
        raise Refusal(f"{where} gives no reason: write why, in words")
    return value.strip()


def read_stated(folder: Path) -> Stated:
    """The project's access.json, and the connectors its board-rules.json already names as `inside`."""
    out = Stated()
    data = mechfile.section(folder, ID)
    if data is not None:
        for key, rows in data.items():
            if key not in KEYS:
                raise Refusal(f"{STATED}: `{key}` is no key of it: {', '.join(KEYS)}")
            if not isinstance(rows, dict):
                raise Refusal(f"{STATED}: `{key}` is not an object that names {KEYS[key]} and why")
            for name, value in rows.items():
                where = f"{STATED}: {key}.{name}"
                if key == "user_edges" and name not in WORDS:
                    raise Refusal(f"{where} is no edge: {', '.join(WORDS)}")
                if key == "user_side" and name not in SIDES.values():
                    raise Refusal(f"{where} is no side: front, back")
                if key not in ("faces", "setback"):
                    getattr(out, key)[name] = _said(where, value)
                    continue
                if not isinstance(value, dict):
                    raise Refusal(f"{where} is not an object with `{_takes(key)}` and `document`")
                if extra := set(value) - {_takes(key), "document"}:
                    raise Refusal(f"{where}: `{sorted(extra)[0]}` is no key of it")
                document = _said(f"{where}.document", value.get("document"))
                got = value.get(_takes(key))
                if key == "faces" and got not in (*WORDS, UP):
                    raise Refusal(f"{where}.faces is {got!r}, not 1 of {', '.join(WORDS)}, {UP}")
                if key == "setback" and (
                    isinstance(got, bool) or not isinstance(got, (int, float)) or not 0 < got < math.inf
                ):
                    raise Refusal(f"{where}.mm is {got!r}, not a distance over 0")
                getattr(out, key)[name] = {_takes(key): got, "document": document}
    rules = folder / "board-rules.json"
    if rules.is_file():
        try:
            named = json.loads(rules.read_text(encoding="utf-8")).get("inside")
        except (ValueError, AttributeError):
            named = None  # tools/boardrules.py refuses the file itself
        for ref in named if isinstance(named, (list, dict)) else []:
            out.inside.setdefault(str(ref), ELSEWHERE)
    return out


def _takes(key: str) -> str:
    return "faces" if key == "faces" else "mm"


def read_rules(path: Path = RULES) -> dict:
    return json.loads(path.read_text(encoding="utf-8"))


# ---------------------------------------------------------------- a part


@dataclass
class Item:
    """A footprint of the board, with its body in its own frame as the board file writes it."""

    ref: str
    name: str  # its library name
    side: str  # F or B
    at: tuple[float, float, float]
    node: list = field(repr=False)
    words: str = field(repr=False, default="")  # what its name, description, keywords, value say
    shape: str = field(repr=False, default="")  # the footprint's own words alone, which say how it stands
    symbol: str = ""  # its symbol's library name, where the schematic lies beside the board
    pins: frozenset[str] = field(repr=False, default=frozenset())  # its pins' names, from the schematic
    pads: list[tuple[str, legend.Box, bool]] = field(repr=False, default_factory=list)  # its number, soldered
    body: list[Point] = field(repr=False, default_factory=list)
    body_from: str = ""

    @property
    def box(self) -> legend.Box:
        return legend._bounds(self.body)

    def on_board(self, p: Point) -> Point:
        return legend.to_board(*self.at, *p)

    def local(self, p: Point) -> Point:
        return legend.to_local(*self.at, *p)

    def turned(self, u: Point) -> Point:
        """A direction of the part's own frame, on the board."""
        x, y = legend.to_board(0.0, 0.0, self.at[2], *u)
        return (x, y)

    def drawn(self, u: Point) -> str:
        """A direction of the part's frame, as its library draws it: a part on the back is mirrored."""
        return word((u[0], -u[1]) if self.side == "B" else u)

    @property
    def said(self) -> str:
        return f"{self.ref} ({self.name}) at ({self.at[0]:g}, {self.at[1]:g}) mm on {self.side}.Cu"


def word(u: Point) -> str:
    """The edge of the board, or the side of a footprint, a direction points to."""
    return max(WORDS, key=lambda w: WORDS[w][0] * u[0] + WORDS[w][1] * u[1])


def _drawn(node: list, layers: tuple[str, ...]) -> list[Point]:
    out: list[Point] = []
    for shape in node[1:]:
        if isinstance(shape, list) and str(shape[0]).startswith("fp_") and legend._layer(shape) in layers:
            out += legend._path(shape)
    return out


def _words(said: list[str]) -> str:
    """Words as a pattern reads them: a name's _ and : are spaces, and it stands there as written too. A
    link's own letters (`..._sd.pdf`) say nothing of the part."""
    plain = re.sub(r"https?://\S+", " ", " ".join(said))
    return f"{plain.replace('_', ' ').replace(':', ' ')} {said[0]}"


def read_item(node: list) -> Item:
    props = {str(p[1]): str(p[2]) for p in children(node, "property") if len(p) > 2}
    at = [float(a) for a in atoms(child(node, "at") or ["at", "0", "0"])]
    rot = at[2] if len(at) > 2 else 0.0
    name = str(node[1])
    heads = [child(node, h) for h in ("descr", "tags")]
    own = _words([name, *(str(atoms(h)[0]) for h in heads if h and atoms(h))])
    pins = [child(p, "pinfunction") for p in children(node, "pad")]
    item = Item(
        props.get("Reference", ""),
        name,
        "B" if legend._layer(node).startswith("B.") else "F",
        (at[0], at[1], rot),
        node,
        f"{own} {_words([props.get('Value', ''), props.get('Description', '')])}",
        own,
        pins=frozenset(str(atoms(p)[0]) for p in pins if p and atoms(p)),
    )
    for pad in children(node, "pad"):
        pat = [float(a) for a in atoms(child(pad, "at") or ["at", "0", "0"])]
        # KiCad writes a pad's angle on the board, the footprint's turn included.
        angle = (pat[2] if len(pat) > 2 else 0.0) - rot
        size = legend._xy(child(pad, "size")) if child(pad, "size") else (0.0, 0.0)
        layers = [str(a) for a in atoms(child(pad, "layers") or ["layers"])]
        soldered = child(pad, "drill") is not None or any(a.endswith(".Paste") for a in layers)
        if str(pad[2]) != "np_thru_hole":
            item.pads.append((str(pad[1]), legend._pad_box(pat[0], pat[1], *size, angle), soldered))
        elif soldered:
            item.pads.append(("", legend._pad_box(pat[0], pat[1], *size, angle), True))
    for layers, what in ((("F.Fab", "B.Fab"), "body"), (("F.CrtYd", "B.CrtYd"), "courtyard")):
        item.body = legend._hull(_drawn(node, layers))
        if len(item.body) > 2:
            item.body_from = what
            return item
    item.body = legend._hull([(x, y) for _, b, _ in item.pads for x in (b[0], b[2]) for y in (b[1], b[3])])
    item.body_from = "pads"
    return item


SYMBOL_RE = re.compile(r'\(lib_id "([^"]+)"\)(.*?)(?=\(lib_id "|\Z)', re.DOTALL)
REFERENCE_RE = re.compile(r'\((?:property "Reference"|reference) "([^"]+)"')


def read_symbols(folder: Path) -> dict[str, str]:
    """Each reference's symbol, from the schematics beside the board: a footprint under another name is
    still drawn there as a connector, a button or a light."""
    out: dict[str, str] = {}
    for path in sorted(folder.glob("*.kicad_sch")):
        for lib_id, body in SYMBOL_RE.findall(path.read_text(encoding="utf-8")):
            for ref in REFERENCE_RE.findall(body):
                out.setdefault(ref, lib_id)
    return out


def fitted(item: Item) -> bool:
    """A part stands there: a pad has solder paste or a hole, or a body is drawn. Bare copper (a test
    point, the joint of 2 boards) takes no plug and stands in no plug's way."""
    return item.body_from == "body" or any(s for *_, s in item.pads)


@dataclass
class Use:
    """What a part is to its user."""

    kind: str
    klass: str  # panel, card, wire, cable, button, light, display
    geometry: bool = True
    why: str = ""  # why its contacts say nothing


def _has(words: str, item: Item) -> bool:
    return bool(re.search(words, item.words, re.IGNORECASE))


def _library(item: Item, names: list[str]) -> bool:
    return any(n.split(":")[0].startswith(tuple(names)) for n in (item.name, item.symbol) if ":" in n)


def connector(item: Item, rules: dict) -> Use | None:
    """What a plug, a card or a wire goes into, a user's or not: the 1 reading of "a connector" the checks
    share. A flat flex, a board-to-board joint and a module's socket are connectors of the class `cable`."""
    if _has(rules["not_a_connector"]["words"], item) or not fitted(item):
        return None
    package = item.name.startswith(tuple(rules["not_a_connector"]["footprints"]))
    if package or not (
        re.match(rules["connector_ref"], item.ref)
        or _library(item, rules["connector_libraries"])
        or _has(rules["connector_words"], item)
        or any(re.match(rules["connector_pins"], p) for p in item.pins)
    ):
        return None
    o = rules["other_connector"]
    if _has(rules["not_a_users"]["words"], item):
        return Use(o["kind"], o["class"], o["geometry"])
    for k in rules["kinds"]:
        if _has(k["words"], item) or ("pins" in k and set(k["pins"]) <= item.pins):
            return Use(k["kind"], k["class"], k["geometry"], k.get("why", ""))
    return Use(o["kind"], o["class"], o["geometry"])


def use_of(item: Item, rules: dict) -> Use | None:
    """What a part is to its user; None for a part no user works: a chip, and a cable's connector."""
    if _has(rules["not_a_connector"]["words"], item) or not fitted(item):
        return None
    for kind in ("button", "display"):
        r = rules[kind]
        if (
            _library(item, r["libraries"])
            or ("ref" in r and re.match(r["ref"], item.ref))
            or (_has(r["words"], item) and not _library(item, rules["connector_libraries"]))
        ):
            return Use(kind, kind)
    if found := connector(item, rules):
        return found if found.klass in USERS else None
    r = rules["light"]
    if _library(item, r["libraries"]) or (re.match(r["ref"], item.ref) and _has(r["words"], item)):
        return Use("light", "light")
    return None


# ---------------------------------------------------------------- which way it faces


@dataclass
class Facing:
    way: Point | str | None  # a direction in the part's own frame, `up`, or None: not known
    why: str
    line: float | None = None  # the drawn board edge's place along the way


def leaning(item: Item, mount: str) -> tuple[Point | None, bool]:
    """The side the body reaches furthest past the contacts on, against its other side; and whether that
    decides: more than a contact pad's own size on 1 axis and on no other."""
    numbered = [(n, b) for n, b, _ in item.pads if n]
    contacts = [b for n, b in numbered if not re.match(mount, n)] or [b for _, b in numbered]
    if not contacts or item.body_from == "pads":
        return None, False
    body = item.box
    xs = [(b[0] + b[2]) / 2 for b in contacts]
    ys = [(b[1] + b[3]) / 2 for b in contacts]
    lean = (body[2] - max(xs) - (min(xs) - body[0]), body[3] - max(ys) - (min(ys) - body[1]))
    size = (max(b[2] - b[0] for b in contacts), max(b[3] - b[1] for b in contacts))
    k = 0 if abs(lean[0]) > abs(lean[1]) else 1
    if abs(lean[k]) < NEAR:
        return None, False
    way = (math.copysign(1.0, lean[0]), 0.0) if k == 0 else (0.0, math.copysign(1.0, lean[1]))
    return way, abs(lean[k]) > size[k] and abs(lean[1 - k]) <= size[1 - k]


def drawn_edge(item: Item, rules: dict) -> tuple[Point, float] | None:
    """The board's edge as the footprint draws it: the line beside a text such as `PCB Edge`, across the
    body's lean where it has one; the plug's side is the one away from the contacts."""
    texts = [
        legend._xy(child(t, "at"))
        for t in children(item.node, "fp_text")
        if len(t) > 2 and child(t, "at") and re.search(rules["drawn_edge_words"], str(t[2]), re.IGNORECASE)
    ]
    if not texts:
        return None
    lean, _ = leaning(item, rules["mount_pads"])
    best = None
    for shape in item.node[1:]:
        if not isinstance(shape, list) or str(shape[0]) not in ("fp_line", "fp_rect", "fp_poly"):
            continue
        if legend._layer(shape) in (*legend.SILK, "F.CrtYd", "B.CrtYd", "F.Cu", "B.Cu"):
            continue
        path = legend._path(shape)
        for a, b in zip(path, path[1:], strict=False):
            k = 0 if abs(a[0] - b[0]) < NEAR else 1 if abs(a[1] - b[1]) < NEAR else None
            if k is None or math.dist(a, b) < NEAR or (lean and not lean[k]):
                continue
            off = min(legend._to_segment(t, a, b) for t in texts)
            if best is None or off < best[0] - NEAR:
                best = (off, k, a[k])
    if best is None:
        return None
    _, k, place = best
    middles = [(b[k] + b[k + 2]) / 2 for n, b, _ in item.pads if n] or [0.0]
    sign = 1.0 if place >= sum(middles) / len(middles) else -1.0
    return ((sign, 0.0) if k == 0 else (0.0, sign)), place * sign


def facing(item: Item, use: Use, stated: Stated, rules: dict) -> Facing:
    edge = drawn_edge(item, rules)
    if row := stated.of("faces", item):
        if row["faces"] == UP:
            return Facing(UP, f"{STATED}: {row['document']}")
        x, y = WORDS[row["faces"]]
        way = (x, -y if item.side == "B" else y)
        return Facing(way, f"{STATED}: {row['document']}", edge[1] if edge and edge[0] == way else None)
    if edge:
        return Facing(edge[0], "the board edge its footprint draws", edge[1])
    upright = bool(re.search(rules["up_words"], item.shape, re.IGNORECASE))
    sideways = bool(re.search(rules["side_words"], item.shape, re.IGNORECASE))
    if upright and sideways:
        return Facing(None, "its name and description call it upright and right-angle both")
    if upright:
        return Facing(UP, "its footprint's name or description")
    if use.klass in ("button", "light", "display") and not sideways:
        return Facing(UP, "nothing in its footprint says it works from the side")
    if not use.geometry:
        return Facing(None, use.why)
    way, decides = leaning(item, rules["mount_pads"])
    if decides:
        return Facing(way, "its contacts, soldered behind its mouth")
    return Facing(None, "its body does not lean clearly to 1 side of its contacts")


# ---------------------------------------------------------------- the board in front of it


@dataclass
class Path_:
    """The strip as wide as the body, from the mouth outwards."""

    ahead: float  # how far the board reaches past the mouth, under 0 where the mouth stands over the edge
    behind: float  # how far the board reaches the other way
    beyond: bool  # the mouth stands at an opening, and board begins again past it
    blockers: list[Item]
    room: float = math.inf  # from the mouth to the nearest of them


def _strip(item: Item, way: Point) -> tuple[float, float, float, float]:
    """The mouth's place along the way, the body's back, and its 2 sides across the way."""
    along = [p[0] * way[0] + p[1] * way[1] for p in item.body]
    across = [p[0] * -way[1] + p[1] * way[0] for p in item.body]
    return max(along), min(along), min(across), max(across)


def look(board: legend.Board, item: Item, way: Point, others: list[Item]) -> Path_:
    mouth, back, left, right = _strip(item, way)

    def turned(p: Point) -> Point:
        x, y = item.local(p)
        return (x * way[0] + y * way[1], x * -way[1] + y * way[0])

    ahead, behind = -math.inf, -math.inf
    edges = []
    for a, b in board.edges:
        a, b = turned(a), turned(b)
        if a[1] > b[1]:
            a, b = b, a
        low, high = max(a[1], left + NEAR), min(b[1], right - NEAR)
        if low > high:
            continue
        edges.append((a, b))
        run = (b[0] - a[0]) / (b[1] - a[1]) if b[1] > a[1] else 0.0
        ends = [a[0] + run * (v - a[1]) for v in (low, high)] if b[1] > a[1] else [a[0], b[0]]
        ahead, behind = max(ahead, *(e - mouth for e in ends)), max(behind, *(mouth - e for e in ends))
    seen = beyond = False
    for v in (left + NEAR, (left + right) / 2, right - NEAR):
        met = [(a, b) for a, b in edges if a[1] <= v < b[1]]
        past = sum(a[0] + (v - a[1]) * (b[0] - a[0]) / (b[1] - a[1]) > mouth + NEAR for a, b in met)
        seen = seen or past % 2 == 1
        beyond = beyond or (past > 0 and past % 2 == 0)
    blockers = []
    if ahead > NEAR:
        strip = (mouth + NEAR, left + NEAR, mouth + ahead, right - NEAR)
        for other in others:
            if other is item or other.side != item.side or not fitted(other):
                continue
            hull = legend._hull([turned(other.on_board(p)) for p in other.body])
            cut = legend._clip(hull, strip) if len(hull) > 2 and strip[0] < strip[2] else []
            if len(cut) > 2:
                b = legend._bounds(cut)
                if b[2] - b[0] > NEAR and b[3] - b[1] > NEAR:
                    blockers.append((b[0] - mouth, other))
    blockers.sort(key=lambda t: (t[0], t[1].ref))
    room = blockers[0][0] if blockers else math.inf
    return Path_(ahead, behind, beyond and not seen, [o for _, o in blockers], room)


# ---------------------------------------------------------------- the rules


@dataclass
class Finding:
    rule: str
    text: str
    status: str = "fail"

    @property
    def line(self) -> str:
        return f"access {'not judged' if self.status != 'fail' else self.rule}: {self.text}"


def _mm(v: float) -> str:
    return f"{v:.2f} mm"


def _natural(ref: str) -> list:
    return [int(t) if t.isdigit() else t for t in re.split(r"(\d+)", ref)]


def _refs(found: list[str], most: int = 99) -> str:
    shown = sorted(found, key=_natural)
    return ", ".join(shown[:most]) + (" ..." if len(shown) > most else "")


def _listed(rows: dict[str, list[str]]) -> str:
    return "; ".join(f"{k}: {_refs(v, 6)}" for k, v in sorted(rows.items()))


def _within(p: Point, hull: list[Point]) -> bool:
    turn = [
        (b[0] - a[0]) * (p[1] - a[1]) - (b[1] - a[1]) * (p[0] - a[0])
        for a, b in zip(hull, hull[1:] + hull[:1], strict=True)
    ]
    return all(t > NEAR * NEAR for t in turn) or all(t < -NEAR * NEAR for t in turn)


class Bench:
    """1 board on the bench: its parts, what is stated of them, and what the rules find."""

    def __init__(self, root: list, stated: Stated, rules: dict, symbols: dict[str, str]):
        self.board, self.stated, self.rules = legend.read_board(root), stated, rules
        self.items = [read_item(n) for n in children(root, "footprint")]
        for item in self.items:
            item.symbol = symbols.get(item.ref, "")
            item.words += f" {_words([item.symbol])}"
        self.used = [(i, u) for i in self.items if (u := use_of(i, rules))]
        self.out: list[Finding] = []
        self.edges: dict[str, list[str]] = {}  # an edge -> the user's parts at it
        self.sides: dict[str, list[str]] = {}  # a side -> the user's parts worked or seen from it

    def tell(self, rule: str, text: str, status: str = "fail") -> None:
        self.out.append(Finding(rule, text, status))

    def judge(self) -> None:
        self.names()
        unknown: dict[tuple[str, str, str], list[str]] = {}
        for item, use in self.used:
            if item.ref in self.stated.inside:
                continue
            said = f"{use.kind} {item.said}"
            face = facing(item, use, self.stated, self.rules)
            drawn = drawn_edge(item, self.rules)
            row = self.stated.of("faces", item)
            if row and drawn and drawn[0] != face.way:
                self.tell(
                    "stated",
                    f"{said}: {STATED} says it faces {row['faces']} and its footprint draws the board's edge "
                    f"at its {item.drawn(drawn[0])}: correct the one that is wrong",
                )
            elif face.way is None:
                unknown.setdefault((use.kind, item.name, face.why), []).append(item.ref)
            elif face.way == UP:
                self.upright(item, use, said)
            elif not self.board.edges:
                self.tell("edge", f"{said}: the board has no outline: draw it on Edge.Cuts", "not judged")
            else:
                self.sideways(item, use, said, face)
        for (kind, name, why), found in unknown.items():
            worked = kind in ("button", "light", "display")
            self.tell(
                "faces",
                f"{kind} {_refs(found)} ({name}): its footprint does not say which side "
                f"{'its user works it from' if worked else 'its plug, card or wire goes in from'}: {why}. "
                f'Read it on the maker\'s drawing and state it in {STATED}: "faces": {{"{name}": '
                '{"faces": "<right, left, top or bottom, as the footprint is drawn at 0 degrees, or up>", '
                '"document": "<drawing, page>"}}, or name the part under "inside" with why nobody uses it',
                "not judged",
            )
        self.which_edges()
        self.which_side()

    def names(self) -> None:
        """A statement for a part the board no longer has says nothing of the board."""
        refs, footprints = {i.ref for i in self.items}, {i.name for i in self.items}
        for key in ("inside", "faces", "setback", "openings"):
            rows = getattr(self.stated, key)
            for ref in rows:
                if ref in refs or (key in ("faces", "setback") and ref in footprints):
                    continue
                if key == "inside" and rows[ref] == ELSEWHERE:  # tools/layoutrules.py judges that list
                    continue
                self.tell(
                    "stated", f"{STATED} names {ref} under `{key}`, and the board has no {ref}: take it out"
                )

    def upright(self, item: Item, use: Use, said: str) -> None:
        if use.klass in ("button", "light", "display", "panel"):
            side = item.side
            if use.klass == "light" and _has(self.rules["reverse_words"], item):
                side = "B" if side == "F" else "F"
            self.sides.setdefault(SIDES[side], []).append(item.ref)
        box = item.box
        middle = item.on_board(((box[0] + box[2]) / 2, (box[1] + box[3]) / 2))
        for other in self.items:
            if other is item or other.side != item.side or other.body_from != "body":
                continue
            if not COVER_RE.search(other.name) or _has(self.rules["lets_through_words"], other):
                continue
            if not _within(other.local(middle), other.body):
                continue
            self.tell(
                "covered",
                f"{said}: the body of {other.ref} ({other.name}) stands over it, so nobody reaches it from "
                f"above: move {item.ref} or {other.ref}",
            )
            return

    def sideways(self, item: Item, use: Use, said: str, face: Facing) -> None:
        path = look(self.board, item, face.way, self.items)
        edge = word(item.turned(face.way))
        mouth, back, *_ = _strip(item, face.way)
        deep = mouth - back
        said += f": faces the {edge} edge (read from {face.why})"
        inside = f'or, where no user reaches it, name it in {STATED} under "inside" with why'
        asked = "fail"
        if path.ahead == -math.inf:
            self.tell("edge", f"{said} and stands off the board: move it onto the board")
        elif path.beyond and path.ahead > NEAR:
            if item.ref in self.stated.openings:
                self.edges.setdefault(edge, []).append(item.ref)
                return
            self.tell(
                "opening",
                f"{said}, its mouth stands at an opening, and board begins again past it: move it to the "
                f'board\'s edge, or state in {STATED} "openings": {{"{item.ref}": "<why its plug has room '
                'there>"}',
                "not judged",
            )
        elif path.blockers:
            names = ", ".join(f"{b.ref} ({b.name.split(':')[-1]})" for b in path.blockers[:4])
            more = f" and {len(path.blockers) - 4} more" if len(path.blockers) > 4 else ""
            self.tell(
                "blocked",
                f"{said} across {_mm(path.ahead)} of board, and {names}{more} "
                f"{'stands' if len(path.blockers) == 1 else 'stand'} in the way, the nearest "
                f"{_mm(path.room)} from its mouth: turn it to the nearest edge, its mouth there, {inside}",
                asked,
            )
        elif path.ahead > path.behind + NEAR:
            self.tell(
                "inward",
                f"{said} with {_mm(path.ahead)} of board in front of its mouth and {_mm(path.behind)} behind "
                f"it: it faces into the board. Turn it by 180 degrees, {inside}",
                asked,
            )
        elif use.klass == "wire" or self.at_the_edge(item, use, said, face, path.ahead, (mouth, deep), edge):
            self.edges.setdefault(edge, []).append(item.ref)

    def at_the_edge(self, item, use, said, face, ahead: float, body: tuple[float, float], edge: str) -> bool:
        """A port, a card slot, a side button or a side light: its mouth, `ahead` mm behind the edge."""
        mouth, deep = body
        limit, source = self.limit(item, face, mouth)
        theirs = face.line is not None or mechfile.plug(item.name, item.shape) is not None
        if face.line is not None and self.stated.of("setback", item):
            self.tell(
                "stated",
                f"{said}: {STATED} gives it a `setback`, and its footprint draws the board's edge, its "
                "maker's own figure: take the setback out",
            )
        elif theirs:
            return True  # the plug's room before this mouth is part-clearance's `edge`: 1 line for 1 fault
        elif ahead > deep + NEAR:
            self.tell(
                "buried",
                f"{said} and its mouth stands {_mm(ahead)} behind it, further than its own body is deep "
                f"({_mm(deep)}): move it to the edge, or, where nobody uses it, name it in {STATED} under "
                '"inside" with why',
            )
        elif limit is None and use.klass == "panel" and ahead > NEAR:
            self.tell(
                "buried",
                f"{said}, its mouth stands {_mm(ahead)} behind it, and its footprint draws no board edge "
                "that says how far it may: move its mouth to the edge, or state the maker's figure in "
                f'{STATED}: "setback": {{"{item.ref}": {{"mm": <mm>, "document": "<drawing, page>"}}}}',
                "not judged",
            )
        elif limit is not None and ahead > limit + NEAR:
            seats = SEATS if use.kind == "USB port" else ""
            self.tell(
                "buried",
                f"{said} and the board reaches {_mm(ahead - limit)} past {source}: the plug's body needs "
                f"that room to seat{seats}. Move it {_mm(ahead - limit)} towards the {edge} edge",
            )
        else:
            return True
        return False

    def limit(self, item: Item, face: Facing, mouth: float) -> tuple[float | None, str]:
        """How far the board may reach past the mouth (under 0: it ends behind it), and what says so."""
        if row := self.stated.of("setback", item):
            return row["mm"], f"the {row['mm']:g} mm {STATED} states ({row['document']})"
        return None, ""

    def which_edges(self) -> None:
        given = self.stated.user_edges
        if not given and len(self.edges) > 1:
            self.tell(
                "edge",
                f"the user's parts face {len(self.edges)} edges ({_listed(self.edges)}), and nothing says "
                f'the user reaches each: state it in {STATED}: "user_edges": '
                f'{{"<{", ".join(sorted(self.edges))}>": "<what of the product is there>"}}',
                "not judged",
            )
        for edge, refs in sorted(self.edges.items()):
            if given and edge not in given:
                self.tell(
                    "edge",
                    f"{_refs(refs)}: at the {edge} edge, and {STATED} gives the user {', '.join(given)} "
                    f'only: move {_it(refs)} there, or add "{edge}" to "user_edges" with why',
                )

    def which_side(self) -> None:
        given = self.stated.user_side
        if not given and len(self.sides) > 1:
            self.tell(
                "side",
                "buttons, lights, displays or upright ports stand on both sides "
                f"({_listed(self.sides)}), and nothing says which the user sees: state it in {STATED}: "
                '"user_side": {"front": "<why>"}, or both',
                "not judged",
            )
        for side, refs in sorted(self.sides.items()):
            if given and side not in given:
                self.tell(
                    "side",
                    f"{_refs(refs)}: on the {side}, and {STATED} gives the user the {', '.join(given)} only: "
                    f'move {_it(refs)} to that side, or name each under "inside" with why',
                )


def _it(refs: list[str]) -> str:
    return "it" if len(refs) == 1 else "them"


def judge(
    root: list, stated: Stated, rules: dict, symbols: dict[str, str] | None = None
) -> tuple[list[Finding], int]:
    """What the rules find on a board, and how many parts a user reaches it has."""
    bench = Bench(root, stated, rules, symbols or {})
    bench.judge()
    return bench.out, len(bench.used)


# ---------------------------------------------------------------- the gate


def gate(project, out, strict: bool, cli=None) -> dict:
    """The DRC gate's part: red on a failure, and with --strict on what was not judged. The summary is
    empty for a board with nothing to say; `counts` holds it always."""
    try:
        stated = read_stated(project.dir)
        found, count = judge(mechfile.board(project.pcb), stated, read_rules(), read_symbols(project.dir))
    except (ValueError, OSError) as exc:
        return {
            "red": True,
            "summary": "access: not run",
            "failures": [f"access not run: {exc}"],
            "warnings": [],
        }
    fails = [f.line for f in found if f.status == "fail"]
    unjudged = [f.line for f in found if f.status != "fail"]
    n = stated.count()
    summary = (
        f"access ({count} user part{'' if count == 1 else 's'}{f', {n} stated' if n else ''}): "
        f"{len(fails)} fail, {len(unjudged)} not judged"
    )
    return {
        "red": bool(fails) or (strict and bool(unjudged)),
        "summary": summary if found else "",
        "counts": summary,
        "failures": fails + (unjudged if strict else []),
        "warnings": [] if strict else unjudged,
    }


def main(argv: list[str] | None = None) -> int:
    """The check alone, on 1 board file, with no engine: 0 held, 1 red, 2 refused."""
    ap = argparse.ArgumentParser(prog="access", description=(__doc__ or "").splitlines()[0])
    ap.add_argument("board", help="a .kicad_pcb; its folder's access.json is read")
    ap.add_argument("--strict", action="store_true", help="what was not judged fails too")
    args = ap.parse_args(argv)
    pcb = Path(args.board)
    rules = read_rules()
    try:
        stated = read_stated(pcb.resolve().parent)
        found, count = judge(legend.read_file(pcb), stated, rules, read_symbols(pcb.resolve().parent))
    except (ValueError, OSError) as exc:
        print(f"access: refused: {exc}")
        return 2
    for f in found:
        print(f.line)
    fails = sum(f.status == "fail" for f in found)
    red = bool(fails) or (args.strict and bool(found))
    said = f"{count} user parts, {fails} fail, {len(found) - fails} not judged"
    print(f"ACCESS {'RED' if red else 'HELD'}: {said}")
    return 1 if red else 0


if __name__ == "__main__":
    sys.exit(main())
