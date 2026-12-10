"""`workcenter stock`: each parts line against the suppliers' stock, read into a snapshot and judged.

No test here reaches the network or starts an engine. A source is asked through a `send` the test
hands in, which answers from tests/samples/stock: files written by hand to each source's published
schema (their README says where each was read), since Via had no key when they were written. kicad-cli's
netlist is the recorded one of the fixture `pass-ratings-node` (tests/samples/ratings). The clock a
snapshot's age is judged at is set by the test.
"""

from __future__ import annotations

import argparse
import datetime
import hashlib
import importlib.machinery
import json
import shutil
import sys
import types
import urllib.error
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
CLI = ROOT / "tools" / "workcenter"
BOARDS = ROOT / "tests" / "boards"
SAMPLES = ROOT / "tests" / "samples" / "stock"
NETLIST = ROOT / "tests" / "samples" / "ratings" / "pass-ratings-node.xml"
sys.path.insert(0, str(ROOT / "tools"))
import stock  # noqa: E402

AGENT = "test-agent"
NOON = datetime.datetime(2026, 12, 10, 12, 0, tzinfo=datetime.UTC)
KEYS = {
    "DIGIKEY_CLIENT_ID": "id",
    "DIGIKEY_CLIENT_SECRET": "secret",
    "MOUSER_API_KEY": "key",
    "NEXAR_CLIENT_ID": "id",
    "NEXAR_CLIENT_SECRET": "secret",
    "LCSC_API_KEY": "key",
    "LCSC_API_SECRET": "secret",
}
EVERY_KEY = sorted(KEYS)


def load_cli():
    loader = importlib.machinery.SourceFileLoader("workcenter_cli_stock", str(CLI))
    module = types.ModuleType("workcenter_cli_stock")
    module.__file__ = str(CLI)
    sys.modules[module.__name__] = module  # dataclasses look the defining module up here
    loader.exec_module(module)
    return module


def sample(name: str) -> bytes:
    return (SAMPLES / name).read_bytes()


@pytest.fixture(autouse=True)
def at_noon(monkeypatch, tmp_path):
    """The clock stands at 2026-12-10 12:00 UTC, and no source's key is in the environment."""
    monkeypatch.setattr(stock, "now", lambda: NOON)
    for name in (*EVERY_KEY, stock.AGE_ENV, stock.ORDER_ENV, "DIGIKEY_ACCOUNT_ID"):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setenv("XDG_CACHE_HOME", str(tmp_path / "cache"))  # the machine's cache is the test's own


class Wire:
    """A `send` that answers from a table of (a piece of the URL) -> (status, headers, body), and keeps
    every request it was given."""

    def __init__(self, table: dict):
        self.table, self.calls = table, []

    def __call__(self, method, url, headers, body, agent):
        self.calls.append((method, url, headers, body, agent))
        for piece, got in self.table.items():
            if piece in url:
                if isinstance(got, Exception):
                    raise got
                return got(url, body) if callable(got) else got
        raise AssertionError(f"no answer written for {url}")


def never(*_a):
    raise AssertionError("the network was asked")


# ------------------------------------------------------------- each source, from its documented answer


def test_digikey_reads_stock_breaks_and_status_of_the_part_number_asked():
    wire = Wire(
        {
            "/v1/oauth2/token": (200, {}, sample("digikey-token.json")),
            "/products/v4/search/keyword": (
                200,
                {"x-digikey-request-id": "req-1"},
                sample("digikey-keyword.json"),
            ),
        }
    )
    source = stock.DigiKey()
    got = source.ask("rc0603fr-0710kl", KEYS, wire, AGENT)
    assert got["state"] == "ok" and got["stock"] == 1250000 and got["read"] == "2026-12-10T12:00:00+00:00"
    assert got["id"] == "req-1"
    assert got["sha256"] == hashlib.sha256(sample("digikey-keyword.json")).hexdigest()
    # the 2 packagings of the part asked, and nothing of RC0603FR-0710KP, which the search also gave
    assert [o["sku"] for o in got["offers"]] == ["311-10.0KHRTR-ND", "311-10.0KHRCT-ND"]
    cut = got["offers"][1]
    assert cut["breaks"] == [[1, "0.1"], [10, "0.021"], [100, "0.0097"]]
    assert (cut["lifecycle"], cut["pack"], cut["moq"], cut["lead"]) == (
        "active",
        "Cut Tape (CT)",
        1,
        "14 weeks",
    )
    assert cut["manufacturer"] == "YAGEO" and cut["currency"] == "USD"
    token, search = wire.calls
    assert token[0] == "POST" and token[1] == "https://api.digikey.com/v1/oauth2/token"
    assert token[3] == b"client_id=id&client_secret=secret&grant_type=client_credentials"
    assert search[1] == "https://api.digikey.com/products/v4/search/keyword" and search[4] == AGENT
    assert search[2]["Authorization"] == "Bearer made-up-token" and search[2]["X-DIGIKEY-Client-Id"] == "id"
    assert "X-DIGIKEY-Account-Id" not in search[2]
    assert json.loads(search[3]) == {"Keywords": "rc0603fr-0710kl", "Limit": 10, "Offset": 0}
    # the token is asked for once in a run
    assert source.ask("NO-SUCH-PART", KEYS, wire, AGENT)["state"] == "not found"
    assert [c[1].rsplit("/", 1)[1] for c in wire.calls] == ["token", "keyword", "keyword"]


def test_digikey_names_a_key_it_does_not_take_and_a_rate_limit_with_its_wait():
    refused = Wire({"/v1/oauth2/token": (401, {}, sample("digikey-401.json"))})
    got = stock.DigiKey().ask("X", KEYS, refused, AGENT)
    assert (got["state"], got["why"]) == ("refused", "HTTP 401: the source does not take the key")
    limited = Wire(
        {
            "/v1/oauth2/token": (200, {}, sample("digikey-token.json")),
            "/search/keyword": (429, {"retry-after": "37"}, b"{}"),
        }
    )
    got = stock.DigiKey().ask("X", KEYS, limited, AGENT)
    assert (got["state"], got["why"]) == ("rate limit", "HTTP 429, retry after 37 s")
    assert "stock" not in got and "offers" not in got


def test_mouser_reads_its_text_fields_and_takes_an_error_on_http_200_for_what_it_is():
    wire = Wire({"/api/v1/search/partnumber": (200, {}, sample("mouser-partnumber.json"))})
    got = stock.Mouser().ask("CL10B104KB8NNNC", KEYS, wire, AGENT)
    assert got["state"] == "ok" and got["stock"] == 1234 and len(got["offers"]) == 1
    offer = got["offers"][0]
    assert offer["sku"] == "187-CL10B104KB8NNNC" and offer["lead"] == "84 Days" and offer["lifecycle"] == ""
    assert offer["breaks"] == [[1, "0.10"], [100, "0.012"], [4000, "1000.50"]]
    method, url, headers, body, _ = wire.calls[0]
    assert (method, url) == ("POST", "https://api.mouser.com/api/v1/search/partnumber?apiKey=key")
    assert json.loads(body) == {
        "SearchByPartRequest": {"mouserPartNumber": "CL10B104KB8NNNC", "partSearchOptions": "Exact"}
    }
    # the part Mouser has discontinued: no stock, and its status
    gone = stock.Mouser().ask("CL10B104KB8NNND", KEYS, wire, AGENT)
    assert (gone["stock"], gone["offers"][0]["lifecycle"]) == (0, "obsolete")
    assert stock.Mouser().ask("OTHER", KEYS, wire, AGENT)["state"] == "not found"
    bad = Wire({"partnumber": (200, {}, sample("mouser-invalid-key.json"))})
    got = stock.Mouser().ask("X", KEYS, bad, AGENT)
    assert (got["state"], got["why"]) == ("refused", "Invalid unique identifier.")
    many = {"Errors": [{"Code": "TooManyRequests", "Message": "Maximum calls per day exceeded."}]}
    busy = Wire({"partnumber": (200, {}, json.dumps(many).encode())})
    assert stock.Mouser().ask("X", KEYS, busy, AGENT)["state"] == "rate limit"


