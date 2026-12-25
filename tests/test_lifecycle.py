"""`workcenter lifecycle` (check part-lifecycle): no part its maker has ended or warns against.

No test reaches the network: a page is a file of a fixture, or a body the test hands to `fetch_url`. The
gates' engines are stood in for as tests/test_done.py does; the judgement itself starts none.
"""

from __future__ import annotations

import argparse
import csv
import hashlib
import importlib.machinery
import json
import shutil
import subprocess
import sys
import types
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
CLI = ROOT / "tools" / "workcenter"
BOARDS = ROOT / "tests" / "boards"
sys.path.insert(0, str(ROOT / "tools"))
import lifecycle  # noqa: E402

# The documents this file cites, by their ids in rules/references/index.json (`workcenter references rules`).
CITES = {
    "ti-product-life-cycle": "Product status categories",
    "nxp-product-lifecycle": "Product Lifecycle Status Definitions",
    "samsung-mlcc-status": "the Status filter",
}
U1, SITE = "FIXLDO33-DBVR", "https://fixture-maker.invalid/product/"
FAILS = {
    "fail-lifecycle-nrnd": ("nrnd", "Not recommended for new designs"),
    "fail-lifecycle-obsolete": ("obsolete", "Obsolete"),
    "fail-lifecycle-notice": ("last buy", "Last time buy"),
    "fail-lifecycle-lies": ("obsolete", "Status: Obsolete"),
}
needs_pdftotext = pytest.mark.skipif(not shutil.which("pdftotext"), reason="pdftotext reads the PDF")


def load_cli():
    loader = importlib.machinery.SourceFileLoader("workcenter_cli_lifecycle", str(CLI))
    module = types.ModuleType("workcenter_cli_lifecycle")
    module.__file__ = str(CLI)
    sys.modules[module.__name__] = module  # dataclasses look the defining module up here
    loader.exec_module(module)
    return module


@pytest.fixture(scope="module")
def cli():
    return load_cli()


def copy(name: str, tmp_path: Path) -> Path:
    proj = tmp_path / name
    shutil.copytree(BOARDS / name, proj, ignore=shutil.ignore_patterns("build", "__pycache__"))
    return proj


def judged(cli, proj: Path) -> lifecycle.Lives:
    return lifecycle.judge(cli, cli.find_project(str(proj)))


def change(path: Path, old: str, new: str) -> None:
    text = path.read_text(encoding="utf-8")
    assert old in text, old
    path.write_text(text.replace(old, new), encoding="utf-8", newline="")


def row(proj: Path, **cells) -> None:
    """1 more row in the fixture's library, an `active` one of U1 with `cells` in place."""
    base = {
        "MPN": U1, "Names": U1, "Status": "active", "Words": "Active", "URL": f"{SITE}x",
        "File": "", "SHA256": "", "Read": "2026-12-24",
    }  # fmt: skip
    with (proj / "library" / "lifecycle.csv").open("a", encoding="utf-8", newline="") as fh:
        csv.writer(fh, lineterminator="\n").writerow([{**base, **cells}[c] for c in lifecycle.HEADER])


# ---------------------------------------------------------------- the fixtures


def test_a_board_whose_makers_call_every_part_active_is_held(cli):
    lives = judged(cli, BOARDS / "pass-lifecycle")
    assert lives.held and (lives.active, lives.silent, lives.on_word) == (2, 0, 0)
    assert lives.verdict() == "LIFECYCLE HELD"
    # each part with no second source in parts.csv is named as a risk, and is no failure
    assert lives.risks == ["C1,C2 FIXCAP-1U-10V", f"U1 {U1}"]
    assert lives.notes == ["no part number, so no maker to ask: J1, J2"]


@pytest.mark.parametrize("name", FAILS)
def test_a_part_its_maker_ended_or_warns_against_fails_with_a_line_to_act_on(cli, name):
    """The line names the part, the maker's words, the page, the day, the rule's document and the step."""
    status, words = FAILS[name]
    lives = judged(cli, BOARDS / name)
    assert len(lives.failures) == 1 and not lives.unjudged
    line = lives.failures[0]
    assert line.startswith(f"U1 {U1}: its maker says {status}: {words!r} ({SITE}{U1}/")
    assert "read 2026-12-24)" in line and "Texas Instruments, Product life cycle, https://www.ti.com/" in line
    assert "change it in the design file and in parts.csv" in line


