"""The board of the lifecycle fixtures: a 3.3 V regulator with its 2 capacitors between 2 headers.

`build()` is the same for every fixture. What differs is what its maker says of U1 or C1: each folder's
library/ holds the made-up maker's pages and lifecycle.csv, the rows read from them (`write_library`
wrote both). The maker is Via's own invention, and so are its pages: `fixture-maker.invalid` is no host.

    pass-lifecycle            both parts are active on their product pages
    fail-lifecycle-nrnd       U1's product page says Not recommended for new designs
    fail-lifecycle-obsolete   U1's product page says Obsolete
    fail-lifecycle-notice     a change notice gives U1's last time buy; its product page still says Active
    fail-lifecycle-lies       U1's row says active, and the page kept beside it says Obsolete
    fail-lifecycle-unread     no page of U1's maker was read: not judged, which fails under --strict
"""

from __future__ import annotations

import csv
import hashlib
import io
import uuid
from pathlib import Path

# `workcenter design` puts Via's tools/ on the import path before it loads a design file.
import kicadgen

HEADER_2 = "Connector_PinHeader_2.54mm:PinHeader_1x02_P2.54mm_Vertical"
SOT_23_5 = "Package_TO_SOT_SMD:SOT-23-5"
C_0603 = "Capacitor_SMD:C_0603_1608Metric"
SITE = "https://fixture-maker.invalid/product/"
COLUMNS = ("MPN", "Names", "Status", "Words", "URL", "File", "SHA256", "Read")
U1, C1 = "FIXLDO33-DBVR", "FIXCAP-1U-10V"
ACTIVE, NRND, OBSOLETE = "Active", "Not recommended for new designs", "Obsolete"
# fixture -> its pages: (part, the page's name, what the page says, the row's class and words)
PAGES = {
    "pass-lifecycle": [(U1, "product", ACTIVE, "active", "Active")],
    "fail-lifecycle-nrnd": [(U1, "product", NRND, "nrnd", NRND)],
    "fail-lifecycle-obsolete": [(U1, "product", OBSOLETE, "obsolete", "Obsolete")],
    "fail-lifecycle-notice": [
        (U1, "product", ACTIVE, "active", "Active"),
        (U1, "notice", "Last time buy date: 30 June 2027", "last buy", "Last time buy"),
    ],
    "fail-lifecycle-lies": [(U1, "product", OBSOLETE, "active", "Active")],
    "fail-lifecycle-unread": [],
}


def build() -> kicadgen.Design:
    d = kicadgen.Design(
        name="node",
        namespace=uuid.UUID("7d1f0a52-93c4-4c0e-8a77-51b2c6de9f10"),
        outline=(100.0, 100.0, 130.0, 120.0),
        sheet="A4",
    )
    d.power_nets = {"+5V": "+5V", "+3V3": "+3V3", "GND": "GND"}
    d.flagged_nets = ["+5V", "GND"]
    d.add("J1", "Connector_Generic:Conn_01x02", "5V IN", HEADER_2, sch_at=(50.8, 76.2), pcb_at=(104.0, 108.0),
          nets={"1": "+5V", "2": "GND"})  # fmt: skip
    d.add("U1", "Regulator_Linear:TLV75533PDBV", "FIXLDO33", SOT_23_5, sch_at=(101.6, 76.2),
          pcb_at=(114.0, 108.0), nets={"1": "+5V", "2": "GND", "3": "+5V", "5": "+3V3"})  # fmt: skip
    for ref, net, x in (("C1", "+5V", 76.2), ("C2", "+3V3", 139.7)):
        d.add(ref, "Device:C", "1u 10V", C_0603, sch_at=(x, 83.82), pcb_at=(x / 10 + 102, 114.0),
              nets={"1": net, "2": "GND"})  # fmt: skip
    d.add("J2", "Connector_Generic:Conn_01x02", "LOAD", HEADER_2, sch_at=(177.8, 76.2), pcb_at=(126.0, 108.0),
          nets={"1": "+3V3", "2": "GND"})  # fmt: skip
    return d


def page(part: str, name: str, says: str) -> str:
    label = "Status: " if name == "product" else ""
    return (
        "<!DOCTYPE html>\n<!-- A page of a maker Via made up for its tests. -->\n"
        f"<title>{part} | Fixture Maker</title>\n<h1>{part}</h1>\n<p>{label}{says}</p>\n"
    )


def write_library(fixture: Path) -> None:
    """The fixture's parts.csv, its maker's pages and its lifecycle.csv."""
    pages = [*PAGES[fixture.name], (C1, "product", ACTIVE, "active", "Active")]
    folder = fixture / "library" / "lifecycle"
    folder.mkdir(parents=True, exist_ok=True)
    out = io.StringIO()
    rows = csv.writer(out, lineterminator="\n")
    rows.writerow(COLUMNS)
    for part, name, says, status, words in pages:
        text = page(part, name, says).encode()
        file = folder / f"{part}-{name}.html"
        file.write_bytes(text)
        sha = hashlib.sha256(text).hexdigest()
        rows.writerow(
            (part, part, status, words, f"{SITE}{part}/{name}", f"lifecycle/{file.name}", sha, "2026-12-24")
        )
    (fixture / "library" / "lifecycle.csv").write_text(out.getvalue(), encoding="utf-8", newline="")
    (fixture / "parts.csv").write_text(
        "Value,Footprint,Qty,Manufacturer,MPN,Supplier,SKU,Pack,Breaks\n"
        f"FIXLDO33,{SOT_23_5},1,made up,{U1},,,,\n"
        f"1u 10V,{C_0603},2,made up,{C1},,,,\n",
        encoding="utf-8",
        newline="",
    )