def test_nexar_counts_authorized_sellers_only_and_keeps_its_request_id():
    wire = Wire(
        {
            "identity.nexar.com/connect/token": (200, {}, sample("nexar-token.json")),
            "api.nexar.com/graphql": (200, {}, sample("nexar-multimatch.json")),
        }
    )
    got = stock.Nexar().ask("PREC003SAAN-RC", KEYS, wire, AGENT)
    assert got["state"] == "ok" and got["stock"] == 5400 and got["id"] == "made-up-request-1"
    assert [(o["seller"], o["sku"]) for o in got["offers"]] == [("Digi-Key", "S1012EC-03-ND")]
    assert got["offers"][0]["breaks"] == [[1, "0.12"], [100, "0.0778"]]
    asked = json.loads(wire.calls[1][3])
    assert asked["variables"] == {"q": [{"mpn": "PREC003SAAN-RC", "limit": 3}]}
    assert "supMultiMatch(queries: $q" in asked["query"]
    assert b"scope=supply.domain" in wire.calls[0][3]
    bad = Wire({"connect/token": (400, {}, b'{"error":"invalid_client"}')})
    assert stock.Nexar().ask("X", KEYS, bad, AGENT)["state"] == "refused"
    spent = {"errors": [{"message": "You have exceeded your part limit of 100"}], "data": None}
    wire.table["api.nexar.com/graphql"] = (200, {}, json.dumps(spent).encode())
    got = stock.Nexar().ask("X", KEYS, wire, AGENT)
    assert (got["state"], got["why"]) == ("rate limit", "You have exceeded your part limit of 100")


def test_lcsc_signs_the_request_as_its_page_writes_it_and_reads_its_own_codes():
    wire = Wire({"/rest/api/agent/product/v1/keywordsearch": (200, {}, sample("lcsc-keywordsearch.json"))})
    source = stock.Lcsc()
    got = source.ask("RC0603FR-0710KL", KEYS, wire, AGENT)
    assert got["state"] == "ok" and got["stock"] == 12
    offer = got["offers"][0]
    assert (offer["sku"], offer["moq"], offer["currency"]) == ("C98220", 100, "USD")
    assert offer["breaks"] == [[100, "0.0014"], [1000, "0.0011"]]
    method, url, headers, _body, _ = wire.calls[0]
    assert method == "GET"
    assert (
        url == "https://api.lcsc.com/rest/api/agent/product/v1/keywordsearch?keyword=RC0603FR-0710KL&limit=20"
    )
    assert len(headers["nonce"]) == 16 and headers["timestamp"].isdigit() and headers["key"] == "key"
    text = f"key=key&nonce={headers['nonce']}&secret=secret&timestamp={headers['timestamp']}"
    text += "&keyword=RC0603FR-0710KL&limit=20"
    assert headers["signature"] == hashlib.sha256(text.encode()).hexdigest()
    # a value the URL would escape is escaped in the signed text too
    signed = source.signature("k", "s", "n", "1", {"keyword": "A B/C"})
    assert signed == hashlib.sha256(b"key=k&nonce=n&secret=s&timestamp=1&keyword=A+B%2FC").hexdigest()
    for code, state in ((430, "rate limit"), (429, "rate limit"), (5002, "refused"), (4001, "bad answer")):
        body = json.dumps({"code": code, "message": "said", "success": False}).encode()
        assert stock.Lcsc().ask("X", KEYS, Wire({"keywordsearch": (200, {}, body)}), AGENT)["state"] == state


@pytest.mark.parametrize("name", ["digikey", "mouser", "lcsc", "nexar"])
def test_a_source_with_no_key_says_which_variable_is_not_set_and_asks_nobody(name):
    source = stock.sources()[name]
    got = source.ask("X", {source.needs[0]: ""}, never, AGENT)
    assert got["state"] == "no key" and got["why"] == f"{', '.join(source.needs)} is not set"


@pytest.mark.parametrize(
    "trouble, state",
    [
        (stock.Trouble("timeout", "no answer in 20 s"), "timeout"),
        (stock.Trouble("network error", "Name or service not known"), "network error"),
    ],
)
def test_no_answer_from_a_source_is_named_and_never_raised(trouble, state):
    got = stock.Mouser().ask("X", KEYS, Wire({"mouser": trouble}), AGENT)
    assert (got["state"], got["why"]) == (state, trouble.why)
    for status, said in ((503, "server error"), (400, "bad answer")):
        assert stock.Mouser().ask("X", KEYS, Wire({"mouser": (status, {}, b"")}), AGENT)["state"] == said
    assert stock.Mouser().ask("X", KEYS, Wire({"mouser": (200, {}, b"<html>")}), AGENT) == {
        "state": "bad answer",
        "read": "2026-12-10T12:00:00+00:00",
        "why": "the body is no JSON",
    }


def test_send_names_a_timeout_and_a_network_error_and_hands_back_an_http_error(monkeypatch):
    """`send` over a urlopen that does not open: the 3 ways a request ends without a body to read."""

    def raising(exc):
        def urlopen(request, timeout):
            assert timeout == stock.TIMEOUT and request.get_header("User-agent") == AGENT
            raise exc

        return urlopen

    monkeypatch.setattr(stock.urllib.request, "urlopen", raising(urllib.error.URLError(TimeoutError())))
    with pytest.raises(stock.Trouble) as caught:
        stock.send("GET", "https://example.invalid/x", {}, None, AGENT)
    assert (caught.value.state, caught.value.why) == ("timeout", "no answer in 20 s")
    monkeypatch.setattr(stock.urllib.request, "urlopen", raising(urllib.error.URLError("no such host")))
    with pytest.raises(stock.Trouble) as caught:
        stock.send("GET", "https://example.invalid/x", {}, None, AGENT)
    assert (caught.value.state, caught.value.why) == ("network error", "no such host")
    import email.message
    import io

    headers = email.message.Message()
    headers["Retry-After"] = "5"
    error = urllib.error.HTTPError("https://example.invalid/x", 429, "Too Many", headers, io.BytesIO(b"{}"))
    monkeypatch.setattr(stock.urllib.request, "urlopen", raising(error))
    assert stock.send("GET", "https://example.invalid/x", {}, None, AGENT) == (
        429,
        {"retry-after": "5"},
        b"{}",
    )


def test_digikey_uses_productdetails_with_an_account_id_and_says_which_call_it_used():
    """Digi-Key's FAQ calls keyword search up to 24 hours stale and ProductDetails real time; its Swagger
    asks a 2-legged caller of ProductDetails for the account's id. The answer names the call."""
    product = json.loads(sample("digikey-keyword.json"))["Products"][0]
    wire = Wire(
        {
            "/v1/oauth2/token": (200, {}, sample("digikey-token.json")),
            "/productdetails": (200, {}, json.dumps({"Product": product}).encode()),
            "/search/keyword": (200, {}, sample("digikey-keyword.json")),
        }
    )
    got = stock.DigiKey().ask("RC0603FR-0710KL", {**KEYS, "DIGIKEY_ACCOUNT_ID": "12345"}, wire, AGENT)
    method, url, headers, body, _ = wire.calls[1]
    assert (method, body) == ("GET", None) and headers["X-DIGIKEY-Account-Id"] == "12345"
    assert url == "https://api.digikey.com/products/v4/search/RC0603FR-0710KL/productdetails"
    assert (got["state"], got["stock"], got["via"]) == ("ok", 1250000, "ProductDetails")
    assert (
        stock.DigiKey().ask("OTHER", {**KEYS, "DIGIKEY_ACCOUNT_ID": "1"}, wire, AGENT)["state"] == "not found"
    )
    stale = stock.DigiKey().ask("RC0603FR-0710KL", KEYS, wire, AGENT)
    assert stale["via"] == "KeywordSearch, which may be 24 h stale"


