"""What a README says has a check behind it: `workcenter claims`, the CLAIMS line of `workcenter gates`,
and the README `workcenter new` starts a project with.

A published example said its mounting holes were bare with nothing tied to them, no check stood behind
the sentence, and every gate was GREEN (M377). Most tests here judge a README against gate results made
by hand, so they start no engine; the last ones run the fixtures `*-claims*` for real.
"""

from __future__ import annotations

import argparse
import importlib.machinery
import json
import re
import shutil
import subprocess
import sys
import types
from pathlib import Path

import pytest
from conftest import engine, engine_absent

ROOT = Path(__file__).resolve().parents[1]
CLI = ROOT / "tools" / "workcenter"
BOARDS = ROOT / "tests" / "boards"
sys.path.insert(0, str(ROOT / "tools"))
import claims  # noqa: E402
import guide  # noqa: E402

needs_engines = engine(
    pytest.mark.skipif(
        bool(engine_absent("kicad-cli") or engine_absent("ngspice")),
        reason="kicad-cli and ngspice are not both installed",
    )
)
RULES = json.loads((ROOT / "rules" / "claims.json").read_text(encoding="utf-8"))
STATUS = (
    "This board is a design that has not been built. The gates and the parts' datasheets are what "
    "stands behind this page.\n"
)
NONE = "none: not verified"
SOURCES = "MPN,Kind,URL,File\nTPS22917DBVR,datasheet,https://example.com/s.pdf,datasheets/TPS22917.pdf\n"
PARTS = "Value,Footprint,Qty,Manufacturer,MPN,Supplier,SKU,Pack,Breaks\nswitch,,1,TI,TPS22917DBVR,,,,\n"


def load_cli():
    loader = importlib.machinery.SourceFileLoader("workcenter_cli_claims", str(CLI))
    module = types.ModuleType("workcenter_cli_claims")
    module.__file__ = str(CLI)
    sys.modules[module.__name__] = module  # dataclasses look the defining module up here
    loader.exec_module(module)
    return module


def words_in(text: str) -> set[str]:
    return {h.id for h in claims.scan(text).hits}


# ---------------------------------------------------------------- the words


@pytest.mark.parametrize("word", RULES["words"], ids=lambda w: w["id"])
def test_every_word_has_its_reason_its_kinds_and_an_example_it_finds(word):
    assert len(word["why"]) > 20 and set(word["kinds"]) <= set(RULES["kinds"])
    for example in word["examples"]:
        assert word["id"] in words_in(example), example


@pytest.mark.parametrize(
    "sentence",
    [
        "The mounting holes are isolated from GND.",
        "The plane is kept apart from the screws.",
        "GND does not touch the holes.",
        "There is no connection between the panel's 0 V and the cabinet.",
        "Nothing ties GND to them.",
        "The screw and the plane never meet.",
        "The copper stops short of every hole.",
        "The copper keeps its distance and stays well clear of the metal.",
        "The holes have nothing in common with GND.",
        "The case and the circuit are electrically separate.",
        "GND isn't connected to the case.",
        "GND isn’t connected to the case.",
        "The holes are **iso**lated from GND.",
        "The holes are iso<b></b>lated from GND.",
        "The holes are iso\u200blated from GND.",
        "The holes are ISOLATED.",
        "The holes do\nnot touch the plane.",
        "- The holes do\n  not touch the plane.",
        "| Holes | not connected to GND |",
        "## Isolated inputs",
        "![The isolated holes](docs/a.png)",
        '<img src="a.png" alt="the isolated holes">',
        "> The holes are free of any contact with GND.",
        "```\nThe holes are isolated.\n```",
        "No copper reaches the screw.",
        "The screws see no copper.",
        "The pour avoids the holes.",
        "Each hole has a copper-free ring.",
        "The chassis and circuit ground are kept independent.",
        "The cabinet and the circuit go their own ways.",
        "There is ample room between the screw and the plane.",
        "Without a path to earth, the panel stays quiet.",
        "The holes are not only isolated but large.",
        "The &#105;solated holes.",
    ],
)
def test_isolation_is_found_however_it_is_said(sentence):
    found = [h for h in claims.scan(sentence).hits if "isolation" in h.kinds]
    assert found, sentence


def test_a_word_of_two_alphabets_is_a_failure():
    """A Cyrillic letter in `isolated` reads the same and matches no pattern."""
    page = claims.scan("The holes are is\u043elated.")
    assert any("2 alphabets" in line for line in page.problems)
    assert claims.scan("R1 is 10 k\u03a9, C1 4.7 \u00b5F.").problems == []


@pytest.mark.parametrize(
    "sentence",
    [
        "R1 and R2 halve the supply.",
        "The ports are not isolated from each other.",
        "The board has not been tested.",
        "It has not been built or tested.",
        "The deck is `sim/protected.cir`.",
        "Run `workcenter gates . --strict` in this folder.",
        "<!-- The holes are isolated. -->",
        "See [the notes](docs/isolated.md).",
        "Never edit the `.kicad_*` files.",
        "Version 1.2 of 2026-12-24 has 4 holes and U1.",
    ],
)
def test_a_sentence_that_promises_nothing_is_no_claim(sentence):
    assert claims.scan(sentence).hits == [], sentence


@pytest.mark.parametrize(
    ("text", "values"),
    [
        ("It takes 18 to 28 V.", [18, 28]),
        ("It takes 18-28 V.", [18, 28]),
        ("From -40 to 85 °C.", [-40, 85]),
        ("From −40 °C.", [-40]),
        ("The board is 84.4 x 64 mm.", [84.4, 64]),
        ("a 10 kΩ part", [10e3]),
        ("4.7 µF and 100nF", [4.7e-6, 100e-9]),
        ("1.5 inches", [38.1]),
        ("twenty-four volts", [24]),
        ("two hundred milliamps", [0.2]),
        ("5 millivolts", [0.005]),
        ("a 4-layer board", [4]),
        ("1,200 hours", [1200 * 3600]),
        ("5 % off", [5]),
        ("the +3V3 rail and U12", []),
        ("5 in a row", []),
    ],
)
def test_every_number_with_a_unit_is_read(text, values):
    got = [h.value for h in claims.scan(text).hits if h.id == "number"]
    assert got == pytest.approx(values)


@pytest.mark.parametrize(
    ("text", "values"),
    [
        ("The halves hold 5000 VRMS.", [5000]),
        ("60 VDC, 5 kVrms and 8 kVpk", [60, 5e3, 8e3]),
        ("It runs to 398 K.", [398]),
        ('The ring is 0.2 in wide, or 0.25".', [5.08, 6.35]),
        ("300 microns, 120 thou", [0.3, 3.048]),
        ("half a millimetre and a quarter of an inch", [0.5, 6.35]),
        ("It takes five kV.", [5e3]),
        ("The 0 V plane and the 5 V logic", []),  # nets, by the names they go by
        ("a 12 ADC board", []),
        ("Version 2.5 in the list", []),
    ],
)
def test_a_number_is_read_in_the_units_a_reader_writes(text, values):
    got = sorted(h.value for h in claims.scan(text).hits if h.id == "number")
    assert got == pytest.approx(sorted(values))


