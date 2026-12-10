"""stock — each line of a board's parts list against the suppliers' stock, searched live at each run.

`workcenter stock <project>` reads the schematic's lines (kicad-cli's netlist, grouped by value and
footprint as `procure` groups them), takes each line's part number from the parts files and asks the
sources in order. The answers (stock, price breaks, lifecycle) stay in memory for that run and are
printed for the person who ran it. No vendor's number is written to a file: the suppliers' API terms
forbid or limit keeping their data (RETENTION). `stock.json` in the project holds what is the user's
and Via's: each line and its part numbers, each alternate's approval, each source's state with its
time, and the verdict for each line. `workcenter stock <project> --judge` and `workcenter gates` read
that record and its age and ask nobody; a quantity is judged again only by a new live run.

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
import urllib.error
import urllib.parse
import urllib.request
from dataclasses import dataclass, field
from pathlib import Path

import clock

SNAPSHOT = "stock.json"
VERSION = 2  # 1 kept each vendor's counts and prices in the file; 2 keeps none
MAX_AGE_DAYS = 7.0  # a snapshot older than this judges nothing; an order asks for 1
AGE_ENV = "WORKCENTER_STOCK_MAX_AGE"
ORDER_ENV = "WORKCENTER_STOCK_SOURCES"
TIMEOUT = 20  # seconds a source has for 1 answer
GIVE_UP = 3  # answers in a row that are a timeout, a network error or a server error: the source is left
ANSWERED = ("ok", "not found")  # the states that say what the source holds
FAILED = ("no key", "timeout", "network error", "rate limit", "refused", "server error", "bad answer")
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


def send(method: str, url: str, headers: dict, body: bytes | None, agent: str) -> tuple[int, dict, bytes]:
    """1 HTTPS request: (status, headers with lower-case names, body). An HTTP error status is an
    answer and comes back as one; no answer at all is Trouble."""
    try:
        request = urllib.request.Request(
            url, data=body, headers={"User-Agent": agent, **headers}, method=method
        )
        with urllib.request.urlopen(request, timeout=TIMEOUT) as resp:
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
    """Raise the Trouble an HTTP status names; a status that carries an answer raises nothing."""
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
    """A run's sources by name, each with no token yet."""
    return {s.name: s for s in (DigiKey(), Mouser(), Lcsc(), Nexar())}


