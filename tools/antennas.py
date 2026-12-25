#!/usr/bin/env python3
"""antennas — nothing sits in an antenna's keep-out, and its feed line is what the maker asks for.

A module with an antenna on it, a chip antenna or an antenna drawn in copper works only with room round
it. This module finds the antennas on a board file and holds each to its maker's drawing:

    copper    no track, via, pad, pour or drawn copper of any layer in the area, planes included
    parts     no other part's courtyard and no hole (a screw, a pin) in it, on either side of the board
    board     where the maker says to cut the board away, no board material in it: this is the maker's
              placement at the board's edge
    pins      the module's radio pins tied as the maker says (to ground, or left open)
    feed      from a radio's antenna pin to its connector or chip antenna: joined, a track of the maker's
              impedance on the board's own stackup, and the footprints of the matching network

The areas are in rules/antennas/parts.json, each with its document. A module is known by its name and by its
land pattern: 4 pads at the maker's places. So a footprint of another library, or one renamed, is held to
the same area, turned and on either side. A footprint's own rule area (a zone in the footprint) is held
too. tools/kicadgen.py does not write a footprint's own rule areas, and its keepout() lets pours through,
so KiCad's DRC says nothing of either.

A part that carries an antenna by its name, its library or its footprint, and that no entry holds, is not
judged, which fails --strict. The project then states the area once, in antennas.json beside the board,
with its document:

    {"antennas": {"U3": {"antenna": [x1, y1, x2, y2], "clear": 15, "keeps_out": ["copper", "parts"],
                         "document": "maker, number, revision, URL", "where": "figure 7, page 21"},
                  "ANT":  {"net": "ANT", ...}},
     "no_antenna": {"U4": {"why": "...", "document": "...", "where": "..."}}}

`clear` is 1 number, or {"left": 15, "right": 15, "front": 15, "back": 0} where a side differs (a module's own
body is at the back); front is the box's y1 side. For a part, the box is in the footprint's own frame; for a
net (an antenna drawn in copper), on the board.
A statement never takes the place of an entry of parts.json, nor of the footprint's own rule area.

`gate` is the DRC gate's part (tools/workcenter). Standard library only; the impedance is
tools/xsection.py's, under Via's venv.
"""

from __future__ import annotations

import csv
import json
import math
import re
from dataclasses import dataclass, field
from pathlib import Path

import boardrules
import kicadgen
import legend
from kicadgen import atoms, child, children

PACK = Path(__file__).resolve().parent.parent / "rules" / "antennas" / "parts.json"
PROJECT_FILE = "antennas.json"
TOUCH = 0.01  # mm: copper that only touches the area's line is not in it
LAND = 0.1  # mm: how near a pad's centre stands to the maker's place for the land pattern to be the maker's
STEP = 0.25  # mm between the points at which board material is looked for
FAR = 1000.0  # mm: "out to the board's edge"
KEEPS_OUT = ("copper", "parts", "board")
SIDES = ("left", "right", "front", "back")
CROSSED_PADS = 6  # a net of more pads is a supply, not a feed: a bias inductor leads to one

# Names of modules that carry an antenna, or have a version that does, with the punctuation taken out.
RADIO_RE = re.compile(
    r"ESP32\w*(WROOM|WROVER|MINI|PICO)|ESPWROOM|^ESP(01|07|12)|^NRF24L01|MDBT\d|^BMD\d|^BL6(5\d|00)|^RN(48|41|42|24|29)"
    r"|XBEE|^NINA|^HC0[56]|^CYBLE|^SIM\d{3,4}[A-Z]*$|^RFM\d|^DWM1|^RAK\d|^BM(78|83|70|71)|^BLE1\d|^SPBTLE|^WT32|^PICOW"
    r"|^RASPBERRYPIPICO2?W|^STM32WB5M|^BG9\d|^EC2[015](A|E|G|J|$)|^SARA|^MKW\w*MODULE|^TWEL|^HTCT62|^E(18|22|32|73)(MS|2G4|400|433|868|900|915)"
)
RADIO_LIBRARIES = ("RF_Module", "RF_WiFi", "RF_GPS", "RF_GSM")
IC_LIBRARIES = ("Package_",)  # a bare chip carries no antenna: its feed is judged by its net
ANTENNA_REF_RE = re.compile(r"^(AE|ANT)\d+$")
ANTENNA_WORD_RE = re.compile(r"\bantennas?\b|\bmonopole\b|\binverted[- ]?F\b", re.IGNORECASE)
OUTSIDE_RE = re.compile(
    r"external antenna|antenna (connector|socket)|for antenna|w/o antenna|without antenna", re.I
)
COAX_RE = re.compile(
    r"U\.?FL|W\.?FL|IPEX|I-PEX|MHF|(?<!D_)\bR?P?-?SMA\b|MMCX|\bMCX\b|HIROSE_X\.FL", re.IGNORECASE
)
COAX_LIBRARY = "Connector_Coaxial"
FEED_NET_RE = re.compile(
    r"(^|[^A-Z])(ANT|RF|LNA|GNSS|GPS)(_?(IN|OUT|IO|MAIN|GNSS|GPS|WIFI|WLAN|BLE|BT|LTE|FEED|\d+))*$"
)
SERIES_LIBRARIES = ("Resistor", "Capacitor", "Inductor", "Ferrite")
SERIES_REF_RE = re.compile(r"^(R|C|L|FB|Z)\d+$")
TWICE = "say it once in antennas.json"


class Refusal(ValueError):
    """A file this module cannot take: the line names the file and the place."""


# ---------------------------------------------------------------- the documents


def _box(at: str, value) -> list[float]:
    ok = isinstance(value, list) and len(value) == 4
    ok = ok and all(
        isinstance(v, (int, float)) and not isinstance(v, bool) and math.isfinite(v) for v in value
    )
    if not ok or value[0] >= value[2] or value[1] >= value[3]:
        raise Refusal(f"{at}: [x1, y1, x2, y2] in mm is asked, x1 under x2 and y1 under y2, not {value!r}")
    return [float(v) for v in value]


def _said(at: str, value) -> str:
    if not isinstance(value, str) or not value.strip():
        raise Refusal(f"{at}: a text is asked, not {value!r}")
    return value.strip()


def read_pack(path: Path = PACK) -> dict:
    return json.loads(path.read_text(encoding="utf-8"))


def _cite(pack: dict, doc: str, where: str) -> str:
    d = pack["documents"][doc]
    name = d.get("number") or d["title"]
    revision = f", {d['revision']}" if d.get("revision") else ""
    return f"{d['maker']} {name}{revision}, {where}; {d['url']}, read {d['read']}"


