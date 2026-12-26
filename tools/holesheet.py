#!/usr/bin/env python3
"""holesheet — a board's holes as a person sees them: the isolation sheets and the hole drawing.

    isolation sheet   1 per copper layer (`workcenter render`, `pictures`): the layer's copper, and round
                      each hole the DRC gate's hole check judged (tools/holes.py) the metal that bears there
                      (dashed) and the distance other nets' copper keeps. Copper inside that distance is
                      red, and only where the check says it is short: the sheet shows what the gate
                      measured, and judges nothing itself.
    hole drawing      `fab/hole-drawing.pdf`, which EXPORT writes for the fab: the outline, each hole that
                      is a mounting hole or has no plating, and a table that says of each its place, its
                      drill, PLATED or NOT PLATED, and what it is bonded to or that it is isolated. EXPORT
                      reads it back against the drill files.

Standard library only: the shapes come from KiCad's own geometry through tools/kicadchild.py (`sheets`),
rsvg-convert turns a sheet into a PNG, and the PDF is written here.
"""

from __future__ import annotations

import math
import re
from html import escape
from pathlib import Path

import holes
import kicadchild
import kicadgen
import legend

COPPER, WALL, METAL, ROOM, SHORT, TEXT = "#7a5230", "#ffffff", "#ffd24a", "#4ad2ff", "#ff3030", "#e8e8e8"
MARGIN = 4.0  # mm round the board on a sheet

# ---------------------------------------------------------------- the isolation sheets


def isolation(project, fab: str | None = None) -> tuple[dict[str, str], str]:
    """({layer: the sheet as SVG}, why there is none): the hole check run on the project's board, drawn.
    Raises what holes.check raises when KiCad cannot be asked."""
    found = holes.check(project.pcb, project.dir, fab or legend.fab_named(project.dir, project.name))
    if not found["holes"]:
        return {}, "no hole to judge"
    marks = [
        {
            "ref": h["ref"],
            "at": h["at"],
            "joined": h["joined"],
            "rooms": {ly: row["limit"] for ly, row in h["layers"].items()},
            "short": [ly for ly, row in h["layers"].items() if row.get("short")],
        }
        for h in found["holes"]
    ]
    shapes = kicadchild.run("sheets", {"pcb": str(project.pcb), **found["asked"], "marks": marks})
    # The child answers in the board's order, the check in the order it prints: joined by the place.
    placed = {(m["ref"], tuple(m["at"])): m for m in shapes["marks"]}
    rows = [(h, placed[(h["ref"], tuple(h["at"]))]) for h in found["holes"]]
    return {ly: sheet(ly, shapes, rows) for ly in shapes["copper"]}, ""


