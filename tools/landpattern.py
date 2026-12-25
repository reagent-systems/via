#!/usr/bin/env python3
"""landpattern - every part's pads against its maker's package drawing (the check `footprint-drawing`).

The DRC gate asks it 3 things of each footprint with 2 numbered pads or more:

    the part     The part number (parts.csv beside the project, else parts/catalog.csv of a folder above,
                 else the footprint's MPN property, else a Value that is itself an order number) is looked
                 up in the package drawings of rules/footprint-drawing.json and of the project's own
                 library/packages/*.json. Each lead of the drawing, at its nominal size, must stand on the
                 pad of its own number as ECSS-Q-ST-70-61C, tables 10-1 to 10-10, asks of its joint, on no
                 pad of another number, with no pad left over; the whole part may be shifted and turned, never
                 mirrored. That one question holds the pad count, the pitch, the row spacing, the pad
                 size, the exposed pad, the numbering and pin 1's corner.
    the name     A footprint whose name says a package (`SOT-23-5`, `QFN-24-1EP_4x4mm_P0.5mm_EP2.1x2.1mm`)
                 is held to it: no pad more than it says, its pitch, and the drawing of that package
                 where rules/footprint-drawing.json has it. A name is no proof of the part.
    the rest     A part no drawing was found for is `not judged`: a warning, and red with --strict.

Where a footprint stands on the board, and which way it is turned, change nothing: the pads are read in
the footprint's own frame, a back footprint turned back to the frame of its library.
Standard library only; no engine.
"""

from __future__ import annotations

import csv
import json
import math
import re
import sys
from dataclasses import dataclass, field, replace
from pathlib import Path

import kicadgen
from kicadgen import atoms, child, children

# The documents this file cites, by their ids in rules/references/index.json (`workcenter references rules`).
CITES = {"ecss-q-st-70-61c": "tables 10-1 to 10-10, pages 126 to 136"}

ROOT = Path(__file__).resolve().parent.parent
RULES = ROOT / "rules" / "footprint-drawing.json"
INDEX = ROOT / "rules" / "references" / "index.json"
NAME = "footprint-drawing"
EPS = 1e-6
ROUNDING = 0.0101  # the most a pitch in KiCad 10.0.8's own library is off its name: VSON-8, 0.64 for P0.65
SHAPES = ("two", "dual", "quad", "row", "leads")
SHAPE_KEYS = {
    "two": ("length", "width", "terminal"),
    "dual": ("left", "right", "pitch", "span", "foot", "width"),
    "quad": ("count", "pitch", "span", "foot", "width"),
    "row": ("pitch", "pin"),
}
SOURCE_KEYS = ("document", "revision", "url", "sha256", "read", "second_reader")
ENTRY_KEYS = {"id", "uses", "document", "source", "page", "drawing", "style", "orders", "names", "note"}
ENTRY_KEYS |= {"under", "land", "generic", "pins", *SHAPES}
HOLE = "through-hole"  # the style of a pin that stands in its pad's hole; every other lies on its pad
NO_SHEET = re.compile(r"no datasheet: \S.*")
SKILL = "the ratings skill, A package drawing"


class Refusal(ValueError):
    """A file that is not as the check reads it, in 1 line."""


@dataclass(frozen=True)
class Rect:
    x1: float
    y1: float
    x2: float
    y2: float

    @property
    def mid(self) -> tuple[float, float]:
        return (self.x1 + self.x2) / 2, (self.y1 + self.y2) / 2

    @property
    def size(self) -> tuple[float, float]:
        return self.x2 - self.x1, self.y2 - self.y1

    def moved(self, dx: float, dy: float) -> Rect:
        return Rect(self.x1 + dx, self.y1 + dy, self.x2 + dx, self.y2 + dy)

    def meets(self, other: Rect, by: float = EPS) -> bool:
        return (
            min(self.x2, other.x2) - max(self.x1, other.x1) > by
            and min(self.y2, other.y2) - max(self.y1, other.y1) > by
        )

    def hull(self, other: Rect) -> Rect:
        return Rect(
            min(self.x1, other.x1), min(self.y1, other.y1), max(self.x2, other.x2), max(self.y2, other.y2)
        )


def rect(x: float, y: float, w: float, h: float) -> Rect:
    return Rect(x - w / 2, y - h / 2, x + w / 2, y + h / 2)


@dataclass(frozen=True)
class Lead:
    number: str
    box: Rect
    out: tuple[int, int]  # away from the body, along the lead; (0, 0) for a pad under the body
    # The pad this lead asks past its own edges, in mm: at each side, at the toe, at the heel. Under 0:
    # so much of the lead may hang over.
    need: tuple[float, float, float] = (0.0, 0.0, 0.0)

    def turned(self, quarter: int) -> Lead:
        """Turned by quarters of a circle about the drawing's middle."""
        b, (ox, oy) = self.box, self.out
        for _ in range(quarter):
            b = Rect(-b.y2, b.x1, -b.y1, b.x2)
            ox, oy = -oy, ox
        return Lead(self.number, b, (ox, oy), self.need)

    def mirrored(self) -> Lead:
        b = self.box
        return Lead(self.number, Rect(-b.x2, b.y1, -b.x1, b.y2), (-self.out[0], self.out[1]), self.need)


@dataclass
class Package:
    id: str
    drawing: str
    page: object
    style: str
    document: str  # as a line names it: its number and page
    orders: list[str]
    names: list[str]
    leads: list[Lead] = field(default_factory=list)
    land: dict | None = None
    unread: str = ""  # the file, for a project's drawing no second reader has read
    generic: bool = False  # a chip or a header: the package is its size
    row: tuple[float, float, int] | None = None  # a header of any length: pitch, pin and rows

    @property
    def cite(self) -> str:
        return f"{self.drawing} ({self.document}, page {self.page})"


@dataclass
class Pad:
    number: str
    box: Rect
    hole: Rect | None  # the drilled hole a pin stands in


