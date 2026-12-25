"""Layout locks (tools/layoutlock.py): an accepted place and accepted copper kept when the board is generated
again, each lock that cannot be kept named with its reason, and none dropped.

The board is tests/boards/lock_board.py's: 30 x 20 mm, typed or placed by rules. A person's edit in KiCad
is made on the board file: by `edit()`, which writes a footprint's place, and in the last tests by KiCad's
own pcbnew, which saves the file as its editor does.
"""

from __future__ import annotations

import json
import math
import os
import subprocess
import sys
from pathlib import Path

import pytest
from conftest import engine, engine_absent

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools"))
sys.path.insert(0, str(ROOT / "tests" / "boards"))
sys.dont_write_bytecode = True

import kicadgen  # noqa: E402
import layoutlock  # noqa: E402
import lock_board  # noqa: E402
import placer  # noqa: E402

CLI = ROOT / "tools" / "workcenter"
HAS_LIBS = (kicadgen.SYMBOL_DIR / "Device.kicad_sym").is_file()
pytestmark = pytest.mark.skipif(not HAS_LIBS, reason="KiCad symbol libraries are not installed")
try:
    import pcbnew  # noqa: F401
except ImportError:
    HAS_PCBNEW = False
else:
    HAS_PCBNEW = True
needs_kicad = engine(pytest.mark.skipif(engine_absent("kicad-cli"), reason="kicad-cli is not installed"))
needs_pcbnew = engine(pytest.mark.skipif(not HAS_PCBNEW, reason="KiCad's pcbnew module is not importable"))


def project(folder: Path, call: str = "typed()") -> Path:
    """A project whose design file builds `lock_board.<call>`. The command that loads it is another
    process: it too writes no __pycache__ beside lock_board.py, where a test lists the folders."""
    folder.mkdir(parents=True, exist_ok=True)
    path = folder / "design.py"
    path.write_text(
        "import sys\nsys.dont_write_bytecode = True\n"
        f"sys.path.insert(0, {str(ROOT / 'tests' / 'boards')!r})\n"
        f"import lock_board\n\n\ndef build():\n    return lock_board.{call}\n",
        encoding="utf-8",
    )
    return path


def write_board(path: Path) -> Path:
    """The project's board as the design writes it, without KiCad."""
    d = kicadgen.load_design(path)
    pcb = path.parent / f"{d.name}.kicad_pcb"
    pcb.write_text(d.board(), encoding="utf-8")
    return pcb


def edit(pcb: Path, places: dict[str, tuple]) -> None:
    """Footprints put elsewhere in a board file: ref -> (x, y, angle)."""
    root = kicadgen.parse(pcb.read_text(encoding="utf-8"))
    for fp in kicadgen.children(root, "footprint"):
        ref = next(
            str(kicadgen.atoms(p)[1])
            for p in kicadgen.children(fp, "property")
            if kicadgen.atoms(p)[0] == "Reference"
        )
        if ref in places:
            kicadgen.set_child(fp, "at", ["at", *(kicadgen.fmt(v) for v in places[ref])])
    pcb.write_text(kicadgen.dumps(root), encoding="utf-8")


def locks_of(d: kicadgen.Design, places: dict[str, tuple], copper: dict | None = None) -> dict:
    """The locks of `places` (ref -> x, y, angle, side) as `workcenter lock` writes them."""
    parts = {p.ref: p for p in d.parts}
    return {
        "parts": {
            ref: layoutlock.lock_part(kicadgen, parts[ref], at[:2], at[2], at[3])
            for ref, at in places.items()
        },
        "copper": copper or {},
    }


def put_locks(path: Path, data: dict) -> None:
    layoutlock.file_of(path).write_text(layoutlock.dumps(data), encoding="utf-8")


def where(d: kicadgen.Design) -> dict[str, tuple]:
    return {p.ref: (*p.pcb_at, p.pcb_rot % 360, p.pcb_layer) for p in d.parts if p.pcb_at}


def said(path: Path) -> list[dict]:
    with pytest.raises(layoutlock.NotHonoured) as caught:
        kicadgen.load_design(path)
    return caught.value.problems


def cli(*args: object, env: dict | None = None) -> tuple[int, str]:
    proc = subprocess.run(
        [sys.executable, str(CLI), *map(str, args)],
        capture_output=True,
        text=True,
        check=False,
        env=env or dict(os.environ),
        timeout=300,
    )
    return proc.returncode, proc.stdout + proc.stderr


# ------------------------------------------------------------------ a lock kept


def test_a_design_with_no_lock_file_is_the_design_its_file_builds(tmp_path):
    d = kicadgen.load_design(project(tmp_path))
    assert d.locks == {} and d.board() == lock_board.typed().board()


