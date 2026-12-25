"""stock — each line of a board's parts list against the suppliers' stock, searched live at each run.

`workcenter stock <project>` reads the schematic's lines (kicad-cli's netlist, grouped by value and
footprint as `procure` groups them), takes each line's part number from the parts files, asks the
sources in order and writes `stock.json` in the project: for each line and each part of it, each
source's answer as it was read (stock, price breaks, least order, lead time, lifecycle, the supplier's
number and page, the time read) and the verdict for the line. The record is the user's own, kept on
their machine; each source is named as the source of its numbers. `workcenter stock <project> --judge`
and `workcenter gates` read that file and nothing else: no network, no engine. `--judge --boards N`
judges the recorded numbers for another count of boards.

A source is 1 object with a name, the environment variables it needs and `ask(mpn, env, send)`, which
returns an answer and never raises: `ok`, `not found`, or the name of what went wrong (`no key`,
`timeout`, `network error`, `rate limit`, `refused`, `server error`, `bad answer`). `send` is the 1
function that touches the network; a test hands in its own. A key is read from the environment and
never from a file (ee-agent-kit/docs/CONFIGURATION.md).

A line fails when a source answered and none has the quantity. It is not judged, never a pass, when
every source failed, when the record is older than the age asked (7 days by default), or when a file
the run read has changed. A part that the only source with the quantity calls obsolete, at its end of
life or not for new designs fails its line; where another source has the quantity the line passes
with a warning that names the source and its word, which `--strict` fails on. A parts row may name
alternates in its `Alternates` column. One counts only when it is approved: the project's ratings
facts name it, its kind, pins and value are the primary's, its tolerance is no wider and its
dielectric the same, and the ratings judgement with it in the primary's place holds everything it
holds with the primary. An alternate with no facts is not judged, and never approved. No approval
reads a body: a line that passes by an alternate warns that its land pattern is a person's check.

Standard library only, as the CLI is (AGENTS.md invariant 3); it runs no engine: `tools/workcenter` does.
"""

from __future__ import annotations

import collections
import datetime
import hashlib
import http.client
import json
import os
import re
import sys
import urllib.error
import urllib.parse
import urllib.request
from dataclasses import dataclass, field
from pathlib import Path

import clock
import decisions

SNAPSHOT = "stock.json"
VERSION = 3  # 2 held verdicts and no number of a source; 3 holds each answer as read, and the verdicts
MAX_AGE_DAYS = 7.0  # a snapshot older than this judges nothing; an order asks for 1
AGE_ENV = "WORKCENTER_STOCK_MAX_AGE"
ORDER_ENV = "WORKCENTER_STOCK_SOURCES"
TIMEOUT = 20  # seconds a source has for 1 answer
GIVE_UP = 3  # answers in a row that are a timeout, a network error or a server error: the source is left
ANSWERED = ("ok", "not found")  # the states that say what the source holds
# `unknown`: a list that holds parts in stock only does not name the part; that is no count of 0.
FAILED = (
    "no key",
    "timeout",
    "network error",
    "rate limit",
    "refused",
    "server error",
    "bad answer",
    "unknown",
)
# The states after which a source is not asked again in the run: each next answer would be the same.
ENDS_SOURCE = ("no key", "rate limit", "refused")
# A lifecycle a source names for a part that is on its way out, as the judgement warns of it.
LEAVING = ("nrnd", "last buy", "obsolete")


UNSENT = "the request was not sent: a header or the address holds a character HTTP refuses"


class Trouble(Exception):
    """What went wrong with 1 question to a source: 1 of FAILED, and the words to print beside it."""

    def __init__(self, state: str, why: str):
        super().__init__(f"{state}: {why}")
        self.state, self.why = state, why


def now() -> datetime.datetime:
    """The machine's clock in UTC, read at each call: the time an answer was read, and the time a
    snapshot's age is judged at. SOURCE_DATE_EPOCH pins neither: its value is a past day."""
    return datetime.datetime.fromtimestamp(clock.stamp(), datetime.UTC)


class _SameHost(urllib.request.HTTPRedirectHandler):
    """A redirect is followed only to the same scheme and host. urllib's own handler follows one to any
    host with every header the request carried (LCSC's key, DigiKey's bearer token) and takes that
    host's body as the source's answer; a redirect elsewhere comes back as its 3xx, which `refused`
    names."""

    def redirect_request(self, req, fp, code, msg, headers, newurl):
        old, new = urllib.parse.urlsplit(req.full_url), urllib.parse.urlsplit(newurl)
        if (old.scheme, old.netloc) != (new.scheme, new.netloc):
            return None
        return super().redirect_request(req, fp, code, msg, headers, newurl)


_OPENER: list = []  # built on the first request: building it at import reads the platform's certificates


def _urlopen(request: urllib.request.Request, timeout: float):
    if not _OPENER:
        _OPENER.append(urllib.request.build_opener(_SameHost))
    return _OPENER[0].open(request, timeout=timeout)


def send(method: str, url: str, headers: dict, body: bytes | None, agent: str) -> tuple[int, dict, bytes]:
    """1 HTTPS request: (status, headers with lower-case names, body). An HTTP error status is an
    answer and comes back as one; no answer at all is Trouble. A redirect to another host or scheme is
    not followed: its 3xx comes back."""
    try:
        request = urllib.request.Request(
            url, data=body, headers={"User-Agent": agent, **headers}, method=method
        )
        with _urlopen(request, timeout=TIMEOUT) as resp:
            return resp.status, {k.lower(): v for k, v in resp.headers.items()}, resp.read()
    except urllib.error.HTTPError as exc:
        return exc.code, {k.lower(): v for k, v in exc.headers.items()}, exc.read()
    except TimeoutError:
        raise Trouble("timeout", f"no answer in {TIMEOUT} s") from None
    except urllib.error.URLError as exc:
        if isinstance(exc.reason, TimeoutError):
            raise Trouble("timeout", f"no answer in {TIMEOUT} s") from None
        raise Trouble("network error", " ".join(str(exc.reason).split())) from None
    except OSError as exc:
        raise Trouble("network error", " ".join(str(exc).split())) from None
    except (ValueError, http.client.HTTPException):
        # http.client refuses a header with a line break in it, and its message holds the header's
        # value: a key. The words here are fixed, and the exception's are never printed.
        raise Trouble("network error", UNSENT) from None


def refused(status: int, headers: dict) -> None:
    """Raise the Trouble an HTTP status names; a status that carries an answer raises nothing. A 3xx is
    a redirect `send` did not follow: the host it names is said, never its address, which may hold a
    key (Mouser's does)."""
    if 300 <= status < 400:  # noqa: PLR2004
        host = urllib.parse.urlsplit(str(headers.get("location", ""))).hostname or "no host"
        raise Trouble("bad answer", f"HTTP {status}: a redirect to {host}, not followed")
    if status == 429:
        after = headers.get("retry-after", "")
        raise Trouble("rate limit", "HTTP 429" + (f", retry after {after} s" if after else ""))
    if status in (401, 403):
        raise Trouble("refused", f"HTTP {status}: the source does not take the key")
    if status >= 500:
        raise Trouble("server error", f"HTTP {status}")
    if status >= 400 and status != 404:
        raise Trouble("bad answer", f"HTTP {status}")


def read_json(body: bytes) -> object:
    try:
        return json.loads(body.decode("utf-8"))
    except (UnicodeDecodeError, ValueError):
        raise Trouble("bad answer", "the body is no JSON") from None


def whole(value: object) -> int | None:
    """A count as a source writes it: 1200, "1200", "1,200", "1200 In Stock". None for anything else."""
    if isinstance(value, bool):
        return None
    if isinstance(value, (int, float)):
        return int(value)
    found = re.match(r"\s*(\d[\d,]*)", value) if isinstance(value, str) else None
    return int(found.group(1).replace(",", "")) if found else None


def price(value: object) -> str | None:
    """A unit price as text of digits, whatever currency sign and thousands mark the source writes."""
    if isinstance(value, bool):
        return None
    if isinstance(value, (int, float)):
        return f"{value:.10g}"
    found = re.search(r"\d[\d,]*(?:\.\d+)?", value) if isinstance(value, str) else None
    return found.group(0).replace(",", "") if found else None


def lifecycle(*words: object) -> str:
    """A source's words for a part's status as 1 of: active, nrnd, last buy, obsolete, or '' when it
    says nothing this reads."""
    text = " ".join(str(w) for w in words if isinstance(w, str)).lower()
    for said, word in (
        ("obsolete", "obsolete"),
        ("discontinued", "obsolete"),
        ("end of life", "obsolete"),
        ("eol", "obsolete"),
        ("last time buy", "last buy"),
        ("not for new", "nrnd"),
        ("not recommended", "nrnd"),
        ("nrnd", "nrnd"),
        ("active", "active"),
        ("production", "active"),
    ):
        if said in text:
            return word
    return ""


def same(a: object, b: str) -> bool:
    """Whether a source's part number is the one asked for: letter case and outer spaces apart."""
    return isinstance(a, str) and a.strip().upper() == b.strip().upper()


def answer(
    state: str, why: str = "", offers: list[dict] | None = None, body: bytes | None = None, request: str = ""
) -> dict:
    """1 source's answer for 1 part number, as the snapshot holds it. `stock` is the most 1 offer
    holds: 2 offers of 1 part (a reel, a cut tape) may count the same pieces. `id` is the source's own
    number for the answer where it gives one, else the SHA256 of the body."""
    out: dict = {"state": state, "read": now().isoformat(timespec="seconds")}
    if why:
        out["why"] = why
    if body is not None:
        out["id"] = request or "sha256:" + hashlib.sha256(body).hexdigest()
        out["sha256"] = hashlib.sha256(body).hexdigest()
    if state == "ok":
        out["stock"] = max((o["stock"] for o in offers or []), default=0)
        out["offers"] = offers or []
    return out