@dataclass
class Footprint:
    ref: str
    value: str
    name: str
    mpn: str
    attrs: set[str]
    at: tuple[float, float]
    side: str  # F or B
    pads: list[Pad]
    odd: str = ""  # why the pads cannot be compared
    pasted: bool = False  # solder paste is printed on a pad: a part is put there

    @property
    def numbers(self) -> list[str]:
        return sorted({p.number for p in self.pads}, key=natural)


def natural(text: str) -> list:
    return [(0, int(t), "") if t.isdigit() else (1, 0, t) for t in re.findall(r"\d+|\D+", text)]


# ---------------------------------------------------------------- the drawings


def middle(where: str, value: object) -> float:
    """A dimension's nominal: the number, or the middle of [least, greatest]."""
    pair = value if isinstance(value, list) else [value, value]
    ok = len(pair) == 2 and all(isinstance(v, (int, float)) and not isinstance(v, bool) for v in pair)
    if not ok or not 0 < pair[0] <= pair[1]:
        raise Refusal(f"{where}: {value!r} is not a dimension: a number of mm above 0, or [least, greatest]")
    return (pair[0] + pair[1]) / 2


def _pair(where: str, value: object, positive: bool = False) -> tuple[float, float]:
    ok = isinstance(value, list) and len(value) == 2
    ok = ok and all(isinstance(v, (int, float)) and not isinstance(v, bool) for v in value)
    if not ok or (positive and min(value) <= 0):
        raise Refusal(f"{where}: {value!r} is not 2 numbers of mm")
    return float(value[0]), float(value[1])


def _row(numbers: list, pitch: float, x: float, foot: float, width: float, out: int) -> list[Lead]:
    top = -(len(numbers) - 1) / 2 * pitch
    return [
        Lead(str(n), rect(x, top + i * pitch, foot, width), (out, 0))
        for i, n in enumerate(numbers)
        if n is not None
    ]


def leads_of(where: str, entry: dict) -> list[Lead]:
    shapes = [k for k in SHAPES if k in entry]
    if len(shapes) != 1:
        raise Refusal(f"{where}: a package holds 1 of {', '.join(SHAPES)}, and this one {len(shapes)}")
    shape, d = shapes[0], entry[shapes[0]]
    at = f"{where}: {shape}"
    out: list[Lead] = []
    if shape == "leads":
        if not isinstance(d, list) or not d:
            raise Refusal(f"{at}: a list of leads is asked")
        for n, lead in enumerate(d):
            here = f"{at}[{n}]"
            if not isinstance(lead, dict) or set(lead) != {"number", "at", "size", "out"}:
                raise Refusal(f"{here}: a lead holds number, at, size and out")
            if lead["out"] not in ([1, 0], [-1, 0], [0, 1], [0, -1]):
                raise Refusal(f"{here}: out is [1, 0], [-1, 0], [0, 1] or [0, -1], away from the body")
            box = rect(*_pair(here, lead["at"]), *_pair(here, lead["size"], positive=True))
            out.append(Lead(str(lead["number"]), box, tuple(lead["out"])))
    else:
        asked = set(SHAPE_KEYS[shape])
        if isinstance(d, dict) and shape == "two":
            asked -= {"terminal"} - set(d)  # a page that gives none: the 2 ends of the body alone are held
        if isinstance(d, dict) and shape == "row" and d.get("rows") == 2:
            asked |= {"rows"}
        if not isinstance(d, dict) or set(d) != asked:
            raise Refusal(f"{at} holds {', '.join(SHAPE_KEYS[shape])}, and nothing else")
        mm = {k: middle(f"{at}.{k}", v) for k, v in d.items() if k not in ("left", "right", "count", "rows")}
        if shape == "row":
            return []  # as many as the part's number or the footprint's name says: row_leads
        if shape == "two":
            mm.setdefault("terminal", 1e-3)
            x = (mm["length"] - mm["terminal"]) / 2
            out += _row(["1"], 1, -x, mm["terminal"], mm["width"], -1)
            out += _row(["2"], 1, x, mm["terminal"], mm["width"], 1)
        else:
            x = (mm["span"] - mm["foot"]) / 2
            if shape == "dual":
                for key in ("left", "right"):
                    if not isinstance(d[key], list) or not any(d[key]):
                        raise Refusal(f"{at}.{key}: the lead numbers from the top down, null for a gap")
                if len(d["left"]) != len(d["right"]):
                    raise Refusal(f"{at}: left and right are lists of 1 length: null stands for a gap")
                out += _row(d["left"], mm["pitch"], -x, mm["foot"], mm["width"], -1)
                out += _row(d["right"], mm["pitch"], x, mm["foot"], mm["width"], 1)
            else:
                count = d["count"]
                if not isinstance(count, int) or count < 4 or count % 4:
                    raise Refusal(f"{at}.count: a whole number, 4 sides alike")
                side = count // 4
                down = [Lead(str(i + 1), lead.box, lead.out) for i, lead in enumerate(
                    _row(list(range(side)), mm["pitch"], -x, mm["foot"], mm["width"], -1))]  # fmt: skip
                for q in range(4):  # on round the part against the clock, seen from its side
                    for lead in down:
                        turned = lead.turned((4 - q) % 4)
                        out.append(Lead(str(int(lead.number) + q * side), turned.box, turned.out))
    for n, pad in enumerate(entry.get("under", [])):
        here = f"{where}: under[{n}]"
        if not isinstance(pad, dict) or not {"number", "size"} <= set(pad) <= {"number", "size", "at"}:
            raise Refusal(f"{here}: a pad under the body holds number and size, and may hold at")
        box = rect(*_pair(here, pad.get("at", [0, 0])), *_pair(here, pad["size"], positive=True))
        out.append(Lead(str(pad["number"]), box, (0, 0)))
    return out


def row_leads(row: tuple[float, float, int], count: int) -> list[Lead]:
    """A header of `count` pins a row: 1 row, or 2 with pin 2 across from pin 1, as its sheet and KiCad
    number them."""
    pitch, pin, rows = row
    return [
        Lead(str(i * rows + k + 1), rect(k * pitch, i * pitch, pin, pin), (0, 1))
        for i in range(count)
        for k in range(rows)
    ]


