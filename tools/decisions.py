"""decisions — what a run chose, why, and by which document or rule: `build/decisions.json`.

`workcenter design` starts a log, the code that chooses notes its choice in it as it makes it, and the
run's end composes 1 entry per decision from those notes and from the design as it was written:

    part pick      each part, with the block or the line of the design file that took it
    block value    each sum a block worked out (tools/blocks*.py), with its equation and page
    placement      each part on the board: the rule of tools/placer.py it was placed by and the measure, the
                   block's own offset, or the design file's place
    routing order  the router and why, and each stage of `--order`
    track width    each net's tracks and what set their width
    layer change   each net's vias: the design's, the router's, those reserved or stitched for a pour
    rule override  each board rule the design or its fab sets in place of Via's own

An entry holds `id`, `stage`, `command`, `what`, `reason`, `source`, `alternatives`, `refs`, `nets` and
`widths_mm`. `source` is {"kind", "text"}: `document` (a document, with its page where the code cites one),
`rule` (a rule of Via's or a record it judged by), `design` (a line of the design file: its author's choice,
which names no document) or `command` (a flag of the command line). It is null where nothing states why this
value and not another: those entries are the ones Via guessed, and `no_source` counts them.

An `id` is the stage and what the decision is about (`placement/C3`, `track-width/%2B5V`), never its value,
so it holds when the value changes; each name in it is percent-encoded. The file holds no time and no path of
the machine: 1 input writes the same bytes. Nothing here changes a choice: with no log started, each note
returns at once, and none hands anything back to its caller.

`workcenter stock` writes the parts it found in stock into the same file, each command its own entries. The
file stays on the machine, as everything in build/ does.

Standard library only, as kicadgen is. It imports kicadgen and placer inside its functions, since they
import it.
"""

from __future__ import annotations

import copy
import functools
import hashlib
import json
import math
import os
import re
import sys
from dataclasses import dataclass, field
from pathlib import Path
from urllib.parse import quote

SCHEMA = 1
FILE = "decisions.json"
STAGES = (
    "part pick",
    "block value",
    "placement",
    "routing order",
    "track width",
    "layer change",
    "rule override",
)
KINDS = ("document", "rule", "design", "command")
FIELDS = (
    "id",
    "stage",
    "command",
    "what",
    "reason",
    "source",
    "alternatives",
    "refs",
    "nets",
    "widths_mm",
)
TOOLS = os.path.dirname(os.path.abspath(__file__))
EPS = 1e-6
SHOWN = 6  # places of vias a `what` lists before it counts the rest
UNKEPT = ("worse", "not_judged", "failed", "refused", "skip")  # a route whose board is not the project's


@dataclass
class Origin:
    """Who made a call: the line of the design file, and Via's own module between, where there is one."""

    tool: str = ""  # a file of tools/, blocks_battery.py; "" for a call the design file makes itself
    line: str = ""  # design.py:42


@dataclass
class Log:
    design: Path
    # A part's notes are kept by the part itself: a design file may build a second design with the same refs.
    added: dict[int, tuple] = field(default_factory=dict)  # id(part) -> (part, Origin, pcb_at as added)
    blocks: list[tuple] = field(default_factory=list)  # (name, sums, rows, parts)
    waiting: list = field(default_factory=list)  # the parts a tool added since the last block was made
    picks: dict[str, tuple] = field(default_factory=dict)  # ref -> (where, passed over)
    block_rules: list[tuple] = field(default_factory=list)  # (block, rule, args) a block stated
    placed: dict[int, dict] = field(default_factory=dict)  # id(part) -> what the placer placed it by
    classes: dict[str, tuple] = field(default_factory=dict)  # net class -> (Origin, width as given or None)
    tracks: list[tuple] = field(default_factory=list)  # (pcb net, width, Origin)
    vias: list[tuple] = field(default_factory=list)  # (pcb net, at, Origin)
    reserved: list[tuple] = field(default_factory=list)  # (pcb net, at, pad)
    faults: list[str] = field(default_factory=list)  # a note that failed: no log is written then


LOG: Log | None = None


def start(design: Path) -> None:
    """Begin a run's log: every note until stop() goes into it."""
    global LOG  # noqa: PLW0603
    LOG = Log(Path(design))


def stop() -> None:
    global LOG  # noqa: PLW0603
    LOG = None


# ------------------------------------------------------- the notes, each 1 line where a choice is made


def _note(write):
    """A note: nothing with no log started, and never the fault of the call it stands in. One that fails
    is kept for finish(), which then writes no log and says why."""

    @functools.wraps(write)
    def noted(*args, **kwargs) -> None:
        if LOG is None:
            return
        try:
            write(*args, **kwargs)
        except Exception as exc:  # noqa: BLE001
            LOG.faults.append(f"{write.__name__}: {type(exc).__name__}: {exc}")

    return noted


