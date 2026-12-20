"""The release candidate's recheck (M386 to M389): the SIM gate's crash on a connector's source pin that
alone feeds an IC whose facts have pins; connector facts that hold a part by a pattern; any file in the
library taken as a maker's document; facts that leave out a pin of the part's symbol.

The numbers are read from these documents:
- Sullins drawing 11635, revision E, page 1: the part number's code `_R_C___S__N-RC` and note 4, 3 A per
  contact (tests/boards/library/facts/sullins-prpc.json).
- TPD2E2U06 datasheet SLLSEG9C, page 3: the DCK pins IO1 1, IO2 2, GND 3.
Every other figure is made up for the tests and says so where it stands.
"""

from __future__ import annotations

import hashlib
import json
import sys
from pathlib import Path

import pytest
from test_ratings import READ, library
from test_thermal_paths import MCU_G, SLOT, fact, finding, rule, slot_board
from test_thermal_power import KEPT, Board, held, load_cli, pin

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools"))
import ratings  # noqa: E402

# The documents this file cites, by their ids in rules/references/index.json (`workcenter references rules`).
CITES = {
    "sullins-11635": "page 1, the part number's code and note 4",
    "ti-sllseg9c": "page 3",
}

# ---------------------------------------------------------------- a source pin that alone feeds an IC

SOURCE_PINS = [{"numbers": ["1"], "outside": "source"}, {"numbers": ["2", "3"], "outside": "nothing"}]
FED = ratings.Facts("SLOT-1", "connector", {**SLOT.data, "pins": SOURCE_PINS})
HOLD = [finding("hold", "J1.1", "connector.current"), finding("hold", "J1.2", "connector.current")]


def test_a_source_pin_that_alone_feeds_an_ic_with_pins_is_judged_and_raises_nothing():
    """The recheck's crash (M386): `_drawn` read `outside` from every pin of every part on the net, an
    IC's too. The IC's supply pin takes what its facts give (none here): the contact's current holds."""
    out = rule(slot_board(), {"J1": FED, "U2": MCU_G}, held(amps={"J1.1": 0.01}, findings=HOLD))
    assert out["covered"]["J1"].startswith("a connector held by its contacts"), out


def test_an_ic_s_supply_current_from_its_facts_counts_against_the_source_pin_s_stated_current():
    """MCU_G with 50 mA on VDD, made up for the tests: 10 mA stated through J1's pin 1 is under it."""
    hungry = ratings.Facts(MCU_G.where, "ic", {**MCU_G.data, "pins": [
        pin("1", "VDD", "supply", amps=0.05), pin("2", "IN", "input"), pin("3", "GND", "ground"),
    ]})  # fmt: skip
    out = rule(slot_board(), {"J1": FED, "U2": hungry}, held(amps={"J1.1": 0.01}, findings=HOLD))
    assert "U2 pin 1 50 mA" in out["asked"]["J1"], out
    out = rule(slot_board(), {"J1": FED, "U2": hungry}, held(amps={"J1.1": 0.05}, findings=HOLD))
    assert out["covered"]["J1"].startswith("a connector held by its contacts"), out


def regulator_board() -> Board:
    """J1 feeds VIN to a linear regulator U1, whose output feeds a load on J2: the recheck's board, cut."""
    b = Board()
    b.add("J1", "Connector_Generic:Conn_01x02", {"1": ("VIN", "", "passive"), "2": ("GND", "", "passive")})
    b.add("U1", "Regulator_Linear:X", {
        "1": ("VIN", "IN", "power_in"), "2": ("GND", "GND", "power_in"), "3": ("VOUT", "OUT", "power_out"),
    })  # fmt: skip
    b.add("J2", "Connector_Generic:Conn_01x02", {"1": ("VOUT", "", "passive"), "2": ("GND", "", "passive")})
    return b


LINEAR = fact("LDO-1", "ic", family="regulator.linear", pins=[
    pin("1", "IN", "supply", amps=0.001), pin("2", "GND", "ground"),
    pin("3", "OUT", "regulated", volts=[3.2, 3.4], amps=0.5),
])  # fmt: skip
LOAD_PINS = [{"numbers": ["1", "2"], "outside": "load"}]


def test_a_linear_regulator_behind_a_source_pin_passes_its_load_on_to_it():
    """1 mA of its own and 50 mA on J2, made up for the tests: J1's pin 1 carries both."""
    facts = {"J1": FED_2, "U1": LINEAR, "J2": fact("TB-1", "connector", contact=SLOT.data["contact"],
                                                   pins=LOAD_PINS)}  # fmt: skip
    hold = HOLD + [finding("hold", "J2.1", "connector.current"), finding("hold", "J2.2", "connector.current")]
    amps = {"J2.1": 0.05, "J2.2": 0.05}
    out = rule(regulator_board(), facts, held(amps={**amps, "J1.1": 0.03, "J1.2": 0.03}, findings=hold))
    assert "U1 pin 1 51 mA" in out["asked"]["J1"], out
    out = rule(regulator_board(), facts, held(amps={**amps, "J1.1": 0.051, "J1.2": 0.051}, findings=hold))
    assert out["covered"]["J1"].startswith("a connector held by its contacts"), out