class Source:
    """A supplier's official API. `needs` names the environment variables that hold its key."""

    name = ""
    needs: tuple[str, ...] = ()
    cost = ""
    limits = ""
    cache_hours = 0  # how long the machine's cache holds an answer of a source that needs no key

    def missing(self, env: dict) -> list[str]:
        return [n for n in self.needs if not env.get(n)]

    def unusable(self, env: dict) -> list[str]:
        """The variables whose value is no key as it stands: one pasted with its line break, a space
        at an end, a control character. Such a value is named by its variable and sent nowhere."""
        return [
            n
            for n in self.needs
            if env.get(n) and (env[n] != env[n].strip() or any(ord(c) < 32 or ord(c) == 127 for c in env[n]))
        ]

    def hidden(self, why: str, env: dict) -> str:
        """`why` with each key of this source replaced by its variable's name: whatever a source or a
        library puts into its words, no reason that is printed or kept holds a key. A value under 8
        characters is no key any source gives out, and may be a word of the reason itself."""
        for name in sorted(self.needs, key=lambda n: -len(env.get(n) or "")):
            if len(env.get(name) or "") >= 8:
                why = why.replace(env[name], f"<{name}>")
        return why

    def prepare(self, mpns: list[str], env: dict, call) -> None:
        """Before the first part: a source that answers many parts in 1 request asks here."""

    def skip(self, mpn: str, need: int, answers: dict, run) -> str:
        """Why the source is not asked for a part, given the answers of the sources before it: ''
        when it is asked."""
        return ""

    def ask(self, mpn: str, env: dict, send_fn, agent: str) -> dict:
        """The answer for 1 part number. Never raises: what went wrong is the answer's state."""
        absent = self.missing(env)
        if absent:
            return answer("no key", f"{', '.join(absent)} is not set")
        broken = self.unusable(env)
        if broken:
            return answer("no key", f"{', '.join(broken)} holds a line break, a space or a control character")
        try:
            return self.read(mpn, env, lambda m, u, h, b=None: send_fn(m, u, h, b, agent))
        except Trouble as exc:
            return answer(exc.state, self.hidden(exc.why, env))
        except Exception as exc:
            # An answer of a shape no schema writes (a text where an object stands). The exception's
            # own words may hold a piece of the answer, so only its kind is named.
            return answer("bad answer", f"the answer is not as its schema writes it ({type(exc).__name__})")

    def read(self, mpn: str, env: dict, call) -> dict:
        raise NotImplementedError


class DigiKey(Source):
    """Digi-Key Product Information API v4: OAuth 2 client credentials, then KeywordSearch, whose
    `ExactMatches` and `Products` are read for the part number asked. ProductDetails is not used: its
    document asks a 2-legged caller for X-DIGIKEY-Account-Id, and KeywordSearch's does not."""

    name = "digikey"
    needs = ("DIGIKEY_CLIENT_ID", "DIGIKEY_CLIENT_SECRET")
    cost = "no fee stated; a Digi-Key API organization and a production app"
    limits = "120 a minute and 1000 a day"
    host = "https://api.digikey.com"

    def __init__(self) -> None:
        self.token = ""

    def read(self, mpn: str, env: dict, call) -> dict:
        if not self.token:
            form = urllib.parse.urlencode(
                {
                    "client_id": env["DIGIKEY_CLIENT_ID"],
                    "client_secret": env["DIGIKEY_CLIENT_SECRET"],
                    "grant_type": "client_credentials",
                }
            ).encode()
            status, headers, body = call(
                "POST",
                f"{self.host}/v1/oauth2/token",
                {"Content-Type": "application/x-www-form-urlencoded"},
                form,
            )
            refused(status, headers)
            token = read_json(body)
            if status != 200 or not isinstance(token, dict) or not isinstance(token.get("access_token"), str):
                raise Trouble("bad answer", f"HTTP {status}: the token answer holds no access_token")
            self.token = token["access_token"]
        currency = env.get("DIGIKEY_LOCALE_CURRENCY") or "USD"
        headers = {
            "Authorization": f"Bearer {self.token}",
            "X-DIGIKEY-Client-Id": env["DIGIKEY_CLIENT_ID"],
            "X-DIGIKEY-Locale-Site": env.get("DIGIKEY_LOCALE_SITE") or "US",
            "X-DIGIKEY-Locale-Language": "en",
            "X-DIGIKEY-Locale-Currency": currency,
            "Content-Type": "application/json",
            "Accept": "application/json",
        }
        if env.get("DIGIKEY_ACCOUNT_ID"):
            headers["X-DIGIKEY-Account-Id"] = env["DIGIKEY_ACCOUNT_ID"]
        # Digi-Key's FAQ: "Keyword search data is cached and may be up to 24 hours stale. Please use
        # ProductDetails for real time pricing and availability." Its Swagger asks a 2-legged caller of
        # ProductDetails for X-DIGIKEY-Account-Id: with the account's id set, ProductDetails is used.
        details = bool(env.get("DIGIKEY_ACCOUNT_ID"))
        if details:
            path = f"/products/v4/search/{urllib.parse.quote(mpn, safe='')}/productdetails"
            status, answered, body = call("GET", self.host + path, headers)
        else:
            ask = json.dumps({"Keywords": mpn, "Limit": 10, "Offset": 0}).encode()
            status, answered, body = call("POST", f"{self.host}/products/v4/search/keyword", headers, ask)
        via = "ProductDetails" if details else "KeywordSearch, which may be 24 h stale"
        refused(status, answered)
        request = answered.get("x-digikey-request-id", "")
        if status == 404:
            return {**answer("not found", "", body=body, request=request), "via": via}
        data = read_json(body)
        found = [data.get("Product")] if details and isinstance(data, dict) else None
        if found is None and isinstance(data, dict) and isinstance(data.get("Products", []), list):
            found = [*(data.get("ExactMatches") or []), *(data.get("Products") or [])]
        if found is None:
            raise Trouble("bad answer", "the answer holds no Product and no Products")
        offers = []
        for product in found:
            if not isinstance(product, dict) or not same(product.get("ManufacturerProductNumber"), mpn):
                continue
            if any(o["url"] == product.get("ProductUrl", "") for o in offers):
                continue  # a product of ExactMatches stands in Products too
            maker = (product.get("Manufacturer") or {}).get("Name", "")
            life = lifecycle(
                "discontinued" if product.get("Discontinued") else "",
                "end of life" if product.get("EndOfLife") else "",
                (product.get("ProductStatus") or {}).get("Status", ""),
            )
            total = whole(product.get("QuantityAvailable")) or 0
            weeks = product.get("ManufacturerLeadWeeks")
            base = {
                "mpn": product["ManufacturerProductNumber"],
                "manufacturer": maker,
                "currency": currency,
                "lifecycle": life,
                "lead": f"{weeks} weeks" if weeks else "",
                "url": product.get("ProductUrl", ""),
            }
            variations = [v for v in product.get("ProductVariations") or [] if isinstance(v, dict)]
            for variation in variations:
                breaks = [
                    [whole(b.get("BreakQuantity")), price(b.get("UnitPrice"))]
                    for b in variation.get("StandardPricing") or []
                    if isinstance(b, dict)
                ]
                held = whole(variation.get("QuantityAvailableforPackageType"))
                offers.append(
                    {
                        **base,
                        "sku": variation.get("DigiKeyProductNumber", ""),
                        "stock": total if held is None else held,
                        "breaks": [b for b in breaks if b[0] and b[1] is not None],
                        "pack": (variation.get("PackageType") or {}).get("Name", ""),
                        "moq": whole(variation.get("MinimumOrderQuantity")),
                    }
                )
            if not variations:
                offers.append({**base, "sku": "", "stock": total, "breaks": []})
        if not offers:
            return {**answer("not found", "", body=body, request=request), "via": via}
        return {**answer("ok", "", offers, body, request), "via": via}


IN_STOCK_RE = re.compile(r"\s*(\d[\d,]*)\s+in\s+stock\b", re.I)


class Mouser(Source):
    """Mouser Search API: a search by part number with the key in the query."""

    name = "mouser"
    needs = ("MOUSER_API_KEY",)
    cost = "no fee stated; a Mouser account, and the key comes by email"
    limits = "30 a minute and 1000 a day, as a search engine quotes Mouser's page; the page was not read"
    host = "https://api.mouser.com"

    def read(self, mpn: str, env: dict, call) -> dict:
        query = urllib.parse.urlencode({"apiKey": env["MOUSER_API_KEY"]})
        ask = {"SearchByPartRequest": {"mouserPartNumber": mpn, "partSearchOptions": "Exact"}}
        status, headers, body = call(
            "POST",
            f"{self.host}/api/v1/search/partnumber?{query}",
            {"Content-Type": "application/json", "Accept": "application/json"},
            json.dumps(ask).encode(),
        )
        refused(status, headers)
        data = read_json(body)
        if not isinstance(data, dict):
            raise Trouble("bad answer", "the answer is no object")
        errors = [e for e in data.get("Errors") or [] if isinstance(e, dict)]
        if errors:
            code = str(errors[0].get("Code") or "")
            words = " ".join(str(errors[0].get("Message") or code).split())
            if "toomany" in code.lower() or "maxcall" in code.lower() or "too many" in words.lower():
                raise Trouble("rate limit", words)
            if "invalid" in code.lower() or "key" in words.lower():
                raise Trouble("refused", words)
            raise Trouble("bad answer", words)
        results = data.get("SearchResults")
        if status == 404 or not isinstance(results, dict):
            raise Trouble("bad answer", f"HTTP {status}: the answer holds no SearchResults")
        offers = []
        for part in results.get("Parts") or []:
            if not isinstance(part, dict) or not same(part.get("ManufacturerPartNumber"), mpn):
                continue
            # `Availability` is a text for a person: "1,234 In Stock", and "2500 On Order" for pieces
            # nobody can buy yet. Only the first form is a count of the shelf.
            held = whole(part.get("AvailabilityInStock"))
            if held is None:
                text = part.get("Availability")
                shelf = IN_STOCK_RE.match(text) if isinstance(text, str) else None
                held = whole(shelf.group(1)) if shelf else 0
            breaks = [
                [whole(b.get("Quantity")), price(b.get("Price"))]
                for b in part.get("PriceBreaks") or []
                if isinstance(b, dict)
            ]
            currency = next(
                (b.get("Currency") for b in part.get("PriceBreaks") or [] if isinstance(b, dict)), ""
            )
            offers.append(
                {
                    "sku": part.get("MouserPartNumber", ""),
                    "mpn": part["ManufacturerPartNumber"],
                    "manufacturer": part.get("Manufacturer", ""),
                    "stock": held,
                    "breaks": [b for b in breaks if b[0] and b[1] is not None],
                    "currency": currency or "",
                    "lifecycle": lifecycle(
                        "discontinued" if str(part.get("IsDiscontinued")).lower() == "true" else "",
                        part.get("LifecycleStatus"),
                    ),
                    "moq": whole(part.get("Min")),
                    "multiple": whole(part.get("Mult")),
                    "lead": part.get("LeadTime") or "",
                    "suggested": str(part.get("SuggestedReplacement") or "").strip(),
                    "url": part.get("ProductDetailUrl", ""),
                }
            )
        if not offers:
            return answer("not found", "", body=body)
        suggested = [o.pop("suggested") for o in offers]
        return {**answer("ok", "", offers, body), "suggested": [x for x in dict.fromkeys(suggested) if x]}