def test_a_locked_part_keeps_its_place_across_a_design_change_elsewhere(tmp_path):
    """R2 accepted at another place, angle and face than design.py types; then 2 parts join the design and
    a third is moved in it. R2 stays, and every other part is where the design says."""
    path = project(tmp_path)
    accepted = (117.35, 115.125, 90.0, "B.Cu")
    put_locks(path, locks_of(lock_board.typed(), {"R2": accepted}))
    assert where(kicadgen.load_design(path))["R2"] == accepted
    project(tmp_path, "typed(extra=True, r2_at=(121.0, 117.0))")
    d = kicadgen.load_design(path)
    assert where(d) == {**where(lock_board.typed(extra=True)), "R2": accepted}
    assert d.locks["parts"] == ["R2"] and d.locks["notes"] == []


def test_a_hand_track_drawn_from_a_pad_follows_the_locked_part(tmp_path):
    path = project(tmp_path, "typed(tracks=True)")
    put_locks(path, locks_of(lock_board.typed(), {"R1": (118.0, 108.0, 0.0, "F.Cu")}))
    d = kicadgen.load_design(path)
    [(net, _, end, _, _)] = d.segments
    assert net == "/DRV" and end == d.pad_at("R1", "1") and end[1] == 108.0


def test_the_placer_holds_a_locked_part_and_places_the_rest_round_it(tmp_path):
    """The placer's own place for U1 is not the accepted one. With the lock U1 stands where it was accepted,
    also after 2 parts join the design, and the placer breaks no rule for it."""
    accepted = (118.4, 112.6, 90.0, "F.Cu")
    free = lock_board.placed()
    assert where(free)["U1"] != accepted
    path = project(tmp_path, "placed()")
    put_locks(path, locks_of(free, {"U1": accepted}))
    for call in ("placed()", "placed(extra=True)"):
        project(tmp_path, call)
        d = kicadgen.load_design(path)
        assert where(d)["U1"] == accepted and d.placement["problems"] == [], call


def test_a_lock_is_an_input_of_the_placement_cache(tmp_path, monkeypatch):
    """The places found before the lock are not read for the locked design, nor the locked ones after the
    unlock; each design's own are read again, and give the same board."""
    monkeypatch.setattr(placer, "CACHE", tmp_path / "cache.json")
    path = project(tmp_path, "placed()")
    before = kicadgen.load_design(path)
    data = locks_of(before, {"U1": (118.4, 112.6, 90.0, "F.Cu")})
    put_locks(path, data)
    first, second = kicadgen.load_design(path), kicadgen.load_design(path)
    assert [d.placement["cached"] for d in (before, first, second)] == [False, False, True]
    assert where(second) == where(first) != where(before)
    layoutlock.file_of(path).unlink()
    after = kicadgen.load_design(path)
    assert after.placement["cached"] and where(after) == where(before)


def test_a_freed_part_that_is_locked_is_not_free(tmp_path):
    d = lock_board.typed()
    session = layoutlock.Session(locks_of(d, {"C1": (112.0, 114.5, 0.0, "F.Cu")}), tmp_path / "x.lock.json")
    rules = placer.Rules()
    rules.free("C1", "C2")
    with layoutlock.holding(session):
        placer.place(d, rules)
    assert where(d)["C1"] == (112.0, 114.5, 0.0, "F.Cu") and rules.freed == ["C1", "C2"]


def test_the_placer_takes_a_part_locked_at_45_degrees(tmp_path):
    path = project(tmp_path, "placed()")
    put_locks(path, locks_of(lock_board.typed(), {"C2": (125.0, 114.0, 45.0, "F.Cu")}))
    d = kicadgen.load_design(path)
    assert where(d)["C2"] == (125.0, 114.0, 45.0, "F.Cu") and d.placement["problems"] == []


# ------------------------------------------------------------------ a lock that cannot be kept


def test_a_changed_footprint_is_reported_and_nothing_is_written(tmp_path):
    path = project(tmp_path)
    put_locks(path, locks_of(lock_board.typed(), {"C1": (112.0, 105.5, 0.0, "F.Cu")}))
    pcb = write_board(path)
    before = pcb.read_bytes()
    project(tmp_path, "typed(c1=lock_board.C0805)")
    code, text = cli("design", path)
    assert code == 1, text
    assert (
        "lock: C1: its footprint was Capacitor_SMD:C_0603_1608Metric and is Capacitor_SMD:C_0805_2012Metric"
        in text
    )
    assert "Nothing is written" in text and f"workcenter unlock {path} C1" in text
    assert pcb.read_bytes() == before
    code, text = cli("--json", "design", path)
    assert code == 1 and [p["why"] for p in json.loads(text)["lock_problems"]] == ["footprint"]


def test_a_footprint_of_the_same_name_with_other_pads_is_a_changed_footprint(tmp_path):
    path = project(tmp_path)
    data = locks_of(lock_board.typed(), {"C1": (112.0, 105.5, 0.0, "F.Cu")})
    data["parts"]["C1"]["shape"] = "0" * 16
    put_locks(path, data)
    [p] = said(path)
    assert p["line"] == "C1: the pads or the courtyard of Capacitor_SMD:C_0603_1608Metric changed"