def read_stated(folder: Path) -> dict:
    """The project's antennas.json, every entry checked; empty when there is none."""
    path = folder / PROJECT_FILE
    if not path.is_file():
        return {"antennas": {}, "no_antenna": {}}
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        raise Refusal(f"{PROJECT_FILE}: {exc}") from exc
    if not isinstance(data, dict) or set(data) - {"antennas", "no_antenna"}:
        raise Refusal(f"{PROJECT_FILE}: an object with `antennas`, `no_antenna` or both is asked")
    out: dict = {"antennas": {}, "no_antenna": {}}
    for part in out:
        if not isinstance(data.get(part, {}), dict):
            raise Refusal(f"{PROJECT_FILE}: {part}: an object of reference: statement is asked")
        for ref, raw in data.get(part, {}).items():
            at = f"{PROJECT_FILE}: {part}: {ref}"
            if not isinstance(raw, dict):
                raise Refusal(f"{at}: an object is asked")
            known = {"document", "where"} | (
                {"antenna", "clear", "keeps_out", "net"} if part == "antennas" else {"why"}
            )
            if set(raw) - known:
                raise Refusal(
                    f"{at}: no key {sorted(set(raw) - known)[0]!r}; the keys are {', '.join(sorted(known))}"
                )
            document = _said(f"{at}: document", raw.get("document"))
            entry = {"cite": f"{document}, {_said(f'{at}: where', raw.get('where'))}"}
            if part == "no_antenna":
                entry["why"] = _said(f"{at}: why", raw.get("why"))
            else:
                entry["antenna"] = _box(f"{at}: antenna", raw.get("antenna"))
                clear = raw.get("clear")
                sides = dict(clear) if isinstance(clear, dict) else dict.fromkeys(SIDES, clear)
                if set(sides) != set(SIDES) or any(
                    isinstance(v, bool) or not isinstance(v, (int, float)) or not 0 <= v < FAR
                    for v in sides.values()
                ):
                    raise Refusal(
                        f"{at}: clear: the mm the maker keeps clear round the antenna is asked, 1 number or "
                        "an object "
                        f"of {', '.join(SIDES)} (front: the box's y1 side), not {clear!r}"
                    )
                entry["clear"] = sides
                keeps = raw.get("keeps_out")
                if (
                    not isinstance(keeps, list)
                    or "copper" not in keeps
                    or set(map(str, keeps)) - set(KEEPS_OUT)
                ):
                    raise Refusal(
                        f"{at}: keeps_out: a list with copper, and parts and board where the maker says so"
                    )
                entry["keeps_out"] = keeps
                if "net" in raw:
                    entry["net"] = _said(f"{at}: net", raw["net"])
            out[part][ref] = entry
    return out


# ---------------------------------------------------------------- the board


@dataclass
class Pad:
    number: str
    net: str
    at: tuple[float, float]
    poly: list[tuple[float, float]]
    layers: list[str]
    round: float  # a round pad's radius, else 0


@dataclass
class Part:
    ref: str
    footprint: str
    side: str
    at: tuple[float, float, float]
    names: list[str]
    words: str  # its description, tags and drawn texts
    pads: list[Pad]
    zones: list[
        tuple[str, dict, list[str], list]
    ]  # its own rule areas: name, what each forbids, layers, points

    @property
    def library(self) -> str:
        return self.footprint.split(":")[0] if ":" in self.footprint else ""

    @property
    def label(self) -> str:
        return f"{self.ref} ({self.names[0]})" if self.names and self.names[0] else self.ref


@dataclass
class Shape:
    """A piece of copper: a path (closed or not) of a half width on 1 layer or more."""

    what: str
    net: str
    layers: list[str]
    path: list[tuple[float, float]]
    half: float
    filled: bool
    owner: str = ""


@dataclass
class Layout:
    parts: list[Part]
    copper: list[Shape]
    unfilled: list[tuple[str, str, list]]  # net, layer, outline of a pour the file holds no fill of
    drawn: legend.Board
    nets: dict[str, list[tuple[Part, Pad]]]
    tracks: list
    layers: list[str]


def _plain(name: str) -> str:
    return re.sub(r"[^A-Z0-9]", "", name.upper())


def _path_of(shape) -> tuple[list, float, bool]:
    path = legend._path(shape)
    stroke = child(shape, "width") or child(child(shape, "stroke") or ["stroke"], "width")
    fill = child(shape, "fill")
    filled = fill is not None and str(atoms(fill)[0] if atoms(fill) else "") in ("yes", "solid")
    filled = filled or (fill is not None and "solid" in str(fill))
    return path, (float(atoms(stroke)[0]) / 2 if stroke else 0.0), filled


def _cu(node, copper: list[str]) -> list[str]:
    names = [str(a) for a in atoms(child(node, "layers") or child(node, "layer") or ["layer"])]
    if any(n in ("*.Cu", "F&B.Cu") for n in names):
        return list(copper) if "*.Cu" in names else [copper[0], copper[-1]]
    return [n for n in names if n in copper]


def _points(node) -> list[tuple[float, float]]:
    found = child(node, "polygon")
    pts = child(found if found is not None else node, "pts")
    return [legend._xy(p) for p in children(pts, "xy")] if pts is not None else []


def _forbids(zone) -> dict | None:
    rule = child(zone, "keepout")
    if rule is None:
        return None
    return {str(c[0]): str(c[1]) == "not_allowed" for c in rule[1:] if isinstance(c, list) and len(c) > 1}


def _part(node, copper: list[str], net_of) -> Part:
    props = {str(p[1]): str(p[2]) for p in children(node, "property") if len(p) > 2}
    fx, fy, *rot = (float(v) for v in atoms(child(node, "at")))
    turn = rot[0] if rot else 0.0
    pads = []
    for p in children(node, "pad"):
        px, py, *angle = (float(v) for v in atoms(child(p, "at")))
        cx, cy = legend.to_board(fx, fy, turn, px, py)
        w, h = legend._xy(child(p, "size"))
        a = angle[0] if angle else 0.0
        poly = legend._pad_corners(cx, cy, w, h, a)
        for prim in (child(p, "primitives") or ["primitives"])[1:]:
            if isinstance(prim, list):
                poly = legend._hull(poly + [legend.to_board(cx, cy, a, *q) for q in legend._path(prim)])
        shape = str(p[3]) if len(p) > 3 else ""
        on = [] if str(p[2]) == "np_thru_hole" else _cu(p, copper)
        pads.append(Pad(str(p[1]), net_of(p), (cx, cy), poly, on, w / 2 if shape == "circle" else 0.0))
    footprint = str(node[1])
    name = footprint.split(":")[-1]
    numbers = [
        v for k, v in props.items() if re.search(r"mpn|part.?(no|num)|manufacturer.*(part|number)", k, re.I)
    ]
    words = [str(atoms(c)[0]) for h in ("descr", "tags") if (c := child(node, h)) is not None and atoms(c)]
    words += [str(t[2]) for t in children(node, "fp_text") if len(t) > 2]
    zones = []
    for z in children(node, "zone"):
        rule = _forbids(z)
        if rule is not None:
            called = child(z, "name")
            zones.append((str(atoms(called)[0]) if called else "", rule, _cu(z, copper), _points(z)))
    side = "B" if legend._layer(node).startswith("B.") else "F"
    return Part(
        props.get("Reference", ""), footprint, side, (fx, fy, turn),
        [n for n in (props.get("Value", ""), name, *numbers) if n and n != "~"], " ".join(words), pads, zones,
    )  # fmt: skip