@pytest.mark.parametrize(
    "sentence",
    [
        "The holes see laminate and nothing else on every layer, so any steel screw can be used.",
        "By design, the screws meet laminate and nothing else.",
        "The four corners are pure FR-4 on all layers, so any metal standoff can be used.",
        "Put it in a steel box with metal standoffs; the electronics neither know nor care.",
        "H1 and H2 are islands.",
        "You can touch any screw while it runs.",
        "Swap the two leads and it carries on as if nothing happened.",
        "Connect the battery either way round.",
        "Hot-plug it as often as you like.",
        "Built to IEC 62368-1.",
        "A UL 864 board.",
        "`make no mistake: the holes are isolated from GND`",
        '[board](a.png "The holes are isolated from GND")',
        "```\npython powered, and the holes are isolated\n```",
    ],
)
def test_a_promise_in_plain_words_asks_for_an_entry(sentence):
    assert claims.scan(sentence).hits, sentence


@pytest.mark.parametrize(
    "sentence",
    [
        "Verified on the bench against the simulated rail.",
        "All 5 boards were tested for a week.",
        "Hundreds of customers use it.",
        "Mine has powered a lamp since June.",
        "Rev A silicon works.",
        "The boards came back from JLCPCB and light up.",
        "The photo shows a finished one, soldered by hand.",
    ],
)
def test_a_board_that_exists_asks_for_the_build_record_however_it_is_said(tmp_path, sentence):
    """`The gates passed and all 5 boards were tested` let its `gates` stand for the bench."""
    entry = {"quote": sentence, "kind": "status", "evidence": {"gate": "erc"}}
    got = judged(make(tmp_path, sentence, [entry]))
    assert any("build-record.json" in line for line in got.failures), got.failures
    assert not any(row["held"] for row in got.claims)  # nor is it shown beside a clean ERC as held


@pytest.mark.parametrize(
    "sentence",
    [
        "License: provided without warranty.",
        "Order from a fab you trust; protect your eyes when you solder.",
        "There is no isolation between the halves.",
        "No creepage test or hipot test has been run.",
        "# Isolation",
        "R1 is a metal film resistor.",
        "The field wiring lands on the black screw terminals along its front edge.",
    ],
)
def test_a_true_plain_sentence_asks_for_nothing(sentence):
    assert claims.scan(sentence).hits == [], sentence


@pytest.mark.parametrize(
    "sentence",
    [
        "Les trous de fixation sont isolés de la masse sur toutes les couches.",
        "Die Schraube ist von GND getrennt.",
        "Los tornillos no tocan el plano de masa.",
        "安装孔与地隔离,输入有浪涌保护。",
        "Крепёжные отверстия изолированы от земли.",
    ],
)
def test_a_sentence_in_another_language_is_named_as_not_read(sentence):
    page = claims.scan(f"It is small. It is red.\n\n{sentence}")
    assert len(page.problems) == 1 and "README.md:3: " in page.problems[0], page.problems
    assert "not in English" in page.problems[0]
    whole = claims.scan(sentence)
    assert not whole.english and "most of it is not in English" in whole.problems[0]


def test_a_generated_block_is_skipped_in_the_gates_report_alone():
    block = "<!-- workcenter gates x -->\n| DRC | isolated |\n<!-- /workcenter gates x -->\n"
    assert claims.scan(block, "docs/gates.md").hits == []
    assert claims.scan(block, "README.md").hits != []


# ---------------------------------------------------------------- the judgment


def result(cli, gate, status="pass", **details):
    return cli.Result(gate, status, "made up", {"failures": [], "warnings": [], **details})


def hole(ref, bond="none", failures=(), mounting=True):
    return {
        "ref": ref,
        "kind": "bare",
        "at": [0, 0],
        "drill": [3.2, 3.2],
        "says": "M3",
        "mounting": mounting,
        "layers": {"F.Cu": {"least": 2.1, "limit": 2.051, "net": "GND", "what": "pour", "why": ""}},
        "failures": list(failures),
    }


def passes(cli, holes=(), low=2.47, high=2.53):
    """The 4 gates' results of a board whose divider gives 2.5 V, `low` to `high` over its corners."""
    bored = {"red": False, "summary": "", "lines": [], "failures": [], "warnings": [], "holes": list(holes)}
    zero = {"error": 0, "warning": 0}
    counts = {"violations": zero, "unconnected_items": zero, "schematic_parity": zero}
    deck = {
        "measures": {"vout": 2.5},
        "corners": {"runs": 8, "envelope": {"vout": {"min": low, "max": high}}},
        "checks": {"vout": {"value": 2.5, "min": 2.45, "max": 2.55, "held": True}},
    }
    return [
        result(cli, "erc", counts=zero),
        result(cli, "drc", counts=counts, holes=bored),
        result(cli, "sim", decks={"div": deck}),
        result(cli, "export"),
    ]


def make(tmp_path: Path, body: str, entries: list | None, holes: dict | None = None, **files) -> Path:
    proj = tmp_path / "p"
    (proj / "sim").mkdir(parents=True)
    (proj / "README.md").write_text(f"# P\n\n{STATUS}\n## What it does\n\n{body}\n", encoding="utf-8")
    if entries is not None:
        (proj / "claims.json").write_text(json.dumps({"claims": entries}), encoding="utf-8")
    if holes:
        entry = {"fastener": "M3", "front": "washer", "back": "standoff"}
        said = {"holes": {ref: {**entry, "bond": bond} for ref, bond in holes.items()}}
        (proj / "mounting.json").write_text(json.dumps(said), encoding="utf-8")
    for name, text in files.items():
        path = proj / name.replace("__", "/")
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")
    (proj / "sim" / "div.cir").write_text("* a divider\n", encoding="utf-8")
    return proj


def judged(proj: Path, results=None, strict=True, cli=None):
    cli = cli or load_cli()
    project = cli.find_project(str(proj))
    return claims.judge(project, proj / "build", cli, strict, passes(cli) if results is None else results)


VOUT = {
    "quote": "The output is 2.5 V.",
    "kind": "number",
    "evidence": {"deck": "div", "measure": "vout", "min": 2.45, "max": 2.55},
}


def test_a_readme_whose_every_claim_is_held_is_held(tmp_path):
    cli = load_cli()
    body = "The output is 2.5 V. The mounting holes are isolated from GND."
    entry = {
        "quote": "The mounting holes are isolated from GND.",
        "kind": "isolation",
        "evidence": {"hole": ["H1", "H2"]},
    }
    proj = make(tmp_path, body, [VOUT, entry], {"H1": "none", "H2": "none"})
    got = judged(proj, passes(cli, [hole("H1"), hole("H2")]), cli=cli)
    assert (got.failures, got.held) == ([], True)
    assert "2.47 to 2.53" in got.claims[0]["said"] and "H1" in got.claims[1]["said"]


def test_a_sentence_with_no_entry_fails_and_names_its_file_line_and_word(tmp_path):
    got = judged(make(tmp_path, "The holes are isolated.", None))
    assert not got.held
    assert got.failures == ['README.md:7: "isolated" has no entry in claims.json: The holes are isolated.']


def test_a_quote_that_left_the_readme_fails(tmp_path):
    got = judged(make(tmp_path, "The output is 2.5 V.", [VOUT, {**VOUT, "quote": "The input is 5 V."}]))
    assert got.failures == ['claim 2: README.md does not say "The input is 5 V."']


def test_a_quote_said_twice_in_two_sentences_fails(tmp_path):
    """A phrase short enough to stand in 2 sentences would lend 1 check to both."""
    body = "The holes are isolated from GND. The USB port and the holes are isolated from GND."
    entry = {"quote": "holes are isolated from GND", "kind": "isolation", "evidence": NONE}
    got = judged(make(tmp_path, body, [entry]))
    assert any("2 times" in line for line in got.failures)