def line_of(need: int, answers: dict, **more) -> dict:
    part = {"mpn": "PART-1", "role": "primary", "answers": answers}
    return {"refs": ["U1"], "qty": 1, "need": need, "value": "x", "footprint": "y", "parts": [part], **more}


def test_a_part_on_its_way_out_fails_its_line_and_a_least_order_above_the_need_is_a_warning():
    def ok(count, life="active", moq=1):
        offer = {"sku": "S", "mpn": "PART-1", "stock": count, "breaks": [], "lifecycle": life, "moq": moq}
        return {"state": "ok", "stock": count, "offers": [offer]}

    for life in ("obsolete", "nrnd", "last buy"):
        got = stock.judge_line(line_of(10, {"a": ok(500, life)}), ["a"], None)
        assert got.state == "fail" and got.text == f"U1: PART-1 is {life} at a, which has 500"
    # a second source that has it with no such word holds the line
    got = stock.judge_line(line_of(10, {"a": ok(500, "obsolete"), "b": ok(40)}), ["a", "b"], None)
    assert got.state == "pass" and got.text == "U1: 10 needed, 40 at b (PART-1)"
    got = stock.judge_line(line_of(10, {"a": ok(5000, moq=3000)}), ["a"], None)
    assert got.state == "pass" and got.warnings == [
        "U1: a sells 3000 at the least, and 10 are needed",
        "U1: no approved alternate is named for PART-1",
    ]


def test_a_run_names_each_source_that_answered_and_each_replacement_mouser_suggests():
    """Mouser's `SuggestedReplacement` is printed as a candidate and is no alternate until the row
    names it and the facts approve it. A source that only failed is not named as a source of data."""
    wire = Wire(
        {
            "api.mouser.com": (
                200,
                {},
                sample("mouser-partnumber.json").replace(
                    b'"SuggestedReplacement": ""', b'"SuggestedReplacement": "CL10B104KB8NNNL"', 1
                ),
            )
        }
    )
    got = stock.Mouser().ask("CL10B104KB8NNNC", KEYS, wire, AGENT)
    assert got["suggested"] == ["CL10B104KB8NNNL"] and "suggested" not in got["offers"][0]
    line = line_of(10, {"mouser": got, "digikey": {"state": "timeout", "why": "no answer in 20 s"}})
    line["parts"][0]["mpn"] = "CL10B104KB8NNNC"
    made = {"order": ["digikey", "mouser"], "lines": [line], "read": "t", "boards": 1, "assembler": ""}
    assert stock.heard(made) == [
        "source: stock, prices and status marked mouser are Mouser's data, from the Mouser Search API",
        "suggested: mouser names CL10B104KB8NNNL as a replacement for CL10B104KB8NNNC: put it in the "
        "row's `Alternates` to have it judged",
    ]
    # the record keeps the suggestion with the answer, and names the sources again when it is judged
    kept = stock.record_of(made, stock.judge_live(made))
    assert kept["lines"][0]["parts"][0]["answers"]["mouser"]["suggested"] == ["CL10B104KB8NNNL"]
    assert stock.heard(kept) == stock.heard(made)
    assert sorted(stock.ATTRIBUTION) == sorted(stock.sources())


def test_a_source_that_needs_no_key_is_1_small_class_and_is_asked_with_an_empty_environment():
    class Open(stock.Source):
        name = "open"

        def read(self, mpn, env, call):
            status, _, body = call("GET", f"https://example.invalid/{mpn}", {})
            offer = {"sku": mpn, "mpn": mpn, "stock": json.loads(body)["n"], "breaks": [], "lifecycle": ""}
            return stock.answer("ok", "", [offer], body)

    wire = Wire({"example.invalid": (200, {}, b'{"n": 7}')})
    assert Open().missing({}) == [] and Open().ask("P", {}, wire, AGENT)["stock"] == 7
    run = stock.Run({"open": Open()}, ["open"], {}, wire, AGENT)
    assert run.ask("P", 5) == (run.ask("P", 5)[0], True) and run.left == {}


# ------------------------------------------------------------- a run: order, fallback, what ends a source


class Fixed(stock.Source):
    """A source that gives each part number the stock its table names, or the state written there."""

    needs = ()

    def __init__(self, name: str, table: dict):
        self.name, self.table, self.seen = name, table, []

    def read(self, mpn, env, call):
        self.seen.append(mpn)
        got = self.table.get(mpn, "not found")
        if isinstance(got, int):
            offer = {"sku": f"{self.name}-{mpn}", "mpn": mpn, "stock": got, "breaks": [], "lifecycle": ""}
            return stock.answer("ok", "", [offer], b"{}")
        if got == "not found":
            return stock.answer("not found", "", body=b"{}")
        raise stock.Trouble(got, "said so")


def run_of(*sources, **more) -> stock.Run:
    known = {s.name: s for s in sources}
    return stock.Run(known, list(known), {}, never, AGENT, **more)


def test_a_run_asks_in_order_and_stops_at_the_first_source_that_has_the_quantity():
    a, b = Fixed("a", {"P": 100, "Q": 3}), Fixed("b", {"P": 100, "Q": 50})
    run = run_of(a, b)
    answers, has = run.ask("P", 10)
    assert has and answers["a"]["stock"] == 100
    assert answers["b"] == {"state": "not asked", "why": "a source before it has the quantity"}
    answers, has = run.ask("Q", 10)  # a has 3: b is the fallback
    assert has and (answers["a"]["stock"], answers["b"]["stock"]) == (3, 50)
    assert (a.seen, b.seen) == (["P", "Q"], ["Q"]) and run.asked == {"a": 2, "b": 1}
    # --all, and the assembler's source, are asked whoever has it
    every = run_of(Fixed("a", {"P": 100}), Fixed("b", {"P": 1}), every=True)
    assert every.ask("P", 10)[0]["b"]["stock"] == 1
    always = run_of(Fixed("a", {"P": 100}), Fixed("b", {"P": 1}), Fixed("c", {}), always=("b",))
    answers, _ = always.ask("P", 10)
    assert answers["b"]["stock"] == 1 and answers["c"]["state"] == "not asked"


def test_a_rate_limit_ends_a_source_for_the_run_and_3_failures_in_a_row_do_too():
    limited, slow, good = (
        Fixed("a", {"P": "rate limit"}),
        Fixed("b", {}),
        Fixed("c", {"P": 9, "Q": 9, "R": 9}),
    )
    slow.table = dict.fromkeys(("P", "Q", "R", "S"), "timeout")
    run = run_of(limited, slow, good, every=True)
    for mpn in ("P", "Q", "R", "S"):
        answers, _ = run.ask(mpn, 1)
    assert limited.seen == ["P"] and slow.seen == ["P", "Q", "R"] and good.seen == ["P", "Q", "R", "S"]
    assert answers["a"] == {"state": "rate limit", "why": "said so; not asked again in this run"}
    assert answers["b"] == {
        "state": "timeout",
        "why": "3 answers in a row failed; not asked again in this run",
    }
    assert answers["c"]["state"] == "not found"