def _origin() -> Origin:
    """The caller of kicadgen or placer: the first other file of tools/, and the first line outside it."""
    out = Origin()
    frame = sys._getframe(2)
    while frame is not None:
        name = os.path.abspath(frame.f_code.co_filename)
        if os.path.dirname(name) == TOOLS:
            base = os.path.basename(name)
            if not out.tool and base not in ("kicadgen.py", "placer.py", "decisions.py"):
                out.tool = base
        elif not frame.f_code.co_filename.startswith("<"):
            out.line = f"{os.path.basename(name)}:{frame.f_lineno}"
            break
        frame = frame.f_back
    return out


@_note
def added(part) -> None:
    """kicadgen.Design.add put this part into the design."""
    origin = _origin()
    LOG.added[id(part)] = (part, origin, part.pcb_at)
    if origin.tool:
        LOG.waiting.append(part)


@_note
def moved(part) -> None:
    """The tool that added this part moved it before it returned (a block that stands 1 part beside the
    courtyard of another): the place is still that tool's, not a move of the design file's."""
    if id(part) in LOG.added:
        LOG.added[id(part)] = (*LOG.added[id(part)][:2], part.pcb_at)


@_note
def block(made) -> None:
    """A block is made (blocks.Block): its sums and rows, and the parts added for it before it."""
    LOG.blocks.append((made.name, list(made.sums), list(made.rows), LOG.waiting))
    LOG.waiting = []


@_note
def pick(refs: str, where: str = "", missed=()) -> None:
    """A block took a part for `refs`, 1 reference or several with a blank between: the document that asks
    for its value, where no sum of the block says so, and the stocked parts it passed over, with why."""
    for ref in refs.split():
        LOG.picks[ref] = (where, [str(m) for m in missed])


@_note
def block_rule(name: str, rule: str, args: tuple) -> None:
    """A block's own placement rule goes into the design's placer.Rules (blocks.Block.place)."""
    LOG.block_rules.append((name, rule, args))


@_note
def net_class(name: str, width: float | None) -> None:
    LOG.classes[name] = (_origin(), width)


@_note
def track(net: str, width: float) -> None:
    """A track the design or a block draws (kicadgen.Design.track), with its net as the board names it."""
    LOG.tracks.append((net, width, _origin()))


@_note
def via(net: str, at: tuple[float, float]) -> None:
    LOG.vias.append((net, at, _origin()))


@_note
def reserved(net: str, at: tuple[float, float], pad: str) -> None:
    """A via set beside a pad its pour lost, before the next route (kicadgen.Design.reserve_vias)."""
    LOG.reserved.append((net, at, pad))


@_note
def placed(rules, board) -> None:
    """The placer's answer: for each part it placed, the rules that name it, who stated each, and what the
    place costs at the other angles the part may take. Called when every place is written into the design:
    `board` is the placer's working state, which nothing reads after."""
    said = _origin().line
    stated = {(rule, _words(args)): name for name, rule, args in LOG.block_rules}

    def owner(rule: str, args: tuple) -> str:
        return stated.get((rule, _words(args)), "")

    for ref in board.free:
        named: list[tuple[str, str]] = []  # (the rule in words, the block that stated it or "")
        near = None
        for n in board.nears:
            if n.ref != ref:
                continue
            near = near or (n.to, n.pin)
            who = owner("near", (n.ref, n.to, n.pin, n.within))
            if n not in rules.nears:  # the placer made it of a `decouple` rule
                told = next(r for r in rules.decouples if r[0] == n.to and (not r[1] or ref in r[1]))
                who = owner("decouple", (told[0], *told[1], told[2]))
            named.append((f"near {ref} to {n.to} pin {n.pin} within {n.within:g} mm", who))
        for group in rules.groups:
            if ref in group:
                named.append(
                    (f"grouped with {', '.join(r for r in group if r != ref)}", owner("group", group))
                )
        if ref in rules.edges:
            edge, over = rules.edges[ref]
            past = f", {over:g} mm past it" if over else ""
            named.append((f"on the {edge} edge{past}", owner("edge", (ref, edge, over))))
        if ref in rules.sides:
            named.append((f"on {rules.sides[ref]}", owner("side", (ref, rules.sides[ref]))))
        if ref in rules.angles:
            turns = rules.angles[ref]
            words = f"at {' or '.join(f'{a:g}' for a in turns)} degrees"
            named.append((words, owner("rotations", (ref, *turns))))
        if ref in rules.margins:
            words = f"{rules.margins[ref]:g} mm kept clear round it"
            named.append((words, owner("margin", (ref, rules.margins[ref]))))
        LOG.placed[id(board.parts[ref])] = {
            "near": near,
            "rules": named,
            "at": said,
            "others": _angles(board, ref),
        }


def _words(args: tuple) -> tuple[str, ...]:
    """A rule's arguments as placer.Rules keeps them: 1 and 1.0, and pin 5 and "5", are the same."""
    return tuple(f"{a:g}" if isinstance(a, (int, float)) else str(a) for a in args)


