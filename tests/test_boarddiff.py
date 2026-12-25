"""`workcenter diff`: 2 states of 1 board compared by meaning (tools/boarddiff.py).

The boards are the committed fixtures `pass-first-design` (6 parts, 2 of them mounting holes, 3 nets, no
pour) and `pass-layout` (pours, saved by KiCad 10), each with 1 edit made here on its S-expressions, so
that what changed is known before the diff says it. No engine runs. tests/test_boarddiff_design.py holds
the "regenerate a design after 1 change" half.
"""

from __future__ import annotations

import copy
import json
import re
import subprocess
import sys
import xml.etree.ElementTree as ET
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools"))
import boarddiff  # noqa: E402
import kicadgen  # noqa: E402
from kicadgen import Q, atoms, child, children  # noqa: E402

CLI = ROOT / "tools" / "workcenter"
COMMENT = ROOT / "tools" / "ci" / "diffcomment.py"
DIVIDER = ROOT / "tests" / "boards" / "pass-first-design" / "divider.kicad_pcb"
LAYOUT = ROOT / "tests" / "boards" / "pass-layout" / "layout.kicad_pcb"
SECTIONS = ("parts", "tracks", "vias", "zones", "nets", "other")


def tree(path: Path = DIVIDER) -> list:
    return kicadgen.parse(path.read_text(encoding="utf-8"))


def part(root: list, ref: str) -> list:
    return next(
        f
        for f in children(root, "footprint")
        if any(atoms(p) == ["Reference", ref] for p in children(f, "property"))
    )


def prop(fp: list, name: str) -> list:
    return next(p for p in children(fp, "property") if p[1] == name)


def segments(root: list, net: str) -> list:
    return [s for s in children(root, "segment") if atoms(child(s, "net")) == [net]]


def diff(before: list, after: list, **more) -> dict:
    return boarddiff.compare(
        boarddiff.read_board(kicadgen.dumps(before)), boarddiff.read_board(kicadgen.dumps(after)), **more
    )


def changed(report: dict) -> set[str]:
    """The sections that say something."""
    return {s for s in SECTIONS if report[s]}


@pytest.fixture
def pair():
    root = tree()
    return root, copy.deepcopy(root)


# --- nothing changed ------------------------------------------------------------------------------------


@pytest.mark.parametrize("path", [DIVIDER, LAYOUT], ids=["divider", "layout"])
def test_a_board_against_itself_has_no_change(path):
    report = diff(tree(path), tree(path))
    assert changed(report) == set() and report["same"] is True and report["refilled"] == []
    assert "no change" in boarddiff.text(report)


def test_another_spelling_of_the_same_board_is_no_change(pair):
    """New UUIDs, net numbers in another order, items in another order, a track drawn from its other end
    and a track cut in 2 at a point of its own: the text differs in every line and the board does not."""
    before, after = pair
    renumber = {"1": "3", "2": "1", "3": "2"}

    def walk(node: list) -> None:
        for c in node:
            if isinstance(c, list):
                if c[0] == "uuid":
                    c[1] = Q("0" + c[1][1:])
                if c[0] == "net" and c[1] in renumber:
                    c[1] = renumber[c[1]]
                walk(c)

    walk(after)
    items = [c for c in after if isinstance(c, list) and c[0] in ("footprint", "segment")]
    after[:] = [c for c in after if c not in items] + items[::-1]
    s = children(after, "segment")[0]
    a, b = child(s, "start"), child(s, "end")
    a[1:], b[1:] = b[1:], a[1:]
    whole = next(
        x for x in children(after, "segment") if atoms(child(x, "start"))[1] == atoms(child(x, "end"))[1]
    )
    half = copy.deepcopy(whole)
    y = atoms(child(whole, "start"))[1]
    mid = (float(atoms(child(whole, "start"))[0]) + float(atoms(child(whole, "end"))[0])) / 2
    child(whole, "end")[1:] = [f"{mid:.4f}", y]
    child(half, "start")[1:] = [f"{mid:.4f}", y]
    after.append(half)
    assert kicadgen.dumps(before) != kicadgen.dumps(after)
    report = diff(before, after)
    assert report["same"], boarddiff.text(report)