def test_the_order_is_the_flag_or_the_variable_and_a_name_that_is_no_source_is_refused():
    known = stock.sources()
    keyless = ["pcbparts", "jlcparts", "jlcpcb", "pcbparts-mouser"]
    assert stock.order_of(None, known) == ["digikey", "mouser", "lcsc", "nexar", *keyless]
    assert stock.order_of("Mouser, digikey", known) == ["mouser", "digikey"]
    for text in ("octopart", "mouser,mouser", ","):
        with pytest.raises(ValueError, match=f"sources are named once each, from {', '.join(known)}"):
            stock.order_of(text, known)
    # an official source counts where its key is set; the 3 that need none always do
    assert stock.keyed({}) == keyless and stock.keyed({"MOUSER_API_KEY": "k"}) == ["mouser", *keyless]
    assert stock.keyed(KEYS, "nexar,lcsc") == ["nexar", "lcsc"]


# ------------------------------------------------------------- a project: the snapshot and its judgement

HEAD = "Value,Footprint,Qty,Manufacturer,MPN,Supplier,SKU,Pack,Breaks,Alternates"
ROWS = {
    "u1": "TLV62569,Package_TO_SOT_SMD:SOT-23-5,1,Texas Instruments,TLV62569DBVR,,,,,",
    "u2": "SN74AUP1G17,Package_TO_SOT_SMD:SOT-23-5,1,Texas Instruments,SN74AUP1G17DBVR,,,,,",
    "u3": "SN74LVC1G17,Package_TO_SOT_SMD:SOT-23-5,1,Texas Instruments,SN74LVC1G17DBVR,,,,,",
    "l1": "2.2u XAL4020,Inductor_SMD:L_Coilcraft_XAL4020-XXX,1,Coilcraft,XAL4020-222MEC,,,,,",
    "r1": "453k,Resistor_SMD:R_0603_1608Metric,1,Vishay,CRCW0603453KFKEA,,,,,",
    "r2": "100k,Resistor_SMD:R_0603_1608Metric,1,Vishay,CRCW0603100KFKEA,,,,,",
    "c100n": "100n,Capacitor_SMD:C_0603_1608Metric,2,Vishay,VJ0603Y104KXJAC,,,,,",
    "c1": "10u 16V,Capacitor_SMD:C_0805_2012Metric,1,made up,FIXTURE-10U-16V,,,,,",
    "c2": "10u 6.3V,Capacitor_SMD:C_0603_1608Metric,2,made up,FIXTURE-10U-6V3,,,,,",
}


def node(tmp_path: Path, **alternates: str) -> Path:
    """The fixture `pass-ratings-node` with the fixtures' facts beside it and a parts file whose rows
    name the alternates given: node(tmp_path, c100n="A B")."""
    proj = tmp_path / "node"
    shutil.copytree(BOARDS / "pass-ratings-node", proj, ignore=shutil.ignore_patterns("build"))
    shutil.copytree(BOARDS / "library", tmp_path / "library")
    rows = [row + alternates.get(key, "") for key, row in ROWS.items()]
    (proj / "parts.csv").write_text("\n".join([HEAD, *rows]) + "\n", encoding="utf-8")
    return proj


def cli_with_netlist():
    cli = load_cli()
    cli.schematic_netlist = lambda project, folder: (NETLIST.read_text(encoding="utf-8"), "")
    return cli


def snapshot(proj: Path, run: stock.Run, boards: int = 10, assembler: str = "") -> dict:
    cli = cli_with_netlist()
    project = cli.find_project(str(proj))
    """A live run's answers, as it holds them in memory; its record is written as the command writes it."""
    made = stock.collect(cli, project, proj / "build" / "stock", [proj / "parts.csv"], boards, assembler, run)
    record = stock.record_of(made, stock.judge_live(made))
    (proj / stock.SNAPSHOT).write_text(json.dumps(record, indent=1) + "\n", encoding="utf-8")
    return made


def record(proj: Path) -> dict:
    return json.loads((proj / stock.SNAPSHOT).read_text(encoding="utf-8"))


PLENTY = dict.fromkeys(
    (
        "TLV62569DBVR",
        "SN74AUP1G17DBVR",
        "SN74LVC1G17DBVR",
        "XAL4020-222MEC",
        "CRCW0603453KFKEA",
        "CRCW0603100KFKEA",
        "VJ0603Y104KXJAC",
        "FIXTURE-10U-16V",
        "FIXTURE-10U-6V3",
    ),
    5000,
)


def test_a_snapshot_holds_every_line_with_its_need_each_answer_and_the_files_it_read(tmp_path):
    proj = node(tmp_path)
    made = snapshot(proj, run_of(Fixed("a", {**PLENTY, "XAL4020-222MEC": 4}), Fixed("b", PLENTY)))
    assert (made["version"], made["read"], made["boards"], made["order"]) == (
        3,
        "2026-12-10T12:00:00+00:00",
        10,
        ["a", "b"],
    )
    by_mpn = {line["parts"][0]["mpn"]: line for line in made["lines"] if line["parts"]}
    caps = by_mpn["VJ0603Y104KXJAC"]
    assert (caps["refs"], caps["qty"], caps["need"]) == (["C4", "C5"], 2, 20)
    assert caps["parts"][0]["answers"]["a"]["stock"] == 5000
    assert caps["parts"][0]["answers"]["b"]["state"] == "not asked"
    coil = by_mpn["XAL4020-222MEC"]["parts"][0]["answers"]
    assert (coil["a"]["stock"], coil["b"]["stock"]) == (4, 5000)
    # the lines no row names: the 3 connectors
    unnamed = sorted(", ".join(line["refs"]) for line in made["lines"] if line.get("why"))
    assert unnamed == ["J1", "J2", "J3"]
    assert all(
        line["why"] == "no row of the parts files names it" for line in made["lines"] if not line["parts"]
    )
    files = made["inputs"]["files"]
    assert sorted(files) == ["node.kicad_sch", "parts.csv"] and made["inputs"]["parts"] == ["parts.csv"]
    assert files["parts.csv"] == hashlib.sha256((proj / "parts.csv").read_bytes()).hexdigest()
    assert made["sources"] == {"a": {"asked": 9}, "b": {"asked": 1}}
    # the file: every answer as it was read, and the verdict for each line
    kept = record(proj)
    line = next(n for n in kept["lines"] if n["refs"] == ["C4", "C5"])
    assert line["parts"] == caps["parts"] and line["parts"][0]["answers"]["a"]["offers"][0] == {
        "sku": "a-VJ0603Y104KXJAC",
        "mpn": "VJ0603Y104KXJAC",
        "stock": 5000,
        "breaks": [],
        "lifecycle": "",
    }
    assert (line["verdict"], line["said"]) == ("pass", "C4, C5: 20 needed, 5000 at a (VJ0603Y104KXJAC)")
    assert {k: v for k, v in kept.items() if k != "lines"} == {k: v for k, v in made.items() if k != "lines"}


def judged(proj: Path, days: float = stock.MAX_AGE_DAYS) -> stock.Judgement:
    return stock.judge(load_cli(), proj, days)


def test_a_line_fails_when_a_source_answered_and_none_has_the_quantity(tmp_path):
    proj = node(tmp_path)
    short = {**PLENTY, "XAL4020-222MEC": 4}
    del short["TLV62569DBVR"]
    made = stock.judge_live(
        snapshot(
            proj,
            run_of(
                Fixed("a", short), Fixed("b", {**short, "XAL4020-222MEC": 7, "CRCW0603100KFKEA": "timeout"})
            ),
        )
    )
    assert made.verdict == "STOCK NOT HELD (2 short, 3 not judged)"
    assert made.failures == [
        "L1: 10 needed of XAL4020-222MEC, and a has 4, b has 7",
        "U1: 10 needed of TLV62569DBVR, and a has 0, b has 0",
    ]
    assert (made.count("pass"), made.count("not judged")) == (7, 3)
    assert "R2: 10 needed, 5000 at a (CRCW0603100KFKEA)" in [line.text for line in made.lines]
    # the record judges to the same lines with no network, at each reading
    assert [vars(line) for line in judged(proj).lines] == [vars(line) for line in made.lines]
    # and for another count of boards from the numbers it holds: 7 coils cover 5 boards, not 10
    five = stock.judge(load_cli(), proj, boards=5)
    assert five.verdict == "STOCK NOT HELD (1 short, 3 not judged)" and five.boards == 5
    assert "L1: 5 needed, 7 at b (XAL4020-222MEC)" in [line.text for line in five.lines]


