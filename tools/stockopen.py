"""stockopen — the sources of `workcenter stock` that need no key, and the machine's cache of them.

`pcbparts` asks pcbparts.dev, a third party's hosted server, for JLCPCB's parts library by maker part
number: 1 request answers up to 50 parts with each part's C-number, its class (basic, preferred,
extended) and a daily stock figure with its date. A part its list lacks is unknown, never 0: the list
holds parts in stock only. `jlcparts` finds a C-number in the jlcparts index, 1 file of a third party's
copy of JLCPCB's parts list, when pcbparts.dev gave none; no stock is read from it. `jlcpcb` reads
JLCPCB's own count for 1 C-number from the JSON its parts library shows a visitor, or from the part's
page when that gives no answer. On a board of 100 lines or fewer it reads every line that has a
C-number, 1 request a second: the daily list is a finder, not a count (it differed from JLCPCB's own
count by more than 2 times for 1 part read on 2026-12-10). Above 100 lines it reads the thin lines
only: those whose listed stock is under 10 times the need or under 1000. It judges on the smaller of
the 2 counts JLCPCB shows, in stock and for pre-sale, and keeps both. `pcbparts-mouser` asks pcbparts.dev
for Mouser's stock of a part JLCPCB does not list, 10 parts a run at the most: that lookup shares a
small daily limit among all its users.

Neither JLCPCB's page nor pcbparts.dev is an API with a contract: each shape here is the one seen on
2026-12-10, and an answer of another shape is `bad answer`, never a guess. The maker part numbers of a
board go to pcbparts.dev when it is asked; `--sources` and WORKCENTER_STOCK_SOURCES leave it out.

Standard library only, as the CLI is (AGENTS.md invariant 3).
"""

from __future__ import annotations

import gzip
import io
import json
import os
import re
import time
import urllib.parse
from pathlib import Path

import stock
from stock import Source, Trouble, answer, lifecycle, price, read_json, refused, same, whole

PCBPARTS = "https://pcbparts.dev/mcp"
JLCPCB = "https://cart.jlcpcb.com/shoppingCart/smtGood/getComponentDetail"
DEEP_TIMES, DEEP_LEAST = 10, 1000  # a listed stock at or above both is not read live
MOUSER_CAP = 10  # parts a run asks pcbparts.dev's Mouser lookup for
LIVE_ALL = 100  # a board of this many lines or fewer has every line with a C-number read live
JLCPARTS = "https://yaqwsx.github.io/jlcparts/data/search-index.tsv.gz"
PAGE = "https://jlcpcb.com/partdetail/"
CLASSES = {"base": "basic", "expand": "extended"}  # JLCPCB's own words for a part's class


def tool(call, name: str, arguments: dict) -> dict:
    """1 tool of pcbparts.dev's server: a JSON-RPC `tools/call`, answered as 1 `data:` line of an event
    stream, or as plain JSON. The tool's own object comes back."""
    ask = {
        "jsonrpc": "2.0",
        "id": 1,
        "method": "tools/call",
        "params": {"name": name, "arguments": arguments},
    }
    headers = {"Content-Type": "application/json", "Accept": "application/json, text/event-stream"}
    status, answered, body = call("POST", PCBPARTS, headers, json.dumps(ask).encode())
    refused(status, answered)
    try:
        text = body.decode("utf-8")
    except UnicodeDecodeError:
        raise Trouble("bad answer", "the body is no UTF-8") from None
    data = [line[5:].strip() for line in text.splitlines() if line.startswith("data:")]
    if data:
        # Every `data:` line is read: the one answer to this call is the JSON-RPC response of id 1. A
        # stream of 2 such answers, or of none, is no answer to take.
        sent = [read_json(line.encode()) if line.startswith("{") else None for line in data]
        answers = [
            a for a in sent if isinstance(a, dict) and a.get("id") == 1 and ("result" in a or "error" in a)
        ]
        if len(answers) != 1:
            raise Trouble("bad answer", f"the event stream holds {len(answers)} answers")
        whole_answer = answers[0]
    else:
        whole_answer = read_json(text.encode())
    result = whole_answer.get("result") if isinstance(whole_answer, dict) else None
    if not isinstance(result, dict):
        raise Trouble("bad answer", "the answer holds no result")
    content = result.get("content")
    content = content if isinstance(content, list) and content else [{}]
    words = str(content[0].get("text", "")) if isinstance(content[0], dict) else ""
    if result.get("isError"):
        limited = "limit" in words.lower() or "quota" in words.lower()
        raise Trouble("rate limit" if limited else "bad answer", " ".join(words.split())[:200])
    held = result.get("structuredContent")
    if not isinstance(held, dict):
        held = read_json(words.encode())
    if not isinstance(held, dict) or not isinstance(held.get("results"), list):
        raise Trouble("bad answer", "the tool's answer holds no results")
    return held