# --- parts ----------------------------------------------------------------------------------------------


def test_a_value_change_names_the_part_and_nothing_else(pair):
    before, after = pair
    prop(part(after, "R2"), "Value")[2] = Q("20k")
    report = diff(before, after)
    assert changed(report) == {"parts"}
    assert report["parts"] == [{"ref": "R2", "change": "changed", "value": ["10k", "20k"], "decisions": []}]
    assert "R2: value 10k -> 20k" in boarddiff.text(report)


def test_a_moved_and_turned_part_gives_its_distance_and_its_angle(pair):
    """C1 from (110, 114) by (3, -4) mm: 5 mm. A turn of 90 degrees turns the pads' own angles with it in
    the file, which is no second change."""
    before, after = pair
    fp = part(after, "C1")
    child(fp, "at")[1:] = ["113", "110", "90"]
    for p in children(fp, "pad"):
        at = child(p, "at")
        at[1:] = [*at[1:3], "90"]
    report = diff(before, after)
    (row,) = report["parts"]
    assert changed(report) == {"parts"}
    assert row["ref"] == "C1" and row["moved_mm"] == 5.0 and row["turned_deg"] == 90.0
    assert row["at"] == [[110.0, 114.0, 0.0], [113.0, 110.0, 90.0]]
    assert "moved 5.00 mm" in boarddiff.text(report) and "turned +90" in boarddiff.text(report)
    back = diff(after, before)["parts"][0]
    assert back["turned_deg"] == -90.0


def test_a_moved_part_says_which_pin_of_its_net_it_is_nearer_to(pair):
    """R1 moved 2 mm toward J1. VCC has 2 pads and /OUT 4, so VCC's other pin speaks:
    R1.1 (109.175, 106) to J1.1 (104, 107.5) is 5.388 mm; from 107.175, 3.511."""
    before, after = pair
    child(part(after, "R1"), "at")[1:] = ["108", "106"]
    near = diff(before, after)["parts"][0]["nearest"]
    assert near == {"pad": "R1.1", "to": "J1.1", "net": "VCC", "mm": [5.388, 3.511]}
    assert "1.88 mm closer to J1 pin 1 (VCC)" in boarddiff.text(diff(before, after))
    assert "1.88 mm farther from J1 pin 1 (VCC)" in boarddiff.text(diff(after, before))


def test_a_footprint_a_side_and_a_field_are_named(pair):
    before, after = pair
    part(after, "R1")[1] = Q("Resistor_SMD:R_0805_2012Metric")
    child(part(after, "R2"), "layer")[1] = Q("B.Cu")
    prop(part(after, "C1"), "Datasheet")[2] = Q("https://example.com/c.pdf")
    report = diff(before, after)
    rows = {r["ref"]: r for r in report["parts"]}
    assert set(rows) == {"R1", "R2", "C1"}
    assert rows["R1"]["footprint"] == ["Resistor_SMD:R_0603_1608Metric", "Resistor_SMD:R_0805_2012Metric"]
    assert rows["R2"]["side"] == ["F.Cu", "B.Cu"]
    assert rows["C1"]["fields"] == {"Datasheet": ["", "https://example.com/c.pdf"]}


def test_a_part_added_removed_and_renumbered(pair):
    """C1 left out of one side reads as added or removed. A part whose UUID stays and whose reference
    does not is renumbered: 1 row, no part gone and none new."""
    before, after = pair
    after.remove(part(after, "C1"))
    assert [(r["ref"], r["change"]) for r in diff(before, after)["parts"]] == [("C1", "removed")]
    (row,) = diff(after, before)["parts"]
    assert row["change"] == "added" and row["value"] == "100n" and row["at"] == [110.0, 114.0, 0.0]
    renumbered = copy.deepcopy(before)
    prop(part(renumbered, "C1"), "Reference")[2] = Q("C7")
    report = diff(before, renumbered)
    assert changed(report) == {"parts"}
    assert report["parts"][0]["ref"] == "C7" and report["parts"][0]["was"] == "C1"