def _angles(board, ref: str) -> list[str]:
    """What the part costs where it stands at each other angle it may take: the placer tries each. Its cost
    is mm of airwire, with a penalty for a rule missed (placer.NEAR_PENALTY, ESCAPE_PENALTY)."""
    x, y, rot = board.at[ref]
    board.take(ref)
    taken = board.cost(ref, x, y, rot)
    out = []
    for other in board.angles[ref]:
        if abs(other - rot) < EPS:
            continue
        if not board.legal(ref, x, y, other):
            why = "breaks a courtyard, outline, keep-out or clearance rule"
        else:
            why = f"costs {board.cost(ref, x, y, other):.2f} against {taken:.2f}"
        out.append(f"{other:g} degrees at the same place: {why}")
    board.put(ref, x, y, rot)
    return out


# ---------------------------------------------------------------- the entries


def _piece(name: str) -> str:
    return quote(name, safe=",-._~()")


def entry(  # noqa: PLR0913
    stage: str,
    key: str | tuple[str, ...],
    what: str,
    reason: str,
    source: tuple[str, str] | None,
    refs=(),
    nets=(),
    widths=(),
    alternatives=(),
    command: str = "design",
) -> dict:
    """1 decision. `key` is what it is about: a name, or several from the outer to the inner. An empty
    source text is no source."""
    if stage not in STAGES:
        raise ValueError(f"decisions: {stage!r} is no stage; the stages are {', '.join(STAGES)}")
    names = key.split("/") if isinstance(key, str) else key
    if source is not None and source[0] not in KINDS:
        raise ValueError(f"decisions: {source[0]!r} is no kind of source; the kinds are {', '.join(KINDS)}")
    return {
        "id": "/".join([stage.replace(" ", "-"), *(_piece(n) for n in names)]),
        "stage": stage,
        "command": command,
        "what": what,
        "reason": reason,
        "source": {"kind": source[0], "text": source[1]} if source is not None and source[1] else None,
        "alternatives": list(alternatives),
        "refs": list(refs),
        "nets": [n.removeprefix("/") for n in nets],
        "widths_mm": list(widths),
    }


SUBJECT = re.compile(r"([A-Za-z_]+\d\w*(?:, [A-Za-z_]+\d\w*)*): ")
PASSED = re.compile(r"(\S*) ?(?:is )?passed over: (.+)")
QUANTITY = re.compile(r"([^\s=:;,]+) =")


def read_sum(line: str) -> tuple[list[str], str, str]:
    """A block's line: the parts it is about, its text without its sources, and the sources, which stand in
    square brackets. A bracket that does not close is text."""
    text, sources, depth, begin = [], [], 0, 0
    last = 0
    for i, c in enumerate(line):
        if c == "[":
            if depth == 0:
                begin = i
            depth += 1
        elif c == "]" and depth:
            depth -= 1
            if depth == 0:
                text.append(line[last:begin].rstrip())
                sources.append(line[begin + 1 : i])
                last = i + 1
    text.append(line[last:])
    said = "".join(text)
    found = SUBJECT.match(said)
    return (found.group(1).split(", ") if found else []), said, "; ".join(dict.fromkeys(sources))


def _sums(log: Log, refs: set[str]) -> tuple[list[dict], dict[str, list[str]], dict[str, list[dict]]]:
    """The entries of the blocks' sums, the parts each passed over, and each part's entries."""
    out, passed, about = [], {}, {}
    seen: set[str] = set()
    for name, sums, _, _ in log.blocks:
        for line in sums:
            if line in seen:  # a block joined of others repeats their lines
                continue
            seen.add(line)
            parts, text, source = read_sum(line)
            said = text[len(", ".join(parts)) + 2 :] if parts else text
            found = PASSED.match(said)
            if parts and found:
                words = f"{found.group(1)}: {found.group(2)}" if found.group(1) else found.group(2)
                for ref in parts:
                    passed.setdefault(ref, []).append(words + (f" [{source}]" if source else ""))
                continue
            quantity = QUANTITY.match(said)
            if parts:
                key = (",".join(parts), *([quantity.group(1)] if quantity else []))
            else:
                head = ":".join(text.split(":")[:2])[:60]
                key = (re.sub(r"[^A-Za-z0-9]+", "-", head).strip("-").lower(),)
            made = entry(
                "block value", key, text, f"worked out by the {name} block", ("document", source),
                refs=[p for p in parts if p in refs],
            )  # fmt: skip
            out.append(made)
            for ref in parts:
                about.setdefault(ref, []).append(made)
    return out, passed, about


def _design_said(origin: Origin) -> tuple[str, str]:
    return ("design", origin.line)


