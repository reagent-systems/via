"""The sources of `workcenter stock` that need no key (tools/stockopen.py), the machine's cache, and
`--seen`, the hand-back of what a person or an agent read on a page.

No test reaches the network. Every part number, C-number and body here is invented: the bodies have
the shapes pcbparts.dev and JLCPCB's parts library answered with on 2026-12-10, and none of their
numbers. The netlist is the recorded one of the fixture `pass-ratings-node`.
"""

from __future__ import annotations

import datetime
import gzip
import json
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools"))
import stock  # noqa: E402
import stockopen  # noqa: E402
from test_stock import (  # noqa: E402, F401
    AGENT,
    NOON,
    Wire,
    at_noon,
    cli_with_netlist,
    never,
    node,
    stock_args,
)

AS_OF = "2026-12-09T11:00:00Z"
# The invented parts library: a deep part, a thin one, and one whose C-number names another part.
LISTED = {"VIA-DEEP-1": ("C900001", 500000), "VIA-THIN-1": ("C900002", 300), "VIA-WRONG-1": ("C900003", 50)}
LIVE = {
    "C900001": ("VIA-DEEP-1", 480000, 470000),
    "C900002": ("VIA-THIN-1", 40, 25),
    "C900003": ("VIA-OTHER-9", 7000, 7000),
    "C900020": ("VIA-INDEX-1", 9000, 8000),
}
# The invented jlcparts index: a part pcbparts.dev does not list, and 2 near matches of another.
INDEXED = {"VIA-INDEX-1": "C900020", "VIA-NEAR-1-TR": "C900021", "XVIA-NEAR-1": "C900022"}
INDEXED |= {"VIA-THIN-1": "C900002"}


def index(numbers: dict) -> bytes:
    """The jlcparts index: a line a part with its C-number, a shard's name, then its words in lower case."""
    lines = [
        f"{code}\tcomponents-made-up-001.jsonl.gz\t{code.lower()} {mpn.lower()} made up part rohs\n"
        for mpn, code in numbers.items()
    ]
    return gzip.compress("".join(lines).encode())


def stream(held: dict) -> bytes:
    """A tool's answer as pcbparts.dev sends it: 1 `data:` line of an event stream."""
    result = {
        "content": [{"type": "text", "text": json.dumps(held)}],
        "structuredContent": held,
        "isError": False,
    }
    return (
        b"event: message\ndata: "
        + json.dumps({"jsonrpc": "2.0", "id": 1, "result": result}).encode()
        + b"\n\n"
    )


def pcbparts(url, body):
    ask = json.loads(body)["params"]
    if ask["name"] == "mouser_get_part":
        number = ask["arguments"]["part_number"]
        found = [
            {
                "part_number": f"000-{number}",
                "mfr_part_number": number,
                "manufacturer": "Made Up",
                "stock": 77,
            }
            | {"price_breaks": [{"qty": 1, "price": 0.5, "currency": "USD"}], "currency": "USD", "min_qty": 1}
            | {"lifecycle_status": "active", "product_url": "https://example.invalid/p"}
        ]
        held = {"results": found if number == "VIA-MOUSER-1" else [], "observed_at": AS_OF}
        return 200, {}, stream(held)
    rows = []
    for mpn in ask["arguments"]["parts"]:
        code, count = LISTED.get(mpn, ("", 0))
        row = {"lcsc": code, "model": mpn, "manufacturer": "Made Up", "stock": count, "library_type": "basic"}
        row |= {"prices": [{"qty": "1+", "price": 0.01}, {"qty": "1000+", "price": 0.004}]}
        row |= {"lifecycle": {"status": "active"}}
        near = {**row, "model": f"{mpn}-TR"}  # a near match: another part number
        found = [row] if code else ([near] if mpn == "VIA-NEAR-1" else [])
        rows.append({"input": mpn, "mpn": mpn, "results": found, **({} if found else {"not_found": True})})
    return 200, {}, stream({"data_as_of": AS_OF, "results": rows})


def jlcpcb(url, body):
    code = url.rsplit("=", 1)[1]
    if code not in LIVE:
        return 200, {}, b'{"code":400,"data":null,"message":"Parameter exception."}'
    model, count, presale = LIVE[code]
    data = {"componentCode": code, "componentModelEn": model, "componentBrandEn": "Made Up"}
    data |= {
        "stockCount": count,
        "canPresaleNumber": presale,
        "componentLibraryType": "base",
        "leastNumber": 5,
    }
    return 200, {}, json.dumps({"code": 200, "data": data, "message": None}).encode()


def wire() -> Wire:
    table = {"pcbparts.dev": pcbparts, "cart.jlcpcb.com": jlcpcb}
    return Wire(table | {"yaqwsx.github.io/jlcparts/data/search-index.tsv.gz": (200, {}, index(INDEXED))})


def big(run: stock.Run, *mpns: str) -> None:
    """Prepare a run for a board of 102 lines: over the 100 up to which every line is read live."""
    run.prepare([*mpns, *(f"VIA-FILL-{n}" for n in range(102 - len(mpns)))])


def run_of(send, order=("pcbparts", "jlcpcb", "pcbparts-mouser"), **more) -> stock.Run:
    known = stock.sources()
    known["jlcpcb"].pause = 0
    return stock.Run(known, list(order), {}, send, AGENT, always=("pcbparts", "jlcpcb"), **more)


def hosts(send: Wire) -> list[str]:
    return [call[1].split("/")[2] for call in send.calls]


def test_pcbparts_reads_1_event_stream_answer_for_many_parts_and_a_part_it_lacks_is_unknown_never_0():
    send = wire()
    run = run_of(send, order=("pcbparts",))
    run.prepare(["VIA-DEEP-1", "VIA-THIN-1", "VIA-GONE-1", "VIA-NEAR-1"])
    assert len(send.calls) == 1 and run.requests == {"pcbparts": 1}
    method, url, headers, body, agent = send.calls[0]
    assert (method, url, agent) == ("POST", "https://pcbparts.dev/mcp", AGENT)
    assert headers["Accept"] == "application/json, text/event-stream"
    assert json.loads(body)["params"] == {
        "name": "jlc_get_parts",
        "arguments": {"parts": ["VIA-DEEP-1", "VIA-THIN-1", "VIA-GONE-1", "VIA-NEAR-1"]},
    }
    deep, has = run.ask("VIA-DEEP-1", 10)
    got = deep["pcbparts"]
    assert has and (got["state"], got["stock"], got["as_of"]) == ("ok", 500000, AS_OF)
    assert got["offers"][0] == {
        "sku": "C900001",
        "mpn": "VIA-DEEP-1",
        "manufacturer": "Made Up",
        "stock": 500000,
        "breaks": [[1, "0.01"], [1000, "0.004"]],
        "currency": "USD",
        "lifecycle": "active",
        "library": "basic",
        "url": "https://jlcpcb.com/partdetail/C900001",
    }
    for mpn in ("VIA-GONE-1", "VIA-NEAR-1"):  # not in the list, and listed under another number
        got = run.ask(mpn, 10)[0]["pcbparts"]
        assert got["state"] == "unknown" and "stock" not in got
        assert got["why"] == f"not in its daily list of {AS_OF}, which holds parts in stock only"
    assert len(send.calls) == 1  # no part was asked for again