class PcbParts(Source):
    """JLCPCB's parts library by maker part number, from pcbparts.dev's daily list."""

    name = "pcbparts"
    cost = "no key; a third party's server, which sees the part numbers asked"
    limits = "50 parts a request"
    cache_hours = 24

    def __init__(self) -> None:
        self.found: dict[str, tuple[dict, str]] = {}
        self.trouble: Trouble | None = None

    def prepare(self, mpns: list[str], env: dict, call) -> None:
        """Ask for many parts in requests of 50. What goes wrong is kept and answered at each part."""
        ask = [m for m in dict.fromkeys(mpns) if m.upper() not in self.found]
        for start in range(0, len(ask), 50):
            try:
                held = tool(call, "jlc_get_parts", {"parts": ask[start : start + 50]})
                for row in held["results"]:
                    if isinstance(row, dict):
                        self.found[str(row.get("input", "")).upper()] = (row, str(held.get("data_as_of", "")))
            except Trouble as exc:
                self.trouble = exc
                return
            except Exception as exc:
                # Run.prepare is outside Source.ask's net: an answer of a shape no schema writes (an
                # object where a list stands) is named by its kind, as Source.ask names it, never a
                # traceback. Its own words may hold a piece of the answer.
                self.trouble = Trouble(
                    "bad answer", f"the answer is not as its schema writes it ({type(exc).__name__})"
                )
                return

    def read(self, mpn: str, env: dict, call) -> dict:
        if mpn.upper() not in self.found:
            self.prepare([mpn], env, call)
        if mpn.upper() not in self.found:
            raise self.trouble or Trouble("bad answer", "the answer leaves the part out")
        row, as_of = self.found[mpn.upper()]
        rows = [r for r in row.get("results") or [] if isinstance(r, dict) and same(r.get("model"), mpn)]
        if not rows:
            # its list holds parts in stock only: a part it lacks may be at 0, or never carried
            gone = "gone from its daily list" if row.get("gone") else "not in its daily list"
            raise Trouble("unknown", f"{gone} of {as_of or 'no date'}, which holds parts in stock only")
        offers = [
            {
                "sku": str(r.get("lcsc", "")),
                "mpn": r["model"],
                "manufacturer": r.get("manufacturer", ""),
                "stock": whole(r.get("stock")) or 0,
                "breaks": [
                    [whole(p.get("qty")), price(p.get("price"))]
                    for p in r.get("prices") or []
                    if isinstance(p, dict)
                ],
                "currency": "USD",
                "lifecycle": lifecycle((r.get("lifecycle") or {}).get("status")),
                "library": "preferred" if r.get("preferred") else str(r.get("library_type") or "").lower(),
                "url": f"{PAGE}{r.get('lcsc', '')}",
            }
            for r in rows
        ]
        return {**answer("ok", "", offers, json.dumps(row, sort_keys=True).encode()), "as_of": as_of}


def code_of(mpn: str, answers: dict, run) -> str:
    """A part's C-number: the one pcbparts listed, else the parts row's own, else the one the
    jlcparts index holds."""
    listed = answers.get("pcbparts", {})
    found = next((o["sku"] for o in listed.get("offers", []) if o.get("sku")), "")
    return found or run.codes.get(mpn.upper(), "") or answers.get("jlcparts", {}).get("code", "")


