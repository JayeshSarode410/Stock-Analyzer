"""News & disclosures.

* Exchange announcements (India): BSE corporate filings as listed on the company's Screener page
  (`/announcements/recent/<id>/`, `/announcements/important/<id>/`; robots.txt allows these).
* Publisher RSS feeds offered for syndication (Economic Times, Mint, Business Standard,
  Moneycontrol), filtered for the company. Google News search is NOT used: robots.txt disallows it.
* US: SEC EDGAR filings (8-K / 10-Q / 10-K) are added by the SEC connector.
"""
from __future__ import annotations

import re
import time
from email.utils import parsedate_to_datetime
from html import unescape

import warnings

from bs4 import BeautifulSoup, XMLParsedAsHTMLWarning

warnings.filterwarnings("ignore", category=XMLParsedAsHTMLWarning)

from .fetcher import client

RSS_FEEDS = {
    "IN": [
        ("Economic Times", "https://economictimes.indiatimes.com/markets/stocks/rssfeeds/2146842.cms"),
        ("Economic Times", "https://economictimes.indiatimes.com/markets/stocks/earnings/rssfeeds/7771250.cms"),
        ("Mint", "https://www.livemint.com/rss/markets"),
        ("Mint", "https://www.livemint.com/rss/companies"),
        ("Business Standard", "https://www.business-standard.com/rss/markets-106.rss"),
        ("Business Standard", "https://www.business-standard.com/rss/companies-101.rss"),
        ("Moneycontrol", "https://www.moneycontrol.com/rss/business.xml"),
        ("Moneycontrol", "https://www.moneycontrol.com/rss/results.xml"),
    ],
    "US": [],
}

_feed_cache: dict[str, tuple[float, list[dict]]] = {}


def _parse_rss(text: str, source: str) -> list[dict]:
    soup = BeautifulSoup(text, "html.parser")
    out = []
    for it in soup.find_all("item"):
        title = re.sub(r"<!\[CDATA\[|\]\]>", "", unescape(it.title.get_text(" ")).strip() if it.title else "").strip()
        desc = it.find("description")
        pub = it.find("pubdate")
        try:
            date = parsedate_to_datetime(pub.get_text().strip()).date().isoformat() if pub else None
        except (TypeError, ValueError):
            date = None
        link = it.find("link")
        url = ""
        if link:
            url = link.get_text().strip() or str(link.next_sibling or "").strip()
        summary = re.sub(r"<[^>]+>", " ", unescape(desc.get_text())) if desc else ""
        out.append({"title": title, "summary": re.sub(r"\s+", " ", summary).strip()[:400],
                    "date": date, "url": url, "source": source, "kind": "news"})
    return out


def _feed(source: str, url: str) -> list[dict]:
    cached = _feed_cache.get(url)
    if cached and time.time() - cached[0] < 1800:
        return cached[1]
    try:
        res = client.get(url, timeout=15, retries=0)
        items = _parse_rss(res.text, source)
    except Exception:  # noqa: BLE001
        items = []
    _feed_cache[url] = (time.time(), items)
    return items


def _matches(item: dict, needles: list[str]) -> bool:
    hay = f" {item['title']} {item.get('summary', '')} ".lower()
    return any(re.search(r"\b" + re.escape(n.lower()) + r"\b", hay) for n in needles if n and len(n) >= 3)


def publisher_news(names: list[str], country: str = "IN", limit: int = 25) -> dict:
    items = []
    for source, url in RSS_FEEDS.get(country, []):
        items += [i for i in _feed(source, url) if _matches(i, names)]
    seen, uniq = set(), []
    for i in sorted(items, key=lambda x: x.get("date") or "", reverse=True):
        key = i["title"].lower()[:80]
        if key not in seen:
            seen.add(key)
            uniq.append(i)
    return {"items": uniq[:limit], "provenance": {
        "source": "Publisher RSS feeds", "source_class": 3, "url": "multiple",
        "note": "ET / Mint / Business Standard / Moneycontrol syndication feeds, filtered by company name"}}


def announcements(screener_company_id: str | int) -> dict:
    items, prov = [], None
    for kind in ("important", "recent"):
        url = f"https://www.screener.in/announcements/{kind}/{screener_company_id}/"
        try:
            res = client.get(url, timeout=20)
        except Exception:  # noqa: BLE001
            continue
        prov = prov or res.provenance("BSE announcements via Screener", 1, "exchange disclosures")
        soup = BeautifulSoup(res.text, "html.parser")
        for li in soup.select("ul.list-links li"):
            a = li.find("a")
            if not a:
                continue
            sub = a.find("div")
            detail = sub.get_text(" ", strip=True) if sub else ""
            t = li.find("time")
            date = (t.get("datetime") or "")[:10] if t else None
            if sub:
                sub.extract()
            items.append({
                "title": a.get_text(" ", strip=True),
                "summary": re.sub(r"^[^-]*-\s*", "", detail) if detail else "",
                "date": date,
                "url": a.get("href"),
                "source": "BSE filing",
                "kind": "announcement",
                "important": kind == "important",
            })
    seen, uniq = set(), []
    for i in sorted(items, key=lambda x: x.get("date") or "", reverse=True):
        if i["url"] not in seen:
            seen.add(i["url"])
            uniq.append(i)
    return {"items": uniq[:40], "provenance": prov}