def test_every_lock_that_cannot_be_kept_is_named_in_1_run(tmp_path):
    """R2 left the design, C1 has another footprint, C2 stands on U1: 3 lines, none hides another."""
    path = project(tmp_path)
    put_locks(
        path,
        locks_of(
            lock_board.typed(),
            {
                "R2": (118.0, 114.0, 0.0, "F.Cu"),
                "C1": (112.0, 106.0, 0.0, "F.Cu"),
                "C2": (112.0, 110.0, 0.0, "F.Cu"),
            },
        ),
    )
    project(tmp_path, "typed(c1=lock_board.C0805, without=('R2',))")
    problems = said(path)
    assert {tuple(p["locks"]): p["why"] for p in problems} == {
        ("R2",): "removed",
        ("C1",): "footprint",
        ("C2",): "rule",
    }


def test_a_lock_that_now_overlaps_a_part_is_refused_with_kicads_rule(tmp_path):
    """The design types R2 on the place C2 was accepted at."""
    path = project(tmp_path)
    put_locks(path, locks_of(lock_board.typed(), {"C2": (124.0, 106.0, 0.0, "F.Cu")}))
    kicadgen.load_design(path)
    project(tmp_path, "typed(r2_at=(124.5, 106.8))")
    problems = said(path)
    assert {p["rule"] for p in problems} == {"courtyards_overlap", "shorting_items"}
    assert all(p["locks"] == ["C2"] and p["why"] == "rule" for p in problems)
    assert problems[0]["line"] == (
        "C2: courtyards_overlap: the courtyards of C2 and R2 overlap on F.Cu; the design puts R2 at "
        "(124.5, 106.8)"
    )


@needs_kicad
def test_a_place_the_design_file_types_anew_is_said_and_the_lock_holds(tmp_path):
    """R2 is locked where it stands; then the design file types it elsewhere. The lock holds, and the run
    says that the design's own place changed. With nothing typed anew there is no note."""
    path = project(tmp_path)
    write_board(path)
    layoutlock.lock(path, ["R2"], [], None, "")
    assert kicadgen.load_design(path).locks["notes"] == []
    project(tmp_path, "typed(r2_at=(121.0, 117.0))")
    d = kicadgen.load_design(path)
    assert where(d)["R2"][:2] == (118.0, 114.0)
    [note] = d.locks["notes"]
    assert note.startswith("the design file gives R2 another place than when it was locked")


@pytest.mark.parametrize(
    "at, rule",
    [
        # Pad 1 is 0.8 mm wide, 0.825 mm left of the center: 0.3 mm from the edge at x = 101.525.
        ((101.53, 118.0, 0.0, "F.Cu"), None),
        ((101.51, 118.0, 0.0, "F.Cu"), "copper_edge_clearance"),
        ((112.0, 110.0, 0.0, "B.Cu"), None),  # under U1, on the other face
        ((102.5, 109.0, 0.0, "B.Cu"), "shorting_items"),  # on the header's pads, which go through
    ],
)
def test_a_place_is_judged_on_its_own_face_and_against_the_edge(tmp_path, at, rule):
    path = project(tmp_path)
    put_locks(path, locks_of(lock_board.typed(), {"R2": at}))
    if rule is None:
        assert where(kicadgen.load_design(path))["R2"] == at
    else:
        assert rule in {p["rule"] for p in said(path)}


def test_a_courtyard_is_read_as_it_is_drawn_on_each_face():
    """A disc of 2 mm radius on the front, drawn as a circle or as 2 half-circle arcs, and a square on the
    back. A point near the disc's box corner is outside it, where a box would hold it."""

    def shape(*items: str):
        node = kicadgen.parse(f'(footprint "X:Y" {" ".join(items)})')
        return layoutlock._courtyard(kicadgen, kicadgen.Footprint("X", "Y", node, [], None))

    circle = '(fp_circle (center 0 0) (end 2 0) (layer "F.CrtYd"))'
    arcs = [
        f'(fp_arc (start -2 0) (mid 0 {y}) (end 2 0) (layer "F.CrtYd"))'
        for y in (-2, 2)
    ]  # fmt: skip
    square = '(fp_poly (pts (xy 0 0) (xy 1 0) (xy 1 1) (xy 0 1)) (layer "B.CrtYd"))'
    silk = '(fp_line (start -9 -9) (end 9 9) (layer "F.SilkS"))'
    for front in ([circle], arcs):
        got = shape(*front, square, silk)
        assert len(got["B"]) == 4
        assert layoutlock._within((0.0, 1.9), got["F"]) and layoutlock._within((-1.3, -1.3), got["F"])
        assert not layoutlock._within((1.6, 1.6), got["F"])
        assert layoutlock._areas_meet(got["F"], got["B"])
        away = [((a[0] + 1.6, a[1] + 1.6), (b[0] + 1.6, b[1] + 1.6)) for a, b in got["B"]]
        assert not layoutlock._areas_meet(got["F"], away)