FED_2 = ratings.Facts(
    "SLOT-1", "connector", {**SLOT.data, "pins": [{"numbers": ["1"], "outside": "source"},
                                                   {"numbers": ["2"], "outside": "nothing"}]}
)  # fmt: skip


# ---------------------------------------------------------------- connector facts by a pattern


def patterned(match: str, **more) -> ratings.Facts:
    data = {k: v for k, v in SLOT.data.items() if k != "mpn"}
    return ratings.Facts(match, "connector", {**data, "match": match, **more})


def test_connector_facts_hold_a_part_only_by_its_exact_number_or_the_document_s_ordering_code():
    """The recheck's finding 2 (M387): facts that `match` "*" or "TLV*" held a regulator drawn as a header.
    A pattern holds a connector only when the facts give the document's own ordering code with its page,
    and the pattern keeps every letter the code prints."""
    code = {"code": "_R_C___S__N-RC", "page": 1}  # Sullins drawing 11635, page 1
    cases = [
        ("*", None, "TLV75533PDBVR", False),
        ("TLV*", None, "TLV75533PDBVR", False),
        ("TLV*", {"code": "TLV7____", "page": 1}, "TLV75533PDBVR", False),  # not the code's length
        ("PRPC0??SAAN-RC", None, "PRPC003SAAN-RC", False),
        ("PRPC0??SAAN-RC", code, "PRPC003SAAN-RC", True),
        ("PRPC0??SAAN-XX", code, "PRPC003SAAN-XX", False),  # -XX where the code prints -RC
    ]
    for match, ordering, number, holds in cases:
        more = {"ordering": ordering} if ordering else {}
        out = rule(slot_board(), {"J1": patterned(match, **more), "U2": MCU_G}, held(findings=HOLD),
                   rows={"J1": number})  # fmt: skip
        if holds:
            assert "J1" in out["covered"], (match, out)
        else:
            assert out["asked"]["J1"].startswith(f"a connector whose facts ({match}) "), (match, out)
            assert "the document's ordering code" in out["asked"]["J1"], (match, out)


def test_an_ordering_code_is_read_with_its_page_and_only_beside_a_pattern(tmp_path):
    raw = {"kind": "connector", "match": "PRPC0??SAAN-RC", "contact": {"amps": 3.0, "page": 1}}
    raw["source"] = READ
    assert library(tmp_path, {**raw, "ordering": {"code": "_R_C___S__N-RC", "page": 1}})
    with pytest.raises(ratings.Refusal, match="ordering"):
        library(tmp_path, {**raw, "ordering": {"code": "_R_C___S__N-RC"}})
    with pytest.raises(ratings.Refusal, match="ordering"):
        exact = {k: v for k, v in raw.items() if k != "match"}
        library(tmp_path, {**exact, "mpn": "X-1", "ordering": {"code": "X-_", "page": 1}})


# ---------------------------------------------------------------- the library's documents


def test_a_maker_s_document_is_a_kept_datasheet_or_page_its_sources_row_holds(tmp_path):
    """The recheck's finding 3 (M388): the SHA256 of library/sources.csv itself, and of a junk file, held a
    connector. A document is a file a datasheet or page row of sources.csv names with its SHA256, of the
    body fetch accepts (a PDF, a kept page), or a document of Via's references index."""
    cli = load_cli()
    lib = tmp_path / "library"
    (lib / "facts").mkdir(parents=True)
    (lib / "facts" / "f.json").write_text("{}", encoding="utf-8")
    files = {
        "maker.pdf": b"%PDF-1.7 made up for the tests",
        "page.html": b"<html>made up for the tests</html>",
        "wrong.pdf": b"%PDF-1.7 another body than its row names",
        "junk.pdf": b"%PDF-1.7 no row names it",
        "fake.pdf": b"not a datasheet",
        "model.lib": b"* made up for the tests",
    }
    for name, body in files.items():
        (lib / name).write_bytes(body)
    sha = {name: hashlib.sha256(body).hexdigest() for name, body in files.items()}
    rows = [
        ("P-1", "datasheet", "maker.pdf", sha["maker.pdf"]),
        ("P-1", "page", "page.html", sha["page.html"]),
        ("P-2", "datasheet", "wrong.pdf", sha["junk.pdf"]),
        ("P-3", "datasheet", "fake.pdf", sha["fake.pdf"]),
        ("P-4", "spice", "model.lib", sha["model.lib"]),
    ]
    lines = ["MPN,Kind,URL,File,Revision,SHA256"]
    lines += [f"{m},{k},https://example.com/{f},{f},A,{s}" for m, k, f, s in rows]
    (lib / "sources.csv").write_text("\n".join(lines) + "\n", encoding="utf-8")
    got = cli.library_documents(cli.Project(tmp_path, "t", None, None, None))
    index = json.loads(cli.REFERENCES_INDEX.read_text(encoding="utf-8"))
    held = {d["sha256"] for d in index["documents"] if "sha256" in d}
    assert got == {sha["maker.pdf"], sha["page.html"]} | held
    assert hashlib.sha256((lib / "sources.csv").read_bytes()).hexdigest() not in got