def test_a_pad_on_another_net_is_named(pair):
    before, after = pair
    pad = next(p for p in children(part(after, "C1"), "pad") if p[1] == "2")
    child(pad, "net")[1:] = ["1", Q("VCC")]
    report = diff(before, after)
    assert report["parts"][0]["pads"] == {"2": ["GND", "VCC"]}


def test_two_parts_with_1_reference_are_both_compared(pair):
    """2 mounting holes named H1, or 2 parts with no reference: neither hides the other."""
    before, after = pair
    for root in (before, after):
        for ref in ("R1", "R2"):
            prop(part(root, ref), "Reference")[2] = Q("H1")
    second = [f for f in children(after, "footprint") if prop(f, "Reference")[2] == "H1"][1]
    prop(second, "Value")[2] = Q("47k")
    (row,) = diff(before, after)["parts"]
    assert row["ref"] == "H1" and row["value"] == ["10k", "47k"]


def test_a_designator_put_elsewhere_and_a_changed_body_are_named_as_details(pair):
    before, after = pair
    child(prop(part(after, "R1"), "Reference"), "at")[1:] = ["2", "-2", "0"]
    (row,) = diff(before, after)["parts"]
    assert row["ref"] == "R1" and row["details"] == ["the place or look of its texts"]


# --- tracks and vias ------------------------------------------------------------------------------------


def test_a_net_drawn_wider_gives_both_widths_and_the_other_nets_are_not_named(pair):
    before, after = pair
    mine = segments(after, "1")
    for s in mine:
        child(s, "width")[1] = "0.4"
    total = sum(
        ((float(a[0]) - float(b[0])) ** 2 + (float(a[1]) - float(b[1])) ** 2) ** 0.5
        for a, b in ((atoms(child(s, "start")), atoms(child(s, "end"))) for s in mine)
    )
    report = diff(before, after)
    assert changed(report) == {"tracks"}
    (row,) = report["tracks"]
    assert row["net"] == "VCC" and row["change"] == "width"
    assert row["length_mm"] == pytest.approx([total, total], abs=1e-3)
    assert list(row["widths_mm"][0]) == ["0.25"] and list(row["widths_mm"][1]) == ["0.4"]
    assert "VCC: width 0.25 -> 0.4 mm" in boarddiff.text(report)


def test_a_rerouted_net_gives_its_length_before_and_after(pair):
    """1 straight track replaced by the 2 other sides of a rectangle triangle: 3 and 4 mm for 5."""
    before, after = pair
    net = ["net", "3"]

    def seg(a, b):
        return ["segment", ["start", *a], ["end", *b], ["width", "0.25"], ["layer", Q("B.Cu")], net]

    for root in (before, after):
        for s in segments(root, "3"):
            root.remove(s)
    before.append(seg(("110", "110"), ("113", "114")))
    after += [seg(("110", "110"), ("113", "110")), seg(("113", "110"), ("113", "114"))]
    (row,) = diff(before, after)["tracks"]
    assert row["net"] == "GND" and row["change"] == "rerouted" and row["length_mm"] == [5.0, 7.0]
    assert row["drawn_mm"] == 7.0 and row["taken_out_mm"] == 5.0
    assert "GND: rerouted, 5.00 -> 7.00 mm" in boarddiff.text(diff(before, after))


@pytest.mark.parametrize(
    ("before", "after"),
    [
        ("pass-block-buck-2x/node", "pass-block-buck/node"),
        ("pass-block-ldo-2x/node", "pass-block-ldo/node"),
        ("fail-highspeed-skew/pair", "pass-highspeed/pair"),
        ("fail-layout-emi/layout", "pass-layout/layout"),
        ("pass-block-buck/node", "pass-block-buck/node"),
    ],
)
def test_2_routed_boards_name_the_nets_whose_segments_differ_and_no_other(before, after):
    """The committed fixtures: 1 design built with 1 other number, each routed on its own. Which nets
    were drawn otherwise is read here from the files' segments alone (kicadgen.board_copper)."""
    boards = [ROOT / "tests" / "boards" / f"{name}.kicad_pcb" for name in (before, after)]
    copper: list[dict[str, set]] = []
    for path in boards:
        nets: dict[str, set] = {}
        for net, a, b, width, layer in kicadgen.board_copper(path)["segments"]:
            nets.setdefault(net, set()).add((frozenset((a, b)), width, layer))
        copper.append(nets)
    redrawn = {n for n in copper[0].keys() | copper[1].keys() if copper[0].get(n) != copper[1].get(n)}
    assert bool(redrawn) == (before != after)
    states = [boarddiff.read_board(path.read_text(encoding="utf-8")) for path in boards]
    assert {r["net"] for r in boarddiff.compare(*states)["tracks"]} == redrawn