def test_a_line_every_source_failed_on_is_not_judged_and_never_a_pass(tmp_path):
    proj = node(tmp_path)
    down = dict.fromkeys(PLENTY, "timeout")
    snapshot(proj, run_of(Fixed("a", {**PLENTY, "CRCW0603453KFKEA": "server error"}), Fixed("b", down)))
    made = judged(proj)
    assert made.verdict == "STOCK HELD, 4 NOT JUDGED" and not made.held
    assert (
        "R1: CRCW0603453KFKEA: every source failed: a: server error (said so); b: timeout (said so)"
        in made.unjudged
    )
    cli = load_cli()
    loose = stock.result_of(cli, made, False, None)
    strict = stock.result_of(cli, made, True, None)
    assert (loose.status, strict.status) == ("pass", "fail")
    # 4 lines not judged, and 8 warnings: each line in stock names no alternate
    assert loose.details["failures"] == [] and len(loose.details["warnings"]) == 12
    assert len(strict.details["failures"]) == 12 and strict.details["warnings"] == []
    # every source down for every line: nothing was judged, and that is no pass either
    snapshot(proj, run_of(Fixed("a", down)))
    made = judged(proj)
    assert made.verdict == "NOTHING JUDGED (12 not judged)"
    assert stock.result_of(cli, made, False, None).status == "fail"


def test_a_snapshot_older_than_the_age_asked_or_of_other_files_judges_nothing(tmp_path, monkeypatch):
    proj = node(tmp_path)
    snapshot(proj, run_of(Fixed("a", PLENTY)))
    assert judged(proj).verdict == "STOCK HELD, 3 NOT JUDGED"
    monkeypatch.setattr(stock, "now", lambda: NOON + datetime.timedelta(days=2))
    assert judged(proj).verdict == "STOCK HELD, 3 NOT JUDGED"
    made = judged(proj, 1)  # an order asks for a day
    assert made.verdict == "NOTHING JUDGED (the record is 2.0 days old, and 1 at the most are asked)"
    assert made.lines == [] and made.unjudged == [made.why] and made.expired
    monkeypatch.setattr(stock, "now", lambda: NOON + datetime.timedelta(days=7, minutes=1))
    assert judged(proj).verdict == "NOTHING JUDGED (the record is 7.0 days old, and 7 at the most are asked)"
    monkeypatch.setattr(stock, "now", lambda: NOON - datetime.timedelta(hours=1))
    assert judged(proj).why == "the record was read at 2026-12-10T12:00:00+00:00, after now"
    assert not judged(proj).expired
    monkeypatch.setattr(stock, "now", lambda: NOON)
    with (proj / "parts.csv").open("a", encoding="utf-8") as fh:
        fh.write("1k,Resistor_SMD:R_0603_1608Metric,1,Vishay,CRCW06031K00FKEA,,,,,\n")
    assert judged(proj).verdict == "NOTHING JUDGED (parts.csv changed after the record)"
    assert stock.max_age(None) == 7 and stock.max_age("1") == 1 and stock.max_age("0.5") == 0.5
    for text in ("0", "-1", "week", "inf", "nan"):
        with pytest.raises(ValueError, match="a number of days above 0"):
            stock.max_age(text)


def test_a_file_that_is_no_snapshot_judges_nothing_and_says_why(tmp_path):
    proj = node(tmp_path)
    for text, why in (
        ("{", "stock.json is no record of a run: Expecting property name"),
        ('{"version": 2}', "stock.json is of version 2, and this reads version 3"),
        ('{"version": 3, "read": "yesterday"}', "stock.json is no record of a run: ValueError"),
        ("[]", "stock.json is no record of a run: TypeError"),
    ):
        (proj / stock.SNAPSHOT).write_text(text, encoding="utf-8")
        assert judged(proj).why.startswith(why), judged(proj).why


# ------------------------------------------------------------- alternates


def capacitor(volts: float, farads: float | None = 1e-7, **which) -> dict:
    """A made-up ceramic capacitor's facts: 100 nF unless told, rated for `volts`."""
    source = {"document": "no datasheet: a part made up for tests/test_stock.py", "read": "2026-12-10"}
    entry = {"kind": "capacitor.ceramic", **which, "tolerance": 0.1, "volts": volts, "dielectric": "X7R"}
    return entry | ({"farads": farads} if farads else {}) | {"source": {**source, "second_reader": "no"}}


def with_alternates(tmp_path: Path, **alternates: str) -> Path:
    """`node` with facts for the 100 nF line's parts: the primary and ALT-100N-16V under 1 entry that
    states 100 nF, ALT-100N-4V rated for 4 V, ALT-1U-16V of 1 uF, ALT-NO-VALUE with no capacitance."""
    proj = node(tmp_path, **alternates)
    parts = [
        capacitor(16, mpns=["VJ0603Y104KXJAC", "ALT-100N-16V"]),
        capacitor(4, mpn="ALT-100N-4V"),
        capacitor(16, 1e-6, mpn="ALT-1U-16V"),
        capacitor(16, None, mpn="ALT-NO-VALUE"),
    ]
    (tmp_path / "library" / "facts" / "alternates.json").write_text(json.dumps({"parts": parts}), "utf-8")
    return proj