# How long each source's terms let its answers be kept, as read on 2026-12-10, and Via's own rule
# under them: no vendor's count, price, lead time, status word or supplier number goes into a file,
# for any source. A run holds the answers in memory and prints them; stock.json holds the user's part
# numbers and Via's verdicts (record_of). Not legal advice: ee-agent-kit/docs/CONFIGURATION.md.
RETENTION = {
    "mouser": (
        "this run, in memory",
        'Mouser API terms, section 4, as a search engine quotes it ("cache, record, pre-fetch, or '
        "otherwise store any portion of the Mouser Electronics Content\"); Mouser's page refused the fetch",
    ),
    "digikey": (
        "this run, in memory",
        'DigiKey API User Agreement, section 5.1(e): no use of the data "to update or create your own '
        'database of information"; section 3.2(iv): no disclosure to third parties',
    ),
    "nexar": (
        "24 hours by its terms; Via keeps none",
        'Altium API License Terms of Use, section 1.2(vi): not "to cache and/or store data for more '
        'than twenty-four (24) hours"; section 1.6: no historical trends in pricing and inventory',
    ),
    "lcsc": (
        "this run, in memory",
        "LCSC's API pages state no term on storing an answer; unstated is taken as not allowed",
    ),
}
# The line a run prints for each source that answered. DigiKey API User Agreement, section 3.1.4: "You
# must clearly and conspicuously attribute DigiKey as the source of all DigiKey Data."
ATTRIBUTION = {
    "digikey": "stock, prices and status marked digikey are DigiKey's data, from the DigiKey API",
    "mouser": "stock, prices and status marked mouser are Mouser's data, from the Mouser Search API",
    "lcsc": "stock and prices marked lcsc are LCSC's data, from the LCSC API",
    "nexar": "stock and prices marked nexar are from the Nexar API (Octopart's data)",
}
# Nexar is last: each part it matches counts against a paid plan.
DEFAULT_ORDER = ("digikey", "mouser", "lcsc", "nexar")
# JLCPCB's own parts library has an API (api.jlcpcb.com), and its documents open only to an account
# JLCPCB approved: no source reads it here. LCSC, the supplier JLCPCB's parts come from, is read in its
# place, and each line says so. The delay is JLCPCB's help page "How to use JLCPCB Global Sourcing
# Parts Service", read 2026-12-10; its page "PCBA Parts Sourcing Instruction" says 9 to 15 days.
ASSEMBLERS: dict[str, Assembler] = {
    "jlcpcb": Assembler(
        "JLCPCB",
        ("lcsc",),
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
            got = self.known[name].ask(mpn, self.env, self.send_fn, self.agent)
            self.asked[name] = self.asked.get(name, 0) + (got["state"] != "no key")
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
    kept: str = ""  # `text` with no number of a vendor in it: what a file may hold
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


def _failed(answers: dict) -> str:
    said = []
    for name, got in answers.items():
        if got.get("state") in FAILED:
            said.append(f"{name}: {got['state']}" + (f" ({got['why']})" if got.get("why") else ""))
    return "; ".join(said)


def judge_line(line: dict, order: list[str], assembler: Assembler | None) -> Judged:
    """1 line, from the answers a run holds in memory. The primary and each approved alternate count;
    the first of them that a source holds in the quantity, with no lifecycle on its way out, is named
    with the source. `text` is for the terminal of the person who ran it. `kept` is the same finding
    with no number, price or status word of a vendor: the only form that is written to a file."""
    label, need = _label(line), line["need"]
    if line.get("why"):
        nothing = line["why"].startswith("nothing")
        text = f"{label}: {line['why']}"
        return Judged("nothing" if nothing else "not judged", text, [], text, [])
    primary = line["parts"][0]
    counted = [p for p in line["parts"] if p["role"] == "primary" or p.get("approved") == "yes"]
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
    failed = _failed(primary["answers"])
    warnings: list[str] = []
    kept_warnings: list[str] = []
    if lives:
        part, name, got = lives[0]
        which = part["mpn"] + (f", the approved alternate of {primary['mpn']}" if part is not primary else "")
        text = f"{label}: {need} needed, {got['stock']} at {name} ({which})"
        kept = f"{label}: {need} needed, in stock at {name} ({which})"
        state = "pass"
        least = min((o["moq"] for o in got["offers"] if o.get("moq") and o["stock"] >= need), default=0)
        if least > need:
            warnings.append(f"{label}: {name} sells {least} at the least, and {need} are needed")
            kept_warnings.append(f"{label}: the least order at {name} is above the {need} needed")
        # A source that calls a part obsolete says so of the part, whatever its own shelf holds and
        # whoever else has pieces: the line passes on the other's stock, and the word is not lost.
        for other, source, word in _leaving(counted, order):
            warnings.append(f"{label}: {other['mpn']} is {word} at {source}")
            kept_warnings.append(f"{label}: {other['mpn']} is on its way out at {source}")
        if part is not primary:
            body = (
                f"{label}: {part['mpn']} stands in for {primary['mpn']}, and Via read no package "
                "drawing: check its land pattern"
            )
            warnings.append(body)
            kept_warnings.append(body)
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
            f"{name} has {got.get('stock', 0)}" + (f" of {part['mpn']}" if part is not primary else "")
            for part, name, got in answered
        )
        names = ", ".join(dict.fromkeys(name for _, name, _ in answered))
        text = f"{label}: {need} needed of {primary['mpn']}, and {held}"
        kept = f"{label}: {need} needed of {primary['mpn']}, and no source that answered has them ({names})"
        text, kept = (t + (f"; {failed}" if failed else "") for t in (text, kept))
        state = "fail"
    else:
        text = kept = f"{label}: {primary['mpn']}: every source failed: {failed or 'none was asked'}"
        state = "not judged"
    text, kept = text + left, kept + left
    if assembler and state == "pass":  # a line nobody has is not to buy in anywhere
        said, kept_said = _at_assembler(counted, need, assembler)
        text, kept = f"{text}; {said}", f"{kept}; {kept_said}"
        if not said.startswith("in "):
            warnings.append(f"{label}: {said}")
            kept_warnings.append(f"{label}: {kept_said}")
    return Judged(state, text, warnings, kept, kept_warnings)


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
    second text names no count: it is the one a file may hold."""
    best, failed = None, ""
    for part in counted:
        for name in assembler.sources:
            got = part["answers"].get(name, {})
            if got.get("state") == "ok" and got.get("stock", 0) >= need:
                said = f"in stock at {name}, {assembler.name}'s supplier ({part['mpn']}"
                return f"{said}, {got['stock']})", f"{said})"
            if got.get("state") in ANSWERED:
                best = max(best or 0, got.get("stock", 0))
            elif part["role"] == "primary":
                failed = f"{name}: {got.get('state', 'not asked')}"
    if best is None:
        said = f"stock at {assembler.name}'s supplier not judged ({failed or 'not asked'})"
        return said, said
    return (
        f"buy-in at {assembler.name}, whose supplier has {best}: {assembler.buy_in}",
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


def judge_live(snapshot: dict) -> Judgement:
    """The judgement of the answers a run holds in memory."""
    assembler = ASSEMBLERS.get(snapshot.get("assembler") or "")
    lines = [judge_line(line, snapshot["order"], assembler) for line in snapshot["lines"]]
    return Judgement(lines, "", snapshot["read"], snapshot["boards"])


KEPT_OF_AN_ANSWER = ("state", "why", "read", "via")


def record_of(snapshot: dict, made: Judgement) -> dict:
    """What a run writes to stock.json: the user's own lines and part numbers, each alternate's
    approval, each source's state for each part with its time, and Via's verdict for each line. No
    count, price, lead time, status word, supplier number or answer id of a vendor: RETENTION."""
    lines = []
    for line, judged in zip(snapshot["lines"], made.lines, strict=True):
        parts = [
            {
                **{k: v for k, v in part.items() if k != "answers"},
                "answers": {
                    name: {k: got[k] for k in KEPT_OF_AN_ANSWER if k in got}
                    for name, got in part["answers"].items()
                },
            }
            for part in line["parts"]
        ]
        lines.append({**line, "parts": parts, "verdict": judged.state, "said": judged.kept})
    kept = {**snapshot, "lines": lines}
    kept["warnings"] = [w for judged in made.lines for w in judged.kept_warnings]
    return kept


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
            assert line["verdict"] in ("pass", "fail", "not judged", "nothing") and isinstance(
                line["said"], str
            )
            for part in line["parts"]:
                assert part["role"] in ("primary", "alternate")
        assert isinstance(data["boards"], int) and isinstance(data.get("warnings", []), list)
    except (KeyError, TypeError, ValueError, AssertionError, IndexError, AttributeError) as exc:
        return f"{path.name} is no record of a run: {type(exc).__name__} {exc}".rstrip()
    return data


def judge(cli, project_dir: Path, days: float = MAX_AGE_DAYS) -> Judgement:
    """What the project's stock.json says, as it lies there: the verdict a live run recorded for each
    line, while the record is no older than `days` and of the files there now. No network, no engine,
    and no quantity judged again: the record holds no vendor's count."""
    data = read_record(project_dir / SNAPSHOT)
    if isinstance(data, str):
        return Judgement([], data)
    read = datetime.datetime.fromisoformat(data["read"])
    if read.tzinfo is None:
        read = read.replace(tzinfo=datetime.UTC)
    age = (now() - read).total_seconds() / 86400
    made = Judgement([], "", data["read"], data["boards"])
    parts = [project_dir / p for p in data["inputs"]["parts"]]
    named = any(p["role"] == "alternate" for line in data["lines"] for p in line["parts"])
    stale = changed(data["inputs"]["files"], input_files(cli.ratings(), cli, project_dir, parts, named))
    recorded = [Judged(line["verdict"], line["said"], [], line["said"]) for line in data["lines"]]
    if stale:
        made.why = stale
    elif age < 0:
        made.why = f"the record was read at {data['read']}, after now"
    elif age > days:
        # Age softens only a record that was held: one that recorded a short or an unjudged line was
        # never a pass, and no count of days makes it one.
        made.why = f"the record is {age:.1f} days old, and {days:g} at the most are asked"
        was = Judgement(recorded)
        made.expired = was.held
        if not was.held:
            made.was_short = [line.kept for line in recorded if line.state == "fail"]
            made.why += f"; it did not say STOCK HELD: {_open(was.verdict)}"
    else:
        made.lines = recorded
        if made.lines:
            made.lines[0].warnings = made.lines[0].kept_warnings = list(data.get("warnings", []))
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
    short = [line.kept for line in made.lines if line.state == "fail"] or made.was_short
    return Held(True, False, _open(said), short, made.expired)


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
    """The judgement as a page, from the texts a file may hold: every line by its verdict."""
    out = [f"# Stock: {project_name}", "", made.verdict, ""]
    if made.read:
        out += [
            f"Read {made.read}, for {made.boards} board{'s' * (made.boards != 1)}. The page holds Via's "
            f"verdict for each line and no vendor's count or price: `workcenter stock` prints those. A "
            f"record older than {days:g} days judges nothing.",
            "",
        ]
    for state_, title in (
        ("fail", "Short"),
        ("not judged", "Not judged"),
        ("pass", "In stock"),
        ("nothing", "Nothing to ask"),
    ):
        found = [line.kept for line in made.lines if line.state == state_]
        if found:
            out += [f"## {title}: {len(found)}", "", *[f"- {text}" for text in found], ""]
    kept = [w for line in made.lines for w in line.kept_warnings]
    if kept:
        out += ["## Warnings", "", *[f"- {w}" for w in kept], ""]
    return "\n".join(out)


def result_of(cli, made: Judgement, strict: bool, page: Path | None, kept: bool = False):
    """A judgement as a Result of Via's kind: fail on a short line and on a record that judges
    nothing, and with --strict on what was not judged and on each warning. `kept`: with the texts a
    file may hold, in place of those for the terminal."""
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
    assembler = (args.assembler if args.assembler is not None else before.get("assembler") or "").lower()
    known = sources()
    try:
        if assembler and assembler not in ASSEMBLERS:
            raise ValueError(
                f"--assembler: `{assembler}` is none Via knows; it knows {', '.join(ASSEMBLERS) or 'none'}"
            )
        order = order_of(args.sources or os.environ.get(ORDER_ENV), known)
    except ValueError as exc:
        return cli.Result("stock", "fail", "a flag is not as the command reads it", {"failures": [str(exc)]})
    always = ASSEMBLERS[assembler].sources if assembler else ()
    order += [n for n in always if n not in order]
    if not keyed(dict(os.environ), ",".join(order)):
        needs = "; ".join(f"{n} needs {', '.join(known[n].needs)}" for n in order)
        return cli.Result(
            "stock",
            "skip",
            f"no source has its key in the environment, so nothing was read and {SNAPSHOT} is as it "
            f"was: {needs}",
        )
    run = Run(known, order, dict(os.environ), send, cli.FETCH_AGENT, always, args.all)
    folder.mkdir(parents=True, exist_ok=True)
    try:
        return collect(cli, project, folder, parts, boards, assembler, run)
    except FileNotFoundError:
        raise  # kicad-cli itself: `timed` names the engine
    except (ValueError, OSError) as exc:
        return cli.Result("stock", "fail", "a file is not as the command reads it", {"failures": [str(exc)]})


def heard(snapshot: dict) -> list[str]:
    """What a live run says once under its lines: each source that answered, as its terms ask it to be
    named, the Digi-Key call that was used, and each replacement Mouser suggests."""
    answers = [
        (p, n, g) for line in snapshot["lines"] for p in line["parts"] for n, g in p["answers"].items()
    ]
    out = []
    for name in snapshot["order"]:
        mine = [g for _, n, g in answers if n == name and g.get("state") in ANSWERED]
        if not mine:
            continue
        via = sorted({g["via"] for g in mine if g.get("via")})
        out.append(f"source: {ATTRIBUTION[name]}" + (f"; read by {', '.join(via)}" if via else ""))
    for part, name, got in answers:
        for other in got.get("suggested", []):
            out.append(
                f"suggested: {name} names {other} as a replacement for {part['mpn']}: put it in the row's "
                "`Alternates` to have it judged"
            )
    return list(dict.fromkeys(out))


def gate_stock(args, cli, project, out: Path, for_files: list | None = None):
    """The run's Result for the terminal. `for_files` takes the same Result with the texts a file may
    hold, for a caller that writes one (the timing log)."""
    folder = out / "stock"
    try:
        days = max_age(args.max_age if args.max_age is not None else os.environ.get(AGE_ENV))
    except ValueError as exc:
        return cli.Result("stock", "fail", "a flag is not as the command reads it", {"failures": [str(exc)]})
    if args.judge:
        if not (project.dir / SNAPSHOT).is_file():
            how = f"`workcenter stock {project.dir}` reads the sources and writes one"
            return cli.Result("stock", "skip", f"no {SNAPSHOT} in the project: {how}")
        made, said = judge(cli, project.dir, days), []
    else:
        snapshot = lookup(args, cli, project, folder)
        if not isinstance(snapshot, dict):
            return snapshot
        made, said = judge_live(snapshot), heard(snapshot)
        # The answers stay in memory. The file takes the lines, the part numbers and Via's verdicts.
        record = json.dumps(record_of(snapshot, made), indent=1) + "\n"
        (project.dir / SNAPSHOT).write_text(record, encoding="utf-8")
    folder.mkdir(parents=True, exist_ok=True)
    page = folder / "report.md"
    page.write_text(markdown(made, project.name, days), encoding="utf-8")
    kept = result_of(cli, made, args.strict, page, kept=True)
    (folder / "report.json").write_text(json.dumps(vars(kept), indent=2), encoding="utf-8")
    if for_files is not None:
        for_files.append(kept)
    shown = result_of(cli, made, args.strict, page)
    shown.details["heard"] = said
    return shown


def cmd_stock(args, cli) -> int:
    project = cli.find_project(args.project)
    out = cli.out_dir_for(project, args.out)
    for_files: list = []
    result = cli.timed(gate_stock)(args, cli, project, out, for_files)
    # The timing log is a file (build/timings.jsonl, or the one WORKCENTER_TIMINGS names): its line
    # takes the texts a file may hold, and never the terminal's, which name a vendor's counts.
    kept = for_files[0] if for_files else result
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
        "is not judged, an approved alternate counts. The answers are printed and held in memory only; "
        "<project>/stock.json takes the part numbers and the verdicts, no vendor's number. --judge "
        "reads that record and asks nobody; writes netlist.xml, report.md and report.json into "
        "<out>/stock/",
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
        "--assembler", help="the assembler whose own stock each line names (default: the snapshot's)"
    )
    p.add_argument(
        "--sources", help=f"the sources to ask, in order, comma-separated (default: {ORDER_ENV}, else all)"
    )
    p.add_argument(
        "--all", action="store_true", help="ask every source for every part, and every approved alternate"
    )
    p.add_argument(
        "--max-age",
        metavar="DAYS",
        help=f"a snapshot older than this judges nothing (default: {AGE_ENV}, else {MAX_AGE_DAYS:g})",
    )
    p.set_defaults(run=lambda a: cmd_stock(a, cli))