def test_an_arc_counts_its_own_length(pair):
    """A half circle of radius 1 mm is pi mm long, not its 2 mm chord."""
    before, after = pair
    arc = ["arc", ["start", "110", "110"], ["mid", "111", "109"], ["end", "112", "110"]]
    after.append([*arc, ["width", "0.25"], ["layer", Q("B.Cu")], ["net", "3"]])
    (row,) = diff(before, after)["tracks"]
    assert row["drawn_mm"] == pytest.approx(3.1416, abs=1e-3)


def via(x: str, y: str, drill: str = "0.3") -> list:
    return [
        "via",
        ["at", x, y],
        ["size", "0.6"],
        ["drill", drill],
        ["layers", Q("F.Cu"), Q("B.Cu")],
        ["net", "3"],
    ]


def test_vias_added_removed_and_drilled_otherwise(pair):
    before, after = pair
    before += [via("112", "112"), via("115", "112")]
    after += [via("115", "112", "0.35"), via("116", "116"), via("117", "116")]
    report = diff(before, after)
    assert changed(report) == {"vias"}
    assert report["vias"] == [
        {
            "net": "GND",
            "count": [2, 3],
            "added": [[116.0, 116.0], [117.0, 116.0]],
            "removed": [[112.0, 112.0]],
            "changed": [{"at": [115.0, 112.0], "size_mm": [0.6, 0.6], "drill_mm": [0.3, 0.35]}],
            "decisions": [],
        }
    ]
    said = boarddiff.text(report)
    assert "GND: 2 vias added" in said and "1 via removed" in said and "drill 0.3 -> 0.35 mm" in said


# --- nets, zones, the rest ------------------------------------------------------------------------------


def test_a_renamed_net_is_1_line_and_its_copper_is_not_named(pair):
    before, after = pair

    def walk(node: list) -> None:
        for i, c in enumerate(node):
            if isinstance(c, list):
                walk(c)
            elif isinstance(c, Q) and c == "/OUT":
                node[i] = Q("/VSENSE")

    walk(after)
    report = diff(before, after)
    assert changed(report) == {"nets"}
    assert report["nets"] == [
        {"net": "/VSENSE", "change": "renamed", "was": "/OUT", "pads": 4, "decisions": []}
    ]
    assert "/OUT is now /VSENSE" in boarddiff.text(report)


def test_a_zone_changed_added_and_removed():
    before, after = tree(LAYOUT), tree(LAYOUT)
    zone = children(after, "zone")[0]
    net = boarddiff.read_board(kicadgen.dumps(after)).zones[0].net
    child(zone, "connect_pads")[-1][1] = "0.3"
    report = diff(before, after)
    assert changed(report) == {"zones"}
    assert report["zones"][0]["net"] == net and report["zones"][0]["settings"] == ["connect_pads"]
    after.remove(zone)
    (row,) = diff(before, after)["zones"]
    assert row["change"] == "removed" and row["net"] == net
    assert diff(after, before)["zones"][0]["change"] == "added"


def test_a_pour_filled_again_is_a_note_and_no_zone_change():
    """The fill follows from the copper round it: its area is given, the pour as drawn did not change."""
    before, after = tree(LAYOUT), tree(LAYOUT)
    pts = child(child(children(after, "zone")[0], "filled_polygon"), "pts")
    del pts[2:40]
    report = diff(before, after)
    assert changed(report) == set() and report["same"] is False
    assert report["refilled"][0]["area_mm2"][0] != report["refilled"][0]["area_mm2"][1]
    assert "filled again" in boarddiff.text(report)