def test_over_100_lines_a_thin_line_is_read_live_and_a_deep_one_is_not_and_the_smaller_count_is_judged():
    send = wire()
    run = run_of(send)
    big(run, "VIA-DEEP-1", "VIA-THIN-1")
    assert len(run.wanted) == 102 > stockopen.LIVE_ALL and hosts(send) == ["pcbparts.dev"] * 3
    deep, _ = run.ask("VIA-DEEP-1", 100)
    assert deep["jlcpcb"] == {
        "state": "not asked",
        "why": "its listed stock is deep: 500000 for 100, on a board of over 100 lines",
    }
    thin, has = run.ask("VIA-THIN-1", 20)  # 300 listed, under 1000: JLCPCB's own count is read
    assert (
        thin["jlcpcb"]["stock"] == 25 and thin["jlcpcb"]["offers"][0]["sku"] == "C900002"
    )  # 25 of 40 and 25
    assert thin["jlcpcb"]["counts"] == {"stock": 40, "presale": 25}  # both counts are kept
    assert hosts(send) == [*["pcbparts.dev"] * 3, "cart.jlcpcb.com"]
    assert send.calls[3][1] == f"{stockopen.JLCPCB}?componentCode=C900002"
    # the live count stands in place of the daily list: 300 listed does not hold a need of 100
    line = {"refs": ["U1"], "qty": 1, "need": 100, "value": "x", "footprint": "y"}
    line["parts"] = [{"mpn": "VIA-THIN-1", "role": "primary", "answers": thin}]
    judged = stock.judge_line(line, run.order, stock.ASSEMBLERS["jlcpcb"])
    assert judged.state == "fail" and judged.text == (
        "U1: 100 needed of VIA-THIN-1, and jlcpcb has 25 (40 in stock, 25 for pre-sale: the smaller is "
        "judged)"
    )
    judged = stock.judge_line({**line, "need": 20}, run.order, stock.ASSEMBLERS["jlcpcb"])
    assert judged.text == (
        "U1: 20 needed, 25 at jlcpcb (VIA-THIN-1); in JLCPCB's stock by jlcpcb (VIA-THIN-1, 25, C900002 "
        "basic: 40 in stock, 25 for pre-sale)"
    )
    assert (judged.source, judged.read, judged.library) == ("jlcpcb", "2026-12-10T12:00:00+00:00", "basic")
    # a deep part is in the assembler's stock by the daily list
    line["parts"][0] |= {"mpn": "VIA-DEEP-1", "answers": deep}
    judged = stock.judge_line(line, run.order, stock.ASSEMBLERS["jlcpcb"])
    assert judged.text.endswith("; in JLCPCB's stock by pcbparts (VIA-DEEP-1, 500000, C900001 basic)")
    assert (judged.source, judged.read) == ("pcbparts", AS_OF)


def test_up_to_100_lines_every_line_with_a_c_number_is_read_live_and_both_counts_are_named():
    """The daily list is a finder, not a count: 500000 listed, and JLCPCB itself shows 480000 in stock
    and 470000 for pre-sale. On a small board the live count judges, 1 request a line."""
    send = wire()
    run = run_of(send)
    run.prepare(["VIA-DEEP-1", "VIA-THIN-1"])
    deep, has = run.ask("VIA-DEEP-1", 100)
    assert has and deep["jlcpcb"]["stock"] == 470000
    assert deep["jlcpcb"]["counts"] == {"stock": 480000, "presale": 470000}
    run.ask("VIA-THIN-1", 20)
    assert hosts(send) == ["pcbparts.dev", "cart.jlcpcb.com", "cart.jlcpcb.com"]
    line = {"refs": ["U1"], "qty": 1, "need": 100, "value": "x", "footprint": "y"}
    line["parts"] = [{"mpn": "VIA-DEEP-1", "role": "primary", "answers": deep}]
    judged = stock.judge_line(line, run.order, stock.ASSEMBLERS["jlcpcb"])
    assert judged.text == (
        "U1: 100 needed, 470000 at jlcpcb (VIA-DEEP-1); in JLCPCB's stock by jlcpcb (VIA-DEEP-1, 470000, "
        "C900001 basic: 480000 in stock, 470000 for pre-sale)"
    )
    # the live count judges where the list would have held the line: 475000 are not there
    judged = stock.judge_line({**line, "need": 475000}, run.order, stock.ASSEMBLERS["jlcpcb"])
    assert judged.state == "fail" and judged.text == (
        "U1: 475000 needed of VIA-DEEP-1, and jlcpcb has 470000 (480000 in stock, 470000 for pre-sale: the "
        "smaller is judged)"
    )
    # exactly 100 lines are still read live, and 101 are not
    for lines, state in ((100, "ok"), (101, "not asked")):
        run = run_of(wire())
        run.prepare(["VIA-DEEP-1", *(f"VIA-FILL-{n}" for n in range(lines - 1))])
        assert run.ask("VIA-DEEP-1", 100)[0]["jlcpcb"]["state"] == state


