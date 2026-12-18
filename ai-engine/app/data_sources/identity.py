"""Company identity service.

Canonical IDs:  NSE:<SYMBOL> for India, US:<TICKER> for United States.
Sources (official): NSE equity master list (CSV download) and SEC company_tickers.json.
"""
from __future__ import annotations

import csv
import io
import json
import logging
import re
import time
from dataclasses import asdict, dataclass

from ..config import DATA_DIR, settings
from .fetcher import client

log = logging.getLogger("identity")

NSE_LIST_URL = "https://nsearchives.nseindia.com/content/equities/EQUITY_L.csv"
SEC_TICKERS_URL = "https://www.sec.gov/files/company_tickers.json"
CACHE_SECONDS = 24 * 3600


@dataclass
class Identity:
    company_id: str
    ticker: str
    name: str
    exchange: str
    country: str
    currency: str
    isin: str | None = None
    cik: str | None = None

    def to_dict(self) -> dict:
        return asdict(self)


_cache: dict[str, list[Identity]] = {}


def _cached_file(name: str, url: str, ua: str | None = None) -> str | None:
    path = DATA_DIR / name
    if path.exists() and time.time() - path.stat().st_mtime < CACHE_SECONDS:
        return path.read_text(encoding="utf-8")
    try:
        res = client.get(url, ua=ua) if ua else client.get(url)
        path.write_text(res.text, encoding="utf-8")
        return res.text
    except Exception as exc:  # noqa: BLE001
        log.warning("could not refresh %s: %s", name, exc)
        return path.read_text(encoding="utf-8") if path.exists() else None


def _india() -> list[Identity]:
    if "IN" in _cache:
        return _cache["IN"]
    text = _cached_file("nse_equity_list.csv", NSE_LIST_URL)
    out: list[Identity] = []
    if text:
        reader = csv.DictReader(io.StringIO(text))
        for row in reader:
            row = {k.strip(): (v or "").strip() for k, v in row.items() if k}
            sym = row.get("SYMBOL")
            if not sym:
                continue
            out.append(Identity(f"NSE:{sym}", sym, row.get("NAME OF COMPANY", sym), "NSE", "IN", "INR",
                                isin=row.get("ISIN NUMBER") or None))
    _cache["IN"] = out
    return out


def _us() -> list[Identity]:
    if "US" in _cache:
        return _cache["US"]
    text = _cached_file("sec_company_tickers.json", SEC_TICKERS_URL, ua=settings.SEC_USER_AGENT)
    out: list[Identity] = []
    if text:
        for item in json.loads(text).values():
            t = str(item["ticker"]).upper()
            out.append(Identity(f"US:{t}", t, item["title"], "US", "US", "USD",
                                cik=str(item["cik_str"]).zfill(10)))
    _cache["US"] = out
    return out


def _norm(s: str) -> str:
    return re.sub(r"[^a-z0-9 ]", "", s.lower())


def search(q: str, market: str = "ALL", limit: int = 12) -> list[dict]:
    q = (q or "").strip()
    if not q:
        return []
    nq = _norm(q)
    uq = q.upper()
    pools = []
    if market in ("ALL", "IN"):
        pools += _india()
    if market in ("ALL", "US"):
        pools += _us()
    scored = []
    for ident in pools:
        name = _norm(ident.name)
        if ident.ticker == uq:
            score = 100
        elif ident.ticker.startswith(uq):
            score = 80 - len(ident.ticker)
        elif name.startswith(nq):
            score = 70
        elif f" {nq}" in f" {name}":
            score = 50
        else:
            continue
        if ident.country == "IN":
            score += 1  # mild preference for India on ties
        scored.append((score, ident))
    scored.sort(key=lambda x: -x[0])
    return [i.to_dict() for _, i in scored[:limit]]


_SUFFIX = re.compile(r"\b(limited|ltd|incorporated|inc|plc|pvt|private|the|co|company)\b")
_ISIN = re.compile(r"^IN[A-Z0-9]{9}[0-9]$")
_SYN = {"pharmaceuticals": "pharma", "pharmaceutical": "pharma", "fertilizers": "fertilisers", "fertilizer": "fertiliser",
        "i": "india", "corp": "corporation", "technolgies": "technologies", "tech": "technologies", "inds": "industries",
        "eng": "engineering", "intl": "international", "fin": "finance", "svcs": "services", "mfg": "manufacturing"}
_INDIA_HINT = re.compile(r"\b(ltd|limited|india|bharat|pvt)\b", re.I)


