"""stockopen — the sources of `workcenter stock` that need no key, and the machine's cache of them.

`pcbparts` asks pcbparts.dev, a third party's hosted server, for JLCPCB's parts library by maker part
number: 1 request answers up to 50 parts with each part's C-number, its class (basic, preferred,
extended) and a daily stock figure with its date. A part its list lacks is unknown, never 0: the list
holds parts in stock only. `jlcpcb` reads JLCPCB's own count for 1 C-number from the page its parts
library shows a visitor, and only for a thin line: one whose listed stock is under 10 times the need or
under 1000. It judges on the smaller of the 2 counts JLCPCB shows. `pcbparts-mouser` asks pcbparts.dev
for Mouser's stock of a part JLCPCB does not list, 10 parts a run at the most: that lookup shares a
small daily limit among all its users.

Neither JLCPCB's page nor pcbparts.dev is an API with a contract: each shape here is the one seen on
2026-12-10, and an answer of another shape is `bad answer`, never a guess. The maker part numbers of a
board go to pcbparts.dev when it is asked; `--sources` and WORKCENTER_STOCK_SOURCES leave it out.

Standard library only, as the CLI is (AGENTS.md invariant 3).
"""

from __future__ import annotations

import json
import os
import time
import urllib.parse
from pathlib import Path

import stock
from stock import Source, Trouble, answer, lifecycle, price, read_json, refused, same, whole

PCBPARTS = "https://pcbparts.dev/mcp"
JLCPCB = "https://cart.jlcpcb.com/shoppingCart/smtGood/getComponentDetail"
DEEP_TIMES, DEEP_LEAST = 10, 1000  # a listed stock at or above both is not read live
MOUSER_CAP = 10  # parts a run asks pcbparts.dev's Mouser lookup for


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
    whole_answer = read_json((data[0] if data else text).encode())
    result = whole_answer.get("result") if isinstance(whole_answer, dict) else None
    if not isinstance(result, dict):
        raise Trouble("bad answer", "the answer holds no result")
    content = result.get("content") or [{}]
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
            except Trouble as exc:
                self.trouble = exc
                return
            for row in held["results"]:
                if isinstance(row, dict):
                    self.found[str(row.get("input", "")).upper()] = (row, str(held.get("data_as_of", "")))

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
                "library": r.get("library_type", ""),
                "url": f"https://jlcpcb.com/partdetail/{r.get('lcsc', '')}",
            }
            for r in rows
        ]
        return {**answer("ok", "", offers, json.dumps(row, sort_keys=True).encode()), "as_of": as_of}


def code_of(mpn: str, answers: dict, run) -> str:
    """A part's C-number: the one pcbparts listed, else the parts row's own."""
    listed = answers.get("pcbparts", {})
    found = next((o["sku"] for o in listed.get("offers", []) if o.get("sku")), "")
    return found or run.codes.get(mpn.upper(), "")


class Jlcpcb(Source):
    """JLCPCB's own count for 1 C-number, as its parts library shows it, read for a thin line only."""

    name = "jlcpcb"
    cost = "no key"
    limits = "1 request a second, and only lines whose listed stock is thin"
    cache_hours = 6
    pause = 1.0  # seconds between 2 requests

    def __init__(self) -> None:
        self.code, self.asked = "", 0

    def skip(self, mpn: str, need: int, answers: dict, run) -> str:
        listed = answers.get("pcbparts", {})
        if listed.get("state") == "ok" and listed["stock"] >= max(DEEP_TIMES * need, DEEP_LEAST):
            return f"its listed stock is deep: {listed['stock']} for {need}"
        self.code = code_of(mpn, answers, run)
        return "" if self.code else "no C-number is known for it"

    def read(self, mpn: str, env: dict, call) -> dict:
        if self.asked:
            time.sleep(self.pause)
        self.asked += 1
        query = urllib.parse.urlencode({"componentCode": self.code})
        status, headers, body = call("GET", f"{JLCPCB}?{query}", {"Accept": "application/json"})
        refused(status, headers)
        held = read_json(body)
        data = held.get("data") if isinstance(held, dict) else None
        # a C-number JLCPCB does not know: `code` 400 inside HTTP 200, or an object of nulls
        if not isinstance(held, dict) or held.get("code") != 200 or not isinstance(data, dict):
            return answer("not found", f"JLCPCB knows no {self.code}", body=body)
        if not data.get("componentCode") or not same(data.get("componentModelEn"), mpn):
            said = data.get("componentModelEn") or "no part"
            return answer("not found", f"{self.code} is {said} at JLCPCB", body=body)
        counts = [
            c for c in (whole(data.get("stockCount")), whole(data.get("canPresaleNumber"))) if c is not None
        ]
        if not counts:
            raise Trouble("bad answer", "the answer holds no stockCount")
        offer = {
            "sku": data["componentCode"],
            "mpn": data["componentModelEn"],
            "manufacturer": data.get("componentBrandEn") or "",
            "stock": min(counts),
            "breaks": [],
            "lifecycle": "",
            "library": data.get("componentLibraryType") or "",
            "moq": whole(data.get("leastNumber")),
            "url": f"https://jlcpcb.com/partdetail/{data['componentCode']}",
        }
        return answer("ok", "", [offer], body)


class PcbPartsMouser(Source):
    """Mouser's stock of a part JLCPCB does not list, through pcbparts.dev's lookup."""

    name = "pcbparts-mouser"
    cost = "no key; pcbparts.dev's own, shared by all its users"
    limits = f"{MOUSER_CAP} parts a run"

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
        hours = getattr(source, "cache_hours", 0)
        entry = None if self.fresh or not hours else self._file(source.name).get(key.upper())
        if not isinstance(entry, dict) or stock.clock.stamp() - entry.get("at", 0) > hours * 3600:
            return None
        return {**entry["answer"], "cached": True}

    def put(self, source: Source, key: str, got: dict) -> None:
        if not getattr(source, "cache_hours", 0) or got.get("state") not in stock.ANSWERED:
            return
        self._file(source.name)[key.upper()] = {"at": stock.clock.stamp(), "answer": got}
        try:
            self.folder.mkdir(parents=True, exist_ok=True)
            (self.folder / f"{source.name}.json").write_text(json.dumps(self.held[source.name]), "utf-8")
        except OSError:
            pass