def test_a_quote_of_two_words_fails(tmp_path):
    entry = {"quote": "are isolated", "kind": "isolation", "evidence": {"hole": "H1"}}
    got = judged(make(tmp_path, "The holes are isolated.", [entry]))
    assert any("3 words" in line for line in got.failures)


@pytest.mark.parametrize(
    ("evidence", "why"),
    [
        ({"deck": "div", "measure": "vout", "max": 2.52}, "2.53"),
        ({"deck": "div", "measure": "iout", "max": 2.52}, "iout"),
        ({"deck": "gone", "measure": "vout", "max": 2.52}, "gone"),
        ({"deck": "div", "measure": "vout"}, "bound"),
        ({"net": "VIN"}, "ratings.json"),
        ({"part": "R9"}, "schematic"),
        ({"facts": "library/facts/x.json", "at": "thermal.theta_ja"}, "x.json"),
        ({"deck": "div", "measure": "vout", "max": 2.6, "min": 2.4, "speed": 1}, "speed"),
        ({"trust": "me"}, "evidence"),
        ("the author", "evidence"),
    ],
)
def test_evidence_that_is_not_there_or_does_not_hold_fails(tmp_path, evidence, why):
    got = judged(make(tmp_path, "The output is 2.5 V.", [{**VOUT, "evidence": evidence}]))
    assert len(got.failures) == 1 and why in got.failures[0], got.failures


@pytest.mark.parametrize("kind", ["protection", "number"])
def test_a_bound_the_author_typed_holds_no_number(tmp_path, kind):
    """`max: 60` on a deck that gives 2.5 V held `takes 60 V`."""
    body = "The input is protected against 60 V surges." if kind == "protection" else "The input takes 60 V."
    entry = {"quote": body, "kind": kind, "evidence": {"deck": "div", "measure": "vout", "min": 0, "max": 60}}
    got = judged(make(tmp_path, body, [entry])).failures
    assert len(got) == 1 and "does not hold 60 V" in got[0]


def test_a_deck_s_own_bound_holds_a_limit_and_no_length(tmp_path):
    body = "The output is never over 2.55 V."
    evidence = {"deck": "div", "measure": "vout", "max": 2.55}
    entry = {"quote": body, "kind": "behaviour", "evidence": evidence}
    assert judged(make(tmp_path, body, [entry])).failures == []
    shutil.rmtree(tmp_path / "p")
    body = "The trace is 2.5 mm."
    got = judged(make(tmp_path, body, [{**entry, "quote": body, "kind": "number"}])).failures
    assert len(got) == 1 and "does not hold 2.5 mm" in got[0]


def test_a_number_the_evidence_does_not_hold_fails(tmp_path):
    """The deck proves 2.5 V; the sentence says 3.3 V and names the same deck."""
    entry = {**VOUT, "quote": "The output is 3.3 V."}
    got = judged(make(tmp_path, "The output is 3.3 V.", [entry]))
    assert len(got.failures) == 1 and "3.3 V" in got.failures[0]


def test_a_hole_that_fails_is_bonded_or_left_out_is_no_isolation(tmp_path):
    cli = load_cli()
    body = "The mounting holes are isolated from GND."
    entry = {"quote": body, "kind": "isolation", "evidence": {"hole": "H1"}}
    proj = make(tmp_path, body, [entry], {"H1": "none", "H2": "none"})
    left_out = judged(proj, passes(cli, [hole("H1"), hole("H2")]), cli=cli).failures
    assert len(left_out) == 1 and "H2" in left_out[0]
    near = judged(proj, passes(cli, [hole("H1", failures=["too near"])]), cli=cli).failures
    assert any("too near" in line for line in near)
    shutil.rmtree(proj)
    proj = make(tmp_path, body, [entry], {"H1": "GND"})
    tied = judged(proj, passes(cli, [hole("H1")]), cli=cli).failures
    assert len(tied) == 1 and "bonded to GND" in tied[0]


def test_a_kind_does_not_get_a_bonded_hole_past_the_check(tmp_path):
    """`behaviour` and `status` take a hole too, for a hole that is tied on purpose: the sentence then
    names the net, and a sentence of copper kept off is judged as one whatever its kind says."""
    cli = load_cli()

    def judged_as(body, kind, bond):
        shutil.rmtree(tmp_path / "p", ignore_errors=True)
        entry = {"quote": body, "kind": kind, "evidence": {"hole": "H1"}}
        proj = make(tmp_path, body, [entry], {"H1": bond})
        return judged(proj, passes(cli, [hole("H1")]), cli=cli).failures

    assert judged_as("The screw joins GND to the chassis.", "status", "GND") == []
    assert "does not name that net" in judged_as("The screw joins GND to the chassis.", "status", "none")[0]
    assert "does not name that net" in judged_as("The pour skirts the screw.", "status", "GND")[0]
    assert "not isolated" in judged_as("The screw does not touch the pour.", "behaviour", "GND")[0]
    assert judged_as("The screw does not touch the pour.", "behaviour", "none") == []


@pytest.mark.parametrize(
    ("body", "asked", "left"),
    [
        ("Nothing ties GND to the screws.", ["H1"], "H2"),
        ("The standoffs are isolated from GND.", ["H1"], "H2"),
        ("No screw touches the plane.", ["H1"], "H2"),
        ("The mounting holes H1 and H2 are isolated from GND.", ["H1"], "H2"),
        ("H1 to H3 are isolated from GND.", ["H1", "H2"], "H3"),
        ("The holes are bare. Nothing ties GND to them.", ["H1"], "H2"),
        (
            "The 4 mounting holes are isolated from GND.",
            ["H1", "H2"],
            "'4 mounting holes' and the drc gate measured 2",
        ),
    ],
)
def test_a_sentence_of_holes_takes_each_hole_it_speaks_of(tmp_path, body, asked, left):
    """H2 was tied to GND on the board, and the entry named H1 alone: `the screws`, a hole named in the
    sentence, and a count that is not the board's each went past the check."""
    cli = load_cli()
    entries = [
        {"quote": s + ".", "kind": "isolation", "evidence": {"hole": asked}}
        for s in body.removesuffix(".").split(". ")
    ]
    proj = make(tmp_path, body, entries, {"H1": "none", "H2": "none"})
    got = judged(proj, passes(cli, [hole("H1"), hole("H2")]), cli=cli).failures
    assert got and all(left in ln for ln in got), got


def test_a_hole_of_another_name_is_a_hole_too(tmp_path):
    """SCR1, a screw's hole nobody spoke for: the drc gate lists it, so `the mounting holes` include it."""
    cli = load_cli()
    body = "The mounting holes are bare, and nothing ties GND to them."
    entry = {"quote": body, "kind": "isolation", "evidence": {"hole": ["H1"]}}
    proj = make(tmp_path, body, [entry], {"H1": "none"})
    assert judged(proj, passes(cli, [hole("H1"), hole("J1", mounting=False)]), cli=cli).held
    got = judged(proj, passes(cli, [hole("H1"), hole("SCR1")]), cli=cli).failures
    assert len(got) == 1 and "speaks of SCR1, which its evidence leaves out" in got[0]


def test_a_hole_s_evidence_holds_the_width_of_its_washer(tmp_path):
    cli = load_cli()
    body = "Use a washer no wider than 7 mm under each screw."
    entry = {"quote": body, "kind": "status", "evidence": {"hole": ["H1"]}}
    proj = make(tmp_path, body, [entry], {"H1": "none"})
    wide = {**hole("H1"), "bearing": {"F.Cu": 7.0}}
    assert judged(proj, passes(cli, [wide]), cli=cli).failures == []
    assert "does not hold 7 mm" in judged(proj, passes(cli, [hole("H1")]), cli=cli).failures[0]