def test_a_part_with_no_reading_is_not_judged_and_never_a_pass(cli, tmp_path):
    lives = judged(cli, BOARDS / "fail-lifecycle-unread")
    assert not lives.held and not lives.failures and len(lives.unjudged) == 1
    assert lives.unjudged[0].endswith(f"then --read {U1} --url <page>")
    for strict, code in (([], 0), (["--strict"], 1)):
        run = subprocess.run(
            [sys.executable, str(CLI), "lifecycle", str(BOARDS / "fail-lifecycle-unread"), "--out",
             str(tmp_path), *strict],
            capture_output=True, text=True, check=False,
        )  # fmt: skip
        assert run.returncode == code, run.stdout + run.stderr
        assert run.stdout.splitlines()[-1].startswith("LIFECYCLE NOT JUDGED (1 not judged): node")


@pytest.mark.parametrize("name", ["pass-lifecycle", "fail-lifecycle-unread", *FAILS])
def test_each_fixtures_library_is_what_the_board_file_writes(name, tmp_path):
    """parts.csv, lifecycle.csv and the made-up maker's pages are lifecycle_board.write_library's."""
    sys.path.insert(0, str(BOARDS))
    sys.dont_write_bytecode = True
    import lifecycle_board

    made = tmp_path / name
    made.mkdir()
    lifecycle_board.write_library(made)
    files = sorted(p.relative_to(made) for p in made.rglob("*") if p.is_file())
    kept = (BOARDS / name / "library").rglob("*")
    assert files == sorted([Path("parts.csv"), *(p.relative_to(BOARDS / name) for p in kept if p.is_file())])
    for rel in files:
        assert (made / rel).read_bytes() == (BOARDS / name / rel).read_bytes(), rel


# ---------------------------------------------------------------- `gates` and `next`


def gates(cli, proj: Path, capsys, monkeypatch, strict: bool = False) -> tuple[int, list[str]]:
    for name in ("erc", "drc", "sim", "export"):
        made = cli.Result(name, "pass", "made up", {"failures": [], "warnings": []})
        monkeypatch.setattr(cli, f"gate_{name}", lambda *_a, made=made, **_k: made)
    args = argparse.Namespace(
        project=str(proj), out=None, strict=strict, step=False, fab=None, report=None, json=False
    )
    code = cli.cmd_gates(args)
    return code, capsys.readouterr().out.splitlines()


@pytest.mark.parametrize(
    ("name", "strict", "code", "verdict", "line"),
    [
        ("pass-lifecycle", True, 0, "GREEN: node", "LIFECYCLE held: 2 active by the maker's word"),
        ("fail-lifecycle-nrnd", False, 1, "RED (lifecycle not held): node", "LIFECYCLE not held: U1 "),
        ("fail-lifecycle-unread", False, 0, "GREEN with 1 warning: node", "LIFECYCLE not judged: 1 "),
        ("fail-lifecycle-unread", True, 1, "RED (lifecycle not judged): node", "LIFECYCLE not judged: 1 "),
        # The divider with no parts file (the gates here are made up, so its DRC fault plays no part);
        # pass-rc-divider has its parts' numbers since EXPORT holds them.
        ("fail-drc-clearance", True, 0, "GREEN: rc_divider", "LIFECYCLE not asked for: no part has"),
    ],
)
def test_gates_says_whether_the_lifecycle_is_held(
    cli, tmp_path, capsys, monkeypatch, name, strict, code, verdict, line
):
    said, lines = gates(cli, copy(name, tmp_path), capsys, monkeypatch, strict)
    assert said == code and lines[-1].startswith(verdict), lines
    assert any(text.startswith(line) for text in lines), lines