def _parts(log: Log, d, passed: dict, about: dict) -> list[dict]:
    from_block = {id(p): (name, rows) for name, _, rows, held in log.blocks for p in held}
    out = []
    for part in d.parts:
        ref = part.ref
        lib = part.footprint.lib_id if part.footprint else "no footprint"
        sheet = part.datasheet if part.datasheet not in ("", "~") else ""
        _, origin, _ = log.added.get(id(part), (part, Origin(line=log.design.name), None))
        where, missed = log.picks.get(ref, ("", []))
        others = [*missed, *passed.get(ref, [])]
        if id(part) not in from_block:
            source = ("document", sheet) if sheet else _design_said(origin)
            reason = "the design file adds it with this value and footprint"
            if origin.tool:
                source, reason = ("document", sheet), f"tools/{origin.tool} adds it"
            what = f"{ref} is {part.value}, {part.symbol.lib_id} on {lib}"
            out.append(entry("part pick", (ref,), what, reason, source, [ref], alternatives=others))
            continue
        name, rows = from_block[id(part)]
        row = next((r for r in rows if (r.value, r.footprint) == (part.value, lib)), None)
        bought = f"{row.maker} {row.mpn}, {part.value}" if row else part.value
        sums = about.get(ref, [])
        texts = [e["source"]["text"] for e in sums if e["source"]]
        cited = "; ".join(dict.fromkeys([*([where] if where else []), *texts])) or sheet
        reason = f"the {name} block took it"
        named = [e for e in sums if row and row.mpn in e["what"]]
        if named:
            reason += f": {named[0]['what']}"
        if sums:
            reason += f" (worked out in {', '.join(e['id'] for e in sums)})"
        out.append(
            entry("part pick", (ref,), f"{ref} is {bought} on {lib}", reason, ("document", cited), [ref],
                  alternatives=others)
        )  # fmt: skip
    return out


def _is_at(a, b) -> bool:
    return a is not None and b is not None and math.hypot(a[0] - b[0], a[1] - b[1]) < EPS


def _box(p) -> tuple[float, float, float, float]:
    return (p.x1, p.y1, p.x2, p.y2)


def _stands(d, part, near: tuple | None, boxes: list) -> tuple[float, str, str, str] | None:
    """How far a part stands from the pin its rule names, or, with no rule, from the nearest pin on 1 of its
    nets (ground left out) of a part with more pads: (mm, ref, pin, net), copper to copper."""
    import placer

    own = [b for b in boxes if b.ref == part.ref]
    if near:
        pins = [b for b in boxes if b.ref == near[0] and b.number == near[1]]
        same = [b for b in own if b.net and pins and b.net == pins[0].net] or own
        pairs = [(a, b) for a in same for b in pins]
    else:
        size = {p.ref: len(p.footprint.pads) for p in d.parts if p.footprint}
        pairs = [
            (a, b)
            for a in own
            for b in boxes
            if a.net
            and a.net == b.net
            and size[b.ref] > size[part.ref]
            and not placer._is_ground(d, a.net.removeprefix("/"))
        ]
    if not pairs:
        return None
    mm, a, b = min(
        ((placer._gap(_box(a), _box(b)), a, b) for a, b in pairs),
        key=lambda t: (round(t[0], 6), placer._natural(t[2].ref), placer._natural(t[2].number)),
    )
    return mm, b.ref, b.number, b.net.removeprefix("/")


def _places(log: Log, d) -> list[dict]:
    from_block = {id(p): name for name, _, _, held in log.blocks for p in held}
    boxes = d.pad_boxes()
    out = []
    for part in d.parts:
        ref = part.ref
        if not (part.on_board and part.pcb_at):
            continue
        by = log.placed.get(id(part))
        _, origin, at = log.added.get(id(part), (part, Origin(line=log.design.name), part.pcb_at))
        stands = _stands(d, part, by["near"] if by else None, boxes)
        gap = f" {stands[0]:.2f} mm from {stands[1]} pin {stands[2]} ({stands[3]})," if stands else ""
        what = (
            f"{ref} placed{gap} at ({part.pcb_at[0]:g}, {part.pcb_at[1]:g}), {part.pcb_rot:g} degrees, "
            f"{part.pcb_layer}"
        )
        source: tuple[str, str] | None = None
        others: list[str] = []
        if by:
            words = [f"{text}{f', a rule of the {who} block' if who else ''}" for text, who in by["rules"]]
            least = "the least airwire among the legal places tried"
            reason = f"{'; '.join(words)}; then {least}" if words else f"no rule names it: {least}"
            if any(not who for _, who in by["rules"]):
                source = ("design", f"the placer rules at {by['at']}")
            others = by["others"]
        elif not _is_at(part.pcb_at, at):
            source, reason = ("design", log.design.name), "the design file moved it after it was added"
        elif id(part) in from_block:
            reason = (
                f"the {from_block[id(part)]} block's own offset from its pcb_at: no document and no "
                "placement rule sets it"
            )
        elif origin.tool:
            reason = f"tools/{origin.tool} puts it there"
        else:
            source, reason = _design_said(origin), "the design file fixes it there (pcb_at)"
        nets = [stands[3]] if stands else []
        out.append(entry("placement", (ref,), what, reason, source, [ref], nets, alternatives=others))
    return out