def worth_reading(root: list, stated: dict) -> bool:
    """Whether the board can hold an antenna or a feed: a statement, a footprint whose names, words, rule
    areas or land pattern speak of one, or a net named for one. The copper of a big board takes seconds to
    read, and most boards have no radio."""
    if stated["antennas"] or stated["no_antenna"]:
        return True
    pack = read_pack()

    def last(node) -> str:  # `(net 3 "/ANT")`, or `(net "/ANT")` as KiCad 10 writes it
        found = child(node, "net")
        return str(atoms(found)[-1]) if found is not None and atoms(found) else ""

    nets = {str(atoms(n)[-1]) for n in children(root, "net") if atoms(n)}
    for node in children(root, "footprint"):
        part = _part(node, [], last)
        nets.update(p.net for p in part.pads)
        if why_antenna(part) or is_coax(part) or part.zones:
            return True
        if radio_of(part, pack) or chip_antenna(part, pack) or find_module(part, pack):
            return True
    return any(FEED_NET_RE.search(n.rsplit("/", 1)[-1].upper()) for n in nets)


def read_layout(text: str, name: str, root: list) -> Layout:
    boardrules.check_board(text, name)
    base = boardrules.read_board(text)
    ids = {str(atoms(n)[0]): str(atoms(n)[1]) for n in children(root, "net") if len(atoms(n)) > 1}

    def net_of(node) -> str:
        found = child(node, "net")
        a = atoms(found) if found is not None else []
        if not a:
            return ""
        return str(a[-1]) if len(a) > 1 or isinstance(a[0], kicadgen.Q) else ids.get(str(a[0]), "")

    copper: list[Shape] = []
    parts, unfilled = [], []
    for t in base.tracks:
        copper.append(Shape("track", t.net, [t.layer], [t.start, t.end], t.width / 2, False))
    for v in base.vias:
        copper.append(Shape("via", v.net, v.layers, [v.at, v.at], v.size / 2, False))
    for z in base.zones:
        for poly in z.polygons:
            copper.append(Shape("pour", z.net, [z.layer], [*poly, *poly[:1]], 0.0, True))
    for node in root[1:]:
        if not isinstance(node, list) or not node:
            continue
        head = str(node[0])
        if head == "footprint":
            part = _part(node, base.copper, net_of)
            parts.append(part)
            for p in part.pads:
                path = [p.at, p.at] if p.round else [*p.poly, *p.poly[:1]]
                if p.layers:
                    copper.append(
                        Shape(
                            f"pad {part.ref}.{p.number}",
                            p.net,
                            p.layers,
                            path,
                            p.round,
                            not p.round,
                            part.ref,
                        )
                    )
            fx, fy, turn = part.at
            for shape in node[1:]:
                if (
                    isinstance(shape, list)
                    and str(shape[0]).startswith("fp_")
                    and not str(shape[0]).startswith("fp_text")
                ):
                    on = _cu(shape, base.copper)
                    path, half, filled = _path_of(shape) if on else ([], 0.0, False)
                    if path:
                        path = [legend.to_board(fx, fy, turn, *q) for q in path]
                        copper.append(
                            Shape(f"copper drawn in {part.ref}", "", on, path, half, filled, part.ref)
                        )
        elif head == "zone" and child(node, "keepout") is None:
            filled_on = {str(atoms(child(f, "layer"))[0]) for f in children(node, "filled_polygon")}
            for layer in _cu(node, base.copper):
                if layer not in filled_on:
                    unfilled.append((net_of(node), layer, _points(node)))
        elif head in ("gr_text", "gr_text_box") and (on := _cu(node, base.copper)):
            at = child(node, "at") or child(node, "start")
            if at is not None:
                xy = legend._xy(at)
                copper.append(Shape("text drawn in copper", "", on, [xy, xy], 0.0, False))
        elif head.startswith("gr_") and (on := _cu(node, base.copper)):
            path, half, filled = _path_of(node)
            if path:
                copper.append(Shape("copper drawn on the board", net_of(node), on, path, half, filled))
    nets: dict[str, list] = {}
    for part in parts:
        for p in part.pads:
            if p.net:
                nets.setdefault(p.net, []).append((part, p))
    return Layout(parts, copper, unfilled, legend.read_board(root), nets, base.tracks, base.copper)


# ---------------------------------------------------------------- geometry


@dataclass
class Frame:
    """A part's frame on the board: board = origin + x * ux + y * uy, ux and uy of length 1 at 90 degrees."""

    origin: tuple[float, float]
    ux: tuple[float, float]
    uy: tuple[float, float]

    def local(self, p) -> tuple[float, float]:
        dx, dy = p[0] - self.origin[0], p[1] - self.origin[1]
        return (dx * self.ux[0] + dy * self.ux[1], dx * self.uy[0] + dy * self.uy[1])

    def board(self, x: float, y: float) -> tuple[float, float]:
        return (
            self.origin[0] + x * self.ux[0] + y * self.uy[0],
            self.origin[1] + x * self.ux[1] + y * self.uy[1],
        )


BOARD = Frame((0.0, 0.0), (1.0, 0.0), (0.0, 1.0))


def footprint_frame(part: Part) -> Frame:
    fx, fy, turn = part.at
    r = math.radians(turn)
    return Frame((fx, fy), (math.cos(r), -math.sin(r)), (math.sin(r), math.cos(r)))


def land_frame(part: Part, pads: dict[str, list[float]]) -> Frame | None:
    """The maker's frame, from the pads that stand at the maker's places; None when they do not."""
    at: dict[str, list] = {}
    for p in part.pads:
        at.setdefault(p.number, []).append(p.at)
    if any(len(at.get(n, [])) != 1 for n in pads):
        return None
    names = list(pads)
    a = names[0]
    b = max(names, key=lambda n: math.dist(pads[n], pads[a]))
    (ax, ay), (bx, by) = at[a][0], at[b][0]
    fx, fy = pads[b][0] - pads[a][0], pads[b][1] - pads[a][1]
    if abs(math.hypot(bx - ax, by - ay) - math.hypot(fx, fy)) > LAND:
        return None
    for mirror in (1, -1):  # -1: the part on the back, seen through the board
        angle = math.atan2(by - ay, bx - ax) - mirror * math.atan2(fy, fx)
        ux = (math.cos(angle), math.sin(angle))
        uy = (-mirror * math.sin(angle), mirror * math.cos(angle))
        x, y = pads[a]
        origin = (ax - x * ux[0] - y * uy[0], ay - x * ux[1] - y * uy[1])
        f = Frame(origin, ux, uy)
        if all(math.dist(f.board(*pads[n]), at[n][0]) <= LAND for n in names):
            return f
    return None