def test_next_names_the_part_to_change_before_the_gates(cli, tmp_path):
    project = copy("fail-lifecycle-obsolete", tmp_path)
    step = cli.guide().next_step(cli, str(project), run_check=False)
    assert "Choose a part its maker calls active" in step.next and "workcenter lifecycle" in step.run
    assert step.why.startswith(f"LIFECYCLE failed: U1 {U1}: its maker says obsolete")


# ---------------------------------------------------------------- 5 ways to fool it


def test_a_value_that_is_the_ended_number_counts_whatever_the_parts_file_says(cli, tmp_path):
    """Renaming: parts.csv gives U1 the number of an active part, and U1's Value is the ended one."""
    proj = copy("fail-lifecycle-obsolete", tmp_path)
    change(proj / "node.kicad_sch", '"Value" "FIXLDO33"', f'"Value" "{U1.lower()}"')
    change(proj / "parts.csv", "FIXLDO33,", f"{U1.lower()},")
    change(proj / "parts.csv", f"made up,{U1}", "made up,FIXCAP-1U-10V")
    assert "its maker says obsolete" in judged(cli, proj).failures[0]


def test_a_part_from_another_library_is_found_by_its_mpn_field(cli, tmp_path):
    """Another library: the footprint is not the parts row's, and the symbol's own field holds the number."""
    proj = copy("fail-lifecycle-obsolete", tmp_path)
    sch = proj / "node.kicad_sch"
    change(sch, '"Footprint" "Package_TO_SOT_SMD:SOT-23-5"', '"Footprint" "mine:SOT235"')
    lives = judged(cli, proj)
    assert not lives.failures and any(line.startswith("U1 FIXLDO33: no page") for line in lives.unjudged)
    change(sch, '"Value" "FIXLDO33"', f'"Value" "FIXLDO33")\n(property "Manufacturer Part Number" "{U1}"')
    assert "its maker says obsolete" in judged(cli, proj).failures[0]


def test_out_of_the_bom_is_still_on_the_board_and_not_fitted_is_named(cli, tmp_path):
    proj = copy("fail-lifecycle-obsolete", tmp_path)
    sch = proj / "node.kicad_sch"
    text = sch.read_text(encoding="utf-8")
    at = text.index('"Reference" "U1"')
    start = text.rindex("(in_bom yes)", 0, at)
    sch.write_text(text[:start] + "(in_bom no)" + text[start + 12 :], encoding="utf-8")
    assert "its maker says obsolete" in judged(cli, proj).failures[0]
    start = text.rindex("(dnp no)", 0, at)
    sch.write_text(text[:start] + "(dnp yes)" + text[start + 8 :], encoding="utf-8")
    lives = judged(cli, proj)
    assert not lives.failures
    assert f"U1 {U1} is not fitted (DNP), and its maker warns against it" in lives.notes


def test_a_part_on_a_sheet_is_read(cli, tmp_path):
    """Another layer of the schematic: the whole circuit moves to a sheet of an empty root."""
    proj = copy("fail-lifecycle-obsolete", tmp_path)
    (proj / "node.kicad_sch").rename(proj / "power.kicad_sch")
    (proj / "node.kicad_sch").write_text(
        '(kicad_sch (version 20250114) (sheet (property "Sheetname" "p") (property "Sheetfile" '
        '"power.kicad_sch")) (sheet (property "Sheetfile" "node.kicad_sch")))',
        encoding="utf-8",
    )
    assert "its maker says obsolete" in judged(cli, proj).failures[0]


@pytest.mark.parametrize(
    ("cells", "why"),
    [
        ({"URL": "https://www.digikey.com/en/x"}, "www.digikey.com is a seller"),
        ({"Words": "NRND"}, "Words 'NRND' say nrnd, and Status says active"),
        ({"Words": "great part"}, "say no status, and Status says active"),
        ({"Names": "TLV62569"}, f"Names 'TLV62569' does not start {U1}"),
        ({"MPN": "FIXL*", "Names": "FIXL"}, "Names 'FIXL' holds no digit"),
        ({"Status": "fine"}, "Status 'fine' is not 1 of "),
        ({"URL": "my notes"}, "no URL of the maker's page"),
        ({"Read": "today"}, "Read is no date"),
        ({"File": "lifecycle/none.html"}, "lifecycle/none.html is not here"),
        ({"File": "lifecycle/FIXCAP-1U-10V-product.html"}, "is not the file the row was read from"),
    ],
)
def test_a_row_that_lies_judges_nothing(cli, tmp_path, cells, why):
    proj = copy("fail-lifecycle-unread", tmp_path)
    row(proj, **cells)
    lives = judged(cli, proj)
    assert len(lives.unjudged) == 1 and why in lives.unjudged[0], lives