def test_an_alternate_counts_only_when_its_facts_make_it_a_drop_in(tmp_path):
    """The 100 nF line, C4 and C5 on +3V3, names 6 alternates. ALT-100N-16V shares the primary's facts
    entry: approved. ALT-100N-4V is 100 nF too, and 3.3 V on 4 V rated is past the pack's share: ratings
    fails with it. ALT-1U-16V is another value. ALT-NO-VALUE's facts state no capacitance, and
    VJ0603Y104KXJCW1BC is named by a pattern that states none: Via reads no value out of a part number,
    so neither is judged. NO-FACTS-1 has no facts. The 453 kOhm line names a capacitor: another kind."""
    names = "ALT-100N-4V ALT-1U-16V; ALT-NO-VALUE VJ0603Y104KXJCW1BC NO-FACTS-1 ALT-100N-16V"
    proj = with_alternates(tmp_path, c100n=names, r1="FIXTURE-10U-16V")
    have = dict.fromkeys(names.replace(";", " ").split(), 9000)
    source = Fixed("a", {**PLENTY, **have, "VJ0603Y104KXJAC": 3, "ALT-100N-16V": 800, "CRCW0603453KFKEA": 0})
    made = snapshot(proj, run_of(source))
    caps = next(line for line in made["lines"] if line["refs"] == ["C4", "C5"])
    assert caps["parts"][0]["role"] == "primary" and "approved" not in caps["parts"][0]
    said = {p["mpn"]: (p["approved"], p["why"]) for p in caps["parts"][1:]}
    no_value = "state no farads, so nothing holds its value to the primary's"
    assert {mpn: state for mpn, (state, _) in said.items()} == {
        "ALT-100N-4V": "no",
        "ALT-1U-16V": "no",
        "ALT-NO-VALUE": "not judged",
        "VJ0603Y104KXJCW1BC": "not judged",
        "NO-FACTS-1": "not judged",
        "ALT-100N-16V": "yes",
    }
    assert said["ALT-100N-4V"][1].startswith("with it, ratings says: fail C4 "), said["ALT-100N-4V"]
    assert "3.44 V on 4 V rated is 0.86, the limit is 0.60" in said["ALT-100N-4V"][1]
    assert said["ALT-1U-16V"][1] == "its farads is 1e-06, the primary's 1e-07"
    assert said["ALT-NO-VALUE"][1] == f"the facts of ALT-NO-VALUE {no_value}"
    assert said["VJ0603Y104KXJCW1BC"][1] == f"the facts of VJ0603Y104KXJCW1BC {no_value}"
    assert said["NO-FACTS-1"][1] == "no facts entry names it: write one from its datasheet"
    assert said["ALT-100N-16V"][1] == (
        "its kind, pins and value are the primary's, and ratings holds with it what it holds with "
        "VJ0603Y104KXJAC"
    )
    # only the approved one is asked for: the stock of the others cannot count, 9000 pieces or not
    assert [mpn for mpn in source.seen if mpn in have] == ["ALT-100N-16V"]
    assert all(p["answers"] == {} for p in caps["parts"][1:-1])
    made_now = stock.judge_live(made)
    line = next(line for line in made_now.lines if line.text.startswith("C4, C5"))
    assert line.state == "pass" and line.text.startswith(
        "C4, C5: 20 needed, 800 at a (ALT-100N-16V, the approved alternate of VJ0603Y104KXJAC); "
        "alternate ALT-100N-4V not approved: with it, ratings says: fail C4 "
    )
    assert line.text.endswith(
        "; alternate NO-FACTS-1 not judged: no facts entry names it: write one from its datasheet"
    )
    r1 = next(line for line in made_now.lines if line.text.startswith("R1"))
    assert r1.state == "fail" and r1.text == (
        "R1: 10 needed of CRCW0603453KFKEA, and a has 0; alternate FIXTURE-10U-16V not approved: "
        "its facts say capacitor.ceramic, and the primary's resistor"
    )
    # the approval read ratings.json, its pack and the facts: a change of one makes the snapshot stale
    assert "ratings.json" in made["inputs"]["files"]
    assert any(rel.endswith("passives.json") for rel in made["inputs"]["files"])
    facts = tmp_path / "library" / "facts" / "passives.json"
    facts.write_text(facts.read_text(encoding="utf-8") + "\n", encoding="utf-8")
    assert judged(proj).why.endswith("passives.json changed after the record")


def test_an_alternate_is_not_judged_without_a_ratings_json_and_not_asked_while_the_primary_has_it(tmp_path):
    proj = with_alternates(tmp_path, c100n="ALT-100N-16V")
    source = Fixed("a", {**PLENTY, "ALT-100N-16V": 800})
    made = snapshot(proj, run_of(source))
    alt = next(line for line in made["lines"] if line["refs"] == ["C4", "C5"])["parts"][1]
    assert alt["approved"] == "yes" and alt["answers"] == {} and "ALT-100N-16V" not in source.seen
    (proj / "ratings.json").unlink()
    made = snapshot(proj, run_of(Fixed("a", {**PLENTY, "VJ0603Y104KXJAC": 0, "ALT-100N-16V": 800})))
    alt = next(line for line in made["lines"] if line["refs"] == ["C4", "C5"])["parts"][1]
    assert (alt["approved"], alt["answers"]) == ("not judged", {})
    assert alt["why"] == "the project has no ratings.json, so nothing holds it to the primary's ratings"
    assert (
        "C4, C5: 20 needed of VJ0603Y104KXJAC, and a has 0; alternate" in stock.judge_live(made).failures[0]
    )


def test_the_alternates_column_is_optional_and_takes_spaces_or_semicolons(tmp_path):
    cli = load_cli()
    path = tmp_path / "parts.csv"
    path.write_text(f"{HEAD}\n{ROWS['r1']}A1; A2 A3\n{ROWS['r2']}\n", encoding="utf-8")
    assert [r.alternates for r in cli.read_parts(path)] == [("A1", "A2", "A3"), ()]
    path.write_text(f"{HEAD.removesuffix(',Alternates')}\n{ROWS['r1'][:-1]}\n", encoding="utf-8")
    assert [r.alternates for r in cli.read_parts(path)] == [()]


# ------------------------------------------------------------- the assembler


def test_a_line_names_what_the_assemblers_supplier_has_when_the_project_names_its_assembler(tmp_path):
    proj = node(tmp_path)
    at_lcsc = {**PLENTY, "XAL4020-222MEC": 2, "CRCW0603100KFKEA": "timeout"}
    del at_lcsc["TLV62569DBVR"]
    known = {"digikey": Fixed("digikey", PLENTY), "jlcpcb": Fixed("jlcpcb", at_lcsc)}
    run = stock.Run(known, ["digikey", "jlcpcb"], {}, never, AGENT, always=("jlcpcb",))
    made = snapshot(proj, run, assembler="jlcpcb")
    assert made["assembler"] == "jlcpcb"
    live = stock.judge_live(made)
    lines = {line.text.split(":")[0]: line for line in live.lines}
    assert lines["C1"].text == (
        "C1: 10 needed, 5000 at digikey (FIXTURE-10U-16V); in JLCPCB's stock by jlcpcb "
        "(FIXTURE-10U-16V, 5000)"
    )
    single = "{}: no approved alternate is named for {}"
    assert lines["C1"].warnings == [single.format("C1", "FIXTURE-10U-16V")]
    delay = "JLCPCB buys it in, 1 to 3 business days of review and 9 to 20 of purchasing by its "
    delay += "Global Sourcing page"
    buy_in = "buy-in at JLCPCB, which has {n}: " + delay
    assert lines["L1"].text == f"L1: 10 needed, 5000 at digikey (XAL4020-222MEC); {buy_in.format(n=2)}"
    assert lines["L1"].state == "pass"
    assert lines["L1"].warnings == [single.format("L1", "XAL4020-222MEC"), f"L1: {buy_in.format(n=2)}"]
    assert lines["U1"].text.endswith(buy_in.format(n=0))
    assert lines["R2"].text.endswith("; JLCPCB's stock not judged (jlcpcb: timeout)")
    # 9 lines in stock with no alternate, and 3 of them not in stock at the assembler's supplier
    assert live.verdict == "STOCK HELD, 3 NOT JUDGED" and len(live.warnings) == 12
    # the record judges to the same lines, the assembler's among them
    assert [vars(line) for line in judged(proj).lines] == [vars(line) for line in live.lines]


# ------------------------------------------------------------- the command


def stock_args(proj: Path, **more) -> argparse.Namespace:
    base = dict(project=str(proj), out=None, strict=False, judge=False, parts=None, boards=None)
    base |= dict(assembler=None, sources=None, all=False, max_age=None, json=False, fresh=False)
    base |= dict(seen=None, at=None, has=None, url=None, sku=None, life=None, by=None)
    return argparse.Namespace(**(base | more))


def test_judge_with_no_record_is_a_skip_and_asks_nobody(tmp_path, capsys, monkeypatch):
    """A run with no key asks the sources that need none: tests/test_stock_open.py."""
    proj = node(tmp_path)
    monkeypatch.setattr(stock, "send", never)
    code = stock.cmd_stock(stock_args(proj, judge=True), cli_with_netlist())
    assert code == 2 and "no stock.json in the project" in capsys.readouterr().out