def _routing(d, route: dict) -> list[dict]:
    import routers

    if not route.get("chosen"):
        return []
    known = {**routers.ROUTERS, **routers.BOARD_ROUTERS}
    chosen, name = route["chosen"], route.get("router")
    auto = chosen.startswith("auto")
    label = known[name].label if name in known else "no router"
    other = "" if not auto else routers.FREEROUTING if name in routers.BOARD_ROUTERS else "tracewright"
    source = (
        (
            "rule",
            f"tools/routers.py, AUTO_CONNECTIONS: {routers.AUTO_CONNECTIONS} connections, drawn from the "
            "routes of Via's boards it lists",
        )
        if auto
        else ("command", "--router")
    )
    out = [
        entry("routing order", "router", f"routed by {label}", chosen, source,
              alternatives=[known[other].label] if other else [])
    ]  # fmt: skip
    why = {
        "pours": "a poured net and hand copper go first",
        "fan-out": "a fine-pitch part's nets go before others take the way out of its pins",
        "pairs": "the 2 nets of a pair go together",
        "rest": "every net left",
    }
    for i, stage in enumerate(route.get("stages") or [], start=1):
        nets = [n.removeprefix("/") for n in stage["nets"]]
        out.append(
            entry("routing order", ("stage", stage["stage"]), f"stage {i}: {', '.join(nets)}",
                  why.get(stage["stage"], "a stage of --order"),
                  ("rule", "tools/kicadgen.py, Design.route_stages, asked for by --order"), nets=nets)
        )  # fmt: skip
    if not route.get("stages"):
        out.append(
            entry("routing order", "nets", f"every net handed to {label} at once",
                  "the router takes the nets in an order of its own, which it does not report", None)
        )  # fmt: skip
    return out


def _mm(v: float) -> str:
    return f"{round(v, 3):g}"


def _widths(log: Log, d) -> list[dict]:
    held: dict[str, list] = {}
    for net, a, b, width, layer in d.segments:
        held.setdefault(net, []).append((math.dist(a, b), width, layer))
    fallback = type(d).__dataclass_fields__["track_width"].default
    if abs(d.track_width - fallback) > EPS:
        default = "the board's default track width", ("design", f"{log.design.name}, track_width")
    else:
        default = f"Via's default track width, {fallback:g} mm: the design sets no track_width", None

    def told(tracks: list) -> str:
        n, long = len(tracks), _mm(sum(t[0] for t in tracks))
        count = f"1 track of {long} mm" if n == 1 else f"{n} tracks of {long} mm in all"
        return f"{count} on {', '.join(sorted({t[2] for t in tracks}))}"

    out = []
    for net, tracks in held.items():
        name, spec = net.removeprefix("/"), d.class_of(net)
        width = spec["width"]
        own = [t for t in tracks if abs(t[1] - width) <= EPS]
        rest = [t for t in tracks if abs(t[1] - width) > EPS]
        origin, given = log.classes.get(spec["name"], (Origin(line=log.design.name), width))
        if spec["name"] == "Default":
            reason, source = f"no net class names it: {default[0]}", default[1]
        elif given is None and abs(width - d.track_width) <= EPS:
            reason, source = f"its class, {spec['name']}, states no width: {default[0]}", default[1]
        else:
            reason, source = f"the width of its net class, {spec['name']}", _design_said(origin)
            if given is None or abs(given - width) > EPS:
                reason += ", raised by a block's class that shares the net"
        if own:
            what = f"{name}: {width:g} mm wide, {told(own)}"
            out.append(entry("track width", (name,), what, reason, source, nets=[net], widths=[width]))
        if rest:
            widths = sorted({t[1] for t in rest})
            lines = sorted(
                {o.line for n, w, o in log.tracks if n == net and any(abs(w - x) <= EPS for x in widths)}
            )
            drawn = all(any(n == net and abs(w - x) <= EPS for n, w, _ in log.tracks) for x in widths)
            of = "the default width" if spec["name"] == "Default" else f"the width of class {spec['name']}"
            out.append(
                entry(
                    "track width",
                    (name, "other"),
                    f"{name}: {', '.join(f'{w:g}' for w in widths)} mm wide, {told(rest)}",
                    "drawn at a width of its own" if drawn else "no track the design draws has this width",
                    ("design", ", ".join(lines)) if drawn else None,
                    nets=[net],
                    widths=widths,
                    alternatives=[f"{width:g} mm, {of}"],
                )
            )
    return out


def _vias(log: Log, d, route: dict) -> list[dict]:
    left: dict[str, list] = {}
    for net, at, _, _ in d.vias:
        left.setdefault(net, []).append(at)

    def take(net: str, at) -> bool:
        spot = next((p for p in left.get(net, []) if _is_at(p, at)), None)
        if spot is None:
            return False
        left[net].remove(spot)
        return True

    def spots(net: str, held: list) -> str:
        shown = ", ".join(f"({x:g}, {y:g})" for x, y in held[:SHOWN])
        more = f" and {len(held) - SHOWN} more" if len(held) > SHOWN else ""
        return f"{net.removeprefix('/')}: {len(held)} via{'s' if len(held) > 1 else ''} at {shown}{more}"

    out = []
    pour = ("rule", "tools/kicadgen.py, stitch_zones: every pad of a pour joined to its main piece")
    for s in d.stitches:
        if take(s["net"], s["at"]):
            name = s["net"].removeprefix("/")
            pads = [str(p) for p in s["pads"]]
            why = f"tracks cut {', '.join(pads) or 'a piece'} off from the pour on {s['layer']}"
            key = (name, "stitch", pads[0] if pads else f"{s['at'][0]:g},{s['at'][1]:g}")
            out.append(
                entry("layer change", key, spots(name, [s["at"]]), why, pour,
                      sorted({p.partition(".")[0] for p in pads}), [name])
            )  # fmt: skip
    for net, at, pad in log.reserved:
        if take(net, at):
            name = net.removeprefix("/")
            why = f"set beside {pad} before the last route: the route before cut it off from its pour"
            out.append(
                entry("layer change", (name, "reserved", pad), spots(name, [at]), why, pour,
                      [pad.partition(".")[0]], [name])
            )  # fmt: skip
    hand: dict[str, list] = {}
    for net, at, origin in log.vias:
        if take(net, at):
            hand.setdefault(net, []).append((at, origin))
    for net, held in hand.items():
        name = net.removeprefix("/")
        lines = ", ".join(sorted({o.line for _, o in held if o.line}))
        what = spots(net, [at for at, _ in held])
        why = "the design file places them"
        out.append(entry("layer change", (name, "hand"), what, why, ("design", lines), nets=[net]))
    for net, held in left.items():
        if held:
            name = net.removeprefix("/")
            why = (
                f"{route.get('router') or 'the router'} changed layers there on its own search"
                if route
                else "no call of d.via places them"
            )
            what = spots(net, held)
            out.append(entry("layer change", (name, "router"), what, why, None, nets=[net]))
    return out


