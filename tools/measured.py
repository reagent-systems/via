"""`workcenter measured`: a built board's bench readings against what its simulation predicted.

`--template` writes <project>/measurements.csv: a row for each deck measure that a probe can read on the
board (as `workcenter measure` plans it, tools/measureplan.py), and one for each test point no deck reads.
A person fills the columns of BENCH: the board's serial, the date, the ambient, the condition, the value,
the instrument. The command then runs SIM and gives each reading 1 verdict:

    inside-envelope  inside the span the corners predicted, and inside the bound
    model-off        inside the bound and outside the envelope, by `off`: the model is wrong, not the board
    outside-bound    outside the bound, by `off`: the board fails
    no-envelope      inside the bound, and the deck ran no corners, so the model is not judged
    not-predicted    a point no deck reads: recorded, held to nothing
    not-judged       taken where the envelope or the bound does not hold; `why` says which

No reading is invented and no column is filled in for whoever measured: a value with no serial, date,
ambient, condition or instrument is not taken, and with no value there is no record.

THE RECORD, <project>/measured.json, is committed beside measurements.csv. A checker of what a README
says reads it through `evidence(folder, deck, measure)`, which starts no engine:

    format         "workcenter measured 1"
    design         {"file": the board file, "sha256"}
    measurements   {"file": "measurements.csv", "sha256"}
    sim            {"status", "summary", "files": {"sim/<name>": sha256}}: the SIM run it was held to
    test_data      true when a row says TEST DATA: such a record is evidence of nothing
    unmeasured     the count of rows with no value
    readings       a list, 1 object a reading:
      what         1 line that names the reading: deck, measure, pad, board
      serial, date, ambient_c, condition, instrument, note    as the person wrote them
      design       "pcb-" and the first 12 digits of the SHA256 of the board file the reading was taken on
      current      whether that is the board file as it is now; false: kept from an earlier design
      deck, measure, node, against                            "" deck and measure for a test point
      value, unit  in V, A, s, Hz, dB or rad with no prefix; unit "deck": in the deck's own scale
      predicted    the deck's value as written, or null
      envelope     [least, greatest] over the deck as written and its corners, or null
      envelope_at  the 2 runs that gave them
      bound        {"min", "max", "source", "req", "at"} of the expect file, or null
      verdict, off, why                                       `off` in `unit`, negative below the edge
      compared     the day this prediction was first held to the reading
      history      earlier {"predicted", "envelope", "bound", "verdict", "off", "compared"}, oldest first:
                   a prediction changed after the reading is a fit, and the first one stays on the record

Standard library only, as the CLI is.
"""

from __future__ import annotations

import csv
import datetime
import hashlib
import io
import json
import math
import re
from pathlib import Path

import clock
import measureplan

FILE = "measurements.csv"
RECORD = "measured.json"
FORMAT = "workcenter measured 1"
TEST_DATA = "TEST DATA"
# The columns the template fills, and those only whoever measured can fill.
TOLD = ("deck", "measure", "node", "against", "reads", "set", "use", "design", "unit")
BENCH = ("serial", "date", "ambient_c", "condition", "value", "instrument", "note")
COLUMNS = TOLD + BENCH
ASKED = ("serial", "date", "ambient_c", "condition", "instrument")  # what a value needs beside it
NUMBER = re.compile(r"[-+]?(?:\d+\.?\d*|\.\d+)(?:[eE][-+]?\d+)?", re.ASCII)
# The prefix keeps a spreadsheet from reading 12 digits, or 1234e5678901, as a number.
DESIGN = re.compile(r"pcb-[0-9a-f]{12}")
PREFIX = {
    "": 1.0,
    "p": 1e-12,
    "n": 1e-9,
    "u": 1e-6,
    "\u00b5": 1e-6,
    "\u03bc": 1e-6,
    "m": 1e-3,
    "k": 1e3,
    "M": 1e6,
    "G": 1e9,
}
UNITS = {p + u: (u, s) for u in ("V", "A", "s", "Hz") for p, s in PREFIX.items()}
UNITS |= {"dB": ("dB", 1.0), "rad": ("rad", 1.0), "deck": ("deck", 1.0)}
SAID = {
    "inside-envelope": "IN ENVELOPE",
    "model-off": "MODEL OFF",
    "outside-bound": "BOARD FAILS",
    "no-envelope": "NO ENVELOPE",
    "not-predicted": "NOT PREDICTED",
    "not-judged": "NOT JUDGED",
}
# 2 runs of 1 deck on 2 machines differ in the last digits ngspice prints: not a changed prediction.
SAME = 1e-4