def _land(where: str, land: object) -> dict:
    keys = {"page", "pads"}
    if not isinstance(land, dict) or not keys <= set(land) <= keys | {"tolerance"} or not land["pads"]:
        raise Refusal(
            f"{where}: land holds page and pads, and tolerance (mm) where the maker's drawing states one"
        )
    if "tolerance" in land:
        middle(f"{where}: land.tolerance", land["tolerance"])
    pads = []
    for n, pad in enumerate(land["pads"]):
        here = f"{where}: land.pads[{n}]"
        if not isinstance(pad, dict) or set(pad) != {"number", "at", "size"}:
            raise Refusal(f"{here}: a pad holds number, at and size")
        box = rect(*_pair(here, pad["at"]), *_pair(here, pad["size"], positive=True))
        pads.append(Lead(str(pad["number"]), box, (0, 0)))
    return {**land, "pads": pads}


def _needs(leads: list[Lead], joint: dict, land: dict | None) -> list[Lead]:
    """Each lead with the pad it asks: what the standard's joint asks, and no more than the maker's own
    land pattern gives it."""
    out = []
    for lead in leads:
        if lead.out == (0, 0):
            out.append(lead)
            continue
        length, width = lead.box.size if lead.out[0] else lead.box.size[::-1]
        heel = joint["heel_w"] * width if "heel_w" in joint else -(1 - joint["contact_t"]) * length
        need = (-joint["side_w"] * width, joint["toe_mm"], heel)
        for pad in land["pads"] if land else []:
            if pad.number == lead.number and pad.box.meets(lead.box):
                a, b = lead.box, pad.box
                left, up, right, down = a.x1 - b.x1, a.y1 - b.y1, b.x2 - a.x2, b.y2 - a.y2
                toe, heel_, one, two = {
                    (1, 0): (right, left, up, down),
                    (-1, 0): (left, right, up, down),
                    (0, 1): (down, up, left, right),
                    (0, -1): (up, down, left, right),
                }[lead.out]
                need = (min(need[0], one, two), min(need[1], toe), min(need[2], heel_))
        out.append(Lead(lead.number, lead.box, lead.out, need))
    return out


def _json(path: Path) -> dict:
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        raise Refusal(f"{path.name}: not read as JSON ({exc})") from None
    if not isinstance(data, dict):
        raise Refusal(f"{path.name}: an object is asked")
    return data


def _package(where: str, entry: dict, styles: dict, document: str) -> Package:
    if entry.get("style") not in (*styles, HOLE):
        raise Refusal(f"{where}: style is 1 of {', '.join((*styles, HOLE))}, not {entry.get('style')!r}")
    if not isinstance(entry.get("page"), (int, list)) or not entry.get("drawing"):
        raise Refusal(f"{where}: page, the drawing's page, and drawing, the drawing's name, are asked")
    land = _land(where, entry["land"]) if "land" in entry else None
    if (entry["style"] == HOLE) != ("row" in entry):
        raise Refusal(f"{where}: style {HOLE} goes with row, and row with it")
    return Package(
        str(entry["id"]),
        str(entry["drawing"]),
        entry["page"],
        entry["style"],
        document,
        _patterns(where, entry, "orders"),
        _patterns(where, entry, "names"),
        _needs(leads_of(where, entry), styles.get(entry["style"], {}), land),
        land,
        generic=bool(entry.get("generic")),
        row=_row_of(where, entry["row"]) if "row" in entry else None,
    )


def _row_of(where: str, row: dict) -> tuple[float, float, int]:
    return middle(where, row["pitch"]), middle(where, row["pin"]), row.get("rows", 1)


def _patterns(where: str, entry: dict, key: str) -> list[str]:
    value = entry.get(key, [])
    if not isinstance(value, list) or not all(
        isinstance(v, str) and len(re.sub(r"[*?\[\]]", "", v)) > 3 for v in value
    ):
        raise Refusal(f"{where}: {key} is a list of texts, each of more than 3 characters besides * ? [ ]")
    return value


def read_rules(path: Path = RULES, index: Path = INDEX) -> tuple[dict, list[Package]]:
    """Via's own file: (the joints, the packages), each document named by its id in the index."""
    data = _json(path)
    docs = {d["id"]: d for d in _json(index)["documents"]}
    packages = []
    for entry in data["packages"]:
        where = f"{path.name}: {entry.get('id')}"
        if set(entry) - ENTRY_KEYS:
            raise Refusal(f"{where}: no key {', '.join(sorted(set(entry) - ENTRY_KEYS))}")
        doc = docs[entry["document"]]
        number = doc.get("number") or doc["title"]
        packages.append(_package(where, entry, data["joints"]["styles"], f"{doc['maker']} {number}"))
    joints = data["joints"]
    joints["label"] = docs[joints["document"]]["number"]
    return joints, packages


def _source(where: str, source: object, uses: bool) -> dict:
    """The entry's document. A part that has none says `no datasheet: <why>`, as its facts do, and may
    then use a drawing Via holds, never one of its own."""
    if uses and isinstance(source, dict) and NO_SHEET.fullmatch(str(source.get("document"))):
        return {"revision": "", "second_reader": "", **source, "none": True}
    if not isinstance(source, dict) or set(source) != set(SOURCE_KEYS):
        raise Refusal(f"{where}: source holds {', '.join(SOURCE_KEYS)}")
    if not re.fullmatch(r"https?://[^\s/]+/\S*", str(source["url"])):
        raise Refusal(f"{where}: source.url: a whole URL is asked")
    if not re.fullmatch(r"[0-9a-fA-F]{64}", str(source["sha256"])):
        raise Refusal(f"{where}: source.sha256: 64 hex digits are asked")
    for key, words in (("read", ()), ("second_reader", ("no",))):
        if source[key] not in words and not re.fullmatch(r"\d{4}-\d\d-\d\d", str(source[key])):
            raise Refusal(f"{where}: source.{key}: a date is asked, as 2026-12-24")
    return source