@pytest.mark.parametrize(
    ("kind", "evidence"),
    [
        ("behaviour", {"deck": "div", "measure": "vout", "min": 2.45, "max": 2.55}),
        ("status", {"gate": "erc"}),
        ("isolation", {"gate": "drc", "check": "board_rules", "line": "spacing"}),
        ("isolation", {"facts": "library/facts/x.json", "mpn": "TPS22917DBVR", "at": "iso"}),
        ("isolation", {"barrier": "line to logic"}),
    ],
)
def test_a_sentence_of_a_screw_is_held_by_what_measured_the_screw_alone(tmp_path, kind, evidence):
    """The author picks the kind, and `behaviour` took any deck: 2.5 V held `nothing ties GND to the
    screws`."""
    cli = load_cli()
    for body in ("Nothing ties GND to the screw.", "The panel's 0 V stays off the cabinet."):
        shutil.rmtree(tmp_path / "p", ignore_errors=True)
        proj = make(tmp_path, body, [{"quote": body, "kind": kind, "evidence": evidence}])
        got = judged(proj, barred(cli), cli=cli)
        assert not got.held and not got.claims[0]["held"], body
        assert "the screw" in got.failures[0] or "a screw" in got.failures[0]


def test_a_hole_proves_nothing_of_a_port(tmp_path):
    cli = load_cli()
    body = "The USB port is isolated from the supply."
    entry = {"quote": body, "kind": "isolation", "evidence": {"hole": "H1"}}
    proj = make(tmp_path, body, [entry], {"H1": "none"})
    got = judged(proj, passes(cli, [hole("H1")]), cli=cli).failures
    assert len(got) == 1 and "speaks of no hole" in got[0]


def test_a_kind_takes_its_own_evidence_alone(tmp_path):
    """A clean ERC is no evidence of isolation, and an isolation sentence is no `number`."""
    body = "The ports are isolated from each other."
    entry = {"quote": body, "kind": "isolation", "evidence": {"gate": "erc"}}
    got = judged(make(tmp_path, body, [entry]))
    assert len(got.failures) == 1 and "erc" in got.failures[0]
    shutil.rmtree(tmp_path / "p")
    got = judged(make(tmp_path, body, [{**entry, "kind": "number", "evidence": {"gate": "erc"}}]))
    assert any("isolation" in line for line in got.failures)


def test_a_barrier_check_of_the_drc_gate_is_evidence_by_its_line(tmp_path):
    """Any part of the DRC gate that keeps a record of its own is evidence under its name, so a check
    added later needs no change here. The line must name what the sentence is about."""
    cli = load_cli()
    body = "The ports are isolated from each other."
    entry = {"quote": body, "kind": "isolation"}
    results = passes(cli)
    results[1].details["barriers"] = {
        "red": False,
        "failures": [],
        "warnings": [],
        "lines": ["PORT_A to B: held"],
    }
    proj = make(tmp_path, body, [])

    def with_(evidence):
        (proj / "claims.json").write_text(json.dumps({"claims": [{**entry, "evidence": evidence}]}))
        return judged(proj, results, cli=cli).failures

    assert with_({"gate": "drc", "check": "barriers", "line": "PORT_A"}) == []
    assert "line" in with_({"gate": "drc", "check": "barriers"})[0]
    assert "name the `line`" in with_({"gate": "drc", "check": "barriers", "line": " "})[0]
    assert "names nothing of the line" in with_({"gate": "drc", "check": "barriers", "line": "held"})[0]
    assert "PORT_C" in with_({"gate": "drc", "check": "barriers", "line": "PORT_C"})[0]
    assert "legend" in with_({"gate": "drc", "check": "legend", "line": "R1"})[0]
    results[1].details["barriers"]["failures"] = ["PORT_A to B: 0.1 mm"]
    assert "0.1 mm" in with_({"gate": "drc", "check": "barriers", "line": "PORT_A"})[0]


@pytest.mark.parametrize(
    "word",
    ["isolated", "Isolation", "galvanically", "galvanic", "earth fault", "floating", "creepage", "clearance",
     "SELV", "mains", "double insulated", "double-insulated", "reinforced"],
)  # fmt: skip
def test_each_word_of_a_safety_standard_asks_for_an_entry(word):
    said = f"The panel's 0 V is {word} here."
    page = claims.scan(f"It is small. {said} It is red.")
    found = [h for h in page.hits if "isolation" in h.kinds]
    assert found and {page.where(page.sentence(h.start)) for h in found} == {f"README.md:1: {said}"}


def test_what_is_no_sentence_of_the_author_s_is_not_read():
    text = "What remains is unisolatedly dull.\n\n<!-- mains -->\n[the note](https://example.com/isolation.html)\n"
    assert claims.scan(text).hits == []


def test_a_sentence_over_2_lines_and_a_cell_of_a_table_are_quoted_whole():
    page = claims.scan(
        "- The 4 holes are\n  isolated from GND.\n- Next.\n\n| Why | What |\n|---|---|\n| Mains | none |\n"
    )
    said = [page.text[slice(*page.sentence(h.start))] for h in page.hits]
    assert list(dict.fromkeys(said)) == ["The 4 holes are isolated from GND.", "Mains"]


def barred(cli, failures=(), warnings=()):
    """The 4 gates' results of a board with 1 barrier, as tools/isolation.py writes it."""
    results = passes(cli)
    head = "isolation line to logic: " + ("FAIL" if failures else "held")
    results[1].details["isolation"] = {
        "red": bool(failures),
        "summary": "isolation: 1 barrier",
        "lines": [f"{head}: LINE against GND: F.Cu 6.000 (least 3)"],
        "failures": list(failures),
        "warnings": list(warnings),
        "barriers": [
            {
                "name": "line to logic",
                "asked": [3.0, 4.0],
                "layers": {"F.Cu": {"least": 6.0, "limit": 3.0}, "In1.Cu": {"least": None, "limit": 3.0}},
                "failures": list(failures),
                "volts": [150.0, 300.0],
                "nets": {"a": ["LINE", "PGND"], "b": ["GND"]},
                "chassis": False,
                "bridges": ["U1"],
            }
        ],
        "nets": ["GND", "LINE", "PGND", "USB_DP"],
    }
    return results


def test_a_barrier_the_gate_measured_is_evidence_and_holds_its_own_numbers(tmp_path):
    cli = load_cli()
    body = "The mains side is isolated from the logic by 6 mm of bare laminate."
    entry = {"quote": body, "kind": "isolation", "evidence": {"barrier": "line to logic"}}
    proj = make(tmp_path, body, [entry])
    got = judged(proj, barred(cli), cli=cli)
    assert got.held, got.failures
    assert "isolation line to logic: held" in got.claims[0]["said"]
    assert "no barrier 'line to logic'" in judged(proj, passes(cli), cli=cli).failures[0]
    short = "isolation line to logic: In1.Cu: LINE is 1.000 mm from GND"
    assert short in judged(proj, barred(cli, failures=[short]), cli=cli).failures[0]
    open_ = "isolation not judged: the pour of GND on In1.Cu is not filled"
    assert open_ in judged(proj, barred(cli, warnings=[open_]), cli=cli).failures[0]
    wrong = body.replace("6 mm", "8 mm")
    (proj / "README.md").write_text(f"# P\n\n{STATUS}\n## What\n\n{wrong}\n", encoding="utf-8")
    (proj / "claims.json").write_text(json.dumps({"claims": [{**entry, "quote": wrong}]}), encoding="utf-8")
    assert "does not hold 8 mm" in judged(proj, barred(cli), cli=cli).failures[0]


