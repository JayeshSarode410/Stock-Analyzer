"""Outside information for the Ask AI assistant.

* Company news (no key needed): BSE filings via Screener plus the ET / Mint / Business Standard / Moneycontrol
  syndication feeds the analysis pipeline already reads (India); SEC filings from the saved analysis (US).
* Web search and page reading through Ollama's hosted web search API (https://docs.ollama.com/capabilities/web-search).
  Needs a free Ollama account key in OLLAMA_API_KEY. The search query and URL are sent to ollama.com; the answer
  itself is still written by the local model.
"""
from __future__ import annotations

import logging
import re

import httpx

from .config import settings

log = logging.getLogger("web_tools")

OLLAMA_WEB = "https://ollama.com/api"
SNIPPET_CHARS = 700      # per search result: five results stay well inside a small local context window
PAGE_CHARS = 6000        # per fetched page


def web_enabled() -> bool:
    return bool(settings.OLLAMA_API_KEY) and settings.CHAT_WEB_SEARCH


def _clean(text: str, limit: int) -> str:
    text = re.sub(r"\s+", " ", text or "").strip()
    return text if len(text) <= limit else text[:limit].rsplit(" ", 1)[0] + " ..."


def _post(path: str, body: dict) -> dict:
    if not settings.OLLAMA_API_KEY:
        raise RuntimeError("Web search is off: add OLLAMA_API_KEY to ai-engine/.env")
    try:
        r = httpx.post(f"{OLLAMA_WEB}/{path}", json=body, timeout=httpx.Timeout(30, connect=8),
                       headers={"Authorization": f"Bearer {settings.OLLAMA_API_KEY}"})
    except httpx.HTTPError as exc:
        raise RuntimeError(f"could not reach ollama.com ({type(exc).__name__})") from exc
    if r.status_code in (401, 403):
        raise RuntimeError("ollama.com rejected the OLLAMA_API_KEY - check the key at ollama.com/settings/keys")
    if r.status_code == 429:
        raise RuntimeError("the Ollama web search limit was reached - try again later")
    if r.status_code >= 400:
        raise RuntimeError(f"ollama.com web {path} error {r.status_code}")
    return r.json()


def web_search(query: str, max_results: int = 5) -> dict:
    out = _post("web_search", {"query": query, "max_results": max(1, min(int(max_results or 5), 8))})
    return {"query": query, "results": [
        {"title": x.get("title"), "url": x.get("url"), "content": _clean(x.get("content"), SNIPPET_CHARS)}
        for x in (out.get("results") or []) if x.get("url")]}


def web_fetch(url: str) -> dict:
    if not re.match(r"^https?://", url, re.I):
        url = "https://" + url
    out = _post("web_fetch", {"url": url})
    return {"url": url, "title": out.get("title"), "content": _clean(out.get("content"), PAGE_CHARS)}


_screener_ids: dict[str, str | None] = {}


def _screener_id(identity, ds: dict) -> str | None:
    """Screener's numeric company id (needed for its BSE announcements list): from the saved analysis, else read once
    from the company's Screener page."""
    sid = (ds.get("ids") or {}).get("screener_id")
    if sid or identity.ticker in _screener_ids:
        return sid or _screener_ids[identity.ticker]
    from .data_sources.fetcher import client

    try:
        res = client.get(f"https://www.screener.in/company/{identity.ticker}/", timeout=20, retries=0)
        m = re.search(r'data-company-id="(\d+)"', res.text)
        sid = m.group(1) if m else None
    except Exception:  # noqa: BLE001
        sid = None
    _screener_ids[identity.ticker] = sid
    return sid


def company_news(identity, run: dict | None, limit: int = 15) -> dict:
    """Latest exchange filings and publisher headlines for one company, newest first."""
    from . import pipeline
    from .data_sources import news

    items, errors = [], []
    ds = (run or {}).get("dataset") or {}
    if identity.company_id.startswith(("NSE:", "BSE:")):
        sid = _screener_id(identity, ds)
        if sid:
            try:
                items += news.announcements(sid)["items"]
            except Exception as exc:  # noqa: BLE001
                errors.append(f"exchange filings: {str(exc)[:120]}")
        try:
            names = pipeline._short_names(identity.name, identity.ticker)
            # headlines must name the company: a match only in the summary is usually a market round-up
            items += [i for i in news.publisher_news(names, "IN", limit=40)["items"]
                      if news._matches({"title": i.get("title") or ""}, names)]
        except Exception as exc:  # noqa: BLE001
            errors.append(f"news feeds: {str(exc)[:120]}")
    else:
        items += ds.get("events") or []   # SEC 8-K / 10-Q / 10-K from the saved analysis
    seen, rows = set(), []
    for i in sorted(items, key=lambda x: x.get("date") or "", reverse=True):
        key = (i.get("title") or "").lower()[:80]
        if not key or key in seen:
            continue
        seen.add(key)
        rows.append({"date": i.get("date"), "source": i.get("source"), "title": i.get("title"),
                     "summary": _clean(i.get("summary"), 300), "url": i.get("url")})
    out = {"company": f"{identity.name} ({identity.company_id})", "items": rows[:limit]}
    if not rows:
        out["note"] = "No recent items found in the exchange filings and news feeds."
    if errors:
        out["unavailable"] = errors
    return out