def test_the_command_asks_the_sources_with_a_key_writes_the_snapshot_and_ends_on_the_verdict(
    tmp_path, capsys, monkeypatch
):
    """Mouser alone has a key. Its answer for the 100 nF capacitor is the documented example; every
    other part it does not know. The run asks 9 parts of Mouser, none of the other 3, and judges."""
    proj = node(tmp_path)
    cli = cli_with_netlist()
    monkeypatch.setenv("MOUSER_API_KEY", "key")
    row = ROWS["c100n"].replace("Vishay,VJ0603Y104KXJAC", "Samsung,CL10B104KB8NNNC")
    text = (proj / "parts.csv").read_text(encoding="utf-8").replace(ROWS["c100n"], row)
    (proj / "parts.csv").write_text(text, encoding="utf-8")
    empty = json.dumps({"Errors": [], "SearchResults": {"NumberOfResult": 0, "Parts": []}}).encode()

    def mouser(url, body):
        asked = json.loads(body)["SearchByPartRequest"]["mouserPartNumber"]
        return (200, {}, sample("mouser-partnumber.json") if asked == "CL10B104KB8NNNC" else empty)

    wire = Wire({"api.mouser.com": mouser})
    monkeypatch.setattr(stock, "send", wire)
    only = {"sources": "mouser", "assembler": "none"}
    code = stock.cmd_stock(stock_args(proj, boards=50, **only), cli)
    out = capsys.readouterr().out.splitlines()
    assert code == 1 and len(wire.calls) == 9 and wire.calls[0][4] == cli.FETCH_AGENT
    assert out[:3] == [
        "stock: asking mouser",
        "stock: no key is set for digikey, lcsc, nexar: not asked (ee-agent-kit/docs/CONFIGURATION.md)",
        "stock: no assembler is named",
    ]
    out = out[3:]
    assert out[0].startswith(
        "FAIL   stock      12 lines for 50 boards: 1 in stock, 8 short, 3 not judged; "
        "read 2026-12-10T12:00:00+00:00"
    )
    assert (
        "       - C4, C5: 100 needed, 1234 at mouser (CL10B104KB8NNNC)" not in out
    )  # a pass is in the report
    assert "       - U1: 50 needed of TLV62569DBVR, and mouser has 0" in out
    assert out[-1] == f"STOCK NOT HELD (8 short, 3 not judged): node  report {proj / 'build/stock/report.md'}"
    made = json.loads((proj / "stock.json").read_text(encoding="utf-8"))
    assert made["boards"] == 50 and made["sources"] == {"mouser": {"asked": 9}}
    # the source is named as the source of its numbers, once, above the verdict
    named = "source: stock, prices and status marked mouser are Mouser's data, from the Mouser Search API"
    assert out[-2] == named
    # the record keeps Mouser's answer as read; the page names the source too
    offer = next(n for n in made["lines"] if n["refs"] == ["C4", "C5"])["parts"][0]["answers"]["mouser"]
    assert (offer["stock"], offer["offers"][0]["sku"]) == (1234, "187-CL10B104KB8NNNC")
    assert offer["offers"][0]["breaks"][1] == [100, "0.012"] and offer["offers"][0]["multiple"] == 1
    page = (proj / "build" / "stock" / "report.md").read_text(encoding="utf-8")
    assert "## In stock: 1\n\n- C4, C5: 100 needed, 1234 at mouser (CL10B104KB8NNNC)\n" in page
    assert page.endswith(f"{named}\n")
    report = (proj / "build" / "stock" / "report.json").read_text(encoding="utf-8")
    assert json.loads(report)["details"]["verdict"] == "STOCK NOT HELD (8 short, 3 not judged)"
    # --judge asks nobody and judges the recorded numbers again, for the record's boards or others
    monkeypatch.setattr(stock, "send", never)
    assert stock.cmd_stock(stock_args(proj, judge=True), cli) == 1
    again = capsys.readouterr().out.splitlines()
    assert again[1:] == out[1:] and again[0].split("  [")[0] == out[0].split("  [")[0]  # but for the seconds
    assert stock.cmd_stock(stock_args(proj, judge=True, boards=2000), cli) == 1
    more = capsys.readouterr().out.splitlines()
    assert more[0].startswith("FAIL   stock      12 lines for 2000 boards: 0 in stock, 9 short, 3 not judged")
    assert "       - C4, C5: 4000 needed of CL10B104KB8NNNC, and mouser has 1234" in more
    assert json.loads((proj / "stock.json").read_text(encoding="utf-8"))["boards"] == 50
    monkeypatch.setattr(stock, "send", wire)
    stock.cmd_stock(stock_args(proj, sources="mouser"), cli)
    assert json.loads((proj / "stock.json").read_text(encoding="utf-8"))["boards"] == 50
    assert "12 lines for 50 boards" in capsys.readouterr().out


def test_a_flag_the_command_does_not_take_is_refused_on_1_line(tmp_path, capsys, monkeypatch):
    proj = node(tmp_path)
    cli = cli_with_netlist()
    monkeypatch.setenv("MOUSER_API_KEY", "key")
    monkeypatch.setattr(stock, "send", never)
    for more, line in (
        ({"assembler": "acme"}, "--assembler: `acme` is none Via knows; it knows jlcpcb"),
        (
            {"sources": "octopart"},
            "sources are named once each, from digikey, mouser, lcsc, nexar, pcbparts, jlcparts, jlcpcb, "
            "pcbparts-mouser: 'octopart' is",
        ),
    ):
        assert stock.cmd_stock(stock_args(proj, **more), cli) == 1
        assert f"       - {line}" in capsys.readouterr().out
    snapshot(proj, run_of(Fixed("a", PLENTY)))
    assert stock.cmd_stock(stock_args(proj, judge=True, max_age="soon"), cli) == 1
    assert "a record's greatest age is a number of days above 0, not 'soon'" in capsys.readouterr().out


# ------------------------------------------------------------- the gates and the next step

GATES = ("erc", "drc", "sim", "export")


def gates(proj: Path, capsys, strict: bool = False):
    cli = load_cli()
    for name in GATES:
        setattr(cli, f"gate_{name}", lambda project, out, _n=name, **_k: cli.Result(_n, "pass", "made up"))
    cli.tool_version = lambda *_a, **_k: "10.0.7"
    args = argparse.Namespace(
        project=str(proj), out=None, strict=strict, step=False, fab=None, report=None, json=False
    )
    code = cli.cmd_gates(args)
    return code, capsys.readouterr().out.splitlines()


def test_the_gates_read_the_snapshot_and_a_strict_run_is_red_while_the_stock_is_not_held(
    tmp_path, capsys, monkeypatch
):
    proj = node(tmp_path)
    (proj / "ratings.json").unlink()  # the ratings are another test's: tests/test_done.py
    monkeypatch.setattr(stock, "send", never)
    code, lines = gates(proj, capsys)
    assert code == 0 and not [ln for ln in lines if ln.startswith("STOCK")]
    assert lines[-1].startswith("GREEN: node")
    snapshot(proj, run_of(Fixed("a", {**PLENTY, "XAL4020-222MEC": 4})))
    code, lines = gates(proj, capsys)
    assert code == 0 and lines[-3] == f"STOCK not held: 1 short, 3 not judged (workcenter stock {proj})"
    assert lines[-2].startswith("RATINGS not asked for") and lines[-1].startswith(
        "GREEN with 1 warning: node"
    )
    code, lines = gates(proj, capsys, strict=True)
    assert code == 1 and lines[-1].startswith("RED (stock not held): node")
    # every line named and in stock: held, until the snapshot is older than the age asked
    rows = (proj / "parts.csv").read_text(encoding="utf-8")
    pins = "Connector_PinHeader_2.54mm:PinHeader_1x0{n}_P2.54mm_Vertical"
    for value, n in (("5V IN", 2), ("LOAD", 2), ("SIGNAL", 3)):
        rows += f"{value},{pins.format(n=n)},1,Sullins,HEADER-{n},,,,,\n"
    (proj / "parts.csv").write_text(rows, encoding="utf-8")
    snapshot(proj, run_of(Fixed("a", {**PLENTY, "HEADER-2": 80, "HEADER-3": 80})))
    code, lines = gates(proj, capsys, strict=True)
    assert code == 0 and lines[-3] == "STOCK held: stock.json of 2026-12-10T12:00:00+00:00 says STOCK HELD"
    assert lines[-1].startswith("GREEN: node")
    monkeypatch.setenv(stock.AGE_ENV, "1")
    monkeypatch.setattr(stock, "now", lambda: NOON + datetime.timedelta(days=3))
    # a record that is only too old is 1 warning and never RED: the board was held once
    code, lines = gates(proj, capsys, strict=True)
    assert code == 0 and lines[-3] == (
        "STOCK not held: nothing judged (the record is 3.0 days old, and 1 at the most are asked) "
        f"(workcenter stock {proj})"
    )
    assert lines[-1].startswith("GREEN with 1 warning: node")