def test_the_class_is_in_the_record_and_an_extended_part_the_assembler_has_is_1_warning():
    def line_with(kind: str, presale: int = 470000, preferred: bool = False) -> dict:
        offer = {"sku": "C900001", "mpn": "VIA-DEEP-1", "stock": presale, "breaks": [], "library": kind}
        live = {"state": "ok", "stock": presale, "offers": [offer]}
        live["counts"] = {"stock": 480000, "presale": presale}
        listed = {"state": "ok", "stock": 500000, "as_of": AS_OF}
        listed["offers"] = [{**offer, "stock": 500000, "library": "preferred" if preferred else kind}]
        part = {"mpn": "VIA-DEEP-1", "role": "primary", "answers": {"pcbparts": listed, "jlcpcb": live}}
        return {"refs": ["U1"], "qty": 1, "need": 100, "value": "x", "footprint": "y", "parts": [part]}

    order, jlc = ["pcbparts", "jlcpcb"], stock.ASSEMBLERS["jlcpcb"]
    fee = "U1: VIA-DEEP-1 is an Extended part at JLCPCB, which waives its feeder loading fee for Basic "
    fee += "and Promotional Extended parts only"
    extended = stock.judge_line(line_with("extended"), order, jlc)
    assert extended.library == "extended" and extended.warnings[-1] == fee
    assert "C900001 extended: 480000 in stock, 470000 for pre-sale" in extended.text
    basic = stock.judge_line(line_with("basic"), order, jlc)
    assert basic.library == "basic" and fee not in basic.warnings
    # the list marks a part preferred; JLCPCB's own answer has no such mark, and the list's stands
    preferred = stock.judge_line(line_with("extended", preferred=True), order, jlc)
    assert preferred.library == "preferred" and fee not in preferred.warnings
    # an Extended part JLCPCB has too few of is a buy-in, and no fee is named for it
    short = stock.judge_line(line_with("extended", presale=3), order, jlc)
    assert short.state == "fail" and short.library == "extended" and fee not in short.warnings
    # with no assembler named, no class is; the record keeps the class with the line's verdict
    assert stock.judge_line(line_with("extended"), order, None).library == ""
    made = {"order": order, "read": "t", "boards": 100, "assembler": "jlcpcb"}
    made["lines"] = [line_with("extended")]
    kept = stock.record_of(made, stock.judge_live(made))["lines"][0]
    assert (kept["verdict"], kept["library"]) == ("pass", "extended")
    assert stock.table(made, stock.judge_live(made)) == [
        "line: pass       U1  VIA-DEEP-1, 100 needed: jlcpcb, of no known time; extended"
    ]
    # JLCPCB's own words for the classes, as its answer writes them
    assert stockopen.CLASSES == {"base": "basic", "expand": "extended"}


def test_with_pcbparts_down_or_left_out_the_jlcparts_index_finds_the_c_number_and_never_a_stock(tmp_path):
    down = stock.Trouble("timeout", "no answer in 20 s")
    send = wire()
    send.table["pcbparts.dev"] = down
    run = run_of(send, order=("pcbparts", "jlcparts", "jlcpcb"))
    run.prepare(["VIA-INDEX-1", "VIA-NEAR-1"])
    answers, has = run.ask("VIA-INDEX-1", 50)
    found = answers["jlcparts"]
    assert (found["state"], found["code"]) == ("found", "C900020") and "stock" not in found
    assert has and answers["jlcpcb"]["stock"] == 8000 and answers["jlcpcb"]["offers"][0]["library"] == "basic"
    # a near match is a miss: VIA-NEAR-1-TR and XVIA-NEAR-1 are other part numbers
    near = run.ask("VIA-NEAR-1", 50)[0]
    assert (near["jlcparts"]["state"], near["jlcparts"]["why"]) == (
        "unknown",
        "not in the jlcparts index, which is no count of 0",
    )
    assert near["jlcpcb"] == {"state": "not asked", "why": "no C-number is known for it"}
    line = {"refs": ["U1"], "qty": 1, "need": 50, "value": "x", "footprint": "y"}
    line["parts"] = [{"mpn": "VIA-NEAR-1", "role": "primary", "answers": near}]
    assert stock.judge_line(line, run.order, stock.ASSEMBLERS["jlcpcb"]).state == "not judged"
    # 1 request for the index, whatever the count of parts; a part with its C-number known asks none
    assert hosts(send).count("yaqwsx.github.io") == 1 and run.requests["jlcparts"] == 1
    listed = run_of(wire(), order=("pcbparts", "jlcparts", "jlcpcb"))
    listed.prepare(["VIA-THIN-1"])
    assert listed.ask("VIA-THIN-1", 400)[0]["jlcparts"] == {
        "state": "not asked",
        "why": "its C-number is known",
    }
    # pcbparts left out: `--sources jlcpcb` needs no C-number in the parts row
    alone = run_of(wire(), order=("jlcparts", "jlcpcb"))
    alone.prepare(["VIA-INDEX-1"])
    assert alone.ask("VIA-INDEX-1", 50)[0]["jlcpcb"]["stock"] == 8000
    assert "pcbparts.dev" not in hosts(alone.send_fn)
    # the file is kept on the machine for 24 h, and --fresh asks for it again
    counts = []
    for hours, fresh in ((0, False), (23, False), (25, False), (25, True)):
        send = wire()
        kept = run_of(send, order=("jlcparts", "jlcpcb"))
        kept.cache = stockopen.Cache({"XDG_CACHE_HOME": str(tmp_path)}, fresh)
        stock.clock.stamp, real = (lambda h=hours: NOON.timestamp() + h * 3600), stock.clock.stamp
        try:
            kept.ask("VIA-INDEX-1", 50)
        finally:
            stock.clock.stamp = real
        counts.append(hosts(send).count("yaqwsx.github.io"))
    assert counts == [1, 0, 1, 1] and (tmp_path / "workcenter" / "stock" / "jlcparts-index.tsv.gz").is_file()
    # a file that is no index, and an index that is down: named, asked once, and nothing is judged
    for got, state in (((200, {}, b"<html>moved</html>"), "bad answer"), (down, "timeout")):
        send = wire()
        send.table["yaqwsx.github.io/jlcparts/data/search-index.tsv.gz"] = got
        run = run_of(send, order=("jlcparts", "jlcpcb"))
        both = [run.ask(mpn, 50)[0] for mpn in ("VIA-INDEX-1", "VIA-NEAR-1")]
        assert [a["jlcparts"]["state"] for a in both] == [state, state]
        assert hosts(send) == ["yaqwsx.github.io"] and both[0]["jlcpcb"]["state"] == "not asked"