def test_the_outline_a_legend_text_and_the_setup_are_never_silent(pair):
    before, after = pair
    outline = next(g for g in children(after, "gr_rect") if atoms(child(g, "layer")) == ["Edge.Cuts"])
    child(outline, "end")[1] = "130"
    child(child(after, "setup"), "pad_to_mask_clearance")[1] = "0.05"
    child(child(after, "general"), "thickness")[1] = "1.2"
    whats = [r["what"] for r in diff(before, after)["other"]]
    assert whats == ["board setup", "board thickness and general settings", "the outline"]


def test_an_item_the_module_does_not_know_is_still_named(pair):
    """What a later KiCad writes is compared as text under its own name: no change is dropped."""
    before, after = pair
    after.append(["wormhole", ["at", "1", "2"]])
    (row,) = diff(before, after)["other"]
    assert row["what"] == "wormhole" and row["added"] == 1


def test_2_file_formats_are_not_read_as_changes_and_the_report_says_what_it_did_not_judge(pair):
    before, after = pair
    child(after, "version")[1] = "20260206"
    child(child(after, "setup"), "pad_to_mask_clearance")[1] = "0.05"
    prop(part(after, "R2"), "Value")[2] = Q("20k")
    report = diff(before, after)
    assert changed(report) == {"parts"} and report["not_judged"]
    assert "not compared" in boarddiff.text(report)


# --- the decision log -----------------------------------------------------------------------------------


def test_a_change_carries_the_ids_of_the_decisions_that_name_it(pair):
    before, after = pair
    child(part(after, "C1"), "at")[1:] = ["112", "114"]
    for s in segments(after, "1"):
        child(s, "width")[1] = "0.4"
    log = {
        "decisions": [
            {"id": "D1", "stage": "placement", "refs": ["C1"], "what": "C1 placed beside R2"},
            {"id": "D2", "stage": "routing", "refs": ["C1"]},
            {"id": "D3", "stage": "routing", "nets": ["VCC"]},
            {"id": "D4", "refs": ["R1"]},
            {"what": "an entry with no id is passed over", "refs": ["C1"]},
        ]
    }
    report = diff(before, after, decisions=log)
    assert report["parts"][0]["decisions"] == ["D1"] and report["tracks"][0]["decisions"] == ["D3"]
    assert "[D1]" in boarddiff.text(report)


@pytest.mark.parametrize("log", [None, {}, [], {"decisions": "no list"}, [1, {"id": 3, "refs": "C1"}]])
def test_a_log_that_is_absent_or_odd_stops_nothing(pair, log):
    before, after = pair
    prop(part(after, "R2"), "Value")[2] = Q("20k")
    assert diff(before, after, decisions=log)["parts"][0]["decisions"] == []


# --- the picture and the Markdown -----------------------------------------------------------------------


def test_the_picture_marks_what_changed_and_only_that(pair):
    before, after = pair
    child(part(after, "C1"), "at")[1:] = ["114", "114"]
    a, b = (boarddiff.read_board(kicadgen.dumps(r)) for r in (before, after))
    svg = boarddiff.picture(a, b, boarddiff.compare(a, b), "before", "after")
    root = ET.fromstring(svg)
    marked = [e.get("data-item") for e in root.iter() if e.get("data-item")]
    assert set(marked) == {"C1"}
    prop(part(after, "R2"), "Value")[2] = Q("<20k>&")  # a board's text is text in the picture
    c = boarddiff.read_board(kicadgen.dumps(after))
    ET.fromstring(boarddiff.picture(a, c, boarddiff.compare(a, c), "<before>", "after"))


def test_the_markdown_keeps_a_boards_text_inside_code_spans(pair):
    """A comment is read by a service that turns `@name` into a mail and `[x](y)` into a link: a net or a
    value named so stands in a code span, with its own backticks and line ends taken out."""
    before, after = pair
    prop(part(after, "R2"), "Value")[2] = Q("`@someone`\n# [x](http://y) <img src=z>")
    said = boarddiff.markdown(diff(before, after))
    outside = re.sub(r"`[^`\n]*`", "", said)
    for bad in ("@someone", "http://y", "<img", "# [x]"):
        assert bad not in outside
    assert said.startswith("### ")