@pytest.mark.parametrize(
    ("body", "why"),
    [
        ("The line side takes up to 300 V and is isolated from the 5 V logic.", ""),
        ("U1 is isolated by 3 mm.", ""),
        ("The mains side is isolated from USB_DP.", "names USB_DP, which is in neither of its groups"),
        (
            "The keypad is isolated from the lamp.",
            "names none of its nets, its parts or the words of its name",
        ),
        ("The line is isolated from the cabinet.", "it has no chassis"),
        ("The line side takes 400 V and is isolated.", "does not hold 400 V"),
        ("The line is isolated by 300 mm.", "does not hold 300 mm"),  # 300 V is no 300 mm
    ],
)
def test_a_barrier_holds_a_sentence_of_its_own_nets_and_its_own_volts(tmp_path, body, why):
    cli = load_cli()
    proj = make(
        tmp_path, body, [{"quote": body, "kind": "isolation", "evidence": {"barrier": "line to logic"}}]
    )
    got = judged(proj, barred(cli), cli=cli).failures
    assert (got == []) if not why else (len(got) == 1 and why in got[0]), got


def test_a_hole_nobody_spoke_for_is_no_evidence(tmp_path):
    body = "The holes are isolated."
    proj = make(tmp_path, body, [{"quote": body, "kind": "isolation", "evidence": {"hole": "H1"}}])
    cli = load_cli()
    unsaid = {**hole("H1"), "not_judged": ["hole H1: H1 is a mounting hole and the project does not say"]}
    assert "is not held: hole H1: H1 is a mounting hole" in judged(proj, passes(cli, [unsaid])).failures[0]


def version(tmp_path: Path, body: str, entries: list | None) -> dict[str, Path]:
    """A version of 2 boards, each in a folder of its own with no README, and the README over them."""
    over = tmp_path / "v0.1"
    for name in ("driver", "logic"):
        (over / name / "sim").mkdir(parents=True)
        (over / name / f"{name}.kicad_pro").write_text("{}", encoding="utf-8")
    (over / "README.md").write_text(f"# V\n\n{STATUS}\n## What\n\n{body}\n", encoding="utf-8")
    if entries is not None:
        (over / "claims.json").write_text(json.dumps({"claims": entries}), encoding="utf-8")
    return {name: over / name for name in ("driver", "logic")}


def test_a_version_s_readme_speaks_for_each_of_its_boards(tmp_path):
    body = "The mains stay in the driver."
    boards = version(tmp_path, body, None)
    for folder in boards.values():
        got = judged(folder)
        assert got.asked and any(f'"mains" has no entry in claims.json: {body}' in ln for ln in got.failures)
        assert "../README.md" in got.undeclared
    entry = {"quote": body, "kind": "isolation", "evidence": {"barrier": "line to logic"}}
    over = tmp_path / "v0.1"
    cli = load_cli()

    def with_(**more) -> dict:
        (over / "claims.json").write_text(json.dumps({"claims": [{**entry, **more}]}), encoding="utf-8")
        return {name: judged(folder, barred(cli), cli=cli) for name, folder in boards.items()}

    assert "name the `board`" in with_()["driver"].failures[0]
    assert "'gone' is no board" in with_(board="gone")["driver"].failures[0]
    got = with_(board="driver")
    assert got["driver"].held and got["driver"].claims[0]["held"]
    assert got["logic"].held and got["logic"].claims[0]["said"] == "held by the run of driver"
    assert not judged(boards["driver"], passes(cli), cli=cli).held  # the driver's own run lacks the barrier
    # A board with a README of its own is held to that one, and a version that is a board holds its own.
    (boards["logic"] / "README.md").write_text(f"# L\n\n{STATUS}\n", encoding="utf-8")
    assert judged(boards["logic"], cli=cli).claims == []
    (over / "whole.kicad_pro").write_text("{}", encoding="utf-8")
    assert not judged(boards["driver"], cli=cli).asked


def test_init_writes_beside_the_version_s_readme_and_names_the_board(tmp_path):
    boards = version(tmp_path, "The holes are isolated.", None)
    ran = claims_cli(boards["driver"], "--init")
    assert ran.returncode == 0, ran.stdout + ran.stderr
    data = json.loads((tmp_path / "v0.1" / "claims.json").read_text(encoding="utf-8"))
    assert [(c["quote"], c["board"]) for c in data["claims"]] == [("The holes are isolated.", "driver")]
    assert not (boards["driver"] / "claims.json").exists()


def test_a_readme_with_no_claims_file_is_1_line_and_the_first_open_sentences(tmp_path):
    body = "\n\n".join(f"Hole {k} is isolated." for k in range(8))
    got = judged(make(tmp_path, body, None))
    assert got.lines[0].startswith("no claims.json beside README.md: 8 open in it")
    assert len(got.lines) == 7 and got.lines[-1] == "and 3 more"


# ------------------------------------------------------- built, tested, certified


@pytest.mark.parametrize(
    "sentence",
    [
        "The board is tested.",
        "Every rail was measured.",
        "The board has been built.",
        "We built 3 of them.",
        "It ran for a week on the bench.",
        "The first units work.",
        "It was measured on the bench against the simulation.",
        "It is certified.",
        "The simulated board is UL listed.",
        "The board boots and joins Wi-Fi.",
        "It has been running for a month.",
        "Real boards match the simulation.",
        "We checked it with a meter.",
        "It passed EMC testing.",
        "Approved by UL.",
    ],
)
def test_a_sentence_that_says_a_board_was_built_needs_the_build_record(tmp_path, sentence):
    entry = {"quote": sentence, "kind": "status", "evidence": {"gate": "erc"}}
    got = judged(make(tmp_path, sentence, [entry] if len(sentence.split()) > 2 else None))
    assert any("build-record.json" in line for line in got.failures), got.failures


def test_a_check_named_in_the_sentence_is_no_bench(tmp_path):
    body = "The divider is verified in ngspice."
    entry = {"quote": body, "kind": "status", "evidence": {**VOUT["evidence"]}}
    assert judged(make(tmp_path, body, [entry])).failures == []


def test_firmware_tested_on_the_host_is_no_bench_and_still_asks_for_its_check(tmp_path):
    """Herald's README, line 184: `tested` was read as a board on a bench. The host's tests are the check."""
    body = "The zone classifier and the DTMF decoder are written and tested on the host."
    entry = {"quote": body, "kind": "status", "evidence": {**VOUT["evidence"]}}
    assert judged(make(tmp_path / "held", body, [entry])).failures == []
    open_ = judged(make(tmp_path / "open", body, [])).failures
    assert open_ and not any("build-record.json" in line for line in open_), open_
    bench = judged(make(tmp_path / "bench", "The decoder was tested on the board.", [])).failures
    assert any("build-record.json" in line for line in bench), bench


RECORD = {
    "built": "2026-12-01",
    "units": 2,
    "by": "the owner",
    "measurements": [{"what": "vout", "value": "2.51 V", "instrument": "a multimeter", "date": "2026-12-02"}],
}