def test_courtyards_that_touch_are_no_overlap(tmp_path):
    """2 0603s end to end: each courtyard is 2.96 mm long, so 2.96 mm apart they touch, which KiCad's DRC
    allows; 0.01 mm nearer they overlap."""
    path = project(tmp_path)
    put_locks(path, locks_of(lock_board.typed(), {"R2": (118.0 + 2.96, 110.0, 0.0, "F.Cu")}))
    kicadgen.load_design(path)
    put_locks(path, locks_of(lock_board.typed(), {"R2": (118.0 + 2.95, 110.0, 0.0, "F.Cu")}))
    assert [p["rule"] for p in said(path)] == ["courtyards_overlap"]


def test_a_lock_that_breaks_the_designs_own_placement_rule_is_refused_with_it(tmp_path):
    """C1 and U1 accepted far apart; then the design says C1 stands within 1 mm of U1's supply pin."""
    path = project(tmp_path, "placed()")
    places = {"U1": (110.0, 110.0, 0.0, "F.Cu"), "C1": (125.0, 110.0, 0.0, "F.Cu")}
    put_locks(path, locks_of(lock_board.typed(), places))
    kicadgen.load_design(path)
    project(tmp_path, "placed(c1_near=1.0)")
    [p] = said(path)
    assert p["locks"] == ["C1", "U1"] and p["line"].startswith("C1, U1: the design's rule `near`: near C1 to")


def test_an_accepted_gap_under_the_placers_own_spacing_is_a_note_and_under_the_designs_a_refusal(tmp_path):
    """The placer keeps 0.2 mm between courtyards where the design states nothing: room for the router. A
    reviewed 0.05 mm outranks that. The spacing a design states is its rule."""
    path = project(tmp_path, "placed()")
    places = {"R1": (120.0, 110.0, 0.0, "F.Cu"), "R2": (120.0 + 2.96 + 0.05, 110.0, 0.0, "F.Cu")}
    put_locks(path, locks_of(lock_board.typed(), places))
    d = kicadgen.load_design(path)
    assert d.placement["problems"] == []
    assert d.locks["notes"] == [
        "kept as accepted: courtyards: R1 and R2 are 0.05 mm apart, under the spacing 0.2 mm (both fixed)"
    ]
    project(tmp_path, "placed(spacing=0.2)")
    [p] = said(path)
    assert p["locks"] == ["R1", "R2"] and "the design's rule `courtyards`" in p["line"]


def test_a_reference_that_is_another_part_now_is_noted(tmp_path):
    """Same footprint, other nets: the place is kept and the change is said, since a renumbered design may
    hold another part under the name."""
    path = project(tmp_path, "typed(c1_nets={'1': 'OUT', '2': 'GND'})")
    put_locks(path, locks_of(lock_board.typed(), {"C1": (112.0, 105.5, 0.0, "F.Cu")}))
    d = kicadgen.load_design(path)
    assert d.locks["notes"] == ["C1 joins other nets than when its place was accepted: look at it again"]


# ------------------------------------------------------------------ accepted copper


def out_track(d: kicadgen.Design, whole: bool = True) -> dict:
    """OUT from R1 pad 2 to R2 pad 1, by a corner beside them."""
    a, b = d.pad_at("R1", "2"), d.pad_at("R2", "1")
    m = [a[0], 112.0]
    n = [b[0], 112.0]
    rows = [["F.Cu", 0.3, *a, *m], ["F.Cu", 0.3, *sorted([m, n])[0], *sorted([m, n])[1]]]
    rows += [["F.Cu", 0.3, *n, *b]]
    pads = {"R1.2": list(a), "R2.1": list(b)}
    return {"OUT": {"whole": whole, "tracks": rows, "vias": [], "pads": pads}}


BOTH = {"R1": (118.0, 110.0, 0.0, "F.Cu"), "R2": (118.0, 114.0, 0.0, "F.Cu")}


def test_accepted_copper_joins_the_hand_copper_and_replaces_what_the_design_draws_on_its_net(tmp_path):
    path = project(tmp_path, "typed(extra=True, tracks=True)")
    d0 = lock_board.typed()
    put_locks(path, locks_of(d0, BOTH, out_track(d0)))
    d = kicadgen.load_design(path)
    assert [s[0] for s in d.segments] == ["/DRV", "/OUT", "/OUT", "/OUT"] and d.locks["copper"] == ["OUT"]
    a, b = d.pad_at("U1", "4"), d.pad_at("R1", "1")
    row = ["F.Cu", 0.5, *a, *b]
    copper = {"DRV": {"whole": True, "tracks": [row], "vias": [], "pads": {"R1.1": list(b)}}}
    put_locks(path, locks_of(d0, BOTH, copper))
    assert [(s[0], s[3]) for s in kicadgen.load_design(path).segments] == [("/DRV", 0.5)]


def test_copper_whose_pad_moved_is_refused_with_both_places(tmp_path):
    path = project(tmp_path, "typed(r2_at=(118.0, 116.0))")
    d0 = lock_board.typed()
    put_locks(path, locks_of(d0, {"R1": BOTH["R1"]}, out_track(d0)))
    [p] = said(path)
    assert p["locks"] == ["net OUT"] and p["why"] == "pads"
    assert "R2.1 was at (117.175, 114) and is at (117.175, 116) now" in p["line"]