def sheet(layer: str, shapes: dict, rows: list[tuple[dict, dict]]) -> str:
    """1 layer's sheet; a back layer is drawn from below, as the layer images are."""
    points = [p for poly in shapes["outline"] for p in poly[0]] or [
        p for _, mark in rows for p in mark["rooms"][layer]
    ]
    x0, x1 = min(p[0] for p in points) - MARGIN, max(p[0] for p in points) + MARGIN
    y0, y1 = min(p[1] for p in points) - MARGIN, max(p[1] for p in points) + MARGIN
    back = layer.startswith("B.")
    size = min(2.2, max(0.9, (x1 - x0) / 60))  # the height of a label, mm

    def sx(x: float) -> float:
        return x0 + x1 - x if back else x

    def path(rings: list, style: str) -> str:
        d = "".join("M" + "L".join(f"{sx(x):.3f} {y:.3f}" for x, y in ring) + "Z" for ring in rings if ring)
        return f'<path d="{d}" fill-rule="evenodd" {style}/>'

    line = f'fill="none" stroke-width="{size / 9:.3f}"'
    out = [
        f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="{x0:.3f} {y0:.3f} {x1 - x0:.3f} {y1 - y0:.3f}" '
        f'width="{x1 - x0:.3f}mm" height="{y1 - y0:.3f}mm">'
    ]
    out += [path(poly, f'class="copper" fill="{COPPER}"') for poly in shapes["copper"][layer]]
    out += [path(poly, f'{line} stroke="{TEXT}"') for poly in shapes["outline"]]
    for h, mark in rows:
        row = h["layers"][layer]
        out += [path(poly, f'class="short" fill="{SHORT}"') for poly in mark["inside"].get(layer, [])]
        out.append(path([mark["wall"]], f'class="wall" fill="#000000" stroke="{WALL}" stroke-width="0.05"'))
        colour = SHORT if row.get("short") else ROOM
        out.append(path([mark["rooms"][layer]], f'class="room" {line} stroke="{colour}"'))
        x, y = h["at"]
        if layer in h["bearing"]:
            out.append(
                f'<circle class="metal" cx="{sx(x):.3f}" cy="{y:.3f}" r="{h["bearing"][layer] / 2:.3f}" '
                f'{line} stroke="{METAL}" stroke-dasharray="{size / 2:.2f} {size / 3:.2f}"/>'
            )
        least = "none near" if row["least"] is None else holes.said(row["least"])
        says = f"{h['ref']}: {least} / {holes.said(row['limit'])}"
        says += " SHORT" if row.get("short") else f", joins {holes.bare(h['joined'])}" if h["joined"] else ""
        # Over the hole's room, or under it near the top edge; kept on the sheet at either side.
        top, low = min(p[1] for p in mark["rooms"][layer]), max(p[1] for p in mark["rooms"][layer])
        ty = top - size * 0.4 if top - size * 1.4 > y0 else low + size * 1.1
        half = len(says) * size * 0.31
        tx = min(max(sx(x), x0 + half), x1 - half) if x1 - x0 > 2 * half else (x0 + x1) / 2
        out.append(
            f'<text x="{tx:.3f}" y="{ty:.3f}" text-anchor="middle" font-family="DejaVu Sans, sans-serif" '
            f'font-size="{size:.2f}" fill="{TEXT}">{escape(says)}</text>'
        )
    key = f"{layer}: copper to the hole's wall / the least, mm"
    small = min(size, (x1 - x0) / (len(key) * 0.62))
    out.append(
        f'<text x="{x0 + small * 0.4:.3f}" y="{y1 - small * 0.5:.3f}" font-family="DejaVu Sans, sans-serif" '
        f'font-size="{small:.2f}" fill="{TEXT}">{escape(key)}</text>'
    )
    return "\n".join([*out, "</svg>"]) + "\n"


# ---------------------------------------------------------------- the hole drawing

PAGE = (842.0, 595.0)  # A4 on its side, in points
PLATED, UNPLATED = "PLATED", "NOT PLATED"
COLUMNS = (("Hole", 40), ("X mm", 170), ("Y mm", 230), ("Drill mm", 290), ("Plating", 360), ("Fastener", 440))
CELL = re.compile(r"1 0 0 1 ([-\d.]+) ([-\d.]+) Tm \(((?:\\.|[^\\)])*)\) Tj")
ROW_STEP, FIRST_ROWS, PAGE_ROWS = 13, 11, 36


def bond_words(hole: dict, entries: dict[str, holes.Entry]) -> str:
    """What the drawing says of a hole's fastener, from mounting.json: the entry of its place, else of its
    footprint's reference, which speaks for the holes its fastener passes."""
    placed = (e for k, e in entries.items() if (m := holes.CUTOUT_RE.match(k)) and _stands(hole, m))
    entry = next(placed, entries.get(hole["ref"]))
    if entry is not None and not hole["mounting"] and entry.fastener != holes.NONE:
        entry = None  # a pin or a peg of the footprint a screw's entry names
    if entry is None:
        return "NOT STATED in mounting.json" if hole["mounting"] else "no fastener; joins no net"
    if entry.fastener == holes.NONE:
        return f"no fastener: {entry.why}"
    if entry.bond != holes.NONE:
        return f"{entry.fastener}, BONDED to {holes.bare(entry.bond)}"
    return f"{entry.fastener}, ISOLATED: joins no net"


def _stands(hole: dict, place: re.Match) -> bool:
    return math.dist(hole["at"], (float(place[1]), float(place[2]))) < 0.05


def drawn_holes(facts: dict) -> list[dict]:
    """The holes the drawing lists: each hole of a screw's size and each hole with no plating."""
    return [h for h in facts["holes"] if h["mounting"] or not h["plated"]]


def _cells(hole: dict, entries: dict[str, holes.Entry]) -> list[str]:
    x, y = hole["at"]
    drill = f"{hole['drill']:g}" + (f" x {hole['drill'] + hole['long']:g}" if hole["long"] else "")
    # The place as the drill files write it: y up.
    return [hole["ref"], f"{x:.3f}", f"{-y:.3f}", drill, PLATED if hole["plated"] else UNPLATED] + [
        bond_words(hole, entries)
    ]