def _name_key(s: str) -> str:
    """Comparable company-name key: 'Mahindra & Mahindra Ltd.' and 'MAHINDRA AND MAHINDRA LIMITED' agree."""
    s = (s or "").lower().replace("&", " and ")
    s = re.sub(r"[^a-z0-9 ]", " ", s)
    s = _SUFFIX.sub(" ", s)
    s = re.sub(r"\b([a-z]) +(?=[a-z]\b)", r"\1", re.sub(r"\s+", " ", s))  # 'J K Cement' -> 'JK Cement'
    s = " ".join(_SYN.get(w, w) for w in s.split())
    return re.sub(r"\s+", " ", s).strip()


_index: dict[str, dict] = {}


def _name_index(country: str) -> dict:
    if country not in _index:
        pool = _india() if country == "IN" else _us()
        by_name, by_isin, by_ticker = {}, {}, {}
        for i in pool:
            by_name.setdefault(_name_key(i.name), i)
            by_ticker.setdefault(i.ticker, i)
            if i.isin:
                by_isin[i.isin] = i
        _index[country] = {"name": by_name, "isin": by_isin, "ticker": by_ticker}
    return _index[country]


def _fuzzy(key: str, names: dict) -> tuple[Identity | None, float]:
    """Best close name match (same first word, high string similarity); used for spelling/abbreviation drift."""
    from difflib import SequenceMatcher

    first = key[:4]
    best, best_s = None, 0.0
    for k, ident in names.items():
        if not k.startswith(first):
            continue
        s = SequenceMatcher(None, key, k).ratio()
        if s > best_s:
            best, best_s = ident, s
    return best, best_s


def resolve_ex(query: str) -> tuple[Identity | None, str]:
    """resolve() plus how the match was made: id, ticker, isin, name, fuzzy, prefix, search or none."""
    q = (query or "").strip().strip('"').strip()
    if not q:
        return None, "none"
    if ":" in q:
        prefix, t = q.split(":", 1)
        t = t.strip().upper()
        if prefix.upper() in ("NSE", "IN", "BSE"):
            hit = _name_index("IN")["ticker"].get(t)
            # NSE list can lag new listings; still allow the id through
            return (hit or Identity(f"NSE:{t}", t, t, "NSE", "IN", "INR")), "id"
        return _name_index("US")["ticker"].get(t), ("id" if _name_index("US")["ticker"].get(t) else "none")
    up = q.upper()
    if _ISIN.match(up):
        hit = _name_index("IN")["isin"].get(up)
        return hit, ("isin" if hit else "none")
    if re.fullmatch(r"[A-Z0-9&\-]{1,20}", up) and " " not in q:
        for c in ("IN", "US"):
            hit = _name_index(c)["ticker"].get(up)
            if hit:
                return hit, "ticker"
    key = _name_key(q)
    if not key:
        return None, "none"
    india_hint = bool(_INDIA_HINT.search(q))
    hit = _name_index("IN")["name"].get(key)
    if hit:
        return hit, "name"
    cand, s = _fuzzy(key, _name_index("IN")["name"])
    if cand and s >= 0.86:
        return cand, "fuzzy"
    # 'Bajaj Finance' -> 'Bajaj Finance Limited' handled above; 'HDFC Life' -> 'HDFC Life Insurance Company'
    pref = [i for k, i in _name_index("IN")["name"].items() if k.startswith(key + " ")]
    if len(pref) == 1:
        return pref[0], "prefix"
    if not india_hint:  # only names without an Indian legal suffix may fall back to US issuers
        hit = _name_index("US")["name"].get(key)
        if hit:
            return hit, "name"
        if not pref:
            hits = search(q, market="ALL", limit=1)
            if hits:
                return Identity(**hits[0]), "search"
    if pref:  # several prefix matches: the shortest name is usually the parent company
        return sorted(pref, key=lambda i: len(i.name))[0], "prefix"
    return None, "none"


def resolve(query: str) -> Identity | None:
    """Accepts canonical ids (NSE:TCS, US:AAPL), bare tickers (TCS, AAPL), ISINs or company names.

    Names are matched against the NSE list first (ignoring Ltd/Limited, '&' vs 'and', punctuation), so
    'Infosys Ltd.' resolves to NSE:INFY rather than the US-listed ADR.
    """
    return resolve_ex(query)[0]


def resolve_many(queries: list[str]) -> dict:
    """Bulk resolution for the ranking page: matched ids (deduplicated), unmatched entries and duplicates."""
    matched, unmatched, dupes, seen = [], [], [], {}
    for q in queries:
        ident, how = resolve_ex(q)
        if not ident:
            unmatched.append(q)
            continue
        if ident.company_id in seen:
            dupes.append({"query": q, "same_as": seen[ident.company_id]})
            continue
        seen[ident.company_id] = q
        matched.append({"query": q, "company_id": ident.company_id, "name": ident.name, "match": how})
    return {"matched": matched, "unmatched": unmatched, "duplicates": dupes}