def test_a_long_list_is_cut_in_the_markdown_and_counted(pair):
    before, after = pair
    for i in range(boarddiff.SHOWN + 7):
        after.append(
            ["via", ["at", str(i), "0"], ["size", "0.6"], ["drill", "0.3"], ["layers", Q("F.Cu"), Q("B.Cu")]]
        )
        fp = copy.deepcopy(part(before, "R1"))
        prop(fp, "Reference")[2] = Q(f"R{100 + i}")
        fp[:] = [c for c in fp if not (isinstance(c, list) and c[0] == "uuid")]
        after.append(fp)
    report = diff(before, after)
    assert len(report["parts"]) == boarddiff.SHOWN + 7
    assert "and 7 more" in boarddiff.markdown(report)


# --- the command ----------------------------------------------------------------------------------------


def git(folder: Path, *words: str) -> str:
    who = ["-c", "user.name=Owner", "-c", "user.email=owner@example.com", "-c", "commit.gpgsign=false"]
    return subprocess.run(
        ["git", "-C", str(folder), *who, *words], capture_output=True, text=True, check=True
    ).stdout.strip()


def run(*words: object, cwd: Path | None = None) -> subprocess.CompletedProcess:
    return subprocess.run(
        [sys.executable, str(CLI), "diff", *map(str, words)], capture_output=True, text=True, cwd=cwd
    )


@pytest.fixture
def repo(tmp_path) -> Path:
    """A repository with the divider in a folder of its own, committed once, R2 changed since."""
    folder = tmp_path / "repo" / "divider"
    folder.mkdir(parents=True)
    root = tree()
    (folder / DIVIDER.name).write_text(kicadgen.dumps(root), encoding="utf-8")
    git(folder.parent, "init", "-q", "-b", "main")
    git(folder.parent, "add", ".")
    git(folder.parent, "commit", "-qm", "first")
    prop(part(root, "R2"), "Value")[2] = Q("20k")
    (folder / DIVIDER.name).write_text(kicadgen.dumps(root), encoding="utf-8")
    return folder


def test_the_command_compares_with_the_last_commit(repo):
    proc = run(repo)
    assert proc.returncode == 0, proc.stderr
    assert "R2: value 10k -> 20k" in proc.stdout and "HEAD" in proc.stdout
    assert len([ln for ln in proc.stdout.splitlines() if ln.startswith("  ")]) == 1
    out = repo / "build" / "diff"
    report = json.loads((out / "diff.json").read_text(encoding="utf-8"))
    assert report["format"] == 1 and report["counts"] == {
        "parts": 1,
        "tracks": 0,
        "vias": 0,
        "zones": 0,
        "nets": 0,
        "other": 0,
    }
    assert str(repo) not in (out / "diff.json").read_text(encoding="utf-8")
    assert "`R2`" in (out / "diff.md").read_text(encoding="utf-8")
    ET.parse(out / "diff.svg")
    assert git(repo, "status", "--short", "--", "divider.kicad_pcb") == "M divider.kicad_pcb"


def test_the_same_2_boards_give_the_same_bytes(repo, tmp_path):
    for name in ("a", "b"):
        assert run(repo, "--out", tmp_path / name).returncode == 0
    for name in ("diff.json", "diff.md", "diff.svg"):
        assert (tmp_path / "a" / "diff" / name).read_bytes() == (tmp_path / "b" / "diff" / name).read_bytes()


def test_against_takes_a_commit_a_board_file_a_folder_and_a_build_folder(repo, tmp_path):
    old = tmp_path / "old"
    old.mkdir()
    (old / DIVIDER.name).write_bytes(DIVIDER.read_bytes())
    held = repo / "build" / "route" / "before"
    held.mkdir(parents=True)
    (held / DIVIDER.name).write_bytes(DIVIDER.read_bytes())
    git(repo, "commit", "-qam", "second")
    for against in ("HEAD~1", old / DIVIDER.name, old, repo / "build", "build"):
        proc = run(repo, "--against", against)
        assert proc.returncode == 0 and "R2: value 10k -> 20k" in proc.stdout, (against, proc.stderr)
    assert "no change" in run(repo).stdout