def find_packages(start: Path) -> Path | None:
    """The nearest library/packages at or above a folder."""
    return next((d for f in (start, *start.parents) if (d := f / "library" / "packages").is_dir()), None)


def read_own(folder: Path, joints: dict, shipped: list[Package]) -> list[Package]:
    """The project's own drawings: each file 1 entry, or `packages`, a list. An entry holds a drawing, or
    `uses`, the id of one of Via's, for a part whose datasheet names that drawing."""
    known = {p.id: p for p in shipped}
    out = []
    for path in sorted(folder.glob("*.json")):
        data = _json(path)
        for n, entry in enumerate(data["packages"] if "packages" in data else [data]):
            if not isinstance(entry, dict):
                raise Refusal(f"{path.name}: packages[{n}]: an object is asked")
            where = f"{path.name}: {entry.get('id') or entry.get('uses') or f'packages[{n}]'}"
            strange = set(entry) - (ENTRY_KEYS - {"document"})
            if strange:
                raise Refusal(f"{where}: no key {', '.join(sorted(strange))}")
            source = _source(where, entry.get("source"), "uses" in entry)
            label = f"{source['document']}, {source['revision']}"
            if "uses" in entry:
                base = known.get(entry["uses"])
                if base is None:
                    raise Refusal(f"{where}: uses names no package of {RULES.name}: {', '.join(known)}")
                if any(k in entry for k in (*SHAPES, "style", "under", "land")) or not (
                    "page" in entry or "none" in source
                ):
                    raise Refusal(f"{where}: an entry with uses holds orders, source and page, no drawing")
                own = replace(base, orders=_patterns(where, entry, "orders"), names=[])
                pins = entry.get("pins")
                if (base.row is None) == (pins is not None) or not isinstance(pins, (int, type(None))):
                    raise Refusal(f"{where}: pins, a row's count of pins, goes with a header's drawing alone")
                if pins:
                    own = replace(own, row=None, leads=row_leads(base.row, pins))
                if "none" not in source:
                    own.document = f"{base.document}; {label}, page {entry['page']}, names it; the drawing"
            else:
                own = _package(where, {"id": path.stem, **entry}, joints["styles"], label)
            if not own.orders:
                raise Refusal(f"{where}: orders, the part numbers the drawing is for, are asked")
            if source["second_reader"] == "no":
                own.unread = path.name
            out.append(own)
    return out


# ---------------------------------------------------------------- the board


def _num(node, i: int, default: float = 0.0) -> float:
    try:
        return float(node[i])
    except (IndexError, TypeError, ValueError):
        return default


def _custom(pad) -> Rect | None:
    """The box of a custom pad's own polygons, in the pad's frame."""
    shape = child(pad, "primitives")
    points = [
        (_num(xy, 1), _num(xy, 2))
        for poly in (children(shape, "gr_poly") if shape else [])
        for xy in children(child(poly, "pts") or [], "xy")
    ]
    if not points:
        return None
    xs, ys = [p[0] for p in points], [p[1] for p in points]
    return Rect(min(xs), min(ys), max(xs), max(ys))


def read_footprint(fp) -> Footprint:
    props = {str(p[1]): str(p[2]) for p in children(fp, "property") if len(p) > 2}
    for text in children(fp, "fp_text"):  # the older form of the 2
        if len(text) > 2 and str(text[1]) in ("reference", "value"):
            props.setdefault(str(text[1]).capitalize(), str(text[2]))
    at = child(fp, "at") or ["at", "0", "0"]
    turn = _num(at, 3)
    side = str((child(fp, "layer") or ["layer", "F.Cu"])[1])[0]
    attr = child(fp, "attr")
    out = Footprint(
        props.get("Reference", "?"),
        props.get("Value", ""),
        str(fp[1]) if len(fp) > 1 and isinstance(fp[1], str) else "",
        props.get("MPN", "").strip(),
        {str(a) for a in atoms(attr)} if attr else set(),
        (_num(at, 1), _num(at, 2)),
        side,
        [],
    )
    boxes: dict[tuple[str, Rect | None], list[Rect]] = {}
    for pad in children(fp, "pad"):
        number = str(pad[1]).strip()
        layers = {str(a) for a in atoms(child(pad, "layers") or [])}
        # A lead is soldered on the footprint's own side: copper there, and the mask open over it.
        copper = layers & {f"{side}.Cu", "*.Cu", "F&B.Cu"}
        mask = layers & {f"{side}.Mask", "*.Mask", "F&B.Mask"}
        out.pasted |= bool(layers & {f"{side}.Paste", "*.Paste", "F&B.Paste"})
        if not number or not copper or not mask or str(pad[2]) == "np_thru_hole":
            continue
        place, size = child(pad, "at") or [], child(pad, "size") or []
        angle = (_num(place, 3) - turn) % 180
        x, y, w, h = _num(place, 1), _num(place, 2), _num(size, 1), _num(size, 2)
        box = rect(0, 0, w, h)
        if str(pad[3]) == "custom" and (own := _custom(pad)):
            box = box.hull(own)
        if min(angle % 90, 90 - angle % 90) > 0.01:
            out.odd = f"pad {number} is turned by {angle:g} degrees"
        quarter = round(((_num(place, 3) - turn) % 360) / 90) % 4
        for _ in range((4 - quarter) % 4):  # KiCad turns against the clock, y down
            box = Rect(-box.y2, box.x1, -box.y1, box.x2)
        box = box.moved(x, y)
        hole = None
        drill = [v for v in (child(pad, "drill") or [])[1:] if not isinstance(v, list)]
        if str(pad[2]) == "thru_hole" and drill:
            bores = [float(v) for v in drill if str(v) != "oval"]
            across = (bores[0], bores[-1])[:: -1 if quarter % 2 else 1]
            off = child(child(pad, "drill"), "offset")  # the pad's copper, off the hole
            hole = rect(x, y, *across)
            if off:
                turned = Lead("", rect(_num(off, 1), _num(off, 2), 0, 0), (0, 0)).turned((4 - quarter) % 4)
                box = box.moved(*turned.box.mid)
        if side == "B":  # a back footprint's pads are kept as seen through the board
            box = Rect(box.x1, -box.y2, box.x2, -box.y1)
            hole = hole and Rect(hole.x1, -hole.y2, hole.x2, -hole.y1)
        boxes.setdefault((number, hole), []).append(box)
    for (number, hole), rects in boxes.items():
        while rects:  # 1 pad drawn in pieces that touch is 1 pad
            box, rest = rects[0], rects[1:]
            touching = [r for r in rest if box.meets(r, -EPS)]
            if touching:
                for r in touching:
                    box = box.hull(r)
                rects = [box, *(r for r in rest if r not in touching)]
            else:
                out.pads.append(Pad(number, box, hole))
                rects = rest
    return out