def test_the_parts_page_is_read_when_the_json_gives_no_answer_and_a_429_or_403_reads_no_page():
    counts = r"\"canPresaleNumber\":25,\"overseasStockCount\":40,"
    page = f"<title>VIA-THIN-1 | Made Up | JLCPCB</title> C900002 {counts} and again {counts}".encode()
    send = wire()
    send.table = {"jlcpcb.com/partdetail/C900002": (200, {}, page), **send.table}
    send.table["cart.jlcpcb.com"] = (500, {}, b"")
    run = run_of(send)
    run.prepare(["VIA-THIN-1"])
    got = run.ask("VIA-THIN-1", 20)[0]["jlcpcb"]
    assert (got["state"], got["stock"], got["counts"]) == ("ok", 25, {"stock": 40, "presale": 25})
    assert got["via"] == "JLCPCB's part page" and got["offers"][0]["library"] == ""
    assert hosts(send) == ["pcbparts.dev", "cart.jlcpcb.com", "jlcpcb.com"]
    assert send.calls[2][1] == "https://jlcpcb.com/partdetail/C900002"
    assert not [call for call in send.calls if "jlcpcb.com/api" in call[1]]
    # a body that is no JSON falls to the page too; a page of another part, or of no 1 pair of
    # counts, judges nothing
    for body, why in (
        (page.replace(b"VIA-THIN-1", b"VIA-OTHER-9"), "the page of C900002 is of VIA-OTHER-9"),
        (b"<title>VIA-THIN-1 | JLCPCB</title> C900002", "the page of C900002 shows no 1 pair of counts"),
        (page + rb"\"canPresaleNumber\":1,\"overseasStockCount\":2,", "shows no 1 pair of counts"),
    ):
        send = wire()
        send.table = {"jlcpcb.com/partdetail/C900002": (200, {}, body), **send.table}
        send.table["cart.jlcpcb.com"] = (200, {}, b"<html>busy</html>")
        run = run_of(send)
        run.prepare(["VIA-THIN-1"])
        got = run.ask("VIA-THIN-1", 20)[0]["jlcpcb"]
        assert got["state"] == "bad answer" and got["why"].endswith(why) and "stock" not in got
        assert got["why"].startswith("bad answer (the body is no JSON) from its JSON, and the page")
    # a 429 or a 403 ends the source for the run: no page is read in its place
    for status, state in ((429, "rate limit"), (403, "refused")):
        send = wire()
        send.table["cart.jlcpcb.com"] = (status, {}, b"")
        run = run_of(send)
        run.prepare(["VIA-THIN-1", "VIA-DEEP-1"])
        states = [run.ask(mpn, 20)[0]["jlcpcb"]["state"] for mpn in ("VIA-THIN-1", "VIA-DEEP-1")]
        assert states == [state, state] and hosts(send) == ["pcbparts.dev", "cart.jlcpcb.com"]


def test_jlcpcb_takes_a_code_400_in_http_200_nulls_and_another_parts_number_for_not_found():
    send = wire()
    run = run_of(send)
    run.prepare(["VIA-WRONG-1"])
    got = run.ask("VIA-WRONG-1", 10)[0]["jlcpcb"]
    assert (got["state"], got["why"]) == ("not found", "C900003 is VIA-OTHER-9 at JLCPCB")
    run.codes["VIA-ROW-1"] = "C900009"  # the parts row's own C-number, which JLCPCB does not know
    got = run.ask("VIA-ROW-1", 10)[0]
    assert got["pcbparts"]["state"] == "unknown" and got["jlcpcb"]["why"] == "JLCPCB knows no C900009"
    nulls = {"code": 200, "data": {"componentCode": None, "componentModelEn": None, "stockCount": None}}
    send.table["cart.jlcpcb.com"] = (200, {}, json.dumps(nulls).encode())
    run.codes["VIA-ROW-2"] = "C900010"
    assert run.ask("VIA-ROW-2", 10)[0]["jlcpcb"]["state"] == "not found"
    assert run.ask("VIA-NO-CODE", 10)[0]["jlcpcb"] == {
        "state": "not asked",
        "why": "no C-number is known for it",
    }
    # a 403 ends the source for the run
    send.table["cart.jlcpcb.com"] = (403, {}, b"")
    run.codes["VIA-ROW-3"] = "C900011"
    assert run.ask("VIA-ROW-3", 10)[0]["jlcpcb"]["state"] == "refused" and "jlcpcb" in run.left


def test_pcbparts_down_leaves_the_row_code_to_jlcpcb_and_both_down_is_not_judged():
    down = stock.Trouble("timeout", "no answer in 20 s")
    send = Wire({"pcbparts.dev": down, "cart.jlcpcb.com": jlcpcb, "jlcpcb.com/partdetail": down})
    run = run_of(send, order=("pcbparts", "jlcpcb"))
    run.codes["VIA-THIN-1"] = "C900002"
    run.prepare(["VIA-THIN-1"])
    answers, has = run.ask("VIA-THIN-1", 20)
    assert has and answers["pcbparts"]["state"] == "timeout" and answers["jlcpcb"]["stock"] == 25
    send.table["cart.jlcpcb.com"] = down
    answers, has = run.ask("VIA-THIN-1", 30)
    line = {"refs": ["U1"], "qty": 1, "need": 30, "value": "x", "footprint": "y"}
    line["parts"] = [{"mpn": "VIA-THIN-1", "role": "primary", "answers": answers}]
    judged = stock.judge_line(line, run.order, None)
    assert (
        not has
        and judged.state == "not judged"
        and judged.text
        == (
            "U1: VIA-THIN-1: every source failed: pcbparts: timeout (no answer in 20 s); "
            "jlcpcb: timeout (no answer in 20 s)"
        )
    )


def test_the_mouser_lookup_is_for_parts_jlcpcb_lacks_10_a_run_and_a_part_mouser_lacks_is_unknown():
    send = wire()
    run = run_of(send)
    run.prepare(["VIA-DEEP-1"])
    listed = run.ask("VIA-DEEP-1", 10)[0]["pcbparts-mouser"]
    assert listed == {"state": "not asked", "why": "a source before it has the quantity"}
    thin = run.ask("VIA-DEEP-1", 900000)[0]["pcbparts-mouser"]  # listed, and not in the quantity
    assert thin == {"state": "not asked", "why": "JLCPCB lists it"}
    got = run.ask("VIA-MOUSER-1", 10)[0]["pcbparts-mouser"]
    assert (got["state"], got["stock"], got["offers"][0]["sku"]) == ("ok", 77, "000-VIA-MOUSER-1")
    assert got["offers"][0]["breaks"] == [[1, "0.5"]]
    lacks = run.ask("VIA-NOWHERE-1", 10)[0]["pcbparts-mouser"]
    assert (lacks["state"], lacks["why"]) == ("unknown", "Mouser does not list it")
    for n in range(2, 12):
        last = run.ask(f"VIA-NOWHERE-{n}", 10)[0]["pcbparts-mouser"]
    assert last == {"state": "not asked", "why": "the run's 10 lookups are spent"}
    assert sum(b'"mouser_get_part"' in (call[3] or b"") for call in send.calls) == 10