# ---------------------------------------------------------------- facts that cover every pin


CLAMP_PART = {"1": "HV", "2": "VCC", "3": "GND"}  # TPD2E2U06 on DCK: IO1 1, IO2 2, GND 3 (SLLSEG9C, page 3)


def clamp_facts(tmp_path: Path, diodes: list, **more) -> ratings.Facts:
    raw = {"kind": "diode.clamp", "mpn": "CLAMP-2", "source": READ, "diodes": diodes, "volts_standoff": 5.5,
           **more}  # fmt: skip
    return library(tmp_path, raw)[0]


def three_pin_part(ref: str, symbol: str) -> ratings.Part:
    part = ratings.Part(ref, ref, "Package_TO_SOT_SMD:SOT-23", symbol, True)
    part.pins.update(CLAMP_PART)
    return part


def test_facts_that_leave_out_a_pin_of_the_symbol_are_refused_for_every_kind(tmp_path):
    """The recheck's finding 4 (M389): a clamp array whose facts left out 1 diode was held while that pin
    stood over its working voltage. Facts name every pin of the part's symbol, or list it nc with its
    page."""
    part = three_pin_part("U3", "Power_Protection:TPD2E2U06")
    whole = clamp_facts(tmp_path, [{"anode": "3", "cathode": "1"}, {"anode": "3", "cathode": "2"}])
    assert ratings.model_of(whole, part).passes
    cut = clamp_facts(tmp_path, [{"anode": "3", "cathode": "1"}])
    with pytest.raises(ratings.Refusal, match="U3 .* has pin 2, and the facts name no such pin"):
        ratings.model_of(cut, part)
    open_ = clamp_facts(tmp_path, [{"anode": "3", "cathode": "1"}], nc={"numbers": ["2"], "page": 3})
    assert ratings.model_of(open_, part).passes
    with pytest.raises(ratings.Refusal, match="nc"):
        clamp_facts(tmp_path, [{"anode": "3", "cathode": "1"}], nc={"numbers": ["2"]})
    fet = {"kind": "transistor.mosfet", "mpn": "FET-1", "source": READ, "volts_drain_source": 20,
           "volts_gate_source": 8, "amps_drain": 1,
           "transistors": [{"gate": "1", "drain": "3", "source": "2"}]}  # fmt: skip
    q = three_pin_part("Q1", "Device:Q_NMOS")
    assert ratings.model_of(library(tmp_path, fet)[0], q)
    q.pins["4"] = "GND"
    with pytest.raises(ratings.Refusal, match="Q1 .* has pin 4, and the facts name no such pin"):
        ratings.model_of(library(tmp_path, fet)[0], q)
    plug = {"kind": "connector", "mpn": "TB-1", "source": READ, "contact": {"amps": 1, "page": 1},
            "pins": [{"numbers": ["1"], "outside": "source"}]}  # fmt: skip
    j = three_pin_part("J1", "Connector_Generic:Conn_01x03")
    with pytest.raises(ratings.Refusal, match="J1 .* has pin 2, and the facts name no such pin"):
        ratings.model_of(library(tmp_path, plug)[0], j)
    plug["pins"].append({"numbers": ["2", "3"], "outside": "nothing"})
    assert ratings.model_of(library(tmp_path, plug)[0], j)


def test_the_fixtures_facts_cover_every_pin_they_are_read_with():
    """Every facts file of the fixtures' library still loads: the clamp's 2 diodes and the rest."""
    found = ratings.read_facts(ROOT / "tests" / "boards" / "library" / "facts")
    clamp = next(f for f in found if f.speaks_of("TPD2E2U06DCKR", "", "") >= 2)
    assert {p for d in clamp.data["diodes"] for p in (d["anode"], d["cathode"])} == {"1", "2", "3"}
    assert KEPT  # the tests' kept document stays what test_thermal_power names