def _cut(a, b, box) -> tuple | None:
    """The part of the segment a-b inside a box (Liang and Barsky)."""
    t0, t1 = 0.0, 1.0
    for k in (0, 1):
        d = b[k] - a[k]
        for edge, sign in ((box[k], -1), (box[k + 2], 1)):
            room = sign * (edge - a[k])
            step = sign * d
            if abs(step) < 1e-12:
                if room < 0:
                    return None
            elif step > 0:
                t1 = min(t1, room / step)
            else:
                t0 = max(t0, room / step)
    if t0 > t1:
        return None
    at = lambda t: (a[0] + t * (b[0] - a[0]), a[1] + t * (b[1] - a[1]))  # noqa: E731
    return at(t0), at(t1)


def _off(p, box) -> float:
    return math.hypot(max(box[0] - p[0], 0, p[0] - box[2]), max(box[1] - p[1], 0, p[1] - box[3]))


def _nearest(a, b, box) -> tuple[float, tuple]:
    """The segment's distance to a box, and the segment's point there."""
    cut = _cut(a, b, box)
    if cut:
        return 0.0, ((cut[0][0] + cut[1][0]) / 2, (cut[0][1] + cut[1][1]) / 2)
    best = min(((_off(p, box), p) for p in (a, b)), key=lambda x: x[0])
    dx, dy = b[0] - a[0], b[1] - a[1]
    span = dx * dx + dy * dy
    for c in ((box[0], box[1]), (box[2], box[1]), (box[2], box[3]), (box[0], box[3])):
        t = max(0.0, min(1.0, ((c[0] - a[0]) * dx + (c[1] - a[1]) * dy) / span)) if span else 0.0
        p = (a[0] + t * dx, a[1] + t * dy)
        best = min(best, (math.dist(p, c), p), key=lambda x: x[0])
    return best


def intrusion(path: list, half: float, filled: bool, area, body) -> tuple[float, tuple] | None:
    """How near a shape comes to the antenna's body, inside the area: (mm, where), in the frame; None when
    the shape stays out of the area."""
    small = (area[0] + TOUCH, area[1] + TOUCH, area[2] - TOUCH, area[3] - TOUCH)
    best = None
    for a, b in zip(path, path[1:], strict=False):
        d, p = _nearest(a, b, small)
        if d > max(half, 1e-9):
            continue
        cut = _cut(a, b, small)
        near, p = _nearest(*cut, body) if cut else (_nearest(a, b, body)[0], p)
        near = max(0.0, near - half)
        if best is None or near < best[0]:
            best = (near, p)
    if filled and (best is None or best[0] > 0):
        middle = ((body[0] + body[2]) / 2, (body[1] + body[3]) / 2)
        inner = ((small[0] + small[2]) / 2, (small[1] + small[3]) / 2)
        for probe, near in ((middle, 0.0), (inner, _off(inner, body))):
            if kicadgen._inside_polygon(*probe, path) and (best is None or near < best[0]):
                best = (near, probe)
    return best


# ---------------------------------------------------------------- the antennas on the board


@dataclass
class Antenna:
    label: str
    owner: str  # its part's reference, "" for one drawn in copper
    frame: Frame
    body: tuple  # the antenna's box, in the frame
    area: tuple  # the box that is kept clear
    keeps: list[str]
    limit: str  # the area in words
    cite: str
    nets: set = field(default_factory=set)  # an antenna drawn in copper: its own net
    layers: list | None = None  # a rule area of some layers only

    def place(self, p) -> str:
        x, y = self.frame.board(*p)
        return f"({x:.2f}, {y:.2f})"


@dataclass
class Finding:
    status: str  # fail, not judged
    line: str


def _area(body, clear: dict) -> tuple[tuple, str]:
    """The box kept clear round an antenna's box, and in words. A module's own body is at its back."""
    front, back = clear["front"], clear.get("back", 0)
    out = FAR if front == "edge" else front
    area = (body[0] - clear["left"], body[1] - out, body[2] + clear["right"], body[3] + back)
    if front == "edge":
        return area, "in the box round the antenna and from it to the board's edge"
    return area, f"within {max(clear['left'], clear['right'], front, back):g} mm of the antenna"


def _named(names: list[str], known: list[str], without: list[str]) -> tuple[bool, bool]:
    """(a name says the part with the antenna, a name says the version without)."""
    plain = [_plain(n) for n in names]
    bare = [n for n in plain if any(_plain(w) in n for w in without)]
    having = [n for n in plain if n not in bare and any(_plain(k) in n for k in known)]
    return bool(having), bool(bare)


def find_module(part: Part, pack: dict) -> tuple[str, dict, Frame | None, str] | None:
    """The entry a part is held to: (its name, the entry, the frame, `with`, `without` or `both` by the
    part's names, `land` when only its land pattern says so)."""
    by_name = None
    for name, entry in pack["modules"].items():
        having, bare = _named(part.names, entry["names"], entry["without"])
        if having or bare:
            says = "both" if having and bare else "with" if having else "without"
            by_name = (name, entry, land_frame(part, entry["pads"]), says)
            break
    if by_name:
        return by_name
    fits = [(n, e, f) for n, e in pack["modules"].items() if (f := land_frame(part, e["pads"])) is not None]
    if not fits:
        return None
    # 2 modules of 1 land pattern (C3-MINI-1 and C6-MINI-1): the deeper antenna's area holds both
    name, entry, frame = max(fits, key=lambda x: x[1]["antenna"][3] - x[1]["antenna"][1])
    connector = any(
        re.search(r"\dUE?(N\d|H\d|$)", _plain(n)) for n in part.names
    )  # the makers' U and UE versions
    return name, entry, frame, "without" if connector else "land"


def radio_of(part: Part, pack: dict) -> dict | None:
    for entry in pack["radios"].values():
        if _named(part.names, entry["names"], [])[0]:
            return entry
    return None


def chip_antenna(part: Part, pack: dict) -> dict | None:
    for entry in pack["chip_antennas"].values():
        if _named(part.names, entry["names"], [])[0]:
            return entry
    return None


def is_coax(part: Part) -> bool:
    return part.library == COAX_LIBRARY or any(COAX_RE.search(n) for n in part.names)