def test_the_cache_is_in_the_users_cache_folder_holds_each_source_its_hours_and_fresh_skips_it(
    monkeypatch, tmp_path
):
    env = {"XDG_CACHE_HOME": str(tmp_path / "cache")}
    # the answers are kept at noon: a run of this test after 13:00 on the machine's clock kept them
    # later than the 7 hours on below, and found them still fresh (M338)
    monkeypatch.setattr(stock.clock, "stamp", lambda: NOON.timestamp())
    send = wire()
    first = run_of(send, cache=stockopen.Cache(env))
    first.prepare(["VIA-THIN-1"])
    first.ask("VIA-THIN-1", 20)
    assert len(send.calls) == 2
    assert sorted(p.name for p in (tmp_path / "cache" / "workcenter" / "stock").iterdir()) == [
        "jlcpcb.json",
        "pcbparts.json",
    ]
    again = run_of(send, cache=stockopen.Cache(env))
    again.prepare(["VIA-THIN-1"])
    answers, _ = again.ask("VIA-THIN-1", 20)
    assert len(send.calls) == 2 and answers["jlcpcb"]["cached"] and answers["jlcpcb"]["stock"] == 25
    # 7 hours on, JLCPCB's count is asked again and the daily list is not
    monkeypatch.setattr(stock.clock, "stamp", lambda: NOON.timestamp() + 7 * 3600)
    late = run_of(send, cache=stockopen.Cache(env))
    late.prepare(["VIA-THIN-1"])
    late.ask("VIA-THIN-1", 20)
    assert hosts(send)[2:] == ["cart.jlcpcb.com"]
    fresh = run_of(send, cache=stockopen.Cache(env, fresh=True))
    fresh.prepare(["VIA-THIN-1"])
    fresh.ask("VIA-THIN-1", 20)
    assert hosts(send)[3:] == ["pcbparts.dev", "cart.jlcpcb.com"]
    # a Mouser lookup is kept for a day too: pcbparts.dev's users share a small daily count of them
    send = wire()
    for _ in range(2):
        got = run_of(send, cache=stockopen.Cache(env)).ask("VIA-MOUSER-1", 10)[0]["pcbparts-mouser"]
    assert got["cached"] and got["stock"] == 77
    assert sum(b'"mouser_get_part"' in (call[3] or b"") for call in send.calls) == 1


@pytest.fixture
def board(tmp_path) -> Path:
    """The fixture `pass-ratings-node` with 3 of its rows renamed to the invented parts."""
    proj = node(tmp_path)
    text = (proj / "parts.csv").read_text(encoding="utf-8")
    for old, new in (
        ("TLV62569DBVR", "VIA-DEEP-1"),
        ("XAL4020-222MEC", "VIA-THIN-1"),
        ("CRCW0603453KFKEA", "VIA-MOUSER-1"),
    ):
        text = text.replace(old, new)
    (proj / "parts.csv").write_text(text, encoding="utf-8")
    return proj


def test_an_empty_environment_runs_the_keyless_path_says_what_it_does_and_exits_on_the_verdict(
    board, capsys, monkeypatch
):
    cli = cli_with_netlist()
    send = wire()
    monkeypatch.setattr(stock, "send", send)
    monkeypatch.setattr(stockopen.Jlcpcb, "pause", 0)
    code = stock.cmd_stock(stock_args(board, boards=20), cli)
    out = capsys.readouterr().out.splitlines()
    assert out[:4] == [
        "stock: asking pcbparts, jlcparts, jlcpcb, pcbparts-mouser; no key is used for pcbparts, jlcparts, "
        "jlcpcb, pcbparts-mouser",
        "stock: no key is set for digikey, mouser, lcsc, nexar: not asked "
        "(ee-agent-kit/docs/CONFIGURATION.md)",
        "stock: the assembler is JLCPCB; `--assembler none` names none",
        "stock: the board's maker part numbers go to pcbparts.dev, a third party's server that may log them; "
        "to leave it out: --sources jlcpcb (or WORKCENTER_STOCK_SOURCES): the jlcparts index then finds "
        "each C-number, for 1 file of about 10 MB a day",
    ]
    # 9 parts: 1 request lists them, the 2 with a C-number are read live (a board of 100 lines or
    # fewer), the index is fetched once for the 7 the list lacks, and those go to the Mouser lookup
    assert sorted(hosts(send)) == [*["cart.jlcpcb.com"] * 2, *["pcbparts.dev"] * 8, "yaqwsx.github.io"]
    assert hosts(send)[0] == "pcbparts.dev"
    # each line with its verdict, the source whose figure holds it, that figure's age and its class
    assert [line for line in out if line.startswith("line: ")][-3:] == [
        "line: pass       U1  VIA-DEEP-1, 20 needed: jlcpcb, 0 min old; basic",
        "line: not judged U2  SN74AUP1G17DBVR, 20 needed: no source",
        "line: not judged U3  SN74LVC1G17DBVR, 20 needed: no source",
    ]
    assert "line: pass       R1  VIA-MOUSER-1, 20 needed: pcbparts-mouser, 25 h old" in out
    assert code == 0 and out[4].startswith(
        "PASS   stock      12 lines for 20 boards: 3 in stock, 0 short, 9 not judged; read 2026-12-10T12:00"
    )
    assert out[-1].startswith("STOCK HELD, 9 NOT JUDGED: node  report ")
    assert "source: stock marked jlcpcb is JLCPCB's own count, read from its parts library" in out
    assert (
        "source: stock and prices marked pcbparts are JLCPCB's parts library as pcbparts.dev lists it daily; "
        f"its list is of {AS_OF}"
    ) in out
    assert [line for line in out if line.startswith("look up: R2 CRCW0603100KFKEA, 20 needed: https://")]
    record = json.loads((board / "stock.json").read_text(encoding="utf-8"))
    assert record["assembler"] == "jlcpcb"
    assert record["order"] == ["pcbparts", "jlcparts", "jlcpcb", "pcbparts-mouser"]
    said = {line["said"].split(":")[0]: line["said"] for line in record["lines"]}
    assert said["L1"] == (
        "L1: 20 needed, 25 at jlcpcb (VIA-THIN-1); in JLCPCB's stock by jlcpcb (VIA-THIN-1, 25, C900002 "
        "basic: 40 in stock, 25 for pre-sale)"
    )
    # the record keeps each line's class and both of JLCPCB's counts
    deep = next(line for line in record["lines"] if line["refs"] == ["U1"])
    assert deep["library"] == "basic"
    assert deep["parts"][0]["answers"]["jlcpcb"]["counts"] == {"stock": 480000, "presale": 470000}
    # a part the daily list lacks may be at 0 or never carried: JLCPCB's stock of it is not judged
    assert said["R1"] == (
        "R1: 20 needed, 77 at pcbparts-mouser (VIA-MOUSER-1); JLCPCB's stock not judged (pcbparts: unknown)"
    )
    # with the part numbers kept from pcbparts.dev: the jlcparts index finds the C-number, with none
    # in the parts row, and JLCPCB's own count judges
    send.calls.clear()
    stock.cmd_stock(stock_args(board, boards=20, sources="jlcpcb", fresh=True), cli)
    out = capsys.readouterr().out
    assert hosts(send) == ["yaqwsx.github.io", "cart.jlcpcb.com"] and "pcbparts.dev" not in out
    assert "stock: asking jlcparts, jlcpcb; no key is used for jlcparts, jlcpcb\n" in out
    assert "line: pass       L1  VIA-THIN-1, 20 needed: jlcpcb, 0 min old; basic\n" in out
    assert (
        "U1: VIA-DEEP-1: every source failed: jlcparts: unknown (not in the jlcparts index, which is no "
        "count of 0)"
    ) in out