class Nexar(Source):
    """Nexar's supply API (Octopart's data): OAuth 2 client credentials, then 1 GraphQL query,
    `supMultiMatch`, which matches a part number exactly. Only the offers of authorized sellers count."""

    name = "nexar"
    needs = ("NEXAR_CLIENT_ID", "NEXAR_CLIENT_SECRET")
    cost = "100 matched parts free, once; then a paid plan (2000 parts a month and up)"
    limits = "a plan's count of matched parts; a call ends after 90 s"
    QUERY = (
        'query Stock($q: [SupPartMatchQuery!]!) { supMultiMatch(queries: $q, country: "US", '
        'currency: "USD") { hits error parts { mpn manufacturer { name } sellers { company { name } '
        "isAuthorized offers { sku inventoryLevel moq clickUrl prices { quantity price currency } } } } } }"
    )

    def __init__(self) -> None:
        self.token = ""

    def read(self, mpn: str, env: dict, call) -> dict:
        if not self.token:
            form = urllib.parse.urlencode(
                {
                    "grant_type": "client_credentials",
                    "client_id": env["NEXAR_CLIENT_ID"],
                    "client_secret": env["NEXAR_CLIENT_SECRET"],
                    "scope": "supply.domain",
                }
            ).encode()
            status, headers, body = call(
                "POST",
                "https://identity.nexar.com/connect/token",
                {"Content-Type": "application/x-www-form-urlencoded"},
                form,
            )
            if status == 400:
                raise Trouble("refused", "HTTP 400 from the token endpoint: the source does not take the key")
            refused(status, headers)
            token = read_json(body)
            if not isinstance(token, dict) or not isinstance(token.get("access_token"), str):
                raise Trouble("bad answer", f"HTTP {status}: the token answer holds no access_token")
            self.token = token["access_token"]
        ask = {"query": self.QUERY, "variables": {"q": [{"mpn": mpn, "limit": 3}]}}
        status, headers, body = call(
            "POST",
            "https://api.nexar.com/graphql",
            {"Authorization": f"Bearer {self.token}", "Content-Type": "application/json"},
            json.dumps(ask).encode(),
        )
        refused(status, headers)
        data = read_json(body)
        if not isinstance(data, dict):
            raise Trouble("bad answer", "the answer is no object")
        extensions = data.get("extensions")
        request = str(extensions.get("requestId") or "") if isinstance(extensions, dict) else ""
        if data.get("errors"):
            first = data["errors"][0] if isinstance(data["errors"], list) else {}
            words = " ".join(str(first.get("message", "") if isinstance(first, dict) else first).split())
            if "limit" in words.lower():
                raise Trouble("rate limit", words)
            raise Trouble("bad answer", words or "errors")
        try:
            matches = data["data"]["supMultiMatch"] or []
            parts = [p for m in matches for p in m.get("parts") or []]
        except (KeyError, TypeError, AttributeError):
            raise Trouble("bad answer", "the answer holds no data.supMultiMatch") from None
        offers = []
        for part in parts:
            if not isinstance(part, dict) or not same(part.get("mpn"), mpn):
                continue
            for seller in part.get("sellers") or []:
                if not seller.get("isAuthorized"):
                    continue
                for offer in seller.get("offers") or []:
                    prices = [p for p in offer.get("prices") or [] if isinstance(p, dict)]
                    breaks = [[whole(p.get("quantity")), price(p.get("price"))] for p in prices]
                    offers.append(
                        {
                            "sku": offer.get("sku", ""),
                            "mpn": part["mpn"],
                            "manufacturer": (part.get("manufacturer") or {}).get("name", ""),
                            "seller": (seller.get("company") or {}).get("name", ""),
                            "stock": whole(offer.get("inventoryLevel")) or 0,
                            "breaks": [b for b in breaks if b[0] and b[1] is not None],
                            "currency": next((p["currency"] for p in prices if p.get("currency")), ""),
                            "lifecycle": "",
                            "moq": whole(offer.get("moq")),
                            "url": offer.get("clickUrl", ""),
                        }
                    )
        if not offers:
            return answer("not found", "", body=body, request=request)
        return answer("ok", "", offers, body, request)


class Lcsc(Source):
    """LCSC's API for agents, version 2: 4 headers (key, nonce, timestamp, signature), then a keyword
    search read for the part number asked. The signature is the SHA-256 of the key, the nonce, the
    secret and the timestamp, then the request's own parameters by name, as LCSC's page writes it."""

    name = "lcsc"
    needs = ("LCSC_API_KEY", "LCSC_API_SECRET")
    cost = "free; LCSC reviews each application (5 to 7 business days) and lists the caller's IP address"
    limits = "200 a minute and 10000 a day"
    host = "https://api.lcsc.com"
    # LCSC's own codes in the answer's `code`, as its page lists them
    CODES = {
        429: ("rate limit", "the minute's count is spent"),
        430: ("rate limit", "the day's count is spent"),
        4003: ("refused", "LCSC does not take the key"),
        5002: ("refused", "this IP address is not on the key's list"),
        5003: ("refused", "the key has no permission for the call"),
    }

    def signature(self, key: str, secret: str, nonce: str, timestamp: str, params: dict) -> str:
        text = f"key={key}&nonce={nonce}&secret={secret}&timestamp={timestamp}"
        text += "".join(f"&{k}={urllib.parse.quote_plus(str(v))}" for k, v in sorted(params.items()))
        return hashlib.sha256(text.encode()).hexdigest()

    def read(self, mpn: str, env: dict, call) -> dict:
        key, secret = env["LCSC_API_KEY"], env["LCSC_API_SECRET"]
        nonce, timestamp = hashlib.sha256(os.urandom(16)).hexdigest()[:16], str(int(clock.stamp()))
        params = {"keyword": mpn, "limit": 20}
        status, headers, body = call(
            "GET",
            f"{self.host}/rest/api/agent/product/v1/keywordsearch?{urllib.parse.urlencode(params)}",
            {
                "key": key,
                "nonce": nonce,
                "timestamp": timestamp,
                "signature": self.signature(key, secret, nonce, timestamp, params),
                "Accept": "application/json",
            },
        )
        if status == 430:
            raise Trouble("rate limit", "HTTP 430: the day's count is spent")
        refused(status, headers)
        data = read_json(body)
        if not isinstance(data, dict):
            raise Trouble("bad answer", "the answer is no object")
        code = data.get("code")
        if code in self.CODES:
            state, why = self.CODES[code]
            raise Trouble(state, f"code {code}: {why}")
        result = data.get("result")
        if code != 200 or not isinstance(result, dict):
            raise Trouble("bad answer", f"code {code}: {' '.join(str(data.get('message', '')).split())}")
        offers = []
        for product in result.get("products") or []:
            if not isinstance(product, dict) or not same(product.get("manufacturerProductNumber"), mpn):
                continue
            prices = product.get("productPrice") or {}
            breaks = [
                [whole(b.get("breakQuantity")), price(b.get("unitPrice"))]
                for b in prices.get("standardPricing") or []
                if isinstance(b, dict)
            ]
            offers.append(
                {
                    "sku": product.get("lcscProductNumber", ""),
                    "mpn": product["manufacturerProductNumber"],
                    "manufacturer": (product.get("manufacturer") or {}).get("name", ""),
                    "stock": whole(prices.get("quantityAvailable")) or 0,
                    "breaks": [b for b in breaks if b[0] and b[1] is not None],
                    "currency": prices.get("currency", ""),
                    "lifecycle": "",
                    "pack": product.get("packageType") or "",
                    "moq": whole(product.get("minimumOrderQuantity")),
                    "multiple": whole(product.get("incrementQuantity")),
                    "url": product.get("productDetailURL", ""),
                }
            )
        return answer("ok", "", offers, body) if offers else answer("not found", "", body=body)


@dataclass
class Assembler:
    """An assembler a project may name: the source that reads its own shelves, and what it says of a
    part it must buy in."""

    name: str
    sources: tuple[str, ...]
    buy_in: str


def sources() -> dict[str, Source]:
    """A run's sources by name, each with no token yet: the 4 that take a key, then those of
    tools/stockopen.py, which need none."""
    import stockopen

    keyed = (DigiKey(), Mouser(), Lcsc(), Nexar())
    free = (stockopen.PcbParts(), stockopen.Jlcparts(), stockopen.Jlcpcb(), stockopen.PcbPartsMouser())
    return {s.name: s for s in (*keyed, *free)}


# The line a run prints, and its report holds, for each source that answered: each source is named as
# the source of its numbers. The record is the user's own, kept on their machine.
ATTRIBUTION = {
    "digikey": "stock, prices and status marked digikey are DigiKey's data, from the DigiKey API",
    "mouser": "stock, prices and status marked mouser are Mouser's data, from the Mouser Search API",
    "lcsc": "stock and prices marked lcsc are LCSC's data, from the LCSC API",
    "nexar": "stock and prices marked nexar are from the Nexar API (Octopart's data)",
    "pcbparts": "stock and prices marked pcbparts are JLCPCB's parts library as pcbparts.dev lists it daily",
    "jlcparts": "C-numbers marked jlcparts are from the jlcparts index, a third party's copy of JLCPCB's "
    "parts list",
    "jlcpcb": "stock marked jlcpcb is JLCPCB's own count, read from its parts library",
    "pcbparts-mouser": "stock and prices marked pcbparts-mouser are Mouser's data, read through pcbparts.dev",
}
# An official API is asked first where its key is set (the owner's word of 2026-12-10: "if the
# official works then use them"). With no key the 3 sources that need none still run. Nexar is the
# last of the keyed: each part it matches counts against a paid plan.
# `jlcparts` is the finder for a part `pcbparts` gave no C-number for: with one known it asks nobody.
DEFAULT_ORDER = ("digikey", "mouser", "lcsc", "nexar", "pcbparts", "jlcparts", "jlcpcb", "pcbparts-mouser")
FINDER = "jlcparts"  # asked for every part of an assembler's run, as the assembler's own sources are
# JLCPCB's assembly stock is its own parts library's, read by `jlcpcb` live for a thin line and listed
# daily by `pcbparts`. LCSC's shop stock is another pool and says nothing of it. The delay is JLCPCB's
# help page "How to use JLCPCB Global Sourcing Parts Service", read 2026-12-10; its page "PCBA Parts
# Sourcing Instruction" says 9 to 15 days.
ASSEMBLERS: dict[str, Assembler] = {
    "jlcpcb": Assembler(
        "JLCPCB",
        ("jlcpcb", "pcbparts"),
        "JLCPCB buys it in, 1 to 3 business days of review and 9 to 20 of purchasing by its Global "
        "Sourcing page",
    )
}


