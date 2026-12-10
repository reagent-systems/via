"""The sources of `workcenter stock` that need no key (tools/stockopen.py), the machine's cache, and
`--seen`, the hand-back of what a person or an agent read on a page.

No test reaches the network. Every part number, C-number and body here is invented: the bodies have
the shapes pcbparts.dev and JLCPCB's parts library answered with on 2026-12-10, and none of their
numbers. The netlist is the recorded one of the fixture `pass-ratings-node`.
"""

from __future__ import annotations

import datetime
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
LIVE = {"C900002": ("VIA-THIN-1", 40, 25), "C900003": ("VIA-OTHER-9", 7000, 7000)}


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
    return Wire({"pcbparts.dev": pcbparts, "cart.jlcpcb.com": jlcpcb})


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


def test_a_thin_line_is_read_live_and_a_deep_one_is_not_and_the_smaller_count_is_judged():
    send = wire()
    run = run_of(send)
    run.prepare(["VIA-DEEP-1", "VIA-THIN-1"])
    deep, _ = run.ask("VIA-DEEP-1", 100)
    assert deep["jlcpcb"] == {"state": "not asked", "why": "its listed stock is deep: 500000 for 100"}
    thin, has = run.ask("VIA-THIN-1", 20)  # 300 listed, under 1000: JLCPCB's own count is read
    assert (
        thin["jlcpcb"]["stock"] == 25 and thin["jlcpcb"]["offers"][0]["sku"] == "C900002"
    )  # 25 of 40 and 25
    assert hosts(send) == ["pcbparts.dev", "cart.jlcpcb.com"]
    assert send.calls[1][1] == f"{stockopen.JLCPCB}?componentCode=C900002"
    # the live count stands in place of the daily list: 300 listed does not hold a need of 100
    line = {"refs": ["U1"], "qty": 1, "need": 100, "value": "x", "footprint": "y"}
    line["parts"] = [{"mpn": "VIA-THIN-1", "role": "primary", "answers": thin}]
    judged = stock.judge_line(line, run.order, stock.ASSEMBLERS["jlcpcb"])
    assert judged.state == "fail" and judged.text == "U1: 100 needed of VIA-THIN-1, and jlcpcb has 25"
    judged = stock.judge_line({**line, "need": 20}, run.order, stock.ASSEMBLERS["jlcpcb"])
    assert (
        judged.text
        == "U1: 20 needed, 25 at jlcpcb (VIA-THIN-1); in JLCPCB's stock by jlcpcb (VIA-THIN-1, 25)"
    )
    # a deep part is in the assembler's stock by the daily list
    line["parts"][0] |= {"mpn": "VIA-DEEP-1", "answers": deep}
    judged = stock.judge_line(line, run.order, stock.ASSEMBLERS["jlcpcb"])
    assert judged.text.endswith("; in JLCPCB's stock by pcbparts (VIA-DEEP-1, 500000)")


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
    send = Wire({"pcbparts.dev": down, "cart.jlcpcb.com": jlcpcb})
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
        "stock: asking pcbparts, jlcpcb, pcbparts-mouser; no key is used for pcbparts, jlcpcb, "
        "pcbparts-mouser",
        "stock: no key is set for digikey, mouser, lcsc, nexar: not asked "
        "(ee-agent-kit/docs/CONFIGURATION.md)",
        "stock: the assembler is JLCPCB; `--assembler none` names none",
        "stock: the board's maker part numbers go to pcbparts.dev, a third party's server that may log them; "
        "to leave it out: --sources jlcpcb (or WORKCENTER_STOCK_SOURCES), with each C-number in the parts "
        "row's SKU",
    ]
    # 9 parts: 1 request lists them, the thin one is read live, the 7 JLCPCB lacks go to the Mouser lookup
    assert (
        sorted(hosts(send)) == ["cart.jlcpcb.com", *["pcbparts.dev"] * 8] and hosts(send)[0] == "pcbparts.dev"
    )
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
    assert record["assembler"] == "jlcpcb" and record["order"] == ["pcbparts", "jlcpcb", "pcbparts-mouser"]
    said = {line["said"].split(":")[0]: line["said"] for line in record["lines"]}
    assert (
        said["L1"] == "L1: 20 needed, 25 at jlcpcb (VIA-THIN-1); in JLCPCB's stock by jlcpcb (VIA-THIN-1, 25)"
    )
    # a part the daily list lacks may be at 0 or never carried: JLCPCB's stock of it is not judged
    assert said["R1"] == (
        "R1: 20 needed, 77 at pcbparts-mouser (VIA-MOUSER-1); JLCPCB's stock not judged (pcbparts: unknown)"
    )
    # with the part numbers kept from pcbparts.dev: only JLCPCB, by each row's own C-number
    send.calls.clear()
    stock.cmd_stock(stock_args(board, boards=20, sources="jlcpcb", fresh=True), cli)
    out = capsys.readouterr().out
    assert hosts(send) == [] and "pcbparts.dev" not in out
    assert "L1: VIA-THIN-1: every source failed: none was asked" in out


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
    assert (
        "NOTHING JUDGED (the record is 8.0 days old, and 7 at the most are asked)" in capsys.readouterr().out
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