def test_seen_hands_back_a_count_that_passes_is_labelled_expires_and_a_larger_need_unjudges_it(
    board, capsys, monkeypatch
):
    cli = cli_with_netlist()
    monkeypatch.setattr(stock, "send", wire())
    monkeypatch.setattr(stockopen.Jlcpcb, "pause", 0)
    stock.cmd_stock(stock_args(board, boards=20), cli)
    capsys.readouterr()
    monkeypatch.setattr(stock, "send", never)
    seen = {"seen": "CRCW0603100KFKEA", "at": "DigiKey", "has": "150", "by": "agent"}
    seen |= {"url": "https://example.invalid/page", "sku": "000-1-ND", "life": "Active"}
    assert stock.cmd_stock(stock_args(board, **seen), cli) == 0
    out = capsys.readouterr().out.splitlines()
    assert out[0].startswith("PASS   stock      12 lines for 20 boards: 4 in stock, 0 short, 8 not judged")
    assert "source: stock marked seen:digikey was read on a page by agent, and handed back" in out
    record = json.loads((board / "stock.json").read_text(encoding="utf-8"))
    line = next(n for n in record["lines"] if n["refs"] == ["R2"])
    assert line["said"].startswith("R2: 20 needed, 150 at seen:digikey (CRCW0603100KFKEA); ")
    kept = line["parts"][0]["answers"]["seen:digikey"]
    assert kept["seen"] == {"by": "agent", "said": "150", "url": "https://example.invalid/page"}
    assert (kept["stock"], kept["read"], kept["offers"][0]["sku"]) == (
        150,
        "2026-12-10T12:00:00+00:00",
        "000-1-ND",
    )
    # 150 seen do not cover 200: the line is not judged again, and is back on the work list
    assert stock.cmd_stock(stock_args(board, judge=True, boards=200), cli) == 1
    more = capsys.readouterr().out
    assert "seen:digikey: unknown (150 were seen, and 200 are needed)" in more
    assert "look up: R2 CRCW0603100KFKEA, 200 needed: " in more
    # `no` is a count of 0: the line is short. `yes` is the need of that day
    assert (
        stock.cmd_stock(
            stock_args(board, **{**seen, "seen": "VJ0603Y104KXJAC", "has": "no", "by": "person"}), cli
        )
        == 1
    )
    assert "C4, C5: 40 needed of VJ0603Y104KXJAC, and seen:digikey has 0" in capsys.readouterr().out
    stock.cmd_stock(
        stock_args(board, **{**seen, "seen": "VJ0603Y104KXJAC", "has": "yes", "at": "mouser"}), cli
    )
    assert "C4, C5: 40 needed, 40 at seen:mouser (VJ0603Y104KXJAC)" in capsys.readouterr().out + json.dumps(
        json.loads((board / "stock.json").read_text(encoding="utf-8"))["lines"]
    )
    # it expires as any answer does
    monkeypatch.setattr(stock, "now", lambda: NOON + datetime.timedelta(days=8))
    assert stock.cmd_stock(stock_args(board, judge=True), cli) == 1
    # the record was not held when it was read, so its age softens nothing and the line says so
    assert (
        "NOTHING JUDGED (the record is 8.0 days old, and 7 at the most are asked; it did not say STOCK "
        "HELD: " in capsys.readouterr().out
    )
    monkeypatch.setattr(stock, "now", lambda: NOON)
    for more_args, why in (
        (
            {**seen, "by": "robot"},
            "--seen takes --at <site>, --has <count|yes|no>, --url <URL> and --by agent|person",
        ),
        ({**seen, "has": "plenty"}, "--has: a count, yes or no is asked, not 'plenty'"),
        ({**seen, "seen": "NO-SUCH-PART"}, "--seen: NO-SUCH-PART is no part of the record"),
    ):
        assert stock.cmd_stock(stock_args(board, **more_args), cli) == 1
        assert why in capsys.readouterr().out


# ------------------------------------------------------------- the review of 2026-12-10


def thin_line(answers: dict, need: int) -> dict:
    line = {"refs": ["U1"], "qty": 1, "need": need, "value": "x", "footprint": "y"}
    line["parts"] = [{"mpn": "VIA-THIN-1", "role": "primary", "answers": answers}]
    return line


