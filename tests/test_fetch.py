"""`workcenter fetch`: one file for a library, fetched once under Via's own name, and its
sources.csv row (PROCESSES.md P27).

A local server plays the maker's site: it serves the test's files, answers 403 under /refused, and
records every User-Agent it is sent. The library is built in each test's tmp_path.
"""

from __future__ import annotations

import datetime
import hashlib
import http.server
import importlib.machinery
import io
import json
import os
import subprocess
import sys
import threading
import types
import zipfile
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
CLI = ROOT / "tools" / "workcenter"
# Every `fetch` here runs with SOURCE_DATE_EPOCH exported, as a shell may export it for another build:
# 315532800 s is 1980-01-01 00:00 UTC (1970 to 1980 is 10 x 365 + 2 leap days = 3652 days, x 86400).
# A row's Checked is the day the file was checked, the machine's day, not the pin.
PINNED = {"SOURCE_DATE_EPOCH": "315532800"}
# The machine's local day read just before and just after the last `fetch`: the command's own reading
# lies between them, on 1 of the 2 days when midnight falls in between.
AROUND: list[str] = []

MODEL = (
    "* Acme divider model\n* Model Version: 2.1, Date: 02/02/2007\n.SUBCKT RDIV IN OUT GND\nR1 IN OUT 100\n"
)
MODEL += "R2 OUT GND 100\n.ENDS\n"
DATASHEET = "ACME-1 buck regulator\nDatasheet Rev C, 2025-11\n"
HEADER = "MPN,Kind,URL,File,Member,Revision,Dated,Subckt,Ngspice,SHA256,Checked,Note"
# A row already in the library, written by hand with CRLF line ends, which the append must keep.
OLD_ROW = "ACME-1,datasheet,https://example.com/acme-1.pdf,acme/acme-1.pdf,,Rev B,2024-01,,,,"
OLD_ROW += '2026-10-01,"kept, by hand"'


def load_cli():
    loader = importlib.machinery.SourceFileLoader("workcenter_cli_fetch", str(CLI))
    module = types.ModuleType("workcenter_cli_fetch")
    module.__file__ = str(CLI)
    sys.modules[module.__name__] = module
    loader.exec_module(module)
    return module


def fetch(*args: object) -> tuple[int, dict]:
    AROUND[:] = [datetime.date.today().isoformat()]
    proc = subprocess.run(
        [sys.executable, str(CLI), "--json", "fetch", *map(str, args)],
        capture_output=True,
        text=True,
        check=False,
        env={**os.environ, **PINNED},
    )
    AROUND.append(datetime.date.today().isoformat())
    return proc.returncode, (json.loads(proc.stdout) if proc.stdout.strip() else {})


def sha(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


class Maker(http.server.BaseHTTPRequestHandler):
    """Serves the test's files; /refused answers 403 the way a bot wall does."""

    root: Path = Path()
    agents: list[str] = []

    def do_GET(self):  # noqa: N802 (the handler's name is http.server's)
        Maker.agents.append(self.headers.get("User-Agent", ""))
        path = Maker.root / self.path.lstrip("/")
        if self.path.startswith("/refused"):
            self.send_response(403)
            self.end_headers()
        elif path.is_file():
            body = path.read_bytes()
            self.send_response(200)
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)
        else:
            self.send_response(404)
            self.end_headers()

    def log_message(self, *args):
        pass


@pytest.fixture
def site(tmp_path):
    """(base URL, served folder, library folder with a CRLF sources.csv holding one row)."""
    served = tmp_path / "served"
    served.mkdir()
    (served / "rdiv.lib").write_text(MODEL, encoding="utf-8")
    (served / "acme-2.txt").write_text(DATASHEET, encoding="utf-8")
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as zf:
        zf.writestr("models/RDIV.lib", MODEL)
        zf.writestr("readme.txt", "not a model")
    (served / "models.zip").write_bytes(buf.getvalue())
    lib = tmp_path / "library"
    lib.mkdir()
    (lib / "sources.csv").write_bytes(f"{HEADER}\r\n{OLD_ROW}\r\n".encode())
    server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Maker)
    Maker.root, Maker.agents = served, []
    threading.Thread(target=server.serve_forever, daemon=True).start()
    try:
        yield f"http://127.0.0.1:{server.server_address[1]}", served, lib
    finally:
        server.shutdown()