def _latin(text: str) -> str:
    """A PDF string's inside: Helvetica's own characters, the brackets and the backslash escaped."""
    plain = text.encode("latin-1", "replace").decode("latin-1")
    return plain.replace("\\", "\\\\").replace("(", "\\(").replace(")", "\\)")


def hole_drawing(root: list, facts: dict, entries: dict[str, holes.Entry], name: str) -> bytes:
    """The drawing as a PDF: the board seen from the top, its holes marked and listed."""
    listed = drawn_holes(facts)
    edges = [
        legend._path(n)
        for n in root[1:]
        if isinstance(n, list) and str(n[0]).startswith("gr_") and holes._on_edge(n)
    ]
    points = [p for line in edges for p in line] + [h["at"] for h in facts["holes"]]
    x0, x1 = min(p[0] for p in points), max(p[0] for p in points)
    y0, y1 = min(p[1] for p in points), max(p[1] for p in points)
    box = (40.0, 235.0, PAGE[0] - 80, PAGE[1] - 235 - 75)  # left, bottom, width, height of the picture
    k = min(box[2] / max(x1 - x0, 1), box[3] / max(y1 - y0, 1))

    def at(p) -> tuple[float, float]:
        return (
            box[0] + (box[2] - k * (x1 - x0)) / 2 + (p[0] - x0) * k,
            box[1] + (box[3] - k * (y1 - y0)) / 2 + (y1 - p[1]) * k,
        )

    def words(x: float, y: float, text: str, size: float = 9) -> str:
        return f"BT /F1 {size:g} Tf 1 0 0 1 {x:.2f} {y:.2f} Tm ({_latin(text)}) Tj ET"

    def ring(p, r: float, fill: str) -> str:
        cx, cy = at(p)
        c = 0.5523 * r
        return (
            f"{cx + r:.2f} {cy:.2f} m "
            f"{cx + r:.2f} {cy + c:.2f} {cx + c:.2f} {cy + r:.2f} {cx:.2f} {cy + r:.2f} c "
            f"{cx - c:.2f} {cy + r:.2f} {cx - r:.2f} {cy + c:.2f} {cx - r:.2f} {cy:.2f} c "
            f"{cx - r:.2f} {cy - c:.2f} {cx - c:.2f} {cy - r:.2f} {cx:.2f} {cy - r:.2f} c "
            f"{cx + c:.2f} {cy - r:.2f} {cx + r:.2f} {cy - c:.2f} {cx + r:.2f} {cy:.2f} c {fill}"
        )

    first = [
        words(40, PAGE[1] - 36, f"{name}: hole drawing, seen from the top", 14),
        words(
            40,
            PAGE[1] - 52,
            f"Filled: {PLATED}. Open with a cross: {UNPLATED}. Grey: the holes of pads and vias, plated.",
        ),
        "0.8 w 0 G",
    ]
    for line in edges:
        ends = [at(p) for p in line]
        if ends:
            first.append(
                " ".join(f"{x:.2f} {y:.2f} {'l' if i else 'm'}" for i, (x, y) in enumerate(ends)) + " S"
            )
    named = {id(h) for h in listed}
    for h in facts["holes"]:
        r = max(h["drill"] / 2 * k, 0.4)
        if id(h) not in named:
            first.append(f"0.3 w 0.6 G {ring(h['at'], r, 'S')}")
            continue
        r = max(r, 3.0)
        x, y = at(h["at"])
        first.append(f"0.8 w 0 G 0.75 g {ring(h['at'], r, 'B' if h['plated'] else 'S')} 0 g")
        if not h["plated"]:
            q = r * 0.7071
            first.append(f"{x - q:.2f} {y - q:.2f} m {x + q:.2f} {y + q:.2f} l S")
            first.append(f"{x - q:.2f} {y + q:.2f} m {x + q:.2f} {y - q:.2f} l S")
        if h["mounting"]:
            first.append(words(x + r + 2, y - 3, h["ref"], 8))
    pages = [first]
    rows = [_cells(h, entries) for h in listed]
    top, room = 215.0, FIRST_ROWS
    while True:
        pages[-1] += [words(x, top, title, 9) for title, x in COLUMNS]
        for i, cells in enumerate(rows[:room]):
            y = top - ROW_STEP * (i + 1)
            pages[-1] += [words(x, y, cell) for cell, (_, x) in zip(cells, COLUMNS, strict=True)]
        rows = rows[room:]
        if not rows:
            return _pdf(["\n".join(p) for p in pages])
        pages.append([])
        top, room = PAGE[1] - 50, PAGE_ROWS


