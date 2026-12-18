"""NSE public market data for one stock: price/volume/delivery, bulk & block deals, insider trades, large-holder
(takeover-code) disclosures and exchange filings.

robots.txt of www.nseindia.com allows these paths. Requests go through the polite client: no cookies, no login,
1.5 s between calls, and a refusal (401/403) is reported, never worked around.
"""
from __future__ import annotations

import re
from datetime import date, datetime, timedelta
from urllib.parse import quote

from ..db import now_iso, store
from .fetcher import client

API = "https://www.nseindia.com/api/"
MAX_NEW_INSIDER_FILES = 15   # per refresh; parsed filings are cached for good
_index_cache: dict[tuple, dict] = {}


def _num(x):
    try:
        return float(str(x).replace(",", "").strip())
    except (TypeError, ValueError):
        return None


def _date(s: str | None) -> str | None:
    """'17-DEC-2026', '18-Dec-2026 18:34:24' or '2026-12-07' -> '2026-12-17'."""
    s = (s or "").strip()
    if re.match(r"\d{4}-\d{2}-\d{2}", s):
        return s[:10]
    try:
        return datetime.strptime(s[:11].title(), "%d-%b-%Y").date().isoformat()
    except ValueError:
        return None


def _dmy(d: date) -> str:
    return d.strftime("%d-%m-%Y")


def _get(path: str) -> list[dict]:
    js = client.get(API + path, retries=1, timeout=30).json()
    data = js if isinstance(js, list) else (js.get("data") or [])
    return data if isinstance(data, list) else []


def daily(symbol: str, months: int = 6) -> list[dict]:
    """Oldest first: close, volume, delivered quantity and delivery % per trading day. NSE returns at most 70 rows a call."""
    out, end = {}, date.today()
    for _ in range(max(1, round(months / 3))):
        start = end - timedelta(days=91)
        for series in ("EQ", "ALL"):     # trade-to-trade stocks are not in the EQ series
            rows = _get(f"historicalOR/generateSecurityWiseHistoricalData?from={_dmy(start)}&to={_dmy(end)}"
                        f"&symbol={quote(symbol)}&type=priceVolumeDeliverable&series={series}")
            if rows:
                break
        for r in rows:
            if r.get("CH_SERIES") not in ("EQ", "BE", "BZ", "SM", "ST"):
                continue
            d = _date(r.get("mTIMESTAMP"))
            close, prev = _num(r.get("CH_CLOSING_PRICE")), _num(r.get("CH_PREVIOUS_CLS_PRICE"))
            if d and close:
                out[d] = {"date": d, "close": close, "prev_close": prev, "volume": _num(r.get("CH_TOT_TRADED_QTY")),
                          "deliv_qty": _num(r.get("COP_DELIV_QTY")), "deliv_pct": _num(r.get("COP_DELIV_PERC"))}
        end = start - timedelta(days=1)
    return [out[k] for k in sorted(out)]


def index_returns(months: int = 6, name: str = "NIFTY 500") -> dict[str, float]:
    """date -> one-day return of the market index (cached for the day, shared by all stocks)."""
    key = (name, months, date.today().isoformat(), datetime.now().hour)
    if key in _index_cache:
        return _index_cache[key]
    closes, end = {}, date.today()
    for _ in range(max(1, round(months / 3))):
        start = end - timedelta(days=91)
        for r in _get(f"historicalOR/indicesHistory?indexType={quote(name)}&from={_dmy(start)}&to={_dmy(end)}"):
            d, c = _date(r.get("EOD_TIMESTAMP")), _num(r.get("EOD_CLOSE_INDEX_VAL"))
            if d and c:
                closes[d] = c
        end = start - timedelta(days=1)
    ds = sorted(closes)
    out = {b: closes[b] / closes[a] - 1 for a, b in zip(ds, ds[1:])}
    _index_cache.clear()
    _index_cache[key] = out
    return out