def test_fetch_keeps_the_file_and_prints_its_row(site):
    url, served, lib = site
    before = (lib / "sources.csv").read_bytes()
    code, report = fetch(f"{url}/rdiv.lib", "--to", lib / "acme" / "rdiv.lib", "--mpn", "ACME-R")
    assert code == 0, report
    kept = lib / "acme" / "rdiv.lib"
    assert kept.read_bytes() == (served / "rdiv.lib").read_bytes()
    assert report["state"] == "written"
    row = report["row"]
    assert list(row) == HEADER.split(",")  # in the library's own column order
    assert row["MPN"] == "ACME-R" and row["Kind"] == "spice"  # the kind from the suffix
    assert row["URL"] == f"{url}/rdiv.lib" and row["File"] == "acme/rdiv.lib"
    assert row["SHA256"] == sha(MODEL.encode()) and row["Subckt"] == "RDIV"
    assert row["Checked"] in AROUND and row["Checked"] != "1980-01-01"  # the machine's day, not the pin
    assert row["Revision"] == "" and row["Dated"] == ""  # the reader fills these from the file
    assert report["revision_lines"] == ["Model Version: 2.1, Date: 02/02/2007"]
    assert Maker.agents == [load_cli().FETCH_AGENT]  # one request, under Via's own name
    assert (lib / "sources.csv").read_bytes() == before  # without --row the library's rows stay as they are
    # the same file again: nothing to write
    code, report = fetch(f"{url}/rdiv.lib", "--to", kept)
    assert code == 0 and report["state"] == "unchanged", report


def test_fetch_row_appends_once_in_the_files_own_line_ends(site):
    url, _, lib = site
    before = (lib / "sources.csv").read_bytes()
    args = ("--to", lib / "acme" / "acme-2.txt", "--mpn", "ACME-2", "--kind", "datasheet", "--row")
    code, report = fetch(f"{url}/acme-2.txt", *args)
    assert code == 0, report
    after = (lib / "sources.csv").read_bytes()
    assert after.startswith(before)  # the rows already there keep their bytes
    added = after[len(before) :]
    assert added.endswith(b"\r\n") and added.count(b"\n") == 1, added
    digest = sha(DATASHEET.encode())
    assert added.decode() in {
        f"ACME-2,datasheet,{url}/acme-2.txt,acme/acme-2.txt,,,,,,{digest},{day},\r\n" for day in AROUND
    }
    assert load_cli().read_sources(lib / "sources.csv")[-1].mpn == "ACME-2"
    # a second row for the same part and kind is refused before anything is asked of the site
    requests = len(Maker.agents)
    code, report = fetch(f"{url}/acme-2.txt", *args)
    assert code == 1
    assert "already has a datasheet row for ACME-2" in report["error"]
    assert len(Maker.agents) == requests
    assert (lib / "sources.csv").read_bytes() == after


def test_a_refusal_is_the_sites_answer_and_nothing_is_written(site):
    url, _, lib = site
    before = (lib / "sources.csv").read_bytes()
    dest = lib / "acme" / "walled.pdf"
    code, report = fetch(f"{url}/refused/walled.pdf", "--to", dest, "--mpn", "ACME-3", "--row")
    assert code == 1
    assert report["status"] == "refused" and "HTTP 403" in report["error"]
    assert len(Maker.agents) == 1  # asked once, never again in another guise
    assert not dest.exists() and not dest.parent.exists()
    assert (lib / "sources.csv").read_bytes() == before


def test_an_existing_file_that_differs_is_left_alone(site):
    url, _, lib = site
    dest = lib / "acme" / "rdiv.lib"
    dest.parent.mkdir()
    dest.write_text("* an older model kept by hand\n", encoding="utf-8")
    code, report = fetch(f"{url}/rdiv.lib", "--to", dest)
    assert code == 1
    assert "exists and differs" in report["error"]
    assert dest.read_text(encoding="utf-8") == "* an older model kept by hand\n"