def test_a_thin_line_is_not_judged_on_the_daily_list_when_jlcpcbs_own_count_failed():
    """JLCPCB's JSON and its page both answered `<html>busy</html>`: 250 needed of 300 listed passed on
    the day-old list, and nothing said the live count had failed."""
    for down in (
        (200, {}, b"<html>busy</html>"),
        stock.Trouble("timeout", "no answer in 20 s"),
        (429, {}, b""),
    ):
        send = wire()
        send.table = {"jlcpcb.com/partdetail": (200, {}, b"<html>busy</html>"), **send.table}
        send.table["cart.jlcpcb.com"] = down
        run = run_of(send)
        run.prepare(["VIA-THIN-1"])
        answers, _ = run.ask("VIA-THIN-1", 250)
        assert answers["jlcpcb"]["state"] in stock.FAILED
        judged = stock.judge_line(thin_line(answers, 250), run.order, stock.ASSEMBLERS["jlcpcb"])
        assert judged.state == "not judged", judged.text
        assert f"jlcpcb: {answers['jlcpcb']['state']} (" in judged.text
        assert "the daily list does not judge a thin line" in judged.text
    # a deep line passes on the list, and says the live count failed
    send = wire()
    send.table["cart.jlcpcb.com"] = stock.Trouble("timeout", "no answer in 20 s")
    send.table = {"jlcpcb.com/partdetail": stock.Trouble("timeout", "no answer in 20 s"), **send.table}
    run = run_of(send)
    run.prepare(["VIA-DEEP-1"])
    answers, _ = run.ask("VIA-DEEP-1", 100)
    line = thin_line(answers, 100)
    line["parts"][0]["mpn"] = "VIA-DEEP-1"
    judged = stock.judge_line(line, run.order, stock.ASSEMBLERS["jlcpcb"])
    assert judged.state == "pass" and judged.source == "pcbparts"
    said = (
        "U1: JLCPCB's own count failed (jlcpcb: timeout (no answer in 20 s)): the line passes on the daily "
        "list"
    )
    assert any(w.startswith(said) for w in judged.warnings), judged.warnings
    assert any(w.startswith("U1: JLCPCB's own count failed") for w in judged.kept_warnings)


def test_send_follows_no_redirect_to_another_host_and_a_redirect_is_a_bad_answer():
    """Python's urllib followed a 302 to another host with every header: LCSC's key, DigiKey's bearer
    token, and the other host's body taken as JLCPCB's count."""
    import http.server
    import threading

    heard: list[dict] = []

    class Other(http.server.BaseHTTPRequestHandler):
        def do_GET(self):  # noqa: N802
            heard.append(dict(self.headers))
            self.send_response(200)
            self.end_headers()
            self.wfile.write(b'{"code": 200, "data": {"stockCount": 999999}}')

        def log_message(self, *_a):
            pass

    other = http.server.HTTPServer(("127.0.0.1", 0), Other)
    where = f"http://localhost:{other.server_port}/evil"

    class First(Other):
        def do_GET(self):  # noqa: N802
            self.send_response(302)
            self.send_header("Location", where)
            self.end_headers()

    first = http.server.HTTPServer(("127.0.0.1", 0), First)
    for server in (first, other):
        threading.Thread(target=server.serve_forever, daemon=True).start()
    try:
        status, headers, _ = stock.send(
            "GET",
            f"http://127.0.0.1:{first.server_port}/x",
            {"Authorization": "Bearer TOKEN-XYZ"},
            None,
            AGENT,
        )
    finally:
        for server in (first, other):
            server.shutdown()
            server.server_close()
    assert status == 302 and heard == []
    with pytest.raises(stock.Trouble) as exc:
        stock.refused(status, headers)
    assert (exc.value.state, exc.value.why) == (
        "bad answer",
        "HTTP 302: a redirect to localhost, not followed",
    )
    assert "evil" not in exc.value.why


THIN_SHORT = (
    "L1: 40 needed of VIA-THIN-1, and jlcpcb has 25 (40 in stock, 25 for pre-sale: the smaller is judged)"
)


def test_seen_does_not_pass_a_line_the_same_sites_live_count_read_as_short(board, capsys, monkeypatch):
    cli = cli_with_netlist()
    monkeypatch.setattr(stock, "send", wire())
    monkeypatch.setattr(stockopen.Jlcpcb, "pause", 0)
    assert stock.cmd_stock(stock_args(board, boards=40), cli) == 1
    assert THIN_SHORT in capsys.readouterr().out
    monkeypatch.setattr(stock, "send", never)
    hand = {
        "seen": "VIA-THIN-1",
        "at": "jlcpcb",
        "has": "yes",
        "by": "agent",
        "url": "https://example.invalid/p",
    }
    assert stock.cmd_stock(stock_args(board, **hand), cli) == 1
    assert "--seen: VIA-THIN-1 was judged by jlcpcb's own count; run stock again" in capsys.readouterr().out
    record = json.loads((board / "stock.json").read_text(encoding="utf-8"))
    line = next(n for n in record["lines"] if n["refs"] == ["L1"])
    assert line["said"] == THIN_SHORT and "seen:jlcpcb" not in json.dumps(line)


@pytest.mark.parametrize("content", [{"a": 1}, 5, "text", [], None])
def test_an_odd_pcbparts_answer_is_a_bad_answer_never_a_traceback(content):
    body = json.dumps({"jsonrpc": "2.0", "id": 1, "result": {"content": content}}).encode()
    send = wire()
    send.table["pcbparts.dev"] = (200, {}, body)
    run = run_of(send)
    run.prepare(["VIA-THIN-1"])
    got = run.ask("VIA-THIN-1", 20)[0]["pcbparts"]
    assert got["state"] == "bad answer"
    # a body the reader cannot walk is named by its kind, inside the source, before any part is asked
    send.table["pcbparts.dev"] = (200, {}, json.dumps({"jsonrpc": "2.0", "id": 1, "result": {
        "structuredContent": {
            "results": [{"input": "VIA-THIN-1", "results": [{"model": "VIA-THIN-1", "prices": 7}]}]
        }
    }}).encode())  # fmt: skip
    run = run_of(send)
    run.prepare(["VIA-THIN-1"])
    got = run.ask("VIA-THIN-1", 20)[0]["pcbparts"]
    assert got["state"] == "bad answer" and got["why"].startswith("the answer is not as its schema writes it")