def test_copper_that_now_shorts_another_part_is_refused_with_the_rule(tmp_path):
    """The design moves C2 (VCC, GND) onto the accepted copper of OUT."""
    path = project(tmp_path)
    d0 = lock_board.typed()
    copper = out_track(d0)
    copper["OUT"]["tracks"].append(["B.Cu", 0.3, 118.0, 112.0, 124.0, 112.0])
    put_locks(path, locks_of(d0, {**BOTH, "C2": (122.0, 112.0, 0.0, "B.Cu")}, copper))
    rules = {(tuple(p["locks"]), p["rule"]) for p in said(path)}
    assert (("C2", "net OUT"), "shorting_items") in rules


def test_the_placer_keeps_a_free_part_off_accepted_copper(tmp_path):
    """The placer puts R2 where the accepted track of DRV runs when it does not know the track; with the
    lock, no free part's pad of another net is nearer the track than the clearance, 0.2 mm."""
    path = project(tmp_path, "placed(extra=True)")
    d0 = kicadgen.load_design(path)
    victim = next(p for p in d0.parts if p.ref == "R4")
    x, y = victim.pcb_at
    row = ["F.Cu", 0.3, x - 2.0, y, x + 2.0, y]
    copper = {"DRV": {"whole": True, "tracks": [row], "vias": [], "pads": {}}}
    put_locks(path, locks_of(d0, {}, copper))
    d = kicadgen.load_design(path)
    assert d.placement["problems"] == []
    a, b = (x - 2.0, y), (x + 2.0, y)
    for box in d.pad_boxes():
        if box.net != "/DRV" and box.layer == "F.Cu":
            ring = [(box.x1, box.y1), (box.x2, box.y1), (box.x2, box.y2), (box.x1, box.y2)]
            assert kicadgen._seg_polygon_dist(a, b, ring) - 0.15 >= 0.2 - 1e-6, (box.ref, box.number)


def test_accepted_copper_of_a_hand_class_is_what_the_router_leaves_alone(tmp_path):
    """OUT is drawn by hand (route="hand"): the DSN hands the router the accepted copper as fixed wiring,
    and the class still names the net as one it does not route."""
    path = project(tmp_path, "typed(hand=True)")
    d0 = lock_board.typed()
    put_locks(path, locks_of(d0, BOTH, out_track(d0)))
    d = kicadgen.load_design(path)
    assert d.hand_classes() == ("drawn",) and len(d.segments) == 3
    assert d.dsn().count("(type fix)") == 3


# ------------------------------------------------------------------ the file


def test_the_file_is_1_line_a_part_and_the_same_bytes_whatever_the_order():
    d = lock_board.typed()
    one = locks_of(d, {"R2": BOTH["R2"], "R1": BOTH["R1"]}, out_track(d))
    two = locks_of(d, {"R1": BOTH["R1"], "R2": BOTH["R2"]}, out_track(d))
    two["copper"]["OUT"]["tracks"].reverse()
    text = layoutlock.dumps(one)
    assert text == layoutlock.dumps(two)
    assert sum(line.startswith('  "R') for line in text.splitlines()) == 2
    assert json.loads(text)["copper"]["OUT"]["whole"] is True


@pytest.mark.parametrize(
    "text, why",
    [
        ("{", "cannot be read"),
        ("[]", "not a lock file of format 1"),
        ('{"format": 2}', "not a lock file of format 1"),
        ('{"format": 1, "parts": {"R1": {"at": [1, 2]}}}', "the lock of R1 is not whole"),
        ('{"format": 1, "copper": {"A": {"tracks": []}}}', "the copper lock of A is not whole"),
        ('{"format": 1, "parts": {"R1": {}, "R1": {}}}', "R1 is written 2 times"),
    ],
)
def test_a_lock_file_that_cannot_be_read_stops_the_design(tmp_path, text, why):
    path = project(tmp_path)
    layoutlock.file_of(path).write_text(text, encoding="utf-8")
    with pytest.raises(ValueError, match=why):
        kicadgen.load_design(path)
    code, out = cli("design", path)
    assert code == 1 and why in out and not list(tmp_path.glob("*.kicad_pcb"))


def test_unlock_takes_out_what_it_is_told_and_refuses_a_name_that_is_not_locked(tmp_path):
    path = project(tmp_path)
    d = lock_board.typed()
    put_locks(path, locks_of(d, BOTH, out_track(d)))
    code, text = cli("unlock", tmp_path, "R9")
    assert code == 1 and "R9: not locked" in text
    assert cli("unlock", tmp_path)[0] == 1
    code, text = cli("unlock", tmp_path, "R1", "--net", "OUT")
    assert code == 0 and "1 lock(s) left" in text
    assert list(layoutlock.read(layoutlock.file_of(path))["parts"]) == ["R2"]
    assert cli("unlock", path, "--all")[0] == 0 and not layoutlock.file_of(path).exists()