def _fab_source(name: str) -> str:
    """A fab's rule file with the page it was read from, as its first lines name it."""
    import kicadgen

    path = kicadgen.fab_rules(name)
    text = path.read_text(encoding="utf-8")
    at = f"rules/{path.name}" if path.parent == kicadgen.FAB_DIR else path.name
    page = re.search(r"https?://[^\s,;)\"]+", text)
    read = re.search(r"\bread (\d{4}-\d{2}-\d{2})", text)
    return (
        at + (f": {page.group(0).rstrip('.')}" if page else "") + (f", read {read.group(1)}" if read else "")
    )


def _overrides(log: Log, d, route: dict) -> list[dict]:
    bare = copy.copy(d)
    bare.rules = {}
    fab_held = bare.board_rules()
    bare.fab = ""
    own = bare.board_rules()

    def shown(v) -> str:
        return f"{v:g}" if isinstance(v, (int, float)) and not isinstance(v, bool) else str(v)

    out = []
    for key, value in d.rules.items():
        before = shown(fab_held[key]) if key in fab_held else "no value"
        what = f"{key} is {shown(value)} in place of {before}"
        source = ("design", f"{log.design.name}, rules")
        out.append(entry("rule override", (key,), what, "the design sets it", source, alternatives=[before]))
    for key, value in fab_held.items():
        if key not in d.rules and value != own[key]:
            what = f"{key} is {shown(value)} in place of {shown(own[key])}"
            source = ("document", _fab_source(d.fab))
            out.append(
                entry("rule override", ("fab", key), what, f"the least {d.fab} makes", source,
                      alternatives=[shown(own[key])])
            )  # fmt: skip
    for name, mm in (route.get("raised_classes") or {}).items():
        what = f"class {name} is routed at a clearance of {mm:g} mm"
        why = "a rule of the project's rule file asks more than the class, and the router reads no rule file"
        source = ("rule", f"the project's rule file{f', from rules/{d.fab}.kicad_dru' if d.fab else ''}")
        out.append(entry("rule override", ("raised", name), what, why, source))
    for net, why in d.defined_nets.items():
        what = f"{net} is taken as held at a level"
        source = ("design", f"{log.design.name}, defined_nets")
        out.append(entry("rule override", ("held", net), what, why, source, nets=[net]))
    for ref, why in d.not_simulated.items():
        what = f"{ref} is left out of the simulation"
        source = ("design", f"{log.design.name}, no_sim")
        out.append(entry("rule override", ("not-simulated", ref), what, why, source, [ref]))
    return out


def compose(d, summary: dict) -> dict:
    """Every entry of the run: from the notes, the design as it stands and `workcenter design`'s summary."""
    log = LOG
    if log is None:
        raise RuntimeError("decisions: no log is started")
    if log.faults:
        raise RuntimeError(f"a note failed: {log.faults[0]}")
    route = summary.get("route") or {}
    sums, passed, about = _sums(log, {p.ref for p in d.parts})
    entries = _apart(
        [
            *_parts(log, d, passed, about),
            *sums,
            *_places(log, d),
            *_routing(d, route),
            *_widths(log, d),
            *_vias(log, d, route),
            *_overrides(log, d, route),
        ]
    )
    return _document({"design": {"design": log.design.name, "name": d.name}}, entries)


def _apart(entries: list[dict]) -> list[dict]:
    """The second entry of 1 id takes /2, the third /3."""
    seen: dict[str, int] = {}
    for e in entries:
        n = seen[e["id"]] = seen.get(e["id"], 0) + 1
        if n > 1:
            e["id"] += f"/{n}"
    return entries


# ---------------------------------------------------------------- the file


def _order(e: dict) -> tuple:
    words = re.findall(r"\d+|\D+", e["id"])
    return STAGES.index(e["stage"]), [(0, int(w), "") if w.isdigit() else (1, 0, w) for w in words]