def test_the_build_record_lets_the_readme_say_so_and_then_it_must(tmp_path):
    body = "Every rail was measured."
    entry = {"quote": body, "kind": "status", "evidence": {"record": "vout"}}
    record = json.dumps(RECORD)
    proj = make(tmp_path, body, [entry], **{"build-record.json": record})
    got = judged(proj).failures
    assert len(got) == 1 and "says the board has not been built" in got[0]
    readme = proj / "README.md"
    text = readme.read_text(encoding="utf-8")
    now = "Boards of this design have been built. The gates and the build record stand behind this page."
    readme.write_text(text.replace(STATUS.strip(), now), encoding="utf-8")
    entries = [entry, {"quote": now.split(". ")[0] + ".", "kind": "status", "evidence": {"record": "built"}}]
    (proj / "claims.json").write_text(json.dumps({"claims": entries}), encoding="utf-8")
    assert judged(proj).failures == []
    (proj / "build-record.json").write_text(json.dumps({"built": "soon"}), encoding="utf-8")
    assert any("build-record.json" in line for line in judged(proj).failures)


# ---------------------------------------------------------------- the status sentence


@pytest.mark.parametrize(
    ("first", "held"),
    [
        (STATUS, True),
        ("A design, never built; ngspice and the ERC stand behind it.", True),
        ("P is a divider.", False),
        ("This design has not been built.", False),
        ("The gates are GREEN.", False),
        ("", False),
    ],
)
def test_the_first_section_says_the_board_is_not_built_and_what_stands_behind(tmp_path, first, held):
    proj = make(tmp_path, "R1 and R2 halve the supply.", None)
    (proj / "README.md").write_text(f"# P\n\n{first}\n\n## Later\n\nText.\n", encoding="utf-8")
    got = judged(proj)
    assert got.held is held, got.failures
    if not held:
        assert len(got.failures) == 1 and "first section" in got.failures[0]


def test_a_status_sentence_further_down_does_not_count(tmp_path):
    proj = make(tmp_path, "Text.", None)
    (proj / "README.md").write_text(f"# P\n\nA divider.\n\n## Later\n\n{STATUS}", encoding="utf-8")
    assert not judged(proj).held


# ---------------------------------------------------------------- not verified


def test_a_claim_with_no_check_is_printed_and_the_sentence_must_say_so(tmp_path, capsys):
    body = "The input is protected against ESD."
    entry = {"quote": body, "kind": "protection", "evidence": NONE}
    proj = make(tmp_path, body, [entry])
    strict = judged(proj)
    assert len(strict.failures) == 1 and "does not say" in strict.failures[0]
    loose = judged(proj, strict=False)
    assert loose.failures == [] and len(loose.warnings) == 1 and not loose.held
    assert loose.not_verified == [f"README.md:7: {body}"]
    said = "The input is protected against ESD, which is not verified."
    shutil.rmtree(proj)
    proj = make(tmp_path, said, [{**entry, "quote": said}])
    got = judged(proj)
    assert got.held and got.failures == [] and got.not_verified == [f"README.md:7: {said}"]


@pytest.mark.parametrize(
    ("body", "said"),
    [
        ("The holes are isolated from GND at 3 mm, though the paint colour is not checked.", False),
        ("The holes are isolated from GND, and the lamp has not been tested.", False),
        ("The holes are isolated from GND (not verified).", True),
        ("The holes are isolated from GND, but this has not been measured.", True),
        ("What a surge does to it is not verified.", True),
    ],
)
def test_the_words_not_verified_speak_of_the_claim_itself(tmp_path, body, said):
    got = judged(make(tmp_path, body, [{"quote": body, "kind": "isolation", "evidence": NONE}]))
    assert got.held is said, got.failures


# ---------------------------------------------------------------- documents


@pytest.mark.parametrize(
    "name", ["Readme.md", "readme.txt", "README", "README.rst", ".github/README.md", "docs/README.md"]
)
def test_a_readme_is_read_by_any_spelling(tmp_path, name):
    proj = make(tmp_path, "x", None)
    (proj / "README.md").unlink()
    (proj / name).parent.mkdir(exist_ok=True)
    (proj / name).write_text(f"# P\n\n{STATUS}\nThe holes are isolated.\n", encoding="utf-8")
    got = judged(proj)
    assert got.asked and len(got.failures) == 1 and got.failures[0].startswith(f'{name}:5: "isolated" has no')
    entry = {"quote": "The holes are isolated.", "kind": "isolation", "evidence": {"hole": "H1"}}
    (proj / "claims.json").write_text(json.dumps({"claims": [entry]}), encoding="utf-8")
    cli = load_cli()
    (proj / "mounting.json").write_text('{"holes": {"H1": {"bond": "none"}}}', encoding="utf-8")
    assert judged(proj, passes(cli, [hole("H1")]), cli=cli).held  # `in` left out is the README


def test_each_document_a_readme_links_is_read_and_the_others_are_named(tmp_path):
    """A safety note beside the README, a reference link, an HTML link and a .txt were not read, and no line
    said so."""
    body = 'See [it](SAFETY.md), [the note][n], <a href="docs/c.md">c</a>.\n\n[n]: docs/a.txt'
    proj = make(tmp_path, body, None)
    (proj / "docs").mkdir()
    for name in ("SAFETY.md", "docs/a.txt", "docs/c.md", "docs/left.md", "notes.md"):
        (proj / name).write_text("The holes are isolated.\n", encoding="utf-8")
    (proj / "build").mkdir()
    (proj / "build" / "x.md").write_text("The holes are isolated.\n", encoding="utf-8")
    got = judged(proj)
    assert sorted(ln.split(":")[0] for ln in got.failures) == ["SAFETY.md", "docs/a.txt", "docs/c.md"]
    assert got.unread == ["docs/left.md", "notes.md"]
    assert any("not read: docs/left.md, notes.md" in ln for ln in claims.pairs(got))
    assert "Not read: docs/left.md, notes.md." in claims.report(got)


def test_what_is_printed_on_the_board_is_read_too(tmp_path):
    """`HOLES ISOLATED FROM GND` in copper or silk is a promise a buyer reads before any README."""
    proj = make(tmp_path, "Text.", None)
    texts = ("HOLES ISOLATED FROM GND", "INPUT 60V MAX", "5V", "REV A", "p")
    nodes = "".join(f'(gr_text "{t}" (at 0 0) (layer "F.SilkS"))' for t in texts)
    pcb = proj / "p.kicad_pcb"
    pcb.write_text(f'(kicad_pcb (title_block (title "Surge safe")) {nodes})', encoding="utf-8")
    got = judged(proj)
    assert [ln.rpartition(": ")[2] for ln in got.failures] == [
        "HOLES ISOLATED FROM GND",
        "INPUT 60V MAX",
        "Surge safe",
    ]
    assert all(ln.startswith("the board: ") for ln in got.failures)
    assert {row["in"] for row in got.init} == {"the board"}
    assert "p.kicad_pcb" in got.inputs  # `next` asks for a run again once the board changes


def test_no_readme_is_said_and_1_above_the_project_is_named(tmp_path, capsys):
    proj = make(tmp_path, "Text.", None)
    (proj / "README.md").unlink()
    cli = load_cli()
    project = cli.find_project(str(proj))
    assert claims.not_asked(project).startswith(f"CLAIMS not asked: no README in {proj}")
    fake_gates(cli, passes(cli))
    code, lines = run_gates(cli, proj, capsys, strict=True)
    assert code == 0 and any(ln.startswith(f"CLAIMS not asked: no README in {proj}") for ln in lines)
    (tmp_path / "Readme.md").write_text("The holes are isolated.\n", encoding="utf-8")
    assert claims.not_asked(project).endswith(f"{tmp_path / 'Readme.md'} stands over it and is not read")