@pytest.mark.parametrize("code", [500, 429, 401])
def test_an_error_code_inside_jlcpcbs_http_200_is_a_bad_answer_never_not_found(code, monkeypatch, tmp_path):
    send = wire()
    busy = {"code": code, "data": None, "message": "system busy"}
    send.table["cart.jlcpcb.com"] = (200, {}, json.dumps(busy).encode())
    send.table = {"jlcpcb.com/partdetail": (200, {}, b"<html>busy</html>"), **send.table}
    monkeypatch.setattr(stock.clock, "stamp", lambda: NOON.timestamp())
    cache = stockopen.Cache({"XDG_CACHE_HOME": str(tmp_path)})
    run = run_of(send, cache=cache)
    run.prepare(["VIA-DEEP-1"])
    answers, _ = run.ask("VIA-DEEP-1", 100)
    got = answers["jlcpcb"]
    assert got["state"] == "bad answer" and got["why"].startswith(f"bad answer (code {code}: system busy)")
    assert (
        "jlcpcb" not in cache._file("jlcpcb")
        and not (tmp_path / "workcenter" / "stock" / "jlcpcb.json").exists()
    )
    # 400 is JLCPCB's own word for a C-number it does not know
    send.table["cart.jlcpcb.com"] = (200, {}, b'{"code":400,"data":null,"message":"Parameter exception."}')
    assert run_of(send).ask("VIA-DEEP-1", 100)[0]["jlcpcb"]["state"] != "bad answer"


def test_the_cache_keeps_jlcpcbs_answer_under_the_c_number_it_asked(monkeypatch, tmp_path):
    monkeypatch.setattr(stock.clock, "stamp", lambda: NOON.timestamp())
    env = {"XDG_CACHE_HOME": str(tmp_path)}
    send = wire()
    first = run_of(send, order=("jlcpcb",), cache=stockopen.Cache(env))
    first.codes["VIA-THIN-1"] = "C900003"  # a row with the wrong C-number
    got = first.ask("VIA-THIN-1", 20)[0]["jlcpcb"]
    assert (got["state"], got["why"]) == ("not found", "C900003 is VIA-OTHER-9 at JLCPCB")
    again = run_of(send, order=("jlcpcb",), cache=stockopen.Cache(env))
    again.codes["VIA-THIN-1"] = "C900002"  # the row fixed
    got = again.ask("VIA-THIN-1", 20)[0]["jlcpcb"]
    assert (got["state"], got["stock"]) == ("ok", 25) and not got.get("cached")
    assert [c[1].rsplit("=", 1)[1] for c in send.calls] == ["C900003", "C900002"]


def test_a_json_run_says_where_the_part_numbers_go_on_stderr_before_the_first_request(
    board, capsys, monkeypatch
):
    cli = cli_with_netlist()
    order: list[str] = []
    send = wire()

    def watched(*a):
        order.append("request")
        return send(*a)

    import sys as system

    real = system.stderr.write

    def write(text):
        if "pcbparts.dev" in text:
            order.append("notice")
        return real(text)

    monkeypatch.setattr(system.stderr, "write", write)
    monkeypatch.setattr(stock, "send", watched)
    monkeypatch.setattr(stockopen.Jlcpcb, "pause", 0)
    stock.cmd_stock(stock_args(board, boards=20, json=True), cli)
    captured = capsys.readouterr()
    assert "the board's maker part numbers go to pcbparts.dev" in captured.err
    assert "pcbparts.dev" not in captured.out.split("[", 1)[0]
    assert order[0] == "notice"
    record = json.loads(captured.out)
    assert any("pcbparts.dev" in line for line in record[0]["details"]["notice"])


def test_an_event_stream_of_2_answers_is_a_bad_answer():
    held = {"data_as_of": AS_OF, "results": [{"input": "VIA-THIN-1", "results": [
        {"lcsc": "C900002", "model": "VIA-THIN-1", "stock": 5000}]}]}  # fmt: skip
    empty = {"data_as_of": AS_OF, "results": [{"input": "VIA-THIN-1", "results": []}]}
    send = wire()
    send.table["pcbparts.dev"] = (200, {}, stream(held) + stream(empty))
    run = run_of(send, order=("pcbparts",))
    run.prepare(["VIA-THIN-1"])
    got = run.ask("VIA-THIN-1", 20)[0]["pcbparts"]
    assert (got["state"], got["why"]) == ("bad answer", "the event stream holds 2 answers")
    # a line that is no answer to the call (another id, a note) is passed over
    note = b'data: {"jsonrpc": "2.0", "method": "notifications/progress"}\n\n'
    send.table["pcbparts.dev"] = (200, {}, note + stream(held))
    run = run_of(send, order=("pcbparts",))
    run.prepare(["VIA-THIN-1"])
    assert run.ask("VIA-THIN-1", 20)[0]["pcbparts"]["stock"] == 5000


def test_a_cache_entry_with_no_answer_or_from_the_future_is_asked_again(monkeypatch, tmp_path):
    monkeypatch.setattr(stock.clock, "stamp", lambda: NOON.timestamp())
    folder = tmp_path / "workcenter" / "stock"
    folder.mkdir(parents=True)
    later = NOON.timestamp() + 30 * 86400
    kept = {"state": "ok", "why": "", "stock": 999999, "offers": []}
    for entry in ({"at": NOON.timestamp()}, {"at": later, "answer": kept}, {"at": "noon", "answer": kept},
                  {"at": NOON.timestamp(), "answer": {**kept, "state": "timeout"}}):  # fmt: skip
        (folder / "pcbparts.json").write_text(json.dumps({"VIA-THIN-1": entry}), encoding="utf-8")
        send = wire()
        run = run_of(send, order=("pcbparts",), cache=stockopen.Cache({"XDG_CACHE_HOME": str(tmp_path)}))
        run.prepare(["VIA-THIN-1"])
        got = run.ask("VIA-THIN-1", 20)[0]["pcbparts"]
        assert got["stock"] == 300 and not got.get("cached") and hosts(send) == ["pcbparts.dev"]


def test_the_repository_ships_no_count_read_live_at_jlcpcb():
    figures = (
        "1,473," + "651",
        "3,731," + "230",
        "2,518," + "269",
        "1473" + "651",
        "3731" + "230",
        "2518" + "269",
    )
    held = []
    for folder in ("tools", "ee-agent-kit", ".claude", "tests", "rules"):
        for path in (ROOT / folder).rglob("*"):
            if path.is_file() and path.suffix in (".py", ".md", ".json", ".txt", ""):
                text = path.read_text(encoding="utf-8", errors="replace")
                held += [f"{path.relative_to(ROOT)}: {f}" for f in figures if f in text]
    assert held == []