def _pdf(pages: list[str]) -> bytes:
    """A PDF 1.4 file of these page contents, uncompressed, with 1 font every reader has. It names no date,
    so 1 board gives 1 file."""
    n = len(pages)
    kids = " ".join(f"{4 + 2 * i} 0 R" for i in range(n))
    objects = [
        "<< /Type /Catalog /Pages 2 0 R >>",
        f"<< /Type /Pages /Kids [{kids}] /Count {n} /MediaBox [0 0 {PAGE[0]:g} {PAGE[1]:g}] >>",
        "<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica /Encoding /WinAnsiEncoding >>",
    ]
    for i, text in enumerate(pages):
        objects.append(
            "<< /Type /Page /Parent 2 0 R /Resources << /Font << /F1 3 0 R >> >> "
            f"/Contents {5 + 2 * i} 0 R >>"
        )
        objects.append(f"<< /Length {len(text.encode('latin-1'))} >>\nstream\n{text}\nendstream")
    out, starts = b"%PDF-1.4\n", []
    for i, body in enumerate(objects, 1):
        starts.append(len(out))
        out += f"{i} 0 obj\n{body}\nendobj\n".encode("latin-1")
    table = "".join(f"{at:010d} 00000 n \n" for at in starts)
    count = len(objects) + 1
    tail = f"xref\n0 {count}\n0000000000 65535 f \n{table}trailer\n<< /Size {count} /Root 1 0 R >>\n"
    return out + f"{tail}startxref\n{len(out)}\n%%EOF\n".encode("latin-1")


def drawing_rows(data: bytes) -> list[list[str]]:
    """The table's rows as the PDF draws them: the cells of 1 line, each page's column titles left out."""
    rows = []
    for text in re.findall(r"stream\n(.*?)\nendstream", data.decode("latin-1"), re.S):
        lines: dict[str, list[tuple[float, str]]] = {}
        for x, y, words in CELL.findall(text):
            lines.setdefault(y, []).append((float(x), re.sub(r"\\(.)", r"\1", words)))
        for cells in lines.values():
            if [x for x, _ in cells] == [float(x) for _, x in COLUMNS] and cells[0][1] != COLUMNS[0][0]:
                rows.append([words for _, words in cells])
    return rows


def check_drawing(
    data: bytes, facts: dict, entries: dict[str, holes.Entry], hits: list[dict], name: str
) -> list[str]:
    """The drawing read back: a row for each mounting hole and each hole with no plating, whose plating is
    that of the drill file the hole is in, and whose bond is mounting.json's."""
    if not data.startswith(b"%PDF-"):
        return [f"{name}: not a PDF (it starts {data[:16].decode('latin-1')!r})"]
    rows = {(r[0], r[1], r[2]): r for r in drawing_rows(data)}
    drilled = {(f"{h['at'][0]:.3f}", f"{-h['at'][1]:.3f}"): h["plated"] for h in hits}
    out = []
    for hole in drawn_holes(facts):
        want = _cells(hole, entries)
        want[-1] = re.sub(r"\\(.)", r"\1", _latin(want[-1]))
        row = rows.pop((want[0], want[1], want[2]), None)
        where = f"{want[0]} at ({want[1]}, {want[2]})"
        if row is None:
            out.append(f"{name}: {where} has no row")
            continue
        plated = drilled.get((want[1], want[2]))
        if plated is not None and row[4] != (PLATED if plated else UNPLATED):
            out.append(
                f"{name}: {where} is {row[4]}; the drill files have it {PLATED if plated else UNPLATED}"
            )
        if row[5] != want[5]:
            out.append(f"{name}: {where} says {row[5]!r}; mounting.json says {want[5]!r}")
    out += [f"{name}: {ref} at ({x}, {y}) is no mounting hole of the board" for ref, x, y in rows]
    return out


def write_drawing(project, facts: dict, target: Path) -> dict[str, holes.Entry]:
    """The project's hole drawing at `target`; returns the entries of mounting.json it was drawn from."""
    entries, _ = holes.read_project(project.dir)
    root = kicadgen.parse(project.pcb.read_text(encoding="utf-8"))
    target.write_bytes(hole_drawing(root, facts, entries, project.name))
    return entries