# ------------------------------------------------------------------ `workcenter lock`


@needs_kicad
def test_a_part_moved_by_hand_in_the_board_file_is_locked_and_comes_back(tmp_path):
    """The round trip: design, a person's move, lock, design. The board the last design writes holds the
    move, and the lock says which other moved part it does not hold."""
    path = project(tmp_path)
    assert cli("design", path)[0] == 0
    pcb = tmp_path / "lockboard.kicad_pcb"
    edit(pcb, {"R2": (120.5, 115.5, 90), "C2": (125.0, 107.0, 0)})
    code, text = cli("lock", tmp_path, "R2", "--note", "beside the header")
    assert code == 0, text
    assert "the next `design` moves 1: C2" in text
    code, text = cli("design", path)
    assert code == 0 and "locked: 1 part(s) kept from design.lock.json" in text, text
    parts = kicadgen.board_parts(pcb.read_text(encoding="utf-8"))
    assert parts["R2"][1] == (120.5, 115.5, 90.0) and parts["C2"][1] == (124.0, 106.0, 0.0)
    first = layoutlock.file_of(path).read_bytes()
    code, text = cli("lock", tmp_path, "R2", "--note", "beside the header")
    assert code == 0 and "as it was" in text and layoutlock.file_of(path).read_bytes() == first


@needs_kicad
def test_a_place_that_breaks_a_drc_rule_is_not_locked(tmp_path):
    path = project(tmp_path)
    pcb = write_board(path)
    edit(pcb, {"R2": (118.6, 110.4, 0)})
    code, text = cli("lock", tmp_path, "R2")
    assert code == 1 and "lock refused: nothing is written" in text, text
    assert "R2: courtyards_overlap: the courtyards of R1 and R2 overlap" in text
    assert not layoutlock.file_of(path).exists()


@needs_kicad
def test_kicads_own_drc_judges_what_this_file_does_not(tmp_path, monkeypatch):
    """With the judge here silent, KiCad's DRC of the board refuses the same place by the same rule."""
    path = project(tmp_path)
    pcb = write_board(path)
    edit(pcb, {"R2": (118.6, 110.4, 0)})
    monkeypatch.setattr(layoutlock.Session, "_judge", lambda *a: None)
    with pytest.raises(layoutlock.NotHonoured) as caught:
        layoutlock.lock(path, ["R2"], [], None, "")
    assert "courtyards_overlap" in {p["rule"] for p in caught.value.problems}
    assert not layoutlock.file_of(path).exists()


def test_with_no_kicad_nothing_is_locked_and_the_exit_code_is_2(tmp_path, monkeypatch, capsys):
    path = project(tmp_path)
    write_board(path)

    def absent(*a, **k):
        raise FileNotFoundError("kicad-cli")

    monkeypatch.setattr(kicadgen, "drc_report", absent)
    args = type("A", (), dict(project=str(path), refs=["R2"], net=[], board=None, note="", list=False))
    assert layoutlock.run_lock(args) == 2
    assert "did not judge" in capsys.readouterr().out and not layoutlock.file_of(path).exists()


def test_a_board_with_another_footprint_than_the_design_is_not_locked(tmp_path):
    path = project(tmp_path)
    write_board(path)
    project(tmp_path, "typed(c1=lock_board.C0805)")
    with pytest.raises(layoutlock.Refused, match="change the design file"):
        layoutlock.lock(path, ["C1"], [], None, "")
    with pytest.raises(layoutlock.Refused, match="no such part"):
        layoutlock.lock(path, ["R9"], [], None, "")


def draw(pcb: Path, d: kicadgen.Design, rows: list[tuple]) -> None:
    """Tracks added to a board file, as (net, a, b, width, layer, locked in KiCad)."""
    root = kicadgen.parse(pcb.read_text(encoding="utf-8"))
    ids = d.net_ids()
    for net, a, b, w, layer, held in rows:
        node = ["segment", ["start", *map(kicadgen.fmt, a)], ["end", *map(kicadgen.fmt, b)]]
        node += [["width", kicadgen.fmt(w)], ["layer", kicadgen.Q(layer)]]
        node += ([["locked", "yes"]] if held else []) + [["net", str(ids[net]), kicadgen.Q(net)]]
        root.append(node)
    pcb.write_text(kicadgen.dumps(root), encoding="utf-8")


@needs_kicad
def test_with_no_names_every_part_and_the_copper_locked_in_kicad_are_kept(tmp_path):
    path = project(tmp_path)
    pcb = write_board(path)
    d = lock_board.typed()
    a, b = d.pad_at("U1", "4"), d.pad_at("R1", "1")
    draw(
        pcb, d, [("/DRV", a, b, 0.4, "F.Cu", True), ("/OUT", (118.0, 118.0), (122.0, 118.0), 0.2, "F.Cu", 0)]
    )
    code, text = cli("lock", tmp_path)
    assert code == 0, text
    data = layoutlock.read(layoutlock.file_of(path))
    assert sorted(data["parts"]) == sorted(p.ref for p in d.parts) and list(data["copper"]) == ["DRV"]
    lock = data["copper"]["DRV"]
    assert lock["whole"] is False and sorted(lock["pads"]) == ["R1.1", "U1.4"] and len(lock["tracks"]) == 1
    # The board written again has the track and not KiCad's lock on it: a second `lock` still keeps it.
    write_board(path)
    assert cli("lock", tmp_path)[0] == 0
    assert layoutlock.read(layoutlock.file_of(path)) == data