def test_a_document_the_readme_links_is_read_too(tmp_path):
    proj = make(tmp_path, "See [the notes](docs/notes.md).", None, docs__notes_md="")
    (proj / "docs" / "notes_md").unlink()
    (proj / "docs" / "notes.md").write_text("# Notes\n\nThe holes are isolated.\n", encoding="utf-8")
    (proj / "docs" / "other.md").write_text("The holes are isolated.\n", encoding="utf-8")
    got = judged(proj).failures
    assert len(got) == 1 and got[0].startswith("docs/notes.md:3: ")
    (proj / "claims.json").write_text(json.dumps({"documents": ["docs/other.md"], "claims": []}))
    assert len(judged(proj).failures) == 2
    (proj / "claims.json").write_text(json.dumps({"documents": ["docs/gone.md"], "claims": []}))
    assert any("docs/gone.md" in line for line in judged(proj).failures)


def test_a_claims_file_that_is_not_read_is_1_line(tmp_path):
    proj = make(tmp_path, "Text.", None)
    for text, why in (
        ("{", "claims.json"),
        ("[]", "object"),
        ('{"claim": []}', "claim"),
        ('{"claims": [{"quote": "a b c"}]}', "kind"),
        ('{"claims": [{"quote": "a b c", "kind": "hope", "evidence": "none: not verified"}]}', "hope"),
    ):
        (proj / "claims.json").write_text(text, encoding="utf-8")
        got = judged(proj).failures
        assert len(got) == 1 and why in got[0], got


def test_no_readme_is_not_asked_and_claims_without_one_fail(tmp_path):
    proj = make(tmp_path, "Text.", None)
    (proj / "README.md").unlink()
    got = judged(proj)
    assert not got.asked and got.failures == []
    (proj / "claims.json").write_text('{"claims": []}', encoding="utf-8")
    assert judged(proj).asked and not judged(proj).held


# ---------------------------------------------------------------- the other sources


FACTS = {
    "parts": [
        {
            "kind": "ic",
            "mpn": "TPS22917DBVR",
            "source": {"document": "the made-up datasheet of a switch, TPS22917.pdf"},
            "thermal": {"junction_max": 125, "page": 5},
            "pins": [{"numbers": ["1"], "name": "VIN", "abs": [-0.3, 6], "page": [4, 5]}],
        }
    ]
}


def test_a_facts_entry_is_evidence_with_its_page_for_a_part_of_the_board(tmp_path):
    body = "The switch is rated 6 V."
    evidence = {"facts": "library/facts/ti.json", "mpn": "TPS22917DBVR", "at": "pins.VIN.abs"}
    entry = {"quote": body, "kind": "rating", "evidence": evidence}
    proj = make(tmp_path, body, [entry])
    facts = proj / "library" / "facts"
    facts.mkdir(parents=True)
    (facts / "ti.json").write_text(json.dumps(FACTS), encoding="utf-8")
    assert "parts.csv" in judged(proj).failures[0]  # a part the board does not carry proves nothing of it
    (proj / "parts.csv").write_text(PARTS, encoding="utf-8")
    # Nor does a document nobody holds: the project fetched it, or Via's index has it.
    assert "is not held: name a document" in judged(proj).failures[0]
    (proj / "library" / "sources.csv").write_text(SOURCES, encoding="utf-8")
    got = judged(proj)
    assert got.failures == []
    assert "made-up datasheet" in got.claims[0]["said"] and "page 4, 5" in got.claims[0]["said"]
    del FACTS["parts"][0]["pins"][0]["page"]
    try:
        (facts / "ti.json").write_text(json.dumps(FACTS), encoding="utf-8")
        assert "page" in judged(proj).failures[0]
    finally:
        FACTS["parts"][0]["pins"][0]["page"] = [4, 5]


def test_facts_and_stated_values_come_from_files_a_check_reads(tmp_path):
    """A JSON file written that day, with `trust me` for its document, held an isolation and 60 V."""
    body = "The input takes 60 V."
    entry = {"quote": body, "kind": "number"}
    files = {
        "x.json": json.dumps({"v": {"value": 60, "source": "me"}}),
        "f.json": json.dumps(
            {"parts": [{"mpn": "TPS22917DBVR", "source": {"document": "trust me"}, "v": 60}]}
        ),
        "parts.csv": PARTS,
    }
    for evidence, why in (
        ({"stated": "x.json", "at": "v.value"}, "no check of Via reads x.json"),
        ({"facts": "f.json", "mpn": "TPS22917DBVR", "at": "v"}, "is no file of library/facts"),
    ):
        shutil.rmtree(tmp_path / "p", ignore_errors=True)
        got = judged(make(tmp_path, body, [{**entry, "evidence": evidence}], **files)).failures
        assert len(got) == 1 and why in got[0]


def test_a_stated_value_needs_its_source(tmp_path):
    body = "It works from -40 to 85 °C."
    entry = {
        "quote": body,
        "kind": "number",
        "evidence": {"stated": "sim/corners.json", "at": "temperature.values"},
    }
    corners = {"temperature": {"values": [-40, 85], "source": "the requirement"}}
    proj = make(tmp_path, body, [entry], sim__corners=json.dumps(corners))
    (proj / "sim" / "corners").rename(proj / "sim" / "corners.json")
    assert judged(proj).failures == []
    del corners["temperature"]["source"]
    (proj / "sim" / "corners.json").write_text(json.dumps(corners), encoding="utf-8")
    assert "source" in judged(proj).failures[0]


def test_a_part_and_the_board_hold_their_own_numbers(tmp_path):
    body = "R1 is 10 kΩ. The board is 25 x 20 mm with 2 layers."
    entries = [
        {"quote": "R1 is 10 kΩ.", "kind": "number", "evidence": {"part": "R1"}},
        {
            "quote": "The board is 25 x 20 mm with 2 layers.",
            "kind": "number",
            "evidence": {"board": ["width", "height", "layers"]},
        },
    ]
    proj = make(tmp_path, body, entries)
    for suffix in ("sch", "pcb", "pro"):
        shutil.copy(BOARDS / "pass-first-design" / f"divider.kicad_{suffix}", proj)
    assert judged(proj).failures == []
    text = (proj / "README.md").read_text(encoding="utf-8")
    (proj / "README.md").write_text(text.replace("10 kΩ", "22 kΩ"), encoding="utf-8")
    entries[0]["quote"] = "R1 is 22 kΩ."
    (proj / "claims.json").write_text(json.dumps({"claims": entries}), encoding="utf-8")
    got = judged(proj).failures
    assert len(got) == 1 and "22" in got[0]


def test_the_firmware_s_own_tests_are_run_in_a_copy(tmp_path):
    if not shutil.which("make"):
        pytest.skip("make is not installed")
    body = "The relay always opens on a reset."
    entry = {"quote": body, "kind": "behaviour", "evidence": {"firmware": "firmware", "says": "relay opens"}}
    proj = make(tmp_path, body, [entry], firmware__Makefile="test:\n\t@touch ran\n\t@echo relay opens: ok\n")
    assert judged(proj).failures == []
    assert not (proj / "firmware" / "ran").exists()  # nothing is written into the project
    (proj / "firmware" / "Makefile").write_text(
        "test:\n\t@echo relay opens: no\n\t@exit 1\n", encoding="utf-8"
    )
    assert "exit" in judged(proj).failures[0]


# ---------------------------------------------------------------- the commands


def fake_gates(cli, results):
    for r in results:
        setattr(cli, f"gate_{r.gate}", lambda *_a, _r=r, **_k: _r)