def test_json_and_exit_code(repo):
    proc = run(repo, "--json", "--exit-code")
    assert proc.returncode == 1 and json.loads(proc.stdout)["parts"][0]["ref"] == "R2"
    git(repo, "commit", "-qam", "second")
    assert run(repo, "--exit-code").returncode == 0


def test_the_decision_log_of_the_project_is_read(repo):
    (repo / "build").mkdir()
    log = repo / "build" / "decisions.json"
    log.write_text(json.dumps({"decisions": [{"id": "D9", "refs": ["R2"]}]}), encoding="utf-8")
    assert "[D9]" in run(repo).stdout
    log.write_text("{ cut", encoding="utf-8")
    proc = run(repo)
    assert proc.returncode == 0 and "decisions.json" in proc.stdout and "R2: value" in proc.stdout


def test_changed_rules_beside_the_board_are_a_note(repo):
    (repo / "divider.kicad_pro").write_text("{}", encoding="utf-8")
    assert "divider.kicad_pro" in run(repo).stdout


@pytest.mark.parametrize("against", ["no-such-commit", "--upload-pack=x", ""])
def test_a_state_that_is_not_there_is_exit_2_and_1_line(repo, against):
    proc = run(repo, f"--against={against}")
    assert proc.returncode == 2 and "Traceback" not in proc.stderr
    assert len(proc.stderr.strip().splitlines()) == 1


def test_a_board_outside_git_and_a_file_cut_short_are_exit_2(repo, tmp_path):
    alone = tmp_path / "alone"
    alone.mkdir()
    (alone / DIVIDER.name).write_bytes(DIVIDER.read_bytes())
    proc = run(alone)
    assert proc.returncode == 2 and "--against" in proc.stderr
    text = DIVIDER.read_text(encoding="utf-8")
    for bad in (text[: len(text) // 2], "", "(kicad_sch (version 1))", "<<<<<<< ours\n" + text):
        (alone / DIVIDER.name).write_text(bad, encoding="utf-8")
        proc = run(alone, "--against", DIVIDER)
        assert proc.returncode == 2 and "Traceback" not in proc.stderr, bad[:30]


# --- the comment of a pull request ----------------------------------------------------------------------


def comment(repo: Path, *words: object) -> subprocess.CompletedProcess:
    return subprocess.run(
        [sys.executable, str(COMMENT), "--repo", str(repo), *map(str, words)], capture_output=True, text=True
    )


def test_the_comment_holds_each_changed_board_and_no_other(repo, tmp_path):
    top = repo.parent
    for name in ("same", "gone"):
        (top / name).mkdir()
        (top / name / DIVIDER.name).write_bytes(DIVIDER.read_bytes())
        git(top, "add", f"{name}/{DIVIDER.name}")
    git(top, "commit", "-qm", "base")
    base = git(top, "rev-parse", "HEAD")
    git(top, "switch", "-qc", "work")
    git(top, "rm", "-q", f"gone/{DIVIDER.name}")
    (top / "new board").mkdir()
    (top / "new board" / DIVIDER.name).write_bytes(DIVIDER.read_bytes())
    git(top, "add", ".")
    git(top, "commit", "-qm", "work")
    out = tmp_path / "comment.md"
    proc = comment(top, "--base", base, "--out", out)
    said = out.read_text(encoding="utf-8")
    assert proc.returncode == 0, proc.stderr
    assert said.startswith("<!-- workcenter diff -->\n")
    assert "`R2`" in said and "`gone/divider.kicad_pcb`" in said and "`new board/divider.kicad_pcb`" in said
    assert "same/" not in said and "new board, 6 parts" in said and "removed" in said
    assert "`R2`" not in said.split("new board/")[1]


def test_the_comment_says_so_when_no_board_changed_and_refuses_a_base_it_cannot_read(repo, tmp_path):
    git(repo.parent, "commit", "-qam", "all")
    out = tmp_path / "comment.md"
    assert comment(repo.parent, "--base", "HEAD", "--out", out).returncode == 0
    assert "No board changed" in out.read_text(encoding="utf-8")
    proc = comment(repo.parent, "--base", "origin/main", "--out", out)
    assert proc.returncode == 2 and "fetch-depth: 0" in proc.stderr