@needs_kicad
def test_a_net_locked_by_name_keeps_all_its_copper_and_an_arc_is_refused(tmp_path):
    path = project(tmp_path)
    pcb = write_board(path)
    d = lock_board.typed()
    draw(pcb, d, [(*("/OUT", tuple(r[2:4]), tuple(r[4:6]), r[1], r[0]), False)
                  for r in out_track(d)["OUT"]["tracks"]])  # fmt: skip
    code, text = cli("lock", tmp_path, "--net", "OUT")
    assert code == 0, text
    got = layoutlock.read(layoutlock.file_of(path))
    assert got["parts"] == {} and got["copper"]["OUT"]["whole"] and len(got["copper"]["OUT"]["tracks"]) == 3
    text = pcb.read_text(encoding="utf-8").rstrip()[:-1]
    arc = "(arc (start 118 117) (mid 119 117.5) (end 120 117) (width 0.2) (layer F.Cu) (net %d))"
    pcb.write_text(text + arc % d.net_ids()["/OUT"] + ")", encoding="utf-8")
    code, text = cli("lock", tmp_path, "--net", "OUT")
    assert code == 1 and "net OUT: an arc" in text


# ------------------------------------------------------------------ the router and the guard


def rows_project(tmp_path: Path) -> Path:
    from test_routers import design_file

    return design_file(tmp_path)


@needs_kicad
def test_a_worse_route_leaves_the_board_with_the_locked_part_and_a_new_lock_is_not_compared(tmp_path):
    """R1 locked 1 mm up. The first route joins all 3 nets; a second one that joins 1 is worse, so the board
    before stays, R1 on its lock. Then R1 is locked elsewhere: the board before is another placement, the
    guard compares nothing, and the lock is on the board that is written."""
    from test_routers import route, session, standin

    path = rows_project(tmp_path)
    pcb = tmp_path / "out" / "rows.kicad_pcb"

    def lock_r1(y: float) -> kicadgen.Design:
        layoutlock.file_of(path).unlink(missing_ok=True)
        put_locks(path, locks_of(kicadgen.load_design(path), {"R1": (110.0, y, 0.0, "F.Cu")}))
        return kicadgen.load_design(path)

    def r1_at() -> tuple:
        return kicadgen.board_parts(pcb.read_text(encoding="utf-8"))["R1"][1]

    d = lock_r1(104.0)
    code, text = route(tmp_path, standin(tmp_path, ses=session(["A", "B", "C"], d)), design=path)
    assert code == 0 and "locked: 1 part(s)" in text, text
    kept = pcb.read_bytes()
    assert r1_at() == (110.0, 104.0, 0.0)
    env = standin(tmp_path, ses=session(["A"], d))
    code, text = route(tmp_path, env, design=path)
    assert code == 1 and "The board is the one before this route" in text, text
    assert pcb.read_bytes() == kept
    d = lock_r1(103.0)
    code, text = route(tmp_path, standin(tmp_path, ses=session(["A"], d)), design=path, json_out=True)
    said = json.loads(text)
    assert code == 1 and "R1 moved" in said["route"]["before"] and "worse" not in said["route"], text
    assert r1_at() == (110.0, 103.0, 0.0) and said["locks"]["problems"] == []


@needs_kicad
def test_the_guard_puts_back_a_board_of_the_same_locks_and_compares_none_of_other_locks(tmp_path):
    """The guard's own function on boards written with 1 track a net in place of a route: 3 nets joined,
    then 1. With R1's lock unchanged the board of 3 is written back; with R1 locked elsewhere the 2 boards
    are 2 placements and the new one stays."""
    from test_engine_lookup import load_cli
    from test_routers import ENDS

    wc = load_cli()
    path = rows_project(tmp_path)
    out = tmp_path / "out"
    pcb = out / "rows.kicad_pcb"

    def written(y: float, nets: str) -> kicadgen.Design:
        layoutlock.file_of(path).unlink(missing_ok=True)
        put_locks(path, locks_of(kicadgen.load_design(path), {"R1": (110.0, y, 0.0, "F.Cu")}))
        d = kicadgen.load_design(path)
        for net in nets:
            left, right = ENDS[net]
            d.track(net, [d.pad_at(left, "2"), d.pad_at(right, "1")])
        d.write(out)
        return d

    written(104.0, "ABC")
    kept = pcb.read_bytes()
    for y, worse in ((104.0, True), (103.0, False)):
        held = wc.board_before(pcb, out / "build" / "route" / "before")
        d = written(y, "A")
        route = {"unconnected": 2, "errors": {}}
        assert wc.never_worse(d, route, held, out) is worse, route
        at = kicadgen.board_parts(pcb.read_text(encoding="utf-8"))["R1"][1]
        assert at == (110.0, y, 0.0) and (pcb.read_bytes() == kept) is worse
        assert layoutlock.read_back(d, pcb) == []
    assert "R1 moved" in route["before"]