MARK_RE = re.compile(r'"(?:[^"\\]|\\.)*"|[()]', re.S)


def read_board(path: Path) -> list[Footprint]:
    """The board's footprints. Its other nodes, the zones' fills of many MB among them, are passed over."""
    text = path.read_text(encoding="utf-8")
    out, depth, start = [], 0, -1
    for m in MARK_RE.finditer(text):
        if m.group() == "(":
            depth += 1
            if depth == 2 and re.compile(r"\(\s*footprint\s").match(text, m.start()):
                start = m.start()
        elif m.group() == ")":
            depth -= 1
            if depth == 1 and start >= 0:
                out.append(read_footprint(kicadgen.parse(text[start : m.end()])))
                start = -1
    if depth or not text.lstrip().startswith("(kicad_pcb"):
        raise Refusal(f"{path.name}: not a whole .kicad_pcb")
    return out


# ---------------------------------------------------------------- 1 package on 1 footprint


@dataclass
class Fit:
    short: float  # by how many mm the worst lead misses its place; 0 when the part fits
    why: str
    joint: bool = False  # it misses a number of the standard's joint, and not the drawing alone


def _limits(lead: Lead, pad: Rect) -> list[tuple[int, float, float, str, str]]:
    """How far this lead lets the part move: (axis, least, greatest, what stops it at the least, at the
    greatest). The least above the greatest: the pad is too small for the lead wherever the part stands."""
    if lead.out == (0, 0):
        return []
    along = 0 if lead.out[0] else 1
    across = 1 - along
    lo, hi = (lead.box.x1, lead.box.y1), (lead.box.x2, lead.box.y2)
    plo, phi = (pad.x1, pad.y1), (pad.x2, pad.y2)
    side, toe, heel = lead.need
    outward = lead.out[along] > 0
    first, last = (heel, toe) if outward else (toe, heel)
    ends = ("heel", "toe") if outward else ("toe", "heel")
    return [
        (along, plo[along] + first - lo[along], phi[along] - last - hi[along], *ends),
        (across, plo[across] + side - lo[across], phi[across] - side - hi[across], "side", "side"),
    ]


def _says(lead: Lead, end: str) -> str:
    need = dict(zip(("side", "toe", "heel"), lead.need, strict=True))[end]
    if need > EPS:
        return f"{need:.3g} mm of pad past a lead's {end} at the least"
    return f"at most {-need:.3g} mm of a lead's {end} off its pad" if need < -EPS else f"no {end} off its pad"


def _centre(at: list[tuple[float, float]], k: int) -> float:
    return (min(m[k] for m in at) + max(m[k] for m in at)) / 2


def _pads_of(fp: Footprint, leads: list[Lead]) -> dict[int, Rect] | None:
    """Each lead's pad: the one of its number, and with several the nearest one once the 2 are centred."""
    mids = {}
    for number in {lead.number for lead in leads}:
        mine = [p.box.mid for p in fp.pads if p.number == number]
        if not mine:
            return None
        mids[number] = mine
    theirs = [lead.box.mid for lead in leads]
    ours = [m for mine in mids.values() for m in mine]
    dx, dy = (_centre(ours, k) - _centre(theirs, k) for k in (0, 1))
    out = {}
    for i, lead in enumerate(leads):
        x, y = lead.box.mid
        near = lambda p, x=x, y=y: abs(p.box.mid[0] - x - dx) + abs(p.box.mid[1] - y - dy)  # noqa: E731
        out[i] = min((p for p in fp.pads if p.number == lead.number), key=near).box
    return out


def fit(fp: Footprint, leads: list[Lead]) -> Fit:
    """The part, set where it stands best, on these pads as they are turned here."""
    pads = _pads_of(fp, leads)
    if pads is None:
        return Fit(1e9, "a lead has no pad")
    shift, short, why = [0.0, 0.0], 0.0, ""
    for axis in (0, 1):
        limits = [
            (lim, leads[i]) for i, box in pads.items() for lim in _limits(leads[i], box) if lim[0] == axis
        ]
        if not limits:
            continue
        (_, least, _, low, _), a = max(limits, key=lambda e: round(e[0][1], 6))
        (_, _, most, _, high), b = min(limits, key=lambda e: round(e[0][2], 6))
        shift[axis] = (least + most) / 2
        if least - most > EPS and least - most > short:
            short = least - most
            told = [(f"lead {lead.number}'s {end}", _says(lead, end)) for lead, end in ((a, low), (b, high))]
            if a.number == b.number:
                pad = next(p.box for p in fp.pads if p.number == a.number)
                why = (
                    f"pad {a.number} ({pad.size[0]:.3g} x {pad.size[1]:.3g} mm) is {short:.3g} mm too small "
                    f"for its lead of {a.box.size[0]:.3g} x {a.box.size[1]:.3g} mm: {told[0][1]}"
                )
            else:
                apart = abs(a.box.mid[axis] - b.box.mid[axis])
                have = abs(pads[leads.index(a)].mid[axis] - pads[leads.index(b)].mid[axis])
                why = (
                    f"pads {a.number} and {b.number} are {have:.3g} mm apart in {'xy'[axis]}, centre to "
                    f"centre, and the leads {apart:.3g} mm: with 1 on its pad the other misses by "
                    f"{short:.3g} mm "
                    f"({told[0][0]} and {told[1][0]}; {'; '.join(dict.fromkeys(t[1] for t in told))})"
                )
    if short:
        return Fit(short, why, joint=True)
    for lead in leads:
        stands = lead.box.moved(*shift)
        for pad in fp.pads:
            if pad.number != lead.number and stands.meets(pad.box):
                name = (
                    f"lead {lead.number}" if lead.out != (0, 0) else f"the pad {lead.number} under the body"
                )
                over = min(
                    min(stands.x2, pad.box.x2) - max(stands.x1, pad.box.x1),
                    min(stands.y2, pad.box.y2) - max(stands.y1, pad.box.y1),
                )
                return Fit(over, f"{name} stands {over:.3g} mm over pad {pad.number} too, and shorts the 2")
        if lead.out == (0, 0) and not any(
            p.number == lead.number and stands.meets(p.box) and _inside(stands.mid, p.box) for p in fp.pads
        ):
            return Fit(min(stands.size), f"the pad {lead.number} under the body does not stand on its pad")
    return Fit(0.0, "")