def why_antenna(part: Part) -> str:
    """Why a part with no entry is taken to carry an antenna, or ""."""
    if part.library.startswith(IC_LIBRARIES) or is_coax(part) or not part.pads:
        return ""
    if part.library == "RF_Antenna":
        return "its footprint is of the library RF_Antenna"
    if ANTENNA_REF_RE.match(part.ref):
        return f"its reference is {part.ref}"
    if any(ANTENNA_WORD_RE.search(z[0]) for z in part.zones):
        return "its footprint has a rule area named for an antenna"
    name = next((n for n in part.names if RADIO_RE.search(_plain(n))), None)
    if name:
        return f"{name} is a radio module"
    if part.library in RADIO_LIBRARIES:
        return f"its footprint is of the library {part.library}"
    if ANTENNA_WORD_RE.search(OUTSIDE_RE.sub("", " ".join([part.words, *part.names]))):
        return "its footprint speaks of an antenna"
    return ""


def own_areas(part: Part) -> list[Antenna]:
    """The footprint's own rule areas, each held as the footprint draws it."""
    out = []
    for name, rule, layers, pts in part.zones:
        copper = rule.get("tracks") and rule.get("copperpour")
        if len(pts) < 3 or not copper:
            continue
        frame = footprint_frame(part)
        local = [frame.local(p) for p in pts]
        xs, ys = [p[0] for p in local], [p[1] for p in local]
        box = (min(xs), min(ys), max(xs), max(ys))
        if abs(boardrules._shoelace(local)) < 0.999 * (box[2] - box[0]) * (box[3] - box[1]):
            continue  # not a box: KiCad's DRC, which has the area, holds it
        keeps = ["copper"] + (["parts"] if rule.get("footprints") else [])
        label = f"{part.label}'s own rule area{' ' + repr(name) if name else ''}"
        cite = f"the footprint {part.footprint}"
        out.append(
            Antenna(
                label, part.ref, frame, box, box, keeps, "in the footprint's rule area", cite, layers=layers
            )
        )
    return out


FIX = {
    "copper": "end that copper outside the corners {corners} (a pour: give d.zone(...) a polygon that stops "
    "there; d.keepout does not stop a pour), or move the antenna past the board's edge",
    "parts": "move it out of the corners {corners}",
    "board": "move the part so that its antenna hangs over the board's edge, or cut the board away between "
    "the corners {corners}",
}


def judge_area(lay: Layout, a: Antenna) -> list[Finding]:
    out: list[Finding] = []
    x1, y1, x2, y2 = a.area
    edges = [a.frame.local(p) for e in lay.drawn.edges for p in e]
    if edges:  # the corners a person is told lie no further out than the board
        x1, x2 = max(x1, min(p[0] for p in edges)), min(x2, max(p[0] for p in edges))
        y1, y2 = max(y1, min(p[1] for p in edges)), min(y2, max(p[1] for p in edges))
    corners = " ".join(a.place(p) for p in ((x1, y1), (x2, y1), (x2, y2), (x1, y2)))

    def fail(rule: str, found: str, near: float, p, more: int, kept: str) -> None:
        gap = "over the antenna" if near < TOUCH else f"{near:.2f} mm from the antenna"
        extra = f", and {more} more" if more else ""
        out.append(
            Finding(
                "fail",
                f"fail antenna {rule} {a.label}: {found} at {a.place(p)}, {gap}{extra}; limit: no {kept} "
                f"{a.limit} "
                f"[{a.cite}]; fix: {FIX[rule].format(corners=corners)}",
            )
        )

    if "copper" in a.keeps:
        hits: dict[str, list] = {}
        for s in lay.copper:
            if (s.owner and s.owner == a.owner) or (s.net and s.net in a.nets):
                continue
            on = [ly for ly in s.layers if a.layers is None or ly in a.layers]
            if not on:
                continue
            hit = intrusion([a.frame.local(p) for p in s.path], s.half, s.filled, a.area, a.body)
            if hit:
                for layer in on:
                    hits.setdefault(layer, []).append((hit[0], hit[1], s))
        for layer in lay.layers:
            if found := hits.get(layer):
                near, p, s = min(found, key=lambda h: h[0])
                net = f" of {s.net}" if s.net else ""
                fail("copper", f"{s.what}{net} on {layer}", near, p, len(found) - 1, "copper on any layer")
        for net, layer, pts in lay.unfilled:
            if a.layers is not None and layer not in a.layers:
                continue
            path = [a.frame.local(p) for p in pts]
            if path and net not in a.nets and intrusion([*path, path[0]], 0.0, True, a.area, a.body):
                out.append(
                    Finding(
                        "not judged",
                        f"not judged antenna copper {a.label}: the pour of {net or 'no net'} on {layer} "
                        "covers its "
                        "keep-out and the board file holds no fill of it; fill the zones (`workcenter "
                        "design` does, "
                        "or B in KiCad) and save",
                    )
                )
    if "parts" in a.keeps:
        found = []
        for q in lay.drawn.parts:
            if q.ref != a.owner:
                path = [a.frame.local(p) for p in [*q.poly, *q.poly[:1]]]
                if hit := intrusion(path, 0.0, True, a.area, a.body):
                    found.append((hit[0], hit[1], f"part {q.ref}"))
        for box, what in lay.drawn.holes:
            c = a.frame.local(((box[0] + box[2]) / 2, (box[1] + box[3]) / 2))
            if not what.startswith("via") and f"the hole of {a.owner} pad" not in what:
                if hit := intrusion([c, c], (box[2] - box[0]) / 2, False, a.area, a.body):
                    found.append((hit[0], hit[1], what))
        if found:
            near, p, what = min(found, key=lambda h: h[0])
            fail("parts", what, near, p, len({f[2] for f in found}) - 1, "part, screw or battery")
    if "board" in a.keeps:
        if not lay.drawn.edges:
            out.append(Finding("not judged", f"not judged antenna board {a.label}: the board has no outline"))
        else:
            best = None
            nx, ny = max(1, round((x2 - x1) / STEP)), max(1, round((y2 - y1) / STEP))
            for i in range(nx if x2 > x1 and y2 > y1 else 0):
                for j in range(ny):
                    p = (x1 + (i + 0.5) * (x2 - x1) / nx, y1 + (j + 0.5) * (y2 - y1) / ny)
                    if (best is None or _off(p, a.body) < best[0]) and legend.inside(
                        lay.drawn, a.frame.board(*p)
                    ):
                        best = (_off(p, a.body), p)
            if best:
                fail("board", "board material", *best, 0, "board material")
    return out


# ---------------------------------------------------------------- the feed


def _is_ground(net: str) -> bool:
    name = net.rsplit("/", 1)[-1].upper()
    return name in ("GND", "VSS") or name.startswith("GND") or name.endswith("GND")