class Refusal(ValueError):
    """A file this command does not take: the line that says why."""


def unit(text: str) -> tuple[str, float] | None:
    """A unit as a person writes it: (the unit with no prefix, its scale), or None."""
    return UNITS.get(text.strip())


def _num(x: float) -> str:
    return f"{x:.7g}"


def _with(x: float, base: str) -> str:
    return _num(x) if base == "deck" else f"{_num(x)} {base}"


def _sha(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def judge(value: float, bound: dict, envelope: dict | None) -> tuple[str, float, str]:
    """1 reading's verdict, how far it is past the edge that gave it, and why when the verdict alone does
    not say. A bound comes first: a board outside it fails, whatever the model said."""
    low, high = bound.get("min"), bound.get("max")
    over = 0.0
    if low is not None and value < low:
        over = value - low
    elif high is not None and value > high:
        over = value - high
    if over and bound.get("at") == "nominal":
        return "not-judged", over, "outside a bound its expect file holds as written only, for no real part"
    reached = envelope is not None and envelope["min"] <= value <= envelope["max"]
    if over:
        return "outside-bound", over, "the corners reach this value too" if reached else ""
    if envelope is None:
        return "no-envelope", 0.0, "the deck ran no corners"
    if reached:
        return "inside-envelope", 0.0, ""
    edge = envelope["min"] if value < envelope["min"] else envelope["max"]
    return "model-off", value - edge, ""


# -- the template ---------------------------------------------------------------------------------------


def _printed(deck: str) -> set[str]:
    """The measures a deck gives 1 value for: each `meas`, and each `let` of an operating point that a
    `print` names. A `let` over a sweep or a transient is a whole curve."""
    metered, single, shown = set(), set(), set()
    analysis = ""
    for line in measureplan._lines(deck):
        words = line.lower().split()
        head = words[0].lstrip(".")
        if head in measureplan.ANALYSES:
            analysis = head
        elif head in ("meas", "measure") and len(words) > 2:
            metered.add(words[2])
        elif head == "let" and "=" in line and analysis == "op":
            single.add(line[3:].split("=", 1)[0].strip().lower())
        elif head == "print":
            shown.update(words[1:])
    return metered | (single & shown)


def _negated(deck: str, name: str) -> bool:
    """Whether a measure is the opposite of the voltage it reads: `let v = -v(out)`, through the `let`
    and `meas` lines it is worked from. A scaled measure is in the deck's own scale, sign and all, and a
    crossing is a time or a frequency."""
    made: dict[str, str] = {}
    for line in measureplan._lines(deck):
        words = line.split()
        head = words[0].lower().lstrip(".")
        if head == "let" and "=" in line:
            left, right = line[3:].split("=", 1)
            made[left.strip().lower()] = right.strip().lower()
        elif head in ("meas", "measure") and len(words) > 4 and words[3].lower() not in ("when", "trig"):
            made[words[2].lower()] = words[4].lower()
    turned = False
    seen: set[str] = set()
    while name in made and name not in seen:
        seen.add(name)
        bare = [t for t in re.findall(r"\w+\([^)]*\)|\w+|\S", made[name]) if t not in "()"]
        if len(bare) == 2 and bare[0] in "+-":
            turned ^= bare[0] == "-"
        elif len(bare) != 1:
            break
        name = bare[-1]
    return turned


def _expected_unit(found: dict | None) -> str:
    """The unit a measure's reading is written in: its own, or the deck's scale where none is known."""
    return (found or {}).get("unit") or "deck"


def deck_plan(name: str, deck: str, bounds: dict, nets: dict) -> list[dict]:
    """measureplan's rows for every bound of a deck and every measure it prints with none, the probes
    swapped where the deck reads the opposite of the voltage at the pad."""
    found = measureplan.measures(deck)
    printed = _printed(deck)
    asked = {n: bounds.get(n, {}) for n in [*bounds, *(n for n in found if n in printed and n not in bounds)]}
    rows = turned(deck, measureplan.plan_rows(name, found, asked, {}, nets))
    for row in rows:
        row["bounded"] = row["measure"] in bounds
    return rows


def turned(deck: str, rows: list[dict]) -> list[dict]:
    """measureplan's rows of 1 deck, the 2 probes swapped where a measure is the opposite of its voltage."""
    for row in rows:
        if row["planned"] and _negated(deck, row["measure"]):
            row["probe"], row["reference"] = row["reference"], row["probe"]
    return rows


def template_rows(decks: dict[str, tuple[str, dict]], nets: dict, design: str) -> tuple[list[dict], list]:
    """The template's rows, and (deck, measure, why) for each bound no probe can read."""
    rows, left, read = [], [], set()
    for name, (deck, bounds) in decks.items():
        found = measureplan.measures(deck)
        sources = "; ".join(f"{s['name']} {s['value']}".strip() for s in measureplan.sources(deck))
        for p in deck_plan(name, deck, bounds, nets):
            if not p["planned"]:
                if p["bounded"]:
                    left.append((name, p["measure"], p["why"]))
                continue
            read.update((p["probe"], p["reference"]))
            told = {
                "deck": name,
                "measure": p["measure"],
                "node": p["probe"],
                "against": p["reference"],
                "reads": f"{p['measure']} = {found[p['measure']]['reads']}",
                "set": "; ".join(t for t in (sources, *p["conditions"]) if t),
                "use": p["instrument"],
                "unit": _expected_unit(found[p["measure"]]),
            }
            rows.append(told)
    ground = measureplan.test_point("0", nets)
    for net in sorted(nets):
        pads = [p for p in nets[net] if re.match(r"TP\d*\b", p)]
        if not pads or (ground and net == ground[0]) or any(r.endswith(f"({net})") for r in read):
            continue
        pad = min(pads, key=measureplan._pad_key)
        against = f"{ground[1]} ({ground[0]})" if ground else ""
        rows.append({"node": f"{pad} ({net})", "against": against, "use": "DC voltmeter", "unit": "V"})
    empty = dict.fromkeys(COLUMNS, "")
    return [{**empty, **r, "design": design} for r in rows], left


HEAD = """\
# Bench readings, 1 a row. Written by `workcenter measured --template`; the values are whoever measured's.
# Fill serial, date (yyyy-mm-dd), ambient_c, condition (the supply and load as set), value and instrument
# (the one used, by make and model). Copy a row for a second board or a second condition.
# `unit` takes a prefix (mV, us, kHz); `deck` is the scale of the deck's own expression, in `reads`.
# A row with no value is not measured. A row with no deck is a point no simulation predicts.
"""


def template(rows: list[dict]) -> str:
    out = io.StringIO()
    out.write(HEAD)
    writer = csv.DictWriter(out, COLUMNS, lineterminator="\n")
    writer.writeheader()
    writer.writerows(rows)
    return out.getvalue()


# -- the file of readings -------------------------------------------------------------------------------


def read_file(path: Path) -> list[dict]:
    """The rows of measurements.csv, each with its `line`; a Refusal for a file that is no such table."""
    try:
        text = path.read_bytes().decode("utf-8-sig")
    except (OSError, UnicodeDecodeError) as exc:
        raise Refusal(f"{path.name}: {exc}") from exc
    # A comment's line stays as an empty one, so that each row keeps its line of the file.
    lines = ["" if raw.lstrip().startswith("#") else raw for raw in text.splitlines()]
    reader = csv.reader(lines)
    header: list[str] = []
    rows = []
    for cells in reader:
        if not any(c.strip() for c in cells):
            continue
        if not header:
            header = [c.strip() for c in cells]
            for column in COLUMNS:
                if column not in header:
                    raise Refusal(f"{path.name}: line {reader.line_num} has no column `{column}`")
            continue
        if len(cells) > len(header):
            raise Refusal(
                f"{path.name}: line {reader.line_num} has {len(cells)} cells for {len(header)} columns: "
                "put a text that holds a comma in quotes"
            )
        row = {name: cell.strip() for name, cell in zip(header, cells, strict=False)}
        rows.append({**dict.fromkeys(COLUMNS, ""), **row, "line": reader.line_num})
    if not header:
        raise Refusal(f"{path.name}: no header line: {','.join(COLUMNS)}")
    return rows


def reading(row: dict) -> tuple[dict, str]:
    """A row with a value as a reading, or ({}, why it is not taken)."""
    if not NUMBER.fullmatch(row["value"]):
        return {}, f"value {row['value']!r} is not a number (the unit has its own column)"
    for name in ASKED:
        if not row[name]:
            return {}, f"no {name}"
    if not NUMBER.fullmatch(row["ambient_c"]):
        return {}, f"ambient_c {row['ambient_c']!r} is not a number of degrees C"
    try:
        if not re.fullmatch(r"\d{4}-\d\d-\d\d", row["date"], re.ASCII):
            raise ValueError
        day = datetime.date.fromisoformat(row["date"])
    except ValueError:
        return {}, f"date {row['date']!r} is not a day written yyyy-mm-dd"
    # A bench a time zone ahead of this machine is a day ahead of it.
    if day > clock.wall_today() + datetime.timedelta(days=1):
        return {}, f"date {row['date']} is after today"
    if not row["node"]:
        return {}, "no node: where the probe stood"
    if not DESIGN.fullmatch(row["design"]):
        return {}, f"design {row['design']!r} is not pcb- and the first 12 digits of a board file's SHA256"
    if bool(row["deck"]) != bool(row["measure"]):
        return {}, "deck and measure go together: both, or neither for a point no deck reads"
    scale = unit(row["unit"])
    if scale is None:
        return {}, f"unit {row['unit']!r} is none of V, A, s, Hz (with p n u m k M G), dB, rad, deck"
    value = float(row["value"]) * scale[1]
    # The product of a value and a prefix carries digits nobody read: 0.3183 kHz is 318.3 Hz.
    value = float(f"{value:.12g}")
    if not math.isfinite(value):
        return {}, f"value {row['value']} is past what a number holds"
    name = f"{row['deck']} {row['measure']}".strip()
    got = {
        "what": f"{name + ' ' if name else ''}at {row['node']}, board {row['serial']}",
        **{k: row[k] for k in ("serial", "date")},
        "ambient_c": float(row["ambient_c"]),
        **{k: row[k] for k in ("condition", "instrument", "note", "design", "deck", "measure")},
        **{k: row[k] for k in ("node", "against")},
        "value": value,
        "unit": scale[0],
    }
    return got, ""


def _key(r: dict) -> tuple:
    names = ("design", "serial", "deck", "measure", "node", "against", "date", "condition")
    return (*(r.get(k) for k in names), r.get("ambient_c"))


def readings(rows: list[dict]) -> tuple[list[tuple[int, dict]], list[tuple[int, str]]]:
    """The file's readings with their lines, and the lines not taken with why."""
    taken: list[tuple[int, dict]] = []
    refused: list[tuple[int, str]] = []
    seen: dict[tuple, int] = {}
    for row in rows:
        if not row["value"]:
            continue
        got, why = reading(row)
        if not why and _key(got) in seen:
            why = (
                f"the same reading as line {seen[_key(got)]}: 1 board, point, day and condition; "
                "say in `condition` what differs"
            )
        if why:
            refused.append((row["line"], why))
            continue
        seen[_key(got)] = row["line"]
        taken.append((row["line"], got))
    return taken, refused


def is_test_data(rows: list[dict]) -> bool:
    return any(TEST_DATA in str(cell) for row in rows for cell in row.values())


def misplaced(got: dict, decks: dict[str, tuple[str, dict]], nets: dict) -> str:
    """Why a reading is not of the measure it names, or ""."""
    if not got["deck"]:
        return ""
    if got["deck"] not in decks:
        return f"no sim/{got['deck']}.cir"
    deck, bounds = decks[got["deck"]]
    found = measureplan.measures(deck).get(got["measure"])
    if not found and got["measure"] not in bounds:
        return f"sim/{got['deck']}.cir computes no measure called {got['measure']}"
    asked = _expected_unit(found)
    if got["unit"] != asked:
        said = "the deck's own scale: write `deck`" if asked == "deck" else asked
        return f"unit {got['unit']} is no {said}, which {got['measure']} is in"
    plan = next(
        (r for r in deck_plan(got["deck"], deck, bounds, nets) if r["measure"] == got["measure"]), None
    )
    if not plan or not plan["planned"]:
        return ""  # a current, or a value worked from 2: the row says where it was read
    for column, pad in (("node", plan["probe"]), ("against", plan["reference"])):
        net = pad.split(" (", 1)[1][:-1]
        if got[column] != net and not got[column].endswith(f"({net})"):
            return f"{column} {got[column]!r} is not on {net}, where {got['deck']} {got['measure']} is read"
    return ""


# -- the comparison -------------------------------------------------------------------------------------


def compare(got: dict, bounds: dict, ran: dict) -> dict:
    """A reading with its prediction and its verdict. `ran` is the SIM gate's record of its deck."""
    corners = ran.get("corners") or {}
    span = corners.get("envelope", {}).get(got["measure"], {})
    envelope = span if "min" in span and "max" in span else None
    predicted = (ran.get("measures") or {}).get(got["measure"])
    bound = bounds.get(got["measure"], {})
    out = {
        "predicted": predicted,
        "envelope": [envelope["min"], envelope["max"]] if envelope else None,
        "envelope_at": [envelope.get("min_at", ""), envelope.get("max_at", "")] if envelope else None,
        "bound": {k: bound[k] for k in ("min", "max", "source", "req", "at") if k in bound} or None,
    }
    temps = [*corners.get("temperatures", [])]
    if not got["deck"]:
        verdict = ("not-predicted", 0.0, "no deck reads this point")
    elif predicted is None and envelope is None:
        verdict = ("not-judged", 0.0, f"the deck printed no {got['measure']}")
    elif temps and not min(temps) <= got["ambient_c"] <= max(temps):
        why = f"read at {_num(got['ambient_c'])} C, and the corners ran from {_num(min(temps))} to "
        verdict = ("not-judged", 0.0, f"{why}{_num(max(temps))} C")
    else:
        verdict = judge(got["value"], bound, envelope)
    return {**got, "current": True, **out, **dict(zip(("verdict", "off", "why"), verdict, strict=True))}


HELD = ("predicted", "envelope", "bound", "verdict", "off", "compared")


def _close(a, b) -> bool:
    if isinstance(a, float | int) and isinstance(b, float | int):
        return math.isclose(a, b, rel_tol=SAME)
    if isinstance(a, list) and isinstance(b, list):
        return len(a) == len(b) and all(_close(x, y) for x, y in zip(a, b, strict=True))
    if isinstance(a, dict) and isinstance(b, dict):
        limits = ("min", "max", "at")
        return all(_close(a.get(k), b.get(k)) for k in limits)
    return a == b


def with_history(new: dict, old: dict | None, today: str) -> dict:
    """The entry with the day its prediction was first held to it, and every earlier prediction."""
    if not old or old.get("value") != new["value"]:
        return {**new, "compared": today, "history": []}
    history = old.get("history", [])
    if all(_close(new[k], old.get(k)) for k in ("predicted", "envelope", "bound", "verdict")):
        return {**new, "compared": old["compared"], "history": history}
    return {**new, "compared": today, "history": [*history, {k: old.get(k) for k in HELD}]}


def load(folder: Path) -> dict | None:
    """measured.json as it stands, None when there is none, a Refusal when it is not one."""
    path = folder / RECORD
    if not path.is_file():
        return None
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        raise Refusal(f"{RECORD}: {exc}") from exc
    if (
        not isinstance(data, dict)
        or data.get("format") != FORMAT
        or not isinstance(data.get("readings"), list)
    ):
        raise Refusal(f"{RECORD}: not a record of `{FORMAT}`")
    return data


def sim_files(folder: Path) -> dict[str, str]:
    """The SHA256 of each file of sim/: the decks, their bounds and their corners."""
    found = sorted(p for p in (folder / "sim").glob("*") if p.is_file())
    return {f"sim/{p.name}": _sha(p) for p in found}


def evidence(folder: Path, deck: str = "", measure: str = "") -> tuple[list[dict], str]:
    """The readings of a project's record that stand for the board as its files are now: (readings, "").
    With a deck and a measure, those of that measure alone. ([], why) when a sentence that says "measured"
    has nothing behind it: no record, TEST DATA, or a file changed since the comparison. Starts no engine.
    A reading outside its bound is among them: it was measured, and `verdict` says the board failed.
    Not seen here: a maker's model that changed in the library, outside sim/, and an envelope edited by
    hand in the record. Running `workcenter measured` again sees both."""
    try:
        data = load(folder)
        if data is None:
            return [], f"no {RECORD}: nothing was measured"
        if data.get("test_data") is not False:
            return [], f"{RECORD} holds {TEST_DATA}: no board was measured"
        held = {**data["sim"]["files"], data["design"]["file"]: data["design"]["sha256"]}
        held[data["measurements"]["file"]] = data["measurements"]["sha256"]
        now = {name: _sha(folder / name) if (folder / name).is_file() else "" for name in held}
        now |= sim_files(folder)
        for name in sorted(now):
            if now[name] != held.get(name):
                return [], f"{name} changed since {RECORD} was written: run `workcenter measured` again"
        rows = {_key(got): got for _, got in readings(read_file(folder / FILE))[0]}
        current = [r for r in data["readings"] if r.get("current")]
        for r in current:
            written = rows.get(_key(r))
            if written is None or any(written[k] != r.get(k) for k in written):
                return [], f"{RECORD}: {r.get('what')}: {FILE} does not hold this reading"
            span = dict(zip(("min", "max"), r["envelope"], strict=True)) if r["envelope"] else None
            if r["verdict"] not in ("not-judged", "not-predicted"):
                if r["verdict"] != judge(r["value"], r["bound"] or {}, span)[0]:
                    return [], f"{RECORD}: {r['what']}: {r['verdict']} does not hold for its own numbers"
    except Refusal as exc:
        return [], str(exc)
    except (KeyError, TypeError, AttributeError) as exc:
        return [], f"{RECORD}: not a whole record: {exc!r}"
    if deck or measure:
        current = [r for r in current if (r["deck"], r["measure"]) == (deck, measure)]
    if not current:
        return [], f"no reading of {f'{deck} {measure}'.strip() or 'this board file'}"
    return current, ""


# -- what it says ---------------------------------------------------------------------------------------


def _span(low, high, base: str) -> str:
    return measureplan.span({"min": low, "max": high, "unit": "" if base == "deck" else base})


def _name(r: dict) -> str:
    return f"{r['deck']} {r['measure']}".strip() or r["node"]


def line(r: dict) -> str:
    """1 reading's line: what was read, what was predicted, and how far apart they are."""
    base = r["unit"]
    said = f"{SAID[r['verdict']]:<13} {_name(r)}, board {r['serial']}: {_with(r['value'], base)}"
    envelope = _span(*r["envelope"], base) if r["envelope"] else "none"
    bound = _span(r["bound"].get("min"), r["bound"].get("max"), base) if r["bound"] else "none"
    side = "below" if r["off"] < 0 else "above"
    gap = f"{_with(abs(r['off']), base)} {side}"
    if r["verdict"] == "inside-envelope":
        said += f", predicted {envelope}"
    elif r["verdict"] == "model-off":
        edge = r["envelope"][0] if r["off"] < 0 else r["envelope"][1]
        share = f" ({abs(r['off'] / edge) * 100:.2g} % of that edge)" if edge else ""
        said += f" is {gap} the predicted {envelope}{share}; the bound is {bound}"
    elif r["verdict"] == "outside-bound":
        said += f" is {gap} the bound, {bound}; predicted {envelope}"
    if r["why"]:
        said += f"; {r['why']}"
    if r["history"]:
        said += f"; first compared: {r['history'][0]['verdict'].replace('-', ' ')}"
    return said


def report(data: dict, project: str, closing: str) -> str:
    """The record as a page, for a person."""
    out = [f"# Measured against predicted: {project}", "", "Written by `workcenter measured`.", ""]
    if data["test_data"]:
        out += [f"**{TEST_DATA}: no board was measured. These readings are made up.**", ""]
    out += [f"SIM: {data['sim']['status'].upper()} {data['sim']['summary']}", "", closing, ""]
    out += [
        "| Board | Measure | At | Date | Condition | Instrument | Read | Envelope | Bound | Verdict | Off |",
        "|---|---|---|---|---|---|---|---|---|---|---|",
    ]
    for r in data["readings"]:
        base = r["unit"]
        bound = _span(r["bound"].get("min"), r["bound"].get("max"), base) if r["bound"] else "none"
        cells = [
            r["serial"],
            _name(r),
            r["node"],
            r["date"],
            f"{r['condition']}, {_num(r['ambient_c'])} C",
            r["instrument"],
            _with(r["value"], base),
            _span(*r["envelope"], base) if r["envelope"] else "none",
            bound,
            SAID[r["verdict"]] + ("" if r["current"] else f" (design {r['design']}, not this one)"),
            _with(r["off"], base) if r["off"] else "",
        ]
        out.append("| " + " | ".join(str(c).replace("|", "\\|") for c in cells) + " |")
    return "\n".join(out) + "\n"


# -- the command ----------------------------------------------------------------------------------------


def _plural(n: int, one: str, many: str = "") -> str:
    return f"{n} {one if n == 1 else many or one + 's'}"


def write_template(project, out: Path, decks: dict, nets: dict) -> int:
    rows, left = template_rows(decks, nets, f"pcb-{_sha(project.pcb)[:12]}")
    for deck, measure, why in left:
        print(f"NOT IN IT     {deck} {measure}: {why}")
    path = project.dir / FILE
    if path.exists():
        # Someone's readings are in that file. The new template goes beside the build's other files.
        print(f"{path} is kept: it may hold readings")
        path = out / "measure" / FILE
        path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(template(rows).encode("utf-8"))
    print(f"{_plural(len(rows), 'row')} to fill, no value in any: {path}")
    return 0 if rows else 1


def cmd_measured(args, cli) -> int:
    project = cli.find_project(args.project)
    if not project.pcb:
        print(f"measured: no board file in {project.dir}: there is no board to measure")
        return 2
    out = cli.out_dir_for(project, args.out)
    nets = cli.fabfiles().board_facts(project.pcb.read_text(encoding="utf-8"))["nets"]
    sim_dir = project.dir / "sim"
    decks = {}
    for path in sorted(sim_dir.glob("*.cir")) if sim_dir.is_dir() else []:
        bounds, _ = cli.read_expect(sim_dir / f"{path.stem}.expect.json")
        decks[path.stem] = (path.read_text(encoding="utf-8", errors="replace"), bounds)
    if args.template:
        return write_template(project, out, decks, nets)
    path = project.dir / FILE
    if not path.is_file():
        print(f"nothing was measured: no {FILE} in {project.dir}")
        print(f"`workcenter measured {args.project} --template` writes one to fill at the bench")
        return 2
    try:
        rows = read_file(path)
        old = load(project.dir)
    except Refusal as exc:
        print(f"measured: {exc}")
        return 1
    return _held(project, out, cli, rows, old, decks, nets)


def _held(project, out: Path, cli, rows: list[dict], old: dict | None, decks: dict, nets: dict) -> int:
    """The readings held to a SIM run, the record and the report written, and the exit code."""
    test_data = is_test_data(rows)
    if test_data:
        print(f"{TEST_DATA}: {FILE} says its values are made up: no board was measured")
    taken, refused = readings(rows)
    whole = _sha(project.pcb)
    design = f"pcb-{whole[:12]}"
    mine = []
    for at, got in taken:
        why = misplaced(got, decks, nets) if got["design"] == design else ""
        if why:
            refused.append((at, why))
        else:
            mine.append(got)
    for at, why in sorted(refused):
        print(f"NOT TAKEN     {FILE} line {at}: {why}")
    unmeasured = sum(1 for r in rows if not r["value"])
    if not mine:
        print(f"nothing was measured: {_plural(unmeasured, 'row has', 'rows have')} no value")
        return 1 if refused else 2
    here = [g for g in mine if g["design"] == design]
    asked = {f"{g['deck']}.{g['measure']}" for g in here if g["deck"]}
    status, summary, ran = "not run", "no reading of this design names a deck", {}
    if asked:
        # Both ends of each envelope: a bound with 1 side has only that side's worst case searched.
        sim = cli.gate_sim(project, out, both_ways=asked)
        status, summary, ran = sim.status, sim.summary, sim.details.get("decks", {})
        print(f"SIM           {status.upper()} {summary}")
        if status not in ("pass", "fail"):
            print("nothing was compared: there is no prediction without the simulation")
            return 2 if status == "skip" else 1
    before = {_key(r): r for r in (old or {}).get("readings", [])}
    today = clock.today().isoformat()
    entries = []
    for got in mine:
        was = before.pop(_key(got), None)
        if was and was.get("value") != got["value"]:
            print(f"CHANGED       {got['what']}: {_num(was['value'])} before, {_num(got['value'])} now")
        if got in here:
            deck = got["deck"]
            new = compare(got, decks[deck][1] if deck else {}, ran.get(deck, {}))
            entries.append(with_history(new, was, today))
            print(line(entries[-1]))
            continue
        print(f"OTHER DESIGN  {got['what']}: read on {got['design']}, and this board is {design}")
        if was and was.get("value") == got["value"]:
            entries.append({**was, "current": False})
    for gone in before.values():
        print(f"REMOVED       {gone['what']}: {_num(gone['value'])} was on the record, not in {FILE} now")
    data = {
        "format": FORMAT,
        "design": {"file": project.pcb.name, "sha256": whole},
        "measurements": {"file": FILE, "sha256": _sha(project.dir / FILE)},
        "sim": {"status": status, "summary": summary, "files": sim_files(project.dir)},
        "test_data": test_data,
        "unmeasured": unmeasured,
        "readings": entries,
    }
    text = json.dumps(data, indent=2, ensure_ascii=False) + "\n"
    (project.dir / RECORD).write_bytes(text.encode("utf-8"))
    count = {v: sum(1 for r in entries if r["current"] and r["verdict"] == v) for v in SAID}
    boards = len({g["serial"] for g in here})
    closing = (
        f"{_plural(len(here), 'reading')} of this design on {_plural(boards, 'board')}: "
        f"{count['inside-envelope']} inside the envelope, {count['model-off']} with the model off, "
        f"{count['outside-bound']} outside the bound, "
        f"{count['no-envelope'] + count['not-judged']} not judged, {count['not-predicted']} not predicted; "
        f"{_plural(unmeasured, 'row has', 'rows have')} no value"
    )
    page = out / "measure" / "measured.md"
    page.parent.mkdir(parents=True, exist_ok=True)
    page.write_bytes(report(data, project.name, closing).encode("utf-8"))
    print(f"{closing}: {project.dir / RECORD}")
    if refused or status == "fail" or count["model-off"] or count["outside-bound"]:
        return 1
    judged = count["inside-envelope"] and not count["no-envelope"] and not count["not-judged"]
    return 0 if judged else 2


def register(sub, cli) -> None:
    """Add `measured` to Via's parser; it sets `run` to its handler."""
    p = sub.add_parser(
        "measured",
        help="hold a built board's bench readings (measurements.csv) to the simulation's corners and the "
        "bounds: inside the envelope, the model off and by how much, or the board outside its bound; "
        "writes measured.json",
    )
    p.add_argument("project", help="project directory or a .kicad_pro/.kicad_sch/.kicad_pcb file")
    p.add_argument("--template", action="store_true", help="write measurements.csv to fill; runs no engine")
    p.add_argument("--out", help="output directory (default <project>/build)")
    p.set_defaults(run=lambda args: cmd_measured(args, cli))