class Jlcparts(Source):
    """The C-number of a part pcbparts.dev gave none for, from the jlcparts index: a line a part with
    its C-number, a shard's name and the part's words in lower case, the part number second. Only a
    part number that is the one asked counts. The file is kept on the machine for 24 h. Its stock, and
    the shards that hold it, are not read: a C-number found here is read live at JLCPCB, whose answer
    names the class."""

    name = "jlcparts"
    cost = "no key; 1 file of about 10 MB from a third party's copy of JLCPCB's parts list"
    limits = "1 request a day"
    index_hours = 24
    FILE = "jlcparts-index.tsv.gz"

    def __init__(self) -> None:
        self.run = None
        self.found: dict[bytes, list[str]] = {}
        self.scanned: set[bytes] = set()
        self.trouble: Trouble | None = None

    def skip(self, mpn: str, need: int, answers: dict, run) -> str:
        self.run = run
        return "its C-number is known" if code_of(mpn, answers, run) else ""

    def index(self, call) -> bytes:
        """The index file: the machine's copy while it is under 24 h old, else 1 request."""
        cache = getattr(self.run, "cache", None)
        kept = cache.folder / self.FILE if cache else None
        mark = cache.folder / "jlcparts-index.json" if cache else None
        if kept is not None and not cache.fresh:
            try:
                at = json.loads(mark.read_text(encoding="utf-8"))["at"]
                if 0 <= stock.clock.stamp() - at <= self.index_hours * 3600:
                    return kept.read_bytes()
            except (OSError, ValueError, KeyError, TypeError):
                pass
        status, headers, body = call("GET", JLCPARTS, {})
        refused(status, headers)
        if status != 200:
            raise Trouble("bad answer", f"HTTP {status}")
        if self.run is not None:
            self.run.requests[self.name] = self.run.requests.get(self.name, 0) + 1
        if kept is not None:
            try:
                cache.folder.mkdir(parents=True, exist_ok=True)
                kept.write_bytes(body)
                mark.write_text(json.dumps({"at": stock.clock.stamp()}), encoding="utf-8")
            except OSError:
                pass
        return body

    def read(self, mpn: str, env: dict, call) -> dict:
        key = mpn.strip().lower().encode()
        if key not in self.scanned:
            if self.trouble:
                raise self.trouble
            want = {key, *(m.strip().lower().encode() for m in getattr(self.run, "wanted", []))}
            try:
                lines = 0
                with gzip.GzipFile(fileobj=io.BytesIO(self.index(call))) as text:
                    for line in text:
                        code, _, rest = line.partition(b"\t")
                        words = rest.partition(b"\t")[2].split(b" ", 2)
                        if len(words) < 2 or not re.fullmatch(rb"C\d+", code) or words[0] != code.lower():
                            continue
                        lines += 1
                        if words[1].strip() in want:
                            self.found.setdefault(words[1].strip(), []).append(code.decode())
                if not lines:
                    raise Trouble("bad answer", "the index holds no line of the form read")
            except (OSError, EOFError) as exc:
                self.trouble = Trouble(
                    "bad answer", f"the index is no gzip file: {' '.join(str(exc).split())}"
                )
                raise self.trouble from None
            except Trouble as exc:
                self.trouble = exc
                raise
            self.scanned |= want
        codes = self.found.get(key)
        if not codes:
            raise Trouble("unknown", "not in the jlcparts index, which is no count of 0")
        return {**answer("found"), "code": codes[0], **({"also": codes[1:]} if len(codes) > 1 else {})}