def deals(symbol: str, days: int = 365) -> list[dict]:
    """Bulk deals (one client trading over 0.5% of the company's shares in a day) and block deals (large
    negotiated window trades), newest first."""
    today = date.today()
    out, seen = [], set()
    for kind in ("bulk", "block"):
        for r in _get(f"historicalOR/bulk-block-short-deals?optionType={kind}_deals&symbol={quote(symbol)}"
                      f"&from={_dmy(today - timedelta(days=days))}&to={_dmy(today)}"):
            d, q, p = _date(r.get("BD_DT_DATE")), _num(r.get("BD_QTY_TRD")), _num(r.get("BD_TP_WATP"))
            client_name = re.sub(r"\s+", " ", r.get("BD_CLIENT_NAME") or "").strip()
            side = (r.get("BD_BUY_SELL") or "").strip().upper()
            key = (d, client_name.upper(), side, q)
            if not d or not q or not p or side not in ("BUY", "SELL") or key in seen:
                continue
            seen.add(key)
            out.append({"date": d, "type": kind, "client": client_name, "side": side, "qty": q, "price": p,
                        "value_cr": round(q * p / 1e7, 2)})
    return sorted(out, key=lambda x: (x["date"], x["value_cr"]), reverse=True)


# ------------------------------------------------------------------ insider trades (SEBI PIT regulations)

_XML_FIELD = re.compile(r"<[\w\-]+:(\w+)\s[^>]*contextRef=\"(Disclosure\w*)\"[^>]*>([^<]*)<")


def parse_insider_xml(text: str) -> list[dict]:
    """Trades inside one insider-trading filing (NSE's XBRL format, used since about April 2026)."""
    blocks: dict[str, dict] = {}
    for tag, ctx, val in _XML_FIELD.findall(text):
        blocks.setdefault(ctx, {})[tag] = val.strip()
    out = []
    for b in blocks.values():
        find = lambda *keys: next((v for k, v in b.items() if all(x in k for x in keys)), None)  # noqa: E731
        post = _num(find("SecuritiesHeldPost", "Percentage"))
        out.append({"person": re.sub(r"\s+", " ", b.get("NameOfThePerson") or "").strip(), "category": b.get("CategoryOfPerson") or "",
                    "type": b.get("SecuritiesAcquiredOrDisposedTransactionType") or "",
                    "mode": b.get("ModeOfAcquisitionOrDisposal") or "",
                    "qty": _num(b.get("SecuritiesAcquiredOrDisposedNumberOfSecurity")),
                    "value": _num(b.get("SecuritiesAcquiredOrDisposedValueOfSecurity")),
                    "instrument": b.get("TypeOfInstrument") or "",
                    "holding_after_pct": round(post * 100, 3) if post is not None else None,
                    "from": _date(find("SpecifyFromDate")), "to": _date(find("SpecifyToDate"))})
    return [t for t in out if t["person"]]


def _insider_filing(f: dict) -> list[dict]:
    url = f.get("xmlFileName") or ""
    if not re.match(r"https://nsearchives\.nseindia\.(?:in|com)/", url):
        return []
    key = url.rsplit("/", 1)[-1]
    hit = store["insider_filings"].find_one({"_id": key})
    if hit:
        return hit["trades"]
    trades = parse_insider_xml(client.get(url, retries=1).text)
    store["insider_filings"].update_one({"_id": key}, {"_id": key, "symbol": f.get("symbol"), "trades": trades,
                                                       "created_at": now_iso()}, upsert=True)
    return trades