def test_a_written_board_without_the_lock_is_named(tmp_path):
    path = project(tmp_path)
    put_locks(path, locks_of(lock_board.typed(), {"R2": (120.0, 116.0, 0.0, "F.Cu")}, None))
    pcb = write_board(path)
    d = kicadgen.load_design(path)
    assert layoutlock.read_back(d, pcb) == []
    edit(pcb, {"R2": (120.0, 116.5, 0)})
    assert layoutlock.read_back(d, pcb) == ["R2: the written board does not hold it at its locked place"]


@needs_kicad
@pytest.mark.parametrize("router", ["freerouting", "tracewright"])
def test_a_real_router_keeps_locked_parts_and_leaves_locked_copper_of_a_hand_class_as_drawn(tmp_path, router):
    """R1 and R2 locked, all of OUT's copper between them locked, and OUT in a hand class. After a route of
    the rest, the 2 parts are on their locks and OUT holds the 3 accepted tracks, no other and no via."""
    import routers

    found = {**routers.ROUTERS, **routers.BOARD_ROUTERS}[router]
    if found.absent():
        pytest.skip(found.absent())
    path = project(tmp_path, "typed(extra=True, hand=True)")
    d0 = lock_board.typed()
    data = locks_of(d0, BOTH, out_track(d0))
    put_locks(path, data)
    code, text = cli("--json", "design", path, "--route", "--router", router)
    got = json.loads(text)
    assert got["locks"]["problems"] == [] and got["locks"]["parts"] == ["R1", "R2"], text
    assert got["route"]["router"] == router and not {"failed", "refused", "skip"} & set(got["route"]), text
    held = kicadgen.board_copper(tmp_path / "lockboard.kicad_pcb")
    ends = sorted(sorted([s[1], s[2]]) for s in held["segments"] if s[0] == "/OUT")
    rows = data["copper"]["OUT"]["tracks"]
    want = sorted(sorted([tuple(map(float, r[2:4])), tuple(map(float, r[4:6]))]) for r in rows)
    assert [[tuple(round(v, 3) for v in p) for p in e] for e in ends] == [
        [tuple(round(v, 3) for v in p) for p in e] for e in want
    ]
    assert not [v for v in held["vias"] if v[0] == "/OUT"]
    assert {s[0] for s in held["segments"]} > {"/OUT"}  # the router routed the rest


# ------------------------------------------------------------------ a board KiCad's own editor saved


@needs_pcbnew
@needs_kicad
def test_a_board_saved_by_kicad_with_parts_moved_turned_and_flipped(tmp_path):
    """KiCad's own editor code moves R2, turns C2 45 degrees and flips R1 left to right, as its F key does.
    After `lock` and `design`, each pad of the 3 stands where KiCad had it, to 1 um, on KiCad's face."""
    path = project(tmp_path)
    pcb = write_board(path)
    child = """
import json, sys, pcbnew
board = pcbnew.LoadBoard(sys.argv[1])
if len(sys.argv) > 2:
    mm = lambda x, y: pcbnew.VECTOR2I(pcbnew.FromMM(x), pcbnew.FromMM(y))
    board.FindFootprintByReference("R2").SetPosition(mm(120.123456, 115.4))
    board.FindFootprintByReference("C2").SetOrientationDegrees(45)
    r1 = board.FindFootprintByReference("R1")
    r1.SetPosition(mm(118.5, 109.0))
    r1.SetOrientationDegrees(30)
    r1.Flip(r1.GetPosition(), pcbnew.FLIP_DIRECTION_LEFT_RIGHT)
    pcbnew.SaveBoard(sys.argv[1], board)
    board = pcbnew.LoadBoard(sys.argv[1])
out = {}
for fp in board.GetFootprints():
    for pad in fp.Pads():
        at = pad.GetPosition()
        out[fp.GetReference() + "." + pad.GetNumber()] = [at.x / 1e6, at.y / 1e6, fp.IsFlipped()]
print("PADS " + json.dumps(out))
"""

    def pads(*args: str) -> dict:
        proc = subprocess.run(
            [sys.executable, "-c", child, str(pcb), *args], capture_output=True, text=True, check=True
        )
        return json.loads(next(x for x in proc.stdout.splitlines() if x.startswith("PADS "))[5:])

    hand = pads("edit")
    assert hand["R1.1"][2] is True
    code, text = cli("lock", tmp_path, "R1", "R2", "C2")
    assert code == 0, text
    code, text = cli("design", path)
    assert code == 0, text
    again = pads()
    for name, (x, y, back) in hand.items():
        assert math.dist(again[name][:2], (x, y)) < 1e-3 and again[name][2] == back, name
