"""On-demand sections of the company page: peers & policy, and news & trading activity.

They are fetched when their tab is opened (not stored in the analysis run) because prices, deals and filings change
daily. Results are cached for a few hours per company. Nothing here feeds into scores or rankings.
"""
from __future__ import annotations

import logging
import re
import threading
import time
from datetime import date, datetime, timedelta, timezone

from . import pipeline
from .analysis import activity, peers, policy
from .data_sources import news, nse
from .db import now_iso, store

log = logging.getLogger("insights")

VERSION = "i1"
TTL_HOURS = {"peers": 12, "activity": 2}
INDIA_ONLY = "This section uses NSE and Indian policy data, so it covers Indian stocks only for now."
_locks: dict[str, threading.Lock] = {}
_guard = threading.Lock()


def _try(errors: dict, label: str, fn, default):
    """One source failing must not empty the whole section; the page names the part that is missing."""
    t = time.time()
    try:
        return fn()
    except Exception as exc:  # noqa: BLE001
        log.warning("%s failed: %s", label, exc)
        errors[label] = str(exc)[:160]
        return default
    finally:
        log.info("%s took %.1fs", label, time.time() - t)


def _names(run: dict, symbol: str) -> list[str]:
    return pipeline._short_names(run["name"], symbol)


def _short(run: dict, symbol: str) -> str:
    """'Polycab India Ltd' -> 'Polycab India': the name without the legal suffix."""
    return max((n for n in _names(run, symbol) if n != symbol), key=len, default=run["name"])


def _peers(run: dict, user: str) -> dict:
    symbol, errors = run["company_id"].split(":", 1)[1], {}
    table = _try(errors, "Peer comparison", lambda: peers.build(symbol, run["name"]), {"available": False, "reason": "The peer table could not be loaded."})
    if table.get("available"):
        table["summary"] = peers.summarise(_short(run, symbol), table["comparison"])
        for p in [*table["peers"], table["company"]]:
            p["company_id"] = None if p["symbol"].isdigit() else f"NSE:{p['symbol']}"
            saved = run if p is table["company"] else pipeline.latest_run(p["company_id"], user) if p["company_id"] else None
            score = ((saved or {}).get("factor_scores") or {}).get("overall")
            p["app_score"] = round(score) if isinstance(score, (int, float)) else None
    pol = _try(errors, "Policy", lambda: policy.build(run["dataset"], run["name"], table.get("industry")),
               {"available": False, "reason": "Policy items could not be loaded."})
    return {"available": True, "peers": table, "policy": pol, "errors": errors}


def _activity(run: dict, user: str) -> dict:
    symbol, ds, errors = run["company_id"].split(":", 1)[1], run["dataset"], {}
    names = _names(run, symbol)
    about = lambda i: news._matches({"title": i.get("title") or ""}, names)  # noqa: E731 - the headline must name the company
    days = _try(errors, "Prices and delivery", lambda: nse.daily(symbol), [])
    index = _try(errors, "Nifty 500", nse.index_returns, {}) if days else {}
    items = _try(errors, "Company filings", lambda: nse.filings(symbol), [])
    items += [i for i in _try(errors, "News", lambda: news.publisher_news(names, "IN", limit=40)["items"], []) if about(i)]
    for i in ds.get("events") or []:                        # older news seen when the stock was analysed
        if i.get("kind") == "news" and about(i):
            items.append({**i, "title": re.sub(r"<!\[CDATA\[|\]\]>", "", i["title"]).strip()})
    deals = _try(errors, "Bulk and block deals", lambda: nse.deals(symbol), None)
    insider = _try(errors, "Insider trades", lambda: nse.insider(symbol), None)
    holders = _try(errors, "Large holders", lambda: nse.large_holders(symbol), [])
    since_90 = (date.today() - timedelta(days=90)).isoformat()
    return {"available": True, "news": activity.news_impact(items, activity.moves(days, index)), "market_adjusted": bool(index),
            "deals": activity.deal_view(deals) if deals is not None else None,
            "insiders": {**activity.insider_view(insider[0], since_90), "notes": insider[1]} if insider is not None else None,
            "large_holders": holders[:15], "delivery": activity.delivery_view(days), "errors": errors}


def section(kind: str, run: dict, user: str, refresh: bool = False) -> dict:
    data = _section(kind, run, user, refresh)
    if kind == "peers" and (data.get("policy") or {}).get("available"):
        # added outside the cache: earnings calls are often still being read when this tab is first opened
        data = {**data, "policy": {**data["policy"], "management": policy.on_calls(run["company_id"])}}
    return data


def _section(kind: str, run: dict, user: str, refresh: bool) -> dict:
    if run["company_id"].startswith("US:"):
        return {"available": False, "reason": INDIA_ONLY, "company_id": run["company_id"], "as_of": now_iso(), "errors": {}}
    key = f"{kind}:{run['company_id']}:{run['_id']}"       # a new analysis gets a fresh copy
    with _guard:
        lock = _locks.setdefault(key, threading.Lock())
    with lock:                                              # two tabs asking at once share one fetch
        hit = store["market_insights"].find_one({"_id": key})
        if hit and not refresh and hit.get("version") == VERSION:
            age = datetime.now(timezone.utc) - datetime.fromisoformat(hit["created_at"])
            if age < timedelta(hours=TTL_HOURS[kind]):
                return hit["data"]
        data = {**{"peers": _peers, "activity": _activity}[kind](run, user), "company_id": run["company_id"], "as_of": now_iso()}
        if not data["errors"]:                              # a partly failed result is shown but never cached
            for old in store["market_insights"].find({"section": kind, "company_id": run["company_id"]}):
                if old["_id"] != key:
                    store["market_insights"].delete_one({"_id": old["_id"]})
            store["market_insights"].update_one({"_id": key}, {"_id": key, "section": kind, "company_id": run["company_id"], "version": VERSION,
                                                               "created_at": now_iso(), "data": data}, upsert=True)
        return data