def _inside(p: tuple[float, float], box: Rect) -> bool:
    return box.x1 <= p[0] <= box.x2 and box.y1 <= p[1] <= box.y2


def _fit_land(fp: Footprint, lands: list[Lead], tolerance: float) -> Fit:
    pads = _pads_of(fp, lands)
    if pads is None:
        return Fit(1e9, "a land has no pad")
    for axis in (0, 1):
        edges = []
        for i, pad in pads.items():
            b = lands[i].box
            for mine, its in (((pad.x1, pad.y1), (b.x1, b.y1)), ((pad.x2, pad.y2), (b.x2, b.y2))):
                edges.append((mine[axis] - its[axis], lands[i].number))
        low, high = min(edges), max(edges)
        if high[0] - low[0] > 2 * tolerance + EPS:
            off = (high[0] - low[0]) / 2
            return Fit(
                off,
                f"an edge of pad {low[1]} or pad {high[1]} is {off:.3g} mm off the maker's land pattern in "
                f"{'xy'[axis]}, and its drawing takes {tolerance:g} mm",
            )
    return Fit(0.0, "")


def _holes(fp: Footprint, package: Package) -> str:
    """A header's pins, each through the hole of the pad of its number: the pin and its hole as circles."""
    pin = package.leads[0].box.size[0]
    across = pin * math.sqrt(2)  # a square pin, corner to corner
    holes = {p.number: p.hole for p in fp.pads if p.hole}
    for lead in package.leads:
        hole = holes.get(lead.number)
        if hole is None:
            return f"pad {lead.number} has no hole, and the part has a pin of {pin:g} mm there"
        if min(hole.size) < across - EPS:
            return (
                f"the hole of pad {lead.number} is {min(hole.size):.3g} mm, and the square pin of {pin:g} mm "
                f"is {across:.3g} mm from corner to corner"
            )
    slack = min(min(h.size) for h in holes.values()) - across
    spots = [h.mid for h in holes.values()]
    off = []
    for q in range(4):  # a header's drawing numbers no pin: any numbering that stands in the holes is right
        pins = [lead.turned(q).box.mid for lead in package.leads]
        dx, dy = (_centre(spots, k) - _centre(pins, k) for k in (0, 1))
        near = [min(spots, key=lambda s, p=p: math.dist(s, (p[0] + dx, p[1] + dy))) for p in pins]
        gaps = [[s[k] - p[k] for s, p in zip(near, pins, strict=True)] for k in (0, 1)]
        off.append(max(max(g) - min(g) for g in gaps) if len(set(near)) == len(pins) else math.inf)
        if off[-1] <= slack + EPS:
            return ""
    long = lambda at: max((math.dist(a, b) for a in at for b in at), default=0.0)  # noqa: E731
    pins = [lead.box.mid for lead in package.leads]
    return (
        f"its outer holes are {long(spots):.4g} mm apart and the outer pins {long(pins):.4g} mm, and a "
        f"pin has {slack:.3g} mm of room in its hole"
    )


def judge(fp: Footprint, package: Package, joints: dict) -> str:
    """'' when the footprint takes this package, else what is wrong, in words that name pads and mm."""
    want = sorted({lead.number for lead in package.leads}, key=natural)
    have = fp.numbers
    missing = [n for n in want if n not in have]
    # A pad that holds a connector's shell or a part down is named, not numbered: MP, SH, H1.
    left = [n for n in have if n not in want and n[0].isdigit()]
    if missing or left:
        words = f"the package has {len(want)} terminals and the footprint {len(have)} pads"
        if missing:
            words += f"; no pad to solder terminal{'s' * (len(missing) > 1)} {_some(missing)} to"
        if left:
            words += f"; no terminal for pad{'s' * (len(left) > 1)} {_some(left)}"
        return words
    if package.style == HOLE:
        return _holes(fp, package)
    joint = joints["styles"][package.style]
    turned = [[lead.turned(q) for lead in package.leads] for q in range(4)]
    best = min((fit(fp, leads) for leads in turned), key=lambda f: f.short)
    if best.short:
        flipped = [lead.mirrored() for lead in package.leads]
        if any(fit(fp, [lead.turned(q) for lead in flipped]).short == 0 for q in range(4)):
            return "the pads are numbered the other way round: the footprint is the package seen from below"
        plain = [Lead("", lead.box, lead.out, lead.need) for lead in package.leads]
        same = Footprint(**{**fp.__dict__, "pads": [Pad("", p.box, p.hole) for p in fp.pads]})
        order = _order(fp, package)
        if (
            order
            and len(fp.pads) == len(plain)
            and any(fit(same, [lead.turned(q) for lead in plain]).short == 0 for q in range(4))
        ):
            return f"the pads stand where the leads do and are numbered another way: {order}"
        return best.why + (f" ({joints['label']} {joint['where']})" if best.joint else "")
    if package.land and "tolerance" in package.land:
        lands = [[lead.turned(q) for lead in package.land["pads"]] for q in range(4)]
        off = min((_fit_land(fp, land, package.land["tolerance"]) for land in lands), key=lambda f: f.short)
        if off.short:
            return f"{off.why} (page {package.land['page']})"
    return ""