def test_a_zip_members_bytes_are_kept(site):
    url, _, lib = site
    dest = lib / "acme" / "RDIV.lib"
    code, report = fetch(f"{url}/models.zip", "--to", dest, "--member", "models/RDIV.lib", "--mpn", "ACME-R")
    assert code == 0, report
    assert dest.read_text(encoding="utf-8") == MODEL
    assert report["row"]["Member"] == "models/RDIV.lib" and report["row"]["URL"] == f"{url}/models.zip"
    code, report = fetch(f"{url}/models.zip", "--to", lib / "acme" / "x.lib", "--member", "models/none.lib")
    assert code == 1 and "no member" in report["error"]


def test_a_row_needs_a_library_and_a_part_number(site, tmp_path):
    url, _, lib = site
    loose = tmp_path / "loose" / "maker" / "rdiv.lib"
    code, report = fetch(f"{url}/rdiv.lib", "--to", loose, "--mpn", "ACME-R", "--row")
    assert code == 1 and "no sources.csv" in report["error"]
    code, report = fetch(f"{url}/rdiv.lib", "--to", lib / "acme" / "rdiv.lib", "--row")
    assert code == 1 and "--row needs --mpn" in report["error"]
    assert Maker.agents == []  # refused before any request
    # without --row a loose file still gets its row printed, the path taken as <library>/<maker>/<file>
    code, report = fetch(f"{url}/rdiv.lib", "--to", loose, "--mpn", "ACME-R")
    assert code == 0 and report["row"]["File"] == "maker/rdiv.lib", report
    # --sources may name a library not started yet: it gets the header, then the row
    fresh = tmp_path / "fresh" / "sources.csv"
    code, report = fetch(
        f"{url}/rdiv.lib",
        "--to",
        fresh.parent / "acme" / "rdiv.lib",
        "--mpn",
        "ACME-R",
        "--sources",
        fresh,
        "--row",
    )
    assert code == 0, report
    assert fresh.read_text(encoding="utf-8").splitlines()[0] == HEADER
    assert [r.mpn for r in load_cli().read_sources(fresh)] == ["ACME-R"]


def start_fetch(*args: object) -> subprocess.Popen:
    return subprocess.Popen(
        [sys.executable, str(CLI), "--json", "fetch", *map(str, args)],
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
        env={**os.environ, **PINNED},
    )


def kept(pdf: Path, lib: Path, mpn: str) -> list[object]:
    """`fetch --row` arguments that keep a file a person downloaded as the datasheet of `mpn`."""
    url = f"https://example.com/{pdf.name}"
    return ["--file", pdf, "--url", url, "--to", lib / "acme" / pdf.name, "--mpn", mpn, "--row"]


def test_parallel_rows_all_land_and_no_part_file_is_left(site, tmp_path):
    """8 `fetch --row` started at once against 1 library, as a shell's `&` starts them: each row lands,
    the rows read back as a library, and no temporary file is left (M350)."""
    _, _, lib = site
    pdfs = []
    for n in range(8):
        pdf = tmp_path / "downloads" / f"p{n}.pdf"
        pdf.parent.mkdir(exist_ok=True)
        pdf.write_bytes(b"%PDF-1.7\n" + f"part {n}\n".encode() * 2000)
        pdfs.append(pdf)
    procs = [start_fetch(*kept(pdf, lib, f"P{n}")) for n, pdf in enumerate(pdfs)]
    outs = [p.communicate(timeout=120) for p in procs]
    assert [p.returncode for p in procs] == [0] * 8, outs
    rows = load_cli().read_sources(lib / "sources.csv")
    assert sorted(r.mpn for r in rows) == sorted(["ACME-1"] + [f"P{n}" for n in range(8)])
    assert (lib / "sources.csv").read_bytes().startswith(f"{HEADER}\r\n{OLD_ROW}\r\n".encode())
    left = sorted(p.name for p in lib.rglob("*") if p.is_file())
    assert left == sorted(["sources.csv"] + [f"p{n}.pdf" for n in range(8)]), left