def test_next_names_the_stock_before_the_route_when_a_source_has_its_key(tmp_path, monkeypatch):
    """A design file and a board with no copper: the next step is the route. With a key in the
    environment and a parts file that names a part number, the stock comes first. A short line is the
    step with or without a key."""
    import guide

    # every engine is found, as tests/test_guide.py finds them: `next` starts none here
    monkeypatch.setenv("KICAD_CLI", sys.executable)
    monkeypatch.setenv("NGSPICE", sys.executable)
    cli = load_cli()
    proj = tmp_path / "first"
    shutil.copytree(BOARDS / "pass-first-design", proj, ignore=shutil.ignore_patterns("build"))
    monkeypatch.setattr(guide, "unrouted", lambda pcb: (4, ["VOUT", "GND"]))
    assert guide.next_step(cli, str(proj), run_check=False).next.startswith("Route the board")
    (proj / "parts.csv").write_text(
        f"{HEAD}\n10k,Resistor_SMD:R_0603_1608Metric,1,Yageo,RC0603FR-0710KL,,,,,\n", encoding="utf-8"
    )
    # no key in the environment: the sources that need none can be asked
    step = guide.next_step(cli, str(proj), run_check=False)
    assert step.next == "Read the parts' stock before routing, and take a part the assembler has first."
    assert step.run.endswith(f"stock {proj}") and step.why == (
        "no stock.json in the project; pcbparts, jlcparts, jlcpcb, pcbparts-mouser can be asked"
    )
    assert step.read == '.claude/skills/procurement/SKILL.md, "Stock before routing"'
    assert step.done_when == "the last line starts with STOCK HELD"
    said = "R1, R2: 2 needed of RC0603FR-0710KL, and a has 0"
    line = {"refs": ["R1", "R2"], "qty": 2, "need": 2, "value": "10k", "footprint": "x"}
    line |= {"verdict": "fail", "said": said}
    none = {"state": "ok", "stock": 0, "offers": []}
    line["parts"] = [{"mpn": "RC0603FR-0710KL", "role": "primary", "answers": {"a": none}}]
    files = {
        p.name: hashlib.sha256(p.read_bytes()).hexdigest()
        for p in [*proj.glob("*.kicad_sch"), proj / "parts.csv"]
    }
    made = {"version": 3, "read": NOON.isoformat(), "boards": 1, "assembler": "", "order": ["a"]}
    made |= {"inputs": {"parts": ["parts.csv"], "files": files}, "lines": [line]}
    (proj / "stock.json").write_text(json.dumps(made), encoding="utf-8")
    step = guide.next_step(cli, str(proj), run_check=False)
    assert step.next.startswith("Choose a part a supplier has")
    assert step.why == f"STOCK short: {said}"
    # a record of the files there now with a line no source could judge does not hold the route back
    line["parts"][0]["answers"] = {"a": {"state": "timeout", "why": "no answer in 20 s"}}
    (proj / "stock.json").write_text(json.dumps(made), encoding="utf-8")
    assert guide.next_step(cli, str(proj), run_check=False).next.startswith("Route the board")


# ------------------------------------------------------------- the fixture board


def test_the_fixture_fail_stock_short_has_1_line_out_of_stock(tmp_path, capsys, monkeypatch):
    """tests/boards/fail-stock-short: the record of a run of 2026-12-10 for 100 boards, written from the
    invented answers of tests/samples/stock, with a key for Mouser and LCSC only. The capacitor is at
    Mouser and not at LCSC, the resistor is short at both, and both failed on the connector. Every
    number in the committed record is an invented one of those files: Via ships no vendor's data."""
    proj = tmp_path / "fail-stock-short"
    shutil.copytree(BOARDS / "fail-stock-short", proj)
    monkeypatch.setattr(stock, "send", never)
    cli = load_cli()
    code = stock.cmd_stock(stock_args(proj, judge=True), cli)
    out = capsys.readouterr().out.splitlines()
    assert code == 1
    assert out[0].startswith(
        "FAIL   stock      3 lines for 100 boards: 1 in stock, 1 short, 1 not judged; read 2026-12-10T"
    )
    no_key = (
        "digikey: no key (DIGIKEY_CLIENT_ID, DIGIKEY_CLIENT_SECRET is not set); {}"
        "nexar: no key (NEXAR_CLIENT_ID, NEXAR_CLIENT_SECRET is not set)"
    )
    assert out[1:4] == [
        f"       - R1, R2: 200 needed of RC0603FR-0710KL, and mouser has 0, lcsc has 12; {no_key.format('')}",
        "       - warning: J1: PREC003SAAN-RC: every source failed: "
        + no_key.format("mouser: timeout (no answer in 20 s); lcsc: server error (HTTP 503); "),
        "       - warning: C1: no approved alternate is named for CL10B104KB8NNNC",
    ]
    # the work list: the line no source judged, the pages to read, the command that hands it back
    assert out[-3].startswith("look up: J1 PREC003SAAN-RC, 100 needed: https://www.digikey.com/en/products/")
    assert out[-2] == (
        f"hand back: workcenter stock {proj} --seen <MPN> --at <site> --has <count|yes|no> --url <URL> "
        "--by agent|person"
    )
    assert out[-1].startswith("STOCK NOT HELD (1 short, 1 not judged): rc_divider  report ")
    # 12 resistors cover 5 boards: the record's numbers judged again for another count
    assert stock.cmd_stock(stock_args(proj, judge=True, boards=5), cli) == 0
    assert "STOCK HELD, 1 NOT JUDGED" in capsys.readouterr().out
    # the record's numbers are the invented ones of tests/samples/stock, as each adapter reads them
    kept = {tuple(n["refs"]): n["parts"][0]["answers"] for n in record(BOARDS / "fail-stock-short")["lines"]}
    mouser = Wire({"mouser": (200, {}, sample("mouser-partnumber.json"))})
    lcsc = Wire({"lcsc": (200, {}, sample("lcsc-keywordsearch.json"))})
    invented = {
        (("C1",), "mouser"): stock.Mouser().ask("CL10B104KB8NNNC", KEYS, mouser, AGENT)["offers"],
        (("R1", "R2"), "lcsc"): stock.Lcsc().ask("RC0603FR-0710KL", KEYS, lcsc, AGENT)["offers"],
    }
    held = {
        (refs, name): got["offers"]
        for refs, of in kept.items()
        for name, got in of.items()
        if got.get("offers")
    }
    assert held == invented and invented[("C1",), "mouser"][0]["stock"] == 1234
    assert all(
        got.get("stock", 0) == 0 for of in kept.values() for got in of.values() if not got.get("offers")
    )
    monkeypatch.setattr(stock, "now", lambda: NOON + datetime.timedelta(days=30))
    assert stock.cmd_stock(stock_args(proj, judge=True), cli) == 1
    assert (
        capsys.readouterr()
        .out.splitlines()[-1]
        .startswith("NOTHING JUDGED (the record is 30.5 days old, and 7 at the most are asked): rc_divider")
    )