def _order(fp: Footprint, package: Package) -> str:
    """The numbers round the part, from the first, on the drawing and on the board; '' for the same."""

    def round_it(items: list[tuple[str, tuple[float, float]]]) -> list[str]:
        cx = sum(m[0] for _, m in items) / len(items)
        cy = sum(m[1] for _, m in items) / len(items)
        names = [n for n, m in sorted(items, key=lambda i: -math.atan2(i[1][1] - cy, i[1][0] - cx))]
        first = names.index(min(names, key=natural))
        return names[first:] + names[:first]

    drawn = round_it([(lead.number, lead.box.mid) for lead in package.leads if lead.out != (0, 0)])
    under = {lead.number for lead in package.leads if lead.out == (0, 0)}
    board = round_it([(p.number, p.box.mid) for p in fp.pads if p.number not in under])
    if board == drawn:
        return ""
    at = max(0, next(i for i, (a, b) in enumerate(zip(board, drawn, strict=False)) if a != b) - 1)
    said = [" ".join(names[at : at + 6]) for names in (board, drawn)]
    return f"against the clock from above, {said[0]} on the board and {said[1]} on the drawing"


def _some(items: list[str], most: int = 6) -> str:
    return ", ".join(items[:most]) + (f" and {len(items) - most} more" if len(items) > most else "")


# ---------------------------------------------------------------- what a footprint's name says

# The names KiCad's library gives its IC packages: `SOT-23-5`, and family, count, exposed pad, body and
# pitch, `VQFN-24-1EP_4x4mm_P0.5mm`. A name of another form says nothing here.
SOT_RE = re.compile(r"T?SOT-23-([56])(?:_HandSoldering)?")
IC_RE = re.compile(
    r"(?:[A-Za-z]+_\w+?_)?(?:[A-Z]{0,3}(?:QFN|DFN|SON|QFP)|(?:H|HT|HV|T|V|M|S|Q|TS)?S?SOP|SOIC)-(\d+)W?(-1EP)?"
    r"_[\d.]+x[\d.]+mm_P([\d.]+)mm(?=_|$)(?!.*(?:Stagger|SlugUp))"
)


def is_package(name: str) -> bool:
    bare = name.split(":")[-1]
    return bool(SOT_RE.fullmatch(bare) or IC_RE.match(bare))


def says(fp: Footprint) -> str:
    """'' when the pads are what the footprint's own name says, else what differs."""
    name = fp.name.split(":")[-1]
    sot, ic = SOT_RE.fullmatch(name), IC_RE.match(name)
    if not sot and not ic:
        return ""
    m = sot or ic
    asked, exposed = int(m.group(1)), bool(ic and ic.group(2))
    have = [n for n in fp.numbers if n.isdigit()]
    if len(have) > asked + exposed:
        return f"its name says {asked} pads{' and an exposed one' if exposed else ''}, and it has {len(have)}"
    pitch = float(ic.group(3)) if ic else 0.95  # SOT-23-5 and -6: the drawings DBV0005A and DBV0006A
    mids = [(p.box.mid, p.number) for p in fp.pads if p.number.isdigit() and int(p.number) <= asked]
    gaps = {
        round(abs(a[k] - b[k]), 4)
        for i, (a, na) in enumerate(mids)
        for b, nb in mids[i + 1 :]
        for k in (0, 1)
        if na != nb and abs(a[k] - b[k]) > ROUNDING
    }
    if len(have) > 3 and gaps and not any(abs(g - pitch) < ROUNDING for g in gaps):
        return (
            f"its name says a pitch of {pitch:g} mm, and no 2 of its pads are that far apart: the "
            f"nearest are {min(gaps):.3g} mm"
        )
    return ""


# ---------------------------------------------------------------- the gate


def parts_file(project_dir: Path) -> Path | None:
    """parts.csv beside the board, else the parts/catalog.csv of a folder above, inside the repository."""
    if (project_dir / "parts.csv").is_file():
        return project_dir / "parts.csv"
    for folder in (project_dir, *project_dir.parents):
        if (folder / "parts" / "catalog.csv").is_file():
            return folder / "parts" / "catalog.csv"
        if (folder / ".git").exists():
            break
    return None


def read_parts(path: Path | None) -> dict[tuple[str, str], tuple[str, bool]]:
    """(Value, Footprint) -> (the part number, whether it is bought). The first row holds, as for
    `ratings`; Supplier `none` marks copper, nothing to buy."""
    out: dict = {}
    if path is None:
        return out
    try:
        with path.open(encoding="utf-8", newline="") as fh:
            for row in csv.DictReader(fh):
                get = lambda k, row=row: (row.get(k) or "").strip()  # noqa: E731
                if get("Footprint"):
                    out.setdefault(
                        (get("Value"), get("Footprint")), (get("MPN"), get("Supplier").lower() != "none")
                    )
    except (OSError, UnicodeDecodeError, csv.Error) as exc:
        raise Refusal(f"{path.name}: not read ({exc})") from None
    return out


def _count(pattern: str, text: str) -> int | None:
    """Whether the text is the pattern: the count of pins where the pattern holds #, else 0; None for no."""
    words = re.escape(pattern).replace(r"\*", ".*").replace(r"\?", ".").replace(r"\#", r"(\d+)")
    m = re.fullmatch(words, text, re.I)
    return None if m is None else int(m.group(1)) if m.groups() else 0


def _taken(package: Package, patterns: list[str], text: str) -> Package | None:
    for pattern in patterns:
        count = _count(pattern, text)
        if count is None:
            continue
        if package.row and count:
            return replace(package, leads=row_leads(package.row, count))
        if not package.row:
            return package
    return None


def ordered(packages: list[Package], mpn: str) -> list[Package]:
    """The drawings of a part number."""
    return [p for package in packages if mpn and (p := _taken(package, package.orders, mpn))]