def test_a_holder_killed_under_the_lock_leaves_the_library_whole(site, tmp_path):
    """A process that dies holding the library's lock leaves sources.csv as it was, and the next
    `fetch --row` waits for the lock, then appends its row once the kernel frees it."""
    _, _, lib = site
    before = (lib / "sources.csv").read_bytes()
    holder = subprocess.Popen(
        [
            sys.executable,
            "-c",
            "import os, sys, time; sys.path.insert(0, sys.argv[1]); import hostos;"
            "fd = os.open(sys.argv[2], os.O_RDWR | os.O_CREAT); hostos.lock_file(fd, wait=True);"
            "print('held', flush=True); time.sleep(600)",
            str(ROOT / "tools"),
            str(lib / "sources.csv.lock"),
        ],
        stdout=subprocess.PIPE,
        text=True,
    )
    assert holder.stdout.readline().strip() == "held"
    pdf = tmp_path / "p9.pdf"
    pdf.write_bytes(b"%PDF-1.7\npart 9\n")
    waiting = start_fetch(*kept(pdf, lib, "P9"))
    with pytest.raises(subprocess.TimeoutExpired):
        waiting.wait(timeout=2)  # it waits for the lock: the row is not written past it
    assert (lib / "sources.csv").read_bytes() == before
    holder.kill()
    holder.wait()
    # The kernel frees the lock with the holder, and the waiting fetch may append at once: from here the
    # file is the one before, whole, with at most the waiting fetch's row after it, never a part of one.
    out, err = waiting.communicate(timeout=60)
    assert waiting.returncode == 0, (out, err)
    after = (lib / "sources.csv").read_bytes()
    assert after.startswith(before) and after.count(b"\n") == before.count(b"\n") + 1, after
    assert [r.mpn for r in load_cli().read_sources(lib / "sources.csv")] == ["ACME-1", "P9"]
    assert not list(lib.glob("*.part"))


# A maker's web page that holds its part's curves in the page itself, as Samsung's weblib page holds its
# DC bias and temperature series: its bytes are the maker's file, kept under a .html name.
PAGE = b"<!DOCTYPE html>\n<html><head><title>CL10B104KB8NNN</title></head>\n"
PAGE += b"<body>var datasheetData = {};</body></html>\n"


def test_a_web_page_is_kept_as_a_page_under_an_html_name(site, tmp_path):
    """--kind page keeps an HTML body under a .html name and records its SHA256; the same body under a
    .pdf name is still refused, a page under another name or a .html under another kind too (F5)."""
    url, served, lib = site
    (served / "cl10.html").write_bytes(PAGE)
    dest = lib / "samsung" / "CL10B104KB8NNN.html"
    code, report = fetch(
        f"{url}/cl10.html", "--to", dest, "--kind", "page", "--mpn", "CL10B104KB8NNN", "--row"
    )
    assert code == 0, report
    assert dest.read_bytes() == PAGE and report["row"]["Kind"] == "page"
    assert report["row"]["SHA256"] == sha(PAGE) and report["row"]["File"] == "samsung/CL10B104KB8NNN.html"
    rows = load_cli().read_sources(lib / "sources.csv")
    assert (rows[-1].mpn, rows[-1].kind, rows[-1].sha256) == ("CL10B104KB8NNN", "page", sha(PAGE))
    # a page a person saved, given with --file: the kind is read from the .html name
    held = tmp_path / "saved.html"
    held.write_bytes(PAGE)
    to = lib / "samsung" / "CL10A106KP8NNN.html"
    code, report = fetch("--file", held, "--url", f"{url}/x", "--to", to, "--mpn", "CL10A106KP8NNN", "--row")
    assert code == 0 and report["row"]["Kind"] == "page", report
    # the same body under a datasheet's name is what it always was: a web page where a PDF should be
    pdf = lib / "samsung" / "CL10B104KB8NNN.pdf"
    code, report = fetch(f"{url}/cl10.html", "--to", pdf, "--mpn", "CL10B104KB8NNN")
    assert code == 1 and "an HTML page" in report["error"] and not pdf.exists()
    code, report = fetch("--file", held, "--url", f"{url}/x", "--to", pdf, "--kind", "page")
    assert code == 1 and "a page is kept under a .html name" in report["error"], report
    code, report = fetch(
        "--file", held, "--url", f"{url}/x", "--to", lib / "s" / "a.html", "--kind", "datasheet"
    )
    assert code == 1 and "a .html file is kept as a page" in report["error"], report
    # a .html name holds a web page: a PDF under it is refused
    (served / "real.pdf").write_bytes(b"%PDF-1.7\n")
    code, report = fetch(f"{url}/real.pdf", "--to", lib / "s" / "real.html")
    assert code == 1 and "not an HTML page" in report["error"], report
