"""Daily price history and the latest price.

India: history from Tijori's public price-chart endpoint, latest price from NSE (robots.txt allows both).
US: history and latest price from StockAnalysis' public API (its robots.txt allows everything; no key needed).
Fallback for history: Alpha Vantage official API when ALPHAVANTAGE_API_KEY is set.
Yahoo Finance is NOT used: its robots.txt disallows automated access.
If no permitted source is available the analysis proceeds without prices and says so.
"""
from __future__ import annotations

import json
import logging
import os
import re
import threading
import time
from datetime import datetime, timezone
from urllib.parse import quote as urlquote

import numpy as np

from .fetcher import client


def _from_tijori(tijori_company_id: int) -> dict:
    url = f"https://www.tijorifinance.com/api/v1/ind/chartdata/{tijori_company_id}/price/"
    res = client.get(url, headers={"X-Requested-With": "XMLHttpRequest", "Accept": "application/json"})
    payload = res.json()
    data = payload.get("data")
    if isinstance(data, str):
        data = json.loads(data)
    series = (data or {}).get("eod_price") or []
    rows = []
    for ts, px in series:
        if px is None:
            continue
        rows.append({
            "date": datetime.fromtimestamp(ts / 1000, tz=timezone.utc).date().isoformat(),
            "close": float(px), "adj_close": float(px), "volume": None,
        })
    return {"history": rows, "source": "Tijori price chart",
            "provenance": res.provenance("Tijori Finance price API", 2, "end-of-day close (split adjusted)")}


log = logging.getLogger("market")

US_API = "https://api.stockanalysis.com/api"


def _us_symbol(ticker: str) -> str:
    return urlquote(ticker.upper().replace("-", "."))      # SEC writes BRK-B, the exchanges BRK.B


def _from_stockanalysis(ticker: str) -> dict:
    res = client.get(f"{US_API}/symbol/s/{_us_symbol(ticker)}/history?range=5Y&period=Daily", retries=1)
    rows = [{"date": r["t"], "open": r.get("o"), "high": r.get("h"), "low": r.get("l"), "close": float(r["c"]),
             "adj_close": float(r.get("a") or r["c"]), "volume": r.get("v")} for r in res.json().get("data") or [] if r.get("c")]
    if not rows:
        raise LookupError("no data")
    cap = None
    try:        # total market value: needed because SEC share counts can be per class (Berkshire) or missing (Alphabet)
        page = client.get(f"https://stockanalysis.com/stocks/{_us_symbol(ticker).lower()}/", retries=0)
        hit = re.search(r"\bmarketCap:(\d{6,})\b", page.text)
        cap = int(hit.group(1)) / 1e6 if hit else None
    except Exception as exc:  # noqa: BLE001 - prices are still useful without it
        log.info("market value of %s not read: %s", ticker, exc)
    return {"history": sorted(rows, key=lambda r: r["date"]), "source": "StockAnalysis", "market_cap": cap,
            "provenance": res.provenance("StockAnalysis price history", 2, "daily prices, adjusted for splits and dividends")}


# ------------------------------------------------------------------ latest price

QUOTE_SECONDS = 45
_quotes: dict[str, tuple[float, dict]] = {}
_quote_lock = threading.Lock()


def _quote_us(ticker: str) -> dict:
    d = client.get(f"{US_API}/quotes/s/{_us_symbol(ticker)}", retries=1, timeout=12).json()["data"]
    return {"price": float(d["p"]), "change": d.get("c"), "change_pct": (d["cp"] / 100) if d.get("cp") is not None else None,
            "time": d.get("u"), "open": d.get("ms") == "open", "currency": "USD", "source": "StockAnalysis"}


def _quote_india(ticker: str) -> dict:
    err = None
    for series in ("EQ", "BE", "SM", "ST", "BZ"):           # BE / BZ: trade-to-trade, SM / ST: small-company board
        try:
            d = client.get("https://www.nseindia.com/api/NextApi/apiClient/GetQuoteApi?functionName=getSymbolData"
                           f"&marketType=N&series={series}&symbol={urlquote(ticker)}", retries=0, timeout=12).json()["equityResponse"][0]
        except (RuntimeError, LookupError, TypeError, ValueError) as exc:
            err = exc
            continue
        meta = d["metaData"]
        price = d.get("orderBook", {}).get("lastPrice") or d.get("tradeInfo", {}).get("lastPrice") or meta.get("closePrice")
        if not price:
            continue
        stamp = d.get("lastUpdateTime") or ""
        when = datetime.strptime(stamp, "%d-%b-%Y %H:%M:%S") if stamp else None
        now = datetime.now(timezone.utc).timestamp() + 5.5 * 3600      # India time, whatever the PC is set to
        ist = datetime.fromtimestamp(now, tz=timezone.utc).replace(tzinfo=None)
        is_open = bool(when and when.date() == ist.date() and "09:15" <= ist.strftime("%H:%M") < "15:30" and ist.weekday() < 5)
        return {"price": float(price), "change": meta.get("change"), "change_pct": meta["pChange"] / 100 if meta.get("pChange") is not None else None,
                "time": when.strftime("%d %b %Y, %H:%M IST").lstrip("0") if when else None, "open": is_open, "currency": "INR", "source": "NSE"}
    raise LookupError(f"no quote: {err}")