def named(packages: list[Package], name: str) -> list[Package]:
    """The drawings a footprint's name says it is for, in KiCad's library or in one of another name."""
    bare = name.split(":")[-1]
    return [
        p for package in packages if (p := _taken(package, [n.split(":")[-1] for n in package.names], bare))
    ]


def check(fps: list[Footprint], parts: dict, packages: list[Package], joints: dict) -> dict:
    """The lines of a board: fails, not judged, and how many parts were held to their maker's drawing."""
    fails, open_, held, sized = [], {}, 0, 0
    for fp in sorted(fps, key=lambda f: natural(f.ref)):
        everything = {p.number for p in fp.pads}
        mpn, bought = parts.get((fp.value, fp.name), ("", True))
        mpn = mpn or fp.mpn
        drawn = [(mpn, p) for p in ordered(packages, mpn)]
        if fp.mpn.lower() != mpn.lower():  # the footprint names another part than the row: both are held
            drawn += [(fp.mpn, p) for p in ordered(packages, fp.mpn)]
        if not mpn:
            drawn = [(fp.value, p) for p in ordered(packages, fp.value)]
            mpn = fp.value if drawn else ""
        if len(everything) < 2 and not drawn:
            continue  # a test point, a mounting hole, a fiducial: no package stands on it
        head = f"{NAME}: {fp.ref} at ({fp.at[0]:g}, {fp.at[1]:g}) mm on {fp.side}.Cu"
        if fp.odd:
            open_.setdefault(f"{fp.odd}, and this check compares pads at right angles", []).append(fp.ref)
            continue
        if wrong := says(fp):
            fails.append(
                f"{head}: the footprint {fp.name} is not what it says: {wrong}. Take the library's own "
                "footprint of that name, or give this one the name of what it is"
            )
            continue
        bad = ""
        for number, package in drawn:
            if bad := judge(fp, package, joints):
                fails.append(
                    f"{head}: {number} does not fit the footprint {fp.name}: {bad}. The drawing: "
                    f"{package.cite}. Use the footprint drawn for {package.drawing}, or order the part in "
                    "the package this footprint is for, and generate the board again"
                )
                break
        if bad or (drawn and drawn[0][0] == mpn):  # else no drawing is of the row's own part: not judged
            held += not bad
            continue
        claimed = named(packages, fp.name)
        faults = [(p, judge(fp, p, joints)) for p in claimed]
        if faults and all(bad for _, bad in faults):
            package, bad = faults[0]
            fails.append(
                f"{head}: the footprint {fp.name} is not what it says: {bad}. The drawing: {package.cite}. "
                "Take the library's own footprint of that name, or give this one the name of what it is"
            )
            continue
        if not mpn and any(p.generic for p in claimed):
            sized += 1  # a chip or a header with no part number: its size is all there is to hold
            continue
        if not bought and not mpn and not claimed and not is_package(fp.name) and not fp.pasted:
            continue  # its row says it is copper, Supplier none, and no paste is printed for a part
        if not mpn and not bought:
            why = "its parts.csv row says copper (Supplier none), and its pads are a part's: write its MPN"
        elif not mpn and "exclude_from_bom" in fp.attrs:
            why = "out of the BOM, and nothing says it is copper: write its parts.csv row with Supplier none"
        elif not mpn:
            why = "no part number: write its row in parts.csv (Value, Footprint, MPN)"
        else:
            why = f"no package drawing of {mpn}: write library/packages/<maker>-<package>.json ({SKILL})"
        open_.setdefault(why, []).append(fp.ref)
    unjudged = [f"{NAME}: not judged: {_some(refs, 8)}: {why}" for why, refs in open_.items()]
    return {
        "fails": fails,
        "unjudged": unjudged,
        "held": held,
        "sized": sized,
        "open": sum(map(len, open_.values())),
    }


def reads(folder: Path) -> list[Path]:
    """The project's files a run reads besides the board: `check` runs DRC again when 1 of them changed."""
    parts, own = parts_file(folder), find_packages(folder)
    return ([parts] if parts else []) + (sorted(own.glob("*.json")) if own else [])


def run_board(pcb: Path, folder: Path) -> dict:
    joints, shipped = read_rules()
    own_folder = find_packages(folder)
    own = read_own(own_folder, joints, shipped) if own_folder else []
    found = check(read_board(pcb), read_parts(parts_file(folder)), [*own, *shipped], joints)
    unread = sorted({p.unread for p in own if p.unread})
    found["note"] = f", {len(unread)} drawings of the project not read a second time" if unread else ""
    return found


def summary(found: dict) -> str:
    counts = f"{found['held']} held to their part's drawing, {found['sized']} to the size their footprint "
    counts += f"names, {len(found['fails'])} fail, {found['open']} not judged"
    return f"packages: {counts}{found['note']}"


def gate(project, out, strict: bool, cli=None) -> dict:
    """The DRC gate's part: red on a part that does not fit its pads, and with --strict on one that no
    drawing could judge."""
    try:
        found = run_board(project.pcb, project.dir)
    except (ValueError, OSError, KeyError, IndexError) as exc:
        line = f"{NAME}: not run: {exc}"
        return {"red": True, "summary": "packages: not run", "failures": [line], "warnings": []}
    fails, open_ = found["fails"], found["unjudged"]
    return {
        "red": bool(fails) or (strict and bool(open_)),
        "summary": summary(found) if fails or open_ else "",
        "counts": summary(found),
        "failures": fails + (open_ if strict else []),
        "warnings": [] if strict else open_,
    }


def main(argv: list[str] | None = None) -> int:
    args = sys.argv[1:] if argv is None else argv
    if len(args) != 1:
        print("usage: landpattern.py <board.kicad_pcb>")
        return 2
    pcb = Path(args[0]).resolve()
    try:
        found = run_board(pcb, pcb.parent)
    except (ValueError, OSError) as exc:
        print(f"{NAME}: refused: {exc}")
        return 2
    print("\n".join([*found["fails"], *found["unjudged"]]))
    print(summary(found))
    return 1 if found["fails"] else 0


if __name__ == "__main__":
    sys.exit(main())