def order_of(text: str | None, known: dict[str, Source]) -> list[str]:
    """The sources a run asks, in order: `--sources`, else WORKCENTER_STOCK_SOURCES, else every one."""
    if not text:
        return [n for n in DEFAULT_ORDER if n in known]
    names = [n.strip().lower() for n in text.split(",") if n.strip()]
    unknown = [n for n in names if n not in known]
    if unknown or not names or len(set(names)) != len(names):
        raise ValueError(f"sources are named once each, from {', '.join(known)}: {text!r} is not such a list")
    return names


# ---------------------------------------------------------------- the lines of a board


def natural(ref: str) -> tuple:
    return tuple(int(p) if p.isdigit() else p for p in re.findall(r"\d+|\D+", ref))


@dataclass
class Line:
    refs: list[str]
    qty: int  # per board
    value: str
    footprint: str
    row: object | None  # the parts row (the CLI's PartRow), or None when no row names the line
    why: str = ""  # why nothing is asked for the line, when nothing is


def lines_of(net, rows: list) -> list[Line]:
    """The board's lines as `procure` groups them (value and footprint, parts out of the BOM and parts
    not fitted left out), then the rows of items off the board. Each takes the first row that names
    its value and footprint."""
    groups: dict[tuple[str, str], list[str]] = {}
    for ref, part in net.parts.items():
        if part.in_bom:
            groups.setdefault((part.value, part.footprint), []).append(ref)
    out = []
    for (value, footprint), refs in sorted(groups.items(), key=lambda g: natural(min(g[1], key=natural))):
        row = next((r for r in rows if r.footprint and (r.value, r.footprint) == (value, footprint)), None)
        out.append(Line(sorted(refs, key=natural), len(refs), value, footprint, row))
    out += [Line([], r.qty, r.value, "", r) for r in rows if not r.footprint]
    for line in out:
        if line.row is None:
            line.why = "no row of the parts files names it"
        elif not line.row.buys:
            line.why = "nothing to buy: copper"
        elif line.row.mpn.lower().startswith("bare board"):
            line.why = "nothing to ask: the bare board"
        elif not line.row.mpn:
            line.why = "its row names no part number"
    return out


# ---------------------------------------------------------------- an alternate's approval

# What a part is, where its facts state it. A rating (volts, watts, a dielectric's curve) is not here: the
# ratings judgement holds each to the board.
VALUE_KEYS = ("ohms", "farads", "henries", "hertz", "farads_load", "family")
VALUE_OF = {"resistor": "ohms", "capacitor": "farads", "inductor": "henries", "crystal": "hertz"}
PIN_KEYS = ("pins", "diodes", "transistors", "terminals")


def _pinout(data: dict) -> dict:
    """What a facts entry says of where each pin is: an IC's or a connector's pins by number with name
    and role, a diode's and a transistor's ends, a crystal's pads."""
    out: dict = {}
    for pin in data.get("pins") or []:
        for number in pin["numbers"]:
            out[f"pin {number}"] = (re.sub(r"[^a-z0-9+-]", "", pin["name"].lower()), pin["role"])
    for key in PIN_KEYS[1:]:
        if key in data:
            held = data[key]["pads"] if key == "terminals" else data[key]
            out[key] = json.dumps(held, sort_keys=True)
    return out


def approve(ratings, net, mpns: dict, facts: list, asked, pack, refs: list[str], alternate: str) -> tuple:
    """Whether an alternate is a drop-in for the primary on the parts `refs`: ("yes" | "no" | "not
    judged", why). `asked` is the project's ratings.json as ratings reads it, or None when the project
    has none; `pack` its rule pack. Nothing here reads a package drawing, and the facts state no body:
    the alternate stands on the primary's parts row, which names 1 footprint for both. Its pins are
    held to the primary's, its tolerance to be no wider and its dielectric to be the same; the land
    pattern is a person's check, and a line that passes by an alternate says so (judge_line)."""
    if asked is None:
        return "not judged", "the project has no ratings.json, so nothing holds it to the primary's ratings"
    ref = refs[0]
    part = net.parts[ref]
    primary = mpns.get(ref, "")
    try:
        mine = ratings.facts_of(facts, part, primary) if primary else None
        its = ratings.facts_of(facts, part, alternate)
    except ValueError as exc:
        return "not judged", str(exc)
    if its is None:
        return "not judged", "no facts entry names it: write one from its datasheet"
    if mine is None:
        return "not judged", f"no facts entry names the primary {primary}, so nothing says what to hold it to"
    if its.kind != mine.kind:
        return "no", f"its facts say {its.kind}, and the primary's {mine.kind}"
    a, b = _pinout(mine.data), _pinout(its.data)
    if a != b:
        where = next(k for k in sorted(set(a) | set(b)) if a.get(k) != b.get(k))
        return "no", f"its {where} is not the primary's: {b.get(where, 'none')} for {a.get(where, 'none')}"
    # Via reads no value out of a part number: a kind that has a value is held to the one its facts state
    asked_key = next((key for kind, key in VALUE_OF.items() if mine.kind.startswith(kind)), None)
    if asked_key and (asked_key not in mine.data or asked_key not in its.data):
        without = primary if asked_key not in mine.data else alternate
        return (
            "not judged",
            f"the facts of {without} state no {asked_key}, so nothing holds its value to the primary's",
        )
    for key in VALUE_KEYS:
        if mine.data.get(key) != its.data.get(key):
            ours, theirs = mine.data.get(key, "not stated"), its.data.get(key, "not stated")
            return "no", f"its {key} is {theirs}, the primary's {ours}"
    held = ["kind", "pins", "value"]
    if "tolerance" in mine.data:
        ours, theirs = mine.data["tolerance"], its.data.get("tolerance")
        if theirs is None:
            return (
                "not judged",
                f"the facts of {alternate} state no tolerance, so nothing holds it to the primary's {ours:g}",
            )
        if theirs > ours:
            return "no", f"its tolerance is {theirs:g}, wider than the primary's {ours:g}"
        held.append("tolerance")
    if "dielectric" in mine.data or "dielectric" in its.data:
        ours, theirs = mine.data.get("dielectric", "not stated"), its.data.get("dielectric", "not stated")
        if ours != theirs:
            return "no", f"its dielectric is {theirs}, the primary's {ours}"
        held.append("dielectric")
    try:
        base = ratings.judge(net, mpns, facts, asked, pack)
        swapped = ratings.judge(net, {**mpns, **dict.fromkeys(refs, alternate)}, facts, asked, pack)
    except ValueError as exc:
        return "no", f"ratings refuses the board with it: {exc}"
    open_ = collections.Counter((f.status, f.part, f.rule) for f in base.findings if f.status != "hold")
    for finding in swapped.findings:
        key = (finding.status, finding.part, finding.rule)
        if finding.status == "hold":
            continue
        if not open_[key]:
            return "no", f"with it, ratings says: {finding.line}"
        open_[key] -= 1
    return (
        "yes",
        f"its {', '.join(held[:-1])} and {held[-1]} are the primary's"
        f"{' or tighter' if 'tolerance' in held else ''}, and ratings holds with it what it holds with "
        f"{primary}; its body was not read: check the land pattern",
    )


# ---------------------------------------------------------------- the files a snapshot speaks of


def sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def input_files(ratings, cli, project_dir: Path, parts: list[Path], alternates: bool) -> dict[str, Path]:
    """The files a snapshot is of, each by its path from the project's folder: the schematics and the
    parts files, and for a snapshot that names an alternate what its approval read: ratings.json, the
    pack it names (`pack:<name>` for one of Via's) and every facts file."""
    files = sorted(project_dir.glob("*.kicad_sch")) + list(parts)
    shipped: dict[str, Path] = {}
    stated = project_dir / "ratings.json"
    if alternates and stated.is_file():
        files.append(stated)
        try:
            name = json.loads(stated.read_text(encoding="utf-8")).get("pack")
            packs = cli.SRC_DIR / "rules" / "ratings"
            found = ratings.find_pack(name, project_dir, packs)
            # A pack of Via lies in the install, at another path from each checkout of the project: it
            # goes by its name, and its bytes are held all the same.
            if found.parent == packs:
                shipped[f"pack:{found.stem}"] = found
            else:
                files.append(found)
        except (OSError, ValueError, AttributeError, TypeError):
            pass
        library = ratings.find_facts(project_dir)
        files += sorted(library.glob("*.json")) if library else []
    return {**{os.path.relpath(f, project_dir): f for f in files}, **shipped}


def changed(inputs: dict, files: dict[str, Path]) -> str:
    """The first file of a snapshot that is not there now as it was read, or that is new: '' when the
    snapshot speaks of the files there now."""
    for rel, digest in inputs.items():
        path = files.get(rel)
        if path is None or not path.is_file():
            return f"{rel} is gone since the record"
        try:
            if sha256(path) != digest:
                return f"{rel} changed after the record"
        except OSError as exc:
            return f"{rel} cannot be read: {exc.strerror}"
    return next((f"{rel} is new since the record" for rel in files if rel not in inputs), "")


# ---------------------------------------------------------------- reading the sources