def insider(symbol: str, days: int = 365) -> tuple[list[dict], list[str]]:
    """(trades newest first, notes). NSE stopped filling its old table around April 2026 and publishes new filings as
    XML documents, so both are read: the old one alone would wrongly suggest that insiders stopped trading."""
    since = (date.today() - timedelta(days=days)).isoformat()
    out, notes = [], []
    for r in _get(f"corporates-pit?index=equities&symbol={quote(symbol)}"):
        filed = _date(r.get("date"))
        if not filed or filed < since:
            continue
        out.append({"person": re.sub(r"\s+", " ", r.get("acqName") or "").strip(), "category": (r.get("personCategory") or "").strip(" -"),
                    "type": r.get("tdpTransactionType") or "", "mode": r.get("acqMode") or "",
                    "instrument": r.get("secType") or "", "qty": _num(r.get("secAcq")), "value": _num(r.get("secVal")),
                    "holding_after_pct": _num(r.get("afterAcqSharesPer")), "from": _date(r.get("acqfromDt")),
                    "to": _date(r.get("acqtoDt")), "filed": filed, "url": r.get("xbrl")})
    filings = [f for f in _get(f"corporates-pit-gg?index=equities&symbol={quote(symbol)}")
               if (_date(f.get("broadcastDateTime")) or "") >= since]
    replaced = {f.get("prevAppId") for f in filings if f.get("prevAppId")}
    filings = [f for f in filings if f.get("appId") not in replaced]   # a revised filing replaces the original
    for f in filings[:MAX_NEW_INSIDER_FILES]:
        try:
            for t in _insider_filing(f):
                out.append({**t, "filed": _date(f.get("broadcastDateTime")), "url": f.get("ixbrl") or f.get("xmlFileName")})
        except Exception as exc:  # noqa: BLE001
            notes.append(f"one insider filing could not be read ({str(exc)[:60]})")
    if len(filings) > MAX_NEW_INSIDER_FILES:
        notes.append(f"showing the latest {MAX_NEW_INSIDER_FILES} of {len(filings)} insider filings")
    seen, uniq = set(), []
    for t in sorted(out, key=lambda x: (x["to"] or x["filed"], x["filed"]), reverse=True):
        key = (t["person"].lower(), t["from"], t["to"], t["qty"], t["type"].lower())
        if key not in seen:
            seen.add(key)
            uniq.append(t)
    return uniq, notes


def large_holders(symbol: str, days: int = 365) -> list[dict]:
    """Takeover-code (SAST Reg 29) disclosures: holders above 5% whose stake changed by 2% or more."""
    since = (date.today() - timedelta(days=days)).isoformat()
    out = []
    for r in _get(f"corporate-sast-reg29?index=equities&symbol={quote(symbol)}"):
        filed = _date(r.get("timestamp"))
        if not filed or filed < since:
            continue
        sale = (r.get("acqSaleType") or "").lower().startswith("sale")
        if not _num(r.get("totSaleShare") if sale else r.get("totAcqShare")):
            continue                      # filings without a change in stake (trustees, corrections)
        out.append({"filed": filed, "holder": re.sub(r"\s+", " ", r.get("acquirerName") or "").strip(),
                    "promoter": r.get("promoterType") == "Y", "side": "SELL" if sale else "BUY",
                    "change_pct": _num(r.get("totSaleShare") if sale else r.get("totAcqShare")),
                    "after_pct": _num(r.get("totAftShare")), "mode": r.get("acquisitionMode"), "url": r.get("attachement")})
    return sorted(out, key=lambda x: x["filed"], reverse=True)


def filings(symbol: str, days: int = 182) -> list[dict]:
    """Company announcements with the time they were published."""
    today = date.today()
    out = []
    for r in _get(f"corporate-announcements?index=equities&symbol={quote(symbol)}"
                  f"&from_date={_dmy(today - timedelta(days=days))}&to_date={_dmy(today)}"):
        when = r.get("sort_date") or ""
        if not when:
            continue
        text = re.sub(r"\s+", " ", r.get("voiceSummary") or r.get("attchmntText") or "").strip()
        out.append({"date": when[:10], "time": when[11:16], "title": (r.get("desc") or "Announcement").strip(),
                    "summary": text[:420], "url": r.get("attchmntFile"), "source": "NSE filing", "kind": "announcement"})
    return out