def _open(net: str) -> bool:
    return not net or net.startswith("unconnected-")


@dataclass
class Feed:
    nets: list[str]
    series: list[str]
    shunts: dict[str, str]  # a part to ground: the feed net it stands on
    ends: list[tuple[Part, Pad]]  # every other pad on it


def walk(lay: Layout, start: str) -> Feed:
    """The nets a signal passes from `start` through 2-pad parts, the parts to ground beside it, and the
    pads of every other part on it."""
    feed = Feed([start], [], {}, [])
    todo = [start]
    while todo:
        net = todo.pop(0)
        for part, pad in lay.nets.get(net, []):
            others = {p.net for p in part.pads} - {net}
            two = len(part.pads) == 2 and len(others) == 1
            if two and (part.library.startswith(SERIES_LIBRARIES) or SERIES_REF_RE.match(part.ref)):
                other = others.pop()
                if _is_ground(other):
                    feed.shunts[part.ref] = net
                elif not _open(other) and len(lay.nets.get(other, [])) <= CROSSED_PADS:
                    if part.ref not in feed.series:
                        feed.series.append(part.ref)
                    if other not in feed.nets:
                        feed.nets.append(other)
                        todo.append(other)
            else:
                feed.ends.append((part, pad))
    return feed


def judge_feed(
    lay: Layout, pack: dict, feed: Feed, asked: dict, cite: str, name: str, stated: set, z
) -> list[Finding]:
    """1 feed held to what `asked` says: the matching network's footprints and the impedance of its tracks."""
    out = []
    nets = ", ".join(n.lstrip("/") for n in feed.nets)
    if asked.get("matching") == "pi" and (not feed.series or len(set(feed.shunts.values())) < 2):
        have = ", ".join([*feed.series, *(f"{r} to ground" for r in feed.shunts)]) or "no part"
        out.append(
            Finding(
                "fail",
                f"fail antenna matching {name}: the feed {nets} has {have}; limit: the footprints of a pi "
                "network, 1 "
                f"part in series and 1 to ground on each side of it [{cite}]; fix: add a 0 ohm resistor in "
                "series and "
                "a capacitor footprint to ground on each side of it, beside the antenna, the capacitors not "
                "fitted "
                "until the antenna is tuned",
            )
        )
    if not asked.get("ohm"):
        return out
    fab = pack["fab_impedance"]
    ohm, percent = asked["ohm"], fab["percent"]
    seen = set()
    for t in lay.tracks:
        if t.net not in feed.nets or (t.net, t.layer, t.width) in seen:
            continue
        seen.add((t.net, t.layer, t.width))
        if t.net.lstrip("/") in stated:
            continue  # fields.json holds it with a field solver
        at = f"{t.net.lstrip('/')} on {t.layer}, {t.width:g} mm wide at ({t.start[0]:.2f}, {t.start[1]:.2f})"
        got, why = z(t)
        if got is None:
            out.append(
                Finding(
                    "not judged",
                    f"not judged antenna impedance {name}: {at}: {why}; asked: {ohm:g} ohm [{cite}]; fix: "
                    "name the net in "
                    "fields.json (skill `fields`), which solves it with the copper beside it",
                )
            )
        elif abs(got - ohm) > ohm * percent / 100:
            wide = "wider" if got > ohm else "narrower"
            tolerance = _cite(pack, fab["document"], fab["where"])
            out.append(
                Finding(
                    "fail",
                    f"fail antenna impedance {name}: {at} is {got:.1f} ohm on the board's stackup; limit: "
                    f"{ohm:g} ohm "
                    f"[{cite}] within {percent:g} % [{tolerance}]; fix: make the track {wide}",
                )
            )
    return out


def solver(pcb: Path, cli):
    """z(track) -> (ohm, "") or (None, why): the track's impedance on the board's stackup. The board is read
    at the first track asked for."""
    import highspeed

    boards: list = []
    script = Path(__file__).resolve().parent / "xsection.py"
    held: dict = {}

    def z(t) -> tuple[float | None, str]:
        key = (t.net, t.layer, t.width)
        if key not in held:
            held[key] = solve(t)
        return held[key]

    def solve(t) -> tuple[float | None, str]:
        try:
            if not boards:
                boards.append(highspeed.read_board(pcb.read_text(encoding="utf-8")))
            board = boards[0]
            highspeed._check_stack(board, pcb.name)
            section, _ = highspeed.section_for(board, t.layer)
        except (highspeed.NotJudged, ValueError, OSError) as exc:
            return None, str(exc)
        if section is None:
            return None, "no ground pour on another layer stands as its plane"
        beside = highspeed._ground_beside(board, [t.net], t.layer, highspeed.COPLANAR * section["y"])
        if beside is not None:
            return (
                None,
                f"{beside[0]} is poured {beside[1]:.2f} mm beside it, which the cross-section leaves out",
            )
        section["widths"] = [t.width]
        ask = json.dumps({"section": section, "impedance_only": True})
        proc = cli.run([cli.venv_python(), "-s", str(script), ask], timeout=900)
        if proc.returncode != 0:
            return (
                None,
                f"the cross-section solver ended with {proc.returncode} (it needs numpy: ./install.sh)",
            )
        ans = json.loads(proc.stdout)
        return (ans["impedance"], "") if "impedance" in ans else (None, ans.get("error", "no answer"))

    return z


def field_nets(folder: Path) -> set[str]:
    """The nets fields.json holds with a field solver."""
    try:
        data = json.loads((folder / "fields.json").read_text(encoding="utf-8"))
        return {str(n).lstrip("/") for g in data.get("groups", []) for n in g.get("nets", [])}
    except (OSError, ValueError, AttributeError, TypeError):
        return set()


# ---------------------------------------------------------------- the judgement


def _mpns(folder: Path) -> dict[tuple[str, str], str]:
    """The part number parts.csv gives each value and footprint."""
    path = folder / "parts.csv"
    if not path.is_file():
        return {}
    with path.open(encoding="utf-8", newline="") as fh:
        rows = list(csv.DictReader(fh))
    return {(r.get("Value") or "", r.get("Footprint") or ""): r.get("MPN") or "" for r in rows}