def test_a_row_with_no_file_is_taken_at_its_word_and_counted(cli, tmp_path):
    proj = copy("fail-lifecycle-unread", tmp_path)
    row(proj)
    lives = judged(cli, proj)
    assert lives.held and lives.on_word == 1
    assert "1 by a row whose page is not here" in lives.line("p")
    # a second reading that warns is not outvoted
    row(proj, Status="nrnd", Words="NRND", URL=f"{SITE}y")
    assert judged(cli, proj).failures


# ---------------------------------------------------------------- the documents


def pdf(*pages: list[str]) -> bytes:
    """A PDF of text pages, each line at its own height."""
    objs = ["<</Type/Catalog/Pages 2 0 R>>", "", "<</Type/Font/Subtype/Type1/BaseFont/Courier>>"]
    kids = []
    for lines in pages:
        text = "BT /F1 9 Tf 40 800 Td 14 TL " + " ".join(f"({x}) Tj T*" for x in lines) + " ET"
        objs.append(f"<</Length {len(text)}>>stream\n{text}\nendstream")
        objs.append(
            f"<</Type/Page/Parent 2 0 R/MediaBox[0 0 595 842]/Contents {len(objs)} 0 R"
            "/Resources<</Font<</F1 3 0 R>>>>>>"
        )
        kids.append(f"{len(objs)} 0 R")
    objs[1] = f"<</Type/Pages/Count {len(kids)}/Kids[{' '.join(kids)}]>>"
    out, places = b"%PDF-1.4\n", []
    for n, obj in enumerate(objs, start=1):
        places.append(len(out))
        out += f"{n} 0 obj{obj}endobj\n".encode()
    table = "".join(f"{p:010d} 00000 n \n" for p in places)
    head = f"xref\n0 {len(objs) + 1}\n0000000000 65535 f \n"
    return (
        out
        + f"{head}{table}trailer<</Size {len(objs) + 1}/Root 1 0 R>>\nstartxref\n{len(out)}\n%%EOF".encode()
    )


@needs_pdftotext
@pytest.mark.parametrize(
    ("number", "pages", "status"),
    [
        # Bourns SRN2010TA, REV. 06/25, page 1: the sentence runs over 2 lines and names no part
        ("SRN-1", [["This series is currently available but", "not recommended for new designs."]], "nrnd"),
        # Espressif's ESP32-S3 datasheet, page 1: the warning is of 2 other members of the family
        (
            "ABC-S3R8",
            [["ABC-S3R8", "ABC-S3R8V - End of life (EOL)", "ABC-S3R2 - End of life"]],
            "none stated",
        ),
        ("ABC-S3R8V", [["ABC-S3R8", "ABC-S3R8V - End of life (EOL)"]], "last buy"),
        ("ABC-S3RH2", [["ABC-S3R2 - End of life (EOL), upgraded to ABC-S3RH2"]], "none stated"),
        # TI's package option addendum: the order number's own row
        (
            "XY33DBVR",
            [["XY33"], ["XY33DBVR      Active      Production", "XY33DBVRG4   Obsolete   x"]],
            "active",
        ),
        (
            "XY33DBVRG4",
            [["XY33"], ["XY33DBVR      Active      Production", "XY33DBVRG4   Obsolete   x"]],
            "obsolete",
        ),
        # Vishay 20035, page 1, names the EU's End-of-Life Vehicle directive
        ("CR-1", [["2000/53/EC End-of-Life Vehicle Directive"]], "none stated"),
        # a later page's boilerplate is no word on the part
        ("CR-1", [["CR-1 resistor"], ["possible discontinuation of obsolete parts"]], "none stated"),
        ("CR-1", [[]], ""),
    ],
)
def test_a_datasheet_is_read_by_its_order_table_and_its_front_page(cli, tmp_path, number, pages, status):
    path = tmp_path / "sheet.pdf"
    path.write_bytes(pdf(*pages))
    assert lifecycle.read_file(cli, path, "https://maker.invalid/x.pdf", number).status == status