@dataclass
class Run:
    """1 run's questions: which sources it asks, which it has left, and how many answers each gave."""

    known: dict[str, Source]
    order: list[str]
    env: dict
    send_fn: object
    agent: str
    always: tuple[str, ...] = ()  # the assembler's sources: asked for every part, whoever else has it
    every: bool = False  # ask every source for every part
    left: dict[str, str] = field(default_factory=dict)  # a source the run stopped asking, and why
    streak: dict[str, int] = field(default_factory=dict)
    asked: dict[str, int] = field(default_factory=dict)
    requests: dict[str, int] = field(default_factory=dict)  # a batch source's requests of the run
    wanted: list[str] = field(default_factory=list)  # the part numbers of the board's lines
    codes: dict[str, str] = field(default_factory=dict)  # a part's C-number, from its parts row
    cache: object | None = None  # stockopen.Cache, or None for a run that keeps none

    def call(self, method: str, url: str, headers: dict, body: bytes | None = None):
        return self.send_fn(method, url, headers, body, self.agent)

    def prepare(self, mpns: list[str]) -> None:
        """Each source that answers many parts in 1 request, asked once for those the cache lacks."""
        self.wanted = list(dict.fromkeys(mpns))
        for name in self.order:
            source = self.known[name]
            ask = [m for m in mpns if not (self.cache and self.cache.get(source, m))]
            if ask and not source.missing(self.env) and type(source).prepare is not Source.prepare:
                source.prepare(ask, self.env, self.call)
                self.requests[name] = -(-len(dict.fromkeys(ask)) // 50)

    def ask(self, mpn: str, need: int) -> tuple[dict, bool]:
        """Each source's answer for 1 part, and whether one has the quantity. After the first that has
        it, only the assembler's sources are asked."""
        answers: dict[str, dict] = {}
        has = False
        for name in self.order:
            if name in self.left:
                answers[name] = {
                    "state": self.left[name].split(":")[0],
                    "why": self.left[name].partition(": ")[2],
                }
                continue
            if has and not self.every and name not in self.always:
                answers[name] = {"state": "not asked", "why": "a source before it has the quantity"}
                continue
            source = self.known[name]
            if not source.missing(self.env):
                why = source.skip(mpn, need, answers, self)
                if why:
                    answers[name] = {"state": "not asked", "why": why}
                    continue
            got = self.cache.get(source, mpn) if self.cache else None
            if got is None:
                got = source.ask(mpn, self.env, self.send_fn, self.agent)
                self.asked[name] = self.asked.get(name, 0) + (got["state"] != "no key")
                if self.cache:
                    self.cache.put(source, mpn, got)
            answers[name] = got
            state, why = got["state"], got.get("why", "")
            if state in ENDS_SOURCE:
                self.left[name] = (
                    f"{state}: {why}" if state == "no key" else f"{state}: {why}; not asked again in this run"
                )
            self.streak[name] = (
                self.streak.get(name, 0) + 1 if state in ("timeout", "network error", "server error") else 0
            )
            if self.streak[name] >= GIVE_UP:
                self.left[name] = f"{state}: {GIVE_UP} answers in a row failed; not asked again in this run"
            has = has or (state == "ok" and got["stock"] >= need)
        return answers, has


def collect(cli, project, folder: Path, parts: list[Path], boards: int, assembler: str, run: Run) -> dict:
    """A snapshot: the board's lines, each part of each line, each source's answer. Raises ValueError
    (ratings' Refusal among them) for a file the run does not take, FileNotFoundError without kicad-cli."""
    ratings = cli.ratings()
    net, stderr = ratings.export_netlist(project, folder, cli)
    if net is None:
        raise ValueError(f"kicad-cli wrote no netlist: {stderr.strip()}")
    rows = ratings.parts_rows(parts, cli)
    mpns = ratings.part_numbers(net, rows)
    lines = lines_of(net, rows)
    for row in rows:  # a row that already names its C-number saves the finder
        if row.mpn and re.fullmatch(r"C\d+", row.sku) and row.supplier.lower() in ("lcsc", "jlcpcb"):
            run.codes[row.mpn.upper()] = row.sku
    run.prepare([line.row.mpn for line in lines if not line.why])
    named = any(line.row is not None and line.row.alternates for line in lines)
    asked = pack = None
    facts: list = []
    stated = project.dir / "ratings.json"
    if named and stated.is_file():
        asked = ratings.read_project(stated, net)
        packs = cli.SRC_DIR / "rules" / "ratings"
        found = ratings.find_pack(asked.pack, project.dir, packs)
        pack = ratings.read_pack(found, "" if found.resolve().parent == packs.resolve() else asked.pack)
        library = ratings.find_facts(project.dir)
        facts = ratings.read_facts(library) if library else []
    written = []
    for line in lines:
        need = line.qty * boards
        entry: dict = {
            "refs": line.refs,
            "qty": line.qty,
            "need": need,
            "value": line.value,
            "footprint": line.footprint,
            "parts": [],
        }
        if line.why:
            entry["why"] = line.why
            written.append(entry)
            continue
        answers, has = run.ask(line.row.mpn, need)
        entry["parts"].append(
            {
                "mpn": line.row.mpn,
                "manufacturer": line.row.manufacturer,
                "role": "primary",
                "answers": answers,
            }
        )
        for alternate in line.row.alternates:
            if line.refs:
                state, why = approve(ratings, net, mpns, facts, asked, pack, line.refs, alternate)
            else:
                state, why = "not judged", "an item off the board has no part of the schematic to be held as"
            part = {"mpn": alternate, "role": "alternate", "approved": state, "why": why, "answers": {}}
            if state == "yes" and (run.every or not has):
                part["answers"], had = run.ask(alternate, need)
                has = has or had
            entry["parts"].append(part)
        written.append(entry)
    files = input_files(ratings, cli, project.dir, parts, named)
    return {
        "version": VERSION,
        "read": now().isoformat(timespec="seconds"),
        "boards": boards,
        "assembler": assembler,
        "order": run.order,
        "sources": {
            name: {"asked": run.asked.get(name, 0), **({"left": run.left[name]} if name in run.left else {})}
            for name in run.order
        },
        "inputs": {
            "parts": [os.path.relpath(p, project.dir) for p in parts],
            "files": {rel: sha256(path) for rel, path in files.items()},
        },
        "lines": written,
    }


# ---------------------------------------------------------------- the judgement


@dataclass
class Judged:
    """What a snapshot says of 1 line."""

    state: str  # pass | fail | not judged | nothing
    text: str
    warnings: list[str] = field(default_factory=list)
    source: str = ""  # the source whose figure holds the line
    read: str = ""  # the time that figure is of
    library: str = ""  # the part's class in the assembler's parts library: basic, preferred, extended
    # `text` and `warnings` with no count, price or status word of a source in them: what the timing
    # log takes. The record, the report, `gates` and `next` take `text` itself.
    kept: str = ""
    kept_warnings: list[str] = field(default_factory=list)


@dataclass
class Judgement:
    lines: list[Judged]
    why: str = ""  # why the whole snapshot judges nothing, when it does not
    read: str = ""
    boards: int = 0
    expired: bool = False  # a record that said STOCK HELD judges nothing for its age alone
    was_short: list[str] = field(default_factory=list)  # the short lines of a record that is too old

    def count(self, state: str) -> int:
        return sum(line.state == state for line in self.lines)

    @property
    def verdict(self) -> str:
        """The last line. A verdict is never stronger than its snapshot: what is not judged is in it."""
        if self.why:
            return f"NOTHING JUDGED ({self.why})"
        short, left, held = self.count("fail"), self.count("not judged"), self.count("pass")
        if short:
            return f"STOCK NOT HELD ({short} short{f', {left} not judged' if left else ''})"
        if not held:
            return f"NOTHING JUDGED ({left} not judged)"
        if left:
            return f"STOCK HELD, {left} NOT JUDGED"
        return "STOCK HELD"

    @property
    def held(self) -> bool:
        return self.verdict == "STOCK HELD"

    @property
    def failures(self) -> list[str]:
        return [line.text for line in self.lines if line.state == "fail"]

    @property
    def unjudged(self) -> list[str]:
        return [self.why] if self.why else [line.text for line in self.lines if line.state == "not judged"]

    @property
    def warnings(self) -> list[str]:
        return [w for line in self.lines for w in line.warnings]


def _label(line: dict) -> str:
    refs = line.get("refs") or []
    shown = ", ".join(refs[:4]) + (f" and {len(refs) - 4} more" if len(refs) > 4 else "")
    return shown or str(line.get("value", "?"))


def _failed(answers: dict, kept: bool = False) -> str:
    """Each source that failed on a part, with its reason. `kept`: without the reason of a figure
    someone saw, which names that figure."""
    said = []
    for name, got in answers.items():
        if got.get("state") in FAILED:
            why = "" if kept and name.startswith(SEEN) else got.get("why")
            said.append(f"{name}: {got['state']}" + (f" ({why})" if why else ""))
    return "; ".join(said)


def judge_line(line: dict, order: list[str], assembler: Assembler | None) -> Judged:
    """1 line, from each source's answer. The primary and each approved alternate count; the first of
    them that a source holds in the quantity, with no lifecycle on its way out, is named with the
    source. `text` is what the terminal, the record and the report take. `kept` is the same finding
    with no count, price or status word of a source: the form the timing log takes."""
    label, need = _label(line), line["need"]
    if line.get("why"):
        nothing = line["why"].startswith("nothing")
        text = f"{label}: {line['why']}"
        return Judged("nothing" if nothing else "not judged", text, kept=text)
    counted = [
        {**p, "answers": _counted(p["answers"], need)}
        for p in line["parts"]
        if p["role"] == "primary" or p.get("approved") == "yes"
    ]
    primary = counted[0]
    left = "".join(
        f"; alternate {p['mpn']} {'not approved' if p['approved'] == 'no' else 'not judged'}: {p['why']}"
        for p in line["parts"]
        if p["role"] == "alternate" and p["approved"] != "yes"
    )
    has = [
        (part, name, part["answers"][name])
        for part in counted
        for name in order
        if part["answers"].get(name, {}).get("state") == "ok" and part["answers"][name]["stock"] >= need
    ]
    lives = [(p, n, g) for p, n, g in has if _life(g, need) not in LEAVING]
    answered = [
        (part, name, got)
        for part in counted
        for name, got in part["answers"].items()
        if got.get("state") in ANSWERED
    ]
    failed, kept_failed = _failed(primary["answers"]), _failed(primary["answers"], kept=True)
    warnings: list[str] = []
    kept_warnings: list[str] = []
    source = read = ""
    library = _library(line["parts"], assembler) if assembler else ""
    if lives:
        part, name, got = lives[0]
        which = part["mpn"] + (f", the approved alternate of {primary['mpn']}" if part is not primary else "")
        text = f"{label}: {need} needed, {got['stock']} at {name} ({which})"
        kept = f"{label}: {need} needed, in stock at {name} ({which})"
        state = "pass"
        source, read = name, str(got.get("as_of") or got.get("read") or "")
        least = min((o["moq"] for o in got["offers"] if o.get("moq") and o["stock"] >= need), default=0)
        if least > need:
            warnings.append(f"{label}: {name} sells {least} at the least, and {need} are needed")
            kept_warnings.append(f"{label}: the least order at {name} is above the {need} needed")
        # A source that calls a part obsolete says so of the part, whatever its own shelf holds and
        # whoever else has pieces: the line passes on the other's stock, and the word is not lost.
        for other, where, word in _leaving(counted, order):
            warnings.append(f"{label}: {other['mpn']} is {word} at {where}")
            kept_warnings.append(f"{label}: {other['mpn']} is on its way out at {where}")
        if part is not primary:
            body = (
                f"{label}: {part['mpn']} stands in for {primary['mpn']}, and Via read no package "
                "drawing: check its land pattern"
            )
            warnings.append(body)
            kept_warnings.append(body)
        live = part["answers"].get("jlcpcb", {})
        if name == "pcbparts" and live.get("state") in FAILED:
            failed_live = (
                f"{label}: JLCPCB's own count failed (jlcpcb: {live['state']} ({live.get('why', '')}))"
            )
            warnings.append(f"{failed_live}: the line passes on the daily list of {read or 'no date'}")
            kept_warnings.append(
                f"{label}: JLCPCB's own count failed ({live['state']}): the line passes on the daily list"
            )
        if len(counted) == 1:
            single = f"{label}: no approved alternate is named for {primary['mpn']}"
            warnings.append(single)
            kept_warnings.append(single)
    elif has:
        part, name, got = has[0]
        text = f"{label}: {part['mpn']} is {_life(got, need)} at {name}, which has {got['stock']}"
        kept = f"{label}: {part['mpn']} is on its way out at {name}, the only source that has it"
        state = "fail"
    elif answered:
        held = ", ".join(
            f"{name} has {got.get('stock', 0)}"
            + (f" of {part['mpn']}" if part is not primary else "")
            + _both_counts(got)
            for part, name, got in answered
        )
        names = ", ".join(dict.fromkeys(name for _, name, _ in answered))
        text = f"{label}: {need} needed of {primary['mpn']}, and {held}" + (f"; {failed}" if failed else "")
        kept = f"{label}: {need} needed of {primary['mpn']}, and no source that answered has them ({names})"
        kept += f"; {kept_failed}" if kept_failed else ""
        state = "fail"
    else:
        text = f"{label}: {primary['mpn']}: every source failed: {failed or 'none was asked'}"
        kept = f"{label}: {primary['mpn']}: every source failed: {kept_failed or 'none was asked'}"
        state = "not judged"
    text, kept = text + left, kept + left
    if assembler and state == "pass":  # a line nobody has is not to buy in anywhere
        said, kept_said = _at_assembler(counted, need, assembler)
        text, kept = f"{text}; {said}", f"{kept}; {kept_said}"
        if not said.startswith("in "):
            warnings.append(f"{label}: {said}")
            kept_warnings.append(f"{label}: {kept_said}")
        elif library == "extended":
            # JLCPCB's page jlcpcb.com/parts/basic_parts, read 2026-12-10: "All parts in this category
            # (Basic & Promotional Extended) qualify for $0 Feeder Loading Fees in Economic PCBA". No
            # page read states the fee's amount, so none is named here.
            fee = (
                f"{label}: {primary['mpn']} is an Extended part at {assembler.name}, which waives its "
                "feeder loading fee for Basic and Promotional Extended parts only"
            )
            warnings.append(fee)
            kept_warnings.append(fee)
    return Judged(state, text, warnings, source, read, library, kept, kept_warnings)


def _library(parts: list[dict], assembler: Assembler) -> str:
    """The class the assembler's parts library gives a line's primary: what its own count says, else
    the daily list; `preferred` where the list marks the part so, since the count's answer has no such
    mark."""
    said = []
    for name in assembler.sources:
        got = parts[0]["answers"].get(name, {})
        said += [o.get("library") or "" for o in got.get("offers", [])[:1] if got.get("state") == "ok"]
    return "preferred" if "preferred" in said else next((word for word in said if word), "")


SEEN = "seen:"  # the name of an answer a person or an agent read on a page and handed back


def _counted(answers: dict, need: int) -> dict:
    """A part's answers as the judgement counts them. JLCPCB's own count stands in place of the daily
    list of the same shelves. A figure someone saw that is above 0 and under the need is unknown: it
    was read for another count of boards, and nothing says what the page holds now."""
    import stockopen

    out = dict(answers)
    live, listed = out.get("jlcpcb", {}), out.get("pcbparts", {})
    if live.get("state") in ANSWERED and "pcbparts" in out:
        out["pcbparts"] = {"state": "not asked", "why": "JLCPCB's own count was read"}
    elif (
        live.get("state") in FAILED
        and listed.get("state") == "ok"
        and listed.get("stock", 0) < max(stockopen.DEEP_TIMES * need, stockopen.DEEP_LEAST)
    ):
        # The daily list is a finder, not a count: a thin line is judged on JLCPCB's own count, and
        # with that count failed it is not judged at all.
        out["pcbparts"] = {
            "state": "unknown",
            "why": f"jlcpcb: {live['state']} ({live.get('why', '')}): the daily list does not judge a thin "
            f"line, {listed['stock']} listed for {need}",
        }
    for name, got in answers.items():
        if name.startswith(SEEN) and got.get("state") == "ok" and 0 < got["stock"] < need:
            out[name] = {"state": "unknown", "why": f"{got['stock']} were seen, and {need} are needed"}
    return out


def _both_counts(got: dict) -> str:
    """JLCPCB's 2 counts where a source keeps them, so a short line shows the count its page shows
    beside the smaller one judged; empty for a source with 1 count."""
    counts = got.get("counts") or {}
    if counts.get("presale") is None:
        return ""
    return f" ({counts['stock']} in stock, {counts['presale']} for pre-sale: the smaller is judged)"


def _life(got: dict, need: int) -> str:
    """The lifecycle a source names for the offer that has the quantity."""
    return next((o.get("lifecycle") or "" for o in got.get("offers", []) if o.get("stock", 0) >= need), "")


def _leaving(counted: list[dict], order: list[str]) -> list[tuple[dict, str, str]]:
    """Each part of a line that a source calls on its way out: (part, source, the source's word). LCSC
    and Nexar name no lifecycle, so their answer never speaks against another's."""
    out = []
    for part in counted:
        for name in order:
            got = part["answers"].get(name, {})
            words = [o.get("lifecycle") for o in got.get("offers", [])] if got.get("state") == "ok" else []
            word = next((w for w in words if w in LEAVING), "")
            if word:
                out.append((part, name, word))
    return out


def _at_assembler(counted: list[dict], need: int, assembler: Assembler) -> tuple[str, str]:
    """What the assembler's supplier holds of a line: in its stock, to buy in, or not judged. The
    second text names no count: it is the one the timing log takes."""
    best, failed = None, ""
    for part in counted:
        for name in assembler.sources:
            got = part["answers"].get(name, {})
            if got.get("state") == "ok" and got.get("stock", 0) >= need:
                offer, counts = (got.get("offers") or [{}])[0], got.get("counts") or {}
                more = f", {offer.get('sku', '')} {offer['library']}" if offer.get("library") else ""
                if counts.get("presale") is not None:
                    more += f": {counts['stock']} in stock, {counts['presale']} for pre-sale"
                said = f"in {assembler.name}'s stock by {name} ({part['mpn']}"
                return f"{said}, {got['stock']}{more})", f"{said})"
            if got.get("state") in ANSWERED:
                best = max(best or 0, got.get("stock", 0))
            elif part["role"] == "primary" and got.get("state") in FAILED and not failed:
                failed = f"{name}: {got['state']}"
    if best is None:
        said = f"{assembler.name}'s stock not judged ({failed or 'not asked'})"
        return said, said
    return (
        f"buy-in at {assembler.name}, which has {best}: {assembler.buy_in}",
        f"buy-in at {assembler.name}: {assembler.buy_in}",
    )


def max_age(text: str | None) -> float:
    """The most days a snapshot may be old: `--max-age`, else WORKCENTER_STOCK_MAX_AGE, else 7."""
    if text is None or text == "":
        return MAX_AGE_DAYS
    try:
        days = float(text)
    except ValueError:
        days = -1.0
    if not 0 < days < float("inf"):
        raise ValueError(f"a record's greatest age is a number of days above 0, not {text!r}")
    return days


def judge_live(snapshot: dict, boards: int | None = None) -> Judgement:
    """The judgement of a run's answers, in memory or as the record holds them. `boards`: for that
    many boards in place of the run's own count; each line's need is its quantity times it."""
    assembler = ASSEMBLERS.get(snapshot.get("assembler") or "")
    count = boards or snapshot["boards"]
    lines = [
        judge_line({**line, "need": line["qty"] * count}, snapshot["order"], assembler)
        for line in snapshot["lines"]
    ]
    return Judgement(lines, "", snapshot["read"], count)


def record_of(snapshot: dict, made: Judgement) -> dict:
    """What a run writes to stock.json: every answer as it was read, and the verdict for each line."""
    lines = [
        {**line, "verdict": judged.state, "said": judged.text}
        | ({"library": judged.library} if judged.library else {})
        for line, judged in zip(snapshot["lines"], made.lines, strict=True)
    ]
    return {**snapshot, "lines": lines}


def read_record(path: Path) -> dict | str:
    """A record as `stock` writes it, or the 1 line that refuses the file."""
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        return f"{path.name} is no record of a run: {exc}"
    try:
        if data["version"] != VERSION:
            return f"{path.name} is of version {data['version']}, and this reads version {VERSION}"
        datetime.datetime.fromisoformat(data["read"])
        files, parts = data["inputs"]["files"], data["inputs"]["parts"]
        if not all(isinstance(v, str) for v in files.values()) or not all(isinstance(p, str) for p in parts):
            raise TypeError("inputs")
        for line in data["lines"]:
            int(line["qty"])
            if not line.get("why"):
                assert line["parts"][0]["role"] == "primary"
            for part in line["parts"]:
                assert isinstance(part["mpn"], str) and isinstance(part["answers"], dict)
                assert part["role"] == "primary" or part["approved"] in ("yes", "no", "not judged")
                for got in part["answers"].values():
                    assert got["state"] != "ok" or isinstance(got["stock"], int)
        assert isinstance(data["order"], list) and isinstance(data["boards"], int)
    except (KeyError, TypeError, ValueError, AssertionError, IndexError, AttributeError) as exc:
        return f"{path.name} is no record of a run: {type(exc).__name__} {exc}".rstrip()
    return data


def judge(cli, project_dir: Path, days: float = MAX_AGE_DAYS, boards: int | None = None) -> Judgement:
    """The judgement of the project's stock.json as it lies there, for its own count of boards or for
    `boards`: each line against the numbers the last live run read, while the record is no older than
    `days` and of the files there now. No network, no engine."""
    data = read_record(project_dir / SNAPSHOT)
    if isinstance(data, str):
        return Judgement([], data)
    read = datetime.datetime.fromisoformat(data["read"])
    if read.tzinfo is None:
        read = read.replace(tzinfo=datetime.UTC)
    age = (now() - read).total_seconds() / 86400
    made = Judgement([], "", data["read"], boards or data["boards"])
    parts = [project_dir / p for p in data["inputs"]["parts"]]
    named = any(p["role"] == "alternate" for line in data["lines"] for p in line["parts"])
    stale = changed(data["inputs"]["files"], input_files(cli.ratings(), cli, project_dir, parts, named))
    if stale:
        made.why = stale
    elif age < 0:
        made.why = f"the record was read at {data['read']}, after now"
    elif age > days:
        # Age softens only a record that was held: one that recorded a short or an unjudged line was
        # never a pass, and no count of days makes it one.
        made.why = f"the record is {age:.1f} days old, and {days:g} at the most are asked"
        was = judge_live(data, boards)
        made.expired = was.held
        if not was.held:
            made.was_short = was.failures
            made.why += f"; it did not say STOCK HELD: {_open(was.verdict)}"
    else:
        made.lines = judge_live(data, boards).lines
    return made


# ---------------------------------------------------------------- what `gates` and `next` read


@dataclass
class Held:
    """Whether a project's stock is held: the 1 definition `gates` and `next` both read."""

    asked: bool  # the project has a stock.json
    held: bool
    why: str
    short: list[str] = field(default_factory=list)  # the lines no source has in the quantity
    # The record said STOCK HELD and is only too old: a live run is due, and nothing is known wrong.
    expired: bool = False
    rerun: bool = False  # the record judges nothing as it lies there: a live run is the step

    def line(self, project: str) -> str:
        """The line `gates` prints above the ratings' line, for a project that has a record."""
        if self.held:
            return f"STOCK held: {self.why}"
        return f"STOCK not held: {self.why} (workcenter stock {project})"


def state(cli, project) -> Held:
    """Held: stock.json says exactly STOCK HELD, at the age WORKCENTER_STOCK_MAX_AGE allows (7 days
    with none), of the files there now. A project with no stock.json asks for nothing."""
    if not (project.dir / SNAPSHOT).is_file():
        return Held(False, False, f"no {SNAPSHOT} in the project")
    try:
        days = max_age(os.environ.get(AGE_ENV))
    except ValueError as exc:
        return Held(True, False, f"{AGE_ENV}: {exc}")
    made = judge(cli, project.dir, days)
    said = made.verdict
    if made.held:
        return Held(True, True, f"{SNAPSHOT} of {made.read} says STOCK HELD")
    short = made.failures or made.was_short
    return Held(True, False, _open(said), short, made.expired, bool(made.why))


def _open(verdict: str) -> str:
    """What a verdict that is not STOCK HELD leaves open, in a line's own words."""
    for pattern, why in (
        (r"STOCK HELD, (\d+) NOT JUDGED", r"\1 not judged"),
        (r"STOCK NOT HELD \((.+)\)", r"\1"),
        (r"NOTHING JUDGED \((.+)\)", r"nothing judged (\1)"),
    ):
        if re.fullmatch(pattern, verdict, re.S):
            return re.sub(pattern, why, verdict, flags=re.S)
    return verdict


def keyed(env: dict, text: str | None = None) -> list[str]:
    """The sources of the order that have their key in the environment."""
    known = sources()
    try:
        return [n for n in order_of(text or env.get(ORDER_ENV), known) if not known[n].missing(env)]
    except ValueError:
        return []


# ---------------------------------------------------------------- the command

SHOWN = 20  # the most lines the command prints of each kind; the report file holds them all


def markdown(made: Judgement, project_name: str, days: float) -> str:
    """The whole judgement as a page: every line by its state."""
    out = [f"# Stock: {project_name}", "", made.verdict, ""]
    if made.read:
        out += [
            f"From `{SNAPSHOT}`, read {made.read}, for {made.boards} board{'s' * (made.boards != 1)}. "
            f"A record older than {days:g} days judges nothing.",
            "",
        ]
    for state_, title in (
        ("fail", "Short"),
        ("not judged", "Not judged"),
        ("pass", "In stock"),
        ("nothing", "Nothing to ask"),
    ):
        found = [line.text for line in made.lines if line.state == state_]
        if found:
            out += [f"## {title}: {len(found)}", "", *[f"- {text}" for text in found], ""]
    if made.warnings:
        out += ["## Warnings", "", *[f"- {w}" for w in made.warnings], ""]
    return "\n".join(out)


def result_of(cli, made: Judgement, strict: bool, page: Path | None, kept: bool = False):
    """A judgement as a Result of Via's kind: fail on a short line and on a record that judges
    nothing, and with --strict on what was not judged and on each warning. `kept`: with the texts
    that name no count of a source, for the timing log, in place of those the terminal, the record
    and the report take."""
    said = (lambda line: line.kept) if kept else (lambda line: line.text)
    short = [said(line) for line in made.lines if line.state == "fail"]
    left = [made.why] if made.why else [said(line) for line in made.lines if line.state == "not judged"]
    named = [w for line in made.lines for w in (line.kept_warnings if kept else line.warnings)]
    failures = short + (left if strict or made.why else []) + (named if strict else [])
    warnings = ([] if strict or made.why else left) + ([] if strict else named)
    more = len(failures) + len(warnings) - SHOWN
    failures, warnings = failures[:SHOWN], warnings[: max(0, SHOWN - len(failures))]
    if more > 0 and page is not None:
        (failures if not warnings else warnings).append(f"... {more} more in {page}")
    asked = [line for line in made.lines if line.state != "nothing"]
    summary = (
        made.why
        if made.why
        else f"{len(asked)} lines for {made.boards} board{'s' * (made.boards != 1)}: "
        f"{made.count('pass')} in stock, {made.count('fail')} short, {made.count('not judged')} not judged; "
        f"read {made.read}"
    )
    held = not failures and made.count("pass") > 0
    details = {
        "failures": failures,
        "warnings": warnings,
        "verdict": made.verdict,
        "read": made.read,
        "lines": [{"verdict": line.state, "said": said(line)} for line in made.lines],
    }
    return cli.Result("stock", "pass" if held else "fail", summary, details, [str(page)] if page else [])


def lookup(args, cli, project, folder: Path):
    """Ask the sources: the answers, held in memory, or the Result that says why none were read:
    nothing to read, a file the command does not take, no source with a key."""
    if not project.sch:
        return cli.Result("stock", "skip", "no schematic in project")
    parts = [Path(p).resolve() for p in args.parts or []]
    if not parts and (project.dir / "parts.csv").is_file():
        parts = [project.dir / "parts.csv"]
    if not parts:
        return cli.Result(
            "stock", "skip", f"no parts file: name one with --parts or add {project.dir / 'parts.csv'}"
        )
    target = project.dir / SNAPSHOT
    before = read_record(target) if target.is_file() else {}
    before = before if isinstance(before, dict) else {}
    boards = args.boards or before.get("boards") or 1
    # JLCPCB is the assembler unless the run or the record names another, or `none`
    named = args.assembler if args.assembler is not None else before.get("assembler", "jlcpcb")
    assembler = "" if (named or "none").lower() == "none" else named.lower()
    known = sources()
    try:
        if assembler and assembler not in ASSEMBLERS:
            raise ValueError(
                f"--assembler: `{assembler}` is none Via knows; it knows {', '.join(ASSEMBLERS) or 'none'}"
            )
        asked = args.sources or os.environ.get(ORDER_ENV)
        order = order_of(asked, known)
        if not asked:  # by default a source whose key is not set is not in the run at all
            order = [n for n in order if not known[n].missing(os.environ)]
    except ValueError as exc:
        return cli.Result("stock", "fail", "a flag is not as the command reads it", {"failures": [str(exc)]})
    always = ASSEMBLERS[assembler].sources if assembler else ()
    order += [n for n in always if n not in order and not (asked and n == "pcbparts")]
    if "jlcpcb" in order and "pcbparts" not in order and FINDER not in order:
        order.insert(order.index("jlcpcb"), FINDER)  # with pcbparts left out, the index finds the C-numbers
    always = (*always, FINDER) if always else ()
    import stockopen

    run = Run(known, order, dict(os.environ), send, cli.FETCH_AGENT, always, args.all)
    run.cache = stockopen.Cache(dict(os.environ), args.fresh)
    said = notice(known, order, assembler)
    # Before the first request, whatever the output: with --json the notice goes to stderr, so the
    # part numbers never leave the machine unsaid, and the result keeps it.
    for line in said:
        print(line, file=sys.stderr if args.json else sys.stdout)
    folder.mkdir(parents=True, exist_ok=True)
    try:
        got = collect(cli, project, folder, parts, boards, assembler, run)
        if isinstance(got, dict):
            got["notice"] = said
        return got
    except FileNotFoundError:
        raise  # kicad-cli itself: `timed` names the engine
    except (ValueError, OSError) as exc:
        return cli.Result("stock", "fail", "a file is not as the command reads it", {"failures": [str(exc)]})


def notice(known: dict, order: list[str], assembler: str) -> list[str]:
    """What a live run says before it asks anyone: which sources, with what key, for which assembler,
    and what leaves the machine."""
    keyless = [n for n in order if not known[n].needs]
    unset = [n for n in DEFAULT_ORDER if known[n].needs and n not in order]
    out = [
        f"stock: asking {', '.join(order)}"
        + (f"; no key is used for {', '.join(keyless)}" if keyless else "")
    ]
    if unset:
        out.append(
            f"stock: no key is set for {', '.join(unset)}: not asked (ee-agent-kit/docs/CONFIGURATION.md)"
        )
    out.append(
        f"stock: the assembler is {ASSEMBLERS[assembler].name}; `--assembler none` names none"
        if assembler
        else "stock: no assembler is named"
    )
    if any(n.startswith("pcbparts") for n in order):
        out.append(
            "stock: the board's maker part numbers go to pcbparts.dev, a third party's server that may "
            f"log them; to leave it out: --sources jlcpcb (or {ORDER_ENV}): the jlcparts index then "
            "finds each C-number, for 1 file of about 10 MB a day"
        )
    return out


PAGES = {  # where a person or an agent looks a part up
    "digikey": "https://www.digikey.com/en/products/result?keywords={}",
    "jlcpcb": "https://jlcpcb.com/parts/componentSearch?searchTxt={}",
    "mouser": "https://www.mouser.com/c/?q={}",
}


def worklist(snapshot: dict, made: Judgement, project: str) -> list[str]:
    """The lines no source could judge, each with the pages to read and the command that hands the
    answer back."""
    out = []
    for line, judged in zip(snapshot["lines"], made.lines, strict=True):
        if judged.state != "not judged" or not line["parts"]:
            continue
        mpn = line["parts"][0]["mpn"]
        pages = ", ".join(url.format(urllib.parse.quote(mpn)) for url in PAGES.values())
        out.append(f"look up: {_label(line)} {mpn}, {line['qty'] * made.boards} needed: {pages}")
    if out:
        out.append(
            f"hand back: workcenter stock {project} --seen <MPN> --at <site> --has <count|yes|no> "
            "--url <URL> --by agent|person"
        )
    return out


def seen(args, cli, project):
    """`--seen`: write what a person or an agent read on a page into the record, as 1 more answer for
    each part of that number, and judge the record again."""
    target = project.dir / SNAPSHOT
    data = read_record(target) if target.is_file() else f"no {SNAPSHOT} in the project: run `stock` first"
    try:
        if isinstance(data, str):
            raise ValueError(data)
        if not args.at or not args.url or args.by not in ("agent", "person") or args.has is None:
            raise ValueError(
                "--seen takes --at <site>, --has <count|yes|no>, --url <URL> and --by agent|person"
            )
        said = args.has.strip().lower()
        count = whole(said) if said not in ("yes", "no") else None
        if said not in ("yes", "no") and (count is None or not said.replace(",", "").isdigit()):
            raise ValueError(f"--has: a count, yes or no is asked, not {args.has!r}")
        name = SEEN + args.at.strip().lower()
        parts = [
            (line, part)
            for line in data["lines"]
            for part in line["parts"]
            if same(part["mpn"], args.seen) and (part["role"] == "primary" or part.get("approved") == "yes")
        ]
        if not parts:
            raise ValueError(
                f"--seen: {args.seen} is no part of the record, or an alternate that is not approved"
            )
        # A hand-back fills what no source could read. Where the site's own source answered (JLCPCB's
        # live count, Mouser's API), a page read by hand does not outrank it: `yes` writes the need as
        # the count, and a line that source read as short would pass on it.
        site = args.at.strip().lower()
        for _line, part in parts:
            for source, got in part["answers"].items():
                ours = source == site or source.endswith("-" + site)
                if ours and not source.startswith(SEEN) and got.get("state") in ANSWERED:
                    raise ValueError(
                        f"--seen: {part['mpn']} was judged by {source}'s own count; run stock again"
                    )
    except ValueError as exc:
        return cli.Result("stock", "fail", "a flag is not as the command reads it", {"failures": [str(exc)]})
    for line, part in parts:
        # `yes` says the page held the need of that day: the count seen is that need, and no more
        held = {"yes": line["qty"] * data["boards"], "no": 0}.get(said, count)
        offer = {"sku": args.sku or "", "mpn": part["mpn"], "stock": held, "breaks": [], "url": args.url}
        offer["lifecycle"] = lifecycle(args.life or "")
        part["answers"][name] = {
            "state": "ok",
            "read": now().isoformat(timespec="seconds"),
            "stock": held,
            "offers": [offer],
            "seen": {"by": args.by, "said": said, "url": args.url},
        }
    if name not in data["order"]:
        data["order"].append(name)
    made = judge_live(data)
    target.write_text(json.dumps(record_of(data, made), indent=1) + "\n", encoding="utf-8")
    return None


def heard(snapshot: dict) -> list[str]:
    """What a live run says once under its lines: each source that answered, as its terms ask it to be
    named, the Digi-Key call that was used, and each replacement Mouser suggests."""
    answers = [
        (p, n, g) for line in snapshot["lines"] for p in line["parts"] for n, g in p["answers"].items()
    ]
    out = []
    for name in snapshot["order"]:
        mine = [g for _, n, g in answers if n == name and g.get("state") in (*ANSWERED, "found")]
        if not mine:
            continue
        if name.startswith(SEEN):
            by = sorted({g["seen"]["by"] for g in mine})
            out.append(
                f"source: stock marked {name} was read on a page by {' and '.join(by)}, and handed back"
            )
            continue
        via = sorted({g["via"] for g in mine if g.get("via")})
        dates = sorted({g["as_of"] for g in mine if g.get("as_of")})
        said = f"source: {ATTRIBUTION[name]}"
        said += f"; read by {', '.join(via)}" if via else ""
        out.append(said + (f"; its list is of {dates[0]}" if dates else ""))
    for part, name, got in answers:
        for other in got.get("suggested", []):
            out.append(
                f"suggested: {name} names {other} as a replacement for {part['mpn']}: put it in the row's "
                "`Alternates` to have it judged"
            )
    return list(dict.fromkeys(out))


def age(read: str) -> str:
    """How old a figure is, from the time it is of: minutes, hours or days."""
    try:
        at = datetime.datetime.fromisoformat(read.replace("Z", "+00:00"))
    except ValueError:
        return "of no known time"
    if at.tzinfo is None:
        at = at.replace(tzinfo=datetime.UTC)
    minutes = max(0.0, (now() - at).total_seconds() / 60)
    if minutes < 90:
        return f"{minutes:.0f} min old"
    return f"{minutes / 60:.0f} h old" if minutes < 48 * 60 else f"{minutes / 1440:.1f} days old"


def table(snapshot: dict, made: Judgement) -> list[str]:
    """1 line for each line of the board that has a part to ask for: its verdict, its part number and
    need, the source whose figure holds it with that figure's age, and its class at the assembler."""
    out = []
    for line, judged in zip(snapshot["lines"], made.lines, strict=True):
        if not line.get("parts"):
            continue
        got = line["parts"][0]["answers"].get(judged.source, {})
        via = judged.source + (", from the machine's cache" if got.get("cached") else "")
        held = f"{via}, {age(judged.read)}" if judged.source else "no source"
        kind = f"; {judged.library}" if judged.library else ""
        need = line["qty"] * made.boards
        out.append(
            f"line: {judged.state:<11}{_label(line)}  {line['parts'][0]['mpn']}, {need} needed: {held}{kind}"
        )
    return out


def hostos_word(project) -> str:
    """The project's folder as a command line takes it on this system."""
    import hostos

    return hostos.shell_word(str(project.dir))


def gate_stock(args, cli, project, out: Path, for_log: list | None = None):
    """The run's Result for the terminal, the record and the report. `for_log` takes the same Result
    with the texts that name no count of a source, for the caller that writes the timing log."""
    folder = out / "stock"
    try:
        days = max_age(args.max_age if args.max_age is not None else os.environ.get(AGE_ENV))
    except ValueError as exc:
        return cli.Result("stock", "fail", "a flag is not as the command reads it", {"failures": [str(exc)]})
    if args.seen:
        refusal = seen(args, cli, project)
        if refusal is not None:
            return refusal
    if args.judge or args.seen:
        if not (project.dir / SNAPSHOT).is_file():
            how = f"`workcenter stock {project.dir}` reads the sources and writes one"
            return cli.Result("stock", "skip", f"no {SNAPSHOT} in the project: {how}")
        made = judge(cli, project.dir, days, args.boards)
        data = read_record(project.dir / SNAPSHOT)
        said = table(data, made) + heard(data) if isinstance(data, dict) and made.lines else []
        said += worklist(data, made, hostos_word(project)) if isinstance(data, dict) and made.lines else []
    else:
        snapshot = lookup(args, cli, project, folder)
        if not isinstance(snapshot, dict):
            return snapshot
        told = snapshot.pop("notice", [])
        made = judge_live(snapshot)
        said = table(snapshot, made) + heard(snapshot) + worklist(snapshot, made, hostos_word(project))
        record = json.dumps(record_of(snapshot, made), indent=1) + "\n"
        (project.dir / SNAPSHOT).write_text(record, encoding="utf-8")
        decisions.stock_picks(project.sch, out, snapshot, made)
    folder.mkdir(parents=True, exist_ok=True)
    page = folder / "report.md"
    page.write_text(markdown(made, project.name, days) + "".join(f"{line}\n" for line in said), "utf-8")
    result = result_of(cli, made, args.strict, page)
    result.details["heard"] = said
    if not (args.judge or args.seen) and told:
        result.details["notice"] = told
    (folder / "report.json").write_text(json.dumps(vars(result), indent=2), encoding="utf-8")
    if for_log is not None:
        for_log.append(result_of(cli, made, args.strict, page, kept=True))
    return result


def cmd_stock(args, cli) -> int:
    project = cli.find_project(args.project)
    out = cli.out_dir_for(project, args.out)
    for_log: list = []
    result = cli.timed(gate_stock)(args, cli, project, out, for_log)
    # The timing log (build/timings.jsonl, or the one WORKCENTER_TIMINGS names, which may be a file
    # many projects share) takes the texts that name no count of a source. The record and the report
    # are the user's own and hold each number as read.
    kept = for_log[0] if for_log else result
    cli.note_results([kept], kept.details.get("verdict"))
    code = cli.emit([result], args, None, note=False)
    if not args.json and "verdict" in result.details:
        for line in result.details.get("heard", []):
            print(line)
        print(f"{result.details['verdict']}: {project.name}  report {result.artifacts[0]}")
    return code


def register(sub, cli) -> None:
    """Add `stock` to Via's parser; it sets `run` to its handler."""
    p = sub.add_parser(
        "stock",
        help="search each parts line's stock, price breaks and lifecycle live at the suppliers' official "
        "APIs and judge it: a line no source has in the quantity fails, a line every source failed on "
        "is not judged, an approved alternate counts. <project>/stock.json takes each answer as read and "
        "the verdicts. --judge reads that record and asks nobody; with --boards N it judges the "
        "recorded numbers for N boards; writes netlist.xml, report.md and report.json into <out>/stock/",
    )
    p.add_argument("project", help="project directory or a .kicad_pro/.kicad_sch/.kicad_pcb file")
    p.add_argument("--out", help="output directory (default <project>/build)")
    p.add_argument("--strict", action="store_true", help="what is not judged fails the run")
    p.add_argument("--judge", action="store_true", help="judge the snapshot there; ask no source")
    p.add_argument(
        "--parts",
        action="append",
        metavar="FILE",
        help="a parts CSV naming each line's MPN (repeatable); default <project>/parts.csv",
    )
    p.add_argument(
        "--boards", type=cli.job_count, help="boards to have parts for (default: the snapshot's, else 1)"
    )
    p.add_argument(
        "--assembler", help="the assembler whose own stock each line names: jlcpcb (the default) or none"
    )
    p.add_argument(
        "--sources", help=f"the sources to ask, in order, comma-separated (default: {ORDER_ENV}, else all)"
    )
    p.add_argument(
        "--all", action="store_true", help="ask every source for every part, and every approved alternate"
    )
    p.add_argument(
        "--fresh", action="store_true", help="ask each source again; read no answer from the cache"
    )
    p.add_argument("--seen", metavar="MPN", help="hand back what a page showed for a part no source judged")
    p.add_argument("--at", help="with --seen: the site the page is of (digikey, mouser, jlcpcb, lcsc, ...)")
    p.add_argument("--has", help="with --seen: the count the page shows, or yes or no for the need")
    p.add_argument("--url", help="with --seen: the page")
    p.add_argument("--sku", help="with --seen: the site's own number for the part")
    p.add_argument("--life", help="with --seen: the lifecycle word the page shows")
    p.add_argument("--by", help="with --seen: agent or person")
    p.add_argument(
        "--max-age",
        metavar="DAYS",
        help=f"a snapshot older than this judges nothing (default: {AGE_ENV}, else {MAX_AGE_DAYS:g})",
    )
    p.set_defaults(run=lambda a: cmd_stock(a, cli))