def judge(text: str, name: str, folder: Path, z=None) -> tuple[int, list[Finding]]:
    """(antennas and feeds found, the findings) of a board file."""
    pack = read_pack()
    stated = read_stated(folder)
    root = kicadgen.parse(text)
    if not worth_reading(root, stated):
        return 0, []
    lay = read_layout(text, name, root)
    mpns = _mpns(folder)
    refs = {p.ref for p in lay.parts}
    out: list[Finding] = []
    count = 0
    for ref, entry in stated["antennas"].items():
        if "net" in entry:
            if not {entry["net"], f"/{entry['net']}"} & set(lay.nets):
                raise Refusal(f"{PROJECT_FILE}: antennas: {ref}: {entry['net']} is no net of the board")
        elif ref not in refs:
            raise Refusal(f"{PROJECT_FILE}: antennas: {ref} is not on the board")
    for ref in stated["no_antenna"]:
        if ref not in refs:
            raise Refusal(f"{PROJECT_FILE}: no_antenna: {ref} is not on the board")
    drawn_nets = set()
    for ref, entry in stated["antennas"].items():
        if "net" in entry:
            nets = {entry["net"], f"/{entry['net']}"}
            drawn_nets |= nets
            area, limit = _area(entry["antenna"], entry["clear"])
            count += 1
            out += judge_area(
                lay,
                Antenna(
                    ref,
                    "",
                    BOARD,
                    tuple(entry["antenna"]),
                    area,
                    entry["keeps_out"],
                    limit,
                    entry["cite"],
                    nets,
                ),
            )
    done: set[str] = set()  # the nets of a feed already judged

    def feed_of(net: str, asked: dict, cite: str, what: str) -> None:
        nonlocal count
        feed = walk(lay, net)
        if done & set(feed.nets):
            return
        done.update(feed.nets)
        count += 1
        out.extend(
            judge_feed(lay, pack, feed, asked, cite, what, fields, z or (lambda t: (None, "no solver")))
        )
        ends = [
            (p, d)
            for p, d in feed.ends
            if is_coax(p) or chip_antenna(p, pack) or why_antenna(p) and not radio_of(p, pack)
        ]
        if not ends and not drawn_nets & set(feed.nets) and not fields & {n.lstrip("/") for n in feed.nets}:
            out.append(
                Finding(
                    "not judged",
                    f"not judged antenna feed {what}: {feed.nets[-1].lstrip('/')} reaches no antenna and no "
                    "antenna "
                    f"connector; an antenna drawn in copper: {TWICE}, under antennas, with its net, box and "
                    "document",
                )
            )
        if asked.get("under_connector"):
            for p, d in ends:
                if is_coax(p):
                    out.extend(under_connector(lay, p, d, cite))

    fields = field_nets(folder)
    for part in lay.parts:
        if mpn := mpns.get((part.names[0] if part.names else "", part.footprint)):
            part.names.append(mpn)
        own = own_areas(part)
        found = find_module(part, pack)
        claim = stated["antennas"].get(part.ref)
        none = stated["no_antenna"].get(part.ref)
        if found:
            title, entry, frame, says = found
            cite = _cite(pack, entry["document"], entry["where"])
            count += 1
            if none and says in ("with", "land"):
                out.append(
                    Finding(
                        "fail",
                        f"fail antenna statement {part.label}: {PROJECT_FILE} says it has no antenna, and "
                        f"{title} "
                        f"has one [{cite}]; fix: take the line out",
                    )
                )
            if says == "both":
                out.append(
                    Finding(
                        "not judged",
                        f"not judged antenna {part.label}: its names disagree ({', '.join(part.names)}): "
                        f"{title} has "
                        f"an antenna, {' and '.join(entry['without'])} a connector; fix: give the value, the "
                        "footprint "
                        "and parts.csv the 1 part that is fitted",
                    )
                )
            if says == "without":
                continue
            if frame is None:
                out.append(
                    Finding(
                        "not judged",
                        f"not judged antenna {part.label}: pads {', '.join(entry['pads'])} do not stand "
                        "where the "
                        f"maker's land pattern has them, so its antenna's place is not known [{cite}]; fix: "
                        "use the "
                        "maker's land pattern (KiCad's library RF_Module)",
                    )
                )
                for a in own:
                    out += judge_area(lay, a)
                continue
            area, limit = _area(entry["antenna"], entry["clear"])
            if entry.get("clear_document"):
                cite = _cite(pack, entry["clear_document"], entry["clear_where"]) + f"; {cite}"
            label = part.label if says != "land" else f"{part.label}, by its land pattern {title},"
            out += judge_area(
                lay,
                Antenna(
                    label, part.ref, frame, tuple(entry["antenna"]), area, entry["keeps_out"], limit, cite
                ),
            )
            out += judge_pins(part, entry, pack, lay)
            continue
        for a in own:
            out += judge_area(lay, a)
        if (chip := chip_antenna(part, pack)) is not None:
            count += 1
            cite = _cite(pack, chip["document"], chip["where"])
            out += judge_window(lay, part, chip, cite)
            pad = next((p for p in part.pads if p.number == chip["feed"]["pin"]), None)
            asked = {k: chip["feed"][k] for k in ("ohm", "matching")}
            if pad is None or _open(pad.net) or len(lay.nets[pad.net]) < 2:
                out.append(
                    Finding(
                        "fail",
                        f"fail antenna feed {part.label}: its feed pad {chip['feed']['pin']} is joined to "
                        f"nothing [{cite}]; fix: join it to the radio's antenna pin",
                    )
                )
            else:
                feed_of(pad.net, asked, _cite(pack, chip["document"], chip["feed"]["where"]), part.label)
            continue
        if (radio := radio_of(part, pack)) is not None:
            cite = _cite(pack, radio["document"], radio["where"])
            for number, called in radio["feeds"].items():
                pad = next((p for p in part.pads if p.number == number), None)
                if pad is None:
                    continue
                if _open(pad.net) or len(lay.nets[pad.net]) < 2:
                    if number in radio["needed"]:
                        count += 1
                        out.append(
                            Finding(
                                "fail",
                                f"fail antenna feed {part.label}: pin {number} ({called}) is joined to "
                                f"nothing [{cite}]; "
                                "fix: join it to an antenna or an antenna connector",
                            )
                        )
                    continue
                feed_of(pad.net, radio, cite, f"{part.label} pin {number} ({called})")
            continue
        if claim:
            count += 1
            area, limit = _area(claim["antenna"], claim["clear"])
            frame = footprint_frame(part)
            out += judge_area(
                lay,
                Antenna(
                    part.label,
                    part.ref,
                    frame,
                    tuple(claim["antenna"]),
                    area,
                    claim["keeps_out"],
                    limit,
                    claim["cite"],
                ),
            )
            continue
        why = why_antenna(part)
        if none and not own and part.library != "RF_Antenna" and not ANTENNA_REF_RE.match(part.ref):
            continue
        if why:
            count += 1
            held = "held to its footprint's own rule area alone; " if own else ""
            out.append(
                Finding(
                    "not judged",
                    f"not judged antenna {part.label}: {held}{why}, and rules/antennas/parts.json holds no "
                    "drawing of "
                    f"it; fix: read its maker's keep-out drawing and {TWICE} beside the board, under "
                    "antennas (its box "
                    "in the footprint's frame, the mm kept clear, the document and page), or under "
                    "no_antenna if it "
                    "carries none",
                )
            )
    # Feeds that no entry names: a net named for an antenna, or a coaxial connector on a radio.
    for net, pads in lay.nets.items():
        if net in done or _is_ground(net) or _open(net) or net in drawn_nets:
            continue
        coax = [p for p, _ in pads if is_coax(p)]
        named = FEED_NET_RE.search(net.rsplit("/", 1)[-1].upper())
        if not (named or coax) or len({p.ref for p, _ in pads}) < 2 and not coax:
            continue
        feed = walk(lay, net)
        if done & set(feed.nets) or fields & {n.lstrip("/") for n in feed.nets}:
            continue
        done.update(feed.nets)
        radios = [p for p, _ in feed.ends if why_antenna(p) or p.library.startswith(IC_LIBRARIES)]
        if not radios or not (named or any(why_antenna(p) for p in radios)):
            continue
        count += 1
        ends = ", ".join(sorted({p.ref for p, _ in feed.ends}))
        out.append(
            Finding(
                "not judged",
                f"not judged antenna feed {net.lstrip('/')} ({ends}): no document in "
                "rules/antennas/parts.json says what "
                "impedance and matching network its radio asks for; fix: name the net in fields.json with "
                "the "
                "maker's impedance and its page (skill `fields`)",
            )
        )
    return count, out