SULLINS = "https://drawings-pdf.s3.amazonaws.com/11635.pdf"


@needs_pdftotext
def test_a_drawing_that_prints_a_numbers_coding_names_the_part_by_its_makers_rule(cli, tmp_path):
    """Sullins' drawing 11635 prints `_ R_C_ _ _S_ _N-RC` and no whole number. rules/bom/part-numbers.json
    holds how that drawing codes a number: a number its rule reads is one the drawing speaks of, at the
    drawing's own address and nowhere else, and a number the rule does not read is not."""
    path = tmp_path / "11635.pdf"
    path.write_bytes(pdf(["HEADER MALE .100 PITCH", "PART NUMBER _ R_C_ _ _S_ _N-RC", "RoHS COMPLIANT"]))
    assert lifecycle.coded_by(SULLINS, "PREC003SAAN-RC") == "sullins-male-254"
    assert lifecycle.coded_by(SULLINS, "CRCW060310K0FKEA") == ""
    assert lifecycle.coded_by("https://maker.invalid/11635.pdf", "PREC003SAAN-RC") == ""
    held = lifecycle.read_file(cli, path, SULLINS, "PREC003SAAN-RC", "PREC003SAAN-RC")
    assert (held.status, held.words) == ("none stated", "")
    other = lifecycle.read_file(cli, path, SULLINS, "CRCW060310K0FKEA", "CRCW060310K0FKEA")
    assert (other.status, other.words) == ("", "the document does not print CRCW060310K0FKEA")
    elsewhere = "https://maker.invalid/11635.pdf"
    assert lifecycle.read_file(cli, path, elsewhere, "PREC003SAAN-RC", "PREC003SAAN-RC").status == ""


TI = (
    '<meta name="status" content="{}" /><meta property="og:title" content="BQ21040 data sheet, product" />'
    "<p>Compare alternates</p><p>BQ24040</p><p>NRND</p>"
)


@pytest.mark.parametrize(
    ("number", "url", "body", "status", "words"),
    [
        ("BQ21040DBVR", "https://www.ti.com/product/BQ21040", TI.format("ACTIVE"), "active", "ACTIVE"),
        ("BQ21040DBVR", "https://www.ti.com/product/BQ21040", TI.format("NRND"), "nrnd", "NRND"),
        (
            "BQ24040DSQR",
            "https://www.ti.com/product/BQ21040",
            TI.format("ACTIVE"),
            "",
            "the page is of BQ21040",
        ),
        (
            "BQ21040DBVR",
            "https://www.ti.com/x",
            "<p>BQ21040 Status: Active</p>",
            "",
            "no status stands where",
        ),
        ("AB1", "https://m.invalid/", "<p>AB1</p><script>Status: Active</script>", "", "names no status"),
        ("AB1", "https://m.invalid/", "<td>Status</td><td>Pre Mass Production</td>", "preview", "Pre Mass"),
        ("AB1", "https://m.invalid/", "<td>Status</td><td>To Be Discontinued</td>", "last buy", "To Be"),
        ("AB1", "https://m.invalid/", "<p>Order status of active users</p>", "", "names no status"),
    ],
)
def test_a_page_is_read_where_its_maker_writes_the_status(number, url, body, status, words):
    said = lifecycle.read_page(body, url, number)
    assert said.status == status and words in said.words


def test_every_word_of_the_rules_is_of_its_own_class():
    for entry in lifecycle.rules()["classes"]:
        assert entry["of"] in lifecycle.rules()["documents"]
        for word in entry["words"]:
            assert lifecycle.classify(word) == entry["status"], word
    assert {c["status"] for c in lifecycle.rules()["classes"] if c["fails"]} == {
        "obsolete",
        "last buy",
        "nrnd",
    }