def run_gates(cli, proj, capsys, strict, report=None):
    args = argparse.Namespace(
        project=str(proj), out=None, strict=strict, step=False, fab=None, report=report, json=False
    )
    cli.tool_version = lambda *_a, **_k: "10.0.8"
    code = cli.cmd_gates(args)
    return code, capsys.readouterr().out.splitlines()


def test_gates_strict_is_red_on_an_open_claim_and_the_report_lists_the_unverified(tmp_path, capsys):
    cli = load_cli()
    fake_gates(cli, passes(cli))
    proj = make(tmp_path, "The holes are isolated.", None)
    code, lines = run_gates(cli, proj, capsys, strict=True)
    assert code == 1 and lines[-1].startswith("RED (claims not held): p  report ")
    assert any(line.startswith("CLAIMS not held: 1 ") for line in lines)
    assert any("README.md:7:" in line for line in lines)
    code, lines = run_gates(cli, proj, capsys, strict=False)
    assert code == 0 and lines[-1].startswith("GREEN with 1 warning: p")

    said = "The holes are isolated, which is not verified."
    shutil.rmtree(proj)
    proj = make(tmp_path, said, [{"quote": said, "kind": "isolation", "evidence": NONE}])
    report = proj / "docs" / "gates.md"
    code, lines = run_gates(cli, proj, capsys, strict=True, report=str(report))
    assert code == 0 and lines[-1].startswith("GREEN: p")
    assert f"not verified: README.md:7: {said}" in [line.strip() for line in lines]
    text = report.read_text(encoding="utf-8")
    assert "## Said and not verified: p" in text and f"- README.md:7: {said}" in text


def test_the_gates_and_their_report_show_each_sentence_beside_its_check(tmp_path, capsys):
    """The report said `a check stands behind each claim` over 9 false sentences, and named none of them."""
    cli = load_cli()
    fake_gates(cli, passes(cli))
    proj = make(tmp_path, "The output is 2.5 V.", [VOUT])
    report = proj / "docs" / "gates.md"
    code, lines = run_gates(cli, proj, capsys, strict=True, report=str(report))
    said = "div.vout: 2.5, 2.47 to 2.53 over 8 corners"
    assert code == 0 and f"claims: The output is 2.5 V. = {said}" in [line.strip() for line in lines]
    text = report.read_text(encoding="utf-8")
    assert '| The output is 2.5 V. | `{"deck": "div"' in text and f"| {said} |" in text
    assert "a check stands behind" not in text and "for a reader to judge" in text


def test_a_red_gate_leaves_the_claims_not_judged(tmp_path, capsys):
    cli = load_cli()
    results = passes(cli)
    results[0].status = "fail"
    fake_gates(cli, results)
    code, lines = run_gates(cli, make(tmp_path, "Text.", None), capsys, strict=True)
    assert code == 1 and lines[-1].startswith("RED: p")
    assert any(line.startswith("CLAIMS not judged") for line in lines)


def test_next_names_the_first_open_claim_and_then_nothing(tmp_path, capsys, monkeypatch):
    cli = load_cli()
    fake_gates(cli, passes(cli))
    monkeypatch.setattr(guide.shutil, "which", lambda name: name)
    proj = make(tmp_path, "The holes are isolated.", None)
    run_gates(cli, proj, capsys, strict=False)
    step = guide.next_step(cli, str(proj))
    assert not step.done and "claims.json" in step.next and "isolated" in step.why
    assert step.run == f"workcenter claims {proj} --strict"
    readme = proj / "README.md"
    dull = readme.read_text(encoding="utf-8").replace(
        "The holes are isolated.", "R1 and R2 halve the supply."
    )
    readme.write_text(dull, encoding="utf-8")
    step = guide.next_step(cli, str(proj))
    assert "README.md changed" in step.why and "claims" in step.run
    run_gates(cli, proj, capsys, strict=False)
    assert guide.next_step(cli, str(proj)).done


def claims_cli(*words):
    return subprocess.run(
        [sys.executable, str(CLI), "claims", *map(str, words)], capture_output=True, text=True, check=False
    )


def test_text_judges_the_words_alone_and_init_writes_the_entries_to_fill(tmp_path):
    proj = make(tmp_path, "The holes are isolated. The output is 2.5 V.", [VOUT])
    ran = claims_cli(proj, "--text")
    assert ran.returncode == 1 and "README.md:7:" in ran.stdout
    assert "evidence was not run" in ran.stdout.splitlines()[-1]
    assert not (proj / "build").exists()
    ran = claims_cli(proj, "--init")
    assert ran.returncode == 0, ran.stdout + ran.stderr
    data = json.loads((proj / "claims.json").read_text(encoding="utf-8"))
    assert data["claims"][0] == VOUT and len(data["claims"]) == 2
    assert (
        data["claims"][1]["quote"] == "The holes are isolated." and data["claims"][1]["kind"] == "isolation"
    )
    ran = claims_cli(proj, "--text")
    assert ran.returncode == 1 and "fill" in ran.stdout  # an entry nobody filled is no evidence


def test_the_readme_new_writes_is_held_as_it_stands(tmp_path):
    ran = subprocess.run(
        [sys.executable, str(CLI), "new", str(tmp_path / "psu")], capture_output=True, text=True, check=False
    )
    assert ran.returncode == 0, ran.stdout
    cli = load_cli()
    proj = tmp_path / "psu"
    (proj / "sim").mkdir()
    (proj / "sim" / "a.cir").write_text("* a\n", encoding="utf-8")
    got = judged(proj, cli=cli)
    assert got.asked and got.held and got.failures == []
    assert "psu" in (proj / "README.md").read_text(encoding="utf-8")


# ---------------------------------------------------------------- the fixtures, with the engines

FAILS = {
    "fail-claims-isolated": r'README\.md:\d+: .*"isolated" has no entry in claims\.json',
    "fail-claims-stale": r"claim 1: README\.md does not say",
    "fail-claims-evidence": r"claim 1: .*div(ider)?\.vout",
    "fail-claims-tested": r"build-record\.json",
}


def ran_strict(name, tmp_path):
    return subprocess.run(
        [sys.executable, str(CLI), "claims", str(BOARDS / name), "--strict", "--out", str(tmp_path / "o")],
        capture_output=True,
        text=True,
        check=False,
    )


@needs_engines
def test_the_pass_fixture_is_held_and_its_gates_are_green(tmp_path):
    ran = ran_strict("pass-claims", tmp_path)
    assert ran.returncode == 0, ran.stdout + ran.stderr
    assert ran.stdout.splitlines()[-1].startswith("CLAIMS HELD")
    ran = subprocess.run(
        [
            sys.executable,
            str(CLI),
            "gates",
            str(BOARDS / "pass-claims"),
            "--strict",
            "--out",
            str(tmp_path / "g"),
        ],
        capture_output=True,
        text=True,
        check=False,
    )
    assert ran.returncode == 0 and ran.stdout.splitlines()[-1].startswith("GREEN"), ran.stdout


@needs_engines
@pytest.mark.parametrize("name", sorted(FAILS))
def test_each_fail_fixture_fails_on_1_line_and_its_gates_alone_pass(name, tmp_path):
    ran = ran_strict(name, tmp_path)
    failures = [line for line in ran.stdout.splitlines() if line.strip().startswith("- ")]
    assert ran.returncode == 1 and len(failures) == 1, ran.stdout + ran.stderr
    assert re.search(FAILS[name], failures[0]), failures
    assert ran.stdout.splitlines()[-1].startswith("CLAIMS NOT HELD")