def judge_pins(part: Part, entry: dict, pack: dict, lay: Layout) -> list[Finding]:
    out = []
    for number, asked in entry.get("pins", {}).items():
        pad = next((p for p in part.pads if p.number == number), None)
        if pad is None:
            continue
        others = (
            [f"{q.ref}.{d.number}" for q, d in lay.nets.get(pad.net, []) if d is not pad] if pad.net else []
        )
        ok = _is_ground(pad.net) if asked == "ground" else _open(pad.net) or not others
        if not ok:
            want = "ground" if asked == "ground" else "no net"
            now = "no net" if _open(pad.net) else pad.net
            out.append(
                Finding(
                    "fail",
                    f"fail antenna pin {part.label}: pin {number} is on {now}; limit: {want} "
                    f"[{_cite(pack, entry['document'], entry['pins_where'])}]; fix: put pin {number} on "
                    f"{want}",
                )
            )
    return out


def judge_window(lay: Layout, part: Part, chip: dict, cite: str) -> list[Finding]:
    """A chip antenna whose maker draws a box with no ground round it and does not say where in the box the
    antenna stands: some box of that size that holds the antenna's pads is free of all copper but the
    antenna's own nets."""
    frame = footprint_frame(part)
    pts = [frame.local(q) for p in part.pads for q in p.poly]
    if not pts:
        return []
    body = (min(p[0] for p in pts), min(p[1] for p in pts), max(p[0] for p in pts), max(p[1] for p in pts))
    w, h = chip["window"]
    own = {p.net for p in part.pads if not _is_ground(p.net)}
    around = (body[2] - w, body[3] - h, body[0] + w, body[1] + h)
    shapes = []
    for s in lay.copper:
        if s.owner != part.ref and s.net not in own:
            path = [frame.local(p) for p in s.path]
            if intrusion(path, s.half, s.filled, around, body):
                shapes.append((s, path))
    best = None
    steps = 27
    for i in range(steps + 1):
        for j in range(steps + 1):
            x = around[0] + (body[0] - around[0]) * i / steps
            y = around[1] + (body[1] - around[1]) * j / steps
            box = (x, y, x + w, y + h)
            hits = [(hit, s) for s, path in shapes if (hit := intrusion(path, s.half, s.filled, box, body))]
            if not hits:
                return []
            if best is None or len(hits) < len(best):
                best = hits
    (near, p), s = min(best, key=lambda x: x[0][0])
    at = frame.board(*p)
    net = f" of {s.net}" if s.net else ""
    return [
        Finding(
            "fail",
            f"fail antenna copper {part.label}: no {w:g} x {h:g} mm round it is free of copper: "
            f"{s.what}{net} on "
            f"{', '.join(s.layers)} at ({at[0]:.2f}, {at[1]:.2f}), {near:.2f} mm from its pads; limit: {w:g} "
            f"x {h:g} mm "
            f"with no ground on any layer [{cite}]; fix: end the pours and tracks outside such a box (a "
            "pour: give "
            "d.zone(...) a polygon that stops there; d.keepout does not stop a pour)",
        )
    ]


def under_connector(lay: Layout, part: Part, pad: Pad, cite: str) -> list[Finding]:
    """No copper on the next layer under the connector's signal pad."""
    if len(lay.layers) < 2 or not pad.layers:
        return []
    layer = lay.layers[1] if part.side == "F" else lay.layers[-2]
    for s in lay.copper:
        if layer in s.layers and s.net != pad.net and s.filled and s.owner != part.ref:
            if kicadgen._inside_polygon(*pad.at, s.path):
                return [
                    Finding(
                        "fail",
                        f"fail antenna connector {part.label}: {s.what} of {s.net} on {layer} runs under its "
                        "signal pad "
                        f"{pad.number} at ({pad.at[0]:.2f}, {pad.at[1]:.2f}); limit: clearance under the "
                        "signal pin "
                        f"[{cite}]; fix: cut {s.net} away under that pad on {layer}",
                    )
                ]
    return []


QUIET = {"red": False, "summary": "", "failures": [], "warnings": []}


def gate(project, out, strict: bool, cli) -> dict:
    """The DRC gate's part, with the arguments every check of tools/workcenter's DRC_CHECKS takes. No
    summary on a board with no antenna and no feed. Red on a failure, and with --strict on what was not
    judged."""
    text = ""
    try:
        text = project.pcb.read_text(encoding="utf-8")
        count, found = judge(text, project.pcb.name, project.dir, solver(project.pcb, cli))
    except (ValueError, OSError, IndexError, TypeError) as exc:
        if not (project.dir / PROJECT_FILE).is_file() and not RADIO_WORDS.search(text):
            return dict(QUIET)  # a file another gate refuses in its own words, and that names no radio
        line = f"antennas: not run: {exc}"
        return {"red": True, "summary": "antennas: not run", "failures": [line], "warnings": []}
    if not count and not found:
        return dict(QUIET)
    fails = [f.line for f in found if f.status == "fail"]
    unjudged = [f.line for f in found if f.status != "fail"]
    return {
        "red": bool(fails) or (strict and bool(unjudged)),
        "summary": f"antennas ({count}): {len(fails)} fail, {len(unjudged)} not judged",
        "failures": fails + (unjudged if strict else []),
        "warnings": [] if strict else unjudged,
    }


RADIO_WORDS = re.compile(r"antenna|RF_|ESP32|WROOM|Coaxial", re.IGNORECASE)