def _document(runs: dict, entries: list[dict]) -> dict:
    return {
        "schema": SCHEMA,
        "runs": runs,
        "no_source": sum(e["source"] is None for e in entries),
        "decisions": sorted(entries, key=_order),
    }


def load(build: Path) -> dict:
    """The log of an output folder; FileNotFoundError where there is none, ValueError where it is not one."""
    path = Path(build) / FILE
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (json.JSONDecodeError, UnicodeDecodeError) as exc:
        raise ValueError(f"{FILE} is not JSON: {exc}") from None
    if not isinstance(data, dict) or data.get("schema") != SCHEMA:
        raise ValueError(f"{FILE} is not a decision log of schema {SCHEMA}")
    entries = data.get("decisions")
    if (
        not isinstance(entries, list)
        or not isinstance(data.get("runs"), dict)
        or not all(isinstance(e, dict) and set(e) == set(FIELDS) and e["stage"] in STAGES for e in entries)
    ):
        raise ValueError(f"{FILE} holds an entry with other fields than {', '.join(FIELDS)}")
    return data


def _sha(path: Path) -> str:
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def save(build: Path, runs: dict, entries: list[dict]) -> dict:
    """Write 1 command's entries (`runs` names it) in place of its last run's; another command's stay."""
    import hostos

    build = Path(build)
    try:
        old = load(build)
    except (FileNotFoundError, ValueError):
        old = {"runs": {}, "decisions": []}
    kept_runs = {k: v for k, v in old["runs"].items() if k not in runs}
    # The stock's picks are of 1 schematic: a design written since with another one drops them.
    sheet = runs.get("design", {}).get("schematic")
    held = kept_runs.get("stock", {}).get("schematic")
    if sheet and held and sheet != held:
        del kept_runs["stock"]
    kept = [e for e in old["decisions"] if e["command"] in kept_runs]
    data = _document({**kept_runs, **runs}, [*kept, *entries])
    build.mkdir(parents=True, exist_ok=True)
    hostos.write_text(build / FILE, json.dumps(data, indent=1, sort_keys=False) + "\n")
    return data


def finish(d, summary: dict, out_dir: Path) -> dict:
    """The end of `workcenter design`: the log of the board it wrote, and what the summary says of it. A
    route whose board was not kept writes none: the log there is belongs to the board that stays. A fault
    of this module is 1 line and no log, never the design's failure."""
    route = summary.get("route") or {}
    unkept = next((k for k in UNKEPT if route.get(k) is not None), None)
    if unkept or not summary.get("files"):
        return {"kept": "no log written: this run's board was not kept"}
    path = Path(out_dir) / "build" / FILE
    try:
        data = compose(d, summary)
        run = data["runs"]["design"]
        pcb, sheet = (Path(out_dir) / f"{d.name}.{ext}" for ext in ("kicad_pcb", "kicad_sch"))
        run |= {"board": {"file": pcb.name, "sha256": _sha(pcb)}, "schematic": _sha(sheet)}
        data = save(path.parent, data["runs"], data["decisions"])
    except Exception as exc:  # noqa: BLE001  the board is written and judged: its log is not its verdict
        path.unlink(missing_ok=True)
        return {"failed": f"{type(exc).__name__}: {exc}"}
    own = [e for e in data["decisions"] if e["command"] == "design"]
    return {"file": str(path), "entries": len(own), "no_source": sum(e["source"] is None for e in own)}


def said(found: dict) -> str:
    """The line `workcenter design` prints of it."""
    if "entries" not in found:
        return f"decisions: {found.get('kept') or 'not logged: ' + found['failed']}"
    return f"decisions: {found['entries']}, {found['no_source']} with no source  (build/{FILE})"


def stock_picks(sheet: Path | None, build: Path, snapshot: dict, made) -> None:
    """`workcenter stock` found each line's part in stock: which part, and those it did not take. The text is
    the one the timing log takes, with no count and no price: a supplier's figures stay in stock.json. A
    fault here is 1 line on stderr, never the stock's verdict."""
    try:
        runs = {"stock": {"schematic": _sha(sheet)} if sheet else {}}
        save(build, runs, _apart(_stock_entries(snapshot, made)))
    except Exception as exc:  # noqa: BLE001
        print(f"decisions: not logged: {type(exc).__name__}: {exc}", file=sys.stderr)


def _stock_entries(snapshot: dict, made) -> list[dict]:
    entries = []
    for line, judged in zip(snapshot["lines"], made.lines, strict=True):
        if judged.state != "pass":
            continue
        taken = next((p["mpn"] for p in line["parts"] if f"({p['mpn']}" in judged.kept), "")
        others = []
        for p in line["parts"]:
            if p["mpn"] == taken:
                continue
            if p["role"] == "primary":
                why = "no source that answered has the quantity, or each calls it on its way out"
            elif p["approved"] == "yes":
                why = "an approved alternate, not needed"
            else:
                why = f"not approved: {p['why']}"
            others.append(f"{p['mpn']}: {why}")
        entries.append(
            entry(
                "part pick",
                ("stock", line["refs"][0] if line["refs"] else line["value"]),
                judged.kept,
                "the first of the line's part and its approved alternates a source holds in the quantity",
                ("rule", f"stock.json, the answer of {judged.source}"),
                line["refs"],
                alternatives=others,
                command="stock",
            )
        )
    return entries