class Jlcpcb(Source):
    """JLCPCB's own count for 1 C-number, as its parts library shows it: for every line with a
    C-number on a board of 100 lines or fewer, and above that for a thin line only. Nothing under
    jlcpcb.com/api is read: JLCPCB's robots.txt disallows it."""

    name = "jlcpcb"
    cost = "no key"
    limits = "1 request a second; every line of a board of 100 lines or fewer, else the thin lines"
    cache_hours = 6
    pause = 1.0  # seconds between 2 requests

    def __init__(self) -> None:
        self.code, self.asked = "", 0

    def cache_key(self, mpn: str) -> str:
        """The cache keeps an answer under the C-number it asked: a row whose C-number is fixed asks
        again, and an answer about another part is never served for it."""
        return f"{mpn}@{self.code}"

    def skip(self, mpn: str, need: int, answers: dict, run) -> str:
        listed = answers.get("pcbparts", {})
        deep = listed.get("state") == "ok" and listed["stock"] >= max(DEEP_TIMES * need, DEEP_LEAST)
        if deep and len(run.wanted) > LIVE_ALL and not run.every:
            return (
                f"its listed stock is deep: {listed['stock']} for {need}, on a board of over {LIVE_ALL} lines"
            )
        self.code = code_of(mpn, answers, run)
        return "" if self.code else "no C-number is known for it"

    def get(self, url: str, accept: str, call) -> tuple[int, dict, bytes]:
        if self.asked:
            time.sleep(self.pause)
        self.asked += 1
        status, headers, body = call("GET", url, {"Accept": accept})
        refused(status, headers)  # a 429 or a 403 ends the source for the run
        return status, headers, body

    def read(self, mpn: str, env: dict, call) -> dict:
        query = urllib.parse.urlencode({"componentCode": self.code})
        try:
            status, _, body = self.get(f"{JLCPCB}?{query}", "application/json", call)
            if status != 200:
                raise Trouble("bad answer", f"HTTP {status}")
            held = read_json(body)
        except Trouble as exc:
            if exc.state in stock.ENDS_SOURCE:
                raise
            return self.page(mpn, call, exc)
        data = held.get("data") if isinstance(held, dict) else None
        if not isinstance(held, dict):
            return self.page(mpn, call, Trouble("bad answer", "the body is no JSON object"))
        # A C-number JLCPCB does not know is `code` 400 inside HTTP 200 (or 200 with an object of
        # nulls, below). Any other code is JLCPCB failing to answer (a busy system, a limit), never
        # a count of 0: the part's page is read in its place.
        code = held.get("code")
        if code == 400 and not isinstance(data, dict):
            return answer("not found", f"JLCPCB knows no {self.code}", body=body)
        if code != 200 or not isinstance(data, dict):
            said = " ".join(str(held.get("message") or "no message").split())[:120]
            return self.page(mpn, call, Trouble("bad answer", f"code {code}: {said}"))
        if not data.get("componentCode") or not same(data.get("componentModelEn"), mpn):
            said = data.get("componentModelEn") or "no part"
            return answer("not found", f"{self.code} is {said} at JLCPCB", body=body)
        held_now, presale = whole(data.get("stockCount")), whole(data.get("canPresaleNumber"))
        if held_now is None:
            raise Trouble("bad answer", "the answer holds no stockCount")
        kind = str(data.get("componentLibraryType") or "")
        offer = {
            "sku": data["componentCode"],
            "mpn": data["componentModelEn"],
            "manufacturer": data.get("componentBrandEn") or "",
            "stock": held_now if presale is None else min(held_now, presale),
            "breaks": [],
            "lifecycle": "",
            "library": CLASSES.get(kind, kind),
            "moq": whole(data.get("leastNumber")),
            "url": f"{PAGE}{data['componentCode']}",
        }
        return {**answer("ok", "", [offer], body), "counts": {"stock": held_now, "presale": presale}}

    def page(self, mpn: str, call, first: Trouble) -> dict:
        """The part's own page, when the JSON gave no answer: it holds the same 2 counts in its
        script, and the part number in its title. A page that shows no 1 pair of counts, or another
        part's name, is `bad answer`."""
        status, _, body = self.get(f"{PAGE}{self.code}", "text/html", call)
        if status == 404:
            return answer("not found", f"JLCPCB has no page for {self.code}", body=body)
        text = body.decode("utf-8", "replace")
        pairs = set(re.findall(r'canPresaleNumber\\?":(\d+|null),\\?"overseasStockCount\\?":(\d+)', text))
        title = re.search(r"<title>([^|<]+)\|", text)
        why = f"{first.state} ({first.why}) from its JSON, and"
        if status != 200 or self.code not in text or len(pairs) != 1 or not title:
            raise Trouble("bad answer", f"{why} the page of {self.code} shows no 1 pair of counts")
        if not same(title.group(1), mpn):
            raise Trouble("bad answer", f"{why} the page of {self.code} is of {title.group(1).strip()}")
        presale, held_now = next(iter(pairs))
        counts = {"stock": int(held_now), "presale": whole(presale)}
        offer = {"sku": self.code, "mpn": mpn, "stock": min(c for c in counts.values() if c is not None)}
        offer |= {"breaks": [], "lifecycle": "", "library": "", "url": f"{PAGE}{self.code}"}
        return {**answer("ok", "", [offer], body), "counts": counts, "via": "JLCPCB's part page"}