@needs_pdftotext
def test_a_kept_datasheet_is_read_with_nothing_declared(cli, tmp_path):
    """library/sources.csv names U1's datasheet, as `workcenter fetch --row` writes it: no lifecycle row."""
    proj = copy("fail-lifecycle-unread", tmp_path)
    sheet = proj / "library" / "u1.pdf"
    (proj / "library" / "sources.csv").write_text(
        f"MPN,Kind,URL,File,Revision\n{U1},datasheet,https://maker.invalid/u1.pdf,u1.pdf,A\n",
        encoding="utf-8",
    )
    sheet.write_bytes(pdf([U1]))
    lives = judged(cli, proj)
    assert lives.held and lives.silent == 1
    sheet.write_bytes(pdf([U1, "Obsolete"]))
    assert judged(cli, proj).failures


# ---------------------------------------------------------------- --read and --again


def command(cli, proj: Path, *words: str) -> tuple[int, dict]:
    parser = argparse.ArgumentParser()
    lifecycle.register(parser.add_subparsers(), cli)
    args = parser.parse_args(["lifecycle", str(proj), *words])
    args.json = False
    code = args.run(args)
    return code, json.loads((proj / "build" / "lifecycle" / "report.json").read_text(encoding="utf-8"))


def test_read_asks_the_page_once_keeps_it_and_writes_its_row(cli, tmp_path, monkeypatch):
    proj = copy("fail-lifecycle-unread", tmp_path)
    body = f"<h1>{U1}</h1><p>Status: Active</p>".encode()
    asked = []

    def fetch(url, **_kw):
        asked.append(url)
        return "ok", body, url

    monkeypatch.setattr(cli, "fetch_url", fetch)
    url = f"{SITE}{U1}"
    code, report = command(cli, proj, "--read", U1, "--url", url, "--strict")
    assert code == 0 and report["details"]["verdict"] == "LIFECYCLE HELD" and asked == [url]
    rows = lifecycle.read_rows(proj / "library" / "lifecycle.csv")
    mine = next(r for r in rows if r.mpn == U1)
    assert (mine.status, mine.words, mine.sha256) == ("active", "Active", hashlib.sha256(body).hexdigest())
    assert (mine.folder / mine.file).read_bytes() == body
    # the maker ends the part: --again asks each page, and the record on disk stays as it was read
    body = f"<h1>{U1}</h1><p>Status: Obsolete</p>".encode()
    code, report = command(cli, proj, "--again")
    assert code == 1 and "its maker says obsolete" in report["details"]["failures"][0]
    assert lifecycle.read_rows(proj / "library" / "lifecycle.csv") == rows
    # reading it again takes the row's place
    assert command(cli, proj, "--read", U1, "--url", url)[0] == 1
    rows = lifecycle.read_rows(proj / "library" / "lifecycle.csv")
    assert [r.status for r in rows if r.mpn == U1] == ["obsolete"]


@pytest.mark.parametrize(
    ("answer", "words", "why"),
    [
        (("refused", None, "HTTP 403"), [], "A refusal is the site's answer"),
        (("unreachable", None, "timed out"), [], "ask again later"),
        (("ok", b"<p>FIXLDO33-DBVR</p>", ""), [], "names no status"),
        (("ok", b"<p>another part. Status: Active</p>", ""), [], "does not print FIXLDO33-DBVR"),
        (("ok", b"", ""), ["--url", "https://www.mouser.com/x"], "is a seller"),
    ],
)
def test_read_writes_nothing_for_a_page_that_judges_nothing(
    cli, tmp_path, monkeypatch, capsys, answer, words, why
):
    proj = copy("fail-lifecycle-unread", tmp_path)
    before = sorted(p for p in proj.rglob("*"))
    monkeypatch.setattr(cli, "fetch_url", lambda *_a, **_k: answer)
    parser = argparse.ArgumentParser()
    lifecycle.register(parser.add_subparsers(), cli)
    args = parser.parse_args(["lifecycle", str(proj), "--read", U1, "--url", f"{SITE}x", *words])
    args.json = False
    assert args.run(args) == 1 and why in capsys.readouterr().out
    assert sorted(p for p in proj.rglob("*") if "build" not in p.parts) == before