def quote(country: str, ticker: str) -> dict:
    """Latest traded price. Shared for 45 seconds so several open pages do not each call the exchange."""
    key = f"{country}:{ticker}"
    with _quote_lock:
        hit = _quotes.get(key)
        if hit and time.time() - hit[0] < QUOTE_SECONDS:
            return hit[1]
    q = _quote_india(ticker) if country == "IN" else _quote_us(ticker)
    with _quote_lock:
        _quotes[key] = (time.time(), q)
    return q


def _from_alpha_vantage(symbol: str) -> dict:
    key = os.environ.get("ALPHAVANTAGE_API_KEY")
    if not key:
        raise LookupError("ALPHAVANTAGE_API_KEY not set")
    url = ("https://www.alphavantage.co/query?function=TIME_SERIES_DAILY_ADJUSTED"
           f"&symbol={symbol}&outputsize=full&apikey={key}")
    res = client.get(url)
    js = res.json()
    ts = js.get("Time Series (Daily)")
    if not ts:
        raise LookupError(js.get("Note") or js.get("Information") or js.get("Error Message") or "no data")
    rows = []
    for d in sorted(ts):
        v = ts[d]
        rows.append({"date": d, "open": float(v["1. open"]), "high": float(v["2. high"]), "low": float(v["3. low"]),
                     "close": float(v["4. close"]), "adj_close": float(v["5. adjusted close"]),
                     "volume": float(v["6. volume"])})
    rows = rows[-1300:]
    prov = res.provenance("Alpha Vantage", 2, "daily adjusted prices")
    prov["url"] = prov["url"].split("&apikey=")[0]  # never store the key
    return {"history": rows, "source": "Alpha Vantage", "provenance": prov}


def fetch(identity, tijori_company_id: int | None = None) -> dict:
    errors = []
    if identity.country == "IN" and tijori_company_id:
        try:
            out = _from_tijori(tijori_company_id)
            if out["history"]:
                out["history"] = out["history"][-1300:]  # ~5 years
                return out
        except Exception as exc:  # noqa: BLE001
            errors.append(f"Tijori: {exc}")
    if identity.country == "US":
        try:
            return _from_stockanalysis(identity.ticker)
        except Exception as exc:  # noqa: BLE001
            errors.append(f"StockAnalysis: {exc}")
    av_symbol = f"{identity.ticker}.BSE" if identity.country == "IN" else identity.ticker
    try:
        return _from_alpha_vantage(av_symbol)
    except Exception as exc:  # noqa: BLE001
        errors.append(f"Alpha Vantage: {exc}")
    raise LookupError("; ".join(errors) or "no permitted price source")


def stats(history: list[dict]) -> dict:
    if len(history) < 30:
        return {}
    px = np.array([r["adj_close"] for r in history], dtype=float)
    last = px[-1]

    def ret(days):
        return float(last / px[-days - 1] - 1) if len(px) > days else None

    daily = np.diff(np.log(px))
    dma50 = float(px[-50:].mean()) if len(px) >= 50 else None
    dma200 = float(px[-200:].mean()) if len(px) >= 200 else None
    window = px[-756:]
    peak = np.maximum.accumulate(window)
    vols = [r.get("volume") for r in history[-63:] if r.get("volume")]
    return {
        "last_close": float(last),
        "last_date": history[-1]["date"],
        "return_1m": ret(21), "return_3m": ret(63), "return_6m": ret(126), "return_1y": ret(252),
        "return_3y_cagr": float((last / px[-757]) ** (1 / 3) - 1) if len(px) > 757 else None,
        "volatility_1y": float(daily[-252:].std() * np.sqrt(252)) if len(daily) > 60 else None,
        "dma50": dma50, "dma200": dma200,
        "above_dma200": bool(last > dma200) if dma200 else None,
        "max_drawdown_3y": float((window / peak - 1).min()),
        "high_52w": float(px[-252:].max()), "low_52w": float(px[-252:].min()),
        "avg_volume_3m": float(np.mean(vols)) if vols else None,
    }


def daily_returns(history: list[dict], days: int = 504) -> dict[str, float]:
    """date -> log return, used for correlation across a shortlist."""
    h = history[-(days + 1):]
    out = {}
    for a, b in zip(h, h[1:]):
        if a["adj_close"] and b["adj_close"]:
            out[b["date"]] = float(np.log(b["adj_close"] / a["adj_close"]))
    return out