class PcbPartsMouser(Source):
    """Mouser's stock of a part JLCPCB does not list, through pcbparts.dev's lookup."""

    name = "pcbparts-mouser"
    cost = "no key; pcbparts.dev's own, shared by all its users"
    limits = f"{MOUSER_CAP} parts a run"
    cache_hours = 24  # its lookups share a small daily count among all its users: a part is asked once a day

    def __init__(self) -> None:
        self.asked = 0

    def skip(self, mpn: str, need: int, answers: dict, run) -> str:
        if answers.get("pcbparts", {}).get("state") == "ok":
            return "JLCPCB lists it"
        return f"the run's {MOUSER_CAP} lookups are spent" if self.asked >= MOUSER_CAP else ""

    def read(self, mpn: str, env: dict, call) -> dict:
        self.asked += 1
        held = tool(call, "mouser_get_part", {"part_number": mpn})
        body = json.dumps(held, sort_keys=True).encode()
        offers = [
            {
                "sku": str(r.get("part_number", "")),
                "mpn": r["mfr_part_number"],
                "manufacturer": r.get("manufacturer", ""),
                "stock": whole(r.get("stock")) or 0,
                "breaks": [
                    [whole(p.get("qty")), price(p.get("price"))]
                    for p in r.get("price_breaks") or []
                    if isinstance(p, dict)
                ],
                "currency": r.get("currency", ""),
                "lifecycle": lifecycle(r.get("lifecycle_status")),
                "moq": whole(r.get("min_qty")),
                "url": r.get("product_url", ""),
            }
            for r in held["results"]
            if isinstance(r, dict) and same(r.get("mfr_part_number"), mpn)
        ]
        if not offers:
            # Mouser not carrying a part says nothing of who else has it: unknown, never a count of 0
            raise Trouble("unknown", "Mouser does not list it")
        return {**answer("ok", "", offers, body), "as_of": str(held.get("observed_at", ""))}


# ---------------------------------------------------------------- the machine's cache


def cache_dir(env: dict) -> Path:
    """The user's cache folder for stock answers: never a project's folder."""
    base = env.get("XDG_CACHE_HOME") or os.path.join(os.path.expanduser("~"), ".cache")
    return Path(base) / "workcenter" / "stock"


class Cache:
    """Each keyless source's answers, kept for that source's hours in 1 file of the user's cache
    folder. A cache that cannot be read or written holds nothing: the source is asked."""

    def __init__(self, env: dict, fresh: bool = False):
        self.folder, self.fresh, self.held = cache_dir(env), fresh, {}

    def _file(self, name: str) -> dict:
        if name not in self.held:
            try:
                self.held[name] = json.loads((self.folder / f"{name}.json").read_text(encoding="utf-8"))
            except (OSError, ValueError):
                self.held[name] = {}
        return self.held[name]

    def get(self, source: Source, key: str) -> dict | None:
        """The kept answer, while it is an answer (a state that says what the source holds) read at
        most the source's hours ago. An entry with no answer, or stamped later than now (a clock set
        back), holds nothing: the source is asked."""
        hours = getattr(source, "cache_hours", 0)
        key = source.cache_key(key) if hasattr(source, "cache_key") else key
        entry = None if self.fresh or not hours else self._file(source.name).get(key.upper())
        if not isinstance(entry, dict) or not isinstance(entry.get("answer"), dict):
            return None
        at = entry.get("at")
        if not isinstance(at, (int, float)) or isinstance(at, bool):
            return None
        if not 0 <= stock.clock.stamp() - at <= hours * 3600:
            return None
        if entry["answer"].get("state") not in stock.ANSWERED:
            return None
        return {**entry["answer"], "cached": True}

    def put(self, source: Source, key: str, got: dict) -> None:
        if not getattr(source, "cache_hours", 0) or got.get("state") not in stock.ANSWERED:
            return
        key = source.cache_key(key) if hasattr(source, "cache_key") else key
        self._file(source.name)[key.upper()] = {"at": stock.clock.stamp(), "answer": got}
        try:
            self.folder.mkdir(parents=True, exist_ok=True)
            (self.folder / f"{source.name}.json").write_text(json.dumps(self.held[source.name]), "utf-8")
        except OSError:
            pass