# ---------------------------------------------------------------- what the log covers


def of_track(log: dict, net: str, width: float) -> list[dict]:
    """The entries of a track of the board, by its net (as the board or as the design names it) and width."""
    name = net.removeprefix("/")
    return [
        e
        for e in log["decisions"]
        if e["stage"] == "track width"
        and name in e["nets"]
        and any(abs(w - width) <= EPS for w in e["widths_mm"])
    ]


def of_part(log: dict, ref: str) -> list[dict]:
    return [e for e in log["decisions"] if ref in e["refs"]]


def uncovered(log: dict, copper: dict) -> dict:
    """What a board (kicadgen.board_copper) holds that no entry is about: parts by reference, tracks by net
    and width. A footprint with no reference is no part."""
    parts = [ref for ref, _, _ in copper["footprints"] if ref and not of_part(log, ref)]
    tracks = sorted({(net, w) for net, _, _, w, _ in copper["segments"] if not of_track(log, net, w)})
    return {"parts": parts, "tracks": [f"{net.removeprefix('/')} at {w:g} mm" for net, w in tracks]}


# ---------------------------------------------------------------- the command


def lines_of(e: dict) -> list[str]:
    source = f"source: {e['source']['text']} ({e['source']['kind']})" if e["source"] else "NO SOURCE"
    return [
        e["id"],
        f"    {e['what']}",
        f"    why: {e['reason']}",
        f"    {source}",
        *(f"    not taken: {a}" for a in e["alternatives"]),
    ]


def cmd_decisions(args, cli) -> int:
    folder = Path(args.project).resolve()
    folder = folder.parent if folder.is_file() else folder
    build = Path(args.out).resolve() if args.out else folder / "build"
    try:
        log = load(build)
    except (OSError, ValueError) as exc:
        absent = isinstance(exc, FileNotFoundError)
        why = f"no {build / FILE}: `workcenter design` writes it" if absent else f"{build / FILE}: {exc}"
        print(json.dumps({"error": why}) if args.json else f"decisions: {why}")
        return cli.EXIT_SKIP if absent else cli.EXIT_FAIL
    wanted = [
        e
        for e in log["decisions"]
        if (not args.part or args.part in e["refs"])
        and (not args.net or args.net.removeprefix("/") in e["nets"])
        and (not args.stage or args.stage == e["stage"])
        and (not args.id or args.id == e["id"])
        and (not args.no_source or e["source"] is None)
    ]
    board = log["runs"].get("design", {}).get("board")
    pcb = build.parent / board["file"] if board else None
    notes, lacks = [], None
    if pcb is not None and pcb.is_file():
        import kicadgen

        if _sha(pcb) != board["sha256"]:
            notes.append(f"{pcb.name} has changed since the log was written: run `workcenter design` again")
        else:
            copper = kicadgen.board_copper(pcb)
            lacks = uncovered(log, copper)
            held = f"{pcb.name}, {len(copper['footprints'])} parts and {len(copper['segments'])} tracks"
            missing = [*lacks["parts"], *lacks["tracks"]]
            notes.append(
                f"{held}: no entry for {', '.join(missing)}"
                if missing
                else f"{held}: every part and every track has an entry"
            )
    if args.json:
        out = {"decisions": wanted, "total": len(log["decisions"]), "no_source": log["no_source"]}
        print(json.dumps({**out, "uncovered": lacks, "notes": notes}, indent=2))
        return cli.EXIT_PASS
    for e in wanted:
        print("\n".join(lines_of(e)))
    if len(wanted) < len(log["decisions"]):
        print(f"{len(wanted)} shown")
    print(f"{len(log['decisions'])} decisions, {log['no_source']} with no source")
    for stage in STAGES:
        held = [e for e in log["decisions"] if e["stage"] == stage]
        if held:
            print(f"  {stage}: {len(held)}, {sum(e['source'] is None for e in held)} with no source")
    for note in notes:
        print(note)
    return cli.EXIT_PASS


def stage_word(word: str) -> str:
    return word.replace("-", " ")


def register(sub, cli) -> None:
    """Add `decisions` to Via's parser."""
    p = sub.add_parser(
        "decisions",
        help="what the last `workcenter design` chose, each with its reason, its source and what it did not "
        "take, from build/decisions.json; a decision with no source is marked and counted. Writes nothing",
    )
    p.add_argument("project", help="project directory")
    p.add_argument("--out", help="the output folder that holds decisions.json (default <project>/build)")
    p.add_argument("--part", help="only the decisions about this part, C3")
    p.add_argument("--net", help="only the decisions about this net, +5V")
    p.add_argument("--stage", type=stage_word, choices=STAGES, help="only this stage's")
    p.add_argument("--id", help="only the entry of this id")
    p.add_argument("--no-source", action="store_true", help="only the decisions no document or rule explains")
    p.set_defaults(run=lambda args: cmd_decisions(args, cli))
